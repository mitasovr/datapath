"""One local Codex rollout, read only. Never return raw events or tool outputs."""
from collections import defaultdict
from contextlib import closing, contextmanager
import hashlib
import json
from datetime import datetime
import os
import pwd
from pathlib import Path
import re
import sqlite3
import stat

from command_details import describe
from command_mask import masked_command
from worktrees import Worktrees, add_git_status, add_missing_activity

UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens",
                "reasoning_output_tokens", "total_tokens")
FIELDS = {
    "threads": ("thread_id model model_provider git_branch git_sha cli_version reasoning_effort "
                "approval_mode agent_role source project parent_id history_mode", "tokens_used created_at_ms updated_at_ms"),
    "turns": ("thread_id turn_id at status model effort", "duration_ms"),
    "items": ("thread_id turn_id at kind text action evidence status details masked_command", "exit_code duration_ms"),
    "token_usage": ("thread_id turn_id at model", " ".join(TOKEN_FIELDS)),
}
SCHEMAS = {name: {"type":"object", "required":["thread_id"], "properties":{
    **{k:{"type":"string"} for k in strings.split()},
    **{k:{"type":"integer"} for k in numbers.split()},
}} for name, (strings, numbers) in FIELDS.items()}


def visible(text):
    return isinstance(text,str) and not text.lstrip().startswith((
        "<environment_context>", "<permissions instructions>", "<INSTRUCTIONS>", "# AGENTS.md",
        "<app-context>", "<subagent_notification>", "<system-reminder>", "<skills_instructions>",
        "<collaboration_mode>", "<turn_aborted>", "<user_instructions>", "<developer_message>",
    ))


def clean(text):
    text = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|$)",
                  "[redacted]", str(text), flags=re.S)
    text = re.sub(r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[a-z0-9_-]{10,}", "[redacted]", text)
    # Mask an entire header or assignment, including auth schemes and quoted values.
    text = re.sub(r"""(?im)\b(?:[\w-]{0,80}(?:password|secret|token|api[_-]?key)|authorization|cookie)["']?[ \t]*[:=][^\r\n]*""",
                  "[redacted]", text)
    text = re.sub(r"(?i)\bbearer[ \t]+[^\s,;]+", "[redacted]", text)
    return re.sub(r"https?://[^/\s]+@","https://[redacted]@",text).replace(pwd.getpwuid(os.getuid()).pw_dir+"/","~/")


@contextmanager
def open_rollout(root, path, thread_id):
    parts = path.relative_to(root).parts
    if (len(parts) < 2 or parts[0] not in ("sessions","archived_sessions")
            or ".." in parts or not re.search(re.escape(thread_id) + r"(?:_[a-z0-9-]+)?[.]jsonl$",path.name)
            or path.resolve(strict=True) != path):
        raise ValueError("Invalid rollout location")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid rollout file")
        yield file


def events(file):
    bound = 8 * 1024 * 1024
    while line := file.readline(bound):
        if not line.endswith(b"\n"):
            while line and not line.endswith(b"\n"):
                line = file.readline(bound)
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event,dict) and isinstance(event.get("payload"),dict):
            yield event


def skill_name(path):
    parts = path.rstrip("/").split("/")
    return parts[-2] if len(parts)>1 and parts[-1]=="SKILL.md" else None


