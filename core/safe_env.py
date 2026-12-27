"""The environment handed to programs Jarvis starts (shell commands, skill scripts, VS Code).

Jarvis loads your .env into its own environment, so a program it starts would normally inherit your API
keys and could print or send them. clean_env() returns a copy of the environment WITHOUT:
  - every variable named in your .env file, and
  - anything whose name looks like a secret (API_KEY, SECRET, TOKEN, PASSWORD, CREDENTIAL...).
"""
import os
import re

from dotenv import dotenv_values

from core.config import ROOT

ENV_FILE = ROOT / ".env"
SECRET_NAME_RE = re.compile(r"API_?KEY|SECRET|TOKEN|PASSW(OR)?D|CREDENTIAL|PRIVATE_?KEY", re.IGNORECASE)


def secret_names():
    """Names (upper-case) that must not reach child programs."""
    try:
        from_file = {k.upper() for k in dotenv_values(ENV_FILE) if k}
    except OSError:
        from_file = set()
    return from_file | {k.upper() for k in os.environ if SECRET_NAME_RE.search(k)}


def clean_env():
    hidden = secret_names()
    return {k: v for k, v in os.environ.items() if k.upper() not in hidden}
