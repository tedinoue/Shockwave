#!/usr/bin/env python3
"""Unified 4-Tier Shockwave 432-Item Exam Runner (Model-Agnostic, Zero Suite Cheating).

CONTENT-JUDGMENT-REVIEWED: deterministic orchestration, container lifecycle, atomic JSONL
persistence, and raw code file extraction only; never regex-scores or judges LLM prose.

Runs all 432 benchmark items (`198` GPQA Diamond + `30` AIME 2025 + `164` HumanEval+ + `40`
LiveCodeBench v6) through ONE unified Shockwave v16.2 front door (`TIER_0_DIRECT` ->
`TIER_1_FAST` -> `TIER_2_STANDARD` -> `TIER_3_DEEP`):
  - Zero suite-name leakage: triage sees ONLY the verbatim user prompt (never `suite` or `id`).
  - `TIER_0_DIRECT`: spawns ZERO containers; forwards the raw prompt directly to `:8001` with
    no `task_hint` override and un-clamped `max_tokens=65536` so `:8001` routes AIME/GPQA cleanly.
  - `TIER_1_FAST` / `TIER_2_STANDARD` / `TIER_3_DEEP`: spins up an isolated `--network none`
    `cell-image-grade:np` container, runs `run_v16_pipeline`, extracts `/app/solution.py` wrapped
    in a clean ```python block for `auto336_grade.sh`, and destroys the container in `finally`.
  - Crash-safe atomic per-item JSONL persistence (`raw.jsonl`) + automatic resume + detached
    logging + optional `bench_preflight.py --verify` launch-receipt enforcement.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import model_settings as _ms
import task_triage as _tt
import tbench_shockwave_agent_v16 as _v16

DEFAULT_URL = "http://127.0.0.1:8001"
DEFAULT_MODEL = "qwen4-35b-a3b-auto"
DEFAULT_ITEMS = "/home/tedinoue/work/bench_432_v073_mxfp8/items_432_prompts.jsonl"
DEFAULT_DOCKER_IMAGE = "cell-image-grade:np"


def _stream_once(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_choice: str | dict[str, Any] = "auto",
    max_tokens: int = 32768,
    timeout: float = 900.0,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
    enable_thinking: bool | None = None,
    temperature: float | None = None,
) -> dict[str, Any]:
    """One request: stdlib SSE chat client preserving wire headers and clean TIER_0 vs coding routing."""
    is_direct_passthrough = (
        len(messages) == 1
        and messages[0].get("role") == "user"
        and not tools
        and tool_choice == "none"
    )
    eff_max_tokens = int(max_tokens)
    if reasoning_budget_tokens and int(reasoning_budget_tokens) > 0:
        # Ensure max_tokens leaves Basalt's 4096 answer-room above the requested thinking budget
        eff_max_tokens = max(eff_max_tokens, int(reasoning_budget_tokens) + 4096)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": eff_max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if enable_thinking is False:
        payload["enable_thinking"] = False
        payload["temperature"] = float(temperature) if temperature is not None else 1.0
    else:
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if reasoning_budget_tokens and int(reasoning_budget_tokens) > 0:
            payload["reasoning_budget_tokens"] = int(reasoning_budget_tokens)
        if temperature is not None:
            payload["temperature"] = float(temperature)
    if not is_direct_passthrough:
        payload["verify_gate"] = "off"
        if tools:
            payload["task_hint"] = "coding"
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        else:
            # Triage / Critic / Notebook calls (no tools): keep coding temp=1.0 only on non-triage
            sys_txt = str(messages[0].get("content") or "") if messages else ""
            if "Unified Shockwave Triage Router" not in sys_txt:
                payload["task_hint"] = "coding"

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.monotonic()
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tc_map: dict[int, dict[str, Any]] = {}
    finish_reason = ""
    usage: dict[str, Any] = {}
    wire_headers: dict[str, str] = {}

    saw_done = False
    stream_error = ""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        wire_headers = {
            k.lower(): v for k, v in resp.headers.items() if k.lower().startswith("x-shockwave")
        }
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            chunk_str = line[5:].strip()
            if chunk_str == "[DONE]":
                saw_done = True
                break
            try:
                obj = json.loads(chunk_str)
            except json.JSONDecodeError:
                continue
            if obj.get("error"):
                stream_error = json.dumps(obj["error"])[:500]
            if obj.get("usage"):
                usage = obj["usage"]
            choices = obj.get("choices") or []
            if not choices:
                continue
            ch = choices[0]
            if ch.get("finish_reason"):
                finish_reason = str(ch["finish_reason"])
            delta = ch.get("delta") or {}
            if delta.get("content"):
                content_parts.append(str(delta["content"]))
            rc = delta.get("reasoning_content") or delta.get("reasoning")
            if rc:
                reasoning_parts.append(str(rc))
            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index", 0))
                slot = tc_map.setdefault(
                    idx,
                    {
                        "id": tc.get("id") or f"call_{idx}",
                        "type": tc.get("type") or "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["function"]["name"] += str(fn["name"])
                if fn.get("arguments"):
                    slot["function"]["arguments"] += str(fn["arguments"])

    tool_calls = [tc_map[k] for k in sorted(tc_map)]
    eff_finish = finish_reason if finish_reason else ("stop" if saw_done else "truncated_eof")
    return {
        "content": "".join(content_parts),
        "reasoning_content": "".join(reasoning_parts),
        "tool_calls": tool_calls,
        "finish_reason": eff_finish,
        "usage": usage,
        "stream_error": stream_error,
        "wall_s": round(time.monotonic() - t0, 3),
        "headers": wire_headers,
    }


class BrokenReply(ConnectionError):
    """The engine stopped in the middle of a reply, or sent none. An OSError, so callers that wait for the engine treat it as one."""


_usage_seen: set[str] = set()       # servers known to send usage figures with every whole reply
BROKEN_REPLY_WAITS = (5.0, 20.0)    # seconds before asking again; the engine reloads in about 15


def _what_broke(res: dict[str, Any], base_url: str) -> str:
    """Why this is not a whole reply, or "". Basalt labels a crashed reply "stop", so the label proves nothing (2026-12-24 07:29:
    half a sentence of thinking, no answer, no usage, "stop", and the job was taken as finished)."""
    if res["stream_error"]:
        return f"the server reported an error: {res['stream_error']}"
    if res["finish_reason"] == "truncated_eof":
        return "the stream ended early"
    if not res["usage"]:
        if not res["content"] and not res["tool_calls"]:
            return "no answer, no tool call and no usage figures"
        if base_url in _usage_seen:
            return "no usage figures, which this server sends with every whole reply"
    return ""


def stream_chat_unified(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_choice: str | dict[str, Any] = "auto",
    max_tokens: int = 32768,
    timeout: float = 900.0,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
    enable_thinking: bool | None = None,
    temperature: float | None = None,
) -> dict[str, Any]:
    """One model call. A reply the engine broke off is asked for again, never handed on; after three, BrokenReply."""
    why = ""
    for wait in (*BROKEN_REPLY_WAITS, None):
        res = _stream_once(
            base_url, model, messages, tools, tool_choice, max_tokens, timeout, reasoning_effort, reasoning_budget_tokens,
            enable_thinking, temperature,
        )
        if res["usage"]:
            _usage_seen.add(base_url)
        why = _what_broke(res, base_url)
        if not why:
            return res
        print(f"[BROKEN REPLY] {why}", file=sys.stderr, flush=True)
        if wait is not None:
            time.sleep(wait)
    raise BrokenReply(f"three replies in a row were broken off: {why}")


@dataclass
class ExecRes:
    return_code: int
    stdout: str
    stderr: str


class IsolatedDockerEnv:
    """Ephemeral `--network none` container for a single coding item (zero host/grader access)."""

    def __init__(self, cname: str, image: str = DEFAULT_DOCKER_IMAGE):
        self.cname = cname
        self.image = image
        self._started = False

    def start(self) -> None:
        subprocess.run(
            ["docker", "rm", "-f", self.cname],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "docker", "run", "-d",
                "--name", self.cname,
                "--network", "none",
                "--memory", "4g",
                "--memory-swap", "4g",
                "--cpus", str(min(4, os.cpu_count() or 1)),      # Docker refuses more than the machine has; the coder and two checks of the critic beside it: with 2 its time measurements would suffer
                "--pids-limit", "256",
                self.image,
                "sleep", "172800",      # was 2 h: on 2026-12-24 it cut off two runs that were still working
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        self._started = True
        subprocess.run(["docker", "exec", self.cname, "mkdir", "-p", "/app"], check=True)

    def stop(self) -> None:
        if self._started:
            subprocess.run(
                ["docker", "rm", "-f", self.cname],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._started = False

    async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 120) -> ExecRes:
        cmd = ["docker", "exec"]
        if cwd:
            cmd += ["-w", cwd]
        # `timeout` ends the command inside the container; killing `docker exec` alone left it running there, on one of the two processors.
        cmd += [self.cname, "timeout", "-k", "5", str(int(timeout_sec)), "bash", "-lc", command]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        try:
            out, err, _ = await asyncio.wait_for(asyncio.gather(_read_some(proc.stdout), _read_some(proc.stderr), proc.wait()), timeout=timeout_sec + 15)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return ExecRes(124, "", f"Timed out after {timeout_sec}s")
        return ExecRes(proc.returncode or 0, out, err + (f"\nTimed out after {timeout_sec}s" if proc.returncode == 124 else ""))

    async def upload_file(self, src: str, dst: str) -> None:
        proc = await asyncio.create_subprocess_exec("docker", "cp", str(src), f"{self.cname}:{dst}")
        rc = await proc.wait()
        if rc != 0:
            raise RuntimeError(f"docker cp upload failed ({rc})")

    async def download_file(self, src: str, dst: str) -> None:
        proc = await asyncio.create_subprocess_exec("docker", "cp", f"{self.cname}:{src}", str(dst))
        rc = await proc.wait()
        if rc != 0:
            raise RuntimeError(f"docker cp download failed ({rc})")


ASKS_FOR_AN_ANSWER = ("aime", "gpqa")          # suites whose grader looks for a number or a letter and not for a program


def answer_for_the_grader(suite: str, code: str, said: str) -> str:
    """The coder's program, or its closing words where the question asks for an answer: on 2026-12-27 three right answers were lost because a file of working stood in their place."""
    if code and not (said and suite.startswith(ASKS_FOR_AN_ANSWER)):
        return f"```python\n{code}\n```"
    return said


