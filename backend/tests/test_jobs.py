"""긴 작업 실행기 · GPU 확인 · 올리기 · 받기(가짜 도구 · 가짜 nvidia-smi, 격리 끔. bwrap 시험은 리눅스에서만)"""
import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import pytest

from app.services import job_service as jobs
from main import create_app
from conftest import (HERE, ORIGIN, app_client, edit_config, gpu_calls, job_events, job_of, login, set_gpu, start_job,
                      wait_for, wait_job)
from fake_nvidia_smi import FAKE_UUID
from app.services.turn_service import child_env, proc_identity

LINUX = pytest.mark.skipif(not (hasattr(os, "killpg") and os.path.exists("/proc/self/stat")),
                           reason="리눅스(묶음 신호 · /proc)에서만(GPU 서버에서 돈다)")
BWRAP = pytest.mark.skipif(not (shutil.which("bwrap") and os.path.exists("/proc/self/stat")),
                           reason="리눅스 bwrap이 있어야 함(GPU 서버에서 돈다)")
PC = pytest.mark.skipif(os.name != "nt", reason="PC(윈도우)에서만: GPU 서버에는 드라이버 라이브러리가 있어 GPU에 붙는다")
GHOST = 2**22 + 7  # 리눅스 PID 상한(pid_max 기본 4194304)보다 큰 수: 어디에도 없는 PID
YIELD = "다른 프로세스가 GPU 0을 쓰기 시작해 비켰습니다"


@pytest.fixture
def jc(env, tools):
    """입장한 시험 클라이언트(시험용 등록표)"""
    with app_client(env) as c:
        login(c, env)
        yield c


@pytest.fixture
def spawned(monkeypatch):
    """jobs가 부른 Popen: argv · 인자 · 부른 스레드 이름 · 프로세스"""
    seen, real = [], subprocess.Popen

    def spy(argv, **kw):
        call = {"argv": list(argv), "kw": kw, "thread": threading.current_thread().name}
        seen.append(call)
        call["proc"] = real(argv, **kw)
        return call["proc"]

    monkeypatch.setattr(jobs.subprocess, "Popen", spy)
    return seen


def kinds(evs: list, kind: str) -> list:
    return [e["data"] for e in evs if e["kind"] == kind]


def job_dir(env, jid: str) -> Path:
    return env.var / "jobs" / jid


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def cancel(c, jid: str):
    return c.post(f"/api/jobs/{jid}/cancel", headers=ORIGIN)


def up(c, name: str, body: bytes = b"data"):
    return c.post("/api/uploads", params={"name": name}, content=body,
                  headers={**ORIGIN, "content-type": "application/octet-stream"})


def gpu_apps(env) -> list:
    return read(env.gpu).get("apps", []) if env.gpu.exists() else []


def add_gpu_app(env, pid: int, uuid: str = FAKE_UUID, **state) -> None:
    """도구가 적은 줄은 두고 계산 프로세스를 더한다(state는 mode 등)"""
    st = read(env.gpu) if env.gpu.exists() else {}
    st["apps"] = st.get("apps", []) + [[uuid, pid, 10]]
    env.gpu.write_text(json.dumps(st | state), encoding="utf-8")


def wait_attached(c, env, jid: str) -> None:
    """도구가 가짜 nvidia-smi에 자기 PID를 적고 감시가 몇 번 돈 뒤"""
    wait_for(lambda: job_of(c, jid).meta["pid"] in [a[1] for a in gpu_apps(env)], what="GPU 붙기")
    time.sleep(0.5)


def old_job(env, name: str, **fields) -> Path:
    """앞 상황판이 남긴 작업 폴더(meta.json · 첫 기록 · out/)"""
    folder = job_dir(env, name)
    (folder / "out").mkdir(parents=True)
    meta = {"id": name, "tool": "fake", "label": "가짜 도구", "status": "running", "progress": None, "msg": None,
            "gpu": False, "threads": 1, "sandbox": "off", "rc": None, "reason": None, "pid": None, "pid_start": None,
            "pid_cmd": None, "created": "2026-12-10T00:00:00.000+00:00", "started": None, "ended": None} | fields
    job = jobs.Job(folder, meta)
    job.set()
    job.add("job", {"state": "running", "tool": "fake", "gpu": False, "threads": 1, "sandbox": "off"})
    return folder


def child_alive(mark: int) -> bool:
    """fake_tool의 손자(명령줄에 agentdash-child-<mark>)가 바깥 /proc에 있는지"""
    word = f"agentdash-child-{mark}".encode()
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            with contextlib.suppress(OSError):
                if word in (p / "cmdline").read_bytes():
                    return True
    return False


# 등록 · 칸 ---------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    {"bwrap": ""}, {"bwrap": 5}, {"nvidia_smi": "nvidia-smi"}, {"nvidia_smi": []}, {"nvidia_smi": [""]},
    {"gpu_uuid": FAKE_UUID.upper()}, {"gpu_uuid": "GPU-0"}, {"gpu_uuid": FAKE_UUID + "\n"}, {"gpu_idle_mib": -1},
    {"gpu_idle_mib": "1"}, {"gpu_idle_mib": True}, {"gpu_idle_mib": float("inf")}, {"cpu_slots": 0}, {"cpu_slots": 65},
    {"cpu_slots": 1.5}, {"cpu_slots": True},
    # 조각 6: null 또는 절대 경로 문자열만(파일이 있는지는 보지 않음). NUL은 Popen이 OSError가 아닌 ValueError를 내어
    # 작업이 디스크에서 '실행 중'으로 남는다
    {"m3d_python": "python3"}, {"m3d_python": ""}, {"m3d_python": 3}, {"m3d_python": ["/usr/bin/python3"]},
    {"m3d_python": sys.executable + "\0"},
    {"m3d_src": "src"}, {"m3d_src": ""}, {"m3d_src": 1.5}, {"m3d_src": []}, {"m3d_src": str(HERE) + "\0"}])
def test_config_checks(env, bad):
    edit_config(env, **bad)
    with pytest.raises(RuntimeError):  # 어긋나면 뜨지 않는다(조각 1과 같음)
        create_app(env.var)


@pytest.mark.parametrize("tool", ["nope", "Fake", "", "fake "])
def test_unknown_tool_is_400_and_nothing_runs(jc, env, tool):
    r = start_job(jc, tool)
    assert r.status_code == 400 and r.json()["detail"] == "등록되지 않은 도구입니다"
    assert jc.app.state.jobs.jobs == {} and not list((env.var / "jobs").iterdir())


BAD_FIELDS = [b'{"nope": 1}', b'{"steps": true}', b'{"steps": "1"}', b'{"steps": 1.0}', b'{"steps": NaN}',
              b'{"steps": 1e999}', b'{"steps": 100001}', b'{"steps": -1}', b'{"delay": NaN}', b'{"delay": Infinity}',
              b'{"delay": 1e999}', b'{"delay": 999999999999999999999999999999}', b'{"delay": true}',
              b'{"noise": 1}', b'{"input": "nothere.png"}', b'{"input": "../x.png"}', b'{"input": 5}',
              b'{"\\ud800": 1}', b'{"input": "\\ud800.png"}', b'{"input": null}', b'{"input": ["a.png"]}']


@pytest.mark.parametrize("config", BAD_FIELDS)
def test_bad_fields_are_400_without_echo(jc, env, config):
    body = b'{"tool": "fake", "config": ' + config + b"}"
    r = jc.post("/api/jobs", content=body, headers={**ORIGIN, "content-type": "application/json"})
    assert r.status_code == 400, r.text
    for word in ("nope", "ud800", "nothere", "x.png", "100001", "1e999", "999999", "NaN", "Infinity"):
        assert word not in r.text  # 받은 칸 이름 · 값은 되돌리지 않는다
    assert jc.app.state.jobs.jobs == {} and not list((env.var / "jobs").iterdir())


def test_upload_field_must_be_regular_file(jc, env):
    (env.var / "uploads" / "dir.png").mkdir()
    assert start_job(jc, input="dir.png").status_code == 400


def test_missing_field_without_default_is_400(jc, monkeypatch):
    need = dict(jobs.TOOLS["fake"], fields={"need": {"type": "int", "label": "필수", "min": 0, "max": 9}})
    monkeypatch.setitem(jobs.TOOLS, "need", need)
    assert start_job(jc, "need").status_code == 400
    jid = start_job(jc, "need", need=3).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"


MULTI = {"type": "multi", "label": "날씨", "options": ["맑음", "구름", "비"], "default": ["맑음"]}


@pytest.mark.parametrize("v,want", [(None, ["맑음"]), (["비", "맑음"], ["맑음", "비"]), (["구름"], ["구름"])])
def test_multi_field_keeps_registry_order(tmp_path, v, want):
    """여러 개 고르는 칸: 등록표 목록의 글자 1개 이상 · 겹침 없음, 순서는 등록표 순(빠지면 기본값)"""
    tool = {"fields": {"w": MULTI}}
    assert jobs.check_fields(tool, {} if v is None else {"w": v}, tmp_path) == {"w": want}


@pytest.mark.parametrize("v", [[], ["눈"], ["맑음", "맑음"], "맑음", [["맑음"]], [{"a": 1}], [1], None])
def test_multi_field_refuses(tmp_path, v):
    assert jobs.check_fields({"fields": {"w": MULTI}}, {"w": v}, tmp_path) == (400, "칸 값이 맞지 않습니다: 날씨")


def test_batch_condition_lists():
    """묶음 조건 칸(날씨 · 시간 · 카메라 · 옷 · 성별은 남 · 여만, 나이는 칸 없이 키 비율): 목록은 등록표 한 곳"""
    got = {k: (f["label"], f["options"], f["default"]) for k, f in jobs.M3D_BATCH["fields"].items() if f["type"] == "multi"}
    assert got == {"weather": ("날씨", ["맑음", "구름", "비", "눈"], ["맑음"]),
                   "time": ("시간", ["새벽", "아침", "점심", "해질녘", "저녁", "야간"], ["점심"]),
                   "camera": ("카메라", ["RGB", "적외선"], ["RGB"]),
                   "clothes": ("옷", ["무관", "밝은", "어두운"], ["무관"]), "gender": ("성별", ["남", "여"], ["남"])}
    assert not any(f["type"] == "multi" for f in jobs.M3D["fields"].values())  # 미리보기는 조건을 읽지 않는다


def test_defaults_and_upload_path(jc, env):
    assert up(jc, "in.txt", b"hello").status_code == 201
    jid = start_job(jc, steps=1, input="in.txt", dump=True).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    sent = read(job_dir(env, jid) / "job.json")
    assert {k: sent[k] for k in ("steps", "delay", "rc", "noise", "gpu")} == {
        "steps": 1, "delay": 0, "rc": 0, "noise": False, "gpu": 0}  # 빠진 칸은 기본값
    assert os.path.isabs(sent["input"]) and os.path.samefile(sent["input"], env.var / "uploads" / "in.txt")
    assert read(job_dir(env, jid) / "out" / "dump.json")["config"] == sent  # 도구가 읽은 값 = 칸 값


