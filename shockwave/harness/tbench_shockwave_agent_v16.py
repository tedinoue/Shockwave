#!/usr/bin/env python3
"""tbench_shockwave_agent_v16.py — Human-Team Coding Agent (Shockwave v16, 2026-12-21).

CONTENT-JUDGMENT-REVIEWED: only checks protocol verdict sentinels (`AGREED`, `SPIKES_*`, `PASS`), role-slip plumbing, and 2 MB degenerate-log transport caps; never parses/scores LLM prose.

Implements the domain-general team architecture:
  - Stage 0:   Blind Worker `PROJECT_SPEC.md` + blind Partner `TEST_SPEC.md` (with Source & Assumption
               Ledger: `[VERIFIED]` / `[DERIVED]` / `[ASSUMED — UNVERIFIED]`) -> sequential Round 2+
               revisions -> Cold Critic 6-lens alignment -> explicit Final Wrap-Up Round (`max_rounds=4`).
  - Stage 0.5: Timeboxed Riskiest-Premise Spikes (`max_turns=6`, probes in `/tmp/spikes/`) converting
               `[ASSUMED]` dependencies to verified measurements in `SETTLED_FACTS.md`.
  - Stage 1:   Bounded execution loop with pinned Phase 0 Contract + append-only Settled-Facts Ledger
               preserved verbatim across `200K` relays, warm Critic/Mentor tactical coaching, per-event
               multi-root checkpoints (`/app`, `/task`, `/workspace`), and bounded Partner (`c <= 2`).

There is no final check by a model. The cold sign-off was removed on 2026-12-24: do not add one, or anything like it, unless
its value is definitively proven.
"""
from __future__ import annotations

import copy
import asyncio
import base64
import inspect
import json
import mimetypes
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ImportError:  # Mac-side unit tests without harbor installed
    class BaseAgent:  # type: ignore[no-redef]
        def __init__(self, logs_dir: Path, model_name: str | None = None, **kwargs: Any) -> None:
            self.logs_dir = logs_dir
            self.model_name = model_name

    BaseEnvironment = Any  # type: ignore[misc,assignment]
    AgentContext = Any  # type: ignore[misc,assignment]

import cached_reviewer as _crev
import caller_questions as _ask
import model_settings as _ms
import notebook as _nb
import notebook_critic as _nc
import partner_runner as _pr
import phase0_spec_gate as _p0
import task_triage as _tt
from epoch_compactor import (
    RELAY_NOTEBOOK_PROMPT as _RELAY_NOTEBOOK_PROMPT,
    RelayCompactionConfig as _RelayCompactionConfig,
    apply_relay_compaction as _apply_relay_compaction,
    estimate_tokens as _estimate_tokens,
    should_relay as _should_relay,
)

DEFAULT_BASE_URL = os.environ.get("SHOCKWAVE_URL") or os.environ.get("SPARK_SHOCKWAVE_URL", "http://127.0.0.1:8001")
DEFAULT_MODEL = "qwen4-35b-a3b-auto"
DEGENERATE_LOG_CAP = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024
VERSION = "0.22.0"
# The mentor stops a run that is spinning (2026-12-24). It gives the verdict, this file counts.
MENTOR_TRIES = 2          # new approaches in a row that may fail
NOTES_THINKING = 4096             # thinking tokens for the notes of a memory reset; without a limit the reply can be all thinking and no notes
WRAP_UP_TURNS = 10        # turns the coder still has once it is told to wrap up
WRAP_UP_WHY = {
    "stuck": f"[WRAP UP] {MENTOR_TRIES} new approaches in a row have not solved this.",
    "late": "[WRAP UP] This run has taken too long without a method you can justify.",
}
WRAP_UP_NOTE = (
    " Stop looking for another one. Save the best answer you have, run one "
    "quick check, and hand over now. If it is not right or not complete, say UNRESOLVED, name what fails, and say what you would try next. "
    "Turns left: "
)
# Binding rules (2026-12-24), each against a failure found in the runs of 12-23. The coder gets
# them outside the fast lane only: small jobs must not slow down. In the task message, because this model ignored the same words in the system prompt.
CODER_RULES = (
    '[WORKING RULES - THESE BIND ALL WORK ON THIS TASK, INCLUDING WHAT IS ALREADY WRITTEN]\n'
    '- ' + _p0.METHOD_RULE + ' Write the justification in your reply, where the critic reads it: why the method is right for every input the task allows.\n'
    "- The spec's requirements, including time targets, are binding. Later notes and advice do not override them. If you were given a plan (`PROJECT_SPEC.md`, "
    "`TEST_SPEC.md`): where it contradicts a sentence of the task, follow the task and say so. Where the task is silent or looser, the plan holds.\n"
    "- Does the task state how large the input can be, or how fast the solution must be? If it states a size but no time: finish within 5 seconds at that size, and time the final solution there, on the worst shapes you can think of. "
    "If it says nothing about size, speed or load: do not invent a size. Keep the simplest correct solution, run no tests of speed, recursion limits or huge inputs, and do not rewrite working code for them.\n"
    '- If choosing between alternative solutions, choose the most efficient one that satisfies the spec. Efficient means how its time grows with input size.\n'
    + _ask.WARNINGS + '\n'
    '- Do not limit the inputs, or any value inside your method, unless the spec allows it or you have tested past the limit.\n'
)
SENT_BACK = 3                     # so often the result of a check at the hand-over sends the coder back; then its hand-over stands
CHECKS_AT_ONCE = 2                # notebook items the critic checks at the same time, beside the coder
NOTEBOOK_QUIET_TURNS = 6          # turns without a new item or note, then one reminder (the next one only after something new was written)
# The notebook is for work in trouble: it starts after the mentor's first STUCK or after a memory reset, and in any case from this turn on, far beyond an ordinary task.
# On six ordinary exercises (2026-12-25) the coder kept it from the start, wrote 24 items, and the critic checked 16 of them for 27% of all tokens: not one check changed a solution.
# With 30 here it started in go/bowling just as the finished work was handed over: 155 seconds about how many tests a note had counted, and the solution stayed as it was.
NOTEBOOK_FROM = 60
NOTEBOOK_STARTS = (
    "[NOTEBOOK] This work has become long or hard, so keep your notebook from here on. Begin with what you know now and what is ruled out, each with its evidence.\n"
    + _nb.NOTEBOOK_RULE
)
NOTEBOOK_REMINDER = (
    "[NOTEBOOK] Nothing new in your notebook for {turns} turns. What do you know now that you did not know then, and what is ruled out? "
    "Write it down with the evidence, or go on if there is nothing."
)
EMPTY_HANDOVER_NOTE = (
    "Your last reply was empty: no answer and no tool call. If the work is not finished, continue with a tool call. "
    "If it is finished, summarize what you changed."
)
NO_CHANGE_NOTE = (
    "You ended the work, but no file under /app, /task or /workspace has changed since you started. If the work is not finished, "
    "continue now. If nothing there should change, say so and why."
)

V16_SYSTEM_PROMPT = (
    "You are the Lead Engineer executing STAGE 1 (Implementation) inside a Linux container.\n"
    "Your team has already completed Stage 0 (agreed `PROJECT_SPEC.md` + independent `TEST_SPEC.md`) "
    "and Stage 0.5 (empirical spikes in `SETTLED_FACTS.md`), both pinned in your initial context and "
    "saved at `/tmp/PROJECT_SPEC.md`, `/tmp/TEST_SPEC.md`, and `/tmp/settled_facts.md`.\n\n"
    "You have five tools:\n"
    "1. bash(command, timeout_sec): execute shell commands in the container.\n"
    "2. view_image(path, crop=None, zoom=1.0): visually inspect PNG/JPEG/WebP images.\n"
    "3. spawn_partner(role, goal, background=False, max_turns=10): delegate bounded independent testing "
    "(role='tester') or root-cause debugging (role='debugger') to a fresh-eyes partner (reads project dirs "
    "read-only, writes/runs only in `/tmp/partner_<id>/`, max 1 active, capped total spawns). Do NOT re-spawn "
    "a partner to re-verify a fact already settled in `/tmp/settled_facts.md`.\n"
    "4. wait_partner(partner_id=None): await an active background partner and collect its report.\n"
    "5. notebook(action, ...): for long work only; you will be told when to keep it.\n\n"
    "DISCIPLINE:\n"
    "- Implement cleanly against the agreed `PROJECT_SPEC.md`, honoring every verified measurement in "
    "`SETTLED_FACTS.md` and every strict metric in `TEST_SPEC.md` (never weaken a metric).\n"
    "- For files longer than ~150 lines, write in modular chunks (`cat >` then `cat >>`) so no tool call hits "
    "output-token truncation.\n"
    "- Do NOT invent speculative side-quests outside the agreed contract. Once your implementation passes "
    "your checks against `TEST_SPEC.md`, stop calling tools and summarize your changes. "
    "Nobody checks the work after you, so run every acceptance check in `TEST_SPEC.md` yourself first."
)

# Without spikes there is no file of settled facts. A coder that was told of one looked for it, noted that it is missing, and the critic checked that note (2026-12-25).
V16_SYSTEM_PROMPT_NO_SPIKES = V16_SYSTEM_PROMPT
for _old, _new in (
    ("Your team has already completed Stage 0 (agreed `PROJECT_SPEC.md` + independent `TEST_SPEC.md`) "
     "and Stage 0.5 (empirical spikes in `SETTLED_FACTS.md`), both pinned in your initial context and "
     "saved at `/tmp/PROJECT_SPEC.md`, `/tmp/TEST_SPEC.md`, and `/tmp/settled_facts.md`.",
     "Your team has already completed Stage 0 (agreed `PROJECT_SPEC.md` + independent `TEST_SPEC.md`), pinned in your initial context and "
     "saved at `/tmp/PROJECT_SPEC.md` and `/tmp/TEST_SPEC.md`."),
    (" Do NOT re-spawn a partner to re-verify a fact already settled in `/tmp/settled_facts.md`.", ""),
    ("honoring every verified measurement in `SETTLED_FACTS.md` and every strict metric in `TEST_SPEC.md`", "honoring every strict metric in `TEST_SPEC.md`"),
):
    assert _old in V16_SYSTEM_PROMPT_NO_SPIKES
    V16_SYSTEM_PROMPT_NO_SPIKES = V16_SYSTEM_PROMPT_NO_SPIKES.replace(_old, _new)

