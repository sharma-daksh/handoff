import ast
import json
import os
import re
from pathlib import Path, PurePosixPath

from backend.agents.planner import DevelopmentPlan, llm
from backend.agents.architect import ArchitectureDesign


# --------------------------------------------------
# 1. FILE RESPONSIBILITY CONTRACTS
# --------------------------------------------------


FILE_CONTRACTS = {
    "app/database.py": """
    Define the SQLAlchemy 2.x engine, DeclarativeBase,
    session factory and database session dependency.
    Follow the database technology specified by the user.
    Do not define ORM models here.
    """,

    "app/models.py": """
    Define only the SQLAlchemy ORM models specified
    in the approved architecture.
    Preserve every required entity and database field.
    Define all approved foreign keys and relationships.
    Use consistent relationship names and back_populates.
    Do not introduce unrelated entities or columns.
    Do not define Pydantic schemas or API routes.
    When relationships are defined in the approved architecture, implement BOTH sides of every relationship.
    For a one-to-many relationship:
    - Define the collection relationship on the parent entity.
    - Define the corresponding scalar relationship on the child entity.
    - Use the exact relationship names and back_populates specified by the architecture.
    - Never omit an inverse relationship.
    """,

    "app/schemas.py": """
    Define Pydantic v2 request and response schemas.
    Use ConfigDict(from_attributes=True) for ORM responses.
    Follow the approved entities and API requirements.
    Use separate creation, update and response schemas.
    Never expose password hashes or other sensitive fields.
    Never require clients to provide generated IDs
    or server-managed fields.
    When password registration is requested, accept
    a plain password as input, never a password hash.
    """,

    "app/crud.py": """
    Implement database create, read, update and delete operations
    required by the approved architecture.

    MANDATORY IMPORT:
    from app import models, schemas
    Always reference SQLAlchemy entities as models.Author,
    models.Book, etc.
    Always reference Pydantic schemas as schemas.AuthorCreate,
    schemas.Author, schemas.BookCreate, etc.

    Never directly import classes from app.models or app.schemas.
    Never use unqualified ORM or schema class names.

    Use SQLAlchemy 2.x Session.
    Keep function names and parameters consistent with routes.py.
    Enforce authenticated-user ownership wherever required.
    Never trust a client-provided user ID for ownership checks.
    Commit database changes and refresh objects when appropriate.
    Handle missing records and duplicate records safely.
    Do not define API endpoints or password hashing.
    Do not import FastAPI.
    Do not introduce unrelated database operations.

    Define DuplicateISBNError.
    In create_book:
    - Check whether the ISBN already exists.
    - Catch SQLAlchemy IntegrityError during commit.
    - Roll back the session.
    - Raise DuplicateISBNError instead of exposing the database exception.
    """,

    "app/security.py": """
    Implement only the security functionality requested
    by the user and specified in the approved architecture.
    When password authentication is required, use the
    exact password hashing algorithm requested.
    When JWT authentication is required, use the
    exact JWT library requested.
    Read secrets from environment variables.
    Implement current-user authentication when required.
    Never hardcode production secrets.
    Avoid circular imports and recursive function calls.
    Do not invent authentication features or user roles.
    """,

        "app/crud.py": """
    Implement all database create, read, update and delete operations
    required by the approved architecture.

    MODULE STRUCTURE:
    - Keep all database operations inside this module.
    - Use either module-level CRUD functions or module-level CRUD
    service classes. Use one consistent style.
    - If using classes, define one CRUD class per database entity.
    - CRUD classes and their methods must exist only in this module.
    - Never duplicate operations as both functions and methods.
    - Never implement HTTP endpoints here.

    MANDATORY IMPORTS:
    from app import models, schemas

    Always reference ORM entities through models.
    Always reference Pydantic schemas through schemas.
    Never directly import classes from app.models or app.schemas.
    Never use unqualified ORM or schema class names.

    DATABASE INFRASTRUCTURE:
    - Receive an existing SQLAlchemy Session through function or class
    parameters.
    - Never create a database engine or declarative Base.
    - Never define get_db, SessionLocal, engine or Base.
    - Never create a session factory.
    - Never import create_engine, declarative_base or sessionmaker.
    - Use the shared database infrastructure provided by app.database.
    - Database session creation and lifecycle belong exclusively in
    app/database.py.

    DATABASE RULES:
    - Use SQLAlchemy 2.x Session.
    - Accept the database session as a function parameter.
    - Implement only operations required by the approved architecture.
    - Commit changes and refresh objects when appropriate.
    - Roll back failed transactions.
    - Handle missing records and uniqueness conflicts safely.
    - Never expose raw database exceptions to API routes.
    - Enforce authenticated-user ownership wherever required.
    - Never trust client-provided user IDs for ownership checks.
    - Implement every database operation, filtering operation and
    validation requirement in the original user specification.
    - Enforce uniqueness constraints required by the specification
    and declared in the ORM models.
    - Check for duplicate values before committing where appropriate.
    - Catch SQLAlchemy IntegrityError for database uniqueness conflicts.
    - Always roll back failed transactions.
    - Raise a domain-specific exception defined in this module.
    - Never silently omit a requested database operation.

    UNIQUENESS PATTERN (mandatory whenever the specification requires
    unique values such as an ISBN or e-mail; adapt the names to the
    actual entities, use self.db inside CRUD classes or db in functions):

    from sqlalchemy.exc import IntegrityError

    class DuplicateValueError(Exception):
        pass

    The exception class is defined once, at module level, in this
    module. Every create or update method that writes a unique value
    uses exactly this structure:

        try:
            self.db.add(db_obj)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise DuplicateValueError("Value already exists") from exc
        self.db.refresh(db_obj)

    INTERFACE RULES:
    - Function names and parameters must match the operations
      called by routes.py.
    - Return ORM objects or appropriate results to the route layer.
    - Do not implement HTTP endpoints or HTTP status handling.
    - Do not import FastAPI.
    - Do not implement password hashing or authentication here.
    - Do not introduce unrelated database operations.
    """,

    "app/main.py": """
    Create the FastAPI application.
    Import database models and initialize database tables.
    Include the application router.
    Do not duplicate route or database logic.
    Keep application initialization minimal and consistent.
    """,
        "app/routes.py": """
    Implement API endpoints using FastAPI APIRouter.

    MANDATORY IMPORTS:
    from fastapi import APIRouter, Depends, HTTPException, status
    from app import crud, schemas
    from app.database import get_db

    STRICT MODULE RULES:
    1. Define router = APIRouter().
    2. Define HTTP endpoint handlers as module-level functions.
    3. Never define classes in routes.py.
    4. Never implement CRUD or database access logic here.
    5. Never define get_db, SessionLocal, engine or database sessions.
    6. Never perform database operations directly.

    CRUD RULES:
    - Call only existing members from app.crud.
    - For function-based CRUD, call crud.function_name(...).
    - For class-based CRUD, instantiate crud.ClassName(db)
    and call its methods.
    - Never define CRUD classes or database operations here.
    - Never directly import individual CRUD functions.
    - Never directly import ORM models.
    - Inspect the actual CRUD interfaces supplied in generated context.
    - If crud.py defines service classes, instantiate those existing
    classes with the database session and call their existing methods.
    - If crud.py defines module-level functions, call those functions.
    - Never copy or recreate CRUD implementations in routes.py.
    - Implement every endpoint from the approved architecture.

    SCHEMA RULES:
    12. Use schemas.ClassName for request and response schemas.
    13. Use only schemas that exist in app.schemas.
    14. Never directly import individual schema classes.

    API RULES:
    15. Implement every approved HTTP method and path.
    16. Do not invent additional endpoints.
    17. Add authentication only when requires_auth=True.
    18. Return appropriate HTTP status codes.
    19. Handle missing records with HTTP 404 where required.
    20. Map domain-specific exceptions to appropriate HTTP responses.
    21. Ensure response models match returned values.
    22. Never call route handlers recursively.
    23. Do not duplicate models, schemas or CRUD definitions.
    24. Do not create a FastAPI application in this file.

    Generate complete Python source code only.
    """

}

# --------------------------------------------------
# DEVELOPER GENERATION LIMITS
# --------------------------------------------------

FILE_OUTPUT_BUDGETS = {
    "app/database.py": 1200,
    "app/models.py": 1800,
    "app/schemas.py": 2000,
    "app/crud.py": 2600,
    "app/security.py": 3500,
    "app/routes.py": 4500,
    "app/main.py": 800,
}


def get_developer_llm(file_path: str):
    """
    Create a Developer-specific copy of the shared model.
    Planner and Architect settings remain unchanged.
    """

    output_budget = FILE_OUTPUT_BUDGETS.get(
        file_path,
        2000
    )

    overrides = {"num_predict": output_budget}

    # Optional stronger model for code generation only.
    developer_model = os.getenv("OLLAMA_DEVELOPER_MODEL")

    if developer_model:
        overrides["model"] = developer_model

    return llm.model_copy(update=overrides)

# --------------------------------------------------
# 2. SAFE FILE PATH VALIDATION
# --------------------------------------------------

def safe_relative_path(raw_path: str) -> Path:
    normalized = raw_path.replace("\\", "/")
    candidate = PurePosixPath(normalized)

    if (
        candidate.is_absolute()
        or ".." in candidate.parts
        or not candidate.parts
        or ":" in normalized
    ):
        raise ValueError(f"Unsafe project path: {raw_path}")

    return Path(*candidate.parts)


# --------------------------------------------------
# 3. CLEAN GENERATED OUTPUT
# --------------------------------------------------


def clean_generated_content(content: str) -> str:
    """Extract clean source code from model output."""

    if not isinstance(content, str):
        raise TypeError("Generated content must be a string.")

    content = re.sub(
        r"<think>.*?</think>",
        "",
        content,
        flags=re.DOTALL
    ).strip()

    # Prefer an actual Python code block, discarding
    # any explanation before or after it.
    fenced_blocks = list(re.finditer(
        r"```[ \t]*(?:python|py)?[ \t]*\r?\n(.*?)```",
        content,
        flags=re.DOTALL | re.IGNORECASE
    ))

    if fenced_blocks:
        content = fenced_blocks[0].group(1)

    else:
        lines = content.splitlines()

        # Remove an isolated opening fence if present.
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]

        # Remove an isolated closing fence and anything after it.
        for index, line in enumerate(lines):
            if line.strip() == "```":
                lines = lines[:index]
                break

        content = "\n".join(lines)

    content = content.strip()

    if not content:
        raise ValueError("Model returned empty source code.")

    return content + "\n"



# --------------------------------------------------
# 3.5 EXTRACT COMPACT MODULE INTERFACES
# --------------------------------------------------

def format_function_signature(node, indent=""):
    """Extract a function signature without its implementation."""

    lines = []

    for decorator in node.decorator_list:
        lines.append(
            f"{indent}@{ast.unparse(decorator)}"
        )

    prefix = (
        "async def"
        if isinstance(node, ast.AsyncFunctionDef)
        else "def"
    )

    signature = (
        f"{prefix} {node.name}"
        f"({ast.unparse(node.args)})"
    )

    if node.returns is not None:
        signature += f" -> {ast.unparse(node.returns)}"

    lines.append(f"{indent}{signature}: ...")

    return lines


