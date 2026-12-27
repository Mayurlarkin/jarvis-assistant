"""Jarvis - terminal chat.   Run with:  python main.py"""
import atexit

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.prompt import Confirm

import memory
import tools
from core import action_log, localtest, permissions, skills, usage
from core.mcp_client import manager as mcp
from voice.controller import VoiceController
from core.agent import Agent
from memory import safety
from memory.store import TYPES

console = Console()
voice = VoiceController()

HELP = """Commands:
  /help                    show this list
  /models                  list the brains (and whether the local one is running)
  /model <name>            pin one brain for this session; /model auto lets Jarvis choose per message (cheapest that fits)
  /usage                   what you have used and spent today
  /budget [dollars]        show or set the daily spending limit for Claude
  /localtest               check the free local brain (Ollama): does it answer, how fast, can it use a tool
  /log                     show the last 10 actions Jarvis took
  /reset                   forget this conversation (long-term memory is kept)
  /quit                    exit

Memory:
  /memories [type]         list memories (type: fact, preference, lesson, goal)
  /find <words>            search memories
  /add <type> <text>       add a memory yourself
  /edit <id> <new text>    change a memory
  /forget <id>             delete a memory
  /autosave [on|off]       show or change automatic saving for this session
  /neverstore [text]       show the never-store list, or add something to it
  /history [n]             show the last n chat messages (default 10)
  /history search <words>  search the saved chat history
  /memstatus               memory health check

Skills:
  /skills                  list active skills
  /skill <name>            show a skill's full text
  /proposals               list skills Jarvis has proposed (not active until you approve)
  /proposal <name>         read a proposal in full, with what changes
  /approve <name>          review a proposal, then make it active
  /reject <name>           discard a proposal
  /removeskill <name>      take a skill out of use (a copy is kept in skills/_archive)
  /improve                 ask Jarvis to review its lessons and propose skill improvements

Connected tools:
  /mcp                     show the connected servers (filesystem, browser...) and their status
  /tools                   list every tool Jarvis has, and whether it runs automatically or asks you
  /google                  check the Gmail + Calendar connection (sign in with: python google_login.py)

Voice (press Enter on an empty line to talk; Ctrl+C stops Jarvis talking):
  /voice                   show voice settings
  /voice on|off|auto       speak every reply / never / only after you talked (the default)
  /voice use <name>        change Jarvis's voice for this session (see /voices)
  /voices                  list the available voices
  /say <text>              make Jarvis say something (a quick speaker test)
  /mictest                 check your microphone (no transcription)
  /devices                 list microphones and speakers"""

IMPROVE_PROMPT = (
    "Please run a self-review. Use review_lessons to look at your saved lessons and your current skills. Base what you "
    "say about skills and proposals ONLY on what review_lessons returns now: I may have approved, rejected or removed "
    "skills with commands you cannot see, so ignore older statements in this chat. If a lesson or a pattern from our "
    "recent chats clearly suggests a new skill or an improvement to an existing one, propose it with propose_skill "
    "(one proposal at most). If nothing clearly needs changing, say so briefly and do not propose anything."
)


def show_usage():
    info = usage.status()
    say(f"Today: {usage.money(info['spent'])} of ${info['limit']:.2f} ({info['fraction'] * 100:.0f}%), {info['calls']} model calls.")
    total_in = info["input"] + info["cache_read"] + info["cache_write"]
    saved = f", {usage.tokens(info['cache_read'])} of it re-read cheaply from the cache" if info["cache_read"] else ""
    say(f"Tokens: {usage.tokens(total_in)} in{saved}, {usage.tokens(info['output'])} out. (Estimates; Anthropic's Console has the exact bill.)")
    if info["level"] == "capped":
        say(f"The daily limit is reached. Jarvis is set to: {info['at_limit']} (see config/budget.yaml).")
    elif info["level"] == "warn":
        say("You are close to the daily limit.")


def mcp_logs():
    from core.mcp_client import LOG_DIR
    return LOG_DIR


