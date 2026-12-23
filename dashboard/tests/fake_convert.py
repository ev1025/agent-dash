"""가짜 변환 도구(조각 11 시험): 비지 않은 draft/NN_*.md를 모아 out/<프로젝트>.docx(작은 zip) · .pdf를 쓰고 결과 줄을 낸다

규약은 tools/docs/convert.py와 같다: <실행기> fake_convert.py --config <작업>/job.json --out <작업>/out
보관 폴더의 fake_convert.json으로 흉내를 바꾼다: {"fail": 참이면 종료 코드 1, "pages": 쪽 수, "warnings": [...]}
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    work, keep, out = Path(cfg["root"]) / cfg["project"], Path(cfg["store"]) / cfg["project"], Path(a.out)
    if not (work.is_dir() and keep.is_dir()):
        return 2
    ctl_path = keep / "fake_convert.json"
    ctl = json.loads(ctl_path.read_text(encoding="utf-8")) if ctl_path.exists() else {}
    if ctl.get("fail"):
        print("가짜 변환 실패", file=sys.stderr)
        return 1
    drafts = [p for p in sorted((work / "draft").glob("[0-9][0-9]_*.md")) if p.read_text(encoding="utf-8").strip()]
    name = f"{cfg['project']}.{'pptx' if cfg['slides'] else 'docx'}"
    with zipfile.ZipFile(out / name, "w") as z:
        z.writestr("body.txt", "\n".join(p.read_text(encoding="utf-8") for p in drafts))
    (out / f"{cfg['project']}.pdf").write_bytes(b"%PDF-1.4 fake\n")
    print(json.dumps({"result": {"pages": ctl.get("pages", 1), "files": [name, f"{cfg['project']}.pdf"],
                                 "warnings": ctl.get("warnings", []), "inputs": [p.name for p in drafts]}}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
