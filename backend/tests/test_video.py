"""영상 합성(조각 13, 서버만 · 화면 없음): 등록 · config 칸 · 고를 거리(층 있는 2D 생성 장) · 칸 검사(구간 · 배경) · 원본 영상 경로 검사 · 시작 ·
결과 영상 보기(Range) · 받기. 가짜 엔진 · 가짜 생성기 · 가짜 합성(fake_compose.py)으로만 돈다. 표는 docs/yolo_detect.md 11 · 12절"""
import collections
import json
import os
import sys
import zipfile

import pytest

from app.services import job_service as jobs
from conftest import HERE, ORIGIN, app_client, edit_config, login, start_job, wait_job
from test_gen import ENGINE, PATHS, first_preview, full_cfg, gen_cfg, procs, resume, started, views, wait_run  # noqa: F401  (픽스처)
from test_synth import GRID, POSE, filled, up_png


@pytest.fixture
def vc(gen_cfg, monkeypatch):
    monkeypatch.setattr(jobs, "VIDEO", jobs.VIDEO | {"script": str(HERE / "fake_compose.py")})
    with app_client(gen_cfg) as c:
        login(c, gen_cfg)
        assert up_png(c, where="uploads").status_code == 201 and up_png(c).status_code == 201  # 영상 배경 · 2D 생성 배경(조각 34)
        yield c


def gen_job(c, prompt: str = "") -> tuple:
    """끝난 2D 생성 작업(가짜 생성기) -> (id, result items). DROP이면 3번째마다 자동 탈락, NOLAYER면 층 없는 예전 결과"""
    r = c.app.state.jobs
    batch = r.start("body_batch", POSE | GRID | filled() | {"background": "bg.png"})
    assert isinstance(batch, str), batch
    assert wait_job(c, batch)["status"] == "done"
    jid = r.start("zimage_gen", {"batch": batch, "background": "bg.png", "prompt": prompt})
    assert isinstance(jid, str), jid
    assert wait_job(c, jid)["status"] == "done"
    return jid, json.loads((r.jobs[jid].dir / "out" / "result.json").read_text(encoding="utf-8"))["items"]


def start(c, **config):
    return c.post("/api/video", json={"config": config}, headers=ORIGIN)


def seg(gen: str, name: str, t0=0, t1=1) -> dict:
    return {"t0": t0, "t1": t1, "gen": gen, "name": name}


# 등록 · config ------------------------------------------------------------------------
def test_registered_only_with_runner_and_src():
    assert "video_compose" not in jobs.tools(jobs.DEFAULTS)
    assert "video_compose" not in jobs.tools(jobs.DEFAULTS | {"zimage_python": "/z"})
    t = jobs.tools(jobs.DEFAULTS | {"zimage_python": "/z", "m3d_src": "/s"})["video_compose"]
    assert (t["runner"], t["fixed"], t["gpu"], t["own"]) == (["/z"], {"m3d_src": "/s"}, False, True)
    assert t["fields"]["background"]["raw"] is None and jobs.VIDEO["fields"]["background"]["raw"] is None
    t = jobs.tools(full_cfg() | {"raw_root": "/k"})["video_compose"]
    assert t["fields"]["background"]["raw"] == "/k"
    assert {k: t["fields"][k]["options"] for k in ("weather", "time", "camera")} == {
        k: f["options"] for k, f in jobs.CONDITIONS.items()}  # Design 칩과 같은 목록, 한 값씩
    assert all(t["fields"][k]["type"] == "choice" for k in ("weather", "time", "camera"))
    assert jobs.DEFAULTS["raw_root"] is None
    with pytest.raises(RuntimeError):
        jobs.check_config(jobs.DEFAULTS | {"raw_root": "relative/path"})
    assert {"mp4", "webm"} <= set(jobs.UPLOAD_EXTS)


def test_off_without_config(client, env):
    login(client, env)
    v = client.get("/api/video").json()
    assert (v["on"], v["raw"], v["gens"]) == (False, False, []) and set(v["missing"]) == {"zimage_python", "m3d_src"}
    assert start(client, background="x.png", segments=[]).status_code == 400
    assert client.get("/api/video/raw").status_code == 404


