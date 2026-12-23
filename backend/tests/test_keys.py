"""API 키 모드(docs/api_keys.md): 과금 칸 · 설정 API · 키 세션 턴 · 키 값 새지 않음 · 시작 이벤트 검사 · 비용 장부 · 상한"""
import fnmatch
import hashlib
import json
import os
import re

import pytest

from app.services import turn_service as turns
from main import create_app
from conftest import (HERE, ORIGIN, app_client, calls, edit_config, login, make_session, send, sess, set_ctl, settings,
                      stop, texts, turn_states, views, wait_for, wait_idle)

KEY = "sk-" + "ant-" + "api03-" + "Fake0Key1" * 6  # 푸시 전 검사(deploy/check_push.py)에 걸리지 않게 이어 붙인다
KEY_SHA = hashlib.sha256(KEY.encode()).hexdigest()
STATIC = HERE.parents[1] / "frontend" / "static"


def put_key(env, name: str = "key1", value: str = KEY + "\n"):
    folder = env.var / "keys"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / name
    path.write_text(value, encoding="utf-8")
    if os.name != "nt":
        os.chmod(path, 0o600)
    return path


def key_session(c, env, name: str = "key1") -> str:
    put_key(env, name)
    sid = make_session(c)
    r = settings(c, sid, billing=name, confirm_billing=True)
    assert r.status_code == 200, r.text
    return sid


def answered(c, sid: str) -> list:
    return [v for v in views(c, sid) if v["k"] == "turn" and v["state"] == "answered"]


def ledger(env) -> dict:
    return json.loads((env.var / "key_usage.json").read_text(encoding="utf-8"))


# 과금 칸 · 설정 API ----------------------------------------------------------------
def test_new_sessions_are_subscription(client, env):
    login(client, env)
    sid = make_session(client, billing="key1")  # 새 세션은 늘 구독(고르기는 설정에서 확인과 함께)
    assert sess(client, sid).meta["billing"] == "sub"
    assert client.get("/api/sessions").json()["sessions"][0]["billing"] == "sub"


def test_switching_to_key_needs_confirmation(client, env):
    login(client, env)
    sid = make_session(client)
    for body in ({"billing": "key1"}, {"billing": "key2"}, {"billing": "key1", "confirm_billing": False}):
        r = settings(client, sid, **body)
        assert r.status_code == 400 and "확인" in r.json()["detail"], body
    assert settings(client, sid, billing="key3", confirm_billing=True).status_code == 422
    assert settings(client, sid, billing="key1", confirm_billing="true").status_code == 422  # 글자 "true"는 확인이 아니다
    assert sess(client, sid).meta["billing"] == "sub" and texts(client, sid, "note") == []
    r = settings(client, sid, billing="key2", confirm_billing=True)
    assert r.status_code == 200 and r.json()["billing"] == "key2"
    r = settings(client, sid, billing="sub")  # 구독으로 돌릴 때는 확인 없이
    assert r.status_code == 200 and r.json()["billing"] == "sub"
    notes = texts(client, sid, "note")
    assert len(notes) == 2 and "API 키 2" in notes[0] and "구독" in notes[1]
    set_ctl(env, mode="hang")
    send(client, sid)
    assert settings(client, sid, billing="key1", confirm_billing=True).status_code == 409  # 턴이 도는 중
    wait_for(lambda: sess(client, sid).proc is not None, what="claude 실행")
    stop(client, sid)
    wait_idle(client, sid)
    assert sess(client, sid).meta["billing"] == "sub"


@pytest.mark.parametrize("value, broken", [("key9", False), (5, True), (None, True)])
def test_tampered_billing_in_meta(env, value, broken):
    with app_client(env) as c:
        login(c, env)
        sid = make_session(c)
    path = env.var / "sessions" / sid / "meta.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"billing": value}), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        if broken:  # 글이 아닌 값: 읽지 못한 세션
            assert c.get("/api/sessions").json()["broken"] == [sid]
        else:  # 허용 밖 값: 받을 때 거절
            r = send(c, sid)
            assert r.status_code == 400 and "과금" in r.json()["detail"]
    assert calls(env) == []