async def _read_some(stream: Any, most: int = 4 << 20) -> str:
    """A command's output. Past `most` bytes the rest is thrown away: beyond 2 MB the coder gets an error message instead, and an endless printer must not fill memory."""
    kept = bytearray()
    while chunk := await stream.read(1 << 16):
        kept += chunk[: most - len(kept)]
    return kept.decode("utf-8", "replace")


ENGINE_WAIT_S = 900.0       # an engine restart must not end a problem, nor send it down another lane


def _engine_away(exc: Exception) -> bool:
    if isinstance(exc, BrokenReply):        # the engine answers, three times in a row badly: waiting does not help
        return False
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (502, 503, 504)
    return isinstance(exc, (ConnectionError, http.client.HTTPException)) or (
        isinstance(exc, urllib.error.URLError) and not isinstance(exc.reason, TimeoutError))


def _chat_waiting(*args: Any, **kw: Any) -> dict[str, Any]:
    """stream_chat_unified, asked again every 10 s for up to 15 minutes while the engine is away."""
    until = time.monotonic() + ENGINE_WAIT_S
    while True:
        try:
            return stream_chat_unified(*args, **kw)
        except Exception as exc:
            if not _engine_away(exc) or time.monotonic() >= until:
                raise
            print(f"[ENGINE AWAY] {type(exc).__name__}: {exc}; asking again", file=sys.stderr, flush=True)
            time.sleep(10)


