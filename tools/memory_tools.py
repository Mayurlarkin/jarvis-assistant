"""Memory tools: Jarvis uses these to remember, recall, update and forget things.
Saving is automatic (and shows you a notice); forgetting asks for your confirmation.
The safety rules in memory/safety.py are checked on every save, so secrets never get in."""
from rich.console import Console
from rich.markup import escape

from memory import get_store, settings
from memory.store import TYPES
from tools import tool

console = Console()


def _preview_memory(args):
    """Shown in the confirmation prompt so you can see WHICH memory is affected."""
    row = get_store().get(int(args.get("id")))
    return f"#{row['id']} ({row['type']}): {row['content']}" if row else "(no memory with that id)"


@tool(
    "remember",
    "Save one short, durable thing to long-term memory (a fact about the user, a preference, a "
    "lesson learned, or a goal). Write it as a single clear sentence. Do not save trivia or "
    "one-off task details. Never save passwords, API keys, ID numbers or card/bank numbers.",
    {
        "kind": {
            "type": "string",
            "enum": list(TYPES),
            "description": "fact = about the user or their world; preference = how they like things done; "
            "lesson = something learned from a mistake or correction; goal = something they want to achieve",
        },
        "content": {"type": "string", "description": "The memory, as one short sentence"},
        "explicit": {
            "type": "string",
            "enum": ["yes", "no"],
            "description": "'yes' only if the user explicitly asked you to remember this, otherwise 'no'",
        },
    },
)
def remember(kind, content, explicit="no"):
    if not settings["autosave"] and explicit != "yes":
        return "Auto-save is switched off, so nothing was saved. Only save when the user explicitly asks."
    status, detail = get_store().add(kind, content)
    if status == "saved":
        console.print(f"[green]Remembered[/] #{detail} ({escape(kind)}): {escape(content)}")
        return f"Saved as memory #{detail}."
    if status == "updated":
        console.print(f"[green]Memory refreshed[/] #{detail}: {escape(content)}")
        return f"This was already remembered; refreshed memory #{detail}."
    if status == "blocked":
        console.print(f"[yellow]Not saved:[/] it looks like it contains {escape(detail)}.")
        return (
            f"NOT saved: the text looks like it contains {detail}, which must never be stored. "
            "Do not try again with the sensitive part. Tell the user it was not saved."
        )
    return f"Not saved: {detail}"


@tool(
    "recall",
    "Search long-term memory for things you know about the user. Use it when a question might "
    "depend on something remembered that is not already shown to you.",
    {"query": {"type": "string", "description": "What to look for, in plain words"}},
)
def recall(query):
    hits = get_store().search(query, k=8)
    if not hits:
        return "No matching memories."
    return "\n".join(f"#{m['id']} [{m['type']}] {m['content']}  (match {score:.2f})" for score, m in hits)


@tool(
    "update_memory",
    "Replace the text of an existing memory (use recall first to find its id).",
    {
        "id": {"type": "integer", "description": "The memory number"},
        "content": {"type": "string", "description": "The new text, as one short sentence"},
    },
)
def update_memory(id, content):
    old = get_store().get(int(id))
    status, detail = get_store().update(int(id), content)
    if status == "updated":
        console.print(f"[green]Memory updated[/] #{id}: {escape(old['content'])} -> {escape(content)}")
        return f"Updated memory #{id}."
    if status == "blocked":
        console.print(f"[yellow]Not saved:[/] it looks like it contains {escape(detail)}.")
        return f"NOT saved: the text looks like it contains {detail}, which must never be stored."
    if status == "missing":
        return f"Error: there is no memory #{id}."
    return f"Not saved: {detail}"


@tool(
    "forget",
    "Permanently delete a memory (use recall first to find its id). The user must approve it.",
    {"id": {"type": "integer", "description": "The memory number"}},
    preview=_preview_memory,
)
def forget(id):
    return f"Deleted memory #{id}." if get_store().delete(int(id)) else f"Error: there is no memory #{id}."


@tool(
    "search_history",
    "Search the saved chat history from earlier sessions for a word or phrase.",
    {"query": {"type": "string", "description": "The word or phrase to look for"}},
)
def search_history(query):
    rows = get_store().search_messages(query, n=8)
    if not rows:
        return "Nothing found in the chat history."
    return "\n".join(f"{r['created']} {r['role']}: {r['content'][:300]}" for r in rows)
