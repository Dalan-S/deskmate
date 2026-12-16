# Deskmate

A local, sign-in-free AI coworker in the style of Claude Cowork, running on **your own models**: Ollama, LM Studio,
llama.cpp, vLLM, any OpenAI-compatible API key (OpenAI, OpenRouter, Groq…), or the Anthropic API.

Everything runs on your machine. The server only listens on `127.0.0.1`, and your settings, chats and memory are
stored in `~/.deskmate` (on Windows, `C:\Users\<you>\.deskmate`). There are no accounts and no telemetry.

## What it can do

| | |
|---|---|
| **Files** | Read, write and edit files in a workspace folder you pick. It also reads `.docx` files and images. |
| **Shell** | Runs commands such as scripts, git, conversions and package installs, with a timeout and a stop button. |
| **Web** | Web search (DuckDuckGo by default, or your own SearXNG) and page fetching. |
| **Desktop control** | Sees **all your monitors** (or one at a time) and controls the mouse and keyboard: clicks, typing, hotkeys, scrolling, dragging. A zoom action lets it read small text. |
| **Projects** | Group related tasks under a project. Each project has its own instructions, its own folder and its own memory. |
| **Keeps going** | It works until the checklist is done and continues if a reply is cut off. Model-server errors are retried. Long histories are summarised automatically before they overflow. You can add messages while it works, and it can hand sub-tasks to helper agents. |
| **Connectors (MCP)** | A gallery of common connectors, plus live search of the official MCP Registry with one-click Add. The AI suggests a connector when a task needs one. The same `mcpServers` JSON as Claude Desktop also works. |
| **Skills** | Comes with a 10-skill starter pack (Word, Excel, PowerPoint, PDF, meeting notes, research, data analysis, email, file organising, desktop automation). You can also browse and install skill folders from GitHub, and the AI suggests skills when they'd help. |
| **Memory** | Facts that carry over between tasks. You can edit them in Settings. |
| **Progress panel** | A live checklist of the plan, plus a workspace file browser that highlights new or changed files. |
| **Approvals** | In **Ask** mode you approve each file change, command, desktop action and connector write ("Allow all in this task" is also available). **Auto** mode runs without asking. |
| **Scheduled tasks** | Runs a prompt daily, on weekdays, every N minutes, or once. Each run appears as a new task. |
| **Voice dictation** | Click 🎤 in the composer, speak, then click again to have it typed. 🔈 reads replies aloud. |
| **Meeting recorder** | Records your mic, plus computer audio for Teams, Zoom or Meet calls. It transcribes live every 30 s, saves the transcript to `Meetings/` in your workspace, and one click turns it into notes (summary, decisions, action items). |
| **Attachments** | Drag and drop or paste files and images. They're saved into the workspace and images are shown to the model. |

## Windows desktop app (installer)

Deskmate can run as a real Windows app with its own window. It has:

- A tray icon. Closing the window keeps Deskmate running there, so scheduled tasks still fire.
- A global hotkey, **Ctrl+Alt+Space**, that brings it up from any app.
- A *Start with Windows* option.
- A pop-up notification when a background task finishes.

**Build the installer: double-click `Build-Installer.bat`** (about 10 minutes the first time).

- If Python or Inno Setup 6 is missing, it installs them with winget.
- It builds `Deskmate.exe` and then the Inno Setup installer `installer\Deskmate-Setup-1.1.0.exe`, and opens that folder when it's done.
- The installer is per user and needs no admin rights. It adds Start Menu and desktop shortcuts with the Deskmate
  icon, an uninstaller, and an optional Start with Windows.
- For a smaller build without local Whisper, run `Build-Installer.bat lite` instead.
- If a step fails, the error is shown and the full log is in `build.log`.

The window, taskbar and tray all use the Deskmate icon, even when you run it from `start-windows.bat`. That launcher also
creates Desktop and Start Menu shortcuts.

**Or let GitHub build it:** push this folder to a GitHub repo, then go to **Actions → Build Windows installer →
Run workflow**. When it finishes, download `Deskmate-Setup` from the run's artifacts.

**Without building:** `start-windows.bat` installs what it needs and opens Deskmate in its own window, running from the tray. Use `python run.py --browser` if you'd rather work in a browser tab.

The app shows the same interface in Edge WebView2, a component already built into Windows 10 and 11. If capturing
computer audio for meetings doesn't work inside the app window, use **open Meetings in your browser** on the
Meetings page.

- Logs are written to `%USERPROFILE%\.deskmate\deskmate.log`.
- Your data stays in `%USERPROFILE%\.deskmate`, even if you uninstall.

## Quick start (no install)

1. Install **Python 3.9 or newer** from python.org. On Windows, tick *Add python.exe to PATH* during setup.
2. Start Deskmate:
   - **Windows:** double-click `start-windows.bat`
   - **macOS/Linux:** run `./start-mac-linux.sh`
   - **Any OS:** run `python run.py` (options: `--port 8765 --no-browser`)

   The first launch installs `pyautogui` and `pillow`, which desktop control needs. Everything else uses only
   Python's standard library.
