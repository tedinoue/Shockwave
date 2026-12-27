# AGENTS.md — Using Shockwave

Use this guide whenever you call, delegate to, or configure a local Shockwave gateway.

## 1. Connect, Check Health, and Detect the Live Model

- **Default URLs & env vars:** `shockwave/client.py` defaults to `http://127.0.0.1:8001` (override via `SPARK_SHOCKWAVE_URL`, `SPARK_HIBANA_URL`, or `SHOCKWAVE_URL`, in that precedence order). When launching `shockwave/router.py` directly, pass `--port 8001` (`router.py` defaults to `--port 8080`).
- **Health check:** `GET /health` (or MCP `spark_status`).
- **Live model & efforts:** Read `GET /props` for the active `model_alias` and `reasoning.supported_efforts` — `GET /v1/models` returns logical router aliases (`qwen4-35b-a3b-auto`, etc.), not the loaded weights.
- **Live context window:** Read `context_length` / `max_model_len` from `GET /v1/models` (or backend `/health` `max_context`).
- **In Python:** Load the active profile and live context via:
  ```python
  from shockwave.harness import model_settings
  profile = model_settings.load_active_profile(base_url)
  max_ctx = model_settings.detect_max_context(base_url)
  ```

## 2. Choose the Right Entry Point

### A. MCP Tools (Preferred for Frontier Agents Within Host Tool Deadlines)

Use MCP for bounded requests that fit your host's `tools/call` deadline (many MCP hosts enforce ~300 s; backgrounding keeps your conversation responsive without extending that deadline). For long or unpredictable builds, use a background HTTP client (`POST /v1/chat/completions` with an explicit socket timeout and saved outputs) or a persistent job runner with a status handle.

| Task | Tool | Key Arguments | Behavior & Notes |
|---|---|---|---|
| Check health & aliases | `spark_status` | *(none)* | Run before launching work. |
| Single bounded query, summary, or draft | `spark_ask` | `prompt`, `system`, `context`, `task_hint`, `check`, `temperature` | Omit `temperature` to use the router's hybrid default. Set `check=True` for an independent self-check pass. |
| Many independent items | `spark_batch` | `tasks`, `shared_context`, `shared_system`, `task_hint`, `max_concurrency` | Default `max_concurrency=6`. Assign identical `"group"` keys on similar items to share KV-cache prefixes. |
| Deep audit, judgment, or AI-rater scoring | `spark_verify` | `question`, `candidate`, `context`, `max_tokens`, `include_thinking` | Runs with `task_hint="review"` and `temperature=1.0`. Put any scoring rubric inside `question` or `context`. |
| Code check-and-fix on a file or diff | `spark_check_code` | `code`, `intent`, `context`, `include_thinking` | Returns review plus complete corrected code block (`xhigh`, `temp=0.5`, `max_tokens=65536`); takes seconds to ~12 minutes; requires a `qwen4` engine. |
| Bounded repo coding task (read, edit, test) | `spark_code` | `task`, `repo_dir`, `test_cmd`, `allowed_paths`, `verify`, `return_thinking` | Multi-turn edit-and-test loop with path-fenced file writes, auto-revert to green incumbent on regression, and isolated Tier-2 adversarial check when `verify=True`. Returns `files_written` and `trace_path`. |
| Coding job that takes long or may need a question | `shockwave_start`, then `shockwave_result`, `shockwave_continue`, `shockwave_cancel` | `task`, `repo_dir`, `test_cmd`, `allowed_paths` | Runs in the background and returns at once. Section D below. |

### B. Standard OpenAI-Compatible HTTP API

Point any OpenAI-compatible client at `http://<host>:8001/v1` (`/v1/chat/completions`, `/v1/completions`, or Anthropic-compatible `/v1/messages`).

