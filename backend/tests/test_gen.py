"""이미지 생성 연결(조각 10 · 15): 등록 · config 칸 · 큐 관문 · GPU 0 상주 허용 · 감시 · 칸 종류 job · 흐름 yolo_synth(묶음 -> 샘플 ->
샘플 확인 -> 생성 24장씩 -> 갤러리 -> 기록) · 장 수 N · 사람 칸 · 옛 실행 호환 · 그림 지우기 · 승인 zip · 상태. 가짜 엔진(fake_body.py) ·
가짜 생성기(fake_gen.py) · 가짜 nvidia-smi · 가짜 프로세스 목록으로만 돈다. 표는 docs/gen2d.md 17.1절"""
import collections
import importlib.util
import io
import json
import sys
import time
import unicodedata
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from app.services import flow_service as flows
from app.services import job_service as jobs
from app.services import synth_service as synth
from conftest import (HERE, ORIGIN, app_client, calls, edit_config, login, set_ctl, set_gpu, start_job, wait_for,
                      wait_job)
from fake_nvidia_smi import FAKE_UUID
from test_synth import GRID, JOINTS, POSE, filled, preview, up_png

ENGINE = pytest.mark.skipif(importlib.util.find_spec("langgraph") is None, reason="LangGraph 없음(내려받기 전)")
RUNNER = "/work/queue/runner_X.sh 0"  # 가짜 큐 러너 명령 줄
PATHS = {k: str((HERE / "zz" / k).resolve()) for k in ("m3d_src", "zimage_model", "zimage_controlnet", "yolo_seg", "yolo_pose")}
QUEUE_BUSY = "학습 큐가 학습 중"
ROW = {"name", "head", "pitch", "dist", "conditions", "cls", "seed", "attempts", "verdict", "drop", "score", "box", "plan_box",
       "applied", "job", "reason"}  # 판정 기록 줄(reason = 거부 사유, 조각 42)
COND5 = ("weather", "time", "camera", "clothes", "gender")  # 나이 칸 없음(키 비율 scale)
OLD_GRAPH = str(HERE / "old_synth_graph.py")  # 조각 15 전 그래프 사본


class Procs:
    """jobs.procs · jobs.kids 바꿔 끼우기: lines = 셸 스크립트 명령 줄(None이면 읽지 못함), kids = 러너의 자식 이름(None이면
    읽지 못함, 기본은 학습 중). blips = 이 수만큼 러너가 학습 중으로 잠깐 보임(그 뒤 lines 그대로)"""

    def __init__(self):
        self.lines, self.kids, self.blips = [], ["python"], 0

    def __call__(self):
        if self.blips:
            self.blips -= 1
            return [(7, RUNNER)]
        return None if self.lines is None else [(7 + i, line) for i, line in enumerate(self.lines)]

    def children(self, pid):
        return None if self.kids is None else list(self.kids)


@pytest.fixture
def procs(monkeypatch):
    p = Procs()
    monkeypatch.setattr(jobs, "procs", p)
    monkeypatch.setattr(jobs, "kids", p.children)
    return p


@pytest.fixture
def gen_cfg(env, tmp_path, monkeypatch, procs):
    """생성 켜짐: 엔진 세 칸 + m3d_src + 생성 칸 다섯 + 큐 러너 정규식(gpu_uuid는 conftest). 스크립트만 가짜로"""
    d = tmp_path / "hbm"
    d.mkdir()
    monkeypatch.setattr(jobs, "BODY", jobs.BODY | {"script": str(HERE / "fake_body.py")})
    monkeypatch.setattr(jobs, "BODY_BATCH", jobs.BODY_BATCH | {"script": str(HERE / "fake_body.py")})
    monkeypatch.setattr(jobs, "ZIMAGE", jobs.ZIMAGE | {"script": str(HERE / "fake_gen.py")})
    monkeypatch.setattr(jobs, "LOOK", jobs.LOOK | {"script": str(HERE / "fake_look.py")})
    monkeypatch.setattr(jobs, "GPU_POLL_S", 0.1)
    monkeypatch.setattr(jobs, "QUEUE_POLL_S", 0.05)
    monkeypatch.setattr(flows, "POLL_S", 0.05)
    monkeypatch.setattr(flows, "WAIT_S", 0.1)
    edit_config(env, m3d_python=sys.executable, blender_exe=str(d / "blender"), hbm_blend=str(d / "model.blend"),
                zimage_python=sys.executable, gpu_queue_runners=[r"runner_X\.sh 0$"], **PATHS)
    return env


@pytest.fixture
def gc(gen_cfg):
    with app_client(gen_cfg) as c:
        login(c, gen_cfg)
        assert up_png(c).status_code == 201
        yield c


def first_preview(c, **values) -> str:
    full = {"background": "bg.png"} | JOINTS | values
    r = preview(c, 1, values={k: v for k, v in full.items() if v is not None})  # 빈 칸은 보내지 않음(화면의 clean)
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    return r.json()["id"]


def make(c, pid: str, prompt="사람 하나", samples=None, **config):
    """[샘플 2장 만들기]: 몸 칸 + 격자 + 조건(값이 None인 칸은 보내지 않음, 화면의 clean과 같음). 장 수는 서버가 경우 수 K로
    (기본 GRID = 보기 4). samples = 샘플 몸 방향(조각 62, None이면 보내지 않음)"""
    full = {k: v for k, v in (POSE | GRID | filled() | {"background": "bg.png"} | config).items() if v is not None}
    body = {"config": full, "preview": pid, "prompt": prompt} | ({} if samples is None else {"samples": samples})
    return c.post("/api/synth/batch", json=body, headers=ORIGIN)


def look(c, **config):
    return c.post("/api/synth/look", json={"config": {"background": "bg.png"} | config}, headers=ORIGIN)


def test_cond_look(gc, gen_cfg):
    """조각 18 조건 보기: 배경 + 조건 한 벌 -> 작업 cond_look(생성 켜짐만 · 합성 화면에서만 · CPU). 끝난 지난 조건 보기는 최근
    하나만 남긴다(누를 때마다 작업이 쌓이지 않게)"""
    assert "cond_look" not in [t["name"] for t in gc.get("/api/jobs").json()["tools"]]
    ids = []
    for weather in ("비", "눈", "구름"):
        r = look(gc, weather=weather, time="야간", camera="적외선")
        assert r.status_code == 202, r.text
        ids.append(r.json()["id"])
        m = wait_job(gc, ids[-1])
        assert (m["status"], m["tool"], m["gpu"]) == ("done", "cond_look", False)
    sent = json.loads((gen_cfg.var / "jobs" / ids[-1] / "job.json").read_bytes())
    assert (sent["weather"], sent["time"], sent["camera"], sent["seed"]) == ("구름", "야간", "적외선", 1)
    assert sent["m3d_src"] == PATHS["m3d_src"] and sent["background"].endswith("bg.png")
    img = gc.get(f"/api/jobs/{ids[-1]}/image/look.jpg")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert set(gc.app.state.jobs.jobs) & set(ids) == set(ids[-2:])
    for bad in ({"weather": "황사"}, {"zz_secret": 1}, {"background": "zz_secret.png"}, {"weather": ["비"]}):
        r = look(gc, **bad)
        assert r.status_code == 400 and "zz_secret" not in r.text, (bad, r.text)
    r = gc.post("/api/synth/look", json={"config": None}, headers=ORIGIN)
    assert r.status_code == 400
    assert set(gc.app.state.jobs.jobs) & set(ids) == set(ids[-2:])


def run_of(c, rid: str):
    return c.app.state.flows.runs[rid]


def wait_run(c, rid: str, *states, timeout: float = 60) -> dict:
    wait_for(lambda: run_of(c, rid).meta["status"] in states, timeout, f"실행 상태 {states}")
    return run_of(c, rid).meta


def views(n: int, pitch_n: int = 1) -> dict:
    """보기 n × pitch_n개: 몸 방향 30°마다 앞 n개(GRID 각 10 · 20 …)"""
    return {"heads": [str(a) for a in range(0, 30 * n, 30)], "pitch_n": pitch_n}


def started(c, pid: str, prompt="사람 하나", **config) -> str:
    r = make(c, pid, prompt, **config)
    assert r.status_code == 202, r.text
    assert set(r.json()) == {"run"}
    return r.json()["run"]


def resume(c, rid: str, action: str = "approve", **body):
    return c.post(f"/api/runs/{rid}/resume", json={"action": action} | body, headers=ORIGIN)


def tools_of(c, name: str) -> list:
    return [j for j in c.app.state.jobs.jobs.values() if j.meta["tool"] == name]


def sent_of(c, jid: str) -> dict:
    return json.loads((c.app.state.jobs.jobs[jid].dir / "job.json").read_bytes())


def verdicts_of(c, rid: str) -> dict:
    return json.loads((run_of(c, rid).dir / "verdicts.json").read_bytes())


# 등록 · config --------------------------------------------------------------------
def full_cfg() -> dict:
    return jobs.DEFAULTS | {"m3d_python": "/p", "blender_exe": "/b", "hbm_blend": "/h", "zimage_python": "/z", "gpu_uuid": FAKE_UUID,
                            "gpu_queue_runners": ["x"]} | PATHS


def test_registration_needs_all_eleven_keys():
    assert len(jobs.GEN_KEYS) == 11 and jobs.gen_missing(full_cfg()) == []
    got = jobs.tools(full_cfg())["zimage_gen"]
    assert got["own"] and got["gpu"] and got["queue_gate"] and got["runner"] == ["/z"]
    assert got["fixed"] == {"model": PATHS["zimage_model"], "controlnet": PATHS["zimage_controlnet"], "yolo_seg": PATHS["yolo_seg"],
                            "yolo_pose": PATHS["yolo_pose"], "m3d_src": PATHS["m3d_src"]}
    assert {k: f["type"] for k, f in got["fields"].items()} == {"batch": "job", "background": "bg", "prompt": "text",
                                                                "count": "int", "start": "int", "stop": "int", "samples": "multi"}  # 샘플 몸 방향(조각 62)
    for key in jobs.GEN_KEYS:
        cfg = full_cfg() | {key: None}
        assert "zimage_gen" not in jobs.tools(cfg) and jobs.gen_missing(cfg) == [key]
    y = flows.FLOWS["yolo_synth"]
    assert (y["own"], y["claude_max"], y["max_attempts"], y["rules"]) == (True, 0, 1, ["synth_protect"])
    assert [s[0] for s in y["steps"]] == ["batch", "sample", "sample_gate", "generate", "gallery", "record"]
    assert set(y["fields"]) == set(jobs.BODY_BATCH["fields"]) | {"prompt", "count", "samples"} and set(jobs.PERSON) <= set(y["fields"])
    assert y["fields"]["background"]["optional"] is False and y["fields"]["prompt"]["max"] == 2000


