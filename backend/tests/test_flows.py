"""작업 흐름(조각 9): 등록표 · API 검사 · 재시작 정리 · 상태 검사 · 단계 도우미 멱등 · 엔진(LangGraph) 길
번호는 docs/flows.md 6.2절의 표"""
import importlib.util
import json
import os
import py_compile
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import types
import typing
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import flow_service as flows
from app.services import job_service as jobs
from conftest import (HERE, ORIGIN, app_client, calls, login, make_session, send, sess, set_ctl, settings, wait_for,
                      wait_idle)

ENGINE = pytest.mark.skipif(importlib.util.find_spec("langgraph") is None, reason="LangGraph 없음(내려받기 전)")
LINUX = pytest.mark.skipif(not (hasattr(os, "killpg") and os.path.exists("/proc/self/stat")),
                           reason="리눅스에서만: PC는 가상환경 python.exe가 실제 파이썬을 자식으로 띄워 강제 종료가 손자까지 "
                                  "안 닿고, 남은 프로세스 신원 대조가 /proc 기반")
FAST = {"n": 2, "bad": 0, "delay": 0}


@pytest.fixture
def fc(client, env):
    """입장한 앱 + 가짜 claude echo(받은 프롬프트를 답으로)"""
    login(client, env)
    set_ctl(env, mode="echo")
    return client


def runs_of(c):
    return c.app.state.flows


def start_run(c, flow: str = "sample", **values):
    return c.post("/api/runs", json={"flow": flow, "input": values}, headers=ORIGIN)


def resume(c, rid: str, action: str, feedback: str = ""):
    return c.post(f"/api/runs/{rid}/resume", json={"action": action, "feedback": feedback}, headers=ORIGIN)


def cancel(c, rid: str):
    return c.post(f"/api/runs/{rid}/cancel", headers=ORIGIN)


def run_meta(c, rid: str) -> dict:
    return runs_of(c).runs[rid].meta


def wait_run(c, rid: str, *states, timeout: float = 60) -> dict:
    wait_for(lambda: run_meta(c, rid)["status"] in states, timeout, f"실행 상태 {states}")
    return run_meta(c, rid)


def go(c, **values) -> str:
    """시작 -> 승인 대기까지"""
    r = start_run(c, **(FAST | values))
    assert r.status_code == 202, r.text
    wait_run(c, r.json()["id"], "waiting")
    return r.json()["id"]


def run_events(c, rid: str) -> list:
    out = []
    while True:
        r = c.get(f"/api/runs/{rid}?after={len(out)}")
        assert r.status_code == 200, r.text
        out += r.json()["events"]
        if not r.json()["more"]:
            return out


def job_count(c) -> int:
    return len(c.app.state.jobs.jobs)


def hand_run(env, status: str, **fields) -> str:
    """meta를 손으로 둔 실행(앱을 띄우기 전에)"""
    rid = uuid.uuid4().hex
    d = env.var / "runs" / rid
    d.mkdir(parents=True)
    meta = flows.new_meta(rid, "sample", dict(FAST)) | {"status": status} | fields
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return rid


def bare_run(c) -> "flows.Run":
    """스레드 없이 단계 도우미만 부를 실행"""
    rs = runs_of(c)
    rid = uuid.uuid4().hex
    run = flows.Run(rs.root / rid, flows.new_meta(rid, "sample", dict(FAST)), rs)
    run.dir.mkdir()
    run.set()
    rs.runs[rid] = run
    return run


def catch(fn):
    try:
        return fn()
    except BaseException as e:  # noqa: BLE001  스레드에서 난 예외를 시험이 본다
        return e


# 엔진 없이 도는 것(1 ~ 9 · 24) ------------------------------------------------------
def test_docs_cover_fields(tmp_path):
    """조각 70: 공공문서 실행 입력의 로고 · 팀 · 작성자. 빠지면 끔 · 빈 글(옛 화면), 40자까지 한 줄만"""
    flow, base = flows.FLOWS["public_docs"], {"project": "p", "request": ""}
    got = jobs.check_fields(flow, base, tmp_path)
    assert (got["logo"], got["team"], got["author"]) == (False, "", "")
    cover = {"logo": True, "team": "안전 팀", "author": "가" * 40}
    assert jobs.check_fields(flow, base | cover, tmp_path).items() >= cover.items()
    for bad in ({"logo": "on"}, {"team": "가" * 41}, {"author": "가\n나"}, {"team": "가\t나"}, {"logo_dir": "/tmp"}):
        assert jobs.check_fields(flow, base | bad, tmp_path)[0] == 400, bad
    assert jobs.check_fields(flow, base | {"request": "두\n줄"}, tmp_path)["request"] == "두\n줄"  # 요청은 여러 줄 그대로


def test_registry_shape():
    """1"""
    assert set(flows.FLOWS) == {"sample", "yolo_synth", "public_docs"}  # public_docs는 test_public_docs.py, yolo_synth는 test_gen.py
    for name, f in flows.FLOWS.items():
        assert re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name)
        assert f["label"] and f["group"] in ("AI", "Design", "Docs")
        assert os.path.isabs(f["graph"]) and Path(f["graph"]).is_file()
        nodes = [s[0] for s in f["steps"]]
        assert len(nodes) == len(set(nodes)) and all(len(s) == 2 and s[1] for s in f["steps"])
        if f.get("track") is not None:  # 화면 단계 줄 묶음: 이름 있는 묶음이 노드를 차례대로 모두 덮는다
            assert [n for _, ns in f["track"] for n in ns] == nodes and all(name and ns for name, ns in f["track"])
        assert type(f["max_attempts"]) is int and f["max_attempts"] >= 1
        assert type(f["claude_max"]) is int and f["claude_max"] >= (0 if f.get("own") else 1)  # own(합성 화면) 흐름은 Claude 0
        if f.get("own"):  # 칸은 묶음 등록표(body_batch) 그대로: test_gen.py
            continue
        defaults = {k: v["default"] if v["type"] != "text" else "가" for k, v in f["fields"].items()  # 글 칸은 기본값이 없다
                    if "default" in v or not v.get("optional")}  # 고르지 않아도 되는 칸(공공문서 등급)은 빼고
        assert jobs.check_fields(f, defaults, Path(".")) == {k: defaults.get(k) for k in f["fields"]}  # 칸 형식이 조각 5 검사를 지난다
    # 조각 49: 칸은 요약 · 초안 · 디자인 셋
    assert [(name, ns[0]) for name, ns in flows.FLOWS["public_docs"]["track"]] == [("요약", "analyze"), ("초안", "draft"), ("디자인", "design")]
    assert dict(flows.FLOWS["public_docs"]["steps"])["draft_gate"] == "초안 승인"
    y = flows.FLOWS["sample"]
    assert (y["label"], y["group"], y["max_attempts"], y["claude_max"]) == ("시험 흐름(가짜 단계)", "AI", 3, 10)
    assert [s[0] for s in y["steps"]] == ["check_input", "guide", "generate", "inspect", "approve", "save"]
    assert {k: (v["type"], v["min"], v["max"], v["default"]) for k, v in y["fields"].items()} == {
        "n": ("int", 1, 100, 3), "bad": ("int", 0, 3, 0), "delay": ("float", 0, 10, 0.5)}


