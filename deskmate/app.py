"""HTTP server: serves the UI and a small JSON API. Binds to 127.0.0.1 only; no accounts, no sign-in."""
import json
import mimetypes
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import agent, catalog, desktop, mcp, meetings, providers, recorder, scheduler, store, tools, transcribe

STATIC = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "static"
PORT = 8765
FROZEN = bool(getattr(sys, "frozen", False))
# Filled in by the desktop shell (gui.py): show, pick_folder, open_browser, autostart_get/set, notify.
UI_HOOKS = {}
SERVER = None


class Handler(BaseHTTPRequestHandler):
    server_version = "Deskmate/1.0"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------ helpers
    def _allowed(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return False
        origin = self.headers.get("Origin")
        if origin:
            o = urllib.parse.urlparse(origin)
            if o.hostname not in ("127.0.0.1", "localhost") or (o.port or 80) != self.server.server_port:
                return False
        return True

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, msg, code=400):
        self._json({"error": msg}, code)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        return raw

    def _jbody(self):
        raw = self._body()
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return {}

    def _file(self, path, download=False):
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            return self._err("not found", 404)
        ctype = mimetypes.guess_type(str(path))[0] or ("audio/ogg" if path.suffix == ".ogg" else "application/octet-stream")
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if rng and (rng.group(1) or rng.group(2)):
            total = len(data)
            start = int(rng.group(1)) if rng.group(1) else max(0, total - int(rng.group(2)))
            end = int(rng.group(2)) if rng.group(1) and rng.group(2) else total - 1
            end = min(end, total - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            self.wfile.write(data[start:end + 1])
            return
        self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(path.name)}")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------ routing
    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_DELETE(self):
        self._route("DELETE")

    def do_PATCH(self):
        self._route("PATCH")

    def _route(self, method):
        if not self._allowed():
            return self._err("forbidden", 403)
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        path = u.path
        try:
            for m, pattern, fn in ROUTES:
                if m != method:
                    continue
                mt = re.fullmatch(pattern, path)
                if mt:
                    return fn(self, q, *mt.groups())
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._file(STATIC / "index.html")
                if path.startswith("/static/"):
                    target = (STATIC / path[len("/static/"):]).resolve()
                    if STATIC.resolve() in target.parents:
                        return self._file(target)
            self._err("not found", 404)
        except KeyError:
            self._err("not found", 404)
        except (ValueError, tools.ToolError, RuntimeError) as e:
            self._err(str(e), 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                self._err(f"{type(e).__name__}: {e}", 500)
            except Exception:
                pass


# ---------------------------------------------------------------- handlers
def h_state(h, q):
    s = store.load_settings()
    ok, why = desktop.available()
    from . import copilot_agent
    cok, cwhy = copilot_agent.available()
    h._json({"settings": s, "desktop": {"available": ok, "reason": why}, "os": tools.system_info(),
             "copilot": {"available": cok, "reason": cwhy},
             "app_mode": "show" in UI_HOOKS, "frozen": FROZEN,
             "autostart": UI_HOOKS["autostart_get"]() if "autostart_get" in UI_HOOKS else None,
             "data_dir": str(store.DATA_DIR), "skills_dir": str(store.SKILLS_DIR)})


def h_save_settings(h, q):
    data = h._jbody()
    old = store.load_settings().get("mcp_servers")
    s = store.save_settings(data)
    if s.get("mcp_servers") != old:
        mcp.MANAGER.reload(s.get("mcp_servers"))
    h._json({"settings": s})


def h_models(h, q):
    s = store.load_settings()
    if h.command == "POST":
        p = h._jbody().get("provider")
        if not isinstance(p, dict) or not p.get("base_url"):
            return h._err("provider with base_url required")
        p.setdefault("type", "openai")
    else:
        p = next((x for x in s["providers"] if x["id"] == q.get("provider")), None)
    if not p:
        return h._err("unknown provider")
    try:
        h._json({"models": providers.list_models(p)})
    except providers.ModelError as e:
        h._err(str(e), 502)


def h_sessions(h, q):
    h._json({"sessions": store.list_sessions()})


def h_new_session(h, q):
    d = h._jbody()
    h._json(store.new_session(workspace=d.get("workspace") or None, provider=d.get("provider"), model=d.get("model"),
                              project=d.get("project") or None))


def h_get_session(h, q, sid):
    h._json(store.load_session(sid))


def h_patch_session(h, q, sid):
    d = h._jbody()
    s = store.load_session(sid)
    if "project" in d:
        s["project"] = d["project"] or None
        if d["project"] and not d.get("workspace"):
            s["workspace"] = store.load_project(d["project"])["workspace"]
    for k in ("title", "provider", "model", "auto_approve"):
        if k in d:
            s[k] = d[k]
    if d.get("workspace"):
        p = Path(d["workspace"]).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        s["workspace"] = str(p.resolve())
    store.save_session(s)
    h._json(s)


def h_delete_session(h, q, sid):
    s = store.load_session(sid)
    r = agent.get_run(s.get("active_run") or "")
    if r:
        r.stop()
    store.delete_session(sid)
    h._json({"ok": True})


def h_run(h, q, sid):
    d = h._jbody()
    text = (d.get("message") or "").strip()
    if not text:
        return h._err("empty message")
    cur = agent.active_run(sid)
    if cur and cur.post(text, d.get("attachments") or []):
        return h._json({"run_id": cur.id, "queued": True})
    run = agent.start_run(sid, text, d.get("attachments") or [])
    h._json({"run_id": run.id})


def h_upload(h, q, sid):
    s = store.load_session(sid)
    name = os.path.basename(urllib.parse.unquote(h.headers.get("X-Filename") or "upload.bin")) or "upload.bin"
    ctx = tools.Context(s["workspace"], s, {})
    dest = ctx.path(name)
    stem, ext, i = dest.stem, dest.suffix, 1
    while dest.exists():
        dest = dest.with_name(f"{stem} ({i}){ext}")
        i += 1
    dest.write_bytes(h._body())
    h._json({"name": dest.name})


def h_events(h, q, rid):
    run = agent.get_run(rid)
    if not run:
        return h._err("run not found", 404)
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream")
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    pos = int(q.get("from") or 0)
    try:
        while True:
            evs, done = run.events_since(pos)
            for e in evs:
                h.wfile.write(b"data: " + json.dumps(e, ensure_ascii=False).encode("utf-8") + b"\n\n")
            pos += len(evs)
            if not evs:
                h.wfile.write(b": ping\n\n")
            h.wfile.flush()
            if done and pos >= len(run.events):
                break
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass


def h_approve(h, q, rid):
    run = agent.get_run(rid)
    if not run:
        return h._err("run not found", 404)
    d = h._jbody()
    run.decide(d.get("call_id"), d.get("decision") or "deny")
    h._json({"ok": True})


def h_stop(h, q, rid):
    run = agent.get_run(rid)
    if run:
        run.stop()
    h._json({"ok": True})


def _ctx_for(q):
    s = store.load_session(q.get("session"))
    return tools.Context(s["workspace"], s, {})


def h_files(h, q):
    ctx = _ctx_for(q)
    base = ctx.path(q.get("path") or ".", must_exist=True)
    items = []
    for e in sorted(base.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))[:500]:
        try:
            st = e.stat()
        except OSError:
            continue
        items.append({"name": e.name, "dir": e.is_dir(), "size": st.st_size, "mtime": st.st_mtime,
                      "path": ctx.rel(e)})
    h._json({"root": str(ctx.root), "path": ctx.rel(base), "items": items})


