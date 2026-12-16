"""Join a meeting's audio chunks into one compressed file once they're transcribed.
Opus (.ogg, ~10 MB per hour) via PyAV — installed with local Whisper — else a single .wav as a fallback."""
import io
import wave
from pathlib import Path


def _opus(chunks, out):
    import av
    out = out.with_suffix(".ogg")
    oc = av.open(str(out), "w", format="ogg")
    st = oc.add_stream("libopus", rate=16000)
    st.bit_rate = 24000
    try:
        st.layout = "mono"
    except Exception:
        pass
    rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
    try:
        for f in chunks:
            ic = av.open(str(f))
            try:
                for frame in ic.decode(audio=0):
                    frame.pts = None
                    for rf in rs.resample(frame) or []:
                        for p in st.encode(rf):
                            oc.mux(p)
            finally:
                ic.close()
        for rf in rs.resample(None) or []:
            for p in st.encode(rf):
                oc.mux(p)
        for p in st.encode(None):
            oc.mux(p)
    finally:
        oc.close()
    return out


def _wav_join(chunks, out):
    out = out.with_suffix(".wav")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        for f in chunks:
            if f.suffix.lower() != ".wav":
                continue
            with wave.open(str(f), "rb") as r:
                if r.getframerate() == 16000 and r.getnchannels() == 1 and r.getsampwidth() == 2:
                    w.writeframes(r.readframes(r.getnframes()))
    return out


def compress(chunks, out_base):
    """chunks: ordered list of Paths. Returns (path, format_note)."""
    chunks = [Path(c) for c in chunks if Path(c).exists()]
    if not chunks:
        return None, "no audio"
    out_base = Path(out_base)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    try:
        return _opus(chunks, out_base), "opus"
    except Exception as e:
        err = e
    if all(c.suffix.lower() == ".wav" for c in chunks):
        return _wav_join(chunks, out_base), f"wav (opus unavailable: {err})"
    raise RuntimeError(f"Couldn't compress the audio ({err}); the original chunks were kept.")
