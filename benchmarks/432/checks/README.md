# Checks

Programs we used to look behind the official scores. They need Python 3 or a C++ compiler and no network.

| File | What it does | How to run it |
|---|---|---|
| `arc193_d_brute_force.cpp` | Finds the least number of moves for every pair of rows of a given length. Writes `in.txt` (input for the solution) and `want.txt` (the right answers). | `g++ -O2 -o bf arc193_d_brute_force.cpp && ./bf 1 8 && python3 arc193_d_solution.py < in.txt \| cmp - want.txt` |
| `arc193_d_solution.py` | Our solution, as the model wrote it | |
| `arc194_e_counterexamples.cpp` | For X, Y and a length: finds pairs of strings that the formula in our solution takes for equal although they are not | `g++ -O2 -o ce arc194_e_counterexamples.cpp && ./ce 2 3 16` |
| `arc194_e_solution.py` | Our solution, as the model wrote it. **Wrong for some inputs.** | |
| `arc194_e_normal_form.py` | A fast and correct method, compared with slow rewriting on all strings up to length 12 | `python3 arc194_e_normal_form.py` |
| `abc398_g_game_solver.py` | Plays the game perfectly on every position up to a given number of vertices and compares the winner with the rule in our solution | `python3 abc398_g_game_solver.py 10` |
| `abc396_e_check.py` | Decides whether an answer is a valid sequence with the smallest sum | needs the tests of the problem from LiveCodeBench, see the file |
| `humaneval_text_check.py` | Compares our answers and the expected ones with the text of four HumanEval+ tasks | needs the tests of HumanEval+, see the file |