def test_engine_missing(env, monkeypatch):
    """2: 목록은 engine missing, 시작 · 이어 하기 · 승인 503, 승인 대기 취소는 됨"""
    waiting = hand_run(env, "waiting", ask={"attempt": 1})
    failed = hand_run(env, "failed", resumable=True, reason="단계 오류: x")
    monkeypatch.setattr(flows, "ENGINE", "missing")
    with app_client(env) as c:
        login(c, env)
        body = c.get("/api/workflows").json()
        assert body["engine"] == "missing" and [f["name"] for f in body["flows"]] == ["sample", "yolo_synth", "public_docs"]
        r = start_run(c, **FAST)
        assert r.status_code == 503 and r.json()["detail"] == flows.MISSING
        assert resume(c, failed, "continue").status_code == 503
        assert resume(c, waiting, "approve").status_code == 503
        assert run_meta(c, failed)["status"] == "failed" and run_meta(c, waiting)["status"] == "waiting"
        assert cancel(c, waiting).status_code == 202 and run_meta(c, waiting)["status"] == "cancelled"
        assert runs_of(c).runs.keys() == {waiting, failed}


def test_engine_broken_install(monkeypatch):
    """2(나): LangGraph import가 ImportError 밖의 예외(깨진 설치)여도 flows는 불러와지고 엔진 없음(상황판은 뜸)"""
    class Broken(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("깨진 설치 흉내")

    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.sqlite", Broken("langgraph.checkpoint.sqlite"))
    spec = importlib.util.spec_from_file_location("flows_broken_copy", flows.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.ENGINE == "missing"


def test_start_checks(fc):
    """3: 모르는 흐름 · 칸 · 범위 밖 400(받은 값을 되돌리지 않음), 본문 모양 422"""
    c = fc
    r = start_run(c, "nope")
    assert r.status_code == 400 and r.json()["detail"] == "등록되지 않은 흐름입니다"
    assert start_run(c, zz=1).json()["detail"] == "모르는 칸이 있습니다"
    for bad in ({"n": 0}, {"n": 101}, {"n": 1.5}, {"n": True}, {"n": "3"}, {"bad": 4}, {"delay": 11}, {"delay": None}):
        r = start_run(c, **bad)
        assert r.status_code == 400 and r.json()["detail"].startswith("칸 값이 맞지 않습니다: "), bad
    for body in ({"input": {}}, {"flow": 3}, {"flow": "sample", "input": []}, {"flow": "x" * 65}):
        assert c.post("/api/runs", json=body, headers=ORIGIN).status_code == 422, body
    assert runs_of(c).runs == {} and not list((c.app.state.flows.root).iterdir())


def test_write_failure_rolls_back(fc, monkeypatch):
    """3(나): 시작의 meta 쓰기 실패 -> 500 · 사전 · 폴더 되돌림 / 재개의 상태 쓰기 실패 -> 500 · 상태 되돌림
    (스레드 없는 '도는 중'이 남아 재시작 전까지 모든 시작 · 재개가 409가 되지 않게)"""
    c, rs = fc, runs_of(fc)
    run = bare_run(c)
    run.meta["status"] = "waiting"
    monkeypatch.setattr(flows, "ENGINE", "ok")

    def broken(self, **fields):  # Session.set처럼 메모리를 먼저 바꾸고 쓰기에서 실패
        self.meta.update(fields)
        raise OSError("디스크 가득")

    monkeypatch.setattr(flows.Run, "set", broken)
    assert start_run(c, **FAST).status_code == 500
    assert list(rs.runs) == [run.meta["id"]] and [p.name for p in rs.root.iterdir()] == [run.meta["id"]]
    assert resume(c, run.meta["id"], "approve").status_code == 500 and run.meta["status"] == "waiting"


def test_restart_cleanup(env):
    """4: running -> 중단됨(resumable) · stopping -> 취소됨 · waiting 그대로(ask 유지) · 깨진 meta는 broken"""
    a = hand_run(env, "running", node="generate", attempt=1,
                 steps={"sample": {"job": "j_s"}, "generate": {"job": "j_g1"}, "generate_2": {"job": "j_g2"}, "gate": {"ok": 1}})
    b = hand_run(env, "stopping")
    w = hand_run(env, "waiting", ask={"attempt": 2, "max": 3}, node="approve")
    gone = hand_run(env, "done", flow="gone_flow")  # 등록표에서 빠진 흐름
    bad = env.var / "runs" / ("0" * 32)
    bad.mkdir()
    (bad / "meta.json").write_text("{", encoding="utf-8")
    for _ in range(2):  # 두 번째: 디스크에 적혀 다시 띄워도 그대로
        with app_client(env) as c:
            login(c, env)
            ma, mb, mw = run_meta(c, a), run_meta(c, b), run_meta(c, w)
            assert (ma["status"], ma["resumable"], ma["reason"]) == ("interrupted", True, "상황판이 다시 떠서 멈췄습니다")
            assert ma["ended"] and (mb["status"], mb["resumable"]) == ("cancelled", False)
            assert (mw["status"], mw["ask"], mw["ended"]) == ("waiting", {"attempt": 2, "max": 3}, None)
            body = c.get("/api/workflows").json()
            assert sorted(body["broken"]) == sorted([gone, "0" * 32])
            assert {r["id"] for r in body["runs"]} == {a, b, w}
            assert set(body["runs"][0]) == set(flows.SUMMARY) | {"count", "posture", "project", "slides", "job_ids"}  # 입력의 장 수 · 자세(2D 목록 줄 글) · 프로젝트 · 형태(Docs 카드, 조각 22)
            assert {(r["count"], r["posture"], r["project"], r["slides"]) for r in body["runs"]} == {(None,) * 4}  # 그 칸이 없는 흐름은 None
            ids = {r["id"]: r["job_ids"] for r in body["runs"]}  # 실행이 띄운 작업(한눈에 최근 작업이 흐름 줄 하나로, 조각 21)
            assert (ids[a], ids[b]) == (["j_s", "j_g1", "j_g2"], [])
    kinds = [json.loads(x)["data"]["state"] for x in (env.var / "runs" / a / "events.jsonl").read_text("utf-8").splitlines()]
    assert kinds == ["interrupted"]  # 정리는 한 번만


def test_state_checks(env):
    """5: 승인 대기 취소 -> 취소됨, 다시 취소 409, 취소된 것 승인 409, 끝난 것 이어 하기 409, 없는 id 404, 의견 2001자 422"""
    w = hand_run(env, "waiting", ask={"x": 1})
    d = hand_run(env, "done")
    with app_client(env) as c:
        login(c, env)
        assert cancel(c, w).status_code == 202 and run_meta(c, w)["status"] == "cancelled"
        assert cancel(c, w).status_code == 409 and cancel(c, d).status_code == 409
        assert resume(c, w, "approve").status_code == 409 and resume(c, w, "continue").status_code == 409
        assert resume(c, d, "continue").status_code == 409 and resume(c, d, "reject").status_code == 409
        for path in (f"/api/runs/{'0' * 32}/cancel", "/api/runs/nope/resume"):
            assert c.post(path, json={"action": "continue"}, headers=ORIGIN).status_code == 404
        assert c.get("/api/runs/nope").status_code == 404
        assert resume(c, d, "reject", "가" * 2001).status_code == 422
        assert resume(c, d, "reject", " " * 3000).status_code == 409  # 앞뒤 빈칸을 자른 뒤 길이를 본다
        assert c.post(f"/api/runs/{d}/resume", json={"action": "go"}, headers=ORIGIN).status_code == 422
        assert c.get(f"/api/runs/{w}?after=-1").status_code == 422
    with app_client(env) as c:
        assert run_meta(c, w)["status"] == "cancelled" and run_meta(c, w)["ended"]


def test_tool_step_keys(fc):
    """6: 같은 열쇠 두 번 -> 작업 1개 / 실패한 작업 -> 새 작업 / result 줄 없는 done -> 새 작업 / 도는 중 -> 기다림 /
    시작 거절 -> 실패(문구)"""
    c = fc
    run, js = bare_run(c), c.app.state.jobs
    out = run.tool("g:1", "sample_count", {"n": 2, "delay": 0})
    assert out["result"] == {"n": 2, "input_bytes": 0} and [f["path"] for f in out["files"]] == ["count.txt"]
    assert run.tool("g:1", "sample_count", {"n": 2, "delay": 0}) == out and job_count(c) == 1
    with pytest.raises(flows.StepFailed) as e:
        run.tool("g:2", "sample_count", {"n": 1, "delay": 0, "fail": True})
    assert e.value.resumable and e.value.reason == "g:2 작업 실패: 종료 코드 1"
    first = run.meta["steps"]["g:2"]["job"]
    with pytest.raises(flows.StepFailed):
        run.tool("g:2", "sample_count", {"n": 1, "delay": 0, "fail": True})
    assert run.meta["steps"]["g:2"]["job"] != first and job_count(c) == 3
    job = js.jobs[out["job"]]
    job.events[:] = [ev for ev in job.events if ev["kind"] != "result"]  # 결과 줄 쓰기가 실패한 꼴
    again = run.tool("g:1", "sample_count", {"n": 2, "delay": 0})
    assert again["job"] != out["job"] and again["result"]["n"] == 2 and job_count(c) == 4
    jid = js.start("sample_count", {"n": 3, "delay": 0.3})
    run.set(steps=run.meta["steps"] | {"g:3": {"job": jid}})
    got = run.tool("g:3", "sample_count", {"n": 3, "delay": 0.3})
    assert got["job"] == jid and got["result"]["n"] == 3 and job_count(c) == 5
    with pytest.raises(flows.StepFailed) as e:
        run.tool("g:4", "sample_count", {"n": 0})
    assert (e.value.reason, e.value.resumable) == ("칸 값이 맞지 않습니다: 횟수", True) and job_count(c) == 5
    assert "g:4" not in run.meta["steps"]


def test_tool_step_write_failure_and_cancel(fc, monkeypatch):
    """6: 열쇠 기록 실패 -> 작업 취소 + 예외 / 기다리는 중 취소 -> 작업 취소 + 취소"""
    c = fc
    run, js = bare_run(c), c.app.state.jobs

    def broken(**_):
        raise OSError("디스크 가득")

    monkeypatch.setattr(run, "set", broken)
    with pytest.raises(OSError):
        run.tool("g:1", "sample_count", {"n": 5, "delay": 1})
    [job] = js.jobs.values()
    wait_for(lambda: job.meta["status"] == "cancelled", 20, "작업 취소")
    monkeypatch.undo()
    box = {}
    t = threading.Thread(target=lambda: box.update(r=catch(
        lambda: run.tool("g:2", "sample_count", {"n": 50, "delay": 1}))))
    t.start()
    wait_for(lambda: "g:2" in run.meta["steps"], 20, "열쇠 기록")
    run.stop_requested = True
    t.join(30)
    assert isinstance(box["r"], flows.Cancelled)
    assert js.jobs[run.meta["steps"]["g:2"]["job"]].meta["status"] == "cancelled"


def test_claude_step(fc, env, monkeypatch):
    """7: 첫 호출 / 같은 열쇠 다시 / 턴 실패 뒤 / 시작 거절 뒤 다른 턴 / 로그인 없음 / 상한 / 막는 슬래시 / 보관한 세션"""
    c = fc
    run, store, runner = bare_run(c), c.app.state.store, c.app.state.runner
    assert run.claude("guide:1", "가이드를 한 줄로", model="sonnet", tools="") == "가이드를 한 줄로"
    [call] = calls(env)
    argv = call["argv"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--model") + 1] == "sonnet"
    s = store.sessions[run.meta["session"]]
    assert (s.meta["flow"], s.meta["tools"], s.meta["permission_mode"], run.meta["claude_calls"]) == (
        run.meta["id"], "", "auto", 1)
    assert s.meta["name"] == f"흐름 · 시험 흐름(가짜 단계) · {run.meta['id'][:6]}" and s.meta["work_dir"] == str(env.work)
    assert run.claude("guide:1", "가이드를 한 줄로", model="sonnet", tools="") == "가이드를 한 줄로"
    assert len(calls(env)) == 1  # 같은 열쇠: 끝난 턴의 답만 읽음
    set_ctl(env, mode="limit")
    with pytest.raises(flows.StepFailed) as e:
        run.claude("guide:2", "둘째", model="sonnet")
    assert e.value.resumable and e.value.reason.startswith("Claude 단계 실패: You've hit your Opus limit")
    set_ctl(env, mode="echo")
    assert run.claude("guide:2", "둘째", model="sonnet") == "둘째" and len(calls(env)) == 3
    start = runner.start
    monkeypatch.setattr(runner, "start", lambda s, text: (409, "시작 거절 시험"))
    with pytest.raises(flows.StepFailed) as e:
        run.claude("guide:3", "셋째", model="sonnet")
    assert e.value.resumable and e.value.reason == "시작 거절 시험" and len(calls(env)) == 3
    monkeypatch.setattr(runner, "start", start)
    assert runner.start(s, "다른 턴") is None  # 같은 세션에서 다른 턴이 끝남
    wait_idle(c, s.meta["id"])
    assert run.claude("guide:3", "셋째", model="sonnet") == "셋째" and len(calls(env)) == 5  # 다른 턴의 답을 쓰지 않음
    assert run.meta["claude_calls"] == 4
    set_ctl(env, mode="echo", logged_in=False)
    with pytest.raises(flows.StepFailed) as e:
        run.claude("guide:4", "넷째", model="sonnet")
    assert e.value.resumable and e.value.reason.startswith("로그인 필요: ") and len(calls(env)) == 5
    set_ctl(env, mode="echo")
    run.meta["claude_calls"] = 10
    with pytest.raises(flows.StepFailed) as e:
        run.claude("guide:5", "다섯째", model="sonnet")
    assert (e.value.reason, e.value.resumable) == ("Claude 호출 상한(10)", False) and len(calls(env)) == 5
    run.meta["claude_calls"] = 4
    for bad in ("  /model opus", "\ufeff/model opus"):  # U+FEFF는 채팅 길(session_schema.Message)과 같이 빈칸으로 본다
        with pytest.raises(flows.StepFailed) as e:
            run.claude("guide:6", bad, model="sonnet")
        assert (e.value.reason, e.value.resumable) == ("막는 슬래시 명령으로 시작하는 프롬프트입니다", False)
    assert len(calls(env)) == 5 and "guide:6" not in run.meta["steps"]
    old = run.meta["session"]
    assert runner.update(s, {"archived": True}) is None
    assert run.claude("guide:7", "일곱째", model="sonnet") == "일곱째"
    sid = run.meta["session"]
    assert sid != old and store.sessions[sid].meta["flow"] == run.meta["id"]
    # 턴 설정은 단계마다 다시 넣는다: 앞 단계와 다른 모델 · 도구, 세션 API로 바꾼 권한 모드 · 이어받기 · 과금은 되돌림
    key = env.var / "keys" / "key1"  # 키 파일이 있어도 흐름 턴은 구독만(docs/api_keys.md '흐름 · 도구에 붙일 자리')
    key.parent.mkdir(mode=0o700)
    key.write_text("flow-test-key\n", encoding="utf-8")
    key.chmod(0o600)
    r = settings(c, sid, permission_mode="plan", handoff=True, billing="key1", confirm_billing=True)
    assert r.status_code == 200 and r.json()["billing"] == "key1"
    assert run.claude("guide:8", "여덟째", model="opus", tools="Read") == "여덟째"
    call = calls(env)[-1]
    argv = call["argv"]
    assert (argv[argv.index("--model") + 1], argv[argv.index("--tools") + 1]) == ("opus", "Read")
    assert argv[argv.index("--permission-mode") + 1] == "auto" and "--resume" in argv
    assert "apiKeyHelper" not in call["settings"] and call["key_sha256"] is None and sess(c, sid).meta["billing"] == "sub"
    run.set(billing="key1")  # 실행이 API 키로 시작했으면(조각 69) 그 키로, 이어 쓰는 세션도 새 세션도
    assert run.claude("guide:9", "아홉째", model="sonnet") == "아홉째" and calls(env)[-1]["key_sha256"]
    assert run.claude("guide:10", "열째", model="sonnet", fresh=True) == "열째" and calls(env)[-1]["key_sha256"]


def test_start_billing(fc, env):
    """조각 69: 흐름 시작의 과금. API 키는 확인 플래그 필요(400) · 키 파일 없으면 503 · 모르는 값 422 · 있으면 meta와 목록에. 안 적으면 구독"""
    def go2(**kw):
        return fc.post("/api/runs", json={"flow": "sample", "input": FAST} | kw, headers=ORIGIN)
    assert go2(billing="key1").status_code == 400
    assert go2(billing="key1", confirm_billing=True).status_code == 503
    assert go2(billing="key3", confirm_billing=True).status_code == 422
    key = env.var / "keys" / "key1"
    key.parent.mkdir(mode=0o700)
    key.write_text("flow-test-key\n", encoding="utf-8")
    key.chmod(0o600)
    if flows.ENGINE != "ok":
        return
    r = go2(billing="key1", confirm_billing=True)
    assert r.status_code == 202, r.text
    m = wait_run(fc, r.json()["id"], "waiting")
    assert m["billing"] == "key1" and calls(env)[-1]["key_sha256"]
    assert cancel(fc, r.json()["id"]).status_code == 202
    r = go2()
    assert wait_run(fc, r.json()["id"], "waiting")["billing"] == "sub" and calls(env)[-1]["key_sha256"] is None


def test_claude_step_cancel_stops_turn(fc, env):
    """7: hang 중 취소 -> 턴 중지 + 취소"""
    c = fc
    run = bare_run(c)
    set_ctl(env, mode="hang")
    box = {}
    t = threading.Thread(target=lambda: box.update(r=catch(lambda: run.claude("guide:1", "멈출 턴", model="sonnet"))))
    t.start()
    wait_for(lambda: run.meta["session"] and sess(c, run.meta["session"]).meta["status"] == "running", 20, "턴 시작")
    run.stop_requested = True
    t.join(30)
    assert isinstance(box["r"], flows.Cancelled)
    s = sess(c, run.meta["session"])
    assert s.meta["status"] == "idle" and [e["data"]["state"] for e in s.events if e["kind"] == "turn"][-1] == "stopped"


def test_claude_step_running_turn(fc, env, monkeypatch):
    """7(나): 열쇠 기록은 턴을 띄우기 전에 / 열쇠의 턴이 아직 도는 중이면 새로 부르지 않고 기다려 그 답
    (실행 스레드가 턴을 띄운 뒤 죽고 이어 하기한 꼴)"""
    c = fc
    run, runner = bare_run(c), c.app.state.runner
    seen, start = [], runner.start
    monkeypatch.setattr(runner, "start", lambda s, text: (seen.append(set(run.meta["steps"])), start(s, text))[1])
    assert run.claude("guide:1", "첫", model="sonnet") == "첫" and seen == [{"guide:1"}]
    s = sess(c, run.meta["session"])
    prompt = "둘째 가이드 " * 15
    set_ctl(env, mode="echo", delay_s=0.2)  # 글자 조각 6개 x 0.2초: 아래 호출 때 아직 도는 중
    s.load()
    run.set(steps=run.meta["steps"] | {"guide:2": {"session": s.meta["id"], "after": len(s.events)}})
    assert start(s, prompt) is None
    assert run.claude("guide:2", prompt, model="sonnet") == prompt
    assert len(calls(env)) == 2 and run.meta["claude_calls"] == 1


def test_login_recheck_after_failed_turn(fc, env, monkeypatch):
    """7(다): 턴 도중 로그인이 끝나 턴 실패 -> 다시 확인해 "로그인 필요"(이어 하기 됨)"""
    c = fc
    run, runner = bare_run(c), c.app.state.runner
    start = runner.start

    def start_then_logout(s, text):
        err = start(s, text)
        set_ctl(env, mode="logout_mid", logged_in=False)  # 호출 전 확인은 지났고, 턴 도중 로그인이 끝남
        return err

    monkeypatch.setattr(runner, "start", start_then_logout)
    set_ctl(env, mode="logout_mid")
    with pytest.raises(flows.StepFailed) as e:
        run.claude("guide:1", "x", model="sonnet")
    assert e.value.resumable and e.value.reason.startswith("로그인 필요: ") and len(calls(env)) == 1


def test_cancel_before_launch(fc, env):
    """20(다): 취소 깃발이 선 뒤에는 다음 노드도, 단계 안의 턴 · 작업도 띄우지 않는다(로그인 확인 등을 지나는 사이 온 취소)"""
    c = fc
    run = bare_run(c)
    run.stop_requested = True
    for step in (lambda: run.node("x", lambda st: pytest.fail("노드가 돎"))({}),
                 lambda: run.claude("guide:1", "가이드", model="sonnet"),
                 lambda: run.tool("g:1", "sample_count", {"n": 1, "delay": 0})):
        with pytest.raises(flows.Cancelled):
            step()
    assert (run.meta["claude_calls"], job_count(c), len(calls(env))) == (0, 0, 0)


def test_turn_answer_reads_only_this_prompt(fc):
    """판정 함수: after 뒤 이 프롬프트의 user 기록과 그 턴의 끝 상태 · 마지막 result만 본다"""
    c = fc
    s = sess(c, make_session(c))
    s.add("user", {"text": "p"})
    s.add("claude", {"type": "result", "result": "옛 답", "is_error": False})
    s.add("turn", {"state": "done"})
    after = len(s.events)
    assert flows.turn_answer(s, after, "p") == ("none", "")  # after 앞의 기록은 보지 않음
    s.add("user", {"text": "p"})
    s.add("claude", {"type": "result", "result": "하위", "is_error": False, "parent_tool_use_id": "toolu_1"})
    assert flows.turn_answer(s, after, "p") == ("none", "")  # 끝 상태가 없고 쉬는 중
    s.meta["status"] = "running"
    assert flows.turn_answer(s, after, "p") == ("running", "")
    s.meta["status"] = "idle"
    s.add("claude", {"type": "result", "result": "답", "is_error": False})
    s.add("turn", {"state": "done"})
    s.add("user", {"text": "다음"})
    s.add("claude", {"type": "result", "result": "다음 답", "is_error": False})
    s.add("turn", {"state": "done"})
    assert flows.turn_answer(s, after, "p") == ("text", "답")
    s2 = sess(c, make_session(c))
    s2.add("user", {"text": "q"})
    s2.add("claude", {"type": "result", "result": "실패 글", "is_error": True})
    s2.add("turn", {"state": "done"})
    assert flows.turn_answer(s2, 0, "q") == ("none", "실패 글")
    s2.add("user", {"text": "r"})
    s2.add("claude", {"type": "result", "result": "멈춤", "is_error": False})
    s2.add("turn", {"state": "stopped"})
    assert flows.turn_answer(s2, 0, "r") == ("none", "멈춤")


def test_session_tools_and_flow_fields(fc, env):
    """8: tools 없음이면 --tools 안 줌 · ""면 줌 · 이상한 값은 턴 시작 400, 흐름 세션에 채팅 보내기 409"""
    c = fc
    sid = make_session(c)
    runner, s = c.app.state.runner, sess(c, sid)
    assert send(c, sid).status_code == 202
    wait_idle(c, sid)
    assert "--tools" not in calls(env)[-1]["argv"] and s.meta["tools"] is None and s.meta["flow"] is None
    for value in ("", "Read,Bash"):
        assert runner.update(s, {"tools": value}) is None
        assert send(c, sid).status_code == 202
        wait_idle(c, sid)
        argv = calls(env)[-1]["argv"]
        assert argv[argv.index("--tools") + 1] == value
    for bad in ("Read Bash", "Bash;rm", "-x", "Read,", ",", "Bash(*)", "가"):
        assert runner.update(s, {"tools": bad}) is None
        r = send(c, sid)
        assert r.status_code == 400 and r.json()["detail"] == "저장된 도구 목록 모양이 다릅니다", bad
    assert runner.update(s, {"tools": None, "flow": "f" * 32}) is None
    r = send(c, sid)
    assert r.status_code == 409 and r.json()["detail"] == "흐름이 쓰는 세션입니다(보기만)"
    assert len(calls(env)) == 3


def test_env_before_langgraph():
    """24: 엄격 msgpack 켜짐, 물려받은 환경이 추적을 켜도(이름 4개 모두 true) flows import 뒤 langsmith 판정은 꺼짐"""
    assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"
    assert os.environ["LANGGRAPH_STRICT_MSGPACK"] == "true"
    if flows.ENGINE == "ok":
        from langgraph.checkpoint.serde import _msgpack
        assert _msgpack.STRICT_MSGPACK_ENABLED  # import 전에 넣어 엄격 모드가 켜짐
        on = dict.fromkeys(("LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING"),
                           "true")
        code = "import app.services.flow_service\nfrom langsmith import utils\nprint(utils.tracing_is_enabled())"
        r = subprocess.run([sys.executable, "-c", code], env=os.environ | on, cwd=HERE.parent, capture_output=True,
                           text=True, timeout=120)
        assert r.stdout.strip() == "False", r.stdout + r.stderr


def test_load_graph_reads_source(tmp_path):
    """25(나): graph.py는 원본을 컴파일해 불러온다(__pycache__에 머리가 맞는 pyc가 있어도 실행하지 않음 ·
    고치기 거부가 pyc에는 안 걸림) · sys.modules에 넣어 문자열 형 주석(from __future__ import annotations)이 풀림"""
    path = tmp_path / "graph.py"
    path.write_text("X = 'pyc'\n", encoding="utf-8")
    py_compile.compile(str(path), doraise=True)  # 이 원본의 mtime · 크기를 머리에 적은 pyc
    st = path.stat()
    path.write_text("X = 'src'\n", encoding="utf-8")  # 같은 크기 · 같은 mtime으로 내용만 바꿈
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert flows.load_graph(str(path)).X == "src"
    path.write_text("from __future__ import annotations\nfrom typing import TypedDict\n"
                    "class Item(TypedDict):\n    n: int\nclass State(TypedDict):\n    items: list[Item]\n", encoding="utf-8")
    mod = flows.load_graph(str(path))
    assert typing.get_type_hints(mod.State) == {"items": list[mod.Item]}


# 엔진(LangGraph) 길(10 ~ 23 · 25 · 26) ------------------------------------------------
@ENGINE
def test_nodes_match_steps(tmp_path):
    """10"""
    mod = flows.load_graph(flows.FLOWS["sample"]["graph"])
    run = SimpleNamespace(max_attempts=3, dir=tmp_path, node=lambda name, fn: fn, claude=None, tool=None)
    assert list(mod.build(run).nodes) == [s[0] for s in flows.FLOWS["sample"]["steps"]]


@ENGINE
def test_stops_at_approval_then_approve(fc, env):
    """11 · 12: 승인에서 멈춤(Claude 1번 · 작업 1개) -> 승인 -> 끝, 재개가 일을 다시 안 함"""
    c = fc
    rid = go(c)
    m = run_meta(c, rid)
    ask = m["ask"]
    assert (ask["attempt"], ask["max"], ask["check"]["ok"], ask["job"]["result"]["n"]) == (1, 3, True, 2)
    assert ask["guide"] == calls(env)[0]["stdin"][:500] and "생성 개수 2" in ask["guide"]
    evs = run_events(c, rid)
    assert [(e["data"]["node"], e["data"]["state"]) for e in evs if e["kind"] == "step"] == [
        ("check_input", "start"), ("check_input", "done"), ("guide", "start"), ("guide", "done"),
        ("generate", "start"), ("generate", "done"), ("inspect", "start"), ("inspect", "done"), ("approve", "start")]
    assert [e["kind"] for e in evs][-2:] == ["ask", "run"] and evs[-2]["data"]["ask"] == ask
    assert (len(calls(env)), job_count(c), m["claude_calls"], m["node"], m["attempt"]) == (1, 1, 1, "approve", 1)
    body = c.get(f"/api/runs/{rid}").json()
    assert body["run"]["status"] == "waiting" and body["run"]["ask"] == ask and body["run"]["input"] == FAST
    assert body["run"]["session_name"].startswith("흐름 · 시험 흐름(가짜 단계)")
    listing = c.get("/api/workflows").json()
    assert listing["engine"] == "ok" and listing["runs"][0]["id"] == rid and listing["runs"][0]["status"] == "waiting"
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "done")
    saved = json.loads((runs_of(c).runs[rid].dir / "saved.json").read_text(encoding="utf-8"))
    assert saved == {"job": ask["job"], "guide": calls(env)[0]["stdin"], "attempt": 1}
    assert (len(calls(env)), job_count(c), m["resumable"], m["ask"], m["reason"]) == (1, 1, False, None, None)
    answers = [e["data"] for e in run_events(c, rid) if e["kind"] == "answer"]
    assert answers == [{"action": "approve", "feedback": ""}]
    assert (env.var / "checkpoints.sqlite").is_file()


@ENGINE
def test_reject_with_feedback_until_out_of_attempts(fc, env):
    """13: 거부 + 의견 -> 시도 2(두 번째 프롬프트에 의견) -> ... -> 3번째 거부 -> 실패 · 이어 하기 409"""
    c = fc
    rid = go(c)
    assert resume(c, rid, "reject", "  더 밝게  ").status_code == 202
    m = wait_run(c, rid, "waiting")
    assert m["ask"]["attempt"] == 2 and "사람 의견: 더 밝게" in calls(env)[1]["stdin"]
    assert "사람 의견" not in calls(env)[0]["stdin"]
    assert resume(c, rid, "reject").status_code == 202
    assert wait_run(c, rid, "waiting")["ask"]["attempt"] == 3
    assert resume(c, rid, "reject").status_code == 202
    m = wait_run(c, rid, "failed")
    assert (m["reason"], m["resumable"]) == ("시도 3번을 다 썼습니다(마지막: 거부)", False)
    assert resume(c, rid, "continue").status_code == 409
    assert (len(calls(env)), job_count(c), m["claude_calls"]) == (3, 3, 3)


@ENGINE
def test_inspect_failures(fc, env):
    """14: bad 2 -> 시도 3에서 통과(작업 3개 · Claude 1번) / bad 3 -> 승인 상자에 검사 실패, 승인하면 끝"""
    c = fc
    rid = go(c, bad=2)
    ask = run_meta(c, rid)["ask"]
    assert (ask["attempt"], ask["check"]["ok"], job_count(c), len(calls(env))) == (3, True, 3, 1)
    rid2 = go(c, bad=3)
    ask = run_meta(c, rid2)["ask"]
    assert (ask["attempt"], ask["check"]["ok"], job_count(c), len(calls(env))) == (3, False, 6, 2)
    assert resume(c, rid2, "approve").status_code == 202
    assert wait_run(c, rid2, "done")["reason"] is None


@ENGINE
def test_restart_while_waiting(env):
    """15: 승인 대기에서 재시작 -> 그대로 승인 대기 -> 승인 -> 끝"""
    set_ctl(env, mode="echo")
    with app_client(env) as c:
        login(c, env)
        rid = go(c)
    with app_client(env) as c:
        login(c, env)
        assert run_meta(c, rid)["status"] == "waiting"
        assert resume(c, rid, "approve").status_code == 202
        wait_run(c, rid, "done")
        assert (len(calls(env)), job_count(c)) == (1, 1)


@ENGINE
def test_died_before_writing_waiting(env):
    """16: 승인 대기 뒤 meta를 running으로 되돌림 -> 중단됨 -> 이어 하기 -> invoke 없이 승인 대기(ask = 걸린 값)"""
    set_ctl(env, mode="echo")
    with app_client(env) as c:
        login(c, env)
        rid = go(c)
        ask = run_meta(c, rid)["ask"]
    path = env.var / "runs" / rid / "meta.json"
    path.write_text(json.dumps(json.loads(path.read_text("utf-8")) | {"status": "running", "ask": None}), "utf-8")
    with app_client(env) as c:
        login(c, env)
        assert run_meta(c, rid)["status"] == "interrupted" and run_meta(c, rid)["resumable"] is True
        steps = len([e for e in run_events(c, rid) if e["kind"] == "step"])
        assert resume(c, rid, "continue").status_code == 202
        m = wait_run(c, rid, "waiting")
        assert m["ask"] == ask and len([e for e in run_events(c, rid) if e["kind"] == "step"]) == steps
        assert (len(calls(env)), job_count(c)) == (1, 1)


@ENGINE
@LINUX
def test_kill_mid_generate_then_continue(env):
    """17: 생성 작업 중 상황판 강제 종료 -> 다시 띄움 -> 중단됨 -> 이어 하기 -> 생성만 새로, 남은 도구 프로세스 꺼짐"""
    set_ctl(env, mode="echo")
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[2])\n"
        "from fastapi.testclient import TestClient\n"
        "from main import create_app\n"
        "with TestClient(create_app(Path(sys.argv[1])), base_url='http://127.0.0.1:8000') as c:\n"
        "    rid = c.app.state.flows.start('sample', {'n': 2, 'delay': 2})\n"
        "    js, end = c.app.state.jobs, time.monotonic() + 30\n"
        "    while not any(j.meta['status'] == 'running' and j.meta.get('pid_cmd') for j in list(js.jobs.values())):\n"
        "        assert time.monotonic() < end, '작업 신원이 적히지 않음'\n"
        "        time.sleep(0.05)\n"
        "    print(rid, flush=True)\n"
        "    time.sleep(600)\n")
    p = subprocess.Popen([sys.executable, "-c", script, str(env.var), str(HERE.parent)], stdout=subprocess.PIPE,
                         text=True, cwd=HERE.parent)
    try:
        rid = p.stdout.readline().strip()
    finally:
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
    assert re.fullmatch(r"[0-9a-f]{32}", rid)
    with app_client(env) as c:
        login(c, env)
        assert run_meta(c, rid)["status"] == "interrupted"
        [old] = c.app.state.jobs.jobs.values()
        assert old.meta["status"] == "interrupted"
        pid = json.loads([x for x in (old.dir / "events.jsonl").read_text("utf-8").splitlines()][-1])["data"]["killed_pid"]
        assert pid
        wait_for(lambda: not os.path.exists(f"/proc/{pid}") or "Z" in Path(f"/proc/{pid}/stat").read_text().split()[2],
                 20, "남은 도구 프로세스 끝")
        assert resume(c, rid, "continue").status_code == 202
        wait_run(c, rid, "waiting")
        states = sorted(j.meta["status"] for j in c.app.state.jobs.jobs.values())
        assert states == ["done", "interrupted"] and len(calls(env)) == 1


