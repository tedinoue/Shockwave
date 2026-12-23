# Shockwave

**Turning local open-weight models into fast, reliable daily coding and reasoning partners at \$0 API cost.**

Shockwave is an adaptive OpenAI-compatible inference router, unified 4-tier coding harness (`v16.5`), and validated per-model settings system built for local models such as **Mistral-5 Nano** and **Qwen4-35B-A3B** running on **Basalt** (or any OpenAI-compatible local backend, e.g., on a single NVIDIA DGX Spark).

Ask a local 35B model to solve hard multi-language programming tasks blind in a single pass, and it clears fewer than 20% of them. Put the exact same weights inside Shockwave, and Qwen4-35B-A3B solves **93.3% (210 / 225)** of Exercism's Polyglot benchmark—including **100% on Python (34/34)** and **100% on C++ (26/26)**—and **90.3% (390 / 432)** on a unified 432-item exam spanning coding, graduate science, and competition math, while **Mistral-5 Nano MXFP4** reaches **92.4% (399 / 432)** including **30/30 on AIME 2025**.

---

## What's New in `v16.5`

- **Single benchmark-agnostic 4-tier front door (`shockwave/harness/`):** Automatic 1-call triage routes every prompt into `TIER_0_DIRECT` (non-coding pass-through), `TIER_1_FAST` (single-file coding + cold Sign-Off), `TIER_2_STANDARD` (compact Phase 0 spec alignment + cached Critic/Mentor watchers + Sign-Off), or `TIER_3_DEEP` (full 4-stage team pipeline with Phase 0.5 empirical spikes and 200K/50K context relays), with dynamic upward escalation when a task proves harder than expected.
- **Per-model settings table (`shockwave/harness/shockwave_models.toml`):** All model-specific thinking budgets, effort tiers, Sign-Off turn caps, whole-task runaway limits (`50K` relay / `100K` write-answer), and empirical `[[notes]]` live in one editable, strictly validated TOML file—auto-selected from the router's live `GET /props` endpoint.
  - See **[docs/MODEL_SETTINGS_GUIDE.md](docs/MODEL_SETTINGS_GUIDE.md)** for full tweaking instructions, safety guardrails, and how to add new models.
- **Agent usage guide ([AGENTS.md](AGENTS.md)):** Concise operating manual for coding agents (Claude Code, Codex, Antigravity, MCP/HTTP/CLI callers) covering endpoints, route aliases, timeouts, KV-cache rules, and safety boundaries.
- **Live `GET /props` model reporting (`shockwave/router.py`):** Reads the backend's active model alias and `supported_efforts` on every request so Shockwave follows model swaps without restarting the router.

---

## Benchmark Comparisons (Qwen4-35B-A3B vs. Mistral-5 Nano)

### What Each Benchmark Actually Tests

Not all coding benchmarks measure everyday software engineering. Before reading the scores below, here is where each suite sits on the realism spectrum:

| Suite | What It Measures | How Close to Day-to-Day Engineering? |
|---|---|---|
| **HumanEval+** (164) | Isolated single-function Python puzzles | **Below day-to-day.** No multi-file layout, compiler, or build system; catches basic spec-reading and edge-case bugs. |
| **LiveCodeBench v6** (40) | Competitive-programming math & algorithms | **Orthogonal to day-to-day.** High-difficulty algorithmic stress test (AtCoder/LeetCode Hard), rare in routine engineering. |
| **Exercism Polyglot** (225) | Multi-file modules across 6 languages (`Python`, `JS`, `Go`, `Rust`, `Java`, `C++`) with real compilers & test suites | **Closest to everyday module-level work.** Real build configs (`CMakeLists.txt`, `Cargo.toml`, `build.gradle`), sibling source files, and iterative edit → compile → test → fix loops. Still cleaner than a 50-file legacy repo with external services. |
| **Terminal-Bench 4.1** | Multi-hour frontier stress tests (PDE solvers, Lean 4 proofs, live Kafka SLA debugging, unprovided regulatory specs) | **Far beyond day-to-day.** Deliberately adversarial frontier tests; great for exposing deep harness weaknesses (driving Phase 0 specs, Spikes, and Cold Sign-Off), not typical daily tasks. |
| **AIME 2025 / GPQA Diamond** | Competition math (30) & PhD science MCQ (198) | **Non-coding reasoning.** Tests whether the unified front door preserves pure reasoning without coding-harness overhead. |

All local numbers below were measured on a single desk-side **NVIDIA DGX Spark** running **Basalt** at **\$0.00 API cost**.

![Qwen4-35B-A3B vs. Mistral-5 Nano Benchmark Scorecard & v16.5 Best Guess](docs/qwen4_vs_mistral5_benchmark_comparison.png)

### 1. 432-Item Unified Exam (Measured)

