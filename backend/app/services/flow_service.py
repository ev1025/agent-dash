"""작업 흐름 엔진(조각 9): 등록표 · 실행 상태(var/runs) · 실행 스레드(LangGraph) · 단계 도우미(Claude 단계 · 도구 단계)
차례 · 규칙은 docs/flows.md 4절"""
import os

# LangGraph를 부르기 전에 덮어쓴다. 엄격 msgpack 값은 import 때 읽힌다(설치한 1.3.0 checkpoint/serde/_msgpack.py).
# 추적 판정(설치한 langsmith 0.16.10 utils.tracing_is_enabled)은 LANGSMITH_TRACING_V2 -> LANGCHAIN_TRACING_V2 ->
# LANGSMITH_TRACING -> LANGCHAIN_TRACING 차례로 처음 있는 값을 본다: 앞 두 이름을 덮어써야 물려받은 값과 상관없이 꺼진다.
# 상황판 프로세스 안의 값이라 자식(턴 · 작업)에는 가지 않는다(turns.child_env 허용 목록)
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGSMITH_TRACING_V2"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"

import contextlib
import shutil
import sqlite3
import sys
import threading
import time
import types
import uuid
from pathlib import Path

from app.services import job_service as jobs
from app.services.turn_service import BILLINGS, WORKFLOWS, Session, blocked_slash, loads, now_iso

try:  # 없거나 깨져도(ImportError 밖의 예외 포함) 상황판은 뜬다: 시작 · 승인/거부 · 이어 하기만 503
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.types import Command
    ENGINE = "ok"
except Exception:
    SqliteSaver = Command = None
    ENGINE = "missing"

# 등록표: 바꾸려면 저장소에서 고쳐 배포한다(조각 5 TOOLS와 같음). 칸 형식 · 검사는 jobs.check_fields
FLOWS = {
    "sample": {  # 조각 9 가짜 흐름(단계 내용만 가짜, 길은 진짜): 엔진 · 턴 · 작업 실행기 시험용
        "label": "시험 흐름(가짜 단계)", "group": "AI", "graph": str(WORKFLOWS / "sample" / "graph.py"),
        "steps": [["check_input", "입력 확인"], ["guide", "가이드 추출"], ["generate", "생성"], ["inspect", "검사"],
                  ["approve", "승인 대기"], ["save", "저장"]],
        "max_attempts": 3, "claude_max": 10,
        "fields": {"n": {"type": "int", "label": "생성 개수", "min": 1, "max": 100, "default": 3},
                   "bad": {"type": "int", "label": "검사 실패 횟수(시험)", "min": 0, "max": 3, "default": 0},
                   "delay": {"type": "float", "label": "단계 간격(초)", "min": 0, "max": 10, "default": 0.5}}},
    # 조각 10 · 15: 3D 묶음 -> 샘플 2장 -> 샘플 확인 -> 생성(24장씩) -> 갤러리(장마다 사람 판정) -> 기록(docs/gen2d.md 9절).
    # Claude 호출 0. own: 합성 탭 확인 카드로만 시작(POST /api/runs는 400). queue: 다른 실행이 돌아도 시작 · 답을 받고 작업마다
    # 앞선 실행을 기다린다(여러 자세는 자세마다 실행 하나, docs/yolo_detect.md 6절). 칸 = 묶음 칸(배경은 꼭, 사람 3칸 포함) + 프롬프트 +
    # 장 수(없으면 보기 수: 옛 실행)
    "yolo_synth": {
        "label": "YOLO 합성", "group": "AI", "graph": str(WORKFLOWS / "yolo_synth" / "graph.py"), "own": True,
        "steps": [["batch", "3D 묶음"], ["sample", "샘플"], ["sample_gate", "샘플 확인"], ["generate", "생성"],
                  ["gallery", "판정"], ["record", "기록"]],
        "max_attempts": 1, "claude_max": 0, "queue": True,
        "rules": ["synth_protect"],  # 꼭 있어야 하는 흐름 규칙 id(폴더가 있는데 hooks.json이 없거나 빠지면 고장: policy.load_flow_rules)
        "fields": {**jobs.BODY_BATCH["fields"], "background": jobs.BODY_BATCH["fields"]["background"] | {"optional": False},
                   "prompt": jobs.ZIMAGE["fields"]["prompt"],
                   "count": {"type": "int", "label": "장 수", "min": 1, "max": jobs.COUNT_MAX, "optional": True},
                   "samples": jobs.ZIMAGE["fields"]["samples"]}},  # 조각 62 샘플 몸 방향
    # 조각 11 공공문서: 요약 -> 요약 승인 -> 초안 -> 초안 승인 -> (디자인) -> 검사 -> 검수 -> 디자인 승인(docs/docs_flow.md 3.1 · 3.2절).
    # lock: 이 칸 값이 같은 끝나지 않은 실행이 있으면 시작 409(프로젝트마다 실행 1개).
    # lane docs(조각 22-1): GPU · 학습 큐를 쓰지 않아 다른 흐름과 같이 돈다. parallel: 공공문서끼리도 같이 돈다(프로젝트가 다르면).
    # LibreOffice는 작업마다 사용자 프로필(convert.to_pdf)이라 겹쳐도 됨
    "public_docs": {
        "label": "공공문서", "group": "Docs", "graph": str(WORKFLOWS / "public_docs" / "graph.py"),
        "steps": [["analyze", "요약"], ["toc_gate", "요약 승인"], ["draft", "초안"], ["draft_gate", "초안 승인"], ["design", "디자인"],
                  ["check", "검사 · 변환"], ["qa", "검수"], ["final_gate", "디자인 승인 · 내려받기"]],
        # 화면 단계 줄 묶음: 노드를 차례대로 모두 덮는다(test_flows)
        # 조각 49: 요약 · 초안(장마다 내용 배치) · 디자인 세 칸, 승인은 칸이 넘어갈 때만
        "track": [["요약", ["analyze", "toc_gate"]], ["초안", ["draft", "draft_gate"]], ["디자인", ["design", "check", "qa", "final_gate"]]],
        "max_attempts": 3, "claude_max": 32, "lock": "project", "lane": "docs", "parallel": True, "reopen": True,  # 상한 32: 발표 자료 디자인 시도마다 코드 1 + 오류 고치기 2 + 보고 3(조각 27)
        "rules": ["docs_only"],  # 꼭 있어야 하는 흐름 규칙 id(폴더가 있는데 hooks.json이 없거나 빠지면 고장: policy.load_flow_rules)
        "fields": {"project": {"type": "text", "label": "프로젝트(공공문서 칸에서 만든 이름)", "max": 80},
                   # 요청은 선택(조각 17). 자료 글도 요청도 없으면 분석 단계가 멈춘다
                   "request": {"type": "text", "label": "요청(선택: 무엇을 · 누구에게 · 쪽 수)", "min": 0,
                               "max": 4000},
                   "slides": {"type": "bool", "label": "문서 형태: 발표 자료(pptx, 끄면 문서 docx)", "default": False},
                   # 목적(조각 91에서 되살림): 일반은 프롬프트에 넣지 않는다. 뜻은 doc_common_rules.md '목적 · RFP'(RFP는 칸 없이 자료에서 알아봄)
                   "purpose": {"type": "choice", "label": "목적", "options": ["일반", "국책과제", "브리핑", "제안서"], "default": "일반"},
                   # 조각 14 Docs 조건: 작업 방식은 목차 · 초안 프롬프트의 조건 절, 보안 등급은 등급 관문(public_docs.grade_problem).
                   # 화면이 정한다(조각 17: 작업 방식 = 그 형태의 서식 유무, 등급 = 올린 자료의 가장 높은 등급).
                   # 조건 칸이 생기기 전의 실행(입력에 칸 없음)은 조건 절 · 등급 검사 없이 돈다
                   "mode": {"type": "choice", "label": "작업 방식", "options": ["새로 작성", "기존 서식 편집"], "default": "새로 작성"},
                   "grade": {"type": "choice", "label": "보안 등급(대외비는 받지 않음)", "options": ["public", "internal"],
                             "optional": True},
                   "max_pages": {"type": "int", "label": "장 · 쪽 수(0이면 무관)", "min": 0, "max": 200, "default": 0},
                   **jobs.COVER}},  # 표지의 로고 · 팀 · 작성자(조각 70, 발표 자료만). 이 칸이 없던 실행은 그대로 돈다
}
STATES = ("running", "stopping", "waiting", "done", "failed", "cancelled", "interrupted")
ACTIVE = ("running", "stopping")  # 스레드가 도는 실행(줄마다 동시에 1개, 승인 대기는 세지 않음)