# 턴 설정 · 실행 ----------------------------------------------------------------------
def test_key_helper_only_in_key_session(client, env):
    login(client, env)
    sub = make_session(client)
    send(client, sub)
    wait_idle(client, sub)
    sid = key_session(client, env)
    send(client, sid)
    wait_idle(client, sid)
    first, second = calls(env)
    assert "apiKeyHelper" not in first["settings"] and first["key_sha256"] is None  # 구독 턴에는 키 칸이 없다
    assert second["key_sha256"] == KEY_SHA  # helper가 키 파일을 읽어 claude에 냈다
    helper = second["settings"]["apiKeyHelper"]
    assert " -I -S " in helper and "key1" in helper
    assert set(second["settings"]) - set(first["settings"]) == {"apiKeyHelper"}  # 나머지 칸은 구독 턴과 같다
    assert second["settings"]["permissions"] == first["settings"]["permissions"]
    assert set(second["env"]) == set(first["env"])  # 환경은 허용 목록 그대로
    assert turn_states(client, sub)[-1] == turn_states(client, sid)[-1] == "done"


def test_key_value_never_leaks(client, env):
    login(client, env)
    sid = key_session(client, env)
    set_ctl(env, mode="two_results")
    texts_seen = [send(client, sid).text]
    wait_idle(client, sid)
    texts_seen += [client.get("/api/sessions").text, client.get(f"/api/sessions/{sid}/events?turns=0&follow=0").text,
                   client.get(f"/api/sessions/{sid}/events/1").text, settings(client, sid, name="이름").text]
    assert calls(env)[0]["key_sha256"] == KEY_SHA  # 키는 실제로 claude까지 갔다
    files = [p for p in env.var.rglob("*") if p.is_file() and "keys" not in p.relative_to(env.var).parts]
    names = {p.name for p in files}
    assert {"meta.json", "log.jsonl", "stderr.log", "key_usage.json"} <= names
    assert [p.name for p in files if KEY.encode() in p.read_bytes()] == []  # meta · 기록 · stderr · 장부 · DB
    assert KEY.encode() not in env.calls_file.read_bytes()  # claude 인자 · 환경 · 턴 설정 파일
    assert [t for t in texts_seen if KEY in t] == []  # API 응답 · 진행 흐름


@pytest.mark.parametrize("billing, ctl", [
    ("key1", {"mode": "api_key"}),  # 환경변수 키가 helper보다 앞섰다
    ("key1", {"key_source": "none"}),  # helper를 듣지 않고 다른 길로 돌았다
    ("sub", {"key_source": "apiKeyHelper"}),  # 서버 · 작업 폴더 설정의 helper가 구독 세션에 끼었다
])
def test_key_source_must_match_billing(client, env, billing, ctl):
    login(client, env)
    sid = make_session(client) if billing == "sub" else key_session(client, env, billing)
    set_ctl(env, **ctl)
    send(client, sid)
    wait_idle(client, sid)
    assert any("인증 출처" in t for t in texts(client, sid, "error"))
    assert turn_states(client, sid)[-1] == "failed"


# 비용 · 장부 · 상한 ------------------------------------------------------------------
def test_cost_is_recorded_per_key(client, env):
    login(client, env)
    sid = key_session(client, env)
    assert client.get("/api/sessions").json()["keys"] == {"limit": None, "spent": {"key1": 0.0, "key2": 0.0}}
    send(client, sid)
    wait_idle(client, sid)
    [a] = answered(client, sid)
    assert a["billing"] == "key1" and a["cost"] == 0.25
    assert ledger(env) == {"day": turns.today(), "key1": 0.25, "key2": 0.0}
    set_ctl(env, mode="two_results")  # 백그라운드 명령 뒤 더 돈 몫도 더한다
    send(client, sid, "둘")
    wait_idle(client, sid)
    assert ledger(env)["key1"] == 0.75
    set_ctl(env, since=False)  # 이번 몫 칸이 없으면 턴 줄은 미확인, 장부에는 누적값(이어 간 대화라 앞 몫까지 0.5)
    send(client, sid, "셋")
    wait_idle(client, sid)
    assert answered(client, sid)[-1]["cost"] is None and ledger(env)["key1"] == 1.25
    assert sum("누적값" in t for t in texts(client, sid, "note")) == 1
    sub = make_session(client)
    set_ctl(env)
    send(client, sub)
    wait_idle(client, sub)
    end = [e["data"] for e in sess(client, sub).events if e["kind"] == "claude" and e["data"]["type"] == "result"][-1]
    assert end["model_usage_since_last_result"]["claude-sonnet-5-5"]["costUSD"] == 0.25  # 구독 턴도 비용 칸이 있다(실측)
    assert "cost" not in answered(client, sub)[-1] and ledger(env)["key1"] == 1.25  # 구독 턴은 장부 밖
    assert client.get("/api/sessions").json()["keys"] == {"limit": None, "spent": {"key1": 1.25, "key2": 0.0}}


