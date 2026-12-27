#!/usr/bin/env python3
"""v0.17: no final check by a model, broken and empty replies, and a hand-over that changed nothing."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[2] / "shockwave" / "harness"
sys.path.insert(0, str(HERE))
import task_triage as tt
import tbench_shockwave_agent_v16 as v16
import unified_432_runner as u

USAGE = {"prompt_tokens": 100, "completion_tokens": 10}
FAST = tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="test")


def say(text: str, finish: str = "stop") -> dict:
    return {"content": text, "finish_reason": finish, "tool_calls": [], "usage": dict(USAGE)}


def run_bash(cmd: str) -> dict:
    return {"content": "", "finish_reason": "tool_calls", "usage": dict(USAGE),
            "tool_calls": [{"id": "b", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}}]}


class Env:
    """Answers the "did nothing change" check with `changed`; everything else is OK."""
    def __init__(self, changed: str = "") -> None:
        self.changed = changed

    async def exec(self, cmd: str, cwd: str | None = None, timeout_sec: int = 120) -> SimpleNamespace:
        out = self.changed if "NOTHING_CHANGED" in cmd else "OK\n"
        return SimpleNamespace(return_code=0, stdout=out, stderr="")


def pipeline(replies: list[dict], env: Env | None = None, max_turns: int = 10) -> tuple[dict, list[str], int]:
    asked: list[str] = []
    n = {"calls": 0}

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
        asked.append(str(messages[-1]["content"]))
        n["calls"] += 1
        return replies[min(n["calls"], len(replies)) - 1]

    with tempfile.TemporaryDirectory() as td:
        out = asyncio.run(v16.run_v16_pipeline(
            instruction="Write f(x).", environment=env or Env(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td),
            max_turns=max_turns, auto_scale=True, triage_override=FAST))
    return out, asked, n["calls"]


class TestHandOver(unittest.TestCase):
    def test_the_hand_over_ends_the_run(self) -> None:
        out, _, calls = pipeline([run_bash("echo x"), say("Done.")])
        self.assertEqual((out["finished"], out["stopped_reason"], calls), (True, "", 2))
        self.assertNotIn("verified", out)

    def test_empty_hand_over_is_asked_twice_then_not_finished(self) -> None:
        out, asked, calls = pipeline([run_bash("echo x"), say("")])
        self.assertEqual((out["finished"], out["stopped_reason"], calls), (False, "empty_reply", 4))
        self.assertEqual(asked.count(v16.EMPTY_HANDOVER_NOTE), 2)

    def test_work_goes_on_after_an_empty_hand_over(self) -> None:
        out, _, calls = pipeline([run_bash("echo x"), say(""), run_bash("echo y"), say("Done.")])
        self.assertEqual((out["finished"], calls), (True, 4))

    def test_a_tool_call_leaked_into_the_text_is_not_a_hand_over(self) -> None:
        out, _, calls = pipeline([run_bash("echo x"), say('<tool_call>{"name": "bash"}</tool_call>'), say("Done.")])
        self.assertEqual((out["finished"], out["final_content"], calls), (True, "Done.", 3))

    def test_empty_replies_count_in_a_row(self) -> None:
        out, _, _ = pipeline([say(""), say(""), run_bash("echo x"), say(""), say("Done.")])
        self.assertTrue(out["finished"])

    def test_an_engine_that_stays_broken_ends_the_job_with_an_error(self) -> None:
        def chat(*a, **k):
            raise u.BrokenReply("three replies in a row were broken off: test")
        keep, asyncio.sleep = asyncio.sleep, lambda s: keep(0)
        try:
            with tempfile.TemporaryDirectory() as td, self.assertRaises(RuntimeError) as e:
                asyncio.run(v16.run_v16_pipeline(instruction="f", environment=Env(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat,
                                                 logs_dir=Path(td), auto_scale=True, triage_override=FAST))
        finally:
            asyncio.sleep = keep
        self.assertIn("broken off", str(e.exception))

    def test_a_direct_answer_that_was_cut_off_is_not_finished(self) -> None:
        for reply, want in ((say("42"), (True, "")), (say("4", "length"), (False, "reply_cut_off")), (say(""), (False, "empty_reply"))):
            with tempfile.TemporaryDirectory() as td:
                out = asyncio.run(v16.run_v16_pipeline(
                    instruction="q", environment=None, base_url="http://127.0.0.1:9", model="m", chat_fn=lambda *a, **k: reply, logs_dir=Path(td), auto_scale=True,
                    triage_override=tt.TriageResult(tier="TIER_0_DIRECT", needs_spikes=False, needs_provenance_audit=False, reason="test")))
            self.assertEqual((out["finished"], out["stopped_reason"]), want)

    def test_no_changed_file_is_asked_once_and_the_answer_stands(self) -> None:
        out, asked, calls = pipeline([run_bash("ls"), say("Done."), say("Nothing should change, because the two tests contradict.")], Env("NOTHING_CHANGED\n"))
        self.assertEqual((out["finished"], out["stopped_reason"], calls), (True, "", 3))
        self.assertEqual(asked.count(v16.NO_CHANGE_NOTE), 1)
        self.assertIn("contradict", out["final_content"])

    def test_doubt_about_changes_is_not_held_against_the_coder(self) -> None:
        for answer in ("", "OK\n", "find: not found\nNOTHING_CHANGED\n"):
            self.assertEqual(pipeline([run_bash("ls"), say("Done.")], Env(answer))[2], 2, answer)

    def test_out_of_turns_or_cut_off_is_not_finished(self) -> None:
        out, _, _ = pipeline([run_bash("echo 1"), run_bash("echo 2"), say("Ran out.")], max_turns=3)
        self.assertEqual((out["finished"], out["stopped_reason"]), (False, "turn_limit"))
        out, _, _ = pipeline([run_bash("echo 1"), say("")], max_turns=2)
        self.assertEqual((out["finished"], out["stopped_reason"]), (False, "turn_limit"))
        out, _, _ = pipeline([run_bash("echo 1"), say("half a sent", "truncated_eof")])
        self.assertEqual((out["finished"], out["stopped_reason"]), (False, "reply_cut_off"))
        out, _, _ = pipeline([run_bash("echo 1"), say("half a sent", "length")])
        self.assertEqual((out["finished"], out["stopped_reason"]), (False, "reply_cut_off"))

    def test_the_same_command_over_and_over_is_not_finished(self) -> None:
        out, _, _ = pipeline([run_bash("echo same")], max_turns=20)
        self.assertEqual((out["finished"], out["stopped_reason"]), (False, "repeated_tool_call"))


class FalseFails(Env):
    async def exec(self, cmd, *a, **kw):
        r = await super().exec(cmd, *a, **kw)
        return SimpleNamespace(return_code=1, stdout="", stderr="") if "false " in cmd else r


class TestCoderRules(unittest.TestCase):
    """The rules reach the coder outside the fast lane, once, and nobody else's own prompt."""
    def go(self, tier: str, turns: int) -> list[tuple[str, list[str]]]:
        calls: list[tuple[str, list[str]]] = []
        n = {"w": 0}

        def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
            sys_p, last = messages[0]["content"], str(messages[-1]["content"])
            calls.append((sys_p, [str(m["content"]) for m in messages]))
            if "executing STAGE 1" not in sys_p and "FAST-TRACK" not in sys_p:
                return say("AGREED\n- ok [VERIFIED: x]")
            if "DO NOT CALL TOOLS" in last:
                return say("PASS")
            n["w"] += 1
            return run_bash(f"{'false' if n['w'] in range(5, 9) else 'echo'} {n['w']}") if n["w"] <= turns else say("Done.")      # turns 5 to 8 fail
        with tempfile.TemporaryDirectory() as td:
            asyncio.run(v16.run_v16_pipeline(
                instruction="Write f(x).", environment=FalseFails(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=20,
                auto_scale=True, triage_override=tt.TriageResult(tier=tier, needs_spikes=False, needs_provenance_audit=False, reason="t")))
        return calls

    def test_standard_lane_has_them_once_from_the_start(self) -> None:
        calls = self.go("TIER_2_STANDARD", 2)
        coder = [m for s, m in calls if "executing STAGE 1" in s]
        self.assertTrue(coder and all(m[1].count(v16.CODER_RULES) == 1 and sum(v16.CODER_RULES in x for x in m) == 1 for m in coder))
        self.assertFalse([1 for s, m in calls if "executing STAGE 1" not in s and any(v16.CODER_RULES in x for x in m)])

    def test_fast_lane_never_sees_them_unless_it_leaves(self) -> None:
        self.assertFalse([1 for _, m in self.go("TIER_1_FAST", 3) if any(v16.CODER_RULES in x for x in m)])
        with unittest.mock.patch.object(v16, "TROUBLE_LONG_REPLY", 5):            # every reply is a long one: out after the first
            coder = [m for _, m in self.go("TIER_1_FAST", 10)]
        self.assertFalse([1 for m in coder[:1] if any(v16.CODER_RULES in x for x in m)])
        self.assertTrue(all(sum(v16.CODER_RULES in x for x in m) == 2 and v16.CODER_RULES in m[1] for m in coder[1:]))


class TestBrokenReply(unittest.TestCase):
    def setUp(self) -> None:
        self.keep = (u._stream_once, u.BROKEN_REPLY_WAITS, set(u._usage_seen))
        u.BROKEN_REPLY_WAITS = (0.0, 0.0)
        u._usage_seen.clear()

    def tearDown(self) -> None:
        u._stream_once, u.BROKEN_REPLY_WAITS = self.keep[:2]
        u._usage_seen.clear()
        u._usage_seen.update(self.keep[2])

    def ask(self, *replies: dict) -> tuple[dict, int]:
        n = {"n": 0}

        def once(*a, **k):
            n["n"] += 1
            return {"content": "", "reasoning_content": "", "tool_calls": [], "finish_reason": "stop", "usage": {}, "stream_error": "",
                    **replies[min(n["n"], len(replies)) - 1]}
        u._stream_once = once
        return u.stream_chat_unified("http://x", "m", [{"role": "user", "content": "q"}], []), n["n"]

    def test_this_mornings_reply_is_asked_again(self) -> None:
        # job sw-20261224-070306-4090, 07:29:27: the engine was killed in mid-thought and the server still said "stop"
        res, n = self.ask({"reasoning_content": "The anchor looks correct... but wait — the earlier edits in the script may have already modified"},
                          {"content": "whole", "usage": USAGE})
        self.assertEqual((res["content"], n), ("whole", 2))

    def test_error_in_the_stream_and_early_end_are_asked_again(self) -> None:
        for bad in ({"content": "half", "stream_error": '{"message": "engine died"}', "usage": USAGE}, {"content": "half", "finish_reason": "truncated_eof"}):
            self.assertEqual(self.ask(bad, {"content": "whole", "usage": USAGE})[1], 2)

    def test_missing_usage_counts_only_on_a_server_that_sends_it(self) -> None:
        self.assertEqual(self.ask({"content": "fine"})[1], 1)
        self.ask({"content": "whole", "usage": USAGE})
        self.assertEqual(self.ask({"content": "half"}, {"content": "whole", "usage": USAGE})[1], 2)

    def test_three_broken_replies_raise_an_oserror(self) -> None:
        with self.assertRaises(OSError) as e:       # the caller waits for the engine on an OSError
            self.ask({})
        self.assertIn("broken off", str(e.exception))

    def test_a_thought_without_an_answer_is_a_whole_reply(self) -> None:
        self.assertEqual(self.ask({"reasoning_content": "hm", "usage": USAGE})[1], 1)      # the pipeline asks for the answer itself

    def serve(self, *bodies: bytes) -> tuple[dict, int]:
        """The real reader against a real HTTP answer, byte for byte."""
        import http.server
        import threading
        n = {"n": 0}

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                n["n"] += 1
                self.send_response(200)
                self.end_headers()
                self.wfile.write(bodies[min(n["n"], len(bodies)) - 1])

            def log_message(self, *a):
                pass
        u._stream_once = self.keep[0]
        with http.server.HTTPServer(("127.0.0.1", 0), H) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                return u.stream_chat_unified(f"http://127.0.0.1:{srv.server_port}", "m", [{"role": "user", "content": "q"}], []), n["n"]
            finally:
                srv.shutdown()

    def test_broken_streams_through_the_real_reader(self) -> None:
        whole = b'data: {"choices":[{"delta":{"content":"whole"},"finish_reason":"stop"}]}\n\ndata: {"choices":[],"usage":{"completion_tokens":1}}\n\ndata: [DONE]\n\n'
        thought = b'data: {"choices":[{"delta":{"reasoning_content":"The anchor looks correct... but wait"}}]}\n\n'
        crash = thought + b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'      # how Basalt ends a reply when the engine dies
        error = thought + b'data: {"error":{"message":"engine died"}}\n\ndata: [DONE]\n\n'
        for name, bad in (("crash", crash), ("error", error), ("early end", thought)):
            res, n = self.serve(bad, whole)
            self.assertEqual((res["content"], n), ("whole", 2), name)
        self.assertEqual(self.serve(whole)[1], 1)


class TestRouter(unittest.TestCase):
    def route(self, *texts: str) -> tuple[tt.TriageResult, int]:
        n = {"n": 0}

        def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0):
            n["n"] += 1
            return say(texts[min(n["n"], len(texts)) - 1])
        return asyncio.run(tt.run_task_triage(instruction="f", environment=None, base_url="http://x", model="m", chat_fn=chat)), n["n"]

    def test_empty_answer_is_asked_once_more(self) -> None:
        good = "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: small"
        res, n = self.route("", good)
        self.assertEqual((res.tier, res.parse_fallback, n), ("TIER_1_FAST", False, 2))
        res, n = self.route("")
        self.assertEqual((res.tier, res.parse_fallback, n), ("TIER_2_STANDARD", True, 2))


