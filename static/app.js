"use strict";
/* Deskmate UI — plain JS, no build step. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };

const S = {
  settings: null, desktop: null, sessions: [], cur: null, run: null, attachments: [],
  filesPath: ".", freshSince: 0, draft: { provider: null, model: "", workspace: null }, view: "tasks",
};
const thread = $("#thread");
const emptyEl = $("#empty");

async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}) } };
  if (o.body && typeof o.body === "object" && !(o.body instanceof Blob)) {
    o.body = JSON.stringify(o.body); o.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, o);
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
let toastT;
function toast(msg, ms = 2800) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), ms);
}

/* ------------------------------------------------------------ markdown */
function inline(t) {
  t = esc(t);
  const codes = [];
  t = t.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  t = t.replace(/!\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)/g, '<img alt="$1" src="$2" style="max-width:100%">');
  t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  t = t.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
  t = t.replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<em>$2</em>");
  t = t.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return t.replace(/\u0000(\d+)\u0000/g, (_, n) => `<code>${codes[n]}</code>`);
}
const LIST_RE = /^\s*([-*+]|\d+[.)])\s+/;
function md(src) {
  const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
  let out = "", i = 0;
  const isBlockStart = (l) => /^```/.test(l) || /^#{1,6}\s/.test(l) || /^>/.test(l) || LIST_RE.test(l) || /^\s*\|.*\|\s*$/.test(l);
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if (/^```/.test(l)) {
      const buf = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      out += `<pre><code>${esc(buf.join("\n"))}</code></pre>`;
      continue;
    }
    if (!l.trim()) { i++; continue; }
    if ((m = l.match(/^(#{1,6})\s+(.*)$/))) { const n = Math.min(m[1].length, 4); out += `<h${n}>${inline(m[2])}</h${n}>`; i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { out += "<hr>"; i++; continue; }
    if (/^>/.test(l)) {
      const buf = []; while (i < lines.length && /^>/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ""));
      out += `<blockquote>${md(buf.join("\n"))}</blockquote>`; continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const cells = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const head = cells(l); i += 2;
      let t = "<table><thead><tr>" + head.map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>";
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) t += "<tr>" + cells(lines[i++]).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>";
      out += t + "</tbody></table>"; continue;
    }
    if (LIST_RE.test(l)) {
      const ordered = /^\s*\d/.test(l); const items = [];
      while (i < lines.length && (LIST_RE.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length))) {
        if (LIST_RE.test(lines[i])) items.push(lines[i].replace(LIST_RE, "")); else items[items.length - 1] += " " + lines[i].trim();
        i++;
      }
      const li = items.map((it) => {
        const tm = it.match(/^\[([ xX])\]\s+(.*)$/);
        return tm ? `<li style="list-style:none;margin-left:-1.2em">${tm[1] === " " ? "☐" : "☑"} ${inline(tm[2])}</li>` : `<li>${inline(it)}</li>`;
      }).join("");
      out += ordered ? `<ol>${li}</ol>` : `<ul>${li}</ul>`; continue;
    }
    const buf = [];
    while (i < lines.length && lines[i].trim() && !(buf.length && isBlockStart(lines[i]))) buf.push(lines[i++]);
    out += `<p>${buf.map(inline).join("<br>")}</p>`;
  }
  return out;
}
function decorateCode(el) {
  $$("pre", el).forEach((pre) => {
    if ($(".copy-btn", pre)) return;
    const b = h("button", "copy-btn", "Copy");
    b.onclick = () => { navigator.clipboard.writeText(pre.innerText.replace(/Copy$/, "")); b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1200); };
    pre.append(b);
  });
}

/* ------------------------------------------------------------ tool labels */
const base = (p) => String(p || "").split(/[\\/]/).filter(Boolean).pop() || p || ".";
const trunc = (s, n = 70) => { s = String(s ?? ""); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
function toolLabel(name, a = {}) {
  switch (name) {
    case "list_files": return ["📂", `Listed <b>${esc(trunc(a.path || "workspace"))}</b>`];
    case "read_file": return ["📄", `Read <b>${esc(base(a.path))}</b>`];
    case "write_file": return ["✏️", `Wrote <b>${esc(base(a.path))}</b>`];
    case "edit_file": return ["✏️", `Edited <b>${esc(base(a.path))}</b>`];
    case "search_files": return ["🔎", a.pattern ? `Searched files for <b>${esc(trunc(a.pattern, 50))}</b>` : `Found files <b>${esc(a.glob || "*")}</b>`];
    case "run_command": return [">_", `Ran <code>${esc(trunc(a.command, 80))}</code>`];
    case "web_search": return ["🌐", `Searched the web: <b>${esc(trunc(a.query, 60))}</b>`];
    case "fetch_url": return ["🔗", `Opened <b>${esc(trunc(String(a.url || "").replace(/^https?:\/\//, ""), 60))}</b>`];
    case "update_todos": return ["☑", "Updated the checklist"];
    case "remember": return ["🧠", `Saved to memory: ${esc(trunc(a.note, 60))}`];
    case "read_skill": return ["📘", `Loaded skill <b>${esc(a.name)}</b>`];
    case "github_copilot": return ["🐙", `GitHub Copilot: <b>${esc(trunc(a.task, 70))}</b>`];
    case "delegate_task": return ["🤝", `Helper agent: <b>${esc(trunc(a.title || a.task, 70))}</b>`];
    case "suggest_connectors": return ["🔌", `Looked for connectors: ${esc(trunc(a.need, 50))}`];
    case "suggest_skills": return ["📘", `Looked for skills: ${esc(trunc(a.need, 50))}`];
    case "computer": {
      const act = a.action || "";
      const xy = a.x != null ? ` at (${a.x}, ${a.y})` : "";
      const d = { screenshot: a.monitor ? `Screenshot of monitor ${a.monitor}` : "Took a screenshot", zoom: "Zoomed in", list_monitors: "Listed monitors", type: `Typed “${esc(trunc(a.text, 40))}”`, key: `Pressed <b>${esc(a.keys || a.text)}</b>`,
        scroll: `Scrolled ${(a.amount || -5) > 0 ? "up" : "down"}${xy}`, wait: `Waited ${a.seconds || 1}s`,
        drag: `Dragged (${a.x}, ${a.y}) → (${a.to_x}, ${a.to_y})`, move: `Moved mouse${xy}` }[act] || `${esc(act.replace("_", " "))}${xy}`;
      return ["🖱", `Desktop: ${d}`];
    }
  }
  const m = name.match(/^mcp__(.+?)__(.+)$/);
  if (m) return ["🔌", `<b>${esc(m[1])}</b> · ${esc(m[2])}`];
  return ["🔧", esc(name)];
}

/* ------------------------------------------------------------ thread rendering */
let turnEl = null, textEl = null, thinkEl = null, cards = {}, rafPending = false;
const nearBottom = () => thread.scrollHeight - thread.scrollTop - thread.clientHeight < 160;
function scrollEnd(force) { if (force || nearBottom()) requestAnimationFrame(() => (thread.scrollTop = thread.scrollHeight)); }
function resetThread() { thread.innerHTML = ""; turnEl = textEl = thinkEl = null; cards = {}; }
function showEmpty() { resetThread(); thread.append(emptyEl); }
function newTurn() { turnEl = h("div", "turn"); thread.append(turnEl); textEl = thinkEl = null; }
function ensureTurn() { if (!turnEl) newTurn(); }

function addUser(text, images = [], attachments = []) {
  emptyEl.remove();
  const wrap = h("div", "msg-user"); const b = h("div", "bubble");
  b.textContent = text;
  images.forEach((im) => { const i = h("img"); i.src = `data:${im.media_type};base64,${im.data}`; i.onclick = () => lightbox(i.src); b.append(i); });
  wrap.append(b); thread.append(wrap); turnEl = textEl = thinkEl = null;
  scrollEnd(true);
}
function renderText(el) { el.innerHTML = md(el._buf); decorateCode(el); }
function appendText(delta, live = true) {
  ensureTurn();
  if (!textEl) { textEl = h("div", "md"); textEl._buf = ""; turnEl.append(textEl); }
  textEl._buf += delta;
  if (!live) { renderText(textEl); return; }
  textEl.classList.add("cursor");
  if (!rafPending) {
    rafPending = true;
    requestAnimationFrame(() => { rafPending = false; $$(".md.cursor", thread).forEach(renderText); scrollEnd(); });
  }
}
function appendThinking(delta) {
  ensureTurn();
  if (!thinkEl) { thinkEl = h("details", "thinking", "<summary>Thinking…</summary><div></div>"); turnEl.append(thinkEl); }
  $("div", thinkEl).textContent += delta;
}
function stopCursors() { $$(".md.cursor", thread).forEach((e) => { e.classList.remove("cursor"); renderText(e); }); }
function notice(text, err) { const n = h("div", "notice" + (err ? " err" : "")); n.textContent = text; thread.append(n); turnEl = null; scrollEnd(); }

function toolCard(call, live) {
  const parentEl = call.parent && cards[call.parent];
  if (!parentEl) { ensureTurn(); stopCursors(); textEl = null; thinkEl = null; }
  const [ico, lbl] = toolLabel(call.name, call.arguments);
  const el = h("div", "tool");
  el.innerHTML = `<div class="tool-head"><span class="ico">${ico}</span><span class="lbl">${lbl}</span><span class="status ${live ? "run" : ""}">${live ? "running" : ""}</span></div>
    <div class="tool-body"><div class="k">Input</div><pre>${esc(JSON.stringify(call.arguments ?? {}, null, 2))}</pre><div class="out"></div></div>`;
  $(".tool-head", el).onclick = () => el.classList.toggle("open");
  if (call.name === "delegate_task") { el.append(h("div", "sub-status", live ? "starting…" : "")); el.append(h("div", "sub")); }
  if (parentEl) $(".sub", parentEl)?.append(el); else turnEl.append(el);
  cards[call.id] = el;
  if (live && call.needs_approval) askApproval(el, call);
  scrollEnd();
  return el;
}
function askApproval(el, call) {
  el.classList.add("awaiting");
  const st = $(".status", el); st.className = "status wait"; st.textContent = "needs approval";
  const what = call.name === "run_command" ? "run this command" : call.name === "computer" ? "do this on your desktop"
    : call.name.startsWith("mcp__") ? "use this connector" : "change this file";
  const bar = h("div", "approve", `<span class="q">Allow Deskmate to ${what}?</span>
    <button data-d="deny">Deny</button><button data-d="always">Allow all in this task</button><button class="primary" data-d="allow">Allow</button>`);
  el.append(bar);
  if (call.name !== "computer" || call.arguments?.action !== "type") el.classList.add("open");
  $$("button", bar).forEach((b) => (b.onclick = async () => {
    $$("button", bar).forEach((x) => (x.disabled = true));
    try { await api(`/api/runs/${S.run.id}/approve`, { method: "POST", body: { call_id: call.id, decision: b.dataset.d } }); }
    catch (e) { toast(e.message); $$("button", bar).forEach((x) => (x.disabled = false)); }
  }));
  $("button.primary", bar).focus({ preventScroll: true });
}
function approvalDone(id, decision) {
  const el = cards[id]; if (!el) return;
  el.classList.remove("awaiting", "open"); $(".approve", el)?.remove();
  const st = $(".status", el);
  if (decision === "deny") { st.className = "status err"; st.textContent = "declined"; }
  else { st.className = "status run"; st.textContent = "running"; }
}
function toolResult(id, content, isError, images = [], omitted) {
  const el = cards[id]; if (!el) return;
  const st = $(".status", el);
  if (!st.classList.contains("err") || !isError) { st.className = "status " + (isError ? "err" : "ok"); st.textContent = isError ? "error" : "done"; }
  if (st.textContent === "declined") st.className = "status err";
  const out = $(".out", el);
  out.innerHTML = `<div class="k">Result</div><pre>${esc(content)}</pre>`;
  images.forEach((im) => {
    const src = `data:${im.media_type};base64,${im.data}`;
    const big = h("img", "shot"); big.src = src; big.onclick = () => lightbox(src); out.append(big);
  });
  if (images.length) { // compact thumbnail visible without expanding
    const t = h("a", "thumb"); const i = h("img"); i.src = `data:${images[0].media_type};base64,${images[0].data}`;
    i.onclick = (e) => { e.stopPropagation(); lightbox(i.src); }; t.append(i); el.append(t);
  } else if (omitted) out.append(h("div", "k", "(image no longer stored)"));
  if (isError && el.parentElement) el.classList.remove("open");
}
function lightbox(src) { const lb = h("div", "lightbox"); const i = h("img"); i.src = src; lb.append(i); lb.onclick = () => lb.remove(); document.body.append(lb); }

function renderMessages(msgs) {
  resetThread();
  if (!msgs.length) { showEmpty(); return; }
  for (const m of msgs) {
    if (m.role === "user" && m.auto) notice(m.content.startsWith("[Deskmate] Your last reply") ? "↻ Continued after the output limit" : "↻ Kept going — checklist had open items");
    else if (m.role === "user") addUser(m.content.replace(/\n\n\[Attached files, saved in the workspace: (.*)\]$/, "\n📎 $1"), m.images || []);
    else if (m.role === "assistant") {
      ensureTurn(); textEl = null;
      if (m.content) appendText(m.content, false);
      (m.tool_calls || []).forEach((c) => toolCard(c, false));
    } else if (m.role === "tool") toolResult(m.tool_call_id, m.content, m.is_error, m.images || [], m.images_omitted);
    else if (m.role === "notice") notice(m.content, m.error);
  }
  $$(".tool .status:empty", thread).forEach((s) => { s.className = "status err"; s.textContent = "not run"; });
  scrollEnd(true);
}

/* ------------------------------------------------------------ runs */
function setRunning(on) {
  $("#stop").classList.toggle("hidden", !on);
  $("#send").textContent = on ? "Add to task" : "Send";
  $("#send").title = on ? "Send now — it's picked up at the next step without stopping the task" : "";
}
async function follow(runId, from = 0) {
  if (S.run?.ctrl) S.run.ctrl.abort();
  const run = { id: runId, count: from, ctrl: new AbortController(), sid: S.cur?.id };
  S.run = run; setRunning(true); S.freshSince = Date.now() - 2000;
  while (S.run === run) {
    try {
      const r = await fetch(`/api/runs/${runId}/events?from=${run.count}`, { signal: run.ctrl.signal });
      if (r.status === 404) { finishRun(run); return; }
      const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let k;
        while ((k = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
          if (!chunk.startsWith("data: ")) continue;
          const ev = JSON.parse(chunk.slice(6)); run.count++;
          if (S.run !== run) return;
          handleEvent(ev);
          if (ev.type === "done") { finishRun(run); return; }
        }
      }
    } catch (e) {
      if (e.name === "AbortError") return;
      await sleep(1200);
    }
  }
}
let filesT;
function handleEvent(ev) {
  switch (ev.type) {
    case "assistant_start": ensureTurn(); stopCursors(); textEl = null; thinkEl = null; break;
    case "text": appendText(ev.delta); break;
    case "thinking": appendThinking(ev.delta); break;
    case "tool_call": toolCard(ev, true); break;
    case "approval_result": approvalDone(ev.id, ev.decision); break;
    case "tool_result": toolResult(ev.id, ev.content, ev.is_error, ev.images || []); { const c = cards[ev.id]; const ss = c && $(":scope > .sub-status", c); if (ss) ss.textContent = ""; } break;
    case "todos": renderTodos(ev.todos); break;
    case "files_changed": clearTimeout(filesT); filesT = setTimeout(loadFiles, 500); break;
    case "title": $("#title").textContent = ev.title; loadSessions(); break;
    case "error": stopCursors(); notice(ev.message, true); break;
    case "user_message": { const q = $(".msg-user.queued", thread); if (q) { q.classList.remove("queued"); $(".qtag", q)?.remove(); } turnEl = null; break; }
    case "next_run": if (S.run) S.run.next = ev.run_id; break;
    case "sub_status": { const c = cards[ev.parent]; if (c) $(".sub-status", c).textContent = "Helper is " + ev.message; break; }
    case "suggestion": ensureTurn(); stopCursors(); textEl = null; turnEl.append(suggestionCard(ev)); scrollEnd(); break;
    case "notice": stopCursors(); notice(ev.message); break;
  }
}
async function finishRun(run) {
  if (run.next && S.run === run) { follow(run.next, 0); return; }
  if (S.run === run) S.run = null;
  stopCursors(); setRunning(false); turnEl = null;
  loadSessions(); loadFiles();
  if (S.cur && run.sid === S.cur.id) {
    try { S.cur = await api(`/api/sessions/${S.cur.id}`); renderTodos(S.cur.todos); speakLast(S.cur.messages); } catch { /* deleted */ }
  }
}

async function ensureSession() {
  if (S.cur) return S.cur;
  S.cur = await api("/api/sessions", { method: "POST", body: { provider: S.draft.provider, model: S.draft.model, workspace: S.draft.workspace, project: S.draft.project } });
  $("#title").contentEditable = "true";
  loadSessions(); loadFiles();
  return S.cur;
}
async function send(textOverride) {
  const input = $("#input");
  const text = (textOverride ?? input.value).trim();
  if (!text) return;
  if (text.startsWith("/") && textOverride === undefined) {
    closeSlash();
    const handled = await runSlash(text);
    if (handled) { input.value = ""; autoGrow(); return; }
  }
  try {
    await ensureSession();
    const atts = S.attachments.map((a) => a.name);
    const running = !!S.run;
    addUser(atts.length ? `${text}\n📎 ${atts.join(", ")}` : text);
    input.value = ""; autoGrow(); S.attachments = []; renderAttachments();
    const r = await api(`/api/sessions/${S.cur.id}/run`, { method: "POST", body: { message: text, attachments: atts } });
    if (r.queued) {
      const last = [...$$(".msg-user", thread)].pop();
      if (last) { last.classList.add("queued"); $(".bubble", last).append(h("span", "qtag", "queued — picked up at the next step")); }
      return;
    }
    if (running && S.run) S.run.ctrl.abort();
    newTurn(); follow(r.run_id, 0);
  } catch (e) { notice(e.message, true); }
}

/* ------------------------------------------------------------ sessions */
async function loadSessions() {
  try { S.sessions = (await api("/api/sessions")).sessions; } catch { return; }
  const list = $("#session-list"); list.innerHTML = "";
  for (const s of S.sessions) {
    if ((s.scheduled || (s.title || "").startsWith("⏰")) && S.cur?.id !== s.id) continue;
    const el = h("div", "sess" + (S.cur?.id === s.id ? " active" : ""));
    const pj = s.project && (S.projects || []).find((p) => p.id === s.project);
    el.innerHTML = `${s.active_run ? '<span class="dot" title="Running"></span>' : ""}<span class="t">${esc(s.title || "New task")}</span>${pj ? `<span class="ptag" title="${esc(pj.name)}">${esc(pj.name)}</span>` : ""}<button class="icon-btn del" title="Delete">✕</button>`;
    el.onclick = () => openSession(s.id);
    $(".del", el).onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`Delete "${s.title}"? Files in the workspace are kept.`)) return;
      await api(`/api/sessions/${s.id}`, { method: "DELETE" });
      if (S.cur?.id === s.id) newTask(); else loadSessions();
    };
    list.append(el);
  }
}
async function openSession(id) {
  setView("tasks"); closeMobile();
  if (S.run?.ctrl) S.run.ctrl.abort();
  S.run = null; setRunning(false);
  try { S.cur = await api(`/api/sessions/${id}`); } catch (e) { toast(e.message); return; }
  $("#title").textContent = S.cur.title; $("#title").contentEditable = "true";
  syncControls(); renderTodos(S.cur.todos); S.filesPath = "."; loadFiles(); loadSessions();
  const msgs = S.cur.messages;
  if (S.cur.active_run) {
    let idx = S.cur.run_msg_index;
    if (idx == null) { idx = msgs.map((m) => m.role).lastIndexOf("user") + 1; }
    renderMessages(msgs.slice(0, idx)); newTurn();
    follow(S.cur.active_run, 0);
  } else renderMessages(msgs);
}
function newTask(project) {
  if (S.run?.ctrl) S.run.ctrl.abort();
  S.run = null; S.cur = null; setRunning(false);
  const pj = typeof project === "string" ? (S.projects || []).find((p) => p.id === project) : null;
  S.draft = { provider: S.settings.active_provider, model: "", workspace: pj ? pj.workspace : null, project: pj ? pj.id : null };
  $("#title").textContent = "New task"; $("#title").contentEditable = "false";
  showEmpty(); syncControls(); renderTodos([]); S.filesPath = "."; loadFiles(); loadSessions(); setView("tasks"); closeMobile();
  $("#input").focus();
}

