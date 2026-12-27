"""Turns a written reply into something that sounds right when spoken aloud (no code, links or table symbols)."""
import re

CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
LINK_RE = re.compile(r"\[([^\]]*)\]\((?:[^)]*)\)")
URL_RE = re.compile(r"https?://\S+|www\.\S+")
EMOJI_RE = re.compile("[\U00010000-\U0010ffff☀-➿️‍]")
SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")


def clean_for_speech(text):
    """Plain, speakable text. Code blocks and tables are left out (they stay on screen)."""
    text = text or ""
    had_code = bool(CODE_BLOCK_RE.search(text))
    text = CODE_BLOCK_RE.sub("\n", text)
    lines = []
    had_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.count("|") >= 2 or re.fullmatch(r"[-:| ]{3,}", stripped):
            had_table = True
            continue
        stripped = re.sub(r"^#{1,6}\s*", "", stripped)  # headings
        stripped = re.sub(r"^(?:[-*+•]|\d+[.)])\s+", "", stripped)  # bullets and numbers
        stripped = stripped.lstrip(">").strip()
        if stripped:
            lines.append(stripped if re.search(r"[.!?:;,]$", stripped) else stripped + ".")
    text = " ".join(lines)
    text = LINK_RE.sub(r"\1", text)
    text = URL_RE.sub("a link", text)
    text = re.sub(r"[*_`~]+", "", text)
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    notes = []
    if had_code:
        notes.append("The code is on screen.")
    if had_table:
        notes.append("The table is on screen.")
    return (text + " " + " ".join(notes)).strip()


def limit_spoken(text, max_chars):
    """(text to speak, was_cut). Cuts at a sentence end and says the rest is on screen."""
    if len(text) <= max_chars:
        return text, False
    pieces, total = [], 0
    for sentence in SENTENCE_END_RE.split(text):
        if total + len(sentence) > max_chars and pieces:
            break
        pieces.append(sentence)
        total += len(sentence) + 1
    spoken = " ".join(pieces)[:max_chars].rstrip()
    return spoken + " The rest is on screen.", True


def split_sentences(text, max_len=220):
    """Short pieces for the voice, so speech can start before the whole reply has been synthesised."""
    out = []
    for sentence in SENTENCE_END_RE.split(text):
        sentence = sentence.strip()
        while len(sentence) > max_len:
            cut = sentence.rfind(",", 0, max_len)
            cut = cut if cut > 40 else sentence.rfind(" ", 0, max_len)
            cut = cut if cut > 0 else max_len
            out.append(sentence[: cut + 1].strip())
            sentence = sentence[cut + 1:].strip()
        if sentence:
            out.append(sentence)
    return out