def lane_of(flow: str) -> str:
    """흐름 줄(조각 22-1): 도는 실행 1개 검사 · queue 작업 대기는 같은 줄끼리만. 등록표 lane, 없으면 main(모르는 흐름도 main)"""
    return (FLOWS.get(flow) or {}).get("lane", "main")
TURN_ENDS = ("done", "failed", "stopped", "interrupted")
SUMMARY = ("id", "flow", "label", "status", "reason", "node", "attempt", "claude_calls", "resumable", "session",
           "created", "ended", "wait", "billing")
JOB_STATE = {"done": "끝(결과 줄 없음)", "failed": "실패", "cancelled": "취소됨", "interrupted": "중단됨"}
MISSING = "LangGraph 없음: 흐름을 시작하지 않습니다"
BUSY = "{} 실행이 도는 중입니다(승인 대기는 세지 않음). 끝난 뒤 다시"  # {} = 막은 실행의 흐름 이름
LOCKED = "이 프로젝트에 끝나지 않은 실행이 있습니다: 이어 하거나 취소하세요"
OTHER_RUN = "다른 흐름 실행이 도는 중"
AHEAD = "먼저 건 실행이 기다리는 중"
# 장비마다 맞출 값이 아닌 것은 모듈 상수(시험은 바꿔 끼운다)
POLL_S = 0.2
WAIT_S = 5  # 큐 관문 도구가 학습 큐 · GPU 0이 빌 때까지 기다리며 다시 보는 간격(1회 = 프로세스 목록 + nvidia-smi, 쓰기 없음)
DB_TIMEOUT_S = 5
DONE_LIST = 50
EVENTS_PAGE = 500


class StepFailed(Exception):
    """단계 도우미의 실패: 이유와 [이어 하기] 여부"""

    def __init__(self, reason: str, resumable: bool):
        super().__init__(reason)
        self.reason, self.resumable = reason, resumable


class Cancelled(Exception):
    """취소 깃발을 본 단계"""


class FlowFileError(Exception):
    """graph.py 불러오기 · 만들기 실패"""


def new_meta(rid: str, name: str, values: dict, billing: str = "sub") -> dict:
    now = now_iso()
    return {"id": rid, "flow": name, "label": FLOWS[name]["label"], "status": "running", "reason": None,
            "input": values, "node": None, "attempt": None, "claude_calls": 0, "session": None, "steps": {},
            "ask": None, "resumable": False, "created": now, "started": now, "ended": None, "billing": billing}


def meta_ok(m) -> bool:
    """칸 형식(등록표에서 빠진 흐름도 깨진 것으로)"""
    return (isinstance(m, dict) and m.get("flow") in FLOWS and m.get("status") in STATES
            and isinstance(m.get("created"), str) and isinstance(m.get("input"), dict)
            and isinstance(m.get("steps"), dict) and type(m.get("claude_calls")) is int
            and type(m.get("resumable")) is bool and (m.get("attempt") is None or type(m["attempt"]) is int)
            and all(m.get(k) is None or isinstance(m[k], str) for k in ("label", "reason", "node", "session", "ended", "wait"))
            and m.get("billing", "sub") in BILLINGS)


def open_run(m: dict) -> bool:
    """끝나지 않은 실행(등록표 lock이 세는 것): 도는 중 · 취소 중 · 승인 대기 · 이어 갈 수 있는 실패 · 중단"""
    return m["status"] in (*ACTIVE, "waiting") or (m["status"] in ("failed", "interrupted") and m["resumable"])


def same_dir(a, b) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, ValueError, TypeError):
        return False


