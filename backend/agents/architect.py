
import json
import os
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from langchain_ollama import ChatOllama

from backend.agents.planner import DevelopmentPlan
from backend.agents.text_utils import (
    entity_key,
    normalize_requirement_text,
)

# The Architect prompt (plan + requirement + rules) and its JSON answer
# do not fit the Planner's 4096-token context, so it gets its own
# model instance. Tune with OLLAMA_ARCHITECT_NUM_CTX / _NUM_PREDICT.
llm = ChatOllama(
    base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    model=os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
    temperature=0,
    num_predict=int(os.getenv("OLLAMA_ARCHITECT_NUM_PREDICT", "3000")),
    num_ctx=int(os.getenv("OLLAMA_ARCHITECT_NUM_CTX", "8192")),
    client_kwargs={"timeout": 240.0},
)


# --------------------------------------------------
# 1. ARCHITECTURE SCHEMAS
# --------------------------------------------------

class FileSpec(BaseModel):
    path: str
    purpose: str


class EntityRelationship(BaseModel):
    name: str
    target_entity: str

    cardinality: Literal[
        "one-to-one",
        "one-to-many",
        "many-to-one",
        "many-to-many"
    ]

    foreign_key: str | None = None
    back_populates: str


class DataEntity(BaseModel):
    name: str
    fields: list[str] = Field(min_length=1)

    relationships: list[EntityRelationship] = Field(
        default_factory=list
    )


class APIEndpoint(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str
    purpose: str
    requires_auth: bool = False


class ArchitectureDesign(BaseModel):
    project_name: str
    architecture_summary: str
    technology_stack: list[str]

    file_structure: list[FileSpec] = Field(
        min_length=7,
        max_length=7
    )

    database_entities: list[DataEntity] = Field(min_length=1)
    api_endpoints: list[APIEndpoint] = Field(min_length=1)

    implementation_order: list[str]

    design_decisions: list[str] = Field(min_length=1)
    open_questions: list[str] = Field(default_factory=list)

REQUIRED_FILE_ORDER = [
    "app/database.py",
    "app/models.py",
    "app/schemas.py",
    "app/crud.py",
    "app/security.py",
    "app/routes.py",
    "app/main.py",
]


def extract_model_field_contract(plan: DevelopmentPlan) -> dict[str, list[str]]:
    """Extract entity fields from Markdown or plain-text requirements.

    Entity names come from the Planner's deterministic constraints. This lets
    the parser recognize entity headings even when the UI strips Markdown
    heading/bold markers during copy and paste.
    """

    requirement = normalize_requirement_text(
        getattr(plan, "source_requirement", "") or ""
    )
    constraints = getattr(plan, "explicit_constraints", []) or []

    normalize_name = entity_key

    # Use deterministic requirement entities as the candidate headings.
    candidate_names: dict[str, str] = {}
    for constraint in constraints:
        if isinstance(constraint, dict):
            kind = constraint.get("kind")
            entity = constraint.get("entity")
            source_entity = constraint.get("source_entity")
            target_entity = constraint.get("target_entity")
        else:
            kind = getattr(constraint, "kind", None)
            entity = getattr(constraint, "entity", None)
            source_entity = getattr(constraint, "source_entity", None)
            target_entity = getattr(constraint, "target_entity", None)

        names = []
        if kind == "operation" and entity:
            names.append(entity)
        elif kind == "relationship":
            names.extend(name for name in (source_entity, target_entity) if name)

        for name in names:
            key = normalize_name(name)
            if key:
                candidate_names.setdefault(key, str(name).strip())

    contract: dict[str, list[str]] = {}
    current_entity: str | None = None
    in_entity_section = False

    model_section_names = {
        "database models", "data models", "database entities",
        "data entities", "entities", "models", "database schema",
        "database structure", "model definitions"
    }
    other_section_names = {
        "api endpoints", "endpoints", "business rules", "business logic",
        "technical requirements", "technical rules", "project structure",
        "expected project structure", "expected project files",
        "completion requirements", "goal", "implementation requirements",
        "non functional requirements", "non-functional requirements"
    }

    def clean_heading(value: str) -> str:
        value = value.strip()
        value = re.sub(r"^#{1,6}\s*", "", value)
        value = re.sub(r"^\s*\d+(?:\.\d+)*[.)]\s*", "", value)
        value = value.strip().strip("*_` ")
        return re.sub(r"\s+", " ", value).strip().rstrip(":").lower()

    def add_field(entity_name: str, field_name: str) -> None:
        field_name = field_name.strip().strip("`*_ ")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field_name):
            return
        fields = contract.setdefault(entity_name, [])
        if field_name not in fields:
            fields.append(field_name)

    def parse_inline_fields(entity_name: str, value: str) -> None:
        # Handles forms such as "Author: id, name".
        for item in re.split(r",|\band\b", value, flags=re.IGNORECASE):
            item = item.strip().strip("-*• `")
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\b", item)
            if match:
                add_field(entity_name, match.group(1))

    def match_entity_heading(line: str):
        candidate = line.strip()
        candidate = re.sub(r"^#{1,6}\s*", "", candidate)
        candidate = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)", "", candidate)
        candidate = candidate.strip()

        for key, canonical_name in candidate_names.items():
            # Accept bold/backtick/plain entity labels, optional "model" /
            # "entity" suffixes, and inline field lists after a colon/dash.
            pattern = (
                r"^(?:\*\*|__|`)?(?P<label>"
                + re.escape(canonical_name)
                + r")(?:\*\*|__|`)?"
                r"(?:\s+(?:model|entity|table))?"
                r"(?:\s*[:：—–-]\s*(?P<inline>.*))?$"
            )
            match = re.match(pattern, candidate, flags=re.IGNORECASE)
            if match:
                # Preserve the entity's original capitalization from the
                # user's requirement instead of the lowercase Planner label.
                return match.group("label"), (match.group("inline") or "")

            # Handle a plural heading when the constraint stores a singular.
            plural = canonical_name + ("es" if canonical_name.endswith(("s", "x", "z", "ch", "sh")) else "s")
            plural_pattern = (
                r"^(?:\*\*|__|`)?(?P<label>" + re.escape(plural) +
                r")(?:\*\*|__|`)?"
                r"(?:\s+(?:model|entity|table))?"
                r"(?:\s*[:：—–-]\s*(?P<inline>.*))?$"
            )
            plural_match = re.match(plural_pattern, candidate, flags=re.IGNORECASE)
            if plural_match:
                plural_label = plural_match.group("label")
                if plural_label.lower().endswith("ies"):
                    singular_label = plural_label[:-3] + "y"
                else:
                    singular_label = plural_label[:-1]
                return singular_label, (plural_match.group("inline") or "")

        return None

    # Recognize both Markdown headings (## 1. Database models) and plain text
    # section labels (1. Database models) that may result from UI copy/paste.
    for line in requirement.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        cleaned_heading = clean_heading(stripped)
        if cleaned_heading in model_section_names:
            in_entity_section = True
            current_entity = None
            continue

        entity_match = match_entity_heading(stripped)
        if entity_match:
            current_entity, inline_fields = entity_match
            in_entity_section = True
            contract.setdefault(current_entity, [])
            if inline_fields:
                parse_inline_fields(current_entity, inline_fields)
            continue

        # A subsequent section heading closes the model-fields section.
        has_heading_marker = bool(re.match(r"^#{1,6}\s*", stripped))
        has_numbered_section = bool(re.match(r"^\d+(?:\.\d+)*[.)]\s+", stripped))
        if in_entity_section and (
            cleaned_heading in other_section_names
            or (has_heading_marker and cleaned_heading not in model_section_names)
            or (has_numbered_section and cleaned_heading not in model_section_names)
        ):
            in_entity_section = False
            current_entity = None
            continue

        if not in_entity_section or current_entity is None:
            continue

        # Standard field declarations:
        #   - id: integer primary key
        #   - id (integer primary key)
        #   - id - integer primary key
        field_line = re.sub(r"^\s*(?:[-*+•]\s+|\d+[.)]\s+)", "", stripped)
        field_match = re.match(
            r"^(?:\*\*|__|`)?(?P<field>[A-Za-z_][A-Za-z0-9_]*)(?:\*\*|__|`)?"
            r"\s*(?::|：|\(|\s+[—–-]\s+).+$",
            field_line
        )
        if field_match:
            add_field(current_entity, field_match.group("field"))
            continue

        # Also accept bare bullet fields when the user gives a compact list:
        #   - id
        #   - title
        bare_field_match = re.fullmatch(
            r"\s*[-*+•]\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s*",
            stripped
        )
        if bare_field_match:
            add_field(current_entity, bare_field_match.group(1))
            continue

        # Markdown table rows: | id | integer | primary key |
        if "|" in stripped:
            cells = [cell.strip().strip("`*_ ") for cell in stripped.strip("|").split("|")]
            if len(cells) >= 2 and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", cells[0]):
                if cells[0].lower() not in {"field", "column", "name", "---", "id"} or len(cells) > 2:
                    add_field(current_entity, cells[0])

    # Relationship constraints provide a reliable fallback for FK fields.
    for constraint in constraints:
        if isinstance(constraint, dict):
            kind = constraint.get("kind")
            source_entity = constraint.get("source_entity")
            source_field = constraint.get("source_field")
            target_entity = constraint.get("target_entity")
            target_field = constraint.get("target_field")
        else:
            kind = getattr(constraint, "kind", None)
            source_entity = getattr(constraint, "source_entity", None)
            source_field = getattr(constraint, "source_field", None)
            target_entity = getattr(constraint, "target_entity", None)
            target_field = getattr(constraint, "target_field", None)

        if kind != "relationship":
            continue

        for entity_name, field_name in (
            (source_entity, source_field),
            (target_entity, target_field),
        ):
            if not entity_name or not field_name:
                continue
            canonical = candidate_names.get(normalize_name(entity_name), str(entity_name))
            if canonical in contract:
                add_field(canonical, str(field_name))

    # Keep the original spelling/order of entities and their fields.
    return {
        entity: fields
        for entity, fields in contract.items()
        if fields
    }