@pytest.mark.parametrize("bad", [
    {"zimage_python": "rel/python"}, {"yolo_seg": "/a\0b"}, {"zimage_model": 3}, {"gpu_queue_runners": []},
    {"gpu_queue_runners": ["x"] * 21}, {"gpu_queue_runners": ["x" * 201]}, {"gpu_queue_runners": ["("]},
    {"gpu_queue_runners": "runner"}, {"gpu_queue_runners": [""]}, {"gpu_resident_mib": -1},
    {"gpu_resident_mib": float("inf")}, {"gpu_resident_mib": "100"}, {"gpu_resident_mib": True}])
def test_config_checks(env, bad):
    edit_config(env, **bad)
    with pytest.raises(RuntimeError) as e:
        app_client(env)
    assert "gpu_queue_runners" in str(e.value) and "\0" not in str(e.value)


# 큐 관문 · GPU 0 상주 허용 · 상태 ----------------------------------------------------------
@ENGINE
def test_make_waits_while_queue_trains(gc, env, procs):
    """큐가 학습 중 · GPU 0이 바쁘면 받고 생성 단계에서 기다린다. 못 읽으면 거절"""
    pid = first_preview(gc)
    procs.lines = None
    r = make(gc, pid)
    assert (r.status_code, r.json()["detail"]) == (503, "프로세스 목록을 읽지 못함")
    procs.lines = []
    set_gpu(env, mode="fail")
    assert make(gc, pid).status_code == 503
    assert gc.app.state.flows.runs == {} and tools_of(gc, "body_batch") == []
    set_gpu(env, apps=[[FAKE_UUID, 4242, 9000]])  # 학습이 GPU 0을 쓰는 중에 누름: 받는다
    procs.lines = ["bash " + RUNNER]
    rid = started(gc, pid)
    wait_for(lambda: run_of(gc, rid).meta.get("wait") == QUEUE_BUSY, 30, "큐 대기")
    m = gc.get(f"/api/runs/{rid}").json()["run"]
    assert (m["status"], m["node"], m["wait"]) == ("running", "sample", QUEUE_BUSY)
    assert len(tools_of(gc, "body_batch")) == 1 and tools_of(gc, "zimage_gen") == []
    procs.kids = ["sleep"]  # 큐가 비어 러너가 쉰다. GPU 0은 아직 바쁨: 이유만 바뀐다(기다리지 않는다는 꼬리는 뗌)
    wait_for(lambda: run_of(gc, rid).meta.get("wait") == "다른 프로세스에서 GPU 0 사용 중", 30, "GPU 대기")
    set_gpu(env)
    wait_run(gc, rid, "waiting")
    assert run_of(gc, rid).meta.get("wait") is None and len(tools_of(gc, "zimage_gen")) == 1
    procs.lines = ["bash /work/queue/runner_X.sh 2"]  # 다른 GPU의 러너는 정규식에 안 맞음: 바로 생성
    procs.kids = ["python"]
    wait_run(gc, started(gc, pid), "waiting")


@ENGINE
def test_cancel_while_waiting(gc, procs):
    procs.lines = ["bash " + RUNNER]
    rid = started(gc, first_preview(gc))
    wait_for(lambda: run_of(gc, rid).meta.get("wait"), 30, "큐 대기")
    assert gc.post(f"/api/runs/{rid}/cancel", headers=ORIGIN).status_code == 202
    m = wait_run(gc, rid, "cancelled")
    assert m.get("wait") is None and tools_of(gc, "zimage_gen") == []


@ENGINE
def test_waiting_run_does_not_block_and_runs_one_at_a_time(gc, procs):
    """기다리는 실행은 '도는 실행 1개'에 세지 않는다. 큐가 비면 한 실행씩 생성(앞 실행이 갤러리 대기가 된 뒤 다음)"""
    procs.lines = ["bash " + RUNNER]
    pid = first_preview(gc)
    a = started(gc, pid)
    wait_for(lambda: run_of(gc, a).meta.get("wait"), 30, "a 대기")
    b = started(gc, pid)
    wait_for(lambda: run_of(gc, b).meta.get("wait"), 30, "b 대기")
    procs.kids = ["sleep"]
    wait_run(gc, a, "waiting")
    wait_run(gc, b, "waiting")
    gens = [j.meta for j in tools_of(gc, "zimage_gen")]
    assert len(gens) == 2 and all(g["status"] == "done" for g in gens)
    first, second = sorted(gens, key=lambda g: g["started"])
    assert first["ended"] <= second["started"]


@ENGINE
def test_waiting_runs_start_in_order(gc, procs, monkeypatch):
    """기다리던 실행은 건 순서대로: 앞 실행이 기다리는 동안에는 큐 · GPU 0이 비어도 뒤 실행이 먼저 걸지 않는다"""
    procs.lines = ["bash " + RUNNER]
    pid = first_preview(gc)
    a = started(gc, pid)
    wait_for(lambda: run_of(gc, a).meta.get("wait"), 30, "a 대기")
    monkeypatch.setattr(flows, "WAIT_S", 2)  # a가 긴 잠에 든 사이 큐가 비고 b가 생성 단계에 닿는다
    time.sleep(0.3)
    procs.kids = ["sleep"]
    b = started(gc, pid)
    wait_run(gc, a, "waiting")
    wait_run(gc, b, "waiting")
    first, _ = sorted((j.meta for j in tools_of(gc, "zimage_gen")), key=lambda g: g["started"])
    assert first["id"] == run_of(gc, a).meta["steps"]["sample"]["job"]


def test_queue_state(gc, procs):
    """러너 없음 = 멈춤, 러너의 자식이 sleep뿐 = 빔(큐가 비어 쉼), 그 밖(학습 · 자식 없음) = 도는 중, 못 읽음 = 읽지 못함"""
    js = gc.app.state.jobs
    assert js.queue_state() == "멈춤"
    procs.lines = ["bash " + RUNNER]
    for kids, want in ((["sleep"], "빔"), (["python"], "도는 중"), (["sleep", "bash"], "도는 중"), ([], "도는 중"),
                       (None, "읽지 못함")):
        procs.kids = kids
        assert js.queue_state() == want, kids


def test_kids_reads_children(tmp_path):
    """자식 이름: /proc/<pid>/task/<pid>/children -> 각 comm. 막 끝난 자식은 건너뜀, 러너가 막 끝났으면 [], 못 읽으면 None"""
    (tmp_path / "11" / "task" / "11").mkdir(parents=True)
    (tmp_path / "11" / "task" / "11" / "children").write_text("21 22 23 ", encoding="ascii")
    (tmp_path / "21").mkdir()
    (tmp_path / "21" / "comm").write_text("sleep\n", encoding="utf-8")
    (tmp_path / "23").mkdir()
    (tmp_path / "23" / "comm").write_text("python\n", encoding="utf-8")
    assert jobs.kids(11, str(tmp_path)) == ["sleep", "python"]
    assert jobs.kids(12, str(tmp_path)) == []  # 러너가 막 끝남
    (tmp_path / "13").mkdir()
    assert jobs.kids(13, str(tmp_path)) is None  # children 파일 없음(커널 설정)
    (tmp_path / "21" / "comm").unlink()
    (tmp_path / "21" / "comm").mkdir()  # 읽지 못함(막 끝난 것과 다르다)
    assert jobs.kids(11, str(tmp_path)) is None


def test_procs_counts_only_shell_scripts(tmp_path):
    """큐 러너 찾기: 셸 스크립트를 돌리는 프로세스(첫 칸 bash · sh, 둘째 칸이 옵션 아님)만. 러너를 찾는 pgrep · grep · bash -c는
    세지 않는다. 막 끝난 PID만 건너뛰고, 권한 오류 · hidepid면 None(관문은 닫힌 쪽)"""
    def proc(pid, argv: bytes | None):
        (tmp_path / pid).mkdir()
        if argv is not None:
            (tmp_path / pid / "cmdline").write_bytes(argv)

    (tmp_path / "self").mkdir()
    mounts = tmp_path / "self" / "mountinfo"
    plain = "22 1 0:5 / /proc rw,nosuid,nodev,noexec,relatime shared:12 - proc proc rw\n"
    mounts.write_text("21 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw\n" + plain, encoding="utf-8")
    proc("11", b"bash\0queue/runner_X.sh\0" + b"0\0")
    proc("12", b"pgrep\0-f\0runner_X.sh 0\0")
    proc("13", b"/bin/bash\0-c\0ps aux | grep 'runner_X.sh 0'\0")
    proc("14", b"grep\0runner_X.sh 0\0")
    proc("15", b"")  # 커널 스레드 · 좀비
    proc("16", None)  # 막 끝남
    proc("17", b"/usr/bin/sh\0/w/runner_Y.sh\0" + b"2\0")
    assert sorted(jobs.procs(str(tmp_path))) == [(11, "bash queue/runner_X.sh 0"), (17, "/usr/bin/sh /w/runner_Y.sh 2")]
    mounts.write_text(plain.replace("proc rw", "proc rw,hidepid=invisible"), encoding="utf-8")
    assert jobs.procs(str(tmp_path)) is None
    mounts.write_text(plain.replace("proc rw", "proc rw,hidepid=0"), encoding="utf-8")
    assert jobs.procs(str(tmp_path)) is not None
    (tmp_path / "18").mkdir()
    (tmp_path / "18" / "cmdline").mkdir()  # 읽지 못함(윈도우 EACCES · 리눅스 EISDIR): 막 끝난 PID와 다르다
    assert jobs.procs(str(tmp_path)) is None
    assert jobs.procs(str(tmp_path / "none")) is None


def test_resident_allowance(gc, env):
    js = gc.app.state.jobs
    set_gpu(env, gpus=[[0, FAKE_UUID, 705, 32768]], apps=[[FAKE_UUID, 4242, 700]])
    assert js.gpu_check() == ((409, "다른 프로세스에서 GPU 0 사용 중. 기다리지 않습니다"), frozenset())
    js.cfg["gpu_resident_mib"] = 1024
    assert js.gpu_check() == (None, frozenset({4242}))
    set_gpu(env, gpus=[[0, FAKE_UUID, 705, 32768]], apps=[[FAKE_UUID, 4242, 700]], mode="na")
    assert js.gpu_check()[0][0] == 409
    set_gpu(env, gpus=[[0, FAKE_UUID, 1800, 32768]], apps=[[FAKE_UUID, 4242, 700]])  # 1800 > 1024 + 700
    assert js.gpu_check() == ((409, "GPU 0 메모리 사용 중"), frozenset())
    set_gpu(env, gpus=[[0, FAKE_UUID, 1700, 32768]], apps=[[FAKE_UUID, 4242, 700], [FAKE_UUID, 4343, 400]])
    assert js.gpu_check()[0][0] == 409  # 상주 합 1100 > 1024


def test_resident_verdict():
    st = lambda mib: {"gpus": [(0, FAKE_UUID, 5, 100)], "apps": [(FAKE_UUID, 4242, mib)]}  # noqa: E731
    assert jobs.gpu_verdict(st(700), 1, FAKE_UUID, set(), frozenset({4242}), 1024) == (None, False, set())
    for mib in (1500, None):
        assert jobs.gpu_verdict(st(mib), 1, FAKE_UUID, set(), frozenset({4242}), 1024)[0] == jobs.RESIDENT_GREW
    assert jobs.gpu_verdict(st(700), 1, FAKE_UUID, set()) == (None, False, {4242})  # 상주 없음: 지금 그대로


