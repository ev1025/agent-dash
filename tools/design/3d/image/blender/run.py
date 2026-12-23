"""엔진 나(Blender + CC0 인체 메시) 실행 진입점: 자세 · 카메라 · 관절 각 JSON -> 미리보기 · 깊이 · 실루엣 · 뼈대 · 결과

규약(조각 5): python run.py --config <job.json> --out <폴더>
  job.json = 상황판 등록표 body_preview 칸(관절은 축마다 펼친 칸, kin.FLAT. 비운 칸 null = 자세 기본값) + 고정 칸
  blender_exe · hbm_blend · threads. kin 꼴(joints 객체)도 받는다. 칸 뜻은 kin.py 머리말
띄워 둔 채 다시 그리기: python run.py --serve --blender <exe> --blend <.blend> [--threads N]
  표준 입력 한 줄 = {"input": job.json 꼴(고정 칸 없이), "out": "<폴더>", "drag": {"point": 점 이름, "xy": [x, y],
  "place": {"k", "t": [tx, ty]}(생략 가능)}(있으면)}
  한 줄마다 {"result": ...} 또는 {"error": 문구} 한 줄. drag의 xy는 렌더 화면 좌표(결과 kp와 같은 좌표): kin.drag로 사슬
  관절 각을 다시 정한 뒤 그 값으로 그린다(결과 dragged = {point, xy, err(남은 거리 px)}). place = 끌기 전 결과의 place:
  배경이 있으면 그 자리 그대로 붙이고(상자가 바뀌어도 사람을 옮기지 않음) 결과 values의 x · y를 그 자리에 맞게 바꾼다
  Blender가 끝나면 그 줄의 {"error"}를 낸 뒤 종료 1(상황판이 다음 요청에 다시 띄움)
Blender · 모델 · 스레드: job.json 고정 칸, 없으면 --blender · --blend · --threads, 그다음 환경변수 BLENDER_EXE · HBM_BLEND.
  스레드 0 · 없음 = Blender 기본(모든 코어), 아니면 Blender -t
내는 것: out/에 preview · depth(16비트) · mask · skeleton(png) · result.json(배경이 있으면 mask_bg.png도),
  stdout에 진행 줄과 결과 줄 {"result": ...}(result.json과 같음). 결과 values = 실제로 쓴 등록표 칸 값(n 빼고, 관절은 펼친 칸)
종료 코드: 0 성공 / 1 Blender 안 예외 · 렌더 실패(stderr 끝) / 2 입력 오류 · Blender · 모델 파일 없음
Blender는 -b --factory-startup으로 띄우고 받은 .blend는 데이터로만 연다(-Y 안 씀). GPU를 쓰지 않는다(Cycles CPU)
"""
import argparse
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

T0 = time.perf_counter()
sys.dont_write_bytecode = True
os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(4096 * 4096)  # 배경 그림 폭탄: cv2를 불러오기 전에 정해야 듣는다
if sys.platform == "linux":  # 이 프로세스와 자식(Blender)의 큰 페이지를 끈다(PR_SET_THP_DISABLE). numpy가 큰 페이지를 요청하면 빈
    ctypes.CDLL(None).prctl(41, 1, 0, 0, 0)  # 메모리가 쪼개진 서버에서 띄우기가 수십 초 멈추고 systemd-oomd가 끈다(조각 25)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kin  # noqa: E402

ENGINE = {"name": "blender_hbm", "version": "0.2.0"}
MODEL = {"file": "human_base_meshes_bundle.blend", "object": "GEO-body_male_realistic", "license": "CC0"}
FIXED = ("blender_exe", "hbm_blend", "threads")  # 상황판이 job.json에 넣는 고정 칸(입력이 아님)
SHOWN = ("posture", "seed", "pitch", "dist", "head", "background", "x", "y", "size")  # 결과 values의 관절 밖 칸
MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")
DEPTH_SPAN = 0.6  # 깊이 그림 범위: 몸 가운데 거리 ± 선 키 × 이 값(엔진 가와 같음)


def emit(obj: dict) -> None:
    print(json.dumps(obj, allow_nan=False), flush=True)


def fail(code: int, msg: str):
    """stderr에 문구를 쓰고 종료 code. 띄워 둔 채(--serve)는 잡아서 그 줄만 {"error": msg}"""
    print(msg, file=sys.stderr)
    e = SystemExit(code)
    e.msg = msg
    raise e


