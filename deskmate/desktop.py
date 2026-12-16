"""Desktop control across ALL monitors: screenshots (all screens or one), mouse, keyboard, zoom.

Capture: `mss` (preferred, cross-platform) → Pillow ImageGrab(all_screens) on Windows → pyautogui (primary only).
Input: pyautogui. Coordinates the model uses are pixels in the most recent screenshot; we map them back to the
real virtual-desktop position (monitors left of / above the primary have negative coordinates on Windows).
Moving the mouse into a corner of the primary screen aborts an action (pyautogui fail-safe)."""
import base64
import io
import os
import platform
import threading
import time

_lock = threading.Lock()
_frame = {"left": 0, "top": 0, "scale": 1.0, "w": 0, "h": 0, "monitor": 0}
_pg = None
_err = None
SYSTEM = platform.system()


def _dpi_aware():
    if SYSTEM != "Windows":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _load():
    global _pg, _err
    if _pg is not None or _err is not None:
        return
    if SYSTEM == "Linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        _err = "No graphical display found (DISPLAY is not set), so desktop control is unavailable."
        return
    try:
        _dpi_aware()
        import pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        _pg = pyautogui
    except Exception as e:
        _err = ("Desktop control needs the optional packages 'pyautogui', 'pillow' and 'mss'. Install them with:  "
                "pip install pyautogui pillow mss   (then restart Deskmate). Details: " + str(e)[:300])


def available():
    _load()
    return (_pg is not None), (_err or "")


# ---------------------------------------------------------------- monitors
def _win_monitors():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    mons = []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                wintypes.LPARAM)

    def cb(hmon, hdc, rect, lp):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        r = mi.rcMonitor
        mons.append({"left": r.left, "top": r.top, "width": r.right - r.left, "height": r.bottom - r.top,
                     "primary": bool(mi.dwFlags & 1)})
        return 1

    user32.EnumDisplayMonitors(None, None, proc_t(cb), 0)
    return mons


def monitors():
    """[{index, left, top, width, height, primary}] with index 0 = bounding box of all monitors."""
    mons = []
    try:
        import mss
        with mss.mss() as s:
            for m in s.monitors[1:]:
                mons.append({"left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"],
                             "primary": m["left"] == 0 and m["top"] == 0})
    except Exception:
        if SYSTEM == "Windows":
            try:
                mons = _win_monitors()
            except Exception:
                mons = []
    if not mons:
        w, h = _pg.size()
        mons = [{"left": 0, "top": 0, "width": w, "height": h, "primary": True}]
    mons.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    for i, m in enumerate(mons, 1):
        m["index"] = i
    left = min(m["left"] for m in mons)
    top = min(m["top"] for m in mons)
    right = max(m["left"] + m["width"] for m in mons)
    bottom = max(m["top"] + m["height"] for m in mons)
    return [{"index": 0, "left": left, "top": top, "width": right - left, "height": bottom - top,
             "primary": False}] + mons


def _grab(left, top, width, height):
    """Capture a region of the virtual desktop as a PIL image."""
    from PIL import Image
    try:
        import mss
        with mss.mss() as s:
            shot = s.grab({"left": left, "top": top, "width": width, "height": height})
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    except ImportError:
        pass
    if SYSTEM == "Windows":
        from PIL import ImageGrab
        full = ImageGrab.grab(all_screens=True)
        allm = monitors()[0]
        ox, oy = left - allm["left"], top - allm["top"]
        return full.crop((ox, oy, ox + width, oy + height))
    img = _pg.screenshot()  # primary only
    return img.crop((left, top, left + width, top + height)) if (left, top) != (0, 0) or img.size != (width, height) else img


