"""The requirement guard accepts what HANDOFF can build and explains the rest."""

import os
import unittest
from unittest import mock

from backend.agents.requirement_guard import (
    MAX_LENGTH,
    TEMPLATE,
    check_requirement,
)

LIBRARY = """\ufeffBuild a Library Catalog Management REST API using Python, FastAPI, SQLite, SQLAlchemy 2.x, and Pydantic v2.
1. Database models
Author
\u2981 id: integer primary key
\u2981 name: required string
Book
\u2981 id: integer primary key
\u2981 title: required string
\u2981 isbn: required unique string
\u2981 publication_year: integer
\u2981 author_id: foreign key referencing Author.id
2. API endpoints
Authors
\u2981 POST /authors \u2014 create an author
\u2981 GET /authors \u2014 list all authors
\u2981 GET /authors/{author_id} \u2014 retrieve one author
Books
\u2981 POST /books \u2014 create a book
\u2981 GET /books \u2014 list all books
\u2981 GET /books/{book_id} \u2014 retrieve one book
\u2981 PUT /books/{book_id} \u2014 update a book
\u2981 DELETE /books/{book_id} \u2014 delete a book
\u2981 GET /authors/{author_id}/books \u2014 list books belonging to an author
3. Business rules
\u2981 ISBN values must be unique. Return HTTP 409 for duplicate ISBN.
\u2981 Return HTTP 404 when the requested author or book does not exist.
Do not add authentication, authorization, payment functionality, or unrelated endpoints.
"""


def verdict(text):
    return check_requirement(text)["verdict"]


class Accepted(unittest.TestCase):

    def test_the_library_requirement_from_the_web_ui_is_ok(self):
        result = check_requirement(LIBRARY)
        self.assertEqual(result["verdict"], "ok", result)
        self.assertEqual(set(result["detected"]["entities"]),
                         {"Author", "Book"})
        self.assertEqual(len(result["detected"]["endpoints"]), 9)
        self.assertFalse(result["detected"]["authentication"])
        self.assertIsNone(result["template"])

    def test_the_template_itself_is_ok(self):
        self.assertEqual(verdict(TEMPLATE), "ok")

    def test_crlf_and_other_bullets(self):
        text = LIBRARY.replace("\u2981", "-").replace("\n", "\r\n")
        self.assertEqual(verdict(text), "ok")

    def test_inline_entity_form(self):
        text = ("Build a library API.\nAuthor: id, name.\n"
                "Book: id, title, author_id.\n"
                "- POST /authors - create\n- POST /books - create")
        result = check_requirement(text)
        self.assertEqual(result["verdict"], "ok", result)
        self.assertEqual(result["detected"]["entities"]["Book"],
                         ["id", "title", "author_id"])

    def test_negated_authentication_is_not_a_warning(self):
        text = ("Build a notes REST API. Do not add authentication.\n"
                "Note\n- id: integer\n- title: string\n"
                "- POST /notes - create a note")
        self.assertEqual(verdict(text), "ok")


class Rejected(unittest.TestCase):

    def assert_rejected(self, text, fragment):
        result = check_requirement(text)
        self.assertEqual(result["verdict"], "rejected", result)
        self.assertTrue(any(fragment in p for p in result["problems"]),
                        result["problems"])
        self.assertEqual(result["template"], TEMPLATE)

    def test_questions(self):
        self.assert_rejected("what is FastAPI and how does it work?",
                             "question")
        self.assert_rejected("Explain the difference between PUT and PATCH",
                             "question")

    def test_chit_chat(self):
        self.assert_rejected("hello there how are you doing today",
                             "does not describe software")

    def test_other_frameworks(self):
        self.assert_rejected("Build me a Django blog with comments", "django")
        self.assert_rejected("Create a REST API with Express.js and Node.js",
                             "node")

    def test_things_that_are_not_apis(self):
        self.assert_rejected("make a mobile app for tracking my expenses",
                             "REST APIs")
        self.assert_rejected("Build a website with a landing page",
                             "REST APIs")

    def test_length_limits(self):
        self.assert_rejected("make api", "too short")
        self.assert_rejected("", "too short")
        self.assert_rejected("x" * (MAX_LENGTH + 1), "too long")

    def test_a_question_that_also_asks_for_a_build_is_not_a_question(self):
        text = "Can you build a REST API for a todo list application?"
        self.assertNotEqual(verdict(text), "rejected")


class Warnings(unittest.TestCase):

    def messages(self, text):
        result = check_requirement(text)
        self.assertEqual(result["verdict"], "warning", result)
        return " ".join(result["warnings"])

    def test_free_form_description(self):
        self.assertIn("Free-form", self.messages(
            "Build a REST API for a todo list application"))

    def test_authentication(self):
        text = ("Build a notes API.\nNote\n- id: integer\n- title: string\n"
                "Users can register and login with JWT.\n"
                "- POST /notes - create a note")
        self.assertIn("Authentication", self.messages(text))

    def test_entity_that_no_endpoint_uses(self):
        text = ("Build an API.\nAuthor\n- id: integer\n- name: string\n"
                "Book\n- id: integer\n- title: string\n"
                "- POST /books - create a book")
        self.assertIn("Entity Author is not used", self.messages(text))

    def test_foreign_key_to_an_undefined_entity(self):
        text = ("Build an API.\nBook\n- id: integer\n- author_id: integer\n"
                "- POST /books - create a book")
        self.assertIn("foreign key to 'author'", self.messages(text))

    def test_endpoints_without_entities_and_the_reverse(self):
        self.assertIn("no entity", self.messages(
            "Build an API.\n- POST /items - create an item"))
        self.assertIn("no endpoint lines", self.messages(
            "Build an API.\nItem\n- id: integer\n- name: string"))

    def test_other_database(self):
        text = TEMPLATE + "Use PostgreSQL for storage.\n"
        self.assertIn("SQLite", self.messages(text))


class EscapeHatch(unittest.TestCase):

    def test_check_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"HANDOFF_REQUIREMENT_CHECK": "off"}):
            self.assertEqual(verdict("what is FastAPI and how does it work?"),
                             "ok")
        self.assertEqual(verdict("what is FastAPI and how does it work?"),
                         "rejected")


class NeverCrashes(unittest.TestCase):

    def test_odd_inputs(self):
        odd = [None, "", " ", "\n\n", "?", "- - -", "{}", "\x00\x01",
               "\ud83d\ude00" * 50, "A\n- b\nC\n- d\n" * 300, "x" * 100000,
               "GET", "GET /", "POST /a /b /c", ":::", "Item\n-"]
        for text in odd:
            with self.subTest(text=repr(text)[:30]):
                result = check_requirement(text)
                self.assertIn(result["verdict"],
                              {"ok", "warning", "rejected"})
                self.assertEqual(
                    set(result),
                    {"verdict", "problems", "warnings", "detected",
                     "template"})


if __name__ == "__main__":
    unittest.main()