def test_gen_state(gc, env, procs):
    d = gc.get("/api/synth/gen").json()
    assert d == {"on": True, "missing": [], "queue": "멈춤", "gpu": "빔"}
    procs.lines = [RUNNER]
    set_gpu(env, gpus=[[0, FAKE_UUID, 3000, 32768]])
    assert gc.get("/api/synth/gen").json() == {"on": True, "missing": [], "queue": "도는 중", "gpu": "사용 중"}
    procs.kids = ["sleep"]
    assert gc.get("/api/synth/gen").json()["queue"] == "빔"
    procs.lines = None
    set_gpu(env, mode="fail")
    assert gc.get("/api/synth/gen").json() == {"on": True, "missing": [], "queue": "읽지 못함", "gpu": "읽지 못함"}
    g = gc.get("/api/synth").json()["batch"]["gen"]
    assert g == {"on": True, "load_s": synth.GEN_LOAD_S, "per_s": synth.GEN_PER_S, "tries": synth.GEN_TRIES, "bg": [1280, 720],
                 "reload_s": synth.GEN_RELOAD_S, "chunk": 24, "count_max": jobs.COUNT_MAX}


def test_gen_state_off(env, procs):
    edit_config(env, gpu_uuid=None)
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/synth/gen").json() == {"on": False, "missing": list(jobs.GEN_KEYS), "queue": "설정 없음",
                                                  "gpu": "설정 없음"}


# 칸 종류 job ---------------------------------------------------------------------
def test_job_field(gc):
    js = gc.app.state.jobs
    assert start_job(gc, "zimage_gen", batch="0" * 32, background="bg.png", prompt="").json()["detail"] == \
        "이 도구는 합성 화면에서만 시작합니다"
    other = start_job(gc, "body_preview").json()["id"]
    wait_job(gc, other)
    batch = js.start("body_batch", POSE | GRID | filled() | {"background": "bg.png"})
    wait_job(gc, batch)
    bad = "칸 값이 맞지 않습니다: 3D 묶음"
    for v in ("0" * 32, other, batch.upper(), batch + "0", 5, None, "../" + batch):
        assert js.start("zimage_gen", {"batch": v, "background": "bg.png", "prompt": ""}) == (400, bad), v
    job = js.jobs[batch]
    job.meta["status"] = "running"  # 도는 묶음
    assert js.done_out(batch, "body_batch") is None
    job.meta["status"] = "done"
    assert js.done_out(batch, "body_batch") == str(job.dir / "out") and js.done_out(batch, "body_preview") is None
    assert jobs.check_fields(jobs.ZIMAGE, {"batch": batch, "background": "bg.png", "prompt": ""}, js.uploads) == (400, bad)


