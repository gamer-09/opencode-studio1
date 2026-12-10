"""Tests for view-layer pure logic: skills scan, redaction, log tail, quoting."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio import paths  # noqa: E402
from ocstudio.views.extensions import scan_skills  # noqa: E402
from ocstudio.views.launch import quote  # noqa: E402
from ocstudio.views.logs import LEVEL_RE, ROLE_RE, redact, tail  # noqa: E402


class TestSkills(unittest.TestCase):
    def test_scans_global_and_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_dir = root / "global"
            project_dir = root / "project"
            for base, name in ((global_dir, "canon"), (project_dir / ".opencode" / "skills", "local")):
                skill = base / name
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: does {name} things\n---\nbody",
                    encoding="utf-8",
                )
            with mock.patch.object(paths, "skills_dir", lambda: global_dir), \
                 mock.patch.object(paths, "project_skills_dir", lambda _p: project_dir / ".opencode" / "skills"):
                found = scan_skills(project_dir)
            names = {s["name"]: s["source"] for s in found}
            self.assertEqual(names.get("canon"), "global")
            self.assertEqual(names.get("local"), "project")

    def test_missing_dirs_are_safe(self):
        with mock.patch.object(paths, "skills_dir", lambda: Path("C:/definitely/missing")), \
             mock.patch.object(paths, "project_skills_dir", lambda _p: Path("C:/also/missing")):
            self.assertEqual(scan_skills(Path("C:/x")), [])

    def test_heading_used_when_no_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            skill = root / "alpha"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("# Alpha skill\ncontent", encoding="utf-8")
            with mock.patch.object(paths, "skills_dir", lambda: root), \
                 mock.patch.object(paths, "project_skills_dir", lambda _p: root / "none"):
                found = scan_skills(Path(tmp))
            self.assertEqual(found[0]["description"], "Alpha skill")


class TestRedaction(unittest.TestCase):
    def test_cred_masked(self):
        line = "key=openrouter:credential:cred_16609f83900120u0l0r8VXtnBg ok"
        self.assertNotIn("16609f8390", redact(line))

    def test_api_keys_masked(self):
        for secret in ("sk-abcdefghijklmnop", "ghp_ABCDEFGHIJKLMNOP", "Bearer abcdefghijkl"):
            self.assertNotIn(secret, redact(f"value {secret}"))

    def test_password_masked(self):
        self.assertNotIn("hunter2", redact("password=hunter2"))

    def test_normal_text_untouched(self):
        text = "timestamp=2026-12-09T14:06:19.047Z level=INFO message=started"
        self.assertEqual(redact(text), text)


class TestTail(unittest.TestCase):
    def test_reads_last_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            path.write_text("\n".join(f"line{i}" for i in range(100)), encoding="utf-8")
            lines, size = tail(path, max_bytes=200)
            self.assertGreater(size, 0)
            self.assertIn("line99", lines[-1])
            self.assertNotIn("line0", lines)

    def test_missing_file(self):
        lines, size = tail(Path("C:/nope/nope.log"))
        self.assertEqual(lines, [])
        self.assertEqual(size, 0)

    def test_patterns(self):
        line = "timestamp=2026-12-09T14:06:19.047Z level=WARN run=abc message=x role=cli"
        self.assertEqual(LEVEL_RE.search(line).group(1), "WARN")
        self.assertEqual(ROLE_RE.search(line).group(1), "cli")

    def test_line_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "big.log"
            path.write_text("\n".join(str(i) for i in range(5000)), encoding="utf-8")
            lines, _ = tail(path, max_bytes=10_000_000)
            self.assertLessEqual(len(lines), 3000)


class TestQuote(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(quote("--auto"), "--auto")

    def test_spaces(self):
        self.assertEqual(quote("hello world"), '"hello world"')

    def test_quotes_escaped(self):
        self.assertIn(r'\"', quote('say "hi"'))

    def test_empty(self):
        self.assertEqual(quote(""), '""')

    def test_metacharacters_quoted(self):
        self.assertTrue(quote("a&b").startswith('"'))


class TestVersion(unittest.TestCase):
    def test_normalize(self):
        from ocstudio.ocli import normalize_version

        self.assertEqual(normalize_version("opencode v2.4.6\n"), "2.4.6")
        self.assertEqual(normalize_version("2.4.6"), "2.4.6")
        self.assertEqual(normalize_version("v1.0.0"), "1.0.0")
        self.assertEqual(normalize_version(""), "")
        self.assertEqual(normalize_version("OpenCode 3.1"), "3.1")


class TestFuzzy(unittest.TestCase):
    def test_exact_substring_scores_best(self):
        from ocstudio.app import _fuzzy_score

        self.assertLess(_fuzzy_score("model", "models browser"), _fuzzy_score("mdl", "models browser"))

    def test_no_match_is_none(self):
        from ocstudio.app import _fuzzy_score

        self.assertIsNone(_fuzzy_score("zzz", "models"))

    def test_subsequence(self):
        from ocstudio.app import _fuzzy_score

        self.assertIsNotNone(_fuzzy_score("mdl", "models"))


if __name__ == "__main__":
    unittest.main()
