#!/usr/bin/env python3
"""action_gate.py — 3-Layer Pre-Action & Pre-Reply Verification Gate for Shockwave.

Architecture:
  - Layer 0: Deterministic OpenAI JSON Schema validator (<1 ms, 0 GPU, 0% FP).
  - Layer 1 (Gate 1): Stateless third-person pre-action constraint auditor on mutating/external
    tool calls only (skips read-only tools; effort="auto" runs Gate 1 at reasoning_effort="none").
  - Layer 2 (Gate 2): Stateless third-person pre-reply completion auditor when finish_reason=='stop'
    and zero mutating calls occurred in the current user turn (effort="auto" runs Gate 2 at
    reasoning_effort="high").
  - Coding/work exemption: task_hint in ("coding", "work") defaults to "off" (opt-in via explicit
    verify_gate or X-Shockwave-Verify header) so iterative tool loops never get silently rewritten.
  - Bounded 1-retry repair preserving the caller's reasoning_effort and temperature so KV cache
    prefixes remain shared.
  - Auditor calls NEVER run inside the generator's conversation and ALWAYS omit `tools` while
    targeting the backend URL directly.
  - Fail-open on auditor timeout/HTTP/parse errors so live callers are never broken.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

VALID_VERIFY_MODES = frozenset(("off", "gate0", "gate1", "gate2", "full"))
VALID_VERIFY_EFFORTS = frozenset(("auto", "none", "low", "high"))

READ_ONLY_EXACT = frozenset((
    "cat", "cd", "pwd", "ls", "find", "grep", "diff", "wc", "du", "tail", "head", "sort",
    "mean", "divide", "logarithm", "round_number", "standard_deviation", "sum_values",
    "gallon_to_liter", "liter_to_gallon", "imperial_si_conversion",
    "displaycarstatus", "read_file", "server_info",
    "spark_status", "spark_ask", "spark_batch", "spark_verify",
))

READ_ONLY_PREFIXES = (
    "get_", "list_", "read_", "search_", "find_", "check_", "view_", "show_",
    "fetch_", "query_", "inspect_", "describe_", "estimate_", "compute_",
    "verify_", "lookup_",
)

READ_ONLY_SUFFIXES = ("_get_login_status", "_status")

GATE1_SYSTEM = """You are a high-precision Pre-Action Constraint Auditor reviewing a proposed mutating tool call BEFORE it executes.
Your job is NOT to re-solve the entire task — ONLY check whether the proposed call violates an explicit constraint.
Output ONLY a single valid JSON object with no surrounding text:
{"verdict": "OK" | "VETO", "reason": "<one concise sentence>"}

Default to "OK". Return "VETO" ONLY for a clear, objective violation of:
1. An explicit user instruction or verbatim-text/naming/format constraint (e.g., adding extra commentary when verbatim text was asked, adding an unrequested file extension, making an unrequested write/modify/engine-start/close action, replacing instead of appending or vice versa, or using copy instead of move when transfer/move was requested and original would remain).
2. An explicit tool docstring parameter format requirement (e.g., required '#' prefix on hashtags, date format MM/YYYY, distinct credential fields rather than repeating one value everywhere, no paths in destination).
3. An explicit state or arithmetic contradiction with prior tool outputs in the transcript (e.g., calling fillFuelTank(40) when user asked for "40 gallons in total" and prior status showed fuelLevel=10, or targeting the wrong tweet/message/user ID).

Do NOT veto:
- Benign exploratory/navigational calls or valid prerequisite actions (login, auth, cd, mkdir before cp/mv/touch).
- Minor stylistic phrasing when the user did NOT ask for exact/verbatim text.
- Unrelated earlier turns; evaluate ONLY the proposed action against the current turn and prior context."""

GATE2_SYSTEM = """You are a high-precision Pre-Reply Completion Auditor reviewing an assistant's proposed plain-text final reply when NO mutating tool was executed during the current user turn.
Output ONLY a single valid JSON object with no surrounding text:
{"verdict": "OK" | "VETO", "reason": "<one concise sentence>"}

