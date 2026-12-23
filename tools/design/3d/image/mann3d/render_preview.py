"""3D 미리보기 도구(조각 6): 외부 생성 코드의 관절 틀(mk_jobs.py)을 그 렌더러(mann3d.py)로 그려 배경 위에 놓는다.
두 파일은 이 저장소에 없는 별도 코드다(config m3d_src 폴더, 비우면 이 도구가 등록되지 않음). 아래 글 · 문구의 '기존 코드'가 이것

규약(조각 5): <실행기> render_preview.py --config <작업>/job.json --out <작업>/out. 단독 실행도 같은 job.json(m3d_src를 넣음)
job.json(pose_config.json, 평평한 칸): preset · seed · n · pitch · dist · head(null = 비움) · background(절대 경로 또는 null) ·
  x · y · size · 팔다리 8칸(arm · elbow · leg · knee × _l · _r, null = 비움) · prone(틀대로 · 등대고 · 엎드림) ·
  m3d_src(기존 코드 폴더, 실행기가 넣는 고정 칸). 기본값은 등록표에만 있고 여기서는 그대로 읽는다
내는 것: out/에 preview · depth · mask · mask_bg · skeleton(png), stdout에 진행 줄 3개와 결과 줄
  결과의 values = 실제로 쓴 팔다리 · 누운 면(모로 틀은 null) · ignored = 모로 틀이 무시한 칸 · warnings = 금지 자세 경고 ·
  views = 모로 틀의 기존 시점 목록(머리 각도 · 내려다보는 각, 아니면 null)
종료 코드: 0 성공 / 1 기존 코드 구조가 바뀜 · 렌더 중 예외(트레이스백은 stderr. 칸 형 · 범위 검사는 조각 5가 하므로
  단독 실행에서 틀린 칸은 예외가 날 때만 1) / 2 기존 코드 파일 없음 · 모르는 틀 · 배경 파일을 못 읽음 ·
  배경이 PNG · JPEG · WebP가 아니거나 못 풂(화소 상한 포함) · 사람 상자가 배경보다 큼
기존 코드는 고치지도 import하지도 않고 그 자리에서 바이트로 읽어 실행한다(sha256 = 실제로 실행한 바이트)
"""
import argparse
import ast
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
import traceback
from pathlib import Path

T0 = time.perf_counter()
sys.dont_write_bytecode = True  # numpy · cv2보다 먼저: 격리가 꺼진 PC 시험에서도 pyc를 쓰지 않는다
os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(4096 * 4096)  # 배경 그림 폭탄: cv2를 불러오기 전에 정해야 듣는다

import cv2  # noqa: E402
import numpy as np  # noqa: E402

cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)  # GPU(OpenCL)를 건드리지 않는다. CUDA는 실행기가 CUDA_VISIBLE_DEVICES=""

PICK = ("TGT", "TGT8", "TGT_SIDE", "TGT_ARM1", "TGT_ARM2", "pick_tpl_tgt",  # mk_jobs.py에서 골라 실행할 정의
        "SIDE_VIEWS", "SIDE2_VIEWS", "SIDE3_VIEWS")  # 모로 틀의 시점 목록(views)
# 조각 7 칸: (칸 이름 앞부분, 틀의 목록, [각도, 굽힘] 중 자리). 뒤에 _l · _r = 사람의 왼 · 오른(COCO 관절 이름과 같음)
PARTS = (("arm", "arms", 0), ("elbow", "arms", 1), ("leg", "legs", 0), ("knee", "legs", 1))
PRONE = {"등대고": False, "엎드림": True}  # 틀대로 = 틀 해석(시드)이 정함
MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")  # PNG · JPEG(WebP는 RIFF....WEBP)
BONES = ((15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11), (6, 12), (5, 6), (5, 7), (6, 8), (7, 9), (8, 10),
         (1, 2), (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6))  # COCO 17점 뼈대


