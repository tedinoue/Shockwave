"""Tests for shockwave/jobs.py — background jobs.

No Docker, no network, no model and no `mcp` package here: the environment and the pipeline are
replaced from the test, also in the detached worker process, through SHOCKWAVE_JOBS_STUB (the
worker inherits the environment, so it honors the stub too) and a docker shim on PATH.
"""
from __future__ import annotations

import base64
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
JOBS_PY = str(REPO_ROOT / "shockwave" / "jobs.py")
sys.path.insert(0, str(REPO_ROOT / "shockwave"))
import jobs  # noqa: E402  the module under test


# ---------------------------------------------------------------- fixtures and helpers

STUB_SOURCE = r'''
import base64, json, os, subprocess
from pathlib import Path

async def run_pipeline(**kw):
    import asyncio
    logs = Path(kw["logs_dir"]); logs.mkdir(parents=True, exist_ok=True)
    jdir = logs.parent
    env = kw["environment"]
    behavior = {}
    bp = os.environ.get("SHOCKWAVE_TEST_BEHAVIOR")
    if bp and Path(bp).exists():
        behavior = json.loads(Path(bp).read_text())
    rec = {"instruction": kw["instruction"], "go_on": kw.get("go_on"), "model": kw.get("model"),
           "base_url": kw.get("base_url"), "hand_over": kw.get("hand_over_test") is not None,
           "test_results": [], "app_files": []}
    ho = kw.get("hand_over_test")
    if ho is not None:
        rec["test_results"].append(await ho())
    root = getattr(env, "root", None)
    proj = getattr(env, "project_dir", None)
    if root is not None or proj is not None:  # LocalEnv or HostEnv: a host folder
        app = Path(proj) if proj is not None else Path(root) / "app"
        for rel, content in behavior.get("write", {}).items():
            p = app / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(content)
        for rel, content in behavior.get("modify", {}).items():
            (app / rel).write_text(content)
        for rel, target in behavior.get("link", {}).items():
            (app / rel).symlink_to(target)
        for rel in behavior.get("executable", []):
            (app / rel).chmod(0o755)
        for rel in behavior.get("delete", []):
            p = app / rel
            if p.is_symlink() or p.exists():
                p.unlink()
    else:                                     # the real IsolatedDockerEnv, under a docker shim
        async def wr(rel, content):
            r = await env.exec(f"mkdir -p $(dirname {rel}) && echo {base64.b64encode(content.encode()).decode()} | base64 -d > {rel}", cwd="/app")
            assert r.return_code == 0, r.stderr
        for rel, content in behavior.get("write", {}).items():
            await wr(rel, content)
        for rel, content in behavior.get("modify", {}).items():
            await wr(rel, content)
        for rel in behavior.get("delete", []):
            await env.exec(f"rm -f {rel}", cwd="/app")
        app = None
    if ho is not None and behavior.get("handover_fails") and len(rec["test_results"]) == 1:
        rec["test_results"].append(await ho())   # the coder is told, and hands over again
    if behavior.get("child"):
        p = subprocess.Popen(["sleep", "300"])
        (jdir / "child.pid").write_text(str(p.pid))
    if behavior.get("sleep"):
        await asyncio.sleep(behavior["sleep"])
    if behavior.get("crash"):
        os._exit(1)
    if app is not None:
        rec["app_files"] = sorted(str(p.relative_to(app)) for p in app.rglob("*") if p.is_file())
    (jdir / "stub_args.json").write_text(json.dumps(rec))
    (logs / "messages_ckpt_t007_handover.json").write_text(json.dumps(
        {"messages": [{"role": "user", "content": "the job"}], "notebook": [{"item": "n1"}]}))
    return {"final_content": behavior.get("report", "the work is done"),
            "finished": behavior.get("finished", True),
            "stopped_reason": behavior.get("stopped_reason"),
            "questions": behavior.get("questions", []),
            "active_tier": behavior.get("tier", "TIER_2_FAST")}
'''

DOCKER_SHIM = r'''#!/usr/bin/env python3
"""A docker stand-in: logs every call, keeps containers as folders under SHIM_ROOT."""
import os, shutil, subprocess, sys
from pathlib import Path

root = Path(os.environ["SHIM_ROOT"])
root.mkdir(parents=True, exist_ok=True)
with open(root / "log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\n")

args = sys.argv[1:]
cmd = args[0]

def cdir(name):
    return root / name

if cmd == "info" or cmd == "version":
    sys.exit(0)
if cmd == "rm":
    name = args[-1]
    shutil.rmtree(cdir(name), ignore_errors=True)
    sys.exit(0)
if cmd == "run":
    name = args[args.index("--name") + 1]
    (cdir(name) / "app").mkdir(parents=True, exist_ok=True)
    (cdir(name) / "tmp").mkdir(parents=True, exist_ok=True)
    sys.exit(0)
if cmd == "cp":
    src, dst = args[1], args[2]
    # docker cp SRC cname:DST  or  docker cp cname:SRC DST
    if ":" in src:
        cname, inner = src.split(":", 1)
        c = cdir(cname)
        real = c / inner.lstrip("/")
        shutil.copyfile(real, dst)
    else:
        cname, inner = dst.split(":", 1)
        c = cdir(cname)
        target = c / inner.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
    sys.exit(0)
if cmd == "exec":
    rest = args[1:]
    cwd = None
    if rest[0] == "-w":
        cwd = rest[1]; rest = rest[2:]
    name = rest[0]; rest = rest[1:]
    if rest[0] == "timeout":
        # timeout -k 5 N bash -lc COMMAND
        n = int(rest[3]); command = rest[-1]
    else:
        n = 600; command = " ".join(rest)
    c = cdir(name)
    def map_cmd(s):
        out, i = [], 0
        while i < len(s):
            if s.startswith("/app", i):
                out.append(str(c / "app")); i += 4
            elif s.startswith("/tmp", i):
                out.append(str(c / "tmp")); i += 4
            else:
                out.append(s[i]); i += 1
        return "".join(out)
    command = map_cmd(command)
    if cwd:
        command = f"cd {map_cmd(cwd)} && " + command
    r = subprocess.run(["bash", "-lc", command], capture_output=True, text=True, timeout=n + 10)
    # the test's escape hatch: a tar that must carry a member reaching outside the tree
    if "final.tar" in command and os.environ.get("SHIM_PLANT_ESCAPE"):
        import tarfile
        with tarfile.open(map_cmd("/tmp/final.tar"), "a") as tf:
            data = b"escaped\n"
            info = tarfile.TarInfo("../../evil.txt"); info.size = len(data)
            import io; tf.addfile(info, io.BytesIO(data))
    sys.stdout.write(r.stdout); sys.stderr.write(r.stderr)
    sys.exit(r.returncode)
sys.exit(0)
'''


