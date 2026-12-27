"""The critic: the job text is its yardstick, a PASS without thinking is asked again with the plan out of sight, and every look records whether it thought (2026-12-26)."""
import cached_reviewer as crev
import tbench_shockwave_agent_v16 as v16

PLAN = "## PHASE 0 CONTRACT (AGREED BY WORKER, PARTNER & CRITIC | rounds=1 | wall=1.0s)\n\n### AGREED PROJECT_SPEC.md\n\nlooks in the last hour [VERIFIED: task text]\n\n---\na rule in the plan"
FIRST = "JOB: every look since at least an hour.\n\n" + PLAN + "\n\n---\nSTAGE 1 EXECUTION BEGINS NOW. Your agreed ..."
TALK = [{"role": "system", "content": "s"}, {"role": "user", "content": FIRST}, {"role": "assistant", "content": "done"}]


def look(reply, thinking="", finish="stop", **kw):
    seen = []

    def chat(base_url, model, messages, tools, tool_choice, max_tokens, timeout=0.0, reasoning_effort=None):
        seen.append(messages)
        return {"content": reply, "reasoning_content": thinking, "finish_reason": finish, "usage": {"completion_tokens": 3}}

    return crev.run_cached_reviewer("http://127.0.0.1:9", "m", TALK, [], reason="t", chat_fn=chat, **kw), seen[0][-1]["content"]


def test_the_job_text_comes_last_and_only_to_the_critic():
    _, tail = look("PASS", job="Every look since at least an hour.")
    assert tail.startswith(crev.REVIEWER_TAIL_PROMPT) and "<<<\nEvery look since at least an hour.\n>>>" in tail
    assert tail.endswith("reply with the single word PASS.")
    _, tail = look("PROGRESS", job="Every look since at least an hour.", role="mentor")
    assert "Every look" not in tail
    assert look("PASS")[1] == crev.REVIEWER_TAIL_PROMPT


def test_a_job_with_braces_stays_word_for_word():
    assert '{"a": {job}}' in look("PASS", job='Write {"a": {job}} to the file.')[1]


def test_each_look_says_whether_it_thought_and_whether_it_was_cut():
    r, _ = look("PASS")
    assert r.passed and r.thinking_chars == 0 and not r.thinking_cut
    r, _ = look("PASS", thinking=" I read it. ")
    assert r.thinking_chars == len("I read it.") and not r.thinking_cut
    assert look("A fault.", thinking="Hmm.\n\n" + crev.ENDED_BY_ENGINE)[0].thinking_cut
    assert look("A fau", thinking="Hmm.", finish="length")[0].thinking_cut


def test_the_whole_reply_is_kept():
    long = "A fault. " * 400
    assert look(long)[0].raw_content == long.strip()


def test_the_plan_is_found_and_left_out_word_for_word():
    assert v16._plan_in(TALK) == PLAN                                         # a rule inside the plan does not end it
    out = crev.without_plan(TALK, v16._plan_in(TALK))
    assert out[1]["content"] == FIRST.replace(PLAN, crev.PLAN_LEFT_OUT) and "JOB: every look" in out[1]["content"]
    assert TALK[1]["content"] == FIRST and out[0] == TALK[0] and out[2] == TALK[2]
    one = "JOB\n\n## THE PLAN (`PROJECT_SPEC.md`)\n\nread\n\n---\nthis" + v16.CALLER_DIRECTIVE
    assert v16._plan_in([{"role": "user", "content": one}]) == "## THE PLAN (`PROJECT_SPEC.md`)\n\nread\n\n---\nthis"


def test_the_plan_is_found_in_a_deep_job_with_the_callers_tests_too():
    talk = [{"role": "user", "content": "JOB\n\n" + PLAN + v16.CALLER_DIRECTIVE + " The plan is pinned above."}]
    assert v16._plan_in(talk) == PLAN


def test_every_form_the_pipeline_writes_is_found():
    """The headings stand in two files; if one is renamed, this fails and not the repair in silence."""
    import inspect
    import phase0_spec_gate as p0
    src = inspect.getsource(v16)
    assert '"## PHASE 0 CONTRACT (' in inspect.getsource(p0.format_agreed_contract).replace('f"', '"')
    assert "## THE PLAN (`PROJECT_SPEC.md`)" in src and '"STAGE 1 EXECUTION BEGINS NOW.' in src and "Look at the workspace files" in v16.CALLER_DIRECTIVE


def test_without_a_plan_nothing_is_left_out():
    talk = [{"role": "user", "content": "JOB"}, {"role": "tool", "content": "x"}]
    assert v16._plan_in(talk) == "" and crev.without_plan(talk, "") == talk