def h_file(h, q):
    ctx = _ctx_for(q)
    h._file(ctx.path(q.get("path"), must_exist=True), download=q.get("download") == "1")


def _open_native(target):
    target = str(target)
    if sys.platform.startswith("win"):
        os.startfile(target)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def h_open(h, q):
    d = h._jbody()
    if d.get("path_abs"):
        target = Path(d["path_abs"]).expanduser()
        if not target.is_dir():
            return h._err("That folder doesn't exist yet. Save the project first.")
    elif d.get("data_dir"):
        target = store.DATA_DIR / (d.get("sub") or "")
    else:
        ctx = _ctx_for({"session": d.get("session")})
        target = ctx.path(d.get("path") or ".", must_exist=True)
    _open_native(target)
    h._json({"ok": True})


def h_pick_folder(h, q):
    if "pick_folder" in UI_HOOKS:
        try:
            return h._json({"path": UI_HOOKS["pick_folder"]() or ""})
        except Exception as e:
            return h._json({"error": f"Folder picker failed: {e}"})
    result = {}

    def pick():
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            result["path"] = filedialog.askdirectory(title="Choose a workspace folder for Deskmate") or ""
            root.destroy()
        except Exception as e:
            result["error"] = f"Folder picker unavailable ({e}). Type the path instead."

    t = threading.Thread(target=pick)
    t.start()
    t.join(600)
    h._json(result)