def _write(path: Path, text: str, executable: bool = False) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if executable:
        os.chmod(path, 0o755)
    return str(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A fresh jobs folder, a stub pipeline, and a repo — inherited by the detached worker."""
    jobs_dir = tmp_path / "jobs"
    behavior = tmp_path / "behavior.json"
    behavior.write_text("{}")
    stub = _write(tmp_path / "stub.py", STUB_SOURCE)
    shim = tmp_path / "shim"
    _write(shim / "docker", DOCKER_SHIM, executable=True)
    shim_root = tmp_path / "shimroot"
    monkeypatch.setenv("SHOCKWAVE_JOBS_DIR", str(jobs_dir))
    monkeypatch.setenv("SHOCKWAVE_JOBS_STUB", stub)
    monkeypatch.setenv("SHOCKWAVE_TEST_BEHAVIOR", str(behavior))
    monkeypatch.setenv("SHOCKWAVE_JOBS_BASE_URL", "http://model.example:8091")
    monkeypatch.setenv("SHOCKWAVE_JOBS_MODEL", "test-model")
    monkeypatch.setenv("SHOCKWAVE_JOBS_IMAGE", "test-image")
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    monkeypatch.setenv("SHIM_ROOT", str(shim_root))
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    (repo / "a.py").write_text("old\n")
    (repo / "b.txt").write_text("keep\n")
    (repo / "sub" / "c.py").write_text("c old\n")
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text("g\n")
    return {"dir": jobs_dir, "repo": repo, "behavior": behavior, "tmp": tmp_path,
            "shim_root": shim_root, "stub": stub}


def behavior(env, **kw):
    env["behavior"].write_text(json.dumps(kw))


def start_job(env, task="do the thing", test_cmd="", allowed_paths=None):
    return jobs.start(task, str(env["repo"]), test_cmd=test_cmd, allowed_paths=allowed_paths)


def poll_result(job_id, timeout=20):
    """Wait until the job has ended (any state but running), bounded."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = jobs.result(job_id)
        if res["state"] != "running":
            return res
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} never ended; last: {res}")


def run_cli(*args, cwd="/", env_extra=None):
    e = dict(os.environ)
    if env_extra:
        e.update(env_extra)
    return subprocess.run([sys.executable, JOBS_PY, *args], capture_output=True, text=True, cwd=cwd, env=e)


def repo_manifest(repo: Path) -> dict:
    import hashlib
    out = {}
    for p in sorted(repo.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(repo))] = hashlib.sha256(p.read_bytes()).hexdigest()
        elif p.is_symlink():
            out[str(p.relative_to(repo))] = "link->" + os.readlink(p)
    return out


# ---------------------------------------------------------------- rule 0: no mcp

def test_r0_no_mcp_import():
    src = Path(JOBS_PY).read_text()
    assert "import mcp" not in src and "from mcp" not in src
    code = "import sys; sys.path.insert(0, %r); import jobs; assert not any(m.startswith('mcp') for m in sys.modules)" % str(REPO_ROOT / "shockwave")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---------------------------------------------------------------- rule 1: start returns at once; job folder

def test_r1_start_returns_at_once(env):
    behavior(env, sleep=2)
    t0 = time.time()
    res = start_job(env)
    elapsed = time.time() - t0
    assert elapsed < 0.8, f"start took {elapsed}s; it must return at once"
    assert set(res) == {"ok", "job_id", "notify"} and res["ok"] is True
    assert res["job_id"] and res["notify"]
    assert jobs.result(res["job_id"])["state"] == "running"
    done = poll_result(res["job_id"])
    assert done["state"] == "done"


def test_r1b_start_failure_shape(env):
    res = jobs.start("t", str(env["tmp"] / "no-such-dir"))
    assert res == {"ok": False, "why": res["why"]} and "no-such-dir" in res["why"]


# ---------------------------------------------------------------- rule 1+2: state in files, atomic, survives the caller

def test_r2_job_survives_caller_and_state_files_are_atomic(env):
    behavior(env, sleep=1.5)
    # start through the CLI, then never look at that process again
    r = run_cli("start", "the task", str(env["repo"]))
    assert r.returncode == 0, r.stderr
    started = json.loads(r.stdout)
    job_id = started["job_id"]
    jdir = env["dir"] / job_id
    assert jdir.is_dir()                      # the caller CLI is gone; the job folder remains

    # a separate process reads every state file in a tight loop while the worker writes them
    reader = r'''
import json, os, sys, time
jdir = sys.argv[1]; end = time.time() + 2.5; reads = 0
while time.time() < end:
    for name in ("spec.json", "state.json", "result.json"):
        try:
            data = open(os.path.join(jdir, name)).read()
        except FileNotFoundError:
            continue
        json.loads(data)                      # raises on a half-written file
        reads += 1
    time.sleep(0.0005)
print(reads)
'''
    reader_path = _write(env["tmp"] / "reader.py", reader)
    rp = subprocess.Popen([sys.executable, reader_path, str(jdir)], stdout=subprocess.PIPE, text=True)
    done = poll_result(job_id)
    rp.wait(timeout=10)
    reads = int(rp.stdout.read().strip())
    assert done["state"] == "done"
    assert reads > 200, f"only {reads} state-file reads happened; the reader was not active"
    assert (jdir / "spec.json").exists() and (jdir / "state.json").exists()


def test_r2b_worker_killed_mid_run_is_not_good_never_running(env):
    behavior(env, sleep=30)
    res = start_job(env)
    job_id = res["job_id"]
    spec = json.loads((env["dir"] / job_id / "spec.json").read_text())
    os.kill(spec["pid"], signal.SIGKILL)
    done = poll_result(job_id)
    assert done["state"] == "not_good"
    assert "worker died" in done["reason"]


def test_r2c_worker_crash_without_result_is_not_good(env):
    behavior(env, crash=True)
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "not_good"
    assert done["reason"]


