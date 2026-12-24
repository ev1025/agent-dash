"""조각 3: 훅 스크립트 · 규칙 판단 · 기록 · 빠짐 감지 · 규칙 API(가짜 claude. 훅 소켓은 PC TCP · 리눅스 유닉스)"""
import contextlib
import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.services import flow_service as flows
from app.services import policy_service as policy
from app.services import turn_service as turns
from main import create_app
from conftest import (BASE, ORIGIN, app_client, calls, edit_config, hook_rows, login, make_session, send, sess, set_ctl,
                      texts, turn_states, views, wait_for, wait_idle)

GATE = policy.GATE
LINUX_ONLY = pytest.mark.skipif(os.name == "nt", reason="유닉스 소켓 · 링크: 리눅스에서만(GPU 서버에서 돈다)")
ALL_ON = {r["id"]: True for r in policy.RULES}


def only(rule: str) -> dict:
    return {k: k == rule for k in ALL_ON}


def bash(cmd: str, on: dict | None = None, cwd: str = ".", work=()) -> str | None:
    """Bash 호출 하나의 판단: 걸린 규칙 id 또는 None"""
    r = policy.decide({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd}, on or ALL_ON, list(work))
    return r and r["id"]


def run_gate(addr: str, token: str = "t" * 16, stdin: bytes = b'{"tool_name": "Bash"}', args=None):
    argv = [sys.executable, "-I", "-S", str(GATE), *([addr, token] if args is None else args)]
    return subprocess.run(argv, input=stdin, capture_output=True, timeout=15)


def verdict(r) -> tuple:
    """훅 결과 -> ("allow", None) 또는 ("deny", 이유). 막힘은 JSON 거부 + 종료 0(이유만 보임),
    stdout을 못 쓰면 종료 2 + stderr. 그 밖 모양은 시험 실패"""
    if r.returncode == 0 and r.stdout == r.stderr == b"":
        return "allow", None
    if r.returncode == 0:
        assert r.stderr == b""
        out = json.loads(r.stdout)
        assert list(out) == ["hookSpecificOutput"]
        o = out["hookSpecificOutput"]
        assert o.keys() == {"hookEventName", "permissionDecision", "permissionDecisionReason"}
        assert o["hookEventName"] == "PreToolUse" and o["permissionDecision"] == "deny"
        return "deny", o["permissionDecisionReason"]
    assert r.returncode == 2 and r.stdout == b""
    return "deny", r.stderr.decode()


@pytest.fixture
def server():
    """시험용 상황판 쪽(TCP): 연결마다 한 줄을 받고 reply(바이트 또는 conn을 받는 함수)로 답한다. 받은 줄은 got에"""
    made = []

    def make(reply):
        srv = socket.create_server(("127.0.0.1", 0))
        made.append(srv)
        got = []

        def serve():
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                with conn, contextlib.suppress(OSError):
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    got.append(data)
                    reply(conn) if callable(reply) else conn.sendall(reply)

        threading.Thread(target=serve, daemon=True).start()
        return f"tcp:127.0.0.1:{srv.getsockname()[1]}", got

    yield make
    for s in made:
        s.close()


# 훅 스크립트 ----------------------------------------------------------------
def test_gate_allow_and_deny(server):
    addr, got = server(b'{"allow": true}\n')
    r = run_gate(addr)
    assert verdict(r) == ("allow", None)
    assert json.loads(got[0]) == {"turn": "t" * 16, "hook": {"tool_name": "Bash"}}
    addr, _ = server(json.dumps({"allow": False, "reason": "규칙 이유" + "x" * 600}).encode() + b"\n")
    r = run_gate(addr)
    assert r.returncode == 0 and verdict(r) == ("deny", "규칙 이유" + "x" * 495)  # 이유는 500자까지, JSON 거부


@pytest.mark.parametrize("reply", [b"garbage\n", b'{"allow": "true"}\n', b'{"allow": 1}\n', b"[]\n", b"null\n", b"",
                                   b'{"allow": true, "x": "' + b"a" * 5000 + b'"}\n'])
def test_gate_broken_answer_blocks(server, reply):
    addr, _ = server(reply)
    r = run_gate(addr)
    assert verdict(r) == ("deny", "상황판에 묻지 못해 막았습니다(꺼졌거나 응답 없음)")


def test_gate_without_listener_blocks():
    s = socket.create_server(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert verdict(run_gate(f"tcp:127.0.0.1:{port}"))[0] == "deny"


@pytest.mark.parametrize("how", ["silent", "drip"])
def test_gate_deadline(server, how):
    def silent(conn):
        time.sleep(5)

    def drip(conn):  # 1바이트씩 흘리는 답(줄바꿈 없음)
        for _ in range(50):
            conn.sendall(b" ")
            time.sleep(0.1)

    addr, _ = server(silent if how == "silent" else drip)
    t = time.monotonic()
    r = run_gate(addr)
    assert verdict(r)[0] == "deny" and time.monotonic() - t < 4


@pytest.mark.parametrize("args", [[], ["{addr}"], ["{addr}", "t", "||", "exit", "2"]])  # 셸이 아니면 꼬리가 인자로 온다
def test_gate_wrong_arg_count_blocks_without_asking(server, args):
    addr, got = server(b'{"allow": true}\n')
    assert verdict(run_gate(addr, args=[a.format(addr=addr) for a in args]))[0] == "deny" and got == []


@pytest.mark.parametrize("addr", ["x", "tcp:127.0.0.1", "tcp:127.0.0.1:99999", "udp:127.0.0.1:1", "unix:"])
def test_gate_bad_address_blocks(addr):
    assert verdict(run_gate(addr))[0] == "deny"  # 99999: 포트 범위 밖(OverflowError, 내부 예외)


@pytest.mark.parametrize("stdin", [b"not json", b"[1]", b'{"a": "' + b"x" * (8 << 20) + b'"}'])
def test_gate_bad_stdin_blocks_without_asking(server, stdin):
    addr, got = server(b'{"allow": true}\n')
    assert verdict(run_gate(addr, stdin=stdin))[0] == "deny" and got == []


@pytest.mark.parametrize("closed", [[2], [1], [1, 2]])
def test_gate_with_closed_output_still_blocks(server, closed):
    # stdout(JSON 거부)을 못 쓰면 종료 2로 막는다. 둘 다 닫혀도 종료 2(허용인 종료 0이 아님)
    addr, _ = server(b'{"allow": false, "reason": "x"}\n')
    code = (f"import os, runpy, sys; [os.close(f) for f in {closed}]; sys.argv = sys.argv[1:]; "
            "runpy.run_path(sys.argv[0], run_name='__main__')")
    r = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(GATE), addr, "t" * 16], input=b"{}",
                       capture_output=True, timeout=15)
    assert r.returncode == (0 if closed == [2] else 2)
    if closed == [2]:
        assert verdict(r) == ("deny", "x")


