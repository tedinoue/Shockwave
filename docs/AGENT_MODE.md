# Agent mode

Most coding jobs are not settled in one message. Whoever gives the job leaves something open, sees the result, and says what to change. Agent mode lets Shockwave work that way with **the agent that called it**, or with a person in a chat:

1. Your agent gives Shockwave a job.
2. Where a sentence of the job can be read two ways, Shockwave's coder **asks**. It normally goes on with the likelier reading, so your agent gets finished work and the question together.
3. Your agent **answers**, or asks for a change, and **the same job goes on**: same conversation, same files, no new planning.

New in 0.22.0. The MCP tools have it switched on. In Python it is off unless you ask for it, because in a benchmark nobody can answer.

## Over MCP

Any agent that speaks MCP can use agent mode through four tools of `shockwave/mcp_server.py`:

| Tool | What it does |
|---|---|
| `shockwave_start(task, repo_dir, test_cmd, allowed_paths)` | starts a job and returns at once with a `job_id` and a `notify` command |
| `shockwave_result(job_id)` | the state of the job, the coder's report, its questions, and the files it changed |
| `shockwave_continue(job_id, message)` | the job goes on with your answer or your next wish, under a **new** `job_id` |
| `shockwave_cancel(job_id)` | ends the job |

Set it up with environment variables for the MCP server. The machine needs Docker, and the image needs `bash`, `tar`, and whatever your project and its tests use:

```json
{
  "mcpServers": {
    "shockwave": {
      "command": "python3",
      "args": ["/path/to/Shockwave/shockwave/mcp_server.py"],
      "env": {
        "SHOCKWAVE_JOBS_BASE_URL": "http://127.0.0.1:8091",
        "SHOCKWAVE_JOBS_IMAGE": "your-image",
        "SHOCKWAVE_JOBS_MODEL": "your-model",
        "SHOCKWAVE_URL": "http://127.0.0.1:8001"
      }
    }
  }
}
```

The server needs the Python package `mcp`, and the four tools need Linux or macOS. (Full jobs were run on Linux. On macOS we have run only the tests, which need neither Docker nor a model.) `SHOCKWAVE_JOBS_BASE_URL` is the address of your model server itself. `SHOCKWAVE_URL` is the address of the Shockwave router, which the other tools of this server (`spark_ask` and so on) use; agent mode does not need it. Without `SHOCKWAVE_JOBS_MODEL`, the model server is asked. Jobs are kept in `~/.cache/shockwave_jobs`; `SHOCKWAVE_JOBS_DIR` changes that. Nothing is deleted there by itself.

**How your agent learns that a job has ended.** Coding can take minutes or hours, so no call waits for it. Run the `notify` command in the background: it ends when the job ends and prints the result. An agent without a shell asks `shockwave_result` again later. It can also pass `wait_s`, but that call then holds the agent.

**The five states:** `running`; `done` (it may still have questions); `needs_answer` (the coder stopped to ask); `not_good` (with a `reason`); `cancelled`.

**When your files change.** The job works on a copy in a container without a network. Changes come into your project only if the coder finished, your `test_cmd` passes on the final files, every changed file lies inside `allowed_paths`, and nobody changed the same files in the meantime. Otherwise your project stays as it was, and `reason` names a diff. Files that git ignores and links made in the container are never brought in. Nothing is committed: read the change as you would read a colleague's.

The same jobs work from a shell: `python3 shockwave/jobs.py start "..." /path/to/project --test-cmd "..."`, then `result`, `wait`, `continue` and `cancel`.

## From Python

Underneath, agent mode is two arguments of `run_v16_pipeline` in `shockwave/harness/tbench_shockwave_agent_v16.py`:

| Argument | What it does |
|---|---|
| `may_ask=True` | Somebody can answer. The coder gets the tool `ask_caller` and the rules for using it. |
| `go_on={...}` | An earlier job goes on with your next message. |

They work separately. You can continue a job that asked nothing, for example to request a change.

**[examples/agent_mode.py](../examples/agent_mode.py)** is a complete program: it gives a job, reads the questions, answers, and continues. Put your own agent into `your_agent_answers`. It needs Docker, a model server with the OpenAI protocol, and an image with `bash` and whatever your project needs:

```bash
python3 examples/agent_mode.py --base-url http://127.0.0.1:8091 --model YOUR-MODEL --image python:3.12
```

## What a question looks like

