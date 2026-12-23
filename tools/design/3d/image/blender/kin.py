"""엔진 나(Blender) 순수 계산(numpy만, Blender 안 파이썬 3.11 · numpy 1.26과 밖 파이썬 둘 다에서 돈다)
입력 정리 · 관절 정방향 · Blender 뼈 변환 · 카메라 · 투영 · 보임 · 상자 · 끌기 역계산

- 세계: X 화면 오른쪽(head 0 기준) · Y 카메라에서 멀어지는 쪽(수평) · Z 위, 단위 m, 골반(root)이 원점
- 몸 틀: x 몸 오른쪽 · y 몸 앞 · z 머리 쪽. 관절 각이 모두 0이면 선 채 팔다리를 곧게 내린 자세
- 메시(Blender Human Base Meshes `GEO-body_male_realistic`, 물체 자리 0): x 몸 왼쪽 · y 몸 뒤 · z 위 -> 몸 틀 = U @ 메시
- 화면: 화소 가운데가 정수(관절 kp). 상자는 화소 경계 좌표(끝 = max + 1), render_preview.py와 같음
관절 각(도): 어깨 · 엉덩이 [굽힘(앞 +), 벌림(바깥 +), 비틀기(안쪽 +)], 목 · 허리 [숙임(앞 +), 옆 굽힘(몸 오른쪽 +),
  돌림(위에서 볼 때 반시계 +)], 팔꿈치 · 무릎은 굽힘 1축(0 = 곧음)
"""
import numpy as np

STATURE = 1.70  # 선 키(m). dist의 단위(메시 실제 키 1.684)
FILL = 0.6  # 몸 가운데 거리에서 선 키가 화면 한 변의 이 몫

# 메시 쉼 자세(A 자세)의 관절 자리(메시 좌표 m, 왼쪽만. 오른쪽은 x 거울). 꼭짓점 단면을 재어 손으로 정함
MESH = {"root": (0, -0.005, 0.93), "waist": (0, 0.0, 1.05), "neck": (0, -0.01, 1.44), "top": (0, -0.03, 1.684),
        "headc": (0, -0.04, 1.56),
        "shoulder_l": (0.165, -0.01, 1.375), "elbow_l": (0.272, 0.01, 1.105), "wrist_l": (0.355, -0.035, 0.905),
        "hand_l": (0.425, -0.11, 0.71), "hip_l": (0.087, -0.005, 0.895), "knee_l": (0.12, 0.0, 0.485),
        "ankle_l": (0.168, 0.055, 0.085), "toe_l": (0.21, -0.12, 0.02),
        "nose": (0, -0.164, 1.539), "eye_l": (0.033, -0.135, 1.574), "ear_l": (0.088, -0.03, 1.56)}
U = np.diag([-1.0, -1.0, 1.0])  # 메시 <-> 몸 틀(자기 역행렬)

LIMITS = {  # 사람이 할 수 있는 범위(도). 범위 밖은 잘라 쓰고 결과에 적는다(엔진 가와 같음)
    "neck": ((-50, 70), (-45, 45), (-80, 80)),
    "waist": ((-30, 90), (-35, 35), (-45, 45)),
    "shoulder_l": ((-60, 180), (-30, 180), (-90, 90)),
    "shoulder_r": ((-60, 180), (-30, 180), (-90, 90)),
    "elbow_l": (0, 150),
    "elbow_r": (0, 150),
    "hip_l": ((-30, 125), (-25, 60), (-40, 45)),
    "hip_r": ((-30, 125), (-25, 60), (-40, 45)),
    "knee_l": (0, 150),
    "knee_r": (0, 150),
}
HINGE = ("elbow_l", "elbow_r", "knee_l", "knee_r")
# 상황판 등록표 꼴(평평한 칸): 칸 이름 -> (관절, 축 번호). 경첩은 관절 이름 그대로(축 None), 3축은 관절_0 · _1 · _2
FLAT = {(j if j in HINGE else f"{j}_{i}"): (j, None if j in HINGE else i)
        for j in LIMITS for i in range(1 if j in HINGE else 3)}

