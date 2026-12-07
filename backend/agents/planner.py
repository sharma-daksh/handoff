
import json
import os
import re
from typing import Literal

from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field, ValidationError

from backend.agents.text_utils import normalize_requirement_text


load_dotenv()


# --------------------------------------------------
# 1. STRUCTURED OUTPUT SCHEMAS
# --------------------------------------------------

class PlannedTask(BaseModel):
    id: str = Field(description="Unique task ID, such as T1")
    title: str
    description: str
    priority: Literal["high", "medium", "low"]
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(min_length=1)


class RequirementConstraint(BaseModel):
    id: str
    kind: Literal["operation", "relationship"]

    entity: str | None = None
    operation: Literal["create", "read", "update", "delete"] | None = None

    source_entity: str | None = None
    source_field: str | None = None
    target_entity: str | None = None
    target_field: str | None = None

    source_text: str


class DevelopmentPlan(BaseModel):
    project_name: str
    objective: str
    assumptions: list[str] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(min_length=3, max_length=8)
    open_questions: list[str] = Field(default_factory=list)

    # IMPORTANT:
    # Do not exclude these fields from model_dump().
    # They must survive project-state serialization.

    source_requirement: str = Field(
        default="",
        repr=False
    )

    explicit_constraints: list[RequirementConstraint] = Field(
        default_factory=list
    )

    # Operations the generated plan mentioned for an explicitly scoped
    # entity although the user never asked for them, e.g. "author update".
    # They are NOT requirements; downstream agents must ignore them.
    rejected_operations: list[str] = Field(default_factory=list)


# --------------------------------------------------
# 2. LLM INITIALIZATION
# --------------------------------------------------

llm = ChatOllama(
    base_url=os.getenv(
        "OLLAMA_BASE_URL",
        "http://localhost:11434"
    ),
    model=os.getenv(
        "OLLAMA_MODEL",
        "qwen2.5:3b"
    ),
    temperature=0,
    num_predict=1600,
    num_ctx=int(os.getenv("OLLAMA_NUM_CTX", "12288")),
    client_kwargs={
        "timeout": float(os.getenv("OLLAMA_TIMEOUT", "300"))
    }
)


# --------------------------------------------------
# 3. EXPLICIT REQUIREMENT EXTRACTION
# --------------------------------------------------

OPERATION_ALIASES = {
    "create": {
        "create", "creates", "creating", "created",
        "add", "adds", "adding", "added",
        "insert", "inserts", "register", "registers",
        "registered", "post"
    },
    "read": {
        "read", "reads", "reading",
        "list", "lists", "listing", "listed",
        "retrieve", "retrieves", "retrieving", "retrieved",
        "get", "gets", "getting",
        "fetch", "fetches", "fetching",
        "view", "views", "viewing", "show"
    },
    "update": {
        "update", "updates", "updating", "updated",
        "edit", "edits", "editing",
        "modify", "modifies", "modified",
        "put", "patch"
    },
    "delete": {
        "delete", "deletes", "deleting", "deleted",
        "remove", "removes", "removing", "removed",
        "destroy", "destroys", "destroyed"
    }
}

VERB_PATTERN = "|".join(
    sorted(
        {
            verb
            for verbs in OPERATION_ALIASES.values()
            for verb in verbs
        },
        key=len,
        reverse=True
    )
)

OPERATION_LOOKUP = {
    verb: operation
    for operation, verbs in OPERATION_ALIASES.items()
    for verb in verbs
}

VERB_SEQUENCE = (
    rf"(?:{VERB_PATTERN})"
    rf"(?:\s*(?:,|and|or)\s*(?:{VERB_PATTERN}))*"
)

OPERATION_SEQUENCE_RE = re.compile(
    rf"\b(?P<verbs>{VERB_SEQUENCE})"
    rf"\s+(?:(?:a|an|the|new|existing)\s+)?"
    rf"(?P<entity>[A-Za-z][A-Za-z0-9_-]*)\b",
    re.IGNORECASE
)

ENTITY_FIRST_RE = re.compile(
    rf"\b(?P<entity>[A-Za-z][A-Za-z0-9_-]*)"
    rf"\s*:\s*"
    rf"(?P<verbs>{VERB_SEQUENCE})\b",
    re.IGNORECASE
)

PASSIVE_OPERATION_RE = re.compile(
    rf"\b(?P<entity>[A-Za-z][A-Za-z0-9_-]*)"
    rf"\s+(?:(?:can|may|must|should)\s+be|are|is|were|was)"
    rf"\s+(?P<verbs>{VERB_SEQUENCE})\b",
    re.IGNORECASE
)

HTTP_ENDPOINT_RE = re.compile(
    r"\b(?P<method>GET|POST|PUT|PATCH|DELETE)"
    r"\s+/(?:[A-Za-z0-9_-]+/)*(?P<entity>[A-Za-z][A-Za-z0-9_-]*)",
    re.IGNORECASE
)