def extract(log, thread_id, start=None, trees=None):
    turns = {}
    rows = []
    detailed = set()
    usage = defaultdict(list)
    fallback_usage = defaultdict(list)
    seen = set()
    pending_compactions = defaultdict(int)
    preamble = []
    turn_paths = {}
    event_path = None
    current = "initial"
    at = ""

    def add(kind, text, action="", evidence="Recorded", **fields):
        if not isinstance(text,str) or not text.strip():
            return
        row = dict(thread_id=thread_id,turn_id=current,at=at,kind=kind,text=clean(text),
                   action=clean(action),evidence=evidence)
        row.update({k:v for k,v in fields.items() if isinstance(v,(str,int)) and not isinstance(v,bool)})
        if event_path:
            row["worktree"] = event_path
        rows.append(row)

    def file_event(path, action, evidence, status):
        if not isinstance(path,str) or not path:
            return
        add("file",path,action,evidence,status=status)
        skill = skill_name(path)
        if skill and action == "read":
            add("skill",skill,"SKILL.md read" if evidence=="Recorded" and status=="completed" else "SKILL.md reference",evidence,status=status)

    def command(cmd, actions, status, code, duration, *, patch_only=False):
        masked = None if patch_only else masked_command(cmd)
        details = describe(masked) if masked else None
        patch_source = cmd if patch_only else masked
        if isinstance(patch_source,str):
            for op,path in re.findall(r"\*\*\* (Add|Update|Delete) File: ([^\\\r\n]{1,512})(?=\\[nr]|[\r\n]|$)",patch_source):
                safe_path = masked_command(path)
                if safe_path:
                    file_event(safe_path,op.lower(),"Inferred",status)
        cmd = masked or "shell"
        # The command label excludes arguments, environment values and outputs.
        words = re.sub(r"^(?:\S*/)?(?:ba|z)?sh\s+-(?:lc|c)\s+", "", cmd, count=1).strip().split()
        label = os.path.basename(words[0]) if words else ""
        if not re.fullmatch(r"[a-zA-Z0-9_.+-]{1,60}",label):
            label = "shell"
        add("command",label,"Run",masked_command=masked,details=clean(details) if details else None,status=status,exit_code=code,duration_ms=duration)
        paths = set()
        for act in actions or []:
            if not isinstance(act,dict):
                continue
            path = act.get("path")
            if isinstance(path,str) and masked and path in masked and act.get("type") in ("read","search","list_files"):
                paths.add(path)
                file_event(path,act["type"],"Recorded",status)
        for path in set(re.findall(r"[\w~./@+-]+/SKILL[.]md\b",cmd)) - paths:
            file_event(path,"read","Inferred",status)

    for event in log:
        source, a = event.get("type"),event["payload"]
        kind = a.get("type")
        at = str(event.get("timestamp") or "")
        if source not in ("compacted","turn_context","event_msg","response_item","token_usage_record"):
            continue
        if source == "event_msg" and kind not in ("task_started","task_complete","turn_aborted","item_completed","token_count"):
            continue
        if source == "response_item" and kind not in ("compaction","message","function_call","custom_tool_call"):
            continue
        if a.get("turn_id"):
            current = str(a["turn_id"])
        if start is not None:
            try:
                instant = datetime.fromisoformat(at)
            except ValueError:
                continue
            if instant.tzinfo is None or instant < start:
                continue
        event_path = turn_paths.get(current)
        if trees and source == "turn_context":
            turn_paths[current] = trees.observe(a.get("cwd"), at)
        if trees and kind == "item_completed":
            item = a.get("item") or {}
            if item.get("type") == "CommandExecution":
                event_path = trees.observe(item.get("cwd"), at, command=True)
        if current == "initial" and source == "response_item" and kind == "compaction":
            add("tool", "Context compacted before the first turn", "ContextCompaction")
            preamble.append(rows[-1])
            continue
        if current != "initial" and preamble:
            for marker in preamble:
                marker["turn_id"] = current
            preamble.clear()
        turn = turns.setdefault(current,dict(thread_id=thread_id,turn_id=current,at=at,status="unknown"))
        # A rollout may record both the compaction and its completed UI item.
        # Keep the marker only, never the replacement history or summary.
        if source == "compacted" or (source == "response_item" and kind == "compaction"):
            pending_compactions[current] += 1
            add("tool", "Context compacted", "ContextCompaction")
            continue
        if source == "turn_context":
            for key in ("model","effort"):
                if isinstance(a.get(key),str):
                    turn[key]=a[key]
            continue
        if kind in ("task_started","task_complete","turn_aborted"):
            turn["status"] = {"task_started":"started","task_complete":"completed","turn_aborted":"aborted"}[kind]
            if type(a.get("duration_ms")) is int:
                turn["duration_ms"] = a["duration_ms"]
            continue
        if source == "token_usage_record" or kind == "token_count":
            info = a.get("info") or {}
            raw = a.get("usage") if source=="token_usage_record" else info.get("last_token_usage")
            if not isinstance(raw,dict):
                continue
            key = a.get("response_id") or (current, str(info.get("total_token_usage") or at))
            if key in seen:
                continue
            seen.add(key)
            target = usage if source=="token_usage_record" else fallback_usage
            target[current].append(dict(thread_id=thread_id,turn_id=current,at=at,
                                        model=a.get("model") or turn.get("model",""),
                                        **{k:raw[k] for k in TOKEN_FIELDS if type(raw.get(k)) is int}))
            continue
        if source == "response_item":
            if kind=="message" and a.get("role") in ("user","assistant"):
                parts = [c.get("text","") for c in a.get("content",[]) if isinstance(c,dict)
                         and c.get("type") in ("input_text","output_text") and visible(c.get("text"))]
                text = "\n".join(parts)
                if visible(text):
                    add(a["role"],text,evidence="Fallback")
            elif kind in ("function_call","custom_tool_call"):
                name = str(a.get("name") or "tool")
                raw = a.get("input") or a.get("arguments") or ""
                if name in ("exec","exec_command","apply_patch","shell","shell_command"):
                    offset = len(rows)
                    try:
                        args = json.loads(raw) if isinstance(raw,str) else raw
                    except (ValueError, RecursionError):
                        args = None
                    cmd = args.get("cmd") or args.get("command") if isinstance(args,dict) else None
                    if name=="apply_patch" or (isinstance(raw,str) and raw.startswith(("*** Begin Patch","*** Update File:"))):
                        command(raw,[],None,None,None,patch_only=True)
                    else:
                        command(cmd if isinstance(cmd,(str,list)) else "",[],None,None,None)
                    for row in rows[offset:]:
                        if row["kind"]=="command":
                            row.update(text=row["text"] if row.get("masked_command") else name,evidence="Fallback")
                else:
                    add("tool",name,evidence="Fallback")
            continue
        item = a.get("item") or {}
        typ = item.get("type")
        status = item.get("status")
        started,finish = a.get("started_at_ms"),a.get("completed_at_ms")
        duration = finish-started if type(started) is int and type(finish) is int else None
        if typ in ("AgentMessage","UserMessage"):
            role = "user" if typ=="UserMessage" else "assistant"
            parts = []
            for part in item.get("content",[]):
                if not isinstance(part,dict):
                    continue
                tag = str(part.get("type","")).lower()
                if tag == "text" and visible(part.get("text")):
                    parts.append(part.get("text",""))
                elif tag == "skill":
                    add("skill",part.get("name") or part.get("path"),"Requested")
                elif tag in ("image","localimage","audio","localaudio"):
                    parts.append("["+tag+"]")
            if parts:
                detailed.add((current,role))
                add(role,"\n".join(parts),item.get("phase") or "")
        elif typ=="CommandExecution":
            detailed.add((current,"command"))
            command(item.get("command"),item.get("parsed_cmd"),status,item.get("exit_code"),duration)
        elif typ=="FileChange":
            changes = item.get("changes") or {}
            if isinstance(changes,dict):
                for path,change in changes.items():
                    file_event(path,change.get("type","change") if isinstance(change,dict) else "change","Recorded",status)
        elif typ in ("SubAgentActivity","CollabAgentToolCall"):
            add("agent",item.get("agent_thread_id") or item.get("tool") or typ,
                str(item.get("kind") or item.get("model") or typ),status=status)
        elif typ == "ContextCompaction":
            if pending_compactions[current]:
                pending_compactions[current] -= 1
            else:
                add("tool", "Context compacted", typ, status=status, duration_ms=duration)
        elif typ in ("McpToolCall","DynamicToolCall","Extension","WebSearch","ImageView","ImageGeneration","Plan"):
            detailed.add((current,"tool",item.get("tool") or typ))
            add("tool",str(item.get("tool") or item.get("kind") or typ),
                item.get("server") or typ,status=status,duration_ms=duration)
    # Prefer typed events over replay messages for the same turn.
    unique = []
    inferred = set()
    for row in rows:
        key = (row["turn_id"],row["kind"])
        if row["evidence"]=="Fallback" and (key in detailed or (*key,row["text"]) in detailed):
            continue
        if row["evidence"]=="Inferred":
            identity = (*key,row["text"],row["action"])
            if identity in inferred:
                continue
            inferred.add(identity)
        unique.append(row)
    return {"turns":list(turns.values()),"items":unique,
            "token_usage":[r for t in turns for r in (usage[t] or fallback_usage[t])]}


