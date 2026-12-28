"""The coder's notebook (Ted 2026-12-25; spec section 1, "The notebook"). What was learned, how it is known, and what the others noted under it.

An item is never deleted or rewritten: a wrong one is crossed out with the reason. Pure Python, no model calls, no judgment of the words.
CONTENT-JUDGMENT-REVIEWED: stores and prints what the coder, the critic and the mentor write; checks only that the required fields are there."""
from __future__ import annotations

import json
from typing import Any

KINDS = ("WORKS", "PROVEN", "RULED OUT", "OPEN", "USEFUL")
HOW = {"ran": "ran it", "worked_out": "worked it out, not run", "assumed": "assumed", "": "NOT SAID"}
MAX_ITEM = 1200          # characters of one text or evidence; longer ones are refused, so nothing is cut in silence

NOTEBOOK_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "notebook",
        "description": (
            "The notebook for long work. Do not use it before you are told to keep it. It survives every memory reset word for word, and your critic and your mentor read it. "
            "action=write: a new item, always with kind, text, how and evidence. action=note: add a note under an item. action=cross_out: an item turned out wrong; say why. action=read: show it all."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["write", "note", "cross_out", "read"], "description": "For read, text may be empty."},
                "kind": {"type": "string", "enum": list(KINDS), "description": "For write. RULED OUT names exactly the version that was tried, not the whole idea."},
                "text": {"type": "string", "description": "The item, the note, or the reason for crossing out. One to three sentences."},
                "how": {"type": "string", "enum": [h for h in HOW if h], "description": "For write: how you know it. ran = you saw it in an output; worked_out = you concluded it; assumed = neither."},
                "evidence": {"type": "string", "description": "For write: what exactly was run or argued, on which inputs, up to which size, with the numbers and the file."},
                "item": {"type": "integer", "description": "For note and cross_out: the number of the item."},
            },
            "required": ["action", "text"],
        },
    },
}

NOTEBOOK_RULE = (
    "- Keep the notebook (tool `notebook`). The moment you learn something the rest of the work will rely on, write it down before your next step: what works, "
    "what is proven, what is ruled out, what is still open, useful files and numbers. Say how you know it, and keep what you ran apart from what you concluded. "
    "Look at it before you change your approach. The critic checks every item while you go on; an item that is not checked yet can be wrong, and HOLDS SO FAR is no proof."
)

CARRIED_OVER = (
    "\nYour notebook (tool `notebook`) is carried over word for word. Do not repeat it here and do not contradict it; if an item in it is wrong, say so under the "
    "next step, so that you cross it out first."
)


def _clean(text: Any) -> str:
    """A model can cut an emoji in half; such a character cannot be saved or sent."""
    return str(text or "").encode("utf-8", "replace").decode("utf-8").strip()


