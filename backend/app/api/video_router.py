"""영상 합성(조각 13, 화면 없음) API: /api/video. 고를 거리는 video_service.py, 시작 · 결과는 작업 실행기"""
from fastapi import APIRouter, Depends, HTTPException

from app.dependencies.state import get_job_runner, get_video_tab
from app.schemas.video_schema import VideoJob
from app.services import job_service as jobs
from app.services.job_service import Jobs
from app.services.video_service import Video

router = APIRouter()


@router.get("/api/video")
def video_view(video_tab: Video = Depends(get_video_tab)):
    return video_tab.view()


@router.get("/api/video/raw")
def video_raw(dir: str = "", video_tab: Video = Depends(get_video_tab)):
    r = video_tab.raw(dir)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/video", status_code=202)
def video_start(body: VideoJob, job_runner: Jobs = Depends(get_job_runner)):
    r = job_runner.start(jobs.VIDEO_TOOL, body.config)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return {"id": r}
