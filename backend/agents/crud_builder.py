"""Deterministic crud.py generation.

The model-written crud.py was wrong in ways that only the functional tests
revealed: create_book did not translate a duplicate ISBN into the domain
exception (the request crashed with a raw IntegrityError instead of HTTP
409), it used the deprecated pydantic `.dict()`, and earlier runs invented
author update/delete methods or used names routes.py could not know.

Like routes.py and main.py, crud.py is mechanical once the approved endpoints
and the generated models.py / schemas.py exist, so it is written from them.
The methods are exactly the ones the endpoints need, named as in
routes_builder.derive_operation(), so routes.py, crud.py and the tests agree.

build_deterministic_crud() returns the source of app/crud.py, or None when
the project cannot be mapped safely (authenticated endpoints, a model or
request schema is missing, ...); the model is then used as before.
Set HANDOFF_CRUD_MODE=llm to disable this module.
"""

import ast
import os
from pathlib import Path

from backend.agents.routes_builder import _camel, derive_operation


def _names(tree, node_type=ast.ClassDef):
    return {
        node.name for node in tree.body if isinstance(node, node_type)
    }


def _model_columns(models_tree):
    """{ClassName: {attribute, ...}} of annotated/assigned class attributes."""

    result = {}

    for node in models_tree.body:
        if not isinstance(node, ast.ClassDef):
            continue

        attributes = set()
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                attributes.add(item.target.id)
            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        attributes.add(target.id)

        result[node.name] = attributes

    return result



def _has_default(value) -> bool:
    """True when an annotated pydantic field has a default value."""

    if value is None:
        return False

    # x: int = Field(...) is a required field.
    if (
        isinstance(value, ast.Call)
        and (
            (isinstance(value.func, ast.Name) and value.func.id == "Field")
            or (isinstance(value.func, ast.Attribute) and value.func.attr == "Field")
        )
        and value.args
        and isinstance(value.args[0], ast.Constant)
        and value.args[0].value is Ellipsis
        and not any(k.arg in {"default", "default_factory"} for k in value.keywords)
    ):
        return False

    return True


def _field_defaults(tree, class_name, seen=None):
    """{field: has_default} of a pydantic class, including local bases."""

    seen = seen or set()

    if class_name in seen:
        return {}
    seen.add(class_name)

    node = next(
        (
            item for item in tree.body
            if isinstance(item, ast.ClassDef) and item.name == class_name
        ),
        None,
    )

    if node is None:
        return {}

    fields = {}

    for base in node.bases:
        if isinstance(base, ast.Name):
            fields.update(_field_defaults(tree, base.id, seen))

    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            fields[item.target.id] = _has_default(item.value)

    return fields


_COMMIT_BLOCK = (
    "        try:\n"
    "            self.db.commit()\n"
    "        except IntegrityError as exc:\n"
    "            self.db.rollback()\n"
    "            raise DuplicateValueError(\n"
    "                \"{label} violates a uniqueness or integrity constraint.\"\n"
    "            ) from exc\n"
)


