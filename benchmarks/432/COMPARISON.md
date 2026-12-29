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

<a id="polyglot"></a>
## Everyday coding: Exercism Polyglot

![Shockwave 0.24.4 + Muse-Glimmer-1.5-30B NVFP4 next to other local and cloud models on Exercism Polyglot](../../docs/polyglot_comparison.png)

This test is not part of the 432 questions: 225 exercises in C++, Go, Java, JavaScript, Python and Rust. On December 28, 2026 we ran the full 225-exercise suite on **Shockwave 0.24.4 with Muse-Glimmer-1.5-30B (NVFP4)** using the full harness and an isolated throwaway container for hidden tests. Earlier Shockwave rows (December 13–22) used only the simple edit-and-test loop.

**The score depends on how often a model may try.** So there are two tables.

**The usual rule: the program [Aider](https://aider.chat/docs/leaderboards/) with two tries.** After the first try the model sees the test output.

| Model | Where | Percent | Right | Source |
|---|---|---:|---:|---|
| GPT-5, high effort | cloud | 88.0 | | [Aider](https://aider.chat/docs/leaderboards/), August 2025 |
| **Shockwave 0.24.4, Muse-Glimmer-1.5-30B NVFP4 (after 2 runs)\*** | **local** | **82.2** | 185 of 225 | our run, December 28 (full multi-step harness) |
| Shockwave loop, Mistral-5 Nano (after 2 runs)\* | local | 75.1 | 169 of 225 | our run, December 22 (simple work loop) |
| DeepSeek-V3.2-Exp, with thinking | open, cloud service | 74.2 | | [Aider](https://aider.chat/docs/leaderboards/), October 2025 |
| Qwen AgentWorld 35B A3B, 4-bit | local | 70.2 | 158 of 225 | [Sergey Kovalov](https://sergeykovalov.com/local-models-aider-polyglot-benchmark/), July 2026 |
| Ornith 1.0 35B, 4-bit | local | 69.3 | 156 of 225 | Sergey Kovalov, July 2026 |
| **Qwen4-35B-A3B, 8-bit** | **local** | **68.0** | 153 of 225 | our run, December 13, through the Shockwave router |
| Qwen3 Coder Next, 3-bit | local | 64.4 | 145 of 225 | Sergey Kovalov, July 2026 |
| Qwen3.6-35B-A3B, 8-bit | local | 62.2 | 140 of 225 | [LLMKube](https://llmkube.com/blog/m5-max-aider-polyglot-and-finops) |
| Qwen3.6-35B-A3B, 4-bit | local | 52.0 | 117 of 225 | Sergey Kovalov, July 2026 |

\*Shockwave's 2-run rows come from the multi-step harness with tools, not plain Aider. The official board has no entry after October 3, 2025. We found no result we trust for the cloud models of 2026.

**Work loops: the model works in steps and gets test results back.**

| System | Percent | Right | Tries | Source |
|---|---:|---:|---|---|
| **Shockwave 0.24.4 (full harness), Muse-Glimmer-1.5-30B NVFP4** | **98.7** | 222 of 225 | up to 4 test runs | our run, December 28 (916K tok, 2h 59m) |
| **Shockwave loop, Mistral-5 Nano** | **96.0** | 216 of 225 | up to 4 test runs | our run, December 22 (1.27M tok, 2h 23m) |
| Refact.ai with Claude 3.7 Sonnet and thinking (cloud) | 93.3 | | 30 steps | [Refact.ai](https://refact.ai/blog/2025/refact-ai-agent-achieves-93-3-on-aider-polyglot-benchmark/), April 2025 |
| **Shockwave loop, Qwen4-35B-A3B** | **92.4** | 208 of 225 | up to 4 test runs | our run, December 14 (3.05M tok) |
| Plain loop with the same tools, Qwen4-35B-A3B | 88.0 | 198 of 225 | up to 4 test runs | our run, December 14 |
| little-coder with Qwen3.6-35B-A3B, 4-bit | 78.7 | 177 of 225 | 2 tries of many steps | [little-coder](https://github.com/itayinbarr/little-coder/blob/main/docs/benchmark-qwen3.6-35b-a3b.md), April 2026 |

After two test runs, Shockwave stood at **82.2%** (185/225) with Muse-Glimmer-1.5-30B, 75.1% with Mistral-5 Nano, and 57.3% with Qwen4-35B-A3B. The third and fourth run brought the rest.

**Corrected on December 25, 2026.** We first published 210 for our loop with Qwen4-35B-A3B and 202 for the plain loop. In some answers the model had written code that read the hidden test file and showed it to the model. We now count these as failed:

- our loop: `grade-school` and `zipper` in JavaScript
- the plain loop: `bowling` and `react` in JavaScript, `hangman` in Python, `variable-length-quantity` in Java

We searched everything the models wrote in these runs for access to the test files. The run with Mistral-5 Nano has no such case. We cannot say whether the results of others were checked for this.

**The two runs with Qwen4-35B-A3B were repaired once.** An early version of the loop cut off long test output and, in a few cases, the model's earlier thoughts. We removed these limits and continued the affected exercises from the point where they had struck: 97 of 225 in our loop, 88 in the plain loop. Before that they had 205 and 194, by the old count.