- **Logical route aliases** (`-auto`, `-loop`, `-max`, and `-best3` activate on `/v1/chat/completions`; `/v1/completions` and `/v1/messages` pass through `d=1`):
  - `qwen4-35b-a3b-auto` — adaptive default (recommended).
  - `qwen4-35b-a3b` — direct passthrough to the active backend.
  - `qwen4-35b-a3b-loop` — fast KV-hot two-pass self-check preserving caller thinking settings.
  - `qwen4-35b-a3b-max` — high-effort two-pass reasoning with guaranteed output headroom.
  - `qwen4-35b-a3b-best3` — parallel 3-candidate consensus synthesis (requires `stream: false` and non-multimodal input; otherwise falls back to `d=1`).
- **Optional request extensions:**
  - `task_hint` (JSON body): `"chat"`, `"coding"`, `"review"`, `"work"`, or `"watcher"`. Omit to let `-auto` classify. When sending `tools` on `-auto`, full thinking is preserved for `"coding"` and `"work"`, while `"review"` or an omitted hint routes to `effort="low"` unless you pass an explicit `reasoning_effort`.
  - `X-Shockwave-Verify` (HTTP header) or `verify_gate` (JSON body): `"off"`, `"gate0"` (schema/safety), `"gate1"` (pre-action tool gate), `"gate2"` (reply gate), or `"full"` (`gate0+gate1+gate2`). Optional effort header: `X-Shockwave-Verify-Effort` in `{"auto", "none", "low", "high"}`. Any unrecognized mode silently disables the gate (`"off"`). The gate runs on non-multimodal `/v1/chat/completions` requests with `tools` (defaults to `"off"` for `"coding"`/`"work"`, `"gate1"` for `"chat"`, and stays `"off"` for `"watcher"`/`"review"`).
  - `reasoning_effort` (JSON body): use only effort words returned by `GET /props`.
  - `reasoning_budget_tokens` (JSON body): pass a positive integer to cap thinking tokens, or omit the key to use the engine ceiling (`<= 0` is treated as unlimited by Basalt). Always set `max_tokens >= reasoning_budget_tokens + 4096` so Basalt's 4,096-token answer-room reserve does not clamp reasoning to 1 token (e.g., `max_tokens >= 4160` for budget `64`, `5120` for `1024`).
- **Response headers (emitted on single-pass `d=1` routes, not `-loop`/`-max`/`-best3`):** `X-Shockwave-Route`, `X-Shockwave-Temp`, `X-Shockwave-Effort`, `X-Shockwave-Gate`, plus `X-Shockwave-Model` (when available), `X-Shockwave-Gate-Ms` (non-streaming), and `X-Shockwave-Verify` (streaming).

### C. CLI

Pass `--url http://<host>:8001` **before** the subcommand when targeting a remote gateway:

```bash
python3 shockwave/mcp_server.py --cli status
python3 shockwave/mcp_server.py --cli ask "Summarize this module" --task-hint work --check
python3 shockwave/mcp_server.py --cli verify "Does this patch preserve thread safety?" --candidate "$(cat patch.diff)"
python3 shockwave/mcp_server.py --cli check path/to/file.py --intent "Verify input validation"
python3 shockwave/mcp_server.py --cli code "Fix edge case X" --repo-dir /abs/path/to/repo --test-cmd "pytest -q" --allowed-paths path/to/file.py
```

### D. Agent Mode: Shockwave Asks, You Answer, the Job Goes On

Over MCP: `shockwave_start` returns at once with a `job_id` and a `notify` command. Run `notify` in the background, then read `shockwave_result`. Answer questions or ask for changes with `shockwave_continue`, and use the new `job_id` it returns. From Python: `run_v16_pipeline(..., may_ask=True)` and `result["questions"]`.

Each question names the sentence, a concrete case, the readings, and the one that was built. If the built reading is wrong, continue the same job with your answer. Never treat a question as answered because the work is finished. Interface and limits: [docs/AGENT_MODE.md](docs/AGENT_MODE.md); complete program: [examples/agent_mode.py](examples/agent_mode.py).

## 3. Delegate Work Well

