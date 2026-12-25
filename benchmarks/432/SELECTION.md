# How the 432 questions were chosen

The exam has four parts. Three are complete public benchmarks. The fourth is a random sample drawn by somebody else before Shockwave existed.

| Part | Taken | Out of | How |
|---|---:|---:|---|
| HumanEval+ | 164 | 164 | all |
| AIME 2025 | 30 | 30 | all (both papers of 2025) |
| GPQA Diamond | 198 | 198 | all |
| LiveCodeBench v6 | 40 | 175 | random sample, stratified by difficulty |

## The 40 contest problems

They come from the public project [jasontitus/loopedqwen-next](https://github.com/jasontitus/loopedqwen-next), script `scripts/build_gate2_and_merge_datasets.py`. It takes the newest file of LiveCodeBench release v6 (175 problems), groups them by difficulty, shuffles each group with the fixed seed 42 and takes a share of each group in proportion to its size:

| Difficulty | In the file | In our 40 |
|---|---:|---:|
| Easy | 43 | 10 |
| Medium | 52 | 12 |
| Hard | 80 | 18 |

**Nobody picked these problems by hand, and none was dropped later.** That includes `abc396_e`, whose grader rejects correct answers.

## From 336 to 432

That project uses 336 questions for its own tests: HumanEval+ (164), AIME 2025 (30), the 40 contest problems, 50 of the GPQA questions, and 52 medium contest problems answered without thinking. We made two changes at the beginning of December 2026:

- **GPQA in full** instead of the sample of 50, because 50 questions are too few to see a difference of a few points.
- **Without the 52 medium contest problems.** That part measures answers without thinking, and some of its problems are also among the 40.

164 + 30 + 40 + 198 = 432. The set has not changed since.

## What the choice means

- **Coding is 204 of 432, science and maths 228.** GPQA alone is almost half. A better coder can therefore move the total only a little.
- **All questions are self-contained.** None needs a large code base, a running service or a file from outside. For work closer to everyday software, see the Exercism Polyglot results in [docs/BENCHMARKS.md](../../docs/BENCHMARKS.md).
- **40 contest problems are few.** One problem is 2.5 points.

## Getting the questions

We publish the question numbers and our results, not the questions. The authors of GPQA ask that their questions are not posted openly, so that models are not trained on them. All four sets are public:

- HumanEval+: [evalplus](https://github.com/evalplus/evalplus)
- LiveCodeBench: [LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench). Our numbers are its question ids (`abc...` and `arc...` from AtCoder, plain numbers from LeetCode).
- GPQA: [idavidrein/gpqa](https://github.com/idavidrein/gpqa). Our numbers 000 to 197 are positions in the Diamond file we used.
- AIME 2025: the 30 problems of AIME I and II, numbered 1 to 30.