def emit(obj: dict) -> None:
    """stdout JSON 한 줄: ASCII 이스케이프 · 줄마다 flush(PYTHONUNBUFFERED에 기대지 않음)"""
    print(json.dumps(obj, allow_nan=False), flush=True)


def fail(code: int, msg: str):
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def broken():
    """조용히 다른 틀을 쓰지 않고 종료 1. 문구는 트레이스백 뒤(stderr 끝 4000자에 남게)"""
    traceback.print_exc()
    fail(1, "기존 코드 구조가 바뀜: mann3d.py · mk_jobs.py를 읽거나 틀을 풀지 못했습니다")


def load(src: Path) -> tuple:
    """두 파일을 한 번씩 바이트로 읽어 sha256을 내고 같은 바이트를 실행한다(import · pyc 없음).
    mk_jobs.py는 맨 위에서 인자 · pool.json 읽기 · 폴더 만들기 · 쓰기를 하므로 모듈로 실행하지 않고 정의만 골라 실행한다"""
    paths = src / "mann3d.py", src / "mk_jobs.py"
    m_src, j_src = (p.read_bytes() for p in paths)
    sha = {p.name: hashlib.sha256(b).hexdigest() for p, b in zip(paths, (m_src, j_src))}
    m3d = {"__name__": "mann3d"}  # 맨 아래 자체 확인은 돌지 않는다
    exec(compile(m_src, str(paths[0]), "exec"), m3d)
    tree = ast.parse(j_src, str(paths[1]))
    body = [s for s in tree.body
            if isinstance(s, ast.FunctionDef) and s.name in PICK
            or isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
            and s.targets[0].id in PICK]
    missing = set(PICK) - {s.name if isinstance(s, ast.FunctionDef) else s.targets[0].id for s in body}
    if missing:
        raise LookupError(f"mk_jobs.py에 없는 정의: {sorted(missing)}")
    # 고르지 않은 맨 위 문장(함수 정의 밖)이 틀 이름을 쓰면 멈춘다: TGT8[...] = … · .update(…)를 건너뛰면 다른 틀이 된다
    used = {n.id for s in tree.body if s not in body and not isinstance(s, ast.FunctionDef)
            for n in ast.walk(s) if isinstance(n, ast.Name)} & (set(PICK) - {"pick_tpl_tgt"})
    if used:
        raise LookupError(f"mk_jobs.py 맨 위의 다른 문장이 틀 이름을 씀: {sorted(used)}")
    jobs = {"__name__": "mk_jobs"}
    exec(compile(ast.Module(body, []), str(paths[1]), "exec"), jobs)
    return sha, m3d["render"], m3d["tag"], jobs


def commit(src: Path) -> str | None:
    """기존 코드 폴더의 커밋. git이 없음 · 저장소 아님 · 5초 넘음 · 실패면 None(작업 트리 변경은 sha256이 가린다)"""
    try:  # 문구(stderr)는 버린다: 한글 git 문구를 로캘 인코딩으로 풀다 죽지 않게
        p = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    head = p.stdout.decode("ascii", "replace").strip()
    return head if p.returncode == 0 and head else None


def interpret(jobs: dict, preset: str, seed: int) -> dict:
    """외부 코드의 틀 해석 그대로(팔다리 각 · 굽힘 방향 · 누운 면 · mann3d 칸 복사)"""
    jobs["sp"], jobs["rng"] = {"tgt": [preset], "m3d": True}, random.Random(seed)
    return jobs["pick_tpl_tgt"](0)