/* ------------------------------------------------------------ composer controls */
function curProviderId() { return S.cur?.provider || S.draft.provider || S.settings.active_provider; }
function providerById(id) { return S.settings.providers.find((p) => p.id === id) || S.settings.providers[0]; }
function syncControls() {
  const sel = $("#provider-select"); sel.innerHTML = "";
  S.settings.providers.forEach((p) => sel.append(new Option(p.name, p.id)));
  const p = providerById(curProviderId()); sel.value = p?.id || "";
  $("#model-input").value = (S.cur ? S.cur.model : S.draft.model) || p?.model || "";
  const ws = S.cur?.workspace || S.draft.workspace || S.settings.default_workspace;
  $("#workspace-chip span").textContent = base(ws); $("#workspace-chip").title = ws;
  const pid = S.cur ? S.cur.project : S.draft.project;
  const pj = pid && (S.projects || []).find((p) => p.id === pid);
  $("#project-chip").classList.toggle("hidden", !pj);
  if (pj) { $("#project-chip").textContent = "🗂 " + pj.name; $("#project-chip").onclick = () => openProject(pj.id); }
  $$("#mode-toggle button").forEach((b) => b.classList.toggle("on", b.dataset.mode === S.settings.approval_mode));
  fillModelList(p?.id, false);
}
const modelCache = {};
async function fillModelList(pid, force) {
  const dl = $("#model-list");
  if (!pid) return;
  if (!modelCache[pid] || force) {
    try { modelCache[pid] = (await api(`/api/models?provider=${encodeURIComponent(pid)}`)).models; }
    catch (e) { if (force) toast("Couldn't list models: " + e.message, 5000); modelCache[pid] = modelCache[pid] || []; }
  }
  dl.innerHTML = ""; modelCache[pid].forEach((m) => dl.append(new Option(m, m)));
  if (force) toast(`${modelCache[pid].length} models found`);
  const mi = $("#model-input");
  if (!mi.value && modelCache[pid].length) { mi.value = modelCache[pid][0]; saveModelChoice(); }
}
async function saveModelChoice() {
  const provider = $("#provider-select").value, model = $("#model-input").value.trim();
  if (S.cur) { S.cur = { ...S.cur, ...(await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { provider, model } })), messages: S.cur.messages }; }
  else S.draft = { ...S.draft, provider, model };
  // remember as the provider's default model, so new tasks start with it
  const p = providerById(provider);
  if (p && model && p.model !== model) { p.model = model; api("/api/settings", { method: "POST", body: { providers: S.settings.providers, active_provider: provider } }); S.settings.active_provider = provider; }
}

