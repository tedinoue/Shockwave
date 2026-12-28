"""The coder may ask the person who gave the job, and a finished job goes on with their next message (Ted 2026-12-26 17:19, 17:21; agreed with Pons and Cal, #22059, #22061).

A question is data, not prose: the sentence of the job, one concrete case, what each reading gives, and which one is built. Code checks that it is one. Off unless the caller says that
somebody can answer (`may_ask`): in a benchmark nobody can."""
from __future__ import annotations

import json
import re
from typing import Any

ASK_CALLER_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ask_caller",
        "description": (
            "Ask the person who gave you this job what a sentence of it means. Use it when the sentence can be read two ways, the two ways give different results in a concrete case, and "
            "neither the job nor the project's own files settle it. The plan does not: it was written from the same sentence. Do not settle it yourself by arguing for one reading. "
            "Then go on with the reading you find more likely; they read your question together with your work and can have it changed. Not for anything you can find out by looking or testing."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sentence": {"type": "string", "description": "The sentence of the job, copied word for word."},
                "case": {"type": "string", "description": "One concrete situation in which the readings give different results."},
                "readings": {
                    "type": "array",
                    "description": "The ways it can be read.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "reading": {"type": "string", "description": "What the sentence would mean."},
                            "gives": {"type": "string", "description": "What happens in that case then."},
                        },
                        "required": ["reading", "gives"],
                    },
                },
                "built": {"type": "string", "description": "The reading you go on with, and why it seems more likely. Leave it empty if you stop."},
                "stop": {"type": "boolean", "description": "true only if no useful work is possible before the answer. The work then ends here. Default false."},
            },
            "required": ["sentence", "case", "readings"],
        },
    },
}
# The coder's rules where somebody can answer (Ted 2026-12-26 17:35: "Did you all change the prompt for the coder so they know they can stop and ask questions?"). Without them the tool alone was
# not used, and the first rule made the coder defend its own reading. Words: Terry #22069, Cal #22072.
# The sentence about the plan: ten tries with the same remark naming both readings, none asked; the coder let the "agreed" TEST_SPEC decide (12-26 18:06; Cal #22082).
WARNINGS = "- Resolve every critic warning before you finish: fix it, or show the output of a test proving it does not apply. If you can do neither, hand over as UNRESOLVED and say why."
WARNINGS_ASK = ("- Resolve every critic warning before you finish: fix it, or show the output of a test proving it does not apply. If the warning is about two readings of a sentence in the job, "
                "a test of your own reading proves nothing: ask with `ask_caller`. If you can do none of these, hand over as UNRESOLVED and say why.")
ASK_RULE = ("- You are working with the person who gave you this job, and they can answer. When a sentence of the job can be read two ways that give different results, and neither the job nor "
            "the project's own files settle it, call `ask_caller` before you build on one of them. The plan (`PROJECT_SPEC.md`, `TEST_SPEC.md`) does not settle what a sentence of the job means, "
            "however it is worded: it was written from the same sentence, and nobody asked. Then go on with the more likely reading; your question reaches them together with your work. "
            "Stop for the answer only when no useful work is possible without it.")
PLAN_SETTLES_NOTHING = " The plan (`PROJECT_SPEC.md`, `TEST_SPEC.md`) does not settle what a sentence of the job means, however it is worded: it was written from the same sentence, and nobody asked."
assert PLAN_SETTLES_NOTHING in ASK_RULE
ASK_RULE_NO_PLAN = ASK_RULE.replace(PLAN_SETTLES_NOTHING, "")
ASK_TOOL_PLAN_SENTENCE = " The plan does not: it was written from the same sentence."
assert ASK_TOOL_PLAN_SENTENCE in ASK_CALLER_TOOL["function"]["description"]


def ask_tool(has_plan: bool = True) -> dict[str, Any]:
    """The `ask_caller` tool schema, omitting the plan sentence when no plan exists (fast lane)."""
    if has_plan:
        return ASK_CALLER_TOOL
    fn = ASK_CALLER_TOOL["function"]
    return {**ASK_CALLER_TOOL, "function": {**fn, "description": fn["description"].replace(ASK_TOOL_PLAN_SENTENCE, "")}}
