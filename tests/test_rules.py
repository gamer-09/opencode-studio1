"""Regression tests for project rules loading/saving and the chat save guard.

These exercise the pure logic only (no Tk window) so they run headless.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio.app import Studio  # noqa: E402
from ocstudio.views.chat import ChatView  # noqa: E402


class _AppState:
    """Minimal object carrying the state the Studio rules helpers need."""

    def __init__(self, project_dir, rules=None):
        self.project_dir = Path(project_dir)
        self.rules: list[str] = list(rules or [])
        self.toasts: list[tuple[str, str]] = []

    def toast(self, message, kind="ok", ms=5000):
        self.toasts.append((message, kind))

    # Reuse the real implementations without constructing a Tk root.
    rules_path = Studio.rules_path
    load_rules = Studio.load_rules
    save_rules = Studio.save_rules
    rules_text = Studio.rules_text


class TestRulesPersistence(unittest.TestCase):
    def test_load_rules_reads_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = _AppState(tmp)
            state.rules_path().parent.mkdir(parents=True)
            state.rules_path().write_text("rule one\n\n  \nrule two\n", encoding="utf-8")
            state.load_rules()
            self.assertEqual(state.rules, ["rule one", "rule two"])
            self.assertEqual(state.rules_text(), "rule one\nrule two")

    def test_missing_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = _AppState(tmp)
            state.load_rules()
            self.assertEqual(state.rules, [])
            self.assertEqual(state.rules_text(), "(no project rules set)")

    def test_save_rules_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = _AppState(tmp, ["be nice", "write tests"])
            state.save_rules()
            self.assertEqual(
                state.rules_path().read_text(encoding="utf-8"),
                "be nice\nwrite tests\n",
            )
            state.load_rules()
            self.assertEqual(state.rules, ["be nice", "write tests"])


class _FakeRulesText:
    def __init__(self, text=""):
        self.text = text

    def get(self, _start, _end):
        return self.text


class _FakeChat:
    """Just enough of ChatView to call the real ``_save_rules``."""

    def __init__(self, app, editor_text, dirty=False):
        self.app = app
        self._rules_text = _FakeRulesText(editor_text)
        self._rules_dirty = dirty
        self.refreshed = 0

    def _refresh_rules(self):
        self.refreshed += 1

    _save_rules = ChatView._save_rules


class TestSaveRulesGuard(unittest.TestCase):
    def _chat(self, editor, disk_rules, dirty):
        app = _AppState(".", disk_rules)
        app.save_rules = mock.MagicMock()
        app.toast = mock.MagicMock()
        chat = _FakeChat(app, editor, dirty)
        chat._save_rules(notify=False)
        return app, chat

    def test_blank_editor_does_not_wipe_disk_rules(self):
        app, chat = self._chat("", ["keep me"], dirty=False)
        app.save_rules.assert_not_called()
        self.assertEqual(app.rules, ["keep me"])
        self.assertEqual(chat.refreshed, 1)

    def test_intentional_clear_saves_empty(self):
        app, chat = self._chat("", ["remove me"], dirty=True)
        app.save_rules.assert_called_once()
        self.assertEqual(app.rules, [])

    def test_unchanged_rules_skip_rewrite(self):
        app, chat = self._chat("a\nb", ["a", "b"], dirty=False)
        app.save_rules.assert_not_called()
        self.assertEqual(app.rules, ["a", "b"])

    def test_edit_is_saved(self):
        app, chat = self._chat("new rule", ["old rule"], dirty=True)
        app.save_rules.assert_called_once()
        self.assertEqual(app.rules, ["new rule"])


if __name__ == "__main__":
    unittest.main()