SUB_RESULT = json.dumps({"type": "result", "subtype": "success", "is_error": False, "parent_tool_use_id": "toolu_agent",
                         "model_usage_since_last_result": {"claude-sonnet-5-5": {"costUSD": 5}}, "total_cost_usd": 5})
BIG_SUM = json.dumps({"type": "result", "subtype": "success", "is_error": False,  # 모델별 값은 float 끝 이하인 정수
                      "model_usage_since_last_result": {"a": {"costUSD": int(1.7e308)}, "b": {"costUSD": int(1.7e308)},
                                                        "c": {"costUSD": 0.5}}})


@pytest.fixture
def capped(env):
    """하루 상한 10을 둔 상황판(기본은 상한 없음)"""
    edit_config(env, key_daily_usd=10)
    with app_client(env) as c:
        yield c


def test_no_daily_cap_by_default(client, env):
    """기본은 하루 상한 없음: 얼마를 썼어도 받고, 한 턴 지출 상한도 주지 않음. 비용을 모르는 끝 이벤트는 장부를 채우지 않고 알리기만"""
    login(client, env)
    sid = key_session(client, env)
    (env.var / "key_usage.json").write_text(json.dumps({"day": turns.today(), "key1": 999.0, "key2": 0.0}), encoding="utf-8")
    assert send(client, sid).status_code == 202
    wait_idle(client, sid)
    assert ledger(env)["key1"] == 999.25 and "--max-budget-usd" not in calls(env)[-1]["argv"]
    set_ctl(env, cost=-1)
    assert send(client, sid).status_code == 202
    wait_idle(client, sid)
    assert ledger(env)["key1"] == 999.25 and any("장부에 더하지 못했습니다" in t for t in texts(client, sid, "error"))


@pytest.mark.parametrize("ctl, cost, spent", [
    ({"mode": "fable_sub"}, 0.5, 0.5),  # 모델별 비용의 합
    ({"raw": [SUB_RESULT]}, 0.25, 0.25),  # 하위 에이전트의 끝 이벤트는 장부 밖(그 몫은 본 끝 이벤트의 이번 몫에 들어 있다)
    ({"cost": -1}, None, 10),  # 음수는 미확인. 누적값도 음수라 오늘 남은 상한을 다 쓴 것으로
    ({"cost": 0}, None, 10),  # API가 답한 뒤 0(비정상 종료 끝 이벤트): 미확인
    ({"cost": 10 ** 400}, None, 10),  # float로 못 바꾸는 큰 정수도 예외 없이 미확인
    ({"mode": "fable_sub", "cost": 1e308, "total_cost": 0.5}, None, 0.5),  # 모델별 값은 유한해도 합이 float 끝을 넘으면 미확인
    ({"mode": "error", "raw": [BIG_SUM]}, None, 10),  # 큰 정수끼리의 합에 float를 더해도 예외 없이 미확인
])
def test_turn_cost_rules(capped, env, ctl, cost, spent):
    client = capped
    login(client, env)
    sid = key_session(client, env)
    set_ctl(env, **ctl)
    send(client, sid)
    wait_idle(client, sid)
    assert [a["cost"] for a in answered(client, sid)] == [cost] and ledger(env)["key1"] == spent


