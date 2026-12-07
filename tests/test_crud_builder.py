"""crud.py is generated deterministically from endpoints + models + schemas."""

import ast
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.agents.crud_builder import build_deterministic_crud
from backend.agents.developer import (
    route_completeness_violations,
    validate_file_responsibility,
    validate_route_crud_contract,
)
from backend.agents.routes_builder import build_deterministic_routes

MODELS_SRC = '''
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base

class Author(Base):
    __tablename__ = "authors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    books = relationship("Book", back_populates="author")

class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    isbn: Mapped[str] = mapped_column(String, unique=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id"))
    author = relationship("Author", back_populates="books")
'''

SCHEMAS_SRC = '''
from pydantic import BaseModel, ConfigDict
class AuthorCreate(BaseModel):
    name: str
class AuthorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
class BookCreate(BaseModel):
    title: str
    isbn: str
    author_id: int
class BookUpdate(BaseModel):
    title: str
class BookResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
'''

ENDPOINTS = [
    ("POST", "/authors"), ("GET", "/authors"), ("GET", "/authors/{author_id}"),
    ("POST", "/books"), ("GET", "/books"), ("GET", "/books/{book_id}"),
    ("PUT", "/books/{book_id}"), ("DELETE", "/books/{book_id}"),
    ("GET", "/authors/{author_id}/books"),
]

EXPECTED_METHODS = {
    "CRUDAuthor": {"create_author", "list_authors", "get_author"},
    "CRUDBook": {"create_book", "list_books", "get_book", "update_book",
                 "delete_book", "list_books_by_author"},
}


class Endpoint:
    def __init__(self, method, path, auth=False):
        self.method, self.path, self.requires_auth = method, path, auth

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
                                back_populates="books")]),
        ],
    )


def make_project(models=MODELS_SRC, schemas=SCHEMAS_SRC):
    root = Path(tempfile.mkdtemp())
    (root / "app").mkdir()
    (root / "app" / "models.py").write_text(models, encoding="utf-8")
    (root / "app" / "schemas.py").write_text(schemas, encoding="utf-8")
    (root / "app" / "database.py").write_text(
        "def get_db():\n    yield None\n", encoding="utf-8")
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    return root


