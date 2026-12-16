"""The agent loop: model → tool calls → approvals → results → model, until the work is actually done.

Keeps going like Cowork:
- follow-up messages sent while it works are picked up at the next step (no need to wait)
- if it stops while the checklist still has open items, it is nudged to continue (unless it asked a question)
- if a reply is cut off by the output-token limit, it continues where it stopped
- transient model-server errors are retried with backoff
- long histories are compacted into a summary before they overflow the model's context window
- big jobs can be split into sub-tasks handed to helper agents (delegate_task)
"""
import base64
import json
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

from . import catalog, copilot_agent, desktop, mcp, providers, store, tools

RUNS = {}
_runs_lock = threading.Lock()

NUDGE = ("[Deskmate] Your checklist still has unfinished items:\n{items}\nKeep working until they are done. If you "
         "are genuinely blocked or need something from the user, say exactly what, and update the checklist.")
CONTINUE = "[Deskmate] Your last reply was cut off by the output limit. Continue exactly where you stopped."


class Run:
    def __init__(self, session_id, unattended=False, auto_approve=False):
        self.id = uuid.uuid4().hex[:12]
        self.session_id = session_id
        self.unattended, self.auto_approve = unattended, auto_approve
        self.events, self.done = [], False
        self.cond = threading.Condition()
        self.cancel = threading.Event()
        self.decisions = {}
        self.inbox = []
        self.started = time.time()
        self.usage = {"input": 0, "output": 0, "calls": 0}

    def emit(self, type_, **data):
        with self.cond:
            self.events.append({"type": type_, **data})
            self.cond.notify_all()

    def events_since(self, start, timeout=15):
        with self.cond:
            if len(self.events) <= start and not self.done:
                self.cond.wait(timeout)
            return self.events[start:], self.done

    def decide(self, call_id, decision):
        with self.cond:
            self.decisions[call_id] = decision
            self.cond.notify_all()

    def wait_decision(self, call_id):
        with self.cond:
            while call_id not in self.decisions and not self.cancel.is_set():
                self.cond.wait(1)
            return self.decisions.get(call_id, "deny")

    def post(self, text, attachments):
        with self.cond:
            if self.done or getattr(self, "closing", False):
                return False
            self.inbox.append((text, attachments or []))
            self.cond.notify_all()
            return True

    def take_inbox(self):
        with self.cond:
            items, self.inbox = self.inbox, []
            return items

    def stop(self):
        self.cancel.set()
        with self.cond:
            self.cond.notify_all()


def get_run(rid):
    return RUNS.get(rid)


def active_run(session_id):
    s = store.load_session(session_id)
    r = RUNS.get(s.get("active_run") or "")
    return r if r and not r.done else None


def start_run(session_id, text, attachments=None, unattended=False, auto_approve=False):
    existing = active_run(session_id)
    if existing:
        raise RuntimeError("This task is already running.")
    s = store.load_session(session_id)
    run = Run(session_id, unattended, auto_approve)
    with _runs_lock:
        RUNS[run.id] = run
        for rid in [k for k, r in RUNS.items() if r.done and time.time() - r.started > 3600]:
            RUNS.pop(rid, None)
    s["active_run"] = run.id
    store.save_session(s)
    threading.Thread(target=_loop, args=(run, text, attachments or []), daemon=True).start()
    return run