_UP = U  # 선 자세의 몸 틀 -> 세계(head 0): 몸 앞이 카메라 쪽(세계 -Y)
POSTURES = {  # 자세 = 몸 틀 방향(base) + 뼈 회전 값 묶음(joints). 준 관절 각은 이 값을 바꾼다
    "stand": {"base": _UP, "joints": {
        "shoulder_l": [0, 8, 0], "shoulder_r": [0, 8, 0], "elbow_l": 8, "elbow_r": 8,
        "hip_l": [0, 3, 0], "hip_r": [0, 3, 0], "knee_l": 2, "knee_r": 2}},
    "sit_chair": {"base": _UP, "joints": {
        "neck": [5, 0, 0], "shoulder_l": [20, 8, 10], "shoulder_r": [20, 8, 10], "elbow_l": 70, "elbow_r": 70,
        "hip_l": [90, 6, 0], "hip_r": [90, 6, 0], "knee_l": 90, "knee_r": 90}},
    "sit_floor": {"base": _UP, "joints": {
        "waist": [8, 0, 0], "shoulder_l": [35, 10, 0], "shoulder_r": [35, 10, 0], "elbow_l": 25, "elbow_r": 25,
        "hip_l": [93, 8, 0], "hip_r": [93, 8, 0]}},
    "lying_back": {"base": np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], float).T, "joints": {
        "shoulder_l": [0, 25, 0], "shoulder_r": [0, 25, 0], "elbow_l": 5, "elbow_r": 5,
        "hip_l": [0, 6, 0], "hip_r": [0, 6, 0], "knee_l": 4, "knee_r": 4}},
    "lying_front": {"base": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float).T, "joints": {
        "shoulder_l": [0, 80, -80], "shoulder_r": [0, 80, -80], "elbow_l": 70, "elbow_r": 70,
        "hip_l": [0, 6, 0], "hip_r": [0, 6, 0]}},
    "lying_side_l": {"base": np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float).T, "joints": {  # 왼쪽이 바닥 = lying_side의 좌우 거울
        "neck": [10, -20, 0], "waist": [10, 0, 0], "shoulder_l": [100, 0, 0], "elbow_l": 40,
        "shoulder_r": [70, -25, 0], "elbow_r": 40, "hip_l": [40, 0, 0], "knee_l": 60,
        "hip_r": [60, -10, 0], "knee_r": 80}},
    "lying_side": {"base": np.array([[0, 0, -1], [-1, 0, 0], [0, 1, 0]], float).T, "joints": {  # 오른쪽이 바닥
        "neck": [10, 20, 0], "waist": [10, 0, 0], "shoulder_r": [100, 0, 0], "elbow_r": 40,
        "shoulder_l": [70, -25, 0], "elbow_l": 40, "hip_r": [40, 0, 0], "knee_r": 60,
        "hip_l": [60, -10, 0], "knee_l": 80}},
}
KP_NAMES = ("nose", "left_eye", "right_eye", "left_ear", "right_ear", "left_shoulder", "right_shoulder",
            "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_hip", "right_hip",
            "left_knee", "right_knee", "left_ankle", "right_ankle")
BONES = ((15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11), (6, 12), (5, 6), (5, 7), (6, 8), (7, 9), (8, 10),
         (1, 2), (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6))  # COCO 17점 뼈대(render_preview.py와 같음)
CHAIN = {"left_elbow": ("shoulder_l",), "right_elbow": ("shoulder_r",),  # 끌 수 있는 점 -> 돌리는 관절
         "left_wrist": ("shoulder_l", "elbow_l"), "right_wrist": ("shoulder_r", "elbow_r"),
         "left_knee": ("hip_l",), "right_knee": ("hip_r",),
         "left_ankle": ("hip_l", "knee_l"), "right_ankle": ("hip_r", "knee_r"),
         "left_shoulder": ("waist",), "right_shoulder": ("waist",),
         **{k: ("neck",) for k in KP_NAMES[:5]}}
SIZE = (0.05, 10)  # 선 키 ÷ 배경 높이(등록표 size와 같아야 함). 1을 넘으면 화면 밖으로 잘리고, 10이면 여섯 자세 모두 16:9 화면을 다 덮는다(실측)
DEFAULTS = {"posture": "stand", "pitch": 20.0, "dist": 4.0, "head": 0.0, "seed": 1, "n": 512,
            "background": None, "x": 0.5, "y": 0.8, "size": 0.3, "joints": {}}
