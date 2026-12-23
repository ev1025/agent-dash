"""테스트용 가짜 새 엔진: tools/design/3d/image/blender/run.py(한 장 · --serve)와 batch.py(묶음)의 겉모양만(numpy · Blender 없이)

- 한 장: fake_body.py --config <job.json> --out <폴더> / 묶음: job.json에 heads가 있으면
- 띄워 둔 채: fake_body.py --serve --blender <exe> --blend <.blend> --threads N(한 줄 = {input, out, drag?})
동작은 모델 파일(job.json hbm_blend 또는 --blend) 옆 ctl.json으로 정한다(요청마다 다시 읽음, 없으면 기본값)
- delay: 그리기 전 쉬는 초 · error: 그 줄을 {"error": 글}로 · die: 그 줄에서 종료 3 · start_fail: 준비 줄 전에 종료 4 ·
  error_then_die: 그 줄을 {"error": 글}로 낸 뒤 1초 쉬고 종료 1(run.py가 Blender가 죽은 줄 뒤 끝나는 차례) ·
  bad_image: preview.png 첫 바이트가 그림이 아님 · rc: 한 장 · 묶음을 그 종료 코드로(결과 없음)
띄울 때마다 같은 폴더 starts.jsonl에 {pid, argv, env, cwd} 한 줄(bwrap 안에서는 그 폴더에 쓰지 못해 남기지 않음)
결과: kp · kp_bg(17점 [x, y, 보임]) · kp_names · kp3 · camera · box_bg · bg_size · place · placed · moved · values · joints(사슬 관절 xy) ·
  drag · pid · n
- 배경이 있으면 bg_size 1280 × 720 · place k 2 · t [10, 20], 없으면 n × n · k 1 · t [0, 0](끌기 좌표 바꾸기 시험)
- values = 받은 칸(n 빼고, 배경은 파일 이름), 비운 관절 칸은 10. 끌기: dragged = {point, xy, err 0}, 그 점 사슬의 첫 칸 =
  round(xy[0] / 10, 2)를 그 칸 범위로 자른 값, place = 받은 끌기 place(끌기 전 자리)
묶음 manifest: posture · seed · n · background(이름) · bg_size · cls(누움 1, 그 밖 0) · conditions · scale · variants(name · head · pitch ·
  dist · box_bg · place). 상자 파일 첫 칸 = cls
"""
import contextlib
import argparse
import json
import os
import struct
import sys
import time
import zlib
from pathlib import Path

SHOWN = ("posture", "seed", "pitch", "dist", "head", "background", "x", "y", "size")
CHAIN = {"right_wrist": ["shoulder_r", "elbow_r"], "left_knee": ["hip_l"]}
FIRST = {"right_wrist": "shoulder_r_0", "left_knee": "hip_l_0"}
LIMITS = {"shoulder_r_0": (-60, 180), "hip_l_0": (-30, 125)}  # 위 칸의 범위(kin.LIMITS와 같음)
KINDS = ("preview", "depth", "mask", "skeleton")
CLS = {"lying_back": 1, "lying_front": 1, "lying_side_l": 1, "lying_side": 1}  # batch.py CLS와 같음
COND = ("weather", "time", "camera", "clothes", "gender")  # render_batch.COND와 같음(조건 5칸, 받은 칸만 manifest에)
KP_NAMES = ("nose", "left_eye", "right_eye", "left_ear", "right_ear", "left_shoulder", "right_shoulder", "left_elbow",
            "right_elbow", "left_wrist", "right_wrist", "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle",
            "right_ankle")  # kin.KP_NAMES와 같음(시험이 실제 결과 body_kp.json과 대조)


def png(w: int, h: int, gray: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes([gray]) * w) * h)) + chunk(b"IEND", b""))


def say(obj: dict) -> None:
    print(json.dumps(obj), flush=True)


def control(blend: str) -> dict:
    path = Path(blend).parent / "ctl.json"
    return json.loads(path.read_bytes()) if path.is_file() else {}