class TestNothingChangedInARealContainer(unittest.TestCase):
    IMAGE = "cell-image-grade:np"

    def test_against_real_files(self) -> None:
        if subprocess.run(["docker", "image", "inspect", self.IMAGE], capture_output=True).returncode:
            self.skipTest("no docker image here")
        env = u.IsolatedDockerEnv("sw-test-nothing-changed", image=self.IMAGE)

        async def check() -> None:
            await env.exec("mkdir -p /app/pkg && echo a=1 > /app/pkg/a.py && echo b=1 > /app/b.py")
            await asyncio.sleep(0.05)
            await v16._mark_start(env)
            self.assertTrue(await v16._nothing_changed(env), "untouched")
            await env.exec("cat /app/b.py; mkdir -p /tmp/x; echo 1 > /tmp/x/y")
            self.assertTrue(await v16._nothing_changed(env), "reading and /tmp are not changes")
            await env.exec("cd /app && python3 -c 'import b'; mkdir -p /app/.pytest_cache; echo 1 > /app/.pytest_cache/x")
            self.assertTrue(await v16._nothing_changed(env), "running Python leaves a cache, not a change")
            for cmd in ("echo '#c' >> /app/pkg/a.py", "rm /app/pkg/a.py", "mv /app/b.py /app/c.py", "echo n > /app/new.py", "cp -p /app/new.py /app/copy.py"):
                await v16._mark_start(env)
                await env.exec(cmd)
                self.assertFalse(await v16._nothing_changed(env), cmd)
        env.start()
        try:
            asyncio.run(check())
        finally:
            env.stop()


