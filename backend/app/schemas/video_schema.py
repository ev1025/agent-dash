"""영상 합성: 요청 본문 모양"""
from pydantic import BaseModel


class VideoJob(BaseModel):
    config: dict = {}  # 칸 형식은 jobs.check_fields가 본다(400, 받은 값을 되돌리지 않음)
