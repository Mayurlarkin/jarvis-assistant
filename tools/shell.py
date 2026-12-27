"""Run PowerShell commands. Always needs the user's confirmation (see config/permissions.yaml).
NOTE: unlike the file tools, a shell command is NOT limited to the allowed folders, so read the
command carefully before you approve it."""
import subprocess

from core.config import allowed_folders
from core.safe_env import clean_env
from tools import tool

TIMEOUT_SECONDS = 60
MAX_OUTPUT_CHARS = 4000


@tool(
    "run_shell",
    "Run a PowerShell command on the user's Windows PC and return its output.",
    {"command": {"type": "string", "description": "The PowerShell command to run"}},
)
def run_shell(command):
    workdir = allowed_folders()[0]
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            cwd=workdir,
            env=clean_env(),  # your API keys are not passed on to the command
        )
    except subprocess.TimeoutExpired:
        return f"Error: the command took longer than {TIMEOUT_SECONDS} seconds and was stopped."
    output = (result.stdout + result.stderr).strip()
    return (output or "(no output)")[:MAX_OUTPUT_CHARS]