| Benchmark Suite | N | Qwen4-35B-A3B MXFP8 (`v16.2`) | Mistral-5 Nano MXFP4 (`v16.2`/`v16.3.1`) | Delta |
|---|---:|---:|---:|---:|
| **AIME 2025** (competition math) | 30 | 28 / 30 (`93.3%`) | **30 / 30 (`100.0%`)** | +6.7 pp (`+2`) |
| **HumanEval+** (single-file Python) | 164 | 151 / 164 (`92.1%`) | **155 / 164 (`94.5%`)** | +2.4 pp (`+4`) |
| **LiveCodeBench v6** (hard algorithmic) | 40 | **36 / 40 (`90.0%`)** | **36 / 40 (`90.0%`)** | Tie (`0.0 pp`) |
| **GPQA Diamond** (graduate science) | 198 | 175 / 198 (`88.4%`) | **178 / 198 (`89.9%`)** | +1.5 pp (`+3`) |
| **Combined 432-Item Total** | **432** | **390 / 432 (`90.28%`)** | **399 / 432 (`92.36%`)** | **+2.08 pp (`+9`)** |

### 2. Targeted `v16.4` / `v16.5` Tuning Speedups (Small-N Verification)

- **Mistral-5 Nano (`v16.4`, 5 hard LCB items + 2 tail GPQA items):** **`5 / 5` coding PASS** at **`3.55×` faster wall time** (`14,117s → 3,976s`) and **`3.75×` fewer tokens** (`391,637 → 104,389`).
- **Qwen4-35B-A3B (`v16.5`, 4 hard coding items + 2 GPQA items):** **`4 / 4` coding PASS**—**rescued `lcb_gate2_arc194_e`** (`v16.2` FAIL → `42/42` PASS) while cutting coding wall time **`2.25×`** (`11,531s → 5,130s`) and tokens **`1.66×`**.
- **Qwen4 paired thinking-ON vs. thinking-OFF first-draft check (`N=3`):** Turning thinking off on Turn 1 hurt **both** accuracy (`2/3` vs `3/3`) and speed (`2.6×` slower batch wall). Keep `coding.first_turn` thinking ON (`effort=low`).

> **Cautions (read [docs/BENCHMARKS.md](docs/BENCHMARKS.md) for full details):**
> - Qwen4's full 432 run (`390/432`) and Mistral-5's HumanEval+ (`155/164`) ran on `v16.2` before a watcher-invocation bug was fixed (watchers off); Mistral-5's remaining 268 items ran on `v16.3.1` (watchers on).
> - Targeted `v16.4`/`v16.5` slices are small-N (`N=7`, `N=6`, `N=3`); projected `v16.5` 432 totals in the chart are best-guess estimates, not full re-runs.
> - Qwen4 (`MXFP8`, `1M` ctx, `kv fp16`) and Mistral-5 (`MXFP4`, `256K` ctx, `kv fp8`) reflect practical single-Spark serving setups, not weight-matched lab ablations.
> - Single-seed runs at `temperature = 1.0` exhibit item-level variance (e.g., `gpqa_full_110` flipped between runs; HE+ `155` vs `151` is McNemar `p = 0.289`).

### 3. Exercism Polyglot (225 Multi-Language Problems: C++, Go, Java, JS, Python, Rust)

> **Note on harness scope:** Polyglot 225 did **not** even use Shockwave's advanced `v16` team features (Phase 0 spec gate, Stage 0.5 spikes, cached Critic/Mentor watchers, or Cold Independent Sign-Off). Because Exercism already supplies a live hidden Docker test suite, both models ran on Shockwave's lean Tier-1 prospective tool loop (read-only repo exploration, structured `write_file`, full compiler/test output, `4` test runs max) — with Mistral-5 using our `v16.5` `shockwave_models.toml` budgets (`8K` Turn 1 `low`, `16K` Turn 2+ `high`).

| Configuration | Pass@2 | Final (Pass@4) | Problems Solved | Key Difference |
|---|---:|---:|---:|---|
| Blind single-shot baseline (Qwen4) | — | 18.5% | 29 / 157 | Single write without sibling files or compiler feedback (Aider 1st-pass: 21.8%, 49/225) |
| Standard two-pass harness (Aider, Qwen4) | 68.0% | 68.0% | 153 / 225 | Two edit-and-test attempts with single-file focus |
| Repo tools + 4 test rounds (bare control, Qwen4) | — | 89.8% | 202 / 225 | Read-only repo tools, structured edits, full compiler/test logs, neutral prompt |
| Shockwave Tier-1 loop (Qwen4 MXFP8, Dec 14) | 57.3% | 93.3% | 210 / 225 | Prospective framing + repo tools (`3.05M` tokens) |
| **Shockwave Tier-1 + `v16.5` budgets (Mistral-5 MXFP4)** | **75.1%** | **96.0%** | **216 / 225** | Same Tier-1 loop + `v16.5` budgets (`1.27M` tokens, `-58.5%`; `2h 23m` at `c=8`, `0` errors) |