def test_listing_shape(jc, env, monkeypatch):
    data = jc.get("/api/jobs").json()
    assert set(data) == {"tools", "jobs", "uploads", "upload_max_mib", "running", "sandbox", "broken"}
    fake = next(t for t in data["tools"] if t["name"] == "fake")
    assert fake["label"] == "가짜 도구" and fake["gpu"] is False and fake["threads"] == 1 and "steps" in fake["fields"]
    assert data["upload_max_mib"] == 50 and data["running"] == {"gpu": None, "threads": 0, "cpu_slots": 8}
    monkeypatch.setattr(jobs, "DONE_LIST", 1)  # 끝난 것은 최근 n개, 새것 먼저
    ids = []
    for _ in range(2):
        ids.append(start_job(jc, steps=0).json()["id"])
        wait_job(jc, ids[-1])
    [only] = jc.get("/api/jobs").json()["jobs"]
    assert only["id"] == ids[-1] and set(only) == {"id", "tool", "label", "status", "progress", "msg", "gpu", "threads",
                                                   "sandbox", "rc", "reason", "pid", "created", "started", "ended"}


# 실행 · 환경 --------------------------------------------------------------------
def test_argv_cwd_and_thread(jc, env, spawned):
    jid = start_job(jc, steps=0).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    d = job_dir(env, jid)
    [call] = [s for s in spawned if str(HERE / "fake_tool.py") in s["argv"]]
    assert call["argv"] == [sys.executable, str(HERE / "fake_tool.py"), "--config", str(d / "job.json"),
                            "--out", str(d / "out")]
    assert os.path.samefile(call["kw"]["cwd"], d / "out")
    assert call["kw"]["start_new_session"] is True and call["kw"]["stdin"] == subprocess.DEVNULL
    assert call["thread"] == f"job-{jid}"  # 요청 스레드가 아니라 그 작업의 실행 스레드(프로세스가 끝날 때까지 산다)


def test_env_is_exact(jc, env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("SOME_SECRET", "x")
    cpu = start_job(jc, steps=0, dump=True).json()["id"]
    wait_job(jc, cpu)
    gpu = start_job(jc, "fake_gpu", steps=0, dump=True, gpu=1).json()["id"]
    assert wait_job(jc, gpu)["status"] == "done"
    for jid, cuda in ((cpu, ""), (gpu, "0")):
        d = job_dir(env, jid)
        got = read(d / "out" / "dump.json")["env"]
        assert got == child_env() | {"TMPDIR": str(d / "tmp"), "PYTHONUNBUFFERED": "1", "OMP_NUM_THREADS": "1",
                                     "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "CUDA_VISIBLE_DEVICES": cuda}


@pytest.fixture
def bare_home(tmp_path, monkeypatch):
    """조각 48: 가릴 비밀 자리가 없는 홈 · HF_HOME(명령 모양 시험이 이 PC · 서버의 실제 홈에 기대지 않게)"""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(k, str(home))
    monkeypatch.setenv("HF_HOME", str(home / "hf"))
    monkeypatch.setattr(jobs, "RUN_USER", home / "run-user")  # /run/user/<uid>도 이 PC · 서버 것에 기대지 않게
    return home


def test_bwrap_command_shape(tmp_path, monkeypatch, bare_home):
    monkeypatch.setattr(jobs, "scope", lambda limits=(): [])
    tool = {"runner": ["/venv/bin/python"], "script": "/repo/tools/x.py"}
    d, var = tmp_path / "j", tmp_path / "var"
    out, tmp = str(d / "out"), str(d / "tmp")
    inner = ["/venv/bin/python", "/repo/tools/x.py", "--config", str(d / "job.json"), "--out", out]
    assert jobs.command("/usr/bin/bwrap", d, tool, var=var) == [
        "/usr/bin/bwrap", "--unsetenv", "XDG_RUNTIME_DIR", "--unsetenv", "INVOCATION_ID",
        "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev", "--tmpfs", "/dev/shm", "--proc", "/proc",
        "--bind", out, out, "--bind", tmp, tmp, "--unshare-pid", "--die-with-parent", *inner]
    assert jobs.command(None, d, tool, var=var) == inner
    (var / "keys").mkdir(parents=True)  # 가림 인자는 --proc 뒤, 쓰기 자리 앞
    cmd = jobs.command("/usr/bin/bwrap", d, tool, var=var)
    i = cmd.index("/proc") + 1
    keys = os.path.realpath(var / "keys")
    assert cmd[i:i + 5] == ["--tmpfs", keys, "--remount-ro", keys, "--bind"]
    assert jobs.command(None, d, tool, var=var) == inner
    with pytest.raises(TypeError):  # var를 빠뜨리면 가림 없이 돌지 않게
        jobs.command("/usr/bin/bwrap", d, tool)


def secret_places(var: Path, home: Path, hf: Path) -> tuple[list, list]:
    """조각 48: 가릴 폴더 · 파일 자리(claude_settings.json 읽기 거부와 짝)"""
    dirs = [var / "keys", var / "run", home / ".claude", home / ".ssh", home / ".config" / "gh", home / "run-user"]
    files = [var / "token", home / ".git-credentials", home / ".netrc", hf / "token", hf / "stored_tokens"]
    return dirs, files


def test_masks_only_existing(tmp_path, bare_home):
    var, hf = tmp_path / "var", bare_home / "hf"
    dirs, files = secret_places(var, bare_home, hf)
    assert jobs.masks(var) == []
    for x in dirs:
        x.mkdir(parents=True)
    for x in files:
        x.parent.mkdir(parents=True, exist_ok=True)
        x.write_text("s", encoding="utf-8")
    (var / "config.json").write_text("{}", encoding="utf-8")
    got = jobs.masks(var)
    assert [got[i:i + 4] for i in range(0, 4 * len(dirs), 4)] == [
        ["--tmpfs", r, "--remount-ro", r] for r in map(os.path.realpath, dirs)]
    assert [got[i:i + 3] for i in range(4 * len(dirs), len(got), 3)] == [
        ["--ro-bind", str(var / "empty"), os.path.realpath(x)] for x in files]
    assert (var / "empty").read_bytes() == b""  # /dev/null은 --ro-bind(nodev)로 묶으면 열 때 EACCES라 빈 일반 파일
    (var / "empty").write_text("x", encoding="utf-8")
    (var / "token").unlink()  # 없는 자리는 인자 없음(bwrap이 못 묶어 실패한다)
    assert os.path.realpath(var / "token") not in jobs.masks(var) and (var / "empty").read_bytes() == b""
    rel = Path(os.path.relpath(var))  # 상대 var(AGENT_DASH_VAR): bwrap은 작업 폴더 기준으로 찾으므로 절대 경로로
    assert str(var / "empty") in jobs.masks(rel)


def test_masks_cover_settings_read_deny(tmp_path, bare_home):
    """claude_settings.json의 Read 거부 자리마다 도구 칸에서도 가린다(한쪽만 고쳐지지 않게). var/**는 세 자리만:
    도구가 var/jobs · uploads · design · docs를 읽는다"""
    var, hf = tmp_path / "var", bare_home / "hf"
    dirs, files = secret_places(var, bare_home, hf)
    for x in dirs:
        x.mkdir(parents=True)
    for x in files:
        x.parent.mkdir(parents=True, exist_ok=True)
        x.write_text("s", encoding="utf-8")
    masked = {x for x in jobs.masks(var) if x not in ("--tmpfs", "--remount-ro", "--ro-bind", str(var / "empty"))}
    deny = json.loads((HERE.parent / "claude_settings.json").read_text(encoding="utf-8"))
    reads = [r[5:-1].removesuffix("/**") for r in deny["permissions"]["deny"] if r.startswith("Read(")]
    assert reads
    for t in reads:
        if t.startswith("~/"):
            want = [bare_home / t[2:]]
        elif t.endswith("backend/var"):
            want = [var / "keys", var / "run", var / "token"]
        else:
            assert "/huggingface/" in t, t
            want = [hf / t.rsplit("/", 1)[1]]
        for w in want:  # 그 자리나 조상 폴더가 가려짐
            real = os.path.realpath(w)
            assert any(real == m or real.startswith(m + os.sep) for m in masked), t


@LINUX
@BWRAP
def test_bwrap_hides_secrets(tmp_path, monkeypatch, bare_home):
    """GPU 서버: 칸 안에서 비밀 폴더는 비어 보이고 비밀 파일은 빈 글, 다른 var 파일은 읽히고 out/에는 쓴다"""
    monkeypatch.setattr(jobs, "scope", lambda limits=(): [])
    var, hf = tmp_path / "var", bare_home / "hf"
    dirs, files = secret_places(var, bare_home, hf)
    for x in dirs:
        x.mkdir(parents=True)
        (x / "s").write_text("비밀", encoding="utf-8")
    for x in files:
        x.parent.mkdir(parents=True, exist_ok=True)
        x.write_text("비밀", encoding="utf-8")
    (var / "config.json").write_text("{}", encoding="utf-8")
    probe = tmp_path / "probe.py"
    probe.write_text(f"""import json, os, sys
dirs, files = {[str(x) for x in dirs]!r}, {[str(x) for x in files]!r}
seen = [x for x in dirs if os.listdir(x)] + [x for x in files if open(x, encoding="utf-8").read()]
seen += [] if open({str(var / "config.json")!r}).read() == "{{}}" else ["config"]
open(os.path.join(sys.argv[-1], "ok.txt"), "w").write(json.dumps(seen))
""", encoding="utf-8")
    d = tmp_path / "j"
    (d / "out").mkdir(parents=True)
    (d / "tmp").mkdir()
    cmd = jobs.command(shutil.which("bwrap"), d, {"runner": [sys.executable], "script": str(probe)}, var=var)
    r = subprocess.run(cmd, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads((d / "out" / "ok.txt").read_text(encoding="utf-8")) == []


def test_heavy_programs_start_in_their_own_scope(tmp_path, monkeypatch, bare_home):
    """조각 25: bwrap 앞에 systemd-run --scope(상황판과 다른 묶음). systemd-run · 사용자 버스가 없거나 격리를 끄면 앞머리 없음"""
    tool, d = {"runner": ["py"], "script": "x.py"}, tmp_path / "j"
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert jobs.scope() == [] and jobs.command("/b/bwrap", d, tool, var=d)[0] == "/b/bwrap"  # 버스 없음
    (tmp_path / "bus").touch()
    pre = ["env", f"XDG_RUNTIME_DIR={tmp_path}", "systemd-run", "--user", "--scope", "--quiet", "--collect",
           "--description=agent-dash", "--"]
    cmd = jobs.command("/b/bwrap", d, tool, var=d)
    assert cmd[:len(pre) + 1] == [*pre, "/b/bwrap"]
    assert jobs.command(None, d, tool, var=d)[0] == "py"
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert jobs.scope() == []
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **k: None)
    assert jobs.scope() == []


def test_tool_limits_and_no_network(tmp_path, monkeypatch, bare_home):
    """조각 27: 등록표 limits는 묶음 속성(-p)으로, net 거짓은 --unshare-net, tmpfs는 빈 /var/tmp(쓰기 자리 묶기보다 앞).
    셋 다 없으면 지금 모양 그대로"""
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    (tmp_path / "bus").touch()
    d = tmp_path / "j"
    cmd = jobs.command("/b/bwrap", d, {"runner": ["py"], "script": "x.py", "net": False, "tmpfs": True,
                                       "limits": ["MemoryMax=4G", "TasksMax=256"]}, var=d)
    assert cmd[cmd.index("/proc") + 1:cmd.index("/proc") + 6] == ["--tmpfs", "/var/tmp", "--bind", str(d / "out"), str(d / "out")]
    assert cmd[cmd.index("--description=agent-dash"):cmd.index("/b/bwrap")] == [
        "--description=agent-dash", "-p", "MemoryMax=4G", "-p", "TasksMax=256", "--"]
    assert cmd[cmd.index("--unshare-pid"):cmd.index("--die-with-parent")] == ["--unshare-pid", "--unshare-net"]
    plain = jobs.command("/b/bwrap", d, {"runner": ["py"], "script": "x.py"}, var=d)
    assert "-p" not in plain and "--unshare-net" not in plain and "/var/tmp" not in plain
    deck = jobs.tools(jobs.DEFAULTS | {"docs_root": "/r", "docs_store": "/s", "docs_logo": "/l", "bwrap": None})["docs_deck"]
    assert (deck["net"], deck["limits"], deck["fixed"]) == (False, ["MemoryMax=4G", "TasksMax=256"],
                                                            {"root": "/r", "store": "/s", "bwrap": None, "logo_dir": "/l"})
    assert deck["tmpfs"] and jobs.DOCS["tmpfs"] and jobs.DOCS["net"] is False  # 문서 도구 둘 다 LibreOffice, 네트워크 없음


def test_docs_deck_cover_fields(env, tools, monkeypatch):
    """조각 70: 로고 · 팀 · 작성자는 도구의 job.json까지(빠지면 끔 · 빈 글), logo_dir는 서버 값만(요청 · config.json이 못 바꿈),
    40자 넘음 · 줄바꿈 · 제어 글자는 400"""
    monkeypatch.setattr(jobs, "DECK", jobs.DECK | {"script": jobs.TOOLS["fake"]["script"]})  # 진짜 도구는 돌리지 않음(job.json만 본다)
    edit_config(env, docs_logo="/etc")
    with app_client(env) as c:
        login(c, env)

        def deck(**config):
            return c.post("/api/jobs", json={"tool": "docs_deck", "config": {"project": "p", **config}}, headers=ORIGIN)

        def saved(r):
            assert r.status_code == 202, r.text
            wait_job(c, r.json()["id"])
            got = read(job_dir(env, r.json()["id"]) / "job.json")
            return {k: got[k] for k in ("logo", "team", "author", "logo_dir")}

        here = os.path.abspath(env.var / "logo")
        assert saved(deck()) == {"logo": False, "team": "", "author": "", "logo_dir": here}
        assert saved(deck(logo=True, team="가" * 40, author="홍 길동")) == {"logo": True, "team": "가" * 40, "author": "홍 길동", "logo_dir": here}
        for bad in ({"logo_dir": "/tmp"}, {"logo": 1}, {"logo": None}, {"team": "가" * 41}, {"author": "가" * 41}, {"team": None},
                    *({k: f"가{x}나"} for k in ("team", "author") for x in "\n\r\t\0\x7f\x85\u2028\u2029")):
            assert deck(**bad).status_code == 400, bad


def test_bwrap_found_path_is_used(env, tools, monkeypatch, spawned):
    edit_config(env, bwrap="bwrap-fake")
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **k: "/opt/fake/bwrap" if name == "bwrap-fake" else None)
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/jobs").json()["sandbox"] == "on"
        jid = start_job(c, steps=0).json()["id"]
        m = wait_job(c, jid)
        assert m["status"] == "failed" and m["sandbox"] == "on"  # 가짜 경로라 실행은 실패
        [call] = [s for s in spawned if s["argv"][0] == "/opt/fake/bwrap"]
        assert call["argv"] == jobs.command("/opt/fake/bwrap", job_dir(env, jid), jobs.TOOLS["fake"], var=env.var)


def test_recorded_command_waits_past_exec_gaps(env, tools, monkeypatch):
    """조각 25 보완: 앞머리(env -> systemd-run -> bwrap)가 바뀌는 순간 /proc 명령줄은 잠깐 빈 값이다(GPU 서버 실측 0.3 ~ 1.2ms).
    빈 값에서 멈추면 pid_cmd가 ''로 남아 재시작 정리가 남은 작업을 못 알아본다 -> bwrap 명령줄이 보일 때까지 기다린다"""
    edit_config(env, bwrap="bwrap-fake")
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **k: "/opt/fake/bwrap" if name == "bwrap-fake" else None)
    monkeypatch.setattr(jobs, "scope", lambda limits=(): ["env", "--"])
    real = subprocess.Popen  # 앞머리 · bwrap 없이 도구만 띄운다(다른 호출은 그대로)
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda argv, **kw: real(
        argv[argv.index("--die-with-parent") + 1:] if "--die-with-parent" in argv else argv, **kw))
    final = "/opt/fake/bwrap\0--unsetenv\0"
    seen = iter([("7", "env\0--\0"), ("7", ""), ("7", "systemd-run\0"), ("7", ""), ("7", final)])
    monkeypatch.setattr(jobs, "proc_identity", lambda pid: next(seen, ("7", final)))
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, steps=20, delay=0.05).json()["id"]
        wait_for(lambda: job_of(c, jid).meta["pid"], what="작업 시작")
        assert job_of(c, jid).meta["pid_cmd"] == final
        assert wait_job(c, jid)["status"] == "done"