USAGE = {"input_tokens": 3, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 1200, "output_tokens": 7}
REPLY = json.dumps({"type": "assistant", "parent_tool_use_id": None,  # 진짜 답은 사용량이 0이 아니다(GPU 서버 실측 20회)
                    "message": {"id": "msg_half", "model": "claude-sonnet-5-5", "role": "assistant",
                                "content": [{"type": "text", "text": "반쯤"}], "usage": USAGE}})
STREAM = json.dumps({"type": "stream_event", "parent_tool_use_id": None,
                     "event": {"type": "message_start", "message": {"id": "msg_half", "role": "assistant"}}})
SUB_REPLY = json.dumps({"type": "assistant", "parent_tool_use_id": "toolu_agent",  # 하위 에이전트 답은 글자 조각 없이 온다(실측)
                        "message": {"id": "msg_sub", "model": "claude-sonnet-5-5", "role": "assistant",
                                    "content": [{"type": "text", "text": "찾음"}], "usage": USAGE}})
SYNTH_USAGE = {"output_tokens_details": None, "input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0,
               "cache_read_input_tokens": 0, "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0},
               "service_tier": None, "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0},
               "inference_geo": None, "iterations": None, "speed": None,
               "fallback_credit": None}  # CLI가 만든 답의 기본 사용량(2.1.337): 0 · null · dict 칸이 섞인다
API_ERROR = json.dumps({"type": "assistant", "parent_tool_use_id": None, "error": "authentication_failed",  # CLI가 만든 오류 답
                        "message": {"id": "msg_err", "model": "<synthetic>", "role": "assistant",
                                    "content": [{"type": "text", "text": "Invalid API key"}], "usage": SYNTH_USAGE}})
LOCAL = json.dumps({"type": "assistant", "parent_tool_use_id": None,  # 로컬 명령(/context 등) 출력: API를 부르지 않는다
                    "message": {"id": "msg_local", "model": "<synthetic>", "role": "assistant",
                                "content": [{"type": "text", "text": "Context Usage"}], "usage": SYNTH_USAGE}})
DONE = {"type": "result", "subtype": "success", "is_error": False}
NOTHING = json.dumps(DONE | {"total_cost_usd": 0, "model_usage_since_last_result": {}})  # 센 호출 없음
PAID = json.dumps(DONE | {"total_cost_usd": 0.25, "model_usage_since_last_result": {"claude-sonnet-5-5": {"costUSD": 0.25}}})
CRASH = {"type": "result", "subtype": "error_during_execution", "is_error": True, "stop_reason": None,
         "total_cost_usd": 0}  # 비정상 종료 끝 이벤트: 사용량 · 비용 칸이 0으로 올 수 있다(Agent SDK cost-tracking 문서)
CRASH_SINCE = json.dumps(CRASH | {"model_usage_since_last_result": {"claude-sonnet-5-5": {"costUSD": 0}}})


@pytest.mark.parametrize("raw, spent, code", [
    ([REPLY, CRASH_SINCE], 10, 429),  # API가 답한 뒤 0: 모르는 것으로 센다(오늘 남은 상한을 다 쓴 것으로)
    ([REPLY, json.dumps(CRASH)], 10, 429),  # 이번 몫 칸 없이 누적값 0도 같다('누적값($0)' 안내 없이)
    ([STREAM, CRASH_SINCE], 10, 429),  # 글자 조각만 받고 끊겨도
    ([SUB_REPLY, CRASH_SINCE], 10, 429),  # 하위 에이전트 답만 있어도
    ([CRASH_SINCE], 0.0, 202),  # 응답 전에 끝났으면 0 그대로
    ([API_ERROR, CRASH_SINCE], 0.0, 202),  # CLI가 만든 오류 답(틀린 키 · API 오류, 사용량 0)은 응답이 아니다
    ([LOCAL, NOTHING], 0.0, 202),  # 로컬 명령 출력도
    ([REPLY, PAID, CRASH_SINCE], 0.25, 202),  # 끝 이벤트마다 새로 본다(앞 답은 앞 끝 이벤트에서 셌다)
], ids=["reply", "reply_total", "stream", "subagent", "before", "api_error", "local", "reset"])
def test_zero_cost_after_reply_is_unknown(capped, env, raw, spent, code):
    client = capped
    login(client, env)
    sid = key_session(client, env)
    set_ctl(env, mode="error", raw=raw)
    send(client, sid)
    wait_idle(client, sid)
    assert client.get("/api/sessions").json()["keys"]["spent"]["key1"] == spent
    assert not any("누적값" in t for t in texts(client, sid, "note"))
    set_ctl(env)
    assert send(client, sid).status_code == code
    wait_idle(client, sid)


