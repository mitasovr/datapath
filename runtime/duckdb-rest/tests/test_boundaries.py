from test_rest import Fixture, MANIFEST, ROWS


class Boundaries(Fixture):
    def test_inlined_cte(self):
        self.assertEqual(self.query("""
            WITH t AS NOT MATERIALIZED (FROM orders)
            SELECT a.id AS x, b.id AS y FROM t a, t b WHERE a.id=3 AND b.id=1
        """), [{"x": 3, "y": 1}])

    def test_one_unfiltered_reference(self):
        self.assertEqual(self.query("""
            WITH t AS NOT MATERIALIZED (FROM orders)
            SELECT count(*) n FROM t a, t b WHERE a.id=3
        """), [{"n": 3}])

    def test_duplicate_column(self):
        self.query("FROM orders", MANIFEST.replace("id: BIGINT", "id: BIGINT\n      id: VARCHAR"),
                   error="duplicate")
        self.assertFalse(self.urls)

    def test_wrong_detail_key(self):
        self.server.reply = lambda _: (200, {"data": ROWS[0]})
        self.query("FROM orders WHERE id=2", error="detail id")

    def test_empty_page(self):
        self.server.reply = lambda path: (200, {"data": ROWS if "after" in path else [],
                                               "meta": {"next": None if "after" in path else "skip"}})
        self.assertEqual(self.query("SELECT count(*) n FROM orders"), [{"n": 3}])
        self.assertEqual(self.urls, ["/api/orders", "/api/orders?after=skip"])

    def test_bounded_pages(self):
        self.server.reply = lambda _: (200, {"data": [], "meta": {"next": str(len(self.urls))}})
        self.query("FROM orders", error="page limit")
        self.assertEqual(len(self.urls), 100)

    def test_boolean_and_encoding(self):
        self.server.reply = lambda _: (200, {"data": [{"id": 9, "active": False, "status": "a&b"}],
                                              "meta": {"next": None}})
        self.assertEqual(self.query("SELECT active FROM orders WHERE status='a&b'",
                                    MANIFEST.replace("amount: BIGINT", "active: BOOLEAN")),
                         [{"active": False}])
        self.assertEqual(self.urls, ["/api/orders?state=a%26b"])

    def test_missing_id(self):
        self.server.reply = lambda _: (200, {"data": [{}], "meta": {"next": None}})
        self.query("FROM orders", error="missing id")
        self.server.reply = lambda _: (200, {"data": {"error": "failed"}})
        self.query("FROM orders WHERE id=2", error="detail id")