CAM_LIMITS = {"pitch": (0.0, 89.0), "dist": (1.5, 20.0)}
JITTER = 6.0  # 시드가 비운 관절에 더하는 흔들림(도)
RESTARTS = ((60, 0, 0, 40), (0, 60, 0, 40), (120, 30, 0, 0), (30, 120, 0, 0), (-40, 0, 0, 60))  # 끌기 다시 풀기 시작점

# Blender 뼈: 이름 -> (kin 관절 틀, 메시 머리 점, 메시 꼬리 점, 꼬리가 닿을 kin 관절 또는 None). 뼈끼리 부모 없음
RIG = {"pelvis": ("root", "root", "waist", "waist"), "spine": ("waist", "waist", "neck", "neck"),
       "head": ("neck", "neck", "top", None)}
for _s in "lr":
    RIG |= {f"upperarm_{_s}": (f"shoulder_{_s}", f"shoulder_{_s}", f"elbow_{_s}", f"elbow_{_s}"),
            f"forearm_{_s}": (f"elbow_{_s}", f"elbow_{_s}", f"wrist_{_s}", f"wrist_{_s}"),
            f"hand_{_s}": (f"wrist_{_s}", f"wrist_{_s}", f"hand_{_s}", None),
            f"thigh_{_s}": (f"hip_{_s}", f"hip_{_s}", f"knee_{_s}", f"knee_{_s}"),
            f"shin_{_s}": (f"knee_{_s}", f"knee_{_s}", f"ankle_{_s}", f"ankle_{_s}"),
            f"foot_{_s}": (f"ankle_{_s}", f"ankle_{_s}", f"toe_{_s}", None)}
REST = {"shoulder": ("shoulder", "elbow"), "elbow": ("elbow", "wrist"), "wrist": ("elbow", "wrist"),  # 틀의 쉼 방향
        "hip": ("hip", "knee"), "knee": ("knee", "ankle"), "ankle": ("knee", "ankle")}


def mesh_point(name: str) -> np.ndarray:
    if name.endswith("_r"):
        return np.multiply(MESH[name[:-1] + "l"], (-1, 1, 1)).astype(float)
    return np.asarray(MESH[name], float)


def body_point(name: str) -> np.ndarray:
    """메시 점 -> 몸 틀(골반 원점)"""
    return U @ (mesh_point(name) - mesh_point("root"))


def _len(a, b):
    return float(np.linalg.norm(mesh_point(a) - mesh_point(b)))


UPPER, FORE = _len("shoulder_l", "elbow_l"), _len("elbow_l", "wrist_l")
THIGH, SHIN = _len("hip_l", "knee_l"), _len("knee_l", "ankle_l")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and bool(np.isfinite(v))


def _clip(v, lo, hi):
    return float(min(max(v, lo), hi))


