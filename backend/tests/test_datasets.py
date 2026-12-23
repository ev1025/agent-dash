"""데이터셋 묶기(서버 API만, docs/datasets.md): 2D 생성 실행(yolo_synth)의 승인 장 묶기 · 이름 해시 9:1 분할 · data.yaml · 묶음 기록 · 통계 ·
이름 검사 · 덮어쓰기 거부 · zip · 지우기. 엔진 없이 손으로 둔 실행(판정 기록) · 생성 작업(out/img · out/label)으로 돈다"""
import io
import json
import uuid
import zipfile

import pytest

from app.services import dataset_service as datasets
from app.services import flow_service as flows
from app.services import job_service as jobs
from conftest import ORIGIN, app_client, login


@pytest.fixture
def dc(env):
    with app_client(env) as c:
        login(c, env)
        yield c


def fake_job(c, rid: str, rows: list, created: str) -> str:
    """끝난 생성 작업 하나(out/img · out/label): rows = [(장 이름, 판정, 라벨 글, 그림 바이트 또는 None)]"""
    jr, jid = c.app.state.jobs, uuid.uuid4().hex
    folder = jr.root / jid
    for sub in ("img", "label"):
        (folder / "out" / sub).mkdir(parents=True)
    meta = {"id": jid, "tool": "zimage_gen", "label": "2D 생성", "status": "done", "progress": None, "msg": None,
            "gpu": True, "threads": 4, "sandbox": "off", "rc": 0, "reason": None, "pid": None, "pid_start": None,
            "pid_cmd": None, "created": created, "started": created, "ended": created}
    job = jobs.Job(folder, meta)
    job.set()
    jr.jobs[jid] = job
    for name, _, label, img in rows:
        (folder / "out" / "img" / f"{name}.jpg").write_bytes(img if img is not None else f"jpg {rid} {name}".encode())
        (folder / "out" / "label" / f"{name}.txt").write_text(label, encoding="utf-8", newline="\n")
    return jid


