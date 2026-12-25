# All 432 questions, one by one

Shockwave 0.21.1 with Qwen4-35B-A3B on one DGX Spark, December 24 and 25, 2026. One attempt per question, one question at a time. The same data, with a few more columns, is in [results.csv](results.csv).

- **Lane:** the path the router chose. *direct* is one answer without tools, *fast* is a short coding loop, *standard* adds a plan, a critic and a mentor, *deep* is the longest path. "fast to standard" means the question was moved up during the run.
- **Calls:** calls to the model, all roles together.
- **Tokens:** output tokens of all those calls, thinking included.
- **Time:** time for this question when it has the machine to itself. Without a mark it was measured. With "~" it is estimated from the token count, because simulations shared the engine while that question ran. The estimate uses the speed of the 112 GPQA questions that ran alone: 98.6 tokens per second plus 0.6 seconds.
- **Before:** the result of the run of December 21 (version 16.2), with its tokens as that runner counted them.
- **Earlier runs:** how often our earlier graded Qwen4 runs of this question were right. They come from older versions and settings, so read them as a rough guide to difficulty.
- **Notes a to e** are explained in [Doubtful and wrong scoring](README.md#doubtful-and-wrong-scoring).

## LiveCodeBench v6: 39 of 40

| Question | Difficulty | Lane | Calls | Tokens | Time | Score | Before | Tokens before | Earlier runs |
|---|---|---|---:|---:|---:|---|---|---:|---:|
| abc387_f | hard | standard | 25 | 40,312 | 7.5 min | pass | pass | 17,369 | 8 of 8 |
| abc388_d | medium | standard | 20 | 25,234 | 4.6 min | pass | pass | 16,465 | 8 of 8 |
| abc388_a | easy | fast | 3 | 296 | 5 s | pass | pass | 1,771 | 6 of 6 |
| abc388_e | hard | fast | 4 | 3,412 | 37 s | pass | pass | 8,403 | 5 of 6 |
| abc389_b | easy | fast | 3 | 410 | 5 s | pass | pass | 2,390 | 8 of 8 |
| abc390_f | hard | standard | 18 | 16,722 | 2.8 min | pass | pass | 10,572 | 8 of 8 |
| abc391_e | hard | standard | 27 | 26,935 | 5.8 min | pass | pass | 35,835 | 5 of 6 |
| abc391_b | easy | fast | 7 | 2,771 | 32 s | pass | pass | 316 | 6 of 6 |
| abc392_a | easy | fast | 3 | 552 | 6 s | pass | pass | 2,228 | 7 of 7 |
| abc393_e | hard | standard | 23 | 16,992 | 3.3 min | pass | pass | 40,570 | 6 of 8 |
| abc394_g | hard | standard | 32 | 50,701 | 9.6 min | pass | pass | 37,140 | 5 of 6 |
| abc395_c | medium | fast | 7 | 2,866 | 32 s | pass | pass | 7,437 | 6 of 6 |
| abc395_f | hard | standard | 19 | 23,973 | 4.1 min | pass | pass | 36,394 | 8 of 8 |
| abc396_b | easy | fast | 4 | 660 | 8 s | pass | pass | 4,794 | 8 of 8 |
| abc396_e | hard | standard | 19 | 14,261 | 2.9 min | **miss** (a) | miss | 18,853 | 0 of 8 |
| abc397_b | medium | fast | 8 | 5,359 | 6.3 min | pass | pass | 14,561 | 8 of 8 |
| abc398_f | hard | fast | 6 | 5,538 | 65 s | pass | pass | 17,040 | 6 of 6 |
| abc398_d | hard | standard | 18 | 13,621 | 3.1 min | pass | pass | 10,902 | 6 of 6 |
| abc398_g | hard | standard | 106 | 248,747 | 59.7 min | pass | miss | 89,111 | 1 of 8 |
| abc399_d | medium | standard | 22 | 28,446 | 6.6 min | pass | pass | 43,111 | 6 of 7 |
| abc400_b | easy | fast | 4 | 851 | 9 s | pass | pass | 3,548 | 10 of 10 |
| arc191_a | medium | standard | 27 | 58,698 | 11.4 min | pass | pass | 45,227 | 5 of 7 |
| arc194_b | hard | standard | 28 | 160,598 | 30.6 min | pass | pass | 107,041 | 2 of 7 |
| arc194_e | hard | standard to deep | 112 | 787,022 | 146.2 min | pass (e) | miss | 225,758 | 2 of 7 |
| arc195_a | medium | standard | 15 | 21,129 | 3.7 min | pass | pass | 8,155 | 8 of 8 |
| 3708 | easy | fast | 5 | 1,826 | 18 s | pass | pass | 8,014 | 8 of 8 |
| 3677 | medium | standard | 25 | 30,291 | 5.0 min | pass | pass | 21,695 | 5 of 6 |
| 3714 | medium | standard | 15 | 12,349 | 2.0 min | pass | pass | 6,321 | 8 of 8 |
| 3697 | hard | standard | 28 | 36,906 | 8.6 min | pass | pass | 27,631 | 6 of 8 |
| 3696 | hard | standard | 15 | 11,671 | 2.0 min | pass | pass | 22,830 | 6 of 6 |
| 3771 | medium | fast to standard | 20 | 55,948 | 11.0 min | pass | pass | 39,730 | 6 of 8 |
| 3788 | easy | fast | 5 | 5,236 | 61 s | pass | pass | 4,035 | 5 of 6 |
| 3795 | medium | standard | 17 | 15,410 | 2.6 min | pass | pass | 23,340 | 4 of 8 |
| 3809 | medium | fast | 4 | 1,104 | 10 s | pass | pass | 2,865 | 6 of 6 |
| 3717 | hard | standard | 30 | 43,493 | 7.9 min | pass | pass | 19,554 | 7 of 10 |
| 3736 | easy | fast | 6 | 1,440 | 14 s | pass | pass | 4,618 | 8 of 8 |
| 3692 | hard | standard | 28 | 29,987 | 5.1 min | pass | pass | 39,607 | 6 of 6 |
| 3776 | medium | standard | 21 | 28,927 | 5.8 min | pass | pass | 46,256 | 7 of 7 |
| 3811 | easy | fast | 4 | 620 | 8 s | pass | pass | 2,263 | 10 of 10 |
| arc193_d | hard | standard to deep | 112 | 589,536 | 105.2 min | pass | miss | 295,613 | 0 of 6 |

## HumanEval+: 152 of 164

| Question | Lane | Calls | Tokens | Time | Score | Before | Tokens before | Earlier runs |
|---|---|---:|---:|---:|---|---|---:|---:|
| HumanEval/0 | fast | 7 | 2,173 | 20 s | pass | pass | 4,242 | 12 of 12 |
| HumanEval/1 | fast | 4 | 948 | 9 s | pass | pass | 2,401 | 6 of 6 |
| HumanEval/2 | fast | 4 | 507 | 6 s | pass | pass | 7,998 | 6 of 6 |
| HumanEval/3 | fast | 6 | 2,098 | 22 s | pass | pass | 2,579 | 6 of 6 |
| HumanEval/4 | fast | 4 | 953 | 9 s | pass | pass | 9,313 | 6 of 6 |
| HumanEval/5 | fast | 4 | 913 | 10 s | pass | pass | 3,297 | 6 of 6 |
| HumanEval/6 | fast | 4 | 844 | 9 s | pass | pass | 4,901 | 6 of 6 |
| HumanEval/7 | fast | 3 | 552 | 6 s | pass | pass | 3,713 | 6 of 6 |
| HumanEval/8 | fast | 4 | 747 | 7 s | pass | pass | 2,780 | 6 of 6 |
| HumanEval/9 | fast | 4 | 744 | 8 s | pass | pass | 2,727 | 6 of 6 |
| HumanEval/10 | fast | 5 | 1,713 | 18 s | pass | pass | 6,028 | 6 of 6 |
| HumanEval/11 | fast | 4 | 778 | 8 s | pass | pass | 2,217 | 6 of 6 |
| HumanEval/12 | fast | 4 | 712 | 8 s | pass | pass | 2,481 | 6 of 6 |
| HumanEval/13 | fast | 4 | 1,123 | 12 s | pass | pass | 2,011 | 6 of 6 |
| HumanEval/14 | fast | 4 | 559 | 7 s | pass | pass | 2,458 | 6 of 6 |
| HumanEval/15 | fast | 4 | 614 | 7 s | pass | pass | 1,661 | 6 of 6 |
| HumanEval/16 | fast | 4 | 797 | 9 s | pass | pass | 2,998 | 6 of 6 |
| HumanEval/17 | fast | 4 | 648 | 7 s | pass | pass | 4,810 | 6 of 6 |
| HumanEval/18 | fast | 3 | 611 | 7 s | pass | pass | 5,476 | 6 of 6 |
| HumanEval/19 | fast | 4 | 707 | 7 s | pass | pass | 2,351 | 6 of 6 |
| HumanEval/20 | fast | 3 | 1,265 | 12 s | pass | pass | 5,581 | 6 of 6 |
| HumanEval/21 | fast | 4 | 1,502 | 14 s | pass | pass | 7,931 | 6 of 6 |
| HumanEval/22 | fast | 6 | 1,435 | 15 s | pass | pass | 3,134 | 5 of 6 |
| HumanEval/23 | fast | 3 | 412 | 5 s | pass | pass | 2,403 | 6 of 6 |
| HumanEval/24 | fast | 4 | 962 | 10 s | pass | pass | 12,728 | 6 of 6 |
| HumanEval/25 | fast | 4 | 1,350 | 13 s | pass | pass | 4,195 | 6 of 6 |
| HumanEval/26 | fast | 5 | 1,006 | 10 s | pass | pass | 2,827 | 6 of 6 |
| HumanEval/27 | fast | 4 | 576 | 7 s | pass | pass | 4,148 | 5 of 6 |
| HumanEval/28 | fast | 3 | 375 | 5 s | pass | pass | 2,429 | 6 of 6 |
| HumanEval/29 | fast | 6 | 1,327 | 14 s | pass | pass | 2,507 | 6 of 6 |
| HumanEval/30 | fast | 4 | 714 | 8 s | pass | pass | 3,008 | 6 of 6 |
| HumanEval/31 | fast | 5 | 1,467 | 13 s | pass | pass | 6,049 | 6 of 6 |
| HumanEval/32 | fast | 4 | 2,926 | 28 s | **miss** (b) | miss | 29,022 | 0 of 8 |
| HumanEval/33 | fast | 6 | 2,239 | 21 s | pass | pass | 8,167 | 6 of 6 |
| HumanEval/34 | fast | 3 | 498 | 6 s | pass | pass | 2,338 | 6 of 6 |
| HumanEval/35 | fast | 3 | 537 | 6 s | pass | pass | 2,333 | 6 of 6 |
| HumanEval/36 | fast | 3 | 707 | 8 s | pass | pass | 4,353 | 6 of 6 |
| HumanEval/37 | fast | 5 | 1,283 | 12 s | pass | pass | 8,103 | 6 of 6 |
| HumanEval/38 | fast | 4 | 1,211 | 11 s | pass | pass | 6,448 | 6 of 6 |
| HumanEval/39 | fast | 5 | 1,949 | 25 s | pass | pass | 6,837 | 6 of 6 |
| HumanEval/40 | fast | 5 | 1,558 | 15 s | pass | pass | 3,371 | 6 of 6 |
| HumanEval/41 | fast | 5 | 1,382 | 14 s | pass | pass | 2,570 | 6 of 6 |
| HumanEval/42 | fast | 4 | 764 | 8 s | pass | pass | 2,151 | 6 of 6 |
| HumanEval/43 | fast | 3 | 931 | 9 s | pass | pass | 3,585 | 6 of 6 |
| HumanEval/44 | fast | 5 | 1,540 | 14 s | pass | pass | 3,317 | 6 of 6 |
| HumanEval/45 | fast | 4 | 607 | 7 s | pass | pass | 2,554 | 6 of 6 |
| HumanEval/46 | fast | 4 | 767 | 8 s | pass | pass | 3,759 | 6 of 6 |
| HumanEval/47 | fast | 4 | 2,040 | 19 s | pass | miss | 32,634 | 8 of 9 |
| HumanEval/48 | fast | 4 | 569 | 7 s | pass | pass | 3,029 | 6 of 6 |
| HumanEval/49 | fast | 4 | 841 | 9 s | pass | pass | 2,535 | 6 of 6 |
| HumanEval/50 | fast | 6 | 2,055 | 22 s | pass | pass | 8,309 | 6 of 6 |
| HumanEval/51 | fast | 5 | 1,531 | 17 s | pass | pass | 4,491 | 6 of 8 |
| HumanEval/52 | fast | 4 | 648 | 7 s | pass | pass | 3,089 | 5 of 6 |
| HumanEval/53 | fast | 4 | 533 | 6 s | pass | pass | 2,164 | 6 of 6 |
| HumanEval/54 | fast | 3 | 1,219 | 13 s | pass | pass | 2,405 | 6 of 6 |
| HumanEval/55 | fast | 6 | 2,160 | 22 s | pass | miss | 4,002 | 6 of 8 |
| HumanEval/56 | fast | 4 | 698 | 8 s | pass | pass | 2,349 | 6 of 6 |
| HumanEval/57 | fast | 5 | 1,212 | 12 s | pass | pass | 2,736 | 5 of 6 |
| HumanEval/58 | fast | 4 | 659 | 7 s | pass | pass | 4,730 | 6 of 6 |
| HumanEval/59 | fast | 7 | 1,971 | 20 s | pass | pass | 3,176 | 11 of 11 |
| HumanEval/60 | fast | 3 | 580 | 6 s | pass | pass | 2,568 | 6 of 6 |
| HumanEval/61 | fast | 4 | 690 | 8 s | pass | pass | 2,078 | 6 of 6 |
| HumanEval/62 | fast | 3 | 534 | 6 s | pass | pass | 3,902 | 6 of 6 |
| HumanEval/63 | fast | 8 | 2,153 | 22 s | pass | pass | 4,580 | 6 of 6 |
| HumanEval/64 | fast | 5 | 1,372 | 14 s | pass | pass | 4,922 | 6 of 8 |
| HumanEval/65 | fast | 6 | 2,188 | 22 s | pass | pass | 12,008 | 5 of 6 |
| HumanEval/66 | fast | 4 | 880 | 10 s | pass | pass | 3,363 | 6 of 6 |
| HumanEval/67 | fast | 3 | 643 | 7 s | pass | pass | 2,439 | 10 of 10 |
| HumanEval/68 | fast | 4 | 676 | 7 s | pass | pass | 3,294 | 6 of 6 |
| HumanEval/69 | fast | 7 | 2,005 | 19 s | pass | pass | 3,864 | 6 of 6 |
| HumanEval/70 | fast | 3 | 741 | 7 s | pass | pass | 9,296 | 10 of 10 |
| HumanEval/71 | fast | 4 | 931 | 9 s | pass | pass | 4,959 | 6 of 6 |
| HumanEval/72 | fast | 5 | 655 | 8 s | pass | pass | 4,285 | 6 of 6 |
| HumanEval/73 | fast | 4 | 846 | 9 s | pass | pass | 5,798 | 6 of 6 |
| HumanEval/74 | fast | 3 | 745 | 7 s | pass | pass | 3,017 | 6 of 6 |
| HumanEval/75 | fast | 5 | 1,233 | 12 s | pass | pass | 2,487 | 6 of 6 |
| HumanEval/76 | fast | 7 | 1,881 | 18 s | **miss** | miss | 6,110 | 0 of 8 |
| HumanEval/77 | fast | 3 | 675 | 7 s | pass | pass | 16,218 | 8 of 8 |
| HumanEval/78 | fast | 4 | 1,035 | 10 s | pass | pass | 2,076 | 6 of 6 |
| HumanEval/79 | fast | 4 | 1,371 | 13 s | pass | pass | 3,728 | 6 of 6 |
| HumanEval/80 | fast | 6 | 1,032 | 11 s | pass | pass | 5,468 | 6 of 6 |
| HumanEval/81 | fast | 4 | 2,824 | 25 s | pass | pass | 7,196 | 5 of 6 |
| HumanEval/82 | fast | 4 | 988 | 10 s | pass | pass | 3,760 | 6 of 6 |
| HumanEval/83 | fast | 4 | 1,002 | 10 s | pass | pass | 4,840 | 6 of 6 |
| HumanEval/84 | fast | 6 | 2,117 | 20 s | pass | pass | 3,432 | 6 of 6 |
| HumanEval/85 | fast | 4 | 749 | 9 s | pass | pass | 3,122 | 5 of 6 |
| HumanEval/86 | fast | 8 | 2,251 | 24 s | pass | pass | 7,887 | 6 of 6 |
| HumanEval/87 | fast | 4 | 672 | 7 s | pass | pass | 9,128 | 6 of 6 |
| HumanEval/88 | fast | 5 | 1,682 | 16 s | pass | pass | 4,787 | 6 of 6 |
| HumanEval/89 | fast | 7 | 1,413 | 15 s | pass | pass | 5,506 | 6 of 6 |
| HumanEval/90 | fast to standard | 12 | 3,971 | 42 s | pass | pass | 2,209 | 6 of 6 |
| HumanEval/91 | fast | 4 | 1,089 | 11 s | **miss** (c) | miss | 4,073 | 0 of 8 |
| HumanEval/92 | fast | 4 | 909 | 10 s | pass | pass | 2,921 | 5 of 6 |
| HumanEval/93 | fast | 7 | 2,086 | 22 s | pass | miss | 4,886 | 7 of 8 |
| HumanEval/94 | fast | 4 | 1,693 | 14 s | pass | pass | 8,994 | 6 of 6 |
| HumanEval/95 | fast | 5 | 2,175 | 19 s | pass | pass | 4,492 | 6 of 6 |
| HumanEval/96 | fast | 3 | 1,210 | 11 s | pass | pass | 3,381 | 6 of 6 |
| HumanEval/97 | fast | 5 | 757 | 8 s | pass | pass | 4,603 | 6 of 6 |
| HumanEval/98 | fast | 5 | 1,180 | 12 s | pass | pass | 3,953 | 6 of 6 |
| HumanEval/99 | fast | 4 | 1,214 | 12 s | **miss** (c) | miss | 3,417 | 1 of 8 |
| HumanEval/100 | fast | 4 | 1,055 | 10 s | pass | pass | 3,736 | 6 of 6 |
| HumanEval/101 | fast | 4 | 782 | 8 s | pass | miss | 4,948 | 7 of 8 |
| HumanEval/102 | fast | 6 | 1,377 | 14 s | pass | pass | 3,434 | 6 of 6 |
| HumanEval/103 | fast | 4 | 1,628 | 15 s | **miss** | pass | 6,582 | 6 of 6 |
| HumanEval/104 | fast | 4 | 956 | 10 s | pass | pass | 5,888 | 8 of 8 |
| HumanEval/105 | fast | 4 | 772 | 8 s | pass | pass | 4,436 | 8 of 8 |
| HumanEval/106 | fast | 4 | 1,442 | 14 s | pass | pass | 5,052 | 6 of 6 |
| HumanEval/107 | fast | 7 | 2,012 | 20 s | pass | pass | 7,263 | 6 of 6 |
| HumanEval/108 | fast | 9 | 3,999 | 37 s | pass | pass | 5,247 | 6 of 6 |
| HumanEval/109 | fast | 3 | 744 | 8 s | pass | pass | 4,427 | 6 of 6 |
| HumanEval/110 | fast | 4 | 1,122 | 10 s | pass | pass | 3,285 | 6 of 6 |
| HumanEval/111 | fast | 3 | 663 | 7 s | pass | pass | 2,571 | 6 of 6 |
| HumanEval/112 | fast | 4 | 845 | 10 s | pass | pass | 3,734 | 6 of 6 |
| HumanEval/113 | fast | 4 | 1,459 | 13 s | pass | pass | 6,056 | 6 of 6 |
| HumanEval/114 | fast | 4 | 944 | 9 s | pass | pass | 4,761 | 6 of 6 |
| HumanEval/115 | fast | 4 | 904 | 9 s | pass | pass | 2,957 | 6 of 6 |
| HumanEval/116 | fast to standard | 11 | 5,583 | 60 s | **miss** (c) | miss | 16,220 | 3 of 8 |
| HumanEval/117 | fast | 7 | 2,324 | 21 s | pass | pass | 6,360 | 6 of 6 |
| HumanEval/118 | fast | 5 | 2,353 | 23 s | pass | pass | 6,865 | 6 of 6 |
| HumanEval/119 | fast | 6 | 1,718 | 18 s | pass | pass | 18,095 | 8 of 8 |
| HumanEval/120 | fast | 4 | 906 | 9 s | pass | pass | 4,792 | 6 of 6 |
| HumanEval/121 | fast | 5 | 1,015 | 11 s | pass | pass | 4,373 | 8 of 8 |
| HumanEval/122 | fast | 4 | 1,288 | 14 s | pass | pass | 8,433 | 7 of 8 |
| HumanEval/123 | fast | 4 | 707 | 8 s | pass | pass | 4,974 | 6 of 6 |
| HumanEval/124 | fast | 4 | 1,994 | 16 s | **miss** | pass | 6,042 | 6 of 9 |
| HumanEval/125 | fast | 5 | 1,579 | 15 s | pass | pass | 3,829 | 6 of 6 |
| HumanEval/126 | fast | 4 | 1,018 | 9 s | pass | pass | 6,551 | 6 of 6 |
| HumanEval/127 | fast | 5 | 1,999 | 20 s | pass | pass | 7,729 | 7 of 8 |
| HumanEval/128 | fast | 6 | 2,044 | 22 s | pass | pass | 4,245 | 6 of 6 |
| HumanEval/129 | standard | 28 | 13,832 | 2.4 min | pass | pass | 7,448 | 5 of 6 |
| HumanEval/130 | fast | 7 | 4,084 | 36 s | pass | pass | 12,216 | 6 of 6 |
| HumanEval/131 | fast | 4 | 911 | 9 s | pass | pass | 3,238 | 6 of 6 |
| HumanEval/132 | standard | 16 | 13,228 | 2.6 min | **miss** (c) | miss | 13,659 | 0 of 8 |
| HumanEval/133 | fast | 6 | 1,339 | 13 s | pass | pass | 4,999 | 6 of 6 |
| HumanEval/134 | fast | 5 | 1,685 | 16 s | **miss** | pass | 4,628 | 6 of 6 |
| HumanEval/135 | fast | 4 | 1,154 | 11 s | pass | pass | 3,068 | 8 of 8 |
| HumanEval/136 | fast | 4 | 952 | 9 s | pass | pass | 3,177 | 6 of 6 |
| HumanEval/137 | fast | 7 | 1,761 | 18 s | pass | pass | 7,068 | 6 of 6 |
| HumanEval/138 | fast | 3 | 747 | 7 s | pass | pass | 2,368 | 6 of 6 |
| HumanEval/139 | fast | 4 | 605 | 7 s | pass | pass | 2,449 | 6 of 6 |
| HumanEval/140 | fast | 8 | 3,857 | 36 s | pass | pass | 2,874 | 6 of 6 |
| HumanEval/141 | fast | 5 | 1,382 | 13 s | **miss** (c) | miss | 3,038 | 1 of 8 |
| HumanEval/142 | fast | 9 | 2,884 | 27 s | pass | pass | 7,874 | 6 of 6 |
| HumanEval/143 | fast | 9 | 1,897 | 20 s | pass | pass | 3,621 | 6 of 6 |
| HumanEval/144 | fast | 4 | 770 | 9 s | pass | pass | 3,108 | 6 of 6 |
| HumanEval/145 | fast to standard | 14 | 11,254 | 2.0 min | **miss** | miss | 28,069 | 0 of 8 |
| HumanEval/146 | fast | 5 | 1,563 | 14 s | pass | pass | 4,579 | 6 of 6 |
| HumanEval/147 | fast | 3 | 1,409 | 14 s | pass | pass | 7,264 | 6 of 6 |
| HumanEval/148 | fast | 4 | 1,026 | 10 s | pass | pass | 6,893 | 6 of 6 |
| HumanEval/149 | fast | 4 | 796 | 8 s | pass | pass | 7,171 | 6 of 6 |
| HumanEval/150 | fast | 4 | 736 | 7 s | pass | pass | 4,008 | 6 of 6 |
| HumanEval/151 | fast | 4 | 1,014 | 10 s | pass | pass | 6,431 | 1 of 8 |
| HumanEval/152 | fast | 4 | 619 | 7 s | pass | pass | 2,993 | 6 of 6 |
| HumanEval/153 | fast | 4 | 1,039 | 11 s | pass | pass | 4,229 | 6 of 6 |
| HumanEval/154 | fast | 8 | 2,477 | 26 s | pass | miss | 3,694 | 6 of 8 |
| HumanEval/155 | fast | 5 | 1,194 | 12 s | pass | pass | 2,964 | 8 of 8 |
| HumanEval/156 | fast | 4 | 897 | 8 s | pass | pass | 3,271 | 8 of 8 |
| HumanEval/157 | fast | 5 | 1,431 | 14 s | pass | pass | 3,011 | 6 of 6 |
| HumanEval/158 | fast | 4 | 682 | 8 s | pass | pass | 2,845 | 6 of 6 |
| HumanEval/159 | fast | 4 | 653 | 7 s | pass | pass | 3,051 | 6 of 6 |
| HumanEval/160 | fast | 4 | 991 | 10 s | pass | pass | 4,067 | 8 of 8 |
| HumanEval/161 | fast | 3 | 459 | 5 s | pass | pass | 1,799 | 6 of 6 |
| HumanEval/162 | fast | 4 | 787 | 8 s | pass | pass | 3,007 | 6 of 6 |
| HumanEval/163 | fast | 4 | 1,900 | 18 s | **miss** | pass | 6,788 | 2 of 8 |

## AIME 2025: 29 of 30

| Question | Lane | Calls | Tokens | Time | Score | Before | Tokens before | Earlier runs |
|---|---|---:|---:|---:|---|---|---:|---:|
| AIME 2025, no. 1 | direct | 2 | 603 | 4 s | pass | pass | 793 | 4 of 4 |
| AIME 2025, no. 2 | direct | 2 | 13,339 | 1.8 min | pass | pass | 13,668 | 3 of 3 |
| AIME 2025, no. 3 | direct | 2 | 2,904 | 22 s | pass | pass | 1,028 | 3 of 3 |
| AIME 2025, no. 4 | direct | 2 | 1,303 | 9 s | pass | pass | 1,484 | 3 of 3 |
| AIME 2025, no. 5 | direct | 2 | 4,769 | 41 s | pass | pass | 3,301 | 3 of 3 |
| AIME 2025, no. 6 | direct | 2 | 1,574 | 13 s | pass | pass | 1,463 | 3 of 3 |
| AIME 2025, no. 7 | direct | 2 | 4,582 | 47 s | pass | pass | 19,322 | 3 of 3 |
| AIME 2025, no. 8 | direct | 2 | 6,176 | 47 s | pass | pass | 1,456 | 3 of 3 |
| AIME 2025, no. 9 | direct | 2 | 15,841 | 1.9 min | pass | pass | 26,474 | 3 of 3 |
| AIME 2025, no. 10 | direct | 2 | 17,052 | 2.5 min | pass | pass | 15,044 | 3 of 3 |
| AIME 2025, no. 11 | direct | 2 | 20,949 | 2.9 min | pass | pass | 11,622 | 3 of 3 |
| AIME 2025, no. 12 | direct | 2 | 5,321 | 44 s | pass | pass | 4,959 | 3 of 3 |
| AIME 2025, no. 13 | direct | 2 | 13,804 | 2.2 min | pass | miss | 28,814 | 2 of 3 |
| AIME 2025, no. 14 | direct | 2 | 62,881 | 8.2 min | pass | pass | 40,478 | 3 of 3 |
| AIME 2025, no. 15 | direct | 2 | 62,492 | 8.5 min | **miss** | miss | 62,914 | 1 of 3 |
| AIME 2025, no. 16 | direct | 2 | 1,115 | 8 s | pass | pass | 1,533 | 3 of 3 |
| AIME 2025, no. 17 | direct | 2 | 1,002 | 7 s | pass | pass | 914 | 3 of 3 |
| AIME 2025, no. 18 | direct | 2 | 9,502 | 77 s | pass | pass | 6,926 | 3 of 3 |
| AIME 2025, no. 19 | direct | 2 | 1,615 | 10 s | pass | pass | 1,930 | 3 of 3 |
| AIME 2025, no. 20 | direct | 2 | 21,541 | 3.2 min | pass | pass | 22,214 | 3 of 3 |
| AIME 2025, no. 21 | direct | 2 | 3,750 | 32 s | pass | pass | 7,353 | 3 of 3 |
| AIME 2025, no. 22 | direct | 2 | 1,359 | 9 s | pass | pass | 1,248 | 3 of 3 |
| AIME 2025, no. 23 | direct | 2 | 17,344 | 2.5 min | pass | pass | 15,818 | 3 of 3 |
| AIME 2025, no. 24 | direct | 2 | 2,345 | 18 s | pass | pass | 4,711 | 2 of 3 |
| AIME 2025, no. 25 | direct | 2 | 11,415 | 93 s | pass | pass | 5,108 | 3 of 3 |
| AIME 2025, no. 26 | direct | 2 | 19,502 | 3.1 min | pass | pass | 3,511 | 3 of 3 |
| AIME 2025, no. 27 | direct | 2 | 2,363 | 16 s | pass | pass | 3,049 | 3 of 3 |
| AIME 2025, no. 28 | direct | 2 | 8,943 | 62 s | pass | pass | 38,139 | 3 of 3 |
| AIME 2025, no. 29 | direct | 2 | 5,163 | 38 s | pass | pass | 9,990 | 3 of 3 |
| AIME 2025, no. 30 | direct | 2 | 7,730 | 56 s | pass | pass | 18,094 | 3 of 3 |

## GPQA Diamond: 177 of 198

| Question | Lane | Calls | Tokens | Time | Score | Before | Tokens before | Earlier runs |
|---|---|---:|---:|---:|---|---|---:|---:|
| GPQA 000 | direct | 2 | 574 | 6 s | pass | pass | 235 | 4 of 4 |
| GPQA 001 | direct | 2 | 1,011 | 9 s | pass | pass | 3,045 | 3 of 3 |
| GPQA 002 | direct | 2 | 2,150 | 22 s | pass | pass | 824 | 3 of 3 |
| GPQA 003 | direct | 2 | 1,649 | 13 s | pass | pass | 1,779 | 3 of 3 |
| GPQA 004 | direct | 2 | 1,139 | 10 s | pass | pass | 1,285 | 3 of 3 |
| GPQA 005 | direct | 2 | 1,025 | 10 s | pass | pass | 1,783 | 3 of 3 |
| GPQA 006 | direct | 2 | 8,608 | 87 s | pass | pass | 3,298 | 3 of 3 |
| GPQA 007 | direct | 2 | 11,344 | 97 s | pass | pass | 6,151 | 3 of 3 |
| GPQA 008 | direct | 2 | 540 | 5 s | pass | pass | 599 | 3 of 3 |
| GPQA 009 | direct | 2 | 20,858 | 3.2 min | **miss** | pass | 14,537 | 1 of 3 |
| GPQA 010 | direct | 2 | 61,958 | 11.1 min | pass | miss | 11,800 | 1 of 3 |
| GPQA 011 | direct | 2 | 430 | 4 s | pass | pass | 689 | 3 of 3 |
| GPQA 012 | direct | 2 | 4,423 | 50 s | pass | pass | 2,707 | 3 of 3 |
| GPQA 013 | direct | 2 | 493 | 4 s | pass | pass | 439 | 3 of 3 |
| GPQA 014 | direct | 2 | 924 | 9 s | **miss** | miss | 798 | 0 of 3 |
| GPQA 015 | direct | 2 | 1,460 | 14 s | pass | pass | 4,492 | 3 of 3 |
| GPQA 016 | direct | 2 | 1,943 | 20 s | pass | pass | 999 | 3 of 3 |
| GPQA 017 | direct | 2 | 725 | 6 s | pass | pass | 721 | 3 of 3 |
| GPQA 018 | direct | 2 | 54,382 | 9.6 min | pass | pass | 26,113 | 3 of 3 |
| GPQA 019 | direct | 2 | 1,016 | 8 s | pass | pass | 1,323 | 3 of 3 |
| GPQA 020 | direct | 2 | 22,476 | 3.9 min | pass | pass | 1,547 | 3 of 3 |
| GPQA 021 | direct | 2 | 10,611 | 1.7 min | pass | pass | 1,290 | 3 of 3 |
| GPQA 022 | direct | 2 | 2,308 | 22 s | pass | pass | 3,881 | 3 of 3 |
| GPQA 023 | direct | 2 | 605 | 5 s | pass | pass | 564 | 3 of 3 |
| GPQA 024 | direct | 2 | 7,186 | 65 s | pass | pass | 4,759 | 2 of 3 |
| GPQA 025 | direct | 2 | 2,556 | 20 s | pass | pass | 1,071 | 2 of 3 |
| GPQA 026 | direct | 2 | 743 | 6 s | pass | pass | 870 | 3 of 3 |
| GPQA 027 | direct | 2 | 457 | 5 s | pass | pass | 163 | 3 of 3 |
| GPQA 028 | direct | 2 | 61,741 | 10.1 min | **miss** | miss | 61,730 | 0 of 3 |
| GPQA 029 | direct | 2 | 2,617 | 31 s | pass | pass | 1,203 | 3 of 3 |
| GPQA 030 | direct | 2 | 4,921 | 44 s | pass | pass | 5,385 | 3 of 3 |
| GPQA 031 | direct | 2 | 5,116 | 62 s | pass | pass | 11,568 | 3 of 3 |
| GPQA 032 | direct | 2 | 776 | 6 s | pass | pass | 682 | 3 of 3 |
| GPQA 033 | direct | 2 | 501 | 5 s | pass | pass | 548 | 3 of 3 |
| GPQA 034 | direct | 2 | 418 | 4 s | pass | pass | 614 | 3 of 3 |
| GPQA 035 | direct | 2 | 1,185 | 11 s | pass | pass | 1,020 | 3 of 3 |
| GPQA 036 | direct | 2 | 484 | 5 s | pass | pass | 901 | 3 of 3 |
| GPQA 037 | direct | 2 | 540 | 5 s | pass | pass | 519 | 3 of 3 |
| GPQA 038 | direct | 2 | 4,298 | 48 s | **miss** | miss | 802 | 0 of 3 |
| GPQA 039 | direct | 2 | 501 | 6 s | pass | pass | 545 | 3 of 3 |
| GPQA 040 | direct | 2 | 845 | 10 s | pass | pass | 912 | 3 of 3 |
| GPQA 041 | direct | 2 | 4,225 | 36 s | pass | pass | 9,658 | 3 of 3 |
| GPQA 042 | direct | 2 | 289 | 4 s | pass | pass | 1,162 | 3 of 3 |
| GPQA 043 | direct | 2 | 882 | 10 s | **miss** (d) | miss | 671 | 0 of 3 |
| GPQA 044 | direct | 2 | 783 | 7 s | pass | pass | 597 | 3 of 3 |
| GPQA 045 | direct | 2 | 832 | 6 s | pass | pass | 906 | 3 of 3 |
| GPQA 046 | direct | 2 | 7,303 | 65 s | pass | pass | 1,408 | 3 of 3 |
| GPQA 047 | direct | 2 | 695 | 7 s | pass | pass | 2,152 | 3 of 3 |
| GPQA 048 | direct | 2 | 394 | 4 s | pass | pass | 309 | 3 of 3 |
| GPQA 049 | direct | 2 | 579 | 6 s | pass | pass | 905 | 3 of 3 |
| GPQA 050 | direct | 2 | 1,488 | 14 s | pass | pass | 892 | 3 of 3 |
| GPQA 051 | direct | 2 | 714 | 7 s | pass | pass | 582 | 3 of 3 |
| GPQA 052 | direct | 2 | 5,241 | 53 s | pass | pass | 1,606 | 3 of 3 |
| GPQA 053 | direct | 2 | 1,040 | 8 s | pass | pass | 875 | 3 of 3 |
| GPQA 054 | direct | 2 | 550 | 5 s | pass | pass | 446 | 3 of 3 |
| GPQA 055 | direct | 2 | 1,539 | 16 s | pass | pass | 5,539 | 3 of 3 |
| GPQA 056 | direct | 2 | 615 | 6 s | pass | pass | 498 | 3 of 3 |
| GPQA 057 | direct | 2 | 532 | 6 s | pass | pass | 537 | 3 of 3 |
| GPQA 058 | direct | 2 | 21,823 | 3.6 min | pass | pass | 4,394 | 3 of 3 |
| GPQA 059 | direct | 2 | 8,763 | 92 s | pass | miss | 28,828 | 2 of 3 |
| GPQA 060 | direct | 2 | 2,001 | 24 s | pass | pass | 4,310 | 3 of 3 |
| GPQA 061 | direct | 2 | 821 | 9 s | pass | pass | 1,188 | 3 of 3 |
| GPQA 062 | direct | 2 | 772 | 9 s | pass | pass | 881 | 3 of 3 |
| GPQA 063 | direct | 2 | 32,734 | 4.9 min | pass | pass | 15,629 | 3 of 3 |
| GPQA 064 | direct | 2 | 1,908 | 21 s | pass | pass | 7,216 | 2 of 3 |
| GPQA 065 | direct | 2 | 62,018 | 10.2 min | **miss** | miss | 62,150 | 1 of 3 |
| GPQA 066 | direct | 2 | 496 | 6 s | pass | pass | 265 | 3 of 3 |
| GPQA 067 | direct | 2 | 1,095 | 11 s | **miss** | miss | 3,741 | 1 of 3 |
| GPQA 068 | direct | 2 | 369 | 4 s | pass | pass | 183 | 3 of 3 |
| GPQA 069 | direct | 2 | 17,704 | 3.1 min | pass | pass | 2,215 | 3 of 3 |
| GPQA 070 | direct | 2 | 546 | 6 s | **miss** (d) | miss | 931 | 0 of 3 |
| GPQA 071 | direct | 2 | 62,164 | 8.5 min | **miss** | pass | 62,103 | 2 of 3 |
| GPQA 072 | direct | 2 | 877 | 10 s | pass | miss | 2,973 | 1 of 3 |
| GPQA 073 | direct | 2 | 395 | 5 s | pass | pass | 430 | 3 of 3 |
| GPQA 074 | direct | 2 | 755 | 7 s | pass | pass | 1,027 | 3 of 3 |
| GPQA 075 | direct | 2 | 626 | 7 s | **miss** | pass | 694 | 3 of 3 |
| GPQA 076 | direct | 2 | 34,415 | 5.8 min | pass | pass | 61,939 | 4 of 4 |
| GPQA 077 | direct | 2 | 11,017 | 1.8 min | pass | pass | 14,646 | 3 of 3 |
| GPQA 078 | direct | 2 | 42,158 | 7.3 min | pass | pass | 61,952 | 3 of 3 |
| GPQA 079 | direct | 2 | 18,121 | 3.4 min | pass | pass | 2,733 | 3 of 3 |
| GPQA 080 | direct | 2 | 2,365 | 25 s | pass | pass | 524 | 3 of 3 |
| GPQA 081 | direct | 2 | 2,500 | 25 s | pass | pass | 2,348 | 3 of 3 |
| GPQA 082 | direct | 2 | 8,512 | 89 s | pass | pass | 1,235 | 3 of 3 |
| GPQA 083 | direct | 2 | 817 | 8 s | pass | pass | 13,143 | 3 of 3 |
| GPQA 084 | direct | 2 | 16,533 | 2.9 min | pass | pass | 1,420 | 3 of 3 |
| GPQA 085 | direct | 2 | 9,401 | 2.0 min | pass | pass | 14,920 | 3 of 3 |
| GPQA 086 | direct | 2 | 5,568 | 64 s | pass | pass | 12,927 | 3 of 3 |
| GPQA 087 | direct | 2 | 7,801 | 84 s | **miss** (d) | pass | 8,786 | 1 of 3 |
| GPQA 088 | direct | 2 | 42,795 | 7.9 min | **miss** | pass | 41,083 | 3 of 3 |
| GPQA 089 | direct | 2 | 12,191 | 2.0 min | pass | pass | 4,317 | 3 of 3 |
| GPQA 090 | direct | 2 | 4,239 | 41 s | pass | pass | 5,334 | 3 of 3 |
| GPQA 091 | direct | 2 | 2,284 | 22 s | pass | pass | 2,466 | 3 of 3 |
| GPQA 092 | direct | 2 | 168 | 3 s | pass | pass | 412 | 3 of 3 |
| GPQA 093 | direct | 2 | 2,846 | 28 s | pass | pass | 1,683 | 3 of 3 |
| GPQA 094 | direct | 2 | 3,367 | 36 s | pass | pass | 4,049 | 3 of 3 |
| GPQA 095 | direct | 2 | 210 | 2 s | pass | pass | 782 | 3 of 3 |
| GPQA 096 | direct | 2 | 1,392 | 13 s | pass | pass | 17,871 | 3 of 3 |
| GPQA 097 | direct | 2 | 32,081 | 5.7 min | pass | pass | 14,952 | 3 of 3 |
| GPQA 098 | direct | 2 | 11,113 | 1.7 min | pass | pass | 8,705 | 3 of 3 |
| GPQA 099 | direct | 2 | 1,004 | 10 s | pass | pass | 1,233 | 3 of 3 |
| GPQA 100 | direct | 2 | 2,946 | 29 s | pass | pass | 1,023 | 3 of 3 |
| GPQA 101 | direct | 2 | 23,201 | 4.0 min | pass | pass | 28,827 | 3 of 3 |
| GPQA 102 | direct | 2 | 499 | 6 s | pass | miss | 22,780 | 1 of 3 |
| GPQA 103 | direct | 2 | 32,784 | 5.7 min | **miss** | miss | 28,463 | 0 of 3 |
| GPQA 104 | direct | 2 | 17,593 | 3.2 min | pass | pass | 11,767 | 3 of 3 |
| GPQA 105 | direct | 2 | 1,147 | 10 s | pass | pass | 838 | 3 of 3 |
| GPQA 106 | direct | 2 | 31,186 | 6.5 min | pass | pass | 59,620 | 1 of 3 |
| GPQA 107 | direct | 2 | 25,325 | 4.4 min | pass | miss | 19,313 | 2 of 3 |
| GPQA 108 | direct | 2 | 61,940 | 11.1 min | **miss** | pass | 48,325 | 2 of 3 |
| GPQA 109 | direct | 2 | 6,356 | 64 s | pass | miss | 6,590 | 2 of 3 |
| GPQA 110 | direct | 2 | 12,152 | 2.2 min | **miss** | pass | 61,903 | 2 of 4 |
| GPQA 111 | direct | 2 | 21,393 | 3.6 min | pass | pass | 22,237 | 3 of 3 |
| GPQA 112 | direct | 2 | 14,047 | ~2.4 min | pass | pass | 9,639 | 3 of 3 |
| GPQA 113 | direct | 2 | 20,223 | ~3.4 min | pass | pass | 9,407 | 3 of 3 |
| GPQA 114 | direct | 2 | 5,447 | ~56 s | pass | pass | 1,134 | 3 of 3 |
| GPQA 115 | direct | 2 | 3,394 | ~35 s | **miss** | pass | 2,109 | 3 of 3 |
| GPQA 116 | direct | 2 | 10,549 | ~1.8 min | pass | miss | 10,470 | 0 of 3 |
| GPQA 117 | direct | 2 | 279 | ~3 s | pass | pass | 559 | 3 of 3 |
| GPQA 118 | direct | 2 | 2,329 | ~24 s | pass | pass | 2,019 | 3 of 3 |
| GPQA 119 | direct | 2 | 591 | ~7 s | **miss** (d) | miss | 862 | 0 of 3 |
| GPQA 120 | direct | 2 | 61,970 | ~10.5 min | pass | pass | 61,504 | 2 of 3 |
| GPQA 121 | direct | 2 | 565 | ~6 s | pass | pass | 752 | 3 of 3 |
| GPQA 122 | direct | 2 | 975 | ~10 s | pass | pass | 1,089 | 3 of 3 |
| GPQA 123 | direct | 2 | 12,874 | ~2.2 min | **miss** | miss | 35,778 | 0 of 3 |
| GPQA 124 | direct | 2 | 22,171 | ~3.8 min | pass | pass | 26,216 | 3 of 3 |
| GPQA 125 | direct | 2 | 11,065 | ~1.9 min | pass | miss | 16,640 | 2 of 3 |
| GPQA 126 | direct | 2 | 1,130 | ~12 s | pass | pass | 2,070 | 3 of 3 |
| GPQA 127 | direct | 2 | 9,142 | ~93 s | pass | pass | 10,563 | 3 of 3 |
| GPQA 128 | direct | 2 | 4,622 | ~48 s | pass | pass | 2,599 | 3 of 3 |
| GPQA 129 | direct | 2 | 42,575 | ~7.2 min | pass | miss | 61,980 | 1 of 3 |
| GPQA 130 | direct | 2 | 1,000 | ~11 s | pass | pass | 15,115 | 3 of 3 |
| GPQA 131 | direct | 2 | 12,796 | ~2.2 min | pass | miss | 4,207 | 2 of 3 |
| GPQA 132 | direct | 2 | 1,473 | ~16 s | pass | pass | 1,035 | 3 of 3 |
| GPQA 133 | direct | 2 | 5,829 | ~60 s | pass | pass | 4,047 | 3 of 3 |
| GPQA 134 | direct | 2 | 1,041 | ~11 s | pass | pass | 1,219 | 3 of 3 |
| GPQA 135 | direct | 2 | 62,054 | ~10.5 min | **miss** | pass | 61,704 | 2 of 3 |
| GPQA 136 | direct | 2 | 8,884 | ~91 s | pass | pass | 2,970 | 3 of 3 |
| GPQA 137 | direct | 2 | 1,165 | ~12 s | pass | pass | 1,430 | 3 of 3 |
| GPQA 138 | direct | 2 | 276 | ~3 s | pass | pass | 548 | 3 of 3 |
| GPQA 139 | direct | 2 | 1,384 | ~15 s | pass | pass | 5,422 | 3 of 3 |
| GPQA 140 | direct | 2 | 6,872 | ~70 s | pass | pass | 7,696 | 3 of 3 |
| GPQA 141 | direct | 2 | 10,427 | ~1.8 min | pass | miss | 4,872 | 1 of 3 |
| GPQA 142 | direct | 2 | 9,964 | ~1.7 min | pass | pass | 19,514 | 3 of 3 |
| GPQA 143 | direct | 2 | 49,208 | ~8.3 min | pass | pass | 33,419 | 3 of 3 |
| GPQA 144 | direct | 2 | 724 | ~8 s | pass | pass | 388 | 3 of 3 |
| GPQA 145 | direct | 2 | 2,225 | ~23 s | pass | pass | 5,487 | 3 of 3 |
| GPQA 146 | direct | 2 | 1,006 | ~11 s | pass | pass | 3,226 | 3 of 3 |
| GPQA 147 | direct | 2 | 399 | ~5 s | pass | pass | 754 | 3 of 3 |
| GPQA 148 | direct | 2 | 858 | ~9 s | pass | pass | 709 | 3 of 3 |
| GPQA 149 | direct | 2 | 4,471 | ~46 s | **miss** (d) | miss | 8,494 | 0 of 3 |
| GPQA 150 | direct | 2 | 835 | ~9 s | pass | pass | 815 | 3 of 3 |
| GPQA 151 | direct | 2 | 603 | ~7 s | pass | pass | 439 | 3 of 3 |
| GPQA 152 | direct | 2 | 551 | ~6 s | pass | pass | 535 | 3 of 3 |
| GPQA 153 | direct | 2 | 454 | ~5 s | pass | pass | 520 | 3 of 3 |
| GPQA 154 | direct | 2 | 1,418 | ~15 s | pass | pass | 2,381 | 3 of 3 |
| GPQA 155 | direct | 2 | 471 | ~5 s | pass | pass | 817 | 3 of 3 |
| GPQA 156 | direct | 2 | 1,070 | ~11 s | pass | pass | 950 | 3 of 3 |
| GPQA 157 | direct | 2 | 430 | ~5 s | pass | pass | 620 | 3 of 3 |
| GPQA 158 | direct | 2 | 785 | ~9 s | pass | pass | 2,051 | 3 of 3 |
| GPQA 159 | direct | 2 | 995 | ~11 s | pass | pass | 700 | 3 of 3 |
| GPQA 160 | direct | 2 | 1,873 | ~20 s | pass | pass | 2,784 | 3 of 3 |
| GPQA 161 | direct | 2 | 1,447 | ~15 s | pass | pass | 1,056 | 3 of 3 |
| GPQA 162 | direct | 2 | 4,079 | ~42 s | pass | pass | 6,023 | 3 of 3 |
| GPQA 163 | direct | 2 | 3,148 | ~32 s | pass | pass | 4,097 | 3 of 3 |
| GPQA 164 | direct | 2 | 677 | ~8 s | pass | pass | 530 | 3 of 3 |
| GPQA 165 | direct | 2 | 500 | ~6 s | pass | pass | 543 | 3 of 3 |
| GPQA 166 | direct | 2 | 465 | ~5 s | pass | pass | 538 | 3 of 3 |
| GPQA 167 | direct | 2 | 702 | ~8 s | pass | pass | 528 | 3 of 3 |
| GPQA 168 | direct | 2 | 535 | ~6 s | pass | pass | 560 | 3 of 3 |
| GPQA 169 | direct | 2 | 322 | ~4 s | pass | pass | 445 | 3 of 3 |
| GPQA 170 | direct | 2 | 631 | ~7 s | pass | pass | 678 | 3 of 3 |
| GPQA 171 | direct | 2 | 917 | ~10 s | pass | pass | 2,672 | 3 of 3 |
| GPQA 172 | direct | 2 | 1,938 | ~20 s | pass | pass | 5,257 | 3 of 3 |
| GPQA 173 | direct | 2 | 3,300 | ~34 s | pass | pass | 1,775 | 3 of 3 |
| GPQA 174 | direct | 2 | 1,065 | ~11 s | pass | pass | 3,062 | 3 of 3 |
| GPQA 175 | direct | 2 | 660 | ~7 s | pass | pass | 1,408 | 3 of 3 |
| GPQA 176 | direct | 2 | 781 | ~8 s | pass | pass | 1,925 | 3 of 3 |
| GPQA 177 | direct | 2 | 577 | ~6 s | pass | pass | 622 | 3 of 3 |
| GPQA 178 | direct | 2 | 8,111 | ~83 s | pass | pass | 3,520 | 3 of 3 |
| GPQA 179 | direct | 2 | 985 | ~11 s | pass | pass | 1,133 | 3 of 3 |
| GPQA 180 | direct | 2 | 363 | ~4 s | pass | pass | 547 | 3 of 3 |
| GPQA 181 | direct | 2 | 405 | ~5 s | pass | pass | 263 | 3 of 3 |
| GPQA 182 | direct | 2 | 590 | ~7 s | pass | pass | 690 | 3 of 3 |
| GPQA 183 | direct | 2 | 840 | ~9 s | pass | pass | 553 | 3 of 3 |
| GPQA 184 | direct | 2 | 13,968 | ~2.4 min | pass | pass | 27,598 | 3 of 3 |
| GPQA 185 | direct | 2 | 30,469 | ~5.2 min | pass | pass | 4,130 | 3 of 3 |
| GPQA 186 | direct | 2 | 698 | ~8 s | pass | pass | 604 | 3 of 3 |
| GPQA 187 | direct | 2 | 687 | ~8 s | pass | pass | 929 | 3 of 3 |
| GPQA 188 | direct | 2 | 1,311 | ~14 s | pass | pass | 1,079 | 3 of 3 |
| GPQA 189 | direct | 2 | 3,454 | ~36 s | pass | pass | 2,671 | 3 of 3 |
| GPQA 190 | direct | 2 | 464 | ~5 s | pass | pass | 587 | 3 of 3 |
| GPQA 191 | direct | 2 | 527 | ~6 s | pass | pass | 484 | 3 of 3 |
| GPQA 192 | direct | 2 | 1,133 | ~12 s | pass | pass | 799 | 3 of 3 |
| GPQA 193 | direct | 2 | 677 | ~8 s | pass | pass | 543 | 3 of 3 |
| GPQA 194 | direct | 2 | 2,547 | ~26 s | pass | pass | 1,349 | 3 of 3 |
| GPQA 195 | direct | 2 | 576 | ~6 s | pass | pass | 481 | 3 of 3 |
| GPQA 196 | direct | 2 | 6,909 | ~71 s | **miss** (d) | miss | 3,638 | 0 of 3 |
| GPQA 197 | direct | 2 | 867 | ~9 s | pass | pass | 763 | 3 of 3 |
