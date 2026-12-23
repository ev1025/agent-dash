"""조각 8 묶음 도구(tools/design/3d/image/mann3d/render_batch.py)

- 늘: 순수 함수(펼치기 · 이름 · 상자 글 · check_box)를 경로로 불러 numpy 없이 본다. 등록표 m3d_batch 칸과 도구 상수가 맞는지
- 환경변수 AGENT_DASH_M3D_PY · AGENT_DASH_M3D_SRC가 있을 때만: 도구를 조각 5 실행기와 같은 명령 · 환경으로 직접 돌린다
"""
import ast
import importlib.util
import json
import math
import re
import subprocess
from pathlib import Path

import pytest

from app.services import flow_service as flows
from app.services import job_service as jobs
from app.services import synth_service as synth
from test_m3d import BODY, PY, SRC, needs_m3d, png, png_size, tool_env

TOOL = jobs.TOOLS_DIR / "design" / "3d" / "image" / "mann3d" / "render_batch.py"
ZIMAGE = jobs.TOOLS_DIR / "design" / "2d" / "zimage"  # 조각 10 생성 도구(post.py 순수 함수 · gen.py)
_spec = importlib.util.spec_from_file_location("render_batch", TOOL)
rb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rb)  # 무거운 불러오기(numpy · cv2 · render_preview)는 main() 안이라 여기서는 없다

BATCH = jobs.M3D_BATCH["fields"]
DEFAULTS = {k: f.get("default") for k, f in BATCH.items()}
GRID = {k: DEFAULTS[k] for k in rb.GRID}  # 확인 카드 기본 격자
NAME = re.compile(r"[A-Za-z0-9_]{1,80}")
SIX = [{"head": 106 + 30 * i, "pitch": 9 + 3 * i} for i in range(6)]  # 모로 틀의 시점 목록 흉내


def grid(**kw) -> dict:
    return GRID | kw


# 순수 함수 --------------------------------------------------------------------------
def test_tool_constants_match_registry():
    """도구의 판정 상수는 등록표와 같아야 한다(한쪽만 고치면 시험이 잡는다)"""
    assert rb.MAX == synth.BATCH_MAX == 24
    for key, (lo, hi) in rb.RANGE.items():
        assert (jobs.M3D["fields"][key]["min"], jobs.M3D["fields"][key]["max"]) == (lo, hi)
        assert (BATCH[f"{key}_from"]["min"], BATCH[f"{key}_from"]["max"]) == (lo, hi)
        assert BATCH[f"{key}_step"]["max"] == hi - lo and BATCH[f"{key}_n"]["type"] == "int"
    assert set(BATCH) == set(jobs.M3D["fields"]) - {"pitch", "dist", "head"} | set(rb.GRID) | set(rb.COND)
    assert {k for k, f in BATCH.items() if f["type"] == "multi"} == set(rb.COND)  # 조건 칸 = 목록에 넣는 칸
    assert DEFAULTS["n"] == 1024 and jobs.M3D_BATCH["own"] is True and jobs.M3D_BATCH["gpu"] is False
    assert {k: v for k, v in BATCH.items() if k not in rb.GRID and k not in rb.COND and k != "n"} == {
        k: v for k, v in jobs.M3D["fields"].items() if k not in ("pitch", "dist", "head", "n")}  # 같은 몸 칸은 미리보기와 같은 정의


def test_default_grid_is_one_turn_of_old_rule():
    """기본 격자 = 기존 회전 규칙 가운데 값 근사: 머리 6칸 × 내려다보는 각 4칸 × 거리 1 = 24"""
    got = rb.plan(grid())
    assert len(got) == 24
    assert sorted({h for h, _, _ in got}) == [105, 135, 165, 195, 225, 255]
    assert sorted({p for _, p, _ in got}) == [9, 14, 19, 24] and {d for _, _, d in got} == {7}


