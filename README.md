# Shockwave

**Turning a local 35B mixture-of-experts model into a daily coding partner at \$0 API cost.**

Shockwave is an adaptive OpenAI-compatible inference router and prospective coding controller built for local models such as **Qwen4-35B-A3B** running on **Basalt** (or any OpenAI-compatible local backend, e.g., on a single NVIDIA DGX Spark).

Ask Qwen4-35B-A3B to solve hard multi-language programming tasks blind in a single pass, and it clears fewer than 20% of them. Put the exact same weights inside Shockwave, and it solves **93.3% (210 / 225)** of Exercism's Polyglot benchmark — including **100% on Python (34/34)** and **100% on C++ (26/26)** — and **90.3% (390 / 432)** on a 432-item general benchmark spanning coding, graduate science, and competition math.

---

## Why Shockwave Exists

Local models rarely fail on everyday engineering because the weights are too weak. They fail for two structural reasons:

1. **Brittle global inference settings.** Standard advice sets `temperature = 0.0` for all coding and `1.0` for prose. Controlled measurements show the real divider is **chain length**, not code vs. prose:
   - Short single-shot functions (HumanEval+, ~550 output tokens) win at `temperature = 0.0` (`152 / 164` vs. `143 / 164`, zero regressions, 21% fewer tokens).
   - Long reasoning chains and multi-turn tool loops need `temperature = 1.0` to escape autoregressive repetition traps. In a controlled paired experiment across 22 exercises holding engine, tools, and prompt identical, changing only temperature from `0.5` to `1.0` cut verbatim repetition loops from **8/22 to 0/22** (exact McNemar `p = 0.0078`), reduced total tokens by **53.5%**, cut wall time by **23.0%**, and raised passing solutions from `16/22` to `18/22`.
2. **Blindfolded single-file coding.** Handing a model one isolated file without sibling source files, build configs, or compiler/test feedback forces it to guess unseen project structure. Shockwave gives the model read-only repository exploration tools, structured file editing, full compiler/test output, prospective framing, acceptance-command certification, and rollback verification.

---

## Benchmark Results

All local numbers below were measured on a single desk-side **NVIDIA DGX Spark** running **Qwen4-35B-A3B** (`MXFP8` 8-bit weights) on **Basalt** at **\$0.00 API cost**.

### 1. 432-Item General Suite (Coding, Science, Competition Math)

| Benchmark Suite | Shockwave Mode | Router Only | Full Shockwave | Accuracy |
|---|---|---:|---:|---:|
| HumanEval+ (single-shot Python) | `temp = 0.0` | 152 / 164 | 152 / 164 | **92.7%** |
| GPQA Diamond (graduate science) | `temp = 1.0` | 176 / 198 | 176 / 198 | **88.9%** |
| AIME 2025 (competition math) | `temp = 1.0` | 30 / 30 | 30 / 30 | **100.0%** |
| LiveCodeBench v6 (algorithmic coding) | `temp = 1.0` + Self-Test Loop | 27 / 40 (67.5%) | 32 / 40 | **80.0%** |
| **Overall 432-Item Suite** | **Auto** | **385 / 432 (89.1%)** | **390 / 432** | **90.3%** |

### 2. Exercism Polyglot (225 Multi-Language Problems: C++, Go, Java, JS, Python, Rust)

| Configuration | Pass Rate | Problems Solved | Key Difference |
|---|---:|---:|---|
| Blind single-shot baseline | 18.5% | 29 / 157 | Single write without sibling files or compiler feedback (Aider 1st-pass: 21.8%, 49/225) |
| Standard two-pass harness (Aider) | 68.0% | 153 / 225 | Two edit-and-test attempts with single-file focus |
| Repo tools + 4 test rounds (bare control) | 89.8% | 202 / 225 | Read-only repo tools, structured edits, full compiler/test logs, neutral prompt |
| **Full Shockwave coding system** | **93.3%** | **210 / 225** | Same repo tools & 4 test rounds + Shockwave routing & prospective framing |

**Per-language breakdown (Full Shockwave):**
- **Python:** 100.0% (34 / 34)
- **C++:** 100.0% (26 / 26)
- **JavaScript:** 98.0% (48 / 49)
- **Go:** 92.3% (36 / 39)
- **Java:** 89.4% (42 / 47)
- **Rust:** 80.0% (24 / 30)

