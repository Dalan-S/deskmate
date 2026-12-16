"""Minimal MCP client (stdio and streamable HTTP) so you can plug in the same connectors Claude Desktop uses.
Config shape (Settings → Connectors), identical to Claude Desktop's "mcpServers":
  {"filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me"]},
   "remote":     {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ..."}}}
Add "disabled": true to keep an entry without starting it."""
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request

PROTOCOL = "2025-06-18"


class MCPError(Exception):
    pass


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


class _Base:
    def __init__(self, name, cfg):
        self.name, self.cfg = name, cfg
        self.tools, self.status, self.error = [], "starting", ""

    def handshake(self):
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {"roots": {}},
                                    "clientInfo": {"name": "deskmate", "version": "1.0"}}, timeout=150)
        self.notify("notifications/initialized", {})
        tools, cursor = [], None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(res.get("tools") or [])
            cursor = res.get("nextCursor")
            if not cursor:
                break
        self.tools = tools
        self.status = "connected"

    def call(self, tool, args, timeout=300):
        res = self.request("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)
        texts, images = [], []
        for c in res.get("content") or []:
            t = c.get("type")
            if t == "text":
                texts.append(c.get("text", ""))
            elif t == "image":
                images.append({"media_type": c.get("mimeType", "image/png"), "data": c.get("data", "")})
            elif t == "resource":
                r = c.get("resource") or {}
                texts.append(r.get("text") or f"[resource {r.get('uri')}]")
            else:
                texts.append(json.dumps(c))
        if res.get("structuredContent") and not texts:
            texts.append(json.dumps(res["structuredContent"], indent=1))
        return "\n".join(texts) or "(no output)", images, bool(res.get("isError"))


class StdioServer(_Base):
    def __init__(self, name, cfg):
        super().__init__(name, cfg)
        self.proc, self._id, self._pending, self._lock = None, 0, {}, threading.Lock()
        self.stderr_tail = []

    def start(self):
        cmd = self.cfg.get("command")
        exe = shutil.which(cmd) or cmd
        env = dict(os.environ)
        env.update({k: str(v) for k, v in (self.cfg.get("env") or {}).items()})
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        if not shutil.which(cmd) and not os.path.exists(str(cmd)):
            raise FileNotFoundError(f"'{cmd}' was not found on this computer")
        self.proc = subprocess.Popen([exe] + [str(a) for a in self.cfg.get("args") or []],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env, cwd=self.cfg.get("cwd") or None, **kw)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()
        self.handshake()

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr_tail = (self.stderr_tail + [line.decode("utf-8", "replace").rstrip()])[-60:]

    def _read(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "method" in msg and "id" in msg:  # request from server
                self._reply_server(msg)
            elif "id" in msg:
                slot = self._pending.get(msg["id"])
                if slot:
                    slot["msg"] = msg
                    slot["ev"].set()
        self.status = "stopped" if self.status != "error" else "error"
        try:
            self.exit_code = self.proc.wait(timeout=2)
        except Exception:
            self.exit_code = None
        for slot in list(self._pending.values()):
            slot["ev"].set()

    def _reply_server(self, msg):
        if msg["method"] == "ping":
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": {}}
        elif msg["method"] == "roots/list":
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": {"roots": []}}
        else:
            out = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "Not supported"}}
        self._send(out)

    def _send(self, obj):
        with self._lock:
            try:
                self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as e:
                raise MCPError(f"{self.name} has stopped ({e}). " + " ".join(self.stderr_tail[-3:]))

    def request(self, method, params, timeout=60):
        if not self.proc or self.proc.poll() is not None:
            raise MCPError(f"{self.name} is not running. " + " ".join(self.stderr_tail[-3:]))
        with self._lock:
            self._id += 1
            rid = self._id
        slot = {"ev": threading.Event(), "msg": None}
        self._pending[rid] = slot
        try:
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            if not slot["ev"].wait(timeout):
                raise MCPError(f"{self.name}: '{method}' timed out after {timeout}s")
        finally:
            self._pending.pop(rid, None)
        msg = slot["msg"]
        if msg is None:
            raise MCPError(f"{self.name} exited. " + " ".join(self.stderr_tail[-3:]))
        if "error" in msg:
            raise MCPError(f"{self.name}: {msg['error'].get('message')}")
        return msg.get("result") or {}

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
        except Exception:
            pass


