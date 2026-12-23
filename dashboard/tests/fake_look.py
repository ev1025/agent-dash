"""가짜 조건 보기(tools/design/2d/zimage/look.py 규약): job.json의 조건 · 시드를 결과에, look.jpg는 JPEG 머리 바이트만"""
import argparse
import json
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--config", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()
job = json.loads(Path(a.config).read_text(encoding="utf-8"))
out = Path(a.out)
(out / "look.jpg").write_bytes(b"\xff\xd8\xff\xe0look")
res = {"image": "look.jpg", "conditions": {k: job[k] for k in ("weather", "time", "camera")}, "seed": job["seed"]}
(out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
print(json.dumps({"result": res}), flush=True)