# ---------------------------------------------------------------- prompt
def build_system_prompt(session, settings, has_tools, project=None):
    ws = session["workspace"]
    now = datetime.now().astimezone()
    parts = [
        "You are Deskmate, an AI coworker that does real work on the user's own computer. The user hands you "
        "tasks (research, writing, data work, file organisation, coding, operating desktop apps) and wants "
        "finished results, not a description of what you would do. Work autonomously and keep going until the "
        "task is complete; only stop early to ask when a decision is truly the user's to make.",
        f"Current date/time: {now.strftime('%A %Y-%m-%d %H:%M %Z')}. Operating system: {tools.system_info()}.",
        f"Workspace folder: {ws}. Put files you create there unless told otherwise; relative paths resolve there.",
        f"Meeting transcripts the user records are saved as Markdown in "
        f"{Path(settings['default_workspace']).expanduser() / (settings.get('meetings_folder') or 'Meetings')}.",
    ]
    for fname in ("DESKMATE.md", "AGENTS.md", "CLAUDE.md"):
        f = Path(ws) / fname
        if f.is_file():
            try:
                parts.append(f"Workspace instructions from {fname} (follow them):\n" +
                             f.read_text(encoding="utf-8", errors="replace")[:8000])
            except OSError:
                pass
            break
    if project:
        parts.append(f"This task belongs to the project \"{project['name']}\"."
                     + (f" Project description: {project['description']}" if project.get("description") else ""))
        if (project.get("instructions") or "").strip():
            parts.append("Project instructions (follow them):\n" + project["instructions"].strip())
        if (project.get("memory") or "").strip():
            parts.append("Project memory:\n" + project["memory"].strip()[:6000])
    if has_tools:
        parts.append(
            "How to work:\n"
            "- For tasks with 3+ steps, first call update_todos with a short checklist; keep it current and mark "
            "items completed as you go. Don't end your turn while items are still open unless you're blocked.\n"
            "- Look before you act: list/read files before changing them; take a screenshot before clicking.\n"
            "- Prefer files and run_command over desktop control when either can do the job; use the `computer` "
            "tool for GUI-only apps and check the screenshot after each action.\n"
            "- For big jobs with independent parts (e.g. research several topics), use delegate_task to hand a "
            "self-contained sub-task to a helper agent; it returns a report.\n"
            "- If a task needs an app or service you have no tool for, call suggest_connectors; if a skill would "
            "help, call suggest_skills. The user adds them with one click.\n"
            "- Some actions need the user's approval; if one is declined, adapt or ask rather than retrying it.\n"
            "- Write real deliverables to files (.md, .csv, .html, .py, .docx/.xlsx via scripts) and say where.\n"
            "- When finished, reply with a short summary: what you produced, where, and anything to check."
        )
        ok, why = desktop.available()
        if settings.get("desktop_enabled", True) and not ok:
            parts.append(f"Desktop control is currently unavailable: {why}")
    skills = tools.list_skills()
    if has_tools and skills:
        parts.append("Skills available (call read_skill to load one when a task matches):\n" +
                     "\n".join(f"- {s['name']}: {s['description']}" for s in skills))
    mem = store.read_memory().strip()
    if mem:
        parts.append("What you know about the user (from memory; use only where relevant):\n" + mem[:6000])
    if settings.get("custom_instructions", "").strip():
        parts.append("User's custom instructions:\n" + settings["custom_instructions"].strip())
    return "\n\n".join(parts)


def _attach_images(ctx, names):
    imgs = []
    for n in names:
        try:
            p = ctx.path(n, must_exist=True)
        except tools.ToolError:
            continue
        mt = tools.IMAGE_EXT.get(p.suffix.lower())
        if mt and p.stat().st_size < 5_000_000:
            imgs.append({"media_type": mt, "data": base64.b64encode(p.read_bytes()).decode()})
    return imgs


def _user_msg(ctx, text, attachments, auto=False):
    content = text
    if attachments:
        content += "\n\n[Attached files, saved in the workspace: " + ", ".join(attachments) + "]"
    m = {"role": "user", "content": content, "images": _attach_images(ctx, attachments) if attachments else [],
         "ts": time.time()}
    if auto:
        m["auto"] = True
    return m


# ---------------------------------------------------------------- context management
def _est_msg(m):
    n = len(m.get("content") or "")
    if m.get("tool_calls"):
        n += len(json.dumps(m["tool_calls"]))
    return n / 3.5 + 1100 * len(m.get("images") or []) + 8


def _model_view(session):
    msgs = session["messages"][session.get("context_start", 0):]
    if session.get("context_summary"):
        msgs = [{"role": "user", "content": "[Summary of the earlier part of this task — continue from here]\n"
                 + session["context_summary"]}] + msgs
    return msgs


def _transcript(msgs, limit_chars):
    out = []
    for m in msgs:
        r = m.get("role")
        if r == "user":
            out.append("USER: " + (m.get("content") or ""))
        elif r == "assistant":
            if m.get("content"):
                out.append("ASSISTANT: " + m["content"])
            for c in m.get("tool_calls") or []:
                out.append(f"TOOL CALL {c['name']}: {json.dumps(c.get('arguments'))[:600]}")
        elif r == "tool":
            out.append(f"TOOL RESULT ({m.get('name')}){' ERROR' if m.get('is_error') else ''}: "
                       + (m.get("content") or "")[:1500])
    text = "\n".join(out)
    if len(text) > limit_chars:
        half = limit_chars // 2
        text = text[:half] + "\n…[middle omitted]…\n" + text[-half:]
    return text


