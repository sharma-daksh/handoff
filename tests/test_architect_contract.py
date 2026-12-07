"""Regression tests B, C, D (+ project name, prompt hygiene, Notes API).

All tests run without an LLM: the Architect's response is a canned JSON
document that deliberately contains stale User/Note entities, a mangled
Author entity, forbidden endpoints and a hallucinated project name.
"""

import json
import unittest

from backend.agents import architect
from backend.agents.architect import (
    REQUIRED_FILE_ORDER,
    design_architecture,
    parse_architecture_response,
)
from backend.agents.planner import (
    DevelopmentPlan,
    PlannedTask,
    RequirementConstraint,
    extract_explicit_constraints,
)
from backend.agents.text_utils import normalize_requirement_text
from tests.test_architect_extraction import build_requirement

LIBRARY_REQUIREMENT = build_requirement("\u2981")

NOTES_REQUIREMENT = """Build a Personal Notes API using FastAPI.
1. Database models
User
- id: integer primary key
- username: required unique string
- password_hash: required string
Note
- id: integer primary key
- title: required string
- content: string
- user_id: foreign key referencing User.id
2. Features
Users can register and login. Authenticated users can create, list, view, update and delete their notes.
"""

TASK_IDS = ["T1", "T2", "T3"]

EXPECTED_LIBRARY_ENDPOINTS = {
    ("POST", "/authors"),
    ("GET", "/authors"),
    ("GET", "/authors/{author_id}"),
    ("POST", "/books"),
    ("GET", "/books"),
    ("GET", "/books/{book_id}"),
    ("PUT", "/books/{book_id}"),
    ("DELETE", "/books/{book_id}"),
    ("GET", "/authors/{author_id}/books"),
}


def make_plan(requirement, constraints=None):
    normalized = normalize_requirement_text(requirement).strip()
    if constraints is not None:
        constraints = [
            RequirementConstraint(
                id=f"REQ-{index}",
                source_text=f"test constraint {index}",
                **constraint,
            )
            for index, constraint in enumerate(constraints, start=1)
        ]
    return DevelopmentPlan(
        project_name="Whatever the planner called it",
        objective="Build the requested API.",
        tasks=[
            PlannedTask(
                id=task_id,
                title=f"Task {task_id}",
                description="Implement part of the API.",
                priority="high",
                depends_on=[],
                acceptance_criteria=["Works."],
            )
            for task_id in TASK_IDS
        ],
        source_requirement=normalized,
        explicit_constraints=(
            extract_explicit_constraints(normalized)
            if constraints is None
            else constraints
        ),
    )


def endpoint(method, path):
    return {
        "method": method,
        "path": path,
        "purpose": "x",
        "requires_auth": False,
    }


def stale_response(endpoints):
    """An Architect answer polluted with the old Notes example."""
    return json.dumps({
        "project_name": "UserManagementSystem",
        "architecture_summary": "Users own notes.",
        "technology_stack": ["Python", "FastAPI"],
        "file_structure": [
            {"path": path, "purpose": "x"} for path in REQUIRED_FILE_ORDER
        ],
        "database_entities": [
            {
                "name": "User",
                "fields": ["id", "email"],
                "relationships": [{
                    "name": "notes", "target_entity": "Note",
                    "cardinality": "one-to-many", "back_populates": "user",
                }],
            },
            {
                "name": "Note",
                "fields": ["id", "title"],          # user_id is missing
                "relationships": [{
                    "name": "user", "target_entity": "User",
                    "cardinality": "many-to-one", "foreign_key": "user_id",
                    "back_populates": "notes",
                }],
            },
            {"name": "authors", "fields": ["id"], "relationships": []},
        ],
        "api_endpoints": endpoints,
        "implementation_order": TASK_IDS,
        "design_decisions": ["x"],
        "open_questions": [],
    })


LIBRARY_ENDPOINTS = [
    endpoint(method, path) for method, path in sorted(EXPECTED_LIBRARY_ENDPOINTS)
]
FORBIDDEN_ENDPOINTS = [
    endpoint("PUT", "/authors/{author_id}"),
    endpoint("DELETE", "/authors/{author_id}"),
    endpoint("GET", "/users/me"),
    endpoint("POST", "/auth/login"),
]


class LibraryDesignTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.plan = make_plan(LIBRARY_REQUIREMENT)
        cls.design = parse_architecture_response(
            stale_response(LIBRARY_ENDPOINTS + FORBIDDEN_ENDPOINTS),
            cls.plan,
        )
        cls.entities = {
            entity.name: entity for entity in cls.design.database_entities
        }

    # B -----------------------------------------------------------------
    def test_B_stale_user_note_entities_are_removed(self):
        self.assertEqual(set(self.entities), {"Author", "Book"})

    def test_B_fields_come_from_the_original_contract(self):
        self.assertEqual(self.entities["Author"].fields, ["id", "name"])
        self.assertEqual(
            self.entities["Book"].fields,
            ["id", "title", "isbn", "publication_year", "author_id"],
        )

    # C -----------------------------------------------------------------
    def test_C_book_author_id_references_author_id(self):
        book, author = self.entities["Book"], self.entities["Author"]

        to_author = [
            r for r in book.relationships if r.target_entity == "Author"
        ]
        self.assertEqual(len(to_author), 1)
        self.assertEqual(to_author[0].cardinality, "many-to-one")
        self.assertEqual(to_author[0].foreign_key, "author_id")
        self.assertIn("author_id", book.fields)

        to_books = [
            r for r in author.relationships if r.target_entity == "Book"
        ]
        self.assertEqual(len(to_books), 1)
        self.assertEqual(to_books[0].cardinality, "one-to-many")

    def test_C_relationships_are_reciprocal(self):
        book, author = self.entities["Book"], self.entities["Author"]
        forward = book.relationships[0]
        backward = author.relationships[0]
        self.assertEqual(forward.back_populates, backward.name)
        self.assertEqual(backward.back_populates, forward.name)
        self.assertEqual(len(book.relationships), 1)
        self.assertEqual(len(author.relationships), 1)

    # D -----------------------------------------------------------------
    def test_D_only_requested_endpoints_remain(self):
        actual = {(e.method, e.path) for e in self.design.api_endpoints}
        self.assertEqual(actual, EXPECTED_LIBRARY_ENDPOINTS)

    def test_D_no_author_update_or_delete(self):
        author_writes = [
            e for e in self.design.api_endpoints
            if e.method in {"PUT", "PATCH", "DELETE"}
            and e.path.startswith("/authors")
        ]
        self.assertEqual(author_writes, [])

    def test_nested_author_books_route_is_kept(self):
        self.assertIn(
            ("GET", "/authors/{author_id}/books"),
            {(e.method, e.path) for e in self.design.api_endpoints},
        )

    def test_project_name_comes_from_the_requirement(self):
        self.assertEqual(
            self.design.project_name, "Library Catalog Management"
        )


class SafetyTests(unittest.TestCase):

    def test_missing_field_definitions_still_fail_loudly(self):
        # Validation is not weakened: operations on entities whose fields
        # were never defined must not be guessed from the LLM's output.
        requirement = (
            "Build a Shop API.\n"
            "Create and list products.\n"
        )
        plan = make_plan(requirement)
        with self.assertRaises(ValueError):
            parse_architecture_response(
                stale_response(LIBRARY_ENDPOINTS), plan
            )


class NotesApiStillWorks(unittest.TestCase):

    def test_personal_notes_contract_and_endpoints(self):
        constraints = [
            {"kind": "operation", "entity": "user", "operation": "create"},
            *[
                {"kind": "operation", "entity": "note", "operation": op}
                for op in ("create", "read", "update", "delete")
            ],
            {
                "kind": "relationship",
                "source_entity": "Note", "source_field": "user_id",
                "target_entity": "User", "target_field": "id",
            },
        ]
        plan = make_plan(NOTES_REQUIREMENT, constraints)
        design = parse_architecture_response(
            stale_response([endpoint("GET", "/anything")]), plan
        )

        entities = {e.name: e for e in design.database_entities}
        self.assertEqual(set(entities), {"User", "Note"})
        self.assertEqual(
            entities["Note"].fields,
            ["id", "title", "content", "user_id"],
        )
        self.assertEqual(
            {(e.method, e.path) for e in design.api_endpoints},
            {
                ("POST", "/auth/register"), ("POST", "/auth/login"),
                ("GET", "/notes"), ("POST", "/notes"),
                ("GET", "/notes/{note_id}"), ("PUT", "/notes/{note_id}"),
                ("DELETE", "/notes/{note_id}"),
            },
        )
        note_to_user = entities["Note"].relationships[0]
        self.assertEqual(note_to_user.foreign_key, "user_id")


class PromptHygieneTests(unittest.TestCase):

    def test_prompt_has_no_notes_or_placeholder_examples(self):
        captured = {}

        class FakeResponse:
            content = stale_response(LIBRARY_ENDPOINTS)

        class FakeLLM:
            def invoke(self, prompt):
                captured["prompt"] = prompt
                return FakeResponse()

        original = architect.llm
        architect.llm = FakeLLM()
        try:
            design_architecture(make_plan(LIBRARY_REQUIREMENT))
        finally:
            architect.llm = original

        prompt = captured["prompt"]
        for stale in ("Note", "user_id", "ExampleEntity",
                      "example-resources", '"notes"'):
            self.assertNotIn(stale, prompt, msg=f"stale text: {stale}")


if __name__ == "__main__":
    unittest.main()
