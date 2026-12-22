#!/usr/bin/env python3
"""Household Shockwave Coding Controller (`shared/spark_offload/coding.py`, Chunk 4).

Promotes the verified v2.3/v2.4 Shockwave coding invariants from
the Shockwave coding benchmark harness into a single
household-wide module backed by `shared/spark_offload/client.py`:

1. Container portability gate (`check_candidate_portability`) inside `cell-image-grade:np`
   when available (so numpy solutions pass), falling back to host Python if absent.
2. Untruncated normal command/test output with a 2 MB degenerate-log fail cap.
3. Unpruned 1M context (`preserve_reasoning=True`, echoing `reasoning_content` verbatim).
4. `HYPOTHESIS ONLY` framing for independent adversarial test checks (zero Tier 1 `<think>` leakage).
5. `finish=length` 1-turn recovery + keeping `tools` with `tool_choice="none"` on final wrap
   to preserve Basalt prefix KV cache.
6. Failure-only PAH evidence reset (no unconditional t=6 reset) + immutable verified incumbent.
7. Household repo safety: `allowed_paths` fence, `.git`/`.env*` refusal, surgical `edit_file`,
   `dirty_since_last_test` verification, and compact MCP return with sidecar trace (`0600`).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from pathlib import Path
from typing import Any

try:
    from . import client as sc
except ImportError:
    import client as sc  # type: ignore[no-redef]

DOCKER_IMAGE = os.environ.get("SPARK_CODING_DOCKER_IMAGE", "cell-image-grade:np")
DEGENERATE_LOG_CAP = 2 * 1024 * 1024  # 2 MB hard cap for runaway loops; normal output untruncated
DEFAULT_CODING_MAX_TOKENS = 32768
DEFAULT_REASONING_BUDGET = 28672
DEFAULT_MAX_TURNS = 10
DEFAULT_MAX_TEST_RUNS = 8
DEFAULT_EXEC_TIMEOUT_S = 30
TRACE_DIR = Path(os.environ.get("SPARK_OFFLOAD_TRACE_DIR", os.path.expanduser("~/.cache/spark_offload/traces")))

_DOCKER_IMAGE_READY: bool | None = None

HOUSEHOLD_SYSTEM_PROMPT = (
    "You are Shockwave, a disciplined software engineer working in a local repository. "
    "Inspect relevant files before editing. Prefer surgical `edit_file` for existing files and "
    "`write_file` for new or small files. Run `run_tests` after edits whenever a test command is configured. "
    "Keep edits strictly within the requested scope. When finished and verified, return a concise summary "
    "of the changes and test results (and include a ```python ... ``` block if asked for standalone code)."
)

HOUSEHOLD_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 file relative to repo_dir.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside repo_dir."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Exact single-match replacement in an existing file inside repo_dir.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside repo_dir."},
                    "old_string": {"type": "string", "description": "Exact unique text to replace."},
                    "new_string": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside repo_dir.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside repo_dir."},
                    "content": {"type": "string", "description": "Full file contents."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run the configured test command (or an optional command override) in repo_dir.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Optional command; defaults to the configured test_cmd.",
                    },
                },
            },
        },
    },
]

_PROTECTED_PREFIXES = (".git/",)
_PROTECTED_EXACT = (".git",)
_PROTECTED_BASENAMES = (".env",)


def docker_image_available(image: str = DOCKER_IMAGE) -> bool:
    """Cached check for whether the grading Docker image (`cell-image-grade:np`) exists locally."""
    global _DOCKER_IMAGE_READY
    if image == DOCKER_IMAGE and _DOCKER_IMAGE_READY is not None:
        return _DOCKER_IMAGE_READY
    try:
        p = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        ok = p.returncode == 0
    except Exception:
        ok = False
    if image == DOCKER_IMAGE:
        _DOCKER_IMAGE_READY = ok
    return ok


def extract_python_block(text: str) -> str | None:
    blocks = re.findall(r"```python\s*\n(.*?)```", text or "", flags=re.S | re.I)
    if not blocks:
        return None
    return blocks[-1].strip()


def check_python_syntax(code: str) -> str | None:
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return f"SyntaxError at line {e.lineno}: {e.msg}"


def detect_literal_loop(rc: str) -> str | None:
    """Structural literal-repetition breaker (zlib compression ratio or 80-char chunk >= 8x)."""
    if not rc or len(rc) < 4000:
        return None
    tail = rc[-4000:]
    comp = zlib.compress(tail.encode("utf-8", errors="ignore"))
    if len(comp) / max(1, len(tail)) < 0.12:
        return f"literal_loop_zlib({len(comp)}/{len(tail)})"
    chunk = tail[-80:]
    if chunk.strip() and tail.count(chunk) >= 8:
        return "literal_loop_chunk80_x8"
    return None


def check_candidate_portability(
    prompt: str,
    code: str,
    *,
    docker_image: str = DOCKER_IMAGE,
    timeout_s: int = 10,
) -> str | None:
    """Deterministic pre-submit check for stdin problems: public samples under subprocess + portable MockStdinWithBuffer.

    Runs inside `cell-image-grade:np` whenever available so numpy solutions pass; falls back to
    host `sys.executable` only if Docker image is absent.
    """
    if "class Solution:" in prompt:
        return None
    pat = re.compile(
        r"Sample Input\s*(\d+)\s*\n+(.*?)\n+\s*Sample Output\s*\1\s*\n+(.*?)(?=\n+\s*(?:Sample Input|### Format|Note|Explanation|The |Here,|In this|For |In the)|\Z)",
        re.S,
    )
    samples: list[tuple[str, str]] = []
    for m in pat.finditer(prompt):
        inp = m.group(2).strip() + "\n"
        first_para = re.split(r"\n\s*\n", m.group(3).strip(), maxsplit=1)[0].strip()
        samples.append((inp, first_para))
    if not samples:
        return None

    def _norm(s: str) -> str:
        return "\n".join(line.strip() for line in s.strip().splitlines())

    wrapper = (
        "import io, sys\n"
        "code_path = sys.argv[1]\n"
        "inp = sys.stdin.read()\n"
        "code = open(code_path, encoding='utf-8').read()\n"
        "class MockBuffer:\n"
        "    def __init__(self, s): self.inputs = s.encode('utf-8')\n"
        "    def read(self, *a): return self.inputs\n"
        "    def readline(self, *a): return self.inputs.split(b'\\n')[0] + b'\\n'\n"
        "class MockStdinWithBuffer:\n"
        "    def __init__(self, s):\n"
        "        self.inputs = s; self._s = io.StringIO(s); self.buffer = MockBuffer(s)\n"
        "    def read(self, *a): return self.inputs\n"
        "    def readline(self, *a): return self._s.readline(*a)\n"
        "    def readlines(self, *a): return self.inputs.split('\\n')\n"
        "    def __getattr__(self, n): return getattr(self._s, n)\n"
        "sys.stdin = MockStdinWithBuffer(inp)\n"
        "_orig_out = sys.stdout\n"
        "_cap = io.StringIO()\n"
        "sys.stdout = _cap\n"
        "try:\n"
        "    exec(compile(code, 'sol.py', 'exec'), {'__name__': '__main__'})\n"
        "finally:\n"
        "    sys.stdout = _orig_out\n"
        "_orig_out.write(_cap.getvalue())\n"
    )
    td = Path(tempfile.mkdtemp(prefix="sw_port_"))
    try:
        os.chmod(td, 0o700)
        sol_p = td / "sol.py"
        wrap_p = td / "wrap.py"
        sol_p.write_text(code, encoding="utf-8")
        wrap_p.write_text(wrapper, encoding="utf-8")
        os.chmod(sol_p, 0o644)
        os.chmod(wrap_p, 0o644)
        use_docker = docker_image_available(docker_image)
        for idx, (s_in, s_out) in enumerate(samples, 1):
            modes: tuple[tuple[str, Any], ...] = (
                (
                    ("subprocess", ["docker", "run", "--rm", "-i", "--network=none", "-v", f"{td}:/work:ro", docker_image, "python3", "/work/sol.py"]),
                    ("portable_stdin", ["docker", "run", "--rm", "-i", "--network=none", "-v", f"{td}:/work:ro", docker_image, "python3", "/work/wrap.py", "/work/sol.py"]),
                )
                if use_docker
                else (
                    ("subprocess", [sys.executable, str(sol_p)]),
                    ("portable_stdin", [sys.executable, str(wrap_p), str(sol_p)]),
                )
            )
            for mode_name, cmd in modes:
                try:
                    p = subprocess.run(cmd, input=s_in, capture_output=True, text=True, timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    return f"Sample {idx} ({mode_name}): timed out after {timeout_s}s"
                if p.returncode != 0:
                    return f"Sample {idx} ({mode_name}): exit {p.returncode}\n{(p.stderr or p.stdout)[:400]}"
                if _norm(p.stdout) != _norm(s_out):
                    return f"Sample {idx} ({mode_name}): expected {s_out[:200]!r}, got {p.stdout.strip()[:200]!r}"
        return None
    finally:
        shutil.rmtree(td, ignore_errors=True)


def run_command_bounded(
    cmd: str,
    cwd: Path,
    timeout_s: int = DEFAULT_EXEC_TIMEOUT_S,
    log_cap: int = DEGENERATE_LOG_CAP,
) -> dict[str, Any]:
    """Run a shell command returning untruncated normal output, failing on >2 MB degenerate overflow."""
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            cmd,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            timeout=timeout_s,
        )
        elapsed_s = round(time.monotonic() - t0, 3)
        raw_bytes = len(p.stdout) + len(p.stderr)
        if raw_bytes > log_cap:
            return {
                "exit_code": p.returncode,
                "elapsed_s": elapsed_s,
                "degenerate_overflow": True,
                "raw_bytes": raw_bytes,
                "stdout": "",
                "stderr": "",
            }
        return {
            "exit_code": p.returncode,
            "elapsed_s": elapsed_s,
            "degenerate_overflow": False,
            "raw_bytes": raw_bytes,
            "stdout": p.stdout.decode("utf-8", errors="replace"),
            "stderr": p.stderr.decode("utf-8", errors="replace"),
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": 124,
            "elapsed_s": round(time.monotonic() - t0, 3),
            "degenerate_overflow": False,
            "raw_bytes": 0,
            "stdout": "",
            "stderr": f"TimeoutExpired after {timeout_s}s",
        }


def _resolve_repo_path(
    repo_root: Path,
    rel: str,
    *,
    write: bool = False,
    allowed_paths: list[str] | None = None,
) -> Path:
    """Resolve `rel` safely inside `repo_root`, refusing escapes, `.git/`, `.env*`, and out-of-scope writes."""
    if not rel or os.path.isabs(rel) or "\x00" in rel:
        raise ValueError(f"Path must be relative inside repo_dir: {rel!r}")
    root_real = os.path.realpath(str(repo_root))
    cand_real = os.path.realpath(os.path.join(root_real, rel))
    prefix = root_real + os.sep
    if cand_real != root_real and not cand_real.startswith(prefix):
        raise ValueError(f"Path escapes repo_dir: {rel!r}")
    norm_rel = os.path.relpath(cand_real, root_real).replace(os.sep, "/")
    if write:
        base = os.path.basename(norm_rel)
        parts = Path(norm_rel).parts
        if norm_rel in _PROTECTED_EXACT or any(norm_rel.startswith(p) for p in _PROTECTED_PREFIXES):
            raise ValueError(f"Refusing write to protected path: {norm_rel!r}")
        if (
            base == ".env"
            or base.startswith(".env.")
            or base.endswith(".pem")
            or base.endswith(".key")
            or any(seg == ".env" or seg.startswith(".env.") for seg in parts)
        ):
            raise ValueError(f"Refusing write to credential/env path: {norm_rel!r}")
        if allowed_paths:
            ok = False
            for ap in allowed_paths:
                ap_n = ap.strip().lstrip("./").rstrip("/")
                if not ap_n:
                    continue
                if norm_rel == ap_n or norm_rel.startswith(ap_n + "/"):
                    ok = True
                    break
            if not ok:
                raise ValueError(f"Path {norm_rel!r} is outside allowed_paths={allowed_paths!r}")
    return Path(cand_real)


def build_adversarial_messages(task: str, candidate_summary: str) -> list[dict[str, str]]:
    """Construct isolated Tier 2 adversarial-test prompt (ZERO Tier 1 `<think>` or turn history)."""
    return [
        {
            "role": "system",
            "content": (
                "You are an independent red-team test engineer. Given a coding task and the candidate code/diff, "
                "write a concise standalone Python test script inside ```python ... ``` that probes edge cases, "
                "boundary inputs, and spec requirements. Exit 0 if all checks pass, nonzero on failure."
            ),
        },
        {
            "role": "user",
            "content": f"TASK:\n{task}\n\nCANDIDATE CHANGES:\n{candidate_summary}",
        },
    ]


def format_adversarial_feedback(ex: dict[str, Any]) -> tuple[str, str]:
    """Classify adversarial test failure and apply mandatory HYPOTHESIS ONLY framing on AssertionError."""
    combined = f"{ex.get('stdout', '')}\n{ex.get('stderr', '')}"
    is_timeout = (ex.get("exit_code") == 124) or ("TimeoutExpired" in combined)
    is_assertion = ("AssertionError" in combined) and not is_timeout
    kind = "timeout" if is_timeout else ("hypothesis_disagreement" if is_assertion else "execution_error")
    if kind == "hypothesis_disagreement":
        msg = (
            f"HYPOTHESIS ONLY — an independent test script disagreed with your candidate "
            f"(exit_code={ex.get('exit_code')}, elapsed_s={ex.get('elapsed_s')}). "
            f"NOTE: the test's expected output is an UNVERIFIED LLM hypothesis, NOT ground truth.\n"
            f"STDOUT:\n{ex.get('stdout', '')}\nSTDERR:\n{ex.get('stderr', '')}"
        )
    else:
        msg = (
            f"Adversarial test {kind} (exit_code={ex.get('exit_code')}, elapsed_s={ex.get('elapsed_s')}):\n"
            f"STDOUT:\n{ex.get('stdout', '')}\nSTDERR:\n{ex.get('stderr', '')}"
        )
    return kind, msg


def _write_trace(trace_obj: dict[str, Any]) -> str | None:
    try:
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.json"
        p = TRACE_DIR / fname
        fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(trace_obj, f, indent=2, ensure_ascii=False)
        return str(p)
    except Exception:
        return None


def run_coding_task(
    task: str,
    repo_dir: str,
    *,
    test_cmd: str = "",
    allowed_paths: list[str] | None = None,
    verify: bool = True,
    return_thinking: bool = False,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_test_runs: int = DEFAULT_MAX_TEST_RUNS,
    exec_timeout_s: int = DEFAULT_EXEC_TIMEOUT_S,
    max_tokens: int = DEFAULT_CODING_MAX_TOKENS,
    reasoning_budget_tokens: int = DEFAULT_REASONING_BUDGET,
    base_url: str | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Run a bounded Shockwave coding loop in `repo_dir` using `shared/spark_offload/client.py`."""
    t_start = time.monotonic()
    root = Path(os.path.realpath(os.path.expanduser(repo_dir)))
    if not root.is_dir():
        return {"ok": False, "error": f"repo_dir does not exist: {repo_dir}"}

    user_prompt = task.strip()
    if test_cmd.strip():
        user_prompt += f"\n\nConfigured test command: `{test_cmd.strip()}`"
    if allowed_paths:
        user_prompt += f"\nAllowed write paths: {', '.join(allowed_paths)}"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": HOUSEHOLD_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    turns_log: list[dict[str, Any]] = []
    files_written: list[str] = []
    files_written_set: set[str] = set()
    test_runs_used = 0
    dirty_since_last_test = False
    last_test_passed: bool | None = None
    incumbent_snapshots: dict[str, str | None] = {}
    verified_evidence: list[str] = []

    tot_prompt = 0
    tot_completion = 0
    fail_streak = 0
    last_err_sig = ""
    length_recoveries = 0
    pah_resets = 0
    stopped_reason = "max_turns"
    final_summary = ""
    degenerate_fail = False
    tier2_info: dict[str, Any] = {"ran": False, "outcome": "skipped"}

    for turn_idx in range(1, max_turns + 1):
        is_final_turn = turn_idx == max_turns
        # Invariant 5: keep `tools` in payload with `tool_choice="none"` on final wrap to preserve KV cache.
        tool_choice = "none" if is_final_turn else "auto"
        if is_final_turn:
            messages.append({
                "role": "user",
                "content": "Final turn reached: do not call tools. Summarize your changes and verification state concisely.",
            })

        res = sc.stream_chat_completion(
            "",
            messages=messages,
            task_hint="coding",
            max_tokens=max_tokens,
            temperature=None,
            return_thinking=True,
            reasoning_budget_tokens=reasoning_budget_tokens,
            preserve_reasoning=True,  # Invariant 3: unpruned 1M context with verbatim reasoning
            tools=HOUSEHOLD_TOOLS_SCHEMA,
            tool_choice=tool_choice,
            retries=3,
            base_url=base_url,
            timeout=timeout,
        )
        if not res.get("ok"):
            stopped_reason = "engine_error"
            return {
                "ok": False,
                "passed": False if test_cmd.strip() else None,
                "stopped_reason": stopped_reason,
                "error": res.get("error", "unknown engine error"),
                "files_written": files_written,
                "turns_used": len(turns_log),
                "test_runs_used": test_runs_used,
                "elapsed_s": round(time.monotonic() - t_start, 3),
            }

        u = res.get("usage") or {}
        tot_prompt += int(u.get("prompt_tokens") or 0)
        tot_completion += int(u.get("completion_tokens") or res.get("completion_tokens_est") or 0)
        rc = str(res.get("thinking") or "")
        content = str(res.get("content") or "")
        tool_calls = res.get("tool_calls") or []
        finish = str(res.get("finish_reason") or "stop")

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": content}
        if rc:
            assistant_msg["reasoning_content"] = rc
        if tool_calls:
            assistant_msg["tool_calls"] = tool_calls
        messages.append(assistant_msg)

        turn_rec: dict[str, Any] = {
            "turn": turn_idx,
            "finish_reason": finish,
            "usage": u,
            "elapsed_s": res.get("elapsed_s"),
            "tool_calls": [],
        }

        # Literal loop breaker
        lit_loop = detect_literal_loop(rc)
        if lit_loop:
            turns_log.append(turn_rec)
            stopped_reason = f"circuit_breaker:{lit_loop}"
            final_summary = content or f"Stopped by circuit breaker ({lit_loop})."
            break

        # Invariant 5: finish=length 1-turn recovery when generation truncated before emitting a tool call or finish
        if not tool_calls and finish == "length" and length_recoveries < 1 and turn_idx < max_turns:
            length_recoveries += 1
            turns_log.append(turn_rec)
            messages.append({
                "role": "user",
                "content": "Your previous response hit the token limit (`finish_reason=length`). Continue concisely and finish your edit or final answer.",
            })
            continue

        if not tool_calls:
            # Optional stdin portability gate if standalone python block returned for a stdin problem
            cand_code = extract_python_block(content)
            if cand_code and turn_idx < max_turns:
                syn_err = check_python_syntax(cand_code)
                if syn_err:
                    turns_log.append(turn_rec)
                    messages.append({"role": "user", "content": f"Syntax check failed ({syn_err}). Fix and return valid code."})
                    continue
                port_err = check_candidate_portability(task, cand_code)
                if port_err:
                    turns_log.append(turn_rec)
                    messages.append({"role": "user", "content": f"Portability/sample check failed:\n{port_err}\nFix and verify."})
                    continue
            turns_log.append(turn_rec)
            final_summary = content
            stopped_reason = "completed"
            break

        for tc in tool_calls:
            tc_id = tc.get("id") or f"call_{turn_idx}"
            fn_name = (tc.get("function") or {}).get("name", "")
            raw_args = (tc.get("function") or {}).get("arguments", "{}")
            try:
                args = json.loads(raw_args) if str(raw_args).strip() else {}
            except Exception as e:
                tool_out = f"ERROR parsing tool arguments JSON: {e}"
            else:
                if fn_name == "read_file":
                    try:
                        p = _resolve_repo_path(root, str(args.get("path", "")), write=False)
                        tool_out = p.read_text(encoding="utf-8", errors="replace")
                    except Exception as e:
                        tool_out = f"ERROR reading file: {e}"
                elif fn_name == "edit_file":
                    try:
                        rel = str(args.get("path", ""))
                        p = _resolve_repo_path(root, rel, write=True, allowed_paths=allowed_paths)
                        old_s = str(args.get("old_string", ""))
                        new_s = str(args.get("new_string", ""))
                        if not old_s:
                            raise ValueError("old_string must be non-empty")
                        cur = p.read_text(encoding="utf-8")
                        cnt = cur.count(old_s)
                        if cnt != 1:
                            raise ValueError(f"old_string matched {cnt} times (must match exactly once)")
                        p.write_text(cur.replace(old_s, new_s, 1), encoding="utf-8")
                        norm_rel = os.path.relpath(str(p), str(root)).replace(os.sep, "/")
                        if norm_rel not in files_written_set:
                            files_written_set.add(norm_rel)
                            files_written.append(norm_rel)
                        dirty_since_last_test = True
                        tool_out = f"Edited {norm_rel} (1 replacement)."
                    except Exception as e:
                        tool_out = f"ERROR editing file: {e}"
                elif fn_name == "write_file":
                    try:
                        rel = str(args.get("path", ""))
                        p = _resolve_repo_path(root, rel, write=True, allowed_paths=allowed_paths)
                        p.parent.mkdir(parents=True, exist_ok=True)
                        text = str(args.get("content", ""))
                        p.write_text(text, encoding="utf-8")
                        norm_rel = os.path.relpath(str(p), str(root)).replace(os.sep, "/")
                        if norm_rel not in files_written_set:
                            files_written_set.add(norm_rel)
                            files_written.append(norm_rel)
                        dirty_since_last_test = True
                        tool_out = f"Wrote {len(text)} chars to {norm_rel}."
                    except Exception as e:
                        tool_out = f"ERROR writing file: {e}"
                elif fn_name == "run_tests":
                    cmd_to_run = str(args.get("command") or test_cmd).strip()
                    if not cmd_to_run:
                        tool_out = "ERROR: no test_cmd configured and no command provided."
                    elif test_runs_used >= max_test_runs:
                        tool_out = f"Test budget reached ({test_runs_used}/{max_test_runs} runs used). Summarize your final result."
                    else:
                        test_runs_used += 1
                        ex = run_command_bounded(cmd_to_run, root, timeout_s=exec_timeout_s)
                        if ex["degenerate_overflow"]:
                            degenerate_fail = True
                            stopped_reason = "degenerate_log_overflow"
                            tool_out = f"DEGENERATE_LOG_OVERFLOW: {ex['raw_bytes']} bytes exceeded {DEGENERATE_LOG_CAP} cap."
                        else:
                            is_acceptance = (not test_cmd.strip()) or (cmd_to_run == test_cmd.strip())
                            if ex["exit_code"] == 0:
                                fail_streak = 0
                                last_err_sig = ""
                                if is_acceptance:
                                    dirty_since_last_test = False
                                    last_test_passed = True
                                    # Snapshot verified green incumbent
                                    incumbent_snapshots = {
                                        rel: (root / rel).read_text(encoding="utf-8") if (root / rel).exists() else None
                                        for rel in files_written
                                    }
                                verified_evidence.append(f"T{turn_idx} PASS: `{cmd_to_run}` (exit 0)")
                            else:
                                if is_acceptance:
                                    last_test_passed = False
                                sig = (ex["stderr"] or ex["stdout"] or f"exit_{ex['exit_code']}")[:160].strip()
                                fail_streak = fail_streak + 1 if sig == last_err_sig else 1
                                last_err_sig = sig
                                verified_evidence.append(f"T{turn_idx} FAIL (exit {ex['exit_code']}): {sig[:120]}")
                            tool_out = (
                                f"exit_code={ex['exit_code']} elapsed_s={ex['elapsed_s']} "
                                f"test_runs_used={test_runs_used} test_runs_remaining={max_test_runs - test_runs_used}\n"
                                f"--- STDOUT ---\n{ex['stdout']}\n--- STDERR ---\n{ex['stderr']}"
                            )
                else:
                    tool_out = f"ERROR: unknown tool {fn_name!r}"

            turn_rec["tool_calls"].append({"name": fn_name, "output_chars": len(tool_out)})
            messages.append({"role": "tool", "tool_call_id": tc_id, "name": fn_name, "content": tool_out})
            if degenerate_fail:
                break

        turns_log.append(turn_rec)
        if degenerate_fail:
            break

        # Invariant 6: Failure-only PAH evidence reset (NEVER unconditional t=6 reset)
        if fail_streak >= 3 and pah_resets < 1 and turn_idx < max_turns - 1:
            pah_resets += 1
            fail_streak = 0
            ev_block = "\n".join(f"- {e}" for e in verified_evidence[-8:]) or "- (no verified evidence yet)"
            messages = [
                {"role": "system", "content": HOUSEHOLD_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"{user_prompt}\n\n"
                        "EVIDENCE-ONLY RESET (prior approach failed 3 consecutive times; discard prior strategy and try a fresh approach).\n"
                        f"Verified observations so far:\n{ev_block}\n"
                        f"Files currently modified: {', '.join(files_written) or 'none'}"
                    ),
                },
            ]

    # Authoritative final verification if test_cmd provided and never run or dirty since last test
    if test_cmd.strip() and not degenerate_fail and (test_runs_used == 0 or dirty_since_last_test):
        ex = run_command_bounded(test_cmd.strip(), root, timeout_s=exec_timeout_s)
        test_runs_used += 1
        if ex["degenerate_overflow"]:
            degenerate_fail = True
            last_test_passed = False
            stopped_reason = "degenerate_log_overflow"
        else:
            last_test_passed = ex["exit_code"] == 0
            if last_test_passed:
                incumbent_snapshots = {
                    rel: (root / rel).read_text(encoding="utf-8") if (root / rel).exists() else None
                    for rel in files_written
                }
                if stopped_reason == "completed":
                    stopped_reason = "tests_passed"

    # Invariant 4: Isolated Tier 2 adversarial check (only when Tier 1 passed & verify=True & test_cmd present)
    if verify and test_cmd.strip() and last_test_passed and not degenerate_fail and files_written:
        cand_parts = []
        for rel in files_written[:6]:
            p = root / rel
            if p.is_file():
                cand_parts.append(f"=== {rel} ===\n{p.read_text(encoding='utf-8', errors='replace')[:8000]}")
        adv_msgs = build_adversarial_messages(task, "\n\n".join(cand_parts))
        adv_res = sc.stream_chat_completion(
            "",
            messages=adv_msgs,
            task_hint="review",
            max_tokens=8192,
            temperature=0.5,
            return_thinking=False,
            base_url=base_url,
            timeout=min(timeout, 120.0),
        )
        if adv_res.get("ok"):
            adv_code = extract_python_block(str(adv_res.get("content") or ""))
            if adv_code and check_python_syntax(adv_code) is None:
                td_adv = Path(tempfile.mkdtemp(prefix="sw_adv_"))
                try:
                    adv_script = td_adv / "adv_test.py"
                    adv_script.write_text(adv_code, encoding="utf-8")
                    ex_adv = run_command_bounded(f"{sys.executable} {adv_script}", root, timeout_s=exec_timeout_s)
                    tier2_info = {"ran": True, "exit_code": ex_adv["exit_code"], "elapsed_s": ex_adv["elapsed_s"]}
                    if ex_adv["exit_code"] == 0:
                        tier2_info["outcome"] = "passed"
                    else:
                        kind, fb_msg = format_adversarial_feedback(ex_adv)
                        tier2_info["outcome"] = kind
                        tier2_info["feedback"] = fb_msg[:1000]
                finally:
                    shutil.rmtree(td_adv, ignore_errors=True)
            else:
                tier2_info = {"ran": False, "outcome": "no_valid_adv_script"}
        else:
            tier2_info = {"ran": False, "outcome": "adv_call_failed", "error": adv_res.get("error", "")[:200]}

    # Preserve verified incumbent if final check regressed
    if last_test_passed is False and incumbent_snapshots:
        for rel in files_written:
            if rel not in incumbent_snapshots:
                (root / rel).unlink(missing_ok=True)
        for rel, snap in incumbent_snapshots.items():
            p = root / rel
            if snap is None:
                p.unlink(missing_ok=True)
            else:
                p.write_text(snap, encoding="utf-8")
        if test_cmd.strip():
            ex_recheck = run_command_bounded(test_cmd.strip(), root, timeout_s=exec_timeout_s)
            test_runs_used += 1
            last_test_passed = (not ex_recheck["degenerate_overflow"]) and (ex_recheck["exit_code"] == 0)
        else:
            last_test_passed = True
        stopped_reason = "reverted_to_verified_incumbent" if last_test_passed else "revert_recheck_failed"

    trace_path = _write_trace(
        {
            "task": task,
            "repo_dir": str(root),
            "test_cmd": test_cmd,
            "files_written": files_written,
            "passed": last_test_passed,
            "stopped_reason": stopped_reason,
            "pah_resets": pah_resets,
            "length_recoveries": length_recoveries,
            "tier2": tier2_info,
            "turns": turns_log,
        }
    )

    out: dict[str, Any] = {
        "ok": (not degenerate_fail) and (last_test_passed is not False),
        "passed": last_test_passed,
        "stopped_reason": stopped_reason,
        "summary": final_summary,
        "files_written": files_written,
        "turns_used": len(turns_log),
        "test_runs_used": test_runs_used,
        "pah_resets": pah_resets,
        "length_recoveries": length_recoveries,
        "tier2": tier2_info,
        "total_prompt_tokens": tot_prompt,
        "total_completion_tokens": tot_completion,
        "elapsed_s": round(time.monotonic() - t_start, 3),
        "trace_path": trace_path,
    }
    if return_thinking:
        out["turns"] = turns_log
    return out
