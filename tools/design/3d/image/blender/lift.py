"""실제 사진의 2D 관절 17점(COCO) -> kin 자세 값 맞추기(numpy만, 조각 30. 방법 · 실측은 docs/pose3d.md 5절)

사용: python lift.py <refs 폴더> <묶음 폴더>
- refs: <id>.json(kpts133 · scores133, 앞 17점 = COCO, 자른 그림 좌표). 깨진 json은 건너뛴다
- 묶음: poses.json = [{"id", "values"(posture · head · pitch · kin.FLAT 칸), "err"(%)}](자세 목록에 넣는 법은 docs/pose3d.md 5 · 6절)
"""
import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kin  # noqa: E402

BASES = ("lying_back", "lying_front", "lying_side", "lying_side_l")  # 누운 사진만 받으므로 누운 틀에서 시작
MIN_SCORE = 0.3  # 이보다 낮은 점은 뺀다
PITCH = (5.0, 85.0, 35.0)  # 내려다보는 각 범위 · 사전값(바닥 벌점만 두면 5도로 눕는다)
FLOOR, LIMB, PRIOR_J, PRIOR_P = 0.4, 1.0, 0.02, 0.05  # 바닥에서 뜬 m당 벌점 · 팔다리 몫 · 관절(30도당) · 각(10도당) 사전값 무게
HEADS, KEEP, SHORT, LONG = 8, 3, 25, 80  # 시작 몸 방향 수 · 다듬을 시작점 수 · 짧게 · 길게 푸는 횟수
TORSO, LIMBS = [0, 5, 6, 11, 12], [7, 8, 9, 10, 13, 14, 15, 16]
NAMES = list(kin.LIMITS)
LO, HI = np.array([(-1e9, 1e9), PITCH[:2]] + [r for j in NAMES for r in ((kin.LIMITS[j],) if j in kin.HINGE else kin.LIMITS[j])],
                  float).T


def _joints(th) -> dict:
    out, k = {}, 2
    for j in NAMES:
        n = 1 if j in kin.HINGE else 3
        out[j] = float(th[k]) if n == 1 else [float(a) for a in th[k:k + 3]]
        k += n
    return out


def _start(posture, head, pitch) -> np.ndarray:
    """th = [몸 방향, 내려다보는 각, 관절 22값], 관절은 그 틀의 기본값"""
    J = {k: 0.0 if k in kin.HINGE else [0, 0, 0] for k in kin.LIMITS} | kin.POSTURES[posture]["joints"]
    return np.array([head, pitch, *(a for j in NAMES for a in np.atleast_1d(J[j]))], float)


def _shoot(posture, th):
    """2D 17점(화면과 같은 거리 4, 512px) · 3D 17점"""
    inp = {"posture": posture, "head": th[0] % 360, "pitch": th[1], "dist": 4.0, "n": 512, "joints": _joints(th)}
    P = kin.pose(inp)
    return kin.project(kin.camera(inp, P), P["kp3"])[0], P["kp3"]


def _resid(posture, th, q, w, th0):
    """2D 닮음 맞춤 잔차(목표 크기로 나눔) + 바닥 벌점(가장 낮은 점에서 뜬 몸통 · 팔다리) + 사전값. w는 합 1"""
    p, X = _shoot(posture, th)
    pc, qc = p - w @ p, q - w @ q
    s = (w * (pc * qc).sum(1)).sum() / max((w * (pc * pc).sum(1)).sum(), 1e-9)
    size = np.sqrt((w * (qc * qc).sum(1)).sum())
    z = X[:, 2] - X[:, 2].min()
    return np.concatenate([(np.sqrt(w)[:, None] * (s * pc - qc) / size).ravel(), FLOOR * z[TORSO], FLOOR * LIMB * z[LIMBS],
                           PRIOR_J * (th[2:] - th0[2:]) / 30, [PRIOR_P * (th[1] - PITCH[2]) / 10]])


def _fit(posture, q, w, th, iters):
    """감쇠 최소 제곱(수치 미분 0.5도, 한 걸음 20도까지, 범위로 자름)"""
    th0 = _start(posture, 0, PITCH[2])
    r = _resid(posture, th, q, w, th0)
    e, lam = r @ r, 1e-2
    for _ in range(iters):
        J = np.stack([(_resid(posture, th + d, q, w, th0) - r) / 0.5 for d in np.eye(len(th)) * 0.5], 1)
        A = J.T @ J
        step = -np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-6), J.T @ r)
        new = np.clip(th + step * min(1.0, 20.0 / (np.abs(step).max() + 1e-12)), LO, HI)
        r2 = _resid(posture, new, q, w, th0)
        if r2 @ r2 < e:
            th, r, e, lam = new, r2, r2 @ r2, max(lam / 3, 1e-4)
        else:
            lam *= 5
            if lam > 1e4:
                break
    return th, e


def _err(p, q, keep) -> float:
    """닮음 맞춤한 점 평균 거리 ÷ 2D 몸 상자 대각선(%)"""
    p, q = p[keep] - p[keep].mean(0), q[keep] - q[keep].mean(0)
    s = (p * q).sum() / (p * p).sum()
    return float(np.linalg.norm(s * p - q, axis=1).mean() / np.linalg.norm(np.ptp(q, 0)) * 100)


def lift(kp, score) -> dict:
    """2D 17점 · 점수 -> {"values": 자세 칸 값(소수 1자리), "err": %}. 보이는 점이 5개 미만이면 ValueError"""
    q, sc = np.asarray(kp, float)[:17], np.asarray(score, float)[:17]
    keep = sc >= MIN_SCORE
    if q.shape != (17, 2) or keep.sum() < 5:
        raise ValueError("보이는 점이 5개 미만")
    w = np.where(keep, sc, 0.0) / sc[keep].sum()
    tries = sorted(((*_fit(b, q, w, _start(b, h, PITCH[2]), SHORT)[::-1], b) for b in BASES
                    for h in np.arange(HEADS) * 360 / HEADS), key=lambda t: t[0])
    e, th, b = min(((*_fit(b, q, w, th, LONG)[::-1], b) for _, th, b in tries[:KEEP]), key=lambda t: t[0])
    values = {"posture": b, "head": round(float(th[0] % 360), 1), "pitch": round(float(th[1]), 1)}
    values |= {k: round(v, 1) for k, v in kin.to_flat(_joints(th)).items()}
    return {"values": values, "err": round(_err(_shoot(b, th)[0], q, keep), 2)}


def _one(path: Path):
    try:
        d = json.loads(path.read_bytes())
        return {"id": path.stem} | lift(d["kpts133"], d["scores133"])
    except (ValueError, KeyError, TypeError, IndexError) as e:
        print(f"건너뜀 {path.name}: {e}", file=sys.stderr)
        return None


def main(refs: str, out: str) -> None:
    files = sorted(Path(refs).glob("*.json"))
    with Pool(min(8, os.cpu_count() or 1)) as pool:
        rows = [r for r in pool.map(_one, files) if r]
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "poses.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)}/{len(files)}장" + (f", 평균 오차 {np.mean([r['err'] for r in rows]):.1f}%" if rows else ""))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