def limbs(tpl: dict, cfg: dict, render, seed: int) -> tuple:
    """조각 7 칸(팔다리 8 · prone)을 틀에 덮어쓰고 (values = 실제로 쓴 9칸, ignored = 무시한 칸 이름)을 낸다.
    모로 틀(build_side)은 arms · legs · prone을 읽지 않아 바꾸지 않고 받은 이름만 ignored로(values None).
    칸이 하나라도 정해지면 nolift(무작위 무릎 세움 없음). 값은 틀 해석과 같은 [v, v] 꼴이라 mann3d가 난수를 뽑는 횟수가 같다"""
    given = [f"{part}_{side}" for part, _, _ in PARTS for side in "lr" if cfg.get(f"{part}_{side}") is not None]
    given += ["prone"] * (cfg.get("prone") in PRONE)
    if tpl.get("onside"):
        return None, given
    if given:
        tpl["prone"], tpl["nolift"] = PRONE.get(cfg.get("prone"), tpl["prone"]), True
    # 좌우 바꿈(mann3d build의 sw)은 시드로만 정해진다: 엿보기 틀(팔 10 · 20도)의 info로 알아낸다(그리지 않음).
    # info arms = [몸 틀 -x 쪽, +x 쪽], -x 쪽은 sw면 틀 arms의 둘째 칸. 사람 왼쪽 = 엎드리면 +x 쪽 · 아니면 -x 쪽(mann3d lf)
    peek = dict(tpl, arms=[[[10, 10], [0, 0]], [[20, 20], [0, 0]]], legs=[[[1, 1], [0, 0]], [[2, 2], [0, 0]]])
    sw = render(peek, seed, 64, only_info=True)["arms"][0] != 10
    left = int(sw) if not tpl["prone"] else 1 - int(sw)
    values = {}
    for side, i in (("l", left), ("r", 1 - left)):
        for part, limb, j in PARTS:
            key = f"{part}_{side}"
            if cfg.get(key) is not None:
                tpl[limb][i][j] = [cfg[key]] * 2
            values[key] = tpl[limb][i][j][0]
    return values | {"prone": "엎드림" if tpl["prone"] else "등대고"}, []


def warn(v: dict | None) -> list:
    """금지 자세 경고(막지 않음). 규칙 두 가지:
    엎드림은 다리를 모음(벌림 12도 이하) · 두 팔(60 ~ 120도)과 두 다리를 같이 벌리지 않음. 모로 틀(values None)은 보지 않는다"""
    if v is None:
        return []
    legs, out = (v["leg_l"], v["leg_r"]), []
    if v["prone"] == "엎드림" and max(legs) > 12:
        out.append("엎드림인데 다리 벌림이 12도를 넘습니다(엎드림은 다리를 모읍니다)")
    if min(legs) > 12 and all(60 <= v[k] <= 120 for k in ("arm_l", "arm_r")):
        out.append("두 팔을 옆으로 뻗고 두 다리도 벌렸습니다(새 大자 꼴. 예외는 등 대고 납작한 大자뿐)")
    return out


def views(tpl: dict, jobs: dict) -> list | None:
    """모로 틀의 기존 시점 목록(pick_tpl_tgt의 고르기와 같음: views3 · views6 · 그 밖)을 가운데 값으로. 아니면 None.
    항목 (화면 각 lo, hi, 머리 좌우 부호, 원근 구간) -> 머리 각도 180 ∓ 가운데 · 내려다보는 각 asin(원근 가운데)"""
    if not tpl.get("onside"):
        return None
    table = jobs["SIDE3_VIEWS" if tpl.get("views3") else "SIDE2_VIEWS" if tpl.get("views6") else "SIDE_VIEWS"]
    return [{"head": 180 - sg * (lo + hi) / 2, "pitch": round(math.degrees(math.asin(sum(pf) / 2)), 1)}
            for lo, hi, sg, pf in table]