def extract_module_interface(file_path: str, content: str) -> str:
    """
    Extract imports, class fields and function signatures.
    Function implementations are deliberately excluded.
    """

    tree = ast.parse(content, filename=file_path)

    output = [
        f"MODULE: {file_path}",
        "This is the interface of a previously generated module.",
    ]

    # Extract imports.
    imports = [
        node
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    output.append("\nIMPORTS:")

    if imports:
        for node in imports:
            output.append(ast.unparse(node))
    else:
        output.append("None")

    # Extract module-level variable names without their values.
    global_symbols = []

    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                global_symbols.append(ast.unparse(target))

        elif isinstance(node, ast.AnnAssign):
            global_symbols.append(
                f"{ast.unparse(node.target)}: "
                f"{ast.unparse(node.annotation)}"
            )

    output.append("\nMODULE-LEVEL SYMBOLS:")

    output.append(
        ", ".join(global_symbols) if global_symbols else "None"
    )

    # Extract classes and their fields.
    output.append("\nCLASSES:")

    classes = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    ]

    if not classes:
        output.append("None")

    for node in classes:

        bases = ", ".join(
            ast.unparse(base)
            for base in node.bases
        )

        header = f"class {node.name}"

        if bases:
            header += f"({bases})"

        output.append(f"{header}:")

        for member in node.body:

            if isinstance(member, (ast.Assign, ast.AnnAssign)):
                output.append(
                    f"    {ast.unparse(member)}"
                )

            elif isinstance(
                member,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                output.extend(
                    format_function_signature(
                        member,
                        indent="    "
                    )
                )

    # Extract top-level function signatures.
    output.append("\nFUNCTIONS:")

    functions = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]

    if not functions:
        output.append("None")

    for node in functions:
        output.extend(format_function_signature(node))

    return "\n".join(output)
# --------------------------------------------------
# 3.6 MODULE CONTEXT DEPENDENCIES
# --------------------------------------------------

CONTEXT_DEPENDENCIES = {
    "app/database.py": [],

    "app/models.py": [
        "app/database.py",
    ],

    "app/schemas.py": [],

    "app/crud.py": [
        "app/database.py",
        "app/models.py",
        "app/schemas.py",
    ],

    "app/security.py": [
        "app/database.py",
        "app/models.py",
        "app/crud.py",
    ],

    "app/routes.py": [
        "app/database.py",
        "app/models.py",
        "app/schemas.py",
        "app/crud.py",
        "app/security.py",
    ],

    "app/main.py": [
        "app/database.py",
        "app/models.py",
        "app/routes.py",
    ],
}


def build_generated_context(
    current_file: str,
    generated_interfaces: dict
) -> str:

    dependencies = CONTEXT_DEPENDENCIES.get(
        current_file,
        []
    )

    context_parts = []

    for dependency in dependencies:

        interface = generated_interfaces.get(dependency)

        if interface:
            context_parts.append(interface)

    if not context_parts:
        return "No previous module interfaces required."


    return "\n\n".join(context_parts)
def build_route_crud_instructions(project_dir: Path | None) -> str:
    """Build exact route-to-CRUD usage instructions from crud.py."""

    if project_dir is None:
        raise ValueError(
            "Route generation requires the generated CRUD module."
        )

    crud_path = Path(project_dir) / "app" / "crud.py"

    if not crud_path.is_file():
        raise FileNotFoundError(
            f"CRUD module is missing: {crud_path}"
        )

    tree = ast.parse(
        crud_path.read_text(encoding="utf-8-sig")
    )

    lines = [
        "MANDATORY: USE THE EXACT EXISTING CRUD INTERFACE.",
        "Do not invent, rename or guess CRUD classes or functions.",
        "Use only the classes and functions listed below.",
        "Never write crud.author, crud.book or guessed CRUD namespaces.",
        ""
    ]

    def parameters(function, remove_self=False):
        args = function.args.posonlyargs + function.args.args

        if remove_self and args and args[0].arg == "self":
            args = args[1:]

        return [arg.arg for arg in args]

    found_interface = False

    for node in tree.body:

        if isinstance(node, ast.ClassDef):

            found_interface = True

            initializer = next(
                (
                    member
                    for member in node.body
                    if isinstance(member, ast.FunctionDef)
                    and member.name == "__init__"
                ),
                None
            )

            constructor_args = (
                parameters(initializer, remove_self=True)
                if initializer else []
            )

            lines.append(f"CLASS: crud.{node.name}")

            lines.append(
                f"Instantiate using: crud.{node.name}"
                f"({', '.join(constructor_args)})"
            )

            lines.append("Available methods:")

            for member in node.body:

                if not isinstance(
                    member,
                    (ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    continue

                if member.name.startswith("_"):
                    continue

                if member.name == "__init__":
                    continue

                method_args = parameters(
                    member,
                    remove_self=True
                )

                lines.append(
                    f"  instance.{member.name}"
                    f"({', '.join(method_args)})"
                )

            lines.append("")

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):

            if node.name.startswith("_") or node.name == "get_db":
                continue

            found_interface = True

            function_args = parameters(node)

            lines.append(
                f"FUNCTION: crud.{node.name}"
                f"({', '.join(function_args)})"
            )

    if not found_interface:
        raise ValueError(
            "crud.py does not expose any usable CRUD interface."
        )

    lines.extend([
    "ROUTE IMPLEMENTATION RULES:",
    "- Instantiate service classes using the exact class names above.",
    "- Create service instances inside route handlers, not at module level.",
    "- Pass the request database session to constructors where listed.",
    "- Call methods through the instantiated service objects.",
    "- Pass only the arguments listed for each method.",
    "- Never pass db again to a method if the service already owns the database session.",
    "- Match positional and keyword arguments to the exact method signature.",
    "- Use only methods actually declared in crud.py.",
    "- Never perform database operations directly in routes.py.",
    "- Never duplicate CRUD implementations."
    ])

    return "\n".join(lines)

def validate_route_crud_contract(route_tree, crud_tree):
    """Validate CRUD constructor and method calls inside API routes."""

    violations = []
    def is_http_route_decorator(decorator):
        if isinstance(decorator, ast.Call):
            decorator = decorator.func

        return (
            isinstance(decorator, ast.Attribute)
            and decorator.attr in {
                "get",
                "post",
                "put",
                "patch",
                "delete",
                "options",
                "head",
                "api_route",
            }
        )
    crud_classes = {
        node.name: node
        for node in crud_tree.body
        if isinstance(node, ast.ClassDef)
    }

    crud_functions = {
        node.name: node
        for node in crud_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    def get_signature(owner, bound_method=False):
        is_class = isinstance(owner, ast.ClassDef)

        if is_class:
            initializer = next(
                (
                    node for node in owner.body
                    if isinstance(
                        node,
                        (ast.FunctionDef, ast.AsyncFunctionDef)
                    )
                    and node.name == "__init__"
                ),
                None
            )

            if initializer is None:
                return None

            owner = initializer
            initializer = next(
                (
                    node for node in owner.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == "__init__"
                ),
                None
            )

            if initializer is None:
                return None

            owner = initializer

        if not isinstance(
            owner, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            return None

        positional = (
            owner.args.posonlyargs + owner.args.args
        )

        if (
            (bound_method or is_class)
            and positional
            and positional[0].arg in ("self", "cls")
        ):
            positional = positional[1:]

        defaults_count = len(owner.args.defaults)
        required_positional = {
            arg.arg for arg in positional[:len(positional) - defaults_count]
        } if defaults_count else {arg.arg for arg in positional}

        required_keyword_only = {
            arg.arg
            for arg, default in zip(
                owner.args.kwonlyargs,
                owner.args.kw_defaults
            )
            if default is None
        }

        return {
            "positional": [arg.arg for arg in positional],
            "required": required_positional | required_keyword_only,
            "keyword_only": {
                arg.arg for arg in owner.args.kwonlyargs
            },
            "vararg": owner.args.vararg is not None,
            "kwarg": owner.args.kwarg is not None,
        }

    def check_call(call, owner, label, bound_method=False):
        signature = get_signature(owner, bound_method)

        if signature is None:
            return

        positional = signature["positional"]
        supplied = set()
        errors = []

        positional_count = sum(
            not isinstance(arg, ast.Starred)
            for arg in call.args
        )

        has_starred = any(
            isinstance(arg, ast.Starred)
            for arg in call.args
        )

        if (
            positional_count > len(positional)
            and not signature["vararg"]
            and not has_starred
        ):
            errors.append(
                f"too many positional arguments "
                f"({positional_count}, expected at most {len(positional)})"
            )

        for index, arg in enumerate(call.args):
            if isinstance(arg, ast.Starred):
                continue

            if index < len(positional):
                supplied.add(positional[index])

        for keyword in call.keywords:
            if keyword.arg is None:
                continue

            if keyword.arg in supplied:
                errors.append(
                    f"argument '{keyword.arg}' supplied more than once"
                )

            supplied.add(keyword.arg)

            if (
                keyword.arg not in positional
                and keyword.arg not in signature["keyword_only"]
                and not signature["kwarg"]
            ):
                errors.append(
                    f"unexpected keyword argument '{keyword.arg}'"
                )

        if not has_starred and not any(
            keyword.arg is None for keyword in call.keywords
        ):
            missing = signature["required"] - supplied

            if missing:
                errors.append(
                    "missing required arguments: "
                    + ", ".join(sorted(missing))
                )

        if errors:
            violations.append(
                f"{label}: " + "; ".join(errors)
            )

    # Service instances must not be created at module level.
    # Track module-level service instances so their method calls
    # can also be validated inside route handlers.
    module_service_variables = {}

    for node in route_tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        value = node.value

        if not (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and isinstance(value.func.value, ast.Name)
            and value.func.value.id == "crud"
        ):
            continue

        class_name = value.func.attr
        service_class = crud_classes.get(class_name)

        if service_class is None:
            continue

        check_call(
            value,
            service_class,
            f"module-level constructor crud.{class_name}"
        )

        violations.append(
            f"CRUD service '{class_name}' must be instantiated "
            "inside its route handler, not at module level."
        )

        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
        )

        for target in targets:
            if isinstance(target, ast.Name):
                module_service_variables[target.id] = (
                    class_name,
                    service_class
                )

    # Validate every API route independently.
    for handler in route_tree.body:
        if not isinstance(
            handler, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue

        if not any(
            is_http_route_decorator(decorator)
            for decorator in handler.decorator_list
        ):
            continue

        service_variables = dict(module_service_variables)

        # Identify service instances created inside this handler.
        for node in ast.walk(handler):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue

            value = node.value

            if not (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Attribute)
                and isinstance(value.func.value, ast.Name)
                and value.func.value.id == "crud"
            ):
                continue

            class_name = value.func.attr
            service_class = crud_classes.get(class_name)

            if service_class is None:
                continue

            check_call(
                value,
                service_class,
                f"{handler.name}: constructor crud.{class_name}"
            )

            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
            )

            for target in targets:
                if isinstance(target, ast.Name):
                    service_variables[target.id] = (
                        class_name,
                        service_class
                    )

        # Validate every CRUD call made by this handler.
        for node in ast.walk(handler):
            if not isinstance(node, ast.Call):
                continue

            func = node.func

            # service.method(...)
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in service_variables
            ):
                class_name, service_class = service_variables[
                    func.value.id
                ]

                method = next(
                    (
                        member for member in service_class.body
                        if isinstance(
                            member,
                            (ast.FunctionDef, ast.AsyncFunctionDef)
                        )
                        and member.name == func.attr
                    ),
                    None
                )

                if method is not None:
                    check_call(
                        node,
                        method,
                        f"{handler.name}: "
                        f"{class_name}.{func.attr}",
                        bound_method=True
                    )

            # crud.Class(db).method(...)
            elif (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Call)
                and isinstance(func.value.func, ast.Attribute)
                and isinstance(func.value.func.value, ast.Name)
                and func.value.func.value.id == "crud"
            ):
                class_name = func.value.func.attr
                service_class = crud_classes.get(class_name)

                if service_class is not None:
                    method = next(
                        (
                            member for member in service_class.body
                            if isinstance(
                                member,
                                (ast.FunctionDef, ast.AsyncFunctionDef)
                            )
                            and member.name == func.attr
                        ),
                        None
                    )

                    if method is not None:
                        check_call(
                            node,
                            method,
                            f"{handler.name}: "
                            f"{class_name}.{func.attr}",
                            bound_method=True
                        )

            # crud.function(...)
            elif (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "crud"
                and func.attr in crud_functions
            ):
                check_call(
                    node,
                    crud_functions[func.attr],
                    f"{handler.name}: crud.{func.attr}"
                )

    return violations

# --------------------------------------------------
# 3.7 BUILD COMPACT FILE-SPECIFIC PROJECT CONTEXT
# --------------------------------------------------

