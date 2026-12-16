"""Native audio capture for meetings: your microphone, your speakers (what the other people say — WASAPI
loopback on Windows), or both mixed. No browser or screen-share prompt needed, so it works from the tray.

Also: automatic recording when a meeting app starts using the mic (Windows), and an always-on mic mode.
Needs: pip install soundcard numpy"""
import io
import sys
import threading
import time
import wave
from datetime import datetime

from . import meetings, store

IS_WIN = sys.platform.startswith("win")
RATE_IN, RATE_OUT = 48000, 16000
ACTIVE = {}          # meeting id -> Recorder
_lock = threading.Lock()


def available():
    try:
        import numpy  # noqa: F401
        import soundcard  # noqa: F401
        return True, ""
    except Exception as e:
        return False, ("Recording this PC's audio needs the 'soundcard' and 'numpy' packages "
                       f"(Settings → Voice & meetings → Install). ({type(e).__name__}: {str(e)[:120]})")


def _com_init():
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        except Exception:
            pass


def _wav(samples_i16):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE_OUT)
        w.writeframes(samples_i16.tobytes())
    return buf.getvalue()


class Recorder:
    """Records mic / speakers, mixes them, and hands a WAV chunk to meetings every `chunk_s` seconds."""

    def __init__(self, meeting_id, sources="both", chunk_s=30, drop_silent=False, auto=False):
        self.mid, self.sources, self.chunk_s = meeting_id, sources, max(10, int(chunk_s))
        self.drop_silent, self.auto = drop_silent, auto
        self.stop_ev = threading.Event()
        self.bufs = {}
        self.buf_lock = threading.Lock()
        self.level = 0.0
        self.started = time.time()
        self.errors = []
        self.queue = []
        self.q_ev = threading.Event()
        self.threads = []

    # -- capture
    def _capture(self, name, mic_getter):
        _com_init()
        import numpy as np
        try:
            mic = mic_getter()
            with mic.recorder(samplerate=RATE_IN) as rec:
                while not self.stop_ev.is_set():
                    data = rec.record(numframes=RATE_IN // 10)  # 100 ms
                    mono = data.mean(axis=1) if data.ndim > 1 else data
                    with self.buf_lock:
                        self.bufs.setdefault(name, []).append(mono.astype(np.float32))
                    self.level = max(self.level * 0.85, float(np.abs(mono).max()) if mono.size else 0.0)
        except Exception as e:
            self.errors.append(f"{name}: {e}")

    def _take(self):
        import numpy as np
        with self.buf_lock:
            parts = {k: (np.concatenate(v) if v else np.zeros(0, np.float32)) for k, v in self.bufs.items()}
            self.bufs = {k: [] for k in self.bufs}
        if not parts:
            return np.zeros(0, np.float32)
        n = max(len(p) for p in parts.values())
        mix = np.zeros(n, np.float32)
        for p in parts.values():
            mix[:len(p)] += p
        return np.clip(mix, -1.0, 1.0)

    def _chunker(self):
        import numpy as np
        offset = 0.0
        while True:
            stopped = self.stop_ev.wait(self.chunk_s)
            x = self._take()
            if x.size >= 3:
                x = x[: len(x) - len(x) % 3].reshape(-1, 3).mean(axis=1)  # 48 kHz → 16 kHz
                silent = float(np.sqrt(np.mean(x ** 2))) < 0.004
                if not (silent and self.drop_silent):
                    self.queue.append((offset, _wav((x * 32767).astype(np.int16)), silent))
                    self.q_ev.set()
                offset += len(x) / RATE_OUT
            if stopped:
                break
        self.queue.append(None)
        self.q_ev.set()

    def _uploader(self):
        while True:
            self.q_ev.wait(1)
            while self.queue:
                item = self.queue.pop(0)
                if item is None:
                    return
                offset, data, silent = item
                try:
                    meetings.add_chunk(self.mid, offset, data, "chunk.wav", silent=silent)
                except Exception as e:
                    self.errors.append(f"transcription: {e}")
            self.q_ev.clear()

    def start(self):
        import soundcard as sc
        _com_init()
        getters = []
        if self.sources in ("mic", "both"):
            getters.append(("mic", lambda: sc.default_microphone()))
        if self.sources in ("speakers", "both"):
            getters.append(("speakers", lambda: sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)))
        for name, g in getters:
            t = threading.Thread(target=self._capture, args=(name, g), daemon=True)
            t.start()
            self.threads.append(t)
        for fn in (self._chunker, self._uploader):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self, wait=True):
        self.stop_ev.set()
        if wait:
            for t in self.threads:
                t.join(timeout=600)


def start_meeting(title=None, sources="both", auto=False, kind="meeting", drop_silent=False):
    ok, why = available()
    if not ok:
        raise RuntimeError(why)
    rec = meetings.create(title, {"both": "mic + speakers", "mic": "microphone", "speakers": "speakers"}.get(sources, sources),
                          native=True, kind=kind)
    r = Recorder(rec["id"], sources, store.load_settings().get("meeting_chunk_seconds", 30), drop_silent, auto)
    with _lock:
        ACTIVE[rec["id"]] = r
    r.start()
    return rec