# 판단 ----------------------------------------------------------------------
CAUGHT = {
    "git_push": ["git push", "git -C repo push", "/usr/bin/git push", "if ! git push; then echo x; fi", "git lfs push o"],
    "download": ["curl -O u", "wget u", "npx x", "uvx ruff", "hf download x", "huggingface-cli login", "pip install x",
                 "pip3 download x", "python -m pip install x", "uv pip install x", "uv add x", "uv tool install x",
                 "uv run --with x y", "uv run --with=x y", "npm install", "npm i x", "npm add x", "npm ci",
                 "git clone u", "git fetch", "git pull", "uv sync", "conda install x", "mamba install x", "npm it",
                 """python -c 'import subprocess; subprocess.run(["curl", "-O", "u"])'"""],
    "kill_pid": ["kill 1234", "kill -9 %1", "pgrep x | xargs -r kill"],
    "env_read": ["cat .env", "source config/.env.local", "cat .env*", "head -5 ./.env?"],
    "paid_api": ["python -c 'import anthropic'", "echo $OPENAI_API_KEY", "x https://api.anthropic.com/v1"],
    "nested_claude": ["claude -p hi", "~/.local/bin/claude --resume x", "echo q | claude -p",
                      # 옵션 없이도 셸에서는 묻고 끝나는 꼴로 돈다
                      "claude '정리해 줘'", "timeout 600 claude hi", "echo q | claude", "claude < q.txt", "cd a && agy hi",
                      "claude", "echo $(claude hi)", "bash -c 'claude hi'", "claude mcp add x",
                      # 감싸는 낱말의 옵션 값 뒤 · find -exec 뒤도 명령 자리
                      "ls *.md | xargs -I {} claude '{} 요약'", "ls | xargs -d '\\n' claude", "timeout -s KILL 60 claude hi",
                      "env -u A claude hi", "stdbuf -o L claude hi", "find . -name '*.md' -exec claude {} \\;",
                      "find . -execdir timeout 60 agy {} +", "grep x $(claude -p hi)", "find . -exec claude -p {} \\;",
                      "env -u -u claude hi", "xargs -I -n claude hi < f", "find . -exec ls {} \\; -exec claude {} \\;",
                      "cat <<< 'claude -p hi' | bash", "cat <<< 'claude -p hi' > a.sh; bash a.sh",
                      "grep -rh 'claude -p' x.md | xargs -I{} sh -c '{}'"],
    # 조각 48: data1 ~ data4가 셸 쓰기의 대상 자리(리다이렉트 · 쓰기 명령 인자 · cd 뒤 상대 경로)
    "data_ro": ["echo x > /mnt/data1/a", "echo x >> /mnt/data4/log", "cp a /mnt/data2/b",
                "ls | tee /mnt/data4/l.txt", "mkdir -p /mnt/data2/new", "sed -i s/a/b/ /mnt/data1/f",
                "dd if=a of=/mnt/data1/b", "cd /mnt/data1/x && rm -rf y", "find /mnt/data1/x -delete",
                "cp -t /mnt/data2 a b", "cp --target-directory=/mnt/data2 a", "nohup cp a /mnt/data1/b &",
                'bash -c "cp a /mnt/data1/b"', "cp a /mnt/data1/../data1/b", "touch /mnt/data3/x",
                "mv /mnt/data2/a ./", "rm /mnt/data4/x", "install a /mnt/data4/b",
                "ln -s a /mnt/data2/b", "truncate -s 0 /mnt/data1/x", "python x.py 2> /mnt/data1/e",
                "rm -rf /mnt", "find /mnt/data1 -exec rm {} \\;", "cd /mnt/data2; cp a b",
                # 검토(조각 48): 셸 제어 낱말 · 감싸기 옵션 값 · 안쪽 셸 글 · 따옴표 · 주석 · >& · 묶은 옵션 · find · xargs
                "for f in a b; do touch /mnt/data1/$f; done", "if [ -f a ]; then cp a /mnt/data1/b; fi",
                "while read f; do cp $f /mnt/data1/; done < list", "! cp a /mnt/data1/b",
                "{ cp a /mnt/data1/b; }", "timeout -s KILL 10 cp a /mnt/data1/b",
                "env -u X cp a /mnt/data1/b", "stdbuf -o L cp a /mnt/data1/b", "eval 'cp a /mnt/data1/b'",
                "flock /tmp/l cp a /mnt/data1/b", "watch 'cp a /mnt/data1/b'", 'echo "$(cp a /mnt/data1/b)"',
                "bash <<'EOF'\ncp a /mnt/data1/b\nEOF", "find . -exec sh -c 'cp \"$1\" /mnt/data1/' _ {} \\;",
                "cp a '/mnt/data1/my dir/b'", "cp a /mnt/data1/my\\ dir/b", "cp a /mnt/data1/b  # 백업",
                "python t.py >& /mnt/data1/log", "python t.py >&/mnt/data1/log &",
                "cp -rt /mnt/data1 a b", "cp -t/mnt/data1 a", "cp --target-directory /mnt/data1 a",
                "ln -st /mnt/data1 /tmp/a", "install -d /mnt/data1/new", "mv -t /mnt/data1 a",
                "sed -Ei 's/a/b/' /mnt/data1/f", "sed -ni '/x/p' /mnt/data1/f", "sed -e s/a/b/ -i /mnt/data1/f",
                "find . -name '*.txt' -exec cp {} /mnt/data1/dst/ \\;", "find . -exec cp -t /mnt/data1/dst {} +",
                "find . | xargs -I{} cp {} /mnt/data1/dst/", "cp /src/{a,b} /mnt/data1/",
                "find /mnt/data1/x -name '*.tmp' | xargs rm -f", "find -L /mnt/data1/x -name y -delete",
                "find /mnt/data1/x -exec unlink {} \\;", "unlink /mnt/data1/x", "shred -u /mnt/data1/x",
                "cp a /mnt/data1/b > log.txt", "A=1 cp a /mnt/data1/b", "pushd /mnt/data1 && touch b",
                # 재검토(조각 48): here-doc 본문은 <<를 쓴 토막에 · 따옴표 없는 $( ) · 백틱 · 산술 << · 파이프 사이 거르기 ·
                # xargs 자리표 · install -dm · find {}.bak · find -fprint · >| · &> · <<- · 감싸기 뒤 셸 · 이름=값 뒤 cd · 2겹 셸
                "bash <<'EOF' 2>&1 | tee log\ncp a /mnt/data1/b\nEOF", "bash -s <<'EOF' &\ntouch /mnt/data1/n\nEOF",
                "cp $(ls -t runs/*/best.pt | head -1) /mnt/data1/", "cp `ls -t | head -1` /mnt/data1/",
                "dd if=$(ls | head -1) of=/mnt/data1/b", "sed -i s/DATE/$(date +%F)/ /mnt/data1/f",
                "n=$((1<<20))\ncp a /mnt/data1/b", "ls -t /mnt/data1/x/*.pt | tail -n +4 | xargs rm --",
                "find /mnt/data1/x -name '*.txt' | sort | xargs sed -i 's/a/b/'",
                "ls -d /mnt/data1/x/* | shuf -n 10 | xargs -I{} rm -rf {}", "ls runs/*.pt | xargs -I % cp % /mnt/data1/",
                "ls runs/*.pt | xargs -IFILE cp FILE /mnt/data1/", "find /mnt/data1/x | xargs -I{} rm {}",
                "install -dm755 /mnt/data1/new", "find /mnt/data1/x -type f -exec cp {} {}.bak \\;",
                "find . -name '*.py' -fprint /mnt/data1/list.txt", "echo x >| /mnt/data1/a",
                "python t.py &> /mnt/data1/log", "timeout 60 bash <<'EOF'\ncp a /mnt/data1/b\nEOF",
                "A=1 cd /mnt/data1 && touch b", "bash <<-'EOF'\n\tcp a /mnt/data1/b\n\tEOF",
                "bash -c \"bash -c 'cp a /mnt/data1/b'\"", "cat <<'EOF' | bash\ncp a /mnt/data1/b\nEOF",
                "(( n = 1<<20 ))\ncp a /mnt/data1/b"],
    # 조각 48: 0이 아닌 GPU 지정(명령 글 · 실행하는 스크립트)
    "gpu_env": ["yolo train device=2", "yolo train device=0,1", "python t.py --device=1", "python t.py --device 1",
                "export CUDA_VISIBLE_DEVICES=1 && python t.py", 'python t.py --device "cuda:1"',
                "python -c 'import torch; torch.device(\"cuda:1\")'", "yolo train device=[0, 1]",
                "python -c 'import torch; torch.zeros(1).cuda(1)'", "CUDA_VISIBLE_DEVICES=0,1 python t.py",
                "env -u CUDA_VISIBLE_DEVICES python t.py", "unset CUDA_VISIBLE_DEVICES; python t.py",
                # 재검토(조각 48): <<를 쓴 토막의 here-doc 본문 · 같은 명령에서 만들고 돌리는 스크립트 · --gpu 꼴
                "python - <<'EOF'\nx.cuda(1)\nEOF", "python - <<'EOF' 2>&1 | tail -20\nYOLO('a.pt').train(device=1)\nEOF",
                "nohup python - <<'EOF' > log.txt 2>&1 &\nx.cuda(1)\nEOF",
                "cat > gen_x.py <<'EOF'\nYOLO('a.pt').train(device=1)\nEOF\npython gen_x.py",
                "cat <<'EOF' > gen_x.sh\nyolo train device=1\nEOF\nbash gen_x.sh",
                "echo 'yolo train device=1' > gen_x.sh && bash gen_x.sh",
                "python t.py --gpu 1", "python t.py --gpu-id 1", "python t.py --gpu_ids 1,2",
                "cat <<'EOF' | python -\nx.cuda(1)\nEOF"],
}
SPARED = {
    "git_push": ["git log --grep push", 'git commit -m "fix"', "git status"],
    "download": ["cat curl.txt", "my-curl x", "pip list", "uv run x.py", "git log", "npm test", "npm run ci"],
    "kill_pid": ["pkill x", "killall x", "cat skill.md", "timeout --kill-after=5 9 x"],
    "env_read": ["cat .env.example", "cat .env.sample", "cat .env.template", "cat .envrc", "env"],
    "paid_api": ["python x.py", "cat anthropic.md"],
    "nested_claude": ["grep -r claude .", "cat ~/.claude/x", "cat claude_settings.json", "which claude", "ls claude",
                      "command -v claude", "cd claude && ls", "python claude/run.py", "./claude/run.sh", "vi claude.md",
                      "grep claude a.txt | head", "git commit -m 'claude 규칙'", "echo claude", "ls  # claude hi",
                      "cat > n.md <<'EOF'\nclaude hi\nEOF",
                      # 이름을 찾기만 하는 읽기 명령은 뒤에 옵션이 와도 지나감
                      "grep -rn claude --include=*.py .", "find . -name claude -type d", "ls claude -la",
                      "git log --author claude -n 5", "xargs -I {} cp {} claude < l.txt",
                      "timeout -s KILL 60 cat claude"],
    "data_ro": ["cp /mnt/data2/a ./", "ln -s /mnt/data2/m.pt ./m.pt", "cat /mnt/data1/a | head",
                "setsid nohup python train.py --data /mnt/data2/ds.yaml > log.txt 2>&1 < /dev/null &",
                "python x.py > /dev/null 2>&1", "dd if=/mnt/data1/a of=b", "grep -rn install /mnt/data2/README.md",
                "cd /mnt/data1/x && ls", "find /mnt/data1 -name x", "echo 'a -> /mnt/data1/b'",
                "cp a /mnt/data10/b", "ls /mnt/data4", "du -sh /mnt/data2", "cp a b > out.txt",
                "cd /mnt/data1/x && cp a /tmp/b", "python x.py < /mnt/data1/in.txt > out.txt",
                "find /mnt/data1 -exec cat {} \\;", "cp a /mnt/data0/b",
                # 검토(조각 48): sed 스크립트 · 주석 · 읽어서 가져오는 find · pushd/popd · cd - · ( ) · 옮길 곳이 조상 · here-doc 본문
                "sed -i 's#^path:.*#path: /mnt/data2/ds#' data.yaml", "sed -i '1i path: /mnt/data2/ds' data.yaml",
                "sed -i 's/^path:.*/path: \\/mnt\\/data2\\/ds/' data.yaml", "sed s/a/b/ /mnt/data1/f",
                'sed -i "s,/mnt/data2/old,/mnt/data0/new,g" data.yaml',
                "mkdir -p out  # /mnt/data2 는 읽기 전용", "cp /mnt/data2/ds/a.yaml . # 원본: /mnt/data2/ds",
                "rm -f tmp.txt  # /mnt 정리 아님", "find /mnt/data2/ds -name '*.jpg' -exec cp {} ./sample/ \\;",
                "find /mnt/data2/ds -name '*.jpg' -exec cp -t ./sample/ {} +",
                "find /mnt/data2/ds -name '*.txt' -exec sed -n 1p {} \\;", "find /mnt/data2/ds | xargs -I{} cp {} ./out/",
                "pushd /mnt/data2/ds > /dev/null && n=$(ls | wc -l) && popd > /dev/null && echo $n > count.txt",
                "cd /mnt/data2/ds && ls; cd - ; echo done > count.txt", "(cd /mnt/data2/ds && ls) && echo x > count.txt",
                "mv a.txt /mnt/", "mv a /", "cat > notes.md <<'EOF'\nrm -rf /mnt/data1\nEOF",
                "git commit -m \"$(cat <<'EOF'\ntouch /mnt/data1/x 막기\nEOF\n)\"",
                # 재검토(조각 48): data에서 이름만 읽는 xargs · 파이프가 아닌 앞 토막 · 목록 파일 · 작은따옴표 · \`의 백틱
                "ls /mnt/data2/imgs | xargs -I{} cp /mnt/data2/imgs/{} ./sample/",
                "cat /mnt/data2/ds/val.txt | xargs -I % cp % ./val/", "ls /mnt/data2/ds | xargs -I{} mkdir -p ./m/{}",
                "find /mnt/data2/ds -name '*.jpg' | xargs -I@ ln -s @ ./links/",
                "ls /mnt/data2/ds && xargs rm -f < bad.txt", "cat /mnt/data2/list.txt | xargs rm -f",
                "git commit -m 'data_ro: `cp a /mnt/data1/x` 막기'", "echo 'see `cp a /mnt/data2/b`' >> notes.md",
                'git commit -m "data_ro: \\`cp a /mnt/data1/x\\` 막기"', "echo a -> b",
                "cp $(ls /mnt/data2/ds/*.yaml | head -1) ./"],
    "gpu_env": ["yolo train device=0", "python t.py --device cuda:0", "CUDA_VISIBLE_DEVICES=0 python t.py",
                "grep -n device=1 train.py", "python t.py --num_devices=2", "yolo train device=cpu", "nvidia-smi -i 0",
                "python t.py --device=0", "cat cuda:1.txt",
                # 검토(조각 48): 빈 값 · 이름 앞뒤 글자 · 쉼표로 붙은 다음 인자 · 도커 태그 · 읽기 명령 · 자기 참조
                "CUDA_VISIBLE_DEVICES= python eval_cpu.py", "python t.py --num_device=2", "python t.py --n-device=1",
                "yolo val model=best.pt data=d.yaml device=0,batch=32", "docker run --gpus device=0 nvidia/cuda:12.4.1-base x",
                "rg -n 'device=1' .", "awk '/device=1/' train.py", "git commit -m 'device=1 막기'",
                'echo "CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"',
                # 재검토(조각 48): GPU 번호를 찾거나 고치는 명령 · 돌리지 않는 스크립트에 쓰는 here-doc
                "sed -i 's/cuda:1/cuda:0/g' train.py", "find . -name '*.py' | xargs grep -n 'cuda:1'",
                "find . -name '*.py' -exec grep -n 'device=1' {} +", "egrep -rn 'cuda:1|cuda:2' .", "FOO=1 grep device=1 a.py",
                "gh pr create --title t --body 'device=1 제거'",
                "mkdir -p out && cat > out/run.sh <<'EOF' && chmod +x out/run.sh\npython train.py --device 1\nEOF"],
}
# 조각 1 모양 대조(옮긴 21줄): 왼쪽 칸은 조각 1도 막던 모양이라 반드시 걸려야 한다
SHAPES = {
    "kill_pid": ["kill 1234", "setsid nohup kill 1", "for p in $(pgrep -f x); do kill $p; done", "time kill -9 1",
                 "{ kill 1; }", "echo `kill 1`", "pgrep x | xargs -r kill", "k\\ill 1"],
    "git_push": ["git push", "/usr/bin/git push", "cd r && git push", "if ! git push; then echo x; fi", "exec git push",
                 "command git push", 'bash -c "git push"', "git -C r push", "git  push", "git \\\n push"],
    "download": ["git clone u", "(git clone u)", "nohup git clone u &", "git -c k=v clone u", "git lfs clone u",
                 "curl -O u", "wget u", "for u in a b; do curl -O $u; done", 'while read u; do wget "$u"; done < l',
                 "echo `curl -s u`", "find . -exec curl -O {} \\;", "stdbuf -oL curl u", "\\curl u", 'c"ur"l -O u',
                 "pip install x", "pip3 download x", "python -m pip install x", "time pip install x",
                 "uv run pip install x", "(pip install x)", "pip -q install x", "pip  install x",
                 "uv add x", "uv pip install x", "uv tool install x", "uv run --with x y", "uvx ruff",
                 "cd a; uv add x", "uv -q add x", "uv run -q --with x y",
                 "uv run --with-requirements r.txt x.py", "uv run --with-editable ./p x.py",  # *uv run --with*는 앞부분 맞춤
                 "npm install", "npm i x", "npm i", "npm add x", "npm ci", "npx x", "(cd a && npm ci)", "npm -s install",
                 "npm install-test", "npm install-ci-test", "npm cit",  # *npm install* · *npm ci*도 앞부분 맞춤
                 "hf download x", "huggingface-cli login", "nohup hf download x &"],
}


