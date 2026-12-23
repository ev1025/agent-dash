"""영상 합성 도구(조각 13): 배경 영상(또는 그림) 위에 2D 생성의 사람 층을 시간 구간마다 붙여 짧은 영상 + 프레임별 YOLO 라벨(CPU)

규약(조각 5): <zimage_python> compose.py --config <작업>/job.json --out <작업>/out
job.json: background(배경 절대 경로: 영상 또는 그림 png · jpg · jpeg · webp) · fps(1 ~ 30) · seconds(0 초과 ~ 30) ·
  segments([{t0, t1, name, layer(2D 생성 out/layer/<이름>.png 절대 경로), cls}] 1개 이상, 시각은 초, t0 <= t < t1인 프레임에 붙임,
  겹치면 뒤 구간이 위) · weather · time · camera(한 값씩, post.ORDER 목록) · seed + 고정 칸 m3d_src(이 저장소에 없는 별도 후처리 코드
  폴더: weather.py · m3_ext.py · img_box.py. 필요한 함수는 docs/gen2d.md 4.3절, 문구의 '기존 코드'가 이것)
프레임 i(시각 i / fps): 배경 프레임(영상이면 그 시각의 프레임, 영상이 짧으면 마지막 프레임을 붙잡음, 1280 × 720로 가운데 잘라 맞춤) ->
  그 시각의 층마다 post.blend(색 맞춤 = 2D 생성과 같은 harmonize) -> post.apply_conditions(시드 = seed + i: 비 · 눈 무늬 · 잡음이
  프레임마다 다름. 눈은 내리는 눈만: 눈 덮인 배경은 GPU라 그리지 않음) -> 영상 한 장 + jpg + YOLO txt(층 투명도 > 0.5 상자, 클래스 = 그 장 cls)
내는 것: out/video.<mp4|webm>(CODECS 차례로 처음 되는 코덱) · out/frames.zip(images/f<번호>.jpg · labels/f<번호>.txt, 사람 없는
  프레임은 빈 txt) · out/result.json. stdout 진행 줄 {"progress", "msg"}, 끝에 {"result": R}(R은 result.json과 같음, docs/yolo_detect.md 11.2절)
종료 코드: 0 끝 / 1 실행 실패(되는 코덱 없음 · 쓰기 · 상자 검사) / 2 입력 오류(일하기 전). 문구 · 결과에 경로 없음
"""
import argparse
import functools
import json
import math
import os
import sys
import tempfile
import time
import traceback
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "zimage"))
import gen  # noqa: E402  (입력 읽기 · 외부 코드 불러오기 · 진행 줄 · 붙이기 값, 무거운 불러오기 없음)
from gen import cv2, np, post, rb  # noqa: E402

W, H = gen.W, gen.H  # 층 크기 = 2D 생성 배경 크기(weather.py 고정 크기)
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
CODECS = (("avc1", ".mp4", True), ("VP80", ".webm", True), ("mp4v", ".mp4", False))  # (fourcc, 확장자, 브라우저 재생을 바람) 차례
PLAYABLE = {(".mp4", "h264"), (".mp4", "avc1"), (".webm", "vp80"), (".webm", "vp8")}  # (확장자, 실제로 쓰인 코덱)
JPEG_Q = 95
LINES = 50  # 진행 줄 수(대략)
FF = cv2.CAP_FFMPEG  # 읽기 · 쓰기 모두 FFMPEG만(윈도우 MSMF는 h264를 GPU 하드웨어 인코더로 쓰고 작업 폴더에 드라이버 기록을 남김, CPU 전용 도구)


def fail(code: int, msg: str):
    gen.fail(code, msg)


def active(segs: list, t: float) -> list:
    """시각 t에 붙일 구간 번호(t0 <= t < t1, 목록 순)"""
    return [k for k, s in enumerate(segs) if s["t0"] <= t < s["t1"]]


