
from backend.agents.planner import (
    extract_explicit_constraints,
    extract_operation_pairs,
    DevelopmentPlan,
    PlannedTask,
    validate_plan_against_source
)

requirement = """
Build a Library Catalog Management REST API.

Author: id, name.
Book: id, title, ISBN, publication_year, author_id.

Book.author_id must reference Author.id.

Features:
1. Create, list and retrieve authors.
2. Create, list, retrieve, update and delete books.
3. Filter books by author.
4. Prevent duplicate ISBNs.
5. Return 404 for missing records and 409 for duplicate ISBNs.
6. No authentication or unrelated features.
"""

constraints = extract_explicit_constraints(requirement)

print("EXTRACTED CONSTRAINTS:")
for item in constraints:
    print(item.model_dump(exclude_none=True))

assert {
    ("author", "create"),
    ("author", "read"),
    ("book", "create"),
    ("book", "read"),
    ("book", "update"),
    ("book", "delete")
}.issubset(extract_operation_pairs(requirement))

assert not any(
    item.kind == "operation"
    and item.entity == "author"
    and item.operation in {"update", "delete"}
    for item in constraints
)

assert any(
    item.kind == "relationship"
    and item.source_entity.lower() == "book"
    and item.source_field.lower() == "author_id"
    and item.target_entity.lower() == "author"
    and item.target_field.lower() == "id"
    for item in constraints
)

tasks = [
    PlannedTask(
        id="T1",
        title="Implement Author operations",
        description="Support author creation, listing and retrieval.",
        priority="high",
        acceptance_criteria=[
            "Create, list and retrieve authors."
        ]
    ),
    PlannedTask(
        id="T2",
        title="Implement Book operations",
        description="Implement requested book CRUD.",
        priority="high",
        depends_on=["T1"],
        acceptance_criteria=[
            "Create, list, retrieve, update and delete books.",
            "Book.author_id must reference Author.id."
        ]
    ),
    PlannedTask(
        id="T3",
        title="Implement book validation",
        description="Implement ISBN uniqueness and filtering.",
        priority="high",
        acceptance_criteria=[
            "Filter books by author.",
            "Duplicate ISBN returns HTTP 409.",
            "Missing records return HTTP 404."
        ]
    )
]

good_plan = DevelopmentPlan(
    project_name="Library Catalog API",
    objective="Manage authors and books.",
    tasks=tasks,
    source_requirement=requirement,
    explicit_constraints=constraints
)

validate_plan_against_source(good_plan, constraints)
print("\nPASS: Correct plan accepted.")

bad_tasks = [
    PlannedTask(
        id="T1",
        title="Author CRUD",
        description="Implement all author operations.",
        priority="high",
        acceptance_criteria=[
            "Create, list, retrieve, update and delete authors."
        ]
    ),
    *tasks[1:]
]

bad_plan = DevelopmentPlan(
    project_name="Library Catalog API",
    objective="Manage authors and books.",
    tasks=bad_tasks,
    source_requirement=requirement,
    explicit_constraints=constraints
)

validate_plan_against_source(bad_plan, constraints)

# Invented operations never become requirements: the source
# constraints stay authoritative and the invented operations are
# recorded on the plan.
assert not any(
    item.kind == "operation"
    and item.entity == "author"
    and item.operation in {"update", "delete"}
    for item in bad_plan.explicit_constraints
)
assert {"author update", "author delete"} <= set(
    bad_plan.rejected_operations
)
assert good_plan.rejected_operations == []
print("PASS: Invented Author operations recorded, not approved.")

serialized = good_plan.model_dump(mode="json")

assert serialized["source_requirement"] == requirement
assert len(serialized["explicit_constraints"]) == len(constraints)

print("PASS: Original requirements survive serialization.")