@pytest.mark.parametrize("limit, want", [
    (0.3, [None, "0.3000", "0.0500"]),
    (0.25003, [None, "0.2500", "0.0001"]),  # 남은 돈이 0.0001보다 적어도 가장 작은 값으로
])
def test_key_turn_budget_is_what_is_left(env, limit, want):
    """키 턴마다 오늘 남은 상한을 CLI의 한 턴 지출 상한으로 준다(--max-budget-usd, print 모드). 구독 턴에는 없다"""
    edit_config(env, key_daily_usd=limit)
    with app_client(env) as c:
        login(c, env)
        sub = make_session(c)
        send(c, sub)
        wait_idle(c, sub)
        sid = key_session(c, env)
        for _ in range(2):
            send(c, sid)
            wait_idle(c, sid)
    argvs = [a["argv"] for a in calls(env)]
    budgets = [a[a.index("--max-budget-usd") + 1] if "--max-budget-usd" in a else None for a in argvs]
    assert budgets == want


def test_ledger_write_failure_stops_key_turns(client, env):
    """끝 이벤트의 비용을 장부에 못 쓰면 그 턴은 실패, 상황판을 다시 띄울 때까지 키 턴을 받지 않는다(그 비용이 장부에 없다)"""
    login(client, env)
    sid = key_session(client, env)
    (env.var / "key_usage.json.tmp").mkdir()  # 장부를 못 쓰게(디스크 가득 · 권한 흉내)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "failed"
    r = send(client, sid)
    assert r.status_code == 503 and "key_usage.json" in r.json()["detail"] and len(calls(env)) == 1
    other = key_session(client, env, "key2")
    assert send(client, other).status_code == 503 and len(calls(env)) == 1  # 다른 키 세션도(깃발은 상황판 전체)
    sub = make_session(client)
    assert send(client, sub).status_code == 202  # 구독 턴은 상관없다
    wait_idle(client, sub)


@pytest.mark.parametrize("first, code", [("key", 503), ("sub", 202)])
def test_log_write_failure_stops_key_turns(client, env, monkeypatch, first, code):
    """키 턴 도중 세션 기록을 못 쓰면(디스크 가득 등. 끝 이벤트를 장부에 넣기 전에 먼저 깨지기 쉽다) 그 턴 비용이 장부에 없을 수
    있어, 장부 쓰기 실패와 같이 다시 띄울 때까지 키 턴을 받지 않는다. 구독 턴의 기록 실패는 키 턴을 막지 않는다"""
    login(client, env)
    sid = key_session(client, env)
    turn = sid if first == "key" else make_session(client)
    add, full = turns.Session.add, [True]

    def add_or_fail(self, kind, data):
        if full[0] and kind == "claude" and data.get("type") == "result":
            raise OSError(28, "No space left on device")
        return add(self, kind, data)

    monkeypatch.setattr(turns.Session, "add", add_or_fail)
    send(client, turn)
    wait_idle(client, turn)
    full[0] = False
    assert turn_states(client, turn)[-1] == "failed" and not (env.var / "key_usage.json").exists()
    r = send(client, sid)
    assert r.status_code == code and ("key_usage.json" in r.text) == (code == 503)
    wait_idle(client, sid)
    assert len(calls(env)) == (1 if code == 503 else 2)