function autoGrow() { const t = $("#input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 240) + "px"; }
function renderAttachments() {
  const box = $("#attachments"); box.innerHTML = "";
  S.attachments.forEach((a, i) => {
    const el = h("span", "att", `📎 ${esc(a.name)} <button class="icon-btn sm">✕</button>`);
    $("button", el).onclick = () => { S.attachments.splice(i, 1); renderAttachments(); };
    box.append(el);
  });
}
async function uploadFiles(files) {
  if (!files.length) return;
  try {
    await ensureSession();
    for (const f of files) {
      const r = await api(`/api/sessions/${S.cur.id}/upload`, { method: "POST", body: f, headers: { "X-Filename": encodeURIComponent(f.name) } });
      S.attachments.push({ name: r.name });
    }
    renderAttachments(); loadFiles();
  } catch (e) { toast("Upload failed: " + e.message); }
}

/* ------------------------------------------------------------ side panel */
function renderTodos(todos) {
  const box = $("#todos");
  if (!todos || !todos.length) { box.className = "muted small"; box.textContent = "No checklist yet. Multi-step tasks show their plan here."; return; }
  box.className = ""; box.innerHTML = "";
  todos.forEach((t) => box.append(h("div", "todo " + t.status, `<span class="box">${t.status === "completed" ? "✓" : ""}</span><span class="txt">${esc(t.content)}</span>`)));
}
async function loadFiles() {
  const box = $("#files"), pathEl = $("#files-path");
  if (!S.cur) { pathEl.textContent = S.draft.workspace || S.settings?.default_workspace || ""; box.innerHTML = '<div class="muted small">Files appear here once the task starts.</div>'; return; }
  try {
    const r = await api(`/api/files?session=${S.cur.id}&path=${encodeURIComponent(S.filesPath)}`);
    pathEl.textContent = r.path === "." ? r.root : `${r.root}/${r.path}`; pathEl.title = pathEl.textContent;
    box.innerHTML = "";
    if (!r.items.length) box.innerHTML = '<div class="muted small">Empty folder.</div>';
    r.items.forEach((it) => {
      const fresh = !it.dir && it.mtime * 1000 > S.freshSince && S.freshSince > 0;
      const el = h("div", "file" + (fresh ? " fresh" : ""), `<span>${it.dir ? "📁" : fileIcon(it.name)}</span><span class="n">${esc(it.name)}</span><span class="s">${it.dir ? "" : size(it.size)}</span>`);
      el.title = it.path;
      el.onclick = () => {
        if (it.dir) { S.filesPath = it.path; loadFiles(); }
        else window.open(`/api/file?session=${S.cur.id}&path=${encodeURIComponent(it.path)}`, "_blank");
      };
      box.append(el);
    });
  } catch (e) { box.innerHTML = `<div class="error small">${esc(e.message)}</div>`; }
}
const size = (n) => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
function fileIcon(n) {
  const e = n.split(".").pop().toLowerCase();
  if (["png", "jpg", "jpeg", "gif", "webp", "svg"].includes(e)) return "🖼";
  if (["md", "txt", "docx", "pdf", "rtf"].includes(e)) return "📝";
  if (["csv", "xlsx", "xls", "json"].includes(e)) return "📊";
  if (["html", "htm"].includes(e)) return "🌐";
  if (["py", "js", "ts", "c", "cpp", "h", "rs", "go", "java", "sh", "bat", "ps1"].includes(e)) return "⌨";
  return "📄";
}
async function loadConnectors() {
  try {
    const r = await api("/api/mcp"); const box = $("#connectors");
    if (!r.servers.length) { box.innerHTML = '<span class="muted">None. Add MCP servers in Settings → Connectors.</span>'; return r; }
    box.innerHTML = r.servers.map((s) => `<div class="conn${s.status === "error" ? " clickable" : ""}" title="${esc(s.status === "error" ? (s.cause || s.error) + " — click for the fix" : s.tools.join(", "))}"><span class="led ${s.status}"></span>${esc(s.name)} <span class="muted">· ${s.status === "connected" ? s.tools.length + " tools" : s.status === "error" ? "needs attention →" : esc(s.status)}</span></div>`).join("");
    $$(".conn.clickable", box).forEach((el) => (el.onclick = () => openSettings("connectors")));
    return r;
  } catch { return null; }
}

/* ------------------------------------------------------------ views */
function setView(v) {
  S.view = v;
  $$(".nav-item[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
  $("#tasks-view").classList.toggle("hidden", v !== "tasks");
  $("#schedules-view").classList.toggle("hidden", v !== "schedules");
  $("#meetings-view").classList.toggle("hidden", v !== "meetings");
  $("#projects-view").classList.toggle("hidden", v !== "projects");
  if (v === "schedules") { $("#title").textContent = "Scheduled tasks"; $("#title").contentEditable = "false"; loadSchedules(); }
  else if (v === "projects") { $("#title").textContent = "Projects"; $("#title").contentEditable = "false"; showProjectList(); }
  else if (v === "meetings") { $("#title").textContent = "Meetings"; $("#title").contentEditable = "false"; loadMeetings(); }
  else if (!S.cur) $("#title").textContent = "New task";
  else $("#title").textContent = S.cur.title;
}
function closeMobile() { $("#app").classList.remove("show-sidebar"); }

/* ------------------------------------------------------------ schedules */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function schedText(s) {
  if (s.kind === "interval") return `Every ${s.interval_minutes} min`;
  if (s.kind === "once") return `Once at ${String(s.at || "").replace("T", " ")}`;
  const d = s.days && s.days.length < 7 ? (s.days.join() === "0,1,2,3,4" ? "Weekdays" : s.days.map((x) => DAYS[x]).join(", ")) : "Daily";
  return `${d} at ${s.time}`;
}
async function loadSchedules() {
  const box = $("#schedule-list");
  const r = await api("/api/schedules");
  box.innerHTML = r.schedules.length ? "" : '<p class="muted">No scheduled tasks yet.</p>';
  r.schedules.forEach((s) => {
    const el = h("div", "sched", `<div class="info"><div class="name">${esc(s.name || "Untitled")}</div><div class="pr">${esc(s.prompt)}</div>
      <div class="when">${esc(schedText(s))}${s.next_run ? " · next " + esc(s.next_run.replace("T", " ")) : ""}${s.enabled === false ? " · paused" : ""}${s.auto_approve ? " · runs without asking" : ""}</div></div>
      <label class="check" title="Enabled"><input type="checkbox" ${s.enabled !== false ? "checked" : ""}></label>
      ${s.session ? '<button data-a="thread">Thread</button>' : ""}<button data-a="run">Run now</button><button data-a="edit">Edit</button><button class="icon-btn" data-a="del" title="Delete">✕</button>`);
    $("input", el).onchange = async (e) => { await api("/api/schedules", { method: "POST", body: { ...s, enabled: e.target.checked } }); loadSchedules(); };
    $('[data-a="run"]', el).onclick = async () => { const r2 = await api(`/api/schedules/${s.id}/run`, { method: "POST" }); toast("Started"); await loadSessions(); openSession(r2.session); };
    $('[data-a="edit"]', el).onclick = () => editSchedule(s);
    if (s.session) $('[data-a="thread"]', el).onclick = () => openSession(s.session);
    $('[data-a="del"]', el).onclick = async () => { if (confirm("Delete this schedule?")) { await api(`/api/schedules/${s.id}`, { method: "DELETE" }); loadSchedules(); } };
    box.append(el);
  });
}
let editingSched = null;
function editSchedule(s) {
  editingSched = s || {};
  const d = $("#sched-dlg");
  $("#sc-name").value = s?.name || ""; $("#sc-prompt").value = s?.prompt || "";
  $("#sc-kind").value = s?.kind || "daily"; $("#sc-time").value = s?.time || "09:00";
  $("#sc-interval").value = s?.interval_minutes || 60; $("#sc-at").value = s?.at || "";
  $("#sc-ws").value = s?.workspace || ""; $("#sc-thread").value = s?.thread || "one"; $("#sc-model").value = s?.model || ""; $("#sc-auto").checked = !!s?.auto_approve;
  const pjs = $("#sc-project"); pjs.innerHTML = ""; pjs.append(new Option("— none —", ""));
  (S.projects || []).forEach((p) => pjs.append(new Option(p.name, p.id))); pjs.value = s?.project || "";
  const ps = $("#sc-provider"); ps.innerHTML = ""; S.settings.providers.forEach((p) => ps.append(new Option(p.name, p.id)));
  ps.value = s?.provider || S.settings.active_provider;
  const days = s?.days || [0, 1, 2, 3, 4, 5, 6];
  $("#sc-days").innerHTML = DAYS.map((n, i) => `<label><input type="checkbox" value="${i}" ${days.includes(i) ? "checked" : ""}>${n}</label>`).join("");
  schedKindUI(); d.showModal();
}
function schedKindUI() {
  const k = $("#sc-kind").value;
  $$(".sc-daily").forEach((e) => e.classList.toggle("hidden", k !== "daily"));
  $$(".sc-interval").forEach((e) => e.classList.toggle("hidden", k !== "interval"));
  $$(".sc-once").forEach((e) => e.classList.toggle("hidden", k !== "once"));
}

/* ------------------------------------------------------------ settings */
const PRESETS = {
  ollama: { name: "Ollama", type: "openai", base_url: "http://localhost:11434/v1" },
  lmstudio: { name: "LM Studio", type: "openai", base_url: "http://localhost:1234/v1" },
  llamacpp: { name: "llama.cpp", type: "openai", base_url: "http://localhost:8080/v1" },
  vllm: { name: "vLLM", type: "openai", base_url: "http://localhost:8000/v1" },
  openrouter: { name: "OpenRouter", type: "openai", base_url: "https://openrouter.ai/api/v1" },
  openai: { name: "OpenAI", type: "openai", base_url: "https://api.openai.com/v1" },
  groq: { name: "Groq", type: "openai", base_url: "https://api.groq.com/openai/v1" },
  anthropic: { name: "Anthropic", type: "anthropic", base_url: "https://api.anthropic.com" },
  githubmodels: { name: "GitHub Models", type: "openai", base_url: "https://models.github.ai/inference", model: "openai/gpt-4.1" },
  custom: { name: "Custom", type: "openai", base_url: "http://localhost:8000/v1" },
};
let draftProviders = [], draftActive = null;
function renderProviders() {
  const box = $("#providers"); box.innerHTML = "";
  draftProviders.forEach((p, i) => {
    const el = h("div", "prov" + (p.id === draftActive ? " active" : ""));
    el.innerHTML = `<div class="prov-head"><input type="radio" name="activeprov" ${p.id === draftActive ? "checked" : ""} title="Default for new tasks">
      <input class="pname" value="${esc(p.name)}"><button class="icon-btn" data-a="del" title="Remove">✕</button></div>
      <div class="grid">
        <label>Type<select data-k="type"><option value="openai">OpenAI-compatible</option><option value="anthropic">Anthropic</option></select></label>
        <label>Base URL<input data-k="base_url" value="${esc(p.base_url)}"></label>
        <label>API key (optional for local)<input data-k="api_key" type="password" value="${esc(p.api_key)}" autocomplete="off"></label>
        <label>Default model<span class="row"><input data-k="model" list="pm-${i}" value="${esc(p.model)}"><button data-a="fetch" title="Test connection & fetch models">Test</button></span><datalist id="pm-${i}"></datalist></label>
      </div><div class="small muted" data-msg></div>`;
    $("select", el).value = p.type;
    $('input[type="radio"]', el).onchange = () => { draftActive = p.id; renderProviders(); };
    $(".pname", el).oninput = (e) => (p.name = e.target.value);
    $$("[data-k]", el).forEach((inp) => (inp.oninput = inp.onchange = () => (p[inp.dataset.k] = inp.value)));
    $('[data-a="del"]', el).onclick = () => {
      if (draftProviders.length < 2) return toast("Keep at least one provider.");
      draftProviders.splice(i, 1); if (draftActive === p.id) draftActive = draftProviders[0].id; renderProviders();
    };
    $('[data-a="fetch"]', el).onclick = async () => {
      const msg = $("[data-msg]", el); msg.textContent = "Connecting…"; msg.className = "small muted";
      try {
        const r = await api("/api/models", { method: "POST", body: { provider: p } });
        const dl = $(`#pm-${i}`, el); dl.innerHTML = ""; r.models.forEach((m) => dl.append(new Option(m, m)));
        msg.textContent = `✓ Connected — ${r.models.length} models: ${r.models.slice(0, 8).join(", ")}${r.models.length > 8 ? "…" : ""}`;
        if (!p.model && r.models.length) { p.model = r.models[0]; $('[data-k="model"]', el).value = p.model; }
      } catch (e) { msg.textContent = "✕ " + e.message; msg.className = "small error"; }
    };
    box.append(el);
  });
}
async function openSettings(tab = "models") {
  const st = await api("/api/state"); S.settings = st.settings; S.desktop = st.desktop;
  const s = S.settings;
  draftProviders = JSON.parse(JSON.stringify(s.providers)); draftActive = s.active_provider; renderProviders();
  $("#s-workspace").value = s.default_workspace; $("#s-approval").value = s.approval_mode;
  $("#s-temp").value = s.temperature; $("#s-maxtok").value = s.max_tokens; $("#s-steps").value = s.max_steps;
  $("#s-tools").checked = s.use_tools; $("#s-searx").value = s.searxng_url; $("#s-custom").value = s.custom_instructions;
  $("#s-desktop").checked = s.desktop_enabled; $("#s-shotafter").checked = s.screenshot_after_action;
  $("#s-shotw").value = s.screenshot_max_width; $("#s-keep").value = s.keep_screenshots;
  $("#s-shotmon").value = String(s.screenshot_monitor || "all");
  $("#s-ctx").value = s.context_tokens; $("#s-substeps").value = s.subagent_max_steps;
  $("#s-autocont").checked = s.auto_continue; $("#s-subagents").checked = s.subagents;
  renderStarterSkills(); $("#sk-github").innerHTML = ""; $("#cx-results").innerHTML = ""; connectorSearch("");
  const ds = $("#desktop-status");
  ds.className = "callout " + (st.desktop.available ? "ok" : "bad");
  ds.textContent = st.desktop.available ? `✓ Desktop control is available (${st.os}).` : "Desktop control isn't available yet: " + st.desktop.reason;
  $("#desktop-preview").classList.add("hidden");
  $("#desktop-install").classList.toggle("hidden", st.desktop.available || !/pyautogui/.test(st.desktop.reason));
  $("#s-copilot").checked = !!s.copilot_enabled; $("#s-copilot-token").value = s.copilot_token || ""; $("#s-copilot-model").value = s.copilot_model || "";
  const cs = $("#copilot-status");
  cs.className = "callout small " + (st.copilot.available ? "ok" : "bad");
  cs.innerHTML = st.copilot.available ? "✓ GitHub Copilot SDK is installed." : esc(st.copilot.reason);
  if (!st.copilot.available && !st.frozen) { const b = h("button", "", "Install Copilot SDK"); b.style.marginLeft = "8px"; b.onclick = () => installPkg("copilot", b, () => openSettings("models")); cs.append(b); }
  S.appMode = st.app_mode;
  $("#app-opts").classList.toggle("hidden", !st.app_mode);
  $("#s-autostart").checked = !!st.autostart; $("#s-tray").checked = s.close_to_tray; $("#s-hotkey").checked = s.global_hotkey;
  $("#s-stt-engine").value = s.stt_engine; $("#s-stt-local").value = s.stt_local_model;
  $("#s-stt-url").value = s.stt_base_url; $("#s-stt-key").value = s.stt_api_key; $("#s-stt-model").value = s.stt_model;
  $("#s-stt-lang").value = s.stt_language; $("#s-chunk").value = s.meeting_chunk_seconds; $("#s-mfolder").value = s.meetings_folder;
  sttEngineUI(); voiceStatus($("#voice-status"));
  $("#s-mauto").value = s.meeting_auto || "off"; $("#s-msrc").value = s.meeting_native_sources || "both"; $("#s-asrc").value = s.ambient_sources || "mic";
  $("#s-msum").checked = !!s.meeting_auto_summarize; $("#s-mkeep").checked = s.meeting_keep_audio !== false;
  recStatusBox($("#rec-status"));
  $("#s-mcp").value = JSON.stringify(s.mcp_servers || {}, null, 2); $("#mcp-error").textContent = "";
  const mc = await loadConnectors();
  renderInstalledConnectors(mc);
  const sk = await api("/api/skills");
  $("#skills-dir").textContent = sk.dir;
  refreshSkillList();
  $("#s-memory").value = (await api("/api/memory")).memory;
  $("#settings-msg").textContent = "";
  selectTab(tab); $("#settings-dlg").showModal();
}
function selectTab(tab) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
  $$(".tabpane").forEach((p) => p.classList.toggle("hidden", p.dataset.pane !== tab));
}
async function saveSettings() {
  let mcpServers;
  try { mcpServers = JSON.parse($("#s-mcp").value.trim() || "{}"); if (mcpServers.mcpServers) mcpServers = mcpServers.mcpServers; }
  catch (e) { selectTab("connectors"); $("#mcp-error").textContent = "Connectors JSON is invalid: " + e.message; return; }
  const body = {
    providers: draftProviders, active_provider: draftActive,
    default_workspace: $("#s-workspace").value.trim(), approval_mode: $("#s-approval").value,
    temperature: parseFloat($("#s-temp").value) || 0, max_tokens: parseInt($("#s-maxtok").value) || 4096,
    max_steps: Math.max(0, parseInt($("#s-steps").value) || 0),
    context_tokens: parseInt($("#s-ctx").value) || 32000, subagent_max_steps: parseInt($("#s-substeps").value) || 40,
    auto_continue: $("#s-autocont").checked, subagents: $("#s-subagents").checked,
    screenshot_monitor: $("#s-shotmon").value, use_tools: $("#s-tools").checked,
    searxng_url: $("#s-searx").value.trim(), custom_instructions: $("#s-custom").value,
    desktop_enabled: $("#s-desktop").checked, screenshot_after_action: $("#s-shotafter").checked,
    screenshot_max_width: parseInt($("#s-shotw").value) || 1280, keep_screenshots: parseInt($("#s-keep").value) || 3,
    mcp_servers: mcpServers,
    stt_engine: $("#s-stt-engine").value, stt_local_model: $("#s-stt-local").value,
    stt_base_url: $("#s-stt-url").value.trim(), stt_api_key: $("#s-stt-key").value.trim(), stt_model: $("#s-stt-model").value.trim(),
    stt_language: $("#s-stt-lang").value.trim(), meeting_chunk_seconds: parseInt($("#s-chunk").value) || 30,
    meetings_folder: $("#s-mfolder").value.trim() || "Meetings",
    meeting_auto: $("#s-mauto").value, meeting_native_sources: $("#s-msrc").value, ambient_sources: $("#s-asrc").value,
    meeting_auto_summarize: $("#s-msum").checked, meeting_keep_audio: $("#s-mkeep").checked,
    close_to_tray: $("#s-tray").checked, global_hotkey: $("#s-hotkey").checked,
    copilot_enabled: $("#s-copilot").checked, copilot_token: $("#s-copilot-token").value.trim(), copilot_model: $("#s-copilot-model").value.trim(),
  };
  if (S.appMode) api("/api/ui/autostart", { method: "POST", body: { enabled: $("#s-autostart").checked } }).catch((e) => toast(e.message));
  try {
    S.settings = (await api("/api/settings", { method: "POST", body })).settings;
    await api("/api/memory", { method: "POST", body: { memory: $("#s-memory").value } });
    Object.keys(modelCache).forEach((k) => delete modelCache[k]);
    if (!S.cur) S.draft.provider = S.settings.active_provider;
    $("#settings-dlg").close(); syncControls(); toast("Settings saved");
    setTimeout(loadConnectors, 1500); setTimeout(loadConnectors, 6000);
  } catch (e) { $("#settings-msg").textContent = e.message; }
}
async function pickFolder(input) {
  toast("A folder picker opened on your desktop (check behind this window).", 4000);
  try {
    const r = await api("/api/pick-folder", { method: "POST" });
    if (r.path) input.value = r.path; else if (r.error) toast(r.error, 5000);
  } catch (e) { toast(e.message); }
}


/* ------------------------------------------------------------ audio, dictation, speech */
function pickMime() {
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"])
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) return m;
  return "";
}
const extFor = (m) => (m || "").includes("mp4") ? "m4a" : (m || "").includes("ogg") ? "ogg" : "webm";

async function openAudio(source) {
  if (!navigator.mediaDevices || !window.MediaRecorder) throw new Error("This browser can't record here. Use Chrome or Edge at http://127.0.0.1:8765.");
  const streams = [];
  try {
    if (source !== "system") streams.push(await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }));
    if (source !== "mic") {
      const d = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }, systemAudio: "include" });
      if (!d.getAudioTracks().length) {
        d.getTracks().forEach((t) => t.stop());
        throw new Error("No computer audio was shared. Choose “Entire screen” and switch on “Share system audio” (Chrome/Edge on Windows).");
      }
      streams.push(d);
    }
  } catch (e) {
    streams.forEach((st) => st.getTracks().forEach((t) => t.stop()));
    if (e.name === "NotAllowedError") throw new Error("Permission denied. Allow the microphone / screen share for 127.0.0.1 in the browser's site settings.");
    if (e.name === "NotFoundError") throw new Error("No microphone was found.");
    throw e;
  }
  const ctx = new AudioContext();
  const dest = ctx.createMediaStreamDestination();
  const an = ctx.createAnalyser(); an.fftSize = 1024;
  for (const st of streams) {
    const tracks = st.getAudioTracks(); if (!tracks.length) continue;
    const src = ctx.createMediaStreamSource(new MediaStream(tracks)); src.connect(dest); src.connect(an);
  }
  const buf = new Float32Array(an.fftSize);
  return {
    stream: dest.stream,
    level() { an.getFloatTimeDomainData(buf); let m = 0; for (const v of buf) m = Math.max(m, Math.abs(v)); return m; },
    close() { streams.forEach((st) => st.getTracks().forEach((t) => t.stop())); ctx.close().catch(() => {}); },
    onEnded(fn) { streams.forEach((st) => st.getTracks().forEach((t) => t.addEventListener("ended", fn))); },
  };
}

