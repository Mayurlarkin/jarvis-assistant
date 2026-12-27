"""Skill tools: load a skill, propose a new one or an improvement, run a skill's script.
Proposals are only saved to skills/_proposed/. They do nothing until you approve them
with /approve. Running a script always asks for your confirmation."""
import subprocess

from rich.console import Console
from rich.markup import escape

from core import skills
from core.config import allowed_folders
from core.safe_env import clean_env
from memory import get_store
from tools import tool

console = Console()
SCRIPT_TIMEOUT_SECONDS = 60
MAX_OUTPUT_CHARS = 4000


def _preview_script(args):
    """Shown in the confirmation prompt: the exact command that would run."""
    cmd = skills.script_command(args.get("skill"), args.get("script"), args.get("args", ""))
    return "runs: " + " ".join(cmd)


@tool(
    "load_skill",
    "Read the full step-by-step instructions of one of your skills. Do this before starting a task that a skill covers.",
    {"name": {"type": "string", "description": "The skill name, as listed in your skills"}},
)
def load_skill(name):
    found = skills.get_skill(name)
    if not found:
        names = ", ".join(s["name"] for s in skills.list_skills()) or "none"
        return f"Error: there is no skill called '{name}'. Available skills: {names}"
    _meta, body, scripts = found
    text = f"SKILL: {name}\n\n{body}"
    if scripts:
        text += f"\n\nScripts of this skill (run them with run_skill_script, the user must approve each run): {', '.join(scripts)}"
    return text


@tool(
    "propose_skill",
    "Propose a NEW skill, or an IMPROVED version of an existing one (use the same name and send the complete new "
    "instructions). The user must approve it before it becomes active. Use it when you finish a multi-step task the user "
    "is likely to repeat, notice them repeating a similar request, or learn a better method from a correction.",
    {
        "name": {"type": "string", "description": "Lowercase letters, numbers and dashes, e.g. 'weekly-report'"},
        "description": {"type": "string", "description": "One line: what the skill does and when to use it"},
        "instructions": {"type": "string", "description": "The complete step-by-step instructions, in markdown"},
        "reason": {"type": "string", "description": "One or two sentences: why this skill or change is worth having"},
    },
)
def propose_skill(name, description, instructions, reason):
    status, detail = skills.save_proposal(name, description, instructions, reason)
    if status == "saved":
        label = "improvement to an existing skill" if detail == "improvement" else "new skill"
        console.print(f"[cyan]Skill proposal saved:[/] {escape(name)} ({label}). Review it with /proposals")
        return (
            f"Proposal saved ({label}). It is NOT active. Tell the user in one short sentence that they can review it "
            f"with /proposals and approve it with /approve {name}."
        )
    if status == "blocked":
        console.print(f"[yellow]Proposal not saved:[/] it looks like it contains {escape(detail)}.")
        return f"NOT saved: the text looks like it contains {detail}. Never put secrets in a skill."
    return f"Not saved: {detail}"


@tool(
    "propose_skill_script",
    "Attach a small helper script (.py or .ps1) to a skill proposal you already made with propose_skill. The user reviews "
    "it before approving, and must approve every run of it later.",
    {
        "skill": {"type": "string", "description": "The proposed skill's name"},
        "filename": {"type": "string", "description": "e.g. 'summarise.py'"},
        "content": {"type": "string", "description": "The complete script"},
    },
)
def propose_skill_script(skill, filename, content):
    status, detail = skills.add_proposal_script(skill, filename, content)
    if status == "saved":
        console.print(f"[cyan]Script added to proposal[/] {escape(skill)}: {escape(detail)}")
        return f"Script {detail} attached to the proposal. It is NOT active until the user approves the skill."
    if status == "blocked":
        console.print(f"[yellow]Script not saved:[/] it looks like it contains {escape(detail)}.")
        return f"NOT saved: the script looks like it contains {detail}. Never put secrets in a script."
    return f"Not saved: {detail}"


@tool(
    "run_skill_script",
    "Run a helper script that belongs to one of your active skills. Only scripts listed with the skill can run. "
    "The user must approve each run. Use an empty string for args if there are none.",
    {
        "skill": {"type": "string", "description": "The skill name"},
        "script": {"type": "string", "description": "The script file name, e.g. 'position_size.py'"},
        "args": {"type": "string", "description": "Command-line arguments as one string (may be empty)"},
    },
    preview=_preview_script,
)
def run_skill_script(skill, script, args=""):
    cmd = skills.script_command(skill, script, args)
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=SCRIPT_TIMEOUT_SECONDS, cwd=allowed_folders()[0], env=clean_env(),
        )
    except subprocess.TimeoutExpired:
        return f"Error: the script took longer than {SCRIPT_TIMEOUT_SECONDS} seconds and was stopped."
    output = (result.stdout + result.stderr).strip()
    return (output or "(no output)")[:MAX_OUTPUT_CHARS]


@tool(
    "review_lessons",
    "List the lessons saved in memory together with the names of the current skills, so you can spot lessons that "
    "suggest a new skill or an improvement to one.",
    {},
)
def review_lessons():
    lessons = get_store().list("lesson")
    names = ", ".join(s["name"] for s in skills.list_skills()) or "none"
    waiting = ", ".join(f"{p['name']} ({p['kind']})" for p in skills.list_proposals()) or "none"
    state = (
        f"Current active skills: {names}\nProposals waiting for approval (not active): {waiting}\n"
        "(This is the live state. The user may have approved, rejected or removed skills since earlier in the chat.)"
    )
    if not lessons:
        return f"No lessons are saved yet.\n{state}"
    lines = [f"#{m['id']} {m['content']}" for m in lessons[-60:]]
    return "Saved lessons:\n" + "\n".join(lines) + f"\n\n{state}"