FILE_TASK_KEYWORDS = {
    "app/database.py": (
        "database", "sqlite", "sqlalchemy", "session",
        "engine", "connection", "storage", "persistence"
    ),
    "app/models.py": (
        "model", "entity", "entities", "relationship",
        "foreign key", "orm", "table"
    ),
    "app/schemas.py": (
        "schema", "pydantic", "validation",
        "request", "response", "input", "output"
    ),
    "app/crud.py": (
        "crud", "data access", "query", "create",
        "read", "update", "delete", "note", "notes",
        "user", "ownership"
    ),
    "app/security.py": (
        "security", "authentication", "authorization",
        "password", "hash", "jwt", "token",
        "login", "register", "credential"
    ),
    "app/routes.py": (
        "route", "endpoint", "api", "fastapi",
        "note", "notes", "login", "register",
        "authentication", "ownership", "user"
    ),
    "app/main.py": (
        "main", "application", "startup", "router",
        "entry point", "initialize", "initialization"
    ),
}


FILE_ARCHITECTURE_PATHS = {
    "app/database.py": [
        "app/database.py",
    ],
    "app/models.py": [
        "app/database.py",
        "app/models.py",
    ],
    "app/schemas.py": [
        "app/schemas.py",
    ],
    "app/crud.py": [
        "app/database.py",
        "app/models.py",
        "app/schemas.py",
        "app/crud.py",
    ],
    "app/security.py": [
        "app/database.py",
        "app/models.py",
        "app/crud.py",
        "app/security.py",
    ],
    "app/routes.py": [
        "app/database.py",
        "app/models.py",
        "app/schemas.py",
        "app/crud.py",
        "app/security.py",
        "app/routes.py",
    ],
    "app/main.py": [
        "app/database.py",
        "app/models.py",
        "app/routes.py",
        "app/main.py",
    ],
}


def build_file_specific_context(
    plan,
    architecture,
    file_path: str
) -> str:

    # 1. Find tasks relevant to this module.
    keywords = FILE_TASK_KEYWORDS.get(file_path, ())

    relevant_ids = set()

    for task in plan.tasks:

        searchable_text = " ".join([
            task.title,
            task.description,
            *task.acceptance_criteria
        ]).lower()

        if any(keyword in searchable_text for keyword in keywords):
            relevant_ids.add(task.id)

    # 2. Include prerequisite tasks.
    task_lookup = {
        task.id: task
        for task in plan.tasks
    }

    pending = list(relevant_ids)

    while pending:

        task_id = pending.pop()
        task = task_lookup.get(task_id)

        if task is None:
            continue

        for dependency in task.depends_on:

            if dependency not in relevant_ids:
                relevant_ids.add(dependency)
                pending.append(dependency)

    # 3. Preserve all tasks if keyword matching finds none.
    if not relevant_ids:
        relevant_ids = {
            task.id
            for task in plan.tasks
        }

    relevant_tasks = [
        task.model_dump()
        for task in plan.tasks
        if task.id in relevant_ids
    ]

    # 4. Include only relevant module specifications.
    required_paths = set(
        FILE_ARCHITECTURE_PATHS.get(
            file_path,
            [file_path]
        )
    )

    module_specs = [
        spec.model_dump()
        for spec in architecture.file_structure
        if spec.path in required_paths
    ]

    # 5. Select database entities relevant to this module.
    if file_path == "app/security.py":

        entities = [
            entity.model_dump()
            for entity in architecture.database_entities
            if entity.name.lower() == "user"
        ]

    elif file_path == "app/schemas.py":

        entities = [
            {
                "name": entity.name,
                "fields": entity.fields
            }
            for entity in architecture.database_entities
        ]

    elif file_path in {
        "app/models.py",
        "app/crud.py",
        "app/routes.py"
    }:

        entities = [
            entity.model_dump()
            for entity in architecture.database_entities
        ]

    else:
        entities = []

    # 6. Select API endpoints relevant to this module.
    if file_path in {
        "app/routes.py",
        "app/crud.py"
    }:

        endpoints = [
            endpoint.model_dump()
            for endpoint in architecture.api_endpoints
        ]

    elif file_path == "app/security.py":

        endpoints = [
            endpoint.model_dump()
            for endpoint in architecture.api_endpoints
            if endpoint.path.startswith("/auth/")
        ]

    else:
        endpoints = []

    # 7. Build a compact payload.
    payload = {
        "project_context": {
            "project_name": plan.project_name,
            "objective": plan.objective,
            "original_user_requirements": getattr(
                plan, "source_requirement", ""
            ),
            "assumptions": plan.assumptions,
            "technology_stack": architecture.technology_stack,
            "required_database_fields": {
                entity.name: entity.fields
                for entity in architecture.database_entities
            },
        },
        "current_file": file_path,
        "relevant_development_tasks": relevant_tasks,
        "relevant_module_architecture": module_specs,
        "database_entities": entities,
        "api_endpoints": endpoints,
        "design_decisions": architecture.design_decisions,
    }

    return json.dumps(
        payload,
        indent=2,
        ensure_ascii=False
    )

def validate_generated_models(content: str, architecture):
    """Validate generated ORM models against the approved architecture."""

    tree = ast.parse(content)

    expected_entities = {
        entity.name: entity
        for entity in architecture.database_entities
    }

    # Identify SQLAlchemy model classes by __tablename__.
    model_classes = {}

    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue

        has_table_name = any(
            isinstance(statement, (ast.Assign, ast.AnnAssign))
            and any(
                isinstance(target, ast.Name)
                and target.id == "__tablename__"
                for target in (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                )
            )
            for statement in node.body
        )

        if has_table_name:
            model_classes[node.name] = node

    actual_names = set(model_classes)
    expected_names = set(expected_entities)

    errors = []

    if actual_names != expected_names:
        errors.append(
            f"Entity mismatch. Missing: "
            f"{expected_names - actual_names}; "
            f"Unexpected: {actual_names - expected_names}"
        )

    actual_tables = {}

    for name, node in model_classes.items():
        for statement in node.body:
            if not isinstance(statement, ast.Assign):
                continue

            if (
                len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)
                and statement.targets[0].id == "__tablename__"
                and isinstance(statement.value, ast.Constant)
            ):
                actual_tables[name] = statement.value.value

    # Inspect every entity's columns and relationships.
    for entity_name, entity in expected_entities.items():

        node = model_classes.get(entity_name)

        if node is None:
            continue

        actual_columns = set()
        actual_relationships = {}

        for statement in node.body:

            target = None
            value = None

            if isinstance(statement, ast.Assign):
                if len(statement.targets) == 1:
                    target = statement.targets[0]
                    value = statement.value

            elif isinstance(statement, ast.AnnAssign):
                target = statement.target
                value = statement.value

            if not isinstance(target, ast.Name):
                continue

            if not isinstance(value, ast.Call):
                continue

            function = value.func

            function_name = (
                function.id
                if isinstance(function, ast.Name)
                else function.attr
                if isinstance(function, ast.Attribute)
                else ""
            )

            if function_name in {"Column", "mapped_column"}:
                actual_columns.add(target.id)

            elif function_name == "relationship":

                target_entity = None

                if (
                    value.args
                    and isinstance(value.args[0], ast.Constant)
                    and isinstance(value.args[0].value, str)
                ):
                    target_entity = value.args[0].value

                back_populates = None

                for keyword in value.keywords:
                    if (
                        keyword.arg == "back_populates"
                        and isinstance(keyword.value, ast.Constant)
                    ):
                        back_populates = keyword.value.value

                actual_relationships[target.id] = (
                    target_entity,
                    back_populates
                )

        expected_columns = set(entity.fields)

        if actual_columns != expected_columns:
            errors.append(
                f"{entity_name} columns mismatch. "
                f"Missing: {expected_columns - actual_columns}; "
                f"Unexpected: {actual_columns - expected_columns}"
            )

        expected_relationships = {
            relationship.name: (
                relationship.target_entity,
                relationship.back_populates
            )
            for relationship in entity.relationships
        }

        if actual_relationships != expected_relationships:
            errors.append(
                f"{entity_name} relationships mismatch. "
                f"Expected: {expected_relationships}; "
                f"Actual: {actual_relationships}"
            )

        # Check foreign-key definitions.

        # Check foreign-key definitions.
        for relationship in entity.relationships:

            if not relationship.foreign_key:
                continue

            column_statement = next(
                (
                    statement
                    for statement in node.body
                    if isinstance(statement, (ast.Assign, ast.AnnAssign))
                    and any(
                        isinstance(target, ast.Name)
                        and target.id == relationship.foreign_key
                        for target in (
                            statement.targets
                            if isinstance(statement, ast.Assign)
                            else [statement.target]
                        )
                    )
                ),
                None
            )

            target_table = actual_tables.get(
                relationship.target_entity
            )

            expected_reference = (
                f"{target_table}.id"
                if target_table
                else None
            )

            foreign_key_valid = False

            if column_statement and expected_reference:

                column_value = (
                    column_statement.value
                    if isinstance(column_statement, ast.Assign)
                    else column_statement.value
                )

                if column_value is not None:
                    for child in ast.walk(column_value):
                        if (
                            isinstance(child, ast.Call)
                            and isinstance(child.func, ast.Name)
                            and child.func.id == "ForeignKey"
                            and child.args
                            and isinstance(child.args[0], ast.Constant)
                            and child.args[0].value == expected_reference
                        ):
                            foreign_key_valid = True
                            break

            if not foreign_key_valid:
                errors.append(
                    f"{entity_name}.{relationship.foreign_key} "
                    f"must reference {expected_reference}."
                )


    if errors:
        raise ValueError(
            "Generated models violate the approved architecture:\n- "
            + "\n- ".join(errors)
        )

    return True

# --------------------------------------------------
# 4. GENERATE ONE FILE WITH SHARED CONTEXT
# --------------------------------------------------

_ALLOWED_PARAMETER_DEFAULT_CALLS = {
    "Depends", "Query", "Path", "Body", "Header", "Cookie", "Form", "File",
    "Security",
}


def route_completeness_violations(tree, architecture) -> list[str]:
    """Check routes.py against the approved endpoints.

    Parameter names inside braces are ignored, so /books/{id} matches
    /books/{book_id}. An APIRouter(prefix="/x") prefix is honoured.
    """

    violations = []

    def normalize(path: str) -> str:
        path = re.sub(r"\{[^}]*\}", "{}", str(path))
        return "/" + path.strip("/") if path.strip("/") else "/"

    # Prefix of the router, if any.
    prefix = ""
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "APIRouter"
        ):
            for keyword in node.keywords:
                if (
                    keyword.arg == "prefix"
                    and isinstance(keyword.value, ast.Constant)
                    and isinstance(keyword.value.value, str)
                ):
                    prefix = keyword.value.value

    declared = set()

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        is_route = False

        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr.upper()
                in {"GET", "POST", "PUT", "PATCH", "DELETE"}
                and decorator.args
                and isinstance(decorator.args[0], ast.Constant)
                and isinstance(decorator.args[0].value, str)
            ):
                is_route = True
                declared.add((
                    decorator.func.attr.upper(),
                    normalize(prefix + decorator.args[0].value),
                ))

        if not is_route:
            continue

        # A call as default value runs at import time and usually crashes
        # (for example schemas.AuthorCreate() without its required fields).
        arguments = node.args
        defaults = list(arguments.defaults) + [
            item for item in arguments.kw_defaults if item is not None
        ]

        for default in defaults:
            if not isinstance(default, ast.Call):
                continue

            func = default.func
            call_name = (
                func.id if isinstance(func, ast.Name)
                else func.attr if isinstance(func, ast.Attribute)
                else ""
            )

            if call_name not in _ALLOWED_PARAMETER_DEFAULT_CALLS:
                violations.append(
                    f"Route handler {node.name}() uses a call "
                    f"({call_name or 'expression'}(...)) as a parameter "
                    "default. Declare request bodies as plain annotated "
                    "parameters, for example payload: schemas.XCreate, "
                    "and use Depends(...) only for dependencies."
                )

    endpoints = getattr(architecture, "api_endpoints", None) or []
    expected = {}

    for endpoint in endpoints:
        if isinstance(endpoint, dict):
            method = str(endpoint.get("method", "")).upper()
            path = str(endpoint.get("path", ""))
        else:
            method = str(getattr(endpoint, "method", "")).upper()
            path = str(getattr(endpoint, "path", ""))

        if method and path:
            expected[(method, normalize(path))] = f"{method} {path}"

    if expected:
        missing = [
            label for key, label in expected.items() if key not in declared
        ]
        extra = sorted(
            f"{method} {path}"
            for method, path in declared - set(expected)
        )

        if missing:
            violations.append(
                "routes.py is incomplete. Missing approved endpoints: "
                + ", ".join(missing)
                + ". Implement every approved endpoint."
            )

        if extra:
            violations.append(
                "routes.py declares endpoints that were not approved: "
                + ", ".join(extra)
                + ". Remove them."
            )

    return violations


