"""상황판 웹의 진입점: 설정 읽기 -> 서비스 만들기 · 잇기 -> 요청 검사 · 화면 파일 · 경로 등록

실행(GPU 서버, deploy/agent-dash.service): 이 폴더에서 uvicorn main:create_app --factory --uds <var>/run/dash.sock
"""
import contextlib
import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from app.api import (auth_router, dataset_router, flow_router, job_router, public_docs_router, rule_router,
                     session_router, synth_router, video_router)
from app.core import config
from app.core.security import Gate, Guard
from app.services import dataset_service as datasets
from app.services import flow_service as flows
from app.services import job_service as jobs
from app.services import public_docs_service as public_docs
from app.services import synth_service as synth
from app.services import video_service as video
from app.services.policy_service import Policy
from app.services.turn_service import DASH, Runner, Store
from app.utils.responses import AsciiJSON


def create_app(var: Path | None = None) -> FastAPI:
    # 절대 경로로: claude는 작업 폴더에서 돌아 상대 경로로 적은 턴 설정 파일(훅 · 고정 거부)을 찾지 못한다
    var = Path(os.path.abspath(var or os.environ.get("AGENT_DASH_VAR") or DASH / "var"))
    var.mkdir(mode=0o700, parents=True, exist_ok=True)
    (var / "run").mkdir(mode=0o700, exist_ok=True)  # 유닉스 소켓 자리(uvicorn은 소켓을 0o666으로 만든다)
    if os.name != "nt":
        os.chmod(var, 0o700)
    cfg = config.load(var)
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
    app.state.cfg, app.state.video, app.state.datasets = cfg, video_tab, dsets
    app.add_middleware(Guard, gate=gate, hosts=cfg["allowed_hosts"])
    app.mount("/static", StaticFiles(directory=config.STATIC), name="static")

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # 보낸 값은 되돌려 주지 않고 ASCII JSON으로 낸다(기본 처리는 짝 없는 서로게이트를 되돌려 쓰다 500)
        detail = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
        return Response(json.dumps({"detail": detail}), 422, media_type="application/json")

    for r in (auth_router, session_router, rule_router, job_router, synth_router, video_router,
              dataset_router, flow_router, public_docs_router):
        app.include_router(r.router)
    return app
