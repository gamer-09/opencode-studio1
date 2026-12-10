# OpenCode Studio - Project Blueprint

## Overview
OpenCode Studio is a desktop control center for OpenCode (v2.5.1), built with Python/Tkinter. It provides a graphical interface for managing projects, models, agents, and sending prompts to the OpenCode CLI.

The app structure is modular with separate views for different functionalities:
- **Dashboard** - Project overview and health
- **Launch** - Start OpenCode and inspect projects
- **Models** - Browse models and set defaults
- **Configuration** - CLI settings, config files, backups
- **Agents** - Agents, tools and permissions
- **MCP Servers** - Model Context Protocol servers
- **Sessions** - Browse and resume past sessions
- **Chat** - Send prompts and stream output inside Studio (this is the main view where rules flow occurs)
- **Extensions** - Skills and plugins
- **Logs** - What the server is doing
- **Debug** - Command log, timings and raw output

## Key Files

### Core Application (`ocstudio/app.py`)
- `Studio` class - Main Tkinter window (800x600 minimum)
- Manages project switching, rules, attachments, sessions
- `rules_text()` - Returns rules as string for AI prompt context
- `save_rules()` - Persists rules to `.opencode/rules.md`
- `load_rules()` - Loads rules from `.opencode/rules.md`

### Chat View (`ocstudio/views/chat.py`)
This is where the rules persistence issue was fixed.

#### Rules Flow (Before Fix)
1. User types rules in "Project rules (AI context)" widget (row 3, height=3)
2. User clicks "Save rules" → `_save_rules()` saves to `.opencode/rules.md`
3. User sends a prompt → `_on_send()` called
4. `_on_send()` called `_save_rules()` only → rules persisted to disk
5. **BUG**: `_rules_text` widget was **never refreshed** to match saved state
6. `_build_full_prompt()` reads stale widget content → AI sees `PROJECT RULES (follow these):` with **nothing** after the colon

#### Rules Flow (After Fix - Line 530-532)
Added `self._refresh_rules()` call after `self._save_rules()` in `_on_send()`:

```python
# Save rules first so the AI gets the latest ones.
self._save_rules()
# Refresh the rules text widget to match the saved rules.
self._refresh_rules()
```

Now the full flow is:
1. User types rules in widget
2. User clicks "Send" 
3. `_on_send()` calls `_save_rules()` → persists to `.opencode/rules.md`
4. Then `_refresh_rules()` → syncs `_rules_text` widget with disk content
5. `_build_full_prompt()` reads updated widget → AI sees `PROJECT RULES (follow these):\nAlways use types\nNever use eval` (or whatever rules user typed)

### Rules Persistence (`ocstudio/app.py` lines 824-848)
- `rules_path()` → Returns `Path / .opencode / rules.md`
- `load_rules()` → Reads rules from file, sets `self.rules = []`
- `save_rules()` → Writes `self.rules` to file
- `rules_text()` → Returns `"(no project rules set)"` if empty, else `"\n".join(self.rules)`

### AI Prompt Construction (`ocstudio/views/chat.py` `_build_full_prompt`)
```python
def _build_full_prompt(self, prompt: str) -> str:
    parts: list[str] = []
    rules = self.app.rules_text()
    if rules and rules != "(no project rules set)":
        parts.append("PROJECT RULES (follow these):\n" + rules)
    # ... attachments, then prompt
    return "\n\n".join(p for p in parts if p)
```

## Current Issues & Complaints

### 1. Rules Not Persisting to AI Prompts (FIXED)
**Status**: ✅ Fixed on line 530-532 of `ocstudio/views/chat.py`
**Problem**: After saving rules, the `_rules_text` widget wasn't refreshed, causing a mismatch between saved rules and what the AI prompt builder read.
**Fix**: Added `self._refresh_rules()` after `self._save_rules()` in `_on_send()`

### 2. Windows File-Locking Error
**Status**: Known issue, not a code bug
**Problem**: `shutil.rmtree` error during test teardown due to file locks on Windows
**Impact**: Tests pass (108/108), but cleanup leaves locked files

### 3. No Rules Displayed When Empty
**Status**: Expected behavior
**Problem**: When no rules are set, `rules_text()` returns `"(no project rules set)"` which is explicitly checked and handled in `_refresh_rules()` and `_build_full_prompt()` to show no rules

### 4. Rules Widget Height
**Status**: UI design choice
**Problem**: The rules text widget has `height=3`, limiting how many rules can be visible at once
**Note**: This is intentional per the UI design ("One rule per line. Saved to .opencode/rules.md and sent with every prompt.")

### 5. Cross-Project Rules Persistence
**Status**: Working correctly
**Problem**: When switching projects, `switch_project()` calls `load_rules()` which reads from the new project's `.opencode/rules.md`
**Fix**: The `_refresh_rules()` in `refresh()` syncs the widget on view rebuild

## Test Results
- ✅ All 108 tests pass (`python -m unittest discover -s tests`)
- ✅ Syntax check passes (`python -m py_compile ocstudio/views/chat.py`)
- ✅ Rules flow verified end-to-end

## How Rules Flow Works Now

