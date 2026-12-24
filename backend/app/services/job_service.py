"""긴 작업 실행기: 등록표 · 칸 검사 · 실행(bwrap) · 진행 기록 · 취소 · 재시작 정리 · GPU 0 확인 · 올리기 · 받기 경로 검사"""
import asyncio
import contextlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

from app.services.turn_service import DASH, Session, child_env, kill_if_same, kill_proc, loads, now_iso, proc_identity

TOOLS_DIR = DASH.parent / "tools"
DEFAULTS = {"bwrap": "bwrap", "nvidia_smi": ["nvidia-smi"], "gpu_uuid": None, "gpu_idle_mib": 1024, "cpu_slots": 8,
            "m3d_python": None, "m3d_src": None, "blender_exe": None, "hbm_blend": None,
            "zimage_python": None, "zimage_model": None, "zimage_controlnet": None, "yolo_seg": None, "yolo_pose": None,
            "gpu_queue_runners": None, "gpu_resident_mib": 0, "raw_root": None}
PATH_KEYS = ("m3d_python", "m3d_src", "blender_exe", "hbm_blend", "zimage_python", "zimage_model", "zimage_controlnet",
             "yolo_seg", "yolo_pose", "raw_root")
# 조각 10 생성(zimage_gen · 흐름 yolo_synth)이 켜지는 config 칸: 하나라도 없으면 생성 꺼짐(합성 탭은 3D 묶음만)
GEN_KEYS = ("m3d_python", "m3d_src", "blender_exe", "hbm_blend", "zimage_python", "zimage_model", "zimage_controlnet",
            "yolo_seg", "yolo_pose", "gpu_queue_runners", "gpu_uuid")
# 장비마다 맞출 값이 아닌 것은 모듈 상수(시험은 바꿔 끼운다)
UPLOAD_MAX = 50 << 20
UPLOAD_EXTS = ("png", "jpg", "jpeg", "webp", "json", "txt", "csv", "mp4", "webm")
GPU_ATTACH_S = 120
GPU_POLL_S = 5
QUEUE_POLL_S = 1  # 생성 감시가 학습 큐를 보는 간격(학습이 GPU를 잡기 전에 비키게, nvidia-smi보다 자주)
GPU_QUERY_S = 5
LOG_CAP = 10_000
LINE_MAX = 64 << 10
RESULT_MAX = 64 << 10
FILES_CAP = 200
DONE_LIST = 50
EVENTS_PAGE = 500
UPLOADS_LIST = 2000  # 목록에 보이는 올린 파일(최근 것부터). 배경을 폴더째 올리면 수백 장
ACTIVE = ("running", "stopping")
SUMMARY = ("id", "tool", "label", "status", "progress", "msg", "gpu", "threads", "sandbox", "rc", "reason", "pid",
           "created", "started", "ended")
