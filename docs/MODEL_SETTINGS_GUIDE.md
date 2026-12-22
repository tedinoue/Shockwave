# Tuning Shockwave: Per-Model Settings Guide (`shockwave_models.toml`)

Shockwave `v16.5` moves all model-specific inference knobs—thinking budgets, effort levels, sign-off turn limits, and whole-task runaway caps—out of Python code and into a single human-readable file:

```text
shockwave/harness/shockwave_models.toml
```

Edit it freely. Shockwave reads and strictly validates this file at task start, detects which model your local server actually has loaded, and applies that model's settings automatically.

---

## 1. How Auto-Detection Works

At task start, `shockwave/harness/model_settings.py` calls `load_active_profile(base_url)`:

1. **Queries `GET <base_url>/props` first** (served live by `shockwave/router.py` from the backend's loaded model). Example response:
   ```json
   {
     "model_alias": "Qwen4-35B-A3B-MXFP8",
     "reasoning": {
       "supported_efforts": ["xhigh", "high", "low", "none"],
       "default_effort": "high"
     }
   }
   ```
2. **Falls back to `/v1/models`** on the router and companion backend (`:8091`) if `/props` is unavailable.
3. **Matches `model_alias`** against each `[models."<Name>"]` entry's glob pattern (`match = "Mistral-5-Nano*"`, `match = "Qwen4-35B-A3B*"`, etc.) and merges that model's overrides over `[untested]`.
4. **Falls back safely to `[untested]`** for any new or unrecognized model, mapping each requested effort word to the nearest effort listed in the engine's `supported_efforts`.

> **Important tip for Basalt / local packs:** If a model pack has no embedded model name, Basalt may report a generic alias like `"ckpt"`, which will miss your `match` pattern and fall back to `[untested]`. Pass `--alias <Model-Name>` when starting your backend (e.g., `--alias Qwen4-35B-A3B-MXFP8`) and verify with `curl -s http://127.0.0.1:8001/props`.

Validate your edits any time with:

```bash
python3 shockwave/harness/model_settings.py
```

---

## 2. File Structure & Every Setting Explained

Every model section inherits defaults from `[untested]` and overrides only what differs.

### Model Identity & Capabilities

```toml
[models."Qwen4-35B-A3B"]
status = "from one older run, 2026-12-21"
match  = "Qwen4-35B-A3B*"
efforts = ["low", "high", "xhigh"]
can_turn_thinking_off = true
```

| Field | Meaning |
|---|---|
| `status` | Free-text provenance label reminding readers how well-tested these numbers are. |
| `match` | Case-insensitive glob matched against the engine's `model_alias`. |
| `efforts` | Exact list of effort strings the model accepts (excluding `"none"`/`"off"`). The validator refuses any effort word outside this list so silent downgrades (e.g., `"medium"` silently becoming `"high"`) cannot slip in. |
| `can_turn_thinking_off` | `true` if the model supports `enable_thinking = false` / `effort = "none"`. If `false`, any row requesting `thinking = "off"` is **refused at load time** so the engine cannot quietly fall back to `"low"`. |

### Direct-Mode Rows (`TIER_0_DIRECT` — Non-Coding Pass-Through)

| Key | Used For | Tuning Guidance |
|---|---|---|
| `direct.multiple_choice` | Multiple-choice science/reasoning (e.g., GPQA Diamond) | **Model-dependent!** On Mistral-5 Nano, thinking past `32,768` tokens on MCQ was mostly spin (`1/7` accuracy on the slowest runs), so `think = 32768` saves ~60m for ~1 item/198. On Qwen4-35B-A3B, long MCQ thinking paid off (`9/13` right past `32K`), so Qwen4 keeps `think = 61440`. |
| `direct.hard_math` | Competition math (e.g., AIME) | Keep generous (`61440` at top effort `max`/`xhigh`). Do not copy MCQ caps over to math. |
| `direct.general` | Everyday questions & general prompts | Moderate effort (`high`, `16384`) keeps latency low without starving reasoning. |

### Coding-Mode Rows (`TIER_1_FAST`, `TIER_2_STANDARD`, `TIER_3_DEEP`)

Each row accepts `{ thinking = "on"|"off", effort = "<word>", think = <int>, turns = <int> }`:

| Key | Stage | What Tweaking It Does |
|---|---|---|
| `coding.triage` | Initial 1-call complexity classifier | Keep tiny (`effort = "low", think = 512`). Higher budgets add latency with no routing benefit. |
| `coding.plan` | Phase 0 spec & test-plan alignment (`TIER_2` / `TIER_3`) | `effort = "low", think = 4096` prevents multi-minute spec-committee stalls (cut `abc390_f` Phase 0 from 80m to <5m). |
| `coding.first_turn` | Worker's Turn 1 | `effort = "low", think = 8192` stops Turn-1 monologue cutoffs while letting the model explore/write immediately. **Caution:** Do not set `thinking = "off"` on Qwen4—paired testing showed `thinking = "off"` hurt both accuracy (`2/3` vs `3/3`) and wall time (`2.6×` slower due to Sign-Off rework). |
| `coding.small_task` | `TIER_1_FAST` coding turns (Turn 2+) | `effort = "low", think = 16384` keeps simple single-file tasks fast (`30–90s`). |
| `coding.medium_task` | `TIER_2_STANDARD` coding turns (Turn 2+) | `effort = "high", think = 16384` gives deep reasoning without runaway 30K-token stalls. |
| `coding.large_task` | `TIER_3_DEEP` coding turns (Turn 2+) | Top effort (`max` or `xhigh`), `think = 24576`. |
| `coding.watcher` | Between-turns cached Critic & Mentor forks | `effort = "low", think = 4096` keeps advisory checks under ~30s while reusing the warm KV prefix. |
| `coding.signoff_small` / `medium` / `large` | Cold independent Sign-Off verifier | Uses both `think` (`4096`) and `turns` (`3` / `6` / `8`). On Qwen4, Sign-Off latency is driven by test rounds rather than thinking tokens—shorten `turns` to speed it up. |

### Whole-Task Guardrails (`whole_task`)

```toml
[untested.whole_task]
fresh_start_at  = 50000
write_answer_at = 100000
```

- **`fresh_start_at` (`50,000`):** Once a coding task accumulates this many output tokens without finishing, Shockwave triggers a clean context relay (preserving settled facts and workspace state while dropping stale reasoning).
- **`write_answer_at` (`100,000`):** Hard ceiling instructing the worker to stop exploring and write its best verified solution. Prevents runaway >200K-token loops where a model never writes a deliverable.

---

## 3. Built-In Safety Guardrails & Engine Traps

The loader (`model_settings.py`) intentionally **refuses to start** on dangerous configs:

1. **`think <= 0` is refused:** Basalt interprets `reasoning_budget_tokens = 0` as **unlimited**, not off. To disable thinking, write `thinking = "off"`.
2. **Answer-room padding (`+4,096`):** Basalt reserves `4,096` tokens of `max_tokens` for the final answer. Shockwave automatically sets `max_tokens = max(max_tokens, think + 4096)` so a `4096` thinking budget never starves the reply.
3. **Explicit temperature when thinking is off:** The router defaults to `temperature = 0.0` when thinking is off unless the caller passes a temperature. Shockwave explicitly sends `temperature = 1.0` whenever `enable_thinking = False`.
4. **Notes are mandatory (`[[notes]]`):** Every model section (and the top-level global group) must include at least one `[[notes]]` entry with all four fields:
   - `added`: date (`YYYY-MM-DD`)
   - `trap`: what goes wrong if you change or ignore this
   - `do`: what to do instead
   - `source`: how we know (specific run, live check, or engine code)

   When a tuning run teaches you something new about a model, add a note the same day—and delete notes once they stop being true.

---

## 4. Adding a New Model

1. Load the model on your backend and check its reported alias and efforts:
   ```bash
   curl -s http://127.0.0.1:8001/props
   ```
2. Add a `[models."<ShortName>"]` block in `shockwave/harness/shockwave_models.toml` with `status`, `match`, `efforts`, `can_turn_thinking_off`, any overrides over `[untested]`, and at least one `[[models."<ShortName>".notes]]` entry.
3. Validate:
   ```bash
   python3 shockwave/harness/model_settings.py
   ```
4. Run a small 4–7 item targeted smoke before committing to a full benchmark sweep, and record what you observed directly in `[[notes]]`.
