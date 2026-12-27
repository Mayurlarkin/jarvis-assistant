"""The Jarvis web server. It only listens on this computer (127.0.0.1).

How it fits together
  * One browser page (webui/static/) talks to this server over a WebSocket (/ws) for the live things:
    chat, "which tool is running", "Allow this action?" buttons, the orb's state and loudness.
  * The memory panel uses small web calls (/api/memories).
  * Jarvis's brain (core/agent.py) is blocking code, so it runs in ONE background thread (the "agent
    worker"). Memory panel calls run in a second thread with their own database connection.

Safety
  * Every request must come from this computer's own address, with a matching Host header
    (this stops "DNS rebinding" tricks) and, if a browser sends an Origin, the page's own Origin.
  * A secret token is created on every start. The page gets it in the address (after the # sign, which
    is never sent over the network) and must show it before it can do anything.
  * The page never builds HTML out of text from Jarvis, so a web page or email cannot run code in it.
"""
import asyncio
import json
import queue
import secrets
import threading
import time
import uuid
from concurrent.futures import Future
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from rich.console import Console

from core import events, permissions, usage
from core.config import load_yaml
from memory.store import TYPES, MemoryStore

STATIC = Path(__file__).resolve().parent / "static"
console = Console()
MAX_TRANSCRIPT = 200
MAX_FEED = 40
NO_BROWSER_GRACE_SECONDS = 30  # an unanswered question is denied if the page has been closed this long
PAGES = {"/": "index.html", "/hud.css": "hud.css", "/hud.js": "hud.js", "/favicon.svg": "favicon.svg"}
TOOL_ARG_LIMIT = 300
TOOL_RESULT_LIMIT = 400


def short(value, limit):
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


class Worker:
    """One background thread that runs jobs one after another (so a database connection or the agent is only
    ever touched by a single thread). It is a daemon thread: closing Jarvis never waits for it."""

    def __init__(self, name):
        self.jobs = queue.Queue()
        threading.Thread(target=self._run, name=name, daemon=True).start()

    def submit(self, function, *args):
        future = Future()
        self.jobs.put((future, function, args))
        return future

    def _run(self):
        while True:
            item = self.jobs.get()
            if item is None:
                return
            future, function, args = item
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(function(*args))
            except BaseException as e:  # noqa: BLE001 - handed to whoever is waiting for the result
                future.set_exception(e)

    def shutdown(self):
        self.jobs.put(None)


class MemoryIn(BaseModel):
    type: str = Field(max_length=20)
    content: str = Field(min_length=1, max_length=1000)


