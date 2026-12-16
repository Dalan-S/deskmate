"""Meeting recorder backend. The browser records audio in short self-contained chunks (mic, computer audio, or both)
and uploads each one; we transcribe it and keep a running Markdown transcript in <workspace>/Meetings/.
Audio is kept only until its chunk is transcribed, so failed chunks can be retried."""
import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import agent, store, transcribe

_locks = {}
_glock = threading.Lock()


def _lock(mid):
    with _glock:
        return _locks.setdefault(mid, threading.RLock())


def _dir(mid):
    if not store.valid_id(mid):
        raise ValueError("bad meeting id")
    return store.MEETINGS_DIR / mid


def _load(mid):
    p = _dir(mid) / "meeting.json"
    if not p.exists():
        raise KeyError(mid)
    return json.loads(p.read_text(encoding="utf-8"))


def _save(rec):
    d = _dir(rec["id"])
    d.mkdir(parents=True, exist_ok=True)
    store._write_json(d / "meeting.json", rec)


def _ts(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _write_transcript(rec):
    p = Path(rec["transcript_path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.fromtimestamp(rec["started"])
    dur = f" · {_ts(rec['duration'])}" if rec.get("duration") else ""
    lines = [f"# {rec['title']}", "", f"_{started:%A %B %d, %Y %H:%M}{dur} · automatic transcript (no speaker labels; may contain errors)_", ""]
    for s in sorted(rec["segments"], key=lambda s: s["t"]):
        if s["text"]:
            lines.append(f"**[{_ts(s['t'])}]** {s['text']}\n")
    if rec.get("pending"):
        lines.append(f"\n_{len(rec['pending'])} audio chunk(s) not transcribed yet._")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def create(title, source, native=False, kind="meeting"):
    settings = store.load_settings()
    now = datetime.now()
    title = (title or "").strip() or f"Meeting {now:%b %d %H:%M}"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip()[:60] or "Meeting"
    folder = Path(settings["default_workspace"]).expanduser() / (settings.get("meetings_folder") or "Meetings")
    path = folder / f"{now:%Y-%m-%d %H%M} {safe}.md"
    rec = {"id": now.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4], "title": title, "source": source,
           "started": time.time(), "ended": None, "duration": 0, "status": "recording", "segments": [],
           "pending": [], "last_error": "", "transcript_path": str(path.resolve()),
           "native": native, "kind": kind, "audio_chunks": [], "audio_path": None, "audio_status": "",
           "workspace": str(Path(settings["default_workspace"]).expanduser().resolve())}
    _save(rec)
    _write_transcript(rec)
    return rec


def add_chunk(mid, offset, data, filename, silent=False):
    with _lock(mid):
        rec = _load(mid)
        ext = (filename.rsplit(".", 1)[-1] if "." in filename else "webm").lower()[:5]
        cf = _dir(mid) / f"chunk-{int(offset * 1000):010d}.{ext}"
        cf.write_bytes(data)
        rec["duration"] = max(rec.get("duration") or 0, offset + 1)
        if silent:  # keep the audio, skip transcription (Whisper invents words on silence)
            rec.setdefault("audio_chunks", []).append(cf.name)
            _save(rec)
            return {"segments": [], "pending": len(rec["pending"])}
        rec["pending"].append({"t": offset, "file": cf.name})
        _save(rec)
        return _process(rec)


def _process(rec):
    """Transcribe pending chunks in order. Caller holds the lock."""
    settings = store.load_settings()
    new = []
    for item in sorted(list(rec["pending"]), key=lambda x: x["t"]):
        cf = _dir(rec["id"]) / item["file"]
        prev = " ".join(s["text"] for s in sorted(rec["segments"], key=lambda s: s["t"])[-3:])[-300:]
        try:
            text = transcribe.transcribe(cf.read_bytes(), cf.name, settings, prompt=prev) if cf.exists() else ""
        except Exception as e:
            rec["last_error"] = str(e)
            _save(rec)
            _write_transcript(rec)
            return {"text": "", "error": str(e), "pending": len(rec["pending"])}
        rec["segments"].append({"t": item["t"], "text": text})
        rec["pending"] = [p for p in rec["pending"] if p["file"] != item["file"]]
        rec["last_error"] = ""
        if settings.get("meeting_keep_audio", True):
            rec.setdefault("audio_chunks", []).append(cf.name)
        else:
            try:
                cf.unlink()
            except OSError:
                pass
        new.append({"t": item["t"], "text": text})
        _save(rec)
    _write_transcript(rec)
    return {"segments": new, "pending": 0}


def stop(mid, duration=None):
    with _lock(mid):
        rec = _load(mid)
        rec["status"] = "done"
        rec["ended"] = time.time()
        if duration:
            rec["duration"] = max(rec.get("duration") or 0, float(duration))
        if rec.get("audio_chunks") and store.load_settings().get("meeting_keep_audio", True):
            rec["audio_status"] = "compressing"
            threading.Thread(target=finalize_audio, args=(mid,), daemon=True).start()
        _save(rec)
        _write_transcript(rec)
        return rec


def finalize_audio(mid):
    """Join + compress the kept chunks into one file next to the transcript; delete the chunks on success.
    Chunks still waiting for transcription are left alone (Retry can transcribe them later)."""
    from . import audiocodec
    with _lock(mid):
        rec = _load(mid)
        d = _dir(mid)
        pending = {p["file"] for p in rec.get("pending") or []}
        names = sorted(n for n in rec.get("audio_chunks") or [] if n not in pending)
        files = [d / n for n in names]
        if rec.get("audio_path") and Path(rec["audio_path"]).exists():
            files = [Path(rec["audio_path"])] + files   # appending to an earlier file (e.g. after Retry)
        try:
            tp = Path(rec["transcript_path"])
            out, note = audiocodec.compress(files, tp.with_name(tp.stem + " (encoding)"))
            if out:
                final = Path(rec["transcript_path"]).with_suffix(out.suffix)
                if final.exists():
                    final.unlink()
                out.rename(final)
                rec["audio_path"] = str(final)
                rec["audio_status"] = "saved"
                rec["audio_note"] = note
                for f in files:
                    if f.parent == d:
                        try:
                            f.unlink()
                        except OSError:
                            pass
                rec["audio_chunks"] = [n for n in rec.get("audio_chunks") or [] if n not in names]
        except Exception as e:
            rec["audio_status"] = f"error: {e}"
        _save(rec)


_retrying = set()


def retry_background(mid):
    """Transcribe all waiting chunks without blocking the caller (can take a while for long recordings)."""
    if mid in _retrying:
        return False
    _retrying.add(mid)

    def work():
        try:
            retry(mid)
        except Exception as e:
            print("retry failed:", e)
        finally:
            _retrying.discard(mid)
    threading.Thread(target=work, daemon=True).start()
    return True


def retry(mid):
    with _lock(mid):
        rec = _load(mid)
        res = _process(rec)
    rec = _load(mid)
    if rec.get("status") == "done" and rec.get("audio_chunks") and not rec.get("pending"):
        finalize_audio(mid)
    return res


def get(mid):
    r = _load(mid)
    r["retrying"] = mid in _retrying
    return r


def list_all():
    out = []
    for d in store.MEETINGS_DIR.glob("*/meeting.json"):
        try:
            r = json.loads(d.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        r["words"] = sum(len(s["text"].split()) for s in r["segments"])
        r.pop("segments", None)
        out.append(r)
    out.sort(key=lambda r: r["started"], reverse=True)
    return out


def delete(mid, delete_transcript=False):
    import shutil
    with _lock(mid):
        rec = _load(mid)
        if delete_transcript:
            try:
                Path(rec["transcript_path"]).unlink()
            except OSError:
                pass
        shutil.rmtree(_dir(mid), ignore_errors=True)


def summarize(mid, extra=""):
    rec = _load(mid)
    tp = Path(rec["transcript_path"])
    ws = Path(rec.get("workspace") or tp.parent)
    try:
        rel = str(tp.relative_to(ws))
    except ValueError:
        ws, rel = tp.parent, tp.name
    notes = tp.with_name(tp.stem + " - notes.md").name
    notes_rel = str(Path(rel).with_name(notes))
    s = store.new_session(workspace=str(ws), title=f"Notes: {rec['title']}")
    prompt = (f"Read the meeting transcript '{rel}' and write meeting notes to '{notes_rel}' with: a 3-5 sentence "
              "summary, key decisions, action items (owner and due date when mentioned), and open questions. "
              "The transcript is automatic, has no speaker labels and may mishear words, so infer carefully and "
              "don't invent details. Then give me the summary and action items in your reply.")
    if extra.strip():
        prompt += "\n\nAlso: " + extra.strip()
    agent.start_run(s["id"], prompt)
    return s["id"]