V16_FAST_SYSTEM_PROMPT = (
    "You are the Lead Engineer executing a FAST-TRACK implementation (`TIER_1_FAST`) inside a Linux container.\n"
    "This is a self-contained task — move briskly without over-engineering.\n\n"
    "You have five tools: `bash`, `view_image`, `spawn_partner`, `wait_partner`, `notebook` (for long work only; you will be told when to keep it).\n\n"
    "DISCIPLINE:\n"
    "- Before your first file edit, quickly verify the exact function/file signature, return type, core "
    "invariants, and top 4-6 tricky edge/boundary cases (empty/zero, negative, large/small scale, ties, "
    "non-unique answers, precision/overflow, immutability).\n"
    "- Follow the truth hierarchy: (1) executable/empirical ground truth, (2) the explicit prose specification "
    "and universal math/domain definitions, (3) illustrative prompt examples. Use examples to disambiguate custom "
    "conventions, but NEVER distort #1/#2 or invent bizarre hacks to satisfy an obvious arithmetic or syntax typo "
    "in an example — implement the mathematically/spec-correct behavior and note the example conflict clearly. "
    "Before you call an example a typo, look for a reading of the task that makes it right.\n"
    "- Keep the implementation simple, clean, and idiomatic — do NOT build elaborate unnecessary frameworks.\n"
    "- Run a thorough local test script covering normal + boundary cases, then STOP calling tools "
    "and summarize your solution. Nobody checks the work after you."
)

V16_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command inside the task container and return exit code, stdout, and stderr.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute via bash -lc."},
                    "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 120, max 120 unless long_timeout_reason is provided; max 300 with reason)."},
                    "long_timeout_reason": {"type": "string", "description": "Optional brief justification if a build/solve genuinely needs >120s (up to 300s)."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "view_image",
            "description": "Visually inspect an image file (PNG/JPEG/WebP) with optional crop=[x1,y1,x2,y2] and zoom.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to image file inside the container."},
                    "crop": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4},
                    "zoom": {"type": "number"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_partner",
            "description": (
                "Spawn a bounded fresh-eyes partner subtask (max 1 active, capped total spawns) reading project "
                "dirs (/app, /task, /workspace) read-only and writing/running only in /tmp/partner_<id>/."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "role": {"type": "string", "enum": ["tester", "debugger"]},
                    "goal": {"type": "string", "description": "Concrete brief naming exact files/contracts to test or diagnose."},
                    "background": {"type": "boolean"},
                    "max_turns": {"type": "integer", "description": "Turn budget (default 10, range 3..12)."},
                },
                "required": ["role", "goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_partner",
            "description": "Await an active background partner subtask and return its concise report.",
            "parameters": {
                "type": "object",
                "properties": {"partner_id": {"type": "string"}},
            },
        },
    },
    _nb.NOTEBOOK_TOOL,
]


async def _write_container_text(environment: Any, path: str, text: str) -> None:
    try:
        b64 = base64.b64encode((text or "").encode("utf-8")).decode("ascii")
        await environment.exec(f"printf %s {b64} | base64 -d > {path}", timeout_sec=20)
    except Exception:
        pass


async def _save_ckpt(
    environment: Any,
    logs_dir: Path,
    label: str,
    turn: int,
    model: str,
    instruction: str,
    messages: list[dict[str, Any]],
    advisory: str = "",
    notebook: list[dict[str, Any]] | None = None,
) -> None:
    """Save multi-root rollback checkpoint (messages JSON + /app /task /workspace /tmp<64MB tar)."""
    try:
        (logs_dir / f"messages_ckpt_t{turn:03d}_{label}.json").write_text(
            json.dumps(
                {
                    "turn": turn,
                    "role": label,
                    "model": model,
                    "instruction": instruction,
                    "advisory_text": advisory,
                    "notebook": notebook or [],
                    "messages": messages,
                }
            )
        )
        cmd = (
            "cd / && items=\"\"; for r in app task workspace; do [ -d \"$r\" ] && items=\"$items $r\"; done; "
            "for d in /tmp/*; do [ -e \"$d\" ] || continue; "
            "[ \"$d\" = /tmp/_evck.tar.gz ] && continue; "
            "sz=$(du -sm \"$d\" 2>/dev/null | cut -f1); [ \"${sz:-999}\" -lt 64 ] && items=\"$items ${d#/}\"; done; "
            "tar --exclude='.lake' --exclude='.git' --exclude='node_modules' --exclude='target' "
            "--exclude='__pycache__' --exclude='.venv' --exclude='venv' "
            "-czf /tmp/_evck.tar.gz $items 2>/dev/null; base64 /tmp/_evck.tar.gz | tr -d '\\n'; rm -f /tmp/_evck.tar.gz"
        )
        ex = await environment.exec(cmd, timeout_sec=120)
        out = (ex.stdout or "").strip()
        if out:
            (logs_dir / f"workspace_ckpt_t{turn:03d}_{label}.tar.gz").write_bytes(base64.b64decode(out))
    except Exception as exc:
        with (logs_dir / "ckpt_errors.log").open("a") as f:
            f.write(f"turn {turn} {label}: {exc}\n")


# Every file under the project folders with its size, caches left out. Prints nothing and fails when there is no project folder.
_FILE_LIST = (
    "d=''; for r in /app /task /workspace; do [ -d $r ] && d=\"$d $r\"; done; [ -n \"$d\" ] && "
    "find $d \\( -name .git -o -name __pycache__ -o -name .pytest_cache -o -name node_modules \\) -prune -o ! -type d"
)


async def _mark_start(environment: Any) -> None:
    """Leave a list of the project's files and a time stamp in the container, so a hand-over that changed nothing can be seen."""
    try:
        await environment.exec(
            f"rm -f /tmp/.shockwave_start; {{ {_FILE_LIST} -printf '%p %s\\n'; }} > /tmp/.shockwave_files && sort -o /tmp/.shockwave_files "
            "/tmp/.shockwave_files && touch /tmp/.shockwave_start && sleep 0.02", timeout_sec=60)
    except Exception:
        pass            # no stamp: _nothing_changed() then answers False


async def _nothing_changed(environment: Any) -> bool:
    """True only when the check ran and every file is there as before: none new, gone, of another size or written since. Folders are
    not compared, because running Python adds a cache folder. Any doubt counts as a change."""
    cmd = (
        "[ -e /tmp/.shockwave_start ] || exit 0; "
        f"{{ {_FILE_LIST} -printf '%p %s\\n'; }} > /tmp/.shockwave_files_now && sort /tmp/.shockwave_files_now | cmp -s - /tmp/.shockwave_files && "
        f"{{ {_FILE_LIST} -newer /tmp/.shockwave_start -print; }} > /tmp/.shockwave_newer && [ ! -s /tmp/.shockwave_newer ] && echo NOTHING_CHANGED"
    )
    try:
        ex = await environment.exec(cmd, timeout_sec=60)
    except Exception:
        return False
    return ex.return_code == 0 and (ex.stdout or "").split() == ["NOTHING_CHANGED"]


def _annotate_truncated_heredoc(combined: str, ans_tokens: int) -> str:
    low = combined.lower()
    if "delimited by end-of-file" in low or (ans_tokens >= 3400 and ("here-document" in low or "unexpected eof" in low)):
        return (
            combined
            + "\n\n[HARNESS WARNING] Your previous bash write was TRUNCATED before its closing delimiter. "
            "Split writes into smaller modular chunks (~100-120 lines per cat > / cat >> call)."
        )
    return combined


def _default_should_invoke_critic(
    turn: int,
    sb_steps: list[dict[str, Any]],
    recent_turns: list[dict[str, Any]],
    *,
    last_review_step: int,
) -> tuple[bool, str, str]:
    """Use `second_brain_gate` when present; return (fire, reason, gate_error) without swallowing exceptions."""
    try:
        import second_brain_gate as _sbg

        fire, reason = _sbg.should_invoke_reviewer(turn, sb_steps, recent_turns, last_review_step=last_review_step)
        return fire, reason, ""
    except Exception as exc:
        err = f"second_brain_gate_error: {type(exc).__name__}: {exc}"
        if turn >= 6 and (turn - last_review_step) >= 10:
            return True, f"periodic_check:step={turn}", err
        if len(sb_steps) >= 2 and (turn - last_review_step) >= 4:
            if sb_steps[-1].get("out_tok", 0) >= 20000 and sb_steps[-2].get("out_tok", 0) >= 20000:
                return True, f"high_effort_stall:step={turn}", err
        return False, "", err


def _minutes_since(t0: float) -> float:
    return (time.monotonic() - t0) / 60


# When the caller has a test of its own (hand_over_test). Until 0.22.0 the coder was told "nobody checks the work after you" there as well, and spent 43% of all tokens between a
# finished draft and the first real test, nearly half of them for nothing (Polyglot, 2026-12-25; the goal: as few tokens as a correct answer needs).
CALLER_TESTS = (
    "The caller runs the real tests when you hand over. If one fails, you get its output and go on. So leave the testing to them: beyond tests that the task itself asks for, write no tests, checkers or second implementations. "
    "See that the solution builds and gives what the task's own examples say. Then read the task once more, sentence by sentence, against your code, correct what differs, and hand over with a short sentence."
)
# Where the plan stands in the coder's first message: the agreed contract or the project plan alone, each followed by the start of the work or by the word about the caller's tests.
# Read from the message and not kept in a variable, so that a run taken up from saved messages knows it too. A memory reset keeps the first message, and with it the plan.
_PLAN_RE = re.compile(r"## (?:PHASE 0 CONTRACT|THE PLAN)\b.*?(?=\n\n---\n(?:STAGE 1 EXECUTION BEGINS NOW|Look at the workspace files))", re.S)


def _plan_in(messages: list[dict[str, Any]]) -> str:
    for m in messages:
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            hit = _PLAN_RE.search(m["content"])
            if hit:
                return hit.group(0)
    return ""


CALLER_DIRECTIVE = "\n\n---\nLook at the workspace files, work out what the task asks for, write the solution, and hand it over. " + CALLER_TESTS


# With every failed test. Without it the coder puzzled over what the tests might contain: rust/book-store read a list of books as counts per title, and one reply took 17,229 tokens.
# The same moment, changes applied and tested: 2 of 3 replies repair it at 4,235 tokens on average, before 0 of 3 at 10,809 (2026-12-26).
AFTER_A_FAILED_TEST = (
    "Read the failures for a pattern first. "
    "When most results are empty, or wrong in a way your program would never produce for the inputs you have in mind, the method is not the suspect: the tests hand the input over in a form other than the one you read. "
    "Do not work out by hand what the tests contain. "
    "Change how the input is read to the next likely form, keep accepting the forms that cannot be confused with it, and hand over: the next test run says at once whether that was it."
)
OWN_CHECKS = 4                # steps after the first change to the files, without a hand-over: then one reminder that the caller's tests wait. In 7 of 13 cases the coder handed over within two steps.
TESTS_ARE_WAITING = (
    "[THE REAL TESTS ARE WAITING] Your solution has been written for a while, and you are still busy with checks of your own. If parts of the task are still missing, go on with them. "
    "Otherwise hand over now, as it is: the real test run takes moments and tells you more than another check of yours."
)
HARD_AFTER = 2                # so many failed tests of the caller, and the work is no small job any more: the coder rules bind
TOOLS_WITHOUT_NOTEBOOK = [t for t in V16_TOOLS if t["function"]["name"] != "notebook"]        # on offer, it was used unasked, and each note led to another long thought


