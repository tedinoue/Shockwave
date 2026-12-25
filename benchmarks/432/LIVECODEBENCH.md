# LiveCodeBench v6: 39 of 40

**What it asks.** Contest problems from AtCoder and LeetCode. The program must be right on hidden tests and fast enough for large inputs. The hard ones need a mathematical idea first, and writing the code is the smaller part.

| Difficulty | Problems | Now | December 21 | Median time |
|---|---:|---:|---:|---:|
| Easy | 10 | 10 | 10 | 8 s |
| Medium | 12 | 12 | 12 | 4.8 min |
| Hard | 18 | 17 | 14 | 5.4 min |

**Without Shockwave,** the same model solved 29 of these 40 on December 13 (one answer, no tools).

**What the gain since December 21 means.** The three problems gained were cut off at 40 steps on December 21. This time the limit was 500, and they took 67 to 69. So the gain comes at least in part from more room.

**How Shockwave handles it.** 24 of the 40 used the standard lane with plan, critic and mentor, and two of them ended in the deep lane. The other 16 started in the fast lane, and one of them moved up after eight steps.

## The one miss

`abc396_e` is a correct solution that the grader rejects. The task accepts any sequence with the smallest sum, the grader only one of them. See [note a](README.md#doubtful-and-wrong-scoring).

## The four long ones

These four took 5.7 of the 7.8 hours and almost three quarters of the tokens. Three of them were wrong on December 21.

### `arc193_d`: solved for the first time (105 minutes, 589,536 tokens)

Pieces stand on a row of squares. A move picks a square, and every piece takes one step towards it. How many moves are needed to reach a given pattern? None of our earlier attempts had solved it, at least 13 of them. The last one failed the day before, after 65 minutes, and what we learned from it went into this version.

- The first rule (the longest distance any piece travels) was wrong, and the model's own exact solver had a bug as well. The critic asked for a large comparison of the two. It exposed both at once.
- With the solver repaired, the model studied 742 small patterns and found the structure step by step. The answer is always the longest distance, one more than that, or "impossible".
- It was close to giving up. After the first hour, the mentor called the run stuck twice, and each time a second look disagreed. Between the two, the model made "one final genuine structural attempt" and found the first half of the rule. The second half came ten minutes later.
- The final program handles a million squares in under 0.2 seconds. We checked it on 5,584,227 cases without an error.

### `arc194_e`: scored as solved, but wrong for some inputs (146 minutes, 787,022 tokens)

Which strings can be turned into each other by swapping blocks? The model found and proved a correct method, but it was too slow on some inputs. It then gave it up for a formula that held on every string it tried, and said so when it handed over. The official tests do not notice. See [note e](README.md#doubtful-and-wrong-scoring).

This run changed our plans. In the next version, the model keeps a notebook of what it has proven and what it has only tested, and the critic checks every entry. First simulations are mixed:

- With the notebook alone, the model went back to the wrong formula.
- With the checks as well, it dropped the formula in four of four tries, in two of them because of the critic or the mentor. None of the four was finished. The two that got as far as a program were right on our tests but too slow for some long inputs.
- Asked directly about the formula four times, the critic refuted it once, called it too broad once, and twice said that it holds so far without proof.

### `abc398_g`: solved (60 minutes, 248,747 tokens)

A game on a graph: who wins if both play perfectly? The model reduced it to a few cases. For an odd number of vertices it proved its rule. For an even number it fitted the rule to small cases and wrote that a full proof was not completed. We compared its answer with an exact game solver on every position up to 13 vertices, without an error.

### `arc194_b`: solved (31 minutes, 160,598 tokens)

Also solved on December 21, but only in 2 of 7 earlier runs.

All 40 problems are in the [table](RESULTS_TABLE.md).