def _method(operation, model_columns, schema_names, model_names,
            field_defaults):
    entity = operation["entity"]
    camel = _camel(entity)
    kind = operation["kind"]
    name = operation["name"]
    id_name = f"{entity}_id"

    if camel not in model_names:
        return None

    if kind in {"create", "update"}:
        create_schema = f"{camel}Create"

        if create_schema not in schema_names:
            return None

        update_schema = create_schema

        # Use <Entity>Update only when a client can actually send it: it must
        # not require the server-managed id (the id is in the URL) or any
        # field that the create schema does not have. Otherwise the whole
        # entity is sent, which is what PUT means anyway.
        if f"{camel}Update" in schema_names:
            candidate = field_defaults.get(f"{camel}Update", {})
            required = {
                name for name, has_default in candidate.items()
                if not has_default
            }
            create_fields = set(field_defaults.get(create_schema, {}))

            if "id" not in required and required <= create_fields:
                update_schema = f"{camel}Update"

    if kind == "create":
        return (
            f"    def {name}(self, payload: schemas.{create_schema}) "
            f"-> models.{camel}:\n"
            f"        db_obj = models.{camel}(**payload.model_dump())\n"
            "        self.db.add(db_obj)\n"
            + _COMMIT_BLOCK.format(label=camel)
            + "        self.db.refresh(db_obj)\n"
            "        return db_obj\n"
        )

    if kind == "get":
        return (
            f"    def {name}(self, {id_name}: int) -> models.{camel} | None:\n"
            f"        return self.db.get(models.{camel}, {id_name})\n"
        )

    if kind == "list":
        return (
            f"    def {name}(self) -> list[models.{camel}]:\n"
            f"        statement = select(models.{camel})\n"
            "        return list(self.db.scalars(statement).all())\n"
        )

    if kind == "update":
        return (
            f"    def {name}(self, {id_name}: int, "
            f"payload: schemas.{update_schema}) -> models.{camel} | None:\n"
            f"        db_obj = self.db.get(models.{camel}, {id_name})\n"
            "        if db_obj is None:\n"
            "            return None\n"
            "        for key, value in "
            "payload.model_dump(exclude_unset=True).items():\n"
            "            setattr(db_obj, key, value)\n"
            + _COMMIT_BLOCK.format(label=camel)
            + "        self.db.refresh(db_obj)\n"
            "        return db_obj\n"
        )

    if kind == "delete":
        return (
            f"    def {name}(self, {id_name}: int) -> bool:\n"
            f"        db_obj = self.db.get(models.{camel}, {id_name})\n"
            "        if db_obj is None:\n"
            "            return False\n"
            "        self.db.delete(db_obj)\n"
            "        self.db.commit()\n"
            "        return True\n"
        )

    if kind == "list_by_parent":
        parent = operation["parent"]
        column = f"{parent}_id"

        if column not in model_columns.get(camel, set()):
            return None

        return (
            f"    def {name}(self, {column}: int) -> list[models.{camel}]:\n"
            f"        statement = select(models.{camel}).where(\n"
            f"            models.{camel}.{column} == {column}\n"
            "        )\n"
            "        return list(self.db.scalars(statement).all())\n"
        )

    return None


def build_deterministic_crud(architecture, project_dir) -> str | None:
    """Return the source of app/crud.py, or None to use the model."""

    if os.getenv("HANDOFF_CRUD_MODE", "").strip().lower() == "llm":
        return None

    if project_dir is None:
        return None

    root = Path(project_dir)

    try:
        models_tree = ast.parse(
            (root / "app" / "models.py").read_text(encoding="utf-8-sig")
        )
        schemas_tree = ast.parse(
            (root / "app" / "schemas.py").read_text(encoding="utf-8-sig")
        )
    except (OSError, SyntaxError):
        return None

    endpoints = getattr(architecture, "api_endpoints", None) or []

    if not endpoints:
        return None

    model_names = _names(models_tree)
    schema_names = _names(schemas_tree)
    model_columns = _model_columns(models_tree)
    field_defaults = {
        name: _field_defaults(schemas_tree, name)
        for name in schema_names
    }

    classes = {}     # entity -> [method source]
    seen = set()

    for endpoint in endpoints:
        if isinstance(endpoint, dict):
            method = endpoint.get("method", "")
            path = endpoint.get("path", "")
            requires_auth = endpoint.get("requires_auth", False)
        else:
            method = getattr(endpoint, "method", "")
            path = getattr(endpoint, "path", "")
            requires_auth = getattr(endpoint, "requires_auth", False)

        if requires_auth:
            return None

        operation = derive_operation(method, path)

        if operation is None:
            return None

        # Nested creation (POST /parents/{id}/children) is not mapped.
        if operation["kind"] == "create" and operation["placeholders"]:
            return None

        if operation["name"] in seen:
            continue
        seen.add(operation["name"])

        source = _method(
            operation, model_columns, schema_names, model_names,
            field_defaults
        )

        if source is None:
            return None

        classes.setdefault(operation["entity"], []).append(source)

    if not classes:
        return None

    parts = [
        "from sqlalchemy import select\n"
        "from sqlalchemy.exc import IntegrityError\n"
        "from sqlalchemy.orm import Session\n"
        "\n"
        "from app import models, schemas\n"
        "\n"
        "\n"
        "class DuplicateValueError(Exception):\n"
        "    \"\"\"Raised when a unique value already exists.\"\"\"\n"
    ]

    for entity, methods in classes.items():
        parts.append(
            f"class CRUD{_camel(entity)}:\n"
            "\n"
            "    def __init__(self, db: Session):\n"
            "        self.db = db\n"
            "\n"
            + "\n".join(methods)
        )

    return "\n\n".join(parts).rstrip() + "\n"
