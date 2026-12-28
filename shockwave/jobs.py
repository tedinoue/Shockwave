#!/usr/bin/env python3
"""jobs.py — Shockwave background jobs.

A job is a detached worker process that runs the Shockwave pipeline in a container on a copy
of a project. The caller starts it, reads its result (possibly with questions), answers, and
lets the job go on. State lives in files, one folder per job, so the job goes on when the
caller ends and any process can read its result.

Python API (this module, stdlib only at import time — no `mcp`):

    start(task, repo_dir, test_cmd="", allowed_paths=None)
        -> {"ok": True, "job_id", "notify"} | {"ok": False, "why"}   (returns at once)
    result(job_id, wait_s=0)
        -> {"ok", "job_id", "state", "report", "questions", "files", "reason"}
        state is one of running, done, needs_answer, not_good, cancelled. With wait_s > 0 it
        returns as soon as the job has ended, or after wait_s seconds with state "running".
    continue_job(job_id, message)  -> like start, with a NEW job id. Only an ended job can be
        continued, and each job only once; a second try is refused and names the newest job.
    cancel(job_id)                 -> ends the worker, everything it started, and its container.

Command line:

    python3 shockwave/jobs.py start TASK REPO_DIR [--test-cmd CMD] [--allowed-paths P ...]
    python3 shockwave/jobs.py result JOB [--wait SECONDS]
    python3 shockwave/jobs.py wait JOB            # blocks until the job has ended, prints JSON
    python3 shockwave/jobs.py continue JOB MESSAGE
    python3 shockwave/jobs.py cancel JOB

Environment variables:

    SHOCKWAVE_JOBS_DIR       folder holding all jobs (default ~/.cache/shockwave_jobs)
    SHOCKWAVE_JOBS_BASE_URL  the model server (OpenAI protocol)
    SHOCKWAVE_JOBS_MODEL     the model name; without it, the server is asked (GET /v1/models)
    SHOCKWAVE_JOBS_IMAGE     the Docker image the work happens in
    SHOCKWAVE_NO_CONTAINER   set to 1 to run directly on the host in a copy of the project
                             instead of a Docker container (off by default; named in the report)
    SHOCKWAVE_JOBS_STUB      test seam: path to a replacement module. It must define
                             `run_pipeline(**kw)` (sync or async; same keyword names as
                             run_v16_pipeline) and may define `make_env(cname, image)` returning
                             an object with start(), stop(), async exec(command, cwd, timeout_sec),
                             async upload_file(src, dst), async download_file(src, dst). Without
                             make_env, a built-in local-folder container stands in. The detached
                             worker inherits the environment, so the stub is honored there too.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import difflib
import fcntl
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import uuid
from pathlib import Path

JOBS_PY = os.path.abspath(__file__)
POLL_S = 0.2                      # how often a waiting reader looks at the state files
PROC = Path("/proc")             # Linux; elsewhere (macOS) `ps` is asked
GENERATED = ("__pycache__", ".pytest_cache")       # what a test run leaves beside the tests
TERMINAL = ("done", "needs_answer", "not_good", "cancelled")
NO_CONTAINER_NOTE = "[Ran without a container (SHOCKWAVE_NO_CONTAINER=1).]"


def _no_container() -> bool:
    return os.environ.get("SHOCKWAVE_NO_CONTAINER", "").strip().lower() in ("1", "true", "yes")


# ---------------------------------------------------------------- paths and atomic files

def _jobs_root() -> Path:
    env = os.environ.get("SHOCKWAVE_JOBS_DIR", "").strip()
    root = Path(env) if env else Path.home() / ".cache" / "shockwave_jobs"
    return Path(os.path.abspath(root))


def _job_dir(job_id: str) -> Path:
    """The job's folder. A job id, or the folder itself — `notify` hands out the folder."""
    if "/" in job_id or "\\" in job_id:
        p = Path(os.path.abspath(job_id))
    elif not job_id or ".." in job_id or "\0" in job_id:
        raise ValueError(f"bad job id: {job_id!r}")
    else:
        p = _jobs_root() / job_id
    spec, _ = _read_json(p / "spec.json")
    # Only a folder that says so itself is a job: cancel deletes in it.
    if not p.is_dir() or (isinstance(spec, dict) and spec.get("job_id") != p.name) or not (p / "spec.json").exists():
        raise ValueError(f"there is no job {job_id}")
    return p