def show_google_status():
    from core import google_auth

    if not google_auth.TOKEN_FILE.is_file():
        say("Google is not connected. Follow the setup steps, then run:  python google_login.py")
        return
    try:
        profile = google_auth.service("gmail", "v1").users().getProfile(userId="me").execute()
        say(f"Google is connected as {profile.get('emailAddress')}.")
        names = [scope.rsplit("/", 1)[-1] for scope in google_auth.granted_scopes()]
        say("Allowed: " + ", ".join(names))
        say("Sending email and changing the calendar always ask you first. There is no tool to delete email.")
    except google_auth.GoogleNotReady as e:
        say(str(e))
    except Exception as e:  # noqa: BLE001 - show the reason instead of crashing
        say(f"Could not reach Google: {e}")


def handle_voice_command(cmd, parts, text):
    """The voice commands. Returns True if `cmd` was one of them."""
    if cmd == "/voice":
        if len(parts) > 2 and parts[1].lower() == "use":
            try:
                voice.speaker.set_voice(parts[2])
                say(f"Voice for this session: {parts[2]}. (To keep it, set output.voice in config/voice.yaml.)")
            except (ValueError, RuntimeError) as e:
                say(str(e))
        elif len(parts) > 1 and parts[1].lower() in ("on", "off", "auto"):
            say(voice.set_mode(parts[1]))
        elif len(parts) > 1:
            say("Usage: /voice [on|off|auto]   or   /voice use <name>")
        else:
            for line in voice.status_lines():
                say(line)
    elif cmd == "/voices":
        try:
            names = [v for v in voice.speaker.voices() if v[:2] in ("bm", "bf", "am", "af")]
        except RuntimeError as e:
            say(f"Voice output problem: {e}")
        else:
            say("English voices (b = British, a = American; m = male, f = female). Current: " + voice.speaker.current_voice())
            say("  " + ", ".join(names))
    elif cmd == "/say":
        phrase = text[len("/say"):].strip()
        if not phrase:
            say("Usage: /say <text>")
        else:
            message = voice.speak(phrase, console)
            if message:
                say(message)
    elif cmd == "/mictest":
        say("Speak now for a few seconds, then pause...")
        for line in voice.mic_test():
            say(line)
    elif cmd == "/devices":
        from voice import devices

        try:
            for line in devices.describe():
                say(line)
            say("To pick one, set input.microphone or output.speaker in config/voice.yaml (a number or part of the name).")
        except RuntimeError as e:
            say(f"Audio problem: {e}")
    else:
        return False
    return True


def say(text):
    """Print plain text exactly as is (no colour codes or markup surprises)."""
    console.print(text, markup=False, highlight=False)


def show_memories(rows):
    if not rows:
        say("No memories yet.")
    for m in rows:
        say(f"#{m['id']:<4} {m['type']:<11} {m['content']}")


def parse_id(text):
    try:
        return int(text.lstrip("#"))
    except ValueError:
        return None