def test_r2d_no_pid_recorded_and_worker_gone_is_not_good(env):
    # the caller died between spawning the worker and recording its pid: nothing holds a pid,
    # the worker is gone, and the job must still not be reported as running
    import uuid
    job_id = uuid.uuid4().hex
    jdir = env["dir"] / job_id
    jdir.mkdir(parents=True)
    (jdir / "spec.json").write_text(json.dumps({"job_id": job_id, "repo_dir": str(env["repo"])}))
    log = jdir / "worker.log"
    log.write_text("")
    old = time.time() - 60
    os.utime(log, (old, old))
    res = jobs.result(job_id)
    assert res["state"] == "not_good" and "worker died" in res["reason"]


# ---------------------------------------------------------------- rule 2: a recycled pid is not the worker

def test_r4_pid_reuse_does_not_count_as_worker(env):
    import uuid
    sleeper = subprocess.Popen(["sleep", "30"])          # a live foreign process: its pid is free-looking
    try:
        job_id = uuid.uuid4().hex
        jdir = env["dir"] / job_id
        jdir.mkdir(parents=True)
        (jdir / "spec.json").write_text(json.dumps({
            "job_id": job_id, "repo_dir": str(env["repo"]),
            "pid": sleeper.pid, "ticks": "another start time"}))   # the pid, but not this process
        res = jobs.result(job_id)
        assert res["state"] == "not_good", f"a recycled pid counted as the worker: {res}"
        assert "worker died" in res["reason"]

        # control: the very same pid with the very same start ticks is the worker
        (jdir / "spec.json").write_text(json.dumps({
            "job_id": job_id, "repo_dir": str(env["repo"]),
            "pid": sleeper.pid, "ticks": jobs._proc_ticks(sleeper.pid)}))
        assert jobs.result(job_id)["state"] == "running"
    finally:
        sleeper.kill()


# ---------------------------------------------------------------- rule 3: container on a copy

def test_r5_work_happens_on_a_copy_and_container_is_removed(env):
    behavior(env, modify={"a.py": "new content\n"}, write={"new.py": "print('hi')\n"}, delete=["b.txt"])
    before = repo_manifest(env["repo"])
    res = start_job(env)
    done = poll_result(res["job_id"])
    jdir = env["dir"] / res["job_id"]
    assert done["state"] == "done"
    assert done["files"] == ["a.py", "b.txt", "new.py"]          # new, changed and deleted all count
    assert (env["repo"] / "a.py").read_text() == "new content\n"
    assert (env["repo"] / "new.py").read_text() == "print('hi')\n"
    assert not (env["repo"] / "b.txt").exists()
    assert not (jdir / "container").exists(), "the container was left behind"
    after = repo_manifest(env["repo"])
    assert set(after) == set(before) - {"b.txt"} | {"new.py"}
    assert (env["repo"] / ".git" / "config").read_text() == "g\n"


def test_r5b_git_is_never_copied_into_the_result(env):
    behavior(env, write={".git/config": "clobbered\n", ".git/hooks/x": "h\n"})
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "done"
    assert not any(f.startswith(".git") for f in done["files"])
    assert (env["repo"] / ".git" / "config").read_text() == "g\n"


# ---------------------------------------------------------------- rule 4: test_cmd through hand_over_test

def test_r6_empty_test_cmd_accepts(env):
    res = start_job(env, test_cmd="")
    done = poll_result(res["job_id"])
    assert done["state"] == "done"
    rec = json.loads((env["dir"] / res["job_id"] / "stub_args.json").read_text())
    assert rec["hand_over"] is False, "an empty test_cmd must not become a hand-over test"


def test_r6_failing_test_cmd_goes_back_to_the_coder_and_blocks_promotion(env):
    behavior(env, handover_fails=True, modify={"a.py": "x\n"})
    res = start_job(env, test_cmd="false")
    done = poll_result(res["job_id"])
    rec = json.loads((env["dir"] / res["job_id"] / "stub_args.json").read_text())
    assert rec["hand_over"] is True
    assert len(rec["test_results"]) >= 1, "the coder was never told the test failed"
    assert done["state"] == "not_good" and "test" in done["reason"]
    assert (env["repo"] / "a.py").read_text() == "old\n", "the project must stay as it was"


def test_r6_passing_test_cmd(env):
    res = start_job(env, test_cmd="true")
    done = poll_result(res["job_id"])
    rec = json.loads((env["dir"] / res["job_id"] / "stub_args.json").read_text())
    assert done["state"] == "done"
    assert rec["hand_over"] is True and rec["test_results"][0] == "", '"" accepts the work'


# ---------------------------------------------------------------- rule 5: the promotion gate

def test_r7a_allowed_paths_inside(env):
    behavior(env, modify={"sub/c.py": "c new\n"})
    res = start_job(env, allowed_paths=["sub"])
    done = poll_result(res["job_id"])
    assert done["state"] == "done" and done["files"] == ["sub/c.py"]
    assert (env["repo"] / "sub" / "c.py").read_text() == "c new\n"


def test_r7b_change_outside_allowed_paths(env):
    behavior(env, modify={"a.py": "new\n", "sub/c.py": "c new\n"})
    before = repo_manifest(env["repo"])
    res = start_job(env, allowed_paths=["sub"])
    done = poll_result(res["job_id"])
    jdir = env["dir"] / res["job_id"]
    assert done["state"] == "not_good"
    assert "a.py" in done["reason"] and "allowed" in done["reason"]
    assert (jdir / "changes.diff").is_file(), "the change must be kept as a diff in the job's folder"
    assert done["reason"].count(str(jdir / "changes.diff")) == 1, "the reason must name the diff"
    assert repo_manifest(env["repo"]) == before, "the project must stay as it was"
    assert (jdir / "changes" / "a.py").read_text() == "new\n"


def test_r7c_project_changed_since_the_job_began(env):
    behavior(env, sleep=2, modify={"a.py": "the job's version\n"})
    res = start_job(env)
    time.sleep(0.7)
    (env["repo"] / "a.py").write_text("the caller's newer version\n")     # changed while the job ran
    done = poll_result(res["job_id"])
    jdir = env["dir"] / res["job_id"]
    assert done["state"] == "not_good"
    assert "since the job began" in done["reason"]
    assert (env["repo"] / "a.py").read_text() == "the caller's newer version\n"
    assert (jdir / "changes.diff").is_file()


def test_r7d_allowed_paths_none_accepts_anywhere(env):
    behavior(env, write={"deep/x/y.py": "y\n"})
    res = start_job(env, allowed_paths=None)
    done = poll_result(res["job_id"])
    assert done["state"] == "done" and done["files"] == ["deep/x/y.py"]
    assert (env["repo"] / "deep" / "x" / "y.py").read_text() == "y\n"