def src_index(i: int, fps: float, sfps: float) -> int:
    """출력 프레임 i의 배경 영상 프레임 번호(i / fps × sfps를 곱셈 먼저: 3 / 10 × 30이 9보다 작아지지 않게)"""
    return int(i * sfps / fps + 1e-9)


def fit(img, w: int, h: int):
    """가운데를 w : h로 잘라(늘이지 않음) w × h로. 이미 그 크기면 그대로"""
    ih, iw = img.shape[:2]
    if iw * h > ih * w:
        cw = round(ih * w / h)
        img = img[:, (iw - cw) // 2:(iw - cw) // 2 + cw]
    elif iw * h < ih * w:
        ch = round(iw * h / w)
        img = img[(ih - ch) // 2:(ih - ch) // 2 + ch]
    if img.shape[:2] == (h, w):
        return img
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if img.shape[1] > w else cv2.INTER_LINEAR)


def fourcc_of(cap) -> str:
    return (int(cap.get(cv2.CAP_PROP_FOURCC)) & 0xFFFFFFFF).to_bytes(4, "little").decode("ascii", "replace").strip("\0 ")


def playable(ext: str, got: str) -> bool:
    return (ext, got.lower()) in PLAYABLE


def pick_codec(tmp: Path, size: tuple, fps: int, codecs=None) -> dict:
    """코덱 고르기: 차례로 tmp에 2장 써 보고 다시 읽어 2장이 나오는 첫 것. cv2는 못 여는 코덱을 다른 코덱으로 바꿔 쓰기도 해
    실제로 쓰인 코덱(got)을 읽어 재생 가능(playable)을 정한다. 재생을 바라는 칸인데 다른 코덱으로
    바뀌어 재생이 안 되면 건너뛴다(그 뒤 VP80이 재생되는데 mpeg4를 고르지 않게). 다 안 되면 종료 1"""
    tried = []
    for fcc, ext, want in codecs or CODECS:
        path = tmp / f"probe{ext}"
        w = cv2.VideoWriter(str(path), FF, cv2.VideoWriter_fourcc(*fcc), fps, size)
        n, got = 0, ""
        if w.isOpened():
            for k in range(2):
                w.write(np.full((size[1], size[0], 3), 60 * k, np.uint8))
            w.release()
            cap = cv2.VideoCapture(str(path), FF)
            got = fourcc_of(cap)
            while cap.read()[0]:
                n += 1
            cap.release()
        else:
            w.release()
        path.unlink(missing_ok=True)
        if n == 2 and (playable(ext, got) or not want):
            return {"asked": fcc, "got": got, "ext": ext, "playable": playable(ext, got), "tried": tried}
        tried.append(fcc)
    fail(1, "영상 코덱을 열지 못했습니다: " + " · ".join(tried))


def _num(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def first_frame(path: Path):
    """배경 첫 장(그림 또는 영상 첫 프레임) 또는 None"""
    if path.suffix.lower() in IMAGES:
        return gen.decode(path, cv2.IMREAD_COLOR)
    cap = cv2.VideoCapture(str(path), FF)
    ok, f = cap.read()
    cap.release()
    return f if ok and f is not None and f.ndim == 3 else None


def check(config: str) -> SimpleNamespace:
    """입력 확인(일하기 전): job.json 칸 · 외부 코드 파일 · 배경 첫 장 · 층(배경 크기 BGRA, 빈 층 아님). 틀리면 종료 2"""
    try:
        job = json.loads(Path(config).read_text(encoding="utf-8"))
        bg, fps, seconds, segs, seed = Path(str(job["background"])), job["fps"], job["seconds"], job["segments"], job["seed"]
        combo = {k: job[k] for k in post.ORDER}
        src = Path(job["m3d_src"])
    except (OSError, ValueError, TypeError) as e:
        fail(2, f"입력 오류: job.json을 읽지 못했습니다({type(e).__name__})")
    except KeyError as e:
        fail(2, f"입력 오류: 칸 없음 {e}")
    if not (type(fps) is int and 1 <= fps <= 30):
        fail(2, "입력 오류: fps는 1 ~ 30 정수")
    if not (_num(seconds) and 0 < seconds <= 30):
        fail(2, "입력 오류: seconds는 0 초과 30 이하")
    if type(seed) is not int or any(combo[k] not in opts for k, opts in post.ORDER.items()):
        fail(2, "입력 오류: 조건(weather · time · camera) 또는 seed 값")
    if not all((src / f).is_file() for f in gen.SRC_FILES):
        fail(2, "기존 코드 파일이 없습니다: m3d_src 폴더에 " + " · ".join(gen.SRC_FILES))
    if not (isinstance(segs, list) and segs and all(
            isinstance(s, dict) and set(s) == {"t0", "t1", "name", "layer", "cls"} and _num(s["t0"]) and _num(s["t1"])
            and 0 <= s["t0"] < s["t1"] and isinstance(s["name"], str) and isinstance(s["layer"], str)
            and type(s["cls"]) is int and s["cls"] >= 0 for s in segs)):
        fail(2, "입력 오류: segments는 {t0 < t1, name, layer, cls} 1개 이상")
    first = first_frame(bg)
    if first is None:
        fail(2, "입력 오류: 배경 그림 · 영상을 읽지 못했습니다")
    layers = []
    for s in segs:
        bgra = gen.decode(Path(s["layer"]), cv2.IMREAD_UNCHANGED)
        if bgra is None or bgra.shape != (H, W, 4) or bgra.dtype != np.uint8:
            fail(2, f"입력 오류: 층이 없거나 {W} × {H} 투명 png가 아닙니다: {s['name']}")
        g, a = post.from_png(bgra)
        box = post.box_of(a > 0.5)
        if box is None:
            fail(2, f"입력 오류: 빈 층입니다: {s['name']}")
        layers.append({"g": g, "a": a, "box": box, "text": rb.box_text(box, W, H, cls=s["cls"])})
    return SimpleNamespace(bg=bg, first=first, fps=fps, seconds=seconds, segs=segs, layers=layers, seed=seed, combo=combo,
                           src=src)


def backgrounds(st, n: int, info: dict):
    """출력 프레임마다 배경(W × H). 그림이면 같은 그림, 영상이면 src_index 프레임(끝나면 마지막 프레임, info["held"] = 그 시각)"""
    if st.bg.suffix.lower() in IMAGES:
        info |= {"kind": "image", "size": [st.first.shape[1], st.first.shape[0]]}
        img = fit(st.first, W, H)
        for _ in range(n):
            yield img
        return
    cap = cv2.VideoCapture(str(st.bg), FF)
    sfps = cap.get(cv2.CAP_PROP_FPS)
    sfps = sfps if math.isfinite(sfps) and sfps > 0 else st.fps
    info |= {"kind": "video", "fps": round(sfps, 3), "size": [st.first.shape[1], st.first.shape[0]],
             "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), "held": None}
    pos, cur, ended = -1, None, False
    try:
        for i in range(n):
            want = src_index(i, st.fps, sfps)
            while not ended and pos < want:
                ok, f = cap.read()
                if ok and f is not None:
                    pos, cur = pos + 1, f
                else:
                    ended, info["held"] = True, round(i / st.fps, 3)
            yield fit(cur, W, H)
    finally:
        cap.release()


def encode(img) -> bytes:
    done, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])
    if not done:
        raise RuntimeError("프레임을 JPEG로 만들지 못함")
    return buf.tobytes()


def make(st, out: Path) -> int:
    t0 = time.perf_counter()
    weather, m3x = (gen.load_mod(st.src / f) for f in gen.SRC_FILES[:2])
    ib = post.load_src(st.src / "img_box.py", ("harmonize",))
    harm = functools.partial(ib["harmonize"], **post.HARM)
    ext = {"post_dark": m3x.post_dark, "weather": weather}
    n = max(1, round(st.seconds * st.fps))
    with tempfile.TemporaryDirectory() as tmp:
        codec = pick_codec(Path(tmp), (W, H), st.fps, CODECS)
    video = out / f"video{codec['ext']}"
    writer = cv2.VideoWriter(str(video), FF, cv2.VideoWriter_fourcc(*codec["asked"]), st.fps, (W, H))
    if not writer.isOpened():
        fail(1, f"영상 파일을 열지 못했습니다({codec['asked']})")
    gray, info, applied = post.gray(st.first), {}, []
    counts, boxes, empty = [0] * len(st.segs), 0, 0
    try:
        with zipfile.ZipFile(out / "frames.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for i, bg in enumerate(backgrounds(st, n, info)):
                on = active(st.segs, i / st.fps)
                img = bg
                for k in on:  # 색 맞춤 시드는 구간마다 고정(프레임마다 바꾸면 사람 색이 깜빡임)
                    img = post.blend(img, st.layers[k]["g"], st.layers[k]["a"], harm, np.random.default_rng(st.seed + k))
                    counts[k] += 1
                alpha = np.max([st.layers[k]["a"] for k in on], axis=0) if on else None
                union = ([min(st.layers[k]["box"][j] for k in on) for j in (0, 1)]
                         + [max(st.layers[k]["box"][j] for k in on) for j in (2, 3)]) if on else None
                img, done = post.apply_conditions(img, union, st.combo, st.seed + i, ext, gray_bg=gray, alpha=alpha)
                applied += [x for x in done if x not in applied]
                text = "".join(st.layers[k]["text"] for k in on)
                if not all(rb.check_box(line) for line in text.splitlines()):
                    fail(1, f"상자 글 형식이 맞지 않습니다: 프레임 {i}")
                boxes, empty = boxes + len(on), empty + (not on)
                writer.write(img)
                z.writestr(f"images/f{i:05d}.jpg", encode(img), compress_type=zipfile.ZIP_STORED)
                z.writestr(f"labels/f{i:05d}.txt", text)
                if (i + 1) % max(1, n // LINES) == 0 or i + 1 == n:
                    gen.emit({"progress": (i + 1) / n, "msg": f"{i + 1}/{n} 프레임"})
    finally:
        writer.release()
    if not video.is_file() or video.stat().st_size == 0:
        fail(1, "영상 파일이 비었습니다")
    total = time.perf_counter() - t0
    res = {"frames": n, "fps": st.fps, "seconds": st.seconds, "size": [W, H], "video": video.name, "zip": "frames.zip",
           "codec": codec, "background": info, "conditions": st.combo, "applied": applied,
           "segments": [{"t0": s["t0"], "t1": s["t1"], "name": s["name"], "cls": s["cls"], "box": st.layers[k]["box"],
                         "frames": counts[k]} for k, s in enumerate(st.segs)],
           "boxes": boxes, "empty": empty, "seed": st.seed,
           "settings": {"jpeg": JPEG_Q, "harmonize": post.HARM, "codecs": [c[0] for c in CODECS]},
           "timing": {"total_s": round(total, 2), "per_s": round(total / n, 4)}}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, allow_nan=False, indent=1), encoding="utf-8",
                                     newline="\n")
    gen.emit({"result": res})
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    st = check(a.config)
    if os.environ.get("OMP_NUM_THREADS", "").isdigit():  # 상황판 등록표의 스레드 수(cv2 자체 스레드도 맞춤)
        cv2.setNumThreads(int(os.environ["OMP_NUM_THREADS"]))
    return make(st, Path(a.out))


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001  (쓰기 실패 등: stderr 끝이 작업 기록에)
        traceback.print_exc()
        sys.exit(1)