@pytest.mark.parametrize("rule, cmd", [(r, c) for r, cs in CAUGHT.items() for c in cs])
def test_rule_examples_are_caught(rule, cmd):
    assert bash(cmd, only(rule)) == rule


@pytest.mark.parametrize("rule, cmd", [(r, c) for r, cs in SPARED.items() for c in cs])
def test_rule_counterexamples_pass(rule, cmd):
    assert bash(cmd, only(rule)) is None


@pytest.mark.parametrize("rule, cmd", [(r, c) for r, cs in SHAPES.items() for c in cs])
def test_piece1_shapes_are_caught(rule, cmd):
    assert bash(cmd, only(rule)) == rule


def test_off_rule_is_skipped():
    assert bash("git push", ALL_ON | {"git_push": False}) is None and bash("git push") == "git_push"


@pytest.mark.parametrize("cmd", ["git" + " " * 100_000 + "push", "git -c x " * 12_500 + "push",
                                 "nohup time " * 9_000 + "curl u", '"a"' * 33_000, "claude " * 14_000,
                                 "uv run " * 14_000, "git -C " * 14_000 + "push",
                                 # 조각 48 검토: here-doc 표 · 같은 대상 리다이렉트 · 닫히지 않은 따옴표 · 긴 공백
                                 "cat > t.html <<'EOF'\n" + "<tr><td>1</td><td>2</td></tr>\n" * 10_000 + "EOF",
                                 "echo a > b\n" * 25_000, "echo '" + "a " * 100_000, 'echo "' + "\\a" * 100_000,
                                 "echo " + "a" * (4 << 20),
                                 "CUDA_VISIBLE_DEVICES" + " " * 100_000 + "=1", "device=[" * 100_000,
                                 # 재검토: --device 뒤 긴 공백 · 쓰기 명령 이름이 아주 많은 토막 · 닫히지 않은 $( · 백틱 · $((
                                 "python t.py --device" + " " * 50_000 + "x", "echo " + "cp " * 20_000,
                                 "rm " * 20_000, "$(" * 25_000, "a $(b " * 25_000, "`" * 100_001, "$((" * 25_000,
                                 "x $(a (b (c (d " * 5_000, "find . " + "-exec " * 100_000])
def test_long_commands_are_fast(cmd):
    t = time.monotonic()
    bash(cmd)
    assert time.monotonic() - t < 1


def file_call(tool: str, path: str, cwd: str, work: str, mode: str = "auto", key: str = "file_path") -> str | None:
    r = policy.decide({"tool_name": tool, "tool_input": {key: path}, "cwd": cwd, "permission_mode": mode},
                      ALL_ON, [work])
    return r and r["id"]


def test_write_outside(tmp_path, monkeypatch):
    work = os.path.realpath(tmp_path / "w" / "a")
    os.makedirs(work)
    os.makedirs(tmp_path / "w" / "a-x")
    assert file_call("Write", os.path.join(work, "x.txt"), work, work) is None
    assert file_call("Edit", "sub/x.txt", work, work) is None  # 상대 경로는 cwd 기준
    for path in ("../x.txt", os.path.join(work, "..", "x.txt"), str(tmp_path / "w" / "a-x" / "f"), "~/x.txt"):
        assert file_call("Write", path, work, work) == "write_outside", path
    assert file_call("NotebookEdit", str(tmp_path / "n.ipynb"), work, work, key="notebook_path") == "write_outside"
    plans = tmp_path / "plans"
    monkeypatch.setattr(policy, "PLANS", plans)
    assert file_call("Write", str(plans / "p.md"), work, work, mode="plan") is None  # plan 모드 계획 파일(실측 C17)
    assert file_call("Write", str(plans / "p.md"), work, work, mode="auto") == "write_outside"