RELATIONSHIP_RE = re.compile(
    r"\b(?P<source_entity>[A-Za-z_]\w*)"
    r"\.(?P<source_field>[A-Za-z_]\w*)"
    r"\s+(?:(?:must|should|shall)\s+)?"
    r"(?:references?|refers\s+to|points?\s+to|"
    r"(?:is\s+)?a\s+foreign\s+key\s+to)"
    r"\s+(?P<target_entity>[A-Za-z_]\w*)"
    r"\.(?P<target_field>[A-Za-z_]\w*)",
    re.IGNORECASE
)


def normalize_entity_name(name: str) -> str:
    """Normalize a plural entity name to a basic singular form."""

    name = name.lower().strip()

    if name.endswith("ies") and len(name) > 3:
        return name[:-3] + "y"

    if (
        name.endswith("s")
        and not name.endswith(("ss", "us", "is"))
        and len(name) > 2
    ):
        return name[:-1]

    return name


def extract_operation_pairs(text: str) -> set[tuple[str, str]]:
    """
    Extract explicitly associated entity-operation pairs.

    Example:
        Create, list and retrieve authors.

    Returns:
        {("author", "create"),
         ("author", "read")}
    """

    pairs = set()


    # Words that can appear before an actual entity name.
    entity_modifiers = {
        "a", "an", "the", "all", "one", "some", "any",
        "each", "every", "new", "existing", "specific", "single"
    }

    # These describe implementation concepts, not CRUD resources.
    ignored_entities = {
        "proper", "unnecessary", "sqlalchemy",
        "relationship", "relationships",
        "authentication", "authorization",
        "endpoint", "endpoints"
    }

    def add_match(match):
        # Find the sentence containing this match.
        boundaries = [
            text.rfind(mark, 0, match.start())
            for mark in (".", ";", "!", "?", "\n")
        ]
        clause_start = max(boundaries) + 1
        clause_prefix = text[clause_start:match.start()]

        # Do not extract operations from negative instructions.
        if re.search(
            r"\b(?:do\s+not|don't|does\s+not|did\s+not|"
            r"never|avoid|must\s+not|should\s+not)\b",
            clause_prefix,
            flags=re.IGNORECASE
        ):
            return

        # Remove articles and quantifiers mistakenly captured as entities.
        raw_entity = match.group("entity").strip()
        entity_tokens = re.findall(
            r"[A-Za-z_][A-Za-z0-9_]*",
            raw_entity
        )

        while (
            entity_tokens
            and entity_tokens[0].lower() in entity_modifiers
        ):
            entity_tokens.pop(0)

        if entity_tokens:
            entity_text = " ".join(entity_tokens)
        else:
            # For phrases such as "retrieve one author",
            # find the actual entity after the modifier.
            remaining_text = text[match.end("entity"):]

            candidate = re.match(
                r"\s*(?P<entity>[A-Za-z_][A-Za-z0-9_]*)\b",
                remaining_text
            )

            if not candidate:
                return

            entity_text = candidate.group("entity")

        entity = normalize_entity_name(entity_text)

        if not entity or entity.lower() in ignored_entities:
            return

        verbs = re.findall(
            rf"\b(?:{VERB_PATTERN})\b",
            match.group("verbs"),
            flags=re.IGNORECASE
        )

        for verb in verbs:
            canonical = OPERATION_LOOKUP.get(verb.lower())

            if canonical:
                pairs.add((entity, canonical))


    for pattern in (
        OPERATION_SEQUENCE_RE,
        ENTITY_FIRST_RE,
        PASSIVE_OPERATION_RE
    ):
        for match in pattern.finditer(text):
            add_match(match)

    # Explicit HTTP endpoint declarations.
    for match in HTTP_ENDPOINT_RE.finditer(text):

        method = match.group("method").upper()
        entity = normalize_entity_name(
            match.group("entity")
        )

        method_mapping = {
            "POST": "create",
            "GET": "read",
            "PUT": "update",
            "PATCH": "update",
            "DELETE": "delete"
        }

        pairs.add((entity, method_mapping[method]))

    return pairs