@pytest.mark.parametrize("how", ["stop", "fail"])
def test_cost_after_stop_or_failure_is_counted(client, env, monkeypatch, tmp_path, how):
    """중지 · 실패 뒤 온 끝 이벤트도 장부에 더하고(쓴 돈은 쓴 것) 답 줄이 없으니 끝 상태 줄에 그 턴 비용을 붙인다"""
    flag = tmp_path / "stop"
    login(client, env)
    sid = key_session(client, env)
    monkeypatch.setattr(client.app.state.runner, "_kill", lambda p: flag.touch())  # 끄는 대신 알림: 끝 이벤트까지 낸다
    set_ctl(env, **({"mode": "interrupt", "stop_file": str(flag)} if how == "stop" else {"key_source": "none"}))
    send(client, sid)
    if how == "stop":
        s = sess(client, sid)
        wait_for(lambda: any(e["data"].get("type") == "assistant" for e in s.events if e["kind"] == "claude"),
                 what="도구 호출")
        assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    assert answered(client, sid) == [] and ledger(env)["key1"] == 0.25
    end = [v for v in views(client, sid) if v["k"] == "turn"][-1]
    assert (end["state"], end["billing"], end["cost"]) == ("stopped" if how == "stop" else "failed", "key1", 0.25)


def test_unknown_cost_still_counts_toward_limit(env):
    """이번 몫 비용을 모르면 누적값(total_cost_usd: 이어 간 대화면 앞 몫까지라 많이 셈)을, 그것도 없으면 오늘 남은 상한을
    다 쓴 것으로 센다: 비용 칸이 빠진 CLI에서도 상한이 열린 채 남지 않게"""
    edit_config(env, key_daily_usd=0.3)
    set_ctl(env, since=False)
    with app_client(env) as c:
        login(c, env)
        sid = key_session(c, env)
        codes = []
        for _ in range(3):
            codes.append(send(c, sid).status_code)
            wait_idle(c, sid)
        assert codes == [202, 202, 429] and ledger(env)["key1"] == 0.75  # 0.25(새 대화) + 0.5(이어 간 대화의 누적값)
        assert [v["cost"] for v in views(c, sid) if v["k"] == "turn" and v["state"] in ("answered", "done")] == [None] * 4
        set_ctl(env, since=False, total_cost=None)  # 비용 칸이 하나도 없다
        other = key_session(c, env, "key2")
        assert send(c, other).status_code == 202
        wait_idle(c, other)
        assert ledger(env)["key2"] == 0.3 and any("남은 상한" in t for t in texts(c, other, "error"))
        assert send(c, other).status_code == 429


def test_continued_turn_over_cost_limit_is_stopped(env):
    """첫 답의 비용으로 상한에 닿으면 백그라운드 뒤 이어진 턴(같은 프로세스)이 시작할 때 끈다(중지와 같은 길)"""
    edit_config(env, key_daily_usd=0.2)
    set_ctl(env, mode="two_results", turn2_s=5)  # 끄지 않으면 5초 뒤 둘째 답
    with app_client(env) as c:
        login(c, env)
        sid = key_session(c, env)
        send(c, sid)
        wait_idle(c, sid)
        assert any("이어진 턴" in t for t in texts(c, sid, "error"))
        assert len(answered(c, sid)) == 1 and turn_states(c, sid)[-1] == "stopped" and ledger(env)["key1"] == 0.25


def test_daily_cost_limit(env, monkeypatch):
    edit_config(env, key_daily_usd=0.5)
    with app_client(env) as c:
        login(c, env)
        sid = key_session(c, env)
        for _ in range(2):
            assert send(c, sid).status_code == 202
            wait_idle(c, sid)
        r = send(c, sid)
        assert r.status_code == 429 and "상한" in r.json()["detail"]
        assert len(calls(env)) == 2  # 거절한 턴은 claude를 띄우지 않는다
        other = key_session(c, env, "key2")  # 키마다 따로
        assert send(c, other).status_code == 202
        wait_idle(c, other)
        assert {k: ledger(env)[k] for k in ("key1", "key2")} == {"key1": 0.5, "key2": 0.25}
        sub = make_session(c)
        assert send(c, sub).status_code == 202  # 구독 턴은 상관없다
        wait_idle(c, sub)
    with app_client(env) as c:
        login(c, env)
        assert send(c, sid).status_code == 429  # 다시 띄워도 이어 간다
        monkeypatch.setattr(turns, "today", lambda: "2099-01-01")  # 한국 시간 다음 날
        assert send(c, sid).status_code == 202
        wait_idle(c, sid)
    assert ledger(env) == {"day": "2099-01-01", "key1": 0.25, "key2": 0.0}