# 흐름 ---------------------------------------------------------------------------
@ENGINE
def test_flow_end_to_end(gc, env):
    """경우 수 K = 보기 1 × 날씨 2 × 카메라 2 = 4: 샘플 2장(멈춤) -> 승인 -> 생성 2장 -> 갤러리 -> 기록. DROP = 계획 3번 탈락"""
    pid = first_preview(gc)
    rid = started(gc, pid, prompt="DROP 사람 하나", weather=["맑음", "비"], time=["야간"], camera=["RGB", "적외선"], **views(1))
    m = wait_run(gc, rid, "waiting")
    inp = m["input"]
    assert (inp["background"], inp["prompt"], inp["count"], inp["gender"]) == ("bg.png", "DROP 사람 하나", 4, ["남"])
    d = gc.get(f"/api/runs/{rid}").json()["run"]
    ask, jids = d["ask"], d["jobs"]
    assert list(jids) == ["batch", "sample"] and (ask["kind"], ask["count"], ask["drops"]) == ("sample", 4, [])
    assert (ask["job"], ask["batch"]) == (jids["sample"], jids["batch"])
    assert [c["name"][:6] for c in ask["candidates"]] == ["n0001_", "n0002_"]
    assert all(c["job"] == jids["sample"] for c in ask["candidates"])
    assert {k: sent_of(gc, jids["sample"])[k] for k in ("count", "start", "stop")} == {"count": 4, "start": 0, "stop": 2}
    early = verdicts_of(gc, rid)  # 샘플 확인 전에도 두 줄이 남는다
    assert [r["verdict"] for r in early["rows"]] == ["미판정"] * 2 and early["feedback"] == ""
    two = [c["name"] for c in ask["candidates"]]  # 샘플에서 미리 한 판정(조각 81): 후보의 것만, 거부한 장마다 사유
    r = resume(gc, rid, decisions={two[0]: "approve", "zz": "approve"})
    assert (r.status_code, r.json()["detail"]) == (422, "샘플 후보의 판정만 보내세요")
    for bad in ({}, {"reasons": {two[1]: "자세 어색"}}, {"reasons": dict.fromkeys(two, "자세 어색")}):  # 사유 없음 · 다른 장 · 승인 장
        r = resume(gc, rid, decisions={two[0]: "reject", two[1]: "approve"}, **bad)
        assert (r.status_code, r.json()["detail"]) == (422, "거부한 장마다 사유를 보내세요"), bad
    assert resume(gc, rid, "reject", decisions=dict.fromkeys(two, "reject"), reasons=dict.fromkeys(two, "x")).status_code == 422  # 그만두기는 사유만
    r = resume(gc, rid, reasons=dict.fromkeys(two, "자세 어색"))  # 판정 없이 사유만은 받지 않음
    assert (r.status_code, r.json()["detail"]) == (422, "이 단계는 사유를 받지 않습니다")
    assert run_of(gc, rid).meta["status"] == "waiting"
    assert resume(gc, rid).status_code == 202
    m = wait_run(gc, rid, "waiting")
    d = gc.get(f"/api/runs/{rid}").json()["run"]
    ask, jids = d["ask"], d["jobs"]
    assert list(jids) == ["batch", "sample", "generate"] and ask["kind"] == "gallery"
    assert (ask["job"], ask["batch"]) == (jids["sample"], jids["batch"])
    assert {k: sent_of(gc, jids["generate"])[k] for k in ("count", "start", "stop")} == {"count": 4, "start": 2, "stop": 4}
    names = [x["name"] for x in ask["candidates"]]
    assert len(names) == 3 and [n[:6] for n in names] == ["n0001_", "n0002_", "n0004_"]
    drop = ask["drops"][0]["name"]
    assert drop.startswith("n0003_v") and ask["drops"] == [
        {"name": drop, "drop": "틀 어긋남", "tries": 4, "gen": f"gen/{drop}_a3.jpg", "job": jids["generate"]}]
    c0 = ask["candidates"][0]
    assert set(c0) == {"name", "img", "box", "plan_box", "cls", "head", "pitch", "dist", "conditions", "score", "tries", "job"}
    assert c0["cls"] == 0 and c0["tries"] == 1 and c0["conditions"]["time"] == "야간" and c0["job"] == jids["sample"]
    assert ask["candidates"][2]["job"] == jids["generate"]
    gen_job = gc.app.state.jobs.jobs[jids["generate"]]
    sent = json.loads((gen_job.dir / "job.json").read_bytes())
    assert sent["batch"] == str(gc.app.state.jobs.jobs[jids["batch"]].dir / "out") and sent["prompt"] == "DROP 사람 하나"
    assert sent["model"] == PATHS["zimage_model"] and sent["background"].endswith("bg.png")
    for bad in ({}, {"decisions": {names[0]: "approve"}}, {"decisions": dict.fromkeys(names + ["zz"], "approve")},
                {"decisions": dict.fromkeys(names, "approve"), "action": "reject"}):
        body = {"action": "approve"} | bad
        r = gc.post(f"/api/runs/{rid}/resume", json=body, headers=ORIGIN)
        assert (r.status_code, r.json()["detail"]) == (422, "장마다 승인 · 거부를 보내세요"), bad
    assert resume(gc, rid, decisions=dict.fromkeys(names, "maybe")).status_code == 422
    assert run_of(gc, rid).meta["status"] == "waiting"
    dec = {names[0]: "approve", names[1]: "reject", names[2]: "approve"}
    for bad in (None, {}, {names[1]: "자세 어색", names[0]: "자세 어색"}, {names[2]: "자세 어색"}):  # 사유 없음 · 승인 장 · 다른 장
        r = resume(gc, rid, decisions=dec, **({} if bad is None else {"reasons": bad}))
        assert (r.status_code, r.json()["detail"]) == (422, "거부한 장마다 사유를 보내세요"), bad
    for bad in ({names[1]: "  "}, {names[1]: "가" * 41}, {names[1]: 5}):  # 빈 사유 · 40자 넘음 · 글이 아님
        assert resume(gc, rid, decisions=dec, reasons=bad).status_code == 422, bad
    assert run_of(gc, rid).meta["status"] == "waiting"
    r = resume(gc, rid, decisions=dec, reasons={names[1]: " 자세 어색 "}, feedback="밝기 좋음")
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    assert set(v) == {"run", "created", "batch", "gen", "input", "prompts", "prompt_frame", "settings", "env", "timing",
                      "feedback", "stopped", "rows"}
    assert (v["run"], v["created"], v["feedback"], v["gen"], v["stopped"]) == (rid, m["created"], "밝기 좋음", jids["sample"], False)
    assert [t["job"] for t in v["timing"]] == [jids["sample"], jids["generate"]] and "embed_s" in v["timing"][0]
    assert set(v["prompts"]) == {r["name"] for r in v["rows"]} and v["prompt_frame"]["user"] == "DROP 사람 하나"
    assert [r["verdict"] for r in v["rows"]] == ["승인", "거부", "자동 탈락", "승인"]
    assert [r["reason"] for r in v["rows"]] == [None, "자세 어색", None, None]  # 앞뒤 빈칸은 자름
    assert [r["job"] for r in v["rows"]] == [jids["sample"]] * 2 + [jids["generate"]] * 2
    row = v["rows"][2]
    assert (row["drop"], row["seed"], len(row["attempts"]), row["score"]) == ("틀 어긋남", 1 + 3003, 4, None)
    assert all(set(r) == ROW for r in v["rows"]) and v["rows"][0]["plan_box"] == c0["plan_box"]
    conds = [r["conditions"] for r in v["rows"]]
    assert all(tuple(c) == COND5 and c["time"] == "야간" and c["clothes"] == "무관" for c in conds)
    for key, want in (("weather", {"맑음": 2, "비": 2}), ("camera", {"RGB": 2, "적외선": 2})):  # 값마다 고르게
        assert collections.Counter(c[key] for c in conds) == want
    assert len({(r["head"], r["pitch"], r["dist"]) for r in v["rows"]}) == 1  # 보기 1개(모든 경우 한 번씩)
    assert {"drop", "post", "person"} <= set(v["settings"]) and v["rows"][2]["applied"] == []
    used = [json.loads(x) for x in (env.var / "design" / "poses" / "used.jsonl").read_text(encoding="utf-8").splitlines()]
    assert used[0]["kinds"] == {"양산": 1, "승인": 1} and f"승인:{rid}" in used[0]["refs"]
    z = gc.get(f"/api/synth/runs/{rid}/approved.zip")  # 승인 두 장은 서로 다른 작업(샘플 · 생성)에서
    assert z.status_code == 200 and f"approved_{rid[:8]}.zip" in z.headers["content-disposition"]
    names_in = sorted(zipfile.ZipFile(io.BytesIO(z.content)).namelist())
    assert names_in == sorted([f"images/{names[0]}.jpg", f"labels/{names[0]}.txt", f"images/{names[2]}.jpg",
                               f"labels/{names[2]}.txt", "verdicts.json"])
    assert not list(run_of(gc, rid).dir.glob("*.zip.tmp"))  # 묶은 임시 파일은 보낸 뒤 지움
    z = gc.get(f"/api/synth/runs/{rid}/approved.zip?name=합성_엎드림_1218")  # 조각 29 내 PC: 폴더 이름 = zip 이름 · 안의 맨 위 폴더
    assert z.status_code == 200 and urllib.parse.quote("합성_엎드림_1218.zip") in z.headers["content-disposition"]
    assert sorted(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == sorted("합성_엎드림_1218/" + x for x in names_in)
    for bad in ("../x", "a/b", ".x", "x" * 61):
        assert gc.get(f"/api/synth/runs/{rid}/approved.zip", params={"name": bad}).status_code == 400, bad
    v = gc.get("/api/synth/verdicts").json()  # 목록: 실행마다 [줄 수, 승인 수]만. 장마다의 줄은 고른 실행만(수천 줄)
    assert (v["rows"], v["counts"], v["reasons"]) == ([], {rid: [4, 2]}, synth.REASONS)  # reasons = 사유 단추 목록(조각 81, 쓴 사유를 모으지 않음)
    rows =gc.get(f"/api/synth/verdicts?run={rid}").json()["rows"]
    assert len(rows) == 4 and all(r["run"] == rid and r["images"] is True for r in rows)
    assert {r["verdict"] for r in rows} == {"승인", "거부", "자동 탈락"}
    gc.app.state.jobs.forget(gc.app.state.jobs.jobs[jids["generate"]])  # 생성 작업만 지움: 그 장들만 그림 없음
    rows = gc.get(f"/api/synth/verdicts?run={rid}").json()["rows"]
    assert [r["images"] for r in rows] == [True, True, False, False]
    assert gc.get(f"/api/synth/runs/{rid}/approved.zip").status_code == 410
    for bad in ("0" * 32, "x"):
        assert gc.get(f"/api/synth/runs/{bad}/approved.zip").status_code == 404


@ENGINE
def test_all_dropped_ends_without_gallery(gc, env):
    rid = started(gc, first_preview(gc), prompt="ALLDROP", **views(2))  # N ≤ 2: 샘플 확인 없이 갤러리로
    wait_run(gc, rid, "done")
    v = json.loads((env.var / "runs" / rid / "verdicts.json").read_bytes())
    assert [r["verdict"] for r in v["rows"]] == ["자동 탈락"] * 2
    assert not any(e.get("kind") == "ask" for e in run_of(gc, rid).events)


@ENGINE
def test_gallery_save_while_another_run_generates(gc):
    """갤러리 판정 저장은 기록만 하므로 다른 실행이 도는 중이어도 받는다"""
    pid = first_preview(gc)
    a = started(gc, pid, **views(2))
    wait_run(gc, a, "waiting")
    b = started(gc, pid, prompt="SLOW", **views(2))
    assert run_of(gc, b).meta["status"] == "running"
    names = [c["name"] for c in run_of(gc, a).meta["ask"]["candidates"]]
    r = resume(gc, a, decisions=dict.fromkeys(names, "approve"))
    assert r.status_code == 202, r.text
    wait_run(gc, a, "done")
    wait_run(gc, b, "waiting")


@ENGINE
def test_tool_edges_cut_badin_fail(gc):
    """가짜 생성기의 계획 잘림(시도 0번) · 입력 오류(종료 2) · 메모리 문턱({"msg"}만 낸 뒤 종료 1)"""
    pid = first_preview(gc)
    rid = started(gc, pid, prompt="CUT", **views(2))
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    cut = ask["drops"][0]["name"]
    assert ask["kind"] == "gallery" and cut.startswith("n0002_v")
    assert ask["drops"] == [{"name": cut, "drop": "계획 잘림", "tries": 0, "gen": None, "job": ask["job"]}]
    names = [c["name"] for c in ask["candidates"]]
    assert resume(gc, rid, decisions=dict.fromkeys(names, "reject"), reasons=dict.fromkeys(names, "x")).status_code == 202
    wait_run(gc, rid, "done")
    v = json.loads((run_of(gc, rid).dir / "verdicts.json").read_bytes())
    cut = next(r for r in v["rows"] if r["drop"])
    assert (cut["seed"], cut["attempts"], cut["verdict"], cut["box"], cut["applied"]) == (None, [], "자동 탈락", None, [])
    for prompt, why in (("BADIN", "설정 · 입력 오류"), ("FAIL", "종료 코드 1")):
        rid = started(gc, pid, prompt=prompt)
        m = wait_run(gc, rid, "failed")
        assert m["resumable"] is True and m["node"] == "sample" and why in m["reason"], m["reason"]
    job = tools_of(gc, "zimage_gen")[-1].meta
    assert job["msg"] == "메모리 여유가 70GiB로 80GiB보다 적어 멈췄습니다"


@ENGINE
def test_lying_is_class_one(gc):
    pid = first_preview(gc, posture="lying_side")
    rid = started(gc, pid, posture="lying_side")
    wait_run(gc, rid, "waiting")
    ask = gc.get(f"/api/runs/{rid}").json()["run"]["ask"]
    assert {c["cls"] for c in ask["candidates"]} == {1}


@ENGINE
def test_momentary_busy_does_not_evict(gc, procs):
    """러너가 깨어 큐 파일을 읽는 순간(자식이 잠깐 바뀜)은 한 번만 보인다: 연달아 두 번 보일 때만 비킨다"""
    rid = started(gc, first_preview(gc), prompt="SLOW")
    wait_for(lambda: tools_of(gc, "zimage_gen") and tools_of(gc, "zimage_gen")[0].meta.get("pid"), 30, "생성 작업")
    first = tools_of(gc, "zimage_gen")[0].meta["id"]
    procs.blips = 1
    wait_run(gc, rid, "waiting")
    assert procs.blips == 0 and run_of(gc, rid).meta["steps"]["sample"]["job"] == first
    assert [j.meta["status"] for j in tools_of(gc, "zimage_gen")] == ["done"]


@ENGINE
@pytest.mark.parametrize("what", ["resident", "ghost", "queue"])
def test_watch_during_generate(gc, env, procs, what):
    reason = {"resident": jobs.RESIDENT_GREW, "ghost": jobs.YIELD, "queue": jobs.QUEUE_BACK}[what]
    if what == "resident":
        gc.app.state.jobs.cfg["gpu_resident_mib"] = 1024
        set_gpu(env, gpus=[[0, FAKE_UUID, 705, 32768]], apps=[[FAKE_UUID, 4242, 700]])
    rid = started(gc, first_preview(gc), prompt="SLOW")
    wait_for(lambda: tools_of(gc, "zimage_gen") and tools_of(gc, "zimage_gen")[0].meta.get("pid"), 30, "생성 작업")
    if what == "resident":
        set_gpu(env, gpus=[[0, FAKE_UUID, 2005, 32768]], apps=[[FAKE_UUID, 4242, 2000]])
    elif what == "ghost":
        set_gpu(env, apps=[[FAKE_UUID, 999_999, 300]])
    else:
        procs.lines = [RUNNER]
    old = tools_of(gc, "zimage_gen")[0]
    if what == "queue":  # 큐가 다시 돌면 비켰다가 빌 때까지 기다려 새 생성 작업으로(앞 실패 작업 · 시도 그림은 지움)
        wait_for(lambda: run_of(gc, rid).meta.get("wait") == QUEUE_BUSY, 30, "다시 대기")
        assert (old.meta["status"], old.meta["reason"]) == ("failed", reason) and run_of(gc, rid).meta["status"] == "running"
        procs.lines = []
        wait_run(gc, rid, "waiting", timeout=90)
        assert [j.meta["id"] for j in tools_of(gc, "zimage_gen")] == [run_of(gc, rid).meta["steps"]["sample"]["job"]]
        assert not old.dir.exists() and len(tools_of(gc, "body_batch")) == 1
        return
    m = wait_run(gc, rid, "failed")
    job = old.meta
    assert (job["status"], job["reason"]) == ("failed", reason)
    assert m["resumable"] is True and m["node"] == "sample" and reason in m["reason"]


@ENGINE
def test_old_images_are_pruned(gc, env, monkeypatch):
    monkeypatch.setattr(synth, "KEEP_RUNS", 1)
    pid = first_preview(gc)
    old = started(gc, pid, prompt="ALLDROP", **views(2))
    wait_run(gc, old, "done")
    waiting = started(gc, pid)  # 샘플 확인 대기
    wait_run(gc, waiting, "waiting")
    mid = started(gc, pid, prompt="ALLDROP", **views(2))
    wait_run(gc, mid, "done")
    old_jobs = dict(gc.app.state.jobs.jobs)
    keep = {s["job"] for r in (waiting, mid) for s in run_of(gc, r).meta["steps"].values()}
    gone = {s["job"] for s in run_of(gc, old).meta["steps"].values()}
    last = started(gc, pid, prompt="ALLDROP", **views(2))  # 끝난 실행 old · mid 중 최근 1개(mid)만 남김
    assert not gone & set(gc.app.state.jobs.jobs) and keep <= set(gc.app.state.jobs.jobs)
    assert all(not old_jobs[j].dir.exists() for j in gone)
    assert (env.var / "runs" / old / "verdicts.json").exists()
    z = gc.get(f"/api/synth/runs/{old}/approved.zip")  # 승인 0장: 지운 그림을 찾지 않는다(판정 기록만, 조각 15 장별 작업)
    assert z.status_code == 200 and zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["verdicts.json"]
    assert [{r["images"] for r in gc.get(f"/api/synth/verdicts?run={x}").json()["rows"]} for x in (old, mid)] == [{False}, {True}]
    wait_run(gc, last, "done")


@ENGINE
def test_own_and_input(gc, env):
    r = gc.post("/api/runs", json={"flow": "yolo_synth", "input": POSE | GRID | {"background": "bg.png", "prompt": ""}},
                headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (400, "이 흐름은 합성 화면에서만 시작합니다")
    flows_ = {f["name"]: f for f in gc.get("/api/workflows").json()["flows"]}
    assert flows_["yolo_synth"]["own"] is True and flows_["sample"]["own"] is False
    assert flows_["sample"]["track"] is None and flows_["public_docs"]["track"][-1][0] == "디자인"  # 단계 줄 묶음(공공문서만)
    rid = started(gc, first_preview(gc), prompt="")
    inp = run_of(gc, rid).meta["input"]
    assert (inp["background"], inp["prompt"], inp["count"]) == ("bg.png", "", 4)
    listed = {x["id"]: x for x in gc.get("/api/workflows").json()["runs"]}[rid]  # 2D 실행 목록 줄 글: 자세 · 장 수
    assert (listed["posture"], listed["count"]) == (inp["posture"], 4) and inp["posture"]
    wait_run(gc, rid, "waiting")
    r = gc.post(f"/api/runs/{rid}/cancel", headers=ORIGIN)
    assert r.status_code == 202
    wait_run(gc, rid, "cancelled")
    rows = gc.get(f"/api/synth/verdicts?run={rid}").json()["rows"]  # 샘플 확인에서 취소해도 샘플 두 줄 기록은 남는다
    assert [r["verdict"] for r in rows if r["run"] == rid] == ["미판정"] * 2


ALL = {k: jobs.BODY_BATCH["fields"][k]["options"] for k in (*jobs.CONDITIONS, *jobs.PERSON)}  # 조건을 모두 켬: 288가지


@ENGINE
@pytest.mark.parametrize("change, status", [
    ({"background": None}, 400), ({"n": 1000}, 400), ({"prompt": "a man running"}, 202), ({"prompt": "그림자 없이"}, 400),
    ({"prompt": 5}, 400), ({"prompt": "가" * 2001}, 400), ({"prompt": "a brunette woman"}, 202), ({"prompt": None}, 400),
    ({"prompt": unicodedata.normalize("NFD", "그림자")}, 400), ({"prompt": "달리는 사람"}, 202), ({"prompt": "ｓｈａｄｏｗ"}, 400),
    ({"weather": ["맑음", "구름", "비"], "time": ["점심", "야간"], "gender": ["남", "여"]}, 202),  # K = 4 × 3 × 2 × 2 = 48
    ({**views(12), "weather": ["맑음", "구름", "비", "눈"], "time": ["새벽", "아침", "점심", "해질녘", "저녁"]}, 202),  # K = 240
    ({**views(12, 2), "weather": ["맑음", "구름", "비", "눈"], "time": ["새벽", "아침", "점심"]}, 202),  # K = 288(옛 상한 240 밖)
    ({**views(1), "heads": [str(a) for a in range(0, 350, 10)], "dist_n": 1, **ALL}, 400),  # K = 35 × 288 = 10080
    ({**views(1), "pitch_n": 1}, 202), ({"clothes": ["빨간"]}, 400), ({"clothes": []}, 400), ({"gender": ["무관"]}, 400),
    ({"gender": ["남", "여"], "clothes": ["밝은", "어두운"]}, 202), ({"scale": 0.5}, 202), ({"scale": 0.49}, 400)])
def test_start_refusals(gc, change, status):
    pid = first_preview(gc, **({"background": None} if "background" in change else {}))
    r = make(gc, pid, change.get("prompt", "사람"), **{k: v for k, v in change.items() if k != "prompt"})
    assert r.status_code == status, r.text
    if "heads" in change and status == 400:
        assert r.json()["detail"] == "만들 장 수(경우 수)가 10080장입니다. 한 번에 10000장까지라 방향 · 조건을 줄여 주세요"
    elif "clothes" in change and status == 400:
        assert r.json()["detail"] == "칸 값이 맞지 않습니다: 옷"
    if status == 400:
        assert gc.app.state.flows.runs == {} and tools_of(gc, "body_batch") == []
    else:
        wait_run(gc, r.json()["run"], "waiting")


@ENGINE
def test_sample_heads(gc):
    """조각 62: samples = 고른 몸 방향 가운데 1 ~ 2개
    -> 실행 입력 · 샘플 · 생성 작업 칸(각도 순). 고른 방향 밖 · 3개 · 겹침 · 빈 목록 · 글자가 아님은 400(아무것도 시작 안 함), 없으면 칸 없음"""
    pid = first_preview(gc)
    for bad in (["45"], ["0", "90", "0"], ["0", "0"], [], "0", [0], ["0", "90", "180"]):
        r = make(gc, pid, samples=bad, heads=["0", "90", "180"])
        assert (r.status_code, r.json()["detail"]) == (400, "샘플 몸 방향은 고른 몸 방향 가운데 1 ~ 2개입니다"), bad
    assert gc.app.state.flows.runs == {} and tools_of(gc, "body_batch") == []
    rid = started(gc, pid, samples=["180", "0"], heads=["0", "90", "180"])
    m = wait_run(gc, rid, "waiting")
    assert m["input"]["samples"] == ["0", "180"]
    jids = gc.get(f"/api/runs/{rid}").json()["run"]["jobs"]
    assert sent_of(gc, jids["sample"])["samples"] == ["0", "180"] and "samples" not in sent_of(gc, jids["batch"])  # 묶음 칸 아님
    gc.post(f"/api/runs/{rid}/cancel", headers=ORIGIN)
    wait_run(gc, rid, "cancelled")
    rid = started(gc, pid)  # 안 보내면 예전처럼(섞인 차례)
    wait_run(gc, rid, "waiting")
    assert run_of(gc, rid).meta["input"]["samples"] is None
    assert sent_of(gc, gc.get(f"/api/runs/{rid}").json()["run"]["jobs"]["sample"])["samples"] is None  # 작업 칸은 빈 값


def test_preview_background_size_must_be_1280_by_720(gc, env):
    pid = first_preview(gc)
    path = env.var / "synth" / "body" / "out" / pid / "result.json"
    res = json.loads(path.read_bytes())
    path.write_text(json.dumps(res | {"bg_size": [640, 480]}), encoding="utf-8")
    r = make(gc, pid)
    assert r.status_code == 400 and "1280" in r.json()["detail"]


def test_banned_words_message(gc):
    r = make(gc, first_preview(gc), "Shadows and RUNNING")
    assert (r.status_code, r.json()["detail"]) == (400, "프롬프트에 쓰지 않는 낱말: Shadows")


def test_gen_off_keeps_batch_only(env, tmp_path, monkeypatch, procs):
    """생성 꺼짐(생성 칸 없음): [이대로 시작]은 지금처럼 3D 묶음만 -> {id}"""
    d = tmp_path / "hbm"
    d.mkdir()
    monkeypatch.setattr(jobs, "BODY", jobs.BODY | {"script": str(HERE / "fake_body.py")})
    monkeypatch.setattr(jobs, "BODY_BATCH", jobs.BODY_BATCH | {"script": str(HERE / "fake_body.py")})
    edit_config(env, m3d_python=sys.executable, blender_exe=str(d / "blender"), hbm_blend=str(d / "model.blend"))
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/synth").json()["batch"]["gen"]["on"] is False
        r = c.post("/api/synth/batch", json={"config": POSE | GRID | filled(),
                                             "preview": preview(c, 1, values=JOINTS).json()["id"], "prompt": "running"},
                   headers=ORIGIN)
        assert r.status_code == 202 and set(r.json()) == {"id"}
        wait_job(c, r.json()["id"])
        assert c.app.state.flows.runs == {}


def test_fake_result_shape_matches_doc(gc):
    """가짜 생성기 결과 꼴 = docs/gen2d.md 4.4절 R"""
    doc = {"count", "made", "prompts", "prompt_frame", "settings", "timing", "env", "items"}
    item = {"name", "i", "head", "pitch", "dist", "conditions", "cls", "attempts", "drop", "img", "label", "layer", "box",
            "plan_box", "score", "applied"}
    batch = gc.app.state.jobs.start("body_batch", POSE | GRID | filled() | {"background": "bg.png"})
    wait_job(gc, batch)
    jid = gc.app.state.jobs.start("zimage_gen", {"batch": batch, "background": "bg.png", "prompt": "DROP"})
    assert isinstance(jid, str), jid
    wait_job(gc, jid)
    res = json.loads((gc.app.state.jobs.jobs[jid].dir / "out" / "result.json").read_bytes())
    assert set(res) == doc and all(set(x) == item for x in res["items"])
    assert set(res["env"]) == {"torch", "diffusers", "transformers", "ultralytics", "gpu", "crop_wide"}
    assert type(res["env"]["crop_wide"]) is int  # 1.5배 패치가 불린 수
    assert set(res["settings"]) == {"steps", "guidance", "cscale", "cscale_early", "depth_smooth", "grow", "n", "tries", "seg_conf", "drop", "post",
                                    "person"}
    assert set(res["settings"]["person"]) == {"who", "clothes", "height", "scale"} and set(res["prompt_frame"]) == {"head", "user", "scene",
                                                                                                         "tail"}
    assert set(res["timing"]) == {"load_s", "per_s", "total_s", "embed_s"} and res["count"] == 4  # count 없는 job.json = 보기 수
    assert [x["name"][:6] for x in res["items"]] == ["n0001_", "n0002_", "n0003_", "n0004_"]
    assert set(res["prompts"]) == {x["name"] for x in res["items"]} and all(tuple(x["conditions"]) == COND5 for x in res["items"])
    assert set(res["settings"]["drop"]) == {"person_conf", "pick_iou", "min_px", "blob", "fit_iou", "fit_area", "arm_far", "arm_hand", "face_conf"}
    assert set(res["settings"]["post"]) == {"time", "cloud", "ir", "weather", "bright", "snow_v", "dark_to", "ir_floor", "ir_lift", "gain",
                                            "bright_gain", "harmonize", "snow_look", "snow_cscale", "snow_prompt"}
    assert set(res["items"][0]["score"]) == {"box_iou", "mask_iou", "area_ratio", "conf", "oks", "vis_diff", "vis_tex"}
    out = gc.app.state.jobs.jobs[jid].dir / "out"
    for x in res["items"]:  # 층(조각 13): 통과 장만
        assert x["layer"] == (None if x["drop"] else f"layer/{x['name']}.png")
        assert (out / "layer" / f"{x['name']}.png").is_file() is (x["drop"] is None)


# 장 수 N · 샘플 확인 · 24장씩(조각 15) -----------------------------------------------------
def spans(c, rid: str) -> dict:
    """실행의 생성 작업 열쇠 -> (count, start, stop)"""
    return {k: tuple(sent_of(c, s["job"])[x] for x in ("count", "start", "stop"))
            for k, s in run_of(c, rid).meta["steps"].items() if k != "batch"}


@ENGINE
def test_fifty_images_in_three_jobs(gc, env):
    """K = 보기 5 × 시간 5 × 카메라 2 = 50: 샘플 2장 -> 승인 -> generate 24 · generate_2 24 -> 갤러리 50장(장마다 job) -> 기록 ·
    zip이 작업 셋에서"""
    pid = first_preview(gc)
    rid = started(gc, pid, time=["새벽", "아침", "점심", "해질녘", "저녁"], camera=["RGB", "적외선"], **views(5))
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    assert (ask["kind"], ask["count"], len(ask["candidates"])) == ("sample", 50, 2)
    first, second = (c["conditions"] for c in ask["candidates"])
    assert sum(first[k] != second[k] for k in COND5) == 2  # 샘플 둘째 장 = 첫 장과 가장 다른 줄(시간 · 카메라 둘 다)
    assert resume(gc, rid).status_code == 202
    wait_run(gc, rid, "waiting")
    d = gc.get(f"/api/runs/{rid}").json()["run"]
    jids = d["jobs"]
    assert list(jids) == ["batch", "sample", "generate", "generate_2"]
    assert spans(gc, rid) == {"sample": (50, 0, 2), "generate": (50, 2, 26), "generate_2": (50, 26, 50)}
    cards = d["ask"]["candidates"]
    assert d["ask"]["kind"] == "gallery" and len(cards) == 50 and d["ask"]["drops"] == []
    assert [c["name"][:5] for c in cards] == [f"n{i:04d}" for i in range(1, 51)]
    assert collections.Counter(c["job"] for c in cards) == {jids["sample"]: 2, jids["generate"]: 24, jids["generate_2"]: 24}
    names = [c["name"] for c in cards]
    assert resume(gc, rid, decisions=dict.fromkeys(names, "approve")).status_code == 202
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    assert len(v["rows"]) == 50 and all(set(r) == ROW and tuple(r["conditions"]) == COND5 for r in v["rows"])
    assert [r["job"] for r in v["rows"]] == [c["job"] for c in cards] and len(v["timing"]) == 3
    for key, want in (("time", [10] * 5), ("camera", [25, 25])):  # 모든 경우 한 번씩
        assert sorted(collections.Counter(r["conditions"][key] for r in v["rows"]).values()) == want, key
    assert len({(r["head"], r["pitch"], r["dist"]) for r in v["rows"]}) == 5 and len(v["prompts"]) == 50
    z = zipfile.ZipFile(io.BytesIO(gc.get(f"/api/synth/runs/{rid}/approved.zip").content))
    assert sorted(z.namelist()) == sorted([f"images/{n}.jpg" for n in names] + [f"labels/{n}.txt" for n in names] +
                                          ["verdicts.json"])
    r = gc.post("/api/datasets", json={"name": "fifty", "runs": [rid]}, headers=ORIGIN)
    assert r.status_code == 201 and sum(r.json()["stats"]["images"].values()) == 1  # 가짜 그림 50장이 같은 바이트(한 장만)


@ENGINE
def test_sample_reject_ends_with_two_rows(gc, env):
    rid = started(gc, first_preview(gc), **views(12, 2))
    wait_run(gc, rid, "waiting")
    names = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    for bad in (None, {names[0]: "옷 색"}, {**dict.fromkeys(names, "옷 색"), "zz": "옷 색"}):  # 조각 42: [그만두기]도 두 장 모두 사유
        r = resume(gc, rid, "reject", feedback="옷 색이 이상함", **({} if bad is None else {"reasons": bad}))
        assert (r.status_code, r.json()["detail"]) == (422, "그만두는 사유를 보내세요"), bad
    assert resume(gc, rid, "reject", feedback="옷 색이 이상함", reasons=dict.fromkeys(names, "옷 색")).status_code == 202
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    assert [r["verdict"] for r in v["rows"]] == ["거부"] * 2 and v["feedback"] == "옷 색이 이상함"
    assert [r["reason"] for r in v["rows"]] == ["옷 색"] * 2
    assert list(run_of(gc, rid).meta["steps"]) == ["batch", "sample"] and len(tools_of(gc, "zimage_gen")) == 1


@ENGINE
def test_sample_approve_keeps_feedback(gc, env):
    """샘플 확인 [N장 만들기]의 의견도 기록에 남는다: 갤러리 미판정 기록부터, 갤러리 의견과 줄바꿈으로 이어서"""
    rid = started(gc, first_preview(gc), **views(3))
    wait_run(gc, rid, "waiting")
    assert resume(gc, rid, feedback="야간 너무 어두움").status_code == 202
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    assert ask["kind"] == "gallery" and verdicts_of(gc, rid)["feedback"] == "야간 너무 어두움"
    names = [c["name"] for c in ask["candidates"]]
    assert resume(gc, rid, decisions=dict.fromkeys(names, "approve"), feedback="좋음").status_code == 202
    wait_run(gc, rid, "done")
    assert verdicts_of(gc, rid)["feedback"] == "야간 너무 어두움\n좋음"


@ENGINE
@pytest.mark.parametrize("count", [1, 2, 3])
def test_small_counts(gc, count):
    """N ≤ 2면 샘플 작업이 전부(샘플 확인 없음), N = 3이면 샘플 확인 뒤 1장"""
    rid = started(gc, first_preview(gc), **views(count))
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    if count == 3:
        assert ask["kind"] == "sample"
        assert resume(gc, rid).status_code == 202
        wait_run(gc, rid, "waiting")
        ask = run_of(gc, rid).meta["ask"]
    assert ask["kind"] == "gallery" and len(ask["candidates"]) == count
    want = {"sample": (count, 0, min(2, count))} | ({"generate": (3, 2, 3)} if count == 3 else {})
    assert spans(gc, rid) == want


@ENGINE
def test_last_chunk_eviction_redoes_only_that_job(gc, procs):
    """마지막 작업(generate_2)이 학습 큐 때문에 비켜도 앞 작업은 다시 돌지 않는다(열쇠마다 결과를 받음)"""
    rid = started(gc, first_preview(gc), prompt="TAIL", weather=["맑음", "구름", "비"], time=["아침", "점심", "저녁"],
                  **views(3))  # K = 27
    wait_run(gc, rid, "waiting")
    assert resume(gc, rid).status_code == 202
    steps = lambda: run_of(gc, rid).meta["steps"]  # noqa: E731
    wait_for(lambda: "generate_2" in steps() and gc.app.state.jobs.jobs[steps()["generate_2"]["job"]].meta.get("pid"), 60,
             "마지막 작업")
    before = {k: s["job"] for k, s in steps().items()}
    procs.lines = [RUNNER]
    wait_for(lambda: run_of(gc, rid).meta.get("wait") == QUEUE_BUSY, 30, "다시 대기")
    procs.lines = []
    wait_run(gc, rid, "waiting", timeout=90)
    after = {k: s["job"] for k, s in steps().items()}
    assert {k: after[k] == before[k] for k in after} == {"batch": True, "sample": True, "generate": True, "generate_2": False}
    assert sorted(j.meta["id"] for j in tools_of(gc, "zimage_gen")) == sorted(after[k] for k in after if k != "batch")
    assert len(run_of(gc, rid).meta["ask"]["candidates"]) == 27


@ENGINE
def test_sample_gate_answers(gc):
    """샘플 확인은 승인 · 거부만(후보 밖 장의 판정은 422). 다른 실행이 돌아도 [N장 만들기]를 받는다(합성 흐름 queue): 생성 작업은
    그 실행이 비킨 뒤에 건다"""
    pid = first_preview(gc)
    a = started(gc, pid)
    wait_run(gc, a, "waiting")
    b = started(gc, pid, prompt="SLOW", **views(2))
    assert run_of(gc, b).meta["status"] == "running"
    names = [c["name"] for c in run_of(gc, a).meta["ask"]["candidates"]]
    assert resume(gc, a, decisions=dict.fromkeys([*names, "zz"], "approve")).status_code == 422
    r = resume(gc, a)
    assert r.status_code == 202, r.text
    wait_run(gc, a, "waiting")
    wait_run(gc, b, "waiting")
    assert run_of(gc, a).meta["ask"]["kind"] == "gallery"


@ENGINE
def test_sample_verdicts_carry_to_gallery(gc):
    """샘플 확인에서 미리 한 장별 판정(조각 81: 일부 장만이어도 됨)은 바로 기록되고 갤러리 멈춤의
    pre에 실려 가 화면이 채워 보인다. 갤러리 답이 최종(바꿀 수 있음)"""
    pid = first_preview(gc)
    rid = started(gc, pid)
    wait_run(gc, rid, "waiting")
    two = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    r = resume(gc, rid, decisions={two[0]: "reject"}, reasons={two[0]: " 몸 깨짐 "})
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    assert ask["kind"] == "gallery" and ask["pre"] == {"decisions": {two[0]: "reject"}, "reasons": {two[0]: "몸 깨짐"}}
    rows = verdicts_of(gc, rid)["rows"]  # 갤러리 판정 전 기록에도 샘플 판정이 남는다(취소해도 취소 탭이 셈)
    assert [(x["verdict"], x["reason"]) for x in rows[:2]] == [("거부", "몸 깨짐"), ("미판정", None)]
    assert all(x["verdict"] in ("미판정", "자동 탈락") for x in rows[2:])
    names = [c["name"] for c in ask["candidates"]]
    assert names[:2] == two and resume(gc, rid, decisions=dict.fromkeys(names, "approve")).status_code == 202  # 최종 답이 이김
    wait_run(gc, rid, "done")
    assert {x["verdict"] for x in verdicts_of(gc, rid)["rows"]} <= {"승인", "자동 탈락"}
    b = started(gc, pid)  # 판정 없이 계속하면 pre 없음
    wait_run(gc, b, "waiting")
    assert resume(gc, b).status_code == 202
    wait_run(gc, b, "waiting")
    assert "pre" not in run_of(gc, b).meta["ask"]


@ENGINE
def test_boxes_carry_to_gallery_and_rewrite_labels(gc):
    """조각 103: 고친 상자는 판정처럼 답에 실어 보낸다. 샘플에서 고친 상자는
    갤러리 멈춤의 pre.boxes로 넘어가고, 갤러리 답이 최종: 판정 줄 box = 고친 값(box_auto = 자동 상자), 그 장의 라벨 파일을 다시 쓴다"""
    pid = first_preview(gc)
    rid = started(gc, pid)
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    two, auto = [c["name"] for c in ask["candidates"]], {c["name"]: c["box"] for c in ask["candidates"]}
    for bad in ({"zz": [0, 0, 10, 10]}, {two[0]: [10, 10, 10, 20]}, {two[0]: [-1, 0, 10, 10]}, {two[0]: [0, 0, 1281, 10]},
                {two[0]: [0, 0, 10, 721]}, {two[0]: [0, 0, 10]}):
        assert resume(gc, rid, boxes=bad).status_code == 422, bad
    assert resume(gc, rid, "reject", reasons=dict.fromkeys(two, "x"), boxes={two[0]: [0, 0, 10, 10]}).status_code == 422  # 그만두기는 안 받음
    assert resume(gc, rid, boxes={two[0]: [100, 50, 300, 250]}).status_code == 202  # 판정 없이 상자만
    wait_run(gc, rid, "waiting")
    ask = run_of(gc, rid).meta["ask"]
    assert ask["kind"] == "gallery" and ask["pre"] == {"decisions": {}, "reasons": {}, "boxes": {two[0]: [100, 50, 300, 250]}}
    assert ask["candidates"][0]["box"] == auto[two[0]]  # 후보의 자동 상자는 그대로([상자 되돌리기])
    names = [c["name"] for c in ask["candidates"]]
    r = resume(gc, rid, decisions=dict.fromkeys(names, "approve"), boxes={two[0]: [128, 72, 640, 360], names[2]: [0, 0, 1280, 720]})
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "done")
    rows = {x["name"]: x for x in verdicts_of(gc, rid)["rows"]}
    assert (rows[two[0]]["box"], rows[two[0]]["box_auto"]) == ([128, 72, 640, 360], auto[two[0]])  # 최종 답이 이김
    assert rows[two[1]]["box"] == auto[two[1]] and "box_auto" not in rows[two[1]]
    label = lambda n: Path(gc.app.state.jobs.file(gc.app.state.jobs.jobs[rows[n]["job"]], f"label/{n}.txt")).read_text()
    cls = label(two[1]).split()[0]
    assert label(two[0]) == f"{cls} 0.300000 0.300000 0.400000 0.400000\n" and label(names[2]) == f"{cls} 0.500000 0.500000 1.000000 1.000000\n"


@ENGINE
def test_sample_verdicts_survive_cancel_during_generate(gc):
    """샘플 확인에서 한 판정은 승인하자마자 기록된다(조각 81): 갤러리에 닿기 전인 생성 중에 취소해도 판정 기록에 남고 취소 탭이 센다"""
    rid = started(gc, first_preview(gc), prompt="SLOW", **views(12))
    wait_run(gc, rid, "waiting")
    two = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    assert resume(gc, rid, decisions={two[0]: "reject"}, reasons={two[0]: "몸 깨짐"}).status_code == 202
    wait_for(lambda: run_of(gc, rid).meta["node"] == "generate", 30, "생성 단계")  # 기록은 샘플 확인 단계가 끝나기 전에 쓴다
    first = verdicts_of(gc, rid)["rows"][0]
    assert run_of(gc, rid).meta["status"] == "running" and (first["name"], first["verdict"], first["reason"]) == (two[0], "거부", "몸 깨짐")
    assert gc.post(f"/api/runs/{rid}/cancel", headers=ORIGIN).status_code == 202
    wait_run(gc, rid, "cancelled")
    m = gc.get("/api/synth/misses").json()
    assert {"reason": "몸 깨짐", "n": 1, "auto": False} in m["rank"] and m["runs"]["cancelled"] == 1
    assert [it["name"] for it in m["items"]["몸 깨짐"]] == [two[0]]


@ENGINE
def test_poses_start_back_to_back(gc):
    """합성 흐름은 다른 실행이 돌아도 시작을 받고(409 아님), 뒤 실행의 작업은
    앞 실행이 판정 대기가 된 뒤에 건다(건 순서대로)"""
    pid = first_preview(gc)
    a = started(gc, pid, prompt="SLOW")
    b = started(gc, pid)
    assert run_of(gc, a).meta["status"] == "running"
    wait_run(gc, a, "waiting")
    wait_run(gc, b, "waiting")
    job = lambda rid, key: gc.app.state.jobs.jobs[run_of(gc, rid).meta["steps"][key]["job"]].meta  # noqa: E731
    assert job(b, "batch")["started"] >= job(a, "sample")["ended"]


@ENGINE
def test_sample_reject_while_another_run_is_busy(gc, monkeypatch):
    """[그만두기]는 기록만 남기고 끝난다(생성 작업 · 턴 없음). 다른 실행이 돌아도 받는다(합성 흐름은 승인 · 거부 모두)"""
    rid = started(gc, first_preview(gc))
    wait_run(gc, rid, "waiting")
    monkeypatch.setattr(flows.Runs, "_busy", lambda self, lane: "시험 흐름")  # 다른 실행이 도는 중(실제 동시 실행은 위 시험들)
    names = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    r = resume(gc, rid, "reject", feedback="그만", reasons=dict.fromkeys(names, "x"))
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    assert [x["verdict"] for x in v["rows"]] == ["거부"] * 2 and v["feedback"] == "그만"
    assert gc.get("/api/synth/verdicts").json()["said"] == {rid: "그만"}  # 의견을 실행마다 모아 준다
    assert list(run_of(gc, rid).meta["steps"]) == ["batch", "sample"] and len(tools_of(gc, "zimage_gen")) == 1


@ENGINE
def test_full_count_gallery_saves(gc):
    """K = 240(보기 12 × 날씨 4 × 시간 5): 작업 11개, 갤러리 판정 240장 저장이 422가 아님(flow_schema.Resume 상한 = COUNT_MAX)"""
    rid = started(gc, first_preview(gc), weather=["맑음", "구름", "비", "눈"], time=["새벽", "아침", "점심", "해질녘", "저녁"],
                  **views(12))
    wait_run(gc, rid, "waiting")
    assert resume(gc, rid).status_code == 202
    wait_run(gc, rid, "waiting", timeout=180)
    names = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    assert len(names) == 240 and len(run_of(gc, rid).meta["steps"]) == 12  # 묶음 + 샘플 + 생성 10
    r = resume(gc, rid, decisions=dict.fromkeys(names, "reject"), reasons=dict.fromkeys(names, "자세 어색"))
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "done")
    assert len(verdicts_of(gc, rid)["rows"]) == 240


