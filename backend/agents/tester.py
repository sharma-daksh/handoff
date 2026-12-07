import textwrap
import re
import ast
import json
import subprocess
import sys

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


REQUIRED_MODULES = [
    "app/database.py",
    "app/models.py",
    "app/schemas.py",
    "app/crud.py",
    "app/security.py",
    "app/routes.py",
    "app/main.py",
]


class TestResult(BaseModel):
    name: str
    status: Literal["PASSED", "FAILED", "SKIPPED"]
    details: str
    file: str | None = None


class TestReport(BaseModel):
    status: str
    project_path: str
    total: int
    passed: int
    failed: int
    skipped: int
    results: list[TestResult] = Field(default_factory=list)
    unverified_criteria: list[str] = Field(default_factory=list)


def _add(results, name, status, details, file=None):
    results.append(
        TestResult(
            name=name,
            status=status,
            details=details,
            file=file
        )
    )


def _load_project_state(root):
    state_path = root / "handoff_state.json"

    if not state_path.is_file():
        return None

    try:
        return json.loads(
            state_path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return None


def _extract_endpoints(tree):
    endpoints = set()

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue

        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue

            if not isinstance(decorator.func, ast.Attribute):
                continue

            method = decorator.func.attr.upper()

            if method not in {
                "GET", "POST", "PUT", "PATCH", "DELETE"
            }:
                continue

            if not decorator.args:
                continue

            path_node = decorator.args[0]

            if isinstance(path_node, ast.Constant):
                if isinstance(path_node.value, str):
                    endpoints.add((method, path_node.value))

    return endpoints


def _run_runtime_smoke_test(root, results, timeout=30):
    """Import the application and inspect its generated OpenAPI schema."""

    script = """
import json
from app.main import app

schema = app.openapi()

print(
    "HANDOFF_OPENAPI="
    + json.dumps(schema.get("paths", {}))
)
"""

    try:
        process = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout
        )

        if process.returncode != 0:
            _add(
                results,
                "Application runtime import",
                "FAILED",
                process.stderr[-3000:] or process.stdout[-3000:],
                "app/main.py"
            )
            return None

        marker = "HANDOFF_OPENAPI="
        payload = next(
            (
                line[len(marker):]
                for line in process.stdout.splitlines()
                if line.startswith(marker)
            ),
            None
        )

        if payload is None:
            _add(
                results,
                "OpenAPI generation",
                "FAILED",
                "Application imported but returned no OpenAPI data."
            )
            return None

        paths = json.loads(payload)

        _add(
            results,
            "Application runtime import",
            "PASSED",
            "FastAPI application imported successfully."
        )

        _add(
            results,
            "OpenAPI generation",
            "PASSED",
            f"Application registered {len(paths)} API paths."
        )

        return paths

    except subprocess.TimeoutExpired:
        _add(
            results,
            "Application runtime import",
            "FAILED",
            f"Application import exceeded {timeout} seconds."
        )

    except Exception as exc:
        _add(
            results,
            "Application runtime import",
            "FAILED",
            str(exc)
        )

    return None


