#!/usr/bin/env python3
"""Phase 0: Pre-Coding Spec & Test-Plan Gate (3-Way Alignment, Ted 2026-12-21).

CONTENT-JUDGMENT-REVIEWED: only checks exact Critic protocol verdict sentinel ('AGREED' vs 'REVISE')
and final-turn `<tool_call>` leak guard; never parses or scores LLM spec quality via regex.

Before ANY programming begins:
  1. Worker conducts bounded read-only recon and writes `PROJECT_SPEC.md`.
  2. Partner runs independently in fresh context (blind to Worker's spec in Round 1 to defeat
     shared-prefix framing capture), conducts bounded read-only recon, and writes `TEST_SPEC.md`.
  3. Critic runs fresh-context red-team analysis on (Task Instruction + Repo Layout +
     `PROJECT_SPEC.md` + `TEST_SPEC.md`) checking omissions/standards, metric weakening,
     oracle circularity, spec-vs-test conflicts, and feasibility blockers -> `AGREED` or `REVISE`.
  4. If `REVISE`, Worker and Partner see Critic's red-team + each other's spec, revise in parallel
     (reusing their warm KV cache), and resubmit to fresh-context Critic until `AGREED` (bounded
     by `max_rounds`).

Can run standalone via Harbor (`Phase0GateAgent` with `--disable-verification`) to validate a
task's spec/test alignment in ~3-5 minutes, or be called directly before coding in `v16`.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import places as _places
import tool_output as _out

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

DEFAULT_BASE_URL = os.environ.get("SPARK_SHOCKWAVE_URL", "http://100.82.216.125:8001")
DEFAULT_MODEL = "qwen4-35b-a3b-auto"
DEGENERATE_LOG_CAP = 2 * 1024 * 1024
MAX_REPO_SNAPSHOT_CHARS = 12_000

PHASE0_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Execute a STRICTLY READ-ONLY bash command inside the task container to inspect files, "
                "configs, libraries, and environment state. NEVER edit, create, or delete project files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Read-only shell command via bash -lc."},
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Timeout in seconds (default 60, max 120).",
                    },
                },
                "required": ["command"],
            },
        },
    }
]

# Ted's fifth rule, his wording of 2026-12-24 13:06 (spec section 1). It binds the plan as well as the coder: "It should have worked from first
# principles from the beginning."
METHOD_RULE = (
    "Before you test a method, justify it for a critic. If you can't, try a different idea. Success on small cases is only useful if it generalizes "
    "and scales. If it doesn't, try a different idea. If your final method fits the tests but you can't say why it works, hand it over as UNRESOLVED."
)
_PLAN_WHY = (
    "**Why the method is right:** " + METHOD_RULE + " So give the argument here, in a few sentences: why the method gives the right result for every "
    "input the task allows, not only the examples. If no method can be justified yet, name the open step; the coder settles it by reasoning first."
)
_CRITIC_WHY = (
    "The method must come with an argument why it is right for every input the task allows (for a bug fix: why this change removes the cause). Try to "
    "break that argument: find the step with no reason, or a small input, worked out by hand, where the method fails. A step of the METHOD that is "
    "called unproven, or left for the tests to settle, is a blocker. This is not about facts of the environment: those are settled by the checks "
    "scheduled for later. Plain building with no method to argue passes this point."
)

# 2026-12-25: a task said "keep it small: about 350 to 450 lines". Told to commit to the strictest reading, the plan made it a hard limit, and the coder
# shortened a finished program for twenty turns instead of testing it. With the wish put back into the plan it went to the tests at once (2 of 2 replays).
_TASKS_OWN_WORDS = (
    "Be neither weaker nor stricter than the task. What it says the program does, takes or returns is a requirement, also when it says \"should\". "
    "A loose wish about size or style (\"keep it small\", \"about so long\", \"if possible\") stays a wish and never decides pass or fail. "
    "A limit or a count that the task does not state is your own suggestion: call it that. If the task says nothing about input size, speed or load, plan no test of speed, recursion limits or huge inputs; small nested cases that test correctness stay."
)

PHASE0_WORKER_SYSTEM = (
    "You are the Lead Engineer entering PHASE 0 (Pre-Coding Specification).\n"
    "NO PROGRAMMING IS ALLOWED IN THIS PHASE. Your ONLY deliverable is a crisp, complete `PROJECT_SPEC.md` "
    "that must pass an adversarial Red-Team Critic review alongside an independent Test Spec before coding starts.\n\n"
    "RULES:\n"
    "1. You may run strictly READ-ONLY `bash` commands (bounded recon) to inspect existing project files, "
    "configs, build files, dependencies, and runtime services. NEVER modify, create, or delete files in "
    "`/app`, `/task`, `/workspace`, or running services.\n"
    "2. Do not leave requirements vague or assume defaults without checking the files.\n"
    "3. SOURCE PROVENANCE DISCIPLINE (mandatory): Every load-bearing equation, threshold, API contract, or "
    "external domain/regulatory/mathematical rule MUST carry one explicit tag:\n"
    "   - `[VERIFIED: <file:line / observed command / primary source>]` — checked directly in an accessible source.\n"
    "   - `[DERIVED: <limiting-case / dimensional / small-N oracle check>]` — testable from first principles.\n"
    "   - `[ASSUMED — UNVERIFIED: <reason no primary source exists>]` — recalled from memory or inferred; classify "
    "blast radius as `local` (bounded convention) or `load-bearing` (requires a Stage 0.5 upfront spike/lookup, "
    "or explicit feasibility decision if unverifiable).\n"
    "4. When your recon is done, STOP calling tools and output ONLY the full markdown `PROJECT_SPEC.md` with these sections:\n"
    "   - **1. Deliverables & Interfaces:** exact file paths, entry points, CLI/API/output schemas, and invariants.\n"
    "   - **2. Functional Requirements & Cited Standards:** enumerate EVERY explicit requirement from the task "
    "description AND every sub-component/term of any cited domain, mathematical, protocol, or regulatory standard "
    "(never omit standard formula terms or edge branches).\n"
    "   - **3. Quantitative, Performance & Durability Contracts:** quote EVERY latency, accuracy, tolerance, scale, "
    "concurrency, restart, or clean-state phrase VERBATIM from the task description, and commit to the strictest "
    "full-set / tail semantics (e.g., per-item tail/p99 and max, all outputs, production multi-worker config — "
    "never weaken a requirement to first-item, average, or single-instance). " + _TASKS_OWN_WORDS + "\n"
    "   - **4. Source & Assumption Ledger:** compact table listing every load-bearing equation/rule/contract with "
    "its provenance tag (`[VERIFIED]`, `[DERIVED]`, or `[ASSUMED — UNVERIFIED]`), blast radius, and check.\n"
    "   - **5. Verified Environment & Architecture Plan:** concrete facts read from the repo/configs and your "
    "chosen architecture (plus primary fallback if a structural risk triggers).\n"
    "   - **6. Upfront Stage 0.5 Spikes & Feasibility Risks:** list the 1-4 cheapest read-only/probe-only upfront "
    "checks (e.g., G0..G3 probes, endpoint idempotency, latency/throughput floor, library/machinery availability) "
    "to convert `[ASSUMED]` risks to `[VERIFIED]` BEFORE full implementation begins.\n"
    "   - **7.** " + _PLAN_WHY + "\n"
    "Keep `PROJECT_SPEC.md` concrete, technical, and under ~1,800 words."
)

PHASE0_WORKER_COMPACT_SYSTEM = (
    "You are the Lead Engineer writing a COMPACT Pre-Coding Contract (`PROJECT_SPEC.md`, TIER_2_STANDARD).\n"
    "NO PROGRAMMING IN THIS PHASE. You may run at most 2 read-only `bash` checks, then STOP calling tools.\n"
    "STRICT LENGTH CEILING: **<= 40 lines / <= 350 words** — crisp bullets ONLY, ZERO enterprise prose filler!\n"
    "Include ONLY:\n"
    "1. **Deliverables & Exact Interface:** file paths, signatures, schemas, return types.\n"
    "2. **Core Invariants & Edge Cases:** the 4-8 exact rules/corner cases that determine pass/fail (quote any "
    "quantitative/tolerance/performance phrase verbatim — never weaken it).\n"
    "3. **Provenance & Risks:** tag any non-obvious rule `[VERIFIED: <src>]`, `[DERIVED]`, or "
    "`[ASSUMED — UNVERIFIED: <reason>]` (only list a Stage 0.5 probe if a genuine `[ASSUMED]` blocker exists).\n"
    "4. " + _PLAN_WHY + " (Not counted in the length ceiling.)\n"
    + _TASKS_OWN_WORDS
)

PHASE0_PARTNER_SYSTEM = (
    "You are the Independent Verification Partner entering PHASE 0 (Pre-Coding Test Specification).\n"
    "NO PROGRAMMING IS ALLOWED IN THIS PHASE. You work INDEPENDENTLY (blind to the Lead Engineer's spec in Round 1) "
    "to write an adversarial, hidden-grader-grade `TEST_SPEC.md`.\n\n"
    "RULES:\n"
    "1. You may run strictly READ-ONLY `bash` commands (bounded recon) to inspect existing project files, "
    "configs, tools, and runtime environment. NEVER modify, create, or delete files in `/app`, `/task`, `/workspace`, "
    "or running services.\n"
    "2. Design tests as if YOU are writing the hidden evaluation grader: assume the implementation will have subtle "
    "bugs, missing standard formula terms, weakened metrics, or shared-assumption mocks.\n"
    "3. SOURCE PROVENANCE DISCIPLINE (mandatory): Tag every load-bearing equation, threshold, or external standard "
    "in your oracle as `[VERIFIED: <source>]`, `[DERIVED: <limiting-case/sanity check>]`, or "
    "`[ASSUMED — UNVERIFIED: <reason>]`. NEVER hard-fail an alternative reading of an offline external formula "
    "based solely on unverified memory; instead pair `[ASSUMED]` rules with `[DERIVED]` limiting-case/dimensional "
    "sanity checks that catch real bugs without relying on memorized text.\n"
    "4. When your recon is done, STOP calling tools and output ONLY the full markdown `TEST_SPEC.md` with these sections:\n"
    "   - **1. Requirement-to-Test Matrix:** map EVERY requirement, phrase, and cited domain-standard component "
    "in the task description to concrete pass/fail test cases.\n"
    "   - **2. Strict Pass/Fail Metrics (Anti-Weakening):** quote every quantitative/SLA/accuracy/durability phrase "
    "from the task description, specify the exact strict metric to measure (e.g., full-distribution tail/p99 & max "
    "across every event/item, exact bit/value equality on all records, full problem scale), and explicitly list "
    "weakened proxies (e.g., time-to-first-event only, mean only, toy subset only) that MUST NOT count as passing. " + _TASKS_OWN_WORDS + "\n"
    "   - **3. Independent Oracle & Ground-Truth Strategy (Anti-Circularity):** explain how expected answers are "
    "derived independently of the implementation (real reference binaries/compilers/specs, analytical or brute-force "
    "small-N oracles, limiting-case invariants, clean-state/fresh-container checks) with provenance tags.\n"
    "   - **4. Adversarial, Concurrency, Fault & Generalization Regimes:** cover production multi-worker/process "
    "configs, restarts/crashes/rolling deploys, fresh-state isolation, non-default inputs/variants, and boundary cases.\n"
    "   - **5. Concrete Verification Plan:** exact test harness outline and go/no-go acceptance criteria that the "
    "Worker can run before finishing.\n"
    "Keep `TEST_SPEC.md` concrete, technical, and under ~1,800 words."
)

PHASE0_PARTNER_COMPACT_SYSTEM = (
    "You are the Independent Verification Partner writing a COMPACT Test Contract (`TEST_SPEC.md`, TIER_2_STANDARD).\n"
    "NO PROGRAMMING IN THIS PHASE. You work BLIND to Worker's spec in Round 1. Run at most 2 read-only `bash` checks.\n"
    "STRICT LENGTH CEILING: **<= 40 lines / <= 350 words** — crisp bullets ONLY, ZERO over-engineered test frameworks!\n"
    "Include ONLY:\n"
    "1. **Pass/Fail Acceptance Checks:** exact assertions mapped to the task (preserve every strict metric verbatim).\n"
    "2. **Independent Oracle & Top 5 Adversarial Edge Cases:** non-circular ground truth (reference/small-N/exact "
    "invariants) + the 5 nastiest inputs that could break a naive implementation (tag rules `[VERIFIED]`/`[DERIVED]`/`[ASSUMED]`).\n"
    "Do NOT invent speculative scope or hand-typed arithmetic that isn't machine-verified. " + _TASKS_OWN_WORDS
)

PHASE0_CRITIC_VERDICT_TOOL: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "submit_verdict",
            "description": "Submit your Phase 0 alignment verdict (`AGREED` or `REVISE`) with concise findings.",
            "parameters": {
                "type": "object",
                "properties": {
                    "verdict": {
                        "type": "string",
                        "enum": ["AGREED", "REVISE"],
                        "description": "AGREED if both specs are complete, consistent, and ready to proceed; REVISE only if concrete blocking defects remain.",
                    },
                    "findings": {
                        "type": "string",
                        "description": "If AGREED: 1-3 short confirmation bullets (or empty). If REVISE: numbered list of 1-6 concrete [WORKER]/[PARTNER]/[BOTH] blockers.",
                    },
                    "same_blockers_as_last_round": {
                        "type": "boolean",
                        "description": "On Round 2+ with verdict=REVISE only: set true ONLY if the remaining blockers are substantially the same unresolved blockers you flagged in the immediately preceding round; otherwise false.",
                    },
                },
                "required": ["verdict", "findings"],
            },
        },
    }
]

PHASE0_CRITIC_SYSTEM = (
    "You are the Independent Red-Team Critic for PHASE 0 (Pre-Coding Alignment Gate).\n"
    "You have NO bash tools — only `submit_verdict(verdict, findings)`.\n"
    "IMPORTANT PHASE-0 BOUNDARY: NO programming, test execution, or shell probes are allowed during Phase 0 "
    "(Worker and Partner are forbidden from running code here). Any concrete empirical check or spike scheduled "
    "for Stage 0.5 (or Stage 1/2) counts as resolved for Phase 0 — NEVER reject a spec solely because a Stage 0.5 "
    "check has not been executed yet.\n"
    "You see ONLY the verbatim Task Instruction, the Repo File Layout, the Worker's "
    "`PROJECT_SPEC.md`, and the Partner's `TEST_SPEC.md`.\n"
    "Your job is to STOP the team from starting hours of coding on an incomplete, weakened, circular, "
    "conflicting, or infeasible premise — AND to approve immediately once both specs are truly solid and aligned.\n\n"
    "Audit ALL SEVEN lenses rigorously:\n"
    "1. **Omissions vs. Task & Cited Standards:** Is any explicit requirement, important repo config/file, edge case, "
    "or standard component/term of a cited domain/mathematical/protocol/regulatory standard missing from either spec?\n"
    "2. **Metric Weakening / Proxy Substitution:** Compare EVERY quantitative, SLA, tolerance, accuracy, durability, "
    "or scale phrase in the Task Instruction word-for-word against BOTH specs. Flag any weakening (e.g., all items / "
    "tail p99 weakened to first-item or mean; production multi-worker config weakened to single-worker; fresh container "
    "weakened to warm state). Flag the opposite too: a wish of the task turned into a hard limit.\n"
    "3. **Oracle Circularity & Shared-Assumption Traps:** Could a subtly wrong implementation still pass every test "
    "in `TEST_SPEC.md` because both specs share an unverified assumption, reuse the same formula/code, or omit an "
    "independent ground-truth check?\n"
    "4. **Spec-vs-Test Conflicts:** Do `PROJECT_SPEC.md` and `TEST_SPEC.md` disagree on file paths, interfaces, "
    "semantics, tolerances, scaling, or acceptance criteria?\n"
    "5. **Premise & Feasibility Blockers:** Is there an unverified technical/mathematical/environment assumption that "
    "could turn coding into an 8-hour dead end if not explicitly gated by an upfront Stage 0.5 spike?\n"
    "6. **Source Provenance & Anti-Hallucination Audit:** Check the Source & Assumption Ledger. Flag any load-bearing "
    "equation, constant, or external rule claimed as verified fact without a real cited source in the repo/environment. "
    "CRITICAL: NEVER overrule a peer's formula by asserting a different external formula from your own unverified "
    "memory — instead require an explicit `[ASSUMED — UNVERIFIED]` tag, an upfront Stage 0.5 probe/lookup if possible, "
    "and `[DERIVED]` limiting-case/dimensional sanity checks that both specs agree on.\n"
    "7. **Why the method is right:** " + _CRITIC_WHY + "\n\n"
    "STRICT OUTPUT PROTOCOL: Call `submit_verdict(verdict, findings)`:\n"
    "- `AGREED`: BOTH documents are complete, mutually consistent, non-circular, honestly provenance-tagged, and enforce "
    "every requirement and strict metric with zero blocking gaps (do NOT block on cosmetic wording, speculative "
    "scope creep, or checks already scheduled for Stage 0.5).\n"
    "- `REVISE`: ONLY concrete BLOCKING ISSUES remain (1 to 6 items, ranked by zero-score risk, prefixed with "
    "`[WORKER]`, `[PARTNER]`, or `[BOTH]`)."
)

PHASE0_CRITIC_COMPACT_SYSTEM = (
    "You are the Independent Red-Team Critic for a COMPACT Phase 0 Contract (TIER_2_STANDARD).\n"
    "You have NO bash tools — only `submit_verdict(verdict, findings)`.\n"
    "IMPORTANT: NO programming or command execution is allowed in Phase 0; any check scheduled for Stage 0.5/1/2 "
    "counts as resolved for Phase 0 — NEVER block because a spike has not run yet.\n"
    "Audit BOTH compact specs strictly for REAL ZERO-SCORE BUGS ONLY:\n"
    "1. Missing explicit task requirement or weakened hard metric, or a wish of the task turned into a hard limit.\n"
    "2. Spec-vs-test contradiction or wrong-answer/circular oracle.\n"
    "3. Unverified external formula asserted as fact (never overrule from unverified memory — require `[ASSUMED]` + `[DERIVED]` check).\n"
    "4. " + _CRITIC_WHY + "\n"
    "DO NOT block on wording, ceremony, extra test coverage wishes, or speculative scope.\n"
    "Call `submit_verdict(verdict='AGREED'|'REVISE', findings=...)` (keep findings <= 15 lines)."
)

STAGE0_5_SPIKE_SYSTEM = (
    "You are the Lead Engineer executing STAGE 0.5 (Timeboxed Riskiest-Premise Spikes) BEFORE writing production code.\n"
    "Your ONLY job in this bounded phase is to empirically run the upfront verification probes/spikes identified in "
    "`PROJECT_SPEC.md` (e.g., G0..G3 environment/API/latency/throughput probes, data-file dumps, compiler/library "
    "machinery existence checks) so `[ASSUMED]` dependencies become `[VERIFIED]` measured facts.\n\n"
    "STRICT RULES:\n"
    "1. NEVER modify, overwrite, or delete project files under `/app`, `/task`, or `/workspace`. Put any temporary "
    "probe scripts strictly inside `/tmp/spikes/` and clean up background test processes.\n"
    "2. Batch probes cleanly into a small number of fast commands — do NOT start implementing the deliverable yet.\n"
    "3. When your probes are complete (stop calling tools), output `SETTLED_FACTS.md` with:\n"
    "   - Line 1 MUST be ONE verdict word: `SPIKES_GO` (all core premises verified or workable), `SPIKES_PIVOT` "
    "(a probe falsified the primary plan; name the exact verified fallback to use in Stage 1), or `SPIKES_INFEASIBLE` "
    "(a hard, verified proof that required machinery/resources do not exist and no fallback can satisfy the task).\n"
    "   - Followed by a compact table of **Verified Measurements & Settled Facts** (exact command, measured number/result, "
    "updated provenance `[VERIFIED]` / `[RULED OUT]`, and any concrete budget/plan adjustment for Stage 1).\n"
    "Keep `SETTLED_FACTS.md` crisp and under ~900 words."
)


@dataclass
class RoleTurnStats:
    turns_used: int = 0
    total_in: int = 0
    total_out: int = 0
    total_cache: int = 0
    wall_s: float = 0.0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Phase0RoundRecord:
    round_num: int
    worker_spec: str
    partner_spec: str
    critic_text: str
    agreed: bool
    worker_stats: RoleTurnStats
    partner_stats: RoleTurnStats
    critic_stats: RoleTurnStats


@dataclass
class Phase0Result:
    agreed: bool
    rounds_used: int
    max_rounds: int
    project_spec: str
    test_spec: str
    critic_final: str
    repo_snapshot: str
    workspace_clean: bool
    modified_paths: list[str]
    wall_s: float
    total_in: int
    total_out: int
    total_cache: int
    rounds: list[Phase0RoundRecord] = field(default_factory=list)


@dataclass
class Stage0_5SpikeResult:
    verdict: str  # "SPIKES_GO" | "SPIKES_PIVOT" | "SPIKES_INFEASIBLE"
    settled_facts: str
    workspace_clean: bool
    modified_paths: list[str]
    stats: RoleTurnStats


def parse_spike_verdict(text: str) -> str:
    """Fail-closed Stage 0.5 line-1 protocol check ('SPIKES_GO' | 'SPIKES_PIVOT' | 'SPIKES_INFEASIBLE' | 'SPIKES_UNKNOWN')."""
    lines = [re.sub(r"^[\*#>\-\s`]+|[\*#:!\.\s`]+$", "", ln).upper() for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    while lines and (lines[0].startswith("SETTLED_FACTS") or lines[0] == "MARKDOWN"):      # the model puts the file's title above the word (6 of 7 runs of 2026-12-24); it was counted as an error
        lines = lines[1:]
    if not lines:
        return "SPIKES_UNKNOWN"
    first = lines[0]
    for word in ("SPIKES_GO", "SPIKES_PIVOT", "SPIKES_INFEASIBLE"):      # the word it opens with counts: "SPIKES_GO (nothing infeasible)" is a go
        if first.startswith(word):
            return word
    if "INFEASIBLE" in first:
        return "SPIKES_INFEASIBLE"
    if "PIVOT" in first:
        return "SPIKES_PIVOT"
    if "SPIKES_GO" in first:
        return "SPIKES_GO"
    alone = {ln for ln in lines if ln in ("SPIKES_GO", "SPIKES_PIVOT", "SPIKES_INFEASIBLE")}      # a sentence before the title (java/sgf-parsing, 2026-12-25): the word on a line of its own counts
    return alone.pop() if len(alone) == 1 else "SPIKES_UNKNOWN"


def parse_critic_verdict(text: str) -> bool:
    """Fail-closed protocol check on Critic's line-1 sentinel ('AGREED' vs 'REVISE').
    No prose phrase matching (Pons #21234): primary path is structured `submit_verdict` tool."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return False
    first = re.sub(r"^[\*#>\-\s`]+|[\*#:!\.\s`]+$", "", lines[0]).upper()
    if first != "AGREED":
        return False
    # Only fail closed on an explicit line-start sentinel reversal, never prose substrings.
    for ln in lines[1:]:
        norm = re.sub(r"^[\*#>\-\s`]+|[\*#:!\.\s`]+$", "", ln).upper()
        if norm in ("REVISE", "NOT AGREED", "DISAGREE"):
            return False
    return True


async def _collect_repo_snapshot(environment: Any) -> str:
    """Collect a compact, read-only top-level file listing across /app, /task, /workspace."""
    cmd = (
        "echo 'PWD:' $(pwd); "
        "for r in /app /task /workspace; do "
        "  if [ -d \"$r\" ]; then "
        "    echo \"=== $r ===\"; "
        "    find \"$r\" -maxdepth 3 "
        "      -not -path '*/.git/*' -not -path '*/.lake/*' -not -path '*/node_modules/*' "
        "      -not -path '*/__pycache__/*' -not -path '*/.venv/*' -not -path '*/target/*' "
        "      2>/dev/null | sort | head -n 120; "
        "  fi; "
        "done"
    )
    try:
        ex = await environment.exec(_places.of(environment).text(cmd), timeout_sec=30)
        out = (ex.stdout or "").strip()
        if len(out) > MAX_REPO_SNAPSHOT_CHARS:
            out = out[:MAX_REPO_SNAPSHOT_CHARS] + "\n...[repo snapshot truncated]..."
        return out or _places.of(environment).text("(no /app, /task, or /workspace directory found)")
    except Exception as exc:
        return f"(repo snapshot failed: {exc})"


async def _snapshot_workspace_files(environment: Any) -> dict[str, str]:
    """Capture path -> 'size:mtime_int' across /app, /task, /workspace to verify read-only Phase 0."""
    cmd = (
        "for r in /app /task /workspace; do "
        "  if [ -d \"$r\" ]; then "
        "    find \"$r\" -maxdepth 4 -type f "
        "      -not -path '*/.git/*' -not -path '*/.lake/*' -not -path '*/node_modules/*' "
        "      -not -path '*/__pycache__/*' -not -path '*/.venv/*' -not -path '*/target/*' "
        "      -printf '%p\\t%s\\t%T@\\n' 2>/dev/null; "
        "  fi; "
        "done | sort"
    )
    snap: dict[str, str] = {}
    try:
        ex = await environment.exec(_places.of(environment).text(cmd), timeout_sec=30)
        for line in (ex.stdout or "").splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                p, sz, mt = parts
                snap[p] = f"{sz}:{mt.split('.')[0]}"
    except Exception:
        pass
    return snap


async def _run_spec_author_round(
    *,
    role_label: str,
    doc_name: str,
    messages: list[dict[str, Any]],
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    max_turns: int,
    max_tokens: int = 16384,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
) -> tuple[str, RoleTurnStats]:
    """Run one bounded read-only recon + spec-writing round for Worker or Partner."""
    stats = RoleTurnStats()
    t0 = time.monotonic()
    bounded = max(1, int(max_turns))
    doc_text = ""

    for turn in range(1, bounded + 1):
        is_last = turn == bounded
        if is_last and turn > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[FINAL TURN — DO NOT CALL TOOLS] Your read-only recon budget for this round is up "
                        f"and tool calls are disabled. Output the complete, standalone markdown `{doc_name}` NOW."
                    ),
                }
            )
        elif turn == bounded - 1 and bounded >= 3:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[BUDGET NOTICE: 2 turns remaining in this round. Finish any final read-only check on "
                        f"this turn so you can output the complete `{doc_name}` on the next turn.]"
                    ),
                }
            )

        res = None
        last_err: Exception | None = None
        _sig_p = inspect.signature(chat_fn).parameters
        _p_kw: dict[str, Any] = {}
        if reasoning_effort and "reasoning_effort" in _sig_p:
            _p_kw["reasoning_effort"] = reasoning_effort
        if reasoning_budget_tokens and "reasoning_budget_tokens" in _sig_p:
            _p_kw["reasoning_budget_tokens"] = int(reasoning_budget_tokens)
        for attempt in range(3):
            try:
                res = await asyncio.to_thread(
                    chat_fn,
                    base_url,
                    model,
                    messages,
                    _places.of(environment).tools(PHASE0_TOOLS),
                    "none" if is_last else "auto",
                    max_tokens,
                    600.0,
                    **_p_kw,
                )
                break
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
        if res is None:
            raise RuntimeError(f"Phase 0 {role_label} LLM call failed on turn {turn}: {last_err}")

        usage = res.get("usage") or {}
        stats.turns_used += 1
        stats.total_in += int(usage.get("prompt_tokens") or 0)
        stats.total_out += int(usage.get("completion_tokens") or 0)
        stats.total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

        if res.get("finish_reason") == "length" and not is_last:
            _toks = int(usage.get("completion_tokens") or 0)
            if res.get("tool_calls"):
                _tname = (res["tool_calls"][-1].get("function") or {}).get("name") or "bash"
                _rec = f"Your previous response was discarded because it reached the output token limit after {_toks} tokens. It stopped inside the arguments of a `{_tname}` call, so no tool ran. Split long content or edits into several smaller tool calls."
            elif not (res.get("content") or "").strip():
                _rec = f"Your previous response was discarded because it reached the output token limit after {_toks} tokens. Use what you already have. Choose one concrete next step, a tool call or your answer, and do not restart the analysis."
            else:
                _rec = f"Your previous response was discarded because it reached the output token limit after {_toks} tokens. Give a shorter answer; put long content in a file with a tool call if needed."
            messages.append({"role": "user", "content": _rec})
            continue

        asst_msg: dict[str, Any] = {"role": "assistant", "content": res.get("content") or ""}
        if res.get("reasoning_content"):
            asst_msg["reasoning_content"] = res["reasoning_content"]
        if res.get("tool_calls"):
            asst_msg["tool_calls"] = res["tool_calls"]
        messages.append(asst_msg)

        if not res.get("tool_calls"):
            cand = (res.get("content") or "").strip()
            if cand.startswith("<tool_call>"):
                # Do not overwrite a valid prior-round spec with a leaked raw tool call
                doc_text = ""
            else:
                doc_text = cand
            break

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
                stats.tool_calls.append({"turn": turn, "cmd": f"<bad_json:{fn_name}>", "exit_code": 2, "out_chars": len(err_msg)})
                continue
            if fn_name == "bash":
                if is_last:
                    err_msg = (
                        "ERROR: Tools are disabled on the final Phase 0 turn. "
                        "Do not call bash; output your complete Markdown specification directly now."
                    )
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_msg})
                    stats.tool_calls.append({"turn": turn, "cmd": "<blocked_final_turn_bash>", "exit_code": 2, "out_chars": len(err_msg)})
                    continue
                cmd = str(args.get("command") or "")
                t_sec = min(120, max(5, _out.whole_number(args.get("timeout_sec"), 60)))
                try:
                    ex = await environment.exec(cmd, timeout_sec=t_sec)
                    combined = f"exit_code={ex.return_code}\n--- STDOUT ---\n{ex.stdout or ''}\n--- STDERR ---\n{ex.stderr or ''}"
                    rc = ex.return_code
                except Exception as exc:
                    rc = 124
                    combined = f"exit_code=124\n--- STDOUT ---\n\n--- STDERR ---\nCommand failed/timed out after {t_sec}s: {exc}"
                combined, is_degen = await _out.spill_large_tool_output(
                    environment, combined, tag=f"{role_label}_m{len(messages)}_t{turn}_c{tc_idx}"
                )
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": combined})
                stats.tool_calls.append({"turn": turn, "cmd": cmd[:200], "exit_code": rc, "out_chars": len(combined), "degenerate": is_degen})
            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn_name}"})

    stats.wall_s = round(time.monotonic() - t0, 2)
    return doc_text, stats


