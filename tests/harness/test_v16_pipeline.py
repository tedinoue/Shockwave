#!/usr/bin/env python3
"""End-to-end unit tests for v16 4-stage pipeline, upgraded Phase 0, reviewer catches, compactor ledger, and Stage 2 Sign-Off."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"))
import cached_reviewer as crev
import epoch_compactor as ec
import partner_runner as pr
import phase0_spec_gate as p0
import tbench_shockwave_agent_v16 as v16


class FakeEnv:
    def __init__(self) -> None:
        self.cmds: list[str] = []

    async def exec(self, cmd: str, timeout_sec: int = 120) -> SimpleNamespace:
        self.cmds.append(cmd)
        if "-printf" in cmd:
            return SimpleNamespace(return_code=0, stdout="/app/worker.py\t100\t1700000000\n", stderr="")
        if "=== $r ===" in cmd:
            return SimpleNamespace(return_code=0, stdout="PWD: /app\n=== /app ===\n/app/worker.py\n/app/supervisor.conf\n", stderr="")
        return SimpleNamespace(return_code=0, stdout="OK\n", stderr="")


class TestChunk1Upgrades(unittest.TestCase):
    def test_reviewer_overnight_catches(self) -> None:
        # 1. EV t=3 catch: trailing prose after PASS must NOT be silent PASS (fail-closed)
        self.assertFalse(crev._is_pass_only("PASS\n\n...actually no — high-leverage nudge: build the proof."))
        self.assertFalse(crev._is_pass_only("PASS\nAll core checks verified."))
        self.assertTrue(crev._is_pass_only("PASS"))
        self.assertTrue(crev._is_pass_only("PASS."))
        # 2. Structural role-slip only
        self.assertTrue(crev._is_role_slip("<function_results>The teammate advisory is a role-play checkpoint", 0))
        self.assertFalse(crev._is_role_slip("This conflicts with my standing task so I will not abandon it.", 0))
        # 3. Metric-weakening check present in Critic prompt
        self.assertIn("silently weakened to a proxy", crev.REVIEWER_TAIL_PROMPT)

    def test_signoff_verdict_and_spawn_cap(self) -> None:
        self.assertTrue(pr.parse_signoff_verdict("SIGN_OFF_PASS\nAll 5 checks passed."))
        self.assertTrue(pr.parse_signoff_verdict("**SIGN_OFF_PASS**"))
        # Fail-closed: prose containing "actually no" must NOT flip SIGN_OFF_PASS to FAIL
        self.assertTrue(pr.parse_signoff_verdict("SIGN_OFF_PASS\nRan 41 tests; there are actually no failures."))
        self.assertFalse(pr.parse_signoff_verdict("SIGN_OFF_FAIL\nT-LAT-1 p100=8.9s > 5.0s"))
        self.assertFalse(pr.parse_signoff_verdict(""))

        async def _check_cap() -> None:
            def ok_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0):
                return {"content": "OK report", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

            with tempfile.TemporaryDirectory() as td:
                pm = pr.PartnerManager(
                    instruction="task", environment=FakeEnv(), base_url="http://x", model="m",
                    chat_fn=ok_chat, logs_dir=Path(td), max_concurrent=1, max_total_spawns=2,
                )
                r1 = await pm.spawn(role="tester", goal="g1")
                r2 = await pm.spawn(role="tester", goal="g2")
                r3 = await pm.spawn(role="tester", goal="g3")
                self.assertIn("PARTNER REPORT — p1", r1)
                self.assertIn("PARTNER REPORT — p2", r2)
                self.assertIn("Partner spawn limit reached (2/2", r3)

        asyncio.run(_check_cap())

    def test_epoch_compactor_preserves_pinned_ledger(self) -> None:
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "task + pinned Phase 0 contract"},
            {"role": "assistant", "content": "turn1"},
            {"role": "user", "content": "turn2"},
        ]
        out, _ = ec.apply_relay_compaction(
            msgs,
            "My relay notebook",
            last_prompt_tokens=210_000,
            pinned_ledger="VERIFIED G1: /overdraft is idempotent; G2: 50K rows load in 0.4s.",
        )
        self.assertIn("pinned Phase 0 contract", out[1]["content"])
        self.assertIn("PINNED SETTLED FACTS & SPIKE RESULTS", out[2]["content"])
        self.assertIn("VERIFIED G1", out[2]["content"])


class TestV16EndToEndPipeline(unittest.TestCase):
    def test_sequential_round2_wrapup_spikes_and_stage2_fail_then_pass(self) -> None:
        async def _run() -> None:
            env = FakeEnv()
            log: list[str] = []
            partner_r2_saw_worker_v2 = {"ok": False}
            wrapup_seen = {"worker": False, "partner": False, "critic": False}
            counters = {"p0_critic": 0, "p0_worker": 0, "p0_partner": 0, "stage1": 0, "signoff": 0}

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
                sys_p = messages[0]["content"]
                last_u = messages[-1]["content"] if messages else ""

                # Stage 0 Worker
                if "You are the Lead Engineer entering PHASE 0" in sys_p:
                    counters["p0_worker"] += 1
                    log.append(f"p0_worker_{counters['p0_worker']}")
                    if "[FINAL ALIGNMENT ROUND — WRAP UP]" in str(last_u):
                        wrapup_seen["worker"] = True
                    return {
                        "content": f"# PROJECT_SPEC v{counters['p0_worker']}\nAdopted constant MPOR_BD=26 [VERIFIED].",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 40},
                    }

                # Stage 0 Partner
                if "You are the Independent Verification Partner entering PHASE 0" in sys_p:
                    counters["p0_partner"] += 1
                    log.append(f"p0_partner_{counters['p0_partner']}")
                    if counters["p0_partner"] == 2:
                        # Must be sequential: Partner Round 2 MUST see Worker's ALREADY-UPDATED v2 spec!
                        if "PROJECT_SPEC v2" in str(last_u) and "ALREADY-UPDATED Round 2" in str(last_u):
                            partner_r2_saw_worker_v2["ok"] = True
                    if "[FINAL ALIGNMENT ROUND — WRAP UP]" in str(last_u):
                        wrapup_seen["partner"] = True
                    return {
                        "content": f"# TEST_SPEC v{counters['p0_partner']}\nAligned MPOR_BD=26 [VERIFIED].",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 40},
                    }

                # Stage 0 Critic
                if "You are the Independent Red-Team Critic for PHASE 0" in sys_p:
                    counters["p0_critic"] += 1
                    log.append(f"p0_critic_{counters['p0_critic']}")
                    if "FINAL ALIGNMENT CHECK (WRAP-UP ROUND)" in str(last_u):
                        wrapup_seen["critic"] = True
                    if counters["p0_critic"] == 1:
                        return {
                            "content": "REVISE\n1. [BOTH] Pick one shared MPOR constant.",
                            "finish_reason": "stop", "tool_calls": [],
                            "usage": {"prompt_tokens": 800, "completion_tokens": 30},
                        }
                    return {
                        "content": "AGREED\n- Both specs aligned on MPOR_BD=26.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 900, "completion_tokens": 20},
                    }

                # Stage 0.5 Spikes
                if "executing STAGE 0.5" in sys_p:
                    log.append("stage0_5_spikes")
                    return {
                        "content": "SPIKES_GO\n| Gate | Result |\n| G1 | /overdraft idempotent [VERIFIED] |",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 700, "completion_tokens": 35},
                    }

                # Stage 2 Cold Independent Sign-Off (uses structured submit_verdict tool)
                if "Independent Cold Sign-Off Verifier" in sys_p:
                    counters["signoff"] += 1
                    log.append(f"stage2_signoff_{counters['signoff']}")
                    # Verify fresh eyes (zero Stage 1 <think> carryover)
                    self.assertNotIn("stage1_secret_thought", json.dumps(messages))
                    if counters["signoff"] == 1:
                        return {
                            "content": "",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "sv1", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "FAIL", "evidence": "T-LAT-1: p100=8.9s > 5.0s (sequential POSTs)."})}}],
                            "usage": {"prompt_tokens": 600, "completion_tokens": 25},
                        }
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "sv2", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "All tests passed: p100=2.1s <= 5.0s, 0 misses, 0 dupes."})}}],
                        "usage": {"prompt_tokens": 600, "completion_tokens": 25},
                    }

                # Stage 1 Execution Main Worker
                if "executing STAGE 1" in sys_p:
                    counters["stage1"] += 1
                    log.append(f"stage1_turn_{counters['stage1']}")
                    if counters["stage1"] == 1:
                        # Turn 1: do a bash edit
                        return {
                            "content": "Implementing worker.",
                            "reasoning_content": "stage1_secret_thought",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo build"}'}}],
                            "usage": {"prompt_tokens": 1200, "completion_tokens": 30},
                        }
                    if counters["stage1"] == 2:
                        # Turn 2: claim done -> triggers Stage 2 Sign-Off #1 (FAIL)
                        return {
                            "content": "Done with v1 implementation.",
                            "reasoning_content": "stage1_secret_thought",
                            "finish_reason": "stop", "tool_calls": [],
                            "usage": {"prompt_tokens": 1400, "completion_tokens": 20},
                        }
                    if counters["stage1"] == 3:
                        # Turn 3: received SIGN_OFF_FAIL -> fix concurrent POSTs
                        self.assertIn("STAGE 2 COLD INDEPENDENT SIGN-OFF — FAILED", str(last_u))
                        return {
                            "content": "Fixed concurrent POST pool.",
                            "finish_reason": "tool_calls",
                            "tool_calls": [{"id": "t3", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo fix_p99"}'}}],
                            "usage": {"prompt_tokens": 1800, "completion_tokens": 30},
                        }
                    # Turn 4: claim done again -> triggers Stage 2 Sign-Off #2 (PASS) -> ships immediately!
                    return {
                        "content": "Fixed and verified p100=2.1s.",
                        "finish_reason": "stop", "tool_calls": [],
                        "usage": {"prompt_tokens": 2000, "completion_tokens": 20},
                    }

                raise AssertionError(f"Unexpected prompt: {sys_p[:80]}")

            with tempfile.TemporaryDirectory() as td:
                logs_dir = Path(td)
                out = await v16.run_v16_pipeline(
                    instruction="Deliver overdraft notifications within 5s with zero misses or dupes.",
                    environment=env,
                    base_url="http://localhost:8001",
                    model="qwen4",
                    chat_fn=fake_chat,
                    logs_dir=logs_dir,
                    max_turns=20,
                    phase0_max_rounds=2,  # Round 2 is explicitly the Final Wrap-Up Round!
                    phase0_max_recon=2,
                    phase0_max_revise=1,
                    spike_max_turns=2,
                    max_signoff_rounds=2,
                    signoff_max_turns=3,
                )
                self.assertTrue(out["phase0"].agreed)
                self.assertEqual(out["phase0"].rounds_used, 2)
                self.assertTrue(partner_r2_saw_worker_v2["ok"], "Round 2 must be sequential (Partner sees Worker v2)")
                self.assertTrue(all(wrapup_seen.values()), f"Final wrap-up notice missing: {wrapup_seen}")
                self.assertEqual(out["spikes"].verdict, "SPIKES_GO")
                self.assertEqual(len(out["signoff_history"]), 2)
                self.assertFalse(out["signoff_history"][0]["passed"])
                self.assertTrue(out["signoff_history"][1]["passed"])
                # Verify trace & durable files written
                tr = json.loads((logs_dir / "shockwave_trace.json").read_text())
                self.assertEqual(tr["version"], "0.16.5-profiles")
                self.assertTrue((logs_dir / "phase0" / "SETTLED_FACTS.md").exists())
                self.assertTrue((logs_dir / "partner_signoff_1.json").exists())
                self.assertTrue((logs_dir / "partner_signoff_2.json").exists())

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