Questions come back as data in `result["questions"]`, so an agent can act on them without searching through prose. The example program asks for a function that removes duplicate customers, and does not say what makes two rows the same customer. When we ran it, this came back together with the finished function (the `built` text is shortened):

```json
{
  "sentence": "Remove duplicate customers and keep the latest row of each.",
  "case": "Rows: {\"name\":\"Ann\",\"email\":\"ann@x.com\",\"updated\":\"2024-01-01\"} and {\"name\":\"Ann Lee\",\"email\":\"ann@x.com\",\"updated\":\"2024-02-01\"}. Same email, different names.",
  "readings": [
    {
      "reading": "Customer identity is the email address.",
      "gives": "These two are duplicates; only the 2024-02-01 row is kept."
    },
    {
      "reading": "Customer identity is the (name, email) pair.",
      "gives": "Different names means different customers; both rows are kept."
    }
  ],
  "built": "I go with email as the customer identity [...] Will switch to (name, email) if told otherwise.",
  "stopped": false,
  "by": "coder"
}
```

The program answered: "Two rows are the same customer when their emails match, ignoring capitals. The name does not count." The job went on, and the coder changed the function to ignore capitals.

| Field | Meaning |
|---|---|
| `sentence` | the words of the job the question is about |
| `case` | one concrete situation in which the readings differ |
| `readings` | the ways to read it, and what each one gives in that case |
| `built` | the reading the coder went on with, and why |
| `stopped` | `true` if the coder stopped to wait for the answer |
| `by` | who asked; at present always `coder` |

Code checks every question before it is accepted. The sentence must stand in the job word for word, there must be a concrete case, and at least two readings must give different results. Otherwise the coder is told what is missing. This keeps out vague questions such as "Is this all right?".

## What your agent does with the result

| Result | Meaning | Next step |
|---|---|---|
| `finished` is true, `questions` is empty | done, nothing was asked | check the work |
| `finished` is true, `questions` has entries | done, with a reading chosen for each question | if `built` is what you meant, there is nothing to do; otherwise continue with your answer |
| `stopped_reason` is `"question"` | nothing useful could be done without the answer | answer and continue |
| anything else | the run ended early | read `stopped_reason` and `final_content` |

## Continuing a job

At the hand-over, Shockwave saves the conversation in `logs_dir` as `messages_ckpt_tNNN_handover.json`. Pass it back with your next message:

```python
saved = json.loads(max(logs.glob("messages_ckpt_*_handover.json")).read_text())

result = await run_v16_pipeline(
    instruction=job + "\n\n" + answer,        # the job and everything said since
    go_on={
        "messages": saved["messages"],
        "notebook": saved["notebook"],
        "tier": result["active_tier"],
        "message": answer,                    # only the new words
    },
    may_ask=True,                             # it may ask again
    logs_dir=next_logs,                       # a new folder for each round
    ...                                       # environment, model and the rest as before
)
```

**Keep the environment.** The conversation refers to files, so the job has to go on in the same container or in one with the same files.

A continued job skips the choice of lane and the planning. "Nothing needs to change" is an accepted answer. You can go on as often as you like.

## Does it work?

What we have seen so far, all with Qwen4-35B-A3B and an uncensored variant of it:

- **An answer can repair a job.** One of our own jobs had a sentence with two readings. The coder asked but built the wrong one. After one answer the job went on and passed all 59 checks, which it had never seen.
- **A real feature took three rounds.** A page that refreshes itself when it is shown came back with a question and with something nobody had asked for. Two more messages put it right, and it passed all 8 checks.
- **It asks seldom.** In ten different jobs of our own, given once each to the version we released as a candidate, it asked one question, and it was a fair one.
- **It does not always ask when it should.** In the job with the two readings, we made sure that the critic pointed out both of them. With the first wordings the coder asked in none of 10 tries, and with nearly the wording we released in 3 of 5.

These are small numbers. Read the result as you would read a colleague's work, whether or not there are questions.

## Limits

- **The coder decides whether to wait.** If your job says "wait for my answer", it may still go on with the likelier reading.
- **Not every entry can ask.** The MCP tool `spark_code` and `run_coding_task` use the simple edit-and-test loop, without questions.
- **The container gets a copy of the whole project folder** except `.git` and links that lead out of it, so files with secrets in it are visible to the coder. Keep them outside, or give it a clean checkout.
- **It is not a security boundary.** The answer goes to the model as a message. If your agent passes on text from strangers, the coder reads that too.