# 고를 거리 · 칸 검사 ---------------------------------------------------------------------
def test_listing_marks_layers(vc):
    new, items = gen_job(vc, "DROP")
    old, old_items = gen_job(vc, "NOLAYER")
    v = vc.get("/api/video").json()
    assert v["on"] is True and v["raw"] is False and v["missing"] == []
    assert [g["id"] for g in v["gens"]] == [old, new]  # 새것 먼저
    g = {x["id"]: x for x in v["gens"]}
    passed = [x for x in items if x["drop"] is None]
    assert [x["name"] for x in g[new]["items"]] == [x["name"] for x in passed] and len(passed) < len(items)  # 자동 탈락은 빠짐
    assert all(x["layer"] is True and x["cls"] == 0 for x in g[new]["items"]) and g[new]["layer"] is True
    assert g[old]["items"] and all(x["layer"] is False for x in g[old]["items"]) and g[old]["layer"] is False  # 층 없음
    assert g[new]["posture"] == jobs.POSTURES[POSE["posture"]] and g[new]["created"]
    assert set(g[new]["items"][0]) == {"name", "cls", "layer", "conditions", "head", "pitch", "dist", "job"}
    assert all(x["job"] == new for x in g[new]["items"])  # 작업 하나인 줄은 장마다 그 작업
    assert {"fps", "seconds", "weather", "time", "camera", "seed"} <= set(v["fields"]) and "background" not in v["fields"]
    assert [u["name"] for u in v["uploads"]] == ["bg.png"] and v["segments_max"] == jobs.SEGMENTS_MAX
    text = json.dumps(v)
    assert str(HERE) not in text and "layer/" not in text  # 경로 없음


@ENGINE
def test_listing_one_row_per_run(vc):
    """조각 15 실행 하나(샘플 · 생성 작업 여럿)는 한 줄: 장은 계획 차례, 장마다 그린 작업(job). 실행 밖 작업(옛 꼴)은 그대로 한 줄"""
    old, old_items = gen_job(vc)
    rid = started(vc, first_preview(vc), **views(5), time=["새벽", "아침", "점심", "해질녘", "저녁", "야간"])  # 경우 수 5 × 6 = 30
    wait_run(vc, rid, "waiting")
    assert resume(vc, rid).status_code == 202
    wait_run(vc, rid, "waiting")  # 갤러리(작업 셋 끝)
    jids = vc.get(f"/api/runs/{rid}").json()["run"]["jobs"]
    v = vc.get("/api/video").json()
    assert [g["id"] for g in v["gens"]] == [jids["sample"], old]  # 새것 먼저, 실행의 줄 id = 첫 작업(샘플)
    g = v["gens"][0]
    assert g["created"] == vc.app.state.jobs.jobs[jids["sample"]].meta["created"] and g["layer"] is True
    assert [x["name"][:5] for x in g["items"]] == [f"n{i:04d}" for i in range(1, 31)]
    assert collections.Counter(x["job"] for x in g["items"]) == {jids["sample"]: 2, jids["generate"]: 24, jids["generate_2"]: 4}
    assert [x["name"] for x in v["gens"][1]["items"]] == [x["name"] for x in old_items if x["drop"] is None]
    last = g["items"][-1]
    r = start(vc, background="bg.png", segments=[seg(last["job"], last["name"])])  # 고른 장을 그린 작업으로 보낸다
    assert r.status_code == 202, r.text


def test_field_checks(vc):
    new, items = gen_job(vc, "DROP")
    old, old_items = gen_job(vc, "NOLAYER")
    batch = next(j for j in vc.app.state.jobs.jobs.values() if j.meta["tool"] == "body_batch").meta["id"]
    ok = next(x["name"] for x in items if x["drop"] is None)
    dropped = next(x["name"] for x in items if x["drop"])
    assert vc.post("/api/uploads", params={"name": "a.csv"}, content=b"x",
                   headers={**ORIGIN, "content-type": "application/octet-stream"}).status_code == 201
    bad = [
        {"segments": []},
        {"segments": [seg(new, ok, 1, 1)]},
        {"segments": [seg(new, ok, -1, 1)]},
        {"segments": [seg(new, ok, 0, 31)]},
        {"segments": [seg(new, ok) | {"x": 1}]},
        {"segments": [seg(new, ok)] * (jobs.SEGMENTS_MAX + 1)},
        {"segments": [seg("0" * 32, ok)]},
        {"segments": [seg(batch, ok)]},  # 다른 도구 작업
        {"segments": [seg(new, "nobody")]},
        {"segments": [seg(new, dropped)]},  # 자동 탈락 장
        {"segments": "x"},
        {"background": "a.csv"},
        {"background": "none.png"},
        {"background": "raw/x.mp4"},  # 원본 영상 폴더 설정 없음
        {"background": "../bg.png"},
        {"fps": 0},
        {"seconds": 31},
        {"weather": "황사"},
        {"weather": ["비"]},  # 영상 하나에 한 값
    ]
    for over in bad:
        r = start(vc, **({"background": "bg.png", "segments": [seg(new, ok)]} | over))
        assert r.status_code == 400, (over, r.text)
    r = start(vc, background="bg.png", segments=[seg(old, old_items[0]["name"])])
    assert r.status_code == 400 and "층 없음" in r.json()["detail"]  # 예전 실행
    assert start_job(vc, "video_compose", background="bg.png").status_code == 400  # 작업 칸에서는 시작하지 않음
    assert len([j for j in vc.app.state.jobs.jobs.values() if j.meta["tool"] == "video_compose"]) == 0


