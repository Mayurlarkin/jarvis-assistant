"""Picks which brain answers a turn when the brain is set to "auto" (rules in config/routing.yaml).

   small talk                      -> the free local brain (if Ollama is running), else the cheap Claude
   short, simple, everyday turns   -> the cheap Claude (Haiku)
   long, 'write/analyse', code, browser turns -> the strong Claude (Sonnet)
No extra model call is used to decide: it is plain rules, so it costs nothing."""
import re

from core.config import load_yaml

CODE_FENCE = "```"


def _words(text):
    return len(text.split())


def choose(brain, user_text, loaded_groups):
    """Returns (brain_name, reason)."""
    cfg = load_yaml("routing.yaml").get("auto") or {}
    cheap, strong, local_name = cfg.get("cheap_brain"), cfg.get("strong_brain"), cfg.get("local_brain")
    text = (user_text or "").strip()
    lowered = text.lower()

    def known(name):
        return name if name in brain.models else None

    cheap, strong = known(cheap) or known(strong), known(strong) or known(cheap)
    if not cheap:
        return brain.active if brain.active in brain.models else next(iter(brain.models)), "no routing brains configured"

    if _words(text) > int(cfg.get("strong_if_words_over", 80)):
        return strong, "long message"
    if cfg.get("strong_if_code_block", True) and CODE_FENCE in text:
        return strong, "contains code"
    needed = set(cfg.get("strong_groups") or []) & set(loaded_groups)
    if needed:
        return strong, f"needs {', '.join(sorted(needed))} tools"
    for keyword in cfg.get("strong_keywords") or []:
        if re.search(r"(?<![a-z])" + re.escape(keyword.lower()) + r"(?![a-z])", lowered):
            return strong, f"'{keyword}' task"

    if cfg.get("use_local_for_small_talk", True) and known(local_name) and _words(text) <= int(cfg.get("small_talk_max_words", 8)):
        if any(re.search(p, lowered) for p in cfg.get("small_talk_patterns") or []):
            ready, _detail = brain.local_status(local_name)
            if ready:
                return local_name, "small talk"
    return cheap, "everyday turn"


def fallback_for(brain, chosen):
    """The free local brain to fall back to when `chosen` cannot be used (or None)."""
    cfg = load_yaml("routing.yaml").get("auto") or {}
    name = cfg.get("local_brain")
    if not cfg.get("fallback_to_local", True) or name not in brain.models or name == chosen:
        return None
    ready, _detail = brain.local_status(name)
    return name if ready else None
