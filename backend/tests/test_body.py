"""새 엔진(Blender + CC0 인체, tools/design/3d/image/blender/): 등록 · 칸 · 명령 · kin과의 대조 · 실제 Blender 실행

- 늘: config 세 칸 검사 · 등록 조건 · 칸 모양 · 작업 명령(고정 칸) · 도구 스크립트 문법
- AGENT_DASH_M3D_PY(numpy · cv2 파이썬)가 있을 때: kin.py 자체 시험 · 등록표 범위 = kin 범위(kin을 하위 프로세스로 불러 JSON으로 받음)
- 그에 더해 AGENT_DASH_BLENDER · AGENT_DASH_HBM(Blender 실행 파일 · 인체 모델 .blend)이 있을 때: 실제 엔진으로 작업 실행기 1회 ·
  합성 미리보기 · 끌기 · 작은 묶음(걸린 시간은 -rP로 본다)
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.services import job_service as jobs
from app.services import synth_service as synth
from main import create_app
from conftest import ORIGIN, app_client, edit_config, job_events, login, start_job, wait_job
from fake_body import png

HERE = Path(__file__).resolve().parent
TOOL_DIR = jobs.TOOLS_DIR / "design" / "3d" / "image" / "blender"
PY = os.environ.get("AGENT_DASH_M3D_PY", "")
BLENDER, HBM = os.environ.get("AGENT_DASH_BLENDER", ""), os.environ.get("AGENT_DASH_HBM", "")
HAVE_PY = bool(PY) and Path(PY).is_file()
HAVE_BLENDER = HAVE_PY and bool(BLENDER and HBM) and Path(BLENDER).is_file() and Path(HBM).is_file()
needs_py = pytest.mark.skipif(not HAVE_PY, reason="AGENT_DASH_M3D_PY(numpy · cv2 파이썬)가 있어야 함")
needs_blender = pytest.mark.skipif(not HAVE_BLENDER, reason="AGENT_DASH_M3D_PY · AGENT_DASH_BLENDER · AGENT_DASH_HBM이 있어야 함")
BWRAP = pytest.mark.skipif(not (shutil.which("bwrap") and os.path.exists("/proc/self/stat")),
                           reason="리눅스 bwrap이 있어야 함(GPU 서버에서 돈다)")
POSTURES = ["stand", "sit_chair", "sit_floor", "lying_back", "lying_front", "lying_side_l", "lying_side"]
TAB = "b" * 16


def paths(tmp_path) -> dict:
    """config 세 칸: 없는 파일의 절대 경로(뜰 때는 형만 본다)"""
    return {"m3d_python": str(tmp_path / "py-mark" / "python"), "blender_exe": str(tmp_path / "blender-mark" / "blender"),
            "hbm_blend": str(tmp_path / "hbm-mark" / "model.blend")}


# 등록 · 칸 ---------------------------------------------------------------------
@pytest.mark.parametrize("bad", [{"blender_exe": "blender"}, {"blender_exe": ""}, {"blender_exe": 3},
                                 {"blender_exe": [sys.executable]}, {"blender_exe": sys.executable + "\0"},
                                 {"hbm_blend": "model.blend"}, {"hbm_blend": ""}, {"hbm_blend": 1.5},
                                 {"hbm_blend": str(HERE) + "\0"}])
def test_config_checks(env, bad):
    edit_config(env, **bad)
    with pytest.raises(RuntimeError):
        create_app(env.var)


@pytest.mark.parametrize("missing", [None, "m3d_python", "blender_exe", "hbm_blend", "all"])
def test_registered_only_with_three_paths(env, tmp_path, missing):
    p = paths(tmp_path)
    if missing != "all":  # 셋 다 없으면 config에 칸을 적지 않는다(기본값 null을 지킴)
        edit_config(env, **(p | ({missing: None} if missing else {})))
    with app_client(env) as c:
        login(c, env)
        r = c.get("/api/jobs")
        names = [t["name"] for t in r.json()["tools"]]
        assert names == ["sample_count", "sample_gpu"] + ["body_preview"] * (missing is None) + ["docs_convert", "docs_deck"]
        assert not any(word in r.text for word in ("py-mark", "blender-mark", "hbm-mark"))  # config 경로가 화면에 안 나감
        if missing:
            assert start_job(c, "body_preview").json()["detail"] == "등록되지 않은 도구입니다"
    assert set(jobs.TOOLS) == {"sample_count", "sample_gpu"}


def test_body_entry_shape():
    f = jobs.BODY["fields"]
    assert list(f)[:10] == ["posture", "seed", "n", "pitch", "dist", "head", "background", "x", "y", "size"]
    assert list(f)[10:] == list(jobs.JOINT_FIELDS) and len(jobs.JOINT_FIELDS) == 22
    assert f["posture"]["options"] == POSTURES and f["posture"]["default"] == "stand"
    assert list(f["posture"]["labels"]) == POSTURES and f["posture"]["labels"]["sit_chair"] == "앉음 · 의자"
    assert {k: (v["type"], v.get("min"), v.get("max"), v.get("default"), v.get("optional", False))
            for k, v in f.items() if k not in jobs.JOINT_FIELDS and k != "posture"} == {
        "seed": ("int", 0, 2**31 - 1, 1, False), "n": ("int", 256, 1024, 512, False),
        "pitch": ("float", 0, 89, 20, False), "dist": ("float", 1.5, 20, 4, False), "head": ("float", 0, 360, 0, False),
        "background": ("bg", None, None, None, True), "x": ("float", 0, 1, 0.5, False),
        "y": ("float", 0, 1, 0.8, False), "size": ("float", 0.05, 10, 0.3, False)}
    for k, v in jobs.JOINT_FIELDS.items():  # 관절 칸: 비울 수 있는 실수(비우면 자세 기본값)
        assert v["type"] == "float" and v["optional"] and "default" not in v and v["min"] <= 0 <= v["max"], k
    assert jobs.JOINT_FIELDS["shoulder_l_1"]["label"] == "왼쪽 어깨 벌림" and jobs.JOINT_FIELDS["knee_r"]["label"] == "오른쪽 무릎 굽힘"
    assert (jobs.BODY["gpu"], jobs.BODY["threads"], jobs.BODY_BATCH["threads"], jobs.BODY_BATCH["own"]) == (False, 4, 4, True)
    b = jobs.BODY_BATCH["fields"]
    grid = [f"{k}_{p}" for k in ("pitch", "dist") for p in ("from", "step", "n")]
    assert list(b) == ([k for k in f if k not in ("pitch", "dist", "head")] + ["heads"] + grid + list(jobs.CONDITIONS)
                       + list(jobs.PERSON) + ["scale"])
    assert b["n"]["default"] == 1024 and {k: b[k] for k in f if k in b and k != "n"} == {k: f[k] for k in f if k in b and k != "n"}
    for key in ("pitch", "dist"):  # 격자 범위 = 미리보기 칸 범위
        assert (b[f"{key}_from"]["min"], b[f"{key}_from"]["max"]) == (f[key]["min"], f[key]["max"])
        assert b[f"{key}_step"]["max"] == f[key]["max"] - f[key]["min"] and b[f"{key}_n"]["max"] == synth.BATCH_MAX
    # 몸 방향: 1°마다 아무 각, 기본은 30°마다 12개
    assert b["heads"] == {"type": "multi", "label": "몸 방향", "options": [str(a) for a in range(360)],
                          "default": [str(a) for a in range(0, 360, 30)]}
    assert b["scale"] == {"type": "float", "label": "키 비율", "min": 0.5, "max": 1, "default": 1}  # 나이 · 체형은 이 칸으로
    defaults = {k: b[k]["default"] for k in grid}  # 기본: 몸 방향 12 × 내려다보는 각 1 × 거리 1 = 한 사람 다각도 12장
    assert defaults == {"pitch_from": 20, "pitch_step": 10, "pitch_n": 1, "dist_from": 4, "dist_step": 1, "dist_n": 1}


def test_job_gets_fixed_paths_and_threads(env, tmp_path):
    """작업 job.json = 검사한 칸 + 고정 칸(Blender · 모델 경로 · 스레드). 경로는 환경변수로 넘기지 않는다"""
    p = paths(tmp_path)
    edit_config(env, **p)
    with app_client(env) as c:
        login(c, env)
        jid = start_job(c, "body_preview", posture="lying_side", elbow_r=30).json()["id"]
        assert wait_job(c, jid)["reason"].startswith("실행하지 못했습니다")  # 시험 config의 실행기는 없는 파일
    sent = json.loads((env.var / "jobs" / jid / "job.json").read_text(encoding="utf-8"))
    assert sent["posture"] == "lying_side" and sent["elbow_r"] == 30 and sent["elbow_l"] is None and sent["n"] == 512
    assert (sent["blender_exe"], sent["hbm_blend"], sent["threads"]) == (p["blender_exe"], p["hbm_blend"], 4)
    tool = jobs.tools(c.app.state.jobs.cfg)["body_preview"]
    d = env.var / "jobs" / jid
    assert jobs.command(None, d, tool, var=env.var) == [p["m3d_python"], str(TOOL_DIR / "run.py"), "--config", str(d / "job.json"),
                                           "--out", str(d / "out")]
    assert jobs.command("bwrap", d, tool, ["--serve"], var=env.var)[-3:] == [p["m3d_python"], str(TOOL_DIR / "run.py"), "--serve"]


def test_tool_scripts_compile():
    for name in ("run.py", "batch.py", "kin.py", "render.py", "test_kin.py", "lift.py", "test_lift.py"):  # 불러오지 않고 문법만(numpy 없음)
        path = TOOL_DIR / name
        compile(path.read_bytes(), str(path), "exec")
    assert b"\r" not in b"".join((TOOL_DIR / n).read_bytes() for n in os.listdir(TOOL_DIR) if n.endswith((".py", ".md")))


# kin 대조(numpy 파이썬) ----------------------------------------------------------
@needs_py
def test_kin_self_tests():
    p = subprocess.run([PY, "-B", str(TOOL_DIR / "test_kin.py")], capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]


@needs_py
def test_lift_self_tests():
    """조각 30 실제 사진 2D 관절 -> 자세 값(약 15초)"""
    p = subprocess.run([PY, "-B", str(TOOL_DIR / "test_lift.py")], capture_output=True, timeout=300)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]


@needs_py
@pytest.mark.skipif(not os.path.exists("/proc/self/status"), reason="리눅스에서만(GPU 서버에서 돈다)")
def test_engine_and_its_children_use_no_huge_pages():
    """큰 페이지를 요청하면 빈 메모리가 쪼개진 서버에서 커널이 자리를 만드느라 멈춰 systemd-oomd가 엔진을 끈다(조각 25).
    자식(Blender)도 물려받는지 자식 프로세스로 본다"""
    code = ("import subprocess, sys; sys.path.insert(0, sys.argv[1]); import run; "
            "subprocess.run(['grep', 'THP_enabled', '/proc/self/status'])")
    p = subprocess.run([PY, "-B", "-c", code, str(TOOL_DIR)], capture_output=True, text=True, timeout=120)
    assert p.stdout.split() == ["THP_enabled:", "0"], p.stderr[-500:]


@needs_py
def test_registry_matches_kin():
    """범위 · 이름은 job_service.py 한 곳에 적고 kin(엔진이 실제로 자르는 범위) · batch.py(격자 판정)와 같은지 본다"""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import kin, batch, render_batch as rb; "
            "print(json.dumps({'limits': kin.LIMITS, 'cam': kin.CAM_LIMITS, 'postures': list(kin.POSTURES), "
            "'flat': list(kin.FLAT), 'hinge': kin.HINGE, 'range': batch.RANGE, 'max': batch.MAX, 'cond': rb.COND, "
            "'size': kin.SIZE, 'defaults': {k: kin.DEFAULTS[k] for k in ('posture', 'pitch', 'dist', 'head', 'seed', 'n')}, "
            "'plan': [batch.plan(g) for g in json.loads(sys.argv[2])]}))")
    g = {"pitch_from": 20, "pitch_step": 10, "dist_from": 4, "dist_step": 1, "dist_n": 1}
    plans = [g | {"heads": ["90", "0"], "pitch_n": 2}, g | {"heads": [str(a) for a in range(0, 360, 30)], "pitch_n": 3},
             g | {"heads": [str(a) for a in range(360)], "pitch_n": 1}, g | {"heads": [str(a) for a in range(360)], "pitch_n": 2}]
    p = subprocess.run([PY, "-B", "-c", code, str(TOOL_DIR), json.dumps(plans)], capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    k = json.loads(p.stdout)
    f = jobs.BODY["fields"]
    assert f["posture"]["options"] == k["postures"] and list(jobs.JOINT_FIELDS) == k["flat"]
    got = {}
    for name, field in jobs.JOINT_FIELDS.items():
        joint = name if name in k["hinge"] else name.rsplit("_", 1)[0]
        got.setdefault(joint, []).append([field["min"], field["max"]])
    assert got == {j: [lim] if j in k["hinge"] else lim for j, lim in k["limits"].items()}
    for key in ("pitch", "dist"):
        assert [f[key]["min"], f[key]["max"]] == k["cam"][key] == k["range"][key]
    assert [f["head"]["min"], f["head"]["max"]] == k["range"]["head"]
    assert [f["size"]["min"], f["size"]["max"]] == k["size"] == [0.05, 10] and f["size"]["label"] == "사람 크기"
    assert k["max"] == len(jobs.BODY_BATCH["fields"]["heads"]["options"]) == 360 and k["cond"] == list(jobs.CONDITIONS) + list(jobs.PERSON)
    assert {key: f[key]["default"] for key in k["defaults"]} == k["defaults"]
    # 몸 방향은 고른 것만(작은 각부터), 1°마다 한 바퀴까지
    assert k["plan"][0] == [[0, 20, 4], [0, 30, 4], [90, 20, 4], [90, 30, 4]] and [len(v) for v in k["plan"][1:3]] == [36, 360]
    assert k["plan"][3] == "한 묶음은 1 ~ 360장입니다(지금 720장)"


@needs_py
def test_place_lets_a_big_person_cover_the_frame():
    """배경보다 큰 사람도 붙인다. x · y 0 ~ 1 = 사람의 한 끝 ~ 다른 끝(늘 화면을 덮음), 묶음
    상자 글은 화면 안 부분만, 끌기 전 자리(at)로 다시 붙인 x · y가 같은 자리를 낸다. 작은 사람은 예전 식 그대로"""
    code = """import sys; sys.path.insert(0, sys.argv[1])
