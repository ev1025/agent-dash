"""3D 미리보기 도구(tools/design/3d/image/mann3d/render_preview.py)

- 늘: 도구 · 도우미 스크립트가 compile()을 지남(numpy 없이도 문법 오류를 잡음)
- numpy · cv2 파이썬과 기존 코드(저장소에 없는 별도 생성 코드)가 있을 때만(환경변수 AGENT_DASH_M3D_PY · AGENT_DASH_M3D_SRC, 없으면 건너뜀): 도구를 조각 5
  실행기와 같은 명령 · 환경 · 현재 폴더로 직접 돌리고, 수치는 도우미 m3d_check.py를 도구 파이썬으로 돌려 받는다.
  마지막은 실행기를 거쳐 1회(config 두 칸으로 등록, bwrap 끔 · 리눅스 bwrap이 있으면 켬)
"""
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import job_service as jobs
from conftest import app_client, edit_config, login, start_job, wait_job
from app.services.turn_service import child_env

HERE = Path(__file__).resolve().parent
TOOL = HERE.parents[1] / "tools" / "design" / "3d" / "image" / "mann3d" / "render_preview.py"
CHECK = HERE / "m3d_check.py"
PY, SRC = os.environ.get("AGENT_DASH_M3D_PY", ""), os.environ.get("AGENT_DASH_M3D_SRC", "")
HAVE = bool(PY and SRC) and Path(PY).is_file() and all((Path(SRC) / f).is_file() for f in ("mann3d.py", "mk_jobs.py"))
needs_m3d = pytest.mark.skipif(not HAVE, reason="AGENT_DASH_M3D_PY(numpy · cv2 파이썬) · AGENT_DASH_M3D_SRC(기존 코드 폴더)가 "
                                                "있어야 함")
BWRAP = pytest.mark.skipif(not (shutil.which("bwrap") and os.path.exists("/proc/self/stat")),
                           reason="리눅스 bwrap이 있어야 함(GPU 서버에서 돈다)")
# 틀 목록 · 기본값은 등록표 M3D에서 읽는다(기본값 한 곳. 생략 칸은 null)
PRESETS = jobs.M3D["fields"]["preset"]["options"]
DEFAULTS = {k: f.get("default") for k, f in jobs.M3D["fields"].items()}
FILES = {"preview.png", "depth.png", "mask.png", "mask_bg.png", "skeleton.png"}
KEYS = {"preset", "seed", "n", "tpl", "info", "tag", "dir_text", "wu", "hu", "kp", "sc", "kp_bg", "box_bg", "iou",
        "bg_size", "placed", "moved", "code", "env", "ms", "values", "ignored", "warnings", "views"}
LIMBS = ("arm_l", "arm_r", "elbow_l", "elbow_r", "leg_l", "leg_r", "knee_l", "knee_r")  # 조각 7 칸(사람 왼 · 오른)
BODY = ("prone", "bulk", "arms", "legs", "lift")  # 같은 시드면 보기 칸(pitch · dist · head)을 바꿔도 그대로인 몸 칸
FAKE_M3D = "def render(*a, **k):\n    raise AssertionError\n\n\ndef tag(i):\n    return ''\n"
# 맨 위 os._exit: mk_jobs.py를 모듈로 실행하면 종료 코드 7이 된다(정의만 골라 실행해야 함. SystemExit와 달리 잡을 수 없음)
NO_PICK = ("import os\nos._exit(7)\nTGT = {}\nTGT_SIDE = ''\nTGT_ARM1 = ''\nTGT_ARM2 = ''\n"
           "SIDE_VIEWS = []\nSIDE2_VIEWS = []\nSIDE3_VIEWS = []\n")
BAD_NAME = NO_PICK + "TGT8 = {'100': {}}\n\n\ndef pick_tpl_tgt(i):\n    return NOT_DEFINED\n"
# 고른 틀을 맨 위의 다른 문장이 바꿈(건너뛰면 기존 생성기와 다른 틀) · 틀 해석이 SystemExit
LATER = NO_PICK + ("TGT8 = {'100': {}}\nTGT8['100']['pf'] = (0.1, 0.1)\n\n\n"
                   "def pick_tpl_tgt(i):\n    return dict(TGT8['100'])\n")
