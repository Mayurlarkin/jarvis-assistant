"""The free local brain: Ollama (https://ollama.com), a program that runs small models on your own PC.
This file only checks whether Ollama is running and has the model; the model itself is called through
core/brain.py like any other brain."""
import time

import requests

CACHE_SECONDS = 20
_cache = {}


def ollama_name(model_string):
    """'ollama_chat/qwen3:4b' -> 'qwen3:4b'."""
    return model_string.split("/", 1)[1] if "/" in model_string else model_string


def status(model_string, api_base="http://localhost:11434", force=False):
    """(ready, detail). Never raises, never waits longer than half a second."""
    key = (model_string, api_base)
    now = time.time()
    if not force and key in _cache and now - _cache[key][0] < CACHE_SECONDS:
        return _cache[key][1]
    wanted = ollama_name(model_string)
    try:
        with requests.Session() as session:
            session.trust_env = False  # Ollama runs on this PC: never send that request through a proxy
            reply = session.get(api_base.rstrip("/") + "/api/tags", timeout=0.5)
        reply.raise_for_status()
        installed = {m.get("name", "") for m in reply.json().get("models", [])}
        have = wanted in installed or f"{wanted}:latest" in installed or any(n.split(":")[0] == wanted for n in installed if ":" not in wanted)
        result = (True, "ready") if have else (False, f"Ollama is running but '{wanted}' is not installed (run: ollama pull {wanted})")
    except requests.RequestException:
        result = (False, "Ollama is not running (install it from ollama.com, then start it)")
    except ValueError:
        result = (False, "Ollama gave an unexpected answer")
    _cache[key] = (now, result)
    return result


def forget_cache():
    _cache.clear()
