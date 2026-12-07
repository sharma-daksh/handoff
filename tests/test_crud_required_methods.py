"""The crud.py prompt must name the exact methods the endpoints need."""

import unittest
from types import SimpleNamespace

from backend.agents.developer import build_required_crud_methods


def endpoints(*pairs):
    return SimpleNamespace(api_endpoints=[
        SimpleNamespace(method=m, path=p) for m, p in pairs
    ])


LIBRARY = endpoints(
    ("POST", "/authors"), ("GET", "/authors"), ("GET", "/authors/{author_id}"),
    ("POST", "/books"), ("GET", "/books"), ("GET", "/books/{book_id}"),
    ("PUT", "/books/{book_id}"), ("DELETE", "/books/{book_id}"),
    ("GET", "/authors/{author_id}/books"),
)


class RequiredCrudMethods(unittest.TestCase):

    def listed(self, architecture):
        text = build_required_crud_methods(architecture, "app/crud.py")
        return [
            line.strip()[2:] for line in text.splitlines()
            if line.strip().startswith("- ")
            and " " not in line.strip()[2:]
        ]

    def test_library_methods(self):
        self.assertEqual(
            self.listed(LIBRARY),
            ["create_author", "list_authors", "get_author",
             "create_book", "list_books", "get_book", "update_book",
             "delete_book", "list_books_by_author"],
        )

    def test_no_author_update_or_delete_is_requested(self):
        names = self.listed(LIBRARY)
        self.assertNotIn("update_author", names)
        self.assertNotIn("delete_author", names)

    def test_only_applies_to_crud_module(self):
        for path in ("app/routes.py", "app/models.py", "app/main.py"):
            self.assertEqual(build_required_crud_methods(LIBRARY, path), "")

    def test_names_cover_the_validators_critical_operations(self):
        names = set(self.listed(LIBRARY))
        self.assertTrue(
            {"create_book", "create_author", "list_books", "get_book"}
            <= names
        )

    def test_other_domains_and_y_plurals(self):
        architecture = endpoints(
            ("GET", "/categories"), ("POST", "/categories"),
            ("GET", "/notes/{note_id}"),
        )
        self.assertEqual(
            self.listed(architecture),
            ["list_categories", "create_category", "get_note"],
        )

    def test_no_endpoints_means_no_block(self):
        self.assertEqual(
            build_required_crud_methods(endpoints(), "app/crud.py"), ""
        )


if __name__ == "__main__":
    unittest.main()
