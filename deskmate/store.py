"""Local storage: settings, sessions, schedules. Everything lives in ~/.deskmate (or $DESKMATE_HOME)."""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(os.environ.get("DESKMATE_HOME") or (Path.home() / ".deskmate"))
SESSIONS_DIR = DATA_DIR / "sessions"
SKILLS_DIR = DATA_DIR / "skills"
SETTINGS_FILE = DATA_DIR / "settings.json"
MEMORY_FILE = DATA_DIR / "memory.md"
SCHEDULES_FILE = DATA_DIR / "schedules.json"
MEETINGS_DIR = DATA_DIR / "meetings"
PROJECTS_DIR = DATA_DIR / "projects"
COMMANDS_DIR = DATA_DIR / "commands"

_lock = threading.RLock()
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_SETTINGS = {
    "providers": [
        {"id": "ollama", "name": "Ollama (local)", "type": "openai",
         "base_url": "http://localhost:11434/v1", "api_key": "", "model": ""},
        {"id": "lmstudio", "name": "LM Studio (local)", "type": "openai",
         "base_url": "http://localhost:1234/v1", "api_key": "", "model": ""},
        {"id": "openai", "name": "OpenAI-compatible API", "type": "openai",
         "base_url": "https://api.openai.com/v1", "api_key": "", "model": ""},
        {"id": "anthropic", "name": "Anthropic API", "type": "anthropic",
         "base_url": "https://api.anthropic.com", "api_key": "", "model": ""},
    ],
    "active_provider": "ollama",
    "default_workspace": str(Path.home() / "Deskmate"),
    "approval_mode": "ask",          # ask | auto
    "temperature": 0.3,
    "max_tokens": 4096,
    "max_steps": 200,                # per run; 0 = unlimited
    "context_tokens": 32000,         # model's context window; older history is compacted beyond ~75%
    "auto_continue": True,           # keep going while the checklist has open items
    "subagents": True,               # allow delegate_task helper agents
    "subagent_max_steps": 40,
    "use_tools": True,
    "desktop_enabled": True,
    "screenshot_after_action": True,
    "screenshot_max_width": 1280,
    "screenshot_monitor": "all",     # default screenshot: "all" monitors, or a monitor number
    "keep_screenshots": 3,           # how many recent images are sent to the model
    "searxng_url": "",               # optional; otherwise DuckDuckGo HTML is used
    "custom_instructions": "",
    "mcp_servers": {},               # same shape as Claude Desktop's "mcpServers"
    # voice & meetings
    "stt_engine": "local",           # local (faster-whisper) | api (OpenAI-compatible /audio/transcriptions)
    "stt_local_model": "small",      # tiny | base | small | medium | large-v3
    "stt_base_url": "https://api.openai.com/v1",
    "stt_api_key": "",
    "stt_model": "whisper-1",
    "stt_language": "",              # blank = auto-detect, or e.g. "en", "fr"
    "meeting_chunk_seconds": 30,
    "meetings_folder": "Meetings",   # inside the default workspace
    "meeting_keep_audio": True,      # keep the recording (compressed to Opus .ogg after transcription)
    "meeting_auto": "off",           # off | meeting_apps | any_mic | always
    "meeting_auto_summarize": False, # write notes automatically when an auto-recorded meeting ends
    "meeting_native_sources": "both",  # what auto-recorded meetings capture: both | mic | speakers
    "ambient_sources": "mic",        # what always-on mode captures
    # GitHub Copilot helper (uses your Copilot subscription via the official Copilot SDK)
    "copilot_enabled": False,
    "copilot_token": "",             # optional; otherwise the SDK uses your GitHub sign-in
    "copilot_model": "",
    "copilot_timeout": 900,
    # desktop app
    "close_to_tray": True,           # closing the window keeps Deskmate running in the tray
    "global_hotkey": True,           # Ctrl+Alt+Space shows Deskmate (Windows)
}


