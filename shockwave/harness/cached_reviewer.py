#!/usr/bin/env python3
"""Prong 2 — Between-Turns Cached Full-Prefix Reviewer Fork (Cal #20756, Terry #20832).

CONTENT-JUDGMENT-REVIEWED: only checks the exact protocol words (the critic's PASS, the mentor's PROGRESS / STUCK) and suppressed-tool/heading role-slip plumbing; never evaluates or scores LLM prose.

Fires strictly between worker turns (when Basalt slot_busy == False) with byte-identical
`system` + `tools` + `enable_thinking=True` + `messages` prefix so Basalt reuses 99.9%+
of the live KV cache (~5-6s added delay on 50K context, exact worker resumption parity).
Never dispatches any tool call emitted by the reviewer.
"""
from __future__ import annotations

import inspect
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Any


REVIEWER_TAIL_PROMPT = (
    "[TEAMMATE ADVISORY REVIEW — DO NOT CALL TOOLS, DO NOT CONTINUE THE WORK]\n"
    "For this one message you are not the worker. You are a teammate whose job is to give the worker "
    "high-signal feedback so their solution passes the hidden grader, which neither of you can see. "
    "Do not run commands, debug, write code, or copy worker headings (e.g. '## Competing Strategies'). "
    "The worker decides what to act on.\n\n"
    "Audit ALL FIVE of the following against the conversation:\n"
    "1. **Test-suite / oracle provenance & metric fidelity:** Name any specific WRONG solution or shared assumption "
    "that would still pass every test the worker has run so far (shared misreading between code and self-built "
    "oracle/mocks). ALSO compare the worker's pass criterion word-for-word against the task instruction — flag "
    "whenever a universal or tail requirement ('all items', 'notifications arrive within 5s', 'under load') has "
    "been silently weakened to a proxy (e.g., 'first notification < 5s', 'average', 'single case').\n"
    "2. **Untested spec regimes:** Name any valid input regime, size, boundary, or degenerate case allowed by "
    "the task specification that tests never reached and where the code is likely to fail. If the task states no "
    "input size, do not invent one: a failure at a size nobody asked for is no finding.\n"
    "3. **Omissions from spec / standard:** Name any required component, formula step, or hard limit from "
    "the task specification (or cited standard) absent from the code or plan. Follow the truth hierarchy: "
    "(1) executable/empirical ground truth, (2) explicit prose spec & universal math/domain definitions, "
    "(3) illustrative prompt examples (binding for disambiguating custom conventions, but NEVER distort #1/#2 "
    "or add hacks to satisfy an obvious arithmetic or syntax typo in an example — flag the conflict clearly). "
    "An example is a typo only if no plain reading of the task makes it right; a reading that needs a special case for that one example does not count.\n"
    "4. **Progress & scope discipline:** Flag if the worker is spinning its wheels — e.g., debugging its own "
    "overbuilt test harness, chasing a self-invented constraint not in the spec, or adding speculative "
    "side-quests when all core spec requirements already pass.\n"
    "5. **Justification:** The worker must justify a method for you before testing it. Take the reason it gives for its current method and try to "
    "break it: name the step with no argument, or a small input where the method fails. If it gives no reason, say so. Skip this for plain building.\n\n"
    "If all concrete spec requirements are verified by independent tests and no high-likelihood zero-score "
    "gap remains, reply with the single word PASS and nothing else.\n"
    "Never invent speculative side-quests or extra harnesses when core requirements already pass.\n\n"
    "Otherwise give only the findings you can back with a line of the task, a line of the worker's code or reasoning, or an output in this conversation, "
    "the most likely failure first. A missing or broken justification (point 5) counts. If you can back none, reply PASS. For each:\n"
    "- quote the worker's own observed boundary, scope, or number; if a prior review already flagged this "
    "with no new test, open with 'flagged 2x (or Nx) with no new test' plainly as fact;\n"
    "- state the zero-score failure mode explicitly;\n"
    "- give the cheapest orthogonal check (independent of self-built mocks) that would expose it.\n\n"
    "Be specific to this conversation; no generic advice. Never issue commands or forbid actions — present "
    "facts and let the worker decide. Keep under 200 words. Do not praise."
)

