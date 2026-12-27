#!/usr/bin/env python3
"""Unit and invariant tests for Shockwave Relay-Notebook Epoch Compactor (SPEC v0.2)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
from epoch_compactor import (
    RELAY_NOTEBOOK_PROMPT,
    RelayCompactionConfig,
    apply_relay_compaction,
    should_relay,
)


def _make_trace(
    n_turns: int,
    *,
    reasoning_chars: int = 20_000,
    visible_chars: int = 180,
    tool_chars: int = 800,
    multi_tool_every: int = 0,
) -> list[dict]:
    msgs: list[dict] = [
        {"role": "system", "content": "You are Shockwave coding agent."},
        {"role": "user", "content": "Task: solve the hard engineering benchmark. Hard constraints apply."},
    ]
    for i in range(1, n_turns + 1):
        tcs = [
            {
                "id": f"call_{i}_a",
                "type": "function",
                "function": {"name": "bash", "arguments": json.dumps({"command": f"echo step {i}"})},
            }
        ]
        if multi_tool_every and (i % multi_tool_every == 0):
            tcs.append({
                "id": f"call_{i}_b",
                "type": "function",
                "function": {"name": "bash", "arguments": json.dumps({"command": f"ls /app # {i}"})},
            })
        msgs.append({
            "role": "assistant",
            "content": f"Turn {i} summary: " + ("x" * visible_chars),
            "reasoning_content": f"Turn {i} think: " + ("r" * reasoning_chars),
            "tool_calls": tcs,
        })
        for tc in tcs:
            msgs.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": f"exit_code=0\n--- STDOUT ---\nstep {i} ({tc['id']}): " + ("o" * tool_chars),
            })
    return msgs


SAMPLE_NOTEBOOK = """1. **Verified Facts & Workspace Files on Disk**
- `/app/submission/solve.py`: walk PASS, jump PASS (`ID p95=0.000`).
2. **Current Best & Exact Metrics**
- `walk`: PASS; `jump`: PASS; `run`: sparse LM collocation at `|dyn|=0.3`.
3. **Ruled Out & Why**
- Open-loop Poincare shooting: diverges on underactuated inverted pendulum (irrelevant to static verifier).
4. **Immediate Next Step**
- Wire sparse LM collocation into `build_run` and test on visible + hidden configs."""


class TestRelayEpochCompactor(unittest.TestCase):
    def test_1_threshold_and_force_seam(self) -> None:
        cfg = RelayCompactionConfig()
        self.assertEqual(cfg.trigger_tokens, 450_000)
        self.assertFalse(should_relay(249_000, config=cfg))
        self.assertFalse(should_relay(449_999, config=cfg))
        self.assertTrue(should_relay(450_000, config=cfg))
        self.assertTrue(should_relay(120_000, force_seam=True, config=cfg))

    def test_2_caller_immutability(self) -> None:
        msgs = _make_trace(20, reasoning_chars=10_000)
        snap = json.dumps(msgs, sort_keys=True)
        out, rep = apply_relay_compaction(msgs, SAMPLE_NOTEBOOK, last_prompt_tokens=460_000, epoch=0)
        self.assertTrue(rep.triggered)
        self.assertEqual(json.dumps(msgs, sort_keys=True), snap)
        self.assertNotEqual(json.dumps(out, sort_keys=True), snap)

    def test_3_relay_shape_and_massive_reduction(self) -> None:
        # 80 turns * ~20K reasoning chars (~450K+ tokens)
        msgs = _make_trace(80, reasoning_chars=20_000, visible_chars=200, tool_chars=1_200)
        out, rep = apply_relay_compaction(msgs, SAMPLE_NOTEBOOK, last_prompt_tokens=475_000, epoch=0)
        self.assertEqual(rep.epoch, 1)
        self.assertEqual(rep.exchanges_kept, 3)
        # System + initial user verbatim
        self.assertEqual(out[0], msgs[0])
        self.assertEqual(out[1], msgs[1])
        # Handoff message at index 2 carries the model's notebook
        self.assertEqual(out[2]["role"], "user")
        self.assertIn("[RELAY HANDOFF — Epoch 1", out[2]["content"])
        self.assertIn("Ruled Out & Why", out[2]["content"])
        # Last 3 exchanges = 6 messages (3 assistant + 3 tool), total = 3 + 6 = 9 messages
        self.assertEqual(len(out), 9)
        self.assertLess(rep.est_tokens_after, 10_000)
        self.assertGreater(rep.est_tokens_before / max(1, rep.est_tokens_after), 25.0)
        # Carried-over assistant reasoning stripped by default
        for m in out[3:]:
            if m["role"] == "assistant":
                self.assertNotIn("reasoning_content", m)

    def test_4_multi_tool_pairing_zero_orphans(self) -> None:
        msgs = _make_trace(12, reasoning_chars=5_000, multi_tool_every=2)
        out, rep = apply_relay_compaction(msgs, SAMPLE_NOTEBOOK, last_prompt_tokens=460_000, epoch=1)
        self.assertEqual(rep.epoch, 2)
        call_ids = {tc["id"] for m in out if m["role"] == "assistant" for tc in m.get("tool_calls", [])}
        tool_ids = {m["tool_call_id"] for m in out if m["role"] == "tool"}
        self.assertEqual(call_ids, tool_ids)
        # Specifically turns 10, 11, 12 must be kept (turns 10 and 12 have 2 tools each -> 5 tool calls)
        self.assertEqual(call_ids, {"call_10_a", "call_10_b", "call_11_a", "call_12_a", "call_12_b"})

    def test_5_multimodal_blocks_preserved_in_recent_exchanges(self) -> None:
        msgs = _make_trace(10, reasoning_chars=4_000)
        # Replace Turn 9's tool output with a multimodal image block
        img_content = [
            {"type": "text", "text": "Rendered CAD view"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA" + ("B" * 4000)}},
        ]
        for m in msgs:
            if m.get("tool_call_id") == "call_9_a":
                m["content"] = img_content
        out, _ = apply_relay_compaction(msgs, SAMPLE_NOTEBOOK, last_prompt_tokens=460_000, epoch=0)
        kept_img = next(m for m in out if m.get("tool_call_id") == "call_9_a")
        self.assertEqual(kept_img["content"], img_content)

    def test_6_empty_notebook_fallback_and_keep_last_reasoning(self) -> None:
        msgs = _make_trace(8, reasoning_chars=2_000)
        cfg = RelayCompactionConfig(keep_last_reasoning=True)
        out, rep = apply_relay_compaction(msgs, "   ", last_prompt_tokens=460_000, epoch=0, config=cfg)
        self.assertIn("No notebook text was produced", out[2]["content"])
        assts = [m for m in out if m["role"] == "assistant"]
        self.assertEqual(len(assts), 3)
        self.assertNotIn("reasoning_content", assts[0])
        self.assertNotIn("reasoning_content", assts[1])
        self.assertIn("reasoning_content", assts[2])
        self.assertIn("Relay Notes", RELAY_NOTEBOOK_PROMPT)

    def test_7_giant_tool_output_capped_across_relay(self) -> None:
        msgs = _make_trace(6, reasoning_chars=1_000, tool_chars=500)
        # Simulate a 600K-char raw tool output in the last exchange (payments-pipeline-fix t=242..244 storm)
        msgs[-1]["content"] = "HEAD_MARKER\n" + ("Z" * 600_000) + "\nTAIL_MARKER"
        out, rep = apply_relay_compaction(msgs, SAMPLE_NOTEBOOK, last_prompt_tokens=284_000, epoch=2)
        self.assertLess(rep.est_tokens_after, 25_000)
        self.assertIn("HEAD_MARKER", out[-1]["content"])
        self.assertIn("TAIL_MARKER", out[-1]["content"])
        self.assertIn("omitted across relay boundary", out[-1]["content"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
