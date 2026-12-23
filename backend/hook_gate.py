"""PreToolUse 훅: stdin(훅 입력) -> 상황판 소켓에 표지와 함께 한 줄로 묻는다 -> 허용 답이면 종료 0(출력 없음),
그 밖은 모두 막힘: stdout에 JSON 거부(permissionDecision "deny" + 이유)를 내고 종료 0(Claude Code가 훅 명령줄 없이 이유만
보인다). stdout을 못 쓰면 이유를 stderr에 적고 종료 2. 거부가 무시돼 실행되면 상황판이 턴을 멈춘다(turns._check_results)

명령(턴 설정 파일): <파이썬> -I -S hook_gate.py <주소> <표지> || exit 2
주소: unix:<소켓 경로>, AF_UNIX가 없는 PC 시험은 tcp:127.0.0.1:<포트>. 표준 라이브러리만 쓴다(-S)
"""
import json
import os
import socket
import sys
import time

MAX_IN = 8 << 20  # 훅 입력(질의)
MAX_OUT = 4096  # 답 한 줄
FALLBACK = "상황판에 묻지 못해 막았습니다(꺼졌거나 응답 없음)"


def ask(addr: str, line: bytes, deadline: float) -> bytes:
    """질의 한 줄을 보내고 답 한 줄을 받는다. 연결 · 보내기 · 받기 모두 남은 시간만 쓴다"""
    kind, _, where = addr.partition(":")
    if kind == "unix" and where:
        sock, target = socket.socket(socket.AF_UNIX), where
    elif kind == "tcp":
        host, _, port = where.rpartition(":")
        sock, target = socket.socket(), (host, int(port))
    else:
        raise ValueError("주소 모양")

    def left() -> float:
        t = deadline - time.monotonic()
        if t <= 0:
            raise TimeoutError
        return t

    with sock:
        sock.settimeout(left())
        sock.connect(target)
        sock.settimeout(left())
        sock.sendall(line)
        data = b""
        while b"\n" not in data:
            sock.settimeout(left())  # 1바이트씩 흘리는 답에도 전체 마감
            chunk = sock.recv(MAX_OUT + 1)
            if not chunk:
                break
            data += chunk
            if len(data) > MAX_OUT:
                raise ValueError("답이 깁니다")
    return data.split(b"\n")[0]


def write_out(obj: dict) -> bool:
    try:
        out = json.dumps(obj, ensure_ascii=False).encode("utf-8", "replace") + b"\n"
        while out:
            out = out[os.write(1, out):]
        return True
    except BaseException:  # noqa: BLE001
        return False


def write_err(reason: str) -> None:
    try:
        sys.stderr.buffer.write((reason + "\n").encode("utf-8", "replace"))
        sys.stderr.flush()
    except BaseException:  # noqa: BLE001
        pass


def run_agy() -> None:
    addr = os.environ.get("AGENT_DASH_HOOK_ADDR")
    tok = os.environ.get("AGENT_DASH_TURN_TOKEN")
    if not addr or not tok:
        os._exit(0 if write_out({}) else 2)
    reply, code = {"decision": "deny", "reason": FALLBACK}, 2
    try:
        deadline = time.monotonic() + 3
        if len(sys.argv) != 2:
            raise ValueError("인자 수")
        raw = sys.stdin.buffer.read(MAX_IN + 1)
        hook = json.loads(raw) if len(raw) <= MAX_IN else None
        if not isinstance(hook, dict):
            raise ValueError("훅 입력 모양")
        ev_name = hook.get("eventName") or hook.get("hook_event_name")
        if ev_name == "SessionStart":
            rules_file = os.environ.get("AGENT_DASH_RULES_FILE")
            text = ""
            if rules_file:
                try:
                    with open(rules_file, "r", encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    text = ""
            reply = {"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {}
        else:
            msg = json.dumps({"turn": tok, "engine": "agy", "hook": hook}).encode() + b"\n"
            answer = json.loads(ask(addr, msg, deadline))
            if isinstance(answer, dict) and answer.get("allow") is True:
                reply = {}
            elif isinstance(answer, dict) and isinstance(answer.get("reason"), str) and answer["reason"]:
                reply = {"decision": "deny", "reason": answer["reason"][:500]}
    except BaseException:  # noqa: BLE001
        pass
    finally:
        if write_out(reply):
            code = 0
        else:
            write_err(str(reply.get("reason") or FALLBACK))
    os._exit(code)


if sys.argv[1:2] == ["--agy"]:
    run_agy()

code, reason = 2, FALLBACK  # 허용 답을 받았을 때만 0
try:
    deadline = time.monotonic() + 3  # 상황판 처리기 2초 < 이 마감 < Claude Code 훅 시간 제한 5초
    if len(sys.argv) != 3:  # 셸 없이 돌면 꼬리 "|| exit 2"가 인자로 와서 여기서 막힌다
        raise ValueError("인자 수")
    raw = sys.stdin.buffer.read(MAX_IN + 1)
    hook = json.loads(raw) if len(raw) <= MAX_IN else None
    if not isinstance(hook, dict):  # stdin 이상은 묻지 않고 막는다
        raise ValueError("훅 입력 모양")
    answer = json.loads(ask(sys.argv[1], json.dumps({"turn": sys.argv[2], "hook": hook}).encode() + b"\n", deadline))
    if isinstance(answer, dict) and answer.get("allow") is True:
        code = 0
    elif isinstance(answer, dict) and isinstance(answer.get("reason"), str) and answer["reason"]:
        reason = answer["reason"][:500]
except BaseException:  # noqa: BLE001  어떤 실패도 막힘(code 2 그대로)
    pass
finally:
    if code:
        deny = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}
        if write_out(deny):
            code = 0
        else:
            write_err(reason)
    os._exit(code)  # try 안의 sys.exit가 잡혀 뒤집히지 않게