def summary(run: "Run") -> dict:
    """목록 요약: meta 칸 + 입력의 장 수 · 자세(2D 생성 목록 줄 글) · 프로젝트 · 형태(Docs 카드, 조각 22). 없으면 None.
    job_ids: 이 실행이 단계마다 띄운 작업(한눈에 최근 작업이 흐름 줄 하나로 보임, 조각 21)"""
    return ({k: run.meta.get(k) for k in SUMMARY} | {k: run.meta["input"].get(k) for k in ("count", "posture", "project", "slides")}
            | {"job_ids": [v["job"] for v in run.meta["steps"].values() if isinstance(v, dict) and isinstance(v.get("job"), str)]})


def load_graph(path: str):
    """graph.py를 원본에서 컴파일해 불러온다(실행 스레드마다). __pycache__의 pyc는 읽지도 쓰지도 않는다(고치기 거부가 pyc에는
    안 걸림). sys.modules에 흐름 폴더 이름으로 넣는다: LangGraph가 문자열 형 주석(from __future__ import annotations)을 풀 때
    모듈을 찾고, 같은 이름이라 다시 불러와도 쌓이지 않는다"""
    name = f"agent_dash_flow_{Path(path).parent.name}"
    mod = sys.modules[name] = types.ModuleType(name)
    mod.__file__ = path
    exec(compile(Path(path).read_bytes(), path, "exec"), mod.__dict__)
    return mod


def turn_answer(s: Session, after: int, prompt: str) -> tuple[str, str]:
    """Claude 단계의 재사용 · 끝 판정: after 뒤 글이 prompt인 첫 user 기록의 턴(다음 user 기록 전)만 본다.
    ("text", 답) 끝 상태 done이고 오류 아닌 result / ("running", "") 끝 상태가 없고 세션이 쉬는 중 아님 /
    ("none", 마지막 result 글) 그 밖(기록 없음 · 실패 · 중지 · 중단됨)"""
    s.load()
    evs = s.events[after:]
    start = next((i for i, ev in enumerate(evs) if ev.get("kind") == "user"
                  and isinstance(ev.get("data"), dict) and ev["data"].get("text") == prompt), None)
    if start is None:
        return "none", ""
    end, result = None, None
    for ev in evs[start + 1:]:
        kind, d = ev.get("kind"), ev.get("data")
        if kind == "user":
            break
        if kind == "turn" and isinstance(d, dict) and d.get("state") in TURN_ENDS:
            end = d["state"]
        elif (kind == "claude" and isinstance(d, dict) and d.get("type") == "result"
              and not isinstance(d.get("parent_tool_use_id"), str)):  # 하위 에이전트의 result는 턴 끝이 아니다
            result = d
    text = result["result"] if result and isinstance(result.get("result"), str) else ""
    if end is None:
        return ("running", "") if s.meta.get("status") != "idle" else ("none", text)
    if end == "done" and result is not None and not result.get("is_error"):
        return "text", text
    return "none", text


def job_result(job) -> dict | None:
    """끝난(done) 작업 기록의 마지막 result 줄(조각 5 _finish가 적음). result.json은 읽지 않는다"""
    if job.meta["status"] != "done":
        return None
    job.load()
    return next((ev["data"] for ev in reversed(job.events)
                 if ev.get("kind") == "result" and isinstance(ev.get("data"), dict)), None)