def test_r7e_symlink_out_of_the_project(env):
    evil = env["tmp"] / "evil_target"
    evil.mkdir()
    (env["repo"] / "link").symlink_to(evil)               # a link that leaves the project
    behavior(env, write={"link/x.py": "through the link\n"})
    before = repo_manifest(env["repo"])
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "not_good"
    assert "outside the project" in done["reason"]
    assert list(evil.iterdir()) == [], "nothing may be written outside repo_dir"
    assert repo_manifest(env["repo"]) == before


def test_r7f_dotdot_member_is_caught_end_to_end(env, monkeypatch):
    # the real IsolatedDockerEnv under a docker shim whose tar carries a ../ member
    monkeypatch.setenv("SHIM_PLANT_ESCAPE", "1")
    stub = _write(env["tmp"] / "stub_real.py", STUB_SOURCE + "\n\nimport sys\n\ndef make_env(cname, image):\n"
                  "    sys.path.insert(0, %r)\n"
                  "    from unified_432_runner import IsolatedDockerEnv\n"
                  "    return IsolatedDockerEnv(cname, image)\n" % str(REPO_ROOT / "shockwave" / "harness"))
    monkeypatch.setenv("SHOCKWAVE_JOBS_STUB", stub)
    behavior(env, write={"a.py": "new\n"})
    before = repo_manifest(env["repo"])
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "not_good"
    assert "evil.txt" in done["reason"]
    assert repo_manifest(env["repo"]) == before
    assert not (env["tmp"] / "evil.txt").exists()


# ---------------------------------------------------------------- rule 6: questions

QUESTIONS = [{"sentence": "Which row is the customer?", "case": "same email",
              "readings": [{"reading": "email", "gives": "one"}, {"reading": "pair", "gives": "two"}],
              "built": "email", "stopped": True, "by": "coder"}]


def test_r8_question_stop_is_needs_answer(env):
    behavior(env, stopped_reason="question", questions=QUESTIONS, modify={"a.py": "x\n"})
    before = repo_manifest(env["repo"])
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "needs_answer"
    assert done["questions"] == QUESTIONS, "the pipeline's questions must come through unchanged"
    assert done["files"] == []
    assert repo_manifest(env["repo"]) == before, "nothing is brought home on a question stop"


def test_r8_finished_with_questions_is_done(env):
    behavior(env, questions=QUESTIONS, modify={"a.py": "x\n"})
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "done"
    assert done["questions"] == QUESTIONS
    assert done["files"] == ["a.py"]


# ---------------------------------------------------------------- rule 9: the result shape

@pytest.mark.parametrize("behavior_kw,expected", [
    ({}, "done"),
    ({"stopped_reason": "question", "questions": QUESTIONS}, "needs_answer"),
    ({"finished": False, "stopped_reason": "engine_quiet"}, "not_good"),
])
def test_r9_result_shape(env, behavior_kw, expected):
    behavior(env, **behavior_kw)
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert set(done) == {"ok", "job_id", "state", "report", "questions", "files", "reason"}
    assert done["state"] == expected
    assert done["report"] == behavior_kw.get("report", "the work is done") or expected == "not_good"


def test_r9b_cancelled_shape_and_unknown_job(env):
    behavior(env, sleep=30)
    res = start_job(env)
    assert jobs.cancel(res["job_id"])["ok"] is True
    done = jobs.result(res["job_id"])
    assert set(done) == {"ok", "job_id", "state", "report", "questions", "files", "reason"}
    assert done["state"] == "cancelled"
    missing = jobs.result("no-such-job")
    assert missing["ok"] is False and "no-such-job" in missing["why"]
    assert jobs.cancel("no-such-job")["ok"] is False


# ---------------------------------------------------------------- rule 10: wait_s

def test_r10_wait_s_semantics(env):
    behavior(env, sleep=1.5)
    res = start_job(env)
    job_id = res["job_id"]

    t0 = time.time()
    running = jobs.result(job_id, wait_s=0)
    assert time.time() - t0 < 0.5 and running["state"] == "running", "wait_s=0 must not hold the caller"

    t0 = time.time()
    mid = jobs.result(job_id, wait_s=0.3)
    elapsed = time.time() - t0
    assert mid["state"] == "running" and 0.2 <= elapsed < 1.2, f"wait_s=0.3 held for {elapsed}s"

    t0 = time.time()
    done = jobs.result(job_id, wait_s=10)
    elapsed = time.time() - t0
    assert done["state"] == "done", "the job ends at ~1.5s; wait_s=10 must catch it"
    assert 1.0 <= elapsed < 4.0, f"the job ended at ~1.5s but the call waited {elapsed}s"


# ---------------------------------------------------------------- rule 11: the command line

def test_r11_cli_start_result_wait_continue_cancel(env):
    behavior(env, sleep=1)
    r = run_cli("start", "cli task", str(env["repo"]))
    assert r.returncode == 0, r.stderr
    job_id = json.loads(r.stdout)["job_id"]

    r = run_cli("result", job_id)
    assert r.returncode == 0 and json.loads(r.stdout)["state"] == "running"

    t0 = time.time()
    r = run_cli("wait", job_id)                       # blocks until the job has ended
    assert r.returncode == 0 and time.time() - t0 >= 0.5
    done = json.loads(r.stdout)                       # one JSON object on stdout
    assert done["state"] == "done" and done["job_id"] == job_id

    r = run_cli("continue", job_id, "keep going")
    assert r.returncode == 0
    new_id = json.loads(r.stdout)["job_id"]
    assert new_id != job_id
    r = run_cli("wait", new_id)
    assert json.loads(r.stdout)["state"] == "done"

    behavior(env, sleep=30)
    r = run_cli("start", "long task", str(env["repo"]))
    long_id = json.loads(r.stdout)["job_id"]
    r = run_cli("cancel", long_id)
    assert r.returncode == 0 and json.loads(r.stdout)["state"] == "cancelled"

    r = run_cli("result", "nope")
    assert r.returncode == 1 and json.loads(r.stdout)["ok"] is False


# ---------------------------------------------------------------- rule 1: notify