def gen_run(c, rows: list, posture: str = "lying_back", created: str = "2026-12-13T01:00:00.000+00:00") -> str:
    """끝난 yolo_synth 실행 하나 + 생성 작업(옛 기록 꼴: 줄에 job 없음, gen만): rows = fake_job과 같음"""
    rs, rid = c.app.state.flows, uuid.uuid4().hex
    jid = fake_job(c, rid, rows, created)
    m = flows.new_meta(rid, "yolo_synth", {"posture": posture, "prompt": "사람 하나", "background": "bg.png"})
    m |= {"status": "done", "created": created, "ended": created}
    run = flows.Run(rs.root / rid, m, rs)
    run.dir.mkdir()
    run.set()
    rs.runs[rid] = run
    doc = {"run": rid, "created": created, "gen": jid, "input": m["input"],
           "rows": [{"name": n, "verdict": v, "cls": 1} for n, v, _, _ in rows]}
    (run.dir / "verdicts.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return rid


LIE, STAND, TWO = "1 0.5 0.5 0.2 0.1\n", "0 0.4 0.5 0.1 0.3\n", "1 0.5 0.5 0.2 0.1\n0 0.2 0.3 0.1 0.2\n"


def build(c, name: str, runs: list):
    return c.post("/api/datasets", json={"name": name, "runs": runs}, headers=ORIGIN)


def test_split_is_fixed_by_name_hash():
    assert [datasets.split(f"r_{i}") for i in range(12)] == [datasets.split(f"r_{i}") for i in range(12)]
    assert datasets.split("0123abcd_v000_h0_p0_d40") == datasets.split("0123abcd_v000_h0_p0_d40")
    val = sum(datasets.split(f"{i:08x}_v{i:03d}") == "val" for i in range(2000))
    assert 150 <= val <= 250  # 해시 끝자리로 대략 1/10


def test_build_record_stats_and_layout(dc, env):
    a = gen_run(dc, [("v000", "승인", LIE, None), ("v001", "승인", TWO, None), ("v002", "거부", LIE, None),
                     ("v003", "자동 탈락", LIE, None), ("v004", "미판정", LIE, None), ("v005", "승인", "", None)])
    b = gen_run(dc, [("v000", "승인", STAND, None)], posture="stand", created="2026-12-13T02:00:00.000+00:00")
    r = build(dc, "fall_v1", [a, b, a])  # 같은 실행을 두 번 골라도 한 번
    assert r.status_code == 201, r.text
    root = env.var / "datasets" / "fall_v1"
    stems = {f"{a[:8]}_v000", f"{a[:8]}_v001", f"{a[:8]}_v005", f"{b[:8]}_v000"}  # 승인 장만(거부 · 탈락 · 미판정 뺌)
    got = {}
    for split in ("train", "val"):
        imgs = {p.stem for p in (root / "images" / split).iterdir()}
        labels = {p.stem for p in (root / "labels" / split).iterdir()}
        assert imgs == labels
        got |= dict.fromkeys(imgs, split)
    assert got == {s: datasets.split(s) for s in stems}  # 이름 해시로 나눈 자리
    assert (root / "labels" / got[f"{a[:8]}_v001"] / f"{a[:8]}_v001.txt").read_text(encoding="utf-8") == TWO
    assert (root / "images" / got[f"{b[:8]}_v000"] / f"{b[:8]}_v000.jpg").read_bytes() == f"jpg {b} v000".encode()
    yaml = (root / "data.yaml").read_text(encoding="utf-8")
    assert "train: images/train\nval: images/val\nnc: 2\nnames:\n  0: person\n  1: falldown\n" in yaml
    assert "path:" not in yaml  # 뿌리 = 이 파일이 있는 폴더(울트라리틱스 check_det_dataset)
    rec = json.loads((root / "dataset.json").read_text(encoding="utf-8"))
    assert rec["name"] == "fall_v1" and [x["run"] for x in rec["runs"]] == [a, b]
    assert rec["runs"][0]["approved"] == ["v000", "v001", "v005"] and rec["runs"][1]["posture"] == "stand"
    assert {f["file"]: (f["run"], f["name"], f["split"]) for f in rec["files"]} == {
        s: ((a if s.startswith(a[:8]) else b), s.split("_", 1)[1], got[s]) for s in stems}
    st = rec["stats"]
    assert st == r.json()["stats"]
    n_val = sum(v == "val" for v in got.values())
    assert (st["images"]["train"], st["images"]["val"]) == (4 - n_val, n_val)
    assert sum(st["boxes"].values()) == 4 and sum(st["background"].values()) == 1 and st["background_ratio"] == 0.25
    cls = {x["id"]: x for x in st["classes"]}
    assert (cls[0]["name"], sum(cls[0]["images"].values()), sum(cls[0]["boxes"].values())) == ("person", 2, 2)
    assert (cls[1]["name"], sum(cls[1]["images"].values()), sum(cls[1]["boxes"].values())) == ("falldown", 2, 2)
    assert st["overlap"] == 0 and st["dup"] == 0 and st["rec"] == {"images": 1500, "boxes": 10000, "background": 0.1}


def test_same_picture_twice_is_kept_once(dc, env):
    """두 실행에 같은 그림(바이트)이 있으면 한 장만: train/val 겹침이 생기지 않게"""
    a = gen_run(dc, [("v000", "승인", LIE, b"same")])
    b = gen_run(dc, [("v009", "승인", LIE, b"same"), ("v010", "승인", LIE, b"other")])
    r = build(dc, "dup", [a, b])
    assert r.status_code == 201, r.text
    st = r.json()["stats"]
    assert (sum(st["images"].values()), st["dup"], st["overlap"]) == (2, 1, 0)


@pytest.mark.parametrize("name", ["", "a/b", "..", "a b", "가나", "x" * 41, None, 3, ".hidden", "-"])
def test_name_check(dc, env, name):
    a = gen_run(dc, [("v000", "승인", LIE, None)])
    r = build(dc, name, [a])
    assert r.status_code == 400 and "이름" in r.json()["detail"], r.text
    assert not (env.var / "datasets").exists() or not [p for p in (env.var / "datasets").iterdir() if not p.name.startswith(".")]


def test_same_name_is_refused(dc, env):
    a = gen_run(dc, [("v000", "승인", LIE, None)])
    b = gen_run(dc, [("v001", "승인", STAND, None)])
    assert build(dc, "ds", [a]).status_code == 201
    r = build(dc, "ds", [b])
    assert r.status_code == 409, r.text
    files = sorted(p.name for p in (env.var / "datasets" / "ds").rglob("*.jpg"))
    assert files == [f"{a[:8]}_v000.jpg"]  # 덮어쓰지 않았다
    assert [p.name for p in (env.var / "datasets").iterdir()] == ["ds"]  # 임시 폴더를 남기지 않는다


def test_refusals(dc, env):
    ok = gen_run(dc, [("v000", "승인", LIE, None)])
    none = gen_run(dc, [("v000", "거부", LIE, None)])
    gone = gen_run(dc, [("v000", "승인", LIE, None)])
    dc.app.state.jobs.forget(dc.app.state.jobs.jobs[json.loads((dc.app.state.flows.runs[gone].dir / "verdicts.json")
                                                               .read_bytes())["gen"]])
    bad_label = gen_run(dc, [("v000", "승인", "1 0.5 0.5\n", None)])
    bad_cls = gen_run(dc, [("v000", "승인", "7 0.5 0.5 0.1 0.1\n", None)])
    for runs, code in (([], 400), ("x", 400), ([3], 400), (["0" * 32], 404), ([none], 400), ([gone], 410),
                       ([ok, bad_label], 400), ([bad_cls], 400), ([ok] * 300, 400)):
        r = build(dc, "ds", runs)
        assert r.status_code == code, (runs, r.text)
    assert not (env.var / "datasets" / "ds").exists()
    assert build(dc, "ds", [ok]).status_code == 201


def test_listing_zip_and_delete(dc, env):
    a = gen_run(dc, [("v000", "승인", LIE, None), ("v001", "거부", LIE, None)])
    gone = gen_run(dc, [("v000", "승인", LIE, None)], created="2026-12-13T03:00:00.000+00:00")
    dc.app.state.jobs.forget(dc.app.state.jobs.jobs[json.loads((dc.app.state.flows.runs[gone].dir / "verdicts.json")
                                                               .read_bytes())["gen"]])
    body = dc.get("/api/datasets").json()
    assert [(x["id"], x["approved"], x["images"]) for x in body["runs"]] == [(gone, 1, False), (a, 1, True)]  # 새것 먼저
    assert body["runs"][1]["posture"] == "누움 · 등대고" and body["datasets"] == []
    assert body["names"] == {"0": "person", "1": "falldown"} and body["rec"]["images"] == 1500
    assert build(dc, "ds-1", [a]).status_code == 201
    got = dc.get("/api/datasets").json()["datasets"]
    assert [(d["name"], d["runs"], d["stats"]["images"]["train"] + d["stats"]["images"]["val"]) for d in got] == [("ds-1", 1, 1)]
    z = dc.get("/api/datasets/ds-1/zip")
    assert z.status_code == 200 and 'filename="ds-1.zip"' in z.headers["content-disposition"]
    names = set(zipfile.ZipFile(io.BytesIO(z.content)).namelist())
    split = datasets.split(f"{a[:8]}_v000")
    assert names == {"data.yaml", "dataset.json", f"images/{split}/{a[:8]}_v000.jpg", f"labels/{split}/{a[:8]}_v000.txt"}
    assert not [p for p in (env.var / "datasets").iterdir() if p.name != "ds-1"]  # 받기 임시 파일을 지웠다
    assert dc.get("/api/datasets/nope/zip").status_code == 404
    assert dc.get("/api/datasets/..%2F..%2Fx/zip").status_code in (400, 404)
    assert dc.post("/api/datasets/ds-1/delete", headers=ORIGIN).status_code == 200
    assert not (env.var / "datasets" / "ds-1").exists() and dc.get("/api/datasets").json()["datasets"] == []
    assert dc.post("/api/datasets/ds-1/delete", headers=ORIGIN).status_code == 404
    assert dc.get("/api/datasets/ds-1/zip").status_code == 404


def test_rows_come_from_their_own_jobs(dc, env):
    """조각 15: 승인 장마다 제 생성 작업(줄의 job), 옛 줄(job 없음)은 gen. 목록 images = 승인 줄의 작업이 다 남았는지"""
    created = "2026-12-13T01:00:00.000+00:00"
    a = gen_run(dc, [("n0000_v000", "승인", LIE, None), ("n0001_v001", "거부", LIE, None)])
    path = dc.app.state.flows.runs[a].dir / "verdicts.json"
    doc = json.loads(path.read_bytes())
    second = fake_job(dc, a, [("n0002_v000", "승인", STAND, b"second")], created)
    doc["rows"][1]["job"] = doc["gen"]
    doc["rows"].append({"name": "n0002_v000", "verdict": "승인", "cls": 0, "job": second})
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert [(x["approved"], x["images"]) for x in dc.get("/api/datasets").json()["runs"]] == [(2, True)]
    r = build(dc, "multi", [a])
    assert r.status_code == 201, r.text
    root = env.var / "datasets" / "multi"
    stem = f"{a[:8]}_n0002_v000"
    assert (root / "images" / datasets.split(stem) / f"{stem}.jpg").read_bytes() == b"second"
    rec = json.loads((root / "dataset.json").read_text(encoding="utf-8"))
    assert rec["runs"][0]["approved"] == ["n0000_v000", "n0002_v000"]
    dc.app.state.jobs.forget(dc.app.state.jobs.jobs[second])  # 작업 하나만 지워도 그 실행은 그림 없음
    assert [x["images"] for x in dc.get("/api/datasets").json()["runs"]] == [False]
    assert build(dc, "multi2", [a]).status_code == 410
    none = gen_run(dc, [("n0000_v000", "거부", LIE, None)], created="2026-12-13T02:00:00.000+00:00")  # 승인 0: gen을 본다
    assert {x["id"]: x["images"] for x in dc.get("/api/datasets").json()["runs"]}[none] is True
