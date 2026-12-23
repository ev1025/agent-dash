"""작업: 요청 본문 모양"""
from typing import Annotated

from pydantic import BaseModel, StringConstraints


class NewJob(BaseModel):
    tool: Annotated[str, StringConstraints(max_length=64)]  # 빈 이름은 등록표에 없어 400
    config: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)
