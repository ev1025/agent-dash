"""테스트용 가짜 Antigravity CLI(agy)

첫 인자 `--ctl <파일>`의 JSON으로 동작을 정한다. 턴 호출마다 받은 인자 · 환경변수 · 작업 폴더 · stdin ·
--settings · .agents/hooks.json을 같은 폴더의 `calls.jsonl`에 적는다.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

AGY_SLASH = ["plan", "compact", "goal", "boost", "grill-me", "learn", "teamwork", "exit", "credits"]


def main() -> int:
    args = sys.argv[1:]
    ctl_path = Path(args[1]) if args[:1] == ["--ctl"] else None
    if ctl_path:
        args = args[2:]
    ctl = json.loads(ctl_path.read_text(encoding="utf-8")) if ctl_path and ctl_path.exists() else {}

    def emit(obj: dict) -> None:
        sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n")
        sys.stdout.buffer.flush()

    if args[:1] == ["models"]:
        if "agy_models_raw" in ctl:
            sys.stdout.write(ctl["agy_models_raw"])
            return 0
        sys.stdout.write(
            "Fetching available models...\n"
            "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
            "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
            "gemini-4-carbon-low\tGemini 4 Carbon (Low)\n"
            "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\n"
            "gemini-4-carbon-high\tGemini 4 Carbon (High)\n"
        )
        return 0

    if args[:2] == ["login", "--status"]:
        if "agy_login_raw" in ctl:
            sys.stdout.write(ctl["agy_login_raw"])
            return 0
        if ctl.get("agy_logged_in", True):
            sys.stdout.write("Logged in as user@example.invalid\n")
            return 0
        sys.stderr.write("Not logged in\n")
        return 1

    def opt(name: str) -> str | None:
        return args[args.index(name) + 1] if name in args else None

    stdin = sys.stdin.buffer.read().decode("utf-8", "replace")
    user_text = stdin
    with contextlib.suppress(ValueError, TypeError, AttributeError):
        msg = json.loads(stdin.strip())
        if isinstance(msg, dict) and isinstance(msg.get("message"), dict):
            user_text = str(msg["message"].get("content", ""))

    settings = None
    if opt("--settings") and Path(opt("--settings")).is_file():
        settings = Path(opt("--settings")).read_text(encoding="utf-8")
        with contextlib.suppress(ValueError):
            settings = json.loads(settings)

    hooks_path = Path.cwd() / ".agents" / "hooks.json"
    hooks_file = None
    if hooks_path.is_file():
        with contextlib.suppress(OSError, ValueError):
            hooks_file = json.loads(hooks_path.read_text(encoding="utf-8"))

    def run_hook_cmd(cmd: str, payload: dict, timeout: float = 5) -> tuple[int, str, str]:
        with tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as out:
            p = subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE, stdout=out, stderr=err)
            with contextlib.suppress(OSError):
                p.stdin.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                p.stdin.close()
            try:
                rc = p.wait(timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                return -1, "", "timed out"
            out.seek(0)
            err.seek(0)
            return rc, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")

    sid = opt("--conversation") or str(uuid.uuid4())
    session_start_out = []
    if isinstance(hooks_file, dict):
        for group in hooks_file.values():
            if not isinstance(group, dict) or group.get("enabled") is False:
                continue
            for entry in group.get("SessionStart") or []:
                for h in (entry.get("hooks") if isinstance(entry, dict) else None) or []:
                    rc, out, _ = run_hook_cmd(
                        h["command"],
                        {"eventName": "SessionStart", "cwd": os.getcwd(), "conversationId": sid},
                        h.get("timeout", 5),
                    )
                    with contextlib.suppress(ValueError):
                        session_start_out.append({"rc": rc, "out": json.loads(out)})

    log = (ctl_path.parent if ctl_path else Path.cwd()) / "calls.jsonl"
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "engine": "agy",
            "argv": args,
            "env": dict(os.environ),
            "cwd": os.getcwd(),
            "stdin": stdin,
            "text": user_text,
            "settings": settings,
            "hooks_file": hooks_file,
            "session_start": session_start_out,
        }, ensure_ascii=False) + "\n")

    mode = ctl.get("agy_mode", ctl.get("mode", "ok"))
    if mode == "resume_missing" and opt("--conversation"):
        sys.stderr.write(f"Conversation not found: {opt('--conversation')}\n")
        return ctl.get("rc", 1)
    if mode == "hang":
        time.sleep(60)
    if mode == "fail":
        sys.stderr.write("agy failed\n")
        return ctl.get("rc", 2)

    model = opt("--model") or "gemini-4-carbon-high"
    perm = opt("--mode") or "auto"
    if mode != "no_init" and ctl.get("init", True):
        cid = "--bad" if mode == "bad_sid" else sid
        emit({
            "event": "init",
            "conversation_id": cid,
            "model": "gemini-unknown" if mode == "unknown_init" else model,
            "mode": "default" if mode == "wrong_mode" else perm,
            "cwd": os.getcwd(),
            "slash_commands": ctl.get("agy_slash", AGY_SLASH),
        })
    for raw in ctl.get("raw", []):
        sys.stdout.buffer.write(raw.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    if mode == "error":
        sys.stderr.write("agy boom\n")
        return 2

    def say(text: str, parts=None) -> None:
        step_id = f"step_{uuid.uuid4().hex[:8]}"
        for part in parts or [text]:
            emit({"event": "step_update", "step_update": {
                "step_id": step_id, "step_type": "plannerResponse", "status": "ACTIVE", "text_delta": part}})
            time.sleep(float(ctl.get("delay_s", 0)))
        emit({"event": "step_update", "step_update": {
            "step_id": step_id, "step_type": "plannerResponse", "status": "DONE",
            "plannerResponse": {"response": text}}})

    def run_hooks(tid: str, name: str, inp: dict) -> str | None:
        if not isinstance(hooks_file, dict):
            return None
        payload = {"eventName": "PreToolUse", "cwd": os.getcwd(), "tool_use_id": tid,
                   "toolCall": {"id": tid, "toolName": name, "args": inp}}
        for group in hooks_file.values():
            if not isinstance(group, dict) or group.get("enabled") is False:
                continue
            for entry in group.get("PreToolUse") or []:
                matcher = (entry.get("matcher") or "*") if isinstance(entry, dict) else "*"
                if matcher != "*" and not re.fullmatch(matcher, name):
                    continue
                for h in (entry.get("hooks") if isinstance(entry, dict) else None) or []:
                    rc, out, _ = run_hook_cmd(h["command"], payload, h.get("timeout", 5))
                    if rc != 0:
                        return "PreToolUse hook error"
                    try:
                        parsed = json.loads(out)
                    except ValueError:
                        return "PreToolUse hook invalid JSON"
                    if not isinstance(parsed, dict):
                        return "PreToolUse hook invalid payload"
                    if parsed.get("decision") == "deny":
                        return str(parsed.get("reason") or "denied")
        return None

    def call(tid: str, name: str, inp: dict, out="ok", error: bool = False) -> None:
        emit({"event": "step_update", "step_update": {
            "step_id": tid, "step_type": "tool", "status": "ACTIVE",
            "toolCall": {"id": tid, "toolName": name, "args": inp}}})
        skip = ctl.get("ignore_hooks")
        blocked = None if skip else run_hooks(tid, name, inp)
        error = error or skip == "error"
        if blocked is not None and not ctl.get("ignore_deny"):
            out, error = blocked, True
        emit({"event": "step_update", "step_update": {
            "step_id": tid, "step_type": "tool", "status": "DONE",
            "toolCall": {"id": tid, "toolName": name, "args": inp},
            "result": out, "is_error": error}})

    def result(text: str, is_error: bool = False, error_msg: str | None = None) -> None:
        res = {"status": "ERROR" if is_error else "SUCCESS", "is_error": is_error, "response": text,
               "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        if error_msg:
            res["error"] = error_msg
        emit({"event": "result", "result": res})

    if mode == "slash" and user_text.startswith("/"):
        result(f"슬래시 실행: {user_text.split()[0][1:]}")
    elif mode == "echo":
        body = user_text[:2000]
        say(body, [body[i:i + 20] for i in range(0, len(body), 20)])
        result(body)
    elif mode == "tool_use" or ctl.get("calls"):
        items = ctl.get("calls") or [{"name": "run_command", "input": {"CommandLine": "git status"}}]
        for n, c in enumerate(items, 1):
            for _ in range(200 if c.get("wait_file") else 0):
                if Path(c["wait_file"]).exists():
                    break
                time.sleep(0.05)
            call(f"step_{n}", c["name"], c["input"], out=c.get("out", "ok"), error=bool(c.get("error")))
        say("도구 실행 완료")
        result("도구 실행 완료")
    elif mode == "limit":
        msg = "Quota exceeded: rate limit reached"
        say(msg)
        result(msg, is_error=True, error_msg=msg)
        return 1
    elif mode == "login_needed":
        msg = "Not logged in. Please run agy login --no-browser"
        result(msg, is_error=True, error_msg=msg)
        return 1
    else:
        parts = ("안녕", "\ud83d") if mode == "surrogate" else ("안녕", "하세요")
        say("".join(parts), parts)
        result("".join(parts))
    if mode == "linger":
        time.sleep(float(ctl.get("linger_s", 2)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
