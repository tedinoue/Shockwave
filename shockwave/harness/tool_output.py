"""What a command printed, on its way to the model: whole up to 30,000 characters, beyond that saved in the container with its head and tail shown, beyond 2 MB an error message.

CONTENT-JUDGMENT-REVIEWED: sizes only; the text is never read or judged."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import places as _places

MAX_INLINE_TOOL_CHARS = 30_000
DEGENERATE_LOG_CAP = 2 * 1024 * 1024


def whole_number(value: Any, default: int) -> int:
    """A count or a number of seconds as a model writes it: 60, "60", "60s". Anything else is the default: an odd argument must not end the task."""
    m = re.fullmatch(r"\s*(\d+)(?:\.\d+)?\s*(?:s|secs?|seconds?)?\s*", str(value))
    return (int(m.group(1)) if m else 0) or default


async def spill_large_tool_output(
    environment: Any,
    combined: str,
    *,
    tag: str,
    inline_cap: int = MAX_INLINE_TOOL_CHARS,
    degenerate_cap: int = DEGENERATE_LOG_CAP,
) -> tuple[str, bool]:
    """Claude-Code-style lossless tool delivery: inline <=30K chars; >30K saves whole to /tmp + 2KB head/tail preview."""
    raw_bytes = len(combined.encode("utf-8", errors="replace"))
    if raw_bytes > degenerate_cap:
        ended = re.match(r"exit_code=(-?\d+)", combined)
        return (
            f"ERROR: the output was more than {degenerate_cap:,} bytes; none of it is shown. The command itself has run" + (f" and ended with exit code {ended.group(1)}. " if ended else ". ") +
            "To see what you need, run it again with its output sent to a file and read a part of that, or let it print less.",
            True,
        )
    if len(combined) <= inline_cap:
        return combined, False
    safe_tag = re.sub(r"[^a-zA-Z0-9_.-]+", "_", tag)[:40]
    spill_path = _places.of(environment).text("/tmp") + f"/sw_tool_out_{safe_tag}.txt"
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
        tf.write(combined)
        tmp_local = tf.name
    saved = True
    try:
        await environment.upload_file(tmp_local, spill_path)
    except Exception:
        saved = False
    finally:
        try:
            Path(tmp_local).unlink()
        except OSError:
            pass
    n_lines = combined.count("\n") + 1
    head = combined[:2048]
    tail = combined[-2048:]
    loc = f"Full output saved verbatim at `{spill_path}` (inspect with sed/head/tail/grep)." if saved else "The full output could not be saved: run the command again with its output sent to a file."
    preview = (
        f"[LARGE TOOL OUTPUT: {len(combined):,} chars, {n_lines:,} lines, {raw_bytes:,} bytes > {inline_cap:,} inline cap. {loc}]\n"
        f"--- HEAD (first 2,048 chars) ---\n{head}\n"
        f"--- OMITTED ({len(combined) - 4096:,} chars in middle{f'; full text at {spill_path}' if saved else ''}) ---\n"
        f"--- TAIL (last 2,048 chars) ---\n{tail}"
    )
    return preview, False
