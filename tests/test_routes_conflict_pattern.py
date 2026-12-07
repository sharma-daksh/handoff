"""routes.py prompt must carry the real duplicate exception and HTTP 409."""

import tempfile
import unittest
from pathlib import Path

from backend.agents.developer import build_routes_conflict_pattern


def project_with_crud(source):
    root = Path(tempfile.mkdtemp())
    (root / "app").mkdir()
    if source is not None:
        (root / "app" / "crud.py").write_text(source, encoding="utf-8")
    return root


CRUD = '''
from sqlalchemy.exc import IntegrityError

class DuplicateValueError(Exception):
    pass

class CRUDBook:
    def __init__(self, db):
        self.db = db
'''


class RoutesConflictPattern(unittest.TestCase):

    def test_uses_the_real_exception_name_and_409(self):
        text = build_routes_conflict_pattern(project_with_crud(CRUD),
                                             "app/routes.py")
        self.assertIn("crud.DuplicateValueError", text)
        self.assertIn("HTTP_409_CONFLICT", text)
        self.assertIn("409", text)

    def test_custom_exception_name(self):
        source = "class IsbnAlreadyExistsError(Exception):\n    pass\n"
        text = build_routes_conflict_pattern(project_with_crud(source),
                                             "app/routes.py")
        self.assertIn("crud.IsbnAlreadyExistsError", text)

    def test_prefers_duplicate_named_class(self):
        source = ("class NotFoundError(Exception):\n    pass\n"
                  "class DuplicateIsbnError(Exception):\n    pass\n")
        text = build_routes_conflict_pattern(project_with_crud(source),
                                             "app/routes.py")
        self.assertIn("crud.DuplicateIsbnError", text)

    def test_no_exception_class_means_no_block(self):
        text = build_routes_conflict_pattern(
            project_with_crud("class CRUDBook:\n    pass\n"), "app/routes.py")
        self.assertEqual(text, "")

    def test_other_files_and_missing_crud_are_ignored(self):
        root = project_with_crud(CRUD)
        self.assertEqual(build_routes_conflict_pattern(root, "app/crud.py"), "")
        self.assertEqual(
            build_routes_conflict_pattern(project_with_crud(None),
                                          "app/routes.py"), "")
        self.assertEqual(build_routes_conflict_pattern(None, "app/routes.py"), "")

    def test_broken_crud_syntax_is_ignored(self):
        text = build_routes_conflict_pattern(
            project_with_crud("class (:"), "app/routes.py")
        self.assertEqual(text, "")


if __name__ == "__main__":
    unittest.main()
