"""조각 10 생성 도구의 순수 함수(numpy · cv2만, torch 없음): 깊이 틀 · 넓힘 · 붙이기 · 자동 탈락 판정 · 점수 · 조건 고르기 ·
장 계획(조각 15) · 사람 말 · 키 비율 · 프롬프트 · 시드 · 시간 · 구름 · 적외선 · 날씨 후처리 · 외부 코드(m3d_src, 이 저장소에 없음)에서
함수 골라 쓰기.
gen.py가 부르고 test_post.py가 시험한다

- 렌더 공간 = 3D 묶음의 n × n 화면(깊이 · 실루엣 · 생성 그림), 배경 공간 = 1280 × 720 배경. 둘 사이는 manifest 변형의
  place {k, t}: 배경 = k × 렌더 + t(Blender 엔진 run.place와 같은 식)
- 상자는 화소 경계 좌표 [x0, y0, x1, y1](끝 = max + 1, kin.mask_box와 같음)
- 그림자는 만들지 않는다
"""
import ast
import itertools
import math
import random
import re
from pathlib import Path

import cv2
import numpy as np

SPAN = 1.2  # 깊이 그림 범위(선 키 단위) = 2 × run.DEPTH_SPAN(Blender 엔진, 시험이 대조)
GROW = 28  # 생성 자리 = 계획 실루엣을 렌더 1024 기준 이만큼 넓힌 곳
PERSON_CONF, PICK_IOU = 0.25, 0.3  # 사람 없음: 확신도 · 계획 상자와 IoU 문턱
BG_TOL, BG_CHROMA, BG_MAX = 16, 12, 0.25  # 마스크에서 뺄 생성 바탕색 화소(조각 97): 채널 차 · 채도 문턱, 마스크의 이 비율 넘게 빠지면 그대로
MIN_PX, BLOB, FIT_IOU, FIT_AREA = 80, 0.6, 0.6, 1.5  # 작음 · 조각남 · 틀 어긋남 문턱(첫 실측 뒤 고칠 기본값)
ARM_FAR, HAND = 0.05, 0.5  # 팔 어긋남(조각 55): 든 팔의 손 자리(손목 + HAND × 팔뚝)에서 생성 사람 마스크까지 거리 > ARM_FAR ×
# √계획 넓이. 12-21 세 입력(눕기 · 앉기 · 서기) 36장: 손 빠짐 · 손 대신 물건 0.07 ~ 0.24, 팔이 그려진 장 0 ~ 0.04
# (ponytail: 세 입력 실측 문턱, 실제 작업 탈락률을 보고 고침)
ARMS = {1: "with one arm stretched straight out above the head",  # 머리 너머로 뻗은 팔 말(조각 55, docs/gen2d.md 18.3절)
        2: "with both arms stretched straight out above the head"}
BRIGHT = 110  # 날씨 직전 회색 평균이 이보다 크면 밝은 장면(빗줄기 대신 렌즈빗방울, 내리는 눈은 옅게)
GRAY_TOL = 2  # 화소마다 (가장 큰 - 가장 작은 채널) 평균이 이 아래면 무채색(적외선) 배경. 실측: 적외선 0 · 낮 컬러 32
SIGMA = np.array([.26, .25, .25, .35, .35, .79, .79, .72, .72, .62, .62, 1.07, 1.07, .87, .87, .89, .89]) / 10  # COCO 17점

ORDER = {  # 조건 칩(등록표 jobs.CONDITIONS와 같은 순서 · 기본값, 시험이 대조)
    "weather": ("맑음", "구름", "비", "눈"),
    "time": ("새벽", "아침", "점심", "해질녘", "저녁", "야간"),
    "camera": ("RGB", "적외선"),
}
DEFAULT = {"weather": "맑음", "time": "점심", "camera": "RGB"}  # 빈 칸
# 사람 칸(조각 15, 등록표 jobs.PERSON과 같은 순서, 시험이 대조). 무관 = 말하지 않음(조각 10 그림 그대로, 옛 묶음).
# 성별만(남 · 여), 나이 · 체형은 묶음 키 비율(manifest scale). 옛 묶음의 나이 칸은 picked가 읽고 버린다
PERSON = {"clothes": ("무관", "밝은", "어두운"), "gender": ("무관", "남", "여")}
WHO = {"무관": "a person", "남": "a man", "여": "a woman"}  # 자세 말 앞의 a person을 한 번만 바꾼다(사람을 두 번 말하면 옷을 흘림)
CLOTHES = {  # 옷 말. 어두운 = 어두운 옷 6 + 위아래 검은 옷 6
    "밝은": ("wearing a red jacket and blue jeans", "wearing a white shirt and black pants",
           "wearing a gray hoodie and light jeans", "wearing a navy coat and beige pants",
           "wearing a yellow jacket and gray pants", "wearing a light gray jacket and blue jeans",
           "wearing a white padded jacket and beige pants", "wearing a sky blue shirt and khaki pants"),
    "어두운": ("wearing a dark navy jacket and dark jeans", "wearing a charcoal gray coat and dark gray pants",
            "wearing a dark brown coat and dark pants", "wearing a dark green jacket and dark pants",
            "wearing a dark gray hoodie and black jeans", "wearing dark work clothes",
            "wearing a black jacket and black pants", "wearing a black hoodie and black pants",
            "wearing a black padded coat and black trousers", "dressed all in black, black top and black pants",
            "wearing a long black padded coat and black pants", "wearing a black tracksuit, black top and black pants")}
