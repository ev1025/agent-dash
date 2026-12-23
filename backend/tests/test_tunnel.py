"""deploy/tunnel.py(PC 예약 작업: 로그온 때 상황판 터널을 띄워 두고 끊기면 다시 잇기)의 다시 잇기 · 멈춤 규칙

서버가 인증 실패가 쌓인 IP를 막을 수 있으므로(예: fail2ban), 인증 오류는 한 번에 멈추고 이유 모를 짧은 끊김도 3번이면 멈춰야 한다
"""
import importlib.util
import json
import socket
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("tunnel", Path(__file__).resolve().parents[2] / "deploy" / "tunnel.py")
tunnel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tunnel)


@pytest.mark.parametrize("err, kind", [
    ("Permission denied (publickey).", "auth"),
    ("Received disconnect from x port 22:2: Too many authentication failures", "auth"),
    ("Host key verification failed.", "auth"),
    ("@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@", "auth"),
    # 윈도우에서 쓰는 포트를 잡으면 bind가 Permission denied로 나온다: 인증 오류로 읽으면 안 된다(인증은 이미 통과)
    ("bind [127.0.0.1]:1025: Permission denied\r\nchannel_setup_fwd_listener_tcpip: cannot listen to port: 1025\r\n"
     "Could not request local forwarding.", "busy"),
    ("bind [127.0.0.1]:1025: Address already in use", "busy"),
    ("ssh: Could not resolve hostname x: Name or service not known", "offline"),
    ("ssh: connect to host x port 22: Connection timed out", "offline"),
    ("ssh: connect to host x port 22: Network is unreachable", "offline"),
    ("ssh: connect to host x port 22: Connection refused", "offline"),
    ("Timeout, server x not responding.", "other"),
    ("kex_exchange_identification: Connection closed by remote host", "other"),
    ("", "other"),
])
def test_classify(err, kind):
    assert tunnel.classify(err) == kind


class Fake:
    """시계 · 잠자기 · 기록을 대신한다. 시계는 잠잔 만큼만 간다(ssh가 돈 시간은 0)"""

    def __init__(self):
        self.t, self.sleeps, self.lines, self.reads = 0.0, [], [], 0

    def clock(self):
        self.reads += 1
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def log(self, msg):
        self.lines.append(msg)


FAKE_SSH = """import json, socket, sys, time
plan, port = sys.argv[1], int(sys.argv[2])
steps = json.load(open(plan, encoding="utf-8"))
n = int(open(plan + ".n").read()) if __import__("os").path.exists(plan + ".n") else 0
open(plan + ".n", "w").write(str(n + 1))
up, msg = steps[min(n, len(steps) - 1)]
if up:  # 인증을 통과해 포트를 연 척: 잠깐 열어 두었다 닫는다
    s = socket.socket(); s.bind(("127.0.0.1", port)); s.listen(); time.sleep(0.6); s.close()
sys.stderr.write(msg)
sys.exit(255)
"""


def run(tmp_path, steps, rounds, f=None, port=None):
    """steps: 회마다 [붙었는지, ssh가 남길 글]. 마지막 것을 되풀이"""
    f = f or Fake()
    port = port or free_port()
    (tmp_path / "fake_ssh.py").write_text(FAKE_SSH, encoding="utf-8")
    (tmp_path / "plan.json").write_text(json.dumps(steps), encoding="utf-8")
    cmd = [sys.executable, str(tmp_path / "fake_ssh.py"), str(tmp_path / "plan.json"), str(port)]
    out = tunnel.run(cmd, port, f.log, f.sleep, f.clock, rounds=rounds, err_path=tmp_path / "err", poll=0.05)
    return out, f


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


DENIED = [False, "Permission denied (publickey)."]
OFF = [False, "ssh: Could not resolve hostname x: Name or service not known"]
CLOSED = [False, "kex_exchange_identification: Connection closed by remote host"]


def test_auth_error_stops_at_once(tmp_path):
    out, f = run(tmp_path, [DENIED], rounds=5)  # 상한은 회귀 때 무한히 돌지 않고 실패하게
    assert out == "auth" and f.sleeps == []  # 다시 시도하지 않음
    assert any("다시 잇지 않" in s for s in f.lines)


def test_offline_backs_off_up_to_ten_minutes(tmp_path):
    out, f = run(tmp_path, [OFF], rounds=9)
    assert out is None  # 망이 없으면 계속 기다린다(서버에 닿지 않아 인증 시도가 아님)
    assert f.sleeps == [5, 10, 20, 40, 80, 160, 320, 600, 600]


def test_unknown_failures_before_up_stop_at_three_an_hour(tmp_path):
    out, f = run(tmp_path, [CLOSED], rounds=10)
    assert out == "other" and f.sleeps == [5, 10]  # 세 번째에서 멈춤


