"""3D 묶음 도구(조각 8 배치 가이드): 확정 자세 하나를 머리 각도 · 내려다보는 각 · 거리 격자로 렌더해 깊이 · 상자 · 시트 · 목록을 낸다

규약(조각 5): <실행기> render_batch.py --config <작업>/job.json --out <작업>/out
job.json(평평한 칸): render_preview.py의 칸에서 보기 칸(pitch · dist · head)을 빼고 격자 9칸(head · pitch · dist ×
  _from · _step · _n)과 생성 조건 5칸(COND: 글자 목록, 렌더에는 안 쓰고 manifest.json conditions로 넘김)을 더함. n 기본 1024, m3d_src는 실행기가 넣는 고정 칸
  (이 저장소에 없는 별도 코드 mann3d.py · mk_jobs.py의 폴더, render_preview.py 머리말)
펼친 값 = 시작 + i × 간격(i < 개수). 비모로 틀 = 머리 × 내려다보는 각 × 거리, 모로 틀 = 그 코드의 시점 목록(views) × 거리
  (머리 · 내려다보는 각 격자 6칸은 결과 ignored)
내는 것: out/에 depth/<이름>.png(깊이) · box/<이름>.txt(YOLO 한 줄, 클래스 1 = 쓰러짐, 대조용) · sheet.png(확인 시트) ·
  manifest.json(공통 + 변형마다 요청 · 실제 값 · 관절 · 상자). stdout에 한 장마다 진행 줄, 끝에 결과 줄 {count, files, ignored, warnings}
종료 코드: 0 끝남 / 1 예외 · 상자 파일 검사 실패 / 2 펼친 끝 값이 범위 밖 · 24장 초과(렌더 전, 그림 0장) · 사람이 배경보다 큼 ·
  배경 형식(render_preview 규칙). 결과 · 목록에 m3d_src 경로를 넣지 않는다
무거운 불러오기(numpy · cv2 · render_preview)는 main() 안: 펼치기 · 이름 · 상자 글 · check_box는 numpy 없이 시험된다
"""
import argparse
import copy
import json
import platform
import sys
from pathlib import Path

MAX = 24  # 한 묶음 장 수 상한. 상황판 synth.BATCH_MAX와 같아야 한다(시험이 대조)
RANGE = {"head": (92, 268), "pitch": (5, 60), "dist": (3, 15)}  # 조각 6 보기 칸 범위(등록표 M3D와 같아야 한다, 시험이 대조)
GRID = tuple(f"{k}_{p}" for k in RANGE for p in ("from", "step", "n"))
COND = ("weather", "time", "camera", "clothes", "gender")  # 생성 조건 칸(등록표 jobs.CONDITIONS + jobs.PERSON과 같아야 한다,
# 시험이 대조)
CLS = 1  # 쓰러짐(blender/batch.py CLS의 누움과 같은 번호)
EPS = 1e-6  # 소수 6자리로 적은 상자의 반올림 여유
CELL, COLS = 256, 6  # 시트 칸 크기 · 열 수


def spread(cfg: dict, key: str) -> list:
    """펼친 값. 소수 6자리로 맞춰 3 + 10 × 1.2 같은 셈의 오차로 끝 값을 넘지 않게"""
    return [round(cfg[f"{key}_from"] + i * cfg[f"{key}_step"], 6) for i in range(cfg[f"{key}_n"])]


def plan(cfg: dict, views: list | None = None) -> list | str:
    """변형 목록 [(머리, 내려다보는 각, 거리)] 또는 거절 문구(펼친 끝 값이 범위 밖 · MAX장 초과). views = 모로 틀의 시점 목록"""
    looks = ([(v["head"], v["pitch"]) for v in views] if views is not None
             else [(h, p) for h in spread(cfg, "head") for p in spread(cfg, "pitch")])
    out = [(h, p, d) for h, p in looks for d in spread(cfg, "dist")]
    if not 1 <= len(out) <= MAX:
        return f"한 묶음은 1 ~ {MAX}장입니다(지금 {len(out)}장)"
    for i, key in enumerate(RANGE):
        lo, hi = RANGE[key]
        if any(not lo <= v[i] <= hi for v in out):
            return f"펼친 값이 범위 밖입니다: {key} {lo} ~ {hi}"
    return out


def name(i: int, head, pitch, dist) -> str:
    """파일 이름: 영문 · 숫자 · _만(조각 10 러너 규칙). 겹침은 번호가 막고 반올림 전 값은 manifest.json에"""
    return f"v{i:03d}_h{round(head)}_p{round(pitch)}_d{round(dist * 10)}"


def box_text(box, w: int, h: int, cls: int = CLS) -> str:
    """투영 상자(배경 px, [x0, y0, x1, y1]) -> YOLO 한 줄 'cls cx cy w h'(0 ~ 1, 소수 6자리). cls 기본 1(이 엔진)"""
    x0, y0, x1, y1 = box
    return f"{cls} {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} {(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}\n"


def check_box(text: str) -> bool:
    """상자 파일 검사: 한 줄 · 칸 5개 · 클래스 정수 · 0 < w, h ≤ 1 · 상자가 0 ~ 1 안(EPS 여유, NaN · inf도 여기서 걸림)"""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) != 1:
        return False
    parts = lines[0].split(" ")
    if len(parts) != 5 or not (parts[0].isascii() and parts[0].isdigit()):
        return False
    try:
        cx, cy, bw, bh = (float(p) for p in parts[1:])
    except ValueError:
        return False
    return (0 < bw <= 1 and 0 < bh <= 1  # NaN · inf는 이 비교들에서 걸린다
            and cx - bw / 2 >= -EPS and cx + bw / 2 <= 1 + EPS and cy - bh / 2 >= -EPS and cy + bh / 2 <= 1 + EPS)