def validate_file_responsibility(
    content: str,
    file_path: str,
    project_dir: Path | None = None,
    architecture=None,
    plan=None,
):
    """Validate module responsibilities, interfaces and feature coverage."""

    tree = ast.parse(content, filename=file_path)
    violations = []

    def assigned_names(target):
        if isinstance(target, ast.Name):
            return {target.id}

        if isinstance(target, (ast.Tuple, ast.List)):
            result = set()

            for item in target.elts:
                result.update(assigned_names(item))

            return result

        return set()

    def module_symbols(module_tree):
        symbols = set()

        for node in module_tree.body:

            if isinstance(
                node,
                (
                    ast.ClassDef,
                    ast.FunctionDef,
                    ast.AsyncFunctionDef
                )
            ):
                symbols.add(node.name)

            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    symbols.update(assigned_names(target))

            elif isinstance(node, ast.AnnAssign):
                symbols.update(assigned_names(node.target))

            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    symbols.add(
                        alias.asname or alias.name.split(".")[0]
                    )

        return symbols

    def has_model_table(node):
        if not isinstance(node, ast.ClassDef):
            return False

        return any(
            isinstance(statement, (ast.Assign, ast.AnnAssign))
            and any(
                isinstance(target, ast.Name)
                and target.id == "__tablename__"
                for target in (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                )
            )
            for statement in node.body
        )

    def is_http_route_decorator(node):
        if not isinstance(node, (ast.Call, ast.Attribute)):
            return False

        func = node.func if isinstance(node, ast.Call) else node

        return (
            isinstance(func, ast.Attribute)
            and func.attr.upper() in {
                "GET", "POST", "PUT", "PATCH", "DELETE"
            }
        )

    def has_assignment(name, call_name=None):
        for node in tree.body:
            targets = []
            value = None

            if isinstance(node, ast.Assign):
                targets = node.targets
                value = node.value

            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
                value = node.value

            if any(
                isinstance(target, ast.Name)
                and target.id == name
                for target in targets
            ):
                if call_name is None:
                    return True

                if (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == call_name
                ):
                    return True

        return False

    def class_method_names(cls):
        return {
            node.name
            for node in cls.body
            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            )
        }

    top_names = module_symbols(tree)

    classes = [
        node for node in tree.body
        if isinstance(node, ast.ClassDef)
    ]

    # --------------------------------------------------
    # DATABASE
    # --------------------------------------------------

    if file_path == "app/database.py":

        required = {
            "Base",
            "engine",
            "SessionLocal",
            "get_db"
        }

        missing = required - top_names

        if missing:
            violations.append(
                f"database.py is missing required interfaces: "
                f"{sorted(missing)}"
            )

        for cls in classes:

            if has_model_table(cls):
                violations.append(
                    f"ORM model '{cls.name}' belongs in models.py."
                )

            if any(
                "BaseModel" in ast.unparse(base)
                for base in cls.bases
            ):
                violations.append(
                    f"Pydantic schema '{cls.name}' belongs in schemas.py."
                )

    # --------------------------------------------------
    # MODELS
    # --------------------------------------------------

    elif file_path == "app/models.py":

        imports_shared_base = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "app.database"
            and any(
                alias.name == "Base"
                for alias in node.names
            )
            for node in tree.body
        )

        if not imports_shared_base:
            violations.append(
                "models.py must import Base from app.database."
            )

        if has_assignment("Base"):
            violations.append(
                "models.py must not create or redefine Base."
            )

        if not any(has_model_table(cls) for cls in classes):
            violations.append(
                "models.py must define SQLAlchemy ORM entities."
            )

    # --------------------------------------------------
    # SCHEMAS
    # --------------------------------------------------

    elif file_path == "app/schemas.py":

        has_base_model_import = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "pydantic"
            and any(
                alias.name == "BaseModel"
                for alias in node.names
            )
            for node in tree.body
        )

        if not has_base_model_import:
            violations.append(
                "schemas.py must import BaseModel from pydantic."
            )

        for cls in classes:

            for base in cls.bases:
                if (
                    isinstance(base, ast.Call)
                    and isinstance(base.func, ast.Name)
                    and base.func.id == "ConfigDict"
                ):
                    violations.append(
                        f"{cls.name} incorrectly uses ConfigDict "
                        "as a parent class. Use model_config instead."
                    )

            if has_model_table(cls):
                violations.append(
                    f"ORM model '{cls.name}' belongs in models.py."
                )

    # --------------------------------------------------
    # CRUD
    # --------------------------------------------------

    elif file_path == "app/crud.py":

        # CRUD can use module-level functions or service classes.
        # ORM models and Pydantic schemas must use module namespaces.

                # Database infrastructure belongs exclusively in database.py.
        forbidden_database_symbols = {
            "Base",
            "engine",
            "SessionLocal",
            "get_db"
        }

        duplicated = forbidden_database_symbols.intersection(
            top_names
        )

        if duplicated:
            violations.append(
                "crud.py must use shared database infrastructure "
                "from app.database. It must not define: "
                f"{sorted(duplicated)}"
            )

        forbidden_database_imports = {
            "create_engine",
            "create_async_engine",
            "declarative_base",
            "sessionmaker",
            "async_sessionmaker"
        }

        for node in ast.walk(tree):

            if isinstance(node, ast.ImportFrom):

                imported = {
                    alias.name for alias in node.names
                }

                duplicated_imports = (
                    imported & forbidden_database_imports
                )

                if duplicated_imports:
                    violations.append(
                        "crud.py must not create database engines, "
                        "bases or session factories. Forbidden imports: "
                        f"{sorted(duplicated_imports)}"
                    )
        namespace_imports = set()

        for node in tree.body:

            if isinstance(node, ast.ImportFrom):

                if node.module == "app":
                    namespace_imports.update(
                        alias.asname or alias.name
                        for alias in node.names
                    )

                elif node.module in {
                    "app.models",
                    "app.schemas"
                }:
                    violations.append(
                        f"crud.py must use module namespaces, not "
                        f"direct imports from {node.module}."
                    )

        for required in ("models", "schemas"):

            if required not in namespace_imports:
                violations.append(
                    f"crud.py must import {required} from app."
                )

        # Validate ORM and schema references.
        if project_dir is not None:

            model_path = Path(project_dir) / "app" / "models.py"
            schema_path = Path(project_dir) / "app" / "schemas.py"

            if model_path.is_file() and schema_path.is_file():

                model_names = {
                    node.name
                    for node in ast.parse(
                        model_path.read_text(
                            encoding="utf-8-sig"
                        )
                    ).body
                    if isinstance(node, ast.ClassDef)
                }

                schema_names = {
                    node.name
                    for node in ast.parse(
                        schema_path.read_text(
                            encoding="utf-8-sig"
                        )
                    ).body
                    if isinstance(node, ast.ClassDef)
                }

                for node in ast.walk(tree):

                    if (
                        isinstance(node, ast.Name)
                        and node.id in model_names | schema_names
                    ):
                        violations.append(
                            f"Unqualified model/schema reference: "
                            f"{node.id}"
                        )

        # CRUD must not depend on FastAPI.
        for node in ast.walk(tree):

            if isinstance(node, ast.ImportFrom):

                if (
                    node.module
                    and node.module.startswith("fastapi")
                ):
                    violations.append(
                        "crud.py must not import FastAPI."
                    )
                    break

        # ORM models belong exclusively in models.py.
        for cls in classes:

            if has_model_table(cls):
                violations.append(
                    f"crud.py must not define ORM model '{cls.name}'."
                )

        # CRUD must not declare HTTP endpoints.
        for node in ast.walk(tree):

            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                if any(
                    is_http_route_decorator(decorator)
                    for decorator in node.decorator_list
                ):
                    violations.append(
                        f"Route '{node.name}' belongs in routes.py."
                    )

    # --------------------------------------------------
    # ROUTES
    # --------------------------------------------------

    elif file_path == "app/routes.py":

        # Routes must contain endpoint functions only.
        route_classes = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
        ]

        if route_classes:
            violations.append(
                "routes.py must not define classes. "
                "Move CRUD and service classes to crud.py. "
                f"Found: {[cls.name for cls in route_classes]}"
            )

        # Routes must not perform direct database operations.
        forbidden_db_methods = {
            "query",
            "add",
            "add_all",
            "commit",
            "rollback",
            "delete",
            "flush",
            "merge",
            "refresh",
            "execute",
            "scalars",
        }

        for node in ast.walk(tree):

            if not isinstance(node, ast.Call):
                continue

            func = node.func

            # FastAPI HTTP decorators are not database operations.
            is_router_http_method = (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "router"
                and func.attr.upper() in {
                    "GET", "POST", "PUT", "PATCH", "DELETE"
                }
            )

            if is_router_http_method:
                continue

            if (
                isinstance(func, ast.Attribute)
                and func.attr in forbidden_db_methods
            ):
                violations.append(
                    "routes.py must not perform database operations "
                    f"directly (.{func.attr}()). "
                    "Use functions or service classes from app.crud."
                )
                break

        violations.extend(
            route_completeness_violations(tree, architecture)
        )

        # Require an APIRouter.
        if not has_assignment("router", "APIRouter"):
            violations.append(
                "routes.py must define router = APIRouter()."
            )

        if has_assignment("app", "FastAPI"):
            violations.append(
                "routes.py must not create a FastAPI application."
            )

        # Do not allow local database dependencies.
        local_functions = {
            node.name
            for node in tree.body
            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            )
        }

        if "get_db" in local_functions:
            violations.append(
                "routes.py must not define its own get_db dependency."
            )

        if {"SessionLocal", "engine"}.intersection(top_names):
            violations.append(
                "routes.py must not define database infrastructure."
            )

        # Require the shared database dependency.
        database_imported = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "app.database"
            and any(
                alias.name == "get_db"
                for alias in node.names
            )
            for node in tree.body
        )

        if not database_imported:
            violations.append(
                "routes.py must import get_db from app.database."
            )

        # Require module-qualified CRUD and schema imports.
        namespace_imports = set()

        for node in tree.body:

            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "app"
            ):
                namespace_imports.update(
                    alias.asname or alias.name
                    for alias in node.names
                )

            if (
                isinstance(node, ast.ImportFrom)
                and node.module in {
                    "app.crud",
                    "app.schemas",
                    "app.models"
                }
            ):
                violations.append(
                    f"Use module-qualified references instead of "
                    f"direct imports from {node.module}."
                )

        for required in ("crud", "schemas"):

            if required not in namespace_imports:
                violations.append(
                    f"routes.py must import '{required}' "
                    "using 'from app import crud, schemas'."
                )

        # Validate CRUD function and service class references.
        if project_dir is not None:

            crud_path = Path(project_dir) / "app" / "crud.py"

            if crud_path.is_file():

                try:
                    crud_tree = ast.parse(
                        crud_path.read_text(
                            encoding="utf-8-sig"
                        )
                    )

                    crud_symbols = module_symbols(crud_tree)

                    crud_top_level = {
                        node.name: node
                        for node in crud_tree.body
                        if isinstance(
                            node,
                            (
                                ast.ClassDef,
                                ast.FunctionDef,
                                ast.AsyncFunctionDef
                            )
                        )
                    }

                    crud_classes = {
                        node.name: node
                        for node in crud_tree.body
                        if isinstance(node, ast.ClassDef)
                    }
                    violations.extend(
                        validate_route_crud_contract(tree, crud_tree)
                    )

                    # Validate calls to module-level CRUD functions
                    # and class-based CRUD services.
                    for node in ast.walk(tree):

                        if not isinstance(node, ast.Call):
                            continue

                        func = node.func

                        # Pattern:
                        # crud.create_author(db, author)
                        #
                        # Also allows:
                        # crud.CRUDAuthor(db)

                        if (
                            isinstance(func, ast.Attribute)
                            and isinstance(func.value, ast.Name)
                            and func.value.id == "crud"
                        ):
                            member = crud_top_level.get(func.attr)

                            if member is None:
                                violations.append(
                                    f"routes.py calls or references "
                                    f"'crud.{func.attr}', but it does "
                                    "not exist in crud.py."
                                )

                            elif not isinstance(
                                member,
                                (
                                    ast.FunctionDef,
                                    ast.AsyncFunctionDef,
                                    ast.ClassDef
                                )
                            ):
                                violations.append(
                                    f"'crud.{func.attr}' is not a "
                                    "callable CRUD function or class."
                                )

                        # Pattern:
                        # crud.CRUDAuthor(db).create_author(author)
                        #
                        # Validate both the service class and
                        # the requested method.
                        elif (
                            isinstance(func, ast.Attribute)
                            and isinstance(func.value, ast.Call)
                            and isinstance(
                                func.value.func,
                                ast.Attribute
                            )
                            and isinstance(
                                func.value.func.value,
                                ast.Name
                            )
                            and func.value.func.value.id == "crud"
                        ):

                            class_name = func.value.func.attr
                            method_name = func.attr

                            service_class = crud_classes.get(class_name)

                            if service_class is None:
                                violations.append(
                                    f"routes.py tries to instantiate "
                                    f"'crud.{class_name}', but that "
                                    "class does not exist in crud.py."
                                )

                            elif method_name not in class_method_names(
                                service_class
                            ):
                                violations.append(
                                    f"CRUD method "
                                    f"'{class_name}.{method_name}' "
                                    "does not exist in crud.py."
                                )

                    # Route handlers must not call CRUD functions
                    # through unqualified names.
                    crud_functions = {
                        node.name
                        for node in crud_tree.body
                        if isinstance(
                            node,
                            (ast.FunctionDef, ast.AsyncFunctionDef)
                        )
                    }

                    route_names = {
                        node.name
                        for node in tree.body
                        if isinstance(node, ast.FunctionDef)
                        and any(
                            is_http_route_decorator(decorator)
                            for decorator in node.decorator_list
                        )
                    }

                    for node in ast.walk(tree):

                        if (
                            isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Name)
                            and node.func.id in crud_functions
                        ):
                            violations.append(
                                f"CRUD function '{node.func.id}' must "
                                "be called through the crud namespace."
                            )

                            if node.func.id in route_names:
                                violations.append(
                                    f"Route handler '{node.func.id}' "
                                    "must not call itself."
                                )

                except (OSError, SyntaxError) as exc:
                    violations.append(
                        f"Could not validate CRUD interfaces: {exc}"
                    )

        # Every endpoint must use router decorators.
        for node in ast.walk(tree):

            if not isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                continue

            for decorator in node.decorator_list:

                if not is_http_route_decorator(decorator):
                    continue

                func = (
                    decorator.func
                    if isinstance(decorator, ast.Call)
                    else decorator
                )

                if (
                    not isinstance(func, ast.Attribute)
                    or not isinstance(func.value, ast.Name)
                    or func.value.id != "router"
                ):
                    violations.append(
                        f"Route '{node.name}' must use router decorators."
                    )

    # --------------------------------------------------
    # MAIN
    # --------------------------------------------------

    elif file_path == "app/main.py":

        if not has_assignment("app", "FastAPI"):
            violations.append(
                "main.py must define app = FastAPI()."
            )

        includes_router = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "app"
            and node.func.attr == "include_router"
            for node in ast.walk(tree)
        )

        if not includes_router:
            violations.append(
                "main.py must include the router from app.routes."
            )

        for node in ast.walk(tree):

            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                if any(
                    is_http_route_decorator(decorator)
                    for decorator in node.decorator_list
                ):
                    violations.append(
                        f"Endpoint '{node.name}' belongs in routes.py."
                    )

    # --------------------------------------------------
    # CHECK INTERNAL IMPORTS AND MODULE ATTRIBUTES
    # --------------------------------------------------

    if project_dir is not None:

        app_dir = Path(project_dir) / "app"
        module_aliases = {}

        def resolve_app_module(module_name):

            relative = module_name[4:].split(".")
            module_path = app_dir.joinpath(*relative)

            target = module_path.with_suffix(".py")

            if not target.is_file():
                target = module_path / "__init__.py"

            return target if target.is_file() else None

        for node in tree.body:

            if isinstance(node, ast.ImportFrom):

                module = node.module or ""

                if module == "app":

                    for alias in node.names:

                        target = resolve_app_module(
                            f"app.{alias.name}"
                        )

                        if target is None:
                            violations.append(
                                f"Imported app module '{alias.name}' "
                                "does not exist."
                            )

                        else:
                            module_aliases[
                                alias.asname or alias.name
                            ] = target

                elif module.startswith("app."):

                    target = resolve_app_module(module)

                    if target is None:
                        violations.append(
                            f"Imported module '{module}' does not exist."
                        )
                        continue

                    try:
                        sibling_tree = ast.parse(
                            target.read_text(
                                encoding="utf-8-sig"
                            )
                        )

                        sibling_symbols = module_symbols(sibling_tree)

                        for alias in node.names:

                            if (
                                alias.name != "*"
                                and alias.name not in sibling_symbols
                            ):
                                violations.append(
                                    f"Imported symbol '{alias.name}' "
                                    f"does not exist in '{module}'."
                                )

                    except (OSError, SyntaxError) as exc:
                        violations.append(
                            f"Cannot validate import '{module}': {exc}"
                        )

            elif isinstance(node, ast.Import):

                for alias in node.names:

                    if not alias.name.startswith("app."):
                        continue

                    target = resolve_app_module(alias.name)

                    if target is None:
                        violations.append(
                            f"Imported module '{alias.name}' does not exist."
                        )
                        continue

                    if alias.asname:
                        module_aliases[alias.asname] = target

        # Validate module-qualified references such as:
        # crud.create_author
        # crud.CRUDAuthor
        # schemas.AuthorCreate
        # models.Book

        for node in ast.walk(tree):

            if not (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
            ):
                continue

            alias_name = node.value.id
            target = module_aliases.get(alias_name)

            if target is None:
                continue

            try:
                sibling_tree = ast.parse(
                    target.read_text(
                        encoding="utf-8-sig"
                    )
                )

                sibling_symbols = module_symbols(sibling_tree)

                if node.attr not in sibling_symbols:
                    violations.append(
                        f"Referenced symbol '{alias_name}.{node.attr}' "
                        f"does not exist in {target.name}."
                    )

            except (OSError, SyntaxError) as exc:
                violations.append(
                    f"Cannot validate reference '{alias_name}.{node.attr}': "
                    f"{exc}"
                )

    # --------------------------------------------------
    # FINAL RESULT
    # --------------------------------------------------


    # --------------------------------------------------
    # FEATURE-AWARE CHECKS (driven by architecture)
    # --------------------------------------------------
    if architecture is not None and file_path in {"app/crud.py", "app/routes.py"}:

        expected_endpoints = getattr(architecture, "api_endpoints", None) or []
        if not expected_endpoints and isinstance(architecture, dict):
            expected_endpoints = architecture.get("api_endpoints", [])

        # Normalise to simple list of dicts
        if expected_endpoints and hasattr(expected_endpoints[0], "model_dump"):
            expected_endpoints = [ep.model_dump() for ep in expected_endpoints]

        required_ops = set()
        for ep in expected_endpoints:
            method = (ep.get("method") or "").upper()
            path = ep.get("path") or ""
            # crude but effective operation extraction
            if method == "POST" and "author" in path.lower():
                required_ops.add("create_author")
            elif method == "GET" and path.rstrip("/").endswith("authors"):
                required_ops.add("list_authors")
            elif method == "GET" and "{author" in path.lower():
                required_ops.add("get_author")
            elif method == "POST" and "book" in path.lower():
                required_ops.add("create_book")
            elif method == "GET" and path.rstrip("/").endswith("books"):
                required_ops.add("list_books")
            elif method == "GET" and "{book" in path.lower():
                required_ops.add("get_book")
            elif method == "PUT" and "book" in path.lower():
                required_ops.add("update_book")
            elif method == "DELETE" and "book" in path.lower():
                required_ops.add("delete_book")

        # Also look at original requirements text for uniqueness / filtering hints
        req_parts = []

        # Original user requirements are authoritative.
        if plan is not None:
            req_parts.append(
                getattr(plan, "source_requirement", "") or ""
            )

            for constraint in getattr(
                plan, "explicit_constraints", []
            ):
                if hasattr(constraint, "model_dump"):
                    constraint = constraint.model_dump(
                        exclude_none=True
                    )

                if isinstance(constraint, dict):
                    req_parts.append(
                        str(constraint.get("source_text", ""))
                    )

        if hasattr(architecture, "design_decisions"):
            req_parts.extend(
                str(item)
                for item in (architecture.design_decisions or [])
            )

        if hasattr(architecture, "architecture_summary"):
            req_parts.append(architecture.architecture_summary)

        if isinstance(architecture, dict):
            req_parts.append(
                str(architecture.get("architecture_summary", ""))
            )
            req_parts.append(
                str(architecture.get("design_decisions", ""))
            )

        req_text = " ".join(req_parts)

        # Lower-case for matching
        req_lower = req_text.lower()
        source_lower = content.lower()

        if file_path == "app/crud.py":
            # Check that required CRUD methods exist on some class
            defined_methods = set()
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    for member in node.body:
                        if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            defined_methods.add(member.name)

            for op in required_ops:
                # allow slight naming variation
                candidates = {op, op.replace("list_", "get_all_"), op.replace("list_", "get_")}
                if not candidates.intersection(defined_methods):
                    # Only warn for the most critical ones
                    if op in {"create_book", "create_author", "list_books", "get_book"}:
                        violations.append(
                            f"crud.py is missing a required operation related to '{op}'. "
                            f"Defined methods: {sorted(defined_methods)}"
                        )

            # Uniqueness / domain exception (generic)
            has_domain_exc = any(
                isinstance(node, ast.ClassDef)
                and (
                    "Error" in node.name
                    or "Exception" in node.name
                    or "Duplicate" in node.name
                )
                for node in tree.body
            )
            # Look for IntegrityError handling + rollback pattern
            has_integrity = "IntegrityError" in content
            has_rollback = ".rollback()" in content or "db.rollback" in content

            if ("unique" in req_lower or "isbn" in req_lower or "duplicate" in req_lower):
                if not has_domain_exc:
                    violations.append(
                        "crud.py must define a domain-specific exception "
                        "for uniqueness conflicts (e.g. DuplicateValueError)."
                    )
                if not (has_integrity and has_rollback):
                    violations.append(
                        "crud.py must catch IntegrityError (or equivalent) "
                        "and roll back the session on uniqueness conflicts."
                    )

            # Filtering
            if "filter" in req_lower or "author_id" in req_lower:
                if "author_id" not in source_lower and "filter" not in source_lower:
                    violations.append(
                        "crud.py appears to lack author filtering support "
                        "required by the specification."
                    )

        elif file_path == "app/routes.py":
            # Check that uniqueness conflicts are mapped to 409
            if ("unique" in req_lower or "isbn" in req_lower or "duplicate" in req_lower):
                if "409" not in content and "CONFLICT" not in content:
                    violations.append(
                        "routes.py must map uniqueness / duplicate conflicts "
                        "to HTTP 409 Conflict."
                    )
            # Missing resource -> 404
            if "404" not in content and "NOT_FOUND" not in content:
                violations.append(
                    "routes.py should map missing records to HTTP 404."
                )


    if violations:
        raise ValueError(
            f"File responsibility validation failed for {file_path}:\n- "
            + "\n- ".join(dict.fromkeys(violations))
        )

    return True

