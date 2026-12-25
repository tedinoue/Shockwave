# How the exam was run

## Machine and model

| | |
|---|---|
| Computer | one NVIDIA DGX Spark on a desk |
| Model | Qwen4-35B-A3B, 8-bit weights (MXFP8) |
| Engine | Basalt 0.11.0 (commit `62a3710b7`), context up to 524,288 tokens |
| Harness | Shockwave 0.21.1, the code in [`shockwave/harness/`](../../shockwave/harness/) |
| Settings | the `Qwen4-35B-A3B` section of [`shockwave_models.toml`](../../shockwave/harness/shockwave_models.toml), temperature 1.0 |
| Limit | 500 steps of the coder per task (40 on December 21) |
| Date | December 24, 18:10, to December 25, 12:21, 2026 |

## One question, step by step

1. **The router reads the question** (one short model call). It sees only the text and no label. The AIME questions name their contest in the text.
2. **Direct lane:** questions that need no program get one answer. Thinking is limited to 61,440 tokens. All 228 maths and science questions went this way.
3. **Coding lanes:** the model works in a closed container without network. It writes the program, runs its own tests and hands over a file.
   - *Fast* is this loop alone, for tasks where the method is plain (178 of the 204 coding tasks started here).
   - *Standard* first writes a plan and a test plan, and a critic questions both. A short probe tries the riskiest assumption. During the work, a critic and a mentor look at the conversation from time to time. The critic points out errors, the mentor judges progress and offers ideas. The mentor can end a run after two new approaches in a row have failed, or after an hour without a method the coder can justify. A second look has to confirm it, and the coder then has ten steps left to hand over. In this exam no run was ended that way.
   - *Deep* is the same with more room. A task moves up when it proves harder than it looked. Four tasks moved from fast to standard and two from standard to deep.
4. **The answer is stored.** There is no final check by another model and no second attempt.

**The model never sees the hidden tests or the answer key.** It is not told the time limits of the grader either.

## Grading

After the run, on a quiet machine, every answer was checked once in a sandbox without network. A coding task counts only if every test passes.

| Part | Counts as right when |
|---|---|
| LiveCodeBench v6 | all tests of the problem pass. AtCoder: exact output, 3 seconds per test and 14 seconds for all tests together. LeetCode: 12 seconds for all tests together. |
| HumanEval+ | the test program of HumanEval+ passes within 8 seconds |
| AIME 2025 | the last boxed number equals the answer |
| GPQA Diamond | the boxed letter equals the answer |

These time limits are ours. They are not those of the original contests, so contest scores from other sources do not compare exactly.

## What changed during the run

The run took 18 hours with pauses. We changed the engine three times:

| Questions (in running order) | Engine |
|---|---|
| 1 to 354 | as above |
| 355 and 356 | the graphics driver's memory mode set to `numa`, which removes long pauses when memory is short |
| 357 to 363 | two new settings for storing idle conversations on disk |
| 364 to 432 | one repair of a crash (upstream commit `4a9c9e032`), one of the two disk settings removed again |

**Five questions were asked twice.** No first answer was graded:

- `abc387_f` was finished with version 0.21.0. We then repaired the harness (0.21.1) and asked it again, so that all coding tasks ran on one version.
- `GPQA 116` and `GPQA 129` were cut off when the engine stalled or crashed, and began anew.
- AIME no. 11 and `GPQA 123` had just begun when we paused the run, and began anew.

By design, none of these changes affects how an answer is computed. For the crash repair we compared two answers, and they were identical.

The order was: a few maths questions, contest problems, HumanEval+, the rest of the maths, GPQA, and `arc193_d` last. The maths setting was corrected before those questions ran: they were meant to use the highest thinking level, and an unused line in the settings file would have prevented it. A first start at 17:55 was stopped for this correction.

## Times

The time of a question is what it takes when the machine works on nothing else (often written `c=1`).

- **Measured:** 346 questions, among them all coding and all maths questions.
- **Estimated:** 86 GPQA questions. Simulations for the next Shockwave version shared the engine with them, so the measured times are too long. In the direct lane, time depends almost only on the number of tokens. We fitted a line to the 112 GPQA questions that ran alone: **time = 0.6 seconds + tokens / 98.6**. For these 112 together it is exact by construction. For a single question it was off by up to two minutes in the worst case, and usually by a few seconds.

The measured times of the 86 questions are in [results.csv](results.csv) as well (`seconds_measured`).

## Tokens

The table counts the output tokens of every call: router, planning, coder, critic, mentor and helper, thinking included. The runner's own counter misses some of the critic's and mentor's calls. By that counter the total is 4,424,987 instead of 4,588,730. The older run (version 16.2) only has the runner's counter: 4,161,135.

## Repeating it

`shockwave/harness/unified_432_runner.py` runs the exam against a running router. It needs a file with one question per line (`id`, `suite`, `prompt`) and a container image with Python and numpy. Its option `--require-receipt` calls a script of ours that is not included and not needed. See [SELECTION.md](SELECTION.md) for the sources of the questions.