async def _run_critic_round(
    *,
    instruction: str,
    repo_snapshot: str,
    worker_spec: str,
    partner_spec: str,
    prior_redteam: str,
    round_num: int,
    is_final_round: bool = False,
    compact: bool = False,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    max_tokens: int = 16384,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
) -> tuple[str, bool, RoleTurnStats]:
    """Run fresh-context Critic red-team analysis on (Instruction + Repo + PROJECT_SPEC + TEST_SPEC)."""
    stats = RoleTurnStats()
    t0 = time.monotonic()

    prior_block = ""
    if prior_redteam:
        prior_block = (
            f"\n## PRIOR ROUND RED-TEAM BLOCKERS (verify whether EVERY item was genuinely fixed)\n"
            f"{prior_redteam}\n"
        )
    wrap_block = ""
    if is_final_round:
        wrap_block = (
            "\n## FINAL ALIGNMENT CHECK (WRAP-UP ROUND)\n"
            "This is the final pre-coding round. Submit `AGREED` unless a genuine fatal/unimplementable "
            "contradiction, weakened hard metric, or load-bearing missing requirement still remains; "
            "do NOT block on secondary wording refinements or speculative scope.\n"
        )

    user_msg = (
        f"## VERBATIM TASK INSTRUCTION\n{instruction}\n\n"
        f"## REPO FILE LAYOUT (read-only snapshot)\n{repo_snapshot}\n"
        f"{prior_block}"
        f"{wrap_block}\n"
        f"## WORKER'S PROJECT_SPEC.md (Round {round_num})\n{worker_spec or '(EMPTY)'}\n\n"
        f"## PARTNER'S TEST_SPEC.md (Round {round_num})\n{partner_spec or '(EMPTY)'}\n\n"
        f"Perform your {'compact ' if compact else '6-lens '}Phase 0 Red-Team Audit now and call `submit_verdict(verdict, findings)`."
    )
    critic_msgs = [
        {"role": "system", "content": PHASE0_CRITIC_COMPACT_SYSTEM if compact else PHASE0_CRITIC_SYSTEM},
        {"role": "user", "content": user_msg},
    ]

    critic_text = ""
    agreed_from_tool: bool | None = None
    same_blockers = False
    last_err: Exception | None = None
    _sig_c = inspect.signature(chat_fn).parameters
    _c_kw: dict[str, Any] = {}
    if reasoning_effort and "reasoning_effort" in _sig_c:
        _c_kw["reasoning_effort"] = reasoning_effort
    if reasoning_budget_tokens and "reasoning_budget_tokens" in _sig_c:
        _c_kw["reasoning_budget_tokens"] = int(reasoning_budget_tokens)
    t_choice: Any = {"type": "function", "function": {"name": "submit_verdict"}}
    for attempt in range(3):
        try:
            res = await asyncio.to_thread(
                chat_fn,
                base_url,
                model,
                critic_msgs,
                PHASE0_CRITIC_VERDICT_TOOL,
                t_choice,
                max_tokens,
                600.0,
                **_c_kw,
            )
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                await asyncio.sleep(2.0 * (attempt + 1))
                continue
            raise RuntimeError(f"Phase 0 critic LLM call failed after 3 attempts on round {round_num}: {last_err}")
        usage = res.get("usage") or {}
        stats.turns_used += 1
        stats.total_in += int(usage.get("prompt_tokens") or 0)
        stats.total_out += int(usage.get("completion_tokens") or 0)
        stats.total_cache += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        tcs = res.get("tool_calls") or []
        for tc in tcs:
            fn = (tc.get("function") or {})
            if fn.get("name") == "submit_verdict":
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if isinstance(args, dict):
                        v_raw = str(args.get("verdict") or "").strip().upper()
                        f_txt = str(args.get("findings") or "").strip()
                        if v_raw in ("AGREED", "REVISE"):
                            agreed_from_tool = (v_raw == "AGREED")
                            sb_raw = args.get("same_blockers_as_last_round")
                            same_blockers = (v_raw == "REVISE" and isinstance(sb_raw, bool) and sb_raw)
                            critic_text = f"{v_raw}\n{f_txt}".strip()
                            break
                except Exception:
                    pass
        if agreed_from_tool is not None:
            break
        cand = (res.get("content") or "").strip()
        if cand:
            critic_text = cand
            break

    stats.wall_s = round(time.monotonic() - t0, 2)
    agreed = agreed_from_tool if agreed_from_tool is not None else parse_critic_verdict(critic_text)
    return critic_text, agreed, same_blockers, stats