import numpy as np, run, batch, render_batch as rb
m = np.zeros((1024, 1024), bool); m[200:814, 420:604] = True  # 선 사람: 높이 614 · 폭 184
kp, bg = np.zeros((17, 3)), np.zeros((720, 1280, 3), np.uint8)
def put(x, y, size, at=None): return run.place(m, kp, [420, 200, 604, 814], 614, bg, x, y, size, at)
mb, _, p = put(.5, .8, .3)
assert p['box_bg'] == [607.6, 360.0, 672.4, 576.0] and not p['moved'] and p['placed'] == [.5, .8], p
assert put(.5, .1, .3)[2]['moved'] is True
mb, _, p = put(.5, .8, 6)
assert mb.all() and p['moved'] is False and p['iou'] == 1, p  # 화면 전체
for x, y, want in ((.5, 0, 720), (.5, 1, 1440), (.5, .5, 1080)):
    got = put(x, y, 2)[2]['box_bg']
    assert abs(got[3] - want) < .2 and got[1] <= 0.1 and got[3] >= 720, got
for size, x, y in ((2, .5, .3), (10, .2, .9), (.3, .4, .7)):
    a = put(x, y, size)[2]; b = put(0, 0, size, a['place'])[2]
    assert max(abs(i - j) for i, j in zip(b['placed'], (x, y))) < .001, (b, x, y)
