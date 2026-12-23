"""규칙: 요청 본문 모양"""
from pydantic import BaseModel, StrictBool


class RuleChange(BaseModel):
    on: StrictBool  # "false" · 0이 참 · 거짓으로 바뀌어 규칙이 엉뚱하게 꺼지지 않게
