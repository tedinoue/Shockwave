# Compared with other published results

![Shockwave next to other open and cloud models on four public tests](../../docs/shockwave_comparison.png)

Collected on December 25, 2026. Every number in the picture is below, with its source.

**In short:** Shockwave makes a clear difference in contest programming. In the other three tests, the model does as well with a single answer.

## How to read this

- **We only compare scores on the same questions.** In three of the tests everyone answers the full set. In contest programming, others tested the open models on 175 problems. Our 40 are a random sample of them ([how they were drawn](SELECTION.md)), and we ran the cloud models on the same 40.
- **The sample is not an easy one.** The same model, with one answer per problem, got 76.6% on all 175 in an outside test and 72.5% (29 of 40) on our sample.
- **Shockwave may use tools on the coding questions.** It writes and runs its own tests. The other models give one answer. With the same help they would probably score higher.
- **We developed Shockwave on some of the contest problems.** A result on fresh problems would be stronger evidence.
- **Small differences mean little.** The sources use different settings, and one contest problem is 2.5 points on our 40.

## Contest programming: LiveCodeBench v6

| Model | Kind | Percent | Right | Source |
|---|---|---:|---:|---|
| **Shockwave 0.21.1, Qwen4-35B-A3B** | **Shockwave** | **97.5** | 39 of 40 | [our run](RESULTS_TABLE.md), December 25, 40 problems, with tools |
| Gemini 4 Hydrogen | cloud | 95.0 | 38 of 40 | our test of December 8, medium thinking, 40 problems |
| Claude Sonnet 5.5 | cloud | 92.5 | 37 of 40 | our test of December 8, medium thinking, 40 problems |
| Mistral-5 Nano | open | 92.0 |  | [ErwanLorteau](https://github.com/ErwanLorteau/mistral-5-nano-benchmarks), high effort, all 175 problems |
| Claude Haiku 5.5 | cloud | 87.5 | 35 of 40 | our test of December 8, medium thinking, 40 problems |
| Inkling 2 Mini | open | 82.3 |  | [jasontitus/loopedqwen](https://github.com/jasontitus/loopedqwen), all 175 |
| Qwen4-35B-A3B, one answer | same model | 76.6 |  | [TernaryNet](https://huggingface.co/TernaryNet/T-Qwen4-35B-A3B-GGUF), original weights, up to 262,144 tokens, all 175 |
| Qwen3.8-27B | open | 72.6 |  | [jasontitus/loopedqwen](https://github.com/jasontitus/loopedqwen), up to 80,000 tokens, all 175 |

We found no outside results on these 175 problems for the cloud models in the table. [Vals AI](https://www.vals.ai/benchmarks/lcb) tested many models on a larger set of more than 1,000 older and newer problems, until September 1, 2026. Its best were Claude Fable 5.1 (90.52%) and Gemini 3.8 Flash (89.48%). Among open models, Qwen3.8-27B reached 84.00% and gpt-oss-120b 83.23%. Those numbers cannot be put next to ours.

## Short Python functions: HumanEval+

| Model | Kind | Percent | Right | Source |
|---|---|---:|---:|---|
| Claude Sonnet 5.5 | cloud | 97.0 | 159 of 164 | our test of December 8, medium thinking |
| Gemini 4 Hydrogen | cloud | 95.7 | 157 of 164 | our test of December 8, medium thinking |
| Claude Haiku 5.5 | cloud | 95.1 | 156 of 164 | our test of December 8, medium thinking |
| **Shockwave 0.21.1, Qwen4-35B-A3B** | **Shockwave** | **92.7** | 152 of 164 | [our run](RESULTS_TABLE.md), December 25 |
| Qwen4-35B-A3B, one answer | same model | 92.7 | 152 of 164 | our run of December 13, with the router and without the work loop |
| Inkling 2 Mini | open | 90.2 |  | [jasontitus/loopedqwen](https://github.com/jasontitus/loopedqwen), medium effort |
| Qwen3.8-27B | open | 81.7 |  | [jasontitus/loopedqwen](https://github.com/jasontitus/loopedqwen), with thinking |

The [official board](https://evalplus.github.io/leaderboard.html) stops at models from 2024, with 89.0% at the top. Many pages mix up HumanEval+ and the older, easier HumanEval. We left those numbers out. Another outside test gives Qwen4-35B-A3B 88.4% here ([rapid-mlx](https://huggingface.co/rapid-mlx/Adaptive-Looped-Qwen4-35B-A3B)). We show our own higher number, so that Shockwave does not look better than it is.

## Competition maths: AIME 2025

| Model | Kind | Percent | Right | Source |
|---|---|---:|---:|---|
| GPT-6.1 Sol | cloud | 100.0 |  | [Kaggle](https://www.kaggle.com/benchmarks/open-benchmarks/aime-2025), read at [BenchLM](https://benchlm.ai/benchmarks/aime2025), October 5 |
| Gemini 4 Argon | cloud | 100.0 |  | [Kaggle](https://www.kaggle.com/benchmarks/open-benchmarks/aime-2025), read at [BenchLM](https://benchlm.ai/benchmarks/aime2025), October 9 |
| Claude Sonnet 5.5 | cloud | 96.7 |  | [Kaggle](https://www.kaggle.com/benchmarks/open-benchmarks/aime-2025), read at [BenchLM](https://benchlm.ai/benchmarks/aime2025), September 30 |
| DeepSeek V4.1 Flash | open | 96.7 |  | [Kaggle](https://www.kaggle.com/benchmarks/open-benchmarks/aime-2025), read at [BenchLM](https://benchlm.ai/benchmarks/aime2025), October 20 |
| **Shockwave 0.21.1, Qwen4-35B-A3B** | **Shockwave** | **96.7** | 29 of 30 | [our run](RESULTS_TABLE.md), December 25 |
| Qwen4-35B-A3B, one answer | same model | 96.7 |  | [TernaryNet](https://huggingface.co/TernaryNet/T-Qwen4-35B-A3B-GGUF), mean of 8 runs |
| Claude Haiku 5.5 | cloud | 93.3 |  | [Kaggle](https://www.kaggle.com/benchmarks/open-benchmarks/aime-2025), read at [BenchLM](https://benchlm.ai/benchmarks/aime2025), October 9 |
| Qwen3.8-27B | open | 90.0 |  | [jasontitus/loopedqwen](https://github.com/jasontitus/loopedqwen), up to 80,000 tokens |

Ten cloud models have all 30 right in Kaggle's test. Two of them are shown.

## Graduate science: GPQA Diamond

| Model | Kind | Percent | Right | Source |
|---|---|---:|---:|---|
| GPT-6.2 Astra | cloud | 96.8 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort max |
| Gemini 4 Hydrogen | cloud | 96.8 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort xhigh |
| Claude Sonnet 5.5 | cloud | 95.6 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort max |
| Kimi K3.1 Pro | open | 94.2 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort max |
| Mistral-5 Nano | open | 91.4 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort max |
| Claude Haiku 5.5 | cloud | 89.6 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort max |
| **Shockwave 0.21.1, Qwen4-35B-A3B** | **Shockwave** | **89.4** | 177 of 198 | [our run](RESULTS_TABLE.md), December 25 |
| Qwen3.8-27B | open | 89.2 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort xhigh |
| Qwen4-35B-A3B, one answer | same model | 88.0 |  | [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort xhigh |

All numbers except ours come from [Epoch AI's data file](https://epoch.ai/data/benchmark_data.zip). Epoch runs the tests itself.

## The same model, measured by others

| Test of Qwen4-35B-A3B without Shockwave | Contest programming | AIME 2025 | GPQA Diamond |
|---|---:|---:|---:|
| [TernaryNet](https://huggingface.co/TernaryNet/T-Qwen4-35B-A3B-GGUF), up to 262,144 tokens per answer | 76.6 (175 problems) | 96.7 | 88.1 |
| [TernaryNet](https://huggingface.co/TernaryNet/T-Qwen4-35B-A3B-GGUF), up to 32,768 tokens | 57.7 (175) | 91.3 | 83.5 |
| [jasontitus](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B), up to 28,672 thinking tokens, mean of 3 runs | 65.0 (60) | 95.6 | |
| [bonellisystems](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark), also on one DGX Spark | | 96.7 | 86.4 |
| [Epoch AI](https://epoch.ai/benchmarks/gpqa-diamond), effort xhigh | | | 88.0 |
| [Qwen](https://huggingface.co/Qwen/Qwen4-35B-A3B), the maker | | | 86.9 |

**The limit on thinking matters a lot.** In the TernaryNet test, contest programming drops from 76.6% to 57.7% when an answer may only be 32,768 tokens long.

**The same model can get very different scores.** Qwen3.8-27B has 90.3% on LiveCodeBench v6 from its [maker](https://huggingface.co/Qwen/Qwen3.8-27B), 84.0% from Vals AI and 72.6% from jasontitus, on different sets of problems and with different settings. So a number without its question set says little.

## Mistral-5 Nano

Shockwave has not shown a gain with every model. Mistral-5 Nano passes 92.0% of the 175 contest problems with one answer ([ErwanLorteau](https://github.com/ErwanLorteau/mistral-5-nano-benchmarks)). With Shockwave v16.3.1 it passed 36 of our 40 (90.0%). We have not repeated that test with 0.21.1.
