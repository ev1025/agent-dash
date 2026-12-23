"""상황판 규칙 · 훅 기록 API: /api/rules · /api/hook-events"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.state import get_policy
from app.schemas.rule_schema import RuleChange
from app.services.policy_service import DB_ERRORS, Policy

router = APIRouter()


@router.get("/api/rules")
def rules(policy: Policy = Depends(get_policy)):
    return {"rules": policy.rules_view(), "fixed": policy.fixed(), "flows": policy.flows_view()}


@router.post("/api/rules/{rid}")
def set_rule(rid: str, body: RuleChange, policy: Policy = Depends(get_policy)):
    if rid not in policy.state:  # 사전에서 찾기만 한다
        raise HTTPException(404, "없는 규칙입니다")
    try:
        policy.set_rule(rid, body.on)
    except DB_ERRORS:
        raise HTTPException(503, "규칙 변경을 기록하지 못했습니다(상태 그대로)") from None
    return {"id": rid, "on": body.on}


@router.get("/api/hook-events")
def hook_events(after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,  # SQLite 정수 밖이면 바인딩이 OverflowError(500)
                session: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
                decision: Literal["allow", "deny", "missing", "problem"] | None = None,  # problem = 막힘 + 빠짐(조각 24) + 뒤에서 막힘(조각 48)
                limit: Annotated[int, Query(ge=1, le=500)] = 200, policy: Policy = Depends(get_policy)):
    try:
        return {"events": policy.events(after, session, decision, limit)}
    except DB_ERRORS:
        raise HTTPException(503, "기록을 읽지 못했습니다") from None
