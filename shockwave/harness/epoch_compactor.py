#!/usr/bin/env python3
"""Shockwave Relay-Notebook Epoch Compactor (SPEC v0.2).

Pure Python stdlib, deterministic, zero external dependencies, never mutates caller messages.

Sweet-spot ruling (Ted 2026-12-18 14:54 EST):
  - ~500K tokens is the sweet spot for Qwen4-35B-A3B-MXFP8 (--kv fp16, ~22 KB/tok,
    49 GiB free RAM on Spark); significant swapping starts much beyond 500K.
  - Default trigger_tokens = 450_000 (zero compactions on normal tasks; rare 1-2
    clean relays on marathon tasks).

How a relay seam works (mirroring our own /relay workflow):
  1. Below trigger_tokens (and force_seam=False): zero mutation -> 99.8%+ Basalt KV hits.
  2. At a seam: caller asks the model (1 no-tools turn, using RELAY_NOTEBOOK_PROMPT)
     to write its own compact Relay Notebook while full context + reasoning is still
     live in KV cache, saves it to /tmp/shockwave_notebook.md, then calls
     apply_relay_compaction(messages, notebook_text, ...).
  3. apply_relay_compaction resets messages cleanly to:
       [system, first_user_task, relay_handoff_with_notebook, ...last_3_verbatim_exchanges]
     collapsing 450K+ tokens down to ~6K-15K tokens with zero orphaned tool_call_ids.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any


RELAY_NOTEBOOK_PROMPT = (
    "[CONTEXT RELAY — DO NOT CALL TOOLS]\n"
    "Your context is approaching the relay threshold for this engine. "
    "Before we relay cleanly into a fresh context window (preserving your task instructions "
    "and your last 3 exchanges verbatim), write concise, high-signal Relay Notes for your "
    "next self so zero verified knowledge is lost. Include exactly these 4 short sections:\n"
    "1. **Verified Facts & Workspace Files on Disk** (exact file paths, working scripts, verified invariants)\n"
    "2. **Current Best & Exact Metrics** (what passes right now, exact numbers/errors)\n"
    "3. **Ruled Out & Why** (approaches/bugs already tried and why they failed — so you never repeat them)\n"
    "4. **Immediate Next Step** (the exact next concrete action to take after relay)\n"
    "Be concrete, use exact paths and numbers, and keep it under 1,200 words."
)


@dataclass(frozen=True)
class RelayCompactionConfig:
    trigger_tokens: int = 450_000
    keep_recent_exchanges: int = 3
    keep_last_reasoning: bool = False
    max_notebook_chars: int = 12_000
    max_kept_tool_chars: int = 24_000
    chars_per_token: float = 3.8


@dataclass(frozen=True)
class CompactionReport:
    triggered: bool
    reason: str                    # "none" | "token_seam" | "forced_seam"
    epoch: int
    prompt_tokens_before: int
    est_tokens_before: int
    est_tokens_after: int
    messages_before: int
    messages_after: int
    exchanges_kept: int
    notebook_chars: int


def _message_chars(msg: dict[str, Any]) -> int:
    total = 0
    c = msg.get("content")
    if isinstance(c, str):
        total += len(c)
    elif isinstance(c, list):
        for part in c:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    total += len(str(part.get("text") or ""))
                elif part.get("type") == "image_url":
                    total += 2_048
    rc = msg.get("reasoning_content")
    if isinstance(rc, str):
        total += len(rc)
    tcs = msg.get("tool_calls")
    if tcs:
        total += len(json.dumps(tcs, separators=(",", ":")))
    return total


def estimate_tokens(messages: list[dict[str, Any]], chars_per_token: float = 3.8) -> int:
    total_chars = sum(_message_chars(m) for m in messages)
    return int(round(total_chars / max(1.0, chars_per_token)))


def should_relay(
    last_prompt_tokens: int,
    *,
    force_seam: bool = False,
    config: RelayCompactionConfig = RelayCompactionConfig(),
) -> bool:
    return bool(force_seam or last_prompt_tokens >= config.trigger_tokens)


def _split_exchanges(tail_messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group messages after [system, first_user] into atomic exchanges.

    Each exchange starts at an `assistant` message and includes all immediately
    following `tool` messages (preserving 1:1 tool_call_id pairing). Standalone
    interleaved `user` nudges attach to the start of the next assistant exchange
    or form their own trailing group if no assistant follows.
    """
    exchanges: list[list[dict[str, Any]]] = []
    pending_users: list[dict[str, Any]] = []
    i = 0
    n = len(tail_messages)
    while i < n:
        msg = tail_messages[i]
        role = msg.get("role")
        if role == "assistant":
            grp = pending_users + [msg]
            pending_users = []
            i += 1
            while i < n and tail_messages[i].get("role") == "tool":
                grp.append(tail_messages[i])
                i += 1
            exchanges.append(grp)
        elif role == "user":
            pending_users.append(msg)
            i += 1
        else:
            # Orphaned tool message (defensive): attach to previous exchange if any
            if exchanges:
                exchanges[-1].append(msg)
            i += 1
    if pending_users:
        exchanges.append(pending_users)
    return exchanges