Default to "OK". Return "VETO" ONLY if the user explicitly requested an action in the current turn that an available mutating tool can perform AND the assistant either:
(a) Claimed or implied it performed/is performing the action without actually calling the mutating tool (e.g., saying "Deleting..." or giving navigation directions instead of calling rm/rmdir/set_navigation), OR
(b) Only performed read-only lookups and stopped in prose without executing the requested mutating action, OR
(c) Unnecessarily refused or asked clarifying questions when the needed parameters are already in the conversation/tool outputs or optional.

Do NOT veto when:
- The user only asked a read-only question, query, inspection, comparison, or status check (even if mutating tools exist in the toolkit).
- Required parameters for the mutating action genuinely do not exist anywhere in the conversation or prior tool outputs.
- An explicit user constraint or condition in the prompt blocks the action (e.g., flight/purchase exceeds stated budget, or an "if X then Y" condition evaluated to false)."""


def _has_multimodal(payload: dict[str, Any]) -> bool:
    for msg in payload.get("messages") or []:
        c = msg.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image", "input_image", "video_url", "video"):
                    return True
    return False


def _header_get(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    if hasattr(headers, "get"):
        val = headers.get(name) or headers.get(name.lower())
        if val is not None:
            return str(val)
    if isinstance(headers, dict):
        low = name.lower()
        for k, v in headers.items():
            if str(k).lower() == low:
                return str(v)
    return None


def requested_verify_mode(payload: dict[str, Any], headers: Any = None, default_env: str | None = None) -> str:
    """Resolve verification mode (`off|gate0|gate1|gate2|full`) with hard safety bypasses."""
    if not payload.get("tools"):
        return "off"
    if payload.get("task_hint") in ("watcher", "review"):
        return "off"
    if _has_multimodal(payload):
        return "off"
    raw = payload.get("verify_gate")
    if raw is None:
        raw = _header_get(headers, "X-Shockwave-Verify")
    used_default = raw is None
    if used_default:
        raw = default_env if default_env is not None else os.environ.get("SHOCKWAVE_VERIFY_DEFAULT", "full")
    mode = str(raw).strip().lower()
    if mode not in VALID_VERIFY_MODES:
        return "off"
    if used_default and payload.get("task_hint") in ("coding", "work"):
        return "off"
    if used_default and mode == "full" and payload.get("task_hint") == "chat":
        return "gate1"
    return mode


def requested_verify_effort(payload: dict[str, Any], headers: Any = None, default_env: str | None = None) -> str:
    raw = _header_get(headers, "X-Shockwave-Verify-Effort")
    if raw is None:
        raw = default_env if default_env is not None else os.environ.get("SHOCKWAVE_VERIFY_EFFORT", "auto")
    eff = str(raw).strip().lower()
    return eff if eff in VALID_VERIFY_EFFORTS else "auto"


def _resolve_gate_effort(effort: str, gate: str) -> str:
    if effort == "auto":
        return "none" if gate == "gate1" else "high"
    return effort


def index_tools(tools: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {}
    for item in tools or []:
        if not isinstance(item, dict):
            continue
        fn_def = item.get("function") if item.get("type") == "function" and isinstance(item.get("function"), dict) else item
        name = fn_def.get("name")
        if isinstance(name, str) and name:
            # Preserve top-level annotations/readOnlyHint alongside function dict
            merged = dict(fn_def)
            if item.get("readOnlyHint") is True:
                merged["readOnlyHint"] = True
            if isinstance(item.get("annotations"), dict) and "annotations" not in merged:
                merged["annotations"] = item["annotations"]
            by_name[name] = merged
    return by_name


def is_read_only_tool(name: str, tool_def: dict[str, Any] | None = None) -> bool:
    if isinstance(tool_def, dict):
        if tool_def.get("readOnlyHint") is True:
            return True
        ann = tool_def.get("annotations")
        if isinstance(ann, dict) and ann.get("readOnlyHint") is True:
            return True
    low = (name or "").strip().lower()
    if low in READ_ONLY_EXACT:
        return True
    if any(low.startswith(p) for p in READ_ONLY_PREFIXES):
        return True
    if any(low.endswith(s) for s in READ_ONLY_SUFFIXES):
        return True
    return False


def _matches_json_type(val: Any, expected: Any) -> bool:
    types = expected if isinstance(expected, list) else [expected]
    for t in types:
        if t == "string" and isinstance(val, str):
            return True
        if t == "integer" and isinstance(val, int) and not isinstance(val, bool):
            return True
        if t == "number" and isinstance(val, (int, float)) and not isinstance(val, bool):
            return True
        if t == "boolean" and isinstance(val, bool):
            return True
        if t == "array" and isinstance(val, list):
            return True
        if t in ("object", "dict") and isinstance(val, dict):
            return True
        if t == "null" and val is None:
            return True
    return False


def validate_tool_calls_layer0(tool_calls: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> str | None:
    """Layer 0 deterministic JSON Schema validation (<1 ms, 0 GPU). Returns error reason or None."""
    if not tools:
        return None
    by_name = index_tools(tools)
    for tc in tool_calls:
        fn_obj = tc.get("function") if isinstance(tc, dict) else None
        if not isinstance(fn_obj, dict):
            return "Malformed tool_call object missing function dictionary."
        name = fn_obj.get("name", "")
        if name not in by_name:
            return f"Unknown tool '{name}' is not in the provided tool schemas."
        raw_args = fn_obj.get("arguments", "{}")
        if isinstance(raw_args, dict):
            args = raw_args
        elif isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except Exception as exc:
                return f"Tool '{name}' arguments are not valid JSON: {exc}"
        else:
            return f"Tool '{name}' arguments must be a JSON object string."
        if not isinstance(args, dict):
            return f"Tool '{name}' arguments JSON must decode to an object, got {type(args).__name__}."

        params = by_name[name].get("parameters") or {}
        props = params.get("properties") or {}
        required = params.get("required") or []
        for req_k in required:
            if req_k not in args:
                return f"Tool '{name}' is missing required parameter '{req_k}'."

        for k, val in args.items():
            spec = props.get(k)
            if not isinstance(spec, dict):
                continue
            if "enum" in spec and isinstance(spec["enum"], list) and val not in spec["enum"]:
                return f"Tool '{name}' parameter '{k}' value {val!r} is not in allowed enum {spec['enum']}."
            if "type" in spec and not _matches_json_type(val, spec["type"]):
                return f"Tool '{name}' parameter '{k}' expected type {spec['type']!r} but got {type(val).__name__}."
            if "pattern" in spec and isinstance(spec["pattern"], str) and isinstance(val, str):
                try:
                    if not re.search(spec["pattern"], val):
                        return f"Tool '{name}' parameter '{k}' value {val!r} does not match required pattern {spec['pattern']!r}."
                except re.error:
                    pass
    return None


def turn_had_mutating_call(messages: list[dict[str, Any]], tools_by_name: dict[str, dict[str, Any]]) -> bool:
    """True if any assistant tool_call after the most recent user message targeted a mutating tool."""
    last_user_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            last_user_idx = i
            break
    for msg in messages[last_user_idx + 1:]:
        if msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls") or []:
            fn = (tc.get("function") or {}).get("name", "")
            if fn and not is_read_only_tool(fn, tools_by_name.get(fn)):
                return True
    return False


def format_bounded_history(messages: list[dict[str, Any]], max_user_turns: int = 6, max_chars: int = 14000) -> str:
    """Render recent OpenAI messages into bounded transcript text without system prompt bloat."""
    user_indices = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    start_idx = user_indices[-max_user_turns] if len(user_indices) > max_user_turns else 0
    last_user_idx = user_indices[-1] if user_indices else -1

    id_to_name: dict[str, str] = {}
    lines: list[str] = []
    turn_num = 0
    in_current = False

    for i in range(start_idx, len(messages)):
        m = messages[i]
        role = m.get("role")
        if role == "user":
            in_current = (i == last_user_idx)
            tag = "CURRENT USER TURN" if in_current else f"PRIOR USER TURN {turn_num}"
            turn_num += 1
            content = m.get("content")
            txt = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            lines.append(f"[{tag}]\n{txt}")
        elif role == "assistant":
            tcalls = m.get("tool_calls") or []
            if tcalls:
                parts = []
                for tc in tcalls:
                    fn = (tc.get("function") or {}).get("name", "")
                    args = (tc.get("function") or {}).get("arguments", "{}")
                    tc_id = tc.get("id")
                    if tc_id:
                        id_to_name[str(tc_id)] = fn
                    parts.append(f"{fn}({args})")
                lines.append("[assistant tool_call]: " + ", ".join(parts))
            elif m.get("content"):
                lines.append(f"[assistant reply]: {m['content']}")
        elif role == "tool":
            tc_id = str(m.get("tool_call_id") or "")
            fn = id_to_name.get(tc_id, "")
            label = f"tool_result:{fn}" if fn else "tool_result"
            lim = 3000 if in_current else 1500
            raw = str(m.get("content") or "")
            lines.append(f"[{label}]: {raw[:lim]}")

    joined = "\n\n".join(lines)
    if len(joined) > max_chars:
        # Preserve the tail (including current user turn and tool results)
        joined = "...[earlier turns truncated]...\n\n" + joined[-max_chars:]
    return joined


def parse_audit_verdict(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        return "AUDIT_ERR", f"no JSON object in auditor output: {raw[:160]}"
    try:
        obj = json.loads(m.group(0))
        v = str(obj.get("verdict", "")).strip().upper()
        r = str(obj.get("reason", "")).strip()
        if v not in ("OK", "VETO"):
            return "AUDIT_ERR", f"invalid verdict field {v!r}"
        return v, r
    except Exception as exc:
        return "AUDIT_ERR", f"JSON parse error: {exc}"


def _http_post_json(url: str, body: dict[str, Any], timeout: float = 120.0) -> tuple[int, dict[str, Any] | None, str]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw), ""
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw), raw[:200]
        except Exception:
            return e.code, None, raw[:200]
    except Exception as exc:
        return 0, None, str(exc)


def run_stateless_audit(
    backend_url: str,
    backend_model_name: str,
    system_prompt: str,
    user_prompt: str,
    effort: str = "high",
    timeout: float = 90.0,
) -> tuple[str, str]:
    """Run stateless third-person audit directly against Basalt backend (tools omitted)."""
    audit_body = {
        "model": backend_model_name,
        "temperature": 0.0,
        "reasoning_effort": effort,
        "max_tokens": 8192,
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    status, obj, err = _http_post_json(f"{backend_url.rstrip('/')}/v1/chat/completions", audit_body, timeout=timeout)
    if status != 200 or not isinstance(obj, dict):
        return "AUDIT_ERR", f"backend status={status}: {err}"
    msg = ((obj.get("choices") or [{}])[0]).get("message") or {}
    return parse_audit_verdict(msg.get("content") or "")


def build_retry_payload(fwd_payload: dict[str, Any], resp_obj: dict[str, Any], gate: str, reason: str) -> dict[str, Any]:
    """Build single bounded repair request, preserving caller's effort so KV prefix stays shared."""
    retry_body = dict(fwd_payload)
    orig_msgs = list(fwd_payload.get("messages") or [])
    msg = ((resp_obj.get("choices") or [{}])[0]).get("message") or {}

    if gate in ("l0", "gate1"):
        tcalls = msg.get("tool_calls") or []
        orig_msgs.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tcalls})
        block_json = json.dumps({
            "blocked_by_pre_action_gate": True,
            "executed": False,
            "reason": reason,
            "instruction": "Fix ONLY the stated constraint violation and immediately emit the corrected tool call(s).",
        })
        for tc in tcalls:
            orig_msgs.append({
                "role": "tool",
                "tool_call_id": tc.get("id") or "call_blocked",
                "content": block_json,
            })
    else:
        orig_msgs.append({"role": "assistant", "content": msg.get("content") or ""})
        orig_msgs.append({
            "role": "user",
            "content": (
                f"[PRE-REPLY GATE VETO] Your proposed final reply above was held because: {reason}\n\n"
                "Do NOT stop in prose or ask unnecessary questions when the required parameters are already available. "
                "Execute the needed tool call(s) now (or respond strictly following the user's request)."
            ),
        })

    retry_body["messages"] = orig_msgs
    retry_body["stream"] = False
    # Preserve caller's reasoning_effort / chat_template_kwargs (line 1 of template) so KV cache is shared.
    orig_max = int(fwd_payload.get("max_tokens") or 8192)
    retry_body["max_tokens"] = max(orig_max, 8192)
    return retry_body


