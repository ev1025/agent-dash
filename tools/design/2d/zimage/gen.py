"""2D 생성 도구(조각 10): 3D 묶음(깊이 · 실루엣) -> Z-Image-Turbo + ControlNet 깊이 inpaint -> 사람 고르기 · 자동 탈락 ·
재시도(시드만) -> 붙이기 · 색 맞춤 -> 시간 · 구름 · 적외선 · 날씨 후처리 -> YOLO 상자

규약(조각 5): <zimage_python> gen.py --config <작업>/job.json --out <작업>/out
job.json: batch(끝난 body_batch 작업의 out/ 절대 경로) · background(배경 절대 경로, 묶음 manifest background와 같은 이름 ·
  1280 × 720) · prompt(사용자 글 0 ~ 2000자) · count(장 수 N 1 ~ COUNT_MAX, null · 없음 = 보기 수) · start · stop(이 작업이 그릴
  계획 자리 [start, stop), null · 없음 = 0 · count, 한 작업 rb.MAX장까지) + 고정 칸 model(Z-Image-Turbo snapshot 폴더) ·
  controlnet(Union 2.1 safetensors) · yolo_seg · yolo_pose · m3d_src(이 저장소에 없는 별도 후처리 코드 폴더:
  weather.py · m3_ext.py · img_box.py. 필요한 함수는 docs/gen2d.md 4.3절, 문구의 '기존 코드'가 이것)
장 계획(조각 15, docs/gen2d.md 3.3 · 4절): post.plan(보기 × 조건 6칸, N, 묶음 시드)를 작업마다 다시 세어 [start, stop)만 그린다.
  장 이름 n<계획 번호 4자리>_<보기 이름>, 사람 칸은 프롬프트 말 + 화면 속 키 비율(post.shrink, 발밑 고정)
내는 것: out/img/<이름>.jpg(통과 장, JPEG 95) · out/label/<이름>.txt(YOLO 한 줄, 클래스 = manifest cls) ·
  out/layer/<이름>.png(통과 장의 사람 층: 배경 크기 BGRA, 붙인 자리 · 가장자리 그대로, 색 맞춤 · 조건 후처리 전. 영상 합성(조각 13)이 씀) ·
  out/gen/<이름>_a<k>.jpg(시도 k마다 생성 원본, 렌더 크기) · out/result.json. stdout에 진행 줄 {"progress", "msg"},
  끝에 {"result": R}(R 칸은 docs/gen2d.md 4.4절, result.json과 같음)
종료 코드: 0 끝 / 1 실행 실패(모델 · GPU · RAM 문턱 · 상자 파일 검사) / 2 입력 오류(모델을 올리기 전). 문구 · 결과에 경로 없음
torch · diffusers · ultralytics는 load_gpu() 안에서만 불러온다. 그림자는 만들지 않는다. Z-Image-Turbo는 guidance 0이라
부정 프롬프트가 듣지 않아 쓰지 않는다. 통과 여부는 사람이 정한다(점수는 표시만)
"""
import argparse
import functools
import importlib.util
import itertools
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(4096 * 4096)  # 배경 그림 폭탄: cv2를 불러오기 전에 정해야 듣는다
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parents[1] / "3d" / "image" / "mann3d"))
import post  # noqa: E402
import render_batch as rb  # noqa: E402  (상자 글 · 검사, 무거운 불러오기 없음)
from post import cv2, np  # noqa: E402