class HttpServer(_Base):
    """Streamable HTTP transport (POST JSON-RPC; response may be JSON or SSE)."""

    def __init__(self, name, cfg):
        super().__init__(name, cfg)
        self._id, self.session_id = 0, None

    def start(self):
        self.handshake()

    def _post(self, obj, timeout=60):
        from .providers import _ssl_ctx
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": PROTOCOL}
        h.update(self.cfg.get("headers") or {})
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.cfg["url"], data=json.dumps(obj).encode(), headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
                self.session_id = r.headers.get("Mcp-Session-Id") or self.session_id
                body = r.read().decode("utf-8", "replace")
                ctype = r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            auth = e.headers.get("WWW-Authenticate") if e.headers else None
            raise MCPError(f"{self.name}: HTTP {e.code} {e.read().decode('utf-8', 'replace')[:300]}"
                           + (f" (WWW-Authenticate: {auth[:200]})" if auth else ""))
        except urllib.error.URLError as e:
            raise MCPError(f"{self.name}: {e.reason}")
        if not body.strip():
            return None
        if "event-stream" in ctype:
            for line in body.splitlines():
                if line.startswith("data:"):
                    try:
                        m = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if m.get("id") == obj.get("id"):
                        return m
            return None
        return json.loads(body)

    def request(self, method, params, timeout=60):
        self._id += 1
        msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}, timeout)
        if not msg:
            raise MCPError(f"{self.name}: empty response to {method}")
        if "error" in msg:
            raise MCPError(f"{self.name}: {msg['error'].get('message')}")
        return msg.get("result") or {}

    def notify(self, method, params):
        try:
            self._post({"jsonrpc": "2.0", "method": method, "params": params})
        except MCPError:
            pass

    def stop(self):
        pass


class Manager:
    def __init__(self):
        self.servers = {}
        self._lock = threading.Lock()

    def reload(self, config):
        with self._lock:
            for s in self.servers.values():
                s.stop()
            self.servers = {}
            for name, cfg in (config or {}).items():
                if not isinstance(cfg, dict) or cfg.get("disabled"):
                    continue
                srv = HttpServer(name, cfg) if cfg.get("url") else StdioServer(name, cfg)
                self.servers[name] = srv
                threading.Thread(target=self._start, args=(srv,), daemon=True).start()

    @staticmethod
    def _start(srv):
        try:
            if not srv.cfg.get("url") and not srv.cfg.get("command"):
                raise MCPError("needs either 'command' (local) or 'url' (remote)")
            srv.start()
        except Exception as e:
            srv.status, srv.error = "error", str(e)[:500]

    def restart(self, name, cfg=None):
        with self._lock:
            old = self.servers.get(name)
            if old:
                old.stop()
            cfg = cfg or (old.cfg if old else None)
            if not cfg:
                raise KeyError(name)
            srv = HttpServer(name, cfg) if cfg.get("url") else StdioServer(name, cfg)
            self.servers[name] = srv
        threading.Thread(target=self._start, args=(srv,), daemon=True).start()

    def status(self):
        out = []
        for s in self.servers.values():
            st = s.status
            if st == "stopped" and not s.tools:
                st = "error"
            item = {"name": s.name, "status": st, "error": s.error, "tools": [t.get("name") for t in s.tools],
                    "command": command_line(s.cfg), "log": "\n".join(getattr(s, "stderr_tail", [])[-40:])}
            if st == "error" or (st == "stopped"):
                item.update(diagnose(s))
            out.append(item)
        return out

    def tool_specs(self):
        specs = []
        for s in list(self.servers.values()):
            if s.status != "connected":
                continue
            for t in s.tools:
                full = f"mcp__{_safe(s.name)}__{_safe(t['name'])}"[:64]
                read_only = bool((t.get("annotations") or {}).get("readOnlyHint"))
                schema = t.get("inputSchema") or {"type": "object", "properties": {}}
                schema.setdefault("type", "object")
                schema.setdefault("properties", {})
                specs.append({
                    "name": full, "description": f"[{s.name} connector] " + (t.get("description") or t["name"])[:1000],
                    "parameters": schema, "approval": not read_only,
                    "fn": (lambda srv, tn: (lambda ctx, a: _call(srv, tn, a)))(s, t["name"]),
                })
        return specs


def _call(srv, tool, args):
    from .tools import result
    text, images, is_err = srv.call(tool, args)
    return result(text, is_error=is_err, images=images)


MANAGER = Manager()


def command_line(cfg):
    if cfg.get("url"):
        return cfg["url"]
    import shlex
    return " ".join([str(cfg.get("command") or "")] + [shlex.quote(str(a)) for a in cfg.get("args") or []])


def _has(text, *words):
    t = text.lower()
    return any(w.lower() in t for w in words)


