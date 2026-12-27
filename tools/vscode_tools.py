"""VS Code tools: open a file (optionally at a line), a folder, or a side-by-side diff in VS Code.
Opening only shows things to YOU. It does not give Jarvis the contents. Always asks first."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from core.config import allowed_folders, load_yaml
from core.safe_env import clean_env
from tools import tool


def _settings():
    return load_yaml("vscode.yaml")


def _roots():
    roots = list(allowed_folders())
    for entry in _settings().get("extra_folders") or []:
        roots.append(Path(str(entry)).expanduser().resolve())
    return roots


def _check_path(path_str):
    """A real, existing path inside an allowed folder (never a .env or Google token file)."""
    if not (path_str or "").strip():
        raise ValueError("no path given")
    p = Path(path_str.strip()).expanduser()
    if not p.is_absolute():
        p = allowed_folders()[0] / p
    p = p.resolve()
    if any(part.lower().startswith(".env") or "google_token" in part.lower() for part in p.parts):
        raise ValueError("Opening .env files and the Google sign-in token is always blocked.")
    if not any(p == r or r in p.parents for r in _roots()):
        raise ValueError(f"{p} is outside the folders Jarvis may open (see config/vscode.yaml).")
    if not p.exists():
        raise ValueError(f"{p} does not exist.")
    return p


def find_vscode():
    """The VS Code program to start, or None. On Windows we start Code.exe directly (not code.cmd), so no
    command shell is involved and odd characters in a path cannot run extra commands."""
    configured = (_settings().get("executable") or "").strip()
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which("code")
    if found and sys.platform == "win32":
        exe = Path(found).resolve().parent.parent / "Code.exe"  # ...\Microsoft VS Code\bin\code.cmd -> ...\Code.exe
        if exe.is_file():
            return str(exe)
    elif found:
        return found
    if sys.platform == "win32":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                for sub in ("Programs/Microsoft VS Code/Code.exe", "Microsoft VS Code/Code.exe"):
                    exe = Path(base) / sub
                    if exe.is_file():
                        return str(exe)
    return None


def _launch(args):
    exe = find_vscode()
    if not exe:
        return "Error: VS Code was not found. Put the full path to Code.exe in config/vscode.yaml (executable:)."
    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": clean_env()}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([exe, *args], **kwargs)  # noqa: S603 - fixed program, no shell, validated paths
    return None


def _preview_open(args):
    p = _check_path(args.get("path"))
    kind = "folder (new window)" if p.is_dir() else "file"
    line = (args.get("line") or "").strip()
    return f"open {kind} in VS Code: {p}" + (f" at line {line}" if line and p.is_file() else "")


@tool(
    "open_in_vscode",
    "Open a file or folder in VS Code on the user's PC so THEY can look at it. This does not let you read it; use "
    "read_file for that. The user must approve. Use an empty string for line if there is none.",
    {
        "path": {"type": "string", "description": "File or folder path (relative paths are inside the workspace)"},
        "line": {"type": "string", "description": "Line number to jump to (files only), or an empty string"},
    },
    preview=_preview_open,
)
def open_in_vscode(path, line=""):
    try:
        p = _check_path(path)
        line = (line or "").strip()
        if p.is_dir():
            args = ["--new-window", str(p)]
        elif line:
            if not line.isdigit() or not 1 <= int(line) <= 1_000_000:
                raise ValueError("line must be a whole number")
            args = ["--reuse-window", "--goto", f"{p}:{int(line)}"]
        else:
            args = ["--reuse-window", str(p)]
    except ValueError as e:
        return f"Error: {e}"
    return _launch(args) or f"Opened {p} in VS Code."


def _preview_diff(args):
    return f"show a side-by-side comparison in VS Code:\n  left:  {_check_path(args.get('left'))}\n  right: {_check_path(args.get('right'))}"


@tool(
    "vscode_diff",
    "Open VS Code's side-by-side comparison of two files so the user can see the differences. The user must approve.",
    {
        "left": {"type": "string", "description": "First file (e.g. the old version)"},
        "right": {"type": "string", "description": "Second file (e.g. the new version)"},
    },
    preview=_preview_diff,
)
def vscode_diff(left, right):
    try:
        a, b = _check_path(left), _check_path(right)
        if not (a.is_file() and b.is_file()):
            raise ValueError("both paths must be files")
    except ValueError as e:
        return f"Error: {e}"
    return _launch(["--diff", str(a), str(b)]) or f"Opened a comparison of {a.name} and {b.name} in VS Code."
