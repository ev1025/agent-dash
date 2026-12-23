"""가짜 흐름 sample(조각 9, 조각 10 전의 yolo_synth): 입력 확인 -> 가이드 추출(Claude) -> 생성(작업) -> 검사 -> 승인 대기 -> 저장
검사 실패 · 거부면 다시, 시도는 run.max_attempts번까지. 단계의 내용만 가짜이고 길(턴 실행기 · 작업 실행기)은 진짜다.
규약은 docs/flows.md 4.4절: 컴파일 · 체크포인터 · 실행은 상황판이 한다"""
import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt


class State(TypedDict, total=False):
    input: dict  # 실행 meta의 칸 값(n · bad · delay)
    attempt: int
    guide: str
    job: dict
    check: dict
    decision: str
    feedback: str
    saved: str
    fail: str  # 끝 상태에 있으면 실패(이어 하기 없음)


def build(run) -> StateGraph:
    top = run.max_attempts

    def check_input(st):  # 칸 범위는 상황판이 이미 봤다(jobs.check_fields)
        if not {"n", "bad", "delay"} <= set(st["input"]):
            raise ValueError("입력 칸이 빠졌습니다")
        return {}

    def guide(st):  # 열쇠 · 프롬프트는 상태에서만 만든다(다시 돌아도 같게)
        note = f" 사람 의견: {st['feedback']}" if st.get("feedback") else ""
        prompt = f"YOLO 합성 시험의 가이드를 한 줄로 써 주세요. 생성 개수 {st['input']['n']}.{note}"
        return {"guide": run.claude(f"guide:{st['attempt']}", prompt, model="sonnet", tools="")}

    def generate(st):
        cfg = {"n": st["input"]["n"], "delay": st["input"]["delay"]}
        return {"job": run.tool(f"generate:{st['attempt']}", "sample_count", cfg)}

    def inspect(st):  # 가짜 판정: bad번째 시도까지는 실패
        a, got = st["attempt"], (st["job"].get("result") or {}).get("n")
        check = {"ok": a > st["input"]["bad"] and got == st["input"]["n"], "attempt": a, "n": got}
        return {"check": check, "attempt": a + 1} if not check["ok"] and a < top else {"check": check}

    def approve(st):  # interrupt와 순수 코드만(재개 때 처음부터 다시 돈다)
        ans = interrupt({"attempt": st["attempt"], "max": top, "check": st["check"], "job": st["job"],
                         "guide": st["guide"][:500]})
        out = {"decision": ans["action"], "feedback": ans.get("feedback") or ""}
        if ans["action"] == "approve":
            return out
        if st["attempt"] < top:
            return out | {"attempt": st["attempt"] + 1}
        return out | {"fail": f"시도 {top}번을 다 썼습니다(마지막: 거부)"}

    def save(st):  # 같은 이름으로 덮어써 두 번 돌아도 같게
        tmp = run.dir / "saved.json.tmp"
        tmp.write_text(json.dumps({"job": st["job"], "guide": st["guide"], "attempt": st["attempt"]}), encoding="utf-8")
        os.replace(tmp, run.dir / "saved.json")
        return {"saved": "saved.json"}

    def after_inspect(st):  # 실패이고 시도가 남으면 생성만 다시(가이드는 다시 안 돎), 마지막 실패는 사람이 정함
        return "generate" if not st["check"]["ok"] and st["check"]["attempt"] < top else "approve"

    def after_approve(st):
        if st["decision"] == "approve":
            return "save"
        return END if st.get("fail") else "guide"

    g = StateGraph(State)
    for name, fn in (("check_input", check_input), ("guide", guide), ("generate", generate), ("inspect", inspect),
                     ("approve", approve), ("save", save)):
        g.add_node(name, run.node(name, fn))
    g.add_edge(START, "check_input")
    g.add_edge("check_input", "guide")
    g.add_edge("guide", "generate")
    g.add_edge("generate", "inspect")
    g.add_conditional_edges("inspect", after_inspect, ["generate", "approve"])
    g.add_conditional_edges("approve", after_approve, ["save", "guide", END])
    g.add_edge("save", END)
    return g
