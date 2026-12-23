"""YOLO 데이터셋: 요청 본문 모양"""
from typing import Any

from pydantic import BaseModel


class NewDataset(BaseModel):  # 모양 · 범위는 datasets.Datasets.build가 본다(400, 받은 값을 되돌리지 않음)
    name: Any = None
    runs: Any = None  # 고른 yolo_synth 실행 id 목록
