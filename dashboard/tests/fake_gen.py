"""테스트용 가짜 생성기: tools/design/2d/zimage/gen.py의 겉모양만(표준 라이브러리, GPU · 모델 없이). 결과 꼴은 docs/gen2d.md 4.4절

fake_gen.py --config <job.json> --out <폴더>. job.json batch(끝난 묶음 out/)의 manifest.json을 읽어 계획(count · start · stop, 실제
도구와 같은 post.plan)의 [start, stop) 장마다 진행 줄, out/img/<이름>.jpg(배경 바이트 그대로) · out/label/<이름>.txt(manifest 상자,
클래스 = manifest cls) · out/layer/<이름>.png(층 자리, 배경 바이트 그대로) · out/gen/<이름>_a<k>.jpg(시도마다), 끝에 {"result": R}.
장 이름 n<계획 번호 4자리>_<보기 이름>, 조건 6칸. 동작은 프롬프트 글의 낱말(빈칸으로 나눈 조각)로 정한다
- DROP: 계획 번호 3의 배수가 '틀 어긋남'(시도 4번) · ALLDROP: 전부 '틀 어긋남' · CUT: 계획 2번이 '계획 잘림'(시도 0번) ·
  FAIL: 메모리 문턱처럼 {"msg"} 한 줄 뒤 종료 1 · BADIN: 입력 오류 종료 2 · SLOW: 장마다 0.5초 ·
  TAIL: 마지막 작업(start > 0 · stop = count)만 장마다 2초 · NOCOUNT: job.json count가 없으면(옛 흐름) 종료 1 ·
  NOLAYER: 층 없는 예전 결과(items에 layer 칸 없음 · out/layer 없음) ·
  OLD: 조각 15 전 결과(장 이름 = 보기 이름 · 조건 3칸 · count 등 무시 · 보기마다 1장 · prompts 카메라 열쇠 · prompt_frame 없음)
- 계획 · 말 · 줄인 상자는 post.py의 ORDER · PERSON · DEFAULT · picked · plan · words · shrink 등을 ast로 골라 표준 라이브러리
  이름공간에서 실행(같은 식을 두 번 적지 않음, 상황판 가상환경에 numpy 없음)
"""
import ast
import itertools
import json
import math
import random
import re
import sys
import time
from pathlib import Path

POST = Path(__file__).resolve().parents[2] / "tools" / "design" / "2d" / "zimage" / "post.py"
NAMES = ("ORDER", "PERSON", "DEFAULT", "POSE", "WHO", "CLOTHES", "HEIGHT", "HEAD", "SCENE", "TAIL", "ONE", "picked", "plan",
         "seeds", "words", "frame", "height", "shrink")
SCORE = {"box_iou": 0.9, "mask_iou": 0.8, "area_ratio": 1.1, "conf": 0.9, "oks": 0.7, "vis_diff": 12.0, "vis_tex": 4.0}
COUNT_MAX, CHUNK = 10_000, 24


def post_ns() -> dict:
    tree = ast.parse(POST.read_text(encoding="utf-8"))
    keep = [s for s in tree.body if isinstance(s, ast.FunctionDef) and s.name in NAMES
            or isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id in NAMES for t in s.targets)]
    ns = {"math": math, "random": random, "itertools": itertools, "re": re}
    exec(compile(ast.Module(keep, []), str(POST), "exec"), ns)  # noqa: S102  (저장소의 post.py)
    return ns