def project_requires_security(plan, architecture):
    # Any explicitly protected endpoint requires security.
    if any(
        endpoint.requires_auth
        for endpoint in architecture.api_endpoints
    ):
        return True

    parts = []

    for task in plan.tasks:
        parts.extend([
            task.title,
            task.description,
            *task.acceptance_criteria
        ])

    for endpoint in architecture.api_endpoints:
        parts.extend([endpoint.path, endpoint.purpose])

    parts.append(architecture.architecture_summary)

    text = " ".join(str(part) for part in parts).lower()

    # Remove explicit negative requirements.
    for phrase in (
        "no authentication",
        "without authentication",
        "no authorization",
        "without authorization",
        "no login",
        "without login",
        "no password",
        "without password",
        "no jwt",
        "without jwt",
        "authentication is not required",
    ):
        text = text.replace(phrase, " ")

    import re

    return bool(re.search(
        r"\b(authentication|authorization|jwt|password|login|"
        r"register|oauth|permission|permissions|role|roles|"
        r"api key|access token|refresh token|credentials)\b",
        text
    ))

def normalize_generated_routes(content, project_dir, architecture):
    """Normalize route dependencies and schema references against real modules."""

    tree = ast.parse(content)

    # Remove a locally defined get_db dependency.
    lines = content.splitlines()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "get_db":
                del lines[node.lineno - 1:node.end_lineno]

    content = "\n".join(lines).strip() + "\n"
    tree = ast.parse(content)

    # Read actual Pydantic schema names.
    schemas_path = Path(project_dir) / "app" / "schemas.py"
    schemas_tree = ast.parse(
        schemas_path.read_text(encoding="utf-8-sig")
    )

    schema_names = {
        node.name
        for node in schemas_tree.body
        if isinstance(node, ast.ClassDef)
    }

    # Resolve missing response schemas using actual available classes.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "schemas"
            and node.attr not in schema_names
        ):
            entity_name = next(
                (
                    entity.name
                    for entity in architecture.database_entities
                    if node.attr.startswith(entity.name)
                ),
                None
            )

            if entity_name:
                candidates = sorted(
                    name for name in schema_names
                    if name.startswith(entity_name)
                    and name.endswith("Response")
                )

                if candidates:
                    node.attr = candidates[0]
                elif entity_name in schema_names:
                    node.attr = entity_name

    # Remove authentication dependencies when no endpoint requires them.
    security_required = any(
        endpoint.requires_auth
        for endpoint in architecture.api_endpoints
    )

    if not security_required:

        auth_markers = (
            "authenticate",
            "JWTBearer",
            "get_current_user",
            "oauth2_scheme",
            "current_user"
        )

        def contains_auth(node):
            try:
                source = ast.unparse(node)
                return any(marker in source for marker in auth_markers)
            except Exception:
                return False

        class RemoveUnrequestedAuth(ast.NodeTransformer):

            def visit_ImportFrom(self, node):
                if node.module == "app.security":
                    return None
                return node

            def visit_FunctionDef(self, node):
                self.generic_visit(node)

                # Remove authentication parameters.
                defaults_offset = (
                    len(node.args.args) - len(node.args.defaults)
                )

                kept_args = []
                kept_defaults = []

                for index, arg in enumerate(node.args.args):
                    default_index = index - defaults_offset

                    has_default = default_index >= 0
                    default = (
                        node.args.defaults[default_index]
                        if has_default else None
                    )

                    remove = (
                        arg.arg in {"current_user", "token"}
                        or (default is not None and contains_auth(default))
                    )

                    if not remove:
                        kept_args.append(arg)
                        if has_default:
                            kept_defaults.append(default)

                node.args.args = kept_args
                node.args.defaults = kept_defaults

                # Remove authentication dependency decorators.
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Call):
                        decorator.keywords = [
                            keyword
                            for keyword in decorator.keywords
                            if not (
                                keyword.arg in {
                                    "dependencies",
                                    "dependency"
                                }
                                and contains_auth(keyword.value)
                            )
                        ]

                return node

        tree = RemoveUnrequestedAuth().visit(tree)
        tree = ast.fix_missing_locations(tree)

    # Ensure routes use the shared database dependency.
    has_get_db_import = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "app.database"
        and any(alias.name == "get_db" for alias in node.names)
        for node in tree.body
    )

    if not has_get_db_import:
        tree.body.insert(
            0,
            ast.ImportFrom(
                module="app.database",
                names=[ast.alias(name="get_db")],
                level=0
            )
        )
        # Ensure SQLAlchemy Session is imported when route annotations use it.
    uses_session = any(
        isinstance(node, ast.Name) and node.id == "Session"
        for node in ast.walk(tree)
    )

    has_session_import = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "sqlalchemy.orm"
        and any(alias.name == "Session" for alias in node.names)
        for node in tree.body
    )

    if uses_session and not has_session_import:
        tree.body.insert(
            0,
            ast.ImportFrom(
                module="sqlalchemy.orm",
                names=[ast.alias(name="Session")],
                level=0
            )
        )
    return ast.unparse(ast.fix_missing_locations(tree)) + "\n"