```
User types rules in widget
        ↓
User clicks "Send" (Ctrl+Enter)
        ↓
_on_send():
  1. _save_rules() → saves to .opencode/rules.md
  2. _refresh_rules() → syncs widget with disk
        ↓
_prompt_entry.get() → gets prompt text
        ↓
_build_full_prompt():
  - reads app.rules_text() → gets current rules from disk
  - if rules exist: prepends "PROJECT RULES (follow these):\n<rules>"
        ↓
ocli.run_prompt_stream(full) → AI receives rules in context
```

## Files Modified
- `ocstudio/views/chat.py` - Added 1 line (`self._refresh_rules()`) at line 532 in `_on_send()`

## Next Steps / Possible Improvements
- Add unit tests specifically for the rules send flow
- Consider making the rules widget height configurable
- Add visual indication when rules are out of sync (widget vs disk)
- Extend the same `_save_rules()` + `_refresh_rules()` pattern to other save-refresh pairs in the codebase

## Chat Continuation & AI Control Lines (current)

The Chat view is now a persistent conversation instead of a single-shot output pane.

- **Continuation** — `_start_run()` appends to the transcript (a `live` mark separates
  finished history from streaming output) instead of wiping it. After a run the newest
  session is selected, so a correction continues the same conversation. **New** clears
  the transcript and starts a fresh session.
- **Popup questions** — the model may print `ASK: <question>`; `chat_protocol.py`
  parses it, Chat hides the directive from the transcript, and after the turn ends
  `AskDialog` collects the answer and sends it back to the same session automatically.
- **On-demand plan / judge / simulation** — the AI emits `PLAN:` / `PLAN_DONE:` to edit
  the shared `app._plan_steps`, `JUDGE:` to run `judge.build_judge_prompt()` against its
  output, and `SIMULATE:` to run `simulation.run_scenario()`. The verdict/result is shown
  in Chat and fed back to the AI so it can correct itself. Automatic follow-ups are
  capped at `MAX_AUTO_TURNS = 4` per user turn.
- **Forceful protocol** — `chat_protocol.protocol_prompt()` now uses a clear
  "WHEN TO USE EACH DIRECTIVE" section with concrete triggers and examples:
  PLAN before multi-step work, JUDGE after finishing changes, SIMULATE when
  bad input could break the work, and ASK instead of guessing. This makes the
  model far more likely to emit the directives.
- **Manual triggers** — Chat has "Plan", "Judge" and "Simulate" buttons so the
  user can force these features even when the AI does not emit a directive.
  Plan sends a prompt asking the AI to build a todo list; Judge reviews the
  last assistant output; Simulate prompts for a scenario and runs it.
- Toast notifications appear whenever a directive is detected, so the user can
  tell the AI is using the features.
- The protocol is injected into the prompt by `_build_full_prompt(..., include_context=True)`;
  automatic follow-ups skip the repeated rules context because the session already has it.
- Pure protocol logic lives in `ocstudio/chat_protocol.py` and is covered by
  `tests/test_chat_protocol.py`.

- **Session resume from Sessions page** — the Resume button switches to the Chat
  view, selects the chosen session (`ChatView.select_session()`), and loads the
  session's message history into the transcript via `ocli.session_messages()`, so
  the conversation resumes from where it left off instead of showing a blank pane.
- **Choosing a session continues in Chat** — the Chat session picker binds
  `<<ComboboxSelected>>`: picking a session loads its history and sets it as the
  active target, so the next Send continues that conversation. A toast confirms
  the choice. Picking "+ New session" clears the transcript for a fresh start.
- **Visual design** — The assistant output is rendered as formatted text, not raw
  markdown. `**bold**`, `` `code` ``, `# headings`, `- bullets`, `> quotes` and `---`
  rules are stripped of their markers and displayed with proper tags. Fenced code
  blocks keep their content verbatim in a distinct background.
- **AI thinking is highly distinctive** — reasoning blocks render with a "🤔 Thinking"
  header, an orange (#fe8019) foreground on a contrasting background (#2e2e2e), and
  a divider line separating them from the final answer. You can always tell at a glance
  what the AI is thinking vs. what it's actually saying.

## Online Skill Search (`ocstudio/views/extensions.py`)

The Extensions view now has a **Search online…** button on the Skills card. It:

1. Opens a dialog that queries the GitHub API for repositories matching `opencode-skill`
2. Lists each result with name, description, and owner
3. Lets the user click **Install skill** to download `SKILL.md` from the repo into the
   global skills folder (`~/.config/opencode/skills/`)
4. Refreshes the skills list after install

The download uses the GitHub Contents API to fetch `SKILL.md` directly from the
repository's default branch. If no `SKILL.md` is found, a warning toast is shown.

## Theme Color Picker (`ocstudio/views/config.py`, `ocstudio/app.py`)

The CLI & TUI configuration tab now has a **Theme color…** button. It:

1. Opens Tk's `colorchooser.askcolor` dialog
2. Updates `T.ACCENT` and derives `T.ACCENT_SOFT` (a ~20% darker variant)
3. Re-applies `T.apply(root)` so ttk styles and root options pick up the new color live
4. Persists the choice as `theme.accent` in `cli.json`

On startup, `Studio.__init__` reads `theme.accent` from `cli.json` and applies it
before calling `T.apply(self)`, so a custom accent color persists across restarts.
