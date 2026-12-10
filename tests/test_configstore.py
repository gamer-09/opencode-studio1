"""Config store tests: comment preservation, atomic writes, backups."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio import configstore, jsonc, paths  # noqa: E402


class TempHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._patch = mock.patch.object(paths, "app_data_dir", lambda: self.tmp / "app")
        self._patch2 = mock.patch.object(paths, "backups_dir", lambda: self.tmp / "app" / "backups")
        self._patch.start()
        self._patch2.start()

    def tearDown(self):
        self._patch2.stop()
        self._patch.stop()
        self._tmp.cleanup()


class TestDocument(TempHome):
    def test_missing_file_is_empty_ok(self):
        doc = configstore.load_document(self.tmp / "nope.json")
        self.assertFalse(doc.exists)
        self.assertTrue(doc.ok)
        self.assertEqual(doc.as_dict(), {})

    def test_parse_error_is_reported(self):
        path = self.tmp / "bad.json"
        path.write_text('{"a": }', encoding="utf-8")
        doc = configstore.load_document(path)
        self.assertFalse(doc.ok)
        self.assertIsNotNone(doc.error)

    def test_jsonc_with_comments_loads(self):
        path = self.tmp / "c.jsonc"
        path.write_text('{\n // hi\n "a": 1,\n}', encoding="utf-8")
        doc = configstore.load_document(path)
        self.assertTrue(doc.ok)
        self.assertEqual(doc.data, {"a": 1})


class TestWrites(TempHome):
    def test_update_preserves_unknown_keys(self):
        path = self.tmp / "opencode.jsonc"
        path.write_text('{"$schema": "s", "keep": {"x": 1}}', encoding="utf-8")

        def mutate(data):
            configstore.set_nested(data, "theme.name", "gruvbox")

        configstore.update_json_file(path, mutate)
        result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["keep"], {"x": 1})
        self.assertEqual(result["theme"]["name"], "gruvbox")
        self.assertEqual(result["$schema"], "s")

    def test_create_with_schema(self):
        path = self.tmp / "new.json"
        configstore.update_json_file(path, lambda d: d.update({"model": "a/b"}), schema="https://x")
        result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["$schema"], "https://x")
        self.assertEqual(result["model"], "a/b")

    def test_refuses_to_edit_broken_file(self):
        path = self.tmp / "broken.json"
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(configstore.ConfigError):
            configstore.update_json_file(path, lambda d: None)

    def test_backup_created(self):
        path = self.tmp / "opencode.json"
        path.write_text('{"a": 1}', encoding="utf-8")
        configstore.update_json_file(path, lambda d: d.update({"b": 2}))
        backups = list((self.tmp / "app" / "backups").glob("opencode.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8")), {"a": 1})

    def test_atomic_write_leaves_no_temp_files(self):
        path = self.tmp / "x.json"
        configstore.atomic_write(path, '{"a": 1}\n')
        leftovers = [p.name for p in self.tmp.iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_write_creates_parent_dirs(self):
        path = self.tmp / "deep" / "dir" / "f.json"
        configstore.atomic_write(path, "{}\n")
        self.assertTrue(path.is_file())

    def test_backup_pruning(self):
        path = self.tmp / "p.json"
        path.write_text("{}", encoding="utf-8")
        for i in range(30):
            (self.tmp / "app" / "backups").mkdir(parents=True, exist_ok=True)
            (self.tmp / "app" / "backups" / f"p.json.{i:04d}.bak").write_text("{}")
        configstore.prune_backups("p.json", keep=5)
        remaining = list((self.tmp / "app" / "backups").glob("p.json.*.bak"))
        self.assertEqual(len(remaining), 5)


class TestNested(TempHome):
    def test_set_nested_creates_path(self):
        data = {}
        configstore.set_nested(data, "a.b.c", 3)
        self.assertEqual(data, {"a": {"b": {"c": 3}}})

    def test_set_nested_overwrites_scalar_parent(self):
        data = {"a": 1}
        configstore.set_nested(data, "a.b", 2)
        self.assertEqual(data, {"a": {"b": 2}})

    def test_delete_nested(self):
        data = {"a": {"b": {"c": 1}}}
        self.assertTrue(configstore.delete_nested(data, "a.b.c"))
        self.assertEqual(data, {"a": {"b": {}}})
        self.assertFalse(configstore.delete_nested(data, "nope"))

    def test_get_nested(self):
        self.assertEqual(configstore.get_nested({"a": {"b": 2}}, "a.b"), 2)
        self.assertIsNone(configstore.get_nested({"a": 1}, "a.b"))

    def test_coerce(self):
        self.assertIs(configstore.coerce("true"), True)
        self.assertIs(configstore.coerce("false"), False)
        self.assertEqual(configstore.coerce("42"), 42)
        self.assertEqual(configstore.coerce("3.5"), 3.5)
        self.assertEqual(configstore.coerce("gruvbox"), "gruvbox")
        self.assertIsNone(configstore.coerce("   "))

    def test_comment_file_survives_edit_but_loses_comments(self):
        # Documented behaviour: a JSONC rewrite is valid JSON, comments dropped.
        path = self.tmp / "c.jsonc"
        path.write_text('{\n  // gone after save\n  "a": 1\n}', encoding="utf-8")
        configstore.update_json_file(path, lambda d: d.update({"b": 2}))
        result = jsonc.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result, {"a": 1, "b": 2})


if __name__ == "__main__":
    unittest.main()