def parse(raw) -> tuple:
    """job.json 꼴 -> (kin 입력, clipped). 틀린 칸은 종료 2"""
    if not isinstance(raw, dict):
        fail(2, "입력 오류: 입력은 JSON 객체여야 합니다")
    try:
        return kin.normalize(kin.from_flat({k: v for k, v in raw.items() if k not in FIXED}))
    except (ValueError, TypeError) as e:
        fail(2, f"입력 오류: {e}")


def background(path):
    """첫 바이트가 PNG · JPEG · WebP일 때만 cv2로 푼다. 문구에 경로를 넣지 않는다"""
    try:
        data = Path(path).read_bytes()
    except OSError:
        fail(2, "배경 파일을 읽지 못했습니다")
    if not (data.startswith(MAGIC) or data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        fail(2, "배경이 PNG · JPEG · WebP가 아닙니다")
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        img = None
    if img is None:
        fail(2, "배경 그림을 풀지 못했습니다(깨졌거나 4096 × 4096 화소 상한을 넘음)")
    return img


def seat(v, a, b, L) -> float:
    """위치 칸 v(0 ~ 1) -> 사람 자리(배경 px). a ~ b = 화면 안에 다 들어오는 자리(밖이면 안으로 민다), L = 배경 폭 · 높이.
    사람이 화면보다 크면(a > b) 0 ~ 1이 사람의 한 끝 ~ 다른 끝: 늘 화면을 덮고, 커지는 순간 튀지 않는다. 화면 pose.js seat와 같은 식"""
    return min(max(v * L, a), b) if a <= b else b + v * (a - b)


def unseat(p, a, b, L) -> float:
    return p / L if a <= b else (p - b) / (a - b)


def place(mask, kp, box, pxh, bg, x, y, size, at=None) -> tuple:
    """render_preview.py와 같은 붙이기: 선 키 S = size × 배경 높이, 실루엣 상자의 아래 가운데를 (x, y)에 둔다(배경보다 크면 seat).
    at = 끌기 전 place {k, t}: 그 자리 그대로 붙이고, 그 자리를 내는 x · y를 placed로 낸다. box_bg는 화면 밖까지의 상자"""
    H, W = bg.shape[:2]
    k = float(at["k"]) if at else size * H / pxh
    bw, bh = k * (box[2] - box[0]), k * (box[3] - box[1])
    rx, ry = (bw / 2, W - bw / 2, W), (bh, H, H)
    if at:
        tx, ty = (float(v) for v in at["t"])
        X, Y = tx + k * (box[0] + box[2]) / 2 - 0.5 * k + 0.5, ty + k * box[3] - 0.5 * k + 0.5
    else:
        X, Y = seat(x, *rx), seat(y, *ry)
        tx = X - k * (box[0] + box[2]) / 2 + 0.5 * k - 0.5
        ty = Y - k * box[3] + 0.5 * k - 0.5
    mask_bg = cv2.warpAffine(mask.astype(np.uint8) * 255, np.float64([[k, 0, tx], [0, k, ty]]), (W, H),
                             flags=cv2.INTER_LINEAR) >= 128
    kp_bg = kp.copy()
    kp_bg[:, :2] = kp[:, :2] * k + (tx, ty)
    bx = [X - bw / 2, Y - bh, X + bw / 2, Y]
    iou = None
    m = kin.mask_box(mask_bg)
    if m:
        seen = [max(bx[0], 0), max(bx[1], 0), min(bx[2], W), min(bx[3], H)]  # 화면 안 부분끼리 견준다
        inter = max(min(seen[2], m[2]) - max(seen[0], m[0]), 0) * max(min(seen[3], m[3]) - max(seen[1], m[1]), 0)
        iou = round(inter / ((seen[2] - seen[0]) * (seen[3] - seen[1]) + (m[2] - m[0]) * (m[3] - m[1]) - inter), 4)
    return mask_bg, kp_bg, {"box_bg": [round(v, 1) for v in bx], "iou": iou, "bg_size": [W, H],
                            "placed": [round(unseat(X, *rx), 4), round(unseat(Y, *ry), 4)],
                            "moved": not at and any(a <= b and p != v * L for p, v, (a, b, L) in ((X, x, rx), (Y, y, ry))),
                            "place": {"k": round(k, 6), "t": [round(tx, 3), round(ty, 3)]}}


def skeleton(img, kp):
    pts = [(round(float(u)), round(float(v))) for u, v, _ in kp]
    for a, b in kin.BONES:
        if kp[a][2] > 0 and kp[b][2] > 0:
            cv2.line(img, pts[a], pts[b], (255, 255, 255), 2, cv2.LINE_AA)
    for p, (_, _, s) in zip(pts, kp):
        if s > 0:
            cv2.circle(img, p, 3, (0, 0, 255), -1, cv2.LINE_AA)
    return img


def png(path: Path, img) -> None:
    done, buf = cv2.imencode(".png", img)  # imwrite는 윈도우 한글 경로에서 실패한다
    if not done:
        raise RuntimeError(f"{path.name}을 PNG로 만들지 못함")
    path.write_bytes(buf.tobytes())


def r(a, d=4):
    return np.round(np.asarray(a, float), d).tolist()


def draw(inp: dict, clipped: dict, zbuf: np.ndarray, bg, ms: dict, at=None) -> tuple:
    """Blender가 낸 깊이 -> (결과, {종류: 그림}). 종류 = preview · depth · mask · skeleton(배경이 있으면 mask_bg).
    at = 끌기 전 place(배경이 있을 때 그 자리 그대로 붙이고 결과 values의 x · y를 그 자리로)"""
    t = time.perf_counter()
    P = kin.pose(inp)
    cam = kin.camera(inp, P)
    kp = kin.keypoints(P, cam, zbuf)
    mask = np.isfinite(zbuf)
    box = kin.mask_box(mask)
    if box is None:
        fail(2, "사람이 화면에 없습니다(pitch · dist 확인)")
    n, D = inp["n"], cam["dist_m"]
    pxh = cam["f"] / D * kin.STATURE
    imgs = {}
    if bg is None:  # 배경이 없으면 렌더 화면이 곧 배경(회색)
        canvas, mask_bg, kp_bg = np.full((n, n, 3), 110, np.uint8), mask, kp
        placed = {"box_bg": [float(v) for v in box], "iou": None, "bg_size": [n, n], "placed": None, "moved": False,
                  "place": {"k": 1.0, "t": [0.0, 0.0]}}
    else:
        canvas = bg.copy()
        mask_bg, kp_bg, placed = place(mask, kp, box, pxh, bg, inp["x"], inp["y"], inp["size"], at)
        imgs["mask_bg"] = mask_bg.astype(np.uint8) * 255
        if at:  # 다음 미리보기 · 묶음이 같은 자리에 붙이게(배경 밖이면 0 ~ 1로 잘라 다음에 안으로 민다)
            inp = inp | dict(zip(("x", "y"), (min(max(v, 0.0), 1.0) for v in placed["placed"])))
    near, far = D - DEPTH_SPAN * kin.STATURE, D + DEPTH_SPAN * kin.STATURE
    z = np.where(mask, zbuf, far)
    depth = np.where(mask, np.clip(np.round(1 + 65534 * (far - z) / (far - near)), 1, 65535), 0).astype(np.uint16)
    canvas[mask_bg] = ((canvas[mask_bg].astype(np.uint16) + (255, 128, 0)) // 2).astype(np.uint8)  # 실루엣 50%
    x0, y0, x1, y1 = (round(v) for v in placed["box_bg"])
    cv2.rectangle(canvas, (x0, y0), (x1 - 1, y1 - 1), (0, 255, 0), 1)
    imgs |= {"preview": canvas, "depth": depth, "mask": mask.astype(np.uint8) * 255,
             "skeleton": skeleton(np.zeros((n, n, 3), np.uint8), kp)}
    uv, _ = kin.project(cam, np.array([P["frames"][j][0] for j in kin.LIMITS]))
    joints = {j: {"angle": inp["joints"][j], "range": kin.LIMITS[j], "xy": r(p, 2), "xyz": r(P["frames"][j][0]),
                  "axes": r(P["axes"][j])} for j, p in zip(kin.LIMITS, uv)}
    shown = inp | {"background": Path(inp["background"]).name if inp["background"] else None}  # 결과에 서버 경로를 넣지 않음
    res = {
        "engine": ENGINE, "input": shown, "clipped": clipped, "n": n,
        "values": {k: shown[k] for k in SHOWN} | kin.to_flat(inp["joints"]),
        "kp": r(kp, 2), "box": box, "wu": round((box[2] - box[0]) / pxh, 4), "hu": round((box[3] - box[1]) / pxh, 4),
        "kp_bg": r(kp_bg, 2), **placed,
        "kp_names": kin.KP_NAMES, "kp3": r(P["kp3"]), "joints": joints, "drag": kin.CHAIN,
        "camera": {"pos": r(cam["pos"]), "R": r(cam["R"], 6), "f": round(cam["f"], 4), "c": cam["c"],
                   "dist_m": round(D, 4)},
        "depth": {"near_m": round(near, 4), "far_m": round(far, 4),
                  "rule": "값 = 1 + 65534 × (far - z) ÷ (far - near), 빈 곳 0, z = 시선 깊이(m)"},
        "model": MODEL,
        "env": {"python": platform.python_version(), "numpy": np.__version__, "cv2": cv2.__version__},
        "ms": ms | {"post": round((time.perf_counter() - t) * 1000)}}
    return res, imgs


def write(out: Path, res: dict, imgs: dict, t: float) -> None:
    for kind, img in imgs.items():
        png(out / f"{kind}.png", img)
    res["ms"]["total"] = round((time.perf_counter() - t) * 1000)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, allow_nan=False, indent=1), encoding="utf-8",
                                     newline="\n")
    emit({"result": res})


