# AIME 2025: 29 of 30

**What it asks.** The 30 problems of the American Invitational Mathematics Examination 2025. Every answer is a whole number from 0 to 999, so guessing does not help.

**How Shockwave handles it.** One answer without tools, at the highest thinking level (`xhigh`), with at most 61,440 thinking tokens. The median is 47 seconds and 5,749 tokens.

| Run | Right |
|---|---:|
| December 13, router only | 28 |
| December 21, version 16.2 | 28 |
| **Now, version 0.21.1** | **29** |

**The one miss** is problem 15. The model used up its thinking limit, and its answer (686 instead of 735) rests on a count by hand that it could not finish. In three earlier runs it was right once.

**New** is problem 13. Problem 14 was right, but it also ran into the limit.

A program could do the counting. The direct lane has no tools, so this is a place where Shockwave could still improve.

All 30 problems are in the [table](RESULTS_TABLE.md).
