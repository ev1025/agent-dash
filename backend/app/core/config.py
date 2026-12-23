"""설정: 기본값 · var/config.json 읽기와 검사 · 화면 파일 자리"""
import json
import os
from pathlib import Path

from app.services import job_service as jobs
from app.services import public_docs_service as public_docs
from app.services import turn_service as turns
from app.services.turn_service import DASH, fin

STATIC = DASH.parent / "frontend" / "static"
DEFAULTS = {
    "claude_cmd": [str(Path.home() / ".local" / "bin" / "claude")],
    "agy_cmd": [str(Path.home() / ".local" / "bin" / "agy")],
    "work_dirs": [str(DASH.parent / "work")],
    # 폰 터널 8000 · PC 자동 터널 1025(deploy/tunnel.py)는 상황판 전용 이름(127.0.0.1 쿠키는 포트를 가리지 않아
    # PC의 다른 터널에도 실려 감, 크롬은 *.localhost를 루프백으로 푼다). localhost는 ::1로 풀려 다른 프로그램이 받을 수 있다
    "allowed_hosts": ["127.0.0.1:8000", "agentdash.localhost:1025"],
    "model": "sonnet",  # 새 세션의 기본값
    "agy_model": "gemini-4-carbon-high",
    "agy_enabled": False,  # 조각 48: GPU 서버 실측 전이라 Antigravity 세션 만들기 · 바꾸기 · 보내기를 막는다. 실측 날 true
    "permission_mode": "auto",
    "expect_key_sources": ["none"],  # 구독(claude.ai) 로그인의 apiKeySource
    "api_key_sources": ["apiKeyHelper"],  # API 키 세션(턴 설정의 apiKeyHelper)의 apiKeySource. 문서 값, 미실측
    "key_daily_usd": None,  # API 키마다 한국 시간 하루 비용 상한($). null이면 상한 없음, 0이면 키 세션 턴을 모두 거절
    "key_labels": {},  # API 키 표시 이름(예: {"key1": "...", "key2": "..."}). 비어 있으면 기본 이름 사용
    "background_after_s": 5,
    "stop_grace_s": 10,
    "auth_cache_s": 60,
    # 공공문서 흐름에 올려도 되는(= Claude에 넣어도 되는) 자료 등급. 기본은 공개만, 소속 조직의 보안 규정을 확인한 뒤
    # ["public", "internal"]로 넓힌다(docs/docs_flow.md 13절). 대외비는 어느 설정에서도 받지 않는다
    "docs_grades": ["public"],
}


def load(var: Path) -> dict:
    """기본값 위에 var/config.json을 얹어 검사한다(틀리면 RuntimeError라 뜨지 않는다)"""
    cfg_path = var / "config.json"
    cfg = DEFAULTS | jobs.DEFAULTS | (
        json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {})
    if cfg["model"] not in ("sonnet", "opus") or cfg["permission_mode"] not in ("auto", "plan"):
        raise RuntimeError("config.json: model은 sonnet · opus, permission_mode는 auto · plan만 받는다")
    if cfg["agy_model"] not in turns.AGY_MODELS:
        raise RuntimeError("config.json: agy_model은 허용된 Antigravity 모델만 받는다")
    if type(cfg["agy_enabled"]) is not bool:
        raise RuntimeError("config.json: agy_enabled는 true · false")

    def str_list(v) -> bool:  # 문자열 하나를 적으면 글자마다 항목이 되어 작업 폴더가 '/'가 된다
        return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)

    if not (all(str_list(cfg[k]) for k in ("claude_cmd", "agy_cmd", "work_dirs", "allowed_hosts",
                                           "expect_key_sources", "api_key_sources"))
            and all(os.path.isabs(d) for d in cfg["work_dirs"])
            and all(type(cfg[k]) in (int, float) and cfg[k] >= 0
                    for k in ("background_after_s", "stop_grace_s", "auth_cache_s"))
            and (cfg["key_daily_usd"] is None or fin(cfg["key_daily_usd"]))):
        raise RuntimeError("config.json: 목록 칸은 비지 않은 문자열 목록, work_dirs는 절대 경로, 시간 칸은 0 이상의 숫자, "
                           "key_daily_usd는 null 또는 0 이상의 유한한 수")
    jobs.check_config(cfg)
    grades = cfg["docs_grades"]
    if not (isinstance(grades, list) and grades and len(set(map(str, grades))) == len(grades)
            and all(g in public_docs.GRADES for g in grades)):
        raise RuntimeError("config.json: docs_grades는 public · internal 중에서 겹치지 않게 고른 비지 않은 목록(대외비는 받지 않는다)")
    # 공공문서 자리(config로 받지 않는다): 작업 폴더 뿌리(Claude가 닿는 곳) · 보관 폴더(var 아래, 서버만) · 로고 폴더(조각 70)
    cfg |= {"docs_root": str(turns.PROJECTS / public_docs.FLOW), "docs_store": str(Path(os.path.abspath(var / "docs"))),
            "docs_logo": str(Path(os.path.abspath(var / "logo")))}
    return cfg
