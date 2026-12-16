"""Scheduled tasks: run a prompt on a schedule (daily at a time, on chosen weekdays, every N minutes, or once).
Runs only while Deskmate is open. Each firing starts a new task in the sidebar."""
import threading
import time
import uuid
from datetime import datetime, timedelta

from . import agent, store


def _next_fire(s, after):
    kind = s.get("kind", "daily")
    if kind == "interval":
        mins = max(1, int(s.get("interval_minutes") or 60))
        last = s.get("last_run") or s.get("created") or after.timestamp()
        return datetime.fromtimestamp(last) + timedelta(minutes=mins)
    if kind == "once":
        try:
            at = datetime.fromisoformat(s.get("at"))
        except (TypeError, ValueError):
            return None
        return None if s.get("last_run") else at
    hh, mm = (s.get("time") or "09:00").split(":")[:2]
    days = s.get("days") or list(range(7))  # 0=Mon
    cand = after.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    for _ in range(8):
        if cand > after and cand.weekday() in days:
            return cand
        cand = (cand + timedelta(days=1)).replace(hour=int(hh), minute=int(mm))
    return None


def describe(s):
    n = _next_fire(s, datetime.fromtimestamp(s.get("last_run") or time.time()))
    return n.isoformat(timespec="minutes") if n else None


def _thread_for(s):
    """The single task thread this schedule runs in (created on first use)."""
    sid = s.get("session")
    if sid:
        try:
            sess = store.load_session(sid)
            return sess
        except (KeyError, ValueError):
            pass
    sess = store.new_session(workspace=s.get("workspace") or None, title=f"⏰ {s.get('name') or 'Scheduled task'}",
                             provider=s.get("provider") or None, model=s.get("model") or None,
                             project=s.get("project") or None)
    sess["scheduled"] = s["id"]
    store.save_session(sess)
    s["session"] = sess["id"]
    return sess


def fire(s, persist=False):
    """Run the schedule's prompt. By default every run goes into the schedule's one thread (each run starts with
    a fresh context); set "thread": "new" on a schedule to get a separate task per run instead."""
    if s.get("thread") == "new":
        sess = store.new_session(workspace=s.get("workspace") or None,
                                 title=f"⏰ {s.get('name') or 'Scheduled task'} — {datetime.now():%b %d %H:%M}",
                                 provider=s.get("provider") or None, model=s.get("model") or None,
                                 project=s.get("project") or None)
        sess["scheduled"] = s["id"]
        store.save_session(sess)
    else:
        sess = _thread_for(s)
        if agent.active_run(sess["id"]):
            raise RuntimeError("The previous run of this schedule is still going; skipped this one.")
        for k in ("provider", "model"):
            if s.get(k):
                sess[k] = s[k]
        sess["context_start"] = len(sess["messages"])   # each run starts fresh
        sess["context_summary"] = None
        sess["todos"] = []
        sess["messages"].append({"role": "notice", "content": f"⏰ Scheduled run — {datetime.now():%a %b %d, %H:%M}"})
        store.save_session(sess)
    agent.start_run(sess["id"], s["prompt"], unattended=True, auto_approve=bool(s.get("auto_approve")))
    if persist:  # called outside the ticker (Run now): remember the thread id
        items = store.load_schedules()
        for it in items:
            if it["id"] == s["id"]:
                it["session"] = s.get("session") or it.get("session")
                it["last_session"] = sess["id"]
        store.save_schedules(items)
    return sess["id"]


def cleanup_old_runs():
    """Delete per-run tasks made by older versions (titles '⏰ … — date'), keeping current schedule threads."""
    keep = {s.get("session") for s in store.load_schedules()}
    n = 0
    for x in store.list_sessions():
        if x["id"] in keep or x.get("active_run"):
            continue
        if x.get("scheduled") or (x.get("title") or "").startswith("⏰"):
            store.delete_session(x["id"])
            n += 1
    return n


def _tick():
    while True:
        try:
            items = store.load_schedules()
            changed = False
            now = datetime.now()
            for s in items:
                if not s.get("enabled", True) or not s.get("prompt"):
                    continue
                base = datetime.fromtimestamp(s.get("last_run") or s.get("created") or time.time())
                nxt = _next_fire(s, base)
                if nxt and nxt <= now:
                    # skip firings missed by more than 6 hours (e.g. the PC was off) except one-offs
                    if (now - nxt).total_seconds() < 6 * 3600 or s.get("kind") == "once":
                        try:
                            s["last_session"] = fire(s)
                        except Exception as e:
                            s["last_error"] = str(e)
                    s["last_run"] = now.timestamp()
                    if s.get("kind") == "once":
                        s["enabled"] = False
                    changed = True
            if changed:
                store.save_schedules(items)
        except Exception as e:
            print("scheduler:", e)
        time.sleep(20)


def upsert(data):
    items = store.load_schedules()
    if not data.get("id"):
        data["id"] = uuid.uuid4().hex[:8]
        data["created"] = time.time()
        data.setdefault("enabled", True)
        items.append(data)
    else:
        for i, s in enumerate(items):
            if s["id"] == data["id"]:
                keep = {k: s.get(k) for k in ("created", "last_run", "last_session")}
                items[i] = {**s, **data, **{k: v for k, v in keep.items() if k not in data}}
    store.save_schedules(items)
    return data


def remove(sid):
    store.save_schedules([s for s in store.load_schedules() if s["id"] != sid])


def start():
    threading.Thread(target=_tick, daemon=True).start()
