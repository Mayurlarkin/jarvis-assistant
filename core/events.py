"""A tiny message board between the agent and whatever is showing it (the terminal or the web page).

- `emit(kind, **data)` announces something ("a tool started", "Jarvis is thinking...").
  Nothing happens if nobody is listening, so the terminal version of Jarvis is unaffected.
- `set_approver(function)` lets the web page answer "Allow this action?" with buttons instead of the
  terminal's y/n question. The function receives (tool_name, args, extra) and returns True or False.
"""
import threading

_lock = threading.Lock()
_listeners = []
_approver = None


def add_listener(function):
    with _lock:
        _listeners.append(function)


def remove_listener(function):
    with _lock:
        if function in _listeners:
            _listeners.remove(function)


def emit(kind, **data):
    with _lock:
        targets = list(_listeners)
    for function in targets:
        try:
            function(kind, data)
        except Exception:  # noqa: BLE001 - a broken display must never break the agent
            pass


def set_approver(function):
    global _approver
    _approver = function


def get_approver():
    return _approver