THREAD_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
RUN_USER = Path(f"/run/user/{os.getuid()}") if hasattr(os, "getuid") else None  # 칸 안에서 가리는 사용자 런타임 폴더(조각 48)
GPU_UUID = re.compile(r"GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
GPU_QUERY = "--query-gpu=index,uuid,memory.used,memory.total"
APP_QUERY = "--query-compute-apps=gpu_uuid,pid,used_memory"
CSV = "--format=csv,noheader,nounits"
GPU_BUSY = "GPU 작업이 이미 도는 중입니다"
YIELD = "다른 프로세스가 GPU 0을 쓰기 시작해 비켰습니다"
RESIDENT_GREW = "상주 프로세스가 GPU 0을 더 쓰기 시작해 비켰습니다"
QUEUE_BUSY = "학습 큐가 학습 중"
QUEUE_OPEN = ("멈춤", "빔")  # 생성이 GPU 0을 써도 되는 큐 상태
QUEUE_BACK = "학습 큐가 다시 돌아 비켰습니다"
JOB_ID = re.compile(r"[0-9a-f]{32}")
# 확장자는 ASCII 글자로만 맞춘다(대소문자 무시 일치는 켈빈 기호 · 긴 s 같은 글자를 k · s로 받는다)
UPLOAD_NAME = re.compile(r"\w[\w .()-]*\.([A-Za-z0-9]+)")
BG_DIR = ("design", "backgrounds")  # 배경 저장소(조각 34): var/ 아래. 칸 종류 bg의 값 = 이 폴더 기준 '파일' · '폴더/파일'
BG_FOLDER = re.compile(r"\w[\w .()-]*")
LONE = re.compile("[\ud800-\udfff]")

# 등록표: 스크립트 · 칸은 코드에 고정, 바꾸려면 저장소에서 고쳐 배포한다. config는 서버마다 다른 경로와 켜기만(tools).
# 값은 job.json으로만 넘긴다
TOOLS = {
    "sample_count": {
        "label": "시험: 세기", "script": str(TOOLS_DIR / "sample" / "count.py"), "runner": [sys.executable],
        "gpu": False, "threads": 1,
        "fields": {"n": {"type": "int", "label": "횟수", "min": 1, "max": 3600, "default": 10},
                   "delay": {"type": "float", "label": "간격(초)", "min": 0, "max": 10, "default": 1},
                   "fail": {"type": "bool", "label": "실패로 끝내기", "default": False},
                   "input": {"type": "upload", "label": "올린 파일", "optional": True}}},
    "sample_gpu": {
        "label": "시험: GPU 0 붙기", "script": str(TOOLS_DIR / "sample" / "gpu_hold.py"), "runner": [sys.executable],
        "gpu": True, "threads": 1,
        "fields": {"seconds": {"type": "int", "label": "쥐는 시간(초)", "min": 1, "max": 600, "default": 20}}},
}
# 조각 6 3D 미리보기. 이 저장소에 없는 별도 생성 코드(mann3d.py 등)를 불러 쓴다: config m3d_python(실행기) ·
# m3d_src(그 코드 폴더)가 다 있을 때만 등록표에 생긴다. preset 목록 = mk_jobs.py TGT8의 키(순서 그대로), 생략 칸은 null = 비움
# 조각 7 칸(팔다리 8 · prone): 왼 · 오른 = 사람의 왼쪽 · 오른쪽. 비우면 · 틀대로면 틀 해석(시드)이 정해 조각 6과 같은 결과.
# 작업 칸 입력과 서버 검사가 이 칸 정의를 쓴다(범위를 다른 곳에 다시 적지 않는다)
LIMBS = {f"{part}_{side}": {"type": "float", "label": f"사람 {who} {text}", "min": lo, "max": hi, "optional": True}
         for part, text, lo, hi in (("arm", "위팔 각도(도, 0 = 다리 쪽 · 90 = 옆 · 180 = 머리 위)", 0, 180),
                                    ("elbow", "팔꿈치 굽힘(도, + = 머리 쪽)", -150, 150),
                                    ("leg", "다리 벌림(도)", -10, 60), ("knee", "무릎 굽힘(도)", -120, 120))
         for side, who in (("l", "왼쪽"), ("r", "오른쪽"))}
M3D = {
    "label": "3D 미리보기(mann3d)", "script": str(TOOLS_DIR / "design" / "3d" / "image" / "mann3d" / "render_preview.py"),
    "gpu": False, "threads": 1,
    "fields": {
        "preset": {"type": "choice", "label": "자세 틀", "default": "100",
                   "options": ["100", "200a", "200b", "300a", "300b", "300c", "모로a", "모로b", "모로e", "모로d", "모로c"]},
        "seed": {"type": "int", "label": "시드", "min": 0, "max": 2**31 - 1, "default": 1},
        "n": {"type": "int", "label": "렌더 크기(px)", "min": 256, "max": 1024, "default": 512},
        "pitch": {"type": "float", "label": "내려다보는 각(도, 비우면 틀 범위)", "min": 5, "max": 60, "optional": True},
        "dist": {"type": "float", "label": "카메라 거리(선 키 = 1, 비우면 5.5 ~ 9)", "min": 3, "max": 15, "optional": True},
        "head": {"type": "float", "label": "머리 각도(180 = 화면 아래, 비우면 틀 범위)", "min": 92, "max": 268,
                 "optional": True},
        "background": {"type": "bg", "label": "배경(PNG · JPEG · WebP, 없으면 회색)", "optional": True},
        "x": {"type": "float", "label": "위치 x(배경 비율, 바닥 점)", "min": 0, "max": 1, "default": 0.5},
        "y": {"type": "float", "label": "위치 y(배경 비율, 바닥 점)", "min": 0, "max": 1, "default": 0.8},
        "size": {"type": "float", "label": "크기(선 키 ÷ 배경 높이)", "min": 0.05, "max": 1, "default": 0.3},
        **LIMBS,
        "prone": {"type": "choice", "label": "누운 면", "default": "틀대로", "options": ["틀대로", "등대고", "엎드림"]}}}
# 조각 8 배치 가이드: 확정 자세(미리보기 칸에서 보기 칸 3개를 뺀 몸 칸) + 머리 각도 · 내려다보는 각 · 거리 격자(시작 · 간격 · 개수).
# 기본 격자 = 기존 회전 규칙 한 바퀴(머리 6 × 각 4 = 24장). 펼친 끝 값 · 장 수(24)는 도구가 판정. own: 작업 칸에서 숨기고
# POST /api/jobs는 400(지금 이 묶음을 시작하는 화면은 없다. 합성 화면은 body_batch)


def _grid(fields: dict, first: dict) -> dict:
    """보기 칸 3개 -> 격자 9칸(시작 · 간격 · 개수). 범위는 그 엔진의 보기 칸 범위, first = 칸마다 (시작, 간격, 개수) 기본값"""
    out = {}
    for key, step_min in (("head", 1), ("pitch", 1), ("dist", 0.1)):
        if key not in first:
            continue
        f = fields[key]
        word = f["label"].split("(")[0]
        first_v, step, count = first[key]
        out |= {f"{key}_from": {"type": "float", "label": f"{word} 시작", "min": f["min"], "max": f["max"], "default": first_v},
                f"{key}_step": {"type": "float", "label": f"{word} 간격", "min": step_min, "max": f["max"] - f["min"],
                                "default": step},
                f"{key}_n": {"type": "int", "label": f"{word} 개수", "min": 1, "max": 24, "default": count}}
    return out


# 생성 조건(날씨 · 시간 · 카메라): 묶음 목록(manifest)에 남겨 조각 10 생성이 읽는다.
# 여러 개 고르면 조각 10이 장 수만큼 나눈다. 목록은 여기 한 곳. 밝기는 시간이 정한다(조도 칸 없음)
CONDITIONS = {key: {"type": "multi", "label": label, "options": options, "default": [first]} for key, label, options, first in (
    ("weather", "날씨", ["맑음", "구름", "비", "눈"], "맑음"),
    ("time", "시간", ["새벽", "아침", "점심", "해질녘", "저녁", "야간"], "점심"),
    ("camera", "카메라", ["RGB", "적외선"], "RGB"))}
# 사람 칸(조각 15: 옷은 밝은색 · 어두운색, 성별은 남 · 여, 나이 · 체형은 칸 없이 키 비율 BODY_BATCH scale):
# 묶음 목록에 남겨 생성이 프롬프트 말 + 화면 속 키 비율로 쓴다. 옷 무관 = 말하지 않음. 목록은 여기 한 곳(post.PERSON이 다 알아야
# 한다, 시험이 대조)
PERSON = {key: {"type": "multi", "label": label, "options": options, "default": [first]} for key, label, options, first in (
    ("clothes", "옷", ["무관", "밝은", "어두운"], "무관"),
    ("gender", "성별", ["남", "여"], "남"))}
HEADS = [str(a) for a in range(0, 360, 30)]  # 몸 방향 기본 = 30°마다 12개(한 사람 다각도). 고를 수 있는 각은 1°마다
COUNT_MAX = 10_000  # 한 실행 장 수 상한(조건을 모두 켜도 방향 34개까지, 값은 안전 한도일 뿐). gen.COUNT_MAX · 흐름 입력 칸 · 판정 저장 상한과 같다(시험이 대조)

M3D_BATCH = {
    "label": "3D 묶음(배치 가이드)", "script": str(TOOLS_DIR / "design" / "3d" / "image" / "mann3d" / "render_batch.py"),
    "gpu": False, "threads": 1, "own": True,
    "fields": {**{k: f | {"default": 1024} if k == "n" else f for k, f in M3D["fields"].items()
                  if k not in ("pitch", "dist", "head")},
               **_grid(M3D["fields"], {"head": (105, 30, 6), "pitch": (9, 5, 4), "dist": (7, 1, 1)}), **CONDITIONS, **PERSON}}

# 조각 6-2 새 엔진(Blender + CC0 인체, tools/design/3d/image/blender/). config m3d_python(numpy · cv2 실행기) · blender_exe ·
# hbm_blend가 다 있을 때만 등록표에 생기고, 합성 탭은 이 엔진만 쓴다(미리보기는 띄워 둔 run.py --serve, synth.Engine).
# 범위는 여기 한 곳: kin.py LIMITS · CAM_LIMITS(엔진이 실제로 자르는 범위) · batch.py RANGE와 같아야 한다(test_body가 대조)
BODY_DIR = TOOLS_DIR / "design" / "3d" / "image" / "blender"
BODY_THREADS = 4  # Blender -t(PC 실측 장당 렌더 1 · 2 · 4 · 8 · 전체 0.24 · 0.19 · 0.165 · 0.15 · 0.145초, docs/pose3d.md 2.4절)
POSTURES = {"stand": "일어섬", "sit_chair": "앉음 · 의자", "sit_floor": "앉음 · 바닥", "lying_back": "누움 · 등대고",
            "lying_front": "누움 · 엎드림", "lying_side_l": "누움 · 옆으로 · 왼쪽",
            "lying_side": "누움 · 옆으로 · 오른쪽"}  # 옆으로의 왼쪽 · 오른쪽 = 바닥에 닿는 쪽
SIDES = (("l", "왼쪽"), ("r", "오른쪽"))  # 사람의 왼쪽 · 오른쪽
BALL = (("굽힘", "벌림", "비틀기"), ("숙임", "옆 굽힘", "돌림"))  # 어깨 · 엉덩이 / 목 · 허리 축(뜻 · 부호는 kin.py 머리말)
JOINTS = {  # 관절 -> (이름, 축마다 (뜻, 최소, 최대)). 축이 하나(경첩)면 칸 이름 = 관절, 셋이면 관절_0 · _1 · _2
    "neck": ("목", tuple(zip(BALL[1], (-50, -45, -80), (70, 45, 80)))),
    "waist": ("허리", tuple(zip(BALL[1], (-30, -35, -45), (90, 35, 45)))),
    **{f"shoulder_{s}": (f"{w} 어깨", tuple(zip(BALL[0], (-60, -30, -90), (180, 180, 90)))) for s, w in SIDES},
    **{f"elbow_{s}": (f"{w} 팔꿈치", (("굽힘", 0, 150),)) for s, w in SIDES},
    **{f"hip_{s}": (f"{w} 엉덩이", tuple(zip(BALL[0], (-30, -25, -40), (125, 60, 45)))) for s, w in SIDES},
    **{f"knee_{s}": (f"{w} 무릎", (("굽힘", 0, 150),)) for s, w in SIDES}}
JOINT_FIELDS = {(j if len(axes) == 1 else f"{j}_{i}"): {"type": "float", "label": f"{part} {name}", "min": lo, "max": hi,
                                                         "optional": True}  # 비우면 자세 기본값(시드 흔들림 포함)
                for j, (part, axes) in JOINTS.items() for i, (name, lo, hi) in enumerate(axes)}
BODY = {
    "label": "3D 미리보기(Blender)", "script": str(BODY_DIR / "run.py"), "gpu": False, "threads": BODY_THREADS,
    "fields": {
        "posture": {"type": "choice", "label": "자세", "default": "stand", "options": list(POSTURES), "labels": POSTURES},
        "seed": {"type": "int", "label": "시드", "min": 0, "max": 2**31 - 1, "default": 1},
        "n": {"type": "int", "label": "렌더 크기(px)", "min": 256, "max": 1024, "default": 512},
        "pitch": {"type": "float", "label": "내려다보는 각", "min": 0, "max": 89, "default": 20},
        "dist": {"type": "float", "label": "카메라 거리", "min": 1.5, "max": 20, "default": 4},
        "head": {"type": "float", "label": "몸 방향", "min": 0, "max": 360, "default": 0},
        "background": {"type": "bg", "label": "배경", "optional": True},
        "x": {"type": "float", "label": "위치 x", "min": 0, "max": 1, "default": 0.5},
        "y": {"type": "float", "label": "위치 y", "min": 0, "max": 1, "default": 0.8},
        "size": {"type": "float", "label": "사람 크기", "min": 0.05, "max": 10, "default": 0.3},  # 선 키 ÷ 배경 높이, 1 넘으면 화면 밖으로
        **JOINT_FIELDS}}
BODY_BATCH = {  # 기본 = 몸 방향 12 × 내려다보는 각 1 × 거리 1 = 한 사람 다각도 12장(몸 방향은 격자 대신 고른 목록)
    "label": "3D 묶음(Blender)", "script": str(BODY_DIR / "batch.py"), "gpu": False, "threads": BODY_THREADS, "own": True,
    "fields": {**{k: f | {"default": 1024} if k == "n" else f for k, f in BODY["fields"].items()
                  if k not in ("pitch", "dist", "head")},
               "heads": {"type": "multi", "label": "몸 방향", "options": [str(a) for a in range(360)], "default": HEADS},
               **_grid(BODY["fields"], {"pitch": (20, 10, 1), "dist": (4, 1, 1)}), **CONDITIONS, **PERSON,
               "scale": {"type": "float", "label": "키 비율", "min": 0.5, "max": 1, "default": 1}}}  # 생성이 발밑 고정으로 줄임
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
VIDEOS = {".mp4": "video/mp4", ".webm": "video/webm"}
TEXTS = {".txt", ".md", ".json", ".csv", ".yaml", ".yml", ".log"}  # 작업 칸 글 보기(조각 39)


# 표지에 넣을 것(조각 70): 로고 켜고 끄기 · 팀 · 작성자. 흐름 public_docs 입력과 docs_convert(조각 105) · docs_deck 작업이 같은 칸
COVER = {"logo": {"type": "bool", "label": "로고", "default": False},
         "team": {"type": "text", "label": "팀", "min": 0, "max": 40, "line": True, "default": ""},
         "author": {"type": "text", "label": "작성자", "min": 0, "max": 40, "line": True, "default": ""}}
# 조각 11 공공문서 변환(초안 -> 서식 사본 docx · pptx -> PDF · 쪽 수). 두 폴더(fixed)는 상황판이 넣는다(core/config.py의
# load가 cfg에 둠: docs_root = <저장소>/projects/public_docs, docs_store = var/docs, docs_logo = var/logo). 실행기는 상황판 가상환경(문서 도구는 기본 의존성)
DOCS = {
    "label": "공공문서 변환", "script": str(TOOLS_DIR / "docs" / "convert.py"), "runner": [sys.executable],
    "gpu": False, "threads": 1, "net": False, "tmpfs": True,  # 올린 서식의 바깥 고리를 부르지 않게 네트워크 끔 · LibreOffice 통신 파일 자리(/tmp가 읽기 전용이면 /var/tmp, 없으면 "no valid pipe path found")
    "fields": {"project": {"type": "text", "label": "프로젝트", "max": 80},
               "slides": {"type": "bool", "label": "발표 자료(pptx)", "default": False}, **COVER}}
# 발표 자료 만들기(조각 27): Claude가 쓴 deck/build.py를 도구가 다시 엄격 칸(bwrap --unshare-all)에 넣어 돌린다. 바깥(이 작업)은
# 네트워크 끔(LibreOffice) · 묶음 상한(엄격 칸 안 프로세스 수 · 메모리도 여기서 막힘)
DECK = {
    "label": "발표 자료 만들기", "script": str(TOOLS_DIR / "docs" / "deck.py"), "runner": [sys.executable],
    "gpu": False, "threads": 1, "net": False, "limits": ["MemoryMax=4G", "TasksMax=256"], "tmpfs": True,
    "fields": {"project": {"type": "text", "label": "프로젝트", "max": 80},
               "build": {"type": "bool", "label": "만들기(끄면 서식 정보만)", "default": True},
               "pages": {"type": "int", "label": "적은 장 수(0 = 무관)", "min": 0, "max": 200, "default": 0}, **COVER}}
# 장 글 직접 고치기(조각 85): 만든 덱(base)에 고친 글(edits, deck_text.edit)만 넣고 PDF · 장 그림을 다시 뽑는다. 디자인 칸에서만(own)
DECK_TEXT = DECK | {"label": "장 글 고치기", "own": True, "fields": {
    "project": DECK["fields"]["project"], "base": {"type": "job", "label": "고칠 덱", "tool": ("docs_deck", "docs_text")},
    "edits": {"type": "text", "label": "고친 글", "max": 2_000_000}, **COVER}}


# 조각 10 2D 생성(tools/design/2d/zimage/gen.py, Z-Image + 깊이 ControlNet): 끝난 3D 묶음(칸 종류 job) · 배경 · 프롬프트.
# 흐름 yolo_synth로만(own). queue_gate: 같은 GPU를 쓰는 학습 큐(config gpu_queue_runners)가 학습 중이면 시작을 막고(흐름이 기다림),
# 생성 중에 학습이 시작되면 비킨다. 조각 15: count(장 수 N) · start · stop(이 작업이 그릴 계획 자리, 흐름이 24장씩 나눔). 빠지면 null =
# 보기 수 · 0 · count(옛 흐름 · 영상 시험). 판정(0 <= start < stop <= count, 24장까지)은 도구가 한다
ZIMAGE = {"label": "2D 생성(Z-Image)", "script": str(TOOLS_DIR / "design" / "2d" / "zimage" / "gen.py"),
          "gpu": True, "threads": 4, "own": True, "queue_gate": True,
          "fields": {"batch": {"type": "job", "label": "3D 묶음", "tool": "body_batch"},
                     "background": {"type": "bg", "label": "배경"},
                     "prompt": {"type": "text", "label": "프롬프트", "min": 0, "max": 2000},
                     "count": {"type": "int", "label": "장 수", "min": 1, "max": COUNT_MAX, "optional": True},
                     "start": {"type": "int", "label": "시작 자리", "min": 0, "max": COUNT_MAX - 1, "optional": True},
                     "stop": {"type": "int", "label": "끝 자리", "min": 1, "max": COUNT_MAX, "optional": True},
                     # 조각 62: 샘플 두 장의 몸 방향(1 ~ 2개, 2개까지는 도구가 본다). 없으면 계획의 섞인 차례
                     "samples": {"type": "multi", "label": "샘플 몸 방향", "options": [str(a) for a in range(360)], "optional": True}}}


# 조각 13 영상 합성(tools/design/2d/video/compose.py, CPU): 배경(올린 그림 · 영상 또는 서버의 원본 영상) 위에 끝난 2D 생성 작업의
# 사람 층을 구간마다. 화면 없이 POST /api/video로만(own). 실행기 = config zimage_python(cv2 · numpy가 있는 생성
# 가상환경), 고정 칸 m3d_src(색 맞춤 · 날씨 · 시간을 맡은 별도 코드, 저장소에 없음). 배경 칸 raw = config raw_root(tools가 넣음, 없으면 None)
VIDEO_TOOL = "video_compose"
VIDEO_MEDIA = ("png", "jpg", "jpeg", "webp", "mp4", "webm")  # 올린 배경
RAW_EXTS = ("mp4", "avi", "mkv", "mov", "webm")  # 서버의 원본 영상
SEGMENTS_MAX = 20
SECONDS_MAX = 30
VIDEO = {"label": "영상 합성", "script": str(TOOLS_DIR / "design" / "2d" / "video" / "compose.py"), "gpu": False,
         "threads": 2, "own": True,
         "fields": {"background": {"type": "media", "label": "배경", "exts": VIDEO_MEDIA, "raw": None},
                    "fps": {"type": "int", "label": "fps", "min": 1, "max": 30, "default": 10},
                    "seconds": {"type": "float", "label": "길이(초)", "min": 0.5, "max": SECONDS_MAX, "default": 5},
                    "segments": {"type": "segments", "label": "구간", "max": SEGMENTS_MAX, "tool": "zimage_gen"},
                    **{k: {"type": "choice", "label": f["label"], "options": f["options"], "default": f["default"][0]}
                       for k, f in CONDITIONS.items()},  # Design 칩과 같은 목록, 영상 하나에 한 값씩
                    "seed": {"type": "int", "label": "시드", "min": 0, "max": 2**31 - 1, "default": 1}}}


# 조각 18 조건 보기(tools/design/2d/zimage/look.py, CPU): 배경 그림 한 장에 조건 한 벌(영상과 같은 칸)의 후처리. 합성 화면 조건 칩
# 에서만(own, POST /api/synth/look). 생성 켜짐일 때만 등록(실행기 = zimage_python, 고정 칸 m3d_src)
LOOK_TOOL = "cond_look"
LOOK = {"label": "조건 보기", "script": str(TOOLS_DIR / "design" / "2d" / "zimage" / "look.py"), "gpu": False, "threads": 1,
        "own": True, "fields": {"background": ZIMAGE["fields"]["background"], **{k: VIDEO["fields"][k] for k in (*CONDITIONS, "seed")}}}


def gen_missing(cfg: dict) -> list:
    """생성이 꺼진 까닭: 비어 있는 config 칸 이름(빈 목록이면 생성 켜짐)"""
    return [k for k in GEN_KEYS if cfg.get(k) is None]


def tools(cfg: dict) -> dict:
    """지금의 등록표: TOOLS(부를 때 읽음: 시험이 바꿔 끼운다) + config 두 칸이 다 있으면 m3d_preview · m3d_batch + 새 엔진 세 칸이
    다 있으면 body_preview · body_batch + 생성 칸(GEN_KEYS)이 다 있으면 zimage_gen · cond_look + zimage_python · m3d_src가 있으면
    video_compose + 공공문서 자리가 있으면 docs_convert · docs_deck · docs_text"""
    out = dict(TOOLS)
    if cfg["m3d_python"] is not None and cfg["m3d_src"] is not None:
        engine = {"runner": [cfg["m3d_python"]], "fixed": {"m3d_src": cfg["m3d_src"]}}
        out |= {"m3d_preview": M3D | engine, "m3d_batch": M3D_BATCH | engine}
    if all(cfg[k] is not None for k in ("m3d_python", "blender_exe", "hbm_blend")):
        engine = {"runner": [cfg["m3d_python"]],
                  "fixed": {"blender_exe": cfg["blender_exe"], "hbm_blend": cfg["hbm_blend"], "threads": BODY_THREADS}}
        out |= {"body_preview": BODY | engine, "body_batch": BODY_BATCH | engine}
    if not gen_missing(cfg):
        out["zimage_gen"] = ZIMAGE | {"runner": [cfg["zimage_python"]], "fixed": {
            "model": cfg["zimage_model"], "controlnet": cfg["zimage_controlnet"], "yolo_seg": cfg["yolo_seg"],
            "yolo_pose": cfg["yolo_pose"], "m3d_src": cfg["m3d_src"]}}
        out[LOOK_TOOL] = LOOK | {"runner": [cfg["zimage_python"]], "fixed": {"m3d_src": cfg["m3d_src"]}}
    if cfg["zimage_python"] is not None and cfg["m3d_src"] is not None:
        out[VIDEO_TOOL] = VIDEO | {"runner": [cfg["zimage_python"]], "fixed": {"m3d_src": cfg["m3d_src"]},
                                   "fields": VIDEO["fields"] | {"background": VIDEO["fields"]["background"] | {"raw": cfg["raw_root"]}}}
    if cfg.get("docs_store"):
        out["docs_convert"] = DOCS | {"fixed": {"root": cfg["docs_root"], "store": cfg["docs_store"], "logo_dir": cfg["docs_logo"]}}
        strict = shutil.which(cfg["bwrap"]) if cfg["bwrap"] else None  # null(시험)이면 엄격 칸 없이(작업 격리 off와 같음)
        fixed = {"root": cfg["docs_root"], "store": cfg["docs_store"], "bwrap": strict, "logo_dir": cfg["docs_logo"]}
        out["docs_text"] = DECK_TEXT | {"fixed": fixed | {"build": True, "pages": 0}}
        out["docs_deck"] = DECK | {"fixed": fixed}  # var/logo(조각 70): 작업 칸은 / 읽기 전용이라 읽힘
    return out


def _regex(x) -> bool:
    try:
        re.compile(x)
    except (re.error, TypeError, ValueError, RecursionError):
        return False
    return True


def _mib(v) -> bool:
    return (type(v) is int or type(v) is float and math.isfinite(v)) and v >= 0


def check_config(cfg: dict) -> None:
    """config 새 칸 검사. 어긋나면 뜨지 않는다(조각 1과 같음)"""
    smi, idle, slots, runners = cfg["nvidia_smi"], cfg["gpu_idle_mib"], cfg["cpu_slots"], cfg["gpu_queue_runners"]
    if not ((cfg["bwrap"] is None or isinstance(cfg["bwrap"], str) and cfg["bwrap"])
            and isinstance(smi, list) and smi and all(isinstance(x, str) and x for x in smi)
            and (cfg["gpu_uuid"] is None or isinstance(cfg["gpu_uuid"], str) and GPU_UUID.fullmatch(cfg["gpu_uuid"]))
            and _mib(idle) and _mib(cfg["gpu_resident_mib"])
            and type(slots) is int and 1 <= slots <= 64
            and (runners is None or type(runners) is list and 1 <= len(runners) <= 20
                 and all(isinstance(x, str) and 1 <= len(x) <= 200 and _regex(x) for x in runners))
            and all(cfg[k] is None or isinstance(cfg[k], str) and "\0" not in cfg[k] and os.path.isabs(cfg[k])
                    for k in PATH_KEYS)):  # NUL이면 Popen이 OSError가 아닌 ValueError
        raise RuntimeError("config.json: bwrap은 비지 않은 문자열 또는 null, nvidia_smi는 비지 않은 문자열 목록, "
                           "gpu_uuid는 null 또는 GPU-로 시작하는 소문자 UUID, gpu_idle_mib · gpu_resident_mib는 0 이상의 유한한 수, "
                           "cpu_slots는 1 ~ 64 정수, gpu_queue_runners는 null 또는 정규식 1 ~ 20개(각 1 ~ 200자), "
                           f"{' · '.join(PATH_KEYS)}는 null 또는 절대 경로 문자열(NUL 없이)")


def upload_name(name, exts=UPLOAD_EXTS) -> str | None:
    """올린 파일 이름 규칙(확장자 목록은 부르는 쪽이 바꿀 수 있다: 공공문서 자료 · 서식). 맞으면 NFC로 바꾼 이름, 아니면 None"""
    if not isinstance(name, str) or len(name) > 255:
        return None
    name = unicodedata.normalize("NFC", name)
    m = UPLOAD_NAME.fullmatch(name)  # 짝 없는 서로게이트는 여기서 걸려 아래 encode가 깨지지 않는다
    if not m or m.group(1).lower() not in exts or len(name.encode()) > 255:
        return None
    return name


def bg_name(name) -> str | None:
    """배경 이름 규칙(조각 34): '파일' 또는 '폴더/파일'(한 단계). 폴더는 올리기 이름 규칙의 앞부분, 파일은 그림 확장자.
    맞으면 NFC로 바꾼 이름, 아니면 None"""
    if not isinstance(name, str):
        return None
    name = unicodedata.normalize("NFC", name)
    *folder, file = name.split("/")
    if len(folder) > 1 or not all(BG_FOLDER.fullmatch(f) and len(f.encode()) <= 255 for f in folder):
        return None
    return name if upload_name(file, [e[1:] for e in IMAGES]) == file else None


def bg_path(root: Path, name) -> Path | None:
    """배경 이름 -> 저장소 안 일반 파일(파일 · 폴더 모두 링크 아님). 아니면 None"""
    p = root / name if name is not None and bg_name(name) == name else None
    return p if p is not None and p.is_file() and not p.is_symlink() and not p.parent.is_symlink() else None


def path_parts(rel: str) -> list | None:
    """받기 경로 조각 검사: 비지 않음 · . · .. 아님 · 역슬래시 · 제어 · 방향 바꾸기 · 너비 없는 글자(Cc · Cf) 없음 ·
    UTF-8로 쓸 수 있음"""
    parts = rel.split("/")
    for p in parts:
        if p in ("", ".", "..") or "\\" in p or any(unicodedata.category(c) in ("Cc", "Cf") for c in p):
            return None
        try:
            p.encode()
        except UnicodeEncodeError:
            return None
    return parts


def image_type(path: str) -> str | None:
    """그림 보기 형식 검사(합성 미리보기 · 조각 10 갤러리): 이름 끝이 png · jpg · jpeg · webp이고 첫 바이트가 그 형식일 때만
    image/*. 값은 3D 도구의 배경 검사와 같다(PNG 8바이트 · JPEG FF D8 FF · WebP RIFF....WEBP). SVG는 없다"""
    kind = IMAGES.get(os.path.splitext(path)[1].lower())
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return None
    real = ("image/png" if head.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if head.startswith(b"\xff\xd8\xff")
            else "image/webp" if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else None)
    return kind if kind is not None and kind == real else None


def video_type(path: str) -> str | None:
    """영상 보기 형식 검사(조각 13 결과): 이름 끝이 mp4 · webm이고 첫 바이트가 그 형식(MP4 ....ftyp · WebM 1A 45 DF A3)일 때만"""
    kind = VIDEOS.get(os.path.splitext(path)[1].lower())
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return None
    real = "video/mp4" if head[4:8] == b"ftyp" else "video/webm" if head.startswith(b"\x1a\x45\xdf\xa3") else None
    return kind if kind is not None and kind == real else None


def view_type(path: str) -> str | None:
    """작업 칸 화면 보기 형식(조각 39): 이름 끝 pdf이고 첫 바이트가 %PDF- -> PDF, 글 이름 끝 -> 글자(text/plain). 그 밖 None"""
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXTS:
        return "text/plain; charset=utf-8"
    try:
        with open(path, "rb") as f:
            head = f.read(5)
    except OSError:
        return None
    return "application/pdf" if ext == ".pdf" and head == b"%PDF-" else None


def raw_path(root: str, rel, exts=None) -> str | None:
    """원본 영상 폴더(root = config raw_root) 안 상대 경로 검사 -> 실제 경로. path_parts + 점으로 시작하는 조각 없음.
    실제 경로는 첫 조각의 실제 경로 안이어야 한다: root 바로 아래 링크(다른 디스크의 데이터셋)는 따라가고, 그 아래의
    밖을 가리키는 링크는 거부. exts가 있으면 그 확장자의 일반 파일, 없으면 폴더(빈 rel = root)"""
    if not isinstance(rel, str) or len(rel) > 1024:
        return None
    if not rel:
        return os.path.realpath(root) if exts is None and os.path.isdir(root) else None
    parts = path_parts(rel)
    if parts is None or any(p.startswith(".") for p in parts):
        return None
    top, real = os.path.realpath(os.path.join(root, parts[0])), os.path.realpath(os.path.join(root, *parts))
    if not (real == top or real.startswith(top + os.sep)):
        return None
    if exts is None:
        return real if os.path.isdir(real) else None
    ext = os.path.splitext(parts[-1])[1][1:]
    return real if ext.isascii() and ext.lower() in exts and os.path.isfile(real) else None


def gen_items(out: str) -> list:
    """끝난 2D 생성 작업 out/의 통과 장(result.json items, drop null)에 층 실제 경로(path: out 안의 png 일반 파일, 없으면 None).
    결과를 못 읽으면 빈 목록. 층 칸이 없는 예전 결과는 path None"""
    try:
        items = json.loads((Path(out) / "result.json").read_bytes())["items"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    real, got = os.path.realpath(out), []
    for x in items if isinstance(items, list) else []:
        if not (isinstance(x, dict) and x.get("drop") is None and isinstance(x.get("name"), str) and type(x.get("cls")) is int):
            continue
        parts = path_parts(x["layer"]) if isinstance(x.get("layer"), str) else None
        p = os.path.realpath(os.path.join(real, *parts)) if parts and parts[-1].endswith(".png") else ""
        got.append(x | {"path": p if p.startswith(real + os.sep) and os.path.isfile(p) else None})
    return got


def segments(v, f: dict, done) -> list | str:
    """구간 칸: [{t0, t1, gen(끝난 2D 생성 작업 id), name(그 작업의 통과 장)}] 1 ~ max개, 0 <= t0 < t1 <= SECONDS_MAX ->
    [{t0, t1, name, layer(층 실제 경로), cls}]. 아니면 까닭(고정 글)"""
    if not (type(v) is list and 1 <= len(v) <= f["max"]):
        return f"1 ~ {f['max']}개"
    out, seen = [], {}
    for s in v:
        if not (type(s) is dict and set(s) == {"t0", "t1", "gen", "name"} and all(type(s[k]) in (int, float) for k in ("t0", "t1"))
                and 0 <= s["t0"] < s["t1"] <= SECONDS_MAX):  # NaN · inf는 비교에서 걸린다
            return "시각"
        gen = done(s["gen"], f["tool"]) if done and isinstance(s["gen"], str) and JOB_ID.fullmatch(s["gen"]) else None
        if gen is None:
            return "끝난 2D 생성이 아님"
        if gen not in seen:
            seen[gen] = {x["name"]: x for x in gen_items(gen)}
        x = seen[gen].get(s["name"]) if isinstance(s["name"], str) else None
        if x is None:
            return "통과 장이 아님"
        if x["path"] is None:
            return "층 없음(예전 실행)"
        out.append({"t0": s["t0"], "t1": s["t1"], "name": s["name"], "layer": x["path"], "cls": x["cls"]})
    return out


def check_fields(tool: dict, config: dict, uploads: Path, done=None) -> dict | tuple[int, str]:
    """칸 검사. 문구에는 고정 글과 등록표의 칸 이름만(받은 칸 이름 · 값은 되돌리지 않음).
    done(작업 id, 도구 이름) -> 끝난 작업의 out/ 경로 또는 None: 칸 종류 job을 받는 곳(작업 실행기 시작)만 넘긴다"""
    fields = tool["fields"]
    if any(k not in fields for k in config):
        return 400, "모르는 칸이 있습니다"
    out = {}
    for key, f in fields.items():
        if key not in config:
            if "default" not in f and not f.get("optional"):
                return 400, f"빠진 칸이 있습니다: {f['label']}"
            out[key] = f.get("default")
            continue
        v, kind = config[key], f["type"]
        if kind == "int":
            ok = type(v) is int and f["min"] <= v <= f["max"]
        elif kind == "float":  # NaN · Infinity · 1e999(json.loads가 받음)는 범위 비교에서 걸린다
            ok = type(v) in (int, float) and f["min"] <= v <= f["max"]
        elif kind == "bool":
            ok = type(v) is bool
        elif kind == "choice":  # 등록표 목록의 글자만(글자가 아닌 값은 목록에 없어 거짓)
            ok = v in f["options"]
        elif kind == "multi":  # 등록표 목록의 글자 1개 이상 · 겹침 없음. 순서는 등록표 순으로
            ok = type(v) is list and bool(v) and all(type(x) is str and x in f["options"] for x in v) and len(set(v)) == len(v)
            v = [x for x in f["options"] if x in v] if ok else v
        elif kind == "text":  # 글 1 ~ max자(NFC로 바꿈). 줄바꿈 · 탭 밖 제어 글자와 짝 없는 서로게이트는 400. line: 한 줄(줄바꿈 · 탭도 400)
            ok = isinstance(v, str) and not LONE.search(v)
            v = unicodedata.normalize("NFC", v) if ok else v
            ok = ok and f.get("min", 1) <= len(v) <= f["max"] and not any(
                unicodedata.category(c) in ("Cc", "Zl", "Zp") if f.get("line") else unicodedata.category(c) == "Cc" and c not in "\n\t"
                for c in v)
        elif kind == "segments":  # 조각 13 구간(segments): 까닭은 고정 글만
            got = segments(v, f, done)
            if isinstance(got, str):
                return 400, f"칸 값이 맞지 않습니다: {f['label']}({got})"
            ok, v = True, got
        elif kind == "media":  # 올린 그림 · 영상(칸 exts) 또는 서버의 원본 영상("raw/<상대 경로>", 칸 raw가 있을 때만) -> 절대 경로
            if isinstance(v, str) and v.startswith("raw/"):
                path = raw_path(f["raw"], v[4:], RAW_EXTS) if f["raw"] else None
            else:
                p = uploads / v if isinstance(v, str) and upload_name(v, f["exts"]) == v else None
                path = str(p) if p is not None and p.is_file() and not p.is_symlink() else None
            ok = path is not None
            v = path if ok else v
        elif kind == "job":  # 같은 도구(칸의 tool)의 끝난 작업 id -> 그 작업의 out/ 절대 경로
            path = done(v, f["tool"]) if done and isinstance(v, str) and JOB_ID.fullmatch(v) else None
            ok = path is not None
            v = path if ok else v
        elif kind == "bg":  # 배경 저장소(조각 34) var/design/backgrounds/의 '파일' · '폴더/파일' -> 절대 경로
            path = bg_path(uploads.parent.joinpath(*BG_DIR), v)
            ok = path is not None
            v = str(path) if ok else v
        else:  # upload: 올리기 이름 규칙 + var/uploads/의 일반 파일(링크 아님) -> 절대 경로
            path = uploads / v if isinstance(v, str) and upload_name(v) == v else None  # null도 400
            ok = path is not None and path.is_file() and not path.is_symlink()
            v = str(path) if ok else v
        if not ok:
            return 400, f"칸 값이 맞지 않습니다: {f['label']}"
        out[key] = v
    return out


def scope(limits=()) -> list[str]:
    """도구를 상황판과 다른 묶음(systemd scope)에 띄우는 앞머리(조각 25): systemd-oomd는 메모리 압박 때 묶음째 끈다. 셋 다 자기를
    바꿔 실행(exec)해 PID · 입출력 · --die-with-parent가 그대로다. systemd-run이나 사용자 버스가 없으면 빈 목록.
    limits = 묶음 속성(MemoryMax=4G 꼴, 등록표 limits, 조각 27)"""
    run = os.environ.get("XDG_RUNTIME_DIR")
    if not (run and os.path.exists(os.path.join(run, "bus")) and shutil.which("systemd-run")):
        return []
    return ["env", f"XDG_RUNTIME_DIR={run}", "systemd-run", "--user", "--scope", "--quiet", "--collect",
            "--description=agent-dash", *(x for p in limits for x in ("-p", p)), "--"]


def masks(var: Path) -> list[str]:
    """칸 안에서 가릴 비밀 자리(조각 48, claude_settings.json 읽기 거부와 짝): 폴더는 빈 읽기 전용 tmpfs, 파일은 빈 파일(var/empty)로 덮는다.
    /dev/null은 --ro-bind(nodev)로 묶으면 열 때 EACCES라 쓰지 않는다. var는 키 · 소켓 · 입장 토큰만(도구가 var/jobs · uploads ·
    design · docs를 읽음). /run/user/<uid>는 사용자 systemd 버스(systemd-run --user로 칸 밖 실행)를 막으려고. 없는 자리는 뺀다"""
    home, hf = Path.home(), Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    out = []
    for p in (var / "keys", var / "run", home / ".claude", home / ".ssh", home / ".config" / "gh", RUN_USER):
        if p and os.path.isdir(real := os.path.realpath(p)):
            out += ["--tmpfs", real, "--remount-ro", real]  # 칸 안에서도 / 처럼 쓰기 막힘
    files = [r for p in (var / "token", home / ".git-credentials", home / ".netrc", hf / "token", hf / "stored_tokens")
             if os.path.isfile(r := os.path.realpath(p))]
    if files:
        empty = os.path.abspath(var / "empty")  # 늘 비운다(링크면 따라가지 않고 실패). bwrap은 작업 폴더에서 돌아 절대 경로로
        os.close(os.open(empty, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600))
        out += [x for r in files for x in ("--ro-bind", empty, r)]
    return out


def command(bwrap: str | None, d: Path, tool: dict, args: list | None = None, binds: list | None = None, *,
            var: Path) -> list[str]:
    """도구 명령. bwrap이면 다른 묶음(scope)에서 / 읽기 전용 · 비밀 자리 가림(masks) · out/ tmp/만 쓰기 · /dev/shm 따로 · PID 공간 ·
    상황판과 함께 끝남. args = 스크립트 인자(없으면 조각 5 규약 --config job.json --out out. 합성의 띄워 둔 엔진은 --serve ...).
    binds = 쓰기 자리(없으면 out/ · tmp/). var = 상황판 var(빠뜨리면 TypeError)"""
    out, tmp = str(d / "out"), str(d / "tmp")
    inner = [*tool["runner"], tool["script"], *(args or ["--config", str(d / "job.json"), "--out", out])]
    if not bwrap:
        return inner
    rw = [x for p in (binds if binds is not None else (out, tmp)) for x in ("--bind", p, p)]
    net = [] if tool.get("net", True) else ["--unshare-net"]  # 등록표 net 거짓: 네트워크 끔(조각 27 발표 자료)
    # 등록표 tmpfs: 작업마다 빈 /var/tmp(문서 도구의 LibreOffice). /tmp는 가리지 않는다(시험 · 사본의 파이썬 · 도구가 /tmp 밑일 수 있음)
    tmp_fs = ["--tmpfs", "/var/tmp"] if tool.get("tmpfs") else []
    return [*scope(tool.get("limits") or ()), bwrap, "--unsetenv", "XDG_RUNTIME_DIR", "--unsetenv", "INVOCATION_ID",  # 앞머리가 더한 환경변수
            "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev", "--tmpfs", "/dev/shm", "--proc", "/proc",
            *masks(var), *tmp_fs, *rw, "--unshare-pid", *net, "--die-with-parent", *inner]


def parse_line(line: str) -> tuple:
    """도구 stdout 한 줄 -> (기록 종류, 값). 버릴 줄은 (None, None)"""
    if not line:
        return None, None
    try:
        obj = loads(line)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        if "result" in obj:
            return "result", obj["result"]
        if "progress" in obj or "msg" in obj:
            p, msg = obj.get("progress"), obj.get("msg")
            p = p if type(p) in (int, float) and 0 <= p <= 1 else None  # NaN은 비교에서 걸린다
            msg = msg[:500] if isinstance(msg, str) else None
            return ("progress", {"p": p, "msg": msg}) if p is not None or msg is not None else (None, None)
    return "stdout", {"text": line[:2000]}


def tail(path: Path, n: int = 4000) -> str:
    """파일 끝 n자(파일 전체를 읽지 않음)"""
    with open(path, "rb") as f:
        f.seek(max(0, f.seek(0, 2) - 4 * n))
        return f.read().decode("utf-8", "replace")[-n:].strip()


def scan_files(out: Path) -> tuple[list, bool]:
    """out/의 일반 파일(링크를 따라가지 않음, 폴더마다 이름 순, 하위 폴더는 그 자리에서 펼침). FILES_CAP을 넘거나
    받기 검사를 못 지나는 이름 · 읽지 못하는 항목이 있으면 그것만 빼고 more. 재귀 없이 스택으로(깊은 폴더도 예외 없음)"""
    files, more = [], False

    def entries(folder, prefix: str) -> list:  # [(받기 경로, 항목)] 이름 역순: 스택에서 이름 순으로 나온다
        nonlocal more
        try:
            with os.scandir(folder) as it:
                return sorted(((prefix + e.name, e) for e in it), key=lambda x: x[0], reverse=True)
        except OSError:
            more = True
            return []

    stack = entries(out, "")
    while stack:
        rel, e = stack.pop()
        try:
            if path_parts(rel) is None:
                more = True
            elif e.is_dir(follow_symlinks=False):
                stack += entries(e.path, rel + "/")
            elif e.is_file(follow_symlinks=False):
                if len(files) >= FILES_CAP:
                    return files, True
                files.append({"path": rel, "size": e.stat(follow_symlinks=False).st_size})
        except OSError:  # 훑는 사이 지워짐 · 들어갈 수 없는 폴더의 항목(lstat 실패)
            more = True
    return files, more


def end_state(job, rc) -> tuple[str, str | None]:
    if job.fail_reason:  # 실행기가 끈 이유(GPU 감시 · 기록 실패 · 실행 실패)
        return "failed", job.fail_reason
    if job.stop_requested:
        return "cancelled", None
    if rc == 0:
        return "done", None
    if rc == 2:
        return "failed", "설정 · 입력 오류"
    return "failed", f"신호 {-rc}" if rc < 0 else f"종료 코드 {rc}"


def checked_result(job):
    """도구의 마지막 결과: NaN · Infinity 없이 RESULT_MAX 안이면 그대로, 아니면 버리고 error 한 줄"""
    if job.result is None:
        return None
    try:
        if len(json.dumps(job.result, allow_nan=False)) <= RESULT_MAX:
            return job.result
    except (ValueError, RecursionError):
        pass
    job.add("error", {"text": f"도구 결과를 버렸습니다({RESULT_MAX >> 10}KiB를 넘거나 NaN · Infinity가 있음)"})
    return None


def write_result(folder: Path, doc: dict) -> None:
    tmp = folder / "result.json.tmp"
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, folder / "result.json")


def result_doc(m: dict, end: dict, files: list, more: bool, result) -> dict:
    return {"id": m["id"], "tool": m["tool"], "state": end["status"], "rc": end.get("rc"), "reason": end.get("reason"),
            "started": m.get("started"), "ended": end["ended"], "files": files, "files_more": more, "result": result}


# GPU ---------------------------------------------------------------------------
def query(cmd: list, timeout: float) -> str | None:
    """nvidia-smi 한 번. 종료 코드가 0이 아니거나 시간 초과면 None. 시간 초과는 kill만 하고 기다리지 않는다
    (subprocess.run은 kill 뒤 제한 없이 wait: D 상태가 된 nvidia-smi에 시작 요청 · 감시가 묶인다)"""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env=child_env())
    except OSError:
        return None
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        return None
    return out.decode("utf-8", "replace") if p.returncode == 0 else None