def stop_meeting(mid, summarize=False):
    with _lock:
        r = ACTIVE.pop(mid, None)
    if r:
        r.stop(wait=True)
        meetings.stop(mid, time.time() - r.started)
    else:
        meetings.stop(mid)
    if summarize:
        try:
            meetings.summarize(mid)
        except Exception as e:
            print("auto-summarize failed:", e)


def status():
    ok, why = available()
    s = store.load_settings()
    return {"available": ok, "reason": why, "auto_mode": s.get("meeting_auto", "off"),
            "auto_reason": AUTO.reason, "mic_users": AUTO.users,
            "active": [{"id": mid, "level": round(r.level, 3), "started": r.started, "sources": r.sources,
                        "auto": r.auto, "errors": r.errors[-3:]} for mid, r in list(ACTIVE.items())]}


# ---------------------------------------------------------------- who is using the mic (Windows)
MEETING_APPS = ("teams", "zoom", "webex", "slack", "discord", "skype", "gotomeeting", "ringcentral", "bluejeans",
                "chrome", "msedge", "firefox", "brave", "opera", "whatsapp", "signal", "facetime")
_MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def mic_users():
    """Apps currently using the microphone, from Windows' privacy tracking (same data as the mic tray icon)."""
    if not IS_WIN:
        return []
    import winreg
    own = sys.executable.lower().replace("\\", "#")
    users = []

    def scan(path, packaged):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    if sub == "NonPackaged":
                        continue
                    try:
                        with winreg.OpenKey(k, sub) as sk:
                            start = winreg.QueryValueEx(sk, "LastUsedTimeStart")[0]
                            stop = winreg.QueryValueEx(sk, "LastUsedTimeStop")[0]
                    except OSError:
                        continue
                    if start and not stop and sub.lower() != own:
                        name = sub.split("#")[-1] if not packaged else sub.split("_")[0]
                        users.append(name)
        except OSError:
            pass
    scan(_MIC_KEY, True)
    scan(_MIC_KEY + r"\NonPackaged", False)
    return [u for u in users if "python" not in u.lower() and "deskmate" not in u.lower()]


class AutoRecorder:
    """Starts/stops recordings by itself. Modes: off | meeting_apps | any_mic | always."""

    def __init__(self):
        self.users, self.reason = [], ""
        self.current = None      # meeting id started by us
        self.seen = 0
        self.quiet = 0
        self.ambient_day = None

    def _notify(self, title, msg):
        try:
            from . import app as _app
            h = _app.UI_HOOKS.get("notify")
            if h:
                h(title, msg, None)
        except Exception:
            pass

    def tick(self):
        s = store.load_settings()
        mode = s.get("meeting_auto", "off")
        ok, why = available()
        if mode == "off":
            self.reason = "Auto-record is off."
            if self.current and self.current in ACTIVE and ACTIVE[self.current].auto:
                stop_meeting(self.current)
                self.current = None
            return
        if not ok:
            self.reason = why
            return
        if mode == "always":
            day = datetime.now().strftime("%Y-%m-%d")
            if self.current and (self.current not in ACTIVE or self.ambient_day != day):
                if self.current in ACTIVE:
                    stop_meeting(self.current)
                self.current = None
            if not self.current:
                rec = start_meeting(f"Always-on mic — {day}", s.get("ambient_sources", "mic"), auto=True,
                                    kind="ambient", drop_silent=True)
                self.current, self.ambient_day = rec["id"], day
            self.reason = "Always-on: recording your mic (silent stretches are skipped)."
            return
        if not IS_WIN:
            self.reason = "Detecting meetings needs Windows. Use 'always on' or record manually."
            return
        users = mic_users()
        if mode == "meeting_apps":
            users = [u for u in users if any(a in u.lower() for a in MEETING_APPS)]
        self.users = users
        if users:
            self.quiet = 0
            self.seen += 1
            if not self.current and self.seen >= 2:   # ~8 s of continuous use
                app_name = users[0].split(".")[0].replace("MSTeams", "Teams").title()
                rec = start_meeting(f"{app_name} meeting — {datetime.now():%b %d %H:%M}",
                                    s.get("meeting_native_sources", "both"), auto=True)
                self.current = rec["id"]
                self._notify("🎙 Recording meeting", f"{app_name} is using your microphone, so Deskmate started "
                             "recording. Open Deskmate → Meetings to stop.")
            self.reason = f"Mic in use by: {', '.join(users)}" + (" — recording" if self.current else "")
        else:
            self.seen = 0
            if self.current:
                self.quiet += 1
                if self.quiet >= 8:  # ~30 s after the meeting app let go of the mic
                    mid, self.current = self.current, None
                    threading.Thread(target=stop_meeting, args=(mid, bool(s.get("meeting_auto_summarize"))),
                                     daemon=True).start()
                    self._notify("✓ Meeting saved", "Recording stopped and the transcript is in Meetings." +
                                 (" Writing notes now…" if s.get("meeting_auto_summarize") else ""))
            self.reason = "Waiting for a meeting app to use the microphone."
        # the user stopped our auto recording by hand
        if self.current and self.current not in ACTIVE:
            self.current = None

    def loop(self):
        while True:
            try:
                self.tick()
            except Exception as e:
                self.reason = f"Auto-record error: {e}"
            time.sleep(4)


AUTO = AutoRecorder()


def start_auto():
    threading.Thread(target=AUTO.loop, daemon=True).start()
