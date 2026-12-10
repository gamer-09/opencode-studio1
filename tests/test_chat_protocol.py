"""Tests for the Chat control protocol (ASK/PLAN/JUDGE/SIMULATE) and helpers.

Pure logic only — no Tk window is created, so these run headless.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ocstudio.chat_protocol import (  # noqa: E402
    Directive,
    StreamItem,
    apply_plan_actions,
    clean_step,
    inline_plain,
    parse_directive,
    parse_stream_event,
    protocol_prompt,
    render_markdown,
)
from ocstudio.views.judge import build_judge_prompt, parse_judgement  # noqa: E402


class TestParseDirective(unittest.TestCase):
    def test_ask(self):
        self.assertEqual(parse_directive("ASK: Which database?"),
                         Directive("ASK", "Which database?"))

    def test_plan(self):
        self.assertEqual(parse_directive("PLAN: Add tests"),
                         Directive("PLAN", "Add tests"))

    def test_plan_done_not_plan(self):
        self.assertEqual(parse_directive("PLAN_DONE: 2"),
                         Directive("PLAN_DONE", "2"))

    def test_judge_can_be_empty(self):
        self.assertEqual(parse_directive("JUDGE:"), Directive("JUDGE", ""))

    def test_simulate(self):
        self.assertEqual(parse_directive("SIMULATE: empty input"),
                         Directive("SIMULATE", "empty input"))

    def test_markdown_and_bullets_tolerated(self):
        self.assertEqual(parse_directive("**ASK:** pick one"),
                         Directive("ASK", "pick one"))
        self.assertEqual(parse_directive("- `PLAN: do it`"),
                         Directive("PLAN", "do it"))

    def test_case_insensitive(self):
        self.assertEqual(parse_directive("ask: why?"),
                         Directive("ASK", "why?"))

    def test_plain_output_is_not_a_directive(self):
        self.assertIsNone(parse_directive("The plan is to add tests."))
        self.assertIsNone(parse_directive(""))
        self.assertIsNone(parse_directive("ASK:"))
        self.assertIsNone(parse_directive("PLAN:"))

    def test_indented_directive(self):
        self.assertEqual(parse_directive("    ASK: choose"),
                         Directive("ASK", "choose"))


class TestCleanStep(unittest.TestCase):
    def test_numbering(self):
        self.assertEqual(clean_step("1. Write the test"), "Write the test")
        self.assertEqual(clean_step("2) Run it"), "Run it")

    def test_bullets(self):
        self.assertEqual(clean_step("- Ship it"), "Ship it")
        self.assertEqual(clean_step("• Ship it"), "Ship it")

    def test_plain(self):
        self.assertEqual(clean_step("  do the thing  "), "do the thing")


class TestApplyPlan(unittest.TestCase):
    def test_plan_replaces(self):
        steps = apply_plan_actions(
            [{"text": "old", "done": True}],
            plan=["1. one", "2. two"],
        )
        self.assertEqual([s["text"] for s in steps], ["one", "two"])
        self.assertTrue(all(not s["done"] for s in steps))

    def test_replan_keeps_done_on_unchanged_step(self):
        steps = apply_plan_actions(
            [{"text": "keep", "done": True}, {"text": "old", "done": False}],
            plan=["keep", "new"],
        )
        self.assertEqual(steps, [
            {"text": "keep", "done": True},
            {"text": "new", "done": False},
        ])

    def test_done_by_number(self):
        steps = apply_plan_actions(
            [{"text": "a", "done": False}, {"text": "b", "done": False}],
            done=["2"],
        )
        self.assertEqual([s["done"] for s in steps], [False, True])

    def test_done_by_text(self):
        steps = apply_plan_actions(
            [{"text": "write tests", "done": False}], done=["write tests"]
        )
        self.assertTrue(steps[0]["done"])

    def test_done_all(self):
        steps = apply_plan_actions(
            [{"text": "a", "done": False}, {"text": "b", "done": False}],
            done=["all"],
        )
        self.assertTrue(all(s["done"] for s in steps))

    def test_no_actions_returns_copy(self):
        original = [{"text": "a", "done": True}]
        steps = apply_plan_actions(original)
        self.assertEqual(steps, original)
        steps[0]["done"] = False
        self.assertTrue(original[0]["done"])

    def test_out_of_range_is_ignored(self):
        steps = apply_plan_actions([{"text": "a", "done": False}], done=["9"])
        self.assertFalse(steps[0]["done"])


class TestRenderMarkdown(unittest.TestCase):
    def test_bold_and_code_markers_removed(self):
        text = "".join(i.text for i in render_markdown("Use **bold** and `code`."))
        self.assertEqual(text, "Use bold and code.\n")
        self.assertNotIn("**", text)
        self.assertNotIn("`", text)

    def test_heading_is_tagged(self):
        items = render_markdown("# Title")
        self.assertEqual(items[0].kind, "heading")
        self.assertEqual(items[0].text, "Title\n")

    def test_bullets(self):
        items = render_markdown("- one\n* two\n+ three")
        self.assertEqual([i.kind for i in items], ["bullet"] * 3)
        self.assertEqual([i.text for i in items], ["• one\n", "• two\n", "• three\n"])

    def test_ordered_list_kept(self):
        items = render_markdown("1. first\n2) second")
        self.assertEqual([i.text for i in items], ["1. first\n", "2. second\n"])

    def test_fenced_code_block_verbatim(self):
        items = render_markdown("```python\ndef f():\n    return 1\n```")
        kinds = [i.kind for i in items]
        self.assertIn("code", kinds)
        code = "".join(i.text for i in items if i.kind == "code")
        self.assertIn("    return 1", code)
        self.assertNotIn("```", "".join(i.text for i in items))

    def test_quote_and_rule(self):
        items = render_markdown("> note\n---")
        self.assertEqual(items[0].kind, "quote")
        self.assertEqual(items[0].text, "│ note\n")
        self.assertEqual(items[1].kind, "rule")

    def test_blank_line_kept(self):
        items = render_markdown("a\n\nb")
        self.assertEqual([i.text for i in items], ["a\n", "\n", "b\n"])

    def test_link_flattened(self):
        self.assertEqual(inline_plain("[docs](https://x.y)"), "docs (https://x.y)")

    def test_italic_markers_removed(self):
        self.assertEqual(inline_plain("this is *very* good"), "this is very good")


class TestParseStreamEvent(unittest.TestCase):
    def test_reasoning_event(self):
        line = ('{"type":"reasoning","part":{"type":"reasoning",'
                '"text":"thinking..."}}')
        items = parse_stream_event(line)
        self.assertEqual(items, [StreamItem("thought", text="thinking...")])

    def test_text_event(self):
        line = '{"type":"text","part":{"type":"text","text":"hello"}}'
        items = parse_stream_event(line)
        self.assertEqual(items, [StreamItem("text", text="hello")])

    def test_directive_inside_text_event(self):
        line = '{"type":"text","part":{"type":"text","text":"ASK: which db?"}}'
        items = parse_stream_event(line)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].kind, "directive")
        self.assertEqual(items[0].directive, Directive("ASK", "which db?"))

    def test_ignores_step_events_and_noise(self):
        step = '{"type":"step_start","part":{"type":"step-start"}}'
        self.assertIsNone(parse_stream_event(step))
        self.assertIsNone(parse_stream_event("not json"))
        self.assertIsNone(parse_stream_event(""))


class TestProtocolPrompt(unittest.TestCase):
    def test_mentions_every_marker(self):
        text = protocol_prompt()
        for marker in ("ASK:", "PLAN:", "PLAN_DONE:", "JUDGE:", "SIMULATE:"):
            self.assertIn(marker, text)


class TestJudgeHelpers(unittest.TestCase):
    def test_prompt_includes_rules_and_output(self):
        prompt = build_judge_prompt("be nice", "print('hi')")
        self.assertIn("be nice", prompt)
        self.assertIn("print('hi')", prompt)

    def test_output_is_capped(self):
        prompt = build_judge_prompt("", "x" * 10_000)
        self.assertLess(len(prompt), 4000)

    def test_parse_verdict(self):
        verdict, reasons = parse_judgement(
            "VERDICT: Not good\nREASONS: it crashes on empty input"
        )
        self.assertEqual(verdict, "Not good")
        self.assertEqual(reasons, "it crashes on empty input")

    def test_parse_fallback(self):
        verdict, reasons = parse_judgement("looks fine to me")
        self.assertEqual(verdict, "—")
        self.assertEqual(reasons, "looks fine to me")

    def test_parse_case_insensitive(self):
        verdict, reasons = parse_judgement("verdict: good\nreasons: yes")
        self.assertEqual(verdict, "good")
        self.assertEqual(reasons, "yes")


if __name__ == "__main__":
    unittest.main()