def _generate_functional_test_suite(root, plan, architecture, state):
    """Generate and validate functional API tests without flattening Python indentation."""

    test_file = root / "tests" / "test_generated_api.py"
    marker = "# HANDOFF_TEST_HARNESS_V1"

    # Reuse only a syntactically valid HANDOFF test suite.
    if test_file.is_file():
        try:
            existing = test_file.read_text(encoding="utf-8-sig")

            if marker in existing:
                tree = ast.parse(existing, filename=str(test_file))

                test_methods = [
                    node for node in ast.walk(tree)
                    if isinstance(node, ast.FunctionDef)
                    and node.name.startswith("test_")
                ]

                if len(test_methods) >= 2:
                    return False, len(test_methods)

        except (SyntaxError, OSError):
            pass

    if not architecture.get("api_endpoints"):
        raise RuntimeError("Architecture contains no API endpoints.")

    # Deterministic tests from the approved endpoints and the generated
    # schemas/models; the model is only the fallback.
    try:
        from backend.agents.tests_builder import (
            HARNESS,
            build_deterministic_api_tests
        )

        deterministic = build_deterministic_api_tests(
            root,
            architecture
        )
    except Exception as exc:
        print(
            "[Tester] Deterministic test generation unavailable: "
            f"{exc}"
        )
        deterministic = None

    if deterministic:
        methods_source, method_count = deterministic
        final_source = HARNESS + methods_source

        ast.parse(final_source, filename=str(test_file))

        test_file.parent.mkdir(parents=True, exist_ok=True)
        test_file.write_text(final_source, encoding="utf-8")

        print(
            f"[Tester] Created {test_file.relative_to(root)} "
            f"with {method_count} deterministic test methods."
        )

        return True, method_count

    from backend.agents.planner import llm

    specification = {
        "requirement": (
            state.get("source_requirement", "")
            or plan.get("source_requirement", "")
        ),
        "explicit_constraints": plan.get("explicit_constraints", []),
        "tasks": plan.get("tasks", []),
        "architecture_summary": architecture.get(
            "architecture_summary", ""
        ),
        "database_entities": architecture.get(
            "database_entities", []
        ),
        "api_endpoints": architecture.get(
            "api_endpoints", []
        )
    }

    source_context = []

    for relative_path, limit in {
        "app/routes.py": 1400,
        "app/schemas.py": 800,
        "app/crud.py": 600,
        "app/security.py": 400
    }.items():
        path = root / relative_path

        if path.is_file():
            source_context.append(
                f"\n--- {relative_path} ---\n"
                + path.read_text(encoding="utf-8-sig")[:limit]
            )

    endpoints_desc = [
        f"- {ep.get('method', 'GET').upper()} {ep.get('path', '')}"
        for ep in architecture.get("api_endpoints", [])
    ]

    base_prompt =f"""
You are generating functional API tests for a HANDOFF project.

PROJECT SPECIFICATION:
{json.dumps(specification, ensure_ascii=False, indent=2)[:3500]}

ACTUAL SOURCE CODE:
{"".join(source_context)[:4500]}

AVAILABLE ENDPOINTS:
{chr(10).join(endpoints_desc)}

TASK:
Generate 2 to 5 complete Python unittest test methods.

STRICT RULES:
1. Return ONLY method definitions.
2. Each method must start with def test_.
3. Use normal Python indentation:
   - method definition: 4 spaces
   - method body: 8 spaces
   - nested blocks: increase indentation normally.
4. Do not flatten or omit indentation.
5. Do not include imports, classes, setUp, tearDown,
   Markdown fences, or explanations.
6. Use only:
   self.client
   self.auth_headers
   self.assertEqual
   self.assertIn
   self.assertNotEqual
   self.assertNotIn
   self.assertIsNotNone
   self.assertTrue
   self.assertFalse
7. Make real HTTP calls using self.client.
8. Prepare required data inside each test.
9. Use only actual endpoint paths and field names.
10. Do not invent functionality or endpoints.
11. Cover relevant success and failure cases.

Return only the Python methods.
"""

    last_error = None

    for attempt in range(1, 4):
        print(
            f"\n[Tester] Generating API test methods "
            f"(attempt {attempt}/3)..."
        )

        try:
            prompt = base_prompt

            if last_error:
                prompt += (
                    "\n\nPREVIOUS OUTPUT WAS INVALID.\n"
                    f"Validation error: {last_error}\n"
                    "Correct the Python syntax and indentation. "
                    "Return the complete methods again."
                )

            response = llm.model_copy(
                update={"num_predict": 2400}
            ).invoke(prompt)

            metadata = (
                getattr(response, "response_metadata", {}) or {}
            )

            if metadata.get("done_reason") == "length":
                raise RuntimeError(
                    "API test generation reached its token limit."
                )

            methods = str(
                getattr(response, "content", "") or ""
            )

            methods = re.sub(
                r"<think>.*?</think>",
                "",
                methods,
                flags=re.DOTALL
            ).strip()

            # Remove a surrounding Markdown code fence, if present.
            methods = re.sub(
                r"^\s*```(?:python)?\s*",
                "",
                methods,
                count=1,
                flags=re.IGNORECASE
            )

            methods = re.sub(
                r"\s*```\s*$",
                "",
                methods,
                count=1
            ).strip()

            if not methods:
                raise RuntimeError(
                    "Model returned empty API test methods."
                )

            # IMPORTANT:
            # dedent removes only common leading indentation.
            # It preserves relative indentation inside if/with/for blocks.
            dedented_methods = textwrap.dedent(methods).strip("\n")

            # Place the methods inside a temporary class for AST validation.
            indented_methods = textwrap.indent(
                dedented_methods,
                "    "
            )

            parsed = ast.parse(
                "class _GeneratedTests:\n" + indented_methods
            )

            class_node = parsed.body[0]

            if not isinstance(class_node, ast.ClassDef):
                raise RuntimeError(
                    "Generated output is not a valid test class body."
                )

            test_methods = [
                node for node in class_node.body
                if isinstance(node, ast.FunctionDef)
                and node.name.startswith("test_")
            ]

            other_nodes = [
                node for node in class_node.body
                if node not in test_methods
                and not (
                    isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                )
                and not isinstance(node, ast.Pass)
            ]

            if len(test_methods) < 2:
                raise RuntimeError(
                    f"Expected at least 2 test methods; "
                    f"received {len(test_methods)}."
                )

            if len(test_methods) > 5:
                raise RuntimeError(
                    f"Expected at most 5 test methods; "
                    f"received {len(test_methods)}."
                )

            if other_nodes:
                raise RuntimeError(
                    "Generated output contains code other than "
                    "test methods."
                )

            for method in test_methods:
                method_source = ast.get_source_segment(
                    "class _GeneratedTests:\n" + indented_methods,
                    method
                ) or ""

                if "self.client" not in method_source:
                    raise RuntimeError(
                        f"{method.name} does not use self.client."
                    )

                if "self.assert" not in method_source:
                    raise RuntimeError(
                        f"{method.name} does not contain an assertion."
                    )

            # Build the deterministic test harness.
            harness = (
                "# HANDOFF_TEST_HARNESS_V1\n"
                "import os\n"
                "import tempfile\n"
                "import unittest\n"
                "from pathlib import Path\n"
                "\n"
                "_TEST_DIRECTORY = tempfile.TemporaryDirectory("
                'prefix="handoff-tests-")\n'
                "_TEST_DATABASE = Path(_TEST_DIRECTORY.name) / "
                '"test.db"\n'
                "\n"
                "os.environ['DATABASE_URL'] = "
                "'sqlite:///' + _TEST_DATABASE.as_posix()\n"
                "\n"
                "from fastapi.testclient import TestClient\n"
                "from app.main import app\n"
                "from app.database import Base, engine\n"
                "\n"
                "class TestGeneratedAPI(unittest.TestCase):\n"
                "\n"
                "    def setUp(self):\n"
                "        self.client = self.enterContext("
                "TestClient(app))\n"
                "        Base.metadata.drop_all(bind=engine)\n"
                "        Base.metadata.create_all(bind=engine)\n"
                "        self.auth_headers = {}\n"
                "\n"
                "    @classmethod\n"
                "    def tearDownClass(cls):\n"
                "        engine.dispose()\n"
                "        _TEST_DIRECTORY.cleanup()\n"
                "\n"
            )

            final_source = (
                harness
                + indented_methods.rstrip()
                + "\n"
            )

            # Validate the COMPLETE file before writing it.
            ast.parse(final_source, filename=str(test_file))

            test_file.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            test_file.write_text(
                final_source,
                encoding="utf-8"
            )

            print(
                f"[Tester] Created "
                f"{test_file.relative_to(root)} "
                f"with {len(test_methods)} test methods."
            )

            return True, len(test_methods)

        except Exception as exc:
            last_error = (
                f"{type(exc).__name__}: {exc}"
            )

            print(
                f"[Tester] Attempt {attempt} failed: "
                f"{last_error}"
            )

    raise RuntimeError(
        "Functional test generation failed after 3 attempts. "
        f"Last error: {last_error}"
    )





