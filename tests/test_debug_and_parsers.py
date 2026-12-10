"""Tests for the debug capture, log parsing and effective-config summary."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from ocstudio import debug, parsers, proc


class TestAnsi(unittest.TestCase):
    def test_strips_colour_codes(self) -> None:
        self.assertEqual(parsers.strip_ansi("\x1b[32mok\x1b[0m"), "ok")

    def test_strips_osc_hyperlink(self) -> None:
        text = "\x1b]8;;https://x\x07label\x1b]8;;\x07"
        self.assertEqual(parsers.strip_ansi(text), "label")

    def test_leaves_plain_text_alone(self) -> None:
        self.assertEqual(parsers.strip_ansi("plain [text]"), "plain [text]")

    def test_proc_result_text_strips_ansi(self) -> None:
        result = proc.Result(stdout="\x1b[1mbold\x1b[0m\n", stderr="")
        self.assertEqual(result.text, "bold")


class TestLogParsing(unittest.TestCase):
    LINE = (
        'timestamp=2026-12-09T15:18:16.577Z level=INFO run=9332ebcf '
        'message="watcher stopped" path="C:\\tmp\\a.md" type=file role=server'
    )

    def test_fields(self) -> None:
        entry = parsers.parse_log_line(self.LINE)
        self.assertEqual(entry["level"], "INFO")
        self.assertEqual(entry["role"], "server")
        self.assertEqual(entry["message"], "watcher stopped")
        self.assertEqual(entry["extra"]["path"], "C:\\tmp\\a.md")
        self.assertEqual(entry["extra"]["type"], "file")
        self.assertRegex(entry["time"], r"^\d{2}:\d{2}:\d{2}$")
        self.assertRegex(entry["date"], r"^\d{4}-\d{2}-\d{2} ")

    def test_plain_line_is_kept(self) -> None:
        entry = parsers.parse_log_line("a stack trace line")
        self.assertEqual(entry["message"], "a stack trace line")
        self.assertEqual(entry["level"], "")
        self.assertEqual(entry["extra"], {})

    def test_ansi_in_line_is_removed(self) -> None:
        entry = parsers.parse_log_line("\x1b[31mtimestamp=2026-12-09T00:00:00Z level=ERROR "
                                       'message="boom" role=cli\x1b[0m')
        self.assertEqual(entry["level"], "ERROR")
        self.assertEqual(entry["message"], "boom")

    def test_escaped_quote_in_message(self) -> None:
        entry = parsers.parse_log_line(
            'timestamp=2026-12-09T00:00:00Z level=WARN message="say \\"hi\\"" role=cli'
        )
        self.assertEqual(entry["message"], 'say "hi"')


class TestEffectiveSummary(unittest.TestCase):
    def test_override_and_sections(self) -> None:
        docs = [
            {"type": "document", "path": "C:/g/opencode.jsonc",
             "info": {"theme": {"name": "gruvbox"}, "model": "a/b"}},
            {"type": "document", "path": "C:/p/opencode.jsonc",
             "info": {"model": "c/d", "permissions": [1, 2]}},
            {"type": "directory", "path": "C:/g"},
        ]
        rows = parsers.summarize_effective(docs)
        by_path = {row["path"]: row for row in rows}
        self.assertEqual(by_path["model"]["value"], "c/d")
        self.assertEqual(by_path["model"]["source"], "C:/p/opencode.jsonc")
        self.assertEqual(by_path["theme.name"]["section"], "theme")
        self.assertEqual(by_path["permissions"]["value"], "2 items")
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["section"] for r in rows], sorted(r["section"] for r in rows))

    def test_booleans_and_null(self) -> None:
        rows = parsers.summarize_effective(
            [{"path": "x", "info": {"a": True, "b": False, "c": None}}]
        )
        values = {row["path"]: row["value"] for row in rows}
        self.assertEqual(values, {"a": "on", "b": "off", "c": "null"})

    def test_empty(self) -> None:
        self.assertEqual(parsers.summarize_effective([]), [])
        self.assertEqual(parsers.summarize_effective([{"type": "directory"}]), [])

    def test_schema_pointer_is_skipped(self) -> None:
        rows = parsers.summarize_effective(
            [{"path": "x", "info": {"$schema": "https://example/schema.json", "model": "a/b"}}]
        )
        self.assertEqual([row["path"] for row in rows], ["model"])


class TestDebugBuffer(unittest.TestCase):
    def setUp(self) -> None:
        debug.clear()
        debug.set_opencode_flags(False)

    def tearDown(self) -> None:
        debug.clear()
        debug.set_opencode_flags(False)

    def test_record_and_read(self) -> None:
        debug.info("cli", "hello")
        debug.error("ui", "boom", detail="trace")
        entries = debug.entries()
        self.assertEqual([e.message for e in entries], ["hello", "boom"])
        self.assertEqual(entries[-1].detail, "trace")
        counts = debug.counts()
        self.assertEqual(counts["INFO"], 1)
        self.assertEqual(counts["ERROR"], 1)

    def test_clear(self) -> None:
        debug.record("INFO", "x", "y")
        debug.clear()
        self.assertEqual(debug.entries(), [])
        self.assertEqual(debug.latest_seq(), 0)

    def test_sequence_increases(self) -> None:
        first = debug.latest_seq()
        debug.record("DEBUG", "x", "one")
        self.assertEqual(debug.latest_seq(), first + 1)

    def test_secrets_are_scrubbed(self) -> None:
        debug.info("cli", "token=supersecret", detail="Bearer abcdefgh123")
        entry = debug.entries()[-1]
        self.assertNotIn("supersecret", entry.message)
        self.assertNotIn("abcdefgh123", entry.detail)

    def test_opencode_flag_toggle(self) -> None:
        self.assertFalse(debug.opencode_flags_enabled())
        debug.set_opencode_flags(True)
        self.assertTrue(debug.opencode_flags_enabled())

    def test_long_detail_is_capped(self) -> None:
        debug.info("x", "big", detail="a" * 20000)
        entry = debug.entries()[-1]
        self.assertLess(len(entry.detail), 20000)
        self.assertIn("more characters", entry.detail)


if __name__ == "__main__":
    unittest.main()