# --------------------------------------------------
# 1.5 CONTRACT HELPERS
# --------------------------------------------------

_METHOD_TO_OPERATION = {
    "POST": "create",
    "GET": "read",
    "PUT": "update",
    "PATCH": "update",
    "DELETE": "delete",
}

_GENERIC_NAME_WORDS = {
    "rest", "restful", "simple", "basic", "new", "web", "backend", "full"
}

_PROJECT_NAME_RE = re.compile(
    r"\b(?:build|create|develop|implement|design|generate)\s+"
    r"(?:(?:a|an|the)\s+)?"
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9 \-]{2,60}?)\s+"
    r"(?:rest(?:ful)?\s+)?"
    r"(?:api|application|app|system|service|backend|platform)\b",
    re.IGNORECASE,
)


def derive_project_name(plan, llm_name=None) -> str:
    """Name the project from the user's requirement, not from the LLM.

    Small local models tend to copy example names; the requirement's own
    opening sentence ("Build a Library Catalog Management REST API ...") is
    the most reliable source. Falls back to the Planner's name, then the
    LLM's, then a neutral default.
    """

    text = normalize_requirement_text(
        getattr(plan, "source_requirement", "") or ""
    ).strip()
    first_line = text.splitlines()[0] if text else ""

    match = _PROJECT_NAME_RE.search(first_line)
    if match:
        name = re.sub(r"\s+", " ", match.group("name")).strip()
        if name.lower() not in _GENERIC_NAME_WORDS:
            return name

    for candidate in (getattr(plan, "project_name", ""), llm_name):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()

    return "Generated Project"