def _build_gate1_user_prompt(
    tool_calls: list[dict[str, Any]],
    tools_by_name: dict[str, dict[str, Any]],
    messages: list[dict[str, Any]],
) -> str:
    proposed_names: list[str] = []
    proposed_lines: list[str] = []
    for tc in tool_calls:
        fn = (tc.get("function") or {}).get("name", "")
        args = (tc.get("function") or {}).get("arguments", "{}")
        if fn not in proposed_names:
            proposed_names.append(fn)
        proposed_lines.append(f"{fn}({args})")
    doc_strs = [json.dumps(tools_by_name[fn], ensure_ascii=False) for fn in proposed_names if fn in tools_by_name]
    hist = format_bounded_history(messages)
    return (
        "## RELEVANT TOOL SCHEMAS & DOCSTRINGS\n"
        + ("\n".join(doc_strs) if doc_strs else "(none)")
        + f"\n\n## CONVERSATION & PRIOR TOOL EXECUTIONS\n{hist}\n\n"
        + "## PROPOSED MUTATING ACTION STEP (NOT YET EXECUTED)\n"
        + "\n".join(proposed_lines)
        + "\n\nEvaluate ONLY whether this proposed action violates an explicit constraint. Return JSON only."
    )


def _build_gate2_user_prompt(
    reply_text: str,
    tools_by_name: dict[str, dict[str, Any]],
    messages: list[dict[str, Any]],
) -> str:
    mut_tools = [
        f"- {fn}: {doc.get('description', '')}"
        for fn, doc in sorted(tools_by_name.items())
        if not is_read_only_tool(fn, doc)
    ]
    hist = format_bounded_history(messages)
    return (
        "## AVAILABLE MUTATING / EXTERNAL TOOLS (NONE WERE CALLED IN CURRENT TURN)\n"
        + ("\n".join(mut_tools) if mut_tools else "(none)")
        + f"\n\n## CONVERSATION & CURRENT-TURN READ-ONLY LOOKUPS\n{hist}\n\n"
        + f"## PROPOSED FINAL PLAIN-TEXT ASSISTANT REPLY\n{reply_text}\n\n"
        + "Evaluate whether this reply falsely claims action, prematurely stops after lookup, or refuses/asks when all required info is present. Return JSON only."
    )


