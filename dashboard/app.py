"""상황판 웹: 화면 · 토큰 입장 · 요청 검사 · 세션 API · 진행 흐름

실행(GPU 서버): uvicorn app:create_app --factory --uds var/run/dash.sock
"""
import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, Field, StrictBool, StringConstraints
from starlette.background import BackgroundTask
from starlette.datastructures import MutableHeaders

import datasets
import flows
import jobs
import public_docs
import synth
import turns
import video
from policy import DB_ERRORS, Policy
from turns import DASH, Runner, Store, blocked_slash, fin, view

STATIC = DASH / "static"
COOKIE = "agent_dash"
COOKIE_AGE = 400 * 86400  # 크롬이 받는 가장 긴 쿠키. 첫 화면을 열 때마다 새로 줘 쓰는 동안은 만료되지 않는다
# 틀린 토큰은 잠그지 않고 응답만 늦춘다(다른 프로그램이 일부러 틀려 나를 막지 못하게. 토큰 32바이트라 맞히기는 사실상 불가능)
ENTER_DELAY = 1.0
PUBLIC = {"/enter", "/static/enter.js", "/static/main.css"}
MOVED = {"127.0.0.1:1025": "agentdash.localhost:1025"}  # 옛 PC 주소 -> 새 이름(GET만 넘기고 옛 쿠키를 지운다)
SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
                               "require-trusted-types-for 'script'",  # innerHTML 같은 싱크에 글자를 넣으면 브라우저가 막는다
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}
PDF_CSP = SECURITY_HEADERS["content-security-policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
DEFAULTS = {
    "claude_cmd": [str(Path.home() / ".local" / "bin" / "claude")],
    "agy_cmd": [str(Path.home() / ".local" / "bin" / "agy")],
    "work_dirs": [str(DASH.parent / "work")],
    # 폰 터널 8000 · PC 자동 터널 1025(deploy/tunnel.py)는 상황판 전용 이름(127.0.0.1 쿠키는 포트를 가리지 않아
    # PC의 다른 터널에도 실려 감, 크롬은 *.localhost를 루프백으로 푼다). localhost는 ::1로 풀려 다른 프로그램이 받을 수 있다
    "allowed_hosts": ["127.0.0.1:8000", "agentdash.localhost:1025"],
    "model": "sonnet",  # 새 세션의 기본값
    "agy_model": "gemini-4-carbon-high",
    "agy_enabled": False,  # 조각 48: GPU 서버 실측 전이라 Antigravity 세션 만들기 · 바꾸기 · 보내기를 막는다. 실측 날 true
    "permission_mode": "auto",
    "expect_key_sources": ["none"],  # 구독(claude.ai) 로그인의 apiKeySource
    "api_key_sources": ["apiKeyHelper"],  # API 키 세션(턴 설정의 apiKeyHelper)의 apiKeySource. 문서 값, 미실측
    "key_daily_usd": None,  # API 키마다 한국 시간 하루 비용 상한($). null이면 상한 없음, 0이면 키 세션 턴을 모두 거절
    "key_labels": {},  # API 키 표시 이름(예: {"key1": "...", "key2": "..."}). 비어 있으면 기본 이름 사용
    "background_after_s": 5,
    "stop_grace_s": 10,
    "auth_cache_s": 60,
    # 공공문서 흐름에 올려도 되는(= Claude에 넣어도 되는) 자료 등급. 기본은 공개만, 소속 조직의 보안 규정을 확인한 뒤
    # ["public", "internal"]로 넓힌다(docs/docs_flow.md 13절). 대외비는 어느 설정에서도 받지 않는다
    "docs_grades": ["public"],
}
PING_S = 15  # 이만큼 조용하면 이름 있는 ping(터널이 끊기지 않게 · 화면의 45초 감시)
POLL_S = 0.2
SUMMARY = ("id", "name", "engine", "model", "permission_mode", "effort", "work_dir", "status", "pid", "archived", "pinned",
           "handoff", "created", "updated", "billing")


class AsciiJSON(JSONResponse):
    """API 응답을 ASCII JSON으로: 기록 · 슬래시 이름에 짝 없는 서로게이트가 섞여도 500이 되지 않게"""

    def render(self, content) -> bytes:
        return json.dumps(content).encode()


class Gate:
    """접속 토큰(var/token)과 서명 쿠키. 쿠키 서명 키가 토큰에서 나오므로 토큰을 바꾸면 이전 쿠키는 모두 무효"""

    def __init__(self, var: Path):
        path = var / "token"
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32))
        token = path.read_text(encoding="utf-8").strip().encode()
        if not token:
            raise RuntimeError(f"{path}가 비어 있습니다")
        self._token = token
        self._key = hashlib.sha256(b"agent-dash cookie\0" + token).digest()

    def sign(self, exp: int) -> str:
        return f"{exp}.{hmac.new(self._key, str(exp).encode(), hashlib.sha256).hexdigest()}"

    def valid(self, cookie: str | None) -> bool:
        exp = (cookie or "").partition(".")[0]
        if not (exp.isascii() and exp.isdigit() and len(exp) < 12) or int(exp) <= time.time():
            return False
        return hmac.compare_digest(cookie.encode(), self.sign(int(exp)).encode())

    def try_enter(self, token: str) -> bool:
        """맞는 토큰인지(잠그지 않는다: 늦추기는 /enter가 ENTER_DELAY만큼)"""
        return hmac.compare_digest(token.encode("utf-8", "surrogatepass"), self._token)  # 어떤 글자가 와도 예외 없이


