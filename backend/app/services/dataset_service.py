"""데이터셋 묶기(조각 14): 2D 생성 실행(흐름 yolo_synth)의 승인 장을 실행 단위로 골라 var/datasets/<이름>/에 ultralytics 꼴로
묶는다(images · labels의 train · val, 장 이름 해시로 9:1, data.yaml) + 묶음 기록(dataset.json: 어느 실행의 어느 장) + 통계.
다른 학습 목록 · 보관소에는 쓰지 않는다. 판정 기록 · 생성 그림은 synth.Synth의 것을 읽기만 한다(승인 장마다 제 생성 작업, 옛
기록은 gen: docs/gen2d.md 10.3절). 차례 · 규칙은 docs/datasets.md"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import threading
import uuid
import zipfile
from pathlib import Path

from app.services import job_service as jobs
from app.services import synth_service as synth
from app.services.turn_service import now_iso

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,39}")  # 데이터셋 이름: 영문 글자 · 숫자 · _ · -(앞은 - 아님, 받기 파일 이름이 된다)
STEM = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")  # 판정 기록의 장 이름(생성 도구 NAME보다 넓게, 경로 글자 없음)
RID = re.compile(r"[0-9a-f]{32}")
CLASSES = {0: "person", 1: "falldown"}  # 2클래스: 사람 · 쓰러짐(묶음 manifest cls: tools/design/3d/image/blender/batch.py CLS)
REC = {"images": 1500, "boxes": 10000, "background": 0.1}  # 울트라리틱스 권장: 클래스마다 1,500장 · 10,000상자, 배경 0 ~ 10%
RUNS_MAX = 100  # 한 번에 고르는 실행 수
VAL_EVERY = 10  # 이름 해시 끝이 0이면 val(9:1)


def split(stem: str) -> str:
    """장 이름(<실행 앞 8자>_<장 이름>) 해시로 train · val. 같은 장은 어느 묶음에서나 같은 쪽"""
    return "val" if int(hashlib.sha1(stem.encode()).hexdigest(), 16) % VAL_EVERY == 0 else "train"


def boxes(text: str) -> list | None:
    """YOLO 라벨 글 -> 상자마다 클래스. 줄 꼴(클래스 + 0 ~ 1 수 넷)이 틀리면 None"""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        try:
            cls, nums = int(parts[0]), [float(x) for x in parts[1:]]
        except ValueError:
            return None
        if cls not in CLASSES or len(nums) != 4 or not all(0 <= x <= 1 for x in nums):
            return None
        out.append(cls)
    return out


def stats(files: list, dup: int) -> dict:
    """files = [{"split", "classes": [상자마다 클래스], "sha"}]. 클래스별 장 · 상자, 배경, train/val 겹침(같은 그림 바이트)"""
    zero = lambda: {"train": 0, "val": 0}  # noqa: E731
    images, nbox, bg = zero(), zero(), zero()
    per = {c: {"images": zero(), "boxes": zero()} for c in CLASSES}
    for f in files:
        s = f["split"]
        images[s] += 1
        nbox[s] += len(f["classes"])
        bg[s] += not f["classes"]
        for c in set(f["classes"]):
            per[c]["images"][s] += 1
        for c in f["classes"]:
            per[c]["boxes"][s] += 1
    shas = {s: {f["sha"] for f in files if f["split"] == s} for s in ("train", "val")}
    total = images["train"] + images["val"]
    return {"images": images, "boxes": nbox, "background": bg,
            "background_ratio": round((bg["train"] + bg["val"]) / total, 4) if total else 0,
            "classes": [{"id": c, "name": n, **per[c]} for c, n in CLASSES.items()],
            "overlap": len(shas["train"] & shas["val"]), "dup": dup, "rec": REC}


def data_yaml(name: str) -> str:
    """path를 두지 않는다: 울트라리틱스는 이 파일이 있는 폴더를 뿌리로 본다(받은 zip을 어디에 풀어도 된다)"""
    names = "".join(f"  {c}: {n}\n" for c, n in CLASSES.items())
    return f"# agent-dash 데이터셋 {name}(2D 생성 승인 장)\ntrain: images/train\nval: images/val\nnc: {len(CLASSES)}\nnames:\n{names}"


class Datasets:
    """잠금 하나(lock): 묶기 · 지우기를 차례로(같은 이름 확인 -> 임시 폴더에 묶기 -> 이름 바꾸기)"""

    def __init__(self, var: Path, synth_tab):
        self.root, self.synth = Path(os.path.abspath(var / "datasets")), synth_tab
        self.lock = threading.Lock()
        self.root.mkdir(mode=0o700, exist_ok=True)
        for p in self.root.glob(".*"):  # 묶다 · 받다 상황판이 죽어 남은 임시 폴더 · 파일
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)

    def _source(self, run) -> tuple[list, bool] | None:
        """([(승인 장 이름, 그 장의 생성 작업 또는 None)], 그림이 다 남았는지(승인 0이면 gen)). 기록이 없으면 None"""
        doc = self.synth._verdicts(run)
        if doc is None:
            return None
        have = self.synth.jobs.jobs
        got = [(r["name"], have.get(synth.row_job(r, doc))) for r in doc["rows"]
               if isinstance(r, dict) and r.get("verdict") == "승인"]
        return got, all(j is not None for _, j in got) if got else doc.get("gen") in have

    def listing(self) -> dict:
        runs = []
        for run in sorted(self.synth._runs(), key=lambda r: r.meta["created"], reverse=True):
            got = self._source(run)
            if got is None:
                continue
            inp = run.meta["input"]
            runs.append({"id": run.meta["id"], "created": run.meta["created"], "status": run.meta["status"],
                         "posture": jobs.POSTURES.get(inp.get("posture"), inp.get("posture")), "prompt": inp.get("prompt"),
                         "approved": len(got[0]), "images": got[1]})
        sets = []
        for p in sorted(self.root.iterdir()):
            if not NAME.fullmatch(p.name) or p.is_symlink() or not p.is_dir():
                continue
            try:
                rec = json.loads((p / "dataset.json").read_bytes())
                sets.append({"name": p.name, "created": rec["created"], "runs": len(rec["runs"]), "stats": rec["stats"]})
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                sets.append({"name": p.name, "created": None, "runs": None, "stats": None})  # 기록이 깨짐: 지우기만
        return {"runs": runs, "datasets": sets, "names": {str(c): n for c, n in CLASSES.items()}, "rec": REC}

    def _picks(self, rids) -> list | tuple[int, str]:
        """고른 실행마다 (실행, [(승인 장 이름, 생성 작업)]). 하나라도 못 쓰면 (코드, 문구)"""
        if not (isinstance(rids, list) and 0 < len(rids) <= RUNS_MAX and all(isinstance(x, str) for x in rids)):
            return 400, f"실행을 1 ~ {RUNS_MAX}개 고르세요"
        picks = []
        for rid in dict.fromkeys(rids):
            run = self.synth.runs.runs.get(rid) if RID.fullmatch(rid) and self.synth.runs else None
            got = self._source(run) if run is not None and run.meta["flow"] == "yolo_synth" else None
            if got is None:
                return 404, "판정 기록이 없는 실행입니다"
            if not got[0]:
                return 400, f"승인 장이 없는 실행입니다: {rid[:8]}"
            if not got[1]:
                return 410, f"생성 그림을 지운 실행입니다(다시 만들면 됩니다): {rid[:8]}"
            if not all(isinstance(n, str) and STEM.fullmatch(n) for n, _ in got[0]):
                return 400, f"판정 기록의 장 이름이 맞지 않습니다: {rid[:8]}"
            picks.append((run, got[0]))
        return picks

    def build(self, name, rids) -> dict | tuple[int, str]:
        if not (isinstance(name, str) and NAME.fullmatch(name)):
            return 400, "이름은 영문 글자 · 숫자 · _ · - 40자까지(- 로 시작하지 않음)"
        picks = self._picks(rids)
        if isinstance(picks, tuple):
            return picks
        with self.lock:
            if (self.root / name).exists():
                return 409, "같은 이름의 데이터셋이 있습니다(지운 뒤 다시 묶거나 다른 이름으로)"
            tmp = self.root / f".{name}.{uuid.uuid4().hex}"
            try:
                got = self._fill(tmp, name, picks)
                if isinstance(got, tuple):
                    return got
                os.rename(tmp, self.root / name)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return {"name": name, "stats": got}

    def _fill(self, tmp: Path, name: str, picks: list) -> dict | tuple[int, str]:
        for kind in ("images", "labels"):
            for s in ("train", "val"):
                (tmp / kind / s).mkdir(mode=0o700, parents=True)
        files, seen, dup, runs = [], set(), 0, []
        for run, rows in picks:
            rid = run.meta["id"]
            for n, job in rows:
                img, lab = (self.synth.jobs.file(job, f"{d}/{n}.{e}") for d, e in (("img", "jpg"), ("label", "txt")))
                if isinstance(img, tuple) or isinstance(lab, tuple):
                    return 410, f"생성 그림 · 라벨이 없습니다: {rid[:8]} {n}"
                data, text = Path(img).read_bytes(), Path(lab).read_bytes()
                classes = boxes(text.decode("utf-8", "replace"))
                if classes is None:
                    return 400, f"라벨 꼴이 맞지 않습니다: {rid[:8]} {n}"
                sha = hashlib.sha1(data).hexdigest()
                if sha in seen:  # 같은 그림은 한 장만(train/val 겹침이 생기지 않게)
                    dup += 1
                    continue
                seen.add(sha)
                stem = f"{rid[:8]}_{n}"
                s = split(stem)
                (tmp / "images" / s / f"{stem}.jpg").write_bytes(data)
                (tmp / "labels" / s / f"{stem}.txt").write_bytes(text)
                files.append({"file": stem, "run": rid, "name": n, "split": s, "classes": classes, "sha": sha})
            inp = run.meta["input"]
            runs.append({"run": rid, "created": run.meta["created"], "posture": inp.get("posture"),
                         "prompt": inp.get("prompt"), "approved": [n for n, _ in rows]})
        st = stats(files, dup)
        rec = {"name": name, "created": now_iso(), "names": {str(c): n for c, n in CLASSES.items()}, "runs": runs,
               "files": [{k: f[k] for k in ("file", "run", "name", "split")} for f in files], "stats": st}
        (tmp / "dataset.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        (tmp / "data.yaml").write_text(data_yaml(name), encoding="utf-8", newline="\n")
        return st

    def _dir(self, name: str) -> Path | None:
        p = self.root / name
        return p if NAME.fullmatch(name) and p.is_dir() and not p.is_symlink() else None

    def delete(self, name: str) -> tuple[int, str] | None:
        with self.lock:
            p = self._dir(name)
            if p is None:
                return 404, "없는 데이터셋입니다"
            shutil.rmtree(p)
        return None

    def zip(self, name: str) -> str | tuple[int, str]:
        """임시 zip 파일 경로(받은 뒤 dataset_router.py가 지운다). 그림은 이미 JPEG라 압축하지 않는다(라벨 · 기록만 압축)"""
        with self.lock:
            p = self._dir(name)
            if p is None:
                return 404, "없는 데이터셋입니다"
            out = self.root / f".{name}.{uuid.uuid4().hex}.zip"
            try:
                with zipfile.ZipFile(out, "w") as z:
                    for f in sorted(p.rglob("*")):
                        if f.is_file() and not f.is_symlink():
                            how = zipfile.ZIP_STORED if f.suffix == ".jpg" else zipfile.ZIP_DEFLATED
                            z.write(f, f.relative_to(p).as_posix(), compress_type=how)
            except OSError:
                with contextlib.suppress(OSError):
                    out.unlink()
                return 500, "zip을 만들지 못했습니다"
        return str(out)
