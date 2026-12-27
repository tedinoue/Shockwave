#!/usr/bin/env python3
"""0.22.0: the critic checks every item of the notebook (2026-12-25, step 2)."""
from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import notebook_critic as nc  # noqa: E402
import tbench_shockwave_agent_v16 as v16  # noqa: E402
from test_v19_mentor import go  # noqa: E402


def item(text: str, **kw) -> dict:
    return {"action": "write", "kind": "WORKS", "text": text, "how": "ran", "evidence": "N up to 14, 0 failures", **kw}


def says(verdict: str, note: str = "ran it", **kw):
    return lambda it, k: ("submit_check", {"verdict": verdict, "note": note, **kw}) if k else ("bash", {"command": "python3 try.py"})


class TestInARun(unittest.TestCase):
    def setUp(self) -> None:            # the notebook is on from the first turn; when it starts by itself: test_v22_notebook.py
        self.addCleanup(setattr, v16, "NOTEBOOK_FROM", v16.NOTEBOOK_FROM)
        v16.NOTEBOOK_FROM = 0

    def test_every_claim_is_checked_once_and_the_result_reaches_the_coder(self) -> None:
        asked = []

        def critic(it, k):
            if not k:
                asked.append(it.split("CHECK\n")[1])
            return says("REFUTED", "N=16 breaks it: 0110 / 1001")(it, k) if "wrong one" in it else says("CERTIFIED")(it, k)
        out, *_ = go(["PROGRESS"], max_turns=20, critic_says=critic,
                     writes={2: [item("a wrong one"), item("a right one"), item("a question", kind="OPEN", how="assumed")], 3: [{"action": "cross_out", "item": 2, "text": "no use"}]})
        self.assertEqual(sorted(a.split("\n")[0] for a in asked), ["WORKS: a right one", "WORKS: a wrong one"])
        told = [m for m in out["coder_sees"][-1] if m.startswith("[CRITIC — CHECKED")]
        self.assertEqual([m for m in told if "#1" in m], ["[CRITIC — CHECKED #1: REFUTED] N=16 breaks it: 0110 / 1001\nCross it out, or show with a run why the critic is wrong. Do not build on it meanwhile."])
        self.assertEqual(out["stage_counts"]["checks"], {"ran": 2, "errors": 0})
        saved = json.loads(out["saved"]["notebook.json"])
        self.assertEqual([(i["check"] or {}).get("verdict") for i in saved], ["REFUTED", "CERTIFIED", None])

    def test_the_mentor_reads_the_verdicts(self) -> None:
        _, checks, *_ = go(["PROGRESS"], max_turns=12, writes={1: [item("x")]}, critic_says=says("HOLDS SO FAR", "sizes to 16", not_covered="N above 16"))
        self.assertIn("HOLDS SO FAR. sizes to 16 Not covered: N above 16", checks[-1][1])

    def test_nothing_is_handed_over_before_the_checks_are_done(self) -> None:
        def slow(verdict):
            def f(it, k):
                time.sleep(0.4)
                return says(verdict)(it, k)
            return f
        out, *_ = go(["PROGRESS"], max_turns=20, hand_over_at=3, writes={2: [item("x")]}, critic_says=slow("REFUTED"))
        self.assertGreater(out["turns"], 3)                                  # it was sent back with the result
        self.assertTrue(any("CHECKED #1: REFUTED" in m for m in out["coder_sees"][3]))
        for verdict in ("CERTIFIED", "HOLDS SO FAR"):
            out, *_ = go(["PROGRESS"], max_turns=20, hand_over_at=3, writes={2: [item("x")]}, critic_says=slow(verdict))
            self.assertEqual((out["turns"], out["finished"], out["stage_counts"]["checks"]["ran"]), (3, True, 1), verdict)

    def test_the_callers_test_comes_after_the_checks_and_replaces_those_of_what_works(self) -> None:
        """2026-12-25. A caller's test at the hand-over: "it works" is its job, a claim that others build on is still checked, and before the test."""
        order, asked = [], []

        def critic(it, k):
            if not k:
                asked.append(it.split("CHECK\n")[1].split("\n")[0])
            else:
                time.sleep(0.3)
                order.append("check")
            return says("CERTIFIED")(it, k)

        async def test():
            order.append("test")
            return "two of the tests fail" if order.count("test") == 1 else ""
        out, *_ = go(["PROGRESS"], max_turns=20, always_hand_over_from=3, critic_says=critic, hand_over_test=test,
                     writes={2: [item("my program"), item("no faster way", kind="RULED OUT")]})
        self.assertEqual((asked, order), (["RULED OUT: no faster way"], ["check", "test", "test"]))
        self.assertTrue(out["finished"])
        self.assertTrue(any(m.startswith("two of the tests fail") for m in out["coder_sees"][-1]))

    def test_a_mentor_that_always_has_a_hint_does_not_keep_the_work_from_its_test(self) -> None:
        tested = []

        async def test():                       # critic and mentor look from the first failed test on
            tested.append(1)
            return "a test fails" if len(tested) == 1 else ""
        out, *_ = go(["PROGRESS: one more idea"], max_turns=60, always_hand_over_from=3, hand_over_test=test)
        self.assertTrue(out["finished"] and len(tested) == 2)

    def test_hints_that_come_with_every_hand_over_send_it_back_only_so_often(self) -> None:
        """The coder works on after each hint and hands over again just when the next one is on its way. Without the limit it would never come to an end."""
        out, *_ = go(["PROGRESS: one more idea"], max_turns=60, hand_over_at=[*range(9, 60, 5)])
        self.assertEqual((out["finished"], out["turns"]), (True, 9 + 5 * v16.SENT_BACK))        # the mentor looks at turns 3, 8, 13 and so on

    def test_no_hint_delays_the_callers_test(self) -> None:
        tested = []

        async def test():
            tested.append(1)
            return "a test fails" if len(tested) == 1 else ""
        out, *_ = go(["PROGRESS: one more idea"], max_turns=60, hand_over_at=[4, *range(11, 60, 5)], hand_over_test=test)
        self.assertEqual((out["finished"], out["turns"], len(tested)), (True, 11, 2))

    def test_two_at_a_time_and_the_coder_goes_on(self) -> None:
        now, most, lock = [0], [0], threading.Lock()

        def critic(it, k):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.1)
            with lock:
                now[0] -= 1
            return says("CERTIFIED")(it, k)
        out, *_ = go(["PROGRESS"], max_turns=40, critic_says=critic, writes={1: [item(f"fact {k}") for k in range(6)]})
        self.assertEqual((most[0], out["stage_counts"]["checks"]["ran"]), (2, 6))

    def test_a_coder_that_writes_a_new_claim_each_time_is_not_sent_back_for_ever(self) -> None:
        real = v16._nb.Notebook.to_check
        try:                                                    # one more unchecked claim at every look
            def grow(b):
                if b.items and not real(b) and len(b.items) < 50:
                    b.write("coder", "WORKS", f"claim {len(b.items)}", "ran", "x")
                return real(b)
            v16._nb.Notebook.to_check = grow
            out, *_ = go(["PROGRESS"], max_turns=60, writes={1: [item("x")]}, critic_says=says("REFUTED"), always_hand_over_from=2)
        finally:
            v16._nb.Notebook.to_check = real
        self.assertEqual((out["finished"], out["turns"] <= 2 + v16.SENT_BACK), (True, True), out["turns"])

    def test_a_check_that_breaks_is_not_repeated_and_ends_nothing(self) -> None:
        n = []

        def critic(it, k):
            n.append(1)
            raise OSError("engine gone")
        out, *_ = go(["PROGRESS"], max_turns=10, hand_over_at=9, critic_says=critic, writes={1: [item("x")]})
        self.assertEqual((len(n), out["finished"], out["stage_counts"]["checks"]), (1, True, {"ran": 1, "errors": 1}))
        self.assertTrue([e for e in out["events"] if e["role"] == "critic_check" and "engine gone" in e["error"]])

    def test_the_fast_lane_has_no_checks(self) -> None:
        out, *_ = go(["PROGRESS"], max_turns=7, tier="TIER_1_FAST", writes={1: [item("x")]})
        self.assertEqual(out["stage_counts"]["checks"]["ran"], 0)