def _rows(text: str, n: int) -> list:
    rows = [[c.strip() for c in line.split(",")] for line in text.splitlines() if line.strip()]
    if any(len(r) != n for r in rows):
        raise ValueError
    return rows


def _num(s: str) -> int:
    if not (s.isascii() and s.isdigit()):
        raise ValueError
    return int(s)


def _uuid(s: str) -> str:
    if not GPU_UUID.fullmatch(s):
        raise ValueError
    return s


def gpu_state(cmd: list, timeout: float) -> dict | None:
    """nvidia-smi 출력을 읽는 곳(실측 뒤 여기와 가짜만 고친다). 엄격: 모양이 다른 줄이 하나라도 있으면 None.
    빈 줄은 건너뛰고, 사용 메모리 [N/A]인 프로세스도 센다"""
    texts = []
    for q in (GPU_QUERY, APP_QUERY):
        out = query([*cmd, q, CSV], timeout)
        if out is None:
            return None
        texts.append(out)
    try:
        gpus = [(_num(i), _uuid(u), _num(m), _num(t)) for i, u, m, t in _rows(texts[0], 4)]
        apps = [(_uuid(u), _num(p), None if m == "[N/A]" else _num(m)) for u, p, m in _rows(texts[1], 3)]
    except ValueError:
        return None
    return {"gpus": gpus, "apps": apps}


