
import ast
import unittest

from backend.agents.developer import validate_route_crud_contract


class TestRouteCRUDContract(unittest.TestCase):

    def test_detects_extra_db_argument_on_module_service(self):
        crud_source = """
class CRUDAuthor:
    def __init__(self, db):
        self.db = db

    def update_author(self, author_id, author):
        pass
"""

        routes_source = """
from app import crud

crud_author = crud.CRUDAuthor(get_db())

@router.put("/authors/{author_id}")
def update_author(author_id, author, db):
    return crud_author.update_author(
        db,
        author_id=author_id,
        author=author
    )
"""

        violations = validate_route_crud_contract(
            ast.parse(routes_source),
            ast.parse(crud_source)
        )

        self.assertTrue(
            any(
                "argument 'author_id' supplied more than once" in issue
                for issue in violations
            ),
            msg=f"Expected duplicate argument error. Got: {violations}"
        )

        self.assertTrue(
            any("must be instantiated inside its route handler" in issue
                for issue in violations),
            msg=f"Expected module-level construction error. Got: {violations}"
        )

    def test_accepts_correct_bound_method_arguments(self):
        crud_source = """
class CRUDAuthor:
    def __init__(self, db):
        self.db = db

    def update_author(self, author_id, author):
        pass
"""

        routes_source = """
from app import crud

@router.put("/authors/{author_id}")
def update_author(author_id, author, db):
    crud_author = crud.CRUDAuthor(db)
    return crud_author.update_author(
        author_id=author_id,
        author=author
    )
"""

        violations = validate_route_crud_contract(
            ast.parse(routes_source),
            ast.parse(crud_source)
        )

        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