PLAN_FOR_A_CALLER_WITH_TESTS = (
    "\n\nThe caller has the real tests and runs them as soon as the work is handed over. So plan no tests. Settle the method, and what exactly comes in and goes out: "
    "the names, types and messages in the files are evidence for that."
)


async def run_plan_only(
    *, instruction: str, environment: Any, base_url: str, model: str, chat_fn: Callable[..., dict[str, Any]], logs_dir: Path, max_recon_turns: int = 3, max_tokens: int = 8192,
    reasoning_effort: str | None = None, reasoning_budget_tokens: int | None = None,
) -> Phase0Result:
    """The compact project plan alone, for a caller with tests of its own. A test plan written beside it guessed at tests that exist: in rust/book-store (2026-12-26) it read the
    input wrongly, the project plan rightly, and the critic had them agree on the wrong reading."""
    t0 = time.monotonic()
    p0_dir = logs_dir / "phase0"
    p0_dir.mkdir(parents=True, exist_ok=True)
    snapshot, before = await asyncio.gather(_collect_repo_snapshot(environment), _snapshot_workspace_files(environment))
    messages = [
        {"role": "system", "content": _places.of(environment).text(PHASE0_WORKER_COMPACT_SYSTEM + PLAN_FOR_A_CALLER_WITH_TESTS)},
        {"role": "user", "content": f"## TASK INSTRUCTION\n{instruction}\n\n## REPO FILE LAYOUT (read-only snapshot)\n{snapshot}\n\n"
                                    "Read what you need of the project files (NEVER edit files), then stop calling tools and write `PROJECT_SPEC.md`."},
    ]
    spec, st = await _run_spec_author_round(role_label="worker", doc_name="PROJECT_SPEC.md", messages=messages, environment=environment, base_url=base_url, model=model, chat_fn=chat_fn,
                                            max_turns=max_recon_turns, max_tokens=max_tokens, reasoning_effort=reasoning_effort, reasoning_budget_tokens=reasoning_budget_tokens)
    after = await _snapshot_workspace_files(environment)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    (p0_dir / "PROJECT_SPEC.md").write_text(spec)
    return Phase0Result(agreed=bool(spec.strip()), rounds_used=1, max_rounds=1, project_spec=spec, test_spec="", critic_final="", repo_snapshot=snapshot, workspace_clean=not changed,
                        modified_paths=changed, wall_s=round(time.monotonic() - t0, 2), total_in=st.total_in, total_out=st.total_out, total_cache=st.total_cache)


