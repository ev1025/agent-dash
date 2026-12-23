import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from main import create_app
from fake_nvidia_smi import FAKE_UUID

HERE = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8000"
ORIGIN = {"Origin": BASE}


@pytest.fixture
def env(tmp_path):
    """임시 var · 작업 폴더 · 가짜 claude 설정. 리눅스에서 훅 소켓 경로가 100바이트를 넘으면 var를 /tmp의 짧은 폴더에.
    작업은 격리 끔 · 가짜 nvidia-smi(상태 파일은 var 옆 gpu.json: fake_tool.py도 거기에 적는다)"""
    var, short = tmp_path / "var", None
    if os.name != "nt" and len(str(var / "run" / "hook.sock").encode()) > 100:
        short = Path(tempfile.mkdtemp(prefix="ad-", dir="/tmp"))
        var = short / "var"
    var.mkdir()
    gpu = var.parent / "gpu.json"
    ctl = tmp_path / "ctl.json"
    ctl.write_text("{}", encoding="utf-8")
    cfg = {
        "claude_cmd": [sys.executable, str(HERE / "fake_claude.py"), "--ctl", str(ctl)],
        "agy_cmd": [sys.executable, str(HERE / "fake_agy.py"), "--ctl", str(ctl)],
        "agy_enabled": True,  # 조각 48: 실 설정은 기본 끔(GPU 서버 실측 전), 시험은 조각 19 agy 시험이 그대로 돌게 켬
        "work_dirs": [str(tmp_path / "work")],
        "allowed_hosts": ["127.0.0.1:8000"],
        "background_after_s": 0.5,
        "stop_grace_s": 1.0,
        "auth_cache_s": 0,
        "bwrap": None,
        "nvidia_smi": [sys.executable, str(HERE / "fake_nvidia_smi.py"), "--state", str(gpu)],
        "gpu_uuid": FAKE_UUID,
    }
    (var / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    yield SimpleNamespace(var=var, work=tmp_path / "work", ctl=ctl, calls_file=tmp_path / "calls.jsonl", gpu=gpu)
    if short:
        shutil.rmtree(short, ignore_errors=True)


@pytest.fixture
def client(env):
    with TestClient(create_app(env.var), base_url=BASE) as c:
        yield c


def app_client(env) -> TestClient:
    """config를 고친 뒤 · 다시 띄울 때(with로 쓴다)"""
    return TestClient(create_app(env.var), base_url=BASE)


def edit_config(env, **kw) -> None:
    path = env.var / "config.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | kw), encoding="utf-8")


def set_ctl(env, **kw) -> None:
    env.ctl.write_text(json.dumps(kw), encoding="utf-8")


def token_of(env) -> str:
    return (env.var / "token").read_text(encoding="utf-8").strip()


def login(c, env) -> None:
    r = c.post("/enter", json={"token": token_of(env)}, headers=ORIGIN)
    assert r.status_code == 200, r.text


def make_session(c, **kw) -> str:
    r = c.post("/api/sessions", json=kw, headers=ORIGIN)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def settings(c, sid: str, **kw):
    return c.post(f"/api/sessions/{sid}", json=kw, headers=ORIGIN)


def send(c, sid: str, text: str = "안녕?"):
    return c.post(f"/api/sessions/{sid}/messages", json={"text": text}, headers=ORIGIN)


def stop(c, sid: str):
    return c.post(f"/api/sessions/{sid}/stop", headers=ORIGIN)


def sess(c, sid: str):
    return c.app.state.store.sessions[sid]


def wait_for(cond, timeout: float = 20, what: str = "조건") -> None:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError(f"{what}이 오지 않음")


def wait_idle(c, sid: str, timeout: float = 20) -> None:
    wait_for(lambda: sess(c, sid).meta["status"] == "idle", timeout, "턴 끝")


def sse(text: str) -> list[dict]:
    """SSE 본문 -> [{"event", "id", "data"}]. 이름 없는 이벤트는 "message", data는 JSON으로 푼 값"""
    out = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        ev = {"event": "message", "id": None, "data": None}
        for line in block.split("\n"):
            name, _, value = line.partition(": ")
            if name == "event":
                ev["event"] = value
            elif name == "id":
                ev["id"] = value
            elif name == "data":
                ev["data"] = json.loads(value)
        out.append(ev)
    return out


def stream(c, sid: str, query: str = "turns=0", headers: dict | None = None) -> list[dict]:
    r = c.get(f"/api/sessions/{sid}/events?{query}&follow=0", headers=headers)
    assert r.status_code == 200, r.text
    return sse(r.text)


def views(c, sid: str) -> list[dict]:
    """진행 흐름으로 받은 화면 모양을 차례대로(기록 전부)"""
    return [v for e in stream(c, sid) if e["event"] == "message" for v in e["data"]["v"]]


def texts(c, sid: str, k: str) -> list[str]:
    return [v["text"] for v in views(c, sid) if v["k"] == k]


def turn_states(c, sid: str) -> list[str]:
    return [v["state"] for v in views(c, sid) if v["k"] == "turn"]


def calls(env) -> list[dict]:
    if not env.calls_file.exists():
        return []
    return [json.loads(line) for line in env.calls_file.read_text(encoding="utf-8").splitlines() if line]


def hook_rows(env) -> list[dict]:
    """훅 기록(var/dash.sqlite의 hook_events)을 차례대로"""
    with closing(sqlite3.connect(env.var / "dash.sqlite")) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute("SELECT * FROM hook_events ORDER BY id")]