# 옛 실행 호환(docs/gen2d.md 16절) -------------------------------------------------------------
def old_flow(monkeypatch) -> dict:
    """등록표를 조각 15 전으로: 옛 그래프 · 칸(사람 칸 · count 없음). 돌려 둘 새 등록표를 낸다"""
    new = flows.FLOWS["yolo_synth"]
    old = new | {"graph": OLD_GRAPH, "fields": {k: f for k, f in new["fields"].items() if k not in jobs.PERSON and k != "count"},
                 "steps": [["batch", "3D 묶음"], ["generate", "생성"], ["gallery", "판정"], ["record", "기록"]]}
    monkeypatch.setitem(flows.FLOWS, "yolo_synth", old)
    return new


def old_start(c, prompt: str) -> str:
    rid = c.app.state.flows.start("yolo_synth", POSE | GRID | filled() | {"background": "bg.png", "prompt": prompt}, own=True)
    assert isinstance(rid, str), rid
    return rid


@ENGINE
def test_old_gallery_run_finishes_on_new_graph(gc, env, monkeypatch):
    """옛 그래프로 갤러리 대기까지 -> 새 그래프로 바꿈 -> 판정 저장 -> 끝. 줄 job = gen · 조건 3칸 · zip · 비교 줄 · 데이터셋"""
    new = old_flow(monkeypatch)
    rid = old_start(gc, "OLD")
    m = wait_run(gc, rid, "waiting")
    assert "count" not in m["input"] and "clothes" not in m["input"] and list(m["steps"]) == ["batch", "generate"]
    names = [c["name"] for c in m["ask"]["candidates"]]
    assert len(names) == 4 and all("job" not in c for c in m["ask"]["candidates"])
    monkeypatch.setitem(flows.FLOWS, "yolo_synth", new)
    r = resume(gc, rid, decisions={n: "approve" if i % 2 == 0 else "reject" for i, n in enumerate(names)},
               reasons={n: "빛 · 색" for n in names[1::2]})
    assert r.status_code == 202, r.text
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    gen = m["steps"]["generate"]["job"]
    assert v["gen"] == gen and [r["job"] for r in v["rows"]] == [gen] * 4 and [r["name"] for r in v["rows"]] == names
    assert all(tuple(r["conditions"]) == ("weather", "time", "camera") for r in v["rows"])
    assert [r["verdict"] for r in v["rows"]] == ["승인", "거부", "승인", "거부"] and len(tools_of(gc, "zimage_gen")) == 1
    path = run_of(gc, rid).dir / "verdicts.json"  # 옛 record가 쓴 꼴(줄에 job 없음)도 같게
    path.write_text(json.dumps(v | {"rows": [{k: x for k, x in r.items() if k != "job"} for r in v["rows"]]}), encoding="utf-8")
    for _ in range(2):
        z = gc.get(f"/api/synth/runs/{rid}/approved.zip")
        assert z.status_code == 200 and len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 5
        assert [r["images"] for r in gc.get(f"/api/synth/verdicts?run={rid}").json()["rows"]] == [True] * 4
        path.write_text(json.dumps(v), encoding="utf-8")
    r = gc.post("/api/datasets", json={"name": "old_run", "runs": [rid]}, headers=ORIGIN)
    assert r.status_code == 201, r.text


