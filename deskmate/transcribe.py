"""Speech-to-text. Two engines:
  local — faster-whisper on this PC (pip install faster-whisper). Private, works offline; GPU used if available.
  api   — any OpenAI-compatible /audio/transcriptions endpoint (OpenAI, Groq, LocalAI, speaches, whisper.cpp server…).
"""
import json
import os
import tempfile
import threading
import urllib.error
import urllib.request
import uuid

_model = None
_model_key = None
_lock = threading.Lock()


class STTError(Exception):
    pass


def local_available():
    try:
        import faster_whisper  # noqa: F401
        return True, ""
    except Exception as e:
        return False, f"Local transcription isn't installed ({type(e).__name__}). Click Install in Settings → Voice & meetings, or run: pip install faster-whisper"


def status(settings):
    if settings.get("stt_engine", "local") == "local":
        ok, why = local_available()
        return {"engine": "local", "available": ok, "reason": why, "loaded": _model_key}
    ok = bool(settings.get("stt_base_url"))
    return {"engine": "api", "available": ok, "reason": "" if ok else "Set the transcription API URL in Settings → Voice & meetings."}


def _load_local(size):
    global _model, _model_key
    from faster_whisper import WhisperModel
    if _model is not None and _model_key and _model_key.startswith(size + "@"):
        return _model
    try:
        _model = WhisperModel(size, device="auto", compute_type="default")
        _model_key = size + "@auto"
    except Exception:
        _model = WhisperModel(size, device="cpu", compute_type="int8")
        _model_key = size + "@cpu"
    return _model


def _decode(path):
    """Decode audio to 16 kHz mono float32 ourselves and hand Whisper the array.
    (faster-whisper's own decoder calls av.open(..., metadata_errors=...), which newer PyAV versions reject.)"""
    import numpy as np
    if str(path).lower().endswith(".wav"):
        import wave
        with wave.open(str(path), "rb") as w:
            rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
        x = np.frombuffer(raw, dtype=dtype).astype(np.float32)
        x = (x - 128) / 128 if width == 1 else x / float(np.iinfo(dtype).max)
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
    else:
        import av
        chunks, rate = [], 16000
        with av.open(str(path)) as c:  # no metadata_errors: works on old and new PyAV
            rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in c.decode(audio=0):
                for f in rs.resample(frame) or []:
                    chunks.append(f.to_ndarray().reshape(-1))
            try:
                for f in rs.resample(None) or []:
                    chunks.append(f.to_ndarray().reshape(-1))
            except Exception:
                pass
        x = (np.concatenate(chunks).astype(np.float32) / 32768.0) if chunks else np.zeros(0, np.float32)
    if rate != 16000 and x.size:
        n = int(len(x) * 16000 / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x.astype(np.float32)


def _transcribe_local(path, settings, prompt):
    global _model, _model_key
    size = settings.get("stt_local_model") or "small"
    lang = (settings.get("stt_language") or "").strip() or None
    audio = _decode(path)
    if audio.size < 1600:  # under 0.1 s
        return ""
    with _lock:
        model = _load_local(size)
        try:
            segs, _info = model.transcribe(audio, language=lang, vad_filter=True, initial_prompt=prompt or None,
                                           beam_size=5, condition_on_previous_text=False)
            return " ".join(s.text.strip() for s in segs).strip()
        except Exception as e:
            # A broken CUDA install fails only at inference time: fall back to CPU once.
            if _model_key and _model_key.endswith("@auto"):
                from faster_whisper import WhisperModel
                _model = WhisperModel(size, device="cpu", compute_type="int8")
                _model_key = size + "@cpu"
                segs, _info = _model.transcribe(audio, language=lang, vad_filter=True, initial_prompt=prompt or None,
                                                condition_on_previous_text=False)
                return " ".join(s.text.strip() for s in segs).strip()
            raise STTError(f"Local transcription failed: {e}")


def _multipart(fields, filename, data, ctype):
    boundary = "----deskmate" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        if v in (None, ""):
            continue
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
               f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def _transcribe_api(data, filename, settings, prompt):
    from .providers import _ssl_ctx
    url = (settings.get("stt_base_url") or "").rstrip("/") + "/audio/transcriptions"
    ext = filename.rsplit(".", 1)[-1].lower()
    ctype = {"webm": "audio/webm", "ogg": "audio/ogg", "mp4": "audio/mp4", "m4a": "audio/mp4", "wav": "audio/wav",
             "mp3": "audio/mpeg"}.get(ext, "application/octet-stream")
    body, ct = _multipart({"model": settings.get("stt_model") or "whisper-1",
                           "language": (settings.get("stt_language") or "").strip(),
                           "prompt": (prompt or "")[-400:], "response_format": "json"}, filename, data, ctype)
    headers = {"Content-Type": ct}
    if settings.get("stt_api_key"):
        headers["Authorization"] = "Bearer " + settings["stt_api_key"]
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300, context=_ssl_ctx()) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise STTError(f"Transcription API returned HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:400]}")
    except urllib.error.URLError as e:
        raise STTError(f"Could not reach the transcription API at {url} ({e.reason}).")
    try:
        return (json.loads(raw).get("text") or "").strip()
    except json.JSONDecodeError:
        return raw.strip()


# Whisper invents these on silence or noise.
_HALLUCINATIONS = {"thank you.", "thanks for watching!", "thank you for watching.", "you", ".", "bye.",
                   "thanks for watching.", "subtitles by the amara.org community"}


def transcribe(data, filename, settings, prompt=None):
    if not data:
        return ""
    if settings.get("stt_engine", "local") == "local":
        ok, why = local_available()
        if not ok:
            raise STTError(why)
        suffix = "." + filename.rsplit(".", 1)[-1] if "." in filename else ".webm"
        fd, path = tempfile.mkstemp(suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            text = _transcribe_local(path, settings, prompt)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
    else:
        text = _transcribe_api(data, filename, settings, prompt)
    return "" if text.strip().lower() in _HALLUCINATIONS else text
