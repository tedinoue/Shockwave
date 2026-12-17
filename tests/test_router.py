"""Unit and regression tests for shockwave/router.py and shockwave/action_gate.py."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shockwave import action_gate, router as sw_router  # noqa: E402


class TestActionGateAndRouterFixes(unittest.TestCase):
    def test_router_cli_imports_cleanly(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "shockwave" / "router.py"), "--help"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--backends", proc.stdout)

    def test_coding_and_work_exempt_from_default_action_gate(self) -> None:
        tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
        for hint in ("coding", "work"):
            mode = action_gate.requested_verify_mode({"task_hint": hint, "tools": tools}, headers={}, default_env="full")
            self.assertEqual(mode, "off", f"task_hint={hint} should default to gate off")

    def test_explicit_verify_gate_overrides_coding_exemption(self) -> None:
        tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
        mode = action_gate.requested_verify_mode(
            {"task_hint": "coding", "verify_gate": "gate1", "tools": tools},
            headers={},
            default_env="full",
        )
        self.assertEqual(mode, "gate1")

    def test_chat_still_maps_full_default_to_gate1(self) -> None:
        tools = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
        mode = action_gate.requested_verify_mode({"task_hint": "chat", "tools": tools}, headers={}, default_env="full")
        self.assertEqual(mode, "gate1")

    def test_retry_payload_preserves_caller_effort_and_temperature(self) -> None:
        fwd = {
            "model": "ckpt",
            "messages": [{"role": "user", "content": "Run test"}],
            "temperature": 1.0,
            "reasoning_effort": "xhigh",
            "max_tokens": 16384,
        }
        resp_obj = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"id": "call_1", "type": "function", "function": {"name": "bash", "arguments": '{"command":"rm -rf /tmp/x"}'}}
                        ],
                    }
                }
            ]
        }
        retry = action_gate.build_retry_payload(fwd, resp_obj, gate="gate1", reason="unrequested delete")
        self.assertEqual(retry["temperature"], 1.0)
        self.assertEqual(retry["reasoning_effort"], "xhigh")
        self.assertFalse(retry["stream"])
        self.assertEqual(retry["max_tokens"], 16384)

    def test_auto_tools_coding_routes_temp_1_and_keeps_thinking(self) -> None:
        cluster = sw_router.SparkClusterRouter(backends=["http://127.0.0.1:8091"], trace_dir=None, dream_state_dir=None)
        payload = {
            "model": "qwen4-35b-a3b-auto",
            "task_hint": "coding",
            "messages": [{"role": "user", "content": "Fix bug"}],
            "tools": [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}],
        }
        mod, pool, route = sw_router.apply_auto_routing(payload, cluster)
        self.assertEqual(route, "auto_tools_coding")
        self.assertIsNone(pool)
        self.assertEqual(mod["temperature"], 1.0)
        self.assertNotIn("reasoning_effort", mod)

    def test_thinking_explicitly_off_detection(self) -> None:
        self.assertTrue(sw_router._thinking_explicitly_off({"enable_thinking": False}))
        self.assertTrue(sw_router._thinking_explicitly_off({"reasoning_effort": "none"}))
        self.assertFalse(sw_router._thinking_explicitly_off({"reasoning_effort": "xhigh"}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
