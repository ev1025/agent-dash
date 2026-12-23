"""테스트용 가짜 nvidia-smi

`--state <파일>`의 JSON으로 상황판의 두 조회에 답하고, 부를 때마다 `<파일>.calls`에 한 줄 더한다

state 키
- gpus: [[번호, UUID, 사용 MiB, 전체 MiB]](기본 [[0, FAKE_UUID, 5, 32768]])
- apps: [[UUID, PID, 사용 MiB]](기본 없음). 없는 PID를 적으면 다른 컨테이너의 프로세스 흉내
- mode: ok(기본) · fail(종료 코드 9) · garbage(모양 다른 줄) · hang(hang_s초, 기본 30초 잠든 뒤 답)
  · na(사용 메모리 [N/A]) · noproc_text(계산 프로세스 조회에 "No running processes found" 한 줄)
"""
import json
import sys
import time
from pathlib import Path

FAKE_UUID = "GPU-0a1b2c3d-0000-4000-8000-00000000000a"
GPU_QUERY = "--query-gpu=index,uuid,memory.used,memory.total"
APP_QUERY = "--query-compute-apps=gpu_uuid,pid,used_memory"
FORMAT = "--format=csv,noheader,nounits"


def read_state(path: Path) -> dict:
    for _ in range(50):  # 가짜 도구가 바꿔 쓰는 중이면 잠깐 뒤 다시
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


def main() -> int:
    args = sys.argv[1:]
    if len(args) != 4 or args[0] != "--state" or args[2] not in (GPU_QUERY, APP_QUERY) or args[3] != FORMAT:
        return 2  # 상황판이 부르는 모양이 바뀌면 여기서 걸린다
    path = Path(args[1])
    with open(f"{path}.calls", "a", encoding="utf-8") as f:
        f.write(args[2] + "\n")
    st = read_state(path)
    mode = st.get("mode", "ok")
    if mode == "fail":
        return 9
    if mode == "hang":
        time.sleep(st.get("hang_s", 30))
    if args[2] == GPU_QUERY:
        rows = [", ".join(map(str, g)) for g in st.get("gpus", [[0, FAKE_UUID, 5, 32768]])]
        if mode == "garbage":
            rows.append("0, GPU-?, abc")
    elif mode == "noproc_text":
        rows = ["No running processes found"]
    else:
        rows = [f"{u}, {p}, {'[N/A]' if mode == 'na' else m}" for u, p, m in st.get("apps", [])]
    sys.stdout.write("".join(r + "\n" for r in rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