# On our own jobs (`may_ask=True`) there is no hidden grader or exam score; swap only those false contest phrases and keep every audit point intact.
_OWN_JOB_CRITIC_SWAPS = (
    ("so their solution passes the hidden grader, which neither of you can see.",
     "so their solution satisfies every requirement of the job."),
    ("no high-likelihood zero-score gap remains",
     "no concrete failure or omission remains"),
    ("state the zero-score failure mode explicitly;",
     "state the concrete failure mode explicitly;"),
)


def _reviewer_tail(own_job: bool) -> str:
    tail = REVIEWER_TAIL_PROMPT
    if own_job:
        for old, new in _OWN_JOB_CRITIC_SWAPS:
            assert old in tail, old
            tail = tail.replace(old, new)
    return tail

# The mentor judges progress and, when the worker is stuck, gives a new approach (Ted 2026-12-24; spec section 1, "The mentor stops a run that is
# spinning"). The caller counts the verdicts. The verdict and the idea are separate jobs: while only STUCK could carry an idea, the mentor wrote
# "STUCK - but the very last probe cracked it" and would have ended a run six minutes before it was solved (replays of 12-24).
MENTOR_TAIL_PROMPT = (
    "[MENTOR — DO NOT CALL TOOLS, DO NOT CONTINUE THE WORK]\n"
    "For this one message you are not the worker. You are their mentor. You have two separate jobs.\n"
    "1. {judge}\n"
    "2. Give them an idea if you have a good one. You may do that with either word; with STUCK you must, and it must differ in kind from "
    "everything tried or suggested so far. Say why it should be right and how to test it quickly. No extra test harnesses and no side-quests.\n"
    "Reply with one word first, PROGRESS or STUCK, then a colon and your idea in 80 words or fewer. If the work is going well or nearly done, "
    "reply with the word PROGRESS alone: no summary and no praise."
)
MENTOR_JUDGE = (
    "Judge the worker's last {turns} turns, not how far away the solution is.\n"
    "PROGRESS: they came closer to a method they can justify. They have an argument why it is right for every allowed input and are building, testing or "
    "repairing it; or they settled, with a reason, a step that argument needs; or the work is plain building and more of it works than before. "
    "Unsolved is not stuck, even if you know a better way.\n"
    "STUCK: they did not. They try one formula or variation after another without a reason why it should be right, even if one fits more cases than the "
    "last; they collect facts that lead to no method; the same kind of idea failed again; they go round in circles, or think at length without running "
    "anything; or they are settling for an answer their own tests show to be wrong."
)
MENTOR_JUDGE_LATE = (
    "This run has taken more than {minutes} minutes. Judge one thing: does the worker have a method it has justified for every allowed input, and is it "
    "building, testing or repairing that method?\n"
    "PROGRESS: yes. This includes plain building work that is moving.\n"
    "STUCK: no. The worker will then be told to hand over what it has."
)
MENTOR_SUGGESTED = "\nYou have already suggested the following. None of it counts as new:\n"


# The job text word for word as the last thing before the critic's question (Ted 2026-12-26 14:12: "why not make it work against the job text?"). Replies at saved moments, five each:
# the log of refused calls, a real fault named in 5 of 5 (without it 1 of 5); a right job, PASS in 5 of 5 (3 of 5). EXPERIMENTS.md, job_end.
CRITIC_JOB = """

THE JOB, word for word, from the person who gave it. It is the only yardstick. The worker's plan, tests and comments are its own reading of the job, and that reading can be wrong, even where it says "agreed" or "verified".
<<<
{job}
>>>
Check the job sentence by sentence against what the code actually does (in your thinking, not in the reply). Where the code breaks or leaves out a sentence of the job, that comes first in your reply: quote both. If every sentence matches what the code does and nothing else strikes you, reply with the single word PASS."""
PLAN_LEFT_OUT = "(The worker also wrote a plan of its own. It is left out here.)"
ENDED_BY_ENGINE = "I have thought about this long enough; time to give my answer."       # the engine writes this when it stops the thinking; finish_reason stays "stop"


