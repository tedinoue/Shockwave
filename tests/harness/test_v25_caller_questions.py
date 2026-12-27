"""The coder may ask, and a job goes on with the caller's next message (2026-12-26, 17:21; interface:)."""
import asyncio
import json
import tempfile
from pathlib import Path

import caller_questions as ask
import task_triage as tt
import tbench_shockwave_agent_v16 as v16
from test_v19_mentor import Env

JOB = "Write the gate.\n\nstuck(now): True when every look since at least `stuck_s` said\npaused. Nothing else changes."
Q = {"sentence": "True when every look since at least stuck_s said paused.", "case": "One look so far, just now, and it said paused.",
     "readings": [{"reading": "all looks in the last stuck_s", "gives": "True at once"}, {"reading": "the pause has lasted stuck_s", "gives": "False"}], "built": "The pause must have lasted."}


def run(script, *, may_ask=True, **kw):
    """The pipeline with a coder that does what the script says, one entry a turn: a tool call (name, arguments) or its last words. -> result, what it saw each turn, the tools on offer."""
    saw, tools_seen = [], []

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=600.0):
        usage = {"prompt_tokens": 100, "completion_tokens": 10}
        if "DO NOT CALL TOOLS" in str(messages[-1]["content"]):
            return {"content": "PASS", "reasoning_content": "read it", "finish_reason": "stop", "tool_calls": [], "usage": usage}
        step = script[min(len(saw), len(script) - 1)]
        saw.append([dict(m) for m in messages])
        tools_seen.append([t["function"]["name"] for t in tools])
        if isinstance(step, str):
            return {"content": step, "finish_reason": "stop", "tool_calls": [], "usage": usage}
        return {"content": "", "finish_reason": "tool_calls", "usage": usage, "tool_calls": [{"id": f"c{len(saw)}", "type": "function", "function": {"name": step[0], "arguments": json.dumps(step[1])}}]}

    with tempfile.TemporaryDirectory() as td:
        out = asyncio.run(v16.run_v16_pipeline(instruction=kw.pop("instruction", JOB), environment=Env(), base_url="http://127.0.0.1:9", model="m", chat_fn=chat, logs_dir=Path(td), max_turns=20, may_ask=may_ask,
                                               **({} if "go_on" in kw else dict(triage_override=tt.TriageResult(tier="TIER_1_FAST", needs_spikes=False, needs_provenance_audit=False, reason="t"))), **kw))
        saved = [json.loads(f.read_text()) for f in sorted(Path(td).glob("messages_ckpt_*_handover.json"))]
    return out, saw, tools_seen, saved


def test_a_question_comes_back_with_the_finished_work():
    out, saw, _, _ = run([("ask_caller", Q), "Done. I built the pause that has lasted."])
    assert out["finished"] and out["stopped_reason"] == ""
    assert out["questions"] == [{**Q, "stopped": False, "by": "coder"}]
    assert saw[1][-1]["content"] == ask.NOTED


def test_the_same_question_twice_counts_once():
    assert len(run([("ask_caller", Q), ("ask_caller", Q), "Done."])[0]["questions"]) == 1


def test_a_stop_ends_the_run_neither_finished_nor_failed_and_keeps_the_conversation():
    out, saw, _, saved = run([("ask_caller", {**Q, "stop": True}), "never reached"])
    assert (out["finished"], out["stopped_reason"], len(saw)) == (False, "question", 1)
    assert out["questions"][0]["stopped"] is True
    assert saved and saved[-1]["messages"][-1]["content"] == ask.STOPPED


def test_without_somebody_who_can_answer_there_is_no_such_tool():
    out, saw, tools, _ = run([("ask_caller", Q), "Done."], may_ask=False)
    assert "ask_caller" not in tools[0] and out["questions"] == [] and "Unknown tool" in saw[1][-1]["content"]
    assert "ask_caller" in run(["Done."])[2][0]


def test_what_is_no_question_goes_back_to_the_coder():
    same = [{"reading": "a", "gives": "True"}, {"reading": "b", "gives": "true."}]
    for change, word in (({"sentence": "True when the pause has lasted."}, "word for word"), ({"sentence": ""}, "word for word"), ({"case": " "}, "`case`"), ({"readings": Q["readings"][:1]}, "two readings"),
                         ({"readings": same}, "two readings"), ({"readings": None}, "two readings"), ({"readings": ["a", "b"]}, "two readings"), ({"built": ""}, "`built`")):
        q, wrong = ask.read_question({**Q, **change}, JOB)
        assert q is None and word in wrong, (change, wrong)


def test_a_quote_may_differ_in_line_breaks_and_marks_only():
    assert ask.read_question(Q, JOB)[0]                       # the job breaks the line and writes `stuck_s`
    assert not ask.read_question({**Q, "sentence": "every look within the last stuck_s said paused"}, JOB)[0]


