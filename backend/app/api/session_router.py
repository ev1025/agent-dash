"""세션 API · 진행 흐름(SSE): /api/sessions · /api/models/refresh · /api/limits"""
import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.dependencies.state import get_cfg, get_policy, get_runner, get_store
from app.schemas.session_schema import Change, Message, NewSession
from app.services import turn_service as turns
from app.services.policy_service import Policy
from app.services.turn_service import Runner, Store, blocked_slash, view

router = APIRouter()

PING_S = 15  # 이만큼 조용하면 이름 있는 ping(터널이 끊기지 않게 · 화면의 45초 감시)
POLL_S = 0.2
SUMMARY = ("id", "name", "engine", "model", "permission_mode", "effort", "work_dir", "status", "pid", "archived", "pinned",
           "handoff", "created", "updated", "billing")


def find(store: Store, sid: str):
    """주소의 세션 ID는 사전에서 찾기만 한다(경로를 만들지 않음)"""
    s = store.sessions.get(sid)
    if s is None:
        raise HTTPException(404, "없는 세션입니다")
    return s


def latest_slash(store: Store, engine: str = "claude") -> list:
    """목록이 빈 세션에 보일 슬래시 목록: 같은 에이전트 중 마지막 턴이 가장 최근인 세션의 것"""
    have = [s for s in list(store.sessions.values())
            if (s.meta.get("engine") or "claude") == engine and s.meta.get("slash")]
    if have:
        return list(max(have, key=lambda s: s.meta.get("updated") or "").meta["slash"])
    return list(turns.DEFAULT_AGY_SLASH) if engine == "agy" else list(turns.DEFAULT_CLAUDE_SLASH)


def summary(s, claude_fb: list, agy_fb: list) -> dict:
    m = s.meta  # 대화 ID는 내지 않는다(터미널에서 같은 대화를 동시에 이어 가지 않게)
    eng = m.get("engine") or "claude"
    conv = m.get("agy_session_id") if eng == "agy" else m.get("claude_session_id")
    fb = agy_fb if eng == "agy" else claude_fb
    return {k: m.get(k) for k in SUMMARY} | {"has_conversation": conv is not None,
                                             "slash": list(m.get("slash") or fb)}


@router.get("/api/sessions")
def sessions(cfg: dict = Depends(get_cfg), store: Store = Depends(get_store), policy: Policy = Depends(get_policy),
             runner: Runner = Depends(get_runner)):
    runner.models_kick()
    listed = sorted(list(store.sessions.values()), reverse=True,
                    key=lambda s: (s.meta.get("updated") or "", s.meta.get("created") or ""))
    claude_fb, agy_fb = latest_slash(store, "claude"), latest_slash(store, "agy")
    return {"login": runner.login_state(), "agy_login": runner.agy_login_state(),
            "work_dirs": cfg["work_dirs"], "broken": store.broken, "gate": policy.gate_view(),
            "keys": runner.key_view(), "key_labels": runner.key_labels(), "limits": runner.limits,
            "models": runner.catalog,
            "slash": {"claude": claude_fb, "agy": agy_fb},
            "sessions": [summary(s, claude_fb, agy_fb) for s in listed]}


@router.post("/api/models/refresh")
def refresh_models(runner: Runner = Depends(get_runner)):
    return {"models": runner.refresh_models(force=True)}


@router.get("/api/limits")
def limits(runner: Runner = Depends(get_runner)):  # 머리줄 한도: 화면이 보일 때 10초마다. 값은 바로, /usage는 뒤에서(turns.usage_kick)
    runner.usage_kick()
    return {"limits": runner.limits}


@router.post("/api/sessions", status_code=201)
def create(body: NewSession, cfg: dict = Depends(get_cfg), store: Store = Depends(get_store),
           runner: Runner = Depends(get_runner)):
    work_dir = body.work_dir or cfg["work_dirs"][0]
    if work_dir not in cfg["work_dirs"]:  # 적힌 글자 그대로만(풀어 보는 비교는 긴 글에서 느리다)
        raise HTTPException(400, "등록하지 않은 작업 폴더입니다")
    if body.model and body.model not in runner.all_valid_models():
        raise HTTPException(422, "알 수 없는 모델입니다")
    engine = body.engine or ("agy" if body.model in runner.valid_models("agy") else "claude")
    if engine == "agy" and not cfg["agy_enabled"]:
        raise HTTPException(400, turns.AGY_OFF)
    model = body.model or (cfg["agy_model"] if engine == "agy" else cfg["model"])
    valid_models = runner.valid_models(engine)
    if model not in valid_models:
        raise HTTPException(400, "에이전트와 모델 조합이 맞지 않습니다")
    valid_modes = turns.AGY_MODES if engine == "agy" else turns.CLAUDE_MODES
    pm = body.permission_mode or cfg["permission_mode"]
    if pm not in valid_modes:
        raise HTTPException(400, f"에이전트와 권한 모드 조합이 맞지 않습니다({', '.join(valid_modes)}만)")
    s = store.create(name=body.name, engine=engine, model=model,
                     permission_mode=pm,
                     effort=body.effort, work_dir=work_dir, pinned=body.pinned)
    return summary(s, latest_slash(store, "claude"), latest_slash(store, "agy"))