def test_start_view_and_download(vc):
    new, items = gen_job(vc, "DROP")
    names = [x["name"] for x in items if x["drop"] is None]
    r = start(vc, background="bg.png", fps=10, seconds=2, weather="비", time="야간",
              segments=[seg(new, names[0], 0, 1), seg(new, names[1], 1, 2.5)])
    assert r.status_code == 202, r.text
    vid = r.json()["id"]
    meta = wait_job(vc, vid)
    assert meta["status"] == "done" and meta["gpu"] is False and meta["tool"] == "video_compose"
    job = vc.app.state.jobs.jobs[vid]
    cfg = json.loads((job.dir / "job.json").read_text(encoding="utf-8"))
    out = vc.app.state.jobs.jobs[new].dir / "out"
    assert cfg["segments"] == [{"t0": 0, "t1": 1, "name": names[0], "layer": str(out / "layer" / f"{names[0]}.png"), "cls": 0},
                               {"t0": 1, "t1": 2.5, "name": names[1], "layer": str(out / "layer" / f"{names[1]}.png"), "cls": 0}]
    assert cfg["background"] == str(vc.app.state.jobs.uploads / "bg.png") and cfg["m3d_src"] == PATHS["m3d_src"]
    assert (cfg["fps"], cfg["seconds"], cfg["weather"], cfg["time"], cfg["camera"], cfg["seed"]) == (10, 2, "비", "야간", "RGB", 1)
    d = vc.get(f"/api/jobs/{vid}").json()
    res = next(e for e in d["events"] if e["kind"] == "result")["data"]["result"]
    assert res["video"] == "video.webm" and res["codec"]["playable"] is True
    full = vc.get(f"/api/jobs/{vid}/video/video.webm")
    assert full.status_code == 200 and full.headers["content-type"] == "video/webm" and full.content.startswith(b"\x1a\x45\xdf\xa3")
    part = vc.get(f"/api/jobs/{vid}/video/video.webm", headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"\x1a\x45\xdf\xa3"  # 브라우저가 앞뒤로 옮겨 본다
    assert vc.get(f"/api/jobs/{vid}/video/result.json").status_code == 404
    assert vc.get(f"/api/jobs/{vid}/video/frames.zip").status_code == 404
    assert vc.get(f"/api/jobs/{vid}/video/..%2Fjob.json").status_code == 404
    z = vc.get(f"/api/jobs/{vid}/files/frames.zip")
    assert z.status_code == 200 and z.headers["content-type"] == "application/octet-stream"
    with zipfile.ZipFile(job.dir / "out" / "frames.zip") as f:
        labels = [f.read(f"labels/f{i:05d}.txt").decode() for i in range(20)]
    assert labels[9].count("\n") == 1 and labels[10].count("\n") == 1 and labels[0] == "0 0.5 0.5 0.1 0.2\n"


def test_uploads_take_video(vc):
    for name, body in (("clip.mp4", b"\x00\x00\x00\x18ftypmp42"), ("clip.webm", b"\x1a\x45\xdf\xa3")):
        r = vc.post("/api/uploads", params={"name": name}, content=body,
                    headers={**ORIGIN, "content-type": "application/octet-stream"})
        assert r.status_code == 201, r.text
    assert vc.post("/api/uploads", params={"name": "clip.mkv"}, content=b"x",
                   headers={**ORIGIN, "content-type": "application/octet-stream"}).status_code == 400
    assert {u["name"] for u in vc.get("/api/video").json()["uploads"]} == {"bg.png", "clip.mp4", "clip.webm"}
    assert [u["name"] for u in vc.get("/api/synth").json()["backgrounds"]] == ["bg.png"]  # 배경 저장소 것만(uploads에 올린 파일은 없음, 조각 34)
    new, items = gen_job(vc)
    r = start(vc, background="clip.mp4", segments=[seg(new, items[0]["name"])])
    assert r.status_code == 202, r.text


# 서버의 원본 영상 ------------------------------------------------------------------------
@pytest.fixture
def rawc(gen_cfg, tmp_path, monkeypatch):
    """raw_root: sub/a.mp4 · sub/b.txt · sub/deep/c.avi · .hidden/d.mp4 · top.mp4, 밖에 outside/e.mp4"""
    raw = tmp_path / "raw"
    for rel in ("sub/a.mp4", "sub/b.txt", "sub/deep/c.avi", ".hidden/d.mp4", "top.mp4"):
        (raw / rel).parent.mkdir(parents=True, exist_ok=True)
        (raw / rel).write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "e.mp4").write_bytes(b"x")
    edit_config(gen_cfg, raw_root=str(raw))
    monkeypatch.setattr(jobs, "VIDEO", jobs.VIDEO | {"script": str(HERE / "fake_compose.py")})
    with app_client(gen_cfg) as c:
        login(c, gen_cfg)
        assert up_png(c, where="uploads").status_code == 201 and up_png(c).status_code == 201  # 영상 배경 · 2D 생성 배경(조각 34)
        c.raw, c.outside = raw, tmp_path / "outside"
        yield c


