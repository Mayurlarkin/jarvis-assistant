"""Tool registry. To add a tool: write a function in tools/ and put @tool(...) above it."""

TOOLS = {}  # name -> {"func": ..., "schema": ..., "preview": ...}


def register(name, description, parameters_schema, func, preview=None):
    """Add a tool from a ready-made JSON schema (used for MCP tools, whose schemas come from the server).
    parameters_schema = a full JSON-schema object: {"type": "object", "properties": {...}, "required": [...]}"""
    TOOLS[name] = {
        "func": func,
        "preview": preview,
        "schema": {
            "type": "function",
            "function": {"name": name, "description": description, "parameters": parameters_schema},
        },
    }


def unregister_prefix(prefix):
    """Remove every tool whose name starts with `prefix` (used when an MCP server goes away)."""
    for name in [n for n in TOOLS if n.startswith(prefix)]:
        del TOOLS[name]


def tool(name, description, parameters, preview=None):
    """Register a function as a tool the agent can call.
    parameters = {"param_name": {"type": "string", "description": "..."}}  (all are required)
    preview    = optional function(args) -> text shown in the confirmation prompt."""

    def decorator(func):
        schema = {"type": "object", "properties": parameters}
        if parameters:
            schema["required"] = list(parameters)
        register(name, description, schema, func, preview)
        return func

    return decorator


def get_schemas(only=None):
    """The tool schemas to send to the model (all of them, or only the named tools)."""
    return [t["schema"] for name, t in TOOLS.items() if only is None or name in only]


def get_preview(name, args):
    """Extra text for the confirmation prompt, or None."""
    entry = TOOLS.get(name)
    if not entry or not entry.get("preview"):
        return None
    try:
        return entry["preview"](args)
    except Exception:  # noqa: BLE001 - a preview must never break the prompt
        return None


def run_tool(name, args):
    if name not in TOOLS:
        return f"Error: unknown tool '{name}'"
    try:
        return TOOLS[name]["func"](**args)
    except Exception as e:  # noqa: BLE001 - report any problem back to the model
        return f"Error: {e}"


# Importing these files registers their tools (must stay at the bottom).
from tools import files, google_tools, market_tools, memory_tools, shell, skill_tools, system, toolgroup_tools, vscode_tools  # noqa: E402,F401