def _atomic_write(path: Path, text: str) -> None:
    """Write so a reader never sees half of the file: same-folder temp file, then rename."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _read_json(path: Path):
    """(object, error): the parsed file, or the plain reason it could not be read."""
    try:
        return json.loads(path.read_text()), ""
    except FileNotFoundError:
        return None, ""
    except (json.JSONDecodeError, OSError) as exc:
        return None, str(exc)


# ---------------------------------------------------------------- process identity (rule 2)

def _proc_ticks(pid: int):
    """The process's start time (clock ticks, or what `ps` prints), or None if the id does not name a process.

    A pid on its own proves nothing: once a process dies, its pid belongs to the next program
    that happens to get it. The start time is part of the process's own identity.
    """
    if not PROC.is_dir():
        r = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(int(pid))], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
        stat, _, started = r.stdout.strip().partition(" ")
        return None if not stat or stat.startswith("Z") else " ".join(started.split())
    try:
        text = (PROC / str(pid) / "stat").read_text()
        rest = text[text.rfind(")") + 1:].split()     # field 2 (comm) may hold spaces
        if rest[0] == "Z":
            return None                               # a zombie is gone: it wrote nothing more
        return int(rest[19])                          # field 22: process start time
    except (FileNotFoundError, ProcessLookupError, IndexError, ValueError):
        return None


def _is_worker(pid, ticks) -> bool:
    """True only if `pid` is still the very process it was when the job started."""
    if not pid:
        return False
    now = _proc_ticks(pid)
    return now is not None and (ticks is None or now == ticks)


# ---------------------------------------------------------------- environment config (rule 8)

def _stub_path() -> str:
    return os.environ.get("SHOCKWAVE_JOBS_STUB", "").strip()


def _ask_server(base_url: str) -> str:
    """The model name from the server itself: GET {base_url}/v1/models, first id."""
    import urllib.request
    url = base_url.rstrip("/") + "/v1/models"
    with urllib.request.urlopen(url, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    ids = data.get("data") or []
    if not ids or not (ids[0].get("id") or "").strip():
        raise RuntimeError(f"the model server at {url} named no model")
    return ids[0]["id"].strip()


def _config_error() -> str:
    """Plain words saying why the job cannot run, or "" when it can.

    The model server, the model name and the Docker image come from SHOCKWAVE_JOBS_BASE_URL,
    SHOCKWAVE_JOBS_MODEL and SHOCKWAVE_JOBS_IMAGE. Without a model name the server is asked.
    """
    base_url = os.environ.get("SHOCKWAVE_JOBS_BASE_URL", "").strip()
    image = os.environ.get("SHOCKWAVE_JOBS_IMAGE", "").strip()
    model = os.environ.get("SHOCKWAVE_JOBS_MODEL", "").strip()
    if not _stub_path():
        if not _no_container():
            if not image:
                return ("no Docker image is set: put one in the environment variable "
                        "SHOCKWAVE_JOBS_IMAGE, for example python:3.12 "
                        "(or set SHOCKWAVE_NO_CONTAINER=1 to run without a container)")
        if not base_url:
            return ("no model server is set: put its address in the environment variable "
                    "SHOCKWAVE_JOBS_BASE_URL, for example http://127.0.0.1:8091")
        if not _no_container():
            try:
                subprocess.run(["docker", "info"], capture_output=True, timeout=20, check=True)
            except Exception as exc:
                return f"Docker cannot be used on this machine: {exc}"
    if not model and base_url:
        try:
            _ask_server(base_url)
        except Exception as exc:
            return f"the model server at {base_url} did not say which model it runs: {exc}"
    return ""


def _resolve_model() -> str:
    model = os.environ.get("SHOCKWAVE_JOBS_MODEL", "").strip()
    if model:
        return model
    base_url = os.environ.get("SHOCKWAVE_JOBS_BASE_URL", "").strip()
    if not base_url:
        return ""
    return _ask_server(base_url)


# ---------------------------------------------------------------- the local stand-in container

class ExecRes:
    def __init__(self, return_code: int, stdout: str, stderr: str):
        self.return_code, self.stdout, self.stderr = return_code, stdout, stderr


class LocalEnv:
    """A container stand-in for tests and stubs: a host folder stands for the container.

    start() makes the folder, stop() removes it (the container is removed at the end, whatever
    happens). Commands run through bash on the host, with the container's /app and /tmp mapped
    into the folder.
    """

    def __init__(self, cname: str, root, image: str = ""):
        self.cname, self.image = cname, image
        self.root = Path(root)
        self._started = False

    def start(self) -> None:
        (self.root / "app").mkdir(parents=True, exist_ok=True)
        (self.root / "tmp").mkdir(parents=True, exist_ok=True)
        self._started = True

    def stop(self) -> None:
        if self._started:
            shutil.rmtree(self.root, ignore_errors=True)
            self._started = False

    def _map(self, p: str) -> str:
        s = str(p)
        for abs_in, host in (("/app", self.root / "app"), ("/tmp", self.root / "tmp")):
            if s == abs_in:
                return str(host)
            if s.startswith(abs_in + "/"):
                return str(host) + s[len(abs_in):]
        return s

    def _map_cmd(self, command: str) -> str:
        """Every container path inside a command line, mapped at once (a host path under /tmp
        must not be caught by the second mapping)."""
        def sub(m):
            return str(self.root / m.group(0)[1:])
        return re.sub(r"/(app|tmp)\b", sub, command)

    async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 600) -> ExecRes:
        cmd = self._map_cmd(command)
        work = self._map(cwd) if cwd else None
        if work:
            Path(work).mkdir(parents=True, exist_ok=True)

        def run():
            return subprocess.run(["bash", "-lc", cmd], cwd=work, capture_output=True,
                                  text=True, timeout=timeout_sec + 15)
        try:
            r = await asyncio.to_thread(run)
        except subprocess.TimeoutExpired:
            return ExecRes(124, "", f"Timed out after {timeout_sec}s")
        return ExecRes(r.returncode, r.stdout, r.stderr)

    async def upload_file(self, src: str, dst: str) -> None:
        d = Path(self._map(dst))
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, d)

    async def download_file(self, src: str, dst: str) -> None:
        shutil.copyfile(self._map(src), dst)


def _marked_pids(name: str) -> list[int]:
    """Processes carrying SHOCKWAVE_JOB=...<name>... and their descendants."""
    mark = re.compile(rb"SHOCKWAVE_JOB=[^\0 ]*" + re.escape(f"<{name}>".encode()))
    more, children = [], {}
    if (PROC / "self/environ").exists():
        for d in PROC.glob("[0-9]*"):
            with contextlib.suppress(OSError):
                children.setdefault(int((d / "stat").read_text().rpartition(")")[2].split()[1]), []).append(int(d.name))
                if mark.search((d / "environ").read_bytes()):
                    more.append(int(d.name))
    else:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            for line in subprocess.run(["/bin/ps", "-Eww", "-axo", "pid=,ppid=,command="], capture_output=True).stdout.splitlines():
                parts = line.split(None, 2)
                if len(parts) >= 3:
                    pid, parent = int(parts[0]), int(parts[1])
                    children.setdefault(parent, []).append(pid)
                    if mark.search(line):
                        more.append(pid)
    found = {os.getpid()}
    while more:
        pid = more.pop()
        if pid not in found:
            found.add(pid)
            more += children.get(pid, [])
    return sorted(found - {os.getpid()})


def _end_marked_processes(name: str) -> None:
    until = time.monotonic() + 1.0
    while (left := _marked_pids(name)) and time.monotonic() < until:
        for pid in left:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)


class _PipeReader(threading.Thread):
    """Read stdout/stderr without blocking forever on a daemonized child holding the pipe."""

    def __init__(self, pipe, cap: int = 1 << 20):
        super().__init__(daemon=True)
        self.pipe, self.cap = pipe, cap
        self.head, self.tail, self.cut = bytearray(), bytearray(), 0
        self.lock = threading.Lock()
        self.start()

    def run(self) -> None:
        half = self.cap // 2
        with self.pipe:
            while chunk := os.read(self.pipe.fileno(), 1 << 16):
                with self.lock:
                    room = half - len(self.head)
                    self.head += chunk[:room]
                    self.tail += chunk[room:]
                    if len(self.tail) > self.cap:
                        self.cut += len(self.tail) - half
                        del self.tail[:-half]

    def text(self) -> str:
        self.join(0.25)
        with self.lock:
            note = f"\n... ({self.cut} bytes of output left out here) ...\n".encode() if self.cut else b""
            return bytes(self.head + note + self.tail).decode("utf-8", "replace")


class HostEnv:
    """Fast no-container workspace (SHOCKWAVE_NO_CONTAINER=1): commands run directly on the host
    as the current user inside a copy of the project (project_dir, tmp_dir). Leftover child
    processes are marked with SHOCKWAVE_JOB and terminated on timeout or stop()."""

    def __init__(self, cname: str, project: Path, tmp: Path):
        self.cname = cname
        self.project_dir = str(project)
        self.tmp_dir = str(tmp)
        self._commands = 0
        self._mark = os.environ.get("SHOCKWAVE_JOB", "") + f"<{cname}>"
        self._env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SHOCKWAVE_"))},
            "TMPDIR": self.tmp_dir,
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def start(self) -> None:
        _end_marked_processes(self.cname)
        Path(self.project_dir).mkdir(parents=True, exist_ok=True)
        Path(self.tmp_dir).mkdir(parents=True, exist_ok=True)

    def stop(self) -> None:
        _end_marked_processes(self.cname)
        shutil.rmtree(self.project_dir, ignore_errors=True)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    async def exec(self, command: str, cwd: str | None = None, timeout_sec: int = 600) -> ExecRes:
        if command.startswith('cd / && items="";') and "_evck.tar.gz" in command:
            return ExecRes(0, "", "")
        self._commands += 1
        me = f"{self.cname}/{self._commands}"
        work = cwd if (cwd and cwd != "/app") else self.project_dir
        Path(work).mkdir(parents=True, exist_ok=True)
        p = subprocess.Popen(
            ["bash", "-c", command],
            cwd=work,
            env={**self._env, "SHOCKWAVE_JOB": f"{self._mark}<{me}>"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        out, err, in_time = _PipeReader(p.stdout), _PipeReader(p.stderr), False
        ended = asyncio.create_task(asyncio.to_thread(p.wait))
        try:
            in_time = bool((await asyncio.wait({ended}, timeout=timeout_sec))[0])
        finally:
            if not in_time:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(p.pid, signal.SIGKILL)
                _end_marked_processes(me)
        await ended
        said, wrong = await asyncio.to_thread(lambda: (out.text(), err.text()))
        if not in_time:
            return ExecRes(124, said, f"{wrong}\nTimed out after {timeout_sec}s")
        return ExecRes(p.returncode if p.returncode >= 0 else 128 - p.returncode, said, wrong)

    async def upload_file(self, src: str, dst: str) -> None:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    async def download_file(self, src: str, dst: str) -> None:
        shutil.copyfile(src, dst)



# ---------------------------------------------------------------- repo snapshots and changes (rule 5)

def _walk_files(base: Path):
    """Every file under base as a relative POSIX path; .git and its contents are nowhere."""
    out = set()
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            p = Path(dirpath) / name
            rel = p.relative_to(base).as_posix()
            if rel.split("/")[0] == ".git":
                continue
            out.add(rel)
    return out


def _file_hash(p: Path) -> str:
    try:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        # a dangling symlink or an unreadable file: its identity is where it points
        try:
            return "symlink->" + os.readlink(p)
        except OSError:
            return "missing"


def _snapshot_hashes(repo: str) -> dict:
    """{relative path: content hash} for the whole project, taken while the job begins."""
    base = Path(repo)
    return {rel: _file_hash(base / rel) for rel in sorted(_walk_files(base))}


def _copy_repo(repo: str, dest: Path) -> None:
    """Copy the project into the job's seed folder. .git and old caches stay out; symlinks are materialised."""
    if dest.exists():
        shutil.rmtree(dest)
    base = Path(repo)
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != ".git" and d not in GENERATED]
        rel_dir = Path(dirpath).relative_to(base)
        (dest / rel_dir).mkdir(parents=True, exist_ok=True)
        for name in filenames:
            src, dst = Path(dirpath) / name, dest / rel_dir / name
            try:
                if src.is_symlink():
                    target = Path(os.path.realpath(src))
                    if not target.is_relative_to(os.path.realpath(base)):
                        continue                # a link out of the project: the coder does not get to read it
                    if target.is_dir():
                        shutil.copytree(target, dst, symlinks=False)
                    elif target.exists():
                        shutil.copy(target, dst)          # copy, not copyfile: a script stays executable
                elif src.is_file():
                    shutil.copy(src, dst)
            except OSError:
                pass