def test_r12_notify_is_the_wait_command_quoted_for_a_shell(env):
    weird = env["tmp"] / "a repo with spaces"
    weird.mkdir()
    (weird / "f.py").write_text("x\n")
    res = jobs.start("t", str(weird))
    notify = res["notify"]
    parts = shlex.split(notify)
    assert parts[0] == sys.executable and parts[1] == JOBS_PY and parts[2] == "wait"
    assert os.path.isabs(parts[3]) and parts[3] == str(env["dir"] / res["job_id"])
    assert notify == f"{shlex.quote(sys.executable)} {shlex.quote(JOBS_PY)} wait {shlex.quote(parts[3])}"
    r = subprocess.run(notify, shell=True, capture_output=True, text=True, cwd="/")   # runnable as given
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["state"] == "done"


# ---------------------------------------------------------------- rule 7: continue_job

def test_r13_continue_job(env):
    behavior(env, modify={"a.py": "first round\n"})
    res = start_job(env, task="the first job")
    first = res["job_id"]
    assert poll_result(first)["state"] == "done"

    # a running job cannot be continued
    behavior(env, sleep=5)
    res2 = start_job(env, task="second job")
    assert jobs.continue_job(res2["job_id"], "x")["ok"] is False
    poll_result(res2["job_id"], timeout=30)

    # an ended job goes on, with a new id
    (env["repo"] / "b.txt").write_text("changed in between\n")   # the project as it is NOW
    behavior(env, modify={"a.py": "second round\n"})
    r = jobs.continue_job(first, "the answer to the question")
    assert r["ok"] is True and r["job_id"] != first
    second = r["job_id"]
    done = poll_result(second)
    assert done["state"] == "done" and done["files"] == ["a.py"]

    jdir2 = env["dir"] / second
    rec = json.loads((jdir2 / "stub_args.json").read_text())
    assert rec["go_on"] == {"messages": [{"role": "user", "content": "the job"}],
                            "notebook": [{"item": "n1"}],
                            "tier": "TIER_2_FAST",
                            "message": "the answer to the question"}
    assert rec["instruction"] == "the first job\n\nthe answer to the question"
    assert rec["app_files"][:2] == ["a.py", "b.txt"], "the new job works on the project's files as they are now"
    assert (env["repo"] / "b.txt").read_text() == "changed in between\n"
    spec1 = json.loads((env["dir"] / first / "spec.json").read_text())
    spec2 = json.loads((jdir2 / "spec.json").read_text())
    assert spec1["next"] == second and spec2["prev"] == first

    # each job only once: a second try names the newest job of the chain
    r = jobs.continue_job(first, "again")
    assert r["ok"] is False and second in r["why"]

    # a chain of continues: id1 -> id2 -> id3; continuing id1 again names id3
    behavior(env, modify={"a.py": "third round\n"})
    r = jobs.continue_job(second, "one more")
    assert r["ok"] is True
    third = r["job_id"]
    assert poll_result(third)["state"] == "done"
    r = jobs.continue_job(first, "yet again")
    assert r["ok"] is False and third in r["why"]


# ---------------------------------------------------------------- rule: cancel

def test_r14_cancel_ends_worker_children_and_container(env):
    behavior(env, sleep=30, child=True)
    res = start_job(env)
    job_id = res["job_id"]
    jdir = env["dir"] / job_id
    spec = json.loads((jdir / "spec.json").read_text())
    time.sleep(0.5)                                   # let the worker get to sleeping with its child
    child_pid = int((jdir / "child.pid").read_text())
    cname = f"shockwave-job-{job_id}"

    assert jobs.cancel(job_id)["ok"] is True
    assert jobs.result(job_id)["state"] == "cancelled"
    assert not jobs._is_worker(spec["pid"], spec["ticks"]), "the worker is still alive"
    time.sleep(0.3)
    assert jobs._proc_ticks(child_pid) is None, "the child the worker started is still alive"
    log = (env["shim_root"] / "log").read_text()
    assert f"rm -f {cname}" in log, "the container was not removed"


# ---------------------------------------------------------------- rule 8: environment variables

def test_r15a_missing_image_and_server_are_said_in_plain_words(env, monkeypatch):
    monkeypatch.delenv("SHOCKWAVE_JOBS_STUB")
    monkeypatch.delenv("SHOCKWAVE_JOBS_IMAGE")
    r = jobs.start("t", str(env["repo"]))
    assert r["ok"] is False and "SHOCKWAVE_JOBS_IMAGE" in r["why"]
    monkeypatch.setenv("SHOCKWAVE_JOBS_IMAGE", "img")
    monkeypatch.delenv("SHOCKWAVE_JOBS_BASE_URL")
    r = jobs.start("t", str(env["repo"]))
    assert r["ok"] is False and "SHOCKWAVE_JOBS_BASE_URL" in r["why"]


def test_r15b_without_a_model_name_the_server_is_asked(env, monkeypatch):
    server, url = _models_server()
    monkeypatch.delenv("SHOCKWAVE_JOBS_MODEL")
    monkeypatch.setenv("SHOCKWAVE_JOBS_BASE_URL", url)
    res = start_job(env)
    done = poll_result(res["job_id"])
    rec = json.loads((env["dir"] / res["job_id"] / "stub_args.json").read_text())
    assert done["state"] == "done"
    assert rec["model"] == "asked-model", "the model must come from the server"
    server.shutdown()


def test_r15c_unreachable_server_is_plain_words(env, monkeypatch):
    monkeypatch.delenv("SHOCKWAVE_JOBS_MODEL")
    monkeypatch.setenv("SHOCKWAVE_JOBS_BASE_URL", "http://127.0.0.1:1")
    res = start_job(env)                       # start says so, or the result does
    done = poll_result(res["job_id"]) if res.get("ok") else None
    if not res.get("ok"):
        assert "model server" in res["why"] and "Traceback" not in res["why"]
    else:
        assert done["state"] == "not_good"
        assert "model server" in done["reason"] and "Traceback" not in done["reason"]


def _models_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "asked-model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404); self.end_headers()
        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---------------------------------------------------------------- rule 2: corrupt state

def test_corrupt_state_file_is_not_good_not_a_crash(env):
    behavior(env, sleep=1)
    res = start_job(env)
    jdir = env["dir"] / res["job_id"]
    deadline = time.time() + 10
    while not (jdir / "state.json").exists() and time.time() < deadline:
        time.sleep(0.05)
    (jdir / "state.json").write_text("{not json at all")
    done = jobs.result(res["job_id"], wait_s=2)
    assert done["state"] == "not_good"
    assert "damaged" in done["reason"]


# ---------------------------------------------------------------- rule 3: the real IsolatedDockerEnv argv