def normalize_generated_crud(content, project_dir):
    """Separate ORM model references from Pydantic schema references."""

    tree = ast.parse(content, filename="app/crud.py")
    app_dir = Path(project_dir) / "app"

    def get_classes(filename):
        module = ast.parse(
            (app_dir / filename).read_text(encoding="utf-8-sig")
        )
        return {
            node.name
            for node in module.body
            if isinstance(node, ast.ClassDef)
        }

    model_names = get_classes("models.py")
    schema_names = get_classes("schemas.py")

    # Remove direct class imports. References will be qualified below.
    kept = []

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            if node.module in {"app.models", "app.schemas"}:
                continue
        kept.append(node)

    tree.body = kept

    class QualifyReferences(ast.NodeTransformer):
        def __init__(self):
            self.in_annotation = False

        def qualify_annotation(self, node):
            if node is None:
                return None

            previous = self.in_annotation
            self.in_annotation = True
            result = self.visit(node)
            self.in_annotation = previous
            return result

        def visit_Name(self, node):
            name = node.id

            is_model = name in model_names
            is_schema = name in schema_names

            if not is_model and not is_schema:
                return node

            # When a name belongs to both modules, type annotations
            # refer to schemas; executable database expressions
            # refer to ORM models.
            if is_model and is_schema:
                namespace = (
                    "schemas" if self.in_annotation else "models"
                )
            elif is_schema:
                namespace = "schemas"
            else:
                namespace = "models"

            return ast.copy_location(
                ast.Attribute(
                    value=ast.Name(id=namespace, ctx=ast.Load()),
                    attr=name,
                    ctx=node.ctx
                ),
                node
            )
        def visit_Attribute(self, node):
            node.value = self.visit(node.value)

            if isinstance(node.value, ast.Name):

                # Schema classes mistakenly qualified as models.X
                # must be corrected to schemas.X.
                if (
                    node.value.id == "models"
                    and node.attr in schema_names
                    and node.attr not in model_names
                ):
                    node.value = ast.copy_location(
                        ast.Name(id="schemas", ctx=ast.Load()),
                        node.value
                    )

                # ORM classes mistakenly qualified as schemas.X
                # must be corrected to models.X.
                elif (
                    node.value.id == "schemas"
                    and node.attr in model_names
                    and node.attr not in schema_names
                ):
                    node.value = ast.copy_location(
                        ast.Name(id="models", ctx=ast.Load()),
                        node.value
                    )

            return node
        def visit_FunctionDef(self, node):
            args = (
                node.args.posonlyargs
                + node.args.args
                + node.args.kwonlyargs
            )

            if node.args.vararg:
                args.append(node.args.vararg)

            if node.args.kwarg:
                args.append(node.args.kwarg)

            for arg in args:
                arg.annotation = self.qualify_annotation(arg.annotation)

            node.returns = self.qualify_annotation(node.returns)

            node.decorator_list = [
                self.visit(item) for item in node.decorator_list
            ]
            node.args.defaults = [
                self.visit(item) for item in node.args.defaults
            ]
            node.args.kw_defaults = [
                self.visit(item) if item is not None else None
                for item in node.args.kw_defaults
            ]
            node.body = [self.visit(item) for item in node.body]

            return node

        def visit_AsyncFunctionDef(self, node):
            return self.visit_FunctionDef(node)

        def visit_AnnAssign(self, node):
            node.annotation = self.qualify_annotation(node.annotation)
            node.target = self.visit(node.target)

            if node.value is not None:
                node.value = self.visit(node.value)

            return node

    tree = QualifyReferences().visit(tree)
    tree = ast.fix_missing_locations(tree)

    # Ensure the required namespace import exists.
    app_import = next(
        (
            node for node in tree.body
            if isinstance(node, ast.ImportFrom)
            and node.module == "app"
        ),
        None
    )

    if app_import is None:
        tree.body.insert(
            0,
            ast.ImportFrom(
                module="app",
                names=[
                    ast.alias(name="models"),
                    ast.alias(name="schemas")
                ],
                level=0
            )
        )
    else:
        existing = {alias.name for alias in app_import.names}

        for name in ("models", "schemas"):
            if name not in existing:
                app_import.names.append(ast.alias(name=name))

    return ast.unparse(ast.fix_missing_locations(tree)) + "\n"

def normalize_generated_file(
    content: str,
    file_path: str,
    architecture=None,
    project_dir=None
) -> str:
    """Normalize predictable SQLAlchemy, Pydantic and route conventions."""

    # --------------------------------------------------
    # SQLALCHEMY MODELS: USE THE SHARED DATABASE BASE
    # --------------------------------------------------

    if file_path == "app/models.py":

        content = re.sub(
            r"(?m)^[ \t]*Base\s*=\s*declarative_base\(\)[ \t]*\n?",
            "",
            content
        )

        content = re.sub(
            r"(?m)^from app\.database import Base[ \t]*\n?",
            "",
            content
        )

        # Insert shared Base import after module docstring
        # and any __future__ imports.
        lines = content.splitlines()
        tree = ast.parse(content)
        insert_at = 0

        for node in tree.body:
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and node is tree.body[0]
            ):
                insert_at = node.end_lineno

            elif (
                isinstance(node, ast.ImportFrom)
                and node.module == "__future__"
            ):
                insert_at = max(insert_at, node.end_lineno)

        lines.insert(
            insert_at,
            "from app.database import Base"
        )

        return "\n".join(lines).rstrip() + "\n"

    # --------------------------------------------------
    # PYDANTIC V2 SCHEMAS
    # --------------------------------------------------

    if file_path == "app/schemas.py":

        # Remove invalid model_config decorators.
        content = re.sub(
            r"(?m)^[ \t]*@model_config\b[^\n]*(?:\n|$)",
            "",
            content
        )

        lines = content.splitlines()
        normalized = []
        config_added = False
        i = 0

        while i < len(lines):
            line = lines[i]

            header = re.match(
                r"^(\s*)class\s+(\w+)\((.*)\):\s*$",
                line
            )

            # Remove ConfigDict used incorrectly as a parent.
            if header and "ConfigDict(" in header.group(3):

                indent, name, bases = header.groups()

                bases = re.sub(
                    r",\s*ConfigDict\([^)]*\)",
                    "",
                    bases
                )

                bases = re.sub(
                    r"ConfigDict\([^)]*\)\s*,?",
                    "",
                    bases
                ).strip().strip(",")

                normalized.append(
                    f"{indent}class {name}({bases or 'BaseModel'}):"
                )

                normalized.append(
                    f"{indent}    model_config = "
                    "ConfigDict(from_attributes=True)"
                )

                config_added = True
                i += 1
                continue

            # Convert legacy nested Pydantic Config classes.
            config = re.match(
                r"^(\s+)class Config\s*:\s*$",
                line
            )

            if config:

                indent = config.group(1)

                normalized.append(
                    indent
                    + "model_config = ConfigDict(from_attributes=True)"
                )

                config_added = True
                i += 1

                # Remove the entire legacy Config body.
                while i < len(lines):

                    candidate = lines[i]

                    if not candidate.strip():
                        i += 1
                        continue

                    candidate_indent = (
                        len(candidate) - len(candidate.lstrip())
                    )

                    if candidate_indent > len(indent):
                        i += 1
                        continue

                    break

                continue

            normalized.append(line)
            i += 1

        content = "\n".join(normalized).rstrip() + "\n"

        # Ensure ConfigDict is imported.
        if config_added:

            match = re.search(
                r"(?m)^from pydantic import ([^\n]+)$",
                content
            )

            if match:
                imported = match.group(1)

                if "ConfigDict" not in imported:

                    replacement = (
                        "from pydantic import "
                        + imported
                        + ", ConfigDict"
                    )

                    content = (
                        content[:match.start()]
                        + replacement
                        + content[match.end():]
                    )

            else:
                content = (
                    "from pydantic import ConfigDict\n"
                    + content
                )

        return content

    # --------------------------------------------------
    # FASTAPI ROUTES
    # --------------------------------------------------

    if file_path == "app/routes.py":

        if architecture is None or project_dir is None:
            raise ValueError(
                "Route normalization requires architecture "
                "and project_dir."
            )

        return normalize_generated_routes(
            content,
            project_dir,
            architecture
        )
    if file_path == "app/crud.py":
        if project_dir is None:
            raise ValueError("project_dir is required for CRUD normalization")

        return normalize_generated_crud(content, project_dir)

    return content


