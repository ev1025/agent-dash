"""PC 로그온 때 상황판 터널(ssh -N <별칭>)을 띄워 두고 끊기면 다시 잇는다(작업 스케줄러 "agent-dash 터널", pythonw, 표준 라이브러리만)

- 로컬 포트 · 서버 소켓은 ~/.ssh/config 별칭의 LocalForward가 정한다(PC 별칭 agent-dash = 127.0.0.1:1025). --port는 그 포트가
  열렸는지 보는 데만 쓴다. ExitOnForwardFailure라 포트는 인증을 통과한 뒤에만 열린다: 열렸으면 "붙었다"
- 인증 실패가 쌓이면 서버가 IP를 막을 수 있다(예: fail2ban)
  - 인증 · 호스트 키 오류: 다시 시도하지 않고 끝낸다(다음 로그온 때 다시 시작)
  - 붙었다가 끊긴 것(잠자기 · 망 바뀜 · 서버 재시작): 5초 뒤 다시
  - 붙기 전 실패 중 서버에 닿기 전 것(망 없음 · 이름 못 풂 · 시간 초과 · 거절): 기다림을 5초부터 두 배씩, 10분까지 늘려 가며 다시 시도
  - 붙기 전 실패 중 그 밖의 것(서버가 끊음 등): 1시간에 3번이면 끝낸다
- 포트를 이미 다른 것이 잡고 있으면(손으로 띄운 터널 등) ssh를 띄우지 않고 1분마다 확인만
- 기록은 이 폴더의 tunnel.local.log, ssh가 남긴 글은 tunnel.local.err(둘 다 git 제외). ssh의 글을 파이프로 받으면
  오래 도는 터널에서 파이프가 차 ssh가 멈출 수 있어 파일로 받는다
- 끄기: 작업 스케줄러에서 작업 끝내기 -> 남은 ssh는 명령줄에 별칭이 든 것만 끈다
"""
import argparse
import datetime
import shutil
import socket
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "tunnel.local.log"
ERR = HERE / "tunnel.local.err"
SSH = r"C:\Program Files\Git\usr\bin\ssh.exe"  # Git에 든 ssh(예약 작업에서 키 접속이 됨). 없으면 PATH의 ssh
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 창 없이 도는 예약 작업에서 콘솔 창이 뜨지 않게
# 포트를 못 잡은 것을 먼저 본다: 윈도우는 bind 실패도 "Permission denied"로 내는데 그때는 인증을 이미 통과했다
BUSY = ("cannot listen to port", "Could not request local forwarding", "Address already in use")
AUTH = ("Permission denied", "Too many authentication failures", "Host key verification failed",
        "REMOTE HOST IDENTIFICATION HAS CHANGED", "Authentication failed")
OFFLINE = ("Could not resolve hostname", "Network is unreachable", "No route to host", "Connection timed out",
           "Connection refused")
LOG_MAX = 200_000


def classify(err: str) -> str:
    """ssh가 끝나며 남긴 글로 끊긴 이유를 가른다: busy · auth · offline · other"""
    for kind, marks in (("busy", BUSY), ("auth", AUTH), ("offline", OFFLINE)):
        if any(m in err for m in marks):
            return kind
    return "other"


def command(ssh: str, alias: str) -> list:
    """묻지 않고(BatchMode) · 포트를 못 잡으면 끝내고 · 죽은 연결은 약 90초 안에 끝나는 터널 명령"""
    return [ssh, "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3", alias]


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def write_log(path: Path, msg: str) -> None:
    """한 줄 덧붙이고, 커지면 뒤쪽 절반만 남긴다"""
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n"
    try:
        if path.exists() and path.stat().st_size > LOG_MAX:
            path.write_bytes(path.read_bytes()[-LOG_MAX // 2:].split(b"\n", 1)[-1])  # 잘린 첫 줄은 버림
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass  # 기록을 못 써도 터널은 계속


def session(cmd: list, port: int, err_path: Path, poll: float) -> tuple:
    """ssh를 한 번 띄워 끝날 때까지 기다린다 -> (종료 코드, 붙었는지, ssh가 남긴 글)"""
    with err_path.open("wb") as err:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                             creationflags=NO_WINDOW)
        up = False
        while True:
            try:
                code = p.wait(timeout=poll)
                break
            except subprocess.TimeoutExpired:
                # ponytail: 붙었는지 보려고 포트에 한 번 연결한다(서버 소켓까지 빈 연결 1개). 붙은 뒤로는 보지 않음
                up = up or port_open(port)
    data = err_path.read_bytes()[-4000:]
    return code, up, data.decode("utf-8", "replace").strip()


def run(cmd: list, port: int, log, sleep=time.sleep, clock=time.monotonic, rounds=None, err_path=ERR, poll=2.0):
    """터널을 띄우고 끊기면 규칙대로 다시 잇는다. 멈추면 그 이유(auth · other), rounds를 다 돌면 None"""
    wait, fails, busy_logged, n = 5, [], False, 0
    while rounds is None or n < rounds:
        n += 1
        if port_open(port):
            if not busy_logged:
                log(f"127.0.0.1:{port}가 이미 열려 있어 1분마다 확인만 함(손으로 띄운 터널 등)")
                busy_logged = True
            sleep(60)
            continue
        busy_logged = False
        t0 = clock()
        code, up, err = session(cmd, port, err_path, poll)
        t1 = clock()
        kind = classify(err)
        last = err.splitlines()[-1][:200] if err else ""
        log(f"ssh 끝남(코드 {code}, {t1 - t0:.0f}초, {'붙었다 끊김' if up else '못 붙음'}, {kind}): {last}")
        if kind == "auth":
            log("인증 · 호스트 키 오류라 다시 잇지 않고 끝냄(인증 실패가 쌓이면 서버가 IP를 막을 수 있음). 고친 뒤 작업을 다시 실행")
            return "auth"
        if up:
            wait = 5
            sleep(5)
            continue
        if kind == "busy":
            sleep(60)
            continue
        if kind == "other":
            fails = [t for t in fails if t1 - t < 3600] + [t1]
            if len(fails) >= 3:
                log("붙기 전에 끊긴 것이 1시간에 3번이라 끝냄(인증 실패 누적을 막으려고). 기록을 보고 작업을 다시 실행")
                return "other"
        sleep(wait)
        wait = min(wait * 2, 600)
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--alias", default="agent-dash")
    ap.add_argument("--port", type=int, default=1025)
    ap.add_argument("--ssh", default=SSH if Path(SSH).exists() else shutil.which("ssh") or SSH)
    a = ap.parse_args()
    log = lambda m: write_log(LOG, m)  # noqa: E731
    log(f"시작: {a.alias} -> 127.0.0.1:{a.port}")
    try:
        log(f"멈춤: {run(command(a.ssh, a.alias), a.port, log)}")
    except OSError as e:  # 창 없이 돌아 예외가 보이지 않으므로 기록에 남긴다
        log(f"멈춤: ssh를 띄우지 못함({a.ssh}): {e}")


if __name__ == "__main__":
    main()