def draw(cfg: dict, ctl: dict, out: Path, drag: dict | None = None) -> dict:
    time.sleep(float(ctl.get("delay", 0)))
    out.mkdir(parents=True, exist_ok=True)
    n = cfg.get("n") or 512
    values = {k: cfg.get(k) for k in SHOWN} | {k: 10 if v is None else v for k, v in cfg.items()
                                               if k not in SHOWN and k != "n"}
    bg = cfg.get("background") is not None
    values["background"] = os.path.basename(cfg["background"]) if bg else None  # 결과에 서버 경로를 넣지 않음(run.py와 같음)
    k, t = (2.0, [10.0, 20.0]) if bg else (1.0, [0.0, 0.0])
    if drag and drag.get("place"):
        k, t = drag["place"]["k"], drag["place"]["t"]
    res = {"engine": {"name": "fake"}, "n": n, "pid": os.getpid(), "values": values, "drag": CHAIN,
           "kp": [[100 + i, 200 - 2 * i, 2] for i in range(17)], "box": [100, 200, 200, 400],
           "box_bg": [10.0, 20.0, 110.0, 220.0], "kp_bg": [[(100 + i) * k + t[0], (200 - 2 * i) * k + t[1], 2] for i in range(17)],
           "bg_size": [1280, 720] if bg else [n, n], "place": {"k": k, "t": t}, "placed": [cfg["x"], cfg["y"]] if bg else None,
           "moved": False, "iou": None, "kp_names": list(KP_NAMES), "kp3": [[0.01 * i, 0.0, 1.5 - 0.08 * i] for i in range(17)],
           "camera": {"f": n, "c": n / 2, "dist_m": values["dist"]},  # 화면(pose.js live)이 다시 투영하는 칸
           "joints": {j: {"angle": values.get(j), "range": [0, 150], "xy": [100.0 + 10 * i, 150.0]}
                      for i, j in enumerate(dict.fromkeys(["elbow_r", *(j for c in CHAIN.values() for j in c)]))}}
    if drag:
        lo, hi = LIMITS[FIRST[drag["point"]]]
        res["values"][FIRST[drag["point"]]] = min(max(round(drag["xy"][0] / 10, 2), lo), hi)
        res["dragged"] = {"point": drag["point"], "xy": drag["xy"], "err": 0.0}
    (out / "preview.png").write_bytes(b"<svg onload=alert(1)>" if ctl.get("bad_image") else png(16, 9, 120))
    for kind in KINDS[1:]:
        (out / f"{kind}.png").write_bytes(png(8, 8, 200))
    (out / "result.json").write_text(json.dumps(res), encoding="utf-8")
    return res


def serve(a) -> int:
    folder = Path(a.blend).parent
    with contextlib.suppress(OSError), open(folder / "starts.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"pid": os.getpid(), "argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd()}) + "\n")
    if control(a.blend).get("start_fail"):
        print("fake_body: 시작 실패 흉내", file=sys.stderr)
        return 4
    say({"progress": 0.3, "msg": "준비"})
    for line in sys.stdin:
        req, ctl = json.loads(line), control(a.blend)
        if ctl.get("die"):
            print("fake_body: 죽음 흉내", file=sys.stderr, flush=True)
            return 3
        if ctl.get("error"):
            time.sleep(float(ctl.get("delay", 0)))
            say({"error": ctl["error"]})
            continue
        if ctl.get("error_then_die"):
            say({"error": ctl["error_then_die"]})
            time.sleep(1)
            return 1
        say({"result": draw(req["input"], ctl, Path(req["out"]), req.get("drag"))})
    return 0


def batch(cfg: dict, out: Path) -> dict:
    spread = {k: [cfg[f"{k}_from"] + i * cfg[f"{k}_step"] for i in range(cfg[f"{k}_n"])] for k in ("pitch", "dist")}
    spread["head"] = sorted(float(h) for h in cfg["heads"])
    variants = [(h, p, d) for h in spread["head"] for p in spread["pitch"] for d in spread["dist"]]
    for k in (*KINDS, "box"):
        (out / k).mkdir()
    bg, cls, rows = cfg.get("background"), CLS.get(cfg["posture"], 0), []
    place = {"k": 2.0, "t": [10.0, 20.0]} if bg else {"k": 1.0, "t": [0.0, 0.0]}
    for i, (h, p, d) in enumerate(variants, 1):
        name = f"v{i:03d}_h{round(h)}_p{round(p)}_d{round(d * 10)}"
        for k in KINDS:
            (out / k / f"{name}.png").write_bytes(png(8, 8, 200))
        (out / "box" / f"{name}.txt").write_bytes(f"{cls} 0.500000 0.700000 0.300000 0.100000\n".encode())
        rows.append({"name": name, "head": h, "pitch": p, "dist": d, "box_bg": [10.0 + i, 20.0, 110.0 + i, 220.0],
                     "place": place})
        say({"progress": i / len(variants), "msg": f"{i}/{len(variants)}"})
    (out / "manifest.json").write_bytes(json.dumps({
        "posture": cfg["posture"], "seed": cfg["seed"], "n": cfg["n"], "background": os.path.basename(bg) if bg else None,
        "bg_size": [1280, 720] if bg else [cfg["n"], cfg["n"]], "cls": cls,
        "conditions": {k: cfg[k] for k in COND if k in cfg}, "scale": cfg.get("scale", 1), "variants": rows},
        ensure_ascii=False).encode())
    (out / "sheet.png").write_bytes(png(48, 32, 90))
    return {"count": len(rows), "files": {k: len(rows) for k in (*KINDS, "box")}, "ignored": [], "warnings": []}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--out")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--blender")
    ap.add_argument("--blend")
    ap.add_argument("--threads", type=int)
    a = ap.parse_args()
    sys.stderr.reconfigure(encoding="utf-8")  # PC 파이프 기본 인코딩 대비
    sys.stdin.reconfigure(encoding="utf-8")
    if a.serve:
        return serve(a)
    cfg, out = json.loads(Path(a.config).read_bytes()), Path(a.out)
    ctl = control(cfg.pop("hbm_blend"))
    if ctl.get("rc"):
        print("fake_body: 실패 흉내", file=sys.stderr)
        return ctl["rc"]
    for k in ("blender_exe", "threads"):
        cfg.pop(k)
    say({"result": batch(cfg, out) if "heads" in cfg else draw(cfg, ctl, out)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