class Guard:
    """모든 요청: Host 확인 -> POST는 Origin · 본문 크기 확인 -> 입장 쿠키 확인. 모든 응답에 보안 · 캐시 머리말"""

    def __init__(self, app, gate: Gate, hosts: list[str]):
        self.app, self.gate = app, gate
        self.hosts = set(hosts)
        self.origins = {f"http://{h}" for h in hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":  # 쓰는 곳이 없다. Host · Origin · 쿠키 검사를 비켜 가지 않게 닫는다
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":  # lifespan
            return await self.app(scope, receive, send)
        path = scope["path"]
        # 대화가 폰 브라우저 캐시에 남지 않게 · 배포 뒤 옛 main.js가 없는 경로를 부르지 않게(안 바뀌었으면 304)
        api = path.startswith("/api/")
        cache = "no-store" if api else "no-cache"

        async def send_secured(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in SECURITY_HEADERS.items():
                    headers[k] = v
                if headers.get("content-type") == "application/pdf":  # 작업 칸 PDF 보기(조각 39): 우리 화면의 틀에만, 남의 사이트는 그대로 막힘
                    headers["content-security-policy"] = PDF_CSP
                headers["cache-control"] = cache
            await send(message)

        req = Request(scope)
        writes = scope["method"] not in ("GET", "HEAD")
        length = req.headers.get("content-length", "0")
        # 메시지 10만 자(JSON 이스케이프 포함)가 들어가는 크기. 올리기는 이 경로만 UPLOAD_MAX(처리기도 바이트를 셈)
        # 올리기 경로: 조각 5 /api/uploads · 조각 34 /api/backgrounds · 조각 11 /api/docs/<프로젝트>/inputs · 대화 첨부 /api/sessions/<id>/attachments
        upload = (path in ("/api/uploads", "/api/backgrounds")
                  or (path.startswith("/api/docs/") and path.endswith("/inputs") and path.count("/") == 4)
                  or (path.startswith("/api/sessions/") and path.endswith("/attachments") and path.count("/") == 4))
        limit = 4096 if path == "/enter" else jobs.UPLOAD_MAX if upload else 1 << 20
        host = req.headers.get("host")
        if host not in self.hosts and not writes and MOVED.get(host) in self.hosts:
            resp = RedirectResponse(str(req.url.replace(netloc=MOVED[host])), 308)
            resp.delete_cookie(COOKIE, httponly=True, samesite="strict")
        elif host not in self.hosts:
            resp = PlainTextResponse("bad host", 400)
        elif writes and req.headers.get("origin") not in self.origins:
            resp = PlainTextResponse("bad origin", 403)
        elif writes and (not (length.isascii() and length.isdigit()) or int(length) > limit
                         or "transfer-encoding" in req.headers):  # 길이를 밝히지 않는 본문은 받지 않는다
            resp = JSONResponse({"detail": "요청 본문이 너무 큽니다"}, 413)
        elif path not in PUBLIC and not self.gate.valid(req.cookies.get(COOKIE)):
            resp = JSONResponse({"detail": "입장 필요"}, 401) if api else RedirectResponse("/enter", 303)
        else:
            return await self.app(scope, receive, send_secured)
        await resp(scope, receive, send_secured)


Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Engine = Literal["claude", "agy"]
Model = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]  # 동적 갱신 모델 포함; Runner.valid_models로 검사
Mode = Literal["auto", "plan", "acceptEdits", "accept-edits"]
Effort = Literal["", "low", "medium", "high", "xhigh", "max"]
Billing = Literal["sub", "key1", "key2"]


class Enter(BaseModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)]


class Message(BaseModel):
    # 파이썬 strip으로 먼저 자른다: 아래 split과 같은 빈칸 기준(\x1c ~ \x1f는 pydantic이 남겨 빈 목록 -> 500).
    # U+FEFF는 빈칸으로 바꾼 뒤 자른다: JS trim은 떼고 파이썬 strip은 남겨 막는 슬래시 검사를 비켜 갈 수 있다
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000),
                    BeforeValidator(lambda v: v.replace("\ufeff", " ").strip() if isinstance(v, str) else v)]


class NewSession(BaseModel):
    name: Name = ""
    engine: Engine | None = None
    model: Model | None = None
    permission_mode: Mode | None = None
    effort: Effort = ""
    work_dir: str | None = None
    pinned: StrictBool = False


class NewJob(BaseModel):
    tool: Annotated[str, StringConstraints(max_length=64)]  # 빈 이름은 등록표에 없어 400
    config: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)


class VideoJob(BaseModel):
    config: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)


class Change(BaseModel):
    name: Name | None = None
    engine: Engine | None = None
    model: Model | None = None
    permission_mode: Mode | None = None
    effort: Effort | None = None
    archived: bool | None = None
    pinned: StrictBool | None = None
    handoff: bool | None = None
    billing: Billing | None = None
    confirm_billing: StrictBool | None = None  # API 키로 바꿀 때 true(화면의 확인 창). meta에는 적지 않는다


class RuleChange(BaseModel):
    on: StrictBool  # "false" · 0이 참 · 거짓으로 바뀌어 규칙이 엉뚱하게 꺼지지 않게


class NewRun(BaseModel):
    flow: Annotated[str, StringConstraints(max_length=64)]  # 빈 이름은 등록표에 없어 400
    input: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)
    billing: Billing = "sub"  # 이 실행의 Claude 과금(조각 69). API 키면 confirm_billing true(화면의 확인 창)
    confirm_billing: StrictBool = False


