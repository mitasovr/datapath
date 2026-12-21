"""Project a few known command shapes into display text, never execute a command."""
import json
import os
import re
import shlex
from urllib.parse import urlsplit

# Unknown path components can be webhook secrets or credentials.
ROUTES = {"api", "graphql", "forms", "health", "healthz", "status", "v1", "v2",
          "v3", "models", "responses", "chat", "completions", "hooks", "sessions"}
GIT = set("status log show diff add commit fetch pull push branch checkout switch "
          "rebase merge restore reset remote worktree rev-parse ls-files ls-remote".split())


def target(value):
    if any(c in value for c in "$`\\ \n\t"):
        return None
    value = value.replace("://[REDACTED]@","://")
    parts = urlsplit(value if "://" in value else "//" + value)
    host = parts.hostname or ""
    if parts.scheme not in ("", "http", "https") or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    if len(host)>253 or ("." not in host and host != "localhost"):
        return None
    if host.count(".")>1 and not re.fullmatch(r"[0-9.]+",host):
        host = "…." + ".".join(host.split(".")[-2:])
    result = (parts.scheme + "://" if parts.scheme else "") + host
    if parts.port is not None:
        result += ":" + str(parts.port)
    for segment in parts.path.split("/")[1:]:
        if segment and segment not in ROUTES:
            return result + "/…"
        result += "/" + segment
    return result


def operation(body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return ""
    query = data.get("query") if isinstance(data, dict) else None
    if not isinstance(query, str):
        return ""
    match = re.match(r"\s*(?:(query|mutation|subscription)\b[^{]*)?\{\s*(?:\w+\s*:\s*)?([A-Za-z_]\w{0,99})\b(?=\s|[({}])", query)
    return "\nGraphQL · " + (match[1] or "query") + " " + match[2] if match else ""


def curl(args):
    url = method = body = None
    stream = iter(args)
    for arg in stream:
        if arg in ("--silent", "--show-error", "--fail", "--location", "--insecure", "--include"):
            continue
        if re.fullmatch("-[fsSLki]+", arg):
            continue
        if arg in ("-H", "--header", "-u", "--user", "-o", "--output", "--max-time",
                   "-m", "--connect-timeout", "-b", "--cookie", "-A", "--user-agent"):
            next(stream)
        elif arg in ("-d", "--data", "--data-raw", "--data-binary", "--json", "--data-urlencode", "-F", "--form"):
            body = next(stream)
        elif arg in ("--head", "-I", "--get", "-G"):
            method = "HEAD" if arg in ("--head", "-I") else "GET"
        elif arg in ("-X", "--request") or arg.startswith("-X"):
            method = arg[2:] or next(stream)
            if method not in ("GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
                return None
        elif url is None and (arg == "--url" or not arg.startswith("-")):
            url = target(next(stream) if arg == "--url" else arg)
            if not url:
                return None
        else:
            return None
    if not url:
        return None
    method = method or ("POST" if body is not None else "GET")
    local = re.fullmatch(r"(?:https?://)?(?:localhost|127[.]0[.]0[.]1)(?::[0-9]+)?/graphql", url)
    return method + " " + url + (operation(body) if body and local else "")


def describe(cmd):
    try:
        if isinstance(cmd, list):
            if not cmd or not all(isinstance(s, str) for s in cmd):
                return None
            if len(cmd) == 3 and os.path.basename(cmd[0]) in ("bash", "zsh", "sh") and cmd[1] in ("-lc", "-c"):
                cmd = cmd[2]
        if isinstance(cmd, str):
            if len(cmd) > 65536:
                return None
            lexer = shlex.shlex(cmd.strip().partition("\n")[0], posix=True, punctuation_chars="|&;<>")
            lexer.whitespace_split = True
            cmd = []
            for token in lexer:
                if re.fullmatch(r"[|&;<>]+", token):
                    break
                cmd.append(token)
        if not cmd:
            return None
        name = os.path.basename(cmd[0])
        if name == "curl":
            return curl(cmd[1:])
        if name == "git" and len(cmd)>1 and cmd[1] in GIT:
            return "git " + cmd[1]
    except (ValueError, StopIteration):
        return None
    return None