class TestNoFinalCheck(unittest.TestCase):
    def test_no_sign_off_in_the_code(self) -> None:
        """2026-12-24: "scrap the sign-off and note it so we don't add something like this back in unless the utility can
        definitively be proven." If you are here because this failed, read ../shockwave-coding-mode-spec.md, "Scrapped: the cold sign-off"."""
        for name in ("tbench_shockwave_agent_v16.py", "tool_output.py", "task_triage.py", "model_settings.py", "phase0_spec_gate.py", "unified_432_runner.py"):
            text = (HERE / name).read_text().lower()
            for word in ("signoff", "sign_off", "cold independent", "cold adversarial"):
                self.assertNotIn(word, text, name)


class TestAnswerForTheGrader(unittest.TestCase):
    def test_a_question_keeps_the_words_and_a_task_the_program(self) -> None:
        for suite in ("aime_2025", "gpqa_diamond_full_198"):
            self.assertEqual(u.answer_for_the_grader(suite, "print(610)", "The answer is 610."), "The answer is 610.")
            self.assertIn("print(610)", u.answer_for_the_grader(suite, "print(610)", ""))
        for suite in ("humaneval_plus_direct", "lcb_v6_gate2_40"):
            self.assertEqual(u.answer_for_the_grader(suite, "x = 1", "Done."), "```python\nx = 1\n```")
            self.assertEqual(u.answer_for_the_grader(suite, "", "Done."), "Done.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