def _profile_for_run(base_url: str) -> _ms.ModelProfile:
    """The model's settings, looked up once for the whole run. Looked up per problem, one slow answer gave that problem the settings of an unknown model."""
    for wait in (0, 5, 10, 20, 30, 60):
        time.sleep(wait)
        name, efforts = _ms.detect_loaded_model(base_url)
        if name:
            return _ms.resolve_model_profile(name, supported_efforts=efforts)
    raise SystemExit("The engine did not say which model it runs, so its settings are not known. Nothing was started.")


def _safe_cname(item_id: str, run_tag: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "-", item_id).strip("-").lower()
    return f"sw432-{run_tag}-{slug}"[:60]


async def run_single_item(
    item: dict[str, Any],
    *,
    base_url: str,
    model: str,
    out_dir: Path,
    docker_image: str,
    run_tag: str,
    max_coding_turns: int,
    model_profile: _ms.ModelProfile | None = None,
) -> dict[str, Any]:
    item_id = str(item["id"])
    suite = str(item["suite"])
    prompt = str(item["prompt"])
    item_dir = out_dir / "items" / item_id
    if item_dir.exists():
        shutil.rmtree(item_dir)
    item_dir.mkdir(parents=True, exist_ok=True)
    active_profile = model_profile if model_profile is not None else _ms.load_active_profile(base_url)

    t0 = time.monotonic()
    last_headers: dict[str, str] = {}
    all_headers: list[dict[str, str]] = []

    def tracking_chat(
        b_url,
        mod,
        msgs,
        tools,
        tchoice="auto",
        mtok=32768,
        timeout=900.0,
        reasoning_effort=None,
        reasoning_budget_tokens=None,
        enable_thinking=None,
        temperature=None,
    ):
        res = _chat_waiting(
            b_url,
            mod,
            msgs,
            tools,
            tchoice,
            mtok,
            timeout,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
            enable_thinking=enable_thinking,
            temperature=temperature,
        )
        h = res.get("headers") or {}
        if h:
            last_headers.clear()
            last_headers.update(h)
            all_headers.append(dict(h))
        return res

    # Step 0: Unified Triage sees ONLY the verbatim prompt (zero suite-name leakage!)
    triage = await _tt.run_task_triage(
        instruction=prompt,
        environment=None,
        base_url=base_url,
        model=model,
        chat_fn=tracking_chat,
        logs_dir=item_dir,
        model_profile=active_profile,
    )

    if triage.tier == "TIER_0_DIRECT":
        # Per-model direct settings from shockwave_models.toml (e.g. Mistral 32K MCQ vs Qwen4 61K MCQ;
        # maths and every question without choices: "other"). Save full reasoning verbatim.
        d_stage = "multiple_choice" if _tt.is_bounded_mcq_prompt(prompt) else "other"
        d_kw = active_profile.request_kwargs("direct", d_stage)
        d_res = await asyncio.to_thread(
            tracking_chat,
            base_url,
            model,
            [{"role": "user", "content": prompt}],
            [],
            "none",
            65536,
            900.0,
            d_kw.get("reasoning_effort"),
            d_kw.get("reasoning_budget_tokens"),
            d_kw.get("enable_thinking"),
            d_kw.get("temperature"),
        )
        d_usage = d_res.get("usage") or {}
        content = (d_res.get("content") or "").strip()
        reasoning_txt = d_res.get("reasoning_content") or ""
        (item_dir / "direct_answer.md").write_text(content)
        if reasoning_txt:
            (item_dir / "direct_reasoning.md").write_text(reasoning_txt)
        (item_dir / "direct_meta.json").write_text(
            json.dumps(
                {
                    "id": item_id,
                    "tier": "TIER_0_DIRECT",
                    "direct_stage": d_stage,
                    "model_settings": active_profile.to_record(),
                    "triage_wall_s": triage.wall_s,
                    "direct_wall_s": d_res.get("wall_s"),
                    "reasoning_effort": d_kw.get("reasoning_effort"),
                    "reasoning_budget_tokens": d_kw.get("reasoning_budget_tokens"),
                    "finish_reason": d_res.get("finish_reason"),
                    "usage": d_usage,
                    "headers": d_res.get("headers") or {},
                    "reasoning_chars": len(reasoning_txt),
                },
                indent=2,
            )
        )
        return {
            "id": item_id,
            "suite": suite,
            "content": content,
            "finish_reason": d_res.get("finish_reason") or "stop",
            "route": d_res.get("headers") or {},
            "model_settings": active_profile.to_record(),
            "usage": {
                "prompt_tokens": int(d_usage.get("prompt_tokens") or 0) + triage.total_in,
                "completion_tokens": int(d_usage.get("completion_tokens") or 0) + triage.total_out,
                "direct_completion_tokens": int(d_usage.get("completion_tokens") or 0),
                "triage_completion_tokens": triage.total_out,
            },
            "initial_tier": "TIER_0_DIRECT",
            "active_tier": "TIER_0_DIRECT",
            "escalations": [],
            "turns": 1,
            "stage_counts": {
                "triage": {"ran": 1, "errors": 1 if triage.parse_fallback else 0},
                "direct": {"ran": 1, "errors": 0},
            },
            "triage_wall_s": triage.wall_s,
            "wall_s": round(time.monotonic() - t0, 2),
        }

    # Coding tier (TIER_1_FAST / TIER_2_STANDARD / TIER_3_DEEP): spin up isolated container
    env = IsolatedDockerEnv(_safe_cname(item_id, run_tag), image=docker_image)
    coding_instruction = (
        prompt
        + "\n\n---\n"
        "WORKSPACE TARGET: Write your complete, self-contained Python 3 implementation (including all needed "
        "imports and any provided helper/stub functions) to `/app/solution.py`, and verify it thoroughly "
        "with `python3` before concluding."
    )
    try:
        await asyncio.to_thread(env.start)
        out = await _v16.run_v16_pipeline(
            instruction=coding_instruction,
            environment=env,
            base_url=base_url,
            model=model,
            chat_fn=tracking_chat,
            logs_dir=item_dir,
            max_turns=max_coding_turns,
            auto_scale=True,
            triage_override=triage,
            model_profile=active_profile,
        )
        sol_path = item_dir / "final_solution.py"
        code_text = ""
        download_error = ""
        try:
            await env.download_file("/app/solution.py", str(sol_path))
            code_text = sol_path.read_text(encoding="utf-8", errors="replace").strip()
        except Exception as exc:
            download_error = f"{type(exc).__name__}: {exc}"
            code_text = ""

        content = answer_for_the_grader(suite, code_text, str(out.get("final_content") or ""))

        sc = dict(out.get("stage_counts") or {})
        if download_error and not code_text:
            slot = dict(sc.get("artifact_extract") or {"ran": 0, "errors": 0})
            slot["ran"] += 1
            slot["errors"] += 1
            sc["artifact_extract"] = slot

        return {
            "id": item_id,
            "suite": suite,
            "content": content,
            "finish_reason": "stop",
            "route": last_headers,
            "usage": {
                "prompt_tokens": int(out.get("total_in") or 0) + triage.total_in,
                "completion_tokens": int(out.get("total_out") or 0) + triage.total_out,
                "cached_tokens": int(out.get("total_cache") or 0) + triage.total_cache,
                "triage_completion_tokens": triage.total_out,
            },
            "initial_tier": triage.tier,
            "active_tier": out.get("active_tier") or triage.tier,
            "escalations": out.get("escalations") or [],
            "turns": int(out.get("turns") or 0),
            "finished": bool(out.get("finished")),
            "stopped_reason": str(out.get("stopped_reason") or ""),
            "watchers_fired": int(out.get("watchers_fired") or 0),
            "watcher_errors": len(out.get("watcher_errors") or []),
            "stage_counts": sc,
            "download_error": download_error,
            "solution_bytes": len(code_text),
            "model_settings": active_profile.to_record(),
            "triage_wall_s": triage.wall_s,
            "wall_s": round(time.monotonic() - t0, 2),
        }
    finally:
        await asyncio.to_thread(env.stop)


