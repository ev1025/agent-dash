"""시험 도구(GPU): 드라이버 라이브러리(libcuda.so.1)를 ctypes로 열어 GPU 0에 계산 문맥 하나를 만들고
64MiB를 잡아 seconds초 쥔 뒤 놓는다. 결과에 장치 UUID. 표준 라이브러리만

규약: <실행기> gpu_hold.py --config <작업>/job.json --out <작업>/out
config: seconds(1 ~ 600)
종료 코드: 0 성공 · 1 라이브러리 없음 · 드라이버 호출 실패 · 2 config가 이상함
"""
import argparse
import ctypes
import json
import sys
import time
from pathlib import Path

HOLD = 64 << 20


def say(obj: dict) -> None:
    print(json.dumps(obj), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        seconds = json.loads(Path(a.config).read_text(encoding="utf-8"))["seconds"]
        if not (type(seconds) is int and 1 <= seconds <= 600):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        print("config가 맞지 않습니다", file=sys.stderr)
        return 2
    try:
        cuda = ctypes.CDLL("libcuda.so.1")
    except OSError as e:
        say({"msg": f"libcuda.so.1을 열지 못했습니다: {e}"})
        return 1

    def call(name: str, *args) -> None:
        rc = getattr(cuda, name)(*args)
        if rc != 0:
            raise RuntimeError(f"{name} 실패(CUresult {rc})")

    dev, ctx, ptr, raw = ctypes.c_int(), ctypes.c_void_p(), ctypes.c_uint64(), (ctypes.c_ubyte * 16)()
    try:
        call("cuInit", 0)
        call("cuDeviceGet", ctypes.byref(dev), 0)  # CUDA_VISIBLE_DEVICES=0 아래의 0번
        call("cuDeviceGetUuid", raw, dev)
        call("cuCtxCreate_v2", ctypes.byref(ctx), 0, dev)
        call("cuMemAlloc_v2", ctypes.byref(ptr), ctypes.c_size_t(HOLD))
        for i in range(seconds):
            time.sleep(1)
            say({"progress": (i + 1) / seconds, "msg": f"{i + 1}/{seconds}초"})
        call("cuMemFree_v2", ptr)
        call("cuCtxDestroy_v2", ctx)
    except (AttributeError, RuntimeError) as e:  # 함수가 없는 드라이버 · 호출 실패
        say({"msg": str(e)})
        return 1
    h = bytes(raw).hex()
    say({"result": {"uuid": f"GPU-{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}", "mib": HOLD >> 20}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
