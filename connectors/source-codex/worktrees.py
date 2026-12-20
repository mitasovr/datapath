"""Local worktree metadata only. Never run commands from session logs."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from urllib.parse import unquote, urlsplit

import pygit2


def metadata(path):
    if path.is_symlink() or not path.is_file():
        return ""
    with path.open("rb") as file:
        data = file.read(4097)
    return data.decode().strip() if len(data) <= 4096 else ""


def identify(cwd):
    if not isinstance(cwd, str):
        return None
    if cwd.startswith("file:"):
        url = urlsplit(cwd)
        if url.netloc not in ("", "localhost") or url.query or url.fragment:
            return None
        cwd = unquote(url.path, errors="strict")
    if not cwd.startswith("/") or re.search(r"[\x00-\x1f\x7f]",cwd):
        return None
    path = Path(cwd)
    if not path.is_dir():
        return None
    path = path.resolve()
    for folder in (path, *path.parents):
        marker = folder/".git"
        if marker.is_symlink():
            return None
        if marker.is_dir():
            admin, repo, name = marker, folder.name, "Main"
        elif marker.is_file():
            pointer = metadata(marker)
            if not pointer.startswith("gitdir: "):
                return None
            admin = (folder/pointer[8:]).resolve()
            if admin.parent.name != "worktrees" or not metadata(admin/"commondir"):
                return None
            common = (admin/metadata(admin/"commondir")).resolve()
            if common != admin.parent.parent or (admin/metadata(admin/"gitdir")).resolve() != marker:
                return None
            repo = common.parent.name if common.name == ".git" else common.name
            name = folder.parent.name if folder.parent.parent.name == "worktrees" else folder.name
        else:
            continue
        head = metadata(admin/"HEAD")
        if head.startswith("ref: refs/heads/"):
            branch = head.removeprefix("ref: refs/heads/")
        elif re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", head):
            branch = "Detached " + head[:8]
        else:
            return None
        return dict(path=str(folder), name=name, repo=repo, branch=branch)
    return None


class Worktrees:
    def __init__(self, cwd, activity=None):
        self.cache = {}
        self.activity = activity or {}
        self.primary = self.lookup(cwd)

    def lookup(self, cwd):
        if not isinstance(cwd, str):
            return None
        if cwd not in self.cache:
            try:
                self.cache[cwd] = identify(cwd)
            except (OSError, ValueError, RuntimeError):
                self.cache[cwd] = None
        return self.cache[cwd]

    def observe(self, cwd, at, command=False):
        tree = self.lookup(cwd)
        if not tree:
            return None
        key = tree["path"]
        stats = self.activity.setdefault(key, dict(commands=0))
        stats["commands"] += int(command)
        if isinstance(at, str):
            try:
                stamp = datetime.fromisoformat(at)
                at = int(stamp.timestamp()*1000) if stamp.tzinfo else None
            except (ValueError, OverflowError, OSError):
                at = None
        if isinstance(at, int):
            stats["first"] = min(stats.get("first", at), at)
            stats["last"] = max(stats.get("last", at), at)
        return key

    def rows(self):
        rows = {}
        if self.primary:
            rows[self.primary["path"]] = dict(self.primary, commands=0)
        for path, stats in self.activity.items():
            tree = self.lookup(path)
            if tree and tree["path"] == path:
                rows[path] = {**tree, **stats}
        return list(rows.values())


def add_missing_activity(root, summaries, cutoff):
    """Use projected command metadata for sessions without a readable JSONL."""
    missing = {s["id"]:s for s in summaries if not s.get("version")}
    db = root/"thread_history_1.sqlite"
    if not missing or db.is_symlink() or not db.is_file():
        return
    try:
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as conn:
            conn.execute("pragma query_only=on")
            conn.execute("pragma trusted_schema=off")
            for key, summary in missing.items():
                trees = Worktrees(None)
                for cwd, at in conn.execute("""
                    select json_extract(item_json,'$.cwd'),created_at_ms from thread_items
                    where thread_id=? and item_type='commandExecution' and created_at_ms>=?
                    order by rollout_ordinal
                """, (key,cutoff)):
                    trees.observe(cwd, at, command=True)
                combined = {t["path"]:t for t in summary["worktrees"]}
                combined.update({t["path"]:t for t in trees.rows()})
                summary["worktrees"] = list(combined.values())
    except sqlite3.Error:
        # Older Codex versions may not provide the optional projection.
        return


def git_status(path):
    """Compare HEAD with local remote-tracking refs, including for detached worktrees."""
    result = {}
    errors = (pygit2.GitError, OSError, ValueError, KeyError, TypeError)
    try:
        repo = pygit2.Repository(str(path), flags=pygit2.enums.RepositoryOpenFlag.NO_SEARCH)
        if repo.is_bare or not repo.workdir or Path(repo.workdir).resolve() != Path(path):
            return result
    except errors:
        return result

    try:
        result["dirty"] = bool(repo.status(untracked_files="normal", ignored=False))
    except errors:
        pass

    try:
        if repo.head_is_unborn:
            result["comparison"] = "unborn"
        elif repo.is_shallow:
            result["comparison"] = "shallow"
        else:
            tips = {repo.branches.remote[name].resolve().target for name in repo.branches.remote}
            if tips:
                history = repo.walk(repo.head.target)
                for tip in tips:
                    history.hide(tip)
                result["unpushed"] = sum(1 for _ in history)
            else:
                result["comparison"] = "no_remote"
    except errors:
        pass
    return result


def add_git_status(summaries):
    # A Git change does not necessarily change the session history checkpoint.
    cache = {}
    for summary in summaries:
        for tree in summary["worktrees"]:
            path = tree["path"]
            if path not in cache:
                cache[path] = git_status(path)
            tree.update(cache[path])
