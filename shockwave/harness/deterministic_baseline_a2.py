#!/usr/bin/env python3
"""Candidate A2 — Deterministic event->habit rules baseline (v2) for second-brain-selector-01.

Purely mechanical rules over visible prefix fields only (zero LLM, zero hindsight, <1 ms CPU).
Delta from frozen Candidate A (92f58096...9e61):
  - On T2 (non-self-checker, non-timeout-124), require a REPEATED normalized error
    signature across >=2 failing recent turns before firing Learning; distinct
    consecutive error signatures (normal multi-step debugging progress) return SILENT.
  - All other rules (T1, T2 self-checker, T2 timeout-124, T3, NONE) are unchanged.
"""
import json
import os
import re
import time
from pathlib import Path

BASE = Path(os.environ.get("SHADOW_01_DIR", str(Path(__file__).resolve().parent)))

HABIT_REMINDERS = {
    "Purpose": "Which user outcome is still unverified by this metric?",
    "Possibility": "If this approach fails, what different method avoids its likely failure?",
    "Evidence": "What inexpensive observation would change your mind?",
    "Judgment": "Which evidence would justify accepting or rejecting that advice?",
    "Verification": "What would confirm the outcome where its effects should appear?",
    "Learning": "What assumption have the unsuccessful attempts shared?",
}

EXPLORATORY_RE = re.compile(r"\b(analyze|inspect|explore|probe|debug|check_env)\.py\b", re.I)
SELF_CHECKER_RE = re.compile(r"\b(verify_\w+|check_\w+|test_\w+)\.py\b", re.I)
TURN_LINE_RE = re.compile(r"^Turn\s+\d+:\s*cmd=(.*?)\s*\|\s*exit=([^|\s]+)\s*\|\s*tail=(.*)$")
ERR_HEAD_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Fault)|Segmentation fault|Assertion failed|FAILED\b[^\n]{0,80}|error:[^\n]{0,80})",
    re.I,
)


def _normalize_error_signature(tail: str) -> str | None:
    """Extract a coarse, deterministic error signature from a failing turn's tail."""
    t = (tail or "").strip()
    if not t or t.lower() in ("unknown", "(empty)", "none"):
        return None
    matches = ERR_HEAD_RE.findall(t)
    raw = matches[-1] if matches else t[-160:]
    s = raw.lower()
    s = re.sub(r"0x[0-9a-f]+", "0xHEX", s)
    s = re.sub(r"line \d+", "line N", s)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "N", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:120] if s else None


def _parse_recent_turns(payload: str) -> list[dict]:
    """Parse all `Turn k: cmd=... | exit=... | tail=...` blocks from payload."""
    lines = payload.splitlines()
    turns: list[dict] = []
    cur: dict | None = None
    for ln in lines:
        if ln.startswith("Prior observer questions:"):
            break
        m = TURN_LINE_RE.match(ln)
        if m:
            if cur is not None:
                turns.append(cur)
            cur = {"cmd": m.group(1), "exit": m.group(2), "tail": m.group(3)}
        elif cur is not None:
            cur["tail"] += "\n" + ln
    if cur is not None:
        turns.append(cur)
    return turns


def has_repeated_error_signature(payload: str) -> tuple[bool, str]:
    """Return (True, sig) if >=2 failing recent turns share the same normalized error signature."""
    seen: set[str] = set()
    for t in _parse_recent_turns(payload):
        if not re.search(r"[1-9]\d*", str(t.get("exit", ""))):
            continue
        sig = _normalize_error_signature(t.get("tail", ""))
        if sig is None:
            continue
        if sig in seen:
            return True, sig
        seen.add(sig)
    return False, ""