def test_the_quote_must_name_one_place():
    job = JOB + " refusal: the newest look is older than stale_s, or paused."
    for few in ("paused", "stuck", "look"):
        q, wrong = ask.read_question({**Q, "sentence": few}, job)
        assert q is None and "several places" in wrong, few
    assert ask.read_question(Q, job)[0]
    assert "word for word" in ask.read_question({**Q, "sentence": "ause"}, job)[1]            # a piece of a word is no word


def test_who_stops_need_not_name_what_is_built():
    assert ask.read_question({**Q, "built": "", "stop": True}, JOB)[0]["stopped"] is True


def test_the_job_goes_on_with_the_next_message():
    first = [{"role": "system", "content": "s"}, {"role": "user", "content": JOB}, {"role": "assistant", "content": "Done."}]
    kept = json.dumps(first)
    out, saw, _, saved = run(["Nothing to change: it is built that way."], go_on={"messages": first, "message": "Your reading was right.", "tier": "TIER_2_STANDARD"},
                             instruction=JOB + "\n\nYour reading was right.")
    assert [m["content"] for m in saw[0]] == ["s", JOB + "\n\n" + ask.ASK_RULE, "Done.", "Your reading was right."] and json.dumps(first) == kept
    assert out["finished"] and out["active_tier"] == "TIER_2_STANDARD" and out["triage"] is None and out["phase0"] is None
    assert saved[-1]["messages"][:4] == saw[0]


def test_no_change_is_a_good_answer_only_in_a_job_that_goes_on(monkeypatch):
    async def nothing(environment):
        return True
    monkeypatch.setattr(v16, "_nothing_changed", nothing)
    out, saw, _, _ = run(["Nothing to change."], go_on={"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": JOB}], "message": "Your reading was right."})
    assert out["finished"] and len(saw) == 1
    out, saw, _, _ = run(["Nothing to change."])                                             # a new job is asked once why nothing changed
    assert len(saw) == 2 and saw[1][-1]["content"] == v16.NO_CHANGE_NOTE


def test_the_coder_is_told_that_it_may_ask_in_every_lane_and_only_where_somebody_can_answer():
    text = lambda saw: "\n".join(str(m["content"]) for m in saw[0])      # noqa: E731
    assert text(run(["Done."])[1]).count(ask.ASK_RULE) == 1                                      # the fast lane, which has no other rules
    assert ask.ASK_RULE not in text(run(["Done."], may_ask=False)[1])
    assert v16.CODER_RULES.count(ask.WARNINGS) == 1 and "ask_caller" not in v16.CODER_RULES       # a benchmark keeps the words it had
    old = [{"role": "system", "content": "s"}, {"role": "user", "content": JOB + "\n\n" + v16.CODER_RULES}, {"role": "assistant", "content": "Done."}]
    for may in (True, False):                                                                     # a job from before that goes on
        t = text(run(["Done."], go_on={"messages": old, "message": "Go on."}, may_ask=may)[1])
        assert (t.count(ask.WARNINGS_ASK), t.count(ask.ASK_RULE), t.count(ask.WARNINGS)) == ((1, 1, 0) if may else (0, 0, 1))


def test_the_plan_carries_no_stamp_where_somebody_can_answer():
    import phase0_spec_gate as p0
    plan = p0.format_agreed_contract(p0.Phase0Result(agreed=True, rounds_used=1, max_rounds=2, project_spec="the project", test_spec="the tests", critic_final="", repo_snapshot="", workspace_clean=True,
                                                     modified_paths=[], wall_s=1.0, total_in=0, total_out=0, total_cache=0))
    first = JOB + "\n\n" + plan + "\n\n---\nSTAGE 1 EXECUTION BEGINS NOW. Your agreed `PROJECT_SPEC.md`, independent `TEST_SPEC.md`, and more."
    for system in (v16.V16_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT_NO_SPIKES):
        talk = [{"role": "system", "content": system}, {"role": "user", "content": first}, {"role": "tool", "content": "AGREED stays in what a tool said"}]
        assert "agreed" in system and "AGREED" in first
        ask.tell_the_coder(talk)
        both = talk[0]["content"] + talk[1]["content"]
        assert "agreed" not in both.lower() and "independent `TEST" not in both
        assert "not confirmed by the caller" in both and "strict metric" in both and "the project" in both
        assert v16._plan_in(talk) and talk[2]["content"].startswith("AGREED")


def test_it_can_go_on_again_from_what_was_saved():
    a = run(["Done."])[3][-1]["messages"]
    b = run(["Done again."], go_on={"messages": a, "message": "Now also do this.", "tier": "TIER_1_FAST"})[3][-1]["messages"]
    assert [m["content"] for m in b if m["role"] == "assistant"] == ["Done.", "Done again."] and b[len(a)]["content"] == "Now also do this."


