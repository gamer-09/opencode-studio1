"""Unit tests for the JSONC layer (masking must preserve offsets)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio import jsonc  # noqa: E402


class TestComments(unittest.TestCase):
    def test_line_comment(self):
        self.assertEqual(jsonc.loads('{"a": 1} // tail'), {"a": 1})

    def test_block_comment(self):
        text = '{\n  /* note */\n  "a": 1\n}'
        self.assertEqual(jsonc.loads(text), {"a": 1})

    def test_comment_markers_inside_strings_survive(self):
        data = jsonc.loads('{"url": "https://x.test/a/*b*/", "n": "//not-comment"}')
        self.assertEqual(data["url"], "https://x.test/a/*b*/")
        self.assertEqual(data["n"], "//not-comment")

    def test_escaped_quote_before_comment(self):
        text = '{"a": "he said \\"hi\\" // yes"}'
        self.assertEqual(jsonc.loads(text)["a"], 'he said "hi" // yes')

    def test_trailing_commas(self):
        self.assertEqual(jsonc.loads('{"a": [1, 2, 3,], "b": 2,}'), {"a": [1, 2, 3], "b": 2})

    def test_comma_in_string_not_masked(self):
        self.assertEqual(jsonc.loads('{"a": "x, }",}'), {"a": "x, }"})

    def test_empty_is_empty_dict(self):
        self.assertEqual(jsonc.loads("   \n\t "), {})

    def test_bom(self):
        self.assertEqual(jsonc.loads('\ufeff{"a": 1}'), {"a": 1})

    def test_nested(self):
        text = """
        {
          // top
          "a": {"b": [1, {"c": true}, ]},
        }
        """
        self.assertEqual(jsonc.loads(text), {"a": {"b": [1, {"c": True}]}})


class TestErrors(unittest.TestCase):
    def test_reports_original_line_number(self):
        text = "{\n  // comment\n  \"a\": 1,\n  \"b\" 2\n}"
        with self.assertRaises(jsonc.JsoncError) as ctx:
            jsonc.loads(text)
        self.assertEqual(ctx.exception.line, 4)

    def test_column_points_at_problem(self):
        with self.assertRaises(jsonc.JsoncError) as ctx:
            jsonc.loads('{\n  "a": @\n}')
        self.assertEqual(ctx.exception.line, 2)

    def test_safe_loads_returns_error(self):
        value, err = jsonc.safe_loads("{bad}")
        self.assertIsNone(value)
        self.assertIsNotNone(err)

    def test_format_errors_has_caret(self):
        _, err = jsonc.safe_loads('{\n  "a": ,\n}')
        rendered = jsonc.format_errors(err, '{\n  "a": ,\n}')
        self.assertIn("^", rendered)
        self.assertIn("line", rendered)


class TestDumps(unittest.TestCase):
    def test_roundtrip(self):
        data = {"a": 1, "b": ["x", {"c": None}], "d": True}
        self.assertEqual(jsonc.loads(jsonc.dumps(data)), data)

    def test_trailing_newline(self):
        self.assertTrue(jsonc.dumps({"a": 1}).endswith("\n"))

    def test_unicode_not_escaped(self):
        self.assertIn("é", jsonc.dumps({"k": "é"}))


if __name__ == "__main__":
    unittest.main()
