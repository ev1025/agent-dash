"""세션 · 메시지: 요청 본문 모양"""
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, StrictBool, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Engine = Literal["claude", "agy"]
Model = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]  # 동적 갱신 모델 포함; Runner.valid_models로 검사
Mode = Literal["auto", "plan", "acceptEdits", "accept-edits"]
Effort = Literal["", "low", "medium", "high", "xhigh", "max"]
Billing = Literal["sub", "key1", "key2"]


class Message(BaseModel):
    # 파이썬 strip으로 먼저 자른다: session_router의 split과 같은 빈칸 기준(\x1c ~ \x1f는 pydantic이 남겨 빈 목록 -> 500).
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
