"""Built-in tools: workspace files, shell, web, progress checklist, memory, skills, desktop control.
MCP connector tools are merged in by agent.py."""
import base64
import fnmatch
import html
import json
import os
import platform
import re
import subprocess
import time
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from . import desktop, store

MAX_OUT = 30000
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vs", "dist", "build", ".next"}
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


class ToolError(Exception):
    pass


def result(content, is_error=False, images=None):
    content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=1)
    if len(content) > MAX_OUT:
        content = content[:MAX_OUT] + f"\n…[truncated, {len(content) - MAX_OUT} more characters]"
    return {"content": content, "is_error": is_error, "images": images or []}


class Context:
    def __init__(self, workspace, session, settings, emit=None, cancel=None):
        self.root = Path(workspace).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.session = session
        self.settings = settings
        self.emit = emit or (lambda *a, **k: None)
        self.cancel = cancel

    def path(self, p, must_exist=False):
        p = Path(os.path.expanduser(str(p or ".")))
        full = (p if p.is_absolute() else self.root / p).resolve()
        if full != self.root and self.root not in full.parents:
            raise ToolError(f"'{p}' is outside the workspace folder ({self.root}). Ask the user to change the "
                            "workspace if you need it, or use run_command.")
        if must_exist and not full.exists():
            raise ToolError(f"'{p}' does not exist.")
        return full

    def rel(self, full):
        try:
            return str(Path(full).relative_to(self.root)) or "."
        except ValueError:
            return str(full)


