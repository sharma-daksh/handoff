"""Deterministic functional API tests.

The generated test file is executed against a small in-memory stand-in of the
Library Catalog API (and against deliberately broken variants, to prove that
the generated tests can actually fail).
"""

import importlib.util
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from backend.agents.tests_builder import HARNESS, build_deterministic_api_tests

SCHEMAS_SRC = '''
from pydantic import BaseModel
from typing import Optional

class AuthorBase(BaseModel):
    name: str

class AuthorCreate(AuthorBase):
    pass

class AuthorResponse(AuthorBase):
    id: int

class BookBase(BaseModel):
    title: str
    isbn: str
    publication_year: Optional[int] = None
    author_id: int

class BookCreate(BookBase):
    pass

class BookUpdate(BaseModel):
    title: str
    isbn: str
    publication_year: Optional[int] = None
    author_id: int

class BookResponse(BookBase):
    id: int
'''

MODELS_SRC = '''
from sqlalchemy.orm import Mapped, mapped_column
class Author(Base):
    __tablename__ = "authors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)

class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(primary_key=True)
    isbn: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String)
'''

ENDPOINTS = [
    ("POST", "/authors"), ("GET", "/authors"), ("GET", "/authors/{author_id}"),
    ("POST", "/books"), ("GET", "/books"), ("GET", "/books/{book_id}"),
    ("PUT", "/books/{book_id}"), ("DELETE", "/books/{book_id}"),
    ("GET", "/authors/{author_id}/books"),
]


def architecture(endpoints=ENDPOINTS, auth=False):
    return {"api_endpoints": [
        {"method": m, "path": p, "requires_auth": auth}
        for m, p in endpoints
    ]}


def make_project(schemas=SCHEMAS_SRC, models=MODELS_SRC):
    root = Path(tempfile.mkdtemp())
    (root / "app").mkdir()
    (root / "app" / "schemas.py").write_text(schemas, encoding="utf-8")
    (root / "app" / "models.py").write_text(models, encoding="utf-8")
    return root


# ------------------------------------------------------------ fake service

class FakeAPI:
    def __init__(self, enforce_unique=True, check_author=True,
                 not_found_for_missing=True):
        self.enforce_unique = enforce_unique
        self.check_author = check_author
        self.not_found_for_missing = not_found_for_missing
        self.reset()

    def reset(self):
        self.authors, self.books, self.next_id = {}, {}, 1

    def _id(self):
        value, self.next_id = self.next_id, self.next_id + 1
        return value

    def handle(self, method, path, body):
        match = re.fullmatch(r"/authors/(\d+)/books", path)
        if match and method == "GET":
            author_id = int(match.group(1))
            if author_id not in self.authors:
                return 404, {"detail": "Author not found"}
            return 200, [b for b in self.books.values()
                         if b["author_id"] == author_id]

        match = re.fullmatch(r"/(authors|books)(?:/(\d+))?", path)
        if not match:
            return 404, {}
        kind, ident = match.group(1), match.group(2)
        store = self.authors if kind == "authors" else self.books

        if ident is None:
            if method == "GET":
                return 200, list(store.values())
            if method == "POST":
                if kind == "books":
                    if self.check_author and \
                            body["author_id"] not in self.authors:
                        return 404, {"detail": "Author not found"}
                    if self.enforce_unique and any(
                            b["isbn"] == body["isbn"]
                            for b in self.books.values()):
                        return 409, {"detail": "Duplicate"}
                item = dict(body, id=self._id())
                store[item["id"]] = item
                return 201, item
            return 405, {}

        ident = int(ident)
        if ident not in store:
            return 404, {"detail": "not found"}
        if method == "GET":
            return 200, store[ident]
        if method == "PUT" and kind == "books":
            store[ident] = dict(body, id=ident)
            return 200, store[ident]
        if method == "DELETE" and kind == "books":
            del store[ident]
            return 204, None
        return 405, {}