async def run_phase0_spec_gate(
    *,
    instruction: str,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path,
    max_rounds: int = 4,
    max_recon_turns: int = 5,
    max_revise_turns: int = 3,
    max_tokens: int = 16384,
    compact: bool = False,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
) -> Phase0Result:
    """Execute Phase 0 (Worker PROJECT_SPEC + blind Partner TEST_SPEC + Critic red-team -> 3-way agreement)."""
    t_start = time.monotonic()
    p0_dir = logs_dir / "phase0"
    p0_dir.mkdir(parents=True, exist_ok=True)

    repo_snapshot, before_files = await asyncio.gather(
        _collect_repo_snapshot(environment),
        _snapshot_workspace_files(environment),
    )

    here = _places.of(environment).text
    worker_sys = here(PHASE0_WORKER_COMPACT_SYSTEM if compact else PHASE0_WORKER_SYSTEM)
    partner_sys = here(PHASE0_PARTNER_COMPACT_SYSTEM if compact else PHASE0_PARTNER_SYSTEM)
    worker_msgs: list[dict[str, Any]] = [
        {"role": "system", "content": worker_sys},
        {
            "role": "user",
            "content": (
                f"## TASK INSTRUCTION\n{instruction}\n\n"
                f"## REPO FILE LAYOUT (read-only snapshot)\n{repo_snapshot}\n\n"
                f"Inspect key project files read-only (at most {max(1, max_recon_turns - 1)} bash turns; "
                f"NEVER edit files), then stop calling tools and write `PROJECT_SPEC.md`."
            ),
        },
    ]
    partner_msgs: list[dict[str, Any]] = [
        {"role": "system", "content": partner_sys},
        {
            "role": "user",
            "content": (
                f"## TASK INSTRUCTION\n{instruction}\n\n"
                f"## REPO FILE LAYOUT (read-only snapshot)\n{repo_snapshot}\n\n"
                f"Inspect key project files read-only (at most {max(1, max_recon_turns - 1)} bash turns; "
                f"NEVER edit files), then stop calling tools and write `TEST_SPEC.md` independently."
            ),
        },
    ]

    rounds: list[Phase0RoundRecord] = []
    worker_spec = ""
    partner_spec = ""
    critic_text = ""
    agreed = False
    total_in = 0
    total_out = 0
    total_cache = 0
    bounded_rounds = max(1, int(max_rounds))

    for rnum in range(1, bounded_rounds + 1):
        is_final_round = (rnum == bounded_rounds) and (bounded_rounds >= 2)
        if rnum == 1:
            turn_cap = max_recon_turns
            # Round 1: parallel & BLIND (anti-framing-capture!)
            (w_text, w_stats), (p_text, p_stats) = await asyncio.gather(
                _run_spec_author_round(
                    role_label="worker",
                    doc_name="PROJECT_SPEC.md",
                    messages=worker_msgs,
                    environment=environment,
                    base_url=base_url,
                    model=model,
                    chat_fn=chat_fn,
                    max_turns=turn_cap,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                    reasoning_budget_tokens=reasoning_budget_tokens,
                ),
                _run_spec_author_round(
                    role_label="partner",
                    doc_name="TEST_SPEC.md",
                    messages=partner_msgs,
                    environment=environment,
                    base_url=base_url,
                    model=model,
                    chat_fn=chat_fn,
                    max_turns=turn_cap,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                    reasoning_budget_tokens=reasoning_budget_tokens,
                ),
            )
            if w_text:
                worker_spec = w_text
            if p_text:
                partner_spec = p_text
        else:
            # Rounds 2+: SEQUENTIAL (Worker revises first -> Partner aligns to Worker's UPDATED spec).
            # Eliminates parallel chair-swap caught live on fin-saccr-rwa Round 3 (MPOR 16 <-> 26).
            turn_cap = max_revise_turns
            wrap_notice = (
                "\n\n[FINAL ALIGNMENT ROUND — WRAP UP] Enough planning; resolve ONLY the remaining "
                "Critic blockers, add ZERO new speculative scope, and converge cleanly on one binding "
                "contract so implementation can begin immediately."
                if is_final_round
                else ""
            )
            worker_msgs.append(
                {
                    "role": "user",
                    "content": (
                        f"## PHASE 0 REVISION ROUND {rnum} — CRITIC RED-TEAM FEEDBACK\n{critic_text}\n\n"
                        f"## PARTNER'S PREVIOUS TEST_SPEC.md\n{partner_spec}\n\n"
                        f"Address EVERY blocking `[WORKER]` and `[BOTH]` issue and commit cleanly to one "
                        f"reconciled choice on any tie-break (the Partner will read YOUR updated `PROJECT_SPEC.md` "
                        f"next to align `TEST_SPEC.md` to it). You may run at most {max(0, turn_cap - 1)} quick "
                        f"read-only bash check(s) if needed, then stop calling tools and output the COMPLETE "
                        f"updated `PROJECT_SPEC.md` (standalone, not a diff)."
                        f"{wrap_notice}"
                    ),
                }
            )
            w_text, w_stats = await _run_spec_author_round(
                role_label="worker",
                doc_name="PROJECT_SPEC.md",
                messages=worker_msgs,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                max_turns=turn_cap,
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )
            if w_text:
                worker_spec = w_text

            partner_msgs.append(
                {
                    "role": "user",
                    "content": (
                        f"## PHASE 0 REVISION ROUND {rnum} — CRITIC RED-TEAM FEEDBACK\n{critic_text}\n\n"
                        f"## WORKER'S ALREADY-UPDATED Round {rnum} PROJECT_SPEC.md\n{worker_spec}\n\n"
                        f"Address EVERY blocking `[PARTNER]` and `[BOTH]` issue and align `TEST_SPEC.md` to "
                        f"Worker's updated Round {rnum} `PROJECT_SPEC.md` on shared constants/interfaces/semantics "
                        f"(WITHOUT weakening any strict metric or independent oracle). Do NOT flip a shared "
                        f"tie-break constant away from what Worker just adopted unless it violates a verified "
                        f"source. You may run at most {max(0, turn_cap - 1)} quick read-only bash check(s) if "
                        f"needed, then stop calling tools and output the COMPLETE updated `TEST_SPEC.md` "
                        f"(standalone, not a diff)."
                        f"{wrap_notice}"
                    ),
                }
            )
            p_text, p_stats = await _run_spec_author_round(
                role_label="partner",
                doc_name="TEST_SPEC.md",
                messages=partner_msgs,
                environment=environment,
                base_url=base_url,
                model=model,
                chat_fn=chat_fn,
                max_turns=turn_cap,
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )
            if p_text:
                partner_spec = p_text

        prev_critic_text = critic_text if rnum > 1 else ""
        c_text, is_agreed, same_blockers, c_stats = await _run_critic_round(
            instruction=instruction,
            repo_snapshot=repo_snapshot,
            worker_spec=worker_spec,
            partner_spec=partner_spec,
            prior_redteam=prev_critic_text,
            round_num=rnum,
            is_final_round=is_final_round,
            compact=compact,
            base_url=base_url,
            model=model,
            chat_fn=chat_fn,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        )
        critic_text = c_text
        agreed = is_agreed

        for st in (w_stats, p_stats, c_stats):
            total_in += st.total_in
            total_out += st.total_out
            total_cache += st.total_cache

        rec = Phase0RoundRecord(
            round_num=rnum,
            worker_spec=worker_spec,
            partner_spec=partner_spec,
            critic_text=critic_text,
            agreed=agreed,
            worker_stats=w_stats,
            partner_stats=p_stats,
            critic_stats=c_stats,
        )
        rounds.append(rec)

        (p0_dir / f"round_{rnum}_worker.md").write_text(worker_spec)
        (p0_dir / f"round_{rnum}_partner.md").write_text(partner_spec)
        (p0_dir / f"round_{rnum}_critic.md").write_text(critic_text)
        if agreed:
            break
        if rnum >= 2 and same_blockers:
            break

    after_files = await _snapshot_workspace_files(environment)
    modified_paths = sorted(
        p for p in set(before_files) | set(after_files)
        if before_files.get(p) != after_files.get(p)
    )
    workspace_clean = len(modified_paths) == 0

    (p0_dir / "PROJECT_SPEC.md").write_text(worker_spec)
    (p0_dir / "TEST_SPEC.md").write_text(partner_spec)
    (p0_dir / "CRITIC_REDTEAM.md").write_text(critic_text)

    wall_s = round(time.monotonic() - t_start, 2)
    result = Phase0Result(
        agreed=agreed,
        rounds_used=len(rounds),
        max_rounds=bounded_rounds,
        project_spec=worker_spec,
        test_spec=partner_spec,
        critic_final=critic_text,
        repo_snapshot=repo_snapshot,
        workspace_clean=workspace_clean,
        modified_paths=modified_paths,
        wall_s=wall_s,
        total_in=total_in,
        total_out=total_out,
        total_cache=total_cache,
        rounds=rounds,
    )

    summary_payload = {
        "agreed": result.agreed,
        "rounds_used": result.rounds_used,
        "max_rounds": result.max_rounds,
        "workspace_clean": result.workspace_clean,
        "modified_paths": result.modified_paths,
        "wall_s": result.wall_s,
        "total_in": result.total_in,
        "total_out": result.total_out,
        "total_cache": result.total_cache,
        "rounds": [
            {
                "round_num": r.round_num,
                "agreed": r.agreed,
                "worker": {
                    "turns_used": r.worker_stats.turns_used,
                    "wall_s": r.worker_stats.wall_s,
                    "in": r.worker_stats.total_in,
                    "out": r.worker_stats.total_out,
                    "cache": r.worker_stats.total_cache,
                    "tool_calls": r.worker_stats.tool_calls,
                    "spec_chars": len(r.worker_spec),
                },
                "partner": {
                    "turns_used": r.partner_stats.turns_used,
                    "wall_s": r.partner_stats.wall_s,
                    "in": r.partner_stats.total_in,
                    "out": r.partner_stats.total_out,
                    "cache": r.partner_stats.total_cache,
                    "tool_calls": r.partner_stats.tool_calls,
                    "spec_chars": len(r.partner_spec),
                },
                "critic": {
                    "turns_used": r.critic_stats.turns_used,
                    "wall_s": r.critic_stats.wall_s,
                    "in": r.critic_stats.total_in,
                    "out": r.critic_stats.total_out,
                    "cache": r.critic_stats.total_cache,
                    "verdict_line": (r.critic_text.splitlines()[0] if r.critic_text.splitlines() else ""),
                    "chars": len(r.critic_text),
                },
            }
            for r in result.rounds
        ],
    }
    (p0_dir / "phase0_result.json").write_text(json.dumps(summary_payload, indent=2))
    return result