@pytest.mark.parametrize("hn,pn,dn", [(1, 1, 1), (2, 3, 4), (6, 4, 1), (1, 1, 24), (3, 8, 1)])
def test_count_is_product_and_names_are_safe(hn, pn, dn):
    cfg = grid(head_from=100, head_step=7, head_n=hn, pitch_from=6, pitch_step=2, pitch_n=pn, dist_from=3, dist_step=0.5,
               dist_n=dn)
    got = rb.plan(cfg)
    assert len(got) == hn * pn * dn == len(set(got))
    assert sorted(got) == sorted((100 + 7 * i, 6 + 2 * j, 3 + 0.5 * k) for i in range(hn) for j in range(pn) for k in range(dn))
    names = [rb.name(i, *v) for i, v in enumerate(got, 1)]
    assert len(set(names)) == len(names) and all(NAME.fullmatch(n) for n in names)


def test_name_shape():
    assert rb.name(7, 135, 14.4, 6.0) == "v007_h135_p14_d60"
    assert rb.name(24, 92, 5, 3.0) == "v024_h92_p5_d30" and NAME.fullmatch(rb.name(999, 268.0, 60.0, 15.0))


def test_onside_uses_view_list_times_distance():
    """모로 틀: 시점 목록 전부 × 거리 개수(머리 · 내려다보는 각 격자는 쓰지 않음)"""
    got = rb.plan(grid(head_n=24, pitch_n=24, dist_from=5, dist_step=2, dist_n=3), SIX)
    assert len(got) == 18 and [(h, p) for h, p, _ in got[::3]] == [(v["head"], v["pitch"]) for v in SIX]
    assert {d for _, _, d in got} == {5, 7, 9}
    assert isinstance(rb.plan(grid(dist_n=5), SIX), str)  # 6 × 5 = 30장


@pytest.mark.parametrize("kw", [dict(head_from=250, head_step=30, head_n=2),  # 끝 값 280
                                dict(pitch_from=50, pitch_step=6, pitch_n=3),  # 50 · 56은 범위 안이지만 62는 밖
                                dict(dist_from=14, dist_step=1.5, dist_n=2),
                                dict(head_n=5, pitch_n=5),  # 25장
                                dict(head_n=24, pitch_n=24, dist_n=24)])
def test_out_of_range_or_too_many_is_refused(kw):
    assert isinstance(rb.plan(grid(**kw)), str)


def test_float_steps_do_not_overshoot_the_end():
    """3.9 + 10 × 1.11 같은 셈의 소수 오차로 끝 값 15를 넘었다고 거절하지 않는다"""
    got = rb.plan(grid(head_n=1, pitch_n=1, dist_from=3.9, dist_step=1.11, dist_n=11))  # 3.9 + 10 × 1.11 = 15.000000000000002
    assert len(got) == 11 and got[-1][2] == 15
    assert len(rb.plan(grid(head_from=92, head_step=176, head_n=2, pitch_from=5, pitch_step=55, pitch_n=2))) == 4


@pytest.mark.parametrize("box,size,want", [
    ([600, 400, 700, 576], (1280, 720), "1 0.507812 0.677778 0.078125 0.244444\n"),
    ([10.5, 20.0, 110.5, 220.0], (640, 480), "1 0.094531 0.250000 0.156250 0.416667\n"),
    ([0, 0, 1280, 720], (1280, 720), "1 0.500000 0.500000 1.000000 1.000000\n"),  # 가장자리에 닿음
    ([1180.3, 669.5, 1280.0, 720.0], (1280, 720), "1 0.961055 0.964931 0.077891 0.070139\n")])
def test_box_text(box, size, want):
    """YOLO 한 줄: 클래스 1(쓰러짐) · 배경 폭 · 높이로 나눈 가운데 · 크기, 소수 6자리. 스스로 check_box를 지난다"""
    got = rb.box_text(box, *size)
    assert got == want and rb.check_box(got)


GOOD = ["1 0.5 0.5 0.2 0.2\n", "1 0.500000 0.500000 1.000000 1.000000", "0 0.1 0.1 0.2 0.2\n",
        "1 0.9999995 0.5 0.000001 0.1\n"]
