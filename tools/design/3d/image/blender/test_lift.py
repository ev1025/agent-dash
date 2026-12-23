"""lift.py 시험(numpy만). 실행: python test_lift.py (pytest가 있으면 pytest로도 돈다)"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kin  # noqa: E402
import lift  # noqa: E402

JOINTS = {"elbow_l": 60, "knee_r": 40, "hip_r": [30, 0, 0]}  # 누운 꼴(팔다리를 크게 들면 바닥 벌점과 부딪혀 2D 오차가 4%대)


def shot(posture, head, pitch, joints):
    """알고 있는 자세의 2D 17점을 자른 사진처럼(배율 · 이동) 만든다"""
    j = {k: 0 if k in kin.HINGE else [0, 0, 0] for k in kin.LIMITS} | kin.POSTURES[posture]["joints"] | joints
    inp = {"posture": posture, "head": head, "pitch": pitch, "dist": 4.0, "n": 512, "joints": j}
    P = kin.pose(inp)
    uv, _ = kin.project(kin.camera(inp, P), P["kp3"])
    return uv * 0.7 + [31, -12]


def err(kp, score, values):
    """맞춘 값을 다시 찍어 닮음 맞춤한 점 평균 거리 ÷ 2D 몸 상자 대각선(%)"""
    q, w = np.asarray(kp, float), np.asarray(score, float) >= lift.MIN_SCORE
    inp = {"posture": values["posture"], "head": values["head"], "pitch": values["pitch"], "dist": 4.0, "n": 512,
           "joints": kin.from_flat({k: values[k] for k in kin.FLAT})["joints"]}
    P = kin.pose(inp)
    p, _ = kin.project(kin.camera(inp, P), P["kp3"])
    p, q = p[w] - p[w].mean(0), q[w] - q[w].mean(0)
    s = (p * q).sum() / (p * p).sum()
    return float(np.linalg.norm(s * p - q, axis=1).mean() / np.linalg.norm(np.ptp(q, 0)) * 100)


def in_range(values):
    assert values["posture"] in lift.BASES and 0 <= values["head"] <= 360 and 5 <= values["pitch"] <= 85
    for k, (j, i) in kin.FLAT.items():
        lo, hi = kin.LIMITS[j] if i is None else kin.LIMITS[j][i]
        assert lo <= values[k] <= hi, k
    assert set(values) == {"posture", "head", "pitch", *kin.FLAT}


def test_known_pose_comes_back():
    kp = shot("lying_side", 120, 35, JOINTS)
    got = lift.lift(kp.tolist(), [0.9] * 17)
    in_range(got["values"])
    assert got["err"] < 3 and abs(got["err"] - err(kp, [0.9] * 17, got["values"])) < 0.5, got


def test_low_score_points_are_ignored():
    kp, score = shot("lying_back", 300, 45, JOINTS), [0.9] * 17
    kp[9], kp[15], score[9], score[15] = [5000, -900], [-700, 4000], 0.1, 0.0  # 틀린 자리 · 낮은 점수
    got = lift.lift(kp.tolist(), score)
    in_range(got["values"])
    assert got["err"] < 3, got


def test_cli_writes_set_folder():
    kp = shot("lying_front", 200, 30, {}).tolist()
    with tempfile.TemporaryDirectory() as tmp:
        refs, out = Path(tmp) / "refs", Path(tmp) / "out"
        refs.mkdir()
        (refs / "a_1.json").write_text(json.dumps({"id": "a_1", "kpts133": kp + [[0, 0]] * 116, "scores133": [0.9] * 133}))
        (refs / "a_1.jpg").write_bytes(b"jpg")
        (refs / "a_1_mask.png").write_bytes(b"png")
        (refs / "bad.json").write_text("{")  # 깨진 파일은 건너뛴다(사진은 보지 않음, 조각 31)
        (refs / "bad.jpg").write_bytes(b"jpg")
        (refs / "b.json").write_text(json.dumps({"kpts133": kp, "scores133": [0.9] * 17}))
        (refs / "README.txt").write_text("x")
        p = subprocess.run([sys.executable, "-B", str(HERE / "lift.py"), str(refs), str(out)], capture_output=True, timeout=300)
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-2000:]
        rows = json.loads((out / "poses.json").read_text(encoding="utf-8"))
        assert [r["id"] for r in rows] == ["a_1", "b"] and [p.name for p in out.iterdir()] == ["poses.json"]
        in_range(rows[0]["values"])
        assert rows[0]["err"] < 3


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
