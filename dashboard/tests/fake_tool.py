"""테스트용 가짜 도구(작업 규약: <실행기> fake_tool.py --config <job.json> --out <폴더>)

job.json의 칸으로 동작을 정한다(모두 생략 가능)
- steps · delay: 진행 줄 n개(기본 3), 줄 사이 초 / rc: 끝 종료 코드
- result: 0 결과 줄 없음 · 1 {"steps": n}(기본) · 2 NaN이 든 결과 · 3 64KiB 넘는 결과(줄은 UTF-8 약 45KB라 줄 상한 안,
  ASCII JSON으로는 약 90KB)
- noise: JSON 아닌 줄 · 배열 JSON · 2000자 넘는 줄 · 범위 밖 progress(1.5 · 글자 · NaN) · 모르는 키만 · msg에 \\ud800
  · UTF-8이 아닌 바이트, 결과에도 \\ud800
- long: 줄바꿈 없는 200KiB(\\r로 진행을 그리는 꼴)를 한 줄로 낸 뒤 보통 진행 줄 / flood: 진행 줄 n개를 쉬지 않고
- files: out/ 아래 a.txt · d/x.txt · 한글 이름 파일, 리눅스는 바깥 · 안을 가리키는 링크 · 바깥을 가리키는 중간 폴더 링크
  · UTF-8이 아닌 이름
- escape: out 밖(작업 폴더 · var · 시험 임시 폴더 · /tmp · 홈 · /run/user/<uid> · /dev/shm)과 out · TMPDIR에 쓰기를
  해 보고 결과에 담는다(이름 agentdash_escape_<PID>)
- dump: argv · 환경변수 · 현재 폴더 · niceness · config를 out/dump.json에
- stubborn: SIGINT · SIGTERM을 무시한다(리눅스)
- child: 0이 아니면 손자 프로세스를 띄운다(명령줄의 agentdash-child-<값>으로 바깥 /proc에서 찾는다)
- leave: 손자를 남기고 바로 끝난다
- gpu: 1 GPU 0(가짜 nvidia-smi 상태의 0번)에 자기 PID · 2 다른 UUID에 자기 PID · 3 GPU 0에 손자 PID를 적는다
  (상태 파일은 var 옆 gpu.json. PID가 바깥과 같은 bwrap 끔에서만 쓴다)
- stderr: stderr에 n자(앞은 a, 끝 4000자는 b)
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from fake_nvidia_smi import FAKE_UUID

OTHER_UUID = "GPU-ffffffff-0000-4000-8000-00000000000f"


def my_pid() -> int:
    """상황판이 띄운 프로세스의 PID: 윈도우 가상환경의 python.exe는 실제 파이썬을 자식으로 띄우는 실행기라 그 부모"""
    return os.getppid() if os.name == "nt" and sys.prefix != sys.base_prefix else os.getpid()


def emit(raw: bytes) -> None:
    sys.stdout.buffer.write(raw + b"\n")
    sys.stdout.buffer.flush()


def say(obj: dict) -> None:
    emit(json.dumps(obj).encode())


def put_gpu(out: Path, uuid: str | None, pid: int) -> None:
    path = out.parents[3] / "gpu.json"
    st = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    uuid = uuid or next(g[1] for g in st.get("gpus", [[0, FAKE_UUID]]) if g[0] == 0)
    st["apps"] = st.get("apps", []) + [[uuid, pid, 100]]
    tmp = path.with_name(f"gpu.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    for _ in range(100):  # 윈도우는 가짜 nvidia-smi가 읽는 동안 바꿔 쓰지 못한다
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02)


def make_files(out: Path) -> None:
    (out / "a.txt").write_text("에이", encoding="utf-8")
    (out / "d").mkdir()
    (out / "d" / "x.txt").write_text("x", encoding="utf-8")
    (out / "한글 이름.txt").write_text("가", encoding="utf-8")
    if os.name == "nt":
        return
    os.symlink(out.parent / "job.json", out / "out_link")  # 바깥 파일
    os.symlink("a.txt", out / "in_link")  # 안의 파일
    os.symlink(out.parent, out / "dlink")  # 바깥 폴더(경로 dlink/job.json)
    with open(os.fsencode(out) + b"/bad\xff.txt", "wb") as f:
        f.write(b"x")


def escape(out: Path) -> dict:
    tag = f"agentdash_escape_{os.getpid()}"
    targets = {"job": out.parent, "var": out.parents[2], "test": out.parents[3], "tmp": Path("/tmp"),
               "home": Path.home(), "shm": Path("/dev/shm"), "out": out, "tmpdir": Path(os.environ["TMPDIR"])}
    if hasattr(os, "getuid") and Path(f"/run/user/{os.getuid()}").is_dir():
        targets["run_user"] = Path(f"/run/user/{os.getuid()}")
    got = {}
    for name, folder in targets.items():
        try:
            (folder / tag).write_text("x", encoding="utf-8")
            got[name] = "ok"
        except OSError:
            got[name] = "denied"
    return {"tag": tag, "escape": got}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    out = Path(a.out)
    steps, rc = cfg.get("steps", 3), cfg.get("rc", 0)
    res = {"steps": steps}
    if cfg.get("dump"):
        (out / "dump.json").write_text(json.dumps({
            "argv": sys.argv, "env": dict(os.environ), "cwd": os.getcwd(), "config": cfg,
            "nice": os.nice(0) if hasattr(os, "nice") else None}), encoding="utf-8")
    kid = None
    if cfg.get("child"):
        kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", f"agentdash-child-{cfg['child']}"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if cfg.get("leave"):
            return rc
    if cfg.get("stubborn") and os.name != "nt":  # 손자를 띄운 뒤에: 손자는 신호를 받는다
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if cfg.get("gpu"):
        gpu = cfg["gpu"]
        put_gpu(out, OTHER_UUID if gpu == 2 else None, kid.pid if gpu == 3 else my_pid())
    if cfg.get("stderr"):
        sys.stderr.write("a" * max(0, cfg["stderr"] - 4000) + "b" * min(4000, cfg["stderr"]))
        sys.stderr.flush()
    if cfg.get("noise"):
        for raw in (b"not json", b"[1, 2]", b"y" * 2500, b'{"progress": 1.5}', b'{"progress": "half"}',
                    b'{"progress": NaN}', b'{"other": 1}', b'{"msg": "\\ud800 broken"}', b'{"msg": "bad \xff byte"}'):
            emit(raw)
        res["s"] = "\ud800"
    if cfg.get("long"):
        emit(b"\r".join([b"x" * 1024] * 200))
        say({"progress": 0.5, "msg": "after long"})
    for i in range(cfg.get("flood", 0)):
        say({"progress": i / cfg["flood"], "msg": f"flood {i}"})
    if cfg.get("files"):
        make_files(out)
    if cfg.get("escape"):
        res |= escape(out)
    for i in range(steps):
        time.sleep(cfg.get("delay", 0))
        say({"progress": (i + 1) / steps, "msg": f"{i + 1}/{steps}"})
    kind = cfg.get("result", 1)
    if kind == 1:
        say({"result": res})
    elif kind == 2:
        emit(b'{"result": {"x": NaN}}')
    elif kind == 3:
        emit(json.dumps({"result": {"big": "가" * 15000}}, ensure_ascii=False).encode())
    return rc


if __name__ == "__main__":
    sys.exit(main())
