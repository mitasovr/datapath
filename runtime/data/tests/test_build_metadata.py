import json
import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from build_metadata import compile_subgraph, pascal_case


class BuildMetadataTest(unittest.TestCase):
    def test_personal_budget_publishes_domain_rows_and_card_relationship(self):
        project = Path(__file__).resolve().parents[3]
        subgraph = project / "examples/ui-vega/.datapath/resources/personal_budget/hasura/subgraph.json"
        objects = json.loads(subgraph.read_text())["objects"]
        models = {obj["definition"]["name"]: obj["definition"] for obj in objects if obj["kind"] == "Model"}
        for root, collection in (
            ("transactions", "transactions"), ("cards", "card"), ("account", "account"), ("holder", "holder"),
        ):
            model = models[root]
            self.assertEqual(model["source"]["collection"], collection)
            self.assertEqual(model["graphql"]["selectMany"]["queryRootField"], root)
            self.assertTrue(any(
                obj["kind"] == "ModelPermissions"
                and obj["definition"]["modelName"] == root
                and any(permission["role"] == "reader" for permission in obj["definition"]["permissions"])
                for obj in objects
            ))
        relationship = next(obj["definition"] for obj in objects
                            if obj["kind"] == "Relationship" and obj["definition"]["name"] == "card")
        self.assertEqual(relationship["sourceType"], "transactions")
        self.assertEqual(relationship["target"]["model"], {"name": "cards", "relationshipType": "Object"})
        self.assertEqual([
            (item["source"]["fieldPath"][0]["fieldName"], item["target"]["modelField"][0]["fieldName"])
            for item in relationship["mapping"]
        ], [("bank", "bank"), ("card_reference", "card_reference")])
        account_relationships = [
            obj["definition"] for obj in objects
            if obj["kind"] == "Relationship" and obj["definition"]["name"] == "account"
        ]
        self.assertCountEqual([relationship["sourceType"] for relationship in account_relationships],
                              ["transactions", "card"])
        for relationship in account_relationships:
            self.assertEqual(relationship["target"]["model"], {"name": "account", "relationshipType": "Object"})
            self.assertEqual(relationship["mapping"], [{
                "source": {"fieldPath": [{"fieldName": "account_uid"}]},
                "target": {"modelField": [{"fieldName": "account_uid"}]},
            }])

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
                            "selectMany": {"queryRootField": "front_page"},
                            "orderByExpressionType": "StoryOrderBy",
                        },
                    },
                },
            ],
        }

        compiled = compile_subgraph(subgraph)
        self.assertEqual(len(compiled["objects"]), 2)

        object_definition = compiled["objects"][0]["definition"]
        model_graphql = compiled["objects"][1]["definition"]["graphql"]
        self.assertEqual(
            object_definition["graphql"]["typeName"],
            "NewsFeed__Hackernews__Story",
        )
        self.assertEqual(object_definition["fields"][0]["name"], "title")
        self.assertEqual(
            model_graphql["selectMany"]["queryRootField"],
            "news_feed__hackernews__front_page",
        )
        self.assertEqual(
            model_graphql["orderByExpressionType"],
            "NewsFeed__Hackernews__StoryOrderBy",
        )


if __name__ == "__main__":
    unittest.main()