# The plan's stamp. It was written by a model from the job text, and "agreed" is said by the same model in other roles. In 605a the coder saw both readings and let the "agreed, independent,
# binding" TEST_SPEC decide, also against the sentence above (asks2, 12-26 18:22: 3 of 5). Words: Terry #22085, Cal #22086. The strict metrics keep their protection.
STAMPS = (
    ("(agreed `PROJECT_SPEC.md` + independent `TEST_SPEC.md`)", "(`PROJECT_SPEC.md` + `TEST_SPEC.md`)"),
    ("against the agreed `PROJECT_SPEC.md`", "against `PROJECT_SPEC.md`"),
    ("outside the agreed contract", "outside the contract"),
    ("(AGREED BY WORKER, PARTNER & CRITIC |", "(working plan, not confirmed by the caller |"),
    ("### AGREED PROJECT_SPEC.md", "### PROJECT_SPEC.md"),
    ("### AGREED TEST_SPEC.md", "### TEST_SPEC.md"),
    ("Your agreed `PROJECT_SPEC.md`", "Your `PROJECT_SPEC.md`"),
    ("independent `TEST_SPEC.md`", "`TEST_SPEC.md`"),
)
# "asked the caller; he signed off" stood in a hand-over although nobody had answered (Ted's refresh job, 12-26 19:52). Words: Terry #22110, Cal #22111.
NOTED = ("Noted. Nobody has answered yet: the person who gave the job reads this question together with your finished work. Go on with the reading you named. "
         "In your hand-over say which reading you built and that the question is still open.")
STOPPED = "Noted. The work ends here and goes on with their answer."


def without_stamps(text: str) -> str:
    for old, new in STAMPS:
        text = text.replace(old, new)
    return text


def tell_the_coder(messages: list[dict[str, Any]], *, has_plan: bool = True, has_test_spec: bool = True) -> None:
    """The rules above into the conversation, in place: a new job in any lane, and an old one that goes on and still carries the old words."""
    for m in messages:
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            m["content"] = m["content"].replace(WARNINGS, WARNINGS_ASK)
    first = next((m for m in messages if m.get("role") == "user" and isinstance(m.get("content"), str)), None)
    for m in (messages[0] if messages and messages[0].get("role") == "system" else None, first):
        if m is not None and isinstance(m.get("content"), str):
            m["content"] = without_stamps(m["content"])
    rule = ASK_RULE if has_plan else ASK_RULE_NO_PLAN
    if has_plan and not has_test_spec:
        rule = rule.replace("(`PROJECT_SPEC.md`, `TEST_SPEC.md`)", "(`PROJECT_SPEC.md`)")
    if first is not None and ASK_RULE not in first["content"] and ASK_RULE_NO_PLAN not in first["content"] and rule not in first["content"]:
        first["content"] = first["content"].rstrip() + "\n\n" + rule


def _words(text: Any) -> str:
    """The words alone, each between two blanks: a quote may differ from the job in line breaks, punctuation, quotation marks and markdown, not in a word."""
    return " " + " ".join(re.findall(r"[^\W_]+", str(text or "").lower())) + " "


def _result(text: str) -> str:
    """For comparing what two readings give: signs count (">= 5" is not "<= 5"), blanks, capitals and a full stop at the end do not."""
    return " ".join(text.lower().split()).rstrip(". ")


def read_question(args: dict[str, Any], job: str) -> tuple[dict[str, Any] | None, str]:
    """(the question, "") or (None, what is missing, for the coder)."""
    sentence, case, built = (str(args.get(k) or "").strip() for k in ("sentence", "case", "built"))
    given = args.get("readings")
    if isinstance(given, str):                  # the list as a text: some models write it that way
        try:
            given = json.loads(given)
        except ValueError:
            given = None
    readings = [{"reading": str(r.get("reading") or "").strip(), "gives": str(r.get("gives") or "").strip()} for r in (given if isinstance(given, list) else []) if isinstance(r, dict)]
    readings = [r for r in readings if r["reading"] and r["gives"]]
    words, places = _words(sentence), len(re.findall(f"(?={re.escape(_words(sentence))})", _words(job)))
    if not words.strip() or not places:
        return None, "ERROR: `sentence` must be copied word for word from the job; these words do not stand in it."
    if places > 1:          # one word, or a name: it does not say which sentence is meant (Cal #22068; without a least length, which would need a reason)
        return None, "ERROR: these words stand in several places of the job; copy the whole sentence you ask about, and if it stands there twice, the words before or after it as well."
    if not case:
        return None, "ERROR: `case` is missing: one concrete situation in which the readings differ."
    if len({_result(r["gives"]) for r in readings}) < 2:
        return None, "ERROR: a question needs two readings that give different results in that case. If they give the same, there is nothing to ask."
    if not built and args.get("stop") is not True:
        return None, "ERROR: `built` is missing: the reading you go on with."
    return {"sentence": sentence, "case": case, "readings": readings, "built": built, "stopped": args.get("stop") is True, "by": "coder"}, ""
