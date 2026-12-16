"""Connector (MCP) and skill suggestions.

Connectors: a small curated list + live search of the official MCP Registry (registry.modelcontextprotocol.io).
Skills: a bundled starter pack + browsing/installing skill folders from GitHub (default: anthropics/skills)."""
import copy
import json
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import mcp, store

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
STARTER_DIR = Path(__file__).resolve().parent / "starter_skills"
UA = {"User-Agent": "Deskmate/1.0", "Accept": "application/json"}


def _get(url, timeout=20, raw=False):
    from .providers import _ssl_ctx
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
        data = r.read(8_000_000)
    return data if raw else json.loads(data.decode("utf-8", "replace"))


# ================================================================ connectors
# Inputs: key → shown to the user; placeholders {{key}} in the config are replaced with their answers.
CURATED = [
    {"id": "filesystem", "name": "Filesystem", "category": "Files", "requires": "Node.js",
     "description": "Read, write and search files in folders you choose (beyond the workspace).",
     "config": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "{{folder}}"]},
     "inputs": [{"key": "folder", "label": "Folder to allow", "placeholder": "C:/Users/me/Documents"}]},
    {"id": "playwright", "name": "Playwright browser", "category": "Web", "requires": "Node.js",
     "description": "Drive a real web browser: open pages, click, fill forms, read content (by Microsoft).",
     "config": {"command": "npx", "args": ["-y", "@playwright/mcp@latest"]}, "inputs": []},
    {"id": "github", "name": "GitHub", "category": "Dev", "requires": "a GitHub personal access token",
     "description": "Repos, issues, pull requests, code search — GitHub's official remote server.",
     "config": {"url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer {{token}}"}},
     "inputs": [{"key": "token", "label": "GitHub personal access token", "secret": True}]},
    {"id": "notion", "name": "Notion", "category": "Docs", "requires": "Node.js + a Notion integration token",
     "description": "Search, read and edit Notion pages and databases (Notion's official server).",
     "config": {"command": "npx", "args": ["-y", "@notionhq/notion-mcp-server"], "env": {"NOTION_TOKEN": "{{token}}"}},
     "inputs": [{"key": "token", "label": "Notion integration token (ntn_…)", "secret": True}]},
    {"id": "workiq", "name": "Microsoft 365 Copilot (Work IQ)", "category": "Microsoft 365",
     "requires": "Node.js, a Microsoft 365 work account, and admin consent for Work IQ in your tenant",
     "description": "Microsoft's official Work IQ server: ask Microsoft 365 Copilot about your mail, calendar, "
                    "Teams chats, OneDrive/SharePoint files and people. First run once in a terminal: "
                    "npx -y @microsoft/workiq accept-eula",
     "config": {"command": "npx", "args": ["-y", "@microsoft/workiq", "mcp"]}, "inputs": [],
     "website": "https://learn.microsoft.com/microsoft-365-copilot/extensibility/workiq-overview"},
    {"id": "git", "name": "Git", "category": "Dev", "requires": "uv (pip install uv)",
     "description": "Inspect and work with a local Git repository: log, diff, status, commits.",
     "config": {"command": "uvx", "args": ["mcp-server-git", "--repository", "{{repo}}"]},
     "inputs": [{"key": "repo", "label": "Repository folder", "placeholder": "C:/code/my-repo"}]},
    {"id": "fetch", "name": "Fetch", "category": "Web", "requires": "uv (pip install uv)",
     "description": "Fetch web pages and convert them to Markdown (MCP reference server).",
     "config": {"command": "uvx", "args": ["mcp-server-fetch"]}, "inputs": []},
    {"id": "memory", "name": "Knowledge-graph memory", "category": "Memory", "requires": "Node.js",
     "description": "A persistent knowledge graph of entities and relations (MCP reference server).",
     "config": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]}, "inputs": []},
    {"id": "sequential-thinking", "name": "Sequential thinking", "category": "Reasoning", "requires": "Node.js",
     "description": "Structured step-by-step thinking tool; helps smaller models plan (MCP reference server).",
     "config": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"]}, "inputs": []},
    {"id": "time", "name": "Time", "category": "Utility", "requires": "uv (pip install uv)",
     "description": "Current time and time-zone conversion (MCP reference server).",
     "config": {"command": "uvx", "args": ["mcp-server-time"]}, "inputs": []},
]

_reg_cache = {}