def normalize(raw: dict) -> tuple:
    """입력 칸 검사 · 기본값 · 범위 자르기. 틀린 칸은 ValueError(종료 2). 관절 각 · pitch · dist는 잘라 쓰고
    clipped에 {asked, used}. 돌려준 입력을 다시 넣으면 같은 입력이 나온다"""
    if not isinstance(raw, dict):
        raise ValueError("입력은 JSON 객체여야 합니다")
    extra = set(raw) - set(DEFAULTS)
    if extra:
        raise ValueError(f"모르는 칸: {sorted(extra)}")
    inp = {k: raw[k] if raw.get(k) is not None else v for k, v in DEFAULTS.items()}
    if inp["posture"] not in POSTURES:
        raise ValueError("모르는 자세입니다. 있는 자세: " + " · ".join(POSTURES))
    for k in ("pitch", "dist", "head", "x", "y", "size"):
        if not _num(inp[k]):
            raise ValueError(f"{k}는 수여야 합니다")
    for k, lo, hi in (("seed", 0, 2**31 - 1), ("n", 64, 2048)):
        if not (isinstance(inp[k], int) and not isinstance(inp[k], bool) and lo <= inp[k] <= hi):
            raise ValueError(f"{k}는 {lo} ~ {hi} 정수여야 합니다")
    if not (0 <= inp["x"] <= 1 and 0 <= inp["y"] <= 1 and SIZE[0] <= inp["size"] <= SIZE[1]):
        raise ValueError(f"x · y는 0 ~ 1, size는 {SIZE[0]} ~ {SIZE[1]}이어야 합니다")
    if inp["background"] is not None and not isinstance(inp["background"], str):
        raise ValueError("background는 경로 글자여야 합니다")
    given = inp["joints"]
    if not isinstance(given, dict) or set(given) - set(LIMITS):
        raise ValueError("joints는 객체이고 이름은 " + " · ".join(LIMITS) + " 중 하나")
    clipped = {}
    for k, (lo, hi) in CAM_LIMITS.items():
        v = _clip(inp[k], lo, hi)
        if v != inp[k]:
            clipped[k] = {"asked": inp[k], "used": v}
        inp[k] = v
    inp["head"] = float(inp["head"]) % 360.0
    jit = np.random.default_rng(inp["seed"]).uniform(-JITTER, JITTER, (len(LIMITS), 3))  # 늘 같은 횟수로 뽑는다
    base = POSTURES[inp["posture"]]["joints"]
    joints = {}
    for (name, lim), d in zip(LIMITS.items(), jit):
        hinge = name in HINGE
        if name in given:
            v = given[name]
            if hinge and not _num(v) or not hinge and not (
                    isinstance(v, (list, tuple)) and len(v) == 3 and all(_num(a) for a in v)):
                raise ValueError(f"joints.{name}는 " + ("수 하나" if hinge else "수 3개 목록"))
            used = round(_clip(v, *lim), 2) if hinge else [round(_clip(a, *lm), 2) for a, lm in zip(v, lim)]
            if used != (round(v, 2) if hinge else [round(a, 2) for a in v]):
                clipped["joints." + name] = {"asked": v, "used": used}
        else:
            b = base.get(name, 0 if hinge else [0, 0, 0])
            used = round(_clip(b + d[0], *lim), 2) if hinge else [round(_clip(a + e, *lm), 2)
                                                                  for a, e, lm in zip(b, d, lim)]
        joints[name] = used
    inp["joints"] = joints
    return inp, clipped


def from_flat(raw: dict) -> dict:
    """등록표 꼴(FLAT 칸, 비운 칸 null) -> normalize가 받는 꼴. 한 관절의 축 일부만 주면 나머지 축은 자세 기본값(시드 흔들림 포함)"""
    rest = {k: v for k, v in raw.items() if k not in FLAT}
    given = {FLAT[k]: v for k, v in raw.items() if k in FLAT and v is not None}
    if not given:
        return rest
    base = normalize(rest | {"joints": {}})[0]["joints"]
    joints = dict(rest.get("joints") or {})
    for (j, i), v in given.items():
        if i is None:
            joints[j] = v
        else:
            joints[j] = list(joints.get(j) or base[j])
            joints[j][i] = v
    return rest | {"joints": joints}


def to_flat(joints: dict) -> dict:
    return {k: joints[j] if i is None else joints[j][i] for k, (j, i) in FLAT.items()}


def _rx(d):
    c, s = np.cos(np.radians(d)), np.sin(np.radians(d))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _ry(d):
    c, s = np.cos(np.radians(d)), np.sin(np.radians(d))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rz(d):
    c, s = np.cos(np.radians(d)), np.sin(np.radians(d))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def _ball(Rp, ang, side):
    """3축 관절 회전과 각마다 세계 회전 축. side: 몸 오른쪽 +1 · 왼쪽 -1 · 몸통 0"""
    f, a, t = ang
    if side:  # 어깨 · 엉덩이: 벌림 · 비틀기를 좌우 거울로
        r1, r2, r3, sg = _rx(f), _ry(-side * a), _rz(side * t), (1, -side, side)
    else:  # 목 · 허리: 앞으로 숙임이 +
        r1, r2, r3, sg = _rx(-f), _ry(a), _rz(t), (-1, 1, 1)
    axes = [sg[0] * Rp[:, 0], sg[1] * (Rp @ r1)[:, 1], sg[2] * (Rp @ r1 @ r2)[:, 2]]
    return Rp @ r1 @ r2 @ r3, axes