def _run_unittest_suite(root, results, timeout=120):
    """Execute only the HANDOFF-generated functional API suite."""

    test_file = root / "tests" / "test_generated_api.py"
    marker = "# HANDOFF_TEST_HARNESS_V1"

    if not test_file.is_file():
        _add(
            results,
            "Generated unittest suite",
            "FAILED",
            "Functional test file is missing after generation."
        )
        return

    try:
        source = test_file.read_text(encoding="utf-8-sig")

        if marker not in source:
            _add(
                results,
                "Generated unittest suite",
                "FAILED",
                "Test file does not contain the HANDOFF test harness marker."
            )
            return

        tree = ast.parse(source, filename=str(test_file))

        test_methods = [
            node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        ]

        if not test_methods:
            _add(
                results,
                "Generated unittest suite",
                "FAILED",
                "No functional test methods were found."
            )
            return

        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-p",
                "test_generated_api.py",
                "-v"
            ],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout
        )

        output = (
            process.stdout + "\n" + process.stderr
        ).strip()

        match = re.search(r"Ran\s+(\d+)\s+tests?", output)
        executed = int(match.group(1)) if match else 0

        passed = process.returncode == 0 and executed > 0

        if executed == 0:
            output = "No functional tests were executed.\n" + output

        _add(
            results,
            "Generated unittest suite",
            "PASSED" if passed else "FAILED",
            output[-4000:] or "No test output."
        )

    except subprocess.TimeoutExpired:
        _add(
            results,
            "Generated unittest suite",
            "FAILED",
            f"Functional tests exceeded {timeout} seconds."
        )

    except Exception as exc:
        _add(
            results,
            "Generated unittest suite",
            "FAILED",
            f"Functional test execution error: {type(exc).__name__}: {exc}"
        )


