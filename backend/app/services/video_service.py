"""영상 합성(조각 13, 서버만 · 화면 없음)의 상황판 쪽: 고를 거리(층이 있는 2D 생성 장 · 올린 배경 · 서버의 원본 영상 폴더 보기).
시작 · 진행 · 결과는 작업 실행기(jobs.VIDEO_TOOL), 칸 검사는 jobs.check_fields(구간 · 배경). 화면에 서버 경로를 내지 않는다.
2D 생성 고를 거리는 흐름 실행 하나에 한 줄(조각 15 실행은 샘플 · 생성 작업 여럿, 장마다 그린 작업 job)"""
import json
import os

from app.services import job_service as jobs

GENS_LIST = 30  # 고를 2D 생성 줄(최근 것, 실행 하나 또는 실행 밖 작업 하나)
RAW_LIST = 500  # 폴더 하나에서 보일 폴더 · 영상 수
SHOWN = ("fps", "seconds", "weather", "time", "camera", "seed")  # 화면에 주는 칸(배경 칸은 서버 경로가 있어 뺌)


def posture(job) -> str | None:
    """2D 생성 작업의 자세 이름표: job.json batch(3D 묶음 out/)의 manifest posture. 묶음을 지웠으면 None"""
    try:
        batch = json.loads((job.dir / "job.json").read_bytes())["batch"]
        with open(os.path.join(batch, "manifest.json"), "rb") as f:
            key = json.loads(f.read())["posture"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return jobs.POSTURES.get(key, key) if isinstance(key, str) else None


class Video:
    def __init__(self, cfg: dict, job_runner: jobs.Jobs, runs):
        self.cfg, self.jobs, self.runs = cfg, job_runner, runs  # runs: flows.Runs(작업 -> 그 작업을 건 실행)

    def _tool(self) -> dict | None:
        return jobs.tools(self.cfg).get(jobs.VIDEO_TOOL)

    def _raw(self) -> str | None:
        tool = self._tool()
        raw = tool["fields"]["background"]["raw"] if tool else None
        return raw if raw and os.path.isdir(raw) else None

    def view(self) -> dict:
        tool = self._tool()
        owner = {s["job"]: rid for rid, r in list(self.runs.runs.items()) for s in r.meta["steps"].values()
                 if isinstance(s, dict) and isinstance(s.get("job"), str)}
        done = sorted((j for j in list(self.jobs.jobs.values()) if j.meta["tool"] == "zimage_gen" and j.meta["status"] == "done"),
                      key=lambda j: j.meta["created"])
        by: dict[str, list] = {}
        for j in done:  # 실행마다 작업 차례(= 계획 차례), 실행 밖 작업은 따로 한 줄
            by.setdefault(owner.get(j.meta["id"], j.meta["id"]), []).append(j)
        gens = []
        for js in sorted(by.values(), key=lambda js: js[0].meta["created"], reverse=True)[:GENS_LIST]:
            items = [{"name": x["name"], "cls": x["cls"], "layer": x["path"] is not None, "job": j.meta["id"],
                      **{k: x.get(k) for k in ("conditions", "head", "pitch", "dist")}}
                     for j in js for x in jobs.gen_items(str(j.dir / "out"))]
            gens.append({"id": js[0].meta["id"], "created": js[0].meta["created"], "posture": posture(js[0]), "items": items,
                         "layer": any(x["layer"] for x in items)})
        media = [u for u in self.jobs.uploaded() if os.path.splitext(u["name"])[1][1:].lower() in jobs.VIDEO_MEDIA]
        return {"on": tool is not None, "missing": [k for k in ("zimage_python", "m3d_src") if self.cfg[k] is None],
                "raw": self._raw() is not None, "gens": gens, "uploads": media, "upload_max_mib": jobs.UPLOAD_MAX >> 20,
                "fields": {k: tool["fields"][k] for k in SHOWN} if tool else {}, "segments_max": jobs.SEGMENTS_MAX}

    def raw(self, rel: str) -> dict | tuple[int, str]:
        """원본 영상 폴더 하나: 점으로 시작하지 않는 폴더 · 영상(RAW_EXTS)만, 이름 순, 각 RAW_LIST개까지. 링크는 raw_path를 지나는 것만"""
        root = self._raw()
        if root is None:
            return 404, "원본 영상 폴더 설정이 없습니다(config raw_root)"
        d = jobs.raw_path(root, rel)
        if d is None:
            return 400, "폴더 경로가 맞지 않습니다"
        dirs, files, more = [], [], False
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return 404, "폴더를 읽지 못했습니다"
        for e in entries:
            sub = f"{rel}/{e.name}" if rel else e.name
            try:
                if e.name.startswith(".") or jobs.path_parts(e.name) is None:
                    continue
                is_dir = e.is_dir()
                if e.is_symlink() and jobs.raw_path(root, sub, None if is_dir else jobs.RAW_EXTS) is None:
                    continue  # 밖을 가리키는 링크(고를 수 없는 것은 보이지 않음)
                if is_dir:
                    box, item = dirs, e.name
                elif e.is_file() and os.path.splitext(e.name)[1][1:].lower() in jobs.RAW_EXTS:
                    box, item = files, {"name": e.name, "size": e.stat().st_size}
                else:
                    continue
                if len(box) < RAW_LIST:
                    box.append(item)
                else:
                    more = True
            except OSError:  # 훑는 사이 지워짐 · 끊긴 링크
                continue
        return {"dir": rel, "dirs": dirs, "files": files, "more": more}