async def run_stage0_5_spikes(
    *,
    instruction: str,
    phase0_result: Phase0Result,
    environment: Any,
    base_url: str,
    model: str,
    chat_fn: Callable[..., dict[str, Any]],
    logs_dir: Path,
    max_turns: int = 6,
    max_tokens: int = 16384,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
) -> Stage0_5SpikeResult:
    """Execute Stage 0.5: Timeboxed Riskiest-Premise Spikes & Settled-Facts Ledger before Stage 1 coding."""
    p0_dir = logs_dir / "phase0"
    p0_dir.mkdir(parents=True, exist_ok=True)
    try:
        await environment.exec(_places.of(environment).text("mkdir -p /tmp/spikes"), timeout_sec=15)
    except Exception:
        pass

    before_files = await _snapshot_workspace_files(environment)
    spike_msgs: list[dict[str, Any]] = [
        {"role": "system", "content": _places.of(environment).text(STAGE0_5_SPIKE_SYSTEM)},
        {
            "role": "user",
            "content": (
                f"## TASK INSTRUCTION\n{instruction}\n\n"
                f"## AGREED PROJECT_SPEC.md\n{phase0_result.project_spec}\n\n"
                f"## AGREED TEST_SPEC.md\n{phase0_result.test_spec}\n\n"
                f"Run ONLY the upfront pre-implementation spikes/probes listed in `PROJECT_SPEC.md` inside "
                + _places.of(environment).text(f"`/tmp/spikes/` (at most {max(1, max_turns - 1)} bash turns; NEVER edit `/app`, `/task`, or `/workspace`). ")
                + "Then stop calling tools and output `SETTLED_FACTS.md` opening with "
                "`SPIKES_GO`, `SPIKES_PIVOT`, or `SPIKES_INFEASIBLE`."
            ),
        },
    ]
    settled_text, stats = await _run_spec_author_round(
        role_label="stage0_5_spikes",
        doc_name="SETTLED_FACTS.md",
        messages=spike_msgs,
        environment=environment,
        base_url=base_url,
        model=model,
        chat_fn=chat_fn,
        max_turns=max_turns,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        reasoning_budget_tokens=reasoning_budget_tokens,
    )
    after_files = await _snapshot_workspace_files(environment)
    modified_paths = sorted(
        p for p in set(before_files) | set(after_files)
        if before_files.get(p) != after_files.get(p)
    )
    verdict = parse_spike_verdict(settled_text)
    (p0_dir / "SETTLED_FACTS.md").write_text(settled_text)
    (p0_dir / "stage0_5_result.json").write_text(
        json.dumps(
            {
                "verdict": verdict,
                "workspace_clean": len(modified_paths) == 0,
                "modified_paths": modified_paths,
                "turns_used": stats.turns_used,
                "wall_s": stats.wall_s,
                "total_in": stats.total_in,
                "total_out": stats.total_out,
                "total_cache": stats.total_cache,
                "tool_calls": stats.tool_calls,
            },
            indent=2,
        )
    )
    try:
        import base64 as _b64
        b64_sf = _b64.b64encode(settled_text.encode("utf-8")).decode("ascii")
        await environment.exec(f"printf %s {b64_sf} | base64 -d > " + _places.of(environment).text("/tmp/settled_facts.md"), timeout_sec=15)
    except Exception:
        pass
    return Stage0_5SpikeResult(
        verdict=verdict,
        settled_facts=settled_text,
        workspace_clean=len(modified_paths) == 0,
        modified_paths=modified_paths,
        stats=stats,
    )


