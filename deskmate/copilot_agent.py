"""GitHub Copilot as a helper agent, using your Copilot subscription through GitHub's official Copilot SDK
(pip install github-copilot-sdk — it bundles the Copilot CLI).

Deskmate's own agent stays in charge; it can hand a task to Copilot with the `github_copilot` tool. Copilot then
works in the task's workspace folder with its own tools (files, shell, git) and returns its answer.
Because Copilot runs its own tools, the whole hand-off needs your approval in Ask mode.

The SDK is new and its API is still moving, so this module tries the documented call shapes defensively."""
import asyncio
import os
import threading

from . import store


def available():
    try:
        import copilot  # noqa: F401
        return True, ""
    except Exception as e:
        return False, ("GitHub Copilot needs the 'github-copilot-sdk' package (Settings → Models → GitHub Copilot → "
                       f"Install). ({type(e).__name__})")


def _content(obj):
    d = getattr(obj, "data", obj)
    c = getattr(d, "content", None)
    if c is None and isinstance(d, dict):
        c = d.get("content")
    return c if isinstance(c, str) else None


async def _go(prompt, cwd, model, token, timeout):
    from copilot import CopilotClient
    try:
        from copilot.session import PermissionHandler
        perms = {"on_request": PermissionHandler.approve_all}
    except Exception:
        perms = None
    ckw = {"mode": "coding-agent"}
    if token:
        ckw["github"] = {"token": token}
    try:
        client = CopilotClient(**ckw)
    except TypeError:
        client = CopilotClient()
    await client.start()
    try:
        skw = {"working_directory": cwd}
        if perms:
            skw["permissions"] = perms
        if model:
            skw["model"] = model
        session = None
        for drop in ((), ("working_directory",), ("working_directory", "permissions")):
            try:
                session = await client.create_session(**{k: v for k, v in skw.items() if k not in drop})
                break
            except TypeError:
                continue
        if session is None:
            raise RuntimeError("Couldn't start a Copilot session with this SDK version.")
        texts = []

        def on_event(ev):
            d = getattr(ev, "data", None)
            if d is not None and type(d).__name__.startswith("AssistantMessage"):
                c = _content(d)
                if c:
                    texts.append(c)
        try:
            session.on(on_event)
        except Exception:
            pass
        try:
            res = await asyncio.wait_for(session.send_and_wait(prompt), timeout)
        except TypeError:
            res = await asyncio.wait_for(session.send_and_wait({"prompt": prompt}), timeout)
        c = _content(res) if res is not None else None
        if c and c not in texts:
            texts.append(c)
        return "\n\n".join(texts).strip() or "(Copilot finished without a written reply — check the workspace for changes.)"
    finally:
        try:
            await client.stop()
        except Exception:
            pass


def ask(prompt, cwd, settings):
    ok, why = available()
    if not ok:
        raise RuntimeError(why)
    token = (settings.get("copilot_token") or os.environ.get("COPILOT_GITHUB_TOKEN") or "").strip()
    model = (settings.get("copilot_model") or "").strip()
    timeout = int(settings.get("copilot_timeout") or 900)
    out = {}

    def runner():  # own event loop in its own thread (we may already be inside a worker thread)
        try:
            out["text"] = asyncio.run(_go(prompt, str(cwd), model, token, timeout))
        except Exception as e:
            out["error"] = e
    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join(timeout + 60)
    if "error" in out:
        raise RuntimeError(f"GitHub Copilot failed: {out['error']}")
    return out.get("text") or "(No reply from Copilot.)"


def t_github_copilot(ctx, a):
    from .tools import ToolError, result
    task = (a.get("task") or "").strip()
    if not task:
        raise ToolError("'task' is required.")
    try:
        text = ask(task, ctx.root, ctx.settings)
    except RuntimeError as e:
        raise ToolError(str(e))
    ctx.emit("files_changed")
    return result(text)


TOOL = {
    "name": "github_copilot", "fn": t_github_copilot, "approval": True,
    "description": "Hand a task to GitHub Copilot (the user's Copilot subscription). Copilot works in the current "
                   "workspace folder with its own file, shell and git tools and returns its answer. Good for coding "
                   "work: implementing features, fixing bugs, explaining or refactoring a codebase. Give complete "
                   "instructions.",
    "parameters": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]},
}


def tools_for(settings):
    if settings.get("copilot_enabled") and available()[0]:
        return [TOOL]
    return []
