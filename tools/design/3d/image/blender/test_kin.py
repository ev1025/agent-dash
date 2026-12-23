"""kin.py 순수 계산 시험(numpy만). 실행: python test_kin.py (pytest가 있으면 pytest로도 돈다)"""
import sys
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kin  # noqa: E402

KP = {name: i for i, name in enumerate(kin.KP_NAMES)}
ZERO = {k: 0 if k in kin.HINGE else [0, 0, 0] for k in kin.LIMITS}


def make(**kw):
    raw = {"posture": "stand", "pitch": 0, "dist": 4, "head": 0, "seed": 1, "joints": {}}
    raw.update(kw)
    return kin.normalize(raw)


def still(posture="stand", joints=None, **kw):
    """시드 흔들림 없이: 모든 관절을 기본값으로 꼭 집어 준다"""
    j = dict(ZERO) | kin.POSTURES[posture]["joints"] | (joints or {})
    return make(posture=posture, joints=j, **kw)[0]


def test_normalize_defaults_and_errors():
    inp, clipped = kin.normalize({})
    assert inp["posture"] == "stand" and inp["n"] == 512 and clipped == {}
    assert set(inp["joints"]) == set(kin.LIMITS)
    again, _ = kin.normalize(inp)  # 돌려준 입력을 다시 넣으면 같다
    assert again == inp
    inp, clipped = make(joints={"elbow_r": 200, "shoulder_l": [0, 0, 300]}, pitch=95)
    assert inp["joints"]["elbow_r"] == 150 and inp["pitch"] == 89
    assert clipped["joints.elbow_r"] == {"asked": 200, "used": 150} and "joints.shoulder_l" in clipped
    for bad in ({"posture": "fly"}, {"joints": {"wing": 3}}, {"joints": {"elbow_r": [1, 2]}},
                {"joints": {"shoulder_r": 5}}, {"pitch": "x"}, {"n": 10}, {"seed": 1.5}, {"extra": 1}):
        try:
            make(**bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_bone_lengths_kept_under_any_angles():
    rng = np.random.default_rng(0)
    base = kin.pose(still(joints=ZERO))["kp3"]
    pairs = [("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"), ("right_hip", "right_knee"),
             ("right_knee", "right_ankle")]
    for _ in range(20):
        j = {k: float(rng.uniform(*lim)) if k in kin.HINGE else [float(rng.uniform(*lm)) for lm in lim]
             for k, lim in kin.LIMITS.items()}
        kp = kin.pose(make(joints=j, head=float(rng.uniform(0, 360)))[0])["kp3"]
        for a, b in pairs:
            assert abs(np.linalg.norm(kp[KP[a]] - kp[KP[b]]) - np.linalg.norm(base[KP[a]] - base[KP[b]])) < 1e-9


def test_stand_zero_arms_hang_and_elbow_bends_forward():
    P = kin.pose(still(joints=ZERO))
    s, e, w = (P["kp3"][KP[k]] for k in ("right_shoulder", "right_elbow", "right_wrist"))
    assert np.allclose((w - s)[:2], 0, atol=1e-9) and w[2] < e[2] < s[2]  # 곧게 아래로
    fwd, right = P["frames"]["root"][1][:, 1], P["frames"]["root"][1][:, 0]
    assert fwd @ [0, -1, 0] > 0.999  # head 0: 몸 앞이 카메라 쪽(세계 -Y)
    assert (s - P["kp3"][KP["left_shoulder"]]) @ right > 0.2  # 오른 어깨가 몸 오른쪽
    P = kin.pose(still(joints=ZERO | {"elbow_r": 90}))
    e, w = P["kp3"][KP["right_elbow"]], P["kp3"][KP["right_wrist"]]
    assert (w - e) @ fwd / np.linalg.norm(w - e) > 0.999
    P = kin.pose(still(joints=ZERO | {"shoulder_r": [0, 90, 0], "shoulder_l": [0, 90, 0]}))
    for side, sign in (("right", 1), ("left", -1)):  # 벌림은 좌우 거울
        s, e = P["kp3"][KP[side + "_shoulder"]], P["kp3"][KP[side + "_elbow"]]
        assert abs(s[2] - e[2]) < 1e-9 and (e - s) @ right * sign > 0.2


def test_head_rotates_about_root():
    a = kin.pose(still(head=0))
    b = kin.pose(still(head=90))
    Rz = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]])
    root = a["frames"]["root"][0]
    assert np.allclose((a["kp3"] - root) @ Rz.T, b["kp3"] - b["frames"]["root"][0], atol=1e-9)