class TestOneCheck(unittest.TestCase):
    def run_it(self, replies: list[tuple[str, dict] | str]):
        ran, choices = [], []
        self.ran = ran

        class Env:
            async def exec(self, cmd, timeout_sec=0):
                ran.append((cmd, timeout_sec))
                return SimpleNamespace(return_code=0, stdout="ok " * 9000, stderr="")

        def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=1.0, reasoning_effort=None, reasoning_budget_tokens=None):
            choices.append(tool_choice)
            r = replies[min(len(choices), len(replies)) - 1]
            if isinstance(r, str):
                return {"content": r, "tool_calls": [], "usage": {}}
            if isinstance(r, Exception):
                raise r
            return {"content": "", "usage": {"completion_tokens": 5}, "reasoning_content": "hm", "tool_calls": [
                {"id": f"c{k}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for k, (n, a) in enumerate(r if isinstance(r, list) else [r])]}
        r = asyncio.run(nc.check_item(item="WORKS: x", number=4, instruction="Write f.", environment=Env(), chat_fn=chat, base_url="u", model="m", effort="high"))
        return r, ran, choices

    def test_commands_run_in_its_own_folder_and_have_a_limit(self) -> None:
        bash = ("bash", {"command": "echo 'it''s' > a; cat a"})
        r, ran, choices = self.run_it([bash] * nc.MAX_COMMANDS + [("submit_check", {"verdict": "REFUTED", "note": "n=16"})])
        self.assertEqual((len(ran), r["commands"], r["verdict"]), (nc.MAX_COMMANDS + 1, nc.MAX_COMMANDS, "REFUTED"))
        self.assertIn("rm -rf /tmp/critic_4", ran.pop()[0])                    # and it cleans up behind itself
        self.assertTrue(all("/tmp/critic_4" in c and "nice -n 19" in c and s == nc.COMMAND_SECONDS for c, s in ran))
        self.assertEqual((choices[0], choices[-1]), ("auto", nc.SUBMIT))       # after the last command only the result is possible

    def test_only_a_clear_verdict_is_taken(self) -> None:
        r, _, choices = self.run_it([("bash", {"command": "ls"}), "It looks fine to me.", ("submit_check", {"verdict": "CONFIRMED", "note": "x"}), ("submit_check", {"verdict": "HOLDS SO FAR", "note": ""}),
                                     ("submit_check", {"verdict": "HOLDS SO FAR", "note": "sizes to 16"})])
        self.assertEqual((r["verdict"], r["note"], len(choices)), ("HOLDS SO FAR", "sizes to 16", 5))
        for replies, error in ((["I am not sure."], RuntimeError), ([("bash", {"command": "ls"}), OSError("engine gone")], OSError)):
            with self.assertRaises(error):
                self.run_it(replies)
            self.assertIn("rm -rf /tmp/critic_4", self.ran[-1][0])             # a check that breaks cleans up as well

    def test_no_verdict_without_an_output_that_was_read(self) -> None:
        sure = ("submit_check", {"verdict": "CERTIFIED", "note": "clear"})
        r, ran, choices = self.run_it([sure, ("bash", {"command": "python3 a.py"}), sure])
        self.assertEqual((r["commands"], len(choices)), (1, 3))                 # nothing had been run at the first one
        r, ran, choices = self.run_it([[("bash", {"command": "python3 a.py"}), sure], sure])
        self.assertEqual((r["commands"], len(choices)), (1, 2))                 # called together with the command: not taken
        r, *_ = self.run_it([("submit_check", {"verdict": "NOT SETTLED", "note": "no idea"})])
        self.assertEqual(r["commands"], 0)
        r, ran, _ = self.run_it([("python", {"code": "1"}), ("bash", {}), ("bash", {"command": "ls"}), sure])
        self.assertEqual(r["commands"], 1)                                      # a call that is no command costs none

    def test_ted_1225(self) -> None:
        self.assertIn("nothing about the others", nc.SYSTEM)
        self.assertIn("This is not proof.", nc.to_coder(1, {"verdict": "HOLDS SO FAR", "note": "n", "not_covered": "", "should_read": ""}))


if __name__ == "__main__":
    unittest.main()
