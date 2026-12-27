"""MCP client: connects Jarvis to MCP servers (filesystem, browser, ...) and turns their tools into
ordinary Jarvis tools.

How it fits together
  - config/mcp_servers.yaml lists the servers. Adding a tool = adding an entry there.
  - Each server is a small program Jarvis starts and talks to. Its tools show up as "<server>__<tool>",
    for example "filesystem__edit_file".
  - Every call still goes through the permission gate (core/permissions.py). Tools you have not
    classified in config/permissions.yaml ask for your confirmation.

The MCP library is asynchronous, but the rest of Jarvis is not, so the connections live in a
background thread with its own event loop and `call()` waits for the answer.
"""
import asyncio
import os
import re
import shutil
import threading

from core.config import ROOT, allowed_folders, load_yaml

LOG_DIR = ROOT / "data" / "mcp_logs"
NAME_CLEAN_RE = re.compile(r"[^a-zA-Z0-9_-]")
MAX_RESULT_CHARS = 20000
DEFAULT_STARTUP_SECONDS = 40
DEFAULT_CALL_SECONDS = 90


def tool_name(server, mcp_tool):
    """The name Jarvis (and the model) uses: '<server>__<tool>', limited to 64 safe characters."""
    return NAME_CLEAN_RE.sub("_", f"{server}__{mcp_tool}")[:64]


def expand_args(args):
    """Fill in placeholders in a server's arguments:
    {ROOT} = the jarvis folder, {WORKSPACE} = the first allowed folder,
    {ALLOWED_FOLDERS} (as a whole argument) = every folder from permissions.yaml, one argument each."""
    folders = [str(f) for f in allowed_folders()]
    out = []
    for arg in args or []:
        arg = str(arg)
        if arg == "{ALLOWED_FOLDERS}":
            out.extend(folders)
        else:
            out.append(arg.replace("{ROOT}", str(ROOT)).replace("{WORKSPACE}", folders[0] if folders else str(ROOT)))
    return out


def resolve_command(command):
    """Find the program to run. On Windows this also finds 'npx.cmd' style launchers."""
    return shutil.which(command) or command


def result_to_text(result):
    """Turn an MCP tool result into plain text for the model. Pictures are noted, not sent."""
    parts = []
    for block in getattr(result, "content", None) or []:
        kind = getattr(block, "type", "")
        if kind == "text":
            parts.append(block.text)
        elif kind == "image":
            parts.append("[an image was returned; Jarvis does not pass images to the model yet]")
        elif kind == "resource":
            res = getattr(block, "resource", None)
            parts.append(getattr(res, "text", None) or f"[resource {getattr(res, 'uri', '')}]")
        else:
            parts.append(f"[{kind or 'unknown'} content omitted]")
    text = "\n".join(p for p in parts if p).strip()
    if not text and getattr(result, "structured_content", None):
        text = str(result.structured_content)
    text = text or "(no output)"
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n...[truncated]"
    return f"Error: {text}" if getattr(result, "is_error", False) else text


class ServerState:
    def __init__(self, name, cfg):
        self.name = name
        self.cfg = cfg
        self.status = "starting"  # starting | connected | failed
        self.error = ""
        self.client = None
        self.tool_names = []  # the Jarvis names of this server's tools
        self.skipped = []  # tools left out because of exclude_tools
        self.ready = threading.Event()
        self.stop = None  # asyncio.Event, created inside the loop
        self.future = None


