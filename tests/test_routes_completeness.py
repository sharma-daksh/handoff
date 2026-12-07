"""routes.py must declare exactly the approved endpoints."""

import ast
import unittest
from types import SimpleNamespace

from backend.agents.developer import route_completeness_violations


def architecture(*pairs):
    return SimpleNamespace(api_endpoints=[
        SimpleNamespace(method=m, path=p) for m, p in pairs
    ])


ARCH = architecture(
    ("POST", "/authors"), ("GET", "/authors"), ("GET", "/authors/{author_id}"),
    ("GET", "/books/{book_id}"), ("DELETE", "/books/{book_id}"),
)

COMPLETE = '''
from fastapi import APIRouter, Depends
router = APIRouter()

@router.post("/authors")
def create_author(payload: schemas.AuthorCreate, db=Depends(get_db)): ...

@router.get("/authors")
def list_authors(db=Depends(get_db)): ...

@router.get("/authors/{id}")
def get_author(id: int, db=Depends(get_db)): ...

@router.get("/books/{book_id}/")
async def get_book(book_id: int, db=Depends(get_db)): ...

@router.delete("/books/{book_id}")
def delete_book(book_id: int, db=Depends(get_db)): ...
'''


def check(source, arch=ARCH):
    return route_completeness_violations(ast.parse(source), arch)


class RoutesCompleteness(unittest.TestCase):

    def test_complete_file_passes_ignoring_parameter_names_and_slashes(self):
        self.assertEqual(check(COMPLETE), [])

    def test_missing_endpoints_are_listed(self):
        source = COMPLETE.split("@router.get(\"/books")[0]
        issues = check(source)
        self.assertEqual(len(issues), 1)
        self.assertIn("GET /books/{book_id}", issues[0])
        self.assertIn("DELETE /books/{book_id}", issues[0])

    def test_unapproved_endpoints_are_reported(self):
        source = COMPLETE + '''
@router.put("/authors/{author_id}")
def update_author(author_id: int): ...
'''
        issues = check(source)
        self.assertTrue(any("not approved" in i and "PUT /authors/{}" in i
                            for i in issues), issues)

    def test_call_as_parameter_default_is_rejected(self):
        source = COMPLETE.replace(
            "payload: schemas.AuthorCreate,",
            "payload: schemas.AuthorCreate = schemas.AuthorCreate(),")
        issues = check(source)
        self.assertTrue(any("AuthorCreate(...)" in i for i in issues), issues)

    def test_depends_query_body_defaults_are_fine(self):
        source = COMPLETE.replace(
            "def list_authors(db=Depends(get_db))",
            "def list_authors(skip: int = Query(0), db=Depends(get_db))")
        self.assertEqual(check(source), [])

    def test_router_prefix_is_honoured(self):
        source = '''
router = APIRouter(prefix="/api")
@router.get("/items")
def items(): ...
'''
        self.assertEqual(check(source, architecture(("GET", "/api/items"))), [])

    def test_without_architecture_only_default_check_runs(self):
        self.assertEqual(check(COMPLETE, None), [])


if __name__ == "__main__":
    unittest.main()