class Preview(BaseModel):  # 모양 · 범위는 synth.Synth가 본다(400, 받은 값을 되돌리지 않음)
    seq: Any = None  # {tab: 탭 id 16자, n: 탭 안 번호}
    values: Any = None
    prompt: Any = ""
    peek: Any = False  # 조건 화면 눌러 보기(초안을 바꾸지 않음, 조각 18). 끌기는 보지 않는다


class Drag(Preview):  # 미리보기 칸 + 끌 점(모양 · 범위는 synth.Synth가 본다)
    preview: Any = None  # 끌 점을 잡은 미리보기 id
    point: Any = None  # 그 미리보기 result.drag의 점 이름
    xy: Any = None  # 놓은 자리(그 미리보기 그림 px)


class Edit(BaseModel):
    text: Any = None
    values: Any = None


class Look(BaseModel):  # 칸은 synth.Synth.look -> 작업 실행기가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None


class Advise(BaseModel):  # 모양 · 범위는 synth.Synth.advise가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None  # 조건 카드의 지금 값: 자세 + 고르는 칸
    prompt: Any = ""


class Save(BaseModel):  # 모양 · 범위는 synth.Synth.save가 본다(400, 받은 값을 되돌리지 않음)
    id: Any = None  # 작업 id 32자
    values: Any = None  # null = 그 줄을 지움
    list: Any = None  # 넣을 자세 목록(null = 목록 밖, 조각 31)
    name: Any = None  # 자세 이름 · 분류(null = 그대로, "" = 지움, 조각 33)
    group: Any = None


class ListName(BaseModel):  # 모양은 synth.Synth.add_list가 본다
    name: Any = None


class ListOrder(BaseModel):  # 모양은 synth.Synth.order_lists가 본다
    names: Any = None


class Reasons(BaseModel):  # 모양은 synth.Synth.set_reasons가 본다
    reasons: Any = None


class ListEdit(BaseModel):  # 모양은 synth.Synth.edit_list가 본다
    name: Any = None
    to: Any = ""  # 새 이름, null = 지움(빠지면 400)


class Mark(BaseModel):  # 모양은 synth.Synth.mark가 본다
    id: Any = None
    star: Any = ""  # true · false = 즐겨찾기, null = 지움


class Move(BaseModel):  # 모양은 synth.Synth.move가 본다
    ids: Any = None
    to: Any = None


class Pins(BaseModel):  # 모양 · 범위는 synth.Synth.pin이 본다
    ids: Any = None


class Batch(BaseModel):  # 모양 · 범위는 synth.Synth.batch가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None
    preview: Any = None  # 카드가 보인 합성 미리보기 id
    prompt: Any = None  # 생성 프롬프트(생성이 켜졌을 때만 봄). 장 수는 서버가 경우 수로(옛 화면의 count는 버림)
    samples: Any = None  # 샘플 몸 방향(조각 62, 생성이 켜졌을 때만 봄)


class NewDataset(BaseModel):  # 모양 · 범위는 datasets.Datasets.build가 본다(400, 받은 값을 되돌리지 않음)
    name: Any = None
    runs: Any = None  # 고른 yolo_synth 실행 id 목록


class DocDraft(BaseModel):  # 공공문서 작성 중: 작성창 값 그대로(화면이 다시 검사), 시작 검사는 실행 때
    request: Annotated[str, StringConstraints(max_length=4000)] = ""
    format: Literal["ppt", "doc"] = "doc"
    purpose: Literal["일반", "국책과제", "브리핑", "제안서"] = "일반"  # 조각 91
    template: Annotated[str, StringConstraints(max_length=255)] = ""  # 고른 보관함 서식(조각 91)
    grade: Literal["", "public", "internal", "secret"] = ""
    pages: Annotated[str, StringConstraints(pattern=r"^[0-9]{0,3}$")] = ""
    logo: bool | None = None  # 로고 · 팀 · 작성자(조각 70). null = 고른 적 없음(그 전에 남긴 것)
    team: Annotated[str, StringConstraints(max_length=40)] = ""
    author: Annotated[str, StringConstraints(max_length=40)] = ""


class DraftBody(BaseModel):
    draft: DocDraft | None  # null = 지움


class DocTemplate(BaseModel):  # 보관함 서식 이름(조각 91)
    name: Annotated[str, StringConstraints(max_length=255)]


class DocEdit(BaseModel):  # 목차 · 초안 직접 고치기(조각 41): 글 + 화면이 받은 파일의 sha(보기 응답 x-sha)
    text: Annotated[str, StringConstraints(max_length=public_docs.EDIT_MAX)]
    sha: Annotated[str, StringConstraints(max_length=64)]


class SlideEdit(BaseModel):  # 디자인 칸에서 고친 글상자 하나(조각 85): 장 · 자리 · 화면이 받은 글 · 고친 글(줄 = 문단)
    s: Annotated[int, Field(ge=1, le=500)]
    k: Annotated[str, StringConstraints(pattern=r"^\d{1,5}(/\d{1,3},\d{1,3})?$")]
    old: Annotated[str, StringConstraints(max_length=5000)]
    new: Annotated[str, StringConstraints(max_length=5000)]


class SlideEdits(BaseModel):
    version: Annotated[int, Field(ge=1)]
    edits: Annotated[list[SlideEdit], Field(min_length=1, max_length=200)]


