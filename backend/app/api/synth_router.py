"""합성 탭(조각 7) API: /api/synth. 처리는 synth_service.py

동기 함수라 스레드 풀에서 돈다(미리보기 · Claude를 기다려도 이벤트 루프를 막지 않음)
"""
import contextlib
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.dependencies.state import get_synth_tab
from app.schemas.synth_schema import (Advise, Batch, Drag, Edit, ListEdit, ListName, ListOrder, Look, Mark, Move, Pins,
                                      Preview, Reasons, Save)
from app.services import job_service as jobs
from app.services.synth_service import Synth

router = APIRouter()


@router.get("/api/synth")
def synth_view(synth_tab: Synth = Depends(get_synth_tab)):
    return synth_tab.view()


@router.post("/api/synth/preview")
def synth_preview(body: Preview, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.preview(body.seq, body.values, body.prompt, body.peek)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/drag")
def synth_drag(body: Drag, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.drag(body.seq, body.values, body.prompt, body.preview, body.point, body.xy)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.get("/api/synth/previews/{pid}/{name}")
def synth_image(pid: str, name: str, download: bool = False, synth_tab: Synth = Depends(get_synth_tab)):
    """미리보기 그림(보기 · download=1이면 받기, 받으면 그 자세를 '쓴 자세'로 남긴다)"""
    r = synth_tab.preview_file(pid, name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    if not download:
        return FileResponse(r, media_type=jobs.image_type(r))
    with contextlib.suppress(OSError):  # 기록을 못 써도 받기는 그대로
        synth_tab.use_preview(pid, "내려받기")
    return FileResponse(r, filename=f"{pid[:8]}_{name}", media_type="application/octet-stream")


@router.get("/api/synth/used/{key}.png")
def synth_shot(key: str, synth_tab: Synth = Depends(get_synth_tab)):
    """쓴 자세 카드의 그림(그 자세 미리보기의 깊이 그림)"""
    r = synth_tab.shot_file(key)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return FileResponse(r, media_type="image/png")


@router.post("/api/synth/lists")
def synth_list_new(body: ListName, synth_tab: Synth = Depends(get_synth_tab)):
    """자세 목록 새로 만들기(조각 31)"""
    r = synth_tab.add_list(body.name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/lists/order")
def synth_list_order(body: ListOrder, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.order_lists(body.names)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/lists/edit")
def synth_list_edit(body: ListEdit, synth_tab: Synth = Depends(get_synth_tab)):
    """자세 목록 이름 바꾸기 · 지우기(조각 32)"""
    r = synth_tab.edit_list(body.name, body.to)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/look", status_code=202)
def synth_look(body: Look, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.look(body.config)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/batch", status_code=202)
def synth_batch(body: Batch, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.batch(body.config, body.preview, body.prompt, body.samples)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/save")
def synth_save(body: Save, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.save(body.id, body.values, body.list, body.name, body.group)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/used")
def synth_mark(body: Mark, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.mark(body.id, body.star)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/used/move")
def synth_move(body: Move, synth_tab: Synth = Depends(get_synth_tab)):
    """고른 자세들을 다른 목록으로(조각 59)"""
    r = synth_tab.move(body.ids, body.to)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/pins")
def synth_pins(body: Pins, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.pin(body.ids)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.get("/api/synth/gen")
def synth_gen(synth_tab: Synth = Depends(get_synth_tab)):
    return synth_tab.gen_state()


@router.get("/api/synth/verdicts")
def synth_verdicts(run: str = "", synth_tab: Synth = Depends(get_synth_tab)):
    return synth_tab.verdicts(run)


@router.post("/api/synth/reasons")
def synth_reasons(body: Reasons, synth_tab: Synth = Depends(get_synth_tab)):
    """거부 사유 단추 목록 저장(조각 81)"""
    r = synth_tab.set_reasons(body.reasons)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.get("/api/synth/misses")
def synth_misses(posture: str = "", synth_tab: Synth = Depends(get_synth_tab)):
    return synth_tab.misses(posture)


@router.get("/api/synth/runs/{rid}/approved.zip")
def synth_zip(rid: str, name: str = "", synth_tab: Synth = Depends(get_synth_tab)):
    data, name = synth_tab.approved_zip(rid, name)
    if isinstance(data, int):
        raise HTTPException(data, name)
    return FileResponse(data, media_type="application/zip", filename=name, background=BackgroundTask(os.unlink, data))


@router.post("/api/synth/edit")
def synth_edit(body: Edit, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.edit(body.text, body.values)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/synth/advise")
def synth_advise(body: Advise, synth_tab: Synth = Depends(get_synth_tab)):
    r = synth_tab.advise(body.config, body.prompt)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r
