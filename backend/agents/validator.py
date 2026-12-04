
import ast
import json

from pathlib import Path


DEFAULT_REQUIRED_FILES = [
    "app/database.py",
    "app/models.py",
    "app/schemas.py",
    "app/crud.py",
    "app/security.py",
    "app/routes.py",
    "app/main.py",
]


def load_project_state(root: Path) -> dict:
    state_file = root / "handoff_state.json"

    if not state_file.is_file():
        return {}

    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def get_module_path(root: Path, module_name: str):
    parts = module_name.split(".")

    module_file = root.joinpath(*parts).with_suffix(".py")
    package_file = root.joinpath(*parts, "__init__.py")

    if module_file.is_file():
        return module_file

    if package_file.is_file():
        return package_file

    return None


def get_defined_symbols(tree: ast.Module) -> set[str]:
    """Collect names exposed at module level."""

    symbols = set()

    for node in tree.body:

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)

        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
            )

            for target in targets:
                if isinstance(target, ast.Name):
                    symbols.add(target.id)

        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                symbols.add(alias.asname or alias.name.split(".")[0])

    return symbols


def resolve_import_module(
    current_module: str,
    level: int,
    module: str | None,
) -> str | None:
    """Resolve absolute and relative imports inside the app package."""

    if level == 0:
        if module and (
            module == "app" or module.startswith("app.")
        ):
            return module

        return None

    package_parts = current_module.split(".")[:-1]
    remove_count = level - 1

    if remove_count:
        if remove_count >= len(package_parts):
            return None

        package_parts = package_parts[:-remove_count]

    if module:
        package_parts.extend(module.split("."))

    return ".".join(package_parts)


def validate_project(project_path: str) -> dict:
    """
    Validate the generated FastAPI project without using an LLM.

    Checks:
    - Required architecture files
    - Python syntax
    - Internal app module imports
    - Imported functions, classes and variables
    - Database models against the approved architecture
    """

    root = Path(project_path).resolve()

    issues = []
    checks = {
        "required_files": "PASSED",
        "syntax": "PASSED",
        "internal_modules": "PASSED",
        "imported_symbols": "PASSED",
        "database_models": "PASSED",
    }

    def add_issue(file_name, message):
        issues.append({
            "severity": "CRITICAL",
            "file": file_name,
            "issue": message,
            "recommendation": (
                "Correct the generated code and validate the project again."
            ),
        })

    if not root.is_dir():
        return {
            "status": "FAILED",
            "project_path": str(root),
            "issues": [{
                "severity": "CRITICAL",
                "file": "",
                "issue": f"Project directory does not exist: {root}",
                "recommendation": "Generate or restore the project directory.",
            }],
            "checks": checks,
        }

    state = load_project_state(root)
    architecture = state.get("architecture", {})

    required_files = [
        item.get("path")
        for item in architecture.get("file_structure", [])
        if isinstance(item, dict) and item.get("path")
    ]

    if not required_files:
        required_files = DEFAULT_REQUIRED_FILES

    # 1. Required files
    for relative_path in required_files:
        file_path = root / relative_path

        if not file_path.is_file():
            add_issue(
                relative_path,
                f"Required architecture file is missing: {relative_path}",
            )
            checks["required_files"] = "FAILED"

    app_dir = root / "app"

    if not app_dir.is_dir():
        add_issue(
            "app",
            "Required application package directory is missing.",
        )
        checks["required_files"] = "FAILED"

        return {
            "status": "FAILED",
            "project_path": str(root),
            "issues": issues,
            "checks": checks,
        }

    # 2. Parse Python files and collect module definitions
    parsed_modules = {}

    for file_path in sorted(app_dir.rglob("*.py")):
        relative_path = file_path.relative_to(root).as_posix()

        try:
            source = file_path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source, filename=relative_path)

            module_parts = list(
                file_path.relative_to(root).with_suffix("").parts
            )

            if module_parts[-1] == "__init__":
                module_parts.pop()

            module_name = ".".join(module_parts)

            parsed_modules[module_name] = {
                "tree": tree,
                "symbols": get_defined_symbols(tree),
                "path": relative_path,
            }

        except SyntaxError as exc:
            checks["syntax"] = "FAILED"

            add_issue(
                relative_path,
                f"Syntax error at line {exc.lineno}: {exc.msg}",
            )

        except Exception as exc:
            checks["syntax"] = "FAILED"

            add_issue(
                relative_path,
                f"Could not parse Python file: {exc}",
            )

    # 3. Validate internal imports and imported symbols
    for module_name, module_data in parsed_modules.items():

        tree = module_data["tree"]
        current_file = module_data["path"]

        for node in ast.walk(tree):

            if isinstance(node, ast.Import):

                for alias in node.names:
                    imported_module = alias.name

                    if not (
                        imported_module == "app"
                        or imported_module.startswith("app.")
                    ):
                        continue

                    if get_module_path(root, imported_module) is None:
                        checks["internal_modules"] = "FAILED"

                        add_issue(
                            current_file,
                            f"Imports nonexistent internal module: {imported_module}",
                        )

            elif isinstance(node, ast.ImportFrom):

                imported_module = resolve_import_module(
                    module_name,
                    node.level,
                    node.module,
                )

                if not imported_module or not (
                    imported_module == "app"
                    or imported_module.startswith("app.")
                ):
                    continue

                target_path = get_module_path(root, imported_module)

                if target_path is None:
                    checks["internal_modules"] = "FAILED"

                    add_issue(
                        current_file,
                        f"Imports nonexistent internal module: {imported_module}",
                    )
                    continue

                # "from app import crud" may refer to app/crud.py
                is_package_import = node.module in (None, "app")

                for alias in node.names:

                    if alias.name == "*":
                        continue

                    submodule_name = f"{imported_module}.{alias.name}"

                    if (
                        is_package_import
                        and get_module_path(root, submodule_name) is not None
                    ):
                        continue

                    target_module = parsed_modules.get(imported_module)

                    if target_module is None:
                        continue

                    if alias.name not in target_module["symbols"]:
                        checks["imported_symbols"] = "FAILED"

                        add_issue(
                            current_file,
                            (
                                f"Imported symbol '{alias.name}' does not exist "
                                f"in module '{imported_module}'."
                            ),
                        )

    # 4. Validate SQLAlchemy models against Architect's design
    models_file = root / "app" / "models.py"

    if models_file.is_file() and models_file.is_file() and architecture.get(
        "database_entities"
    ):

        try:
            from backend.agents.architect import ArchitectureDesign
            from backend.agents.developer import validate_generated_models

            architecture_object = ArchitectureDesign.model_validate(
                architecture
            )

            models_source = models_file.read_text(
                encoding="utf-8-sig"
            )

            validate_generated_models(
                models_source,
                architecture_object,
            )

        except ValueError as exc:
            checks["database_models"] = "FAILED"

            add_issue(
                "app/models.py",
                f"Database model architecture validation failed: {exc}",
            )

        except Exception as exc:
            checks["database_models"] = "FAILED"

            add_issue(
                "app/models.py",
                f"Could not validate database models: {type(exc).__name__}: {exc}",
            )

    return {
        "status": "FAILED" if issues else "PASSED",
        "project_path": str(root),
        "issues": issues,
        "checks": checks,
    }
