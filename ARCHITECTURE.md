# Architecture

| Part | Where | Notes |
|---|---|---|
| Agent loop | `core/agent.py` | Calls the model, runs tools, repeats (bounded steps) |
| Models | `core/brain.py`, `core/router.py`, `core/usage.py` | LiteLLM wrapper, routing, daily budget |
| Permissions | `core/permissions.py`, `config/permissions.yaml` | read / confirm / blocked; unknown tools ask |
| Memory | `memory/` | SQLite plus local embeddings, with never-store rules |
| Skills | `core/skills.py`, `skills/` | Proposals stay inactive until approved |
| Tools | `tools/`, `core/mcp_client.py` | Built-in tools and MCP servers |
| Voice | `voice/` | Runs locally |
| Web interface | `webui/` | Local-only FastAPI server and static page |
| Self-check | `smoke_test.py` | Offline, with stand-ins for the model and external services |