@ENGINE
def test_job_failure_then_continue(fc, env, monkeypatch, tmp_path):
    """18: 실행기 경로를 없는 파일로 -> 실패(이유) · resumable -> 되돌리고 이어 하기 -> 승인 대기, Claude 1번"""
    c = fc
    monkeypatch.setitem(jobs.TOOLS["sample_count"], "runner", [str(tmp_path / "no-such-python")])
    r = start_run(c, **FAST)
    m = wait_run(c, r.json()["id"], "failed")
    assert m["reason"].startswith("generate:1 작업 실패: 실행하지 못했습니다") and m["resumable"] is True
    monkeypatch.undo()
    assert resume(c, m["id"], "continue").status_code == 202
    wait_run(c, m["id"], "waiting")
    assert (len(calls(env)), job_count(c)) == (1, 2)


@ENGINE
def test_login_expired_then_continue(fc, env):
    """19: 로그인 없음 -> 실패 "로그인 필요" · 호출 없음 -> 로그인 -> 이어 하기 -> 승인 대기"""
    c = fc
    set_ctl(env, mode="echo", logged_in=False)
    r = start_run(c, **FAST)
    m = wait_run(c, r.json()["id"], "failed")
    assert m["reason"].startswith("로그인 필요: ") and m["resumable"] is True and m["node"] == "guide"
    assert (len(calls(env)), job_count(c)) == (0, 0)
    set_ctl(env, mode="echo")
    assert resume(c, m["id"], "continue").status_code == 202
    wait_run(c, m["id"], "waiting")
    assert len(calls(env)) == 1