@ENGINE
def test_old_failed_generate_continues_on_new_graph(gc, monkeypatch):
    """옛 그래프의 생성 단계 실패 -> 새 그래프 [이어 하기] -> 상태에 result가 없어 0부터 보기 수(4장) 작업 1개, 샘플 확인 없이 갤러리"""
    new = old_flow(monkeypatch)
    rid = old_start(gc, "NOCOUNT")  # 옛 그래프는 count를 보내지 않는다: 가짜 생성기가 종료 1
    m = wait_run(gc, rid, "failed")
    assert m["node"] == "generate" and m["resumable"] is True
    failed = m["steps"]["generate"]["job"]
    monkeypatch.setitem(flows.FLOWS, "yolo_synth", new)
    assert resume(gc, rid, "continue").status_code == 202
    m = wait_run(gc, rid, "waiting")
    assert m["ask"]["kind"] == "gallery" and list(m["steps"]) == ["batch", "generate"] and len(m["ask"]["candidates"]) == 4
    assert spans(gc, rid) == {"generate": (4, 0, 4)} and [j.meta["id"] for j in tools_of(gc, "zimage_gen")] != [failed]
    assert len(tools_of(gc, "zimage_gen")) == 1  # 앞 실패 작업은 지움
    names = [c["name"] for c in m["ask"]["candidates"]]
    assert resume(gc, rid, decisions=dict.fromkeys(names, "approve")).status_code == 202
    wait_run(gc, rid, "done")
    v = verdicts_of(gc, rid)
    assert v["gen"] == m["steps"]["generate"]["job"] and {r["job"] for r in v["rows"]} == {v["gen"]}