# ---------------------------------------------------------------- files
def t_list_files(ctx, a):
    base = ctx.path(a.get("path") or ".", must_exist=True)
    if base.is_file():
        return result(f"{ctx.rel(base)} (file, {base.stat().st_size} bytes)")
    recursive = bool(a.get("recursive"))
    lines, count = [], 0
    def walk(d, depth):
        nonlocal count
        try:
            entries = sorted(d.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        except PermissionError:
            return
        for e in entries:
            if count >= 600:
                return
            count += 1
            ind = "  " * depth
            if e.is_dir():
                lines.append(f"{ind}{e.name}/")
                if recursive and depth < 4 and e.name not in SKIP_DIRS:
                    walk(e, depth + 1)
            else:
                try:
                    size = e.stat().st_size
                except OSError:
                    size = 0
                lines.append(f"{ind}{e.name}  ({_human(size)})")
    walk(base, 0)
    if count >= 600:
        lines.append("…(listing truncated at 600 entries)")
    return result(f"{ctx.rel(base)}/\n" + ("\n".join(lines) if lines else "(empty)"))


def _human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def _docx_text(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def t_read_file(ctx, a):
    p = ctx.path(a.get("path"), must_exist=True)
    if p.is_dir():
        raise ToolError("That is a folder; use list_files.")
    ext = p.suffix.lower()
    if ext in IMAGE_EXT:
        data = p.read_bytes()
        if len(data) > 5_000_000:
            raise ToolError("Image is larger than 5 MB.")
        return result(f"Image {ctx.rel(p)} ({_human(len(data))}) attached.",
                      images=[{"media_type": IMAGE_EXT[ext], "data": base64.b64encode(data).decode()}])
    if ext == ".docx":
        text = _docx_text(p)
    else:
        raw = p.read_bytes()
        if b"\x00" in raw[:8192]:
            return result(f"{ctx.rel(p)} is a binary file ({_human(len(raw))}). Use run_command with a suitable tool to inspect it.")
        text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    offset = max(1, int(a.get("offset") or 1))
    limit = int(a.get("limit") or 500)
    chunk = lines[offset - 1: offset - 1 + limit]
    body = "\n".join(f"{i:>5}\t{l}" for i, l in enumerate(chunk, start=offset))
    more = len(lines) - (offset - 1 + len(chunk))
    tail = f"\n…({more} more lines; call again with offset={offset + len(chunk)})" if more > 0 else ""
    return result(f"{ctx.rel(p)} — {len(lines)} lines\n{body}{tail}")


def t_write_file(ctx, a):
    p = ctx.path(a.get("path"))
    content = a.get("content")
    if content is None:
        raise ToolError("'content' is required.")
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(content, encoding="utf-8")
    ctx.emit("files_changed")
    return result(f"{'Overwrote' if existed else 'Created'} {ctx.rel(p)} ({len(content)} characters).")


def t_edit_file(ctx, a):
    p = ctx.path(a.get("path"), must_exist=True)
    old, new = a.get("old_text"), a.get("new_text")
    if old is None or new is None:
        raise ToolError("'old_text' and 'new_text' are required.")
    text = p.read_text(encoding="utf-8")
    n = text.count(old)
    if n == 0:
        raise ToolError("old_text was not found. Read the file again and copy the exact text, including whitespace.")
    if n > 1 and not a.get("replace_all"):
        raise ToolError(f"old_text occurs {n} times. Include more surrounding text, or set replace_all=true.")
    text = text.replace(old, new) if a.get("replace_all") else text.replace(old, new, 1)
    p.write_text(text, encoding="utf-8")
    ctx.emit("files_changed")
    return result(f"Edited {ctx.rel(p)} ({n if a.get('replace_all') else 1} replacement(s)).")


def t_search_files(ctx, a):
    base = ctx.path(a.get("path") or ".", must_exist=True)
    try:
        rx = re.compile(a.get("pattern") or "", re.IGNORECASE)
    except re.error as e:
        raise ToolError(f"Bad regex: {e}")
    glob = a.get("glob") or "*"
    hits = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fnmatch.fnmatch(fn, glob):
                continue
            fp = Path(dirpath) / fn
            if not a.get("pattern"):
                hits.append(ctx.rel(fp))
            else:
                try:
                    if fp.stat().st_size > 2_000_000:
                        continue
                    with open(fp, "r", encoding="utf-8", errors="strict") as f:
                        for ln, line in enumerate(f, 1):
                            if rx.search(line):
                                hits.append(f"{ctx.rel(fp)}:{ln}: {line.strip()[:200]}")
                                if len(hits) >= 300:
                                    break
                except (UnicodeDecodeError, OSError):
                    continue
            if len(hits) >= 300:
                break
        if len(hits) >= 300:
            break
    return result("\n".join(hits) if hits else "No matches.")


# ---------------------------------------------------------------- shell
def _decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        import locale
        return raw.decode(locale.getpreferredencoding(False) or "latin-1", "replace")


def t_run_command(ctx, a):
    import threading
    cmd = a.get("command")
    if not cmd:
        raise ToolError("'command' is required.")
    timeout = min(max(int(a.get("timeout_seconds") or 120), 1), 1800)
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, shell=True, cwd=str(ctx.root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, **kw)
    chunks = []
    reader = threading.Thread(target=lambda: chunks.extend(iter(lambda: proc.stdout.read(65536), b"")), daemon=True)
    reader.start()
    start, status = time.time(), None
    while proc.poll() is None:
        if ctx.cancel is not None and ctx.cancel.is_set():
            proc.kill(); status = "Stopped by the user."
            break
        if time.time() - start > timeout:
            proc.kill(); status = f"Timed out after {timeout}s (the process was stopped)."
            break
        time.sleep(0.1)
    reader.join(timeout=5)
    out = _decode(b"".join(chunks)).strip() or "(no output)"
    ctx.emit("files_changed")
    if status:
        return result(f"{status}\n{out}", is_error=True)
    return result(f"exit code {proc.returncode}\n{out}", is_error=proc.returncode != 0)


# ---------------------------------------------------------------- web
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "header", "footer"}

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.title, self._in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            if href and href.startswith("http"):
                self.out.append(" [")
                self._href = href
            else:
                self._href = None

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if tag == "a" and getattr(self, "_href", None):
            self.out.append(f"]({self._href}) ")
            self._href = None

    def handle_data(self, d):
        if self._in_title:
            self.title += d
        if not self.skip:
            self.out.append(d)

    def text(self):
        t = "".join(self.out)
        t = re.sub(r"[ \t]+", " ", t)
        return re.sub(r"\n\s*\n+", "\n\n", t).strip()


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    from .providers import _ssl_ctx
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
        return r.read(3_000_000), r.headers.get("Content-Type", ""), r.geturl()


def t_fetch_url(ctx, a):
    url = a.get("url") or ""
    if not re.match(r"^https?://", url):
        raise ToolError("Only http(s) URLs are supported.")
    try:
        raw, ctype, final = _http_get(url)
    except Exception as e:
        raise ToolError(f"Could not fetch {url}: {e}")
    if "html" in ctype or raw[:200].lstrip().lower().startswith((b"<!doctype", b"<html")):
        p = _Text()
        p.feed(raw.decode("utf-8", "replace"))
        return result(f"# {p.title.strip()}\nURL: {final}\n\n{p.text()}")
    if ctype.startswith("image/") and len(raw) < 5_000_000:
        return result(f"Image from {final}", images=[{"media_type": ctype.split(";")[0], "data": base64.b64encode(raw).decode()}])
    return result(f"URL: {final}\nContent-Type: {ctype}\n\n" + raw.decode("utf-8", "replace"))


def t_web_search(ctx, a):
    q = (a.get("query") or "").strip()
    if not q:
        raise ToolError("'query' is required.")
    sx = (ctx.settings.get("searxng_url") or "").strip()
    try:
        if sx:
            raw, _, _ = _http_get(sx.rstrip("/") + "/search?format=json&q=" + urllib.parse.quote(q))
            data = json.loads(raw)
            items = [(r.get("title"), r.get("url"), r.get("content")) for r in data.get("results", [])[:10]]
        else:
            raw, _, _ = _http_get("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(q))
            page = raw.decode("utf-8", "replace")
            items = []
            for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=class="result__a"|$)', page, re.S):
                href, title, rest = m.groups()
                if "uddg=" in href:
                    href = urllib.parse.unquote(re.search(r"uddg=([^&]+)", href).group(1))
                sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', rest, re.S)
                clean = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()
                items.append((clean(title), href, clean(sn.group(1) if sn else "")))
                if len(items) >= 10:
                    break
    except Exception as e:
        raise ToolError(f"Search failed: {e}. Try fetch_url on a specific site instead.")
    if not items:
        return result("No results (the search page may have blocked the request). Try different words or fetch_url.")
    return result("\n\n".join(f"{i}. {t}\n   {u}\n   {s}" for i, (t, u, s) in enumerate(items, 1)))


# ---------------------------------------------------------------- progress, memory, skills
def t_update_todos(ctx, a):
    todos = a.get("todos")
    if not isinstance(todos, list):
        raise ToolError("'todos' must be a list.")
    clean = []
    for t in todos:
        if isinstance(t, str):
            t = {"content": t, "status": "pending"}
        st = t.get("status") if t.get("status") in ("pending", "in_progress", "completed") else "pending"
        clean.append({"content": str(t.get("content") or t.get("task") or "")[:300], "status": st})
    ctx.session["todos"] = clean
    ctx.emit("todos", todos=clean)
    done = sum(1 for t in clean if t["status"] == "completed")
    return result(f"Checklist updated ({done}/{len(clean)} done).")


def t_remember(ctx, a):
    note = (a.get("note") or "").strip()
    if not note:
        raise ToolError("'note' is required.")
    if a.get("scope") == "project" and ctx.session.get("project"):
        p = store.load_project(ctx.session["project"])
        mem = p.get("memory") or ""
        store.save_project({"id": p["id"], "memory": (mem.rstrip() + "\n" if mem.strip() else "") + f"- {note}"})
        return result(f"Saved to the project's memory ({p['name']}).")
    mem = store.read_memory()
    store.write_memory((mem.rstrip() + "\n" if mem.strip() else "") + f"- {note}\n")
    return result("Saved to memory.")


def list_skills():
    skills = []
    if not store.SKILLS_DIR.exists():
        return skills
    for d in sorted(store.SKILLS_DIR.iterdir()):
        f = d / "SKILL.md"
        if not f.is_file():
            continue
        txt = f.read_text(encoding="utf-8", errors="replace")
        name, desc = d.name, ""
        fm = re.match(r"^---\s*\n(.*?)\n---", txt, re.S)
        if fm:
            for line in fm.group(1).splitlines():
                if line.lower().startswith("name:"):
                    name = line.split(":", 1)[1].strip() or name
                elif line.lower().startswith("description:"):
                    desc = line.split(":", 1)[1].strip()
        skills.append({"name": name, "folder": d.name, "description": desc, "path": str(d)})
    return skills


def t_read_skill(ctx, a):
    want = (a.get("name") or "").strip().lower()
    for s in list_skills():
        if want in (s["name"].lower(), s["folder"].lower()):
            d = Path(s["path"])
            files = [str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()]
            body = (d / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            return result(f"Skill folder: {d}\nFiles: {', '.join(files)}\n\n{body}")
    raise ToolError(f"No skill named '{a.get('name')}'.")


# ---------------------------------------------------------------- desktop
def t_computer(ctx, a):
    if not ctx.settings.get("desktop_enabled", True):
        raise ToolError("Desktop control is turned off in Settings.")
    ok, why = desktop.available()
    if not ok:
        raise ToolError(why)
    out = desktop.perform(a, ctx.settings)
    return result(out["text"], images=out.get("images"))


DESKTOP_SAFE = {"screenshot", "cursor_position", "wait", "screen_size", "list_monitors", "zoom"}

# ---------------------------------------------------------------- registry
def _schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


BUILTIN = [
    {"name": "list_files", "fn": t_list_files, "approval": False,
     "description": "List files and folders in the workspace or a subfolder.",
     "parameters": _schema({"path": {"type": "string", "description": "Folder relative to the workspace. Default '.'"},
                            "recursive": {"type": "boolean", "description": "Include subfolders (up to 4 levels)."}})},
    {"name": "read_file", "fn": t_read_file, "approval": False,
     "description": "Read a text file (with line numbers), a .docx, or an image in the workspace.",
     "parameters": _schema({"path": {"type": "string"},
                            "offset": {"type": "integer", "description": "First line to read (1-based)."},
                            "limit": {"type": "integer", "description": "Max lines (default 500)."}}, ["path"])},
    {"name": "write_file", "fn": t_write_file, "approval": True,
     "description": "Create or overwrite a text file in the workspace. Parent folders are created.",
     "parameters": _schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"])},
    {"name": "edit_file", "fn": t_edit_file, "approval": True,
     "description": "Replace exact text in a file. old_text must match exactly once unless replace_all is true.",
     "parameters": _schema({"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"},
                            "replace_all": {"type": "boolean"}}, ["path", "old_text", "new_text"])},
    {"name": "search_files", "fn": t_search_files, "approval": False,
     "description": "Search file contents with a regex (case-insensitive), or list files matching a glob when pattern is empty.",
     "parameters": _schema({"pattern": {"type": "string"}, "path": {"type": "string"},
                            "glob": {"type": "string", "description": "Filename filter like '*.py'."}})},
    {"name": "run_command", "fn": t_run_command, "approval": True,
     "description": "Run a shell command in the workspace folder and return its output. Use it for scripts, "
                    "git, converting files, installing packages, or opening apps.",
     "parameters": _schema({"command": {"type": "string"},
                            "timeout_seconds": {"type": "integer", "description": "Default 120, max 1800."}}, ["command"])},
    {"name": "web_search", "fn": t_web_search, "approval": False,
     "description": "Search the web. Returns titles, URLs and snippets.",
     "parameters": _schema({"query": {"type": "string"}}, ["query"])},
    {"name": "fetch_url", "fn": t_fetch_url, "approval": False,
     "description": "Download a web page and return its readable text (or an image).",
     "parameters": _schema({"url": {"type": "string"}}, ["url"])},
    {"name": "update_todos", "fn": t_update_todos, "approval": False,
     "description": "Set the task checklist shown to the user. Use it for any task with 3+ steps; send the full "
                    "list each time and mark items in_progress/completed as you go.",
     "parameters": _schema({"todos": {"type": "array", "items": _schema(
         {"content": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]}},
         ["content", "status"])}}, ["todos"])},
    {"name": "remember", "fn": t_remember, "approval": False,
     "description": "Save a durable fact or preference about the user to long-term memory (only when the user "
                    "asks you to remember something, or states a lasting preference).",
     "parameters": _schema({"note": {"type": "string"},
                            "scope": {"type": "string", "enum": ["user", "project"],
                                      "description": "'project' saves to the current project's memory."}}, ["note"])},
    {"name": "read_skill", "fn": t_read_skill, "approval": False,
     "description": "Load the full instructions of a skill listed in the system prompt.",
     "parameters": _schema({"name": {"type": "string"}}, ["name"])},
    {"name": "computer", "fn": t_computer,
     "approval": lambda a: (a.get("action") or "") not in DESKTOP_SAFE,
     "description": "See and control the user's desktop across all monitors: screenshots (monitor=0 for all screens, "
                    "or 1..n for one), zoom into a region for detail, move/click the mouse, type, press keys, scroll, drag. "
                    "Coordinates are always pixels in the most recent screenshot. Take a screenshot first, then act; "
                    "check the screenshot returned after each action. Prefer files/shell tools when they can do the job.",
     "parameters": _schema({
         "action": {"type": "string", "enum": ["screenshot", "zoom", "list_monitors", "click", "double_click",
                                               "triple_click", "right_click", "middle_click", "move", "drag", "type",
                                               "key", "scroll", "wait", "cursor_position"]},
         "monitor": {"type": "integer", "description": "For screenshot: 0 = all monitors, 1..n = one monitor."},
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "to_x": {"type": "integer", "description": "drag end / zoom rectangle corner x"},
         "to_y": {"type": "integer", "description": "drag end / zoom rectangle corner y"},
         "text": {"type": "string", "description": "Text for 'type'."},
         "keys": {"type": "string", "description": "For 'key': a key or combo like 'enter', 'ctrl+s', 'alt+tab', 'win'."},
         "amount": {"type": "integer", "description": "Scroll clicks; positive=up, negative=down."},
         "seconds": {"type": "number", "description": "For 'wait'."}}, ["action"])},
]


def builtin_tools(settings):
    tools = list(BUILTIN)
    if not settings.get("desktop_enabled", True):
        tools = [t for t in tools if t["name"] != "computer"]
    return tools


def needs_approval(tool, args):
    ap = tool.get("approval", True)
    return ap(args) if callable(ap) else bool(ap)


def system_info():
    return f"{platform.system()} {platform.release()} ({platform.machine()})"