@ENGINE
def test_cancel_while_running(fc, env):
    """20: 생성 중 취소 -> 취소 중 -> 취소됨, 작업 취소됨, 이어 하기 409"""
    c = fc
    rid = start_run(c, n=5, bad=0, delay=5).json()["id"]
    wait_for(lambda: any(j.meta["status"] == "running" for j in c.app.state.jobs.jobs.values()), 30, "생성 작업")
    assert cancel(c, rid).status_code == 202 and run_meta(c, rid)["status"] == "stopping"
    assert cancel(c, rid).status_code == 409
    m = wait_run(c, rid, "cancelled")
    assert m["resumable"] is False and [j.meta["status"] for j in c.app.state.jobs.jobs.values()] == ["cancelled"]
    assert resume(c, rid, "continue").status_code == 409


@ENGINE
def test_cancel_flag_at_thread_end(fc, monkeypatch):
    """20(나): 단계 감싸기 확인 뒤에 온 취소 -> 승인에 닿았거나 실패면 취소됨, 끝까지 갔으면 끝(실행 스레드 5번)"""
    c, rs = fc, runs_of(fc)
    for got, want in ((("waiting", None, False, {"attempt": 1}), "cancelled"),
                      (("failed", "단계 오류: x", True, None), "cancelled"), (("done", None, False, None), "done")):
        monkeypatch.setattr(rs, "_invoke", lambda run, mode, answer, got=got: (rs.cancel(run), got)[1])
        m = wait_run(c, start_run(c, **FAST).json()["id"], want)
        assert (m["ask"], m["resumable"]) == (None, False)