def _registry_entry(srv):
    """Convert an MCP Registry server record into our catalog entry, or None if we can't run it."""
    name = srv.get("name") or ""
    short = re.sub(r"[^A-Za-z0-9_-]", "-", name.split("/")[-1])[:40] or "server"
    base = {"id": "reg:" + name, "name": srv.get("title") or name.split("/")[-1], "full_name": name,
            "description": (srv.get("description") or "")[:300], "category": "Registry", "source": "registry",
            "version": srv.get("version"), "website": srv.get("websiteUrl") or (srv.get("repository") or {}).get("url"),
            "suggested_key": short}
    for pkg in srv.get("packages") or []:
        tr = (pkg.get("transport") or {}).get("type", "stdio")
        if tr != "stdio":
            continue
        rt, ident, ver = pkg.get("registryType"), pkg.get("identifier"), pkg.get("version")
        inputs, env = [], {}
        for ev in pkg.get("environmentVariables") or []:
            if ev.get("isRequired") or ev.get("isSecret"):
                k = ev["name"]
                inputs.append({"key": k, "label": f"{k} — {ev.get('description') or ''}".strip(" —"),
                               "secret": bool(ev.get("isSecret")), "optional": not ev.get("isRequired")})
                env[k] = "{{" + k + "}}"
        args = []
        for pa in pkg.get("packageArguments") or []:
            if pa.get("type") == "positional" and pa.get("value"):
                args.append(str(pa["value"]))
        if rt == "npm":
            cfg = {"command": "npx", "args": ["-y", f"{ident}@{ver}" if ver else ident] + args}
            req = "Node.js"
        elif rt == "pypi":
            cfg = {"command": "uvx", "args": [f"{ident}=={ver}" if ver else ident] + args}
            req = "uv (pip install uv)"
        elif rt == "oci":
            cfg = {"command": "docker", "args": ["run", "-i", "--rm"] +
                   sum((["-e", k] for k in env), []) + [ident] + args}
            req = "Docker"
        else:
            continue
        if env:
            cfg["env"] = env
        return {**base, "config": cfg, "inputs": inputs, "requires": req}
    for rem in srv.get("remotes") or []:
        if rem.get("type") not in ("streamable-http", "http"):
            continue
        url = rem.get("url") or ""
        inputs, headers = [], {}
        for var in re.findall(r"\{([A-Za-z0-9_]+)\}", url):
            inputs.append({"key": var, "label": f"{var} (part of the server URL)"})
            url = url.replace("{" + var + "}", "{{" + var + "}}")
        for hd in rem.get("headers") or []:
            k = hd.get("name")
            if not k:
                continue
            key = re.sub(r"[^A-Za-z0-9_]", "_", k)
            inputs.append({"key": key, "label": f"{k} header — {hd.get('description') or ''}".strip(" —"),
                           "secret": bool(hd.get("isSecret", True)), "optional": not hd.get("isRequired", True)})
            headers[k] = "{{" + key + "}}"
        cfg = {"url": url}
        if headers:
            cfg["headers"] = headers
        return {**base, "config": cfg, "inputs": inputs, "requires": "remote server (may need an account)"}
    return None


def search_registry(query, limit=12):
    key = (query.strip().lower(), limit)
    hit = _reg_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    url = REGISTRY + "?" + urllib.parse.urlencode({"search": query, "limit": 40, "version": "latest"})
    try:
        data = _get(url)
    except Exception:
        data = _get(REGISTRY + "?" + urllib.parse.urlencode({"search": query, "limit": 40}))
    seen, out = {}, []
    for item in data.get("servers") or []:
        srv = item.get("server") or item
        e = _registry_entry(srv)
        if e:
            seen[e["full_name"]] = e  # later entries are newer versions
    out = list(seen.values())[:limit]
    _reg_cache[key] = (time.time(), out)
    return out


def _words(q):
    return [w for w in re.findall(r"[a-z0-9]+", (q or "").lower()) if len(w) > 2]


def search_connectors(query, include_registry=True):
    ws = _words(query)
    cur = []
    for c in CURATED:
        hay = f"{c['id']} {c['name']} {c['category']} {c['description']}".lower()
        score = sum(1 for w in ws if w in hay)
        if not ws or score:
            cur.append((score, c))
    cur = [c for _, c in sorted(cur, key=lambda x: -x[0])]
    reg, err = [], ""
    if include_registry and query.strip():
        try:
            reg = search_registry(query)
        except Exception as e:
            err = f"Registry search failed: {e}"
    installed = set((store.load_settings().get("mcp_servers") or {}).keys())
    for e in cur + reg:
        e["installed"] = e.get("id") in installed or e.get("suggested_key") in installed
    return {"curated": cur, "registry": reg, "error": err}


