"""서버의 backend/var를 묶어 가져와 구글 드라이브에 올린다(PC 예약 작업용, 표준 라이브러리만)

설정은 이 폴더의 backup.local.json(git 제외): {"ssh": "<SSH 별칭>", "remote": "<서버에서 var가 든 폴더>", "folder": "<드라이브 폴더 ID>",
"gws": "<gws 실행 파일>", "ssh_exe": "<ssh 실행 파일>", "keep": 7}. 기록은 backup.local.log에 한 번에 한 줄
"""
import datetime
import json
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = re.compile(r"agent_dash_var_\d{8}_\d{4}\.tar\.gz")
SKIP = ("var/token", "var/keys", "var/run")  # 접속 토큰 · API 키 · 소켓은 올리지 않는다
SKIP += tuple(f"var/jobs/*/out/*.{e}" for e in ("png", "jpg", "jpeg", "webp"))  # 작업이 만든 그림(다시 만들 수 있음). 설정(job.json) · 결과 글 · 상자는 남긴다
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 창 없이 도는 예약 작업에서 콘솔 창이 뜨지 않게


def remote_cmd(remote: str) -> str:
    """서버에서 돌 명령: var가 없으면(배치 전) 3으로 끝난다"""
    # ponytail: 도는 중의 sqlite 파일을 그대로 묶는다(쓰는 순간과 겹치면 그 파일만 깨질 수 있음). 문제가 되면 서버에서 sqlite 백업 API로 뜬 뒤 묶기
    skips = " ".join("--exclude=" + (shlex.quote(s) if "*" in s else s) for s in SKIP)
    q = shlex.quote(remote)
    return f"test -d {q}/var || exit 3; cd {q} && tar -czf - {skips} var"


def old(names, keep: int) -> list:
    """백업 이름 중 최근 keep개를 뺀 나머지(이름이 날짜순). 다른 파일은 건드리지 않는다"""
    assert keep >= 1
    return sorted(n for n in names if NAME.fullmatch(n))[:-keep]


def gws(cfg, *args, cwd=None) -> dict:
    r = subprocess.run([cfg["gws"], *args], capture_output=True, timeout=1800, creationflags=NO_WINDOW, cwd=cwd)
    if r.returncode:
        raise RuntimeError(f"gws {args[1]} {args[2]} 실패: {r.stderr.decode('utf-8', 'replace')[-300:]}")
    return json.loads(r.stdout.decode("utf-8"))


def main() -> str:
    cfg = json.loads((HERE / "backup.local.json").read_text(encoding="utf-8-sig"))
    name = datetime.datetime.now().strftime("agent_dash_var_%Y%m%d_%H%M.tar.gz")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        with open(path, "wb") as out:  # 인증 실패가 쌓이지 않게 한 번만 접속한다(다시 시도 없음)
            r = subprocess.run([cfg["ssh_exe"], "-o", "BatchMode=yes", "-o", "ConnectTimeout=30", cfg["ssh"], remote_cmd(cfg["remote"])],
                               stdout=out, stderr=subprocess.PIPE, timeout=1800, creationflags=NO_WINDOW)
        if r.returncode == 3:
            return "건너뜀: 서버에 var가 아직 없음"
        if r.returncode not in (0, 1) or path.stat().st_size < 100:  # 1 = 묶는 사이 바뀐 · 지워진 파일이 있음(GNU tar, 묶음은 온전)
            raise RuntimeError(f"가져오기 실패(rc {r.returncode}): {r.stderr.decode('utf-8', 'replace')[-300:]}")
        size = path.stat().st_size
        gws(cfg, "drive", "files", "create", "--json", json.dumps({"name": name, "parents": [cfg["folder"]]}),
            "--upload", name, "--params", json.dumps({"fields": "id"}), cwd=tmp)  # gws는 지금 폴더 안의 파일만 올린다
    q = f"'{cfg['folder']}' in parents and trashed = false"
    files = gws(cfg, "drive", "files", "list", "--params", json.dumps({"q": q, "fields": "files(id,name)", "pageSize": 1000}))["files"]
    gone = old([f["name"] for f in files], cfg.get("keep", 7))
    for f in files:  # 지우지 않고 휴지통으로(드라이브가 30일 뒤 비움)
        if f["name"] in gone:
            gws(cfg, "drive", "files", "update", "--params", json.dumps({"fileId": f["id"]}), "--json", json.dumps({"trashed": True}))
    return f"올림: {name} {size}바이트, 휴지통으로 {len(gone)}개"


if __name__ == "__main__":
    try:
        line, code = main(), 0
    except Exception as e:  # 예약 작업이라 화면이 없다: 기록에 남기고 실패 코드로 끝낸다
        line, code = f"실패: {e!r}", 1
    with open(HERE / "backup.local.log", "a", encoding="utf-8") as log:
        log.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {line}\n")
    sys.exit(code)
