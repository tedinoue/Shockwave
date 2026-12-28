#!/usr/bin/env python3
"""mcp_server.py — FastMCP Server & CLI for offloading Claude and Gemini work to DGX Spark (:8001).

Exposes 5 tools tuned for DGX Spark-Shockwave (`Qwen4-35B-A3B` Basalt or `Flash-Next` Hibana):
  - `spark_status`: Check `:8001` liveness, detected engine (`qwen4`|`hibana`), and exposed model aliases.
  - `spark_ask`: Offload a single task with zero caller model/gear picking (`task_hint` optional semantic hint, `temperature=0.0` default).
  - `spark_batch`: Fan out parallel tasks into Spark's batch window with shared prefix KV reuse across `(shared_system, shared_context)` and optional `"group"` domain-wave batching.
  - `spark_verify`: Deep verification / audit / AI-rater content judge (`task_hint='review'`, `temperature=1.0`).
  - `spark_check_code`: Independent red-team check-and-fix of code a voice wrote (thinking on, xhigh, temperature 0.5); returns the checker's reply ending with the complete code.

CLI usage (same client, zero extra dependencies):
  python3 shared/spark_offload/mcp_server.py --cli status
  python3 shared/spark_offload/mcp_server.py --cli ask "Summarize this diff..."
  python3 shared/spark_offload/mcp_server.py --cli verify "Check whether this proof holds..."

CONTENT-JUDGMENT-REVIEWED: MCP tool wrappers and CLI argument parsing delegating all reasoning to the model on :8001.
"""
from __future__ import annotations

import argparse
import re
import asyncio
import json
import os
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import client as sc  # noqa: E402
import coding as sc_coding  # noqa: E402

try:
    import jobs as sw_jobs  # noqa: E402
except ImportError:         # it needs a Unix system; the other tools do not
    sw_jobs = None

VERIFY_SYSTEM_PROMPT = (
    "You are a rigorous technical verifier and adversarial reviewer. "
    "Check edge cases, arithmetic, invariants, and subtle failure modes step by step, "
    "then give a concise, direct verdict with exact evidence."
)


VERIFY_TEMPERATURE = 1.0


def _format_verify_prompt(question: str, candidate: str = "") -> str:
    if candidate and candidate.strip():
        return (
            f"Task / Verification Question:\n{question.strip()}\n\n"
            f"Candidate Under Review:\n{candidate.strip()}"
        )
    return question.strip()


