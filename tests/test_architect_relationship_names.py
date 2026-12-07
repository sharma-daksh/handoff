"""Relationship names invented by the LLM must never clash with columns.

Regression for the web-UI failure where Book got a relationship named
"author_id" and Author.books pointed back at "author_id".
"""

import json
import unittest

from backend.agents.architect import REQUIRED_FILE_ORDER, parse_architecture_response
from tests.test_architect_contract import (
    LIBRARY_ENDPOINTS,
    LIBRARY_REQUIREMENT,
    TASK_IDS,
    make_plan,
)


def response_with(author_rels, book_rels):
    return json.dumps({
        "project_name": "x",
        "architecture_summary": "x",
        "technology_stack": ["Python"],
        "file_structure": [
            {"path": p, "purpose": "x"} for p in REQUIRED_FILE_ORDER
        ],
        "database_entities": [
            {"name": "Author", "fields": ["id", "name"],
             "relationships": author_rels},
            {"name": "Book",
             "fields": ["id", "title", "isbn", "publication_year",
                        "author_id"],
             "relationships": book_rels},
        ],
        "api_endpoints": LIBRARY_ENDPOINTS,
        "implementation_order": TASK_IDS,
        "design_decisions": ["x"],
        "open_questions": [],
    })


def parse(author_rels, book_rels):
    design = parse_architecture_response(
        response_with(author_rels, book_rels),
        make_plan(LIBRARY_REQUIREMENT),
    )
    return {e.name: e for e in design.database_entities}


class RelationshipNames(unittest.TestCase):

    def assert_clean(self, entities):
        author, book = entities["Author"], entities["Book"]
        self.assertEqual(len(author.relationships), 1)
        self.assertEqual(len(book.relationships), 1)

        for entity in (author, book):
            for relationship in entity.relationships:
                self.assertNotIn(relationship.name, entity.fields)
                self.assertFalse(relationship.name.endswith("_id"))

        forward, backward = book.relationships[0], author.relationships[0]
        self.assertEqual(forward.back_populates, backward.name)
        self.assertEqual(backward.back_populates, forward.name)
        self.assertEqual(forward.foreign_key, "author_id")
        self.assertEqual(forward.cardinality, "many-to-one")
        self.assertEqual(backward.cardinality, "one-to-many")

    def test_relationship_named_after_the_column_is_rebuilt(self):
        entities = parse(
            [{"name": "books", "target_entity": "Book",
              "cardinality": "one-to-many", "back_populates": "author_id"}],
            [{"name": "author_id", "target_entity": "Author",
              "cardinality": "many-to-one", "foreign_key": "author_id",
              "back_populates": "books"}],
        )
        self.assert_clean(entities)
        self.assertEqual(entities["Book"].relationships[0].name, "author")
        self.assertEqual(entities["Author"].relationships[0].name, "books")

    def test_one_sided_llm_relationship_is_rebuilt(self):
        entities = parse(
            [],
            [{"name": "author_id", "target_entity": "Author",
              "cardinality": "many-to-one", "foreign_key": "author_id",
              "back_populates": "books"}],
        )
        self.assert_clean(entities)

    def test_valid_custom_names_are_kept(self):
        entities = parse(
            [{"name": "works", "target_entity": "Book",
              "cardinality": "one-to-many", "back_populates": "written_by"}],
            [{"name": "written_by", "target_entity": "Author",
              "cardinality": "many-to-one", "foreign_key": "author_id",
              "back_populates": "works"}],
        )
        self.assert_clean(entities)
        self.assertEqual(entities["Book"].relationships[0].name, "written_by")

    def test_no_llm_relationships_still_builds_the_pair(self):
        self.assert_clean(parse([], []))


if __name__ == "__main__":
    unittest.main()
