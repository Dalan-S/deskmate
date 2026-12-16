"""Desktop shell: a native window (pywebview → Edge WebView2 on Windows), tray icon (pystray), a global hotkey
(Ctrl+Alt+Space, Windows), Start-with-Windows, and tray notifications when background tasks finish.

The same local server runs inside the app; the window just shows it. Run with:  python run.py --app"""
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import app, store

APP_NAME = "Deskmate"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
IS_WIN = sys.platform.startswith("win")


class Shell:
    def __init__(self, port, start_hidden):
        self.port = port
        self.url = f"http://127.0.0.1:{port}/"
        self.start_hidden = start_hidden
        self.window = None
        self.tray = None
        self.visible = not start_hidden
        self.quitting = False

    # ------------------------------------------------------------ window
    def js(self, code):
        try:
            if self.window:
                self.window.evaluate_js(code)
        except Exception:
            pass

    def show(self, view=None):
        w = self.window
        if not w:
            return
        try:
            w.show()
            threading.Thread(target=set_window_icon, args=(APP_NAME, str(Path(app.STATIC) / "icon.ico")), daemon=True).start()
            w.restore()
            # bring to front on Windows
            w.on_top = True
            w.on_top = False
        except Exception:
            pass
        self.visible = True
        if view:
            self.js(f"window.deskmateNav && window.deskmateNav({view!r})")

    def hide(self):
        try:
            self.window.hide()
        except Exception:
            pass
        self.visible = False

    def on_closing(self):
        """Return False to cancel closing (keep running in the tray)."""
        if self.quitting or not self.tray or not store.load_settings().get("close_to_tray", True):
            self.quitting = True
            return True
        self.hide()
        if not getattr(self, "_told", False):
            self._told = True
            self.notify(APP_NAME, "Still running in the tray. Right-click the tray icon to quit.")
        return False

    def quit(self):
        self.quitting = True
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.window.destroy()
        except Exception:
            os._exit(0)

    def pick_folder(self):
        import webview
        ftype = getattr(webview, "FileDialog", None)
        kind = ftype.FOLDER if ftype else webview.FOLDER_DIALOG
        res = self.window.create_file_dialog(kind)
        return res[0] if res else ""

    # ------------------------------------------------------------ tray
    def notify(self, title, message, session_id=None):
        if self.visible and title != APP_NAME:
            return  # the window is open; the UI already shows it
        try:
            if self.tray and getattr(self.tray, "HAS_NOTIFICATION", True):
                self.tray.notify(message[:250], title[:60])
        except Exception:
            pass

    def make_tray(self):
        try:
            import pystray
            from PIL import Image
        except Exception as e:
            print("Tray icon unavailable:", e)
            return None
        icon_path = Path(app.STATIC) / "icon.png"
        try:
            image = Image.open(icon_path)
        except Exception:
            image = Image.new("RGBA", (64, 64), (201, 100, 66, 255))
        M = pystray.MenuItem
        menu = pystray.Menu(
            M("Open Deskmate", lambda: self.show(), default=True),
            M("New task", lambda: (self.show(), self.js("window.deskmateNav && window.deskmateNav('new')"))),
            M("Record a meeting", lambda: self.show("meetings")),
            M("Open in browser", lambda: webbrowser.open(self.url)),
            pystray.Menu.SEPARATOR,
            M("Start with Windows", lambda: autostart_set(not autostart_get()),
              checked=lambda item: autostart_get(), visible=IS_WIN),
            M("Keep running when closed", self._toggle_tray_close,
              checked=lambda item: store.load_settings().get("close_to_tray", True)),
            pystray.Menu.SEPARATOR,
            M("Quit Deskmate", lambda: self.quit()),
        )
        return pystray.Icon(APP_NAME, image, APP_NAME, menu)

    @staticmethod
    def _toggle_tray_close():
        s = store.load_settings()
        store.save_settings({"close_to_tray": not s.get("close_to_tray", True)})

    # ------------------------------------------------------------ hotkey (Windows)
    def hotkey_loop(self):
        if not IS_WIN or not store.load_settings().get("global_hotkey", True):
            return
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, VK_SPACE, WM_HOTKEY = 0x1, 0x2, 0x4000, 0x20, 0x0312
        if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_SPACE):
            print("Ctrl+Alt+Space is already used by another app; global hotkey disabled.")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                self.show()
                self.js("window.deskmateNav && window.deskmateNav('focus')")
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# ---------------------------------------------------------------- taskbar / title-bar icon (Windows)
def set_window_icon(title, ico_path):
    """Give the Deskmate window our icon in the title bar, Alt+Tab and the taskbar — even when running from
    python/pythonw (whose own icon Windows would otherwise show)."""
    if not IS_WIN or not os.path.exists(ico_path):
        return False
    import ctypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
    hwnd = None
    for _ in range(50):  # the window may take a moment to appear
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break
        time.sleep(0.1)
    if not hwnd:
        return False
    big = user32.LoadImageW(None, ico_path, IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
    small = user32.LoadImageW(None, ico_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
    if big:
        user32.SendMessageW(hwnd, WM_SETICON, ctypes.c_void_p(1), ctypes.c_void_p(big))
    if small:
        user32.SendMessageW(hwnd, WM_SETICON, ctypes.c_void_p(0), ctypes.c_void_p(small))
    return bool(big or small)


# ---------------------------------------------------------------- Start with Windows
def _launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = pyw if pyw.exists() else Path(sys.executable)
    run_py = Path(__file__).resolve().parent.parent / "run.py"
    return f'"{exe}" "{run_py}" --background'


def autostart_get():
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def autostart_set(enabled):
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


# ---------------------------------------------------------------- entry
def _fatal(msg):
    print(msg)
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, APP_NAME, 0x10)
        except Exception:
            pass


def run(port, start_hidden=False):
    if sys.stdout is None or sys.stderr is None or getattr(sys, "frozen", False):
        # windowed .exe has no console: send output (and library progress bars) to a log file
        try:
            store.DATA_DIR.mkdir(parents=True, exist_ok=True)
            log = open(store.DATA_DIR / "deskmate.log", "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = log
            print(f"--- Deskmate started {time.strftime('%Y-%m-%d %H:%M:%S')}")
        except Exception:
            pass
    if IS_WIN:  # make our tray/taskbar icon our own rather than python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Deskmate.Desktop")
        except Exception:
            pass
    srv = None
    for attempt in range(2):
        try:
            srv = app.make_server(port)
            break
        except OSError:
            st = app.existing_state(port)
            if st is None:
                return _fatal(f"Port {port} is in use by another program. Start Deskmate with --port <another number>.")
            if st.get("app_mode"):
                app.ask_existing(port, "show")  # the desktop app is already running: bring it forward
                return
            # an older browser-mode Deskmate is running: ask it to exit, then take over
            app.ask_existing(port, "quit")
            for _ in range(40):
                time.sleep(0.25)
                if app.existing_state(port) is None:
                    break
    if srv is None:
        return _fatal("An older Deskmate is still running in a console window. Close it and start Deskmate again.")

    try:
        import webview
    except Exception as e:
        srv.server_close()
        _fatal(f"The desktop window needs the 'pywebview' package ({e}). Install it with: pip install pywebview\n"
               "Opening Deskmate in your browser instead.")
        return app.main(["--port", str(port)])

    shell = Shell(port, start_hidden)
    app.boot()
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app.UI_HOOKS.update({
        "show": lambda view=None: shell.show(view),
        "pick_folder": shell.pick_folder,
        "open_browser": webbrowser.open,
        "autostart_get": autostart_get,
        "autostart_set": autostart_set,
        "notify": shell.notify,
    })
    try:
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.settings["ALLOW_DOWNLOADS"] = True
    except Exception:
        pass

    icon = str(Path(app.STATIC) / "icon.ico")
    shell.window = webview.create_window(APP_NAME, shell.url, width=1320, height=860, min_size=(880, 560),
                                         hidden=start_hidden, text_select=True, background_color="#FAF9F5")
    shell.window.events.closing += shell.on_closing
    try:
        shell.window.events.shown += lambda: threading.Thread(target=set_window_icon, args=(APP_NAME, icon), daemon=True).start()
    except Exception:
        pass

    shell.tray = shell.make_tray()
    if shell.tray:
        shell.tray.run_detached()
    threading.Thread(target=shell.hotkey_loop, daemon=True).start()

    storage = store.DATA_DIR / "webview"
    storage.mkdir(parents=True, exist_ok=True)
    kw = {"private_mode": False, "storage_path": str(storage)}
    if os.path.exists(icon):
        kw["icon"] = icon
    app.UI_HOOKS["quit"] = shell.quit
    try:
        try:
            webview.start(**kw)
        except TypeError:  # older pywebview without icon/storage options
            webview.start()
    except Exception as e:
        _fatal(f"Couldn't open the Deskmate window ({e}).\n\nThis usually means Microsoft Edge WebView2 is missing. "
               "Install the 'Evergreen Runtime' from https://developer.microsoft.com/microsoft-edge/webview2/ — "
               "opening Deskmate in your browser for now.")
        webbrowser.open(shell.url)
        threading.Event().wait()  # keep serving for the browser
    # window closed for good
    try:
        if shell.tray:
            shell.tray.stop()
    except Exception:
        pass
    app.shutdown()
    srv.shutdown()
    os._exit(0)