---

## Architecture

```text
shockwave/
├── router.py      # OpenAI-compatible HTTP router (:8001) with hybrid chain-length temperature
│                  # routing, tool-call reasoning preservation, X-Shockwave-* audit headers,
│                  # per-query trace logging, and live backend health/metrics
├── action_gate.py # Optional 3-layer pre-action/pre-reply verification gate (exempts coding/work
│                  # by default and preserves caller temperature/effort on retry to keep KV cache)
├── client.py      # Zero-dependency SSE streaming & parallel batch client (prefix-preserving
│                  # RadixCache batching, fail-closed premature-EOF guard, <think> splitting)
├── coding.py      # Prospective multi-turn coding controller (Tier 1 repo/edit/test loop,
│                  # failure-only evidence reset, acceptance-command certification, rollback
│                  # re-verification, optional Tier 2 isolated adversarial verification)
└── mcp_server.py  # FastMCP server + CLI exposing ask, batch, verify, check_code, and code
tests/
├── test_coding.py # Unit & regression tests for the coding controller
└── test_router.py # Unit & regression tests for routing, action gate, and KV-preserving retries
```

### Key Design Invariants

- **Hybrid chain-length temperature routing & transparent audit headers (`router.py`, `action_gate.py`):** Routes short single-shot prompts and deterministic classifiers to `temperature = 0.0`, while routing deep reasoning, review, coding, and multi-turn tool loops to `temperature = 1.0`. Preserves full reasoning effort when tools are active (`task_hint="coding"`), exempts `coding`/`work` from the default Action Gate so iterative tool calls are never silently rewritten, preserves caller effort/temperature on gated retries so KV prefixes stay warm, emits `X-Shockwave-Route`/`Temp`/`Effort`/`Gate` response headers, and records full per-query trace fields on every request.
- **Prospective framing (`coding.py`):** Instructs the model to (1) inspect sibling files, types, and build configs before writing, (2) anticipate edge cases and invariants before drafting, and (3) decide cleanly rather than stalling on minor ambiguities.
- **Strict certification & rollback (`coding.py`):** Exploratory diagnostic commands run by the model never clear the dirty flag or certify `passed=True` when a configured acceptance `test_cmd` exists. On regression rollback, newly created post-snapshot files are cleaned up and the acceptance command is re-executed before certifying.
- **Fail-closed streaming (`client.py`):** Premature SSE EOF before `finish_reason` / `[DONE]` returns `ok=False` instead of silently passing truncated output downstream.

---

## Quickstart

### 1. Start the Shockwave Router

Point `shockwave/router.py` at your local Basalt (or OpenAI-compatible) inference server (default backend `http://127.0.0.1:8091`):

```bash
python3 shockwave/router.py \
  --host 0.0.0.0 \
  --port 8001 \
  --backends http://127.0.0.1:8091
```

Query health and live routing status:

```bash
curl -s http://127.0.0.1:8001/health
```

### 2. Use the Client or Coding Controller

Set `SHOCKWAVE_URL` (defaults to `http://127.0.0.1:8001`):

```bash
export SHOCKWAVE_URL=http://127.0.0.1:8001
```

Run a coding task against a repository with an acceptance test command:

```python
from shockwave.coding import run_coding_task

result = run_coding_task(
    task="Fix the edge case in parser.py where empty lines raise IndexError.",
    repo_dir="/path/to/repo",
    test_cmd="pytest tests/test_parser.py",
    max_turns=8,
    max_test_runs=4,
    verify=True,
)
print(result["passed"], result["files_written"])
```

### 3. Run as an MCP Server (Claude Code / Antigravity / Codex)

Requires `mcp` (`pip install mcp`):

```bash
python3 shockwave/mcp_server.py
```

Or use the built-in CLI mode without MCP:

```bash
python3 shockwave/mcp_server.py --cli status
python3 shockwave/mcp_server.py --cli check path/to/file.py
```

### 4. Run Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Acknowledgments

- `shockwave/router.py` builds on the upstream router from [`bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark`](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark) and runs against **Basalt** with Qwen4-35B-A3B MXFP8 weights.

## License

MIT License — see [LICENSE](LICENSE).