let dict = null;
function micUI(state) {
  const b = $("#mic-btn");
  b.classList.toggle("recording", state === "rec"); b.classList.toggle("busy", state === "busy");
  b.textContent = state === "busy" ? "…" : "🎤";
  b.title = state === "rec" ? "Listening… click to stop and transcribe" : "Dictate: click to start, click again to stop";
}
async function toggleDictation() {
  if (dict) { if (dict.rec.state !== "inactive") dict.rec.stop(); return; }
  let a;
  try { a = await openAudio("mic"); } catch (e) { toast(e.message, 7000); return; }
  const mime = pickMime();
  const rec = new MediaRecorder(a.stream, mime ? { mimeType: mime } : {});
  const parts = [];
  rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
  rec.onstop = async () => {
    a.close(); dict = null; micUI("busy");
    try {
      const blob = new Blob(parts, { type: rec.mimeType });
      const r = await api("/api/transcribe", { method: "POST", body: blob, headers: { "X-Filename": "dictation." + extFor(rec.mimeType) } });
      const t = (r.text || "").trim();
      if (!t) toast("Didn't catch anything.");
      else {
        const inp = $("#input"), pos = inp.selectionStart ?? inp.value.length;
        const before = inp.value.slice(0, pos), after = inp.value.slice(pos);
        const sep = before && !/\s$/.test(before) ? " " : "";
        inp.value = before + sep + t + after; autoGrow(); inp.focus();
        inp.selectionStart = inp.selectionEnd = (before + sep + t).length;
      }
    } catch (e) { toast(e.message, 7000); }
    micUI(null);
  };
  rec.start(); dict = { rec }; micUI("rec");
}

function getPref(k, d) { try { const v = localStorage.getItem("deskmate." + k); return v == null ? d : JSON.parse(v); } catch { return d; } }
function setPref(k, v) { try { localStorage.setItem("deskmate." + k, JSON.stringify(v)); } catch { /* ignore */ } }
S.speak = getPref("speak", false);
function speakUI() { const b = $("#speak-btn"); b.textContent = S.speak ? "🔊" : "🔈"; b.classList.toggle("on", S.speak); b.title = S.speak ? "Reading replies aloud (click to turn off)" : "Read replies aloud"; }
function plainText(mdText) {
  return String(mdText || "").replace(/```[\s\S]*?```/g, " (code omitted) ").replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/^#+\s*/gm, "")
    .replace(/[*_~>|]/g, "").replace(/^\s*[-+]\s+/gm, "").replace(/https?:\/\/\S+/g, "link");
}
function speakLast(msgs) {
  if (!S.speak || !window.speechSynthesis) return;
  const last = [...(msgs || [])].reverse().find((m) => m.role === "assistant" && (m.content || "").trim());
  if (!last) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(plainText(last.content).slice(0, 4000));
  speechSynthesis.speak(u);
}

/* ------------------------------------------------------------ meetings */
const MT = { st: null };
const fmtT = (sec) => { sec = Math.floor(sec); const h2 = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s2 = sec % 60; return (h2 ? h2 + ":" : "") + String(m).padStart(2, "0") + ":" + String(s2).padStart(2, "0"); };

async function voiceStatus(el, withInstall = true) {
  try {
    const st = await api("/api/voice/status");
    el.className = (el.id === "voice-status" ? "callout " : "small ") + (st.available ? "ok" : "bad");
    if (st.available) el.innerHTML = `✓ Transcription ready — ${st.engine === "local" ? "local Whisper on this PC" : "Whisper API"}.`;
    else {
      el.innerHTML = `⚠ ${esc(st.reason)}`;
      if (withInstall && st.engine === "local") {
        const b = h("button", "", "Install local transcription"); b.style.marginLeft = "8px";
        b.onclick = () => installPkg("transcription", b, () => voiceStatus(el, withInstall));
        el.append(b);
      }
    }
    return st;
  } catch (e) { el.textContent = e.message; return null; }
}
async function installPkg(what, btn, done) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = "Installing… (can take a few minutes)";
  try { const r = await api("/api/install", { method: "POST", body: { what } }); toast(r.message, 5000); done && done(); }
  catch (e) { toast(e.message, 9000); }
  btn.disabled = false; btn.textContent = old;
}