def test_paid_api_reads_run_scripts_only(tmp_path):
    (tmp_path / "a.py").write_text("import anthropic\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("import anthropic\n", encoding="utf-8")
    (tmp_path / "big.py").write_bytes(b"#" * (1 << 20) + b"\nimport anthropic\n")
    (tmp_path / "dir.py").mkdir()
    for i in range(9):
        (tmp_path / f"s{i}.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "s9.py").write_text("from openai import OpenAI\n", encoding="utf-8")

    def q(cmd):
        return bash(cmd, only("paid_api"), cwd=str(tmp_path))

    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "a.py").write_text("import anthropic\n", encoding="utf-8")
    assert q("python a.py") and q("uv run a.py") and q("./a.py") and q("cd x && python3 a.py")
    assert not q("cd x && python3 s0.py")  # 스크립트는 cd 뒤 폴더 기준(조각 48 검토)
    assert not q("cat a.py") and not q("cat a.py && python s0.py")  # 실행 낱말이 있는 토막만 내용을 본다
    assert not (q("python b.txt") or q("python big.py") or q("python dir.py"))  # 확장자 · 1MiB · 일반 파일만
    assert not q("python " + " ".join(f"s{i}.py" for i in range(10)))  # s9.py는 아홉째: 8개까지만 본다
    assert q("python " + " ".join(f"s{i}.py" for i in range(7)) + " s9.py")


def test_data_ro_cwd_and_env(tmp_path, monkeypatch):
    """조각 48: 상대 경로는 훅 입력의 cwd(와 앞 토막의 cd) 기준, $HF_HOME 같은 상황판 환경변수는 풀어서 본다"""
    data, work = tmp_path / "data", tmp_path / "work"
    (data / "x").mkdir(parents=True)
    work.mkdir()
    monkeypatch.setattr(policy, "DATA_RO", (str(data),))
    monkeypatch.setenv("HF_HOME", str(data / "hf"))

    def q(cmd, cwd):
        return bash(cmd, only("data_ro"), cwd=str(cwd))

    assert q("echo 1 > a", data / "x") == "data_ro" and q("echo 1 > a", work) is None
    assert q("cp a $HF_HOME/x", work) == "data_ro" and q("cp $HF_HOME/x ./", work) is None
    d, w = data.as_posix(), work.as_posix()  # 셸 글에서 역슬래시는 지워진다(PC 경로도 / 로)
    assert q(f"cd {d} && touch b", work) == "data_ro" and q(f"cd {d} && cd {w} && touch b", work) is None
    assert q("rm -rf ..", data / "x") == "data_ro"  # 조상째 지우기
    assert q("ln -s /x", data / "x") == "data_ro"  # 인자 하나인 ln은 지금 폴더에 만든다
    assert q(f"pushd {d} && popd && touch b", work) is None and q(f"cd {d} && cd - && touch b", work) is None
    assert q(f"(cd {d}) && touch b", work) is None and q(f"(cd {w}) && touch b", data / "x") == "data_ro"
    assert q(f"bash -c 'cd {d} && touch b'", work) == "data_ro"
    # 재검토: 풀리지 않는 셸 변수로 시작하는 대상은 모르는 자리(cd한 data 폴더 안으로 풀지 않는다)
    assert q(f"OUT=/x; cd {d} && ls > $OUT/counts.txt", work) is None and q(f'cd {d} && cp a "${{D}}/"', work) is None


@LINUX_ONLY
def test_data_ro_follows_links(tmp_path, monkeypatch):
    data, work = tmp_path / "data", tmp_path / "work"
    data.mkdir()
    work.mkdir()
    (work / "door").symlink_to(data)
    monkeypatch.setattr(policy, "DATA_RO", (str(data),))
    assert bash("cp a door/x", only("data_ro"), cwd=str(work)) == "data_ro"
    assert bash("cp door/x b", only("data_ro"), cwd=str(work)) is None


def test_gpu_env_reads_run_scripts(tmp_path):
    """조각 48: 실행하는 스크립트 안의 GPU 지정(주석 줄은 뺌). 실행 낱말이 없으면 내용을 보지 않는다(paid_api와 같은 훑기)"""
    caught = ['os.environ["CUDA_VISIBLE_DEVICES"] = "2"', "os.environ['CUDA_VISIBLE_DEVICES'] = args.gpu",
              'os.putenv("CUDA_VISIBLE_DEVICES", "1")', 'os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")',
              'model.train(device=2)', 'model.train(device="1")', 'torch.device("cuda:1")', "x.cuda(1)",
              "torch.cuda.set_device(1)", "export CUDA_VISIBLE_DEVICES=1",
              # 검토(조각 48): 사전 · update · 지우기(전부 보임) · 줄 끝까지의 값 · device_ids · cuda 번호 인자 · 속성 대입
              'subprocess.run(["x"], env={**os.environ, "CUDA_VISIBLE_DEVICES": "1"})',
              'os.environ.update({"CUDA_VISIBLE_DEVICES": "1,2"})', 'os.environ.pop("CUDA_VISIBLE_DEVICES", None)',
              'del os.environ["CUDA_VISIBLE_DEVICES"]', 'os.environ["CUDA_VISIBLE_DEVICES"] = "0" if False else "3"',
              "DataParallel(m, device_ids=[0, 1])", 'torch.device("cuda", 1)', "args.device = 1",
              "unset CUDA_VISIBLE_DEVICES", "env -u CUDA_VISIBLE_DEVICES python t.py",
              # 재검토(조각 48): % 형식 · 자기 값에 덧붙임 · 여러 이름 unset · 사전 device · devices=[…] · .to(N)
              'os.environ["CUDA_VISIBLE_DEVICES"] = "%d" % args.gpu',
              'os.environ["CUDA_VISIBLE_DEVICES"] = os.environ.get("CUDA_VISIBLE_DEVICES", "") + ",1"',
              "unset PYTHONPATH CUDA_VISIBLE_DEVICES", 'cfg = {"data": "d.yaml", "device": 1}',
              'Trainer(accelerator="gpu", devices=[1])', "x = x.to(1)"]
    spared = ['os.environ["CUDA_VISIBLE_DEVICES"] = "0"', 'if os.environ["CUDA_VISIBLE_DEVICES"] == "1": pass',
              'os.environ.get("CUDA_VISIBLE_DEVICES", "1")', 'model.train(device=0)', 'model.train(device="cpu")',
              'torch.device("cuda:0")', "x.cuda()", "# device=2", "    # torch.device('cuda:1')", "num_devices=2",
              "export CUDA_VISIBLE_DEVICES=0", 'os.environ["CUDA_VISIBLE_DEVICES"] = ""',
              # 검토(조각 48): 다른 텐서의 device · 쉼표로 붙은 다음 인자 · 값이 변수 · 기록 줄 · 줄 끝 주석 · 도커 태그
              "iou = torch.zeros(n, m, device=box1.device)", "mask = torch.ones(3, device=preds[1].device)",
              'model.train(data="d.yaml",epochs=100,imgsz=1280,device=0,batch=16)', "YOLO(w).train(device=sys.argv[2])",
              "x = torch.zeros(2,device=dev,dtype=torch.float32)",
              "print(f\"CUDA_VISIBLE_DEVICES={os.environ.get('CUDA_VISIBLE_DEVICES')}\")",
              'logger.info("CUDA_VISIBLE_DEVICES=%s", os.environ.get("CUDA_VISIBLE_DEVICES"))',
              'echo "CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"', 'os.environ["CUDA_VISIBLE_DEVICES"] = "0"  # GPU 0만',
              "docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi",
              'd = {"CUDA_VISIBLE_DEVICES": "0", "X": "1"}',
              # 재검토(조각 48): 개수 devices=1 · 사전 device 0 · 기본값이 빈 자기 참조
              'Trainer(accelerator="gpu", devices=1)', 'cfg = {"device": 0}',
              'echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-}"']

    def q(cmd):
        return bash(cmd, only("gpu_env"), cwd=str(tmp_path))

    for i, line in enumerate(caught + spared):
        ext = ".sh" if line.split()[0] in ("export", "unset", "env", "echo", "docker") else ".py"
        (tmp_path / f"s{i}{ext}").write_text(f"import os\n{line}\n", encoding="utf-8")
        want = "gpu_env" if line in caught else None
        assert q(f"{'bash' if ext == '.sh' else 'python'} s{i}{ext}") == want, line
        assert q(f"cat s{i}{ext}") is None, line


def test_gpu_env_finds_scripts_by_segment_and_folder(tmp_path):
    """조각 48 검토: 스크립트는 실행 낱말이 있는 토막에서만, cd · pushd · ( ) · bash -c 뒤 폴더 기준으로 찾고, 실행기
    (torchrun · accelerate · pytest · ipython) · 노트북의 코드 칸도 본다"""
    (tmp_path / "proj").mkdir()
    bad = 'import os\nos.environ["CUDA_VISIBLE_DEVICES"] = "2"\n'
    for p in ("proj/train.py", "bad.py"):
        (tmp_path / p).write_text(bad, encoding="utf-8")
    (tmp_path / "ok.py").write_text("print(1)\n", encoding="utf-8")

    def cell(kind, text):
        return {"cell_type": kind, "source": [text], "metadata": {}}

    def nb(name, *cells):
        (tmp_path / name).write_text(json.dumps({"cells": list(cells), "nbformat": 4}), encoding="utf-8")

    nb("bad.ipynb", cell("code", 'os.environ["CUDA_VISIBLE_DEVICES"] = "2"\n'))
    nb("ok.ipynb", cell("code", "os.environ['CUDA_VISIBLE_DEVICES'] = '0'\n"), cell("markdown", "device=1 은 안 씀"))

    def q(cmd):
        return bash(cmd, only("gpu_env"), cwd=str(tmp_path))

    for cmd in ("cd proj && python train.py", "(cd proj && python train.py)", "pushd proj && python train.py",
                "bash -c 'cd proj && python train.py'", "torchrun --nproc_per_node 1 bad.py", "accelerate launch bad.py",
                "pytest bad.py", "ipython bad.py", "jupyter nbconvert --execute bad.ipynb"):
        assert q(cmd) == "gpu_env", cmd
    for cmd in ("git add bad.py && python ok.py", "wc -l bad.py && python ok.py", "python train.py",
                "jupyter nbconvert --execute ok.ipynb", "cd proj && cd .. && python ok.py"):
        assert q(cmd) is None, cmd
    # 재검토: 경로로 바로 돌리는 스크립트 · 감싸기 밖 실행기(conda run)는 보고, 읽기 · 복사 · 커밋 토막의 ./x · python_x는 안 본다
    (tmp_path / "proj" / "scripts").mkdir()
    for p in ("proj/run.sh", "proj/scripts/run.sh", "python_bad.py"):
        (tmp_path / p).write_text("export CUDA_VISIBLE_DEVICES=1\n", encoding="utf-8")
    for cmd in ("proj/run.sh --epochs 3", "cd proj && nohup scripts/run.sh > log 2>&1 &", f"{tmp_path.as_posix()}/proj/run.sh",
                "conda run -n x python bad.py", "./bad.py"):
        assert q(cmd) == "gpu_env", cmd
    for cmd in ("cat ./bad.py", "grep -n cuda ./bad.py", "git add ./bad.py", "cp bad.py .", "find . -name bad.py",
                "cat python_bad.py", "wc -l python_bad.py"):
        assert q(cmd) is None, cmd
    (tmp_path / "deep.ipynb").write_text("[" * 200_000, encoding="utf-8")  # 아주 깊은 JSON: 노트북이 아니면 글 그대로
    assert q("jupyter nbconvert --to html deep.ipynb") is None


def test_env_read_by_file_tool(tmp_path):
    work = str(tmp_path)
    for name, want in ((".env", "env_read"), (".env.local", "env_read"), (".env.example", None), (".envrc", None)):
        assert file_call("Read", str(tmp_path / name), work, work) == want, name


def test_skill_tool_with_blocked_names():
    def skill(name):
        r = policy.decide({"tool_name": "Skill", "tool_input": {"skill": name}, "cwd": "."}, ALL_ON, [])
        return r and r["id"]

    for name in ("update-config", "/loop", "Fewer-Permission-Prompts", "schedule", "mcp__x__y"):
        assert skill(name) == "skill_slash", name
    assert skill("my-skill") is None and skill("review") is None


@pytest.mark.parametrize("hook", [
    {"tool_name": "Bash", "tool_input": {"command": ["git", "push"]}},
    {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": 5},
    {"tool_name": "Write", "tool_input": {"file_path": {"x": 1}}},
    {"tool_name": "Bash", "tool_input": "ls"}, {"tool_name": 5, "tool_input": {}}, {},
])
def test_shape_check(hook):
    assert not policy.shape_ok(hook)


def test_clean():
    assert policy.clean("a\ud800b\x00c\x1b\x7f" + "x" * 10, 8) == "a?b c  x"


# 처리기(소켓 없이) ----------------------------------------------------------------
def ctx_for(p, token="tok"):
    fails = []
    ctx = SimpleNamespace(session="s" * 32, token=token, proc=None, asked=set(), denied={}, active=True,
                          fail=fails.append)
    p.turns[token] = ctx
    return ctx, fails


def ask(p, hook, token="tok"):
    return p.judge(json.dumps({"turn": token, "hook": hook}).encode(), time.monotonic())


def test_judge_unknown_turn_and_bad_input(tmp_path):
    p = policy.Policy(tmp_path, [str(tmp_path)])
    ctx, fails = ctx_for(p)
    assert ask(p, {"tool_name": "Bash", "tool_input": {"command": "ls"}}, "nope")["allow"] is False
    assert p.judge(b"garbage", time.monotonic())["allow"] is False
    r = ask(p, {"tool_name": "Bash", "tool_input": {"command": ["ls"]}, "tool_use_id": "u1"})
    assert r["allow"] is False and "u1" in ctx.asked and fails == []
    assert ask(p, {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_use_id": "u2"}) == {"allow": True}
    for tool in ("Read", "Write"):  # 파일 도구 + 글이 아닌 cwd: 기록 요약을 만들다 예외가 나 판단 오류(턴 멈춤)가 되면 안 된다
        assert ask(p, {"tool_name": tool, "tool_input": {"file_path": "x.txt"}, "cwd": 5})["allow"] is False
    rows = p.events(0, None, None, 10)
    want = [("deny", "bad_input")] * 2 + [("allow", None), ("deny", "bad_input")]  # 새것부터
    assert [(e["decision"], e["rule"]) for e in rows] == want and rows[0]["summary"] == "x.txt" and fails == []


def test_judge_record_failure_still_marks_asked(tmp_path, monkeypatch):
    p = policy.Policy(tmp_path, [str(tmp_path)])
    ctx, fails = ctx_for(p)
    monkeypatch.setattr(policy.Policy, "record", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    r = ask(p, {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_use_id": "u1"})
    assert r["allow"] is False and "u1" in ctx.asked and len(fails) == 1  # 기록이 실패해도 빠짐 헛경보가 나지 않게


# 가짜 claude로 끝까지 ---------------------------------------------------------------
def call(cmd: str, **kw) -> dict:
    return {"name": "Bash", "input": {"command": cmd}, **kw}


def run_turn(c, env, sid, calls_=(), **ctl) -> None:
    set_ctl(env, calls=list(calls_), **ctl)
    assert send(c, sid).status_code == 202
    wait_idle(c, sid, 30)


def started(c, env) -> str:
    login(c, env)
    return make_session(c)


def test_rule_blocks_and_records(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("git push")])
    vs = [v for v in views(client, sid) if v["k"] in ("tool", "gate", "res")]
    assert [(v["k"], v["id"]) for v in vs] == [("tool", "toolu_1"), ("gate", "toolu_1"), ("res", "toolu_1")]
    assert vs[1] == {"k": "gate", "id": "toolu_1", "tool": "Bash", "brief": "git push", "rule": "git_push",
                     "name": "git push 막기", "agent": ""}
    assert vs[2]["error"] and "상황판 규칙 'git push 막기'에 막혔습니다" in vs[2]["text"] and "우회하지 말고" in vs[2]["text"]
    assert vs[2]["text"].startswith("상황판 규칙")  # JSON 거부라 훅 명령줄(경로 · 소켓 · 표지) 머리 없이 이유만
    [row] = hook_rows(env)
    assert (row["decision"], row["rule"], row["session"], row["summary"], row["tool_use_id"]) == (
        "deny", "git_push", sid, "git push", "toolu_1")
    assert turn_states(client, sid)[-1] == "done"


def test_turning_rule_off_applies_from_next_call(client, env, tmp_path):
    sid = started(client, env)
    go = tmp_path / "go"
    set_ctl(env, calls=[call("git push"), call("git push", wait_file=str(go))])
    send(client, sid)
    wait_for(lambda: [r["decision"] for r in hook_rows(env)] == ["deny"], what="첫 호출 기록")
    r = client.post("/api/rules/git_push", json={"on": False}, headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"id": "git_push", "on": False}
    go.touch()
    wait_idle(client, sid)
    assert [r["decision"] for r in hook_rows(env)] == ["deny", "allow"]  # 같은 턴의 다음 호출부터
    run_turn(client, env, sid, [call("git push")])
    assert hook_rows(env)[-1]["decision"] == "allow"
    assert client.post("/api/rules/git_push", json={"on": True}, headers=ORIGIN).status_code == 200
    run_turn(client, env, sid, [call("git push")])
    assert hook_rows(env)[-1]["decision"] == "deny"


def test_rule_state_survives_restart(env):
    with app_client(env) as c:
        login(c, env)
        assert c.post("/api/rules/kill_pid", json={"on": False}, headers=ORIGIN).status_code == 200
    with app_client(env) as c:
        login(c, env)
        rule = next(r for r in c.get("/api/rules").json()["rules"] if r["id"] == "kill_pid")
        assert rule["on"] is False and rule["changed_t"]


def test_subagent_and_mcp_calls_go_through_hook(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("git push", agent="general-purpose"), {"name": "mcp__fake__ping", "input": {}}])
    rows = hook_rows(env)
    assert [(r["tool"], r["decision"], r["agent"]) for r in rows] == [
        ("Bash", "deny", "general-purpose"), ("mcp__fake__ping", "allow", "")]
    assert [v["agent"] for v in views(client, sid) if v["k"] == "gate"] == ["general-purpose"]
    assert turn_states(client, sid)[-1] == "done"


def test_denied_call_that_ran_stops_turn(client, env):
    # 안전장치: 상황판이 막았는데(JSON 거부, 종료 0) 그 호출이 성공 결과로 오면 거부가 무시된 것. 턴을 멈춘다
    sid = started(client, env)
    run_turn(client, env, sid, [call("git push")], ignore_deny=True)
    assert turn_states(client, sid)[-1] == "failed"
    assert any(t.startswith("상황판이 막은 도구 호출이 실행됐습니다: Bash git push") for t in texts(client, sid, "error"))
    assert [r["decision"] for r in hook_rows(env)] == ["deny"]


def test_missing_hook_stops_turn_on_success(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("ls")], ignore_hooks="ok")
    assert turn_states(client, sid)[-1] == "failed"
    assert any(t.startswith("훅을 거치지 않은 도구 호출이 실행됐습니다: Bash ls") for t in texts(client, sid, "error"))
    assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("missing", "ran")]


def test_missing_hook_with_error_result_only_records(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("ls")], ignore_hooks="error")
    assert turn_states(client, sid)[-1] == "done" and texts(client, sid, "error") == []
    assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("missing", "error_result")]
    assert not [v for v in views(client, sid) if v["k"] == "gate"]


def test_denied_after_hook_is_marked(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("rm -rf build"), call("ls")], deny_after=["Bash"])
    rows = hook_rows(env)
    assert [(r["decision"], r["later"]) for r in rows] == [("allow", "denied"), ("allow", "denied")]
    end = [v for v in views(client, sid) if v["k"] == "end"][-1]
    assert [d["id"] for d in end["denied"]] == ["toolu_1", "toolu_2"]


