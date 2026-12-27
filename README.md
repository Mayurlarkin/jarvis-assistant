# Jarvis

A personal AI assistant that runs on your own PC. It plans, uses tools, remembers, and talks.

![Jarvis web interface](docs/jarvis-hud.png)

## Features

- **Agent loop** written from scratch in Python, with a swappable model through LiteLLM (Claude, or a free local model through Ollama)
- **Cost control:** model routing, a daily spending limit and a usage meter
- **Long-term memory** in local SQLite with meaning-based search, which you can view, edit and delete
- **Skills** as `SKILL.md` folders: Jarvis can propose new ones, and you approve them
- **Tools:** files, shell, browser (MCP), Gmail, Calendar, VS Code and market data
- **Voice:** local speech-to-text (faster-whisper) and text-to-speech (Kokoro)
- **Web interface:** FastAPI, WebSocket and plain HTML/CSS/JavaScript

## Safety design

- Reading is automatic. Sending, deleting and shell commands ask first, and actions are logged.
- Web pages, emails and files are treated as data, not instructions.
- Memory refuses to store passwords, API keys, card numbers and ID numbers.
- Secrets live only in `.env`. The web page listens only on this PC and needs a per-session token.

These reduce risk but do not remove it. Skill scripts and MCP servers run with your user's rights.

## Set up (Windows, PowerShell)

Needs Python 3.12 and Node.js.

```powershell
git clone <this repository> C:\Dev\jarvis
cd C:\Dev\jarvis
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd mcp-servers; npm ci --ignore-scripts; cd ..
copy .env.example .env      # add your own keys
python smoke_test.py        # offline self-check, needs no keys
python main.py              # terminal chat   (or: python ui.py  for the web page)
```

More: [Architecture](ARCHITECTURE.md), [Google setup](GOOGLE_SETUP.md), [local model setup](OLLAMA_SETUP.md).

## How it was built

Built in phases with AI assistance (Claude).