def diagnose(srv):
    """Turn a connector failure into a plain-English cause, a fix, and (optionally) a command that fixes it."""
    cfg = srv.cfg or {}
    cmd = os.path.basename(str(cfg.get("command") or "")).lower().replace(".cmd", "").replace(".exe", "")
    log = "\n".join(getattr(srv, "stderr_tail", []))
    text = f"{srv.error}\n{log}"
    args = " ".join(str(a) for a in cfg.get("args") or [])
    d = {"cause": "", "fix": "", "fix_cmd": None}
    if _has(srv.error, "was not found on this computer", "No such file", "not recognized", "cannot find the file"):
        if cmd in ("npx", "node", "npm"):
            d.update(cause="Node.js isn't installed (or Deskmate can't find it).",
                     fix="Install Node.js LTS from https://nodejs.org, then restart Deskmate and click Retry.")
        elif cmd in ("uvx", "uv"):
            d.update(cause="'uv' isn't installed. This connector is a Python tool run with uvx.",
                     fix="Click “Run fix in terminal” to install uv (pip install uv), then restart Deskmate and click Retry.",
                     fix_cmd="pip install uv")
        elif cmd == "docker":
            d.update(cause="Docker isn't installed or isn't running.", fix="Install/start Docker Desktop, then click Retry.")
        else:
            d.update(cause=f"The program '{cfg.get('command')}' wasn't found.",
                     fix="Install it, or edit the connector so 'command' is the full path to the program.")
    elif _has(text, "accept-eula", "eula"):
        d.update(cause="Work IQ needs you to accept its license terms once.",
                 fix="Click “Run fix in terminal” and follow the prompt, then click Retry.",
                 fix_cmd="npx -y @microsoft/workiq accept-eula")
    elif _has(text, "AADSTS65001", "admin consent", "AADSTS90094", "need admin approval", "consent_required"):
        d.update(cause="Your Microsoft 365 administrator hasn't approved this app for your organisation yet.",
                 fix="Ask your IT admin to grant admin consent for Work IQ (Microsoft Entra ID), then click Retry.")
    elif _has(text, "AADSTS", "interaction_required", "sign in", "login required", "device code", "devicelogin"):
        d.update(cause="The connector needs you to sign in.",
                 fix="Click “Open in terminal”, complete the sign-in it shows, close the terminal, then click Retry.")
    elif _has(text, "E404", "404 Not Found - GET https://registry.npmjs.org", "is not in this registry", "No matching distribution",
              "not found in the package registry"):
        d.update(cause="The package name or version doesn't exist.",
                 fix="Check the package name in the connector's settings (or re-add it from the gallery).")
    elif _has(text, "HTTP 401", "HTTP 403", "Unauthorized", "Forbidden", "Bad credentials", "invalid token", "invalid api key"):
        if _has(text, "oauth", "www-authenticate", "resource_metadata"):
            d.update(cause="This server signs in with OAuth (a browser login), which Deskmate doesn't support yet.",
                     fix="Use a version that takes a token/API key instead (e.g. GitHub with a personal access token).")
        else:
            d.update(cause="The server rejected the credentials.",
                     fix="Remove the connector and add it again with a valid token/API key that has the needed permissions.")
    elif _has(text, "HTTP 404"):
        d.update(cause="Nothing was found at that URL.", fix="Check the server URL.")
    elif _has(text, "timed out"):
        d.update(cause="The server didn't answer in time. The first start can be slow while npx/uvx downloads it.",
                 fix="Click Retry. If it keeps happening, use “Open in terminal” to watch what it's doing.")
    elif _has(text, "ENOTFOUND", "getaddrinfo", "ECONNREFUSED", "Name or service not known", "URLError",
              "Connection refused", "network is unreachable"):
        d.update(cause="Network problem: the server (or the package registry) couldn't be reached.",
                 fix="Check your internet connection/VPN/proxy, then click Retry.")
    elif _has(text, "Unsupported engine", "requires node", "SyntaxError: Unexpected token", "ERR_REQUIRE_ESM",
              "Node.js v1", "node:internal"):
        d.update(cause="Your Node.js version is too old for this connector.", fix="Install the current Node.js LTS from https://nodejs.org, then Retry.")
    elif _has(text, "api key", "api_key", "token", "environment variable", "env var", "is required", "missing"):
        d.update(cause="The connector is missing a setting — usually an API key or token.",
                 fix="Remove it and add it again from the gallery, filling in the key/token (or edit its env in the JSON).")
    elif _has(text, "python", "Traceback"):
        d.update(cause="The connector crashed while starting (see the log).",
                 fix="Use “Open in terminal” to see the full error; it often names a missing setting or dependency.")
    else:
        code = getattr(srv, "exit_code", None)
        d.update(cause="The connector stopped with an error" + (f" (exit code {code})" if code not in (None, 0) else "") + ".",
                 fix="Look at the log below, try Retry, or use “Open in terminal” to run it by hand and see the message.")
    return d


def open_terminal(cfg=None, command=None, env=None):
    """Open a visible terminal window running a connector's command (or a fix command), so interactive steps such as
    sign-in prompts or license acceptance can be completed by the user."""
    import sys as _sys
    line = command or command_line(cfg or {})
    if not line or (cfg and cfg.get("url")):
        raise MCPError("This connector is remote; there's nothing to run locally.")
    e = dict(os.environ)
    e.update({k: str(v) for k, v in ((cfg or {}).get("env") or {}).items()})
    e.update(env or {})
    if _sys.platform.startswith("win"):
        subprocess.Popen(["cmd", "/k", line.replace("'", '"')], env=e, creationflags=0x00000010)  # CREATE_NEW_CONSOLE
    elif _sys.platform == "darwin":
        script = line.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{script}"'], env=e)
    else:
        term = shutil.which("x-terminal-emulator") or shutil.which("gnome-terminal") or shutil.which("konsole") or shutil.which("xterm")
        if not term:
            raise MCPError("No terminal program found.")
        subprocess.Popen([term, "-e", "bash", "-c", line + "; exec bash"], env=e)