TPL_EXIT = NO_PICK + "TGT8 = {'100': {}}\n\n\ndef pick_tpl_tgt(i):\n    raise SystemExit(0)\n"


def snapshot() -> list:
    root = Path(SRC)
    return sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns) for p in (root, *root.rglob("*")))


@pytest.fixture(scope="module", autouse=True)
def src_untouched():
    """기존 코드 폴더에 쓰지 않음: 이 파일의 첫 시험 전과 마지막 시험 뒤(도구 · 도우미 실행을 모두 감쌈) 파일 이름 · 크기 ·
    수정 시각이 같다"""
    before = snapshot() if HAVE else None
    yield
    if HAVE:
        assert snapshot() == before, "기존 코드 폴더가 바뀜"


def png(path: Path, w: int, h: int) -> str:
    """표준 라이브러리로 만든 8비트 흑백 PNG(한 색이라 8000×8000도 몇십 KB)"""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress((b"\0" + b"Z" * w) * h, 9)) + chunk(b"IEND", b""))
    return str(path)


def bmp(path: Path, w: int, h: int) -> str:
    """cv2가 푸는 24비트 BMP: 첫 바이트 검사가 없으면 배경으로 쓰인다"""
    row = b"Z" * (3 * w) + b"\0" * (-3 * w % 4)
    path.write_bytes(struct.pack("<2sIHHIIiiHHIIiiII", b"BM", 54 + len(row) * h, 0, 0, 54, 40, w, h, 1, 24, 0,
                                 len(row) * h, 2835, 2835, 0, 0) + row * h)
    return str(path)


def png_size(path: Path) -> list:
    return list(struct.unpack(">II", path.read_bytes()[16:24]))


