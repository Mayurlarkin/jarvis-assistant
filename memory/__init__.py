"""Long-term memory. Everything else in Jarvis gets the memory through get_store()."""
from core.config import ROOT, load_yaml

# Live switch for this session only (the /autosave command changes it). Starts from memory.yaml.
settings = {"autosave": True}

_store = None


def get_store():
    """The one shared MemoryStore (created on first use)."""
    global _store
    if _store is None:
        from memory.embedder import Embedder
        from memory.store import MemoryStore

        cfg = load_yaml("memory.yaml")
        embedder = Embedder(
            cfg.get("embedding_model", "sentence-transformers/all-MiniLM-L6-v2"),
            ROOT / "data" / "models",
        )
        _store = MemoryStore(
            ROOT / "data" / "memory.db",
            embedder,
            min_score=cfg.get("min_score", 0.30),
            duplicate_score=cfg.get("duplicate_score", 0.90),
        )
        settings["autosave"] = cfg.get("autosave", True)
    return _store


def set_store(store):
    """Used by the tests to plug in a throwaway store."""
    global _store
    _store = store