def test_missing_bwrap_refuses(env, tools):
    edit_config(env, bwrap="no-such-bwrap-x7")
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/jobs").json()["sandbox"] == "missing"
        r = start_job(c)
        assert r.status_code == 503 and "bwrap" in r.json()["detail"]
        assert c.app.state.jobs.jobs == {} and not list((env.var / "jobs").iterdir())  # 격리 없이 돌지 않는다


def test_sandbox_off_is_marked(jc, env):
    assert jc.get("/api/jobs").json()["sandbox"] == "off"
    jid = start_job(jc, steps=0).json()["id"]
    wait_job(jc, jid)
    assert read(job_dir(env, jid) / "meta.json")["sandbox"] == "off"
    assert job_events(jc, jid)[0]["data"] == {"state": "running", "tool": "fake", "gpu": False, "threads": 1,
                                              "sandbox": "off"}
    assert jc.get("/api/jobs").json()["jobs"][0]["sandbox"] == "off"


def test_missing_runner_fails_and_frees_slot(env, tools, monkeypatch):
    monkeypatch.setitem(jobs.TOOLS, "broken", dict(jobs.TOOLS["fake"], runner=[str(env.var / "no-python")]))
    edit_config(env, cpu_slots=1)
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, "broken").json()["id"]
        m = wait_job(c, jid)
        assert m["status"] == "failed" and m["reason"].startswith("실행하지 못했습니다")
        assert any(d["text"].startswith("실행하지 못했습니다") for d in kinds(job_events(c, jid), "error"))
        ok = start_job(c, steps=0).json()["id"]  # 자리(1)가 돌아왔다
        assert wait_job(c, ok)["status"] == "done"


@LINUX
def test_niceness_10(jc, env):
    jid = start_job(jc, steps=0, dump=True).json()["id"]
    wait_job(jc, jid)
    assert read(job_dir(env, jid) / "out" / "dump.json")["nice"] == 10


# 진행 · 결과 --------------------------------------------------------------------
def test_progress_result_and_tmp(jc, env):
    jid = start_job(jc, steps=3).json()["id"]
    m = wait_job(jc, jid)
    assert (m["status"], m["rc"], m["reason"], m["progress"], m["msg"], m["pid"]) == ("done", 0, None, 1, "3/3", None)
    evs = job_events(jc, jid)
    assert [e["seq"] for e in evs] == list(range(1, len(evs) + 1))
    assert kinds(evs, "progress") == [{"p": 1 / 3, "msg": "1/3"}, {"p": 2 / 3, "msg": "2/3"}, {"p": 1.0, "msg": "3/3"}]
    assert [e["kind"] for e in evs][-2:] == ["result", "job"] and evs[-1]["data"] == {"state": "done", "rc": 0,
                                                                                     "reason": None}
    d = job_dir(env, jid)
    res = read(d / "result.json")
    assert {k: res[k] for k in ("id", "tool", "state", "rc", "reason", "files", "files_more", "result")} == {
        "id": jid, "tool": "fake", "state": "done", "rc": 0, "reason": None, "files": [], "files_more": False,
        "result": {"steps": 3}}
    assert res["started"] and res["ended"] and (d / "result.json").read_bytes().isascii()
    assert read(d / "meta.json")["status"] == "done" and not (d / "tmp").exists() and (d / "events.jsonl").exists()


@pytest.mark.parametrize("rc, reason", [(1, "종료 코드 1"), (2, "설정 · 입력 오류"), (7, "종료 코드 7")])
def test_exit_codes_and_stderr_tail(jc, rc, reason):
    jid = start_job(jc, steps=1, rc=rc, stderr=5000).json()["id"]
    m = wait_job(jc, jid)
    assert (m["status"], m["rc"], m["reason"]) == ("failed", rc, reason)
    assert kinds(job_events(jc, jid), "stderr") == [{"text": "b" * 4000}]  # 파일 끝 4000자만


def test_odd_lines(jc, env):
    jid = start_job(jc, steps=1, noise=True).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    evs = job_events(jc, jid)
    assert [d["text"] for d in kinds(evs, "stdout")] == ["not json", "[1, 2]", "y" * 2000, '{"other": 1}']
    assert kinds(evs, "progress") == [{"p": None, "msg": "\ud800 broken"}, {"p": None, "msg": "bad � byte"},
                                      {"p": 1.0, "msg": "1/1"}]  # 범위 밖 · 글자 · NaN progress는 버림
    assert read(job_dir(env, jid) / "result.json")["result"] == {"steps": 1, "s": "\ud800"}
    for path in ("/api/jobs", f"/api/jobs/{jid}"):  # 짝 없는 서로게이트가 있어도 응답은 ASCII JSON
        r = jc.get(path)
        assert r.status_code == 200 and r.text.isascii()


