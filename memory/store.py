"""The memory database (one SQLite file: data/memory.db).

Two things live in it:
  * memories  - short typed notes: fact, preference, lesson, goal (you can view/edit/delete them)
  * messages  - the full chat history across sessions (secrets are redacted before saving)
"""
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import numpy as np

from memory import safety

TYPES = ("fact", "preference", "lesson", "goal")

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    type      TEXT NOT NULL,
    content   TEXT NOT NULL,
    embedding BLOB,
    created   TEXT NOT NULL,
    updated   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL,
    role    TEXT NOT NULL,
    content TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_PUBLIC_COLUMNS = ("id", "type", "content", "created", "updated")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _clean(text):
    return " ".join((text or "").split())


def _words(text):
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2}


def _public(row):
    return {k: row[k] for k in _PUBLIC_COLUMNS}


class MemoryStore:
    def __init__(self, db_path, embedder=None, min_score=0.30, duplicate_score=0.90):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.embedder = embedder  # None = keyword search only
        self.min_score = min_score
        self.duplicate_score = duplicate_score

    # ---------- embeddings (the "find by meaning" part) ----------

    def _semantic_ready(self):
        return self.embedder is not None and self.embedder.ready

    def _embed(self, texts):
        if not self._semantic_ready():
            return None
        try:
            return self.embedder.embed(texts)
        except Exception:  # noqa: BLE001 - fall back to keyword search
            return None

    def _blob(self, text):
        vectors = self._embed([text])
        return None if vectors is None else vectors[0].astype(np.float32).tobytes()

    def _backfill(self):
        """Make sure every memory has a vector made by the current model."""
        if not self._semantic_ready():
            return
        name = self.embedder.model_name
        row = self.db.execute("SELECT value FROM meta WHERE key='embedding_model'").fetchone()
        if row is None or row["value"] != name:  # first run, or the model was changed in memory.yaml
            self.db.execute("UPDATE memories SET embedding=NULL")
            self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('embedding_model', ?)", (name,))
            self.db.commit()
        rows = self.db.execute("SELECT id, content FROM memories WHERE embedding IS NULL").fetchall()
        if not rows:
            return
        vectors = self._embed([r["content"] for r in rows])
        if vectors is None:
            return
        for r, v in zip(rows, vectors):
            self.db.execute(
                "UPDATE memories SET embedding=? WHERE id=?", (v.astype(np.float32).tobytes(), r["id"])
            )
        self.db.commit()

    def warm_up(self):
        """Load the model now (first run downloads it). Returns True if semantic search works."""
        self._backfill()
        return self._semantic_ready()

    # ---------- memories ----------

    def add(self, kind, content):
        """Returns (status, detail). status: saved | updated | blocked | invalid."""
        kind = (kind or "").strip().lower()
        content = _clean(content)
        if kind not in TYPES:
            return "invalid", f"type must be one of: {', '.join(TYPES)}"
        if not content:
            return "invalid", "the memory is empty"
        reason = safety.check(content)
        if reason:
            return "blocked", reason

        duplicate_id = self._find_duplicate(kind, content)
        if duplicate_id:  # same thing already remembered: refresh it instead of piling up copies
            self._set_content(duplicate_id, content)
            return "updated", duplicate_id

        now = _now()
        cur = self.db.execute(
            "INSERT INTO memories(type, content, embedding, created, updated) VALUES(?,?,?,?,?)",
            (kind, content, self._blob(content), now, now),
        )
        self.db.commit()
        return "saved", cur.lastrowid

    def _find_duplicate(self, kind, content):
        for r in self.db.execute("SELECT id, content FROM memories WHERE type=?", (kind,)):
            if r["content"].lower() == content.lower():
                return r["id"]
        hits = self.search(content, k=1, kinds=(kind,), min_score=self.duplicate_score)
        return hits[0][1]["id"] if hits else None

    def _set_content(self, memory_id, content):
        self.db.execute(
            "UPDATE memories SET content=?, embedding=?, updated=? WHERE id=?",
            (content, self._blob(content), _now(), memory_id),
        )
        self.db.commit()

    def update(self, memory_id, content):
        """Returns (status, detail). status: updated | blocked | invalid | missing."""
        if not self.get(memory_id):
            return "missing", memory_id
        content = _clean(content)
        if not content:
            return "invalid", "the memory is empty"
        reason = safety.check(content)
        if reason:
            return "blocked", reason
        self._set_content(memory_id, content)
        return "updated", memory_id

    def delete(self, memory_id):
        cur = self.db.execute("DELETE FROM memories WHERE id=?", (memory_id,))
        self.db.commit()
        return cur.rowcount > 0

    def get(self, memory_id):
        row = self.db.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
        return _public(row) if row else None

    def list(self, kind=None):
        if kind:
            rows = self.db.execute("SELECT * FROM memories WHERE type=? ORDER BY id", (kind,))
        else:
            rows = self.db.execute("SELECT * FROM memories ORDER BY id")
        return [_public(r) for r in rows.fetchall()]

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    def search(self, query, k=5, kinds=None, min_score=None):
        """Best-matching memories as a list of (score, memory). Uses meaning when the embedding
        model is available, otherwise falls back to matching words."""
        self._backfill()
        if kinds:
            marks = ",".join("?" for _ in kinds)
            rows = self.db.execute(f"SELECT * FROM memories WHERE type IN ({marks})", tuple(kinds)).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM memories").fetchall()
        if not rows or not _clean(query):
            return []

        scored = []
        vectors = self._embed([query])
        if vectors is not None:
            threshold = self.min_score if min_score is None else min_score
            q = vectors[0]
            for r in rows:
                if r["embedding"] is None:
                    continue
                score = float(np.dot(q, np.frombuffer(r["embedding"], dtype=np.float32)))
                if score >= threshold:
                    scored.append((score, r))
        else:
            threshold = 0.01 if min_score is None else min_score
            query_words = _words(query)
            if not query_words:
                return []
            for r in rows:
                score = len(query_words & _words(r["content"])) / len(query_words)
                if score >= threshold:
                    scored.append((score, r))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [(score, _public(r)) for score, r in scored[:k]]

    def status(self):
        semantic = self._semantic_ready()
        return {
            "memories": self.count(),
            "messages": self.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
            "semantic": semantic,
            "model": getattr(self.embedder, "model_name", None),
            "error": getattr(self.embedder, "error", None),
        }

    # ---------- chat history ----------

    def log_message(self, session, role, content):
        self.db.execute(
            "INSERT INTO messages(session, role, content, created) VALUES(?,?,?,?)",
            (session, role, safety.redact(content), _now()),
        )
        self.db.commit()

    def recent_messages(self, n=10):
        rows = self.db.execute(
            "SELECT role, content, created FROM messages ORDER BY id DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def search_messages(self, text, n=10):
        rows = self.db.execute(
            "SELECT role, content, created FROM messages "
            "WHERE instr(lower(content), lower(?)) > 0 ORDER BY id DESC LIMIT ?",
            (text, n),
        ).fetchall()
        return [dict(r) for r in rows]
