"""Skills: folders with a SKILL.md (and optional scripts) that teach Jarvis how to do a job well.

    skills/
      code-review/
        SKILL.md              <- name + one-line description, then the instructions
        scripts/              <- optional helper scripts (.py or .ps1)
      _proposed/              <- skills Jarvis suggests; NOT active until you approve them
      _archive/               <- old versions kept when a skill is replaced or removed

Jarvis only sees each skill's one-line description. It loads the full instructions (load_skill)
when a task matches. This file has no UI code: main.py and tools/skill_tools.py use it.
"""
import difflib
import json
import re
import shutil
import shlex
import sys
from datetime import datetime

from core.config import ROOT
from memory import safety

SKILLS_DIR = ROOT / "skills"

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")  # also stops "../" tricks in folder names
SCRIPT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}\.(py|ps1)$")
MAX_SKILL_CHARS = 20000
MAX_SCRIPT_BYTES = 20000


def proposed_dir():
    return SKILLS_DIR / "_proposed"


def archive_dir():
    return SKILLS_DIR / "_archive"


def valid_name(name):
    return bool(NAME_RE.match(name or ""))


# ---------- reading SKILL.md files ----------

def parse_skill_file(text):
    """Split a SKILL.md into (settings, instructions). Settings are the 'key: value' lines
    between the two '---' lines at the top."""
    meta, body = {}, text
    if text.startswith("---"):
        lines = text.splitlines()
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is not None:
            for line in lines[1:end]:
                if ":" in line:
                    key, value = line.split(":", 1)
                    meta[key.strip().lower()] = value.strip()
            body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body


def build_skill_file(name, description, instructions):
    description = " ".join(description.split())
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{instructions.strip()}\n"


def _scripts_in(folder):
    scripts = folder / "scripts"
    return sorted(p.name for p in scripts.iterdir() if p.is_file()) if scripts.is_dir() else []


def list_skills():
    """Active skills: [{name, description, scripts}]."""
    found = []
    if not SKILLS_DIR.is_dir():
        return found
    for folder in sorted(SKILLS_DIR.iterdir()):
        skill_file = folder / "SKILL.md"
        if not folder.is_dir() or folder.name.startswith("_") or not skill_file.is_file():
            continue
        meta, _body = parse_skill_file(skill_file.read_text(encoding="utf-8", errors="replace"))
        found.append({"name": folder.name, "description": meta.get("description", ""), "scripts": _scripts_in(folder)})
    return found


def get_skill(name):
    """(settings, instructions, scripts) for an active skill, or None."""
    if not valid_name(name):
        return None
    skill_file = SKILLS_DIR / name / "SKILL.md"
    if not skill_file.is_file():
        return None
    meta, body = parse_skill_file(skill_file.read_text(encoding="utf-8", errors="replace"))
    return meta, body, _scripts_in(SKILLS_DIR / name)


def prompt_block():
    """The skills section added to Jarvis's instructions each turn: the active skills, plus the
    proposals still waiting for approval. It is read fresh from disk every turn, because the user
    approves, rejects and removes skills with commands Jarvis never sees."""
    active = list_skills()
    waiting = list_proposals()
    if not active and not waiting:
        return ""
    text = ""
    if active:
        lines = []
        for s in active:
            extra = f" [scripts: {', '.join(s['scripts'])}]" if s["scripts"] else ""
            lines.append(f"- {s['name']}: {s['description']}{extra}")
        text += (
            "\n\nSkills you have (step-by-step know-how approved by the user). When a task matches one, call "
            "load_skill with its name FIRST and follow it:\n" + "\n".join(lines)
        )
    else:
        text += "\n\nYou have no active skills right now."
    if waiting:
        names = ", ".join(f"{p['name']} ({'change' if p['kind'] == 'improvement' else 'new'})" for p in waiting)
        text += f"\n\nSkill proposals waiting for the user's approval (NOT active, do not use them): {names}"
    text += (
        "\n\nThese skill lists are the current truth. The user can approve, reject or remove skills with commands "
        "you do not see, so trust these lists over anything said earlier in this conversation."
    )
    return text


# ---------- proposals (nothing goes live until the user approves) ----------

def save_proposal(name, description, instructions, reason):
    """Returns (status, detail). status: saved | invalid | blocked. For 'saved', detail is
    'new' or 'improvement'."""
    name = (name or "").strip().lower()
    if not valid_name(name):
        return "invalid", "the skill name must be lowercase letters, numbers and dashes (e.g. 'weekly-report')"
    if not " ".join((description or "").split()):
        return "invalid", "the description is empty"
    if not (instructions or "").strip():
        return "invalid", "the instructions are empty"
    if len(instructions) > MAX_SKILL_CHARS:
        return "invalid", f"the instructions are too long (limit {MAX_SKILL_CHARS} characters)"

    text = build_skill_file(name, description, instructions)
    problem = safety.check(text + " " + (reason or ""))
    if problem:
        return "blocked", problem

    kind = "improvement" if (SKILLS_DIR / name / "SKILL.md").is_file() else "new"
    folder = proposed_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    info = {"kind": kind, "reason": " ".join((reason or "").split())[:500], "created": datetime.now().isoformat(timespec="seconds")}
    (folder / "proposal.json").write_text(json.dumps(info), encoding="utf-8")
    return "saved", kind