class Run(Session):
    """실행 1개: meta.json(상태) + events.jsonl(기록). 조각 2 Session 그대로 + graph.py가 쓰는 단계 도우미"""
    LOG = "events.jsonl"

    def __init__(self, folder: Path, meta: dict, runs: "Runs"):
        super().__init__(folder, meta)
        self.runs = runs  # 턴 · 작업 실행기 · 세션 저장소 · config

    @property
    def max_attempts(self) -> int:
        return FLOWS[self.meta["flow"]]["max_attempts"]

    def node(self, name: str, fn):
        """단계 감싸기: 취소 확인, 지금 노드 · 시도를 meta에, 시작 · 끝 기록. 예외는 잡지 않는다(interrupt가 예외로 동작)"""
        def step(state):
            if self.stop_requested:
                raise Cancelled
            attempt = state.get("attempt")
            self.set(node=name, attempt=attempt)
            self.add("step", {"node": name, "state": "start", "attempt": attempt})
            out = fn(state)
            self.add("step", {"node": name, "state": "done", "attempt": attempt})
            return out
        return step

    def _login(self) -> None:
        login = self.runs.runner.login_state()
        if not login["ok"]:
            raise StepFailed(f"로그인 필요: {login['reason']}", True)

    def _session(self, model: str, tools: str | None, work_dir: str | None, fresh: bool, slot: str | None = None) -> Session:
        """실행의 흐름 세션. 없거나 보관됐거나 작업 폴더가 다르면 새로(채팅 입력은 막힘). fresh면 호출마다 새 세션이고
        실행의 세션 칸은 그대로 둔다(검수 차례: 앞 대화를 잇지 않음). 실행의 세션 칸에 흐름이 미리 둔 id가 있으면
        그 세션을 잇는다(공공문서의 프로젝트 세션). slot이면 실행 세션 대신 그 이름의 세션 칸(meta slots, 조각 27 디자인 시도)"""
        rs, work = self.runs, work_dir or self.runs.cfg["work_dirs"][0]
        slots = self.meta.get("slots") or {}
        s = None if fresh else rs.store.sessions.get((slots.get(slot) if slot else self.meta["session"]) or "")
        if s is None or s.meta.get("archived") or not same_dir(s.meta.get("work_dir"), work):
            # 과금은 시작할 때 고른 실행 meta의 billing(없으면 구독, 조각 69). claude()가 단계마다 다시 넣는다
            s = rs.store.create(name=f"흐름 · {self.meta['label']} · {self.meta['id'][:6]}", model=model,
                                permission_mode="auto", work_dir=work, tools=tools, flow=self.meta["id"],
                                billing=self.meta.get("billing", "sub"))
            if slot and not fresh:
                self.set(slots=slots | {slot: s.meta["id"]})
            elif not fresh:
                self.set(session=s.meta["id"])
        return s

    def forget(self, key: str) -> None:
        """열쇠의 단계 기록을 지운다: 답은 왔는데 결과물(파일)이 없어 실패로 끝낼 때, [이어 하기]가 그 단계를 다시 부르게"""
        self.set(steps={k: v for k, v in self.meta["steps"].items() if k != key})

    def claude(self, key: str, prompt: str, model: str, tools: str | None = "", work_dir: str | None = None,
               fresh: bool = False, rules: str | None = None, slot: str | None = None) -> str:
        """Claude 단계: 열쇠의 턴이 성공으로 끝나 있으면 그 답만, 아니면 흐름 세션에 턴 1번(턴 실행기를 그대로 지남).
        work_dir: 세션을 만들 작업 폴더(없으면 등록 폴더 첫째) · fresh: 호출마다 새 세션 · rules: 공통 규칙 대신 붙일
        흐름 지침 파일 이름(workflows/<흐름>/ 안, 조각 11) · slot: 실행 세션 대신 쓸 세션 칸 이름(_session)"""
        rs, cap = self.runs, FLOWS[self.meta["flow"]]["claude_max"]
        word = (prompt.replace("\ufeff", " ").split(maxsplit=1) or [""])[0]  # U+FEFF: 채팅 길(session_schema.Message)과 같은 정규화
        if word.startswith("/") and blocked_slash(word[1:]):
            raise StepFailed("막는 슬래시 명령으로 시작하는 프롬프트입니다", False)
        rec = self.meta["steps"].get(key)
        s = rs.store.sessions.get(rec["session"]) if rec else None
        state = turn_answer(s, rec["after"], prompt) if s else ("none", "")
        if state[0] == "text":
            return state[1]
        if state[0] == "none":
            if self.meta["claude_calls"] - self.meta.get("cap_from", 0) >= cap:  # 사람이 마지막으로 답한 뒤부터 센다(조각 68)
                raise StepFailed(f"Claude 호출 상한({cap})", False)
            self._login()  # 사람 턴은 session_router.message()가 본다
            s = self._session(model, tools, work_dir, fresh, slot)
            # 턴 설정은 단계마다 다시 넣는다: 세션 API로 바뀐 권한 모드 · 이어받기 · 과금도 흐름 값으로(흐름 세션은 보기만).
            # flow도: 앞 실행이 만든 세션을 이어 쓰면 지금 실행의 것으로(흐름 규칙 · 지침 · 작업 폴더 검사가 이 실행을 본다)
            err = rs.runner.update(s, {"model": model, "tools": tools, "permission_mode": "auto", "handoff": False,
                                       "billing": self.meta.get("billing", "sub"), "flow": self.meta["id"], "rules": rules})
            if err:
                raise StepFailed(err[1], True)
            s.load()
            self.set(steps=self.meta["steps"] | {key: {"session": s.meta["id"], "after": len(s.events)}})  # 띄우기 전에
            if self.stop_requested:  # 로그인 확인(최대 10초) · 세션 준비 사이에 온 취소: 턴을 띄우지 않는다
                raise Cancelled
            err = rs.runner.start(s, prompt)
            if err:
                raise StepFailed(err[1], True)
            self.set(claude_calls=self.meta["claude_calls"] + 1)
        stopped = False
        while s.meta.get("status") != "idle":  # 턴 끝 기록을 적은 뒤 idle이 된다
            if self.stop_requested and not stopped:
                stopped = True
                rs.runner.stop(s)
            time.sleep(POLL_S)
        if self.stop_requested:
            raise Cancelled
        state = turn_answer(s, self.meta["steps"][key]["after"], prompt)
        if state[0] == "text":
            return state[1]
        self._login()  # 턴이 실패하면 실행기가 로그인 보관을 비운다
        raise StepFailed(f"Claude 단계 실패: {state[1][:200] or '답 없음'}", True)

    def tool(self, key: str, name: str, config: dict) -> dict:
        """도구 단계: 열쇠의 작업이 도는 중이면 기다리고 결과와 함께 끝나 있으면 그 결과만, 아니면 작업 1개(작업 실행기).
        큐 관문 도구는 학습 큐가 다시 돌아 비킨 작업이면 다시 기다려 새 작업으로"""
        rs = self.runs
        gated = bool(jobs.tools(rs.jobs.cfg).get(name, {}).get("queue_gate"))
        while True:
            rec = self.meta["steps"].get(key)
            job = rs.jobs.jobs.get(rec["job"]) if rec else None
            if job is None or (job.meta["status"] not in jobs.ACTIVE and job_result(job) is None):
                if self.stop_requested:  # 감싸기 확인 뒤에 온 취소: 작업을 띄우지 않는다
                    raise Cancelled
                r = self._start(name, config, gated)
                if isinstance(r, tuple):
                    raise StepFailed(r[1], True)
                old, job = job, rs.jobs.jobs[r]
                try:
                    self.set(steps=self.meta["steps"] | {key: {"job": r}})
                except BaseException:  # 기록 없는 작업을 남기지 않는다(다시 돌면 새 작업)
                    rs.jobs.cancel(job)
                    raise
                if old is not None and FLOWS[self.meta["flow"]].get("own"):  # 갈아 끼운 앞 실패 작업은 어느 실행에도 안 걸려
                    rs.jobs.forget(old)  # 그림 지우기(최근 실행만)가 못 지운다: 합성 흐름은 여기서 지운다
            cancelled = False
            while job.meta["status"] in jobs.ACTIVE:
                if self.stop_requested and not cancelled:
                    cancelled = True
                    rs.jobs.cancel(job)
                time.sleep(POLL_S)
            if self.stop_requested:
                raise Cancelled
            got = job_result(job)
            if got is not None:
                return {"job": job.meta["id"], "result": got.get("result"), "files": got.get("files")}
            m = job.meta
            if not (gated and m.get("reason") == jobs.QUEUE_BACK):
                raise StepFailed(f"{key} 작업 {JOB_STATE.get(m['status'], m['status'])}: {m.get('reason') or '-'}", True)

    def _start(self, name: str, config: dict, gated: bool):
        """작업 시작. 큐 관문 도구는 409(학습 큐가 학습 중 · GPU 0이 바쁨)면 거절하지 않고 WAIT_S마다 다시 본다(큐가 있으면
        기다렸다가 건다). 기다리는 동안 meta wait = 이유이고 '도는 실행 1개'에 세지 않는다. 걸기 전에 앞선
        실행(다른 도는 실행 · 먼저 건 기다리는 실행)이 있으면 걸지 않는다(queue 흐름은 모든 도구): 기다리던 실행은 하나씩, 건 순서대로"""
        rs = self.runs
        try:
            while True:
                if gated or FLOWS[self.meta["flow"]].get("queue"):
                    with rs.lock:
                        others = [r for r in rs.runs.values() if r is not self and r.meta["status"] in ACTIVE
                                  and lane_of(r.meta["flow"]) == lane_of(self.meta["flow"])]  # 다른 줄은 기다리지 않음(조각 22-1)
                        ahead = (OTHER_RUN if any(not r.meta.get("wait") for r in others) else
                                 AHEAD if any(r.meta["created"] < self.meta["created"] for r in others) else None)
                        if not ahead and self.meta.get("wait"):  # 거는 사이 다른 실행이 이 실행을 기다리는 실행으로 보지 않게(조각 18)
                            self.set(wait=None)
                    if ahead:
                        self._nap(ahead)
                        continue
                r = rs.jobs.start(name, config)
                if not (gated and isinstance(r, tuple) and r[0] == 409):
                    return r
                self._nap(r[1].removesuffix(". 기다리지 않습니다"))
        finally:
            if self.meta.get("wait"):  # 걸었거나 취소 · 오류로 나갈 때
                self.set(wait=None)

    def _nap(self, why: str) -> None:
        if self.meta.get("wait") != why:  # 같은 이유면 meta를 다시 쓰지 않는다
            self.set(wait=why)
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            if self.stop_requested:
                raise Cancelled
            time.sleep(POLL_S)


