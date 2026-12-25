# HumanEval+: 152 of 164

**What it asks.** Write one short Python function from its description. HumanEval+ uses the 164 tasks of HumanEval with far more tests, often around a thousand per task, so careless edge cases show.

**How Shockwave handles it.** 162 tasks started in the fast lane, two in the standard lane. The median is 10 seconds and 1,034 tokens. By the same counter, the run used 242,585 tokens, against 860,838 on December 21. The December 21 version still had a final check by a second model, which we have removed since.

**The score has not moved for two weeks** (152 on December 13, 151 on December 21). Six of the twelve misses are tests that no answer following the text can pass, or tasks that contradict themselves. So there is little left to gain here.

## The twelve misses

| Task | What went wrong | Whose fault |
|---|---|---|
| 76 | Says that 1 is not a power of 0 and 16 is not a power of -2, but 0^0 = 1 and (-2)^4 = 16. | ours |
| 103 | The average ends in .5. The task does not say how to round. Ours always rounds down, the test uses Python's rule (to the even number). | ours, unclear task |
| 124 | Accepts `2-29-2001` although the format is mm-dd-yyyy. | ours |
| 134 | Treats a line break as the end of a word. The task says only spaces separate words. | ours |
| 145 | Uses another sum of digits for negative numbers than the example shows. | ours |
| 163 | Returns even numbers up to 100 and more where the task wants even digits. The model took an example for a typing error. | ours |
| 32 | The test itself raises an error for every program. Our program is wrong as well. | test, and ours |
| 91 | The sentence "I" is not counted by the test. | test |
| 99 | Expected answers carry floating-point errors. | test |
| 116 | Rule and example contradict each other for negative numbers. | task |
| 132 | The test uses a simpler rule than the text. | test |
| 141 | The test accepts `é` as a letter from a to z. | test |

Details for the last six are in [notes b and c](README.md#doubtful-and-wrong-scoring).

**A pattern in our own mistakes:** where the text allows two readings, the model picks one and writes tests for that reading. Its own tests then confirm it. Four of these tasks (103, 124, 134 and 163) were right on December 21.

All 164 tasks are in the [table](RESULTS_TABLE.md).
