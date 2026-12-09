"""Step 14 patcher for HANDOFF: requirement guard.

Run from the repository root:  python apply_step14.py

Creates   backend/agents/requirement_guard.py   (deterministic pre-check)
          tests/test_requirement_guard.py
Patches   backend/server.py   (422 with a clear message instead of a late
                               crash, warnings on the job, two new endpoints
                               for the UI: GET /api/requirements/template and
                               POST /api/requirements/check)
          backend/agents/pipeline.py   (same check for CLI / script use)

The rejection is returned as {"detail": "<message>", "problems": [...],
"template": "..."} so the current UI, which shows `detail`, keeps working.
Every edit asserts that its anchor exists exactly once.
"""

import sys
from pathlib import Path

ROOT = Path.cwd()
SERVER = ROOT / "backend" / "server.py"
PIPELINE = ROOT / "backend" / "agents" / "pipeline.py"
GUARD = ROOT / "backend" / "agents" / "requirement_guard.py"
TEST = ROOT / "tests" / "test_requirement_guard.py"

GUARD_SOURCE = '"""Deterministic pre-check of a project requirement.\n\nHANDOFF builds one kind of project: a Python / FastAPI / SQLAlchemy / SQLite\nREST API. Everything else used to be accepted silently and failed minutes\nlater (a question became an invented plan, "a Django blog" produced a FastAPI\napp, ...). check_requirement() decides in milliseconds, without a model:\n\n  "rejected"  cannot be built (question, chit-chat, other framework, not an\n              API, too short / too long). The reasons say what to change.\n  "warning"   can be built, but a part is less reliable (free-form text,\n              authentication, an entity no endpoint mentions, ...).\n  "ok"        entities with fields and endpoints are declared.\n\nIt uses only the standard library and text_utils, so it is cheap to call from\nthe web server, the pipeline and the UI.\n"""\n\nimport os\nimport re\n\nfrom backend.agents.text_utils import entity_key, normalize_requirement_text\n\nMIN_LENGTH = 20\nMAX_LENGTH = 8000\n\nTEMPLATE = (\n    "Build a <Name> REST API using Python, FastAPI, SQLite, SQLAlchemy 2.x "\n    "and Pydantic v2.\\n"\n    "\\n"\n    "Database models\\n"\n    "Item\\n"\n    "- id: integer primary key\\n"\n    "- name: required string\\n"\n    "\\n"\n    "API endpoints\\n"\n    "- POST /items \\u2014 create an item\\n"\n    "- GET /items \\u2014 list all items\\n"\n    "- GET /items/{item_id} \\u2014 retrieve one item\\n"\n)\n\nRULES = [\n    "One heading per entity, followed by its fields, one per line "\n    "(\\"- name: type\\").",\n    "Endpoints one per line: \\"- METHOD /path \\u2014 description\\". "\n    "They become the API exactly as written.",\n    "A foreign key is a field named <entity>_id (for example author_id).",\n    "The stack is fixed: Python, FastAPI, SQLAlchemy 2.x, SQLite, Pydantic v2.",\n    "Authentication is supported but less tested than plain CRUD.",\n]\n\n_SECTION_NAMES = {\n    "database models", "data models", "database entities", "data entities",\n    "entities", "models", "database schema", "database structure",\n    "api endpoints", "endpoints", "business rules", "business logic",\n    "technical requirements", "technical rules", "project structure",\n    "expected project structure", "expected project files",\n    "completion requirements", "goal", "implementation requirements",\n    "features", "requirements", "notes", "overview", "authors", "books",\n}\n\n_ENDPOINT = re.compile(\n    r"^[ \\t]*(?:[-*+][ \\t]+|\\d+[.)][ \\t]+)?`?"\n    r"(GET|POST|PUT|PATCH|DELETE)[ \\t]+(/[^\\s`]*)",\n    re.IGNORECASE | re.MULTILINE,\n)\n_HEADING = re.compile(\n    r"^(?:\\d+[.)]\\s*)?(?:\\*\\*|__)?([A-Z][A-Za-z0-9_ ]{0,40}?)(?:\\*\\*|__)?"\n    r"(?:\\s+(?:model|entity|table))?:?$"\n)\n_INLINE_ENTITY = re.compile(\n    r"^([A-Z][A-Za-z0-9_]*)\\s*:\\s*"\n    r"([a-z_][a-z0-9_]*(?:\\s*,\\s*[a-z_][a-z0-9_]*)*)\\.?\\s*$"\n)\n_FIELD_TYPED = re.compile(\n    r"^[-*+]\\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\\s*(?::|\\(|\\u2014|\\u2013|-\\s)\\s*\\S"\n)\n_FIELD_BARE = re.compile(r"^[-*+]\\s+`?([a-z_][a-z0-9_]*)`?\\s*$")\n\n_BUILD_VERB = re.compile(\n    r"\\b(build|create|develop|implement|generate|make|design|write|"\n    r"scaffold|set up|code)\\b", re.IGNORECASE)\n_SOFTWARE_WORD = re.compile(\n    r"\\b(api|rest|restful|endpoints?|crud|backend|back-end|service|"\n    r"application|app|system|database|models?|server|fastapi|sqlalchemy|"\n    r"pydantic)\\b", re.IGNORECASE)\n_QUESTION_START = re.compile(\n    r"^\\s*(what|how|why|who|when|where|which|can|could|would|should|is|are|"\n    r"does|do|did|explain|tell me|define|describe|compare|difference|"\n    r"give me|show me)\\b", re.IGNORECASE)\n_OTHER_STACK = re.compile(\n    r"\\b(django|flask|express\\.?js|nestjs|node\\.?js|spring boot|laravel|"\n    r"ruby on rails|asp\\.net|php|java|kotlin|golang)\\b", re.IGNORECASE)\n_NOT_AN_API = re.compile(\n    r"\\b(mobile app|android|ios app|iphone|website|web site|landing page|"\n    r"game|command[- ]line|cli tool|desktop app|chrome extension|chatbot)\\b",\n    re.IGNORECASE)\n_OTHER_DATABASE = re.compile(\n    r"\\b(postgres(?:ql)?|mysql|mariadb|mongodb|oracle|sql server|redis|"\n    r"dynamodb|firebase)\\b", re.IGNORECASE)\n_AUTH = re.compile(\n    r"\\b(authenticat\\w*|authoriz\\w*|login|log in|logout|register|"\n    r"registration|jwt|oauth|bearer|password)\\b", re.IGNORECASE)\n_NEGATION = re.compile(\n    r"\\b(no|not|without|never|avoid|don\'t|dont|exclude|excluding)\\b",\n    re.IGNORECASE)\n\n\ndef _requested(pattern, text):\n    """Matches of `pattern` that are not negated shortly before them."""\n\n    found = []\n    for match in pattern.finditer(text):\n        window = text[max(0, match.start() - 60):match.start()]\n        if not _NEGATION.search(window):\n            found.append(match.group(0).lower())\n    return found\n\n\ndef _find_endpoints(text):\n    return [(m.group(1).upper(), m.group(2).rstrip(".,;"))\n            for m in _ENDPOINT.finditer(text)]\n\n\ndef _find_entities(text):\n    entities = {}\n    lines = [line.strip() for line in text.splitlines()]\n\n    for index, line in enumerate(lines):\n        if not line:\n            continue\n\n        inline = _INLINE_ENTITY.match(line)\n        if inline:\n            name = inline.group(1)\n            if name.lower() not in _SECTION_NAMES:\n                entities.setdefault(name, []).extend(\n                    f.strip() for f in inline.group(2).split(","))\n            continue\n\n        heading = _HEADING.match(line)\n        if not heading:\n            continue\n\n        name = heading.group(1).strip()\n        if name.lower() in _SECTION_NAMES or len(name.split()) > 3:\n            continue\n\n        fields = []\n        for follower in lines[index + 1:]:\n            if not follower:\n                if fields:\n                    break\n                continue\n            field = _FIELD_TYPED.match(follower) or _FIELD_BARE.match(follower)\n            if not field:\n                break\n            fields.append(field.group(1))\n\n        if fields:\n            entities.setdefault(name, fields)\n\n    return entities\n\n\ndef check_requirement(requirement):\n    """Return {"verdict", "problems", "warnings", "detected", "template"}."""\n\n    text = normalize_requirement_text(requirement or "").strip()\n    problems, warnings = [], []\n\n    # Escape hatch if the check ever rejects something that should be built:\n    # set HANDOFF_REQUIREMENT_CHECK=off.\n    if os.getenv("HANDOFF_REQUIREMENT_CHECK", "").strip().lower() in {\n        "off", "0", "false", "no"\n    }:\n        return {\n            "verdict": "ok", "problems": [], "warnings": [],\n            "detected": {"entities": {}, "endpoints": [],\n                         "authentication": False},\n            "template": None,\n        }\n\n    entities = _find_entities(text)\n    endpoints = _find_endpoints(text)\n    structured = bool(entities or endpoints)\n\n    if len(text) < MIN_LENGTH:\n        problems.append(\n            f"The requirement is too short ({len(text)} characters, at least "\n            f"{MIN_LENGTH} needed). Describe the API you want built.")\n    elif len(text) > MAX_LENGTH:\n        problems.append(\n            f"The requirement is too long ({len(text)} characters, at most "\n            f"{MAX_LENGTH}). Shorten it or split the project.")\n    else:\n        has_build_verb = bool(_BUILD_VERB.search(text))\n        question = (\n            (text.endswith("?") or _QUESTION_START.match(text))\n            and not structured and not has_build_verb\n        )\n\n        if question:\n            problems.append(\n                "This looks like a question. HANDOFF builds software from a "\n                "requirement; it does not answer questions. Describe the API "\n                "to build instead (see the template).")\n        elif not (structured or has_build_verb or _SOFTWARE_WORD.search(text)):\n            problems.append(\n                "This does not describe software to build. Describe the "\n                "entities and endpoints of the REST API you want.")\n        else:\n            stacks = sorted(set(_requested(_OTHER_STACK, text)))\n            if stacks:\n                problems.append(\n                    "HANDOFF generates Python / FastAPI / SQLAlchemy / SQLite "\n                    "REST APIs only. Unsupported technology requested: "\n                    + ", ".join(stacks) + ".")\n\n            if (\n                not structured\n                and _NOT_AN_API.search(text)\n                and not re.search(r"\\b(api|rest|endpoints?)\\b", text, re.I)\n            ):\n                problems.append(\n                    "HANDOFF builds REST APIs, not websites, apps, games or "\n                    "command-line tools.")\n\n    if not problems:\n        authentication = bool(_requested(_AUTH, text))\n        databases = sorted(set(_requested(_OTHER_DATABASE, text)))\n\n        if not structured:\n            warnings.append(\n                "Free-form description: no entities with fields and no "\n                "endpoint lines were found, so the model has to invent them. "\n                "Results are less reliable; the template shows a dependable "\n                "format.")\n        elif endpoints and not entities:\n            warnings.append(\n                "Endpoints were found but no entity with fields. The model "\n                "will design the fields.")\n        elif entities and not endpoints:\n            warnings.append(\n                "Entities were found but no endpoint lines "\n                "(\\"- METHOD /path \\u2014 description\\"). The model will "\n                "design the API.")\n\n        if entities and endpoints:\n            mentioned = {\n                entity_key(part)\n                for _, path in endpoints\n                for part in re.findall(r"[A-Za-z0-9_]+",\n                                       re.sub(r"\\{[^}]*\\}", "", path))\n            }\n            for name in entities:\n                if entity_key(name) not in mentioned:\n                    warnings.append(\n                        f"Entity {name} is not used by any endpoint and will "\n                        "be ignored.")\n\n        defined = {entity_key(name) for name in entities}\n        for name, fields in entities.items():\n            for field in fields:\n                if field.endswith("_id") and field != "id":\n                    target = field[:-3]\n                    if entity_key(target) not in defined:\n                        warnings.append(\n                            f"{name}.{field} looks like a foreign key to "\n                            f"\'{target}\', but no entity of that name is "\n                            "defined.")\n\n        if authentication:\n            warnings.append(\n                "Authentication was requested. It works through the model-"\n                "written path, which is less tested than plain CRUD.")\n\n        if databases:\n            warnings.append(\n                "The generated project always uses SQLite, not "\n                + ", ".join(databases) + ".")\n\n    verdict = "rejected" if problems else ("warning" if warnings else "ok")\n\n    return {\n        "verdict": verdict,\n        "problems": problems,\n        "warnings": warnings,\n        "detected": {\n            "entities": entities,\n            "endpoints": [f"{m} {p}" for m, p in endpoints],\n            "authentication": bool(_requested(_AUTH, text)),\n        },\n        "template": TEMPLATE if verdict != "ok" else None,\n    }\n'
TEST_SOURCE = '"""The requirement guard accepts what HANDOFF can build and explains the rest."""\n\nimport os\nimport unittest\nfrom unittest import mock\n\nfrom backend.agents.requirement_guard import (\n    MAX_LENGTH,\n    TEMPLATE,\n    check_requirement,\n)\n\nLIBRARY = """\\ufeffBuild a Library Catalog Management REST API using Python, FastAPI, SQLite, SQLAlchemy 2.x, and Pydantic v2.\n1. Database models\nAuthor\n\\u2981 id: integer primary key\n\\u2981 name: required string\nBook\n\\u2981 id: integer primary key\n\\u2981 title: required string\n\\u2981 isbn: required unique string\n\\u2981 publication_year: integer\n\\u2981 author_id: foreign key referencing Author.id\n2. API endpoints\nAuthors\n\\u2981 POST /authors \\u2014 create an author\n\\u2981 GET /authors \\u2014 list all authors\n\\u2981 GET /authors/{author_id} \\u2014 retrieve one author\nBooks\n\\u2981 POST /books \\u2014 create a book\n\\u2981 GET /books \\u2014 list all books\n\\u2981 GET /books/{book_id} \\u2014 retrieve one book\n\\u2981 PUT /books/{book_id} \\u2014 update a book\n\\u2981 DELETE /books/{book_id} \\u2014 delete a book\n\\u2981 GET /authors/{author_id}/books \\u2014 list books belonging to an author\n3. Business rules\n\\u2981 ISBN values must be unique. Return HTTP 409 for duplicate ISBN.\n\\u2981 Return HTTP 404 when the requested author or book does not exist.\nDo not add authentication, authorization, payment functionality, or unrelated endpoints.\n"""\n\n\ndef verdict(text):\n    return check_requirement(text)["verdict"]\n\n\nclass Accepted(unittest.TestCase):\n\n    def test_the_library_requirement_from_the_web_ui_is_ok(self):\n        result = check_requirement(LIBRARY)\n        self.assertEqual(result["verdict"], "ok", result)\n        self.assertEqual(set(result["detected"]["entities"]),\n                         {"Author", "Book"})\n        self.assertEqual(len(result["detected"]["endpoints"]), 9)\n        self.assertFalse(result["detected"]["authentication"])\n        self.assertIsNone(result["template"])\n\n    def test_the_template_itself_is_ok(self):\n        self.assertEqual(verdict(TEMPLATE), "ok")\n\n    def test_crlf_and_other_bullets(self):\n        text = LIBRARY.replace("\\u2981", "-").replace("\\n", "\\r\\n")\n        self.assertEqual(verdict(text), "ok")\n\n    def test_inline_entity_form(self):\n        text = ("Build a library API.\\nAuthor: id, name.\\n"\n                "Book: id, title, author_id.\\n"\n                "- POST /authors - create\\n- POST /books - create")\n        result = check_requirement(text)\n        self.assertEqual(result["verdict"], "ok", result)\n        self.assertEqual(result["detected"]["entities"]["Book"],\n                         ["id", "title", "author_id"])\n\n    def test_negated_authentication_is_not_a_warning(self):\n        text = ("Build a notes REST API. Do not add authentication.\\n"\n                "Note\\n- id: integer\\n- title: string\\n"\n                "- POST /notes - create a note")\n        self.assertEqual(verdict(text), "ok")\n\n\nclass Rejected(unittest.TestCase):\n\n    def assert_rejected(self, text, fragment):\n        result = check_requirement(text)\n        self.assertEqual(result["verdict"], "rejected", result)\n        self.assertTrue(any(fragment in p for p in result["problems"]),\n                        result["problems"])\n        self.assertEqual(result["template"], TEMPLATE)\n\n    def test_questions(self):\n        self.assert_rejected("what is FastAPI and how does it work?",\n                             "question")\n        self.assert_rejected("Explain the difference between PUT and PATCH",\n                             "question")\n\n    def test_chit_chat(self):\n        self.assert_rejected("hello there how are you doing today",\n                             "does not describe software")\n\n    def test_other_frameworks(self):\n        self.assert_rejected("Build me a Django blog with comments", "django")\n        self.assert_rejected("Create a REST API with Express.js and Node.js",\n                             "node")\n\n    def test_things_that_are_not_apis(self):\n        self.assert_rejected("make a mobile app for tracking my expenses",\n                             "REST APIs")\n        self.assert_rejected("Build a website with a landing page",\n                             "REST APIs")\n\n    def test_length_limits(self):\n        self.assert_rejected("make api", "too short")\n        self.assert_rejected("", "too short")\n        self.assert_rejected("x" * (MAX_LENGTH + 1), "too long")\n\n    def test_a_question_that_also_asks_for_a_build_is_not_a_question(self):\n        text = "Can you build a REST API for a todo list application?"\n        self.assertNotEqual(verdict(text), "rejected")\n\n\nclass Warnings(unittest.TestCase):\n\n    def messages(self, text):\n        result = check_requirement(text)\n        self.assertEqual(result["verdict"], "warning", result)\n        return " ".join(result["warnings"])\n\n    def test_free_form_description(self):\n        self.assertIn("Free-form", self.messages(\n            "Build a REST API for a todo list application"))\n\n    def test_authentication(self):\n        text = ("Build a notes API.\\nNote\\n- id: integer\\n- title: string\\n"\n                "Users can register and login with JWT.\\n"\n                "- POST /notes - create a note")\n        self.assertIn("Authentication", self.messages(text))\n\n    def test_entity_that_no_endpoint_uses(self):\n        text = ("Build an API.\\nAuthor\\n- id: integer\\n- name: string\\n"\n                "Book\\n- id: integer\\n- title: string\\n"\n                "- POST /books - create a book")\n        self.assertIn("Entity Author is not used", self.messages(text))\n\n    def test_foreign_key_to_an_undefined_entity(self):\n        text = ("Build an API.\\nBook\\n- id: integer\\n- author_id: integer\\n"\n                "- POST /books - create a book")\n        self.assertIn("foreign key to \'author\'", self.messages(text))\n\n    def test_endpoints_without_entities_and_the_reverse(self):\n        self.assertIn("no entity", self.messages(\n            "Build an API.\\n- POST /items - create an item"))\n        self.assertIn("no endpoint lines", self.messages(\n            "Build an API.\\nItem\\n- id: integer\\n- name: string"))\n\n    def test_other_database(self):\n        text = TEMPLATE + "Use PostgreSQL for storage.\\n"\n        self.assertIn("SQLite", self.messages(text))\n\n\nclass EscapeHatch(unittest.TestCase):\n\n    def test_check_can_be_switched_off(self):\n        with mock.patch.dict(os.environ, {"HANDOFF_REQUIREMENT_CHECK": "off"}):\n            self.assertEqual(verdict("what is FastAPI and how does it work?"),\n                             "ok")\n        self.assertEqual(verdict("what is FastAPI and how does it work?"),\n                         "rejected")\n\n\nclass NeverCrashes(unittest.TestCase):\n\n    def test_odd_inputs(self):\n        odd = [None, "", " ", "\\n\\n", "?", "- - -", "{}", "\\x00\\x01",\n               "\\ud83d\\ude00" * 50, "A\\n- b\\nC\\n- d\\n" * 300, "x" * 100000,\n               "GET", "GET /", "POST /a /b /c", ":::", "Item\\n-"]\n        for text in odd:\n            with self.subTest(text=repr(text)[:30]):\n                result = check_requirement(text)\n                self.assertIn(result["verdict"],\n                              {"ok", "warning", "rejected"})\n                self.assertEqual(\n                    set(result),\n                    {"verdict", "problems", "warnings", "detected",\n                     "template"})\n\n\nif __name__ == "__main__":\n    unittest.main()\n'


