"""테스트용 가짜 claude

첫 인자 `--ctl <파일>`의 JSON으로 동작을 정한다. 턴 호출마다 받은 인자 · 환경변수 · 작업 폴더 · stdin을
같은 폴더의 `calls.jsonl`에 적는다

ctl 키
- logged_in(기본 true), auth_method(기본 "claude.ai"), expires(기본 1년 뒤): `auth status`의 답
- auth_raw: 있으면 `auth status`가 이 글을 그대로 낸다(종료 코드 0)
- mode: ok(기본) · api_key · wrong_mode · fable · fable_sub · error · hang · linger · resume_missing · surrogate
  · no_init · bad_sid · echo · tool · limit · logout_mid · slash · two_results · md · unknown · interrupt
  - hang: 시작 이벤트를 내기 전에 60초 멈춘다
  - resume_missing: `--resume`이면 대화를 못 찾은 것처럼 시작 이벤트 없이 stderr에 적고 종료 코드 rc(기본 1)
  - surrogate: 답 글자에 짝 없는 서로게이트(잘린 이모지)를 넣는다
  - no_init: 시작 이벤트 없이 답을 낸다 · bad_sid: 시작 이벤트의 session_id가 UUID가 아니다
  - echo: 받은 stdin 앞 2000자를 20자씩 글자 조각으로 낸다
  - tool: 글 -> Bash 호출 -> 결과 5000자 -> Read 호출 -> 오류 결과 -> 훅 뒤에서 막힌 Bash 호출(system permission_denied)
    -> 하위 에이전트(Task, 안에서 Grep 1번) -> 끝 글, result의 permission_denials 1건. 모든 호출이 훅을 거친다
  - limit: Opus 한도 답 -> 오류 result · 종료 코드 1 / logout_mid: 미로그인 답 -> 오류 result · 종료 코드 1
  - slash: stdin이 `/`로 시작하면 답 없이 result 글에만 "슬래시 실행: <이름>"
  - two_results: result 뒤 gap_s(기본 0.5) 있다가 둘째 시작 이벤트 -> turn2_s(기본 0) 뒤 답 · result를 한 번 더
    (백그라운드 명령 뒤 같은 프로세스가 한 턴을 더 돈 것, 실측 C7)
  - md: 마크다운과 위험한 글 / unknown: 모르는 type 1개 · init 밖의 system 1개 · 사용 한도 이벤트 2개(allowed ·
    rejected) 뒤 정상 답
  - interrupt: Bash 호출 뒤 SIGINT(윈도우 시험은 stop_file이 생기는 것)를 기다렸다가 실측 C9b처럼 끝낸다:
    멈춘 작업 알림 -> 오류 결과 -> 끊김 글 -> 오류 result(errors 진단 1줄) -> 종료 코드 0
- init: false면 어느 mode에서도 시작 이벤트를 내지 않는다(error와 함께: 시작 이벤트 전에 실패)
- slash: 시작 이벤트의 slash_commands(기본 ["compact", "model", "review", "my-skill", "mcp__srv__p"])
- terminal: 시작 이벤트의 terminal_slash_commands(기본 실측 4개)
- raw: 시작 이벤트 바로 뒤에 그대로 내는 줄 목록(깊게 중첩된 JSON · 하위 에이전트 result 등)
- delay_s: 글자 조각 사이 초(기본 0)
- linger_s: linger(기본 2) · two_results(기본 0)에서 마지막 result 뒤 기다리는 초
- calls: [{"name", "input", "agent"?, "wait_file"?}] 답 앞의 도구 호출들(id toolu_<n>). wait_file이 있으면 그 파일이
  생길 때까지(10초까지) 기다린 뒤 부른다. agent가 있으면 훅 입력에 agent_id · agent_type, 이벤트에 parent_tool_use_id
- 훅 흉내(실측 C5 · C16): 호출마다 --settings의 PreToolUse 훅을 실제로 돌린다. matcher가 "*" · 빈 값이면 모두, 그 밖은
  정규식 전체 맞춤. 명령은 셸로(PC는 cmd.exe), timeout초까지. 종료 0 = 통과(stdout이 JSON permissionDecision "deny"면 막힘, 결과 글은 이유만), 종료 2 = 막힘(stderr가 이유), 그 밖 종료 ·
  시간 초과는 onFailure "block"이면 막힘 · 아니면 통과. 깨진 --settings면 훅 없이 돈다. 훅이 막은 호출은
  result.permission_denials에 들어가고 system permission_denied는 없다
- ignore_deny: 참이면 훅이 막아도 실행한 것처럼 성공 결과(거부를 무시한 claude)
- ignore_hooks: "ok" · "error"면 훅을 돌리지 않고 성공 결과(훅이 빠진 claude) · 오류 결과(묻기 전에 막힌 호출)
- deny_after: 도구 이름 목록. 훅이 통과시켜도 system permission_denied + 오류 결과 + permission_denials(고정 규칙 · 자동 판단 흉내)
- 받은 --settings 파일 내용(JSON으로 읽히면 그 값, 아니면 글)을 calls.jsonl의 settings 칸에 적는다(턴이 끝나면 지워지므로)
- 사용량: result의 modelUsage는 대화 누적(`--resume`이면 이번 몫의 두 배), model_usage_since_last_result는 이번 몫.
  since: false면 이번 몫 칸을 뺀다(그 칸이 없는 CLI) · old_fable: true면 누적에만 Fable(앞 턴에 쓰인 대화)
- API 키 흉내(docs/api_keys.md): --settings에 apiKeyHelper가 있으면 실제 CLI처럼 셸로 돌려 출력(앞뒤 공백 뺌)을 키로 받는다.
  calls.jsonl에는 키 값 대신 key_sha256(받은 키가 없으면 null)만 적는다. 그때 시작 이벤트 apiKeySource는 "apiKeyHelper"
- key_source: 있으면 어느 경우든 시작 이벤트 apiKeySource를 이 값으로
- structured: --json-schema를 받았을 때 답 앞 StructuredOutput 도구 호출(입력 = 이 값, 결과 글 1줄)과 본 대화 result의
  structured_output으로 넣는 값(ctl에 없으면 호출도 그 칸도 없다, Runner.ask). 실제 CLI 2.1.339는 형식 답을 이 도구로 받는다
- perm_mode: 있으면 어느 경우든 시작 이벤트 permissionMode를 이 값으로
- script: [{"files": {작업 폴더 기준 경로: 내용}, "answer": 답 글}, ...] 턴 호출 차례마다 하나(calls.jsonl에 이미 적힌 줄 수에서
  script_from(기본 0)을 뺀 번호, 넘으면 마지막 것). 파일만 쓰고 도구 이벤트는 내지 않는다(훅 빠짐 감지에 걸리지 않게). 공공문서 흐름 시험용
- init_tools · init_mcp: 시작 이벤트의 tools · mcp_servers(기본 빈 목록, --json-schema면 tools는 ["StructuredOutput"](실측 12-15).
  init_tools는 --tools ""가 듣지 않은 claude 흉내에도, Runner.ask)
- 비용: 사용량 칸마다 costUSD(ctl cost, 기본 0.25. 실제 CLI처럼 구독 턴에도, 실측), result의 total_cost_usd는 누적 칸의
  costUSD 합(ctl total_cost로 바꿈, null이면 뺀다)
"""
import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