class MemoryEdit(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


class JarvisWeb:
    """Everything the server needs, in one place (so tests can build one with a fake brain)."""

    def __init__(self, agent_factory=None, voice=None, mcp_manager=None, port=8765, token=None):
        cfg = load_yaml("ui.yaml")
        self.port = int(port or cfg.get("port", 8765))
        self.token = token or secrets.token_urlsafe(24)
        self.approval_timeout = float(cfg.get("approval_timeout_seconds", 300))
        self.max_chars = int(cfg.get("max_message_chars", 8000))
        self.agent_factory = agent_factory
        self.voice = voice
        self.mcp = mcp_manager

        self.agent = None
        self.ui_store = None
        self.ready = False
        self.boot_note = "Starting..."
        self.state = "idle"
        self.transcript = []
        self.feed = []  # recent tool activity, so a page reload can show it again
        self.approvals = {}
        self.clients = set()
        self.no_client_since = time.time()

        self.loop = None
        self.outbox = None
        self.turn_lock = threading.Lock()
        self.worker = Worker("jarvis-agent")
        self.memory_worker = Worker("jarvis-memory")
        self.allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.allowed_origins = {f"http://{h}" for h in self.allowed_hosts}

    # ---------- sending to the page ----------

    def broadcast(self, message):
        """Queue a message for every open page. Safe to call from any thread."""
        if self.loop is not None and self.outbox is not None:
            self.loop.call_soon_threadsafe(self.outbox.put_nowait, message)

    async def pump(self):
        while True:
            message = await self.outbox.get()
            text = json.dumps(message, ensure_ascii=False)
            for ws in list(self.clients):
                try:
                    await ws.send_text(text)
                except Exception:  # noqa: BLE001 - that page went away
                    self.clients.discard(ws)
                    if not self.clients:
                        self.no_client_since = time.time()

    def set_state(self, state):
        self.state = state
        self.broadcast({"type": "state", "state": state})

    def say(self, role, text, voice=False, meta=None):
        entry = {"role": role, "text": text, "voice": voice, "meta": meta or ""}
        self.transcript.append(entry)
        del self.transcript[:-MAX_TRANSCRIPT]
        self.broadcast({"type": "message", **entry})

    def info(self, text, level="info"):
        self.broadcast({"type": "info", "level": level, "text": text})

    # ---------- starting up (runs in the agent worker) ----------

    def boot(self):
        try:
            self.agent = self.agent_factory()
            self.boot_note = "Loading memory..."
            self.broadcast({"type": "boot", "text": self.boot_note})
            try:
                self.agent.store.warm_up()
            except Exception as e:  # noqa: BLE001 - keyword search still works
                console.print(f"[yellow]Memory search model could not load: {e}[/yellow]")
            store = self.agent.store
            self.ui_store = self.memory_worker.submit(
                lambda: MemoryStore(store.db_path, store.embedder, store.min_score, store.duplicate_score)
            ).result()
            if self.mcp is not None:
                self.boot_note = "Connecting tools..."
                self.broadcast({"type": "boot", "text": self.boot_note})
                try:
                    self.mcp.start()
                except Exception as e:  # noqa: BLE001 - tools are optional
                    console.print(f"[yellow]Connected tools could not start: {e}[/yellow]")
            events.add_listener(self.on_event)
            events.set_approver(self.ask_permission)
            self.ready = True
            self.broadcast({"type": "ready"})
        except Exception as e:  # noqa: BLE001
            self.boot_note = f"Jarvis could not start: {e}"
            console.print(f"[red]{self.boot_note}[/red]")
            self.broadcast({"type": "boot", "text": self.boot_note, "failed": True})

    def shutdown(self):
        events.set_approver(None)
        events.remove_listener(self.on_event)
        for record in list(self.approvals.values()):
            record["event"].set()
        if self.voice is not None:
            try:
                self.voice.stop_speaking()
                self.voice.cancel_listening()
            except Exception:  # noqa: BLE001
                pass
        if self.mcp is not None:
            try:
                self.mcp.stop_all()
            except Exception:  # noqa: BLE001
                pass
        self.worker.shutdown()
        self.memory_worker.shutdown()

    # ---------- what the agent is doing ----------

    def on_event(self, kind, data):
        """Called (from the agent worker) for tool activity and thinking notes."""
        if kind == "note":
            self.broadcast({"type": "note", "text": data["text"]})
        elif kind == "notice":
            self.info(data["text"], "warn")
        elif kind == "tool":
            entry = {
                "type": "tool", "id": data["id"], "name": data["name"], "phase": data["phase"],
                "tier": data.get("tier"), "how": data.get("how"),
                "args": {str(k): short(v, TOOL_ARG_LIMIT) for k, v in (data.get("args") or {}).items()},
                "result": short(data.get("result", ""), TOOL_RESULT_LIMIT) if data["phase"] == "end" else "",
                "time": time.strftime("%H:%M:%S"),
            }
            self.feed = [e for e in self.feed if e["id"] != entry["id"]] + [entry]
            del self.feed[:-MAX_FEED]
            self.broadcast(entry)

    def ask_permission(self, tool, args, extra):
        """Called from the agent worker. Shows Allow / Deny buttons and waits. Returns True only for Allow."""
        if not self.clients:
            return False  # nobody is looking, so nothing is allowed
        approval_id = uuid.uuid4().hex[:10]
        message = {
            "type": "approval", "id": approval_id, "tool": tool, "tier": permissions.tier_for(tool),
            "args": {str(k): permissions._clip(v) for k, v in (args or {}).items()},
            "about": permissions._clip(extra) if extra else "",
        }
        record = {"event": threading.Event(), "allow": False, "message": message}
        self.approvals[approval_id] = record
        self.broadcast(message)
        deadline = time.time() + self.approval_timeout
        reason = "timeout"
        while time.time() < deadline:
            if record["event"].wait(1.0):
                reason = "answered"
                break
            if not self.clients and time.time() - self.no_client_since > NO_BROWSER_GRACE_SECONDS:
                reason = "page closed"
                break
        allowed = bool(record["allow"]) and reason == "answered"
        self.approvals.pop(approval_id, None)
        self.broadcast({"type": "approval_done", "id": approval_id, "allowed": allowed, "reason": reason})
        return allowed

    def answer_approval(self, approval_id, allow):
        record = self.approvals.get(approval_id)
        if record:
            record["allow"] = bool(allow)
            record["event"].set()

    # ---------- turns: typing or talking ----------

    def speaking_wanted(self, spoke):
        return self.voice is not None and self.voice.enabled() and self.voice.should_speak(spoke)

    def start_typed(self, text):
        text = (text or "").strip()
        if not text:
            return
        if len(text) > self.max_chars:
            return self.info(f"That message is too long (the limit is {self.max_chars} characters).", "warn")
        if text.startswith("/"):
            return self.info("Slash commands work in the terminal version (python main.py). Here, use the buttons and panels.", "warn")
        if not self.begin_turn():
            return
        self.say("user", text)
        self.worker.submit(self.run_turn, text, False, False)

    def start_listening(self):
        if self.voice is None or not self.voice.enabled():
            return self.info("Voice is turned off in config/voice.yaml.", "warn")
        missing = self.voice.missing_packages()
        if missing:
            return self.info(f"Voice needs: {', '.join(missing)}. Run: pip install -r requirements.txt", "warn")
        if not self.begin_turn():
            return
        self.worker.submit(self.run_turn, None, True, True)

    def begin_turn(self):
        if not self.ready:
            self.info("Jarvis is still starting up. " + self.boot_note, "warn")
            return False
        if not self.turn_lock.acquire(blocking=False):
            self.info("Jarvis is busy with the last request. Wait for it to finish.", "warn")
            return False
        return True

    def run_turn(self, text, spoke, listen_first):
        """Runs in the agent worker. Holds turn_lock until the reply has been shown (and spoken)."""
        try:
            if listen_first:
                self.set_state("listening")
                if self.voice.listener._model is None:
                    self.info("Loading speech recognition. The first time this downloads about 0.5 GB; progress shows in the terminal window.")
                heard, message = self.voice.listen(
                    console, on_level=lambda level: self.broadcast({"type": "level", "v": round(level, 4)}))
                self.broadcast({"type": "level", "v": 0})
                if not heard:
                    if message:
                        self.info(message, "warn")
                    return
                if message:
                    self.info(message)
                text = heard
                self.say("user", text, voice=True)
            self.set_state("thinking")
            speak = self.speaking_wanted(spoke)
            reply = self.agent.ask(text, voice_reply=speak)
            turn = self.agent.last_turn
            reason = turn.get("reason", "")
            meta = turn.get("summary", "") + (" | brain pinned by you (set Brain to auto to let Jarvis choose)" if reason == "pinned" else f" | chosen: {reason}" if reason else "")
            self.say("assistant", reply, meta=meta)
            self.broadcast({"type": "usage", **self.usage_info()})
            self.broadcast({"type": "memory_changed"})
            if speak:
                self.set_state("speaking")
                if self.voice.speaker._kokoro is None:
                    self.info("Loading the voice. The first time this downloads about 350 MB; progress shows in the terminal window.")
                message = self.voice.speak(
                    reply, console,
                    on_audio=lambda levels, step: self.broadcast({"type": "envelope", "levels": levels, "step": step}))
                if message and message != "Stopped.":
                    self.info(message, "warn")
        except Exception as e:  # noqa: BLE001 - show the problem, keep running
            self.info(f"Error: {e}", "error")
        finally:
            self.broadcast({"type": "level", "v": 0})
            self.set_state("idle")
            self.turn_lock.release()

    def stop(self):
        if self.voice is not None:
            self.voice.stop_speaking()
            self.voice.cancel_listening()

    # ---------- the page's first message ----------

    def usage_info(self):
        info = usage.status()
        return {"spent": info["spent"], "limit": info["limit"], "fraction": info["fraction"], "level": info["level"],
                "calls": info["calls"], "tokens_in": info["input"] + info["cache_read"] + info["cache_write"],
                "cache_read": info["cache_read"], "tokens_out": info["output"]}

    def set_budget(self, value):
        try:
            usage.set_daily_limit(value)
        except (TypeError, ValueError) as e:
            return self.info(f"That limit was not accepted ({e}).", "warn")
        self.broadcast({"type": "usage", **self.usage_info()})

    def memory_summary(self):
        status = self.ui_store.status()
        return {"count": status["memories"], "semantic": status["semantic"]}

    async def hello(self):
        message = {
            "type": "hello", "ready": self.ready, "boot": self.boot_note, "state": self.state,
            "transcript": self.transcript, "feed": self.feed,
            "approvals": [r["message"] for r in self.approvals.values()],
            "types": list(TYPES),
        }
        if self.ready:
            message["memory"] = await asyncio.wrap_future(self.memory_worker.submit(self.memory_summary))
            message["models"] = self.agent.brain.choices()
            message["model"] = self.agent.brain.active
            message["servers"] = [
                {"name": n, "status": s, "tools": c, "detail": d} for n, s, c, d in (self.mcp.summary() if self.mcp else [])]
            import tools as tool_registry
            message["tools_total"] = len(tool_registry.TOOLS)
            message["usage"] = self.usage_info()
            message["local"] = await asyncio.to_thread(self.local_state)
        message["voice"] = self.voice_status()
        return message

    def local_state(self):
        for name in self.agent.brain.models:
            if self.agent.brain.is_local(name):
                ready, detail = self.agent.brain.local_status(name)
                return {"name": name, "ready": ready, "detail": detail}
        return None

    def voice_status(self):
        if self.voice is None:
            return {"available": False, "mode": "off", "problem": "voice is not set up"}
        missing = self.voice.missing_packages()
        mode = self.voice.speak_mode()
        return {
            "available": self.voice.enabled() and not missing,
            "mode": {"always": "on", "never": "off"}.get(mode, "auto"),
            "problem": ("voice is turned off in config/voice.yaml" if not self.voice.enabled()
                        else f"missing: {', '.join(missing)}" if missing else ""),
        }

    # ---------- the page's messages ----------

    async def handle(self, message):
        kind = message.get("type")
        if kind == "hello":
            return await self.hello()
        if kind == "chat":
            self.start_typed(str(message.get("text", "")))
        elif kind == "listen":
            self.start_listening()
        elif kind == "stop":
            self.stop()
        elif kind == "approval":
            self.answer_approval(str(message.get("id", "")), message.get("allow") is True)
        elif kind == "budget" and self.ready:
            self.set_budget(message.get("limit"))
        elif kind == "voice_mode" and self.voice is not None:
            self.voice.set_mode(str(message.get("mode", "")))
            self.broadcast({"type": "voice", **self.voice_status()})
        elif kind == "model" and self.ready:
            try:
                self.agent.brain.switch(str(message.get("name", "")))
                self.broadcast({"type": "model", "name": self.agent.brain.active})
            except ValueError as e:
                self.info(str(e), "warn")
        elif kind == "reset" and self.ready:
            if self.turn_lock.acquire(blocking=False):
                try:
                    self.agent.reset()
                    self.transcript.clear()
                    self.broadcast({"type": "reset"})
                finally:
                    self.turn_lock.release()
            else:
                self.info("Wait for the current request to finish before clearing the conversation.", "warn")

    # ---------- the memory panel ----------

    async def on_memory(self, function, *args):
        if not self.ready or self.ui_store is None:
            raise HTTPException(503, "Jarvis is still starting")
        return await asyncio.wrap_future(self.memory_worker.submit(function, *args))


def create_app(web):
    """Builds the web application around a JarvisWeb object."""

    @asynccontextmanager
    async def lifespan(_app):
        web.loop = asyncio.get_running_loop()
        web.outbox = asyncio.Queue()
        pump = asyncio.create_task(web.pump())
        web.worker.submit(web.boot)
        yield
        pump.cancel()
        web.shutdown()

    app = FastAPI(title="Jarvis", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def host_ok(host_header):
        return (host_header or "").lower() in web.allowed_hosts

    def origin_ok(origin):
        return origin is None or origin in web.allowed_origins

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not host_ok(request.headers.get("host")):
            return PlainTextResponse("Not allowed", status_code=403)
        if request.url.path.startswith("/api/"):
            if not origin_ok(request.headers.get("origin")):
                return PlainTextResponse("Not allowed", status_code=403)
            if not secrets.compare_digest(request.headers.get("x-jarvis-token", ""), web.token):
                return PlainTextResponse("Missing or wrong token", status_code=401)
        response = await call_next(request)
        port = web.port
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def page(name):
        async def serve():
            return FileResponse(STATIC / name)

        return serve

    for route, filename in PAGES.items():
        app.add_api_route(route, page(filename), methods=["GET"], include_in_schema=False)

    # ----- memory -----

    @app.get("/api/memories")
    async def list_memories(type: str = "", q: str = ""):
        kind = type if type in TYPES else None
        if q.strip():
            hits = await web.on_memory(lambda: web.ui_store.search(q.strip()[:200], k=50, kinds=(kind,) if kind else None))
            items = [dict(m, score=round(score, 2)) for score, m in hits]
        else:
            items = await web.on_memory(web.ui_store.list, kind)
        status = await web.on_memory(web.ui_store.status)
        return {"items": items, "total": status["memories"], "semantic": status["semantic"]}

    def outcome(status, detail):
        if status in ("saved", "updated"):
            return {"ok": True, "id": detail, "status": status}
        message = {"blocked": f"Not saved: it looks like it contains {detail}.", "missing": "That memory no longer exists."}.get(
            status, f"Not saved: {detail}")
        return JSONResponse({"ok": False, "error": message}, status_code=400 if status != "missing" else 404)

    @app.post("/api/memories")
    async def add_memory(body: MemoryIn):
        return outcome(*await web.on_memory(web.ui_store.add, body.type, body.content))

    @app.put("/api/memories/{memory_id}")
    async def edit_memory(memory_id: int, body: MemoryEdit):
        return outcome(*await web.on_memory(web.ui_store.update, memory_id, body.content))

    @app.delete("/api/memories/{memory_id}")
    async def delete_memory(memory_id: int):
        deleted = await web.on_memory(web.ui_store.delete, memory_id)
        if not deleted:
            return JSONResponse({"ok": False, "error": "That memory no longer exists."}, status_code=404)
        return {"ok": True}

    # ----- live connection -----

    @app.websocket("/ws")
    async def live(ws: WebSocket):
        if not host_ok(ws.headers.get("host")) or not origin_ok(ws.headers.get("origin")):
            await ws.close(code=4403)
            return
        await ws.accept()
        try:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
            if first.get("type") != "auth" or not secrets.compare_digest(str(first.get("token", "")), web.token):
                raise ValueError("bad token")
        except Exception:  # noqa: BLE001 - wrong token, no token, or too slow
            await ws.close(code=4401)
            return
        await ws.send_text(json.dumps(await web.hello(), ensure_ascii=False))
        web.clients.add(ws)
        try:
            while True:
                try:
                    message = json.loads(await ws.receive_text())
                except json.JSONDecodeError:
                    continue
                if isinstance(message, dict):
                    direct = await web.handle(message)
                    if direct:
                        await ws.send_text(json.dumps(direct, ensure_ascii=False))
        except Exception:  # noqa: BLE001 - the page closed
            pass
        finally:
            web.clients.discard(ws)
            if not web.clients:
                web.no_client_since = time.time()

    return app