@pytest.mark.parametrize("kind", [2, 3])  # NaN이 든 결과 · 64KiB 넘는 결과
def test_bad_result_is_dropped(jc, env, kind):
    jid = start_job(jc, steps=0, result=kind).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    assert read(job_dir(env, jid) / "result.json")["result"] is None
    assert any("결과" in d["text"] for d in kinds(job_events(jc, jid), "error"))


def test_long_line_is_cut_then_next_is_read(jc, monkeypatch):
    monkeypatch.setattr(jobs, "LINE_MAX", 1000)
    jid = start_job(jc, steps=0, long=True).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    evs = job_events(jc, jid)
    assert kinds(evs, "stdout") == [{"text": "x" * 1000}]  # 앞 1000바이트만, 나머지는 줄바꿈까지 버림
    assert kinds(evs, "progress") == [{"p": 0.5, "msg": "after long"}]


def test_file_list(jc, env, monkeypatch):
    jid = start_job(jc, steps=0, files=True).json()["id"]
    wait_job(jc, jid)
    res = read(job_dir(env, jid) / "result.json")
    assert res["files"] == [{"path": "a.txt", "size": 6}, {"path": "d/x.txt", "size": 1},
                            {"path": "한글 이름.txt", "size": 3}]  # 링크 · 폴더 제외
    assert res["files_more"] is (os.name != "nt")  # 리눅스는 UTF-8이 아닌 이름을 빼고 "더 있음"
    assert kinds(job_events(jc, jid), "result")[0]["files"] == res["files"]
    monkeypatch.setattr(jobs, "FILES_CAP", 2)
    jid = start_job(jc, steps=0, files=True).json()["id"]
    wait_job(jc, jid)
    res = read(job_dir(env, jid) / "result.json")
    assert [f["path"] for f in res["files"]] == ["a.txt", "d/x.txt"] and res["files_more"] is True


@pytest.fixture
def gone_entry(monkeypatch):
    """os.scandir가 gone.txt를 stat이 실패하는 항목으로 낸다(훑는 사이 지워진 파일 · 들어갈 수 없는 폴더의 파일)"""
    real = os.scandir

    class Gone:
        def __init__(self, e):
            self.name, self.path = e.name, e.path

        def is_dir(self, follow_symlinks=True):
            return False

        def is_file(self, follow_symlinks=True):
            return True

        def stat(self, follow_symlinks=True):
            raise PermissionError(13, "들어갈 수 없음")

    @contextlib.contextmanager
    def scandir(path="."):
        with real(path) as it:
            yield [Gone(e) if e.name == "gone.txt" else e for e in it]

    monkeypatch.setattr(os, "scandir", scandir)


def test_scan_files_deep_and_bad_entries(tmp_path, gone_entry):
    """깊은 폴더 · stat이 실패하는 항목 · 방향 바꾸기 글자 이름: 예외 없이 그 항목만 빼고 more"""
    out = deep = tmp_path / "out"
    out.mkdir()
    for _ in range(100):
        deep = deep / "d"
        deep.mkdir()
    for p in (out / "a.txt", out / "gone.txt", out / "r‮txt.exe", deep / "x.txt"):
        p.write_text("x", encoding="utf-8")
    depth, f = 0, sys._getframe()
    while f:
        depth, f = depth + 1, f.f_back
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(depth + 50)  # 폴더 깊이만큼 재귀하면 넘는다(실제로는 1000단쯤에서 RecursionError)
    try:
        files, more = jobs.scan_files(out)
    finally:
        sys.setrecursionlimit(limit)
    assert files == [{"path": "a.txt", "size": 1}, {"path": "d/" * 100 + "x.txt", "size": 1}] and more is True


def test_log_cap(jc, monkeypatch):
    monkeypatch.setattr(jobs, "LOG_CAP", 20)
    jid = start_job(jc, steps=0, flood=100).json()["id"]
    m = wait_job(jc, jid)
    assert (m["status"], m["progress"], m["msg"]) == ("done", 0.99, "flood 99")  # 진행 값은 마지막 값
    evs = job_events(jc, jid)
    assert len(evs) == 20 + 3 and [e["kind"] for e in evs][-3:] == ["error", "result", "job"]  # 끝 기록은 상한과 무관
    assert "기록 상한" in evs[-3]["data"]["text"]


def test_events_paging(jc):
    jid = start_job(jc, steps=0, flood=600).json()["id"]
    wait_job(jc, jid)
    first = jc.get(f"/api/jobs/{jid}").json()
    assert len(first["events"]) == 500 and first["more"] is True and first["job"]["status"] == "done"
    rest = jc.get(f"/api/jobs/{jid}?after=500").json()
    assert [e["seq"] for e in rest["events"]] == list(range(501, 604)) and rest["more"] is False
    assert jc.get(f"/api/jobs/{jid}?after=-1").status_code == 422
    assert jc.get("/api/jobs/" + "0" * 32).status_code == 404


def test_finish_steps_keep_going(jc, env, monkeypatch):
    def boom(*a, **k):
        raise OSError("디스크가 가득 참")

    monkeypatch.setattr(jobs, "write_result", boom)
    monkeypatch.setattr(jobs.shutil, "rmtree", boom)
    jid = start_job(jc, steps=1).json()["id"]
    m = wait_job(jc, jid)
    assert m["status"] == "done" and m["pid"] is None
    evs = job_events(jc, jid)
    assert kinds(evs, "job")[-1]["state"] == "done" and len([d for d in kinds(evs, "error") if "끝 처리" in d["text"]]) == 2
    d = job_dir(env, jid)
    assert read(d / "meta.json")["status"] == "done" and not (d / "result.json").exists() and (d / "tmp").exists()
    assert jc.get("/api/jobs").json()["running"]["threads"] == 0


def test_finally_frees_slot_when_finish_breaks(jc, monkeypatch):
    jid = start_job(jc, steps=10, delay=0.1).json()["id"]
    job = job_of(jc, jid)
    wait_for(lambda: job.meta["pid"] is not None, what="도구 실행")

    def boom(*a, **k):
        raise OSError("디스크가 가득 참")

    monkeypatch.setattr(job, "set", boom)  # meta.json도 못 쓴다
    monkeypatch.setattr(jobs, "end_state", boom)  # 끝 상태도 못 정한다
    m = wait_job(jc, jid)
    assert (m["status"], m["reason"], m["pid"]) == ("failed", "상황판 오류", None)
    assert jc.get("/api/jobs").json()["running"]["threads"] == 0


# 취소 ------------------------------------------------------------------------
def test_cancel_flow(jc):
    jid = start_job(jc, steps=400, delay=0.05).json()["id"]
    wait_for(lambda: job_of(jc, jid).proc is not None, what="도구 실행")
    assert cancel(jc, jid).status_code == 202
    assert cancel(jc, jid).status_code == 409  # 이미 취소 중
    assert wait_job(jc, jid)["status"] == "cancelled"
    assert [d["state"] for d in kinds(job_events(jc, jid), "job")] == ["running", "stopping", "cancelled"]
    assert cancel(jc, jid).status_code == 409  # 끝난 작업
    assert cancel(jc, "0" * 32).status_code == 404


def test_cancel_while_finishing_is_409(jc, monkeypatch):
    gate, real = threading.Event(), jobs.scan_files
    monkeypatch.setattr(jobs, "scan_files", lambda out: (gate.wait(10), real(out))[1])
    jid = start_job(jc, steps=0).json()["id"]
    wait_for(lambda: job_of(jc, jid).finishing, what="끝내는 중")
    assert cancel(jc, jid).status_code == 409
    gate.set()
    assert wait_job(jc, jid)["status"] == "done"


def test_cancel_before_spawn_kills_at_once(jc, monkeypatch):
    gate, real = threading.Event(), subprocess.Popen
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda argv, **kw: (gate.wait(10), real(argv, **kw))[1])
    jid = start_job(jc, steps=400, delay=0.05).json()["id"]
    assert cancel(jc, jid).status_code == 202  # 아직 안 뜸
    gate.set()
    t = time.monotonic()
    assert wait_job(jc, jid)["status"] == "cancelled" and time.monotonic() - t < 8


def test_cancel_grace_is_passed_to_kill(jc, monkeypatch):
    """cancel(job, grace): 기다림 없는 취소(합성 미리보기 바꿔 띄우기)는 0, 주지 않으면 config stop_grace_s"""
    seen, real = [], jobs.kill_proc
    monkeypatch.setattr(jobs, "kill_proc", lambda proc, grace, group=False: (seen.append(grace), real(proc, grace, group))[1])
    for grace, want in ((0, 0), (None, 1.0)):
        jid = start_job(jc, steps=400, delay=0.05).json()["id"]
        wait_for(lambda: job_of(jc, jid).proc is not None, what="도구 실행")
        assert jc.app.state.jobs.cancel(job_of(jc, jid), grace=grace) is None
        assert wait_job(jc, jid)["status"] == "cancelled"
        assert seen.pop() == want and not seen


def test_cancel_grace_before_spawn(jc, monkeypatch):
    gate, real, seen, kill = threading.Event(), subprocess.Popen, [], jobs.kill_proc
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda argv, **kw: (gate.wait(10), real(argv, **kw))[1])
    monkeypatch.setattr(jobs, "kill_proc", lambda proc, grace, group=False: (seen.append(grace), kill(proc, grace, group))[1])
    jid = start_job(jc, steps=400, delay=0.05).json()["id"]
    assert jc.app.state.jobs.cancel(job_of(jc, jid), grace=0) is None  # 아직 안 뜸: 뜨자마자 같은 기다림으로 끈다
    gate.set()
    assert wait_job(jc, jid)["status"] == "cancelled" and seen == [0]


def test_forget_removes_only_finished_jobs(jc, env):
    runner = jc.app.state.jobs
    done = start_job(jc, steps=0).json()["id"]
    wait_job(jc, done)
    live = start_job(jc, steps=400, delay=0.05).json()["id"]
    job = job_of(jc, live)
    assert runner.forget(job) is False and job_dir(env, live).is_dir() and live in runner.jobs  # 도는 작업은 지우지 않는다
    old = job_of(jc, done)
    assert runner.forget(old) is True and not job_dir(env, done).exists() and done not in runner.jobs
    assert runner.forget(old) is False  # 이미 지움
    assert [j["id"] for j in jc.get("/api/jobs").json()["jobs"]] == [live]
    assert jc.get(f"/api/jobs/{done}").status_code == 404
    cancel(jc, live)
    wait_job(jc, live)
    with app_client(env) as c2:  # 다시 떠도 지운 작업은 돌아오지 않는다
        assert set(c2.app.state.jobs.jobs) == {live}