1. **Let `-auto` choose parameters.** Omit `temperature`, `reasoning_effort`, and `reasoning_budget_tokens` on `-auto` unless you have a measured task-specific reason to override them.
2. **Pass raw artifacts, not summaries.** Put the actual file, diff, traceback, or rubric in `context` or `code`.
3. **Scope `spark_code` tightly.** Always supply:
   - a concrete, deterministic `test_cmd` that exits `0` only on pass;
   - explicit `allowed_paths` limited to the files or directories the task should edit;
   - clear acceptance criteria and exact file paths in `task`.
4. **Verify behavior, not just syntax, after `spark_code` returns.** Inspect `files_written`, `trace_path`, and `git diff`, and run behavioral/runtime checks yourself before reporting success (a syntax or compile check can pass while runtime state drifts).
5. **Respect MCP and per-request timeouts; check state before retrying.** `spark_code`, `spark_check_code`, and large `spark_batch` calls can take minutes, and both the MCP host (`tools/call`) and `coding.py`/`client.py` default to 300 s timeouts. Launch slow calls in the background, fall back to a background HTTP client with an explicit socket timeout for long builds (remembering that direct `/v1/chat/completions` returns text, so your client owns file writes, tests, and iteration), and **never assume a timeout cancelled the backend job**: check `GET /health` (`scheduler.running`), `git status`, and traces before retrying.
6. **Batch homogeneous work.** Put shared instructions or reference text in `shared_context` and assign identical `"group"` labels in `spark_batch` to maximize KV-cache prefix reuse.

## 4. Multi-Turn Tool Loops and KV-Cache Discipline

1. **Keep the `tools` array byte-identical across turns.** On the final wrap-up turn, keep `tools` intact and set `tool_choice="none"` instead of stripping `tools`, so the prefix cache stays hot.
2. **Preserve reasoning across tool turns.** Echo `reasoning_content` back on assistant tool-call turns (`preserve_reasoning=True`) during multi-turn coding loops.
3. **Match temperature to chain length.** On `-auto`, omit `temperature` (the router applies `1.0` to multi-turn thinking-ON loops and `0.0` to short single-shot requests). On direct passthrough (`qwen4-35b-a3b`) or custom harnesses, pass `temperature=1.0` for multi-turn tool loops and long reasoning chains, and `0.0` for short single-shot answers or deterministic classifiers.
4. **Scale compaction to live context.** Trigger context relay/compaction at `75%` of `detect_max_context(base_url)` and clamp `max_tokens` to remaining context room.

## 5. Per-Model Settings (`shockwave_models.toml`)

1. **Respect `can_turn_thinking_off`.** On models where `can_turn_thinking_off = false` (such as `Mistral-5-Nano`), sending `enable_thinking=False` directly to the engine still produces thinking tokens; use `reasoning_effort="low"` with `reasoning_budget_tokens=64` (and `max_tokens >= 4160`) for minimal-thinking routing/classification (or `1024` / `max_tokens >= 5120` as a starting point for fast chat).
2. **Tune new models in TOML, not Python.** Add a `[models."<Name>"]` section to `shockwave/harness/shockwave_models.toml` with required keys `status`, `match`, `efforts`, and `can_turn_thinking_off`, any stage overrides, and at least one `[[models."<Name>".notes]]` entry (`added`, `trap`, `do`, `source`).
3. **Validate before using.**
   ```bash
   python3 shockwave/harness/model_settings.py
   python3 shockwave/harness/model_settings.py --resolve "<live-model-name>"
   ```

## 6. Safety Boundaries

- **File-write fence:** `spark_code` blocks `edit_file`/`write_file` outside `repo_dir`, outside `allowed_paths`, and on `.git/`, `.env*`, `.pem`, or `.key` paths.
- **Shell execution boundary:** `spark_code`'s `test_cmd` (and model-invoked `run_tests`) runs directly on the host with `shell=True` and is **not** inside the file-write fence (only portability checks and Tier-2 adversarial checks use `--network=none` Docker when the sandbox image is available). Run `spark_code` only in a trusted environment inside a clean git worktree or dedicated branch.
- **Verify hypotheses empirically:** Treat `spark_verify` and Tier-2 adversarial tests as hypotheses to confirm against real execution, not infallible oracles.