def ensure_dirs():
    for d in (DATA_DIR, SESSIONS_DIR, SKILLS_DIR, MEETINGS_DIR, PROJECTS_DIR, COMMANDS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    seeds = {
        "standup.md": "---\ndescription: Write my daily stand-up from recent files and notes\n---\n"
                      "Look at files changed in the workspace in the last day and any notes I mention, then write a short "
                      "stand-up: Yesterday / Today / Blockers. $ARGUMENTS\n",
        "review.md": "---\ndescription: Review a file or folder for problems and suggest fixes\n---\n"
                     "Review $ARGUMENTS carefully. List concrete problems (bugs, unclear writing, risks) ordered by "
                     "severity with exact locations, then propose fixes. Don't change files unless I ask.\n",
        "summarize.md": "---\ndescription: Summarize a document, page or folder\n---\n"
                        "Summarize $ARGUMENTS: 5 bullet TL;DR, then key details, numbers and open questions.\n",
    }
    if not any(COMMANDS_DIR.iterdir()):
        for name, body in seeds.items():
            (COMMANDS_DIR / name).write_text(body, encoding="utf-8")
    example = SKILLS_DIR / "example-skill" / "SKILL.md"
    if not any(SKILLS_DIR.iterdir()):
        example.parent.mkdir(parents=True, exist_ok=True)
        example.write_text(
            "---\nname: example-skill\ndescription: Shows the skill format. Use when the user asks how skills work.\n---\n\n"
            "# Example skill\n\nA skill is a folder with a SKILL.md. The first lines (frontmatter) give its name and a\n"
            "one-line description; the model sees that list and calls read_skill to load the full instructions\n"
            "when a task matches. Put any helper files next to SKILL.md.\n",
            encoding="utf-8")


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- settings
def load_settings():
    with _lock:
        saved = _read_json(SETTINGS_FILE, {})
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        s.update({k: v for k, v in saved.items() if k in DEFAULT_SETTINGS})
        if not s.get("providers"):
            s["providers"] = json.loads(json.dumps(DEFAULT_SETTINGS["providers"]))
        return s


def save_settings(new):
    with _lock:
        s = load_settings()
        for k, v in (new or {}).items():
            if k in DEFAULT_SETTINGS:
                s[k] = v
        for p in s["providers"]:
            if not p.get("id"):
                p["id"] = uuid.uuid4().hex[:8]
        _write_json(SETTINGS_FILE, s)
        return s


def get_provider(settings, pid=None):
    pid = pid or settings.get("active_provider")
    for p in settings["providers"]:
        if p.get("id") == pid:
            return p
    return settings["providers"][0] if settings["providers"] else None


# ---------------------------------------------------------------- sessions
def valid_id(i):
    return bool(i and _ID_RE.match(i))


def _session_path(sid):
    if not valid_id(sid):
        raise ValueError("bad session id")
    return SESSIONS_DIR / f"{sid}.json"


def new_session(workspace=None, title="New task", provider=None, model=None, project=None):
    settings = load_settings()
    proj = load_project(project) if project else None
    ws = workspace or (proj and proj.get("workspace")) or settings["default_workspace"]
    Path(ws).expanduser().mkdir(parents=True, exist_ok=True)
    now = time.time()
    s = {
        "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
        "title": title, "created": now, "updated": now,
        "workspace": str(Path(ws).expanduser().resolve()),
        "provider": provider or settings.get("active_provider"),
        "model": model or "",
        "messages": [], "todos": [], "auto_approve": False, "active_run": None,
        "project": proj["id"] if proj else None,
    }
    save_session(s)
    return s


def load_session(sid):
    with _lock:
        s = _read_json(_session_path(sid), None)
        if s is None:
            raise KeyError(sid)
        return s


def _prune_images(messages, keep=6):
    """Keep image data only on the most recent `keep` messages that have images (file size)."""
    seen = 0
    for m in reversed(messages):
        if m.get("images"):
            seen += 1
            if seen > keep:
                m["images"] = []
                m["images_omitted"] = True


def save_session(s):
    with _lock:
        s["updated"] = time.time()
        _prune_images(s.get("messages", []))
        _write_json(_session_path(s["id"]), s)


def list_sessions():
    out = []
    with _lock:
        for f in SESSIONS_DIR.glob("*.json"):
            s = _read_json(f, None)
            if not s:
                continue
            out.append({k: s.get(k) for k in ("id", "title", "created", "updated", "workspace", "active_run", "project", "scheduled")})
    out.sort(key=lambda x: x.get("updated") or 0, reverse=True)
    return out


def delete_session(sid):
    with _lock:
        p = _session_path(sid)
        if p.exists():
            p.unlink()


# ---------------------------------------------------------------- memory
def read_memory():
    try:
        return MEMORY_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def write_memory(text):
    MEMORY_FILE.write_text(text or "", encoding="utf-8")


# ---------------------------------------------------------------- schedules
def load_schedules():
    with _lock:
        return _read_json(SCHEDULES_FILE, [])


def save_schedules(items):
    with _lock:
        _write_json(SCHEDULES_FILE, items)


# ---------------------------------------------------------------- projects
def _project_path(pid):
    if not valid_id(pid):
        raise ValueError("bad project id")
    return PROJECTS_DIR / f"{pid}.json"


def list_projects():
    out = []
    with _lock:
        for f in PROJECTS_DIR.glob("*.json"):
            p = _read_json(f, None)
            if p:
                out.append(p)
    counts = {}
    for s in list_sessions():
        if s.get("project"):
            counts[s["project"]] = counts.get(s["project"], 0) + 1
    for p in out:
        p["task_count"] = counts.get(p["id"], 0)
    out.sort(key=lambda p: p.get("updated") or 0, reverse=True)
    return out


def load_project(pid):
    with _lock:
        p = _read_json(_project_path(pid), None)
        if p is None:
            raise KeyError(pid)
        return p


def save_project(data):
    """Create (no id) or update a project. Fields: name, description, instructions, workspace, memory."""
    import re as _re
    with _lock:
        now = time.time()
        if data.get("id"):
            p = load_project(data["id"])
        else:
            name = (data.get("name") or "New project").strip()
            slug = _re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:30] or "project"
            p = {"id": f"{slug}-{uuid.uuid4().hex[:5]}", "created": now, "name": name, "description": "",
                 "instructions": "", "memory": "",
                 "workspace": str(Path(load_settings()["default_workspace"]).expanduser() / "Projects" / name)}
        for k in ("name", "description", "instructions", "workspace", "memory"):
            if k in data and data[k] is not None:
                p[k] = data[k]
        p["workspace"] = str(Path(p["workspace"]).expanduser())
        Path(p["workspace"]).mkdir(parents=True, exist_ok=True)
        p["updated"] = now
        p.pop("task_count", None)
        _write_json(_project_path(p["id"]), p)
        return p


def delete_project(pid, delete_tasks=False):
    with _lock:
        for s in list_sessions():
            if s.get("project") == pid:
                if delete_tasks:
                    delete_session(s["id"])
                else:
                    full = load_session(s["id"])
                    full["project"] = None
                    save_session(full)
        p = _project_path(pid)
        if p.exists():
            p.unlink()
