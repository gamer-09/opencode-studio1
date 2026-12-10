"""The tiny line protocol the AI uses to drive Studio from inside Chat.

``opencode run`` is headless: the model cannot click a button, open a dialog or
edit Studio state.  So Chat teaches it a few one-line directives and Studio
reacts to them after the turn finishes:

    ASK: <question>          show a dialog, send the answer back to the session
    PLAN: <step>             replace the todo list (one line per step)
    PLAN_DONE: <n|all>       tick a step off
    JUDGE: <text>            have Studio review output and feed the verdict back
    SIMULATE: <scenario>     run a hostile prompt and feed the result back

Everything here is pure (no Tk, no subprocesses) so it can be unit tested
headless.  ``chat.py`` only wires these helpers to widgets.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

#: Longest alternation first so ``PLAN_DONE`` is not read as ``PLAN``.
_DIRECTIVE_RE = re.compile(
    r"^(ASK|PLAN_DONE|PLAN|JUDGE|SIMULATE)\s*:\s*(.*)$",
    re.IGNORECASE,
)
_STEP_NUMBER_RE = re.compile(r"^(?:step\s*)?(\d+)", re.IGNORECASE)
_STEP_PREFIX_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s*")

#: Inline markdown markers Chat strips so the transcript reads as formatted
#: text instead of raw ``**``/backtick markup.
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_CODE_SPAN_RE = re.compile(r"`([^`]*)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_ITALIC_RE = re.compile(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])")
_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.*)$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")


@dataclass(frozen=True)
class Directive:
    """One parsed control line from the model."""

    kind: str
    value: str


@dataclass(frozen=True)
class StreamItem:
    """One parsed piece of a streamed event."""

    kind: str  # "text" | "thought" | "directive"
    text: str = ""
    directive: Directive | None = None


def _unformat(line: str) -> str:
    """Strip markdown/quoting noise so ``**ASK:** …`` still parses."""
    text = line.strip().replace("**", "")
    for prefix in ("- ", "* ", "• "):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    if text.startswith("`"):
        text = text[1:].strip()
    if text.endswith("`"):
        text = text[:-1].strip()
    return text


def parse_directive(line: str) -> Directive | None:
    """Return the directive on *line*, or ``None`` for ordinary output."""
    text = _unformat(line)
    if not text:
        return None
    match = _DIRECTIVE_RE.match(text)
    if not match:
        return None
    kind = match.group(1).upper()
    value = match.group(2).strip()
    if kind in ("ASK", "SIMULATE", "PLAN") and not value:
        return None
    return Directive(kind, value)


def parse_stream_event(line: str) -> list[StreamItem] | None:
    """Parse a single ``opencode run --format json`` event line.

    Returns a list of :class:`StreamItem` (text/thought/directive) for a
    meaningful event, or ``None`` to ignore it (step start/finish, noise).
    """
    raw = (line or "").strip()
    if not raw or not raw.startswith("{"):
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    event_type = data.get("type", "")
    part = data.get("part", {})
    if not isinstance(part, dict):
        part = {}
    part_type = part.get("type", "")

    if event_type == "reasoning" or part_type == "reasoning":
        text = part.get("text", "")
        if isinstance(text, str) and text.strip():
            return [StreamItem("thought", text=text.rstrip())]
        return None

    if event_type == "text" or part_type == "text":
        text = part.get("text", "")
        if not isinstance(text, str) or not text:
            return None
        items: list[StreamItem] = []
        for chunk in text.splitlines(keepends=True):
            line_text = chunk.rstrip("\r\n")
            directive = parse_directive(line_text)
            if directive is not None:
                items.append(StreamItem("directive", directive=directive))
            else:
                items.append(StreamItem("text", text=chunk))
        return items if items else None

    return None


def inline_plain(text: str) -> str:
    """Remove inline markdown so a line reads naturally in the transcript."""
    text = _LINK_RE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", text)
    text = _CODE_SPAN_RE.sub(lambda m: m.group(1), text)
    text = _BOLD_RE.sub(lambda m: m.group(1) or m.group(2), text)
    text = _ITALIC_RE.sub(lambda m: m.group(1), text)
    return text


def render_markdown(text: str) -> list[StreamItem]:
    """Turn a markdown reply into styled lines for the transcript.

    Chat renders the result with tags (``heading``/``code``/``bullet``/
    ``quote``/``text``) instead of dumping raw ``**``, backticks and list
    markers.  Fenced code blocks keep their content verbatim.
    """
    items: list[StreamItem] = []
    in_code = False
    for raw in (text or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            if in_code:
                lang = stripped[3:].strip()
                if lang:
                    items.append(StreamItem("code_lang", text=lang + "\n"))
            continue
        if in_code:
            items.append(StreamItem("code", text=raw.rstrip() + "\n"))
            continue
        if not stripped:
            items.append(StreamItem("text", text="\n"))
            continue
        if _RULE_RE.match(raw):
            items.append(StreamItem("rule", text="─" * 40 + "\n"))
            continue
        heading = _HEADING_RE.match(raw)
        if heading:
            items.append(StreamItem("heading", text=inline_plain(heading.group(2)) + "\n"))
            continue
        bullet = _BULLET_RE.match(raw)
        if bullet:
            items.append(StreamItem("bullet", text="• " + inline_plain(bullet.group(1)) + "\n"))
            continue
        ordered = _ORDERED_RE.match(raw)
        if ordered:
            items.append(
                StreamItem("bullet", text=f"{ordered.group(1)}. " + inline_plain(ordered.group(2)) + "\n")
            )
            continue
        if stripped.startswith(">"):
            items.append(StreamItem("quote", text="│ " + inline_plain(stripped[1:].strip()) + "\n"))
            continue
        items.append(StreamItem("text", text=inline_plain(raw.rstrip()) + "\n"))
    return items


def protocol_prompt() -> str:
    """Instructions appended to the prompt so the model knows the protocol.

    Written to be hard to miss: tells the model exactly WHEN to use each
    directive, with concrete triggers and examples, so it actually emits
    PLAN/JUDGE/SIMULATE/ASK instead of ignoring them.
    """
    return (
        "STUDIO CONTROL — you are running inside OpenCode Studio. You can\n"
        "control Studio by emitting directives on their own lines, exactly as\n"
        "written. Studio reads them after your turn ends and reports back.\n\n"
        "WHEN TO USE EACH DIRECTIVE:\n\n"
        "1. PLAN: <step>\n"
        "   Use BEFORE starting any multi-step work. Print one ``PLAN:`` line per\n"
        "   step, covering the whole task. Example:\n"
        "     PLAN: Create the file structure\n"
        "     PLAN: Write the core logic\n"
        "     PLAN: Add tests\n"
        "   Then tick steps off as you finish them:\n"
        "     PLAN_DONE: 1\n"
        "     PLAN_DONE: all\n\n"
        "2. JUDGE: <text>\n"
        "   Use AFTER finishing a change or output. Studio reviews it against the\n"
        "   project rules and sends you a verdict (Good / Not good / Needs work)\n"
        "   with reasons. Fix anything it flags. If you omit the text, Studio\n"
        "   judges your latest output.\n\n"
        "3. SIMULATE: <scenario>\n"
        "   Use when bad input could break your work. Studio runs a hostile test\n"
        "   prompt against the project and sends you the result so you can fix\n"
        "   what broke. Example: \"empty input\", \"huge payload\", \"conflicting\n"
        "   instructions\".\n\n"
        "4. ASK: <question>\n"
        "   Use INSTEAD OF GUESSING when you need a user decision. Studio shows a\n"
        "   popup and sends their answer back to this same conversation. Never\n"
        "   invent the user's answer — always wait for the popup.\n\n"
        "Every directive must be alone on its own line. Do not describe these\n"
        "directives to the user; just use them."
    )


def clean_step(text: str) -> str:
    """Turn ``1. Do the thing`` / ``- do the thing`` into ``Do the thing``."""
    step = text.strip()
    step = _STEP_PREFIX_RE.sub("", step)
    return step.strip()


def apply_plan_actions(
    steps: list[dict],
    plan: list[str] | None = None,
    done: list[str] | None = None,
) -> list[dict]:
    """Apply ``PLAN`` / ``PLAN_DONE`` directives to a list of step dicts.

    ``plan`` replaces the whole list when non-empty (a re-plan). Steps whose
    cleaned text already existed keep their done flag, so a re-plan does not
    erase progress on unchanged steps. ``done`` values are applied afterwards
    and accept a step number, ``all`` or a piece of step text.
    """
    current = [{"text": str(s.get("text", "")), "done": bool(s.get("done"))} for s in steps]

    cleaned_plan = [clean_step(text) for text in (plan or []) if clean_step(text)]
    if cleaned_plan:
        previous = {s["text"].strip().lower(): s["done"] for s in current}
        current = [
            {"text": text, "done": previous.get(text.strip().lower(), False)}
            for text in cleaned_plan
        ]

    for value in done or []:
        value = value.strip()
        if not value or not current:
            continue
        if value.lower() == "all":
            for step in current:
                step["done"] = True
            continue
        number = _STEP_NUMBER_RE.match(value)
        if number:
            index = int(number.group(1)) - 1
            if 0 <= index < len(current):
                current[index]["done"] = True
                continue
        target = value.lower()
        for step in current:
            text = step["text"].strip().lower()
            if target == text or target in text:
                step["done"] = True
                break

    return current
