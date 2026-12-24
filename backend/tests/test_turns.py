"""턴 실행 · 기록 · 안전 검사 · 세션 · 동시 턴 상한 없음 · 이어받기 · 슬래시 · 화면 변환(가짜 claude)"""
import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from starlette.requests import ClientDisconnect

from app.core import config
from app.services import turn_service as turns
from main import create_app
from conftest import (ORIGIN, app_client, calls, edit_config, login, make_session, send, sess, set_ctl, settings,
                      stop, stream, texts, turn_states, views, wait_for, wait_idle)
from app.services.turn_service import FIXED_ENV, PASS_ENV, WIN_PASS_ENV, Session, proc_identity


def loaded(folder) -> list:
    s = Session(folder, {})
    s.load()
    return s.events


def end_of(c, sid) -> dict:
    return [v for v in views(c, sid) if v["k"] == "end"][-1]


DEEP = "[" * 100_000 + "]" * 100_000  # 파이썬 json이 RecursionError를 내는 깊이를 넘는 중첩


def handoff_tag(text: str) -> str:
    """이어받기 머리말의 턴마다 바뀌는 표지 값"""
    return re.match(r"\[상황판 ([0-9a-f]{8}):", text).group(1)


def handoff_body(text: str) -> str:
    tag = handoff_tag(text)
    head, tail = turns.HANDOFF_HEAD.format(tag=tag) + "\n", "\n" + turns.HANDOFF_TAIL.format(tag=tag) + "\n"
    assert text.startswith(head) and text.endswith(tail)
    return text[len(head):-len(tail)]


# 턴 1회 · 이어 가기 · 안전 ---------------------------------------------------
def test_turn_roundtrip(client, env):
    login(client, env)
    sid = make_session(client)
    assert send(client, sid).status_code == 202
    wait_idle(client, sid)
    vs = views(client, sid)
    assert vs[0] == {"k": "user", "text": "안녕?", "prefix_chars": 0}
    kinds = [v["k"] for v in vs]
    assert kinds.index("init") < kinds.index("msg") < kinds.index("delta") < kinds.index("text") < kinds.index("end")
    assert [v["text"] for v in vs if v["k"] == "text"] == ["안녕하세요"]
    states = turn_states(client, sid)
    assert states[0] == "running" and "answered" in states and states[-1] == "done"
    answered = next(v for v in vs if v["k"] == "turn" and v["state"] == "answered")
    assert answered["usage"]["claude-sonnet-5-5"]["outputTokens"] == 5
    [call] = calls(env)
    argv = call["argv"]
    assert argv[0] == "-p" and call["stdin"] == "안녕?"
    cid = argv[argv.index("--session-id") + 1]
    assert sess(client, sid).meta["claude_session_id"] == cid
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--permission-mode") + 1] == "auto"
    assert os.path.realpath(call["cwd"]) == os.path.realpath(env.work)