def say(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def main() -> int:
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    job, out = json.loads(Path(a["--config"]).read_bytes()), Path(a["--out"])
    said = set(job["prompt"].split())
    if "FAIL" in said or "NOCOUNT" in said and job.get("count") is None:
        say({"msg": "메모리 여유가 70GiB로 80GiB보다 적어 멈췄습니다"})
        print("fake_gen: 실패 흉내", file=sys.stderr)
        return 1
    if "BADIN" in said:
        print("입력 오류: 흉내", file=sys.stderr)
        return 2
    p = post_ns()
    man = json.loads((Path(job["batch"]) / "manifest.json").read_bytes())
    bg, (W, H), rows = Path(job["background"]).read_bytes(), man["bg_size"], man["variants"]
    old = "OLD" in said
    try:
        picked = p["picked"](man.get("conditions") or {})
    except ValueError:
        print("입력 오류: 조건 값", file=sys.stderr)
        return 2
    if old:  # 조각 15 전: 보기마다 1장, 조건 3칸(고른 첫 값)
        count, start, stop = len(rows), 0, len(rows)
        plan = [{"view": v, **{k: picked[k][0] for k in p["ORDER"]}} for v in range(len(rows))]
    else:
        count = len(rows) if job.get("count") is None else job["count"]
        start, stop = job.get("start") or 0, count if job.get("stop") is None else job["stop"]
        if not (1 <= count <= COUNT_MAX and 0 <= start < stop <= count and stop - start <= CHUNK):
            print("입력 오류: count · start · stop", file=sys.stderr)
            return 2
        plan = p["plan"]({"view": list(range(len(rows))), **picked}, count, man["seed"])
    slow = 0.5 if "SLOW" in said else 2.0 if "TAIL" in said and start > 0 and stop == count else 0
    nolayer = "NOLAYER" in said or old
    for k in ("img", "label", "gen") if nolayer else ("img", "label", "layer", "gen"):
        (out / k).mkdir()
    say({"progress": 0, "msg": "모델 올리는 중"})
    items, prompts, m = [], {}, stop - start
    for j, i in enumerate(range(start + 1, stop + 1), 1):
        pl = plan[i - 1]
        r = rows[pl["view"]]
        name = r["name"] if old else f"n{i:04d}_{r['name']}"
        combo = {k: pl[k] for k in (p["ORDER"] if old else (*p["ORDER"], *p["PERSON"]))}
        first = p["seeds"](man["seed"], i)[0]
        prompts[name] = p["words"](man["posture"], combo, first)
        cut = "CUT" in said and i == 2
        bad = cut or "ALLDROP" in said or ("DROP" in said and i % 3 == 0)
        attempts = []
        for k in range(0 if cut else 4 if bad else 1):
            say({"progress": (j - 1) / m, "msg": f"{i}/{count} · {name} · 시도 {k + 1}"})
            (out / "gen" / f"{name}_a{k}.jpg").write_bytes(bg)
            attempts.append({"seed": first + k, "drop": "틀 어긋남" if bad else None})
        time.sleep(slow)
        box_bg = r["box_bg"] if old else p["shrink"](r | {"kp_bg": []}, p["height"](combo) * man.get("scale", 1))["box_bg"]  # 화면 속 키(발밑 고정)
        item = {"name": name, "i": i, "head": r["head"], "pitch": r["pitch"], "dist": r["dist"], "conditions": combo,
                "cls": man["cls"], "attempts": attempts, "drop": ("계획 잘림" if cut else "틀 어긋남") if bad else None,
                "img": None, "label": None, **({} if nolayer else {"layer": None}),
                "box": None, "plan_box": box_bg, "score": None, "applied": []}
        if not bad:
            x0, y0, x1, y1 = box_bg
            box = [math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)]
            (out / "img" / f"{name}.jpg").write_bytes(bg)
            (out / "label" / f"{name}.txt").write_text(
                f"{man['cls']} {(box[0] + box[2]) / 2 / W:.6f} {(box[1] + box[3]) / 2 / H:.6f} {(box[2] - box[0]) / W:.6f} "
                f"{(box[3] - box[1]) / H:.6f}\n", encoding="ascii", newline="\n")
            applied = [x for x in (combo["time"] if combo["time"] != "점심" else None, "구름" if combo["weather"] == "구름" else None,
                                   "적외선" if combo["camera"] == "적외선" else None,
                                   combo["weather"] if combo["weather"] in ("비", "눈") else None) if x]
            item |= {"img": f"img/{name}.jpg", "label": f"label/{name}.txt", "box": box, "score": dict(SCORE), "applied": applied}
            if not nolayer:
                (out / "layer" / f"{name}.png").write_bytes(bg)
                item["layer"] = f"layer/{name}.png"
        items.append(item)
        say({"progress": j / m, "msg": f"{i}/{count} · {name} · {item['drop'] or '통과'}"})
    settings = {"steps": 9, "guidance": 0, "cscale": 0.6, "cscale_early": [0.9, 3], "depth_smooth": 0, "grow": 28, "n": man["n"], "tries": 4, "seg_conf": 0.25,
                "drop": {"person_conf": 0.25, "pick_iou": 0.3, "min_px": 80, "blob": 0.6, "fit_iou": 0.6, "fit_area": 1.5, "arm_far": 0.05, "arm_hand": 0.5, "face_conf": 0.5},
                "post": {"time": {}, "cloud": {}, "ir": {}, "weather": {}, "bright": 110, "snow_v": 2, "dark_to": {},
                         "ir_floor": 70, "ir_lift": 0.6, "gain": {}, "bright_gain": 0.5, "harmonize": {}, "snow_look": [],
                         "snow_cscale": 0.8, "snow_prompt": None}}
    res = {"count": len(items), "made": sum(x["drop"] is None for x in items), "prompts": prompts,
           "prompt_frame": p["frame"](job["prompt"]),
           "settings": settings | {"person": {"who": p["WHO"], "clothes": p["CLOTHES"], "height": p["HEIGHT"], "scale": man.get("scale", 1)}},
           "timing": {"load_s": 0.0, "per_s": 0.0, "total_s": 0.0, "embed_s": 0.0},
           "env": {"torch": "fake", "diffusers": "fake", "transformers": "fake", "ultralytics": "fake", "gpu": "fake",
                   "crop_wide": 0}, "items": items}
    if old:
        cams = dict.fromkeys(x["conditions"]["camera"] for x in items)
        res = {k: v for k, v in res.items() if k != "prompt_frame"} | {
            "prompts": {c: f"CCTV security camera footage, {man['posture']}, {job['prompt']}, {c}" for c in cams},
            "settings": settings, "timing": {"load_s": 0.0, "per_s": 0.0, "total_s": 0.0}}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    say({"result": res})
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