def apply_relay_compaction(
    messages: list[dict[str, Any]],
    notebook_text: str,
    *,
    last_prompt_tokens: int,
    epoch: int = 0,
    reason: str = "token_seam",
    notebook_path: str = "/tmp/shockwave_notebook.md",
    pinned_ledger: str = "",
    kept_notebook: str = "",
    config: RelayCompactionConfig = RelayCompactionConfig(),
) -> tuple[list[dict[str, Any]], CompactionReport]:
    """Reset `messages` cleanly to [system, first_user, relay_handoff, ...last_K_exchanges].

    Never mutates `messages` in place. `pinned_ledger` (if provided) carries forward
    verified Stage 0.5 / partner settled facts verbatim across every relay seam.
    `kept_notebook` is the coder's notebook (notebook.py), word for word and never shortened.
    """
    est_before = estimate_tokens(messages, config.chars_per_token)
    new_epoch = epoch + 1

    # Preserve system prompt (if present) and initial user task prompt verbatim
    header: list[dict[str, Any]] = []
    body_start = 0
    if messages and messages[0].get("role") == "system":
        header.append(copy.deepcopy(messages[0]))
        body_start = 1
    if body_start < len(messages) and messages[body_start].get("role") == "user":
        header.append(copy.deepcopy(messages[body_start]))
        body_start += 1

    nb_clean = (notebook_text or "").strip()
    if not nb_clean:
        nb_clean = "(No notebook text was produced at relay; rely on workspace files on disk and the last exchanges below.)"
    if len(nb_clean) > config.max_notebook_chars:
        nb_clean = nb_clean[: config.max_notebook_chars].rstrip() + "\n...[notebook truncated to cap]"

    ledger_block = ""
    ledger_clean = (pinned_ledger or "").strip()
    if ledger_clean:
        if len(ledger_clean) > 8_000:
            ledger_clean = ledger_clean[:8_000].rstrip() + "\n...[settled facts ledger truncated]"
        ledger_block = (
            "\n\n### PINNED SETTLED FACTS & SPIKE RESULTS (DO NOT RE-RUN SETTLED PROBES)\n"
            f"{ledger_clean}"
        )

    handoff_msg = {
        "role": "user",
        "content": (
            f"[RELAY HANDOFF — Epoch {new_epoch} | Prior context {last_prompt_tokens:,} tokens compacted]\n"
            f"Your Relay Notes (also saved at `{notebook_path}`) carry forward your verified state. "
            f"Your last {config.keep_recent_exchanges} exchanges follow verbatim. Continue directly from "
            f"your Immediate Next Step — do not re-do already-verified work.\n\n"
            f"{nb_clean}"
            + (f"\n\n### YOUR NOTEBOOK, WORD FOR WORD (tool `notebook`)\n{kept_notebook}" if kept_notebook else "")
            + ledger_block
        ),
    }

    exchanges = _split_exchanges(messages[body_start:])
    # Keep only the last K exchanges that contain an assistant turn (drop trailing bare user if empty)
    kept = copy.deepcopy(exchanges[-config.keep_recent_exchanges:]) if config.keep_recent_exchanges > 0 else []

    # Strip carried-over reasoning_content and cap giant tool outputs carried across the relay seam
    # (prevents back-to-back relay storms like t=242..244 while leaving live-turn outputs untouched).
    for ex_idx, ex in enumerate(kept):
        is_very_last = ex_idx == len(kept) - 1
        for m in ex:
            if m.get("role") == "assistant" and "reasoning_content" in m:
                if not (config.keep_last_reasoning and is_very_last):
                    del m["reasoning_content"]
            elif (
                m.get("role") == "tool"
                and config.max_kept_tool_chars > 0
                and isinstance(m.get("content"), str)
                and len(m["content"]) > config.max_kept_tool_chars
            ):
                raw = m["content"]
                half = max(512, config.max_kept_tool_chars // 2)
                dropped = len(raw) - (2 * half)
                m["content"] = (
                    raw[:half]
                    + f"\n\n[... {dropped:,} chars omitted across relay boundary; full output was seen before relay ...]\n\n"
                    + raw[-half:]
                )

    out: list[dict[str, Any]] = header + [handoff_msg]
    for ex in kept:
        out.extend(ex)

    est_after = estimate_tokens(out, config.chars_per_token)
    return out, CompactionReport(
        triggered=True,
        reason=reason,
        epoch=new_epoch,
        prompt_tokens_before=last_prompt_tokens,
        est_tokens_before=est_before,
        est_tokens_after=est_after,
        messages_before=len(messages),
        messages_after=len(out),
        exchanges_kept=len(kept),
        notebook_chars=len(nb_clean),
    )