# 수정안(조각 26): 의견 · 거부 · 자동 탈락 -> 조건 카드 칸의 바꿀 값 -----------------------------------------
CARD = {"posture": "stand", "heads": ["0", "30", "60"], "weather": ["맑음", "비"], "time": ["점심"], "camera": ["RGB"],
        "clothes": ["무관"], "gender": ["남"]}


def advise(c, prompt="a person in a blue jacket", **config):
    return c.post("/api/synth/advise", json={"config": CARD | config, "prompt": prompt}, headers=ORIGIN)


def record(c, rid: str, rows: list, feedback: str = "") -> None:
    """끝난 실행의 판정 기록을 바꿔 적는다: rows = (몸 방향, 날씨, 판정, 사유: 자동 탈락이면 탈락 사유 · 거부면 적은 사유)"""
    doc = verdicts_of(c, rid)
    one = doc["rows"][0]
    doc["rows"] = [one | {"head": float(h), "conditions": one["conditions"] | {"weather": w}, "verdict": v,
                          "drop": d if v == "자동 탈락" else None, "reason": d if v == "거부" else None} for h, w, v, d in rows]
    (run_of(c, rid).dir / "verdicts.json").write_text(json.dumps(doc | {"feedback": feedback}, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def told(gc, gen_cfg):
    """일어섬 실행 하나: 60도 4장 중 3장이 나쁨(탈락 2 · 사유 없는 옛 거부 1), 0도 4장은 좋음, 미판정 1장(세지 않음), 의견 하나"""
    rid = started(gc, first_preview(gc), **views(4))
    wait_run(gc, rid, "waiting")
    names = [c["name"] for c in run_of(gc, rid).meta["ask"]["candidates"]]
    assert resume(gc, rid, "reject", feedback="옷이 배경에 묻혀요", reasons=dict.fromkeys(names, "x")).status_code == 202
    wait_run(gc, rid, "done")
    record(gc, rid, [(60, "맑음", "자동 탈락", "틀 어긋남"), (60, "비", "자동 탈락", "조각남"), (60, "비", "거부", None), (60, "비", "승인", None),
                     *[(0, "맑음", "승인", None)] * 4, (60, "맑음", "미판정", None)], "옷이 배경에 묻혀요")
    return rid


def plans(env, *changes, note="") -> None:
    set_ctl(env, structured={"changes": [{"field": f, "value": v, "why": w} for f, v, w in changes], "note": note})


def test_advice_from_opinions_and_drops(gc, gen_cfg, told):
    plans(gen_cfg, ("heads", ["0", "30"], "60도가 많이 어긋남"), ("prompt", ["a person in a bright orange jacket"], "배경과 구분"),
          ("clothes", ["밝은"], "옷이 묻힘"), note="사람을 조금 키워 보세요")
    before, n = gc.get("/api/synth").json()["draft"], len(gc.app.state.flows.runs)
    r = advise(gc)
    assert r.status_code == 200, r.text
    assert r.json() == {"note": "사람을 조금 키워 보세요", "changes": [
        {"field": "heads", "value": ["0", "30"], "why": "60도가 많이 어긋남", "bad": [[3, 4], [0, 4]]},  # 빼는 값 · 남는 값의 [나쁜 장, 장]
        {"field": "prompt", "value": "a person in a bright orange jacket", "why": "배경과 구분", "bad": None},
        {"field": "clothes", "value": ["밝은"], "why": "옷이 묻힘", "bad": [[3, 8], [0, 0]]}]}
    assert gc.get("/api/synth").json()["draft"] == before and len(gc.app.state.flows.runs) == n  # 보이기만 한다
    [call] = calls(gen_cfg)
    said = call["stdin"]
    assert "일어섬" in said and "옷이 배경에 묻혀요" in said and "a person in a blue jacket" in said
    assert "60: 4장 중 3(틀 어긋남 1 · 조각남 1 · 사유 없음 1)" in said and "0: 4장 중 0" in said
    argv = call["argv"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--model") + 1] == "sonnet"
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["properties"]["changes"]["items"]["properties"]["field"]["enum"] == ["heads", *COND5, "prompt"]


def test_advice_keeps_only_what_the_card_can_take(gc, gen_cfg, told):
    """목록 밖 값 · 지금과 같은 값 · 같은 칸 두 번 · 쓰지 않는 낱말 · 빈 목록은 버린다. 순서 · 앞뒤 빈칸은 등록표대로"""
    plans(gen_cfg, ("heads", ["400"], "x"), ("heads", ["60", "30", "0"], "x"), ("weather", ["황사"], "x"), ("time", [], "x"),
          ("prompt", ["a person with a long shadow"], "x"), ("prompt", ["one", "two"], "x"), ("posture", ["sit_floor"], "x"),
          ("camera", ["적외선", "RGB"], "가" * 500), ("camera", ["적외선"], "x"), note="가" * 500)
    assert advise(gc).json() == {"note": "가" * 200, "changes": [
        {"field": "camera", "value": ["RGB", "적외선"], "why": "가" * 200, "bad": None}]}


@pytest.mark.parametrize("shape", [{"changes": "x", "note": ""}, {"changes": [{"field": "heads"}], "note": ""}, {"changes": []},
                                   {"changes": [], "note": 5}, {"changes": [{"field": "heads", "value": [1], "why": ""}], "note": ""}])
def test_advice_refuses_bad_answers(gc, gen_cfg, told, shape):
    set_ctl(gen_cfg, structured=shape)
    r = advise(gc)
    assert r.status_code == 502 and "형식" in r.json()["detail"], r.text


def test_advice_needs_records_and_good_fields(gc, gen_cfg, told):
    plans(gen_cfg)
    for r in (advise(gc, weather=["황사"]), advise(gc, zz_secret=1), advise(gc, prompt="가" * 2001), advise(gc, posture=None),
              gc.post("/api/synth/advise", json={"config": {"posture": "stand"}, "prompt": ""}, headers=ORIGIN),
              gc.post("/api/synth/advise", json={"config": None, "prompt": ""}, headers=ORIGIN)):
        assert r.status_code == 400 and "zz_secret" not in r.text, r.text
    record(gc, told, [(60, "맑음", "승인", None)])  # 나쁜 장도 의견도 없음
    r = advise(gc)
    assert r.status_code == 400 and "기록이 없습니다" in r.json()["detail"], r.text
    assert calls(gen_cfg) == []
    record(gc, told, [(60, "맑음", "거부", None)])
    assert advise(gc, posture="sit_floor").status_code == 400  # 다른 자세의 탈락은 세지 않는다
    record(gc, told, [(60, "맑음", "승인", None)], "너무 어두워요")
    assert advise(gc, posture="sit_floor").status_code == 200  # 의견은 다른 자세 것도 본다(자세 이름과 같이)
    assert "일어섬" in calls(gen_cfg)[0]["stdin"]


# 취소 탭(조각 42): 안 쓴 이유 모음 -----------------------------------------------------------------
def test_reason_list(gc):
    """거부 사유 단추 목록(조각 81): 없으면 기본, 저장한 차례 그대로(앞뒤 빈칸 뗌),
    빈 목록 · 빈 사유 · 겹침 · 40자 넘음 · 20개 넘음 · 글이 아닌 값 · 안 보이는 글자(줄 바꿈 · 폭 없는 글자 · 짝 없는 서로게이트: 저장 때
    500이 났음, 조각 86)는 400(앞 목록 그대로). 20개 · 40자까지는 받고, 저장한 파일이 깨졌으면 기본"""
    got = lambda: gc.get("/api/synth/verdicts").json()["reasons"]
    put = lambda names: gc.post("/api/synth/reasons", json={"reasons": names}, headers=ORIGIN)
    assert got() == synth.REASONS == ["자세 어색", "몸 깨짐", "크기 · 위치", "빛 · 색", "합성 티", "그림자"]
    r = put([" 몸 깨짐 ", "팔이 짧음", "자세 어색"])
    assert r.status_code == 200 and r.json() == {"reasons": ["몸 깨짐", "팔이 짧음", "자세 어색"]}
    assert got() == ["몸 깨짐", "팔이 짧음", "자세 어색"]
    for bad in ([], [" "], ["a", "a "], ["가" * 41], [str(i) for i in range(21)], "몸 깨짐", [1], None, ["a\nb"], ["\u200b"]):
        assert put(bad).status_code == 400, bad
    raw = gc.post("/api/synth/reasons", content=b'{"reasons": ["\\ud800"]}', headers=ORIGIN | {"content-type": "application/json"})
    assert raw.status_code == 400, raw.text  # 짝 없는 서로게이트(시험 클라이언트는 글로 못 보내 바이트로)
    assert got() == ["몸 깨짐", "팔이 짧음", "자세 어색"]
    for edge in ([str(i) for i in range(20)], ["가" * 40]):
        assert put(edge).status_code == 200 and got() == edge, edge
    gc.app.state.synth.reasons_path.write_text('["a\\nb"', encoding="utf-8")  # 깨진 파일
    assert got() == synth.REASONS
    gc.app.state.synth.reasons_path.write_text('["a\\nb"]', encoding="utf-8")  # 손으로 고친 파일의 안 보이는 글자
    assert got() == synth.REASONS


def test_misses_groups_reasons_and_conditions(gc, gen_cfg, told):
    """판정한 장만 사유별로(많은 차례, 자동 탈락 표시 · 사유 없는 옛 거부는 '사유 없음') · 조건 값 표 · 근거 장(새것부터,
    사유마다 24장까지) · 기록 있는 자세 · 샘플에서 그만둔 · 취소한 실행 수"""
    record(gc, told, [(60, "맑음", "자동 탈락", "틀 어긋남"), (60, "비", "거부", "자세 어색"), (30, "비", "거부", "자세 어색"),
                      (0, "비", "거부", None), (0, "맑음", "승인", None), (0, "맑음", "미판정", None)])
    m = gc.get("/api/synth/misses").json()
    assert set(m) == {"rank", "table", "items", "postures", "runs"}
    assert m["rank"] == [{"reason": "자세 어색", "n": 2, "auto": False}, {"reason": "틀 어긋남", "n": 1, "auto": True},
                         {"reason": "사유 없음", "n": 1, "auto": False}]
    assert m["table"]["heads"] == {"60": {"n": 2, "bad": {"틀 어긋남": 1, "자세 어색": 1}}, "30": {"n": 1, "bad": {"자세 어색": 1}},
                                   "0": {"n": 2, "bad": {"사유 없음": 1}}}
    assert m["table"]["weather"] == {"맑음": {"n": 2, "bad": {"틀 어긋남": 1}}, "비": {"n": 3, "bad": {"자세 어색": 2, "사유 없음": 1}}}
    assert set(m["table"]) == {"heads", *COND5} and (m["postures"], m["runs"]) == (["stand"], {"stopped": 1, "cancelled": 0})
    [it, _] = m["items"]["자세 어색"]
    first = verdicts_of(gc, told)["rows"][0]
    name, job = first["name"], first["job"]
    assert it == {"run": told, "created": run_of(gc, told).meta["created"], "posture": "stand", "name": name, "job": job,
                  "img": f"img/{name}.jpg", "box": first["box"], "reason": "자세 어색", "auto": False, "head": 60.0,
                  "conditions": it["conditions"] | {"weather": "비"}, "images": True}  # box: 근거 장 작은 그림을 사람 쪽으로
    drop = m["items"]["틀 어긋남"][0]
    assert (drop["img"], drop["auto"], drop["box"]) == (f"gen/{name}_a0.jpg", True, None)  # 탈락: 생성 원본 전체
    assert gc.get("/api/synth/misses?posture=stand").json() == m
    assert gc.get("/api/synth/misses?posture=sit_floor").json()["rank"] == []  # 다른 자세
    record(gc, told, [(0, "맑음", "거부", "작음")] * 30)
    m = gc.get("/api/synth/misses").json()
    assert m["rank"] == [{"reason": "작음", "n": 30, "auto": False}] and len(m["items"]["작음"]) == synth.ITEMS_MAX == 24