**Per-language breakdown (Mistral-5 `v16.5` vs. Qwen4 Dec 14):**
- **C++:** `26/26` (`100.0%`) vs. `26/26` (`100.0%`)
- **JavaScript:** `48/49` (`98.0%`) vs. `48/49` (`98.0%`)
- **Python:** `33/34` (`97.1%`) vs. `34/34` (`100.0%`)
- **Rust:** **`29/30` (`96.7%`)** vs. `24/30` (`80.0%`) (**`+16.7 pp`**)
- **Java:** **`44/47` (`93.6%`)** vs. `42/47` (`89.4%`)
- **Go:** `36/39` (`92.3%`) vs. `36/39` (`92.3%`)
- **Paired Union:** **`223 / 225` (`99.1%`)** (`both_pass=203`, `mistral_only=13`, `qwen_only=7`, `both_fail=2`, exact McNemar `p = 0.263`).

![Mistral-5 Nano MXFP4 Complete Scorecard](docs/mistral5_nano_shockwave_scorecard.png)

---

## Architecture

```text
shockwave/
├── router.py                        # OpenAI-compatible HTTP router (:8001) with hybrid chain-length
│                                    # temperature routing, live GET /props loaded-model detection,
│                                    # X-Shockwave-* audit headers, and per-query trace logging
├── action_gate.py                   # Optional pre-action/pre-reply gate (exempts coding/work by default)
├── client.py                        # Zero-dependency SSE streaming & parallel batch client
├── coding.py                        # Prospective multi-turn coding controller (repo/edit/test loop)
├── mcp_server.py                    # FastMCP server + CLI exposing ask, batch, verify, check_code, code
└── harness/                         # Unified v16.5 4-tier coding harness & per-model settings
    ├── shockwave_models.toml        # Editable, validated per-model settings & empirical [[notes]]
    ├── model_settings.py            # Strict TOML validator + live /props auto-detection
    ├── task_triage.py               # 1-call 4-tier complexity triage (TIER_0 -> TIER_3)
    ├── phase0_spec_gate.py          # 3-way spec/test alignment gate + Stage 0.5 empirical spikes
    ├── partner_runner.py            # Cold independent Sign-Off verifier & bounded Partner helper
    ├── cached_reviewer.py           # Full-prefix KV-cached Critic & Mentor watchers
    ├── epoch_compactor.py           # Pinned-ledger context relay compactor (50K/200K seams)
    ├── second_brain_gate.py         # Advisory gating & cadence controller
    ├── deterministic_baseline_a2.py # Deterministic progress & stall signals
    └── tbench_shockwave_agent_v16.py# Full 4-stage team agent & dynamic upward escalation
docs/
├── MODEL_SETTINGS_GUIDE.md          # Detailed tweaking guide for shockwave_models.toml
├── BENCHMARKS.md                    # Full Qwen4 vs. Mistral-5 tables, pros/cons, and cautions
└── qwen4_vs_mistral5_benchmark_comparison.png
tests/
├── test_coding.py                   # Unit & regression tests for the coding controller
├── test_router.py                   # Unit & regression tests for router & action gate
└── harness/                         # 41 unit tests covering v16.5 settings, triage, Phase 0, watchers, relays
```

---

## Quickstart

### 1. Start the Shockwave Router

Point `shockwave/router.py` at your local Basalt (or OpenAI-compatible) inference server (default backend `http://127.0.0.1:8091`):

```bash
python3 shockwave/router.py \
  --host 0.0.0.0 \
  --port 8001 \
  --backends http://127.0.0.1:8091
```

Verify health and active model detection:

```bash
curl -s http://127.0.0.1:8001/health
curl -s http://127.0.0.1:8001/props
```

### 2. Validate or Tweak Per-Model Settings

Edit `shockwave/harness/shockwave_models.toml` (see [docs/MODEL_SETTINGS_GUIDE.md](docs/MODEL_SETTINGS_GUIDE.md)) and validate your changes:

```bash
python3 shockwave/harness/model_settings.py
```

### 3. Use the Client or Coding Controller

```bash
export SHOCKWAVE_URL=http://127.0.0.1:8001
```

```python
from shockwave.coding import run_coding_task

result = run_coding_task(
    task="Fix the edge case in parser.py where empty lines raise IndexError.",
    repo_dir="/path/to/repo",
    test_cmd="pytest tests/test_parser.py",
    max_turns=8,
    max_test_runs=4,
    verify=True,
)
print(result["passed"], result["files_written"])
```

### 4. Run All Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Acknowledgments

- `shockwave/router.py` builds on the upstream router from [`bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark`](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark) and runs against **Basalt** on a single NVIDIA DGX Spark.

## License

MIT License — see [LICENSE](LICENSE).