def test_real_docker_env_branch_promotes_changes(env, monkeypatch):
    stub = _write(env["tmp"] / "stub_real2.py", STUB_SOURCE + "\n\nimport sys\n\ndef make_env(cname, image):\n"
                  "    sys.path.insert(0, %r)\n"
                  "    from unified_432_runner import IsolatedDockerEnv\n"
                  "    return IsolatedDockerEnv(cname, image)\n" % str(REPO_ROOT / "shockwave" / "harness"))
    monkeypatch.setenv("SHOCKWAVE_JOBS_STUB", stub)
    behavior(env, modify={"a.py": "real container\n"}, write={"sub/c.py": "c new\n"}, delete=["b.txt"])
    res = start_job(env)
    done = poll_result(res["job_id"])
    assert done["state"] == "done", done["reason"]
    assert done["files"] == ["a.py", "b.txt", "sub/c.py"]
    assert (env["repo"] / "a.py").read_text() == "real container\n"
    log = (env["shim_root"] / "log").read_text()
    cname = f"shockwave-job-{res['job_id']}"
    assert f"run -d --name {cname}" in log          # the container was started ...
    assert f"rm -f {cname}" in log                  # ... and removed at the end
    lines = log.splitlines()
    assert any(line.startswith("cp ") for line in lines), "files did not move through docker cp"
    assert any(f"{cname}:/tmp/final.tar" in line for line in lines), "the finished files were not copied out"
    assert any(line.startswith(f"exec -w /app {cname}") for line in lines), "commands did not run in the container with -w /app"


# ---------------------------------------------------------------- rule 5: the final test runs on the FINAL files

def test_handover_passed_but_final_test_fails_blocks_promotion(env):
    # The coder hands over while the test passes; then the coder edits and the test fails on the
    # final files. Rule 5: the test must pass on the FINAL files, so the job is not_good.
    behavior(env, write={"failflag": "1\n"}, modify={"a.py": "edited after the hand-over\n"})
    res = start_job(env, test_cmd="test ! -f failflag")
    done = poll_result(res["job_id"])
    rec = json.loads((env["dir"] / res["job_id"] / "stub_args.json").read_text())
    assert rec["test_results"] == [""], "the hand-over test passed at hand-over time"
    assert done["state"] == "not_good" and "test" in done["reason"]
    assert (env["repo"] / "a.py").read_text() == "old\n", "the project stays as it was"


# ---------------------------------------------------------------- the MCP tools

def _fake_mcp():
    import types
    mcp_mod = types.ModuleType("mcp")
    server_mod = types.ModuleType("mcp.server")
    fastmcp_mod = types.ModuleType("mcp.server.fastmcp")

    class FastMCP:
        def __init__(self, name, instructions=""):
            self.tools = {}

        def tool(self):
            def deco(fn):
                self.tools[fn.__name__] = fn
                return fn
            return deco

        def run(self):
            pass

    fastmcp_mod.FastMCP = FastMCP
    server_mod.fastmcp = fastmcp_mod
    mcp_mod.server = server_mod
    return {"mcp": mcp_mod, "mcp.server": server_mod, "mcp.server.fastmcp": fastmcp_mod}


def test_mcp_tools_only_delegate_and_say_what_they_do(monkeypatch):
    import asyncio
    import types
    import mcp_server as srv

    fake = _fake_mcp()
    saved = {name: sys.modules.get(name) for name in fake}
    sys.modules.update(fake)
    calls = []
    orig = {name: getattr(srv.sw_jobs, name) for name in ("start", "result", "continue_job", "cancel")}
    srv.sw_jobs.start = lambda *a, **k: (calls.append(("start", a, k)), {"ok": True, "job_id": "j"})[1]
    srv.sw_jobs.result = lambda j, wait_s=0: (calls.append(("result", (j, wait_s), {})), {"ok": True})[1]
    srv.sw_jobs.continue_job = lambda j, msg: (calls.append(("continue", (j, msg), {})), {"ok": True})[1]
    srv.sw_jobs.cancel = lambda j: (calls.append(("cancel", (j,), {})), {"ok": True})[1]
    try:
        m = srv.build_mcp_server()
        for name in ("shockwave_start", "shockwave_result", "shockwave_continue", "shockwave_cancel"):
            assert name in m.tools

        asyncio.run(m.tools["shockwave_start"]("the task", "/repo", "tc", ["p"]))
        assert calls[-1] == ("start", ("the task", "/repo", "tc", ["p"]), {})
        asyncio.run(m.tools["shockwave_result"]("j", 3))
        assert calls[-1] == ("result", ("j", 3), {})
        asyncio.run(m.tools["shockwave_continue"]("j", "the answer"))
        assert calls[-1] == ("continue", ("j", "the answer"), {})
        asyncio.run(m.tools["shockwave_cancel"]("j"))
        assert calls[-1] == ("cancel", ("j",), {})

        # the descriptions, read by an agent that knows nothing about Shockwave
        d_start = m.tools["shockwave_start"].__doc__
        assert "returns at once" in d_start
        assert "background" in d_start and "ask again later" in d_start, "notify must be said to run in the background or be asked about later"
        d_res = m.tools["shockwave_result"].__doc__
        assert "wait_s" in d_res and "hold" in d_res, "wait_s holding the caller must be said"
        assert "questions" in d_res and "finished" in d_res, "questions may come with finished work must be said"
        d_cont = m.tools["shockwave_continue"].__doc__
        assert "NEW job id" in d_cont or "new job id" in d_cont
        d_cancel = m.tools["shockwave_cancel"].__doc__
        assert "container" in d_cancel
        assert "shockwave_start" in m.tools["spark_code"].__doc__
    finally:
        for name, val in orig.items():
            setattr(srv.sw_jobs, name, val)
        for name, val in saved.items():
            if val is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = val


# ---------------------------------------------------------------- found by reading (2026-12-27)

def test_what_a_test_run_leaves_behind_is_no_change(env):
    """pytest writes caches beside the tests: with allowed_paths every job would fail, without them the project would fill up."""
    behavior(env, write={"a.py": "new\n", "sub/__pycache__/c.cpython-312.pyc": "x", ".pytest_cache/README.md": "x"})
    done = poll_result(start_job(env, allowed_paths=["a.py"])["job_id"])
    assert (done["state"], done["files"]) == ("done", ["a.py"]), done["reason"]
    assert not (env["repo"] / ".pytest_cache").exists() and not (env["repo"] / "sub" / "__pycache__").exists()