def _encode(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=85)
    return {"media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}


def _screenshot(settings, which=None):
    mons = monitors()
    n = len(mons) - 1
    if which in (None, "", "all"):
        which = 0 if str(settings.get("screenshot_monitor", "all")) == "all" else int(settings.get("screenshot_monitor") or 0)
    which = int(which)
    if which < 0 or which > n:
        raise ValueError(f"There are {n} monitor(s); use monitor 0 (all) or 1..{n}.")
    m = mons[which]
    img = _grab(m["left"], m["top"], m["width"], m["height"])
    maxw = int(settings.get("screenshot_max_width") or 1280)
    if which == 0 and n > 1:
        maxw = maxw * min(n, 2)
    scale = img.size[0] / maxw if img.size[0] > maxw else 1.0
    if scale != 1.0:
        img = img.resize((maxw, round(img.size[1] / scale)))
    _frame.update(left=m["left"], top=m["top"], scale=scale, w=img.size[0], h=img.size[1], monitor=which)
    mx, my = _pg.position()
    cx, cy = (mx - m["left"]) / scale, (my - m["top"]) / scale
    try:
        from PIL import ImageDraw
        if 0 <= cx < img.size[0] and 0 <= cy < img.size[1]:
            d = ImageDraw.Draw(img)
            d.line([(cx - 8, cy), (cx + 8, cy)], fill=(255, 0, 0), width=2)
            d.line([(cx, cy - 8), (cx, cy + 8)], fill=(255, 0, 0), width=2)
    except Exception:
        pass
    lines = [f"Screenshot of {'all ' + str(n) + ' monitors' if which == 0 and n > 1 else 'monitor ' + str(max(which, 1))}"
             f": {img.size[0]}x{img.size[1]} px. Use coordinates from THIS image for clicks."]
    if which == 0 and n > 1:
        for mm in mons[1:]:
            x0, y0 = (mm["left"] - m["left"]) / scale, (mm["top"] - m["top"]) / scale
            lines.append(f"  Monitor {mm['index']}{' (primary)' if mm['primary'] else ''}: x {round(x0)}–"
                         f"{round(x0 + mm['width'] / scale) - 1}, y {round(y0)}–{round(y0 + mm['height'] / scale) - 1} "
                         f"(real {mm['width']}x{mm['height']})")
        lines.append("Tip: for precise work take `screenshot` with monitor=<n>, or use `zoom` on a region.")
    if 0 <= cx < img.size[0] and 0 <= cy < img.size[1]:
        lines.append(f"Mouse (red cross) at ({round(cx)}, {round(cy)}).")
    else:
        lines.append("Mouse is on another monitor.")
    return "\n".join(lines), [_encode(img)]


def _real(x, y):
    if not _frame["w"]:
        _screenshot({"screenshot_max_width": 1280})
    s = _frame["scale"]
    rx, ry = round(_frame["left"] + float(x) * s), round(_frame["top"] + float(y) * s)
    allm = monitors()[0]
    rx = max(allm["left"], min(allm["left"] + allm["width"] - 1, rx))
    ry = max(allm["top"], min(allm["top"] + allm["height"] - 1, ry))
    return rx, ry


def _xy(a, kx="x", ky="y"):
    if a.get(kx) is None or a.get(ky) is None:
        raise ValueError(f"'{kx}' and '{ky}' are required for this action.")
    return _real(a[kx], a[ky])


def _zoom(a, settings):
    for k in ("x", "y", "to_x", "to_y"):
        if a.get(k) is None:
            raise ValueError("zoom needs x, y, to_x, to_y (a rectangle in the last screenshot's coordinates).")
    x1, y1 = _real(min(a["x"], a["to_x"]), min(a["y"], a["to_y"]))
    x2, y2 = _real(max(a["x"], a["to_x"]), max(a["y"], a["to_y"]))
    w, h = max(8, x2 - x1), max(8, y2 - y1)
    img = _grab(x1, y1, w, h)
    maxw = int(settings.get("screenshot_max_width") or 1280)
    if img.size[0] > maxw:
        img = img.resize((maxw, round(img.size[1] * maxw / img.size[0])))
    elif img.size[0] < 600:  # enlarge small regions so text is readable
        f = min(4, 600 / img.size[0])
        img = img.resize((round(img.size[0] * f), round(img.size[1] * f)))
    return (f"Zoomed view of ({a['x']},{a['y']})–({a['to_x']},{a['to_y']}). This is view-only: keep using "
            "coordinates from the last full screenshot."), [_encode(img)]


_KEYMAP = {"return": "enter", "escape": "esc", "control": "ctrl", "option": "alt", "del": "delete",
           "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
           "pgup": "pageup", "pgdn": "pagedown", "spacebar": "space", " ": "space", "windows": "win"}


def _keyname(k):
    k = k.strip().lower()
    k = _KEYMAP.get(k, k)
    if k in ("cmd", "command", "super", "meta", "win"):
        return "command" if SYSTEM == "Darwin" else "win"
    return k


def _type(text):
    if text.isascii():
        _pg.write(text, interval=0.01)
        return
    import pyperclip  # installed with pyautogui
    old = None
    try:
        old = pyperclip.paste()
    except Exception:
        pass
    pyperclip.copy(text)
    _pg.hotkey("command" if SYSTEM == "Darwin" else "ctrl", "v")
    time.sleep(0.2)
    if old is not None:
        try:
            pyperclip.copy(old)
        except Exception:
            pass


def perform(a, settings):
    _load()
    if _pg is None:
        raise RuntimeError(_err)
    act = (a.get("action") or "").lower()
    with _lock:
        if act == "screenshot":
            text, imgs = _screenshot(settings, a.get("monitor"))
            return {"text": text, "images": imgs}
        if act in ("list_monitors", "screen_size"):
            mons = monitors()
            return {"text": "\n".join(
                [f"{len(mons) - 1} monitor(s). Whole desktop: {mons[0]['width']}x{mons[0]['height']}."] +
                [f"Monitor {m['index']}{' (primary)' if m['primary'] else ''}: {m['width']}x{m['height']} at "
                 f"({m['left']}, {m['top']})" for m in mons[1:]])}
        if act == "zoom":
            text, imgs = _zoom(a, settings)
            return {"text": text, "images": imgs}
        if act == "cursor_position":
            mx, my = _pg.position()
            s = _frame["scale"]
            return {"text": f"Mouse at ({round((mx - _frame['left']) / s)}, {round((my - _frame['top']) / s)}) "
                            "in the last screenshot's coordinates."}
        if act == "wait":
            time.sleep(min(float(a.get("seconds") or 1), 30))
            msg = "Waited."
        elif act in ("click", "double_click", "triple_click", "right_click", "middle_click"):
            x, y = _xy(a)
            button = {"right_click": "right", "middle_click": "middle"}.get(act, "left")
            clicks = {"double_click": 2, "triple_click": 3}.get(act, 1)
            _pg.click(x=x, y=y, clicks=clicks, interval=0.08, button=button)
            msg = f"{act.replace('_', ' ')} at ({a['x']}, {a['y']})."
        elif act == "move":
            x, y = _xy(a)
            _pg.moveTo(x, y, duration=0.2)
            msg = f"Moved mouse to ({a['x']}, {a['y']})."
        elif act == "drag":
            x, y = _xy(a)
            x2, y2 = _xy(a, "to_x", "to_y")
            _pg.moveTo(x, y, duration=0.1)
            _pg.dragTo(x2, y2, duration=0.5, button="left")
            msg = f"Dragged from ({a['x']}, {a['y']}) to ({a['to_x']}, {a['to_y']})."
        elif act == "type":
            text = a.get("text")
            if text is None:
                raise ValueError("'text' is required for type.")
            _type(text)
            msg = f"Typed {len(text)} characters."
        elif act == "key":
            keys = a.get("keys") or a.get("text") or ""
            parts = [_keyname(k) for k in str(keys).replace(" + ", "+").split("+") if k.strip()]
            if not parts:
                raise ValueError("'keys' is required for key.")
            if len(parts) == 1:
                _pg.press(parts[0])
            else:
                _pg.hotkey(*parts)
            msg = f"Pressed {'+'.join(parts)}."
        elif act == "scroll":
            if a.get("x") is not None and a.get("y") is not None:
                x, y = _xy(a)
                _pg.moveTo(x, y, duration=0.1)
            amount = int(a.get("amount") or -5)
            _pg.scroll(amount * 120 if SYSTEM == "Windows" else amount)  # Windows uses wheel-delta units
            msg = f"Scrolled {'up' if amount > 0 else 'down'} {abs(amount)}."
        else:
            raise ValueError(f"Unknown action '{act}'.")
        if settings.get("screenshot_after_action", True):
            time.sleep(0.7)
            text, imgs = _screenshot(settings, _frame.get("monitor", 0))
            return {"text": msg + "\n" + text, "images": imgs}
        return {"text": msg}