def test_raw_listing_and_paths(rawc):
    assert rawc.get("/api/video").json()["raw"] is True
    top = rawc.get("/api/video/raw").json()
    assert top == {"dir": "", "dirs": ["sub"], "files": [{"name": "top.mp4", "size": 12}], "more": False}  # 점 폴더 숨김
    sub = rawc.get("/api/video/raw", params={"dir": "sub"}).json()
    assert sub["dirs"] == ["deep"] and [f["name"] for f in sub["files"]] == ["a.mp4"]  # 영상만
    assert [f["name"] for f in rawc.get("/api/video/raw", params={"dir": "sub/deep"}).json()["files"]] == ["c.avi"]
    for bad in ("..", "../outside", "sub/..", "sub/../..", ".hidden", "sub//deep", "/sub", "sub\\deep", "sub/a.mp4", "none"):
        assert rawc.get("/api/video/raw", params={"dir": bad}).status_code == 400, bad
    new, items = gen_job(rawc)
    name = items[0]["name"]
    for bad in ("raw/../outside/e.mp4", "raw/sub/../../../outside/e.mp4", "raw/.hidden/d.mp4", "raw/sub/b.txt", "raw/sub",
                "raw/", "raw/sub/none.mp4", "raw//top.mp4"):
        assert start(rawc,background=bad, segments=[seg(new, name)]).status_code == 400, bad
    r = start(rawc,background="raw/sub/deep/c.avi", segments=[seg(new, name)])
    assert r.status_code == 202, r.text
    wait_job(rawc,r.json()["id"])
    cfg = json.loads((rawc.app.state.jobs.jobs[r.json()["id"]].dir / "job.json").read_text(encoding="utf-8"))
    assert cfg["background"] == os.path.realpath(rawc.raw / "sub" / "deep" / "c.avi")


def test_raw_links(rawc):
    """raw 바로 아래 링크(다른 디스크의 데이터셋)는 따라가고, 그 아래에서 밖을 가리키는 링크는 거부"""
    try:
        os.symlink(rawc.outside, rawc.raw / "linked", target_is_directory=True)
        os.symlink(rawc.outside / "e.mp4", rawc.raw / "sub" / "escape.mp4")
    except (OSError, NotImplementedError):
        pytest.skip("이 PC에서 링크를 만들 수 없음")
    assert "linked" in rawc.get("/api/video/raw").json()["dirs"]
    assert [f["name"] for f in rawc.get("/api/video/raw", params={"dir": "linked"}).json()["files"]] == ["e.mp4"]
    assert [f["name"] for f in rawc.get("/api/video/raw", params={"dir": "sub"}).json()["files"]] == ["a.mp4"]  # 밖 링크는 숨김
    new, items = gen_job(rawc)
    assert start(rawc,background="raw/sub/escape.mp4", segments=[seg(new, items[0]["name"])]).status_code == 400
    assert start(rawc,background="raw/linked/e.mp4", segments=[seg(new, items[0]["name"])]).status_code == 202


def test_compose_tool_shape():
    """실제 도구의 결과 칸 = 가짜와 같은 이름(가짜가 내는 칸은 실제에도 있음)"""
    src = (HERE.parents[1] / "tools" / "design" / "2d" / "video" / "compose.py").read_text(encoding="utf-8")
    for k in ("frames", "fps", "seconds", "size", "video", "zip", "codec", "conditions", "segments", "applied", "boxes", "empty"):
        assert f'"{k}"' in src, k
    assert jobs.VIDEO["script"].endswith(os.path.join("video", "compose.py")) and os.path.isfile(jobs.VIDEO["script"])
    assert sys.executable  # 실행기는 config zimage_python(GPU 서버: cv2 · numpy가 있는 생성 가상환경)
