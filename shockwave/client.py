#!/usr/bin/env python3
"""client.py — Pure-stdlib HTTP/SSE client & parallel Tensor-Core batch dispatcher for Hibana (:8001).

Contracts:
  1. Direct local LAN/Tailscale connection to DGX Spark Hibana (`SPARK_HIBANA_URL`, default
     `http://127.0.0.1:8001`) — NEVER sends `Authorization` headers or routes to metered cloud APIs.
  2. Always streams via SSE (`stream: true`) so tokens flow continuously every ~20 ms, avoiding the
     household ~14 s idle-open HTTP response cutoff (shared/SPARK_CHAT_SPEC.md §3) even on long T=2
     `<think>` verification runs, while measuring exact client TTFT and decode tok/s.
  3. Separates inline `<think>...</think>` and delta `reasoning_content` cleanly from visible `content`.
  4. `run_batch()` dispatches up to `max_concurrency` (default 6, matching `HIBANA_MAX_BATCH=6`) requests
     simultaneously with identical leading `(shared_system, shared_context)` prefix messages so Hibana's
     `RadixCache` + `StatePool` share prefix pages and `GB10` Tensor Cores verify `B = 2..6` jobs in one sweep.

CONTENT-JUDGMENT-REVIEWED: deterministic HTTP/SSE transport, JSON serialization, and `<think>` tag delimiter parsing only.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any


DEFAULT_HIBANA_URL = os.environ.get("SHOCKWAVE_URL", "http://127.0.0.1:8001")
_ENGINE_CACHE_TTL_S = 30.0
_engine_cache: dict[str, tuple[float, str]] = {}

VALID_TASK_HINTS: tuple[str, ...] = ("chat", "coding", "review", "work", "watcher")
AUTO_MODELS: dict[str, str] = {
    "qwen4": "qwen4-35b-a3b-auto",
    "hibana": "flashnext-auto",
}


_DEFAULT_GROUP = object()


def clear_engine_cache() -> None:
    _engine_cache.clear()


def get_base_url(base_url: str | None = None) -> str:
    raw = (
        base_url
        if (base_url and base_url.strip())
        else (os.environ.get("SPARK_SHOCKWAVE_URL") or os.environ.get("SPARK_HIBANA_URL") or "")
    )
    url = raw.strip() or DEFAULT_HIBANA_URL
    return url.rstrip("/")


def _infer_engine_from_models(model_ids: list[str]) -> str:
    for mid in model_ids:
        low = mid.lower()
        if low.startswith("qwen4-") or "qwen4" in low:
            return "qwen4"
    return "hibana"


def detect_engine(
    base_url: str | None = None,
    *,
    timeout: float = 2.0,
    force_refresh: bool = False,
) -> str:
    """Detect whether the target Spark-Shockwave endpoint serves Qwen4 (Basalt) or Hibana (Flash-Next)."""
    env_eng = (os.environ.get("SPARK_SHOCKWAVE_ENGINE") or "").strip().lower()
    if env_eng in ("qwen4", "hibana"):
        return env_eng
    base = get_base_url(base_url)
    now = time.monotonic()
    if not force_refresh and base in _engine_cache:
        ts, eng = _engine_cache[base]
        if (now - ts) < _ENGINE_CACHE_TTL_S:
            return eng
    ok_m, models_data, _ = _http_get_json(f"{base}/v1/models", timeout=timeout)
    if ok_m and isinstance(models_data, dict) and isinstance(models_data.get("data"), list):
        model_ids = [str(m.get("id", "")) for m in models_data["data"] if m.get("id")]
        eng = _infer_engine_from_models(model_ids)
        _engine_cache[base] = (now, eng)
        return eng
    return "hibana"


def normalize_task_hint(task_hint: str | None = None) -> str | None:
    if task_hint is None:
        return None
    norm = task_hint.strip().lower()
    if not norm:
        return None
    if norm not in VALID_TASK_HINTS:
        raise ValueError(f"Unknown task_hint {task_hint!r}; expected one of {VALID_TASK_HINTS}")
    return norm


def resolve_auto_model(engine: str = "hibana") -> str:
    return AUTO_MODELS["qwen4" if engine == "qwen4" else "hibana"]


def split_inline_think(raw_text: str) -> tuple[str, str]:
    """Split a leading `<think>...</think>` (or prompt-opened `...</think>`) block out of visible content.

    Only splits well-formed leading reasoning blocks (or a leading `<think>` cut off by max_tokens).
    Never swallows literal `<think>` mentions appearing inside visible prose/code after `</think>` or
    mid-sentence without a matching `</think>`.
    Returns `(visible_content, extracted_thinking)`.
    """
    stripped = raw_text.lstrip()
    first_open = raw_text.find("<think>")
    first_close = raw_text.find("</think>")

    # Case 1: Prompt template opened `<think>` in the prompt and completion closes it with `</think>`.
    if first_close != -1 and (first_open == -1 or first_close < first_open):
        think_part = raw_text[:first_close].strip()
        vis_part = raw_text[first_close + len("</think>"):].lstrip("\n")
        return vis_part, think_part

    # Case 2: Completion starts with `<think>` (possibly preceded by whitespace).
    if stripped.startswith("<think>"):
        t_start = first_open + len("<think>")
        end = raw_text.find("</think>", t_start)
        if end == -1:
            # Cut off mid-thought by max_tokens
            return "", raw_text[t_start:].strip()
        think_part = raw_text[t_start:end].strip()
        vis_part = raw_text[end + len("</think>"):].lstrip("\n")
        return vis_part, think_part

    # Case 3: No leading reasoning block — preserve visible text (including literal `<think>` mentions).
    return raw_text, ""


_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"
_THINK_OPEN_ESC = "\u2039think\u203a"   # ‹think›
_THINK_CLOSE_ESC = "\u2039/think\u203a" # ‹/think›


def escape_input_think_tags(text: str) -> tuple[str, bool]:
    """Escape literal `<think>`/`</think>` in outbound user/system text (prevents premature tag splitting).

    Qwen's tokenizer treats `<think>`/`</think>` as special control tokens; sending repo files or
    docs containing them raw can silently truncate or corrupt generation. Returns `(escaped, changed)`
    without mutating caller data.
    """
    if _THINK_OPEN not in text and _THINK_CLOSE not in text:
        return text, False
    out = text.replace(_THINK_OPEN, _THINK_OPEN_ESC).replace(_THINK_CLOSE, _THINK_CLOSE_ESC)
    return out, True


def unescape_output_think_tags(text: str) -> str:
    """Restore `‹think›`/`‹/think›` back to `<think>`/`</think>` in visible output when input was escaped."""
    return text.replace(_THINK_OPEN_ESC, _THINK_OPEN).replace(_THINK_CLOSE_ESC, _THINK_CLOSE)


def build_messages(
    prompt: str,
    system: str = "",
    context: str = "",
) -> list[dict[str, str]]:
    """Build deterministic chat messages ordering shared system & shared context first for RadixCache hits."""
    msgs: list[dict[str, str]] = []
    if system and system.strip():
        sys_esc, _ = escape_input_think_tags(system.strip())
        msgs.append({"role": "system", "content": sys_esc})
    if context and context.strip():
        ctx_esc, _ = escape_input_think_tags(context.strip())
        msgs.append({
            "role": "user",
            "content": f"Shared Reference Context:\n{ctx_esc}",
        })
        msgs.append({
            "role": "assistant",
            "content": "Understood. Ready for the task on this context.",
        })
    prompt_esc, _ = escape_input_think_tags(prompt)
    msgs.append({"role": "user", "content": prompt_esc})
    return msgs


def _http_get_json(url: str, timeout: float = 4.0) -> tuple[bool, Any, str]:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return True, json.loads(raw), ""
            except ValueError:
                return True, raw.strip(), ""
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:400]
        return False, None, f"HTTP {e.code} from {url}: {body}"
    except Exception as e:
        return False, None, f"{type(e).__name__} reaching {url}: {e}"


def check_status(base_url: str | None = None, timeout: float = 3.0) -> dict[str, Any]:
    """Check DGX Spark-Shockwave (:8001) liveness, detected engine (qwen4|hibana), models, and health."""
    base = get_base_url(base_url)
    ok_m, models_data, err_m = _http_get_json(f"{base}/v1/models", timeout=timeout)
    if not ok_m:
        return {
            "ok": False,
            "url": base,
            "error": f"Spark-Shockwave / Hibana unreachable at {base} ({err_m}). Ensure the Spark inference service is running on DGX Spark.",
        }
    model_ids = []
    if isinstance(models_data, dict) and isinstance(models_data.get("data"), list):
        model_ids = [str(m.get("id", "")) for m in models_data["data"] if m.get("id")]

    eng = _infer_engine_from_models(model_ids)
    _engine_cache[base] = (time.monotonic(), eng)

    out: dict[str, Any] = {
        "ok": True,
        "engine": eng,
        "url": base,
        "models": model_ids,
    }
    if eng == "qwen4":
        ok_h, health_data, _ = _http_get_json(f"{base}/health", timeout=timeout)
        out["health"] = health_data if ok_h else None
        out["server_info"] = health_data if (ok_h and isinstance(health_data, dict)) else None
    else:
        ok_i, info_data, _ = _http_get_json(f"{base}/get_server_info", timeout=timeout)
        out["server_info"] = info_data if (ok_i and isinstance(info_data, dict)) else None
    return out


# Basalt serves with --answer-room 4096: a request with max_tokens <= 4096 gets a ~1-token thinking budget
# Guard against low default token budgets that truncate thinking before final output.
DEFAULT_MAX_TOKENS = 16384


def _validate_thinking_controls(
    enable_thinking: bool | None,
    reasoning_effort: str | None,
    reasoning_budget_tokens: int | None = None,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> None:
    """Validate internal thinking-generation controls (extensible for budget/tool controls)."""
    if enable_thinking is False and reasoning_effort:
        raise ValueError(
            "Conflicting thinking controls: enable_thinking=False cannot be combined with "
            f"reasoning_effort={reasoning_effort!r}"
        )
    if enable_thinking is False and reasoning_budget_tokens is not None:
        raise ValueError(
            "Conflicting thinking controls: enable_thinking=False cannot be combined with "
            f"reasoning_budget_tokens={reasoning_budget_tokens!r}"
        )
    if reasoning_budget_tokens is not None:
        if isinstance(reasoning_budget_tokens, bool) or int(reasoning_budget_tokens) <= 0:
            raise ValueError(f"reasoning_budget_tokens must be > 0, got {reasoning_budget_tokens!r}")
        if int(reasoning_budget_tokens) >= int(max_tokens):
            raise ValueError(
                f"reasoning_budget_tokens ({reasoning_budget_tokens}) must be < max_tokens ({max_tokens})"
            )


def stream_chat_completion(
    prompt: str,
    *,
    system: str = "",
    context: str = "",
    messages: list[dict[str, Any]] | None = None,
    task_hint: str | None = None,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float | None = None,
    include_thinking: bool = False,
    return_thinking: bool | None = None,
    enable_thinking: bool | None = None,
    base_url: str | None = None,
    timeout: float = 300.0,
    engine: str | None = None,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
    preserve_reasoning: bool | None = None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    retries: int = 1,
) -> dict[str, Any]:
    """Execute one SSE-streamed chat completion against DGX Spark-Shockwave (Qwen4 Basalt or Hibana).

    Always routes through the active engine's auto-router (`qwen4-35b-a3b-auto` or `flashnext-auto`)
    with optional semantic `task_hint` (`"chat"`, `"coding"`, `"review"`, `"work"`, `"watcher"`) and zero
    caller model/gear picking. When `temperature` is `None` (default), `qwen4` omits it so
    `qwen4_router.py` applies its hybrid rule (`0.0` coding/tools/work, `1.0` `auto_hard_*` / multiple-choice `\\boxed` deep thinking / `chat`),
    while `hibana` falls back to `0.0`.

    `return_thinking` (preferred; backward-compatible alias `include_thinking`) controls **result
    serialization only** (whether the dict carries `thinking` text or `thinking_chars`), never
    model generation. `enable_thinking`, `reasoning_effort`, `reasoning_budget_tokens`,
    `preserve_reasoning`, `tools`, and `tool_choice` are internal Python-only controls (never exposed
    on MCP).
    """
    _validate_thinking_controls(enable_thinking, reasoning_effort, reasoning_budget_tokens, max_tokens)
    show_thinking = include_thinking if return_thinking is None else bool(return_thinking)
    norm_hint = normalize_task_hint(task_hint)
    base = get_base_url(base_url)
    eng = engine if engine in ("qwen4", "hibana") else detect_engine(base, timeout=min(timeout, 3.0))
    model = resolve_auto_model(eng)
    if messages is not None:
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages must be a non-empty list of role/content dicts")
        msg_list: list[dict[str, Any]] = []
        input_had_think = False
        for m in messages:
            if not isinstance(m, dict) or "role" not in m or "content" not in m:
                raise ValueError("Each message in messages must be a dict with 'role' and 'content'")
            m_copy = dict(m)
            c = m_copy.get("content")
            if isinstance(c, str):
                esc_c, had_t = escape_input_think_tags(c)
                input_had_think = input_had_think or had_t
                m_copy["content"] = esc_c
            rc_in = m_copy.get("reasoning_content")
            if isinstance(rc_in, str):
                esc_rc, had_t = escape_input_think_tags(rc_in)
                input_had_think = input_had_think or had_t
                m_copy["reasoning_content"] = esc_rc
            tcs_in = m_copy.get("tool_calls")
            if isinstance(tcs_in, list):
                new_tcs = []
                for tc in tcs_in:
                    if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                        fn = dict(tc["function"])
                        if isinstance(fn.get("arguments"), str):
                            esc_a, had_t = escape_input_think_tags(fn["arguments"])
                            input_had_think = input_had_think or had_t
                            fn["arguments"] = esc_a
                        new_tcs.append({**tc, "function": fn})
                    else:
                        new_tcs.append(tc)
                m_copy["tool_calls"] = new_tcs
            msg_list.append(m_copy)
        messages = msg_list
    else:
        input_had_think = any(
            (_THINK_OPEN in s or _THINK_CLOSE in s)
            for s in (prompt, system or "", context or "")
        )
        messages = build_messages(prompt, system=system, context=context)

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": int(max_tokens),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if norm_hint is not None:
        payload["task_hint"] = norm_hint
    if tools is not None:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice if tool_choice is not None else "auto"
    if eng == "qwen4":
        if temperature is not None:
            payload["temperature"] = float(temperature)
        if reasoning_budget_tokens is not None:
            payload["reasoning_budget_tokens"] = int(reasoning_budget_tokens)
        ctk: dict[str, Any] = {}
        if enable_thinking is False:
            ctk["enable_thinking"] = False
        elif enable_thinking is True:
            ctk["enable_thinking"] = True
        if preserve_reasoning is not None:
            ctk["preserve_reasoning"] = bool(preserve_reasoning)
        if reasoning_effort:
            # Explicit thinking-on effort (spark_check_code: Ted 12-12 18:21, xhigh). The router keeps a caller's value.
            payload["reasoning_effort"] = reasoning_effort
            ctk["enable_thinking"] = True
            ctk["reasoning_effort"] = reasoning_effort
        if ctk:
            payload["chat_template_kwargs"] = ctk
    else:
        payload["temperature"] = float(0.0 if temperature is None else temperature)

    body_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=body_bytes,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )
    # Enforce contract (even under python -O): never transmit Authorization headers
    if "Authorization" in req.headers or "authorization" in req.headers:
        raise RuntimeError("Refusing to transmit Authorization header to local Spark Hibana")

    t0 = time.perf_counter()
    t_first: float | None = None
    content_chunks: list[str] = []
    reasoning_chunks: list[str] = []
    tc_acc: dict[int, dict[str, Any]] = {}
    finish_reason: str | None = None
    saw_done = False
    usage: dict[str, Any] | None = None
    chunk_events = 0
    hibana_headers: dict[str, str] = {}

    attempts = max(1, int(retries))
    last_err_dict: dict[str, Any] | None = None
    for attempt in range(attempts):
        t0 = time.perf_counter()
        t_first = None
        content_chunks = []
        reasoning_chunks = []
        tc_acc = {}
        finish_reason = None
        saw_done = False
        usage = None
        chunk_events = 0
        hibana_headers = {}
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for hk in (
                    "X-Hibana-Loop-Passes",
                    "X-Hibana-Route-Rule",
                    "X-Hibana-Accept",
                    "X-Qwen4-Route",
                    "X-Qwen4-Loop-Depth",
                    "X-Qwen4-Backend",
                ):
                    hv = resp.headers.get(hk)
                    if hv is not None:
                        hibana_headers[hk] = hv

                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        saw_done = True
                        break
                    try:
                        evt = json.loads(data_str)
                    except ValueError:
                        continue
                    if not isinstance(evt, dict):
                        continue
                    if evt.get("error"):
                        err_obj = evt["error"]
                        err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                        last_err_dict = {
                            "ok": False,
                            "task_hint": norm_hint,
                            "model": model,
                            "url": base,
                            "error": f"Hibana SSE error at {base}/v1/chat/completions: {err_msg}",
                        }
                        break

                    if isinstance(evt.get("usage"), dict):
                        usage = evt["usage"]
                    choices = evt.get("choices") or []
                    if not choices:
                        continue
                    c0 = choices[0]
                    if c0.get("finish_reason"):
                        finish_reason = c0["finish_reason"]
                    delta = c0.get("delta") or {}
                    rc = delta.get("reasoning_content") or delta.get("reasoning")
                    cc = delta.get("content")
                    tcd = delta.get("tool_calls")
                    if rc or cc or tcd:
                        if t_first is None:
                            t_first = time.perf_counter()
                        chunk_events += 1
                    if rc:
                        reasoning_chunks.append(rc)
                    if cc:
                        content_chunks.append(cc)
                    if isinstance(tcd, list):
                        for tc_item in tcd:
                            if not isinstance(tc_item, dict):
                                continue
                            idx = int(tc_item.get("index", 0))
                            slot = tc_acc.setdefault(
                                idx,
                                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if tc_item.get("id"):
                                slot["id"] = str(tc_item["id"])
                            if tc_item.get("type"):
                                slot["type"] = str(tc_item["type"])
                            fn_d = tc_item.get("function") or {}
                            if isinstance(fn_d, dict):
                                if fn_d.get("name"):
                                    slot["function"]["name"] += str(fn_d["name"])
                                if fn_d.get("arguments"):
                                    slot["function"]["arguments"] += str(fn_d["arguments"])
            if finish_reason is not None and last_err_dict is None:
                break
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:600]
            last_err_dict = {
                "ok": False,
                "task_hint": norm_hint,
                "model": model,
                "url": base,
                "error": f"Hibana HTTP {e.code} at {base}/v1/chat/completions: {err_body}",
            }
            if e.code < 500:
                return last_err_dict
        except Exception as e:
            last_err_dict = {
                "ok": False,
                "task_hint": norm_hint,
                "model": model,
                "url": base,
                "error": f"Failed reaching Hibana at {base}/v1/chat/completions ({type(e).__name__}: {e})",
            }
        if attempt + 1 < attempts:
            time.sleep(min(2.0 * (attempt + 1), 6.0))
            last_err_dict = None

    if last_err_dict is not None:
        return last_err_dict

    if finish_reason is None:
        return {
            "ok": False,
            "engine": eng,
            "task_hint": norm_hint,
            "model": model,
            "url": base,
            "finish_reason": None,
            "error": (
                f"Truncated SSE stream at {base}/v1/chat/completions "
                f"(EOF before finish_reason; saw_done={saw_done}, "
                f"{len(content_chunks)} content chunk(s) / {sum(len(c) for c in content_chunks)} chars, "
                f"{len(reasoning_chunks)} reasoning chunk(s) / {sum(len(c) for c in reasoning_chunks)} chars)"
            ),
        }

    t_end = time.perf_counter()
    elapsed_s = max(1e-6, t_end - t0)
    ttft_ms = round(1000.0 * ((t_first - t0) if t_first is not None else elapsed_s), 1)
    decode_s = max(1e-6, (t_end - t_first) if t_first is not None else elapsed_s)

    raw_content = "".join(content_chunks)
    vis_content, inline_think = split_inline_think(raw_content)
    if input_had_think:
        vis_content = unescape_output_think_tags(vis_content)
    explicit_think = "".join(reasoning_chunks).strip()
    full_think = "\n\n".join(x for x in (explicit_think, inline_think) if x)

    tool_calls_out: list[dict[str, Any]] = []
    for idx in sorted(tc_acc):
        slot = tc_acc[idx]
        if not slot["id"]:
            slot["id"] = f"call_{idx}"
        if input_had_think and isinstance(slot["function"].get("arguments"), str):
            slot["function"]["arguments"] = unescape_output_think_tags(slot["function"]["arguments"])
        tool_calls_out.append(slot)

    usage_comp = usage.get("completion_tokens") if isinstance(usage, dict) else None
    comp_tokens = (
        int(usage_comp)
        if isinstance(usage_comp, (int, float)) and not isinstance(usage_comp, bool)
        else max(chunk_events, len((vis_content + " " + full_think).split()))
    )

    out: dict[str, Any] = {
        "ok": True,
        "engine": eng,
        "task_hint": norm_hint,
        "model": model,
        "content": vis_content.strip(),
        "finish_reason": finish_reason,
        "ttft_ms": ttft_ms,
        "elapsed_s": round(elapsed_s, 3),
        "completion_tokens_est": comp_tokens,
        "decode_tok_per_s_est": round(comp_tokens / decode_s, 1) if comp_tokens > 0 else 0.0,
        "hibana_headers": hibana_headers,
        "route_headers": hibana_headers,
    }
    if tools is not None:
        out["tool_calls"] = tool_calls_out
    if usage:
        out["usage"] = usage
    if show_thinking:
        out["thinking"] = full_think
    else:
        out["thinking_chars"] = len(full_think)
    return out


def run_batch(
    tasks: list[str | dict[str, Any]],
    *,
    shared_system: str = "",
    shared_context: str = "",
    task_hint: str | None = None,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float | None = None,
    include_thinking: bool = False,
    return_thinking: bool | None = None,
    enable_thinking: bool | None = None,
    max_concurrency: int = 6,
    base_url: str | None = None,
    timeout: float = 300.0,
    engine: str | None = None,
) -> dict[str, Any]:
    """Dispatch 1..N prompts concurrently into Spark-Shockwave's parallel batch window.

    `tasks`: list of prompt strings OR dicts
      `{"id": str, "prompt": str, "task_hint"?: str, "max_tokens"?: int, "group"?: str}`.
    All tasks share `(shared_system, shared_context)` as identical leading messages for prefix-cache reuse.
    When any task carries a `"group"` label (e.g. `"code"` vs `"prose"`), Mod 4B executes each group in
    homogeneous waves to avoid half-empty tail waves and improve expert overlap, while preserving original
    task order in `results`.
    """
    if not tasks:
        return {
            "ok": True,
            "n_tasks": 0,
            "n_succeeded": 0,
            "concurrency_used": 0,
            "batch_wall_s": 0.0,
            "total_completion_tokens_est": 0,
            "aggregate_tok_per_s_est": 0.0,
            "results": [],
        }

    base = get_base_url(base_url)
    eng = engine if engine in ("qwen4", "hibana") else detect_engine(base, timeout=min(timeout, 3.0))

    # Validate batch-level default task_hint upfront before dispatching any requests.
    default_hint = normalize_task_hint(task_hint)

    norm_tasks: list[dict[str, Any]] = []
    has_groups = False
    for idx, item in enumerate(tasks):
        if isinstance(item, str):
            norm_tasks.append({
                "_idx": idx,
                "id": f"task_{idx}",
                "prompt": item,
                "task_hint": default_hint,
                "max_tokens": int(max_tokens),
                "group": None,
            })
        elif isinstance(item, dict) and "prompt" in item:
            grp = item.get("group")
            if grp is not None and str(grp).strip():
                has_groups = True
                grp = str(grp).strip()
            else:
                grp = None
            t_id = f"task_{idx}" if item.get("id") is None else str(item["id"])
            t_hint = default_hint if item.get("task_hint") is None else normalize_task_hint(str(item["task_hint"]))
            t_max = int(max_tokens) if item.get("max_tokens") is None else int(item["max_tokens"])
            norm_tasks.append({
                "_idx": idx,
                "id": t_id,
                "prompt": str(item["prompt"]),
                "task_hint": t_hint,
                "max_tokens": t_max,
                "group": grp,
            })
        else:
            raise ValueError(f"Invalid batch task at index {idx}: expected str or dict with 'prompt'")

    max_cap = 8 if eng == "qwen4" else 6
    workers = max(1, min(int(max_concurrency), max_cap, len(norm_tasks)))
    t0 = time.perf_counter()

    def _run_one(t: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        res = stream_chat_completion(
            t["prompt"],
            system=shared_system,
            context=shared_context,
            task_hint=t["task_hint"],
            max_tokens=t["max_tokens"],
            temperature=temperature,
            include_thinking=include_thinking,
            return_thinking=return_thinking,
            enable_thinking=enable_thinking,
            base_url=base,
            timeout=timeout,
            engine=eng,
        )
        return t["_idx"], {"id": t["id"], **res}

    ordered_results: list[dict[str, Any] | None] = [None] * len(norm_tasks)
    if has_groups:
        # Preserve first-seen group order; execute each group's tasks together in homogeneous waves.
        grouped: dict[Any, list[dict[str, Any]]] = {}
        for t in norm_tasks:
            gkey = t["group"] if t["group"] is not None else _DEFAULT_GROUP
            grouped.setdefault(gkey, []).append(t)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for gtasks in grouped.values():
                for orig_idx, r in pool.map(_run_one, gtasks):
                    ordered_results[orig_idx] = r
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for orig_idx, r in pool.map(_run_one, norm_tasks):
                ordered_results[orig_idx] = r

    results = [r for r in ordered_results if r is not None]

    wall_s = max(1e-6, time.perf_counter() - t0)
    tot_tok = sum(int(r.get("completion_tokens_est", 0)) for r in results if r.get("ok"))
    all_ok = all(r.get("ok") for r in results)

    return {
        "ok": all_ok,
        "engine": eng,
        "n_tasks": len(results),
        "n_succeeded": sum(1 for r in results if r.get("ok")),
        "concurrency_used": workers,
        "batch_wall_s": round(wall_s, 3),
        "total_completion_tokens_est": tot_tok,
        "aggregate_tok_per_s_est": round(tot_tok / wall_s, 1) if tot_tok > 0 else 0.0,
        "results": results,
    }
