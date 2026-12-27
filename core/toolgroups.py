"""Which tools are sent to the model.

Sending every tool's description with every request costs tokens, so Jarvis sends the "core" tools plus the
groups a message seems to need (config/toolgroups.yaml). A group stays loaded for the rest of the conversation,
and the model can ask for one it was not given with the more_tools tool."""
import re

from core.config import load_yaml

ALWAYS = ("more_tools",)  # always sent (tiny)


def _matches(keyword, text):
    pattern = re.escape(keyword.lower())
    if keyword[0].isalnum():
        pattern = r"(?<![a-z0-9])" + pattern
    if keyword[-1].isalnum():
        pattern = pattern + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None


def definitions(tool_names):
    """{group: {'about', 'tools', 'keywords'}} for the groups that have at least one registered tool.
    Tools from a connected server that no group claims form a group named after the server."""
    names = list(tool_names)
    cfg = (load_yaml("toolgroups.yaml").get("groups") or {})
    groups, claimed = {}, set()
    for name, spec in cfg.items():
        spec = spec or {}
        members = [t for t in names if t in (spec.get("tools") or []) or (spec.get("prefix") and t.startswith(spec["prefix"]))]
        if members:
            groups[name] = {"about": spec.get("about", ""), "tools": members, "keywords": [str(k) for k in spec.get("keywords") or []]}
            claimed.update(members)
    for t in names:
        if "__" in t and t not in claimed:
            server = t.split("__", 1)[0]
            group = groups.setdefault(server, {"about": f"tools from the {server} server", "tools": [], "keywords": []})
            group["tools"].append(t)
            claimed.add(t)
    return groups


def group_of(tool_name, groups):
    for name, spec in groups.items():
        if tool_name in spec["tools"]:
            return name
    return "core"


class Selection:
    """The tool groups loaded for the current conversation."""

    def __init__(self):
        self.loaded = set()

    def add_from_text(self, text, tool_names):
        """Load the groups the message seems to need. Returns the set of newly loaded groups."""
        lowered = (text or "").lower()
        found = {name for name, spec in definitions(tool_names).items()
                 if any(_matches(k, lowered) for k in spec["keywords"])}
        new = found - self.loaded
        self.loaded |= found
        return new

    def request(self, group, tool_names):
        """The more_tools tool. Returns a message for the model."""
        groups = definitions(tool_names)
        if group not in groups:
            return f"There is no tool group called '{group}'. Groups you can ask for: {', '.join(sorted(groups)) or 'none'}."
        if group in self.loaded:
            return f"The '{group}' tools are already available to you."
        self.loaded.add(group)
        return f"Loaded the '{group}' tools: {', '.join(groups[group]['tools'])}. You can use them now."

    def names(self, tool_names, only=None):
        """The tools to send: core tools + loaded groups (registry order, so the list is stable and cacheable).
        `only` restricts the result to a fixed list (used for the small local model)."""
        names = list(tool_names)
        groups = definitions(names)
        keep = []
        for t in names:
            group = group_of(t, groups)
            if t in ALWAYS or group == "core" or group in self.loaded:
                keep.append(t)
        if only is not None:
            keep = [t for t in keep if t in only]
        return keep


def groups_hint(tool_names):
    """A short list of the groups the model can request, for the system prompt (stable text, sorted)."""
    groups = definitions(tool_names)
    if not groups:
        return ""
    lines = "\n".join(f"  - {name}: {groups[name]['about']}" for name in sorted(groups))
    return ("\n\nTools on demand:\n- You only have some tools at first. Tools for other jobs are in groups; when a request needs "
            "one you do not have, call more_tools with the group name, then use the new tools. Groups:\n" + lines + "\n")


# The Selection of the running conversation (set by the agent) so the more_tools tool can change it.
current = Selection()