BAD = ["", "\n", "1 0.5 0.5 0.2\n", "1 0.5 0.5 0.2 0.2 0.1\n", "1 0.5 0.5 0.2 0.2\n1 0.5 0.5 0.2 0.2\n",
       "1.0 0.5 0.5 0.2 0.2\n", "-1 0.5 0.5 0.2 0.2\n", "x 0.5 0.5 0.2 0.2\n", "1 nan 0.5 0.2 0.2\n",
       "1 0.5 inf 0.2 0.2\n", "1 0.5 0.5 -0.2 0.2\n", "1 0.5 0.5 0 0.2\n", "1 0.5 0.5 0.2 1.5\n",
       "1 0.95 0.5 0.2 0.2\n", "1 0.5 0.02 0.2 0.2\n", "1 -0.1 0.5 0.1 0.1\n", "1 0.5 0.5 0.2 0.2\n\n"]


@pytest.mark.parametrize("text", GOOD)
def test_check_box_accepts(text):
    assert rb.check_box(text)


@pytest.mark.parametrize("text", BAD)
def test_check_box_refuses(text):
    assert not rb.check_box(text)


# 실제 엔진 --------------------------------------------------------------------------
def run(tmp_path, name: str = "a", **kw):
    """등록표 m3d_batch 기본값 + 바꿀 칸 + m3d_src로 job.json을 만들어 조각 5 명령 그대로 한 번 돌린다"""
    d = tmp_path / name
    (d / "out").mkdir(parents=True)
    (d / "tmp").mkdir()
    (d / "job.json").write_text(json.dumps(DEFAULTS | {"m3d_src": SRC} | kw), encoding="utf-8")
    p = subprocess.run([PY, str(TOOL), "--config", str(d / "job.json"), "--out", str(d / "out")], cwd=d / "out",
                       env=tool_env(d), capture_output=True, timeout=600)
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    last = json.loads(lines[-1]) if lines and lines[-1].startswith("{") else {}
    out = d / "out"
    man = json.loads((out / "manifest.json").read_bytes()) if (out / "manifest.json").is_file() else None
    return p.returncode, lines, p.stderr.decode("utf-8", "replace"), out, last.get("result"), man


def files(out, kind: str) -> list:
    return sorted(p.name for p in (out / kind).iterdir()) if (out / kind).is_dir() else []


@needs_m3d
def test_real_default_batch(tmp_path):
    """비모로 1틀 기본 24장: 깊이 · 상자 각 24 + 시트 + 목록, 모든 상자가 check_box를 지남, 요청 값 = 펼친 값, 몸은 같음"""
    rc, lines, err, out, res, man = run(tmp_path, preset="100", seed=3)
    assert rc == 0, err
    want = rb.plan(grid())
    names = [rb.name(i, *v) for i, v in enumerate(want, 1)]
    assert files(out, "depth") == [n + ".png" for n in sorted(names)] and files(out, "box") == [n + ".txt" for n in sorted(names)]
    assert {p.name for p in out.iterdir()} == {"depth", "box", "sheet.png", "manifest.json"}
    assert all(rb.check_box((out / "box" / f).read_text(encoding="ascii")) for f in files(out, "box"))
    objs = [json.loads(x) for x in lines]
    assert [o.get("msg") for o in objs[:-1]] == [f"{i}/24" for i in range(1, 25)] and objs[-2]["progress"] == 1
    assert res == {"count": 24, "files": {"depth": 24, "box": 24}, "ignored": [], "warnings": []}
    assert all(line.isascii() for line in lines) and len(lines[-1].encode()) < 64 << 10
    assert [v["name"] for v in man["variants"]] == names
    assert [(v["head"], v["pitch"], v["dist"]) for v in man["variants"]] == want
    assert (man["preset"], man["seed"], man["n"], man["cls"], man["bg_size"], man["background"]) == ("100", 3, 1024, 1, [1280, 720], None)
    assert set(man["values"]) == {*jobs.LIMBS, "prone"} and man["ignored"] == [] and man["code"]["sha256"]
    assert man["conditions"] == {"weather": ["맑음"], "time": ["점심"], "camera": ["RGB"], "clothes": ["무관"],
                                 "gender": ["남"]}  # 등록표 기본값(조건 5칸)
    for v in man["variants"]:
        assert (out / "box" / f"{v['name']}.txt").read_text(encoding="ascii") == rb.box_text(v["box_bg"], 1280, 720)
        assert {k: v["info"][k] for k in BODY} == {k: man["variants"][0]["info"][k] for k in BODY}  # 시드 하나 = 같은 몸
        assert len(v["kp_bg"]) == len(v["sc"]) == 17 and isinstance(v["ang"], (int, float)) and v["tpl"]["tgt"] == "100"
    assert png_size(out / "sheet.png") == [1536, 1024] and png_size(out / "depth" / f"{names[0]}.png") == [1024, 1024]
    text = (out / "manifest.json").read_text(encoding="utf-8") + lines[-1]
    assert all(json.dumps(p)[1:-1] not in text for p in (SRC,))  # 목록 · 결과에 기존 코드 경로 없음