@LINUX
def test_cancel_kills_whole_group(jc):
    mark = os.getpid() * 100 + 1
    jid = start_job(jc, steps=400, delay=0.05, child=mark).json()["id"]
    wait_for(lambda: child_alive(mark), what="손자")
    cancel(jc, jid)
    assert wait_job(jc, jid)["status"] == "cancelled"
    wait_for(lambda: not child_alive(mark), 5, "손자 끝")


@LINUX
def test_stubborn_tool_reaches_sigkill(env, tools):
    edit_config(env, stop_grace_s=0.5)
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, steps=400, delay=0.05, stubborn=True).json()["id"]
        wait_for(lambda: job_of(c, jid).proc is not None, what="도구 실행")
        time.sleep(0.3)  # 신호 무시를 걸 시간
        t = time.monotonic()
        cancel(c, jid)
        assert wait_job(c, jid)["status"] == "cancelled" and time.monotonic() - t < 5


# 재시작 ----------------------------------------------------------------------
def test_restart_marks_interrupted(env, tools):
    folder = old_job(env, "a" * 32)
    (folder / "out" / "part.txt").write_text("반", encoding="utf-8")
    (job_dir(env, "b" * 32)).mkdir()
    (job_dir(env, "b" * 32) / "meta.json").write_text("{깨짐", encoding="utf-8")
    job_dir(env, "c" * 32).mkdir()  # meta.json이 없는 폴더(만들다 실패)는 무시
    (env.var / "uploads").mkdir()
    (env.var / "uploads" / ".x.part").write_bytes(b"half")
    (env.var / "design" / "backgrounds").mkdir(parents=True)
    (env.var / "design" / "backgrounds" / ".y.part").write_bytes(b"half")  # 배경 저장소의 올리다 남은 것도(조각 34)
    with app_client(env) as c:
        login(c, env)
        data = c.get("/api/jobs").json()
        assert data["broken"] == ["b" * 32] and data["running"] == {"gpu": None, "threads": 0, "cpu_slots": 8}
        [one] = data["jobs"]
        assert (one["id"], one["status"], one["pid"]) == ("a" * 32, "interrupted", None)
        evs = job_events(c, "a" * 32)
        assert [e["data"] for e in evs[-2:]] == [{"files": [{"path": "part.txt", "size": 3}], "files_more": False,
                                                  "result": None}, {"state": "interrupted", "killed_pid": None}]
        assert read(folder / "meta.json")["status"] == "interrupted"
        res = read(folder / "result.json")
        assert res["state"] == "interrupted" and res["files"] == [{"path": "part.txt", "size": 3}]
        assert not (env.var / "uploads" / ".x.part").exists() and not (env.var / "design" / "backgrounds" / ".y.part").exists()


def test_restart_survives_bad_out_entry(env, tools, gone_entry):
    """재시작 정리의 out/ 훑기에서 stat이 실패해도 뜨고, 그 파일만 빼고 중단됨으로 남긴다"""
    folder = old_job(env, "a" * 32)
    for name in ("gone.txt", "ok.txt"):
        (folder / "out" / name).write_text("x", encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/jobs").json()["jobs"][0]["status"] == "interrupted"
    res = read(folder / "result.json")
    assert res["files"] == [{"path": "ok.txt", "size": 1}] and res["files_more"] is True


def test_restart_survives_unwritable_record(env, tools):
    """남은 작업 하나의 기록을 쓰지 못해도(디스크 가득 · 권한) 상황판은 뜨고 그 작업은 중단됨으로 보인다"""
    folder = old_job(env, "a" * 32)
    for name in ("meta.json.tmp", "result.json.tmp"):
        (folder / name).mkdir()  # 이 자리에 쓰면 OSError
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/jobs").json()["jobs"][0]["status"] == "interrupted"


@LINUX
def test_restart_kills_only_own_leftover_group(env, tools):
    mark = os.getpid() * 100 + 5
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    spawn = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)', "
             "'agentdash-child-' + sys.argv[1]]); time.sleep(30)")  # 표시는 인자로: 대표의 명령줄에 안 보이게
    own = subprocess.Popen([sys.executable, "-c", spawn, str(mark)], start_new_session=True)  # 손자를 둔 묶음 대표
    other = subprocess.Popen(sleeper, start_new_session=True)
    try:
        wait_for(lambda: child_alive(mark), what="손자")
        for name, proc, cmd in (("a" * 32, own, None), ("b" * 32, other, "다른 명령줄")):
            start, real_cmd = proc_identity(proc.pid)
            old_job(env, name, pid=proc.pid, pid_start=start, pid_cmd=cmd or real_cmd)
        with app_client(env):
            pass
        assert own.wait(5) is not None and other.poll() is None
        wait_for(lambda: not child_alive(mark), 5, "손자 끝")  # 대표만이 아니라 묶음째
    finally:
        with contextlib.suppress(OSError):
            os.killpg(own.pid, signal.SIGKILL)
        own.kill()
        other.kill()


# GPU(가짜 nvidia-smi) --------------------------------------------------------------
GPU_CASES = [
    ({"gpu_uuid": None}, {}, 503, "gpu_uuid 설정 필요"),
    ({}, {"gpus": [[0, "GPU-11111111-2222-3333-4444-555555555555", 5, 100]]}, 503, "GPU 번호가 바뀌었습니다"),
    ({}, {"apps": [[FAKE_UUID, 123, 100]]}, 409, "다른 프로세스에서 GPU 0 사용 중"),
    ({}, {"gpus": [[0, FAKE_UUID, 2000, 32768]]}, 409, "GPU 0 메모리 사용 중"),
    ({}, {"mode": "fail"}, 503, "GPU 상태를 읽지 못함"),
    ({}, {"mode": "garbage"}, 503, "GPU 상태를 읽지 못함"),
    ({}, {"mode": "noproc_text"}, 503, "GPU 상태를 읽지 못함"),
    ({}, {"mode": "hang", "hang_s": 30}, 503, "GPU 상태를 읽지 못함"),
    ({}, {"mode": "na", "apps": [[FAKE_UUID, 123, 0]]}, 409, "다른 프로세스에서 GPU 0 사용 중"),
]


@pytest.mark.parametrize("config, state, code, words", GPU_CASES)
def test_gpu_prestart_checks(env, tools, monkeypatch, config, state, code, words):
    monkeypatch.setattr(jobs, "GPU_QUERY_S", 1)
    edit_config(env, **config)
    set_gpu(env, **state)
    with app_client(env) as c:
        login(c, env)
        t = time.monotonic()
        r = start_job(c, "fake_gpu")
        assert r.status_code == code and words in r.json()["detail"], r.text
        assert time.monotonic() - t < 5  # 멈춘 nvidia-smi도 시간 제한 안에 돌아온다
        assert c.app.state.jobs.jobs == {}


def test_gpu_idle_memory_knob(env, tools):
    edit_config(env, gpu_idle_mib=4096)
    set_gpu(env, gpus=[[0, FAKE_UUID, 2000, 32768]])
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, "fake_gpu", steps=0, gpu=1).json()["id"]
        assert wait_job(c, jid)["status"] == "done"


def test_second_gpu_job_is_409_without_query(jc, env, monkeypatch):
    monkeypatch.setattr(jobs, "GPU_POLL_S", 100)  # 감시는 띄운 직후 한 번만
    r = start_job(jc, "fake_gpu", steps=400, delay=0.05, gpu=1)
    assert r.status_code == 202, r.text  # 통합 때 1번 KeyError(재현 안 됨): 다시 나면 거절 이유가 남게
    first = r.json()["id"]
    wait_for(lambda: gpu_calls(env) >= 4, what="시작 전 확인 2 + 감시 2")
    n = gpu_calls(env)
    r = start_job(jc, "fake_gpu")
    assert r.status_code == 409 and r.json()["detail"] == "GPU 작업이 이미 도는 중입니다" and gpu_calls(env) == n
    cpu = start_job(jc, steps=0)
    assert cpu.status_code == 202
    wait_job(jc, cpu.json()["id"])
    cancel(jc, first)
    wait_job(jc, first)


def test_watch_normal_attach_runs_to_done(jc):
    jid = start_job(jc, "fake_gpu", steps=10, delay=0.1, gpu=1).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"


@pytest.mark.parametrize("gpu, after, reason", [
    (2, None, "GPU 0이 아닌 GPU에 붙음"),
    (0, None, "GPU 0에 붙지 않음"),
    (1, "ghost", YIELD),
    (1, "fail", "GPU 상태를 읽지 못해 비켰습니다"),
])
def test_watch_kills(jc, env, monkeypatch, gpu, after, reason):
    monkeypatch.setattr(jobs, "GPU_ATTACH_S", 1)
    jid = start_job(jc, "fake_gpu", steps=400, delay=0.05, gpu=gpu).json()["id"]
    if after:
        wait_attached(jc, env, jid)
        add_gpu_app(env, GHOST) if after == "ghost" else set_gpu(env, apps=gpu_apps(env), mode="fail")
    m = wait_job(jc, jid, timeout=15)
    assert (m["status"], m["reason"]) == ("failed", reason)
    assert reason in [d["text"] for d in kinds(job_events(jc, jid), "error")]


def test_unknown_pid_needs_two_sightings():
    leader, gpus = os.getpid(), [(0, FAKE_UUID, 5, 100)]
    ghost = {"gpus": gpus, "apps": [(FAKE_UUID, GHOST, 10)]}
    reason, ours, seen = jobs.gpu_verdict(ghost, leader, FAKE_UUID, set())
    assert (reason, ours, seen) == (None, False, {GHOST})  # 한 번은 그대로(막 끝난 우리 프로세스일 수 있음)
    assert jobs.gpu_verdict({"gpus": gpus, "apps": []}, leader, FAKE_UUID, seen)[0] is None
    assert jobs.gpu_verdict(ghost, leader, FAKE_UUID, seen)[0] == YIELD  # 두 번 연달아
    assert jobs.gpu_verdict({"gpus": gpus, "apps": [(FAKE_UUID, leader, None)]}, leader, FAKE_UUID, set())[:2] == (
        None, True)


def test_visible_foreign_pid_yields_at_once(monkeypatch):
    """찾을 수 있는 남의 PID(다른 묶음)는 한 번만 보여도 비킨다. PC에는 getpgid가 없어 가짜로 끼운다"""
    leader, other = 1000, 2000
    monkeypatch.setattr(jobs.os, "getpgid", lambda pid: {other: 3000}[pid], raising=False)
    st = {"gpus": [(0, FAKE_UUID, 5, 100)], "apps": [(FAKE_UUID, other, 10)]}
    assert jobs.gpu_verdict(st, leader, FAKE_UUID, set()) == (YIELD, False, set())


