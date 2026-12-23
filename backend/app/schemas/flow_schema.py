"""흐름 실행: 요청 본문 모양"""
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from app.schemas.session_schema import Billing
from app.services import job_service as jobs


class NewRun(BaseModel):
    flow: Annotated[str, StringConstraints(max_length=64)]  # 빈 이름은 등록표에 없어 400
    input: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)
    billing: Billing = "sub"  # 이 실행의 Claude 과금(조각 69). API 키면 confirm_billing true(화면의 확인 창)
    confirm_billing: StrictBool = False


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


class SlideEdit(BaseModel):  # 디자인 칸에서 고친 글상자 하나(조각 85): 장 · 자리 · 화면이 받은 글 · 고친 글(줄 = 문단)
    s: Annotated[int, Field(ge=1, le=500)]
    k: Annotated[str, StringConstraints(pattern=r"^\d{1,5}(/\d{1,3},\d{1,3})?$")]
    old: Annotated[str, StringConstraints(max_length=5000)]
    new: Annotated[str, StringConstraints(max_length=5000)]


class SlideEdits(BaseModel):
    version: Annotated[int, Field(ge=1)]
    edits: Annotated[list[SlideEdit], Field(min_length=1, max_length=200)]
