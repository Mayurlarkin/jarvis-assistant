"""Shared helpers: find the project folder, load .env, read the YAML config files."""
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")  # puts ANTHROPIC_API_KEY etc. into the environment


def load_yaml(filename):
    """Read a file from the config/ folder. Read fresh every time, so edits apply immediately."""
    with open(ROOT / "config" / filename, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def allowed_folders():
    """The folders Jarvis's file tools may use (from permissions.yaml). Created if missing."""
    folders = []
    for entry in load_yaml("permissions.yaml").get("allowed_folders", []):
        p = Path(entry).expanduser()
        if not p.is_absolute():
            p = ROOT / p
        p = p.resolve()
        p.mkdir(parents=True, exist_ok=True)
        folders.append(p)
    return folders