def test_watch_does_nothing_while_finishing(jc, monkeypatch):
    gate, real = threading.Event(), jobs.scan_files
    monkeypatch.setattr(jobs, "scan_files", lambda out: (gate.wait(10), real(out))[1])
    jid = start_job(jc, "fake_gpu", steps=1, gpu=1).json()["id"]
    job = job_of(jc, jid)
    wait_for(lambda: job.finishing, what="끝내는 중")
    assert jc.app.state.jobs.evict(job, YIELD) is False
    gate.set()
    m = wait_job(jc, jid)
    assert (m["status"], m["reason"]) == ("done", None)  # 끝 상태는 도구의 것


def test_watch_does_nothing_after_exit_before_reap(jc, monkeypatch):
    """도구가 끝났는데(stdout 끝) 실행 스레드가 아직 거두지 않은 사이에도 감시는 아무것도 하지 않는다"""
    got, real = [], jobs.Jobs._read

    def read_then_evict(self, job, proc):  # 실행 스레드의 stdout 끝 -> wait() 사이에 감시가 끄려 한다
        real(self, job, proc)
        time.sleep(0.5)  # 대표가 끝날 시간(거두지 않는다)
        got.append(self.evict(job, YIELD))

    monkeypatch.setattr(jobs.Jobs, "_read", read_then_evict)
    jid = start_job(jc, steps=1).json()["id"]
    m = wait_job(jc, jid)
    assert got == [False] and (m["status"], m["rc"], m["reason"]) == ("done", 0, None)


@LINUX
def test_evict_is_immediate_sigkill(env, tools):
    edit_config(env, stop_grace_s=30)
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, "fake_gpu", steps=600, delay=0.05, gpu=1, stubborn=True).json()["id"]
        wait_attached(c, env, jid)
        t = time.monotonic()
        add_gpu_app(env, GHOST)
        m = wait_job(c, jid, timeout=15)
        assert (m["status"], m["reason"]) == ("failed", YIELD) and time.monotonic() - t < 5  # 단계 올리기를 안 씀


@LINUX
def test_grandchild_on_gpu_is_ours_by_group(jc, env, monkeypatch):
    monkeypatch.setattr(jobs, "GPU_ATTACH_S", 1)
    jid = start_job(jc, "fake_gpu", steps=20, delay=0.1, child=os.getpid() * 100 + 2, gpu=3).json()["id"]
    try:
        assert wait_job(jc, jid)["status"] == "done"  # 손자의 묶음 번호가 대표 PID라 붙은 것으로 본다
    finally:
        for _, pid, _ in gpu_apps(env):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


# CPU 자리 · 기록 실패 --------------------------------------------------------------
def test_cpu_slots_counted_by_state(jc):
    a, b = (start_job(jc, "fake4", steps=400, delay=0.05).json()["id"] for _ in range(2))
    r = start_job(jc, steps=0)
    assert r.status_code == 429 and "CPU" in r.json()["detail"]
    cancel(jc, a)
    wait_job(jc, a)
    ok = start_job(jc, steps=0)
    assert ok.status_code == 202
    wait_job(jc, ok.json()["id"])
    cancel(jc, b)
    wait_job(jc, b)


def test_failed_starts_do_not_leak_slots(jc, env, monkeypatch):
    def boom(self, **fields):
        raise OSError("디스크가 가득 참")

    with monkeypatch.context() as m:
        m.setattr(jobs.Job, "set", boom)
        for tool in ("fake", "fake4", "fake_gpu"):
            r = start_job(jc, tool)
            assert r.status_code == 500 and r.json()["detail"] == "작업 폴더 · 파일을 쓰지 못했습니다"
    assert jc.get("/api/jobs").json()["running"] == {"gpu": None, "threads": 0, "cpu_slots": 8}
    assert jc.app.state.jobs.jobs == {} and not list((env.var / "jobs").iterdir())
    ids = [start_job(jc, "fake4", steps=400, delay=0.05) for _ in range(2)]
    assert [r.status_code for r in ids] == [202, 202]  # 자리 8을 다 쓴다
    for r in ids:
        cancel(jc, r.json()["id"])
        wait_job(jc, r.json()["id"])


@pytest.mark.parametrize("where", ["add", "set"])
def test_record_failure_kills_tool(jc, monkeypatch, spawned, where):
    real_add, real_set = jobs.Job.add, jobs.Job.set

    def bad_add(self, kind, data):  # 진행 줄 기록 실패
        if kind == "progress":
            raise OSError("디스크가 가득 참")
        real_add(self, kind, data)

    def bad_set(self, **fields):  # 띄운 직후 meta.json 쓰기 실패: 도구는 30초 동안 아무것도 내지 않는다(끊긴 파이프로 죽지 않음)
        if fields.get("pid") is not None:
            raise OSError("디스크가 가득 참")
        real_set(self, **fields)

    monkeypatch.setattr(jobs.Job, where, bad_add if where == "add" else bad_set)
    t = time.monotonic()
    jid = start_job(jc, steps=400 if where == "add" else 1, delay=0.05 if where == "add" else 30).json()["id"]
    m = wait_job(jc, jid)
    assert m["status"] == "failed" and m["reason"].startswith("기록 실패") and time.monotonic() - t < 8
    [call] = [s for s in spawned if str(HERE / "fake_tool.py") in s["argv"]]
    assert call["proc"].poll() is not None  # 도구가 끝난 뒤에 실패로 남긴다
    assert jc.get("/api/jobs").json()["running"]["threads"] == 0


# 올리기 -----------------------------------------------------------------------
def test_upload_ok(jc, env):
    body = bytes(range(256)) * 10
    r = up(jc, "사진 (1).jpg", body)
    assert r.status_code == 201 and r.json() == {"name": "사진 (1).jpg", "size": 2560}
    assert (env.var / "uploads" / "사진 (1).jpg").read_bytes() == body
    assert {"name": "사진 (1).jpg", "size": 2560} in jc.get("/api/jobs").json()["uploads"]
    assert up(jc, "A.PNG").status_code == 201
    assert up(jc, unicodedata.normalize("NFD", "한글.txt")).json()["name"] == "한글.txt"  # NFC로 저장
    assert (env.var / "uploads" / "한글.txt").exists()
    assert up(jc, "big.txt", b"x" * (2 << 20)).status_code == 201  # 다른 경로의 1MiB 상한을 받지 않는다
    assert not [p for p in (env.var / "uploads").iterdir() if p.name.startswith(".")]  # 임시 파일 없음


@LINUX
def test_upload_mode_600(jc, env):
    up(jc, "a.txt")
    assert (env.var / "uploads" / "a.txt").stat().st_mode & 0o777 == 0o600


BAD_NAMES = ["../a.png", "a/b.png", "a\\b.png", ".a.png", "-a.png", "a.exe", "noext", "a.png.", "a.png ", "a.png\n",
             "a\x00.png", "a‮gnp.txt", "a.cſv", "a.txtK", "a" * 252 + ".png", ""]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_upload_bad_names(jc, env, name):
    assert up(jc, name).status_code == 400
    assert not list((env.var / "uploads").iterdir())


def bg(c, name: str, body: bytes = b"\x89PNG\r\n\x1a\n" + b"x" * 20):
    return c.post("/api/backgrounds", params={"name": name}, content=body,
                  headers={**ORIGIN, "content-type": "application/octet-stream"})


def test_background_store(jc, env):
    """조각 34 배경 저장소: var/design/backgrounds/에 '파일' · '폴더/파일'(한 단계)로 올리고 그 자리에서 본다. 올린 파일과 섞지 않는다"""
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    root = env.var / "design" / "backgrounds"
    assert bg(jc, "집 앞/a.png", png).status_code == 201 and bg(jc, "b.png", png).json() == {"name": "b.png", "size": len(png)}
    assert (root / "집 앞" / "a.png").read_bytes() == png and (root / "b.png").read_bytes() == png
    assert bg(jc, unicodedata.normalize("NFD", "한글/c.png")).json()["name"] == "한글/c.png"  # NFC로 저장
    assert bg(jc, "집 앞/a.png", b"other").status_code == 409 and (root / "집 앞" / "a.png").read_bytes() == png
    for name in ("a/b/c.png", "../a.png", "a/../b.png", "/a.png", "a//b.png", ".a/b.png", "a/.b.png", "a.txt", "a/b.txt",
                 "a\\b.png", "a/", ""):
        assert bg(jc, name).status_code == 400, name
    assert not list(root.rglob(".*"))  # 임시 파일 없음
    r = jc.get("/api/backgrounds/집 앞/a.png")
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, png, "image/png")
    assert "attachment" not in r.headers.get("content-disposition", "")
    assert up(jc, "u.png", png).status_code == 201 and bg(jc, "x.png", b"not png").status_code == 201
    for name in ("u.png", "x.png", "없음.png", "집 앞", "a.txt"):  # 올린 파일 · 첫 바이트가 그림이 아님 · 폴더
        assert jc.get(f"/api/backgrounds/{name}").status_code == 404, name
    if os.name == "posix":  # 링크 파일 · 링크 폴더는 보지도 쓰지도 않는다
        (env.var / "secret").mkdir()
        (env.var / "secret" / "s.png").write_bytes(png)
        os.symlink(env.var / "secret" / "s.png", root / "s.png")
        os.symlink(env.var / "secret", root / "ln")
        for name in ("s.png", "ln/s.png"):
            assert jc.get(f"/api/backgrounds/{name}").status_code == 404, name
        assert bg(jc, "ln/new.png").status_code == 400 and not (env.var / "secret" / "new.png").exists()
    for i, name in enumerate(("집 앞/a.png", "b.png", "한글/c.png", "x.png")):  # 최근 순(같은 시각에 올라가 순서가 갈리지 않게 시각을 정함)
        os.utime(root / name, (1000 + i, 1000 + i))
    assert [u["name"] for u in jc.app.state.jobs.backgrounds_list()] == ["x.png", "한글/c.png", "b.png", "집 앞/a.png"]


@LINUX
def test_background_modes(jc, env):
    assert bg(jc, "f/a.png").status_code == 201
    root = env.var / "design" / "backgrounds"
    assert [p.stat().st_mode & 0o777 for p in (env.var / "design", root, root / "f", root / "f" / "a.png")] == [0o700] * 3 + [0o600]


