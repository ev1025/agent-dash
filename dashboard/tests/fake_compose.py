"""테스트용 가짜 영상 합성: tools/design/2d/video/compose.py의 겉모양만(표준 라이브러리, cv2 없이). 결과 꼴은 docs/yolo_detect.md 11.2절

fake_compose.py --config <job.json> --out <폴더>. 구간의 층 파일이 다 있으면 out/video.webm(WebM 머리 + 채움) · out/frames.zip
(images/f<번호>.jpg · labels/f<번호>.txt) · out/result.json, 진행 줄 뒤 {"result": R}. 층이 없으면 종료 2
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

WEBM = b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    job, out = json.loads(Path(a.config).read_text(encoding="utf-8")), Path(a.out)
    if not all(Path(s["layer"]).is_file() for s in job["segments"]):
        print("입력 오류: 층", file=sys.stderr)
        return 2
    n = max(1, round(job["seconds"] * job["fps"]))
    (out / "video.webm").write_bytes(WEBM)
    with zipfile.ZipFile(out / "frames.zip", "w") as z:
        for i in range(n):
            t = i / job["fps"]
            z.writestr(f"images/f{i:05d}.jpg", b"\xff\xd8\xff")
            z.writestr(f"labels/f{i:05d}.txt", "".join(f"{s['cls']} 0.5 0.5 0.1 0.2\n" for s in job["segments"]
                                                       if s["t0"] <= t < s["t1"]))
            print(json.dumps({"progress": (i + 1) / n, "msg": f"{i + 1}/{n} 프레임"}), flush=True)
    res = {"frames": n, "fps": job["fps"], "seconds": job["seconds"], "size": [1280, 720], "video": "video.webm",
           "zip": "frames.zip", "codec": {"asked": "VP80", "got": "VP80", "ext": ".webm", "playable": True, "tried": ["avc1"]},
           "conditions": {k: job[k] for k in ("weather", "time", "camera")},
           "segments": [{k: s[k] for k in ("t0", "t1", "name", "cls")} for s in job["segments"]]}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"result": res}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