def restrict_endpoints_to_requested_operations(endpoints, plan):
    """Drop endpoints for operations the user did not request.

    For every entity that has explicit operation constraints, an endpoint
    whose (entity, operation) pair is not among them is removed, for example
    PUT /authors/{id} when authors may only be created and read. The target
    entity of an endpoint is its last literal path segment, so
    GET /authors/{author_id}/books counts as reading books.
    An endpoint for a resource that has no operation constraint is kept only
    when the requirement mentions that resource (so a requested /auth/login
    survives, while an invented /users/me does not).
    """

    allowed = set()
    scoped = set()

    for constraint in getattr(plan, "explicit_constraints", []) or []:
        if isinstance(constraint, dict):
            kind = constraint.get("kind")
            entity = constraint.get("entity")
            operation = constraint.get("operation")
        else:
            kind = getattr(constraint, "kind", None)
            entity = getattr(constraint, "entity", None)
            operation = getattr(constraint, "operation", None)

        if kind == "operation" and entity and operation:
            allowed.add((entity_key(entity), operation))
            scoped.add(entity_key(entity))

    if not allowed:
        return endpoints

    requirement_words = {
        entity_key(word)
        for word in re.findall(
            r"[A-Za-z0-9]+",
            normalize_requirement_text(
                getattr(plan, "source_requirement", "") or ""
            ),
        )
    }

    kept = []

    for endpoint in endpoints:
        if not isinstance(endpoint, dict):
            kept.append(endpoint)
            continue

        method = str(endpoint.get("method", "")).upper()
        path = str(endpoint.get("path", ""))
        segments = [
            segment
            for segment in path.split("/")
            if segment
            and not (segment.startswith("{") and segment.endswith("}"))
        ]

        operation = _METHOD_TO_OPERATION.get(method)

        if not segments or operation is None:
            kept.append(endpoint)
            continue

        key = entity_key(segments[-1])

        if key in scoped:
            if (key, operation) not in allowed:
                print(
                    "[Architect] Removing endpoint outside the requested "
                    f"operations: {method} {path}"
                )
                continue
        elif requirement_words and not any(
            entity_key(word) in requirement_words
            for segment in segments
            for word in re.findall(r"[A-Za-z0-9]+", segment)
        ):
            # A resource the user never mentioned (for example /users/me or
            # /auth/login in a project without authentication) is invented.
            print(
                "[Architect] Removing endpoint for a resource that the "
                f"requirements never mention: {method} {path}"
            )
            continue

        kept.append(endpoint)

    return kept


# --------------------------------------------------
# 1.6 EXPLICIT ENDPOINTS AND TASK ORDER
# --------------------------------------------------

