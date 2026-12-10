"""Parser tests using output captured from the real opencode v2.4.6 CLI."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio import parsers  # noqa: E402

MODELS = """google/deep-research-max-preview-04-2026
google/gemini-2.5-flash-lite
opencode/big-pickle
"""

SESSIONS = (
    "ses_dd8b6b94affeUCjgP8ttPu9Jf\tfull_compare.py purpose\t12/9/2026, 2:46:18 PM\n"
    "ses_ed54975f7ffeo1dFh71DzYr0zF\tPrompt flow testing project setup\t10/11/2026, 2:23:13 PM\n"
)

AUTH = """Google      Google                      stored
Groq        Groq                        stored
OpenRouter  OpenRouter                  stored
"""

STATS = {
    "sessions": 11,
    "prompts": 139,
    "steps": 2380,
    "tokens": {
        "input": 6168917,
        "output": 698477,
        "reasoning": 811167,
        "cache": {"read": 194092402, "write": 0},
    },
    "cost": 0.0273822,
    "tools": {
        "totals": {"calls": 2708, "succeeded": 2671, "failed": 34, "unfinished": 3},
        "usage": [{"name": "shell", "calls": 1430}],
    },
}


class TestParsers(unittest.TestCase):
    def test_models(self):
        models = parsers.parse_models(MODELS)
        self.assertEqual(len(models), 3)
        self.assertIn("google/gemini-2.5-flash-lite", models)

    def test_models_ignores_noise(self):
        self.assertEqual(parsers.parse_models("no models\n\n  \nfoo"), [])

    def test_sessions(self):
        sessions = parsers.parse_sessions(SESSIONS)
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["id"], "ses_dd8b6b94affeUCjgP8ttPu9Jf")
        self.assertEqual(sessions[0]["title"], "full_compare.py purpose")
        self.assertTrue(sessions[0]["when"].startswith("12/9/2026"))

    def test_sessions_skip_header(self):
        self.assertEqual(parsers.parse_sessions("ID  TITLE  WHEN\n"), [])

    def test_auth(self):
        entries = parsers.parse_auth(AUTH)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["name"], "Google")
        self.assertEqual(entries[2]["provider"], "OpenRouter")
        self.assertEqual(entries[0]["status"], "stored")

    def test_plugins_empty(self):
        self.assertEqual(parsers.parse_plugins("No plugins found\n"), [])

    def test_plugins_bullets(self):
        self.assertEqual(parsers.parse_plugins("- foo@1.0\n* bar\n"), ["foo@1.0", "bar"])

    def test_mcp_empty(self):
        self.assertEqual(parsers.parse_mcp("No MCP servers configured\n"), [])

    def test_mcp_rows(self):
        rows = parsers.parse_mcp("github   connected\nfs   stopped\n")
        self.assertEqual([r["name"] for r in rows], ["github", "fs"])

    def test_service_url(self):
        self.assertEqual(
            parsers.parse_service_url("http://127.0.0.1:28894\n"), "http://127.0.0.1:28894"
        )
        self.assertIsNone(parsers.parse_service_url("not running"))

    def test_flatten_stats(self):
        flat = parsers.flatten_stats(STATS)
        self.assertEqual(flat["sessions"], 11)
        self.assertEqual(flat["tool_calls"], 2708)
        self.assertAlmostEqual(flat["success_rate"], 2671 / 2705, places=6)
        self.assertEqual(flat["cache_read"], 194092402)

    def test_flatten_stats_empty_is_safe(self):
        flat = parsers.flatten_stats(None)
        self.assertEqual(flat["sessions"], 0)
        self.assertEqual(flat["success_rate"], 0.0)

    def test_skill_frontmatter(self):
        text = "---\nname: canon\ndescription: checks things\n---\nbody"
        self.assertEqual(parsers.parse_skill_frontmatter(text)["name"], "canon")

    def test_skill_frontmatter_absent(self):
        self.assertEqual(parsers.parse_skill_frontmatter("# Title\n"), {})

    def test_human_number(self):
        self.assertEqual(parsers.human_number(1430), "1.4k")
        self.assertEqual(parsers.human_number(2_300_000), "2.3M")
        self.assertEqual(parsers.human_number(999), "999")
        self.assertEqual(parsers.human_number(0), "0")

    def test_human_money(self):
        self.assertEqual(parsers.human_money(0.0273), "$0.0273")
        self.assertEqual(parsers.human_money(12.5), "$12.50")

    def test_human_bytes(self):
        self.assertEqual(parsers.human_bytes(26_254_873), "25.0 MB")

    def test_short_time(self):
        self.assertEqual(parsers.short_time("12/9/2026, 2:46:18 PM"), "12/9/2026 2:46:18")


if __name__ == "__main__":
    unittest.main()