def _crud_singular(word: str) -> str:
    word = re.sub(r"[^A-Za-z0-9]+", "_", str(word)).strip("_").lower()

    if word.endswith("ies") and len(word) > 3:
        return word[:-3] + "y"

    if (
        word.endswith("s")
        and not word.endswith(("ss", "us", "is"))
        and len(word) > 2
    ):
        return word[:-1]

    return word


def _crud_plural(singular: str) -> str:
    if singular.endswith("y") and len(singular) > 1:
        return singular[:-1] + "ies"

    if singular.endswith("s"):
        return singular

    return singular + "s"


def build_required_crud_methods(architecture, file_path: str) -> str:
    """List the exact CRUD method names that the API endpoints require.

    routes.py is generated after crud.py, so without this the model invents
    its own names (read_book) and operations nobody asked for (author
    update/delete), and may miss nested operations such as listing the
    books of one author.
    """

    if file_path != "app/crud.py":
        return ""

    endpoints = getattr(architecture, "api_endpoints", None) or []
    names = []

    for endpoint in endpoints:
        if isinstance(endpoint, dict):
            method = str(endpoint.get("method", "")).upper()
            path = str(endpoint.get("path", ""))
        else:
            method = str(getattr(endpoint, "method", "")).upper()
            path = str(getattr(endpoint, "path", ""))

        segments = [part for part in path.strip("/").split("/") if part]
        literal = [
            part for part in segments
            if not (part.startswith("{") and part.endswith("}"))
        ]

        if not literal:
            continue

        has_id = segments[-1].startswith("{")
        entity = _crud_singular(literal[-1])
        parent = _crud_singular(literal[-2]) if len(literal) > 1 else None

        if method == "POST":
            name = f"create_{entity}"
        elif method == "GET" and has_id:
            name = f"get_{entity}"
        elif method == "GET" and parent:
            name = f"list_{_crud_plural(entity)}_by_{parent}"
        elif method == "GET":
            name = f"list_{_crud_plural(entity)}"
        elif method in {"PUT", "PATCH"}:
            name = f"update_{entity}"
        elif method == "DELETE":
            name = f"delete_{entity}"
        else:
            continue

        if name not in names:
            names.append(name)

    if not names:
        return ""

    listing = "\n".join(f"    - {name}" for name in names)

    return (
        "\n\n    REQUIRED CRUD METHODS (derived from the approved API "
        "endpoints):\n"
        "    Define exactly these methods, each in the CRUD class of the "
        "entity it\n"
        "    belongs to, using these exact names:\n"
        f"{listing}\n"
        "    - Do not rename them (never read_*, fetch_* or retrieve_*).\n"
        "    - Do not implement any operation that is not listed, for "
        "example no\n"
        "      update or delete for an entity unless it is listed.\n"
        "    - Every create_* and update_* method of an entity that has a "
        "unique\n"
        "      column must use the uniqueness pattern shown above.\n"
    )