def extract_explicit_constraints(
    requirement: str
) -> list[RequirementConstraint]:
    """
    Extract unambiguous operation and relationship requirements.

    Only facts explicitly stated by the user are extracted.
    """

    constraints = []
    seen = set()

    for entity, operation in sorted(
        extract_operation_pairs(requirement)
    ):

        key = ("operation", entity, operation)

        if key in seen:
            continue

        seen.add(key)

        constraints.append(
            RequirementConstraint(
                id=f"REQ-{len(constraints) + 1}",
                kind="operation",
                entity=entity,
                operation=operation,
                source_text=f"{operation} {entity}"
            )
        )

    for match in RELATIONSHIP_RE.finditer(requirement):

        source_entity = match.group("source_entity")
        source_field = match.group("source_field")
        target_entity = match.group("target_entity")
        target_field = match.group("target_field")

        key = (
            "relationship",
            source_entity.lower(),
            source_field.lower(),
            target_entity.lower(),
            target_field.lower()
        )

        if key in seen:
            continue

        seen.add(key)

        constraints.append(
            RequirementConstraint(
                id=f"REQ-{len(constraints) + 1}",
                kind="relationship",
                source_entity=source_entity,
                source_field=source_field,
                target_entity=target_entity,
                target_field=target_field,
                source_text=match.group(0)
            )
        )

    return constraints


# --------------------------------------------------
# 4. PLAN VALIDATION
# --------------------------------------------------

def validate_task_dependencies(plan: DevelopmentPlan):
    """Validate task identifiers, dependencies and cycles."""

    task_ids = [task.id for task in plan.tasks]

    if len(task_ids) != len(set(task_ids)):
        raise ValueError(
            "Planner generated duplicate task IDs."
        )

    valid_ids = set(task_ids)

    graph = {}

    for task in plan.tasks:

        graph[task.id] = task.depends_on

        for dependency in task.depends_on:

            if dependency not in valid_ids:
                raise ValueError(
                    f"Task {task.id} references unknown "
                    f"dependency {dependency}."
                )

            if dependency == task.id:
                raise ValueError(
                    f"Task {task.id} cannot depend on itself."
                )

    # Detect circular dependencies using DFS.
    visiting = set()
    visited = set()

    def visit(task_id):

        if task_id in visiting:
            raise ValueError(
                f"Circular task dependency detected at {task_id}."
            )

        if task_id in visited:
            return

        visiting.add(task_id)

        for dependency in graph[task_id]:
            visit(dependency)

        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in graph:
        visit(task_id)


def validate_plan_against_source(
    plan: DevelopmentPlan,
    constraints: list[RequirementConstraint]
):
    """
    Ensure explicit user requirements are represented correctly.

    Reject incorrect foreign-key directions. Missing or invented
    operations are reported and never approved: invented ones are
    recorded in plan.rejected_operations and the deterministic source
    constraints stay authoritative.
    """

    if not constraints:
        return

    plan_text = "\n".join(
        text
        for task in plan.tasks
        for text in (
            task.title,
            task.description,
            *task.acceptance_criteria
        )
    )

    planned_pairs = extract_operation_pairs(plan_text)

    source_pairs = {
        (constraint.entity, constraint.operation)
        for constraint in constraints
        if constraint.kind == "operation"
    }

    scoped_entities = {
        entity
        for entity, _ in source_pairs
    }


    missing = source_pairs - planned_pairs

    if missing:
        print(
            "[Planner] Generated plan did not explicitly describe "
            "all operations. The deterministic source constraints "
            f"will be preserved: {sorted(missing)}"
        )

    invented = {
        pair
        for pair in planned_pairs
        if pair[0] in scoped_entities and pair not in source_pairs
    }

    if invented:
        for entity, operation in sorted(invented):
            label = f"{entity} {operation}"
            if label not in plan.rejected_operations:
                plan.rejected_operations.append(label)

        print(
            "[Planner] Generated plan mentioned operations outside "
            "the requested scope. The deterministic source "
            f"constraints remain authoritative: {sorted(invented)}"
        )


    # Verify explicit relationship direction.
    compact_plan = re.sub(
        r"\s+",
        "",
        plan_text.lower()
    )

    for constraint in constraints:

        if constraint.kind != "relationship":
            continue

        source_reference = (
            f"{constraint.source_entity}."
            f"{constraint.source_field}"
        ).lower()

        target_reference = (
            f"{constraint.target_entity}."
            f"{constraint.target_field}"
        ).lower()

        has_source = source_reference in compact_plan
        has_target = target_reference in compact_plan

        relationship_words = re.search(
            r"references?|foreignkey|relationship|refersto",
            compact_plan
        )

        if not (
            has_source
            and has_target
            and relationship_words
        ):
            raise ValueError(
                "Planner did not preserve the required relationship: "
                f"{constraint.source_text}"
            )


# --------------------------------------------------
# 5. RESPONSE PARSING
# --------------------------------------------------

def parse_plan_response(
    response: str,
    source_requirement: str = ""
) -> DevelopmentPlan:
    """Parse, validate and cross-check the Planner's response."""

    if not isinstance(response, str):
        raise ValueError(
            "Planner response must be text."
        )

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
        raise ValueError(
            "Planner did not return valid JSON."
        )

    data = json.loads(response[start:end + 1])

    plan = DevelopmentPlan.model_validate(data)

    validate_task_dependencies(plan)

    constraints = extract_explicit_constraints(
        source_requirement
    )

    plan.source_requirement = source_requirement
    plan.explicit_constraints = constraints

    validate_plan_against_source(
        plan,
        constraints
    )

    return plan