async function startMeeting() {
  if (MT.st || MT.native) return;
  const source = $("#mt-source").value;
  const rs = await api("/api/recorder").catch(() => null);
  if (rs?.available) {
    try {
      const m = await api("/api/meetings/native", { method: "POST", body: { title: $("#mt-title").value, sources: source === "system" ? "speakers" : source } });
      $("#mt-title").value = ""; toast("Recording"); watchNative(m.id); return;
    } catch (e) { toast(e.message, 7000); return; }
  }
  const vs = await api("/api/voice/status").catch(() => null);
  if (vs && !vs.available && !confirm("Transcription isn't set up yet, so audio will be kept and transcribed later (use Retry). Record anyway?")) return;
  let a;
  try { a = await openAudio(source); }
  catch (e) {
    toast(e.message + (S.appMode && source !== "mic" ? " — tip: use “open Meetings in your browser”." : ""), 9000);
    return;
  }
  let m;
  try { m = await api("/api/meetings", { method: "POST", body: { title: $("#mt-title").value, source } }); }
  catch (e) { a.close(); toast(e.message); return; }
  const st = { m, a, mime: pickMime(), t0: performance.now(), stopping: false, finished: false, queue: Promise.resolve(), sent: 0, done: 0, errors: 0, segPeak: 0, chunk: S.settings.meeting_chunk_seconds || 30 };
  MT.st = st;
  $("#rec-idle").classList.add("hidden"); $("#rec-live").classList.remove("hidden"); $("#rec-badge").classList.remove("hidden");
  $("#mt-live-title").textContent = m.title; $("#mt-title").value = "";
  showTranscriptBox({ ...m, segments: [] }, true);
  const startSeg = () => {
    const offset = (performance.now() - st.t0) / 1000, parts = [];
    const rec = new MediaRecorder(a.stream, st.mime ? { mimeType: st.mime } : {});
    rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
    rec.onstop = () => {
      const peak = st.segPeak; st.segPeak = 0;
      const blob = new Blob(parts, { type: rec.mimeType });
      if (peak > 0.015 && blob.size > 2000) uploadChunk(st, blob, offset, rec.mimeType);
      if (!st.stopping) startSeg(); else finishMeeting(st);
    };
    rec.start(); st.rec = rec;
    st.segTimer = setTimeout(() => rec.state !== "inactive" && rec.stop(), st.chunk * 1000);
  };
  startSeg();
  a.onEnded(() => stopMeeting());
  const cv = $("#mt-level"), g = cv.getContext("2d");
  const tick = () => {
    if (MT.st !== st || st.finished) return;
    const lv = a.level(); st.segPeak = Math.max(st.segPeak, lv);
    g.clearRect(0, 0, cv.width, cv.height);
    g.fillStyle = lv > 0.6 ? "#d33" : "#c96442"; g.fillRect(0, 0, Math.min(1, lv * 1.6) * cv.width, cv.height);
    $("#mt-timer").textContent = fmtT((performance.now() - st.t0) / 1000);
    requestAnimationFrame(tick);
  };
  tick(); meetingStatus(st);
}
function meetingStatus(st) {
  const pend = st.sent - st.done;
  $("#mt-status").textContent = (st.stopping ? "Finishing… " : "Recording. ") +
    `Transcript updates every ${st.chunk}s.` + (pend ? ` Transcribing ${pend} chunk${pend > 1 ? "s" : ""}…` : "") +
    (st.errors ? ` ${st.errors} chunk(s) failed and will be kept for Retry.` : "");
}
function uploadChunk(st, blob, offset, mime) {
  st.sent++; meetingStatus(st);
  st.queue = st.queue.then(async () => {
    try {
      const r = await api(`/api/meetings/${st.m.id}/chunk?offset=${offset.toFixed(1)}`, { method: "POST", body: blob, headers: { "X-Filename": "chunk." + extFor(mime) } });
      if (r.error) { st.errors++; toast("Transcription error: " + r.error, 6000); }
      (r.segments || []).forEach((sg) => appendSeg(sg));
    } catch (e) { st.errors++; toast(e.message, 6000); }
    st.done++; meetingStatus(st);
  });
}
function stopMeeting() {
  if (MT.native) {
    const id = MT.native; $("#mt-stop").disabled = true; $("#mt-status").textContent = "Stopping — transcribing the last part…";
    api(`/api/meetings/${id}/stop`, { method: "POST", body: {} }).catch((e) => toast(e.message));
    return;
  }
  const st = MT.st; if (!st || st.stopping) return;
  st.stopping = true; clearTimeout(st.segTimer); meetingStatus(st);
  $("#mt-stop").disabled = true;
  if (st.rec && st.rec.state !== "inactive") st.rec.stop(); else finishMeeting(st);
}
async function finishMeeting(st) {
  if (st.finished) return; st.finished = true;
  st.a.close();
  await st.queue;
  try { await api(`/api/meetings/${st.m.id}/stop`, { method: "POST", body: { duration: (performance.now() - st.t0) / 1000 } }); } catch { /* ignore */ }
  MT.st = null;
  $("#rec-idle").classList.remove("hidden"); $("#rec-live").classList.add("hidden"); $("#rec-badge").classList.add("hidden"); $("#mt-stop").disabled = false;
  toast("Meeting saved");
  if (S.view === "meetings") { showMeeting(st.m.id); loadMeetings(); }
}
function appendSeg(sg) {
  const box = $("#mt-view .segs"); if (!box || !sg.text) return;
  $(".muted", box)?.remove();
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  box.append(h("div", "tseg", `<span class="ts">${fmtT(sg.t)}</span><span>${esc(sg.text)}</span>`));
  if (atEnd) box.scrollTop = box.scrollHeight;
}
function showTranscriptBox(m, live) {
  const v = $("#mt-view"); v.className = "transcript"; v.dataset.id = m.id;
  const date = new Date(m.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const words = (m.segments || []).reduce((n, sg) => n + sg.text.split(/\s+/).filter(Boolean).length, 0);
  v.innerHTML = `<div class="tx-head"><span class="t">${esc(m.title)}</span>
    <span class="muted small">${date}${m.duration ? " · " + fmtT(m.duration) : ""}${live ? " · live" : " · " + words + " words"}</span></div>
    ${live ? "" : `<div class="row wrap" style="margin-bottom:8px">
      <button class="primary" data-a="sum">✨ Summarize into notes</button><button data-a="open">Open transcript</button>
      <button data-a="reveal">Show in folder</button>${m.pending?.length ? `<button data-a="retry">Retry ${m.pending.length} untranscribed</button>` : ""}
      <span class="spacer"></span><button class="icon-btn" data-a="del" title="Delete">🗑</button></div>
      ${m.last_error ? `<div class="error small">Last error: ${esc(m.last_error)}</div>` : ""}`}
    ${!live && m.audio_path ? `<audio controls preload="none" src="/api/meetings/${m.id}/audio" style="width:100%;margin:4px 0 8px"></audio>` : ""}
    ${!live && m.audio_status === "compressing" ? '<div class="muted small">Compressing the audio…</div>' : ""}
    ${!live && (m.audio_status || "").startsWith("error") ? `<div class="error small">Audio: ${esc(m.audio_status)}</div>` : ""}
    <div class="segs"></div>`;
  const segs = $(".segs", v);
  if (!(m.segments || []).some((sg) => sg.text)) segs.append(h("div", "muted small", live ? "Listening… the first lines appear after the first chunk is transcribed." : "No speech was transcribed."));
  (m.segments || []).slice().sort((x, y) => x.t - y.t).forEach(appendSeg);
  if (live) return;
  $('[data-a="sum"]', v).onclick = async (e) => {
    e.target.disabled = true;
    try { const r = await api(`/api/meetings/${m.id}/summarize`, { method: "POST", body: {} }); await loadSessions(); openSession(r.session); }
    catch (err) { toast(err.message); e.target.disabled = false; }
  };
  $('[data-a="open"]', v).onclick = () => window.open(`/api/meetings/${m.id}/transcript`, "_blank");
  $('[data-a="reveal"]', v).onclick = () => api(`/api/meetings/${m.id}/transcript?reveal=1`).catch((err) => toast(err.message));
  const rb = $('[data-a="retry"]', v);
  if (rb) rb.onclick = async () => { rb.disabled = true; try { await api(`/api/meetings/${m.id}/retry`, { method: "POST" }); } catch (err) { toast(err.message); } showMeeting(m.id); };
  if (rb && m.retrying) { rb.disabled = true; rb.textContent = `Transcribing… ${m.pending.length} left`; }
  if (m.retrying) setTimeout(() => { if ($("#mt-view").dataset.id === m.id) { showMeeting(m.id); loadMeetings(); } }, 4000);
  $('[data-a="del"]', v).onclick = async () => {
    if (!confirm(`Delete "${m.title}"?`)) return;
    const alsoFile = confirm("Also delete the transcript file from your workspace?\nOK = delete it, Cancel = keep the file");
    await api(`/api/meetings/${m.id}?transcript=${alsoFile ? 1 : 0}`, { method: "DELETE" });
    v.className = "hidden"; loadMeetings();
  };
}
async function showMeeting(id) {
  try {
    const m = await api(`/api/meetings/${id}`);
    if (m.status === "recording" && m.native) { watchNative(id); return; }
    showTranscriptBox(m, false); $("#mt-view").scrollIntoView({ behavior: "smooth", block: "start" });
    if (m.audio_status === "compressing") setTimeout(() => { if ($("#mt-view").dataset.id === id) showMeeting(id); }, 3000);
  } catch (e) { toast(e.message); }
}
/* native (in-app) recordings: live view by polling */
async function watchNative(id) {
  MT.native = id; MT.nativeShown = 0;
  $("#rec-idle").classList.add("hidden"); $("#rec-live").classList.remove("hidden"); $("#rec-badge").classList.remove("hidden");
  const m0 = await api(`/api/meetings/${id}`);
  $("#mt-live-title").textContent = m0.title; showTranscriptBox({ ...m0, segments: [] }, true);
  $("#mt-stop").disabled = false;
  const cv = $("#mt-level"), g = cv.getContext("2d");
  const tick = async () => {
    if (MT.native !== id) return;
    try {
      const [m, rs] = await Promise.all([api(`/api/meetings/${id}`), api("/api/recorder")]);
      const a = rs.active.find((x) => x.id === id);
      const segs = (m.segments || []).slice().sort((x, y) => x.t - y.t);
      segs.slice(MT.nativeShown).forEach(appendSeg); MT.nativeShown = segs.length;
      $("#mt-timer").textContent = fmtT(a ? (Date.now() / 1000 - a.started) : m.duration || 0);
      const lv = a ? a.level : 0; g.clearRect(0, 0, cv.width, cv.height); g.fillStyle = "#c96442"; g.fillRect(0, 0, Math.min(1, lv * 1.6) * cv.width, cv.height);
      $("#mt-status").textContent = (a ? `Recording ${({ both: "mic + speakers", mic: "microphone", speakers: "speakers" })[a.sources] || a.sources}${a.auto ? " (started automatically)" : ""}. Transcript updates every ${S.settings.meeting_chunk_seconds || 30}s.` : "Finishing…") + (a?.errors?.length ? " ⚠ " + a.errors.join("; ") : "") + (m.last_error ? " ⚠ " + m.last_error : "");
      if (!a && m.status !== "recording") { endNativeView(id); return; }
    } catch { /* keep polling */ }
    setTimeout(tick, 1500);
  };
  tick();
}
function endNativeView(id) {
  MT.native = null;
  $("#rec-idle").classList.remove("hidden"); $("#rec-live").classList.add("hidden"); $("#rec-badge").classList.add("hidden");
  if (S.view === "meetings") { showMeeting(id); loadMeetings(); }
}
async function recStatusBox(el) {
  try {
    const r = await api("/api/recorder");
    el.className = "callout small " + (r.available ? "ok" : "bad");
    el.innerHTML = r.available ? `✓ Can record this PC's mic and speakers. ${esc(r.auto_reason || "")}` : "⚠ " + esc(r.reason);
    if (!r.available && !S.frozen) { const b = h("button", "", "Install recording support"); b.style.marginLeft = "8px"; b.onclick = () => installPkg("meetings", b, () => recStatusBox(el)); el.append(b); }
    return r;
  } catch { return null; }
}
async function loadMeetings() {
  if (!MT.st) voiceStatus($("#stt-status"));
  const rs = await recStatusBox($("#auto-rec"));
  if (rs) {
    $("#native-note").classList.toggle("hidden", !rs.available); $("#browser-note").classList.toggle("hidden", rs.available);
    $("#app-browser-hint").classList.toggle("hidden", !S.appMode || rs.available);
    $("#auto-rec").innerHTML = (rs.available ? "" : "⚠ " + esc(rs.reason) + "<br>") + `<b>Auto-record:</b> ${esc(({ off: "off", meeting_apps: "when a meeting app uses the mic", any_mic: "whenever the mic is in use", always: "always on" })[rs.auto_mode] || rs.auto_mode)} — ${esc(rs.auto_reason || "")} <button class="icon-btn sm" id="auto-rec-settings">change</button>`;
    $("#auto-rec-settings").onclick = () => openSettings("voice");
    const live = rs.active[0];
    if (live && !MT.native && !MT.st) watchNative(live.id);
  }
  const r = await api("/api/meetings").catch(() => ({ meetings: [] }));
  const box = $("#meeting-list"); box.innerHTML = r.meetings.length ? "" : '<p class="muted">No meetings yet.</p>';
  r.meetings.forEach((m) => {
    const date = new Date(m.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    const el = h("div", "mt-item", `<span>${m.status === "recording" ? '<span class="rec-dot"></span>' : "🎙"}</span><div class="info"><div><b>${esc(m.title)}</b></div>
      <div class="meta">${date} · ${fmtT(m.duration || 0)} · ${m.words} words${m.audio_path ? " · 🔊 audio" : ""}${m.kind === "ambient" ? " · always-on" : ""}${m.pending?.length ? ` · ${m.pending.length} untranscribed` : ""}</div></div>`);
    el.onclick = () => showMeeting(m.id);
    box.append(el);
  });
}

function sttEngineUI() {
  const api_ = $("#s-stt-engine").value === "api";
  $$(".stt-api").forEach((e) => e.classList.toggle("hidden", !api_));
  $$(".stt-local").forEach((e) => e.classList.toggle("hidden", api_));
}
const STT_PRESETS = {
  openai: ["https://api.openai.com/v1", "whisper-1"],
  groq: ["https://api.groq.com/openai/v1", "whisper-large-v3"],
  local: ["http://localhost:8000/v1", "Systran/faster-whisper-small"],
};
function wireVoice() {
  $("#mic-btn").onclick = toggleDictation;
  speakUI();
  $("#speak-btn").onclick = () => {
    if (window.speechSynthesis?.speaking) { speechSynthesis.cancel(); if (S.speak) return; }
    S.speak = !S.speak; setPref("speak", S.speak); speakUI();
    toast(S.speak ? "Replies will be read aloud" : "Read-aloud off");
  };
  $("#mt-start").onclick = startMeeting;
  $("#mt-stop").onclick = stopMeeting;
  $("#s-stt-engine").onchange = sttEngineUI;
  $$("[data-stt]").forEach((b) => (b.onclick = () => { const [u, m] = STT_PRESETS[b.dataset.stt]; $("#s-stt-url").value = u; $("#s-stt-model").value = m; }));
  $("#desktop-install").onclick = (e) => installPkg("desktop", e.target, () => openSettings("desktop"));
  $("#mt-open-browser").onclick = () => api("/api/ui/open-browser", { method: "POST", body: { hash: "#meetings" } });
  window.addEventListener("beforeunload", (e) => { if (MT.st) { e.preventDefault(); e.returnValue = ""; } });
}


/* ------------------------------------------------------------ projects */
async function loadProjects() {
  try { S.projects = (await api("/api/projects")).projects; } catch { S.projects = []; }
  return S.projects;
}
async function showProjectList() {
  $("#projects-list-page").classList.remove("hidden"); $("#project-page").classList.add("hidden");
  await loadProjects();
  const g = $("#project-grid"); g.innerHTML = "";
  if (!S.projects.length) g.innerHTML = '<p class="muted">No projects yet.</p>';
  S.projects.forEach((p) => {
    const el = h("div", "pcard", `<div class="pn">🗂 ${esc(p.name)}</div><div class="pd">${esc(p.description || p.instructions || "No description")}</div>
      <div class="pm">${p.task_count} task${p.task_count === 1 ? "" : "s"} · ${esc(base(p.workspace))}</div>`);
    el.onclick = () => openProject(p.id);
    g.append(el);
  });
}
async function openProject(id) {
  setView("projects");
  let p;
  try { p = await api(`/api/projects/${id}`); } catch (e) { toast(e.message); return; }
  S.curProject = p;
  $("#projects-list-page").classList.add("hidden"); $("#project-page").classList.remove("hidden");
  $("#title").textContent = p.name;
  $("#pj-name").value = p.name; $("#pj-desc").value = p.description || ""; $("#pj-instr").value = p.instructions || "";
  $("#pj-mem").value = p.memory || ""; $("#pj-ws").value = p.workspace; $("#pj-msg").textContent = "";
  const box = $("#pj-tasks"); box.innerHTML = p.tasks.length ? "" : '<p class="muted small">No tasks yet.</p>';
  p.tasks.forEach((t) => {
    const el = h("div", "sess", `${t.active_run ? '<span class="dot"></span>' : ""}<span class="t">${esc(t.title)}</span><span class="muted small">${new Date(t.updated * 1000).toLocaleDateString()}</span>`);
    el.onclick = () => openSession(t.id); box.append(el);
  });
}
async function saveProject() {
  const body = { name: $("#pj-name").value.trim() || "Untitled project", description: $("#pj-desc").value.trim(),
    instructions: $("#pj-instr").value, memory: $("#pj-mem").value, workspace: $("#pj-ws").value.trim() };
  try {
    const p = await api(`/api/projects/${S.curProject.id}`, { method: "PATCH", body });
    S.curProject = { ...S.curProject, ...p }; $("#pj-msg").textContent = "Saved"; $("#title").textContent = p.name;
    await loadProjects(); loadSessions();
  } catch (e) { $("#pj-msg").textContent = e.message; }
}
function wireProjects() {
  $("#new-project").onclick = async () => {
    const name = prompt("Project name"); if (!name) return;
    const p = await api("/api/projects", { method: "POST", body: { name } }); await loadProjects(); openProject(p.id);
  };
  $("#project-back").onclick = () => showProjectList();
  $("#pj-save").onclick = saveProject;
  $("#pj-browse").onclick = () => pickFolder($("#pj-ws"));
  $("#pj-open").onclick = () => api("/api/open", { method: "POST", body: { data_dir: false, path_abs: $("#pj-ws").value } }).catch(() => toast("Save the project first, then open a task to browse its folder."));
  $("#project-new-task").onclick = async () => { await saveProject(); newTask(S.curProject.id); };
  $("#project-delete").onclick = async () => {
    if (!confirm(`Delete project "${S.curProject.name}"? Its files stay on disk.`)) return;
    const alsoTasks = confirm("Also delete the project's tasks?\nOK = delete tasks, Cancel = keep them as normal tasks");
    await api(`/api/projects/${S.curProject.id}?tasks=${alsoTasks ? 1 : 0}`, { method: "DELETE" });
    await loadProjects(); loadSessions(); showProjectList();
  };
}

/* ------------------------------------------------------------ connector & skill galleries */
function galleryItem(e, kind, onDone) {
  const el = h("div", "gitem");
  const installed = e.installed;
  el.innerHTML = `<div class="gn">${esc(e.name)} ${e.source === "registry" ? '<span class="badge">registry</span>' : e.category ? `<span class="badge">${esc(e.category)}</span>` : ""}${installed ? '<span class="badge">added</span>' : ""}</div>
    <div class="gd">${esc(e.description || "")}</div>
    ${e.requires ? `<div class="gr">Needs: ${esc(e.requires)}</div>` : ""}${e.full_name ? `<div class="gr mono">${esc(e.full_name)}</div>` : ""}
    <div class="gf"></div><div class="gb"></div>`;
  const form = $(".gf", el), bar = $(".gb", el);
  (e.inputs || []).forEach((i) => {
    const inp = h("input"); inp.placeholder = i.label + (i.optional ? " (optional)" : ""); inp.dataset.key = i.key;
    if (i.secret) { inp.type = "password"; inp.autocomplete = "off"; }
    if (i.placeholder && !i.secret) inp.title = "e.g. " + i.placeholder;
    form.append(inp);
  });
  if (e.website) { const a = h("a", "small", "info ↗"); a.href = e.website; a.target = "_blank"; a.style.marginRight = "auto"; bar.append(a); }
  const b = h("button", "primary", kind === "connector" ? (installed ? "Re-add" : "Add") : (installed ? "Reinstall" : "Install"));
  b.onclick = async () => {
    b.disabled = true; b.textContent = kind === "connector" ? "Adding…" : "Installing…";
    try {
      if (kind === "connector") {
        const values = {}; $$("input", form).forEach((i) => (values[i.dataset.key] = i.value.trim()));
        const r = await api("/api/connectors/add", { method: "POST", body: { entry: e, values } });
        toast(`Added “${r.name}”. Connecting…`); setTimeout(refreshConnectorStatus, 2500); setTimeout(refreshConnectorStatus, 8000);
      } else {
        const body = e.source === "github" ? { source: "github", repo: e.repo, path: e.path, ref: e.ref } : { source: "starter", folder: e.folder };
        const r = await api("/api/skills/install", { method: "POST", body }); toast(`Installed skill “${r.installed}”`);
      }
      b.textContent = "✓ Done"; onDone && onDone();
    } catch (err) { toast(err.message, 7000); b.disabled = false; b.textContent = kind === "connector" ? "Add" : "Install"; }
  };
  bar.append(b);
  return el;
}
function suggestionCard(ev) {
  const card = h("div", "suggest", `<div class="sh">${ev.kind === "connector" ? "🔌 Suggested connectors" : "📘 Suggested skills"} for “${esc(ev.need)}”</div><div class="gallery"></div>`);
  ev.items.forEach((it) => $(".gallery", card).append(galleryItem(it, ev.kind)));
  return card;
}
let cxT;
async function connectorSearch(q) {
  const box = $("#cx-results"); box.innerHTML = '<span class="muted small">Searching…</span>';
  try {
    const r = await api(`/api/catalog/connectors?q=${encodeURIComponent(q)}&registry=${q ? 1 : 0}`);
    box.innerHTML = "";
    [...r.curated, ...r.registry].forEach((e) => box.append(galleryItem(e, "connector", refreshConnectorStatus)));
    if (r.error) box.append(h("div", "error small", esc(r.error)));
    if (!box.children.length) box.innerHTML = '<span class="muted small">Nothing found. Try other words.</span>';
  } catch (e) { box.innerHTML = `<span class="error small">${esc(e.message)}</span>`; }
}
async function refreshConnectorStatus() {
  const mc = await loadConnectors(); renderInstalledConnectors(mc);
  try { const st = await api("/api/state"); S.settings = st.settings; $("#s-mcp").value = JSON.stringify(st.settings.mcp_servers || {}, null, 2); } catch { /* ignore */ }
}
function renderInstalledConnectors(mc) {
  const box = $("#mcp-status"); box.innerHTML = "";
  if (!mc?.servers?.length) { box.innerHTML = '<span class="muted">None yet.</span>'; return; }
  mc.servers.forEach((x) => {
    const bad = x.status === "error";
    const el = h("div", "conn-card" + (bad ? " bad" : ""));
    el.innerHTML = `<div class="conn"><span class="led ${x.status}"></span><b>${esc(x.name)}</b>&nbsp;<span class="muted">${esc(x.status === "connected" ? x.tools.length + " tools" : x.status)}</span><span class="spacer"></span></div>
      ${bad ? `<div class="diag"><div><b>What's wrong:</b> ${esc(x.cause || x.error || "It stopped unexpectedly.")}</div><div><b>How to fix:</b> ${esc(x.fix || "See the log.")}</div>${x.error ? `<div class="muted small mono">${esc(x.error)}</div>` : ""}</div>` : ""}
      <div class="row wrap small"></div>
      ${x.log ? `<details><summary class="small muted">Log</summary><pre class="log">${esc(x.log)}</pre></details>` : ""}
      <div class="muted small mono" title="command">${esc(x.command || "")}</div>`;
    const bar = $(".row", el), btn = (t, f, cls = "") => { const b = h("button", cls, t); b.onclick = f; bar.append(b); return b; };
    btn("Retry", async (e) => { e.target.disabled = true; await api("/api/connectors/retry", { method: "POST", body: { name: x.name } }); toast("Restarting " + x.name + "…"); setTimeout(refreshConnectorStatus, 3000); setTimeout(refreshConnectorStatus, 10000); });
    if (x.fix_cmd) btn("Run fix in terminal", () => api("/api/connectors/terminal", { method: "POST", body: { name: x.name, command: x.fix_cmd } }).then(() => toast("A terminal opened — finish there, then click Retry.", 6000)).catch((e) => toast(e.message)), "primary");
    if (!/^https?:/.test(x.command || "")) btn("Open in terminal", () => api("/api/connectors/terminal", { method: "POST", body: { name: x.name } }).then(() => toast("Running it in a terminal so you can see what it says.", 5000)).catch((e) => toast(e.message)));
    btn("Remove", async () => { if (!confirm(`Remove connector "${x.name}"?`)) return; await api("/api/connectors/remove", { method: "POST", body: { name: x.name } }); refreshConnectorStatus(); });
    box.append(el);
  });
}
async function renderStarterSkills() {
  const box = $("#sk-starter"); box.innerHTML = "";
  const r = await api("/api/catalog/skills?source=starter");
  r.skills.forEach((sk) => box.append(galleryItem(sk, "skill", refreshSkillList)));
}
async function refreshSkillList() {
  const sk = await api("/api/skills");
  $("#skills-list").innerHTML = "";
  if (!sk.skills.length) $("#skills-list").innerHTML = '<span class="muted">No skills yet.</span>';
  sk.skills.forEach((x) => {
    const el = h("div", "skill row", `<span style="flex:1"><b>${esc(x.name)}</b> <span class="muted">— ${esc(x.description || "no description")}</span></span>`);
    const rm = h("button", "icon-btn sm", "Remove");
    rm.onclick = async () => { if (!confirm(`Remove skill "${x.name}"?`)) return; await api(`/api/skills/${encodeURIComponent(x.folder)}`, { method: "DELETE" }); refreshSkillList(); renderStarterSkills(); };
    el.append(rm); $("#skills-list").append(el);
  });
}
function wireGalleries() {
  $("#cx-search").onclick = () => connectorSearch($("#cx-q").value.trim());
  $("#cx-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); connectorSearch($("#cx-q").value.trim()); } });
  $("#sk-browse").onclick = async () => {
    const box = $("#sk-github"); box.innerHTML = '<span class="muted small">Loading from GitHub…</span>';
    try {
      const r = await api(`/api/catalog/skills?source=github&repo=${encodeURIComponent($("#sk-repo").value.trim())}&path=${encodeURIComponent($("#sk-path").value.trim())}`);
      box.innerHTML = r.skills.length ? "" : '<span class="muted small">No skill folders (with SKILL.md) found there.</span>';
      r.skills.forEach((sk) => box.append(galleryItem(sk, "skill", refreshSkillList)));
    } catch (e) { box.innerHTML = `<span class="error small">${esc(e.message)}</span>`; }
  };
}


/* ------------------------------------------------------------ slash commands */
const SLASH = [
  { n: "help", d: "List every command" },
  { n: "new", a: "[task]", d: "Start a new task (optionally with a first message)" },
  { n: "clear", d: "Fresh task in the same project and folder" },
  { n: "stop", d: "Stop the running task" },
  { n: "retry", d: "Run your last message again" },
  { n: "continue", d: "Tell the AI to keep going" },
  { n: "compact", d: "Summarise the conversation so far to free up the model's memory" },
  { n: "model", a: "[name]", d: "Switch model, or list available models" },
  { n: "provider", a: "[name]", d: "Switch model provider" },
  { n: "mode", a: "ask|auto", d: "Ask before actions, or run without asking" },
  { n: "allow-all", d: "Allow every action for the rest of this task" },
  { n: "project", a: "[name]", d: "Move this task into a project (or open Projects)" },
  { n: "workspace", a: "[path]", d: "Change this task's working folder" },
  { n: "files", d: "Open the working folder" },
  { n: "rename", a: "<title>", d: "Rename this task" },
  { n: "delete", d: "Delete this task" },
  { n: "export", d: "Download this task as Markdown" },
  { n: "copy", d: "Copy the last reply" },
  { n: "usage", d: "Token usage for this task" },
  { n: "init", d: "Survey the folder and write DESKMATE.md instructions for future tasks" },
  { n: "remember", a: "<fact>", d: "Save a fact to memory" },
  { n: "memory", d: "View or edit memory" },
  { n: "skills", d: "List installed skills" },
  { n: "skill", a: "<name> [task]", d: "Run a task using a specific skill" },
  { n: "connectors", d: "Add or manage connectors (MCP)" },
  { n: "mcp", d: "Same as /connectors" },
  { n: "copilot", a: "<task>", d: "Hand a coding task to GitHub Copilot" },
  { n: "screenshot", a: "[monitor]", d: "Have the AI look at your screen(s)" },
  { n: "schedule", a: "[prompt]", d: "Create a scheduled task" },
  { n: "meeting", d: "Open the meeting recorder" },
  { n: "dictate", d: "Start voice dictation" },
  { n: "speak", d: "Toggle reading replies aloud" },
  { n: "commands", d: "Open your custom commands folder" },
  { n: "settings", a: "[tab]", d: "Open settings (models, behavior, desktop, voice, connectors, skills)" },
];
let SL = { items: [], sel: 0, custom: [], skills: [], loadedFor: null };
async function loadCustomCommands() {
  const key = S.cur?.id || "-";
  if (SL.loadedFor === key) return;
  try { const r = await api(`/api/commands${S.cur ? "?session=" + S.cur.id : ""}`); SL.custom = r.custom; SL.skills = r.skills; SL.dir = r.dir; SL.loadedFor = key; }
  catch { SL.custom = []; SL.skills = []; }
}
function allCommands() {
  const builtin = new Set(SLASH.map((c) => c.n));
  return [
    ...SLASH.map((c) => ({ ...c, g: "Commands" })),
    ...SL.custom.filter((c) => !builtin.has(c.name)).map((c) => ({ n: c.name, a: "[details]", d: c.description, g: "Your commands", src: c.source, body: c.body })),
    ...SL.skills.filter((c) => !builtin.has(c.name)).map((c) => ({ n: c.name, a: "[task]", d: c.description, g: "Skills", skill: c.skill })),
  ];
}
function closeSlash() { $("#slash-menu").classList.add("hidden"); SL.items = []; }
async function updateSlash() {
  const v = $("#input").value;
  const m = v.match(/^\/([\w.-]*)$/);
  if (!m) { closeSlash(); return; }
  await loadCustomCommands();
  const q = m[1].toLowerCase();
  const all = allCommands();
  SL.items = all.filter((c) => c.n.startsWith(q)).concat(q ? all.filter((c) => !c.n.startsWith(q) && (c.n.includes(q) || (c.d || "").toLowerCase().includes(q))) : []);
  SL.sel = 0;
  renderSlash();
}
function renderSlash() {
  const box = $("#slash-menu");
  if (!SL.items.length) { box.classList.add("hidden"); return; }
  box.innerHTML = ""; let g = null;
  SL.items.slice(0, 60).forEach((c, i) => {
    if (c.g !== g) { g = c.g; box.append(h("div", "sl-group", esc(g))); }
    const el = h("div", "sl-item" + (i === SL.sel ? " sel" : ""), `<span class="n">/${esc(c.n)}</span>${c.a ? `<span class="a">${esc(c.a)}</span>` : ""}<span class="d">${esc(c.d || "")}</span>${c.src === "workspace" ? '<span class="src">folder</span>' : ""}`);
    el.onmousedown = (e) => { e.preventDefault(); acceptSlash(i); };
    box.append(el);
  });
  box.classList.remove("hidden");
  $(".sl-item.sel", box)?.scrollIntoView({ block: "nearest" });
}
function acceptSlash(i) {
  const c = SL.items[i]; if (!c) return;
  const inp = $("#input"); inp.value = "/" + c.n + " "; closeSlash(); inp.focus(); autoGrow();
}
function slashKey(e) {
  if ($("#slash-menu").classList.contains("hidden") || !SL.items.length) return false;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); SL.sel = (SL.sel + (e.key === "ArrowDown" ? 1 : -1) + SL.items.length) % SL.items.length; renderSlash(); return true;
  }
  if (e.key === "Escape") { closeSlash(); return true; }
  if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) {
    const typed = $("#input").value.slice(1).trim().toLowerCase(), c = SL.items[SL.sel];
    if (e.key === "Enter" && c && c.n === typed) { closeSlash(); return false; } // exact command: run it
    e.preventDefault(); acceptSlash(SL.sel); return true;
  }
  return false;
}
function needTask() { if (!S.cur) { toast("Start a task first."); return false; } return true; }
function showHelp() {
  const all = allCommands();
  const rows = all.map((c) => `<tr><td class="mono">/${esc(c.n)} ${esc(c.a || "")}</td><td>${esc(c.d || "")}</td></tr>`).join("");
  emptyEl.remove(); ensureTurn(); textEl = null;
  turnEl.append(h("div", "md", `<p><b>Slash commands</b> — type <code>/</code> in the box to pick one. Your own commands live in <code>${esc(SL.dir || "~/.deskmate/commands")}</code> (or <code>.deskmate/commands</code> in a project folder) as Markdown files; <code>$ARGUMENTS</code> is replaced by what you type after the command. Every installed skill is also a command.</p><table class="help-table">${rows}</table>`));
  turnEl = null; scrollEnd(true);
}
async function runSlash(text) {
  const m = text.match(/^\/([\w.-]+)\s*([\s\S]*)$/);
  if (!m) return false;
  const name = m[1].toLowerCase(), arg = m[2].trim();
  await loadCustomCommands();
  const sendText = (t) => { send(t); };
  switch (name) {
    case "help": case "?": showHelp(); return true;
    case "new": newTask(); if (arg) setTimeout(() => send(arg), 50); return true;
    case "clear": { const pj = S.cur?.project || S.draft.project; const ws = S.cur?.workspace || S.draft.workspace; newTask(pj || undefined); S.draft.workspace = ws; syncControls(); return true; }
    case "stop": if (S.run) await api(`/api/runs/${S.run.id}/stop`, { method: "POST" }); else toast("Nothing is running."); return true;
    case "continue": sendText(arg || "Continue."); return true;
    case "retry": {
      if (!needTask()) return true;
      try { const r = await api(`/api/sessions/${S.cur.id}/retry`, { method: "POST" }); await openSession(S.cur.id); toast("Retrying: " + trunc(r.text, 60)); }
      catch (e) { toast(e.message); }
      return true;
    }
    case "compact": {
      if (!needTask()) return true;
      toast("Compacting… (asks the model for a summary)", 6000);
      try { const r = await api(`/api/sessions/${S.cur.id}/compact`, { method: "POST", body: { focus: arg } }); toast(r.ok ? "Compacted." : "Not enough history to compact yet."); openSession(S.cur.id); }
      catch (e) { toast(e.message, 6000); }
      return true;
    }
    case "model": {
      if (!arg) { await fillModelList($("#provider-select").value, true); $("#model-input").focus(); $("#model-input").select(); return true; }
      $("#model-input").value = arg; await saveModelChoice(); toast("Model: " + arg); return true;
    }
    case "provider": {
      const p = S.settings.providers.find((x) => x.name.toLowerCase().includes(arg.toLowerCase()) || x.id === arg);
      if (!arg || !p) { toast("Providers: " + S.settings.providers.map((x) => x.name).join(", "), 6000); return true; }
      $("#provider-select").value = p.id; $("#model-input").value = p.model || ""; await saveModelChoice(); fillModelList(p.id); toast("Provider: " + p.name); return true;
    }
    case "mode": {
      const mode = arg.startsWith("auto") ? "auto" : arg.startsWith("ask") ? "ask" : (S.settings.approval_mode === "ask" ? "auto" : "ask");
      S.settings = (await api("/api/settings", { method: "POST", body: { approval_mode: mode } })).settings; syncControls(); toast("Mode: " + mode); return true;
    }
    case "allow-all": if (!needTask()) return true; await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { auto_approve: true } }); S.cur.auto_approve = true; toast("Every action is allowed for the rest of this task."); return true;
    case "project": {
      if (!arg) { setView("projects"); return true; }
      await loadProjects();
      let p = S.projects.find((x) => x.name.toLowerCase() === arg.toLowerCase()) || S.projects.find((x) => x.name.toLowerCase().includes(arg.toLowerCase()));
      if (!p && confirm(`Create project “${arg}”?`)) p = await api("/api/projects", { method: "POST", body: { name: arg } });
      if (!p) return true;
      await loadProjects();
      if (S.cur) { await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { project: p.id } }); await openSession(S.cur.id); }
      else { S.draft.project = p.id; S.draft.workspace = p.workspace; syncControls(); }
      toast("Project: " + p.name); return true;
    }
    case "workspace": if (!arg) { $("#workspace-chip").click(); return true; } $("#ws-input").value = arg; $("#ws-save").click(); return true;
    case "files": S.cur ? api("/api/open", { method: "POST", body: { session: S.cur.id } }).catch((e) => toast(e.message)) : toast("Start a task first."); return true;
    case "rename": if (!needTask() || !arg) return true; await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { title: arg } }); S.cur.title = arg; $("#title").textContent = arg; loadSessions(); return true;
    case "delete": if (!needTask()) return true; if (confirm(`Delete “${S.cur.title}”?`)) { await api(`/api/sessions/${S.cur.id}`, { method: "DELETE" }); newTask(); } return true;
    case "export": if (!needTask()) return true; window.open(`/api/sessions/${S.cur.id}/export`, "_blank"); return true;
    case "copy": {
      const last = [...(S.cur?.messages || [])].reverse().find((x) => x.role === "assistant" && (x.content || "").trim());
      const txt = last?.content || $$(".turn .md", thread).pop()?._buf;
      if (txt) { await navigator.clipboard.writeText(txt); toast("Copied the last reply"); } else toast("No reply yet.");
      return true;
    }
    case "usage": {
      if (!needTask()) return true;
      const sess = await api(`/api/sessions/${S.cur.id}`); const u = sess.usage || {};
      notice(`Usage for this task: ${(u.input || 0).toLocaleString()} input + ${(u.output || 0).toLocaleString()} output tokens over ${u.calls || 0} model calls${u.input ? "" : " (your model server may not report token counts)"}.`);
      return true;
    }
    case "init":
      sendText("Survey this workspace folder (list it recursively and read the key files). Then write DESKMATE.md at its root: what this folder/project is, its structure, important files, conventions and terminology, how to build/run/check things if relevant, and instructions future tasks here should follow. Keep it under 150 lines. If DESKMATE.md exists, improve it instead." + (arg ? " Also: " + arg : ""));
      return true;
    case "remember": if (!arg) { toast("Usage: /remember <fact>"); return true; } await api("/api/memory/append", { method: "POST", body: { note: arg } }); toast("Saved to memory"); return true;
    case "memory": openSettings("skills"); return true;
    case "skills": { const r = await api("/api/skills"); notice("Skills: " + (r.skills.map((x) => x.name).join(", ") || "none — add some in Settings → Skills & memory")); return true; }
    case "skill": {
      const [sk, ...rest] = arg.split(/\s+/);
      if (!sk) { toast("Usage: /skill <name> [task]"); return true; }
      sendText(`Use the “${sk}” skill (load it with read_skill first) for this: ${rest.join(" ") || "ask me what you need."}`); return true;
    }
    case "connectors": case "mcp": openSettings("connectors"); return true;
    case "copilot": if (!arg) { openSettings("models"); return true; } sendText(`Hand this to GitHub Copilot with the github_copilot tool, then review and summarise what it did: ${arg}`); return true;
    case "screenshot": sendText(`Take a screenshot of ${arg ? "monitor " + arg : "all my monitors"} and describe what's on screen.`); return true;
    case "schedule": setView("schedules"); editSchedule(null); if (arg) $("#sc-prompt").value = arg; return true;
    case "meeting": setView("meetings"); return true;
    case "dictate": toggleDictation(); return true;
    case "speak": $("#speak-btn").click(); return true;
    case "commands": api("/api/open", { method: "POST", body: { data_dir: true, sub: "commands" } }).catch((e) => toast(e.message)); return true;
    case "settings": openSettings(({ model: "models", models: "models", behavior: "behavior", desktop: "desktop", voice: "voice", connectors: "connectors", skills: "skills", memory: "skills" })[arg.toLowerCase()] || "models"); return true;
  }
  const custom = SL.custom.find((c) => c.name === name);
  if (custom) {
    const body = custom.body.includes("$ARGUMENTS") ? custom.body.split("$ARGUMENTS").join(arg) : (arg ? custom.body + "\n\n" + arg : custom.body);
    sendText(body.trim()); return true;
  }
  const skill = SL.skills.find((c) => c.name === name);
  if (skill) { sendText(`Use the “${skill.skill}” skill (load it with read_skill first) for this: ${arg || "ask me what you need."}`); return true; }
  toast(`Unknown command /${name} — type /help to see them all.`, 4000);
  return true;
}

/* ------------------------------------------------------------ wiring */
function wire() {
  $("#new-task").onclick = newTask;
  $$(".nav-item[data-view]").forEach((b) => (b.onclick = () => { setView(b.dataset.view); closeMobile(); }));
  $("#open-settings").onclick = () => openSettings();
  $("#open-sidebar").onclick = () => $("#app").classList.add("show-sidebar");
  $("#close-sidebar").onclick = closeMobile;
  $("#toggle-panel").onclick = () => {
    if (window.innerWidth <= 1150) $("#app").classList.toggle("show-panel"); else $("#app").classList.toggle("no-panel");
  };
  const input = $("#input");
  input.addEventListener("input", autoGrow);
  input.addEventListener("keydown", (e) => {
    if (slashKey(e)) return;
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  input.addEventListener("input", updateSlash);
  input.addEventListener("blur", () => setTimeout(closeSlash, 150));
  input.addEventListener("paste", (e) => { const fs = [...(e.clipboardData?.files || [])]; if (fs.length) { e.preventDefault(); uploadFiles(fs.map((f, i) => f.name === "image.png" ? new File([f], `pasted-${Date.now()}-${i}.png`, { type: f.type }) : f)); } });
  $("#composer").addEventListener("dragover", (e) => e.preventDefault());
  $("#composer").addEventListener("drop", (e) => { e.preventDefault(); uploadFiles([...e.dataTransfer.files]); });
  $("#send").onclick = () => send();
  $("#stop").onclick = () => S.run && api(`/api/runs/${S.run.id}/stop`, { method: "POST" });
  $("#file-input").onchange = (e) => { uploadFiles([...e.target.files]); e.target.value = ""; };
  $$(".suggestions button").forEach((b) => (b.onclick = () => { input.value = b.textContent; autoGrow(); input.focus(); }));
  $("#provider-select").onchange = () => { const p = providerById($("#provider-select").value); $("#model-input").value = p.model || ""; saveModelChoice(); fillModelList(p.id, false); };
  $("#model-input").onchange = saveModelChoice;
  $("#fetch-models").onclick = () => fillModelList($("#provider-select").value, true);
  $$("#mode-toggle button").forEach((b) => (b.onclick = async () => {
    S.settings = (await api("/api/settings", { method: "POST", body: { approval_mode: b.dataset.mode } })).settings;
    syncControls(); toast(b.dataset.mode === "auto" ? "Auto: actions run without asking" : "Ask: you approve changes and desktop actions");
  }));
  const title = $("#title");
  title.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); title.blur(); } });
  title.addEventListener("blur", async () => {
    if (!S.cur || title.contentEditable !== "true") return;
    const t = title.textContent.trim() || "Untitled";
    if (t !== S.cur.title) { await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { title: t } }); S.cur.title = t; loadSessions(); }
  });
  // workspace
  $("#workspace-chip").onclick = () => { $("#ws-input").value = S.cur?.workspace || S.draft.workspace || S.settings.default_workspace; $("#ws-dlg").showModal(); };
  $("#ws-browse").onclick = () => pickFolder($("#ws-input"));
  $("#ws-save").onclick = async () => {
    const ws = $("#ws-input").value.trim(); if (!ws) return;
    try {
      if (S.cur) { const r = await api(`/api/sessions/${S.cur.id}`, { method: "PATCH", body: { workspace: ws } }); S.cur.workspace = r.workspace; }
      else S.draft.workspace = ws;
      $("#ws-dlg").close(); syncControls(); S.filesPath = "."; loadFiles();
    } catch (e) { toast(e.message); }
  };
  $("#files-refresh").onclick = loadFiles;
  $("#files-up").onclick = () => { if (S.filesPath === ".") return; const p = S.filesPath.split(/[\\/]/); p.pop(); S.filesPath = p.join("/") || "."; loadFiles(); };
  $("#files-open").onclick = () => S.cur ? api("/api/open", { method: "POST", body: { session: S.cur.id, path: S.filesPath } }).catch((e) => toast(e.message)) : toast("Start a task first");
  // dialogs
  $$("dialog [data-close]").forEach((b) => (b.onclick = () => b.closest("dialog").close()));
  $$(".tab").forEach((t) => (t.onclick = () => selectTab(t.dataset.tab)));
  $("#settings-save").onclick = saveSettings;
  $("#s-browse").onclick = () => pickFolder($("#s-workspace"));
  $("#preset-select").onchange = (e) => {
    const pr = PRESETS[e.target.value]; e.target.value = ""; if (!pr) return;
    draftProviders.push({ id: Math.random().toString(36).slice(2, 10), api_key: "", model: "", ...pr }); renderProviders();
  };
  $("#desktop-test").onclick = async () => {
    const b = $("#desktop-test"); b.disabled = true; b.textContent = "Capturing…";
    try {
      const r = await api("/api/desktop/test", { method: "POST" });
      if (!r.ok) toast(r.reason, 6000);
      else { const img = $("#desktop-preview"); img.src = `data:${r.image.media_type};base64,${r.image.data}`; img.classList.remove("hidden"); }
    } catch (e) { toast(e.message); }
    b.disabled = false; b.textContent = "Test: take a screenshot";
  };
  $("#skills-open").onclick = () => api("/api/open", { method: "POST", body: { data_dir: true, sub: "skills" } }).catch((e) => toast(e.message));
  // schedules
  $("#new-schedule").onclick = () => editSchedule(null);
  $("#sched-cleanup").onclick = async () => {
    if (!confirm("Delete the separate “⏰ …” tasks that older versions created for each scheduled run? Schedule threads are kept.")) return;
    const r = await api("/api/schedules/cleanup", { method: "POST" }); toast(`Deleted ${r.deleted} old run task(s)`); loadSessions();
  };
  $("#sc-kind").onchange = schedKindUI;
  $("#sc-save").onclick = async () => {
    const body = {
      ...editingSched, name: $("#sc-name").value.trim(), prompt: $("#sc-prompt").value.trim(), kind: $("#sc-kind").value,
      time: $("#sc-time").value || "09:00", interval_minutes: parseInt($("#sc-interval").value) || 60, at: $("#sc-at").value,
      days: $$("#sc-days input:checked").map((c) => parseInt(c.value)), workspace: $("#sc-ws").value.trim(),
      provider: $("#sc-provider").value, model: $("#sc-model").value.trim(), auto_approve: $("#sc-auto").checked,
      project: $("#sc-project").value || null, thread: $("#sc-thread").value,
    };
    delete body.next_run;
    if (!body.prompt) return toast("Add a prompt");
    if (body.kind === "once" && !body.at) return toast("Pick a date and time");
    await api("/api/schedules", { method: "POST", body }); $("#sched-dlg").close(); loadSchedules();
  };
  wireVoice(); wireProjects(); wireGalleries();
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $(".lightbox")?.remove(); });
  setInterval(() => { loadConnectors(); if (!S.run) loadSessions(); }, 15000);
  setInterval(async () => { try { const r = await api("/api/recorder"); $("#rec-badge").classList.toggle("hidden", !r.active.length && !MT.st); } catch { /* ignore */ } }, 5000);
}

(async function init() {
  wire();
  try {
    const st = await api("/api/state"); S.settings = st.settings; S.desktop = st.desktop; S.appMode = st.app_mode; S.frozen = st.frozen;
  } catch (e) { document.body.innerHTML = `<p style="padding:40px">Can't reach the Deskmate server: ${esc(e.message)}</p>`; return; }
  S.draft.provider = S.settings.active_provider;
  $("#app-browser-hint").classList.toggle("hidden", !S.appMode);
  await loadProjects();
  syncControls(); loadConnectors();
  if (location.hash === "#meetings") setTimeout(() => setView("meetings"), 300);
  await loadSessions();
  const running = S.sessions.find((s) => s.active_run);
  if (running) openSession(running.id); else newTask();
  const firstRun = !S.settings.providers.some((p) => p.model);
  if (firstRun) setTimeout(() => { toast("Welcome! Pick a model provider to get started.", 4000); openSettings("models"); }, 400);
})();

/* hooks for the desktop shell (tray menu, global hotkey) */
window.deskmateNav = (v) => {
  if (v === "new") newTask();
  else if (v === "projects") setView("projects");
  else if (v === "focus") { if (S.view !== "tasks") setView("tasks"); $("#input").focus(); }
  else setView(v);
};