def run_project_tests(project_path: str) -> TestReport:
    """Run structural, syntax, architecture and runtime checks."""

    root = Path(project_path).resolve()

    if not root.is_dir():
        raise FileNotFoundError(
            f"Project not found: {root}"
        )

    print("\n[Tester] Starting project tests...")

    results = []
    trees = {}
    source_parts = []

    state = _load_project_state(root)

    architecture = (
        state.get("architecture", {})
        if state else {}
    )

    plan = (
        state.get("plan", {})
        if state else {}
    )

    # 1. Required module checks.
    required_files = architecture.get(
        "file_structure",
        [{"path": item} for item in REQUIRED_MODULES]
    )

    for item in required_files:
        relative_path = item["path"]
        target = root / relative_path

        exists = target.is_file()

        _add(
            results,
            f"Required file: {relative_path}",
            "PASSED" if exists else "FAILED",
            "File exists." if exists else "Required file is missing.",
            relative_path
        )

    # 2. Python syntax checks.
    app_dir = root / "app"

    python_files = (
        list(app_dir.rglob("*.py"))
        if app_dir.exists() else []
    )

    for file_path in python_files:
        relative = file_path.relative_to(root).as_posix()

        try:
            source = file_path.read_text(
                encoding="utf-8-sig"
            )

            tree = ast.parse(source, filename=str(file_path))

            trees[relative] = tree
            source_parts.append(source)

            _add(
                results,
                f"Python syntax: {relative}",
                "PASSED",
                "Python syntax is valid.",
                relative
            )

        except Exception as exc:
            _add(
                results,
                f"Python syntax: {relative}",
                "FAILED",
                str(exc),
                relative
            )

    # 3. Database entity checks.
    expected_entities = [
        entity.get("name")
        for entity in architecture.get("database_entities", [])
    ]

    if expected_entities:
        model_tree = trees.get("app/models.py")

        actual_classes = set()

        if model_tree:
            actual_classes = {
                node.name
                for node in ast.walk(model_tree)
                if isinstance(node, ast.ClassDef)
            }

        for entity in expected_entities:
            found = entity in actual_classes

            _add(
                results,
                f"Database entity: {entity}",
                "PASSED" if found else "FAILED",
                "ORM class exists." if found
                else "Expected ORM class is missing.",
                "app/models.py"
            )

    # 4. Endpoint checks using architecture.
    expected_endpoints = {
        (item["method"].upper(), item["path"])
        for item in architecture.get("api_endpoints", [])
    }

    actual_endpoints = set()

    for tree in trees.values():
        actual_endpoints.update(
            _extract_endpoints(tree)
        )

    if expected_endpoints:
        for method, path in sorted(expected_endpoints):
            found = (method, path) in actual_endpoints

            _add(
                results,
                f"API endpoint: {method} {path}",
                "PASSED" if found else "FAILED",
                "Endpoint declaration exists."
                if found else "Expected endpoint declaration is missing.",
                "app/routes.py"
            )

    # 5. Runtime application and OpenAPI checks.
    openapi_paths = _run_runtime_smoke_test(
        root,
        results
    )

    if openapi_paths is not None and expected_endpoints:

        runtime_endpoints = {
            (method.upper(), path)
            for path, methods in openapi_paths.items()
            for method in methods
        }

        for method, path in sorted(expected_endpoints):
            found = (method, path) in runtime_endpoints

            _add(
                results,
                f"Runtime endpoint: {method} {path}",
                "PASSED" if found else "FAILED",
                "Endpoint appears in OpenAPI."
                if found else "Endpoint is not registered at runtime."
            )

    # 6. Generate project-specific functional tests.
    # 6. Generate and execute project-specific functional tests.

    generation_succeeded = False

    if state is None:
        _add(
            results,
            "Functional test generation",
            "SKIPPED",
            "No HANDOFF project state exists. Original requirements "
            "and approved architecture are unavailable."
        )

    else:
        try:
            was_generated, method_count = (
                _generate_functional_test_suite(
                    root,
                    plan,
                    architecture,
                    state
                )
            )

            action = "Generated" if was_generated else "Reused"

            _add(
                results,
                "Functional test generation",
                "PASSED",
                f"{action} {method_count} functional test methods."
            )

            generation_succeeded = True

        except Exception as exc:
            _add(
                results,
                "Functional test generation",
                "FAILED",
                f"Could not generate functional tests: "
                f"{type(exc).__name__}: {exc}"
            )

    if generation_succeeded:
        _run_unittest_suite(root, results)

    else:
        _add(
            results,
            "Generated unittest suite",
            "SKIPPED",
            "Functional tests were not executed because test generation "
            "did not succeed."
        )

    unverified = []

    for task in plan.get("tasks", []):
        task_id = task.get("id", "Unknown")

        for criterion in task.get("acceptance_criteria", []):
            unverified.append(
                f"{task_id}: {criterion}"
            )

    passed = sum(r.status == "PASSED" for r in results)
    failed = sum(r.status == "FAILED" for r in results)
    skipped = sum(r.status == "SKIPPED" for r in results)

    if failed > 0:
        overall_status = "FAILED"
    elif skipped > 0:
        overall_status = "PASSED_WITH_WARNINGS"
    else:
        overall_status = "PASSED"

    report = TestReport(
        status=overall_status,
        project_path=str(root),
        total=len(results),
        passed=passed,
        failed=failed,
        skipped=skipped,
        results=results,
        unverified_criteria=unverified
    )
    print("\n" + "=" * 50)
    print("HANDOFF — TEST REPORT")
    print("=" * 50)

    print(f"Status: {report.status}")
    print(f"Total: {report.total}")
    print(f"Passed: {report.passed}")
    print(f"Failed: {report.failed}")
    print(f"Skipped: {report.skipped}")

    print(
        "Unverified acceptance criteria (from saved plan):",
        len(report.unverified_criteria)
    )

    for result in report.results:
        print(f"\n[{result.status}] {result.name}")
        print(result.details)

    return report