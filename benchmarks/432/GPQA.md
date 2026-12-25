# GPQA Diamond: 177 of 198

**What it asks.** Multiple-choice questions in physics, chemistry and biology, written by experts so that a web search does not easily help. There are four options, so blind guessing gives about 50 of 198.

**How Shockwave handles it.** One answer without tools, at thinking level `high`, with at most 61,440 thinking tokens. The median is 14 seconds and 1,405 tokens.

**The score has not moved for two weeks:** 177 on December 13, 175 on December 21, 177 now. Shockwave improves how the model works, not what it knows.

## More thinking does not mean more right answers

| Output tokens | Questions | Right |
|---|---:|---:|
| under 1,000 | 79 | 74 (94%) |
| 1,000 to 5,000 | 57 | 53 (93%) |
| 5,000 to 20,000 | 36 | 32 (89%) |
| 20,000 to 60,000 | 19 | 16 (84%) |
| at the limit | 7 | 2 (29%) |

Long thinking is a sign that the model does not know. We have not tested whether a lower limit would cost right answers.

## The 21 misses

Three readers (Claude Opus) went through the full reasoning of every missed question and named the reason. We read the six with a doubtful official answer ourselves as well. The descriptions are in outline only, because the authors of GPQA ask that the questions are not posted openly.

| Reason | Number | Questions |
|---|---:|---|
| Missing or wrong fact | 6 | 009, 014, 038, 071, 088, 123 |
| Slip in counting, reading or logic | 4 | 067, 075, 103, 115 |
| Thinking limit reached without a result | 4 | 028, 065, 108, 135 |
| Guessed between two options | 1 | 110 |
| Official answer doubtful | 6 | 043, 070, 087, 119, 149, 196 |

- **A lookup would have fixed 9 of the 21** and helped with 7 more, in the readers' judgment. In three of the four counted under the limit, a missing fact was behind it. (Question 071 also reached the limit and is counted under missing facts.)
- **9 of the 21 were right on December 21,** and 11 others were wrong then and are right now. Much of the difference between two runs is chance.
- The six doubtful answers are explained in [note d](README.md#doubtful-and-wrong-scoring).

All 198 questions are in the [table](RESULTS_TABLE.md).
