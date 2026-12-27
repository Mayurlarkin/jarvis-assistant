"""The swappable brain. This is the ONLY file that talks to LiteLLM, so changing providers
(or replacing LiteLLM entirely) never touches the rest of Jarvis.

Prompt caching (Claude): the tool list and the fixed part of the system prompt are marked as cacheable, and so is
the newest message, so each call after the first re-reads the unchanged beginning from Anthropic's cache at a
fraction of the normal price. Other providers get plain text."""
import copy
import os

import litellm

from core import local
from core.config import load_yaml

litellm.suppress_debug_info = True
litellm.drop_params = True  # ignore settings a particular model doesn't support

CACHE = {"type": "ephemeral"}
DEFAULT_TIMEOUT = 90


def _mark_last_message(history):
    """A copy of the history whose last message carries the cache marker (if its content can hold one)."""
    if not history:
        return history
    out = list(history)
    last = copy.deepcopy(out[-1])
    content = last.get("content")
    if isinstance(content, str) and content:
        last["content"] = [{"type": "text", "text": content, "cache_control": CACHE}]
    elif isinstance(content, list) and content and isinstance(content[-1], dict):
        content[-1]["cache_control"] = CACHE
    else:
        return out
    out[-1] = last
    return out


def _mark_last_tool(schemas):
    if not schemas:
        return schemas
    out = list(schemas)
    last = dict(out[-1])
    last["cache_control"] = CACHE
    out[-1] = last
    return out


class Brain:
    def __init__(self):
        cfg = load_yaml("models.yaml")
        self.models = cfg["models"]
        self.active = cfg["active"]

    def choices(self):
        """What /model accepts: 'auto' (smart routing) or one named model."""
        return ["auto"] + list(self.models)

    def switch(self, name):
        if name != "auto" and name not in self.models:
            raise ValueError(f"Unknown model '{name}'. Available: {', '.join(self.choices())}")
        self.active = name

    def is_local(self, name):
        return self.models[name]["model"].startswith(("ollama/", "ollama_chat/"))

    def is_paid(self, name):
        from core import usage

        return usage.is_paid(self.models[name]["model"])

    def local_status(self, name, force=False):
        m = self.models[name]
        return local.status(m["model"], m.get("api_base", "http://localhost:11434"), force)

    def call(self, name, system_static, system_dynamic, history, tools):
        """One model call with brain `name`. Returns (response, model_string). Raises on any failure."""
        m = self.models[name]
        model = m["model"]
        anthropic = model.startswith("anthropic/")
        if anthropic and not os.getenv("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is missing. Add it to your .env file.")
        if anthropic:
            blocks = [{"type": "text", "text": system_static, "cache_control": CACHE}]
            if system_dynamic.strip():
                blocks.append({"type": "text", "text": system_dynamic})
            messages = [{"role": "system", "content": blocks}] + _mark_last_message(history)
            tools = _mark_last_tool(tools)
        else:
            messages = [{"role": "system", "content": system_static + system_dynamic}] + list(history)
        kwargs = {"model": model, "messages": messages, "max_tokens": m.get("max_tokens", 4096),
                  "timeout": m.get("timeout", DEFAULT_TIMEOUT)}
        if m.get("api_base"):
            kwargs["api_base"] = m["api_base"]
        kwargs.update(m.get("params") or {})
        if tools:
            kwargs["tools"] = tools
        return litellm.completion(**kwargs), model
