import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from runtime.data.scripts.dbt_storage import dbt_executable, deploy_resource

MODELS = Path(__file__).resolve().parents[3] / "examples/ui-vega/.datapath/resources/tic_tac_toe/dbt/models"


class GameTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        for name in ("moves", "turns", "wins", "violations", "board"):
            sql = (MODELS / (name + ".sql")).read_text().split("}}", 1)[1]
            sql = re.sub(r"{{ ref\('([a-z]+)'\) }}", r"\1", sql)
            self.db.execute(f"create table moves ({sql})" if name == "moves"
                            else f"create view {name} as {sql}")

    def state(self):
        return self.db.execute("select status, version from board where cell='1'").fetchone()

    def play(self, cells, invalid=False, version=None):
        for cell in cells:
            previous = version or self.state()[1]
            self.db.execute("insert into moves(uuid,created_at,cell,previous) values(hex(randomblob(16)),'now',?,?)",
                            (cell, previous))
            self.assertEqual(bool(self.db.execute("select * from violations").fetchall()), invalid)
            self.db.rollback() if invalid else self.db.commit()

    def test_turns_and_restart(self):
        self.assertEqual(self.state(), ("Ходит X", "start"))
        self.play("1")
        self.assertEqual(self.state()[0], "Ходит O")
        self.play("1", True)
        self.play("2", True, "start")
        self.play("2")
        self.play("0")
        self.assertEqual(self.state()[0], "Ходит X")
        self.assertEqual(self.db.execute("select count(*) from moves").fetchone()[0], 3)
        self.assertEqual(self.db.execute("select count(*) from board where available='yes'").fetchone()[0], 9)

    def test_endings(self):
        for moves, result in [("14253", "Победил X"),
                              ("123548", "Победил O"), ("12539", "Победил X"),
                              ("123546879", "Ничья")]:
            self.play(moves)
            self.assertEqual(self.state()[0], result)
            self.play("8", True)
            self.play("0")


@unittest.skipUnless(dbt_executable(), "requires dbt-sqlite")
class DeploymentTest(unittest.TestCase):
    def test_create_board(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "game.sqlite"
            deploy_resource(MODELS.parents[1], database)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("select count(*) from board").fetchone(), (9,))