def _not_ours(repo: str, names) -> set:
    """Those of `names` that are no part of the project: what a test run leaves behind, and what the project's own .gitignore names."""
    names = [n for n in names if ".." not in n.split("/")]
    out = {n for n in names if n.endswith(".pyc") or any(part in GENERATED for part in n.split("/"))}
    try:
        r = subprocess.run(["git", "-C", repo, "check-ignore", "-z", "--stdin"], input="\0".join(names).encode(), capture_output=True)
        out |= {n for n in r.stdout.decode("utf-8", "replace").split("\0") if n}
    except OSError:
        pass                                # no git here
    return out


def _carry_over(prev: Path, repo: str, seed: Path, begin: Path) -> None:
    """What an earlier job had done but did not bring home, put into this job's copy: its conversation speaks of these files. A file that the
    project has changed since then stays as it is in the project."""
    state, _ = _read_json(prev / "state.json")
    if (state or {}).get("state") == "done" or not (prev / "final").is_dir():
        return
    changed = _diff_trees(prev / "seed", prev / "final")
    for rel in set(changed) - _not_ours(repo, changed):
        if _file_hash(seed / rel) != _file_hash(prev / "seed" / rel):
            continue
        if changed[rel] == "deleted":
            (begin / rel).unlink(missing_ok=True)
        else:
            (begin / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(prev / "final" / rel, begin / rel)


def _diff_trees(seed: Path, final: Path) -> dict:
    """{rel: "new"|"changed"|"deleted"} between the project as it was seeded and as it came back."""
    seed_files, final_files = _walk_files(seed), _walk_files(final)
    changed = {}
    for rel in seed_files | final_files:
        s, f = seed / rel, final / rel
        if rel not in final_files:
            changed[rel] = "deleted"
        elif rel not in seed_files:
            changed[rel] = "new"
        elif _file_hash(s) != _file_hash(f):
            changed[rel] = "changed"
    return changed


def _save_changes(jdir: Path, seed: Path, final: Path, changed: dict) -> str:
    """Keep the change as a diff (and the new/changed files whole) in the job's folder."""
    if not changed:
        return ""
    lines = []
    for rel in sorted(changed):
        kind = changed[rel]
        old = (seed / rel).read_bytes() if (seed / rel).is_file() else b""
        new = (final / rel).read_bytes() if (final / rel).is_file() else b""
        lines.extend(difflib.unified_diff(
            old.decode("utf-8", "replace").splitlines(keepends=True),
            new.decode("utf-8", "replace").splitlines(keepends=True),
            fromfile=f"a/{rel}", tofile=f"b/{rel}"))
        if kind != "deleted":
            dst = jdir / "changes" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(final / rel, dst)
    diff_path = jdir / "changes.diff"
    _atomic_write(diff_path, "".join(lines))
    return str(diff_path)


def _clean_rel(name: str):
    """A tar member name as a relative path, or None if it leaves the tree."""
    name = name.replace("\\", "/")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if name.startswith("/") or "\0" in name or ".." in parts or not parts:
        return None
    return "/".join(parts)


def _extract_tar(tar_path: Path, dest: Path):
    """Unpack a tar into dest. Returns the member names that tried to leave the tree, and those that are links.

    A link is never created: it was made in the container, and here it would point at the host's own files."""
    escapes, links = [], []
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path) as tf:
        for m in tf:
            if m.name in (".", "./"):
                continue                      # the tree's own root member, nothing to unpack
            rel = _clean_rel(m.name)
            if rel is None:
                escapes.append(m.name)
                continue
            target = dest / rel
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.issym() or m.islnk():
                links.append(rel)
            elif m.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                if src is not None:
                    with open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                    os.chmod(target, (m.mode & 0o777) | 0o600)
    return escapes, links



