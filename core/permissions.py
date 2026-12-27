"""The permission gate. Every tool call passes through check() before it runs.

Tiers (config/permissions.yaml):  read = automatic, confirm = ask first, blocked = never.
A tool's tier is found like this: an exact name in the file first, then the patterns (like
"filesystem__*") from top to bottom, then the "default" (confirm). So a brand-new tool that
you have not classified always asks.
"""
import fnmatch
import json
import re

from rich.console import Console
from rich.markup import escape
from rich.prompt import Confirm

from core import events
from core.config import load_yaml

console = Console()

# ".env" as a file name: at the start, or after a slash, space, quote or "=" (so "process.env" is fine).
ENV_FILE_RE = re.compile(r"""(?:^|[\\/\s"'=:])\.env(?![A-Za-z0-9_])|google_token""", re.IGNORECASE)  # .env files and the Google sign-in token
PROMPT_VALUE_LIMIT = 2000  # characters of each value shown when asking you; you must see what will really happen
GUARDED_TOOLS = ("run_shell",)  # plus every MCP tool (its name contains "__")


def tier_for(tool_name):
    """'read', 'confirm' or 'blocked' for a tool name."""
    cfg = load_yaml("permissions.yaml")
    rules = cfg.get("tools", {}) or {}
    if tool_name in rules:
        return rules[tool_name]
    for pattern, tier in rules.items():
        if any(ch in pattern for ch in "*?[") and fnmatch.fnmatchcase(tool_name, pattern):
            return tier
    return cfg.get("default", "confirm")


def touches_env_file(tool_name, args):
    """True if an MCP tool or shell command mentions a .env file (or the Google token file) in its arguments.
    (MCP servers know nothing about Jarvis's .env rule, so Jarvis enforces it for them.)"""
    if "__" not in tool_name and tool_name not in GUARDED_TOOLS:
        return False
    try:
        text = json.dumps(args, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(args)
    return bool(ENV_FILE_RE.search(text.replace("\\\\", "\\")))


def _clip(value):
    text = str(value)
    if len(text) <= PROMPT_VALUE_LIMIT:
        return text
    return text[:PROMPT_VALUE_LIMIT] + f"  ...[{len(text) - PROMPT_VALUE_LIMIT} more characters]"


def check(tool_name, args, extra=None):
    """Returns (allowed, how). how is one of: auto, approved, denied, blocked.
    `extra` is optional text shown in the prompt (e.g. the memory that would be deleted)."""
    if touches_env_file(tool_name, args):
        console.print(f"[red]Blocked:[/] {escape(tool_name)} (it mentions a .env file, which is always off limits)")
        return False, "blocked"

    tier = tier_for(tool_name)

    if tier == "blocked":
        console.print(f"[red]Blocked:[/] {escape(tool_name)}")
        return False, "blocked"

    if tier == "read":
        console.print(f"[dim]-> {escape(tool_name)} {escape(str(args)[:200])}[/dim]")
        return True, "auto"

    # Anything else (including "confirm" and typos in the config) asks the user.
    approver = events.get_approver()
    if approver is not None:  # the web page asks with buttons; any failure counts as "no"
        try:
            ok = bool(approver(tool_name, args, extra))
        except Exception:  # noqa: BLE001
            ok = False
        return ok, ("approved" if ok else "denied")
    console.print(f"\n[bold yellow]Jarvis wants to run:[/] {escape(tool_name)}")
    for key, value in args.items():
        console.print(f"  {escape(str(key))}: {escape(_clip(value))}")
    if extra:
        console.print(f"  about: {escape(_clip(extra))}")
    ok = Confirm.ask("Allow?", default=False)
    return ok, ("approved" if ok else "denied")