text = batch.box_line(put(.5, .8, 2)[2]['box_bg'], 1280, 720, 0)
assert rb.check_box(text) and text.split()[2] == '0.500000' and text.split()[4] == '1.000000', text
"""
    p = subprocess.run([PY, "-B", "-c", code, str(TOOL_DIR)], capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]


@needs_py
def test_run_ends_when_blender_ends():
    """띄워 둔 Blender가 끝나면(요청 쓰기의 깨진 파이프 · 답 없이 줄 끝) depth_of는 Blender를 거둔 뒤 종료 1 'Blender가 끝났습니다'.
    --serve는 그 오류 줄을 낸 뒤 바로 끝난다(poll이 None이라 다음 줄을 받다 traceback으로 끝나지 않게)"""
    code = """import io, json, pathlib, sys, tempfile
sys.path.insert(0, sys.argv[1])
import run
class Dead:
    def __init__(self, pipe):
        self.stdin, self.code = pipe, None
    def wait(self):
        self.code = 1
        return 1
    def poll(self):
        return self.code
class Broken(io.BytesIO):
    def write(self, b):
        raise BrokenPipeError(32, "pipe")
out = []
for pipe in (Broken(), io.BytesIO()):
    p = Dead(pipe)
    try:
        run.depth_of(p, iter(()), pathlib.Path(tempfile.mkdtemp()), 0, {})
    except SystemExit as e:
        out.append([e.code, getattr(e, "msg", None), p.poll()])