@needs_m3d
def test_real_same_grid_same_bytes(tmp_path):
    kw = dict(preset="200a", seed=5, n=256, head_n=2, pitch_n=1, dist_n=1, arm_l=150)
    a, b = run(tmp_path, "a", **kw), run(tmp_path, "b", **kw)
    assert a[0] == b[0] == 0, a[2]
    for kind in ("depth", "box"):
        assert files(a[3], kind) == files(b[3], kind) and len(files(a[3], kind)) == 2
        assert all((a[3] / kind / f).read_bytes() == (b[3] / kind / f).read_bytes() for f in files(a[3], kind))
    assert a[5] == b[5] and a[5]["values"]["arm_l"] == 150  # 받은 팔다리 칸이 모든 변형에


@needs_m3d
def test_real_onside_uses_view_list(tmp_path):
    rc, lines, err, out, res, man = run(tmp_path, preset="모로a", seed=7, n=256, dist_from=6, dist_step=2, dist_n=2, arm_l=90)
    assert rc == 0, err
    assert res["count"] == len(man["variants"]) == 12 and len(files(out, "depth")) == 12
    assert set(res["ignored"]) == set(rb.GRID) - {"dist_from", "dist_step", "dist_n"} | {"arm_l"} and man["values"] is None
    heads = [v["head"] for v in man["variants"][::2]]
    assert len(heads) == 6 and all(92 <= h <= 268 for h in heads) and {v["dist"] for v in man["variants"]} == {6, 8}
    assert all(rb.check_box((out / "box" / f).read_text(encoding="ascii")) for f in files(out, "box"))


@needs_m3d
@pytest.mark.parametrize("kw", [dict(head_from=250, head_step=30, head_n=2), dict(head_n=5, pitch_n=5)])
def test_real_bad_grid_exit_2_before_render(tmp_path, kw):
    rc, lines, err, out, res, man = run(tmp_path, **kw)
    assert rc == 2 and res is None and list(out.iterdir()) == [], err


@needs_m3d
def test_real_person_bigger_than_background_exit_2(tmp_path):
    rc, lines, err, out, res, man = run(tmp_path, n=256, head_n=1, pitch_n=1, size=1,
                                        background=png(tmp_path / "bg.png", 120, 400))
    assert rc == 2 and res is None and "배경보다" in err


def test_tool_compiles():
    compile(TOOL.read_bytes(), str(TOOL), "exec")
    assert math.isclose(rb.spread(grid(), "dist")[0], 7)


