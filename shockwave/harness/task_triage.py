#!/usr/bin/env python3
"""Automatic 3-Tier Task Triage & Dynamic Scaling Plan (Shockwave v16.1, Ted 2026-12-21).

CONTENT-JUDGMENT-REVIEWED: parses only the structured triage protocol fields (`TIER:`, `NEEDS_SPIKES:`,
`NEEDS_PROVENANCE_AUDIT:`, `REASON:`); never scores LLM prose or code quality with regex.

Zero caller knobs (`#17696`): combines a fast (~0.5s) read-only workspace profile with a single
cold LLM triage call (~5-15s) to route each task to the proportional verification tier:
  - TIER_1_FAST:     the method is plain from the request (pure function, script, localized small bugfix) ->
                     skip Stage 0 and Stage 0.5; Turn-1 5-bullet checklist.
  - TIER_2_STANDARD: the method has to be found or argued first, however short the program (Ted 2026-12-24: judge
                     difficulty, not size), or a multi-file module -> compact <=45-line Stage 0
                     (max 2 rounds), conditional Stage 0.5 only if empirical unknowns exist.
  - TIER_3_DEEP:     multi-service / distributed / strict SLA / external standard / long-horizon ->
                     full pipeline (4-round spec gate + Stage 0.5 spikes + 200K relays).

Paired with runtime upward escalation in `tbench_shockwave_agent_v16.py` so cheap starts never trap
deceptively hard tasks.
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

import model_settings as _ms
import places as _places


VALID_TIERS = ("TIER_0_DIRECT", "TIER_1_FAST", "TIER_2_STANDARD", "TIER_3_DEEP")

TRIAGE_SYSTEM_PROMPT = (
    "You are the Unified Shockwave Triage Router sizing the execution path for ANY incoming user request "
    "(non-coding OR coding).\n"
    "You have NO tools. You see ONLY the user prompt and (if any) a compact read-only workspace profile.\n"
    "Classify the request into EXACTLY ONE tier so non-coding requests answer directly in one shot, simple "
    "coding moves fast (1-3 min), and complex engineering gets full team alignment:\n\n"
    "- `TIER_0_DIRECT`: Non-coding request — general Q&A, writing, explanation, conceptual analysis, or "
    "math/science reasoning/multiple-choice question that requires NO file creation/editing, NO repository "
    "changes, and NO shell/code execution against a workspace.\n"
    "- `TIER_1_FAST`: The method is plain from the request, and writing it down is all that is left: a direct "
    "translation of the description, a small utility or script, a standard data-structure exercise, or a "
    "localized small bugfix. Nobody would need to argue why it is right. Self-contained, at most 3 source files, "
    "no services, no external standard, fast deterministic verification (<5s).\n"
    "- `TIER_2_STANDARD`: The method has to be found or argued first, however short the program is. Typical "
    "signs: the best, fewest, longest or number of ways over many choices; whether something can be reached; a "
    "process whose outcome must be predicted; input sizes that rule out the direct simulation or search; rules "
    "that interact. A contest problem beyond the first, easy ones belongs here even when it is one file. Also: a "
    "multi-file feature or module refactor (>3 source files), multi-module contracts, or data/ML/monitoring code "
    "with real files/schemas, but NOT full multi-service infra.\n"
    "Judge how hard it is to find a right method, never how small the program is.\n"
    "First ask what is wanted. If it is an answer and not a program, it is `TIER_0_DIRECT`, however hard the "
    "question is. If the work is a service, a scheduler, a watcher, a deployment or anything else under "
    "`TIER_3_DEEP`, it stays there, however few files it has. Only between `TIER_1_FAST` and `TIER_2_STANDARD` "
    "does the difficulty of the method decide.\n"
    "- `TIER_3_DEEP`: Multi-service or stateful infrastructure (daemons, queues/Kafka, DBs, containers, "
    "supervisor, rolling deploys), strict latency/durability/concurrency SLAs, external domain/regulatory/"
    "mathematical/formal-proof standards (e.g. Basel/finance specs, PDE numerical solvers, formal Lean/Coq "
    "proofs, cryptography protocols), visual/UI pixel-matching tasks, or large unfamiliar multi-component repos "
    "where a wrong upfront premise could waste hours. NEVER pick `TIER_3_DEEP` for a self-contained single-file "
    "algorithmic/coding puzzle with <= 1 repo file and no external standard or service infrastructure (use "
    "`TIER_1_FAST` or at most `TIER_2_STANDARD`).\n\n"
    "Keep your reasoning VERY BRIEF (a few sentences) and output ONLY these 4 lines in plain text (use the EXACT "
    "full token `TIER_0_DIRECT`, `TIER_1_FAST`, `TIER_2_STANDARD`, or `TIER_3_DEEP`):\n"
    "TIER: TIER_0_DIRECT | TIER_1_FAST | TIER_2_STANDARD | TIER_3_DEEP\n"
    "NEEDS_SPIKES: <true | false>\n"
    "NEEDS_PROVENANCE_AUDIT: <true | false>\n"
    "REASON: <one concise sentence naming the concrete structural driver>"
)


@dataclass
class WorkspaceProfile:
    roots: list[str] = field(default_factory=list)
    file_count: int = 0
    total_bytes: int = 0
    file_sample: list[str] = field(default_factory=list)
    infra_markers: list[str] = field(default_factory=list)
    running_procs: list[str] = field(default_factory=list)
    raw_summary: str = ""


@dataclass
class TriageResult:
    tier: str  # TIER_1_FAST | TIER_2_STANDARD | TIER_3_DEEP
    needs_spikes: bool
    needs_provenance_audit: bool
    reason: str
    wall_s: float = 0.0
    total_in: int = 0
    total_out: int = 0
    total_cache: int = 0
    parse_fallback: bool = False
    raw_content: str = ""
    workspace_profile: WorkspaceProfile = field(default_factory=WorkspaceProfile)


@dataclass
class TierPlan:
    tier: str
    effort: str  # Explicit worker reasoning_effort: "" (router-managed for TIER_0_DIRECT), "low", "high"
    run_phase0: bool
    phase0_compact: bool
    phase0_max_rounds: int
    phase0_max_recon: int
    phase0_max_revise: int
    phase0_max_tokens: int
    run_spikes: bool  # for TIER_2, also conditioned on needs_spikes or [ASSUMED] in spec
    spikes_conditional: bool
    spike_max_turns: int
    periodic_watchers: bool
    critic_stride: int
    leave_on_trouble: bool  # out of the fast lane at a sign of trouble (TROUBLE_* in the pipeline)
    phase0_effort: str = "low"
    phase0_reasoning_budget: int = 8192
    turn1_reasoning_budget: int = 8192
    worker_reasoning_budget: int = 16384
    watcher_effort: str = "low"
    watcher_reasoning_budget: int = 4096
    direct_mcq_reasoning_budget: int = 61440
    fresh_start_at: int = 50000
    mentor_after_thinking: int = 50000
    justify_within_minutes: int = 60
    test_seconds: int = 120
    test_seconds_with_reason: int = 300


_MCQ_OPTION_RE = re.compile(r"(?m)^\s*(?:\(?[A-D]\)|[A-D][\.\:])\s+\S")


def is_bounded_mcq_prompt(prompt: str) -> bool:
    """True when a prompt presents an explicit A/B/C/D multiple-choice selection list (benchmark-agnostic)."""
    txt = prompt or ""
    hits = {m.group(0).strip().lstrip("(")[0].upper() for m in _MCQ_OPTION_RE.finditer(txt)}
    return {"A", "B", "C", "D"}.issubset(hits)


def tier_plan_for(
    tier: str,
    *,
    needs_spikes: bool = False,
    model_profile: _ms.ModelProfile | None = None,
) -> TierPlan:
    """Return proportional pipeline knobs for a classified tier, sourced from shockwave_models.toml."""
    prof = model_profile if model_profile is not None else _ms.resolve_model_profile("")
    lim = prof.limits
    p_plan = prof.coding["planning"]
    p_t1 = prof.coding["first_turn"]
    p_small = prof.coding["small_task"]
    p_med = prof.coding["medium_task"]
    p_large = prof.coding["large_task"]
    p_watch = prof.coding["watchers"]
    p_mcq = prof.direct["multiple_choice"]

    common_limits = dict(
        phase0_effort=p_plan.effort or "low",
        phase0_reasoning_budget=int(p_plan.think or 8192),
        turn1_reasoning_budget=int(p_t1.think or 8192),
        watcher_effort=p_watch.effort or "low",
        watcher_reasoning_budget=int(p_watch.think or 4096),
        direct_mcq_reasoning_budget=int(p_mcq.think or 61440),
        fresh_start_at=int(lim.get("fresh_start_at", 50000)),
        mentor_after_thinking=int(lim.get("mentor_after_thinking", 50000)),
        justify_within_minutes=int(lim.get("justify_within_minutes", 60)),
        test_seconds=int(lim.get("test_seconds", 120)),
        test_seconds_with_reason=int(lim.get("test_seconds_with_reason", 300)),
    )

    norm = tier if tier in VALID_TIERS else "TIER_2_STANDARD"
    if norm == "TIER_0_DIRECT":
        return TierPlan(
            tier="TIER_0_DIRECT",
            effort="",
            run_phase0=False,
            phase0_compact=True,
            phase0_max_rounds=0,
            phase0_max_recon=0,
            phase0_max_revise=0,
            phase0_max_tokens=0,
            run_spikes=False,
            spikes_conditional=False,
            spike_max_turns=0,
            periodic_watchers=False,
            critic_stride=0,
            leave_on_trouble=False,
            worker_reasoning_budget=0,
            **common_limits,
        )
    if norm == "TIER_1_FAST":
        return TierPlan(
            tier="TIER_1_FAST",
            effort=p_small.effort or "low",
            run_phase0=False,
            phase0_compact=True,
            phase0_max_rounds=0,
            phase0_max_recon=0,
            phase0_max_revise=0,
            phase0_max_tokens=4096,
            run_spikes=False,
            spikes_conditional=False,
            spike_max_turns=0,
            periodic_watchers=False,
            critic_stride=10,
            leave_on_trouble=True,
            worker_reasoning_budget=int(p_small.think or 16384),
            **common_limits,
        )
    if norm == "TIER_2_STANDARD":
        return TierPlan(
            tier="TIER_2_STANDARD",
            effort=p_med.effort or "high",
            run_phase0=True,
            phase0_compact=True,
            phase0_max_rounds=2,
            phase0_max_recon=3,
            phase0_max_revise=2,
            phase0_max_tokens=8192,
            run_spikes=bool(needs_spikes),
            spikes_conditional=True,
            spike_max_turns=3,
            periodic_watchers=True,
            critic_stride=10,
            leave_on_trouble=False,
            worker_reasoning_budget=int(p_med.think or 16384),
            **common_limits,
        )
    return TierPlan(
        tier="TIER_3_DEEP",
        effort=p_large.effort or "high",
        run_phase0=True,
        phase0_compact=False,
        phase0_max_rounds=4,
        phase0_max_recon=5,
        phase0_max_revise=3,
        phase0_max_tokens=16384,
        run_spikes=True,
        spikes_conditional=False,
        spike_max_turns=6,
        periodic_watchers=True,
        critic_stride=10,
        leave_on_trouble=False,
        worker_reasoning_budget=int(p_large.think or 24576),
        **common_limits,
    )


async def collect_workspace_profile(environment: Any) -> WorkspaceProfile:
    """Fast (~0.3s) read-only workspace snapshot for complexity triage."""
    prof = WorkspaceProfile()
    if environment is None:
        prof.raw_summary = "Project roots: none\nSampled files: 0\nBuild/infra markers: none\nNon-shell processes: none"
        return prof
    cmd = (
        "python3 - <<'PY'\n"
        "import json, os, subprocess\n"
        "SKIP = {'.git', '.lake', 'node_modules', 'target', '__pycache__', '.venv', 'venv', 'build', 'dist'}\n"
        "MARKERS = ('supervisor', 'docker', 'compose', 'systemd', 'kafka', 'redis', 'postgres', "
        "'makefile', 'cmakelists', 'cargo.toml', 'package.json', 'pyproject.toml', 'lakefile', "
        "'entrypoint', 'nginx', 'haproxy', 'go.mod', 'pom.xml')\n"
        "roots = [r for r in ('/app', '/task', '/workspace') if os.path.isdir(r)]\n"
        "if not roots:\n"
        "    roots = [os.getcwd()]\n"
        "files, total_files, total_bytes, markers = [], 0, 0, set()\n"
        "for root in roots:\n"
        "    for dp, dns, fns in os.walk(root):\n"
        "        dns[:] = sorted(d for d in dns if d not in SKIP)\n"
        "        for fn in sorted(fns):\n"
        "            fp = os.path.join(dp, fn)\n"
        "            try:\n"
        "                sz = os.path.getsize(fp)\n"
        "            except OSError:\n"
        "                sz = 0\n"
        "            total_files += 1\n"
        "            total_bytes += sz\n"
        "            if len(files) < 35:\n"
        "                files.append(f'{fp} ({sz}B)')\n"
        "            low = fn.lower()\n"
        "            for m in MARKERS:\n"
        "                if m in low:\n"
        "                    markers.add(fn)\n"
        "procs = []\n"
        "try:\n"
        "    out = subprocess.check_output(['ps', '-eo', 'comm='], text=True, timeout=3)\n"
        "    ignore = {'ps', 'sh', 'bash', 'sleep', 'python3', 'python'}\n"
        "    procs = sorted({ln.strip() for ln in out.splitlines() if ln.strip() and ln.strip() not in ignore})[:20]\n"
        "except Exception:\n"
        "    pass\n"
        "print(json.dumps({'roots': roots, 'file_count': total_files, 'total_bytes': total_bytes, "
        "'file_sample': files, 'infra_markers': sorted(markers)[:20], 'running_procs': procs}))\n"
        "PY"
    )
    here = _places.of(environment)
    if here.project:                # a git worktree: its .git is a file, and no file of the project
        cmd = cmd.replace("for fn in sorted(fns):", "for fn in sorted(f for f in fns if f != '.git'):")
    prof = WorkspaceProfile()
    try:
        ex = await environment.exec(_places.of(environment).text(cmd), timeout_sec=15)
        raw = (ex.stdout or "").strip()
        # Locate last JSON object line in case shell printed anything before it
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                data = json.loads(line)
                prof.roots = list(data.get("roots") or [])
                prof.file_count = int(data.get("file_count") or 0)
                prof.total_bytes = int(data.get("total_bytes") or 0)
                prof.file_sample = list(data.get("file_sample") or [])
                prof.infra_markers = list(data.get("infra_markers") or [])
                prof.running_procs = [] if here.project else list(data.get("running_procs") or [])          # on a machine of ours they are everybody's, not the project's
                break
    except Exception as exc:
        prof.raw_summary = f"(workspace probe failed: {exc})"
        return prof

    lines = [
        f"Project roots: {', '.join(prof.roots) or '(none)'}",
        f"Sampled files: {prof.file_count} (total {prof.total_bytes:,} bytes)",
        f"Build/infra markers: {', '.join(prof.infra_markers) or 'none'}",
        f"Non-shell processes: {', '.join(prof.running_procs) or 'none'}",
        "Files:",
    ]
    for f in prof.file_sample[:30]:
        lines.append(f"  - {f}")
    prof.raw_summary = "\n".join(lines)
    return prof


def _normalize_tier_token(tok: str) -> str:
    clean = re.sub(r"[^A-Z0-9_]", "", (tok or "").strip().upper())
    alias = {
        "TIER_0_DIRECT": "TIER_0_DIRECT",
        "0_DIRECT": "TIER_0_DIRECT",
        "TIER0_DIRECT": "TIER_0_DIRECT",
        "TIER0": "TIER_0_DIRECT",
        "DIRECT": "TIER_0_DIRECT",
        "TIER_1_FAST": "TIER_1_FAST",
        "1_FAST": "TIER_1_FAST",
        "TIER1_FAST": "TIER_1_FAST",
        "TIER1": "TIER_1_FAST",
        "FAST": "TIER_1_FAST",
        "TIER_2_STANDARD": "TIER_2_STANDARD",
        "2_STANDARD": "TIER_2_STANDARD",
        "TIER2_STANDARD": "TIER_2_STANDARD",
        "TIER2": "TIER_2_STANDARD",
        "STANDARD": "TIER_2_STANDARD",
        "TIER_3_DEEP": "TIER_3_DEEP",
        "3_DEEP": "TIER_3_DEEP",
        "TIER3_DEEP": "TIER_3_DEEP",
        "TIER3": "TIER_3_DEEP",
        "DEEP": "TIER_3_DEEP",
    }
    return alias.get(clean, "")


def parse_triage_response(text: str) -> tuple[str, bool, bool, str, bool]:
    """Parse structured triage output; fail-safe default to TIER_2_STANDARD on malformed output."""
    raw = (text or "").strip()
    if not raw:
        return "TIER_2_STANDARD", False, False, "Fallback: empty triage output", True

    # Support either plain 4-line format OR accidental JSON object
    tier_found = ""
    needs_spikes = False
    needs_prov = False
    reason = ""

    m_json = re.search(r"\{.*\}", raw, re.DOTALL)
    if m_json and '"tier"' in raw.lower():
        try:
            obj = json.loads(m_json.group(0))
            cand = _normalize_tier_token(str(obj.get("tier") or obj.get("TIER") or ""))
            if cand in VALID_TIERS:
                tier_found = cand
            needs_spikes = bool(obj.get("needs_spikes", obj.get("NEEDS_SPIKES", False)))
            needs_prov = bool(obj.get("needs_provenance_audit", obj.get("NEEDS_PROVENANCE_AUDIT", False)))
            reason = str(obj.get("reason") or obj.get("REASON") or "").strip()
        except Exception:
            pass

    if not tier_found:
        m_tier = re.search(
            r"TIER\s*:\s*`?((?:TIER_?)?[0123](?:_(?:DIRECT|FAST|STANDARD|DEEP))?|DIRECT|FAST|STANDARD|DEEP)`?",
            raw,
            re.IGNORECASE,
        )
        if m_tier:
            tier_found = _normalize_tier_token(m_tier.group(1))
        else:
            upper_raw = raw.upper()
            hits = [(upper_raw.rfind(t), t) for t in VALID_TIERS if t in upper_raw]
            if hits:
                tier_found = max(hits, key=lambda x: x[0])[1]

        m_sp = re.search(r"NEEDS_SPIKES\s*:\s*`?(true|false)`?", raw, re.IGNORECASE)
        if m_sp:
            needs_spikes = m_sp.group(1).lower() == "true"

        m_pr = re.search(r"NEEDS_PROVENANCE_AUDIT\s*:\s*`?(true|false)`?", raw, re.IGNORECASE)
        if m_pr:
            needs_prov = m_pr.group(1).lower() == "true"

        m_rs = re.search(r"REASON\s*:\s*(.+)", raw, re.IGNORECASE)
        if m_rs:
            reason = m_rs.group(1).strip().splitlines()[0].strip()

    if tier_found not in VALID_TIERS:
        return "TIER_2_STANDARD", False, False, f"Fallback: unparsed tier ({raw[:120]})", True

    return tier_found, needs_spikes, needs_prov, reason or "(no reason given)", False


async def run_task_triage(
    *,
    instruction: str,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path | None = None,
    workspace_profile: WorkspaceProfile | None = None,
    max_tokens: int = 4096,
    model_profile: _ms.ModelProfile | None = None,
) -> TriageResult:
    """Run Step 0 fast automatic triage (~5-15s): workspace probe + single cold LLM call."""
    t0 = time.monotonic()
    prof = workspace_profile if workspace_profile is not None else await collect_workspace_profile(environment)

    # Bound instruction preview so triage stays ultra-fast even on huge prompts
    instr_excerpt = instruction if len(instruction) <= 6000 else (instruction[:5000] + "\n...[truncated]...\n" + instruction[-800:])
    user_msg = (
        f"## WORKSPACE PROFILE (read-only)\n{prof.raw_summary or '(unavailable)'}\n\n"
        f"## TASK INSTRUCTION ({len(instruction)} chars)\n{instr_excerpt}\n\n"
        "Classify this task now using the exact 4-line format."
    )
    msgs = [
        {"role": "system", "content": TRIAGE_SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    total_in = total_out = total_cache = 0
    raw_content = ""
    try:
        _sig_t = inspect.signature(chat_fn).parameters
        if model_profile is not None:
            raw_kw = model_profile.request_kwargs("coding", "sorting", temperature_when_off=0.0)
        else:
            raw_kw = {"reasoning_effort": "low"}
        _t_kw = {k: v for k, v in raw_kw.items() if k in _sig_t}
        for attempt in range(2):        # an empty reply is asked for once more before the fallback tier (2026-12-24: it cost a 30 s task 6 min)
            res = await asyncio.to_thread(
                chat_fn,
                base_url,
                model,
                msgs,
                [],
                "none",
                max_tokens,
                180.0,
                **_t_kw,
            )
            usage = res.get("usage") or {}
            total_in += int(usage.get("prompt_tokens") or 0)
            total_out += int(usage.get("completion_tokens") or 0)
            total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            raw_content = (res.get("content") or "").strip()
            if raw_content:
                break
    except Exception as exc:
        raw_content = f"ERROR: {exc}"

    tier, needs_spikes, needs_prov, reason, fb = parse_triage_response(raw_content)
    # Guard (v16.4, Pons #21246): keep self-contained 0/1-file puzzles without infra/external-standard
    # requirements out of TIER_3_DEEP (prevents 100-min abc390_f-style Phase 0 over-routing).
    if (
        tier == "TIER_3_DEEP"
        and prof.file_count <= 1
        and not prof.infra_markers
        and not prof.running_procs
        and not needs_prov
    ):
        tier = "TIER_2_STANDARD"
        reason = f"{reason} [capped TIER_3->TIER_2: <=1 file, no infra/provenance markers]"
    wall_s = round(time.monotonic() - t0, 2)
    result = TriageResult(
        tier=tier,
        needs_spikes=needs_spikes,
        needs_provenance_audit=needs_prov,
        reason=reason,
        wall_s=wall_s,
        total_in=total_in,
        total_out=total_out,
        total_cache=total_cache,
        parse_fallback=fb,
        raw_content=raw_content,
        workspace_profile=prof,
    )

    if logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "triage_result.json").write_text(
            json.dumps(
                {
                    "tier": result.tier,
                    "needs_spikes": result.needs_spikes,
                    "needs_provenance_audit": result.needs_provenance_audit,
                    "reason": result.reason,
                    "wall_s": result.wall_s,
                    "total_in": result.total_in,
                    "total_out": result.total_out,
                    "total_cache": result.total_cache,
                    "parse_fallback": result.parse_fallback,
                    "raw_content": result.raw_content,
                    "workspace": {
                        "roots": prof.roots,
                        "file_count": prof.file_count,
                        "total_bytes": prof.total_bytes,
                        "infra_markers": prof.infra_markers,
                        "running_procs": prof.running_procs,
                    },
                },
                indent=2,
            )
        )

    return result