def test_bg_field(tmp_path):
    """칸 종류 bg(조각 34): 배경 저장소 기준 이름 -> 절대 경로. 올린 파일의 같은 이름 · 폴더 · 없는 파일은 400"""
    var = tmp_path / "var"
    (var / "uploads").mkdir(parents=True)
    (var / "uploads" / "u.png").write_bytes(b"x")
    (var / "design" / "backgrounds" / "f").mkdir(parents=True)
    (var / "design" / "backgrounds" / "f" / "a.png").write_bytes(b"x")
    tool = {"fields": {"b": {"type": "bg", "label": "배경"}}}
    assert jobs.check_fields(tool, {"b": "f/a.png"}, var / "uploads") == {"b": str(var / "design" / "backgrounds" / "f" / "a.png")}
    for v in ("u.png", "f", "f/b.png", "../uploads/u.png", None, 1):
        assert jobs.check_fields(tool, {"b": v}, var / "uploads") == (400, "칸 값이 맞지 않습니다: 배경"), v


def test_upload_same_name_is_409(jc, env):
    assert up(jc, "a.txt", b"first").status_code == 201
    assert up(jc, "a.txt", b"second").status_code == 409
    assert (env.var / "uploads" / "a.txt").read_bytes() == b"first"  # 덮어쓰지 않음
    assert [p.name for p in (env.var / "uploads").iterdir()] == ["a.txt"]


def test_upload_limits_and_guard(jc, env, monkeypatch):
    monkeypatch.setattr(jobs, "UPLOAD_MAX", 10)
    r = up(jc, "a.txt", b"x" * 11)
    assert r.status_code == 413 and r.json()["detail"] == "요청 본문이 너무 큽니다"  # 본문을 읽기 전에(Guard)
    assert up(jc, "a.txt", b"x" * 10).status_code == 201
    assert jc.post("/api/uploads", params={"name": "b.txt"}, content=b"x").status_code == 403  # Origin 없음
    jc.cookies.clear()
    assert up(jc, "b.txt").status_code == 401


def test_upload_handler_counts_bytes(jc, env, monkeypatch):
    monkeypatch.setattr(jobs, "UPLOAD_MAX", 10)

    async def chunks():
        yield b"x" * 6
        yield b"x" * 6

    assert asyncio.run(jc.app.state.jobs.upload("a.txt", chunks()))[0] == 413
    assert not list((env.var / "uploads").iterdir())


def test_upload_write_failure_is_500(jc, env, monkeypatch):
    real = os.fdopen

    class Full:  # 디스크가 가득 찬 파일
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, data):
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(jobs.os, "fdopen", lambda fd, *a, **k: Full(real(fd, *a, **k)))
    r = up(jc, "a.txt")
    assert r.status_code == 500 and not list((env.var / "uploads").iterdir())


# 받기 ------------------------------------------------------------------------
@pytest.fixture
def done_job(jc):
    jid = start_job(jc, steps=0, files=True).json()["id"]
    assert wait_job(jc, jid)["status"] == "done"
    return jid


def test_download_headers(jc, done_job):
    r = jc.get(f"/api/jobs/{done_job}/files/한글 이름.txt")
    assert r.status_code == 200 and r.content == "가".encode()
    assert r.headers["content-disposition"] == "attachment; filename*=utf-8''%ED%95%9C%EA%B8%80%20%EC%9D%B4%EB%A6%84.txt"
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert jc.get(f"/api/jobs/{done_job}/files/a.txt").headers["content-disposition"] == 'attachment; filename="a.txt"'
    assert jc.get(f"/api/jobs/{done_job}/files/d/x.txt").content == b"x"  # 하위 폴더


def test_download_running_is_409(jc, env):
    jid = start_job(jc, steps=400, delay=0.05, files=True).json()["id"]
    wait_for(lambda: (job_dir(env, jid) / "out" / "a.txt").exists(), what="결과 파일")
    assert jc.get(f"/api/jobs/{jid}/files/a.txt").status_code == 409
    cancel(jc, jid)
    wait_job(jc, jid)


@pytest.mark.parametrize("tail", ["%2e%2e/job.json", "%2e%2e", "..%2Fjob.json", "%2Fetc%2Fpasswd", "/etc/passwd",
                                  "d%5Cx.txt", "a.txt%00", "d//x.txt", "d/", "", "d", "nope.txt", "d/%2e%2e/a.txt"])
def test_download_404(jc, done_job, tail):
    assert jc.get(f"/api/jobs/{done_job}/files/{tail}").status_code == 404


def test_download_realpath_check_alone(jc, done_job, monkeypatch):
    monkeypatch.setattr(jobs, "path_parts", lambda rel: rel.split("/"))  # 조각 검사를 비켜도 실제 경로 검사가 막는다
    assert jc.get(f"/api/jobs/{done_job}/files/%2e%2e/job.json").status_code == 404
    assert jc.get(f"/api/jobs/{done_job}/files/d/x.txt").status_code == 200


def test_download_unknown_job_is_404(jc):
    assert jc.get("/api/jobs/" + "0" * 32 + "/files/a.txt").status_code == 404


def test_view_pdf_and_text(jc, env, done_job):
    """조각 39 화면 보기: PDF는 PDF로(우리 화면의 틀에만), 글은 글자로. PDF 아닌 .pdf · 볼 수 없는 이름 · 경로 벗어남은 404"""
    out = job_dir(env, done_job) / "out"
    (out / "deck.pdf").write_bytes(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    (out / "fake.pdf").write_bytes(b"<html><script>")
    (out / "r.json").write_text('{"가": 1}', encoding="utf-8")
    (out / "s.pptx").write_bytes(b"PK\x03\x04")
    r = jc.get(f"/api/jobs/{done_job}/view/deck.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF-")
    assert "content-disposition" not in r.headers and r.headers["x-content-type-options"] == "nosniff"  # 받기 아닌 보기
    csp = r.headers["content-security-policy"]
    assert "frame-ancestors 'self'" in csp and "frame-ancestors 'none'" not in csp and "default-src 'self'" in csp
    t = jc.get(f"/api/jobs/{done_job}/view/r.json")
    assert t.status_code == 200 and t.headers["content-type"] == "text/plain; charset=utf-8" and t.json() == {"가": 1}
    assert "frame-ancestors 'none'" in t.headers["content-security-policy"]  # 틀 허용은 PDF만
    assert jc.get(f"/api/jobs/{done_job}/view/d/x.txt").content == b"x"  # 하위 폴더
    for tail in ("fake.pdf", "s.pptx", "%2e%2e/job.json", "nope.txt", "d"):
        assert jc.get(f"/api/jobs/{done_job}/view/{tail}").status_code == 404, tail


def test_path_parts_check():
    for bad in ("..", ".", "a/../b", "/a", "a//b", "a/", "a\\b", "a\x00b", "a\x1fb", "a\x7f", "a\x85", "\ud800",
                "r‮txt.exe", "a​b", "a؜b"):  # 방향 바꾸기 · 너비 없는 글자(Cf)
        assert jobs.path_parts(bad) is None, repr(bad)
    assert jobs.path_parts("d/한글 x.txt") == ["d", "한글 x.txt"]


@LINUX
def test_download_links(jc, done_job):
    for tail in ("out_link", "dlink/job.json"):  # 밖을 가리키는 파일 · 중간 폴더 링크
        assert jc.get(f"/api/jobs/{done_job}/files/{tail}").status_code == 404
    r = jc.get(f"/api/jobs/{done_job}/files/in_link")  # 안을 가리키는 링크는 받는다
    assert r.status_code == 200 and r.content == "에이".encode()


# 등록표 · 시험 도구 ---------------------------------------------------------------
def test_registry_shape():
    tools_dir = (HERE.parent.parent / "tools").resolve()
    assert set(jobs.TOOLS) == {"sample_count", "sample_gpu"}
    for name, t in jobs.TOOLS.items():
        assert re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name) and 0 < len(t["label"]) <= 40
        script = Path(t["script"])
        assert script.is_absolute() and script.is_file() and tools_dir in script.resolve().parents
        assert t["runner"] and all(os.path.isabs(x) for x in t["runner"])
        assert type(t["gpu"]) is bool and type(t["threads"]) is int and 1 <= t["threads"] <= 8
        for key, f in t["fields"].items():
            assert re.fullmatch(r"[a-z][a-z0-9_]{0,31}", key) and f["label"]
            assert f["type"] in ("int", "float", "bool", "upload")
            if f["type"] in ("int", "float"):
                assert f["min"] <= f["default"] <= f["max"]
            assert "default" in f or f.get("optional")
    assert jobs.TOOLS["sample_gpu"]["gpu"] and not jobs.TOOLS["sample_count"]["gpu"]


def run_tool(script: str, cfg: dict, folder: Path) -> subprocess.CompletedProcess:
    (folder / "out").mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps(cfg), encoding="utf-8")
    return subprocess.run([sys.executable, script, "--config", str(folder / "job.json"), "--out", str(folder / "out")],
                          capture_output=True, timeout=60)


def test_sample_count_direct(tmp_path):
    script = jobs.TOOLS["sample_count"]["script"]
    (tmp_path / "in.txt").write_bytes(b"12345")
    r = run_tool(script, {"n": 3, "delay": 0, "fail": False, "input": str(tmp_path / "in.txt")}, tmp_path / "ok")
    lines = [json.loads(x) for x in r.stdout.splitlines()]
    assert r.returncode == 0 and [x["progress"] for x in lines[:-1]] == [1 / 3, 2 / 3, 1.0]
    assert lines[-1] == {"result": {"n": 3, "input_bytes": 5}}
    assert (tmp_path / "ok" / "out" / "count.txt").read_text(encoding="utf-8").strip() == "3"
    assert run_tool(script, {"n": 1, "delay": 0, "fail": True}, tmp_path / "fail").returncode == 1
    assert run_tool(script, {"n": "x", "delay": 0}, tmp_path / "bad").returncode == 2


def test_gpu_hold_bad_config(tmp_path):
    assert run_tool(jobs.TOOLS["sample_gpu"]["script"], {"seconds": 0}, tmp_path).returncode == 2  # 드라이버 전에 끝남


@PC
def test_gpu_hold_without_driver(tmp_path):
    r = run_tool(jobs.TOOLS["sample_gpu"]["script"], {"seconds": 1}, tmp_path)
    assert r.returncode == 1 and "libcuda" in r.stdout.decode()


# 조각 6 등록(3D 미리보기 m3d_preview). 실제 도구 실행은 test_m3d.py ---------------------------
LISTED = {"name", "label", "gpu", "threads", "fields"}


def m3d_paths(tmp_path) -> dict:
    """config 두 칸: 없는 파일의 절대 경로(뜰 때는 형만 본다. 실행기가 없어 작업은 '실행하지 못했습니다'로 끝남)"""
    return {"m3d_python": str(tmp_path / "m3d-py-mark" / "python"), "m3d_src": str(tmp_path / "m3d-src-mark")}


@pytest.fixture
def m3c(env, tmp_path):
    """m3d_preview가 등록된 시험 클라이언트(운영 등록표)"""
    edit_config(env, **m3d_paths(tmp_path))
    with app_client(env) as c:
        login(c, env)
        yield c