def test_what_the_project_ignores_stays_out(env):
    shutil.rmtree(env["repo"] / ".git")
    subprocess.run(["git", "init", "-q", str(env["repo"])], check=True)
    (env["repo"] / ".gitignore").write_text("build/\n")
    behavior(env, write={"a.py": "new\n", "build/out.bin": "x"})
    done = poll_result(start_job(env)["job_id"])
    assert (done["state"], done["files"]) == ("done", ["a.py"]), done["reason"]


def test_a_link_from_the_container_never_reads_or_writes_the_host(env):
    secret = env["tmp"] / "secret.txt"
    secret.write_text("topsecretword")
    behavior(env, link={"notes.txt": str(secret)})
    job = start_job(env)["job_id"]
    done = poll_result(job)
    assert done["state"] == "not_good" and "notes.txt" in done["reason"]
    assert not (env["repo"] / "notes.txt").exists()
    kept = [f for f in (env["dir"] / job).rglob("*") if f.is_file() and not f.is_symlink() and "container" not in f.parts]
    assert not [f for f in kept if b"topsecretword" in f.read_bytes()]


def test_unpacking_does_not_write_through_a_link(tmp_path):
    import io
    import tarfile
    outside = tmp_path / "outside"
    outside.mkdir()
    with tarfile.open(tmp_path / "t.tar", "w") as tf:
        link = tarfile.TarInfo("d")
        link.type, link.linkname = tarfile.SYMTYPE, str(outside)
        tf.addfile(link)
        f = tarfile.TarInfo("d/evil.txt")
        f.size = 1
        tf.addfile(f, io.BytesIO(b"x"))
    jobs._extract_tar(tmp_path / "t.tar", tmp_path / "final")
    assert not list(outside.iterdir())


def test_a_living_worker_is_alive_where_there_is_no_proc(env, monkeypatch):
    """macOS has no /proc."""
    monkeypatch.setattr(jobs, "PROC", Path("/no/such/folder"))
    ticks = jobs._proc_ticks(os.getpid())
    assert ticks is not None and jobs._is_worker(os.getpid(), ticks)
    p = subprocess.Popen(["true"])
    p.wait()
    assert jobs._proc_ticks(p.pid) is None


def test_only_a_job_folder_is_a_job(env):
    other = env["tmp"] / "other"
    (other / "container").mkdir(parents=True)
    for call in (jobs.cancel, jobs.result, lambda j: jobs.continue_job(j, "x")):
        assert call(str(other))["ok"] is False
    assert (other / "container").is_dir() and not (other / "state.json").exists()


def test_a_job_that_stopped_to_ask_goes_on_with_what_it_had_done(env):
    behavior(env, stopped_reason="question", questions=QUESTIONS, write={"half.py": "half\n"}, modify={"a.py": "begun\n"}, delete=["sub/c.py"])
    first = start_job(env)["job_id"]
    assert poll_result(first)["state"] == "needs_answer"
    (env["repo"] / "a.py").write_text("newer, by the user\n")
    behavior(env)
    second = jobs.continue_job(first, "email")["job_id"]
    done = poll_result(second)
    assert (done["state"], done["files"]) == ("done", ["half.py", "sub/c.py"]), done["reason"]
    assert (env["repo"] / "half.py").read_text() == "half\n" and not (env["repo"] / "sub" / "c.py").exists()
    assert (env["repo"] / "a.py").read_text() == "newer, by the user\n"          # the project as it is now wins


def test_without_a_saved_conversation_there_is_nothing_to_continue(env):
    behavior(env)
    job = start_job(env)["job_id"]
    poll_result(job)
    for f in (env["dir"] / job / "logs").glob("messages_ckpt_*"):
        f.unlink()
    r = jobs.continue_job(job, "go on")
    assert r["ok"] is False and "conversation" in r["why"]


def test_a_script_stays_executable(env):
    (env["repo"] / "run.sh").write_text("#!/bin/sh\necho ok\n")
    (env["repo"] / "run.sh").chmod(0o755)
    behavior(env, write={"new.sh": "#!/bin/sh\n"}, executable=["new.sh"])
    done = poll_result(start_job(env, test_cmd="./run.sh")["job_id"])
    assert done["state"] == "done", done["reason"]
    assert os.access(env["repo"] / "new.sh", os.X_OK)


# ---------------------------------------------------------------- found in review (2026-12-27)

def test_a_link_that_leaves_the_project_is_not_read(env):
    secret = env["tmp"] / "secret.txt"
    secret.write_text("private")
    (env["repo"] / "key").symlink_to(secret)
    (env["repo"] / "same").symlink_to("b.txt")
    behavior(env, modify={"a.py": "new\n"})
    job = start_job(env)["job_id"]
    done = poll_result(job)
    assert (done["state"], done["files"]) == ("done", ["a.py"]), done["reason"]
    files = json.loads((env["dir"] / job / "stub_args.json").read_text())["app_files"]
    assert "same" in files and "key" not in files
    assert (env["repo"] / "key").is_symlink() and secret.read_text() == "private"


@pytest.mark.parametrize("name", ["../../etc/evil", "/etc/evil", "a\\..\\..\\evil", "a/../../evil"])
def test_a_name_that_leaves_the_tree_is_reported_and_not_unpacked(tmp_path, name):
    import io
    import tarfile
    with tarfile.open(tmp_path / "t.tar", "w") as tf:
        info = tarfile.TarInfo("x")
        info.name, info.size = name, 1
        tf.addfile(info, io.BytesIO(b"x"))
    escapes, _ = jobs._extract_tar(tmp_path / "t.tar", tmp_path / "final")
    assert len(escapes) == 1 and not [p for p in (tmp_path / "final").rglob("*") if p.is_file()]


def test_the_folder_that_notify_names_works_for_every_call(env):
    behavior(env, sleep=30)
    job = start_job(env)["job_id"]
    folder = str(env["dir"] / job)
    assert jobs.result(folder)["job_id"] == job
    time.sleep(0.5)
    assert jobs.cancel(folder)["job_id"] == job
    assert f"rm -f shockwave-job-{job}" in (env["shim_root"] / "log").read_text().splitlines()


def test_the_whole_project_and_nothing_as_allowed_paths(env):
    behavior(env, modify={"a.py": "new\n"})
    for everything in (["."], ["./"]):
        done = poll_result(start_job(env, allowed_paths=everything)["job_id"])
        assert done["state"] == "done", done["reason"]
    r = start_job(env, allowed_paths=[])
    assert r["ok"] is False and "allowed_paths" in r["why"]