def owner(pid: int, leader: int) -> bool | None:
    """GPU 위 PID가 우리 묶음인지: True 우리 것 · False 남의 것 · None 모름(찾지 못함 · PC는 대표 PID만 앎)"""
    if pid == leader:
        return True
    if not hasattr(os, "getpgid"):
        return None
    try:
        return os.getpgid(pid) == leader
    except OSError:  # 다른 컨테이너 · 막 끝난 우리 프로세스
        return None


def exited(proc: subprocess.Popen) -> bool:
    """묶음 대표가 끝났는지. 거두지 않는다(종료 코드는 실행 스레드의 wait()가 받는다)"""
    if proc.returncode is not None or not hasattr(os, "waitid"):
        return proc.poll() is not None  # PC(윈도우)는 다른 스레드가 wait() 중이어도 답한다
    try:
        return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:  # 실행 스레드가 막 거뒀다
        return True


def gpu_verdict(st: dict, leader: int, want: str, seen: set, residents: frozenset = frozenset(),
                cap: float = 0) -> tuple[str | None, bool, set]:
    """감시 한 번: (끌 이유 또는 None, 우리 것이 GPU 0에 보였는지, 이번에 GPU 0에서 찾지 못한 PID).
    찾지 못한 PID는 앞 조회(seen)에도 있었을 때만 남의 것. residents = 시작 때 봐준 상주 PID: 남의 것으로 치지 않되
    GPU 0 위 메모리 합이 cap을 넘거나 [N/A]면 비킨다"""
    ours, unknown, held = False, set(), 0
    for uid, pid, mib in st["apps"]:
        if pid in residents:
            if uid == want:
                held = math.inf if mib is None else held + mib
            continue
        mine = owner(pid, leader)
        if mine and uid != want:
            return "GPU 0이 아닌 GPU에 붙음", ours, unknown
        if mine:
            ours = True
        elif uid == want:
            if mine is False or pid in seen:
                return YIELD, ours, unknown
            unknown.add(pid)
    return (RESIDENT_GREW if held > cap else None), ours, unknown