def handle_memory_command(cmd, parts, text, agent):
    """The memory commands. Returns True if `cmd` was one of them."""
    store = agent.store

    if cmd == "/memories":
        kind = parts[1].lower() if len(parts) > 1 else None
        if kind and kind not in TYPES:
            say(f"Type must be one of: {', '.join(TYPES)}")
        else:
            show_memories(store.list(kind))

    elif cmd == "/find":
        query = text[len("/find"):].strip()
        if not query:
            say("Usage: /find <words>")
        else:
            hits = store.search(query, k=10)
            if not hits:
                say("Nothing matched.")
            for score, m in hits:
                say(f"#{m['id']:<4} {m['type']:<11} {m['content']}   (match {score:.2f})")

    elif cmd == "/add":
        pieces = text.split(None, 2)
        if len(pieces) < 3:
            say(f"Usage: /add <type> <text>   (type: {', '.join(TYPES)})")
        else:
            status, detail = store.add(pieces[1], pieces[2])
            if status == "saved":
                say(f"Saved as memory #{detail}.")
            elif status == "updated":
                say(f"Already remembered; refreshed memory #{detail}.")
            elif status == "blocked":
                say(f"Not saved: it looks like it contains {detail}.")
            else:
                say(f"Not saved: {detail}")

    elif cmd == "/edit":
        pieces = text.split(None, 2)
        memory_id = parse_id(pieces[1]) if len(pieces) > 1 else None
        if memory_id is None or len(pieces) < 3:
            say("Usage: /edit <id> <new text>")
        else:
            status, detail = store.update(memory_id, pieces[2])
            if status == "updated":
                say(f"Memory #{memory_id} updated.")
            elif status == "missing":
                say(f"There is no memory #{memory_id}.")
            elif status == "blocked":
                say(f"Not saved: it looks like it contains {detail}.")
            else:
                say(f"Not saved: {detail}")

    elif cmd == "/forget":
        memory_id = parse_id(parts[1]) if len(parts) > 1 else None
        row = store.get(memory_id) if memory_id is not None else None
        if memory_id is None:
            say("Usage: /forget <id>   (see /memories)")
        elif not row:
            say(f"There is no memory #{memory_id}.")
        else:
            say(f"#{row['id']} {row['type']}: {row['content']}")
            if Confirm.ask("Delete this memory?", default=False):
                store.delete(memory_id)
                say("Deleted.")
            else:
                say("Kept.")

    elif cmd == "/autosave":
        if len(parts) > 1 and parts[1].lower() in ("on", "off"):
            memory.settings["autosave"] = parts[1].lower() == "on"
        state = "ON" if memory.settings["autosave"] else "OFF (Jarvis only saves when you say 'remember this')"
        say(f"Auto-save is {state} for this session.")

    elif cmd == "/neverstore":
        rule = text[len("/neverstore"):].strip()
        if rule:
            say("Added to your never-store list." if safety.add_user_rule(rule) else "That rule is empty or already there.")
        else:
            say("Always blocked: passwords/PINs, API keys/tokens, card numbers, bank account numbers, ID/passport numbers.")
            rules = safety.load_user_rules()
            say("Your own rules:" if rules else "Your own rules: none yet. Add one with /neverstore <text>")
            for r in rules:
                say(f"  - {r}")
            say(f"(File: {safety.NEVER_STORE_FILE})")

    elif cmd == "/history":
        if len(parts) > 1 and parts[1].lower() == "search":
            query = text.split(None, 2)[2] if len(parts) > 2 else ""
            rows = store.search_messages(query, n=15) if query else []
            if not rows:
                say("Nothing found (usage: /history search <words>).")
        else:
            count = parse_id(parts[1]) if len(parts) > 1 else 10
            rows = store.recent_messages(count or 10)
            if not rows:
                say("No chat history yet.")
        for r in rows:
            say(f"{r['created']}  {r['role']:<9} {r['content'][:200]}")

    elif cmd == "/memstatus":
        s = store.status()
        say(f"Memories saved: {s['memories']}    Chat messages saved: {s['messages']}")
        if s["semantic"]:
            say(f"Search: by meaning (model: {s['model']})")
        else:
            say("Search: keyword fallback (the embedding model is not loaded)")
            if s["error"]:
                say(f"Reason: {s['error'][:300]}")
        say(f"Auto-save: {'on' if memory.settings['autosave'] else 'off'}")
    else:
        return False
    return True


def handle_skill_command(cmd, parts):
    """The skill commands. Returns None if `cmd` is not one of them, True when handled, or a
    message for Jarvis to answer (used by /improve)."""
    name = parts[1].lower() if len(parts) > 1 else ""

    if cmd == "/skills":
        items = skills.list_skills()
        if not items:
            say("No active skills yet.")
        for s in items:
            extra = f"  [scripts: {', '.join(s['scripts'])}]" if s["scripts"] else ""
            say(f"{s['name']:<24} {s['description']}{extra}")

    elif cmd == "/skill":
        found = skills.get_skill(name)
        if not found:
            say("Usage: /skill <name>   (see /skills)")
        else:
            _meta, body, scripts = found
            say(f"SKILL: {name}\n\n{body}")
            if scripts:
                say(f"Scripts: {', '.join(scripts)}")

    elif cmd == "/proposals":
        items = skills.list_proposals()
        if not items:
            say("No pending proposals.")
        for p in items:
            label = "change" if p["kind"] == "improvement" else "new"
            say(f"{p['name']:<24} {label:<7} {p['reason'][:100]}")
        if items:
            say("Read one with /proposal <name>, then /approve <name> or /reject <name>.")

    elif cmd == "/proposal":
        say(skills.proposal_text(name) or "There is no pending proposal with that name (see /proposals).")

    elif cmd == "/approve":
        text = skills.proposal_text(name)
        if text is None:
            say("There is no pending proposal with that name (see /proposals).")
        else:
            say(text)
            say("")
            if Confirm.ask("Make this skill active?", default=False):
                ok, detail = skills.approve_proposal(name)
                say(f"Skill '{name}' is now active." if ok else f"Could not approve: {detail}")
                if ok and skills.get_skill(name)[2]:
                    say("Its scripts can only run when you approve each run.")
            else:
                say("Not approved. The proposal is still waiting; /reject discards it.")

    elif cmd == "/reject":
        say("Proposal discarded." if skills.reject_proposal(name) else "There is no pending proposal with that name.")

    elif cmd == "/removeskill":
        if not skills.get_skill(name):
            say("Usage: /removeskill <name>   (see /skills)")
        elif Confirm.ask(f"Take the skill '{name}' out of use? (a copy is kept in skills/_archive)", default=False):
            skills.remove_skill(name)
            say("Skill removed.")
        else:
            say("Kept.")

    elif cmd == "/improve":
        say("Asking Jarvis to review its lessons and skills...")
        return IMPROVE_PROMPT
    else:
        return None
    return True


