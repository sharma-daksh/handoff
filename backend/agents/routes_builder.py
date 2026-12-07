"""Deterministic routes.py generation.

routes.py is pure plumbing once the architecture (approved endpoints) and the
generated crud.py / schemas.py exist, exactly like main.py, which HANDOFF
already writes without a model. A small local model repeatedly failed at it:
it wrote only a third of the endpoints, invented endpoints that were never
approved and put `schemas.X()` calls into parameter defaults.

build_deterministic_routes() returns the source of app/routes.py, or None
whenever the project cannot be mapped safely (authenticated endpoints, a
required crud method or response schema is missing, async crud, ...). In that
case the caller falls back to the model, so nothing is lost. Set
HANDOFF_ROUTES_MODE=llm to disable this module.

The output still goes through the normal normalisation and validation of the
Developer, so every existing check applies to it.
"""

import ast
import os
import re
from pathlib import Path


# --------------------------------------------------
# NAMES
# --------------------------------------------------

def _singular(word: str) -> str:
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


def _plural(singular: str) -> str:
    if singular.endswith("y") and len(singular) > 1:
        return singular[:-1] + "ies"

    if singular.endswith("s"):
        return singular

    return singular + "s"


def _snake_singular(name: str) -> str:
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", str(name)).lower()
    return _singular(snake)


def _camel(snake: str) -> str:
    return "".join(part.capitalize() for part in snake.split("_") if part)


# --------------------------------------------------
# ENDPOINT -> CRUD OPERATION
# --------------------------------------------------

def derive_operation(method: str, path: str):
    """Map an HTTP endpoint to the CRUD method name it needs."""

    method = str(method).upper()
    segments = [part for part in str(path).strip("/").split("/") if part]

    if not segments:
        return None

    placeholders = [
        part[1:-1]
        for part in segments
        if part.startswith("{") and part.endswith("}")
    ]
    literal = [
        part for part in segments
        if not (part.startswith("{") and part.endswith("}"))
    ]

    if not literal:
        return None

    has_id = segments[-1].startswith("{")
    entity = _singular(literal[-1])
    parent = _singular(literal[-2]) if len(literal) > 1 else None

    if method == "POST":
        kind, name = "create", f"create_{entity}"
    elif method == "GET" and has_id:
        kind, name = "get", f"get_{entity}"
    elif method == "GET" and parent:
        kind, name = "list_by_parent", f"list_{_plural(entity)}_by_{parent}"
    elif method == "GET":
        kind, name = "list", f"list_{_plural(entity)}"
    elif method in {"PUT", "PATCH"}:
        kind, name = "update", f"update_{entity}"
    elif method == "DELETE":
        kind, name = "delete", f"delete_{entity}"
    else:
        return None

    return {
        "kind": kind,
        "name": name,
        "entity": entity,
        "parent": parent,
        "placeholders": placeholders,
        "method": method,
        "path": path,
    }


# --------------------------------------------------
# CRUD INDEX
# --------------------------------------------------

class _CrudIndex:

    def __init__(self, tree: ast.Module):
        self.classes = {}
        self.functions = {}

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = {
                    item.name: item
                    for item in node.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                }
                init = methods.get("__init__")
                takes_db = bool(
                    init
                    and len([a for a in init.args.args if a.arg != "self"]) >= 1
                )
                self.classes[node.name] = {
                    "methods": methods,
                    "takes_db": takes_db,
                }
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions[node.name] = node

        exceptions = [
            name for name in self.classes
            if "Duplicate" in name or "Error" in name or "Exception" in name
        ]
        self.duplicate_exception = next(
            (name for name in exceptions if "Duplicate" in name),
            exceptions[0] if exceptions else None,
        )

    def find(self, name: str):
        for class_name, info in self.classes.items():
            if name == "__init__":
                continue
            if name in info["methods"] and info["takes_db"]:
                return "class", class_name, info["methods"][name]

        if name in self.functions:
            return "func", None, self.functions[name]

        return None


def _required_params(funcdef, kind: str):
    """Required positional parameters, without self / the db session."""

    arguments = funcdef.args

    if arguments.vararg or arguments.kwarg:
        return None

    if any(
        default is None
        for default in arguments.kw_defaults
    ) and arguments.kwonlyargs:
        return None

    positional = list(arguments.args)

    if kind == "class":
        positional = positional[1:]          # self
    else:
        positional = positional[1:]          # db session

    required_count = len(positional) - len(arguments.defaults)
    return positional[:max(required_count, 0)]


# --------------------------------------------------
# CODE GENERATION
# --------------------------------------------------

def _annotation_text(param) -> str | None:
    if param.annotation is None:
        return None
    try:
        return ast.unparse(param.annotation)
    except Exception:
        return None


