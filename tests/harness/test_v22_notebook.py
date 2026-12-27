#!/usr/bin/env python3
"""0.22.0: the coder's notebook (2026-12-25, step 1)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import notebook as nb  # noqa: E402
import tbench_shockwave_agent_v16 as v16  # noqa: E402
from test_v19_mentor import go  # noqa: E402

FACT = {"action": "write", "kind": "PROVEN", "text": "One direction of the rewriting always ends in the same form.", "how": "worked_out", "evidence": "No beginning is also an ending; 84 settings, 0 mismatches."}


class TestItems(unittest.TestCase):
    def test_an_item_says_how_it_is_known(self) -> None:
        b = nb.Notebook()
        self.assertEqual(b.call(FACT, 3), "Written as #1.")
        self.assertIn("worked it out, not run. No beginning", b.render())
        self.assertEqual(b.call({"action": "write", "kind": "OPEN", "text": "Is it fast enough?", "how": "assumed"}, 4), "Written as #2.")
        for change, word in (({"text": ""}, "text is empty"), ({"text": "x" * 1300}, "text has 1300"), ({"evidence": "x" * 1300}, "evidence 1300")):
            self.assertIn(word, b.call({**FACT, **change}, 4), change)
        self.assertEqual(len(b.items), 2)

    def test_a_gap_is_marked_and_the_item_is_kept(self) -> None:
        for change, word, shown in (({"evidence": " "}, "no evidence", "worked it out"), ({"kind": "METHOD"}, "stands as USEFUL", "#1 USEFUL"), ({"how": None}, "how you know it", "How known: NOT SAID.")):
            b = nb.Notebook()
            out = b.call({**FACT, **change}, 1)
            self.assertTrue(out.startswith("Written as #1. Still missing: "), out)
            self.assertIn(word, out)
            self.assertIn(shown, b.render())
        self.assertEqual(nb.NOTEBOOK_TOOL["function"]["parameters"]["properties"]["how"]["enum"], ["ran", "worked_out", "assumed"])

    def test_a_wrong_item_is_crossed_out_and_stays(self) -> None:
        b = nb.Notebook()
        b.call(FACT, 1)
        self.assertEqual(b.note("critic", 1, "Checked up to length 16, 0 mismatches.", 5), "")
        self.assertEqual(b.call({"action": "cross_out", "item": 1, "text": "Fails at length 17."}, 9), "#1 is crossed out.")
        for words in ("CROSSED OUT by coder", FACT["text"], "Note by critic, turn 5: Checked up to length 16", "Note by coder, turn 9: Fails at length 17."):
            self.assertIn(words, b.render())

    def test_odd_calls_change_nothing_and_say_so(self) -> None:
        b = nb.Notebook()
        for a in ({}, {"action": "erase"}, {"action": "note", "item": 7, "text": "x"}, {"action": "note", "item": "one", "text": "x"}, {"action": "cross_out", "item": True, "text": "x"}, {"action": "write"}):
            self.assertIn("NOT", b.call(a, 1), a)
        self.assertEqual(b.items, [])


    def test_a_number_as_a_model_writes_it(self) -> None:
        for n in (1, "1", "#1", 1.0, " 1 "):
            b = nb.Notebook()
            b.call(FACT, 1)
            self.assertIn("crossed out", b.call({"action": "cross_out", "item": n, "text": "wrong"}, 2), n)

    def test_long_notes_are_refused_and_half_characters_do_no_harm(self) -> None:
        b = nb.Notebook()
        b.call({**FACT, "text": "cut \ud83d here"}, 1)
        self.assertIn("1200 characters", b.call({"action": "note", "item": 1, "text": "x" * 5000}, 2))
        (b.render() + b.dump()).encode("utf-8")


class TestInARun(unittest.TestCase):
    def test_every_word_survives_a_memory_reset(self) -> None:
        many = {k: [{**FACT, "text": f"fact {k} " + "t" * 1100, "evidence": f"proof {k} " + "e" * 1100}] for k in range(1, 9)}      # 17,000 characters: over the limit of the notes
        out, *_ = go(["PROGRESS"], max_turns=12, big_prompt_at=9, writes=many)
        self.assertEqual(out["stage_counts"]["relay"]["ran"], 1)
        after = next(m for m in out["coder_sees"][-1] if "RELAY HANDOFF" in m)
        for k in range(1, 9):
            self.assertIn(f"fact {k} " + "t" * 1100, after)
            self.assertIn(f"proof {k} " + "e" * 1100, after)
        self.assertTrue(any("is carried over word for word" in s for s in out["said"]))

    def test_the_watchers_see_it(self) -> None:
        out, checks, *_ = go(["PROGRESS"], max_turns=8, writes={2: [FACT]})
        self.assertIn("The worker's notebook, as it stands now:\n#1 PROVEN [coder, turn 2]", checks[-1][1])
        out, *_ = go(["PROGRESS"], max_turns=12, big_prompt_at=9, writes={2: [FACT]})         # the critic looks before a memory reset
        critic = [s for s in out["said"] if s.startswith("[TEAMMATE")]
        self.assertTrue(critic)
        self.assertIn(FACT["text"], critic[-1])

    def test_it_starts_when_the_work_is_long_or_stuck(self) -> None:
        """2026-12-25: keep the existing wins. An ordinary task never hears of the notebook, and what is written unasked is not checked."""
        def starts(verdicts=("PROGRESS",), **kw):
            out, *_ = go(list(verdicts), **kw)
            return out, next((k for k, seen in enumerate(out["coder_sees"], 1) if any(m == v16.NOTEBOOK_STARTS for m in seen)), 0)
        out, at = starts(max_turns=v16.NOTEBOOK_FROM - 1, writes={2: [FACT]})
        self.assertEqual((at, out["stage_counts"]["checks"]["ran"]), (0, 0))
        self.assertFalse(any("Keep the notebook" in m for seen in out["coder_sees"] for m in seen))
        self.assertEqual(starts(max_turns=20, hand_over_at=12, writes={2: [FACT]})[0]["turns"], 12)           # and nobody waits for a check
        out, at = starts(max_turns=v16.NOTEBOOK_FROM + 10, writes={2: [FACT]})
        self.assertEqual((at, out["stage_counts"]["checks"]["ran"]), (v16.NOTEBOOK_FROM, 1))                   # from then on the older items are checked too
        self.assertEqual(sum(m.count("Keep the notebook") for m in out["coder_sees"][-1]), 2)                  # once in the task message, once as news
        out, at = starts(["STUCK: another way", "PROGRESS"], max_turns=20)
        self.assertEqual(at, next(k for k, seen in enumerate(out["coder_sees"], 1) if any("A NEW APPROACH" in m for m in seen)))
        out, at = starts(max_turns=20, big_prompt_at=9)
        self.assertEqual((at, "Keep the notebook" in out["coder_sees"][-1][1]), (10, True))                    # after a memory reset
        self.assertEqual(starts(max_turns=7, tier="TIER_1_FAST")[1], 0)

    def test_one_reminder_for_each_quiet_stretch(self) -> None:
        def reminders(**kw) -> list[str]:
            return [m for m in go(["PROGRESS"], **kw)[0]["coder_sees"][-1] if "[NOTEBOOK] Nothing new" in m]
        long = v16.NOTEBOOK_FROM + 30
        self.assertEqual(len(reminders(max_turns=long)), 1)
        self.assertEqual(len(reminders(max_turns=long, writes={v16.NOTEBOOK_FROM + 15: [FACT]})), 2)
        self.assertIn("for 6 turns", reminders(max_turns=long)[0])
        self.assertEqual(reminders(max_turns=v16.NOTEBOOK_FROM + 5), [])
        self.assertEqual(reminders(max_turns=v16.NOTEBOOK_FROM + 9), [])               # not in the last turns

    def test_a_broken_note_does_not_end_the_run(self) -> None:
        out, *_ = go(["PROGRESS"], max_turns=6, writes={2: [{**FACT, "text": "cut \ud83d here"}, {"action": 5}, {"kind": ["x"], "action": "write"}]})
        self.assertEqual(len(json.loads(out["saved"]["notebook.json"])), 1)

    def test_it_is_saved_with_the_checkpoints(self) -> None:
        out, *_ = go(["PROGRESS"], max_turns=8, writes={1: [FACT]})
        self.assertEqual(json.loads(out["saved"]["notebook.json"])[0]["text"], FACT["text"])
        cks = [v for k, v in out["saved"].items() if k.startswith("messages_ckpt")]
        self.assertTrue(cks)
        self.assertTrue(all(json.loads(v)["notebook"][0]["text"] == FACT["text"] for v in cks))


if __name__ == "__main__":
    unittest.main()
