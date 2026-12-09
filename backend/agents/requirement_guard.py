"""Deterministic pre-check of a project requirement.

HANDOFF builds one kind of project: a Python / FastAPI / SQLAlchemy / SQLite
REST API. Everything else used to be accepted silently and failed minutes
later (a question became an invented plan, "a Django blog" produced a FastAPI
app, ...). check_requirement() decides in milliseconds, without a model:

  "rejected"  cannot be built (question, chit-chat, other framework, not an
              API, too short / too long). The reasons say what to change.
  "warning"   can be built, but a part is less reliable (free-form text,
              authentication, an entity no endpoint mentions, ...).
  "ok"        entities with fields and endpoints are declared.

It uses only the standard library and text_utils, so it is cheap to call from
the web server, the pipeline and the UI.
"""

import os
import re

from backend.agents.text_utils import entity_key, normalize_requirement_text

MIN_LENGTH = 20
MAX_LENGTH = 8000

TEMPLATE = (
    "Build a <Name> REST API using Python, FastAPI, SQLite, SQLAlchemy 2.x "
    "and Pydantic v2.\n"
    "\n"
    "Database models\n"
    "Item\n"
    "- id: integer primary key\n"
    "- name: required string\n"
    "\n"
    "API endpoints\n"
    "- POST /items \u2014 create an item\n"
    "- GET /items \u2014 list all items\n"
    "- GET /items/{item_id} \u2014 retrieve one item\n"
)

RULES = [
    "One heading per entity, followed by its fields, one per line "
    "(\"- name: type\").",
    "Endpoints one per line: \"- METHOD /path \u2014 description\". "
    "They become the API exactly as written.",
    "A foreign key is a field named <entity>_id (for example author_id).",
    "The stack is fixed: Python, FastAPI, SQLAlchemy 2.x, SQLite, Pydantic v2.",
    "Authentication is supported but less tested than plain CRUD.",
]

_SECTION_NAMES = {
    "database models", "data models", "database entities", "data entities",
    "entities", "models", "database schema", "database structure",
    "api endpoints", "endpoints", "business rules", "business logic",
    "technical requirements", "technical rules", "project structure",
    "expected project structure", "expected project files",
    "completion requirements", "goal", "implementation requirements",
    "features", "requirements", "notes", "overview", "authors", "books",
}

_ENDPOINT = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?`?"
    r"(GET|POST|PUT|PATCH|DELETE)[ \t]+(/[^\s`]*)",
    re.IGNORECASE | re.MULTILINE,
)
_HEADING = re.compile(
    r"^(?:\d+[.)]\s*)?(?:\*\*|__)?([A-Z][A-Za-z0-9_ ]{0,40}?)(?:\*\*|__)?"
    r"(?:\s+(?:model|entity|table))?:?$"
)
_INLINE_ENTITY = re.compile(
    r"^([A-Z][A-Za-z0-9_]*)\s*:\s*"
    r"([a-z_][a-z0-9_]*(?:\s*,\s*[a-z_][a-z0-9_]*)*)\.?\s*$"
)
_FIELD_TYPED = re.compile(
    r"^[-*+]\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(?::|\(|\u2014|\u2013|-\s)\s*\S"
)
_FIELD_BARE = re.compile(r"^[-*+]\s+`?([a-z_][a-z0-9_]*)`?\s*$")

_BUILD_VERB = re.compile(
    r"\b(build|create|develop|implement|generate|make|design|write|"
    r"scaffold|set up|code)\b", re.IGNORECASE)
_SOFTWARE_WORD = re.compile(
    r"\b(api|rest|restful|endpoints?|crud|backend|back-end|service|"
    r"application|app|system|database|models?|server|fastapi|sqlalchemy|"
    r"pydantic)\b", re.IGNORECASE)
_QUESTION_START = re.compile(
    r"^\s*(what|how|why|who|when|where|which|can|could|would|should|is|are|"
    r"does|do|did|explain|tell me|define|describe|compare|difference|"
    r"give me|show me)\b", re.IGNORECASE)
_OTHER_STACK = re.compile(
    r"\b(django|flask|express\.?js|nestjs|node\.?js|spring boot|laravel|"
    r"ruby on rails|asp\.net|php|java|kotlin|golang)\b", re.IGNORECASE)
_NOT_AN_API = re.compile(
    r"\b(mobile app|android|ios app|iphone|website|web site|landing page|"
    r"game|command[- ]line|cli tool|desktop app|chrome extension|chatbot)\b",
    re.IGNORECASE)
_OTHER_DATABASE = re.compile(
    r"\b(postgres(?:ql)?|mysql|mariadb|mongodb|oracle|sql server|redis|"
    r"dynamodb|firebase)\b", re.IGNORECASE)
_AUTH = re.compile(
    r"\b(authenticat\w*|authoriz\w*|login|log in|logout|register|"
    r"registration|jwt|oauth|bearer|password)\b", re.IGNORECASE)
_NEGATION = re.compile(
    r"\b(no|not|without|never|avoid|don't|dont|exclude|excluding)\b",
    re.IGNORECASE)


def _requested(pattern, text):
    """Matches of `pattern` that are not negated shortly before them."""

    found = []
    for match in pattern.finditer(text):
        window = text[max(0, match.start() - 60):match.start()]
        if not _NEGATION.search(window):
            found.append(match.group(0).lower())
    return found