def look(tpl: dict, pitch, dist, head) -> None:
    """보기 칸 덮어쓰기(None이면 틀 범위 · 시드). 값도 [v, v] 범위로 넘겨 mann3d가 난수를 뽑는 횟수가 같다"""
    if pitch is not None:
        tpl["pfq"] = [math.sin(math.radians(pitch))] * 2
    if dist is not None:
        tpl["dist"] = [dist] * 2
    if head is not None:  # ang_img는 늘 목록(수 0은 mann3d가 버림) · theta [1, 1](0이면 ang_sign이 무시됨)
        tpl.update(ang_img=[abs(180 - head)] * 2, ang_sign=1 if head <= 180 else -1, theta=[1, 1])


def background(path) -> np.ndarray:
    """첫 바이트가 PNG · JPEG · WebP일 때만 cv2로 푼다(올린 파일을 모든 해독기로 풀지 않음). 없으면 회색(110) 1280×720"""
    if path is None:
        return np.full((720, 1280, 3), 110, np.uint8)
    try:
        data = Path(path).read_bytes()
    except OSError:  # 없음 · 폴더 · 권한. 문구에 경로를 넣지 않는다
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


def place(r: dict, bg: np.ndarray, x: float, y: float, size: float) -> tuple:
    """투영 상자 = 실루엣 상자(wu · hu, 선 키 = 1)를 선 키 S = size × 배경 높이로 배경에 놓은 상자(아래 가운데 = x · y).
    실루엣 · 관절은 마스크 상자의 (가운데, 아래 끝)을 그 점으로 옮기는 같은 변환을 탄다"""
    H, W = bg.shape[:2]
    S = size * H
    bw, bh = S * r["wu"], S * r["hu"]
    if bw > W or bh > H:
        fail(2, "사람 상자가 배경보다 큽니다(size를 줄이거나 큰 배경)")
    X, Y = min(max(x * W, bw / 2), W - bw / 2), min(max(y * H, bh), H)  # 배경 밖이면 안으로 민다
    ys, xs = np.nonzero(r["mask"])
    k = bw / (xs.max() - xs.min() + 1)  # 배율 = S × wu ÷ 마스크 가로(px)
    # 상자는 화소 경계 좌표(화소 i = [i, i + 1)), mann3d 관절 · warpAffine은 화소 가운데가 정수라 이동 값에 0.5k - 0.5
    tx = X - k * (xs.min() + xs.max() + 1) / 2 + 0.5 * k - 0.5
    ty = Y - k * (ys.max() + 1) + 0.5 * k - 0.5
    mask_bg = cv2.warpAffine(r["mask"].astype(np.uint8) * 255, np.float64([[k, 0, tx], [0, k, ty]]), (W, H),
                             flags=cv2.INTER_LINEAR) >= 128
    kp_bg = r["kp"].astype(float) * k + (tx, ty)
    box = [round(v, 1) for v in (X - bw / 2, Y - bh, X + bw / 2, Y)]
    iou = None  # 작은 사람은 붙인 실루엣이 0화소일 수 있다: null · 종료 0
    if mask_bg.any():
        my, mx = np.nonzero(mask_bg)
        m = int(mx.min()), int(my.min()), int(mx.max()) + 1, int(my.max()) + 1
        inter = max(min(box[2], m[2]) - max(box[0], m[0]), 0) * max(min(box[3], m[3]) - max(box[1], m[1]), 0)
        iou = round(inter / ((box[2] - box[0]) * (box[3] - box[1]) + (m[2] - m[0]) * (m[3] - m[1]) - inter), 4)
    return mask_bg, kp_bg, {"box_bg": box, "iou": iou, "bg_size": [W, H], "placed": [round(X / W, 4), round(Y / H, 4)],
                            "moved": (X, Y) != (x * W, y * H)}


