"""흐름 yolo_synth(조각 10): 3D 묶음(작업 body_batch) -> 생성(작업 zimage_gen) -> 갤러리(장마다 사람 판정) -> 기록(verdicts.json)
Claude 호출 0. 생성 전 확인은 합성 탭 확인 카드에서 한 번(흐름 안에서 다시 멈추지 않음). 재시도는 생성 도구 안(자동 탈락에만, 시드만)이고
사람이 거부한 장은 다시 만들지 않는다. 규약은 docs/flows.md 4.4절, 단계 · 칸은 docs/gen2d.md 9 · 10절"""
import contextlib
import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

CARD = ("name", "img", "box", "plan_box", "cls", "head", "pitch", "dist", "conditions", "score")  # 갤러리 후보 칸
VERDICT = {"approve": "승인", "reject": "거부"}


def rows_of(items: list, dec: dict) -> list:
    """판정 기록 줄(변형마다). 판정 전이면 '미판정'"""
    return [{"name": x["name"], "head": x["head"], "pitch": x["pitch"], "dist": x["dist"], "conditions": x["conditions"],
             "cls": x["cls"], "seed": x["attempts"][-1]["seed"] if x["attempts"] else None, "attempts": x["attempts"],
             "verdict": "자동 탈락" if x["drop"] else VERDICT.get(dec.get(x["name"]), "미판정"), "drop": x["drop"],
             "score": x["score"], "box": x["box"], "plan_box": x["plan_box"], "applied": x["applied"]} for x in items]


class State(TypedDict, total=False):
    input: dict  # 실행 meta의 칸 값(묶음 칸 + 배경 이름 + prompt)
    attempt: int
    batch: str  # 묶음 작업 id
    gen: str  # 생성 작업 id
    result: dict  # 생성 도구 결과 R
    decisions: dict  # {이름: approve · reject}
    feedback: str
    fail: str  # 끝 상태에 있으면 실패(이어 하기 없음)


def build(run) -> StateGraph:
    def batch(st):
        cfg = {k: v for k, v in st["input"].items() if k != "prompt" and v is not None}  # 빈 칸은 보내지 않음(= 기본값)
        return {"batch": run.tool("batch", "body_batch", cfg)["job"]}

    def generate(st):
        got = run.tool("generate", "zimage_gen", {"batch": st["batch"], "background": st["input"]["background"],
                                                  "prompt": st["input"]["prompt"]})
        return {"gen": got["job"], "result": got["result"]}

    def write(st, rows: list, feedback: str) -> None:  # 같은 이름으로 덮어써 두 번 돌아도 같게(시각은 실행 meta의 created)
        res = st["result"]
        doc = {"run": run.meta["id"], "created": run.meta["created"], "batch": st["batch"], "gen": st["gen"],
               "input": st["input"], **{k: res.get(k) for k in ("prompts", "settings", "env", "timing")},
               "feedback": feedback, "rows": rows}
        tmp = run.dir / "verdicts.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, run.dir / "verdicts.json")

    def gallery(st):  # interrupt와 같은 내용 덮어쓰기만(재개 때 처음부터 다시 돈다)
        try:
            items = st["result"]["items"]
            cards = [{k: x[k] for k in CARD} | {"tries": len(x["attempts"])} for x in items if x["drop"] is None]
            drops = [{"name": x["name"], "drop": x["drop"], "tries": len(x["attempts"]),
                      "gen": f"gen/{x['name']}_a{len(x['attempts']) - 1}.jpg" if x["attempts"] else None}
                     for x in items if x["drop"] is not None]
            rows = rows_of(items, {})
        except (KeyError, TypeError, AttributeError, IndexError):
            return {"fail": "생성 결과 모양이 맞지 않습니다"}
        if not cards:  # 모두 자동 탈락: 판정할 장이 없다
            return {"decisions": {}, "feedback": ""}
        with contextlib.suppress(OSError):  # 판정 전 기록(미판정): 취소해도 탈락 사유 · 시도 · 점수가 비교 표에 남게
            write(st, rows, "")
        ans = interrupt({"kind": "gallery", "job": st["gen"], "batch": st["batch"], "candidates": cards, "drops": drops})
        return {"decisions": ans["decisions"], "feedback": ans.get("feedback") or ""}

    def record(st):
        rows = rows_of(st["result"]["items"], st.get("decisions") or {})
        write(st, rows, st.get("feedback") or "")
        if any(r["verdict"] == "승인" for r in rows) and run.runs.synth_use:
            run.runs.synth_use(st["input"], run.meta["id"])
        return {}

    def after_gallery(st):
        return END if st.get("fail") else "record"

    g = StateGraph(State)
    for name, fn in (("batch", batch), ("generate", generate), ("gallery", gallery), ("record", record)):
        g.add_node(name, run.node(name, fn))
    g.add_edge(START, "batch")
    g.add_edge("batch", "generate")
    g.add_edge("generate", "gallery")
    g.add_conditional_edges("gallery", after_gallery, ["record", END])
    g.add_edge("record", END)
    return g
