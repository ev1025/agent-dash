"""흐름(조각 9) API: /api/workflows · /api/runs. 처리는 flow_service.py, 여기는 HTTP로 바꾸기만"""
import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.state import get_docs, get_runner, get_runs
from app.schemas.flow_schema import NewRun, Resume, SlideEdits
from app.services import public_docs_service as public_docs
from app.services import synth_service as synth
from app.services.flow_service import Runs
from app.services.public_docs_service import Docs
from app.services.turn_service import Runner

router = APIRouter()


def find_run(runs: Runs, rid: str):
    run = runs.runs.get(rid)  # 사전에서 찾기만 한다(경로를 만들지 않음)
    if run is None:
        raise HTTPException(404, "없는 실행입니다")
    return run


@router.get("/api/workflows")
def workflows(runs: Runs = Depends(get_runs)):
    return runs.listing()


@router.post("/api/runs", status_code=202)
def start_run(body: NewRun, runs: Runs = Depends(get_runs)):
    if body.billing != "sub" and not body.confirm_billing:
        raise HTTPException(400, "API 키 과금으로 시작하려면 확인이 필요합니다(confirm_billing: true)")
    r = runs.start(body.flow, body.input, billing=body.billing)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return {"id": r}


@router.get("/api/runs/{rid}")
async def run_detail(rid: str, after: Annotated[int, Query(ge=0)] = 0, runner: Runner = Depends(get_runner),
                     runs: Runs = Depends(get_runs), docs: Docs = Depends(get_docs)):
    run = find_run(runs, rid)
    await asyncio.to_thread(run.load)
    d = runs.detail(run, after)
    if run.meta["flow"] == public_docs.FLOW:  # 결과 받기(조각 22) · 버전(조각 71): 최종 승인 뒤에도
        d["run"] |= await asyncio.to_thread(docs.view_of, run) | {"billing_label": runner.key_label(run.meta.get("billing") or "sub")}
    return d


@router.post("/api/runs/{rid}/resume", status_code=202)
def resume_run(rid: str, body: Resume, runs: Runs = Depends(get_runs), docs: Docs = Depends(get_docs)):
    run = find_run(runs, rid)
    if run.meta["flow"] == public_docs.FLOW and body.decisions is None and body.reasons is None and body.boxes is None:
        err = docs.answer(run, body.action, body.feedback, body.version)
    elif any(not (b[0] < b[2] <= synth.BG_SIZE[0] and b[1] < b[3] <= synth.BG_SIZE[1]) for b in (body.boxes or {}).values()):
        err = 422, "상자가 그림 밖이거나 뒤집혔습니다"
    else:
        err = runs.resume(run, body.action, body.feedback, body.decisions, body.reasons, boxes=body.boxes)
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.get("/api/runs/{rid}/slides")
def run_slides(rid: str, version: Annotated[int, Query(ge=1)], runs: Runs = Depends(get_runs),
               docs: Docs = Depends(get_docs)):
    r = docs.slides(find_run(runs, rid), version)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/runs/{rid}/slides")
def edit_run_slides(rid: str, body: SlideEdits, runs: Runs = Depends(get_runs), docs: Docs = Depends(get_docs)):
    r = docs.edit_slides(find_run(runs, rid), body.version, [e.model_dump() for e in body.edits])
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/runs/{rid}/cancel", status_code=202)
def cancel_run(rid: str, runs: Runs = Depends(get_runs)):
    err = runs.cancel(find_run(runs, rid))
    if err:
        raise HTTPException(*err)
    return {"ok": True}