class Notebook:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def _item(self, n: Any) -> dict[str, Any] | None:
        """n as a model writes it: 3, "3", "#3", 3.0."""
        try:
            n = None if isinstance(n, bool) else int(str(n).strip().lstrip("#").removesuffix(".0"))
        except ValueError:
            return None
        return next((i for i in self.items if i["n"] == n), None)

    def size(self) -> int:
        """Items plus notes: grows with every entry."""
        return len(self.items) + sum(len(i["notes"]) for i in self.items)

    def write(self, by: str, kind: str, text: str, how: str, evidence: str, turn: int = 0) -> tuple[int, str]:
        """(number, what is still missing) or (0, why it was not written). A gap is marked, not refused: in the first simulation both coders had to write long items twice."""
        text, evidence = _clean(text), _clean(evidence)
        if not text:
            return 0, "text is empty"
        if max(len(text), len(evidence)) > MAX_ITEM:
            return 0, f"text and evidence may have {MAX_ITEM} characters each (text has {len(text)}, evidence {len(evidence)}); write it shorter, or as two items"
        gaps = []
        if kind not in KINDS:
            kind = "USEFUL"
            gaps.append(f"no kind ({', '.join(KINDS)}), so it stands as USEFUL")
        if how not in HOW or not how:
            how = ""
            gaps.append("you did not say how you know it (ran, worked_out or assumed)")
        if not evidence and kind != "OPEN" and how != "assumed":
            gaps.append("there is no evidence")
        self.items.append({"n": len(self.items) + 1, "by": by, "kind": kind, "text": text, "how": how, "evidence": evidence, "turn": turn, "crossed": "", "check": None, "notes": []})
        return len(self.items), "; ".join(gaps)

    def to_check(self) -> list[int]:
        """Items the critic has not checked yet: claims first, then what is only useful, oldest first. An open question claims nothing."""
        left = [i for i in self.items if i["by"] == "coder" and i["kind"] != "OPEN" and not i["crossed"] and not i.get("check")]
        return [i["n"] for i in sorted(left, key=lambda i: i["kind"] == "USEFUL")]

    def checked(self, n: int, result: dict[str, Any], turn: int = 0) -> None:
        self._item(n)["check"] = {k: result.get(k) or "" for k in ("verdict", "note", "not_covered", "should_read")} | {"turn": turn}      # type: ignore[index]

    def text_of(self, n: int) -> str:
        """The item alone, as the critic gets it."""
        i = self._item(n)
        assert i is not None
        return f"{i['kind']}: {i['text']}\nHow known: {HOW[i['how']]}.{' ' + i['evidence'] if i['evidence'] else ''}" + "".join(f"\nNote by {x['by']}: {x['text']}" for x in i["notes"])

    def note(self, by: str, item: Any, text: str, turn: int = 0) -> str:
        it, text = self._item(item), _clean(text)
        if it is None:
            return f"there is no item {item!r}"
        if not text:
            return "text is empty"
        if len(text) > MAX_ITEM:
            return f"text may have {MAX_ITEM} characters; write it shorter"
        it["notes"].append({"by": by, "text": text, "turn": turn})
        return ""

    def cross_out(self, by: str, item: Any, reason: str, turn: int = 0) -> str:
        why = self.note(by, item, reason, turn)
        if not why:
            self._item(item)["crossed"] = by          # type: ignore[index]
        return why

    def render(self) -> str:
        if not self.items:
            return "(The notebook is empty.)"
        out, waiting = [], set(self.to_check())
        for i in self.items:
            head = f"#{i['n']} {i['kind']}" + (f" - CROSSED OUT by {i['crossed']}" if i["crossed"] else "") + f" [{i['by']}, turn {i['turn']}] {i['text']}"
            out.append(head + f"\n   How known: {HOW[i['how']]}." + (f" {i['evidence']}" if i["evidence"] else ""))
            c = i.get("check")
            if c:
                out.append(f"   Critic, turn {c['turn']}: {c['verdict']}. {c['note']}" + (f" Not covered: {c['not_covered']}" if c["not_covered"] else "")
                           + (f" It should read: {c['should_read']}" if c["should_read"] else ""))
            elif i["n"] in waiting:
                out.append("   Not checked yet.")
            out += [f"   Note by {n['by']}, turn {n['turn']}: {n['text']}" for n in i["notes"]]
        return "\n".join(out)

    def call(self, args: dict[str, Any], turn: int, by: str = "coder") -> str:
        """The tool's reply to the coder."""
        a = args.get("action")
        if a == "read":
            return self.render()
        if a == "write":
            n, why = self.write(by, str(args.get("kind") or ""), str(args.get("text") or ""), str(args.get("how") or ""), str(args.get("evidence") or ""), turn)
            return f"NOT written: {why}." if not n else f"Written as #{n}." + (f" Still missing: {why}. Add it with action=note." if why else "")
        if a == "note":
            why = self.note(by, args.get("item"), str(args.get("text") or ""), turn)
            return f"NOT written: {why}." if why else f"Noted under #{args.get('item')}."
        if a == "cross_out":
            why = self.cross_out(by, args.get("item"), str(args.get("text") or ""), turn)
            return f"NOT crossed out: {why}." if why else f"#{args.get('item')} is crossed out."
        return "NOT done: action must be write, note, cross_out or read."

    def dump(self) -> str:
        return json.dumps(self.items, indent=1)