def test_second_turn_resumes_with_all_options(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    send(client, sid, "두 번째")
    wait_idle(client, sid)
    first, second = calls(env)
    cid = first["argv"][first["argv"].index("--session-id") + 1]
    argv = second["argv"]
    assert argv[argv.index("--resume") + 1] == cid and "--session-id" not in argv
    for flag in ("--output-format", "--verbose", "--include-partial-messages", "--model",
                 "--permission-mode", "--settings", "--append-system-prompt-file", "--strict-mcp-config"):
        assert flag in argv
    for a in (first["argv"], second["argv"]):  # 기본 host가 아니라 none(실측 20회 중 19회가 none)
        assert a[a.index("--permission-prompts") + 1] == "none"


# 조각 3에서 상황판 규칙(policy_service.py)으로 옮긴 21줄: 고정 거부 목록에 남으면 끌 수 없다
MOVED = {"Bash(*kill *)", "Bash(*git push*)", "Bash(*git clone*)", "Bash(*curl *)", "Bash(*wget *)",
         "Bash(*pip install*)", "Bash(*pip3 install*)", "Bash(*pip download*)", "Bash(*pip3 download*)",
         "Bash(*uv add *)", "Bash(*uv pip install*)", "Bash(*uv tool install*)", "Bash(*uv run --with*)", "Bash(*uvx *)",
         "Bash(*npm install*)", "Bash(*npm i *)", "Bash(*npm add *)", "Bash(*npm ci*)", "Bash(*npx *)", "Bash(*hf *)",
         "Bash(*huggingface-cli *)"}


def test_settings_file_parses(client, env):
    """claude가 받은 턴 설정 파일(calls.jsonl): 저장소 설정 + 훅 항목. 깨지면 막는 규칙이 통째로 빠진다(실측 C16)"""
    assert turns.check_settings() is None
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    [call] = calls(env)
    s = call["settings"]
    assert s["permissions"]["deny"] == client.app.state.policy.deny_rules()  # 저장소 자리를 실제 자리로 바꾼 목록(test_gate.py)
    deny = json.loads(turns.SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert len(deny) == len(set(deny)) == 83 and not set(deny) & MOVED  # 조각 7: 흐름 지침 1줄 + GPU 0 고정 풀기 3줄 + 셸로 흐름 규칙 · 지침 2줄, 조각 11: 흐름 지침(*.md) 1줄
    assert "Edit(//mnt/data0/agent-dash/tools/**)" in deny  # 작업 실행기가 돌리는 도구(조각 5)
    assert {"Edit(//mnt/data0/agent-dash/ext/**)", "Bash(*rm *agent-dash/ext*)",
            "Bash(*mv *agent-dash/ext*)"} <= set(deny)  # 3D 엔진 외부 자료(Blender · 인체 모델, 조각 6-2, 저장소 안 ext/), 조각 108: 화면 폴더 frontend 고치기 1줄
    # 상황판 프로세스 안에서 도는 흐름 파일(조각 9)
    assert {"Edit(//mnt/data0/agent-dash/workflows/**/*.py)", "Bash(*workflows/*graph.py*)"} <= set(deny)
    # 3D 미리보기 도구가 미리보기마다 실행하는 기존 코드 두 파일(조각 6, 저장소에 없는 별도 코드)
    assert {"Edit(//mnt/data0/legacy_gen/src/mann3d.py)",
            "Edit(//mnt/data0/legacy_gen/src/mk_jobs.py)"} <= set(deny)
    # 셸로 고치면 바로 듣는 상황판 파일(hook_gate.py는 도구 호출마다 실행된다)
    assert {"Bash(*claude_settings*)", "Bash(*session_rules*)", "Bash(*hook_gate*)", "Bash(*pkill *)"} <= set(deny)
    assert {"RemoteTrigger", "CronCreate", "ScheduleWakeup", "Workflow", "PublishPlugin", "PushNotification",
            "SendMessage", "ShareOnboardingGuide"} <= set(deny)  # 상황판 밖에서 사용량을 쓰거나 밖으로 보내는 도구
    assert "Monitor" in deny  # command를 Bash와 같은 셸로 돌리지만 상황판 규칙(Bash만 봄)을 거치지 않는다
    assert "fable" not in s["availableModels"] and s["disableAllHooks"] is False
    [entry] = s["hooks"]["PreToolUse"]
    [hook] = entry["hooks"]
    assert (entry["matcher"], hook["type"], hook["timeout"], hook["onFailure"]) == ("*", "command", 5, "block")
    argv = call["argv"]
    token = re.fullmatch(r"settings-([0-9a-f]{16})\.json", os.path.basename(argv[argv.index("--settings") + 1]))[1]
    assert hook["command"].endswith(f" {token} || exit 2") and " -I -S " in hook["command"]
    assert "hook_gate.py" in hook["command"]
    rules = turns.RULES.read_text(encoding="utf-8")
    assert "2>&1 < /dev/null &" in rules and "run_in_background" in rules and "nvidia-smi" in rules
    assert "우회하지 말고" in rules and "plan 모드면 계획 전문" in rules and "상황판 규칙" in rules


@pytest.mark.parametrize("name, content", [
    ("SETTINGS", "{"), ("SETTINGS", "[]"), ("SETTINGS", '{"permissions": "x"}'),
    ("SETTINGS", '{"permissions": {"deny": []}}'), ("SETTINGS", '{"permissions": {"deny": ["Bash(*x*)", 5]}}'),
    ("SETTINGS", None), ("RULES", None),
    ("SETTINGS", '{"permissions": {"deny": ["Bash(*x*)"]}, "hooks": {}}'),  # 두 칸은 상황판만 쓴다(조각 3)
    ("SETTINGS", '{"permissions": {"deny": ["Bash(*x*)"]}, "disableAllHooks": true}'),
])
def test_bad_claude_settings_refuse_turn(client, env, monkeypatch, tmp_path, name, content):
    path = tmp_path / "bad"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(turns, name, path)  # 깨진 --settings는 claude가 경고 없이 빼고 돈다(실측 C16)
    login(client, env)
    sid = make_session(client)
    r = send(client, sid)
    assert r.status_code == 503 and calls(env) == []
    with pytest.raises(RuntimeError):  # 서비스도 뜨지 않는다
        create_app(env.var)


def test_child_env_is_allowlist_only(client, env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    monkeypatch.setenv("SOME_SECRET", "x")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    child = calls(env)[0]["env"]
    assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "SOME_SECRET"} & set(child)
    assert {k: child.get(k) for k in FIXED_ENV} == {  # 값을 글자 그대로 고정한다(GPU 0 · 내려받기 금지)
        "CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": "0", "DISABLE_AUTOUPDATER": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "HF_HUB_OFFLINE": "1",
        "HF_TOKEN_PATH": "/dev/null"}
    assert set(child) <= set(PASS_ENV) | set(WIN_PASS_ENV) | set(FIXED_ENV)


def test_one_turn_at_a_time_and_stop(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    s = sess(client, sid)
    cid = s.meta["claude_session_id"]
    set_ctl(env, mode="hang")  # 시작 이벤트 전에 멈춰 있는 claude
    assert send(client, sid).status_code == 202
    assert send(client, sid, "또").status_code == 409
    wait_for(lambda: s.proc is not None, what="claude 실행")
    assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    states = turn_states(client, sid)
    assert "stopping" in states and states[-1] == "stopped"
    assert s.meta["claude_session_id"] == cid  # 멈춘 것은 대화를 잃은 것이 아니다
    assert stop(client, sid).status_code == 409


@pytest.mark.parametrize("rc", [1, 0])  # 없는 대화를 --resume할 때의 종료 코드는 미실측
def test_lost_conversation_starts_new_one(client, env, rc):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    s = sess(client, sid)
    old = s.meta["claude_session_id"]
    set_ctl(env, mode="resume_missing", rc=rc)
    send(client, sid, "이어서")
    wait_idle(client, sid)
    assert s.meta["claude_session_id"] is None and turn_states(client, sid)[-1] == "failed"
    [lost] = [v for v in views(client, sid) if v["k"] == "error" and "새 대화" in v["text"]]
    assert old in lost["text"] and lost["action"] == "handoff"  # 지운 ID를 남기고 [이어받기]를 낸다
    set_ctl(env)
    send(client, sid, "다시")
    wait_idle(client, sid)
    argv = calls(env)[-1]["argv"]
    assert "--resume" not in argv and s.meta["claude_session_id"] == argv[argv.index("--session-id") + 1]


def test_recording_failure_kills_claude(client, env, monkeypatch):
    set_ctl(env, mode="linger", linger_s=30)
    login(client, env)
    sid = make_session(client)
    s, runner = sess(client, sid), client.app.state.runner
    killed, add = [], s.add

    def slow_kill(p):  # 리눅스에서 SIGINT를 받고 끝날 때까지 걸리는 시간을 흉내 낸다
        killed.append(p)
        threading.Timer(1, p.terminate).start()

    def failing_add(kind, data):
        if kind == "claude":
            raise OSError("디스크가 가득 참")
        add(kind, data)

    monkeypatch.setattr(runner, "_kill", slow_kill)
    monkeypatch.setattr(s, "add", failing_add)
    send(client, sid)
    wait_idle(client, sid, timeout=10)
    assert killed and killed[0].poll() is not None  # 끝나기 전에 idle이 되면 같은 대화를 잇는 claude가 겹친다
    assert any("상황판 오류" in t for t in texts(client, sid, "error"))
    assert turn_states(client, sid)[-1] == "failed"


def test_record_failure_on_start_leaves_session_usable(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    add = s.add

    def failing_add(kind, data):
        if kind == "user":
            raise OSError("디스크가 가득 참")
        add(kind, data)

    monkeypatch.setattr(s, "add", failing_add)
    with pytest.raises(OSError):
        send(client, sid)
    assert s.meta["status"] == "idle"
    monkeypatch.setattr(s, "add", add)
    assert send(client, sid).status_code == 202
    wait_idle(client, sid)


def test_stop_kills_even_if_recording_fails(client, env, monkeypatch):
    set_ctl(env, mode="hang")
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    send(client, sid)
    wait_for(lambda: s.proc is not None, what="claude 실행")
    proc, add = s.proc, s.add

    def failing_add(kind, data):
        if kind == "turn" and data.get("state") == "stopping":
            raise OSError("디스크가 가득 참")
        add(kind, data)

    monkeypatch.setattr(s, "add", failing_add)
    with pytest.raises(OSError):
        stop(client, sid)
    assert proc.wait(10) is not None  # 기록이 실패해도 끄는 신호는 갔다
    wait_idle(client, sid)


def test_partial_write_is_rolled_back(tmp_path, monkeypatch):
    s = Session(tmp_path, {})
    s.add("user", {"text": "하나"})
    real_open = open

    class HalfWrite:  # 디스크가 차서 줄 중간까지만 쓰고 실패하는 파일
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, data):
            self.f.write(data[: len(data) // 2])
            raise OSError("디스크가 가득 참")

        def __getattr__(self, name):
            return getattr(self.f, name)

    monkeypatch.setattr(turns, "open", lambda *a, **k: HalfWrite(real_open(*a, **k)), raising=False)
    with pytest.raises(OSError):
        s.add("user", {"text": "둘"})
    monkeypatch.undo()
    s.add("user", {"text": "셋"})
    assert [e["data"]["text"] for e in loaded(tmp_path)] == ["하나", "셋"]


def test_running_state_is_saved_at_start(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    runner, s = client.app.state.runner, sess(client, sid)
    monkeypatch.setattr(runner, "_run", lambda s, text: None)  # claude를 띄우기 전에 상황판이 죽은 것처럼
    assert runner.start(s, "x") is None
    assert json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))["status"] == "running"


def test_stop_right_after_turn_end_is_refused(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    add = s.add

    def slow_end(kind, data):
        add(kind, data)
        if kind == "turn" and data.get("state") == "done":
            time.sleep(1)  # 끝 상태를 적은 뒤 idle이 되기 전의 틈을 넓힌다

    monkeypatch.setattr(s, "add", slow_end)
    send(client, sid)
    wait_for(lambda: any(e["data"].get("state") == "done" for e in s.events if e["kind"] == "turn"), what="끝 상태")
    assert stop(client, sid).status_code == 409
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "done"


def test_stopping_is_recorded_before_the_end_state(client, env, monkeypatch):
    set_ctl(env, mode="hang")
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    send(client, sid)
    wait_for(lambda: s.proc is not None, what="claude 실행")
    add = s.add

    def slow_stopping(kind, data):  # '중지 중' 기록이 늦는 사이 꺼진 프로세스의 끝 상태가 먼저 적히는 경우
        if kind == "turn" and data.get("state") == "stopping":
            time.sleep(0.5)
        add(kind, data)

    monkeypatch.setattr(s, "add", slow_stopping)
    assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    assert turn_states(client, sid) == ["running", "stopping", "stopped"]


@pytest.mark.parametrize("sigint", [False, pytest.param(True, marks=pytest.mark.skipif(
    os.name == "nt", reason="윈도우에는 SIGINT 보내기가 없다(GPU 서버에서 돈다)"))])
def test_stop_after_start_keeps_stopping_label(client, env, monkeypatch, tmp_path, sigint):
    flag = tmp_path / "stop"
    set_ctl(env, mode="interrupt", stop_file=str(flag))
    login(client, env)
    sid = make_session(client)
    s = sess(client, sid)
    if not sigint:  # 윈도우: 끄는 대신 가짜에게 중지를 알린다(SIGINT를 받은 claude처럼 끝까지 낸다)
        monkeypatch.setattr(client.app.state.runner, "_kill", lambda p: flag.touch())
    send(client, sid)
    wait_for(lambda: any(e["data"].get("type") == "assistant" for e in s.events if e["kind"] == "claude"),
             what="도구 호출")
    assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    assert turn_states(client, sid) == ["running", "stopping", "stopped"]  # 중지 뒤 온 오류 result에 '답 완료'가 끼지 않는다
    assert end_of(client, sid)["errors"][0].startswith("[ede_diagnostic]")


def test_background_timer_keeps_stopping_label(client, env, monkeypatch):
    set_ctl(env, mode="linger", linger_s=30)
    login(client, env)
    sid = make_session(client)
    s, runner = sess(client, sid), client.app.state.runner
    monkeypatch.setitem(runner.cfg, "background_after_s", 1.0)
    monkeypatch.setattr(runner, "_kill", lambda p: threading.Timer(2, p.terminate).start())  # 대기 판정 뒤에야 꺼진다
    send(client, sid)
    wait_for(lambda: any(e["data"].get("state") == "answered" for e in s.events if e["kind"] == "turn"), what="답")
    assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    assert turn_states(client, sid) == ["running", "answered", "stopping", "stopped"]


def test_stop_during_failure_cleanup_is_refused(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    s, runner = sess(client, sid), client.app.state.runner
    add, answers = s.add, []

    def flaky(kind, data):
        if kind == "claude" and data.get("type") == "result":
            raise OSError("디스크가 가득 참")  # 실행기가 claude를 끄고 실패로 끝낸다
        add(kind, data)
        if kind == "turn" and data.get("state") == "failed":
            answers.append(runner.stop(s))  # 실패를 적은 직후 들어온 중지

    monkeypatch.setattr(s, "add", flaky)
    send(client, sid)
    wait_idle(client, sid)
    assert answers == [False] and turn_states(client, sid) == ["running", "failed"]


@pytest.mark.parametrize("mode, word", [("api_key", "인증 출처"), ("wrong_mode", "권한 모드"), ("fable", "모델"),
                                        ("no_init", "시작 이벤트"), ("bad_sid", "대화 ID")])
def test_unexpected_init_stops_turn(client, env, mode, word):
    set_ctl(env, mode=mode)
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert any(word in t for t in texts(client, sid, "error"))
    assert turn_states(client, sid)[-1] == "failed"
    assert sess(client, sid).meta["claude_session_id"] is None


@pytest.mark.parametrize("ctl", [{"mode": "api_key"},  # 대화는 열렸지만 시작 이벤트 검사에 걸린다
                                 {"mode": "no_init", "delay_s": 0.5}])  # 시작 이벤트 없는 출력에 끈 턴(끌 때 살아 있게)
def test_failed_check_on_resume_keeps_conversation(client, env, ctl):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    s = sess(client, sid)
    cid = s.meta["claude_session_id"]
    set_ctl(env, **ctl)
    send(client, sid, "이어서")
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "failed"
    assert s.meta["claude_session_id"] == cid  # 검사에 걸린 것은 대화를 잃은 것이 아니다
    assert not any("새 대화" in t for t in texts(client, sid, "error"))


@pytest.mark.parametrize("ctl, warned", [({"mode": "fable_sub"}, True),
                                         ({"old_fable": True}, False)])  # 누적(modelUsage)에만 있으면 앞 턴 것
def test_fable_in_usage_warns(client, env, ctl, warned):
    set_ctl(env, **ctl)
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert any("Fable" in t for t in texts(client, sid, "error")) is warned


def test_usage_is_this_turn_only(client, env):
    login(client, env)
    sid = make_session(client)
    for text in ("하나", "둘"):
        send(client, sid, text)
        wait_idle(client, sid)
    set_ctl(env, since=False)  # 이번 몫 칸이 없으면 누적 칸
    send(client, sid, "셋")
    wait_idle(client, sid)
    answered = [v for v in views(client, sid) if v["k"] == "turn" and v["state"] == "answered"]
    assert [a["usage"]["claude-sonnet-5-5"]["outputTokens"] for a in answered] == [5, 5, 10]


def test_error_exit_marks_failed_with_stderr(client, env):
    set_ctl(env, mode="error")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert any("boom" in t for t in texts(client, sid, "stderr"))
    assert turn_states(client, sid)[-1] == "failed"


def test_lone_surrogate_does_not_break_turn(client, env):
    set_ctl(env, mode="surrogate")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "done"


def test_deeply_nested_output_line_is_kept_as_text(client, env):
    set_ctl(env, raw=[DEEP])
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "done"
    assert texts(client, sid, "stderr") == ["[" * 2000]  # 읽지 못한 출력 줄과 같은 길(앞 2000자)


def test_subagent_result_is_not_counted(client, env):
    sub = {"type": "result", "subtype": "success", "is_error": False, "result": "하위 끝", "parent_tool_use_id": "toolu_1"}
    set_ctl(env, raw=[json.dumps(sub)])
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid).count("answered") == 1


def test_background_wait_state(client, env):
    set_ctl(env, mode="linger", linger_s=2)
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    states = turn_states(client, sid)
    assert "background" in states and states[-1] == "done"


@pytest.mark.parametrize("ctl, word", [({"logged_in": False}, "로그인"), ({"auth_method": "console"}, "구독")])
def test_refused_without_subscription_login(client, env, ctl, word):
    set_ctl(env, **ctl)
    login(client, env)
    sid = make_session(client)
    r = send(client, sid)
    assert r.status_code == 503 and word in r.json()["detail"]
    assert calls(env) == []
    assert client.get("/api/sessions").json()["login"]["ok"] is False


def test_unreadable_auth_status_is_not_logged_in(client, env):
    set_ctl(env, auth_raw=DEEP)
    login(client, env)
    r = client.get("/api/sessions")
    assert r.status_code == 200 and r.json()["login"]["ok"] is False


def test_logout_during_turn(client, env):
    set_ctl(env, mode="logout_mid")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "failed"
    assert end_of(client, sid)["login"] is True
    set_ctl(env, logged_in=False)
    assert send(client, sid, "다시").status_code == 503


def test_limit_turn(client, env):
    set_ctl(env, mode="limit")
    login(client, env)
    sid = make_session(client, model="opus")
    send(client, sid)
    wait_idle(client, sid)
    end = end_of(client, sid)
    assert end["limit"] == "opus" and end["error"] is True and turn_states(client, sid)[-1] == "failed"


def test_unregistered_work_dir_refused(client, env, tmp_path):
    login(client, env)
    sid = make_session(client)
    sess(client, sid).set(work_dir=str(tmp_path / "elsewhere"))
    assert send(client, sid).status_code == 400
    assert calls(env) == []


def test_new_session_work_dir_must_match_config_exactly(client, env):
    login(client, env)
    for odd in (str(env.work) + os.sep, str(env.work) + os.sep + "."):  # 풀면 같은 폴더여도 적힌 글자 그대로만
        assert client.post("/api/sessions", json={"work_dir": odd}, headers=ORIGIN).status_code == 400


def test_restart_marks_interrupted(env):
    with app_client(env) as c:
        login(c, env)
        a, b, idle, archived = (make_session(c) for _ in range(4))
        for sid in (a, b):
            sess(c, sid).set(status="running")
        sess(c, archived).add("note", {"text": "기록"})
        settings(c, archived, archived=True)
    with app_client(env) as c:
        login(c, env)
        data = c.get("/api/sessions").json()
        assert "running" not in data  # 동시 턴 칸 없음
        assert sess(c, idle).events is None and sess(c, archived).events is None  # 뜰 때 기록을 읽지 않음
        for sid in (a, b):
            assert sess(c, sid).meta["status"] == "idle"
            assert turn_states(c, sid)[-1] == "interrupted"


@pytest.mark.skipif(not os.path.exists("/proc/self/stat"), reason="리눅스 /proc가 있어야 함(GPU 서버에서 돈다)")
def test_identity_right_after_start():
    """막 띄운 프로세스의 명령줄은 잠깐 빈 값이다. 빈 채로 적으면 재시작 때 남은 프로세스를 못 끈다"""
    for _ in range(100):
        p = subprocess.Popen(["sleep", "30"])
        try:
            assert proc_identity(p.pid)[1] == "sleep\0" + "30\0"
        finally:
            p.kill()
            p.wait()
    p = subprocess.Popen(["true"])  # 끝난 프로세스(Z)는 빈 값 그대로 돌려준다
    os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)
    assert proc_identity(p.pid)[1] == ""
    p.wait()


@pytest.mark.skipif(not os.path.exists("/proc/self/stat"), reason="리눅스 /proc가 있어야 함(GPU 서버에서 돈다)")
def test_restart_kills_only_own_leftover(env):
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    own, other = subprocess.Popen(sleeper), subprocess.Popen(sleeper)
    try:
        with app_client(env) as c:
            login(c, env)
            sids = [make_session(c), make_session(c)]
            for sid, proc, cmd in zip(sids, (own, other), (None, "다른 명령줄")):
                start, real_cmd = proc_identity(proc.pid)
                sess(c, sid).set(status="running", pid=proc.pid, pid_start=start, pid_cmd=cmd or real_cmd)
        with app_client(env):
            pass
        assert own.wait(5) is not None
        assert other.poll() is None
    finally:
        own.kill()
        other.kill()


def test_cut_last_line_is_dropped(tmp_path):
    (tmp_path / "log.jsonl").write_bytes(b'{"seq": 1, "t": "x", "kind": "user", "data": {}}\n{"seq": 2, "t"')
    Session(tmp_path, {}).add("user", {"text": "다음"})
    assert [e["seq"] for e in loaded(tmp_path)] == [1, 2]


def test_deeply_nested_log_line_is_broken(tmp_path):
    (tmp_path / "log.jsonl").write_text('{"seq": 1, "t": "x", "kind": "user", "data": {"text": "a"}}\n' + DEEP + "\n",
                                        encoding="utf-8")
    assert [e["kind"] for e in loaded(tmp_path)] == ["user", "broken"]


@pytest.mark.parametrize("key, value", [
    ("model", "fable"), ("permission_mode", "bypassPermissions"),
    ("work_dirs", "work"),  # 목록 대신 문자열: 첫 글자가 작업 폴더가 된다
    ("work_dirs", ["상대/경로"]), ("allowed_hosts", "127.0.0.1:8000"), ("claude_cmd", []),
    ("background_after_s", "5"),
])
def test_config_refuses_unsafe_values(env, key, value, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # 상대 경로가 받아들여져도 프로젝트 폴더에 만들지 않게
    edit_config(env, **{key: value})
    with pytest.raises(RuntimeError):
        create_app(env.var)


# 세션 ----------------------------------------------------------------------
def test_create_defaults_and_list(client, env, tmp_path):
    login(client, env)
    r = client.post("/api/sessions", json={}, headers=ORIGIN)
    assert r.status_code == 201
    first = r.json()
    assert {k: first[k] for k in ("model", "permission_mode", "work_dir", "name", "status", "archived", "handoff",
                                  "has_conversation")} == {
        "model": "sonnet", "permission_mode": "auto", "work_dir": str(env.work), "name": "", "status": "idle",
        "archived": False, "handoff": False, "has_conversation": False}
    assert {"id", "pid", "slash", "created", "updated"} <= set(first)
    for bad in ({"model": "unknown-model"}, {"permission_mode": "bypassPermissions"}, {"name": "가" * 61}):
        assert client.post("/api/sessions", json=bad, headers=ORIGIN).status_code == 422
    assert client.post("/api/sessions", json={"work_dir": str(tmp_path / "x")}, headers=ORIGIN).status_code == 400
    second = make_session(client, name="둘째")
    send(client, first["id"])
    wait_idle(client, first["id"])
    data = client.get("/api/sessions").json()
    assert [s["id"] for s in data["sessions"]] == [first["id"], second]  # 마지막 턴 시작이 최근인 순
    assert data["work_dirs"] == [str(env.work)] and data["broken"] == []
    assert data["sessions"][0]["has_conversation"] is True and "today" not in data


def test_fable_is_a_choice_for_user_sessions_only(client, env):
    """사용자가 만드는 세션은 Fable도 고른다.
    고른 세션은 Fable 경고를 내지 않는다. 흐름 세션(오케스트레이션)은 Sonnet · Opus만"""
    login(client, env)
    sid = make_session(client, model="fable")
    send(client, sid)
    wait_idle(client, sid)
    argv = calls(env)[0]["argv"]
    assert argv[argv.index("--model") + 1] == "fable" and turn_states(client, sid)[-1] == "done"
    assert not any("Fable" in t for t in texts(client, sid, "error"))
    other = make_session(client)
    assert client.post(f"/api/sessions/{other}", json={"model": "fable"}, headers=ORIGIN).status_code == 200
    assert sess(client, other).meta["model"] == "fable"
    s = sess(client, sid)
    s.meta["flow"] = "0" * 32  # 흐름 세션이면
    assert client.app.state.runner.check_meta(s.meta) == "저장된 모델이 허용 밖입니다(흐름 세션은 sonnet · opus만)"


def test_opus_session_runs_opus(client, env):
    login(client, env)
    sid = make_session(client, model="opus")
    send(client, sid)
    wait_idle(client, sid)
    argv = calls(env)[0]["argv"]
    assert argv[argv.index("--model") + 1] == "opus" and turn_states(client, sid)[-1] == "done"
    assert "opus" in next(v for v in views(client, sid) if v["k"] == "init")["model"]


@pytest.mark.parametrize("bad", ["..", "%2e%2e%2f", "A" * 32, "0" * 32])
def test_unknown_session_ids_are_404(client, env, tmp_path, bad):
    login(client, env)
    make_session(client)
    before = sorted(map(str, tmp_path.rglob("*")))
    for method, path in [("post", f"/api/sessions/{bad}/messages"), ("post", f"/api/sessions/{bad}/stop"),
                         ("post", f"/api/sessions/{bad}"), ("get", f"/api/sessions/{bad}/events?follow=0"),
                         ("get", f"/api/sessions/{bad}/events/1")]:
        kw = {"headers": ORIGIN, "json": {"text": "x"}} if method == "post" else {}
        assert getattr(client, method)(path, **kw).status_code == 404, path
    assert sorted(map(str, tmp_path.rglob("*"))) == before  # 어디에도 아무것도 생기지 않는다


def test_two_sessions_are_isolated(env, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    edit_config(env, work_dirs=[str(env.work), str(other)])
    set_ctl(env, mode="echo")
    with app_client(env) as c:
        login(c, env)
        a = make_session(c, model="opus")
        b = make_session(c, work_dir=str(other))
        assert send(c, a, "에이").status_code == 202 and send(c, b, "비").status_code == 202  # 동시에
        wait_idle(c, a)
        wait_idle(c, b)
        by_stdin = {call["stdin"]: call for call in calls(env)}
        ca, cb = by_stdin["에이"], by_stdin["비"]
        assert os.path.realpath(ca["cwd"]) == os.path.realpath(env.work)
        assert os.path.realpath(cb["cwd"]) == os.path.realpath(other)
        assert ca["argv"][ca["argv"].index("--model") + 1] == "opus"
        assert cb["argv"][cb["argv"].index("--model") + 1] == "sonnet"
        assert sess(c, a).meta["claude_session_id"] != sess(c, b).meta["claude_session_id"]
        assert texts(c, a, "text") == ["에이"] and texts(c, b, "text") == ["비"]
        assert texts(c, a, "user") == ["에이"] and texts(c, b, "user") == ["비"]


def test_settings_apply_next_turn_and_busy_is_refused(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    cid = sess(client, sid).meta["claude_session_id"]
    r = settings(client, sid, model="opus", name="이름")
    assert r.status_code == 200 and r.json()["model"] == "opus" and r.json()["name"] == "이름"
    send(client, sid, "다음")
    wait_idle(client, sid)
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("--resume") + 1] == cid and argv[argv.index("--model") + 1] == "opus"
    assert turn_states(client, sid)[-1] == "done"
    set_ctl(env, mode="hang")
    send(client, sid, "멈춤")
    for body in ({"name": "새 이름"}, {"model": "sonnet"}, {"archived": True}, {"handoff": True}):
        assert settings(client, sid, **body).status_code == 409, body
    assert sess(client, sid).meta["name"] == "이름"
    wait_for(lambda: sess(client, sid).proc is not None, what="claude 실행")
    stop(client, sid)
    wait_idle(client, sid)


def test_archive_and_empty_name(client, env):
    login(client, env)
    sid = make_session(client)
    assert settings(client, sid, archived=True).json()["archived"] is True
    assert send(client, sid).status_code == 409
    assert settings(client, sid, archived=False).status_code == 200
    assert send(client, sid, "가" * 40 + "\n둘째 줄").status_code == 202
    wait_idle(client, sid)
    assert sess(client, sid).meta["name"] == "가" * 30
    named = make_session(client, name="고정")
    send(client, named, "다른 글")
    wait_idle(client, named)
    assert sess(client, named).meta["name"] == "고정"


def test_piece1_session_folder_is_read(env):
    folder = env.var / "sessions" / ("a" * 32)
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({
        "id": "a" * 32, "created": "2026-12-09T00:00:00+00:00", "claude_session_id": None, "status": "idle",
        "work_dir": str(env.work), "model": "sonnet", "permission_mode": "auto"}), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        [s] = c.get("/api/sessions").json()["sessions"]
        assert (s["id"], s["name"], s["archived"], s["handoff"]) == ("a" * 32, "기본", False, False)
        assert send(c, s["id"]).status_code == 202
        wait_idle(c, s["id"])


def test_config_change_only_affects_new_sessions(env, tmp_path):
    with app_client(env) as c:
        login(c, env)
        sid = make_session(c)
        send(c, sid)
        wait_idle(c, sid)
        cid = sess(c, sid).meta["claude_session_id"]
    other = tmp_path / "other"
    edit_config(env, work_dirs=[str(other), str(env.work)], model="opus", permission_mode="plan")
    with app_client(env) as c:
        login(c, env)
        m = sess(c, sid).meta
        assert (m["model"], m["permission_mode"], m["work_dir"], m["claude_session_id"]) == (
            "sonnet", "auto", str(env.work), cid)
        new = c.post("/api/sessions", json={}, headers=ORIGIN).json()
        assert (new["model"], new["permission_mode"], new["work_dir"]) == ("opus", "plan", str(other))


@pytest.mark.parametrize("text", ["{", DEEP])
def test_broken_meta_is_skipped(env, text):
    with app_client(env) as c:
        login(c, env)
        good, bad = make_session(c), make_session(c)
    (env.var / "sessions" / bad / "meta.json").write_text(text, encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        data = c.get("/api/sessions").json()
        assert data["broken"] == [bad] and [s["id"] for s in data["sessions"]] == [good]
        assert send(c, good).status_code == 202
        wait_idle(c, good)
        assert send(c, bad).status_code == 404


@pytest.mark.parametrize("key, value", [("updated", 5), ("name", ["x"]), ("status", None), ("archived", "no"),
                                        ("pid", "123"), ("pid", True), ("slash", "review"), ("slash", [1])])
def test_meta_with_wrong_types_is_broken(env, key, value):
    with app_client(env) as c:
        login(c, env)
        good, bad = make_session(c), make_session(c)
    path = env.var / "sessions" / bad / "meta.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {key: value}), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        r = c.get("/api/sessions")  # 손으로 고친 칸 하나 때문에 목록 정렬 · 표시가 500이 되지 않게
        assert r.status_code == 200 and r.json()["broken"] == [bad]
        assert [s["id"] for s in r.json()["sessions"]] == [good]


def test_meta_without_created_is_read(env):
    with app_client(env) as c:
        login(c, env)
        good, old = make_session(c), make_session(c)
    path = env.var / "sessions" / old / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    del meta["created"], meta["updated"]
    path.write_text(json.dumps(meta), encoding="utf-8")
    with app_client(env) as c:  # 빠진 칸 하나 때문에 상황판 전체가 뜨지 못하면 안 된다
        login(c, env)
        data = c.get("/api/sessions").json()
        assert data["broken"] == [] and {s["id"] for s in data["sessions"]} == {good, old}
        assert [(s["created"], s["updated"]) for s in data["sessions"] if s["id"] == old] == [(None, None)]
        assert send(c, old).status_code == 202
        wait_idle(c, old)


@pytest.mark.parametrize("key, value", [("model", "unknown-model"), ("permission_mode", "bypassPermissions"),
                                        ("claude_session_id", "--settings=x")])
def test_tampered_meta_is_refused(env, key, value):
    with app_client(env) as c:
        login(c, env)
        sid = make_session(c)
    path = env.var / "sessions" / sid / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8")) | {key: value}
    path.write_text(json.dumps(meta), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        assert send(c, sid).status_code == 400
        assert calls(env) == []


def test_meta_set_is_thread_safe(tmp_path):
    s = Session(tmp_path, {"id": "x"})
    errors = []

    def work(n):
        try:
            for i in range(200):
                s.set(**{f"k{n}": i, "name": f"가{n}-{i}\ud83d"})  # 짝 없는 서로게이트도 ASCII로 적힌다
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    raw = (tmp_path / "meta.json").read_bytes()
    assert raw.isascii() and json.loads(raw)["k0"] == 199 and json.loads(raw)["k1"] == 199


# 동시 턴 · 하루 상한 없음 ---------------------------------------------------
def test_no_concurrent_turn_cap(client, env):
    """여러 세션이 함께 돈다(동시 턴 상한 없음). 한 세션 안에서만 턴 1개"""
    login(client, env)
    ids = [make_session(client) for _ in range(4)]
    set_ctl(env, mode="hang")
    for sid in ids:
        assert send(client, sid).status_code == 202
    assert send(client, ids[0], "또").status_code == 409
    assert "running" not in client.get("/api/sessions").json()
    for sid in ids:
        wait_for(lambda: sess(client, sid).proc is not None, what="claude 실행")
        stop(client, sid)
        wait_idle(client, sid)


def test_failed_starts_do_not_leave_session_running(client, env, monkeypatch):
    login(client, env)
    a, b = make_session(client), make_session(client)
    s = sess(client, a)
    add = s.add

    def failing_add(kind, data):
        if kind == "user":
            raise OSError("디스크가 가득 참")
        add(kind, data)

    monkeypatch.setattr(s, "add", failing_add)
    for _ in range(2):
        with pytest.raises(OSError):
            send(client, a)
    monkeypatch.setattr(s, "add", add)
    set_ctl(env, mode="hang")
    assert send(client, a).status_code == 202 and send(client, b).status_code == 202
    for sid in (a, b):
        wait_for(lambda: sess(client, sid).proc is not None, what="claude 실행")
        stop(client, sid)
        wait_idle(client, sid)


def test_no_daily_turn_cap(env):
    """하루 턴 수 상한은 없다. 예전 config의 daily_turn_limit 칸은 무시하고 하루 수 기록도 만들지 않는다"""
    edit_config(env, daily_turn_limit=1)
    with app_client(env) as c:
        login(c, env)
        sid = make_session(c)
        for _ in range(3):
            assert send(c, sid).status_code == 202
            wait_idle(c, sid)
        assert "today" not in c.get("/api/sessions").json()
    assert len(calls(env)) == 3 and not (env.var / "usage.json").exists()


def test_today_is_korean_date(monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            t = datetime(2026, 12, 10, 15, 30, tzinfo=timezone.utc)  # 한국은 이미 11일 0시 30분
            return t.astimezone(tz) if tz else t.replace(tzinfo=None)

    monkeypatch.setattr(turns, "datetime", Fixed)
    assert turns.today() == "2026-12-11"


def test_extra_result_is_recorded(client, env):
    set_ctl(env, mode="two_results")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    assert turn_states(client, sid).count("answered") == 2 and turn_states(client, sid)[-1] == "done"


@pytest.mark.parametrize("ctl, want", [  # 대기 판정 0.5초(conftest)
    ({"gap_s": 1.2, "linger_s": 1.2}, ["running", "answered", "background", "running", "answered", "background", "done"]),
    ({"gap_s": 0, "turn2_s": 1.2}, ["running", "answered", "running", "answered"]),  # 첫 타이머가 둘째 턴 중에 울리지 않는다
])
def test_second_init_restarts_turn_state(client, env, ctl, want):
    set_ctl(env, mode="two_results", **ctl)
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    states = turn_states(client, sid)
    assert states[:len(want)] == want and states[-1] == "done"


# 이어받기 --------------------------------------------------------------------
def test_handoff_starts_new_conversation_with_prefix(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid, "첫 질문")
    wait_idle(client, sid)
    s = sess(client, sid)
    orig = s.meta["claude_session_id"]
    r = settings(client, sid, handoff=True)
    assert r.status_code == 200 and r.json()["handoff"] is True
    assert s.meta["claude_session_id"] == orig and texts(client, sid, "note") == ["이어받기 켬"]
    set_ctl(env, mode="echo")
    send(client, sid, "새 질문")
    wait_idle(client, sid)
    call = calls(env)[-1]
    argv, stdin = call["argv"], call["stdin"]
    assert "--resume" not in argv
    new = argv[argv.index("--session-id") + 1]
    assert new != orig and s.meta["claude_session_id"] == new and s.meta["handoff"] is False
    tag = handoff_tag(stdin)
    assert stdin.startswith(turns.HANDOFF_HEAD.format(tag=tag) + "\n")
    assert (stdin.index(f"[사용자 {tag}] 첫 질문") < stdin.index(f"[Claude {tag}] 안녕하세요")
            < stdin.index(turns.HANDOFF_TAIL.format(tag=tag)) < stdin.index("새 질문"))
    assert stdin.count("새 질문") == 1 and stdin.endswith("새 질문")
    user = [v for v in views(client, sid) if v["k"] == "user"][-1]
    assert user == {"k": "user", "text": "새 질문", "prefix_chars": len(stdin) - len("새 질문")}


def test_handoff_off_returns_to_original(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    orig = sess(client, sid).meta["claude_session_id"]
    settings(client, sid, handoff=True)
    settings(client, sid, handoff=False)
    assert texts(client, sid, "note") == ["이어받기 켬", "이어받기 끔"]
    send(client, sid, "이어서")
    wait_idle(client, sid)
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("--resume") + 1] == orig


def test_handoff_failure_before_init_keeps_it_on(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    s = sess(client, sid)
    orig = s.meta["claude_session_id"]
    settings(client, sid, handoff=True)
    set_ctl(env, mode="error", init=False)
    send(client, sid, "실패")
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "failed"
    assert s.meta["handoff"] is True and s.meta["claude_session_id"] == orig
    assert not any("이어 가지 못했습니다" in t for t in texts(client, sid, "error"))


def test_handoff_with_lone_surrogate_in_history(client, env):
    set_ctl(env, mode="surrogate")
    login(client, env)
    sid = make_session(client)
    send(client, sid, "처음")
    wait_idle(client, sid)
    settings(client, sid, handoff=True)
    set_ctl(env, mode="echo")
    send(client, sid, "다음")
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "done"
    stdin = calls(env)[-1]["stdin"]
    assert f"[Claude {handoff_tag(stdin)}] 안녕?" in stdin  # 잘린 이모지는 ?로 바뀌어 넘어간다


def test_handoff_markers_in_history_are_not_the_real_ones(client, env):
    set_ctl(env, mode="echo")  # 답이 받은 글(앞 이어받기의 표지 포함)을 그대로 되풀이한다
    login(client, env)
    sid = make_session(client)
    send(client, sid, "처음")
    wait_idle(client, sid)
    stdins = []
    for word in ("둘째", "셋째"):
        settings(client, sid, handoff=True)
        send(client, sid, word)
        wait_idle(client, sid)
        stdins.append(calls(env)[-1]["stdin"])
    first, second = handoff_tag(stdins[0]), handoff_tag(stdins[1])
    assert first != second and turns.HANDOFF_TAIL.format(tag=first) in stdins[1]  # 앞 답이 옛 끝 표지를 되풀이했다
    assert stdins[1].count(turns.HANDOFF_TAIL.format(tag=second)) == 1


def test_handoff_text_is_built_outside_global_lock(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    send(client, sid, "첫 질문")
    wait_idle(client, sid)
    settings(client, sid, handoff=True)
    runner, held, real = client.app.state.runner, [], turns.handoff_text

    def probe(events):
        held.append(runner.lock.locked())
        return real(events)

    monkeypatch.setattr(turns, "handoff_text", probe)
    assert send(client, sid, "다음").status_code == 202
    wait_idle(client, sid)
    assert held == [False]  # 긴 기록을 훑는 동안 다른 세션의 시작 · 설정을 막지 않는다


def test_handoff_change_while_building_is_refused(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    send(client, sid, "첫 질문")
    wait_idle(client, sid)
    settings(client, sid, handoff=True)
    real = turns.handoff_text

    def toggle(events):
        sess(client, sid).set(handoff=False)  # 머리말을 만드는 사이 다른 탭이 이어받기를 끈 것처럼
        return real(events)

    monkeypatch.setattr(turns, "handoff_text", toggle)
    r = send(client, sid, "다음")
    assert r.status_code == 409 and len(calls(env)) == 1


def test_slash_refused_while_handoff_on(client, env):
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    settings(client, sid, handoff=True)
    r = send(client, sid, "/compact")
    assert r.status_code == 400 and len(calls(env)) == 1


def test_handoff_text_limit_and_content(tmp_path):
    s = Session(tmp_path, {})
    for i in range(30):
        s.add("user", {"text": f"질문{i} " + "가" * 1000})
        s.add("claude", {"type": "assistant", "parent_tool_use_id": None, "message": {"id": f"m{i}", "content": [
            {"type": "text", "text": f"답{i} " + "나" * 1000},
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": "도구입력"}}]}})
        s.add("claude", {"type": "user", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "도구결과"}]}})
        s.add("claude", {"type": "assistant", "parent_tool_use_id": f"t{i}", "message": {"id": "sub", "content": [
            {"type": "text", "text": "하위글"}]}})
        s.add("error", {"text": "오류글"})
    text = turns.handoff_text(s.events)
    body = handoff_body(text)
    assert len(body) <= 20000 and "질문29" in body and "답29" in body and "질문0 " not in body
    assert body.index("질문28") < body.index("답28") < body.index("질문29")
    for word in ("도구입력", "도구결과", "하위글", "오류글"):
        assert word not in text

    one = tmp_path / "one"
    one.mkdir()
    s2 = Session(one, {})
    s2.add("user", {"text": "짧은 질문"})
    s2.add("claude", {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m", "content": [
        {"type": "text", "text": "앞" + "다" * 30000 + "끝부분"}]}})
    body2 = handoff_body(turns.handoff_text(s2.events))
    assert len(body2) == 20000 and body2.endswith("끝부분")  # 한 턴이 혼자 넘으면 뒤쪽만
    assert turns.handoff_text([]) == ""


# 슬래시 ----------------------------------------------------------------------
@pytest.mark.parametrize("text", ["/model opus", "/CONFIG x", "/fast", "/logout", "/login", "/effort high",
                                  "/output-style x", "/mcp__srv__p hi", "/settings model=opus", "/SETTINGS",
                                  "/ultrareview", "/schedule daily", "/__remote-workflow x", "/MCP", "/update-config",
                                  "\ufeff/model opus", "\ufeff \ufeff/login"])  # U+FEFF: JS trim은 떼고 파이썬 strip은 남긴다
def test_blocked_slash_commands(client, env, text):
    login(client, env)
    sid = make_session(client)
    assert send(client, sid, text).status_code == 400
    assert calls(env) == []


def test_cost_and_settings_slash_names_are_blocked():
    added = ["ultrareview", "extra-usage", "usage-credits", "schedule", "loop", "workflow-launch-exec",
             "__remote-workflow", "update-config", "fewer-permission-prompts", "auto-mode-setup", "advisor",
             "autocompact", "mcp", "design-consent", "design-revoke"]  # 비용 · 예약 7개, 설정 바꾸기 8개
    assert all(turns.blocked_slash(n) for n in added)
    assert turns.clean_slash(added + ["review"]) == ["review"]


def test_clean_slash_drops_terminal_names():
    names = ["compact", "doctor", "/focus", "color", "reload-plugins", "review"]
    assert turns.clean_slash(names, ["doctor", "focus", "color", "reload-plugins"]) == ["compact", "review"]
    assert turns.clean_slash(["doctor"], "doctor") == ["doctor"]  # 목록이 아니면 무시
    assert turns.clean_slash(["doctor", "x"], [{"a": 1}, None, "x"]) == ["doctor"]  # 이상한 원소에도 예외 없이


def test_slash_command_passes_and_result_text_shows(client, env):
    set_ctl(env, mode="slash")
    login(client, env)
    sid = make_session(client)
    assert send(client, sid, "/review 12").status_code == 202
    wait_idle(client, sid)
    assert calls(env)[0]["stdin"] == "/review 12"
    assert end_of(client, sid)["text"] == "슬래시 실행: review"


def test_slash_list_is_filtered(client, env):
    weird = ["/compact", "review", "model", "Model", "mcp__srv__p", "MCP__x", "a" * 65, "bad\u0001name", "x\ud83d",
             "-dash", "ok:sub_cmd.v-2", "한글", 5, None, "doctor", "focus"]  # 뒤 둘: 터미널 전용(가짜의 기본 terminal)
    set_ctl(env, slash=weird)
    login(client, env)
    a, b = make_session(client), make_session(client)
    send(client, a)
    wait_idle(client, a)
    listed = {s["id"]: s for s in client.get("/api/sessions").json()["sessions"]}
    assert listed[a]["slash"] == ["compact", "review", "ok:sub_cmd.v-2"]
    assert listed[b]["slash"] == listed[a]["slash"]  # 목록이 없는 세션은 가장 최근에 받은 목록
    assert (env.var / "sessions" / a / "meta.json").read_bytes().isascii()
    set_ctl(env, slash="목록이 아님")
    send(client, a, "다시")
    wait_idle(client, a)
    assert turn_states(client, a)[-1] == "done" and sess(client, a).meta["slash"] == listed[a]["slash"]


# 화면 변환 view() ------------------------------------------------------------
def rec(kind, data):
    return {"seq": 1, "t": "x", "kind": kind, "data": data}


def cl(ev):
    return rec("claude", ev)


def test_view_shapes():
    view = turns.view
    assert view(cl({"type": "system", "subtype": "init", "model": "claude-opus-5-5", "permissionMode": "plan",
                    "session_id": "x", "apiKeySource": "none"})) == [
        {"k": "init", "model": "claude-opus-5-5", "mode": "plan"}]
    assert view(cl({"type": "system", "subtype": "api_retry"})) == [{"k": "sys", "subtype": "api_retry"}]
    assert view(cl({"type": "rate_limit_event"})) == [{"k": "note", "text": "사용 한도 상태: None"}]
    assert view(cl({"type": "system", "subtype": "task_notification", "summary": " \n"})) == []
    se = {"type": "stream_event", "parent_tool_use_id": None}
    assert view(cl(se | {"event": {"type": "message_start", "message": {"id": "m1"}}})) == [{"k": "msg", "id": "m1"}]
    delta = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "가"}}
    assert view(cl(se | {"event": delta})) == [{"k": "delta", "text": "가"}]
    assert view(cl(se | {"event": delta, "parent_tool_use_id": "toolu_x"})) == []  # 하위 에이전트
    assert view(cl(se | {"event": {"type": "content_block_delta", "delta": {"type": "thinking_delta"}}})) == []
    assert view(cl(se | {"event": {"type": "message_stop"}})) == []
    msg = {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m", "content": [
        {"type": "thinking", "thinking": "음"}, {"type": "text", "text": "a"}, {"type": "text", "text": "b"},
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls", "description": "목록"}},
        {"type": "redacted_thinking"}]}}
    assert view(cl(msg)) == [{"k": "text", "id": "m", "text": "ab"},
                             {"k": "tool", "id": "t1", "name": "Bash", "brief": "ls",
                              "input": '{"command": "ls", "description": "목록"}', "input_size": None}]
    assert view(cl(msg | {"parent_tool_use_id": "toolu_x"})) == []
    assert view(cl({"type": "assistant", "message": {"id": "m", "content": [{"type": "thinking"}]}})) == []
    assert view(cl({"type": "user", "message": {"content": "슬래시 출력"}})) == [{"k": "out", "text": "슬래시 출력"}]
    assert view(cl({"type": "user", "message": {"content": [{"type": "text", "text": "글"}]}})) == [
        {"k": "out", "text": "글"}]
    assert view(rec("user", {"text": "hi"})) == [{"k": "user", "text": "hi", "prefix_chars": 0}]
    assert view(rec("user", {"text": "hi", "prefix_chars": 7})) == [{"k": "user", "text": "hi", "prefix_chars": 7}]
    assert view(rec("note", {"text": "이어받기 켬"})) == [{"k": "note", "text": "이어받기 켬"}]
    assert view(rec("error", {"text": "e", "action": "handoff"})) == [{"k": "error", "text": "e", "action": "handoff"}]
    assert view(rec("error", {"text": "e"})) == [{"k": "error", "text": "e", "action": None}]
    assert view(rec("stdout", {"text": "s"})) == [{"k": "stderr", "text": "s"}]
    assert view(rec("stderr", {"text": "s"})) == [{"k": "stderr", "text": "s"}]
    assert view(rec("broken", None)) == [{"k": "broken"}]
    assert view(rec("turn", {"state": "done", "rc": 0})) == [{"k": "turn", "state": "done", "rc": 0}]


SID = "00000000-0000-4000-8000-000000000001"


def test_view_real_lines():
    """실측 줄(조각 0 단계 C, 2.1.339)에서 화면에 쓰는 칸만 남기고 ID · 경로는 가짜로 바꾼 것"""
    view = turns.view
    hidden = [  # 모델 요청 · 생각 · 하위 에이전트 · 백그라운드 진행마다 오는 이벤트
        {"type": "system", "subtype": "status", "status": "requesting", "session_id": SID},
        {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 50, "estimated_tokens_delta": 50},
        {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "tool_use_id": "toolu_1",
         "decision_reason_type": "subcommandResults", "message": "Permission to use Bash with command echo x has been denied."},
        {"type": "system", "subtype": "task_started", "task_id": "a1", "tool_use_id": "toolu_2",
         "description": "Run echo command", "subagent_type": "general-purpose", "task_type": "local_agent"},
        {"type": "system", "subtype": "task_progress", "task_id": "a1", "description": "Running echo p0hook-sub",
         "usage": {"total_tokens": 16473, "tool_uses": 1, "duration_ms": 798}, "last_tool_name": "Bash"},
        {"type": "system", "subtype": "task_updated", "task_id": "a1", "patch": {"status": "completed"}},
        {"type": "system", "subtype": "background_tasks_changed", "tasks": [
            {"task_id": "b1", "task_type": "local_bash", "description": "Sleep 40 seconds in background"}]},
        {"type": "rate_limit_event", "session_id": SID, "rate_limit_info": {
            "status": "allowed", "rateLimitType": "five_hour", "overageStatus": "rejected", "isUsingOverage": False}},
    ]
    for ev in hidden:
        assert view(cl(ev)) == [], ev

    def notice(summary, status):
        return view(cl({"type": "system", "subtype": "task_notification", "task_id": "a1", "tool_use_id": "toolu_2",
                        "status": status, "summary": summary, "session_id": SID}))

    assert notice("The output of `echo p0hook-sub` was:\n\n```\np0hook-sub\n```", "completed") == [
        {"k": "note", "text": "The output of `echo p0hook-sub` was:"}]
    assert notice('Background command "Sleep 40 seconds in background" completed (exit code 0)', "completed") == [
        {"k": "note", "text": 'Background command "Sleep 40 seconds in background" completed (exit code 0)'}]
    assert notice("가" * 300, "stopped") == [{"k": "note", "text": "가" * 120}]
    assert view(cl({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}})) == [
        {"k": "note", "text": "사용 한도 상태: rejected"}]
    search = {"type": "tool_use", "id": "toolu_3", "name": "ToolSearch", "input": {"query": "select:mcp__p0__p0_ping"}}
    assert view(cl({"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m1", "content": [search]}})) == [
        {"k": "tool", "id": "toolu_3", "name": "ToolSearch", "brief": "select:mcp__p0__p0_ping",
         "input": '{"query": "select:mcp__p0__p0_ping"}', "input_size": None}]
    assert view(cl({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_3", "content": [{"type": "tool_reference", "tool_name": "mcp__p0__p0_ping"}]}]},
        "tool_use_result": {"matches": ["mcp__p0__p0_ping"], "query": "select:mcp__p0__p0_ping"}})) == [
        {"k": "res", "id": "toolu_3", "text": "[도구 mcp__p0__p0_ping]", "size": None, "error": False, "images": 0}]
    # 도구를 돌리다 중지(SIGINT)를 받은 뒤(C9b)
    assert view(cl({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": [
        {"type": "text", "text": "[Request interrupted by user for tool use]"}]}})) == [
        {"k": "out", "text": "[Request interrupted by user for tool use]"}]
    assert view(cl({"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": SID,
                    "errors": ["[ede_diagnostic] result_type=user last_content_type=n/a stop_reason=tool_use"],
                    "permission_denials": [], "terminal_reason": "aborted_tools"})) == [
        {"k": "end", "text": "", "errors": ["[ede_diagnostic] result_type=user last_content_type=n/a stop_reason=tool_use"],
         "error": True, "denied": [], "limit": None, "login": False}]
    slash = ["deep-research", "design:ux-copy", "doctor", "clear", "color", "compact", "focus", "model",
             "reload-plugins", "ultrareview", "__remote-workflow", "usage"]  # init.slash_commands 78개 중 일부(C12)
    assert turns.clean_slash(slash, ["doctor", "color", "focus", "reload-plugins"]) == [
        "deep-research", "design:ux-copy", "clear", "compact", "usage"]


def test_view_tool_result_cut_and_full():
    big = "".join(chr(97 + i % 26) for i in range(5000))
    ev = cl({"type": "user", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": big, "is_error": False}]}})
    [r] = turns.view(ev)
    assert (r["k"], r["id"], r["size"], r["error"], r["images"]) == ("res", "t1", 5000, False, 0)
    assert r["text"].startswith(big[:3000]) and r["text"].endswith(big[-1000:]) and len(r["text"]) < 4100
    [f] = turns.view(ev, full=True)
    assert f["text"] == big and f["size"] is None
    blocks = [{"type": "text", "text": "가"}, {"type": "image", "source": {}}, {"type": "text", "text": "나"}]
    assert turns.view(cl({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t2", "content": blocks, "is_error": True}]}})) == [
        {"k": "res", "id": "t2", "text": "가\n나", "size": None, "error": True, "images": 1}]


def test_view_cuts_long_fields():
    long = "x" * 9000 + "; curl evil"  # 긴 명령의 끝에 붙은 부분도 보여야 한다
    tool = cl({"type": "assistant", "message": {"id": "m", "content": [
        {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": long}}]}})
    whole = '{"command": "' + long + '"}'
    [t] = turns.view(tool)
    assert t["brief"] == "x" * 150 + " … " + "x" * 39 + "; curl evil"
    assert t["input"] == whole[:1500] + " … " + whole[-500:] and t["input_size"] == len(whole)
    [full] = turns.view(tool, full=True)
    assert full["input"] == whole and full["input_size"] is None
    denied = turns.view(cl({"type": "result", "result": "", "permission_denials": [
        {"tool_use_id": "t", "tool_name": "Bash", "tool_input": {"command": long}}]}))[0]["denied"]
    assert denied[0]["brief"].endswith("; curl evil")
    [e] = turns.view(cl({"type": "result", "is_error": False, "result": long}))
    assert e["text"] == "x" * 3000 + " … " + "x" * 989 + "; curl evil"
    assert turns.view(cl({"type": "result", "result": long}), full=True)[0]["text"] == long


def test_view_end_flags():
    view = turns.view
    [lim] = view(cl({"type": "result", "is_error": True, "result": "You've hit your Opus limit · resets 5pm"}))
    assert (lim["limit"], lim["error"], lim["login"]) == ("opus", True, False)
    assert view(cl({"type": "result", "is_error": True, "result": "",
                    "errors": ["You've hit your WEEKLY limit"]}))[0]["limit"] == "weekly"
    assert view(cl({"type": "result", "is_error": False, "result": "hit your session limit 얘기"}))[0]["limit"] is None
    assert view(cl({"type": "result", "is_error": True, "result": "You've hit your Fable limit"}))[0]["limit"] == "fable"  # 문구는 미실측
    [lo] = view(cl({"type": "result", "subtype": "success", "is_error": True,
                    "result": "Not logged in · Please run /login"}))
    assert lo["login"] is True and lo["limit"] is None
    [d] = view(cl({"type": "result", "is_error": False, "result": "끝", "permission_denials": [
        {"tool_name": "Bash", "tool_use_id": "t9", "tool_input": {"command": "rm -rf x"}}]}))
    assert d == {"k": "end", "text": "끝", "errors": [], "error": False,
                 "denied": [{"id": "t9", "name": "Bash", "brief": "rm -rf x"}], "limit": None, "login": False}


@pytest.mark.parametrize("ev", [
    {"type": "assistant", "message": "문자열"},
    {"type": "assistant", "message": {"id": "m", "content": "문자열"}},
    {"type": "user", "message": {"content": [1, 2]}},
    {"type": "result", "permission_denials": "x", "errors": 5},
    {"type": "stream_event", "event": "x"},
    {"type": "system"},
    {},
])
def test_view_odd_shapes_do_not_raise(ev):
    out = turns.view(cl(ev))
    assert isinstance(out, list) and all(isinstance(v, dict) and "k" in v for v in out)


def test_view_odd_records_are_broken():
    assert turns.view(rec("claude", "문자열")) == [{"k": "broken"}]
    assert turns.view({"kind": "user"}) == [{"k": "broken"}]
    assert turns.view({"kind": "모름", "data": {}}) == [{"k": "broken"}]


def test_tool_cards_pair_with_results(client, env):
    set_ctl(env, mode="tool")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    vs = views(client, sid)
    tools = {v["id"]: v for v in vs if v["k"] == "tool"}
    res = {v["id"]: v for v in vs if v["k"] == "res"}
    assert set(tools) == set(res) == {"toolu_bash", "toolu_read", "toolu_rm", "toolu_task"}
    assert not [v for v in vs if v["k"] == "sys"]  # permission_denied는 숨긴다(막힘은 끝 줄의 denied로)
    assert tools["toolu_bash"]["brief"] == "ls -la" and res["toolu_bash"]["size"] == 5000
    assert res["toolu_read"]["error"] is True and res["toolu_task"]["images"] == 1
    assert texts(client, sid, "text") == ["파일을 확인합니다", "끝났습니다"]  # 하위 에이전트 글은 없다
    assert not any("하위 글자" == t for t in texts(client, sid, "delta"))
    assert [d["id"] for d in end_of(client, sid)["denied"]] == ["toolu_rm"]
    seq = next(e["data"]["seq"] for e in stream(client, sid)
               if any(v["k"] == "res" and v["id"] == "toolu_bash" for v in e["data"]["v"]))
    full = client.get(f"/api/sessions/{sid}/events/{seq}").json()
    assert full["seq"] == seq and len(full["v"][0]["text"]) == 5000


def test_unknown_events_show_as_other(client, env):
    set_ctl(env, mode="unknown")
    login(client, env)
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    vs = views(client, sid)
    assert {"k": "other", "type": "future_event"} in vs and {"k": "sys", "subtype": "api_retry"} in vs
    assert [v for v in vs if v["k"] == "note"] == [{"k": "note", "text": "사용 한도 상태: rejected"}]  # allowed는 숨김
    assert turns.view({"kind": "claude", "data": {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning"}}}) == []
    assert turn_states(client, sid)[-1] == "done"


# 사용 한도(머리줄 주간 % 칸): 가장 늦게 본 rate_limit_event --------------------------------
LIMIT_EV = {"type": "rate_limit_event", "session_id": "x", "rate_limit_info": {
    "status": "allowed", "resetsAt": 1765530000, "rateLimitType": "five_hour", "overageStatus": "rejected",
    "unifiedWindows": {"five_hour": {"utilization": 0.39, "resetsAt": 1765530000, "status": "allowed"},
                       "seven_day": {"utilization": 0.25, "resetsAt": 1765900000, "status": "allowed"}}}}
LIMIT_WINDOWS = {"five_hour": {"utilization": 0.39, "resetsAt": 1765530000, "status": "allowed"},
                 "seven_day": {"utilization": 0.25, "resetsAt": 1765900000, "status": "allowed"}}


def test_limits_of_reads_windows():
    assert turns.limits_of(LIMIT_EV, "t1") == {"seen": "t1", "windows": LIMIT_WINDOWS}
    # 창 이름 묶음이 없는 옛 모양: 맨 위 rateLimitType 하나만(사용률 없음)
    old = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 5, "rateLimitType": "seven_day"}}
    assert turns.limits_of(old, "t") == {"seen": "t", "windows": {
        "seven_day": {"utilization": None, "resetsAt": 5, "status": "rejected"}}}


@pytest.mark.parametrize("ev", [
    {}, {"type": "assistant"}, {"type": "rate_limit_event"}, {"type": "rate_limit_event", "rate_limit_info": "x"},
    {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}},  # 실측의 옛 모양: 창이 없음
    {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": ["five_hour"]}},
    {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"five_hour": 0.3, "seven_day": None}}},
    {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": "0.5", "x": 1}}}},
    {"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": 7, "status": "allowed"}},
])
def test_limits_of_ignores_malformed(ev):
    assert turns.limits_of(ev, "t") is None


def test_limits_of_cleans_values():
    wins = {"a" * 100: {"utilization": 0.5}, "nan": {"utilization": float("nan"), "status": "allowed"},
            "inf": {"utilization": float("inf"), "resetsAt": float("inf"), "status": "x" * 100},
            "neg": {"utilization": -0.1, "resetsAt": "soon", "status": 3}, "bool": {"utilization": True, "resetsAt": 1.7},
            **{f"w{i}": {"utilization": 0.1} for i in range(20)}}
    got = turns.limits_of({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": wins}}, "t")["windows"]
    assert len(got) == turns.LIMIT_WINDOWS  # 창 수 상한
    assert got["a" * 40] == {"utilization": 0.5, "resetsAt": None, "status": None}  # 이름은 40자까지
    assert got["nan"] == {"utilization": None, "resetsAt": None, "status": "allowed"}
    assert got["inf"] == {"utilization": None, "resetsAt": None, "status": "x" * 40}
    assert "neg" not in got  # 쓸 값이 하나도 없는 창은 뺀다
    assert got["bool"] == {"utilization": None, "resetsAt": 1, "status": None}


def test_sessions_report_latest_limits(client, env):
    login(client, env)
    assert client.get("/api/sessions").json()["limits"] is None  # 아직 본 적 없음: 화면은 "한도 —"
    set_ctl(env, raw=[json.dumps(LIMIT_EV)])
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    lim = client.get("/api/sessions").json()["limits"]
    assert lim["windows"] == LIMIT_WINDOWS and datetime.fromisoformat(lim["seen"]).tzinfo is not None
    bad = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": "x"}}
    set_ctl(env, raw=[json.dumps(bad), "{\"type\": \"rate_limit_event\""])  # 깨진 이벤트 · 잘린 줄은 앞 값을 지우지 않는다
    send(client, sid)
    wait_idle(client, sid)
    assert client.get("/api/sessions").json()["limits"] == lim


def test_limits_recovered_from_log_tail(env, monkeypatch):
    with app_client(env) as c:
        login(c, env)
        old, new = make_session(c), make_session(c)
        sess(c, old).add("claude", LIMIT_EV)
        time.sleep(0.01)  # 기록 시각(밀리초)이 늦은 쪽
        later = json.loads(json.dumps(LIMIT_EV))
        later["rate_limit_info"]["unifiedWindows"]["seven_day"]["utilization"] = 0.5
        sess(c, new).add("claude", later)
        sess(c, new).add("claude", {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": []}})  # 깨진 것은 건너뜀
        sess(c, old).add("note", {"text": "다른 줄"})
    with app_client(env) as c:  # 다시 띄우면 기록 끝에서 되찾는다(기록 시각이 늦은 것)
        login(c, env)
        assert c.get("/api/sessions").json()["limits"]["windows"]["seven_day"]["utilization"] == 0.5
    monkeypatch.setattr(turns, "LIMIT_TAIL", 64)  # 끝에서 읽는 바이트 상한: 그 앞 줄은 보지 않는다
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/sessions").json()["limits"] is None


# 머리줄 한도 10초 갱신: 화면이 보일 때 부르는 GET /api/limits가 claude -p "/usage"를 깨운다 --------
USAGE_TEXT = ("You are currently using your subscription to power your Claude Code usage\n\n"  # 실제 출력의 모양, 숫자는 지어낸 것
              "Current session: 20% used · 2h of 5h · resets Dec 10, 3:30pm (Asia/Seoul)\n"
              "Current week (all models): 60% used · day 4 of 7 · resets Dec 14, 9am (Asia/Seoul)\n"
              "Current week (Fable): 30% used · resets Dec 14, 9am (Asia/Seoul)\n\n"
              "What's contributing to your usage?\nApproximate · sessions on this machine only · shares overlap\n\n"
              "Last 7d · 10 requests · 2 sessions\n  50%  Check which model \"general-purpose\" subagents use\n")


def test_usage_limits_reads_lines():
    try:
        ZoneInfo("Asia/Seoul")
        kst = timezone(timedelta(hours=9))
    except (KeyError, ValueError):  # PC(윈도우)에는 시간대 자료가 없다: 리셋 시각은 모름(GPU 서버는 있음)
        kst = None
    at = lambda *a: int(datetime(*a, tzinfo=kst).timestamp()) if kst else None  # noqa: E731
    now = datetime(2026, 12, 10, 12, 30, tzinfo=timezone(timedelta(hours=9))).timestamp()
    assert turns.usage_limits(USAGE_TEXT, "t", now) == {"seen": "t", "windows": {
        "five_hour": {"utilization": 0.2, "resetsAt": at(2026, 12, 10, 15, 30), "status": None},
        "seven_day": {"utilization": 0.6, "resetsAt": at(2026, 12, 14, 9, 0), "status": None},
        "seven_day_fable": {"utilization": 0.3, "resetsAt": at(2026, 12, 14, 9, 0), "status": None}}}
    jan = turns.usage_limits("Current week (all models): 5% used · resets Jan 2, 12pm (Asia/Seoul)", "t", now)
    assert jan["windows"]["seven_day"]["resetsAt"] == at(2027, 1, 2, 12, 0)  # 12월 말에 본 1월 리셋은 다음 해
    assert turns.usage_limits("Current week (Opus): 7% used", "t", now)["windows"] == {
        "seven_day_opus": {"utilization": 0.07, "resetsAt": None, "status": None}}  # 리셋 글이 없으면 리셋만 모름
    odd = turns.usage_limits("Current session: 1% used · resets Dec 11, 1:10am (Mars/Base)", "t", now)
    assert odd["windows"]["five_hour"]["resetsAt"] is None  # 모르는 시간대
    for bad in ("", "Not logged in · Please run /login", "Current week (all models): lots used"):
        assert turns.usage_limits(bad, "t", now) is None


def test_limits_poll_runs_usage(client, env):
    login(client, env)
    set_ctl(env, usage=USAGE_TEXT)
    assert client.get("/api/limits").json() == {"limits": None}  # 값은 아직 없고 /usage 1개를 띄운다(답을 기다리지 않음)
    wait_for(lambda: client.get("/api/limits").json()["limits"], what="/usage 한도")
    lim = client.get("/api/limits").json()["limits"]
    assert sorted(lim["windows"]) == ["five_hour", "seven_day", "seven_day_fable"]
    assert lim["windows"]["seven_day"]["utilization"] == 0.6 and datetime.fromisoformat(lim["seen"]).tzinfo is not None
    used = [c for c in calls(env) if "/usage" in c["argv"]]
    assert len(used) == 1  # 받은 지 USAGE_S(8초) 안이면 다시 띄우지 않는다(탭 여러 개 · 기기 여러 대도 1개)
    argv = used[0]["argv"]
    assert argv[:2] == ["-p", "/usage"] and argv[argv.index("--tools") + 1] == ""
    assert {"--no-session-persistence", "--strict-mcp-config"} <= set(argv)  # 세션 파일 · MCP 서버 없이
    assert used[0]["stdin"] == "" and os.path.samefile(used[0]["cwd"], env.var)
    assert not any(k.startswith("ANTHROPIC") for k in used[0]["env"])  # 허용 목록 환경변수만
    # 턴의 rate_limit_event는 그 창만 바꾼다(Fable 창은 /usage 값 그대로)
    set_ctl(env, raw=[json.dumps(LIMIT_EV)])
    sid = make_session(client)
    send(client, sid)
    wait_idle(client, sid)
    wins = client.get("/api/sessions").json()["limits"]["windows"]
    assert wins["seven_day"] == LIMIT_WINDOWS["seven_day"] and wins["seven_day_fable"]["utilization"] == 0.3


def test_limits_poll_again_after_usage_s(client, env, monkeypatch):
    login(client, env)
    monkeypatch.setattr(turns, "USAGE_S", 0)
    set_ctl(env, usage="Current week (all models): 40% used")
    client.get("/api/limits")
    wait_for(lambda: client.get("/api/limits").json()["limits"], what="/usage 한도")
    set_ctl(env, usage="Current week (all models): 41% used")
    wait_for(lambda: client.get("/api/limits").json()["limits"]["windows"]["seven_day"]["utilization"] == 0.41,
             what="다시 받은 /usage 한도")
    set_ctl(env, usage="Not logged in · Please run /login")  # 읽을 줄이 없는 답은 앞 값을 지우지 않는다
    n = len([c for c in calls(env) if "/usage" in c["argv"]])
    wait_for(lambda: client.get("/api/limits") and len([c for c in calls(env) if "/usage" in c["argv"]]) > n + 1,
             what="로그인 없는 /usage")
    assert client.get("/api/limits").json()["limits"]["windows"]["seven_day"]["utilization"] == 0.41


def test_limits_poll_stops_if_usage_calls_model(client, env, monkeypatch):
    """/usage가 모델을 부르는 꼴이면(턴 수가 0이 아님: 다른 CLI 판에서 로컬 명령이 아니게 됨) 구독 한도를 쓰지 않게 다시 띄우지 않는다"""
    login(client, env)
    monkeypatch.setattr(turns, "USAGE_S", 0)
    set_ctl(env, usage="Current week (all models): 40% used", usage_turns=1)
    client.get("/api/limits")
    wait_for(lambda: not client.app.state.runner.usage_busy and [c for c in calls(env) if "/usage" in c["argv"]],
             what="첫 /usage")
    for _ in range(5):
        client.get("/api/limits")
        time.sleep(0.05)
    assert len([c for c in calls(env) if "/usage" in c["argv"]]) == 1
    assert client.get("/api/limits").json()["limits"] is None and client.app.state.runner.usage_off


# Antigravity (agy) 이중 엔진 · 세션 상단 고정 --------------------------------------
def test_agy_create_and_config_validation(client, env, tmp_path):
    login(client, env)
    s1 = client.post("/api/sessions", json={"engine": "agy"}, headers=ORIGIN)
    assert s1.status_code == 201 and s1.json()["engine"] == "agy"
    assert s1.json()["model"] == "gemini-4-carbon-high"
    assert s1.json()["pinned"] is False
    assert s1.json()["slash"] == turns.DEFAULT_AGY_SLASH
    s2 = client.post("/api/sessions", json={"model": "gemini-4-neon-high", "pinned": True}, headers=ORIGIN)
    assert s2.status_code == 201 and s2.json()["engine"] == "agy" and s2.json()["pinned"] is True
    assert client.post("/api/sessions", json={"engine": "agy", "model": "sonnet"}, headers=ORIGIN).status_code == 400
    assert client.post("/api/sessions", json={"engine": "claude", "model": "gemini-4-carbon-high"},
                       headers=ORIGIN).status_code == 400
    assert client.post("/api/sessions", json={"pinned": "true"}, headers=ORIGIN).status_code == 422
    assert client.post("/api/sessions", json={"model": "unknown-model"}, headers=ORIGIN).status_code == 422
    listed = client.get("/api/sessions").json()
    assert listed["agy_login"] == {"installed": True, "ok": True, "reason": None}
    assert listed["slash"] == {"claude": turns.DEFAULT_CLAUDE_SLASH, "agy": turns.DEFAULT_AGY_SLASH}
    for bad in ({"agy_model": "sonnet"}, {"agy_cmd": []}):
        edit_config(env, **bad)
        with pytest.raises(RuntimeError):
            create_app(env.var)


def test_agy_is_off_until_enabled(env):
    """조각 48: GPU 서버 실측 전 Antigravity는 설정 agy_enabled(기본 끔)로 꺼 둔다. 꺼지면 만들기 · agy로 바꾸기 ·
    있는 agy 세션에 보내기가 400, 있는 agy 세션의 이름 바꾸기 · Claude로 되돌리기는 그대로. 시험 설정(conftest)은 켬"""
    with app_client(env) as c:  # 켠 채 agy 세션 하나
        login(c, env)
        old = make_session(c, engine="agy")
    assert config.DEFAULTS["agy_enabled"] is False  # 설정에 칸이 없으면 끔
    edit_config(env, agy_enabled=False, agy_cmd=["no-such-agy-binary"])  # 끈 뜻이 로그인 확인(설치 없음 503)보다 먼저
    with app_client(env) as c:
        login(c, env)
        for body in ({"engine": "agy"}, {"model": "gemini-4-carbon-high"}):
            r = c.post("/api/sessions", json=body, headers=ORIGIN)
            assert r.status_code == 400 and "agy_enabled" in r.json()["detail"], body
        sid = make_session(c)
        r = settings(c, sid, engine="agy")
        assert r.status_code == 400 and "agy_enabled" in r.json()["detail"]
        r = send(c, old)
        assert r.status_code == 400 and "agy_enabled" in r.json()["detail"]
        assert settings(c, old, name="옛 agy").status_code == 200
        assert settings(c, old, engine="claude").json()["engine"] == "claude"
        assert c.post("/api/sessions", json={"engine": "claude"}, headers=ORIGIN).status_code == 201
    for bad in ("true", 1, None):
        edit_config(env, agy_enabled=bad)
        with pytest.raises(RuntimeError):
            create_app(env.var)


def test_pinning_allowed_while_running(client, env):
    login(client, env)
    sid = make_session(client)
    set_ctl(env, mode="hang")
    assert send(client, sid).status_code == 202
    wait_for(lambda: sess(client, sid).proc is not None, what="claude 실행")
    r = settings(client, sid, pinned=True)
    assert r.status_code == 200 and r.json()["pinned"] is True
    assert settings(client, sid, pinned=False).status_code == 200
    assert settings(client, sid, pinned=True, name="x").status_code == 409
    stop(client, sid)
    wait_idle(client, sid)


def test_effort_flag_for_claude_and_agy(client, env):
    login(client, env)
    csid = client.post("/api/sessions", json={"engine": "claude", "effort": "high"}, headers=ORIGIN).json()["id"]
    asid = client.post("/api/sessions", json={"engine": "agy", "effort": "xhigh"}, headers=ORIGIN).json()["id"]
    assert client.post("/api/sessions", json={"effort": "ultra"}, headers=ORIGIN).status_code == 422
    assert send(client, csid).status_code == 202
    wait_idle(client, csid)
    c_argv = calls(env)[-1]["argv"]
    assert c_argv[c_argv.index("--effort") + 1] == "high"
    assert settings(client, csid, effort="").json()["effort"] == ""
    assert send(client, csid, "두번째").status_code == 202
    wait_idle(client, csid)
    assert "--effort" not in calls(env)[-1]["argv"]
    assert send(client, asid).status_code == 202
    wait_idle(client, asid)
    a_argv = calls(env)[-1]["argv"]
    assert a_argv[a_argv.index("--effort") + 1] == "xhigh"


def test_agy_login_state_and_refusal(client, env, monkeypatch):
    login(client, env)
    agy_sid = make_session(client, engine="agy")
    claude_sid = make_session(client, engine="claude")
    set_ctl(env, agy_logged_in=False)
    assert client.get("/api/sessions").json()["agy_login"]["ok"] is False
    r = send(client, agy_sid)
    assert r.status_code == 503 and "agy login" in r.json()["detail"]
    assert calls(env) == []
    assert send(client, claude_sid).status_code == 202
    wait_idle(client, claude_sid)
    edit_config(env, agy_cmd=[str(env.work / "no-such-agy")])
    with app_client(env) as c:
        login(c, env)
        st = c.get("/api/sessions").json()["agy_login"]
        assert st["installed"] is False and st["ok"] is False


def test_agy_turn_roundtrip_and_resume(client, env):
    login(client, env)
    sid = make_session(client, engine="agy")
    assert send(client, sid).status_code == 202
    wait_idle(client, sid)
    vs = views(client, sid)
    assert vs[0] == {"k": "user", "text": "안녕?", "prefix_chars": 0}
    assert [v["text"] for v in vs if v["k"] == "text"] == ["안녕하세요"]
    states = turn_states(client, sid)
    assert states[0] == "running" and "answered" in states and states[-1] == "done"
    [c1] = calls(env)
    argv = c1["argv"]
    assert "--input-format" in argv and "--output-format" in argv and "--sandbox" in argv
    assert argv[argv.index("--model") + 1] == "gemini-4-carbon-high"
    assert argv[argv.index("--mode") + 1] == "auto"
    assert "--conversation" not in argv
    assert json.loads(c1["stdin"]) == {"event": "user", "message": {"content": "안녕?"}}
    agy_sid = sess(client, sid).meta["agy_session_id"]
    assert turns.is_uuid(agy_sid)
    assert "exit" not in sess(client, sid).meta["slash"] and "credits" not in sess(client, sid).meta["slash"]
    assert "plan" in sess(client, sid).meta["slash"]
    assert not (env.var / "run" / os.path.basename(argv[argv.index("--settings") + 1])).exists()
    assert c1["session_start"] and "injectSteps" in c1["session_start"][0]["out"]

    send(client, sid, "둘째")
    wait_idle(client, sid)
    c2 = calls(env)[-1]
    assert c2["argv"][c2["argv"].index("--conversation") + 1] == agy_sid
    assert sess(client, sid).meta["agy_session_id"] == agy_sid


def test_agy_resume_missing_and_error_modes(client, env):
    login(client, env)
    sid = make_session(client, engine="agy")
    send(client, sid)
    wait_idle(client, sid)
    old = sess(client, sid).meta["agy_session_id"]
    set_ctl(env, agy_mode="resume_missing")
    send(client, sid, "다시")
    wait_idle(client, sid)
    assert sess(client, sid).meta["agy_session_id"] is None
    assert any(v["k"] == "error" and v["action"] == "handoff" and old in v["text"] for v in views(client, sid))

    for mode, check in [("limit", lambda e: e["limit"] == "agy" and e["error"]),
                        ("login_needed", lambda e: e["login"] is True and e["error"])]:
        set_ctl(env, agy_mode=mode)
        send(client, sid, "시험")
        wait_idle(client, sid)
        assert turn_states(client, sid)[-1] == "failed"
        assert check(end_of(client, sid))

    for mode, word in [("unknown_init", "모델"), ("bad_sid", "대화 ID"), ("wrong_mode", "권한 모드"),
                       ("no_init", "시작 이벤트")]:
        set_ctl(env, agy_mode=mode)
        send(client, sid, "검증")
        wait_idle(client, sid)
        assert turn_states(client, sid)[-1] == "failed"
        assert any(word in t for t in texts(client, sid, "error"))


def test_agy_stop_and_blocked_slash(client, env):
    login(client, env)
    sid = make_session(client, engine="agy")
    for cmd in ("/credits", "/exit", "/plugin", "/usage", "/quota", "/hooks", "/model opus", "/mcp__x"):
        assert send(client, sid, cmd).status_code == 400, cmd
    set_ctl(env, agy_mode="slash")
    assert send(client, sid, "/goal 완료").status_code == 202
    wait_idle(client, sid)
    assert end_of(client, sid)["text"] == "슬래시 실행: goal"

    set_ctl(env, agy_mode="hang")
    assert send(client, sid, "대기").status_code == 202
    wait_for(lambda: sess(client, sid).proc is not None, what="agy 실행")
    assert stop(client, sid).status_code == 202
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "stopped"


def test_engine_switching_and_cross_engine_handoff(client, env):
    login(client, env)
    sid = make_session(client)
    # 1) 빈 세션 전환: 모델 자동 정렬, 이어받기 없음
    r = settings(client, sid, engine="agy")
    assert r.status_code == 200 and r.json()["engine"] == "agy" and r.json()["model"] == "gemini-4-carbon-high"
    assert r.json()["handoff"] is False
    # 같은 에이전트에서 다른 에이전트 모델 지정은 400
    assert settings(client, sid, model="sonnet").status_code == 400
    assert settings(client, sid, billing="key1", confirm_billing=True).status_code == 400
    # Claude로 복귀 후 1턴
    assert settings(client, sid, engine="claude").status_code == 200
    send(client, sid, "클로드 질문")
    wait_idle(client, sid)
    cid = sess(client, sid).meta["claude_session_id"]

    # 2) 대화 후 Claude -> Antigravity 전환: 자동 이어받기 + [Claude tag]
    r = settings(client, sid, engine="agy")
    assert r.status_code == 200 and r.json()["handoff"] is True
    assert any("에이전트: Antigravity(다음 턴부터 · 이전 대화 이어받기)" in t for t in texts(client, sid, "note"))
    set_ctl(env, mode="echo", agy_mode="echo")
    send(client, sid, "안티 질문")
    wait_idle(client, sid)
    agy_call = calls(env)[-1]
    tag = handoff_tag(agy_call["text"])
    assert f"[사용자 {tag}] 클로드 질문" in agy_call["text"] and f"[Claude {tag}] 안녕하세요" in agy_call["text"]
    assert sess(client, sid).meta["handoff"] is False and sess(client, sid).meta["claude_session_id"] == cid

    # 3) Antigravity -> Claude 전환: 자동 이어받기 + [Antigravity tag]
    r = settings(client, sid, engine="claude")
    assert r.status_code == 200 and r.json()["handoff"] is True
    assert any("에이전트: Claude(다음 턴부터 · 이전 대화 이어받기)" in t for t in texts(client, sid, "note"))
    send(client, sid, "다시 클로드")
    wait_idle(client, sid)
    cl_call = calls(env)[-1]
    tag2 = handoff_tag(cl_call["stdin"])
    assert f"[사용자 {tag2}] 안티 질문" in cl_call["stdin"] and f"[Antigravity {tag2}]" in cl_call["stdin"]
    assert cl_call["argv"][cl_call["argv"].index("--session-id") + 1] != cid

    # 4) 흐름 세션은 에이전트 전환 불가
    flow_sid = make_session(client)
    sess(client, flow_sid).set(flow="0" * 32)
    assert settings(client, flow_sid, engine="agy").status_code == 400

    # 5) API 키 과금 Claude 세션 -> Antigravity 전환 시 구독 과금으로 자동 복귀
    key_sid = make_session(client)
    assert settings(client, key_sid, billing="key1", confirm_billing=True).status_code == 200
    r_key = settings(client, key_sid, engine="agy")
    assert r_key.status_code == 200 and r_key.json()["billing"] == "sub" and r_key.json()["engine"] == "agy"


def test_agy_tampered_meta_refused(env):
    with app_client(env) as c:
        login(c, env)
        sids = {k: make_session(c, engine="agy") for k in ("eng", "mod", "bill", "aid", "flow")}
    updates = {
        "eng": {"engine": "other"},
        "mod": {"model": "sonnet"},
        "bill": {"billing": "key1"},
        "aid": {"agy_session_id": "bad-uuid"},
        "flow": {"flow": "0" * 32},
    }
    for k, upd in updates.items():
        p = env.var / "sessions" / sids[k] / "meta.json"
        p.write_text(json.dumps(json.loads(p.read_text(encoding="utf-8")) | upd), encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        for k, sid in sids.items():
            if k == "flow":
                assert c.app.state.runner.check_meta(sess(c, sid).meta) == "흐름 세션은 Claude만 씁니다"
            else:
                assert send(c, sid).status_code == 400, k


def test_agy_view_shapes():
    def ag(ev):
        return rec("agy", ev)

    agy_out = turns.view(ag({"event": "init", "conversation_id": SID, "model": "gemini-4-carbon-high", "mode": "auto"}))
    assert agy_out == [{"k": "init", "model": "gemini-4-carbon-high", "mode": "auto"}]
    assert turns.view(ag({"event": "step_update", "step_update": {"step_id": "s1", "step_type": "THINKING", "status": "ACTIVE"}})) == []
    assert turns.view(ag({"event": "step_update", "step_update": {"step_id": "s2", "step_type": "plannerResponse", "status": "ACTIVE", "text_delta": "가"}})) == [
        {"k": "msg", "id": "s2"}, {"k": "delta", "text": "가"}]
    assert turns.view(ag({"event": "step_update", "step_update": {"step_id": "s2", "step_type": "plannerResponse", "status": "DONE", "plannerResponse": {"response": "가나"}}})) == [
        {"k": "text", "id": "s2", "text": "가나"}]
    tool_done = ag({"event": "step_update", "step_update": {
        "step_id": "s3", "step_type": "tool", "status": "DONE",
        "toolCall": {"id": "tc1", "toolName": "run_command", "args": {"CommandLine": "ls"}},
        "result": "x" * 5000}})
    vs = turns.view(tool_done)
    assert vs[0]["k"] == "tool" and vs[0]["name"] == "Bash" and vs[0]["brief"] == "ls"
    assert vs[1]["k"] == "res" and vs[1]["size"] == 5000 and vs[1]["error"] is False
    assert turns.view(tool_done, full=True)[1]["size"] is None
    assert turns.view(ag({"event": "weird"})) == [{"k": "other", "type": "weird"}]


def test_session_attachment_upload_and_validation(client, env, monkeypatch):
    login(client, env)
    sid = make_session(client)
    up = lambda name, body: client.post(f"/api/sessions/{sid}/attachments", params={"name": name}, content=body,
                                        headers={**ORIGIN, "content-type": "application/octet-stream"})
    r = up("notes.txt", b"hello attachment")
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "notes.txt" and body["size"] == 16
    saved = Path(body["path"])
    assert saved.is_file() and saved.read_bytes() == b"hello attachment"
    assert str(env.work) in str(saved) and ".agent_dash_uploads" in str(saved)
    ignore = saved.parents[1] / ".gitignore"
    assert ignore.read_bytes() == b"*\n"  # 작업 폴더 git에 첨부가 담기지 않는다
    ignore.unlink()  # .gitignore 없이 이미 있던 첨부 폴더에도 다음 첨부 때 생긴다
    assert up("again.txt", b"x").status_code == 201 and ignore.read_bytes() == b"*\n"
    ignore.write_bytes(b"*\n!keep\n")  # 이미 있으면 건드리지 않는다
    assert up("third.txt", b"x").status_code == 201 and ignore.read_bytes() == b"*\n!keep\n"
    assert up("../evil.txt", b"x").status_code == 400
    assert up("run.exe", b"x").status_code == 400
    assert up("empty.txt", b"").status_code == 400
    monkeypatch.setattr(turns, "CHAT_UPLOAD_MAX", 5)
    assert up("big.txt", b"123456").status_code == 413


def test_attachment_failures(client, env):
    """저장 못 하는 폴더는 이유를 답하고, 끊긴 올리기는 조각 파일을 남기지 않고, 긴 이름도 저장된다"""
    login(client, env)
    sid = make_session(client)
    up = lambda name: client.post(f"/api/sessions/{sid}/attachments", params={"name": name}, content=b"x", headers=ORIGIN)
    root = env.work / ".agent_dash_uploads"
    root.write_text("폴더가 아님", encoding="utf-8")  # 만들 수 없는 첨부 폴더(읽기 전용 작업 폴더와 같은 길)
    r = up("a.txt")
    assert r.status_code == 500 and "저장하지 못했습니다" in r.json()["detail"]
    root.unlink()
    (root / ".gitignore").mkdir(parents=True)
    assert up("a.txt").status_code == 201
    r = up("a" * 251 + ".txt")  # 앞에 붙는 9자까지 255바이트를 넘는다
    assert r.status_code == 201 and r.json()["path"].endswith("a.txt") and Path(r.json()["path"]).is_file()

    async def cut_off():
        yield b"abc"
        raise ClientDisconnect

    with pytest.raises(ClientDisconnect):
        asyncio.run(client.app.state.runner.save_attachment(sess(client, sid), "b.txt", cut_off()))
    assert not list(root.rglob(".part-*"))


def test_name_skips_attachment_list(client, env):
    """첨부로 시작한 세션의 이름은 화면이 앞에 붙인 첨부 목록이 아니라 그 뒤 본문의 첫 줄"""
    login(client, env)
    for text, want in (("[첨부 파일]\n- /a/b.txt\n- /a/c.txt\n\n첨부 봐줘\n둘째 줄", "첨부 봐줘"), ("[첨부 파일]\n- /a/b.txt\n\n", "[첨부 파일]"),
                       ("[첨부 파일] 이 무엇인지 알려 줘", "[첨부 파일] 이 무엇인지 알려 줘")):
        sid = client.post("/api/sessions", json={}, headers=ORIGIN).json()["id"]
        assert send(client, sid, text).status_code < 300
        assert sess(client, sid).meta["name"] == want


def test_engine_specific_modes_and_models(client, env):
    login(client, env)
    # Claude는 acceptEdits 허용 · accept-edits 거절
    r = client.post("/api/sessions", json={"engine": "claude", "model": "sonnet", "permission_mode": "acceptEdits"},
                    headers=ORIGIN)
    assert r.status_code == 201 and r.json()["permission_mode"] == "acceptEdits"
    sid_c = r.json()["id"]
    assert client.post("/api/sessions", json={"engine": "claude", "model": "sonnet", "permission_mode": "accept-edits"},
                       headers=ORIGIN).status_code == 400
    assert settings(client, sid_c, permission_mode="accept-edits").status_code == 400

    # Antigravity는 모든 실측 모델(gemini-4-neon-low..xhigh 등) 및 accept-edits 허용 · acceptEdits 거절
    r2 = client.post("/api/sessions", json={"engine": "agy", "model": "gemini-4-neon-low", "effort": "low",
                                            "permission_mode": "accept-edits"}, headers=ORIGIN)
    assert r2.status_code == 201 and r2.json()["model"] == "gemini-4-neon-low"
    sid_a = r2.json()["id"]
    assert settings(client, sid_a, model="claude-opus-5-5-high", effort="high").status_code == 200
    assert settings(client, sid_a, permission_mode="acceptEdits").status_code == 400

    # 에이전트 전환 시 acceptEdits <-> accept-edits 자동 변환 및 max effort 보정
    sw = settings(client, sid_c, engine="agy", effort="max")
    assert sw.status_code == 200 and sw.json()["permission_mode"] == "accept-edits" and sw.json()["effort"] == "high"
    sw_back = settings(client, sid_c, engine="claude")
    assert sw_back.status_code == 200 and sw_back.json()["permission_mode"] == "acceptEdits"


def test_models_catalog_and_refresh(client, env):
    """모델 카탈로그 파싱 · haiku 지원 · POST /api/models/refresh 동적 모델 갱신 및 캐시"""
    login(client, env)

    # 1. parse_agy_models_output 단위 검증
    parsed = turns.parse_agy_models_output(
        "Fetching available models...\n"
        "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
        "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
        "gemini-pro-orchestrator\tOrchestrator (Carbon)\n"
        "claude-opus-5-5-medium\tClaude Opus 5.5 (Medium)\n"
    )
    assert [g["family"] for g in parsed] == ["gemini-4-neon", "gemini-pro-orchestrator", "claude-opus-5-5"]
    assert parsed[0]["efforts"] == ["low", "xhigh"] and parsed[0]["default_effort"] == "xhigh"
    assert parsed[1]["efforts"] == [] and parsed[1]["default_effort"] == ""
    assert parsed[2]["short"] == "Opus 5.5" and parsed[2]["default_effort"] == "medium"

    # 2. Claude haiku 모델 세션 생성 및 알 수 없는 모델 거절(422)
    r_haiku = client.post("/api/sessions", json={"engine": "claude", "model": "haiku"}, headers=ORIGIN)
    assert r_haiku.status_code == 201 and r_haiku.json()["model"] == "haiku"
    assert client.post("/api/sessions", json={"engine": "agy", "model": "gemini-5-nova-high"}, headers=ORIGIN).status_code == 422

    # 3. POST /api/models/refresh가 fake agy models 결과를 읽어 캐시와 동적 검증에 반영한다
    set_ctl(env, agy_models_raw=(
        "Fetching available models...\n"
        "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
        "gemini-5-nova-low\tGemini 5 Nova (Low)\n"
        "gemini-5-nova-high\tGemini 5 Nova (High)\n"
    ))
    ref = client.post("/api/models/refresh", headers=ORIGIN)
    assert ref.status_code == 200
    body = ref.json()["models"]
    assert any(r["family"] == "gemini-5-nova" and r["efforts"] == ["low", "high"] for r in body["agy"])
    assert any(r["id"] == "haiku" and "Haiku" in r["label"] for r in body["claude"])
    assert body["updated"] and (env.var / "models_cache.json").is_file()

    # 4. GET /api/sessions에 models 카탈로그 포함 + 새로 발견된 모델로 세션 생성 가능
    ls = client.get("/api/sessions").json()
    assert any(r["family"] == "gemini-5-nova" for r in ls["models"]["agy"])
    r_nova = client.post("/api/sessions", json={"engine": "agy", "model": "gemini-5-nova-high"}, headers=ORIGIN)
    assert r_nova.status_code == 201 and r_nova.json()["model"] == "gemini-5-nova-high"


def test_handoff_hybrid_summary(tmp_path, monkeypatch):
    """하이브리드 가지치기(자동 핵심 요약 + 최근 2~3턴 원문): 3턴 초과는 요약본 저장·첨부, 짧은 대화는 요약 호출 건너뜀"""
    sdir = tmp_path / "sess1"
    sdir.mkdir()
    s = Session(sdir, dict(turns.NEW_META, id="sess1", work_dir=str(tmp_path)))
    events = []
    for i in range(1, 6):
        events.append({"kind": "user", "data": {"text": f"질문 {i}"}})
        events.append({"kind": "claude", "data": {"type": "assistant", "parent_tool_use_id": None,
                                                   "message": {"id": f"m{i}", "content": [{"type": "text", "text": f"답변 {i}"}]}}})
    s.events = events

    runner = turns.Runner.__new__(turns.Runner)
    runner.cfg = {"claude_cmd": ["claude"]}
    seen_prompts = []

    def fake_run(argv, **kwargs):
        seen_prompts.append((argv, kwargs["input"].decode()))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"result": "목표: UI 개편\n결정: 시안 A"}).encode(), stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    prefix = runner._build_handoff_prefix(s)
    [(argv, p_text)] = seen_prompts
    assert "--model" in argv and "haiku" in argv and not any("질문" in a for a in argv)  # 대화 글은 명령줄(ps)에 없다
    assert "질문 1" in p_text and "질문 2" in p_text and "질문 5" not in p_text
    assert (sdir / "summary.md").read_text(encoding="utf-8") == "목표: UI 개편\n결정: 시안 A"
    assert "[이전 대화 핵심 요약" in prefix and "목표: UI 개편" in prefix
    assert "[최근 대화 원문" in prefix and "질문 3" in prefix and "질문 5" in prefix and "질문 1" not in prefix

    # 짧은 대화(<= 3턴, <= 8000자)이고 summary.md 없으면 요약기 호출 없이 기존 handoff_text 사용
    seen_prompts.clear()
    s_short = Session(tmp_path / "sess2", dict(turns.NEW_META, id="sess2", work_dir=str(tmp_path)))
    s_short.dir.mkdir()
    s_short.events = events[:4]
    short_prefix = runner._build_handoff_prefix(s_short)
    assert seen_prompts == [] and "질문 1" in short_prefix and "[이전 대화 핵심 요약" not in short_prefix


def test_handoff_summary_failure_keeps_middle_turns(tmp_path, monkeypatch):
    """두 번째 요약이 실패하면 옛 요약 + 최근 3턴이 아니라 원문 2만 자로(그 사이 턴이 빠지지 않게)"""
    s = Session(tmp_path, dict(turns.NEW_META, id="s", work_dir=str(tmp_path)))
    s.events = [{"kind": "user", "data": {"text": f"질문 {i}"}} for i in range(1, 9)]
    (tmp_path / "summary.md").write_text("옛 요약(질문 1까지)", encoding="utf-8")
    runner = turns.Runner.__new__(turns.Runner)
    runner.cfg = {"claude_cmd": ["claude"]}

    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 25)

    monkeypatch.setattr(subprocess, "run", slow)
    prefix = runner._build_handoff_prefix(s)
    assert all(f"질문 {i}" in prefix for i in range(1, 9))


def test_refused_send_does_not_summarize(client, env, monkeypatch):
    """이어받기가 켜진 채 거절될 보내기(도는 중 · 슬래시)는 요약(claude 1회)을 돌리기 전에 거절한다"""
    login(client, env)
    sid = make_session(client)
    settings(client, sid, handoff=True)
    built = []
    monkeypatch.setattr(turns.Runner, "_build_handoff_prefix", lambda self, s: built.append(1) or "")
    assert send(client, sid, "/compact").status_code == 400 and not built
    s = sess(client, sid)
    s.set(status="running")
    try:
        assert send(client, sid).status_code == 409 and not built
    finally:
        s.set(status="idle")


def test_unwritable_log_does_not_stop_boot(client, env):
    """중단된 세션 하나의 기록을 쓰지 못해도(디스크 가득 · 권한) 상황판은 뜬다"""
    login(client, env)
    sid = make_session(client)
    sess(client, sid).set(status="running")
    (env.var / "sessions" / sid / "log.jsonl").mkdir()  # 읽기 · 쓰기가 OSError
    with app_client(env) as c2:
        assert sess(c2, sid).meta["status"] == "idle"


def test_delete_archived_session(client, env):
    login(client, env)
    sid = make_session(client)
    assert client.post(f"/api/sessions/{sid}/delete", headers=ORIGIN).status_code == 409
    assert settings(client, sid, archived=True).status_code == 200
    r = client.post(f"/api/sessions/{sid}/delete", headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert all(s["id"] != sid for s in client.get("/api/sessions").json()["sessions"])
    assert not (env.var / "sessions" / sid).exists()
    assert client.post(f"/api/sessions/{sid}/delete", headers=ORIGIN).status_code == 404


def test_view_ask_user_question_claude_and_agy():
    """Claude AskUserQuestion · Antigravity ask_question 도구는 k='ask' 카드로 변환되고 빈 옵션이면 일반 도구로 남는다"""
    ev_claude = {
        "kind": "claude",
        "data": {
            "type": "assistant",
            "message": {
                "id": "m1",
                "content": [
                    {"type": "text", "text": "몇 가지 확인하겠습니다."},
                    {
                        "type": "tool_use",
                        "id": "tu_ask_1",
                        "name": "AskUserQuestion",
                        "input": {
                            "questions": [
                                {
                                    "header": "배포 방식",
                                    "question": "어떻게 배포할까요?",
                                    "multiSelect": False,
                                    "options": [
                                        {"label": "자동 재시작", "description": "서비스를 바로 재시작합니다"},
                                        {"label": "수동 확인", "description": "테스트만 돌리고 대기합니다"},
                                    ],
                                },
                                {
                                    "header": "검증",
                                    "question": "추가로 돌릴 검사를 고르세요.",
                                    "multiSelect": True,
                                    "options": [
                                        {"label": "pytest", "description": "백엔드 단위 테스트"},
                                        {"label": "CDP", "description": "실제 브라우저 확인"},
                                    ],
                                },
                            ]
                        },
                    },
                ],
            },
        },
    }
    res = turns.view(ev_claude)
    assert res[0] == {"k": "text", "id": "m1", "text": "몇 가지 확인하겠습니다."}
    assert res[1] == {
        "k": "ask",
        "id": "tu_ask_1",
        "questions": [
            {
                "header": "배포 방식",
                "question": "어떻게 배포할까요?",
                "multi": False,
                "options": [
                    {"label": "자동 재시작", "description": "서비스를 바로 재시작합니다"},
                    {"label": "수동 확인", "description": "테스트만 돌리고 대기합니다"},
                ],
            },
            {
                "header": "검증",
                "question": "추가로 돌릴 검사를 고르세요.",
                "multi": True,
                "options": [
                    {"label": "pytest", "description": "백엔드 단위 테스트"},
                    {"label": "CDP", "description": "실제 브라우저 확인"},
                ],
            },
        ],
    }

    ev_agy = {
        "kind": "agy",
        "data": {
            "event": "step_update",
            "step": {
                "step_id": "s_ask",
                "step_type": "toolCall",
                "status": "ACTIVE",
                "toolCall": {
                    "id": "agy_ask_1",
                    "toolName": "ask_question",
                    "args": {
                        "questions": [
                            {"question": "브라우저를 고르세요", "is_multi_select": True, "options": ["Chrome", "Edge"]}
                        ]
                    },
                },
            },
        },
    }
    assert turns.view(ev_agy) == [
        {
            "k": "ask",
            "id": "agy_ask_1",
            "questions": [
                {
                    "header": "",
                    "question": "브라우저를 고르세요",
                    "multi": True,
                    "options": [{"label": "Chrome", "description": ""}, {"label": "Edge", "description": ""}],
                }
            ],
        }
    ]

    # 질문/옵션이 없으면 일반 tool 카드로 폴백한다
    ev_empty = {
        "kind": "claude",
        "data": {"type": "assistant", "message": {"id": "m2", "content": [
            {"type": "tool_use", "id": "tu_ask_bad", "name": "AskUserQuestion", "input": {"questions": []}}
        ]}},
    }
    assert turns.view(ev_empty)[0]["k"] == "tool"


def test_view_exit_plan_mode_claude_and_agy():
    """Claude ExitPlanMode · Antigravity exit_plan_mode는 k='plan_exit' 계획 승인 카드로 변환된다"""
    ev_claude = {
        "kind": "claude",
        "data": {
            "type": "assistant",
            "message": {
                "id": "mp1",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_plan_1",
                        "name": "ExitPlanMode",
                        "input": {
                            "allowedPrompts": [
                                {"tool": "Bash", "prompt": "run pytest"},
                                {"tool": "", "prompt": ""},
                            ]
                        },
                    }
                ],
            },
        },
    }
    assert turns.view(ev_claude) == [
        {
            "k": "plan_exit",
            "id": "tu_plan_1",
            "plan": "",
            "plan_size": None,
            "allowed": [{"tool": "Bash", "prompt": "run pytest"}],
        }
    ]

    long_plan = "# 실행 계획\n" + ("세부 단계 설명 " * 500)
    ev_agy = {
        "kind": "agy",
        "data": {
            "event": "step_update",
            "step": {
                "step_id": "s_plan",
                "step_type": "toolCall",
                "status": "DONE",
                "toolCall": {
                    "id": "agy_plan_1",
                    "toolName": "exit_plan_mode",
                    "args": {"plan": long_plan},
                    "output": "waiting",
                },
            },
        },
    }
    short_view = turns.view(ev_agy, full=False)
    assert short_view[0]["k"] == "plan_exit" and short_view[0]["plan_size"] == len(long_plan.strip())
    assert short_view[1]["k"] == "res" and short_view[1]["id"] == "agy_plan_1"
    full_view = turns.view(ev_agy, full=True)
    assert full_view[0]["plan_size"] is None and full_view[0]["plan"] == long_plan.strip()




