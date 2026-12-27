#!/usr/bin/env python3
"""Unit tests for v15 Critic/Mentor PASS+role-slip handling and PartnerManager concurrency/isolation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import cached_reviewer as crev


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