W, H = 1280, 720  # weather.py 고정 크기
TRIES, STEPS, GUIDANCE, CSCALE, SEG_CONF = 4, 9, 0, 0.6, 0.25  # 시도(첫 + 재시도 3) · 그리기 설정(
# 제어 세기 0.6: 0.8 · 0.9는 맨몸 깊이를 따라 전신복 · 등쪽 검은 맨몸 · 둘레 밝은 띠, 0.6은 옷 · 신발 · 머리카락이 나오고
# 자세는 그대로(같은 시드 후보 비교 12-13))
EARLY = (0.9, 3)  # 든 팔(post.raised)이 있는 사람 그리기의 앞 단계 제어 세기(조각 55): 앞 3단계만 0.9(가는 팔이 실루엣을 따름),
# 뒤는 CSCALE(옷 · 머리카락은 뒤 단계가 그림). 12-21 팔 빠진 눕기 입력 같은 시드 4장: 통과 1 -> 4. 팔 말(post.arms)과 같이 써야
# 가는 팔 자리에 물건(검은 판 · 쇠파이프)이 아니라 팔이 나옴. 서기(든 팔 없음)에 쓰면 옷이 몸에 붙어(전신복 · 맨다리) 뺌
SNOW_CSCALE = 0.8  # 눈 덮인 배경: 배경 윤곽선(canny)을 조건으로 전체를 다시 그리는 제어 세기(img2img는 세기 0.55 이하면 바닥
# 색이 그대로, 0.6 이상이면 구조물 · 배치가 바뀐 다른 장면, 12-13 실측)
SNOW_TRY = ()  # 비교용 후보 세기(out/snow_try_<세기>.jpg). 12-13 비교: 0.6은 구조가 무너지고 1.0은 장면 일부가 다른 것으로 바뀜
DEPTH_SMOOTH = 0  # 사람 깊이 조건: 몸 안 깊이를 이 σ(렌더 px)로 흐림(post.ctrl_depth). 0 = 그대로
PERSON_TRY = ()  # 비교용 사람 후보 (제어 세기, 깊이 다듬기 σ): 변형마다 첫 시드로 더 그려 gen/<이름>_try_<세기>_<σ>.jpg
# (붙이지 않음). 12-13 비교: 세기 0.6이 옷 · 등쪽 · 밝은 띠 모두 나음(CSCALE로), 깊이 다듬기 σ6은 차이 없음
SRC_FILES = ("weather.py", "m3_ext.py", "img_box.py")
IMG_BOX = ("feather", "harmonize", "visibility")  # img_box.py에서 골라 쓰는 함수(꼭대기의 torch · ultralytics는 안 부름)
NAME = re.compile(r"[A-Za-z0-9_]{1,80}")
GiB = 1 << 30
RAM_START, RAM_RSS, RAM_AVAIL = 120 * GiB, 40 * GiB, 80 * GiB  # 시작 때 여유 · 도는 중 자기 RSS · 여유
CACHE_VARS = ("XDG_CACHE_HOME", "TORCH_HOME", "YOLO_CONFIG_DIR", "MPLCONFIGDIR", "TRITON_CACHE_DIR")
COUNT_MAX = 10_000  # 한 실행 장 수 상한(등록표 jobs.COUNT_MAX와 같아야 한다, 시험이 대조)
SPAN_BAD = "입력 오류: count · start · stop"


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, allow_nan=False) + "\n")  # 한 번에 쓴다(RAM 지킴 스레드와 줄이 섞이지 않게)
    sys.stdout.flush()


def fail(code: int, msg: str):
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def decode(path: Path, flags):
    try:
        return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), flags)  # imread는 윈도우 한글 경로에서 실패
    except (OSError, cv2.error):
        return None


def jpg(path: Path, img) -> None:
    done, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not done:
        raise RuntimeError(f"{path.name}을 JPEG로 만들지 못함")
    path.write_bytes(buf.tobytes())


def png(path: Path, img) -> None:
    done, buf = cv2.imencode(".png", img)
    if not done:
        raise RuntimeError(f"{path.name}을 PNG로 만들지 못함")
    path.write_bytes(buf.tobytes())