def build_routes_conflict_pattern(project_dir, file_path: str) -> str:
    """Tell routes.py which crud exception means "duplicate value" (HTTP 409).

    The exception class is generated by the model, so its name is read from
    the real crud.py instead of being guessed.
    """

    if file_path != "app/routes.py" or project_dir is None:
        return ""

    crud_path = Path(project_dir) / "app" / "crud.py"

    try:
        tree = ast.parse(crud_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ""

    names = [
        node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and (
            "Error" in node.name
            or "Exception" in node.name
            or "Duplicate" in node.name
        )
    ]

    if not names:
        return ""

    name = next((n for n in names if "Duplicate" in n), names[0])

    return (
        "\n\n    DUPLICATE VALUE HANDLING (mandatory: crud.py defines "
        f"{name}):\n"
        "    Every route that creates or updates data with a unique column "
        "must\n"
        "    translate that exception into HTTP 409, using this structure "
        "with the\n"
        "    real service variable and method of the route:\n"
        "\n"
        "        try:\n"
        "            return service.create_item(payload)\n"
        f"        except crud.{name} as exc:\n"
        "            raise HTTPException(\n"
        "                status_code=status.HTTP_409_CONFLICT,\n"
        "                detail=str(exc),\n"
        "            ) from exc\n"
        "\n"
        "    Missing records are returned as HTTP 404 "
        "(status.HTTP_404_NOT_FOUND).\n"
    )


def generate_file(
    plan: DevelopmentPlan,
    architecture: ArchitectureDesign,
    file_path: str,
    purpose: str,
    generated_context: str = "",
    generation_feedback: str = "",
    project_dir: Path | None = None
) -> str:

    # --------------------------------------------------
    # DETERMINISTIC SECURITY MODULE WHEN UNNECESSARY
    # --------------------------------------------------

    if (
        file_path == "app/security.py"
        and not project_requires_security(plan, architecture)
    ):
        print(
            "[Developer] No security features required. "
            "Creating minimal security module."
        )

        return '"""No authentication or authorization required."""\n'

    # --------------------------------------------------
    # DETERMINISTIC FASTAPI ENTRY POINT
    # --------------------------------------------------

    if file_path == "app/main.py":

        print(
            "[Developer] Creating deterministic FastAPI "
            "application entry point."
        )

        return "\n".join([
            "from contextlib import asynccontextmanager",
            "from fastapi import FastAPI",
            "from app.database import Base, engine",
            "from app import models",
            "from app.routes import router",
            "",
            "@asynccontextmanager",
            "async def lifespan(app: FastAPI):",
            "    Base.metadata.create_all(bind=engine)",
            "    yield",
            "",
            "app = FastAPI(lifespan=lifespan)",
            "app.include_router(router)",
            ""
        ])

    # --------------------------------------------------
    # DETERMINISTIC CRUD WHEN THE PROJECT CAN BE MAPPED
    # --------------------------------------------------

    if file_path == "app/crud.py" and project_dir is not None:
        from backend.agents.crud_builder import build_deterministic_crud

        deterministic_crud = build_deterministic_crud(
            architecture,
            project_dir
        )

        if deterministic_crud:
            print(
                "[Developer] Creating crud.py from the approved "
                "endpoints, models.py and schemas.py."
            )

            return deterministic_crud

    # --------------------------------------------------
    # DETERMINISTIC ROUTES WHEN THE PROJECT CAN BE MAPPED
    # --------------------------------------------------

    if file_path == "app/routes.py" and project_dir is not None:
        from backend.agents.routes_builder import (
            build_deterministic_routes
        )

        deterministic_routes = build_deterministic_routes(
            architecture,
            project_dir
        )

        if deterministic_routes:
            print(
                "[Developer] Creating routes.py from the approved "
                "endpoints and the generated crud.py."
            )

            return deterministic_routes

    # --------------------------------------------------
    # FILE CONTRACT
    # --------------------------------------------------

    contract = FILE_CONTRACTS.get(
        file_path,
        "Generate the requested file according to its purpose."
    )

    # --------------------------------------------------
    # GENERATION PROMPT
    # --------------------------------------------------

    prompt = """
You are the Developer Agent of HANDOFF.

Generate one complete source-code file at a time.

COMPACT PROJECT AND FILE-SPECIFIC CONTEXT:
__FILE_CONTEXT__

CURRENT FILE:
__PATH__

FILE PURPOSE:
__PURPOSE__

FILE-SPECIFIC CONTRACT:
__CONTRACT__

PREVIOUSLY GENERATED MODULE INTERFACES:
__CONTEXT__

EXACT ROUTE-TO-CRUD INTERFACE:
__ROUTE_CRUD_API__

PREVIOUS GENERATION VALIDATION FEEDBACK:
__FEEDBACK__

You MUST correct every issue described above.
Do not repeat the previous failed implementation.
Follow the approved architecture exactly.

IMPORTANT RULES:

1. Follow the approved architecture exactly.
2. Use Python, FastAPI, SQLite and SQLAlchemy 2.x
   when specified by the user.
3. Maintain consistency with previously generated modules.
4. Use imports beginning with app. for project modules.
5. Use Pydantic v2 conventions.
6. Implement real functionality, not pseudocode.
7. Do not leave TODO placeholders.
8. Do not duplicate responsibilities of other modules.
9. Never store plain-text passwords.
10. Never hardcode secret keys or credentials.
11. Do not invent additional features.
12. Do not modify or generate other files.
13. Do not execute commands or access the host filesystem.
14. Keep the implementation suitable for a small project.

Return ONLY the complete contents of the requested file.
Do not add explanations or Markdown code fences.
""".replace(
        "__FILE_CONTEXT__",
        build_file_specific_context(
            plan,
            architecture,
            file_path
        )
        + build_required_crud_methods(architecture, file_path)
        + build_routes_conflict_pattern(project_dir, file_path)
    ).replace(
        "__PATH__",
        file_path
    ).replace(
        "__PURPOSE__",
        purpose
    ).replace(
        "__CONTRACT__",
        contract
    ).replace(
    "__CONTEXT__",
    generated_context or "No previous files."
    ).replace(
        "__ROUTE_CRUD_API__",
        (
            build_route_crud_instructions(project_dir)
            if file_path == "app/routes.py"
            else "Not applicable to this module."
        )
    ).replace(
        "__FEEDBACK__",
        generation_feedback or "No previous validation failure."
    )
    # ------------------------------------- -------------
    # INVOKE MODEL
    # --------------------------------------------------

    print(f"\n[Developer] Generating {file_path}...")

    developer_llm = get_developer_llm(file_path)

    print(
        f"[Developer] Output limit: "
        f"{FILE_OUTPUT_BUDGETS.get(file_path, 2000)} tokens"
    )

    response = developer_llm.invoke(prompt)

    metadata = getattr(
        response,
        "response_metadata",
        {}
    ) or {}

    if metadata.get("done_reason") == "length":
        raise RuntimeError(
            f"Generation reached its token limit for {file_path}. "
            "The file may be incomplete."
        )

    # --------------------------------------------------
    # CLEAN AND NORMALIZE OUTPUT
    # --------------------------------------------------

    content = clean_generated_content(response.content)

    content = normalize_generated_file(
        content,
        file_path,
        architecture,
        project_dir
    )

    if not content.strip():
        raise RuntimeError(
            f"Empty generated file: {file_path}"
        )

    # --------------------------------------------------
    # MODEL VALIDATION
    # --------------------------------------------------

    if file_path == "app/models.py":
        validate_generated_models(
            content,
            architecture
        )

        print(
            "[Developer] ORM architecture validation passed."
        )

    return content


# --------------------------------------------------
# 5. DETERMINISTIC PROJECT SUPPORT FILES
# --------------------------------------------------

def create_support_files(project_dir: Path):

    (project_dir / "app" / "__init__.py").write_text(
        "",
        encoding="utf-8"
    )

    requirements = """
        fastapi
        uvicorn[standard]
        sqlalchemy>=2.0
        pwdlib[argon2]
        PyJWT
        python-dotenv
        httpx
        """.strip() + "\n"

    (project_dir / "requirements.txt").write_text(
        requirements,
        encoding="utf-8"
    )

    env_example = """
DATABASE_URL=sqlite:///./app.db
JWT_SECRET_KEY=replace-with-a-secure-random-secret
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
""".strip() + "\n"

    (project_dir / ".env.example").write_text(
        env_example,
        encoding="utf-8"
    )

    readme = f"""
# {project_dir.name}

Generated with HANDOFF, an autonomous software engineering workspace.

## Technology

- Python
- FastAPI
- SQLAlchemy
- SQLite

## Setup

Create and activate a virtual environment.

Install dependencies:

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and configure a secure JWT secret.

Run the API:

```bash
uvicorn app.main:app --reload
```

API documentation:

http://127.0.0.1:8000/docs
""".strip() + "\n"

    (project_dir / "README.md").write_text(
        readme,
        encoding="utf-8"
    )


# --------------------------------------------------
# 6. PERSISTENT PROJECT GENERATION AND RESUME
# --------------------------------------------------

STATE_FILENAME = "handoff_state.json"


def save_project_state(project_dir: Path, state: dict):
    """Atomically persist project generation state."""

    state_path = project_dir / STATE_FILENAME
    temporary_path = project_dir / f"{STATE_FILENAME}.tmp"

    temporary_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    temporary_path.replace(state_path)


def load_project_state(project_dir: Path) -> dict:
    """Load and validate the saved project state."""

    state_path = project_dir / STATE_FILENAME

    if not state_path.is_file():
        raise FileNotFoundError(
            f"No {STATE_FILENAME} found in {project_dir}. "
            "This project cannot be resumed automatically."
        )

    state = json.loads(
        state_path.read_text(encoding="utf-8")
    )

    if state.get("version") != 1:
        raise ValueError("Unsupported HANDOFF project state version.")

    if not isinstance(state.get("files"), dict):
        raise ValueError("Invalid project file state.")

    return state


def validate_project_specs(architecture: ArchitectureDesign):
    """Ensure the architecture contains exactly the supported modules."""

    if len(architecture.file_structure) != 7:
        raise ValueError(
            "Expected the seven standardized HANDOFF application modules."
        )

    normalized_specs = []
    seen_paths = set()

    for spec in architecture.file_structure:
        relative_path = safe_relative_path(spec.path)
        normalized = relative_path.as_posix()

        if normalized in seen_paths:
            raise ValueError(f"Duplicate project file: {normalized}")

        if normalized not in FILE_CONTRACTS:
            raise ValueError(f"Unsupported application module: {normalized}")

        seen_paths.add(normalized)
        normalized_specs.append((relative_path, spec))

    if seen_paths != set(FILE_CONTRACTS):
        raise ValueError(
            "Architecture does not contain all seven required modules."
        )

    return normalized_specs


def _continue_project_generation(
    project_dir: Path,
    plan: DevelopmentPlan,
    architecture: ArchitectureDesign,
    state: dict,
    max_attempts: int = 1,
    regenerate_files: list[str] | None = None
) -> tuple[Path, list[str]]:

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")

    normalized_specs = validate_project_specs(architecture)
    available_files = {
        path.as_posix()
        for path, _ in normalized_specs
    }

    requested_regeneration = {
        safe_relative_path(item).as_posix()
        for item in (regenerate_files or [])
    }

    unknown_files = requested_regeneration - available_files

    if unknown_files:
        raise ValueError(
            f"Cannot regenerate unknown project files: "
            f"{sorted(unknown_files)}"
        )

    project_dir = project_dir.resolve()
    project_dir.mkdir(parents=True, exist_ok=True)

    state["status"] = "in_progress"
    state["last_error"] = None
    save_project_state(project_dir, state)

    generated_interfaces = {}

    print("\n[Developer] Checking existing project files...")

    # Reuse valid files and reconstruct their interfaces.
    # This also handles an interruption after saving a file
    # but before marking it completed in the state file.
    for relative_path, spec in normalized_specs:

        normalized = relative_path.as_posix()
        entry = state["files"].setdefault(
            normalized,
            {
                "status": "pending",
                "attempts": 0,
                "error": None
            }
        )
        if normalized in requested_regeneration:
            entry["status"] = "pending"
            entry["error"] = "Explicitly selected for regeneration."
            print(f"[Developer] Selected for regeneration: {normalized}")
            continue

        target = (project_dir / relative_path).resolve()

        if project_dir not in target.parents:
            raise ValueError("Generated path escaped project workspace.")

        if target.is_file():
            try:
                existing_content = target.read_text(encoding="utf-8")

                original_content = existing_content

                existing_content = normalize_generated_file(
                    existing_content,
                    normalized,
                    architecture,
                    project_dir
                )

                if relative_path.suffix == ".py":
                    compile(existing_content, str(target), "exec")

                validate_file_responsibility(
                    existing_content,
                    normalized,
                    project_dir,
                    architecture,
                    plan,
                )

                if existing_content != original_content:
                    target.write_text(
                        existing_content,
                        encoding="utf-8"
                    )

                interface = extract_module_interface(
                    normalized,
                    existing_content
                )

                generated_interfaces[normalized] = interface
                entry["status"] = "completed"
                entry["error"] = None

                print(f"[Developer] Reusing: {normalized}")

            except Exception as exc:
                entry["status"] = "pending"
                entry["error"] = str(exc)
        else:
            if entry["status"] == "completed":
                entry["status"] = "pending"
                entry["error"] = "Previously completed file is missing."

        # In selective mode, do not silently regenerate other files.
    if requested_regeneration:
        pending_unselected = [
            path.as_posix()
            for path, _ in normalized_specs
            if path.as_posix() not in requested_regeneration
            and state["files"][path.as_posix()]["status"] != "completed"
        ]

        if pending_unselected:
            error = (
                "Selective regeneration aborted. These unselected "
                f"files are missing or invalid: {pending_unselected}"
            )

            state["status"] = "failed"
            state["last_error"] = error
            save_project_state(project_dir, state)
            raise ValueError(error)

    save_project_state(project_dir, state)

    try:
        for relative_path, spec in normalized_specs:

            normalized = relative_path.as_posix()
            entry = state["files"][normalized]

            if entry["status"] == "completed":
                continue

            target = (project_dir / relative_path).resolve()

            if project_dir not in target.parents:
                raise ValueError("Generated path escaped project workspace.")

            for attempt in range(1, max_attempts + 1):

                previous_error = entry.get("error")
                content = None

                entry["status"] = "running"
                entry["attempts"] = entry.get("attempts", 0) + 1
                entry["error"] = None
                state["current_file"] = normalized

                save_project_state(project_dir, state)

                try:
                    print(
                        f"\n[Developer] Generating {normalized} "
                        f"(attempt {attempt}/{max_attempts})..."
                    )

                    content = generate_file(
                        plan=plan,
                        architecture=architecture,
                        file_path=normalized,
                        purpose=spec.purpose,
                        generated_context=build_generated_context(
                            normalized,
                            generated_interfaces
                        ),
                        generation_feedback=previous_error or "",
                        project_dir=project_dir
                    )

                    # Validate syntax before writing anything.
                    if relative_path.suffix == ".py":
                        compile(content, str(target), "exec")

                    validate_file_responsibility(
                        content,
                        normalized,
                        project_dir,
                        architecture,
                        plan,
                    )

                    interface = extract_module_interface(
                        normalized,
                        content
                    )

                    target.parent.mkdir(
                        parents=True,
                        exist_ok=True
                    )

                    target.write_text(
                        content,
                        encoding="utf-8"
                    )

                    generated_interfaces[normalized] = interface

                    entry["status"] = "completed"
                    entry["error"] = None

                    save_project_state(project_dir, state)

                    print(f"[Developer] Created: {normalized}")
                    break

                except Exception as exc:
                    entry["status"] = "failed"
                    entry["error"] = str(exc)

                    # Keep what the model produced so a rejection can be
                    # diagnosed (non-.py names: never treated as code).
                    if content:
                        try:
                            rejected_dir = project_dir / ".handoff_rejected"
                            rejected_dir.mkdir(exist_ok=True)
                            stem = normalized.replace("/", "_")
                            number = entry.get("attempts", 0)
                            (
                                rejected_dir
                                / f"{stem}.attempt{number}.rejected"
                            ).write_text(str(content), encoding="utf-8")
                            (
                                rejected_dir
                                / f"{stem}.attempt{number}.error.txt"
                            ).write_text(str(exc), encoding="utf-8")
                        except OSError:
                            pass

                    save_project_state(project_dir, state)

                    if attempt == max_attempts:
                        raise

                    print(
                        f"[Developer] Attempt {attempt} failed: {exc}"
                    )
                    print("[Developer] Retrying this module...")

        # Generate deterministic support files after all
        # seven application modules are complete.
        if not requested_regeneration:
            create_support_files(project_dir)

        created_files = [
            path.as_posix()
            for path, _ in normalized_specs
        ]

        created_files.extend([
            "app/__init__.py",
            "requirements.txt",
            ".env.example",
            "README.md"
        ])

        state["status"] = "completed"
        state["current_file"] = None
        state["last_error"] = None
        state["generated_files"] = created_files

        save_project_state(project_dir, state)

        print(
            f"\n[Developer] Generated "
            f"{len(created_files)} files successfully."
        )

        return project_dir, created_files

    except Exception as exc:
        state["status"] = "failed"
        state["last_error"] = str(exc)

        save_project_state(project_dir, state)

        print(
            "\n[Developer] Generation failed. "
            "Project state and completed files have been preserved."
        )

        raise


def generate_project(
    plan: DevelopmentPlan,
    architecture: ArchitectureDesign,
    output_root: str = "generated_projects",
    max_attempts: int = 1
) -> tuple[Path, list[str]]:
    """Create a new project and persist its generation state."""

    normalized_specs = validate_project_specs(architecture)

    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    project_name = re.sub(
        r"[^a-z0-9]+",
        "-",
        architecture.project_name.lower()
    ).strip("-") or "generated-project"

    project_dir = root / project_name

    version = 2

    while project_dir.exists():
        project_dir = root / f"{project_name}-{version}"
        version += 1

    project_dir.mkdir(parents=True, exist_ok=False)

    state = {
        "version": 1,
        "project_name": architecture.project_name,
        "status": "in_progress",
        "current_file": None,
        "last_error": None,
        "plan": plan.model_dump(mode="json"),
        "architecture": architecture.model_dump(mode="json"),
        "files": {
            relative_path.as_posix(): {
                "status": "pending",
                "attempts": 0,
                "error": None
            }
            for relative_path, _ in normalized_specs
        }
    }

    save_project_state(project_dir, state)

    print(f"\n[Developer] Project workspace: {project_dir}")
    print("[Developer] Generation state saved.")

    return _continue_project_generation(
        project_dir,
        plan,
        architecture,
        state,
        max_attempts=max_attempts
    )


def resume_project(
    project_dir: str,
    max_attempts: int = 2,
    regenerate_files: list[str] | None = None
) -> tuple[Path, list[str]]:
    """Resume a saved project without rerunning Planner or Architect."""

    project_dir = Path(project_dir).resolve()

    if not project_dir.is_dir():
        raise FileNotFoundError(
            f"Project directory does not exist: {project_dir}"
        )

    state = load_project_state(project_dir)

    plan = DevelopmentPlan.model_validate(state["plan"])

    architecture = ArchitectureDesign.model_validate(
        state["architecture"]
    )

    print(f"\n[Developer] Resuming project: {project_dir}")
    print("[Developer] Previously completed modules will be reused.")

    return _continue_project_generation(
        project_dir,
        plan,
        architecture,
        state,
        max_attempts=max_attempts,
        regenerate_files=regenerate_files
    )