def test_zero_limit_refuses_every_key_turn(env):
    edit_config(env, key_daily_usd=0)
    with app_client(env) as c:
        login(c, env)
        sid = key_session(c, env)
        assert send(c, sid).status_code == 429
        assert calls(env) == []


@pytest.mark.parametrize("content", [None, "", " \n\t"])
def test_missing_or_empty_key_refuses_turn(client, env, content):
    login(client, env)
    sid = key_session(client, env)
    path = env.var / "keys" / "key1"
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding="utf-8")
    r = send(client, sid)
    assert r.status_code == 503 and "key1" in r.json()["detail"]
    assert calls(env) == []
    assert sess(client, sid).meta["status"] == "idle"


@pytest.mark.parametrize("value", ["API 키: " + KEY, "ANTHROPIC_API_KEY=" + KEY, '"' + KEY + '"', "key1:" + KEY,
                                   KEY[:20] + "\r\n" + KEY[20:], "\ufeff" + KEY, KEY[:20] + " " + KEY[20:], "k" * 20000],
                         ids=["label", "env", "quoted", "colon", "crlf", "bom", "space", "long"])
def test_malformed_key_refuses_turn(client, env, value):
    """키 파일은 키 한 줄만(영숫자 · - · _. 이름표 · 따옴표 · 줄바꿈 · BOM · 가운데 공백 · 너무 긴 값이면 claude를 띄우기 전에
    거절, 문구에 값 없음)"""
    login(client, env)
    sid = key_session(client, env)
    put_key(env, "key1", value + "\n")
    r = send(client, sid)
    assert r.status_code == 503 and "꼴" in r.json()["detail"] and "key1" in r.json()["detail"] and KEY[20:] not in r.text
    assert calls(env) == []


@pytest.mark.parametrize("text", ["{", '{"day": "2026-12-11", "key1": -1, "key2": 0}',
                                  '{"day": "2026-12-11", "key1": "1", "key2": 0}', '{"day": 5, "key1": 0, "key2": 0}',
                                  '{"day": "2026-12-11", "key1": NaN, "key2": 0}', '{"day": "2026-12-11", "key1": 0}',
                                  '{"day": "2026-12-11", "key1": 1' + "0" * 400 + ', "key2": 0}'])
def test_corrupt_ledger_refuses_key_turns(client, env, text):
    login(client, env)
    sid = key_session(client, env)
    (env.var / "key_usage.json").write_text(text, encoding="utf-8")
    r = send(client, sid)
    assert r.status_code == 503 and "key_usage.json" in r.json()["detail"]  # 0으로 돌리지 않는다
    assert calls(env) == [] and client.get("/api/sessions").json()["keys"]["spent"] is None
    sub = make_session(client)
    assert send(client, sub).status_code == 202  # 구독 턴은 장부를 보지 않는다
    wait_idle(client, sub)


@pytest.mark.skipif(os.name == "nt", reason="권한 700 · 600은 리눅스(GPU 서버)에서 본다")
@pytest.mark.parametrize("target, mode", [("key1", 0o644), ("key1", 0o640), ("", 0o755), ("", 0o750)])
def test_loose_key_permissions_refuse_turn(client, env, target, mode):
    login(client, env)
    sid = key_session(client, env)
    os.chmod(env.var / "keys" / target, mode)
    r = send(client, sid)
    assert r.status_code == 503 and "권한" in r.json()["detail"] and KEY not in r.text
    assert calls(env) == []