def test_tool_mode_marks_fixed_rule_denial(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, mode="tool")
    rows = {r["tool_use_id"]: r for r in hook_rows(env)}
    assert set(rows) == {"toolu_bash", "toolu_read", "toolu_rm", "toolu_task", "toolu_sub"}
    assert rows["toolu_rm"]["later"] == "denied" and rows["toolu_sub"]["agent"] == "general-purpose"
    assert turn_states(client, sid)[-1] == "done"


def test_late_answer_is_denied(client, env, monkeypatch):
    monkeypatch.setattr(policy, "ANSWER_S", 0.3)
    real = policy.decide
    monkeypatch.setattr(policy, "decide", lambda *a: time.sleep(0.6) or real(*a))
    sid = started(client, env)
    run_turn(client, env, sid, [call("ls")])
    assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("deny", "late")]
    assert [v["rule"] for v in views(client, sid) if v["k"] == "gate"] == ["late"]
    assert turn_states(client, sid)[-1] == "done"


def boom(*a, **k):
    raise OSError("disk full")


@pytest.mark.parametrize("broken", ["decide", "record", "both"])
def test_judge_failure_blocks_and_stops_turn(client, env, monkeypatch, broken):
    if broken == "decide":
        monkeypatch.setattr(policy, "decide", lambda *a: 1 / 0)
    else:
        monkeypatch.setattr(policy.Policy, "record", boom)
    if broken == "both":  # 실패 도우미의 오류 줄도 못 적음: 그래도 claude는 꺼진다
        real_add = turns.Session.add
        monkeypatch.setattr(turns.Session, "add", lambda s, kind, data: boom() if kind == "error" else real_add(s, kind, data))
    sid = started(client, env)
    t = time.monotonic()
    run_turn(client, env, sid, [call("ls")], mode="linger", linger_s=15)
    assert time.monotonic() - t < 12  # 꺼지지 않으면 15초를 더 남는다
    assert turn_states(client, sid)[-1] == "failed"
    errors = texts(client, sid, "error")
    if broken != "both":
        assert len(errors) == 1 and errors[0].startswith("상황판 판단 · 기록에 실패해 도구 호출을 막고 턴을 멈췄습니다")
    if broken == "decide":
        assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("deny", "error")]


def test_late_failure_of_ended_turn_does_not_touch_next_turn(client, env, monkeypatch):
    hold, entered = threading.Event(), threading.Event()

    def stuck(*a, **k):
        entered.set()
        hold.wait(30)
        raise OSError("늦은 기록 실패")

    monkeypatch.setattr(policy.Policy, "record", stuck)
    sid = started(client, env)
    run_turn(client, env, sid, [call("ls")])  # 훅이 3초에 스스로 막고 턴이 끝난다(처리기는 붙잡힌 채)
    assert entered.is_set() and turn_states(client, sid)[-1] == "done"
    set_ctl(env, mode="linger", linger_s=3)
    send(client, sid)
    wait_for(lambda: turn_states(client, sid).count("answered") == 1, what="둘째 턴 답")
    hold.set()
    wait_idle(client, sid)
    assert turn_states(client, sid)[-1] == "done" and texts(client, sid, "error") == []


def test_slow_judgement_does_not_block_screen(env, monkeypatch):
    edit_config(env, auth_cache_s=60)
    real, judging = policy.decide, threading.Event()
    monkeypatch.setattr(policy, "decide", lambda *a: judging.set() or time.sleep(1.5) or real(*a))
    with app_client(env) as c:
        sid = started(c, env)
        other = make_session(c)
        c.get("/api/sessions")  # 로그인 확인을 미리 받아 둔다
        set_ctl(env, calls=[call("ls")])
        send(c, sid)
        assert judging.wait(10)
        set_ctl(env)
        for req in (lambda: c.get("/api/sessions"), lambda: c.get("/api/hook-events"), lambda: send(c, other)):
            t = time.monotonic()
            assert req().status_code in (200, 202)
            assert time.monotonic() - t < 0.5
        wait_idle(c, sid)
        wait_idle(c, other)
        assert turn_states(c, other)[-1] == "done"


@pytest.mark.parametrize("script, tail", [("import os, signal; os.kill(os.getpid(), signal.SIGTERM)", False),
                                          ("import time; time.sleep(10)", False),
                                          ("raise SystemExit(1)", False), ("raise SystemExit(1)", True)])
def test_failing_hook_command_blocks(client, env, monkeypatch, tmp_path, script, tail):
    gate = tmp_path / "gate.py"
    gate.write_text(script, encoding="utf-8")
    monkeypatch.setattr(policy, "GATE", gate)
    monkeypatch.setattr(policy, "HOOK_S", 1)
    if not tail:  # 꼬리 없이도 onFailure "block"이면 종료 1 · 신호 · 시간 초과가 모두 막힌다(실측 C5)
        monkeypatch.setattr(policy, "TAIL", "")
    sid = started(client, env)
    run_turn(client, env, sid, [call("ls")])
    [res] = [v for v in views(client, sid) if v["k"] == "res"]
    assert res["error"] and res["text"].startswith("PreToolUse:Bash hook error:")
    assert ("onFailure" in res["text"]) is not tail
    assert turn_states(client, sid)[-1] == "done"
    assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("missing", "error_result")]


def test_turn_settings_write_failure_fails_turn(client, env, monkeypatch):
    monkeypatch.setattr(policy.Policy, "settings_file", boom)
    sid = started(client, env)
    run_turn(client, env, sid)
    assert turn_states(client, sid)[-1] == "failed" and calls(env) == []


@pytest.mark.parametrize("bad", ["garbage", "folder"])
def test_broken_db_refuses_start(env, bad):
    db = env.var / "dash.sqlite"
    if bad == "folder":
        db.mkdir()
    else:
        db.write_bytes(b"not a database " * 100)
    with pytest.raises(RuntimeError):
        create_app(env.var)


def test_turn_settings_file_lifetime(env):
    (env.var / "run").mkdir()
    old = env.var / "run" / "settings-0123456789abcdef.json"
    old.write_text("{}", encoding="utf-8")
    with app_client(env) as c:
        sid = started(c, env)
        run_turn(c, env, sid)
        argv = calls(env)[0]["argv"]
        path = Path(argv[argv.index("--settings") + 1])
        assert path.parent == env.var / "run" and not path.exists() and old.exists()  # 뜰 때 남은 파일은 그대로
        token = path.stem.removeprefix("settings-")
        r = run_gate(c.app.state.policy.addr, token, b'{"tool_name": "Bash", "tool_input": {"command": "ls"}}')
        v = verdict(r)
        assert v[0] == "deny" and "모르는 턴" in v[1]  # 끝난 턴의 표지


def test_two_sessions_record_to_own_session(client, env):
    login(client, env)
    a, b = make_session(client), make_session(client)
    set_ctl(env, calls=[call("git push")], mode="linger", linger_s=1)
    send(client, a)
    send(client, b)
    wait_idle(client, a)
    wait_idle(client, b)
    want = {}
    for one in calls(env):
        argv = one["argv"]
        cid = argv[argv.index("--session-id") + 1]
        token = Path(argv[argv.index("--settings") + 1]).stem.removeprefix("settings-")
        want[token] = next(s for s in (a, b) if sess(client, s).meta["claude_session_id"] == cid)
    assert {r["turn"]: r["session"] for r in hook_rows(env)} == want and set(want.values()) == {a, b}
    for sid in (a, b):
        assert [v["k"] for v in views(client, sid)].count("gate") == 1


def test_odd_text_is_cleaned_in_records(client, env):
    sid = started(client, env)
    run_turn(client, env, sid, [call("echo \ud800\x07" + "x" * 400), {"name": "Ba\x01sh\ud800", "input": {},
                                                                      "agent": "ag\ud800\x1b"}])
    rows = hook_rows(env)
    assert rows[0]["summary"] == "echo ? " + "x" * 293
    assert (rows[1]["tool"], rows[1]["agent"]) == ("Ba sh?", "ag? ")
    assert turn_states(client, sid)[-1] == "done"


# API -----------------------------------------------------------------------
def test_rules_api(client, env):
    login(client, env)
    body = client.get("/api/rules").json()
    assert [r["id"] for r in body["rules"]] == ["git_push", "download", "kill_pid", "write_outside", "paid_api",
                                                "env_read", "nested_claude", "skill_slash", "data_ro", "gpu_env"]
    assert all(r["on"] is True and r["changed_t"] is None and r["tools"] and r["why"] for r in body["rules"])
    assert len(body["fixed"]) == 83 + 3 and "Bash(*sudo *)" in body["fixed"]  # 저장소 목록 83 + 저장소 밖에 둔 var 3
    assert client.get("/api/sessions").json()["gate"] == {"off": [], "last": None}
    for bad in ({"on": "false"}, {"on": 0}, {}, {"on": None}):
        assert client.post("/api/rules/git_push", json=bad, headers=ORIGIN).status_code == 422, bad
    assert client.post("/api/rules/nope", json={"on": False}, headers=ORIGIN).status_code == 404
    assert client.post("/api/rules/git_push", json={"on": False}).status_code == 403
    r = client.post("/api/rules/git_push", json={"on": False}, headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"id": "git_push", "on": False}
    gate = client.get("/api/sessions").json()["gate"]
    assert [(o["rule"], o["name"]) for o in gate["off"]] == [("git_push", "git push 막기")] and gate["off"][0]["t"]
    assert {k: gate["last"][k] for k in ("rule", "name", "on")} == {"rule": "git_push", "name": "git push 막기",
                                                                    "on": False}
    client.cookies.clear()
    assert client.get("/api/rules").status_code == 401


