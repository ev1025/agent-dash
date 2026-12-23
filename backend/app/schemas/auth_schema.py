"""입장: 요청 본문 모양"""
from typing import Annotated

from pydantic import BaseModel, StringConstraints


class Enter(BaseModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)]