# 화면 속 키 비율 = 성별(기본값, 통계 원문 미확인) × 묶음 키 비율 scale(0.5 ~ 1). 묶음 size는 남 키라 모두 <= 1
HEIGHT = {"무관": 1, "남": 1, "여": 0.94}
HEAD = "CCTV security camera footage"
POSE = {  # 자세 말(등록표 jobs.POSTURES와 같은 열쇠, 시험이 대조). 의자는 붙지 않으므로 말하지 않는다
    "stand": "a person standing",
    "sit_chair": "a person sitting",
    "sit_floor": "a person sitting on the ground",
    "lying_back": "a person lying on the ground on their back",
    "lying_front": "a person lying face down on the ground",
    "lying_side_l": "a person lying on their side on the ground",  # 어느 쪽인지는 깊이 그림이 정한다
    "lying_side": "a person lying on their side on the ground",
}
SCENE = "daytime, outdoor"  # 카메라와 상관없이 컬러 낮으로 그린다(적외선 · 밤 말은 옷 없는 회색 마네킹, 같은 시드 비교 12-13).
# 적외선 무채색 · 시간은 붙인 뒤 후처리(apply_conditions)
TAIL = "full body visible, fully clothed, wearing shoes, sharp focus, clear full body, realistic"  # 끝말. 옷 · 신발이
# 빠지면 몸에 붙는 전신복 · 맨발로 그림(12-13 그림 확인)
ONE = re.compile(r"^(?:a|an|one)\s+person\s+(?:in|wearing)\s+", re.I)  # "a person in X" -> "wearing X"
# (자세 말과 사람을 두 번 말하면 옷을 흘림, 12-13 그림 확인)
# 붙인 뒤 사진 전체 후처리 값(m3_ext.post_dark 인자, 첫 실측 뒤 고칠 기본값). 점심 = 그대로
TIME = {"새벽": {"g": 1.3, "k": 0.65, "desat": 0.4, "noise": 2}, "아침": {"g": 1.05, "k": 0.92}, "점심": None,
        "해질녘": {"g": 1.1, "k": 0.8, "desat": 0.35, "noise": 2}, "저녁": {"g": 1.4, "k": 0.6, "desat": 0.5, "noise": 3},
        "야간": {"g": 1.8, "k": 0.42, "desat": 0.65, "noise": 4}}
DARK_TO = {"새벽": 75, "아침": 115, "해질녘": 85, "저녁": 55, "야간": 40}  # 시간마다 목표 회색 평균: 배경이 이미 어두우면
# 건너뛰고, 더 어두워지면 원래 그림과 섞어 여기까지만(12-13 그림 확인: 어두운 배경에 또 어둡게 -> 사람이 안 보임). 첫 값
IR_FLOOR = 70  # 적외선 카메라는 조명이 가까운 곳을 밝힌다: 시간 목표를 이보다 어둡게 하지 않음
CLOUD = {"g": 1, "k": 0.88, "desat": 0.3}
IR = {"g": 1, "k": 1, "gray": True}
IR_LIFT = 0.6  # 적외선 + 어두운 장면: 붙인 사람만 감마 0.6(카메라 적외선 조명이 가까운 사람을 밝힘. 없으면 검은 덩어리,
# 12-13 그림 확인)
WEATHER = {"비": ("비", "렌즈빗방울")}  # (어두운 장면, 밝은 장면)의 weather.apply 종류. 눈은 SNOW_LOOK
SNOW_V = 2  # weather.SNOW_V(합성눈 세기)
GAIN = {"비": 0.5, "합성눈": 0.6}  # 컬러 카메라에서 빗줄기 · 내리는 눈을 이만큼만(적외선은 하얗게 다)
BRIGHT_GAIN = 0.5  # 밝은 장면에서는 한 번 더 곱함(밝을 때 내리는 눈은 잘 안 찍힘)
SNOW_LOOK = ("안개", "덮임", "합성눈")  # 눈 장 차례대로: 밝은 안개 + 쌓인 눈 · 쌓인 눈만 · 내리는 눈 + 쌓인 눈
SNOW_PROMPT = {  # 눈 덮인 배경 다시 그리기 말(인페인트 마스크 전체 + canny, 배경이 무채색 적외선인가). 카메라 · 지붕을 말하면 그것을 그려 넣음(12-13 실측)
    False: "outdoor scene in winter after heavy snowfall, the ground and grass completely covered with thick white snow, "
           "overcast daylight, realistic photo",
    True: "black-and-white infrared night vision, outdoor scene after heavy snowfall, the ground completely covered with "
          "thick snow, winter, realistic"}