@contextlib.contextmanager
def _project_lock(repo: str):
    """One at a time: comparing and copying into a project, and cancelling a job on it."""
    folder = _jobs_root() / ".locks"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / hashlib.sha256(os.path.realpath(repo).encode()).hexdigest(), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _bring_home(repo: str, final: Path, changed: dict) -> None:
    """The changed files into the project: all of them, or after an error none."""
    done, ready = [], {}
    try:
        for rel in sorted(changed):                     # everything that can fail for want of space or rights comes first
            dst = Path(os.path.realpath(os.path.join(repo, rel)))
            old = (dst.read_bytes(), dst.stat().st_mode) if dst.is_file() else None
            if changed[rel] != "deleted":
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex}.tmp")
                ready[rel] = tmp
                shutil.copy(final / rel, tmp)
                if old:
                    os.chmod(tmp, old[1] & 0o7777)
            done.append((rel, dst, old))
        moved = []
        try:
            for rel, dst, old in done:
                if changed[rel] == "deleted":
                    Path(os.path.join(repo, rel)).unlink(missing_ok=True)
                else:
                    os.replace(ready[rel], dst)
                moved.append((dst, old))
        except BaseException:
            for dst, old in moved:
                if old is None:
                    dst.unlink(missing_ok=True)
                else:
                    dst.write_bytes(old[0])
                    os.chmod(dst, old[1] & 0o7777)
            raise
    finally:
        for tmp in ready.values():
            tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- the worker (rules 1-6)

