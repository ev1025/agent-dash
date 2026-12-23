"""입장 · 요청 검사 · 응답 머리말 · 진행 흐름 · 화면 파일 보안 검사 · JS id · node 시험(화면별 정적 시험은 test_ui_*.py)"""
import asyncio
import json
import re
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from app.api import auth_router, session_router
from app.core.security import COOKIE, Gate, Guard
from main import create_app
from conftest import (BASE, HERE, ORIGIN, app_client, login, make_session, send, sess, stream, token_of, wait_idle)
from static_text import STATIC, imports, read


def test_no_cookie_goes_to_enter(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/enter"
    assert client.get("/api/sessions").status_code == 401
    assert client.get("/static/main.js", follow_redirects=False).status_code == 303


def test_enter_wrong_then_right(client, env):
    assert client.post("/enter", json={"token": "x"}, headers=ORIGIN).status_code == 401
    login(client, env)
    assert client.get("/api/sessions").status_code == 200
    assert client.get("/").status_code == 200


def test_cookie_attributes(client, env):
    r = client.post("/enter", json={"token": token_of(env)}, headers=ORIGIN)
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "max-age=34560000" in sc  # 400일


def test_index_renews_cookie(client, env):
    """첫 화면을 열 때마다 입장 쿠키를 새로 준다: 쓰는 동안은 만료되지 않는다"""
    login(client, env)
    sc = client.get("/").headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "max-age=34560000" in sc


def test_broken_unicode_is_422_not_500(client, env):
    json_type = {**ORIGIN, "content-type": "application/json"}
    r = client.post("/enter", content=b'{"token": "\\ud800"}', headers=json_type)  # 짝 없는 서로게이트
    assert r.status_code == 422 and "ud800" not in r.text  # 보낸 값을 되돌려 주지 않는다
    login(client, env)
    sid = make_session(client)
    assert client.post(f"/api/sessions/{sid}/messages", content=b'{"text": "\\ud800"}',
                       headers=json_type).status_code == 422
    assert client.post("/api/sessions", content=b'{"name": "\\ud800"}', headers=json_type).status_code == 422


def test_large_body_refused(client, env):
    big = b'{"token": "' + b"x" * (1 << 20) + b'"}'
    r = client.post("/enter", content=big, headers={**ORIGIN, "content-type": "application/json"})
    assert r.status_code == 413  # 쿠키 없이 받는 곳도 본문을 끝까지 읽지 않는다
    login(client, env)
    sid = make_session(client)
    assert send(client, sid, "x" * 100_000).status_code == 202
    wait_idle(client, sid)
    # 올리기 경로만 50MiB(조각 5 /api/uploads · 조각 11 /api/docs/<프로젝트>/inputs · 대화 첨부 /api/sessions/<id>/attachments), 나머지는 1MiB
    over = {**ORIGIN, "content-length": str((1 << 20) + 1)}  # 길이 머리말만 크게(Guard는 머리말로 거른다)
    for path in ("/api/uploads?name=x", "/api/backgrounds?name=x", "/api/docs/p/inputs?name=a.txt&kind=source&grade=",
                 f"/api/sessions/{sid}/attachments?name=a.txt"):
        assert client.post(path, headers=over, content=b"").status_code == 400, path  # 크기 검사는 지나고 처리기가 거절
    for path in ("/api/docs/p/inputs/a.txt/delete", "/api/docs/inputs", "/api/docs/p/x/inputs", "/api/docs/p/inputsx",
                 "/api/runs"):
        assert client.post(path, headers=over, content=b"").status_code == 413, path
    huge = {**ORIGIN, "content-length": str((50 << 20) + 1)}
    assert client.post("/api/docs/p/inputs?name=a.txt&kind=source&grade=public", headers=huge, content=b"").status_code == 413


def test_wrong_token_waits_but_never_locks(client, env, monkeypatch):
    # 잠그지 않고 틀릴 때마다 짧게 늦춘다(다른 프로그램이 일부러 틀려 나를 막지 못하게)
    monkeypatch.setattr(auth_router, "ENTER_DELAY", 0.06)
    for _ in range(6):
        t = time.monotonic()
        r = client.post("/enter", json={"token": "wrong"}, headers=ORIGIN)
        assert r.status_code == 401 and time.monotonic() - t >= 0.03  # Windows 시계 눈금 약 16ms
    t = time.monotonic()
    assert client.post("/enter", json={"token": token_of(env)}, headers=ORIGIN).status_code == 200
    assert time.monotonic() - t < 0.03


def test_expired_and_forged_cookie(client):
    gate = client.app.state.gate
    expired = gate.sign(int(time.time()) - 10)
    forged = f"{int(time.time()) + 100}.deadbeef"
    for value in (expired, forged, "garbage"):
        assert client.get("/api/sessions", headers={"Cookie": f"{COOKIE}={value}"}).status_code == 401


def test_token_change_invalidates_cookie(env):
    with TestClient(create_app(env.var), base_url=BASE) as c:
        login(c, env)
        cookie = c.cookies.get(COOKIE)
        assert cookie
    (env.var / "token").write_text("new-token-value", encoding="utf-8")
    with TestClient(create_app(env.var), base_url=BASE) as c2:
        assert c2.get("/api/sessions", headers={"Cookie": f"{COOKIE}={cookie}"}).status_code == 401


def test_bad_host_rejected(client):
    assert client.get("/enter", headers={"Host": "evil.example:8000"}).status_code == 400


def test_default_hosts_are_phone_8000_and_pc_agentdash_localhost(env):
    """config에 allowed_hosts가 없으면(GPU 서버) 폰 터널 127.0.0.1:8000 · PC 자동 터널 agentdash.localhost:1025를 받는다.
    PC는 상황판 전용 이름(127.0.0.1 쿠키는 포트를 가리지 않아 PC의 다른 터널(다른 포트)에도 실려 감).
    옛 127.0.0.1:1025로 오면 GET은 새 이름의 같은 경로로 넘기며 그 자리의 옛 쿠키를 지우고, 쓰기는 400. localhost는 받지 않는다"""
    path = env.var / "config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    del cfg["allowed_hosts"]
    path.write_text(json.dumps(cfg), encoding="utf-8")
    pc = "agentdash.localhost:1025"
    with TestClient(create_app(env.var), base_url=f"http://{pc}") as c:
        r = c.post("/enter", json={"token": token_of(env)}, headers={"Origin": f"http://{pc}"})
        assert r.status_code < 400  # 새 이름에서 입장 · POST(같은 주소 Origin)
        assert c.get("/enter", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        r = c.get("/api/sessions?x=1", headers={"Host": "127.0.0.1:1025"}, follow_redirects=False)
        assert r.status_code == 308 and r.headers["location"] == f"http://{pc}/api/sessions?x=1"
        cookie = r.headers["set-cookie"]
        assert cookie.startswith("agent_dash=") and "Max-Age=0" in cookie and "Path=/" in cookie
        assert c.post("/enter", json={"token": token_of(env)},
                      headers={"Host": "127.0.0.1:1025", "Origin": "http://127.0.0.1:1025"}).status_code == 400
        assert c.get("/enter", headers={"Host": "localhost:1025"}).status_code == 400
        assert c.post("/enter", json={"token": token_of(env)}, headers={"Origin": "http://127.0.0.1:9999"}).status_code == 403


def test_old_pc_host_is_not_moved_when_config_lists_it(client, env):
    """config가 127.0.0.1:1025를 직접 받거나 새 이름을 받지 않으면 넘기지 않는다(넘긴 곳이 bad host가 되지 않게)"""
    assert client.get("/enter", headers={"Host": "127.0.0.1:1025"}, follow_redirects=False).status_code == 400

def test_relative_var_becomes_absolute(env, monkeypatch):
    """상대 경로 AGENT_DASH_VAR도 절대 경로로: claude는 작업 폴더에서 돌아 상대 경로의 턴 설정 파일을 찾지 못한다"""
    monkeypatch.chdir(env.var.parent)
    monkeypatch.setenv("AGENT_DASH_VAR", env.var.name)
    var = create_app().state.store.var
    assert var.is_absolute() and var.samefile(env.var)


def test_post_needs_same_origin(client, env):
    login(client, env)
    sid = make_session(client)
    path = f"/api/sessions/{sid}/messages"
    assert client.post(path, json={"text": "hi"}).status_code == 403
    assert client.post(path, json={"text": "hi"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/enter", json={"token": token_of(env)}).status_code == 403


def test_route_table_needs_cookie_and_origin(client, env):
    login(client, env)
    sid = make_session(client)
    cookie = {"Cookie": f"{COOKIE}={client.cookies.get(COOKIE)}"}
    client.cookies.clear()
    # app.routes에는 라우터가 묶음으로만 보여(fastapi 새 판) 등록표를 OpenAPI로 읽는다
    routes = {p: m for p, m in client.app.openapi()["paths"].items() if p.startswith("/api/")}
    assert sum(map(len, routes.values())) >= 72  # 빈 표를 돌고 통과하지 않게
    assert "/api/uploads/{name}" not in routes  # 배경 보기는 배경 저장소로(조각 34)
    # 모든 /api 경로(새 경로도 저절로)를 본다. {rid}는 규칙(조각 3) · 흐름 실행(조각 9) 둘 다: Guard가 경로 값보다 먼저 막는다
    sample = {"sid": sid, "seq": "1", "rid": "git_push", "jid": "0" * 32, "pid": "0" * 32, "project": "p", "name": "a.txt"}
    for template, methods in routes.items():
        path = re.sub(r"\{(\w+)\}", lambda m: sample.get(m[1], "a"), template)
        for method in map(str.upper, methods):
            assert client.request(method, path, headers=ORIGIN).status_code == 401, (method, path)
            if method not in ("GET", "HEAD"):
                assert client.request(method, path, headers=cookie).status_code == 403, (method, path)


def test_security_headers(client):
    r = client.get("/enter")
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert "require-trusted-types-for 'script'" in csp  # innerHTML 같은 싱크를 나중에 써도 브라우저가 막게
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"
    assert client.get("/nowhere").headers["x-content-type-options"] == "nosniff"


def test_guard_closes_websocket(env):
    passed, sent = [], []

    async def inner(scope, receive, send):
        passed.append(scope["type"])

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    guard = Guard(inner, Gate(env.var), ["127.0.0.1:8000"])
    asyncio.run(guard({"type": "websocket", "path": "/api/sessions", "headers": []}, receive, send))
    assert passed == [] and [m["type"] for m in sent] == ["websocket.close"]  # Host · Origin · 쿠키 검사를 비켜 가지 않게


def test_cache_headers(client, env):
    assert client.get("/api/sessions").headers["cache-control"] == "no-store"  # 401에도
    assert client.get("/enter").headers["cache-control"] == "no-cache"
    css = client.get("/static/main.css")
    assert css.headers["cache-control"] == "no-cache"
    assert client.get("/static/main.css", headers={"If-None-Match": css.headers["etag"]}).status_code == 304
    login(client, env)
    sid = make_session(client)
    assert client.get("/api/sessions").headers["cache-control"] == "no-store"
    assert client.get(f"/api/sessions/{sid}/events?follow=0").headers["cache-control"] == "no-store"
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/static/main.js").headers["cache-control"] == "no-cache"


def test_message_validation(client, env):
    login(client, env)
    sid = make_session(client)
    path = f"/api/sessions/{sid}/messages"
    assert client.post(path, json={"text": ""}, headers=ORIGIN).status_code == 422
    assert client.post(path, json={}, headers=ORIGIN).status_code == 422
    for text in ["\x1c", "\x1f\x1e", " \x85 ", "\ufeff"]:  # 파이썬 split은 빈칸으로 보는데 pydantic 자르기는 남기는 글자들
        assert client.post(path, json={"text": text}, headers=ORIGIN).status_code == 422, repr(text)


# 진행 흐름 --------------------------------------------------------------------
def test_stream_numbers_and_resume(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    records = [json.loads(line) for line in (sess(client, sid).dir / "log.jsonl").read_text("utf-8").splitlines()]
    assert [r["seq"] for r in records] == list(range(1, len(records) + 1))
    evs = stream(client, sid)
    assert [int(e["id"]) for e in evs] == list(range(1, len(records) + 1))  # 이 흉내는 모든 줄이 화면 모양을 낸다
    assert all(set(e["data"]) == {"seq", "t", "v"} and e["data"]["seq"] == int(e["id"]) for e in evs)
    later = stream(client, sid, "after=3")
    assert [e["id"] for e in later] == [e["id"] for e in evs[3:]]
    resumed = stream(client, sid, "", headers={"Last-Event-ID": "3"})  # 같은 EventSource가 다시 붙을 때
    assert [e["id"] for e in resumed] == [e["id"] for e in evs[3:]]
    both = stream(client, sid, "after=5", headers={"Last-Event-ID": "3"})
    assert [e["id"] for e in both] == [e["id"] for e in evs[5:]]


def test_stream_sends_views_not_raw_events(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    raw = (sess(client, sid).dir / "log.jsonl").read_text("utf-8")
    assert '"apiKeySource"' in raw and '"stream_event"' in raw  # 원본은 기록에 그대로
    body = client.get(f"/api/sessions/{sid}/events?turns=0&follow=0").text
    assert "apiKeySource" not in body and "stream_event" not in body and body.isascii()


def test_stream_window_of_recent_turns(client, env):
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    for i in range(25):
        s.add("user", {"text": f"질문{i}"})
        s.add("turn", {"state": "done"})
    evs = stream(client, sid, "")  # 기본 turns=20
    assert evs[0]["data"]["seq"] == 11 and evs[0]["data"]["v"] == [{"k": "user", "text": "질문5", "prefix_chars": 0}]
    assert len(stream(client, sid, "turns=0")) == 50
    assert stream(client, sid, "turns=3")[0]["data"]["v"][0]["text"] == "질문22"
    assert client.get(f"/api/sessions/{sid}/events?turns=-1&follow=0").status_code == 422


def test_stream_reset_when_number_is_ahead(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    n = len(sess(client, sid).events)
    assert stream(client, sid, f"after={n}") == []
    for evs in (stream(client, sid, f"after={n + 5}"), stream(client, sid, "", headers={"Last-Event-ID": str(n + 1)})):
        assert [(e["event"], e["id"]) for e in evs] == [("reset", None)]


def test_ping_is_named_event_without_id(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    monkeypatch.setattr(session_router, "PING_S", 0)
    evs = stream(client, sid)
    assert evs and evs[-1]["event"] == "ping" and evs[-1]["id"] is None


def test_broken_middle_line_keeps_numbers(env):
    with app_client(env) as c:
        login(c, env)
        sid = make_session(c)
        send(c, sid)
        wait_idle(c, sid)
    log = env.var / "sessions" / sid / "log.jsonl"
    lines = log.read_bytes().split(b"\n")[:-1]
    lines[2] = b'{"seq": 3, "kind": "claude", "da'  # 중간 줄을 직접 깸
    log.write_bytes(b"\n".join(lines) + b"\n")
    n = len(lines)
    with app_client(env) as c:
        login(c, env)
        evs = stream(c, sid)
        assert evs[2]["data"] == {"seq": 3, "t": None, "v": [{"k": "broken"}]}
        assert [int(e["id"]) for e in evs] == list(range(1, n + 1))
        send(c, sid, "다음")
        wait_idle(c, sid)
        assert json.loads(log.read_bytes().split(b"\n")[n])["seq"] == n + 1  # 다음 기록은 줄 수 + 1


def test_view_failure_becomes_broken_line(client, env):
    login(client, env)
    sid = make_session(client)
    sess(client, sid).add("user", {"text": "하나"})
    sess(client, sid).add("claude", {"type": "assistant", "message": "모양이 다름"})
    sess(client, sid).add("user", {"text": "셋"})
    evs = stream(client, sid)
    assert [e["data"]["v"] for e in evs][1:] == [[{"k": "broken"}], [{"k": "user", "text": "셋", "prefix_chars": 0}]]


def test_full_line_endpoint(client, env):
    login(client, env)
    sid = make_session(client)
    sess(client, sid).add("claude", {"type": "user", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "가" * 5000 + "\ud83d"}]}})
    r = client.get(f"/api/sessions/{sid}/events/1")
    assert r.status_code == 200 and r.json()["v"][0]["text"] == "가" * 5000 + "\ud83d"  # 자르지 않음
    assert stream(client, sid)[0]["data"]["v"][0]["size"] == 5001
    for seq in (0, 2):
        assert client.get(f"/api/sessions/{sid}/events/{seq}").status_code == 404


def test_huge_last_event_id_is_ignored(client, env):
    login(client, env)
    sid = make_session(client)
    sess(client, sid).add("note", {"text": "하나"})
    events = stream(client, sid, "turns=0", headers={"Last-Event-ID": "9" * 5000})  # int()가 4,300자리를 넘으면 예외
    assert [e["id"] for e in events] == ["1"]


# 화면 파일 ---------------------------------------------------------------------
BANNED_JS = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser",
             "createContextualFragment", "setHTMLUnsafe", "parseHTMLUnsafe", "eval(", "new Function",
             "setAttribute", "javascript:",
             # CSP가 못 막는 HTML 주입 · 페이지 이동, 이름을 숨긴 대입
             "location.assign", "location.replace", "window.open", "srcdoc", "Reflect.", "execCommand",
             "createAttribute", "setNamedItem", "Function(")


FILE_LINK = '"/api/jobs/" + encodeURIComponent(id) + "/files/" + f.path.split("/").map(encodeURIComponent).join("/")'
ZIP_LINK = '"/api/synth/runs/" + encodeURIComponent(r.id) + "/approved.zip?name=" + encodeURIComponent(name)'  # 승인 장 받기 창(조각 10 · 29)
PAGE_IMG = '"/api/jobs/" + encodeURIComponent(f.job) + "/image/" + f.path.split("/").map(encodeURIComponent).join("/")'  # 결과 장 그림(조각 22)
INPUT_LINK = '"/api/docs/" + enc(viewProject) + "/inputs/" + enc(f.name)'  # 올린 원본 받기(조각 63)
CUT_IMG = '"/api/docs/" + enc(viewProject) + "/inputs/page/" + enc(name) + "?n=" + enc(c.page)'  # 근거 자리의 쪽 그림(조각 106)
VIEW_SRC = '"/api/jobs/" + encodeURIComponent(viewJob) + "/" + kind.route + "/" + f.path.split("/").map(encodeURIComponent).join("/")'  # 결과 파일 큰 보기(조각 39)


def test_static_files_are_safe():
    # 파일 목록이 바뀌면(.mjs · .htm처럼 아래 검사를 비켜 가는 파일 포함) 여기서 멈춘다: 새 파일은 검사와 같이 넣는다
    assert {p.relative_to(STATIC).as_posix() for p in STATIC.rglob("*") if p.is_file()} == {
        "arch.js", "boot.js", "docs.css", "docs.js", "enter.html", "enter.js", "gen.js", "index.html", "inplace.js", "jobs.js", "main.css", "main.js", "md.js",
        "model.js", "pose.js", "rules.js", "runs.js", "shell.js", "slide.js", "synth.js"}
    for p in sorted(STATIC.glob("*.js")):
        src = p.read_text(encoding="utf-8")
        if p.name == "inplace.js":  # 고치는 칸(조각 63): 글자 넣기 · 문단 나누기 · 지우기 · 빈 글머리(조각 76)만, 명령 이름은 글자 그대로(insertHTML 등은 여전히 막힘)
            src = re.sub(r'document\.execCommand\("(?:insertText", false, [^;\n]+|insertParagraph"|forwardDelete"|delete"|formatBlock", false, "div"|insertUnorderedList")\);', "", src)
        for word in BANNED_JS:
            assert word not in src, (p.name, word)
        assert not re.search(r"\]\s*=(?!=)|\bopen\s*\(", src), p.name  # 계산한 이름에 대입 · window를 뺀 open(
        for use in re.findall(r"\blocation\b\s*(\S{0,5})", src):  # location은 .href 대입(아래 검사)과 .hash 읽기만
            assert use in (".href", ".hash"), (p.name, use)
        for rhs in re.findall(r"\.(?:href|src)\s*=(?!=)\s*([^;\n]*)", src):  # 같은 사이트 고정 주소: "/..."만
            if (p.name, rhs.strip()) in (("jobs.js", FILE_LINK), ("gen.js", ZIP_LINK), ("docs.js", "src"), ("docs.js", "shots[shot]"),
                                         ("jobs.js", "v.src"), ("docs.js", INPUT_LINK), ("docs.js", CUT_IMG)):  # 받기 · 그림: 고정 앞부분 + 인코딩 조각(장 그림 · 큰 보기는 PAGE_IMG로 만든 shots, 결과 파일 큰 보기는 VIEW_SRC, 아래)
                continue
            assert re.fullmatch(r"([\"'])/(?!/)[^\"'\\\s]*\1", rhs.strip()), (p.name, rhs)  # "//" · "/\" · "/<탭>/"은 남의 사이트
    jobs_js = read("jobs.js")
    assert jobs_js.count(FILE_LINK) == 1
    assert re.findall(r"(?<![.\w])src\s*=(?!=)[^;\n]*", jobs_js) == [f"src = {VIEW_SRC}"]  # .src에 넣는 src는 이것 하나
    assert re.findall(r"showFiles\((?!list)([^;\n]*)", jobs_js) == [  # 큰 보기에 띄우는 것은 위 주소로 만든 묶음만
        "views.map(jobView), at))", "group, viewAt - 1))", "group, viewAt + 1))", "group, viewAt + d)"]
    assert set(re.findall(r'route: "([^"]*)"', jobs_js)) == {"image", "video", "view"}  # 경로 칸은 적은 낱말만
    docs = read("docs.js")
    text = '"/api/docs/" + enc(viewProject) + "/view/text/" + enc(`${f.name}.txt`)'  # 자료 큰 보기(조각 63)
    assert 'const own = "/api/docs/" + enc(viewProject) + "/inputs/view/" + enc(f.name);' in docs and f"text = {text};" in docs
    assert re.findall(r"\bsrc: (\w+)", docs) == ["own", "text"] and docs.count("showFiles(") == 1
    assert docs.count(PAGE_IMG) == 1 and "/^pages\\/p-\\d+\\.png$/.test(f.path)" in docs  # 그림 경로는 장 그림 꼴만
    assert f"shots = pages.map((f) => {PAGE_IMG});" in docs  # 장 그림 · 큰 보기의 .src는 이 주소들만
    for p in sorted(STATIC.glob("*.html")):
        html = p.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html, re.I), p.name  # 인라인 스크립트
        assert not re.search(r"<style|\sstyle\s*=|\son[a-z]+\s*=|http-equiv", html, re.I), p.name  # meta refresh 이동 포함
        assert not re.search(r"https?:|//|\\", html), p.name  # 외부 주소(브라우저는 "\\host"도 //host로 읽는다)
    # import는 '/static/<있는 파일>.js'만 부른다: `import … from "…"`, 동적 import()는 그 글자거나 그 글자만 담은 같은 파일의
    # const 표(`import(PANE[want])` 꼴). 부수 import 없음, 줄 전체 주석 속 낱말은 세지 않는다. 화면별 모듈 의존은 test_ui_*.py
    for p in sorted(STATIC.glob("*.js")):
        code = re.sub(r"(?m)^\s*//.*$", "", p.read_text(encoding="utf-8"))
        specs, dyn = imports(p.name), re.findall(r"\bimport\(([^()]*)\)", code)
        assert len(re.findall(r"\bimport\b", code)) == len(specs) + len(dyn), p.name
        for arg in map(str.strip, dyn):
            if m := re.fullmatch(r"(\w+)\[\w+\]", arg):
                table = re.search(r"\bconst " + m[1] + r" = \{((?:\s*\w+: *[\"'][^\"']*[\"'],?)*)\s*\};", code)
                assert table, (p.name, arg)
                specs += re.findall(r"[\"'][^\"']*[\"']", table[1])
            else:
                specs.append(arg)
        for spec in specs:
            assert (m := re.fullmatch(r"([\"'])/static/([\w-]+\.js)\1", spec)) and (STATIC / m[2]).is_file(), (p.name, spec)
    # 계산(model.js) · 구조 표(arch.js) · 뼈대 계산(pose.js) · 마크다운(md.js)은 아무것도 불러오지 않는다
    for name in ("model.js", "arch.js", "pose.js", "md.js"):
        assert not imports(name), name
    gen = read("gen.js")
    assert "createImageBitmap" in gen and ".src" not in gen and gen.count(ZIP_LINK) == 1
    assert "document" not in read("model.js")  # 주소 · 알림 · 한도 계산은 DOM 없이
    synth = read("synth.js")
    assert "createImageBitmap" in synth and ".src" not in synth  # 그림은 fetch -> 캔버스로(요소에 주소를 넣지 않는다)
    assert "download=1" not in synth and ".href" not in synth  # [받기] 없음(조각 18)
    assert 'const pic = () => (person() ? "depth.png" : "preview.png");' in synth  # 보기 그림은 고정 두 이름
    assert "document" not in read("pose.js")  # 뼈대 계산은 DOM 없이


def test_js_ids_in_html():
    """정적 JS가 글자로 찾는 id($("…") · getElementById("…"))는 그 화면 HTML에 있다: HTML id를 바꾸고 찾는 모듈을 그대로 두면
    그 모듈이 말없이 안 그린다(node 가짜 DOM은 모르는 id도 만들어 줘서 못 잡음). enter.js는 enter.html, 나머지는 index.html"""
    html = {name: set(re.findall(r'\bid="([^"]+)"', read(name))) for name in ("index.html", "enter.html")}
    for p in sorted(STATIC.glob("*.js")):
        ids = set(re.findall(r'(?:\$|getElementById)\(\s*"([^"]+)"\s*\)', p.read_text(encoding="utf-8")))
        missing = ids - html["enter.html" if p.name == "enter.js" else "index.html"]
        assert not missing, (p.name, sorted(missing))


JS_TESTS = HERE.parents[1] / "frontend" / "tests"


def test_js_tests_are_found():
    assert list(JS_TESTS.glob("*.test.mjs"))  # 폴더가 옮겨져 아래 시험이 0개로 조용히 사라지지 않게


@pytest.mark.parametrize("name", sorted(p.name for p in JS_TESTS.glob("*.test.mjs")))
def test_js_modules_with_node(name):
    node = shutil.which("node")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout if node else ""
    major = int(m.group(1)) if (m := re.match(r"v(\d+)", version)) else 0
    if major < 22:
        pytest.skip(f"node 22 이상이 없음: PC의 frontend/ 에서 node --test tests/{name}")
    r = subprocess.run([node, "--test", str(JS_TESTS / name)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
