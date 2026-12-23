"""접속 토큰 · 서명 쿠키(Gate) · 모든 요청 검사와 보안 머리말(Guard)"""
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.datastructures import MutableHeaders

from app.services import job_service as jobs

COOKIE = "agent_dash"
COOKIE_AGE = 400 * 86400  # 크롬이 받는 가장 긴 쿠키. 첫 화면을 열 때마다 새로 줘 쓰는 동안은 만료되지 않는다
PUBLIC = {"/enter", "/static/enter.js", "/static/main.css"}
MOVED = {"127.0.0.1:1025": "agentdash.localhost:1025"}  # 옛 PC 주소 -> 새 이름(GET만 넘기고 옛 쿠키를 지운다)
SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
                               "require-trusted-types-for 'script'",  # innerHTML 같은 싱크에 글자를 넣으면 브라우저가 막는다
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}
PDF_CSP = SECURITY_HEADERS["content-security-policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")


class Gate:
    """접속 토큰(var/token)과 서명 쿠키. 쿠키 서명 키가 토큰에서 나오므로 토큰을 바꾸면 이전 쿠키는 모두 무효"""

    def __init__(self, var: Path):
        path = var / "token"
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32))
        token = path.read_text(encoding="utf-8").strip().encode()
        if not token:
            raise RuntimeError(f"{path}가 비어 있습니다")
        self._token = token
        self._key = hashlib.sha256(b"agent-dash cookie\0" + token).digest()

    def sign(self, exp: int) -> str:
        return f"{exp}.{hmac.new(self._key, str(exp).encode(), hashlib.sha256).hexdigest()}"

    def valid(self, cookie: str | None) -> bool:
        exp = (cookie or "").partition(".")[0]
        if not (exp.isascii() and exp.isdigit() and len(exp) < 12) or int(exp) <= time.time():
            return False
        return hmac.compare_digest(cookie.encode(), self.sign(int(exp)).encode())

    def try_enter(self, token: str) -> bool:
        """맞는 토큰인지(잠그지 않는다: 늦추기는 /enter가 ENTER_DELAY만큼)"""
        return hmac.compare_digest(token.encode("utf-8", "surrogatepass"), self._token)  # 어떤 글자가 와도 예외 없이


class Guard:
    """모든 요청: Host 확인 -> POST는 Origin · 본문 크기 확인 -> 입장 쿠키 확인. 모든 응답에 보안 · 캐시 머리말"""

    def __init__(self, app, gate: Gate, hosts: list[str]):
        self.app, self.gate = app, gate
        self.hosts = set(hosts)
        self.origins = {f"http://{h}" for h in hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":  # 쓰는 곳이 없다. Host · Origin · 쿠키 검사를 비켜 가지 않게 닫는다
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":  # lifespan
            return await self.app(scope, receive, send)
        path = scope["path"]
        # 대화가 폰 브라우저 캐시에 남지 않게 · 배포 뒤 옛 main.js가 없는 경로를 부르지 않게(안 바뀌었으면 304)
        api = path.startswith("/api/")
        cache = "no-store" if api else "no-cache"

        async def send_secured(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in SECURITY_HEADERS.items():
                    headers[k] = v
                if headers.get("content-type") == "application/pdf":  # 작업 칸 PDF 보기(조각 39): 우리 화면의 틀에만, 남의 사이트는 그대로 막힘
                    headers["content-security-policy"] = PDF_CSP
                headers["cache-control"] = cache
            await send(message)

        req = Request(scope)
        writes = scope["method"] not in ("GET", "HEAD")
        length = req.headers.get("content-length", "0")
        # 메시지 10만 자(JSON 이스케이프 포함)가 들어가는 크기. 올리기는 이 경로만 UPLOAD_MAX(처리기도 바이트를 셈)
        # 올리기 경로: 조각 5 /api/uploads · 조각 34 /api/backgrounds · 조각 11 /api/docs/<프로젝트>/inputs · 대화 첨부 /api/sessions/<id>/attachments
        upload = (path in ("/api/uploads", "/api/backgrounds")
                  or (path.startswith("/api/docs/") and path.endswith("/inputs") and path.count("/") == 4)
                  or (path.startswith("/api/sessions/") and path.endswith("/attachments") and path.count("/") == 4))
        limit = 4096 if path == "/enter" else jobs.UPLOAD_MAX if upload else 1 << 20
        host = req.headers.get("host")
        if host not in self.hosts and not writes and MOVED.get(host) in self.hosts:
            resp = RedirectResponse(str(req.url.replace(netloc=MOVED[host])), 308)
            resp.delete_cookie(COOKIE, httponly=True, samesite="strict")
        elif host not in self.hosts:
            resp = PlainTextResponse("bad host", 400)
        elif writes and req.headers.get("origin") not in self.origins:
            resp = PlainTextResponse("bad origin", 403)
        elif writes and (not (length.isascii() and length.isdigit()) or int(length) > limit
                         or "transfer-encoding" in req.headers):  # 길이를 밝히지 않는 본문은 받지 않는다
            resp = JSONResponse({"detail": "요청 본문이 너무 큽니다"}, 413)
        elif path not in PUBLIC and not self.gate.valid(req.cookies.get(COOKIE)):
            resp = JSONResponse({"detail": "입장 필요"}, 401) if api else RedirectResponse("/enter", 303)
        else:
            return await self.app(scope, receive, send_secured)
        await resp(scope, receive, send_secured)
