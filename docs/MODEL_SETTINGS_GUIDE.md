# Tuning Shockwave: Per-Model Settings Guide (`shockwave_models.toml`)

All model-specific settings of Shockwave (thinking budgets, effort levels, limits for a whole task) are in one readable file:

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
| `direct.other` | Maths and every other question without choices (e.g., AIME) | Keep generous (`61440` at the top effort, `max` or `xhigh`). Do not copy multiple-choice caps over to maths. (Up to v16.6 there was a separate `hard_math` row, which no code read.) |

### Coding-Mode Rows (`TIER_1_FAST`, `TIER_2_STANDARD`, `TIER_3_DEEP`)

Each row accepts `{ thinking = "on"|"off", effort = "<word>", think = <int>, turns = <int> }`:

| Key | Stage | What Tweaking It Does |
|---|---|---|
| `coding.sorting` | Initial 1-call complexity classifier | Keep tiny: thinking off, or `effort = "low", think = 64` for models that cannot turn it off. Higher budgets add latency with no routing benefit. |
| `coding.planning` | Phase 0 spec & test-plan alignment (`TIER_2` / `TIER_3`) | `effort = "low", think = 8192` prevents multi-minute planning stalls (cut `abc390_f` Phase 0 from 80m to <5m). |
| `coding.first_turn` | Worker's Turn 1 | `effort = "low", think = 8192` stops Turn-1 monologue cutoffs while letting the model explore/write immediately. **Caution:** Do not set `thinking = "off"` on Qwen4—paired testing showed `thinking = "off"` hurt both accuracy (`2/3` vs `3/3`) and wall time (`2.6×` slower). |
| `coding.small_task` | `TIER_1_FAST` coding turns (Turn 2+) | `effort = "low", think = 16384` keeps simple single-file tasks fast (`30–90s`). |
| `coding.medium_task` | `TIER_2_STANDARD` coding turns (Turn 2+) | `effort = "high", think = 16384` gives deep reasoning without runaway 30K-token stalls. |
| `coding.large_task` | `TIER_3_DEEP` coding turns (Turn 2+) | `effort = "high", think = 24576`. Some models have their own value here. |
| `coding.watchers` | Between-turns cached Critic & Mentor forks | `think = 4096` keeps these checks short. They run at the coder's own effort, whatever this row says, so that the engine can reuse the coder's conversation. |

### Limits for a Whole Task (`limits`)

```toml
[untested.limits]
fresh_start_at         = 50000
mentor_after_thinking  = 50000
justify_within_minutes = 60
test_seconds           = 120
```

- **`fresh_start_at`:** when the coder has thought this many tokens and there is still no answer file, it writes notes and starts again with a clean memory. Settled facts and files stay.
- **`mentor_after_thinking`:** when the coder has thought this many tokens since the mentor last looked, the mentor looks again. After two new approaches in a row have failed, it ends the run.
- **`justify_within_minutes`:** from this minute on, a run without a method it can justify is told to wrap up. The mentor has to say so twice in a row.
- **`test_seconds`:** the longest time one of the coder's own tests may run.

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
