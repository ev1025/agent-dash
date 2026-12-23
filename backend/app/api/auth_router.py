"""첫 화면 · 토큰 입장: / · /enter"""
import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.core.config import STATIC
from app.core.security import COOKIE, COOKIE_AGE, Gate
from app.dependencies.state import get_gate
from app.schemas.auth_schema import Enter

router = APIRouter()

# 틀린 토큰은 잠그지 않고 응답만 늦춘다(다른 프로그램이 일부러 틀려 나를 막지 못하게. 토큰 32바이트라 맞히기는 사실상 불가능)
ENTER_DELAY = 1.0


def with_cookie(gate: Gate, resp):
    resp.set_cookie(COOKIE, gate.sign(int(time.time()) + COOKIE_AGE), max_age=COOKIE_AGE,
                    httponly=True, samesite="strict")
    return resp


@router.get("/")
def index(gate: Gate = Depends(get_gate)):  # Guard가 쿠키를 확인한 뒤에만 온다
    return with_cookie(gate, FileResponse(STATIC / "index.html"))


@router.get("/enter")
def enter_page():
    return FileResponse(STATIC / "enter.html")


@router.post("/enter")
async def enter(body: Enter, gate: Gate = Depends(get_gate)):
    if not gate.try_enter(body.token):
        await asyncio.sleep(ENTER_DELAY)  # 스레드를 잡지 않고 늦춘다
        raise HTTPException(401, "토큰이 틀립니다")
    return with_cookie(gate, JSONResponse({"ok": True}))
