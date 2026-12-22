#!/usr/bin/env python3
"""Unit tests for v16.1 Automatic 3-Tier Problem Scaling & Dynamic Upward Escalation."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"))
import task_triage as tt
import tbench_shockwave_agent_v16 as v16


class FakeSimpleEnv:
    async def exec(self, cmd: str, timeout_sec: int = 120) -> SimpleNamespace:
        if "running_procs" in cmd:
            return SimpleNamespace(
                return_code=0,
                stdout=json.dumps({
                    "roots": ["/app"],
                    "file_count": 1,
                    "total_bytes": 789,
                    "file_sample": ["/app/solution.py (789B)"],
                    "infra_markers": [],
                    "running_procs": [],
                }) + "\n",
                stderr="",
            )
        if "-printf" in cmd:
            return SimpleNamespace(return_code=0, stdout="/app/solution.py\t789\t1700000000\n", stderr="")
        if "=== $r ===" in cmd:
            return SimpleNamespace(return_code=0, stdout="PWD: /app\n=== /app ===\n/app/solution.py\n", stderr="")
        return SimpleNamespace(return_code=0, stdout="OK\n", stderr="")


class TestTaskTriageParsing(unittest.TestCase):
    def test_parse_plain_and_json_and_fallback(self) -> None:
        t, sp, pr, rs, fb = tt.parse_triage_response(
            "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Single 20-line pure function."
        )
        self.assertEqual((t, sp, pr, fb), ("TIER_1_FAST", False, False, False))
        self.assertIn("20-line", rs)

        t2, sp2, pr2, _, fb2 = tt.parse_triage_response(
            '{"tier": "TIER_3_DEEP", "needs_spikes": true, "needs_provenance_audit": true, "reason": "Kafka + 5s SLA"}'
        )
        self.assertEqual((t2, sp2, pr2, fb2), ("TIER_3_DEEP", True, True, False))

        # Fail-safe default to TIER_2_STANDARD on malformed/empty output
        t3, _, _, _, fb3 = tt.parse_triage_response("totally unparseable garbage")
        self.assertEqual(t3, "TIER_2_STANDARD")
        self.assertTrue(fb3)

        t4, _, _, _, fb4 = tt.parse_triage_response("")
        self.assertEqual(t4, "TIER_2_STANDARD")
        self.assertTrue(fb4)

        # Live-caught short token variants ("TIER: 1_FAST", "TIER: 3_DEEP")
        t5, sp5, pr5, _, fb5 = tt.parse_triage_response(
            "TIER: 1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Short token."
        )
        self.assertEqual((t5, sp5, pr5, fb5), ("TIER_1_FAST", False, False, False))

        t6, sp6, pr6, _, fb6 = tt.parse_triage_response(
            "TIER: 3_DEEP\nNEEDS_SPIKES: true\nNEEDS_PROVENANCE_AUDIT: true\nREASON: Deep short token."
        )
        self.assertEqual((t6, sp6, pr6, fb6), ("TIER_3_DEEP", True, True, False))

        t7, sp7, pr7, _, fb7 = tt.parse_triage_response(
            "TIER: 0_DIRECT\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Non-coding Q&A."
        )
        self.assertEqual((t7, sp7, pr7, fb7), ("TIER_0_DIRECT", False, False, False))


class TestAutoScalingPipelines(unittest.TestCase):
    def test_tier1_fast_skips_phase0_and_spikes_and_runs_cold_signoff(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            calls: list[str] = []
            stage1_turns = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "Staff Engineering Triage Router" in sys_p or "Unified Shockwave Triage Router" in sys_p:
                    calls.append("triage")
                    return {
                        "content": "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Single function.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 25},
                    }
                if "FAST-TRACK implementation (`TIER_1_FAST`)" in sys_p:
                    stage1_turns["n"] += 1
                    calls.append(f"fast_turn_{stage1_turns['n']}")
                    if stage1_turns["n"] == 1:
                        return {
                            "content": "Implementing find_zero.",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo code"}'}}],
                            "usage": {"prompt_tokens": 400, "completion_tokens": 40},
                        }
                    return {
                        "content": "Done and self-tested.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 20},
                    }
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    calls.append("cold_adversarial_signoff")
                    self.assertIn("FAST-TRACK COLD DIFFERENTIAL VERIFICATION", messages[1]["content"])
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{
                            "id": "sv1",
                            "type": "function",
                            "function": {
                                "name": "submit_verdict",
                                "arguments": json.dumps({"verdict": "PASS", "evidence": "Differential oracle 100/100 match."}),
                            },
                        }],
                        "usage": {"prompt_tokens": 350, "completion_tokens": 20},
                    }
                raise AssertionError(f"Unexpected call in TIER_1_FAST: {sys_p[:80]}")

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Implement find_zero(xs).",
                    environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=15, auto_scale=True,
                )
                self.assertEqual(out["initial_tier"], "TIER_1_FAST")
                self.assertEqual(out["active_tier"], "TIER_1_FAST")
                self.assertIsNone(out["phase0"])
                self.assertIsNone(out["spikes"])
                self.assertEqual(out["escalations"], [])
                self.assertEqual(calls, ["triage", "fast_turn_1", "fast_turn_2", "cold_adversarial_signoff"])
                self.assertTrue(out["verified"])
                self.assertEqual(out["watcher_errors"], [])
                self.assertTrue((Path(td) / "triage_result.json").exists())

        asyncio.run(_run())

    def test_signoff_could_not_verify_retries_without_blaming_worker(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            so_calls = {"n": 0}
            w_turns = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "Unified Shockwave Triage Router" in sys_p:
                    return {"content": "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Simple.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
                if "FAST-TRACK implementation" in sys_p:
                    w_turns["n"] += 1
                    if w_turns["n"] == 1:
                        return {"content": "coding", "finish_reason": "tool_calls", "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo ok"}'}}], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
                    return {"content": "done", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    so_calls["n"] += 1
                    v = "COULD_NOT_VERIFY" if so_calls["n"] == 1 else "PASS"
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": f"sv_{so_calls['n']}", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": v, "evidence": "retry ok"})}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                raise AssertionError(f"Unexpected: {sys_p[:60]}")

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Write f(x).", environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=10, auto_scale=True,
                )
                self.assertEqual(w_turns["n"], 2)  # Worker never forced to edit code on COULD_NOT_VERIFY
                self.assertEqual(so_calls["n"], 2)
                self.assertTrue(out["verified"])

        asyncio.run(_run())

    def test_resume_reloads_test_spec_and_settled_facts_for_signoff(self) -> None:
        async def _run() -> None:
            class ResumeEnv(FakeSimpleEnv):
                async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 120):
                    if "cat /tmp/TEST_SPEC.md" in command:
                        return SimpleNamespace(return_code=0, stdout="MUST PASS P99 <= 5.0s", stderr="")
                    if "cat /tmp/settled_facts.md" in command:
                        return SimpleNamespace(return_code=0, stdout="FACT: Kafka chunk limit 1MB", stderr="")
                    return await super().exec(command, cwd=cwd, timeout_sec=timeout_sec)

            seen_signoff_prompt: list[str] = []
            w_turns = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    seen_signoff_prompt.append(messages[1]["content"])
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "sv_r", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "P99 verified"})}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                w_turns["n"] += 1
                if w_turns["n"] == 1:
                    return {"content": "run check", "finish_reason": "tool_calls", "tool_calls": [{"id": "r1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo check"}'}}], "usage": {"prompt_tokens": 100, "completion_tokens": 15}}
                return {"content": "ready", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

            with tempfile.TemporaryDirectory() as td:
                ckpt = Path(td) / "ckpt.json"
                ckpt.write_text(json.dumps({"turn": 16, "messages": [{"role": "system", "content": "old"}, {"role": "user", "content": "task"}]}))
                os.environ["SHOCKWAVE_RESUME_MSGS"] = str(ckpt)
                try:
                    out = await v16.run_v16_pipeline(
                        instruction="Fix pipeline.", environment=ResumeEnv(), base_url="http://x", model="m",
                        chat_fn=fake_chat, logs_dir=Path(td), max_turns=10, auto_scale=False,
                        run_phase0=False, run_spikes=False,
                    )
                finally:
                    os.environ.pop("SHOCKWAVE_RESUME_MSGS", None)
                self.assertTrue(out["verified"])
                self.assertEqual(len(seen_signoff_prompt), 1)
                self.assertIn("MUST PASS P99 <= 5.0s", seen_signoff_prompt[0])
                self.assertIn("FACT: Kafka chunk limit 1MB", seen_signoff_prompt[0])

        asyncio.run(_run())

    def test_tier1_escalates_to_tier2_after_two_signoff_failures(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            counters = {"stage1": 0, "signoff": 0, "critic": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                last_u = str(messages[-1]["content"]) if messages else ""
                if "Staff Engineering Triage Router" in sys_p or "Unified Shockwave Triage Router" in sys_p:
                    return {
                        "content": "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Looks simple.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 20},
                    }
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    counters["signoff"] += 1
                    if counters["signoff"] <= 2:
                        return {
                            "content": "",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": f"svf{counters['signoff']}", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "FAIL", "evidence": f"Edge case #{counters['signoff']} failed."})}}],
                            "usage": {"prompt_tokens": 300, "completion_tokens": 20},
                        }
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "svp", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "Fixed edge cases."})}}],
                        "usage": {"prompt_tokens": 300, "completion_tokens": 20},
                    }
                # Warm reviewer called on escalation
                if "PEER REVIEWER" in last_u or "second-brain" in last_u.lower() or "Pause." in last_u:
                    counters["critic"] += 1
                    return {
                        "content": "Check sign changes near zero.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 400, "completion_tokens": 15},
                    }
                if "FAST-TRACK implementation" in sys_p:
                    counters["stage1"] += 1
                    # Odd turns edit, even turns submit for signoff (turns 2, 4, 6 -> fail, fail+escalate, pass!)
                    if counters["stage1"] in (1, 3, 5):
                        return {
                            "content": f"Edit {counters['stage1']}",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": f"t{counters['stage1']}", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo edit"}'}}],
                            "usage": {"prompt_tokens": 400, "completion_tokens": 20},
                        }
                    return {
                        "content": f"Submit {counters['stage1']}",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 450, "completion_tokens": 15},
                    }
                raise AssertionError(f"Unexpected call: {sys_p[:80]} | {last_u[:80]}")

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Deceptively tricky function.",
                    environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=15, auto_scale=True,
                )
                self.assertEqual(out["initial_tier"], "TIER_1_FAST")
                self.assertEqual(out["active_tier"], "TIER_2_STANDARD")
                self.assertEqual(len(out["escalations"]), 1)
                self.assertEqual(out["escalations"][0]["trigger"], "signoff_failed_2x")
                self.assertEqual(len(out["signoff_history"]), 3)
                self.assertTrue(out["signoff_history"][2]["passed"])
                self.assertGreaterEqual(counters["critic"], 1)

        asyncio.run(_run())

    def test_tier2_compact_phase0_skips_spikes_when_no_assumed_unknowns(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            saw_compact = {"worker": False, "partner": False, "critic": False}
            stage1_turns = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "Staff Engineering Triage Router" in sys_p or "Unified Shockwave Triage Router" in sys_p:
                    return {
                        "content": "TIER: TIER_2_STANDARD\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Multi-file module.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 20},
                    }
                if "COMPACT Pre-Coding Contract" in sys_p:
                    saw_compact["worker"] = True
                    return {
                        "content": "- Deliverable: /app/mod.py\n- Rule: exact match [VERIFIED: prompt].",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 300, "completion_tokens": 20},
                    }
                if "COMPACT Test Contract" in sys_p:
                    saw_compact["partner"] = True
                    return {
                        "content": "- Test exact match [VERIFIED: prompt].",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 300, "completion_tokens": 20},
                    }
                if "COMPACT Phase 0 Contract" in sys_p:
                    saw_compact["critic"] = True
                    return {
                        "content": "AGREED\n- Compact contract clean.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 400, "completion_tokens": 10},
                    }
                if "executing STAGE 0.5" in sys_p:
                    raise AssertionError("Stage 0.5 spikes should be SKIPPED when needs_spikes=false and no [ASSUMED] tags!")
                if "executing STAGE 1" in sys_p:
                    stage1_turns["n"] += 1
                    if stage1_turns["n"] == 1:
                        return {
                            "content": "Building.",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo build"}'}}],
                            "usage": {"prompt_tokens": 500, "completion_tokens": 20},
                        }
                    return {
                        "content": "Built and tested.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 550, "completion_tokens": 15},
                    }
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "svp2", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "All compact contract checks pass."})}}],
                        "usage": {"prompt_tokens": 400, "completion_tokens": 15},
                    }
                raise AssertionError(f"Unexpected call: {sys_p[:80]}")

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Refactor multi-file parser.",
                    environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=15, auto_scale=True,
                )
                self.assertEqual(out["initial_tier"], "TIER_2_STANDARD")
                self.assertTrue(all(saw_compact.values()), f"Expected compact prompts: {saw_compact}")
                self.assertTrue(out["phase0"].agreed)
                self.assertEqual(out["phase0"].rounds_used, 1)
                self.assertIsNone(out["spikes"])
                self.assertTrue(out["signoff_history"][0]["passed"])

        asyncio.run(_run())

    def test_tier1_escalates_to_tier2_at_turn8_without_signoff(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            turns = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                last_u = str(messages[-1]["content"]) if messages else ""
                if "Staff Engineering Triage Router" in sys_p or "Unified Shockwave Triage Router" in sys_p:
                    return {
                        "content": "TIER: TIER_1_FAST\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Simple.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    return {
                        "content": "SIGN_OFF_PASS\nOK.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                    }
                if "Pause." in last_u or "PEER REVIEWER" in last_u:
                    return {
                        "content": "PASS",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 5},
                    }
                turns["n"] += 1
                if turns["n"] <= 8:
                    return {
                        "content": f"Grinding step {turns['n']}",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": f"c{turns['n']}", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": f"echo step_{turns['n']}"})}}],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 15},
                    }
                return {
                    "content": "Finally done.",
                    "finish_reason": "stop", "tool_calls": [],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 10},
                }

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Looks easy but grinds.",
                    environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=12, auto_scale=True,
                )
                self.assertEqual(out["initial_tier"], "TIER_1_FAST")
                self.assertEqual(out["active_tier"], "TIER_2_STANDARD")
                self.assertEqual(len(out["escalations"]), 1)
                self.assertEqual(out["escalations"][0]["trigger"], "turn_8_without_signoff")

        asyncio.run(_run())

    def test_tier2_runs_spikes_when_assumed_tag_in_spec(self) -> None:
        async def _run() -> None:
            env = FakeSimpleEnv()
            ran_spikes = {"ok": False}
            stage1 = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "Staff Engineering Triage Router" in sys_p or "Unified Shockwave Triage Router" in sys_p:
                    return {
                        "content": "TIER: TIER_2_STANDARD\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: true\nREASON: Medium.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                if "COMPACT Pre-Coding Contract" in sys_p:
                    return {
                        "content": "- Rule: broker cap [ASSUMED — UNVERIFIED: not yet probed].",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                if "COMPACT Test Contract" in sys_p:
                    return {
                        "content": "- Verify broker cap.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                if "COMPACT Phase 0 Contract" in sys_p:
                    return {
                        "content": "AGREED",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 5},
                    }
                if "executing STAGE 0.5" in sys_p:
                    ran_spikes["ok"] = True
                    return {
                        "content": "SPIKES_GO\nVerified broker cap = 4MB.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    }
                if "executing STAGE 1" in sys_p:
                    stage1["n"] += 1
                    if stage1["n"] == 1:
                        return {
                            "content": "Code",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo ok"}'}}],
                            "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                        }
                    return {"content": "Done", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    return {"content": "SIGN_OFF_PASS\nOK", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
                raise AssertionError(f"Unexpected: {sys_p[:80]}")

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Medium task with unverified assumption.",
                    environment=env, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=12, auto_scale=True,
                )
                self.assertTrue(ran_spikes["ok"])
                self.assertEqual(out["spikes"].verdict, "SPIKES_GO")

        asyncio.run(_run())

    def test_tier0_direct_bypasses_all_coding_machinery(self) -> None:
        async def _run() -> None:
            calls: list[str] = []

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                if messages[0].get("role") == "system" and "Unified Shockwave Triage Router" in messages[0]["content"]:
                    calls.append("triage")
                    return {
                        "content": "TIER: TIER_0_DIRECT\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Pure conceptual Q&A.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 15},
                    }
                # Direct pass-through must have ZERO coding system prompt and ZERO tools!
                calls.append("direct")
                self.assertEqual(len(messages), 1)
                self.assertEqual(messages[0]["role"], "user")
                self.assertEqual(tools, [])
                self.assertEqual(tool_choice, "none")
                return {
                    "content": "A Kalman filter assumes linear-Gaussian dynamics; a particle filter represents arbitrary posteriors via weighted samples.",
                    "finish_reason": "stop", "tool_calls": [],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 25},
                }

            with tempfile.TemporaryDirectory() as td:
                out = await v16.run_v16_pipeline(
                    instruction="Explain Kalman filter vs particle filter.",
                    environment=None, base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=15, auto_scale=True,
                )
                self.assertEqual(out["initial_tier"], "TIER_0_DIRECT")
                self.assertEqual(out["active_tier"], "TIER_0_DIRECT")
                self.assertEqual(calls, ["triage", "direct"])
                self.assertIsNone(out["phase0"])
                self.assertIsNone(out["spikes"])
                self.assertEqual(out["signoff_history"], [])
                self.assertIn("Kalman filter", out["direct_answer"])
                self.assertTrue((Path(td) / "direct_answer.md").exists())

        asyncio.run(_run())

    def test_large_tool_output_spills_to_file_losslessly(self) -> None:
        async def _run() -> None:
            import partner_runner as pr
            written: dict[str, str] = {}

            class CapEnv:
                async def upload_file(self, src: str, dst: str):
                    written["dst"] = dst
                    written["content"] = Path(src).read_text(encoding="utf-8")

            big = "HEAD_MARKER\n" + ("A" * 50_000) + "\nTAIL_MARKER"
            out_txt, is_degen = await pr.spill_large_tool_output(CapEnv(), big, tag="p1_t2")
            self.assertFalse(is_degen)
            self.assertLess(len(out_txt), 6_000)
            self.assertIn("HEAD_MARKER", out_txt)
            self.assertIn("TAIL_MARKER", out_txt)
            self.assertIn("/tmp/sw_tool_out_p1_t2.txt", out_txt)
            self.assertEqual(written["dst"], "/tmp/sw_tool_out_p1_t2.txt")
            self.assertEqual(written["content"], big)

            small = "exit_code=0\nOK"
            out_s, is_degen_s = await pr.spill_large_tool_output(CapEnv(), small, tag="p1_t1")
            self.assertFalse(is_degen_s)
            self.assertEqual(out_s, small)

        asyncio.run(_run())

    def test_review_hardening_and_explicit_effort_ladder(self) -> None:
        import phase0_spec_gate as p0
        import second_brain_gate as sbg
        import deterministic_baseline_a2 as a2

        # 1. HIGH 4: parse_spike_verdict fails CLOSED to SPIKES_UNKNOWN (never SPIKES_GO on empty/garbage)
        self.assertEqual(p0.parse_spike_verdict(""), "SPIKES_UNKNOWN")
        self.assertEqual(p0.parse_spike_verdict("some random prose without a sentinel"), "SPIKES_UNKNOWN")
        self.assertEqual(p0.parse_spike_verdict("SPIKES_GO\nall good"), "SPIKES_GO")
        self.assertEqual(p0.parse_spike_verdict("SPIKES_PIVOT\nchange approach"), "SPIKES_PIVOT")
        self.assertEqual(p0.parse_spike_verdict("SPIKES_INFEASIBLE\nblocked"), "SPIKES_INFEASIBLE")

        # 2. MEDIUM 2: second_brain_gate collapses multiline bash commands and computes correct base turn
        turns = [
            {"cmd": f"cmd_{i}\nline2", "exit": "1", "tail": "err\nline2"} for i in range(6)
        ]
        payload = sbg._format_a2_payload(10, "retrying", turns, "T2")
        self.assertIn("Turn 8: cmd=cmd_3 line2 | exit=1 | tail=err line2", payload)
        self.assertIn("Turn 10: cmd=cmd_5 line2 | exit=1 | tail=err line2", payload)
        self.assertTrue(all(a2.TURN_LINE_RE.match(ln) for ln in payload.splitlines() if ln.startswith("Turn ")))

        # 3. Explicit effort ladder (zero 'default' in coding tiers; v16.4 drops xhigh default -> high, low for P0/Sign-Off)
        self.assertEqual(tt.tier_plan_for("TIER_1_FAST").effort, "low")
        self.assertEqual(tt.tier_plan_for("TIER_2_STANDARD").effort, "high")
        self.assertEqual(tt.tier_plan_for("TIER_3_DEEP").effort, "high")
        self.assertEqual(tt.tier_plan_for("TIER_3_DEEP").phase0_effort, "low")
        self.assertEqual(tt.tier_plan_for("TIER_3_DEEP").signoff_effort, "low")
        self.assertEqual(tt.tier_plan_for("TIER_2_STANDARD").signoff_effort, "low")
        self.assertEqual(tt.tier_plan_for("TIER_0_DIRECT").effort, "")

    def test_v16_4_speed_and_structured_verdict_fixes(self) -> None:
        async def _run() -> None:
            # 1. Triage caps 0/1-file self-contained puzzle from TIER_3_DEEP -> TIER_2_STANDARD
            def t3_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0, reasoning_effort=None):
                return {
                    "content": "TIER: TIER_3_DEEP\nNEEDS_SPIKES: false\nNEEDS_PROVENANCE_AUDIT: false\nREASON: Hard puzzle.",
                    "finish_reason": "stop", "tool_calls": [],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                }

            res_t = await tt.run_task_triage(
                instruction="Solve competitive programming puzzle.",
                environment=None, base_url="http://x", model="m", chat_fn=t3_chat,
            )
            self.assertEqual(res_t.tier, "TIER_2_STANDARD")
            self.assertIn("capped TIER_3->TIER_2", res_t.reason)

            # 2. Bounded MCQ detector (no benchmark names)
            self.assertTrue(tt.is_bounded_mcq_prompt("Which is right?\nA) one\nB) two\nC) three\nD) four"))
            self.assertFalse(tt.is_bounded_mcq_prompt("Find the sum of all integers n <= 1000."))

            # 3. Worker Turn-1 8192 budget, bash 120s timeout clamp, Sign-Off low+8192+solution preload+forced tool_choice on final turn
            seen_timeouts: list[int] = []
            seen_worker_budgets: list[int | None] = []
            seen_signoff_calls: list[dict] = []

            class BudgetEnv(FakeSimpleEnv):
                async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 120):
                    if "wc -c < /app/solution.py" in command:
                        return SimpleNamespace(return_code=0, stdout="def solve(): return 42\n", stderr="")
                    if "echo test" in command:
                        seen_timeouts.append(timeout_sec)
                    return SimpleNamespace(return_code=0, stdout="OK\n", stderr="")

            w_turn = {"n": 0}
            so_turn = {"n": 0}

            def v164_chat(
                base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0,
                reasoning_effort=None, reasoning_budget_tokens=None,
            ):
                sys_p = messages[0]["content"]
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    so_turn["n"] += 1
                    seen_signoff_calls.append({
                        "turn": so_turn["n"],
                        "effort": reasoning_effort,
                        "budget": reasoning_budget_tokens,
                        "tool_choice": tool_choice,
                        "first_user": messages[1]["content"],
                    })
                    if so_turn["n"] < 5:
                        return {
                            "content": "", "finish_reason": "tool_calls",
                            "tool_calls": [{"id": f"sb{so_turn['n']}", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo check"}'}}],
                            "usage": {"prompt_tokens": 200, "completion_tokens": 10},
                        }
                    return {
                        "content": "", "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "sv_fin", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "Verified."})}}],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 10},
                    }
                w_turn["n"] += 1
                seen_worker_budgets.append(reasoning_budget_tokens)
                if w_turn["n"] == 1:
                    return {
                        "content": "", "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo test", "timeout_sec": 600}'}}],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 10},
                    }
                if w_turn["n"] == 2:
                    return {
                        "content": "", "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "b2", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo test", "timeout_sec": 240, "long_timeout_reason": "C++ compile"}'}}],
                        "usage": {"prompt_tokens": 250, "completion_tokens": 10},
                    }
                return {
                    "content": "Done.", "finish_reason": "stop", "tool_calls": [],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 10},
                }

            with tempfile.TemporaryDirectory() as td:
                triage = tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="test")
                out = await v16.run_v16_pipeline(
                    instruction="Write solve().", environment=BudgetEnv(), base_url="http://x", model="m",
                    chat_fn=v164_chat, logs_dir=Path(td), max_turns=10, auto_scale=True,
                    triage_override=triage, signoff_max_turns=3,
                )
                self.assertTrue(out["verified"])
                self.assertEqual(seen_worker_budgets, [8192, 16384, 16384])
                self.assertEqual(seen_timeouts, [120, 240])
                self.assertEqual(seen_signoff_calls[0]["effort"], "low")
                self.assertEqual(seen_signoff_calls[0]["budget"], 8192)
                self.assertIn("def solve(): return 42", seen_signoff_calls[0]["first_user"])
                # Final turn forced submit_verdict
                self.assertEqual(
                    seen_signoff_calls[-1]["tool_choice"],
                    {"type": "function", "function": {"name": "submit_verdict"}},
                )

            # 4. TIER_0_DIRECT MCQ 32K budget + direct_reasoning.md saved verbatim
            direct_seen = {}

            def direct_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0, reasoning_budget_tokens=None):
                direct_seen["budget"] = reasoning_budget_tokens
                return {
                    "content": "Answer: B", "reasoning_content": "full direct chain of thought",
                    "finish_reason": "stop", "tool_calls": [],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                }

            with tempfile.TemporaryDirectory() as td:
                import model_settings as ms
                t0 = tt.TriageResult(tier="TIER_0_DIRECT", needs_spikes=False, needs_provenance_audit=False, reason="mcq")
                await v16.run_v16_pipeline(
                    instruction="Pick one:\nA) alpha\nB) beta\nC) gamma\nD) delta",
                    environment=None, base_url="http://x", model="m",
                    chat_fn=direct_chat, logs_dir=Path(td), auto_scale=True, triage_override=t0,
                    model_profile=ms.resolve_model_profile("Mistral-5-Nano-Preview MXFP4"),
                )
                self.assertEqual(direct_seen["budget"], 32768)
                self.assertEqual((Path(td) / "direct_reasoning.md").read_text(), "full direct chain of thought")

        asyncio.run(_run())

    def test_degenerate_output_aborts_stage1_immediately(self) -> None:
        async def _run() -> None:
            class DegenEnv(FakeSimpleEnv):
                async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 120):
                    return SimpleNamespace(return_code=0, stdout="X" * (2 * 1024 * 1024 + 100), stderr="")

            seen_efforts: list[str | None] = []
            calls = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0, reasoning_effort=None):
                seen_efforts.append(reasoning_effort)
                calls["n"] += 1
                return {
                    "content": "running huge print",
                    "finish_reason": "tool_calls",
                    "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo huge"}'}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                }

            with tempfile.TemporaryDirectory() as td:
                triage = tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="test", parse_fallback=True)
                out = await v16.run_v16_pipeline(
                    instruction="Write f().", environment=DegenEnv(), base_url="http://x", model="m",
                    chat_fn=fake_chat, logs_dir=Path(td), max_turns=10, auto_scale=True, triage_override=triage,
                )
                self.assertEqual(calls["n"], 1)  # Aborted immediately on turn 1 overflow!
                self.assertEqual(seen_efforts, ["low"])
                self.assertFalse(out["verified"])
                self.assertEqual(out["unverified_reason"], "degenerate_log_overflow")
                self.assertEqual(out["stage_counts"]["triage"]["errors"], 1)  # Real triage parse_fallback preserved!

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
