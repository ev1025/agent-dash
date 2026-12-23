"""공공문서(조각 11) API: /api/docs. 처리는 public_docs_service.py, 여기는 HTTP로 바꾸기만"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from app.dependencies.state import get_docs, get_runner
from app.schemas.public_docs_schema import DocEdit, DocTemplate, DraftBody
from app.services import job_service as jobs
from app.services import public_docs_service as public_docs
from app.services.public_docs_service import Docs
from app.services.turn_service import Runner
from app.utils.responses import AsciiJSON

router = APIRouter()


@router.get("/api/docs")
def docs_list(runner: Runner = Depends(get_runner), docs: Docs = Depends(get_docs)):
    return docs.listing() | {"keys": runner.key_view(), "key_labels": runner.key_labels()}  # 키마다 오늘 쓴 돈 · 이름(작성창 과금 고르기, 조각 69)


@router.post("/api/docs/{project}/inputs", status_code=201)
async def docs_upload(request: Request, project: str, name: str = "", kind: str = "", grade: str = "",
                      confirm: str = "", docs: Docs = Depends(get_docs)):
    code, body = await docs.upload(project, name, kind, grade, confirm == "1", request.stream())
    return AsciiJSON(body if code == 201 else {"detail": body}, code)  # 409 표지는 걸린 자리 목록을 같이 낸다


@router.post("/api/docs/{project}/delete")
def docs_remove(project: str, docs: Docs = Depends(get_docs)):
    err = docs.remove(project)
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.post("/api/docs/{project}/draft")
def docs_draft(project: str, body: DraftBody, docs: Docs = Depends(get_docs)):
    err = docs.save_draft(project, body.draft and body.draft.model_dump())
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.post("/api/docs/{project}/template")
def docs_template(project: str, body: DocTemplate, docs: Docs = Depends(get_docs)):
    r = docs.use_template(project, body.name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/docs/{project}/edit/{path:path}")
def docs_edit(project: str, path: str, body: DocEdit, docs: Docs = Depends(get_docs)):
    r = docs.edit(project, path, body.text, body.sha)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return r


@router.post("/api/docs/{project}/inputs/{name}/delete")
def docs_delete(project: str, name: str, docs: Docs = Depends(get_docs)):
    err = docs.delete(project, name)
    if err:
        raise HTTPException(*err)
    return {"ok": True}


@router.get("/api/docs/{project}/inputs/{name}")
def docs_input(project: str, name: str, docs: Docs = Depends(get_docs)):
    """올린 원본 받기(조각 63)"""
    r = docs.input_file(project, name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    return FileResponse(r, filename=name, media_type="application/octet-stream")


def docs_pdf(docs: Docs, project: str, name: str) -> str:
    """올린 원본 가운데 PDF만(첫 바이트)의 경로"""
    r = docs.input_file(project, name)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    if jobs.view_type(r) != "application/pdf":
        raise HTTPException(404, "화면에서 볼 수 없는 파일입니다")
    return r


@router.get("/api/docs/{project}/inputs/view/{name}")
def docs_input_view(project: str, name: str, docs: Docs = Depends(get_docs)):
    """올린 원본 화면 보기(조각 63): PDF만. 주소 끝이 이름이라 PDF 창 제목이 파일 이름. 그 밖은 뽑아 둔 글(view/text/…)로 본다"""
    return FileResponse(docs_pdf(docs, project, name), media_type="application/pdf")


@router.get("/api/docs/{project}/inputs/cite/{name}")
def docs_input_cite(project: str, name: str, note: str = Query(max_length=1000), docs: Docs = Depends(get_docs)):
    """근거 줄 괄호 글이 가리키는 자리들(조각 106, cite.find). 못 찾으면 빈 목록"""
    return public_docs.cites(docs_pdf(docs, project, name), note)


@router.get("/api/docs/{project}/inputs/page/{name}")
def docs_input_page(project: str, name: str, n: int = Query(ge=1, le=9999), docs: Docs = Depends(get_docs)):
    """올린 PDF 한 쪽 그림(조각 106): 화면이 근거 자리만 잘라 보인다"""
    png = public_docs.page_png(docs_pdf(docs, project, name), n)
    if png is None:
        raise HTTPException(404, "없는 쪽입니다")
    return Response(png, media_type="image/png")


@router.get("/api/docs/{project}/view/{path:path}")
def docs_view(project: str, path: str, docs: Docs = Depends(get_docs)):
    r = docs.view(project, path)
    if isinstance(r, tuple):
        raise HTTPException(*r)
    # 글자로만(text/plain; charset=utf-8). x-sha: 고칠 때 이 글이 지금 파일인지 보는 값(조각 41)
    return PlainTextResponse(r["text"], headers={"x-sha": r["sha"]} if r["sha"] else None)