def _write_stage_counts_atomic(raw_path: Path, out_dir: Path) -> dict[str, dict[str, int]]:
    """Aggregate stage_counts deduplicated by latest item id and write stage_counts.json atomically."""
    latest_by_id: dict[str, dict[str, Any]] = {}
    if raw_path.exists():
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = str(rec.get("id") or "")
            if rid:
                latest_by_id[rid] = rec
    agg_stages: dict[str, dict[str, int]] = {}
    for rec in latest_by_id.values():
        sc = rec.get("stage_counts") or {}
        if isinstance(sc, dict):
            for st_name, vals in sc.items():
                if not isinstance(vals, dict):
                    continue
                slot = agg_stages.setdefault(st_name, {"ran": 0, "errors": 0})
                slot["ran"] += int(vals.get("ran") or 0)
                slot["errors"] += int(vals.get("errors") or 0)
        if rec.get("error") and "item_crash" not in sc:
            slot = agg_stages.setdefault("item_crash", {"ran": 0, "errors": 0})
            slot["ran"] += 1
            slot["errors"] += 1
    tmp_p = out_dir / "stage_counts.json.tmp"
    dst_p = out_dir / "stage_counts.json"
    tmp_p.write_text(json.dumps(agg_stages, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_p, dst_p)
    return agg_stages


async def run_batch(args: argparse.Namespace) -> None:
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "raw.jsonl"

    if args.require_receipt:
        receipt = out_dir / "launch_record.json"
        preflight = HERE.parents[2] / "shared" / "scripts" / "bench_preflight.py"
        v = subprocess.run([sys.executable, str(preflight), "--verify", str(receipt)], capture_output=True, text=True)
        if v.returncode != 0:
            raise SystemExit(f"PREFLIGHT RECEIPT FAILED:\n{v.stdout}\n{v.stderr}")
        print(f"[PREFLIGHT] {v.stdout.strip()}", flush=True)

    all_items = [json.loads(l) for l in Path(args.items).read_text().splitlines() if l.strip()]
    if args.ids:
        want = {x.strip() for x in args.ids.split(",") if x.strip()}
        items = [it for it in all_items if it["id"] in want]
    else:
        items = list(all_items)
    if args.limit > 0:
        items = items[: args.limit]

    done_ids: set[str] = set()
    if raw_path.exists():
        for line in raw_path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if not rec.get("error"):
                    done_ids.add(str(rec["id"]))
            except json.JSONDecodeError:
                continue

    todo = [it for it in items if it["id"] not in done_ids]
    profile = _profile_for_run(args.url)
    run_tag = str(os.getpid())[-5:]
    t_run = time.monotonic()
    print(
        f"[START] total={len(items)} already_done={len(done_ids)} todo={len(todo)} "
        f"conc={args.conc} model={args.model} ({profile.loaded_model}, settings: {profile.profile_name}) url={args.url} image={args.docker_image}",
        flush=True,
    )

    sem = asyncio.Semaphore(max(1, int(args.conc)))
    write_lock = asyncio.Lock()
    completed = len(done_ids)
    err_count = 0
    total_watchers_fired = 0
    total_watcher_errors = 0

    async def worker(it: dict[str, Any]) -> None:
        nonlocal completed, err_count, total_watchers_fired, total_watcher_errors
        async with sem:
            try:
                row = await run_single_item(
                    it,
                    base_url=args.url,
                    model=args.model,
                    out_dir=out_dir,
                    docker_image=args.docker_image,
                    run_tag=run_tag,
                    max_coding_turns=int(args.max_coding_turns),
                    model_profile=profile,
                )
            except Exception as exc:
                err_count += 1
                row = {
                    "id": it["id"],
                    "suite": it["suite"],
                    "content": "",
                    "finish_reason": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "stage_counts": {"item_crash": {"ran": 1, "errors": 1}},
                    "wall_s": 0.0,
                }
            async with write_lock:
                with raw_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                completed += 1
                wf = int(row.get("watchers_fired") or 0)
                we = int(row.get("watcher_errors") or 0)
                total_watchers_fired += wf
                total_watcher_errors += we
                ts = time.strftime("%H:%M:%S")
                tier_str = f"{row.get('initial_tier', '?')}->{row.get('active_tier', '?')}"
                tok = (row.get("usage") or {}).get("completion_tokens", 0)
                print(
                    f"[{ts}] {completed}/{len(items)} {row['id']} ({row['suite']}) "
                    f"tier={tier_str} turns={row.get('turns', 0)} tok={tok} "
                    f"watchers={wf}/{we}err finished={row.get('finished', True)} "
                    f"wall={row.get('wall_s', 0)}s err={bool(row.get('error'))}",
                    flush=True,
                )

    agg_stages: dict[str, dict[str, int]] = {}
    try:
        await asyncio.gather(*(worker(it) for it in todo))
    finally:
        agg_stages = _write_stage_counts_atomic(raw_path, out_dir)
    print(
        f"[DONE] total={len(items)} ran={len(todo)} err={err_count} "
        f"watchers_fired={total_watchers_fired} watcher_errors={total_watcher_errors} "
        f"stage_counts={json.dumps(agg_stages)} "
        f"wall={round(time.monotonic() - t_run, 1)}s",
        flush=True,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Unified 4-tier Shockwave 432-item exam runner.")
    ap.add_argument("--items", default=DEFAULT_ITEMS)
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--conc", type=int, default=4)
    ap.add_argument("--docker-image", default=DEFAULT_DOCKER_IMAGE)
    ap.add_argument("--max-coding-turns", type=int, default=40)
    ap.add_argument("--ids", default="", help="Comma-separated item IDs (for real-object smoke).")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--require-receipt", action="store_true")
    args = ap.parse_args()
    asyncio.run(run_batch(args))


if __name__ == "__main__":
    main()
