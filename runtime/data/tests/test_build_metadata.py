import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from build_metadata import compile_subgraph, pascal_case


class BuildMetadataTest(unittest.TestCase):
    def test_converts_namespace_segments_to_graphql_type_case(self):
        self.assertEqual(pascal_case("news_feed"), "NewsFeed")

    def test_prefixes_graphql_schema_entities_but_not_object_fields(self):
        subgraph = {
            "name": "news_feed",
            "graphql": {"scope": "hackernews"},
            "objects": [
                {
                    "kind": "ObjectType",
                    "definition": {
                        "name": "story",
                        "fields": [{"name": "title", "type": "String"}],
                        "graphql": {"typeName": "Story"},
                    },
                },
                {
                    "kind": "Model",
                    "definition": {
                        "name": "stories",
                        "graphql": {
                            "selectMany": {"queryRootField": "hackernews_top"},
                            "orderByExpressionType": "StoryOrderBy",
                        },
                    },
                },
            ],
        }

        compiled = compile_subgraph(subgraph, {"kind": "DataConnectorLink"})

        object_definition = compiled["objects"][1]["definition"]
        model_graphql = compiled["objects"][2]["definition"]["graphql"]
        self.assertEqual(
            object_definition["graphql"]["typeName"],
            "NewsFeed__Hackernews__Story",
        )
        self.assertEqual(object_definition["fields"][0]["name"], "title")
        self.assertEqual(
            model_graphql["selectMany"]["queryRootField"],
            "news_feed__hackernews__hackernews_top",
        )
        self.assertEqual(
            model_graphql["orderByExpressionType"],
            "NewsFeed__Hackernews__StoryOrderBy",
        )


if __name__ == "__main__":
    unittest.main()