def _compact(run, session, settings, provider, model, force=False):
    budget = int(settings.get("context_tokens") or 32000)
    view = _model_view(session)
    est = sum(_est_msg(m) for m in view) + 4000  # system prompt + tool schemas
    if not force and est < 0.75 * budget:
        return False
    msgs, start = session["messages"], session.get("context_start", 0)
    acc, cut = 0, len(msgs)
    for i in range(len(msgs) - 1, start, -1):
        acc += _est_msg(msgs[i])
        if acc > 0.35 * budget:
            break
        if msgs[i]["role"] in ("user", "assistant"):
            cut = i
    if cut >= len(msgs):  # last message alone is huge: keep only it
        cut = len(msgs) - 1
    if cut <= start:
        return False
    old = ([{"role": "user", "content": "[Earlier summary] " + session["context_summary"]}]
           if session.get("context_summary") else []) + msgs[start:cut]
    run.emit("notice", message="Compacting earlier context to stay within the model's memory…")
    prompt = ("Below is the log of an AI agent's work on a task. Write a compact but complete working summary so the "
              "agent can continue without the log: the user's goal and requirements, decisions made, files created "
              "or changed (exact paths), important facts/numbers found, what is done, what remains, and any open "
              "questions. Use bullet points. Max ~600 words.\n\n" + _transcript(old, int(budget * 3.5 * 0.5)))
    try:
        summary, _, _ = _call(run, provider, model, settings, "You summarise agent work logs precisely.",
                              [{"role": "user", "content": prompt}], [], lambda *a: None)
    except providers.ModelError:
        # fall back to a mechanical summary rather than failing the task
        summary = "Earlier steps (truncated log):\n" + _transcript(old, 6000)
    session["context_summary"] = summary.strip()
    session["context_start"] = cut
    store.save_session(session)
    run.emit("notice", message="Earlier context compacted — continuing.")
    return True


# ---------------------------------------------------------------- model call with retries
def _call(run, provider, model, settings, system, msgs, specs, on_event):
    delays = [2, 5, 10, 20, 40]

    def ev(kind, data):
        if kind == "usage":
            run.usage["input"] += data.get("input") or 0
            run.usage["output"] += data.get("output") or 0
        else:
            on_event(kind, data)
    for attempt in range(len(delays) + 1):
        try:
            run.usage["calls"] += 1
            return providers.call_model(provider, model, settings, system, msgs, specs, ev, run.cancel)
        except providers.ModelError as e:
            if e.overflow or not e.retriable or attempt == len(delays) or run.cancel.is_set():
                raise
            d = delays[attempt]
            run.emit("notice", message=f"Model server problem ({str(e)[:120]}). Retrying in {d}s…")
            if run.cancel.wait(d):
                raise


# ---------------------------------------------------------------- tools
def _registry(run, ctx, session, settings, provider, model, sub=False):
    reg = {}
    if not settings.get("use_tools", True):
        return reg
    for t in tools.builtin_tools(settings) + catalog.TOOLS + copilot_agent.tools_for(settings) + mcp.MANAGER.tool_specs():
        reg[t["name"]] = t
    if settings.get("subagents", True) and not sub:
        reg["delegate_task"] = {
            "name": "delegate_task", "approval": False,
            "description": "Hand a self-contained sub-task to a helper agent with a fresh context. It can use the same "
                           "tools (approvals still apply) and returns a written report. Give it everything it needs "
                           "to know: goal, inputs, where to save outputs, and what to report back.",
            "parameters": {"type": "object", "properties": {
                "task": {"type": "string", "description": "Full instructions for the helper."},
                "title": {"type": "string", "description": "Short label shown to the user."}},
                "required": ["task"]},
            "fn": None,  # handled specially (needs the call id)
        }
    if sub:
        for k in ("update_todos", "suggest_connectors", "suggest_skills", "delegate_task"):
            reg.pop(k, None)
    return reg


