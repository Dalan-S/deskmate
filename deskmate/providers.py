"""Model providers: any OpenAI-compatible endpoint (Ollama, LM Studio, llama.cpp, vLLM, OpenRouter,
OpenAI, Groq, ...) and the native Anthropic Messages API. Streaming, tool calling and images.

Internal message format (stored in sessions):
  {"role": "user", "content": str, "images": [{"media_type", "data"}]}
  {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments": dict}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str, "is_error": bool, "images": [...]}
  {"role": "notice", "content": str}   # UI-only, never sent to the model
"""
import json
import ssl
import urllib.error
import urllib.request
import uuid


class ModelError(Exception):
    def __init__(self, msg, status=None, retriable=None):
        super().__init__(msg)
        self.status = status
        low = str(msg).lower()
        self.overflow = status in (400, 413, 422) and any(k in low for k in (
            "context length", "context_length", "context window", "maximum context", "too long", "too many tokens",
            "prompt is too long", "exceeds the", "reduce the length", "num_ctx"))
        self.retriable = retriable if retriable is not None else (status in (408, 409, 425, 429, 500, 502, 503, 504, 529))


def _ssl_ctx():
    try:
        import certifi  # optional
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _post_stream(url, headers, body, cancel):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=900, context=_ssl_ctx())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:3000]
        raise ModelError(f"The model server returned HTTP {e.code}: {detail}", status=e.code)
    except urllib.error.URLError as e:
        raise ModelError(f"Could not reach {url} ({e.reason}). Is the server running and the URL right?", retriable=True)
    except (TimeoutError, OSError) as e:
        raise ModelError(f"Connection to {url} failed: {e}", retriable=True)
    with resp:
        ctype = resp.headers.get("Content-Type", "")
        if "text/event-stream" not in ctype and "stream" not in ctype:
            # Some servers ignore stream=true and return one JSON object.
            raw = resp.read().decode("utf-8", "replace")
            try:
                yield {"__nonstream__": json.loads(raw)}
            except json.JSONDecodeError:
                raise ModelError(f"Unexpected response from model server: {raw[:500]}")
            return
        event_name = None
        try:
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    return
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if event_name and isinstance(obj, dict) and "type" not in obj:
                    obj["type"] = event_name
                yield obj
        except (OSError, TimeoutError) as e:
            raise ModelError(f"The connection to the model dropped mid-reply ({e}).", retriable=True)


def _get_json(url, headers):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx()) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise ModelError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")
    except urllib.error.URLError as e:
        raise ModelError(f"Could not reach {url} ({e.reason})")


def list_models(p):
    if "models.github.ai" in (p.get("base_url") or ""):  # GitHub Models has a separate catalog endpoint
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if p.get("api_key"):
            h["Authorization"] = "Bearer " + p["api_key"]
        data = _get_json("https://models.github.ai/catalog/models", h)
        items = data if isinstance(data, list) else (data.get("data") or [])
        return sorted(m.get("id") for m in items if isinstance(m, dict) and m.get("id"))
    if p["type"] == "anthropic":
        data = _get_json(p["base_url"].rstrip("/") + "/v1/models?limit=100", _anthropic_headers(p))
    else:
        h = {"Authorization": "Bearer " + p["api_key"]} if p.get("api_key") else {}
        data = _get_json(p["base_url"].rstrip("/") + "/models", h)
    items = data.get("data") or data.get("models") or []
    ids = [m.get("id") or m.get("name") for m in items if isinstance(m, dict)]
    return sorted(i for i in ids if i)


# ---------------------------------------------------------------- history prep
def _sanitize(messages, keep_images):
    """Drop UI notices and orphan tool results, add stub results for unanswered tool calls,
    and keep image data only on the newest `keep_images` messages."""
    msgs = [dict(m) for m in messages if m.get("role") in ("user", "assistant", "tool")]
    out, i = [], 0
    while i < len(msgs):
        m = msgs[i]
        i += 1
        if m["role"] == "tool":
            continue  # orphan
        out.append(m)
        if m["role"] == "assistant" and m.get("tool_calls"):
            answered = set()
            while i < len(msgs) and msgs[i]["role"] == "tool":
                answered.add(msgs[i].get("tool_call_id"))
                out.append(msgs[i])
                i += 1
            for c in m["tool_calls"]:
                if c["id"] not in answered:
                    out.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                                "content": "Cancelled before it ran.", "is_error": True})
    count = 0
    for m in reversed(out):
        if m.get("images"):
            count += 1
            if count > keep_images:
                m["images"] = []
                m["content"] = (m.get("content") or "") + "\n[older image omitted]"
    return out