def pose(inp: dict) -> dict:
    """관절 정방향: 관절 틀 {이름: (자리, 회전)} · 각마다 회전 축 · 17점 3D · 보임 판정 여유 · 얼굴 점 바깥 방향"""
    J = inp["joints"]
    F = {"root": (np.zeros(3), _rz(inp["head"]) @ POSTURES[inp["posture"]]["base"])}
    axes = {}

    def put(name, parent, off, R):
        p, Rp = F[parent]
        F[name] = (p + Rp @ np.asarray(off, float), R)

    def ball(name, parent, off, side):
        R, axes[name] = _ball(F[parent][1], J[name], side)
        put(name, parent, off, R)

    ball("waist", "root", body_point("waist"), 0)
    ball("neck", "waist", body_point("neck") - body_point("waist"), 0)
    for s, side in (("r", 1), ("l", -1)):
        ball("shoulder_" + s, "waist", body_point("shoulder_" + s) - body_point("waist"), side)
        Rs = F["shoulder_" + s][1]
        axes["elbow_" + s] = [Rs[:, 0]]
        put("elbow_" + s, "shoulder_" + s, (0, 0, -UPPER), Rs @ _rx(J["elbow_" + s]))
        put("wrist_" + s, "elbow_" + s, (0, 0, -FORE), F["elbow_" + s][1])
        ball("hip_" + s, "root", body_point("hip_" + s), side)
        Rh = F["hip_" + s][1]
        axes["knee_" + s] = [-Rh[:, 0]]
        put("knee_" + s, "hip_" + s, (0, 0, -THIGH), Rh @ _rx(-J["knee_" + s]))
        put("ankle_" + s, "knee_" + s, (0, 0, -SHIN), F["knee_" + s][1])
    pn, Rn = F["neck"]
    hc = body_point("headc") - body_point("neck")
    kp, tol, nrm = [], [], []
    for name in KP_NAMES:
        side, part = name.split("_") if "_" in name else ("", name)
        s = "l" if side == "left" else "r"
        if part in ("nose", "eye", "ear"):
            off = body_point(part if part == "nose" else f"{part}_{s}") - body_point("neck")
            kp.append(pn + Rn @ off)
            nrm.append(Rn @ (off - hc))
            tol.append(0.03)
            continue
        kp.append(F[f"{part}_{s}"][0])
        nrm.append(np.zeros(3))
        tol.append({"shoulder": 0.14, "elbow": 0.07, "wrist": 0.06, "hip": 0.15, "knee": 0.09, "ankle": 0.08}[part])
    return {"frames": F, "axes": axes, "kp3": np.array(kp), "kp_tol": np.array(tol), "kp_normal": np.array(nrm)}


def _turn(a, b):
    """단위 벡터 a를 b로 돌리는 가장 작은 회전"""
    v, c = np.cross(a, b), float(a @ b)
    if np.linalg.norm(v) < 1e-12:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def bone_world(P: dict, bone: str) -> tuple:
    """Blender 뼈의 자세 변환: 메시 쉼 자세 점 m -> 세계 A @ (m - 머리 점) + p.
    A = 틀 회전 @ Q^T @ U, Q = kin 쉼 방향(아래)을 메시 쉼 방향(A 자세)으로 돌리는 회전(몸통 뼈는 단위)"""
    frame = RIG[bone][0]
    p, R = P["frames"][frame]
    key = frame.rsplit("_", 1)
    Q = np.eye(3)
    if key[0] in REST:
        a, b = (f"{n}_{key[1]}" for n in REST[key[0]])
        d = body_point(b) - body_point(a)
        Q = _turn(np.array([0, 0, -1.0]), d / np.linalg.norm(d))
    return R @ Q.T @ U, p


def camera(inp: dict, P: dict) -> dict:
    """골반(root)을 보는 카메라. pitch = 내려다보는 각, dist = 거리(선 키 = 1). 화면 배율은 dist에서 선 키가 FILL"""
    n, D, p = inp["n"], inp["dist"] * STATURE, np.radians(inp["pitch"])
    T = P["frames"]["root"][0]
    fwd = np.array([0, np.cos(p), -np.sin(p)])
    right = np.array([1.0, 0, 0])
    R = np.array([right, np.cross(fwd, right), fwd])  # 행 = 화면 x(오른쪽) · y(아래) · 시선
    return {"pos": T - D * fwd, "R": R, "f": FILL * n * D / STATURE, "c": (n - 1) / 2, "n": n, "dist_m": D}