HARM = {"cmove": 0.15, "clo": 0.8, "llo": 0.85}  # img_box.harmonize 인자(그 코드의 기본값은 옷 색이 둘레 색으로 바뀌고
# 비쳐 보임, 12-13 그림 확인)


def ctrl_depth(d16, smooth: float = 0) -> np.ndarray:
    """엔진 깊이(16비트, 값 = 1 + 65534 × (far - z) ÷ (far - near), 빈 곳 0) -> mann3d 깊이 틀(가까울수록 밝음,
    선 키 1만큼 뒤마다 150 어두워짐, 몸은 90 ~ 255, 바탕 0, 흐림 σ 1) 3채널 uint8. smooth > 0이면 몸 안 깊이만 σ smooth로
    흐린다(맨몸 근육 굴곡을 지움, 실루엣 그대로)"""
    d = d16.astype(np.float32)
    body = d > 0
    v = np.zeros_like(d)
    if body.any():
        v[body] = np.clip(255 - 150 * (d[body].max() - d[body]) / (65534 / SPAN), 90, 255)
        if smooth > 0:  # 몸 안 평균(몸 밖 0이 섞이지 않게 나눔)
            b = body.astype(np.float32)
            v = np.where(body, cv2.GaussianBlur(v, (0, 0), smooth) / np.maximum(cv2.GaussianBlur(b, (0, 0), smooth), 1e-6), 0)
    v = cv2.GaussianBlur(v, (0, 0), 1.0).round().astype(np.uint8)
    return np.repeat(v[..., None], 3, 2)


def grow_px(n: int) -> int:
    return round(GROW * n / 1024)


def grow(mask, r: int) -> np.ndarray:
    """지름 2r + 1 타원으로 넓힌 bool"""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    return cv2.dilate(mask.astype(np.uint8), k) > 0


def edge(mask) -> bool:
    """바깥 1px 줄에 닿는가"""
    return bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())


def box_of(mask):
    ys, xs = np.nonzero(mask)
    if not xs.size:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def iou(a, b) -> float:
    iw, ih = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    inter = max(iw, 0) * max(ih, 0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return float(inter / union) if union > 0 else 0.0


def around(box, w: int, h: int) -> tuple:
    """상자를 사방 25% 넓혀 그림 안으로 자른 정수 자리 (x0, y0, x1, y1): 색 맞춤 · 보임 재기 자리"""
    bw, bh = box[2] - box[0], box[3] - box[1]
    return (max(int(np.floor(box[0] - 0.25 * bw)), 0), max(int(np.floor(box[1] - 0.25 * bh)), 0),
            min(int(np.ceil(box[2] + 0.25 * bw)), w), min(int(np.ceil(box[3] + 0.25 * bh)), h))


def warp(img, place: dict, wh: tuple, interp=cv2.INTER_LINEAR) -> np.ndarray:
    """렌더 공간 -> 배경 공간(wh = (폭, 높이)): [[k, 0, tx], [0, k, ty]] affine(run.place와 같은 식).
    INTER_AREA이고 줄일 때(k < 1)는 먼저 INTER_AREA로 줄인 뒤 남은 몫만 옮긴다(warpAffine에는 AREA가 없어 계단이 생김)"""
    k, (tx, ty) = float(place["k"]), (float(v) for v in place["t"])
    if interp == cv2.INTER_AREA and k < 1:
        h, w = img.shape[:2]
        img = cv2.resize(img, (max(round(w * k), 1), max(round(h * k), 1)), interpolation=cv2.INTER_AREA)
        sx, sy = k * w / img.shape[1], k * h / img.shape[0]  # 줄인 그림 화소 j의 가운데 = 렌더 (j + 0.5) / k' - 0.5
        m = [[sx, 0, 0.5 * sx - 0.5 * k + tx], [0, sy, 0.5 * sy - 0.5 * k + ty]]
    else:
        m = [[k, 0, tx], [0, k, ty]]
    return cv2.warpAffine(img, np.float64(m), wh, flags=cv2.INTER_LINEAR if interp == cv2.INTER_AREA else interp)


def plain(bg, mask_bg, n: int) -> np.ndarray:
    """붙일 자리(배경 공간 bool)의 평균 밝기로 채운 무채색 n × n(비면 배경 전체): 생성 바탕. 색 바탕이면 그 색이
    사람에 번진다(초록 바탕 -> 초록 옷)"""
    px = bg[mask_bg] if mask_bg.any() else bg.reshape(-1, 3)
    return np.full((n, n, 3), round(float(cv2.cvtColor(px.reshape(-1, 1, 3), cv2.COLOR_BGR2GRAY).mean())), np.uint8)


def canny(img) -> np.ndarray:
    """윤곽선만 흰색(255)인 3채널 그림: 눈 덮인 배경을 다시 그릴 때 장면 구조를 지키는 조건(ControlNet Union)"""
    e = cv2.Canny(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 100, 200)
    return np.repeat(e[..., None], 3, 2)


def largest(m) -> np.ndarray:
    """가장 큰 덩어리만(떨어진 조각이 배경에 얼룩으로 붙지 않게)"""
    k, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    return lab == 1 + int(st[1:, cv2.CC_STAT_AREA].argmax()) if k > 1 else m.astype(bool)


def off_canvas(mask, gen, plain) -> np.ndarray:
    """사람 마스크(렌더 공간 bool)가 물고 온 생성 바탕(plain: 무채색 한 값)을 뺀다(조각 97). 바탕색 화소 = 바탕과 채널 차
    BG_TOL · 채도 BG_CHROMA 안. 마스크 바깥 줄과 이어진 덩어리만 빼서 사람 안쪽 회색은 둔다. 붙인 뒤 적외선 밝히기가 그 회색을
    흰 덩어리 · 흰 테로 만든다(12-23 실측: 손 끝 · 머리 옆, 마스크의 8 ~ 9%)
    ponytail: 바탕과 같은 회색 옷이 가장자리에 닿으면 같이 빠진다. BG_MAX보다 많이 빠지면 손대지 않는 것으로만 막음(옷 색을 따로 가려야 하면 질감으로)"""
    m, x = mask.astype(bool), gen.astype(np.int16)
    like = m & (np.abs(x - int(plain[0, 0, 0])).max(2) <= BG_TOL) & (x.max(2) - x.min(2) <= BG_CHROMA)
    lab = cv2.connectedComponents(like.astype(np.uint8))[1]
    rim = like & (cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) == 0)
    cut = like & np.isin(lab, np.unique(lab[rim]))
    return m if cut.sum() > BG_MAX * m.sum() else m & ~cut