def _resolve_schema(annotation, fallbacks, schema_names):
    if annotation:
        name = (
            annotation.split(".", 1)[1]
            if annotation.startswith("schemas.")
            else annotation
        )
        if name in schema_names:
            return f"schemas.{name}"

    for fallback in fallbacks:
        if fallback in schema_names:
            return f"schemas.{fallback}"

    return None


def _response_schema(entity_camel, schema_names):
    for suffix in ("Response", "Read", "Out", "Output", "Public", "Schema", ""):
        candidate = f"{entity_camel}{suffix}"
        if candidate in schema_names:
            return f"schemas.{candidate}"
    return None


def _call_expression(index, name, arguments, var="service"):
    """Return (setup_lines, call_text) or None for the given CRUD method."""

    found = index.find(name)

    if found is None:
        return None

    kind, class_name, funcdef = found

    if isinstance(funcdef, ast.AsyncFunctionDef):
        return None

    joined = ", ".join(arguments)

    if kind == "class":
        return (
            [f"{var} = crud.{class_name}(db)"],
            f"{var}.{name}({joined})",
        )

    db_arguments = ", ".join(["db"] + list(arguments))
    return ([], f"crud.{name}({db_arguments})")


def _foreign_key_checks(architecture, operation, index):
    """404 checks for parents referenced through a foreign key."""

    lines = []

    for entity in getattr(architecture, "database_entities", None) or []:
        name = getattr(entity, "name", None) or (
            entity.get("name") if isinstance(entity, dict) else None
        )

        if not name or _snake_singular(name) != operation["entity"]:
            continue

        relationships = (
            getattr(entity, "relationships", None)
            or (entity.get("relationships") if isinstance(entity, dict) else [])
            or []
        )

        for relationship in relationships:
            if isinstance(relationship, dict):
                cardinality = relationship.get("cardinality")
                foreign_key = relationship.get("foreign_key")
                target = relationship.get("target_entity")
            else:
                cardinality = getattr(relationship, "cardinality", None)
                foreign_key = getattr(relationship, "foreign_key", None)
                target = getattr(relationship, "target_entity", None)

            if cardinality != "many-to-one" or not foreign_key or not target:
                continue

            parent_name = _snake_singular(target)
            built = _call_expression(
                index, f"get_{parent_name}", ["parent_id"], "parent_service"
            )

            if built is None:
                continue

            setup, call = built
            lines.append(
                f"parent_id = getattr(payload, \"{foreign_key}\", None)"
            )
            lines.append("if parent_id is not None:")
            for item in setup:
                lines.append(f"    {item}")
            lines.append(f"    if {call} is None:")
            lines.append("        raise HTTPException(")
            lines.append("            status_code=status.HTTP_404_NOT_FOUND,")
            lines.append(f"            detail=\"{_camel(parent_name)} not found\",")
            lines.append("        )")

    return lines


