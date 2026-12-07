"""routes.py is generated deterministically from endpoints + crud + schemas.

Structure is checked with the Developer's own validators. Behaviour is
checked by importing the generated module against small stand-ins for
FastAPI and the CRUD layer and calling its handlers.
"""

import ast
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.agents.developer import (
    route_completeness_violations,
    validate_file_responsibility,
    validate_route_crud_contract,
)
from backend.agents.routes_builder import (
    build_deterministic_routes,
    derive_operation,
)

CRUD_SRC = '''
from sqlalchemy.exc import IntegrityError
from app import models, schemas

class DuplicateValueError(Exception):
    pass

class CRUDAuthor:
    def __init__(self, db):
        self.db = db
    def create_author(self, author: schemas.AuthorCreate):
        pass
    def list_authors(self):
        pass
    def get_author(self, author_id: int):
        pass

class CRUDBook:
    def __init__(self, db):
        self.db = db
    def create_book(self, book: schemas.BookCreate):
        pass
    def list_books(self):
        pass
    def get_book(self, book_id: int):
        pass
    def update_book(self, book_id: int, book: schemas.BookUpdate):
        pass
    def delete_book(self, book_id: int):
        pass
    def list_books_by_author(self, author_id: int):
        pass
'''

SCHEMAS_SRC = '''
from pydantic import BaseModel
class AuthorCreate(BaseModel):
    name: str
class AuthorResponse(BaseModel):
    id: int
class BookCreate(BaseModel):
    title: str
class BookUpdate(BaseModel):
    title: str
class BookResponse(BaseModel):
    id: int
'''

ENDPOINTS = [
    ("POST", "/authors"), ("GET", "/authors"), ("GET", "/authors/{author_id}"),
    ("POST", "/books"), ("GET", "/books"), ("GET", "/books/{book_id}"),
    ("PUT", "/books/{book_id}"), ("DELETE", "/books/{book_id}"),
    ("GET", "/authors/{author_id}/books"),
]


class Endpoint:
    """Stand-in for the pydantic APIEndpoint model."""

    def __init__(self, method, path, requires_auth):
        self.method, self.path = method, path
        self.requires_auth = requires_auth

    def model_dump(self):
        return {"method": self.method, "path": self.path,
                "requires_auth": self.requires_auth}


def architecture(endpoints=ENDPOINTS, auth=False):
    return SimpleNamespace(
        api_endpoints=[Endpoint(m, p, auth) for m, p in endpoints],
        database_entities=[
            SimpleNamespace(name="Author", relationships=[]),
            SimpleNamespace(name="Book", relationships=[
                SimpleNamespace(name="author", target_entity="Author",
                                cardinality="many-to-one",
                                foreign_key="author_id",
                                back_populates="books"),
            ]),
        ],
    )


def make_project(crud=CRUD_SRC, schemas=SCHEMAS_SRC):
    root = Path(tempfile.mkdtemp())
    (root / "app").mkdir()
    (root / "app" / "crud.py").write_text(crud, encoding="utf-8")
    (root / "app" / "schemas.py").write_text(schemas, encoding="utf-8")
    (root / "app" / "database.py").write_text(
        "def get_db():\n    yield None\n", encoding="utf-8")
    (root / "app" / "models.py").write_text("", encoding="utf-8")
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    return root


class DeriveOperation(unittest.TestCase):

    def test_operations(self):
        got = {(m, p): derive_operation(m, p)["name"] for m, p in ENDPOINTS}
        self.assertEqual(got[("GET", "/authors/{author_id}/books")],
                         "list_books_by_author")
        self.assertEqual(got[("PUT", "/books/{book_id}")], "update_book")
        self.assertEqual(got[("GET", "/books")], "list_books")


