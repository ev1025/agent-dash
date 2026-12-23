"""조각 18 조건 보기 도구 자체 시험(numpy · cv2 파이썬, torch 없음). 실행: python test_look.py (종료 0 = 통과)

- 늘: 가짜 외부 코드 폴더로 배경 1장 -> look.jpg(1280 × 720, 다른 크기는 맞춤) · result.json · 적용 목록 · 입력 오류 종료 2
- 환경변수 AGENT_DASH_M3D_SRC(이 저장소에 없는 별도 후처리 코드 폴더)가 있으면: 실제 weather · m3_ext로 끝까지, 없으면 건너뜀
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gen  # noqa: E402

SRC = os.environ.get("AGENT_DASH_M3D_SRC", "")
REAL = bool(SRC) and all((Path(SRC) / f).is_file() for f in gen.SRC_FILES[:2])
W, H = gen.W, gen.H
FAKE_SRC = {  # 비 · 눈은 rng 무늬를 더함, 시간은 어둡게(test_compose.py와 같은 가짜)
    "weather.py": "import numpy as np\nSOFT = False\nSNOW_V = 1\n\n\ndef apply(img, kind, rng, box=None):\n"
                  "    return np.clip(img.astype(int) + rng.integers(0, 40, img.shape[:2])[..., None], 0, 255).astype(np.uint8)\n",
    "m3_ext.py": "import numpy as np\n\n\ndef post_dark(im, prm):\n    return (im * prm['k']).astype(np.uint8)\n",
}


def write(path: Path, img) -> None:
    path.write_bytes(cv2.imencode(path.suffix, img)[1].tobytes())


def job(root: Path, src: Path | str | None = None, **kw) -> Path:
    if src is None:
        src = root / "src"
        src.mkdir(exist_ok=True)
        for name, text in FAKE_SRC.items():
            (src / name).write_text(text, encoding="utf-8")
    cfg = {"background": str(root / "bg.png"), "weather": "비", "time": "야간", "camera": "RGB", "seed": 3,
           "m3d_src": str(src)} | kw
    (root / "job.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    out = root / "out"
    out.mkdir(exist_ok=True)
    return out


def call(root: Path) -> tuple:
    cmd = [sys.executable, str(HERE / "look.py"), "--config", str(root / "job.json"), "--out", str(root / "out")]
    p = subprocess.run(cmd, capture_output=True, timeout=120, cwd=root / "out")
    lines = [json.loads(x) for x in p.stdout.decode("utf-8").splitlines()]
    return p.returncode, lines, p.stderr.decode("utf-8", "replace")


def test_look_one_image():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "bg.png", np.full((360, 640, 3), (140, 150, 160), np.uint8))  # 다른 크기: 1280 × 720로 맞춤
        out = job(root)
        rc, lines, err = call(root)
        assert rc == 0, err
        R = lines[-1]["result"]
        assert R["conditions"] == {"weather": "비", "time": "야간", "camera": "RGB"} and R["seed"] == 3
        assert R["applied"][0] == "야간" and R["image"] == "look.jpg"
        assert sorted(p.name for p in out.iterdir()) == ["look.jpg", "result.json"]
        img = cv2.imread(str(out / "look.jpg"))
        assert img.shape == (H, W, 3) and img.mean() < 100  # 야간 = 어둡게(배경 평균 150)
        assert json.loads((out / "result.json").read_text(encoding="utf-8")) == R
        again = root / "again"
        again.mkdir()
        (root / "out").rename(again / "out")
        out = job(root)
        assert call(root)[0] == 0 and (out / "look.jpg").read_bytes() == (again / "out" / "look.jpg").read_bytes()  # 같은 시드


def test_input_errors_exit_2_before_work():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "bg.png", np.full((H, W, 3), (140, 150, 160), np.uint8))
        (root / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\n not really")
        for kw, word in (({"weather": "황사"}, "조건"), ({"seed": 1.5}, "seed"), ({"background": str(root / "broken.png")}, "배경"),
                         ({"background": str(root / "nothing.png")}, "배경"), ({"m3d_src": str(root)}, "기존 코드")):
            job(root, **kw)
            rc, lines, err = call(root)
            assert rc == 2 and lines == [] and word in err and str(root) not in err, (kw, rc, err)
            assert not (root / "out" / "look.jpg").exists()


def test_real_src():
    if not REAL:
        print("건너뜀: AGENT_DASH_M3D_SRC 없음")
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "bg.png", np.full((H, W, 3), (140, 150, 160), np.uint8))
        job(root, SRC, weather="눈", time="저녁", camera="적외선")
        rc, lines, err = call(root)
        assert rc == 0, err
        assert lines[-1]["result"]["applied"][-1] == "합성눈"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
