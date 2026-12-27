#!/usr/bin/env python3
"""Unit tests for v15 Critic/Mentor PASS+role-slip handling and PartnerManager concurrency/isolation."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import cached_reviewer as crev
import partner_runner as pr


class FakeEnv:
    def __init__(self) -> None:
        self.cmds: list[str] = []

    async def exec(self, cmd: str, timeout_sec: int = 120) -> SimpleNamespace:
        self.cmds.append(cmd)
        return SimpleNamespace(return_code=0, stdout=f"OK: {cmd[:60]}\n", stderr="")


class TestV15Reviewer(unittest.TestCase):
    def _fake_chat(self, content: str, tool_calls: list | None = None):
        def _fn(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0):
            return {
                "content": content,
                "finish_reason": "stop",
                "tool_calls": tool_calls or [],
                "usage": {
                    "prompt_tokens": 50000,
                    "completion_tokens": 20,
                    "prompt_tokens_details": {"cached_tokens": 49500},
                },
            }
        return _fn

    def test_critic_pass_and_multiline_pass(self) -> None:
        for txt in ("PASS", "PASS.", "PASS\nPASS\n"):
            r = crev.run_cached_reviewer(
                "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
                reason="periodic", chat_fn=self._fake_chat(txt), role="critic",
            )
            self.assertTrue(r.passed)
            self.assertEqual(r.advisory_text, "")
            self.assertFalse(r.role_slip)
        # Trailing prose after PASS is fail-closed (not silent PASS)
        r_trail = crev.run_cached_reviewer(
            "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
            reason="periodic", chat_fn=self._fake_chat("PASS\n\nAll requirements verified."), role="critic",
        )
        self.assertFalse(r_trail.passed)

    def test_critic_role_slip_suppressed(self) -> None:
        r1 = crev.run_cached_reviewer(
            "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
            reason="periodic",
            chat_fn=self._fake_chat("## Competing Strategies (self-audit)\n1. Fix harness"),
            role="critic",
        )
        self.assertFalse(r1.passed)
        self.assertTrue(r1.role_slip)
        self.assertEqual(r1.advisory_text, "")

        r2 = crev.run_cached_reviewer(
            "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
            reason="periodic",
            chat_fn=self._fake_chat("", tool_calls=[{"id": "1", "function": {"name": "bash", "arguments": "{}"}}]),
            role="critic",
        )
        self.assertFalse(r2.passed)
        self.assertTrue(r2.role_slip)
        self.assertEqual(r2.tools_suppressed, 1)

    def test_critic_finding_delivered(self) -> None:
        r = crev.run_cached_reviewer(
            "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
            reason="periodic",
            chat_fn=self._fake_chat("1. flagged 2x with no new test: unkeyed producer untested."),
            role="critic",
        )
        self.assertFalse(r.passed)
        self.assertIn("flagged 2x", r.advisory_text)

    def test_mentor_verdicts(self) -> None:
        def ask(text: str, tool_calls: list | None = None, **kw):
            return crev.run_cached_reviewer(
                "http://localhost:8001", "m", [{"role": "user", "content": "hi"}], [],
                reason="mentor", chat_fn=self._fake_chat(text, tool_calls), role="mentor", **kw)
        for text, want in (("PROGRESS", ("PROGRESS", "", True)), ("PROGRESS — reorder the branches.", ("PROGRESS", "reorder the branches.", False)),
                           ("**STUCK:** Try an async client.", ("STUCK", "Try an async client.", False)), ("stuck\n\nSolve small cases.", ("STUCK", "Solve small cases.", False)),
                           ("STUCK:", ("", "", False)), ("PASS", ("", "PASS", False)), ("PROGRESS is not accurate, try X.", ("", "PROGRESS is not accurate, try X.", False)),
                           ("Progress so far is thin.", ("", "Progress so far is thin.", False)), ("PROGRESS.", ("PROGRESS", "", True)), ("Try an async client.", ("", "Try an async client.", False)), ("", ("", "", False))):
            r = ask(text)
            self.assertEqual((r.verdict, r.advisory_text, r.passed), want, text)
        self.assertEqual(ask("", [{"id": "1", "function": {"name": "bash", "arguments": "{}"}}]).verdict, "")       # it did the worker's job instead


class TestV15PartnerRunner(unittest.TestCase):
    def test_blocking_and_concurrent_partner(self) -> None:
        async def _run() -> None:
            env = FakeEnv()
            seen_prompts: list[list[dict]] = []

            def fake_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0):
                seen_prompts.append(list(messages))
                if len(messages) == 2:
                    return {
                        "content": "Running check...",
                        "reasoning_content": "thinking",
                        "finish_reason": "tool_calls",
                        "wall_s": 0.1,
                        "tool_calls": [
                            {
                                "id": "tc1",
                                "type": "function",
                                "function": {"name": "bash", "arguments": json.dumps({"command": "echo hi"})},
                            }
                        ],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 30},
                    }
                return {
                    "content": "TEST REPORT: 5/5 PASS, 0 dupes.",
                    "reasoning_content": "",
                    "finish_reason": "stop",
                    "wall_s": 0.1,
                    "tool_calls": [],
                    "usage": {"prompt_tokens": 700, "completion_tokens": 20},
                }

            with tempfile.TemporaryDirectory() as td:
                logs_dir = Path(td)
                pm = pr.PartnerManager(
                    instruction="Fix the payments pipeline.",
                    environment=env,
                    base_url="http://localhost:8001",
                    model="qwen4",
                    chat_fn=fake_chat,
                    logs_dir=logs_dir,
                    max_concurrent=1,
                )
                # 1. Blocking call
                rep1 = await pm.spawn(role="tester", goal="Verify unkeyed messages.", background=False, max_turns=6)
                self.assertIn("[PARTNER REPORT — p1 (tester)", rep1)
                self.assertIn("5/5 PASS", rep1)
                self.assertTrue((logs_dir / "partner_p1.json").exists())
                # Fresh-eyes isolation check: first call had ONLY [system, user]
                self.assertEqual(len(seen_prompts[0]), 2)
                self.assertIn("/tmp/partner_p1", seen_prompts[0][1]["content"])

                # 2. Background concurrent call + concurrency cap=1 check
                async def slow_env_exec(cmd: str, timeout_sec: int = 120):
                    await asyncio.sleep(0.15)
                    return SimpleNamespace(return_code=0, stdout="done\n", stderr="")

                env.exec = slow_env_exec  # type: ignore[method-assign]
                msg = await pm.spawn(role="debugger", goal="Check crash log.", background=True, max_turns=6)
                self.assertIn("started in background", msg)
                cap_msg = await pm.spawn(role="tester", goal="Second concurrent", background=True)
                self.assertIn("Cannot start a new partner", cap_msg)
                rep2 = await pm.wait("p2")
                self.assertIn("[PARTNER REPORT — p2 (debugger)", rep2)
                self.assertIn("5/5 PASS", rep2)
                self.assertEqual(pm.drain_completed(), [])

                # 3. Final-turn prompt injection & leaked <tool_call> guard
                turn_msgs: list[list[dict]] = []

                def exhausting_chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=180.0):
                    turn_msgs.append(list(messages))
                    if tool_choice == "none":
                        return {
                            "content": "<tool_call><function=bash></tool_call>",
                            "reasoning_content": "",
                            "finish_reason": "stop",
                            "wall_s": 0.1,
                            "tool_calls": [],
                            "usage": {"prompt_tokens": 500, "completion_tokens": 10},
                        }
                    return {
                        "content": "still working",
                        "reasoning_content": "",
                        "finish_reason": "tool_calls",
                        "wall_s": 0.1,
                        "tool_calls": [
                            {"id": f"tc_{len(turn_msgs)}", "type": "function",
                             "function": {"name": "bash", "arguments": json.dumps({"command": "echo x"})}}
                        ],
                        "usage": {"prompt_tokens": 500, "completion_tokens": 10},
                    }

                pm2 = pr.PartnerManager(
                    instruction="Fix pipeline.", environment=FakeEnv(), base_url="http://localhost:8001",
                    model="qwen4", chat_fn=exhausting_chat, logs_dir=logs_dir, max_concurrent=1,
                )
                rep3 = await pm2.spawn(role="tester", goal="Exhaust budget", background=False, max_turns=4)
                self.assertIn("[BUDGET NOTICE: 2 turns remaining", turn_msgs[2][-1]["content"])
                self.assertIn("[FINAL TURN — DO NOT CALL TOOLS]", turn_msgs[3][-1]["content"])
                self.assertNotIn("<tool_call>", rep3)
                self.assertIn("exhausted turn budget", rep3)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