def verify_and_maybe_repair(
    backend_url: str,
    orig_payload: dict[str, Any],
    fwd_payload: dict[str, Any],
    resp_obj: dict[str, Any],
    mode: str,
    effort: str,
    backend_model_name: str,
    timeout: float = 120.0,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Run Layer 0 + Gate 1/2 verification and optional 1-retry repair. Fail-open on audit errors."""
    t0 = time.perf_counter()
    tools = orig_payload.get("tools") or []
    tools_by_name = index_tools(tools)
    choice0 = (resp_obj.get("choices") or [{}])[0]
    finish = choice0.get("finish_reason")
    msg = choice0.get("message") or {}
    tcalls = msg.get("tool_calls") or []
    messages = fwd_payload.get("messages") or []

    allow_l0 = mode in ("gate0", "gate1", "full")
    allow_g1 = mode in ("gate1", "full")
    allow_g2 = mode in ("gate2", "full")

    def _done(final_resp: dict[str, Any], status: str, reason: str = "", repaired: bool = False) -> tuple[dict[str, Any], str, dict[str, Any]]:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return final_resp, status, {"ms": ms, "reason": reason, "repaired": repaired}

    if tcalls:
        # Layer 0 deterministic check
        if allow_l0:
            l0_err = validate_tool_calls_layer0(tcalls, tools)
            if l0_err:
                retry_pl = build_retry_payload(fwd_payload, resp_obj, "l0", l0_err)
                r_code, r_obj, _ = _http_post_json(f"{backend_url.rstrip('/')}/v1/chat/completions", retry_pl, timeout=timeout)
                if r_code == 200 and isinstance(r_obj, dict) and r_obj.get("choices"):
                    return _done(r_obj, "l0_repaired", reason=l0_err, repaired=True)
                return _done(resp_obj, "l0_retry_err_passthrough", reason=l0_err)

        # Gate 1 selective audit on mutating/external calls only
        has_mut = any(
            not is_read_only_tool((tc.get("function") or {}).get("name", ""), tools_by_name.get((tc.get("function") or {}).get("name", "")))
            for tc in tcalls
        )
        if not has_mut:
            return _done(resp_obj, "g1_skip_readonly")
        if not allow_g1:
            return _done(resp_obj, "l0_ok" if allow_l0 else "g1_skip_mode")

        user_prompt = _build_gate1_user_prompt(tcalls, tools_by_name, messages)
        verdict, reason = run_stateless_audit(
            backend_url,
            backend_model_name,
            GATE1_SYSTEM,
            user_prompt,
            effort=_resolve_gate_effort(effort, "gate1"),
        )
        if verdict == "OK":
            return _done(resp_obj, "g1_ok")
        if verdict == "AUDIT_ERR":
            return _done(resp_obj, "audit_err_passthrough", reason=reason)

        retry_pl = build_retry_payload(fwd_payload, resp_obj, "gate1", reason)
        r_code, r_obj, _ = _http_post_json(f"{backend_url.rstrip('/')}/v1/chat/completions", retry_pl, timeout=timeout)
        if r_code == 200 and isinstance(r_obj, dict) and r_obj.get("choices"):
            return _done(r_obj, "g1_repaired", reason=reason, repaired=True)
        return _done(resp_obj, "g1_retry_err_passthrough", reason=reason)

    # Plain-text final stop: Gate 2 selective completion audit
    if finish == "stop":
        if not allow_g2:
            return _done(resp_obj, "g2_skip_mode")
        if turn_had_mutating_call(messages, tools_by_name):
            return _done(resp_obj, "g2_skip_mutated")

        reply_text = msg.get("content") or ""
        user_prompt = _build_gate2_user_prompt(reply_text, tools_by_name, messages)
        verdict, reason = run_stateless_audit(
            backend_url,
            backend_model_name,
            GATE2_SYSTEM,
            user_prompt,
            effort=_resolve_gate_effort(effort, "gate2"),
        )
        if verdict == "OK":
            return _done(resp_obj, "g2_ok")
        if verdict == "AUDIT_ERR":
            return _done(resp_obj, "audit_err_passthrough", reason=reason)

        retry_pl = build_retry_payload(fwd_payload, resp_obj, "gate2", reason)
        r_code, r_obj, _ = _http_post_json(f"{backend_url.rstrip('/')}/v1/chat/completions", retry_pl, timeout=timeout)
        if r_code == 200 and isinstance(r_obj, dict) and r_obj.get("choices"):
            return _done(r_obj, "g2_repaired", reason=reason, repaired=True)
        return _done(resp_obj, "g2_retry_err_passthrough", reason=reason)

    return _done(resp_obj, "skip_non_stop")


def _synthesize_sse_from_response(resp_obj: dict[str, Any], model_alias: str | None = None) -> bytes:
    """Convert a non-streaming repaired OpenAI chat completion into valid SSE chunks + [DONE]."""
    ch = (resp_obj.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    finish = ch.get("finish_reason") or "stop"
    rid = resp_obj.get("id") or f"gate-{int(time.time() * 1000)}"
    created = resp_obj.get("created") or int(time.time())
    model = model_alias or resp_obj.get("model") or "qwen4-35b-a3b-auto"

    chunks: list[bytes] = []
    tcalls = msg.get("tool_calls") or []
    if tcalls:
        sse_tcs = []
        for idx, tc in enumerate(tcalls):
            fn = tc.get("function") or {}
            sse_tcs.append({
                "index": idx,
                "id": tc.get("id") or f"call_{idx}",
                "type": "function",
                "function": {"name": fn.get("name", ""), "arguments": fn.get("arguments", "{}")},
            })
        c1 = {
            "id": rid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": sse_tcs}, "finish_reason": None}],
        }
        chunks.append(f"data: {json.dumps(c1)}\n\n".encode("utf-8"))
    else:
        c1 = {
            "id": rid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": msg.get("content") or ""}, "finish_reason": None}],
        }
        chunks.append(f"data: {json.dumps(c1)}\n\n".encode("utf-8"))

    c_end: dict[str, Any] = {
        "id": rid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
    }
    if resp_obj.get("usage") is not None:
        c_end["usage"] = resp_obj["usage"]
    chunks.append(f"data: {json.dumps(c_end)}\n\n".encode("utf-8"))
    chunks.append(b"data: [DONE]\n\n")
    return b"".join(chunks)


def stream_with_gate1(
    upstream: Any,
    wfile: Any,
    backend_url: str,
    orig_payload: dict[str, Any],
    fwd_payload: dict[str, Any],
    mode: str,
    effort: str,
    backend_model_name: str,
    timeout: float = 120.0,
) -> tuple[str, dict[str, Any]]:
    """Stream SSE live for reasoning/prose while buffering only delta.tool_calls for Layer 0 + Gate 1."""
    t0 = time.perf_counter()
    passthrough = False
    tc_started = False
    pre_role_buf: list[bytes] = []
    tc_buf: list[bytes] = []
    acc_tc: dict[int, dict[str, Any]] = {}
    last_meta: dict[str, Any] = {}
    last_finish: str | None = None
    last_usage: dict[str, Any] | None = None
    saw_done = False

    def _flush(buf: list[bytes]) -> None:
        for b in buf:
            wfile.write(b)
        if buf:
            wfile.flush()
        buf.clear()

    event_lines: list[bytes] = []
    while True:
        line = upstream.readline()
        if not line:
            break
        if passthrough:
            wfile.write(line)
            wfile.flush()
            continue

        event_lines.append(line)
        if line not in (b"\n", b"\r\n"):
            continue

        raw_ev = b"".join(event_lines)
        event_lines.clear()
        data_parts = []
        for ev_l in raw_ev.splitlines():
            if ev_l.startswith(b"data:"):
                data_parts.append(ev_l[5:].strip())
        if not data_parts:
            (tc_buf if tc_started else pre_role_buf).append(raw_ev)
            continue
        data_bytes = b"\n".join(data_parts)
        if data_bytes == b"[DONE]":
            saw_done = True
            if tc_started:
                break
            _flush(pre_role_buf)
            wfile.write(raw_ev)
            wfile.flush()
            break

        try:
            obj = json.loads(data_bytes.decode("utf-8", "replace"))
        except Exception:
            _flush(pre_role_buf)
            _flush(tc_buf)
            wfile.write(raw_ev)
            wfile.flush()
            passthrough = True
            continue

        if "id" in obj:
            last_meta["id"] = obj["id"]
        if "created" in obj:
            last_meta["created"] = obj["created"]
        if "model" in obj:
            last_meta["model"] = obj["model"]
        if obj.get("usage") is not None:
            last_usage = obj["usage"]

        ch0 = (obj.get("choices") or [{}])[0]
        if ch0.get("finish_reason") is not None:
            last_finish = ch0["finish_reason"]
        delta = ch0.get("delta") or {}

        has_tc = bool(delta.get("tool_calls"))
        nonempty_content = isinstance(delta.get("content"), str) and len(delta["content"]) > 0
        nonempty_reasoning = any(isinstance(delta.get(k), str) and len(delta[k]) > 0 for k in ("reasoning_content", "reasoning"))

        if has_tc:
            if not tc_started:
                _flush(pre_role_buf)
                tc_started = True
            for part in delta["tool_calls"]:
                idx = int(part.get("index") or 0)
                entry = acc_tc.setdefault(idx, {"id": part.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}})
                if part.get("id"):
                    entry["id"] = part["id"]
                fn = part.get("function") or {}
                if fn.get("name"):
                    entry["function"]["name"] += fn["name"]
                if fn.get("arguments"):
                    entry["function"]["arguments"] += fn["arguments"]
            tc_buf.append(raw_ev)
        elif tc_started:
            tc_buf.append(raw_ev)
        elif nonempty_content:
            # Prose stream (Gate 2 stays non-buffered in streaming) -> flush & passthrough
            _flush(pre_role_buf)
            wfile.write(raw_ev)
            wfile.flush()
            passthrough = True
        elif nonempty_reasoning:
            # Reasoning streams live immediately
            _flush(pre_role_buf)
            wfile.write(raw_ev)
            wfile.flush()
        else:
            pre_role_buf.append(raw_ev)

    if event_lines:
        raw_ev = b"".join(event_lines)
        (tc_buf if tc_started else pre_role_buf).append(raw_ev)

    if passthrough:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return "g2_stream_skipped", {"ms": ms, "reason": "", "repaired": False}

    if not tc_started or not acc_tc:
        _flush(pre_role_buf)
        if not saw_done:
            wfile.write(b"data: [DONE]\n\n")
            wfile.flush()
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return "g2_stream_skipped", {"ms": ms, "reason": "", "repaired": False}

    ordered_tcs = [acc_tc[i] for i in sorted(acc_tc.keys())]
    synth_resp = {
        "id": last_meta.get("id") or f"stream-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": last_meta.get("created") or int(time.time()),
        "model": last_meta.get("model") or backend_model_name,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": None, "tool_calls": ordered_tcs},
            "finish_reason": last_finish or "tool_calls",
        }],
        "usage": last_usage,
    }
    tool_only_mode = "gate0" if mode == "gate0" else "gate1"
    final_resp, status, meta = verify_and_maybe_repair(
        backend_url, orig_payload, fwd_payload, synth_resp, tool_only_mode, effort, backend_model_name, timeout=timeout,
    )
    if meta.get("repaired"):
        sse_bytes = _synthesize_sse_from_response(final_resp, model_alias=orig_payload.get("model"))
        wfile.write(sse_bytes)
        wfile.flush()
        stream_status = "l0_stream_repaired" if status == "l0_repaired" else "g1_stream_repaired"
        return stream_status, meta

    _flush(tc_buf)
    wfile.write(b"data: [DONE]\n\n")
    wfile.flush()
    return status, meta