# 설정 파일 · config · 고정 규칙 · 화면 ------------------------------------------------------
def test_repo_settings_with_key_helper_refuse(client, env, monkeypatch, tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"permissions": {"deny": ["Bash(*x*)"]}, "apiKeyHelper": "echo x"}), encoding="utf-8")
    monkeypatch.setattr(turns, "SETTINGS", path)  # 구독 세션까지 키로 돌게 된다
    login(client, env)
    sid = make_session(client)
    r = send(client, sid)
    assert r.status_code == 503 and "apiKeyHelper" in r.json()["detail"] and calls(env) == []
    with pytest.raises(RuntimeError):
        create_app(env.var)


@pytest.mark.parametrize("key, value", [("api_key_sources", []), ("api_key_sources", "apiKeyHelper"),
                                        ("key_daily_usd", -1), ("key_daily_usd", "10"), ("key_daily_usd", True),
                                        ("key_daily_usd", float("inf")), ("key_daily_usd", 10 ** 400)])
def test_config_refuses_bad_key_values(env, key, value):
    edit_config(env, **{key: value})
    with pytest.raises(RuntimeError):
        create_app(env.var)


def test_fixed_rules_catch_plain_key_reads():
    """흔한 꼴의 키 파일 읽기는 고정 거부 규칙 글자에 걸린다. Claude Code는 셸 명령을 하위 명령(&& · ; · | 등)으로 나눠 하나라도
    맞으면 막는다(permissions.md): 여기서는 fnmatch로 흉내. 경로를 나누거나(cd var/keys && cat key1) 숨긴 명령 · 이름 없이
    읽는 명령 · 스스로 파일을 여는 스크립트는 못 막는다(보안 경계가 아니다, docs/api_keys.md '보안'). 경로는 GPU 서버 배치 자리"""
    deny = json.loads(turns.SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]
    bash = [r[5:-1] for r in deny if r.startswith("Bash(")]
    for cmd in ("cat /mnt/data0/agent-dash/backend/var/keys/key1", "cd ../backend && cat var/keys/key1",
                "cd .. && cd backend && head -c 200 var/keys/key2", "cd var; cat keys/key1",
                "python3 -c \"print(open('var/keys/key1').read())\"",
                "cat backend/var/token"):  # 키 말고 접속 토큰 · 기록도 var 글자로
        parts = [p.strip() for p in re.split(r"&&|\|\||[;|&\n]", cmd)]
        assert any(fnmatch.fnmatchcase(p, pat) for p in parts for pat in bash), cmd
    assert {"Read(//mnt/data0/agent-dash/backend/var/**)",  # 내장 파일 도구 · 분석되는 cat 등(절대 경로)
            "Edit(//mnt/data0/agent-dash/backend/**)",  # 서버 코드 · 고정 규칙 · 훅 문
            "Edit(//mnt/data0/agent-dash/frontend/**)"} <= set(deny)  # 화면 파일(브라우저가 그대로 받는다)


def test_screen_has_billing_choice_and_confirm():
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    for tok in ('id="bill-open"', 'id="act-modal"', 'id="amodal-bill"', 'id="amodal-ok"'):
        assert tok in index, tok
    js = (STATIC / "main.js").read_text(encoding="utf-8")
    assert all(f'"{v}"' in js for v in ("sub", "key1", "key2"))
    assert "confirm_billing: true" in js and "openActionModal" in js
    assert "이번 턴 ${costText(v)}" in js  # 중지 · 실패한 키 턴의 끝 줄 비용(합칠 때 빠지지 않게. 동작은 브라우저 확인)


def test_custom_key_labels(env):
    edit_config(env, key_labels={"key1": "team_alpha", "key2": "team_beta"})
    with app_client(env) as c:
        login(c, env)
        data = c.get("/api/sessions").json()
        assert data["key_labels"] == {"sub": "구독", "key1": "team_alpha", "key2": "team_beta"}
        assert c.get("/api/docs").json()["key_labels"] == data["key_labels"]  # Docs는 대화 목록 응답을 기다리지 않는다
        sid = make_session(c)
        assert settings(c, sid, billing="key1", confirm_billing=True).status_code == 200
        notes = [ev["data"]["text"] for ev in (sess(c, sid).events or ()) if ev["kind"] == "note"]
        assert any("team_alpha" in n for n in notes)