_ENDPOINT_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?`?"
    r"(?P<method>GET|POST|PUT|PATCH|DELETE)[ \t]+"
    r"(?P<path>/[^\s`]*)`?"
    r"(?:[ \t]*[:\u2014\u2013\-]+[ \t]*(?P<purpose>[^\n]+?))?"
    r"[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def extract_explicit_endpoints(requirement: str) -> list[dict]:
    """Return endpoints that the requirement declares one per line.

    Example line: "- POST /authors - create an author". When the user lists
    their endpoints this way, that list is the API contract.
    """

    endpoints = []
    seen = set()

    for match in _ENDPOINT_LINE_RE.finditer(
        normalize_requirement_text(requirement or "")
    ):
        method = match.group("method").upper()
        path = match.group("path").rstrip(".,;")
        key = (method, "/" + path.strip("/"))

        if key in seen:
            continue
        seen.add(key)

        purpose = (match.group("purpose") or "").strip().rstrip(".")
        purpose = (
            purpose[:1].upper() + purpose[1:]
            if purpose
            else f"{method} {path}"
        )

        endpoints.append({
            "method": method,
            "path": path,
            "purpose": purpose,
            "requires_auth": bool(
                re.search(
                    r"\b(?:authenticated|protected|requires?\s+auth)",
                    match.group(0),
                    re.IGNORECASE,
                )
            ),
        })

    return endpoints


def repair_implementation_order(order, plan):
    """Keep the LLM's task order when valid, else rebuild it.

    The rebuilt order is a stable topological sort of the Planner's own task
    dependencies. The strict validation later in parse_architecture_response
    still runs on the result.
    """

    tasks = {task.id: task for task in plan.tasks}

    def is_valid(candidate):
        if (
            not isinstance(candidate, list)
            or len(candidate) != len(set(candidate))
            or set(candidate) != set(tasks)
        ):
            return False

        done = set()
        for task_id in candidate:
            if not set(tasks[task_id].depends_on) <= done:
                return False
            done.add(task_id)
        return True

    if is_valid(order):
        return order

    result = []
    done = set()
    pending = [task.id for task in plan.tasks]

    while pending:
        next_id = next(
            (
                task_id for task_id in pending
                if set(tasks[task_id].depends_on) <= done
            ),
            None,
        )
        if next_id is None:
            return order  # cyclic dependencies: let validation report it
        result.append(next_id)
        done.add(next_id)
        pending.remove(next_id)

    print(
        "[Architect] Rebuilt implementation_order from the Planner's "
        "task dependencies."
    )
    return result


# --------------------------------------------------
# 2. RESPONSE PARSING AND VALIDATION
# --------------------------------------------------


def parse_architecture_response(
    response: str,
    plan: DevelopmentPlan
) -> ArchitectureDesign:

    # --------------------------------------------------
    # 1. CLEAN AND PARSE JSON RESPONSE
    # --------------------------------------------------

    response = re.sub(
        r"<think>.*?</think>",
        "",
        response,
        flags=re.DOTALL
    ).strip()

    response = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        response,
        flags=re.IGNORECASE
    ).strip()

    start = response.find("{")
    end = response.rfind("}")

    if start == -1 or end == -1:
        raise ValueError("Architect did not return valid JSON.")

    data = json.loads(response[start:end + 1])

    raw_entities = data.get("database_entities", [])

    if not isinstance(raw_entities, list):
        raise ValueError("database_entities must be a list.")

    # --------------------------------------------------
    # 2. NORMALIZE RELATIONSHIP FIELD NAMES
    # --------------------------------------------------

    entity_lookup = {
        entity.get("name"): entity
        for entity in raw_entities
        if isinstance(entity, dict) and entity.get("name")
    }

    for entity in raw_entities:

        if not isinstance(entity, dict):
            continue

        relationships = entity.get("relationships") or []
        entity["relationships"] = relationships

        for relationship in relationships:

            if not isinstance(relationship, dict):
                continue

            # Support alternate names generated by the LLM.
            if (
                "target_entity" not in relationship
                and "entity" in relationship
            ):
                relationship["target_entity"] = relationship.pop("entity")

            if (
                "cardinality" not in relationship
                and "type" in relationship
            ):
                relationship["cardinality"] = relationship.pop("type")

    # --------------------------------------------------
    # 3. INFER MISSING RELATIONSHIP NAMES
    # --------------------------------------------------

    for entity in raw_entities:

        if not isinstance(entity, dict):
            continue

        for relationship in entity.get("relationships", []):

            if not isinstance(relationship, dict):
                continue

            if relationship.get("name"):
                continue

            target = entity_lookup.get(
                relationship.get("target_entity")
            )

            if not target:
                continue

            reciprocal_matches = [
                item
                for item in target.get("relationships", [])
                if isinstance(item, dict)
                and item.get("target_entity") == entity.get("name")
                and item.get("back_populates")
            ]

            # Infer only when there is one unambiguous counterpart.
            if len(reciprocal_matches) == 1:
                relationship["name"] = (
                    reciprocal_matches[0]["back_populates"]
                )

    # --------------------------------------------------
    # 4. PRESERVE ORIGINAL USER DATABASE FIELD CONTRACT
    # --------------------------------------------------

    model_contract = extract_model_field_contract(plan)


    explicit_entity_keys = set()

    for constraint in getattr(plan, "explicit_constraints", []) or []:

        if isinstance(constraint, dict):
            kind = constraint.get("kind")
            entity = constraint.get("entity")
            source_entity = constraint.get("source_entity")
            target_entity = constraint.get("target_entity")
        else:
            kind = constraint.kind
            entity = constraint.entity
            source_entity = constraint.source_entity
            target_entity = constraint.target_entity

        if kind == "operation" and entity:
            explicit_entity_keys.add(entity_key(entity))

        elif kind == "relationship":
            if source_entity:
                explicit_entity_keys.add(entity_key(source_entity))

            if target_entity:
                explicit_entity_keys.add(entity_key(target_entity))

    # The original model-field contract is authoritative too. Include every
    # declared entity, not only entities that have an operation constraint.
    explicit_entity_keys.update(
        entity_key(name)
        for name in model_contract
    )

    print(
        "[Architect] Authoritative entity contract:",
        sorted(explicit_entity_keys)
    )




    # --------------------------------------------------
    # 4.5 ENFORCE THE ORIGINAL ENTITY CONTRACT (runs before any
    #     foreign-key or reciprocal-relationship inference)
    # --------------------------------------------------

    if explicit_entity_keys:

        # A whitelist without source field definitions is insufficient to
        # safely reconstruct database entities. Fail clearly rather than
        # allowing unrelated LLM-generated entities into the design.
        contract_by_key = {}

        for canonical_name, required_fields in model_contract.items():
            key = entity_key(canonical_name)

            if key in contract_by_key:
                raise ValueError(
                    "Ambiguous database entity names in the original "
                    f"field contract: {canonical_name}"
                )

            contract_by_key[key] = (canonical_name, required_fields)

        missing_contract = explicit_entity_keys - set(contract_by_key)

        if missing_contract:
            raise ValueError(
                "Cannot safely reconstruct required database entities "
                "because their original field definitions were not "
                f"extracted: {sorted(missing_contract)}"
            )

        # Index the LLM response by normalized entity name. Pluralized and
        # differently-cased names are matched, then rewritten canonically.
        existing_by_key = {}

        for entity in raw_entities:
            if not isinstance(entity, dict):
                continue

            key = entity_key(entity.get("name", ""))
            if key in explicit_entity_keys and key not in existing_by_key:
                existing_by_key[key] = entity

        canonical_names = {
            key: canonical_name
            for key, (canonical_name, _) in contract_by_key.items()
        }

        rebuilt_entities = []

        for key in sorted(explicit_entity_keys):
            canonical_name, required_fields = contract_by_key[key]
            existing = existing_by_key.get(key)

            if existing is None:
                print(
                    f"[Architect] Reconstructing omitted entity: "
                    f"{canonical_name}"
                )
                existing = {}

            relationships = existing.get("relationships", [])
            if not isinstance(relationships, list):
                relationships = []

            approved_relationships = []
            for relationship in relationships:
                if not isinstance(relationship, dict):
                    continue

                target_key = entity_key(
                    relationship.get("target_entity", "")
                )
                if target_key not in explicit_entity_keys:
                    continue

                # Store canonical target names so later lookups are stable.
                relationship = relationship.copy()
                relationship["target_entity"] = canonical_names[target_key]
                approved_relationships.append(relationship)

            rebuilt_entities.append({
                "name": canonical_name,
                "fields": required_fields.copy(),
                "relationships": approved_relationships
            })

        entities_by_key = {
            entity_key(entity["name"]): entity
            for entity in rebuilt_entities
        }

        def snake_identifier(name: str) -> str:
            return re.sub(
                r"(?<!^)(?=[A-Z])",
                "_",
                name
            ).lower()

        def pluralize_identifier(name: str) -> str:
            parts = name.split("_")
            last = parts[-1]

            if last.endswith("y") and len(last) > 1:
                parts[-1] = last[:-1] + "ies"
            elif not last.endswith("s"):
                parts[-1] = last + "s"

            return "_".join(parts)

        # Rebuild explicit relationships from the user's deterministic
        # relationship constraints, rather than retaining hallucinated FKs.
        for constraint in getattr(plan, "explicit_constraints", []) or []:

            if isinstance(constraint, dict):
                kind = constraint.get("kind")
                source_name = constraint.get("source_entity")
                source_field = constraint.get("source_field")
                target_name = constraint.get("target_entity")
                target_field = constraint.get("target_field")
            else:
                kind = constraint.kind
                source_name = constraint.source_entity
                source_field = constraint.source_field
                target_name = constraint.target_entity
                target_field = constraint.target_field

            if kind != "relationship":
                continue

            source = entities_by_key.get(entity_key(source_name or ""))
            target = entities_by_key.get(entity_key(target_name or ""))

            if source is None or target is None:
                continue

            if source_field not in source["fields"]:
                raise ValueError(
                    f"Required foreign key {source_field} is missing "
                    f"from entity {source['name']}."
                )

            if target_field and target_field not in target["fields"]:
                raise ValueError(
                    f"Foreign-key target field {target_field} is missing "
                    f"from entity {target['name']}."
                )

            source_relationship_name = snake_identifier(target["name"])
            target_relationship_name = pluralize_identifier(
                snake_identifier(source["name"])
            )

            # Replace any LLM-generated relationship for this same entity
            # pair; the source requirement determines its FK and direction.
            source["relationships"] = [
                relationship
                for relationship in source["relationships"]
                if entity_key(relationship.get("target_entity", ""))
                != entity_key(target["name"])
            ]
            target["relationships"] = [
                relationship
                for relationship in target["relationships"]
                if entity_key(relationship.get("target_entity", ""))
                != entity_key(source["name"])
            ]

            source["relationships"].append({
                "name": source_relationship_name,
                "target_entity": target["name"],
                "cardinality": "many-to-one",
                "foreign_key": source_field,
                "back_populates": target_relationship_name
            })

            target["relationships"].append({
                "name": target_relationship_name,
                "target_entity": source["name"],
                "cardinality": "one-to-many",
                "back_populates": source_relationship_name
            })

        # Fallback: infer conventional foreign-key relationships directly
        # from the preserved field contract when a relationship sentence was
        # not captured as an explicit constraint.
        for source in rebuilt_entities:
            for field_name in source["fields"]:
                if not field_name.endswith("_id") or field_name == "id":
                    continue

                target_key = entity_key(field_name[:-3])
                target = entities_by_key.get(target_key)

                if target is None or target is source:
                    continue

                existing = next(
                    (
                        relationship
                        for relationship in source["relationships"]
                        if entity_key(relationship.get("target_entity", ""))
                        == target_key
                        and relationship.get("foreign_key") == field_name
                    ),
                    None
                )

                if existing is not None:
                    existing_name = str(existing.get("name") or "")
                    counterpart = next(
                        (
                            relationship
                            for relationship in target["relationships"]
                            if relationship.get("name")
                            == existing.get("back_populates")
                            and entity_key(
                                relationship.get("target_entity", "")
                            ) == entity_key(source["name"])
                            and relationship.get("back_populates")
                            == existing_name
                        ),
                        None
                    )
                    counterpart_name = str(
                        (counterpart or {}).get("name") or ""
                    )

                    # A relationship attribute must never share a name with
                    # a column (for example "author_id"), and both sides
                    # must agree with each other.
                    if (
                        existing_name
                        and counterpart is not None
                        and existing_name not in source["fields"]
                        and counterpart_name not in target["fields"]
                        and not existing_name.endswith("_id")
                        and not counterpart_name.endswith("_id")
                    ):
                        continue

                    print(
                        "[Architect] Rebuilding relationship "
                        f"{source['name']}.{existing_name or '?'}: the "
                        "generated names are invalid."
                    )

                source_relationship_name = snake_identifier(target["name"])
                target_relationship_name = pluralize_identifier(
                    snake_identifier(source["name"])
                )

                # Remove a conflicting LLM-created relationship for this
                # pair before adding the field-contract-derived relation.
                source["relationships"] = [
                    relationship
                    for relationship in source["relationships"]
                    if entity_key(relationship.get("target_entity", ""))
                    != target_key
                ]
                target["relationships"] = [
                    relationship
                    for relationship in target["relationships"]
                    if entity_key(relationship.get("target_entity", ""))
                    != entity_key(source["name"])
                ]

                source["relationships"].append({
                    "name": source_relationship_name,
                    "target_entity": target["name"],
                    "cardinality": "many-to-one",
                    "foreign_key": field_name,
                    "back_populates": target_relationship_name
                })
                target["relationships"].append({
                    "name": target_relationship_name,
                    "target_entity": source["name"],
                    "cardinality": "one-to-many",
                    "back_populates": source_relationship_name
                })

        raw_entities = rebuilt_entities
        data["database_entities"] = raw_entities

        # Refresh the lookup after reconstruction so subsequent relationship
        # normalization uses only canonical, approved entities.
        entity_lookup = {
            entity["name"]: entity
            for entity in raw_entities
        }

    # --------------------------------------------------
    # 5. INFER FOREIGN KEYS WHERE POSSIBLE
    # --------------------------------------------------

    def infer_foreign_key(
        source_entity_name: str,
        referencing_entity: dict
    ) -> str | None:

        # Convert CamelCase entity names to snake_case.
        prefix = re.sub(
            r"(?<!^)(?=[A-Z])",
            "_",
            source_entity_name
        ).lower()

        candidate = f"{prefix}_id"

        if candidate in referencing_entity.get("fields", []):
            return candidate

        return None

    for entity in raw_entities:

        if not isinstance(entity, dict):
            continue

        for relationship in entity.get("relationships", []):

            if not isinstance(relationship, dict):
                continue

            if (
                relationship.get("cardinality") == "many-to-one"
                and not relationship.get("foreign_key")
            ):
                relationship["foreign_key"] = infer_foreign_key(
                    relationship.get("target_entity", ""),
                    entity
                )

    # --------------------------------------------------
    # 6. AUTOMATICALLY CREATE MISSING RECIPROCAL RELATIONSHIPS
    # --------------------------------------------------

    inverse_cardinality = {
        "one-to-one": "one-to-one",
        "one-to-many": "many-to-one",
        "many-to-one": "one-to-many",
        "many-to-many": "many-to-many"
    }

    for entity in raw_entities:

        if not isinstance(entity, dict):
            continue

        source_name = entity.get("name")

        # Use a copy because reciprocal relationships are added
        # to other entities during iteration.
        for relationship in list(entity.get("relationships", [])):

            if not isinstance(relationship, dict):
                continue

            target_name = relationship.get("target_entity")
            target = entity_lookup.get(target_name)

            if target is None:
                continue

            relationship_name = relationship.get("name")
            counterpart_name = relationship.get("back_populates")
            cardinality = relationship.get("cardinality")

            if not relationship_name or not counterpart_name:
                continue

            inverse = inverse_cardinality.get(cardinality)

            if inverse is None:
                continue

            target_relationships = target.setdefault(
                "relationships",
                []
            )

            counterpart = next(
                (
                    item
                    for item in target_relationships
                    if isinstance(item, dict)
                    and item.get("name") == counterpart_name
                ),
                None
            )

            # Create the inverse only when it is missing.
            if counterpart is None:

                inverse_relationship = {
                    "name": counterpart_name,
                    "target_entity": source_name,
                    "cardinality": inverse,
                    "back_populates": relationship_name
                }

                # For a generated many-to-one relationship,
                # infer the foreign key from the target entity.
                if inverse == "many-to-one":
                    foreign_key = infer_foreign_key(
                        source_name,
                        target
                    )

                    if foreign_key:
                        inverse_relationship["foreign_key"] = foreign_key

                target_relationships.append(
                    inverse_relationship
                )


    # Detect the explicitly specified User + Note CRUD API.
    source_requirement = (
        getattr(plan, "source_requirement", "") or ""
    )

    is_notes_api = (
        set(model_contract.keys()) == {"User", "Note"}
        and re.search(r"\bnotes?\b", source_requirement, re.I)
        and re.search(r"\b(?:register|registration)\b", source_requirement, re.I)
        and re.search(r"\blogin\b", source_requirement, re.I)
        and all(
            re.search(rf"\b{operation}\b", source_requirement, re.I)
            for operation in ("create", "list", "view", "update", "delete")
        )
    )

    if is_notes_api:

        # Build the endpoint contract directly from the user's
        # requested capabilities rather than trusting extra LLM routes.
        data["api_endpoints"] = [
            {
                "method": "POST",
                "path": "/auth/register",
                "purpose": "Register a user",
                "requires_auth": False
            },
            {
                "method": "POST",
                "path": "/auth/login",
                "purpose": "Authenticate a user and issue a JWT",
                "requires_auth": False
            },
            {
                "method": "GET",
                "path": "/notes",
                "purpose": "List the authenticated user's notes",
                "requires_auth": True
            },
            {
                "method": "POST",
                "path": "/notes",
                "purpose": "Create a note for the authenticated user",
                "requires_auth": True
            },
            {
                "method": "GET",
                "path": "/notes/{note_id}",
                "purpose": "Retrieve an individual owned note",
                "requires_auth": True
            },
            {
                "method": "PUT",
                "path": "/notes/{note_id}",
                "purpose": "Update an individual owned note",
                "requires_auth": True
            },
            {
                "method": "DELETE",
                "path": "/notes/{note_id}",
                "purpose": "Delete an individual owned note",
                "requires_auth": True
            }
        ]

    # --------------------------------------------------
    # 6.4 RESTRICT ENDPOINTS TO THE REQUESTED OPERATIONS
    # --------------------------------------------------

    # The User + Note API has its own fixed endpoint contract above.
    if not is_notes_api:
        explicit_endpoints = extract_explicit_endpoints(
            getattr(plan, "source_requirement", "") or ""
        )

        if explicit_endpoints:
            print(
                "[Architect] Using the "
                f"{len(explicit_endpoints)} endpoints declared in the "
                "requirement."
            )
            data["api_endpoints"] = explicit_endpoints
        else:
            data["api_endpoints"] = (
                restrict_endpoints_to_requested_operations(
                    data.get("api_endpoints", []),
                    plan
                )
            )

    # --------------------------------------------------
    # 6.5 NORMALIZE RELATIONSHIP CARDINALITY FROM FOREIGN KEYS
    # --------------------------------------------------

    for entity in raw_entities:

        source_name = entity.get("name")

        for relationship in entity.get("relationships", []):

            target_name = relationship.get("target_entity")
            target = entity_lookup.get(target_name)

            if target is None:
                continue

            counterpart = next(
                (
                    item
                    for item in target.get("relationships", [])
                    if item.get("name") == relationship.get("back_populates")
                ),
                None
            )

            if counterpart is None:
                continue

            # A foreign key in the source entity means many-to-one.
            source_fk = relationship.get("foreign_key")

            if source_fk not in entity.get("fields", []):
                source_fk = infer_foreign_key(target_name, entity)

            # A foreign key in the target entity means one-to-many.
            target_fk = infer_foreign_key(source_name, target)

            if source_fk:

                relationship["cardinality"] = "many-to-one"
                relationship["foreign_key"] = source_fk

                counterpart["cardinality"] = "one-to-many"
                counterpart.pop("foreign_key", None)

            elif target_fk:

                relationship["cardinality"] = "one-to-many"
                relationship.pop("foreign_key", None)

                counterpart["cardinality"] = "many-to-one"
                counterpart["foreign_key"] = target_fk
    # --------------------------------------------------
    # 7. STRICT PYDANTIC VALIDATION
    # --------------------------------------------------

    data["implementation_order"] = repair_implementation_order(
        data.get("implementation_order"),
        plan
    )

    data["project_name"] = derive_project_name(
        plan,
        data.get("project_name")
    )

    design = ArchitectureDesign.model_validate(data)

    # --------------------------------------------------
    # 8. VALIDATE DATABASE ENTITIES
    # --------------------------------------------------

    entity_names = [
        entity.name
        for entity in design.database_entities
    ]

    if len(entity_names) != len(set(entity_names)):
        raise ValueError(
            "Database entity names must be unique."
        )

    entity_lookup = {
        entity.name: entity
        for entity in design.database_entities
    }

    # --------------------------------------------------
    # 9. VALIDATE RELATIONSHIPS AND FOREIGN KEYS
    # --------------------------------------------------

    inverse_cardinality = {
        "one-to-one": "one-to-one",
        "one-to-many": "many-to-one",
        "many-to-one": "one-to-many",
        "many-to-many": "many-to-many"
    }

    for entity in design.database_entities:

        for relationship in entity.relationships:

            target = entity_lookup.get(
                relationship.target_entity
            )

            if target is None:
                raise ValueError(
                    f"{entity.name}.{relationship.name} references "
                    f"unknown entity {relationship.target_entity}."
                )

            # Validate foreign key existence.
            if relationship.foreign_key:

                if relationship.foreign_key not in entity.fields:
                    raise ValueError(
                        f"Foreign key {relationship.foreign_key} is missing "
                        f"from entity {entity.name}."
                    )

            # Find the matching relationship.
            counterpart = next(
                (
                    item
                    for item in target.relationships
                    if item.name == relationship.back_populates
                ),
                None
            )

            if counterpart is None:
                raise ValueError(
                    f"Missing matching relationship for "
                    f"{entity.name}.{relationship.name}."
                )

            # Verify matching relationship targets.
            if (
                counterpart.target_entity != entity.name
                or counterpart.back_populates != relationship.name
            ):
                raise ValueError(
                    f"Inconsistent back_populates between "
                    f"{entity.name} and {target.name}."
                )

            # Verify inverse relationship cardinality.
            expected_cardinality = inverse_cardinality.get(
                relationship.cardinality
            )

            if (
                expected_cardinality
                and counterpart.cardinality != expected_cardinality
            ):
                raise ValueError(
                    f"Inconsistent relationship cardinality between "
                    f"{entity.name}.{relationship.name} and "
                    f"{target.name}.{counterpart.name}."
                )

    # --------------------------------------------------
    # 10. VALIDATE API ENDPOINT UNIQUENESS
    # --------------------------------------------------

    endpoint_keys = set()

    for endpoint in design.api_endpoints:

        normalized_path = "/" + endpoint.path.strip("/")

        endpoint_key = (
            endpoint.method,
            normalized_path
        )

        if endpoint_key in endpoint_keys:
            raise ValueError(
                f"Duplicate API endpoint: "
                f"{endpoint.method} {normalized_path}."
            )

        endpoint_keys.add(endpoint_key)

        endpoint_name = (
            normalized_path.rstrip("/").split("/")[-1].lower()
        )

        if (
            endpoint_name in {"login", "register"}
            and endpoint.requires_auth
        ):
            raise ValueError(
                f"{endpoint_name} must be a public endpoint."
            )

    # --------------------------------------------------
    # 11. VALIDATE REQUIRED FILE STRUCTURE
    # --------------------------------------------------

    actual_paths = [
        item.path.replace("\\", "/")
        for item in design.file_structure
    ]

    if (
        len(actual_paths) != len(set(actual_paths))
        or set(actual_paths) != set(REQUIRED_FILE_ORDER)
    ):
        raise ValueError(
            "Architect must generate exactly the seven required "
            "HANDOFF project files."
        )

    # Enforce consistent module order.
    file_lookup = {
        item.path.replace("\\", "/"): item
        for item in design.file_structure
    }

    design.file_structure = [
        file_lookup[path]
        for path in REQUIRED_FILE_ORDER
    ]

    # --------------------------------------------------
    # 12. VALIDATE PLANNER TASK IDS
    # --------------------------------------------------

    expected_ids = {
        task.id
        for task in plan.tasks
    }

    actual_ids = design.implementation_order

    if len(actual_ids) != len(set(actual_ids)):
        raise ValueError(
            "Implementation order contains duplicate task IDs."
        )

    if set(actual_ids) != expected_ids:
        raise ValueError(
            f"Task ID mismatch. "
            f"Expected: {sorted(expected_ids)}. "
            f"Received: {sorted(set(actual_ids))}."
        )

    # --------------------------------------------------
    # 13. VALIDATE TASK DEPENDENCY ORDER
    # --------------------------------------------------

    tasks = {
        task.id: task
        for task in plan.tasks
    }

    completed = set()

    for task_id in actual_ids:

        dependencies = set(
            tasks[task_id].depends_on
        )

        if not dependencies.issubset(completed):
            raise ValueError(
                f"Task {task_id} appears before its dependencies."
            )

        completed.add(task_id)

    return design



# --------------------------------------------------
# 3. ARCHITECT AGENT
# --------------------------------------------------

def design_architecture(
    plan: DevelopmentPlan
) -> ArchitectureDesign:

    print("\n[Architect] Designing software architecture...")

    # The requirement and constraints are sent separately below; leaving
    # them out of the plan JSON avoids sending the requirement twice.
    plan_json = json.dumps(
        plan.model_dump(
            mode="json",
            exclude={"source_requirement", "explicit_constraints"}
        ),
        separators=(",", ":")
    )
    source_requirement = plan.source_requirement

    task_ids = json.dumps(
        [task.id for task in plan.tasks]
    )
    model_contract = extract_model_field_contract(plan)

    model_contract_text = "\n".join(
        f"- {entity}: {', '.join(fields)}"
        for entity, fields in model_contract.items()
    ) or "- No explicitly specified model fields."


    prompt = """
You are the Architect Agent of HANDOFF.

Your job is to convert an approved development plan
into a practical, complete and consistent FastAPI software
architecture.

Your architecture must be based on the ACTUAL USER REQUIREMENTS
and DEVELOPMENT PLAN.

Never reuse assumptions, entities, endpoints or features
from unrelated example projects.

DEVELOPMENT PLAN:
__PLAN_JSON__

TASK IDS:
__TASK_IDS__
APPROVED MODEL FIELD CONTRACT:

__MODEL_FIELD_CONTRACT__
ORIGINAL USER REQUIREMENTS:
__SOURCE_REQUIREMENT__

IMPORTANT:
The original user requirements are authoritative.
The Planner may summarize or omit details.
Never lose explicitly requested entities or fields.
Do not introduce features that the original user did not request.

IMPORTANT:
- These fields are mandatory.
- Include every listed field in its corresponding entity.
- Do not omit fields for brevity.
- The database_entities.fields array must contain
  database columns only.
- SQLAlchemy relationship attributes belong exclusively
  in the relationships array, never in fields.

TECHNICAL RULES:

1. Use Python, FastAPI and SQLite when specified by the user.
2. Use SQLAlchemy 2.x consistently for database operations.
3. Never mix raw sqlite3 database access with SQLAlchemy.
4. Use Pydantic v2 for request and response schemas.
5. Keep database models separate from API schemas.
6. Keep API routes separate from the main application.
7. If password authentication is requested, use the password
   hashing algorithm specified by the user.
8. If JWT authentication is requested, use the JWT library
   specified by the user.
9. Read secrets from environment variables.
10. Never hardcode passwords, credentials or secrets.
11. Do not introduce unrequested payment, cloud or external services.
12. Do not generate source code.
13. Do not introduce features that are absent from the
    user's requirements or approved development plan.
14. Respect the technology versions and libraries requested
    by the user.
15. If the user has explicitly specified entity names and fields,
    preserve them exactly.

FILE STRUCTURE:

You MUST define exactly these seven files, in this order:

1. app/database.py
   SQLAlchemy engine, DeclarativeBase, session factory
   and database dependency.

2. app/models.py
   SQLAlchemy ORM models, foreign keys and relationships.
   Every relationship must have a matching counterpart.

3. app/schemas.py
   Pydantic v2 request and response schemas.
   Separate creation schemas from response schemas.
   Never require clients to provide generated IDs,
   password hashes or server-managed fields.

4. app/crud.py
   All database create, read, update and delete operations.
   Import database models and SQLAlchemy Session.
   Do not define API endpoints or password hashing.

5. app/security.py
   Authentication and security utilities when required.
   Implement password hashing and verification using the
   user's requested algorithm.
   Implement JWT creation and validation using the
   user's requested library.
   Include the current-user authentication dependency
   when authentication is required.
   Do not invent authentication features when they
   are not requested.

6. app/routes.py
   FastAPI APIRouter and all API endpoints.
   Call CRUD functions for database operations.
   Use security dependencies for protected endpoints.
   Do not duplicate database operations.

7. app/main.py
   Create the FastAPI application.
   Initialize database tables.
   Include the API router.
   Do not define API endpoints here.

MODULE DEPENDENCIES:

- database.py must not import other application modules.
- models.py may import database.py.
- schemas.py must not import ORM models.
- crud.py may import database.py and models.py.
- security.py may import database.py, models.py and crud.py.
- routes.py may import crud.py, schemas.py and security.py.
- main.py may import models.py, database.py and routes.py.

All imports must be valid and must not create circular dependencies.
Every module must have a single responsibility.

DATABASE ARCHITECTURE RULES:

1. Identify every database entity required by the user.
2. Include every explicitly requested entity.
3. Preserve all explicitly requested entity fields.
4. Add primary keys and foreign keys where appropriate.
5. Define relationships based on actual application requirements.
6. Include matching relationships on both sides when
   bidirectional SQLAlchemy relationships are needed.
7. Use consistent back_populates names.
8. Do not invent unrelated entities.
9. Do not omit required entities or fields.
10. Ensure every foreign key references an existing entity.
- Do not represent software modules or utilities such as
  security.py, JWT handling or authentication services
  as database entities unless explicitly requested.
- Every relationship target must be an approved database entity.

API ARCHITECTURE RULES:

1. Identify every requested user-facing operation.
2. Represent every requested operation with one or more endpoints.
3. Choose appropriate HTTP methods.
4. Use consistent resource-oriented endpoint paths.
5. Define the purpose of every endpoint.
6. Mark authentication requirements accurately.
7. Include ownership restrictions wherever required.
8. Do not invent unrelated endpoints.
9. Avoid duplicate method and path combinations.
10. Include appropriate public and protected endpoints
    based on the actual requirements.
11. Every relationship MUST follow this exact schema
    (values in angle brackets are placeholders: replace them with the
    real names from the user's requirements):
{
  "name": "<attribute name on this entity>",
  "target_entity": "<name of the related entity>",
  "cardinality": "one-to-many | many-to-one | one-to-one | many-to-many",
  "foreign_key": "<foreign-key column; only on the many-to-one side>",
  "back_populates": "<attribute name on the related entity>"
}
12. Use ONLY these relationship field names:
    - name
    - target_entity
    - cardinality
    - foreign_key (when applicable)
    - back_populates
13. Never use alternative keys such as "entity" or "type".
14. A one-to-many relationship has two sides. Using placeholders:
Parent entity <Parent>:
{
  "name": "<children>",
  "target_entity": "<Child>",
  "cardinality": "one-to-many",
  "back_populates": "<parent>"
}
Child entity <Child> (it owns the foreign-key column <parent>_id, which
must also be listed in its fields):
{
  "name": "<parent>",
  "target_entity": "<Parent>",
  "cardinality": "many-to-one",
  "foreign_key": "<parent>_id",
  "back_populates": "<children>"
}
Replace every placeholder with real names from the user's requirements.
15. Ensure both sides have matching back_populates values.
16. Generate endpoints only for operations explicitly requested
    by the user or required by the development plan.

17. Do not add user profile endpoints such as GET /users/me
    unless profile retrieval was explicitly requested.

18. Authentication does not automatically imply a profile endpoint.

19. Do not add logout, password reset or email verification
    unless explicitly requested.
AUTHENTICATION RULES:

- Include authentication only when requested.
- If registration and login are requested, they must be
  public endpoints (requires_auth = false).
- Mark protected endpoints with requires_auth = true.
- Enforce ownership restrictions wherever required.
- Do not invent user roles, permissions or authorization
  features that the user did not request.
- Never expose password hashes in API response schemas.
- Never store plaintext passwords.
- Do not assume registration must return a JWT unless requested
  or clearly required by the specified authentication flow.

PLANNING AND IMPLEMENTATION RULES:

- Use only requested functionality.
- Define relevant database entities and relationships.
- Define API endpoints and authentication requirements.
- Explain important architecture decisions.
- Use the exact Planner task IDs in implementation_order.
- Include every task ID exactly once.
- Respect task dependencies when ordering tasks.
- Every requested user capability must be represented by
  one or more API endpoints.
- Every required database entity must be represented.
- Never omit endpoints or entities for brevity.
- Do not merge unrelated Planner tasks without justification.
- Do not create duplicate implementation responsibilities.
- Do not generate additional project modules.
- Generate the complete architecture for the supplied
  development plan, not merely the example architecture.
- Replace every example entity, endpoint and description
  with actual requirements from the user.
- The example JSON below demonstrates the required structure only.
  It does not prescribe the entities, fields or endpoints.

Return ONLY valid JSON.

Use this structure:

{
  "project_name": "Short name taken from the user's requirements",
  "architecture_summary": "Architecture description",
  "technology_stack": [
    "Python",
    "FastAPI",
    "SQLite",
    "SQLAlchemy 2.x",
    "Pydantic v2"
  ],
  "file_structure": [
    {
      "path": "app/database.py",
      "purpose": "Database connection and session management"
    },
    {
      "path": "app/models.py",
      "purpose": "SQLAlchemy ORM models and relationships"
    },
    {
      "path": "app/schemas.py",
      "purpose": "Pydantic request and response schemas"
    },
    {
      "path": "app/crud.py",
      "purpose": "Database CRUD operations"
    },
    {
      "path": "app/security.py",
      "purpose": "Authentication and security utilities when required"
    },
    {
      "path": "app/routes.py",
      "purpose": "API endpoints and route handlers"
    },
    {
      "path": "app/main.py",
      "purpose": "FastAPI application entry point"
    }
  ],
  "database_entities": [
    {
      "name": "<EntityName from the requirements>",
      "fields": [
        "<field name from the requirements>"
      ],
      "relationships": []
    }
  ],
  "api_endpoints": [
    {
      "method": "GET",
      "path": "/<resource-from-the-requirements>",
      "purpose": "<what this requested operation does>",
      "requires_auth": false
    }
  ],
  "implementation_order": __TASK_IDS__,
  "design_decisions": [
    "Keep database operations in the CRUD module.",
    "Keep API endpoints in the routes module.",
    "Use appropriate SQLAlchemy relationships and foreign keys.",
    "Keep request and response schemas separate.",
    "Keep authentication logic in the security module when required.",
    "Enforce authenticated-user ownership where required."
  ],
  "open_questions": []
}

FINAL VALIDATION BEFORE RETURNING JSON:

1. Exactly seven required files must be present.
2. All file paths must match the required file structure.
3. Every requested database entity must be included.
4. Every explicitly requested entity field must be preserved.
5. Every requested API capability must have an endpoint.
6. Every relationship must reference a valid entity.
7. Every relationship counterpart must be consistent.
8. Every endpoint must have the correct authentication setting.
9. Every Planner task ID must appear exactly once.
10. Implementation order must respect task dependencies.
11. No unrelated entities, endpoints or features may be introduced.
12. Return valid JSON without Markdown fences or explanations.
""".replace(
      "__PLAN_JSON__", plan_json
    ).replace(
      "__TASK_IDS__", task_ids
    ).replace(
        "__MODEL_FIELD_CONTRACT__", model_contract_text
    ).replace(
        "__SOURCE_REQUIREMENT__", source_requirement
    )


    response = llm.invoke(prompt)

    try:
        design = parse_architecture_response(
            response.content,
            plan
        )

    except (ValueError, ValidationError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Architect returned an invalid design: {exc}"
        ) from exc

    print(
        f"[Architect] Designed "
        f"{len(design.file_structure)} project modules."
    )
    return design