def test_a_job_with_the_callers_test_goes_on_in_every_lane():
    """The first job already put the word about the caller's tests into the system prompt; the second finds it there."""
    passed = []

    async def test():
        passed.append(1)
        return ""
    for system in (v16.V16_FAST_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT_NO_SPIKES):
        once = v16.for_a_caller_with_tests(system)
        assert once.count(v16.CALLER_TESTS) == 1 and v16.for_a_caller_with_tests(once) == once
    a = run(["Done."], hand_over_test=test)[3][-1]["messages"]
    out, saw, _, _ = run(["Done again."], hand_over_test=test, go_on={"messages": a, "message": "Now also do this.", "tier": "TIER_1_FAST"})
    assert out["finished"] and len(passed) == 2 and saw[0][0]["content"] == a[0]["content"]


def test_a_sign_makes_two_results_different():
    for a, b in ((">= 5", "<= 5"), ("-1", "1"), ("[0]", "0"), ("x != y", "x == y")):
        assert ask.read_question({**Q, "readings": [{"reading": "a", "gives": a}, {"reading": "b", "gives": b}]}, JOB)[0], (a, b)


def test_going_on_leaves_the_callers_notebook_alone():
    book = v16._nb.Notebook()
    book.write("coder", "WORKS", "x", "ran", "n = 3")
    items = book.items
    kept = json.dumps(items)
    seen = {}
    real = v16._nb.Notebook

    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen["book"] = self
    v16._nb.Notebook = Spy
    try:
        run(["Done."], go_on={"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": JOB}], "message": "Go on.", "notebook": items})
    finally:
        v16._nb.Notebook = real
    seen["book"].items[0]["text"] = "changed"
    assert json.dumps(items) == kept


def test_a_tested_job_that_goes_on_without_a_test_is_not_told_that_the_caller_tests():
    """The old test passed before the new work, so the house gives none: nobody tests, and the coder has to do it again."""
    async def test():
        return ""
    for tier in ("TIER_1_FAST", "TIER_2_STANDARD"):
        a = run(["Done."], hand_over_test=test)[3][-1]["messages"]
        assert sum(str(m["content"]).count(v16.CALLER_TESTS) for m in a) == 2                   # the system prompt and the first message
        kept = json.dumps(a)
        _, saw, tools, _ = run(["Done again."], go_on={"messages": a, "message": "Now also do this.", "tier": tier})
        assert v16.CALLER_TESTS not in json.dumps(saw[0]) and json.dumps(a) == kept
        assert saw[0][0]["content"] == v16.V16_FAST_SYSTEM_PROMPT and "notebook" in tools[0]
        assert v16.FAST_CLOSING in saw[0][1]["content"] and JOB in saw[0][1]["content"]


def test_every_system_prompt_comes_back_whole_when_the_callers_test_is_gone():
    for system in (v16.V16_FAST_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT, v16.V16_SYSTEM_PROMPT_NO_SPIKES):
        for may in (True, False):
            talk, want = ([{"role": "system", "content": c}, {"role": "user", "content": JOB}] for c in (v16.for_a_caller_with_tests(system), system))
            if may:
                ask.tell_the_coder(talk)
                ask.tell_the_coder(want)
            assert v16.without_the_callers_tests(talk[0]["content"]) == want[0]["content"]
        assert v16.without_the_callers_tests(system) == system
    old = "A prompt of another release. " + v16.CALLER_TESTS
    assert v16.without_the_callers_tests(old) == "A prompt of another release. " + v16.FAST_CLOSING


def test_readings_in_another_form_end_nothing():
    assert ask.read_question({**Q, "readings": json.dumps(Q["readings"])}, JOB)[0]["readings"] == Q["readings"]
    for odd in (3, True, "no json", "3", {"reading": "a", "gives": "b"}, [1]):
        q, wrong = ask.read_question({**Q, "readings": odd}, JOB)
        assert q is None and "two readings" in wrong, odd


def test_a_sentence_that_stands_twice_can_be_asked_with_its_neighbours():
    job = JOB + "\n\nThe caller quotes it: True when every look since at least stuck_s said paused. What did you build?"
    q, wrong = ask.read_question(Q, job)
    assert q is None and "before or after" in wrong
    assert ask.read_question({**Q, "sentence": Q["sentence"] + " Nothing else changes."}, job)[0]


def test_the_release_can_be_read_by_python_3_11():
    """In 3.11 a backslash inside the braces of an f-string is a syntax error, which 3.12 does not show."""
    import ast
    for f in ("caller_questions", "notebook", "notebook_critic", "cached_reviewer", "epoch_compactor", "phase0_spec_gate", "tbench_shockwave_agent_v16", "unified_432_runner"):
        src = (Path(ask.__file__).parent / f"{f}.py").read_text()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.FormattedValue):
                assert "\\" not in (ast.get_source_segment(src, node.value) or ""), (f, node.lineno)
