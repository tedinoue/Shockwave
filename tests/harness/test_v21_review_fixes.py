#!/usr/bin/env python3
"""0.21.0: the repairs after the code review of 2026-12-24 (points 1, 4, 5, 6 and 28)."""
from __future__ import annotations

import asyncio
import http.client
import os
import subprocess
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "shockwave" / "harness"), str(Path(__file__).resolve().parent)]
import partner_runner as pr  # noqa: E402
import unified_432_runner as u  # noqa: E402
from test_v19_mentor import go  # noqa: E402


class TestMemoryReset(unittest.TestCase):
    def test_with_notes_the_memory_is_reset(self) -> None:
        out, *_ = go(["PROGRESS"], think=60_000, max_turns=6)
        self.assertEqual(out["stage_counts"]["relay"], {"ran": 1, "errors": 0})
        self.assertTrue(any("# Notebook" in m for m in out["coder_sees"][-1]))

    def test_without_notes_the_memory_stays(self) -> None:
        for kw in ({"think": 60_000}, {"big_prompt_at": 2}):
            out, *_ = go(["PROGRESS"], max_turns=6, notebook="", **kw)
            relay = out["stage_counts"]["relay"]
            self.assertEqual(relay["ran"], 0, kw)
            self.assertGreaterEqual(relay["errors"], 2, kw)          # asked twice, and it shows
            last = out["coder_sees"][-1]
            self.assertFalse([m for m in last if "RELAY HANDOFF" in m or "FRESH START" in m], kw)
            sizes = [len(x) for x in out["coder_sees"]]
            self.assertEqual(sizes, sorted(sizes), kw)                # nothing was ever taken away


class TestOddArguments(unittest.TestCase):
    def test_a_number_as_a_model_writes_it(self) -> None:
        for given, want in ((60, 60), ("60", 60), ("60s", 60), ("90 seconds", 90), (30.5, 30), ("2m", 120), ("soon", 120), (None, 120), ("", 120), (-5, 120), (0, 120), ([1], 120)):
            self.assertEqual(pr.whole_number(given, 120), want, given)

    def test_a_long_output_that_cannot_be_saved(self) -> None:
        class Env:
            async def upload_file(self, a, b):
                raise RuntimeError("docker cp upload failed (1)")
        text, bad = asyncio.run(pr.spill_large_tool_output(Env(), "x" * 50_000, tag="t"))
        self.assertFalse(bad)
        self.assertIn("could not be saved", text)
        self.assertNotIn("/tmp/sw_tool_out", text)


class TestEngineAway(unittest.TestCase):
    def test_which_errors_mean_away(self) -> None:
        http_err = lambda c: urllib.error.HTTPError("u", c, "m", None, None)      # noqa: E731
        for e in (http_err(502), http_err(503), ConnectionRefusedError(), http.client.RemoteDisconnected("x"), http.client.IncompleteRead(b""),
                  urllib.error.URLError(ConnectionRefusedError())):
            self.assertTrue(u._engine_away(e), e)
        for e in (u.BrokenReply("x"), http_err(400), http_err(500), TimeoutError(), urllib.error.URLError(TimeoutError()), ValueError()):
            self.assertFalse(u._engine_away(e), e)

    def _calls(self, errors, wait_s=900.0):
        real, naps, left, limit = u.stream_chat_unified, [], list(errors), u.ENGINE_WAIT_S

        def chat(*a, **k):
            if left:
                raise left.pop(0)
            return {"content": "hello"}
        u.stream_chat_unified, u.time, u.ENGINE_WAIT_S = chat, SimpleNamespace(sleep=naps.append, monotonic=time.monotonic), wait_s
        try:
            return u._chat_waiting("url", "m", []), naps
        finally:
            u.stream_chat_unified, u.time, u.ENGINE_WAIT_S = real, time, limit

    def test_it_waits_and_goes_on(self) -> None:
        res, naps = self._calls([ConnectionRefusedError()] * 5)
        self.assertEqual((res["content"], naps), ("hello", [10] * 5))

    def test_it_gives_up_in_the_end_and_at_once_on_other_errors(self) -> None:
        with self.assertRaises(ConnectionRefusedError):
            self._calls([ConnectionRefusedError()] * 5, wait_s=0.0)
        with self.assertRaises(ValueError):
            self._calls([ValueError()])


class TestSettingsOnce(unittest.TestCase):
    def test_no_model_name_no_run(self) -> None:
        real, answers = u._ms.detect_loaded_model, []
        u._ms.detect_loaded_model = lambda url: answers.pop(0)          # ("", None) is what it returns when the engine does not answer
        u.time = SimpleNamespace(sleep=lambda s: None)
        try:
            answers[:] = [("", None), ("", None), ("Qwen4-35B-A3B-MXFP8", ["xhigh", "high", "low", "none"])]
            prof = u._profile_for_run("x")
            self.assertEqual((prof.loaded_model, prof.profile_name), ("Qwen4-35B-A3B-MXFP8", "Qwen4-35B-A3B"))
            answers[:] = [("", None)] * 6
            with self.assertRaises(SystemExit):
                u._profile_for_run("x")
        finally:
            u._ms.detect_loaded_model, u.time = real, time


@unittest.skipUnless(subprocess.run(["docker", "image", "inspect", u.DEFAULT_DOCKER_IMAGE], capture_output=True).returncode == 0, "no container image here")
class TestContainer(unittest.TestCase):
    def setUp(self) -> None:
        self.env = u.IsolatedDockerEnv(f"swtest-{os.getpid()}")
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()

    def run_(self, cmd: str, t: int = 20) -> u.ExecRes:
        return asyncio.run(self.env.exec(cmd, timeout_sec=t))

    def test_a_program_that_times_out_is_gone(self) -> None:
        r = self.run_("echo started; exec -a slowpoke python3 -c 'while True: pass'", 5)
        self.assertEqual(r.return_code, 124)
        self.assertIn("started", r.stdout)                  # what it printed before is not lost
        self.assertIn("Timed out after 5s", r.stderr)
        self.assertEqual(self.run_("cat /proc/[0-9]*/cmdline | tr '\\0' ' ' | grep -c 'while True: [p]ass'").stdout.strip(), "0")

    def test_plain_commands_are_as_before(self) -> None:
        r = self.run_("cd /app; echo out; echo err >&2; exit 3")
        self.assertEqual((r.return_code, r.stdout, r.stderr), (3, "out\n", "err\n"))
        self.assertEqual(self.run_("cat <<'EOF' | python3 -\nprint(6*7)\nEOF").stdout, "42\n")

    def test_endless_output_does_not_fill_the_memory(self) -> None:
        r = self.run_("yes", 5)
        self.assertEqual((r.return_code, len(r.stdout)), (124, 4 << 20))


if __name__ == "__main__":
    unittest.main()