def load_generated_class(api, methods_source):
    """Import the generated test module against the fake service."""

    class Response:
        def __init__(self, status, data):
            self.status_code, self._data = status, data
            self.text = str(data)

        def json(self):
            return self._data

    class TestClient:
        def __init__(self, app): self.app = app
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def get(self, path): return Response(*self.app.handle("GET", path, None))
        def post(self, path, json=None): return Response(*self.app.handle("POST", path, json))
        def put(self, path, json=None): return Response(*self.app.handle("PUT", path, json))
        def delete(self, path): return Response(*self.app.handle("DELETE", path, None))

    metadata = types.SimpleNamespace(
        drop_all=lambda bind=None: api.reset(),
        create_all=lambda bind=None: None)
    stand_ins = {
        "fastapi": types.ModuleType("fastapi"),
        "fastapi.testclient": types.SimpleNamespace(TestClient=TestClient),
        "app": types.ModuleType("app"),
        "app.main": types.SimpleNamespace(app=api),
        "app.database": types.SimpleNamespace(
            Base=types.SimpleNamespace(metadata=metadata),
            engine=types.SimpleNamespace(dispose=lambda: None)),
    }
    path = Path(tempfile.mkdtemp()) / "test_generated_api.py"
    path.write_text(HARNESS + methods_source, encoding="utf-8")

    with mock.patch.dict(sys.modules, stand_ins):
        spec = importlib.util.spec_from_file_location("generated_api", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

    return module.TestGeneratedAPI


def run(test_class):
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_class)
    result = unittest.TestResult()
    suite.run(result)
    return result


GENERATED = build_deterministic_api_tests(make_project(), architecture())


class Generated(unittest.TestCase):

    def test_generation_and_names(self):
        self.assertIsNotNone(GENERATED)
        source, count = GENERATED
        names = set(re.findall(r"def (test_\w+)", source))
        self.assertEqual(len(names), count)
        for expected in (
            "test_create_author", "test_list_authors", "test_get_author",
            "test_get_author_not_found", "test_create_book",
            "test_update_book", "test_delete_book",
            "test_delete_book_not_found", "test_list_books_by_author",
            "test_list_books_by_author_not_found",
            "test_duplicate_isbn_is_rejected_for_book",
            "test_book_with_unknown_author_is_rejected",
        ):
            self.assertIn(expected, names)

    def test_nothing_is_generated_for_unapproved_operations(self):
        source, _ = GENERATED
        self.assertNotIn("test_update_author", source)
        self.assertNotIn("test_delete_author", source)
        self.assertNotIn("HTTPException", source)

    def test_correct_service_passes_every_generated_test(self):
        result = run(load_generated_class(FakeAPI(), GENERATED[0]))
        self.assertEqual(result.errors + result.failures, [],
                         result.errors + result.failures)
        self.assertGreaterEqual(result.testsRun, 14)

    def test_tests_can_fail_duplicate_isbn_accepted(self):
        result = run(load_generated_class(FakeAPI(enforce_unique=False), GENERATED[0]))
        failed = [str(t[0]) for t in result.failures + result.errors]
        self.assertTrue(any("duplicate_isbn" in f for f in failed), failed)

    def test_tests_can_fail_unknown_author_accepted(self):
        result = run(load_generated_class(FakeAPI(check_author=False), GENERATED[0]))
        failed = [str(t[0]) for t in result.failures + result.errors]
        self.assertTrue(any("unknown_author" in f for f in failed), failed)


class Fallbacks(unittest.TestCase):

    def test_authenticated_endpoints(self):
        self.assertIsNone(build_deterministic_api_tests(
            make_project(), architecture(auth=True)))

    def test_missing_files_or_schema(self):
        self.assertIsNone(build_deterministic_api_tests(
            Path(tempfile.mkdtemp()), architecture()))
        self.assertIsNone(build_deterministic_api_tests(
            make_project(schemas="class Other: pass\n"), architecture()))

    def test_no_endpoints(self):
        self.assertIsNone(build_deterministic_api_tests(
            make_project(), {"api_endpoints": []}))

    def test_foreign_key_without_parent_create_uses_the_model(self):
        self.assertIsNone(build_deterministic_api_tests(
            make_project(), architecture([("POST", "/books"),
                                          ("GET", "/books")])))


if __name__ == "__main__":
    unittest.main()