class Structure(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.project = make_project()
        cls.arch = architecture()
        cls.source = build_deterministic_routes(cls.arch, cls.project)

    def test_generated(self):
        self.assertIsNotNone(self.source)
        ast.parse(self.source)

    def test_completeness_validator_accepts_it(self):
        self.assertEqual(
            route_completeness_violations(ast.parse(self.source), self.arch),
            [],
        )

    def test_no_author_update_or_delete_and_no_call_defaults(self):
        self.assertNotIn("update_author", self.source)
        self.assertNotIn("delete_author", self.source)
        self.assertNotIn("= schemas.", self.source)

    def test_route_crud_contract_is_satisfied(self):
        violations = validate_route_crud_contract(
            ast.parse(self.source),
            ast.parse((self.project / "app" / "crud.py").read_text()),
        )
        self.assertEqual(violations, [])

    def test_responsibility_validation_accepts_it(self):
        plan = SimpleNamespace(
            source_requirement="ISBN must be unique. Return 409 for "
                               "duplicate ISBN. Return 404 when missing.",
            tasks=[], explicit_constraints=[],
        )
        self.assertTrue(validate_file_responsibility(
            self.source, "app/routes.py", self.project, self.arch, plan))


class Fallbacks(unittest.TestCase):

    def test_authenticated_endpoints_use_the_model(self):
        self.assertIsNone(build_deterministic_routes(
            architecture(auth=True), make_project()))

    def test_missing_crud_method_uses_the_model(self):
        crud = CRUD_SRC.replace("def list_books_by_author", "def other")
        self.assertIsNone(build_deterministic_routes(
            architecture(), make_project(crud=crud)))

    def test_missing_response_schema_uses_the_model(self):
        schemas = SCHEMAS_SRC.replace("BookResponse", "Nothing")
        self.assertIsNone(build_deterministic_routes(
            architecture(), make_project(schemas=schemas)))

    def test_missing_files_or_switch(self):
        self.assertIsNone(build_deterministic_routes(
            architecture(), Path(tempfile.mkdtemp())))
        with mock.patch.dict(os.environ, {"HANDOFF_ROUTES_MODE": "llm"}):
            self.assertIsNone(build_deterministic_routes(
                architecture(), make_project()))


# ---------------------------------------------------------------- behaviour

class Duplicate(Exception):
    pass


def install_stand_ins():
    """Minimal fastapi / sqlalchemy / app.* modules for importing routes."""

    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code, self.detail = status_code, detail

    class Router:
        def __init__(self):
            self.routes = []

        def _register(self, method):
            def decorator(path, **options):
                def wrap(function):
                    self.routes.append((method, path, options, function))
                    return function
                return wrap
            return decorator

        def __getattr__(self, name):
            if name in {"get", "post", "put", "delete", "patch"}:
                return self._register(name.upper())
            raise AttributeError(name)

    fastapi = types.ModuleType("fastapi")
    fastapi.APIRouter = Router
    fastapi.Depends = lambda dependency: dependency
    fastapi.HTTPException = HTTPException
    fastapi.status = SimpleNamespace(
        HTTP_201_CREATED=201, HTTP_204_NO_CONTENT=204,
        HTTP_404_NOT_FOUND=404, HTTP_409_CONFLICT=409)

    orm = types.ModuleType("sqlalchemy.orm")
    orm.Session = object

    # fake data layer ------------------------------------------------
    crud = types.ModuleType("app.crud")
    crud.DuplicateValueError = Duplicate

    class CRUDAuthor:
        def __init__(self, db): self.db = db
        def create_author(self, author):
            self.db.authors[len(self.db.authors) + 1] = author
            return author
        def list_authors(self): return list(self.db.authors.values())
        def get_author(self, author_id): return self.db.authors.get(author_id)

    class CRUDBook:
        def __init__(self, db): self.db = db
        def create_book(self, book):
            if any(b.isbn == book.isbn for b in self.db.books.values()):
                raise Duplicate("ISBN already exists")
            self.db.books[len(self.db.books) + 1] = book
            return book
        def list_books(self): return list(self.db.books.values())
        def get_book(self, book_id): return self.db.books.get(book_id)
        def update_book(self, book_id, book):
            if book_id not in self.db.books:
                raise ValueError("Book not found")
            self.db.books[book_id] = book
            return book
        def delete_book(self, book_id):
            if book_id not in self.db.books:
                raise ValueError("Book not found")
            del self.db.books[book_id]
        def list_books_by_author(self, author_id):
            return [b for b in self.db.books.values()
                    if b.author_id == author_id]

    crud.CRUDAuthor, crud.CRUDBook = CRUDAuthor, CRUDBook

    schemas = types.ModuleType("app.schemas")
    for name in ("AuthorCreate", "AuthorResponse", "BookCreate",
                 "BookUpdate", "BookResponse"):
        setattr(schemas, name, type(name, (), {}))

    database = types.ModuleType("app.database")
    database.get_db = lambda: None

    package = types.ModuleType("app")
    package.crud, package.schemas = crud, schemas

    return {
        "fastapi": fastapi, "sqlalchemy": types.ModuleType("sqlalchemy"),
        "sqlalchemy.orm": orm, "app": package, "app.crud": crud,
        "app.schemas": schemas, "app.database": database,
    }


class Behaviour(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        source = build_deterministic_routes(architecture(), make_project())
        path = Path(tempfile.mkdtemp()) / "routes.py"
        path.write_text(source, encoding="utf-8")
        cls.patcher = mock.patch.dict(sys.modules, install_stand_ins())
        cls.patcher.start()
        spec = importlib.util.spec_from_file_location("app.routes", path)
        cls.routes = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.routes)

    @classmethod
    def tearDownClass(cls):
        cls.patcher.stop()

    def setUp(self):
        self.db = SimpleNamespace(authors={}, books={})

    def expect(self, code, function, *args):
        with self.assertRaises(sys.modules["fastapi"].HTTPException) as ctx:
            function(*args)
        self.assertEqual(ctx.exception.status_code, code)

    def book(self, isbn="1", author_id=1):
        return SimpleNamespace(isbn=isbn, title="t", author_id=author_id)

    def test_nine_routes_are_registered(self):
        registered = {(m, p) for m, p, _o, _f in self.routes.router.routes}
        self.assertEqual(registered, set(ENDPOINTS))

    def test_create_statuses(self):
        options = {(m, p): o for m, p, o, _f in self.routes.router.routes}
        self.assertEqual(options[("POST", "/books")]["status_code"], 201)
        self.assertEqual(options[("DELETE", "/books/{book_id}")]
                         ["status_code"], 204)

    def test_missing_author_and_book_are_404(self):
        self.expect(404, self.routes.get_author, 9, self.db)
        self.expect(404, self.routes.get_book, 9, self.db)
        self.expect(404, self.routes.list_books_by_author, 9, self.db)
        self.expect(404, self.routes.delete_book, 9, self.db)
        self.expect(404, self.routes.update_book, 9, self.book(), self.db)

    def test_book_with_unknown_author_is_rejected(self):
        self.expect(404, self.routes.create_book, self.book(author_id=7),
                    self.db)

    def test_duplicate_isbn_is_409(self):
        self.routes.create_author(SimpleNamespace(name="a"), self.db)
        self.routes.create_book(self.book("X"), self.db)
        self.expect(409, self.routes.create_book, self.book("X"), self.db)

    def test_happy_path(self):
        self.routes.create_author(SimpleNamespace(name="a"), self.db)
        created = self.routes.create_book(self.book("A"), self.db)
        self.assertEqual(self.routes.get_book(1, self.db), created)
        self.assertEqual(len(self.routes.list_books(self.db)), 1)
        self.assertEqual(len(self.routes.list_books_by_author(1, self.db)), 1)
        self.assertIsNone(self.routes.delete_book(1, self.db))
        self.assertEqual(self.routes.list_books(self.db), [])


if __name__ == "__main__":
    unittest.main()