def handle_command(text, agent):
    """Run a /command. Returns False if the program should exit, True to carry on, or a message
    that Jarvis should answer (like /improve)."""
    parts = text.split()
    cmd = parts[0].lower()

    if cmd in ("/quit", "/exit"):
        return False
    if cmd == "/help":
        say(HELP)
    elif cmd == "/models":
        say(f" {'*' if agent.brain.active == 'auto' else ' '} auto  (Jarvis picks per message: see config/routing.yaml)")
        for name, m in agent.brain.models.items():
            marker = "*" if name == agent.brain.active else " "
            extra = ""
            if agent.brain.is_local(name):
                ready, detail = agent.brain.local_status(name, force=True)
                extra = "  - ready" if ready else f"  - not available: {detail}"
            elif agent.brain.is_paid(name):
                extra = "  - paid"
            say(f" {marker} {name}  ({m['model']}){extra}")
    elif cmd == "/usage":
        show_usage()
    elif cmd == "/budget":
        if len(parts) > 1:
            try:
                usage.set_daily_limit(parts[1].lstrip("$"))
                say(f"Daily limit is now ${usage.daily_limit():.2f}.")
            except ValueError as e:
                say(f"Usage: /budget <dollars>   ({e})")
        else:
            say(f"Daily limit: ${usage.daily_limit():.2f}. Change it with /budget <dollars>.")
        show_usage()
    elif cmd == "/localtest":
        name = next((n for n in agent.brain.models if agent.brain.is_local(n)), None)
        if not name:
            say("No local brain is set up in config/models.yaml (see OLLAMA_SETUP.md).")
        else:
            say("Testing the local brain (the first request can take a while while the model loads)...")
            for line in localtest.run(agent.brain, name):
                say(line)
    elif cmd == "/model":
        if len(parts) < 2:
            say("Usage: /model <name>   (see /models)")
        else:
            try:
                agent.brain.switch(parts[1])
                say(f"Brain is now: {parts[1]}")
            except ValueError as e:
                say(str(e))
    elif cmd == "/log":
        entries = action_log.last_actions(10)
        if not entries:
            say("No actions logged yet.")
        for e in entries:
            say(f"{e['time']}  {e['decision']:<9}  {e['tool']}  {e['args']}")
    elif cmd == "/mcp":
        rows = mcp.summary()
        if not rows:
            say("No servers are configured (see config/mcp_servers.yaml).")
        for name, status, count, detail in rows:
            say(f"{name:<14} {status:<10} {count} tools  {detail}")
        if rows:
            say(f"(Server messages are saved in {mcp_logs()})")
    elif cmd == "/google":
        show_google_status()
    elif cmd == "/tools":
        for name in sorted(tools.TOOLS):
            tier = permissions.tier_for(name)
            say(f"{name:<44} {'automatic' if tier == 'read' else 'asks you' if tier != 'blocked' else 'blocked'}")
    elif cmd == "/reset":
        agent.reset()
        say("Conversation cleared. (Long-term memory and chat history are kept.)")
    else:
        outcome = handle_skill_command(cmd, parts)
        if outcome is not None:
            return outcome
        if not handle_memory_command(cmd, parts, text, agent) and not handle_voice_command(cmd, parts, text):
            say("Unknown command. Type /help")
    return True