def gray(img) -> bool:
    """무채색(적외선) 그림인가"""
    x = img.astype(np.int16)
    return float((x.max(2) - x.min(2)).mean()) < GRAY_TOL


def pick(boxes, confs, plan_box, area) -> tuple:
    """(고른 번호 | None, 사유 | None). 사람 없음: 확신도 0.25 이상이 없거나 계획 상자와 IoU 최대 < 0.3.
    2명 이상: 상자 가운데가 생성 자리(area, 렌더 공간 bool) 안에 든 사람이 2명 이상"""
    ok = [i for i, c in enumerate(confs) if c >= PERSON_CONF]
    if not ok:
        return None, "사람 없음"
    best = max(ok, key=lambda i: iou(boxes[i], plan_box))
    if iou(boxes[best], plan_box) < PICK_IOU:
        return None, "사람 없음"
    h, w = area.shape
    inside = sum(bool(area[min(max(int((b[1] + b[3]) / 2), 0), h - 1), min(max(int((b[0] + b[2]) / 2), 0), w - 1)])
                 for b in (boxes[i] for i in ok))
    return (None, "2명 이상") if inside >= 2 else (best, None)


def plan_kp(row: dict) -> np.ndarray:
    """계획 관절(17, 2)을 렌더 공간으로: 배경 = k × 렌더 + t(shrink해도 같음)"""
    return (np.array(row["kp_bg"], float)[:, :2] - np.array(row["place"]["t"], float)) / float(row["place"]["k"])


def raised(kp, vis) -> list:
    """머리 너머로 든 팔의 손목 번호(9 · 10, 조각 55): 보이는 손목이 몸통 축(엉덩이 -> 어깨)으로 얼굴 점보다 멀면"""
    kp, vis = np.asarray(kp, float)[:, :2], np.asarray(vis, bool)
    top, low = kp[5:7].mean(0), kp[11:13].mean(0)
    span = float(np.linalg.norm(top - low))
    if span < 1e-6:
        return []
    u = (top - low) / span
    head = float(((kp[:5] - top) @ u).max())
    return [w for w in (9, 10) if vis[w] and float((kp[w] - top) @ u) > head]


# 얼굴 방향 말(조각 64): 깊이 그림은 앞모습 · 뒷모습이 거의 같아 3D가 정한 얼굴 점 보임으로 알린다
FACE = {"front": "facing the camera, face visible",
        "back": "facing away from the camera, back of the head toward the camera, face not visible",
        "side": "head turned to the side, face seen in profile"}


