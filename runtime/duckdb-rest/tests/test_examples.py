from pathlib import Path
import test_rest

EXAMPLES = Path(__file__).resolve().parents[3] / "examples/duckdb-rest"


class Examples(test_rest.Fixture):
    def test_examples(self):
        for name, table, body, expected in [
            ("posts", "posts", [{"id": 7, "userId": 2, "title": "Title"}], {"id": 7, "user_id": 2, "title": "Title"}),
            ("products", "products", {"products": [{"id": 1, "title": "X", "price": 1.25}]}, {"id": 1, "title": "X", "price": 1.25}),
            ("pokemon", "pokemon", {"results": [{"name": "a", "url": "b"}]}, {"name": "a", "url": "b"}),
            ("news", "stories", {"hits": [{"objectID": "12", "title": "Hi", "points": 5}]}, {"id": "12", "title": "Hi", "points": 5}),
            ("objects", "objects", [{"id": "3", "name": "Item", "data": {"color": "red"}}], {"id": "3", "name": "Item", "color": "red"}),
        ]:
            with self.subTest(name=name):
                manifest = (EXAMPLES / (name + ".yaml")).read_text()
                manifest = "base_url: http://127.0.0.1:PORT\n" + manifest.split("\n", 1)[1]
                self.server.reply = lambda _: (200, body)
                self.assertEqual(self.query("FROM orders", manifest, table=table), [expected])
