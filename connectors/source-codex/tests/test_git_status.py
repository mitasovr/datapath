import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from worktrees import git_status, add_git_status


class StatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root/"repo"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        (self.repo/".gitignore").write_text("ignored\n")
        self.git("add", ".gitignore")
        self.git("commit", "-m", "initial")

    def git(self, *args):
        env = dict(PATH=os.environ["PATH"], HOME=str(self.root), GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git","-c","user.name=Test","-c","user.email=test@example.com",*args],
                       env=env,cwd=self.repo,check=True,capture_output=True)

    def test_file_changes_and_snapshot(self):
        (self.repo/"ignored").touch()
        self.assertEqual(git_status(self.repo), {"dirty":False,"comparison":"no_remote"})
        rows = [{"worktrees":[{"path":str(self.repo)}]} for _ in range(2)]
        with patch("worktrees.git_status", wraps=git_status) as check:
            add_git_status(rows)
            check.assert_called_once()
        (self.repo/"new").touch()
        add_git_status(rows)
        self.assertTrue(rows[1]["worktrees"][0]["dirty"])
        self.git("add","new")
        self.assertTrue(git_status(self.repo)["dirty"])
        self.git("commit","-m","add file")
        (self.repo/"new").write_text("change")
        self.assertTrue(git_status(self.repo)["dirty"])
        self.assertEqual(git_status(self.root),{})

    def test_linked_detached_and_remote_refs(self):
        self.git("update-ref","refs/remotes/origin/main","HEAD")
        self.git("symbolic-ref","refs/remotes/origin/HEAD","refs/remotes/origin/main")
        self.git("commit","--allow-empty","-m","one")
        other = self.root/"linked"
        self.git("worktree","add","--detach",str(other),"HEAD")
        self.git("commit","--allow-empty","-m","two")
        self.assertEqual(git_status(self.repo)["unpushed"],2)
        self.assertEqual(git_status(other)["unpushed"],1)
        self.git("update-ref","refs/remotes/origin/feature","HEAD")
        self.assertEqual(git_status(other)["unpushed"],0)
        self.assertEqual(git_status(self.repo)["unpushed"],0)
        (other/"local").touch()
        self.assertTrue(git_status(other)["dirty"])
        self.assertFalse(git_status(self.repo)["dirty"])
