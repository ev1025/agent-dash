"""공공문서: 요청 본문 모양"""
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.services import public_docs_service as public_docs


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
