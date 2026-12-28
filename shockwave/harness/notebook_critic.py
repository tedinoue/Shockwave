"""The critic's check of one notebook item (Ted 2026-12-25; spec section 1, "The notebook", step 2): a conversation of its own, a few short commands in a folder of its own.

Ted 05:43: that a claim could not be broken does not mean that it is verified, so CERTIFIED and HOLDS SO FAR are different verdicts.
CONTENT-JUDGMENT-REVIEWED: the model gives the verdict through a tool with fixed words; this file runs commands and passes the words on."""
from __future__ import annotations

import asyncio
import inspect
import json
import shlex
import time
from typing import Any

import places as _places

VERDICTS = ("CERTIFIED", "HOLDS SO FAR", "REFUTED", "TOO BROAD", "NOT SETTLED")
MAX_COMMANDS = 8
COMMAND_SECONDS = 60
OUT_CHARS = 6000
THINKING = 16384

SYSTEM = """You are the critic in a team that solves a programming task. The coder keeps a notebook, and everybody builds on what stands in it. You check ONE item of it.
Judge exactly what the item says, not whether it sounds reasonable. Separate what was measured from what was only concluded, and see for which inputs it was measured.
When you test a rule, write it as your own code from the words of the item, every condition and every special value included, and not from the coder's script or from what the item probably meant. If you have to change something or fill a gap to make it work, that is your finding: the item as it stands is REFUTED or TOO BROAD, not certified.
Then try to break it:
- Go beyond the item's own evidence: the next sizes up, and shapes it did not try (nothing can move, everything is equal, one block repeated, the smallest pieces next to each other). Repeating its tests shows nothing new.
- Look for a condition its reason leaves out. If it says something is ruled out or impossible, look for a way that was not tried.
- If its evidence is a failing case, compute that case with your own code first and print every intermediate value. Then compare them one by one with what the coder's script computed: the script may be wrong, not the idea.
- If the words of the item can be read in two ways, say which reading you checked.
You have a shell in the coder's container. You may run up to """ + str(MAX_COMMANDS) + """ commands, """ + str(COMMAND_SECONDS) + """ seconds each. Read what you need; write only in your own folder, {folder}, and change nothing of the coder's. Run something whenever it can settle the question.
Your verdict says what has been SHOWN, not what you believe. When you search for a counterexample and find none, you have shown that the cases you ran are fine, and nothing about the others: the item can still fail at the next size, or on a shape nobody thought of. So keep CERTIFIED and HOLDS SO FAR strictly apart.
Finish by calling submit_check with one of these verdicts:
CERTIFIED: shown for everything the item claims. Every case it covers was run, or an argument that covers all of them was checked step by step; say which.
HOLDS SO FAR: all tests passed, but they cover only a part of what the item claims and there is no complete argument. This is not certified, however many tests passed.
REFUTED: you have a case or an argument that shows it is wrong; give it.
TOO BROAD: the evidence is sound but covers less than the item says; write the item as it should read.
NOT SETTLED: you could not find out.
Copy sizes and counts from your output, not from memory."""

TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {"name": "bash", "description": f"Run a shell command ({COMMAND_SECONDS} seconds at most).",
                                      "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "submit_check", "description": "Your result. Ends the check.", "parameters": {"type": "object", "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "note": {"type": "string", "description": "For the notebook, 80 words at most: what you ran or worked out, with the numbers; for REFUTED the case that breaks it."},
        "not_covered": {"type": "string", "description": "For HOLDS SO FAR and TOO BROAD: what the evidence does not cover."},
        "should_read": {"type": "string", "description": "For TOO BROAD: the item as it should read."}}, "required": ["verdict", "note"]}}},
]
SUBMIT = {"type": "function", "function": {"name": "submit_check"}}


async def check_item(*, item: str, number: int, instruction: str, environment: Any, chat_fn: Any, base_url: str, model: str, effort: str) -> dict[str, Any]:
    """One check (see _check_item). Nothing of it stays behind, also when it breaks: no process it put in the background, no files in the checkpoints."""
    try:
        return await _check_item(item=item, number=number, instruction=instruction, environment=environment, chat_fn=chat_fn, base_url=base_url, model=model, effort=effort)
    finally:
        try:
            folder = _places.of(environment).text(f"/tmp/critic_{number}")
            await environment.exec(f"pkill -9 -f '[/]{folder[1:]}/' ; rm -rf {folder}", timeout_sec=20)
        except Exception:
            pass