def sessions(root, start, previous, include_history=True):
    """Return a current index and complete replacements for changed rollouts."""
    db = root / "state_5.sqlite"
    if db.resolve(strict=True) != db:
        raise ValueError("Invalid Codex database")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as conn:
        conn.execute("pragma query_only=on")
        conn.execute("pragma trusted_schema=off")
        conn.execute("begin")
        conn.row_factory = sqlite3.Row
        cutoff = int(start.timestamp()*1000) if start else 0
        threads = conn.execute("select * from threads where updated_at_ms >= ? order by id", (cutoff,)).fetchall()
        links = defaultdict(list)
        for parent, child, status in conn.execute(
                "select parent_thread_id,child_thread_id,status from thread_spawn_edges order by child_thread_id"):
            links[parent].append((child,status))

    index, changed, versions = [], [], {}
    for thread in threads:
        key = thread["id"]
        source = thread["source"]
        if not UUID.fullmatch(key) or "subagent" in (source or ""):
            continue
        project = Path((thread["cwd"] or "").replace(chr(92), "/")).name
        summary = dict(id=key, project=project, name=thread["name"] or "", archived=int(thread["archived"]),
                       created_at=thread["created_at_ms"], updated_at=thread["updated_at_ms"])
        trees = Worktrees(thread["cwd"])
        summary["worktrees"] = trees.rows()
        index.append(summary)
        if not include_history or not thread["rollout_path"]:
            continue
        meta = {k:thread[k] for k in SCHEMAS["threads"]["properties"] if k in thread.keys()
                and thread[k] is not None and k!="source"}
        meta.update(thread_id=key, project=project)
        if isinstance(source,str) and source.isidentifier():
            meta["source"] = source
        try:
            with open_rollout(root, Path(thread["rollout_path"]), key) as file:
                info = os.fstat(file.fileno())
                fingerprint = ["masked-commands-v1", thread["cwd"], str(start), info.st_ino, info.st_size, info.st_mtime_ns, meta, links[key]]
                version = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
                summary["version"] = version
                cached = previous.get(key)
                if isinstance(cached, dict) and cached.get("version") == version:
                    versions[key] = cached
                    summary["worktrees"] = Worktrees(thread["cwd"], cached["activity"]).rows()
                    continue
                data = extract(events(file), key, start, trees)
                summary["worktrees"] = trees.rows()
                versions[key] = dict(version=version, activity=trees.activity)
        except (FileNotFoundError, PermissionError, ValueError):
            # Remote, missing or unsafe paths provide metadata only.
            summary.pop("version", None)
            versions.pop(key, None)
            continue
        for child,status in links[key]:
            data["items"].append(dict(thread_id=key,turn_id="",at="",kind="agent",action="Child thread",
                                      text=child,status=status or "",evidence="Recorded"))
        data["threads"] = [meta]
        items = [{"stream":name,"data":row} for name,rows in data.items() for row in rows]
        changed.append(dict(id=key, version=version, items=json.dumps(items,ensure_ascii=False,separators=(",",":"))))
    add_missing_activity(root, index, cutoff)
    add_git_status(index)
    return index, changed, versions