@ENGINE
def test_checkpoint_after_each_step(fc, monkeypatch):
    """21(나): durability sync(넘긴 값을 봄, 설치본 기본값은 async) -> 생성 작업이 도는 동안 체크포인트에 가이드 단계 끝이
    이미 있다(여기서 죽으면 생성부터)"""
    from langgraph.pregel import Pregel
    seen, invoke = [], Pregel.invoke
    monkeypatch.setattr(Pregel, "invoke",
                        lambda self, *a, **k: (seen.append(k.get("durability")), invoke(self, *a, **k))[1])
    c = fc
    rid = start_run(c, n=3, bad=0, delay=3).json()["id"]
    wait_for(lambda: any(j.meta["status"] == "running" for j in c.app.state.jobs.jobs.values()), 30, "생성 작업")
    conn = sqlite3.connect(runs_of(c).db, timeout=5)
    try:
        got = flows.SqliteSaver(conn).get_tuple({"configurable": {"thread_id": rid}})
    finally:
        conn.close()
    assert got is not None and "guide" in got.checkpoint["channel_values"]
    assert cancel(c, rid).status_code == 202
    wait_run(c, rid, "cancelled")
    assert seen == ["sync"]


@ENGINE
def test_checkpoint_db_locked(fc, env, monkeypatch):
    """21: 체크포인트 DB 잠김 -> 실패 "체크포인트 DB 오류" · resumable -> 풀고 이어 하기 -> 시작 입력으로 -> 승인 대기"""
    c = fc
    monkeypatch.setattr(flows, "DB_TIMEOUT_S", 0.2)
    hold = sqlite3.connect(env.var / "checkpoints.sqlite", isolation_level=None)
    try:
        hold.execute("BEGIN EXCLUSIVE")
        rid = start_run(c, **FAST).json()["id"]
        m = wait_run(c, rid, "failed")
    finally:
        hold.close()
    assert m["reason"] == "체크포인트 DB 오류: database is locked" and m["resumable"] is True
    assert any(e["kind"] == "error" for e in run_events(c, rid))
    assert resume(c, rid, "continue").status_code == 202
    wait_run(c, rid, "waiting")
    assert (len(calls(env)), job_count(c)) == (1, 1)