def face(sc) -> str:
    """계획 얼굴 방향 말(조각 64): 코 · 두 눈의 보임(sc 2 보임 · 1 카메라 반대쪽 · 0 화면 밖, Blender kin.keypoints)이 다 2면 앞, 다 1이면
    뒤(뒤통수), 섞이면 옆. 화면 밖이 있거나 보임 꼴이 아니면(옛 묶음의 확신도) 빈 글"""
    s = [float(v) for v in sc[:3]]
    if not all(v in (1, 2) for v in s):
        return ""
    seen = sum(v == 2 for v in s)
    return FACE["front" if seen == 3 else "back" if seen == 0 else "side"]


FACE_CONF = 0.5  # 얼굴 방향 탈락(조각 66): 자세 모델 코 · 눈 확신도 >= 이면 보임(12-21 옆으로 누움 31장: 뒤통수 장 0 ~ 1개, 얼굴
# 그린 장 3개. ponytail: 한 자세 실측 문턱, 실제 작업 탈락률을 보고 고침)


def check_face(sc, conf) -> str | None:
    """얼굴 방향 어긋남(조각 66): 계획(face)이 앞인데 자세 모델 코 · 두 눈 가운데 보임(conf >= FACE_CONF)이 1개 이하, 뒤인데 2개 이상이면.
    옆 · 얼굴 점이 화면 밖인 계획 · 옛 묶음 · 확신도 없음(conf None)은 재지 않는다(옆은 먼 눈도 확신도가 높게 나옴, 12-21)"""
    want = face(sc)
    if conf is None or want not in (FACE["front"], FACE["back"]):
        return None
    seen = sum(float(c) >= FACE_CONF for c in conf[:3])
    return "얼굴 방향" if (seen <= 1 if want == FACE["front"] else seen >= 2) else None


def pose_of(poses, box) -> tuple:
    """자세 모델 사람들 [(상자, 관절, 확신도)] 가운데 고른 사람 상자와 IoU가 가장 큰 사람의 (관절, 확신도). IoU < PICK_IOU면 (None, None)"""
    best = max(poses, key=lambda p: iou(p[0], box), default=None)
    return (best[1], best[2]) if best is not None and iou(best[0], box) >= PICK_IOU else (None, None)


def arms(kp, vis) -> str:
    """든 팔 말(조각 55). 없으면 빈 글. 실루엣만으로는 가는 팔 자리에 다른 물건이 그려져서(12-21 비교) 말로도 팔이라고 알린다"""
    return ARMS.get(len(raised(kp, vis)), "")


def check_arms(m, plan, vis, area) -> str | None:
    """팔 어긋남(조각 55): 든 팔(raised)마다 손 자리에서 고른 사람 마스크(렌더 공간 bool)까지 거리 / √넓이가 ARM_FAR보다 크면.
    손 자리 = 손목 + HAND × (손목 - 팔꿈치), 팔꿈치가 안 보이면 손목. 든 팔이 없으면 재지 않는다. 자세 모델 손목은 쓰지 않는다
    (앉기 · 눕기 자세를 잘못 읽어 팔이 그려진 장도 떨어뜨림, 12-21)"""
    up = raised(plan, vis)
    if not up or area <= 0:
        return None
    m = np.asarray(m, bool)
    dist = cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, 5)  # 마스크까지 거리(안이면 0)
    for w in up:
        x, y = plan[w] + HAND * (plan[w] - plan[w - 2]) if vis[w - 2] else plan[w]
        x, y = min(max(round(x), 0), m.shape[1] - 1), min(max(round(y), 0), m.shape[0] - 1)
        if dist[y, x] / math.sqrt(area) > ARM_FAR:
            return "팔 어긋남"
    return None


def check_mask(m, plan) -> tuple:
    """고른 사람 마스크(렌더 공간 bool) 대 계획 실루엣 -> (사유 | None, {mask_iou, area_ratio}).
    차례: 작음(80px 미만) · 조각남(가장 큰 덩어리 < 60%) · 생성 잘림(가장자리에 닿음) · 틀 어긋남(IoU < 0.6 또는 넓이비 > 1.5)"""
    m, plan = m.astype(bool), plan.astype(bool)
    a, p = int(m.sum()), int(plan.sum())
    union = int((m | plan).sum())
    met = {"mask_iou": round(float((m & plan).sum() / union), 4) if union else 0.0,
           "area_ratio": round(max(a, p) / max(min(a, p), 1), 4)}
    if a < MIN_PX:
        return "작음", met
    k, _, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    if k > 2 and st[1:, cv2.CC_STAT_AREA].max() < BLOB * a:
        return "조각남", met
    if edge(m):
        return "생성 잘림", met
    if met["mask_iou"] < FIT_IOU or met["area_ratio"] > FIT_AREA:
        return "틀 어긋남", met
    return None, met