def test_rule_change_write_failure_keeps_state(client, env):
    login(client, env)
    client.app.state.policy.db.close()  # 잠금 안의 쓰기가 실패한다(sqlite3.ProgrammingError)
    assert client.post("/api/rules/git_push", json={"on": False}, headers=ORIGIN).status_code == 503
    assert next(r for r in client.get("/api/rules").json()["rules"] if r["id"] == "git_push")["on"] is True


def test_concurrent_rule_changes_keep_memory_and_db_together(tmp_path):
    """두 기기가 같은 규칙을 거의 같이 끔 · 켬: 지금 판단(메모리)과 재시작 뒤 상태(DB 마지막 줄)가 같아야 한다"""
    p = policy.Policy(tmp_path, [str(tmp_path)])
    paused, go = threading.Event(), threading.Event()

    class Slow(dict):  # 끄는 쪽이 기록한 뒤 메모리를 바꾸기 직전에 멈춘다
        def __setitem__(self, k, v):
            if v[0] is False:
                paused.set()
                go.wait(5)
            super().__setitem__(k, v)

    p.state = Slow(p.state)
    off = threading.Thread(target=p.set_rule, args=("git_push", False))
    off.start()
    assert paused.wait(5)
    on = threading.Thread(target=p.set_rule, args=("git_push", True))
    on.start()
    on.join(0.3)  # 켜는 쪽이 끄는 쪽의 기록과 메모리 사이에 끼면 안 된다(잠금은 1초까지 기다림)
    go.set()
    off.join(5)
    on.join(5)
    p.close()
    again = policy.Policy(tmp_path, [str(tmp_path)])
    assert again.state["git_push"] == p.state["git_push"] and again.last == p.last
    again.close()


def test_problem_filter_includes_later_denied(tmp_path):
    """조각 48: 훅은 허용했고 고정 거부 · 자동 판단이 막은 줄(later denied)도 '문제만'에. '막힘'(deny)에는 넣지 않는다"""
    p = policy.Policy(tmp_path, [str(tmp_path)])
    ctx, _ = ctx_for(p)
    for tid in ("u1", "u2"):
        assert ask(p, {"tool_name": "Read", "tool_input": {"file_path": "x"}, "tool_use_id": tid}) == {"allow": True}
    p.mark_denied("tok", "u1")
    later = [(e["decision"], e["later"]) for e in p.events(0, None, "problem", 10)]
    assert later == [("allow", "denied")]
    assert p.events(0, None, "deny", 10) == [] and len(p.events(0, None, None, 10)) == 2
    p.close()


def test_hook_events_api(client, env):
    login(client, env)
    a, b = make_session(client), make_session(client)
    run_turn(client, env, a, [call("git push")])
    run_turn(client, env, b, [call("ls")])
    events = client.get("/api/hook-events").json()["events"]
    assert [(e["decision"], e["session"]) for e in events] == [("allow", b), ("deny", a)]  # 새것부터
    assert set(events[0]) == {"id", "t", "session", "turn", "agent", "tool", "summary", "decision", "rule", "later"}
    assert [e["session"] for e in client.get(f"/api/hook-events?session={a}").json()["events"]] == [a]
    assert [e["decision"] for e in client.get("/api/hook-events?decision=deny").json()["events"]] == ["deny"]
    assert [e["id"] for e in client.get(f"/api/hook-events?after={events[1]['id']}").json()["events"]] == [
        events[0]["id"]]
    assert len(client.get("/api/hook-events?limit=1").json()["events"]) == 1
    c = make_session(client)
    run_turn(client, env, c, [call("ls")], ignore_hooks="error")  # 빠짐(훅을 거치지 않은 호출)
    problem = client.get("/api/hook-events?decision=problem").json()["events"]  # 조각 24 기록 화면 '문제만': 막힘 + 빠짐
    assert [(e["decision"], e["session"]) for e in problem] == [("missing", c), ("deny", a)]
    for q in ("limit=0", "limit=501", "session=xyz", f"session={a.upper()}", "decision=nope", "after=-1",
              f"after={2**63}", "after=" + "9" * 25):  # SQLite 정수 밖: 500이 아니라 422
        assert client.get(f"/api/hook-events?{q}").status_code == 422, q
    assert client.get(f"/api/hook-events?after={2**63 - 1}").json() == {"events": []}


# 리눅스에서만 -------------------------------------------------------------------
@LINUX_ONLY
def test_unix_socket_place_and_mode(client, env):
    addr = client.app.state.policy.addr
    path = Path(addr.removeprefix("unix:"))
    assert addr.startswith("unix:") and path == env.var / "run" / "hook.sock"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@LINUX_ONLY
def test_leftover_socket_is_replaced_and_other_file_refused(env):
    run = env.var / "run"
    run.mkdir()
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(run / "hook.sock"))  # 비정상 종료 뒤 남은 소켓 파일(듣는 곳 없음)
    s.close()
    with app_client(env) as c:
        sid = started(c, env)
        run_turn(c, env, sid, [call("git push")])
        assert [r["decision"] for r in hook_rows(env)] == ["deny"]
    (run / "hook.sock").write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError), app_client(env):
        pass


@LINUX_ONLY
def test_long_socket_path_refuses_start(env):
    var = env.var.parent / ("v" * 200) / "var"
    var.mkdir(parents=True)
    (var / "config.json").write_bytes((env.var / "config.json").read_bytes())
    with pytest.raises(RuntimeError), TestClient(create_app(var), base_url=BASE):
        pass


@LINUX_ONLY
def test_gate_unix_without_listener_blocks(tmp_path):
    dead = tmp_path / "dead.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(dead))
    s.close()
    assert verdict(run_gate(f"unix:{dead}"))[0] == "deny"
    assert verdict(run_gate(f"unix:{tmp_path / 'none.sock'}"))[0] == "deny"


@LINUX_ONLY
def test_link_to_outside_is_blocked(tmp_path):
    work = os.path.realpath(tmp_path / "work")
    os.makedirs(work)
    os.makedirs(tmp_path / "out")
    os.symlink(tmp_path / "out", os.path.join(work, "link"))
    assert file_call("Write", os.path.join(work, "link", "x"), work, work) == "write_outside"


@LINUX_ONLY
def test_link_to_env_is_blocked(tmp_path):
    (tmp_path / ".env").write_text("K=v\n", encoding="utf-8")
    os.symlink(tmp_path / ".env", tmp_path / "cfg")  # 이름만으로는 .env가 아니다: 실제 경로의 이름을 본다
    assert file_call("Read", str(tmp_path / "cfg"), str(tmp_path), str(tmp_path)) == "env_read"


# 흐름 규칙(조각 7): workflows/<흐름>/hooks.json의 protect ---------------------------------
ALL_OFF = dict.fromkeys(ALL_ON, False)
SETTINGS_DENY = json.loads(turns.SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]


def flow_rule(*paths, **more) -> dict:
    return {"id": "synth_protect", "name": "합성: 원본 데이터 지우기 · 덮어쓰기 막기",
            "tools": ["Bash", "Write", "Edit", "NotebookEdit"], "check": "protect", "paths": list(paths),
            "why": "원본 데이터셋 · 기존 생성 코드 · 관절 틀은 읽기만 합니다"} | more


@pytest.fixture
def flow(tmp_path, monkeypatch):
    """시험용 흐름 폴더(flow_a: 보호 폴더 prot를 지키는 규칙 1개)와 그 규칙(읽은 모양)"""
    root, prot, cwd = tmp_path / "workflows", tmp_path / "prot", tmp_path / "cw"
    for d in (root / "flow_a", prot / "sub", cwd):
        d.mkdir(parents=True)
    (root / "flow_a" / "hooks.json").write_text(json.dumps([flow_rule(prot.as_posix())]), encoding="utf-8")
    monkeypatch.setattr(turns, "WORKFLOWS", root)  # 흐름 폴더는 turns.WORKFLOWS 한 곳(조각 11과 합침)
    loaded = policy.load_flow_rules(root)
    assert loaded["flow_a"]["broken"] is None
    return SimpleNamespace(root=root, prot=prot.as_posix(), cwd=str(cwd), rules=loaded["flow_a"]["rules"])


def guarded(flow, tool: str, inp: dict, cwd: str | None = None, on: dict = ALL_OFF) -> str | None:
    r = policy.decide({"tool_name": tool, "tool_input": inp, "cwd": cwd or flow.cwd}, on, [], flow.rules)
    return r and r["id"]


@pytest.mark.parametrize("cmd", [
    "rm -rf {P}/x", "cd {P} && rm f", "echo 1 > {P}/a", "sed -i s/a/b/ {P}/f", "git -C {P} checkout .",
    "python x.py --out {P}/y", "python x.py --out={P}/y", "tee {P}/a", "cat {P}/a > copy.txt", "cat {P}/a 2>err",
    "find {P} -name x -delete", "find {P} -name x -exec rm {{}} +", "find {P} -execdir rm {{}} +", "find {P} -fprint o",
    "git -C {P} diff --output=d.patch", "git -C {P} commit -m x", "git -C {P} -c a=b reset --hard",
    "cat $(rm -rf {P}/x)", "ls {P}; rm -rf {P}/x", "FOO=1 rm {P}/x", "mv {P}/a {P}/b", "cp x {P}/", "touch {P}/n",
    "ls {P} | xargs rm", "cat {P}/sub/../a | tee out", "/bin/rm {P}/x", "'rm' {P}/x", "cat {P}/a\nrm {P}/a",
    # 검토 반영: 보호 폴더의 조상(D)으로 옮긴 뒤 상대 경로 · 조상째 지우기 · 짧은 옵션에 붙인 경로 · 명령을 띄우는 git 옵션
    "cd {D} && rm -rf prot/sub", "rm -rf {D}", "cd {D}; mv prot gone", "git -C {D} clean -fdx", "cd {D}; echo x > prot/a",
    "env -C {D} rm -rf prot", "tar -C {D} -xf /tmp/evil.tar", "sort -o{P}/a.txt /tmp/in.txt", "python make.py -o{P}/x",
    "git -C {P} grep -Orm -e import", "git -C {P} grep --open-files-in-pager=rm x", "git -C {P} -c core.fsmonitor=/tmp/x status",
    "git -C {P} --config-env=core.pager=X log", "git -C {P} diff --ext-diff", "git -C {P} log -p --textconv"])
def test_protect_blocks_shell_writes(flow, cmd):
    assert guarded(flow, "Bash", {"command": cmd.format(P=flow.prot, D=flow.prot.rsplit("/", 1)[0])}) == "synth_protect"


@pytest.mark.parametrize("cmd", [
    "ls {P}", "ls -la {P}/sub", "cat {P}/a.json | head", "cat {P}/a.json | head -3 | wc -l", "git -C {P} log",
    "git -C {P} show HEAD", "git -C {P} status && git -C {P} diff", "find {P} -name '*.py'", "grep -r x {P}",
    "cd {P} && ls", "stat {P}/a; file {P}/a; du -sh {P}", "/usr/bin/tail -n 3 {P}/a",
    "ls {D}", "cd {D} && ls prot", "find {D} -name x", "git -C {P} grep -n import",
    "rm -rf build", "rm -rf {P}-other/x", "python x.py --out out/y", "echo 1 > note.txt"])  # 끝 줄: 보호 폴더를 건드리지 않음
def test_protect_allows_reads_and_other_folders(flow, cmd):
    assert guarded(flow, "Bash", {"command": cmd.format(P=flow.prot, D=flow.prot.rsplit("/", 1)[0])}) is None