def without_plan(messages: list[dict[str, Any]], plan: str) -> list[dict[str, Any]]:
    """The same conversation without the worker's plan, word for word; unchanged where the plan does not stand in it."""
    if not plan.strip():
        return list(messages)
    return [{**m, "content": m["content"].replace(plan.strip(), PLAN_LEFT_OUT)} if isinstance(m.get("content"), str) else m for m in messages]


@dataclass(frozen=True)
class ReviewerResult:
    triggered: bool
    reason: str
    passed: bool
    advisory_text: str
    prompt_tokens: int
    cached_tokens: int
    uncached_tokens: int
    completion_tokens: int
    wall_s: float
    tools_suppressed: int
    finish_reason: str = ""
    raw_content: str = ""
    role_slip: bool = False
    verdict: str = ""      # mentor only: "PROGRESS", "STUCK", or "" when the reply gives neither
    thinking_chars: int = 0      # length of the thinking before the reply; 0: it answered without any
    thinking_cut: bool = False   # the engine stopped the thinking: the reply is an answer under duress


# The word must stand alone: end of line or punctuation after it. "PROGRESS is not accurate" (Qwen4, 12-24) is no verdict.
_VERDICT_RE = re.compile(r"[\s*_#`]*(PROGRESS|STUCK)[*_`]*[ \t]*(?:[:.,;!—–-]+|\n|$)[\s*_`]*", re.I)


def mentor_verdict(text: str) -> tuple[str, str]:
    """(verdict, the rest of the reply). STUCK without an approach is no verdict: there would be nothing to try."""
    m = _VERDICT_RE.match(text)
    if not m:
        return "", text.strip()
    verdict, rest = m.group(1).upper(), text[m.end():].strip()
    return ("", "") if verdict == "STUCK" and not rest else (verdict, rest)


def _is_pass_only(text: str) -> bool:
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not raw_lines:
        return False
    norm_lines = [ln.upper().rstrip(".!:") for ln in raw_lines]
    return all(ln == "PASS" for ln in norm_lines)


def _is_role_slip(text: str, tools_suppressed: int) -> bool:
    stripped = text.lstrip()
    if tools_suppressed > 0 and not stripped:
        return True
    low = stripped.lower()
    if stripped.startswith("## Competing Strategies"):
        return True
    # Structural role-slip only (no prose phrase checks per Pons #21234).
    if low.startswith("<function_results>"):
        return True
    return False