def m3d_fields(c) -> dict:
    return next(t for t in c.get("/api/jobs").json()["tools"] if t["name"] == "m3d_preview")["fields"]


@pytest.mark.parametrize("python, src", [(False, False), (True, False), (False, True), (True, True)])
def test_m3d_registered_only_with_both_paths(env, tmp_path, python, src):
    paths = m3d_paths(tmp_path)
    if python or src:  # 둘 다 없으면 config에 칸을 적지 않는다(기본값 null을 지킴)
        edit_config(env, m3d_python=paths["m3d_python"] if python else None, m3d_src=paths["m3d_src"] if src else None)
    with app_client(env) as c:
        login(c, env)
        r = c.get("/api/jobs")
        names = [t["name"] for t in r.json()["tools"]]
        assert names == ["sample_count", "sample_gpu"] + ["m3d_preview"] * (python and src) + ["docs_convert", "docs_deck"]  # 조각 11 · 27
        assert all(set(t) == LISTED for t in r.json()["tools"])  # 실행기 · 스크립트 · 고정 칸은 내보내지 않는다
        assert "m3d-py-mark" not in r.text and "m3d-src-mark" not in r.text  # config 경로가 화면에 안 나감
        if not (python and src):
            assert start_job(c, "m3d_preview").json()["detail"] == "등록되지 않은 도구입니다"
    assert set(jobs.TOOLS) == {"sample_count", "sample_gpu"}  # 등록표 사전은 그대로(부를 때마다 새로 합침)


def test_m3d_entry_shape_and_command(m3c, env, tmp_path, spawned):
    fields = m3d_fields(m3c)
    [m3d] = [t for t in m3c.get("/api/jobs").json()["tools"] if t["name"] == "m3d_preview"]
    assert (m3d["label"], m3d["gpu"], m3d["threads"]) == ("3D 미리보기(mann3d)", False, 1)
    limbs = ["arm_l", "arm_r", "elbow_l", "elbow_r", "leg_l", "leg_r", "knee_l", "knee_r"]  # 조각 7(사람 왼 · 오른)
    assert list(fields) == ["preset", "seed", "n", "pitch", "dist", "head", "background", "x", "y", "size", *limbs,
                            "prone"]
    assert fields["preset"]["options"] == ["100", "200a", "200b", "300a", "300b", "300c", "모로a", "모로b", "모로e", "모로d",
                                           "모로c"]  # TGT8 순서
    for key, f in fields.items():
        if f["type"] in ("int", "float"):
            assert f["min"] <= f["default"] <= f["max"] if "default" in f else f["optional"], key
    # 종류 · 범위 · 기본값은 docs/pose3d.md 4.4절 표 그대로(도구는 범위를 다시 보지 않아 등록표가 유일한 관문)
    assert {k: (f["type"], f.get("min"), f.get("max"), f.get("default"), f.get("optional", False))
            for k, f in fields.items()} == {
        "preset": ("choice", None, None, "100", False), "seed": ("int", 0, 2**31 - 1, 1, False),
        "n": ("int", 256, 1024, 512, False), "pitch": ("float", 5, 60, None, True),
        "dist": ("float", 3, 15, None, True), "head": ("float", 92, 268, None, True),
        "background": ("bg", None, None, None, True), "x": ("float", 0, 1, 0.5, False),
        "y": ("float", 0, 1, 0.8, False), "size": ("float", 0.05, 1, 0.3, False),
        "arm_l": ("float", 0, 180, None, True), "arm_r": ("float", 0, 180, None, True),
        "elbow_l": ("float", -150, 150, None, True), "elbow_r": ("float", -150, 150, None, True),
        "leg_l": ("float", -10, 60, None, True), "leg_r": ("float", -10, 60, None, True),
        "knee_l": ("float", -120, 120, None, True), "knee_r": ("float", -120, 120, None, True),
        "prone": ("choice", None, None, "틀대로", False)}
    assert fields["prone"]["options"] == ["틀대로", "등대고", "엎드림"]  # bool이 아니라 choice: 비우면 조각 6 결과 그대로
    jid = start_job(m3c, "m3d_preview").json()["id"]
    assert wait_job(m3c, jid)["reason"].startswith("실행하지 못했습니다")  # 시험 config의 실행기는 없는 파일
    d = job_dir(env, jid)
    [call] = [s for s in spawned if s["argv"][0] == m3d_paths(tmp_path)["m3d_python"]]  # 실행기 = [config 값]
    script = Path(call["argv"][1])
    assert call["argv"][2:] == ["--config", str(d / "job.json"), "--out", str(d / "out")]
    tools_dir = (HERE.parent.parent / "tools").resolve()
    assert script.is_absolute() and script.is_file() and tools_dir in script.resolve().parents
    assert script.name == "render_preview.py"
    compile(script.read_bytes(), str(script), "exec")  # numpy 없이도 문법 오류를 잡는다(불러오지 않음)


@pytest.mark.parametrize("value", ["없는틀", "100 ", 100, None, ["100"]])
def test_m3d_choice_outside_list_is_400(m3c, value):
    r = start_job(m3c, "m3d_preview", preset=value)
    assert r.status_code == 400 and r.json()["detail"] == "칸 값이 맞지 않습니다: 자세 틀"  # 받은 값은 되돌리지 않음
    assert m3c.app.state.jobs.jobs == {}


def test_m3d_choice_in_list_passes(m3c, env):
    r = start_job(m3c, "m3d_preview", preset="모로a")
    assert r.status_code == 202, r.text
    wait_job(m3c, r.json()["id"])
    assert read(job_dir(env, r.json()["id"]) / "job.json")["preset"] == "모로a"


def test_m3d_fixed_src_and_omitted_fields(m3c, env, tmp_path):
    r = start_job(m3c, "m3d_preview", m3d_src=str(tmp_path / "other"))  # 요청으로 다른 파이썬 파일을 실행시키지 못함
    assert r.status_code == 400 and r.json()["detail"] == "모르는 칸이 있습니다"
    jid = start_job(m3c, "m3d_preview", preset="100").json()["id"]
    wait_job(m3c, jid)
    sent = read(job_dir(env, jid) / "job.json")
    assert {k: sent[k] for k in ("pitch", "dist", "head", "background")} == dict.fromkeys(("pitch", "dist", "head",
                                                                                           "background"))  # 생략 칸 = null
    assert sent["arm_l"] is None and sent["knee_r"] is None and sent["prone"] == "틀대로"  # 조각 7 칸도 비움 = 틀 해석
    # 칸 검사를 지난 값(빠진 칸은 기본값) + 고정 칸(config 값)
    defaults = {k: f.get("default") for k, f in m3d_fields(m3c).items()}
    assert sent == defaults | {"m3d_src": m3d_paths(tmp_path)["m3d_src"]}


# 리눅스 · bwrap에서만 -------------------------------------------------------------
@pytest.fixture
def bc(env, tools):
    """bwrap을 켠 시험 클라이언트"""
    edit_config(env, bwrap="bwrap")
    with app_client(env) as c:
        login(c, env)
        yield c


@BWRAP
def test_bwrap_blocks_writes_outside(bc, env):
    jid = start_job(bc, steps=0, escape=True).json()["id"]
    assert wait_job(bc, jid)["status"] == "done"
    res = read(job_dir(env, jid) / "result.json")["result"]
    tag, got = res["tag"], res["escape"]
    try:
        assert {k for k, v in got.items() if v == "ok"} == {"out", "tmpdir", "shm"}  # 작업 폴더 · var · /tmp · 홈 · /run/user 막힘
        assert not (Path("/dev/shm") / tag).exists()  # /dev/shm은 작업 전용
        assert read(job_dir(env, jid) / "meta.json")["sandbox"] == "on"
    finally:
        for folder in (job_dir(env, jid), env.var, env.var.parent, Path("/tmp"), Path.home(), Path("/dev/shm"),
                       Path(f"/run/user/{os.getuid()}")):
            with contextlib.suppress(OSError):
                (folder / tag).unlink()


@BWRAP
def test_bwrap_job_runs_outside_the_dashboard_group(bc, env):
    """조각 25: 작업은 상황판과 다른 묶음(scope)에서 돌고, 적어 둔 명령줄은 systemd-run이 아니라 bwrap(재시작 정리가 알아본다)"""
    if not jobs.scope():
        pytest.skip("systemd-run 또는 사용자 버스 없음")
    jid = start_job(bc, steps=400, delay=0.05).json()["id"]
    meta = lambda: read(job_dir(env, jid) / "meta.json")  # noqa: E731
    wait_for(lambda: meta()["pid"], what="작업 시작")
    m = meta()
    group = Path(f"/proc/{m['pid']}/cgroup").read_text().strip()
    assert group.endswith(".scope") and group != Path("/proc/self/cgroup").read_text().strip()
    assert m["pid_cmd"].split("\0")[0] == shutil.which("bwrap")
    cancel(bc, jid)
    assert wait_job(bc, jid)["status"] == "cancelled"


@BWRAP
def test_bwrap_cwd_and_niceness(bc, env):
    jid = start_job(bc, steps=0, dump=True).json()["id"]
    wait_job(bc, jid)
    dump = read(job_dir(env, jid) / "out" / "dump.json")
    assert dump["nice"] == 10 and os.path.samefile(dump["cwd"], job_dir(env, jid) / "out")


@BWRAP
@pytest.mark.parametrize("rc", [1, 2, 7])
def test_bwrap_passes_exit_code(bc, rc):
    jid = start_job(bc, steps=0, rc=rc).json()["id"]
    assert wait_job(bc, jid)["rc"] == rc


@BWRAP
def test_bwrap_pid_namespace_ends_leftovers(bc):
    a, b = os.getpid() * 100 + 3, os.getpid() * 100 + 4
    jid = start_job(bc, steps=400, delay=0.05, child=a).json()["id"]
    wait_for(lambda: child_alive(a), what="손자")
    cancel(bc, jid)
    wait_job(bc, jid)
    wait_for(lambda: not child_alive(a), 5, "취소 뒤 손자 끝")
    jid = start_job(bc, steps=0, child=b, leave=True).json()["id"]
    assert wait_job(bc, jid)["status"] == "done"
    wait_for(lambda: not child_alive(b), 5, "본체가 끝난 뒤 손자 끝")


@BWRAP
def test_bwrap_job_outlives_starting_thread(bc):
    got = []
    t = threading.Thread(target=lambda: got.append(bc.app.state.jobs.start("fake", {"steps": 20, "delay": 0.1})))
    t.start()
    t.join()
    assert wait_job(bc, got[0], timeout=30)["status"] == "done"  # 띄운 요청 스레드가 끝나도 작업은 끝까지