def _find_endpoints(text):
    return [(m.group(1).upper(), m.group(2).rstrip(".,;"))
            for m in _ENDPOINT.finditer(text)]


def _find_entities(text):
    entities = {}
    lines = [line.strip() for line in text.splitlines()]

    for index, line in enumerate(lines):
        if not line:
            continue

        inline = _INLINE_ENTITY.match(line)
        if inline:
            name = inline.group(1)
            if name.lower() not in _SECTION_NAMES:
                entities.setdefault(name, []).extend(
                    f.strip() for f in inline.group(2).split(","))
            continue

        heading = _HEADING.match(line)
        if not heading:
            continue

        name = heading.group(1).strip()
        if name.lower() in _SECTION_NAMES or len(name.split()) > 3:
            continue

        fields = []
        for follower in lines[index + 1:]:
            if not follower:
                if fields:
                    break
                continue
            field = _FIELD_TYPED.match(follower) or _FIELD_BARE.match(follower)
            if not field:
                break
            fields.append(field.group(1))

        if fields:
            entities.setdefault(name, fields)

    return entities


def check_requirement(requirement):
    """Return {"verdict", "problems", "warnings", "detected", "template"}."""

    text = normalize_requirement_text(requirement or "").strip()
    problems, warnings = [], []

    # Escape hatch if the check ever rejects something that should be built:
    # set HANDOFF_REQUIREMENT_CHECK=off.
    if os.getenv("HANDOFF_REQUIREMENT_CHECK", "").strip().lower() in {
        "off", "0", "false", "no"
    }:
        return {
            "verdict": "ok", "problems": [], "warnings": [],
            "detected": {"entities": {}, "endpoints": [],
                         "authentication": False},
            "template": None,
        }

    entities = _find_entities(text)
    endpoints = _find_endpoints(text)
    structured = bool(entities or endpoints)

    if len(text) < MIN_LENGTH:
        problems.append(
            f"The requirement is too short ({len(text)} characters, at least "
            f"{MIN_LENGTH} needed). Describe the API you want built.")
    elif len(text) > MAX_LENGTH:
        problems.append(
            f"The requirement is too long ({len(text)} characters, at most "
            f"{MAX_LENGTH}). Shorten it or split the project.")
    else:
        has_build_verb = bool(_BUILD_VERB.search(text))
        question = (
            (text.endswith("?") or _QUESTION_START.match(text))
            and not structured and not has_build_verb
        )

        if question:
            problems.append(
                "This looks like a question. HANDOFF builds software from a "
                "requirement; it does not answer questions. Describe the API "
                "to build instead (see the template).")
        elif not (structured or has_build_verb or _SOFTWARE_WORD.search(text)):
            problems.append(
                "This does not describe software to build. Describe the "
                "entities and endpoints of the REST API you want.")
        else:
            stacks = sorted(set(_requested(_OTHER_STACK, text)))
            if stacks:
                problems.append(
                    "HANDOFF generates Python / FastAPI / SQLAlchemy / SQLite "
                    "REST APIs only. Unsupported technology requested: "
                    + ", ".join(stacks) + ".")

            if (
                not structured
                and _NOT_AN_API.search(text)
                and not re.search(r"\b(api|rest|endpoints?)\b", text, re.I)
            ):
                problems.append(
                    "HANDOFF builds REST APIs, not websites, apps, games or "
                    "command-line tools.")

    if not problems:
        authentication = bool(_requested(_AUTH, text))
        databases = sorted(set(_requested(_OTHER_DATABASE, text)))

        if not structured:
            warnings.append(
                "Free-form description: no entities with fields and no "
                "endpoint lines were found, so the model has to invent them. "
                "Results are less reliable; the template shows a dependable "
                "format.")
        elif endpoints and not entities:
            warnings.append(
                "Endpoints were found but no entity with fields. The model "
                "will design the fields.")
        elif entities and not endpoints:
            warnings.append(
                "Entities were found but no endpoint lines "
                "(\"- METHOD /path \u2014 description\"). The model will "
                "design the API.")

        if entities and endpoints:
            mentioned = {
                entity_key(part)
                for _, path in endpoints
                for part in re.findall(r"[A-Za-z0-9_]+",
                                       re.sub(r"\{[^}]*\}", "", path))
            }
            for name in entities:
                if entity_key(name) not in mentioned:
                    warnings.append(
                        f"Entity {name} is not used by any endpoint and will "
                        "be ignored.")

        defined = {entity_key(name) for name in entities}
        for name, fields in entities.items():
            for field in fields:
                if field.endswith("_id") and field != "id":
                    target = field[:-3]
                    if entity_key(target) not in defined:
                        warnings.append(
                            f"{name}.{field} looks like a foreign key to "
                            f"'{target}', but no entity of that name is "
                            "defined.")

        if authentication:
            warnings.append(
                "Authentication was requested. It works through the model-"
                "written path, which is less tested than plain CRUD.")

        if databases:
            warnings.append(
                "The generated project always uses SQLite, not "
                + ", ".join(databases) + ".")

    verdict = "rejected" if problems else ("warning" if warnings else "ok")

    return {
        "verdict": verdict,
        "problems": problems,
        "warnings": warnings,
        "detected": {
            "entities": entities,
            "endpoints": [f"{m} {p}" for m, p in endpoints],
            "authentication": bool(_requested(_AUTH, text)),
        },
        "template": TEMPLATE if verdict != "ok" else None,
    }