def tool_env(d: Path) -> dict:
    """조각 5 실행기의 CPU 도구 환경: 허용 목록 + TMPDIR · PYTHONUNBUFFERED · 스레드 1 · GPU 숨김"""
    return child_env() | {"TMPDIR": str(d / "tmp"), "PYTHONUNBUFFERED": "1", "OMP_NUM_THREADS": "1",
                          "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "CUDA_VISIBLE_DEVICES": ""}


def run(tmp_path, name: str = "a", **kw) -> SimpleNamespace:
    """등록표 기본값 + 바꿀 칸 + m3d_src로 job.json을 만들어 조각 5 명령 그대로 한 번 돌린다"""
    d = tmp_path / name
    (d / "out").mkdir(parents=True)
    (d / "tmp").mkdir()
    (d / "job.json").write_text(json.dumps(DEFAULTS | {"m3d_src": SRC} | kw), encoding="utf-8")
    p = subprocess.run([PY, str(TOOL), "--config", str(d / "job.json"), "--out", str(d / "out")], cwd=d / "out",
                       env=tool_env(d), capture_output=True, timeout=120)
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    last = json.loads(lines[-1]) if lines and lines[-1].startswith("{") else {}
    return SimpleNamespace(rc=p.returncode, lines=lines, err=p.stderr.decode("utf-8", "replace"), out=d / "out",
                           res=last.get("result"))


def ok(tmp_path, name: str = "a", **kw) -> SimpleNamespace:
    r = run(tmp_path, name, **kw)
    assert r.rc == 0, r.err
    return r


def check(r) -> dict:
    """도우미: 결과의 tpl · seed · n으로 mann3d를 직접 불러 견주고 IoU · 관절 점을 잰다"""
    res = r.out.parent / "result.json"
    res.write_text(json.dumps(r.res), encoding="utf-8")
    p = subprocess.run([PY, str(CHECK), SRC, str(r.out), str(res)], env=tool_env(r.out.parent), capture_output=True,
                       timeout=120)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    return json.loads(p.stdout)


def same_as_mann3d(c: dict) -> bool:
    return c["depth_same"] and c["mask_same"] and c["sc_same"] and c["tag_same"] and c["info_same"] and c["kp_diff"] <= 0.006


def test_scripts_compile():
    for path in (TOOL, CHECK):  # 불러오지 않고 문법만(상황판 시험 가상환경에는 numpy가 없다)
        compile(path.read_bytes(), str(path), "exec")


@needs_m3d
def test_preview(tmp_path):
    r = ok(tmp_path)
    objs = [json.loads(line) for line in r.lines]
    assert [o.get("progress") for o in objs] == [0.2, 0.7, 0.9, None] and set(objs[-1]) == {"result"}
    assert all(line.isascii() for line in r.lines) and len(r.lines[-1].encode()) < 64 << 10
    res = r.res
    assert set(res) == KEYS and {p.name for p in r.out.iterdir()} == FILES
    assert (res["preset"], res["seed"], res["n"]) == ("100", 1, 512)
    assert res["bg_size"] == [1280, 720] and res["placed"] == [0.5, 0.8] and res["moved"] is False
    assert png_size(r.out / "preview.png") == png_size(r.out / "mask_bg.png") == [1280, 720]
    assert all(png_size(r.out / f) == [512, 512] for f in ("depth.png", "mask.png", "skeleton.png"))
    assert len(res["kp"]) == len(res["kp_bg"]) == len(res["sc"]) == 17 and len(res["box_bg"]) == 4
    assert res["code"]["sha256"] == {f: hashlib.sha256((Path(SRC) / f).read_bytes()).hexdigest()
                                     for f in ("mann3d.py", "mk_jobs.py")}
    assert res["code"]["commit"] is None or re.fullmatch(r"[0-9a-f]{40}", res["code"]["commit"])
    assert set(res["env"]) == {"python", "numpy", "cv2"} and set(res["ms"]) == {"render", "total"}
    assert all(json.dumps(p)[1:-1] not in r.lines[-1] for p in (SRC, str(Path(SRC))))  # 결과에 기존 코드 경로 없음
    c = check(r)
    assert same_as_mann3d(c) and c["iou"] >= 0.9 and c["kp_out"] == c["kp_bg_out"] == 0
    print("ms", res["ms"])  # 시간은 출력만(상한 없음, 실측은 배치 때)


@needs_m3d
@pytest.mark.parametrize("with_bg", [False, True])
def test_same_config_same_result(tmp_path, with_bg):
    kw = {"background": png(tmp_path / "bg.png", 640, 360)} if with_bg else {}
    a, b = ok(tmp_path, "a", **kw), ok(tmp_path, "b", **kw)
    assert all((a.out / f).read_bytes() == (b.out / f).read_bytes() for f in FILES)
    assert {k: v for k, v in a.res.items() if k != "ms"} == {k: v for k, v in b.res.items() if k != "ms"}
    assert a.res["bg_size"] == ([640, 360] if with_bg else [1280, 720])


@needs_m3d
@pytest.mark.parametrize("preset,size", [(p, 0.3) for p in PRESETS] + [(p, 0.1) for p in ("100", "300b", "모로d")])
def test_matches_mann3d_and_box(tmp_path, preset, size):
    """depth · mask · kp · tag가 mann3d 직접 호출과 같고, 투영 상자(식)가 붙인 실루엣(래스터)의 상자와 겹치며 관절이 실루엣 안"""
    r = ok(tmp_path, preset=preset, size=size)
    c = check(r)
    assert same_as_mann3d(c), c
    assert r.res["tpl"]["tgt"] == preset and c["tpl_same"], c  # 틀 해석: 고른 틀 · random.Random(seed)(도우미가 따로 해석)
    S, X, Y = size * 720, DEFAULTS["x"] * 1280, DEFAULTS["y"] * 720  # 상자 식: 아래 가운데 (x W, y H) · 선 키 S = size × H
    w, h = S * r.res["wu"], S * r.res["hu"]
    assert r.res["box_bg"] == [round(v, 1) for v in (X - w / 2, Y - h, X + w / 2, Y)]
    assert c["iou"] >= 0.9 and abs(c["iou"] - r.res["iou"]) <= 0.001, c
    assert c["kp_out"] == 0 and (size != 0.3 or c["kp_bg_out"] == 0), c
    assert c["kp_bg_err"] <= 0.1, c  # kp_bg = kp를 마스크 상자 -> box_bg로 옮긴 값(0.5 맞춤 포함)


@needs_m3d
def test_view_fields(tmp_path):
    body = lambda res: {k: res["info"][k] for k in BODY}  # noqa: E731
    base = ok(tmp_path, "base").res
    views = {}
    for kw in ({"pitch": 5}, {"pitch": 60}, {"dist": 3}, {"dist": 15}, {"head": 92}, {"head": 268}):
        (k, v), = kw.items()
        views[k, v] = res = ok(tmp_path, f"{k}{v}", **kw).res
        assert body(res) == body(base), kw
    s5 = math.sin(math.radians(5))
    assert views["pitch", 5]["tpl"]["pfq"] == [s5, s5] and views["pitch", 5]["info"]["pf"] == round(s5, 2)
    assert views["dist", 3]["tpl"]["dist"] == [3, 3] and views["dist", 15]["info"]["dist"] == 15
    for head, sign in ((92, 1), (268, -1)):
        tpl, ang = views["head", head]["tpl"], views["head", head]["info"]["ang"]
        assert tpl["theta"] == [1, 1] and tpl["ang_img"] == [88, 88] and tpl["ang_sign"] == sign and ang * sign > 0
    for seed in (2, 3):
        assert ok(tmp_path, f"r{seed}", seed=seed, head=92).res["info"]["ang"] > 0
        assert ok(tmp_path, f"l{seed}", seed=seed, head=268).res["info"]["ang"] < 0


@needs_m3d
def test_head_180_sign(tmp_path):
    """head 180의 ang_sign은 +1(비우면 시드 부호를 써 좌우가 갈림): 모로a는 늘 머리가 오른쪽"""
    for seed in range(10):
        res = ok(tmp_path, f"s{seed}", preset="모로a", head=180, seed=seed).res
        assert res["tpl"]["ang_img"] == [0, 0] and res["info"]["ang"] > 0, seed


# 조각 7: 팔다리 · 누운 면 칸 덮어쓰기, 결과 values · ignored · warnings · views ---------------------------
def along(res: dict, i: int) -> float:
    """관절 i의 몸 축 좌표(엉덩이 가운데 -> 두 귀 가운데 방향, 화면 px): 클수록 머리 쪽"""
    kp = res["kp"]
    mid = lambda a, b: ((kp[a][0] + kp[b][0]) / 2, (kp[a][1] + kp[b][1]) / 2)  # noqa: E731
    (hx, hy), (ex, ey) = mid(11, 12), mid(3, 4)
    return (kp[i][0] - hx) * (ex - hx) + (kp[i][1] - hy) * (ey - hy)


@needs_m3d
def test_limb_fields_go_to_person_sides(tmp_path):
    """칸 대응: 사람 왼 · 오른 칸이 좌우 바꿈(시드) · 누운 면과 상관없이 그 사람의 그 쪽 팔다리에 간다"""
    sent = {"arm_l": 150, "arm_r": 30, "elbow_l": 0, "elbow_r": 0, "leg_l": 5, "leg_r": 40, "knee_l": 0, "knee_r": 0}
    first = {}  # 누운 면 -> 왼팔 값이 틀 arms의 첫 칸에 들어간 적(좌우 바꿈이 두 가지 다 나와야 시험이 뜻이 있다)
    for seed in range(10):
        for prone in ("등대고", "엎드림"):
            res = ok(tmp_path, f"{seed}{prone}", seed=seed, n=256, head=180, prone=prone, **sent).res
            info, left = res["info"], 1 if prone == "엎드림" else 0  # info arms · legs = 몸 틀 -x 쪽, +x 쪽. 사람 왼쪽 = 엎드리면 +x
            assert res["values"] == sent | {"prone": prone} and res["ignored"] == [], (seed, prone)
            assert (info["prone"], info["lift"]) == (prone == "엎드림", False), (seed, prone)
            assert (info["arms"][left], info["arms"][1 - left]) == (150, 30), (seed, prone, info)
            assert (info["legs"][left], info["legs"][1 - left]) == (5, 40), (seed, prone, info)
            # 실제 관절(COCO): 왼손목 9는 왼어깨 5보다 머리 쪽, 오른손목 10은 오른어깨 6보다 다리 쪽
            assert along(res, 9) > along(res, 5) and along(res, 10) < along(res, 6), (seed, prone)
            first.setdefault(prone, set()).add(res["tpl"]["arms"][0][0] == [150, 150])
    assert first == {"등대고": {True, False}, "엎드림": {True, False}}


@needs_m3d
@pytest.mark.parametrize("seed", [3, 4])
def test_some_limb_fields_keep_the_rest(tmp_path, seed):
    base = ok(tmp_path, "base", seed=seed, prone="등대고").res
    res = ok(tmp_path, "one", seed=seed, prone="등대고", arm_l=155).res
    assert res["values"] == base["values"] | {"arm_l": 155}
    assert set(base["values"]) == {*LIMBS, "prone"} and all(type(base["values"][k]) in (int, float) for k in LIMBS)


@needs_m3d
def test_head_sign_with_limb_fields(tmp_path):
    """theta [1, 1] 부호: 이 조각 칸이 있어도 머리 135는 화면 각 +(오른쪽), 225는 -(왼쪽)"""
    for head, sign in ((135, 1), (225, -1)):
        res = ok(tmp_path, f"h{head}", head=head, prone="엎드림", arm_r=40).res
        assert res["tpl"]["theta"] == [1, 1] and res["info"]["ang"] * sign > 0, head


@needs_m3d
@pytest.mark.parametrize("preset,seed,prone", [("100", 1, "등대고"), ("100", 2, "엎드림"), ("300b", 5, "등대고"),
                                               ("200b", 7, "엎드림")])
def test_values_sent_back_give_same_body(tmp_path, preset, seed, prone):
    """틀 바꾸기: 팔다리를 비우고 낸 values를 그대로 다시 보내면 관절 · 그림이 같다(슬라이더 값 = 그림)"""
    a = ok(tmp_path, "a", preset=preset, seed=seed, prone=prone, head=150, pitch=14, dist=7)
    b = ok(tmp_path, "b", preset=preset, seed=seed, head=150, pitch=14, dist=7, **a.res["values"])
    assert a.res["values"]["prone"] == prone and b.res["values"] == a.res["values"]
    assert b.res["kp"] == a.res["kp"] and b.res["info"] == a.res["info"]
    assert all((a.out / f).read_bytes() == (b.out / f).read_bytes() for f in FILES)


@needs_m3d
def test_any_limb_field_turns_off_random_knee_lift(tmp_path):
    """이 조각 칸을 하나라도 정하면 무작위 무릎 세움이 없다(nolift). 틀에 nolift가 없는 217g로 본다(100 · 200a · 235a는 틀이 이미 끔)"""
    lifted = [seed for seed in range(12) if ok(tmp_path, f"t{seed}", preset="200b", seed=seed).res["info"]["lift"]]
    assert lifted, "틀대로면 무릎을 세우는 시드가 있어야 시험이 뜻이 있다"
    for seed in lifted:
        res = ok(tmp_path, f"s{seed}", preset="200b", seed=seed, prone="등대고").res
        assert res["info"]["lift"] is False and res["info"]["prone"] is False, seed


@needs_m3d
def test_no_limb_fields_is_piece6_result(tmp_path):
    """이 조각 칸을 모두 비우면(prone 틀대로) 덮어쓰기가 돌지 않는다: 틀 = 기존 해석 그대로(nolift를 더하지 않음)"""
    r = ok(tmp_path, preset="200b", seed=11)
    c = check(r)
    assert c["tpl_same"] and same_as_mann3d(c) and r.res["ignored"] == [] and r.res["views"] is None
    assert r.res["values"]["prone"] == ("엎드림" if r.res["info"]["prone"] else "등대고")


@needs_m3d
def test_onside_ignores_limb_fields_and_lists_views(tmp_path):
    base = ok(tmp_path, "base", preset="모로a", seed=2)
    r = ok(tmp_path, "limb", preset="모로a", seed=2, arm_l=150, knee_r=30, prone="엎드림")
    assert r.res["values"] is None and r.res["ignored"] == ["arm_l", "knee_r", "prone"] and r.res["warnings"] == []
    assert base.res["ignored"] == [] and r.res["kp"] == base.res["kp"] and r.res["tpl"] == base.res["tpl"]
    assert (r.out / "depth.png").read_bytes() == (base.out / "depth.png").read_bytes()
    # 기존 시점 목록(SIDE_VIEWS 6 · 모로d SIDE2_VIEWS 8 · 모로e SIDE3_VIEWS 8)의 가운데 값: 머리 각도 · 내려다보는 각
    assert r.res["views"][:3] == [{"head": 106, "pitch": 8.9}, {"head": 254, "pitch": 18.4}, {"head": 131, "pitch": 25.5}]
    assert len(r.res["views"]) == 6
    for preset, first in (("모로d", {"head": 165, "pitch": 18.4}), ("모로e", {"head": 106, "pitch": 13.3})):
        views = ok(tmp_path, preset, preset=preset).res["views"]
        assert len(views) == 8 and views[0] == first, preset
        assert all(92 <= v["head"] <= 268 and 5 <= v["pitch"] <= 60 for v in views), preset


@needs_m3d
@pytest.mark.parametrize("kw,n", [
    ({"prone": "엎드림", "leg_l": 20, "leg_r": 5}, 1),  # 엎드림인데 다리 벌림 12도 초과
    ({"prone": "엎드림", "leg_l": 12, "leg_r": 10}, 0),
    ({"prone": "등대고", "arm_l": 90, "arm_r": 100, "leg_l": 20, "leg_r": 15}, 1),  # 두 팔 옆으로 + 두 다리 벌림
    ({"prone": "등대고", "arm_l": 90, "arm_r": 30, "leg_l": 20, "leg_r": 15}, 0),  # 한 팔은 몸 옆
    ({"prone": "등대고", "arm_l": 90, "arm_r": 100, "leg_l": 20, "leg_r": 10}, 0),  # 한 다리는 모음
    ({"prone": "엎드림", "arm_l": 90, "arm_r": 100, "leg_l": 20, "leg_r": 15}, 2)])
def test_forbidden_pose_warnings(tmp_path, kw, n):
    res = ok(tmp_path, n=256, **kw).res
    assert len(res["warnings"]) == n and all(isinstance(w, str) and w for w in res["warnings"]), res["warnings"]


@needs_m3d
def test_place(tmp_path):
    res = ok(tmp_path, "edge", x=0, y=0).res
    x0, y0, x1, y1 = res["box_bg"]
    assert res["moved"] is True and res["placed"] != [0, 0] and 0 <= x0 < x1 <= 1280 and 0 <= y0 < y1 <= 720
    r = run(tmp_path, "narrow", background=png(tmp_path / "narrow.png", 100, 300), size=0.5)  # 상자 가로 약 148px
    assert r.rc == 2 and "사람 상자가 배경보다 큽니다" in r.err
    r = ok(tmp_path, "small", background=png(tmp_path / "small.png", 48, 48), size=0.05)  # 선 키 2.4px
    c = check(r)
    assert (r.res["iou"] is None) == (c["mask_bg_px"] == 0), c


@needs_m3d
@pytest.mark.parametrize("ext", [".jpg", ".webp"])
def test_jpeg_webp_background(tmp_path, ext):
    """첫 바이트 검사의 받는 쪽: 도구 파이썬 cv2로 tmp_path에 만든 JPEG · WebP(저장소에 그림 없음)"""
    path = tmp_path / f"bg{ext}"
    make = ("import sys, cv2, numpy as np; open(sys.argv[1], 'wb').write("
            "cv2.imencode(sys.argv[2], np.full((90, 160, 3), 90, np.uint8))[1].tobytes())")
    subprocess.run([PY, "-B", "-c", make, str(path), ext], env=tool_env(tmp_path), check=True, timeout=60)
    assert ok(tmp_path, background=str(path)).res["bg_size"] == [160, 90]


@needs_m3d
def test_bad_input_exit_2(tmp_path):
    r = run(tmp_path, "preset", preset="없는틀")
    assert r.rc == 2 and set(r.err.split("있는 틀: ", 1)[1].strip().split(" · ")) == set(PRESETS)  # 등록표 = TGT8
    (tmp_path / "empty").mkdir()
    r = run(tmp_path, "src", m3d_src=str(tmp_path / "empty"))
    assert r.rc == 2 and "기존 코드 파일이 없습니다" in r.err
    (tmp_path / "bg.txt").write_text("그림 아님\n", encoding="utf-8")
    for name, bg, word in (("txt", str(tmp_path / "bg.txt"), "PNG · JPEG · WebP가 아닙니다"),
                           ("bmp", bmp(tmp_path / "bg.bmp", 64, 64), "PNG · JPEG · WebP가 아닙니다"),
                           ("big", png(tmp_path / "big.png", 8000, 8000), "배경 그림을 풀지 못했습니다"),
                           ("none", str(tmp_path / "none.png"), "배경 파일을 읽지 못했습니다")):
        r = run(tmp_path, name, background=bg)
        assert r.rc == 2 and word in r.err, (name, r.rc, r.err)


@needs_m3d
@pytest.mark.parametrize("m3d,jobs_src", [(FAKE_M3D, NO_PICK), (FAKE_M3D, BAD_NAME), (FAKE_M3D, LATER),
                                          ("raise SystemExit(0)\n", BAD_NAME), (FAKE_M3D, TPL_EXIT)],
                         ids=["no_pick", "bad_name", "changed_later", "m3d_exit", "tpl_exit"])
def test_changed_code_exit_1(tmp_path, m3d, jobs_src):
    src = tmp_path / "src"
    src.mkdir()
    (src / "mann3d.py").write_text(m3d, encoding="utf-8")
    (src / "mk_jobs.py").write_text(jobs_src, encoding="utf-8")
    r = run(tmp_path, m3d_src=str(src))
    assert r.rc == 1 and "기존 코드 구조가 바뀜" in r.err, (r.rc, r.err)
    assert not (src / "__pycache__").exists()


@needs_m3d
@pytest.mark.parametrize("box", ["off", pytest.param("on", marks=BWRAP)])
def test_through_job_runner(env, box):
    """조각 5 실행기를 거쳐 1회: config 두 칸으로 생긴 m3d_preview · 칸 검사(빠진 칸은 기본값) · 고정 칸 m3d_src"""
    edit_config(env, m3d_python=PY, m3d_src=SRC, bwrap="bwrap" if box == "on" else None)
    with app_client(env) as c:
        login(c, env)
        r = start_job(c, "m3d_preview", preset="100")
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        m = wait_job(c, jid, timeout=120)
    d = env.var / "jobs" / jid
    assert (m["status"], m["sandbox"]) == ("done", box), (d / "stderr.log").read_bytes().decode("utf-8", "replace")
    doc = json.loads((d / "result.json").read_text(encoding="utf-8"))
    res = doc["result"]
    assert {f["path"] for f in doc["files"]} == FILES and res["preset"] == "100"
    assert isinstance(res["tag"], str) and res["tag"]
    assert set(res["code"]["sha256"]) == {"mann3d.py", "mk_jobs.py"}
    commit = res["code"]["commit"]
    assert commit is None or re.fullmatch(r"[0-9a-f]{40}", commit)
    if box == "on":  # docs/pose3d.md 10절: 저장소면 격리 안에서도 커밋 번호(시험이 밖에서 잰 값과 같음)
        g = subprocess.run(["git", "-C", SRC, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5)
        assert commit == (g.stdout.strip() if g.returncode == 0 else None)
    assert json.loads((d / "job.json").read_text(encoding="utf-8"))["m3d_src"] == SRC