def skeleton(img: np.ndarray, kp, sc) -> np.ndarray:
    """뼈대 선(흰색) · 관절 점(빨강, sc > 0만)"""
    pts = [(round(float(px)), round(float(py))) for px, py in kp]
    for a, b in BONES:
        if sc[a] > 0 and sc[b] > 0:
            cv2.line(img, pts[a], pts[b], (255, 255, 255), 2)
    for p, s in zip(pts, sc):
        if s > 0:
            cv2.circle(img, p, 3, (0, 0, 255), -1)
    return img


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")  # PC 파이프 기본 인코딩 대비
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg, out = json.loads(Path(a.config).read_text(encoding="utf-8")), Path(a.out)
    src = Path(cfg["m3d_src"])
    if not ((src / "mann3d.py").is_file() and (src / "mk_jobs.py").is_file()):
        fail(2, "기존 코드 파일이 없습니다: m3d_src 폴더에 mann3d.py · mk_jobs.py가 있어야 합니다")
    try:
        sha, render, tag, jobs = load(src)
    except (Exception, SystemExit):  # noqa: BLE001  고를 이름이 없거나 실행 중 예외(맨 위 exit도: 결과 줄 없는 종료 0을 막음)
        broken()
    emit({"progress": 0.2, "msg": "틀 읽음"})
    preset, seed, n = cfg["preset"], cfg["seed"], cfg["n"]
    if preset not in jobs["TGT8"]:
        fail(2, "모르는 틀입니다. 있는 틀: " + " · ".join(jobs["TGT8"]))
    try:
        tpl = interpret(jobs, preset, seed)
        side_views = views(tpl, jobs)
    except (Exception, SystemExit):  # noqa: BLE001
        broken()
    values, ignored = limbs(tpl, cfg, render, seed)  # 틀 해석 바로 뒤, 보기 칸 앞
    look(tpl, cfg.get("pitch"), cfg.get("dist"), cfg.get("head"))
    bg = background(cfg.get("background"))
    t = time.perf_counter()
    r = render(tpl, seed, n, ground=0.0, ctrl="depth")
    ms = round((time.perf_counter() - t) * 1000)
    emit({"progress": 0.7, "msg": "렌더 끝"})
    mask_bg, kp_bg, placed = place(r, bg, cfg["x"], cfg["y"], cfg["size"])
    emit({"progress": 0.9, "msg": "붙이기 끝"})
    prev = bg.copy()
    prev[mask_bg] = ((prev[mask_bg].astype(np.uint16) + (255, 128, 0)) // 2).astype(np.uint8)  # 실루엣 반투명 50%
    skeleton(prev, kp_bg, r["sc"])
    x0, y0, x1, y1 = (round(v) for v in placed["box_bg"])
    cv2.rectangle(prev, (x0, y0), (x1 - 1, y1 - 1), (0, 255, 0), 1)  # 투영 상자. 그림자 · 글자 없음
    for name, img in (("preview.png", prev), ("depth.png", r["depth"]), ("mask.png", r["mask"].astype(np.uint8) * 255),
                      ("mask_bg.png", mask_bg.astype(np.uint8) * 255),
                      ("skeleton.png", skeleton(np.zeros((n, n, 3), np.uint8), r["kp"], r["sc"]))):
        done, buf = cv2.imencode(".png", img)  # imwrite는 윈도우 한글 경로에서 실패한다
        if not done:
            raise RuntimeError(f"{name}을 PNG로 만들지 못함")
        (out / name).write_bytes(buf.tobytes())
    emit({"result": {
        "preset": preset, "seed": seed, "n": n, "tpl": tpl, "info": r["info"], "tag": tag(r["info"]),
        "dir_text": r["dir_text"], "wu": r["wu"], "hu": r["hu"], "kp": np.round(r["kp"].astype(float), 2).tolist(),
        "sc": r["sc"].tolist(), "kp_bg": np.round(kp_bg, 2).tolist(), **placed,
        "values": values, "ignored": ignored, "warnings": warn(values), "views": side_views,
        "code": {"commit": commit(src), "sha256": sha},
        "env": {"python": platform.python_version(), "numpy": np.__version__, "cv2": cv2.__version__},
        "ms": {"render": ms, "total": round((time.perf_counter() - T0) * 1000)}}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