@router.post("/api/sessions/{sid}")
def change(sid: str, body: Change, store: Store = Depends(get_store), runner: Runner = Depends(get_runner)):
    s = find(store, sid)
    fields = body.model_dump(exclude_none=True)
    if "model" in fields and fields["model"] not in runner.all_valid_models():
        raise HTTPException(422, "알 수 없는 모델입니다")
    if not fields.pop("confirm_billing", False) and fields.get("billing", "sub") != "sub":
        raise HTTPException(400, "API 키 과금으로 바꾸려면 확인이 필요합니다(confirm_billing: true)")
    err = runner.update(s, fields)
    if err:
        raise HTTPException(*err)
    return summary(s, latest_slash(store, "claude"), latest_slash(store, "agy"))


@router.post("/api/sessions/{sid}/delete")
def delete_session(sid: str, store: Store = Depends(get_store), runner: Runner = Depends(get_runner)):
    s = find(store, sid)
    err = runner.delete(s)
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.post("/api/sessions/{sid}/messages", status_code=202)
def message(sid: str, body: Message, cfg: dict = Depends(get_cfg), store: Store = Depends(get_store),
            runner: Runner = Depends(get_runner)):
    s = find(store, sid)
    if s.meta.get("flow"):  # 흐름이 바꾼 도구 · 모델로 사람 턴이 돌지 않게, 다음 단계 시작과 엇갈리지 않게
        raise HTTPException(409, "흐름이 쓰는 세션입니다(보기만)")
    eng = s.meta.get("engine") or "claude"
    word = body.text.split(maxsplit=1)[0]
    if word.startswith("/") and blocked_slash(word[1:], engine=eng):
        raise HTTPException(400, "상황판에서 막은 슬래시 명령입니다(모델 · 설정 · 로그인을 바꾸거나 비용 · 예약이 드는 명령, "
                                 "mcp__). 모델 · 권한 모드는 세션 설정에서 바꿉니다")
    if eng == "agy" and not cfg["agy_enabled"]:  # 조각 48: 설치 · 로그인 확인(503)보다 먼저
        raise HTTPException(400, turns.AGY_OFF)
    if eng in turns.ENGINES:
        login = runner.agy_login_state() if eng == "agy" else runner.login_state()
        if not login["ok"]:
            raise HTTPException(503, login["reason"])
    err = runner.start(s, body.text)
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.post("/api/sessions/{sid}/stop", status_code=202)
def stop(sid: str, store: Store = Depends(get_store), runner: Runner = Depends(get_runner)):
    if not runner.stop(find(store, sid)):
        raise HTTPException(409, "멈출 턴이 없습니다")
    return {"ok": True}


@router.post("/api/sessions/{sid}/attachments", status_code=201)
async def attach_file(sid: str, request: Request, name: str = "", store: Store = Depends(get_store),
                      runner: Runner = Depends(get_runner)):
    s = find(store, sid)
    code, body = await runner.save_attachment(s, name, request.stream())
    if code != 201:
        raise HTTPException(code, body)
    return body


@router.get("/api/sessions/{sid}/events")
async def events(request: Request, sid: str, after: Annotated[int, Query(ge=0)] = 0,
                 turns: Annotated[int, Query(ge=0)] = 20, follow: int = 1, store: Store = Depends(get_store)):
    s = find(store, sid)
    await asyncio.to_thread(s.load)  # 큰 기록을 읽느라 다른 요청이 멈추지 않게
    last = request.headers.get("last-event-id", "")
    if last.isascii() and last.isdigit() and len(last) < 12:  # 같은 EventSource가 다시 붙을 때
        after = max(after, int(last))
    if after:
        start = after
    else:  # 새로 열기: 뒤에서 turns번째 사용자 글부터(턴 경계라 도구 호출과 결과가 갈리지 않음)
        users = [i for i, ev in enumerate(s.events) if ev.get("kind") == "user"]
        start = users[-turns] if turns and len(users) >= turns else 0

    async def stream():
        if start > len(s.events):  # 기록 끝보다 큰 번호(끝 줄이 사라짐 등): 처음부터 다시 그리라고
            yield "event: reset\ndata: {}\n\n"
            return
        pos, quiet = start, 0.0
        while True:
            new = s.events[pos:]
            sent = False
            for seq, ev in enumerate(new, pos + 1):  # 번호 = 목록 위치 + 1(깨진 줄도 자리를 차지함)
                v = view(ev)
                if v:  # 빈 줄은 번호만 건너뛴다. ASCII: 짝 없는 서로게이트에도 안 끊긴다
                    yield f"id: {seq}\ndata: {json.dumps({'seq': seq, 't': ev.get('t'), 'v': v})}\n\n"
                    sent = True
            pos += len(new)
            if sent:
                quiet = 0.0
            if quiet >= PING_S:  # 이름 있는 이벤트(id 없음): 화면이 받아 연결이 살아 있음을 안다
                yield "event: ping\ndata: {}\n\n"
                quiet = 0.0
            if not follow:
                return
            await asyncio.sleep(POLL_S)
            quiet += POLL_S

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/api/sessions/{sid}/events/{seq}")
async def event_line(sid: str, seq: int, store: Store = Depends(get_store)):
    s = find(store, sid)
    await asyncio.to_thread(s.load)
    if not 1 <= seq <= len(s.events):
        raise HTTPException(404, "없는 줄입니다")
    return {"seq": seq, "v": view(s.events[seq - 1], full=True)}
