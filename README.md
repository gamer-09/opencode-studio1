# OpenCode Studio

A desktop control center for [OpenCode](https://opencode.ai) — dark, keyboard-driven,
and built to be *run*, not installed.

```
cd C:\path\to\your\project
python C:\Users\samue\Cascadeprojects\opencode-studio\run.py
```

That's the whole setup. No `pip install`, no `npm install`, no browser, no daemon of
its own. Python's standard library (tkinter) is the only dependency.

---

## Why it exists

OpenCode ships a great TUI, but its settings are spread across two files, its state
lives in a background service, and most of it is invisible until something breaks.
Studio puts every control in one window, and shows you what OpenCode actually
resolved — not what you think you configured.

## What you get

| View | What it does |
|---|---|
| **Dashboard** | 30-day usage (sessions, spend, tool success, cache reads), service health, providers, recent sessions, and every config source in merge order. |
| **Launch** | Builds a real `opencode` command with checkboxes (`--continue`, `--auto`, `--standalone`, `--thinking`, session, model, agent, prompt), previews it, and opens it in a **new console window**. Also runs one prompt headlessly and shows the output. |
| **Models** | The full `opencode models` catalogue, searchable and filterable per provider. Sets the default model at project or global scope, or copies the id. |
| **Configuration** | Plain-language forms over `cli.json` (theme, diffs, sidebar, thinking, animations) with blank-means-unset semantics and an optional raw editor; a JSONC editor for `opencode.jsonc` with line/column validation; an *effective* settings table (`setting → value → which file`) with a raw-JSON toggle; and restorable backups. Click **Theme color…** in the CLI tab to pick a custom accent color that applies live. |
| **Agents** | Every resolved agent with its permission matrix and tool list. Create a new agent with per-tool toggles and a default permission, written to the project config when one exists. |
| **MCP Servers** | Live server list plus an add dialog that shells out to `opencode mcp add` (OAuth stays inside OpenCode). |
| **Sessions** | Search this project's sessions, resume in the Chat view (click **Resume** to continue the conversation there), copy ids, export JSON, delete with confirmation. |
| **Chat** | The main view: a persistent conversation with streaming output. Follow-up prompts continue the same session (corrections included), and the AI can raise a **popup** to ask you a question or decision, update the **Plan** steps, and ask Studio to **Judge** its output or run a **Simulation** — all through `ASK:` / `PLAN:` / `JUDGE:` / `SIMULATE:` control lines. |
| **Skills & Plugins** | Scans global and project `SKILL.md` packages, lists plugins, and runs `opencode plugin click check`. Click **Search online…** to browse GitHub for opencode-skill repositories and install one into your global skills folder. |
| **Logs** | Turns the server log into a readable table — time, level, role, message — with collapsed repeats, search and filters, a details pane, and secret masking. Tails a bounded window of a file that is frequently 25 MB+. |
| **Debug** | Every CLI call, async job, timing and failure in one place: filter, pause, copy, open the log, and flip OpenCode into `--log-level debug --print-logs`. |
| **Files & Images** | Attach files and images the AI can see. The vision section downloads the OpenCode vision skill from GitHub (`Liu-Zhangzhu/opencode-vision-skill`, Florence-2 + OCR) and runs `image-reader` / `pdf-reader` / `ppt-reader` against attached images so a text-only model gets a plain-language description of what the picture shows. |
| **Project Rules** | Rules the AI must follow, stored in `.opencode/rules.md` inside the project. Shown as AI-readable text so nothing is done on guesswork. |
| **Judge** | Review AI output (diff, command result, session excerpt) and record a verdict — Good / Not good / Needs work — with reasons. Saved to `.studio/judgements.md`. |
| **Simulation** | Fake aggressive user stimulation: runs edge-case, hostile or malformed prompts against the project (empty input, nonsense, huge input, conflicting instructions, injection, rapid-fire, vague requests) and logs what broke to the Debug page. |
| **Plan** | To-do steps for the current request. Check each off as it is done; when every step is complete the list clears itself so the next request starts clean. |

Plus, everywhere:

- **Ctrl+K** command palette with fuzzy matching
- **Ctrl+R / F5** refresh, **Ctrl+1…9** jump to a view, **Ctrl+0** opens Debug, **Ctrl+Shift+1…5** jump to views 11–15, **Ctrl +/−** font zoom
- Every CLI call runs off the UI thread — the window never freezes
- Failures are shown as toasts instead of tracebacks
- `run.py --debug` turns on verbose capture and OpenCode's debug flags at launch

## Safety model

Studio touches your machine in exactly one way: it can rewrite two config files, and
only when you press Save.

- **Atomic writes** — temp file + `fsync` + `os.replace`, so a crash mid-save can't
  truncate your config.
- **Backups first** — every save copies the old file to
  `~/.local/share/ocstudio/backups/` (last 25 kept, restorable from the Backups tab).
- **Unknown keys survive** — form saves are read-modify-write; blank fields *delete*
  a key rather than writing `false`.
- **Broken files are never overwritten** — if a config doesn't parse, Studio refuses
  to edit it and tells you the line.
- **No shell** — every subprocess gets an argument list with `shell=False`;
  `opencode.cmd` is routed through `cmd.exe /d /c` explicitly on Windows.
- **Secrets** — Studio never reads `service.json` or `auth.json`, and the log viewer
  masks `cred_…`, `sk-…`, `ghp_…`, `Bearer …` and `password=` by default.

## Requirements

- Python 3.9+ (tested on 3.14) with tkinter — included in the standard Windows
  installer; on Debian/Ubuntu it's `apt install python3-tk`.
- The `opencode` CLI on `PATH`. Studio still opens without it and explains what's
  missing.

## Usage

```bash
# current folder is the project
python run.py

# explicit project
python run.py C:\code\my-app

# verbose debug capture + OpenCode debug flags
python run.py --debug

# module form
python -m ocstudio --version

# Windows one-liner
ocstudio.cmd
```

## Self-check

```bash
python -m ocstudio.selftest          # logic + environment + live CLI probes
python -m ocstudio.selftest --ui     # also opens the window and visits every view
python -m unittest discover -s tests -t .
python tests/ui_e2e.py               # full GUI test in a throwaway config home
```

`ui_e2e.py` is the interesting one: it seeds a fake `XDG_CONFIG_HOME`, opens the real
window, visits all 15 views, saves `cli.json` through the form, proves an invalid
raw save is rejected, writes a project config, and verifies the files on disk — all
without touching your real configuration.

## Working with the AI

Studio is built so a project is never built on guesswork:

- **Rules** — `.opencode/rules.md` inside the project states what the AI must follow. Other views read it so the AI sees the constraints.
- **Chat controls** — after each turn the AI can emit `ASK:` (Studio popup, answer goes back to the same session), `PLAN:` / `PLAN_DONE:` (updates the todo list), `JUDGE:` (Studio reviews output and feeds the verdict back so the AI can correct itself) and `SIMULATE:` (runs a hostile test and feeds the result back). A runaway loop is capped at 4 automatic follow-ups per user turn.
- **Attachments** — Files & Images lets you attach files and screenshots the AI can reference.
- **Vision** — If your model is text-only, the Files & Images view downloads the OpenCode vision skill from GitHub and describes attached images in plain language (objects, layout, OCR text).
- **Judge** — Rate the AI's output Good / Not good / Needs work with reasons; saved for review.
- **Simulation** — Throw hostile, malformed or edge-case prompts at the project to see what breaks before real users do.
- **Plan** — List the steps the AI should follow for the current request; they clear automatically when all are done.

Copy **Project context** (Ctrl+K → "Copy project context for AI") to paste rules, attachments and recent debug issues into a chat with the AI.

## Layout

```
run.py                  launcher
ocstudio.cmd            Windows wrapper
ocstudio/
  app.py                window shell, nav, async plumbing, command palette
  paths.py              XDG-aware location resolution
  jsonc.py              offset-preserving JSONC parser
  proc.py               safe subprocess helpers
  ocli.py               typed, cached wrapper over the opencode CLI
  parsers.py            pure output parsers (models, sessions, auth, stats, MCP, logs)
  configstore.py        atomic writes, backups, read-modify-write
  debug.py              in-memory event buffer + rotating studio.log
  theme.py              gruvbox-dark ttk styling
  widgets.py            Card, StatTile, SearchBar, MonoText, ScrollFrame, …
  selftest.py           self-check harness
  views/                one module per screen (15 views)
tests/                  unit tests + ui_e2e.py
```

## Notes

- Config edits apply live — OpenCode watches its config files. Studio triggers
  `opencode reload` after a save, but never requires a restart.
- `opencode debug config` reports the *normalised* shape (e.g. `permission` becomes a
  `permissions` array). The Effective tab flattens that into `setting → value → file`
  rows (later files win) and keeps the raw JSON one click away; `$schema` pointers
  are hidden as metadata.
- A raw save replaces the whole file, comments included — that is the point of a raw
  editor, and the UI says so. The form is the comment-preserving path.
- Debug events live in a bounded in-memory buffer (last 4000) and are mirrored to a
  rotating `~/.local/share/ocstudio/studio.log`, so you can inspect a session after
  the fact. Passwords, tokens and keys are masked before they are stored.
