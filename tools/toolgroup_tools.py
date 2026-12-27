"""more_tools: lets the model load a group of tools it was not given at first (see core/toolgroups.py)."""
import tools
from core import toolgroups
from tools import tool


@tool(
    "more_tools",
    "Load an extra group of tools you do not have yet (the groups are listed in your instructions). "
    "Call it when the user's request needs a tool you cannot see.",
    {"group": {"type": "string", "description": "The group name, for example email, calendar, web, files, market or vscode"}},
)
def more_tools(group):
    return toolgroups.current.request(group.strip().lower(), list(tools.TOOLS))
