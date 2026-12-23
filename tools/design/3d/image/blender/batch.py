"""엔진 나 묶음(조각 8 배치 가이드): 확정 자세 하나를 고른 몸 방향 × 내려다보는 각 · 거리 격자로 그린다(Blender는 한 번만 띄움)

규약(조각 5): python batch.py --config <작업>/job.json --out <작업>/out
job.json: 상황판 등록표 body_batch 칸(body_preview 칸에서 head · pitch · dist를 빼고 몸 방향 목록 heads(글자 "0" ~ "359")
  와 격자 6칸(pitch · dist × _from · _step · _n), 생성 조건 5칸(rb.COND, 글자 목록), 키 비율 scale(렌더에는 안 쓰고
  manifest.json conditions · scale로 넘김)을 더함) + 고정 칸 blender_exe · hbm_blend · threads. 펼친 값 = 시작 + i × 간격(i <
  개수), 장 수 = 몸 방향 수 × 두 개수(1 ~ MAX)
몸(관절 각)은 한 번만 정한다(시드 흔들림 포함): 모든 변형이 같은 몸을 다른 쪽에서 본다
내는 것: out/에 preview · depth(16비트) · mask · skeleton/<이름>.png, box/<이름>.txt(YOLO 한 줄, 클래스 = CLS(자세), 대조용),
  sheet.png(확인 시트), manifest.json(cls = 자세의 클래스, 변형마다 붙이기 값 place {k, t}: 조각 10 생성이 그린 사람을 같은 자리에
  붙인다). stdout에 한 장마다 진행 줄, 끝에 결과 줄 {count, files, ignored, warnings}
이름 · 상자 글 · 상자 검사 · 조건 칸은 mann3d/render_batch.py와 같은 것을 쓴다(조각 10이 읽는 꼴이 하나)
종료 코드: 0 끝남 / 1 Blender 실패 · 상자 파일 검사 실패 / 2 펼친 끝 값이 범위 밖 · MAX장 초과(렌더 전, 그림 0장) · 입력 ·
  배경 형식 · 사람이 화면에 없거나 배경보다 큼. 결과 · 목록에 Blender · 모델 경로를 넣지 않는다
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import run  # 같은 폴더(numpy · cv2 · kin을 같이 불러온다)
from run import cv2, kin, np

sys.path.insert(0, str(run.HERE.parent / "mann3d"))
import render_batch as rb  # noqa: E402  (무거운 불러오기 없음)

RANGE = {"head": (0, 360), "pitch": kin.CAM_LIMITS["pitch"], "dist": kin.CAM_LIMITS["dist"]}  # 등록표 body_preview와 같아야 함
MAX = 360  # 한 묶음 장 수 상한 = 몸 방향 1°마다 한 바퀴
GRID = tuple(f"{k}_{p}" for k in ("pitch", "dist") for p in ("from", "step", "n"))
KINDS = ("preview", "depth", "mask", "skeleton")
CLS = {"lying_back": 1, "lying_front": 1, "lying_side_l": 1, "lying_side": 1}  # 2클래스: 누움 = 1 쓰러짐, 그 밖(섬 · 앉음) = 0 사람


def plan(cfg: dict) -> list | str:
    """변형 목록 [(몸 방향, 내려다보는 각, 거리)] 또는 거절 문구. 몸 방향 = heads(글자, 작은 각부터)"""
    heads = sorted(float(h) for h in cfg["heads"])
    out = [(h, p, d) for h in heads for p in rb.spread(cfg, "pitch") for d in rb.spread(cfg, "dist")]
    if not 1 <= len(out) <= MAX:
        return f"한 묶음은 1 ~ {MAX}장입니다(지금 {len(out)}장)"
    for i, (key, (lo, hi)) in enumerate(RANGE.items()):
        if any(not lo <= v[i] <= hi for v in out):
            return f"펼친 값이 범위 밖입니다: {key} {lo} ~ {hi}"
    return out


def box_line(box, W: int, H: int, cls: int) -> str:
    """상자 글은 화면 안 부분만(사람이 화면보다 크거나 걸치면 잘린 상자)"""
    return rb.box_text([max(box[0], 0), max(box[1], 0), min(box[2], W), min(box[3], H)], W, H, cls)


def cell(imgs: dict, res: dict, label: str):
    """확인 시트 한 칸: 실루엣 회색 + 뼈대 + ASCII 글(cv2가 한글을 못 그림)"""
    c = np.zeros((rb.CELL, rb.CELL, 3), np.uint8)
    c[cv2.resize(imgs["mask"], (rb.CELL, rb.CELL), interpolation=cv2.INTER_AREA) > 0] = 110
    kp = np.array(res["kp"], float)
    kp[:, :2] *= rb.CELL / res["n"]
    run.skeleton(c, kp)
    cv2.putText(c, label, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
    return c


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--blender")
    ap.add_argument("--blend")
    ap.add_argument("--threads", type=int)
    a = ap.parse_args()
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
        grid = {k: cfg.pop(k) for k in (*GRID, "heads")}
        cond = {k: cfg.pop(k) for k in rb.COND if k in cfg}
        scale = cfg.pop("scale", 1)
    except (OSError, ValueError, KeyError, AttributeError) as e:
        run.fail(2, f"입력 오류: {e!r}")
    variants = plan(grid)
    if isinstance(variants, str):
        run.fail(2, variants)
    body, clipped = run.parse(cfg | {"head": 0, "pitch": 0, "dist": 4})  # 몸은 한 번(보기 칸은 변형마다)
    bg = run.background(body["background"]) if body["background"] else None
    exe, blend, threads = run.tools(a, cfg)
    cls = CLS.get(body["posture"], 0)
    out = Path(a.out)
    for k in (*KINDS, "box"):
        (out / k).mkdir(parents=True, exist_ok=True)
    rows, cells = [], []
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as errf:
        proc = run.start_blender(exe, blend, threads, ["--serve"], errf)
        got = run.lines(proc)
        if next(got, None) is None:
            errf.seek(0)
            print(errf.read().decode("utf-8", "replace")[-4000:], file=sys.stderr)
            run.fail(1, f"Blender 실패(종료 코드 {proc.wait()})")
        try:
            for i, (head, pitch, dist) in enumerate(variants, 1):
                inp, _ = kin.normalize(body | {"head": head, "pitch": pitch, "dist": dist})
                zbuf, ms = run.depth_of(proc, got, Path(tmp), i, inp)
                res, imgs = run.draw(inp, clipped, zbuf, bg, {"render": ms})
                nm = rb.name(i, head, pitch, dist)
                for k in KINDS:
                    run.png(out / k / f"{nm}.png", imgs[k])
                W, H = res["bg_size"]
                (out / "box" / f"{nm}.txt").write_bytes(box_line(res["box_bg"], W, H, cls).encode("ascii"))
                cells.append(cell(imgs, res, f"v{i:03d} h{round(head)} p{round(pitch)} d{dist:.1f}"))
                rows.append({"name": nm, "head": head, "pitch": pitch, "dist": dist,
                             "kp_bg": [p[:2] for p in res["kp_bg"]], "sc": [p[2] for p in res["kp_bg"]],
                             "box_bg": res["box_bg"], "placed": res["placed"], "moved": res["moved"], "iou": res["iou"],
                             "place": res["place"]})
                run.emit({"progress": i / len(variants), "msg": f"{i}/{len(variants)}"})
        finally:
            proc.stdin.close()
            proc.wait()
    cols = min(rb.COLS, len(cells))
    cells += [np.zeros_like(cells[0])] * (-len(cells) % cols)
    run.png(out / "sheet.png", np.vstack([np.hstack(cells[k:k + cols]) for k in range(0, len(cells), cols)]))
    manifest = {"posture": body["posture"], "seed": body["seed"], "n": body["n"], "values": kin.to_flat(body["joints"]),
                "background": Path(body["background"]).name if body["background"] else None, "bg_size": res["bg_size"],
                "x": body["x"], "y": body["y"], "size": body["size"], "cls": cls, "engine": run.ENGINE,
                "model": run.MODEL, "env": res["env"], "conditions": cond, "scale": scale, "warnings": [], "ignored": [],
                "variants": rows}
    (out / "manifest.json").write_bytes(json.dumps(manifest, ensure_ascii=False, allow_nan=False).encode())
    bad = [p.name for p in sorted((out / "box").iterdir()) if not rb.check_box(p.read_text(encoding="ascii"))]
    if bad:  # 다 쓴 뒤 스스로 다시 읽어 검사
        run.fail(1, f"상자 파일 형식이 맞지 않습니다: {bad[:3]}")
    n = len(rows)
    run.emit({"result": {"count": n, "files": {k: n for k in (*KINDS, "box")}, "ignored": [], "warnings": []}})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        run.traceback.print_exc()
        sys.exit(1)
