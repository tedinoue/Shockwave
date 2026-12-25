# Older benchmark results: v16.2 to v16.5, Mistral-5 Nano, Exercism Polyglot

> **Newer results:** the 432-question exam was run again with version 0.21.1 on December 25, 2026. See [benchmarks/432](../benchmarks/432/README.md). This page is kept as it was written on December 22. It still speaks of a "Sign-Off", a final check by a second model that has been removed since, and its projections for v16.5 were never measured on the full exam.

All local results below were measured on a single desk-side **NVIDIA DGX Spark** running **Basalt** (`v0.10.0`) behind `shockwave/router.py` at **\$0.00 API cost**, graded offline on an idle machine with `auto336_grade.sh` / official Docker verifiers.

![Qwen4-35B-A3B vs. Mistral-5 Nano Benchmark Scorecard & v16.5 Best Guess](qwen4_vs_mistral5_benchmark_comparison.png)

---

## Read These Cautions First

Before drawing strong conclusions from any row below, keep five caveats in mind:

1. **Harness revisions differ across measured 432 columns.** Qwen4's full 432-item run (`390/432`) and Mistral-5's HumanEval+ run (`155/164`) executed on `v16.2` before a watcher-invocation bug was fixed (**watchers off**). Mistral-5's remaining 268 items (`244/268`: LCB, AIME, GPQA) executed on `v16.3.1` (**watchers on**).
2. **Targeted `v16.4`/`v16.5` checks are small-N (`N=7` Mistral, `N=6` Qwen4, `N=3` thinking-ON/OFF).** They validate speedups, rescues, and failure mechanisms—not full-432 statistical significance. All `v16.5` full-432 figures in the chart and tables are explicitly labeled **best-guess projections**, not full re-runs.
3. **Different quantization and context configurations.** These are practical single-DGX-Spark serving profiles, not weight-matched lab ablations:
   - **Qwen4-35B-A3B:** `MXFP8`, `1M` context, `kv fp16`, `dflash2`
   - **Mistral-5 Nano Preview:** `MXFP4` (`55.15 GiB`), `256K` context, `kv fp8`, `spec 4`
4. **Single-seed stochasticity at `temperature = 1.0`.** Individual items can flip between runs (e.g., `gpqa_full_110` passed in Qwen4's 432 run and missed in the 6-item slice; `gpqa_full_108` flipped under Mistral's `32K` MCQ cap). On HumanEval+, the paired gap (`155` vs `151`) has exact McNemar `p = 0.289`—not statistically significant in isolation.
5. **Public benchmark ceiling effects.** HumanEval+, LiveCodeBench v6, AIME 2025, and GPQA Diamond are public benchmarks. High scores confirm harness + model effectiveness on self-contained tasks, not guaranteed parity on multi-hour proprietary repositories.

---

## 1. Full 432-Item Unified Exam (Measured)

Both models entered through the same single benchmark-agnostic front door (`TIER_0_DIRECT` → `TIER_1_FAST` → `TIER_2_STANDARD` → `TIER_3_DEEP`), with `100%` (`228/228`) non-coding triage accuracy and `0` runner errors.

| Benchmark Suite | N | Qwen4-35B-A3B MXFP8 (`v16.2`) | Mistral-5 Nano MXFP4 (`v16.2`/`v16.3.1`) | Delta (Mistral − Qwen4) | Paired Union |
|---|---:|---:|---:|---:|---:|
| **AIME 2025** | 30 | `28 / 30` (`93.3%`, med `122.5s`) | **`30 / 30` (`100.0%`, med `385.5s`)** | **+6.7 pp (`+2`)** | `30 / 30` (`100.0%`) |
| **HumanEval+** | 164 | `151 / 164` (`92.1%`, med `114.6s`) | **`155 / 164` (`94.5%`, med `245.1s`)** | **+2.4 pp (`+4`)** | `157 / 164` (`95.7%`) |
| **LiveCodeBench v6** | 40 | **`36 / 40` (`90.0%`, med `468.1s`)** | **`36 / 40` (`90.0%`, med `642.8s`)** | `0.0 pp` (Tie) | `37 / 40` (`92.5%`) |
| **GPQA Diamond** | 198 | `175 / 198` (`88.4%`, med `38.6s`) | **`178 / 198` (`89.9%`, med `52.0s`)** | **+1.5 pp (`+3`)** | `187 / 198` (`94.4%`) |
| **Combined 432 Total** | **432** | **`390 / 432` (`90.28%`)** | **`399 / 432` (`92.36%`)** | **+2.08 pp (`+9`)** | — |

---

## 2. Targeted `v16.4` / `v16.5` Tuning Verification

### A. Mistral-5 Nano — 7-Item `v16.4` Budget & Structured-Verdict Check (`c=4`, `0` errors)

Applying per-stage thinking budgets (`8K` Turn 1, `16K` coding, `low` Phase 0 / Sign-Off, `32K` MCQ cap) + structured `submit_verdict` tool:

| Item | `v16.3.1` Baseline | `v16.4` Tuned | Speedup (Wall / Tokens) |
|---|---:|---:|---|
| `lcb_gate2_abc390_f` | `PASS` · `5,991s` · `201,840`t (`T3`) | **`PASS` · `881s` · `26,467`t** (`T2`, P0 R1 agreed) | **`6.8×` wall · `7.6×` tok** |
| `lcb_gate2_arc195_a` | `PASS` · `2,014s` · `17,786`t (`T1→T2`) | **`PASS` · `488s` · `5,917`t** (`T1`) | **`4.1×` wall · `3.0×` tok** |
| `lcb_gate2_arc191_a` | `PASS` · `3,932s` · `90,026`t | **`PASS` · `1,602s` · `36,005`t** | **`2.5×` wall · `2.5×` tok** |
| `lcb_gate2_arc194_e` | `PASS` · `2,139s` · `80,823`t | **`PASS` · `972s` · `35,187`t** | **`2.2×` wall · `2.3×` tok** |
| `lcb_gate2_abc388_a` | `PASS` · `41s` · `1,162`t | **`PASS` · `33s` · `813`t** | **`1.2×` wall · `1.4×` tok** |
| **Coding Subtotal (5)** | **`5/5` · `14,117s` · `391,637`t** | **`5/5` · `3,976s` · `104,389`t** | **`3.55×` wall · `3.75×` tok** |
| `gpqa_full_102` | `FAIL` · `2,385s` · `61,496`t | `FAIL` · `967s` · `32,825`t | `2.5×` wall (tail spin trimmed) |
| `gpqa_full_108` | `PASS` · `1,875s` · `54,755`t | `FAIL` · `797s` · `32,831`t | `2.4×` wall (confirms ~1/198 cap tradeoff) |

### B. Qwen4-35B-A3B — 6-Item `v16.5` Comparison Slice (`c=4`, `0` runner/watcher errors)

| Item | Old Qwen4 `v16.2` (watchers-off) | New Qwen4 `v16.5` (watchers-ON) | Speedup / Outcome |
|---|---:|---:|---|
| `lcb_gate2_arc194_e` | `FAIL` · `5,661.6s` · `225,758`t | **`PASS` (`42/42`) · `2,906.7s` · `145,313`t** | **RESCUED!** `1.95×` wall · `1.55×` tok |
| `lcb_gate2_arc194_b` | `PASS` · `2,678.0s` · `107,041`t | **`PASS` (`43/43`) · `1,538.6s` · `66,902`t** | **`1.74×` wall · `1.60×` tok** |
| `lcb_gate2_abc393_e` | `PASS` · `2,102.7s` · `40,570`t | **`PASS` (`43/43`) · `415.0s` · `15,480`t** | **`5.07×` wall · `2.62×` tok** |
| `he_direct_HumanEval_77` | `PASS` · `1,088.9s` · `16,218`t | **`PASS` · `269.9s` · `6,465`t** | **`4.03×` wall · `2.51×` tok** |
| **Coding Subtotal (4)** | **`3/4` · `11,531.2s` · `389,587`t** | **`4/4` · `5,130.2s` · `234,160`t** | **`+1` rescue · `2.25×` wall · `1.66×` tok** |
| `gpqa_full_076` | `PASS` · `1,400.5s` · `61,939`t | **`PASS` · `1,318.5s` · `61,509`t** | Confirms Qwen4 `61,440` MCQ cap |
| `gpqa_full_110` | `PASS` · `1,385.0s` · `61,903`t | `FAIL` · `81.4s` · `3,065`t | Short-think stochastic miss |

### C. Qwen4-35B-A3B — Paired Thinking-ON vs. Thinking-OFF First-Draft Check (`N=3`, `c=3`)

Tested whether disabling thinking (`enable_thinking=False, temperature=1.0`) on `coding.first_turn` speeds up small one-file tasks (`HumanEval_47`, `HumanEval_77`, `HumanEval_124`):

| Arm | Pass Rate | Batch Wall | Sum Wall | Total Tokens | Turn-1 Sum Wall |
|---|---:|---:|---:|---:|---:|
| **Arm A: `first_turn thinking=ON` (`effort=low`)** | **`3 / 3` (`100%`)** | **`149.7s`** | `333.8s` | `17,192` | `22.4s` (`3.4–14.0s`) |
| **Arm B: `first_turn thinking=OFF`** | `2 / 3` (`66.7%`, `HE_124 FAIL`) | `389.1s` (`2.6×` slower) | `543.1s` | `17,121` | `30.5s` |

**Verdict:** Ruled out. With `effort=low`, Turn 1 is already cheap (`3–14s`), whereas turning thinking off regressed `HumanEval_124` and triggered Sign-Off rework on `HumanEval_77`. Keep `coding.first_turn` thinking ON.

---

## 3. Exercism Polyglot (225 Multi-Language Problems)