def _to_openai(system, messages, keep_images):
    out = [{"role": "system", "content": system}]
    pending_images = []
    for m in _sanitize(messages, keep_images):
        role = m["role"]
        if role != "tool" and pending_images:
            out.append({"role": "user", "content": [{"type": "text", "text": "Image(s) returned by the tool call above:"}] + pending_images})
            pending_images = []
        if role == "user":
            if m.get("images"):
                parts = [{"type": "text", "text": m.get("content") or ""}]
                for im in m["images"]:
                    parts.append({"type": "image_url", "image_url": {"url": f"data:{im['media_type']};base64,{im['data']}"}})
                out.append({"role": "user", "content": parts})
            else:
                out.append({"role": "user", "content": m.get("content") or ""})
        elif role == "assistant":
            o = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                o["tool_calls"] = [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments") or {})}}
                                   for c in m["tool_calls"]]
            out.append(o)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m.get("content") or ""})
            for im in m.get("images") or []:
                pending_images.append({"type": "image_url", "image_url": {"url": f"data:{im['media_type']};base64,{im['data']}"}})
    if pending_images:
        out.append({"role": "user", "content": [{"type": "text", "text": "Image(s) returned by the tool call above:"}] + pending_images})
    return out


def _to_anthropic(messages, keep_images):
    out = []

    def push(role, blocks):
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})

    for m in _sanitize(messages, keep_images):
        role = m["role"]
        if role == "user":
            blocks = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}}
                      for im in m.get("images") or []]
            blocks.append({"type": "text", "text": m.get("content") or "(empty)"})
            push("user", blocks)
        elif role == "assistant":
            blocks = []
            if (m.get("content") or "").strip():
                blocks.append({"type": "text", "text": m["content"]})
            for c in m.get("tool_calls") or []:
                blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c.get("arguments") or {}})
            if not blocks:
                blocks.append({"type": "text", "text": "(no response)"})
            push("assistant", blocks)
        elif role == "tool":
            content = [{"type": "text", "text": m.get("content") or "(no output)"}]
            for im in m.get("images") or []:
                content.append({"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}})
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": content}
            if m.get("is_error"):
                block["is_error"] = True
            push("user", [block])
    return out


def _anthropic_headers(p):
    return {"x-api-key": p.get("api_key") or "", "anthropic-version": "2023-06-01",
            "content-type": "application/json"}


def _parse_args(raw):
    if isinstance(raw, dict):
        return raw
    if not raw or not str(raw).strip():
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {"value": v}
    except json.JSONDecodeError:
        return {"__invalid_json__": str(raw)[:2000]}


# ---------------------------------------------------------------- calls
def call_model(p, model, settings, system, messages, tools, on_event, cancel):
    """Returns (text, tool_calls, finish) where finish is 'stop', 'tool_calls' or 'length' (output limit hit).
    on_event(type, payload) receives 'text' and 'thinking' deltas."""
    if not model:
        raise ModelError("No model selected. Pick one in the model box (or Settings → Models → Fetch models).")
    keep = int(settings.get("keep_screenshots", 3))
    if p["type"] == "anthropic":
        return _call_anthropic(p, model, settings, system, messages, tools, on_event, cancel, keep)
    return _call_openai(p, model, settings, system, messages, tools, on_event, cancel, keep)


_NO_USAGE = set()


def list_or_stream(url, headers, body, cancel):
    return _post_stream(url, headers, body, cancel)


def _call_openai(p, model, settings, system, messages, tools, on_event, cancel, keep):
    url = p["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if p.get("api_key"):
        headers["Authorization"] = "Bearer " + p["api_key"]
    body = {"model": model, "messages": _to_openai(system, messages, keep), "stream": True,
            "temperature": float(settings.get("temperature", 0.3)),
            "max_tokens": int(settings.get("max_tokens", 4096))}
    if tools:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                           "parameters": t["parameters"]}} for t in tools]
    if url not in _NO_USAGE:
        body["stream_options"] = {"include_usage": True}
    text, calls, finish = [], {}, "stop"
    try:
        stream = list_or_stream(url, headers, body, cancel)
        first = next(stream, None)
    except ModelError as e:
        if e.status in (400, 422) and "stream_options" in str(e) and "stream_options" in body:
            _NO_USAGE.add(url)
            body.pop("stream_options")
            stream = list_or_stream(url, headers, body, cancel)
            first = next(stream, None)
        else:
            raise
    import itertools
    for ev in itertools.chain([first] if first is not None else [], stream):
        if ev.get("usage"):
            u = ev["usage"]
            on_event("usage", {"input": u.get("prompt_tokens") or 0, "output": u.get("completion_tokens") or 0})
        if "__nonstream__" in ev:
            ev = ev["__nonstream__"]
            finish = ((ev.get("choices") or [{}])[0]).get("finish_reason") or finish
            msg = ((ev.get("choices") or [{}])[0]).get("message") or {}
            if msg.get("content"):
                text.append(msg["content"])
                on_event("text", msg["content"])
            for i, tc in enumerate(msg.get("tool_calls") or []):
                f = tc.get("function") or {}
                calls[i] = {"id": tc.get("id") or "", "name": f.get("name") or "", "args": f.get("arguments") or ""}
            break
        if ev.get("error"):
            err = ev["error"]
            raise ModelError(err.get("message") if isinstance(err, dict) else str(err))
        for ch in ev.get("choices") or []:
            finish = ch.get("finish_reason") or finish
            d = ch.get("delta") or {}
            think = d.get("reasoning_content") or d.get("reasoning")
            if isinstance(think, str) and think:
                on_event("thinking", think)
            if d.get("content"):
                text.append(d["content"])
                on_event("text", d["content"])
            for tc in d.get("tool_calls") or []:
                idx = tc.get("index")
                if idx is None:
                    idx = len(calls)
                c = calls.setdefault(idx, {"id": "", "name": "", "args": ""})
                if tc.get("id"):
                    c["id"] = tc["id"]
                f = tc.get("function") or {}
                if f.get("name") and not c["name"]:
                    c["name"] = f["name"]
                a = f.get("arguments")
                if isinstance(a, dict):
                    c["args"] = json.dumps(a)
                elif a:
                    c["args"] += a
    out_calls = []
    for idx in sorted(calls):
        c = calls[idx]
        if not c["name"]:
            continue
        out_calls.append({"id": c["id"] or "call_" + uuid.uuid4().hex[:12], "name": c["name"],
                          "arguments": _parse_args(c["args"])})
    return "".join(text), out_calls, ("length" if finish == "length" else "tool_calls" if out_calls else "stop")