def h_memory_get(h, q):
    h._json({"memory": store.read_memory()})


def h_memory_set(h, q):
    store.write_memory(h._jbody().get("memory", ""))
    h._json({"ok": True})


def h_skills(h, q):
    h._json({"skills": tools.list_skills(), "dir": str(store.SKILLS_DIR)})


def h_mcp(h, q):
    h._json({"servers": mcp.MANAGER.status()})


def h_mcp_reload(h, q):
    mcp.MANAGER.reload(store.load_settings().get("mcp_servers"))
    h._json({"ok": True})


def h_schedules(h, q):
    items = store.load_schedules()
    for s in items:
        s["next_run"] = scheduler.describe(s) if s.get("enabled", True) else None
    h._json({"schedules": items})


def h_schedule_save(h, q):
    h._json(scheduler.upsert(h._jbody()))


def h_schedule_cleanup(h, q):
    h._json({"deleted": scheduler.cleanup_old_runs()})


def h_schedule_delete(h, q, sid):
    scheduler.remove(sid)
    h._json({"ok": True})


def h_schedule_run(h, q, sid):
    s = next((x for x in store.load_schedules() if x["id"] == sid), None)
    if not s:
        return h._err("not found", 404)
    h._json({"session": scheduler.fire(s, persist=True)})


def h_desktop_test(h, q):
    ok, why = desktop.available()
    if not ok:
        return h._json({"ok": False, "reason": why})
    out = desktop.perform({"action": "screenshot"}, store.load_settings())
    h._json({"ok": True, "text": out["text"], "image": out["images"][0]})


def h_voice_status(h, q):
    h._json(transcribe.status(store.load_settings()))


def h_transcribe(h, q):
    data = h._body()
    name = os.path.basename(urllib.parse.unquote(h.headers.get("X-Filename") or "audio.webm"))
    try:
        h._json({"text": transcribe.transcribe(data, name, store.load_settings())})
    except transcribe.STTError as e:
        h._err(str(e), 502)


INSTALLABLE = {"transcription": ["faster-whisper"], "desktop": ["pyautogui", "pillow", "mss"],
               "copilot": ["github-copilot-sdk"], "meetings": ["soundcard>=0.4.3", "numpy"]}