def add_proposal_script(skill, filename, content):
    """Attach a helper script to a pending proposal. Returns (status, detail)."""
    skill = (skill or "").strip().lower()
    folder = proposed_dir() / skill
    if not valid_name(skill) or not (folder / "SKILL.md").is_file():
        return "invalid", "there is no pending proposal with that name; call propose_skill first"
    if not SCRIPT_RE.match(filename or ""):
        return "invalid", "the script file name must look like 'my_script.py' or 'my_script.ps1'"
    if len((content or "").encode("utf-8")) > MAX_SCRIPT_BYTES:
        return "invalid", f"the script is too big (limit {MAX_SCRIPT_BYTES} bytes)"
    problem = safety.check(content)
    if problem:
        return "blocked", problem
    (folder / "scripts").mkdir(exist_ok=True)
    (folder / "scripts" / filename).write_text(content, encoding="utf-8")
    return "saved", filename


def _proposal_info(folder):
    try:
        return json.loads((folder / "proposal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"kind": "new", "reason": "", "created": ""}


def list_proposals():
    found = []
    if not proposed_dir().is_dir():
        return found
    for folder in sorted(proposed_dir().iterdir()):
        if folder.is_dir() and (folder / "SKILL.md").is_file():
            info = _proposal_info(folder)
            found.append({"name": folder.name, "kind": info["kind"], "reason": info["reason"],
                          "created": info["created"], "scripts": _scripts_in(folder)})
    return found


def proposal_text(name):
    """Everything the user needs to review before approving: the full text of the skill,
    every script, and (for an improvement) what changed compared with the current version."""
    folder = proposed_dir() / name
    if not valid_name(name) or not (folder / "SKILL.md").is_file():
        return None
    info = _proposal_info(folder)
    new_text = (folder / "SKILL.md").read_text(encoding="utf-8")
    parts = [
        f"PROPOSED SKILL: {name}   ({'a change to an existing skill' if info['kind'] == 'improvement' else 'a new skill'})",
        f"Why: {info['reason'] or '(no reason given)'}",
        "", "----- SKILL.md (full text) -----", new_text.rstrip(),
    ]
    for script in _scripts_in(folder):
        code = (folder / "scripts" / script).read_text(encoding="utf-8", errors="replace")
        parts += ["", f"----- script: {script} (it can only run if you approve each run) -----", code.rstrip()]
    live = SKILLS_DIR / name / "SKILL.md"
    if live.is_file():
        diff = difflib.unified_diff(
            live.read_text(encoding="utf-8").splitlines(), new_text.splitlines(),
            "current", "proposed", lineterm="", n=2,
        )
        parts += ["", "----- what changes compared with the current version -----", "\n".join(diff) or "(no difference)"]
    return "\n".join(parts)


def approve_proposal(name):
    """Make a proposal live. An existing skill is archived first so you can always go back.
    Returns (ok, kind_or_message)."""
    src = proposed_dir() / name
    if not valid_name(name) or not (src / "SKILL.md").is_file():
        return False, "there is no pending proposal with that name"
    kind = _proposal_info(src)["kind"]
    dest = SKILLS_DIR / name
    if dest.exists():
        _archive(dest)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "SKILL.md", dest / "SKILL.md")
    if (src / "scripts").is_dir():
        (dest / "scripts").mkdir(exist_ok=True)
        for script in (src / "scripts").iterdir():
            shutil.copy2(script, dest / "scripts" / script.name)
    shutil.rmtree(src)
    return True, kind


def reject_proposal(name):
    folder = proposed_dir() / name
    if not valid_name(name) or not folder.is_dir():
        return False
    shutil.rmtree(folder)
    return True


def remove_skill(name):
    """Take a skill out of use (it is moved to skills/_archive, not destroyed)."""
    folder = SKILLS_DIR / name
    if not valid_name(name) or not (folder / "SKILL.md").is_file():
        return False
    _archive(folder)
    shutil.rmtree(folder)
    return True


def _archive(folder):
    target = archive_dir() / f"{folder.name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(folder, target)


# ---------- skill scripts ----------

def script_command(skill, script, args_text=""):
    """The exact command for running an ACTIVE skill's script. Raises ValueError if it is not allowed.
    No shell is involved, so odd characters in the arguments cannot trigger extra commands."""
    if not valid_name(skill) or not SCRIPT_RE.match(script or ""):
        raise ValueError("invalid skill or script name")
    path = SKILLS_DIR / skill / "scripts" / script
    if not path.is_file():
        raise ValueError(f"skill '{skill}' has no script called '{script}'")
    args = [a.strip('"') for a in shlex.split(args_text or "", posix=False)]
    if script.endswith(".py"):
        return [sys.executable, str(path), *args]
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), *args]
