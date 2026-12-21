"""Offline-only redaction of command text. Never execute or log a command."""
import re
import shlex
from pathlib import PurePath

from detect_secrets.core import scan
from detect_secrets.settings import default_settings, get_plugins

MASK = "[REDACTED]"
VALUE = r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|(?:\\.|[^\s;&|'"\\])+)"""
NAME = r"(?:[\w.-]{0,80}(?:password|passwd|secret|token|api[-_]?key|access[-_]?key|private[-_]?key|credential)|pwd|key|authorization|cookie)"
ASSIGN = re.compile(r"""(?i)(\b""" + NAME + r"""['"]?\s*[:=]\s*)""" + VALUE)
# Shell words may concatenate quoted and escaped fragments, as in shlex.quote.
WORD = r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|\\.|[^\s;&|'"\\])+"""
ESCAPED = re.compile(r'(\\"' + NAME + r'\\"\s*:\s*\\").*?(?:\\"|$)',re.I|re.S)
FLAG = re.compile(r"""(?i)((?<!\S)--(?:user|proxy-user|cookie|oauth2-bearer|""" + NAME + r""")(?:=|\s+))""" + WORD)
SHORT = re.compile(r"((?<!\S)-[fsSkLiIvq]*[ubU]\s*)" + WORD)
HEADER = re.compile(r"""(?i)(\b(?:[\w-]*(?:authorization|token|api-key|secret|x-auth)|cookie|set-cookie)\s*:\s*)[^'"\r\n]+""")
KEY = re.compile(r"-----BEGIN [^-\n]*PRIVATE KEY-----.*?(?:-----END [^-\n]*PRIVATE KEY-----|$)",re.S)


def shell_text(command):
    if isinstance(command,str):
        return command
    if not isinstance(command,list) or not all(isinstance(s,str) for s in command):
        return None
    if (len(command)==3 and PurePath(command[0]).name in ("sh","bash","zsh")
            and command[1] in ("-c","-lc")):
        return command[2]
    # Quote a sensitive assignment's value separately. Quoting the entire
    # option would put the end of a multiword password outside the match.
    args = []
    for arg in command:
        key, sep, _ = arg.partition("=")
        if sep and re.fullmatch(r"(?:--)?"+NAME,key,re.I):
            args.append(key+"="+MASK)
        else:
            args.append(shlex.quote(arg))
    return " ".join(args)


def mask_line(line, entropy):
    # scan_line uses eager entropy matching, including low-entropy candidates.
    # Apply each configured detector's actual threshold before replacement.
    found = set()
    for hit in scan.scan_line(line):
        value = hit.secret_value
        if not value or value == MASK:
            continue
        plugin = entropy.get(hit.type)
        if plugin and (len(value)<16 or plugin.calculate_shannon_entropy(value)<=plugin.entropy_limit):
            continue
        found.add(value)
    for value in sorted(found,key=len,reverse=True):
        line = line.replace(value,MASK)
    return line


def masked_command(command):
    try:
        text = shell_text(command)
        if not text:
            return None
        text = KEY.sub(MASK,text)
        text = ESCAPED.sub(lambda match: match[1]+MASK+r'\"',text)
        text = re.sub(r"(?i)(\b[a-z][a-z0-9+.-]{0,30}://)[^/\s@]+@",r"\1"+MASK+"@",text)
        text = re.sub(r"""(?i)(/(?:hooks|webhooks|services)/)[^\s?'"]+""",r"\1"+MASK,text)
        text = HEADER.sub(r"\1"+MASK,text)
        text = re.sub(r"""(?i)(\b(?:bearer|basic)\s+)[^\s'"]+""",r"\1"+MASK,text)
        if re.search(r"(?:^|[\s/])curl(?:\s|$)", text):
            text = SHORT.sub(r"\1"+MASK,text)
        for pattern in (ASSIGN,FLAG):
            text = pattern.sub(r"\1"+MASK,text)
        text = re.sub(r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[a-z0-9_-]{10,}",MASK,text)
        with default_settings() as settings:
            settings.disable_filters(
                "detect_secrets.filters.common.is_ignored_due_to_verification_policies",
                "detect_secrets.filters.allowlist.is_line_allowlisted",
            )
            entropy = {p.secret_type:p for p in get_plugins() if hasattr(p,"entropy_limit")}
            return "\n".join(mask_line(line,entropy) for line in text.split("\n"))
    except Exception:
        # Source errors can contain the raw command. Omit it and never log the exception.
        return None
