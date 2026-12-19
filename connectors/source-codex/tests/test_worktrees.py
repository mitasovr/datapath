import json
from pathlib import Path
import tempfile
import unittest

from codex_detail import extract
from worktrees import Worktrees


class WorktreeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.repo = base/"main repo"
        self.tree = base/"worktrees"/"abc1"/"main repo"
        self.admin = self.repo/".git"/"worktrees"/"demo"
        self.admin.mkdir(parents=True)
        (self.repo/".git"/"HEAD").write_text("ref: refs/heads/main\n")
        (self.tree/"src").mkdir(parents=True)
        (self.tree/".git").write_text(f"gitdir: {self.admin}\n")
        (self.admin/"commondir").write_text("../..\n")
        (self.admin/"gitdir").write_text(str(self.tree/".git")+"\n")
        (self.admin/"HEAD").write_text("ref: refs/heads/feature/example\n")

    def test_roots_and_activity(self):
        trees = Worktrees(str(self.repo))
        events = [dict(type="event_msg",timestamp=f"2026-12-01T10:0{i}:00Z",
                       payload=dict(type="item_completed",turn_id="one",
                                    item=dict(type="CommandExecution",id=str(i),command="pwd",cwd=cwd)))
                  for i,cwd in enumerate([(self.tree/"src").as_uri(),str(self.tree),str(self.repo)])]
        result = extract(events,"thread",trees=trees)
        main, linked = trees.rows()
        self.assertEqual((main["path"],main["branch"],main["commands"]),(str(self.repo),"main",1))
        self.assertEqual((linked["path"],linked["branch"],linked["commands"]),(str(self.tree),"feature/example",2))
        self.assertEqual(linked["last"]-linked["first"],60000)
        self.assertEqual(result["items"][0]["worktree"],str(self.tree))
        self.assertEqual(Worktrees(str(self.repo),trees.activity).rows(),trees.rows())
        (self.admin/"HEAD").write_text("a"*40)
        self.assertIn("aaaaaaa",Worktrees(str(self.tree)).rows()[0]["branch"])

    def test_no_link_for_missing_or_fake_git(self):
        self.assertEqual(Worktrees("/nonexistent/worktree").rows(),[])
        (self.admin/"gitdir").write_text("/other/.git")
        self.assertEqual(Worktrees(str(self.tree)).rows(),[])
        self.assertEqual(Worktrees("file://remote/tmp").rows(),[])

    def test_projected_commands_for_unavailable_history(self):
        import sqlite3
        from contextlib import closing
        from worktrees import add_missing_activity

        root = self.repo.parent
        with closing(sqlite3.connect(root/"thread_history_1.sqlite")) as db:
            db.execute("create table thread_items(thread_id,item_type,item_json,created_at_ms,rollout_ordinal)")
            for t in (1,2,3):
                db.execute("insert into thread_items values('a','commandExecution',?,?,?)",
                           (json.dumps({"cwd":str(self.tree/"src")}),t,t))
            db.commit()
        summary = dict(id="a",worktrees=Worktrees(str(self.repo)).rows())
        add_missing_activity(root,[summary],2)
        main, linked = summary["worktrees"]
        self.assertEqual(main["commands"],0)
        self.assertEqual((linked["commands"],linked["first"],linked["last"]),(2,2,3))
