"""흐름 yolo_synth(조각 10 · 15): 3D 묶음(작업 body_batch) -> 샘플(작업 zimage_gen, 계획 1 · 2번) -> 샘플 확인(N > 2일 때 멈춤:
승인이면 양산(미리 한 장별 판정은 갤러리로 넘김, 조각 81), 거부면 두 장 '거부'로 기록하고 끝) -> 생성(zimage_gen을 CHUNK장씩 차례로) -> 갤러리(장마다 사람 판정) -> 기록(verdicts.json)
Claude 호출 0. 재시도는 생성 도구 안(자동 탈락에만, 시드만)이고 사람이 거부한 장은 다시 만들지 않는다. 샘플 두 장은 다시 그리지 않고
N장에 든다. 규약은 docs/flows.md 4.4절, 단계 · 칸은 docs/gen2d.md 9 · 10절.
옛 실행(조각 15 전 체크포인트: 상태에 result 없이 generate 앞 · 갤러리 대기, 장에 job 없음)도 같은 단계 이름으로 이어 간다"""
import contextlib
import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

CARD = ("name", "img", "box", "plan_box", "cls", "head", "pitch", "dist", "conditions", "score")  # 갤러리 후보 칸
VERDICT = {"approve": "승인", "reject": "거부"}
CHUNK = 24  # 생성 작업 하나의 장 수(= render_batch.MAX · synth.BATCH_MAX, 시험이 대조): 결과 줄 64KiB · 비킬 때 잃는 몫
BAD = "생성 결과 모양이 맞지 않습니다"


def rows_of(items: list, dec: dict, gen: str, why: dict | None = None, boxes: dict | None = None) -> list:
    """판정 기록 줄(장마다). 판정 전이면 '미판정'. job = 그 장을 그린 작업(옛 장은 gen), reason = 사람이 적은 거부 사유(거부 줄만).
    boxes = 사람이 고친 상자(조각 103): 그 장은 box = 고친 값, box_auto = 자동 상자"""
    fixed = {x["name"]: boxes[x["name"]] for x in items if x["drop"] is None and x["name"] in (boxes or {})}
    return [{"name": x["name"], "head": x["head"], "pitch": x["pitch"], "dist": x["dist"], "conditions": x["conditions"],
             "cls": x["cls"], "seed": x["attempts"][-1]["seed"] if x["attempts"] else None, "attempts": x["attempts"],
             "verdict": "자동 탈락" if x["drop"] else VERDICT.get(dec.get(x["name"]), "미판정"), "drop": x["drop"],
             "reason": (why or {}).get(x["name"]) if not x["drop"] and dec.get(x["name"]) == "reject" else None,
             "score": x["score"], "box": fixed.get(x["name"], x["box"]), "plan_box": x["plan_box"], "applied": x["applied"],
             "job": x.get("job") or gen} | ({"box_auto": x["box"]} if x["name"] in fixed else {}) for x in items]


def add(res: dict | None, job: str, got: dict) -> dict:
    """작업 결과를 합친다: 장마다 job, prompts 합침, count · made 더함, timing은 작업마다 목록, settings · env · prompt_frame은 첫 작업 것"""
    items, timing = [x | {"job": job} for x in got["items"]], [got["timing"] | {"job": job}]
    if res is None:
        return got | {"items": items, "timing": timing}
    return res | {"items": res["items"] + items, "prompts": res["prompts"] | got["prompts"], "count": res["count"] + got["count"],
                  "made": res["made"] + got["made"], "timing": res["timing"] + timing}


class State(TypedDict, total=False):
    input: dict  # 실행 meta의 칸 값(묶음 칸 + 배경 이름 + prompt + count)
    attempt: int
    batch: str  # 묶음 작업 id
    gen: str  # 첫 생성 작업 id(샘플 작업, 옛 실행은 generate 작업)
    result: dict  # 합친 생성 결과
    decisions: dict  # {이름: approve · reject}
    reasons: dict  # {이름: 거부 사유}(조각 42: 거부한 장마다, flows.resume이 검사)
    stopped: bool  # 샘플에서 그만둠(조각 42 취소 탭이 셈)
    pre: dict  # 샘플 확인에서 미리 한 판정 {decisions, reasons, boxes}(조각 81 · 103: 갤러리 멈춤에 실어 화면이 채워 보임, 최종은 갤러리 답)
    boxes: dict  # {이름: 고친 상자 [x0, y0, x1, y1]}(조각 103, 갤러리 답)
    feedback: str
    fail: str  # 끝 상태에 있으면 실패(이어 하기 없음)