def test_unknown_failures_spread_over_hours_do_not_stop(tmp_path):
    f = Fake()
    f.sleep = lambda s: (f.sleeps.append(s), setattr(f, "t", f.t + s + 3600))  # 실패 사이가 1시간 넘음
    out, _ = run(tmp_path, [CLOSED], rounds=4, f=f)
    assert out is None


def test_up_then_drop_reconnects_quickly_and_resets_wait(tmp_path):
    out, f = run(tmp_path, [OFF, OFF, [True, "Timeout, server x not responding."], OFF], rounds=4)
    assert f.sleeps == [5, 10, 5, 5]  # 붙었다 끊기면 5초 뒤 다시, 기다림도 처음부터
    assert any("붙었다 끊김" in s for s in f.lines)


def test_drops_after_up_are_not_counted_as_failures(tmp_path):
    out, f = run(tmp_path, [[True, "Connection closed by x port 22"]], rounds=5)
    assert out is None and f.sleeps == [5] * 5  # 잠자기 · 망 바뀜으로 끊긴 것은 세지 않음


def test_busy_forward_waits_a_minute(tmp_path):
    out, f = run(tmp_path, [[False, "bind [127.0.0.1]:1025: Permission denied\nCould not request local forwarding."]], rounds=2)
    assert f.sleeps == [60, 60]


def test_port_already_listening_does_not_start_ssh(tmp_path):
    with socket.socket() as s:  # 손으로 띄운 터널 등이 이미 포트를 잡고 있음
        s.bind(("127.0.0.1", 0))
        s.listen()
        f = Fake()
        boom = [sys.executable, "-c", "raise SystemExit('불리면 안 됨')"]
        assert tunnel.run(boom, s.getsockname()[1], f.log, f.sleep, f.clock, rounds=3, err_path=tmp_path / "err") is None
    assert f.sleeps == [60, 60, 60]
    assert f.reads == 0  # ssh를 띄우지 않았다
    assert sum("이미 열려" in x for x in f.lines) == 1  # 기록은 한 번만


def test_ssh_output_goes_to_file_not_pipe(tmp_path):
    """ssh가 글을 많이 남겨도(상황판 재시작 중 요청마다 한 줄) 파일로 받아 끝의 글로 판정한다"""
    big = tmp_path / "big.py"
    big.write_text("import sys\nfor i in range(20000): sys.stderr.write('channel 3: open failed: connect failed\\n')\n"
                   "sys.stderr.write('Permission denied (publickey).')\nsys.exit(255)\n", encoding="utf-8")
    f = Fake()
    out = tunnel.run([sys.executable, str(big)], free_port(), f.log, f.sleep, f.clock, rounds=2,
                     err_path=tmp_path / "err", poll=0.05)
    assert out == "auth"  # 끝의 글을 읽음


def test_command_uses_alias_with_safe_options():
    cmd = tunnel.command("ssh.exe", "agent-dash")
    assert cmd[0] == "ssh.exe" and cmd[-1] == "agent-dash" and "-N" in cmd
    opts = {cmd[i + 1] for i, a in enumerate(cmd) if a == "-o"}
    assert {"BatchMode=yes", "ExitOnForwardFailure=yes", "ServerAliveInterval=30"} <= opts  # 묻지 않음 · 포트 못 잡으면 끝 · 죽은 연결 감지


def test_log_keeps_file_small(tmp_path):
    path = tmp_path / "t.log"
    path.write_text("옛 줄\n" * 60000, encoding="utf-8")
    tunnel.write_log(path, "새 줄")
    text = path.read_text(encoding="utf-8")
    assert path.stat().st_size < 200_000 and text.endswith("새 줄\n")


def test_missing_ssh_is_logged(tmp_path, monkeypatch):
    """ssh가 정해 둔 자리에도 PATH에도 없으면 조용히 죽지 않고 기록에 남긴다. 정해 둔 자리에 없으면 PATH의 ssh를 쓴다"""
    monkeypatch.setattr(tunnel, "LOG", tmp_path / "log")
    monkeypatch.setattr(tunnel, "SSH", str(tmp_path / "none" / "ssh.exe"))
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
    monkeypatch.setattr("sys.argv", ["tunnel.py", "--port", str(free_port())])
    tunnel.main()
    assert "ssh를 띄우지 못함" in (tmp_path / "log").read_text(encoding="utf-8")
    used = []
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/path/ssh")
    monkeypatch.setattr(tunnel, "run", lambda cmd, port, log: used.append(cmd[0]))
    tunnel.main()
    assert used == ["/path/ssh"]
