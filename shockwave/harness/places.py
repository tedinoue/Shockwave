"""Where the work is. Our prompts and commands name the project /app (or /task, /workspace) and our own files /tmp, as in a container. An environment without one says where they are:
`project_dir` and `tmp_dir`, absolute, no slash at the end. Without them every text stays letter for letter. Only our own texts and commands go through here, never the coder's or the job's."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

# The three names where they stand together, however they are joined: one project folder takes the place of all three.
_ALL = re.compile(r"(`?)/app\1,? \1/task\1,?(?: or)? \1/workspace\1")
_CONTAINER = (("inside a Linux container", "on a Linux machine"), ("inside the task container", "on this machine"), ("inside the container", "on this machine"), ("in the container", "on this machine"), ("in the coder's container", "on the coder's machine"))
_TOGETHER = (("('/app', '/task', '/workspace')", "('\0',)"), ("for r in app task workspace;", "for r in \0rel;"))
_APP = re.compile(r"(?<![\w./-])/app(?![\w-])")
_TMP = re.compile(r"(?<![\w./-])/tmp(?![\w-])")


@dataclass(frozen=True)
class Places:
    project: str = ""
    tmp: str = ""

    def text(self, ours: str) -> str:
        there = "\0"                                    # stands for the project until the end: its own path may begin with /tmp
        if self.project:
            for old, new in _CONTAINER:
                ours = ours.replace(old, new)
            for old, new in _TOGETHER:
                ours = ours.replace(old, new)
            ours = _APP.sub(there, _ALL.sub(rf"\1{there}\1", ours))
        if self.tmp:
            ours = _TMP.sub(lambda m: self.tmp, ours)
        return ours.replace("\0rel", self.project[1:]).replace(there, self.project)

    def tools(self, ours: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The same for the descriptions of our tools."""
        return json.loads(self.text(json.dumps(ours))) if self.project or self.tmp else ours


def of(environment: Any) -> Places:
    found = []
    for name in ("project_dir", "tmp_dir"):
        given = getattr(environment, name, "")
        given = given if isinstance(given, str) else ""
        if given and not re.fullmatch(r"(/[\w.@+-]+)+", given):          # it stands unquoted in our commands
            raise ValueError(f"environment.{name} must be an absolute path of plain characters without a slash at the end: {given!r}")
        found.append(given)
    return Places(*found)
