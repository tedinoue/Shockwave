#!/usr/bin/env python3
"""tbench_shockwave_agent_v16.py — 4-Stage Human-Team Coding Agent (Shockwave v16.6).

CONTENT-JUDGMENT-REVIEWED: only checks protocol verdict sentinels (`AGREED`, `SPIKES_*`, `SIGN_OFF_PASS`,
`PASS`), role-slip plumbing, and 2 MB degenerate-log transport caps; never parses/scores LLM prose.

Implements the full 4-stage domain-general team architecture (`SPEC.md` v1.26):
  - Stage 0:   Blind Worker `PROJECT_SPEC.md` + blind Partner `TEST_SPEC.md` (with Source & Assumption
               Ledger: `[VERIFIED]` / `[DERIVED]` / `[ASSUMED — UNVERIFIED]`) -> sequential Round 2+
               revisions -> Cold Critic 6-lens alignment -> explicit Final Wrap-Up Round (`max_rounds=4`).
  - Stage 0.5: Timeboxed Riskiest-Premise Spikes (`max_turns=6`, probes in `/tmp/spikes/`) converting
               `[ASSUMED]` dependencies to verified measurements in `SETTLED_FACTS.md`.
  - Stage 1:   Bounded execution loop with pinned Phase 0 Contract + append-only Settled-Facts Ledger
               preserved verbatim across `200K` relays, warm Critic/Mentor tactical coaching, per-event
               multi-root checkpoints (`/app`, `/task`, `/workspace`), and bounded Partner (`c <= 2`).
  - Stage 2:   Cold Independent Partner Sign-Off (`role="signoff"`) executing the frozen `TEST_SPEC.md`
               against the finished deliverable (`SIGN_OFF_PASS` -> ship immediately; `SIGN_OFF_FAIL` ->
               targeted fix round).
"""
from __future__ import annotations

import asyncio
import base64
import inspect
import json
import mimetypes
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ImportError:  # Mac-side unit tests without harbor installed
    class BaseAgent:  # type: ignore[no-redef]
        def __init__(self, logs_dir: Path, model_name: str | None = None, **kwargs: Any) -> None:
            self.logs_dir = logs_dir
            self.model_name = model_name

    BaseEnvironment = Any  # type: ignore[misc,assignment]
    AgentContext = Any  # type: ignore[misc,assignment]

import cached_reviewer as _crev
import model_settings as _ms
import partner_runner as _pr
import phase0_spec_gate as _p0
import task_triage as _tt
from epoch_compactor import (
    RELAY_NOTEBOOK_PROMPT as _RELAY_NOTEBOOK_PROMPT,
    RelayCompactionConfig as _RelayCompactionConfig,
    apply_relay_compaction as _apply_relay_compaction,
    estimate_tokens as _estimate_tokens,
    should_relay as _should_relay,
)

DEFAULT_BASE_URL = os.environ.get("SHOCKWAVE_URL") or os.environ.get("SPARK_SHOCKWAVE_URL", "http://127.0.0.1:8001")
DEFAULT_MODEL = "qwen4-35b-a3b-auto"
DEGENERATE_LOG_CAP = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024

V16_SYSTEM_PROMPT = (
    "You are the Lead Engineer executing STAGE 1 (Implementation) inside a Linux container.\n"
    "Your team has already completed Stage 0 (agreed `PROJECT_SPEC.md` + independent `TEST_SPEC.md`) "
    "and Stage 0.5 (empirical spikes in `SETTLED_FACTS.md`), both pinned in your initial context and "
    "saved at `/tmp/PROJECT_SPEC.md`, `/tmp/TEST_SPEC.md`, and `/tmp/settled_facts.md`.\n\n"
    "You have four tools:\n"
    "1. bash(command, timeout_sec): execute shell commands in the container.\n"
    "2. view_image(path, crop=None, zoom=1.0): visually inspect PNG/JPEG/WebP images.\n"
    "3. spawn_partner(role, goal, background=False, max_turns=10): delegate bounded independent testing "
    "(role='tester') or root-cause debugging (role='debugger') to a fresh-eyes partner (reads project dirs "
    "read-only, writes/runs only in `/tmp/partner_<id>/`, max 1 active, capped total spawns). Do NOT re-spawn "
    "a partner to re-verify a fact already settled in `/tmp/settled_facts.md`.\n"
    "4. wait_partner(partner_id=None): await an active background partner and collect its report.\n\n"
    "DISCIPLINE:\n"
    "- Implement cleanly against the agreed `PROJECT_SPEC.md`, honoring every verified measurement in "
    "`SETTLED_FACTS.md` and every strict metric in `TEST_SPEC.md` (never weaken a metric).\n"
    "- For files longer than ~150 lines, write in modular chunks (`cat >` then `cat >>`) so no tool call hits "
    "output-token truncation.\n"
    "- Do NOT invent speculative side-quests outside the agreed contract. Once your implementation passes "
    "your checks against `TEST_SPEC.md`, stop calling tools and summarize your changes — Stage 2 Cold "
    "Independent Sign-Off will automatically verify the deliverable against `TEST_SPEC.md`."
)

V16_FAST_SYSTEM_PROMPT = (
    "You are the Lead Engineer executing a FAST-TRACK implementation (`TIER_1_FAST`) inside a Linux container.\n"
    "This is a self-contained task — move briskly without over-engineering.\n\n"
    "You have four tools: `bash`, `view_image`, `spawn_partner`, `wait_partner`.\n\n"
    "DISCIPLINE:\n"
    "- Before your first file edit, quickly verify the exact function/file signature, return type, core "
    "invariants, and top 4-6 tricky edge/boundary cases (empty/zero, negative, large/small scale, ties, "
    "non-unique answers, precision/overflow, immutability).\n"
    "- Follow the truth hierarchy: (1) executable/empirical ground truth, (2) the explicit prose specification "
    "and universal math/domain definitions, (3) illustrative prompt examples. Use examples to disambiguate custom "
    "conventions, but NEVER distort #1/#2 or invent bizarre hacks to satisfy an obvious arithmetic or syntax typo "
    "in an example — implement the mathematically/spec-correct behavior and note the example conflict clearly.\n"
    "- Keep the implementation simple, clean, and idiomatic — do NOT build elaborate unnecessary frameworks.\n"
    "- Run a thorough local test script covering normal + boundary cases, then STOP calling tools "
    "and summarize your solution — a Cold Independent Verifier will automatically check your deliverable."
)

V16_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command inside the task container and return exit code, stdout, and stderr.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute via bash -lc."},
                    "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 120, max 120 unless long_timeout_reason is provided; max 300 with reason)."},
                    "long_timeout_reason": {"type": "string", "description": "Optional brief justification if a build/solve genuinely needs >120s (up to 300s)."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "view_image",
            "description": "Visually inspect an image file (PNG/JPEG/WebP) with optional crop=[x1,y1,x2,y2] and zoom.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to image file inside the container."},
                    "crop": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4},
                    "zoom": {"type": "number"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_partner",
            "description": (
                "Spawn a bounded fresh-eyes partner subtask (max 1 active, capped total spawns) reading project "
                "dirs (/app, /task, /workspace) read-only and writing/running only in /tmp/partner_<id>/."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "role": {"type": "string", "enum": ["tester", "debugger"]},
                    "goal": {"type": "string", "description": "Concrete brief naming exact files/contracts to test or diagnose."},
                    "background": {"type": "boolean"},
                    "max_turns": {"type": "integer", "description": "Turn budget (default 10, range 3..12)."},
                },
                "required": ["role", "goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_partner",
            "description": "Await an active background partner subtask and return its concise report.",
            "parameters": {
                "type": "object",
                "properties": {"partner_id": {"type": "string"}},
            },
        },
    },
]


async def _write_container_text(environment: Any, path: str, text: str) -> None:
    try:
        b64 = base64.b64encode((text or "").encode("utf-8")).decode("ascii")
        await environment.exec(f"printf %s {b64} | base64 -d > {path}", timeout_sec=20)
    except Exception:
        pass