async def _check_item(*, item: str, number: int, instruction: str, environment: Any, chat_fn: Any, base_url: str, model: str, effort: str) -> dict[str, Any]:
    """{"verdict", "note", "not_covered", "should_read", "commands", "tokens", "wall_s", "log"}. A check that breaks raises; the caller logs it and the item stays unchecked."""
    folder, t0, tokens, log, used = _places.of(environment).text(f"/tmp/critic_{number}"), time.monotonic(), 0, [], 0
    m: list[dict[str, Any]] = [{"role": "system", "content": _places.of(environment).text(SYSTEM).replace("{folder}", folder)},
                               {"role": "user", "content": f"THE TASK\n{instruction}\n\nTHE NOTEBOOK ITEM TO CHECK\n{item}"}]
    sig = inspect.signature(chat_fn).parameters
    kw = {k: v for k, v in {"reasoning_effort": effort, "reasoning_budget_tokens": THINKING}.items() if k in sig}
    for step in range(MAX_COMMANDS + 4):
        last = used >= MAX_COMMANDS or step == MAX_COMMANDS + 3
        res = await asyncio.to_thread(chat_fn, base_url, model, m, TOOLS, SUBMIT if last else "auto", 24576, **kw)
        tokens += int((res.get("usage") or {}).get("completion_tokens") or 0)
        calls = res.get("tool_calls") or []
        m.append({"role": "assistant", "content": res.get("content") or "", **({"reasoning_content": res["reasoning_content"]} if res.get("reasoning_content") else {}),
                  **({"tool_calls": calls} if calls else {})})      # with its thinking, as in the coder's own loop
        log.append({"say": (res.get("content") or "")[:4000], "calls": [c["function"] for c in calls]})
        done, ran_now = None, any(c["function"]["name"] == "bash" for c in calls)
        for c in calls:
            try:
                a = json.loads(c["function"].get("arguments") or "{}")
                a = a if isinstance(a, dict) else {}
            except json.JSONDecodeError:
                a = {}
            if c["function"]["name"] == "submit_check":
                if ran_now and not last:
                    out = "NOT taken: you called it together with a command. Read what the command prints first."
                elif not used and a.get("verdict") != "NOT SETTLED" and not last:
                    out = "NOT taken: nothing was run. Settle it with a command, however small; an argument alone has been wrong too often."
                elif a.get("verdict") in VERDICTS and str(a.get("note") or "").strip():
                    done = {k: str(a.get(k) or "").strip() for k in ("verdict", "note", "not_covered", "should_read")}
                    out = "Taken."
                else:
                    out = "NOT taken: verdict must be one of " + ", ".join(VERDICTS) + ", and note must not be empty."
            elif used >= MAX_COMMANDS:
                out = "No commands left. Call submit_check now."
            elif c["function"]["name"] != "bash" or not str(a.get("command") or "").strip():
                out = "There are two tools: bash with a command, and submit_check."
            else:
                used += 1
                try:
                    ex = await environment.exec(f"mkdir -p {folder} && cd {folder} && nice -n 19 bash -c {shlex.quote(a['command'])}", timeout_sec=COMMAND_SECONDS)
                    out = f"exit_code={ex.return_code}\n{((ex.stdout or '') + (ex.stderr or ''))[-OUT_CHARS:]}"
                except Exception as exc:
                    out = f"The command failed or ran into the {COMMAND_SECONDS} seconds: {str(exc)[:300]}"
                out += f"\n[{MAX_COMMANDS - used} commands left]"
            log[-1].setdefault("out", []).append(out[-1500:])
            m.append({"role": "tool", "tool_call_id": c["id"], "content": out})
        if done:
            return {**done, "commands": used, "tokens": tokens, "wall_s": round(time.monotonic() - t0, 1), "log": log}
        if not calls:
            m.append({"role": "user", "content": "Call submit_check with your result."})
    raise RuntimeError("the critic gave no result")


def to_coder(n: int, r: dict[str, Any]) -> str:
    """What the coder reads when a check is done."""
    v = r["verdict"]
    head = f"[CRITIC — CHECKED #{n}: {v}]"
    if v == "CERTIFIED":
        return head + f" {r['note']}"
    if v == "HOLDS SO FAR":
        return head + f" {r['note']}" + (f" Not covered: {r['not_covered']}" if r["not_covered"] else "") + "\nThis is not proof. Before your final solution rests on it, find an argument for all inputs, or use a method that has one."
    if v == "REFUTED":
        return head + f" {r['note']}\nCross it out, or show with a run why the critic is wrong. Do not build on it meanwhile."
    if v == "TOO BROAD":
        return head + f" {r['note']}" + (f" Not covered: {r['not_covered']}" if r["not_covered"] else "") + (f"\nIt should read: {r['should_read']}" if r["should_read"] else "") \
            + "\nWhat it ruled out beyond its evidence is open again."
    return head + f" {r['note']}\nTreat it as open."