def procs(root: str = "/proc") -> list[tuple[int, str]] | None:
    """셸 스크립트를 돌리는 프로세스(첫 칸 bash · sh, 둘째 칸이 옵션이 아닌 파일)의 (PID, 명령 줄(NUL은 빈칸)). 큐 러너를 찾는
    pgrep · grep · bash -c 명령 자체는 세지 않는다. 사용자 구분 없이 본다(큐 러너가 다른 계정이어도 잡게).
    막 끝난 PID만 건너뛰고, 못 보는 경우(권한 · /proc hidepid)와 /proc가 없으면(PC) None: 관문은 닫힌 쪽.
    ponytail: 러너는 셸 스크립트라고 본다. 다른 꼴 러너가 생기면 셸 이름 목록을 config로"""
    try:
        pids = [p for p in os.listdir(root) if p.isdigit()]
        with open(f"{root}/self/mountinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                hide = re.search(r"\bhidepid=(\w+)", line) if line.split()[4:5] == ["/proc"] and " - proc " in line else None
                if hide and hide.group(1) not in ("0", "off"):
                    return None
    except OSError:
        return None
    out = []
    for pid in pids:
        try:
            with open(f"{root}/{pid}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):  # 막 끝남
            continue
        except OSError:  # 권한 등: 러너를 못 볼 수 있다
            return None
        if len(argv) > 1 and os.path.basename(argv[0]) in (b"bash", b"sh") and argv[1][:1] not in (b"", b"-"):
            out.append((int(pid), b" ".join(argv).decode("utf-8", "replace").strip()))
    return out


def kids(pid: int, root: str = "/proc") -> list[str] | None:
    """자식 프로세스 이름(comm). 막 끝난 자식은 건너뛰고, 프로세스가 막 끝났으면 [], 못 읽으면 None"""
    try:
        with open(f"{root}/{pid}/task/{pid}/children", encoding="ascii") as f:
            ids = f.read().split()
    except OSError:
        return None if os.path.exists(f"{root}/{pid}") else []
    out = []
    for c in ids:
        try:
            with open(f"{root}/{c}/comm", encoding="utf-8", errors="replace") as f:
                out.append(f.read().strip())
        except FileNotFoundError:
            continue
        except OSError:
            return None
    return out


class Job(Session):
    """작업 1개: meta.json(상태) + events.jsonl(기록). 조각 2 Session 그대로"""
    LOG = "events.jsonl"
    result = None  # 도구가 낸 마지막 {"result": …}
    grace = None  # 취소가 정한 단계 올리기 기다림(초). None이면 config stop_grace_s
    residents = frozenset()  # 시작 때 GPU 0 상주로 봐준 PID(감시가 남의 것으로 치지 않음)


def summary(job: Job) -> dict:
    return {k: job.meta.get(k) for k in SUMMARY}


class Jobs:
    """작업 실행기. 잠금은 작업 잠금(lock) -> 작업 하나의 잠금 순서만이고, 턴의 잠금과 같이 쥐지 않는다.
    도는 수 · GPU · 스레드 합은 따로 세는 수 없이 메모리 상태로 센다"""

    def __init__(self, cfg: dict, var: Path):
        self.cfg, self.var = cfg, var
        self.root = Path(os.path.abspath(var / "jobs"))
        self.uploads = Path(os.path.abspath(var / "uploads"))
        self.backgrounds = Path(os.path.abspath(var.joinpath(*BG_DIR)))
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}
        self.broken: list[str] = []
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.uploads.mkdir(mode=0o700, exist_ok=True)
        for d in (self.backgrounds.parent, self.backgrounds):
            d.mkdir(mode=0o700, exist_ok=True)
        for path in sorted(self.root.glob("*/meta.json")):  # meta.json이 없는 폴더(만들다 실패)는 무시
            jid = path.parent.name
            try:
                meta = loads(path.read_text(encoding="utf-8"))
                if not (isinstance(meta, dict) and all(isinstance(meta.get(k), str) for k in ("tool", "status", "created"))
                        and (meta.get("pid") is None or type(meta["pid"]) is int)):
                    raise ValueError
            except (OSError, ValueError):
                self.broken.append(jid)
                continue
            self.jobs[jid] = Job(path.parent, meta | {"id": jid})

    def recover(self) -> None:
        """뜰 때(요청을 받기 전에): 실행 중 · 취소 중으로 남은 작업은 중단됨. 남은 프로세스는 신원이 같을 때만 묶음째 끈다"""
        for job in list(self.jobs.values()):
            m = job.meta
            if m["status"] not in ACTIVE:
                continue
            pid = m.get("pid")
            killed = kill_if_same(pid, m.get("pid_start"), m.get("pid_cmd"), group=True)
            files, more = scan_files(job.dir / "out")
            end = {"status": "interrupted", "ended": now_iso()}
            # 작업 하나의 기록을 못 쓰더라도(디스크 가득 · 권한) 상황판은 뜨게. set은 메모리 값을 먼저 바꾼다
            with contextlib.suppress(OSError):
                job.add("result", {"files": files, "files_more": more, "result": None})  # 화면이 지금까지의 파일 링크를 낸다
                job.add("job", {"state": "interrupted", "killed_pid": pid if killed else None})
            with contextlib.suppress(OSError):
                job.set(**end, pid=None, pid_start=None, pid_cmd=None)
            with contextlib.suppress(OSError):
                write_result(job.dir, result_doc(m, end, files, more, None))
        for part in (*self.uploads.glob(".*.part"), *self.backgrounds.glob(".*.part")):  # 올리는 도중 상황판이 죽어 남은 임시 파일
            with contextlib.suppress(OSError):
                part.unlink()

    def sandbox(self) -> tuple[str, str | None]:
        """("on", bwrap 경로) · ("off", None)(config bwrap null: 시험용) · ("missing", None)"""
        if self.cfg["bwrap"] is None:
            return "off", None
        path = shutil.which(self.cfg["bwrap"])
        return ("on", path) if path else ("missing", None)

    def gpu_running(self) -> bool:
        return any(j.meta["status"] in ACTIVE and j.meta["gpu"] for j in list(self.jobs.values()))

    # 목록 ------------------------------------------------------------------------
    def listing(self) -> dict:
        jobs = sorted(list(self.jobs.values()), key=lambda j: j.meta["created"], reverse=True)
        listed, done = [], 0
        for j in jobs:  # 도는 작업 전부 + 최근 끝난 것 DONE_LIST개, 새것 먼저
            if j.meta["status"] in ACTIVE or done < DONE_LIST:
                listed.append(j)
                done += j.meta["status"] not in ACTIVE
        active = [j for j in jobs if j.meta["status"] in ACTIVE]
        return {"tools": [{"name": n, **{k: t[k] for k in ("label", "gpu", "threads", "fields")}}
                          for n, t in tools(self.cfg).items() if not t.get("own")],  # own: 합성 화면에서만 시작
                "jobs": [summary(j) for j in listed], "uploads": self.uploaded(), "upload_max_mib": UPLOAD_MAX >> 20,
                "running": {"gpu": next((j.meta["id"] for j in active if j.meta["gpu"]), None),
                            "threads": sum(j.meta["threads"] for j in active), "cpu_slots": self.cfg["cpu_slots"]},
                "sandbox": self.sandbox()[0], "broken": self.broken}

    def uploaded(self) -> list:
        """올린 파일: 이름 규칙을 지나는 일반 파일(링크 · .part 제외), 최근 것부터 UPLOADS_LIST개"""
        items = []
        with contextlib.suppress(OSError):
            with os.scandir(self.uploads) as it:
                for e in it:
                    if upload_name(e.name) == e.name and e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        items.append((st.st_mtime, e.name, st.st_size))
        items.sort(reverse=True)
        return [{"name": n, "size": size} for _, n, size in items[:UPLOADS_LIST]]

    def backgrounds_list(self) -> list:
        """배경 저장소(조각 34): 맨 위 그림 + 폴더 한 단계 안 그림(링크 · 규칙 밖 제외), 이름 = '파일' · '폴더/파일',
        최근 것부터 UPLOADS_LIST개"""
        items = []

        def scan(d, pre):
            with contextlib.suppress(OSError), os.scandir(d) as it:
                for e in it:
                    if not pre and e.is_dir(follow_symlinks=False):
                        scan(e.path, e.name + "/")
                    elif bg_name(pre + e.name) == pre + e.name and e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        items.append((st.st_mtime, pre + e.name, st.st_size))

        scan(self.backgrounds, "")
        items.sort(reverse=True)
        return [{"name": n, "size": size} for _, n, size in items[:UPLOADS_LIST]]

    def detail(self, job: Job, after: int) -> dict:
        evs = job.events or []
        return {"job": summary(job), "events": evs[after:after + EVENTS_PAGE], "more": len(evs) > after + EVENTS_PAGE}

    # 시작 ------------------------------------------------------------------------
    def start(self, name: str, config: dict) -> str | tuple[int, str]:
        """작업을 받는다. 성공이면 id, 거절이면 (HTTP 코드, 문구). 순서는 docs/jobs.md 3.1절"""
        tool = tools(self.cfg).get(name)
        if tool is None:
            return 400, "등록되지 않은 도구입니다"
        values = check_fields(tool, config, self.uploads, done=self.done_out)
        if isinstance(values, tuple):
            return values
        values |= tool.get("fixed", {})  # 고정 칸(config 값)은 검사 뒤에: 요청에 넣으면 모르는 칸(400)
        box, bwrap = self.sandbox()
        if box == "missing":
            return 503, "bwrap을 찾지 못했습니다(격리 없이 작업을 돌리지 않습니다)"
        if tool.get("queue_gate"):  # 학습 큐가 학습 중이면 409(흐름이 받아 기다린다)
            queue = self.queue_state()
            if queue == "도는 중":
                return 409, QUEUE_BUSY
            if queue not in QUEUE_OPEN:
                return 503, "프로세스 목록을 읽지 못함"
        residents = frozenset()
        if tool["gpu"]:
            if self.gpu_running():  # 조회하지 않고 먼저
                return 409, GPU_BUSY
            problem, residents = self.gpu_check()
            if problem:
                return problem
        with self.lock:
            active = [j for j in self.jobs.values() if j.meta["status"] in ACTIVE]
            if tool["gpu"] and any(j.meta["gpu"] for j in active):
                return 409, GPU_BUSY
            used = sum(j.meta["threads"] for j in active)
            if used + tool["threads"] > self.cfg["cpu_slots"]:
                return 429, f"CPU 자리가 모자랍니다(쓰는 중 {used} / {self.cfg['cpu_slots']}). 기다리지 않습니다"
            jid = uuid.uuid4().hex
            job = Job(self.root / jid, {
                "id": jid, "tool": name, "label": tool["label"], "status": "running", "progress": None, "msg": None,
                "gpu": tool["gpu"], "threads": tool["threads"], "sandbox": box, "rc": None, "reason": None, "pid": None,
                "pid_start": None, "pid_cmd": None, "created": now_iso(), "started": None, "ended": None})
            job.residents = residents
            self.jobs[jid] = job
        try:
            (job.dir / "out").mkdir(parents=True)
            (job.dir / "tmp").mkdir()
            (job.dir / "job.json").write_text(json.dumps(values), encoding="utf-8")
            job.set()
            job.add("job", {"state": "running", "tool": name, "gpu": tool["gpu"], "threads": tool["threads"],
                            "sandbox": box})
            # Popen은 이 스레드에서만: 요청 스레드에서 띄우면 일꾼 스레드가 정리될 때 --die-with-parent로 작업이 죽는다
            threading.Thread(target=self._run, args=(job, tool, bwrap), name=f"job-{jid}", daemon=True).start()
        except Exception:  # 되돌린다: 자리가 새지 않게
            with self.lock:
                del self.jobs[jid]
            shutil.rmtree(job.dir, ignore_errors=True)
            return 500, "작업 폴더 · 파일을 쓰지 못했습니다"
        return jid

    def gpu_check(self) -> tuple[tuple[int, str] | None, frozenset]:
        """GPU 시작 전 확인(작업 잠금 밖): (문제 또는 None, 봐준 상주 PID). GPU 0 위 프로세스는 모두 메모리 값이 있고 합이
        gpu_resident_mib 이하일 때만 상주로 봐준다(기본 0: 하나라도 있으면 거절). 메모리는 gpu_idle_mib + 상주 합까지"""
        want, none = self.cfg["gpu_uuid"], frozenset()
        if want is None:
            return (503, "gpu_uuid 설정 필요"), none
        st = gpu_state(self.cfg["nvidia_smi"], GPU_QUERY_S)
        if st is None:
            return (503, "GPU 상태를 읽지 못함"), none
        zero = next((g for g in st["gpus"] if g[0] == 0), None)
        if zero is None or zero[1] != want:
            return (503, "GPU 번호가 바뀌었습니다(재부팅 뒤 순서가 바뀌었을 수 있음)"), none
        apps = [a for a in st["apps"] if a[0] == want]
        held = sum(math.inf if a[2] is None else a[2] for a in apps)
        if apps and not (self.cfg["gpu_resident_mib"] > 0 and held <= self.cfg["gpu_resident_mib"]):
            return (409, "다른 프로세스에서 GPU 0 사용 중. 기다리지 않습니다"), none
        if zero[2] > self.cfg["gpu_idle_mib"] + held:
            return (409, "GPU 0 메모리 사용 중"), none
        return None, frozenset(a[1] for a in apps)

    def queue_state(self) -> str:
        """같은 GPU를 쓰는 학습 큐 러너(config gpu_queue_runners 정규식 중 하나가 명령 줄에 맞는 프로세스): 멈춤(러너 없음) · 빔(러너마다
        자식이 sleep뿐: 큐가 비어 쉼) · 도는 중(그 밖: 학습 중 · 줄을 읽는 순간) · 읽지 못함 · 설정 없음.
        ponytail: 러너는 쉴 때 sleep만 띄운다고 본다. 다른 꼴 러너면 쉼 판정을 config로"""
        pats = self.cfg["gpu_queue_runners"]
        if not pats:
            return "설정 없음"
        found = procs()
        if found is None:
            return "읽지 못함"
        state = "멈춤"
        for pid, line in found:
            if any(re.search(p, line) for p in pats):
                names = kids(pid)
                if names is None:
                    return "읽지 못함"
                if not names or any(n != "sleep" for n in names):
                    state = "도는 중"
                elif state == "멈춤":
                    state = "빔"
        return state

    def done_out(self, jid: str, tool: str | tuple) -> str | None:
        """칸 종류 job: 그 도구의 끝난(done) 작업이면 out/ 절대 경로"""
        job = self.jobs.get(jid)
        if job is None or job.meta["tool"] not in ((tool,) if isinstance(tool, str) else tool) or job.meta["status"] != "done":
            return None
        return str(job.dir / "out")

    # 실행 스레드 ----------------------------------------------------------------
    def _run(self, job: Job, tool: dict, bwrap: str | None) -> None:
        end = {"status": "failed", "reason": "상황판 오류"}
        try:
            end = self._finish(job, self._launch(job, tool, bwrap))
        except Exception as e:  # 실행기가 죽어도 작업이 '실행 중'에 묶이지 않게
            with contextlib.suppress(Exception):
                job.add("error", {"text": f"상황판 오류: {e!r}"})
        finally:
            job.proc = None
            with self.lock:  # 자리는 여기서 돌아온다(메모리 상태로 셈)
                if job.meta["status"] in ACTIVE:  # 끝 처리가 meta를 못 바꿨다
                    job.meta.update(end)
                job.meta.update(pid=None, pid_start=None, pid_cmd=None)

    def _launch(self, job: Job, tool: dict, bwrap: str | None) -> int | None:
        """띄우고 stdout을 끝까지 읽은 뒤 종료 코드. 띄우지 못했으면 None"""
        d = job.dir
        env = child_env() | {"TMPDIR": str(d / "tmp"), "PYTHONUNBUFFERED": "1"} | dict.fromkeys(
            THREAD_ENV, str(tool["threads"])) | {"CUDA_VISIBLE_DEVICES": "0" if tool["gpu"] else ""}
        try:
            with open(d / "stderr.log", "wb") as err:
                cmd = command(bwrap, d, tool, var=self.var)
                proc = subprocess.Popen(cmd, cwd=d / "out", env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=err, start_new_session=True)
        except OSError as e:  # 실행기 없음 · stderr.log 열기 실패 등
            with self.lock:
                job.fail_reason, job.finishing = f"실행하지 못했습니다: {e}", True
            with contextlib.suppress(OSError):
                job.add("error", {"text": job.fail_reason})
            return None
        stop = threading.Event()  # 감시를 멈춘다
        try:
            with self.lock:  # 취소와 같은 잠금: 띄우는 사이 온 취소를 놓치지 않게
                job.proc, stop_now = proc, job.stop_requested
            if stop_now:
                kill_proc(proc, self._grace(job), group=True)
            if hasattr(os, "setpriority"):  # 묶음 전체 niceness 10(뒤에 뜨는 프로세스는 물려받음)
                with contextlib.suppress(OSError):  # 이미 끝난 묶음
                    os.setpriority(os.PRIO_PGRP, proc.pid, 10)
            if tool["gpu"]:
                threading.Thread(target=self._watch, args=(job, proc, stop, bool(tool.get("queue_gate"))),
                                 daemon=True).start()
            ident, until = proc_identity(proc.pid), time.monotonic() + 2
            while (cmd[0] == "env" and ident and not ident[1].startswith(f"{bwrap}\0") and proc.poll() is None
                   and time.monotonic() < until):
                # 앞머리(env · systemd-run)가 bwrap으로 바뀐 뒤의 명령줄을 적는다(재시작 정리가 견줌). 바뀌는 순간 명령줄은
                # 잠깐 빈 값이라(GPU 서버 실측 0.3 ~ 1.2ms) 빈 값에서 멈추지 않는다. 끝난 프로세스는 poll로 바로 빠진다
                time.sleep(0.01)
                ident = proc_identity(proc.pid)
            ident = ident or (None, None)
            job.set(pid=proc.pid, pid_start=ident[0], pid_cmd=ident[1], started=now_iso())
            self._read(job, proc)
            return proc.wait()
        except BaseException as e:  # 기록 실패(디스크 가득 등): 도구를 끄고 끝날 때까지 기다린 뒤 실패로
            with self.lock:
                job.fail_reason = job.fail_reason or f"기록 실패: {e!r}"
            kill_proc(proc, self.cfg["stop_grace_s"], group=True)
            proc.stdout.close()  # 쓰기에서 막혀 있으면 빨리 끝나게
            return proc.wait()
        finally:
            stop.set()  # wait() 뒤에: 다른 스레드가 wait() 중이면 poll()은 None만 돌려준다(실측)
            with self.lock:
                job.finishing = True  # 이제 끌 것이 없다(취소 409 · 감시는 아무것도 하지 않음)

    def _read(self, job: Job, proc: subprocess.Popen) -> None:
        """stdout을 끝까지 읽어 기록한다. 도구 출력을 해석하는 곳은 parse_line 한 곳"""
        out, dropped = proc.stdout, 0
        while raw := out.readline(LINE_MAX):
            if len(raw) == LINE_MAX and not raw.endswith(b"\n"):  # 넘친 줄: 나머지는 다음 줄바꿈까지 버린다
                while (rest := out.readline(LINE_MAX)) and not rest.endswith(b"\n"):
                    pass
            kind, data = parse_line(raw.decode("utf-8", "replace").strip())
            if kind == "result":
                job.result = data
                continue
            if kind == "progress":  # 진행 값 · 글은 메모리에만(목록 · 막대), meta.json에는 끝날 때 한 번
                if data["p"] is not None:
                    job.meta["progress"] = data["p"]
                if data["msg"] is not None:
                    job.meta["msg"] = data["msg"]
            if kind is None:
                continue
            if len(job.events) >= LOG_CAP:
                dropped += 1
                continue
            job.add(kind, data)
        if dropped:
            job.add("error", {"text": f"기록 상한({LOG_CAP}줄)을 넘어 {dropped}줄을 적지 않았습니다"})

    def _finish(self, job: Job, rc: int | None) -> dict:
        """끝 처리: 단계마다 감싸 하나가 실패해도 다음이 돈다. 상태가 끝으로 바뀌는 meta.json이 마지막"""
        d = job.dir

        def step(name, fn, *args, **kw):
            try:
                return fn(*args, **kw)
            except Exception as e:
                with contextlib.suppress(Exception):
                    job.add("error", {"text": f"끝 처리 단계 실패({name}): {e!r}"})
                return None

        text = step("stderr", tail, d / "stderr.log")
        if text:
            step("stderr", job.add, "stderr", {"text": text})
        files, more = step("out", scan_files, d / "out") or ([], True)
        state, reason = step("state", end_state, job, rc) or ("failed", "상황판 오류")
        result = step("result", checked_result, job)
        end = {"status": state, "rc": rc, "reason": reason, "ended": now_iso()}
        step("result.json", lambda: write_result(d, result_doc(job.meta, end, files, more, result)))
        step("record", job.add, "result", {"files": files, "files_more": more, "result": result})
        step("record", job.add, "job", {"state": state, "rc": rc, "reason": reason})
        step("tmp", shutil.rmtree, d / "tmp", ignore_errors=True)
        end |= {"pid": None, "pid_start": None, "pid_cmd": None}
        step("meta.json", job.set, **end)
        return end

    # GPU 감시 ----------------------------------------------------------------------
    def _watch(self, job: Job, proc: subprocess.Popen, stop: threading.Event, queue: bool = False) -> None:
        """GPU 작업 감시: 띄운 직후 한 번 · 그 뒤 GPU_POLL_S마다, stop이 서면 멈춤. queue면 학습 큐 러너가 다시 뜨면 비킨다"""
        want, began = self.cfg["gpu_uuid"], time.monotonic()
        seen, fails, attached, busy, gpu_at = set(), 0, False, 0, 0.0
        while not stop.is_set():
            reason = None
            if time.monotonic() >= gpu_at:  # GPU는 GPU_POLL_S마다, 큐는 QUEUE_POLL_S마다
                gpu_at = time.monotonic() + GPU_POLL_S
                st = gpu_state(self.cfg["nvidia_smi"], GPU_QUERY_S)
                if st is None:
                    fails += 1
                    reason = "GPU 상태를 읽지 못해 비켰습니다" if fails >= 3 else None
                else:
                    fails = 0
                    reason, ours, seen = gpu_verdict(st, proc.pid, want, seen, job.residents, self.cfg["gpu_resident_mib"])
                    attached = attached or ours
                    if reason is None and not attached and time.monotonic() - began > GPU_ATTACH_S:
                        reason = "GPU 0에 붙지 않음"
            if reason is None and queue:  # 연달아 두 번: 러너가 깨어 큐 파일을 읽는 순간(자식이 잠깐 바뀜)으로는 비키지 않는다
                busy = busy + 1 if self.queue_state() == "도는 중" else 0
                reason = QUEUE_BACK if busy >= 2 else None
            if reason:
                self.evict(job, reason)
                return
            stop.wait(QUEUE_POLL_S if queue else GPU_POLL_S)

    def evict(self, job: Job, reason: str) -> bool:
        """감시가 끈다: 작업 잠금 안에서 도는 중일 때만 묶음에 바로 SIGKILL(취소의 단계 올리기를 쓰지 않음).
        대표가 먼저 끝났으면(실행 스레드가 거두기 전 포함) 아무것도 하지 않는다(정상 종료가 감시 실패로 바뀌지 않게)"""
        with self.lock:
            proc = job.proc
            if job.finishing or job.fail_reason or proc is None or exited(proc):
                return False
            job.fail_reason = reason
            if os.name == "nt":
                proc.kill()
            else:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(OSError):
                job.add("error", {"text": reason})
        return True

    # 취소 ------------------------------------------------------------------------
    def _grace(self, job: Job) -> float:
        return self.cfg["stop_grace_s"] if job.grace is None else job.grace

    def cancel(self, job: Job, grace: float | None = None) -> tuple[int, str] | None:
        """grace: 신호 단계를 올리기 전 기다림(초). 0이면 기다리지 않고 올린다"""
        with self.lock:
            if job.meta["status"] != "running" or job.stop_requested or job.finishing:
                return 409, "도는 작업이 아니거나 이미 취소 중 · 끝내는 중입니다"
            job.stop_requested, job.grace = True, grace
            job.meta["status"] = "stopping"
            if job.proc:  # 기록보다 먼저 끈다(기록이 실패해도 꺼지게). 아직 안 떴으면 뜨자마자 실행 스레드가 끈다
                kill_proc(job.proc, self._grace(job), group=True)
            job.add("job", {"state": "stopping"})
        return None

    def forget(self, job: Job) -> bool:
        """끝난 작업을 목록 · 디스크에서 지운다(지난 조건 보기 · 지난 실행 그림 지우기). 도는 작업 · 이미 지운 작업이면 거짓.
        잠금은 작업 잠금 -> 작업 하나의 잠금: 끝 상태를 적는 set()이 끝난 뒤에 지운다. meta.json을 먼저 지워, 폴더가 덜
        지워져도(PC에서 남은 프로세스가 파일을 쥠) 다시 뜰 때 목록에 돌아오지 않는다(meta.json 없는 폴더는 무시)"""
        with self.lock:
            if job.meta["status"] in ACTIVE or self.jobs.get(job.meta["id"]) is not job:
                return False
            del self.jobs[job.meta["id"]]
            with job.lock:
                with contextlib.suppress(OSError):
                    (job.dir / "meta.json").unlink()
                shutil.rmtree(job.dir, ignore_errors=True)
        return True

    # 받기 · 올리기 ----------------------------------------------------------------
    def file(self, job: Job, rel: str) -> str | tuple[int, str]:
        """받기: 끝난 작업의 out/ 안 실제 일반 파일의 경로. 아니면 (코드, 문구)"""
        if job.meta["status"] in ACTIVE:
            return 409, "작업이 끝난 뒤 받을 수 있습니다"
        parts = path_parts(rel)
        out = os.path.realpath(job.dir / "out")
        real = os.path.realpath(os.path.join(out, *parts)) if parts else ""
        if not (real.startswith(out + os.sep) and os.path.isfile(real)):  # 밖을 가리키는 링크 · 중간 폴더 링크 · 폴더
            return 404, "없는 파일입니다"
        return real

    async def upload(self, name: str, chunks, bg: bool = False) -> tuple[int, dict | str]:
        """본문 바이트를 var/uploads/<이름>(bg면 배경 저장소의 '파일' · '폴더/파일', 폴더는 없으면 700으로 만듦)으로.
        임시 파일(O_EXCL, 600)에 쓴 뒤 os.link: 같은 이름이면 409(덮어쓰지 않음)"""
        name = bg_name(name) if bg else upload_name(name)
        if name is None:
            exts = [e[1:] for e in IMAGES] if bg else UPLOAD_EXTS
            return 400, f"파일 이름 · 확장자가 맞지 않습니다(글자 · 숫자 · 빈칸 · . _ ( ) - 만{', 폴더는 한 단계' if bg else ''}, {' · '.join(exts)})"
        root = self.backgrounds if bg else self.uploads
        dest = root / name
        if bg:
            with contextlib.suppress(OSError):
                dest.parent.mkdir(mode=0o700, exist_ok=True)
            if dest.parent.is_symlink() or not dest.parent.is_dir():
                return 400, "폴더가 맞지 않습니다"
        tmp, size = root / f".{uuid.uuid4().hex}.part", 0
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > UPLOAD_MAX:
                        return 413, "요청 본문이 너무 큽니다"
                    await asyncio.to_thread(f.write, chunk)
            try:
                os.link(tmp, dest)
            except FileExistsError:
                return 409, "같은 이름의 파일이 이미 있습니다"
        except OSError:
            return 500, "파일을 쓰지 못했습니다"
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return 201, {"name": name, "size": size}
