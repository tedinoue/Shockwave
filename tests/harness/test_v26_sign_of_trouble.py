"""Out of the fast lane at a sign of trouble and not at a number of steps."""
import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import task_triage as tt
import tbench_shockwave_agent_v16 as v16
from test_v19_mentor import Env


class Shell(Env):
    """A command with "bad" in it fails."""
    async def exec(self, cmd, **kw):
        r = await super().exec(cmd, **kw)
        return SimpleNamespace(return_code=1, stdout="", stderr="no") if "bad" in cmd else r


def run(steps, *, tier="TIER_1_FAST", go_on=False, more=False, big_prompt_at=0, **kw):
    """steps: one letter a step, "." a command that works, "x" one that fails, "m" a call that cannot be read, "c" words that are cut off, "h" a hand-over; a number is a working command in a reply of that many tokens. more: after each hand-over one more step."""
    looks, n = [], [0]

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
        if "WRITE MARKDOWN ONLY" in str(messages[-1]["content"]):
            return {"content": "# Notebook", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        if "DO NOT CALL TOOLS" in str(messages[-1]["content"]):
            looks.append(n[0])
            return {"content": "PASS", "reasoning_content": "read it", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        n[0] += 1
        if n[0] > len(steps) and not (more and n[0] % 2):
            return {"content": "Done.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        s = steps[n[0] - 1] if n[0] <= len(steps) else "."
        if s in ("c", "h"):
            return {"content": "Hm", "finish_reason": "length" if s == "c" else "stop", "tool_calls": [], "usage": {"prompt_tokens": 10, "completion_tokens": 50}}
        args = "{" if s == "m" else json.dumps({"command": f"{'bad' if s == 'x' else 'echo'} {n[0]}"})
        return {"content": "", "finish_reason": "tool_calls", "usage": {"prompt_tokens": 210_000 if n[0] == big_prompt_at else 10, "completion_tokens": s if isinstance(s, int) else 50},
                "tool_calls": [{"id": f"c{n[0]}", "type": "function", "function": {"name": "bash", "arguments": args}}]}

    start = dict(go_on={"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "job"}, {"role": "assistant", "content": "Done."}], "message": "Now this.", "tier": tier}) if go_on \
        else dict(triage_override=tt.TriageResult(tier=tier, needs_spikes=False, needs_provenance_audit=False, reason="t"))
    with tempfile.TemporaryDirectory() as td:
        out = asyncio.run(v16.run_v16_pipeline(instruction="job", environment=Shell(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=60, **start, **kw))
    return [(e["turn"], e["trigger"]) for e in out["escalations"]], looks, out


def test_a_small_job_that_goes_well_stays_small_however_many_steps_it_takes():
    left, looks, out = run(list("." * 37))                   # the most steps a small job of ours has taken
    assert (left, looks, out["active_tier"], out["finished"]) == ([], [], "TIER_1_FAST", True)
    assert run(list("xxx.xxx.xxx."))[0] == []                # a failure now and then is work


def test_failing_commands_are_no_sign():
    """Slips in the coder's own quick tests; the four puzzles they sent out in a live comparison were all solved (12-27)."""
    left, looks, out = run(list("xxxxxxxx."))
    assert (left, looks, out["active_tier"], out["finished"]) == ([], [], "TIER_1_FAST", True)


def test_a_very_long_reply_is_a_sign():
    assert run([".", v16.TROUBLE_LONG_REPLY, "."])[0] == []
    assert run([".", v16.TROUBLE_LONG_REPLY + 1, "."])[0] == [(2, "a very long reply")]


def test_a_small_job_that_goes_on_is_still_a_small_job():
    """Before, it was watched from its first steps and never left the lane (Pons #22141, point 6)."""
    left, looks, _ = run(list("." * 16), go_on=True)
    assert (left, looks) == ([], [])
    assert run([v16.TROUBLE_LONG_REPLY + 1, "."], go_on=True)[0] == [(1, "a very long reply")]
    assert run(list("." * 16), go_on=True, tier="TIER_2_STANDARD")[1]            # a larger one is watched as before


def test_with_the_callers_test_the_lane_is_left_only_after_it_has_failed():
    async def test():
        return ""
    assert run([v16.TROUBLE_LONG_REPLY + 1, "."], hand_over_test=test)[0] == []


def test_a_callers_test_that_keeps_failing_is_a_sign():
    says = []

    async def test():
        says.append(1)
        return "2 failed" if len(says) <= 2 else ""
    left, looks, out = run(["."], hand_over_test=test, more=True)
    assert left == [(5, "the caller's test keeps failing")] and out["finished"]          # step, hand-over, step, hand-over, step: after the second failure


def test_a_reply_that_was_cut_off_is_a_sign():
    assert run([".", "c", "."])[0] == [(2, "a very long reply")]


def test_a_job_that_has_filled_the_memory_is_not_small():
    left, _, _ = run(list("." * 8), big_prompt_at=4)
    assert [t for _, t in left] == ["it has filled the memory once"]


def test_a_job_of_an_hour_is_not_small_and_the_mentor_asks_its_question(monkeypatch):
    monkeypatch.setattr(v16, "_minutes_since", lambda t0: 61.0)
    left, looks, _ = run(list("." * 8))
    assert left == [(1, "it takes very long")] and looks


def test_there_are_no_partners():
    """Removed in 0.23.0: two calls in 181 runs."""
    assert [t["function"]["name"] for t in v16.V16_TOOLS] == ["bash", "view_image", "notebook"]
    for prompt in (v16.V16_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT_NO_SPIKES, v16.V16_FAST_SYSTEM_PROMPT):
        assert "partner" not in prompt.lower() and "three tools" in prompt


def test_an_old_job_that_goes_on_hears_of_the_tools_it_has():
    """A conversation saved by 0.22 said "spawn_partner" at its top."""
    seen = []

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
        seen.append((messages[0]["content"], [t["function"]["name"] for t in tools]))
        return {"content": "Nothing to change.", "finish_reason": "stop", "tool_calls": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    async def fine():
        return ""
    old_tools = "You have four tools: `bash`, `view_image`, `spawn_partner`, `wait_partner`."
    for now in (v16.V16_FAST_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT_NO_SPIKES):
        for test in (fine, None):
            lean = v16.for_a_caller_with_tests(now)
            old = lean.replace("You have two tools: `bash`, `view_image`.", old_tools).replace("You have two tools:", "You have four tools (spawn_partner, wait_partner):")
            assert "spawn_partner" in old
            seen.clear()
            with tempfile.TemporaryDirectory() as td:
                asyncio.run(v16.run_v16_pipeline(instruction="job", environment=Shell(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=5, hand_over_test=test,
                                                 go_on={"messages": [{"role": "system", "content": old}, {"role": "user", "content": "job"}, {"role": "assistant", "content": "Done."}], "message": "Now this.", "tier": "TIER_1_FAST"}))
            assert seen[0][0] == (lean if test else now) and seen[0][1] == ["bash", "view_image"] + ([] if test else ["notebook"])


def test_a_flood_says_how_the_command_ended_and_no_number_that_may_be_false():
    import tool_output
    flood = "x" * (tool_output.DEGENERATE_LOG_CAP + 1)
    for head, says in (("exit_code=1\n", "ended with exit code 1"), ("", "The command itself has run")):
        text, much = asyncio.run(tool_output.spill_large_tool_output(None, head + flood, tag="t"))
        assert much and says in text and "2,097,152" in text and "2,097,1" not in text.replace("2,097,152", ""), text