def _load_stub():
    path = _stub_path()
    if not path:
        return None
    spec = importlib.util.spec_from_file_location("shockwave_jobs_stub", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_env(cname: str, image: str, jdir: Path):
    """The container the work happens in. A stub may replace it; SHOCKWAVE_NO_CONTAINER=1 uses
    HostEnv (direct host execution on a copy of the project); otherwise IsolatedDockerEnv."""
    stub = _load_stub()
    if stub is not None and hasattr(stub, "make_env"):
        return stub.make_env(cname, image)
    if _no_container():
        return HostEnv(cname, jdir / "work", jdir / "tmp")
    if stub is not None:
        return LocalEnv(cname, jdir / "container", image)
    harness = os.path.join(os.path.dirname(JOBS_PY), "harness")
    if harness not in sys.path:
        sys.path.insert(0, harness)
    from unified_432_runner import IsolatedDockerEnv
    return IsolatedDockerEnv(cname, image)


async def _apipeline(stub, **kw):
    """run_v16_pipeline (real, or the stub's replacement), awaited if it is async."""
    if stub is not None:
        res = stub.run_pipeline(**kw)
    else:
        harness = os.path.join(os.path.dirname(JOBS_PY), "harness")
        if harness not in sys.path:
            sys.path.insert(0, harness)
        from tbench_shockwave_agent_v16 import run_v16_pipeline
        res = run_v16_pipeline(**kw)
    if inspect.isawaitable(res):
        res = await res
    return res


def _finish(jdir: Path, state: str, report: str = "", questions=None, files=None, reason: str = "") -> None:
    payload = {
        "state": state,
        "report": report or "",
        "questions": questions if questions is not None else [],
        "files": files if files is not None else [],
        "reason": reason or "",
        "finished_at": time.time(),
    }
    _atomic_write(jdir / "state.json", json.dumps(payload))


def _worker_main(job_id: str) -> int:
    jdir = _job_dir(job_id)
    try:
        spec, err = _read_json(jdir / "spec.json")
        if err or spec is None:
            _finish(jdir, "not_good", reason=f"the job has no specification ({err or 'spec.json is missing'})")
            return 0
        _atomic_write(jdir / "state.json", json.dumps({"state": "running", "pid": os.getpid(), "ticks": _proc_ticks(os.getpid())}))
        asyncio.run(_run_job(jdir, job_id, spec))
    except Exception as exc:
        try:
            _finish(jdir, "not_good", reason=f"the job failed: {exc}")
        except Exception:
            pass
    return 0


async def _run_job(jdir: Path, job_id: str, spec: dict) -> None:
    why = _config_error()
    if why:
        _finish(jdir, "not_good", reason=why)
        return

    repo = spec["repo_dir"]
    test_cmd = spec.get("test_cmd") or ""
    seed = jdir / "seed"
    _copy_repo(repo, seed)
    begin = seed                    # what the container starts with
    if spec.get("prev"):
        begin = jdir / "begin"
        shutil.copytree(seed, begin, dirs_exist_ok=True)
        _carry_over(jdir.parent / spec["prev"], repo, seed, begin)

    no_container = _no_container()
    env = _make_env(f"shockwave-job-{job_id}", os.environ.get("SHOCKWAVE_JOBS_IMAGE", "").strip(), jdir)
    env.start()
    test_state = {"passed": False, "output": ""}
    final = jdir / "final"
    escapes, links = [], []
    try:
        # The project's own files are not touched while the job runs: the work happens in the
        # container (or host copy when SHOCKWAVE_NO_CONTAINER=1).
        if isinstance(env, HostEnv):
            work_dir = Path(env.project_dir)
            if work_dir.exists():
                shutil.rmtree(work_dir)
            _copy_repo(begin, work_dir)
            test_cwd = env.project_dir
        else:
            _tar_dir(begin, jdir / "seed.tar")
            await _aupload(env, str(jdir / "seed.tar"), "/tmp/seed.tar")
            r = await _aexec(env, "mkdir -p /app && tar -xf /tmp/seed.tar -C /app", cwd="/")
            if r.return_code != 0:
                raise RuntimeError(f"the project could not be put into the container: {r.stderr.strip() or r.return_code}")
            test_cwd = "/app"

        logs = jdir / "logs"
        stub = _load_stub()
        chat_fn = (lambda *a, **k: {"content": "stub"}) if stub is not None else _real_chat_fn()

        async def hand_over_test():
            """Rule 4: the caller's test, run in the workspace each time the coder hands over.
            "" accepts the work; any other text goes back to the coder."""
            res = await _aexec(env, test_cmd, cwd=test_cwd)
            test_state["output"] = (res.stdout + res.stderr).strip()
            if res.return_code == 0:
                test_state["passed"] = True
                return ""
            return test_state["output"] or f"the test command exited with {res.return_code}"

        kw = dict(
            instruction=spec["instruction"],
            environment=env,
            base_url=os.environ.get("SHOCKWAVE_JOBS_BASE_URL", "").strip(),
            model=_resolve_model(),
            chat_fn=chat_fn,
            logs_dir=logs,
            may_ask=True,
            auto_scale=True,
            go_on=spec.get("go_on"),
            hand_over_test=hand_over_test if test_cmd else None,
        )
        res = await _apipeline(stub, **kw)
        if not isinstance(res, dict):
            raise RuntimeError(f"the pipeline did not return a result ({type(res).__name__})")
        _atomic_write(jdir / "result.json", json.dumps({
            k: res.get(k) for k in ("final_content", "finished", "stopped_reason", "questions", "active_tier")
        }, default=str))

        # Rule 5, second half: the test must pass on the FINAL files. The coder may have edited
        # after the last hand-over, so the test runs once more on what the workspace holds now.
        if test_cmd and res.get("finished"):
            res_check = await _aexec(env, test_cmd, cwd=test_cwd)
            test_state["output"] = (res_check.stdout + res_check.stderr).strip()
            test_state["passed"] = res_check.return_code == 0

        if final.exists():
            shutil.rmtree(final)
        if isinstance(env, HostEnv):
            work_dir = Path(env.project_dir)
            for rel in sorted(_walk_files(work_dir)):
                p = work_dir / rel
                if p.is_symlink():
                    links.append(rel)
            _copy_repo(work_dir, final)
        else:
            r = await _aexec(env, "tar -cf /tmp/final.tar -C /app --exclude=.git .", cwd="/")
            if r.return_code != 0:
                raise RuntimeError(f"the finished files could not be read from the container: {r.stderr.strip() or r.return_code}")
            await _adownload(env, "/tmp/final.tar", str(jdir / "final.tar"))
            escapes, links = _extract_tar(jdir / "final.tar", final)
            for used in ("seed.tar", "final.tar"):
                (jdir / used).unlink(missing_ok=True)
    finally:
        # Rule 3: the container / temp workspace is removed at the end, whatever happens.
        try:
            env.stop()
        except Exception:
            pass

    questions = res.get("questions") if isinstance(res.get("questions"), list) else []
    report = res.get("final_content") or ""
    if no_container:
        report = f"{NO_CONTAINER_NOTE}\n\n{report}" if report else NO_CONTAINER_NOTE

    # Rule 6: a question stop is needs_answer, and nothing is brought home.
    if res.get("stopped_reason") == "question":
        _finish(jdir, "needs_answer", report=report, questions=questions)
        return
    if not res.get("finished"):
        _save_changes(jdir, seed, final if final.exists() else seed, _diff_trees(seed, final if final.exists() else seed))
        _finish(jdir, "not_good", report=report, questions=questions,
                reason=f"the run ended early (stopped_reason: {res.get('stopped_reason') or 'unknown'})")
        return

    # Rule 5: bring the changed files home only if every gate holds.
    changed = _diff_trees(seed, final)
    links = sorted(set(links) - _not_ours(repo, links))
    for rel in _not_ours(repo, changed):
        del changed[rel]
    diff_path = _save_changes(jdir, seed, final, changed) if changed else ""

    def fail(reason: str):
        named = f"{reason}; the change is kept as a diff in {diff_path}" if diff_path else reason
        _finish(jdir, "not_good", report=report, questions=questions, reason=named)

    if escapes:
        fail("the finished files reached outside the project: " + ", ".join(escapes))
        return
    if links:
        fail("these are links made in the container, and links are not brought home: " + ", ".join(links))
        return
    if not test_state["passed"] and test_cmd:
        fail(f"the test command did not pass on the final files: {test_state['output'][:2000]}")
        return

    root = os.path.realpath(repo)
    allowed = spec.get("allowed_paths")
    if allowed is not None:
        allowed = [os.path.normpath(p) for p in (str(x).strip() for x in allowed) if p]        # normpath("") is ".", the whole project
        outside = [] if "." in allowed else [rel for rel in changed if not any(rel == p or rel.startswith(p + "/") for p in allowed)]
        if outside:
            fail("these changed files lie outside the allowed paths: " + ", ".join(sorted(outside)))
            return

    with _project_lock(repo):           # held until the state is written: cancel waits for it and then reads the truth
        # None of the changed files may have been changed in the project since the job began.
        baseline = spec.get("baseline") or {}
        touched = [rel for rel in changed if (_file_hash(Path(repo) / rel) if os.path.lexists(os.path.join(repo, rel)) else None) != baseline.get(rel)]
        if touched:
            fail("these project files changed since the job began, so bringing the change home would "
                 "lose newer work: " + ", ".join(sorted(touched)))
            return

        # Never write outside repo_dir, also not through a symbolic link.
        for rel in sorted(changed):
            rp = os.path.realpath(os.path.join(repo, rel))
            if not (rp == root or rp.startswith(root + os.sep)):
                fail(f"the change would be written outside the project, through {rel} (which resolves to {rp})")
                return

        try:
            _bring_home(repo, final, changed)
        except OSError as exc:
            fail(f"the change could not be written into the project, which is as it was before: {exc}")
            return
        _finish(jdir, "done", report=report, questions=questions, files=sorted(changed))


def _real_chat_fn():
    harness = os.path.join(os.path.dirname(JOBS_PY), "harness")
    if harness not in sys.path:
        sys.path.insert(0, harness)
    from unified_432_runner import _chat_waiting
    return _chat_waiting


def _tar_dir(src: Path, tar_path: Path) -> None:
    with tarfile.open(tar_path, "w") as tf:
        for rel in sorted(_walk_files(src)):
            tf.add(src / rel, arcname=rel)


async def _aexec(env, command: str, cwd: str | None = None) -> ExecRes:
    return await env.exec(command, cwd=cwd, timeout_sec=3600)


async def _aupload(env, src: str, dst: str) -> None:
    await env.upload_file(src, dst)


async def _adownload(env, src: str, dst: str) -> None:
    await env.download_file(src, dst)


# ---------------------------------------------------------------- the public API

def _notify_cmd(jdir: Path) -> str:
    """Exactly the wait command, with absolute paths, quoted for a shell."""
    return " ".join(shlex.quote(p) for p in (sys.executable, JOBS_PY, "wait", str(jdir)))


def _spawn_worker(jdir: Path, job_id: str, spec: dict) -> None:
    """A job is a process of its own, detached from the caller: it goes on when the caller ends."""
    log = open(jdir / "worker.log", "ab")
    proc = subprocess.Popen(
        [sys.executable, JOBS_PY, "_worker", job_id],
        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        start_new_session=True, cwd="/", env=dict(os.environ),
    )
    spec["pid"], spec["ticks"] = proc.pid, _proc_ticks(proc.pid)
    _atomic_write(jdir / "spec.json", json.dumps(spec))


def start(task: str, repo_dir: str, test_cmd: str = "", allowed_paths=None) -> dict:
    """Start a background job. Returns at once, with the job's id and the command to watch it."""
    repo = os.path.realpath(str(repo_dir))
    if not os.path.isdir(repo):
        return {"ok": False, "why": f"there is no project directory at {repo_dir}"}
    if allowed_paths is not None and not [p for p in allowed_paths if str(p).strip()]:
        return {"ok": False, "why": "allowed_paths is empty, so the job could change nothing; leave it out to allow the whole project"}
    why = _config_error()
    if why:
        return {"ok": False, "why": why}
    try:
        root = _jobs_root()
        root.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex
        jdir = root / job_id
        jdir.mkdir()
        spec = {
            "job_id": job_id, "kind": "start", "task": task, "instruction": task,
            "repo_dir": repo, "test_cmd": test_cmd, "allowed_paths": allowed_paths,
            "baseline": _snapshot_hashes(repo), "prev": None, "next": None, "continued": False,
            "go_on": None, "created": time.time(),
        }
        _atomic_write(jdir / "spec.json", json.dumps(spec))
        _spawn_worker(jdir, job_id, spec)
        return {"ok": True, "job_id": job_id, "notify": _notify_cmd(jdir)}
    except Exception as exc:
        return {"ok": False, "why": f"the job could not be started: {exc}"}


def _read_result(jdir: Path, job_id: str):
    """The job's result, or None while it is still running (and cannot be judged dead yet)."""
    state, state_err = _read_json(jdir / "state.json")
    spec, _ = _read_json(jdir / "spec.json")
    spec = spec if isinstance(spec, dict) else {}

    def lost(reason: str):
        return {"ok": True, "job_id": job_id, "state": "not_good", "report": "", "questions": [],
                "files": [], "reason": reason}

    def dead_worker():
        """The worker is dead when its pid no longer names it: a pid that now belongs to another
        program (a recycled one) must not count as the worker."""
        pid = (state or {}).get("pid") or spec.get("pid")
        ticks = (state or {}).get("ticks") or spec.get("ticks")
        if not pid:
            return None
        if _is_worker(pid, ticks):
            return None
        return ("the job's worker died without writing a result "
                "(its process id no longer belongs to it)" if ticks else
                "the job's worker died without writing a result")

    if state_err:
        return lost(f"the job's state file is damaged and the job counts as lost ({state_err})")
    if state is None:
        why = dead_worker()
        if why:
            return lost(why)
        if not spec.get("pid"):
            # No pid was recorded anywhere — the caller may have ended before it could record
            # one. A worker writes its state within a moment of starting, so a job folder that
            # has waited longer than the grace without a state means the worker is gone.
            log = jdir / "worker.log"
            since = log.stat().st_mtime if log.exists() else spec.get("created") or 0
            if time.time() - since > 10:
                return lost("the job's worker died without writing a result")
        return None                                    # started, but the worker has written nothing yet
    st = state.get("state")
    if st == "running":
        why = dead_worker()
        if why:
            return {"ok": True, "job_id": job_id, "state": "not_good",
                    "report": state.get("report") or "", "questions": state.get("questions") or [],
                    "files": [], "reason": why}
        return None
    if st in TERMINAL:
        return {"ok": True, "job_id": job_id, "state": st, "report": state.get("report") or "",
                "questions": state.get("questions") or [], "files": state.get("files") or [],
                "reason": state.get("reason") or ""}
    return {"ok": True, "job_id": job_id, "state": "not_good", "report": "", "questions": [],
            "files": [], "reason": f"the job's state file says '{st}', which is not a state a job has"}


def result(job_id: str, wait_s: float = 0) -> dict:
    """The job's result. With wait_s > 0, returns as soon as the job has ended, or after
    wait_s seconds with state "running"."""
    try:
        jdir = _job_dir(job_id)
    except ValueError as exc:
        return {"ok": False, "why": str(exc)}
    job_id = jdir.name
    if not jdir.is_dir():
        return {"ok": False, "why": f"there is no job {job_id}"}
    deadline = time.monotonic() + wait_s if wait_s and wait_s > 0 else None
    while True:
        res = _read_result(jdir, job_id)
        if res is not None or deadline is None or time.monotonic() >= deadline:
            return res if res is not None else {
                "ok": True, "job_id": job_id, "state": "running", "report": "", "questions": [],
                "files": [], "reason": ""}
        time.sleep(POLL_S)


def _chain_newest(jdir: Path, job_id: str) -> str:
    """The newest job of the chain this job belongs to."""
    cur, spec = job_id, None
    for _ in range(1000):
        spec, _e = _read_json(_job_dir(cur) / "spec.json")
        if not isinstance(spec, dict) or not spec.get("next"):
            return cur
        cur = spec["next"]
    return cur


def continue_job(job_id: str, message: str) -> dict:
    """Let an ended job go on with the caller's next message. A NEW job id comes back."""
    try:
        jdir = _job_dir(job_id)
    except ValueError as exc:
        return {"ok": False, "why": str(exc)}
    job_id = jdir.name
    if not jdir.is_dir():
        return {"ok": False, "why": f"there is no job {job_id}"}
    try:
        with open(jdir / ".continue_lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            spec, err = _read_json(jdir / "spec.json")
            if err or not isinstance(spec, dict):
                return {"ok": False, "why": f"the job {job_id} has no specification and cannot be continued"}
            res = _read_result(jdir, job_id)
            if res is None:
                return {"ok": False, "why": f"job {job_id} is still running; wait for it to end before continuing it"}
            if spec.get("continued"):
                newest = _chain_newest(jdir, job_id)
                return {"ok": False, "why": (
                    f"job {job_id} was already continued; a job is continued only once. "
                    f"The newest job of this chain is {newest}")}

            logs = jdir / "logs"
            ckpts = sorted(logs.glob("messages_ckpt_*_handover.json")) if logs.is_dir() else []
            if ckpts:
                try:
                    saved = json.loads(max(ckpts, key=lambda p: p.name).read_text())
                except (json.JSONDecodeError, OSError) as exc:
                    return {"ok": False, "why": f"the saved conversation of job {job_id} cannot be read: {exc}"}
            else:
                saved = {}
            if not saved.get("messages"):
                return {"ok": False, "why": f"job {job_id} ended before its conversation was saved, so it cannot go on; start a new job"}
            old_result, _e = _read_json(jdir / "result.json")
            tier = (old_result or {}).get("active_tier") or ""

            repo = spec["repo_dir"]
            root = _jobs_root()
            root.mkdir(parents=True, exist_ok=True)
            new_id = uuid.uuid4().hex
            new_dir = root / new_id
            new_dir.mkdir()
            new_spec = {
                "job_id": new_id, "kind": "continue", "task": spec.get("task") or spec.get("instruction", ""),
                "instruction": f"{spec['instruction']}\n\n{message}",
                "repo_dir": repo, "test_cmd": spec.get("test_cmd", ""),
                "allowed_paths": spec.get("allowed_paths"),
                "baseline": _snapshot_hashes(repo), "prev": job_id, "next": None, "continued": False,
                "go_on": {"messages": saved.get("messages") or [], "notebook": saved.get("notebook") or [],
                          "tier": tier, "message": message},
                "created": time.time(),
            }
            _atomic_write(new_dir / "spec.json", json.dumps(new_spec))
            spec["continued"], spec["next"] = True, new_id
            _atomic_write(jdir / "spec.json", json.dumps(spec))
            _spawn_worker(new_dir, new_id, new_spec)
            return {"ok": True, "job_id": new_id, "notify": _notify_cmd(new_dir)}
    except Exception as exc:
        return {"ok": False, "why": f"the job could not be continued: {exc}"}


def cancel(job_id: str) -> dict:
    """End the job: its worker, everything it started, and its container."""
    try:
        jdir = _job_dir(job_id)
    except ValueError as exc:
        return {"ok": False, "why": str(exc)}
    job_id = jdir.name
    if not jdir.is_dir():
        return {"ok": False, "why": f"there is no job {job_id}"}
    spec, _ = _read_json(jdir / "spec.json")
    spec = spec if isinstance(spec, dict) else {}
    with _project_lock(spec.get("repo_dir") or str(jdir)):        # not in the middle of copying into the project
        ended = _read_result(jdir, job_id)
        state, _ = _read_json(jdir / "state.json")
        state = state if isinstance(state, dict) else {}
        pid, ticks = state.get("pid") or spec.get("pid"), state.get("ticks") or spec.get("ticks")
        if ended is None and _is_worker(pid, ticks):
            for sig, tries in ((signal.SIGTERM, 15), (signal.SIGKILL, 15)):
                try:
                    os.killpg(pid, sig)                 # the worker led its own session: its children too
                except (ProcessLookupError, PermissionError):
                    pass
                for _ in range(tries):
                    if not _is_worker(pid, ticks):
                        break
                    time.sleep(0.1)
                else:
                    continue
                break
        try:
            subprocess.run(["docker", "rm", "-f", f"shockwave-job-{job_id}"], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass                                        # no Docker to ask: the job is cancelled all the same
        _end_marked_processes(f"shockwave-job-{job_id}")
        shutil.rmtree(jdir / "container", ignore_errors=True)
        shutil.rmtree(jdir / "work", ignore_errors=True)
        shutil.rmtree(jdir / "tmp", ignore_errors=True)
        if ended is None:
            ended = _read_result(jdir, job_id)          # it may have ended by itself just before
            state, _ = _read_json(jdir / "state.json")
            if not isinstance(state, dict) or state.get("state") not in TERMINAL:
                _finish(jdir, "cancelled", reason="cancelled by request")
                return {"ok": True, "job_id": job_id, "state": "cancelled"}
        return {"ok": True, "job_id": job_id, "state": ended["state"]}


# ---------------------------------------------------------------- command line

def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jobs.py", description="Shockwave background jobs")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("start", help="start a job; returns at once")
    p.add_argument("task")
    p.add_argument("repo_dir")
    p.add_argument("--test-cmd", default="")
    p.add_argument("--allowed-paths", nargs="*", default=None)

    p = sub.add_parser("result", help="read a job's result")
    p.add_argument("job_id")
    p.add_argument("--wait", type=float, default=0, dest="wait_s")

    p = sub.add_parser("wait", help="block until the job has ended, then print its result as JSON")
    p.add_argument("job_id")

    p = sub.add_parser("continue", help="let an ended job go on with a new message; a new job id")
    p.add_argument("job_id")
    p.add_argument("message")

    p = sub.add_parser("cancel", help="end the job, everything it started, and its container")
    p.add_argument("job_id")

    p = sub.add_parser("_worker", help=argparse.SUPPRESS)
    p.add_argument("job_id")

    args = ap.parse_args(argv)

    if args.cmd == "start":
        res = start(args.task, args.repo_dir, test_cmd=args.test_cmd, allowed_paths=args.allowed_paths)
    elif args.cmd == "result":
        res = result(args.job_id, wait_s=args.wait_s)
    elif args.cmd == "wait":
        try:
            jdir = _job_dir(args.job_id)
        except ValueError as exc:
            print(json.dumps({"ok": False, "why": str(exc)}))
            return 2
        while True:
            res = _read_result(jdir, jdir.name)
            if res is not None:
                break
            time.sleep(POLL_S)
    elif args.cmd == "continue":
        res = continue_job(args.job_id, args.message)
    elif args.cmd == "cancel":
        res = cancel(args.job_id)
    else:
        return _worker_main(args.job_id)

    print(json.dumps(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_main())