def h_install(h, q):
    what = h._jbody().get("what")
    pkgs = INSTALLABLE.get(what)
    if not pkgs:
        return h._err("unknown package set")
    if FROZEN:
        return h._err("This installed version can't add packages. Desktop control and local transcription are "
                      "bundled with the full installer; reinstall from the latest Deskmate-Setup.exe.")
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    if sys.prefix == getattr(sys, "base_prefix", sys.prefix):  # not in a venv
        cmd.append("--user")
    try:
        p = subprocess.run(cmd + pkgs, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return h._err("Install timed out.", 500)
    if p.returncode != 0 and "externally-managed" in (p.stderr or ""):
        p = subprocess.run(cmd + ["--break-system-packages"] + pkgs, capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        return h._err("pip failed: " + (p.stderr or p.stdout)[-1500:], 500)
    import importlib
    import site
    importlib.invalidate_caches()
    try:
        usp = site.getusersitepackages()
        if usp not in sys.path:
            sys.path.append(usp)
    except Exception:
        pass
    if what == "desktop":
        desktop._pg = None
        desktop._err = None
    h._json({"ok": True, "message": f"Installed {' '.join(pkgs)}."})


def h_meetings(h, q):
    h._json({"meetings": meetings.list_all()})


def h_meeting_new(h, q):
    d = h._jbody()
    h._json(meetings.create(d.get("title"), d.get("source") or "mic"))


def h_meeting_get(h, q, mid):
    h._json(meetings.get(mid))


def h_meeting_chunk(h, q, mid):
    data = h._body()
    name = os.path.basename(urllib.parse.unquote(h.headers.get("X-Filename") or "chunk.webm"))
    h._json(meetings.add_chunk(mid, float(q.get("offset") or 0), data, name))


def h_meeting_stop(h, q, mid):
    d = h._jbody()
    if mid in recorder.ACTIVE:
        threading.Thread(target=recorder.stop_meeting, args=(mid,), daemon=True).start()
        return h._json({"ok": True, "native": True})
    h._json(meetings.stop(mid, d.get("duration")))


def h_native_start(h, q):
    d = h._jbody()
    try:
        h._json(recorder.start_meeting(d.get("title"), d.get("sources") or "both"))
    except RuntimeError as e:
        h._err(str(e))


def h_recorder_status(h, q):
    h._json(recorder.status())


def h_meeting_audio(h, q, mid):
    rec = meetings.get(mid)
    if not rec.get("audio_path"):
        return h._err("no audio", 404)
    h._file(Path(rec["audio_path"]))


def h_meeting_retry(h, q, mid):
    h._json({"started": meetings.retry_background(mid)})


def h_meeting_summarize(h, q, mid):
    h._json({"session": meetings.summarize(mid, h._jbody().get("extra") or "")})


def h_meeting_delete(h, q, mid):
    meetings.delete(mid, q.get("transcript") == "1")
    h._json({"ok": True})


def h_meeting_open(h, q, mid):
    rec = meetings.get(mid)
    p = Path(rec["transcript_path"])
    if q.get("reveal") == "1":
        _open_native(p.parent)
        return h._json({"ok": True})
    h._file(p)


def h_ui(h, q, action):
    d = h._jbody()
    if action == "show" and "show" in UI_HOOKS:
        UI_HOOKS["show"](d.get("view"))
    elif action == "open-browser":
        url = f"http://127.0.0.1:{h.server.server_port}/" + (d.get("hash") or "")
        (UI_HOOKS.get("open_browser") or webbrowser.open)(url)
    elif action == "quit":
        h._json({"ok": True})
        if "quit" in UI_HOOKS:
            threading.Timer(0.3, UI_HOOKS["quit"]).start()
        else:  # browser mode: let a desktop window take over
            threading.Timer(0.3, lambda: (shutdown(), os._exit(0))).start()
        return
    elif action == "autostart" and "autostart_set" in UI_HOOKS:
        UI_HOOKS["autostart_set"](bool(d.get("enabled")))
    else:
        return h._err("not available outside the desktop app")
    h._json({"ok": True})


def h_projects(h, q):
    h._json({"projects": store.list_projects()})


def h_project_save(h, q, pid=None):
    d = h._jbody()
    if pid:
        d["id"] = pid
    h._json(store.save_project(d))


def h_project_get(h, q, pid):
    p = store.load_project(pid)
    p["tasks"] = [s for s in store.list_sessions() if s.get("project") == pid]
    h._json(p)


def h_project_delete(h, q, pid):
    store.delete_project(pid, q.get("tasks") == "1")
    h._json({"ok": True})


def h_cat_connectors(h, q):
    h._json(catalog.search_connectors(q.get("q") or "", include_registry=q.get("registry") != "0"))


def h_connector_add(h, q):
    d = h._jbody()
    name = catalog.add_connector(d.get("entry") or {}, d.get("values") or {}, d.get("name"))
    h._json({"name": name})


def h_connector_remove(h, q):
    catalog.remove_connector(h._jbody().get("name"))
    h._json({"ok": True})


def h_connector_retry(h, q):
    name = h._jbody().get("name")
    cfg = (store.load_settings().get("mcp_servers") or {}).get(name)
    if not cfg:
        return h._err("No connector with that name.")
    mcp.MANAGER.restart(name, cfg)
    h._json({"ok": True})


def h_connector_terminal(h, q):
    d = h._jbody()
    cfg = (store.load_settings().get("mcp_servers") or {}).get(d.get("name"))
    if not cfg:
        return h._err("No connector with that name.")
    if d.get("command"):  # only the fix command we suggested ourselves may be run
        srv = mcp.MANAGER.servers.get(d.get("name"))
        if not srv or mcp.diagnose(srv).get("fix_cmd") != d["command"]:
            return h._err("That command isn't allowed.")
    try:
        mcp.open_terminal(cfg, command=d.get("command"))
    except mcp.MCPError as e:
        return h._err(str(e))
    h._json({"ok": True})


def h_cat_skills(h, q):
    if q.get("source") == "github":
        try:
            return h._json({"skills": catalog.browse_github(q.get("repo") or "anthropics/skills", q.get("path") or "skills")})
        except Exception as e:
            return h._err(f"Couldn't read that GitHub folder: {e}", 502)
    h._json({"skills": catalog.starter_skills()})


def h_skill_install(h, q):
    d = h._jbody()
    try:
        if d.get("source") == "github":
            name = catalog.install_github(d.get("repo"), d.get("path") or "", d.get("ref") or "")
        else:
            name = catalog.install_starter(d.get("folder") or "")
    except (OSError, urllib.error.URLError) as e:
        return h._err(f"Install failed: {e}", 502)
    h._json({"installed": name})


def h_skill_delete(h, q, folder):
    catalog.remove_skill(folder)
    h._json({"ok": True})


def _frontdesc(text):
    import re as _re
    m = _re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, _re.S)
    desc, body = "", text
    if m:
        body = text[m.end():]
        for line in m.group(1).splitlines():
            if line.lower().startswith("description:"):
                desc = line.split(":", 1)[1].strip()
    return desc, body.strip()


def h_commands(h, q):
    out = []
    dirs = [("user", store.COMMANDS_DIR)]
    if q.get("session"):
        try:
            ws = Path(store.load_session(q["session"])["workspace"])
            dirs.insert(0, ("workspace", ws / ".deskmate" / "commands"))
        except (KeyError, ValueError):
            pass
    seen = set()
    for src, d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            name = f.stem.lower().replace(" ", "-")
            if name in seen:
                continue
            seen.add(name)
            desc, body = _frontdesc(f.read_text(encoding="utf-8", errors="replace"))
            out.append({"name": name, "description": desc or body[:80], "body": body, "source": src})
    skills = [{"name": s["folder"].lower(), "skill": s["name"], "description": s["description"]} for s in tools.list_skills()]
    h._json({"custom": out, "skills": skills, "dir": str(store.COMMANDS_DIR)})


def h_retry(h, q, sid):
    s = store.load_session(sid)
    if agent.active_run(sid):
        return h._err("The task is still running. Stop it first.")
    idx = next((i for i in range(len(s["messages"]) - 1, -1, -1)
                if s["messages"][i]["role"] == "user" and not s["messages"][i].get("auto")), None)
    if idx is None:
        return h._err("Nothing to retry yet.")
    text = s["messages"][idx]["content"]
    import re as _re
    m = _re.search(r"\n\n\[Attached files, saved in the workspace: (.*)\]$", text)
    atts = [a.strip() for a in m.group(1).split(",")] if m else []
    if m:
        text = text[:m.start()]
    s["messages"] = s["messages"][:idx]
    s["context_start"] = min(s.get("context_start", 0), idx)
    store.save_session(s)
    run = agent.start_run(sid, text, atts)
    h._json({"run_id": run.id, "text": text})


def h_compact(h, q, sid):
    s = store.load_session(sid)
    if agent.active_run(sid):
        return h._err("Wait for the task to finish (or stop it) before compacting.")
    settings = store.load_settings()
    provider = store.get_provider(settings, s.get("provider"))
    model = s.get("model") or provider.get("model")
    run = agent.Run(sid)
    ok = agent._compact(run, s, settings, provider, model, force=True)
    if ok:
        s["messages"].append({"role": "notice", "content": "Conversation compacted — earlier messages are summarised for the AI."})
        store.save_session(s)
    h._json({"ok": ok, "summary": s.get("context_summary") or ""})


def h_export(h, q, sid):
    s = store.load_session(sid)
    lines = [f"# {s.get('title')}", ""]
    for m in s["messages"]:
        if m["role"] == "user" and not m.get("auto"):
            lines += ["## You", "", m.get("content") or "", ""]
        elif m["role"] == "assistant":
            if (m.get("content") or "").strip():
                lines += ["## Deskmate", "", m["content"], ""]
            for c in m.get("tool_calls") or []:
                lines.append(f"- 🔧 `{c['name']}` {json.dumps(c.get('arguments'), ensure_ascii=False)[:300]}")
            if m.get("tool_calls"):
                lines.append("")
        elif m["role"] == "notice":
            lines += [f"> {m.get('content')}", ""]
    body = "\n".join(lines).encode("utf-8")
    import re as _re
    fname = (_re.sub(r'[<>:"/\\|?*]', "", s.get("title") or "task").strip()[:60] or "task") + ".md"
    h.send_response(200)
    h.send_header("Content-Type", "text/markdown; charset=utf-8")
    h.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def h_memory_append(h, q):
    note = (h._jbody().get("note") or "").strip()
    if not note:
        return h._err("empty")
    mem = store.read_memory()
    store.write_memory((mem.rstrip() + "\n" if mem.strip() else "") + f"- {note}\n")
    h._json({"ok": True})


SID = r"([A-Za-z0-9_-]+)"
ROUTES = [
    ("GET", r"/api/state", h_state),
    ("POST", r"/api/settings", h_save_settings),
    ("GET", r"/api/models", h_models),
    ("POST", r"/api/models", h_models),
    ("GET", r"/api/sessions", h_sessions),
    ("POST", r"/api/sessions", h_new_session),
    ("GET", rf"/api/sessions/{SID}", h_get_session),
    ("PATCH", rf"/api/sessions/{SID}", h_patch_session),
    ("DELETE", rf"/api/sessions/{SID}", h_delete_session),
    ("POST", rf"/api/sessions/{SID}/run", h_run),
    ("POST", rf"/api/sessions/{SID}/upload", h_upload),
    ("GET", rf"/api/runs/{SID}/events", h_events),
    ("POST", rf"/api/runs/{SID}/approve", h_approve),
    ("POST", rf"/api/runs/{SID}/stop", h_stop),
    ("GET", r"/api/files", h_files),
    ("GET", r"/api/file", h_file),
    ("POST", r"/api/open", h_open),
    ("POST", r"/api/pick-folder", h_pick_folder),
    ("GET", r"/api/memory", h_memory_get),
    ("POST", r"/api/memory", h_memory_set),
    ("GET", r"/api/skills", h_skills),
    ("GET", r"/api/mcp", h_mcp),
    ("POST", r"/api/mcp/reload", h_mcp_reload),
    ("GET", r"/api/schedules", h_schedules),
    ("POST", r"/api/schedules", h_schedule_save),
    ("POST", r"/api/schedules/cleanup", h_schedule_cleanup),
    ("DELETE", rf"/api/schedules/{SID}", h_schedule_delete),
    ("POST", rf"/api/schedules/{SID}/run", h_schedule_run),
    ("POST", r"/api/desktop/test", h_desktop_test),
    ("POST", r"/api/ui/(show|open-browser|autostart|quit)", h_ui),
    ("GET", r"/api/catalog/connectors", h_cat_connectors),
    ("POST", r"/api/connectors/add", h_connector_add),
    ("POST", r"/api/connectors/remove", h_connector_remove),
    ("POST", r"/api/connectors/retry", h_connector_retry),
    ("POST", r"/api/connectors/terminal", h_connector_terminal),
    ("GET", r"/api/catalog/skills", h_cat_skills),
    ("POST", r"/api/skills/install", h_skill_install),
    ("DELETE", r"/api/skills/([A-Za-z0-9_.-]+)", h_skill_delete),
    ("GET", r"/api/commands", h_commands),
    ("POST", rf"/api/sessions/{SID}/retry", h_retry),
    ("POST", rf"/api/sessions/{SID}/compact", h_compact),
    ("GET", rf"/api/sessions/{SID}/export", h_export),
    ("POST", r"/api/memory/append", h_memory_append),
    ("GET", r"/api/projects", h_projects),
    ("POST", r"/api/projects", h_project_save),
    ("GET", rf"/api/projects/{SID}", h_project_get),
    ("PATCH", rf"/api/projects/{SID}", h_project_save),
    ("DELETE", rf"/api/projects/{SID}", h_project_delete),
    ("GET", r"/api/voice/status", h_voice_status),
    ("POST", r"/api/transcribe", h_transcribe),
    ("POST", r"/api/install", h_install),
    ("GET", r"/api/meetings", h_meetings),
    ("POST", r"/api/meetings/native", h_native_start),
    ("GET", r"/api/recorder", h_recorder_status),
    ("GET", rf"/api/meetings/{SID}/audio", h_meeting_audio),
    ("POST", r"/api/meetings", h_meeting_new),
    ("GET", rf"/api/meetings/{SID}", h_meeting_get),
    ("DELETE", rf"/api/meetings/{SID}", h_meeting_delete),
    ("POST", rf"/api/meetings/{SID}/chunk", h_meeting_chunk),
    ("POST", rf"/api/meetings/{SID}/stop", h_meeting_stop),
    ("POST", rf"/api/meetings/{SID}/retry", h_meeting_retry),
    ("POST", rf"/api/meetings/{SID}/summarize", h_meeting_summarize),
    ("GET", rf"/api/meetings/{SID}/transcript", h_meeting_open),
]


def _recover_sessions():
    """Clear 'running' flags left behind if Deskmate was closed mid-task."""
    for s in store.list_sessions():
        if s.get("active_run"):
            full = store.load_session(s["id"])
            full["active_run"] = None
            full["messages"].append({"role": "notice", "content": "Interrupted: Deskmate was closed while this ran."})
            store.save_session(full)


def boot():
    """One-time startup work shared by browser mode and the desktop app."""
    store.ensure_dirs()
    _recover_sessions()
    for m in meetings.list_all():
        if m.get("status") == "recording":
            meetings.stop(m["id"])
    mcp.MANAGER.reload(store.load_settings().get("mcp_servers"))
    scheduler.start()
    recorder.start_auto()


def make_server(port):
    global SERVER
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    SERVER = srv
    return srv


def existing_state(port):
    """State of a Deskmate already listening on this port, or None if nothing (or not Deskmate) answers."""
    import urllib.request
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=3).read())
    except Exception:
        return None