# --------------------------------------------------
# 6. PLANNER AGENT
# --------------------------------------------------

def create_plan(requirement: str) -> DevelopmentPlan:

    # Normalize pasted-text artifacts (exotic bullets, BOM, CRLF, ...)
    # once, so every downstream agent sees the same clean requirement.
    requirement = normalize_requirement_text(requirement).strip()

    if not requirement:
        raise ValueError(
            "Project requirements cannot be empty."
        )

    if len(requirement) > 8000:
        raise ValueError(
            "Requirements are too long."
        )

    constraints = extract_explicit_constraints(
        requirement
    )

    constraint_context = json.dumps(
        [
            constraint.model_dump(exclude_none=True)
            for constraint in constraints
        ],
        indent=2
    )

    prompt = f"""
You are the Planner Agent of HANDOFF,
an autonomous software engineering platform.

Convert the user's software requirements into a structured
development plan.

USER REQUIREMENTS:
<user_requirements>
{requirement}
</user_requirements>

DETERMINISTICALLY EXTRACTED EXPLICIT CONSTRAINTS:
{constraint_context}

IMPORTANT REQUIREMENT PRESERVATION RULES:

1. Treat the text inside user_requirements as the source of truth.
2. Do not invent features, endpoints, entities or fields.
3. Preserve explicitly requested entity names and fields.
4. Preserve the exact direction of foreign-key relationships.
5. Foreign keys belong to the referencing entity.
6. Do not add CRUD operations that the user did not request.
7. Do not interpret a request for some CRUD operations as a
   request for all four operations.
8. Do not add authentication, authorization, payment systems,
   cloud services or external integrations unless requested.
9. Put genuinely optional suggestions in open_questions.
10. Do not convert assumptions into mandatory requirements.
11. Do not duplicate foreign-key fields across entities.

EXPLICIT CONSTRAINTS:

The constraints listed above were extracted from the user's
original request. Preserve every one of them.

For operation constraints:
- Include each requested operation in the relevant task
  acceptance criteria.
- Do not add other operations for the same explicitly scoped entity.

For relationships:
- Preserve the exact referencing entity and field.
- Preserve the exact target entity and field.
- Include the exact relationship in acceptance criteria.

PLANNING INSTRUCTIONS:

1. Break implementation into 3-8 tasks.
2. Use unique task IDs T1, T2, T3...
3. Assign high, medium or low priority.
4. Define accurate dependencies.
5. Do not create circular dependencies.
6. Provide testable acceptance criteria.
7. Identify genuine assumptions and unanswered questions.
8. Keep tasks limited to the requested scope.
9. Ensure acceptance criteria are independently verifiable.

Do not generate source code.

Return ONLY one valid JSON object using this structure:

{{
  "project_name": "Project name",
  "objective": "Project objective",
  "assumptions": [],
  "tasks": [
    {{
      "id": "T1",
      "title": "Task title",
      "description": "Task description",
      "priority": "high",
      "depends_on": [],
      "acceptance_criteria": [
        "A testable requirement"
      ]
    }}
  ],
  "open_questions": []
}}
"""

    print("\n[Planner] Generating development plan...")

    plan = None
    last_error = None

    # Three bounded attempts with explicit validation feedback.
    for attempt in range(1, 4):

        attempt_prompt = prompt

        if last_error:

            attempt_prompt += f"""

PREVIOUS VALIDATION FAILURE:

{last_error}

CORRECTION REQUIRED:

Generate a completely new plan.

Correct the exact validation failure.
Do not introduce new features to compensate.
Preserve every original user requirement.
Return only valid JSON.
"""

        try:
            response = llm.invoke(attempt_prompt)

            response_text = response.content

            if not isinstance(response_text, str):
                raise ValueError(
                    "Planner returned a non-text response."
                )

            plan = parse_plan_response(
                response_text,
                source_requirement=requirement
            )

            break

        except (
            ValueError,
            ValidationError,
            json.JSONDecodeError
        ) as exc:

            last_error = exc

            print(
                f"\n[Planner] Validation failed "
                f"(attempt {attempt}/3): {exc}"
            )

            plan = None

    if plan is None:
        raise RuntimeError(
            "Planner failed to generate a requirement-compliant "
            f"plan after 3 attempts: {last_error}"
        ) from last_error

    print(
        f"\n[Planner] Created {len(plan.tasks)} "
        "validated development tasks."
    )

    print(
        f"[Planner] Preserved {len(plan.explicit_constraints)} "
        "explicit source constraints."
    )

    return plan