FAST_CLOSING = "Run a thorough local test script covering normal + boundary cases, then STOP calling tools and summarize your solution. Nobody checks the work after you."
PLAN_CLOSING = ("Once your implementation passes your checks against `TEST_SPEC.md`, stop calling tools and summarize your changes. "
                "Nobody checks the work after you, so run every acceptance check in `TEST_SPEC.md` yourself first.")


def for_a_caller_with_tests(prompt: str) -> str:
    """The same system prompt, its closing instruction replaced and the notebook left out. One from a job that goes on (go_on) has the new words already."""
    if CALLER_TESTS in prompt:
        return prompt
    prompt = prompt.replace("You have five tools: `bash`, `view_image`, `spawn_partner`, `wait_partner`, `notebook` (for long work only; you will be told when to keep it).",
                            "You have four tools: `bash`, `view_image`, `spawn_partner`, `wait_partner`.")
    prompt = prompt.replace("You have five tools:\n", "You have four tools:\n").replace("\n5. notebook(action, ...): for long work only; you will be told when to keep it.", "")
    for old in (FAST_CLOSING, PLAN_CLOSING):
        if old in prompt:
            return prompt.replace(old, CALLER_TESTS)
    raise ValueError("the closing instruction of this system prompt is not known")


def without_the_callers_tests(text: str) -> str:
    """The way back, for a job that goes on and whose next piece of work nobody tests: the system prompt it had without them; in any other text the usual closing instruction."""
    if CALLER_TESTS not in text:
        return text
    for system in (V16_FAST_SYSTEM_PROMPT, V16_SYSTEM_PROMPT, V16_SYSTEM_PROMPT_NO_SPIKES):
        for before in (system, _ask.without_stamps(system)):
            if text == for_a_caller_with_tests(before):
                return before
    return text.replace(CALLER_TESTS, FAST_CLOSING)


