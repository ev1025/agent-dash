"""합성 탭(조각 7 · 8, 엔진 = 새 엔진 Blender + CC0 인체): 띄워 둔 엔진(run.py --serve) · 최신 요청만 · 초안 · 그림 경로 · 끌기 ·
자연어 수정(Runner.ask) · 쓴 자세 · 묶음. 가짜 엔진(fake_body.py) · 가짜 claude로만 돈다. 실제 Blender는 test_body.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import fake_body
from app.services import job_service as jobs
from app.services import synth_service as synth
from app.services import turn_service as turns
from conftest import (HERE, ORIGIN, app_client, calls, edit_config, job_events, job_of, login, make_session, send, sess,
                      set_ctl, start_job, wait_for, wait_idle, wait_job)
from app.services.turn_service import FIXED_ENV, PASS_ENV, WIN_PASS_ENV, proc_identity

TAB = "a" * 16
VALUES = {"posture": "stand", "seed": 1, "pitch": 20, "dist": 4, "head": 0, "x": 0.5, "y": 0.8, "size": 0.3}  # 처음 값
NOSEED = {k: v for k, v in VALUES.items() if k != "seed"}  # 쓴 자세 · 몸 견주기의 칸(시드는 화면이 시작마다 새로, 조각 18)
JOINTS = {"shoulder_l_0": 30, "shoulder_l_1": 10, "shoulder_l_2": 0, "elbow_l": 45, "knee_r": 20}
FLAT = list(jobs.JOINT_FIELDS)  # 관절 칸 22개(축마다)
ASKED = ["pitch", "dist", "head", "x", "y", "size", *FLAT]  # 자연어 형식의 칸(자세 · 시드 · 배경 · n은 없다)
ANSWER = {"pitch": 30, "dist": 5, "head": 90, "x": 0.5, "y": 0.8, "size": 0.3} | {k: 0 for k in FLAT} | {"shoulder_l_0": 170}
FLOW_DIR = HERE.parents[1] / "workflows" / "yolo_synth"
BWRAP = pytest.mark.skipif(not (shutil.which("bwrap") and os.path.exists("/proc/self/stat")),
                           reason="리눅스 bwrap이 있어야 함(GPU 서버에서 돈다)")


class Fake:
    """가짜 엔진의 동작(ctl.json)과 띄운 기록(starts.jsonl)"""

    def __init__(self, d: Path):
        self.d = d

    def __call__(self, **kw) -> None:
        (self.d / "ctl.json").write_text(json.dumps(kw), encoding="utf-8")

    def starts(self) -> list:
        path = self.d / "starts.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.fixture
def engine(env, tmp_path, monkeypatch):
    """가짜 엔진: 등록표 BODY · BODY_BATCH의 스크립트만 fake_body.py로 바꾸고(칸은 운영 것 그대로) config 세 칸을 채운다"""
    d = tmp_path / "hbm"
    d.mkdir()
    monkeypatch.setattr(jobs, "BODY", jobs.BODY | {"script": str(HERE / "fake_body.py")})
    monkeypatch.setattr(jobs, "BODY_BATCH", jobs.BODY_BATCH | {"script": str(HERE / "fake_body.py")})
    edit_config(env, m3d_python=sys.executable, blender_exe=str(d / "blender"), hbm_blend=str(d / "model.blend"))
    return Fake(d)


@pytest.fixture
def sc(env, engine):
    with app_client(env) as c:
        login(c, env)
        yield c


def preview(c, n: int, tab: str = TAB, values: dict | None = None, prompt: str = "", **more):
    return c.post("/api/synth/preview", headers=ORIGIN,
                  json={"seq": {"tab": tab, "n": n}, "values": VALUES | (values or {}), "prompt": prompt} | more)


def drag(c, n: int, pid, point="right_wrist", xy=(110, 220), values: dict | None = None, **more):
    body = {"seq": {"tab": TAB, "n": n}, "values": VALUES | (values or {}), "prompt": "", "preview": pid, "point": point,
            "xy": list(xy)} | more
    return c.post("/api/synth/drag", json=body, headers=ORIGIN)


def edit(c, text: str = "왼팔을 머리 위로", values: dict | None = None):
    return c.post("/api/synth/edit", json={"text": text, "values": VALUES | filled() | (values or {})}, headers=ORIGIN)


def draft(env) -> dict:
    return json.loads((env.var / "synth" / "body" / "draft.json").read_text(encoding="utf-8"))


def out_dirs(env) -> set:
    return {p.name for p in (env.var / "synth" / "body" / "out").iterdir()}


def answer(env, values: dict | None = None, note="왼팔을 올렸습니다", **ctl) -> None:
    set_ctl(env, structured={"values": ANSWER if values is None else values, "note": note}, **ctl)


def up_png(c, name: str = "bg.png", where: str = "backgrounds"):  # 배경 저장소(조각 34). 영상 배경은 uploads
    return c.post(f"/api/{where}", params={"name": name}, content=b"\x89PNG\r\n\x1a\n",
                  headers={**ORIGIN, "content-type": "application/octet-stream"})


def engine_proc(c):
    return c.app.state.synth.engine.proc


# 초안 · 미리보기 ----------------------------------------------------------------
def test_first_view_and_draft(sc, env, engine):
    assert up_png(sc).status_code == 201
    for name, body in (("u.png", b"\x89PNG\r\n\x1a\n"), ("memo.txt", b"x")):  # 올린 파일은 배경 고르기에 없다(조각 34)
        assert sc.post("/api/uploads", params={"name": name}, content=body,
                       headers={**ORIGIN, "content-type": "application/octet-stream"}).status_code == 201
    d = sc.get("/api/synth").json()
    assert set(d) == {"engine", "fields", "draft", "draft_broken", "backgrounds", "asking", "used", "batch", "lists", "groups"}
    assert d["lists"] == []  # 자세 목록(조각 31)이 없으면 빈 목록
    batch_fields = jobs.BODY_BATCH["fields"]
    grid6 = [f"{k}_{p}" for k in ("pitch", "dist") for p in ("from", "step", "n")]  # 몸 방향은 격자 대신 heads
    assert d["batch"] == {"fields": {k: batch_fields[k] for k in grid6}, "heads": batch_fields["heads"],
                          "scale": batch_fields["scale"], "cond": {k: batch_fields[k] for k in (*jobs.CONDITIONS, *jobs.PERSON)},
                          "gen": {"on": False, "load_s": synth.GEN_LOAD_S, "per_s": synth.GEN_PER_S, "tries": synth.GEN_TRIES,
                                  "bg": [1280, 720], "reload_s": 13, "chunk": 24, "count_max": 10_000}}  # 생성 칸이 없는 설정(조각 10)
    assert list(d["batch"]["cond"]) == ["weather", "time", "camera", "clothes", "gender"]  # 사람 2칸(나이는 키 비율)
    assert synth.GEN_RELOAD_S == 13
    assert (d["engine"], d["asking"], d["draft_broken"]) == (True, False, False)
    assert d["fields"] == next(t for t in sc.get("/api/jobs").json()["tools"] if t["name"] == "body_preview")["fields"]
    assert d["fields"]["posture"]["labels"]["lying_back"] == "누움 · 등대고"  # 자세 이름표(값은 영문)
    assert d["draft"]["values"] == VALUES and d["draft"]["prompt"] == "" and d["draft"]["previews"] == []
    assert [u["name"] for u in d["backgrounds"]] == ["bg.png"]
    assert engine.starts() == [] and engine_proc(sc) is None  # 엔진은 첫 미리보기 때 띄운다
    r = preview(sc, 1, values={"seed": 7, "background": "bg.png"} | JOINTS, prompt="낮 · 맑음")
    assert r.status_code == 200, r.text
    got = r.json()
    assert set(got) == {"id", "status", "result", "reason", "detail"} and (got["status"], got["reason"]) == ("done", None)
    res = got["result"]
    assert res["n"] == 512 and len(res["kp_bg"]) == 17 and res["values"]["elbow_r"] == 10  # 비운 관절은 엔진이 채움
    assert res["values"]["elbow_l"] == 45 and res["values"]["background"] == "bg.png" and "uploads" not in r.text
    assert out_dirs(env) == {got["id"]} and len(got["id"]) == 32
    saved = draft(env)
    assert saved["values"] == VALUES | {"seed": 7, "background": "bg.png"} | JOINTS and saved["prompt"] == "낮 · 맑음"
    assert saved["previews"] == [got["id"]] and saved["updated"]
    with app_client(env) as c2:  # 다시 떠도 초안 · 미리보기가 남는다
        login(c2, env)
        assert c2.get("/api/synth").json()["draft"] == saved and out_dirs(env) == {got["id"]}


def test_fake_preview_result_has_what_the_screen_reads(tmp_path):
    """가짜 엔진 미리보기 결과에 실제 엔진(run.py draw) 결과의 화면 칸이 다 있다(kp_names가 없어 pose.js handles가
    콘솔 TypeError): kp_names · kp3 · camera · 끌 점마다 이름 · 사슬 관절 xy. 실제 꼴은 body_kp.json(실제 엔진 결과)"""
    real = json.loads((HERE.parents[1] / "frontend" / "tests" / "body_kp.json").read_text(encoding="utf-8"))["a"]
    for bg in (None, "/x/bg.png"):
        res = fake_body.draw(VALUES | {"background": bg}, {}, tmp_path / ("bg" if bg else "none"))
        assert set(real) <= set(res) and set(real["camera"]) <= set(res["camera"]), bg
        assert res["kp_names"] == real["kp_names"] and len(res["kp3"]) == len(res["kp"]) == len(res["kp_bg"]) == 17
        assert all(p in res["kp_names"] for p in res["drag"])
        assert all(len(res["joints"][j]["xy"]) == 2 for chain in res["drag"].values() for j in chain)


def test_engine_is_started_once_and_reused(sc, env, engine):
    """띄워 둔 엔진 하나: 미리보기마다 새로 띄우지 않는다. 명령 · 환경 · 작업 폴더는 작업 실행기와 같은 꼴"""
    ids = [preview(sc, n, values={"head": 10 * n}).json() for n in (1, 2, 3)]
    assert [g["status"] for g in ids] == ["done"] * 3 and len({g["result"]["pid"] for g in ids}) == 1
    [start] = engine.starts()
    threads = jobs.BODY["threads"]
    assert start["argv"] == ["--serve", "--blender", str(engine.d / "blender"), "--blend", str(engine.d / "model.blend"),
                             "--threads", str(threads)]
    body = env.var / "synth" / "body"
    assert Path(start["cwd"]).resolve() == (body / "out").resolve()
    e = start["env"]
    assert e["CUDA_VISIBLE_DEVICES"] == "" and e["TMPDIR"] == str(body / "tmp") and e["PYTHONUNBUFFERED"] == "1"
    assert all(e[k] == str(threads) for k in jobs.THREAD_ENV)
    allowed = set(PASS_ENV) | set(WIN_PASS_ENV) | set(FIXED_ENV) | {"TMPDIR", "PYTHONUNBUFFERED", "CUDA_VISIBLE_DEVICES",
                                                                       *jobs.THREAD_ENV}
    assert set(e) <= allowed  # 작업 실행기와 같은 허용 목록(ANTHROPIC_* 등은 넘기지 않음)
    assert sc.app.state.jobs.jobs == {}  # 미리보기는 작업 목록에 생기지 않는다


def test_latest_only_of_ten_at_once(sc, env, engine):
    """최신 요청만: 그리는 중에 같은 탭 순번 2 ~ 10이 거의 동시에 오면 그리던 1과 가장 새 10만 그리고 나머지는 cancelled"""
    engine(delay=1.5)
    out, s = {}, sc.app.state.synth

    def go(n):
        out[n] = s.preview({"tab": TAB, "n": n}, VALUES | {"seed": n}, "")

    threads = [threading.Thread(target=go, args=(n,), daemon=True) for n in range(1, 11)]
    threads[0].start()
    wait_for(lambda: s.engine.busy, what="첫 미리보기")
    for t in threads[1:]:
        t.start()
    for t in threads:
        t.join(30)
    assert [out[n]["status"] for n in range(1, 11)] == ["done"] + ["cancelled"] * 8 + ["done"], out
    assert draft(env)["values"]["seed"] == 10 and out[10]["result"]["values"]["seed"] == 10
    assert out_dirs(env) == {out[1]["id"], out[10]["id"]} and draft(env)["previews"] == [out[1]["id"], out[10]["id"]]


def test_out_of_order_requests_are_dropped(sc, env):
    first = preview(sc, 10, values={"seed": 10}).json()
    assert first["status"] == "done"
    for n in range(1, 10):  # 늦게 온 옛 요청: 엔진에 보내지 않고 취소, 초안도 그대로
        r = preview(sc, n, values={"seed": n})
        assert r.status_code == 200 and r.json() == {"id": None, "status": "cancelled", "result": None, "reason": None,
                                                     "detail": None}, n
    assert preview(sc, 10, values={"seed": 99}).json()["status"] == "cancelled"  # 같은 순번도
    assert out_dirs(env) == {first["id"]} and draft(env)["values"]["seed"] == 10
    other = preview(sc, 1, tab="b" * 16, values={"seed": 3}).json()  # 다른 탭은 도착 순서대로
    assert other["status"] == "done" and draft(env)["values"]["seed"] == 3


def test_preview_time_limit_kills_and_restarts(sc, env, engine, monkeypatch):
    engine(delay=20)
    monkeypatch.setattr(synth, "PREVIEW_S", 0.5)
    got = preview(sc, 1).json()
    assert got["status"] == "failed" and got["reason"] == "미리보기가 0.5초를 넘었습니다" and got["result"] is None
    assert engine_proc(sc) is None and out_dirs(env) == set() and draft(env)["previews"] == []
    engine()
    again = preview(sc, 2).json()
    assert again["status"] == "done" and len(engine.starts()) == 2  # 다음 요청에 다시 띄운다


def test_engine_that_dies_is_started_again(sc, env, engine):
    """답 전에 엔진이 끝나면 한 번 다시 띄워 다시 보낸다. 또 끝나면 실패, 다음 요청에 다시 띄운다"""
    first = preview(sc, 1).json()
    engine(die=True)
    got = preview(sc, 2).json()
    assert (got["status"], got["reason"]) == ("failed", "엔진이 끝났습니다") and got["detail"] == "fake_body: 죽음 흉내"
    assert len(engine.starts()) == 2
    engine()
    again = preview(sc, 3).json()
    assert again["status"] == "done" and again["result"]["pid"] != first["result"]["pid"] and len(engine.starts()) == 3


def test_engine_ending_after_an_error_line_is_restarted_for_the_next_request(sc, env, engine):
    """Blender가 렌더 중 죽음: 그 요청은 엔진 오류, 엔진은 그 뒤 끝난다. 다음 요청은 끝나 가는 엔진에 보내도 다시 띄워 그린다"""
    first = preview(sc, 1).json()
    engine(error_then_die="Blender가 끝났습니다")
    got = preview(sc, 2).json()
    assert (got["status"], got["reason"], got["detail"]) == ("failed", "엔진 오류", "Blender가 끝났습니다")
    engine()
    again = preview(sc, 3).json()
    assert again["status"] == "done", again
    assert again["result"]["pid"] != first["result"]["pid"] and len(engine.starts()) == 2


def test_spawn_error_is_a_failure_not_a_hang(sc, env, engine):
    """띄우기 스레드가 OSError 밖 예외로 끝나도 그 요청은 실패로 돌아오고 다음 요청은 돈다(busy가 남지 않음)"""
    s, out = sc.app.state.synth, {}

    def boom(bwrap, err):
        raise UnicodeEncodeError("utf-8", "x", 0, 1, "흉내")

    s._spawn = boom
    t = threading.Thread(target=lambda: out.update(r=s.preview({"tab": TAB, "n": 1}, VALUES, "")), daemon=True)
    t.start()
    t.join(10)
    del s._spawn
    assert out.get("r", {}).get("reason") == "엔진을 띄우지 못했습니다", out
    assert preview(sc, 2).json()["status"] == "done"


def test_restart_waits_for_the_old_engine(sc, env, engine, monkeypatch):
    """다시 띄울 때는 옛 엔진(끄기 신호가 늦게 들음)이 끝난 뒤 띄운다(Blender 둘이 겹치지 않게)"""
    s, olds, seen = sc.app.state.synth, [], []
    engine(delay=20)
    monkeypatch.setattr(synth, "PREVIEW_S", 0.5)

    def slow_kill(proc, grace, group=False):
        olds.append(proc)
        t = threading.Timer(1, proc.kill)
        t.daemon = True
        t.start()

    monkeypatch.setattr(synth, "kill_proc", slow_kill)
    real = s._spawn
    s._spawn = lambda bwrap, err: seen.append([p.poll() is not None for p in olds]) or real(bwrap, err)
    try:
        assert preview(sc, 1).json()["reason"] == "미리보기가 0.5초를 넘었습니다"
        engine()
        assert preview(sc, 2).json()["status"] == "done"
    finally:
        del s._spawn
    assert seen == [[], [True]]


def test_engine_start_failure(sc, env, engine):
    engine(start_fail=True)
    got = preview(sc, 1).json()
    assert (got["status"], got["reason"]) == ("failed", "엔진을 띄우지 못했습니다") and got["detail"] == "fake_body: 시작 실패 흉내"
    assert engine_proc(sc) is None
    engine()
    assert preview(sc, 2).json()["status"] == "done"


def test_engine_error_line_keeps_engine(sc, env, engine):
    """엔진이 그 줄만 오류(사람이 화면에 없음 · 배경보다 큼 등): 엔진은 그대로, 폴더 · 목록에 남기지 않는다"""
    first = preview(sc, 1).json()
    engine(error="사람이 화면에 없습니다(pitch · dist 확인)")
    got = preview(sc, 2).json()
    assert (got["status"], got["reason"], got["result"]) == ("failed", "엔진 오류", None)
    assert got["detail"] == "사람이 화면에 없습니다(pitch · dist 확인)"
    assert out_dirs(env) == {first["id"]} and draft(env)["previews"] == [first["id"]] and len(engine.starts()) == 1


def test_idle_engine_is_closed(sc, env, engine, monkeypatch):
    monkeypatch.setattr(synth, "IDLE_S", 0.5)
    assert preview(sc, 1).json()["status"] == "done"
    proc = engine_proc(sc)
    wait_for(lambda: proc.poll() is not None and engine_proc(sc) is None, 10, "안 쓰는 엔진 끄기")
    assert preview(sc, 2).json()["status"] == "done" and len(engine.starts()) == 2


def test_engine_ends_with_the_app(env, engine):
    with app_client(env) as c:
        login(c, env)
        assert preview(c, 1).json()["status"] == "done"
        proc = engine_proc(c)
    wait_for(lambda: proc.poll() is not None, 10, "엔진 끝")


def test_missing_bwrap_refuses_to_start_engine(env, engine):
    edit_config(env, bwrap="agent-dash-no-such-bwrap")
    with app_client(env) as c:
        login(c, env)
        r = preview(c, 1)
        assert r.status_code == 503 and "bwrap" in r.json()["detail"]
        assert engine.starts() == []


@BWRAP
def test_engine_runs_in_bwrap_and_outlives_the_request_thread(env, engine):
    """bwrap --die-with-parent는 띄운 스레드에 묶인다: 요청 스레드가 끝난 뒤 다른 스레드의 요청도 같은 엔진을 쓴다
    (가짜 엔진은 bwrap 안에서 띄운 기록을 쓰지 못해 서버 쪽 프로세스로 본다)"""
    edit_config(env, bwrap="bwrap")
    with app_client(env) as c:
        login(c, env)
        s, out, procs = c.app.state.synth, [], []
        for n in (1, 2):  # 요청마다 새 스레드, 끝난 뒤 다음
            t = threading.Thread(target=lambda n=n: out.append(s.preview({"tab": TAB, "n": n}, VALUES, "")))
            t.start()
            t.join(60)
            procs.append(engine_proc(c))
            time.sleep(0.5)  # 그 스레드에 묶였다면 엔진이 끝날 틈
        assert [g["status"] for g in out] == ["done", "done"], out
        assert procs[0] is procs[1] and procs[0].poll() is None
        assert shutil.which("bwrap") in procs[0].args and "--die-with-parent" in procs[0].args


@pytest.mark.parametrize("body", [
    {"values": {"size": 10.1}}, {"values": {"pitch": "14"}}, {"values": {"posture": "fly"}}, {"values": {"posture": None}},
    {"values": {"zz_secret_field": 1}}, {"values": {"background": "zz_secret.png"}}, {"values": {"n": 1024}},
    {"values": {"hbm_blend": "/tmp/zz_secret"}}, {"values": {"seed": 1.5}}, {"values": {"elbow_l": 151}},
    {"values": {"shoulder_r_1": -31}}, {"values": {"elbow_l": None}}, {"values": [1]}, {"values": None},
    {"seq": None}, {"seq": {"tab": TAB}}, {"seq": {"tab": TAB, "n": 0}}, {"seq": {"tab": TAB, "n": "1"}},
    {"seq": {"tab": TAB, "n": True}}, {"seq": {"tab": "zz_secret", "n": 1}}, {"seq": {"tab": TAB, "n": 1, "x": 1}},
    {"seq": [TAB, 1]}, {"prompt": "가" * 2001}, {"prompt": 5}, {"peek": 1}, {"peek": "zz_secret"}, {"peek": None}])
def test_bad_preview_requests_are_400_without_echo(sc, env, engine, body):
    values = body.get("values", {})
    doc = {"seq": {"tab": TAB, "n": 1}, "prompt": "",
           "values": VALUES | values if isinstance(values, dict) else values} | {k: v for k, v in body.items() if k != "values"}
    r = sc.post("/api/synth/preview", json=doc, headers=ORIGIN)
    assert r.status_code == 400 and "zz_secret" not in r.text, r.text  # 받은 값을 문구에 되돌리지 않는다
    assert engine.starts() == [] and not (env.var / "synth" / "body" / "draft.json").exists()


def test_nan_and_infinity_are_400(sc, engine):
    for bad in ("NaN", "Infinity", "1e999"):
        raw = json.dumps({"seq": {"tab": TAB, "n": 1}, "values": VALUES | {"pitch": 0}}).replace('"pitch": 0', f'"pitch": {bad}')
        r = sc.post("/api/synth/preview", content=raw.encode(), headers={**ORIGIN, "content-type": "application/json"})
        assert r.status_code == 400, (bad, r.text)
    assert engine.starts() == []


@pytest.mark.parametrize("bad", ["outside", "..", "a"])
def test_draft_preview_ids_must_look_like_ids(env, engine, tmp_path, bad):
    """초안 미리보기 목록은 id 꼴만 받는다(아니면 깨진 초안): 절대 경로 · '..'을 지우기 대상으로 쓰지 않는다"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"1")
    body = env.var / "synth" / "body"
    body.mkdir(parents=True)
    ids = [str(outside) if bad == "outside" else bad, "b" * 32, "c" * 32, "d" * 32]
    (body / "draft.json").write_text(json.dumps({"values": VALUES, "prompt": "", "previews": ids}), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/synth").json()["draft_broken"] is True
        assert preview(c, 1).json()["status"] == "done"
    assert (outside / "keep.txt").exists() and len(draft(env)["previews"]) == 1


def test_only_recent_previews_are_kept(sc, env, monkeypatch):
    monkeypatch.setattr(synth, "KEEP", 3)
    ids = [preview(sc, n).json()["id"] for n in range(1, 6)]
    assert out_dirs(env) == set(ids[-3:]) and draft(env)["previews"] == ids[-3:]
    stray = env.var / "synth" / "body" / "out" / ("f" * 32)  # 목록에 없는 폴더(그리다 상황판이 죽음)는 다시 뜰 때 지운다
    stray.mkdir()
    with app_client(env):
        pass
    assert out_dirs(env) == set(ids[-3:])


def pins(c, ids):
    return c.post("/api/synth/pins", json={"ids": ids}, headers=ORIGIN)


def test_pinned_previews_outlive_keep(sc, env, monkeypatch):
    """미리보기 고정(서버만, 쓰는 화면 없음): 고정한 미리보기(4개까지)는 새 미리보기가 쌓여도 지우지 않는다. 고정을 풀면 다음
    미리보기 때 지운다. 고정한 미리보기로 묶음을 시작할 수 있다"""
    monkeypatch.setattr(synth, "KEEP", 3)
    first = preview(sc, 1, values=JOINTS).json()["id"]
    r = pins(sc, [first])
    assert (r.status_code, r.json()) == (200, {"pins": [first]}) and draft(env)["pins"] == [first]
    ids = [preview(sc, n).json()["id"] for n in range(2, 7)]
    assert out_dirs(env) == {first, *ids[-3:]} and draft(env)["previews"] == [first, *ids[-3:]]
    assert sc.get("/api/synth").json()["draft"]["pins"] == [first]
    r = batch(sc, filled(), preview_id=first)  # 고정해 둔 자세(지금 미리보기가 아님)
    assert r.status_code == 202, r.text
    wait_job(sc, r.json()["id"])
    assert pins(sc, []).json() == {"pins": []}
    preview(sc, 7)
    assert first not in out_dirs(env) and len(draft(env)["previews"]) == 3


@pytest.mark.parametrize("ids", [None, "x", [5], ["0" * 32], ["../x"], "many"])
def test_pins_refusals(sc, env, ids):
    got = [preview(sc, n).json()["id"] for n in range(1, 6)]
    r = pins(sc, got if ids == "many" else ids)  # 5개는 4개 상한 밖
    assert r.status_code == 400 and r.json()["detail"] == "고정할 수 있는 것은 끝난 미리보기 4개까지입니다"
    assert draft(env).get("pins", []) == []


def test_peek_preview_leaves_draft_and_saved_previews(sc, env, monkeypatch):
    """조각 18 조건 화면: 몸 방향 · 각 · 거리를 눌러 보는 미리보기(peek)는 초안(칸 값 · 프롬프트 · 남긴 미리보기 · 고정)을 바꾸지
    않는다. 그림은 최근 PEEKS개만 남고 다시 뜰 때 지운다. 묶음 시작 · 고정의 기준이 아니다"""
    monkeypatch.setattr(synth, "KEEP", 3)
    pid = preview(sc, 1, values=JOINTS, prompt="낮").json()["id"]
    before = draft(env)
    got = [preview(sc, n, values=JOINTS | {"head": 30 * n}, peek=True).json() for n in range(2, 7)]
    assert [(g["status"], g["result"]["values"]["head"]) for g in got] == [("done", 30 * n) for n in range(2, 7)]
    assert draft(env) == before
    ids = [g["id"] for g in got]
    assert out_dirs(env) == {pid, *ids[-synth.PEEKS:]}
    assert sc.get(f"/api/synth/previews/{ids[-1]}/preview.png").status_code == 200
    assert sc.get(f"/api/synth/previews/{ids[0]}/preview.png").status_code == 404
    assert pins(sc, [ids[-1]]).status_code == 400
    r = batch(sc, filled(), preview_id=ids[-1])
    assert r.status_code == 400 and r.json()["detail"] == "미리보기를 끝낸 뒤 시작합니다"
    assert sc.get("/api/synth").json()["draft"]["previews"] == [pid]
    with app_client(env):
        pass
    assert out_dirs(env) == {pid}


@pytest.mark.parametrize("missing", ["m3d_python", "blender_exe", "hbm_blend"])
def test_no_engine(env, engine, missing):
    edit_config(env, **{missing: None})
    with app_client(env) as c:
        login(c, env)
        d = c.get("/api/synth").json()
        assert (d["engine"], d["fields"], d["batch"], d["draft"]["values"]) == (False, {}, None, VALUES)
        for r in (preview(c, 1), edit(c), batch(c, preview_id="x"), drag(c, 1, "x")):
            assert r.status_code == 503 and r.json()["detail"] == "3D 엔진 설정이 없습니다"
        assert calls(env) == [] and engine.starts() == []


def test_mann3d_alone_is_no_engine_for_the_tab(env, tmp_path):
    """mann3d(m3d_python · m3d_src)만 있으면 작업 칸 도구는 그대로이고 합성 탭은 엔진 없음"""
    edit_config(env, m3d_python=sys.executable, m3d_src=str(tmp_path))
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/synth").json()["engine"] is False
        assert "m3d_preview" in [t["name"] for t in c.get("/api/jobs").json()["tools"]]


# 그림 경로 ----------------------------------------------------------------------
def test_preview_image_route(sc, env, engine):
    pid = preview(sc, 1).json()["id"]
    for name in ("preview.png", "depth.png", "mask.png", "skeleton.png"):
        r = sc.get(f"/api/synth/previews/{pid}/{name}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png", name
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
        assert "attachment" not in r.headers.get("content-disposition", "")
        assert r.content == (env.var / "synth" / "body" / "out" / pid / name).read_bytes()
    out = env.var / "synth" / "body" / "out" / pid
    (out / "page.svg").write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    (out / "note.png").write_bytes(b"\xff\xd8\xff\xe0" + b"\0" * 16)  # 이름은 PNG, 내용은 JPEG
    for name in ("page.svg", "note.png", "result.json", "none.png", "..%2Fdraft.json", "mask_bg.png"):
        assert sc.get(f"/api/synth/previews/{pid}/{name}").status_code == 404, name
    for bad in ("0" * 32, "zz", pid.upper(), "..", "%2e%2e"):
        assert sc.get(f"/api/synth/previews/{bad}/preview.png").status_code == 404, bad
    engine(bad_image=True)
    bad = preview(sc, 2).json()["id"]
    assert sc.get(f"/api/synth/previews/{bad}/preview.png").status_code == 404
    assert not (env.var / "design" / "poses" / "used.jsonl").exists()  # 그림 보기는 '쓴 것'이 아니다


@pytest.mark.skipif(os.name == "nt", reason="링크: 리눅스에서만(GPU 서버에서 돈다)")
def test_preview_image_route_refuses_links(sc, env):
    pid = preview(sc, 1).json()["id"]
    out = env.var / "synth" / "body" / "out" / pid
    (env.var / "secret.png").write_bytes((out / "preview.png").read_bytes())
    (out / "preview.png").unlink()
    os.symlink(env.var / "secret.png", out / "preview.png")
    assert sc.get(f"/api/synth/previews/{pid}/preview.png").status_code == 404


def test_preview_download_records_used_pose(sc, env):
    assert up_png(sc, "공원/bg.png").status_code == 201
    r = preview(sc, 1, values={"background": "공원/bg.png"} | JOINTS)
    pid = r.json()["id"]  # 엔진은 배경 파일 이름만 돌려준다: 상황판이 저장소 기준 이름으로(조각 34, 서버 경로 없이)
    assert r.json()["result"]["values"]["background"] == "공원/bg.png" and "design" not in r.text
    for name in ("preview.png", "depth.png"):  # 한 미리보기에서 여러 파일을 받아도 한 번
        r = sc.get(f"/api/synth/previews/{pid}/{name}?download=1")
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
        assert r.headers["content-type"] == "application/octet-stream"
    [row] = used(env)
    pose = NOSEED | {"background": "공원/bg.png"} | {k: 10 for k in FLAT} | JOINTS  # 비운 관절은 엔진이 실제로 쓴 값
    assert row["values"] == pose and row["kinds"] == {"내려받기": 1} and row["engine"] == "blender_hbm"
    assert row["refs"] == [f"내려받기:{pid}"]


# 끌기 --------------------------------------------------------------------------
def test_drag_converts_to_render_coords_and_updates_draft(sc, env, engine):
    """끌기: 그 미리보기 그림 좌표(배경 px)를 그 결과의 place로 렌더 좌표로 바꾸고, 그 place도 같이 엔진에 보낸다(엔진은 끌기 전
    자리에 그린다). 새 관절 값을 초안에 넣는다"""
    assert up_png(sc).status_code == 201
    s, reqs = sc.app.state.synth, []
    real = s.engine.ask
    s.engine.ask = lambda ticket, spawn, req: reqs.append(req) or real(ticket, spawn, req)
    pid = preview(sc, 1, values={"background": "bg.png"} | JOINTS).json()["id"]
    r = drag(sc, 2, pid, xy=(110, 220), values={"background": "bg.png"} | filled())
    del s.engine.ask
    assert r.status_code == 200, r.text
    assert reqs[-1]["drag"] == {"point": "right_wrist", "xy": [50.0, 100.0], "place": {"k": 2.0, "t": [10.0, 20.0]}}
    got = r.json()
    assert set(got) == {"id", "status", "result", "reason", "detail"} and got["status"] == "done"
    assert got["result"]["dragged"] == {"point": "right_wrist", "xy": [50.0, 100.0], "err": 0.0}  # (110 - 10) ÷ 2 · (220 - 20) ÷ 2
    assert got["result"]["values"]["shoulder_r_0"] == 5.0
    new = draft(env)["values"]
    assert new["shoulder_r_0"] == 5.0 and new["elbow_l"] == 45 and new["background"] == "bg.png"
    assert new == VALUES | {"background": "bg.png"} | {k: 10 for k in FLAT} | JOINTS | {"shoulder_r_0": 5.0}
    assert draft(env)["previews"] == [pid, got["id"]]
    plain = preview(sc, 3).json()["id"]  # 배경 없음: 그림 좌표 = 렌더 좌표
    ten = {k: 10 for k in FLAT}
    assert drag(sc, 4, plain, point="left_knee", xy=(70, 80), values=ten).json()["result"]["dragged"]["xy"] == [70, 80]
    far = drag(sc, 5, plain, xy=(5000, 0), values=ten).json()["result"]  # 범위 밖 자리: 엔진이 범위 끝으로 자른다
    assert far["values"]["shoulder_r_0"] == 180 and draft(env)["values"]["shoulder_r_0"] == 180
    assert preview(sc, 6, values={k: v for k, v in far["values"].items() if v is not None}).json()["status"] == "done"


@pytest.mark.parametrize("change", [{"pitch": 30}, {"head": 90}, {"dist": 5}, {"posture": "sit_chair"},
                                    {"x": 0.4}, {"size": 0.31}, {"elbow_l": 46}, {"knee_r": None}])
def test_drag_values_must_match_the_preview(sc, env, engine, change):
    """끌기는 그 미리보기를 그린 칸 값 그대로일 때만(다른 카메라 · 자세에 그 그림의 좌표를 쓰지 않는다)"""
    pid = preview(sc, 1, values=JOINTS).json()["id"]
    values = {k: v for k, v in (filled() | change).items() if v is not None}
    r = drag(sc, 2, pid, values=values)
    assert r.status_code == 400 and "미리보기" in r.json()["detail"], r.text
    assert draft(env)["previews"] == [pid] and len(engine.starts()) == 1
    assert drag(sc, 3, pid, values=filled()).status_code == 200


@pytest.mark.parametrize("change", [
    {"point": "zz_secret"}, {"point": 5}, {"xy": [1]}, {"xy": [1, "2"]}, {"xy": [1, True]}, {"xy": "1,2"},
    {"xy": [1e9, 0]}, {"preview": "zz_secret"}, {"preview": None}, {"preview": "0" * 32}])
def test_bad_drag_requests_are_400(sc, env, engine, change):
    pid = preview(sc, 1).json()["id"]
    body = {"seq": {"tab": TAB, "n": 2}, "values": VALUES, "prompt": "", "preview": pid, "point": "right_wrist",
            "xy": [10, 10]} | change
    r = sc.post("/api/synth/drag", json=body, headers=ORIGIN)
    assert r.status_code == 400 and "zz_secret" not in r.text, r.text
    assert draft(env)["previews"] == [pid]


def test_drag_nan_is_400(sc, engine):
    pid = preview(sc, 1).json()["id"]
    raw = json.dumps({"seq": {"tab": TAB, "n": 2}, "values": VALUES, "preview": pid, "point": "right_wrist", "xy": [0, 1]})
    r = sc.post("/api/synth/drag", content=raw.replace("[0, 1]", "[NaN, 1]").encode(),
                headers={**ORIGIN, "content-type": "application/json"})
    assert r.status_code == 400


# 묶음(조각 8) --------------------------------------------------------------------
POSE = {k: v for k, v in VALUES.items() if k not in ("pitch", "dist", "head")}  # 묶음의 몸 칸(보기 칸 대신 격자)
GRID = {"heads": ["0", "90"], "pitch_from": 10, "pitch_step": 10, "pitch_n": 2, "dist_from": 4, "dist_step": 1, "dist_n": 1}


def batch(c, config: dict | None = None, preview_id=None, **more):
    body = {"config": POSE | GRID | (config or {}), "preview": preview_id} | more
    return c.post("/api/synth/batch", json=body, headers=ORIGIN)


def filled(extra: dict | None = None) -> dict:
    """미리보기가 실제로 그린 관절(비운 칸 = 가짜 엔진의 10)"""
    return {k: 10 for k in FLAT} | JOINTS | (extra or {})


def test_cond_look_needs_gen(sc):
    r = sc.post("/api/synth/look", json={"config": {"background": "bg.png"}}, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (503, "생성이 꺼져 있습니다")


def test_batch_tool_is_own(sc, env):
    names = [t["name"] for t in sc.get("/api/jobs").json()["tools"]]
    assert "body_preview" in names and "body_batch" not in names
    assert "body_batch" in jobs.tools(sc.app.state.jobs.cfg)
    r = start_job(sc, "body_batch", **POSE, **GRID)
    assert r.status_code == 400 and r.json()["detail"] == "이 도구는 합성 화면에서만 시작합니다"
    assert sc.app.state.jobs.jobs == {}


def test_batch_route_runs_fake_batch_and_records_used_pose(sc, env):
    pid = preview(sc, 1, values=JOINTS).json()["id"]
    r = batch(sc, filled(), preview_id=pid)
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    m = wait_job(sc, jid)
    assert (m["status"], m["tool"], m["gpu"], m["threads"]) == ("done", "body_batch", False, jobs.BODY["threads"])
    sent = json.loads((env.var / "jobs" / jid / "job.json").read_bytes())
    cfg = sc.app.state.jobs.cfg
    assert sent == jobs.check_fields(jobs.BODY_BATCH, POSE | GRID | filled(), env.var / "uploads") | {
        "blender_exe": cfg["blender_exe"], "hbm_blend": cfg["hbm_blend"], "threads": jobs.BODY["threads"]}
    assert sent["n"] == 1024
    d = sc.get(f"/api/jobs/{jid}").json()
    assert (d["job"]["progress"], d["job"]["msg"]) == (1, "4/4")
    [res] = [e["data"]["result"] for e in job_events(sc, jid) if e["kind"] == "result"]
    assert res["count"] == 4 and res["files"]["depth"] == 4
    img = sc.get(f"/api/jobs/{jid}/image/sheet.png")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    [row] = used(env)  # 양산 확정 1회, 값 = 카드가 보인 미리보기가 그린 값(보기 칸 포함)
    assert row["values"] == NOSEED | filled() and row["kinds"] == {"양산": 1} and row["refs"] == [f"양산:{jid}"]
    for n in range(2, 6):  # 미리보기 자동 지우기는 묶음 작업을 건드리지 않는다
        preview(sc, n)
    assert jid in sc.app.state.jobs.jobs and used(env)[0]["count"] == 1


@pytest.mark.parametrize("change", [
    {"config": {"heads": []}}, {"config": {"heads": ["360"]}}, {"config": {"heads": ["15.5"]}}, {"config": {"heads": ["-5"]}},
    {"config": {"pitch_n": 25}}, {"config": {"scale": 0.4}}, {"config": {"dist_step": 0}},
    {"config": {"zz_secret_field": 1}}, {"config": {"pitch": 14}}, {"config": {"hbm_blend": "/tmp/zz_secret"}},
    {"config": {"background": "zz_secret.png"}}, {"config": None}, {"preview": None}, {"preview": "zz_secret"},
    {"preview": 5}])
def test_batch_refusals_make_no_job(sc, env, change):
    pid = preview(sc, 1).json()["id"]
    body = {"config": POSE | GRID | filled({k: 10 for k in JOINTS}), "preview": pid}
    for k, v in change.items():
        body[k] = body[k] | v if k == "config" and v is not None else v
    r = sc.post("/api/synth/batch", json=body, headers=ORIGIN)
    assert r.status_code == 400 and "zz_secret" not in r.text, r.text
    assert sc.app.state.jobs.jobs == {} and not (env.var / "design" / "poses" / "used.jsonl").exists()


def test_batch_needs_a_finished_synth_preview(sc, env, engine):
    other = start_job(sc, "body_preview").json()["id"]  # 작업 칸 미리보기 · 실패한 미리보기 · 모르는 id
    wait_job(sc, other)
    engine(error="사람이 화면에 없습니다")
    failed = preview(sc, 1).json()["id"]
    for pid in (other, failed, "0" * 32):
        r = batch(sc, filled(), preview_id=pid)
        assert r.status_code == 400 and r.json()["detail"] == "미리보기를 끝낸 뒤 시작합니다"
    assert set(sc.app.state.jobs.jobs) == {other}


@pytest.mark.parametrize("change", [{"posture": "sit_chair"}, {"x": 0.4}, {"size": 0.31}, {"elbow_l": 46},
                                    {"background": "bg.png"}], ids=["posture", "x", "size", "joint", "background"])
def test_batch_body_must_match_the_preview(sc, env, change):
    assert up_png(sc).status_code == 201
    pid = preview(sc, 1, values=JOINTS).json()["id"]
    r = batch(sc, filled() | change, preview_id=pid)
    assert r.status_code == 400 and "미리보기" in r.json()["detail"], r.text
    assert sc.app.state.jobs.jobs == {} and not (env.var / "design" / "poses" / "used.jsonl").exists()


def test_batch_takes_the_seed_the_screen_draws(sc, env):
    """조각 18: 시드 칸이 없고 화면이 시작마다 새로 정한다. 몸 견주기 · 쓴 자세에는 시드를 넣지 않는다(같은 자세는 한 줄)"""
    pid = preview(sc, 1, values=JOINTS).json()["id"]
    for i, seed in enumerate((99, 12345)):
        r = batch(sc, filled() | {"seed": seed}, preview_id=pid)
        assert r.status_code == 202, r.text
        wait_job(sc, r.json()["id"])
        assert json.loads((env.var / "jobs" / r.json()["id"] / "job.json").read_bytes())["seed"] == seed
        [row] = used(env)
        assert row["values"] == NOSEED | filled() and row["count"] == i + 1


def test_batch_body_must_take_the_joints_the_engine_filled(sc, env):
    """비워 보낸 관절은 엔진이 실제로 쓴 값(결과 values)과 견준다: 화면이 그 값으로 채워 보내야 받는다"""
    pid = preview(sc, 1).json()["id"]
    assert batch(sc, preview_id=pid).status_code == 400  # 빈 칸(자세 기본값)은 다른 몸으로 본다
    r = batch(sc, {k: 10 for k in FLAT}, preview_id=pid)
    assert r.status_code == 202, r.text
    wait_job(sc, r.json()["id"])


# 자연어 수정 --------------------------------------------------------------------
def test_edit_changes_values_and_draft(sc, env):
    answer(env)
    r = edit(sc, values={"posture": "sit_chair"})
    assert r.status_code == 200, r.text
    assert r.json() == {"values": VALUES | JOINTS | {"posture": "sit_chair"} | ANSWER, "note": "왼팔을 올렸습니다"}
    assert draft(env)["values"] == r.json()["values"] == sc.get("/api/synth").json()["draft"]["values"]
    assert sc.get("/api/synth").json()["asking"] is False and len(calls(env)) == 1
    [call] = calls(env)
    argv = call["argv"]
    assert argv[0] == "-p" and argv[argv.index("--tools") + 1] == "" and argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--permission-prompts") + 1] == "none" and "--strict-mcp-config" in argv
    assert not {"--permission-mode", "--resume", "--session-id", "--append-system-prompt-file"} & set(argv)
    assert Path(argv[argv.index("--settings") + 1]) == turns.SETTINGS
    assert Path(call["cwd"]).resolve() == FLOW_DIR.resolve()
    assert set(call["env"]) <= set(PASS_ENV) | set(WIN_PASS_ENV) | set(FIXED_ENV)
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    inner = schema["properties"]["values"]
    assert schema["required"] == ["values", "note"] and schema["additionalProperties"] is False
    assert list(inner["properties"]) == inner["required"] == ASKED and inner["additionalProperties"] is False
    assert inner["properties"]["shoulder_l_1"] == {"type": "number", "minimum": -30, "maximum": 180}
    assert inner["properties"]["head"] == {"type": "number", "minimum": 0, "maximum": 360}
    assert schema["properties"]["note"] == {"type": "string", "maxLength": 200}
    stdin = call["stdin"]
    assert "왼팔을 머리 위로" in stdin and '"elbow_l": 45' in stdin and '"pitch": 20' in stdin
    assert "앉음 · 의자" in stdin and "-30 ~ 180" in stdin and "왼쪽 어깨 벌림" in stdin  # 자세 이름 · 칸 뜻 · 범위
    assert "굽힘" in stdin and "금지" not in stdin and "0.05 ~ 10" in stdin and "누운 면" not in stdin and "preset" not in stdin and "틀" not in stdin.replace("비틀기", "")
    assert not (env.var / "ask.json").exists() and (env.var / "ask.stderr.log").exists()


def test_edit_needs_filled_joints(sc, env):
    """관절 칸이 비어 있으면(자세를 막 바꿔 엔진이 아직 안 채움) 자연어 수정을 받지 않는다: Claude가 자세 기본값을 모른다"""
    answer(env)
    r = sc.post("/api/synth/edit", json={"text": "왼팔 조금 더", "values": VALUES | JOINTS}, headers=ORIGIN)
    assert r.status_code == 400 and "관절" in r.json()["detail"], r.text
    assert calls(env) == []


def test_long_note_is_cut(sc, env):
    answer(env, note="가" * 500)
    assert edit(sc).json()["note"] == "가" * 200


BAD_ANSWERS = [
    ({"structured": {"values": ANSWER | {"elbow_l": 999}, "note": "x"}}, "형식"),  # 범위 밖
    ({"structured": {"values": ANSWER | {"seed": 5}, "note": "x"}}, "형식"),  # 형식에 없는 칸(시드 · 자세를 바꿀 길 없음)
    ({"structured": {"values": ANSWER | {"posture": "sit_floor"}, "note": "x"}}, "형식"),
    ({"structured": {"values": ANSWER | {"background": "x.png"}, "note": "x"}}, "형식"),
    ({"structured": {"values": {k: v for k, v in ANSWER.items() if k != "dist"}, "note": "x"}}, "형식"),  # 빠진 칸
    ({"structured": {"values": ANSWER | {"pitch": "20"}, "note": "x"}}, "형식"),
    ({"structured": {"values": ANSWER | {"knee_l": None}, "note": "x"}}, "형식"),
    ({"structured": {"values": ANSWER, "note": 5}}, "형식"),
    ({"structured": {"values": ANSWER, "note": "x", "more": 1}}, "형식"),
    ({"structured": [1, 2]}, "형식"),
    ({}, "형식"),  # structured_output 없음
    ({"structured": {"values": ANSWER, "note": "x"}, "calls": [{"name": "Bash", "input": {"command": "ls"}}]}, "도구 호출"),
    ({"structured": {"values": ANSWER, "note": "x"}, "mode": "api_key"}, "인증 출처"),
    ({"structured": {"values": ANSWER, "note": "x"}, "mode": "fable"}, "모델이 지정과 다릅니다"),
    ({"structured": {"values": ANSWER, "note": "x"}, "perm_mode": "auto"}, "권한 모드가 지정과 다릅니다"),
    ({"structured": {"values": ANSWER, "note": "x"}, "mode": "no_init"}, "시작 이벤트 없이"),
    ({"structured": {"values": ANSWER, "note": "x"}, "mode": "bad_sid"}, "대화 ID"),
    ({"structured": {"values": ANSWER, "note": "x"}, "mode": "error"}, "종료 코드 2"),
    ({"structured": {"values": ANSWER, "note": "x"}, "init_tools": ["Bash"]}, "시작 이벤트에 도구"),
    ({"structured": {"values": ANSWER, "note": "x"}, "init_tools": ["StructuredOutput", "mcp__x__y"]}, "시작 이벤트에 도구"),
    ({"structured": {"values": ANSWER, "note": "x"},  # 형식 답 도구가 부르지 않은 도구 결과
      "raw": ['{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_x"}]}}']}, "도구 호출"),
]


@pytest.mark.parametrize("ctl,word", BAD_ANSWERS, ids=[str(i) for i in range(len(BAD_ANSWERS))])
def test_edit_refuses_bad_answers(sc, env, ctl, word):
    preview(sc, 1)  # 초안을 만들어 둔다
    before = draft(env)
    set_ctl(env, **ctl)
    r = edit(sc)
    assert r.status_code == 502 and word in r.json()["detail"], r.text
    assert draft(env) == before and sc.get("/api/synth").json()["asking"] is False
    assert not (env.var / "ask.json").exists()


@pytest.mark.parametrize("text,values", [("", {}), ("   ", {}), ("가" * 501, {}), (5, {}), ("x", {"size": 9}),
                                         ("x", {"zz_secret": 1}), ("x", {"n": 512})])
def test_bad_edit_requests_are_400_without_asking(sc, env, text, values):
    answer(env)
    r = sc.post("/api/synth/edit", json={"text": text, "values": VALUES | values}, headers=ORIGIN)
    assert r.status_code == 400 and "zz_secret" not in r.text
    assert calls(env) == []


# 한도 ---------------------------------------------------------------------------
def test_edit_has_no_daily_cap(env, engine):
    """하루 턴 수 상한은 없다. 예전 config의 daily_turn_limit 칸은 무시하고 하루 수 기록도 만들지 않는다"""
    edit_config(env, daily_turn_limit=1)
    with app_client(env) as c:
        login(c, env)
        answer(env)
        assert edit(c).status_code == 200 and edit(c).status_code == 200
        sid = make_session(c)
        assert send(c, sid).status_code == 202
        wait_idle(c, sid)
    assert len(calls(env)) == 3 and not (env.var / "usage.json").exists()


def test_edit_runs_while_session_turns_run(sc, env):
    answer(env)
    a, b = make_session(sc), make_session(sc)
    for sid in (a, b):
        sess(sc, sid).meta["status"] = "running"
    assert edit(sc).status_code == 200 and len(calls(env)) == 1  # 동시 턴 상한 없음


def test_running_edit_is_one_at_a_time_and_times_out(sc, env, monkeypatch):
    monkeypatch.setattr(turns, "ASK_S", 3)
    answer(env, mode="hang")  # 시작 이벤트 전에 멈춰 있는 claude
    out, t0 = {}, time.monotonic()
    t = threading.Thread(target=lambda: out.update(r=edit(sc)), daemon=True)  # 시험이 실패해도 끝낼 수 있게
    t.start()
    wait_for(lambda: (env.var / "ask.json").exists(), what="ask 실행")
    mark = json.loads((env.var / "ask.json").read_text(encoding="utf-8"))
    assert set(mark) == {"pid", "start", "cmd"} and type(mark["pid"]) is int
    assert sc.get("/api/synth").json()["asking"] is True
    r = edit(sc)
    assert r.status_code == 409 and "이미 도는 중" in r.json()["detail"]  # 한 번에 1개
    a, b = make_session(sc), make_session(sc)
    for sid in (a, b):  # 수정이 도는 동안에도 세션 턴은 막지 않는다
        assert send(sc, sid).status_code == 202
        wait_for(lambda: sess(sc, sid).proc is not None, what="세션 턴 실행")
    t.join(30)
    assert out["r"].status_code == 502 and "3초를 넘었습니다" in out["r"].json()["detail"]
    assert time.monotonic() - t0 < 20 and not (env.var / "ask.json").exists()
    assert sc.get("/api/synth").json()["asking"] is False
    for sid in (a, b):
        sc.post(f"/api/sessions/{sid}/stop", headers=ORIGIN)
        wait_idle(sc, sid)
    assert len(calls(env)) == 3  # 수정 1 + 세션 턴 2


def test_edit_needs_login(sc, env):
    answer(env, logged_in=False)
    r = edit(sc)
    assert r.status_code == 503 and "로그인" in r.json()["detail"]
    assert [c["argv"] for c in calls(env)] == []


def test_edit_refused_when_settings_file_is_broken(sc, env, monkeypatch, tmp_path):
    bad = tmp_path / "claude_settings.json"
    bad.write_text("{", encoding="utf-8")
    monkeypatch.setattr(turns, "SETTINGS", bad)
    answer(env)
    assert edit(sc).status_code == 503 and calls(env) == []


def test_leftover_ask_file_is_cleared_on_start(env, engine):
    (env.var / "ask.json").write_text(json.dumps({"pid": 2**22 + 7, "start": "1", "cmd": "x"}), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        assert not (env.var / "ask.json").exists() and c.get("/api/synth").json()["asking"] is False


@pytest.mark.skipif(not os.path.exists("/proc/self/stat"), reason="리눅스 /proc가 있어야 함(GPU 서버에서 돈다)")
def test_restart_kills_only_own_leftover_ask(env, engine):
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    own, other = subprocess.Popen(sleeper), subprocess.Popen(sleeper)
    try:
        for proc, cmd, alive in ((other, "다른 명령줄", True), (own, None, False)):
            start, real_cmd = proc_identity(proc.pid)
            (env.var / "ask.json").write_text(json.dumps({"pid": proc.pid, "start": start, "cmd": cmd or real_cmd}),
                                              encoding="utf-8")
            with app_client(env):
                pass
            assert not (env.var / "ask.json").exists()
            if alive:
                assert proc.poll() is None
            else:
                assert proc.wait(5) is not None
    finally:
        for proc in (own, other):
            proc.kill()
            proc.wait()


# 쓴 자세(내려받기 · 양산 확정 · 승인 저장을 하면 그 값을 자동으로 남긴다) ----------------------------------------
def used(env) -> list[dict]:
    return [json.loads(line) for line in
            (env.var / "design" / "poses" / "used.jsonl").read_text(encoding="utf-8").splitlines()]


def test_job_download_records_used_pose(sc, env):
    """작업 칸에서 띄운 body_preview의 결과를 받으면 그 작업이 그린 자세(결과 values)를 남긴다"""
    jid = start_job(sc, "body_preview", seed=5, **JOINTS).json()["id"]
    assert wait_job(sc, jid)["status"] == "done"
    assert sc.get(f"/api/jobs/{jid}/image/preview.png").status_code == 200  # 그림 보기는 '쓴 것'이 아니다
    assert not (env.var / "design" / "poses" / "used.jsonl").exists() and sc.get("/api/synth").json()["used"] == []
    for name in ("preview.png", "depth.png"):
        assert sc.get(f"/api/jobs/{jid}/files/{name}").status_code == 200
    [one] = used(env)
    assert one["values"] == NOSEED | filled() and one["count"] == 1 and one["kinds"] == {"내려받기": 1}
    assert "n" not in one["values"] and "hbm_blend" not in one["values"] and "background" not in one["values"]
    got = sc.get("/api/synth").json()["used"]
    assert [u["count"] for u in got] == [1] and "seed" not in got[0]["values"]
    assert set(got[0]) == {"id", "star", "values", "count", "kinds", "first", "last"}
    sample = start_job(sc, "sample_count", n=1, delay=0).json()["id"]  # 합성 도구가 아닌 작업의 내려받기는 남기지 않는다
    wait_job(sc, sample)
    (env.var / "jobs" / sample / "out" / "a.txt").write_bytes(b"1")
    assert sc.get(f"/api/jobs/{sample}/files/a.txt").status_code == 200
    assert len(used(env)) == 1


def test_used_pose_kinds_and_limits(sc, env, monkeypatch):
    s = sc.app.state.synth
    s.use(VALUES, "양산", "batch1")
    s.use(VALUES, "양산", "batch1")  # 같은 일 · 같은 대상은 한 번
    s.use(VALUES | {"elbow_l": None}, "승인", "run1")  # 빈 칸은 값에 넣지 않는다(같은 자세)
    [row] = used(env)
    assert row["count"] == 2 and row["kinds"] == {"양산": 1, "승인": 1} and row["values"] == VALUES
    with pytest.raises(ValueError):
        s.use(VALUES, "아무거나", "x")
    path = env.var / "design" / "poses" / "used.jsonl"
    path.write_bytes(path.read_bytes() + b'{"values": [1]}\nnot json\n')  # 깨진 줄은 건너뛰고 다음 저장이 지운다
    monkeypatch.setattr(synth, "USED_MAX", 2)
    for seed in (2, 3):
        s.use(VALUES | {"seed": seed}, "내려받기", f"j{seed}")
    assert [r["values"]["seed"] for r in used(env)] == [3, 2]


WORK, OTHER = "a" * 32, "b" * 32


def keep(c, values, wid=WORK):
    return c.post("/api/synth/save", json={"id": wid, "values": values}, headers=ORIGIN)


def test_save_keeps_one_row_per_work(sc, env):
    """작업 하나 = 줄 하나(다시 저장하면 바뀜, values null이면 지움)"""
    up_png(sc, "공원/bg.png")
    assert keep(sc, VALUES | {"head": 10}).status_code == 200
    assert keep(sc, VALUES | {"head": 20, "background": "공원/bg.png"}).status_code == 200
    assert keep(sc, VALUES | {"head": 30}, OTHER).status_code == 200
    got = sc.get("/api/synth").json()["used"]
    assert [(u["work"], u["count"], u["values"]["head"]) for u in got] == [(OTHER, 0, 30), (WORK, 0, 20)]
    assert got[1]["values"] == NOSEED | {"head": 20, "background": "공원/bg.png"}  # 시드는 넣지 않고 배경은 저장소 기준 이름만
    assert keep(sc, None).status_code == 200
    assert [u["work"] for u in sc.get("/api/synth").json()["used"]] == [OTHER]


def mark(c, rid, star):
    return c.post("/api/synth/used", json={"id": rid, "star": star}, headers=ORIGIN)


def test_star_and_delete_poses(sc, env, monkeypatch):
    """쓴 줄 · 저장만 한 줄 모두. 만든 시간과 즐겨찾기는 이어서 저장해도 그대로"""
    s = sc.app.state.synth
    s.use(VALUES | {"head": 5}, "양산", "batch1")
    stamps = iter(f"2026-12-17T00:00:0{i}+00:00" for i in range(9))
    monkeypatch.setattr(synth, "now_iso", lambda: next(stamps))
    assert keep(sc, VALUES | {"head": 10}).status_code == 200
    work, used_row = sc.get("/api/synth").json()["used"]
    assert [work["star"], used_row["star"], work["id"] != used_row["id"]] == [False, False, True]
    r = mark(sc, work["id"], True)
    assert r.status_code == 200 and [u["star"] for u in r.json()["used"]] == [True, False]
    assert keep(sc, VALUES | {"head": 20}).status_code == 200
    again = sc.get("/api/synth").json()["used"][0]
    assert (again["star"], again["first"], again["last"], again["values"]["head"]) == (True, work["first"], "2026-12-17T00:00:01+00:00", 20)
    assert mark(sc, work["id"], True).status_code == 404  # 그새 값이 바뀐 줄
    monkeypatch.setattr(synth, "USED_MAX", 1)  # 오래된 줄을 버려도 즐겨찾기는 남긴다
    s.use(VALUES | {"head": 40}, "양산", "batch2")
    assert [u["values"]["head"] for u in sc.get("/api/synth").json()["used"]] == [40, 20]
    assert mark(sc, again["id"], False).json()["used"][0]["values"]["head"] == 40
    last = sc.get("/api/synth").json()["used"]
    assert len(last) == 1 and mark(sc, last[0]["id"], None).json() == {"used": []} and used(env) == []
    for bad in ({}, {"id": 3, "star": True}, {"id": last[0]["id"], "star": "x"}, {"id": last[0]["id"]}):
        assert sc.post("/api/synth/used", json=bad, headers=ORIGIN).status_code == 400, bad


def test_save_leaves_really_used_rows(sc, env):
    """실제로 쓴 줄(내려받기 · 양산 · 승인)은 고치지도 지우지도 않고, 같은 값이면 한 줄"""
    keep(sc, VALUES)
    sc.app.state.synth.use(NOSEED, "양산", "j1")  # 저장해 둔 자세로 시작: 그 줄이 쓴 줄이 된다
    [row] = sc.get("/api/synth").json()["used"]
    assert (row["count"], "work" in row) == (1, False)
    keep(sc, VALUES)  # 같은 값
    keep(sc, None)
    assert [r["count"] for r in used(env)] == [1]
    keep(sc, VALUES | {"head": 50})
    assert [(r["count"], r["values"]["head"]) for r in used(env)] == [(0, 50), (1, VALUES["head"])]


def test_used_rows_keep_a_picture_of_the_pose(sc, env):
    """쓴 자세 줄마다 그 자세 미리보기의 깊이 그림 한 장(미리보기를 지워도
    남고, 줄이 없어지거나 값이 바뀌면 지움)"""
    up_png(sc)
    shots = env.var / "design" / "poses" / "used"
    rows = lambda: sc.get("/api/synth").json()["used"]  # noqa: E731
    files = lambda: sorted(p.stem for p in shots.iterdir())  # noqa: E731
    got = preview(sc, 1, values={"background": "bg.png"} | JOINTS).json()
    pose = {k: v for k, v in got["result"]["values"].items() if k in jobs.BODY["fields"] and v is not None}
    assert keep(sc, pose).status_code == 200  # 미리보기가 끝난 자세를 저장
    [row] = rows()
    assert row["box"] == [100, 200, 200, 400] and re.fullmatch("[0-9a-f]{40}", row["shot"]) and files() == [row["shot"]]
    r = sc.get(f"/api/synth/used/{row['shot']}.png")
    assert (r.status_code, r.headers["content-type"], r.content) == (
        200, "image/png", (env.var / "synth" / "body" / "out" / got["id"] / "depth.png").read_bytes())
    for i in range(2, 6):  # 미리보기는 최근 3개만 남는다
        preview(sc, i, values={"head": i})
    assert keep(sc, pose).status_code == 200  # 같은 값으로 다시 저장
    assert rows()[0]["shot"] == row["shot"] and files() == [row["shot"]]
    sc.app.state.synth.use({k: v for k, v in pose.items() if k != "seed"}, "양산", "j1")  # 쓴 줄이 되어도 그대로
    assert (rows()[0]["count"], rows()[0]["shot"]) == (1, row["shot"])
    later = pose | {"head": 77}
    assert keep(sc, later).status_code == 200 and "shot" not in rows()[0]  # 아직 미리보기가 없는 값
    preview(sc, 9, values={k: v for k, v in later.items()})  # 그 자세의 미리보기가 끝나면 붙는다
    assert len(files()) == 2 and rows()[0]["shot"] in files()
    assert keep(sc, None).status_code == 200 and files() == [row["shot"]]
    for bad in ("0" * 40, "zz", row["shot"].upper(), "..%2fdraft"):
        assert sc.get(f"/api/synth/used/{bad}.png").status_code == 404, bad


@pytest.mark.parametrize("wid, values", [("zz_secret", {}), (None, {}), ("A" * 32, {}), (WORK, {"zz_secret_field": 1}), (WORK, 5),
                                         (WORK, {"posture": "zz_secret"}), (WORK, VALUES | {"n": 512}), (WORK, VALUES | {"background": "zz_secret.png"})])
def test_save_refuses_bad_bodies(sc, env, wid, values):
    r = keep(sc, values, wid)
    assert r.status_code == 400 and "zz_secret" not in r.text
    assert sc.get("/api/synth").json()["used"] == []


def test_save_reports_a_broken_list(sc, env):
    """목록을 읽지 못하면(그 자리에 폴더) 덮어쓰지 않고 까닭을 알린다"""
    (env.var / "design" / "poses" / "used.jsonl").mkdir()
    r = keep(sc, VALUES)
    assert (r.status_code, r.json()["detail"]) == (500, "자세를 저장하지 못했습니다")


def test_old_mann3d_records_are_left_alone(env, engine):
    """예전 mann3d 초안 · 쓴 자세(var/synth/ 바로 아래)는 새 엔진이 읽지도 지우지도 않는다"""
    old = env.var / "synth"
    old.mkdir()
    (old / "draft.json").write_text(json.dumps({"values": {"preset": "100"}, "prompt": "", "previews": []}), encoding="utf-8")
    (old / "used.jsonl").write_text(json.dumps({"values": {"preset": "100"}, "count": 1, "kinds": {}, "refs": [],
                                                "first": "x", "last": "x"}) + "\n", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in old.iterdir() if p.is_file()}
    with app_client(env) as c:
        login(c, env)
        d = c.get("/api/synth").json()
        assert d["draft"]["values"] == VALUES and d["used"] == [] and d["draft_broken"] is False
        preview(c, 1)
        c.app.state.synth.use(VALUES, "승인", "r")
    assert {p.name: p.read_bytes() for p in old.iterdir() if p.is_file()} == before


def test_used_pose_failures_do_not_block_download_or_view(sc, env):
    pid = preview(sc, 1, values=JOINTS).json()["id"]
    tmp, path = env.var / "design" / "poses" / "used.tmp", env.var / "design" / "poses" / "used.jsonl"
    tmp.mkdir()  # 임시 파일 자리에 폴더: 쓰기 실패
    assert sc.get(f"/api/synth/previews/{pid}/preview.png?download=1").status_code == 200
    tmp.rmdir()
    path.mkdir()  # 기록 자리에 폴더: 읽기 실패
    r = sc.get("/api/synth")
    assert r.status_code == 200 and r.json()["used"] == []
    assert sc.get(f"/api/synth/previews/{pid}/depth.png?download=1").status_code == 200
    path.rmdir()
    assert sc.get(f"/api/synth/previews/{pid}/preview.png?download=1").status_code == 200
    [row] = used(env)
    assert row["kinds"] == {"내려받기": 1} and row["count"] == 1


def test_failed_job_download_is_not_a_used_pose(sc, env, engine):
    engine(rc=2)
    jid = start_job(sc, "body_preview").json()["id"]
    assert wait_job(sc, jid)["status"] == "failed"
    out = env.var / "jobs" / jid / "out"
    (out / "preview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    assert sc.get(f"/api/jobs/{jid}/files/preview.png").status_code == 200
    assert not (env.var / "design" / "poses" / "used.jsonl").exists()


def test_pose_lists(sc, env, monkeypatch):
    """조각 31 자세 목록: 목록을 고른 채 저장하면
    그 목록의 줄(같은 값도 목록마다 따로, 같은 목록 · 같은 값은 한 줄). 목록 줄은 오래돼도 자르지 않는다. 순서는 lists.json"""
    names = lambda: sc.get("/api/synth").json()["lists"]  # noqa: E731  장 수는 화면이 줄에서 센다
    new = lambda name: sc.post("/api/synth/lists", json={"name": name}, headers=ORIGIN)  # noqa: E731
    order = lambda ns: sc.post("/api/synth/lists/order", json={"names": ns}, headers=ORIGIN)  # noqa: E731
    save = lambda wid, lst: sc.post("/api/synth/save", json={"id": wid, "values": VALUES, "list": lst}, headers=ORIGIN)  # noqa: E731
    assert new("set_예시").json() == {"lists": ["set_예시"]}
    assert new("b").status_code == 200 and new("set_예시").status_code == 409
    for bad in ("", ".x", "a/b", "가" * 61, 5, None):
        assert new(bad).status_code == 400, bad
    assert save(WORK, "set_예시").status_code == 200 and save(OTHER, None).status_code == 200
    for bad in ("없음", 5, "../x"):
        assert save("c" * 32, bad).status_code == 400, bad
    assert save("c" * 32, "set_예시").status_code == 200  # 같은 목록에 같은 값이 있으면 새 줄 없음
    got = sc.get("/api/synth").json()["used"]
    assert [(u["work"], u.get("list")) for u in got] == [(OTHER, None), (WORK, "set_예시")] and got[0]["id"] != got[1]["id"]
    assert names() == ["set_예시", "b"] and order(["b", "set_예시"]).json() == {"lists": ["b", "set_예시"]}
    for bad in (["b"], ["b", "b"], ["b", "set_예시", "x"], "b", None, [1, 2]):
        assert order(bad).status_code == 400, bad
    assert names() == ["b", "set_예시"]
    assert mark(sc, got[1]["id"], True).json()["used"][1]["star"] is True  # 목록 줄의 id로 고른다
    monkeypatch.setattr(synth, "USED_MAX", 1)
    for head in (1, 2):
        sc.app.state.synth.use(NOSEED | {"head": head}, "양산", f"j{head}")
    assert mark(sc, got[1]["id"], False).status_code == 200
    assert [(u["values"]["head"], u.get("list")) for u in sc.get("/api/synth").json()["used"]] == [(2, None), (0, "set_예시")]
    body = env.var / "design" / "poses"  # 자세 기록 · 목록(조각 34)
    with (body / "used.jsonl").open("a", encoding="utf-8") as f:  # 목록 이름이 규칙 밖인 줄은 건너뛴다
        f.write(json.dumps(used(env)[0] | {"list": "../x"}) + "\n")
    assert len(sc.get("/api/synth").json()["used"]) == 2
    for broken in (None, "{", "5"):  # lists.json이 없거나 깨져도 줄에 있는 목록은 보인다(빈 목록은 없어짐)
        (body / "lists.json").unlink() if broken is None else (body / "lists.json").write_text(broken, encoding="utf-8")
        assert names() == ["set_예시"], broken
    assert new("b").status_code == 200 and names() == ["set_예시", "b"]


def test_bg_folder_all_listed(sc, env):
    """배경 폴더째 올리기: 올린 그림이 200장을 넘어도 배경 고르기에 다 보인다"""
    root = env.var / "design" / "backgrounds"  # 조각 34 배경 저장소: 폴더는 한 단계, 이름 = '폴더/파일'
    (root / "배경_모음" / "깊이").mkdir(parents=True)
    for i in range(450):
        (root / "배경_모음" / f"bg_{i:03d}.jpg").write_bytes(b"x")
    for p in (root / "배경_모음" / "깊이" / "a.png", root / "memo.txt", root / "배경_모음" / "b.txt"):
        p.write_bytes(b"x")  # 두 단계 아래 · 그림이 아닌 것은 목록에 없다
    names = [u["name"] for u in sc.get("/api/synth").json()["backgrounds"]]
    assert len(names) == 450 and "배경_모음/bg_000.jpg" in names


def test_pose_name_group(sc, env):
    """조각 33 자세 이름 · 분류:
    save의 name · group은 null = 그대로, "" = 지움. 이름 · 분류는 줄 id를 바꾸지 않고, 같은 목록의 같은 값 줄이 있으면 그 줄을 고친다"""
    save = lambda **b: sc.post("/api/synth/save", json={"id": WORK, "values": VALUES, "list": None} | b, headers=ORIGIN)  # noqa: E731
    assert sc.get("/api/synth").json()["groups"] == ["일어섬", "앉음", "쓰러짐", "누움"]
    assert save(name="앞으로 쓰러짐 1", group="쓰러짐").status_code == 200
    (u,) = sc.get("/api/synth").json()["used"]
    assert (u["name"], u["group"]) == ("앞으로 쓰러짐 1", "쓰러짐")
    assert save(values=VALUES | {"pitch": 30}).status_code == 200  # 값만 바꿔도 이름 · 분류는 이어 간다
    (u,) = sc.get("/api/synth").json()["used"]
    assert (u["name"], u["group"], u["values"]["pitch"]) == ("앞으로 쓰러짐 1", "쓰러짐", 30)
    assert save(values=VALUES | {"pitch": 30}, name="", group="").status_code == 200  # "" = 지움
    (u,) = sc.get("/api/synth").json()["used"]
    assert "name" not in u and "group" not in u
    for bad in ({"name": 5}, {"name": "x" * 41}, {"name": "a\nb"}, {"group": "서기"}, {"group": 1}):
        assert save(**bad).status_code == 400, bad
    # 다른 작업이 같은 목록 · 같은 값이면 새 줄 없이 그 줄의 이름 · 분류만(가져온 자세를 열어 이름만 바꿀 때)
    rid = u["id"]
    sc.post("/api/synth/save", json={"id": OTHER, "values": VALUES | {"pitch": 30}, "list": None, "name": "누운 사람"}, headers=ORIGIN)
    (u,) = sc.get("/api/synth").json()["used"]
    assert (u["id"], u["work"], u["name"]) == (rid, WORK, "누운 사람") and "group" not in u
    assert used(env)[0]["name"] == "누운 사람"


def test_pose_move(sc, env):
    """조각 59:
    고른 자세들을 있는 목록 하나로 옮긴다(목록 밖 줄도). 같은 값의 줄이 그 목록에 이미 있으면 하나로(즐겨찾기 · 이름 · 분류는 남김).
    없는 자세가 섞이면 아무것도 옮기지 않음"""
    move = lambda body: sc.post("/api/synth/used/move", json=body, headers=ORIGIN)  # noqa: E731
    for name in ("a", "b"):
        sc.post("/api/synth/lists", json={"name": name}, headers=ORIGIN)
    sc.post("/api/synth/save", json={"id": WORK, "values": VALUES, "list": "a", "name": "선 사람"}, headers=ORIGIN)
    sc.post("/api/synth/save", json={"id": OTHER, "values": VALUES | {"pitch": 30}, "list": None}, headers=ORIGIN)
    ids = {u["work"]: u["id"] for u in sc.get("/api/synth").json()["used"]}
    r = move({"ids": [ids[WORK], ids[OTHER]], "to": "b"})
    assert r.status_code == 200 and [(u["work"], u.get("list")) for u in r.json()["used"]] == [(OTHER, "b"), (WORK, "b")]
    assert r.json()["used"][1]["name"] == "선 사람" and [x.get("list") for x in used(env)] == ["b", "b"]
    assert sc.get("/api/synth").json()["lists"] == ["a", "b"]  # 빈 목록도 남음
    moved = {u["work"]: u["id"] for u in r.json()["used"]}
    assert move({"ids": [moved[OTHER]], "to": "b"}).json()["used"] == r.json()["used"]  # 이미 그 목록 = 그대로
    # 같은 값이 옮길 목록에 이미 있으면 하나로: 즐겨찾기는 둘 중 하나라도, 이름 · 분류는 있는 쪽
    sc.post("/api/synth/save", json={"id": "c" * 32, "values": VALUES, "list": "a", "group": "누움"}, headers=ORIGIN)
    twin = next(u for u in sc.get("/api/synth").json()["used"] if u.get("list") == "a")
    sc.post("/api/synth/used", json={"id": twin["id"], "star": True}, headers=ORIGIN)
    r = move({"ids": [twin["id"]], "to": "b"})
    rows = [u for u in r.json()["used"] if u["values"] == twin["values"]]
    assert len(rows) == 1 and rows[0]["list"] == "b" and rows[0]["star"] is True and rows[0]["name"] == "선 사람" and rows[0]["group"] == "누움"
    assert len(used(env)) == 2
    for body, code in (({"ids": [moved[OTHER]], "to": "없음"}, 400), ({"ids": [moved[OTHER]], "to": None}, 400),
                       ({"ids": [moved[OTHER], "0" * 40], "to": "a"}, 404), ({"ids": [], "to": "a"}, 400),
                       ({"ids": ["x"], "to": "a"}, 400), ({"ids": "abc", "to": "a"}, 400), ({"to": "a"}, 400)):
        assert move(body).status_code == code, body
    assert [x.get("list") for x in used(env)] == ["b", "b"]  # 실패한 요청은 아무것도 안 바꿈


def test_pose_move_merges_picked_twin(sc, env):
    """옮길 목록에 이미 있는 같은 값의 줄까지 함께 골라도 한 줄로 합친다(같은 id의 카드 두 장이 되지 않게)"""
    for name, wid in (("a", WORK), ("b", OTHER)):
        sc.post("/api/synth/lists", json={"name": name}, headers=ORIGIN)
        sc.post("/api/synth/save", json={"id": wid, "values": VALUES, "list": name}, headers=ORIGIN)
    ids = [u["id"] for u in sc.get("/api/synth").json()["used"]]
    for order in (ids, ids[::-1]):
        r = sc.post("/api/synth/used/move", json={"ids": order, "to": "b"}, headers=ORIGIN)
        assert [(u["work"], u["list"]) for u in r.json()["used"]] == [(OTHER, "b")] and len(used(env)) == 1
        sc.post("/api/synth/save", json={"id": WORK, "values": VALUES, "list": "a"}, headers=ORIGIN)


def test_pose_list_edit(sc, env):
    """조각 32 목록 이름 바꾸기 · 지우기: 이름을 바꾸면
    그 목록의 줄도 따라가고(순서 그대로), 지우면 그 목록의 자세까지 지운다(폴더처럼). to가 없으면 지우지 않는다"""
    edit = lambda body: sc.post("/api/synth/lists/edit", json=body, headers=ORIGIN)  # noqa: E731
    for name in ("a", "b"):
        sc.post("/api/synth/lists", json={"name": name}, headers=ORIGIN)
    sc.post("/api/synth/save", json={"id": WORK, "values": VALUES, "list": "a"}, headers=ORIGIN)
    sc.post("/api/synth/save", json={"id": OTHER, "values": VALUES, "list": None}, headers=ORIGIN)
    old = {u["work"]: u["id"] for u in sc.get("/api/synth").json()["used"]}
    r = edit({"name": "a", "to": "c"})
    assert r.status_code == 200 and r.json()["lists"] == ["c", "b"]
    assert [(u["work"], u.get("list")) for u in r.json()["used"]] == [(OTHER, None), (WORK, "c")]
    assert r.json()["used"][1]["id"] != old[WORK] and r.json()["used"][0]["id"] == old[OTHER]  # 목록 줄의 id는 목록과 함께 바뀜
    assert edit({"name": "c", "to": "c"}).json()["lists"] == ["c", "b"]  # 같은 이름 = 그대로
    for body, code in (({"name": "c", "to": "b"}, 409), ({"name": "없음", "to": "d"}, 404), ({"name": "c", "to": ".x"}, 400),
                       ({"name": "c", "to": 5}, 400), ({"name": 5, "to": "d"}, 400), ({"name": "c"}, 400)):
        assert edit(body).status_code == code, body
    assert sc.get("/api/synth").json()["lists"] == ["c", "b"]
    assert sc.post("/api/synth/save", json={"id": WORK, "values": VALUES, "list": "a"}, headers=ORIGIN).status_code == 400  # 옛 이름
    r = edit({"name": "c", "to": None})
    assert r.status_code == 200 and r.json()["lists"] == ["b"] and [u["work"] for u in r.json()["used"]] == [OTHER]
    assert [r.get("list") for r in used(env)] == [None] and sc.get("/api/synth").json()["lists"] == ["b"]
    assert edit({"name": "c", "to": None}).status_code == 404