def load_mod(path: Path):
    """외부 코드(m3d_src) 파일을 그 자리에서 모듈로(이름 캐시 없이, 같은 폴더의 다른 파일은 그 파일이 스스로 sys.path에 넣음)"""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _num(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def check(config: str) -> SimpleNamespace:
    """입력 확인(torch 없이, 모델을 올리기 전): job.json · 묶음 manifest · 변형마다 깊이 · 실루엣 · 배경. 틀리면 종료 2"""
    try:
        job = json.loads(Path(config).read_text(encoding="utf-8"))
        batch, user, bg_path = Path(job["batch"]), job["prompt"], Path(str(job["background"]))
        for k in ("model", "controlnet", "yolo_seg", "yolo_pose"):
            if not isinstance(job[k], str):
                fail(2, f"입력 오류: {k}")
        src = Path(job["m3d_src"])
        span = [job.get(k) for k in ("count", "start", "stop")]
        samples = job.get("samples")  # 샘플 몸 방향(조각 62): 없음 = 섞인 차례 그대로
    except (OSError, ValueError, TypeError, AttributeError) as e:
        fail(2, f"입력 오류: job.json을 읽지 못했습니다({type(e).__name__})")
    except KeyError as e:
        fail(2, f"입력 오류: 칸 없음 {e}")
    if not (isinstance(user, str) and len(user) <= 2000):
        fail(2, "입력 오류: prompt는 2000자 이하 글이어야 합니다")
    if any(v is not None and type(v) is not int for v in span):
        fail(2, SPAN_BAD)
    if samples is not None and not (isinstance(samples, list) and all(type(a) is str and a.isdigit() and int(a) < 360 for a in samples)
                                    and 1 <= len(samples) == len(set(samples)) <= 2):
        fail(2, "입력 오류: samples는 몸 방향 글자(\"0\" ~ \"359\") 1 ~ 2개")
    if not all((src / f).is_file() for f in SRC_FILES):
        fail(2, "기존 코드 파일이 없습니다: m3d_src 폴더에 " + " · ".join(SRC_FILES))
    try:
        man = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
        n, seed, cls, posture, rows = man["n"], man["seed"], man["cls"], man["posture"], man["variants"]
        scale = man.get("scale", 1)  # 키 비율(옛 묶음은 없음 = 1)
        picked = post.picked(man.get("conditions") or {})
    except (OSError, ValueError, TypeError, AttributeError) as e:
        fail(2, f"입력 오류: 묶음 목록(manifest.json)을 읽지 못했습니다({type(e).__name__})")
    except KeyError as e:
        fail(2, f"입력 오류: 묶음 목록에 칸 없음 {e}")
    if not (type(n) is int and n > 0 and n % 16 == 0):
        fail(2, "입력 오류: 렌더 크기 n은 16의 배수여야 합니다(Z-Image)")
    if posture not in post.POSE or cls not in (0, 1) or type(cls) is not int or type(seed) is not int or not (
            isinstance(rows, list) and rows):
        fail(2, "입력 오류: 묶음 목록의 posture · cls · seed · variants")
    if not (type(scale) in (int, float) and 0.5 <= scale <= 1):
        fail(2, "입력 오류: 묶음 목록의 scale(키 비율)은 0.5 ~ 1")
    count = len(rows) if span[0] is None else span[0]
    start, stop = span[1] or 0, count if span[2] is None else span[2]
    if not (1 <= count <= COUNT_MAX and 0 <= start < stop <= count and stop - start <= rb.MAX):
        fail(2, SPAN_BAD)
    if not man.get("background") or bg_path.name != man["background"]:
        fail(2, "입력 오류: 배경이 묶음을 만든 배경과 다릅니다(배경 없는 묶음은 생성하지 않음)")
    bg = decode(bg_path, cv2.IMREAD_COLOR)
    if bg is None or bg.shape[:2] != (H, W) or man.get("bg_size") != [W, H]:
        fail(2, f"입력 오류: 배경은 {W} × {H}여야 합니다")
    for r in rows:
        try:
            ok = (NAME.fullmatch(r["name"]) and isinstance(r["place"], dict) and _num(r["place"]["k"]) and r["place"]["k"] > 0
                  and len(r["place"]["t"]) == 2 and all(map(_num, r["place"]["t"])) and len(r["box_bg"]) == 4
                  and len(r["kp_bg"]) == len(r["sc"]) == 17 and all(_num(r[k]) for k in ("head", "pitch", "dist")))
        except (KeyError, TypeError):
            ok = False
        if not ok:
            fail(2, "입력 오류: 묶음 변형 칸(name · head · pitch · dist · place · box_bg · kp_bg · sc)")
        r["depth"] = decode(batch / "depth" / f"{r['name']}.png", cv2.IMREAD_UNCHANGED)
        m = decode(batch / "mask" / f"{r['name']}.png", cv2.IMREAD_GRAYSCALE)
        if r["depth"] is None or m is None or r["depth"].shape != (n, n) or r["depth"].dtype != np.uint16 or m.shape != (n, n):
            fail(2, f"입력 오류: 깊이 · 실루엣 그림이 없거나 {n} × {n}이 아닙니다: {r['name']}")
        r["mask"] = m > 127
    first = [[v for v, r in enumerate(rows) if round(r["head"]) % 360 == int(a)] for a in samples or ()]  # 샘플 k번의 보기들
    return SimpleNamespace(job=job, user=user, src=src, n=n, seed=seed, cls=cls, posture=posture, rows=rows, picked=picked,
                           count=count, start=start, stop=stop, bg=bg, scale=scale, first=first,
                           total=count if start else stop)  # 진행 글의 전체 장 수: 샘플 작업(0부터)은 그 작업의 장 수


def cache_env(model: str, tmp: str) -> dict:
    """오프라인 · 쓰기 자리 환경(bwrap에서 /는 읽기 전용): 모델 경로에 /hub/가 있으면 그 hub를 HF 캐시로.
    YOLO_OFFLINE: ultralytics가 불러올 때 온라인 확인(DNS)을 하지 않고, 사용 기록(sync)을 밖으로 보내지 않게"""
    env = {"HF_HUB_OFFLINE": "1", "YOLO_OFFLINE": "1"} | {k: f"{tmp}/{k.lower()}" for k in CACHE_VARS}
    if "/hub/" in model:
        env["HF_HUB_CACHE"] = model.split("/hub/")[0] + "/hub"
    return env


def ram():
    """(자기 RSS, MemAvailable) 바이트. /proc가 없으면(PC) None"""
    try:
        rss = re.search(r"^VmRSS:\s+(\d+) kB", Path("/proc/self/status").read_text(), re.M)
        avail = re.search(r"^MemAvailable:\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M)
        return int(rss.group(1)) << 10, int(avail.group(1)) << 10
    except (OSError, AttributeError):
        return None


def ram_problem(rss: int, avail: int, start: bool = False):
    if start:
        return f"메모리 여유 {avail / GiB:.0f}GiB가 {RAM_START // GiB}GiB보다 적어 시작하지 않습니다" if avail < RAM_START else None
    if rss > RAM_RSS:
        return f"생성 프로세스 메모리가 {rss / GiB:.0f}GiB로 {RAM_RSS // GiB}GiB를 넘어 멈췄습니다"
    if avail < RAM_AVAIL:
        return f"메모리 여유가 {avail / GiB:.0f}GiB로 {RAM_AVAIL // GiB}GiB보다 적어 멈췄습니다"
    return None


def guard() -> None:
    """RAM 지킴: 시작 때 한 번, 그 뒤 5초마다. 넘으면 {"msg"} 한 줄 뒤 종료 1(스레드에서 프로세스째)"""
    st = ram()
    if st and (msg := ram_problem(*st, start=True)):
        emit({"msg": msg})
        fail(1, msg)

    def loop():
        while True:
            time.sleep(5)
            st = ram()
            if st and (msg := ram_problem(*st)):
                emit({"msg": msg})
                print(msg, file=sys.stderr, flush=True)
                os._exit(1)

    threading.Thread(target=loop, daemon=True).start()


def boost(run, left: list):
    """ControlNet forward 감싸기: left[0]이 남은 동안 부를 때마다 세기 EARLY[0](하나씩 줄임), 그 뒤는 부른 세기 그대로.
    파이프라인(diffusers 0.41)은 단계마다 controlnet을 한 번 부르고 단계별 세기 인자가 없다"""
    def fwd(*a, conditioning_scale=1.0, **kw):
        if left[0] > 0:
            left[0] -= 1
            conditioning_scale = EARLY[0]
        return run(*a, conditioning_scale=conditioning_scale, **kw)
    return fwd


def load_gpu(job: dict, n: int):
    """GPU 갈래(GPU 서버 첫 실측에서 처음 돈다, PC 시험은 가짜로 바꿔 끼움). 모델을 한 번 올려 embed · draw · seg · pose ·
    env를 가진 객체를 돌려준다. API 이름은 실제 생성으로 확인(diffusers 0.41 문서 미확인)"""
    import torch

    torch.zeros(1, device="cuda")  # GPU 0을 먼저 잡는다(상황판 감시의 붙기 상한 120초 안에 보이게)
    import diffusers
    import transformers
    import ultralytics
    import ultralytics.utils.ops as uo
    from diffusers import ZImageControlNetInpaintPipeline, ZImageControlNetModel
    from PIL import Image
    from ultralytics import YOLO

    crop, wides = getattr(uo, "crop_mask", None), [0]
    if crop is not None:  # 분할 마스크를 검출 상자로 자르면 상자 밖 팔다리가 잘린다: 상자를 1.5배로
        def wide(masks, boxes, f=1.5):
            wides[0] += 1  # 패치가 실제로 불렸는지(다른 모듈이 원래 함수를 직접 불러 쓰면 0으로 남는다)
            c, h = (boxes[:, :2] + boxes[:, 2:]) / 2, (boxes[:, 2:] - boxes[:, :2]) * f / 2
            return crop(masks, torch.cat([c - h, c + h], 1))

        uo.crop_mask = wide
    seg, pose = YOLO(job["yolo_seg"]), YOLO(job["yolo_pose"])
    dt = torch.bfloat16
    cn = ZImageControlNetModel.from_single_file(job["controlnet"], torch_dtype=dt)
    left = [0]  # 앞 단계 세기를 줄 남은 단계 수(든 팔이 있는 사람 그리기만 EARLY[1], 눈 배경은 0)
    cn.forward = boost(cn.forward, left)
    pipe = ZImageControlNetInpaintPipeline.from_pretrained(job["model"], controlnet=cn, torch_dtype=dt)
    te, pipe.text_encoder = pipe.text_encoder, None  # 글 인코더는 CPU(Union CN과 같이 GPU에 안 들어감)
    pipe.to("cuda")
    pipe.text_encoder = te
    pipe.set_progress_bar_config(disable=True)

    def found(r):
        return r.boxes.xyxy.cpu().numpy().tolist(), r.boxes.conf.cpu().numpy().tolist()

    class Gpu:
        @property
        def env(self):  # 결과를 쓸 때 읽는다: crop_wide = 1.5배 패치가 불린 수
            return {"torch": torch.__version__, "diffusers": diffusers.__version__, "transformers": transformers.__version__,
                    "ultralytics": ultralytics.__version__, "gpu": torch.cuda.get_device_name(0), "crop_wide": wides[0]}

        def embed(self, text):
            with torch.no_grad():  # no_grad 밖이면 글 인코더 계산 그래프가 RAM에 쌓인다
                pe, _ = pipe.encode_prompt(text, device="cpu", do_classifier_free_guidance=False)
            return [e.detach().to("cuda", dt) for e in pe]

        def snowify(self, emb, image, control, seed, scale):
            """배경 전체를 다시 그림(눈 덮인 배경): 마스크 전체 + 윤곽선 조건으로 구조를 지킴. 같은 크기 BGR"""
            h, w = image.shape[:2]
            left[0] = 0
            g = pipe(prompt_embeds=emb, image=Image.fromarray(image[..., ::-1].copy()),
                     mask_image=Image.new("L", (w, h), 255), control_image=Image.fromarray(control),
                     controlnet_conditioning_scale=scale, height=h, width=w, num_inference_steps=STEPS,
                     guidance_scale=GUIDANCE, generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            return cv2.resize(cv2.cvtColor(np.array(g.convert("RGB")), cv2.COLOR_RGB2BGR), (w, h))

        def draw(self, emb, image, mask, control, seed, scale=CSCALE, early=0):
            left[0] = early  # 앞 early 단계만 세기 EARLY[0]
            g = pipe(prompt_embeds=emb, image=Image.fromarray(image[..., ::-1].copy()),
                     mask_image=Image.fromarray(mask.astype(np.uint8) * 255), control_image=Image.fromarray(control),
                     controlnet_conditioning_scale=scale, height=n, width=n, num_inference_steps=STEPS,
                     guidance_scale=GUIDANCE, generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            return cv2.cvtColor(np.array(g.convert("RGB")), cv2.COLOR_RGB2BGR)

        def seg(self, img):
            r = seg.predict(img, imgsz=n, conf=SEG_CONF, classes=[0], retina_masks=True, half=True, verbose=False,
                            device=0)[0]
            if r.masks is None:
                return []
            boxes, confs = found(r)
            return list(zip(boxes, confs, (r.masks.data.cpu().numpy() > 0.5)))

        def pose(self, img):
            r = pose.predict(img, imgsz=n, conf=SEG_CONF, half=True, verbose=False, device=0)[0]
            if r.keypoints is None:
                return []
            c = r.keypoints.conf  # 보임 칸이 없는 자세 모델이면 None(얼굴 방향 검사를 하지 않음)
            xy = r.keypoints.xy.cpu().numpy()
            return list(zip(found(r)[0], xy, [None] * len(xy) if c is None else c.cpu().numpy()))

    return Gpu()


def score(dets, j, met, plan, plan_box, row, pose_kp, img, a_bg, box, ib) -> dict:
    """표시만 하는 점수(통과는 사람이 정함): 상자 IoU · 마스크 IoU · 넓이비 · 확신도 · OKS(자세 모델 대 계획 관절) · 보임"""
    k, t = float(row["place"]["k"]), np.array(row["place"]["t"], float)
    plan_kp = (np.array(row["kp_bg"], float) - t) / k  # 배경 = k × 렌더 + t
    o = post.oks(pose_kp, plan_kp, np.array(row["sc"]) > 0, int(plan.sum()))  # pose_kp = 얼굴 검사 때 고른 자세(없으면 None)
    x0, y0, x1, y1 = post.around(box, W, H)
    diff, tex = post.finite(ib["visibility"](img[y0:y1, x0:x1], a_bg[y0:y1, x0:x1] > 0.5))
    return {"box_iou": round(post.iou(dets[j][0], plan_box), 4), **met, "conf": round(float(dets[j][1]), 4),
            "oks": None if o is None else round(o, 4), "vis_diff": diff, "vis_tex": tex}


def one(i: int, name: str, row: dict, combo: dict, text: str, st, eng, embed, ib: dict, ext: dict, out: Path, j: int, m: int,
        look=None) -> dict:
    """계획 한 장(번호 i, 작업 안 차례 j / m, row = 키 비율로 줄인 보기 행, combo = 조건 6칸, text = 이 장의 말):
    그리기 -> 사람 고르기 -> 검사(자동 탈락이면 시드만 바꿔 다시) -> 붙이기 -> 후처리 -> 상자 -> 저장.
    눈이면 눈 덮인 배경(st.snow) 위에, look = 눈 모습(post.SNOW_LOOK). embed(말) = 작업 안 캐시한 임베딩"""
    n = st.n
    item = {"name": name, "i": i, "head": row["head"], "pitch": row["pitch"], "dist": row["dist"], "conditions": combo,
            "cls": st.cls, "attempts": [], "drop": None, "img": None, "label": None, "layer": None, "box": None,
            "plan_box": row["box_bg"], "score": None, "applied": []}
    plan, snow = row["mask"], combo["weather"] == "눈"
    bg = st.snow if snow else st.bg
    if post.edge(plan):  # 계획 실루엣이 렌더 밖으로 잘림: 그리지 않는다
        return item | {"drop": "계획 잘림"}
    area = post.grow(plan, post.grow_px(n))
    ctrl, plan_box = post.ctrl_depth(row["depth"], DEPTH_SMOOTH), post.box_of(plan)
    plain = post.plain(bg, post.warp(area.astype(np.uint8) * 255, row["place"], (W, H)) >= 128, n)
    kp, vis = post.plan_kp(row), np.array(row["sc"]) > 0
    early = EARLY[1] if post.raised(kp, vis) else 0  # 앞 단계 세기는 든 팔이 있는 장만(조각 55: 서기는 옷이 몸에 붙어서 뺌)
    for s, d in PERSON_TRY:  # 비교용 후보: 첫 시도와 같은 시드
        jpg(out / "gen" / f"{name}_try_{s}_{d}.jpg",
            eng.draw(embed(text), plain, area, post.ctrl_depth(row["depth"], d), post.seeds(st.seed, i, 1)[0], scale=s))
    for k, seed in enumerate(post.seeds(st.seed, i, TRIES)):
        emit({"progress": (j - 1) / m, "msg": f"{i}/{st.total} · {name} · 시도 {k + 1}"})
        g = eng.draw(embed(text), plain, area, ctrl, seed, early=early)
        jpg(out / "gen" / f"{name}_a{k}.jpg", g)
        dets = eng.seg(g)
        pk, why = post.pick([d[0] for d in dets], [d[1] for d in dets], plan_box, area)
        if why is None:
            why, met = post.check_mask(dets[pk][2], plan)
        if why is None:  # 팔 어긋남(조각 55): 몸 틀은 맞아도 든 팔(손)이 빠진 장
            why = post.check_arms(dets[pk][2], kp, vis, int(plan.sum()))
        if why is None:  # 얼굴 방향 어긋남(조각 66): 앞 · 뒤 계획인데 자세 모델 코 · 눈 보임이 반대인 장
            pose_kp, pose_conf = post.pose_of(eng.pose(g), dets[pk][0])
            why = post.check_face(row["sc"], pose_conf)
        if why is None:
            g_bg, a_bg = post.layer(g, ib["feather"](post.largest(post.off_canvas(post.largest(dets[pk][2]), g, plain)).astype(np.uint8)), row["place"], (W, H))
            img = post.blend(bg, g_bg, a_bg, ib["harmonize"], np.random.default_rng(seed))
            box = post.box_of(a_bg > 0.5)
            why = None if box else "작음"  # 배경 공간에서 1px도 안 남음
        item["attempts"].append({"seed": seed, "drop": why})
        if why is None:
            break
    if why:
        return item | {"drop": why}
    img, applied = post.apply_conditions(img, box, combo, seed, ext, gray_bg=st.gray, look=look, alpha=a_bg)
    applied = ["눈덮임"] * snow + applied
    label = rb.box_text(box, W, H, cls=st.cls)
    if not rb.check_box(label):
        fail(1, f"상자 파일 형식이 맞지 않습니다: {name}")
    jpg(out / "img" / f"{name}.jpg", img)
    (out / "label" / f"{name}.txt").write_bytes(label.encode("ascii"))
    png(out / "layer" / f"{name}.png", post.layer_png(g_bg, a_bg))
    return item | {"img": f"img/{name}.jpg", "label": f"label/{name}.txt", "layer": f"layer/{name}.png", "box": box,
                   "applied": applied,
                   "score": score(dets, pk, met, plan, plan_box, row, pose_kp, img, a_bg, box, ib)}


def make(st, out: Path, load) -> int:
    t0 = time.perf_counter()
    weather, m3x = (load_mod(st.src / f) for f in SRC_FILES[:2])
    ib = post.load_src(st.src / "img_box.py", IMG_BOX)
    ib["harmonize"] = functools.partial(ib["harmonize"], **post.HARM)
    ext = {"post_dark": m3x.post_dark, "weather": weather}
    for k in ("img", "label", "layer", "gen"):
        (out / k).mkdir(parents=True, exist_ok=True)
    plan = post.plan({"view": list(range(len(st.rows))), **st.picked}, st.count, st.seed, st.first)  # 작업마다 같은 계획
    todo = []  # (번호, 이름, 줄인 행, 조건 6칸, 말 조각, 말). 팔 말 · 얼굴 방향 말은 보기(몸 방향 · 각)마다 계획 관절로(조각 55 · 64)
    for i in range(st.start + 1, st.stop + 1):
        p = plan[i - 1]
        row, who = st.rows[p["view"]], post.person_seed(st.seed, p)  # 같은 사람은 같은 옷 말(생성 시드는 장마다 seeds)
        cond = {k: p[k] for k in (*post.ORDER, *post.PERSON)}
        arm, look = post.arms(post.plan_kp(row), np.array(row["sc"]) > 0), post.face(row["sc"])
        todo.append((i, f"n{i:04d}_{row['name']}", post.shrink(row, post.height(p) * st.scale), cond,
                     post.words(st.posture, cond, who, arm, look), post.prompt(st.posture, st.user, cond, who, arm, look)))
    st.gray = post.gray(st.bg)  # 실제 적외선 배경이면 RGB 요청도 적외선 후처리 · 눈 배경도 무채색
    emit({"progress": 0, "msg": "모델 올리는 중"})
    eng = load(st.job, st.n)
    embs, spent = {}, [0.0]

    def embed(text):  # 말마다 한 번(작업당 서로 다른 말 <= rb.MAX), 시간 합은 timing.embed_s(첫 실측용)
        if text not in embs:
            t = time.perf_counter()
            embs[text] = eng.embed(text)
            spent[0] += time.perf_counter() - t
        return embs[text]

    st.snow = snow_prompt = None
    if any(x[3]["weather"] == "눈" for x in todo):  # 눈은 늘 쌓인 눈 위: 작업마다 한 번
        emit({"progress": 0, "msg": "눈 덮인 배경 만드는 중"})
        snow_prompt = post.SNOW_PROMPT[st.gray]
        e, ctrl = eng.embed(snow_prompt), post.canny(st.bg)

        def snowy(scale):
            g = eng.snowify(e, st.bg, ctrl, st.seed, scale)
            return cv2.cvtColor(cv2.cvtColor(g, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR) if st.gray else g

        st.snow = snowy(SNOW_CSCALE)
        jpg(out / "snow.jpg", st.snow)
        for s in SNOW_TRY:
            jpg(out / f"snow_try_{s}.jpg", snowy(s))
    t1 = time.perf_counter()
    items, looks, m = [], itertools.cycle(post.SNOW_LOOK), len(todo)
    for j, (i, name, row, cond, _, text) in enumerate(todo, 1):
        look = next(looks) if cond["weather"] == "눈" else None
        items.append(one(i, name, row, cond, text, st, eng, embed, ib, ext, out, j, m, look))
        emit({"progress": j / m, "msg": f"{i}/{st.total} · {name} · {items[-1]['drop'] or '통과'}"})
    t2 = time.perf_counter()
    # prompts는 장마다 바뀌는 조각만(사용자 글 2000자 × 24장 전문이면 결과 줄 상한 jobs.RESULT_MAX를 넘어 결과를 버림)
    res = {"count": len(items), "made": sum(x["drop"] is None for x in items), "prompts": {x[1]: x[4] for x in todo},
           "prompt_frame": post.frame(st.user),
           "settings": {"steps": STEPS, "guidance": GUIDANCE, "cscale": CSCALE, "cscale_early": list(EARLY), "depth_smooth": DEPTH_SMOOTH, "grow": post.grow_px(st.n), "n": st.n,
                        "tries": TRIES, "seg_conf": SEG_CONF,
                        "drop": {"person_conf": post.PERSON_CONF, "pick_iou": post.PICK_IOU, "min_px": post.MIN_PX,
                                 "blob": post.BLOB, "fit_iou": post.FIT_IOU, "fit_area": post.FIT_AREA, "arm_far": post.ARM_FAR,
                                 "arm_hand": post.HAND, "face_conf": post.FACE_CONF},
                        "post": {"time": post.TIME, "cloud": post.CLOUD, "ir": post.IR, "weather": post.WEATHER,
                                 "bright": post.BRIGHT, "snow_v": post.SNOW_V, "dark_to": post.DARK_TO,
                                 "ir_floor": post.IR_FLOOR, "ir_lift": post.IR_LIFT, "gain": post.GAIN, "bright_gain": post.BRIGHT_GAIN,
                                 "harmonize": post.HARM, "snow_look": post.SNOW_LOOK, "snow_cscale": SNOW_CSCALE,
                                 "snow_prompt": snow_prompt},
                        "person": {"who": post.WHO, "clothes": post.CLOTHES, "height": post.HEIGHT, "scale": st.scale}},  # 문턱 · 후처리 ·
           # 사람 말 값을 고친 뒤에도 기록을 가르게
           "timing": {"load_s": round(t1 - t0, 2), "per_s": round((t2 - t1) / len(items), 2), "total_s": round(t2 - t0, 2),
                      "embed_s": round(spent[0], 2)},
           "env": eng.env, "items": items}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, allow_nan=False, indent=1), encoding="utf-8",
                                     newline="\n")
    emit({"result": res})
    return 0


def main(argv=None, load=None) -> int:
    """load = 모델 올리기(job, n) -> 생성기. 없으면 실제 GPU(load_gpu) + 오프라인 · 캐시 환경 + RAM 지킴. 시험은 가짜를 넘긴다"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    st = check(a.config)
    if load is None:
        os.environ.update(env := cache_env(st.job["model"], os.environ.get("TMPDIR") or tempfile.gettempdir()))
        for k in CACHE_VARS:
            os.makedirs(env[k], exist_ok=True)
        guard()
        load = load_gpu
    return make(st, Path(a.out), load)


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001  (모델 · 가중치를 못 읽음 · GPU 오류: stderr 끝이 작업 기록에)
        traceback.print_exc()
        sys.exit(1)