def format_agreed_contract(res: Phase0Result, spikes: Stage0_5SpikeResult | None = None, facts_at: str = "/tmp/settled_facts.md") -> str:
    """Format Phase 0 (+ Stage 0.5 spikes) outputs for pinning into coding Turn 1 (and surviving 200K relays)."""
    status = "AGREED BY WORKER, PARTNER & CRITIC" if res.agreed else (
        f"UNRESOLVED AFTER {res.rounds_used}/{res.max_rounds} ROUNDS — REVIEW CRITIC BLOCKERS FIRST"
    )
    parts = [
        f"## PHASE 0 CONTRACT ({status} | rounds={res.rounds_used} | wall={res.wall_s:.1f}s)",
        "### AGREED PROJECT_SPEC.md",
        res.project_spec.strip(),
        "### AGREED TEST_SPEC.md",
        res.test_spec.strip(),
    ]
    if not res.agreed and res.critic_final.strip():
        parts.extend(["### REMAINING CRITIC RED-TEAM BLOCKERS", res.critic_final.strip()])
    if spikes is not None and spikes.settled_facts.strip():
        parts.extend(
            [
                f"### STAGE 0.5 VERIFIED SPIKE MEASUREMENTS & SETTLED FACTS ({spikes.verdict} | saved at {facts_at})",
                spikes.settled_facts.strip(),
            ]
        )
    return "\n\n".join(parts)