def test_postures_shape():
    hz = {}
    for name in kin.POSTURES:
        kp = kin.pose(still(name))["kp3"]
        assert np.isfinite(kp).all(), name
        hz[name] = np.ptp(kp[:, 2])
    assert hz["stand"] > 1.4 and hz["sit_chair"] > 1.0 and 0.6 < hz["sit_floor"] < 1.1
    assert max(hz["lying_back"], hz["lying_front"]) < 0.35 and hz["lying_side"] < 0.6 and hz["lying_side_l"] < 0.6
    kp = kin.pose(still("sit_chair"))["kp3"]
    assert abs(kp[KP["left_knee"]][2] - kp[KP["left_hip"]][2]) < 0.08  # 허벅지 수평
    assert kp[KP["left_ankle"]][2] < kp[KP["left_knee"]][2] - 0.3  # 정강이 수직


def test_lying_side_mirror():
    """옆으로 왼쪽 = 오른쪽의 좌우 거울(왼 어깨가 바닥)"""
    r, l = (kin.pose(still(p))["kp3"] for p in ("lying_side", "lying_side_l"))
    swap = [KP[n.replace("left", "L").replace("right", "left").replace("L", "right")] for n in kin.KP_NAMES]
    assert np.allclose(l, r[swap] * (-1, 1, 1), atol=1e-9)
    assert l[KP["left_shoulder"]][2] < l[KP["right_shoulder"]][2] - 0.2 and r[KP["right_shoulder"]][2] < r[KP["left_shoulder"]][2] - 0.2


def test_camera_projection():
    inp = still(pitch=0, dist=4, n=512)
    P = kin.pose(inp)
    cam = kin.camera(inp, P)
    root = P["frames"]["root"][0]
    uv, z = kin.project(cam, [root, root + [0.1, 0, 0], root + [0, 0, 0.1]])
    assert np.allclose(uv[0], 255.5) and np.isclose(z[0], 4 * kin.STATURE)
    assert uv[1][0] > uv[0][0] and np.isclose(uv[1][1], uv[0][1])  # 세계 +X는 화면 오른쪽
    assert uv[2][1] < uv[0][1]  # 위는 화면 위
    assert np.isclose(cam["f"] / (4 * kin.STATURE) * kin.STATURE, kin.FILL * 512)  # 선 키 = 화면의 FILL
    inp = still(pitch=60, dist=4)
    cam = kin.camera(inp, kin.pose(inp))
    assert np.isclose(cam["pos"][2] - root[2], 4 * kin.STATURE * np.sin(np.radians(60)))  # 내려다봄


def test_keypoint_visibility():
    inp = still(pitch=0, n=256)
    P = kin.pose(inp)
    cam = kin.camera(inp, P)
    uv, z = kin.project(cam, P["kp3"])
    open_ = np.full((256, 256), np.inf)
    kp = kin.keypoints(P, cam, open_)
    assert (kp[:, 2][[KP["nose"], KP["left_wrist"]]] == 2).all()
    wall = np.full((256, 256), 0.5)  # 모든 점 앞에 막
    assert (kin.keypoints(P, cam, wall)[:, 2] <= 1).all()
    P2 = kin.pose(still(pitch=0, head=180, n=256))  # 등을 보면 얼굴 점은 가림
    kp2 = kin.keypoints(P2, kin.camera(still(pitch=0, head=180, n=256), P2), open_)
    assert kp2[KP["nose"], 2] == 1


def test_mask_box():
    m = np.zeros((10, 10), bool)
    assert kin.mask_box(m) is None
    m[2:5, 3:8] = True
    assert kin.mask_box(m) == [3, 2, 8, 5]


