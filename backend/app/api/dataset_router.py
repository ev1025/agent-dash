"""데이터셋 묶기(조각 14, 화면 없음) API: /api/datasets. 처리는 dataset_service.py, 여기는 HTTP로 바꾸기만"""
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.dependencies.state import get_dsets
from app.schemas.dataset_schema import NewDataset
from app.services.dataset_service import Datasets

router = APIRouter()


@router.get("/api/datasets")
def dataset_list(dsets: Datasets = Depends(get_dsets)):
    return dsets.listing()


@router.post("/api/datasets", status_code=201)
def dataset_build(body: NewDataset, dsets: Datasets = Depends(get_dsets)):
    r = dsets.build(body.name, body.runs)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.get("/api/datasets/{name}/zip")
def dataset_zip(name: str, dsets: Datasets = Depends(get_dsets)):
    r = dsets.zip(name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return FileResponse(r, media_type="application/zip", filename=f"{name}.zip", background=BackgroundTask(os.unlink, r))


@router.post("/api/datasets/{name}/delete")
def dataset_delete(name: str, dsets: Datasets = Depends(get_dsets)):
    err = dsets.delete(name)
    if err:
        raise HTTPException(*err)
    return {"ok": True}