def main() -> int:
    sys.dont_write_bytecode = True
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")  # PC 파이프 기본 인코딩 대비
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg, out = json.loads(Path(a.config).read_text(encoding="utf-8")), Path(a.out)
    import render_preview as rp  # 같은 폴더(실행기에 -I 없음). 배경 화소 상한 · cv2 한 스레드 · OpenCL 끔이 같이 정해진다
    cv2, np = rp.cv2, rp.np
    src = Path(cfg["m3d_src"])
    if not ((src / "mann3d.py").is_file() and (src / "mk_jobs.py").is_file()):
        rp.fail(2, "기존 코드 파일이 없습니다: m3d_src 폴더에 mann3d.py · mk_jobs.py가 있어야 합니다")
    try:
        sha, render, _, jobs = rp.load(src)
    except (Exception, SystemExit):  # noqa: BLE001
        rp.broken()
    preset, seed, n = cfg["preset"], cfg["seed"], cfg["n"]
    if preset not in jobs["TGT8"]:
        rp.fail(2, "모르는 틀입니다. 있는 틀: " + " · ".join(jobs["TGT8"]))
    try:
        tpl = rp.interpret(jobs, preset, seed)  # 틀 해석은 한 번: 시드 하나 = 모든 변형이 같은 몸
        views = rp.views(tpl, jobs)
    except (Exception, SystemExit):  # noqa: BLE001
        rp.broken()
    variants = plan(cfg, views)
    if isinstance(variants, str):
        rp.fail(2, variants)
    values, ignored = rp.limbs(tpl, cfg, render, seed)
    if views is not None:
        ignored = [k for k in GRID if not k.startswith("dist")] + ignored
    bg = rp.background(cfg.get("background"))
    H, W = bg.shape[:2]
    (out / "depth").mkdir()
    (out / "box").mkdir()
    rows, cells = [], []
    for i, (head, pitch, dist) in enumerate(variants, 1):
        v = copy.deepcopy(tpl)
        rp.look(v, pitch, dist, head)
        r = render(v, seed, n, ground=0.0, ctrl="depth")
        _, kp_bg, placed = rp.place(r, bg, cfg["x"], cfg["y"], cfg["size"])  # 사람이 배경보다 크면 여기서 종료 2
        nm = name(i, head, pitch, dist)
        done, buf = cv2.imencode(".png", r["depth"])  # imwrite는 윈도우 한글 경로에서 실패한다
        if not done:
            raise RuntimeError(f"{nm} 깊이를 PNG로 만들지 못함")
        (out / "depth" / f"{nm}.png").write_bytes(buf.tobytes())
        (out / "box" / f"{nm}.txt").write_bytes(box_text(placed["box_bg"], W, H).encode("ascii"))
        cell = np.zeros((CELL, CELL, 3), np.uint8)
        cell[cv2.resize(r["mask"].astype(np.uint8), (CELL, CELL), interpolation=cv2.INTER_AREA) > 0] = 110  # 실루엣 회색
        rp.skeleton(cell, r["kp"].astype(float) * CELL / n, r["sc"])
        cv2.putText(cell, f"v{i:03d} h{round(head)} p{round(pitch)} d{dist:.1f}", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                    (255, 255, 255), 1, cv2.LINE_AA)  # ASCII만(cv2가 한글을 못 그림)
        cells.append(cell)
        rows.append({"name": nm, "head": head, "pitch": pitch, "dist": dist, "ang": r["info"]["ang"], "tpl": v,
                     "kp_bg": np.round(kp_bg, 2).tolist(), "sc": r["sc"].tolist(), "box_bg": placed["box_bg"],
                     "placed": placed["placed"], "moved": placed["moved"], "info": r["info"]})
        rp.emit({"progress": i / len(variants), "msg": f"{i}/{len(variants)}"})
    cols = min(COLS, len(cells))
    cells += [np.zeros_like(cells[0])] * (-len(cells) % cols)
    sheet = np.vstack([np.hstack(cells[k:k + cols]) for k in range(0, len(cells), cols)])
    done, buf = cv2.imencode(".png", sheet)
    if not done:
        raise RuntimeError("시트를 PNG로 만들지 못함")
    (out / "sheet.png").write_bytes(buf.tobytes())
    warnings = rp.warn(values)
    bg_name = Path(cfg["background"]).name if cfg.get("background") else None  # 경로가 아니라 올린 파일 이름
    manifest = {"preset": preset, "seed": seed, "n": n, "values": values, "background": bg_name, "bg_size": [W, H],
                "x": cfg["x"], "y": cfg["y"], "size": cfg["size"], "cls": CLS,
                "code": {"commit": rp.commit(src), "sha256": sha},
                "env": {"python": platform.python_version(), "numpy": np.__version__, "cv2": cv2.__version__},
                "conditions": {k: cfg[k] for k in COND if k in cfg}, "warnings": warnings, "ignored": ignored, "variants": rows}
    (out / "manifest.json").write_bytes(json.dumps(manifest, ensure_ascii=False, allow_nan=False).encode())
    bad = [p.name for p in sorted((out / "box").iterdir()) if not check_box(p.read_text(encoding="ascii"))]
    if bad:  # 다 쓴 뒤 스스로 다시 읽어 검사
        rp.fail(1, f"상자 파일 형식이 맞지 않습니다: {bad[:3]}")
    rp.emit({"result": {"count": len(rows), "files": {"depth": len(rows), "box": len(rows)}, "ignored": ignored,
                        "warnings": warnings}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