def project(cam: dict, X) -> tuple:
    """세계 점 -> 화면 (u, v)와 시선 깊이 z(m)"""
    Xc = (np.atleast_2d(X) - cam["pos"]) @ cam["R"].T
    z = Xc[:, 2]
    return cam["f"] * Xc[:, :2] / z[:, None] + cam["c"], z


def keypoints(P: dict, cam: dict, zbuf: np.ndarray) -> np.ndarray:
    """17점 [x, y, 보임]. 보임 2 = 보임, 1 = 몸에 가림(얼굴 점은 카메라 반대쪽도), 0 = 화면 밖.
    zbuf = 시선 깊이(m, 빈 곳 inf)"""
    uv, z = project(cam, P["kp3"])
    n = cam["n"]
    out = []
    for (u, v), zi, tol, nr, X in zip(uv, z, P["kp_tol"], P["kp_normal"], P["kp3"]):
        if not (0 <= u <= n - 1 and 0 <= v <= n - 1) or zi <= 0:
            out.append([u, v, 0])
            continue
        hidden = zbuf[int(round(v)), int(round(u))] < zi - tol or nr @ (cam["pos"] - X) < 0
        out.append([u, v, 1 if hidden else 2])
    return np.array(out, float)


def mask_box(mask: np.ndarray):
    """실루엣 상자 [x1, y1, x2, y2](화소 경계 좌표, 끝 = max + 1). 비면 None"""
    ys, xs = np.nonzero(mask)
    if not xs.size:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def drag(inp: dict, kp: str, xy, iters: int = 80) -> tuple:
    """화면에서 kp를 xy(렌더 화면 좌표)로 끌 때 CHAIN 관절 각을 역으로 계산한다(감쇠 최소 제곱 + 범위 자르기).
    깊이는 정해지지 않으므로 지금 각에서 가장 적게 움직이는 쪽으로 간다. 돌려줌: (새 joints, 남은 거리 px)"""
    if kp not in CHAIN:
        raise ValueError("끌 수 있는 점: " + " · ".join(CHAIN))
    chain, i = CHAIN[kp], KP_NAMES.index(kp)
    goal = np.asarray(xy, float)
    lims = [lm for j in chain for lm in ((LIMITS[j],) if j in HINGE else LIMITS[j])]
    lo, hi = np.array([lm[0] for lm in lims], float), np.array([lm[1] for lm in lims], float)

    def unpack(th):
        q, k = dict(inp["joints"]), 0
        for j in chain:
            w = 1 if j in HINGE else 3
            v = [round(float(a), 2) for a in th[k:k + w]]
            q[j], k = (v[0] if j in HINGE else v), k + w
        return q

    def screen(th):
        q = inp | {"joints": unpack(th)}
        P = pose(q)
        return project(camera(q, P), P["kp3"][i])[0][0]

    def solve(th):
        cur = screen(th)
        err, lam = np.linalg.norm(goal - cur), 2.0
        for _ in range(iters):
            if err < 0.2:
                break
            Jm = np.stack([(screen(th + np.eye(len(th))[k] * 0.5) - cur) / 0.5 for k in range(len(th))], 1)
            step = Jm.T @ np.linalg.solve(Jm @ Jm.T + lam * lam * np.eye(2), goal - cur)
            step *= min(1.0, 20.0 / (np.abs(step).max() + 1e-12))  # 한 번에 20도까지
            th2 = np.clip(th + step, lo, hi)
            cur2 = screen(th2)
            err2 = np.linalg.norm(goal - cur2)
            if err2 < err:
                th, cur, err, lam = th2, cur2, err2, max(lam / 2, 0.05)
            else:
                lam *= 4
                if lam > 1e4:
                    break
        return th, err

    th0 = np.array([a for j in chain for a in np.atleast_1d(inp["joints"][j])], float)
    found = [solve(th0)]
    if found[0][1] > 1.0:  # 늘어뜨린 팔처럼 첫 움직임이 0인 자리 · 범위 끝: 몇 곳에서 다시 풀어 본다
        for o in RESTARTS:
            found.append(solve(np.clip(th0 + np.resize(o, len(th0)), lo, hi)))
    best = min(e for _, e in found)
    th, err = min((f for f in found if f[1] <= best + 0.5), key=lambda f: np.abs(f[0] - th0).sum())
    return unpack(th), float(err)