@ENGINE
def test_one_running_run(fc, env):
    """22: 도는 중 두 번째 시작 409, 첫 실행이 승인 대기면 됨 / 같은 실행에 승인 두 번 -> 둘째 409"""
    c = fc
    a = start_run(c, n=3, bad=0, delay=1).json()["id"]
    r = start_run(c, **FAST)
    assert r.status_code == 409 and r.json()["detail"] == flows.BUSY.format("시험 흐름(가짜 단계)")  # 막은 실행의 흐름 이름(조각 22-1)
    wait_run(c, a, "waiting")
    b = go(c)
    assert resume(c, a, "approve").status_code == 202
    assert resume(c, a, "approve").status_code == 409 and resume(c, b, "approve").status_code == 409
    wait_run(c, a, "done")
    assert resume(c, b, "approve").status_code == 202
    wait_run(c, b, "done")


@ENGINE
def test_busy_answers_are_queue_flows_only(fc, monkeypatch):
    """다른 실행이 돌 때도 답을 받는 것은 queue 흐름(yolo_synth)만: 다른 흐름은 같은 이름의 멈춤이어도 409
    (sample 흐름의 거부는 가이드 턴을 다시 돈다)"""
    c = fc
    rid = go(c)
    m = run_meta(c, rid)
    monkeypatch.setattr(flows.Runs, "_busy", lambda self, lane: "YOLO 합성")
    m["ask"] = m["ask"] | {"kind": "sample"}
    r = resume(c, rid, "reject")
    assert (r.status_code, r.json()["detail"]) == (409, flows.BUSY.format("YOLO 합성"))
    m["ask"] = m["ask"] | {"kind": "gallery", "candidates": [{"name": "a"}]}
    r = c.post(f"/api/runs/{rid}/resume", json={"action": "approve", "decisions": {"a": "approve"}}, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, flows.BUSY.format("YOLO 합성"))
    assert m["status"] == "waiting"


