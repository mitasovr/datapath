import json
import sqlite3
import unittest
from pathlib import Path

RESOURCE = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/banking"


class TransactionTagJournalTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        manifest = json.loads((RESOURCE / "index.json").read_text())
        for name in ("tag", "tag_rule", "tag_link"):
            path = f"data-types/{name}_event.json"
            self.assertIn(path, manifest["dataTypes"])
            entry = json.loads((RESOURCE / path).read_text())
            schema = json.loads((RESOURCE / entry["schema"]).read_text())
            self.assertEqual(schema["properties"]["type"]["const"], entry["type"])
            columns = [key for key in schema["properties"] if key != "type"]
            self.db.execute(f"CREATE TABLE {entry['table']} (uuid, created_at, {', '.join(columns)})")
        views = {view["id"]: view["file"] for view in manifest["storage"]["views"]}
        for name in ("tags_current", "tag_rules_current", "tag_links_current", "tag_write_violations", "tag_state_history", "transaction_tag_assignments"):
            self.db.execute(f"CREATE VIEW {name} AS " + (RESOURCE / views[name]).read_text())

    def test_operation_types_and_uncategorized_rules(self):
        self.db.executescript("""
            CREATE TABLE transactions_stable(provider_id, subject_id, unique_key, merchant, transaction_type);
            INSERT INTO transactions_stable VALUES
              ('bank','owner','transfer','arbitrary','Internal Transfer'),
              ('bank','owner','fee',NULL,'Fee'),
              ('bank','owner','shop','SHOP 1','POS Payment'),
              ('bank','owner','revolut','REVOLUT FEE','POS Payment'),
              ('bank','owner','near','Fee','Fee adjustment'),
              ('bank','owner','linked','SHELL','POS Payment');
            INSERT INTO tag_events
            SELECT id, '2026-01-01', id, 'name', id FROM
              (SELECT 'transfer' id UNION SELECT 'fee' UNION SELECT 'shop' UNION SELECT 'none'
               UNION SELECT 'fuel' UNION SELECT 'shell')
            UNION ALL SELECT id, '2026-01-01', id, 'tag_kind',
              CASE id WHEN 'shell' THEN 'merchant' ELSE 'group' END FROM
              (SELECT 'transfer' id UNION SELECT 'fee' UNION SELECT 'shop' UNION SELECT 'none'
               UNION SELECT 'fuel' UNION SELECT 'shell');
            INSERT INTO tag_link_events VALUES ('l','2026-01-01','l','shell','fuel','0');
            INSERT INTO tag_rule_events
              (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field)
            VALUES
              ('a','2026-01-01','a','Internal Transfer','transfer','','0','transaction_type'),
              ('b','2026-01-01','b','Fee','fee','','0','transaction_type'),
              ('c','2026-01-01','c','%SHOP%','shop','','0',NULL),
              ('d','2026-01-01','d','%','none','','0','uncategorized'),
              ('e','2026-01-01','e','%SHELL%','shell','','0',NULL);
        """)
        actual = {key: json.loads(groups) for key, groups in self.db.execute(
            "SELECT unique_key, group_tag_ids FROM transaction_tag_assignments"
        )}
        self.assertEqual(actual, dict(transfer=['transfer'], fee=['fee'], shop=['shop'],
                                      revolut=['none'], near=['none'], linked=['fuel']))

    def test_tag_attributes_are_independent_and_restore_keeps_latest_name(self):
        self.db.executescript("""
            INSERT INTO tag_events (uuid, created_at, tag_id, field, value) VALUES
                ('a', '2026-01-01', 'omv', 'name', 'Old'),
                ('b', '2026-01-01', 'omv', 'tag_kind', 'merchant'),
                ('c', '2026-01-01', 'omv', 'name', 'OMV'),
                ('d', '2026-01-02', 'omv', 'deleted', '1'),
                ('e', '2026-01-02', 'incomplete', 'name', 'Incomplete');
        """)
        self.assertEqual(self.db.execute("SELECT * FROM tags_current").fetchall(), [])
        self.db.execute("INSERT INTO tag_events VALUES ('f','2026-01-03','omv','deleted','0')")
        self.assertEqual(self.db.execute("SELECT tag_id, name, tag_kind FROM tags_current").fetchall(),
                         [('omv', 'OMV', 'merchant')])

    def test_rules_and_links_keep_versions_and_hide_deleted_records(self):
        self.db.executescript("""
            INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES
                ('a', '2026-01-01', 'r', 'OLD%', 'omv', 'bank', '0'),
                ('b', '2026-01-01', 'r', 'OMV%', 'omv', 'bank', '0');
            INSERT INTO tag_link_events (uuid, created_at, link_id, child_tag_id, parent_tag_id, deleted) VALUES
                ('a', '2026-01-01', 'l', 'omv', 'travel', '0'),
                ('b', '2026-01-02', 'l', 'omv', 'travel', '1');
        """)
        self.assertEqual(self.db.execute("SELECT rule_id, pattern FROM tag_rules_current").fetchall(),
                         [('r', 'OMV%')])
        self.assertEqual(self.db.execute("SELECT * FROM tag_links_current").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM tag_link_events").fetchone(), (2,))

    def test_rejects_invalid_references_and_cycles_in_the_final_graph(self):
        self.db.executescript("""
            INSERT INTO tag_events VALUES
                ('a','2026-01-01','merchant','name','OMV'),
                ('b','2026-01-01','merchant','tag_kind','merchant'),
                ('c','2026-01-01','fuel','name','Fuel'),
                ('d','2026-01-01','fuel','tag_kind','group'),
                ('e','2026-01-01','travel','name','Travel'),
                ('f','2026-01-01','travel','tag_kind','group');
            INSERT INTO tag_link_events VALUES
                ('a','2026-01-01','l1','merchant','fuel','0'),
                ('b','2026-01-01','l2','fuel','travel','0');
        """)
        violations = lambda: [row[0] for row in self.db.execute("SELECT message FROM tag_write_violations")]
        self.assertEqual(violations(), [])
        self.db.execute("INSERT INTO tag_link_events VALUES ('c','2026-01-02','l3','travel','fuel','0')")
        self.assertTrue(any("cycle" in message for message in violations()))
        self.db.execute("INSERT INTO tag_link_events VALUES ('d','2026-01-03','l3','travel','fuel','1')")
        self.db.execute("INSERT INTO tag_link_events VALUES ('e','2026-01-03','l4','fuel','fuel','0')")
        self.assertTrue(any("cycle" in message for message in violations()))
        self.db.execute("INSERT INTO tag_link_events VALUES ('f','2026-01-03','l4','fuel','fuel','1')")
        self.db.execute("INSERT INTO tag_events VALUES ('g','2026-01-03','travel','tag_kind','merchant')")
        self.assertTrue(any("group" in message for message in violations()))
        self.db.execute("INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES ('a','2026-01-03','r','OMV%','missing','','0')")
        self.assertTrue(any("missing tag" in message for message in violations()))

    def test_history_uses_same_cut_for_attributes_rules_and_links(self):
        self.db.executescript("""
            INSERT INTO tag_events VALUES
                ('a','2026-01-01','omv','name','First'),
                ('b','2026-01-01','omv','name','OMV'),
                ('c','2026-01-01','omv','tag_kind','merchant'),
                ('d','2026-01-03','omv','name','New');
            INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES ('a','2026-01-01','r','OMV%','omv','','0');
            INSERT INTO tag_link_events VALUES
                ('a','2026-01-01','l','omv','fuel','0'),
                ('b','2026-01-03','l','omv','fuel','1');
        """)
        sql = """SELECT stream, value FROM tag_state_history
                 WHERE valid_from <= ?1 AND (valid_to IS NULL OR ?1 < valid_to)
                 ORDER BY stream, field"""
        before = self.db.execute(sql, ('2026-01-02',)).fetchall()
        self.assertEqual(before[:2], [('link', None), ('rule', 'OMV%')])
        self.assertEqual(before[2:], [('tag', 'OMV'), ('tag', 'merchant')])
        after = self.db.execute(sql, ('2026-01-03',)).fetchall()
        self.assertEqual(after[2:], [('tag', 'New'), ('tag', 'merchant')])
        self.assertEqual(self.db.execute("""
            SELECT deleted FROM tag_state_history WHERE stream = 'link' AND valid_to IS NULL
        """).fetchone(), ('1',))

    def test_multiple_patterns_conflict_and_group_paths_deduplicate(self):
        self.db.executescript("""
            CREATE TABLE transactions_stable(provider_id, subject_id, unique_key, merchant,
                occurred_at, value, currency, description, source_unique_key, transaction_type);
            CREATE TABLE transaction_file_labels(provider_id, subject_id, unique_key, source_files);
            INSERT INTO transactions_stable (provider_id, subject_id, unique_key, merchant) VALUES
                ('bank','owner','fuel','OMV FUEL'),
                ('bank','owner','shop','OMV SHOP'),
                ('bank','owner','none','OTHER');
            INSERT INTO tag_events VALUES
                ('a','2026-01-01','omv','name','OMV'),
                ('b','2026-01-01','omv','tag_kind','merchant'),
                ('c','2026-01-01','other','name','Other'),
                ('d','2026-01-01','other','tag_kind','merchant'),
                ('e','2026-01-01','fuel','name','Fuel'),
                ('f','2026-01-01','fuel','tag_kind','group'),
                ('g','2026-01-01','travel','name','Travel'),
                ('h','2026-01-01','travel','tag_kind','group');
            INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES
                ('a','2026-01-01','r1','OMV%','omv','bank','0'),
                ('b','2026-01-01','r2','OMV FUEL','omv','','0'),
                ('c','2026-01-01','r3','OMV SHOP','other','','0'),
                ('d','2026-01-01','r4','OMV%','fuel','','0'),
                ('e','2026-01-01','r5','OMV FUEL','travel','','0');
            INSERT INTO tag_link_events VALUES ('a','2026-01-01','l','fuel','travel','0');
        """)
        rows = self.db.execute("""
            SELECT unique_key, merchant_status, merchant_tag_id, group_tag_ids, merchant_matches
            FROM transaction_tag_assignments ORDER BY unique_key
        """).fetchall()
        self.assertEqual([row[:3] for row in rows],
                         [('fuel','matched','omv'),('none','unmatched',None),('shop','conflict',None)])
        self.assertEqual(json.loads(rows[0][3]), ['fuel', 'travel'])
        self.assertEqual(json.loads(rows[1][3]), [])
        self.assertEqual(json.loads(rows[2][3]), ['fuel', 'travel'])
        self.assertEqual({m['rule_id'] for m in json.loads(rows[2][4])}, {'r1', 'r3'})
        self.db.execute("CREATE VIEW transactions_tagged AS " + (RESOURCE / "storage/transactions-tagged.sql").read_text())
        projected = self.db.execute("""
            SELECT unique_key, merchant, merchant_original, merchant_rule_status, tag_labels
            FROM transactions_tagged ORDER BY unique_key
        """).fetchall()
        self.assertEqual(projected, [
            ('fuel', 'OMV', 'OMV FUEL', 'matched', 'OMV, Fuel, Travel'),
            ('none', 'OTHER', 'OTHER', 'unmatched', None),
            ('shop', None, 'OMV SHOP', 'conflict', 'Fuel, Travel'),
        ])


    def test_replays_old_assignments_from_the_three_journals(self):
        self.db.executescript("""
            CREATE TABLE transactions_stable(provider_id, subject_id, unique_key, merchant, transaction_type);
            INSERT INTO transactions_stable VALUES ('bank','owner','fuel','OMV FUEL','POS Payment');
            INSERT INTO tag_events VALUES
                ('a','2026-01-01','omv','name','OMV'),
                ('b','2026-01-01','omv','tag_kind','merchant'),
                ('c','2026-01-01','travel','name','Travel'),
                ('d','2026-01-01','travel','tag_kind','group');
            INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES
                ('a','2026-01-01','rule','OMV%','omv','','0'),
                ('b','2026-01-03','rule','OMV%','omv','','1');
            INSERT INTO tag_rule_events
              (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field) VALUES
                ('c','2026-01-01','type','POS Payment','travel','','0','transaction_type'),
                ('d','2026-01-03','type','POS Payment','travel','','1','transaction_type');
            INSERT INTO tag_link_events VALUES
                ('a','2026-01-01','link','omv','travel','0'),
                ('b','2026-01-03','link','omv','travel','1');
        """)
        query = "SELECT merchant_tag_id, group_tag_ids FROM transaction_tag_assignments"
        self.assertEqual(self.db.execute(query).fetchall(), [(None, '[]')])

        cutoff = '2026-01-02'
        selected = self.db.execute("""
            SELECT stream, record_id, field, value, tag_id, provider_id,
                child_tag_id, parent_tag_id, deleted, uuid, valid_from, match_field
            FROM tag_state_history
            WHERE valid_from <= ?1 AND (valid_to IS NULL OR ?1 < valid_to)
        """, (cutoff,)).fetchall()
        self.db.executescript("DELETE FROM tag_events; DELETE FROM tag_rule_events; DELETE FROM tag_link_events;")
        for stream, key, field, value, tag, provider, child, parent, deleted, event, time, match_field in selected:
            if stream == 'tag':
                self.db.execute("INSERT INTO tag_events VALUES (?,?,?,?,?)", (event,time,key,field,value))
            elif stream == 'rule':
                self.db.execute("INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field) VALUES (?,?,?,?,?,?,?,?)", (event,time,key,value,tag,provider,deleted,match_field))
            else:
                self.db.execute("INSERT INTO tag_link_events VALUES (?,?,?,?,?,?)", (event,time,key,child,parent,deleted))
        self.assertEqual(self.db.execute(query).fetchall(), [('omv', '["travel"]')])
        self.assertEqual(self.db.execute(
            "SELECT match_field FROM tag_rules_current WHERE rule_id = 'type'"
        ).fetchone(), ('transaction_type',))

    def test_graphql_exposes_tag_choices_links_and_assignment_details(self):
        objects = json.loads((RESOURCE / "hasura/subgraph.json").read_text())["objects"]
        connector = next(obj["definition"] for obj in objects if obj["kind"] == "DataConnectorLink")
        collections = {c["name"] for c in connector["schema"]["schema"]["collections"]}
        for name, fields in {
            "tags_current": {"tag_id", "name", "tag_kind"},
            "tag_links_current": {"link_id", "child_tag_id", "parent_tag_id"},
            "transaction_tag_assignments": {"unique_key", "merchant_status", "merchant_matches", "group_tag_ids"},
        }.items():
            with self.subTest(name=name):
                self.assertIn(name, collections)
                permissions = next(obj["definition"] for obj in objects
                                   if obj["kind"] == "TypePermissions" and obj["definition"]["typeName"] == name)
                self.assertTrue(fields <= set(permissions["permissions"][0]["output"]["allowedFields"]))

    def test_tag_links_interface_uses_the_journal_for_add_and_remove(self):
        routes = json.loads((RESOURCE / "routes.json").read_text())["root"]["children"]
        route = next(route for route in routes if route["id"] == "tagLinks")
        self.assertEqual(route["interface"], "tag_links")
        ui = json.loads((RESOURCE / "ui/tag-links.json").read_text())["elements"]
        self.assertEqual(ui["new-group"]["props"]["endpoint"], "/api/forms")
        self.assertEqual(ui["group-name-event"]["type"], "FieldGroup")
        self.assertEqual(ui["group-kind-event"]["type"], "FieldGroup")
        self.assertEqual(ui["parent"]["props"]["optionsFrom"], {"$context": ["data", "groups"]})
        for key, deleted in (("add", "0"), ("remove", "1")):
            form = ui[key]
            self.assertEqual(form["props"]["endpoint"], "/api/forms")
            self.assertEqual(ui[f"{key}-type"]["props"]["value"], "bank_tag_link_event")
            self.assertEqual(ui[f"{key}-deleted"]["props"]["value"], deleted)
            self.assertIn("tag_links", form["props"]["onSuccess"]["queryIds"])

    def test_inline_editor_keeps_rule_changes_in_the_transaction_row(self):
        ui = json.loads((RESOURCE / "ui/transactions.json").read_text())["elements"]
        self.assertIn("merchant-editor", ui["cell-merchant"]["children"])
        self.assertEqual(ui["new-existing-tag"]["props"]["optionsFrom"], {"$context": ["tagChoices"]})
        self.assertEqual(ui["new-tag-rule"]["type"], "FieldGroup")
        self.assertEqual(ui["new-tag-name"]["type"], "FieldGroup")
        self.assertEqual(ui["new-tag-kind"]["type"], "FieldGroup")
        archive = json.loads((RESOURCE / "ui/merchant-rules.json").read_text())["elements"]
        self.assertFalse(any(node["type"] == "Form" for node in archive.values()))


class TagListPageTest(unittest.TestCase):
    def test_tag_list_is_reachable_and_uses_current_tags(self):
        def read(name):
            return json.loads((RESOURCE / name).read_text())

        manifest = read("index.json")
        routes = read("routes.json")["root"]["children"]
        route = next((route for route in routes if route.get("path") == "tags"), None)
        self.assertIsNotNone(route, "The bank needs a /tags route")
        interface = next(entry["file"] for entry in manifest["interfaces"]
                         if entry["id"] == route["interface"])
        elements = read(interface)["elements"]
        table = next(node["props"] for node in elements.values() if node["type"] == "DataTable")
        query = next(entry["file"] for entry in manifest["queries"] if entry["id"] == table["queryId"])
        self.assertEqual([column["field"] for column in table["columns"]], ["name", "tag_kind"])
        document = (RESOURCE / query).read_text()
        self.assertIn(table["resultPath"][-1], document)
        self.assertIn("banking__sources__tags_current", document)
        self.assertIn("{name: asc}", document)
        layout = read("ui/layout.json")["elements"]
        self.assertTrue(any(layout[key]["props"].get("action", {}).get("to", {}).get("route") == route["id"]
                            for key in layout["pages"]["children"]))


class ActiveRuleListTest(unittest.TestCase):
    def test_shows_both_shell_patterns_and_omits_deleted_rules(self):
        manifest = json.loads((RESOURCE / "index.json").read_text())
        views = {view["id"]: view["file"] for view in manifest["storage"]["views"]}
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE tag_events(uuid, created_at, tag_id, field, value);
                CREATE TABLE tag_rule_events(uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field);
                INSERT INTO tag_events VALUES
                  ('1','2026-01-01','shell','name','Shell'),
                  ('2','2026-01-01','shell','tag_kind','merchant');
                INSERT INTO tag_rule_events (uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted) VALUES
                  ('1','2026-01-01','a','SHELL BELI BREZI%','shell','icard','0'),
                  ('2','2026-01-01','b','SHELL OPALCHENSKA%','shell','icard','0'),
                  ('3','2026-01-01','c','OLD%','shell','icard','0'),
                  ('4','2026-01-02','c','OLD%','shell','icard','1');
            """)
            for name in ("tags_current", "tag_rules_current", "tag_rule_list"):
                db.execute(f"CREATE VIEW {name} AS " + (RESOURCE / views[name]).read_text())
            self.assertEqual(db.execute(
                "SELECT pattern, tag_name FROM tag_rule_list ORDER BY pattern"
            ).fetchall(), [("SHELL BELI BREZI%", "Shell"), ("SHELL OPALCHENSKA%", "Shell")])
        ui = json.loads((RESOURCE / "ui/merchant-rules.json").read_text())["elements"]
        self.assertEqual(ui["active-rules"]["props"]["queryId"], "tag_rule_list")
        self.assertEqual({node["props"]["queryId"] for node in ui.values()
                          if "queryId" in node["props"]}, {"tag_rule_list"})
        self.assertNotIn("archive", ui)
        self.assertTrue({"merchant_rules", "merchant_rule_history"}.isdisjoint(
            query["id"] for query in manifest["queries"]))
        for name in ("graphql/merchant-rules.graphql", "graphql/merchant-rule-history.graphql",
                     "storage/merchant-rule-history.sql"):
            self.assertFalse((RESOURCE / name).exists(), name)
        self.assertNotIn("merchant_rule_history", views)
        self.assertNotIn("merchant_rules_current", views)
        self.assertNotIn("data-types/merchant_rule_event.json", manifest["dataTypes"])
        subgraph = json.loads((RESOURCE / "hasura/subgraph.json").read_text())
        model_names = {o["definition"]["name"] for o in subgraph["objects"] if o["kind"] == "Model"}
        self.assertTrue({"merchant_rules", "merchant_rule_history"}.isdisjoint(model_names))