def _do_call(run, ctx, session, settings, registry, call, target, parent=None, provider=None, model=None):
    name, args = call["name"], call.get("arguments") or {}
    tool = registry.get(name)
    approve = bool(tool) and tools.needs_approval(tool, args) and settings.get("approval_mode", "ask") == "ask" \
        and not session.get("auto_approve")
    ev = {"id": call["id"], "name": name, "arguments": args, "needs_approval": approve}
    if parent:
        ev["parent"] = parent
    run.emit("tool_call", **ev)
    res = None
    if tool is None:
        res = tools.result(f"Unknown tool '{name}'. Available: {', '.join(registry)}", is_error=True)
    elif "__invalid_json__" in args:
        res = tools.result("Your arguments were not valid JSON (maybe cut off). Call the tool again with complete, "
                           "valid JSON arguments; for big files write them in several smaller parts.", is_error=True)
    elif approve:
        decision = ("allow" if run.auto_approve else "deny") if run.unattended else run.wait_decision(call["id"])
        run.emit("approval_result", id=call["id"], decision=decision)
        if decision == "always":
            session["auto_approve"] = True
        if decision not in ("allow", "always"):
            msg = "The user declined this action." if not run.unattended else \
                "Not allowed: this scheduled run has no one to approve actions. Do only what doesn't need approval."
            res = tools.result(msg, is_error=True)
    if res is None:
        try:
            if name == "delegate_task":
                res = tools.result(_subagent(run, ctx, session, settings, provider, model, args, call["id"]))
            else:
                res = tool["fn"](ctx, args)
        except (tools.ToolError, ValueError, mcp.MCPError, FileNotFoundError, PermissionError, IsADirectoryError) as e:
            res = tools.result(str(e), is_error=True)
        except providers.ModelError as e:
            res = tools.result(f"Helper agent failed: {e}", is_error=True)
        except Exception as e:
            traceback.print_exc()
            res = tools.result(f"{type(e).__name__}: {e}", is_error=True)
    rev = {"id": call["id"], "content": res["content"][:12000], "is_error": res["is_error"],
           "images": res.get("images") or []}
    if parent:
        rev["parent"] = parent
    run.emit("tool_result", **rev)
    target.append({"role": "tool", "tool_call_id": call["id"], "name": name, "content": res["content"],
                   "is_error": res["is_error"], "images": res.get("images") or [], "ts": time.time()})


def _subagent(run, ctx, session, settings, provider, model, args, parent_id):
    task = (args.get("task") or "").strip()
    if not task:
        raise ValueError("'task' is required.")
    msgs = [{"role": "user", "content": task}]
    reg = _registry(run, ctx, session, settings, provider, model, sub=True)
    specs = list(reg.values())
    project = _project_of(session)
    system = build_system_prompt(session, settings, bool(specs), project) + (
        "\n\nYou are a HELPER agent doing one sub-task for the main agent (not talking to the user directly). "
        "Complete the sub-task fully with your tools, then reply with a concise report: what you did, key findings "
        "(with sources/paths), and anything unfinished. Don't ask questions; make sensible assumptions and note them.")
    text = ""
    limit = int(settings.get("subagent_max_steps") or 40)
    for _ in range(limit):
        if run.cancel.is_set():
            return "Stopped by the user before the helper finished."
        run.emit("sub_status", parent=parent_id, message="thinking…")
        text, calls, finish = _call(run, provider, model, settings, system, msgs, specs, lambda *a: None)
        msgs.append({"role": "assistant", "content": text, "tool_calls": calls})
        if not calls:
            if finish == "length":
                msgs.append({"role": "user", "content": CONTINUE})
                continue
            return text or "(The helper finished without a report.)"
        for c in calls:
            _do_call(run, ctx, session, settings, reg, c, msgs, parent=parent_id)
        # keep the helper's own context bounded
        if sum(_est_msg(m) for m in msgs) > 0.7 * int(settings.get("context_tokens") or 32000):
            msgs = [msgs[0], {"role": "user", "content": "[Earlier helper steps]\n" + _transcript(msgs[1:-4], 8000)}] + msgs[-4:]
    return f"The helper hit its step limit ({limit}). Last notes: {text}"


def _project_of(session):
    if session.get("project"):
        try:
            return store.load_project(session["project"])
        except (KeyError, ValueError):
            return None
    return None


