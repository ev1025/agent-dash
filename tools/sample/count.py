"""시험 도구(CPU): n번 진행 줄 · out/count.txt · 결과 줄. 표준 라이브러리만

규약: <실행기> count.py --config <작업>/job.json --out <작업>/out
config: n(1 ~ 3600) · delay(줄 사이 초, 0 ~ 10) · fail(참이면 종료 코드 1) · input(올린 파일 절대 경로 또는 null, 바이트 수를 셈)
종료 코드: 0 성공 · 1 fail · 2 config가 이상함
"""
import argparse
import json
import sys
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
        n, delay, fail, src = cfg["n"], cfg.get("delay", 0), cfg.get("fail", False), cfg.get("input")
        if not (type(n) is int and 1 <= n <= 3600 and type(delay) in (int, float) and 0 <= delay <= 10
                and type(fail) is bool and (src is None or isinstance(src, str))):
            raise ValueError
        size = Path(src).stat().st_size if src else 0
    except (OSError, ValueError, KeyError, TypeError):
        print("config가 맞지 않습니다", file=sys.stderr)
        return 2
    for i in range(n):
        time.sleep(delay)
        print(json.dumps({"progress": (i + 1) / n, "msg": f"{i + 1}/{n}"}), flush=True)
    (Path(a.out) / "count.txt").write_text(f"{n}\n", encoding="utf-8")
    if fail:
        print("fail로 끝냄", file=sys.stderr)
        return 1
    print(json.dumps({"result": {"n": n, "input_bytes": size}}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
