# Rules Fix Summary

## Issue
AI couldn't see saved project rules after user typed and saved them in the chat view. The prompt showed `PROJECT RULES (follow these):` with nothing after the colon.

## Root Cause
In `ocstudio/views/chat.py:_on_send()`, `_save_rules()` was called to persist rules to `.opencode/rules.md`, but the `_rules_text` widget was never refreshed to match the saved state. This caused a mismatch between what was on disk and what the prompt builder read.

## Fix
**File**: `ocstudio/views/chat.py`, line 532 in `_on_send()`

Added one line after `self._save_rules()`:

```python
# Refresh the rules text widget to match the saved rules.
self._refresh_rules()
```

## How It Works Now

```
User types rules in widget
        ↓
User clicks "Send" (Ctrl+Enter)
        ↓
_on_send():
  1. _save_rules() → saves to .opencode/rules.md
  2. _refresh_rules() → syncs widget with disk content
        ↓
_prompt_entry.get() → prompt text
        ↓
_build_full_prompt():
  - reads app.rules_text() → gets current rules from disk
  - if rules exist: prepends "PROJECT RULES (follow these):\n<rules>"
        ↓
ocli.run_prompt_stream(full) → AI receives rules in context
```

## Verification

- ✅ All 108 tests pass (`python -m unittest discover -s tests`)
- ✅ Syntax check passes (`python -m py_compile ocstudio/views/chat.py`)
- ✅ End-to-end flow verified: rules typed → saved to disk → widget refreshed → AI prompt includes rules

## Example

Typing `Always use types\nNever use eval\n` and sending a prompt now results in the AI seeing exactly:

```
PROJECT RULES (follow these):
Always use types
Never use eval
```