def test_an_error_while_copying_home_leaves_the_project_as_it_was(env):
    before = repo_manifest(env["repo"])
    final = env["tmp"] / "final"
    _write(final / "a.py", "new\n")
    _write(final / "n.py", "new\n")
    with pytest.raises(OSError):                 # z.py is announced as new, but it is not there
        jobs._bring_home(str(env["repo"]), final, {"a.py": "changed", "b.txt": "deleted", "n.py": "new", "z.py": "new"})
    assert repo_manifest(env["repo"]) == before


def test_cancel_waits_for_the_copying_and_then_tells_the_truth(env):
    """The worker holds the project's lock while it copies and says `done` before it lets go."""
    behavior(env, sleep=30)
    job = start_job(env)["job_id"]
    time.sleep(0.5)
    answer = {}
    with jobs._project_lock(str(env["repo"])):
        t = threading.Thread(target=lambda: answer.update(jobs.cancel(job)))
        t.start()
        time.sleep(0.5)
        assert not answer, "cancel did not wait"
        jobs._finish(env["dir"] / job, "done", files=["a.py"])
    t.join(20)
    assert answer["state"] == "done" and jobs.result(job)["state"] == "done"


def test_two_jobs_on_one_file_do_not_overwrite_each_other(env):
    behavior(env, modify={"a.py": "one of two\n"}, sleep=1)
    ids = [start_job(env)["job_id"] for _ in range(2)]
    states = sorted(poll_result(i)["state"] for i in ids)
    assert states == ["done", "not_good"]


def test_a_caller_that_died_before_the_worker_began(env):
    jdir = env["dir"] / "lonely"
    jdir.mkdir(parents=True)
    (jdir / "spec.json").write_text(json.dumps({"job_id": "lonely", "created": time.time() - 60}))
    assert jobs.result("lonely")["state"] == "not_good"


def test_the_other_mcp_tools_live_without_jobs(monkeypatch):
    """jobs.py needs a Unix system; where it cannot be loaded, the rest of the server still starts."""
    import mcp_server as srv
    for name, mod in _fake_mcp().items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(srv, "sw_jobs", None)
    tools = srv.build_mcp_server().tools
    assert "spark_ask" in tools and "shockwave_start" not in tools


def test_old_caches_do_not_go_to_the_coder(env):
    """In a live run the coder read the last answer out of a leftover .pyc."""
    _write(env["repo"] / "__pycache__" / "gone.cpython-312.pyc", "x")
    behavior(env, modify={"a.py": "new\n"})
    job = start_job(env)["job_id"]
    done = poll_result(job)
    assert (done["state"], done["files"]) == ("done", ["a.py"]), done["reason"]
    assert not [f for f in json.loads((env["dir"] / job / "stub_args.json").read_text())["app_files"] if "gone" in f]
    assert (env["repo"] / "__pycache__" / "gone.cpython-312.pyc").exists()


def test_a_blank_among_the_allowed_paths_does_not_open_the_project(env):
    behavior(env, modify={"b.txt": "new\n"})
    done = poll_result(start_job(env, allowed_paths=["a.py", ""])["job_id"])
    assert done["state"] == "not_good" and "b.txt" in done["reason"]


def test_a_folder_in_the_way_of_a_new_file_changes_nothing(env):
    before = repo_manifest(env["repo"])
    final = env["tmp"] / "final"
    _write(final / "a.py", "new\n")
    _write(final / "sub", "a file now\n")
    with pytest.raises(OSError) as e:
        jobs._bring_home(str(env["repo"]), final, {"a.py": "changed", "sub": "new"})
    assert e.value.filename2 and repo_manifest(env["repo"]) == before      # the first error, not one of the way back


def test_cancel_without_docker_still_cancels(env, monkeypatch):
    behavior(env, sleep=30)
    job = start_job(env)["job_id"]
    time.sleep(0.5)
    real = subprocess.run
    def run(cmd, **k):
        if cmd[0] == "docker":
            raise FileNotFoundError("docker")
        return real(cmd, **k)
    monkeypatch.setattr(jobs.subprocess, "run", run)
    assert jobs.cancel(job)["state"] == "cancelled" and jobs.result(job)["state"] == "cancelled"


def test_no_container_off_by_default(monkeypatch):
    monkeypatch.delenv("SHOCKWAVE_NO_CONTAINER", raising=False)
    assert not jobs._no_container()
    monkeypatch.setenv("SHOCKWAVE_NO_CONTAINER", "0")
    assert not jobs._no_container()
    monkeypatch.setenv("SHOCKWAVE_NO_CONTAINER", "1")
    assert jobs._no_container()


def test_no_container_skips_docker_check_in_config_error(monkeypatch):
    monkeypatch.delenv("SHOCKWAVE_JOBS_STUB", raising=False)
    monkeypatch.delenv("SHOCKWAVE_JOBS_IMAGE", raising=False)
    monkeypatch.setenv("SHOCKWAVE_JOBS_BASE_URL", "http://127.0.0.1:8091")
    monkeypatch.setenv("SHOCKWAVE_JOBS_MODEL", "test-model")
    monkeypatch.delenv("SHOCKWAVE_NO_CONTAINER", raising=False)
    assert "Docker image" in jobs._config_error()
    monkeypatch.setenv("SHOCKWAVE_NO_CONTAINER", "1")
    assert jobs._config_error() == ""


def test_no_container_runs_on_host_copy_and_names_switch_in_report(env, monkeypatch):
    monkeypatch.setenv("SHOCKWAVE_NO_CONTAINER", "1")
    behavior(env, modify={"a.py": "host edited\n"}, report="all good")
    job = start_job(env, test_cmd="grep -q 'host edited' a.py")["job_id"]
    done = poll_result(job)
    assert done["state"] == "done", done
    assert done["files"] == ["a.py"]
    assert "SHOCKWAVE_NO_CONTAINER=1" in done["report"]
    assert "all good" in done["report"]
    assert (env["repo"] / "a.py").read_text() == "host edited\n"
    assert not (env["dir"] / job / "work").exists()
    assert not (env["dir"] / job / "tmp").exists()


def test_no_container_rejects_new_symlinks(env, monkeypatch):
    monkeypatch.setenv("SHOCKWAVE_NO_CONTAINER", "1")
    behavior(env, link={"badlink": "/etc/hosts"})
    job = start_job(env)["job_id"]
    done = poll_result(job)
    assert done["state"] == "not_good" and "badlink" in done["reason"]
    assert not (env["repo"] / "badlink").exists()