def oks(pred, plan, vis, area):
    """COCO OKS(17점): pred · plan = 렌더 공간 (17, 2), vis = 계획에서 보이는 점, area = 계획 실루엣 넓이(px). 못 재면 None"""
    vis = np.asarray(vis, bool)
    if pred is None or not vis.any() or area <= 0:
        return None
    d2 = ((np.asarray(pred, float)[:, :2] - np.asarray(plan, float)[:, :2]) ** 2).sum(1)
    return float(np.exp(-d2 / (2 * area * (2 * SIGMA) ** 2))[vis].mean())


def picked(cond: dict) -> dict:
    """manifest conditions(칩 목록) -> {칸: [고른 값]}(ORDER 3칸 다음 PERSON 2칸, 값은 등록표 순). 빠짐 · 빈 목록은 ORDER 칸 DEFAULT ·
    PERSON 칸 무관(사람 칸 없는 옛 manifest). 목록이 아니거나 모르는 값이면 ValueError.
    등록표에 없는 칸(옛 묶음의 age)은 보지 않는다"""
    out = {}
    for key, opts in (ORDER | PERSON).items():
        got = cond.get(key) or [DEFAULT.get(key, "무관")]
        if not isinstance(got, list) or any(v not in opts for v in got):
            raise ValueError(f"조건 값이 맞지 않습니다: {key}")
        out[key] = [v for v in opts if v in got]
    return out


def plan(dims: dict, count: int, seed: int, first=()) -> list:
    """장 계획(dims = {"view": [보기 번호], 칸: [고른 값]}) -> [{칸: 값}] count줄. count >= 경우 수 K면 모든 경우를 count // K번 +
    나머지, 나머지는 차원마다 값별 장 수 차 1 안. 입력만으로 정해진다(작업마다 다시 세어도 같음). 1 · 2번 = 샘플(첫 줄 + 첫 줄과
    다른 차원 수가 가장 많은 줄, 같으면 앞 번호). first = 샘플 k번의 보기 번호들(조각 62, 사용자가 고른 몸 방향): 그 보기 줄 가운데서
    고르고, 계획에 없으면(N < K) 그 자리 줄의 보기만 바꾼다(그 보기 장 수가 1 어긋남)"""
    keys, vals = list(dims), list(dims.values())
    full, rest = divmod(count, math.prod(map(len, vals)))
    rng = random.Random(seed)
    rows = [*itertools.product(*vals)] * full  # N >= K: 모든 경우를 full번
    cols = []
    for v in vals:  # 나머지: 차원마다 값별 장 수 차 1 안, 앞 값만 몰리지 않게 값 순서도 섞음
        vv = rng.sample(v, len(v))
        cols.append(rng.sample([vv[i % len(v)] for i in range(rest)], rest))
    rows += zip(*cols)
    rng.shuffle(rows)
    vi = keys.index("view")
    for k in range(min(2, len(rows))):  # 샘플 = 첫 줄 + 첫 줄과 다른 차원 수가 가장 많은 줄(같으면 앞 번호), 고른 보기가 있으면 그 안에서
        want = (first[k] if k < len(first) else None) or None  # 빈 목록 = 고르지 않음
        if want is None and k == 0:
            continue
        got = [j for j in range(k, len(rows)) if want is None or rows[j][vi] in want]
        if got:
            rows.insert(k, rows.pop(max(got, key=lambda j: (k and sum(a != b for a, b in zip(rows[0], rows[j])), -j))))
        else:
            rows[k] = (*rows[k][:vi], want[0], *rows[k][vi + 1:])
    # ponytail: 차원마다 고르게일 뿐, 두 차원 교차 칸(예 아이 × 야간)은 비거나 치우칠 수 있음. 짝 전부가 필요하면 직교표
    return [dict(zip(keys, r)) for r in rows]


def height(cond: dict) -> float:
    """성별 키 비율(<= 1, 묶음 키 비율 scale은 부르는 쪽이 곱함). 사람 칸이 없으면 1"""
    return HEIGHT[cond.get("gender", "무관")]


def person_seed(seed: int, cond: dict) -> int:
    """같은 사람(묶음 시드 · 성별 · 옷)의 말 시드: 조건 · 보기가 달라도 같은 옷 말(한 사람의 다각도). 글자 시드라 실행마다 같음"""
    return random.Random(f"{seed}|{cond.get('gender', '무관')}|{cond.get('clothes', '무관')}").randrange(2 ** 31)