def _build_handler(operation, index, schema_names, architecture, used_names):
    found = index.find(operation["name"])

    if found is None:
        return None

    kind_found, _class_name, funcdef = found

    if isinstance(funcdef, ast.AsyncFunctionDef):
        return None

    required = _required_params(funcdef, kind_found)
    placeholders = operation["placeholders"]
    needs_body = operation["kind"] in {"create", "update"}

    if required is None or len(required) != len(placeholders) + (
        1 if needs_body else 0
    ):
        return None

    entity_camel = _camel(operation["entity"])

    # Path parameters (typed from the crud signature).
    path_params = []
    for placeholder, param in zip(placeholders, required):
        annotation = _annotation_text(param)
        path_params.append(
            (placeholder, annotation if annotation in {"int", "str"} else "int")
        )

    arguments = [name for name, _ in path_params]
    signature = [f"{name}: {type_}" for name, type_ in path_params]

    if needs_body:
        body_param = required[len(placeholders)]
        fallbacks = (
            [f"{entity_camel}Create"]
            if operation["kind"] == "create"
            else [f"{entity_camel}Update", f"{entity_camel}Create"]
        )
        body_schema = _resolve_schema(
            _annotation_text(body_param), fallbacks, schema_names
        )

        if body_schema is None:
            return None

        signature.append(f"payload: {body_schema}")
        arguments.append("payload")

    signature.append("db: Session = Depends(get_db)")

    response = None
    if operation["kind"] != "delete":
        response = _response_schema(entity_camel, schema_names)

        if response is None:
            return None

        if operation["kind"] in {"list", "list_by_parent"}:
            response = f"list[{response}]"

    decorator_args = [f"\"{operation['path']}\""]
    if response:
        decorator_args.append(f"response_model={response}")
    if operation["kind"] == "create":
        decorator_args.append("status_code=status.HTTP_201_CREATED")
    if operation["kind"] == "delete":
        decorator_args.append("status_code=status.HTTP_204_NO_CONTENT")

    base_name = operation["name"]
    handler_name = base_name
    counter = 2
    while handler_name in used_names:
        handler_name = f"{base_name}_{counter}"
        counter += 1
    used_names.add(handler_name)

    built = _call_expression(index, operation["name"], arguments)

    if built is None:
        return None

    setup, call = built
    duplicate = index.duplicate_exception
    entity_label = f"{entity_camel} not found"

    body = list(setup)

    def not_found(detail):
        return [
            "raise HTTPException(",
            "    status_code=status.HTTP_404_NOT_FOUND,",
            f"    detail={detail},",
            ")",
        ]

    def conflict():
        return [
            f"except crud.{duplicate} as exc:",
            "    raise HTTPException(",
            "        status_code=status.HTTP_409_CONFLICT,",
            "        detail=str(exc),",
            "    ) from exc",
        ]

    kind = operation["kind"]

    if kind == "create":
        body += _foreign_key_checks(architecture, operation, index)

        if duplicate:
            body += ["try:", f"    return {call}"] + conflict()
        else:
            body.append(f"return {call}")

    elif kind == "get":
        body += [f"result = {call}", "if result is None:"]
        body += [f"    {line}" for line in not_found(repr(entity_label).replace("'", '"'))]
        body.append("return result")

    elif kind == "update":
        body += _foreign_key_checks(architecture, operation, index)
        body += ["try:", f"    result = {call}"]
        if duplicate:
            body += conflict()
        body += [
            "except ValueError as exc:",
            "    raise HTTPException(",
            "        status_code=status.HTTP_404_NOT_FOUND,",
            "        detail=str(exc),",
            "    ) from exc",
            "if result is None:",
        ]
        body += [f"    {line}" for line in not_found(repr(entity_label).replace("'", '"'))]
        body.append("return result")

    elif kind == "delete":
        body += [
            "try:",
            f"    deleted = {call}",
            "except ValueError as exc:",
            "    raise HTTPException(",
            "        status_code=status.HTTP_404_NOT_FOUND,",
            "        detail=str(exc),",
            "    ) from exc",
            "if deleted is False:",
        ]
        body += [f"    {line}" for line in not_found(repr(entity_label).replace("'", '"'))]

    elif kind == "list":
        body.append(f"return {call}")

    elif kind == "list_by_parent":
        parent = operation["parent"]
        parent_check = _call_expression(
            index, f"get_{parent}", [arguments[0]], "parent_service"
        )

        if parent_check is not None:
            parent_setup, parent_call = parent_check
            body = list(parent_setup) + list(setup)
            body += [f"if {parent_call} is None:"]
            body += [
                f"    {line}"
                for line in not_found(
                    repr(f"{_camel(parent)} not found").replace("'", '"')
                )
            ]

        body.append(f"return {call}")

    else:
        return None

    lines = [
        f"@router.{operation['method'].lower()}({', '.join(decorator_args)})",
        f"def {handler_name}({', '.join(signature)}):",
    ]
    lines += [f"    {line}" for line in body]

    return "\n".join(lines)


def build_deterministic_routes(architecture, project_dir) -> str | None:
    """Return the source of app/routes.py, or None to use the model."""

    if os.getenv("HANDOFF_ROUTES_MODE", "").strip().lower() == "llm":
        return None

    if project_dir is None:
        return None

    root = Path(project_dir)

    try:
        crud_tree = ast.parse(
            (root / "app" / "crud.py").read_text(encoding="utf-8-sig")
        )
        schemas_tree = ast.parse(
            (root / "app" / "schemas.py").read_text(encoding="utf-8-sig")
        )
    except (OSError, SyntaxError):
        return None

    endpoints = getattr(architecture, "api_endpoints", None) or []

    if not endpoints:
        return None

    index = _CrudIndex(crud_tree)
    schema_names = {
        node.name for node in schemas_tree.body
        if isinstance(node, ast.ClassDef)
    }

    handlers = []
    used_names = set()

    for endpoint in endpoints:
        if isinstance(endpoint, dict):
            method = endpoint.get("method", "")
            path = endpoint.get("path", "")
            requires_auth = endpoint.get("requires_auth", False)
        else:
            method = getattr(endpoint, "method", "")
            path = getattr(endpoint, "path", "")
            requires_auth = getattr(endpoint, "requires_auth", False)

        # Authenticated endpoints need the security module: use the model.
        if requires_auth:
            return None

        operation = derive_operation(method, path)

        if operation is None:
            return None

        handler = _build_handler(
            operation, index, schema_names, architecture, used_names
        )

        if handler is None:
            return None

        handlers.append(handler)

    header = (
        "from fastapi import APIRouter, Depends, HTTPException, status\n"
        "from sqlalchemy.orm import Session\n"
        "\n"
        "from app import crud, schemas\n"
        "from app.database import get_db\n"
        "\n"
        "router = APIRouter()\n"
    )

    return header + "\n\n" + "\n\n\n".join(handlers) + "\n"