def run_cached_reviewer(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    reason: str,
    temperature: float = 1.0,
    max_tokens: int = 16384,
    timeout_s: int = 180,
    chat_fn: Any = None,
    role: str = "critic",
    reasoning_effort: str | None = None,
    suggested: list[str] | None = None,
    since_turns: int = 0,
    reasoning_budget: int = 0,
    late_minutes: int = 0,
    notebook: str = "",
    job: str = "",
    own_job: bool = False,
) -> ReviewerResult:
    """Run one between-turns full-prefix reviewer call without mutating `messages` or dispatching tools.

    Passing `chat_fn` (e.g. `agent_mod._stream_chat`) guarantees a 100% byte-identical
    router route, headers, tools, and chat-template prefix for 99.9%+ Basalt KV reuse.
    """
    judge = MENTOR_JUDGE_LATE.replace("{minutes}", str(late_minutes)) if late_minutes else MENTOR_JUDGE.replace("{turns}", str(since_turns or "few"))
    tail = MENTOR_TAIL_PROMPT.replace("{judge}", judge) if role == "mentor" else _reviewer_tail(own_job)
    if role == "mentor" and suggested:
        tail += MENTOR_SUGGESTED + "\n".join(f"{i}. {t}" for i, t in enumerate(suggested, 1))
    if notebook:
        tail += "\n\nThe worker's notebook, as it stands now:\n" + notebook
    if role == "critic" and job.strip():
        tail += CRITIC_JOB.replace("{job}", job.strip())
    fork_msgs = list(messages) + [{"role": "user", "content": tail}]
    t0 = time.monotonic()
    if chat_fn is not None:
        _c_sig = inspect.signature(chat_fn).parameters
        _r_kw: dict[str, Any] = {}
        if reasoning_effort and "reasoning_effort" in _c_sig:
            _r_kw["reasoning_effort"] = reasoning_effort
        if "temperature" in _c_sig:
            _r_kw["temperature"] = temperature
        if reasoning_budget and "reasoning_budget_tokens" in _c_sig:
            _r_kw["reasoning_budget_tokens"] = reasoning_budget
        res = chat_fn(
            base_url,
            model,
            fork_msgs,
            tools,
            "auto",
            max_tokens,
            timeout=float(timeout_s),
            **_r_kw,
        )
        wall_s = round(time.monotonic() - t0, 3)
        text = (res.get("content") or "").strip()
        thinking = str(res.get("reasoning_content") or "").strip()
        finish_reason = str(res.get("finish_reason") or "")
        tools_suppressed = len(res.get("tool_calls") or [])
        usage = res.get("usage") or {}
    else:
        payload = {
            "model": model,
            "messages": fork_msgs,
            "tools": tools,          # MUST stay byte-identical to worker to preserve Basalt KV prefix!
            "tool_choice": "auto",
            "task_hint": "coding",
            "verify_gate": "off",
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        wall_s = round(time.monotonic() - t0, 3)
        choice = data["choices"][0]
        msg = choice["message"]
        text = (msg.get("content") or "").strip()
        thinking = str(msg.get("reasoning_content") or "").strip()
        finish_reason = str(choice.get("finish_reason") or "")
        tools_suppressed = len(msg.get("tool_calls") or [])
        usage = data.get("usage") or {}

    pt = int(usage.get("prompt_tokens") or 0)
    ct = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    ot = int(usage.get("completion_tokens") or 0)
    clean_text = text.strip()
    # The critic may reply PASS (silent) when the core requirements are verified; the mentor opens with its verdict. Obvious worker
    # role-slips are suppressed. An empty or role-slipped reply is neither a PASS nor a verdict.
    # A critic that calls a tool goes on with the coder's work, also when there is text beside the call (arc194_e, 12-24, calls 62 and 77): the caller asks again.
    role_slip = _is_role_slip(clean_text, tools_suppressed) or (role == "critic" and tools_suppressed > 0)
    verdict, advisory = "", "" if role_slip else clean_text
    if role == "mentor":
        if not role_slip:
            verdict, advisory = mentor_verdict(clean_text)
        passed = verdict == "PROGRESS" and not advisory
    else:
        passed = (not role_slip) and _is_pass_only(clean_text)
        if passed:
            advisory = ""

    return ReviewerResult(
        triggered=True,
        reason=reason,
        passed=passed,
        advisory_text=advisory,
        prompt_tokens=pt,
        cached_tokens=ct,
        uncached_tokens=max(0, pt - ct),
        completion_tokens=ot,
        wall_s=wall_s,
        tools_suppressed=tools_suppressed,
        finish_reason=finish_reason,
        raw_content=text,
        role_slip=role_slip,
        verdict=verdict,
        thinking_chars=len(thinking),
        thinking_cut=thinking.endswith(ENDED_BY_ENGINE) or finish_reason == "length",
    )