async def _save_ckpt(
    environment: Any,
    logs_dir: Path,
    label: str,
    turn: int,
    model: str,
    instruction: str,
    messages: list[dict[str, Any]],
    advisory: str = "",
) -> None:
    """Save multi-root rollback checkpoint (messages JSON + /app /task /workspace /tmp<64MB tar)."""
    try:
        (logs_dir / f"messages_ckpt_t{turn:03d}_{label}.json").write_text(
            json.dumps(
                {
                    "turn": turn,
                    "role": label,
                    "model": model,
                    "instruction": instruction,
                    "advisory_text": advisory,
                    "messages": messages,
                }
            )
        )
        cmd = (
            "cd / && items=\"\"; for r in app task workspace; do [ -d \"$r\" ] && items=\"$items $r\"; done; "
            "for d in /tmp/*; do [ -e \"$d\" ] || continue; "
            "[ \"$d\" = /tmp/_evck.tar.gz ] && continue; "
            "sz=$(du -sm \"$d\" 2>/dev/null | cut -f1); [ \"${sz:-999}\" -lt 64 ] && items=\"$items ${d#/}\"; done; "
            "tar --exclude='.lake' --exclude='.git' --exclude='node_modules' --exclude='target' "
            "--exclude='__pycache__' --exclude='.venv' --exclude='venv' "
            "-czf /tmp/_evck.tar.gz $items 2>/dev/null; base64 /tmp/_evck.tar.gz | tr -d '\\n'; rm -f /tmp/_evck.tar.gz"
        )
        ex = await environment.exec(cmd, timeout_sec=120)
        out = (ex.stdout or "").strip()
        if out:
            (logs_dir / f"workspace_ckpt_t{turn:03d}_{label}.tar.gz").write_bytes(base64.b64decode(out))
    except Exception as exc:
        with (logs_dir / "ckpt_errors.log").open("a") as f:
            f.write(f"turn {turn} {label}: {exc}\n")


def _annotate_truncated_heredoc(combined: str, ans_tokens: int) -> str:
    low = combined.lower()
    if "delimited by end-of-file" in low or (ans_tokens >= 3400 and ("here-document" in low or "unexpected eof" in low)):
        return (
            combined
            + "\n\n[HARNESS WARNING] Your previous bash write was TRUNCATED before its closing delimiter. "
            "Split writes into smaller modular chunks (~100-120 lines per cat > / cat >> call)."
        )
    return combined


def _default_should_invoke_critic(
    turn: int,
    sb_steps: list[dict[str, Any]],
    recent_turns: list[dict[str, Any]],
    *,
    last_review_step: int,
) -> tuple[bool, str, str]:
    """Use `second_brain_gate` when present; return (fire, reason, gate_error) without swallowing exceptions."""
    try:
        import second_brain_gate as _sbg

        fire, reason = _sbg.should_invoke_reviewer(turn, sb_steps, recent_turns, last_review_step=last_review_step)
        return fire, reason, ""
    except Exception as exc:
        err = f"second_brain_gate_error: {type(exc).__name__}: {exc}"
        if turn >= 6 and (turn - last_review_step) >= 10:
            return True, f"periodic_check:step={turn}", err
        if len(sb_steps) >= 2 and (turn - last_review_step) >= 4:
            if sb_steps[-1].get("out_tok", 0) >= 20000 and sb_steps[-2].get("out_tok", 0) >= 20000:
                return True, f"high_effort_stall:step={turn}", err
        return False, "", err