def build(run) -> StateGraph:
    def count(st) -> int:
        """N = 입력 count, 없으면 보기 수(옛 실행: 몸 방향 격자 head_n 또는 목록 heads)"""
        inp = st["input"]
        return inp.get("count") or (len(inp["heads"]) if "heads" in inp else inp["head_n"]) * inp["pitch_n"] * inp["dist_n"]

    def gen_cfg(st, a: int, b: int) -> dict:
        inp = st["input"]
        return {"batch": st["batch"], "background": inp["background"], "prompt": inp["prompt"], "count": count(st),
                "start": a, "stop": b} | ({"samples": inp["samples"]} if inp.get("samples") else {})  # 조각 62(작업마다 같은 계획)

    def batch(st):
        cfg = {k: v for k, v in st["input"].items() if k not in ("prompt", "count", "samples") and v is not None}  # 빈 칸은 보내지 않음(= 기본값)
        return {"batch": run.tool("batch", "body_batch", cfg)["job"]}

    def sample(st):
        got = run.tool("sample", "zimage_gen", gen_cfg(st, 0, min(2, count(st))))
        if not isinstance(got["result"], dict):  # 결과 줄 없음(버림): 갤러리처럼 실패로 끝
            return {"gen": got["job"], "fail": BAD}
        return {"gen": got["job"], "result": add(None, got["job"], got["result"])}

    def generate(st):  # 한 단계 안에서 CHUNK장씩 차례로: 다시 돌면 끝난 작업은 결과만 받는다(run.tool)
        res, n, gen = st.get("result"), count(st), st.get("gen")  # result 없음 = 옛 체크포인트(0부터, N = 보기 수)
        for c, a in enumerate(range(len(res["items"]) if res else 0, n, CHUNK)):
            got = run.tool("generate" if c == 0 else f"generate_{c + 1}", "zimage_gen", gen_cfg(st, a, min(a + CHUNK, n)))
            if not isinstance(got["result"], dict):
                return {"fail": BAD}
            res, gen = add(res, got["job"], got["result"]), gen or got["job"]
        return {"result": res, "gen": gen}

    def write(st, rows: list, feedback: str) -> None:  # 같은 이름으로 덮어써 두 번 돌아도 같게(시각은 실행 meta의 created)
        res = st["result"]
        doc = {"run": run.meta["id"], "created": run.meta["created"], "batch": st["batch"], "gen": st["gen"],
               "input": st["input"], **{k: res.get(k) for k in ("prompts", "prompt_frame", "settings", "env", "timing")},
               "feedback": feedback, "stopped": bool(st.get("stopped")), "rows": rows}  # stopped = 샘플에서 그만둠(조각 42 취소 탭)
        tmp = run.dir / "verdicts.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, run.dir / "verdicts.json")

    def cards(st) -> tuple:
        """(후보, 자동 탈락, 미판정 기록 줄). 결과 꼴이 틀리면 KeyError 등"""
        items, gen = st["result"]["items"], st["gen"]
        cs = [{k: x[k] for k in CARD} | {"tries": len(x["attempts"]), "job": x.get("job") or gen}
              for x in items if x["drop"] is None]
        drops = [{"name": x["name"], "drop": x["drop"], "tries": len(x["attempts"]),
                  "gen": f"gen/{x['name']}_a{len(x['attempts']) - 1}.jpg" if x["attempts"] else None, "job": x.get("job") or gen}
                 for x in items if x["drop"] is not None]
        return cs, drops, rows_of(items, {}, gen)

    def pre_of(st, names) -> tuple:
        """샘플에서 미리 한 판정 가운데 지금 후보(names)의 것: (decisions, reasons, boxes)"""
        pre = st.get("pre") or {}
        dec = {k: v for k, v in (pre.get("decisions") or {}).items() if k in names}
        return (dec, {k: v for k, v in (pre.get("reasons") or {}).items() if dec.get(k) == "reject"},
                {k: v for k, v in (pre.get("boxes") or {}).items() if k in names})

    def sample_gate(st):  # 샘플 두 장 확인: 승인(미리 한 장별 판정을 실을 수 있음, 조각 81) · 거부(그만두기, 후보마다 사유)
        n = count(st)
        if st.get("fail") or n <= 2:  # 샘플 결과 꼴이 틀림(끝) · 샘플 작업이 전부(갤러리에서 판정)
            return {}
        try:
            cs, drops, rows = cards(st)
        except (KeyError, TypeError, AttributeError, IndexError):
            return {"fail": BAD}
        with contextlib.suppress(OSError):  # 판정 전 기록(미판정): 취소해도 비교 표에 남게
            write(st, rows, "")
        ans = interrupt({"kind": "sample", "job": st["gen"], "batch": st["batch"], "count": n, "candidates": cs, "drops": drops})
        if ans.get("action") == "approve":  # 의견은 갤러리 의견 앞에 이어 기록(record)
            pre = ({"decisions": ans.get("decisions") or {}, "reasons": ans.get("reasons") or {}}
                   | ({"boxes": ans["boxes"]} if ans.get("boxes") else {}))  # 고친 상자(조각 103)
            if pre["decisions"] or pre.get("boxes"):  # 미리 한 판정은 바로 기록(생성 중에 취소해도 남게)
                with contextlib.suppress(OSError):
                    write(st, rows_of(st["result"]["items"], pre["decisions"], st["gen"], pre["reasons"], pre.get("boxes")),
                          ans.get("feedback") or "")
            return {"feedback": ans.get("feedback") or "", "pre": pre}
        return {"decisions": dict.fromkeys((c["name"] for c in cs), "reject"), "reasons": ans.get("reasons") or {},
                "feedback": ans.get("feedback") or "", "stopped": True}

    def gallery(st):  # interrupt와 같은 내용 덮어쓰기만(재개 때 처음부터 다시 돈다)
        if st.get("fail"):  # 생성 결과 꼴이 틀림
            return {}
        try:
            cs, drops, _ = cards(st)
        except (KeyError, TypeError, AttributeError, IndexError):
            return {"fail": BAD}
        if not cs:  # 모두 자동 탈락: 판정할 장이 없다(샘플 확인 의견은 그대로)
            return {"decisions": {}}
        dec, why, bx = pre_of(st, {c["name"] for c in cs})
        with contextlib.suppress(OSError):  # 판정 전 기록(미판정 · 샘플에서 미리 한 판정): 취소해도 탈락 사유 · 시도 · 점수 · 샘플 확인 의견이 남게
            write(st, rows_of(st["result"]["items"], dec, st["gen"], why, bx), st.get("feedback") or "")
        ans = interrupt({"kind": "gallery", "job": st["gen"], "batch": st["batch"], "candidates": cs, "drops": drops}
                        | ({"pre": {"decisions": dec, "reasons": why} | ({"boxes": bx} if bx else {})} if dec or bx else {}))
        said = [x for x in (st.get("feedback"), ans.get("feedback")) if x]  # 샘플 확인 의견 + 갤러리 의견(옛 실행은 갤러리 것만)
        return {"decisions": ans["decisions"], "reasons": ans.get("reasons") or {}, "boxes": ans.get("boxes") or {},
                "feedback": "\n".join(said)}

    def record(st):
        rows = rows_of(st["result"]["items"], st.get("decisions") or {}, st["gen"], st.get("reasons"), st.get("boxes"))
        for r in rows:  # 고친 상자는 라벨 파일로(조각 103): 받기 · 자료 묶기가 그 파일을 읽는다. 못 쓰면 실패(판정은 다시 보내면 됨)
            if "box_auto" in r and run.runs.synth_label:
                run.runs.synth_label(r["job"], r["name"], r["box"])
        write(st, rows, st.get("feedback") or "")
        if any(r["verdict"] == "승인" for r in rows) and run.runs.synth_use:
            run.runs.synth_use(st["input"], run.meta["id"])
        return {}

    def after_sample(st):
        return END if st.get("fail") else "record" if "decisions" in st else "generate"

    def after_gallery(st):
        return END if st.get("fail") else "record"

    g = StateGraph(State)
    for name, fn in (("batch", batch), ("sample", sample), ("sample_gate", sample_gate), ("generate", generate),
                     ("gallery", gallery), ("record", record)):
        g.add_node(name, run.node(name, fn))
    g.add_edge(START, "batch")
    g.add_edge("batch", "sample")
    g.add_edge("sample", "sample_gate")
    g.add_conditional_edges("sample_gate", after_sample, ["generate", "record", END])
    g.add_edge("generate", "gallery")  # 옛 체크포인트의 다음 단계(generate · gallery)가 같은 이름 통로(branch:to:<단계>)로 남는다
    g.add_conditional_edges("gallery", after_gallery, ["record", END])
    g.add_edge("record", END)
    return g