# 조각 10: 라벨 클래스 · 생성 도구 -----------------------------------------------------
def consts(path: Path, *names) -> dict:
    """최상위 대입의 글자 값(numpy 없이 ast로)"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {t.id: ast.literal_eval(s.value) for s in tree.body if isinstance(s, ast.Assign) for t in s.targets
            if isinstance(t, ast.Name) and t.id in names}


def test_class_and_words_match_registry():
    """묶음 클래스 = 자세(누움 3개만 1, 2클래스: 사람 · 쓰러짐). post.py 조건 순서 · 기본값 · 자세 말 = 등록표. 상자 글 클래스 인자"""
    cls = consts(jobs.BODY_DIR / "batch.py", "CLS")["CLS"]
    assert set(cls) <= set(jobs.POSTURES)
    assert {p: cls.get(p, 0) for p in jobs.POSTURES} == {p: int(p.startswith("lying_")) for p in jobs.POSTURES}
    got = consts(ZIMAGE / "post.py", "ORDER", "DEFAULT", "POSE", "PERSON")
    assert got["ORDER"] == {k: tuple(f["options"]) for k, f in jobs.CONDITIONS.items()}
    assert {k: [v] for k, v in got["DEFAULT"].items()} == {k: f["default"] for k, f in jobs.CONDITIONS.items()}
    assert set(got["POSE"]) == set(jobs.POSTURES)
    # 사람 칸(조각 15, 성별은 남 · 여만): 생성은 등록표 값을 다 알고, 더 아는 값은 무관뿐(옛 묶음 목록)
    assert list(got["PERSON"]) == list(jobs.PERSON)
    for k, f in jobs.PERSON.items():
        assert [o for o in got["PERSON"][k] if o in f["options"]] == f["options"] and set(got["PERSON"][k]) - set(f["options"]) <= {"무관"}
    assert {k: (f["type"], f["default"]) for k, f in jobs.PERSON.items()} == {"clothes": ("multi", ["무관"]), "gender": ("multi", ["남"])}
    assert rb.COND == (*jobs.CONDITIONS, *jobs.PERSON) == ("weather", "time", "camera", "clothes", "gender")
    assert rb.box_text([600, 400, 700, 576], 1280, 720, cls=0) == "0 0.507812 0.677778 0.078125 0.244444\n"
    assert rb.box_text([600, 400, 700, 576], 1280, 720) == "1 0.507812 0.677778 0.078125 0.244444\n"  # mann3d 엔진은 그대로
    for p in ZIMAGE.iterdir():
        if p.suffix in (".py", ".md"):
            assert b"\r" not in p.read_bytes(), p.name
            if p.suffix == ".py":
                compile(p.read_bytes(), str(p), "exec")


def test_count_and_chunk_constants():
    """조각 15: 장 수 상한 10000 = 생성 도구 · 흐름 칸 · 생성 작업 칸(판정 저장 상한 · /api/synth는 test_gen), 작업 나눔 24장 = 묶음 상한"""
    assert jobs.COUNT_MAX == 10_000 == consts(ZIMAGE / "gen.py", "COUNT_MAX")["COUNT_MAX"]
    count = flows.FLOWS["yolo_synth"]["fields"]["count"]
    assert (count["type"], count["min"], count["max"], count["optional"]) == ("int", 1, jobs.COUNT_MAX, True)
    z = jobs.ZIMAGE["fields"]
    assert [(z[k]["min"], z[k]["max"], z[k]["optional"]) for k in ("count", "start", "stop")] == [
        (1, jobs.COUNT_MAX, True), (0, jobs.COUNT_MAX - 1, True), (1, jobs.COUNT_MAX, True)]
    graph = jobs.TOOLS_DIR.parent / "workflows" / "yolo_synth" / "graph.py"
    assert consts(graph, "CHUNK")["CHUNK"] == rb.MAX == synth.BATCH_MAX == 24
    for name in ("M3D_BATCH", "BODY_BATCH"):  # 두 묶음 칸 모두 조건 5칸(rb.COND를 같이 씀, 새 엔진의 몸 방향 목록 heads 밖)
        f = getattr(jobs, name)["fields"]
        assert [k for k, v in f.items() if v["type"] == "multi" and k != "heads"] == list(rb.COND), name


@pytest.mark.skipif(not (PY and Path(PY).is_file()), reason="AGENT_DASH_M3D_PY(numpy · cv2 파이썬)가 있어야 함")
def test_zimage_self_tests():
    """생성 도구 자체 시험(가짜 생성기로 끝까지, AGENT_DASH_M3D_SRC가 있으면 실제 weather · m3_ext · img_box도)"""
    p = subprocess.run([PY, "-B", str(ZIMAGE / "test_post.py")], capture_output=True, timeout=600)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-3000:]
