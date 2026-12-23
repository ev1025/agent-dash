"""작업(조각 5) API: /api/jobs · /api/uploads · /api/backgrounds. 처리는 job_service.py, 여기는 HTTP로 바꾸기만"""
import asyncio
import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.dependencies.state import get_job_runner, get_synth_tab
from app.schemas.job_schema import NewJob
from app.services import job_service as jobs
from app.services.job_service import Jobs
from app.services.synth_service import Synth

router = APIRouter()


def find_job(job_runner: Jobs, jid: str):
    job = job_runner.jobs.get(jid)  # 사전에서 찾기만 한다(경로를 만들지 않음)
    if job is None:
        raise HTTPException(404, "없는 작업입니다")
    return job


@router.get("/api/jobs")
def list_jobs(job_runner: Jobs = Depends(get_job_runner)):
    return job_runner.listing()


@router.post("/api/jobs", status_code=202)
def start_job(body: NewJob, job_runner: Jobs = Depends(get_job_runner)):
    if jobs.tools(job_runner.cfg).get(body.tool, {}).get("own"):  # 확인 카드를 거치지 않는 시작을 막는다(조각 8)
        raise HTTPException(400, "이 도구는 합성 화면에서만 시작합니다")
    r = job_runner.start(body.tool, body.config)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return {"id": r}


@router.get("/api/jobs/{jid}")
async def job_detail(jid: str, after: Annotated[int, Query(ge=0)] = 0, job_runner: Jobs = Depends(get_job_runner)):
    job = find_job(job_runner, jid)
    await asyncio.to_thread(job.load)  # 오래된 작업의 기록을 처음 읽을 때 다른 요청이 멈추지 않게
    return job_runner.detail(job, after)


@router.post("/api/jobs/{jid}/cancel", status_code=202)
def cancel_job(jid: str, job_runner: Jobs = Depends(get_job_runner)):
    err = job_runner.cancel(find_job(job_runner, jid))
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.get("/api/jobs/{jid}/files/{path:path}")
def job_file(jid: str, path: str, job_runner: Jobs = Depends(get_job_runner),
             synth_tab: Synth = Depends(get_synth_tab)):
    job = find_job(job_runner, jid)
    r = job_runner.file(job, path)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    with contextlib.suppress(OSError):  # 기록을 못 써도 받기는 그대로(조각 5)
        synth_tab.use_job(job, "내려받기")  # 합성 결과를 받으면 그 자세를 '쓴 자세'로 남긴다(합성 도구 작업만)
    return FileResponse(r, filename=path.rsplit("/", 1)[-1], media_type="application/octet-stream")  # 내려받기


@router.get("/api/jobs/{jid}/image/{path:path}")
def job_image(jid: str, path: str, job_runner: Jobs = Depends(get_job_runner)):
    """그림 보기(합성 미리보기 · 조각 10 갤러리): 받기와 같은 경로 검사 + 이름 끝 · 첫 바이트가 PNG · JPEG · WebP일 때만"""
    r = job_runner.file(find_job(job_runner, jid), path)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    kind = jobs.image_type(r)
    if kind is None:
        raise HTTPException(404, "없는 그림입니다")
    return FileResponse(r, media_type=kind)


@router.get("/api/jobs/{jid}/video/{path:path}")
def job_video(jid: str, path: str, job_runner: Jobs = Depends(get_job_runner)):
    """영상 보기(조각 13 결과, 브라우저 재생): 받기와 같은 경로 검사 + mp4 · webm 첫 바이트. Range는 FileResponse가 받는다"""
    r = job_runner.file(find_job(job_runner, jid), path)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    kind = jobs.video_type(r)
    if kind is None:
        raise HTTPException(404, "없는 영상입니다")
    return FileResponse(r, media_type=kind)


@router.get("/api/jobs/{jid}/view/{path:path}")
def job_view(jid: str, path: str, job_runner: Jobs = Depends(get_job_runner)):
    """작업 칸 화면 보기(조각 39): 받기와 같은 경로 검사 + PDF(첫 바이트) · 글 이름 끝만. 보기는 '쓴 자세'를 남기지 않는다"""
    r = job_runner.file(find_job(job_runner, jid), path)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    kind = jobs.view_type(r)
    if kind is None:
        raise HTTPException(404, "화면에서 볼 수 없는 파일입니다")
    return FileResponse(r, media_type=kind)


@router.post("/api/uploads", status_code=201)
async def upload(request: Request, name: str = "", job_runner: Jobs = Depends(get_job_runner)):
    code, body = await job_runner.upload(name, request.stream())
    if code != 201:
        raise HTTPException(code, body)
    return body


@router.post("/api/backgrounds", status_code=201)
async def background_upload(request: Request, name: str = "", job_runner: Jobs = Depends(get_job_runner)):
    """배경 올리기(조각 34): name = '파일' · '폴더/파일'"""
    code, body = await job_runner.upload(name, request.stream(), bg=True)
    if code != 201:
        raise HTTPException(code, body)
    return body


@router.get("/api/backgrounds/{path:path}")
def background(path: str, job_runner: Jobs = Depends(get_job_runner)):
    """배경 보기(배경 고르기 창): 배경 저장소의 일반 파일(링크 아님) · 첫 바이트가 그림일 때만"""
    p = jobs.bg_path(job_runner.backgrounds, path)
    kind = p and jobs.image_type(str(p))
    if not kind:
        raise HTTPException(404, "없는 그림입니다")
    return FileResponse(p, media_type=kind)