def tools(a, cfg: dict) -> tuple:
    """(Blender, 모델, 스레드). 문구에 경로를 넣지 않는다"""
    exe = cfg.get("blender_exe") or a.blender or os.environ.get("BLENDER_EXE") or shutil.which("blender")
    blend = cfg.get("hbm_blend") or a.blend or os.environ.get("HBM_BLEND", "")
    threads = cfg.get("threads") or a.threads or 0
    if not exe or not Path(exe).is_file():
        fail(2, "Blender 실행 파일이 없습니다(blender_exe · --blender · BLENDER_EXE)")
    if not Path(blend).is_file():
        fail(2, "인체 모델 파일이 없습니다(hbm_blend · --blend · HBM_BLEND)")
    if not (type(threads) is int and 0 <= threads <= 1024):
        fail(2, "threads는 0 ~ 1024 정수여야 합니다")
    return exe, blend, threads


def start_blender(exe: str, blend: str, threads: int, args: list, err) -> subprocess.Popen:
    """stderr는 파일로(파이프가 차서 멈추지 않게). -t는 -P(렌더하는 스크립트)보다 앞에 둬야 듣는다"""
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", HBM_BLEND=blend)
    cmd = [exe, "-b", *(["-t", str(threads)] if threads else []), "--factory-startup", "--python-exit-code", "1",
           "-P", str(HERE / "render.py"), "--", *args]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env)


