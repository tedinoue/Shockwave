#!/usr/bin/env python3
"""Bounded Fresh-Eyes Partner Subtask Runner (Shockwave Coding v15/v16, 2026-12-20/21).

CONTENT-JUDGMENT-REVIEWED: only checks the `<tool_call>` leak guard
and 4 KB report / 2 MB log transport caps; never parses or scores LLM prose.

Allows the Main coding agent to delegate independent verification (`role="tester"`)
or log/crash root-cause isolation (`role="debugger"`)
to a fresh-context sub-agent running on the same container and Spark `:8001` endpoint:

- Fresh eyes by construction: ZERO Main conversation history or `<think>` carryover.
- Clean workspace boundary: Main owns `/app`; Partner reads `/app` read-only and writes/runs
  exclusively inside `/tmp/partner_<id>/`.
- Concurrency without thrashing: max 1 active partner at a time (`c <= 2` total on Spark).
  Supports both blocking (`background=False`) and concurrent (`background=True`) execution
  with automatic result delivery to Main on completion.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


MAX_PARTNER_REPORT_CHARS = 4_000
MAX_INLINE_TOOL_CHARS = 30_000
DEGENERATE_LOG_CAP = 2 * 1024 * 1024


def whole_number(value: Any, default: int) -> int:
    """A count or a number of seconds as a model writes it: 60, "60", "60s". Anything else is the default: an odd argument must not end the task."""
    m = re.fullmatch(r"\s*(\d+)(?:\.\d+)?\s*(?:s|secs?|seconds?)?\s*", str(value))
    return (int(m.group(1)) if m else 0) or default


async def spill_large_tool_output(
    environment: Any,
    combined: str,
    *,
    tag: str,
    inline_cap: int = MAX_INLINE_TOOL_CHARS,
    degenerate_cap: int = DEGENERATE_LOG_CAP,
) -> tuple[str, bool]:
    """Claude-Code-style lossless tool delivery: inline <=30K chars; >30K saves whole to /tmp + 2KB head/tail preview."""
    raw_bytes = len(combined.encode("utf-8", errors="replace"))
    if raw_bytes > degenerate_cap:
        return (
            f"DEGENERATE_LOG_OVERFLOW: output exceeded {degenerate_cap:,} bytes ({raw_bytes:,} bytes).",
            True,
        )
    if len(combined) <= inline_cap:
        return combined, False
    safe_tag = re.sub(r"[^a-zA-Z0-9_.-]+", "_", tag)[:40]
    spill_path = f"/tmp/sw_tool_out_{safe_tag}.txt"
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
        tf.write(combined)
        tmp_local = tf.name
    saved = True
    try:
        await environment.upload_file(tmp_local, spill_path)
    except Exception:
        saved = False
    finally:
        try:
            Path(tmp_local).unlink()
        except OSError:
            pass
    n_lines = combined.count("\n") + 1
    head = combined[:2048]
    tail = combined[-2048:]
    loc = f"Full output saved verbatim at `{spill_path}` (inspect with sed/head/tail/grep)." if saved else "The full output could not be saved: run the command again with its output sent to a file."
    preview = (
        f"[LARGE TOOL OUTPUT: {len(combined):,} chars, {n_lines:,} lines, {raw_bytes:,} bytes > {inline_cap:,} inline cap. {loc}]\n"
        f"--- HEAD (first 2,048 chars) ---\n{head}\n"
        f"--- OMITTED ({len(combined) - 4096:,} chars in middle{f'; full text at {spill_path}' if saved else ''}) ---\n"
        f"--- TAIL (last 2,048 chars) ---\n{tail}"
    )
    return preview, False

PARTNER_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command inside the task container and return exit code, stdout, and stderr.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute via bash -lc."},
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Timeout in seconds (default 120, max 120 unless long_timeout_reason is provided; max 300 with reason).",
                    },
                    "long_timeout_reason": {
                        "type": "string",
                        "description": "Optional brief justification if a verification run genuinely needs >120s (up to 300s).",
                    },
                },
                "required": ["command"],
            },
        },
    }
]

PARTNER_PROMPTS: dict[str, str] = {
    "tester": (
        "You are an independent Fresh-Eyes Tester partner assisting a lead engineer inside a Linux container.\n"
        "You have ONE tool: bash(command, timeout_sec).\n\n"
        "STRICT RULES:\n"
        "1. NEVER modify, overwrite, or delete project files under `/app`, `/task`, or `/workspace` (Main owns the project directory). Write all test scripts, "
        "fixtures, and logs exclusively inside your assigned `/tmp/partner_<id>/` directory.\n"
        "2. Build independent, spec-grounded tests — do NOT blindly reuse or copy the lead engineer's own "
        "oracles/mocks if they might share assumptions with the project code. Verify against the task specification directly.\n"
        "3. Clean up any background processes you start before finishing.\n"
        "4. Stay tight and bounded. When done, stop calling tools and return a crisp plain-text report (<= 30 lines): "
        "EXACT tests run, PASS/FAIL counts with measured numbers, and exact failing repro / root symptom if any."
    ),
    "debugger": (
        "You are an independent Fresh-Eyes Debugger partner assisting a lead engineer inside a Linux container.\n"
        "You have ONE tool: bash(command, timeout_sec).\n\n"
        "STRICT RULES:\n"
        "1. NEVER modify, overwrite, or delete project files under `/app`, `/task`, or `/workspace` (Main owns the project directory). Write any diagnostic scripts "
        "or extracted logs exclusively inside your assigned `/tmp/partner_<id>/` directory.\n"
        "2. Inspect logs, code, and minimal reproductions to isolate the EXACT root cause with file:line and "
        "measured evidence — do not guess or theorize without verifying.\n"
        "3. Clean up any background processes you start before finishing.\n"
        "4. Stay tight and bounded. When done, stop calling tools and return a crisp plain-text diagnosis (<= 25 lines): "
        "exact root cause (file:line), key log/measurement proof, and the minimal targeted fix."
    ),
}

@dataclass
class PartnerRunRecord:
    partner_id: str
    role: str
    goal: str
    work_dir: str
    max_turns: int
    background: bool
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    status: str = "running"  # "running" | "done" | "error" | "cancelled"
    turns_used: int = 0
    report: str = ""
    error: str = ""
    delivered: bool = False
    total_in: int = 0
    total_out: int = 0
    total_cache: int = 0
    steps: list[dict[str, Any]] = field(default_factory=list)


def _format_partner_report(rec: PartnerRunRecord) -> str:
    elapsed = max(0.0, (rec.finished_at or time.time()) - rec.started_at)
    header = (
        f"[PARTNER REPORT — {rec.partner_id} ({rec.role}) | status={rec.status} | "
        f"turns={rec.turns_used}/{rec.max_turns} | wall={elapsed:.1f}s | dir={rec.work_dir}]"
    )
    body = (rec.report or "").strip()
    if rec.error:
        body = f"ERROR: {rec.error}\n{body}".strip()
    if not body:
        body = "(Partner produced no final text summary.)"
    if len(body) > MAX_PARTNER_REPORT_CHARS:
        omitted = len(body) - MAX_PARTNER_REPORT_CHARS
        body = (
            body[:MAX_PARTNER_REPORT_CHARS].rstrip()
            + f"\n...[partner report truncated: omitted {omitted:,} chars of {len(body):,}; full report in partner_{rec.partner_id}.json]"
        )
    return f"{header}\n{body}"


async def run_partner_subtask(
    *,
    partner_id: str,
    role: str,
    goal: str,
    instruction: str,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path,
    max_turns: int = 12,
    background: bool = False,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
    enable_thinking: bool | None = None,
    temperature: float | None = None,
    test_seconds: int = 120,
    test_seconds_with_reason: int = 300,
) -> PartnerRunRecord:
    role_key = role.strip().lower()
    if role_key not in PARTNER_PROMPTS:
        role_key = "tester"
    bounded_turns = max(3, min(16, int(max_turns or 12)))
    work_dir = f"/tmp/partner_{partner_id}"
    rec = PartnerRunRecord(
        partner_id=partner_id,
        role=role_key,
        goal=goal,
        work_dir=work_dir,
        max_turns=bounded_turns,
        background=background,
    )

    try:
        await environment.exec(f"mkdir -p {work_dir}", timeout_sec=15)
    except Exception:
        pass

    # Fresh-eyes isolation: ONLY task instruction + partner role prompt + Main's brief goal.
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": PARTNER_PROMPTS[role_key]},
        {
            "role": "user",
            "content": (
                f"TASK SPECIFICATION:\n{instruction}\n\n"
                f"YOUR ASSIGNED DIRECTORY (write all temporary files here; NEVER modify /app, /task, or /workspace): {work_dir}\n"
                f"YOUR SPECIFIC GOAL FROM LEAD ENGINEER:\n{goal}\n\n"
                f"You have at most {bounded_turns} turns. Work briskly, verify directly, and stop with a concise report."
            ),
        },
    ]

    partner_tools = list(PARTNER_TOOLS)

    try:
        for turn in range(1, bounded_turns + 1):
            is_last = turn == bounded_turns
            if is_last and turn > 1:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "[FINAL TURN — DO NOT CALL TOOLS] Your turn budget is up and tool calls are disabled. "
                            "Write your concise plain-text report NOW (<= 25 lines): exact tests/commands run, "
                            "measured PASS/FAIL numbers, and exact failing repro or root cause if any."
                        ),
                    }
                )
            elif turn == bounded_turns - 1 and bounded_turns >= 4:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "[BUDGET NOTICE: 2 turns remaining. Finish your final verification command on this turn "
                            "so you can write your plain-text report on the next turn.]"
                        ),
                    }
                )
            res = None
            last_err: Exception | None = None
            # Keep tool list constant across turns so Basalt KV cache prefix stays warm.
            active_tools = partner_tools
            t_choice: Any = "none" if is_last else "auto"
            _sig_params = inspect.signature(chat_fn).parameters
            for attempt in range(3):
                try:
                    _kw: dict[str, Any] = {}
                    if "reasoning_effort" in _sig_params and reasoning_effort:
                        _kw["reasoning_effort"] = reasoning_effort
                    if "reasoning_budget_tokens" in _sig_params and reasoning_budget_tokens:
                        _kw["reasoning_budget_tokens"] = int(reasoning_budget_tokens)
                    if "enable_thinking" in _sig_params and enable_thinking is not None:
                        _kw["enable_thinking"] = enable_thinking
                    if "temperature" in _sig_params and temperature is not None:
                        _kw["temperature"] = temperature
                    res = await asyncio.to_thread(
                        chat_fn,
                        base_url,
                        model,
                        messages,
                        active_tools,
                        t_choice,
                        16384,
                        **_kw,
                    )
                    break
                except Exception as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(2.0 * (attempt + 1))
            if res is None:
                raise RuntimeError(f"Partner LLM call failed after 3 attempts on turn {turn}: {last_err}")

            usage = res.get("usage") or {}
            rec.turns_used = turn
            rec.total_in += int(usage.get("prompt_tokens") or 0)
            rec.total_out += int(usage.get("completion_tokens") or 0)
            rec.total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

            asst_msg: dict[str, Any] = {"role": "assistant", "content": res.get("content") or ""}
            if res.get("reasoning_content") and not (res.get("finish_reason") == "length" and not res.get("tool_calls")):
                asst_msg["reasoning_content"] = res["reasoning_content"]
            if res.get("tool_calls"):
                asst_msg["tool_calls"] = res["tool_calls"]
            messages.append(asst_msg)

            step_info: dict[str, Any] = {
                "turn": turn,
                "finish_reason": res.get("finish_reason"),
                "wall_s": res.get("wall_s"),
                "usage": usage,
                "content_preview": (res.get("content") or "")[:300],
                "tool_calls": [],
            }
            rec.steps.append(step_info)

            if not res.get("tool_calls"):
                cand = (res.get("content") or "").strip()
                # Guard against raw leaked <tool_call> tags on a tool_choice="none" final turn
                if cand.startswith("<tool_call>"):
                    cand = (
                        "(Partner exhausted turn budget while attempting another tool call. "
                        f"Check {work_dir} or last tool output; ran {turn} turns.)"
                    )
                rec.report = cand
                rec.status = "done"
                break

            degen_abort = False
            for tc_idx, tc in enumerate(res["tool_calls"]):
                fn_name = tc["function"]["name"]
                raw_args = tc["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        raise json.JSONDecodeError("arguments must be a JSON object", raw_args, 0)
                except json.JSONDecodeError as jexc:
                    err_msg = f"ERROR: Malformed JSON arguments for tool `{fn_name}`: {jexc}. Please retry with valid JSON."
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_msg})
                    step_info["tool_calls"].append({"name": fn_name, "error": "malformed_json", "exit_code": 2})
                    continue
                if fn_name == "bash":
                    cmd = str(args.get("command") or "")
                    long_reason = str(args.get("long_timeout_reason") or "").strip()
                    max_t = int(test_seconds_with_reason) if long_reason else int(test_seconds)
                    t_sec = min(max_t, max(5, whole_number(args.get("timeout_sec"), test_seconds)))
                    try:
                        ex = await environment.exec(cmd, timeout_sec=t_sec)
                        combined = f"exit_code={ex.return_code}\n--- STDOUT ---\n{ex.stdout or ''}\n--- STDERR ---\n{ex.stderr or ''}"
                        rc = ex.return_code
                    except Exception as exc:
                        rc = 124
                        combined = f"exit_code=124\n--- STDOUT ---\n\n--- STDERR ---\nCommand failed/timed out after {t_sec}s: {exc}"
                    combined, is_degen = await spill_large_tool_output(
                        environment, combined, tag=f"{partner_id}_t{turn}_c{tc_idx}"
                    )
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                    step_info["tool_calls"].append({"name": "bash", "command": cmd[:200], "exit_code": rc, "out_chars": len(combined), "degenerate": is_degen})
                    if is_degen:
                        rec.status = "error"
                        rec.error = combined
                        rec.report = combined
                        degen_abort = True
                        break
                else:
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn_name}"})
            if degen_abort:
                break
        else:
            rec.status = "done"
            if not rec.report:
                rec.report = (messages[-1].get("content") or "").strip() if messages else ""
    except asyncio.CancelledError:
        rec.status = "cancelled"
        rec.error = "cancelled"
    except Exception as exc:
        rec.status = "error"
        rec.error = str(exc)
    finally:
        rec.finished_at = time.time()
        try:
            (logs_dir / f"partner_{partner_id}.json").write_text(
                json.dumps(
                    {
                        "partner_id": rec.partner_id,
                        "role": rec.role,
                        "goal": rec.goal,
                        "work_dir": rec.work_dir,
                        "max_turns": rec.max_turns,
                        "background": rec.background,
                        "status": rec.status,
                        "turns_used": rec.turns_used,
                        "wall_s": round(rec.finished_at - rec.started_at, 2),
                        "total_in": rec.total_in,
                        "total_out": rec.total_out,
                        "total_cache": rec.total_cache,
                        "report": rec.report,
                        "error": rec.error,
                        "steps": rec.steps,
                    },
                    indent=2,
                )
            )
        except Exception:
            pass
    return rec


class PartnerManager:
    """Tracks bounded partner subtasks (max 1 active at a time to keep Spark c <= 2)."""

    def __init__(
        self,
        *,
        instruction: str,
        environment: Any,
        base_url: str,
        model: str,
        chat_fn: Callable[..., dict[str, Any]],
        logs_dir: Path,
        max_concurrent: int = 1,
        max_total_spawns: int = 4,
    ) -> None:
        self._instruction = instruction
        self._environment = environment
        self._base_url = base_url
        self._model = model
        self._chat_fn = chat_fn
        self._logs_dir = logs_dir
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_total_spawns = max(1, int(max_total_spawns))
        self._seq = 0
        self._tasks: dict[str, asyncio.Task[PartnerRunRecord]] = {}
        self._records: dict[str, PartnerRunRecord] = {}

    def active_ids(self) -> list[str]:
        return [pid for pid, task in self._tasks.items() if not task.done()]

    async def spawn(
        self,
        *,
        role: str,
        goal: str,
        background: bool = False,
        max_turns: int = 10,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
        enable_thinking: bool | None = None,
        temperature: float | None = None,
        test_seconds: int = 120,
        test_seconds_with_reason: int = 300,
    ) -> str:
        active = self.active_ids()
        if len(active) >= self._max_concurrent:
            return (
                f"Cannot start a new partner right now: active partner(s) {active} still running "
                f"(concurrency cap={self._max_concurrent} to avoid thrashing). "
                "Call wait_partner() first to collect its report."
            )
        if self._seq >= self._max_total_spawns:
            return (
                f"Partner spawn limit reached ({self._seq}/{self._max_total_spawns} used in this session). "
                "Use the partner findings you already collected and finish the checks yourself."
            )
        self._seq += 1
        pid = f"p{self._seq}"
        bounded_turns = max(3, min(12, int(max_turns or 10)))
        coro = run_partner_subtask(
            partner_id=pid,
            role=role,
            goal=goal,
            instruction=self._instruction,
            environment=self._environment,
            base_url=self._base_url,
            model=self._model,
            chat_fn=self._chat_fn,
            logs_dir=self._logs_dir,
            max_turns=bounded_turns,
            background=background,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
            enable_thinking=enable_thinking,
            temperature=temperature,
            test_seconds=test_seconds,
            test_seconds_with_reason=test_seconds_with_reason,
        )
        task: asyncio.Task[PartnerRunRecord] = asyncio.create_task(coro)
        self._tasks[pid] = task
        if not background:
            rec = await task
            self._records[pid] = rec
            rec.delivered = True
            return _format_partner_report(rec)
        return (
            f"Partner `{pid}` (role={role}, max_turns={bounded_turns}, "
            f"dir=/tmp/partner_{pid}) started in background. Continue your work; its report "
            f"will be delivered automatically when done, or call wait_partner(partner_id='{pid}')."
        )

    async def wait(self, partner_id: str | None = None) -> str:
        target_ids: list[str]
        if partner_id:
            if partner_id not in self._tasks:
                return f"Unknown partner_id '{partner_id}'. Known: {sorted(self._tasks.keys())}."
            target_ids = [partner_id]
        else:
            target_ids = [pid for pid, t in self._tasks.items() if not t.done()]
            if not target_ids:
                undelivered = [pid for pid, r in self._records.items() if not r.delivered]
                if not undelivered:
                    return "No active or undelivered partner subtasks."
                target_ids = undelivered

        reports: list[str] = []
        for pid in target_ids:
            try:
                rec = await self._tasks[pid]
            except Exception as exc:
                rec = PartnerRunRecord(
                    partner_id=pid, role="tester", goal="", work_dir=f"/tmp/partner_{pid}",
                    max_turns=0, background=True, status="error", error=str(exc), finished_at=time.time(),
                )
            self._records[pid] = rec
            rec.delivered = True
            reports.append(_format_partner_report(rec))
        return "\n\n".join(reports)

    def drain_completed(self) -> list[str]:
        """Collect reports of any background partners that finished since last check."""
        out: list[str] = []
        for pid, task in list(self._tasks.items()):
            if task.done():
                if pid not in self._records:
                    try:
                        self._records[pid] = task.result()
                    except Exception as exc:
                        self._records[pid] = PartnerRunRecord(
                            partner_id=pid, role="tester", goal="", work_dir=f"/tmp/partner_{pid}",
                            max_turns=0, background=True, status="error", error=str(exc), finished_at=time.time(),
                        )
                rec = self._records[pid]
                if not rec.delivered:
                    rec.delivered = True
                    out.append(_format_partner_report(rec))
        return out

    async def cancel_all(self) -> None:
        for task in self._tasks.values():
            if not task.done():
                task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