async def run_v16_pipeline(
    *,
    instruction: str,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path,
    max_turns: int = 500,
    auto_scale: bool = False,
    force_tier: str = "",
    triage_override: _tt.TriageResult | None = None,
    run_phase0: bool = True,
    run_spikes: bool = True,
    phase0_compact: bool = False,
    phase0_max_rounds: int = 4,
    phase0_max_recon: int = 5,
    phase0_max_revise: int = 3,
    phase0_max_tokens: int = 16384,
    spike_max_turns: int = 6,
    fast_fail_infeasible: bool = False,
    relay_trigger_tokens: int = 200_000,
    model_profile: _ms.ModelProfile | None = None,
    max_context_tokens: int | None = None,
    hand_over_test: Callable[[], Any] | None = None,
    go_on: dict[str, Any] | None = None,
    may_ask: bool = False,
) -> dict[str, Any]:
    """Core testable pipeline with automatic 3-tier scaling + dynamic upward escalation.

    hand_over_test (0.22.0): the caller's own test, awaited each time the coder hands over and every check of ours is done. "" = accept the
    work; any other text goes to the coder, who goes on. The caller decides how often it still asks.

    go_on: an earlier job goes on with the caller's next message: {"messages": its conversation, "message": the new words, "tier": as its result said, "notebook": its items}. No triage and
    no plan; `instruction` is the job and everything said since. may_ask: somebody can answer, so the coder gets the tool `ask_caller`; the result then has "questions"."""
    run_t0 = time.monotonic()
    logs_dir.mkdir(parents=True, exist_ok=True)
    trace_path = logs_dir / "shockwave_trace.json"

    total_in = 0
    total_cache = 0
    total_out = 0
    triage_res: _tt.TriageResult | None = None
    active_tier = "TIER_3_DEEP"
    initial_tier = "TIER_3_DEEP"
    periodic_watchers = True
    escalate_turn_threshold = 0
    spikes_conditional = False
    escalation_events: list[dict[str, Any]] = []
    phase0_res: _p0.Phase0Result | None = None
    spike_res: _p0.Stage0_5SpikeResult | None = None
    pinned_ledger_entries: list[str] = []
    relay_events: list[dict[str, Any]] = []
    sb_events: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []

    active_profile = model_profile if model_profile is not None else _ms.resolve_model_profile("")
    live_max_ctx = (
        int(max_context_tokens)
        if (max_context_tokens is not None and int(max_context_tokens) > 0)
        else _ms.detect_max_context(base_url)
    )
    eff_relay_trigger = int(relay_trigger_tokens)
    if live_max_ctx and live_max_ctx > 0:
        eff_relay_trigger = min(eff_relay_trigger, max(32_768, int(live_max_ctx * 0.75)))

    def _flush_trace(extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "version": VERSION,
            "model": model,
            "model_settings": active_profile.to_record(),
            "max_context_tokens": live_max_ctx,
            "effective_relay_trigger": eff_relay_trigger,
            "base_url": base_url,
            "initial_tier": initial_tier,
            "active_tier": active_tier,
            "turns": len(trace),
            "total_in": total_in,
            "total_cache": total_cache,
            "total_out": total_out,
            "triage": (
                {
                    "tier": triage_res.tier,
                    "needs_spikes": triage_res.needs_spikes,
                    "needs_provenance_audit": triage_res.needs_provenance_audit,
                    "reason": triage_res.reason,
                    "wall_s": triage_res.wall_s,
                    "parse_fallback": triage_res.parse_fallback,
                }
                if triage_res is not None
                else None
            ),
            "escalations": escalation_events,
            "phase0": (
                {
                    "agreed": phase0_res.agreed,
                    "rounds_used": phase0_res.rounds_used,
                    "wall_s": phase0_res.wall_s,
                    "workspace_clean": phase0_res.workspace_clean,
                }
                if phase0_res is not None
                else None
            ),
            "stage0_5": (
                {
                    "verdict": spike_res.verdict,
                    "wall_s": spike_res.stats.wall_s,
                    "turns_used": spike_res.stats.turns_used,
                    "workspace_clean": spike_res.workspace_clean,
                }
                if spike_res is not None
                else None
            ),
            "relay_events": relay_events,
            "steps": trace,
        }
        if extra:
            payload.update(extra)
        trace_path.write_text(json.dumps(payload, indent=2))

    # --- STEP 0: Automatic 3-Tier Complexity Triage (zero caller knobs) ---
    resume_tar = os.environ.get("SHOCKWAVE_RESUME_TAR", "").strip()
    resume_msgs = os.environ.get("SHOCKWAVE_RESUME_MSGS", "").strip()
    resume_excludes = [x.strip() for x in os.environ.get("SHOCKWAVE_RESUME_EXCLUDES", "").split(",") if x.strip()]

    resuming = bool(resume_msgs or go_on)
    questions: list[dict[str, Any]] = []
    if go_on and str(go_on.get("tier") or "").upper() in _tt.VALID_TIERS:
        active_tier = initial_tier = str(go_on["tier"]).upper()

    if not resuming and (triage_override is not None or auto_scale or force_tier.strip()):
        ft = force_tier.strip().upper()
        if triage_override is not None:
            triage_res = triage_override
        elif ft in _tt.VALID_TIERS:
            triage_res = _tt.TriageResult(
                tier=ft,
                needs_spikes=(ft == "TIER_3_DEEP"),
                needs_provenance_audit=(ft != "TIER_1_FAST"),
                reason=f"forced:{ft}",
            )
        else:
            triage_res = await _tt.run_task_triage(
                instruction=instruction,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                logs_dir=logs_dir,
                model_profile=active_profile,
            )
            total_in += triage_res.total_in
            total_out += triage_res.total_out
            total_cache += triage_res.total_cache

        plan = _tt.tier_plan_for(triage_res.tier, needs_spikes=triage_res.needs_spikes, model_profile=active_profile)
        active_tier = plan.tier
        initial_tier = plan.tier
        run_phase0 = run_phase0 and plan.run_phase0
        phase0_compact = plan.phase0_compact
        phase0_max_rounds = plan.phase0_max_rounds
        phase0_max_recon = plan.phase0_max_recon
        phase0_max_revise = plan.phase0_max_revise
        phase0_max_tokens = plan.phase0_max_tokens
        run_spikes = run_spikes and (plan.run_spikes or plan.spikes_conditional)
        spikes_conditional = plan.spikes_conditional
        spike_max_turns = plan.spike_max_turns
        periodic_watchers = plan.periodic_watchers
        escalate_turn_threshold = plan.escalate_turn_threshold
        _flush_trace()

        # --- TIER_0_DIRECT: Non-coding pass-through (zero tools, zero Stage 0) ---
        if active_tier == "TIER_0_DIRECT":
            d_msgs = [{"role": "user", "content": instruction}]
            _d_sig = inspect.signature(chat_fn).parameters
            _d_stage = "multiple_choice" if _tt.is_bounded_mcq_prompt(instruction) else "other"
            _d_raw_kw = active_profile.request_kwargs("direct", _d_stage)
            _d_kw = {k: v for k, v in _d_raw_kw.items() if k in _d_sig}
            d_res = None
            d_err: Exception | None = None
            for attempt in range(3):
                try:
                    d_res = await asyncio.to_thread(
                        chat_fn,
                        base_url,
                        model,
                        d_msgs,
                        [],
                        "none",
                        65536,
                        **_d_kw,
                    )
                    break
                except Exception as exc:
                    d_err = exc
                    if attempt < 2:
                        await asyncio.sleep(2.0 * (attempt + 1))
            if d_res is None:
                raise RuntimeError(f"TIER_0_DIRECT LLM call failed after 3 attempts: {d_err}")
            d_usage = d_res.get("usage") or {}
            total_in += int(d_usage.get("prompt_tokens") or 0)
            total_out += int(d_usage.get("completion_tokens") or 0)
            total_cache += int((d_usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            direct_ans = (d_res.get("content") or "").strip()
            direct_rc = d_res.get("reasoning_content") or ""
            trace.append(
                {
                    "turn": 1,
                    "mode": "direct",
                    "finish_reason": d_res.get("finish_reason"),
                    "wall_s": d_res.get("wall_s"),
                    "usage": d_usage,
                    "content_preview": direct_ans[:400],
                    "reasoning_chars": len(direct_rc),
                }
            )
            (logs_dir / "direct_answer.md").write_text(direct_ans)
            if direct_rc:
                (logs_dir / "direct_reasoning.md").write_text(direct_rc)
            _flush_trace({"direct_answer_chars": len(direct_ans), "direct_reasoning_chars": len(direct_rc)})
            return {
                "total_in": total_in,
                "total_out": total_out,
                "total_cache": total_cache,
                "triage": triage_res,
                "initial_tier": initial_tier,
                "active_tier": active_tier,
                "escalations": [],
                "phase0": None,
                "spikes": None,
                "direct_answer": direct_ans,
                "final_content": direct_ans,
                "finished": bool(direct_ans) and d_res.get("finish_reason") == "stop",
                "stopped_reason": "empty_reply" if not direct_ans else ("" if d_res.get("finish_reason") == "stop" else "reply_cut_off"),
                "watchers_fired": 0,
                "watcher_errors": [],
                "stage_counts": {
                    "triage": {"ran": 1, "errors": 1 if (triage_res and triage_res.parse_fallback) else 0},
                    "direct": {"ran": 1, "errors": 0 if direct_ans else 1},
                },
                "turns": 1,
            }

    # --- STAGE 0: Blind Spec + Blind Test Spec + Cold Critic Alignment ---
    plan_only = hand_over_test is not None and phase0_compact       # the caller's tests exist: no second plan that guesses at them, and no probes for it. DEEP keeps both plans.
    if resume_tar:
        await environment.upload_file(resume_tar, "/tmp/_restore.tar.gz")
        excl_flags = " ".join(
            f"--exclude={p}" for p in (["tmp/supervisord.pid", "tmp/supervisord.log"] + resume_excludes)
        )
        rex = await environment.exec(
            f"tar {excl_flags} -xzf /tmp/_restore.tar.gz -C / && rm -f /tmp/_restore.tar.gz",
            timeout_sec=120,
        )
        if rex.return_code != 0:
            raise RuntimeError(f"Resume tar extract failed: {rex.stdout} {rex.stderr}")

    if not resuming and run_phase0:
        _cur_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        p0_effort = _cur_plan.phase0_effort or "low"
        p0_budget = _cur_plan.phase0_reasoning_budget or 8192
        phase0_res = await _p0.run_plan_only(
            instruction=instruction, environment=environment, base_url=base_url, model=model, chat_fn=chat_fn, logs_dir=logs_dir,
            max_recon_turns=phase0_max_recon, max_tokens=phase0_max_tokens, reasoning_effort=p0_effort, reasoning_budget_tokens=p0_budget,
        ) if plan_only else await _p0.run_phase0_spec_gate(
            instruction=instruction,
            environment=environment,
            base_url=base_url,
            model=model,
            chat_fn=chat_fn,
            logs_dir=logs_dir,
            max_rounds=phase0_max_rounds,
            max_recon_turns=phase0_max_recon,
            max_revise_turns=phase0_max_revise,
            max_tokens=phase0_max_tokens,
            compact=phase0_compact,
            reasoning_effort=p0_effort,
            reasoning_budget_tokens=p0_budget,
        )
        total_in += phase0_res.total_in
        total_out += phase0_res.total_out
        total_cache += phase0_res.total_cache
        await _write_container_text(environment, "/tmp/PROJECT_SPEC.md", phase0_res.project_spec)
        if not plan_only:
            await _write_container_text(environment, "/tmp/TEST_SPEC.md", phase0_res.test_spec)
        _flush_trace()

        # --- STAGE 0.5: Timeboxed Riskiest-Premise Spikes ---
        should_run_spikes = run_spikes and not plan_only
        if should_run_spikes and spikes_conditional:
            has_assumed = "[ASSUMED" in (phase0_res.project_spec or "").upper()
            should_run_spikes = bool(triage_res and triage_res.needs_spikes) or has_assumed
        if should_run_spikes and spike_max_turns > 0:
            spike_res = await _p0.run_stage0_5_spikes(
                instruction=instruction,
                phase0_result=phase0_res,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                logs_dir=logs_dir,
                max_turns=spike_max_turns,
                reasoning_effort=p0_effort,
                reasoning_budget_tokens=p0_budget,
            )
            total_in += spike_res.stats.total_in
            total_out += spike_res.stats.total_out
            total_cache += spike_res.stats.total_cache
            if spike_res.settled_facts.strip():
                pinned_ledger_entries.append(spike_res.settled_facts.strip())
            _flush_trace()
            if spike_res.verdict == "SPIKES_INFEASIBLE" and fast_fail_infeasible:
                _flush_trace({"halted_reason": "stage0_5_infeasible"})
                return {
                    "total_in": total_in,
                    "total_out": total_out,
                    "total_cache": total_cache,
                    "triage": triage_res,
                    "initial_tier": initial_tier,
                    "active_tier": active_tier,
                    "escalations": escalation_events,
                    "phase0": phase0_res,
                    "spikes": spike_res,
                    "final_content": spike_res.settled_facts,
                    "finished": False,
                    "stopped_reason": "stage0_5_infeasible",
                    "watchers_fired": 0,
                    "watcher_errors": [],
                    "stage_counts": {
                        "triage": {"ran": 1 if triage_res else 0, "errors": 1 if (triage_res and triage_res.parse_fallback) else 0},
                        "phase0": {"ran": 1 if phase0_res else 0, "errors": 1 if (phase0_res and not phase0_res.workspace_clean) else 0},
                        "spikes": {"ran": 1, "errors": 0},
                    },
                    "halted_reason": "stage0_5_infeasible",
                }

    # --- STAGE 1: Pinned Contract + Bounded Execution Loop ---
    notebook = _nb.Notebook()
    notebook_on = False         # see NOTEBOOK_FROM
    nb_size, nb_quiet_since, nb_reminded = 0, 0, False      # its size, the turn it last grew, and whether this quiet stretch had its reminder
    if go_on:
        notebook.items = copy.deepcopy(list(go_on.get("notebook") or []))
        nb_size, notebook_on = notebook.size(), bool(notebook.items)
        messages: list[dict[str, Any]] = [dict(m) for m in go_on["messages"]] + [{"role": "user", "content": str(go_on["message"])}]
    elif resume_msgs:
        ckpt_obj = json.loads(Path(resume_msgs).read_text())
        if isinstance(ckpt_obj, dict):
            notebook.items = list(ckpt_obj.get("notebook") or [])
            nb_size, notebook_on = notebook.size(), bool(notebook.items)
        messages = list(ckpt_obj["messages"] if isinstance(ckpt_obj, dict) else ckpt_obj)
        if messages and messages[0].get("role") == "system":
            messages[0] = {"role": "system", "content": V16_SYSTEM_PROMPT_NO_SPIKES}
        # Bug 4 fix: reload settled_facts.md from the container on resume
        try:
            ex_sf = await environment.exec("cat /tmp/settled_facts.md 2>/dev/null || true", timeout_sec=15)
            if (ex_sf.stdout or "").strip():
                pinned_ledger_entries.append(ex_sf.stdout.strip())
                if messages and messages[0].get("role") == "system":
                    messages[0] = {"role": "system", "content": V16_SYSTEM_PROMPT}
        except Exception:
            pass
        messages.append(
            {
                "role": "user",
                "content": (
                    f"[SYSTEM NOTE: Resumed from Turn {ckpt_obj.get('turn', '?') if isinstance(ckpt_obj, dict) else '?'} "
                    "checkpoint on v16 harness. Continue cleanly against the agreed spec and conclude when ready "
                    "to hand over.]"
                ),
            }
        )
    elif phase0_res is not None and plan_only:
        plan_text = phase0_res.project_spec.strip()         # "" when the planner wrote nothing: then the coder is told of no plan
        messages = [
            {"role": "system", "content": V16_FAST_SYSTEM_PROMPT},
            {"role": "user", "content": instruction + (f"\n\n## THE PLAN (`PROJECT_SPEC.md`)\n\n{plan_text}" if plan_text else "") + CALLER_DIRECTIVE
             + (" The plan is pinned above; where a real test shows something else, the test decides." if plan_text else "") + "\n\n" + CODER_RULES},
        ]
    elif phase0_res is None and (active_tier == "TIER_1_FAST" or hand_over_test is not None):
        stage1_fast_directive = (
            "\n\n---\n"
            "FAST-TRACK EXECUTION (`TIER_1_FAST`): Inspect the workspace file(s), list your 4-6 key invariants "
            "& edge cases, implement cleanly, run a local self-test covering normal + boundary cases, and stop "
            "calling tools when the work is done."
        )
        if hand_over_test is not None:
            stage1_fast_directive = CALLER_DIRECTIVE
        messages = [
            {"role": "system", "content": V16_FAST_SYSTEM_PROMPT},
            {"role": "user", "content": instruction + stage1_fast_directive},
        ]
    else:
        contract_block = (
            "\n\n" + _p0.format_agreed_contract(phase0_res, spikes=spike_res)
            if phase0_res is not None
            else ""
        )
        settled = spike_res is not None and bool(spike_res.settled_facts.strip())
        stage1_directive = (
            "\n\n---\n"
            "STAGE 1 EXECUTION BEGINS NOW. Your agreed `PROJECT_SPEC.md`" + (", independent `TEST_SPEC.md`, "
            "and verified `SETTLED_FACTS.md`" if settled else " and independent `TEST_SPEC.md`") + " are pinned above and saved under `/tmp/`. "
            "Implement the solution cleanly, verify against the exact strict metrics in `TEST_SPEC.md`, "
            "and stop calling tools when the work is done."
        )
        if hand_over_test is not None:
            stage1_directive = CALLER_DIRECTIVE + " The plan is pinned above."
        messages = [
            {"role": "system", "content": V16_SYSTEM_PROMPT if settled else V16_SYSTEM_PROMPT_NO_SPIKES},
            {"role": "user", "content": instruction + contract_block + stage1_directive + "\n\n" + CODER_RULES},
        ]

    if hand_over_test is not None:
        messages[0] = {"role": "system", "content": for_a_caller_with_tests(messages[0]["content"])}
    elif go_on:
        for m in messages:
            if m.get("role") in ("system", "user") and isinstance(m.get("content"), str):
                m["content"] = without_the_callers_tests(m["content"])
    rules = CODER_RULES
    if may_ask:
        rules = CODER_RULES.replace(_ask.WARNINGS, _ask.WARNINGS_ASK)
        _ask.tell_the_coder(messages)
    caller_failed = 0                       # how often the caller's test has failed
    changed_at, reminded = 0, hand_over_test is None         # the turn the files first changed; whether the reminder of the waiting tests was given

    def _tools() -> list[dict[str, Any]]:
        tools = V16_TOOLS if hand_over_test is None or notebook_on else TOOLS_WITHOUT_NOTEBOOK
        return [*tools, _ask.ASK_CALLER_TOOL] if may_ask else tools
    looked_at = hand_over_test is None      # critic and mentor: from the start, or after the caller's test has failed once
    partner_mgr = _pr.PartnerManager(
        instruction=instruction,
        environment=environment,
        base_url=base_url,
        model=model,
        chat_fn=chat_fn,
        logs_dir=logs_dir,
        max_concurrent=1,
        max_total_spawns=4,
    )

    await _mark_start(environment)
    relay_epoch = 0
    last_prompt_tokens = 0
    relay_cfg = _RelayCompactionConfig(trigger_tokens=eff_relay_trigger, keep_recent_exchanges=3)
    high_think_streak = 0
    throttle_turns_left = 0
    length_recoveries = 0
    empty_handovers = 0               # in a row
    asked_no_change = False
    finished = False                  # True only when the coder itself ended the work
    stopped_reason = "turn_limit"     # "" when finished
    final_content = ""
    watcher_errors: list[dict[str, Any]] = []
    relay_errors = 0
    last_tool_sig = ""
    repeat_tool_streak = 0
    recent_turns: list[dict[str, Any]] = []
    sb_steps: list[dict[str, Any]] = []
    last_review_step = -999
    last_mentor_step = -999
    cumulative_worker_think_tokens = 0
    fresh_start_triggered = False
    mentor_ideas: list[str] = []      # every approach it has suggested: a fresh start or a relay wipes them from the conversation
    stuck_in_a_row = 0
    think_at_last_mentor = 0
    wrapped_up_at = 0                 # the turn the coder was told to wrap up; 0 = never
    wrap_up_why = ""                  # "stuck" or "late"
    asked_late = False
    last_turn = max_turns

    def _current_pinned_ledger() -> str:
        return "\n\n---\n\n".join(pinned_ledger_entries)

    def _record_partner_ledger(report_str: str) -> None:
        snippet = (report_str or "").strip()
        if snippet:
            if len(snippet) > 900:
                snippet = snippet[:900].rstrip() + f"\n...[ledger excerpt: omitted {len(snippet) - 900:,} chars]"
            pinned_ledger_entries.append(snippet)

    async def _escalate_tier(target_tier: str, trigger: str, cur_turn: int, seen: int | None = None) -> None:
        nonlocal active_tier, periodic_watchers, escalate_turn_threshold, last_review_step, last_mentor_step, think_at_last_mentor, nb_quiet_since
        prev_tier = active_tier
        if prev_tier == target_tier:
            return
        active_tier = target_tier
        periodic_watchers = True
        escalate_turn_threshold = 0
        if prev_tier == "TIER_1_FAST":                      # the critic speaks now; the mentor starts from here, not from what the fast lane thought
            last_mentor_step, think_at_last_mentor, nb_quiet_since = cur_turn, cumulative_worker_think_tokens, cur_turn
        if rules not in messages[1]["content"] and (hand_over_test is None or caller_failed >= HARD_AFTER):       # leaving the fast lane: in the task message, which a relay keeps, and here
            messages[1]["content"] += "\n\n" + rules
            messages.append({"role": "user", "content": rules})

        esc_rec = {"turn": cur_turn, "from_tier": prev_tier, "to_tier": target_tier, "trigger": trigger}
        escalation_events.append(esc_rec)
        esc_note = (
            f"[AUTO-ESCALATION: {prev_tier} -> {target_tier} at Turn {cur_turn} ({trigger})]\n"
            + ("From here on a critic and a mentor look at your work while you go on with it. This is no sign that something is wrong."
               if prev_tier == "TIER_1_FAST" else "Nothing changes for you; go on.")
        )
        messages.append({"role": "user", "content": esc_note})
        _flush_trace()
        if "critic" not in looks:
            last_review_step = cur_turn
            looks["critic"] = dict(at=cur_turn if seen is None else seen, task=asyncio.create_task(_critic_look(
                cur_turn if seen is None else seen, f"escalate:{prev_tier}->{target_tier}:{trigger}", list(messages), _tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high")))

    # The critic and the mentor look while the coder goes on working (2026-12-25: "They should run asynchronously"). Each gets a copy of the conversation as it is
    # when the look starts; what it says reaches the coder before its next step. The coder waits in two places only: before it hands over, and when the mentor wants to end the run.
    looks: dict[str, dict[str, Any]] = {}      # "critic" / "mentor" -> at: the turn it saw; task; mentor: late (asked the question of the hour), since (turns it judges)

    def _look_failed(role: str, at: int, reason: str, exc: Exception) -> None:
        err_ev = {"turn": at, "role": role, "reason": reason, "error": str(exc)}
        watcher_errors.append(err_ev)
        with (logs_dir / "second_brain_events.jsonl").open("a") as f:
            f.write(json.dumps(err_ev) + "\n")

    async def _look(role: str, at: int, reason: str, seen: list[dict[str, Any]], effort: str, plan_left_out: bool | None = None, **kw: Any) -> _crev.ReviewerResult:
        r = await asyncio.to_thread(
            _crev.run_cached_reviewer,
            base_url,
            model,
            seen,
            _tools(),
            reason=reason,
            temperature=1.0,
            max_tokens=16384,
            chat_fn=chat_fn,
            role=role,
            notebook=notebook.render() if notebook.items else "",
            reasoning_effort=effort,
            **kw,
        )
        ev = {
            "turn": at,
            "role": role,
            "reason": reason,
            "passed": r.passed,
            "wall_s": r.wall_s,
            "prompt_tokens": r.prompt_tokens,
            "cached_tokens": r.cached_tokens,
            "uncached_tokens": r.uncached_tokens,
            "completion_tokens": r.completion_tokens,
            "tools_suppressed": r.tools_suppressed,
            "role_slip": r.role_slip,
            "finish_reason": r.finish_reason,
            "raw_content": r.raw_content,
            "thinking_chars": r.thinking_chars,
            "thinking_cut": r.thinking_cut,
            "advisory_text": r.advisory_text,
        }
        if plan_left_out is not None:        # false: there was no plan to cut, or its heading was not known
            ev["plan_left_out"] = plan_left_out
        if role == "mentor":
            ev.update({"verdict": r.verdict, "stuck_before": stuck_in_a_row})
        sb_events.append(ev)
        with (logs_dir / "second_brain_events.jsonl").open("a") as f:
            f.write(json.dumps(ev) + "\n")
        return r

    async def _critic_look(at: int, reason: str, seen: list[dict[str, Any]], effort: str) -> _crev.ReviewerResult:
        r = await _look("critic", at, reason, seen, effort, job=instruction)
        if r.role_slip:      # it did the coder's job instead of its own
            r = await _look("critic", at, reason + ":again", seen, effort, job=instruction)
        if r.passed and not r.thinking_chars:
            # A PASS without any thinking is no check: in our own jobs all 6 PASS of the critic were like that, and of the judged remarks 9% helped without thinking, 22% with it
            # (12-26). It is asked once more with the worker's plan out of its sight: that view was answered with thinking in 15 of 15 replays, the full one in 12 of 15, at 605a in 2 of 5.
            plan = _plan_in(seen)
            r = await _look("critic", at, reason + ":no_thinking", _crev.without_plan(seen, plan), effort, job=instruction, plan_left_out=bool(plan))
        return r

    async def _mentor_look(at: int, seen: list[dict[str, Any]], since_turns: int, late: bool, plan: Any, effort: str, reason: str = "mentor") -> _crev.ReviewerResult:
        kw = {"suggested": list(mentor_ideas), "since_turns": since_turns, "late_minutes": plan.justify_within_minutes if late else 0,
              "reasoning_budget": plan.watcher_reasoning_budget}      # it judges and suggests; without a limit it solves the task in its head
        r = await _look("mentor", at, f"{reason}:step={at}", seen, effort, **kw)
        return r if r.verdict else await _look("mentor", at, f"{reason}:again:step={at}", seen, effort, **kw)      # it did the coder's job, or said nothing

    async def _deliver_looks(cur_turn: int, plan: Any, effort: str, *, wait: bool = False) -> bool:
        """What the finished looks say goes to the coder. wait: also for those still running. True when the coder got something to read."""
        nonlocal asked_late, stuck_in_a_row, wrapped_up_at, wrap_up_why, last_turn
        told = False
        for role in ("critic", "mentor"):
            if role not in looks or not (wait or looks[role]["task"].done()):
                continue
            look = looks.pop(role)
            at = look["at"]
            ago = f" It saw your work up to turn {at}; now is turn {cur_turn}." if cur_turn > at else ""
            try:
                r = await look["task"]
                if role == "critic":
                    if r.passed and r.thinking_chars and not wrapped_up_at:       # it must not hold up a hand-over, so it does not count as something to act on; without thinking it is no finding of ours, and the coder is told nothing
                        messages.append({"role": "user", "content": f"[PEER REVIEWER — STRATEGIC CHECK]{ago}\nPASS: no findings."})
                    elif r.advisory_text and not wrapped_up_at:
                        messages.append({"role": "user", "content": f"[PEER REVIEWER — STRATEGIC CHECK]{ago}\n{r.advisory_text}\nConsider this briefly before your next action; you decide what to act on."})
                        told = True
                    continue
                if wrapped_up_at:
                    continue
                late = look["late"]                  # the question it was asked, not the time now: only two answers to the question of the hour end a run by the hour
                asked_late = asked_late or late      # only now: if the look failed, the next turn asks again
                first = r
                if r.verdict == "STUCK" and not wait and (late or stuck_in_a_row >= MENTOR_TRIES):      # wait: the coder is handing over anyway
                    # Two new approaches have failed, or time is up and there is no method it can justify. Ending a run cannot be undone, so the mentor is asked again, about the work as it
                    # is now, and the coder waits (replays of 12-24: one answer alone would have ended a run that was solved six minutes later).
                    try:
                        r = await _mentor_look(cur_turn, list(messages), look["since"] + cur_turn - at, late, plan, effort, "mentor:confirm")
                    except Exception as exc:         # then nothing ends, and what the first look saw is passed on
                        _look_failed(role, cur_turn, f"mentor:confirm:step={cur_turn}", exc)
                        r = _crev.ReviewerResult(True, "", False, "", 0, 0, 0, 0, 0.0, 0)
                    if r.verdict == "STUCK":
                        wrapped_up_at, wrap_up_why = cur_turn, "late" if late else "stuck"
                        last_turn = min(max_turns, cur_turn + WRAP_UP_TURNS)
                        messages.append({"role": "user", "content": WRAP_UP_WHY[wrap_up_why] + WRAP_UP_NOTE + str(last_turn - cur_turn)})
                        told = True
                        continue
                stuck_in_a_row = {"STUCK": stuck_in_a_row + 1, "PROGRESS": 0}.get(r.verdict, stuck_in_a_row)
                if first.verdict == "STUCK":        # also when the second look says PROGRESS: what the first one saw must not get lost (arc194_e, 12-24, calls 71 and 72)
                    mentor_ideas.append(first.advisory_text)
                    messages.append({"role": "user", "content": f"[MENTOR — A NEW APPROACH]{ago}\n{first.advisory_text}\nTry this, or something else that is new, and test it before you go on."})
                    told = True
                if r.verdict == "PROGRESS" and r.advisory_text:
                    messages.append({"role": "user", "content": f"[MENTOR — A HINT]{'' if r is not first else ago}\n{r.advisory_text}\nTake it or leave it."})
                    told = True
            except Exception as exc:
                _look_failed(role, at, f"{role}:step={at}", exc)
        return told

    # The critic checks every item of the notebook (2026-12-25), at most CHECKS_AT_ONCE at a time, while the coder goes on.
    checks: dict[int, asyncio.Task] = {}
    check_counts = {"ran": 0, "errors": 0}
    sent_back = looks_sent_back = 0
    unchecked_for_good: set[int] = set()       # a check that broke is not repeated; the item keeps the words "Not checked yet"

    def _start_checks() -> None:
        for n in notebook.to_check():
            if len(checks) >= CHECKS_AT_ONCE:
                break
            # "My program works" is what the caller's own test shows, in seconds. Checked are the items that others build on (2026-12-25: on ordinary exercises
            # three such checks took a quarter of the time and found nothing; without a caller's test they stay, they once refuted a claim of speed).
            if hand_over_test is not None and notebook.items[n - 1]["kind"] == "WORKS":
                continue
            if n not in checks and n not in unchecked_for_good:
                checks[n] = asyncio.create_task(_nc.check_item(
                    item=notebook.text_of(n), number=n, instruction=instruction, environment=environment, chat_fn=chat_fn, base_url=base_url, model=model,
                    effort=_tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high"))

    def _deliver_checks(cur_turn: int) -> bool:
        """Finished checks go into the notebook and to the coder. True when one of them asks something of the coder."""
        nonlocal total_out
        asks = False
        for n in [k for k, task in checks.items() if task.done()]:
            task = checks.pop(n)
            check_counts["ran"] += 1
            try:
                r = task.result()
            except Exception as exc:
                check_counts["errors"] += 1
                unchecked_for_good.add(n)
                _look_failed("critic_check", cur_turn, f"check:item={n}", exc)
                continue
            with (logs_dir / "critic_checks.jsonl").open("a") as f:
                f.write(json.dumps({"turn": cur_turn, "item": n, **r}) + "\n")
            total_out += r["tokens"]
            crossed = notebook.items[n - 1]["crossed"]
            notebook.checked(n, r, cur_turn)
            (logs_dir / "notebook.json").write_text(notebook.dump())
            weighty = r["verdict"] in ("REFUTED", "TOO BROAD")
            if not crossed and (weighty or not wrapped_up_at):      # after the wrap-up only what makes the hand-over UNRESOLVED
                messages.append({"role": "user", "content": _nc.to_coder(n, r)})
                asks = asks or weighty
        return asks

    async def _end_looks() -> None:
        """Wait for what is still running and drop it. A request is never cut off, and none goes on beside the next task."""
        if checks:
            await asyncio.wait(checks.values())
            _deliver_checks(turn)
        for role, look in list(looks.items()):
            try:
                await look["task"]
            except Exception as exc:
                _look_failed(role, look["at"], f"{role}:step={look['at']}", exc)
        looks.clear()

    async def _ask_notes(cur_turn: int, reason: str, effort: str) -> str:
        """The notes a memory reset depends on, asked for twice. "" = there are none, so the caller keeps the memory (review of 2026-12-24, point 1:
        one of 8 resets came back without notes and wiped everything)."""
        nonlocal relay_errors
        ask = list(messages) + [{"role": "user", "content": "[DO NOT CALL TOOLS — WRITE MARKDOWN ONLY]\n" + _RELAY_NOTEBOOK_PROMPT
                                 + (_nb.CARRIED_OVER if notebook.items else "")}]
        sig = inspect.signature(chat_fn).parameters
        kw = {k: v for k, v in {"reasoning_effort": effort, "reasoning_budget_tokens": NOTES_THINKING}.items() if k in sig}
        for _ in range(2):
            try:
                text = ((await asyncio.to_thread(chat_fn, base_url, model, ask, _tools(), "auto", 8192, **kw)).get("content") or "").strip()
                why = "empty notes"
            except Exception as exc:
                text, why = "", str(exc)
            if text:
                return text
            relay_errors += 1
            err_ev = {"turn": cur_turn, "role": "relay_notebook", "reason": reason, "error": why}
            watcher_errors.append(err_ev)
            with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                f.write(json.dumps(err_ev) + "\n")
        return ""

    for turn in range(1, max_turns + 1):
        if looks:
            _d_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
            await _deliver_looks(turn - 1, _d_plan, _d_plan.effort or "high")
        _deliver_checks(turn - 1)
        if notebook_on and periodic_watchers and not wrapped_up_at:
            _start_checks()
        if turn > last_turn:
            break
        # --- Whole-task worker thinking limit (from shockwave_models.toml: fresh_start_at) ---
        _lim_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        if (
            not fresh_start_triggered
            and not wrapped_up_at
            and _lim_plan.fresh_start_at > 0
            and cumulative_worker_think_tokens >= _lim_plan.fresh_start_at
            and turn < max_turns - 1
        ):
            has_deliverable = False
            try:
                ex_chk = await environment.exec("test -s /app/solution.py && echo YES || { test -s /tmp/.shockwave_files && echo PROJECT; }", timeout_sec=10)
                # A project was there at the start: then a changed file is the deliverable (until 0.21.1 only /app/solution.py counted, and a coder with working files was told it had none).
                has_deliverable = "YES" in (ex_chk.stdout or "") or ("PROJECT" in (ex_chk.stdout or "") and not await _nothing_changed(environment))
            except Exception:
                has_deliverable = False
            if not has_deliverable:
                fresh_start_triggered = True
                nb_text_fs = await _ask_notes(turn, "think_budget_fresh_start", _lim_plan.phase0_effort or "low")
            if not has_deliverable and nb_text_fs:      # no notes: the memory stays
                await _write_container_text(environment, "/tmp/shockwave_notebook.md", nb_text_fs)
                messages, rep_fs = _apply_relay_compaction(
                    messages,
                    nb_text_fs,
                    last_prompt_tokens=last_prompt_tokens,
                    epoch=relay_epoch,
                    reason="think_budget_fresh_start",
                    notebook_path="/tmp/shockwave_notebook.md",
                    pinned_ledger=_current_pinned_ledger(),
                    kept_notebook=notebook.render() if notebook.items else "",
                    config=relay_cfg,
                )
                relay_epoch = rep_fs.epoch
                last_prompt_tokens = rep_fs.est_tokens_after
                relay_events.append(
                    {
                        "turn": turn,
                        "epoch": rep_fs.epoch,
                        "reason": "think_budget_fresh_start",
                        "cumulative_worker_think_tokens": cumulative_worker_think_tokens,
                        "notebook_chars": rep_fs.notebook_chars,
                    }
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"[FRESH START AT {cumulative_worker_think_tokens:,} THINKING TOKENS WITH NO DELIVERABLE YET] "
                            "Your context has been reset cleanly with your notebook above. Drop dead ends, pick one concrete "
                            "working approach, write your deliverable file, and test it on small inputs immediately."
                        ),
                    }
                )
        # --- 200K Relay Seam (preserving pinned contract in messages[1] + settled facts ledger) ---
        if _should_relay(last_prompt_tokens, config=relay_cfg) and turn < max_turns:
            if turn - last_review_step >= 3 and not wrapped_up_at and "critic" not in looks:
                last_review_step = turn
                looks["critic"] = dict(at=turn - 1, task=asyncio.create_task(_critic_look(
                    turn - 1, f"pre_relay:epoch={relay_epoch + 1}", list(messages), _tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high")))

            nb_text = await _ask_notes(turn, "token_seam", _tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high")
            if nb_text:          # no notes: the memory stays, and the next turn asks again
                await _write_container_text(environment, "/tmp/shockwave_notebook.md", nb_text)
                messages, rep = _apply_relay_compaction(
                    messages,
                    nb_text,
                    last_prompt_tokens=last_prompt_tokens,
                    epoch=relay_epoch,
                    reason="token_seam",
                    notebook_path="/tmp/shockwave_notebook.md",
                    pinned_ledger=_current_pinned_ledger(),
                    kept_notebook=notebook.render() if notebook.items else "",
                    config=relay_cfg,
                )
                relay_epoch = rep.epoch
                last_prompt_tokens = rep.est_tokens_after
                relay_events.append(
                    {
                        "turn": turn,
                        "epoch": rep.epoch,
                        "reason": rep.reason,
                        "prompt_tokens_before": rep.prompt_tokens_before,
                        "est_tokens_before": rep.est_tokens_before,
                        "est_tokens_after": rep.est_tokens_after,
                        "messages_before": rep.messages_before,
                        "messages_after": rep.messages_after,
                        "exchanges_kept": rep.exchanges_kept,
                        "notebook_chars": rep.notebook_chars,
                    }
                )
                if wrapped_up_at:           # the relay wiped the note, and nothing may send the coder back to work
                    messages.append({"role": "user", "content": WRAP_UP_WHY[wrap_up_why] + WRAP_UP_NOTE + str(last_turn - turn + 1)})
                elif active_tier == "TIER_2_STANDARD":
                    await _escalate_tier("TIER_3_DEEP", f"relay_epoch_{rep.epoch}", turn, seen=turn - 1)

        if not notebook_on and periodic_watchers and not wrapped_up_at and (turn >= NOTEBOOK_FROM or mentor_ideas or relay_events):
            notebook_on, nb_quiet_since = True, turn
            messages[1]["content"] += "\n\n" + _nb.NOTEBOOK_RULE          # there it survives every memory reset
            messages.append({"role": "user", "content": NOTEBOOK_STARTS})

        is_last = turn == last_turn
        turns_left = last_turn - turn
        if is_last and turn > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[FINAL TURN — TOOLS DISABLED] Your turn budget is up and tool calls are disabled. "
                        "Summarize your current best deliverable and verification results in plain text now."
                    ),
                }
            )
        elif max_turns >= 20 and turns_left == 10:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[TURN BUDGET NOTICE: 10 turns remaining] Make sure your best working deliverable is "
                        "saved cleanly on disk and begin converging on final verification."
                    ),
                }
            )
        elif max_turns >= 6 and turns_left == 3:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[TURN BUDGET NOTICE: 3 turns remaining] Save your best verified deliverable now, run "
                        "your final check, and stop calling tools cleanly before the turn cap."
                    ),
                }
            )
        turn_max_tokens = 12288 if throttle_turns_left > 0 else 32768
        if throttle_turns_left > 0:
            throttle_turns_left -= 1
        if live_max_ctx and live_max_ctx > 0:
            est_prompt = last_prompt_tokens if last_prompt_tokens > 0 else _estimate_tokens(messages)
            room = live_max_ctx - est_prompt - 1024
            if room > 0 and turn_max_tokens > room:
                turn_max_tokens = max(2048, room)

        res = None
        last_err: Exception | None = None
        _t_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        active_effort = _t_plan.effort or "high"
        turn_budget = _t_plan.turn1_reasoning_budget if turn == 1 else _t_plan.worker_reasoning_budget
        _sig_w = inspect.signature(chat_fn).parameters
        _w_kw: dict[str, Any] = {}
        if "reasoning_effort" in _sig_w and active_effort:
            _w_kw["reasoning_effort"] = active_effort
        if "reasoning_budget_tokens" in _sig_w and turn_budget > 0:
            _w_kw["reasoning_budget_tokens"] = int(turn_budget)
        for attempt in range(3):
            try:
                res = await asyncio.to_thread(
                    chat_fn,
                    base_url,
                    model,
                    messages,
                    _tools(),
                    "none" if is_last else "auto",
                    turn_max_tokens,
                    **_w_kw,
                )
                break
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
        if res is None:
            await partner_mgr.cancel_all()      # or a background partner goes on using the engine beside the next task
            await _end_looks()
            raise RuntimeError(f"LLM call failed after 3 attempts on turn {turn}: {last_err}")

        usage = res.get("usage") or {}
        _pt_reported = int(usage.get("prompt_tokens") or 0)
        last_prompt_tokens = _pt_reported if _pt_reported > 0 else _estimate_tokens(messages)
        total_in += _pt_reported
        total_out += int(usage.get("completion_tokens") or 0)
        total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

        asst_msg: dict[str, Any] = {"role": "assistant", "content": res.get("content") or ""}
        if res.get("reasoning_content") and not (res.get("finish_reason") == "length" and not res.get("tool_calls")):
            asst_msg["reasoning_content"] = res["reasoning_content"]
        if res.get("tool_calls"):
            asst_msg["tool_calls"] = res["tool_calls"]
        messages.append(asst_msg)

        step_rec: dict[str, Any] = {
            "turn": turn,
            "finish_reason": res.get("finish_reason"),
            "wall_s": res.get("wall_s"),
            "usage": usage,
            "content_preview": (res.get("content") or "")[:400],
            "reasoning_chars": len(res.get("reasoning_content") or ""),
            "tool_calls": [],
        }

        # --- Worker concluded (no tool calls): hand-over ---
        if not res.get("tool_calls"):
            final_content = (res.get("content") or "").strip()
            if res.get("finish_reason") == "length" and length_recoveries < 2 and not is_last:
                length_recoveries += 1
                trace.append(step_rec)
                _flush_trace()
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous response hit the token length ceiling before emitting a tool call. "
                            "Stop deliberating in the abstract—immediately issue a concrete bash call."
                        ),
                    }
                )
                continue

            if partner_mgr.active_ids() and not is_last:
                p_rep = await partner_mgr.wait()
                _record_partner_ledger(p_rep)
                step_rec["partner_auto_waited"] = True
                trace.append(step_rec)
                _flush_trace()
                messages.append({"role": "user", "content": p_rep + "\n\nReview this partner report before concluding."})
                continue

            if not is_last and not wrapped_up_at:
                # A real test comes before an opinion: with a caller's tests nobody waits for a critic or mentor who is still looking. If the test fails, their words come in the next turns.
                asks = hand_over_test is None and bool(looks) and await _deliver_looks(turn, _t_plan, active_effort, wait=True)
                checks_ask, wait_t0 = False, time.monotonic()
                if asks and looks_sent_back >= SENT_BACK:       # a mentor that always has one more hint must not keep the work from being tested
                    asks = False
                looks_sent_back += bool(asks)
                while notebook_on and periodic_watchers:            # nothing is handed over on an item nobody has checked
                    checks_ask = _deliver_checks(turn) or checks_ask
                    _start_checks()
                    if not checks:
                        break
                    await asyncio.wait(checks.values(), return_when=asyncio.FIRST_COMPLETED)
                step_rec["waited_s"] = round(time.monotonic() - wait_t0, 1)
                if checks_ask and sent_back < SENT_BACK:
                    sent_back += 1
                    asks = True
                if asks:
                    step_rec["waited_for_looks"] = True
                    trace.append(step_rec)
                    _flush_trace()
                    continue

            # An empty hand-over is not an answer, and a hand-over that changed nothing must say so. Each is asked once or twice, by code.
            if (not final_content or final_content.startswith("<tool_call>")) and not is_last:      # the tag: a tool call that leaked into the text
                empty_handovers += 1
                step_rec["empty_handover"] = empty_handovers
                if empty_handovers <= 2:
                    trace.append(step_rec)
                    _flush_trace()
                    messages.append({"role": "user", "content": EMPTY_HANDOVER_NOTE})
                    continue
                stopped_reason = "empty_reply"
            elif not is_last and not resuming and not asked_no_change and await _nothing_changed(environment):
                asked_no_change = True
                step_rec["no_change_asked"] = True
                trace.append(step_rec)
                _flush_trace()
                messages.append({"role": "user", "content": NO_CHANGE_NOTE})
                continue
            elif not is_last and hand_over_test is not None and res.get("finish_reason") == "stop" and (test_says := await hand_over_test()):
                step_rec["hand_over_test_failed"] = looked_at = True
                caller_failed += 1
                test_says += "\n\n" + AFTER_A_FAILED_TEST
                trace.append(step_rec)
                _flush_trace()
                if caller_failed >= HARD_AFTER and rules not in messages[1]["content"]:       # now it is no small job any more
                    messages[1]["content"] += "\n\n" + rules
                    test_says += "\n\n" + rules
                messages.append({"role": "user", "content": test_says})
                continue
            else:
                finished = res.get("finish_reason") == "stop" and not is_last
                stopped_reason = "" if finished else ("turn_limit" if is_last else "reply_cut_off")
                await _save_ckpt(environment, logs_dir, "handover", turn, model, instruction, messages, notebook=notebook.items)
            trace.append(step_rec)
            _flush_trace()
            break

        # --- Execute Tool Calls ---
        empty_handovers = 0
        rc_tokens = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        cumulative_worker_think_tokens += rc_tokens
        if rc_tokens >= 26000 or len(res.get("reasoning_content") or "") >= 100000:
            high_think_streak += 1
        else:
            high_think_streak = 0

        pending_images: list[tuple[str, str]] = []
        degen_abort = False
        for tc_idx, tc in enumerate(res["tool_calls"]):
            fn_name = tc["function"]["name"]
            raw_args = tc["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
                if not isinstance(args, dict):
                    raise json.JSONDecodeError("arguments must be a JSON object", raw_args, 0)
            except json.JSONDecodeError as jexc:
                err_msg = f"ERROR: Malformed JSON arguments for tool `{fn_name}`: {jexc}. Please retry with valid JSON."
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_msg})
                step_rec["tool_calls"].append({"name": fn_name, "error": "malformed_json", "exit_code": 2})
                continue

            if fn_name == "bash":
                cmd = str(args.get("command") or "")
                long_reason = str(args.get("long_timeout_reason") or "").strip()
                max_t = _t_plan.test_seconds_with_reason if long_reason else _t_plan.test_seconds
                t_sec = min(max_t, max(5, _pr.whole_number(args.get("timeout_sec"), _t_plan.test_seconds)))
                cmd_t0 = time.monotonic()          # the time of each command: a simple button spent 90 seconds in whole test suites and no record said so (12-26)
                try:
                    ex = await environment.exec(cmd, timeout_sec=t_sec)
                    rc = ex.return_code
                    combined = f"exit_code={rc}\n--- STDOUT ---\n{ex.stdout or ''}\n--- STDERR ---\n{ex.stderr or ''}"
                except Exception as exc:
                    rc = 124
                    combined = f"exit_code=124\n--- STDOUT ---\n\n--- STDERR ---\nCommand failed/timed out after {t_sec}s: {exc}"
                combined, is_degen = await _pr.spill_large_tool_output(
                    environment, combined, tag=f"main_t{turn}_c{tc_idx}"
                )
                ans_tok = max(0, int(usage.get("completion_tokens") or 0) - rc_tokens)
                combined = _annotate_truncated_heredoc(combined, ans_tok)
                if is_degen:
                    step_rec["degenerate_log_overflow"] = True
                    stopped_reason = "degenerate_log_overflow"
                    degen_abort = True
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                    step_rec["tool_calls"].append({"name": "bash", "command": cmd[:200], "exit_code": rc, "out_chars": len(combined), "s": round(time.monotonic() - cmd_t0, 1), "degenerate": True})
                    break
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                step_rec["tool_calls"].append({"name": "bash", "command": cmd[:200], "exit_code": rc, "out_chars": len(combined), "s": round(time.monotonic() - cmd_t0, 1)})
                recent_turns.append({"cmd": cmd[:250], "exit": str(rc), "tail": combined.strip()[-350:]})

            elif fn_name == "view_image":
                img_path = str(args.get("path") or "").strip()
                crop_box = args.get("crop")
                try:
                    zoom = max(0.25, min(4.0, float(args.get("zoom") or 1.0)))
                except (TypeError, ValueError):
                    zoom = 1.0
                fetch_path = img_path
                view_label = img_path
                try:
                    if (isinstance(crop_box, list) and len(crop_box) == 4) or abs(zoom - 1.0) > 1e-3:
                        tmp_remote = f"/tmp/sw_view_{int(time.time()*1000)}_{turn}.png"
                        py_cmd = (
                            "python3 -c 'from PIL import Image; "
                            f"im=Image.open({img_path!r}); cb={crop_box!r}; "
                            "im=im.crop(tuple(int(v) for v in cb)) if cb else im; "
                            f"z={zoom!r}; "
                            "im=im.resize((max(1,int(im.width*z)), max(1,int(im.height*z))), Image.Resampling.LANCZOS) if abs(z-1.0)>1e-3 else im; "
                            f"im.save({tmp_remote!r})'"
                        )
                        cx = await environment.exec(py_cmd, timeout_sec=30)
                        if cx.return_code == 0:
                            fetch_path = tmp_remote
                            view_label = f"{img_path} (crop={crop_box}, zoom={zoom}x)"
                    with tempfile.TemporaryDirectory(prefix="sw_img_") as td:
                        local_p = Path(td) / Path(fetch_path).name
                        await environment.download_file(fetch_path, local_p)
                        raw_bytes = local_p.read_bytes()
                    if len(raw_bytes) > MAX_IMAGE_BYTES:
                        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Image {view_label} > 4 MB cap."})
                    else:
                        mime, _ = mimetypes.guess_type(fetch_path)
                        if not mime or not mime.startswith("image/"):
                            mime = "image/png"
                        data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Loaded {view_label} ({len(raw_bytes)} bytes)."})
                        pending_images.append((view_label, data_uri))
                        step_rec["tool_calls"].append({"name": "view_image", "path": view_label, "bytes": len(raw_bytes)})
                except Exception as exc:
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Error loading {img_path}: {exc}"})

            elif fn_name == "spawn_partner":
                p_role = str(args.get("role") or "tester")
                p_goal = str(args.get("goal") or "").strip()
                p_bg = bool(args.get("background", False))
                p_turns = _pr.whole_number(args.get("max_turns"), 10)
                p_out = await partner_mgr.spawn(
                    role=p_role,
                    goal=p_goal,
                    background=p_bg,
                    max_turns=p_turns,
                    reasoning_effort=active_effort,
                )
                if not p_bg and "[PARTNER REPORT —" in p_out:
                    _record_partner_ledger(p_out)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": p_out})
                step_rec["tool_calls"].append({"name": "spawn_partner", "role": p_role, "background": p_bg, "goal": p_goal[:160]})
                recent_turns.append({"cmd": f"spawn_partner({p_role}, bg={p_bg})", "exit": "0", "tail": p_out[-300:]})

            elif fn_name == "wait_partner":
                p_id = args.get("partner_id")
                p_out = await partner_mgr.wait(str(p_id) if p_id else None)
                if "[PARTNER REPORT —" in p_out:
                    _record_partner_ledger(p_out)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": p_out})
                step_rec["tool_calls"].append({"name": "wait_partner", "partner_id": p_id})
                recent_turns.append({"cmd": f"wait_partner({p_id})", "exit": "0", "tail": p_out[-300:]})

            elif fn_name == "ask_caller" and may_ask:
                question, wrong = _ask.read_question(args, instruction)
                if question and question not in questions:
                    questions.append(question)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": wrong or (_ask.STOPPED if question["stopped"] else _ask.NOTED)})
                step_rec["tool_calls"].append({"name": "ask_caller", "ok": bool(question), "result": wrong or question["sentence"]})

            elif fn_name == "notebook":
                nb_out = notebook.call(args, turn)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": nb_out})
                step_rec["tool_calls"].append({"name": "notebook", "action": args.get("action"), "result": nb_out[:120]})
                (logs_dir / "notebook.json").write_text(notebook.dump())
                await _write_container_text(environment, "/tmp/notebook.md", notebook.render())

            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn_name}"})

        if degen_abort:
            trace.append(step_rec)
            _flush_trace({"halted_reason": "degenerate_log_overflow"})
            break

        if any(q["stopped"] for q in questions):          # nothing useful can be done before the answer: neither finished nor failed
            stopped_reason = "question"
            await _save_ckpt(environment, logs_dir, "handover", turn, model, instruction, messages, notebook=notebook.items)
            trace.append(step_rec)
            _flush_trace()
            break

        for img_path, data_uri in pending_images:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": f"Visual output from view_image({img_path})"},
                    ],
                }
            )

        for bg_rep in partner_mgr.drain_completed():
            _record_partner_ledger(bg_rep)
            messages.append({"role": "user", "content": bg_rep})
            step_rec.setdefault("partner_delivered", []).append(bg_rep[:200])

        if high_think_streak >= 2 and not is_last:
            throttle_turns_left = 2
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Efficiency note: your last {high_think_streak} turns hit the ~28K thinking cap. "
                        "For the next 2 turns your budget is capped at 12K — run a concrete bash step now."
                    ),
                }
            )
            high_think_streak = 0

        turn_sig = json.dumps(
            [(tc["function"]["name"], (tc["function"].get("arguments") or "").strip()) for tc in res["tool_calls"]],
            sort_keys=True,
        )
        if turn_sig == last_tool_sig:
            repeat_tool_streak += 1
        else:
            last_tool_sig = turn_sig
            repeat_tool_streak = 1

        if repeat_tool_streak >= 8:
            step_rec["loop_aborted"] = True
            stopped_reason = "repeated_tool_call"
            trace.append(step_rec)
            _flush_trace()
            break
        elif repeat_tool_streak >= 2 and not is_last:
            throttle_turns_left = max(throttle_turns_left, 2)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[HARNESS WARNING] You repeated the exact same tool call {repeat_tool_streak} times. "
                        "Move to the next distinct step."
                    ),
                }
            )

        sb_steps.append(
            {
                "step": turn,
                "out_tok": int(usage.get("completion_tokens") or 0),
                "finish_reason": res.get("finish_reason"),
                "content_preview": (res.get("content") or "")[:400],
            }
        )

        if not reminded and not caller_failed and not is_last:
            if not changed_at:
                changed_at = 0 if await _nothing_changed(environment) else turn
            elif turn - changed_at >= OWN_CHECKS:
                reminded = True
                messages.append({"role": "user", "content": TESTS_ARE_WAITING})

        # --- Dynamic Turn-Threshold Escalation (TIER_1_FAST -> TIER_2_STANDARD) ---
        if (
            active_tier == "TIER_1_FAST"
            and looked_at
            and escalate_turn_threshold > 0
            and turn >= escalate_turn_threshold
            and not is_last
        ):
            await _escalate_tier("TIER_2_STANDARD", f"turn_{turn}_still_working", turn)

        # --- Warm Tactical Critic / Mentor (process & drift oversight; disabled on normal TIER_1_FAST) ---
        late = _minutes_since(run_t0) >= _t_plan.justify_within_minutes > 0
        if not is_last and looked_at and periodic_watchers and not wrapped_up_at:
            fire, sb_reason, gate_err = _default_should_invoke_critic(
                turn, sb_steps, recent_turns, last_review_step=last_review_step
            )
            if gate_err:
                err_ev = {"turn": turn, "role": "critic_gate", "reason": "gate_exception", "error": gate_err}
                watcher_errors.append(err_ev)
                with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                    f.write(json.dumps(err_ev) + "\n")
            if fire and "critic" not in looks:
                last_review_step = turn
                await _save_ckpt(environment, logs_dir, "critic", turn, model, instruction, messages, notebook=notebook.items)
                looks["critic"] = dict(at=turn, task=asyncio.create_task(_critic_look(turn, sb_reason, list(messages), active_effort)))
            elif "mentor" not in looks and turn >= 3 and (      # also while a critic is still looking
                turn - last_mentor_step >= 5
                or (turn - last_mentor_step >= 3 and cumulative_worker_think_tokens - think_at_last_mentor >= _t_plan.mentor_after_thinking)
                or (late and not asked_late)
            ):
                since_turns = turn - max(0, last_mentor_step)
                last_mentor_step = turn
                think_at_last_mentor = cumulative_worker_think_tokens
                await _save_ckpt(environment, logs_dir, "mentor", turn, model, instruction, messages, notebook=notebook.items)
                looks["mentor"] = dict(at=turn, late=late, since=since_turns, task=asyncio.create_task(_mentor_look(turn, list(messages), since_turns, late, _t_plan, active_effort)))

        if notebook.size() != nb_size:
            nb_size, nb_quiet_since, nb_reminded = notebook.size(), turn, False
        elif notebook_on and periodic_watchers and not wrapped_up_at and not nb_reminded and turns_left > 3 and turn - nb_quiet_since >= NOTEBOOK_QUIET_TURNS:
            messages.append({"role": "user", "content": NOTEBOOK_REMINDER.replace("{turns}", str(turn - nb_quiet_since))})
            nb_reminded = True

        if notebook_on and periodic_watchers and not wrapped_up_at:
            _start_checks()
        trace.append(step_rec)
        _flush_trace()

    await partner_mgr.cancel_all()
    await _end_looks()
    _flush_trace()
    critic_ran = sum(1 for e in sb_events if e.get("role") == "critic")
    mentor_ran = sum(1 for e in sb_events if e.get("role") == "mentor")
    critic_bad = sum(1 for e in sb_events if e.get("role") == "critic" and (e.get("role_slip") or not (e.get("raw_content") or "").strip()))
    mentor_bad = sum(1 for e in sb_events if e.get("role") == "mentor" and not e.get("verdict"))      # no verdict: empty, a role slip, or neither word
    critic_errs = sum(1 for e in watcher_errors if "critic" in str(e.get("role") or "")) + critic_bad
    mentor_errs = sum(1 for e in watcher_errors if "mentor" in str(e.get("role") or "")) + mentor_bad
    phase0_errs = 1 if (phase0_res is not None and not phase0_res.workspace_clean) else 0
    spikes_errs = 1 if (spike_res is not None and (spike_res.verdict == "SPIKES_UNKNOWN" or not spike_res.workspace_clean)) else 0
    stage_counts: dict[str, dict[str, int]] = {
        "triage": {"ran": 1 if triage_res is not None else 0, "errors": 1 if (triage_res is not None and triage_res.parse_fallback) else 0},
        "phase0": {"ran": 1 if phase0_res is not None else 0, "errors": phase0_errs},
        "spikes": {"ran": 1 if spike_res is not None else 0, "errors": spikes_errs},
        "critic": {"ran": critic_ran, "errors": critic_errs},
        "mentor": {"ran": mentor_ran, "errors": mentor_errs},
        "relay": {"ran": len(relay_events), "errors": relay_errors},
        "checks": dict(check_counts),
    }
    return {
        "total_in": total_in,
        "total_out": total_out,
        "total_cache": total_cache,
        "triage": triage_res,
        "initial_tier": initial_tier,
        "active_tier": active_tier,
        "escalations": escalation_events,
        "phase0": phase0_res,
        "spikes": spike_res,
        "final_content": final_content,
        "finished": finished,
        "stopped_reason": stopped_reason,
        "questions": questions,
        "wrapped_up_at": wrapped_up_at,
        "wrap_up_why": wrap_up_why,
        "watchers_fired": len(sb_events),
        "watcher_errors": watcher_errors,
        "stage_counts": stage_counts,
        "turns": len(trace),
    }