def test_busy_counts_run_pausing_for_another_run():
    """'도는 실행 1개'(_busy): 학습 큐 · GPU 0 · 먼저 건 실행을 기다리는 실행은 세지 않고, 다른 실행의 단계(기록만인 판정 등)가
    끝나길 잠깐 기다리는 실행(OTHER_RUN)은 센다. 안 세면 그 낮잠(WAIT_S) 동안 새로 건 실행이 앞지른다"""
    busy = lambda **meta: flows.Runs._busy(SimpleNamespace(runs={"x": SimpleNamespace(  # noqa: E731
        meta={"status": "running", "flow": "yolo_synth"} | meta)}), "main")
    assert busy() == "YOLO 합성" and busy(wait=flows.OTHER_RUN) and busy(status="stopping")
    assert not busy(wait="학습 큐가 학습 중") and not busy(wait=flows.AHEAD) and not busy(status="waiting")
    assert not busy(flow="public_docs")  # 조각 22-1: 다른 줄(공공문서는 docs)은 세지 않는다


def test_queue_job_waits_only_for_same_lane():
    """조각 22-1: queue 흐름(합성)의 작업은 같은 줄(main)의 도는 실행만 기다리고, 공공문서(docs 줄)가 돌아도 바로 건다"""
    def start_with(other_flow):
        other = SimpleNamespace(meta={"status": "running", "flow": other_flow, "created": "1"})
        runs = SimpleNamespace(lock=threading.Lock(), runs={"o": other}, jobs=SimpleNamespace(start=lambda name, cfg: "job"))
        napped = []

        def nap(why):
            napped.append(why)
            raise StopIteration

        me = SimpleNamespace(meta={"flow": "yolo_synth", "created": "2"}, runs=runs, _nap=nap, set=lambda **kw: None)
        try:
            return flows.Run._start(me, "zimage_gen", {}, False)
        except StopIteration:
            return napped
    assert start_with("public_docs") == "job"
    assert start_with("sample") == [flows.OTHER_RUN]