class Structure(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.project = make_project()
        cls.arch = architecture()
        cls.source = build_deterministic_crud(cls.arch, cls.project)
        cls.tree = ast.parse(cls.source)

    def test_exactly_the_needed_methods(self):
        found = {
            node.name: {m.name for m in node.body
                        if isinstance(m, ast.FunctionDef)
                        and m.name != "__init__"}
            for node in self.tree.body
            if isinstance(node, ast.ClassDef) and node.name.startswith("CRUD")
        }
        self.assertEqual(found, EXPECTED_METHODS)

    def test_no_unapproved_operations_or_deprecated_api(self):
        self.assertNotIn("update_author", self.source)
        self.assertNotIn("delete_author", self.source)
        self.assertNotIn(".dict(", self.source)

    def test_integrity_errors_become_the_domain_exception(self):
        self.assertIn("class DuplicateValueError(Exception)", self.source)
        self.assertEqual(self.source.count("except IntegrityError"), 3)
        self.assertEqual(self.source.count("self.db.rollback()"), 3)

    def test_existing_validation_accepts_it(self):
        plan = SimpleNamespace(
            source_requirement="ISBN must be unique. Return 409 for "
                               "duplicate ISBN.",
            tasks=[], explicit_constraints=[])
        self.assertTrue(validate_file_responsibility(
            self.source, "app/crud.py", self.project, self.arch, plan))

    def test_routes_builder_can_use_it(self):
        (self.project / "app" / "crud.py").write_text(self.source,
                                                      encoding="utf-8")
        routes = build_deterministic_routes(self.arch, self.project)
        self.assertIsNotNone(routes)
        self.assertEqual(route_completeness_violations(
            ast.parse(routes), self.arch), [])
        self.assertEqual(validate_route_crud_contract(
            ast.parse(routes), self.tree), [])


class Fallbacks(unittest.TestCase):

    def test_authenticated_endpoints(self):
        self.assertIsNone(build_deterministic_crud(
            architecture(auth=True), make_project()))

    def test_missing_model_or_schema(self):
        self.assertIsNone(build_deterministic_crud(
            architecture(), make_project(models="class Other: pass\n")))
        self.assertIsNone(build_deterministic_crud(
            architecture(), make_project(
                schemas=SCHEMAS_SRC.replace("BookCreate", "Nothing"))))

    def test_nested_list_needs_the_foreign_key_column(self):
        models = MODELS_SRC.replace("author_id:", "writer_id:")
        self.assertIsNone(build_deterministic_crud(
            architecture(), make_project(models=models)))

    def test_missing_files_and_switch(self):
        self.assertIsNone(build_deterministic_crud(
            architecture(), Path(tempfile.mkdtemp())))
        with mock.patch.dict(os.environ, {"HANDOFF_CRUD_MODE": "llm"}):
            self.assertIsNone(build_deterministic_crud(
                architecture(), make_project()))


class UpdateSchemaChoice(unittest.TestCase):
    """Regression: the model's BookUpdate required "id" in the request body,
    so every PUT answered 422 ("body.id: Field required")."""

    def update_annotation(self, schemas):
        source = build_deterministic_crud(
            architecture(), make_project(schemas=schemas))
        tree = ast.parse(source)
        method = next(
            node for cls in tree.body if isinstance(cls, ast.ClassDef)
            for node in cls.body
            if isinstance(node, ast.FunctionDef) and node.name == "update_book")
        return ast.unparse(method.args.args[2].annotation)

    def test_update_schema_requiring_id_falls_back_to_create(self):
        schemas = SCHEMAS_SRC.replace(
            "class BookUpdate(BaseModel):\n    title: str\n",
            "class BookUpdate(BaseModel):\n    id: int\n    title: str\n")
        self.assertEqual(self.update_annotation(schemas), "schemas.BookCreate")

    def test_inherited_required_id_is_detected(self):
        schemas = SCHEMAS_SRC.replace(
            "class BookUpdate(BaseModel):\n    title: str\n",
            "class WithId(BaseModel):\n    id: int\n"
            "class BookUpdate(WithId):\n    title: str\n")
        self.assertEqual(self.update_annotation(schemas), "schemas.BookCreate")

    def test_update_schema_with_unknown_required_field_falls_back(self):
        schemas = SCHEMAS_SRC.replace(
            "class BookUpdate(BaseModel):\n    title: str\n",
            "class BookUpdate(BaseModel):\n    title: str\n    edition: int\n")
        self.assertEqual(self.update_annotation(schemas), "schemas.BookCreate")

    def test_valid_update_schema_is_kept(self):
        self.assertEqual(self.update_annotation(SCHEMAS_SRC),
                         "schemas.BookUpdate")
        optional = SCHEMAS_SRC.replace(
            "class BookUpdate(BaseModel):\n    title: str\n",
            "from typing import Optional\n"
            "class BookUpdate(BaseModel):\n    id: Optional[int] = None\n"
            "    title: Optional[str] = None\n")
        self.assertEqual(self.update_annotation(optional),
                         "schemas.BookUpdate")

    def test_field_ellipsis_counts_as_required(self):
        schemas = SCHEMAS_SRC.replace(
            "class BookUpdate(BaseModel):\n    title: str\n",
            "from pydantic import Field\n"
            "class BookUpdate(BaseModel):\n    id: int = Field(...)\n"
            "    title: str\n")
        self.assertEqual(self.update_annotation(schemas), "schemas.BookCreate")



# ---------------------------------------------------------------- behaviour

class FakeIntegrityError(Exception):
    pass


class FakeSession:
    def __init__(self, fail_commit=False):
        self.rows, self.fail_commit = {}, fail_commit
        self.events = []

    def get(self, model, ident): return self.rows.get((model, ident))
    def add(self, obj): self.pending = obj
    def commit(self):
        self.events.append("commit")
        if self.fail_commit:
            raise FakeIntegrityError("UNIQUE failed")
    def rollback(self): self.events.append("rollback")
    def refresh(self, obj): self.events.append("refresh")
    def delete(self, obj): self.events.append("delete")
    def scalars(self, statement):
        return SimpleNamespace(all=lambda: [statement])


class Behaviour(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        source = build_deterministic_crud(architecture(), make_project())
        path = Path(tempfile.mkdtemp()) / "crud.py"
        path.write_text(source, encoding="utf-8")

        class Model:
            def __init__(self, **kw): self.__dict__.update(kw)

        models = types.ModuleType("app.models")
        models.Author = type("Author", (Model,), {})
        models.Book = type("Book", (Model,), {"author_id": "col"})
        models.Book.author_id = SimpleNamespace(__eq__=lambda s, o: ("eq", o))
        schemas = types.ModuleType("app.schemas")
        for name in ("AuthorCreate", "BookCreate", "BookUpdate"):
            setattr(schemas, name, type(name, (), {}))
        package = types.ModuleType("app")
        package.models, package.schemas = models, schemas
        sa = types.ModuleType("sqlalchemy")
        class Statement:
            def __init__(self, name): self.name = name
            def where(self, condition): return self
        sa.select = lambda model: Statement(model.__name__)
        exc = types.ModuleType("sqlalchemy.exc")
        exc.IntegrityError = FakeIntegrityError
        orm = types.ModuleType("sqlalchemy.orm")
        orm.Session = object

        cls.patcher = mock.patch.dict(sys.modules, {
            "app": package, "app.models": models, "app.schemas": schemas,
            "sqlalchemy": sa, "sqlalchemy.exc": exc, "sqlalchemy.orm": orm})
        cls.patcher.start()
        spec = __import__("importlib.util").util.spec_from_file_location(
            "app.crud", path)
        cls.crud = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(cls.crud)
        cls.models = models

    @classmethod
    def tearDownClass(cls):
        cls.patcher.stop()

    def payload(self, **data):
        return SimpleNamespace(model_dump=lambda exclude_unset=False: data)

    def test_duplicate_becomes_domain_exception_and_rolls_back(self):
        db = FakeSession(fail_commit=True)
        with self.assertRaises(self.crud.DuplicateValueError):
            self.crud.CRUDBook(db).create_book(self.payload(isbn="1"))
        self.assertEqual(db.events, ["commit", "rollback"])

    def test_create_commits_and_refreshes(self):
        db = FakeSession()
        book = self.crud.CRUDBook(db).create_book(self.payload(isbn="1"))
        self.assertEqual(book.isbn, "1")
        self.assertEqual(db.events, ["commit", "refresh"])

    def test_missing_records(self):
        db = FakeSession()
        service = self.crud.CRUDBook(db)
        self.assertIsNone(service.get_book(5))
        self.assertIsNone(service.update_book(5, self.payload(title="x")))
        self.assertIs(service.delete_book(5), False)

    def test_update_and_delete_existing(self):
        db = FakeSession()
        existing = self.models.Book(title="old")
        db.rows[(self.models.Book, 1)] = existing
        service = self.crud.CRUDBook(db)
        updated = service.update_book(1, self.payload(title="new"))
        self.assertEqual(updated.title, "new")
        self.assertIs(service.delete_book(1), True)
        self.assertIn("delete", db.events)

    def test_update_duplicate_is_domain_exception(self):
        db = FakeSession(fail_commit=True)
        db.rows[(self.models.Book, 1)] = self.models.Book(title="old")
        with self.assertRaises(self.crud.DuplicateValueError):
            self.crud.CRUDBook(db).update_book(1, self.payload(title="n"))

    def test_lists(self):
        db = FakeSession()
        statements = self.crud.CRUDAuthor(db).list_authors()
        self.assertEqual([s.name for s in statements], ["Author"])
        self.assertEqual(len(self.crud.CRUDBook(db).list_books_by_author(1)), 1)


if __name__ == "__main__":
    unittest.main()