async def run_v16_pipeline(
    *,
    instruction: str,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path,
    max_turns: int = 500,
    auto_scale: bool = False,
    force_tier: str = "",
    triage_override: _tt.TriageResult | None = None,
    run_phase0: bool = True,
    run_spikes: bool = True,
    phase0_compact: bool = False,
    phase0_max_rounds: int = 4,
    phase0_max_recon: int = 5,
    phase0_max_revise: int = 3,
    phase0_max_tokens: int = 16384,
    spike_max_turns: int = 6,
    max_signoff_rounds: int = 2,
    signoff_max_turns: int = 12,
    fast_fail_infeasible: bool = False,
    relay_trigger_tokens: int = 200_000,
    model_profile: _ms.ModelProfile | None = None,
    max_context_tokens: int | None = None,
) -> dict[str, Any]:
    """Core testable 4-stage pipeline with automatic 3-tier scaling + dynamic upward escalation."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    trace_path = logs_dir / "shockwave_trace.json"

    total_in = 0
    total_cache = 0
    total_out = 0
    triage_res: _tt.TriageResult | None = None
    active_tier = "TIER_3_DEEP"
    initial_tier = "TIER_3_DEEP"
    periodic_watchers = True
    escalate_turn_threshold = 0
    escalate_signoff_fails = 0
    spikes_conditional = False
    escalation_events: list[dict[str, Any]] = []
    phase0_res: _p0.Phase0Result | None = None
    spike_res: _p0.Stage0_5SpikeResult | None = None
    pinned_ledger_entries: list[str] = []
    signoff_history: list[dict[str, Any]] = []
    relay_events: list[dict[str, Any]] = []
    sb_events: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []

    active_profile = model_profile if model_profile is not None else _ms.resolve_model_profile("")
    live_max_ctx = (
        int(max_context_tokens)
        if (max_context_tokens is not None and int(max_context_tokens) > 0)
        else _ms.detect_max_context(base_url)
    )
    eff_relay_trigger = int(relay_trigger_tokens)
    if live_max_ctx and live_max_ctx > 0:
        eff_relay_trigger = min(eff_relay_trigger, max(32_768, int(live_max_ctx * 0.75)))

    def _flush_trace(extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "version": "0.16.6-hardened",
            "model": model,
            "model_settings": active_profile.to_record(),
            "max_context_tokens": live_max_ctx,
            "effective_relay_trigger": eff_relay_trigger,
            "base_url": base_url,
            "initial_tier": initial_tier,
            "active_tier": active_tier,
            "turns": len(trace),
            "total_in": total_in,
            "total_cache": total_cache,
            "total_out": total_out,
            "triage": (
                {
                    "tier": triage_res.tier,
                    "needs_spikes": triage_res.needs_spikes,
                    "needs_provenance_audit": triage_res.needs_provenance_audit,
                    "reason": triage_res.reason,
                    "wall_s": triage_res.wall_s,
                    "parse_fallback": triage_res.parse_fallback,
                }
                if triage_res is not None
                else None
            ),
            "escalations": escalation_events,
            "phase0": (
                {
                    "agreed": phase0_res.agreed,
                    "rounds_used": phase0_res.rounds_used,
                    "wall_s": phase0_res.wall_s,
                    "workspace_clean": phase0_res.workspace_clean,
                }
                if phase0_res is not None
                else None
            ),
            "stage0_5": (
                {
                    "verdict": spike_res.verdict,
                    "wall_s": spike_res.stats.wall_s,
                    "turns_used": spike_res.stats.turns_used,
                    "workspace_clean": spike_res.workspace_clean,
                }
                if spike_res is not None
                else None
            ),
            "signoff_history": signoff_history,
            "relay_events": relay_events,
            "steps": trace,
        }
        if extra:
            payload.update(extra)
        trace_path.write_text(json.dumps(payload, indent=2))

    # --- STEP 0: Automatic 3-Tier Complexity Triage (zero caller knobs) ---
    resume_tar = os.environ.get("SHOCKWAVE_RESUME_TAR", "").strip()
    resume_msgs = os.environ.get("SHOCKWAVE_RESUME_MSGS", "").strip()
    resume_excludes = [x.strip() for x in os.environ.get("SHOCKWAVE_RESUME_EXCLUDES", "").split(",") if x.strip()]

    if not resume_msgs and (triage_override is not None or auto_scale or force_tier.strip()):
        ft = force_tier.strip().upper()
        if triage_override is not None:
            triage_res = triage_override
        elif ft in _tt.VALID_TIERS:
            triage_res = _tt.TriageResult(
                tier=ft,
                needs_spikes=(ft == "TIER_3_DEEP"),
                needs_provenance_audit=(ft != "TIER_1_FAST"),
                reason=f"forced:{ft}",
            )
        else:
            triage_res = await _tt.run_task_triage(
                instruction=instruction,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                logs_dir=logs_dir,
                model_profile=active_profile,
            )
            total_in += triage_res.total_in
            total_out += triage_res.total_out
            total_cache += triage_res.total_cache

        plan = _tt.tier_plan_for(triage_res.tier, needs_spikes=triage_res.needs_spikes, model_profile=active_profile)
        active_tier = plan.tier
        initial_tier = plan.tier
        run_phase0 = run_phase0 and plan.run_phase0
        phase0_compact = plan.phase0_compact
        phase0_max_rounds = plan.phase0_max_rounds
        phase0_max_recon = plan.phase0_max_recon
        phase0_max_revise = plan.phase0_max_revise
        phase0_max_tokens = plan.phase0_max_tokens
        run_spikes = run_spikes and (plan.run_spikes or plan.spikes_conditional)
        spikes_conditional = plan.spikes_conditional
        spike_max_turns = plan.spike_max_turns
        periodic_watchers = plan.periodic_watchers
        max_signoff_rounds = plan.max_signoff_rounds
        signoff_max_turns = plan.signoff_max_turns
        escalate_turn_threshold = plan.escalate_turn_threshold
        escalate_signoff_fails = plan.escalate_signoff_fails
        _flush_trace()

        # --- TIER_0_DIRECT: Non-coding pass-through (zero tools, zero Stage 0/Sign-Off) ---
        if active_tier == "TIER_0_DIRECT":
            d_msgs = [{"role": "user", "content": instruction}]
            _d_sig = inspect.signature(chat_fn).parameters
            _d_stage = "multiple_choice" if _tt.is_bounded_mcq_prompt(instruction) else "other"
            _d_raw_kw = active_profile.request_kwargs("direct", _d_stage)
            _d_kw = {k: v for k, v in _d_raw_kw.items() if k in _d_sig}
            d_res = None
            d_err: Exception | None = None
            for attempt in range(3):
                try:
                    d_res = await asyncio.to_thread(
                        chat_fn,
                        base_url,
                        model,
                        d_msgs,
                        [],
                        "none",
                        65536,
                        **_d_kw,
                    )
                    break
                except Exception as exc:
                    d_err = exc
                    if attempt < 2:
                        await asyncio.sleep(2.0 * (attempt + 1))
            if d_res is None:
                raise RuntimeError(f"TIER_0_DIRECT LLM call failed after 3 attempts: {d_err}")
            d_usage = d_res.get("usage") or {}
            total_in += int(d_usage.get("prompt_tokens") or 0)
            total_out += int(d_usage.get("completion_tokens") or 0)
            total_cache += int((d_usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            direct_ans = (d_res.get("content") or "").strip()
            direct_rc = d_res.get("reasoning_content") or ""
            trace.append(
                {
                    "turn": 1,
                    "mode": "direct",
                    "finish_reason": d_res.get("finish_reason"),
                    "wall_s": d_res.get("wall_s"),
                    "usage": d_usage,
                    "content_preview": direct_ans[:400],
                    "reasoning_chars": len(direct_rc),
                }
            )
            (logs_dir / "direct_answer.md").write_text(direct_ans)
            if direct_rc:
                (logs_dir / "direct_reasoning.md").write_text(direct_rc)
            _flush_trace({"direct_answer_chars": len(direct_ans), "direct_reasoning_chars": len(direct_rc)})
            return {
                "total_in": total_in,
                "total_out": total_out,
                "total_cache": total_cache,
                "triage": triage_res,
                "initial_tier": initial_tier,
                "active_tier": active_tier,
                "escalations": [],
                "phase0": None,
                "spikes": None,
                "signoff_history": [],
                "direct_answer": direct_ans,
                "final_content": direct_ans,
                "verified": True,
                "unverified_reason": "",
                "watchers_fired": 0,
                "watcher_errors": [],
                "stage_counts": {
                    "triage": {"ran": 1, "errors": 1 if (triage_res and triage_res.parse_fallback) else 0},
                    "direct": {"ran": 1, "errors": 0 if direct_ans else 1},
                },
                "turns": 1,
            }

    # --- STAGE 0: Blind Spec + Blind Test Spec + Cold Critic Alignment ---
    if resume_tar:
        await environment.upload_file(resume_tar, "/tmp/_restore.tar.gz")
        excl_flags = " ".join(
            f"--exclude={p}" for p in (["tmp/supervisord.pid", "tmp/supervisord.log"] + resume_excludes)
        )
        rex = await environment.exec(
            f"tar {excl_flags} -xzf /tmp/_restore.tar.gz -C / && rm -f /tmp/_restore.tar.gz",
            timeout_sec=120,
        )
        if rex.return_code != 0:
            raise RuntimeError(f"Resume tar extract failed: {rex.stdout} {rex.stderr}")

    if not resume_msgs and run_phase0:
        _cur_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        p0_effort = _cur_plan.phase0_effort or "low"
        p0_budget = _cur_plan.phase0_reasoning_budget or 8192
        phase0_res = await _p0.run_phase0_spec_gate(
            instruction=instruction,
            environment=environment,
            base_url=base_url,
            model=model,
            chat_fn=chat_fn,
            logs_dir=logs_dir,
            max_rounds=phase0_max_rounds,
            max_recon_turns=phase0_max_recon,
            max_revise_turns=phase0_max_revise,
            max_tokens=phase0_max_tokens,
            compact=phase0_compact,
            reasoning_effort=p0_effort,
            reasoning_budget_tokens=p0_budget,
        )
        total_in += phase0_res.total_in
        total_out += phase0_res.total_out
        total_cache += phase0_res.total_cache
        await _write_container_text(environment, "/tmp/PROJECT_SPEC.md", phase0_res.project_spec)
        await _write_container_text(environment, "/tmp/TEST_SPEC.md", phase0_res.test_spec)
        _flush_trace()

        # --- STAGE 0.5: Timeboxed Riskiest-Premise Spikes ---
        should_run_spikes = run_spikes
        if should_run_spikes and spikes_conditional:
            has_assumed = "[ASSUMED" in (phase0_res.project_spec or "").upper()
            should_run_spikes = bool(triage_res and triage_res.needs_spikes) or has_assumed
        if should_run_spikes and spike_max_turns > 0:
            spike_res = await _p0.run_stage0_5_spikes(
                instruction=instruction,
                phase0_result=phase0_res,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                logs_dir=logs_dir,
                max_turns=spike_max_turns,
                reasoning_effort=p0_effort,
                reasoning_budget_tokens=p0_budget,
            )
            total_in += spike_res.stats.total_in
            total_out += spike_res.stats.total_out
            total_cache += spike_res.stats.total_cache
            if spike_res.settled_facts.strip():
                pinned_ledger_entries.append(spike_res.settled_facts.strip())
            _flush_trace()
            if spike_res.verdict == "SPIKES_INFEASIBLE" and fast_fail_infeasible:
                _flush_trace({"halted_reason": "stage0_5_infeasible"})
                return {
                    "total_in": total_in,
                    "total_out": total_out,
                    "total_cache": total_cache,
                    "triage": triage_res,
                    "initial_tier": initial_tier,
                    "active_tier": active_tier,
                    "escalations": escalation_events,
                    "phase0": phase0_res,
                    "spikes": spike_res,
                    "signoff_history": signoff_history,
                    "final_content": spike_res.settled_facts,
                    "verified": False,
                    "unverified_reason": "stage0_5_infeasible",
                    "watchers_fired": 0,
                    "watcher_errors": [],
                    "stage_counts": {
                        "triage": {"ran": 1 if triage_res else 0, "errors": 1 if (triage_res and triage_res.parse_fallback) else 0},
                        "phase0": {"ran": 1 if phase0_res else 0, "errors": 1 if (phase0_res and not phase0_res.workspace_clean) else 0},
                        "spikes": {"ran": 1, "errors": 0},
                    },
                    "halted_reason": "stage0_5_infeasible",
                }

    # --- STAGE 1: Pinned Contract + Bounded Execution Loop ---
    resumed_test_spec = ""
    if resume_msgs:
        ckpt_obj = json.loads(Path(resume_msgs).read_text())
        messages: list[dict[str, Any]] = list(ckpt_obj["messages"] if isinstance(ckpt_obj, dict) else ckpt_obj)
        if messages and messages[0].get("role") == "system":
            messages[0] = {"role": "system", "content": V16_SYSTEM_PROMPT}
        # Bug 4 fix: reload frozen TEST_SPEC.md and settled_facts.md from container on resume
        try:
            ex_ts = await environment.exec("cat /tmp/TEST_SPEC.md 2>/dev/null || true", timeout_sec=15)
            if (ex_ts.stdout or "").strip():
                resumed_test_spec = ex_ts.stdout.strip()
            ex_sf = await environment.exec("cat /tmp/settled_facts.md 2>/dev/null || true", timeout_sec=15)
            if (ex_sf.stdout or "").strip():
                pinned_ledger_entries.append(ex_sf.stdout.strip())
        except Exception:
            pass
        messages.append(
            {
                "role": "user",
                "content": (
                    f"[SYSTEM NOTE: Resumed from Turn {ckpt_obj.get('turn', '?') if isinstance(ckpt_obj, dict) else '?'} "
                    "checkpoint on v16 harness. Continue cleanly against the agreed spec and conclude when ready "
                    "for Stage 2 Cold Independent Sign-Off.]"
                ),
            }
        )
    elif active_tier == "TIER_1_FAST" and phase0_res is None:
        stage1_fast_directive = (
            "\n\n---\n"
            "FAST-TRACK EXECUTION (`TIER_1_FAST`): Inspect the workspace file(s), list your 4-6 key invariants "
            "& edge cases, implement cleanly, run a local self-test covering normal + boundary cases, and stop "
            "calling tools when ready for Cold Adversarial Verification."
        )
        messages = [
            {"role": "system", "content": V16_FAST_SYSTEM_PROMPT},
            {"role": "user", "content": instruction + stage1_fast_directive},
        ]
    else:
        contract_block = (
            "\n\n" + _p0.format_agreed_contract(phase0_res, spikes=spike_res)
            if phase0_res is not None
            else ""
        )
        stage1_directive = (
            "\n\n---\n"
            "STAGE 1 EXECUTION BEGINS NOW. Your agreed `PROJECT_SPEC.md`, independent `TEST_SPEC.md`, "
            "and verified `SETTLED_FACTS.md` are pinned above and saved under `/tmp/`. "
            "Implement the solution cleanly, verify against the exact strict metrics in `TEST_SPEC.md`, "
            "and stop calling tools when ready for Stage 2 Cold Independent Sign-Off."
        )
        messages = [
            {"role": "system", "content": V16_SYSTEM_PROMPT},
            {"role": "user", "content": instruction + contract_block + stage1_directive},
        ]

    partner_mgr = _pr.PartnerManager(
        instruction=instruction,
        environment=environment,
        base_url=base_url,
        model=model,
        chat_fn=chat_fn,
        logs_dir=logs_dir,
        max_concurrent=1,
        max_total_spawns=4,
    )

    relay_epoch = 0
    last_prompt_tokens = 0
    relay_cfg = _RelayCompactionConfig(trigger_tokens=eff_relay_trigger, keep_recent_exchanges=3)
    high_think_streak = 0
    throttle_turns_left = 0
    length_recoveries = 0
    signoff_attempts = 0
    signoff_fails = 0
    signoff_cnv_retries = 0
    verified = False
    unverified_reason = "no_signoff_run"
    final_content = ""
    watcher_errors: list[dict[str, Any]] = []
    relay_errors = 0
    last_tool_sig = ""
    repeat_tool_streak = 0
    recent_turns: list[dict[str, Any]] = []
    sb_steps: list[dict[str, Any]] = []
    last_review_step = -999
    last_mentor_step = -999
    cumulative_worker_think_tokens = 0
    fresh_start_triggered = False
    write_answer_triggered = False

    def _current_pinned_ledger() -> str:
        return "\n\n---\n\n".join(pinned_ledger_entries)

    def _record_partner_ledger(report_str: str) -> None:
        snippet = (report_str or "").strip()
        if snippet:
            if len(snippet) > 900:
                snippet = snippet[:900].rstrip() + f"\n...[ledger excerpt: omitted {len(snippet) - 900:,} chars]"
            pinned_ledger_entries.append(snippet)

    async def _escalate_tier(target_tier: str, trigger: str, cur_turn: int) -> None:
        nonlocal active_tier, periodic_watchers, max_signoff_rounds, signoff_max_turns
        nonlocal escalate_turn_threshold, escalate_signoff_fails, last_review_step, signoff_fails
        prev_tier = active_tier
        if prev_tier == target_tier:
            return
        active_tier = target_tier
        periodic_watchers = True
        signoff_fails = 0
        if target_tier == "TIER_2_STANDARD":
            max_signoff_rounds = max(max_signoff_rounds, signoff_attempts + 2)
            signoff_max_turns = max(signoff_max_turns, 8)
            escalate_turn_threshold = 0
            escalate_signoff_fails = 2
        elif target_tier == "TIER_3_DEEP":
            max_signoff_rounds = max(max_signoff_rounds, signoff_attempts + 1)
            signoff_max_turns = max(signoff_max_turns, 12)
            escalate_turn_threshold = 0
            escalate_signoff_fails = 0

        esc_rec = {"turn": cur_turn, "from_tier": prev_tier, "to_tier": target_tier, "trigger": trigger}
        escalation_events.append(esc_rec)
        # Run a live Critic audit at escalation boundary so the Worker gets fresh structural scrutiny
        esc_adv = ""
        try:
            last_review_step = cur_turn
            rev = await asyncio.to_thread(
                _crev.run_cached_reviewer,
                base_url,
                model,
                messages,
                V16_TOOLS,
                reason=f"escalate:{prev_tier}->{target_tier}:{trigger}",
                temperature=1.0,
                max_tokens=16384,
                chat_fn=chat_fn,
                reasoning_effort=_tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high",
            )
            ev = {
                "turn": cur_turn,
                "role": "critic",
                "reason": f"escalate:{prev_tier}->{target_tier}:{trigger}",
                "passed": rev.passed,
                "wall_s": rev.wall_s,
                "prompt_tokens": rev.prompt_tokens,
                "cached_tokens": rev.cached_tokens,
                "uncached_tokens": rev.uncached_tokens,
                "completion_tokens": rev.completion_tokens,
                "tools_suppressed": rev.tools_suppressed,
                "role_slip": rev.role_slip,
                "finish_reason": rev.finish_reason,
                "raw_content": rev.raw_content,
                "advisory_text": rev.advisory_text,
            }
            sb_events.append(ev)
            with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                f.write(json.dumps(ev) + "\n")
            if not rev.passed and rev.advisory_text:
                esc_adv = rev.advisory_text
        except Exception as exc:
            err_ev = {"turn": cur_turn, "role": "critic_escalate", "reason": trigger, "error": str(exc)}
            watcher_errors.append(err_ev)
            with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                f.write(json.dumps(err_ev) + "\n")

        esc_note = (
            f"[AUTO-ESCALATION: {prev_tier} -> {target_tier} at Turn {cur_turn} ({trigger})]\n"
            "This task proved trickier than initial fast-track scope. Periodic peer oversight and deeper "
            "cold verification are now active. Step back, verify core invariants/edge cases from first principles, "
            "and fix the root cause cleanly."
        )
        if esc_adv:
            esc_note += f"\n\n[PEER REVIEWER — ESCALATION AUDIT]\n{esc_adv}"
        messages.append({"role": "user", "content": esc_note})
        _flush_trace()

    for turn in range(1, max_turns + 1):
        # --- Whole-task worker thinking limits (from shockwave_models.toml: fresh_start_at / write_answer_at) ---
        _lim_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        if (
            not fresh_start_triggered
            and _lim_plan.fresh_start_at > 0
            and cumulative_worker_think_tokens >= _lim_plan.fresh_start_at
            and turn < max_turns - 1
        ):
            has_deliverable = False
            try:
                ex_chk = await environment.exec("test -s /app/solution.py && echo YES || echo NO", timeout_sec=10)
                has_deliverable = "YES" in (ex_chk.stdout or "")
            except Exception:
                has_deliverable = False
            if not has_deliverable:
                fresh_start_triggered = True
                nb_msgs_fs = list(messages) + [
                    {"role": "user", "content": "[DO NOT CALL TOOLS — WRITE MARKDOWN ONLY]\n" + _RELAY_NOTEBOOK_PROMPT}
                ]
                nb_text_fs = ""
                try:
                    _nb_kw_fs = {"reasoning_effort": _lim_plan.phase0_effort or "low"} if "reasoning_effort" in inspect.signature(chat_fn).parameters else {}
                    nb_res_fs = await asyncio.to_thread(chat_fn, base_url, model, nb_msgs_fs, V16_TOOLS, "auto", 8192, **_nb_kw_fs)
                    nb_text_fs = (nb_res_fs.get("content") or "").strip()
                except Exception:
                    nb_text_fs = ""
                await _write_container_text(environment, "/tmp/shockwave_notebook.md", nb_text_fs)
                messages, rep_fs = _apply_relay_compaction(
                    messages,
                    nb_text_fs,
                    last_prompt_tokens=last_prompt_tokens,
                    epoch=relay_epoch,
                    reason="think_budget_fresh_start",
                    notebook_path="/tmp/shockwave_notebook.md",
                    pinned_ledger=_current_pinned_ledger(),
                    config=relay_cfg,
                )
                relay_epoch = rep_fs.epoch
                last_prompt_tokens = rep_fs.est_tokens_after
                relay_events.append(
                    {
                        "turn": turn,
                        "epoch": rep_fs.epoch,
                        "reason": "think_budget_fresh_start",
                        "cumulative_worker_think_tokens": cumulative_worker_think_tokens,
                        "notebook_chars": rep_fs.notebook_chars,
                    }
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"[FRESH START AT {cumulative_worker_think_tokens:,} THINKING TOKENS WITH NO DELIVERABLE YET] "
                            "Your context has been reset cleanly with your notebook above. Drop dead ends, pick one concrete "
                            "working approach, write your deliverable file, and test it on small inputs immediately."
                        ),
                    }
                )
        if (
            not write_answer_triggered
            and _lim_plan.write_answer_at > 0
            and cumulative_worker_think_tokens >= _lim_plan.write_answer_at
            and turn < max_turns
        ):
            write_answer_triggered = True
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[WHOLE-TASK THINKING BUDGET REACHED ({cumulative_worker_think_tokens:,} >= {_lim_plan.write_answer_at:,} tokens)] "
                        "Stop exploring new theories. Write your best complete deliverable to disk NOW, run one quick verification "
                        "test, and stop calling tools cleanly."
                    ),
                }
            )

        # --- 200K Relay Seam (preserving pinned contract in messages[1] + settled facts ledger) ---
        if _should_relay(last_prompt_tokens, config=relay_cfg) and turn < max_turns:
            post_relay_adv = ""
            if turn - last_review_step >= 3:
                last_review_step = turn
                try:
                    pr_reason = f"pre_relay:epoch={relay_epoch + 1}"
                    pr_rev = await asyncio.to_thread(
                        _crev.run_cached_reviewer,
                        base_url,
                        model,
                        messages,
                        V16_TOOLS,
                        reason=pr_reason,
                        temperature=1.0,
                        max_tokens=16384,
                        chat_fn=chat_fn,
                        reasoning_effort=_tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high",
                    )
                    pr_ev = {
                        "turn": turn,
                        "role": "critic",
                        "reason": pr_reason,
                        "passed": pr_rev.passed,
                        "wall_s": pr_rev.wall_s,
                        "prompt_tokens": pr_rev.prompt_tokens,
                        "cached_tokens": pr_rev.cached_tokens,
                        "uncached_tokens": pr_rev.uncached_tokens,
                        "completion_tokens": pr_rev.completion_tokens,
                        "tools_suppressed": pr_rev.tools_suppressed,
                        "role_slip": pr_rev.role_slip,
                        "finish_reason": pr_rev.finish_reason,
                        "raw_content": pr_rev.raw_content,
                        "advisory_text": pr_rev.advisory_text,
                    }
                    sb_events.append(pr_ev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(pr_ev) + "\n")
                    if not pr_rev.passed and pr_rev.advisory_text:
                        post_relay_adv = pr_rev.advisory_text
                except Exception as exc:
                    err_ev = {"turn": turn, "role": "critic_pre_relay", "reason": pr_reason, "error": str(exc)}
                    watcher_errors.append(err_ev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(err_ev) + "\n")

            nb_msgs = list(messages) + [
                {"role": "user", "content": "[DO NOT CALL TOOLS — WRITE MARKDOWN ONLY]\n" + _RELAY_NOTEBOOK_PROMPT}
            ]
            nb_text = ""
            try:
                _nb_eff = _tt.tier_plan_for(active_tier, model_profile=active_profile).effort or "high"
                _nb_kw = {"reasoning_effort": _nb_eff} if "reasoning_effort" in inspect.signature(chat_fn).parameters else {}
                nb_res = await asyncio.to_thread(chat_fn, base_url, model, nb_msgs, V16_TOOLS, "auto", 8192, **_nb_kw)
                nb_text = (nb_res.get("content") or "").strip()
            except Exception as exc:
                nb_text = ""
                relay_errors += 1
                err_ev = {"turn": turn, "role": "relay_notebook", "reason": "token_seam", "error": str(exc)}
                watcher_errors.append(err_ev)
                with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                    f.write(json.dumps(err_ev) + "\n")
            await _write_container_text(environment, "/tmp/shockwave_notebook.md", nb_text)
            messages, rep = _apply_relay_compaction(
                messages,
                nb_text,
                last_prompt_tokens=last_prompt_tokens,
                epoch=relay_epoch,
                reason="token_seam",
                notebook_path="/tmp/shockwave_notebook.md",
                pinned_ledger=_current_pinned_ledger(),
                config=relay_cfg,
            )
            relay_epoch = rep.epoch
            last_prompt_tokens = rep.est_tokens_after
            if post_relay_adv:
                messages.append({"role": "user", "content": "[PEER REVIEWER — POST-RELAY CHECK]\n" + post_relay_adv})
            relay_events.append(
                {
                    "turn": turn,
                    "epoch": rep.epoch,
                    "reason": rep.reason,
                    "prompt_tokens_before": rep.prompt_tokens_before,
                    "est_tokens_before": rep.est_tokens_before,
                    "est_tokens_after": rep.est_tokens_after,
                    "messages_before": rep.messages_before,
                    "messages_after": rep.messages_after,
                    "exchanges_kept": rep.exchanges_kept,
                    "notebook_chars": rep.notebook_chars,
                }
            )
            if active_tier == "TIER_2_STANDARD":
                await _escalate_tier("TIER_3_DEEP", f"relay_epoch_{rep.epoch}", turn)

        is_last = turn == max_turns
        turns_left = max_turns - turn
        if is_last and turn > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[FINAL TURN — TOOLS DISABLED] Your turn budget is up and tool calls are disabled. "
                        "Summarize your current best deliverable and verification results in plain text now."
                    ),
                }
            )
        elif max_turns >= 20 and turns_left == 10:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[TURN BUDGET NOTICE: 10 turns remaining] Make sure your best working deliverable is "
                        "saved cleanly on disk and begin converging on final verification."
                    ),
                }
            )
        elif max_turns >= 6 and turns_left == 3:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "[TURN BUDGET NOTICE: 3 turns remaining] Save your best verified deliverable now, run "
                        "your final check, and stop calling tools cleanly before the turn cap."
                    ),
                }
            )
        turn_max_tokens = 12288 if throttle_turns_left > 0 else 32768
        if throttle_turns_left > 0:
            throttle_turns_left -= 1
        if live_max_ctx and live_max_ctx > 0:
            est_prompt = last_prompt_tokens if last_prompt_tokens > 0 else _estimate_tokens(messages)
            room = live_max_ctx - est_prompt - 1024
            if room > 0 and turn_max_tokens > room:
                turn_max_tokens = max(2048, room)

        res = None
        last_err: Exception | None = None
        _t_plan = _tt.tier_plan_for(active_tier, model_profile=active_profile)
        active_effort = _t_plan.effort or "high"
        turn_budget = _t_plan.turn1_reasoning_budget if turn == 1 else _t_plan.worker_reasoning_budget
        _sig_w = inspect.signature(chat_fn).parameters
        _w_kw: dict[str, Any] = {}
        if "reasoning_effort" in _sig_w and active_effort:
            _w_kw["reasoning_effort"] = active_effort
        if "reasoning_budget_tokens" in _sig_w and turn_budget > 0:
            _w_kw["reasoning_budget_tokens"] = int(turn_budget)
        for attempt in range(3):
            try:
                res = await asyncio.to_thread(
                    chat_fn,
                    base_url,
                    model,
                    messages,
                    V16_TOOLS,
                    "none" if is_last else "auto",
                    turn_max_tokens,
                    **_w_kw,
                )
                break
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
        if res is None:
            raise RuntimeError(f"LLM call failed after 3 attempts on turn {turn}: {last_err}")

        usage = res.get("usage") or {}
        _pt_reported = int(usage.get("prompt_tokens") or 0)
        last_prompt_tokens = _pt_reported if _pt_reported > 0 else _estimate_tokens(messages)
        total_in += _pt_reported
        total_out += int(usage.get("completion_tokens") or 0)
        total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

        asst_msg: dict[str, Any] = {"role": "assistant", "content": res.get("content") or ""}
        if res.get("reasoning_content") and not (res.get("finish_reason") == "length" and not res.get("tool_calls")):
            asst_msg["reasoning_content"] = res["reasoning_content"]
        if res.get("tool_calls"):
            asst_msg["tool_calls"] = res["tool_calls"]
        messages.append(asst_msg)

        step_rec: dict[str, Any] = {
            "turn": turn,
            "finish_reason": res.get("finish_reason"),
            "wall_s": res.get("wall_s"),
            "usage": usage,
            "content_preview": (res.get("content") or "")[:400],
            "reasoning_chars": len(res.get("reasoning_content") or ""),
            "tool_calls": [],
        }

        # --- Worker concluded (no tool calls) -> STAGE 2 COLD INDEPENDENT PARTNER SIGN-OFF ---
        if not res.get("tool_calls"):
            final_content = (res.get("content") or "").strip()
            if res.get("finish_reason") == "length" and length_recoveries < 2 and not is_last:
                length_recoveries += 1
                trace.append(step_rec)
                _flush_trace()
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous response hit the token length ceiling before emitting a tool call. "
                            "Stop deliberating in the abstract—immediately issue a concrete bash call."
                        ),
                    }
                )
                continue

            if partner_mgr.active_ids() and not is_last:
                p_rep = await partner_mgr.wait()
                _record_partner_ledger(p_rep)
                step_rec["partner_auto_waited"] = True
                trace.append(step_rec)
                _flush_trace()
                messages.append({"role": "user", "content": p_rep + "\n\nReview this partner report before concluding."})
                continue

            if signoff_attempts < max_signoff_rounds and not is_last and (turn >= 2 or len(trace) > 0 or bool(final_content)):
                signoff_attempts += 1
                await _save_ckpt(environment, logs_dir, f"signoff{signoff_attempts}", turn, model, instruction, messages)
                if active_tier == "TIER_1_FAST" and phase0_res is None and not resumed_test_spec:
                    signoff_goal = (
                        f"FAST-TRACK COLD DIFFERENTIAL VERIFICATION (Attempt {signoff_attempts}/{max_signoff_rounds}).\n\n"
                        "You are blind to the implementing engineer's thinking. Inspect the deliverable file(s) "
                        "read-only inside `/tmp/partner_signoff_...`. Instead of hand-guessing expected outputs:\n"
                        "1. Write a slow, obviously correct reference implementation directly from the prose specification "
                        "and universal math/domain definitions (or check output properties if no slow reference is possible).\n"
                        "2. Compare the deliverable against your reference across many small, normal, and boundary inputs "
                        "(empty/zero, negative, duplicates, ties, extreme scales, immutability), and check prompt examples.\n"
                        "3. Follow the truth hierarchy: if a prompt example has an obvious arithmetic or syntax typo that "
                        "contradicts the prose spec / mathematical definition, do NOT fail a spec-correct deliverable — "
                        "note the example conflict clearly in your evidence.\n"
                        "4. Clean up any temp processes and call `submit_verdict(verdict, evidence)` with `PASS`, `FAIL` "
                        "(include exact smallest failing input, actual vs expected), or `COULD_NOT_VERIFY` (if your own "
                        "test script/environment failed)."
                    )
                else:
                    test_spec_txt = (
                        phase0_res.test_spec
                        if phase0_res is not None
                        else (resumed_test_spec or "(No Phase 0 TEST_SPEC; derive strict acceptance checks directly from the task instruction.)")
                    )
                    facts_txt = _current_pinned_ledger()
                    raw_summary = (res.get("content") or "").strip()
                    if len(raw_summary) > 2500:
                        summary_excerpt = raw_summary[:2500].rstrip() + f"\n...[omitted {len(raw_summary) - 2500:,} chars]"
                    else:
                        summary_excerpt = raw_summary
                    signoff_goal = (
                        f"STAGE 2 COLD INDEPENDENT SIGN-OFF (Attempt {signoff_attempts}/{max_signoff_rounds}).\n\n"
                        f"## FROZEN TEST_SPEC.md (execute every required acceptance check independently)\n{test_spec_txt}\n\n"
                        f"## SETTLED FACTS / PRIOR PARTNER NOTES (treat partner claims as hypotheses until checked)\n{facts_txt or '(none)'}\n\n"
                        f"## ENGINEER'S CLAIMED SUMMARY (verify independently — do NOT trust unverified claims)\n"
                        f"{summary_excerpt}\n\n"
                        "Execute the acceptance suite inside `/tmp/partner_signoff_...`, measure the EXACT strict "
                        "metrics, clean up temporary test processes, and call `submit_verdict(verdict, evidence)` "
                        "with `PASS`, `FAIL`, or `COULD_NOT_VERIFY`."
                    )
                so_rec = None
                so_verdict = ""
                so_passed = False
                so_effort = _t_plan.signoff_effort or "low"
                so_budget = _t_plan.signoff_reasoning_budget or 8192
                for _cnv_try in range(2):
                    pid_suffix = f"signoff_{signoff_attempts}" if _cnv_try == 0 else f"signoff_{signoff_attempts}_retry{_cnv_try}"
                    so_rec = await _pr.run_partner_subtask(
                        partner_id=pid_suffix,
                        role="signoff",
                        goal=signoff_goal,
                        instruction=instruction,
                        environment=environment,
                        base_url=base_url,
                        model=model,
                        chat_fn=chat_fn,
                        logs_dir=logs_dir,
                        max_turns=signoff_max_turns,
                        background=False,
                        reasoning_effort=so_effort,
                        reasoning_budget_tokens=so_budget,
                        test_seconds=_t_plan.test_seconds,
                        test_seconds_with_reason=_t_plan.test_seconds_with_reason,
                    )
                    total_in += so_rec.total_in
                    total_out += so_rec.total_out
                    total_cache += so_rec.total_cache
                    so_verdict = (so_rec.verdict or "").upper()
                    if so_rec.status != "done":
                        so_verdict = "COULD_NOT_VERIFY"
                    elif not so_verdict:
                        # Fail-closed: when submit_verdict tool was not called, fail-closed as COULD_NOT_VERIFY
                        # rather than scanning prose (only plain-text legacy sentinels without tools remain).
                        so_verdict = "COULD_NOT_VERIFY"
                    so_passed = (so_rec.status == "done") and (so_verdict == "PASS")
                    so_entry = {
                        "attempt": signoff_attempts,
                        "retry": _cnv_try,
                        "turn": turn,
                        "tier": active_tier,
                        "status": so_rec.status,
                        "verdict": so_verdict,
                        "passed": so_passed,
                        "turns_used": so_rec.turns_used,
                        "wall_s": round((so_rec.finished_at or time.time()) - so_rec.started_at, 2),
                        "report_preview": (so_rec.report or "")[:400],
                    }
                    signoff_history.append(so_entry)
                    step_rec["stage2_signoff"] = so_entry
                    if so_verdict != "COULD_NOT_VERIFY":
                        break
                    signoff_cnv_retries += 1
                trace.append(step_rec)
                _flush_trace()

                if so_passed:
                    verified = True
                    unverified_reason = ""
                    break
                if so_verdict == "COULD_NOT_VERIFY":
                    verified = False
                    unverified_reason = "signoff_could_not_verify"
                    break
                signoff_fails += 1
                verified = False
                unverified_reason = f"signoff_failed_{signoff_fails}x"
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"[STAGE 2 COLD INDEPENDENT SIGN-OFF — FAILED (Attempt {signoff_attempts}/{max_signoff_rounds})]\n\n"
                            f"{_pr._format_partner_report(so_rec)}\n\n"
                            "Fix ONLY the failing acceptance items above (root cause, no weakened proxies, no "
                            "unrelated refactoring), verify directly, and stop calling tools when ready for final sign-off."
                        ),
                    }
                )
                if active_tier == "TIER_1_FAST" and escalate_signoff_fails > 0 and signoff_fails >= escalate_signoff_fails:
                    await _escalate_tier("TIER_2_STANDARD", f"signoff_failed_{signoff_fails}x", turn)
                elif active_tier == "TIER_2_STANDARD" and escalate_signoff_fails > 0 and signoff_fails >= escalate_signoff_fails:
                    await _escalate_tier("TIER_3_DEEP", f"signoff_failed_{signoff_fails}x", turn)
                continue

            trace.append(step_rec)
            _flush_trace()
            break

        # --- Execute Tool Calls ---
        rc_tokens = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        cumulative_worker_think_tokens += rc_tokens
        if rc_tokens >= 26000 or len(res.get("reasoning_content") or "") >= 100000:
            high_think_streak += 1
        else:
            high_think_streak = 0

        pending_images: list[tuple[str, str]] = []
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
                step_rec["tool_calls"].append({"name": fn_name, "error": "malformed_json", "exit_code": 2})
                continue

            if fn_name == "bash":
                cmd = str(args.get("command") or "")
                long_reason = str(args.get("long_timeout_reason") or "").strip()
                max_t = _t_plan.test_seconds_with_reason if long_reason else _t_plan.test_seconds
                t_sec = min(max_t, max(5, int(args.get("timeout_sec") or _t_plan.test_seconds)))
                try:
                    ex = await environment.exec(cmd, timeout_sec=t_sec)
                    rc = ex.return_code
                    combined = f"exit_code={rc}\n--- STDOUT ---\n{ex.stdout or ''}\n--- STDERR ---\n{ex.stderr or ''}"
                except Exception as exc:
                    rc = 124
                    combined = f"exit_code=124\n--- STDOUT ---\n\n--- STDERR ---\nCommand failed/timed out after {t_sec}s: {exc}"
                combined, is_degen = await _pr.spill_large_tool_output(
                    environment, combined, tag=f"main_t{turn}_c{tc_idx}"
                )
                ans_tok = max(0, int(usage.get("completion_tokens") or 0) - rc_tokens)
                combined = _annotate_truncated_heredoc(combined, ans_tok)
                if is_degen:
                    step_rec["degenerate_log_overflow"] = True
                    verified = False
                    unverified_reason = "degenerate_log_overflow"
                    degen_abort = True
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                    step_rec["tool_calls"].append({"name": "bash", "command": cmd[:200], "exit_code": rc, "out_chars": len(combined), "degenerate": True})
                    break
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                step_rec["tool_calls"].append({"name": "bash", "command": cmd[:200], "exit_code": rc, "out_chars": len(combined)})
                recent_turns.append({"cmd": cmd[:250], "exit": str(rc), "tail": combined.strip()[-350:]})

            elif fn_name == "view_image":
                img_path = str(args.get("path") or "").strip()
                crop_box = args.get("crop")
                zoom = max(0.25, min(4.0, float(args.get("zoom") or 1.0)))
                fetch_path = img_path
                view_label = img_path
                try:
                    if (isinstance(crop_box, list) and len(crop_box) == 4) or abs(zoom - 1.0) > 1e-3:
                        tmp_remote = f"/tmp/sw_view_{int(time.time()*1000)}_{turn}.png"
                        py_cmd = (
                            "python3 -c 'from PIL import Image; "
                            f"im=Image.open({img_path!r}); cb={crop_box!r}; "
                            "im=im.crop(tuple(int(v) for v in cb)) if cb else im; "
                            f"z={zoom!r}; "
                            "im=im.resize((max(1,int(im.width*z)), max(1,int(im.height*z))), Image.Resampling.LANCZOS) if abs(z-1.0)>1e-3 else im; "
                            f"im.save({tmp_remote!r})'"
                        )
                        cx = await environment.exec(py_cmd, timeout_sec=30)
                        if cx.return_code == 0:
                            fetch_path = tmp_remote
                            view_label = f"{img_path} (crop={crop_box}, zoom={zoom}x)"
                    with tempfile.TemporaryDirectory(prefix="sw_img_") as td:
                        local_p = Path(td) / Path(fetch_path).name
                        await environment.download_file(fetch_path, local_p)
                        raw_bytes = local_p.read_bytes()
                    if len(raw_bytes) > MAX_IMAGE_BYTES:
                        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Image {view_label} > 4 MB cap."})
                    else:
                        mime, _ = mimetypes.guess_type(fetch_path)
                        if not mime or not mime.startswith("image/"):
                            mime = "image/png"
                        data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Loaded {view_label} ({len(raw_bytes)} bytes)."})
                        pending_images.append((view_label, data_uri))
                        step_rec["tool_calls"].append({"name": "view_image", "path": view_label, "bytes": len(raw_bytes)})
                except Exception as exc:
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Error loading {img_path}: {exc}"})

            elif fn_name == "spawn_partner":
                p_role = str(args.get("role") or "tester")
                p_goal = str(args.get("goal") or "").strip()
                p_bg = bool(args.get("background", False))
                p_turns = int(args.get("max_turns") or 10)
                p_out = await partner_mgr.spawn(
                    role=p_role,
                    goal=p_goal,
                    background=p_bg,
                    max_turns=p_turns,
                    reasoning_effort=active_effort,
                )
                if not p_bg and "[PARTNER REPORT —" in p_out:
                    _record_partner_ledger(p_out)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": p_out})
                step_rec["tool_calls"].append({"name": "spawn_partner", "role": p_role, "background": p_bg, "goal": p_goal[:160]})
                recent_turns.append({"cmd": f"spawn_partner({p_role}, bg={p_bg})", "exit": "0", "tail": p_out[-300:]})

            elif fn_name == "wait_partner":
                p_id = args.get("partner_id")
                p_out = await partner_mgr.wait(str(p_id) if p_id else None)
                if "[PARTNER REPORT —" in p_out:
                    _record_partner_ledger(p_out)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": p_out})
                step_rec["tool_calls"].append({"name": "wait_partner", "partner_id": p_id})
                recent_turns.append({"cmd": f"wait_partner({p_id})", "exit": "0", "tail": p_out[-300:]})

            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn_name}"})

        if degen_abort:
            trace.append(step_rec)
            _flush_trace({"halted_reason": "degenerate_log_overflow"})
            break

        for img_path, data_uri in pending_images:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": f"Visual output from view_image({img_path})"},
                    ],
                }
            )

        for bg_rep in partner_mgr.drain_completed():
            _record_partner_ledger(bg_rep)
            messages.append({"role": "user", "content": bg_rep})
            step_rec.setdefault("partner_delivered", []).append(bg_rep[:200])

        if high_think_streak >= 2 and not is_last:
            throttle_turns_left = 2
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Efficiency note: your last {high_think_streak} turns hit the ~28K thinking cap. "
                        "For the next 2 turns your budget is capped at 12K — run a concrete bash step now."
                    ),
                }
            )
            high_think_streak = 0

        turn_sig = json.dumps(
            [(tc["function"]["name"], (tc["function"].get("arguments") or "").strip()) for tc in res["tool_calls"]],
            sort_keys=True,
        )
        if turn_sig == last_tool_sig:
            repeat_tool_streak += 1
        else:
            last_tool_sig = turn_sig
            repeat_tool_streak = 1

        if repeat_tool_streak >= 8:
            step_rec["loop_aborted"] = True
            trace.append(step_rec)
            _flush_trace()
            break
        elif repeat_tool_streak >= 2 and not is_last:
            throttle_turns_left = max(throttle_turns_left, 2)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[HARNESS WARNING] You repeated the exact same tool call {repeat_tool_streak} times. "
                        "Move to the next distinct step."
                    ),
                }
            )

        sb_steps.append(
            {
                "step": turn,
                "out_tok": int(usage.get("completion_tokens") or 0),
                "finish_reason": res.get("finish_reason"),
                "content_preview": (res.get("content") or "")[:400],
            }
        )

        # --- Dynamic Turn-Threshold Escalation (TIER_1_FAST -> TIER_2_STANDARD) ---
        if (
            active_tier == "TIER_1_FAST"
            and escalate_turn_threshold > 0
            and turn >= escalate_turn_threshold
            and signoff_attempts == 0
            and not is_last
        ):
            await _escalate_tier("TIER_2_STANDARD", f"turn_{turn}_without_signoff", turn)

        # --- Warm Tactical Critic / Mentor (process & drift oversight; disabled on normal TIER_1_FAST) ---
        if not is_last and periodic_watchers:
            fire, sb_reason, gate_err = _default_should_invoke_critic(
                turn, sb_steps, recent_turns, last_review_step=last_review_step
            )
            if gate_err:
                err_ev = {"turn": turn, "role": "critic_gate", "reason": "gate_exception", "error": gate_err}
                watcher_errors.append(err_ev)
                with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                    f.write(json.dumps(err_ev) + "\n")
            if fire:
                last_review_step = turn
                try:
                    rev = await asyncio.to_thread(
                        _crev.run_cached_reviewer,
                        base_url,
                        model,
                        messages,
                        V16_TOOLS,
                        reason=sb_reason,
                        temperature=1.0,
                        max_tokens=16384,
                        chat_fn=chat_fn,
                        reasoning_effort=active_effort,
                    )
                    ev = {
                        "turn": turn,
                        "role": "critic",
                        "reason": sb_reason,
                        "passed": rev.passed,
                        "wall_s": rev.wall_s,
                        "prompt_tokens": rev.prompt_tokens,
                        "cached_tokens": rev.cached_tokens,
                        "uncached_tokens": rev.uncached_tokens,
                        "completion_tokens": rev.completion_tokens,
                        "tools_suppressed": rev.tools_suppressed,
                        "role_slip": rev.role_slip,
                        "finish_reason": rev.finish_reason,
                        "raw_content": rev.raw_content,
                        "advisory_text": rev.advisory_text,
                    }
                    sb_events.append(ev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(ev) + "\n")
                    await _save_ckpt(environment, logs_dir, "critic", turn, model, instruction, messages, rev.advisory_text)
                    if not rev.passed and rev.advisory_text:
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "[PEER REVIEWER — STRATEGIC CHECK]\n"
                                    f"{rev.advisory_text}\n"
                                    "Consider this briefly before your next action; you decide what to act on."
                                ),
                            }
                        )
                except Exception as exc:
                    step_rec["second_brain_error"] = str(exc)
                    err_ev = {"turn": turn, "role": "critic", "reason": sb_reason, "error": str(exc)}
                    watcher_errors.append(err_ev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(err_ev) + "\n")
            elif turn >= 3 and turn - last_mentor_step >= 5 and turn - last_review_step >= 5:
                last_mentor_step = turn
                try:
                    men = await asyncio.to_thread(
                        _crev.run_cached_reviewer,
                        base_url,
                        model,
                        messages,
                        V16_TOOLS,
                        reason=f"mentor:step={turn}",
                        temperature=1.0,
                        max_tokens=16384,
                        chat_fn=chat_fn,
                        role="mentor",
                        reasoning_effort=active_effort,
                    )
                    mev = {
                        "turn": turn,
                        "role": "mentor",
                        "reason": f"mentor:step={turn}",
                        "passed": men.passed,
                        "wall_s": men.wall_s,
                        "prompt_tokens": men.prompt_tokens,
                        "cached_tokens": men.cached_tokens,
                        "uncached_tokens": men.uncached_tokens,
                        "completion_tokens": men.completion_tokens,
                        "tools_suppressed": men.tools_suppressed,
                        "role_slip": men.role_slip,
                        "finish_reason": men.finish_reason,
                        "raw_content": men.raw_content,
                        "advisory_text": men.advisory_text,
                    }
                    sb_events.append(mev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(mev) + "\n")
                    await _save_ckpt(environment, logs_dir, "mentor", turn, model, instruction, messages, men.advisory_text)
                    if not men.passed and men.advisory_text:
                        messages.append(
                            {
                                "role": "user",
                                "content": f"[MENTOR — ANOTHER ANGLE]\n{men.advisory_text}\nTake it or leave it.",
                            }
                        )
                except Exception as exc:
                    step_rec["mentor_error"] = str(exc)
                    err_ev = {"turn": turn, "role": "mentor", "reason": f"mentor:step={turn}", "error": str(exc)}
                    watcher_errors.append(err_ev)
                    with (logs_dir / "second_brain_events.jsonl").open("a") as f:
                        f.write(json.dumps(err_ev) + "\n")

        trace.append(step_rec)
        _flush_trace()

    await partner_mgr.cancel_all()
    _flush_trace()
    critic_ran = sum(1 for e in sb_events if e.get("role") == "critic")
    mentor_ran = sum(1 for e in sb_events if e.get("role") == "mentor")
    critic_bad = sum(1 for e in sb_events if e.get("role") == "critic" and (e.get("role_slip") or not (e.get("raw_content") or "").strip()))
    mentor_bad = sum(1 for e in sb_events if e.get("role") == "mentor" and (e.get("role_slip") or not (e.get("raw_content") or "").strip()))
    critic_errs = sum(1 for e in watcher_errors if "critic" in str(e.get("role") or "")) + critic_bad
    mentor_errs = sum(1 for e in watcher_errors if "mentor" in str(e.get("role") or "")) + mentor_bad
    signoff_ran = len(signoff_history)
    signoff_errs = sum(1 for s in signoff_history if s.get("status") != "done" or s.get("verdict") == "COULD_NOT_VERIFY")
    phase0_errs = 1 if (phase0_res is not None and not phase0_res.workspace_clean) else 0
    spikes_errs = 1 if (spike_res is not None and (spike_res.verdict == "SPIKES_UNKNOWN" or not spike_res.workspace_clean)) else 0
    stage_counts: dict[str, dict[str, int]] = {
        "triage": {"ran": 1 if triage_res is not None else 0, "errors": 1 if (triage_res is not None and triage_res.parse_fallback) else 0},
        "phase0": {"ran": 1 if phase0_res is not None else 0, "errors": phase0_errs},
        "spikes": {"ran": 1 if spike_res is not None else 0, "errors": spikes_errs},
        "critic": {"ran": critic_ran, "errors": critic_errs},
        "mentor": {"ran": mentor_ran, "errors": mentor_errs},
        "signoff": {"ran": signoff_ran, "errors": signoff_errs},
        "relay": {"ran": len(relay_events), "errors": relay_errors},
    }
    return {
        "total_in": total_in,
        "total_out": total_out,
        "total_cache": total_cache,
        "triage": triage_res,
        "initial_tier": initial_tier,
        "active_tier": active_tier,
        "escalations": escalation_events,
        "phase0": phase0_res,
        "spikes": spike_res,
        "signoff_history": signoff_history,
        "final_content": final_content,
        "verified": verified,
        "unverified_reason": unverified_reason,
        "watchers_fired": len(sb_events),
        "watcher_errors": watcher_errors,
        "stage_counts": stage_counts,
        "turns": len(trace),
    }


class ShockwaveTeamAgentV16(BaseAgent):
    """Harbor BaseAgent running the auto-scaled 4-stage Shockwave v16.1 human-team coding workflow."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        base_url: str | None = None,
        max_turns: int = 500,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name or DEFAULT_MODEL, **kwargs)
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
        self._max_turns = int(max_turns)

    @staticmethod
    def name() -> str:
        return "shockwave-team-v16"

    def version(self) -> str | None:
        return "0.16.2-unified"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        import unified_432_runner as _u432

        model = (self.model_name or DEFAULT_MODEL).split("/", 1)[-1]
        auto_scale = os.environ.get("SHOCKWAVE_AUTO_SCALE", "1").strip().lower() not in ("0", "false", "no")
        force_tier = os.environ.get("SHOCKWAVE_FORCE_TIER", "").strip().upper()
        skip_p0 = os.environ.get("SHOCKWAVE_SKIP_PHASE0", "0").strip().lower() in ("1", "true", "yes")
        skip_spikes = os.environ.get("SHOCKWAVE_SKIP_SPIKES", "0").strip().lower() in ("1", "true", "yes")
        fast_fail = os.environ.get("SHOCKWAVE_FAST_FAIL_INFEASIBLE", "0").strip().lower() in ("1", "true", "yes")
        out = await run_v16_pipeline(
            instruction=instruction,
            environment=environment,
            base_url=self._base_url,
            model=model,
            chat_fn=_u432.stream_chat_unified,
            logs_dir=self.logs_dir,
            max_turns=self._max_turns,
            auto_scale=auto_scale,
            force_tier=force_tier,
            run_phase0=not skip_p0,
            run_spikes=not skip_spikes,
            phase0_max_rounds=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_ROUNDS") or "4"),
            phase0_max_recon=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_RECON") or "5"),
            phase0_max_revise=int(os.environ.get("SHOCKWAVE_PHASE0_MAX_REVISE") or "3"),
            spike_max_turns=int(os.environ.get("SHOCKWAVE_SPIKE_MAX_TURNS") or "6"),
            max_signoff_rounds=int(os.environ.get("SHOCKWAVE_MAX_SIGNOFF_ROUNDS") or "2"),
            signoff_max_turns=int(os.environ.get("SHOCKWAVE_SIGNOFF_MAX_TURNS") or "12"),
            fast_fail_infeasible=fast_fail,
            relay_trigger_tokens=int(os.environ.get("SHOCKWAVE_RELAY_TOKENS") or "200000"),
        )
        if context is not None:
            context.n_input_tokens = out["total_in"]
            context.n_output_tokens = out["total_out"]
            context.n_cache_tokens = out["total_cache"]
            p0_res = out.get("phase0")
            sp_res = out.get("spikes")
            context.metadata = {
                "version": "0.16.2-unified",
                "initial_tier": out.get("initial_tier"),
                "active_tier": out.get("active_tier"),
                "escalations": out.get("escalations"),
                "phase0_agreed": p0_res.agreed if p0_res else None,
                "phase0_rounds": p0_res.rounds_used if p0_res else None,
                "spike_verdict": sp_res.verdict if sp_res else None,
                "signoff_history": out.get("signoff_history"),
            }