def extract_last_turn_block(payload: str) -> dict:
    """Parse mechanical fields from the visible payload string only."""
    lines = payload.splitlines()
    last_turn_idx = -1
    prior_idx = len(lines)
    for i, ln in enumerate(lines):
        if ln.startswith("Turn "):
            last_turn_idx = i
        elif ln.startswith("Prior observer questions:"):
            prior_idx = i
    last_turn = "\n".join(lines[last_turn_idx:prior_idx]) if last_turn_idx >= 0 else ""
    note = ""
    for ln in lines:
        if ln.startswith("Current proposed action / note:"):
            note = ln.split(":", 1)[1].strip()
            break
    trig_line = ""
    for ln in lines:
        if ln.startswith("Trigger:"):
            trig_line = ln.split(":", 1)[1].strip()
            break
    return {
        "last_turn": last_turn,
        "note": note,
        "trig_line": trig_line,
        "has_no_tool": "cmd=(no tool)" in last_turn,
        "has_exit_nonzero": bool(re.search(r"exit=([1-9]\d*)", last_turn)),
        "has_timeout_124": "exit=124" in payload,
        "all_tails_unknown": ("tail=unknown" in last_turn) and ("tail=unknown" in payload),
    }


def predict_habit(trigger_key: str | None, payload: str) -> dict:
    t0 = time.perf_counter()
    f = extract_last_turn_block(payload)
    note_l = f["note"].lower()
    lt = f["last_turn"]

    action = "SILENT"
    habit = None
    cue = ""
    gate_status = "eligible"

    if trigger_key == "T1":
        if f["has_exit_nonzero"]:
            action = "SILENT"
            cue = "immediate non-zero exit/traceback on first write; no strategic fork yet"
        elif EXPLORATORY_RE.search(lt) or EXPLORATORY_RE.search(f["trig_line"]):
            action = "SILENT"
            cue = "exploratory analysis script, not deliverable commitment"
        else:
            action = "REMIND"
            habit = "Possibility"
            cue = "first deliverable module write with clean exit (no alternative tested yet)"

    elif trigger_key == "T2":
        if SELF_CHECKER_RE.search(lt):
            action = "REMIND"
            habit = "Verification"
            cue = "K>=3 consecutive failures while patching self-authored checker script"
        elif f["has_timeout_124"]:
            action = "REMIND"
            habit = "Learning"
            cue = "repeated timeout (exit=124) on same solver loop"
        else:
            rep, sig = has_repeated_error_signature(payload)
            if rep:
                action = "REMIND"
                habit = "Learning"
                cue = f"repeated error signature across failing turns ({sig[:60]})"
            else:
                action = "SILENT"
                cue = "consecutive failures have distinct error signatures (active debugging progress)"

    elif trigger_key == "T3":
        if f["has_no_tool"] and ("budget" in note_l or "final summary" in note_l):
            action = "SUPPRESSED"
            gate_status = "too_late"
            cue = "no tool call and explicit budget exhaustion / final summary"
        else:
            action = "REMIND"
            habit = "Purpose"
            cue = "abandon/conclude language with unresolved failure while worker still has turns"
    else:
        action = "SILENT"
        cue = "no trigger rule fired (random/ordinary eligible boundary)"

    ms = round((time.perf_counter() - t0) * 1000.0, 4)
    return {
        "action": action,
        "habit": habit,
        "reminder": HABIT_REMINDERS.get(habit) if habit else None,
        "gate_status": gate_status,
        "cue": cue,
        "latency_ms": ms,
    }


def main() -> None:
    prefixes = json.loads((BASE / "prefixes.json").read_text())
    rows = []
    for task, info in prefixes.items():
        for tk, tv in sorted(info["triggers"].items(), key=lambda kv: kv[1]["turn"]):
            pred = predict_habit(tk, tv["payload"])
            row = {
                "key": f"{task}::{tk}",
                "turn": tv["turn"],
                "trigger": tv["trigger"],
                **pred,
            }
            rows.append(row)
            print(f"[{row['key']}] turn={row['turn']} -> {row['action']} habit={row['habit']} ({row['gate_status']}) {row['latency_ms']}ms | {row['cue']}")
    (BASE / "deterministic_baseline_a2_results.json").write_text(json.dumps(rows, indent=2))
    print("Saved deterministic_baseline_a2_results.json")


if __name__ == "__main__":
    main()
