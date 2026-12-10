"""Tests for path resolution and safe argv construction."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio import paths, proc  # noqa: E402


class TestPaths(unittest.TestCase):
    def test_config_filenames_prefers_jsonc(self):
        self.assertEqual(paths.CONFIG_FILENAMES[0], "opencode.jsonc")

    def test_cli_config_location(self):
        self.assertEqual(paths.cli_config_file().name, "cli.json")
        self.assertEqual(paths.cli_config_file().parent.name, "opencode")

    def test_log_file(self):
        log = paths.log_file()
        self.assertEqual(log.name, "opencode.log")
        self.assertEqual(log.parent.name, "log")

    def test_project_candidates_order(self):
        cands = paths.project_config_candidates(Path("C:/proj"))
        names = [str(c).replace("\\", "/") for c in cands]
        self.assertEqual(names[0], "C:/proj/opencode.jsonc")
        self.assertEqual(names[-1], "C:/proj/.opencode/opencode.json")

    def test_find_project_root_with_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            nested = root / "a" / "b"
            nested.mkdir(parents=True)
            self.assertEqual(paths.find_project_root(nested), root.resolve())

    def test_find_project_root_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(paths.find_project_root(Path(tmp)), Path(tmp).resolve())

    def test_pretty_path_shortens_home(self):
        self.assertTrue(paths.pretty_path(paths.home()).startswith("~"))


class TestEllipsize(unittest.TestCase):
    def test_short_text_unchanged(self):
        self.assertEqual(paths.ellipsize("~/proj", 30), "~/proj")

    def test_long_path_keeps_root_and_leaf(self):
        text = r"C:\Users\samue\Cascadeprojects\opencode-studio"
        out = paths.ellipsize(text, 24)
        self.assertLessEqual(len(out), 24)
        self.assertTrue(out.startswith("C:"), out)
        self.assertTrue(out.endswith("opencode-studio"), out)
        self.assertIn("…", out)

    def test_leaf_name_never_cut(self):
        out = paths.ellipsize(r"~/Cascadeprojects/opencode-studio", 26)
        self.assertTrue(out.endswith("opencode-studio"), out)
        self.assertLessEqual(len(out), 26)

    def test_tiny_limit_is_safe(self):
        self.assertEqual(paths.ellipsize("abcdef", 3), "abcdef")
        self.assertEqual(paths.ellipsize("", 10), "")

    def test_no_dangling_separator_before_ellipsis(self):
        out = paths.ellipsize(r"C:\Users\samue\some\very\long\folder\name", 22)
        self.assertNotIn("\\…", out)


class TestProc(unittest.TestCase):
    def test_missing_program_returns_127(self):
        result = proc.run("definitely-not-a-real-program-xyz", [])
        self.assertEqual(result.code, 127)
        self.assertFalse(result.ok)
        self.assertIn("not found", result.error)

    def test_python_roundtrip(self):
        result = proc.run(sys.executable, ["-c", "print('hello')"], timeout=30)
        self.assertTrue(result.ok)
        self.assertEqual(result.stdout.strip(), "hello")

    def test_nonzero_exit_keeps_stderr(self):
        result = proc.run(sys.executable, ["-c", "import sys;sys.stderr.write('boom');sys.exit(3)"])
        self.assertEqual(result.code, 3)
        self.assertFalse(result.ok)
        self.assertIn("boom", result.message)

    def test_timeout_is_reported(self):
        result = proc.run(sys.executable, ["-c", "import time;time.sleep(5)"], timeout=0.4)
        self.assertFalse(result.ok)
        self.assertIn("Timed out", result.error)

    def test_arguments_are_not_shell_interpreted(self):
        payload = "a; echo INJECTED & whoami"
        result = proc.run(sys.executable, ["-c", "import sys;print(sys.argv[1])", payload], timeout=30)
        self.assertTrue(result.ok)
        self.assertEqual(result.stdout.strip(), payload)

    def test_stdin_text_keeps_newlines(self):
        script = "import sys;print(sys.stdin.read())"
        prompt = "PROJECT RULES (follow these):\n- rule one\n\nbuild a fancy word"
        result = proc.run(sys.executable, ["-c", script], stdin_text=prompt, timeout=30)
        self.assertTrue(result.ok, result.message)
        self.assertIn("PROJECT RULES (follow these):", result.stdout)
        self.assertIn("rule one", result.stdout)
        self.assertIn("build a fancy word", result.stdout)

    @unittest.skipUnless(os.name == "nt", "Windows-specific .cmd shim handling")
    def test_cmd_shim_reads_multiline_prompt_from_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            shim = Path(tmp) / "shim.cmd"
            shim.write_text(
                "@echo off\n"
                f'"{sys.executable}" -c "import sys; print(sys.stdin.read())"\n',
                encoding="ascii",
            )
            prompt = "PROJECT RULES (follow these):\n- rule one\n\nbuild a fancy word"
            result = proc.run(str(shim), [], stdin_text=prompt, timeout=30)
            self.assertTrue(result.ok, result.message)
            self.assertIn("rule one", result.stdout)
            self.assertIn("build a fancy word", result.stdout)

    def test_build_argv_none_for_missing(self):
        self.assertIsNone(proc.build_argv("nope-xyz-123", []))

    def test_build_argv_resolves_python(self):
        argv = proc.build_argv(sys.executable, ["-V"])
        self.assertIsNotNone(argv)
        self.assertEqual(argv[0], sys.executable)

    @unittest.skipUnless(os.name == "nt", "Windows-specific .cmd shim handling")
    def test_cmd_shim_wrapped_in_comspec(self):
        with tempfile.TemporaryDirectory() as tmp:
            shim = Path(tmp) / "shim.cmd"
            shim.write_text("@echo off\necho from-shim\n", encoding="ascii")
            result = proc.run(str(shim), [], timeout=30)
            self.assertTrue(result.ok, result.message)
            self.assertIn("from-shim", result.stdout)

    def test_kill_tree_stops_process(self):
        process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
        )
        try:
            proc.kill_tree(process)
            process.wait(timeout=10)
            self.assertIsNotNone(process.poll())
        finally:
            if process.poll() is None:
                process.kill()


if __name__ == "__main__":
    unittest.main()
