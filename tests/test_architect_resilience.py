"""Resilience tests: a small local model can ignore the requirement entirely.

The canned LLM answer below is a complete "User Management" design (the
actual failure seen in the web UI). The Architect must still produce the
Library Catalog contract from the requirement, with an LLM answer that has
no usable endpoints and an invalid task order.
"""

import json
import unittest

from backend.agents import architect
from backend.agents.architect import (
    REQUIRED_FILE_ORDER,
    design_architecture,
    extract_explicit_endpoints,
    parse_architecture_response,
    repair_implementation_order,
)
from backend.agents.text_utils import normalize_requirement_text
from tests.test_architect_contract import (
    EXPECTED_LIBRARY_ENDPOINTS,
    LIBRARY_REQUIREMENT,
    TASK_IDS,
    make_plan,
)


def hallucinated_user_management(order=None):
    def ep(method, path):
        return {"method": method, "path": path, "purpose": "x",
                "requires_auth": True}

    return json.dumps({
        "project_name": "UserManagementSystem",
        "architecture_summary": "Users and roles.",
        "technology_stack": ["Python", "FastAPI"],
        "file_structure": [
            {"path": p, "purpose": "x"} for p in REQUIRED_FILE_ORDER
        ],
        "database_entities": [
            {"name": "User", "fields": ["id", "email"], "relationships": []},
            {"name": "Role", "fields": ["id", "name"], "relationships": []},
        ],
        "api_endpoints": [
            ep("GET", "/users"), ep("POST", "/users"),
            ep("GET", "/users/{user_id}/roles"),
            ep("DELETE", "/users/{user_id}/roles/{role_id}"),
        ],
        "implementation_order": order if order is not None else TASK_IDS,
        "design_decisions": ["x"],
        "open_questions": [],
    })


class HallucinatedDesignIsRecovered(unittest.TestCase):

    def test_library_contract_survives_a_unrelated_llm_answer(self):
        design = parse_architecture_response(
            hallucinated_user_management(order=["T3", "T3", "T9"]),
            make_plan(LIBRARY_REQUIREMENT),
        )
        self.assertEqual(
            {e.name for e in design.database_entities}, {"Author", "Book"}
        )
        self.assertEqual(
            {(e.method, e.path) for e in design.api_endpoints},
            EXPECTED_LIBRARY_ENDPOINTS,
        )
        self.assertEqual(design.implementation_order, TASK_IDS)
        self.assertEqual(design.project_name, "Library Catalog Management")

    def test_llm_endpoints_are_filtered_when_none_are_declared(self):
        # Requirement without "- METHOD /path" lines: the fallback filter
        # removes endpoints for resources the user never mentioned.
        requirement = (
            LIBRARY_REQUIREMENT
            .split("2. API endpoints")[0]
            + "Create an author.\nList all authors.\nCreate a book.\n"
              "List all books.\nUpdate a book.\nDelete a book.\n"
        )
        plan = make_plan(requirement)
        response = json.loads(hallucinated_user_management())
        response["api_endpoints"] = [
            {"method": "GET", "path": "/books", "purpose": "x",
             "requires_auth": False},
            {"method": "PUT", "path": "/authors/{author_id}", "purpose": "x",
             "requires_auth": False},
            {"method": "GET", "path": "/users", "purpose": "x",
             "requires_auth": False},
        ]
        design = parse_architecture_response(json.dumps(response), plan)
        self.assertEqual(
            {(e.method, e.path) for e in design.api_endpoints},
            {("GET", "/books")},
        )


class ExplicitEndpointParsing(unittest.TestCase):

    def test_parses_every_declared_endpoint(self):
        found = extract_explicit_endpoints(LIBRARY_REQUIREMENT)
        self.assertEqual(
            {(e["method"], e["path"]) for e in found},
            EXPECTED_LIBRARY_ENDPOINTS,
        )
        self.assertEqual(len(found), 9)
        purposes = {e["path"]: e["purpose"] for e in found
                    if e["method"] == "POST"}
        self.assertEqual(purposes["/authors"], "Create an author")
        self.assertFalse(any(e["requires_auth"] for e in found))

    def test_plain_prose_mentions_are_not_endpoints(self):
        text = "Use GET /books to list things. We may POST /x later."
        self.assertEqual(extract_explicit_endpoints(text), [])

    def test_ascii_dash_and_authenticated_marker(self):
        found = extract_explicit_endpoints(
            "- GET /notes - list notes (authenticated)\n"
            "1. POST /auth/login: log in\n"
        )
        self.assertEqual(
            [(e["method"], e["path"], e["requires_auth"]) for e in found],
            [("GET", "/notes", True), ("POST", "/auth/login", False)],
        )


class TaskOrderRepair(unittest.TestCase):

    def test_valid_order_is_kept(self):
        plan = make_plan(LIBRARY_REQUIREMENT)
        self.assertEqual(
            repair_implementation_order(["T1", "T2", "T3"], plan),
            ["T1", "T2", "T3"],
        )

    def test_invalid_order_is_rebuilt_from_dependencies(self):
        plan = make_plan(LIBRARY_REQUIREMENT)
        plan.tasks[0].depends_on = ["T2"]       # T1 now needs T2
        self.assertEqual(
            repair_implementation_order(["T1", "T2", "T3"], plan),
            ["T2", "T1", "T3"],
        )


class PromptSize(unittest.TestCase):

    def test_requirement_is_sent_once_and_plan_is_compact(self):
        captured = {}

        class FakeLLM:
            def invoke(self, prompt):
                captured["prompt"] = prompt
                return type("R", (), {
                    "content": hallucinated_user_management()
                })()

        original = architect.llm
        architect.llm = FakeLLM()
        try:
            plan = make_plan(LIBRARY_REQUIREMENT)
            design_architecture(plan)
        finally:
            architect.llm = original

        prompt = captured["prompt"]
        marker = "Build a Library Catalog Management REST API"
        self.assertEqual(prompt.count(marker), 1)
        self.assertNotIn('"explicit_constraints"', prompt)
        print(f"\n[prompt] characters: {len(prompt)}")


if __name__ == "__main__":
    unittest.main()
