"""Never-store rules for memory.

Two layers:
  1. Built-in rules (below) that catch passwords, PINs, API keys/tokens, card numbers,
     bank account numbers and ID/passport numbers.
  2. YOUR rules in config/never_store.txt (add lines by hand or with /neverstore).

check(text)  -> a short reason if the text must NOT be saved, otherwise None.
redact(text) -> the text with secrets replaced by [REDACTED] (used for the chat history).
"""
import re

from core.config import ROOT

NEVER_STORE_FILE = ROOT / "config" / "never_store.txt"


def _luhn_ok(digits):
    """The checksum every real card number (and South African ID number) passes."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _is_card(m):
    digits = re.sub(r"\D", "", m.group(0))
    return 13 <= len(digits) <= 19 and _luhn_ok(digits)


def _is_sa_id(m):
    month, day = int(m.group(2)), int(m.group(3))
    return 1 <= month <= 12 and 1 <= day <= 31 and _luhn_ok(m.group(0))


def _looks_secret(m):
    """For 'api key is ...' style text: only block if the value looks like a real secret,
    so a harmless note like 'the API key is stored in .env' can still be saved."""
    value = m.group(1)
    quoted = value[:1] in "\"'`"
    value = value.strip("\"'`.,;)")
    return quoted or any(c.isdigit() for c in value) or any(c in value for c in "-_/+=") or len(value) >= 20


# (reason, compiled regex, optional extra test). A rule fires when the regex matches
# and the extra test (if there is one) says yes.
_RULES = [
    ("an API key or access token", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), None),
    ("an API key or access token", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None),
    ("an API key or access token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), None),
    ("an API key or access token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), None),
    ("an API key or access token", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), None),
    ("an API key or access token", re.compile(r"\beyJ[\w\-]{10,}\.[\w\-]{10,}\.[\w\-]{10,}"), None),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), None),
    (
        "a password or PIN",
        re.compile(r"\b(?:password|passwd|passcode|passphrase|pin)\b\W{0,3}(?:is|was|=|:)\s*\S+", re.I),
        None,
    ),
    (
        "an API key, secret or token",
        re.compile(
            r"\b(?:api[ _-]?key|secret|token|access[ _-]?key|client[ _-]?secret)\b\W{0,3}(?:is|=|:)\s*(\S+)",
            re.I,
        ),
        _looks_secret,
    ),
    (
        "an ID, passport or licence number",
        re.compile(
            r"\b(?:id\s*(?:number|no\.?)|identity\s*number|passport(?:\s*(?:number|no\.?))?|"
            r"driver'?s?\s*licen[cs]e(?:\s*(?:number|no\.?))?|ssn|social\s*security(?:\s*number)?|"
            r"tax\s*number)\W{0,3}(?:is|=|:)?\s*(?=[A-Z0-9 \-]*\d)[A-Z0-9][A-Z0-9 \-]{4,}",
            re.I,
        ),
        None,
    ),
    (
        "a bank account number",
        re.compile(r"\b(?:account|acc|iban|swift|routing|sort\s*code)\b[^\d\n]{0,25}\d[\d \-]{6,}", re.I),
        None,
    ),
    ("a card number", re.compile(r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)"), _is_card),
    ("a national ID number", re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})\d{7}(?!\d)"), _is_sa_id),
]


# ---------- your own rules (config/never_store.txt) ----------

def load_user_rules():
    if not NEVER_STORE_FILE.exists():
        return []
    rules = []
    for line in NEVER_STORE_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rules.append(line)
    return rules


def add_user_rule(text):
    """Append a rule. Returns False if it was empty or already there."""
    text = text.strip()
    if not text or text in load_user_rules():
        return False
    NEVER_STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing = NEVER_STORE_FILE.read_text(encoding="utf-8") if NEVER_STORE_FILE.exists() else ""
    with open(NEVER_STORE_FILE, "a", encoding="utf-8") as f:
        if existing and not existing.endswith("\n"):
            f.write("\n")
        f.write(text + "\n")
    return True


def _user_rule_hit(rule, text):
    if rule.lower().startswith("re:"):
        try:
            return re.search(rule[3:].strip(), text, re.I) is not None
        except re.error:
            return False  # a broken pattern must never crash Jarvis
    return rule.lower() in text.lower()


# ---------- public functions ----------

def check(text):
    """Return a short reason if `text` must not be saved to memory, else None."""
    for reason, pattern, test in _RULES:
        for m in pattern.finditer(text):
            if test is None or test(m):
                return reason
    for rule in load_user_rules():
        if _user_rule_hit(rule, text):
            return f"something on your never-store list ({rule})"
    return None


def redact(text):
    """Hide secrets before text is written to the chat history."""
    for _reason, pattern, test in _RULES:
        text = pattern.sub(lambda m, t=test: "[REDACTED]" if (t is None or t(m)) else m.group(0), text)
    return text
