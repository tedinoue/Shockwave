#!/usr/bin/env python3
"""Unit tests for Chunk 4 (`shockwave/client.py` extensions + `coding.py` + `spark_code`)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parent.parent / "shockwave"
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

import client as sc
import coding as sc_coding


class TestChunk4SparkCoding(unittest.TestCase):
    def test_validate_thinking_controls_budget(self):
        with self.assertRaises(ValueError):
            sc._validate_thinking_controls(False, None, reasoning_budget_tokens=4096, max_tokens=16384)
        with self.assertRaises(ValueError):
            sc._validate_thinking_controls(None, None, reasoning_budget_tokens=0, max_tokens=16384)
        with self.assertRaises(ValueError):
            sc._validate_thinking_controls(None, None, reasoning_budget_tokens=16384, max_tokens=16384)
        sc._validate_thinking_controls(True, "high", reasoning_budget_tokens=8192, max_tokens=16384)

    def test_write_safety_fence(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
            # Allowed write
            p = sc_coding._resolve_repo_path(root, "src/a.py", write=True, allowed_paths=["src/"])
            self.assertEqual(p.name, "a.py")
            # Refused outside allowed_paths
            with self.assertRaises(ValueError):
                sc_coding._resolve_repo_path(root, "other.py", write=True, allowed_paths=["src/"])
            # Allowed .github/ workflow path (must not be blocked by .git/ fence)
            gh = sc_coding._resolve_repo_path(root, ".github/workflows/ci.yml", write=True)
            self.assertEqual(gh.name, "ci.yml")
            # Refused protected paths (including .env/ directory segments)
            for bad in (".git", ".git/config", ".env", ".env.local", ".env/local.toml", "../escape.py", "/etc/passwd"):
                with self.assertRaises(ValueError, msg=bad):
                    sc_coding._resolve_repo_path(root, bad, write=True)

    def test_degenerate_log_cap_and_untruncated_normal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ex_ok = sc_coding.run_command_bounded(f"{sys.executable} -c \"print('a'*20000)\"", root, log_cap=100_000)
            self.assertFalse(ex_ok["degenerate_overflow"])
            self.assertEqual(len(ex_ok["stdout"].strip()), 20000)

            ex_big = sc_coding.run_command_bounded(f"{sys.executable} -c \"print('a'*20000)\"", root, log_cap=5_000)
            self.assertTrue(ex_big["degenerate_overflow"])
            self.assertEqual(ex_big["stdout"], "")

    def test_hypothesis_only_framing_and_tier2_isolation(self):
        kind, msg = sc_coding.format_adversarial_feedback({"exit_code": 1, "elapsed_s": 0.2, "stdout": "", "stderr": "AssertionError: 1 != 2"})
        self.assertEqual(kind, "hypothesis_disagreement")
        self.assertIn("HYPOTHESIS ONLY", msg)
        self.assertIn("UNVERIFIED LLM hypothesis", msg)

        msgs = sc_coding.build_adversarial_messages("Fix add()", "def add(a,b): return a+b")
        joined = "\n".join(m["content"] for m in msgs)
        self.assertNotIn("<think>", joined)

    def test_portability_gate_catches_bad_stdin_and_passes_good_stdin(self):
        prompt = "Read two ints.\nSample Input 1\n2 3\nSample Output 1\n5\n"
        good_code = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
        bad_code = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a - b)\n"
        with mock.patch.object(sc_coding, "docker_image_available", return_value=False):
            self.assertIsNone(sc_coding.check_candidate_portability(prompt, good_code))
            err = sc_coding.check_candidate_portability(prompt, bad_code)
            self.assertIsNotNone(err)
            self.assertIn("expected '5'", err)

    def test_coding_loop_finish_length_recovery_and_final_wrap_kv_preserve(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
            calls = []

            def fake_stream(*args, **kwargs):
                calls.append(dict(kwargs))
                idx = len(calls)
                if idx == 1:
                    # Turn 1: finish=length without tool_calls -> triggers 1-turn recovery
                    return {"ok": True, "content": "partial...", "thinking": "thinking", "tool_calls": [], "finish_reason": "length", "usage": {"prompt_tokens": 100, "completion_tokens": 50}, "elapsed_s": 0.1}
                if idx == 2:
                    # Turn 2: edit_file + run_tests
                    return {
                        "ok": True,
                        "content": "",
                        "thinking": "fix subtract to add",
                        "tool_calls": [
                            {"id": "c1", "type": "function", "function": {"name": "edit_file", "arguments": json.dumps({"path": "calc.py", "old_string": "return a - b", "new_string": "return a + b"})}},
                            {"id": "c2", "type": "function", "function": {"name": "run_tests", "arguments": "{}"}},
                        ],
                        "finish_reason": "tool_calls",
                        "usage": {"prompt_tokens": 150, "completion_tokens": 60},
                        "elapsed_s": 0.1,
                    }
                # Turn 3 (final turn): tool_choice must be "none" AND tools must still be present
                return {"ok": True, "content": "Fixed add() and tests pass.", "thinking": "", "tool_calls": [], "finish_reason": "stop", "usage": {"prompt_tokens": 200, "completion_tokens": 20}, "elapsed_s": 0.1}

            with mock.patch.object(sc, "stream_chat_completion", side_effect=fake_stream):
                res = sc_coding.run_coding_task(
                    "Fix add() in calc.py",
                    str(root),
                    test_cmd=f"{sys.executable} -c \"import calc; assert calc.add(2, 3) == 5\"",
                    verify=False,
                    max_turns=3,
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["passed"])
            self.assertEqual(res["length_recoveries"], 1)
            self.assertEqual(res["pah_resets"], 0)
            self.assertEqual(res["files_written"], ["calc.py"])
            # Invariant 3 & 5: preserve_reasoning=True on all turns, tools kept with tool_choice="none" on final wrap
            self.assertTrue(all(c.get("preserve_reasoning") is True for c in calls))
            self.assertIsNotNone(calls[-1].get("tools"))
            self.assertEqual(calls[-1].get("tool_choice"), "none")

    def test_failure_only_pah_reset_triggers_on_3_consecutive_failures(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "m.py").write_text("x = 0\n", encoding="utf-8")
            calls = []

            def fake_stream(*args, **kwargs):
                calls.append(list(kwargs.get("messages") or []))
                idx = len(calls)
                if idx <= 3:
                    return {
                        "ok": True,
                        "content": "",
                        "thinking": f"attempt {idx}",
                        "tool_calls": [{"id": f"c{idx}", "type": "function", "function": {"name": "run_tests", "arguments": "{}"}}],
                        "finish_reason": "tool_calls",
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                        "elapsed_s": 0.1,
                    }
                return {"ok": True, "content": "Stopped after reset.", "thinking": "", "tool_calls": [], "finish_reason": "stop", "usage": {"prompt_tokens": 100, "completion_tokens": 20}, "elapsed_s": 0.1}

            with mock.patch.object(sc, "stream_chat_completion", side_effect=fake_stream):
                res = sc_coding.run_coding_task(
                    "Fix m.py",
                    str(root),
                    test_cmd=f"{sys.executable} -c \"raise SystemExit(1)\"",
                    verify=False,
                    max_turns=6,
                )
            self.assertEqual(res["pah_resets"], 1)
            # Call 4 should have fresh reset messages (2 messages: system + evidence-only user)
            self.assertEqual(len(calls[3]), 2)
            self.assertIn("EVIDENCE-ONLY RESET", calls[3][1]["content"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