def run_verify(
    question: str,
    candidate: str = "",
    context: str = "",
    max_tokens: int = sc.DEFAULT_MAX_TOKENS,
    include_thinking: bool = False,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Shared implementation for MCP `spark_verify` and `--cli verify` (`task_hint='review'`, `temperature=1.0`)."""
    return sc.stream_chat_completion(
        _format_verify_prompt(question, candidate),
        system=VERIFY_SYSTEM_PROMPT,
        context=context,
        task_hint="review",
        max_tokens=max_tokens,
        temperature=VERIFY_TEMPERATURE,
        include_thinking=include_thinking,
        base_url=base_url,
    )


# spark_check_code: the approved independent code check (Ted 2026-12-12 18:21-18:34).
# Settings: thinking on, xhigh (low/medium/off eliminated: off found the 3677 bug 1/4, low botched 2/3 fixes),
# temperature 0.5 (0 and 0.5 both found+fixed 3677; router warns t=0 with thinking can loop).
# Prompt is the 12-12 red-team prompt that rescued 9/17 LCB failures, generalised from one solution to a code change.
# Fixed text first, all variable content at the tail (PROMPT_RULES 1).
CHECK_SYSTEM_PROMPT = (
    "You are an adversarial code reviewer red-teaming code another engineer wrote. "
    "This call has no tools: the intent, the code and any surrounding context are pasted below, and nothing else is available.\n"
    "Carefully verify the logic, edge cases, error handling, types, resource use, and how the code interacts with the surrounding code shown.\n"
    "Try to construct counterexamples that break the code.\n"
    "Say briefly what you found and what you changed.\n"
    "If you find any bug, fix it and output the complete corrected code inside a single code block at the end.\n"
    "If the code is already completely correct, output it unchanged inside a single code block at the end."
)
CHECK_EFFORT = "xhigh"
CHECK_TEMPERATURE = 0.5
CHECK_MAX_TOKENS = 65536
CHECK_TIMEOUT_S = 1200.0


def _format_check_prompt(code: str, intent: str = "") -> str:
    parts = []
    if intent and intent.strip():
        parts.append(f"=== INTENT (what the code is meant to do) ===\n{intent.strip()}")
    parts.append(f"=== CODE UNDER REVIEW ===\n{code.strip()}")
    return "\n\n".join(parts)


def run_check_code(code: str, intent: str = "", context: str = "", include_thinking: bool = False,
                   base_url: str | None = None) -> dict[str, Any]:
    """Check and fix (Ted 12-12 20:27: no fixed return format for a script to parse). `content` is the
    checker's own reply: what it found and changed, ending with the complete code (fixed, or unchanged).
    The caller reads it. Only failures that do not depend on the model's wording set ok=False."""
    if not code or not code.strip():
        return {"ok": False, "error": "no code given"}
    res = sc.stream_chat_completion(
        _format_check_prompt(code, intent),
        system=CHECK_SYSTEM_PROMPT,
        context=context,
        task_hint="review",
        reasoning_effort=CHECK_EFFORT,
        temperature=CHECK_TEMPERATURE,
        max_tokens=CHECK_MAX_TOKENS,
        timeout=CHECK_TIMEOUT_S,
        include_thinking=include_thinking,
        base_url=base_url,
    )
    if not res.get("ok"):
        return res
    if res.get("engine") != "qwen4":
        # The xhigh setting is only sent to qwen4; any other engine ran an unmeasured setting (Ted 12-12 18:21).
        res["ok"] = False
        res["error"] = f"engine={res.get('engine')!r}: xhigh not applied; check not trustworthy"
    elif res.get("finish_reason") != "stop":
        res["ok"] = False
        res["truncated"] = True
        res["error"] = f"finish_reason={res.get('finish_reason')!r}: checker reply incomplete"
    elif not (res.get("content") or "").strip():
        res["ok"] = False
        res["error"] = "checker returned an empty reply"
    return res


def run_ask_then_check(prompt: str, *, system: str = "", context: str = "", task_hint: str | None = None,
                       max_tokens: int = sc.DEFAULT_MAX_TOKENS, temperature: float | None = None, include_thinking: bool = False,
                       base_url: str | None = None) -> dict[str, Any]:
    """Write-then-check (Ted 12-12 18:50, 20:27): the answer, then the exact spark_check_code pass on it.
    The checker sees the task as intent and the answer as code, never the writer's reasoning. When the check
    succeeds, its reply (ending with the complete code) becomes `content`; `original_content` keeps the writer's."""
    res = sc.stream_chat_completion(prompt, system=system, context=context, task_hint=task_hint,
                                    max_tokens=max_tokens, temperature=temperature,
                                    include_thinking=include_thinking, base_url=base_url)
    if not res.get("ok") or not (res.get("content") or "").strip():
        res["check"] = {"ok": False, "error": "writer returned no answer to check"}
        res["ok"] = False
        res["error"] = res.get("error") or "writer returned no answer; not checked"
        return res
    if res.get("finish_reason") != "stop":
        msg = f"writer answer incomplete (finish_reason={res.get('finish_reason')!r}); not checked"
        res["check"] = {"ok": False, "truncated": True, "error": msg}
        res["ok"] = False
        res["error"] = msg
        return res
    # The task is the intent; the writer's system prompt and reference context go to the checker's context
    # slot, labelled as reference, so the checker does not take them as instructions to itself.
    ref = "\n\n".join(x for x in (
        f"=== WRITER'S INSTRUCTIONS (reference only) ===\n{system.strip()}" if system.strip() else "",
        f"=== REFERENCE CONTEXT ===\n{context.strip()}" if context.strip() else "") if x)
    res["check"] = run_check_code(res["content"], intent=prompt, context=ref, base_url=base_url)
    if res["check"].get("ok"):
        res["original_content"] = res["content"]
        res["content"] = res["check"]["content"]
        res["checked"] = True
        # Top-level usage/elapsed/finish_reason describe the writer call; the check pass's are under res["check"].
    else:
        res["ok"] = False
        res["error"] = "answer written, but the check failed: " + str(res["check"].get("error") or "")
    return res


def build_mcp_server():
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP(
        "spark-offload",
        instructions=(
            "Local zero-API-cost DGX Spark-Shockwave offload engine (:8001, auto-detects Qwen4-35B-A3B NVFP4 Basalt "
            "or Qwen3.8-Flash-Next Hibana). Zero caller model or gear picking: all calls route through the active "
            "Spark auto-router (`qwen4-35b-a3b-auto` on Basalt; `flashnext-auto` on Hibana) with `temperature=0.0` default "
            "and optional semantic `task_hint` (`'chat'`, `'coding'`, `'review'`, `'work'`, `'watcher'`). "
            "Prefer `spark_batch` whenever you have 2-12 independent file summaries, test suites, module checks, "
            "or AI-rater judgments (pass `group` labels for mixed domains to avoid tail stragglers) so Spark shares "
            "prefix KV cache across `(shared_system, shared_context)`. "
            "Use `spark_verify` for math audits and AI-rater judgments; use `spark_check_code` to check code you wrote."
        ),
    )

    @mcp.tool()
    async def spark_status() -> dict[str, Any]:
        """Check whether DGX Spark-Shockwave (:8001) is online, detect the active engine (`qwen4`|`hibana`), and list available models."""
        return await asyncio.to_thread(sc.check_status)

    @mcp.tool()
    async def spark_ask(
        prompt: str,
        task_hint: str | None = None,
        system: str = "",
        context: str = "",
        max_tokens: int = sc.DEFAULT_MAX_TOKENS,
        temperature: float | None = None,
        include_thinking: bool = False,
        check: bool = False,
    ) -> dict[str, Any]:
        """Offload one task to DGX Spark-Shockwave (`Qwen4-35B-A3B` Basalt or `Flash-Next` Hibana).

        Args:
            prompt: Task instruction or question.
            task_hint: Optional semantic hint (`'chat'`, `'coding'`, `'review'`, `'work'`, `'watcher'`);
                       omit (`None`) to let the Spark auto-router classify directly.
            system: Optional system prompt (placed first for prefix-cache reuse).
            context: Optional shared reference text/code (placed before prompt for prefix-cache reuse).
            max_tokens: Maximum output tokens including thinking (default 16384; Basalt reserves 4096 for the answer, so a value <= 4096 leaves ~1 thinking token).
            temperature: Optional sampling temperature (`None` lets `qwen4_router.py` apply hybrid default:
                         `0.0` coding/tools/work, `1.0` hard-reasoning/chat; pass explicit float to override).
            include_thinking: If True, returns full `<think>` trace in `thinking`.
            check: Write-then-check. When True, the answer is then run through the exact `spark_check_code`
                   pass (task as intent; from seconds to ~12 minutes; median ~1 minute on 12-12 runs). When the check succeeds,
                   `content` becomes the checker's reply (what it found and changed, ending with the complete
                   code; if it has no code, use `original_content`), `original_content` keeps the writer's answer, and
                   `checked` is True. Top-level usage/timing are the writer's; the check's are under `check`. Use it when
                   asking Shockwave to write code.
        """
        if check:
            return await asyncio.to_thread(
                run_ask_then_check, prompt, system=system, context=context, task_hint=task_hint,
                max_tokens=max_tokens, temperature=temperature, include_thinking=include_thinking,
            )
        return await asyncio.to_thread(
            sc.stream_chat_completion,
            prompt,
            system=system,
            context=context,
            task_hint=task_hint,
            max_tokens=max_tokens,
            temperature=temperature,
            include_thinking=include_thinking,
        )

    @mcp.tool()
    async def spark_batch(
        tasks: list[dict[str, Any]],
        shared_system: str = "",
        shared_context: str = "",
        task_hint: str | None = None,
        max_tokens: int = sc.DEFAULT_MAX_TOKENS,
        temperature: float | None = None,
        max_concurrency: int = 6,
        include_thinking: bool = False,
    ) -> dict[str, Any]:
        """Fan out 2..16 independent tasks concurrently into DGX Spark-Shockwave's parallel batch window.

        Args:
            tasks: List of `{"id": "t1", "prompt": "..."}` dicts (optional per-task `"task_hint"`, `"max_tokens"`, or `"group"` for homogeneous domain waves).
            shared_system: Optional common system prompt shared across all tasks (prefilled once in KV cache).
            shared_context: Optional common file/repo context shared across all tasks (prefilled once in KV cache).
            task_hint: Default semantic hint (`'chat'`, `'coding'`, `'review'`, `'work'`, `'watcher'`, or `None`).
            max_tokens: Default max output tokens per task.
            temperature: Optional sampling temperature (`None` defers to engine router default).
            max_concurrency: Parallel streams in flight (up to 8 on Qwen4 Basalt, 6 on Hibana; default 6).
            include_thinking: Include `<think>` trace per task.
            Note: Basalt reserves 4096 tokens for the answer, so a per-task max_tokens <= 4096 leaves about 1 thinking token.
        """
        return await asyncio.to_thread(
            sc.run_batch,
            tasks,
            shared_system=shared_system,
            shared_context=shared_context,
            task_hint=task_hint,
            max_tokens=max_tokens,
            temperature=temperature,
            max_concurrency=max_concurrency,
            include_thinking=include_thinking,
        )

    @mcp.tool()
    async def spark_verify(
        question: str,
        candidate: str = "",
        context: str = "",
        max_tokens: int = sc.DEFAULT_MAX_TOKENS,
        include_thinking: bool = False,
    ) -> dict[str, Any]:
        """Run a deep verification, audit, or AI-rater judgment via Spark-Shockwave (`task_hint='review'`, `temperature=1.0`).

        Args:
            question: What to verify, prove, audit for bugs, or judge.
            candidate: Optional candidate code, proof, plan, or model answer to evaluate.
            context: Optional background code/spec context (cached via shared prefix).
            max_tokens: Token budget including `<think>` reasoning (default 16384).
            include_thinking: Return the full `<think>` chain alongside the final verdict.
        """
        return await asyncio.to_thread(
            run_verify,
            question,
            candidate=candidate,
            context=context,
            max_tokens=max_tokens,
            include_thinking=include_thinking,
        )

    @mcp.tool()
    async def spark_check_code(
        code: str,
        intent: str = "",
        context: str = "",
        include_thinking: bool = False,
    ) -> dict[str, Any]:
        """Independent red-team check of code you wrote, by Qwen4 on the Spark: the approved way to check code.

        Use it at your discretion when a change is worth a second look (a one-line edit usually is not).
        Settings are fixed: thinking on, extra-high effort, temperature 0.5. Takes from seconds to ~12 minutes (median ~1 minute on 12-12 runs), so run it from a background subagent if you do not want to wait. The checker never sees your
        reasoning. Check and fix: `content` is the checker's reply in its own words, what it found and changed,
        ending with the complete code (fixed, or unchanged if correct). Integrate the fix and test it yourself;
        the checker has not run it. `ok` is False only when the check itself failed (see `error`).

        Args:
            code: The code or diff to check.
            intent: What the code is meant to do (spec, docstring, task). Strongly recommended.
            context: Surrounding code the change interacts with (callers, types, the rest of the file).
            include_thinking: Return the checker's full reasoning chain too.
        """
        return await asyncio.to_thread(run_check_code, code, intent, context, include_thinking)

    @mcp.tool()
    async def spark_code(
        task: str,
        repo_dir: str,
        test_cmd: str = "",
        allowed_paths: list[str] | None = None,
        verify: bool = True,
        return_thinking: bool = False,
    ) -> dict[str, Any]:
        """Run a bounded Shockwave coding loop in `repo_dir` (Chunk 4: v2.3/v2.4 household promotion).

        For work that takes long or may need a question, prefer shockwave_start, which runs the job in the background and can stop to ask.

        Zero caller model/gear/budget picking: all engine controls (1M unpruned context,
        preserve_reasoning=True, finish=length recovery, tool_choice='none' KV-preserving final wrap,
        failure-only PAH reset, container portability gate, 2 MB degenerate-log cap, HYPOTHESIS ONLY
        isolated Tier 2 adversarial check) are locked internally.

        Args:
            task: Clear coding specification, acceptance criteria, and relevant file pointers.
            repo_dir: Absolute path to the local repository or worktree.
            test_cmd: Optional shell test/compile command (e.g. 'pytest -q tests/test_foo.py').
            allowed_paths: Optional list of relative files or directory prefixes Shockwave may edit.
            verify: Run isolated Tier 2 adversarial check after Tier 1 passes (default True).
            return_thinking: Include per-turn trace inline (full trace always written to `trace_path`).
        """
        return await asyncio.to_thread(
            sc_coding.run_coding_task,
            task,
            repo_dir,
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            verify=verify,
            return_thinking=return_thinking,
        )

    if sw_jobs is None:
        return mcp

    @mcp.tool()
    async def shockwave_start(
        task: str,
        repo_dir: str,
        test_cmd: str = "",
        allowed_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        """Start a Shockwave coding job in the background. This call returns at once, with a `job_id` and a `notify` command; it does not wait for the work.

        The job runs in its own process in a container on a copy of `repo_dir`, and goes on even if you stop calling.
        Set `SHOCKWAVE_NO_CONTAINER=1` in the environment to run directly on the host without Docker (off by default; named in the report).
        Run the returned `notify` command in the background, or ask again later with shockwave_result.
        The project's own files are only changed if the work finished, the test passed, and nothing in the project
        changed in the meantime.

        Args:
            task: The coding job, in plain words. The coder may stop and ask a question about it.
            repo_dir: Absolute path to the project the job works on.
            test_cmd: Optional shell test command run inside the container; empty accepts the work, other output goes back to the coder.
            allowed_paths: Optional list of relative files or directory prefixes the job may change.
        """
        return await asyncio.to_thread(sw_jobs.start, task, repo_dir, test_cmd, allowed_paths)

    @mcp.tool()
    async def shockwave_result(job_id: str, wait_s: float = 0) -> dict[str, Any]:
        """Read the result of a Shockwave background job started with shockwave_start.

        The result's `state` is one of: running, done, needs_answer, not_good, cancelled.
        `report` is the coder's closing message; `questions` are questions the coder asked (they may come
        with finished work: `done` does not mean there are no questions); `files` are the project files the
        job changed; `reason` says why a job is not_good.

        Args:
            job_id: The id shockwave_start returned.
            wait_s: How long this call may hold you. 0 (default) returns at once, possibly with state "running";
                    a positive value holds the caller until the job has ended or that many seconds pass.
        """
        return await asyncio.to_thread(sw_jobs.result, job_id, wait_s)

    @mcp.tool()
    async def shockwave_continue(job_id: str, message: str) -> dict[str, Any]:
        """Let an ended Shockwave job go on with your next message: an answer to its questions, or a change to ask for.

        The same conversation and files go on; this call returns at once and gives a NEW job id, which the
        new result must be read under. Only a job that has ended can be continued, and each job only once.

        Args:
            job_id: The id of the ended job to continue.
            message: Your answer to the job's questions, or what to change.
        """
        return await asyncio.to_thread(sw_jobs.continue_job, job_id, message)

    @mcp.tool()
    async def shockwave_cancel(job_id: str) -> dict[str, Any]:
        """Cancel a Shockwave background job: its worker, everything it started, and its container are ended.

        Args:
            job_id: The id shockwave_start returned.
        """
        return await asyncio.to_thread(sw_jobs.cancel, job_id)

    return mcp


def _run_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="CLI client for DGX Spark Hibana offload (:8001).")
    ap.add_argument("--url", default="", help="Override SPARK_HIBANA_URL")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    sub.add_parser("status", help="Check :8001 status and model aliases")

    p_ask = sub.add_parser("ask", help="Single offload prompt")
    p_ask.add_argument("prompt")
    p_ask.add_argument("--task-hint", default=None, choices=list(sc.VALID_TASK_HINTS))
    p_ask.add_argument("--system", default="")
    p_ask.add_argument("--context", default="")
    p_ask.add_argument("--max-tokens", type=int, default=sc.DEFAULT_MAX_TOKENS)
    p_ask.add_argument("--include-thinking", action="store_true")
    p_ask.add_argument("--check", action="store_true", help="write-then-check: run spark_check_code on the answer")

    p_ver = sub.add_parser("verify", help="Deep verification / audit")
    p_ver.add_argument("question")
    p_ver.add_argument("--candidate", default="")
    p_ver.add_argument("--context", default="")
    p_ver.add_argument("--max-tokens", type=int, default=sc.DEFAULT_MAX_TOKENS)
    p_ver.add_argument("--include-thinking", action="store_true")

    p_chk = sub.add_parser("check", help="Red-team code check (xhigh). Code from a file or stdin")
    p_chk.add_argument("code_file", help="path to the code or diff, or - for stdin")
    p_chk.add_argument("--intent", default="")
    p_chk.add_argument("--context-file", default="")
    p_chk.add_argument("--include-thinking", action="store_true")

    p_bat = sub.add_parser("batch", help="Parallel batch fan-out from prompts")
    p_bat.add_argument("prompts", nargs="+")
    p_bat.add_argument("--task-hint", default=None, choices=list(sc.VALID_TASK_HINTS))
    p_bat.add_argument("--shared-context", default="")
    p_bat.add_argument("--max-tokens", type=int, default=sc.DEFAULT_MAX_TOKENS)

    p_code = sub.add_parser("code", help="Run bounded Shockwave coding loop in a repo")
    p_code.add_argument("task")
    p_code.add_argument("--repo-dir", required=True)
    p_code.add_argument("--test-cmd", default="")
    p_code.add_argument("--allowed-paths", nargs="*", default=None)
    p_code.add_argument("--no-verify", action="store_true")
    p_code.add_argument("--return-thinking", action="store_true")

    args = ap.parse_args(argv)
    base = args.url or None
    if args.subcmd == "status":
        res = sc.check_status(base_url=base)
    elif args.subcmd == "ask" and args.check:
        res = run_ask_then_check(
            args.prompt, system=args.system, context=args.context, task_hint=args.task_hint,
            max_tokens=args.max_tokens, include_thinking=args.include_thinking, base_url=base,
        )
    elif args.subcmd == "ask":
        res = sc.stream_chat_completion(
            args.prompt, system=args.system, context=args.context, task_hint=args.task_hint,
            max_tokens=args.max_tokens, include_thinking=args.include_thinking, base_url=base,
        )
    elif args.subcmd == "verify":
        res = run_verify(
            args.question,
            candidate=args.candidate,
            context=args.context,
            max_tokens=args.max_tokens,
            include_thinking=args.include_thinking,
            base_url=base,
        )
    elif args.subcmd == "check":
        code = sys.stdin.read() if args.code_file == "-" else open(args.code_file).read()
        ctx = open(args.context_file).read() if args.context_file else ""
        res = run_check_code(code, args.intent, ctx, args.include_thinking, base_url=base)
    elif args.subcmd == "code":
        res = sc_coding.run_coding_task(
            args.task,
            args.repo_dir,
            test_cmd=args.test_cmd,
            allowed_paths=args.allowed_paths,
            verify=not args.no_verify,
            return_thinking=args.return_thinking,
            base_url=base,
        )
    else:
        res = sc.run_batch(
            args.prompts, shared_context=args.shared_context, task_hint=args.task_hint,
            max_tokens=args.max_tokens, base_url=base,
        )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        return _run_cli(sys.argv[2:])
    mcp = build_mcp_server()
    mcp.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
