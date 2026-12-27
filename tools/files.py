"""File tools. They can only touch the folders listed in config/permissions.yaml."""
from pathlib import Path

from core.config import allowed_folders
from tools import tool

MAX_READ_CHARS = 20000


def _safe_path(path_str):
    """Turn what the model gave us into a real path, or raise an error if it's not allowed."""
    folders = allowed_folders()
    if not folders:
        raise PermissionError("No allowed_folders are set in config/permissions.yaml")
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        p = folders[0] / p
    p = p.resolve()
    if p.name.lower().startswith(".env"):
        raise PermissionError("Access to .env files is always blocked.")
    if not any(p == f or f in p.parents for f in folders):
        raise PermissionError(f"{p} is outside the allowed folders.")
    return p


@tool(
    "list_directory",
    "List the files and folders inside a directory. Use '.' for the workspace folder.",
    {"path": {"type": "string", "description": "Directory path, e.g. '.'"}},
)
def list_directory(path):
    p = _safe_path(path)
    if not p.is_dir():
        return f"Error: {p} is not a folder."
    items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
    return "\n".join(f"{i.name}/" if i.is_dir() else i.name for i in items) or "(empty folder)"


@tool(
    "read_file",
    "Read a text file and return its contents.",
    {"path": {"type": "string", "description": "File path, e.g. 'notes.txt'"}},
)
def read_file(path):
    p = _safe_path(path)
    if not p.is_file():
        return f"Error: {p} is not a file."
    text = p.read_text(encoding="utf-8", errors="replace")
    if len(text) > MAX_READ_CHARS:
        return text[:MAX_READ_CHARS] + "\n...[truncated]"
    return text


@tool(
    "write_file",
    "Create or overwrite a text file with the given content.",
    {
        "path": {"type": "string", "description": "File path, e.g. 'notes.txt'"},
        "content": {"type": "string", "description": "The full text to write"},
    },
)
def write_file(path, content):
    p = _safe_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {p}"


@tool(
    "delete_file",
    "Delete a single file (not folders).",
    {"path": {"type": "string", "description": "File path, e.g. 'old.txt'"}},
)
def delete_file(path):
    p = _safe_path(path)
    if not p.is_file():
        return f"Error: {p} is not a file."
    p.unlink()
    return f"Deleted {p}"