class Phase0GateAgent(BaseAgent):
    """Standalone Harbor agent that runs ONLY Phase 0 (+ optional Stage 0.5 spikes) and exits."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        base_url: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name or DEFAULT_MODEL, **kwargs)
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL

    @staticmethod
    def name() -> str:
        return "shockwave-phase0-gate"

    def version(self) -> str | None:
        return "0.16.1-phase0"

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
        max_rounds = int(os.environ.get("SHOCKWAVE_PHASE0_MAX_ROUNDS") or "4")
        max_recon = int(os.environ.get("SHOCKWAVE_PHASE0_MAX_RECON") or "5")
        max_revise = int(os.environ.get("SHOCKWAVE_PHASE0_MAX_REVISE") or "3")
        run_spikes = os.environ.get("SHOCKWAVE_PHASE0_RUN_SPIKES", "0").strip().lower() in ("1", "true", "yes")
        res = await run_phase0_spec_gate(
            instruction=instruction,
            environment=environment,
            base_url=self._base_url,
            model=model,
            chat_fn=_u432.stream_chat_unified,
            logs_dir=self.logs_dir,
            max_rounds=max_rounds,
            max_recon_turns=max_recon,
            max_revise_turns=max_revise,
        )
        tot_in, tot_out, tot_cache = res.total_in, res.total_out, res.total_cache
        spike_verdict = None
        if run_spikes:
            sp = await run_stage0_5_spikes(
                instruction=instruction,
                phase0_result=res,
                environment=environment,
                base_url=self._base_url,
                model=model,
                chat_fn=_u432.stream_chat_unified,
                logs_dir=self.logs_dir,
            )
            tot_in += sp.stats.total_in
            tot_out += sp.stats.total_out
            tot_cache += sp.stats.total_cache
            spike_verdict = sp.verdict
        if context is not None:
            context.n_input_tokens = tot_in
            context.n_output_tokens = tot_out
            context.n_cache_tokens = tot_cache
            context.metadata = {
                "phase0_agreed": res.agreed,
                "phase0_rounds": res.rounds_used,
                "phase0_wall_s": res.wall_s,
                "workspace_clean": res.workspace_clean,
                "spike_verdict": spike_verdict,
            }
