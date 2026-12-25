#!/usr/bin/env python3
"""0.20.0: the mentor judges progress, the code counts; two failed new approaches in a row, or an hour without a justified method, end the run (2026-12-24)."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"))
import cached_reviewer as crev  # noqa: E402
import phase0_spec_gate as p0  # noqa: E402
import task_triage as tt  # noqa: E402
import tbench_shockwave_agent_v16 as v16  # noqa: E402


class Env:
    async def exec(self, cmd: str, cwd: str | None = None, timeout_sec: int = 120) -> SimpleNamespace:
        return SimpleNamespace(return_code=0, stdout="" if "NOTHING_CHANGED" in cmd else "OK\n", stderr="")


def go(verdicts: list[str], *, think: int = 0, tier: str = "TIER_2_STANDARD", max_turns: int = 60, hand_over_on_wrap_up: bool = True, hand_over_at: int = 0,
       big_prompt_at: int = 0, think_from: int = 0, notebook: str = "# Notebook"):
    """Run the loop with a coder that never finishes by itself. Returns (result, mentor checks as (turn, prompt), notes to the coder as (turn, text), events)."""
    n = {"turn": 0, "mentor": 0}
    checks: list[tuple[int, str]] = []
    notes: list[tuple[int, str]] = []
    said: list[str] = []
    coder_sees: list[list[str]] = []

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
        sys_p, last = messages[0]["content"], str(messages[-1]["content"])
        # big_prompt_at: from this turn on, one reply reports a prompt over the relay threshold; think_from: the coder thinks only from this turn on
        usage = {"prompt_tokens": 210_000 if n["turn"] + 1 == big_prompt_at else 100, "completion_tokens": 10,
                 "completion_tokens_details": {"reasoning_tokens": think if n["turn"] + 1 >= think_from else 0}}
        said.append(last)

        def say(text: str) -> dict:
            return {"content": text, "finish_reason": "stop", "tool_calls": [], "usage": usage}
        if last.startswith("[MENTOR — DO NOT CALL TOOLS"):
            checks.append((n["turn"], last))
            n["mentor"] += 1
            return say(verdicts[min(n["mentor"], len(verdicts)) - 1])
        if "WRITE MARKDOWN ONLY" in last:
            return say(notebook)
        if "DO NOT CALL TOOLS" in last:
            return say("PASS")
        if "executing STAGE 1" not in sys_p and "FAST-TRACK" not in sys_p:
            return say("AGREED\n- ok [VERIFIED: x]")
        n["turn"] += 1
        if last.startswith(("[MENTOR", "[WRAP UP]")):
            notes.append((n["turn"], last))
        coder_sees.append([str(m["content"]) for m in messages])
        if tool_choice == "none" or (hand_over_on_wrap_up and last.startswith("[WRAP UP]")) or n["turn"] == hand_over_at:
            return say("UNRESOLVED: large trees fail.")
        return {"content": "", "finish_reason": "tool_calls", "usage": usage, "tool_calls": [
            {"id": "b", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": f"echo {n['turn']}"})}}]}

    with tempfile.TemporaryDirectory() as td:
        out = asyncio.run(v16.run_v16_pipeline(
            instruction="Write f(x).", environment=Env(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=max_turns,
            auto_scale=True, triage_override=tt.TriageResult(tier=tier, needs_spikes=False, needs_provenance_audit=False, reason="t")))
        p = Path(td) / "second_brain_events.jsonl"
        ev = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    out["said"], out["coder_sees"], out["events"] = said, coder_sees, ev
    return out, checks, notes, [e for e in ev if e.get("role") == "mentor"]


class TestMentorStopsSpinning(unittest.TestCase):
    def test_two_failed_approaches_in_a_row_end_the_run(self) -> None:
        out, checks, notes, ev = go(["STUCK: solve small cases", "STUCK: work backwards", "STUCK: a third idea"])
        self.assertEqual([t.split("]")[0] for _, t in notes], ["[MENTOR — A NEW APPROACH", "[MENTOR — A NEW APPROACH", "[WRAP UP"])
        self.assertIn("solve small cases", notes[0][1])
        self.assertIn("work backwards", notes[1][1])
        self.assertNotIn("a third idea", notes[2][1])
        self.assertEqual([(e["verdict"], e["stuck_before"]) for e in ev], [("STUCK", 0), ("STUCK", 1), ("STUCK", 2), ("STUCK", 2)])      # asked twice at the end
        self.assertEqual(checks[2], checks[3])
        self.assertEqual((out["finished"], out["stopped_reason"], out["wrapped_up_at"]), (True, "", checks[2][0]))

    def test_the_second_answer_can_save_the_run(self) -> None:
        for second, before in (("PROGRESS: reorder the branches", 0), ("", 2)):
            out, checks, notes, ev = go(["STUCK: a", "STUCK: b", "STUCK: c", second, "PROGRESS"], max_turns=40)
            self.assertEqual((out["wrapped_up_at"], ev[4]["stuck_before"]), (0, before))
            self.assertEqual([t for _, t in notes if "reorder the branches" in t] != [], bool(second))
            self.assertFalse([1 for _, t in notes if "\nc\n" in t])          # the approach that came with the overruled verdict is not passed on

    def test_progress_sets_the_count_to_zero(self) -> None:
        out, _, notes, ev = go(["STUCK: a", "STUCK: b", "PROGRESS", "STUCK: c", "STUCK: d", "PROGRESS", "STUCK: e", "PROGRESS"], max_turns=70, hand_over_at=69)
        self.assertEqual([e["stuck_before"] for e in ev][:7], [0, 1, 2, 0, 1, 2, 0])
        self.assertEqual(out["wrapped_up_at"], 0)
        self.assertFalse([1 for _, t in notes if "[WRAP UP]" in t])

    def test_a_reply_without_a_verdict_changes_nothing_and_shows_as_an_error(self) -> None:
        out, checks, notes, ev = go(["STUCK: a", "", "Keep it up", "STUCK:", "STUCK: b", "STUCK: c"], max_turns=70)
        self.assertEqual([e["stuck_before"] for e in ev], [0, 1, 1, 1, 1, 2, 2])
        self.assertEqual(out["stage_counts"]["mentor"], {"ran": 7, "errors": 3})
        turns = [t for t, _ in checks]
        self.assertEqual((turns[1] == turns[2], turns[3] == turns[4], len(set(turns))), (True, True, 4))        # asked again at once, and only once
        self.assertFalse([1 for _, t in notes if "Keep it up" in t])
        self.assertTrue(out["wrapped_up_at"])

    def test_it_is_told_what_it_suggested_before(self) -> None:
        _, checks, _, _ = go(["STUCK: solve small cases", "STUCK: work backwards", "STUCK: x"])
        self.assertNotIn(crev.MENTOR_SUGGESTED, checks[0][1])
        self.assertTrue(checks[1][1].endswith("1. solve small cases"))
        self.assertTrue(checks[2][1].endswith("1. solve small cases\n2. work backwards"))

    def test_it_judges_the_turns_since_its_last_look(self) -> None:
        _, checks, _, _ = go(["PROGRESS"], max_turns=30)
        self.assertEqual([t for t, _ in checks[:3]], [3, 8, 13])        # the critic, at turn 6, does not push it back
        self.assertEqual([c.split("Judge the worker's last ")[1].split(" turns")[0] for _, c in checks[:3]], ["3", "5", "5"])

    def test_the_mentor_has_a_thinking_limit(self) -> None:
        seen = []

        def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=1.0, reasoning_budget_tokens=None):
            seen.append(reasoning_budget_tokens)
            return {"content": "PROGRESS", "finish_reason": "stop", "tool_calls": [], "usage": {}}
        for budget in (4096, 0):
            crev.run_cached_reviewer("http://127.0.0.1:9", "m", [{"role": "user", "content": "x"}], [], reason="m", role="mentor", chat_fn=chat, reasoning_budget=budget)
        self.assertEqual(seen, [4096, None])

    def test_the_loop_passes_the_limit_and_survives_a_failing_mentor(self) -> None:
        real, seen = crev.run_cached_reviewer, []

        def spy(*a, **k):
            if k.get("role") == "mentor":
                seen.append((k["reasoning_budget"], k["since_turns"]))
                if len(seen) in (1, 5):                       # the first look, and the second question before a wrap-up
                    raise OSError("engine gone")
            return real(*a, **k)
        crev.run_cached_reviewer = spy
        try:
            out, _, notes, ev = go(["STUCK: a", "STUCK: b", "STUCK: c", "PROGRESS"], max_turns=50)
        finally:
            crev.run_cached_reviewer = real
        self.assertEqual({b for b, _ in seen}, {tt.tier_plan_for("TIER_2_STANDARD").watcher_reasoning_budget})
        self.assertEqual(([e["stuck_before"] for e in ev if "verdict" in e][:4], out["wrapped_up_at"], out["stage_counts"]["mentor"]["errors"]), ([0, 1, 2, 2], 0, 2))

    def test_a_coder_that_ignores_the_wrap_up_is_stopped(self) -> None:
        out, checks, _, ev = go(["STUCK: a", "STUCK: b", "STUCK: c"], hand_over_on_wrap_up=False)
        self.assertEqual(out["turns"], out["wrapped_up_at"] + v16.WRAP_UP_TURNS)
        self.assertEqual((out["finished"], out["stopped_reason"], len(ev)), (False, "turn_limit", 4))      # and nobody advises it after the wrap-up
        self.assertEqual(out["final_content"], "UNRESOLVED: large trees fail.")

    def test_a_relay_after_the_wrap_up_keeps_it_and_sends_nobody_back_to_work(self) -> None:
        out, _, _, _ = go(["STUCK: a", "STUCK: b", "STUCK: c"], hand_over_on_wrap_up=False)
        at = out["wrapped_up_at"]
        out, _, _, _ = go(["STUCK: a", "STUCK: b", "STUCK: c"], hand_over_on_wrap_up=False, big_prompt_at=at + 4)
        self.assertEqual((out["wrapped_up_at"], out["stage_counts"]["relay"]["ran"], out["active_tier"], out["turns"]), (at, 1, "TIER_2_STANDARD", at + v16.WRAP_UP_TURNS))
        self.assertFalse([e for e in out["events"] if e["turn"] > at])
        after = out["coder_sees"][at + 4]                      # the first turn after the relay
        self.assertEqual([t for t in after if t.startswith("[WRAP UP]")], [v16.WRAP_UP_WHY["stuck"] + v16.WRAP_UP_NOTE + "6"])
        self.assertFalse([t for t in after if "PEER REVIEWER" in t or "AUTO-ESCALATION" in t])

    def test_no_fresh_start_after_the_wrap_up(self) -> None:
        out, _, _, _ = go(["STUCK: a", "STUCK: b", "STUCK: c"], hand_over_on_wrap_up=False, think=60_000, think_from=15)
        self.assertEqual(out["wrapped_up_at"], 13)
        self.assertFalse([t for t in out["said"] if "FRESH START" in t or "WRITE MARKDOWN ONLY" in t])

    def test_the_note_counts_the_turns_that_are_really_left(self) -> None:
        for limit, left in ((60, "10"), (17, "4")):
            out = go(["STUCK: a", "STUCK: b", "STUCK: c"], max_turns=limit, hand_over_on_wrap_up=False)[0]
            self.assertIn(v16.WRAP_UP_WHY["stuck"] + v16.WRAP_UP_NOTE + left, out["coder_sees"][-1])

    def test_leaving_the_fast_lane_starts_the_mentor_fresh(self) -> None:
        _, checks, _, _ = go(["PROGRESS"], tier="TIER_1_FAST", think=9000, max_turns=20)
        self.assertGreaterEqual(checks[0][0], 11)              # left at turn 8 with 72,000 thinking tokens behind it

    def test_heavy_thinking_brings_the_mentor_back_sooner(self) -> None:
        light, heavy = ([t for t, _ in go(["PROGRESS"], think=k, max_turns=40)[1]] for k in (0, 17000))
        self.assertEqual(light[:3], [3, 8, 13])
        self.assertTrue(heavy[2] < light[2] and all(b - a >= 3 for a, b in zip(heavy, heavy[1:])), heavy)

    def test_after_an_hour_one_confirmed_stuck_is_enough(self) -> None:
        real, late = v16._minutes_since, {"turns": 0}

        def clock(t0: float) -> float:                         # the hour is over from turn 10 on
            late["turns"] += 1
            return 61.0 if late["turns"] >= 10 else 5.0
        v16._minutes_since = clock
        try:
            out, checks, notes, ev = go(["PROGRESS", "PROGRESS", "STUCK: a"], hand_over_on_wrap_up=False)
            late["turns"] = 0
            fine = go(["PROGRESS"], max_turns=30)
        finally:
            v16._minutes_since = real
        self.assertEqual((out["wrapped_up_at"], out["wrap_up_why"], [t for t, _ in checks]), (10, "late", [3, 8, 10, 10]))      # at once, and asked twice
        self.assertIn(v16.WRAP_UP_WHY["late"], notes[-1][1])
        self.assertTrue("more than 60 minutes" in checks[2][1] and "more than" not in checks[1][1])
        self.assertEqual((fine[0]["wrapped_up_at"], [t for t, _ in fine[1]][:5]), (0, [3, 8, 10, 15, 20]))                      # a job that is moving goes on

    def test_a_failed_call_at_the_hour_is_made_up_at_once(self) -> None:
        real, clock, n = crev.run_cached_reviewer, v16._minutes_since, {"late": 0}

        def spy(*a, **k):
            if k.get("late_minutes"):
                n["late"] += 1
                if n["late"] == 1:
                    raise OSError("engine gone")
            return real(*a, **k)
        crev.run_cached_reviewer, v16._minutes_since = spy, lambda t0: 61.0
        try:
            out, checks, _, _ = go(["", "STUCK: a", "STUCK: b"])
        finally:
            crev.run_cached_reviewer, v16._minutes_since = real, clock
        self.assertEqual(([t for t, _ in checks], out["wrapped_up_at"]), ([4, 4, 4], 4))      # first (no verdict), again, sure

    def test_teds_rule_binds_plan_coder_and_critics(self) -> None:
        rule = p0.METHOD_RULE
        self.assertTrue(rule.startswith("Before you test a method, justify it for a critic."))
        for text in (v16.CODER_RULES, p0.PHASE0_WORKER_SYSTEM, p0.PHASE0_WORKER_COMPACT_SYSTEM):
            self.assertEqual(text.count(rule), 1)
        for text in (p0.PHASE0_CRITIC_SYSTEM, p0.PHASE0_CRITIC_COMPACT_SYSTEM):
            self.assertIn("left for the tests to settle, is a blocker", text)
        self.assertIn("5. **Justification:**", crev.REVIEWER_TAIL_PROMPT)

    def test_the_fast_lane_has_no_mentor(self) -> None:
        self.assertEqual(go(["STUCK: a"], tier="TIER_1_FAST", hand_over_at=6)[1], [])


if __name__ == "__main__":
    unittest.main()
