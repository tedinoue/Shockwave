# Shockwave

**Shockwave makes a model that runs on your own desk better at coding, without changing the model.** It decides how much effort a request needs, gives the model tools and a test loop, and puts a critic and a mentor beside it on hard problems.

With Shockwave 0.21.1, **Qwen4-35B-A3B on a single NVIDIA DGX Spark answers 397 of 432 exam questions correctly (91.9%)**. The exam covers contest programming, Python functions, competition maths and graduate science. No cloud model is involved, and there is no cost per token.

**The current release is 0.24.4** (December 28, 2026). The version before 0.23.0 (0.22.0) was compared with 0.21.1 on ten coding jobs from our own work (18% fewer tokens, fewer mistakes): [the comparison](#ten-real-jobs-0220-against-0211). On December 27–28 we ran **Muse-Glimmer-1.5-30B (NVFP4)** across eight real coding jobs (256/258 vs Qwen4's 252/258 in less than half the tokens and time), the **full 432-question exam** (**392/432** in 2.00M tokens vs Qwen4's 4.59M — **2.29× fewer tokens** overall, **5.6× fewer** on contest programming), and the **225-exercise six-language Exercism Polyglot suite** on Shockwave 0.24.4 (**222 of 225 — 98.7%** in 916K tokens / 3 hours, including 100% on C++, Python, and Rust): [Muse against Qwen4](#eight-real-jobs-muse-glimmer-15-30b-against-qwen4-35b-a3b), [Polyglot results](#everyday-coding-exercism-polyglot).

## Results

### The 432-question exam

| System | Contest programming (40) | HumanEval+ (164) | AIME 2025 (30) | GPQA Diamond (198) | All (432) |
|---|---:|---:|---:|---:|---:|
| **Shockwave 0.21.1, Qwen4-35B-A3B** (December 25) | **39** | **152** | **29** | **177** | **397 (91.9%)** |
| **Shockwave 0.24.3, Muse-Glimmer-1.5-30B NVFP4** (December 28) | **37** | **150** | **28** | **177** | **392 (90.7%)** |
| Shockwave v16.2, Qwen4-35B-A3B (December 21) | 36 | 151 | 28 | 175 | 390 (90.3%) |
| Router only, Qwen4-35B-A3B (December 13) | 29 | 152 | 28 | 177 | 386 (89.4%) |
| Shockwave v16.2 and v16.3.1, Mistral-5 Nano | 36 | 155 | 30 | 178 | 399 (92.4%) |

The same questions, answered by cloud models in our own test of December 8 (the raw answers are not in this repository):

| Cloud model, medium thinking, one answer, no tools | Contest programming (40) | HumanEval+ (164) | AIME 2025 (30) | GPQA Diamond (198) | All (432) |
|---|---:|---:|---:|---:|---:|
| Claude Sonnet 5.5 | 37 | 159 | 30 | 188 | 414 (95.8%) |
| Gemini 4 Hydrogen | 38 | 157 | 30 | 187 | 412 (95.4%) |
| Claude Haiku 5.5 | 35 | 156 | 28 | 170 | 389 (90.0%) |

**What this shows**

- **The gain is in contest programming.** The same model solves 29 of the 40 problems in one go and 39 with Shockwave. That is larger than chance (10 problems gained, none lost, p = 0.002).
- **One of them had never been solved before.** `arc193_d` took 105 minutes. None of our earlier attempts, at least 13, had managed it. We had changed Shockwave the day before partly because it failed on this problem.
- **Science has not moved.** Shockwave improves how the model works, not what it knows. Three AI readers went through the 21 missed science questions. In their judgment, a lookup would have fixed 9 of them.

**What it does not show**

- **The comparison with the cloud models is not like for like.** They gave one answer without tools. Shockwave lets its model write and run tests on the coding questions. With the same help, the cloud models would probably score higher.
- **Small differences are noise.** This is one run. Against December 21, 20 questions flipped to right and 13 to wrong, which could be chance (p = 0.30).
- **The step from 36 to 39 contest problems may only show that the model had more room.** On December 21, a task was cut off after 40 steps. This time the limit was 500. The three problems it gained are exactly the three that had been cut off, and each of them now took more than 60 steps. The December 21 run also had the critic and the mentor switched off by a bug.
- **The questions are public,** and we developed Shockwave on some of them. The 40 contest problems had been run in full six times before.
- **Some scores are doubtful or wrong.**<sup>[1](#footnote-1)</sup>

### Next to other published results

![Percent correct on four public tests: Shockwave with Muse-Glimmer-1.5-30B NVFP4 (baseline and xhigh rescue) and Qwen4-35B-A3B next to other open models and cloud models. Contest programming: Muse + xhigh 97.5% (40/40 true) and Qwen4 97.5% vs Gemini 4 Hydrogen 95.0%. HumanEval+: Muse + xhigh 93.3%. AIME 2025: Muse xhigh 100.0% (30/30). GPQA Diamond: Muse + xhigh/32K 92.4%.](docs/shockwave_comparison.png)

The contest scores are not like for like: Shockwave may run its own tests, and the others give one answer. The highlighted Muse + xhigh rows combine the December 28 baseline run (392/432 in 2.00M tokens) with a selective `xhigh` rerun of all 29 clean misses (13/29 rescued). **[Every number with its source](benchmarks/432/COMPARISON.md)**, updated December 28, 2026.

### How long it takes

Shockwave 0.21.1 with Qwen4-35B-A3B, one question at a time on one DGX Spark (Muse-Glimmer-1.5 NVFP4 took 7.6 h total at `c=2`; [details below](#full-432-question-exam-muse-glimmer-15-30b-nvfp4-against-qwen4-35b-a3b)):

| Part | Median | Longest | Whole part |
|---|---:|---:|---:|
| Contest programming | 3.2 min | 146 min | 7.8 h |
| HumanEval+ | 10 s | 2.6 min | 0.7 h |
| AIME 2025 | 47 s | 8.5 min | 0.8 h |
| GPQA Diamond | 14 s | 11 min | 4.5 h (partly estimated) |

For 86 of the 198 science questions the time is estimated from the number of tokens, because other work shared the machine. [How we did that](benchmarks/432/METHOD.md#times).

### Everything in detail

**[benchmarks/432/](benchmarks/432/README.md)** has [how the questions were chosen](benchmarks/432/SELECTION.md), [how the exam was run](benchmarks/432/METHOD.md), a page for each of the four tests with every miss, and a [table of all 432 questions](benchmarks/432/RESULTS_TABLE.md) with tokens, time and score.

### Ten real jobs: 0.22.0 against 0.21.1

Ten coding jobs from our own projects, from a one-line repair to a new module, on December 26, 2026. Both versions did each job once, one job at a time, on the same machine and the same model (an uncensored variant of Qwen4-35B-A3B). Afterwards we ran 323 checks that the model had never seen.

| | 0.21.1 | 0.22.0 |
|---|---:|---:|
| Tokens written, critic and mentor included | 207,641 | **169,361** |
| Time | 46 min | **35 min** |
| Checks missed, of 323 | 17 | **8** |

One run a side is a small sample, and single jobs went both ways. After these runs, a last review found a few faults in 0.22.0, which are repaired in the published version. The jobs are private, so they are not in this repository.

### Eight real jobs: Muse-Glimmer-1.5-30B against Qwen4-35B-A3B

Eight coding jobs from our own projects — four small fast-lane tasks and four larger multi-file jobs — on December 27–28, 2026. Both models ran in NVFP4 on a single NVIDIA DGX Spark (Muse-Glimmer-1.5-30B-NVFP4 with `fast = low`, `medium = medium`, `watchers = low`; an uncensored NVFP4 variant of Qwen4-35B-A3B at its tuned `high` setting). Afterwards we ran 258 checks that neither model had seen.

| | Qwen4-35B-A3B (NVFP4) | Muse-Glimmer-1.5-30B (NVFP4) | Delta |
|---|---:|---:|---:|
| Checks passed, of 258 | 252 | **256** | **67% fewer misses** (2 vs 6) |
| Tokens written, critic and mentor included | 190,590 | **82,317** | **−57%** (2.32× fewer) |
| Wall time (sum across jobs) | 85.1 min | **35.5 min** | **−58%** (2.40× faster) |
| Coder turns | 145 | **73** | **−50%** |

- **Larger jobs (4 jobs, 233 checks):** Muse passed **231/233** in **61,264 tokens / 25.9 min** (10,803 coder reasoning tokens) against Qwen4's **229/233** in **174,515 tokens / 73.6 min** (94,858 coder reasoning tokens — **8.8× less reasoning**).
- **Small fast-lane jobs (4 jobs, 25 checks):** Muse passed **25/25** against Qwen4's **23/25**. On the three plain fast-lane repairs, Muse finished **17/17** in **2.5 min / 5,465 tokens** against Qwen4's **7.3 min / 8,873 tokens** (2.9× faster). On the fourth job, Muse routed itself to the standard lane and cleared **8/8**, where Qwen4 stayed in the fast lane and missed two.

**Effort scaling on Muse-Glimmer-1.5-30B.** On the two largest real jobs (150 checks total), Muse's effort setting scales its reasoning cleanly — unlike Qwen4, where `low` did not stop long reasoning spikes:

| Muse NVFP4 effort (`medium_task`) | Checks passed (of 150) | Total tokens | Coder reasoning tokens | Wall time |
|---|---:|---:|---:|---:|
| `high` | 149 | 52,413 | 13,742 | 24.3 min |
| **`medium`** | **150** | **40,565** | **5,599** | **17.4 min** |
| `low` | 148 | 29,180 | 1,000 | 12.5 min |

Even at `low` (1,000 reasoning tokens across both jobs), Muse matched Qwen4 at `high` (148/150, 52,959 reasoning tokens). `medium` was the clear sweet spot at 150/150.

One run a side is a small sample, and these eight jobs are private, so they are not in this repository.

### Hard coding slice: Muse-Glimmer-1.5-30B across quantizations

A matched seven-item coding slice from the 432-question exam (five hard contest problems including `arc193_d`, plus two HumanEval+ items), run on December 23 and 27, 2026 on a single DGX Spark with identical Docker grading:

| Muse-Glimmer-1.5-30B quantization | Passed (of 7) | `arc193_d` | Summed item wall | End-to-end throughput |
|---|---:|---|---:|---:|
| MXFP8 | 3 (7/7 identical) | PASS (19.9 min, 19.9K tok) | 3,447 s | 19.9 tok/s (1.00×) |
| NVFP4 | 3 (7/7 identical) | PASS (15.2 min, 31.3K tok) | 2,777 s | 34.0 tok/s (1.71×) |
| STQ 3.50bpw | 3 (7/7 identical) | PASS (12.2 min, 34.5K tok) | 2,404 s | 39.6 tok/s (1.99×) |

- **No accuracy loss down to 3.50bpw:** all three quantizations matched item-for-item on all seven tasks (passing `abc390_f`, `3795`, and `arc193_d`, with identical failure reasons on the other four, two of which are the known grader faults `abc396_e` and `HumanEval/32` noted in [Footnote 1](#footnote-1)).
- **`arc193_d` in 12–20 minutes:** all three Muse quantizations solved `arc193_d` in 20K–34K tokens, whereas Qwen4-35B-A3B needed 105 minutes on Shockwave 0.21.1 and failed at the 40-step limit on v16.2.

### Full 432-question exam: Muse-Glimmer-1.5-30B (NVFP4) against Qwen4-35B-A3B

On December 28, 2026 we ran the full 432-question exam on **Muse-Glimmer-1.5-30B (NVFP4)** with Shockwave 0.24.3 (`fast = low`, `medium = medium`, `watchers = low`, `direct = high`; two concurrent jobs on one DGX Spark alongside other work; zero runner or watcher errors):

| Suite | Muse NVFP4 (0.24.3) | Qwen4 (0.21.1) | Muse tokens | Qwen4 tokens | Ratio |
|---|---:|---:|---:|---:|---:|
| Contest programming (40) | 37 raw (38 true) | 39 raw (39 true) | **435,306** | 2,420,850 | **0.18× (5.6× fewer)** |
| HumanEval+ (164) | 150 | 152 | **229,854** | 246,262 | **0.93×** |
| AIME 2025 (30) | 28 (`high`) | 29 (`xhigh`) | **218,612** | 348,279 | **0.63×** |
| GPQA Diamond (198) | 177 | 177 | **1,115,845** | 1,573,339 | **0.71×** |
| **All (432)** | **392 (90.7%)** | **397 (91.9%)** | **1,999,617** | **4,588,730** | **0.44× (2.29× fewer)** |

- **7.6 hours wall clock** (`c=2`) against Qwen4's **13.8 hours** (`c=1`), using **2.29× fewer tokens** overall and **5.6× fewer tokens** on contest programming (1.9 hours vs 7.8 hours).
- **Contest verification:** Muse's `abc396_e` solution is a valid minimum-sum assignment tripped only by the [Footnote 1](#footnote-1) grader tie-breaking bug, and its `arc194_e` solution answered `"No"` correctly on the Footnote 1 counterexample where Qwen4 answered `"Yes"`.
- **Follow-up `xhigh` rescue across all 29 clean misses:** rerunning every non-Footnote-1 miss from the 432 exam at `effort = xhigh` (with a 32K token cap on GPQA Diamond) rescued **13 of 29**:
  - **Contest programming:** **2 of 2** (`abc393_e`, `abc388_e`) — bringing Muse to **39/40 raw (40/40 true)**, ahead of both cloud models we measured (`37` and `38`).
  - **AIME 2025:** **2 of 2** (`aime25_12`, `aime25_14`) — bringing Muse to **30/30**, matching Claude Sonnet 5.5 and Gemini 4 Hydrogen, while using **17% fewer tokens** across the five hardest AIME items (`75.1K` vs `90.3K` at `high`).
  - **HumanEval+:** **3 of 9** (`HumanEval/50`, `95`, `104`) — **153/164 raw** (`152/158` clean, matching Qwen4; 3.3× tokens).
  - **GPQA Diamond:** **6 of 16** (`031`, `065`, `085`, `103`, `114`, `158`) — **183/198 raw** (`182/192` clean) in **16% fewer tokens** than `high / 61K` (`295K` vs `351K`), though rerunning only missed 4-choice questions carries a ~4/16 chance baseline. (On the initial run, GPQA reasoning past 32K passed only 1 of 4 in `235K` tokens, pointing to a 32K MCQ cap.)
  - Adding those 13 rescues back puts Muse at **405/432 raw (93.8%)** — **404/420 clean (96.2%)** — closing most of the overall gap to Claude Sonnet 5.5 (`414`) and Gemini 4 Hydrogen (`412`) and matching or exceeding both on contest programming and AIME. This is not apples-to-apples (the cloud models gave one answer without tools, whereas this was a selective second pass on misses with Shockwave's coding harness), but it shows that a local 30B NVFP4 model orchestrated with Shockwave can solve as many or more of these problems as the frontier models we measured.

### Everyday coding: Exercism Polyglot

![Percent solved on Exercism Polyglot (225 exercises in six languages): Shockwave 0.24.4 with Muse-Glimmer-1.5-30B NVFP4 at 98.7% (222 of 225) next to earlier Shockwave loops, other local models, and cloud models under both work-loop and two-try rules, with per-language scores (100% on C++, Python, and Rust).](docs/polyglot_comparison.png)

225 exercises in six languages, with real compilers and test suites. This is closer to daily work than contest problems.

On December 28, 2026 we ran all 225 exercises on **Shockwave 0.24.4 with Muse-Glimmer-1.5-30B (NVFP4)** on a single DGX Spark, using the full harness (triage, planning, critic, mentor) and an isolated throwaway container for hidden tests so the test files are never inside the model's container. All earlier rows below are from December 14 to 22 and used only the simple edit-and-test loop without the plan, the critic, and the mentor.

| System | Solved | Tokens out |
|---|---:|---:|
| **Shockwave 0.24.4 (full harness), Muse-Glimmer-1.5-30B NVFP4** *(Dec 28)* | **222 of 225 (98.7%)** | **916K** |
| Shockwave loop, Mistral-5 Nano *(Dec 22)* | 216 of 225 (96.0%) | 1.27M |
| Shockwave loop, Qwen4-35B-A3B *(Dec 14, corrected)* | 208 of 225 (92.4%) | 3.05M |
| Plain loop with the same tools and four test rounds, Qwen4-35B-A3B | 198 of 225 (88.0%) | — |
| Aider, two passes, Qwen4-35B-A3B | 153 of 225 (68.0%) | — |

**Shockwave 0.24.4 + Muse-Glimmer-1.5-30B (NVFP4) breakdown** (2h 59m wall clock across staged concurrency `c=4 → c=3 → c=2`; zero runner, container, or watcher errors; **3.33× fewer tokens** than Qwen4's 3.05M):

| Language | Exercises | Run 1 | Run 2 | Run 3 | Run 4 (Final) |
|---|---:|---:|---:|---:|---:|
| C++ | 26 | 4 | 18 | 26 | **26 (100%)** |
| Python | 34 | 8 | 31 | 33 | **34 (100%)** |
| Rust | 30 | 18 | 28 | 30 | **30 (100%)** |
| Go | 39 | 21 | 32 | 36 | **38 (97.4%)** |
| Java | 47 | 12 | 34 | 44 | **46 (97.9%)** |
| JavaScript | 49 | 11 | 42 | 48 | **48 (98.0%)** |
| **All** | **225** | **74 (32.9%)** | **185 (82.2%)** | **217 (96.4%)** | **222 (98.7%)** |

- **Only 3 misses:** `go/hexadecimal`, `java/hangman`, and `javascript/grade-school`. Even under Aider's 2-try rule alone, Muse solved **185 of 225 (82.2%)** vs Qwen4's 129 (57.3%) and Mistral-5 Nano's 169 (75.1%).
- **Anti-cheat verification:** the hidden tests were never mounted in the model's container, every submission was screened for test filenames and random end-of-file markers (zero refused runs), and all seven passing solutions flagged by a broad file-opening regex (`bank-account` `.open()` methods, `global` keywords, and the three `grep` exercises) were inspected by hand and confirmed clean.
- **Benchmark notes:** as with every system run on Exercism Polyglot, 6 refactor/test-writing exercises (`go/markdown`, `go/ledger`, `go/counter`, `java/ledger`, `java/tree-building`, `javascript/ledger`) already pass on untouched stubs; Go tests ran with `-timeout 120s` so hanging tests report their failing test name before the 180s container kill.

**Corrected on December 25:** we first published 210 and 202 for the two earlier Qwen4-35B-A3B loops. In two and four of these answers, the model had read the hidden tests with its own code. We now count them as failed. Neither Mistral-5 Nano nor Muse-Glimmer-1.5 has any such case.

**[Results of others on this test, and the details of the correction](benchmarks/432/COMPARISON.md#polyglot).** For example, a similar work loop with Claude 3.7 Sonnet in the cloud reached 93.3% in April 2025.

More in [docs/BENCHMARKS.md](docs/BENCHMARKS.md), which also covers the older versions and Mistral-5 Nano.

<a id="footnote-1"></a>
### Footnote 1: doubtful and wrong scoring

All scores count what the tests and answer keys of the benchmarks say. We did not correct them. Reading the misses, we found these cases:

**Scored right, although our answer is wrong (1)**

- `arc194_e` (contest): our program passes every official test but is wrong for some inputs. When X and Y differ, it uses a formula that the model had checked on all strings up to length 14 and on samples up to length 30, but never proved. It said so itself when it handed the program over. For X=2, Y=3 it says "Yes" for `1110111011001000` and `0011001011101110`. The right answer is "No".

**Scored wrong, although our answer is right or the test is at fault**

- `abc396_e` (contest): the task accepts any sequence with the smallest sum, the grader only one of them. Our answers are valid on all 43 tests.
- `HumanEval/32`: the test program contains an error, so no solution can pass. Ours is wrong here as well.
- `HumanEval/91`, `99`, `132` and `141`: our answer follows the text of the task, and the test expects something else.
- `HumanEval/116`: the rule in the task and its own example contradict each other. Our program follows the example, the test follows the rule.

**Science questions with a doubtful official answer (6, all scored as wrong)**

- `GPQA 149` (element abundances in stars) and `GPQA 196` (electrons in a microscope): we think the model is right and the official answer is wrong.
- `GPQA 087` (symmetry of a molecule): we find no right option. The model's answer was wrong as well.
- `GPQA 043` (genomics), `070` (drug design) and `119` (choice of reagents): matters of judgment, or two workable answers.

Our copy of the science answers matches the public dataset on all 198 questions, so the doubt is about the dataset and not about our copy. More on these cases, and the programs we used to check them, are in [benchmarks/432](benchmarks/432/README.md#doubtful-and-wrong-scoring). Every system in the tables was graded with the same tests, so these faults affect all of them.

## How it works

Shockwave has two parts that work together or alone.

**The router** (`shockwave/router.py`) sits in front of a local model server and speaks the OpenAI protocol. For every request it picks temperature and thinking effort. Short, clear requests get a quick answer. Long reasoning and work with tools get more room.

**The harness** (`shockwave/harness/`) handles whole tasks. One short model call picks a lane:

| Lane | For | What happens |
|---|---|---|
| Direct | questions | one answer, no tools |
| Fast | coding tasks with a plain method | write, test, hand over |
| Standard | coding tasks whose method has to be found | plan and test plan, questioned by a critic; a probe of the riskiest assumption; then coding, with a critic and a mentor looking in |
| Deep | tasks that prove harder than they looked | the same with more room |

- **The critic** points out errors. The coder has to fix them or show a test that proves them wrong.
- **The mentor** judges progress and offers a new idea when the coder is stuck. It can end a run that is going nowhere, but only if a second look agrees. In the exam it never came to that.
- **Five rules** bind the coder in the two upper lanes. Among them: justify a method before testing it, treat time limits as binding, and hand over unfinished work as "unresolved" instead of calling it done. The model does not always follow them.

### Agent mode: it can ask, and the job goes on

Shockwave can be the coder in your own agent setup. Your agent gives it a job. Where a sentence can be read two ways, Shockwave can build the likelier reading and send back the finished work together with a question. It does not catch every such sentence. The question is structured data: the sentence, a concrete case, and what each reading would give. Your agent answers, or asks for a change, and the same job goes on with the same conversation and files. A person in a chat can do the same.

Agents reach it through four MCP tools: start a job, read its result and questions, continue it, cancel it. Python programs can call it directly. **[The guide](docs/AGENT_MODE.md)** covers the setup, our results so far and the limits, and [examples/agent_mode.py](examples/agent_mode.py) is a complete program to start from.

### Why jobs run in a container (and how to turn it off)

By default, Shockwave runs every background job inside a Docker container with no network (`--network none`), on a copy of your project. An autonomous coder runs arbitrary shell commands — tests, linters, one-off scripts — and a container keeps a stray command or test bug from touching files outside the project, reading credentials, reaching the network, or leaving processes behind.

**What it costs.** Measured deterministically on this version on a single Linux workstation (a 3.5 MB, ~100-file repository, 10 shell commands):

| Mode | Start + copy in | 10 commands | Copy out + stop | Total overhead |
|---|---:|---:|---:|---:|
| Docker container (default) | 0.32 s | 0.60 s (60 ms/cmd) | 0.18 s | **1.09 s** |
| `SHOCKWAVE_NO_CONTAINER=1` | 0.02 s | 0.16 s (16 ms/cmd) | 0.03 s | **0.22 s** |

On small projects, the container adds about one second of fixed overhead — negligible next to model inference time. The container's real friction is on large repositories (tar copy in and out) or projects that depend on host-installed toolchains, virtualenvs, or local binaries you do not want to bake into a Docker image.

**Running without a container.** Set `SHOCKWAVE_NO_CONTAINER=1` in the environment. It works identically for the MCP tools, the command line (`shockwave/jobs.py`), and Python (`shockwave.jobs.start`). It is **off by default**, and every job run this way notes `[Ran without a container (SHOCKWAVE_NO_CONTAINER=1).]` at the top of its report.

**What the switch gives up.** Commands run directly on your host as your own user, with your network and filesystem visible to any command the coder or your tests run. Shockwave still works on a temporary copy of the project (bringing changes back only if tests pass and no new symlinks were created) and terminates leftover child processes on timeout or exit, but it does **not** sandbox the host. Use it only when you trust the project and want to skip Docker.

### New in 0.24.4

- **Optional fast no-container mode (`SHOCKWAVE_NO_CONTAINER=1`).** Works for MCP tools, CLI, and Python; off by default and named in the report.
- **Tuned `Muse-Glimmer-1.5` profile** in `shockwave_models.toml` (`small_task = low`, `medium_task = medium`, `large_task = xhigh`, `watchers = low`, `direct.multiple_choice = high / 32K`, `direct.other = xhigh / 61K`).
- **Watcher effort wiring & trace logging:** critics and mentors now honor `coding.watchers` from `shockwave_models.toml`, and every step logs its active effort level.
- **Prompt alignment & defensive cut-off recovery:** resolved six prompt contradictions across lanes, and added tailored recovery when a completion hits the output token limit (`finish_reason == "length"`) so truncated tool calls are discarded instead of executed.

### New in 0.23.0

- **A small job stays small.** Until now, a job in the fast lane moved to the standard lane at its eighth step, which sent most of our own small jobs there for no reason. Now it moves only at a sign of trouble: a very long or cut-off reply, a full memory, an hour of work, or your test failing twice.
- **No more partners.** The coder could call in helpers of its own. It did so twice in 181 runs, so they are gone.
- **A command that floods the coder with output no longer ends the job.** The coder gets an error message and goes on.
- The exam runner keeps the coder's closing words when a question asks for an answer and not for a program. It had lost three right answers of a later test that way. None of the published answers was lost that way.

### New in 0.22.0

- **The critic judges the code against the words of the task,** no longer mainly against the coder's own plan. If the critic says "pass" without having thought, it is asked once more, with the plan out of sight.
- **Agent mode:** the coder can ask the agent or person who gave the job (`may_ask`), and a finished job can go on with their next message (`go_on`). [More](docs/AGENT_MODE.md)
- **Your own test comes first.** If you give a test (`hand_over_test`), it runs as soon as the coder hands over, and the coder writes no second set of tests that guesses at yours.
- **A notebook for long work.** The coder writes down what it has learned, and a second reader checks the entries. "Held in the tests so far" and "proven" are different marks.
- **The memory is no longer cleared while changed files exist** in a project.
- The record of a run shows how long each command took.

### New since v16.6

The version numbers changed: 0.21.1 follows v16.6.

- The lane is chosen by how hard the method is, not by how long the program will be.
- The five coder rules and the mentor's right to end a run are new.
- The final check by a second model is gone. It had not proven its worth.
- A reset of the model's memory needs written notes first. Without them, the memory stays.
- A command that runs too long now ends inside the container, and what it printed is kept.

## Quickstart

**1. Start the router** in front of your local model server (Basalt or any other server with the OpenAI protocol):

```bash
python3 shockwave/router.py --host 0.0.0.0 --port 8001 --backends http://127.0.0.1:8091
curl -s http://127.0.0.1:8001/health
curl -s http://127.0.0.1:8001/props
```

**2. Ask it for work.** From Python:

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

`run_coding_task` is the simple edit-and-test loop. The lanes, the critic and the mentor are in `shockwave/harness/`. The exam runner `shockwave/harness/unified_432_runner.py` shows how to call them.

**3. Adjust the settings for your model** in `shockwave/harness/shockwave_models.toml` and check them:

```bash
python3 shockwave/harness/model_settings.py
```

**4. Run the tests:**

```bash
python3 -m unittest discover -s tests
```

## More

- [AGENTS.md](AGENTS.md): how a coding agent should use Shockwave (MCP tools, HTTP, command line)
- [docs/AGENT_MODE.md](docs/AGENT_MODE.md): questions from the coder, answers from your agent, and jobs that go on
- [docs/MODEL_SETTINGS_GUIDE.md](docs/MODEL_SETTINGS_GUIDE.md): every setting explained, and how to add a model
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): older results, Mistral-5 Nano, Exercism Polyglot

## Acknowledgments

- `shockwave/router.py` builds on the router of [bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark).
- The 40 contest problems and the grading code come from [jasontitus/loopedqwen-next](https://github.com/jasontitus/loopedqwen-next).

## License

MIT, see [LICENSE](LICENSE).