def read(path):
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def write(path, text, crlf):
    path.write_bytes(
        (text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        sys.exit(f"ABORT: anchor '{label}' found {count} times (need 1).")
    return text.replace(old, new)


def patch_server():
    text, crlf = read(SERVER)

    if "check_requirement" in text:
        print("server.py already patched - skipped.")
        return

    text = replace_once(
        text,
        "from fastapi.responses import FileResponse\n",
        "from fastapi.responses import FileResponse, JSONResponse\n",
        "responses import")
    text = replace_once(
        text,
        "from backend.agents.pipeline import run_pipeline\n",
        "from backend.agents.pipeline import run_pipeline\n"
        "from backend.agents.requirement_guard import (\n"
        "    MAX_LENGTH,\n"
        "    MIN_LENGTH,\n"
        "    RULES,\n"
        "    TEMPLATE,\n"
        "    check_requirement,\n"
        ")\n",
        "pipeline import")
    # Length rules (20 / 8000) are enforced by the guard with a clear message.
    text = replace_once(
        text,
        "        min_length=20,\n        max_length=20000,\n",
        "        min_length=1,\n        max_length=20000,\n",
        "ProjectRequest length")

    text = replace_once(
        text,
        "# --------------------------------------------------\n"
        "# CREATE PROJECT\n"
        "# --------------------------------------------------\n",
        "# --------------------------------------------------\n"
        "# REQUIREMENT CHECK AND TEMPLATE\n"
        "# --------------------------------------------------\n"
        "\n"
        "class RequirementCheckRequest(BaseModel):\n"
        "    requirement: str = Field(default=\"\", max_length=50000)\n"
        "\n"
        "\n"
        "@app.get(\"/api/requirements/template\")\n"
        "def requirement_template():\n"
        "    return {\n"
        "        \"template\": TEMPLATE,\n"
        "        \"rules\": RULES,\n"
        "        \"min_length\": MIN_LENGTH,\n"
        "        \"max_length\": MAX_LENGTH,\n"
        "    }\n"
        "\n"
        "\n"
        "@app.post(\"/api/requirements/check\")\n"
        "def requirement_check(request: RequirementCheckRequest):\n"
        "    return check_requirement(request.requirement)\n"
        "\n"
        "\n"
        "# --------------------------------------------------\n"
        "# CREATE PROJECT\n"
        "# --------------------------------------------------\n",
        "create project header")

    text = replace_once(
        text,
        "def create_project(request: ProjectRequest):\n"
        "    with jobs_lock:\n",
        "def create_project(request: ProjectRequest):\n"
        "    check = check_requirement(request.requirement)\n"
        "\n"
        "    if check[\"verdict\"] == \"rejected\":\n"
        "        return JSONResponse(\n"
        "            status_code=422,\n"
        "            content={\n"
        "                \"detail\": \" \".join(check[\"problems\"]),\n"
        "                \"problems\": check[\"problems\"],\n"
        "                \"template\": TEMPLATE,\n"
        "            },\n"
        "        )\n"
        "\n"
        "    with jobs_lock:\n",
        "create_project start")
    text = replace_once(
        text,
        "            \"requirement\": request.requirement,\n",
        "            \"requirement\": request.requirement,\n"
        "            \"warnings\": check[\"warnings\"],\n",
        "job warnings")
    text = replace_once(
        text,
        "            \"finished_at\": None,\n        }\n\n    try:\n",
        "            \"finished_at\": None,\n        }\n\n"
        "        for warning in check[\"warnings\"]:\n"
        "            jobs[job_id][\"logs\"].append({\n"
        "                \"stage\": \"queued\",\n"
        "                \"message\": f\"Warning: {warning}\",\n"
        "                \"time\": datetime.now(timezone.utc).isoformat(),\n"
        "            })\n"
        "\n    try:\n",
        "job warning logs")
    text = replace_once(
        text,
        "    return {\n        \"job_id\": job_id,\n"
        "        \"status\": \"queued\",\n    }\n",
        "    return {\n        \"job_id\": job_id,\n"
        "        \"status\": \"queued\",\n"
        "        \"warnings\": check[\"warnings\"],\n    }\n",
        "create_project response")

    write(SERVER, text, crlf)
    print("server.py patched.")


def patch_pipeline():
    text, crlf = read(PIPELINE)

    if "check_requirement" in text:
        print("pipeline.py already patched - skipped.")
        return

    text = replace_once(
        text,
        "from backend.agents.review_repair import review_and_repair\n",
        "from backend.agents.review_repair import review_and_repair\n"
        "from backend.agents.requirement_guard import check_requirement\n",
        "pipeline import")
    text = replace_once(
        text,
        "    if max_repair_rounds < 0:\n"
        "        raise ValueError(\"max_repair_rounds cannot be negative.\")\n",
        "    if max_repair_rounds < 0:\n"
        "        raise ValueError(\"max_repair_rounds cannot be negative.\")\n"
        "\n"
        "    check = check_requirement(requirement)\n"
        "\n"
        "    if check[\"verdict\"] == \"rejected\":\n"
        "        raise ValueError(\n"
        "            \"Requirement not accepted: \" + \" \".join(check[\"problems\"])\n"
        "        )\n"
        "\n"
        "    for warning in check[\"warnings\"]:\n"
        "        print(f\"[HANDOFF] Requirement warning: {warning}\")\n",
        "pipeline check")
    write(PIPELINE, text, crlf)
    print("pipeline.py patched.")


def main():
    for path in (SERVER, PIPELINE, ROOT / "backend" / "agents" / "text_utils.py"):
        if not path.is_file():
            sys.exit(f"ABORT: missing {path}. Run from the repo root.")

    GUARD.write_text(GUARD_SOURCE, encoding="utf-8")
    print("backend/agents/requirement_guard.py written.")

    (ROOT / "tests").mkdir(exist_ok=True)
    (ROOT / "tests" / "__init__.py").touch()
    TEST.write_text(TEST_SOURCE, encoding="utf-8")
    print("tests/test_requirement_guard.py written.")

    patch_server()
    patch_pipeline()
    print("Done. Run: python -m unittest tests.test_requirement_guard -v")


if __name__ == "__main__":
    main()