class ShockwaveTeamAgentV16(BaseAgent):
    """Harbor BaseAgent running the auto-scaled Shockwave v16.1 human-team coding workflow."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        base_url: str | None = None,
        max_turns: int = 500,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name or DEFAULT_MODEL, **kwargs)
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
        self._max_turns = int(max_turns)

    @staticmethod
    def name() -> str:
        return "shockwave-team-v16"

    def version(self) -> str | None:
        return VERSION

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        import unified_432_runner as _u432

        model = (self.model_name or DEFAULT_MODEL).split("/", 1)[-1]
        auto_scale = os.environ.get("SHOCKWAVE_AUTO_SCALE", "1").strip().lower() not in ("0", "false", "no")
        force_tier = os.environ.get("SHOCKWAVE_FORCE_TIER", "").strip().upper()
        skip_p0 = os.environ.get("SHOCKWAVE_SKIP_PHASE0", "0").strip().lower() in ("1", "true", "yes")
        skip_spikes = os.environ.get("SHOCKWAVE_SKIP_SPIKES", "0").strip().lower() in ("1", "true", "yes")
        fast_fail = os.environ.get("SHOCKWAVE_FAST_FAIL_INFEASIBLE", "0").strip().lower() in ("1", "true", "yes")
        out = await run_v16_pipeline(
            instruction=instruction,
            environment=environment,
            base_url=self._base_url,
            model=model,
            chat_fn=_u432.stream_chat_unified,
            logs_dir=self.logs_dir,
            max_turns=self._max_turns,
            auto_scale=auto_scale,
            force_tier=force_tier,
            run_phase0=not skip_p0,
            run_spikes=not skip_spikes,
            phase0_max_rounds=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_ROUNDS") or "4"),
            phase0_max_recon=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_RECON") or "5"),
            phase0_max_revise=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_REVISE") or "3"),
            spike_max_turns=int(os.environ.get("SHOCKWAVE_SPIKE_MAX_TURNS") or "6"),
            fast_fail_infeasible=fast_fail,
            relay_trigger_tokens=int(os.environ.get("SHOCKWAVE_RELAY_TOKENS") or "200000"),
        )
        if context is not None:
            context.n_input_tokens = out["total_in"]
            context.n_output_tokens = out["total_out"]
            context.n_cache_tokens = out["total_cache"]
            p0_res = out.get("phase0")
            sp_res = out.get("spikes")
            context.metadata = {
                "version": VERSION,
                "initial_tier": out.get("initial_tier"),
                "active_tier": out.get("active_tier"),
                "escalations": out.get("escalations"),
                "phase0_agreed": p0_res.agreed if p0_res else None,
                "phase0_rounds": p0_res.rounds_used if p0_res else None,
                "spike_verdict": sp_res.verdict if sp_res else None,
                "finished": out.get("finished"),
                "stopped_reason": out.get("stopped_reason"),
            }