def test_bone_world_maps_mesh_landmarks_to_pose():
    """Blender 뼈 변환(A, p)이 메시 쉼 자세의 다음 관절을 kin 관절 자리로 옮긴다(블렌더 없이 확인)"""
    for posture in kin.POSTURES:
        inp = make(posture=posture, head=37, seed=3)[0]
        P = kin.pose(inp)
        F = P["frames"]
        for bone, (frame, a, b, child) in kin.RIG.items():
            A, p = kin.bone_world(P, bone)
            m0, m1 = kin.mesh_point(a), kin.mesh_point(b)
            if child:
                assert np.allclose(A @ (m1 - m0) + p, F[child][0], atol=1e-9), (posture, bone)
            assert np.allclose(A @ A.T, np.eye(3), atol=1e-9) and np.isclose(np.linalg.det(A), 1)


def test_flat_fields_round_trip():
    """상황판 등록표 꼴(관절 칸을 축마다 펼침: 경첩 = 관절 이름, 3축 = 관절_0 · _1 · _2)"""
    assert list(kin.FLAT)[:4] == ["neck_0", "neck_1", "neck_2", "waist_0"] and kin.FLAT["elbow_l"] == ("elbow_l", None)
    assert len(kin.FLAT) == 3 * 6 + 4
    inp = make(posture="sit_chair", seed=4)[0]
    flat = kin.to_flat(inp["joints"])
    assert set(flat) == set(kin.FLAT) and flat["knee_r"] == inp["joints"]["knee_r"]
    assert flat["hip_l_1"] == inp["joints"]["hip_l"][1]
    raw = {"posture": "sit_chair", "seed": 4, "pitch": 0, "dist": 4, "head": 0} | flat
    assert kin.normalize(kin.from_flat(raw))[0] == inp  # 펼친 칸을 다시 넣으면 같은 입력
    none = {k: None for k in kin.FLAT}  # 비운 칸(null)은 자세 기본값 + 시드 흔들림
    assert kin.normalize(kin.from_flat(raw | none))[0] == inp
    part = kin.normalize(kin.from_flat(raw | none | {"shoulder_r_1": 77.0, "elbow_l": 12}))[0]  # 축 일부만
    assert part["joints"]["shoulder_r"] == [inp["joints"]["shoulder_r"][0], 77.0, inp["joints"]["shoulder_r"][2]]
    assert part["joints"]["elbow_l"] == 12 and part["joints"]["knee_r"] == inp["joints"]["knee_r"]
    assert kin.from_flat({"posture": "stand", "joints": {"elbow_r": 5}}) == {"posture": "stand", "joints": {"elbow_r": 5}}


def test_drag_reaches_reachable_target():
    inp = still(pitch=20, dist=4)
    goal_j = inp["joints"] | {"shoulder_r": [60, 30, 0], "elbow_r": 70}
    P = kin.pose(inp | {"joints": goal_j})
    goal = kin.project(kin.camera(inp, P), P["kp3"][KP["right_wrist"]])[0][0]
    joints, err = kin.drag(inp, "right_wrist", goal)
    assert err < 1.0, err
    for k in ("shoulder_l", "elbow_l", "hip_r", "knee_r", "neck", "waist"):
        assert joints[k] == inp["joints"][k]  # 사슬 밖 관절은 그대로
    for k, (lo, hi) in (("elbow_r", kin.LIMITS["elbow_r"]),):
        assert lo <= joints[k] <= hi
    P2 = kin.pose(inp | {"joints": joints})
    got = kin.project(kin.camera(inp, P2), P2["kp3"][KP["right_wrist"]])[0][0]
    assert np.linalg.norm(got - goal) < 1.0
    joints, err = kin.drag(inp, "left_knee", goal + [-200, 300])  # 못 닿는 곳: 가장 가까이 가고 남은 거리를 알린다
    assert err > 1 and all(kin.LIMITS["hip_l"][i][0] <= joints["hip_l"][i] <= kin.LIMITS["hip_l"][i][1]
                           for i in range(3))
    try:
        kin.drag(inp, "left_eye_x", goal)
    except ValueError:
        pass
    else:
        raise AssertionError("모르는 점")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
