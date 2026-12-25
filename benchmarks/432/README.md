# The 432-question exam

**Shockwave 0.21.1 with Qwen4-35B-A3B on one DGX Spark: 397 of 432 (91.9%).** Run on December 24 and 25, 2026, one attempt per question ([five began twice](METHOD.md#what-changed-during-the-run)), one question at a time, graded with the tests and answers of each benchmark.

| Part | Questions | Right | Median time | Total time | Output tokens |
|---|---:|---:|---:|---:|---:|
| [LiveCodeBench v6](LIVECODEBENCH.md) (contest programming) | 40 | 39 | 3.2 min | 7.8 h | 2,420,850 |
| [HumanEval+](HUMANEVAL.md) (short Python functions) | 164 | 152 | 10 s | 0.7 h | 246,262 |
| [AIME 2025](AIME.md) (competition maths) | 30 | 29 | 47 s | 0.8 h | 348,279 |
| [GPQA Diamond](GPQA.md) (graduate science) | 198 | 177 | 14 s | 4.5 h (partly estimated) | 1,573,339 |
| **All** | **432** | **397** | **13 s** | **13.8 h** | **4,588,730** |

Three contest problems took 5.2 of the 13.8 hours.

## What is here

| Page | Content |
|---|---|
| [SELECTION.md](SELECTION.md) | How the 432 questions were chosen |
| [METHOD.md](METHOD.md) | Machine, settings, how a question is run and graded, what changed during the run, how the times were estimated |
| [RESULTS_TABLE.md](RESULTS_TABLE.md) | All 432 questions with lane, tokens, time and score |
| [results.csv](results.csv) | The same as data |
| [LIVECODEBENCH.md](LIVECODEBENCH.md), [HUMANEVAL.md](HUMANEVAL.md), [AIME.md](AIME.md), [GPQA.md](GPQA.md) | Each test in detail: what it asks, how Shockwave handles it, every miss with its reason |
| [checks/](checks/) | Programs we used to check our own answers |
| [COMPARISON.md](COMPARISON.md) | Results of other open and cloud models on the same tests, with sources |

## How far to trust the number

- **One run.** Answers are sampled, so a second run would differ. Against our run of December 21 (390), 20 questions flipped to right and 13 to wrong. That difference alone could be chance (McNemar p = 0.30).
- **The three contest problems gained since December 21 had been cut off then.** That run allowed 40 steps per task, this one 500. `arc193_d`, `arc194_e` and `abc398_g` are the only tasks that reached the 40, and they now took 69, 67 and 68. No other task took more than 18. The December 21 run also had the critic and the mentor switched off by a bug and used an older engine. So this gain says more about room to work than about anything else we changed.
- **The contest gain is larger than chance.** Against December 13, when the same model answered these 40 problems in one go without tools, 10 flipped to right and none to wrong (p = 0.002).
- **Public questions.** The model may have seen some of them in training. On HumanEval+ it sometimes names the problem it recognizes.
- **We developed Shockwave on some of these problems.** The 40 contest problems had been run in full six times before. On December 24, one day before this result, version 0.20.0 failed on `arc193_d` after 65 minutes. Partly because of that, we rewrote the instruction that chooses the lane, and `arc193_d` was one of the problems we tried it on. The same evening this exam began. A result on fresh problems would be stronger evidence.

<a id="doubtful-and-wrong-scoring"></a>
## Doubtful and wrong scoring

The scores above count what the tests and answer keys of the benchmarks say. We did not correct them. While reading the misses we found questions where the official answer or test is wrong or doubtful, and one where our own wrong answer was scored as right. The letters are the ones used in the table.

**In our favor**

- **(e) `arc194_e` is scored as solved, but our program is wrong for some inputs.** It passes every official test. When X and Y differ, it uses a formula that the model had checked on all strings up to length 14 and on samples of length 16 to 30, but never proved. When it handed the program over, it wrote that the formula was not proven in general. The first failures come just beyond that. For X=2, Y=3 it says "Yes" for `1110111011001000` and `0011001011101110`, and the right answer is "No". It is also too slow on some long inputs with X = Y. [Counterexample finder](checks/arc194_e_counterexamples.cpp), [our program](checks/arc194_e_solution.py), [a fast and correct method](checks/arc194_e_normal_form.py).

**Against us**

- **(a) `abc396_e` is scored as wrong, but our answers are right.** The task accepts any sequence with the smallest sum. The grader accepts only one of them. On the 43 official tests our program gives the grader's sequence 34 times and a different, equally good one 9 times.
- **(b) `HumanEval/32` cannot be passed by any program.** The test line is `_poly(*candidate(*inp), inp)`. It unpacks a single number, which always raises an error. Our program is also wrong by itself: it misses the root on 74 of the 886 test inputs.
- **(c) Five more HumanEval+ tests do not fit their task.** In four of them, our answer follows the text on every input where it differs from the expected one ([check](checks/humaneval_text_check.py)). In the fifth, the task contradicts itself:
  - `HumanEval/91`: the sentence "I" starts with the word "I". The test expects that it does not count.
  - `HumanEval/99`: for very large numbers the expected answers carry the rounding error of floating-point numbers. Ours are exact (15 inputs).
  - `HumanEval/132`: `[][][]` contains `[[]]` as a subsequence, so by the text the answer is True. The test expects False (30 inputs of this kind).
  - `HumanEval/141`: the text asks for a first letter from a to z or A to Z. The test also accepts `é`.
  - `HumanEval/116`: for negative numbers the rule in the text and the example printed below it give different results. Our program follows the example, the test follows the rule (1 input).
- **(d) Six GPQA questions have a doubtful official answer.** We compared our copy of the answers with the public dataset, and all 198 agree, so the doubt is about the dataset. We describe these questions only in outline, because the authors ask that they are not posted openly.
  - `GPQA 149` (element abundances in stars) and `GPQA 196` (electrons in a microscope): we worked them out ourselves and think the model is right. The reasons would give the questions away, so we leave them out.
  - `GPQA 087` (symmetry of a molecule): we find no right option. The model's answer was wrong as well.
  - `GPQA 043` (genomics), `GPQA 070` (drug design) and `GPQA 119` (choice of reagents): matters of judgment, or two workable answers.

Every system in our comparison was graded with the same tests, so these faults affect all of them.

**What we checked beyond the official tests.** Only the three longest contest problems, not all 397 passes:

| Problem | Our own check | Result |
|---|---|---|
| `arc193_d` | Exact solver, every pair of rows up to 11 squares: 5,584,227 cases ([solver](checks/arc193_d_brute_force.cpp), [our program](checks/arc193_d_solution.py)) | no error |
| `abc398_g` | Exact game solver, every position up to 13 vertices ([solver](checks/abc398_g_game_solver.py)). For even numbers of vertices the model fitted its rule to small cases and did not prove it. | no error |
| `arc194_e` | Search for counterexamples | **wrong**, see (e) |

So other passes may hide errors that the official tests do not catch.