# 작업(조각 5) ---------------------------------------------------------------
def fake_tool(threads: int = 1, gpu: bool = False) -> dict:
    """가짜 도구(fake_tool.py)의 등록표 한 줄. 칸은 가짜 도구의 동작 칸 모두"""
    def num(kind, lo, hi, default):
        return {"type": kind, "label": "수", "min": lo, "max": hi, "default": default}

    fields = {"steps": num("int", 0, 100_000, 3), "delay": num("float", 0, 60, 0), "rc": num("int", 0, 255, 0),
              "result": num("int", 0, 3, 1), "flood": num("int", 0, 100_000, 0), "child": num("int", 0, 10**9, 0),
              "gpu": num("int", 0, 3, 0), "stderr": num("int", 0, 1_000_000, 0)}
    for k in ("noise", "long", "files", "escape", "dump", "stubborn", "leave"):
        fields[k] = {"type": "bool", "label": k, "default": False}
    fields["input"] = {"type": "upload", "label": "올린 파일", "optional": True}
    return {"label": "가짜 도구", "script": str(HERE / "fake_tool.py"), "runner": [sys.executable], "gpu": gpu,
            "threads": threads, "fields": fields}


@pytest.fixture
def tools(monkeypatch):
    """시험용 등록표: fake(스레드 1) · fake4(스레드 4) · fake_gpu(GPU)"""
    from app.services import job_service as jobs
    monkeypatch.setattr(jobs, "TOOLS", {"fake": fake_tool(), "fake4": fake_tool(threads=4),
                                        "fake_gpu": fake_tool(gpu=True)})
    monkeypatch.setattr(jobs, "GPU_POLL_S", 0.1)
    monkeypatch.setattr(jobs, "GPU_ATTACH_S", 3)
    monkeypatch.setattr(jobs, "GPU_QUERY_S", 3)


def start_job(c, tool: str = "fake", **config):
    return c.post("/api/jobs", json={"tool": tool, "config": config}, headers=ORIGIN)


def job_of(c, jid: str):
    return c.app.state.jobs.jobs[jid]


def wait_job(c, jid: str, timeout: float = 20) -> dict:
    wait_for(lambda: job_of(c, jid).meta["status"] not in ("running", "stopping"), timeout, "작업 끝")
    return job_of(c, jid).meta


def job_events(c, jid: str) -> list[dict]:
    """작업 기록 전부(500줄씩 나눠 받는다)"""
    out = []
    while True:
        r = c.get(f"/api/jobs/{jid}?after={len(out)}")
        assert r.status_code == 200, r.text
        out += r.json()["events"]
        if not r.json()["more"]:
            return out


def set_gpu(env, **state) -> None:
    """가짜 nvidia-smi 상태 파일(gpus · apps · mode · hang_s)"""
    env.gpu.write_text(json.dumps(state), encoding="utf-8")


def gpu_calls(env) -> int:
    path = Path(f"{env.gpu}.calls")
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0
