"""시험 도우미: 도구 파이썬(numpy · cv2)으로 돌며 render_preview.py 결과를 mann3d 직접 호출 · 기존 틀 해석과 견주고
IoU · 관절 점을 재 JSON 한 줄로 낸다(상황판 시험 가상환경에는 numpy가 없다)

사용: <도구 파이썬> m3d_check.py <기존 코드 폴더> <도구 out 폴더> <결과 JSON 파일>
기존 코드(mann3d.py · mk_jobs.py)는 저장소에 없는 별도 생성 코드(docs/pose3d.md 4절)
"""
import ast
import json
import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # numpy · cv2보다 먼저: pyc를 쓰지 않는다(기존 코드는 import 없이 바이트로 실행)

import cv2  # noqa: E402
import numpy as np  # noqa: E402


def read(path: Path) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)


def outside(pts: list, mask: np.ndarray) -> int:
    """화소 가운데가 정수인 좌표의 점 중 마스크를 1px 넓힌 자리 밖에 있는 수"""
    big = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    h, w = big.shape
    return sum(not (0 <= round(y) < h and 0 <= round(x) < w and big[round(y), round(x)]) for x, y in pts)


def iou(a: list, b: list) -> float:
    inter = max(min(a[2], b[2]) - max(a[0], b[0]), 0) * max(min(a[3], b[3]) - max(a[1], b[1]), 0)
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def interpret(src: Path, preset: str, seed: int) -> dict:
    """도구와 따로 하는 기존 틀 해석: mk_jobs.py의 틀 정의 · pick_tpl_tgt만 골라 random.Random(seed)로 부른다"""
    path, names = src / "mk_jobs.py", {"TGT", "TGT8", "TGT_SIDE", "TGT_ARM1", "TGT_ARM2", "pick_tpl_tgt"}
    body = [s for s in ast.parse(path.read_bytes()).body if getattr(s, "name", None) in names
            or isinstance(s, ast.Assign) and getattr(s.targets[0], "id", None) in names]
    ns = {"sp": {"tgt": [preset], "m3d": True}, "rng": random.Random(seed)}
    exec(compile(ast.Module(body, []), str(path), "exec"), ns)
    return json.loads(json.dumps(ns["pick_tpl_tgt"](0)))


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    res = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    path = src / "mann3d.py"
    m3d = {"__name__": "mann3d"}
    exec(compile(path.read_bytes(), str(path), "exec"), m3d)
    r = m3d["render"](res["tpl"], res["seed"], res["n"], ground=0.0, ctrl="depth")
    mask, mask_bg = read(out / "mask.png"), read(out / "mask_bg.png") > 0
    vis = [i for i, s in enumerate(res["sc"]) if s > 0]
    ys, xs = np.nonzero(mask_bg)
    (my, mx), b = np.nonzero(mask), res["box_bg"]
    lo, hi = np.array([mx.min(), my.min()]), np.array([mx.max(), my.max()]) + 1  # mask.png 상자(화소 경계 좌표)
    k = np.array([b[2] - b[0], b[3] - b[1]]) / (hi - lo)  # 배율을 축마다 그 축 상자로: box_bg 반올림 영향이 0.05px 안
    # 기대 kp_bg: mask.png 상자의 (가운데, 아래 끝)을 box_bg의 (가운데, 아래)로 옮긴다. 관절은 화소 가운데가 정수라 ±0.5
    exp = k * (r["kp"] + 0.5 - ((lo[0] + hi[0]) / 2, hi[1])) + ((b[0] + b[2]) / 2, b[3]) - 0.5
    print(json.dumps({
        "depth_same": bool(np.array_equal(read(out / "depth.png"), r["depth"])),
        "mask_same": bool(np.array_equal(mask, r["mask"].astype(np.uint8) * 255)),
        "kp_diff": float(np.abs(np.array(res["kp"]) - r["kp"]).max()),
        "sc_same": r["sc"].tolist() == res["sc"],
        "tag_same": m3d["tag"](r["info"]) == res["tag"],
        "info_same": json.loads(json.dumps(r["info"])) == res["info"],
        "tpl_same": interpret(src, res["preset"], res["seed"]) == res["tpl"],  # 보기 칸이 빈 실행에서만 뜻이 있음
        "kp_out": outside([res["kp"][i] for i in vis], mask > 0),
        "kp_bg_out": outside([res["kp_bg"][i] for i in vis], mask_bg),
        "kp_bg_err": float(np.abs(exp - res["kp_bg"])[vis].max()),
        "mask_bg_px": len(xs),
        "iou": iou([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], res["box_bg"]) if len(xs) else None,
    }))


if __name__ == "__main__":
    main()