class Runs:
    """흐름 실행기. 실행 잠금(lock)은 상태 검사 · 바꾸기 · 끝 상태 적기만 짧게 쥐고, 그 안에서 턴 · 작업 실행기를 부르지
    않는다. 잠금 순서는 실행 잠금 -> 실행 하나의 잠금"""

    def __init__(self, cfg: dict, var: Path, store, runner, job_runner: jobs.Jobs):
        self.cfg, self.store, self.runner, self.jobs = cfg, store, runner, job_runner
        self.root = Path(os.path.abspath(var / "runs"))
        self.db = Path(os.path.abspath(var / "checkpoints.sqlite"))  # 뜰 때 열지 않는다(깨져도 상황판은 뜸)
        self.lock = threading.Lock()
        self.runs: dict[str, Run] = {}
        self.broken: list[str] = []
        self.revert = None  # 공공문서가 넣는다(public_docs.Docs): (실행, 완성 버전) -> 작업 폴더를 그 버전으로(조각 71)
        self.synth_use = None  # 합성 탭이 넣는다(app): (실행 입력, 실행 id) -> 쓴 자세 '승인'(yolo_synth 기록 단계)
        self.synth_label = None  # 합성 탭이 넣는다(app): (작업 id, 장 이름, 상자) -> 그 장의 라벨 파일을 다시 씀(조각 103, 못 쓰면 OSError)
        runner.policy.flow_of = self.flow_of  # 흐름 세션의 차례에 그 흐름의 규칙 · 지침 · 프로젝트 폴더를 붙이는 데 쓴다
        self.root.mkdir(mode=0o700, exist_ok=True)
        for path in sorted(self.root.glob("*/meta.json")):  # meta.json이 없는 폴더(만들다 실패)는 무시
            rid = path.parent.name
            try:
                meta = loads(path.read_text(encoding="utf-8"))
                if not meta_ok(meta):
                    raise ValueError
            except (OSError, ValueError):
                self.broken.append(rid)
                continue
            self.runs[rid] = Run(path.parent, meta | {"id": rid}, self)

    def recover(self) -> None:
        """뜰 때(작업 정리 다음): 도는 중 -> 중단됨(이어 하기 됨) · 취소 중 -> 취소됨 · 승인 대기는 그대로. 자동 재실행 없음"""
        with self.lock:
            for run in list(self.runs.values()):
                if run.meta["status"] == "running":
                    self._end(run, "interrupted", "상황판이 다시 떠서 멈췄습니다", True)
        for run in [r for r in self.runs.values() if r.meta["status"] == "stopping"]:
            self._finish(run, ("cancelled", None, False, None))

    def flow_of(self, rid) -> str | None:
        """실행 id -> 흐름 이름(모르는 실행은 None)"""
        run = self.runs.get(rid)
        return run.meta["flow"] if run else None

    def _busy(self, lane: str) -> str | None:
        """그 줄(lane)에 도는 실행이 있으면 그 흐름 이름(학습 큐 · GPU 0 · 먼저 건 실행을 기다리는 실행은 세지 않는다). 다른 실행의
        단계가 끝나길 기다리는 실행(OTHER_RUN, 예: 기록만인 판정이 도는 1초)은 센다: 안 세면 그 낮잠(WAIT_S) 동안 새로 건 실행이 앞지른다"""
        return next(((FLOWS.get(r.meta["flow"]) or {}).get("label", r.meta["flow"]) for r in self.runs.values()
                     if r.meta["status"] in ACTIVE and (not r.meta.get("wait") or r.meta["wait"] == OTHER_RUN)
                     and lane_of(r.meta["flow"]) == lane), None)

    @staticmethod
    def _gives_up(run: Run, status: str, resumable: bool) -> bool:
        """완성한 것을 더 고치다 그만두는가(조각 71): 취소됨 대신 완성으로, 버전 · 작업 폴더도 완성 때로 돌아간다"""
        return bool(run.meta.get("finished")) and (status == "cancelled" or status == "failed" and not resumable)

    def _finish(self, run: Run, end: tuple) -> None:
        """끝 상태 적기. 완성으로 돌아갈 때는 먼저 실행 잠금 밖에서(파일 복사 · public_docs.LOCK) 작업 폴더를 되돌린다"""
        back = False
        while True:
            with self.lock:
                status, reason, resumable, ask = end
                if run.stop_requested and status != "done":  # 취소 깃발: 승인에 닿았거나 실패해도 취소됨, 끝까지 갔으면 끝
                    status, resumable, ask = "cancelled", False, None
                if back or not self.revert or not self._gives_up(run, status, resumable):
                    return self._end(run, status, reason, resumable, ask)
            back = True
            try:
                self.revert(run, run.meta["finished"])
            except Exception as e:  # 되돌리지 못해도 실행이 '도는 중'에 묶이지 않게
                with contextlib.suppress(Exception):
                    run.add("error", {"text": f"완성 때의 글로 되돌리지 못했습니다: {e!r}"})

    def _end(self, run: Run, status: str, reason: str | None, resumable: bool, ask=None) -> None:
        """끝 · 승인 대기 상태 적기(실행 잠금 안에서). 메모리를 먼저 바꾸고, 기록 · meta 쓰기가 실패해도 그대로 둔다"""
        more = {} if resumable else {"pending": None}
        if self._gives_up(run, status, resumable):
            status, more = "done", {"pending": None, "version": run.meta["finished"]}
        with run.lock:  # 실행 스레드의 meta 쓰기와 겹치지 않게
            run.meta.update(status=status, reason=reason, resumable=resumable, ask=ask, wait=None,
                            ended=None if status == "waiting" else now_iso(), **more)
        try:
            if status == "waiting":
                run.add("ask", {"ask": ask})
            run.add("run", {"state": status, "reason": reason})
            run.set()
        except Exception as e:  # 다음 meta 쓰기에 같이 적힌다
            with contextlib.suppress(Exception):
                run.add("error", {"text": f"실행 상태를 적지 못했습니다(메모리 상태는 바뀜): {e!r}"})

    # 목록 ------------------------------------------------------------------------
    def listing(self) -> dict:
        runs = sorted(list(self.runs.values()), key=lambda r: r.meta["created"], reverse=True)
        listed, done = [], 0
        for r in runs:  # 끝나지 않은 것 전부 + 최근 끝난 것 DONE_LIST개, 새것 먼저
            live = open_run(r.meta)  # 이어 갈 수 있는 실패 · 중단도(프로젝트 잠금을 쥔 실행을 골라 취소할 수 있게)
            if live or done < DONE_LIST:
                listed.append(r)
                done += not live
        keys = ("label", "group", "steps", "max_attempts", "claude_max", "fields")
        return {"flows": [{"name": n, **{k: f[k] for k in keys}, "own": f.get("own", False), "track": f.get("track")}
                          for n, f in FLOWS.items()],
                "runs": [summary(r) for r in listed], "engine": ENGINE, "broken": self.broken}

    def detail(self, run: Run, after: int) -> dict:
        evs = run.events or []
        s = self.store.sessions.get(run.meta["session"] or "")
        jids = {k: v["job"] for k, v in run.meta["steps"].items() if isinstance(v, dict) and isinstance(v.get("job"), str)}
        return {"run": summary(run) | {"ask": run.meta.get("ask"), "input": run.meta["input"], "jobs": jids,
                                       "session_name": s.meta.get("name") if s else None},
                "events": evs[after:after + EVENTS_PAGE], "more": len(evs) > after + EVENTS_PAGE}

    # 시작 · 승인/거부 · 이어 하기 · 취소 ------------------------------------------------
    def start(self, name: str, config: dict, own: bool = False, billing: str = "sub") -> str | tuple[int, str]:
        """실행을 받는다. 성공이면 id, 거절이면 (HTTP 코드, 문구). 차례는 docs/flows.md 4.12절.
        own = 합성 탭이 부름(등록표 own 흐름은 그때만). 올린 파일 · 배경 칸은 받은 이름으로 둔다(실행 입력에 서버 경로 없이,
        단계의 작업 시작이 다시 경로로 바꾼다)"""
        flow = FLOWS.get(name)
        if flow is None:
            return 400, "등록되지 않은 흐름입니다"
        if flow.get("own") and not own:
            return 400, "이 흐름은 합성 화면에서만 시작합니다"
        values = jobs.check_fields(flow, config, self.jobs.uploads)
        if isinstance(values, tuple):
            return values
        values |= {k: config[k] for k, f in flow["fields"].items() if f["type"] in ("upload", "bg") and values[k] is not None}
        if ENGINE != "ok":
            return 503, MISSING
        broken = (self.runner.policy.flows.get(name) or {}).get("broken")
        if broken:  # 흐름 규칙 파일(hooks.json) 고장: 그 흐름의 도구 호출이 모두 막히므로 시작하지 않는다
            return 503, f"흐름 규칙 파일 고장: {broken}"
        problem = self.runner.key_problem(billing) if billing != "sub" else None
        if problem:  # 키 파일 없음 · 권한 등: 단계 중간에 멈추기 전에
            return 503, problem
        with self.lock:
            lock = flow.get("lock")
            if lock and any(r.meta["flow"] == name and r.meta["input"].get(lock) == values[lock] and open_run(r.meta)
                            for r in self.runs.values()):
                return 409, LOCKED
            busy = None if flow.get("parallel") else self._busy(lane_of(name))
            if busy and not flow.get("queue"):
                return 409, BUSY.format(busy)
            rid = uuid.uuid4().hex
            run = Run(self.root / rid, new_meta(rid, name, values, billing), self)
            self.runs[rid] = run
        try:
            run.dir.mkdir(mode=0o700)
            run.set()
            run.add("run", {"state": "running", "reason": None})
            self._thread(run, "start", None)
        except Exception:  # 되돌린다: 도는 실행 자리가 새지 않게
            with self.lock:
                del self.runs[rid]
            shutil.rmtree(run.dir, ignore_errors=True)
            return 500, "실행 폴더 · 파일을 쓰지 못했습니다"
        return rid

    def resume(self, run: Run, action: str, feedback: str = "", decisions: dict | None = None,
               reasons: dict | None = None, version: int | None = None, reopen: bool = False,
               boxes: dict | None = None) -> tuple[int, str] | None:
        """승인 · 거부(승인 대기만) · 이어 하기(이어 갈 수 있는 실패 · 중단만). 검사와 바꾸기는 한 잠금 안에서.
        decisions = 장별 판정(조각 10 갤러리: 승인이고 이름 집합이 후보와 같아야 함. 조각 81 샘플 승인: 후보 가운데 미리 판정한 장만).
        reasons = 거부 사유(조각 42: 갤러리 · 샘플 승인은 거부한 장마다, 샘플 거부는 후보마다. 그 밖에는 받지 않음).
        boxes = 고친 사람 상자(조각 103: 갤러리 · 샘플 승인만, 후보의 것만. 꼴은 flow_schema.py, 그림 안인지는 flow_router.py가 검사).
        version = 고른 버전 · reopen = 끝난 실행의 수정 요청(조각 71: 등록표 reopen 흐름만, public_docs.Docs.answer가 검사하고 부름)"""
        with self.lock:
            m = run.meta
            if action == "continue":
                if not (m["status"] in ("failed", "interrupted") and m["resumable"]):
                    return 409, "이어 갈 수 있는 실패 · 중단 실행이 아닙니다"
            elif reopen:
                f, lock = FLOWS[m["flow"]], FLOWS[m["flow"]].get("lock")
                if not f.get("reopen") or m["status"] not in ("done", "cancelled"):
                    return 409, "승인 대기 중인 실행이 아닙니다"
                if lock and any(r is not run and r.meta["flow"] == m["flow"] and r.meta["input"].get(lock) == m["input"].get(lock)
                                and open_run(r.meta) for r in self.runs.values()):
                    return 409, LOCKED
            elif m["status"] != "waiting":
                return 409, "승인 대기 중인 실행이 아닙니다"
            ask = m.get("ask") if m["status"] == "waiting" else None
            extra = ask.get("actions") if isinstance(ask, dict) and isinstance(ask.get("actions"), list) else []
            if action not in ("approve", "reject", "continue") and action not in extra and not reopen:  # 승인 칸이 더 받는 답(조각 27 redesign)
                return 422, "이 단계는 그 답을 받지 않습니다"
            if action == "approve" and isinstance(ask, dict) and isinstance(ask.get("hold"), str):  # 승인 전에 할 일(조각 41 고친 초안)
                return 409, ask["hold"]
            kind = ask.get("kind") if isinstance(ask, dict) else None
            names = {c.get("name") for c in ask.get("candidates") or [] if isinstance(c, dict)} if kind else set()
            if kind == "gallery":
                if action != "approve" or decisions is None or set(decisions) != names:
                    return 422, "장마다 승인 · 거부를 보내세요"
                if set(reasons or {}) != {k for k, v in decisions.items() if v == "reject"}:
                    return 422, "거부한 장마다 사유를 보내세요"
            elif kind == "sample" and action == "approve" and decisions is not None:  # 샘플에서 미리 한 판정(조각 81): 일부 장만이어도 됨
                if not set(decisions) <= names:
                    return 422, "샘플 후보의 판정만 보내세요"
                if set(reasons or {}) != {k for k, v in decisions.items() if v == "reject"}:
                    return 422, "거부한 장마다 사유를 보내세요"
            elif decisions is not None:
                return 422, "이 단계는 장별 판정을 받지 않습니다"
            elif kind == "sample" and action == "reject":
                if set(reasons or {}) != names:  # 후보가 없으면(둘 다 자동 탈락) 사유 없이도
                    return 422, "그만두는 사유를 보내세요"
            elif reasons is not None:
                return 422, "이 단계는 사유를 받지 않습니다"
            if boxes is not None and not (kind in ("gallery", "sample") and action == "approve" and set(boxes) <= names):
                return 422, "후보 장의 상자만 보내세요"
            if ENGINE != "ok":
                return 503, MISSING
            busy = None if FLOWS[m["flow"]].get("parallel") else self._busy(lane_of(m["flow"]))
            if busy and not FLOWS[m["flow"]].get("queue"):  # queue 흐름은 받고, 작업은 Run._start가 기다려 건다
                return 409, BUSY.format(busy)
            answer = ({"action": action, "feedback": feedback} | ({"decisions": decisions} if decisions is not None else {})
                      | ({"reasons": reasons} if reasons is not None else {}) | ({"version": version} if version is not None else {})
                      | ({"boxes": boxes} if boxes else {}))
            old = dict(m)
            run.stop_requested = False
            try:
                run.set(status="running", reason=None, resumable=False, ask=None, ended=None, wait=None, cap_from=m["claude_calls"],
                        # finished = 완성 버전(그만두면 돌아갈 곳) · pending = 아직 그래프에 넣지 못한 요청(그 전에 끊기면 이어 하기가 다시 넣음)
                        **({"finished": m["status"] == "done" and (m.get("version") or version), "pending": answer} if reopen else {}))
            except Exception:
                m.update(old)
                return 500, "실행 상태를 쓰지 못했습니다"
        try:
            if action == "continue":
                run.add("run", {"state": "running", "reason": "이어 하기"})
            else:
                run.add("answer", answer)
            self._thread(run, "reopen" if reopen else action, answer)
        except Exception:
            with self.lock:
                self._end(run, "failed", "실행을 다시 띄우지 못했습니다(기록 · 스레드)", True)
            return 500, "실행을 다시 띄우지 못했습니다"
        return None

    def cancel(self, run: Run) -> tuple[int, str] | None:
        """승인 대기 · 이어 갈 수 있는 실패 · 중단(스레드가 없다: 등록표 lock을 풀 수 있게)은 바로 취소됨,
        도는 중은 깃발 + 취소 중(단계가 기다리는 작업 · 턴을 끄고 끝난 뒤 취소됨)"""
        with self.lock:
            st = run.meta["status"]
            if st == "waiting" or (st in ("failed", "interrupted") and run.meta["resumable"]):
                if not (self.revert and self._gives_up(run, "cancelled", False)):
                    self._end(run, "cancelled", None, False)
                    return None
            elif st != "running" or run.stop_requested:
                return 409, "도는 · 승인 대기 실행이 아니거나 이미 취소 중입니다"
            run.stop_requested = True
            with contextlib.suppress(Exception):  # set은 메모리를 먼저 바꾼다. 끝 상태는 실행 스레드가 적는다
                run.set(status="stopping")
                run.add("run", {"state": "stopping", "reason": None})
        if st != "running":  # 스레드가 없다: 완성 때로 되돌리고 여기서 끝낸다
            self._finish(run, ("cancelled", None, False, None))
        return None

    def forget(self, run: Run) -> bool:
        """끝난 실행(open_run 아님)을 목록 · 디스크 · 체크포인트에서 지운다(공공문서 프로젝트 지우기).
        끝나지 않은 · 이미 지운 실행이면 거짓. meta.json을 먼저 지워 폴더가 덜 지워져도 다시 뜰 때 목록에 돌아오지 않는다"""
        rid = run.meta["id"]
        with self.lock:
            if open_run(run.meta) or self.runs.get(rid) is not run:
                return False
            del self.runs[rid]
        with contextlib.suppress(OSError):
            (run.dir / "meta.json").unlink()
        shutil.rmtree(run.dir, ignore_errors=True)
        if SqliteSaver and self.db.is_file():
            with contextlib.suppress(Exception), contextlib.closing(sqlite3.connect(self.db, timeout=DB_TIMEOUT_S)) as conn:
                SqliteSaver(conn).delete_thread(rid)
        return True

    def state(self, run: Run) -> dict:
        """마지막 체크포인트의 상태 값(조각 85: 버전 보관이 없는 옛 실행을 보관할 때). 없으면 빈 것"""
        with contextlib.closing(sqlite3.connect(self.db, timeout=DB_TIMEOUT_S)) as conn:
            got = SqliteSaver(conn).get_tuple({"configurable": {"thread_id": run.meta["id"]}})
        return got.checkpoint["channel_values"] if got else {}

    # 실행 스레드 ----------------------------------------------------------------
    def _thread(self, run: Run, mode: str, answer: dict | None) -> None:
        threading.Thread(target=self._go, args=(run, mode, answer), name=f"run-{run.meta['id']}", daemon=True).start()

    def _go(self, run: Run, mode: str, answer: dict | None) -> None:
        end = ("failed", "상황판 오류", True, None)
        try:
            end = self._invoke(run, mode, answer)
        except Cancelled:
            end = ("cancelled", None, False, None)
        except StepFailed as e:
            end = ("failed", e.reason, e.resumable, None)
        except Exception as e:  # 실행 스레드가 죽어도 실행이 '도는 중'에 묶이지 않게
            if isinstance(e, FlowFileError):
                reason = f"흐름 파일 오류: {e}"
            elif isinstance(e, sqlite3.Error):
                reason = f"체크포인트 DB 오류: {e}"
            else:
                reason = f"단계 오류: {type(e).__name__}: {e}"
            end = ("failed", reason, True, None)
            with contextlib.suppress(Exception):
                run.add("error", {"text": reason})
        finally:
            self._finish(run, end)

    def _invoke(self, run: Run, mode: str, answer: dict | None) -> tuple:
        """그래프 1번 돌리기 -> (상태, 이유, 이어 하기, 승인 내용). 연결은 이번 실행에서만 연다"""
        name = run.meta["flow"]
        conn = sqlite3.connect(self.db, timeout=DB_TIMEOUT_S, check_same_thread=False)
        try:
            saver = SqliteSaver(conn)  # 자체 잠금 · 처음 쓸 때 표 만들기(WAL) · 쓰기마다 커밋(설치한 3.1.3 소스)
            try:  # graph.py는 실행마다 다시 읽는다: 불러오기 · 만들기가 실패한 뒤 고치면 이어 하기로 된다
                graph = load_graph(FLOWS[name]["graph"]).build(run).compile(checkpointer=saver)
            except Exception as e:
                raise FlowFileError(f"{type(e).__name__}: {e}") from e
            cfg = {"configurable": {"thread_id": run.meta["id"]}}
            have = saver.get_tuple(cfg) is not None
            asks = self._asks(graph, cfg) if have else []
            if mode == "continue" and run.meta.get("pending"):
                mode, answer = "reopen", run.meta["pending"]
            if mode == "reopen":  # 끝난 실행의 수정 요청(조각 71): 마지막 승인 마디의 답으로 넣고 거기서 잇는다
                if not have:
                    raise StepFailed("이 작업의 기록(체크포인트)이 없어 이어서 고칠 수 없습니다", False)
                graph.update_state(cfg, {"decision": "reopen", "answer": answer}, as_node="final_gate")
                run.set(pending=None)
                arg = None
            elif mode not in ("start", "continue"):  # 승인 칸의 답(approve · reject · 승인 칸이 더 받는 답)
                if not asks:  # 체크포인트를 지웠거나 흐름 파일이 바뀜
                    raise StepFailed("멈춘 자리가 없습니다", True)
                arg = Command(resume=answer)
            elif asks:  # 시작 · 이어 하기인데 승인이 걸려 있음: invoke 없이 승인 대기로
                return "waiting", None, False, asks[0]
            else:  # 체크포인트가 없으면 시작 입력, 있으면 마지막 체크포인트의 남은 일을 다시
                arg = None if have else {"input": run.meta["input"], "attempt": 1}
            graph.invoke(arg, cfg, durability="sync")
            snap = graph.get_state(cfg)
            if not snap.next:
                fail = snap.values.get("fail")
                return ("failed", fail, False, None) if fail else ("done", None, False, None)
            asks = self._asks(graph, cfg)
            if asks:
                return "waiting", None, False, asks[0]
            return "failed", f"멈춘 곳을 알 수 없습니다(다음 단계 {', '.join(snap.next)})", True, None
        finally:
            conn.close()

    @staticmethod
    def _asks(graph, cfg) -> list:
        """걸린 승인(interrupt)의 내용"""
        return [i.value for t in graph.get_state(cfg).tasks for i in t.interrupts]