def shrink(row: dict, r: float) -> dict:
    """묶음 변형 행을 발밑(box_bg 가로 가운데 · 아래 끝) 고정으로 r배(새 dict, 원래 행 그대로). place k' = r k · t' = r t + (1 - r) A,
    box_bg · kp_bg = A + r (값 - A). 렌더 공간(깊이 · 실루엣 · 자동 탈락)은 그대로이고 (kp_bg - t) / k가 같아 OKS도 그대로"""
    if r == 1:
        return dict(row)
    x0, y0, x1, y1 = row["box_bg"]
    ax, ay = (x0 + x1) / 2, y1

    def at(x, y):
        return [ax + r * (x - ax), ay + r * (y - ay)]

    k, (tx, ty) = row["place"]["k"], row["place"]["t"]
    return row | {"place": row["place"] | {"k": r * k, "t": [r * tx + (1 - r) * ax, r * ty + (1 - r) * ay]},
                  "box_bg": [round(v, 2) for v in at(x0, y0) + at(x1, y1)],
                  "kp_bg": [at(*p[:2]) + list(p[2:]) for p in row["kp_bg"]]}


def words(posture: str, cond: dict | None = None, seed: int = 0, arm: str = "", look: str = "") -> str:
    """장마다 바뀌는 조각: 사람 + 자세 말(a person을 WHO로 한 번만 바꿈) + 팔 말(arms, 조각 55) + 얼굴 방향 말(face, 조각 64) + 옷 말(무관이면 없음).
    seed = 그 장 첫 시도 시드(seed + 1000 i를 문구 수로 나눈 나머지로 고르면 장마다 같은 문구라 Random으로 고른다)"""
    c = cond or {}
    said = POSE[posture].replace("a person", WHO[c.get("gender", "무관")], 1) + (f" {arm}" if arm else "") + (f", {look}" if look else "")
    wear = c.get("clothes", "무관")
    return said if wear == "무관" else f"{said}, {random.Random(seed).choice(CLOTHES[wear])}"


def frame(user: str) -> dict:
    """장마다 같은 조각(결과 prompt_frame): 실제 말 = ", ".join(head · words · user · scene · tail, 빈 것 뺌)"""
    return {"head": HEAD, "user": ONE.sub("wearing ", user.strip()), "scene": SCENE, "tail": TAIL}


def prompt(posture: str, user: str, cond: dict | None = None, seed: int = 0, arm: str = "", look: str = "") -> str:
    """고정 머리말 + 사람 · 자세 · 옷 말 + 사용자 글 + 장면 말 + 끝말(빈 것 뺌). 카메라 · 시간 · 날씨는 후처리가 맡아 말하지 않는다.
    사람 3칸이 없거나 다 무관이면 조각 10 말과 같다"""
    f = frame(user)
    return ", ".join(p for p in (f["head"], words(posture, cond, seed, arm, look), f["user"], f["scene"], f["tail"]) if p)


def seeds(seed: int, i: int, tries: int = 4) -> list:
    """변형 i의 시도별 시드: 재시도는 시드만 바꾼다"""
    return [seed + 1000 * i + k for k in range(tries)]


def layer(gen, alpha, place: dict, wh: tuple) -> tuple:
    """생성 그림(렌더 공간)의 사람 층: 투명도 1px 깎기 -> 배경 공간(wh = (폭, 높이))으로.
    -> (색 float32 (h, w, 3), 투명도 float32 (h, w)). 색 맞춤 · 조건 후처리 전(영상 합성이 프레임마다 다시 붙임, 조각 13)"""
    a = cv2.erode(alpha.astype(np.float32), np.ones((3, 3), np.uint8))
    a_bg = np.clip(warp(a, place, wh, cv2.INTER_AREA), 0, 1).astype(np.float32)
    return warp(gen.astype(np.float32), place, wh, cv2.INTER_AREA), a_bg


def blend(bg, g_bg, a_bg, harmonize, rng) -> np.ndarray:
    """배경 공간 층을 배경에: 사람 상자(투명도 > 0.5)를 사방 25% 넓힌 자리에서 harmonize(사람, 투명도, 둘레, rng)로
    색 맞춤 -> 섞기. 빈 층이면 배경 그대로(사본)"""
    h, w = bg.shape[:2]
    out = bg.copy()
    box = box_of(a_bg > 0.5)
    if box is None:
        return out
    x0, y0, x1, y1 = around(box, w, h)
    roi = bg[y0:y1, x0:x1].astype(np.float32)
    aa = a_bg[y0:y1, x0:x1, None]
    small = harmonize(g_bg[y0:y1, x0:x1], aa, roi, rng)
    out[y0:y1, x0:x1] = np.clip(roi * (1 - aa) + small * aa, 0, 255).round().astype(np.uint8)
    return out


def paste(bg, gen, alpha, place: dict, harmonize, rng) -> tuple:
    """생성 그림(렌더 공간)의 사람을 배경에: layer -> blend. -> (그림 uint8, 배경 공간 투명도 float32)"""
    g_bg, a_bg = layer(gen, alpha, place, bg.shape[1::-1])
    return blend(bg, g_bg, a_bg, harmonize, rng), a_bg


