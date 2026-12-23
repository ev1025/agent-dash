"""조건 보기 도구(조각 18): 배경 그림 한 장에 2D 생성과 같은 후처리(시간 · 구름 · 적외선 · 날씨)를 입힌 그림 1장(CPU)

규약(조각 5): <zimage_python> look.py --config <작업>/job.json --out <작업>/out
job.json: background(배경 그림 절대 경로) · weather · time · camera(한 값씩, post.ORDER 목록) · seed + 고정 칸 m3d_src(이 저장소에
  없는 별도 후처리 코드 폴더: weather.py · m3_ext.py, 문구의 '기존 코드'가 이것). 사람 층 · 상자 없음(눈은 내리는 눈만: 눈 덮인 배경은 GPU라 그리지 않음)
내는 것: out/look.jpg(1280 × 720, 다른 크기는 늘여 맞춤) · out/result.json. stdout 끝에 {"result": R}(R은 result.json과 같음)
종료 코드: 0 끝 / 1 실행 실패(쓰기) / 2 입력 오류(일하기 전). 문구 · 결과에 경로 없음
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen  # noqa: E402  (입력 읽기 · 외부 코드 불러오기 · 진행 줄, 무거운 불러오기 없음)
from gen import cv2, post  # noqa: E402

W, H = gen.W, gen.H


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        job = json.loads(Path(a.config).read_text(encoding="utf-8"))
        bg, seed, src = Path(str(job["background"])), job["seed"], Path(job["m3d_src"])
        combo = {k: job[k] for k in post.ORDER}
    except (OSError, ValueError, TypeError) as e:
        gen.fail(2, f"입력 오류: job.json을 읽지 못했습니다({type(e).__name__})")
    except KeyError as e:
        gen.fail(2, f"입력 오류: 칸 없음 {e}")
    if any(combo[k] not in opts for k, opts in post.ORDER.items()):
        gen.fail(2, "입력 오류: 조건(weather · time · camera) 값")
    if type(seed) is not int or not 0 <= seed < 2**31:
        gen.fail(2, "입력 오류: seed는 0 ~ 2^31 - 1 정수")
    if not all((src / f).is_file() for f in gen.SRC_FILES[:2]):
        gen.fail(2, "기존 코드 파일이 없습니다: m3d_src 폴더에 " + " · ".join(gen.SRC_FILES[:2]))
    img = gen.decode(bg, cv2.IMREAD_COLOR)
    if img is None:
        gen.fail(2, "입력 오류: 배경 그림을 읽지 못했습니다")
    if img.shape[:2] != (H, W):
        img = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
    weather, m3x = (gen.load_mod(src / f) for f in gen.SRC_FILES[:2])
    img, applied = post.apply_conditions(img, None, combo, seed, {"post_dark": m3x.post_dark, "weather": weather},
                                         gray_bg=post.gray(img))
    out = Path(a.out)
    gen.jpg(out / "look.jpg", img)
    res = {"image": "look.jpg", "size": [W, H], "conditions": combo, "applied": applied, "seed": seed}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    gen.emit({"result": res})
    return 0


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001  (쓰기 실패 등: stderr 끝이 작업 기록에)
        traceback.print_exc()
        sys.exit(1)
