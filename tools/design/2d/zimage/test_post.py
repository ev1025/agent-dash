"""조각 10 생성 도구 자체 시험(numpy · cv2 파이썬, torch 없음). 실행: python test_post.py (종료 0 = 통과)

- 늘: post.py 순수 함수, gen.py 입력 확인 · 차례(가짜 생성기 · 가짜 외부 코드 폴더로 모델 없이 끝까지) · 모양(최상위 import)
- 환경변수 AGENT_DASH_M3D_SRC(이 저장소에 없는 별도 후처리 코드 폴더)가 있으면: 실제 weather · m3_ext · img_box로 후처리 ·
  색 맞춤 · 끝까지, 없으면 건너뜀
- 실제 GPU 갈래(load_gpu: Z-Image · ControlNet · yolo)는 여기서 돌지 않는다(GPU 서버 첫 실측, docs/gen2d.md 18절)
"""
import ast
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
BLENDER = HERE.parents[1] / "3d" / "image" / "blender"
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(BLENDER))
import gen  # noqa: E402
import post  # noqa: E402
import run  # noqa: E402  (Blender 엔진의 붙이기 식: run.place)

SRC = os.environ.get("AGENT_DASH_M3D_SRC", "")
REAL = bool(SRC) and all((Path(SRC) / f).is_file() for f in gen.SRC_FILES)
W, H = 1280, 720
PERSON = np.array([40, 50, 170])  # 가짜 생성기가 그리는 사람 색(BGR)
ITEM = {"name", "i", "head", "pitch", "dist", "conditions", "cls", "attempts", "drop", "img", "label", "layer", "box",
        "plan_box", "score", "applied"}


def ellipse(n, c, ax):
    m = np.zeros((n, n), np.uint8)
    cv2.ellipse(m, c, ax, 0, 0, 360, 1, -1)
    return m.astype(bool)


def texture(seed=0, mean=150):
    """배경 흉내: 고른 밝기 + 무늬"""
    rng = np.random.default_rng(seed)
    g = cv2.GaussianBlur(rng.normal(mean, 25, (H, W, 3)).astype(np.float32), (0, 0), 3)
    return np.clip(g, 0, 255).astype(np.uint8)


def png(path: Path, img) -> None:
    path.write_bytes(cv2.imencode(path.suffix, img)[1].tobytes())


