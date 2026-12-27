"""/localtest: a quick check that the free local brain answers, how fast, and whether it can use a tool."""
import json
import time

import tools
from core.agent import LOCAL_PROMPT


def run(brain, name):
    """Returns a list of plain-text result lines. Never raises."""
    ready, detail = brain.local_status(name, force=True)
    model = brain.models[name]["model"]
    lines = [f"Local brain: {name} ({model})"]
    if not ready:
        return lines + [f"Not ready: {detail}"]

    started = time.time()
    try:
        response, _ = brain.call(name, LOCAL_PROMPT, "", [{"role": "user", "content": "Say hello in five words."}], None)
    except Exception as e:  # noqa: BLE001
        return lines + [f"The chat test failed: {type(e).__name__}: {str(e)[:300]}"]
    seconds = time.time() - started
    answer = (response.choices[0].message.content or "").strip()
    out_tokens = getattr(getattr(response, "usage", None), "completion_tokens", 0) or 0
    speed = f", about {out_tokens / seconds:.0f} tokens/second" if out_tokens and seconds > 0 else ""
    lines.append(f"Chat: answered in {seconds:.1f}s{speed} -> {answer[:100]!r}")
    if seconds > 40:
        lines.append("That is slow. The first request after starting Ollama loads the model; run /localtest again to see the normal speed.")

    started = time.time()
    try:
        schemas = tools.get_schemas({"get_current_time", "recall"})
        response, _ = brain.call(name, LOCAL_PROMPT, "", [{"role": "user", "content": "What time is it right now? Use your tool."}], schemas)
        calls = response.choices[0].message.tool_calls or []
        names = [c.function.name for c in calls]
        try:
            json.loads(calls[0].function.arguments or "{}") if calls else None
            arguments_ok = True
        except ValueError:
            arguments_ok = False
        if "get_current_time" in names and arguments_ok:
            lines.append(f"Tools: it called get_current_time correctly ({time.time() - started:.1f}s). Good enough for small tasks.")
        else:
            lines.append(f"Tools: it did NOT call the tool correctly (it did: {names or 'nothing'}). Jarvis will keep it to small talk; "
                         "you can try another model in config/models.yaml (see OLLAMA_SETUP.md).")
    except Exception as e:  # noqa: BLE001
        lines.append(f"The tool test failed: {type(e).__name__}: {str(e)[:300]}")
    return lines
