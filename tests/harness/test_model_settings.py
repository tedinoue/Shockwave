#!/usr/bin/env python3
"""Unit tests for shockwave_models.toml validator, per-model profile loader, and v16.5 whole-task limits."""
from __future__ import annotations

import asyncio
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"))
import model_settings as ms
import task_triage as tt
import tbench_shockwave_agent_v16 as v16


class TestModelSettingsValidator(unittest.TestCase):
    def test_shipped_toml_is_valid_and_resolves_known_and_untested(self) -> None:
        cfg = ms.load_settings_file()
        self.assertIn("Mistral-5-Nano", cfg["models"])
        self.assertIn("Qwen4-35B-A3B", cfg["models"])

        # Mistral-5 Nano profile
        mp = ms.resolve_model_profile("Mistral-5-Nano-Preview MXFP4")
        self.assertEqual(mp.profile_name, "Mistral-5-Nano")
        self.assertFalse(mp.is_untested)
        self.assertEqual(mp.direct["multiple_choice"].think, 32768)
        self.assertEqual(mp.direct["hard_math"].effort, "max")
        self.assertFalse(mp.can_turn_thinking_off)
        self.assertEqual(mp.coding["sorting"].thinking, "on")
        self.assertEqual(mp.coding["sorting"].think, 1)

        # Qwen4 profile: keeps 61440 MCQ cap (does NOT inherit Mistral's 32K cap!) and shorter Sign-Off turns
        qp = ms.resolve_model_profile("Qwen4-35B-A3B-MXFP8")
        self.assertEqual(qp.profile_name, "Qwen4-35B-A3B")
        self.assertEqual(qp.direct["multiple_choice"].think, 61440)
        self.assertEqual(qp.coding["signoff_small"].turns, 3)
        self.assertTrue(qp.can_turn_thinking_off)
        q_sort_kw = qp.request_kwargs("coding", "sorting", temperature_when_off=0.7)
        self.assertEqual(q_sort_kw, {"enable_thinking": False, "temperature": 0.7})

        # Untested model with engine-reported efforts (no "low", has "none")
        up = ms.resolve_model_profile("BrandNew-99B", supported_efforts=["none", "high", "max"])
        self.assertTrue(up.is_untested)
        self.assertEqual(up.profile_name, "untested")
        self.assertTrue(up.can_turn_thinking_off)
        self.assertEqual(up.coding["planning"].effort, "high")  # mapped from low -> nearest supported high
        self.assertTrue(any("nearest supported" in a for a in up.adjustments))

        # Untested model with no off switch falls back coding.sorting to think=1
        up2 = ms.resolve_model_profile("NoOffModel-7B", supported_efforts=["low", "high"])
        self.assertFalse(up2.can_turn_thinking_off)
        self.assertEqual(up2.coding["sorting"].thinking, "on")
        self.assertEqual(up2.coding["sorting"].think, 1)

    def test_validator_refuses_bad_configs(self) -> None:
        base = ms.load_settings_file()

        # 1. Missing notes on a model
        c1 = copy.deepcopy(base)
        c1["models"]["Mistral-5-Nano"]["notes"] = []
        self.assertTrue(any("has no notes" in e for e in ms.validate_settings_dict(c1)))

        # 2. Missing required field inside a note
        c2 = copy.deepcopy(base)
        del c2["notes"][0]["do"]
        self.assertTrue(any("missing 'do'" in e for e in ms.validate_settings_dict(c2)))

        # 3. think = 0 refused (means unlimited in Basalt!)
        c3 = copy.deepcopy(base)
        c3["models"]["Qwen4-35B-A3B"]["direct"]["multiple_choice"]["think"] = 0
        self.assertTrue(any("means unlimited" in e for e in ms.validate_settings_dict(c3)))

        # 4. thinking = "off" on model with can_turn_thinking_off = false
        c4 = copy.deepcopy(base)
        c4["models"]["Mistral-5-Nano"]["coding"]["sorting"] = {"thinking": "off"}
        self.assertTrue(any("cannot turn thinking off" in e for e in ms.validate_settings_dict(c4)))

        # 5. Effort word not in model's efforts list
        c5 = copy.deepcopy(base)
        c5["models"]["Mistral-5-Nano"]["direct"]["hard_math"]["effort"] = "xhigh"
        self.assertTrue(any("is not one of" in e for e in ms.validate_settings_dict(c5)))

    def test_whole_task_fresh_start_and_write_answer_limits(self) -> None:
        async def _run() -> None:
            prof = ms.resolve_model_profile("Qwen4-35B-A3B")
            prof.limits["fresh_start_at"] = 100
            prof.limits["write_answer_at"] = 200

            class NoFileEnv:
                async def exec(self, cmd: str, cwd: str | None = None, timeout_sec: int = 120):
                    if "test -s /app/solution.py" in cmd:
                        return SimpleNamespace(return_code=0, stdout="NO\n", stderr="")
                    return SimpleNamespace(return_code=0, stdout="OK\n", stderr="")

            seen_msgs: list[str] = []
            calls = {"n": 0}

            def chat_fn(
                base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0,
                reasoning_effort=None, reasoning_budget_tokens=None,
            ):
                last_u = str(messages[-1].get("content") or "")
                seen_msgs.append(last_u)
                if "DO NOT CALL TOOLS — WRITE MARKDOWN ONLY" in last_u:
                    return {"content": "# Relay Notebook\nPivot now.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
                if "Independent Cold Sign-Off Verifier" in str(messages[0].get("content") or ""):
                    return {
                        "content": "", "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "sv1", "type": "function", "function": {"name": "submit_verdict", "arguments": json.dumps({"verdict": "PASS", "evidence": "ok"})}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                    }
                calls["n"] += 1
                if calls["n"] <= 2:
                    return {
                        "content": "", "finish_reason": "tool_calls",
                        "tool_calls": [{"id": f"b{calls['n']}", "type": "function", "function": {"name": "bash", "arguments": '{"command": "echo think"}'}}],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 150, "completion_tokens_details": {"reasoning_tokens": 110}},
                    }
                return {"content": "Done.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 200, "completion_tokens": 10}}

            with tempfile.TemporaryDirectory() as td:
                triage = tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="test")
                out = await v16.run_v16_pipeline(
                    instruction="Solve hard problem.",
                    environment=NoFileEnv(),
                    base_url="http://x",
                    model="m",
                    chat_fn=chat_fn,
                    logs_dir=Path(td),
                    max_turns=10,
                    auto_scale=True,
                    triage_override=triage,
                    model_profile=prof,
                )
                self.assertTrue(out["verified"])
                self.assertTrue(any("FRESH START AT" in m for m in seen_msgs))
                self.assertTrue(any("WHOLE-TASK THINKING BUDGET REACHED" in m for m in seen_msgs))
                tr = json.loads((Path(td) / "shockwave_trace.json").read_text())
                self.assertEqual(tr["model_settings"]["profile_name"], "Qwen4-35B-A3B")

        asyncio.run(_run())

    def test_v16_6_dual_review_hardening_and_context_scaling(self) -> None:
        # 1. Missing required stage in [untested] and bad limits refused by validator
        cfg = ms.load_settings_file()
        bad_stage = copy.deepcopy(cfg)
        del bad_stage["untested"]["coding"]["sorting"]
        errs = ms.validate_settings_dict(bad_stage)
        self.assertTrue(any("missing required stage 'sorting'" in e for e in errs), errs)

        bad_lim = copy.deepcopy(cfg)
        bad_lim["untested"]["limits"]["fresh_start_at"] = "50K"
        errs = ms.validate_settings_dict(bad_lim)
        self.assertTrue(any("limits.fresh_start_at" in e for e in errs), errs)

        # 2. get_stage raises ModelSettingsError instead of raw KeyError
        prof = ms.resolve_model_profile("Qwen4-35B-A3B")
        with self.assertRaises(ms.ModelSettingsError):
            prof.get_stage("coding", "nonexistent_stage")

        # 3. second_brain_gate exit_code=124 match + non-abandonment "exhausted" guard
        import second_brain_gate as sbg
        self.assertIsNone(sbg._classify_trigger("I exhausted the cache and found the key.", []))
        self.assertEqual(sbg._classify_trigger("I exhausted all approaches.", []), "T3")
        self.assertEqual(
            sbg._classify_trigger("retried", [{"cmd": "python3 run.py", "exit": "1", "tail": "exit_code=124 timeout"}]),
            "T2",
        )

        # 4. task_triage substring fallback picks last tier mention
        import task_triage as tt
        tier, _, _, _, _ = tt.parse_triage_response("This is definitely not TIER_1_FAST, clearly TIER_3_DEEP.")
        self.assertEqual(tier, "TIER_3_DEEP")

        # 5. v16 pipeline scales relay trigger to 75% of live max_context_tokens and clamps max_tokens
        import types
        import tbench_shockwave_agent_v16 as v16

        class DummyEnv:
            async def exec(self, command: str, cwd=None, timeout_sec: int = 120):
                return types.SimpleNamespace(return_code=0, stdout="", stderr="")

        seen_max_tokens: list[int] = []

        async def _run_ctx():
            def chat_fn(base_url, model, messages, tools, tool_choice="auto", max_tokens=32768, timeout=600.0, **kw):
                seen_max_tokens.append(int(max_tokens))
                if any(t.get("function", {}).get("name") == "submit_verdict" for t in tools):
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "v1", "type": "function", "function": {"name": "submit_verdict", "arguments": '{"verdict":"PASS","evidence":"ok"}'}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                    }
                if len(seen_max_tokens) == 1:
                    return {
                        "content": "",
                        "finish_reason": "tool_calls",
                        "tool_calls": [{"id": "b1", "type": "function", "function": {"name": "bash", "arguments": '{"command":"echo hi"}'}}],
                        "usage": {"prompt_tokens": 120000, "completion_tokens": 20},
                    }
                return {"content": "Done.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 120000, "completion_tokens": 10}}

            with tempfile.TemporaryDirectory() as td:
                triage = tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="test")
                await v16.run_v16_pipeline(
                    instruction="Solve.",
                    environment=DummyEnv(),
                    base_url="http://127.0.0.1:9",
                    model="m",
                    chat_fn=chat_fn,
                    logs_dir=Path(td),
                    max_turns=6,
                    auto_scale=True,
                    triage_override=triage,
                    model_profile=prof,
                    max_context_tokens=131072,
                )
                tr = json.loads((Path(td) / "shockwave_trace.json").read_text())
                self.assertEqual(tr["max_context_tokens"], 131072)
                self.assertEqual(tr["effective_relay_trigger"], int(131072 * 0.75))
                # Second worker call had prompt=120000 in 131072 ctx -> room=10048 -> clamped below 32768!
                self.assertTrue(any(mt <= 11000 for mt in seen_max_tokens[1:]), seen_max_tokens)

        asyncio.run(_run_ctx())


if __name__ == "__main__":
    unittest.main(verbosity=2)