@ENGINE
def test_claude_cap(fc, env, monkeypatch):
    """23: claude_max는 사람이 마지막으로 답한 뒤부터 센다(조각 68): 0 -> 첫 가이드에서 실패 "호출 상한" · resumable 거짓 /
    1 -> 거부(사람 답) 뒤 가이드는 다시 부른다"""
    c = fc
    monkeypatch.setitem(flows.FLOWS["sample"], "claude_max", 1)
    rid = go(c)
    assert resume(c, rid, "reject", "다시").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["cap_from"], len(calls(env))) == ("waiting", 1, 2)
    assert cancel(c, rid).status_code == 202
    monkeypatch.setitem(flows.FLOWS["sample"], "claude_max", 0)
    r = start_run(c, **FAST)
    m = wait_run(c, r.json()["id"], "failed")
    assert (m["reason"], m["resumable"], m["node"], len(calls(env))) == ("Claude 호출 상한(0)", False, "guide", 2)


@ENGINE
def test_runs_without_checkpoint(fc, env, monkeypatch, tmp_path):
    """25: (가) 첫 시작에서 흐름 파일 오류(불러오기 · 만들기) -> 고친 뒤 이어 하기 (나) 체크포인트 파일을 지움 -> 승인 ->
    "멈춘 자리가 없습니다" -> 이어 하기 -> 처음부터 돌되 가이드 · 생성은 열쇠로 건너뜀"""
    c = fc
    real, bad = Path(flows.FLOWS["sample"]["graph"]), tmp_path / "graph.py"
    bad.write_text("def build(run:\n", encoding="utf-8")
    monkeypatch.setitem(flows.FLOWS["sample"], "graph", str(bad))
    rid = start_run(c, **FAST).json()["id"]
    m = wait_run(c, rid, "failed")
    assert m["reason"].startswith("흐름 파일 오류: SyntaxError") and m["resumable"] is True
    bad.write_text("def build(run):\n    raise RuntimeError('일부러')\n", encoding="utf-8")  # 불러오기는 되고 만들기가 실패
    assert resume(c, rid, "continue").status_code == 202
    m = wait_run(c, rid, "failed")
    assert (m["reason"], m["resumable"]) == ("흐름 파일 오류: RuntimeError: 일부러", True)
    bad.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")  # 같은 자리에서 고침
    assert resume(c, rid, "continue").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert m["status"] == "waiting", m["reason"]  # 실패한 모듈을 들고 있지 않음
    for p in env.var.glob("checkpoints.sqlite*"):
        p.unlink()
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "failed")
    assert (m["reason"], m["resumable"]) == ("멈춘 자리가 없습니다", True)
    assert resume(c, rid, "continue").status_code == 202
    m = wait_run(c, rid, "waiting")
    assert m["ask"]["attempt"] == 1 and (len(calls(env)), job_count(c), m["claude_calls"]) == (1, 1, 1)


@ENGINE
def test_raw_node_exception_then_continue(fc, env):
    """26: saved.json 자리를 폴더로 -> 승인 -> 실패 "단계 오류" · resumable -> 폴더 지우고 이어 하기 -> 끝, 저장만 다시"""
    c = fc
    rid = go(c)
    folder = runs_of(c).runs[rid].dir / "saved.json"
    folder.mkdir()
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "failed")
    assert m["reason"].startswith("단계 오류: ") and m["resumable"] is True and m["node"] == "save"
    assert [e["data"]["text"] for e in run_events(c, rid) if e["kind"] == "error"] == [m["reason"]]
    folder.rmdir()
    assert resume(c, rid, "continue").status_code == 202
    wait_run(c, rid, "done")
    assert folder.is_file() and (len(calls(env)), job_count(c)) == (1, 1)


def test_start_clears_wait_before_starting_job():
    """조각 18: 앞선 실행 검사를 지나면 같은 잠금 안에서 기다림을 지운다. 작업을 거는 사이 이 실행이 '기다리는 실행'으로
    보이면(세지 않음) 먼저 만든 실행 · 다른 흐름이 같이 건다"""
    seen = []
    meta = {"flow": "yolo_synth", "status": "running", "wait": "학습 큐가 학습 중", "created": "2026-12-16T00:00:01"}
    me = SimpleNamespace(meta=meta)

    def start(name, config):
        seen.append(me.meta.get("wait"))
        return {"id": "j"}

    me.runs = SimpleNamespace(lock=threading.Lock(), runs={"me": me}, jobs=SimpleNamespace(start=start))
    me.set = lambda **kw: meta.update(kw)
    me._nap = lambda why: pytest.fail(f"기다릴 까닭이 없음: {why}")
    assert flows.Run._start(me, "zimage_gen", {}, True) == {"id": "j"}
    assert seen == [None] and meta["wait"] is None