def main():
    atexit.register(mcp.stop_all)  # make sure the server programs are closed however Jarvis ends
    agent = Agent()
    console.print("[bold cyan]Jarvis online.[/] Type /help for commands.")

    with console.status("[dim]Loading memory (the very first run downloads a ~90 MB model, once)...[/dim]"):
        semantic = agent.store.warm_up()
    status = agent.store.status()
    if semantic:
        console.print(f"Memory: [green]{status['memories']} saved[/], search by meaning")
    else:
        console.print(f"Memory: [green]{status['memories']} saved[/], [yellow]keyword search only[/] (see /memstatus)")
    pending = len(skills.list_proposals())
    waiting = f", [cyan]{pending} proposal(s) waiting[/] (see /proposals)" if pending else ""
    console.print(f"Skills: [green]{len(skills.list_skills())} active[/]{waiting}")
    with console.status("[dim]Connecting tools (filesystem, browser...)...[/dim]"):
        try:
            mcp.start()
        except Exception as e:  # noqa: BLE001 - tools are optional; Jarvis still works without them
            console.print(f"[yellow]Connected tools could not start:[/] {escape(str(e))}")
    for name, status, count, detail in mcp.summary():
        if status == "connected":
            console.print(f"Tools: [green]{name}[/] ({count} tools)")
        else:
            console.print(f"Tools: [yellow]{name} failed[/] - {escape(detail)}  (see /mcp)")
    if voice.enabled():
        missing = voice.missing_packages()
        if missing:
            console.print(f"Voice: [yellow]not ready[/] (missing {', '.join(missing)}; run pip install -r requirements.txt)")
        else:
            console.print("Voice: [green]ready[/] - press Enter on an empty line to talk")
    console.print(f"Brain: [green]{agent.brain.active}[/]" + ("  (picks the cheapest brain that fits each message)" if agent.brain.active == "auto" else ""))
    local_name = next((n for n in agent.brain.models if agent.brain.is_local(n)), None)
    if local_name:
        ready, detail = agent.brain.local_status(local_name, force=True)
        console.print("Local brain: [green]ready[/]" if ready else f"Local brain: [dim]not available ({escape(detail)})[/dim]")
    today = usage.status()
    console.print(f"Today: {escape(usage.money(today['spent']))} of ${today['limit']:.2f}\n")

    while True:
        try:
            text = console.input("[bold]You > [/]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        spoke = False
        if not text:
            if not voice.enabled():
                continue
            console.print("[dim]Listening... speak now, then pause.[/dim]")
            text, message = voice.listen(console, on_status=lambda s: console.print(f"[dim]({s})[/dim]"))
            if not text:
                console.print(f"[yellow]{escape(message)}[/yellow]")
                continue
            if message:
                console.print(f"[dim]({escape(message)})[/dim]")
            console.print(f"[bold]You (voice) >[/] {escape(text)}")
            spoke = True
        elif text.startswith("/"):
            outcome = handle_command(text, agent)
            if outcome is False:
                break
            if not isinstance(outcome, str):
                continue
            text = outcome  # a command like /improve hands Jarvis a message to answer

        try:
            reply = agent.ask(text, voice_reply=voice.enabled() and voice.should_speak(spoke))
        except KeyboardInterrupt:
            console.print("\n[dim]Cancelled.[/dim]")
            continue
        except Exception as e:  # noqa: BLE001
            console.print(f"[red]Error:[/] {escape(str(e))}")
            continue

        console.print()
        console.print(Markdown(reply))
        console.print()
        summary = agent.last_turn.get("summary")
        if summary:
            today = usage.status()
            console.print(f"[dim]{escape(summary)} | today {escape(usage.money(today['spent']))} of ${today['limit']:.2f}[/dim]")
            if today["level"] != "ok":
                console.print(f"[yellow]{'Daily limit reached.' if today['level'] == 'capped' else 'Close to the daily limit.'}[/yellow]")
        if voice.enabled() and voice.should_speak(spoke):
            console.print("[dim]Speaking... (Ctrl+C to stop)[/dim]")
            message = voice.speak(reply, console)
            if message:
                console.print(f"[yellow]{escape(message)}[/yellow]")

    mcp.stop_all()
    console.print("\n[dim]Goodbye.[/dim]")


if __name__ == "__main__":
    main()