def lines(proc):
    """Blender stdout에서 render.py가 낸 "@@ " 줄만 JSON으로. Blender 자신의 줄은 버린다"""
    for raw in proc.stdout:
        s = raw.decode("utf-8", "replace").strip()
        if s.startswith("@@ "):
            yield json.loads(s[3:])


def depth_of(proc, got, tmp: Path, i: int, inp: dict) -> tuple:
    """띄워 둔 Blender(render.py --serve)에 한 장 -> (시선 깊이, 렌더 ms). 임시 파일은 바로 지운다(오래 띄워 둬도 쌓이지 않게)"""
    cfg, work = tmp / f"{i}.json", tmp / str(i)
    cfg.write_text(json.dumps(inp), encoding="utf-8")
    try:
        try:
            proc.stdin.write((json.dumps({"config": str(cfg), "out": str(work)}) + "\n").encode())
            proc.stdin.flush()
        except OSError:  # 깨진 파이프: Blender가 이미 끝남
            msg = None
        else:
            msg = next((m for m in got if "done" in m or "error" in m), None)
        if msg is None:
            proc.wait()  # 거둔 뒤 알린다(--serve가 poll로 보고 끝나게)
            fail(1, "Blender가 끝났습니다")
        if "error" in msg:
            fail(1, f"Blender 렌더 실패: {msg['error']}")
        return np.load(work / "zbuf.npy"), msg["ms"]["render"]
    finally:
        cfg.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