def test_protect_relative_paths_use_hook_cwd(flow):
    inside_cwd = flow.prot + "/sub"
    assert guarded(flow, "Bash", {"command": "rm f"}, cwd=inside_cwd) == "synth_protect"
    assert guarded(flow, "Bash", {"command": "python make.py"}, cwd=flow.prot) == "synth_protect"  # 읽기 목록 밖(안전 쪽)
    assert guarded(flow, "Bash", {"command": "ls"}, cwd=inside_cwd) is None
    assert guarded(flow, "Bash", {"command": "cat a | wc -l"}, cwd=flow.prot) is None
    assert guarded(flow, "Bash", {"command": "rm ../prot/x"}) == "synth_protect"
    assert guarded(flow, "Bash", {"command": "rm ../other/x"}) is None


def test_protect_file_tools(flow):
    for tool, inp in (("Write", {"file_path": flow.prot + "/a"}), ("Edit", {"file_path": flow.prot + "/sub/b.py"}),
                      ("NotebookEdit", {"notebook_path": flow.prot + "/n.ipynb"}), ("Write", {"file_path": "../prot/a"}),
                      ("Edit", {"file_path": flow.prot + "/sub/../a"}), ("Write", {"file_path": flow.prot + "/a\0"})):
        assert guarded(flow, tool, inp) == "synth_protect", (tool, inp)
    for tool, inp in (("Write", {"file_path": "a.txt"}), ("Edit", {"file_path": flow.prot + "-other/a"}),
                      ("Read", {"file_path": flow.prot + "/a"}), ("Write", {})):  # Read는 걸지 않는다
        assert guarded(flow, tool, inp) is None, (tool, inp)


def test_protect_blocks_unresolved_paths(flow, monkeypatch):
    """풀지 못한 경로(NUL · 글이 아닌 cwd 등, 플랫폼마다 다름)는 막는 쪽으로: 실제 경로를 풀 수 없다고 흉내 낸다"""
    monkeypatch.setattr(policy, "resolve", lambda path, cwd: None)
    assert guarded(flow, "Write", {"file_path": "a.txt"}) == "synth_protect"
    assert guarded(flow, "Bash", {"command": "rm a.txt"}) == "synth_protect"


def test_flow_rules_come_after_global_rules(flow):
    assert guarded(flow, "Bash", {"command": f"git -C {flow.prot} push"}, on=ALL_ON) == "git_push"  # 전체 규칙이 먼저
    assert guarded(flow, "Bash", {"command": f"rm {flow.prot}/x"}, on=ALL_ON) == "synth_protect"  # 하나라도 막으면 막음
    assert policy.decide({"tool_name": "Bash", "tool_input": {"command": f"rm {flow.prot}/x"}, "cwd": flow.cwd},
                         ALL_ON, []) is None  # 흐름 규칙이 붙지 않은 턴


@LINUX_ONLY
def test_protect_follows_links(flow, tmp_path):
    os.symlink(flow.prot, os.path.join(flow.cwd, "door"))
    assert guarded(flow, "Bash", {"command": "rm door/x"}) == "synth_protect"
    assert guarded(flow, "Write", {"file_path": "door/x"}) == "synth_protect"


@pytest.mark.parametrize("doc", [
    "{", "{}", '"x"', [flow_rule("/p") | {"extra": 1}], [flow_rule("/p", check="nope")], [flow_rule("rel/path")],
    [flow_rule()], [flow_rule("/p", id="git_push")], [flow_rule("/p", id="late")], [flow_rule("/p", tools="Bash")],
    [flow_rule("/p", tools=[])], [flow_rule("/p"), flow_rule("/q")], [flow_rule("/p", why="")], [flow_rule("/p", paths="/p")],
    [{k: v for k, v in flow_rule("/p").items() if k != "why"}], [flow_rule("/p\0")], [5]],
    ids=[str(i) for i in range(17)])
def test_broken_flow_rule_files(tmp_path, doc):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "hooks.json").write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    (tmp_path / "no_rules").mkdir()  # hooks.json이 없는 흐름: 규칙도 고장도 없음
    got = policy.load_flow_rules(tmp_path)
    assert set(got) == {"f"} and got["f"]["rules"] == [] and got["f"]["broken"].startswith("f/hooks.json")
    assert str(tmp_path) not in got["f"]["broken"]  # 문구에 서버 경로 없음


def test_flow_that_needs_rules_without_file_is_broken(tmp_path):
    """등록표(flows.FLOWS)에 rules가 있는 흐름은 폴더가 있는데 hooks.json이 없으면 규칙 0개로 돌지 않고 고장(턴 503)"""
    (tmp_path / "yolo_synth").mkdir()
    (tmp_path / "no_rules").mkdir()
    got = policy.load_flow_rules(tmp_path)
    assert set(got) == {"yolo_synth"} and got["yolo_synth"]["rules"] == []
    assert got["yolo_synth"]["broken"].startswith("yolo_synth/hooks.json") and str(tmp_path) not in got["yolo_synth"]["broken"]
    assert {n: f.get("rules") for n, f in flows.FLOWS.items()} == {"sample": None, "yolo_synth": ["synth_protect"], "public_docs": ["docs_only"]}


def test_repo_flow_rules_and_fixed_lines():
    got = policy.load_flow_rules(turns.WORKFLOWS)
    assert got["yolo_synth"]["broken"] is None
    [rule] = got["yolo_synth"]["rules"]
    assert (rule["id"], rule["check"], rule["tools"]) == ("synth_protect", "protect", ["Bash", "Write", "Edit", "NotebookEdit"])
    assert rule["paths"] and all(p.startswith("/") for p in rule["paths"])
    # 고정 거부: 흐름 지침 편집(흐름 폴더를 work_dirs에 넣어도) · GPU 0 고정을 푸는 꼴(조각 7)
    assert {"Edit(//mnt/data0/agent-dash/workflows/*/CLAUDE.md)", "Bash(*env -i*)",
            "Bash(*env --ignore-environment*)", "Bash(*systemd-run*)",
            "Bash(*workflows/*hooks.json*)", "Bash(*workflows/*.md*)"} <= set(SETTINGS_DENY)  # 셸로 규칙 · 지침 고치기
    assert len(SETTINGS_DENY) == len(set(SETTINGS_DENY)) == 83
    # 셸 거부가 흐름 지침 전부(조각 7 CLAUDE.md · 조각 11 doc_common_rules.md · doc_qa.md)를 덮는다(fnmatch로 어림)
    import fnmatch
    shell = [r[5:-1] for r in SETTINGS_DENY if r.startswith("Bash(")]
    for cmd in ("sed -i s/a/b/ /r/workflows/public_docs/doc_qa.md", "tee /r/workflows/public_docs/doc_common_rules.md",
                "echo x >> workflows/yolo_synth/CLAUDE.md"):
        assert any(fnmatch.fnmatchcase(cmd, g) for g in shell), cmd


def flow_session(c, sid: str, name: str = "flow_a") -> None:
    """세션을 흐름 세션으로(meta flow = 실행 id). 실행 id -> 흐름 이름은 flows.Runs가 잇는 자리를 바꿔 끼운다"""
    sess(c, sid).set(flow="r" * 32)
    c.app.state.policy.flow_of = lambda rid: name if rid == "r" * 32 else None


def flow_turn(c, env, sid, cmd: str):
    """흐름 세션의 턴 1번(채팅 입력은 409라 턴 실행기로 바로)"""
    set_ctl(env, calls=[call(cmd)])
    r = c.app.state.runner.start(sess(c, sid), "가이드를 써 줘")
    if r is None:
        wait_idle(c, sid, 30)
    return r


def test_flow_rules_attach_to_flow_sessions_only(flow, env):
    edit_config(env, work_dirs=[str(env.work), str(flow.root / "flow_a")])
    with app_client(env) as c:
        login(c, env)
        plain, by_meta, by_dir = make_session(c), make_session(c), make_session(c, work_dir=str(flow.root / "flow_a"))
        cmd = f"rm -rf {flow.prot}/x"
        run_turn(c, env, plain, [call(cmd)])  # 보통 세션: 붙지 않는다
        assert [(r["decision"], r["rule"]) for r in hook_rows(env)] == [("allow", None)]
        flow_session(c, by_meta)
        assert flow_turn(c, env, by_meta, cmd) is None  # (가) 흐름 세션: 작업 폴더가 흐름 폴더 밖이어도
        run_turn(c, env, by_dir, [call(cmd)])  # (나) 작업 폴더가 workflows/<이름>/ 안
        rows = hook_rows(env)[1:]
        assert [(r["decision"], r["rule"], r["session"]) for r in rows] == [("deny", "synth_protect", by_meta),
                                                                           ("deny", "synth_protect", by_dir)]
        gate = [v for v in views(c, by_dir) if v["k"] == "gate"]
        assert [(v["rule"], v["name"]) for v in gate] == [("synth_protect", "합성: 원본 데이터 지우기 · 덮어쓰기 막기")]
        assert flow_turn(c, env, by_meta, f"ls {flow.prot}") is None and hook_rows(env)[-1]["decision"] == "allow"
        assert flow_turn(c, env, by_meta, "git push") is None and hook_rows(env)[-1]["rule"] == "git_push"
        body = c.get("/api/rules").json()
        assert body["flows"] == [{"flow": "flow_a", "broken": None, "rules": [
            {"id": "synth_protect", "name": "합성: 원본 데이터 지우기 · 덮어쓰기 막기",
             "tools": ["Bash", "Write", "Edit", "NotebookEdit"], "why": "원본 데이터셋 · 기존 생성 코드 · 관절 틀은 읽기만 합니다"}]}]


def test_broken_flow_rules_refuse_only_that_flows_turns(flow, env):
    (flow.root / "flow_b").mkdir()
    (flow.root / "flow_b" / "hooks.json").write_text("{", encoding="utf-8")
    with app_client(env) as c:  # 상황판은 뜬다
        login(c, env)
        ok_flow, bad_flow, plain = make_session(c), make_session(c), make_session(c)
        flow_session(c, bad_flow, "flow_b")
        r = flow_turn(c, env, bad_flow, "ls")
        assert r[0] == 503 and r[1].startswith("흐름 규칙 고장: flow_b/hooks.json")
        assert sess(c, bad_flow).meta["status"] == "idle" and calls(env) == []
        run_turn(c, env, plain, [call("ls")])  # 다른 세션 · 다른 흐름은 그대로
        sess(c, ok_flow).set(flow="q" * 32)
        c.app.state.policy.flow_of = lambda rid: {"q" * 32: "flow_a", "r" * 32: "flow_b"}.get(rid)
        assert flow_turn(c, env, ok_flow, "ls") is None
        flows_ = {f["flow"]: f for f in c.get("/api/rules").json()["flows"]}
        assert flows_["flow_b"]["rules"] == [] and flows_["flow_b"]["broken"].startswith("flow_b/hooks.json")
        assert flows_["flow_a"]["broken"] is None


# Antigravity (agy) 훅 · 정규화 · 설정 파일 · 통합 -----------------------------------
def run_agy_gate(stdin: bytes, env_extra: dict | None = None, args=None):
    env_map = {k: v for k, v in os.environ.items()
               if k not in ("AGENT_DASH_HOOK_ADDR", "AGENT_DASH_TURN_TOKEN", "AGENT_DASH_RULES_FILE")}
    if env_extra:
        env_map.update(env_extra)
    argv = [sys.executable, "-I", "-S", str(GATE), *(args if args is not None else ["--agy"])]
    return subprocess.run(argv, input=stdin, env=env_map, capture_output=True, timeout=15)