class McpManager:
    def __init__(self):
        self.servers = {}
        self._loop = None
        self._thread = None
        self._call_timeout = DEFAULT_CALL_SECONDS

    # ---------- starting and stopping ----------

    def _ensure_loop(self):
        if self._loop:
            return
        ready = threading.Event()

        def run():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=run, name="mcp-loop", daemon=True)
        self._thread.start()
        ready.wait(5)

    def start(self, config=None):
        """Start every enabled server in config/mcp_servers.yaml (all at once) and register their tools.
        A server that fails is recorded and skipped; it never stops Jarvis from starting."""
        import tools  # imported here to avoid a circular import

        cfg = config if config is not None else load_yaml("mcp_servers.yaml")
        settings = cfg.get("settings", {}) or {}
        startup = float(settings.get("startup_timeout_seconds", DEFAULT_STARTUP_SECONDS))
        self._call_timeout = float(settings.get("call_timeout_seconds", DEFAULT_CALL_SECONDS))

        wanted = {n: c for n, c in (cfg.get("servers") or {}).items() if isinstance(c, dict) and c.get("enabled", True)}
        if not wanted:
            return
        self._ensure_loop()
        for name, scfg in wanted.items():
            if NAME_CLEAN_RE.search(name):
                state = ServerState(name, scfg)
                state.status, state.error = "failed", "server names may only use letters, numbers, - and _"
                self.servers[name] = state
                continue
            state = ServerState(name, scfg)
            self.servers[name] = state
            state.future = asyncio.run_coroutine_threadsafe(self._serve(state, startup), self._loop)

        for state in self.servers.values():
            if state.status == "starting":
                state.ready.wait(startup + 5)
            if state.status == "starting":  # never answered
                state.status, state.error = "failed", f"no answer after {startup:.0f} seconds"
                if state.future:
                    state.future.cancel()
            if state.status == "connected":
                self._register(state, tools)

    def _register(self, state, tools):
        for entry in state.pending_tools:
            tools.register(
                entry["jarvis_name"], entry["description"], entry["schema"],
                self._make_caller(state, entry["mcp_name"]),
            )
            state.tool_names.append(entry["jarvis_name"])
        del state.pending_tools

    def stop_all(self):
        if not self._loop:
            return
        import tools

        for state in self.servers.values():
            tools.unregister_prefix(f"{state.name}__")
            if state.stop is not None:
                self._loop.call_soon_threadsafe(state.stop.set)
        for state in self.servers.values():
            if state.future:
                try:
                    state.future.result(timeout=6)
                except BaseException:  # noqa: BLE001 - shutting down; nothing useful to do with an error
                    pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._loop = None

    # ---------- one server ----------

    async def _serve(self, state, startup):
        """Runs for the whole session: connect, list the tools, then wait until told to stop."""
        from mcp import Client, StdioServerParameters
        from mcp.client.stdio import stdio_client

        log = None
        try:
            cfg = state.cfg
            command = resolve_command(str(cfg.get("command", "")))
            if not cfg.get("command"):
                raise ValueError("no 'command' in the config entry")
            args = expand_args(cfg.get("args"))
            for a in args:
                if a.endswith((".js", ".mjs", ".cjs")) and not os.path.isfile(a):
                    raise FileNotFoundError(
                        f"{a} is missing. Open a terminal in the mcp-servers folder and run: npm ci --ignore-scripts"
                    )
            env = {str(k): str(v) for k, v in (cfg.get("env") or {}).items()}
            for var in cfg.get("pass_env") or []:  # only these names are copied from your environment
                if var in os.environ:
                    env[var] = os.environ[var]
            params = StdioServerParameters(command=command, args=args, env=env or None, cwd=str(ROOT))

            LOG_DIR.mkdir(parents=True, exist_ok=True)
            log = open(LOG_DIR / f"{state.name}.log", "a", encoding="utf-8", errors="replace")  # noqa: SIM115
            state.stop = asyncio.Event()

            async with Client(stdio_client(params, errlog=log)) as client:
                listed = []
                cursor = None
                for _ in range(20):  # follow "next page" links, with a sane limit
                    page = await asyncio.wait_for(client.list_tools(cursor=cursor), timeout=startup)
                    listed.extend(page.tools)
                    cursor = getattr(page, "next_cursor", None)
                    if not cursor:
                        break

                excluded = set(cfg.get("exclude_tools") or [])
                state.pending_tools, state.skipped = [], []
                for t in listed:
                    if t.name in excluded:
                        state.skipped.append(t.name)
                        continue
                    schema = dict(t.input_schema or {"type": "object", "properties": {}})
                    schema.pop("$schema", None)
                    schema.setdefault("type", "object")
                    schema.setdefault("properties", {})
                    description = (t.description or t.title or t.name).strip()
                    state.pending_tools.append({
                        "jarvis_name": tool_name(state.name, t.name), "mcp_name": t.name,
                        "description": f"[{state.name}] {description}", "schema": schema,
                    })
                state.client = client
                state.status = "connected"
                state.ready.set()
                await state.stop.wait()
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001 - one broken server must not affect the others
            if state.status != "connected" or state.stop is None or not state.stop.is_set():
                state.status = "failed"
                state.error = _short_error(e)
        finally:
            state.client = None
            if state.status == "connected":
                state.status = "stopped"
            state.ready.set()
            if log:
                log.close()

    # ---------- calling a tool ----------

    def _make_caller(self, state, mcp_name):
        def call(**args):
            return self.call(state.name, mcp_name, args)

        return call

    def call(self, server, mcp_name, args):
        state = self.servers.get(server)
        if not state or state.status != "connected" or state.client is None or not self._loop:
            return f"Error: the '{server}' server is not running (see /mcp)."
        future = asyncio.run_coroutine_threadsafe(state.client.call_tool(mcp_name, args or {}), self._loop)
        try:
            result = future.result(timeout=self._call_timeout)
        except KeyboardInterrupt:
            future.cancel()
            raise
        except TimeoutError:
            future.cancel()
            return f"Error: '{mcp_name}' did not finish within {self._call_timeout:.0f} seconds and was cancelled."
        except Exception as e:  # noqa: BLE001 - report to the model, keep Jarvis running
            state.status, state.error = "failed", _short_error(e)
            return f"Error: the '{server}' server stopped responding ({state.error}). See /mcp."
        return result_to_text(result)

    # ---------- for /mcp ----------

    def summary(self):
        """[(name, status, number_of_tools, detail)] for display."""
        rows = []
        for name, s in self.servers.items():
            detail = s.error if s.status == "failed" else (f"left out: {', '.join(s.skipped)}" if s.skipped else "")
            rows.append((name, s.status, len(s.tool_names), detail))
        return rows


def _short_error(e):
    if isinstance(e, BaseExceptionGroup):
        e = e.exceptions[0] if e.exceptions else e
    text = f"{type(e).__name__}: {e}".strip()
    return text[:300]


manager = McpManager()
