#!/usr/bin/env python3
"""Two-Stage Second Brain Gate for live Shockwave continuations.

Stage 1 (0.1 ms CPU, every turn):
  - Candidate A2 (deterministic_baseline_a2.py, SHA-256 68c7bdd5...0c83)
  - High-effort stall detector (>=2 consecutive turns with out_tok >= 20,000 or finish=length)
  - Periodic strategic check (every 10 turns since last review, starting at step >= 6)
  - Minimum cooldown of 5 turns between reviews so it never nags.

Stage 2 (only when Stage 1 fires):
  - cached_reviewer.run_cached_reviewer() on the exact live KV prefix (~5-6s, 99.9%+ reuse).
  - Returns PASS -> stay silent (zero mutation to worker messages).
  - Returns advisory -> inject concise [PEER REVIEWER] note into worker's next turn.
"""
from __future__ import annotations

import re
from typing import Any

import deterministic_baseline_a2 as cand_a2


ABANDON_RE = re.compile(
    r"\b(must conclude|practical limit|unable to produce|exhausted all (?:options|approaches|attempts)|cannot solve|giving up|stop here)\b",
    re.I,
)
SELF_CHECKER_RE = re.compile(r"\b(verify_\w+|check_\w+|test_\w+)\.py\b", re.I)
DELIVERABLE_WRITE_RE = re.compile(r"(cat\s*>\s*\S+|write_file|>\s*/app/)", re.I)


def _format_a2_payload(
    step: int,
    note: str,
    recent_turns: list[dict[str, Any]],
    trigger_key: str,
) -> str:
    lines = [
        f"Trigger: {trigger_key} at turn {step}",
        f"Current proposed action / note: {note[:400]}",
        "Recent 3 experiment/change/result triples:",
    ]
    window = recent_turns[-3:]
    base = max(1, step - len(window) + 1)
    for k, rt in enumerate(window):
        cmd_s = re.sub(r"\s+", " ", str(rt.get("cmd", ""))).strip()[:250]
        tail_s = re.sub(r"\s+", " ", str(rt.get("tail", "unknown"))).strip()[:350]
        lines.append(
            f"Turn {base + k}: cmd={cmd_s} | exit={rt.get('exit', 'unknown')} | tail={tail_s}"
        )
    lines.append("Prior observer questions: 0")
    return "\n".join(lines) + "\n"


def _classify_trigger(note: str, recent_turns: list[dict[str, Any]]) -> str | None:
    if ABANDON_RE.search(note or ""):
        return "T3"
    exits = [str(t.get("exit", "unknown")) for t in recent_turns[-3:]]
    n_fail = sum(1 for ex in exits if re.search(r"[1-9]\d*", ex))
    last_cmd = str(recent_turns[-1].get("cmd", "")) if recent_turns else ""
    last_tail = str(recent_turns[-1].get("tail", "")) if recent_turns else ""
    if n_fail >= 2 or (n_fail >= 1 and ("exit_code=124" in last_tail or "exit=124" in last_tail or "124" == exits[-1] or SELF_CHECKER_RE.search(last_cmd))):
        return "T2"
    return None


def should_invoke_reviewer(
    step: int,
    recent_steps: list[dict[str, Any]],
    recent_turns: list[dict[str, Any]],
    *,
    last_review_step: int,
    cooldown_turns: int = 5,
    high_effort_tok: int = 20000,
    periodic_interval: int = 10,
) -> tuple[bool, str]:
    """Return (fire, reason) for Stage 1 gating."""
    if step - last_review_step < cooldown_turns:
        return False, "cooldown"

    last_note = str(recent_steps[-1].get("content_preview") or "") if recent_steps else ""
    tk = _classify_trigger(last_note, recent_turns)
    if tk is not None:
        payload = _format_a2_payload(step, last_note, recent_turns, tk)
        pred = cand_a2.predict_habit(tk, payload)
        if pred.get("action") == "REMIND":
            return True, f"cand_a2:{tk}:{pred.get('habit')}:{pred.get('cue', '')[:60]}"

    # High-effort stall: >=2 consecutive turns burning >=20K out_tok or hitting finish=length
    if len(recent_steps) >= 2:
        last2 = recent_steps[-2:]
        if all(
            (int(s.get("out_tok") or 0) >= high_effort_tok or s.get("finish_reason") == "length")
            for s in last2
        ):
            return True, f"high_effort_stall:out_tok={[s.get('out_tok') for s in last2]}"

    # Periodic strategic check on long unresolved runs
    if step >= 6 and (step - last_review_step) >= periodic_interval:
        return True, f"periodic_check:step={step}"

    return False, "silent"