def _fill(obj, values):
    if isinstance(obj, str):
        return re.sub(r"\{\{([A-Za-z0-9_]+)\}\}", lambda m: str(values.get(m.group(1), "")), obj)
    if isinstance(obj, list):
        return [_fill(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: _fill(v, values) for k, v in obj.items()}
    return obj


def add_connector(entry, values, name=None):
    if entry.get("id") and not entry.get("config"):
        entry = next((c for c in CURATED if c["id"] == entry["id"]), None) or entry
    if not entry.get("config"):
        raise ValueError("This connector has no configuration.")
    missing = [i["label"] for i in entry.get("inputs") or [] if not i.get("optional") and not str(values.get(i["key"], "")).strip()]
    if missing:
        raise ValueError("Please fill in: " + ", ".join(missing))
    cfg = _fill(copy.deepcopy(entry["config"]), values or {})
    # drop env/headers left empty (optional ones)
    for k in ("env", "headers"):
        if k in cfg:
            cfg[k] = {kk: vv for kk, vv in cfg[k].items() if str(vv).strip() and vv != "Bearer "}
            if not cfg[k]:
                cfg.pop(k)
    key = re.sub(r"[^A-Za-z0-9_-]", "-", name or entry.get("suggested_key") or entry.get("id") or "connector")[:40]
    settings = store.load_settings()
    servers = dict(settings.get("mcp_servers") or {})
    servers[key] = cfg
    store.save_settings({"mcp_servers": servers})
    mcp.MANAGER.reload(servers)
    return key


def remove_connector(name):
    settings = store.load_settings()
    servers = dict(settings.get("mcp_servers") or {})
    servers.pop(name, None)
    store.save_settings({"mcp_servers": servers})
    mcp.MANAGER.reload(servers)


# ================================================================ skills
def _frontmatter(text):
    name = desc = ""
    fm = re.match(r"^---\s*\n(.*?)\n---", text or "", re.S)
    if fm:
        for line in fm.group(1).splitlines():
            if line.lower().startswith("name:"):
                name = line.split(":", 1)[1].strip().strip("\"'")
            elif line.lower().startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip("\"'")
    return name, desc


def installed_skill_folders():
    return {p.name for p in store.SKILLS_DIR.iterdir() if (p / "SKILL.md").is_file()} if store.SKILLS_DIR.exists() else set()


def starter_skills():
    have = installed_skill_folders()
    out = []
    if STARTER_DIR.exists():
        for d in sorted(STARTER_DIR.iterdir()):
            f = d / "SKILL.md"
            if f.is_file():
                n, desc = _frontmatter(f.read_text(encoding="utf-8"))
                out.append({"folder": d.name, "name": n or d.name, "description": desc, "source": "starter",
                            "installed": d.name in have})
    return out


def install_starter(folder):
    src = STARTER_DIR / folder
    if not (src / "SKILL.md").is_file() or "/" in folder or "\\" in folder:
        raise ValueError("Unknown starter skill")
    dst = store.SKILLS_DIR / folder
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return folder


# Anthropic's document skills (docx/pdf/pptx/xlsx) are source-available, not open source — skip them.
_GH_SKIP = {"docx", "pdf", "pptx", "xlsx"}
_gh_cache = {}


def parse_github(url_or_repo, path=""):
    """Accepts owner/repo, a github.com URL, or a URL to a folder (…/tree/<ref>/<path>)."""
    s = (url_or_repo or "").strip().rstrip("/")
    m = re.match(r"^(?:https?://github\.com/)?([\w.-]+)/([\w.-]+)(?:/tree/([^/]+)(?:/(.*))?)?$", s)
    if not m:
        raise ValueError("Use owner/repo or a github.com URL")
    owner, repo, ref, p = m.groups()
    return f"{owner}/{repo.removesuffix('.git')}", (p or path or "").strip("/"), ref or ""


def browse_github(repo_or_url="anthropics/skills", path="skills"):
    repo, path, ref = parse_github(repo_or_url, path)
    key = (repo, path, ref)
    hit = _gh_cache.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    api = f"https://api.github.com/repos/{repo}/contents/{urllib.parse.quote(path)}" + (f"?ref={ref}" if ref else "")
    items = _get(api)
    if isinstance(items, dict) and items.get("type") == "file":
        items = []
    have = installed_skill_folders()
    out = []
    # a folder that is itself a skill
    if any(i.get("name") == "SKILL.md" for i in items):
        items = [{"type": "dir", "name": path.split("/")[-1], "path": path}]
    for it in items[:60]:
        if it.get("type") != "dir" or it["name"] in _GH_SKIP or it["name"].startswith("."):
            continue
        raw = f"https://raw.githubusercontent.com/{repo}/{ref or 'HEAD'}/{it['path']}/SKILL.md"
        try:
            n, desc = _frontmatter(_get(raw, raw=True).decode("utf-8", "replace"))
        except Exception:
            continue  # not a skill folder
        out.append({"folder": it["name"], "name": n or it["name"], "description": desc, "source": "github",
                    "repo": repo, "path": it["path"], "ref": ref, "installed": it["name"] in have})
    _gh_cache[key] = (time.time(), out)
    return out


def install_github(repo, path, ref=""):
    repo, path, ref = parse_github(repo, path)
    folder = path.split("/")[-1] or repo.split("/")[-1]
    if folder in _GH_SKIP and repo.lower() == "anthropics/skills":
        raise ValueError("That skill is source-available only and isn't installed by Deskmate.")
    dst = store.SKILLS_DIR / re.sub(r"[^A-Za-z0-9_.-]", "-", folder)
    tmp = dst.with_name(dst.name + ".downloading")
    if tmp.exists():
        shutil.rmtree(tmp)
    total, count = 0, 0

    def fetch_dir(p, out):
        nonlocal total, count
        api = f"https://api.github.com/repos/{repo}/contents/{urllib.parse.quote(p)}" + (f"?ref={ref}" if ref else "")
        for it in _get(api):
            if it["type"] == "dir":
                fetch_dir(it["path"], out / it["name"])
            elif it["type"] == "file" and it.get("download_url"):
                count += 1
                total += it.get("size") or 0
                if count > 300 or total > 30_000_000:
                    raise ValueError("Skill folder is too large (limit 300 files / 30 MB).")
                out.mkdir(parents=True, exist_ok=True)
                (out / it["name"]).write_bytes(_get(it["download_url"], timeout=60, raw=True))

    try:
        fetch_dir(path, tmp)
        if not (tmp / "SKILL.md").is_file():
            raise ValueError("That folder has no SKILL.md, so it isn't a skill.")
        if dst.exists():
            shutil.rmtree(dst)
        tmp.rename(dst)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return dst.name


def remove_skill(folder):
    p = (store.SKILLS_DIR / folder).resolve()
    if store.SKILLS_DIR.resolve() not in p.parents:
        raise ValueError("bad skill folder")
    shutil.rmtree(p, ignore_errors=True)


def search_skills(query):
    ws = _words(query)
    out = []
    pool = starter_skills()
    try:
        pool += browse_github()
    except Exception:
        pass
    for s in pool:
        hay = f"{s['folder']} {s['name']} {s['description']}".lower()
        score = sum(1 for w in ws if w in hay)
        if score and not s["installed"]:
            out.append((score, s))
    return [s for _, s in sorted(out, key=lambda x: -x[0])][:6]


# ================================================================ agent tools
def _brief(e):
    return {k: e.get(k) for k in ("id", "name", "full_name", "description", "category", "requires", "config", "inputs",
                                   "suggested_key", "source", "website", "installed", "folder", "repo", "path", "ref")
            if e.get(k) is not None}


def t_suggest_connectors(ctx, a):
    from .tools import result
    need = (a.get("need") or "").strip()
    if not need:
        return result("Describe what the connector should do in 'need'.", is_error=True)
    r = search_connectors(need)
    items = (r["curated"][:3] + r["registry"])[:6]
    items = [i for i in items if not i.get("installed")]
    if not items:
        return result(f"No connectors found for '{need}'. {r['error']}".strip())
    ctx.emit("suggestion", kind="connector", need=need, items=[_brief(i) for i in items])
    lines = [f"- {i['name']}: {i['description'][:140]}" for i in items]
    return result("Showed the user these connectors as cards with an Add button:\n" + "\n".join(lines) +
                  "\nYou can't add them yourself. If the user adds one, its tools appear as mcp__<name>__… on your "
                  "next step. Carry on with what you can do now, or ask the user to add one and say why.")


def t_suggest_skills(ctx, a):
    from .tools import result
    need = (a.get("need") or "").strip()
    items = search_skills(need)
    if not items:
        return result(f"No uninstalled skills match '{need}'.")
    ctx.emit("suggestion", kind="skill", need=need, items=[_brief(i) for i in items])
    return result("Showed the user these skills with an Install button:\n" +
                  "\n".join(f"- {i['name']}: {i['description'][:140]}" for i in items) +
                  "\nOnce installed they appear in your skills list; load one with read_skill.")


TOOLS = [
    {"name": "suggest_connectors", "fn": t_suggest_connectors, "approval": False,
     "description": "When a task needs access to an app or service you have no tool for (e.g. GitHub, Notion, a "
                    "database, a browser), search for MCP connectors and show the best ones to the user with a "
                    "one-click Add button.",
     "parameters": {"type": "object", "properties": {"need": {"type": "string", "description": "e.g. 'github issues', 'postgres database'"}},
                    "required": ["need"]}},
    {"name": "suggest_skills", "fn": t_suggest_skills, "approval": False,
     "description": "Search for installable skills (instruction packs) that would help with the current task and "
                    "show them to the user with an Install button.",
     "parameters": {"type": "object", "properties": {"need": {"type": "string"}}, "required": ["need"]}},
]
