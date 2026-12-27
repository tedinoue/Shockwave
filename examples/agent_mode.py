"""Agent mode: give Shockwave a job, read its questions, answer them, and let the same job go on.

    python3 examples/agent_mode.py --base-url http://127.0.0.1:8091 --model YOUR-MODEL --image python:3.12
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shockwave" / "harness"))
import tbench_shockwave_agent_v16 as shockwave
from unified_432_runner import IsolatedDockerEnv, _chat_waiting

JOB = """Write /app/customers.py with a function dedupe(rows). Each row is a dict with "name", "email" and "updated" (an ISO date).
Remove duplicate customers and keep the latest row of each. Return the rows that are left, in their original order."""


def your_agent_answers(questions):
    """Put your own agent here: a model call, a lookup in your spec, or a person in a chat."""
    print(json.dumps(questions, indent=2))
    return "Two rows are the same customer when their emails match, ignoring capitals. The name does not count."


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", default="http://127.0.0.1:8091")
    p.add_argument("--model", required=True)
    p.add_argument("--image", default="python:3.12", help="a Docker image with bash and what your project needs")
    p.add_argument("--logs", type=Path, default=Path("agent_mode_logs"))
    a = p.parse_args()

    env = IsolatedDockerEnv("shockwave-agent-mode", a.image)
    env.start()             # the container holds the work: keep it until the job is really over
    try:
        common = dict(environment=env, base_url=a.base_url, model=a.model, chat_fn=_chat_waiting, auto_scale=True, may_ask=True)
        job, logs = JOB, a.logs / "1"
        result = await shockwave.run_v16_pipeline(instruction=job, logs_dir=logs, **common)
        print(result["final_content"])

        if result["questions"]:
            answer = your_agent_answers(result["questions"])
            saved = json.loads(max(logs.glob("messages_ckpt_*_handover.json")).read_text())
            job += "\n\n" + answer
            result = await shockwave.run_v16_pipeline(
                instruction=job, logs_dir=a.logs / "2",
                go_on={"messages": saved["messages"], "notebook": saved["notebook"], "tier": result["active_tier"], "message": answer}, **common)
            print(result["final_content"])

        print("finished:", result["finished"], "| stopped:", result["stopped_reason"] or "no", "| open questions:", len(result["questions"]))
        await env.download_file("/app/customers.py", str(a.logs / "customers.py"))
    finally:
        env.stop()


asyncio.run(main())