3. Your browser opens at http://127.0.0.1:8765. Go to **Settings → Models**, pick a provider, click **Test** to list
   its models, then choose one and save.

### Picking a model

- The model **must support tool calling**. In Ollama, look for the *tools* tag on the model page.
- **Desktop control** also needs a **vision** model, because it works from screenshots. Small local models
  find clicking accurately hard. Larger vision models do noticeably better.
- **Ollama users:** raise the context length (for example with the `OLLAMA_CONTEXT_LENGTH` environment variable,
  or `num_ctx`). The default is small, and tool results and screenshots fill it fast.
- If your model can't call tools, turn off **Settings → Behavior → Enable tools** to use it as a plain chat.

## Slash commands

Type `/` in the message box to open the command menu.

| Area | Commands |
|---|---|
| Tasks | `/new` `/clear` `/stop` `/retry` `/continue` `/compact` `/rename` `/delete` `/export` `/copy` `/usage` |
| Model and approvals | `/model` `/provider` `/mode ask\|auto` `/allow-all` |
| Projects and folders | `/project` `/workspace` `/files` `/init` (writes `DESKMATE.md` instructions for that folder) |
| Memory | `/remember` `/memory` |
| Skills and connectors | `/skills` `/skill <name>` `/connectors` `/mcp` `/copilot <task>` |
| Screen, voice and meetings | `/screenshot` `/meeting` `/dictate` `/speak` |
| Other | `/schedule` `/settings` `/commands` `/help` |

- **Skills as commands.** Every installed skill is also a command, for example `/data-analysis …`.
- **Your own commands.** Put a Markdown file in `~/.deskmate/commands/` (or in `.deskmate/commands/` inside a project
  folder) and it becomes `/<filename>`. `$ARGUMENTS` in the file is replaced by whatever you type after the command.
  Examples are included: `/review`, `/summarize` and `/standup`.
- **Folder instructions.** If a workspace contains `DESKMATE.md` (or `AGENTS.md` / `CLAUDE.md`), every task there follows it.

## GitHub Copilot and Microsoft 365 Copilot

- **GitHub Models** (Settings → Models → Add provider → GitHub Models). This uses GitHub-hosted models as Deskmate's
  own model. It has a free tier and needs a fine-grained GitHub token with `models: read`.
- **GitHub Copilot** (Settings → Models → GitHub Copilot; *experimental*). Deskmate can hand coding tasks to Copilot
  using your Copilot subscription, through GitHub's official Copilot SDK.
  - Click **Install Copilot SDK**, then tick **enable**.
  - Copilot works in the task's folder with its own tools, so each hand-off needs your approval in Ask mode.
  - `/copilot <task>` hands a task to Copilot directly.
- **Microsoft 365 Copilot** (Settings → Connectors → **Microsoft 365 Copilot (Work IQ)**). This is Microsoft's own
  connector for agents. It gives Deskmate access to your mail, calendar, Teams, OneDrive/SharePoint and people through Copilot.
  - It needs Node.js and a work account.
  - Your Microsoft 365 admin must grant consent for Work IQ.
  - Accept its terms once. If you haven't, the connector card offers **Run fix in terminal**.

## Connector problems

A connector that fails shows **What's wrong** and **How to fix** in Settings → Connectors. The card also has:

- **Retry**, which restarts just that connector
- **Run fix in terminal**, when there's a known one-step fix such as installing uv or accepting the Work IQ terms
- **Open in terminal**, which runs the connector where you can see its messages or complete a sign-in
- **Log**, the connector's own output

Common causes are detected:

- Node.js or uv isn't installed
- A token is missing or invalid
- The server needs an OAuth sign-in (which Deskmate doesn't support yet)
- The package name is wrong
- A network problem
- Node.js is too old
- Microsoft 365 admin consent is missing

## Keeping long tasks going

These settings are under **Settings → Behavior**:

- **Model context window.** Set it to what your model supports. Older history is summarised automatically at about
  75% of the window, so long tasks keep running. The full history stays visible in the app.
- **Keep going until the checklist is done.** If the model stops while checklist items are still open, it's nudged
  to continue (at most twice in a row). It isn't nudged if it ended by asking you a question.
- **Helper agents.** For big jobs, the AI can use `delegate_task` to hand a self-contained part to a helper. The
  helper starts with a fresh context, uses the same tools under the same approvals, and reports back.
- **Max steps.** The default is 200 steps per run. Set it to 0 for no limit.
- **Messages while it works.** Typing while a task runs doesn't stop it. Your message is picked up at the next step.

## Voice & meetings

Set this up under **Settings → Voice & meetings**. There are two transcription engines:

- **Local Whisper.** Private and works offline. Click **Install local transcription** (or run `pip install faster-whisper`).
  The model downloads the first time you use it. `small` is a good default on a CPU. With an NVIDIA GPU, try `medium` or `large-v3`.
- **Whisper-compatible API.** Presets are included for OpenAI (`whisper-1`) and Groq (`whisper-large-v3`). Any local
  server that offers `/v1/audio/transcriptions` also works (speaches, LocalAI, whisper.cpp server).

**Recording.** Open **🎙 Meetings**, choose **Mic + speakers**, and press **Record**. Deskmate captures your
microphone and what your speakers play directly (WASAPI loopback on Windows), so the other people on
Teams/Zoom/Meet are captured too. There's no screen-share prompt, and it works with the window closed to the tray.

**Automatic recording** (Settings → Voice & meetings → Record meetings automatically) has four options:

- **Off.** You press Record yourself.
- **When a meeting app uses the mic.** This covers Teams, Zoom, Webex, Slack, Discord or a browser, using Windows'
  microphone-privacy data (the same data that lights the mic icon). Recording starts about 8 s after the app takes the mic and stops about 30 s after it lets go.
- **Whenever any app uses the mic.**
- **Always on.** The mic records continuously into a daily log, and silent stretches are skipped. If you stop it by hand,
  it starts again within a few seconds; set the mode to Off to stop it for good.

You can also have meeting notes written automatically when an auto-recorded meeting ends.

**Audio.** Audio is kept and, once transcribed, compressed into one Opus `.ogg` file next to the transcript (about 10 MB
per hour). The lite build has no Opus encoder, so it keeps a `.wav` instead. Play recordings from the meeting page.

- Transcripts have timestamps but no speaker names.
- Chunks that fail to transcribe are kept, and you can retry them later.
- Audio is deleted once it has been transcribed.
- Recording people can require their consent where you live, so tell them.

## Connectors (MCP)

Go to **Settings → Connectors** and paste a JSON config. Both forms work: the bare server object, or one wrapped
in `{"mcpServers": …}`. For example:

```json
{
  "filesystem": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Documents"] },
  "github":     { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
                  "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "..." } },
  "remote":     { "url": "https://example.com/mcp", "headers": { "Authorization": "Bearer ..." } }
}
```

Connector tools are named `mcp__<server>__<tool>`. In Ask mode they need approval, unless the server marks the
tool as read-only.

## Skills

To add a skill, create `~/.deskmate/skills/<name>/SKILL.md` that starts with:

```
---
name: weekly-report
description: How I like weekly status reports formatted. Use when asked for a weekly report.
---
```

Write the instructions below that header, and put any helper files in the same folder. In Settings,
**Skills & memory → ↗** opens the skills folder.

## Safety notes

- The file tools are restricted to the workspace folder. `run_command` and desktop control are **not** sandboxed,
  because they act as you. Keep **Ask** mode on until you trust a model.
- Desktop control fail-safe: slam the mouse into any screen corner to abort the action in progress. The **Stop**
  button ends the task.
- API keys are stored in plain text in `~/.deskmate/settings.json`.
- The server rejects requests from other websites (it checks the Origin and Host headers) and only listens on
  localhost.
- Scheduled runs have nobody to approve actions, so they're declined unless you tick *Allow actions without
  asking* on that schedule.

## Platform notes

- **macOS:** desktop control requires granting *Screen Recording* and *Accessibility* permission to your
  Terminal/Python (System Settings → Privacy & Security).
- **Linux:** desktop control works on X11. Wayland sessions usually block synthetic input and screenshots.
- Desktop control only works on the primary monitor.
- Schedules only run while Deskmate is open. Each schedule keeps **one thread**, which you open from Scheduled → Thread.
  Every run is added to it with a fresh start, so Recent stays tidy. Use "Clean up old per-run tasks" to remove the
  separate tasks older versions created. To keep it running, add `start-windows.bat` to your Startup folder
  (Win+R → `shell:startup`).

## Files

```
run.py                  entry point (browser mode; --app for the desktop window)
deskmate/gui.py         desktop shell: window, tray, hotkey, autostart, notifications, taskbar icon
deskmate/recorder.py    native mic + speaker capture, auto/always-on recording
deskmate/copilot_agent.py  GitHub Copilot helper (Copilot SDK)
Build-Installer.bat     one-click Inno Setup installer build
packaging/              build.bat (PyInstaller) + deskmate.iss (Inno Setup)
.github/workflows/      cloud build of the Windows installer
deskmate/app.py         HTTP server + API
deskmate/agent.py       agent loop, approvals, system prompt
deskmate/providers.py   OpenAI-compatible + Anthropic streaming clients
deskmate/tools.py       files, shell, web, checklist, memory, skills
deskmate/desktop.py     screenshots, mouse, keyboard
deskmate/mcp.py         MCP client (stdio + streamable HTTP)
deskmate/scheduler.py   scheduled tasks
static/                 UI (plain HTML/CSS/JS, no build step)
```