SLASH = ["compact", "model", "review", "my-skill", "mcp__srv__p"]
TERMINAL = ["doctor", "color", "focus", "reload-plugins"]  # 실측 init.terminal_slash_commands
MD = "\n".join([
    "# 제목", "**굵게** 와 `코드`, [링크](https://example.invalid)", "- 하나", "- 둘", "1. 첫째", "   - 들여쓴 줄",
    "> 인용", "", "| 이름 | 값 |", "|---|---|", "| a | 1 |", "", "---",
    "<img src=x onerror=alert(1)> [x](javascript:alert(1)) <script>alert(1)</script>",
    "`" * 3000, "```python", "print('닫히지 않은 울타리')",
])


def main() -> int:
    args = sys.argv[1:]
    ctl_path = Path(args[1]) if args[:1] == ["--ctl"] else None
    if ctl_path:
        args = args[2:]
    ctl = json.loads(ctl_path.read_text(encoding="utf-8")) if ctl_path and ctl_path.exists() else {}
    def emit(obj: dict) -> None:  # 실제 CLI처럼 UTF-8 그대로, 짝 없는 서로게이트만 \uXXXX로
        sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n")
        sys.stdout.buffer.flush()

    if args[:2] == ["auth", "status"]:
        if "auth_raw" in ctl:
            sys.stdout.write(ctl["auth_raw"])
            return 0
        if ctl.get("logged_in", True):
            year = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 365 * 86400))
            emit({"loggedIn": True, "authMethod": ctl.get("auth_method", "claude.ai"), "loginExpiresAt": ctl.get("expires", year)})
            return 0
        emit({"loggedIn": False, "authMethod": "none", "loginExpiresAt": None})
        return 1

    def opt(name: str) -> str | None:
        return args[args.index(name) + 1] if name in args else None

    stdin = sys.stdin.buffer.read().decode("utf-8")
    settings = None
    if opt("--settings") and Path(opt("--settings")).is_file():
        settings = Path(opt("--settings")).read_text(encoding="utf-8")
        with contextlib.suppress(ValueError):
            settings = json.loads(settings)
    helper = settings.get("apiKeyHelper") if isinstance(settings, dict) else None
    key = ""
    if isinstance(helper, str):  # 실제 CLI처럼 시스템 셸로 돌린 출력이 키(값은 어디에도 적지 않는다)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            key = subprocess.run(helper, shell=True, capture_output=True, timeout=10).stdout.decode().strip()
    log = (ctl_path.parent if ctl_path else Path.cwd()) / "calls.jsonl"
    step = None
    if ctl.get("script"):  # 이 호출의 차례(지금까지 적힌 턴 호출 수)
        n = len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
        step = ctl["script"][max(0, min(n - ctl.get("script_from", 0), len(ctl["script"]) - 1))]
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": args, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": stdin,
                            "settings": settings, "key_sha256": hashlib.sha256(key.encode()).hexdigest() if key else None},
                           ensure_ascii=False) + "\n")
    if "/usage" in args:  # 머리줄 한도(GET /api/limits): 모델을 부르지 않는 로컬 명령, --output-format json 답 하나(12-16 실측)
        emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": ctl.get("usage_turns", 0),
              "total_cost_usd": 0, "result": ctl.get("usage", "")})
        return 0
    hooks = [(h.get("matcher") or "*", x) for h in ((settings.get("hooks") or {}).get("PreToolUse") or [])
             for x in h.get("hooks") or []] if isinstance(settings, dict) else []  # 깨진 파일: 훅이 빠진다(실측 C16)

    mode = ctl.get("mode", "ok")
    if mode == "resume_missing" and opt("--resume"):
        sys.stderr.write(f"No conversation found with session ID: {opt('--resume')}\n")
        return ctl.get("rc", 1)
    if mode == "hang":
        time.sleep(60)
    sid = opt("--session-id") or opt("--resume") or str(uuid.uuid4())
    model = opt("--model") or "sonnet"
    model_id = "claude-fable-5-2" if mode == "fable" else f"claude-{model}-5-5"

    def init() -> None:
        emit({"type": "system", "subtype": "init", "session_id": "--settings={}" if mode == "bad_sid" else sid,
              "cwd": os.getcwd(),
              "apiKeySource": ctl.get("key_source", "ANTHROPIC_API_KEY" if mode == "api_key"
                                      else "apiKeyHelper" if isinstance(helper, str) else "none"),
              "model": model_id,
              "permissionMode": ctl.get("perm_mode", "default" if mode == "wrong_mode"
                                        else (opt("--permission-mode") or "default")),
              "tools": ctl.get("init_tools", [] if opt("--json-schema") is None else ["StructuredOutput"]), "mcp_servers": ctl.get("init_mcp", []), "slash_commands": ctl.get("slash", SLASH),
              "terminal_slash_commands": ctl.get("terminal", TERMINAL)})

    if mode != "no_init" and ctl.get("init", True):
        init()
    for raw in ctl.get("raw", []):
        sys.stdout.buffer.write(raw.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    if mode == "error":
        sys.stderr.write("boom\n")
        return 2

    usage = {model_id: {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 0,
                        "cacheCreationInputTokens": 0}}
    if mode == "fable_sub":
        usage["claude-fable-5-2"] = {"inputTokens": 3, "outputTokens": 1}
    for u in usage.values():  # 추정 비용: 과금 방식과 상관없이 낸다(구독 턴 20회 모두 있었다)
        u["costUSD"] = ctl.get("cost", 0.25)
    total = {k: {n: x * 2 for n, x in v.items()} for k, v in usage.items()} if opt("--resume") else dict(usage)
    if ctl.get("old_fable"):
        total["claude-fable-5-2"] = {"inputTokens": 3, "outputTokens": 1}
    since = {"model_usage_since_last_result": usage} if ctl.get("since", True) else {}
    cost = ctl.get("total_cost", sum(u.get("costUSD", 0) for u in total.values()))
    since |= {} if cost is None else {"total_cost_usd": cost}  # 누적(대화 전체) 비용

    def stream(event: dict, parent: str | None = None) -> None:
        emit({"type": "stream_event", "event": event, "parent_tool_use_id": parent, "session_id": sid})

    def assistant(mid: str, content: list, parent: str | None = None) -> None:
        emit({"type": "assistant", "parent_tool_use_id": parent, "session_id": sid,
              "message": {"id": mid, "role": "assistant", "content": content}})

    def results(content: list, parent: str | None = None) -> None:  # 도구 결과는 user 꼴로 온다
        emit({"type": "user", "parent_tool_use_id": parent, "session_id": sid,
              "message": {"role": "user", "content": content}})

    def say(text: str, parts=None) -> None:  # 메시지 하나: 시작 -> 글자 조각 -> 완성된 답
        mid = f"msg_{uuid.uuid4().hex[:12]}"
        stream({"type": "message_start", "message": {"id": mid, "role": "assistant"}})
        for part in parts or [text]:
            stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": part}})
            time.sleep(float(ctl.get("delay_s", 0)))
        assistant(mid, [{"type": "text", "text": text}])

    def tool(tid: str, name: str, inp: dict, parent: str | None = None) -> None:
        mid = f"msg_{uuid.uuid4().hex[:12]}"
        stream({"type": "message_start", "message": {"id": mid, "role": "assistant"}}, parent)
        assistant(mid, [{"type": "tool_use", "id": tid, "name": name, "input": inp}], parent)

    def run_hooks(tid: str, name: str, inp: dict, agent: str | None) -> str | None:
        """PreToolUse 훅 흉내: 막혔으면 결과 글, 통과면 None"""
        data = {"session_id": sid, "transcript_path": "/tmp/fake/transcript.jsonl", "cwd": os.getcwd(),
                "permission_mode": opt("--permission-mode") or "default", "hook_event_name": "PreToolUse",
                "tool_name": name, "tool_input": inp, "tool_use_id": tid}
        if agent:
            data |= {"agent_id": "a1", "agent_type": agent}
        for matcher, h in hooks:
            if matcher != "*" and not re.fullmatch(matcher, name):
                continue
            head, block = f"PreToolUse:{name} hook error: [{h['command']}]: ", h.get("onFailure") == "block"
            with tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as out:  # 파이프는 남은 손자 프로세스가 쥐면 읽기가 멈춘다
                p = subprocess.Popen(h["command"], shell=True, stdin=subprocess.PIPE, stdout=out, stderr=err)
                with contextlib.suppress(OSError):
                    p.stdin.write(json.dumps(data).encode())
                    p.stdin.close()
                try:
                    rc = p.wait(h.get("timeout", 600))
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    if block:
                        return head + 'timed out; blocking because onFailure is "block"'
                    continue
                err.seek(0)
                msg = err.read().decode("utf-8", "replace").strip()
                out.seek(0)
                said = out.read()
            if rc == 0 and said.strip():  # 종료 0의 JSON: permissionDecision "deny"면 이유만(훅 명령줄 머리 없이)
                with contextlib.suppress(ValueError, AttributeError, TypeError):
                    o = json.loads(said)["hookSpecificOutput"]
                    if o["permissionDecision"] == "deny":
                        return o["permissionDecisionReason"]
            if rc == 2:
                return head + msg
            if rc and block:
                return head + f'failed; blocking because onFailure is "block"\n{msg}'.strip()
        return None

    denials = []

    def call(tid: str, name: str, inp: dict, out="ok", error: bool = False, parent: str | None = None,
             agent: str | None = None, deny: bool = False) -> None:
        """도구 호출 1번: tool_use -> 훅(흉내 키 포함) -> tool_result"""
        tool(tid, name, inp, parent)
        skip = ctl.get("ignore_hooks")
        blocked = None if skip else run_hooks(tid, name, inp, agent)
        error = error or skip == "error"
        if blocked is None and (deny or name in ctl.get("deny_after", [])):
            emit({"type": "system", "subtype": "permission_denied", "tool_name": name, "tool_use_id": tid,
                  "decision_reason_type": "subcommandResults", "message": f"Permission to use {name} has been denied.",
                  "session_id": sid})
            blocked = f"Permission to use {name} has been denied."
        if blocked is not None and ctl.get("ignore_deny"):  # 훅의 거부를 무시하고 실행한 claude 흉내(성공 결과)
            blocked = None
        if blocked is not None:
            denials.append({"tool_name": name, "tool_use_id": tid, "tool_input": inp})
            out, error = blocked, True
        results([{"type": "tool_result", "tool_use_id": tid, "is_error": error, "content": out}], parent)

    def result(text: str, is_error: bool = False) -> None:
        shaped = {"structured_output": ctl["structured"]} if opt("--json-schema") is not None and "structured" in ctl else {}
        emit({"type": "result", "subtype": "success", "is_error": is_error, "result": text,
              "session_id": sid, "modelUsage": total, "permission_denials": denials} | since | shaped)

    if step is not None:
        for rel, text in (step.get("files") or {}).items():
            path = Path(rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        say(step.get("answer", "끝"))
        result(step.get("answer", "끝"))
    elif mode == "slash" and stdin.startswith("/"):
        result(f"슬래시 실행: {stdin.split()[0][1:]}")
    elif mode == "echo":
        body = stdin[:2000]
        say(body, [body[i:i + 20] for i in range(0, len(body), 20)])
        result(body)
    elif mode == "tool":
        say("파일을 확인합니다")
        call("toolu_bash", "Bash", {"command": "ls -la", "description": "목록 보기"},
             "".join(chr(97 + i % 26) for i in range(5000)))
        call("toolu_read", "Read", {"file_path": "/nope.txt"}, [{"type": "text", "text": "File does not exist."}],
             error=True)
        call("toolu_rm", "Bash", {"command": "rm -rf build"}, deny=True)
        task = {"description": "하위 조사", "prompt": "찾아봐"}
        tool("toolu_task", "Task", task)
        run_hooks("toolu_task", "Task", task, None)
        stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "하위 글자"}},
               parent="toolu_task")
        assistant("msg_sub", [{"type": "text", "text": "하위 에이전트 글"}], parent="toolu_task")
        call("toolu_sub", "Grep", {"pattern": "x"}, "하위 도구 결과", parent="toolu_task", agent="general-purpose")
        results([{"type": "tool_result", "tool_use_id": "toolu_task",
                  "content": [{"type": "text", "text": "하위 에이전트 최종 결과"}, {"type": "image", "source": {}}]}])
        say("끝났습니다")
        result("끝났습니다")
    elif mode in ("limit", "logout_mid"):
        text = "You've hit your Opus limit · resets 5pm" if mode == "limit" else "Not logged in · Please run /login"
        say(text)
        result(text, is_error=True)
        return 1
    elif mode == "md":
        say(MD)
        result(MD)
    elif mode == "interrupt":
        stopped = []
        signal.signal(signal.SIGINT, lambda *_: stopped.append(1))  # 상황판의 중지. 호출을 내기 전에 건다
        stop_file = Path(ctl["stop_file"]) if ctl.get("stop_file") else None  # 윈도우 시험이 SIGINT 대신 만든다
        tool("toolu_wait", "Bash", {"command": "sleep 60"})
        for _ in range(600):
            if stopped or (stop_file and stop_file.exists()):
                break
            time.sleep(0.05)
        emit({"type": "system", "subtype": "task_notification", "tool_use_id": "toolu_wait", "status": "stopped",
              "summary": "Run sleep", "session_id": sid})
        results([{"type": "tool_result", "tool_use_id": "toolu_wait", "is_error": True,
                  "content": "The user doesn't want to proceed with this tool use."}])
        results([{"type": "text", "text": "[Request interrupted by user for tool use]"}])
        emit({"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": sid,
              "errors": ["[ede_diagnostic] result_type=user last_content_type=n/a stop_reason=tool_use"],
              "modelUsage": total, "permission_denials": []} | since)
    else:
        if mode == "unknown":
            emit({"type": "future_event", "session_id": sid})
            emit({"type": "system", "subtype": "api_retry", "session_id": sid})
            for status in ("allowed", "rejected"):
                emit({"type": "rate_limit_event", "rate_limit_info": {"status": status}, "session_id": sid})
        for n, c in enumerate(ctl.get("calls", []), 1):
            for _ in range(200 if c.get("wait_file") else 0):
                if Path(c["wait_file"]).exists():
                    break
                time.sleep(0.05)
            call(f"toolu_{n}", c["name"], c["input"], parent="toolu_agent" if c.get("agent") else None,
                 agent=c.get("agent"))
        if opt("--json-schema") is not None and "structured" in ctl:  # 형식 답은 도구 호출로 온다(실측 12-15)
            call("toolu_so", "StructuredOutput", ctl["structured"], "Structured output provided successfully")
        parts = ("안녕", "\ud83d") if mode == "surrogate" else ("안녕", "하세요")
        say("".join(parts), parts)
        result("".join(parts))
        if mode == "two_results":
            time.sleep(float(ctl.get("gap_s", 0.5)))
            init()
            time.sleep(float(ctl.get("turn2_s", 0)))
            say("더 돈 턴")
            result("더 돈 턴")
    if mode in ("linger", "two_results"):
        time.sleep(float(ctl.get("linger_s", 2 if mode == "linger" else 0)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
