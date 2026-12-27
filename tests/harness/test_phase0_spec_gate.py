#!/usr/bin/env python3
"""Unit tests for Phase 0 Pre-Coding Spec & Test-Plan Gate (3-Way Alignment)."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import phase0_spec_gate as p0


class FakeEnv:
    def __init__(self, *, mutate_on_cmd: bool = False) -> None:
        self.cmds: list[str] = []
        self.mutate_on_cmd = mutate_on_cmd
        self.snap_calls = 0

    async def exec(self, cmd: str, timeout_sec: int = 120) -> SimpleNamespace:
        self.cmds.append(cmd)
        if "-printf" in cmd:
            self.snap_calls += 1
            if self.mutate_on_cmd and self.snap_calls >= 2:
                return SimpleNamespace(return_code=0, stdout="/app/main.py\t999\t1700000001\n", stderr="")
            return SimpleNamespace(return_code=0, stdout="/app/main.py\t100\t1700000000\n", stderr="")
        if "=== $r ===" in cmd:
            return SimpleNamespace(return_code=0, stdout="PWD: /app\n=== /app ===\n/app/main.py\n/app/supervisor.conf\n", stderr="")
        return SimpleNamespace(return_code=0, stdout="file contents here\n", stderr="")


class TestPhase0VerdictParsing(unittest.TestCase):
    def test_agreed_variants_and_fail_closed_reversals(self) -> None:
        self.assertTrue(p0.parse_critic_verdict("AGREED"))
        self.assertTrue(p0.parse_critic_verdict("**AGREED**\n- All 5 lenses clean."))
        self.assertTrue(p0.parse_critic_verdict("## AGREED:\nReady for implementation."))

        self.assertFalse(p0.parse_critic_verdict(""))
        self.assertFalse(p0.parse_critic_verdict("REVISE\n1. [BOTH] Missing p99 SLA."))
        self.assertFalse(p0.parse_critic_verdict("NOT AGREED\nMissing formula term."))
        # prose containing "actually no" or "not agreed" must NOT turn AGREED into FAIL
        self.assertTrue(p0.parse_critic_verdict("AGREED\nThere are actually no blocking gaps left."))
        self.assertTrue(p0.parse_critic_verdict("AGREED\nItems not agreed in round 1 are now resolved."))
        self.assertFalse(p0.parse_critic_verdict("AGREED\nREVISE"))
        # no word-overlap script heuristic; Critic judges repeat blockers via submit_verdict boolean
        self.assertFalse(hasattr(p0, "_is_repeated_blocker"))
        # Phase 0 Critic prompt explicitly states NO PROGRAMMING boundary
        self.assertIn("NO programming, test execution, or shell probes", p0.PHASE0_CRITIC_SYSTEM)

    def test_same_blockers_boolean_stops_loop_only_when_critic_flags_it(self) -> None:
        async def _run(flag_on_r2: bool) -> int:
            env = FakeEnv()
            critic_n = {"n": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "You are the Independent Red-Team Critic" in sys_p:
                    critic_n["n"] += 1
                    args = {
                        "verdict": "REVISE",
                        "findings": "1. [WORKER] Sort ascending by timestamp, spec sorts by account id.",
                        "same_blockers_as_last_round": bool(flag_on_r2 and critic_n["n"] == 2),
                    }
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": f"sv{critic_n['n']}", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps(args)}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                    }
                return {"content": "## Spec\nDraft", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}

            with tempfile.TemporaryDirectory() as td:
                res = await p0.run_phase0_spec_gate(
                    instruction="Sort output.",
                    environment=env,
                    base_url="http://x",
                    model="m",
                    chat_fn=fake_chat,
                    logs_dir=Path(td),
                    max_rounds=4,
                )
                return res.rounds_used

        self.assertEqual(asyncio.run(_run(flag_on_r2=True)), 2)
        self.assertEqual(asyncio.run(_run(flag_on_r2=False)), 4)


class TestPhase0Loop(unittest.TestCase):
    def test_blind_round1_revise_then_agreed_round2(self) -> None:
        async def _run() -> None:
            env = FakeEnv()
            critic_calls: list[list[dict]] = []
            partner_r1_msgs: list[dict] = []
            worker_r1_msgs: list[dict] = []
            state = {"critic_n": 0, "worker_calls": 0, "partner_calls": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "You are the Independent Red-Team Critic" in sys_p:
                    critic_calls.append(list(messages))
                    state["critic_n"] += 1
                    if state["critic_n"] == 1:
                        return {
                            "content": "REVISE\n1. [BOTH] Weakened latency metric: must require full tail/p99 <= 5s, not first-event.",
                            "finish_reason": "stop",
                            "tool_calls": [],
                            "usage": {"prompt_tokens": 2000, "completion_tokens": 60, "prompt_tokens_details": {"cached_tokens": 0}},
                        }
                    return {
                        "content": "AGREED\n- Both specs enforce full tail latency and independent verification.",
                        "finish_reason": "stop",
                        "tool_calls": [],
                        "usage": {"prompt_tokens": 2500, "completion_tokens": 30, "prompt_tokens_details": {"cached_tokens": 0}},
                    }

                if "You are the Lead Engineer" in sys_p:
                    state["worker_calls"] += 1
                    if state["worker_calls"] == 1:
                        worker_r1_msgs.extend(messages)
                        return {
                            "content": "Inspecting repo",
                            "reasoning_content": "worker secret think",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "w1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "cat /app/main.py"}'}}],
                            "usage": {"prompt_tokens": 1000, "completion_tokens": 40},
                        }
                    if state["worker_calls"] == 2:
                        return {
                            "content": "# PROJECT_SPEC v1\nInitial spec with first-event latency.",
                            "reasoning_content": "worker draft think",
                            "finish_reason": "stop",
                            "tool_calls": [],
                            "usage": {"prompt_tokens": 1200, "completion_tokens": 80},
                        }
                    return {
                        "content": "# PROJECT_SPEC v2\nUpdated spec enforcing per-event p99 <= 5s and max <= 5s.",
                        "finish_reason": "stop",
                        "tool_calls": [],
                        "usage": {"prompt_tokens": 1800, "completion_tokens": 90, "prompt_tokens_details": {"cached_tokens": 1100}},
                    }

                if "You are the Independent Verification Partner" in sys_p:
                    state["partner_calls"] += 1
                    if state["partner_calls"] == 1:
                        partner_r1_msgs.extend(messages)
                        return {
                            "content": "# TEST_SPEC v1\nIndependent blind test spec measuring p99 and max.",
                            "reasoning_content": "partner secret think",
                            "finish_reason": "stop",
                            "tool_calls": [],
                            "usage": {"prompt_tokens": 1000, "completion_tokens": 70},
                        }
                    return {
                        "content": "# TEST_SPEC v2\nAligned strict test spec with independent oracle.",
                        "finish_reason": "stop",
                        "tool_calls": [],
                        "usage": {"prompt_tokens": 1700, "completion_tokens": 85, "prompt_tokens_details": {"cached_tokens": 900}},
                    }

                raise AssertionError("Unexpected system prompt")

            with tempfile.TemporaryDirectory() as td:
                logs_dir = Path(td)
                res = await p0.run_phase0_spec_gate(
                    instruction="Make notifications arrive within 5s with zero misses or dupes.",
                    environment=env,
                    base_url="http://localhost:8001",
                    model="qwen4",
                    chat_fn=fake_chat,
                    logs_dir=logs_dir,
                    max_rounds=3,
                    max_recon_turns=4,
                    max_revise_turns=2,
                )
                self.assertTrue(res.agreed)
                self.assertEqual(res.rounds_used, 2)
                self.assertTrue(res.workspace_clean)
                self.assertEqual(res.modified_paths, [])
                self.assertIn("PROJECT_SPEC v2", res.project_spec)
                self.assertIn("TEST_SPEC v2", res.test_spec)

                # Anti-framing-capture checks:
                # 1. Partner Round 1 did NOT see Worker spec or Worker think
                p_r1_blob = json.dumps(partner_r1_msgs)
                self.assertNotIn("PROJECT_SPEC", p_r1_blob)
                self.assertNotIn("worker secret think", p_r1_blob)
                # 2. Critic NEVER saw Worker or Partner <think> traces
                for cm in critic_calls:
                    self.assertEqual(len(cm), 2)
                    c_blob = json.dumps(cm)
                    self.assertNotIn("worker secret think", c_blob)
                    self.assertNotIn("partner secret think", c_blob)
                    self.assertIn("/app/supervisor.conf", c_blob)
                # 3. Round 2 Critic saw Round 1 blockers
                self.assertIn("PRIOR ROUND RED-TEAM BLOCKERS", critic_calls[1][1]["content"])

                # Durable artifacts written cleanly
                p0_dir = logs_dir / "phase0"
                for fname in ("PROJECT_SPEC.md", "TEST_SPEC.md", "CRITIC_REDTEAM.md", "phase0_result.json",
                              "round_1_worker.md", "round_2_critic.md"):
                    self.assertTrue((p0_dir / fname).exists(), f"missing {fname}")
                meta = json.loads((p0_dir / "phase0_result.json").read_text())
                self.assertTrue(meta["agreed"])
                self.assertEqual(meta["rounds_used"], 2)

                contract = p0.format_agreed_contract(res)
                self.assertIn("AGREED BY WORKER, PARTNER & CRITIC", contract)
                self.assertIn("PROJECT_SPEC v2", contract)
                self.assertIn("TEST_SPEC v2", contract)

        asyncio.run(_run())

    def test_workspace_mutation_flagged_and_max_rounds_capped(self) -> None:
        async def _run() -> None:
            env = FakeEnv(mutate_on_cmd=True)

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                if "You are the Independent Red-Team Critic" in sys_p:
                    return {
                        "content": "REVISE\n1. [BOTH] Unresolved feasibility blocker.",
                        "finish_reason": "stop",
                        "tool_calls": [],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 20},
                    }
                return {
                    "content": "Draft spec text",
                    "finish_reason": "stop",
                    "tool_calls": [],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 20},
                }

            with tempfile.TemporaryDirectory() as td:
                res = await p0.run_phase0_spec_gate(
                    instruction="Solve hard problem.",
                    environment=env,
                    base_url="http://localhost:8001",
                    model="qwen4",
                    chat_fn=fake_chat,
                    logs_dir=Path(td),
                    max_rounds=2,
                    max_recon_turns=2,
                    max_revise_turns=1,
                )
                self.assertFalse(res.agreed)
                self.assertEqual(res.rounds_used, 2)
                self.assertFalse(res.workspace_clean)
                self.assertEqual(res.modified_paths, ["/app/main.py"])
                contract = p0.format_agreed_contract(res)
                self.assertIn("UNRESOLVED AFTER 2/2 ROUNDS", contract)
                self.assertIn("REMAINING CRITIC RED-TEAM BLOCKERS", contract)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
