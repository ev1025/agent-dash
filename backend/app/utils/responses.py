"""응답 모양"""
import json

from fastapi.responses import JSONResponse


class AsciiJSON(JSONResponse):
    """API 응답을 ASCII JSON으로: 기록 · 슬래시 이름에 짝 없는 서로게이트가 섞여도 500이 되지 않게"""

    def render(self, content) -> bytes:
        return json.dumps(content).encode()