# ---------------------------------------------------------------- main loop
def _loop(run, text, attachments):
    session = store.load_session(run.session_id)
    settings = store.load_settings()
    try:
        provider = store.get_provider(settings, session.get("provider"))
        if not provider:
            raise providers.ModelError("No model provider is configured. Open Settings → Models.")
        model = session.get("model") or provider.get("model") or ""
        ctx = tools.Context(session["workspace"], session, settings,
                            emit=lambda t, **d: run.emit(t, **d), cancel=run.cancel)

        session["messages"].append(_user_msg(ctx, text, attachments))
        if session.get("title") in (None, "", "New task"):
            session["title"] = (text.strip().splitlines() or ["New task"])[0][:70]
            run.emit("title", title=session["title"])
        session["run_msg_index"] = len(session["messages"])
        store.save_session(session)

        max_steps = int(settings.get("max_steps") or 0)  # 0 = unlimited
        nudges = continues = 0
        step = 0
        compacted_for_overflow = False
        while True:
            if run.cancel.is_set():
                break
            if max_steps and step >= max_steps:
                session["messages"].append({"role": "notice", "content": f"Paused after {max_steps} steps (Settings → max steps). Say 'continue' to keep going."})
                run.emit("error", message=f"Paused after {max_steps} steps. Say 'continue' to keep going.")
                break
            step += 1
            for qtext, qatt in run.take_inbox():
                session["messages"].append(_user_msg(ctx, qtext, qatt))
                run.emit("user_message", content=qtext, attachments=qatt)
                nudges = 0
            settings = store.load_settings()  # pick up changes (e.g. a connector added mid-task)
            registry = _registry(run, ctx, session, settings, provider, model)
            specs = list(registry.values())
            project = _project_of(session)
            _compact(run, session, settings, provider, model)
            system = build_system_prompt(session, settings, bool(specs), project)
            run.emit("assistant_start")
            try:
                text_out, calls, finish = _call(run, provider, model, settings, system, _model_view(session), specs,
                                                lambda kind, delta: run.emit(kind, delta=delta))
            except providers.ModelError as e:
                if e.overflow and not compacted_for_overflow:
                    compacted_for_overflow = True
                    if _compact(run, session, settings, provider, model, force=True):
                        step -= 1
                        continue
                raise
            compacted_for_overflow = False
            session["messages"].append({"role": "assistant", "content": text_out, "tool_calls": calls,
                                        "ts": time.time()})
            store.save_session(session)
            if run.cancel.is_set():
                break
            if calls:
                for call in calls:
                    if run.cancel.is_set():
                        break
                    _do_call(run, ctx, session, settings, registry, call, session["messages"],
                             provider=provider, model=model)
                    store.save_session(session)
                continue
            # --- the model ended its turn: should we keep going?
            if run.inbox:
                continue
            if finish == "length" and continues < 3:
                continues += 1
                session["messages"].append({"role": "user", "content": CONTINUE, "auto": True})
                run.emit("notice", message="Reply hit the output limit — continuing…")
                continue
            open_items = [t for t in session.get("todos") or [] if t.get("status") != "completed"]
            asked = text_out.rstrip().endswith("?")
            if settings.get("auto_continue", True) and open_items and not asked and nudges < 2:
                nudges += 1
                items = "\n".join(f"- [{t['status']}] {t['content']}" for t in open_items)
                session["messages"].append({"role": "user", "content": NUDGE.format(items=items), "auto": True})
                run.emit("notice", message=f"Checklist has {len(open_items)} open item(s) — keeping going…")
                continue
            break
        if run.cancel.is_set():
            session["messages"].append({"role": "notice", "content": "Stopped by you."})
            run.emit("notice", message="Stopped.")
    except providers.ModelError as e:
        session["messages"].append({"role": "notice", "content": f"Model error: {e}", "error": True})
        run.emit("error", message=str(e))
    except Exception as e:
        traceback.print_exc()
        session["messages"].append({"role": "notice", "content": f"Internal error: {e}", "error": True})
        run.emit("error", message=f"Internal error: {e}")
    finally:
        with run.cond:  # atomically close the inbox: later messages start a new run instead
            leftover, run.inbox = run.inbox, []
            run.closing = True
        session["active_run"] = None
        u = session.setdefault("usage", {"input": 0, "output": 0, "calls": 0})
        for k in ("input", "output", "calls"):
            u[k] = (u.get(k) or 0) + run.usage[k]
        store.save_session(session)
        if leftover and not run.cancel.is_set():
            text2 = "\n\n".join(t for t, _ in leftover)
            atts = sum((a for _, a in leftover), [])
            try:
                nr = start_run(session["id"], text2, atts, run.unattended, run.auto_approve)
                run.emit("next_run", run_id=nr.id)
            except Exception:
                traceback.print_exc()
        with run.cond:
            run.done = True
            run.events.append({"type": "done"})
            run.cond.notify_all()
        _notify_done(session)


def _notify_done(session):
    try:
        from . import app as _app
        hook = _app.UI_HOOKS.get("notify")
        if hook:
            last = next((m for m in reversed(session["messages"]) if m["role"] in ("assistant", "notice")), None)
            failed = bool(last and last.get("error"))
            body = (last.get("content") or "").strip().replace("\n", " ")[:180] if last else ""
            hook(("⚠ " if failed else "✓ ") + (session.get("title") or "Task"), body or "Finished.", session["id"])
    except Exception:
        pass