def layer_png(g_bg, a_bg) -> np.ndarray:
    """층 -> png로 쓸 BGRA uint8(투명도 0인 곳의 색은 0: 파일이 작게)"""
    a = np.clip(a_bg * 255, 0, 255).round()
    g = np.clip(g_bg, 0, 255).round() * (a > 0)[..., None]
    return np.dstack([g, a]).astype(np.uint8)


def from_png(bgra) -> tuple:
    """층 png(BGRA uint8) -> (색 float32, 투명도 float32 0 ~ 1)"""
    return bgra[..., :3].astype(np.float32), bgra[..., 3].astype(np.float32) / 255


def finite(xs) -> list:
    """NaN · 무한대 -> None(사람이 화면을 다 덮으면 둘레가 없어 둘레와의 밝기 차를 못 잰다)"""
    return [x if x is not None and math.isfinite(x) else None for x in xs]


def luma(img) -> float:
    return float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean())


def mix(a, b, w: float) -> np.ndarray:
    """a × (1 - w) + b × w, uint8"""
    return np.clip(a.astype(np.float32) * (1 - w) + b.astype(np.float32) * w, 0, 255).round().astype(np.uint8)


def apply_conditions(img, box, combo: dict, seed: int, ext: dict, gray_bg: bool = False, look=None, alpha=None) -> tuple:
    """붙인 뒤 사진 전체: 시간 -> 구름 -> 적외선 -> 날씨. ext = {"post_dark": m3_ext.post_dark, "weather": weather 모듈}.
    시간: 회색 평균이 DARK_TO(적외선은 IR_FLOOR 이상)보다 크면 어둡게 하되 그 아래로는 원래 그림과 섞어 목표까지만.
    무채색 배경(gray_bg, 실제 적외선 영상)은 시간을 건너뛰고 카메라를 적외선으로 본다. 적외선이고 장면이 어두우면(회색 평균
    <= BRIGHT) 붙인 사람(alpha, 배경 공간 0 ~ 1. 0.5 이하는 0, 1에서 다)만 감마 IR_LIFT로 밝힌다.
    날씨: 비는 직전 그림이 밝으면(회색 평균 > 110) 빗줄기 대신 렌즈빗방울(weather.SOFT), 눈은 look(SNOW_LOOK, 없으면
    내리는 눈). 컬러 카메라의 빗줄기 · 내리는 눈은 GAIN만큼(밝으면 BRIGHT_GAIN 더). -> (그림, 적용 목록)"""
    done, ir = [], gray_bg or combo["camera"] == "적외선"
    for name, prm in ((combo["time"], None if gray_bg else TIME[combo["time"]]),
                      ("구름", CLOUD if combo["weather"] == "구름" else None), ("적외선", IR if ir else None)):
        if not prm:
            continue
        src = luma(img)
        to = max(DARK_TO[name], IR_FLOOR if ir else 0) if name in DARK_TO else 0
        if src <= to:  # 이미 그만큼 어두움
            continue
        out = ext["post_dark"](img, prm | {"seed": seed})
        got = luma(out)
        img = mix(img, out, (src - to) / (src - got)) if got < to else out
        done.append(name)
    if ir and alpha is not None and luma(img) <= BRIGHT:
        # 반 넘게 사람인 곳만: 가장자리(배경이 섞인 곳)까지 밝히면 밝은 테두리(12-13 그림 확인)
        f, a = img.astype(np.float32) / 255, np.clip(alpha.astype(np.float32) * 2 - 1, 0, 1)[..., None]
        img = np.clip((f * (1 - a) + f ** IR_LIFT * a) * 255, 0, 255).round().astype(np.uint8)
    w = combo["weather"]
    if w in ("비", "눈"):
        bright = luma(img) > BRIGHT
        kind = WEATHER[w][bright] if w == "비" else (look or "합성눈")
        if kind != "덮임":
            wx = ext["weather"]
            wx.SOFT, wx.SNOW_V = bright and kind != "안개", SNOW_V  # 모듈 전역: 장마다 부르기 전에 정한다. 눈 안개는 밝은 안개
            out = wx.apply(img, kind, np.random.default_rng(seed), box=box)
            gain = 1.0 if ir or kind not in GAIN else GAIN[kind] * (BRIGHT_GAIN if bright else 1.0)
            img = out if gain == 1.0 else mix(img, out, gain)
            done.append(kind)
    return img, done


def load_src(path, names) -> dict:
    """외부 코드 파일에서 이름이 맞는 최상위 함수 · 대입만 골라 {np, cv2} 이름공간에서 실행(꼭대기의 torch · ultralytics를 부르지 않게).
    없는 이름은 KeyError"""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    keep = [s for s in tree.body if isinstance(s, ast.FunctionDef) and s.name in names
            or isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in s.targets)]
    ns = {"np": np, "cv2": cv2}
    exec(compile(ast.Module(keep, []), str(path), "exec"), ns)  # noqa: S102  (서버 config m3d_src의 외부 코드)
    return {k: ns[k] for k in names}