def _call_anthropic(p, model, settings, system, messages, tools, on_event, cancel, keep):
    url = p["base_url"].rstrip("/") + "/v1/messages"
    body = {"model": model, "system": system, "messages": _to_anthropic(messages, keep), "stream": True,
            "max_tokens": int(settings.get("max_tokens", 4096)),
            "temperature": float(settings.get("temperature", 0.3))}
    if tools:
        body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                         for t in tools]
    text, blocks, finish = [], {}, "stop"
    for ev in _post_stream(url, _anthropic_headers(p), body, cancel):
        if "__nonstream__" in ev:
            ev = ev["__nonstream__"]
            finish = ev.get("stop_reason") or finish
            for i, b in enumerate(ev.get("content") or []):
                if b.get("type") == "text":
                    text.append(b["text"])
                    on_event("text", b["text"])
                elif b.get("type") == "tool_use":
                    blocks[i] = {"type": "tool_use", "id": b["id"], "name": b["name"], "json": json.dumps(b.get("input") or {})}
            break
        t = ev.get("type")
        if t == "error":
            err = ev.get("error") or {}
            raise ModelError(err.get("message") or str(err))
        if t == "message_start":
            u = (ev.get("message") or {}).get("usage") or {}
            on_event("usage", {"input": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                               + (u.get("cache_creation_input_tokens") or 0), "output": 0})
        if t == "message_delta":
            finish = (ev.get("delta") or {}).get("stop_reason") or finish
            if ev.get("usage"):
                on_event("usage", {"input": 0, "output": ev["usage"].get("output_tokens") or 0})
        if t == "content_block_start":
            b = ev.get("content_block") or {}
            blocks[ev.get("index", len(blocks))] = {"type": b.get("type"), "id": b.get("id"), "name": b.get("name"), "json": ""}
            if b.get("type") == "text" and b.get("text"):
                text.append(b["text"])
                on_event("text", b["text"])
        elif t == "content_block_delta":
            d = ev.get("delta") or {}
            dt = d.get("type")
            if dt == "text_delta":
                text.append(d.get("text", ""))
                on_event("text", d.get("text", ""))
            elif dt == "input_json_delta":
                blk = blocks.setdefault(ev.get("index", 0), {"type": "tool_use", "id": None, "name": None, "json": ""})
                blk["json"] += d.get("partial_json", "")
            elif dt == "thinking_delta":
                on_event("thinking", d.get("thinking", ""))
    calls = []
    for idx in sorted(blocks):
        b = blocks[idx]
        if b.get("type") == "tool_use" and b.get("name"):
            calls.append({"id": b.get("id") or "toolu_" + uuid.uuid4().hex[:12], "name": b["name"],
                          "arguments": _parse_args(b["json"])})
    return "".join(text), calls, ("length" if finish == "max_tokens" else "tool_calls" if calls else "stop")
