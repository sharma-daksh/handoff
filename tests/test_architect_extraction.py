"""Regression test A: field-contract extraction from the web-UI requirement.

The requirement below is the exact Library Catalog text that failed in the
browser. The bullet character differs between copies, so the same text is
checked with every bullet style seen in practice, including U+2981, the one
that broke the original run. No LLM is required.
"""

import unittest
from types import SimpleNamespace

from backend.agents.text_utils import normalize_requirement_text
from backend.agents.planner import extract_explicit_constraints
from backend.agents.architect import extract_model_field_contract

# "{b}" marks each bullet position.
LIBRARY_REQUIREMENT_TEMPLATE = """Build a Library Catalog Management REST API using Python, FastAPI, SQLite, SQLAlchemy 2.x, and Pydantic v2.
1. Database models
Author
{b} id: integer primary key
{b} name: required string
Book
{b} id: integer primary key
{b} title: required string
{b} isbn: required unique string
{b} publication_year: integer
{b} author_id: foreign key referencing Author.id
Create a proper one-to-many relationship: one Author can have multiple Books. Each Book belongs to one Author.
2. API endpoints
Authors
{b} POST /authors \u2014 create an author
{b} GET /authors \u2014 list all authors
{b} GET /authors/{author_id} \u2014 retrieve one author
Books
{b} POST /books \u2014 create a book
{b} GET /books \u2014 list all books
{b} GET /books/{book_id} \u2014 retrieve one book
{b} PUT /books/{book_id} \u2014 update a book
{b} DELETE /books/{book_id} \u2014 delete a book
{b} GET /authors/{author_id}/books \u2014 list books belonging to an author
3. Business rules
{b} ISBN values must be unique. Return HTTP 409 for duplicate ISBN.
{b} Return HTTP 404 when the requested author or book does not exist.
{b} Reject books referencing nonexistent authors.
4. Technical requirements
{b} Use SQLAlchemy 2.x typed models.
{b} Use Pydantic v2.
Do not add authentication, authorization, payment functionality, or unrelated endpoints.
"""

EXPECTED_CONTRACT = {
    "Author": ["id", "name"],
    "Book": ["id", "title", "isbn", "publication_year", "author_id"],
}

BULLETS = {
    "asterisk": "*",
    "dash": "-",
    "bullet": "\u2022",
    "z_notation_spot": "\u2981",   # the character that broke the web UI run
    "white_bullet": "\u25e6",
    "black_square": "\u25aa",
    "word_symbol_bullet": "\uf0b7",
}


def build_requirement(bullet: str) -> str:
    return LIBRARY_REQUIREMENT_TEMPLATE.replace("{b}", bullet)


def make_plan(requirement: str):
    """Mimic what the Planner stores: normalized text plus constraints."""
    normalized = normalize_requirement_text(requirement).strip()
    return SimpleNamespace(
        source_requirement=normalized,
        explicit_constraints=extract_explicit_constraints(normalized),
    )


class TestRequirementNormalization(unittest.TestCase):

    def test_exotic_bullets_become_plain_markdown(self):
        text = "\ufeff\u2981    id: integer\r\n\u2022 name: string\u00a0here"
        cleaned = normalize_requirement_text(text)
        self.assertEqual(cleaned, "- id: integer\n- name: string here")

    def test_is_idempotent(self):
        once = normalize_requirement_text(build_requirement("\u2981"))
        self.assertEqual(normalize_requirement_text(once), once)

    def test_inline_dashes_are_preserved(self):
        cleaned = normalize_requirement_text("- POST /authors \u2014 create")
        self.assertIn("\u2014", cleaned)


class TestFieldContractExtraction(unittest.TestCase):

    def test_every_bullet_style_with_planner_normalization(self):
        for label, bullet in BULLETS.items():
            with self.subTest(bullet=label):
                plan = make_plan(build_requirement(bullet))
                self.assertEqual(
                    extract_model_field_contract(plan),
                    EXPECTED_CONTRACT,
                )

    def test_every_bullet_style_without_planner_normalization(self):
        # Defensive path: an un-normalized requirement (for example one
        # restored from an older saved project) must still parse.
        for label, bullet in BULLETS.items():
            with self.subTest(bullet=label):
                raw = build_requirement(bullet)
                plan = SimpleNamespace(
                    source_requirement="\ufeff" + raw,
                    explicit_constraints=extract_explicit_constraints(
                        normalize_requirement_text(raw)
                    ),
                )
                self.assertEqual(
                    extract_model_field_contract(plan),
                    EXPECTED_CONTRACT,
                )

    def test_crlf_line_endings(self):
        raw = build_requirement("\u2981").replace("\n", "\r\n")
        self.assertEqual(
            extract_model_field_contract(make_plan(raw)),
            EXPECTED_CONTRACT,
        )


if __name__ == "__main__":
    unittest.main()