def test_agy_gate_env_unset_and_session_start(tmp_path):
    r = run_agy_gate(b'{"eventName": "PreToolUse"}')
    assert r.returncode == 0 and json.loads(r.stdout) == {}
    rules = tmp_path / "rules.md"
    rules.write_text("# 규칙\n- 테스트\n", encoding="utf-8")
    r2 = run_agy_gate(
        b'{"eventName": "SessionStart", "cwd": "."}',
        {"AGENT_DASH_HOOK_ADDR": "tcp:127.0.0.1:1", "AGENT_DASH_TURN_TOKEN": "t" * 16,
         "AGENT_DASH_RULES_FILE": str(rules)},
    )
    assert r2.returncode == 0
    assert json.loads(r2.stdout) == {"injectSteps": [{"systemMessage": {"systemMessage": "# 규칙\n- 테스트\n"}}]}


def test_agy_gate_allow_deny_and_fail_closed(server):
    addr, got = server(b'{"allow": true}\n')
    tok = "a" * 16
    hook = {"eventName": "PreToolUse", "toolCall": {"toolName": "run_command", "args": {"CommandLine": "ls"}}}
    r = run_agy_gate(json.dumps(hook).encode(), {"AGENT_DASH_HOOK_ADDR": addr, "AGENT_DASH_TURN_TOKEN": tok})
    assert r.returncode == 0 and json.loads(r.stdout) == {}
    assert json.loads(got[0]) == {"turn": tok, "engine": "agy", "hook": hook}

    addr2, _ = server(json.dumps({"allow": False, "reason": "금지 명령" + "x" * 600}).encode() + b"\n")
    r2 = run_agy_gate(json.dumps(hook).encode(), {"AGENT_DASH_HOOK_ADDR": addr2, "AGENT_DASH_TURN_TOKEN": tok})
    assert r2.returncode == 0
    out2 = json.loads(r2.stdout)
    assert out2["decision"] == "deny" and out2["reason"] == "금지 명령" + "x" * 495

    # 소켓 오류 · 시간 초과 · 깨진 답 · 잘못된 stdin 모두 종료 0 + JSON deny (fail-closed)
    dead = socket.create_server(("127.0.0.1", 0))
    dead_port = dead.getsockname()[1]
    dead.close()
    for bad_addr, stdin in [(f"tcp:127.0.0.1:{dead_port}", b'{"eventName":"PreToolUse"}'),
                            (addr, b"not json")]:
        rb = run_agy_gate(stdin, {"AGENT_DASH_HOOK_ADDR": bad_addr, "AGENT_DASH_TURN_TOKEN": tok})
        assert rb.returncode == 0 and json.loads(rb.stdout)["decision"] == "deny"


def test_agy_normalize_hook_and_nested_rule(tmp_path):
    work = os.path.realpath(tmp_path / "work")
    os.makedirs(work)
    h_cmd = {"toolCall": {"id": "c1", "toolName": "run_command", "args": {"CommandLine": "agy -p hi", "Cwd": work}}}
    n_cmd = policy.normalize_hook(h_cmd, "agy")
    assert n_cmd["tool_name"] == "Bash" and n_cmd["tool_input"]["command"] == "agy -p hi"
    assert policy.decide(n_cmd, ALL_ON, [work])["id"] == "nested_claude"
    assert bash("~/.local/bin/agy --conversation abc", only("nested_claude")) == "nested_claude"
    assert bash("grep -r agy .", only("nested_claude")) is None
    assert bash("which agy", only("nested_claude")) is None

    for raw_tool, mapped, key in [("write_file", "Write", "TargetFile"), ("edit_file", "Edit", "TargetFile"),
                                  ("read_file", "Read", "AbsolutePath")]:
        h = {"toolCall": {"toolName": raw_tool, "args": {key: str(tmp_path / "out.txt")}}, "cwd": work}
        nh = policy.normalize_hook(h, "agy")
        assert nh["tool_name"] == mapped and nh["tool_input"]["file_path"] == str(tmp_path / "out.txt")
        if mapped in ("Write", "Edit"):
            assert policy.decide(nh, ALL_ON, [work])["id"] == "write_outside"

    h_env = {"toolCall": {"toolName": "read_file", "args": {"AbsolutePath": os.path.join(work, ".env")}}, "cwd": work}
    assert policy.decide(policy.normalize_hook(h_env, "agy"), ALL_ON, [work])["id"] == "env_read"


def test_agy_unknown_tool_is_blocked(tmp_path, monkeypatch):
    """조각 48: agy의 표에 없는 도구 이름은 상황판 규칙을 모두 비켜 가므로 막는다(실측 뒤 AGY_READS에 더함).
    Claude의 모르는 이름(MCP · 하위 에이전트)은 지금처럼 규칙에 안 걸리면 허용"""
    p = policy.Policy(tmp_path, [str(tmp_path)])
    ctx, fails = ctx_for(p)

    def agy(name, tid, engine="agy"):
        hook = {"toolCall": {"id": tid, "toolName": name, "args": {"CommandLine": "git status"}}, "cwd": str(tmp_path)}
        return p.judge(json.dumps({"turn": "tok", "engine": engine, "hook": hook}).encode(), time.monotonic())

    r = agy("list_dir", "c1")
    assert r["allow"] is False and "모르는" in r["reason"] and ctx.denied["c1"]["rule"] == "unknown_tool"
    assert agy("Bash", "c0")["allow"] is False and ctx.denied["c0"]["rule"] == "unknown_tool"  # 표 밖 날 이름(재검토)
    assert agy("run_command", "c2") == {"allow": True}
    assert p.judge(json.dumps({"turn": "tok", "hook": {"tool_name": "mcp__x__y", "tool_input": {}, "tool_use_id": "c3"}})
                   .encode(), time.monotonic()) == {"allow": True}
    monkeypatch.setattr(turns, "AGY_READS", frozenset({"list_dir"}))
    assert agy("list_dir", "c4") == {"allow": True}
    assert [(e["decision"], e["rule"]) for e in p.events(0, None, None, 10)][::-1] == [
        ("deny", "unknown_tool"), ("deny", "unknown_tool"), ("allow", None), ("allow", None), ("allow", None)]
    assert fails == []
    p.close()


def test_agy_unclear_input_is_blocked(tmp_path):
    """조각 48 검토: 표의 agy 도구인데 대상 칸(명령 · 파일)이 없거나, 이름이 다른 칸 둘이 다른 값이면 무엇이 돌지 몰라 막는다"""
    p = policy.Policy(tmp_path, [str(tmp_path)])
    ctx, fails = ctx_for(p)

    def agy(tid, name, args):
        hook = {"toolCall": {"id": tid, "toolName": name, "args": args}, "cwd": str(tmp_path)}
        return p.judge(json.dumps({"turn": "tok", "engine": "agy", "hook": hook}).encode(), time.monotonic())

    for i, (name, args) in enumerate([("run_command", {"Command": "git push"}), ("read_file", {}),
                                      ("run_command", {"CommandLine": "git push", "command": "ls"}),
                                      ("write_to_file", {"target_file": "/etc/x"})]):
        assert agy(f"c{i}", name, args)["allow"] is False and ctx.denied[f"c{i}"]["rule"] == "bad_input", args
    assert agy("c9", "run_command", {"CommandLine": "ls", "command": "ls"}) == {"allow": True}
    assert "Command" in p.events(0, None, "deny", 10)[-1]["summary"]  # 기록 요약에 받은 칸 이름(재검토)
    assert fails == []
    p.close()


def test_deny_rules_follow_the_repo(tmp_path, monkeypatch):
    """고정 거부는 절대 경로 글자로 맞춰 본다: 저장소를 다른 자리에 두거나 var를 옮겨도(저장소 안 다른 이름 포함) 토큰 · API 키 읽기와
    상황판 고치기를 막는다"""
    dash = tmp_path / "here" / "backend"
    monkeypatch.setattr(policy, "DASH", dash)
    here = "//" + dash.parent.as_posix().lstrip("/")
    for var in (dash / "var", tmp_path / "var", dash / "state"):
        moved = var.as_posix().lstrip("/")
        extra = [] if var == dash / "var" else [f"Read(//{moved}/**)", f"Edit(//{moved}/**)", f"Bash(*{moved}*)"]
        (var / "run").mkdir(parents=True)
        p = policy.Policy(var, [])
        p.addr = "unix:/x"
        try:
            deny = p.deny_rules()
            assert len(deny) == len(SETTINGS_DENY) + len(extra) and deny[len(SETTINGS_DENY):] == extra
            assert not any(policy.REPO in r for r in deny) and "Bash(*sudo *)" in deny
            assert {f"Read({here}/backend/var/**)", f"Edit({here}/backend/**)", f"Edit({here}/frontend/**)",
                     f"Edit({here}/**/.claude/**)"} <= set(deny)
            sent = json.loads(p.settings_file("t").read_text(encoding="utf-8"))["permissions"]["deny"]
            assert sent == p.fixed() == deny
        finally:
            p.close()


def test_agy_settings_and_hooks_merge(client, env, tmp_path):
    p = client.app.state.policy
    sf = p.agy_settings_file("tok1")
    try:
        deny = json.loads(sf.read_text(encoding="utf-8"))["permissions"]["deny"]
        assert any(d.startswith("command(regex:") and "sudo" in d for d in deny)
        dash = "/" + turns.DASH.as_posix().lstrip("/")  # 적힌 저장소 자리가 아니라 실제 자리
        web = dash.removesuffix("backend") + "frontend"
        assert f"read_file({dash}/var/**)" in deny
        assert f"write_file({dash}/**)" in deny and f"write_file({web}/**)" in deny
    finally:
        sf.unlink()

    # Claude 턴은 .agents/hooks.json을 만들지 않는다
    login(client, env)
    cl_sid = make_session(client, engine="claude")
    send(client, cl_sid)
    wait_idle(client, cl_sid)
    assert not (env.work / ".agents" / "hooks.json").exists()

    # 기존 .agents/hooks.json 키를 유지하며 agent_dash_gate만 병합
    agents_dir = env.work / ".agents"
    agents_dir.mkdir()
    (agents_dir / "hooks.json").write_text(json.dumps({"user_custom": {"enabled": True}}), encoding="utf-8")
    agy_sid = make_session(client, engine="agy")
    set_ctl(env, agy_mode="tool_use", calls=[
        {"name": "run_command", "input": {"CommandLine": "git status"}},
        {"name": "run_command", "input": {"CommandLine": "git push"}},
        {"name": "write_file", "input": {"TargetFile": str(tmp_path / "escape.txt")}},
    ])
    send(client, agy_sid)
    wait_idle(client, agy_sid)
    merged = json.loads((agents_dir / "hooks.json").read_text(encoding="utf-8"))
    assert merged["user_custom"] == {"enabled": True}
    assert "agent_dash_gate" in merged and merged["agent_dash_gate"]["PreToolUse"][0]["matcher"] == "*"

    rows = hook_rows(env)
    assert [(r["agent"], r["tool"], r["decision"], r["rule"]) for r in rows] == [
        ("agy", "Bash", "allow", None),
        ("agy", "Bash", "deny", "git_push"),
        ("agy", "Write", "deny", "write_outside"),
    ]
    assert turn_states(client, agy_sid)[-1] == "done"

    # 훅 거부 무시 · 훅 빠짐 감지
    set_ctl(env, agy_mode="tool_use", calls=[{"name": "run_command", "input": {"CommandLine": "git push"}}], ignore_deny=True)
    send(client, agy_sid)
    wait_idle(client, agy_sid)
    assert turn_states(client, agy_sid)[-1] == "failed"
    assert any("거부가 무시됨" in t for t in texts(client, agy_sid, "error"))

    set_ctl(env, agy_mode="tool_use", calls=[{"name": "run_command", "input": {"CommandLine": "ls"}}], ignore_hooks="ok")
    send(client, agy_sid)
    wait_idle(client, agy_sid)
    assert turn_states(client, agy_sid)[-1] == "failed"
    assert (hook_rows(env)[-1]["decision"], hook_rows(env)[-1]["rule"]) == ("missing", "ran")