class Resume(BaseModel):
    # redesign(조각 27) · rebuild(조각 41): 승인 칸이 받을 때만(ask.actions)
    action: Literal["approve", "reject", "continue", "redesign", "rebuild"]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    decisions: Annotated[dict[Annotated[str, StringConstraints(max_length=200)], Literal["approve", "reject"]],
                         Field(max_length=jobs.COUNT_MAX)] | None = None  # 갤러리 장별 판정(조각 10, 한 실행 장 수까지)
    reasons: Annotated[dict[Annotated[str, StringConstraints(max_length=200)],
                            Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]],
                       Field(max_length=jobs.COUNT_MAX)] | None = None  # 거부 사유(조각 42: 장마다 한 줄, 빈 사유 없음)
    boxes: Annotated[dict[Annotated[str, StringConstraints(max_length=200)], Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=4, max_length=4)]],
                     Field(max_length=jobs.COUNT_MAX)] | None = None  # 고친 사람 상자 [x0, y0, x1, y1](조각 103, 그림 px)
    version: Annotated[int, Field(ge=1)] | None = None  # 고른 버전(조각 71, 공공문서만)


def create_app(var: Path | None = None) -> FastAPI:
    # 절대 경로로: claude는 작업 폴더에서 돌아 상대 경로로 적은 턴 설정 파일(훅 · 고정 거부)을 찾지 못한다
    var = Path(os.path.abspath(var or os.environ.get("AGENT_DASH_VAR") or DASH / "var"))
    var.mkdir(mode=0o700, parents=True, exist_ok=True)
    (var / "run").mkdir(mode=0o700, exist_ok=True)  # 유닉스 소켓 자리(uvicorn은 소켓을 0o666으로 만든다)
    if os.name != "nt":
        os.chmod(var, 0o700)
    cfg_path = var / "config.json"
    cfg = DEFAULTS | jobs.DEFAULTS | (
        json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {})
    if cfg["model"] not in ("sonnet", "opus") or cfg["permission_mode"] not in ("auto", "plan"):
        raise RuntimeError("config.json: model은 sonnet · opus, permission_mode는 auto · plan만 받는다")
    if cfg["agy_model"] not in turns.AGY_MODELS:
        raise RuntimeError("config.json: agy_model은 허용된 Antigravity 모델만 받는다")
    if type(cfg["agy_enabled"]) is not bool:
        raise RuntimeError("config.json: agy_enabled는 true · false")

    def str_list(v) -> bool:  # 문자열 하나를 적으면 글자마다 항목이 되어 작업 폴더가 '/'가 된다
        return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)

    if not (all(str_list(cfg[k]) for k in ("claude_cmd", "agy_cmd", "work_dirs", "allowed_hosts",
                                           "expect_key_sources", "api_key_sources"))
            and all(os.path.isabs(d) for d in cfg["work_dirs"])
            and all(type(cfg[k]) in (int, float) and cfg[k] >= 0
                    for k in ("background_after_s", "stop_grace_s", "auth_cache_s"))
            and (cfg["key_daily_usd"] is None or fin(cfg["key_daily_usd"]))):
        raise RuntimeError("config.json: 목록 칸은 비지 않은 문자열 목록, work_dirs는 절대 경로, 시간 칸은 0 이상의 숫자, "
                           "key_daily_usd는 null 또는 0 이상의 유한한 수")
    jobs.check_config(cfg)
    grades = cfg["docs_grades"]
    if not (isinstance(grades, list) and grades and len(set(map(str, grades))) == len(grades)
            and all(g in public_docs.GRADES for g in grades)):
        raise RuntimeError("config.json: docs_grades는 public · internal 중에서 겹치지 않게 고른 비지 않은 목록(대외비는 받지 않는다)")
    # 공공문서 자리(config로 받지 않는다): 작업 폴더 뿌리(Claude가 닿는 곳) · 보관 폴더(var 아래, 서버만) · 로고 폴더(조각 70)
    cfg |= {"docs_root": str(turns.PROJECTS / public_docs.FLOW), "docs_store": str(Path(os.path.abspath(var / "docs"))),
            "docs_logo": str(Path(os.path.abspath(var / "logo")))}
    gate, store = Gate(var), Store(var)
    policy = Policy(var, cfg["work_dirs"])  # 기록 DB를 열지 못하면 뜨지 않는다
    runner = Runner(cfg, store, policy)
    for s in list(store.sessions.values()):
        runner.recover(s)
    runner.recover_ask()  # 세션 없는 1회 호출(조각 7)이 남긴 claude
    job_runner = jobs.Jobs(cfg, var)
    job_runner.recover()
    runs = flows.Runs(cfg, var, store, runner, job_runner)
    synth_tab = synth.Synth(cfg, var, job_runner, runner)
    synth_tab.runs, runs.synth_use = runs, synth_tab.approved  # [만들기]는 흐름으로, 승인은 쓴 자세로
    runs.synth_label = synth_tab.relabel  # 고친 상자는 라벨 파일로(조각 103)
    docs = public_docs.Docs(cfg, runs)
    runs.recover()  # 작업 정리 다음(흐름의 턴 · 작업은 위 정리가 이미 중단됨으로 바꿨다), docs 다음(완성본으로 되돌리기, 조각 71)
    video_tab = video.Video(cfg, job_runner, runs)
    dsets = datasets.Datasets(var, synth_tab)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        policy.open()  # 훅 소켓: 열지 못하면 뜨지 않는다(모든 도구 호출이 막힘)
        try:
            yield
        finally:
            synth_tab.close()  # 띄워 둔 3D 엔진
            policy.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, default_response_class=AsciiJSON, lifespan=lifespan)
    app.state.gate, app.state.runner, app.state.store = gate, runner, store
    app.state.policy, app.state.jobs, app.state.flows = policy, job_runner, runs
    app.state.synth, app.state.docs = synth_tab, docs
    app.add_middleware(Guard, gate=gate, hosts=cfg["allowed_hosts"])
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # 보낸 값은 되돌려 주지 않고 ASCII JSON으로 낸다(기본 처리는 짝 없는 서로게이트를 되돌려 쓰다 500)
        detail = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
        return Response(json.dumps({"detail": detail}), 422, media_type="application/json")

    def find(sid: str):
        """주소의 세션 ID는 사전에서 찾기만 한다(경로를 만들지 않음)"""
        s = store.sessions.get(sid)
        if s is None:
            raise HTTPException(404, "없는 세션입니다")
        return s

    def latest_slash(engine: str = "claude") -> list:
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

    def with_cookie(resp):
        resp.set_cookie(COOKIE, gate.sign(int(time.time()) + COOKIE_AGE), max_age=COOKIE_AGE,
                        httponly=True, samesite="strict")
        return resp

    @app.get("/")
    def index():  # Guard가 쿠키를 확인한 뒤에만 온다
        return with_cookie(FileResponse(STATIC / "index.html"))

    @app.get("/enter")
    def enter_page():
        return FileResponse(STATIC / "enter.html")

    @app.post("/enter")
    async def enter(body: Enter):
        if not gate.try_enter(body.token):
            await asyncio.sleep(ENTER_DELAY)  # 스레드를 잡지 않고 늦춘다
            raise HTTPException(401, "토큰이 틀립니다")
        return with_cookie(JSONResponse({"ok": True}))

    @app.get("/api/sessions")
    def sessions():
        runner.models_kick()
        listed = sorted(list(store.sessions.values()), reverse=True,
                        key=lambda s: (s.meta.get("updated") or "", s.meta.get("created") or ""))
        claude_fb, agy_fb = latest_slash("claude"), latest_slash("agy")
        return {"login": runner.login_state(), "agy_login": runner.agy_login_state(),
                "work_dirs": cfg["work_dirs"], "broken": store.broken, "gate": policy.gate_view(),
                "keys": runner.key_view(), "key_labels": runner.key_labels(), "limits": runner.limits,
                "models": runner.catalog,
                "slash": {"claude": claude_fb, "agy": agy_fb},
                "sessions": [summary(s, claude_fb, agy_fb) for s in listed]}

    @app.post("/api/models/refresh")
    def refresh_models():
        return {"models": runner.refresh_models(force=True)}

    @app.get("/api/limits")
    def limits():  # 머리줄 한도: 화면이 보일 때 10초마다. 값은 바로, /usage는 뒤에서(turns.usage_kick)
        runner.usage_kick()
        return {"limits": runner.limits}

    @app.post("/api/sessions", status_code=201)
    def create(body: NewSession):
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
        return summary(s, latest_slash("claude"), latest_slash("agy"))

    @app.post("/api/sessions/{sid}")
    def change(sid: str, body: Change):
        s = find(sid)
        fields = body.model_dump(exclude_none=True)
        if "model" in fields and fields["model"] not in runner.all_valid_models():
            raise HTTPException(422, "알 수 없는 모델입니다")
        if not fields.pop("confirm_billing", False) and fields.get("billing", "sub") != "sub":
            raise HTTPException(400, "API 키 과금으로 바꾸려면 확인이 필요합니다(confirm_billing: true)")
        err = runner.update(s, fields)
        if err:
            raise HTTPException(*err)
        return summary(s, latest_slash("claude"), latest_slash("agy"))

    @app.post("/api/sessions/{sid}/delete")
    def delete_session(sid: str):
        s = find(sid)
        err = runner.delete(s)
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/messages", status_code=202)
    def message(sid: str, body: Message):
        s = find(sid)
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

    @app.post("/api/sessions/{sid}/stop", status_code=202)
    def stop(sid: str):
        if not runner.stop(find(sid)):
            raise HTTPException(409, "멈출 턴이 없습니다")
        return {"ok": True}

    @app.post("/api/sessions/{sid}/attachments", status_code=201)
    async def attach_file(sid: str, request: Request, name: str = ""):
        s = find(sid)
        code, body = await runner.save_attachment(s, name, request.stream())
        if code != 201:
            raise HTTPException(code, body)
        return body

    @app.get("/api/sessions/{sid}/events")
    async def events(request: Request, sid: str, after: Annotated[int, Query(ge=0)] = 0,
                     turns: Annotated[int, Query(ge=0)] = 20, follow: int = 1):
        s = find(sid)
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

    @app.get("/api/sessions/{sid}/events/{seq}")
    async def event_line(sid: str, seq: int):
        s = find(sid)
        await asyncio.to_thread(s.load)
        if not 1 <= seq <= len(s.events):
            raise HTTPException(404, "없는 줄입니다")
        return {"seq": seq, "v": view(s.events[seq - 1], full=True)}

    @app.get("/api/rules")
    def rules():
        return {"rules": policy.rules_view(), "fixed": policy.fixed(), "flows": policy.flows_view()}

    @app.post("/api/rules/{rid}")
    def set_rule(rid: str, body: RuleChange):
        if rid not in policy.state:  # 사전에서 찾기만 한다
            raise HTTPException(404, "없는 규칙입니다")
        try:
            policy.set_rule(rid, body.on)
        except DB_ERRORS:
            raise HTTPException(503, "규칙 변경을 기록하지 못했습니다(상태 그대로)") from None
        return {"id": rid, "on": body.on}

    @app.get("/api/hook-events")
    def hook_events(after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,  # SQLite 정수 밖이면 바인딩이 OverflowError(500)
                    session: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
                    decision: Literal["allow", "deny", "missing", "problem"] | None = None,  # problem = 막힘 + 빠짐(조각 24) + 뒤에서 막힘(조각 48)
                    limit: Annotated[int, Query(ge=1, le=500)] = 200):
        try:
            return {"events": policy.events(after, session, decision, limit)}
        except DB_ERRORS:
            raise HTTPException(503, "기록을 읽지 못했습니다") from None

    # 작업(조각 5): 처리는 jobs.py, 여기는 HTTP로 바꾸기만 ----------------------------
    def find_job(jid: str):
        job = job_runner.jobs.get(jid)  # 사전에서 찾기만 한다(경로를 만들지 않음)
        if job is None:
            raise HTTPException(404, "없는 작업입니다")
        return job

    @app.get("/api/jobs")
    def list_jobs():
        return job_runner.listing()

    @app.post("/api/jobs", status_code=202)
    def start_job(body: NewJob):
        if jobs.tools(job_runner.cfg).get(body.tool, {}).get("own"):  # 확인 카드를 거치지 않는 시작을 막는다(조각 8)
            raise HTTPException(400, "이 도구는 합성 화면에서만 시작합니다")
        r = job_runner.start(body.tool, body.config)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return {"id": r}

    @app.get("/api/jobs/{jid}")
    async def job_detail(jid: str, after: Annotated[int, Query(ge=0)] = 0):
        job = find_job(jid)
        await asyncio.to_thread(job.load)  # 오래된 작업의 기록을 처음 읽을 때 다른 요청이 멈추지 않게
        return job_runner.detail(job, after)

    @app.post("/api/jobs/{jid}/cancel", status_code=202)
    def cancel_job(jid: str):
        err = job_runner.cancel(find_job(jid))
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.get("/api/jobs/{jid}/files/{path:path}")
    def job_file(jid: str, path: str):
        job = find_job(jid)
        r = job_runner.file(job, path)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        with contextlib.suppress(OSError):  # 기록을 못 써도 받기는 그대로(조각 5)
            synth_tab.use_job(job, "내려받기")  # 합성 결과를 받으면 그 자세를 '쓴 자세'로 남긴다(합성 도구 작업만)
        return FileResponse(r, filename=path.rsplit("/", 1)[-1], media_type="application/octet-stream")  # 내려받기

    @app.get("/api/jobs/{jid}/image/{path:path}")
    def job_image(jid: str, path: str):
        """그림 보기(합성 미리보기 · 조각 10 갤러리): 받기와 같은 경로 검사 + 이름 끝 · 첫 바이트가 PNG · JPEG · WebP일 때만"""
        r = job_runner.file(find_job(jid), path)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        kind = jobs.image_type(r)
        if kind is None:
            raise HTTPException(404, "없는 그림입니다")
        return FileResponse(r, media_type=kind)

    @app.get("/api/jobs/{jid}/video/{path:path}")
    def job_video(jid: str, path: str):
        """영상 보기(조각 13 결과, 브라우저 재생): 받기와 같은 경로 검사 + mp4 · webm 첫 바이트. Range는 FileResponse가 받는다"""
        r = job_runner.file(find_job(jid), path)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        kind = jobs.video_type(r)
        if kind is None:
            raise HTTPException(404, "없는 영상입니다")
        return FileResponse(r, media_type=kind)

    @app.get("/api/jobs/{jid}/view/{path:path}")
    def job_view(jid: str, path: str):
        """작업 칸 화면 보기(조각 39): 받기와 같은 경로 검사 + PDF(첫 바이트) · 글 이름 끝만. 보기는 '쓴 자세'를 남기지 않는다"""
        r = job_runner.file(find_job(jid), path)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        kind = jobs.view_type(r)
        if kind is None:
            raise HTTPException(404, "화면에서 볼 수 없는 파일입니다")
        return FileResponse(r, media_type=kind)

    @app.post("/api/uploads", status_code=201)
    async def upload(request: Request, name: str = ""):
        code, body = await job_runner.upload(name, request.stream())
        if code != 201:
            raise HTTPException(code, body)
        return body

    @app.post("/api/backgrounds", status_code=201)
    async def background_upload(request: Request, name: str = ""):
        """배경 올리기(조각 34): name = '파일' · '폴더/파일'"""
        code, body = await job_runner.upload(name, request.stream(), bg=True)
        if code != 201:
            raise HTTPException(code, body)
        return body

    @app.get("/api/backgrounds/{path:path}")
    def background(path: str):
        """배경 보기(배경 고르기 창): 배경 저장소의 일반 파일(링크 아님) · 첫 바이트가 그림일 때만"""
        p = jobs.bg_path(job_runner.backgrounds, path)
        kind = p and jobs.image_type(str(p))
        if not kind:
            raise HTTPException(404, "없는 그림입니다")
        return FileResponse(p, media_type=kind)

    # 합성 탭(조각 7): 처리는 synth.py. 동기 함수라 스레드 풀에서 돈다(미리보기 · Claude를 기다려도 이벤트 루프를 막지 않음)
    @app.get("/api/synth")
    def synth_view():
        return synth_tab.view()

    @app.post("/api/synth/preview")
    def synth_preview(body: Preview):
        r = synth_tab.preview(body.seq, body.values, body.prompt, body.peek)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/drag")
    def synth_drag(body: Drag):
        r = synth_tab.drag(body.seq, body.values, body.prompt, body.preview, body.point, body.xy)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.get("/api/synth/previews/{pid}/{name}")
    def synth_image(pid: str, name: str, download: bool = False):
        """미리보기 그림(보기 · download=1이면 받기, 받으면 그 자세를 '쓴 자세'로 남긴다)"""
        r = synth_tab.preview_file(pid, name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        if not download:
            return FileResponse(r, media_type=jobs.image_type(r))
        with contextlib.suppress(OSError):  # 기록을 못 써도 받기는 그대로
            synth_tab.use_preview(pid, "내려받기")
        return FileResponse(r, filename=f"{pid[:8]}_{name}", media_type="application/octet-stream")

    @app.get("/api/synth/used/{key}.png")
    def synth_shot(key: str):
        """쓴 자세 카드의 그림(그 자세 미리보기의 깊이 그림)"""
        r = synth_tab.shot_file(key)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return FileResponse(r, media_type="image/png")

    @app.post("/api/synth/lists")
    def synth_list_new(body: ListName):
        """자세 목록 새로 만들기(조각 31)"""
        r = synth_tab.add_list(body.name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/lists/order")
    def synth_list_order(body: ListOrder):
        r = synth_tab.order_lists(body.names)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/lists/edit")
    def synth_list_edit(body: ListEdit):
        """자세 목록 이름 바꾸기 · 지우기(조각 32)"""
        r = synth_tab.edit_list(body.name, body.to)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/look", status_code=202)
    def synth_look(body: Look):
        r = synth_tab.look(body.config)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/batch", status_code=202)
    def synth_batch(body: Batch):
        r = synth_tab.batch(body.config, body.preview, body.prompt, body.samples)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/save")
    def synth_save(body: Save):
        r = synth_tab.save(body.id, body.values, body.list, body.name, body.group)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/used")
    def synth_mark(body: Mark):
        r = synth_tab.mark(body.id, body.star)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/used/move")
    def synth_move(body: Move):
        """고른 자세들을 다른 목록으로(조각 59)"""
        r = synth_tab.move(body.ids, body.to)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/pins")
    def synth_pins(body: Pins):
        r = synth_tab.pin(body.ids)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.get("/api/synth/gen")
    def synth_gen():
        return synth_tab.gen_state()

    @app.get("/api/synth/verdicts")
    def synth_verdicts(run: str = ""):
        return synth_tab.verdicts(run)

    @app.post("/api/synth/reasons")
    def synth_reasons(body: Reasons):
        """거부 사유 단추 목록 저장(조각 81)"""
        r = synth_tab.set_reasons(body.reasons)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.get("/api/synth/misses")
    def synth_misses(posture: str = ""):
        return synth_tab.misses(posture)

    @app.get("/api/synth/runs/{rid}/approved.zip")
    def synth_zip(rid: str, name: str = ""):
        data, name = synth_tab.approved_zip(rid, name)
        if isinstance(data, int):
            raise HTTPException(data, name)
        return FileResponse(data, media_type="application/zip", filename=name, background=BackgroundTask(os.unlink, data))

    @app.post("/api/synth/edit")
    def synth_edit(body: Edit):
        r = synth_tab.edit(body.text, body.values)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/synth/advise")
    def synth_advise(body: Advise):
        r = synth_tab.advise(body.config, body.prompt)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    # 영상 합성(조각 13, 화면 없음): 고를 거리는 video.py, 시작 · 결과는 작업 실행기 ----------------------------
    @app.get("/api/video")
    def video_view():
        return video_tab.view()

    @app.get("/api/video/raw")
    def video_raw(dir: str = ""):
        r = video_tab.raw(dir)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/video", status_code=202)
    def video_start(body: VideoJob):
        r = job_runner.start(jobs.VIDEO_TOOL, body.config)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return {"id": r}

    # 데이터셋 묶기(조각 14, 화면 없음): 처리는 datasets.py, 여기는 HTTP로 바꾸기만 ------------------------
    @app.get("/api/datasets")
    def dataset_list():
        return dsets.listing()

    @app.post("/api/datasets", status_code=201)
    def dataset_build(body: NewDataset):
        r = dsets.build(body.name, body.runs)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.get("/api/datasets/{name}/zip")
    def dataset_zip(name: str):
        r = dsets.zip(name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return FileResponse(r, media_type="application/zip", filename=f"{name}.zip", background=BackgroundTask(os.unlink, r))

    @app.post("/api/datasets/{name}/delete")
    def dataset_delete(name: str):
        err = dsets.delete(name)
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    # 흐름(조각 9): 처리는 flows.py, 여기는 HTTP로 바꾸기만 ----------------------------
    def find_run(rid: str):
        run = runs.runs.get(rid)  # 사전에서 찾기만 한다(경로를 만들지 않음)
        if run is None:
            raise HTTPException(404, "없는 실행입니다")
        return run

    @app.get("/api/workflows")
    def workflows():
        return runs.listing()

    @app.post("/api/runs", status_code=202)
    def start_run(body: NewRun):
        if body.billing != "sub" and not body.confirm_billing:
            raise HTTPException(400, "API 키 과금으로 시작하려면 확인이 필요합니다(confirm_billing: true)")
        r = runs.start(body.flow, body.input, billing=body.billing)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return {"id": r}

    @app.get("/api/runs/{rid}")
    async def run_detail(rid: str, after: Annotated[int, Query(ge=0)] = 0):
        run = find_run(rid)
        await asyncio.to_thread(run.load)
        d = runs.detail(run, after)
        if run.meta["flow"] == public_docs.FLOW:  # 결과 받기(조각 22) · 버전(조각 71): 최종 승인 뒤에도
            d["run"] |= await asyncio.to_thread(docs.view_of, run) | {"billing_label": runner.key_label(run.meta.get("billing") or "sub")}
        return d

    @app.post("/api/runs/{rid}/resume", status_code=202)
    def resume_run(rid: str, body: Resume):
        run = find_run(rid)
        if run.meta["flow"] == public_docs.FLOW and body.decisions is None and body.reasons is None and body.boxes is None:
            err = docs.answer(run, body.action, body.feedback, body.version)
        elif any(not (b[0] < b[2] <= synth.BG_SIZE[0] and b[1] < b[3] <= synth.BG_SIZE[1]) for b in (body.boxes or {}).values()):
            err = 422, "상자가 그림 밖이거나 뒤집혔습니다"
        else:
            err = runs.resume(run, body.action, body.feedback, body.decisions, body.reasons, boxes=body.boxes)
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.get("/api/runs/{rid}/slides")
    def run_slides(rid: str, version: Annotated[int, Query(ge=1)]):
        r = docs.slides(find_run(rid), version)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/runs/{rid}/slides")
    def edit_run_slides(rid: str, body: SlideEdits):
        r = docs.edit_slides(find_run(rid), body.version, [e.model_dump() for e in body.edits])
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/runs/{rid}/cancel", status_code=202)
    def cancel_run(rid: str):
        err = runs.cancel(find_run(rid))
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    # 공공문서(조각 11): 처리는 public_docs.py, 여기는 HTTP로 바꾸기만 --------------------
    @app.get("/api/docs")
    def docs_list():
        return docs.listing() | {"keys": runner.key_view(), "key_labels": runner.key_labels()}  # 키마다 오늘 쓴 돈 · 이름(작성창 과금 고르기, 조각 69)

    @app.post("/api/docs/{project}/inputs", status_code=201)
    async def docs_upload(request: Request, project: str, name: str = "", kind: str = "", grade: str = "",
                          confirm: str = ""):
        code, body = await docs.upload(project, name, kind, grade, confirm == "1", request.stream())
        return AsciiJSON(body if code == 201 else {"detail": body}, code)  # 409 표지는 걸린 자리 목록을 같이 낸다

    @app.post("/api/docs/{project}/delete")
    def docs_remove(project: str):
        err = docs.remove(project)
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.post("/api/docs/{project}/draft")
    def docs_draft(project: str, body: DraftBody):
        err = docs.save_draft(project, body.draft and body.draft.model_dump())
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.post("/api/docs/{project}/template")
    def docs_template(project: str, body: DocTemplate):
        r = docs.use_template(project, body.name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/docs/{project}/edit/{path:path}")
    def docs_edit(project: str, path: str, body: DocEdit):
        r = docs.edit(project, path, body.text, body.sha)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return r

    @app.post("/api/docs/{project}/inputs/{name}/delete")
    def docs_delete(project: str, name: str):
        err = docs.delete(project, name)
        if err:
            raise HTTPException(*err)
        return {"ok": True}

    @app.get("/api/docs/{project}/inputs/{name}")
    def docs_input(project: str, name: str):
        """올린 원본 받기(조각 63)"""
        r = docs.input_file(project, name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        return FileResponse(r, filename=name, media_type="application/octet-stream")

    def docs_pdf(project: str, name: str) -> str:
        """올린 원본 가운데 PDF만(첫 바이트)의 경로"""
        r = docs.input_file(project, name)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        if jobs.view_type(r) != "application/pdf":
            raise HTTPException(404, "화면에서 볼 수 없는 파일입니다")
        return r

    @app.get("/api/docs/{project}/inputs/view/{name}")
    def docs_input_view(project: str, name: str):
        """올린 원본 화면 보기(조각 63): PDF만. 주소 끝이 이름이라 PDF 창 제목이 파일 이름. 그 밖은 뽑아 둔 글(view/text/…)로 본다"""
        return FileResponse(docs_pdf(project, name), media_type="application/pdf")

    @app.get("/api/docs/{project}/inputs/cite/{name}")
    def docs_input_cite(project: str, name: str, note: str = Query(max_length=1000)):
        """근거 줄 괄호 글이 가리키는 자리들(조각 106, cite.find). 못 찾으면 빈 목록"""
        return public_docs.cites(docs_pdf(project, name), note)

    @app.get("/api/docs/{project}/inputs/page/{name}")
    def docs_input_page(project: str, name: str, n: int = Query(ge=1, le=9999)):
        """올린 PDF 한 쪽 그림(조각 106): 화면이 근거 자리만 잘라 보인다"""
        png = public_docs.page_png(docs_pdf(project, name), n)
        if png is None:
            raise HTTPException(404, "없는 쪽입니다")
        return Response(png, media_type="image/png")

    @app.get("/api/docs/{project}/view/{path:path}")
    def docs_view(project: str, path: str):
        r = docs.view(project, path)
        if isinstance(r, tuple):
            raise HTTPException(*r)
        # 글자로만(text/plain; charset=utf-8). x-sha: 고칠 때 이 글이 지금 파일인지 보는 값(조각 41)
        return PlainTextResponse(r["text"], headers={"x-sha": r["sha"]} if r["sha"] else None)

    return app
