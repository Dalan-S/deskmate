---
name: desktop-automation
description: Reliable techniques for operating desktop apps with the computer tool across multiple monitors — finding things on screen, clicking accurately, typing into the right field. Use before any GUI task.
---

# Desktop automation

- Start with `computer` action=list_monitors, then a screenshot. On multi-monitor setups, find the app on the
  all-monitor screenshot, then take `screenshot` with `monitor=<n>` for that screen — clicks are much more accurate.
- Use `zoom` on a small rectangle to read small text or check a button before clicking. Zoom is view-only; keep
  using coordinates from the last full screenshot.
- Prefer the keyboard: `win` then type an app name + `enter` to launch; `ctrl+l` for a browser address bar;
  `alt+tab` to switch; `ctrl+s` to save; `tab` to move between fields.
- After every action look at the returned screenshot and confirm the change happened before the next step.
  If nothing changed, wait 1–2 s and re-check before retrying; don't click the same spot more than twice.
- Click the centre of buttons/fields, not their edges. Click into a text field before typing.
- Maximise the app window (`win+up`) to make layouts predictable.
- Never enter passwords, payment details or one-time codes — ask the user to do those steps.
- If a task can be done with files or a command instead (e.g. editing a .txt, converting files), do that instead.