> **Not rerun with the latest version.** These results are from December 14 to 22, 2026, and earlier versions of Shockwave. We have not repeated the test with 0.21.1.

> **Harness scope:** Polyglot 225 ran on Shockwave's lean Tier-1 prospective tool loop (`tier1_runner.py`, `4` Docker test runs max) **without** Phase 0 spec alignment, Stage 0.5 spikes, cached Critic/Mentor watchers, or Cold Independent Sign-Off—because Exercism already supplies a live hidden Docker test suite. Mistral-5 used our `v16.5` `shockwave_models.toml` budgets (`8K` Turn 1 `low`, `16K` Turn 2+ `high`, `temp = 1.0`, `verify_gate = "off"`), whereas Qwen4's Dec 14 run used `temp = 0.5` and `32K` on every turn (so the `-58.5%` token drop reflects both `v16.5` tuning and the model).

> **Corrected on December 25, 2026.** Qwen4 has 208 of 225, not 210. In two answers (`grade-school` and `zipper` in JavaScript) the model had read the hidden test file with its own code. We count them as failed, and the table and the numbers below are recalculated. The picture still shows the old 210. Also, 97 of the 225 Qwen4 exercises were continued from an earlier step, after we removed limits that mostly cut off long test output. [Details and results of others](../benchmarks/432/COMPARISON.md#polyglot).

![Mistral-5 Nano MXFP4 Complete Scorecard](mistral5_nano_shockwave_scorecard.png)

| Language | N | Mistral-5 (`v16.5`, `c=8`) | Qwen4 (`Dec 14`, `c=12`) | Delta |
|---|---:|---:|---:|---:|
| **C++** | 26 | **`26 / 26` (`100.0%`)** | `26 / 26` (`100.0%`) | `0` |
| **JavaScript** | 49 | **`48 / 49` (`98.0%`)** | `46 / 49` (`93.9%`) | **`+2` (`+4.1 pp`)** |
| **Python** | 34 | `33 / 34` (`97.1%`) | `34 / 34` (`100.0%`) | `-1` |
| **Rust** | 30 | **`29 / 30` (`96.7%`)** | `24 / 30` (`80.0%`) | **`+5` (`+16.7 pp`)** |
| **Java** | 47 | **`44 / 47` (`93.6%`)** | `42 / 47` (`89.4%`) | **`+2` (`+4.2 pp`)** |
| **Go** | 39 | `36 / 39` (`92.3%`) | `36 / 39` (`92.3%`) | `0` |
| **Total (Pass@4)** | **225** | **`216 / 225` (`96.0%`)** | **`208 / 225` (`92.4%`)** | **`+8` (`+3.6 pp`)** |

- **Pass@K curve (225):** Mistral-5 Pass@1 `29.3%` (`66`), **Pass@2 `75.1%` (`169`)**, Pass@3 `90.7%` (`204`), Pass@4 **`96.0%` (`216`)** vs. Qwen4 Pass@1 `15.1%`, Pass@2 `57.3%`, Pass@3 `83.1%`, Pass@4 `92.4%`.
- **Paired complementarity:** `both_pass = 201`, `mistral_only = 15`, `qwen_only = 7`, `both_fail = 2` (`java/hangman`, `java/rational-numbers`), **Union = `223 / 225` (`99.1%`)**, exact McNemar `p = 0.134`.
- **Throughput & latency (`c=8`, `2h 22m 52s` total wall, `0` errors):** `1,266,238` total tokens (`-58.5%` vs. Qwen4 `3,054,072`), median wall `228.0s` (`323.2s` Qwen4), mean `2.05` test runs, Turn TTFT median `1,441 ms` (`p90 = 2,679 ms`, `n=1,683` turns), `tg` median `19.7 tok/s/stream` (`~157 tok/s` aggregate), `47–50 GiB` RAM free, `0` swap growth.

---

## 4. Practical Pros & Cons

- **Mistral-5 Nano MXFP4:** Highest accuracy across AIME (`30/30`), HumanEval+ (`94.5%`), and GPQA (`89.9%`); `v16.4/v16.5` budgets cut coding wall `3.55×` with zero observed coding loss. Tradeoffs: `256K` `kv fp8` context ceiling, slower uncapped turns, no true thinking-OFF switch, and MCQ tail spin past 32K.
- **Qwen4-35B-A3B MXFP8:** `1M` `kv fp16` context window, faster raw median latency, long MCQ thinking pays (`9/13` past 32K), strong `v16.5` coding ceiling (`4/4`, `arc194_e` rescued), and a real `none` (thinking-OFF) switch for non-coding paths. Tradeoffs: ~2 pp behind Mistral-5 overall, needs `50K/100K` whole-task guardrails to prevent >200K loops, and Sign-Off overhead is turn-driven rather than thinking-driven.
- **Complementarity:** Their errors differ (`HE+` union `95.7%`, `LCB` union `92.5%`, `GPQA` union `94.4%`).
