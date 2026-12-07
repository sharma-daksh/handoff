"""Deterministic functional API tests.

The Tester used to ask a small model for the test methods. The model wrote
tests that referenced undefined names (HTTPException), asserted response
bodies without the generated `id`, and tested operations that were never
approved (delete author), so a correct application failed its own tests.

The tests are derived from what HANDOFF already knows: the approved
endpoints, the generated schemas.py (request fields) and models.py (unique
columns). build_deterministic_api_tests() returns (methods_source, count),
or None when the project cannot be mapped safely (authenticated endpoints,
unknown request schemas, ...), in which case the Tester uses the model as
before.
"""

import ast
import re
from pathlib import Path

from backend.agents.routes_builder import _camel, derive_operation

MISSING_ID = 999999

# Identical to the harness written by the Tester (same marker).
HARNESS = (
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


# --------------------------------------------------
# SOURCE ANALYSIS
# --------------------------------------------------

def _class_fields(tree, class_name, seen=None):
    """Annotated fields of a pydantic class, including local base classes."""

    seen = seen or set()

    if class_name in seen:
        return None
    seen.add(class_name)

    node = next(
        (
            item for item in tree.body
            if isinstance(item, ast.ClassDef) and item.name == class_name
        ),
        None,
    )

    if node is None:
        return None

    fields = {}

    for base in node.bases:
        if isinstance(base, ast.Name):
            inherited = _class_fields(tree, base.id, seen)
            if inherited:
                fields.update(inherited)

    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            try:
                annotation = ast.unparse(item.annotation)
            except Exception:
                annotation = ""
            fields[item.target.id] = annotation

    return fields


def _unique_columns(models_tree):
    """{ClassName: {column, ...}} for columns declared with unique=True."""

    result = {}

    for node in models_tree.body:
        if not isinstance(node, ast.ClassDef):
            continue

        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                name, value = item.target.id, item.value
            elif (
                isinstance(item, ast.Assign)
                and len(item.targets) == 1
                and isinstance(item.targets[0], ast.Name)
            ):
                name, value = item.targets[0].id, item.value
            else:
                continue

            if not isinstance(value, ast.Call):
                continue

            if any(
                keyword.arg == "unique"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in value.keywords
            ):
                result.setdefault(node.name, set()).add(name)

    return result


def _sample_expression(field, annotation, counter_name="self._n"):
    """Python source of a valid-looking sample value."""

    text = annotation.lower()
    key = field.lower()

    if "bool" in text:
        return "True"
    if "datetime" in text:
        return '"2024-01-01T00:00:00"'
    if re.search(r"\bdate\b", text):
        return '"2024-01-01"'
    if "float" in text or "decimal" in text:
        return "9.99"
    if "int" in text and "str" not in text:
        return "2000" if "year" in key else "1"
    if "email" in text or "email" in key:
        return f'"sample-%d@example.com" % {counter_name}'

    return f'"sample-{field}-%d" % {counter_name}'


# --------------------------------------------------
# GENERATION
# --------------------------------------------------

def _path_format(path, args):
    template = re.sub(r"\{[^}]*\}", "{}", path)
    if "{}" not in template:
        return repr(template)
    return f"{template!r}.format({', '.join(args)})"


def build_deterministic_api_tests(root, architecture):
    """Return (class_body_source, test_count) or None."""

    root = Path(root)

    if isinstance(architecture, dict):
        endpoints = architecture.get("api_endpoints") or []
    else:
        endpoints = getattr(architecture, "api_endpoints", None) or []

    if not endpoints:
        return None

    try:
        schemas_tree = ast.parse(
            (root / "app" / "schemas.py").read_text(encoding="utf-8-sig")
        )
        models_tree = ast.parse(
            (root / "app" / "models.py").read_text(encoding="utf-8-sig")
        )
    except (OSError, SyntaxError):
        return None

    operations = {}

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

        operations.setdefault(operation["entity"], {}).setdefault(
            operation["kind"], operation
        )

    unique = _unique_columns(models_tree)

    # Request fields per entity that can be created.
    create_fields = {}

    for entity, kinds in operations.items():
        if "create" not in kinds:
            continue

        fields = _class_fields(schemas_tree, f"{_camel(entity)}Create")

        if not fields:
            return None

        create_fields[entity] = {
            name: annotation for name, annotation in fields.items()
            if name != "id"
        }

    if not create_fields:
        return None

    methods = []
    tests = []

    # Helpers ---------------------------------------------------------
    for entity, fields in create_fields.items():
        lines = [
            f"    def _payload_{entity}(self, **overrides):",
            "        self._n = getattr(self, \"_n\", 0) + 1",
            "        payload = {",
        ]

        for field, annotation in fields.items():
            if field.endswith("_id") and field != "id":
                parent = field[:-3]

                if parent not in create_fields:
                    return None

                lines.append(
                    f"            \"{field}\": self._create_{parent}()[\"id\"],"
                )
            else:
                lines.append(
                    f"            \"{field}\": "
                    f"{_sample_expression(field, annotation)},"
                )

        lines += [
            "        }",
            "        payload.update(overrides)",
            "        return payload",
            "",
            f"    def _create_{entity}(self, **overrides):",
            f"        payload = self._payload_{entity}(**overrides)",
            f"        response = self.client.post("
            f"\"{operations[entity]['create']['path']}\", json=payload)",
            "        self.assertIn(response.status_code, (200, 201), response.text)",
            "        data = response.json()",
            "        self.assertIsNotNone(data.get(\"id\"))",
            "        return data",
            "",
        ]
        methods.append("\n".join(lines))

    # Tests -----------------------------------------------------------
    for entity, kinds in operations.items():
        if entity not in create_fields:
            continue

        fields = create_fields[entity]
        camel = _camel(entity)
        create_path = kinds["create"]["path"]
        unique_fields = [
            f for f in fields if f in unique.get(camel, set())
        ]
        fk_fields = [
            f for f in fields if f.endswith("_id") and f != "id"
        ]

        def add(name, body):
            tests.append(name)
            methods.append(
                f"    def {name}(self):\n"
                + "\n".join(f"        {line}" for line in body)
                + "\n"
            )

        add(f"test_create_{entity}", [
            f"payload = self._payload_{entity}()",
            f"response = self.client.post(\"{create_path}\", json=payload)",
            "self.assertIn(response.status_code, (200, 201), response.text)",
            "data = response.json()",
            "self.assertIsNotNone(data.get(\"id\"))",
            "for key, value in payload.items():",
            "    if key in data:",
            "        self.assertEqual(data[key], value)",
        ])

        if "list" in kinds:
            add(f"test_list_{entity}s", [
                f"created = self._create_{entity}()",
                f"response = self.client.get(\"{kinds['list']['path']}\")",
                "self.assertEqual(response.status_code, 200, response.text)",
                "self.assertIn(created[\"id\"], "
                "[item[\"id\"] for item in response.json()])",
            ])

        if "get" in kinds:
            path = kinds["get"]["path"]
            add(f"test_get_{entity}", [
                f"created = self._create_{entity}()",
                f"response = self.client.get({_path_format(path, ['created[\"id\"]'])})",
                "self.assertEqual(response.status_code, 200, response.text)",
                "self.assertEqual(response.json()[\"id\"], created[\"id\"])",
            ])
            add(f"test_get_{entity}_not_found", [
                f"response = self.client.get({_path_format(path, [str(MISSING_ID)])})",
                "self.assertEqual(response.status_code, 404, response.text)",
            ])

        if "update" in kinds:
            path = kinds["update"]["path"]
            editable = next(
                (
                    f for f in fields
                    if f not in unique_fields
                    and f not in fk_fields
                    and "str" in fields[f].lower()
                ),
                None,
            )
            body = [
                f"created = self._create_{entity}()",
                f"payload = self._payload_{entity}()",
            ]
            if editable:
                body.append(f"payload[\"{editable}\"] = \"updated-value\"")
            body += [
                f"response = self.client.put("
                f"{_path_format(path, ['created[\"id\"]'])}, json=payload)",
                "self.assertEqual(response.status_code, 200, response.text)",
            ]
            if editable:
                body.append(
                    f"self.assertEqual(response.json()[\"{editable}\"], "
                    "\"updated-value\")"
                )
            add(f"test_update_{entity}", body)

            add(f"test_update_{entity}_not_found", [
                f"payload = self._payload_{entity}()",
                f"response = self.client.put("
                f"{_path_format(path, [str(MISSING_ID)])}, json=payload)",
                "self.assertEqual(response.status_code, 404, response.text)",
            ])

        if "delete" in kinds:
            path = kinds["delete"]["path"]
            body = [
                f"created = self._create_{entity}()",
                f"response = self.client.delete("
                f"{_path_format(path, ['created[\"id\"]'])})",
                "self.assertIn(response.status_code, (200, 204), response.text)",
            ]
            if "get" in kinds:
                body.append(
                    f"self.assertEqual(self.client.get("
                    f"{_path_format(kinds['get']['path'], ['created[\"id\"]'])})"
                    ".status_code, 404)"
                )
            add(f"test_delete_{entity}", body)
            add(f"test_delete_{entity}_not_found", [
                f"response = self.client.delete({_path_format(path, [str(MISSING_ID)])})",
                "self.assertEqual(response.status_code, 404, response.text)",
            ])

        if "list_by_parent" in kinds:
            operation = kinds["list_by_parent"]
            parent = operation["parent"]
            fk = f"{parent}_id"

            if fk in fields:
                path = operation["path"]
                add(f"test_list_{entity}s_by_{parent}", [
                    f"payload = self._payload_{entity}()",
                    f"created = self.client.post(\"{create_path}\", "
                    "json=payload).json()",
                    f"response = self.client.get("
                    f"{_path_format(path, [f'payload[\"{fk}\"]'])})",
                    "self.assertEqual(response.status_code, 200, response.text)",
                    "self.assertIn(created[\"id\"], "
                    "[item[\"id\"] for item in response.json()])",
                ])
                add(f"test_list_{entity}s_by_{parent}_not_found", [
                    f"response = self.client.get("
                    f"{_path_format(path, [str(MISSING_ID)])})",
                    "self.assertEqual(response.status_code, 404, response.text)",
                ])

        for field in unique_fields:
            add(f"test_duplicate_{field}_is_rejected_for_{entity}", [
                f"payload = self._payload_{entity}()",
                f"first = self.client.post(\"{create_path}\", json=payload)",
                "self.assertIn(first.status_code, (200, 201), first.text)",
                f"second = self.client.post(\"{create_path}\", json=payload)",
                "self.assertEqual(second.status_code, 409, second.text)",
            ])

        for field in fk_fields:
            add(f"test_{entity}_with_unknown_{field[:-3]}_is_rejected", [
                f"payload = self._payload_{entity}({field}={MISSING_ID})",
                f"response = self.client.post(\"{create_path}\", json=payload)",
                "self.assertTrue(400 <= response.status_code < 500, response.text)",
            ])

    if not tests:
        return None

    return "\n".join(methods).rstrip() + "\n", len(tests)
