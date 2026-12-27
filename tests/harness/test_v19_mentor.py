#!/usr/bin/env python3
"""0.20.0: the mentor judges progress, the code counts; two failed new approaches in a row, or an hour without a justified method, end the run (2026-12-24)."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import cached_reviewer as crev  # noqa: E402
import phase0_spec_gate as p0  # noqa: E402
import task_triage as tt  # noqa: E402
import tbench_shockwave_agent_v16 as v16  # noqa: E402


class Env:
    async def exec(self, cmd: str, cwd: str | None = None, timeout_sec: int = 120) -> SimpleNamespace:
        return SimpleNamespace(return_code=0, stdout="" if "NOTHING_CHANGED" in cmd else "OK\n", stderr="")


def go(verdicts: list[str], *, think: int = 0, tier: str = "TIER_2_STANDARD", max_turns: int = 60, hand_over_on_wrap_up: bool = True, hand_over_at: int | range = 0,
       big_prompt_at: int = 0, think_from: int = 0, notebook: str = "# Notebook", writes: dict[int, list[dict]] | None = None, late_from: int = 0,
       fail_from: int = 0, critic_says=None, always_hand_over_from: int = 0, hand_over_test=None):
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
        if sys_p.startswith("You are the critic in a team"):           # the check of a notebook item; critic_says(item, how many calls so far) -> name and arguments of its tool call
            name, a = (critic_says or (lambda item, k: ("submit_check", {"verdict": "CERTIFIED", "note": "ran them all"}) if k else ("bash", {"command": "echo ok"})))(str(messages[1]["content"]), sum(m["role"] == "assistant" for m in messages))
            return {"content": "", "finish_reason": "tool_calls", "usage": usage, "tool_calls": [{"id": "c", "type": "function", "function": {"name": name, "arguments": json.dumps(a)}}]}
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
        if fail_from and n["turn"] + 1 >= fail_from:
            raise OSError("engine gone")
        time.sleep(0.01)      # the coder takes longer than a watcher: a look that started after turn n is done when turn n + 1 ends
        n["turn"] += 1
        fresh = [str(m["content"]) for m in messages[len(messages) - next((k for k, m in enumerate(reversed(messages)) if m["role"] != "user"), len(messages)):]]
        notes.extend((n["turn"], x) for x in fresh if x.startswith(("[MENTOR", "[WRAP UP]")))
        coder_sees.append([str(m["content"]) for m in messages])
        if tool_choice == "none" or (hand_over_on_wrap_up and last.startswith("[WRAP UP]")) or n["turn"] in (hand_over_at if isinstance(hand_over_at, (range, list)) else (hand_over_at,)) or 0 < always_hand_over_from <= n["turn"]:
            return say("UNRESOLVED: large trees fail.")
        return {"content": "", "finish_reason": "tool_calls", "usage": usage, "tool_calls": [
            {"id": f"n{k}", "type": "function", "function": {"name": "notebook", "arguments": json.dumps(w)}} for k, w in enumerate((writes or {}).get(n["turn"], []))] + [
            {"id": "b", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": f"echo {n['turn']}"})}}]}

    clock = v16._minutes_since
    if late_from:                                              # the hour is over from this turn on
        v16._minutes_since = lambda t0: 61.0 if n["turn"] >= late_from else 5.0
    with tempfile.TemporaryDirectory() as td:
        out = asyncio.run(v16.run_v16_pipeline(hand_over_test=hand_over_test, 
            instruction="Write f(x).", environment=Env(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=max_turns,
            auto_scale=True, triage_override=tt.TriageResult(tier=tier, needs_spikes=False, needs_provenance_audit=False, reason="t")))
        v16._minutes_since = clock
        p = Path(td) / "second_brain_events.jsonl"
        ev = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        out["saved"] = {f.name: f.read_text() for f in Path(td).glob("*.json")}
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
        self.assertEqual([e["reason"].split(":step")[0] for e in ev], ["mentor", "mentor", "mentor", "mentor:confirm"])
        self.assertEqual((out["finished"], out["stopped_reason"], out["wrapped_up_at"]), (True, "", 14))      # it looked after turn 13, the coder went on, the second look was after 14

    def test_the_second_answer_can_save_the_run(self) -> None:
        for second, before in (("PROGRESS: reorder the branches", 0), ("", 2)):
            out, checks, notes, ev = go(["STUCK: a", "STUCK: b", "STUCK: c", second, "PROGRESS"], max_turns=40)
            self.assertEqual((out["wrapped_up_at"], ev[4]["stuck_before"]), (0, before))
            self.assertEqual([t for _, t in notes if "reorder the branches" in t] != [], bool(second))
            self.assertTrue([1 for _, t in notes if "\nc\n" in t])           # what the overruled look saw is passed on all the same

    def test_progress_sets_the_count_to_zero(self) -> None:
        out, _, notes, ev = go(["STUCK: a", "STUCK: b", "PROGRESS", "STUCK: c", "STUCK: d", "PROGRESS", "STUCK: e", "PROGRESS"], max_turns=70, hand_over_at=69)
        self.assertEqual([e["stuck_before"] for e in ev][:7], [0, 1, 2, 0, 1, 2, 0])
        self.assertEqual(out["wrapped_up_at"], 0)
        self.assertFalse([1 for _, t in notes if "[WRAP UP]" in t])

    def test_a_reply_without_a_verdict_changes_nothing_and_shows_as_an_error(self) -> None:
        out, checks, notes, ev = go(["STUCK: a", "", "Keep it up", "STUCK:", "STUCK: b", "STUCK: c"], max_turns=70)
        self.assertEqual([e["stuck_before"] for e in ev], [0, 1, 1, 1, 1, 2, 2])
        self.assertEqual(out["stage_counts"]["mentor"], {"ran": 7, "errors": 3})
        turns = [e["turn"] for e in ev]
        self.assertEqual((turns[1] == turns[2], turns[3] == turns[4]), (True, True))        # asked again at once, and only once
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
        out, _, _, _ = go(["STUCK: a", "STUCK: b", "STUCK: c"], hand_over_on_wrap_up=False, think=60_000, think_from=16)
        self.assertEqual(out["wrapped_up_at"], 14)
        self.assertFalse([t for t in out["said"] if "FRESH START" in t or "WRITE MARKDOWN ONLY" in t])

    def test_the_note_counts_the_turns_that_are_really_left(self) -> None:
        for limit, left in ((60, "10"), (18, "4")):
            out = go(["STUCK: a", "STUCK: b", "STUCK: c"], max_turns=limit, hand_over_on_wrap_up=False)[0]
            self.assertIn(v16.WRAP_UP_WHY["stuck"] + v16.WRAP_UP_NOTE + left, out["coder_sees"][-1])

    def test_leaving_the_fast_lane_starts_the_mentor_fresh(self) -> None:
        with unittest.mock.patch.object(v16, "TROUBLE_LONG_REPLY", 5):
            _, checks, _, _ = go(["PROGRESS"], tier="TIER_1_FAST", think=9000, max_turns=20)
        self.assertGreaterEqual(checks[0][0], 4)               # left at turn 1: what it thought until then does not count

    def test_heavy_thinking_brings_the_mentor_back_sooner(self) -> None:
        light, heavy = ([t for t, _ in go(["PROGRESS"], think=k, max_turns=40)[1]] for k in (0, 17000))
        self.assertEqual(light[:3], [3, 8, 13])
        self.assertTrue(heavy[2] < light[2] and all(b - a >= 3 for a, b in zip(heavy, heavy[1:])), heavy)

    def test_after_an_hour_one_confirmed_stuck_is_enough(self) -> None:
        out, checks, notes, ev = go(["PROGRESS", "PROGRESS", "STUCK: a"], hand_over_on_wrap_up=False, late_from=10)
        fine = go(["PROGRESS"], max_turns=30, late_from=10)
        self.assertEqual((out["wrapped_up_at"], out["wrap_up_why"], [e["turn"] for e in ev]), (11, "late", [3, 8, 10, 11]))      # at once, and asked again about the newest work
        self.assertIn(v16.WRAP_UP_WHY["late"], notes[-1][1])
        self.assertTrue("more than 60 minutes" in checks[2][1] and "more than" not in checks[1][1])
        self.assertEqual((fine[0]["wrapped_up_at"], [e["turn"] for e in fine[3]][:5]), (0, [3, 8, 10, 15, 20]))                      # a job that is moving goes on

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
        self.assertEqual(([t for t, _ in checks], out["wrapped_up_at"]), ([5, 5, 6], 6))      # the look after turn 3 failed, which shows at turn 5: first (no verdict), again, sure

    def test_teds_rule_binds_plan_coder_and_critics(self) -> None:
        rule = p0.METHOD_RULE
        self.assertTrue(rule.startswith("Before you test a method, justify it for a critic."))
        for text in (v16.CODER_RULES, p0.PHASE0_WORKER_SYSTEM, p0.PHASE0_WORKER_COMPACT_SYSTEM):
            self.assertEqual(text.count(rule), 1)
        for text in (p0.PHASE0_CRITIC_SYSTEM, p0.PHASE0_CRITIC_COMPACT_SYSTEM):
            self.assertIn("left for the tests to settle, is a blocker", text)
        self.assertIn("5. **Justification:**", crev.REVIEWER_TAIL_PROMPT)

    def test_each_command_records_its_time(self) -> None:
        trace = json.loads(go(["PROGRESS"], max_turns=4)[0]["saved"]["shockwave_trace.json"])
        calls = [c for s in trace["steps" if "steps" in trace else "trace"] for c in s["tool_calls"] if c["name"] == "bash"]
        self.assertTrue(calls and all(isinstance(c["s"], float) and c["s"] >= 0 for c in calls), calls[:2])

    def test_the_fast_lane_has_no_mentor(self) -> None:
        self.assertEqual(go(["STUCK: a"], tier="TIER_1_FAST", hand_over_at=6)[1], [])


class TestTheCoderDoesNotWait(unittest.TestCase):
    """2026-12-25: the critic and the mentor run beside the coder."""

    def slow(self, seconds: float, role: str, fail: str = "", **kw):
        """Looks of this role take so long; a look whose reason holds `fail` breaks."""
        real, spans = crev.run_cached_reviewer, []

        def spy(*a, **k):
            t0 = time.monotonic()
            if k.get("role") == role:
                time.sleep(seconds)
            if fail and fail in k["reason"]:
                raise OSError("engine gone")
            r = real(*a, **k)
            spans.append((k.get("role"), k["reason"], t0, time.monotonic()))
            return r
        crev.run_cached_reviewer = spy
        try:
            t0 = time.monotonic()
            res = go(**kw)
            return res, spans, time.monotonic() - t0
        finally:
            crev.run_cached_reviewer = real

    def test_the_coder_works_on_while_the_mentor_thinks(self) -> None:
        (out, checks, notes, ev), _, _ = self.slow(0.15, "mentor", verdicts=["PROGRESS: check the odd case"], max_turns=30)
        at, text = notes[0]
        self.assertGreater(at, 6)                                          # looked after turn 3; the coder took several steps meanwhile
        self.assertIn(f"It saw your work up to turn 3; now is turn {at - 1}.", text)
        self.assertIn("check the odd case", text)

    def test_it_waits_before_it_hands_over(self) -> None:
        (out, _, notes, _), _, _ = self.slow(0.3, "mentor", verdicts=["PROGRESS: the empty input fails"], max_turns=30, hand_over_at=5)
        self.assertIn("the empty input fails", notes[0][1])
        self.assertEqual((notes[0][0], out["turns"] > 5), (6, True))         # not lost, and it could still act on it

    def test_a_silent_look_does_not_hold_up_the_hand_over(self) -> None:
        (out, _, notes, _), _, _ = self.slow(0.1, "mentor", verdicts=["PROGRESS"], max_turns=30, hand_over_at=4)
        self.assertEqual((out["turns"], out["finished"], notes), (4, True, []))

    def test_two_looks_of_the_same_kind_never_overlap(self) -> None:
        _, spans, _ = self.slow(0.12, "mentor", verdicts=["PROGRESS"], max_turns=40)
        m = [s for s in spans if s[0] == "mentor"]
        self.assertTrue(len(m) >= 2 and all(b[2] >= a[3] for a, b in zip(m, m[1:])))

    def test_no_look_is_cut_off_at_the_end(self) -> None:
        (out, _, _, ev), spans, _ = self.slow(0.4, "mentor", verdicts=["PROGRESS: late"], max_turns=6, hand_over_on_wrap_up=False)
        self.assertEqual(len([s for s in spans if s[0] == "mentor"]), len(ev))
        self.assertGreaterEqual(len(ev), 1)

    def test_a_slow_critic_does_not_keep_the_mentor_away(self) -> None:
        (_, _, _, ev), _, _ = self.slow(0.6, "critic", verdicts=["PROGRESS"], max_turns=40)
        self.assertGreaterEqual(len({e["turn"] for e in ev}), 6)

    def test_a_second_look_that_breaks_ends_nothing_and_loses_nothing(self) -> None:
        (out, _, notes, _), _, _ = self.slow(0, "mentor", fail="mentor:confirm", verdicts=["STUCK: a", "STUCK: b", "STUCK: the third idea", "PROGRESS"], max_turns=30)
        self.assertEqual(out["wrapped_up_at"], 0)
        self.assertTrue([1 for _, x in notes if "the third idea" in x])
        self.assertTrue([e for e in out["events"] if e.get("error") and e["reason"].startswith("mentor:confirm")])

    def test_only_two_answers_to_the_question_of_the_hour_end_a_run_by_the_hour(self) -> None:
        # it starts at turn 3 and is asked the ordinary question; the hour passes while it thinks
        (out, _, notes, ev), _, _ = self.slow(0.15, "mentor", verdicts=["STUCK: a", "PROGRESS"], max_turns=30, late_from=5)
        self.assertEqual((out["wrapped_up_at"], ev[1]["reason"].split(":step")[0]), (0, "mentor"))
        self.assertIn("NEW APPROACH", notes[0][1])

    def test_a_coder_that_hands_over_is_not_told_to_wrap_up(self) -> None:
        (out, _, notes, _), _, _ = self.slow(0.2, "mentor", verdicts=["STUCK: a", "STUCK: b", "STUCK: c", "PROGRESS"], max_turns=60, hand_over_at=14, late_from=1)
        self.assertFalse([x for _, x in notes if "[WRAP UP]" in x and out["wrapped_up_at"] == 14])

    def test_a_run_that_breaks_leaves_no_look_behind(self) -> None:
        open_looks = []
        real = crev.run_cached_reviewer

        def spy(*a, **k):
            open_looks.append(1)
            time.sleep(0.5)
            try:
                return real(*a, **k)
            finally:
                open_looks.pop()
        crev.run_cached_reviewer = spy
        try:
            with self.assertRaises(RuntimeError):
                go(["PROGRESS"], max_turns=12, fail_from=4)
            self.assertEqual(open_looks, [])
        finally:
            crev.run_cached_reviewer = real

    def test_a_critic_that_does_the_coders_job_is_asked_again_once(self) -> None:
        r = lambda slip: crev.ReviewerResult(True, "x", False, "" if slip else "Line 3 is wrong.", 0, 0, 0, 0, 0.0, 1 if slip else 0, role_slip=slip)      # noqa: E731
        real, n = crev.run_cached_reviewer, []

        def spy(*a, **k):
            if k.get("role") == "critic":
                n.append(k["reason"])
                return r(len(n) == 1)
            return real(*a, **k)
        crev.run_cached_reviewer = spy
        try:
            out, *_ = go(["PROGRESS"], max_turns=12)
        finally:
            crev.run_cached_reviewer = real
        self.assertTrue(n[1].endswith(":again"), n)
        self.assertTrue(any("Line 3 is wrong." in m for m in out["coder_sees"][-1]))

    def looks(self, *replies):
        """A run in which the critic answers like this, one after the other: (text, length of its thinking). -> what each look was asked, what the coder read."""
        real, asked = crev.run_cached_reviewer, []

        def spy(*a, **k):
            if k.get("role") != "critic":
                return real(*a, **k)
            text, thought = replies[min(len(asked), len(replies) - 1)]
            asked.append((k["reason"], k.get("job")))
            return crev.ReviewerResult(True, "x", text == "PASS", "" if text == "PASS" else text, 0, 0, 0, 0, 0.0, 0, thinking_chars=thought)
        crev.run_cached_reviewer = spy
        try:
            out, *_ = go(["PROGRESS"], max_turns=12)
        finally:
            crev.run_cached_reviewer = real
        return asked, out["coder_sees"][-1]

    def test_a_pass_without_thinking_is_asked_again_and_what_it_finds_then_reaches_the_coder(self) -> None:
        asked, sees = self.looks(("PASS", 0), ("Line 3 is wrong.", 900))
        self.assertTrue(asked[1][0].endswith(":no_thinking"), asked)
        self.assertTrue(asked[0][1] and asked[0][1] == asked[1][1])                       # the job text, both times
        self.assertTrue(any("Line 3 is wrong." in m for m in sees))
        self.assertFalse(any("PASS: no findings." in m for m in sees))

    def test_it_is_asked_again_once_and_a_second_pass_without_thinking_tells_the_coder_nothing(self) -> None:
        asked, sees = self.looks(("PASS", 0))
        reasons = [r for r, _ in asked]
        self.assertTrue(len(reasons) >= 2 and all(b.endswith(":no_thinking") != a.endswith(":no_thinking") for a, b in zip(reasons, reasons[1:])), reasons)
        self.assertFalse(any("PASS: no findings." in m for m in sees))

    def test_a_pass_it_thought_about_counts_and_is_not_asked_again(self) -> None:
        asked, sees = self.looks(("PASS", 900))
        self.assertFalse(any(r.endswith(":no_thinking") for r, _ in asked))
        self.assertTrue(any("PASS: no findings." in m for m in sees))


if __name__ == "__main__":
    unittest.main()