def once(a) -> int:
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:  # JSON 오류도 ValueError
        fail(2, f"입력 오류: {e}")
    inp, clipped = parse(cfg)
    bg = background(inp["background"]) if inp["background"] else None  # Blender를 띄우기 전에 배경 오류를 낸다
    exe, blend, threads = tools(a, cfg)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    emit({"progress": 0.1, "msg": "입력 읽음"})
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as errf:
        cfg_path = Path(tmp) / "in.json"
        cfg_path.write_text(json.dumps(inp), encoding="utf-8")
        t = time.perf_counter()
        proc = start_blender(exe, blend, threads, [str(cfg_path), tmp], errf)
        proc.stdin.close()
        info = {}
        for msg in lines(proc):
            if "progress" in msg:
                emit({"progress": msg["progress"], "msg": msg["msg"]})
                info.setdefault("setup", msg.get("ms"))
        if proc.wait():
            errf.seek(0)
            print(errf.read().decode("utf-8", "replace")[-4000:], file=sys.stderr)
            fail(2 if proc.returncode == 2 else 1, f"Blender 실패(종료 코드 {proc.returncode})")
        blender_ms = round((time.perf_counter() - t) * 1000)
        rinfo = json.loads((Path(tmp) / "render.json").read_text(encoding="utf-8"))
        zbuf = np.load(Path(tmp) / "zbuf.npy")
    res, imgs = draw(inp, clipped, zbuf, bg, {"blender_process": blender_ms, "setup": info.get("setup"),
                                              "render": rinfo["ms"]["render"]})
    write(out, res, imgs, T0)
    return 0


def request(line: str) -> tuple:
    """띄워 둔 채 한 줄 -> (입력, clipped, 출력 폴더, 끌기 또는 None). 틀리면 SystemExit(msg)"""
    try:
        req = json.loads(line)
        raw, out, drag = req["input"], Path(req["out"]), req.get("drag")
    except (ValueError, KeyError, TypeError) as e:
        fail(2, f"입력 오류: {e!r}")
    inp, clipped = parse(raw)
    if drag is not None:
        at = drag.get("place") if isinstance(drag, dict) else None
        if not (isinstance(drag, dict) and set(drag) - {"place"} == {"point", "xy"} and isinstance(drag["xy"], list)
                and len(drag["xy"]) == 2 and all(kin._num(v) for v in drag["xy"])
                and (at is None or isinstance(at, dict) and set(at) == {"k", "t"} and kin._num(at["k"]) and at["k"] > 0
                     and isinstance(at["t"], list) and len(at["t"]) == 2 and all(kin._num(v) for v in at["t"]))):
            fail(2, "입력 오류: drag는 {point, xy: [x, y], place: {k, t: [tx, ty]}(생략 가능)}")
        try:
            inp["joints"], err = kin.drag(inp, drag["point"], drag["xy"])
        except ValueError as e:
            fail(2, f"입력 오류: {e}")
        drag = {"point": drag["point"], "xy": drag["xy"], "err": round(err, 2), "place": at}
    return inp, clipped, out, drag


def serve(a) -> int:
    """Blender를 한 번 띄워 둔 채 한 줄씩 받아 그린다. 그 줄의 입력 · 렌더 오류는 {"error"}만 내고 다음 줄을 받는다"""
    exe, blend, threads = tools(a, {})
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as errf:
        proc = start_blender(exe, blend, threads, ["--serve"], errf)
        got = lines(proc)
        first = next(got, None)
        if first is None:
            errf.seek(0)
            print(errf.read().decode("utf-8", "replace")[-4000:], file=sys.stderr)
            fail(1, f"Blender 실패(종료 코드 {proc.wait()})")
        emit(first | {"msg": "준비"})
        for i, line in enumerate(sys.stdin):
            if not line.strip():
                continue
            t = time.perf_counter()
            try:
                inp, clipped, out, drag = request(line)
                bg = background(inp["background"]) if inp["background"] else None
                out.mkdir(parents=True, exist_ok=True)
                zbuf, ms = depth_of(proc, got, Path(tmp), i, inp)
                res, imgs = draw(inp, clipped, zbuf, bg, {"render": ms}, drag and drag.pop("place"))
            except SystemExit as e:
                emit({"error": getattr(e, "msg", "입력 오류")})
                if proc.poll() is not None:  # Blender가 죽었으면 끝낸다(상황판이 다음 요청에 다시 띄움)
                    return 1
                continue
            if drag:
                res["dragged"] = drag
            write(out, res, imgs, t)
        proc.stdin.close()
        return 1 if proc.wait() else 0


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stdin.reconfigure(encoding="utf-8")  # --serve 줄(PC 기본 인코딩이 cp949여도 한글 경로가 깨지지 않게)
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--out")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--blender")
    ap.add_argument("--blend")
    ap.add_argument("--threads", type=int)
    a = ap.parse_args()
    if a.serve:
        return serve(a)
    if not (a.config and a.out):
        fail(2, "--config와 --out이 필요합니다(또는 --serve)")
    return once(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
