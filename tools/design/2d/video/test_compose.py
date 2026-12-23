"""조각 13 영상 합성 도구 자체 시험(numpy · cv2 파이썬, torch 없음). 실행: python test_compose.py (종료 0 = 통과)

- 늘: 구간 경계 · 배경 프레임 고르기(영상 fps가 달라도 · 짧으면 마지막 프레임) · 코덱 대체 · 끝까지(작은 합성 영상, 가짜 외부 코드 폴더) ·
  상자 = 층 상자 · 조건 적용(비 무늬는 프레임마다 다름) · 입력 오류 종료 2
- 환경변수 AGENT_DASH_M3D_SRC(이 저장소에 없는 별도 후처리 코드 폴더)가 있으면: 실제 weather · m3_ext · img_box로 끝까지, 없으면 건너뜀
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import cv2
import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compose  # noqa: E402
from compose import gen, post, rb  # noqa: E402

SRC = os.environ.get("AGENT_DASH_M3D_SRC", "")
REAL = bool(SRC) and all((Path(SRC) / f).is_file() for f in gen.SRC_FILES)
W, H = gen.W, gen.H
PERSON = np.array([40, 50, 170])
FAKE_SRC = {  # 비 · 눈은 rng 무늬를 더함(프레임마다 시드가 다르면 프레임이 다름), 시간은 어둡게, 색 맞춤은 그대로
    "weather.py": "import numpy as np\nSOFT = False\nSNOW_V = 1\n\n\ndef apply(img, kind, rng, box=None):\n"
                  "    return np.clip(img.astype(int) + rng.integers(0, 40, img.shape[:2])[..., None], 0, 255).astype(np.uint8)\n",
    "m3_ext.py": "import numpy as np\n\n\ndef post_dark(im, prm):\n    return (im * prm['k']).astype(np.uint8)\n",
    "img_box.py": "import torch\n\n\ndef feather(m):\n    return m\n\n\n"
                  "def harmonize(small, a, roi, rng, cmove=1, clo=0, llo=0):\n"
                  "    assert cmove < 0.5 and clo > 0.5 and llo > 0.6  # 2D 생성과 같은 인자(post.HARM)\n"
                  "    return small\n\n\ndef visibility(roi, pmask):\n    return 0, 0\n",
}


def write(path: Path, img) -> None:
    path.write_bytes(cv2.imencode(path.suffix, img)[1].tobytes())


def layer(root: Path, name: str, center, axes) -> list:
    """층 png(배경 크기 BGRA): 타원 사람(PERSON 색, 가장자리 흐림). -> 투명도 > 0.5 상자"""
    a = np.zeros((H, W), np.float32)
    cv2.ellipse(a, center, axes, 0, 0, 360, 1, -1)
    a = cv2.GaussianBlur(a, (7, 7), 0)
    g = np.zeros((H, W, 3), np.float32)
    g[:] = PERSON
    (root / "layer").mkdir(exist_ok=True)
    write(root / "layer" / f"{name}.png", post.layer_png(g, a))
    return post.box_of(post.from_png(cv2.imread(str(root / "layer" / f"{name}.png"), cv2.IMREAD_UNCHANGED))[1] > 0.5)


def bg_video(path: Path, n: int, fps: float, size=(640, 360)) -> None:
    """프레임 k = 평평한 색 (8k, 8k + 10, 8k + 20)(평균 8k + 10, 무채색이 아님: 무채색이면 적외선 배경으로 봄). mp4v: 어느 cv2에서나 됨"""
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    assert w.isOpened()
    for k in range(n):
        w.write(np.full((size[1], size[0], 3), (8 * k, 8 * k + 10, 8 * k + 20), np.uint8))
    w.release()


def job(root: Path, bg: Path, segments, **kw) -> Path:
    src = Path(SRC) if REAL else root / "src"
    if not REAL and not src.is_dir():
        src.mkdir()
        for f, text in FAKE_SRC.items():
            (src / f).write_text(text, encoding="utf-8")
    cfg = {"background": str(bg), "fps": 10, "seconds": 2.5, "segments": segments, "weather": "맑음", "time": "점심",
           "camera": "RGB", "seed": 7, "m3d_src": str(src)} | kw
    (root / "job.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    out = root / "out"
    out.mkdir(exist_ok=True)
    return out


def call(root: Path) -> tuple:
    so, se = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
        try:
            rc = compose.main(["--config", str(root / "job.json"), "--out", str(root / "out")])
        except SystemExit as e:
            rc = e.code
    return rc, [json.loads(x) for x in so.getvalue().splitlines()], se.getvalue()


def frames_of(out: Path) -> tuple:
    """frames.zip -> (그림 목록, 라벨 글 목록) 번호 순"""
    with zipfile.ZipFile(out / "frames.zip") as z:
        names = sorted(z.namelist())
        imgs = [cv2.imdecode(np.frombuffer(z.read(n), np.uint8), cv2.IMREAD_COLOR) for n in names if n.startswith("images/")]
        texts = [z.read(n).decode("ascii") for n in names if n.startswith("labels/")]
    assert [n for n in names if n.startswith("images/")] == [f"images/f{i:05d}.jpg" for i in range(len(imgs))]
    assert [n for n in names if n.startswith("labels/")] == [f"labels/f{i:05d}.txt" for i in range(len(texts))]
    return imgs, texts


def seg(root: Path, name: str, t0, t1, cls=1) -> dict:
    return {"t0": t0, "t1": t1, "name": name, "layer": str(root / "layer" / f"{name}.png"), "cls": cls}


# 순수 함수 -------------------------------------------------------------------------------
def test_active_is_half_open():
    segs = [{"t0": 0, "t1": 1.0}, {"t0": 1.0, "t1": 2.0}, {"t0": 0.5, "t1": 1.5}]
    assert [compose.active(segs, t) for t in (0, 0.5, 0.99, 1.0, 1.5, 2.0)] == [
        [0], [0, 2], [0, 2], [1, 2], [1], []]


def test_src_index_and_fit():
    assert [compose.src_index(i, 10, 25) for i in range(5)] == [0, 2, 5, 7, 10]
    assert [compose.src_index(i, 10, 30) for i in range(4)] == [0, 3, 6, 9]  # 0.1 × 30 같은 셈의 오차로 하나 덜 가지 않게
    img = np.zeros((480, 640, 3), np.uint8)
    img[:, 80:560] = 200  # 4:3 -> 16:9: 위아래를 잘라 맞춤(늘이지 않음)
    img[:60] = img[420:] = 50
    got = compose.fit(img, 1280, 720)
    assert got.shape == (720, 1280, 3) and abs(int(got[5, 640, 0]) - 200) <= 1 and got[360, 5, 0] == 0
    assert compose.fit(got, 1280, 720) is got


def test_pick_codec_falls_back():
    with tempfile.TemporaryDirectory() as tmp:
        c = compose.pick_codec(Path(tmp), (64, 48), 10, (("VP80", ".zzz", True), ("mp4v", ".mp4", True), ("mp4v", ".mp4", False)))
        # 못 엶 · 열렸지만 재생 안 되는 코덱(재생을 바란 칸)은 건너뜀
        assert c["asked"] == "mp4v" and c["ext"] == ".mp4" and c["tried"] == ["VP80", "mp4v"] and c["playable"] is False
        assert c["got"].lower() in ("fmp4", "mp4v")
        d = compose.pick_codec(Path(tmp), (64, 48), 10, compose.CODECS)  # 이 PC에서 되는 첫 것(무엇인지는 cv2 판에 따름)
        assert d["asked"] in [x[0] for x in compose.CODECS] and d["playable"] is compose.playable(d["ext"], d["got"])
        assert compose.playable(".mp4", "h264") and compose.playable(".webm", "VP80") and not compose.playable(".mp4", "FMP4")
        try:
            compose.pick_codec(Path(tmp), (64, 48), 10, (("VP80", ".zzz", False),))
        except SystemExit as e:
            assert e.code == 1
        else:
            raise AssertionError("되는 코덱이 없는데 끝남")
        assert sorted(p.name for p in Path(tmp).iterdir()) == []  # 시험 쓰기는 지운다
        assert compose.fourcc_of(cv2.VideoCapture(str(Path(tmp) / "none.mp4"), compose.FF)) != "h264"  # 못 연 영상(-1)에도 죽지 않음


def test_ffmpeg_only():
    """영상 읽기 · 쓰기는 모두 FFMPEG(MSMF의 GPU 하드웨어 인코더를 쓰지 않게)"""
    src = (HERE / "compose.py").read_text(encoding="utf-8")
    calls = re.findall(r"cv2\.Video(?:Writer|Capture)\(([^\n]*)", src)
    assert len(calls) == 5 and all(re.match(r"str\([^)]*\), FF[,)]", c) for c in calls), calls


# 끝까지 ----------------------------------------------------------------------------------
def test_video_background_segments_boxes_and_hold():
    """배경 영상 20fps 30장(1.5초) · 출력 10fps 2.5초 = 25장: 0 ~ 1초 층 A(cls 1), 1 ~ 2초 층 B(cls 0), 2초 뒤 사람 없음(빈 라벨).
    출력 프레임 i는 배경 프레임 2i, 1.5초부터는 배경 마지막 프레임을 붙잡음"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ba, bb = layer(root, "va", (400, 400), (40, 120)), layer(root, "vb", (900, 500), (130, 45))
        bg_video(root / "bg.mp4", 30, 20)
        out = job(root, root / "bg.mp4", [seg(root, "va", 0, 1.0, 1), seg(root, "vb", 1.0, 2, 0)])
        compose.CODECS, keep = (("ZZZZ", ".zzz", True), ("mp4v", ".mp4", False)), compose.CODECS  # 대체 경로를 끝까지
        try:
            rc, lines, err = call(root)
        finally:
            compose.CODECS = keep
        assert rc == 0, err
        R = lines[-1]["result"]
        assert all(set(x) <= {"progress", "msg"} for x in lines[:-1]) and lines[-2]["progress"] == 1
        assert json.loads((out / "result.json").read_text(encoding="utf-8")) == R
        assert (R["frames"], R["fps"], R["seconds"], R["size"]) == (25, 10, 2.5, [W, H])
        assert (R["video"], R["codec"]["asked"], R["codec"]["tried"], R["codec"]["playable"]) == ("video.mp4", "mp4v", ["ZZZZ"], False)
        assert R["background"] == {"kind": "video", "fps": 20.0, "size": [640, 360], "frames": 30, "held": 1.5}
        assert R["segments"] == [{"t0": 0, "t1": 1.0, "name": "va", "cls": 1, "box": ba, "frames": 10},
                                 {"t0": 1.0, "t1": 2, "name": "vb", "cls": 0, "box": bb, "frames": 10}]
        assert (R["boxes"], R["empty"], R["applied"]) == (20, 5, [])
        assert R["conditions"] == {"weather": "맑음", "time": "점심", "camera": "RGB"}
        assert "/" not in json.dumps(R) and root.name not in json.dumps(R)
        imgs, texts = frames_of(out)
        assert len(imgs) == len(texts) == 25 and all(x.shape == (H, W, 3) for x in imgs)
        la, lb = rb.box_text(ba, W, H, cls=1), rb.box_text(bb, W, H, cls=0)
        assert texts == [la] * 10 + [lb] * 10 + [""] * 5  # 1.0초 프레임(10번)은 B: 구간은 [t0, t1)
        for i, img in enumerate(imgs):
            assert abs(int(img[20, 20].mean()) - 8 * min(2 * i, 29) - 10) <= 6, i  # 배경 프레임 고르기 · 붙잡기
        for i, box in ((3, ba), (15, bb)):  # 사람 가운데 = 층 색(색 맞춤 가짜는 그대로), 다른 층 자리는 배경
            assert np.abs(imgs[i][(box[1] + box[3]) // 2, (box[0] + box[2]) // 2].astype(int) - PERSON).max() <= 8
        assert abs(int(imgs[3][500, 900].mean()) - 8 * 6 - 10) <= 6 and abs(int(imgs[15][400, 400].mean()) - 8 * 29 - 10) <= 6
        cap = cv2.VideoCapture(str(out / "video.mp4"))
        n = 0
        while (got := cap.read())[0]:
            assert got[1].shape == (H, W, 3)
            n += 1
        cap.release()
        assert n == 25


def test_conditions_and_per_frame_seed():
    """그림 배경: 맑음이면 프레임이 모두 같고(정지 배경 + 정지 층), 비 · 야간이면 어두워지고 비 무늬가 프레임마다 다르다"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        layer(root, "va", (640, 400), (40, 120))
        write(root / "bg.png", np.full((H, W, 3), (140, 150, 160), np.uint8))
        segs = [seg(root, "va", 0, 10)]
        job(root, root / "bg.png", segs, seconds=0.5)
        rc, lines, err = call(root)
        assert rc == 0, err
        R = lines[-1]["result"]
        assert R["background"] == {"kind": "image", "size": [W, H]} and R["applied"] == [] and R["frames"] == 5
        imgs, _ = frames_of(root / "out")
        assert all((x == imgs[0]).all() for x in imgs)
        job(root, root / "bg.png", segs, seconds=0.5, weather="비", time="야간")
        rc, lines, err = call(root)
        assert rc == 0, err
        R = lines[-1]["result"]
        assert R["conditions"] == {"weather": "비", "time": "야간", "camera": "RGB"} and R["applied"][0] == "야간"
        assert R["applied"][1:] in (["비"], ["렌즈빗방울"], ["비", "렌즈빗방울"], ["렌즈빗방울", "비"]), R["applied"]
        dark, _ = frames_of(root / "out")
        assert all(x[20, 20].mean() < 120 for x in dark) and all(not (dark[i] == dark[i + 1]).all() for i in range(4))


def test_input_errors_exit_2_before_work():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        layer(root, "va", (640, 400), (40, 120))
        write(root / "bg.png", np.full((H, W, 3), (140, 150, 160), np.uint8))
        write(root / "small.png", np.zeros((H // 2, W // 2, 4), np.uint8))
        (root / "broken.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42 not really")
        good = [seg(root, "va", 0, 1)]
        cases = [
            ({"segments": []}, "segments"),
            ({"segments": [seg(root, "none", 0, 1)]}, "층"),
            ({"segments": [seg(root, "va", 1, 1)]}, "segments"),
            ({"segments": [seg(root, "va", 0, 1) | {"layer": str(root / "small.png")}]}, "층"),
            ({"segments": [seg(root, "va", 0, 1) | {"layer": str(root / "bg.png")}]}, "층"),  # 투명도 없음
            ({"weather": "황사"}, "조건"),
            ({"fps": 0}, "fps"),
            ({"seconds": float("inf")}, "seconds"),
            ({"background": str(root / "broken.mp4")}, "배경"),
            ({"background": str(root / "nothing.png")}, "배경"),
            ({"m3d_src": str(root)}, "기존 코드"),
        ]
        for kw, word in cases:
            kw = dict(kw)
            job(root, root / "bg.png", kw.pop("segments", good), **kw)
            rc, lines, err = call(root)
            assert rc == 2 and lines == [] and word in err and str(root) not in err, (kw, rc, err)
            assert not (root / "out" / "frames.zip").exists()


def test_cli():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        layer(root, "va", (640, 400), (40, 120))
        write(root / "bg.png", np.full((H, W, 3), (140, 150, 160), np.uint8))
        out = job(root, root / "bg.png", [seg(root, "va", 0, 1)], seconds=0.5)
        cmd = [sys.executable, str(HERE / "compose.py"), "--config", str(root / "job.json"), "--out", str(out)]
        env = dict(os.environ, TMPDIR=str(root / "tmp"), OMP_NUM_THREADS="2")
        (root / "tmp").mkdir()
        p = subprocess.run(cmd, capture_output=True, timeout=120, env=env, cwd=out)
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]
        lines = [json.loads(x) for x in p.stdout.decode("utf-8").splitlines()]
        R = lines[-1]["result"]
        assert R["frames"] == 5 and (out / R["video"]).is_file() and (out / "frames.zip").is_file()
        assert sorted(p.name for p in out.iterdir()) == sorted(["frames.zip", "result.json", R["video"]])
        assert list((root / "tmp").iterdir()) == []
        (root / "job.json").write_text("{}", encoding="utf-8")
        p = subprocess.run(cmd, capture_output=True, timeout=120, env=env, cwd=out)
        assert p.returncode == 2 and p.stdout == b""


def test_real_src():
    if not REAL:
        print("건너뜀: AGENT_DASH_M3D_SRC 없음")
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        layer(root, "va", (640, 400), (40, 120))
        bg_video(root / "bg.mp4", 10, 10, (W, H))
        job(root, root / "bg.mp4", [seg(root, "va", 0, 1)], seconds=1, weather="눈", time="저녁", camera="적외선")
        rc, lines, err = call(root)
        assert rc == 0, err
        assert lines[-1]["result"]["applied"][-1] == "합성눈"


def test_no_carriage_returns():
    for p in HERE.iterdir():
        if p.suffix in (".py", ".md"):
            assert b"\r" not in p.read_bytes(), p.name


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