# post 순수 함수 --------------------------------------------------------------------------
def test_ctrl_depth_matches_old_depth_frame():
    m = re.search(r"^DEPTH_SPAN = ([0-9.]+)", (BLENDER / "run.py").read_text(encoding="utf-8"), re.M)
    assert m and post.SPAN == 2 * float(m.group(1))
    d = np.zeros((96, 96), np.uint16)
    d[10:40, 10:40] = 65535  # 가장 가까운 점
    d[10:40, 50:80] = round(65535 - 65534 / post.SPAN)  # 선 키만큼 뒤
    d[50:80, 10:40] = 1  # 가장 먼 점(150 × 1.2 = 180 단계 뒤 -> 90에서 자름)
    c = post.ctrl_depth(d)
    assert c.shape == (96, 96, 3) and c.dtype == np.uint8 and (c[..., 0] == c[..., 2]).all()
    assert c[25, 25, 0] == 255 and abs(int(c[25, 65, 0]) - 105) <= 1 and c[65, 25, 0] == 90 and c[90, 90, 0] == 0
    inner = cv2.erode((d > 0).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    assert c[..., 0][inner].min() >= 90


def test_ctrl_depth_smooth_keeps_outline():
    """smooth(σ, 렌더 px) > 0: 몸 안 깊이만 흐려 근육 같은 잔 굴곡을 지우고(옷을 그릴 여지) 실루엣 · 바탕 0은 그대로"""
    m = ellipse(256, (128, 128), (40, 100))
    yy, xx = np.indices((256, 256))
    d = np.where(m, 40000 + 3000 * ((yy // 6 + xx // 6) % 2), 0).astype(np.uint16)  # 잔 굴곡(체크무늬)
    c0, c6 = post.ctrl_depth(d), post.ctrl_depth(d, 6)
    assert (post.ctrl_depth(d, 0) == c0).all()
    inner = cv2.erode(m.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    assert c6[..., 0][inner].std() < 0.3 * c0[..., 0][inner].std()
    a, b = c0[..., 0] > 0, c6[..., 0] > 0
    assert (a & b).sum() / (a | b).sum() > 0.99 and not c6[~post.grow(m, 3)].any()


def test_grow_edge_box():
    assert (post.grow_px(1024), post.grow_px(512), post.grow_px(256)) == (28, 14, 7)
    m = np.zeros((40, 40), bool)
    m[20, 20] = True
    g = post.grow(m, 5)
    assert g.dtype == bool and g[20, 25] and g[15, 20] and not g[20, 26] and not g[15, 15]
    side = np.zeros((40, 40), bool)
    side[17, 39] = True
    assert not post.edge(m) and not post.edge(g) and post.edge(side) and post.edge(side.T) and post.edge(side[::-1, ::-1])
    assert post.box_of(m) == [20, 20, 21, 21] and post.box_of(g) == [15, 15, 26, 26] and post.box_of(m & False) is None


def test_finite():
    """사람이 화면을 다 덮으면 둘레가 없어 보임 값이 NaN: 결과 json에는 빈 값으로(allow_nan=False)"""
    assert post.finite((float("nan"), 12.5)) == [None, 12.5] and post.finite((None, float("inf"))) == [None, None]


def test_warp_is_run_place():
    """같은 place로 렌더 실루엣을 배경으로: run.place와 같은 그림, 상자는 box_bg와 1px 안(줄일 때 INTER_AREA도)"""
    n = 256
    mask = ellipse(n, (128, 140), (30, 80))
    box = post.box_of(mask)
    kp = np.zeros((17, 3))
    for pxh, size in ((160, 0.3), (400, 0.3), (160, 0.05)):
        mask_bg, _, info = run.place(mask, kp, box, pxh, np.zeros((H, W, 3), np.uint8), 0.4, 0.7, size)
        lin = post.warp(mask.astype(np.uint8) * 255, info["place"], (W, H), cv2.INTER_LINEAR) >= 128
        assert (lin != mask_bg).sum() <= 0.01 * mask_bg.sum()  # manifest의 place는 반올림한 값
        for got in (post.box_of(lin), post.box_of(post.warp(mask.astype(np.float32), info["place"], (W, H), cv2.INTER_AREA) > 0.5)):
            assert max(abs(a - b) for a, b in zip(got, info["box_bg"])) <= 1, (pxh, size, got, info["box_bg"])


def test_plain_and_around():
    bg = np.zeros((H, W, 3), np.uint8)
    bg[:, :640] = (10, 20, 30)
    bg[:, 640:] = (200, 100, 50)
    at = np.zeros((H, W), bool)
    at[100:200, 700:800] = True
    p = post.plain(bg, at, 64)  # 자리 평균 밝기의 무채색(색 바탕이면 사람에 그 색이 번짐)
    gray = round(0.114 * 200 + 0.587 * 100 + 0.299 * 50)
    assert p.shape == (64, 64, 3) and p.dtype == np.uint8 and (np.abs(p.astype(int) - gray) <= 1).all() and (p == p[0, 0, 0]).all()
    whole = post.plain(bg, at & False, 32)
    assert (whole == whole[0, 0, 0]).all() and abs(int(whole[0, 0, 0]) - cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY).mean()) <= 1
    assert post.around([100, 100, 200, 300], W, H) == (75, 50, 225, 350) and post.around([0, 600, 40, 720], W, H) == (0, 570, 50, 720)


def test_pick():
    plan = [100, 50, 160, 220]
    area = np.zeros((256, 256), bool)
    area[43:228, 93:168] = True
    assert post.pick([], [], plan, area) == (None, "사람 없음")
    assert post.pick([[100, 50, 160, 220]], [0.2], plan, area) == (None, "사람 없음")  # 확신도 0.25 아래
    assert post.pick([[150, 50, 210, 220]], [0.9], plan, area) == (None, "사람 없음")  # IoU 0.2
    two = [[100, 50, 160, 130], [100, 140, 160, 220]]
    assert post.pick(two, [0.9, 0.8], plan, area) == (None, "2명 이상")
    assert post.pick([[10, 10, 40, 40], [101, 52, 159, 221]], [0.95, 0.6], plan, area) == (1, None)  # 자리 밖 사람은 셈에서 뺌
    assert abs(post.iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9 and post.iou([0, 0, 1, 1], [2, 2, 3, 3]) == 0


def test_check_mask():
    n = 128
    plan = ellipse(n, (64, 64), (20, 40))
    assert post.check_mask(plan, plan) == (None, {"mask_iou": 1.0, "area_ratio": 1.0})
    small = np.zeros((n, n), bool)
    small[60:68, 60:69] = True  # 72px
    assert post.check_mask(small, plan)[0] == "작음"
    frag = np.zeros((n, n), bool)
    frag[30:60, 50:78] = True
    frag[70:100, 50:78] = True
    assert post.check_mask(frag, plan)[0] == "조각남"
    cut = ellipse(n, (64, 30), (20, 40))
    assert post.check_mask(cut, plan)[0] == "생성 잘림"
    off = ellipse(n, (80, 64), (20, 40))
    why, met = post.check_mask(off, plan)
    assert why == "틀 어긋남" and met["mask_iou"] < 0.6
    fat = ellipse(n, (64, 64), (26, 40))  # 넓이비 1.3: 통과
    assert post.check_mask(fat, plan)[0] is None
    fat = ellipse(n, (64, 64), (33, 40))  # 넓이비 약 1.65, IoU 약 0.6: 넓이비로 탈락
    why, met = post.check_mask(fat, plan)
    assert why == "틀 어긋남" and met["area_ratio"] > 1.5


def test_canny():
    """눈 배경 조건 그림: 윤곽선(canny)만 흰색(255)인 3채널, 평평하면 빈 그림"""
    img = np.full((H, W, 3), 100, np.uint8)
    assert post.canny(img).shape == (H, W, 3) and not post.canny(img).any()
    img[200:400, 300:700] = 220
    e = post.canny(img)
    assert set(np.unique(e)) == {0, 255} and (e[..., 0] == e[..., 2]).all() and e[200:400, 300].any() and not e[300, 500].any()


def test_off_canvas():
    """조각 97: 사람 마스크가 물고 온 생성 바탕(무채색 한 값)을
    뺀다. 마스크 바깥 줄과 이어진 바탕색 덩어리만: 색 있는 곳 · 사람 안쪽 회색은 두고, 너무 많이 빠지면(회색 옷) 손대지 않는다"""
    n = 96
    plain = np.full((n, n, 3), 115, np.uint8)
    g = plain.copy()
    g[30:60, 30:60] = (200, 60, 40)  # 사람(색 옷)
    g[40:50, 40:50] = 118  # 사람 안쪽 회색(바깥과 안 이어짐)
    g[30:60, 60:70] = 127  # 사람 옆 바탕 테(생성 자리 안은 바탕보다 조금 밝다)
    m = np.zeros((n, n), bool)
    m[30:60, 30:70] = True  # 분할이 사람 + 오른쪽 바탕 10px을 같이 잡음
    got = post.off_canvas(m, g, plain)
    assert got.dtype == bool and got[30:60, 30:60].all() and not got[30:60, 60:70].any() and got.sum() == 900
    tint = g.copy()
    tint[30:60, 60:70] = (135, 115, 100)  # 밝기는 바탕 같아도 색이 있음
    assert post.off_canvas(m, tint, plain).sum() == m.sum()
    far = g.copy()
    far[30:60, 60:70] = 115 + post.BG_TOL + 1  # 바탕과 문턱 넘게 다름(밝은 옷)
    assert post.off_canvas(m, far, plain).sum() == m.sum()
    gray = plain.copy()
    gray[30:60, 30:40] = (200, 60, 40)  # 마스크의 75%가 바탕색: 회색 옷으로 보고 그대로
    assert post.off_canvas(m, gray, plain).sum() == m.sum()
    assert post.off_canvas(m & False, g, plain).sum() == 0


def test_largest_and_gray():
    m = np.zeros((64, 64), bool)
    m[10:40, 10:30] = True
    m[50:54, 50:54] = True  # 떨어진 조각
    got = post.largest(m)
    assert got.dtype == bool and got.sum() == 600 and not got[50:54, 50:54].any() and post.largest(m & False).sum() == 0
    img = np.full((H, W, 3), 90, np.uint8)
    assert post.gray(img)
    img[:, :, 2] = 140  # 붉은 기
    assert not post.gray(img)
    img = np.full((H, W, 3), 90, np.uint8)
    img[300:340, 600:630] = (30, 40, 200)  # 붙인 사람 정도의 색은 무채색 판정을 바꾸지 않음
    assert post.gray(img)


def test_oks():
    plan = np.arange(34, dtype=float).reshape(17, 2) * 3
    vis = np.ones(17, bool)
    assert post.oks(plan, plan, vis, 5000) == 1.0
    far = post.oks(plan + 30, plan, vis, 5000)
    near = post.oks(plan + 3, plan, vis, 5000)
    assert 0 < far < near < 1 and post.oks(plan, plan, ~vis, 5000) is None and post.oks(None, plan, vis, 5000) is None
    vis[:5] = False  # 얼굴 점을 빼면 그 점이 틀려도 같다
    bad = plan.copy()
    bad[:5] += 100
    assert post.oks(bad, plan, vis, 5000) == 1.0


def body_kp(turn=0.0):
    """시험용 몸 관절(17, 2): 머리가 위(y 작음), 손목은 허리 옆. turn = 몸을 돌린 각(라디안, 누운 몸은 pi/2)"""
    kp = np.zeros((17, 2))
    kp[:5] = [(0, -60), (-4, -62), (4, -62), (-8, -58), (8, -58)]  # 얼굴
    kp[5:7], kp[7:9], kp[9:11] = [(-20, -40), (20, -40)], [(-24, -15), (24, -15)], [(-26, 5), (26, 5)]  # 어깨 · 팔꿈치 · 손목
    kp[11:13], kp[13:15], kp[15:17] = [(-12, 10), (12, 10)], [(-12, 50), (12, 50)], [(-12, 90), (12, 90)]  # 엉덩이 · 무릎 · 발목
    c, s = np.cos(turn), np.sin(turn)
    return kp @ np.array([[c, s], [-s, c]]) + 200



def test_face_words():
    """조각 64: 깊이 그림은 앞 · 뒤가 거의 같아
    3D가 정한 얼굴 점 보임(sc 코 · 두 눈: 2 보임 · 1 카메라 반대쪽 · 0 화면 밖)으로 얼굴 방향 말을 붙인다. 다 보이면 앞, 다 가리면 뒤,
    그 사이는 옆, 화면 밖이 있거나 보임 꼴이 아니면(옛 묶음의 확신도) 말하지 않음"""
    sc = lambda *f: [*f, 2, 2] + [2] * 12  # noqa: E731
    assert [post.face(sc(2, 2, 2)), post.face(sc(1, 1, 1)), post.face(sc(2, 2, 1)), post.face(sc(1, 2, 1))] == [
        post.FACE["front"], post.FACE["back"], post.FACE["side"], post.FACE["side"]]
    assert post.face(sc(2.0, 2.0, 2.0)) == post.FACE["front"]
    for bad in (sc(2, 0, 2), sc(0, 0, 0), sc(0.9, 0.8, 0.7), sc(1, 1, 0.5)):
        assert post.face(bad) == "", bad
    assert "back of the head" in post.FACE["back"] and "camera" in post.FACE["front"]
    w = post.words("stand", None, 0, post.ARMS[1], post.FACE["back"])
    assert w == f"a person standing {post.ARMS[1]}, {post.FACE['back']}"
    assert post.words("stand", None, 0, "", post.FACE["front"]) == f"a person standing, {post.FACE['front']}"
    assert post.words("stand") == "a person standing"
    assert post.prompt("stand", "", None, 0, "", post.FACE["side"]).startswith(f"{post.HEAD}, a person standing, {post.FACE['side']}, ")


def test_gen_face_words():
    """조각 64: 보기마다 계획 얼굴 점 보임으로 말(장 말 · 프롬프트). 같은 보기는 같은 말"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)
        man = json.loads((root / "batch" / "manifest.json").read_text(encoding="utf-8"))
        for v, f in zip(man["variants"], ((1, 1, 1), (2, 2, 2), (2, 2, 1), (0, 0, 0))):
            v["sc"][:3] = list(f)
        (root / "batch" / "manifest.json").write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
        rc, lines, err, fake = run_job(root, b, count=8, start=0, stop=8)
        assert rc == 0, err
        R = lines[-1]["result"]
        want = {10: post.FACE["back"], 20: post.FACE["front"], 40: ""}
        for x in R["items"]:
            if x["head"] in want and x["drop"] is None:
                w = R["prompts"][x["name"]]
                assert (w.endswith(f", {want[x['head']]}") if want[x["head"]] else all(f not in w for f in post.FACE.values())), (x["head"], w)
        assert any(post.FACE["back"] in t for t in fake.prompts) and any(post.FACE["front"] in t for t in fake.prompts)


def test_check_face():
    """조각 66: 자세 모델 코 · 두 눈 확신도 >= FACE_CONF를 보임으로 세어, 계획 앞(다 보임)인데 1개 이하 ·
    뒤(다 가림)인데 2개 이상이면 얼굴 방향 탈락. 옆 · 화면 밖 · 옛 묶음 · 확신도 없음은 재지 않음(옆은 먼 눈도 확신도가 높게 나옴)"""
    sc = lambda *f: [*f] + [2] * 14  # noqa: E731
    conf = lambda *f: [*f] + [0.9] * 14  # noqa: E731
    back, front = sc(1, 1, 1), sc(2, 2, 2)
    assert post.FACE_CONF == 0.5
    assert post.check_face(back, conf(0.1, 0.2, 0.49)) is None and post.check_face(back, conf(0.5, 0.1, 0.49)) is None
    assert post.check_face(back, conf(0.5, 0.5, 0.1)) == "얼굴 방향" and post.check_face(back, conf(0.9, 0.9, 0.9)) == "얼굴 방향"
    assert post.check_face(front, conf(0.9, 0.5, 0.1)) is None and post.check_face(front, conf(0.9, 0.9, 0.9)) is None
    assert post.check_face(front, conf(0.9, 0.49, 0.1)) == "얼굴 방향" and post.check_face(front, conf(0, 0, 0)) == "얼굴 방향"
    for s in (sc(2, 2, 1), sc(1, 2, 1), sc(0, 1, 1), sc(0, 0, 0), sc(0.9, 0.8, 0.7)):
        assert post.check_face(s, conf(0.9, 0.9, 0.9)) is None and post.check_face(s, conf(0, 0, 0)) is None, s
    assert post.check_face(back, None) is None and post.check_face(front, None) is None
    assert post.check_face(np.array(back, float), np.array(conf(0.9, 0.9, 0.1), np.float32)) == "얼굴 방향"
    box = [10.0, 10.0, 50.0, 90.0]
    a, b = (box, "kp_a", "conf_a"), ([14.0, 10.0, 54.0, 90.0], "kp_b", "conf_b")
    assert post.pose_of([b, a], box) == ("kp_a", "conf_a") and post.pose_of([b], box) == ("kp_b", "conf_b")
    assert post.pose_of([([200.0, 200.0, 240.0, 280.0], "k", "c")], box) == (None, None) and post.pose_of([], box) == (None, None)


def test_gen_face_check():
    """조각 66: 뒤 계획에 얼굴이 그려진 장 · 앞 계획에 뒤통수가 그려진 장은 시드만 바꿔 다시, 옆 계획은 재지 않음"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)
        for v, f in zip(b.man["variants"], ((1, 1, 1), (2, 2, 2), (2, 2, 2), (2, 2, 1))):
            v["sc"][:3] = list(f)
        (root / "batch" / "manifest.json").write_text(json.dumps(b.man, ensure_ascii=False), encoding="utf-8")
        S, plan = b.man["seed"], plan_of(b, 4)
        at = {p["view"]: i for i, p in enumerate(plan, 1)}
        modes = {S + 1000 * at[0]: "face", S + 1000 * at[0] + 1: "noface", S + 1000 * at[1]: "noface",
                 S + 1000 * at[1] + 1: "face", S + 1000 * at[3]: "noface"}
        rc, lines, err, _ = run_job(root, b, modes)
        assert rc == 0, err
        it = {x["head"]: x for x in lines[-1]["result"]["items"]}
        for h, i in ((10, at[0]), (20, at[1])):
            assert it[h]["drop"] is None and it[h]["attempts"] == [{"seed": S + 1000 * i, "drop": "얼굴 방향"},
                                                                    {"seed": S + 1000 * i + 1, "drop": None}], h
        assert it[40]["drop"] is None and it[40]["attempts"] == [{"seed": S + 1000 * at[3], "drop": None}]
        assert lines[-1]["result"]["settings"]["drop"]["face_conf"] == 0.5


def test_arms_words():
    """팔 말(조각 55): 보이는 손목이 몸통 축으로 얼굴보다 멀면 든 팔.
    누운 몸(축이 가로)도 같다. 말은 자세 말 바로 뒤(docs/gen2d.md 18.3절 비교와 같은 자리)"""
    vis = np.ones(17, bool)
    for turn in (0.0, np.pi / 2, 2.0):
        kp = body_kp(turn)
        assert post.arms(kp, vis) == ""
        up = body_kp(turn)
        up[10] = body_kp(turn)[0] + (body_kp(turn)[0] - body_kp(turn)[11:13].mean(0)) * 0.3  # 오른손목을 머리 너머로
        assert post.arms(up, vis) == post.ARMS[1] and post.raised(up, vis) == [10], turn
        both = up.copy()
        both[9] = up[10] + 5
        assert post.arms(both, vis) == post.ARMS[2] and post.raised(both, vis) == [9, 10] and post.raised(kp, vis) == []
        hid = vis.copy()
        hid[10] = False  # 안 보이는 손목은 세지 않는다
        assert post.arms(up, hid) == "" and post.arms(both, hid) == post.ARMS[1]
    flat = body_kp()
    flat[11:13] = flat[5:7]  # 어깨 = 엉덩이(축 없음)
    assert post.arms(flat, vis) == ""
    arm = post.ARMS[1]
    assert post.words("lying_side", {"gender": "남"}, 0, arm) == f"a man lying on their side on the ground {arm}"
    assert post.prompt("lying_side", "x", None, 0, arm) == ", ".join(
        (post.HEAD, f"{post.POSE['lying_side']} {arm}", "x", post.SCENE, post.TAIL))
    assert post.words("stand", None, 0) == post.words("stand", None, 0, "") == post.POSE["stand"]


def test_check_arms():
    """팔 어긋남(조각 55, 12-21 세 입력 36장): 든 팔(raised)마다 손 자리(손목 + HAND × (손목 - 팔꿈치))에서 생성 사람 마스크까지
    거리 / √넓이 > ARM_FAR. 든 팔이 없거나 넓이 0이면 재지 않음, 팔꿈치가 안 보이면 손목 자리"""
    vis, area = np.ones(17, bool), 10000  # √넓이 100
    plan = body_kp()
    plan[8], plan[10] = (222, 140), (224, 120)  # 오른팔을 머리 너머로(손 자리 = (225, 110))
    assert post.raised(plan, vis) == [10]

    def cut(top):  # 몸 마스크(위 끝 y = top)
        m = np.zeros((300, 300), bool)
        m[top:, 170:240] = True
        return m

    gap = round(post.ARM_FAR * 100)
    assert post.check_arms(cut(105), plan, vis, area) is None  # 손까지 그려짐
    assert post.check_arms(cut(110 + gap - 2), plan, vis, area) is None  # 문턱 안
    assert post.check_arms(cut(110 + gap + 2), plan, vis, area) == "팔 어긋남"  # 손이 빠짐
    no_elbow = vis.copy()
    no_elbow[8] = False  # 팔꿈치가 안 보이면 손목 자리(y 120)
    assert post.check_arms(cut(110 + gap + 2), plan, no_elbow, area) is None
    assert post.check_arms(cut(120 + gap + 2), plan, no_elbow, area) == "팔 어긋남"
    no_wrist = vis.copy()
    no_wrist[10] = False  # 든 팔이 없음
    assert post.check_arms(cut(299), plan, no_wrist, area) is None and post.check_arms(cut(299), plan, vis, 0) is None
    assert post.check_arms(np.zeros((300, 300), bool), body_kp(), vis, area) is None  # 팔 내린 몸은 재지 않음
    edge = plan.copy()
    edge[10] = (299, -40)  # 손 자리가 그림 밖이면 가장자리 점에서 잰다(넘침 오류 없음)
    assert post.check_arms(np.ones((300, 300), bool), edge, vis, area) is None and post.check_arms(cut(0), edge, vis, area) == "팔 어긋남"
    row = {"kp_bg": (plan * 0.5 + [10, 20]).tolist(), "place": {"k": 0.5, "t": [10, 20]}}
    assert np.allclose(post.plan_kp(row), plan)


SIX = (*post.ORDER, *post.PERSON)  # 조건 6칸 차례


def test_picked():
    """manifest conditions -> {칸: [고른 값]}: 후처리 3칸 다음 사람 2칸(옷 · 성별, 나이 칸 없음), 값은 등록표 순,
    빠짐 · 빈 목록은 기본(사람 칸 무관). 옛 manifest의 나이 칸은 읽고 버린다"""
    assert post.picked({}) == {"weather": ["맑음"], "time": ["점심"], "camera": ["RGB"], "clothes": ["무관"], "gender": ["무관"]}
    assert list(post.picked({})) == list(SIX) == ["weather", "time", "camera", "clothes", "gender"]
    got = post.picked({"weather": ["눈", "맑음"], "time": [], "gender": ["여", "남"], "clothes": ["어두운", "무관"]})
    assert (got["weather"], got["time"], got["gender"], got["clothes"]) == (["맑음", "눈"], ["점심"], ["남", "여"], ["무관", "어두운"])
    assert post.picked({"weather": ["비"], "time": ["야간"], "camera": ["RGB"]})["gender"] == ["무관"]  # 옛 manifest(3칸)
    assert post.picked({"gender": ["여"], "age": ["노인", "아이"]}) == post.picked({"gender": ["여"]})  # 옛 manifest(나이 칸)
    for bad in ({"weather": ["황사"]}, {"time": "야간"}, {"camera": [1]}, {"clothes": ["검정"]}, {"gender": "남"}, {"gender": ["아이"]}):
        try:
            post.picked(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def counts(rows, key) -> dict:
    out = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + 1
    return out


def test_plan_balance_and_samples():
    """계획: 길이 N · 차원마다 값별 장 수 ⌊N/m⌋ 또는 ⌈N/m⌉ · N >= K면 모든 경우 ⌊N/K⌋번 이상 · 같은 시드 같은 계획 · 다른 시드 다른
    계획 · 1 · 2번 = 첫 줄 + 다른 차원 수가 가장 많은 줄(샘플)"""
    import math
    for dims in ({"view": list(range(24)), **post.picked({"time": ["점심", "야간"], "clothes": ["밝은", "어두운"],
                                                          "gender": ["남", "여"], "weather": ["맑음", "구름", "비", "눈"]})},
                 {"view": list(range(4)), **post.picked({"weather": ["맑음", "비"], "camera": ["RGB", "적외선"]})},
                 {"view": [0, 1, 2], **post.picked({})}):
        K = math.prod(map(len, dims.values()))
        for n in sorted({1, 2, 3, 24, 50, 96, 240, K, K + 5} - ({K, K + 5} if K > 240 else set())):
            p = post.plan(dims, n, 7)
            assert len(p) == n and all(list(r) == list(dims) for r in p) and p == post.plan(dims, n, 7), (K, n)
            for key, vals in dims.items():
                got = counts(p, key)
                assert set(got) <= set(vals) and all(got.get(v, 0) in (n // len(vals), -(-n // len(vals))) for v in vals), (K, n, key)
            if n >= K:
                combos = counts([{"c": tuple(r.values())} for r in p], "c")
                assert len(combos) == K and min(combos.values()) >= n // K, (K, n)
            if n > 2:
                diff = [sum(a != b for a, b in zip(p[0].values(), r.values())) for r in p]
                assert diff[1] == max(diff[1:]), (K, n, diff)
            if n >= 3 and K >= 2:
                assert any(post.plan(dims, n, s) != p for s in (8, 9, 10)), (K, n)
    assert [list(r.values()) for r in post.plan({"view": [0]}, 3, 1)] == [[0]] * 3


def test_plan_sample_views():
    """조각 62: first = [1번 보기들, 2번 보기들]이면
    1번 = 그 보기의 첫 줄, 2번 = 그 보기 줄 가운데 1번과 다른 차원이 가장 많은 줄. 계획에 그 보기가 없으면(N < K) 그 자리 줄의 보기만 바꾼다.
    나머지 줄 · 값별 장 수는 그대로(바꾼 경우만 보기 장 수가 1 어긋남), first가 하나면 2번은 예전 규칙"""
    dims = {"view": list(range(12)), **post.picked({"weather": ["맑음", "비"], "camera": ["RGB", "적외선"]})}
    for n in (2, 3, 24, 48, 60):
        p = post.plan(dims, n, 7)
        q = post.plan(dims, n, 7, first=[[0], [6]])
        assert [r["view"] for r in q[:2]] == [0, 6] and q == post.plan(dims, n, 7, first=[[0], [6]]), n
        if n >= 48:  # 그 보기 줄이 계획에 있음: 줄을 옮기기만
            assert sorted(map(str, q)) == sorted(map(str, p)), n
            diff = [sum(a != b for a, b in zip(q[0].values(), r.values())) for r in q if r["view"] == 6]
            assert diff[0] == max(diff), n
    q = post.plan(dims, 3, 7, first=[[3, 4], [3, 4]])  # 한 각이 여러 보기(각 · 거리)
    assert q[0]["view"] in (3, 4) and q[1]["view"] in (3, 4)
    q, p = post.plan(dims, 30, 7, first=[[5]]), post.plan(dims, 30, 7)
    assert q[0]["view"] == 5 and sorted(map(str, q)) == sorted(map(str, p))
    diff = [sum(a != b for a, b in zip(q[0].values(), r.values())) for r in q]
    assert diff[1] == max(diff[1:])
    assert [r["view"] for r in post.plan({"view": [0, 1]}, 1, 1, first=[[1], [0]])] == [1]
    assert post.plan(dims, 24, 7, first=[]) == post.plan(dims, 24, 7) == post.plan(dims, 24, 7, first=[[], []])


def test_shrink_keeps_foot_and_render():
    """키 비율 r: 발밑(box_bg 아래 가운데) 그대로 · 상자 r배 · (kp_bg - t) ÷ k 그대로(렌더 공간 · OKS 그대로) · 원래 행 안 바뀜 ·
    r 1이면 같음 · 새 place로 옮긴 렌더 상자 = 줄인 상자"""
    import copy
    k, t = 0.5, [100.0, 50.0]
    box_r = [200, 100, 320, 500]  # 렌더 상자
    row = {"name": "v001", "head": 0, "place": {"k": k, "t": t}, "box_bg": [k * box_r[0] + t[0], k * box_r[1] + t[1],
                                                                          k * box_r[2] + t[0], k * box_r[3] + t[1]],
           "kp_bg": [[k * (210 + 5 * i) + t[0], k * (110 + 20 * i) + t[1]] for i in range(17)], "depth": object(), "mask": object()}
    orig = copy.deepcopy({x: v for x, v in row.items() if x not in ("depth", "mask")})
    for r in (0.75, 0.94 * 0.96):
        s = post.shrink(row, r)
        assert {x: v for x, v in row.items() if x not in ("depth", "mask")} == orig and s is not row
        assert s["depth"] is row["depth"] and s["mask"] is row["mask"] and s["name"] == "v001"
        (x0, y0, x1, y1), (a0, b0, a1, b1) = s["box_bg"], row["box_bg"]
        assert abs((x0 + x1) / 2 - (a0 + a1) / 2) < 0.01 and abs(y1 - b1) < 0.01  # 발밑
        assert abs((x1 - x0) - r * (a1 - a0)) < 0.02 and abs((y1 - y0) - r * (b1 - b0)) < 0.02
        k2, t2 = s["place"]["k"], s["place"]["t"]
        assert abs(k2 - r * k) < 1e-9
        for p, q in zip(s["kp_bg"], row["kp_bg"]):
            assert all(abs((p[j] - t2[j]) / k2 - (q[j] - t[j]) / k) < 1e-6 for j in (0, 1))
        moved = [k2 * box_r[0] + t2[0], k2 * box_r[1] + t2[1], k2 * box_r[2] + t2[0], k2 * box_r[3] + t2[1]]
        assert max(abs(a - b) for a, b in zip(moved, s["box_bg"])) < 0.01
    assert post.shrink(row, 1) == row


def test_person_tables_and_words():
    """사람 말 · 키 표가 성별 값을 다 덮음(성별만, 나이 · 체형은 묶음 키 비율 scale) · 모든 r <= 1 · 사람 칸이 다 무관(또는
    옛 3칸)이면 지금 말과 글자까지 같음 · 사람 말 1번 · 옷 말은 CLOTHES[값] 안, 같은 시드 같은 문구 · prompt_frame + words = prompt"""
    assert set(post.WHO) == set(post.HEIGHT) == set(post.PERSON["gender"]) == {"무관", "남", "여"}
    assert post.WHO == {"무관": "a person", "남": "a man", "여": "a woman"}
    assert post.height({}) == post.height({"gender": "남"}) == 1 and post.height({"gender": "여"}) == 0.94  # 묶음 size = 남 키
    assert post.height({"gender": "여", "age": "아이"}) == 0.94  # 옛 나이 칸은 쓰지 않는다
    assert set(post.CLOTHES) == set(post.PERSON["clothes"]) - {"무관"}
    assert (len(post.CLOTHES["밝은"]), len(post.CLOTHES["어두운"])) == (8, 12)
    assert all(c.startswith(("wearing ", "dressed ")) for v in post.CLOTHES.values() for c in v)
    old = {"weather": "비", "time": "야간", "camera": "RGB"}
    none = old | {"clothes": "무관", "gender": "무관"}
    for posture in post.POSE:
        for user in ("", "  wearing a red jacket ", "a person in a gray hoodie"):
            want = post.prompt(posture, user)
            assert post.prompt(posture, user, none, 5) == post.prompt(posture, user, old, 5) == want
            f = post.frame(user)
            assert ", ".join(x for x in (f["head"], post.words(posture, none, 5), f["user"], f["scene"], f["tail"]) if x) == want
    cond = {"gender": "여", "clothes": "어두운"}
    w = post.words("lying_front", cond, 3)
    head, cloth = w.split(", ", 1)
    assert head == "a woman lying face down on the ground" and cloth in post.CLOTHES["어두운"]
    assert w == post.words("lying_front", cond, 3)
    assert len({post.words("stand", {"clothes": "밝은"}, s) for s in range(60)}) > 4  # 시드마다 다른 문구
    p = post.prompt("lying_front", "a person in a gray hoodie", cond, 3)
    assert p.lower().count("person") == 0 and p.count("woman") == 1 and p.startswith(post.HEAD + ", a woman")
    f = post.frame("x")
    assert ", ".join((f["head"], w, f["user"], f["scene"], f["tail"])) == post.prompt("lying_front", "x", cond, 3)
    dark = post.prompt("lying_front", "<사용자 글>", {"gender": "여", "clothes": "어두운"}, 3)
    assert dark == ("CCTV security camera footage, a woman lying face down on the ground, " + cloth
                    + ", <사용자 글>, daytime, outdoor, full body visible, fully clothed, wearing shoes, sharp focus, clear full body, realistic")
    for posture, said in post.POSE.items():
        assert said.startswith("a person") and post.words(posture, {"gender": "남"}).startswith("a man")


def test_person_seed():
    """같은 사람(묶음 시드 · 성별 · 옷이 같음)은 조건 · 보기가 달라도 같은 시드(옷 말을 같게, 한 사람의 다각도),
    사람이 다르거나 묶음 시드가 다르면 다른 시드, 0 <= 시드 < 2^31"""
    a = {"weather": "비", "time": "야간", "camera": "RGB", "gender": "여", "clothes": "어두운", "view": 3}
    assert post.person_seed(7, a) == post.person_seed(7, a | {"weather": "맑음", "time": "점심", "camera": "적외선", "view": 0})
    assert len({post.person_seed(7, a | {"gender": g, "clothes": c}) for g in ("남", "여") for c in ("밝은", "어두운")}) == 4
    assert post.person_seed(7, a) != post.person_seed(8, a) and 0 <= post.person_seed(7, a) < 2 ** 31
    assert post.person_seed(7, {}) == post.person_seed(7, {"gender": "무관", "clothes": "무관"})


def test_seeds_prompt():
    assert post.seeds(7, 2) == [2007, 2008, 2009, 2010] and post.seeds(0, 1, 2) == [1000, 1001]
    for posture in ("stand", "sit_chair", "sit_floor", "lying_back", "lying_front", "lying_side_l", "lying_side"):
        p = post.prompt(posture, "  wearing a red jacket ")
        assert p == ", ".join((post.HEAD, post.POSE[posture], "wearing a red jacket", post.SCENE, post.TAIL))
        assert ", ," not in post.prompt(posture, "") and post.prompt(posture, "").startswith(post.HEAD)
    assert "chair" not in post.POSE["sit_chair"] and "full body" in post.TAIL
    # 적외선도 컬러 낮 말로 그림(적외선 · 밤 말은 옷 없는 회색 마네킹, 같은 시드 비교 12-13). 무채색은 후처리
    assert "infrared" not in post.SCENE and "night" not in post.SCENE and "daytime" in post.SCENE
    assert "clear full body" in post.TAIL and "shoes" in post.TAIL and "fully clothed" in post.TAIL  # 빠지면 맨발 ·
    # 옷 없는 전신복으로 그림(12-13 그림 확인)
    for said in post.SNOW_PROMPT.values():  # 눈 배경 말에 카메라 · 지붕을 말하면 그것을 그려 넣음(12-13 실측)
        assert "CCTV" not in said and "roof" not in said and "snow" in said
    for said in ("a person in a gray hoodie", "A person wearing a gray hoodie", "one person in a gray hoodie"):  # 사람 두 번 -> 옷 무시
        p = post.prompt("stand", said)
        assert "wearing a gray hoodie" in p and p.lower().count("person") == 1, p
    assert "a man in a gray hoodie" in post.prompt("stand", "a man in a gray hoodie")  # 그 밖은 그대로


class FakeWeather:
    """weather 모듈 흉내: 부를 때의 전역(SOFT · SNOW_V)과 종류를 적는다"""

    def __init__(self):
        self.SOFT, self.SNOW_V, self.calls = None, 1, []

    def apply(self, img, kind, rng, box=None):
        self.calls.append((kind, self.SOFT, self.SNOW_V, box))
        return np.clip(img.astype(int) + 7, 0, 255).astype(np.uint8)


def fake_ext():
    calls = []

    def post_dark(im, prm):
        calls.append(prm)
        return (im * (0.5 if prm.get("k", 1) < 1 else 1)).astype(np.uint8)

    return {"post_dark": post_dark, "weather": FakeWeather()}, calls


def test_apply_conditions_order():
    bright = np.full((H, W, 3), 160, np.uint8)
    ext, calls = fake_ext()
    out, done = post.apply_conditions(bright, [10, 10, 50, 90], {"weather": "맑음", "time": "점심", "camera": "RGB"}, 5, ext)
    assert done == [] and (out == bright).all() and calls == [] and ext["weather"].calls == []
    out, done = post.apply_conditions(bright, [10, 10, 50, 90], {"weather": "비", "time": "야간", "camera": "RGB"}, 5, ext)
    assert done == ["야간", "비"] and calls == [post.TIME["야간"] | {"seed": 5}]  # 시간(어두워짐) -> 날씨(어두우니 빗줄기)
    assert ext["weather"].calls == [("비", False, 2, [10, 10, 50, 90])]
    assert abs(out.mean() - (80 + 7 * post.GAIN["비"])) <= 0.5  # 컬러 빗줄기는 옅게
    ext, calls = fake_ext()
    _, done = post.apply_conditions(bright, None, {"weather": "비", "time": "점심", "camera": "RGB"}, 1, ext)
    assert done == ["렌즈빗방울"] and ext["weather"].calls == [("렌즈빗방울", True, 2, None)]  # 밝은 장면에는 빗줄기 없음
    ext, calls = fake_ext()
    out, done = post.apply_conditions(bright, None, {"weather": "눈", "time": "아침", "camera": "적외선"}, 3, ext)
    assert done == ["아침", "적외선", "합성눈"] and ext["weather"].calls[0][0:3:2] == ("합성눈", 2)
    assert calls == [post.TIME["아침"] | {"seed": 3}, post.IR | {"seed": 3}]
    assert out.mean() == post.DARK_TO["아침"] + 7  # 아침은 목표 밝기까지만, 적외선 눈 · 비는 하얗게 다
    ext, calls = fake_ext()
    out, done = post.apply_conditions(bright, None, {"weather": "눈", "time": "점심", "camera": "RGB"}, 3, ext, look="합성눈")
    assert done == ["합성눈"] and ext["weather"].calls[0][:2] == ("합성눈", True)
    assert abs(out.mean() - (160 + 7 * post.GAIN["합성눈"] * post.BRIGHT_GAIN)) <= 0.5  # 밝을 때 내리는 눈은 잘 안 보임
    ext, calls = fake_ext()
    _, done = post.apply_conditions(bright, None, {"weather": "눈", "time": "점심", "camera": "RGB"}, 3, ext, look="안개")
    assert done == ["안개"] and ext["weather"].calls[0][:2] == ("안개", False)  # 밝은 안개(옅게 하지 않음)
    ext, calls = fake_ext()
    out, done = post.apply_conditions(bright, None, {"weather": "눈", "time": "점심", "camera": "RGB"}, 3, ext, look="덮임")
    assert done == [] and ext["weather"].calls == [] and (out == bright).all()  # 쌓인 눈만(배경은 gen이 바꿈)
    assert set(post.SNOW_LOOK) == {"안개", "덮임", "합성눈"}
    ext, calls = fake_ext()
    _, done = post.apply_conditions(bright, None, {"weather": "구름", "time": "해질녘", "camera": "RGB"}, 2, ext)
    assert done == ["해질녘", "구름"] and calls == [post.TIME["해질녘"] | {"seed": 2}, post.CLOUD | {"seed": 2}]
    assert set(post.TIME) == set(post.ORDER["time"]) and post.TIME["점심"] is None
    assert set(post.DARK_TO) == {k for k, v in post.TIME.items() if v}


def test_time_follows_background():
    """시간 후처리는 배경 밝기 기준: 이미 어두우면 건너뛰고, 목표보다 어두워지면 목표까지만. 무채색(적외선) 배경은 시간을
    건너뛰고 카메라를 적외선으로 본다(이중으로 어두워짐 · 파란 기 막기)"""
    ext, calls = fake_ext()
    dim = np.full((H, W, 3), post.DARK_TO["저녁"] - 5, np.uint8)
    dim[..., 2] += 10  # 색 있는 어두운 배경
    out, done = post.apply_conditions(dim, None, {"weather": "맑음", "time": "저녁", "camera": "RGB"}, 1, ext)
    assert done == [] and calls == [] and (out == dim).all()
    ext, calls = fake_ext()
    mid = np.full((H, W, 3), 100, np.uint8)
    out, done = post.apply_conditions(mid, None, {"weather": "맑음", "time": "저녁", "camera": "RGB"}, 1, ext)
    assert done == ["저녁"] and abs(out.mean() - post.DARK_TO["저녁"]) <= 1  # 가짜 post_dark는 50으로: 55까지만
    ext, calls = fake_ext()
    out, done = post.apply_conditions(mid, None, {"weather": "맑음", "time": "야간", "camera": "적외선"}, 1, ext)
    assert done == ["야간", "적외선"] and abs(out.mean() - post.IR_FLOOR) <= 1  # 적외선 조명: 너무 어둡게 하지 않음
    ext, calls = fake_ext()
    ir = np.full((H, W, 3), 60, np.uint8)
    out, done = post.apply_conditions(ir, None, {"weather": "비", "time": "야간", "camera": "RGB"}, 4, ext, gray_bg=True)
    assert done == ["적외선", "비"] and calls == [post.IR | {"seed": 4}] and out.mean() == 60 + 7  # 시간 없음 · 하얀 빗줄기


def test_ir_lights_person_when_dark():
    """적외선 + 어두운 장면(회색 평균 <= BRIGHT): 카메라 적외선 조명이 가까운 사람을 밝힘 -> 붙인 사람(alpha)만 감마 IR_LIFT.
    밝은 장면 · 컬러 카메라 · alpha 없음이면 그대로, 사람 밖은 늘 그대로"""
    a = np.zeros((H, W), np.float32)
    a[300:500, 600:700] = 1.0
    night = {"weather": "맑음", "time": "야간", "camera": "적외선"}
    dark = np.full((H, W, 3), 60, np.uint8)
    dark[300:500, 600:700] = 20  # 어두운 옷
    base, done = post.apply_conditions(dark, None, night, 1, fake_ext()[0], gray_bg=True)
    lit, done2 = post.apply_conditions(dark, None, night, 1, fake_ext()[0], gray_bg=True, alpha=a)
    assert done == done2 == ["적외선"] and (lit[a == 0] == base[a == 0]).all()
    full = round(255 * (20 / 255) ** post.IR_LIFT)
    assert lit[400, 650, 0] == full > 2 * base[400, 650, 0]
    a[300:500, 700:710], a[300:500, 710:720] = 0.4, 0.75  # 가장자리: 배경이 반 넘게 섞인 곳은 밝히지 않음(밝은 테두리)
    lit = post.apply_conditions(dark, None, night, 1, fake_ext()[0], gray_bg=True, alpha=a)[0]
    assert lit[400, 705, 0] == base[400, 705, 0] == 60
    assert lit[400, 715, 0] == round(255 * (0.5 * 60 / 255 + 0.5 * (60 / 255) ** post.IR_LIFT))
    bright = np.full((H, W, 3), 150, np.uint8)
    for img, combo in ((bright, night | {"time": "점심"}), (dark, night | {"camera": "RGB"})):
        same = post.apply_conditions(img, None, combo, 1, fake_ext()[0])[0]
        assert (post.apply_conditions(img, None, combo, 1, fake_ext()[0], alpha=a)[0] == same).all(), combo
    a[300:500, 700:720] = 0
    # 컬러 밝은 배경 + 적외선 카메라 + 야간 비: 시간 · 적외선으로 어두워진 뒤 밝히고, 날씨는 밝힌 그림에 얹는다
    color = np.full((H, W, 3), 150, np.uint8)
    out, done = post.apply_conditions(color, None, night | {"weather": "비"}, 1, fake_ext()[0], alpha=a)
    dimmed = post.apply_conditions(color, None, night, 1, fake_ext()[0])[0]
    assert done == ["야간", "적외선", "비"] and out[0, 0, 0] == dimmed[0, 0, 0] + 7
    assert out[400, 650, 0] == round(255 * (dimmed[400, 650, 0] / 255) ** post.IR_LIFT) + 7
    # 무채색 배경(실제 적외선 영상)이면 카메라가 RGB여도 밝힌다
    rgb = post.apply_conditions(dark, None, night | {"camera": "RGB"}, 1, fake_ext()[0], gray_bg=True, alpha=a)[0]
    assert rgb[400, 650, 0] == full
    assert 0 < post.IR_LIFT < 1


def test_paste_puts_person_where_planned():
    n = 256
    mask = ellipse(n, (128, 140), (30, 80))
    _, _, info = run.place(mask, np.zeros((17, 3)), post.box_of(mask), 400, np.zeros((H, W, 3), np.uint8), 0.6, 0.8, 0.3)
    bg = texture()
    g = np.full((n, n, 3), 128, np.uint8)
    g[mask] = PERSON
    alpha = cv2.GaussianBlur(mask.astype(np.float32), (5, 5), 0)
    seen = []

    def same(small, a, roi, rng):
        seen.append((small.shape, a.shape, roi.shape))
        return small

    img, a_bg = post.paste(bg, g, alpha, info["place"], same, np.random.default_rng(0))
    box = post.box_of(a_bg > 0.5)
    assert img.shape == bg.shape and img.dtype == np.uint8 and a_bg.dtype == np.float32
    assert max(abs(a - b) for a, b in zip(box, info["box_bg"])) <= 2, (box, info["box_bg"])
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    assert np.abs(img[cy, cx].astype(int) - PERSON).max() <= 3 and (img[:100] == bg[:100]).all()
    x0, y0, x1, y1 = post.around(box, W, H)
    assert seen == [((y1 - y0, x1 - x0, 3), (y1 - y0, x1 - x0, 1), (y1 - y0, x1 - x0, 3))]


def test_layer_then_blend_is_paste():
    """사람 층(조각 13): layer(깎기 · 배경 공간으로) + blend(색 맞춤 · 섞기) = paste. 층 png(BGRA)로 쓰고 읽어도 같은 자리 ·
    같은 가장자리(투명도 > 0.5 상자), 다른 배경에 붙여도 사람 자리만 바뀐다"""
    n = 256
    mask = ellipse(n, (128, 140), (30, 80))
    _, _, info = run.place(mask, np.zeros((17, 3)), post.box_of(mask), 400, np.zeros((H, W, 3), np.uint8), 0.6, 0.8, 0.3)
    g = np.full((n, n, 3), 128, np.uint8)
    g[mask] = PERSON
    alpha = cv2.GaussianBlur(mask.astype(np.float32), (5, 5), 0)

    def same(small, a, roi, rng):
        return small

    bg = texture()
    img, a_bg = post.paste(bg, g, alpha, info["place"], same, np.random.default_rng(0))
    g_bg, a2 = post.layer(g, alpha, info["place"], (W, H))
    assert g_bg.dtype == a2.dtype == np.float32 and g_bg.shape == (H, W, 3) and a2.shape == (H, W)
    assert (a2 == a_bg).all() and (post.blend(bg, g_bg, a2, same, np.random.default_rng(0)) == img).all()
    bgra = post.layer_png(g_bg, a2)
    assert bgra.shape == (H, W, 4) and bgra.dtype == np.uint8 and (bgra[..., :3][bgra[..., 3] == 0] == 0).all()
    ok, buf = cv2.imencode(".png", bgra)
    g3, a3 = post.from_png(cv2.imdecode(buf, cv2.IMREAD_UNCHANGED))
    assert post.box_of(a3 > 0.5) == post.box_of(a_bg > 0.5) and np.abs(a3 - a_bg).max() <= 0.5 / 255 + 1e-6
    other = texture(5, 90)
    out = post.blend(other, g3, a3, same, np.random.default_rng(0))
    x0, y0, x1, y1 = post.box_of(a3 > 0)
    outside = np.ones((H, W), bool)
    outside[y0:y1, x0:x1] = False
    assert (out[outside] == other[outside]).all() and np.abs(out[(y0 + y1) // 2, (x0 + x1) // 2].astype(int) - PERSON).max() <= 3
    assert (post.blend(other, g3, np.zeros_like(a3), same, None) == other).all()  # 빈 층: 그대로


def test_load_src_takes_only_named():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "img_box.py"
        p.write_text("import torch\nfrom ultralytics import YOLO\nK = 3\nJ = torch.zeros(1)\n\n\ndef f(x):\n"
                     "    return cv2.GaussianBlur(np.float32(x), (3, 3), 0) * K\n\n\ndef g():\n    raise SystemExit(9)\n",
                     encoding="utf-8")
        got = post.load_src(p, ("f", "K"))
        assert set(got) == {"f", "K"} and got["K"] == 3 and got["f"](np.ones((5, 5))).shape == (5, 5)
        try:
            post.load_src(p, ("f", "missing"))
        except KeyError:
            pass
        else:
            raise AssertionError("없는 이름")


# gen.py ----------------------------------------------------------------------------------
def test_gen_shape():
    """최상위 import는 표준 라이브러리 · post · render_batch만. torch · diffusers · ultralytics · transformers는 함수 안에서만"""
    tree = ast.parse((HERE / "gen.py").read_text(encoding="utf-8"))
    heavy = {"torch", "diffusers", "ultralytics", "transformers"}
    top = set()
    for s in tree.body:
        if isinstance(s, ast.Import):
            top |= {a.name.split(".")[0] for a in s.names}
        elif isinstance(s, ast.ImportFrom):
            top.add(s.module.split(".")[0])
    assert top <= set(sys.stdlib_module_names) | {"post", "render_batch"}, top
    inner = {a.name.split(".")[0] for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for s in ast.walk(f)
             if isinstance(s, ast.Import) for a in s.names}
    inner |= {s.module.split(".")[0] for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for s in ast.walk(f)
              if isinstance(s, ast.ImportFrom)}
    assert heavy <= inner
    text = (HERE / "gen.py").read_text(encoding="utf-8") + (HERE / "post.py").read_text(encoding="utf-8")
    assert "cast_shadow" not in text and "shadow_map" not in text and "negative_prompt" not in text  # 그림자 · 부정 프롬프트 없음
    assert "torch.no_grad()" in text and ".detach()" in text  # 글 인코더 RAM 누수 막기
    assert gen.TRIES == 4 and gen.STEPS == 9 and gen.GUIDANCE == 0 and gen.CSCALE == 0.6 and gen.SEG_CONF == 0.25
    assert gen.PERSON_TRY == () and gen.DEPTH_SMOOTH == 0  # 12-13 후보 비교 끝(0.6이 옷 · 등쪽 · 밝은 띠 모두 나음, σ6은 차이 없음)
    assert gen.EARLY == (0.9, 3) and (post.ARM_FAR, post.HAND) == (0.05, 0.5)  # 조각 55: 12-21 팔 비교(앞 3단계 0.9 + 팔 말 · 손 자리)


def test_boost():
    """앞 단계 제어 세기(조각 55): 남은 단계 수(left) 동안만 EARLY[0], 그 뒤와 left 0(눈 배경)은 부른 세기 그대로"""
    got = []

    def run(x, conditioning_scale=1.0, tag=None):
        got.append((x, conditioning_scale, tag))
        return x

    left = [3]
    f = gen.boost(run, left)
    assert [f(k, conditioning_scale=0.6, tag="t") for k in range(5)] == list(range(5))
    assert got == [(0, 0.9, "t"), (1, 0.9, "t"), (2, 0.9, "t"), (3, 0.6, "t"), (4, 0.6, "t")] and left == [0]
    got.clear()
    f(9, conditioning_scale=0.8)
    assert got == [(9, 0.8, None)]


def test_ram_and_env():
    G = gen.GiB
    assert gen.ram_problem(10 * G, 200 * G, start=True) is None and gen.ram_problem(10 * G, 119 * G, start=True)
    assert gen.ram_problem(39 * G, 81 * G) is None and gen.ram_problem(41 * G, 200 * G) and gen.ram_problem(1 * G, 79 * G)
    env = gen.cache_env("/d/huggingface/hub/models--a--b/snapshots/h", "/w/tmp")
    assert env["HF_HUB_OFFLINE"] == env["YOLO_OFFLINE"] == "1" and env["HF_HUB_CACHE"] == "/d/huggingface/hub"
    assert {env[k] for k in ("XDG_CACHE_HOME", "TORCH_HOME", "YOLO_CONFIG_DIR", "MPLCONFIGDIR", "TRITON_CACHE_DIR")} == {
        f"/w/tmp/{k.lower()}" for k in ("XDG_CACHE_HOME", "TORCH_HOME", "YOLO_CONFIG_DIR", "MPLCONFIGDIR", "TRITON_CACHE_DIR")}
    assert "HF_HUB_CACHE" not in gen.cache_env("/m/zimage", "/t")


FAKE_SRC = {
    "weather.py": "import numpy as np\nSOFT = False\nSNOW_V = 1\nSEEN = []\n\n\ndef apply(img, kind, rng, box=None):\n"
                  "    SEEN.append((kind, SOFT, SNOW_V))\n    return np.clip(img.astype(int) + 5, 0, 255).astype(np.uint8)\n",
    "m3_ext.py": "import numpy as np\n\n\ndef post_dark(im, prm):\n    return (im * prm['k']).astype(np.uint8)\n",
    "img_box.py": "import torch\n\n\ndef feather(m):\n    return cv2.GaussianBlur(m.astype(np.float32), (5, 5), 0)\n\n\n"
                  "def harmonize(small, a, roi, rng, cmove=1, clo=0, llo=0):\n"
                  "    assert cmove < 0.5 and clo > 0.5 and llo > 0.6  # gen이 색 옮김을 줄여 넘김(옷 색 · 비침)\n"
                  "    return small\n\n\ndef visibility(roi, pmask):\n"
                  "    return 12.5, 7.25\n",
}


class Fake:
    """가짜 생성기(load가 돌려주는 객체와 같은 꼴). modes: 시드 -> none(사람 없음) · off(옆으로 밀림) · two(둘로 갈림) ·
    arm(몸은 맞고 오른손 자리만 빔, 조각 55) · face · noface(자세 모델 코 · 눈 확신도 0.9 · 0.1, 조각 66. 그 밖은 확신도 없음).
    early = 그릴 때 받은 앞 단계 수"""
    env = {"torch": None, "diffusers": None, "transformers": None, "ultralytics": None, "gpu": "fake"}

    def __init__(self, n, modes, kp):
        self.n, self.modes, self.kp, self.prompts, self.seeds, self.plains, self.snowed = n, modes, kp, [], [], [], []
        self.tried, self.early = [], []

    def embed(self, prompt):
        self.prompts.append(prompt)
        return prompt

    def snowify(self, emb, image, control, seed, scale):
        """눈 덮인 배경 흉내: 밝게 + 색이 끼게(무채색 배경이면 gen이 무채색으로 되돌려야 함)"""
        assert emb in self.prompts and image.shape == control.shape == (H, W, 3) and image.dtype == control.dtype == np.uint8
        assert set(np.unique(control)) <= {0, 255} and (control == post.canny(image)).all() and 0 < scale <= 1
        self.snowed.append((emb, seed, scale))
        return np.clip(image.astype(int) // 2 + np.array([90, 100, 110]) + int(scale * 40), 0, 255).astype(np.uint8)

    def draw(self, emb, image, mask, control, seed, scale=None, early=0):
        n = self.n
        assert image.shape == control.shape == (n, n, 3) and mask.shape == (n, n) and mask.dtype == bool
        assert emb in self.prompts and (image == image[0, 0, 0]).all()  # 붙일 자리 평균 밝기의 무채색 바탕
        if scale is not None:  # 비교용 후보(gen.PERSON_TRY): 붙이지 않는다
            self.tried.append((seed, scale, control.copy()))
            return image.copy()
        self.seeds.append(seed)
        self.plains.append(int(image[0, 0, 0]))
        self.early.append(early)
        g = image.copy()
        body = control[..., 0] > 0
        mode = self.modes.get(seed)
        if mode == "none":
            return g
        if mode == "off":
            body = np.roll(body, 20, 1)
        if mode == "two":
            ys = np.nonzero(body)[0]
            body[(ys.min() + ys.max()) // 2 - 4:(ys.min() + ys.max()) // 2 + 4] = False
        if mode == "arm":
            hand = self.kp[10] + post.HAND * (self.kp[10] - self.kp[8])
            body[np.hypot(*(np.indices(body.shape)[::-1] - hand[:, None, None])) < 12] = False
        g[body] = PERSON
        return g

    def seg(self, img):
        m = (np.abs(img.astype(int) - PERSON).max(2) < 8).astype(np.uint8)
        k, lab, st, _ = cv2.connectedComponentsWithStats(m)
        return [([float(x), float(y), float(x + w), float(y + h)], 0.9, lab == i)
                for i, (x, y, w, h, a) in enumerate(st) if i and a >= 5]

    def pose(self, img):
        m = np.abs(img.astype(int) - PERSON).max(2) < 8
        f = {"face": 0.9, "noface": 0.1}.get(self.modes.get(self.seeds[-1]))
        return [(post.box_of(m), self.kp, None if f is None else np.r_[np.full(3, f), np.full(14, 0.9)])] if m.any() else []


def batch(root: Path, n=256, seed=11, posture="lying_side", cls=1, cond=None, scale=None):
    """가짜 3D 묶음 out/: 변형 4개(1 · 4 보통, 2 보통, 3 계획 잘림). place는 run.place로(실제 묶음과 같은 식)"""
    out = root / "batch"
    for k in ("depth", "mask"):
        (out / k).mkdir(parents=True)
    bg = texture()
    png(root / "bg.png", bg)
    rows, kps = [], {}
    shapes = [((128, 140), (30, 80), 160), ((128, 140), (30, 80), 400), ((128, 128), (30, 140), 300), ((128, 140), (30, 80), 260)]
    for i, (c, ax, pxh) in enumerate(shapes, 1):
        name = f"v{i:03d}_h{i * 10}_p20_d40"
        m = ellipse(n, c, ax)
        yy = np.indices((n, n))[0]
        depth = np.where(m, 60000 - yy * 40, 0).astype(np.uint16)
        png(out / "depth" / f"{name}.png", depth)
        png(out / "mask" / f"{name}.png", m.astype(np.uint8) * 255)
        kp = np.zeros((17, 3))
        kp[:, 0], kp[:, 1], kp[:, 2] = c[0] + np.linspace(-15, 15, 17), np.linspace(c[1] - 60, c[1] + 60, 17), 1
        kp[:3, 2] = 0  # 얼굴 점 가림
        _, kp_bg, info = run.place(m, kp, post.box_of(m), pxh, bg, 0.3 + 0.1 * i, 0.8, 0.3)
        kps[name] = kp[:, :2]
        rows.append({"name": name, "head": i * 10, "pitch": 20, "dist": 4, "kp_bg": [p[:2] for p in kp_bg.tolist()],
                     "sc": kp[:, 2].tolist(), "box_bg": info["box_bg"], "placed": info["placed"], "moved": info["moved"],
                     "iou": info["iou"], "place": info["place"]})
    man = {"posture": posture, "seed": seed, "n": n, "values": {}, "background": "bg.png", "bg_size": [W, H], "x": 0.5,
           "y": 0.8, "size": 0.3, "cls": cls, "engine": {}, "model": {}, "env": {}, "warnings": [], "ignored": [],
           "conditions": {"weather": ["맑음", "비"], "time": ["점심", "야간"], "camera": ["RGB"]} if cond is None else cond,
           "variants": rows} | ({} if scale is None else {"scale": scale})
    (out / "manifest.json").write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
    src = Path(SRC) if REAL else root / "src"
    if not REAL:
        src.mkdir()
        for f, text in FAKE_SRC.items():
            (src / f).write_text(text, encoding="utf-8")
    job = {"batch": str(out), "background": str(root / "bg.png"), "prompt": "wearing a red jacket", "model": "/m/z",
           "controlnet": "/m/cn.safetensors", "yolo_seg": "/m/seg.pt", "yolo_pose": "/m/pose.pt", "m3d_src": str(src)}
    (root / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (root / "out").mkdir()
    return SimpleNamespace(job=job, man=man, kps=kps)


def call(root: Path, load) -> tuple:
    """gen.main을 이 프로세스에서: (종료 코드, stdout JSON 줄, stderr)"""
    so, se = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
        try:
            rc = gen.main(["--config", str(root / "job.json"), "--out", str(root / "out")], load=load)
        except SystemExit as e:
            rc = e.code
    return rc, [json.loads(x) for x in so.getvalue().splitlines()], se.getvalue()


def plan_of(b, count: int) -> list:
    """시험이 기대하는 계획(보기 번호 + 조건 6칸)"""
    return post.plan({"view": list(range(len(b.man["variants"]))), **post.picked(b.man["conditions"])}, count, b.man["seed"])


def name_of(b, i: int, p: dict) -> str:
    return f"n{i:04d}_{b.man['variants'][p['view']]['name']}"


def test_gen_end_to_end_with_fake_generator():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)
        S = b.man["seed"]
        plan = plan_of(b, 4)  # 4장(count 없음 = 보기 수)에 보기 4개가 한 번씩(값마다 장 수 차 1 안)
        assert sorted(p["view"] for p in plan) == [0, 1, 2, 3]
        cut = next(i for i, p in enumerate(plan, 1) if p["view"] == 2)  # 계획 잘림 보기
        a, c, d = [i for i in range(1, 5) if i != cut]  # 그리는 장: 첫 시도 사람 없음 · 4번 틀 어긋남 · 첫 시도 2명
        modes = {S + 1000 * a: "none", S + 1000 * a + 1: "arm", S + 1000 * d: "two", **{S + 1000 * c + k: "off" for k in range(4)}}
        kp = b.kps[b.man["variants"][plan[a - 1]["view"]]["name"]]
        made = []

        def load(job, n):
            assert job == b.job and n == 256
            made.append(Fake(n, modes, kp))
            return made[0]

        real = post.raised
        post.raised = lambda kp, vis: [10]  # 모든 보기가 오른팔을 든 몸(가짜 묶음 관절은 팔을 내린 몸)
        try:
            rc, lines, err = call(root, load)
        finally:
            post.raised = real
        assert rc == 0, err
        fake, out = made[0], root / "out"
        R = lines[-1]["result"]
        assert set(R) == {"count", "made", "prompts", "prompt_frame", "settings", "timing", "env", "items"}
        arm = post.ARMS[1]
        assert (R["count"], R["made"]) == (4, 2) and R["env"] == Fake.env
        names = [name_of(b, i, p) for i, p in enumerate(plan, 1)]
        assert R["prompts"] == dict.fromkeys(names, f"{post.POSE['lying_side']} {arm}")  # 사람 칸 무관: 자세 말 + 든 팔 말
        assert R["prompt_frame"] == post.frame("wearing a red jacket")
        assert fake.prompts == [post.prompt("lying_side", "wearing a red jacket", None, 0, arm)]  # 같은 말은 임베딩 한 번
        assert set(fake.early) == {gen.EARLY[1]}  # 든 팔이 있는 장은 앞 단계 세기
        assert R["settings"] == {"steps": 9, "guidance": 0, "cscale": 0.6, "cscale_early": [0.9, 3], "depth_smooth": gen.DEPTH_SMOOTH,
                                 "grow": 7, "n": 256, "tries": 4, "seg_conf": 0.25,
                                 "drop": {"person_conf": 0.25, "pick_iou": 0.3, "min_px": 80, "blob": 0.6, "fit_iou": 0.6,
                                          "fit_area": 1.5, "arm_far": 0.05, "arm_hand": 0.5, "face_conf": 0.5},
                                 "post": json.loads(json.dumps({"time": post.TIME, "cloud": post.CLOUD, "ir": post.IR,
                                                                "weather": post.WEATHER, "bright": 110, "snow_v": 2,
                                                                "dark_to": post.DARK_TO, "ir_floor": post.IR_FLOOR, "ir_lift": post.IR_LIFT,
                                                                "gain": post.GAIN, "bright_gain": post.BRIGHT_GAIN,
                                                                "harmonize": post.HARM, "snow_look": post.SNOW_LOOK,
                                                                "snow_cscale": gen.SNOW_CSCALE,
                                                                "snow_prompt": None})),
                                 "person": json.loads(json.dumps({"who": post.WHO, "clothes": post.CLOTHES, "height": post.HEIGHT,
                                                                  "scale": 1}))}  # 옛 묶음(scale 없음) = 1
        assert set(R["timing"]) == {"load_s", "per_s", "total_s", "embed_s"} and R["timing"]["embed_s"] >= 0
        assert json.loads((out / "result.json").read_text(encoding="utf-8")) == R
        it = R["items"]
        assert all(set(x) == ITEM for x in it) and [x["i"] for x in it] == [1, 2, 3, 4] and [x["name"] for x in it] == names
        assert [x["conditions"] for x in it] == [{k: p[k] for k in SIX} for p in plan]
        assert all(list(x["conditions"]) == list(SIX) for x in it)
        x_a, x_c, x_cut, x_d = (it[i - 1] for i in (a, c, cut, d))
        assert [x["drop"] for x in (x_a, x_c, x_cut, x_d)] == [None, "틀 어긋남", "계획 잘림", None]
        assert x_a["attempts"] == [{"seed": S + 1000 * a, "drop": "사람 없음"}, {"seed": S + 1000 * a + 1, "drop": "팔 어긋남"},
                                   {"seed": S + 1000 * a + 2, "drop": None}]  # 팔 어긋남은 시드만 바꿔 다시(조각 55)
        assert x_c["attempts"] == [{"seed": S + 1000 * c + k, "drop": "틀 어긋남"} for k in range(4)]
        assert x_cut["attempts"] == [] and x_d["attempts"] == [{"seed": S + 1000 * d, "drop": "2명 이상"},
                                                               {"seed": S + 1000 * d + 1, "drop": None}]
        want = {a: [S + 1000 * a + k for k in range(3)], c: [S + 1000 * c + k for k in range(4)], d: [S + 1000 * d, S + 1000 * d + 1]}
        assert fake.seeds == [s for i in sorted(want) for s in want[i]]  # 계획 잘림은 그리지 않음
        applied = {("맑음", "점심"): [], ("맑음", "야간"): ["야간"], ("비", "점심"): ["렌즈빗방울"], ("비", "야간"): ["야간", "비"]}
        for x in (x_a, x_d):  # 비: 밝은 장면(점심)이면 렌즈빗방울, 어두우면(야간 뒤) 빗줄기
            assert x["applied"] == applied[(x["conditions"]["weather"], x["conditions"]["time"])], x
        for x in (x_c, x_cut):
            assert x["img"] is x["label"] is x["layer"] is x["box"] is x["score"] is None and x["applied"] == []
        it = [x_a, x_c, x_cut, x_d]  # 아래는 옛 차례(통과 0 · 3, 탈락 1 · 2)로 본다
        assert sorted(p.name for p in (out / "layer").iterdir()) == sorted(f"{x['name']}.png" for x in (it[0], it[3]))
        bg = cv2.imdecode(np.frombuffer((root / "bg.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        for x in (it[0], it[3]):  # 층: 배경 크기 BGRA, 붙인 자리 · 가장자리 그대로(상자 = 라벨 상자), 조건 후처리 전 사람 색
            assert x["layer"] == f"layer/{x['name']}.png"
            bgra = cv2.imdecode(np.frombuffer((out / x["layer"]).read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
            assert bgra.shape == (H, W, 4) and bgra.dtype == np.uint8
            g_bg, a_bg = post.from_png(bgra)
            assert post.box_of(a_bg > 0.5) == x["box"]
            bx = x["box"]
            assert np.abs(g_bg[(bx[1] + bx[3]) // 2, (bx[0] + bx[2]) // 2] - PERSON).max() <= 2
            if not x["applied"]:  # 후처리가 없으면 층을 배경에 다시 붙인 것 = 최종 그림(가짜 색 맞춤은 그대로 돌려줌)
                img = cv2.imdecode(np.frombuffer((out / x["img"]).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
                again = post.blend(bg, g_bg, a_bg, lambda s, a, r, rng: s, None)
                assert np.abs(again.astype(int) - img).mean() < 2
        assert sorted(p.name for p in (out / "gen").iterdir() if "_try_" not in p.name) == sorted(  # 후보는 test_gen_person_try
            [f"{it[0]['name']}_a{k}.jpg" for k in range(3)] + [f"{it[3]['name']}_a0.jpg", f"{it[3]['name']}_a1.jpg"]
            + [f"{it[1]['name']}_a{k}.jpg" for k in range(4)])
        assert sorted(p.name for p in (out / "img").iterdir()) == sorted(f"{x['name']}.jpg" for x in (it[0], it[3]))
        for x in (it[0], it[3]):
            assert (x["img"], x["label"]) == (f"img/{x['name']}.jpg", f"label/{x['name']}.txt") and x["cls"] == 1
            assert x["plan_box"] == b.man["variants"][plan[x["i"] - 1]["view"]]["box_bg"]  # 키 비율 1(무관): 줄이지 않음
            text = (out / x["label"]).read_text(encoding="ascii")
            assert gen.rb.check_box(text) and text == gen.rb.box_text(x["box"], W, H, cls=1)
            assert post.iou(x["box"], x["plan_box"]) > 0.8, (x["box"], x["plan_box"])
            img = cv2.imdecode(np.frombuffer((out / x["img"]).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            assert img.shape == (H, W, 3)
            s = x["score"]
            assert set(s) == {"box_iou", "mask_iou", "area_ratio", "conf", "oks", "vis_diff", "vis_tex"}
            assert s["mask_iou"] > 0.8 and s["box_iou"] > 0.8 and s["conf"] == 0.9 and s["oks"] == 1.0
        msgs = [x["msg"] for x in lines[:-1]]
        assert msgs[0] == "모델 올리는 중" and f"{a}/4 · {x_a['name']} · 시도 3" in msgs and f"{c}/4 · {x_c['name']} · 시도 4" in msgs
        assert f"{cut}/4 · {x_cut['name']} · 계획 잘림" in msgs and f"{d}/4 · {x_d['name']} · 통과" in msgs
        assert all(0 <= x["progress"] <= 1 for x in lines[:-1]) and lines[-2]["progress"] == 1
        assert len(json.dumps(lines[-1])) < 64 << 10 and json.dumps(str(root))[1:-1] not in json.dumps(R)  # 결과에 경로 없음


def test_gen_class_zero_and_infrared_prompts():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root, posture="stand", cls=0, cond={"camera": ["RGB", "적외선"]})
        made = []

        def load(job, n):
            made.append(Fake(n, {}, None))
            return made[0]

        rc, lines, err = call(root, load)
        assert rc == 0, err
        R = lines[-1]["result"]
        assert list(R["prompts"]) == [x["name"] for x in R["items"]] and set(R["prompts"].values()) == {post.POSE["stand"]}
        assert made[0].prompts == [post.prompt("stand", "wearing a red jacket")]  # 카메라와 상관없이 같은 말(적외선은 후처리)
        cams = [p["camera"] for p in plan_of(b, 4)]
        assert [x["conditions"]["camera"] for x in R["items"]] == cams and sorted(cams) == ["RGB", "RGB", "적외선", "적외선"]
        assert R["made"] == 3
        for x in R["items"]:
            if x["drop"] is None:
                assert x["applied"] == (["적외선"] if x["conditions"]["camera"] == "적외선" else []) and x["score"]["oks"] is None
        for x in R["items"]:
            if x["label"]:
                assert (root / "out" / x["label"]).read_text(encoding="ascii").startswith("0 ")


PEOPLE = {"weather": ["맑음", "비"], "time": ["점심", "야간"], "camera": ["RGB", "적외선"], "clothes": ["밝은", "어두운"],
          "gender": ["남", "여"]}


def run_job(root: Path, b, modes=None, **job) -> tuple:
    """job.json 칸을 바꿔 돌린다 -> (종료 코드, 줄, stderr, 가짜 생성기)"""
    b.job.update(job)
    (root / "job.json").write_text(json.dumps(b.job, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(root / "out", ignore_errors=True)
    (root / "out").mkdir()
    made = []
    rc, lines, err = call(root, lambda j, n: made.append(Fake(n, modes or {}, None)) or made[0])
    return rc, lines, err, made[0] if made else None



def test_gen_sample_heads():
    """조각 62: job samples(고른 몸 방향 글자 1 ~ 2개) -> 계획 1 · 2번이 그 방향의 보기(작업마다 같은 계획). 틀린 꼴은 입력 오류"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)
        rc, lines, err, _ = run_job(root, b, count=6, start=0, stop=2, samples=["40", "20"])
        assert rc == 0, err
        it = lines[-1]["result"]["items"]
        assert [x["head"] for x in it] == [40, 20]
        want = post.plan({"view": [0, 1, 2, 3], **post.picked(b.man["conditions"])}, 6, b.man["seed"], first=[[3], [1]])
        assert [x["name"] for x in it] == [name_of(b, i, p) for i, p in enumerate(want[:2], 1)]
        rc, lines, err, _ = run_job(root, b, count=6, start=2, stop=6, samples=["40", "20"])
        assert rc == 0 and [x["name"] for x in lines[-1]["result"]["items"]] == [name_of(b, i, p) for i, p in enumerate(want[2:], 3)]
        for bad in (["40", "20", "10"], [], "40", [40], ["400"], ["40", "40"]):
            rc, _, err, _ = run_job(root, b, count=6, start=0, stop=2, samples=bad)
            assert rc == 2 and "samples" in err, bad


def test_gen_slices_the_plan():
    """start · stop: 계획 [start, stop)만 그린다(작업마다 같은 계획). 장 이름 n<번호 4자리>_<보기>, 이름 겹침 없음, 말마다 임베딩 1번,
    조건 5칸, 사람 말 · 옷 말(같은 사람은 같은 말, person_seed) · 줄인 상자(발밑 고정, 성별 × 묶음 키 비율 scale),
    조합 수(보기 4 × 2 × 2 × 2 × 2 × 2 = 128) > 보기 수여도 통과"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root, cond=PEOPLE, scale=0.7)
        plan, seen = plan_of(b, 10), {}
        for start, stop in ((0, 2), (2, 10)):
            rc, lines, err, fake = run_job(root, b, count=10, start=start, stop=stop)
            assert rc == 0, err
            R = lines[-1]["result"]
            it = R["items"]
            assert R["count"] == stop - start and [x["i"] for x in it] == list(range(start + 1, stop + 1))
            for x in it:
                p = plan[x["i"] - 1]
                v = b.man["variants"][p["view"]]
                assert x["name"] == name_of(b, x["i"], p) and x["conditions"] == {k: p[k] for k in SIX}
                assert R["prompts"][x["name"]] == post.words("lying_side", p, post.person_seed(b.man["seed"], p))
                assert x["plan_box"] == post.shrink(v, post.height(p) * 0.7)["box_bg"]
                if x["drop"] is None:
                    assert post.iou(x["box"], x["plan_box"]) > 0.8 and x["score"]["oks"] is None  # 가짜 자세 모델 kp 없음
                    assert abs(x["box"][3] - v["box_bg"][3]) <= 2  # 발밑 그대로
                seen[x["name"]] = x
            texts = [post.prompt("lying_side", "wearing a red jacket", p, post.person_seed(b.man["seed"], p))
                     for i, p in enumerate(plan[start:stop], start + 1) if p["view"] != 2]  # 계획 잘림은 말을 쓰지 않음
            assert fake.prompts == list(dict.fromkeys(texts)) and set(R["prompts"]) == {x["name"] for x in it}
            msgs = [x["msg"] for x in lines[:-1]]
            total = stop if start == 0 else 10  # 샘플 작업은 그 장 수
            assert msgs[0] == "모델 올리는 중" and all(f"/{total} · " in m for m in msgs[1:])
            j_last = lines[-2]
            assert j_last["progress"] == 1 and j_last["msg"].startswith(f"{stop}/{total} · ")
            assert R["settings"]["person"]["height"] == json.loads(json.dumps(post.HEIGHT))
            assert type(R["timing"]["embed_s"]) is float
        assert len(seen) == 10  # 두 작업 이름 겹침 없음
        for x in seen.values():
            v = b.man["variants"][plan[x["i"] - 1]["view"]]["box_bg"]
            assert x["plan_box"][3] - x["plan_box"][1] < 0.75 * (v[3] - v[1])  # 키 비율 0.7 × 성별
        b.man.pop("scale")
        (root / "batch" / "manifest.json").write_text(json.dumps(b.man, ensure_ascii=False), encoding="utf-8")
        rc, lines, err, fake = run_job(root, b, count=None, start=None, stop=None)  # count 없음(옛 job.json) = 보기 수
        assert rc == 0, err
        assert [x["name"] for x in lines[-1]["result"]["items"]] == [name_of(b, i, p) for i, p in enumerate(plan_of(b, 4), 1)]
        for bad in (0.3, 1.5, "0.7", True):  # 키 비율은 0.5 ~ 1 수(등록표 body_batch scale과 같은 범위)
            (root / "batch" / "manifest.json").write_text(json.dumps(b.man | {"scale": bad}, ensure_ascii=False), encoding="utf-8")
            rc, lines, err, _ = run_job(root, b, count=None, start=None, stop=None)
            assert rc == 2 and "scale" in err, (bad, err)


def test_gen_result_line_fits_worst_24():
    """24장 최악(사용자 글 한글 2000자 · 시도 4번 · 조건 6칸)에도 결과 줄 < 64KiB(jobs.RESULT_MAX, ensure_ascii 기준)"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root, cond=PEOPLE | {"weather": ["구름", "비"], "time": ["새벽", "해질녘"], "camera": ["RGB", "적외선"]})
        S = b.man["seed"]
        modes = {S + 1000 * i + k: "off" for i in range(1, 25) for k in range(3)}  # 3번 탈락 뒤 통과
        rc, lines, err, fake = run_job(root, b, modes, prompt="가" * 2000, count=240, start=0, stop=24)
        assert rc == 0, err
        R = lines[-1]["result"]
        drawn = [x for x in R["items"] if x["drop"] != "계획 잘림"]
        assert len(R["items"]) == 24 and drawn and all(len(x["attempts"]) == 4 and x["drop"] is None for x in drawn)
        size = len(json.dumps(R, allow_nan=False))
        print(f"24장 최악 결과 줄 {size}바이트")
        assert size < 64 << 10, size


def test_gen_snow_cover_and_gray_background():
    """눈: 작업마다 한 번 배경을 눈 덮인 배경으로(윤곽선 조건으로 전체 다시 그리기) 바꿔 그 위에 붙이고, 세 모습(밝은 안개 ·
    쌓인 눈만 · 내리는 눈)을 차례로 나눈다. 무채색(적외선) 배경이면 시간 후처리를 건너뛰고 눈 배경도 무채색"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root, cond={"weather": ["눈"], "camera": ["RGB"]})
        made = []
        rc, lines, err = call(root, lambda job, n: made.append(Fake(n, {}, None)) or made[0])
        assert rc == 0, err
        fake, R = made[0], lines[-1]["result"]
        snow_prompt = R["settings"]["post"]["snow_prompt"]
        assert fake.snowed == [(snow_prompt, b.man["seed"], s) for s in (gen.SNOW_CSCALE, *gen.SNOW_TRY)] and "snow" in snow_prompt
        assert fake.prompts.count(snow_prompt) == 1
        assert {p.name for p in (root / "out").glob("snow_try_*.jpg")} == {f"snow_try_{s}.jpg" for s in gen.SNOW_TRY}

        def lit(s):  # 가짜 눈 배경의 평균(세기마다 다름): 원래 배경 150
            return 150 // 2 + 100 + int(s * 40)

        for s in gen.SNOW_TRY:
            tried = cv2.imdecode(np.frombuffer((root / "out" / f"snow_try_{s}.jpg").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            assert abs(tried.mean() - lit(s)) < 3, s
        snowy = cv2.imdecode(np.frombuffer((root / "out" / "snow.jpg").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        assert snowy.shape == (H, W, 3) and abs(snowy.mean() - lit(gen.SNOW_CSCALE)) < 3 and not post.gray(snowy)
        assert min(fake.plains) > 160  # 생성 바탕도 눈 덮인 배경에서
        made_items = [x for x in R["items"] if x["drop"] is None]
        assert made_items and all(x["applied"][0] == "눈덮임" for x in made_items)
        looks = [x["applied"][1] if len(x["applied"]) > 1 else "덮임" for x in R["items"] if x["drop"] is None]
        want = [post.SNOW_LOOK[k % 3] for k, x in enumerate(R["items"]) if x["drop"] is None]
        assert looks == want, (looks, want)  # 눈 장 차례대로 세 모습
        img = cv2.imdecode(np.frombuffer((root / "out" / made_items[0]["img"]).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        assert img.mean() > 170  # 원래 배경(150)이 아니라 눈 배경 위

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root, cond={"time": ["야간"], "camera": ["RGB"]})
        png(root / "bg.png", np.repeat(cv2.cvtColor(texture(2, 90), cv2.COLOR_BGR2GRAY)[..., None], 3, 2))
        made = []
        rc, lines, err = call(root, lambda job, n: made.append(Fake(n, {}, None)) or made[0])
        assert rc == 0, err
        R = lines[-1]["result"]
        assert set(R["prompts"].values()) == {post.POSE[b.man["posture"]]} and made[0].prompts == [
            post.prompt(b.man["posture"], "wearing a red jacket")]
        assert R["settings"]["post"]["snow_prompt"] is None and not (root / "out" / "snow.jpg").exists() and not made[0].snowed
        assert all(x["applied"] == ["적외선"] for x in R["items"] if x["drop"] is None)

    with tempfile.TemporaryDirectory() as tmp:  # 무채색 배경 + 눈: 적외선 눈 말, 눈 배경 · 후보도 무채색
        root = Path(tmp)
        batch(root, cond={"weather": ["눈"], "camera": ["RGB"]})
        png(root / "bg.png", np.repeat(cv2.cvtColor(texture(2, 90), cv2.COLOR_BGR2GRAY)[..., None], 3, 2))
        made = []
        rc, lines, err = call(root, lambda job, n: made.append(Fake(n, {}, None)) or made[0])
        assert rc == 0, err
        assert lines[-1]["result"]["settings"]["post"]["snow_prompt"] == post.SNOW_PROMPT[True]
        assert len(list((root / "out").glob("snow_try_*.jpg"))) == len(gen.SNOW_TRY)
        for f in ["snow.jpg", *(p.name for p in (root / "out").glob("snow_try_*.jpg"))]:
            assert post.gray(cv2.imdecode(np.frombuffer((root / "out" / f).read_bytes(), np.uint8), cv2.IMREAD_COLOR)), f


def test_gen_person_try():
    """비교용 사람 후보(gen.PERSON_TRY = ((제어 세기, 깊이 다듬기 σ), ...)): 변형마다 첫 시도 시드로 더 그려 gen/<이름>_try_<세기>_<σ>.jpg에
    둔다. 붙이기 · 결과는 후보가 없을 때와 같다"""
    assert all(0 < s <= 1 and m >= 0 for s, m in gen.PERSON_TRY)
    runs = {}
    for tries in ((), ((0.6, 0), (0.8, 6))):
        with tempfile.TemporaryDirectory() as tmp:
            root, old = Path(tmp), gen.PERSON_TRY
            b, made = batch(root), []
            gen.PERSON_TRY = tries
            try:
                rc, lines, err = call(root, lambda job, n: made.append(Fake(n, {}, None)) or made[0])
            finally:
                gen.PERSON_TRY = old
            assert rc == 0, err
            R, fake = lines[-1]["result"], made[0]
            runs[tries] = ([(x["drop"], x["attempts"], x["box"]) for x in R["items"]], fake.seeds)
            assert fake.early and set(fake.early) == {0}  # 팔 내린 몸(가짜 묶음)은 앞 단계 세기 없이(조각 55: 서기 옷)
            drawn = [x for x in R["items"] if x["drop"] != "계획 잘림"]
            assert drawn and len(fake.tried) == len(drawn) * len(tries)
            names = {p.name for p in (root / "out" / "gen").glob("*_try_*.jpg")}
            assert names == {f"{x['name']}_try_{s}_{m}.jpg" for x in drawn for s, m in tries}
            for k, (seed, s, ctrl) in enumerate(fake.tried):
                x = drawn[k // len(tries)]
                d = cv2.imdecode(np.frombuffer((Path(b.job["batch"]) / "depth" / f"{x['name'].split('_', 1)[1]}.png").read_bytes(), np.uint8),
                                 cv2.IMREAD_UNCHANGED)
                assert seed == x["attempts"][0]["seed"] and s == tries[k % len(tries)][0]
                assert (ctrl == post.ctrl_depth(d, tries[k % len(tries)][1])).all()
    assert runs[()] == runs[((0.6, 0), (0.8, 6))]


def test_gen_input_errors_exit_2_before_loading():
    def boom(job, n):
        raise AssertionError("입력 오류인데 모델을 올림")

    cases = {
        "n": lambda b, root: b.man.update(n=250),
        "bg_size": lambda b, root: png(root / "bg.png", np.zeros((480, 640, 3), np.uint8)),
        "bg_name": lambda b, root: b.job.update(background=str(root / "other.png")) or shutil.copy(root / "bg.png", root / "other.png"),
        "manifest_bg": lambda b, root: b.man.update(background=None),
        "mask": lambda b, root: (root / "batch" / "mask" / f"{b.man['variants'][1]['name']}.png").unlink(),
        "cond": lambda b, root: b.man.update(conditions={"weather": ["황사"]}),
        "cond_person": lambda b, root: b.man.update(conditions={"gender": ["남자"]}),
        "count_bool": lambda b, root: b.job.update(count=True),
        "count_0": lambda b, root: b.job.update(count=0),
        "count_241": lambda b, root: b.job.update(count=241),
        "start_ge_stop": lambda b, root: b.job.update(count=10, start=5, stop=5),
        "stop_gt_count": lambda b, root: b.job.update(count=10, start=0, stop=11),
        "chunk_25": lambda b, root: b.job.update(count=30, start=0, stop=25),
        "start_float": lambda b, root: b.job.update(count=10, start=1.0, stop=3),
        "prompt": lambda b, root: b.job.update(prompt="x" * 2001),
        "name": lambda b, root: b.man["variants"][0].update(name="../x"),
        "posture": lambda b, root: b.man.update(posture="fly"),
        "cls": lambda b, root: b.man.update(cls=2),
        "cls_bool": lambda b, root: b.man.update(cls=True),
        "head": lambda b, root: b.man["variants"][2].pop("head"),
        "place": lambda b, root: b.man["variants"][0].update(place={"k": 0, "t": [0, 0]}),
        "src": lambda b, root: b.job.update(m3d_src=str(root)),
        "key": lambda b, root: b.job.pop("yolo_pose"),
    }
    for name, edit in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            b = batch(root)
            edit(b, root)
            (root / "batch" / "manifest.json").write_text(json.dumps(b.man, ensure_ascii=False), encoding="utf-8")
            (root / "job.json").write_text(json.dumps(b.job), encoding="utf-8")
            rc, lines, err = call(root, boom)
            assert rc == 2 and err.strip(), (name, rc, err)
            assert ("count · start · stop" in err) is name.startswith(("count", "start", "stop", "chunk")), (name, err)
            assert str(root) not in err, (name, err)  # 문구에 경로를 넣지 않는다
    with tempfile.TemporaryDirectory() as tmp:  # 상자 파일 검사가 틀리면 종료 1, 라벨을 내지 않음
        root = Path(tmp)
        batch(root)
        real, gen.rb.check_box = gen.rb.check_box, lambda text: False
        try:
            rc, lines, err = call(root, lambda job, n: Fake(n, {}, None))
        finally:
            gen.rb.check_box = real
        assert rc == 1 and "상자" in err and not any((root / "out" / "label").iterdir())


def test_gen_cli():
    """조각 5 명령 그대로(하위 프로세스): 입력 오류 종료 2 · 줄은 JSON. torch가 없는 파이썬에서만 모델 갈래까지(종료 1, GPU를 잡지 않게)"""
    import importlib.util
    import subprocess

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)
        (root / "tmp").mkdir()
        cmd = [sys.executable, "-B", str(HERE / "gen.py"), "--config", str(root / "job.json"), "--out", str(root / "out")]
        env = dict(os.environ, TMPDIR=str(root / "tmp"), PYTHONUNBUFFERED="1")
        if importlib.util.find_spec("torch") is None:
            p = subprocess.run(cmd, capture_output=True, timeout=120, env=env, cwd=root / "out")
            lines = p.stdout.decode("utf-8").splitlines()
            assert p.returncode == 1 and b"torch" in p.stderr and json.loads(lines[0]) == {"progress": 0, "msg": "모델 올리는 중"}
            assert (root / "tmp" / "torch_home").is_dir()  # 캐시 자리는 TMPDIR 아래(bwrap에서 /는 읽기 전용)
        b.man["n"] = 1000
        (root / "batch" / "manifest.json").write_text(json.dumps(b.man, ensure_ascii=False), encoding="utf-8")
        p = subprocess.run(cmd, capture_output=True, timeout=120, env=env, cwd=root / "out")
        assert p.returncode == 2 and p.stdout == b"" and "16의 배수" in p.stderr.decode("utf-8")


# 실제 외부 코드(AGENT_DASH_M3D_SRC) ------------------------------------------------------
def test_real_src():
    if not REAL:
        print("건너뜀: AGENT_DASH_M3D_SRC 없음")
        return
    weather, m3x = (gen.load_mod(Path(SRC) / f) for f in ("weather.py", "m3_ext.py"))
    ext = {"post_dark": m3x.post_dark, "weather": weather}
    img = texture(1)
    out, done = post.apply_conditions(img, [600, 300, 660, 460], {"weather": "비", "time": "점심", "camera": "RGB"}, 4, ext)
    assert done == ["렌즈빗방울"] and out.shape == img.shape and out.dtype == np.uint8 and weather.SOFT is True
    out, done = post.apply_conditions(img, [600, 300, 660, 460], {"weather": "눈", "time": "야간", "camera": "적외선"}, 4, ext)
    assert done == ["야간", "적외선", "합성눈"] and out.mean() < img.mean() and (out[..., 0] == out[..., 2]).all()
    out, done = post.apply_conditions(img, None, {"weather": "구름", "time": "저녁", "camera": "RGB"}, 4, ext)
    assert done == ["저녁", "구름"] and out.shape == img.shape and out.dtype == np.uint8
    ib = post.load_src(Path(SRC) / "img_box.py", gen.IMG_BOX)
    m = np.zeros((120, 80), np.uint8)
    m[20:100, 25:55] = 1
    a = ib["feather"](m)
    assert a.dtype == np.float32 and a[60, 40] > 0.99 and a[5, 5] == 0
    roi = img[200:320, 500:580].astype(np.float32)
    small = np.full((120, 80, 3), (30, 40, 200), np.float32)
    got = ib["harmonize"](small, a[..., None], roi, np.random.default_rng(0))
    assert got.shape == small.shape and abs(got[60, 40].mean() - roi.mean()) < abs(small[60, 40].mean() - roi.mean())
    diff, tex = ib["visibility"](img[200:320, 500:580], a > 0.5)
    assert diff is not None and tex is not None


def test_real_blender_batch_to_gen():
    """실제 Blender 묶음(batch.py) 결과를 gen이 그대로 읽는가: place · kp_bg · sc · box_bg · cls(누움 1) · 배경 이름 · 조건.
    AGENT_DASH_BLENDER · AGENT_DASH_HBM(Blender 실행 파일 · 인체 모델)이 있을 때만, 생성기는 가짜"""
    exe, blend = os.environ.get("AGENT_DASH_BLENDER", ""), os.environ.get("AGENT_DASH_HBM", "")
    if not (exe and blend and Path(exe).is_file() and Path(blend).is_file()):
        print("건너뜀: AGENT_DASH_BLENDER · AGENT_DASH_HBM 없음")
        return
    import subprocess

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        b = batch(root)  # 배경 · 외부 코드 폴더 · job.json 꼴만 빌려 쓴다
        grid = {"heads": ["0", "90"], "pitch_from": 30, "pitch_step": 1, "pitch_n": 1,  # 몸 방향 목록
                "dist_from": 4, "dist_step": 1, "dist_n": 1}
        cfg = {"posture": "lying_side", "seed": 3, "n": 512, "background": str(root / "bg.png"), "x": 0.5, "y": 0.8,
               "size": 0.3, **grid, "weather": ["비"], "time": ["야간"], "camera": ["적외선"]}
        (root / "real.json").write_text(json.dumps(cfg), encoding="utf-8")
        shutil.rmtree(root / "batch")
        (root / "batch").mkdir()
        p = subprocess.run([sys.executable, "-B", str(BLENDER / "batch.py"), "--config", str(root / "real.json"), "--out",
                            str(root / "batch"), "--blender", exe, "--blend", blend, "--threads", "4"],
                           capture_output=True, timeout=600)
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]
        man = json.loads((root / "batch" / "manifest.json").read_text(encoding="utf-8"))
        assert man["cls"] == 1 and all(set(v["place"]) == {"k", "t"} for v in man["variants"])
        assert all((root / "batch" / "box" / f"{v['name']}.txt").read_text(encoding="ascii").startswith("1 ") for v in man["variants"])
        made = []
        rc, lines, err = call(root, lambda job, n: made.append(Fake(n, {}, None)) or made[0])
        assert rc == 0, err
        R = lines[-1]["result"]
        assert R["count"] == 2 and R["settings"]["n"] == 512 and len(R["prompts"]) == 2
        for x in R["items"]:
            assert x["drop"] is None and x["cls"] == 1 and x["applied"] == ["야간", "적외선", "비"], x
            assert post.iou(x["box"], x["plan_box"]) > 0.8 and x["score"]["mask_iou"] > 0.8, x
            assert (root / "out" / x["label"]).read_text(encoding="ascii").startswith("1 ")


def test_no_carriage_returns():
    for p in HERE.iterdir():
        if p.suffix in (".py", ".md"):
            assert b"\r" not in p.read_bytes(), p.name


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