def ask_existing(port, action, body=None):
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ui/{action}", data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=3).read()
        return True
    except Exception:
        return False


def shutdown():
    for mid in list(recorder.ACTIVE):
        try:
            recorder.stop_meeting(mid)
        except Exception:
            pass
    for s in mcp.MANAGER.servers.values():
        s.stop()


def ping_existing(port, view=None):
    """If Deskmate already runs on this port, ask it to show its window. Returns True if it answered."""
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ui/show", data=json.dumps({"view": view}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=3).read()
        return True
    except Exception:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=3).read()
            return True
        except Exception:
            return False


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Deskmate — local AI coworker")
    ap.add_argument("--port", type=int, default=int(os.environ.get("DESKMATE_PORT", PORT)))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--app", action="store_true", help="open in a desktop window (default when pywebview is installed)")
    ap.add_argument("--browser", action="store_true", help="use your web browser instead of the desktop window")
    ap.add_argument("--background", action="store_true", help="desktop app: start hidden in the tray")
    args = ap.parse_args(argv)
    want_app = args.app or args.background or FROZEN
    if not args.browser and not want_app:
        try:
            import webview  # noqa: F401
            want_app = True
        except Exception:
            want_app = False
    if want_app and not args.browser:
        from . import gui
        return gui.run(args.port, start_hidden=args.background)

    try:
        srv = make_server(args.port)
    except OSError:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"Port {args.port} is busy — Deskmate is probably already running. Opening {url}")
        webbrowser.open(url)
        return
    boot()
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Deskmate is running at {url}  (data: {store.DATA_DIR})\nClose this window or press Ctrl+C to quit.")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()