print(json.dumps(out, ensure_ascii=True))
"""
    p = subprocess.run([PY, "-B", "-c", code, str(TOOL_DIR)], capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]
    assert json.loads(p.stdout) == [[1, "Blender가 끝났습니다", 1]] * 2


@needs_py
def test_preview_has_no_skeleton():
    """합성 그림(preview)에는 뼈대 선 · 관절 점이 없다. 실루엣 · 상자뿐이고,
    뼈대 그림(skeleton)은 그대로"""
    code = """import sys
sys.path.insert(0, sys.argv[1])
import numpy as np
import kin, run
inp, clipped = kin.normalize({})
z = np.full((512, 512), np.inf)
z[60:450, 180:330] = kin.camera(inp, kin.pose(inp))["dist_m"]  # 사람 대신 네모 깊이
for bg in (None, np.full((720, 1280, 3), 200, np.uint8)):
    imgs = run.draw(inp, clipped, z, bg, {})[1]
    seen = {tuple(c) for c in imgs["preview"].reshape(-1, 3).tolist()}
    assert len(seen) == 3 and (0, 255, 0) in seen, seen  # 바탕 · 실루엣 · 초록 상자
    assert (imgs["skeleton"] == (0, 0, 255)).all(axis=2).any()
"""
    p = subprocess.run([PY, "-B", "-c", code, str(TOOL_DIR)], capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]


# 실제 Blender ------------------------------------------------------------------
def real_engine(env, box="off"):
    edit_config(env, m3d_python=PY, blender_exe=BLENDER, hbm_blend=HBM, bwrap="bwrap" if box == "on" else None)


def png_info(path: Path) -> tuple:
    """(폭, 높이, 비트 깊이)"""
    head = path.read_bytes()[16:25]
    return struct.unpack(">II", head[:8]) + (head[8],)


@needs_blender
@pytest.mark.parametrize("box", ["off", pytest.param("on", marks=BWRAP)])
def test_real_job_runner(env, box):
    real_engine(env, box)
    with app_client(env) as c:
        login(c, env)
        (env.var / "design" / "backgrounds" / "bg.png").write_bytes(png(320, 180, 60))
        t = time.monotonic()
        jid = start_job(c, "body_preview", posture="sit_chair", head=30, elbow_r=90, background="bg.png").json()["id"]
        m = wait_job(c, jid, timeout=180)
        took = time.monotonic() - t
    d = env.var / "jobs" / jid
    assert (m["status"], m["sandbox"]) == ("done", box), (d / "stderr.log").read_bytes().decode("utf-8", "replace")
    doc = json.loads((d / "result.json").read_text(encoding="utf-8"))
    assert {x["path"] for x in doc["files"]} == {"preview.png", "depth.png", "mask.png", "mask_bg.png", "skeleton.png",
                                                 "result.json"}
    res = doc["result"]
    assert res["values"]["posture"] == "sit_chair" and res["values"]["elbow_r"] == 90 and res["engine"]["name"] == "blender_hbm"
    assert png_info(d / "out" / "depth.png") == (512, 512, 16)
    assert res["values"]["background"] == res["input"]["background"] == "bg.png" and res["bg_size"] == [320, 180]
    text = json.dumps(res)
    assert BLENDER not in text and HBM not in text and "uploads" not in text  # 결과에 경로가 없다(배경은 이름만)
    print(f"작업 실행기 1회({box}): {took:.2f}초, ms {res['ms']}")


@needs_blender
def test_real_preview_drag_and_batch(env):
    real_engine(env)
    with app_client(env) as c:
        login(c, env)
        times = []
        for n, values in enumerate(({"posture": "stand"}, {"posture": "lying_side", "head": 40},
                                    {"posture": "lying_side", "head": 60}), 1):
            t = time.monotonic()
            got = c.post("/api/synth/preview", json={"seq": {"tab": TAB, "n": n}, "values": values, "prompt": ""},
                         headers=ORIGIN).json()
            times.append(time.monotonic() - t)
            assert got["status"] == "done", got
        res = got["result"]
        assert len(res["kp"]) == 17 and set(res["drag"]) >= {"right_wrist", "left_knee"}
        wrist = res["kp_bg"][res["kp_names"].index("right_wrist")]
        t = time.monotonic()
        moved = c.post("/api/synth/drag", headers=ORIGIN, json={  # 칸 값 = 그 미리보기를 그린 값(화면이 결과 values로 맞춘 값)
            "seq": {"tab": TAB, "n": 4}, "values": {k: v for k, v in res["values"].items() if v is not None}, "prompt": "",
            "preview": got["id"], "point": "right_wrist", "xy": [wrist[0] + 30, wrist[1] - 40]}).json()
        drag_s = time.monotonic() - t
        assert moved["status"] == "done", moved
        r2 = moved["result"]
        assert r2["dragged"]["err"] < 2 and r2["values"]["shoulder_r_0"] != res["values"]["shoulder_r_0"]
        new = r2["kp_bg"][r2["kp_names"].index("right_wrist")]
        assert abs(new[0] - wrist[0] - 30) < 3 and abs(new[1] - wrist[1] + 40) < 3  # 끈 자리로 손목이 옴
        img = c.get(f"/api/synth/previews/{moved['id']}/preview.png")
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"
        body = {k: v for k, v in r2["values"].items() if k not in ("pitch", "dist", "head") and v is not None}
        grid = {"heads": ["0", "90"], "pitch_from": 20, "pitch_step": 20, "pitch_n": 1, "dist_from": 4, "dist_step": 1,
                "dist_n": 1, "scale": 0.8}
        t = time.monotonic()
        r = c.post("/api/synth/batch", json={"config": body | grid, "preview": moved["id"]},
                   headers=ORIGIN)
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        m = wait_job(c, jid, timeout=300)
        batch_s = time.monotonic() - t
        assert m["status"] == "done", [e for e in job_events(c, jid) if e["kind"] in ("stderr", "error")]
    out = env.var / "jobs" / jid / "out"
    names = sorted(p.stem for p in (out / "depth").iterdir())
    assert names == ["v001_h0_p20_d40", "v002_h90_p20_d40"]
    for kind in ("preview", "depth", "mask", "skeleton"):
        assert sorted(p.stem for p in (out / kind).iterdir()) == names
    assert png_info(out / "depth" / f"{names[0]}.png") == (1024, 1024, 16)
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["posture"] == "lying_side" and man["values"]["shoulder_r_0"] == r2["values"]["shoulder_r_0"]
    assert [v["name"] for v in man["variants"]] == names and man["cls"] == 1  # 누움 · 옆으로 = 1(조각 10 자세별 클래스)
    assert man["scale"] == 0.8  # 키 비율은 그리지 않고 목록에만(생성이 발밑 고정으로 줄임)
    assert all(set(v["place"]) == {"k", "t"} and v["place"]["k"] > 0 and len(v["place"]["t"]) == 2 for v in man["variants"])
    print(f"미리보기 첫 장(엔진 띄우기 포함) {times[0]:.2f}초 · 다음 {times[1]:.2f} · {times[2]:.2f}초, 끌기 {drag_s:.2f}초, "
          f"묶음 2장(1024) {batch_s:.2f}초")


@needs_blender
def test_real_drag_on_background_lands_where_dropped(env):
    """배경이 있을 때 끌기: 끌기 전 붙인 자리 그대로 그린다(상자가 바뀌어도 사람을 옮기지 않음). 가장 아래 점을 아래로 끌어도
    점은 엔진이 푼 자리(놓은 자리에서 남은 거리 err만큼)에 오고, 결과 x · y로 다시 그리면 같은 자리(화면 · 묶음이 같은 값을 쓴다).
    누움 · 옆으로 발목은 놓은 자리까지 닿고, 일어섬 발목은 다리가 이미 곧아 닿지 못한다(err가 그 거리)"""
    real_engine(env)
    with app_client(env) as c:
        login(c, env)
        (env.var / "design" / "backgrounds" / "bg.png").write_bytes(png(1280, 720, 60))

        def post(path, n, values, **more):
            return c.post(path, json={"seq": {"tab": TAB, "n": n}, "values": values, "prompt": ""} | more,
                          headers=ORIGIN).json()

        for n, posture in ((1, "lying_side"), (4, "stand")):
            got = post("/api/synth/preview", n, {"posture": posture, "background": "bg.png"})
            assert got["status"] == "done", got
            res = got["result"]
            i = res["kp_names"].index("right_ankle")
            low = res["kp_bg"][i]
            values = {k: v for k, v in res["values"].items() if v is not None}
            moved = post("/api/synth/drag", n + 1, values, preview=got["id"], point="right_ankle", xy=[low[0], low[1] + 40])
            assert moved["status"] == "done", moved
            r2 = moved["result"]
            new, err = r2["kp_bg"][i], r2["dragged"]["err"] * res["place"]["k"]  # 남은 거리(배경 px)
            off = ((new[0] - low[0]) ** 2 + (new[1] - low[1] - 40) ** 2) ** 0.5
            assert off < err + 2, (posture, low, new, err)
            assert posture != "lying_side" or off < 3
            assert r2["place"] == res["place"] and r2["moved"] is False and r2["values"]["y"] > res["values"]["y"]
            again = post("/api/synth/preview", n + 2, {k: v for k, v in r2["values"].items() if v is not None})
            assert again["status"] == "done", again
            r3 = again["result"]
            gap = max(abs(a - b) for p, q in zip(r3["kp_bg"], r2["kp_bg"]) for a, b in zip(p[:2], q[:2]))
            assert gap < 1, (posture, gap)
            print(f"{posture}: 발목 {low[1]:.1f} -> {new[1]:.1f}(목표 +40, 남은 거리 {err:.1f}), 다시 그린 차 {gap:.2f}px")
