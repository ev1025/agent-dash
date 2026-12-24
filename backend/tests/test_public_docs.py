"""공공문서 흐름(조각 11): 올리기 · 등급 · 표지 · 글 뽑기 · 글 검사 · 판정 · 흐름 규칙 · 엔진 길 · 변환 도구
번호는 docs/docs_flow.md 12.2절의 표. 가짜 claude(script) · 가짜 변환(fake_convert.py)으로만 돈다"""
import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import flow_service as flows
from app.services import job_service as jobs
from app.services import policy_service as policy
from app.services import public_docs_service as public_docs
from app.services import turn_service as turns
from conftest import (HERE, ORIGIN, app_client, calls, edit_config, hook_rows, login, make_session, send, set_ctl,
                      wait_for)


def has(*mods: str) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in mods)


ENGINE = pytest.mark.skipif(not has("langgraph"), reason="LangGraph 없음(내려받기 전)")
PDF = pytest.mark.skipif(not has("pypdf"), reason="pypdf 없음(uv sync 전)")
DOCS = pytest.mark.skipif(not has("docx", "pptx"), reason="python-docx · python-pptx 없음(uv sync 전)")
LINUX = pytest.mark.skipif(os.name == "nt", reason="리눅스에서만(권한 · 링크 · 메모리 상한 · bwrap, GPU 서버에서 돈다)")
REPO = HERE.parent.parent
CONVERT = REPO / "tools" / "docs" / "convert.py"
ALL_ON = {r["id"]: True for r in policy.RULES}
SRC = "예산 1234만 원. 2026년 12월 10일 착수. 국내 최초 실증 사례이다. 참여 인력은 12명이다"
TOC = "# 시험 계획서\n\n## 01 개요\n- 근거 자료: 계획.txt\n\n## 요구 항목\n- 개요\n"
GOOD = {"draft/01_개요.md": "## 개요\n\n- 예산은 1,234만 원이다\n- 착수일은 2026. 12. 10.이다\n"}
QA_OK = '판정: 통과\n{"missing": [], "sources": [], "unsupported": [], "reasons": []}'
QA_BAD = '판정: 실패\n{"missing": ["일정"], "sources": [], "unsupported": [], "reasons": ["01 개요: 일정이 없음"]}'
RWE = "Read,Write,Edit"


@pytest.fixture
def dc(env, monkeypatch, tmp_path):
    """입장한 앱: 프로젝트 자리는 임시 폴더, 넣어도 되는 등급은 공개 + 내부(B), 변환은 가짜 도구"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(jobs, "DOCS", jobs.DOCS | {"script": str(HERE / "fake_convert.py")})
    edit_config(env, docs_grades=["public", "internal"])
    with app_client(env) as c:
        login(c, env)
        yield c


def work(name: str = "p") -> Path:
    return turns.PROJECTS / "public_docs" / name


def keep(env, name: str = "p") -> Path:
    return env.var / "docs" / name


def blocks(name: str = "p") -> list:
    """text/사용자요청.txt 블록 [(머리(시각 뺌), 본문)](조각 41)"""
    path = work(name) / "text" / "사용자요청.txt"
    if not path.exists():
        return []
    out = []
    for chunk in ("\n" + path.read_text(encoding="utf-8")).split("\n## ")[1:]:
        head, _, body = chunk.partition("\n")
        out.append((re.sub(r" \(\d\d-\d\d \d\d:\d\d\)$", "", head), body.strip()))
    return out


def edit(c, rel: str, text: str, project: str = "p", sha: str | None = None):
    """화면처럼: 보기로 받은 x-sha를 붙여 저장(조각 41)"""
    if sha is None:
        sha = c.get(f"/api/docs/{project}/view/{rel}").headers.get("x-sha") or ""
    return c.post(f"/api/docs/{project}/edit/{rel}", json={"text": text, "sha": sha}, headers=ORIGIN)


def pj(env, name: str = "p") -> dict:
    return json.loads((keep(env, name) / "project.json").read_text(encoding="utf-8"))


def up(c, name: str, data: bytes, project: str = "p", kind: str = "source", grade: str = "public", confirm=None):
    q = {"name": name, "kind": kind, "grade": grade} | ({"confirm": confirm} if confirm else {})
    return c.post(f"/api/docs/{project}/inputs", params=q, content=data, headers=ORIGIN)


def zipped(parts: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def docx_bytes(body: str = "<w:p><w:r><w:t>본문 글</w:t></w:r></w:p>", **parts) -> bytes:
    return zipped({"word/document.xml": f"<w:document><w:body>{body}</w:body></w:document>"} | parts)


def make_pdf(pages: list) -> bytes:
    """작은 PDF: 쪽마다 ASCII 한 줄(빈 글이면 내용 없는 쪽)"""
    body = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    kids, n = [], 4
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
        body[n] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                   b"/Contents %d 0 R >>" % (n + 1))
        body[n + 1] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        kids.append(n)
        n += 2
    body[2] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out, offs = bytearray(b"%PDF-1.4\n"), {}
    for i in sorted(body):
        offs[i] = len(out)
        out += b"%d 0 obj\n" % i + body[i] + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % n + b"".join(b"%010d 00000 n \n" % offs[i] for i in range(1, n))
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (n, xref)
    return bytes(out)


def runs_of(c):
    return c.app.state.flows


def start(c, project: str = "p", request: str = "계획서 5쪽, 외부 제출용", **kw):
    return c.post("/api/runs", json={"flow": "public_docs", "input": {"project": project, "request": request} | kw},
                  headers=ORIGIN)


def resume(c, rid: str, action: str, feedback: str = "", **kw):
    return c.post(f"/api/runs/{rid}/resume", json={"action": action, "feedback": feedback} | kw, headers=ORIGIN)


def meta(c, rid: str) -> dict:
    return runs_of(c).runs[rid].meta


def wait_run(c, rid: str, *states, timeout: float = 90) -> dict:
    wait_for(lambda: meta(c, rid)["status"] in states, timeout, f"실행 상태 {states}(지금 {meta(c, rid)['status']})")
    return meta(c, rid)


def to_final(c, rid: str, timeout: float = 90) -> dict:
    """요약 승인 -> 초안 승인(조각 49) -> 디자인 승인 대기 또는 끝 상태까지"""
    assert meta(c, rid)["node"] == "toc_gate" and resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", "done", timeout=timeout)
    assert (m["status"], m["node"]) == ("waiting", "draft_gate"), m["reason"]
    assert resume(c, rid, "approve").status_code == 202
    return wait_run(c, rid, "waiting", "failed", "done", timeout=timeout)


def redraft(c, rid: str, note: str) -> dict:
    """문서의 디자인 승인에서 다시 요청 -> 초안부터 새 바퀴 -> 초안 승인 -> 디자인 승인 대기 또는 끝 상태까지"""
    assert meta(c, rid)["node"] == "final_gate" and resume(c, rid, "reject", note).status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert (m["status"], m["node"]) == ("waiting", "draft_gate"), m["reason"]
    assert resume(c, rid, "approve").status_code == 202
    return wait_run(c, rid, "waiting", "failed", timeout=180)


def step(files: dict | None = None, answer: str = "끝") -> dict:
    return {"files": files or {}, "answer": answer}


def go(c, env, script: list, **kw) -> str:
    """자료 1개를 올리고(없으면) 시작 -> 승인 대기 또는 끝 상태까지"""
    if not (work(kw.get("project", "p")) / "text").exists():
        assert up(c, "계획.txt", SRC.encode(), project=kw.get("project", "p")).status_code == 201
    set_ctl(env, script=script, script_from=len(calls(env)))
    r = start(c, **kw)
    assert r.status_code == 202, r.text
    wait_run(c, r.json()["id"], "waiting", "failed", "done")
    return r.json()["id"]


def hand_run(c, project: str, status: str, resumable: bool = False) -> str:
    """스레드 없이 상태만 둔 공공문서 실행"""
    rs, rid = runs_of(c), uuid.uuid4().hex
    m = flows.new_meta(rid, "public_docs", {"project": project, "request": "x", "slides": False, "max_pages": 0}) | {
        "status": status, "resumable": resumable}
    run = flows.Run(rs.root / rid, m, rs)
    run.dir.mkdir()
    run.set()
    rs.runs[rid] = run
    return rid


def argv_of(call: dict, name: str):
    return call["argv"][call["argv"].index(name) + 1] if name in call["argv"] else None


# 1 ~ 6: 올리기 · 등급 · 표지 · 글 뽑기 · 이름 · 지우기 · 보기 ------------------------------------
def test_grade_gate(dc, env):
    """1: 빈 값 · 대외비 · 그 밖 -> 400이고 아무것도 남지 않음 / 공개 · 내부 -> 201, project.json · text/<이름>.txt"""
    c = dc
    for grade in ("", "secret", "top", "PUBLIC"):
        r = up(c, "a.txt", b"hello", grade=grade)
        assert r.status_code == 400, grade
    assert "대외비 자료는 이 흐름에 넣지 않습니다" in up(c, "a.txt", b"x", grade="secret").json()["detail"]
    assert not keep(env).exists() and not work().exists() and not list((env.var / "docs").iterdir())
    r = up(c, "a.txt", "공개 자료 12".encode(), grade="public")
    assert r.status_code == 201 and r.json()["grade"] == "public" and r.json()["size"] == len("공개 자료 12".encode())
    assert up(c, "b.md", b"# internal", grade="internal").status_code == 201
    files = pj(env)["files"]
    assert [(f["name"], f["kind"], f["grade"], f["marks"]) for f in files] == [
        ("a.txt", "source", "public", []), ("b.md", "source", "internal", [])]
    assert len(files[0]["sha256"]) == 64 and files[0]["t"]
    assert (work() / "text" / "a.txt.txt").read_text(encoding="utf-8") == "공개 자료 12"
    assert (keep(env) / "input" / "a.txt").read_bytes() == "공개 자료 12".encode()
    body = c.get("/api/docs").json()
    assert body["grades"] == ["public", "internal"] and [p["name"] for p in body["projects"]] == ["p"]
    assert [f["name"] for f in body["projects"][0]["files"]] == ["a.txt", "b.md"] and body["projects"][0]["run"] is None
    assert not list((env.var / "docs").glob(".*"))  # 임시 파일이 남지 않는다


def test_grade_default_is_public_only(env, monkeypatch, tmp_path):
    """1: config에 칸이 없으면 A(공개만): 내부도 400 / 대외비 · 모르는 값을 config에 적으면 뜨지 않는다"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    with app_client(env) as c:
        login(c, env)
        assert c.get("/api/docs").json()["grades"] == ["public"]
        assert up(c, "a.txt", b"x", grade="internal").status_code == 400
        assert up(c, "a.txt", b"x", grade="public").status_code == 201
    for bad in (["public", "secret"], [], "public", ["internal", "internal"]):
        edit_config(env, docs_grades=bad)
        with pytest.raises(RuntimeError, match="docs_grades"):
            app_client(env)


MARKED = {
    "머리말 글자 묶음 셋": ("a.docx", docx_bytes(**{"word/header1.xml": (
        "<w:hdr><w:p><w:r><w:t>대</w:t></w:r><w:r><w:t> 외 </w:t></w:r><w:r><w:t>비</w:t></w:r></w:p></w:hdr>")}),
        "word/header1.xml", "대외비"),
    "워터마크": ("a.docx", docx_bytes(**{"word/header2.xml": '<w:hdr><v:shape><v:textpath string="대외비"/></v:shape></w:hdr>'}),
              "word/header2.xml", "대외비"),
    "문서 속성": ("a.docx", docx_bytes(**{"docProps/custom.xml": (
        '<Properties><property name="Sensitivity"><vt:lpwstr>Confidential</vt:lpwstr></property></Properties>')}),
        "docProps/custom.xml", "confidential"),
    "문자 참조": ("a.docx", docx_bytes("<w:p><w:r><w:t>&#45824;&#50808;&#48708; 자료</w:t></w:r></w:p>"),
              "word/document.xml", "대외비"),
    "pptx 메모 전각": ("a.pptx", zipped({"ppt/slides/slide1.xml": "<p:sld><a:p><a:t>제목</a:t></a:p></p:sld>",
                                     "ppt/notesSlides/notesSlide1.xml": "<p:notes><a:p><a:t>Ｃｏｎｆｉｄｅｎｔｉａｌ</a:t></a:p></p:notes>"}),
                   "ppt/notesSlides/notesSlide1.xml", "confidential"),
    "hwpx": ("a.hwpx", zipped({"Contents/section0.xml": "<hs:sec><hp:p><hp:t>이 문서는 영업비밀</hp:t></hp:p></hs:sec>"}),
             "Contents/section0.xml", "영업비밀"),
    "cp949 글": ("a.txt", "이 문서는 대외비 입니다".encode("cp949"), "", "대외비"),
}


@pytest.mark.parametrize("case", list(MARKED))
def test_marks_block_until_confirmed(dc, env, case):
    """2: 표지 낱말 -> 409 + 걸린 자리 · 앞뒤 글, 저장 안 됨 / confirm=1 -> 201 + 확인한 자리 기록"""
    c = dc
    name, data, part, word = MARKED[case]
    r = up(c, name, data)
    assert r.status_code == 409, r.text
    hits = r.json()["detail"]["marks"]
    assert {(h["word"], h["part"]) for h in hits} >= {(word, part)} and all(isinstance(h["around"], str) for h in hits)
    assert not keep(env).exists() and not work().exists()
    r = up(c, name, data, confirm="1")
    assert r.status_code == 201 and pj(env)["files"][0]["marks"] == hits
    assert c.get("/api/docs").json()["projects"][0]["files"][0]["marks"] == hits


def test_marks_word_boundary(dc, env):
    """2: confidentiality · 비밀번호는 안 걸리고, 낱말 경계의 Confidential · 빈칸 섞인 한글은 걸린다"""
    c = dc
    assert up(c, "a.txt", "Confidentiality agreement, 비밀번호 변경 안내".encode()).status_code == 201
    for i, text in enumerate(("strictly CONFIDENTIAL.", "(confidential)", "1급 비밀 취급", "보 안 과 제 수행")):
        r = up(c, f"m{i}.txt", text.encode())
        assert r.status_code == 409, text
    marks = public_docs.marks
    assert marks("confidentiality nonconfidential confidentially") == []
    assert [m["word"] for m in marks("대 외\n비")] == ["대외비"] and marks("대외 협력 비용") == []
    hit = marks("가" * 40 + "영업비밀" + "나" * 40, "x")[0]
    assert hit == {"word": "영업비밀", "part": "x", "around": "가" * 20 + "영업비밀" + "나" * 20}


def test_extract_failures(dc, env, monkeypatch, tmp_path):
    """3: zip 항목 수 · 푼 크기 상한, 깨진 zip, 둘 다 아닌 인코딩, 시간 넘김, 출력 형식 오류 -> 400이고 저장 안 됨"""
    c = dc
    many = zipped({f"word/x{i}.xml": "" for i in range(5001)})
    big = zipped({"word/document.xml": b"\0" * (201 << 20)})
    for name, data in (("many.docx", many), ("big.docx", big), ("broken.docx", b"PK\x03\x04 not a zip"),
                       ("bad.txt", b"\xff\xfe\xfd\x80\x81 \xff"), ("empty.docx", b"")):
        r = up(c, name, data)
        assert r.status_code == 400 and r.json()["detail"].startswith("글을 뽑지 못했습니다"), name
    monkeypatch.setattr(public_docs, "EXTRACT_S", 0.001)
    assert up(c, "slow.txt", b"hello").status_code == 400
    monkeypatch.undo()
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    for out in ("print('not json')", "print('[1]')", "print('{\"text\": 1, \"marks\": []}')",
                "print('{\"text\": \"a\", \"marks\": [{\"word\": 1}]}')", "import sys; sys.exit(3)"):
        fake = tmp_path / "fake_extract.py"
        fake.write_text(out, encoding="utf-8")
        monkeypatch.setattr(public_docs, "EXTRACT", fake)
        assert up(c, "odd.txt", b"hello").status_code == 400, out
    assert not keep(env).exists() and not work().exists() and not list((env.var / "docs").glob(".*"))


def test_extract_breaks(tmp_path):
    """칸 띄움(탭) · 문단 안 줄바꿈이 뽑은 글에 남는다(없으면 앞뒤 숫자가 한 숫자로 붙음)"""
    parts = {"docx": ("word/document.xml", '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="9"/></w:tabs></w:pPr><w:r><w:t>100</w:t><w:tab/>'
                      '<w:t>200</w:t><w:br w:type="textWrapping"/><w:t>300</w:t></w:r></w:p>', "100\t200\n300"),
             "pptx": ("ppt/slides/slide1.xml", "<a:p><a:r><a:t>100</a:t></a:r><a:br><a:rPr/></a:br><a:r><a:t>200</a:t></a:r></a:p>", "100\n200"),
             "hwpx": ("Contents/section0.xml", '<hp:p><hp:run><hp:t>100<hp:tab width="4"/>200<hp:lineBreak/>300</hp:t></hp:run></hp:p>', "100\t200\n300")}
    for ext, (name, xml, want) in parts.items():
        path = tmp_path / f"a.{ext}"
        path.write_bytes(zipped({name: xml}))
        assert public_docs.extract(path, ext)["text"] == want, ext


@PDF
def test_pdf_text(dc, env, monkeypatch, tmp_path):
    """4: 글 있는 PDF -> 글 · 표지 검사 / 글 없는 PDF -> 400 / pypdf를 못 불러오면 400"""
    c = dc
    assert up(c, "a.pdf", make_pdf(["Budget 1234", "Second page"])).status_code == 201
    text = (work() / "text" / "a.pdf.txt").read_text(encoding="utf-8")
    assert "Budget 1234" in text and "Second page" in text
    r = up(c, "m.pdf", make_pdf(["Company Confidential"]))
    assert r.status_code == 409 and r.json()["detail"]["marks"][0]["word"] == "confidential"
    assert up(c, "blank.pdf", make_pdf([""])).status_code == 400
    wrap = tmp_path / "no_pypdf.py"  # pypdf 불러오기를 막고 진짜 extract.py를 돌린다
    wrap.write_text("import runpy, sys\nsys.modules['pypdf'] = None\n"
                    f"runpy.run_path({str(public_docs.EXTRACT)!r}, run_name='__main__')\n", encoding="utf-8")
    monkeypatch.setattr(public_docs, "EXTRACT", wrap)
    assert up(c, "b.pdf", make_pdf(["Budget 1234"])).status_code == 400
    assert up(c, "b.txt", b"plain").status_code == 201  # 다른 형식은 그대로 된다


def test_names(dc, env):
    """5: 확장자 밖 · 같은 이름 409 · 같은 형식 둘째 서식 409 · 프로젝트 이름 규칙 · 종류"""
    c = dc
    for name in ("a.docm", "a.hwp", "a.exe", "a.pptm", "a", ".txt", "._ .txt", ""):
        assert up(c, name, b"x").status_code == 400, name
    for name in ("a.pdf", "a.hwpx", "a.md", "a.csv"):  # 서식은 docx · pptx만
        assert up(c, name, b"x", kind="template").status_code == 400, name
    assert up(c, "a.txt", b"x", kind="other").status_code == 400
    # 조각 68: 빈칸 · 점으로 시작하거나 끝남 · 80자 · 240바이트 넘음 · 파일 이름에 못 쓰는 글자 · 안 보이는 글자
    for project in (" a", "a ", "a.", ".a", "..", "가" * 81, "\U0001f600" * 61, "a%2Fb", "a%5Cb", "a:b", "a*", "a%3Fb", "a|b", "a%0Ab",
                    "a%E2%80%AEb"):
        assert up(c, "a.txt", b"x", project=project).status_code in (400, 404), project
    assert not (env.var / "docs").exists() or not list((env.var / "docs").iterdir())
    for project in ("과제 1 (초안) [v2]", "가" * 80, "a.b-c_d", "[시범사업]", "구독 테스트", "a$", "a&b, c + d · 'e'!"):  # 조각 68
        assert up(c, "a.txt", b"x", project=project).status_code == 201, project
        assert (work(project) / "text" / "a.txt.txt").exists()
    assert up(c, "a.txt", b"x").status_code == 201
    r = up(c, "a.txt", b"y")
    assert r.status_code == 409 and (keep(env) / "input" / "a.txt").read_bytes() == b"x"
    # 파일 이름은 거절하지 않고 고쳐 받는다(조각 68): 못 쓰는 글자는 _, 앞의 점 · _ · 빈칸은 뗌, 길면 줄임
    for sent, got in (("../a.txt", "a.txt"), ("[공고] A&B, 10%·#1.txt", "[공고] A&B, 10%·#1.txt"), ("a/b:c.txt", "a_b_c.txt"),
                      ("_메모 .TXT", "메모.txt"), ("가" * 90 + ".txt", "가" * 82 + ".txt")):
        r = up(c, sent, b"x", project="이름들")
        assert r.status_code == 201 and r.json()["name"] == got, (sent, r.text)
        assert (work("이름들") / "text" / f"{got}.txt").exists() and (keep(env, "이름들") / "input" / got).exists()
    assert up(c, "양식.docx", docx_bytes(), kind="template").status_code == 201
    assert up(c, "양식2.docx", docx_bytes(), kind="template").status_code == 409  # 같은 형식 서식은 1개
    assert up(c, "발표.pptx", zipped({"ppt/slides/slide1.xml": "<a:t>x</a:t>"}), kind="template").status_code == 201
    assert sorted(p.name for p in (keep(env) / "template").iterdir()) == ["발표.pptx", "양식.docx"]
    assert (work() / "text" / "양식.docx.txt").read_text(encoding="utf-8").strip() == "본문 글"  # 서식 글도 같은 자리
    assert up(c, "한글_이름-1.txt", b"x", project="한글_과제-1").status_code == 201
    assert jobs.upload_name("a.docx") is None and jobs.upload_name("a.docx", ("docx",)) == "a.docx"  # 13: 확장자 인자
    assert jobs.upload_name("a.txt") == "a.txt" and jobs.upload_name("a.txt", ("docx",)) is None


def test_upload_broken_record(dc, env):
    """project.json을 읽지 못하면 올리기도 거절한다(빈 목록으로 덮으면 앞서 올린 자료 목록 · 등급이 사라짐)"""
    assert up(dc, "a.txt", b"x").status_code == 201
    record = keep(env) / "project.json"
    record.write_text("{broken", encoding="utf-8")
    r = up(dc, "a.txt", b"y")
    assert r.status_code == 409 and "기록" in r.json()["detail"]
    assert record.read_text(encoding="utf-8") == "{broken" and (keep(env) / "input" / "a.txt").read_bytes() == b"x"


@PDF
def test_input_view_and_download(dc, env):
    """조각 63: 자료 목록의 원본만 받기 · PDF만 화면 보기(우리 화면의 틀에만). 목록 밖 · 링크 · 없는 파일은 404"""
    c, pdf, doc, url = dc, make_pdf(["hello"]), docx_bytes(), "/api/docs/p/inputs/"
    assert up(c, "가_나.pdf", pdf).status_code == 201 and up(c, "a.docx", doc, kind="template").status_code == 201
    r = c.get(url + "view/가_나.pdf")
    assert r.status_code == 200 and r.content == pdf and r.headers["content-type"] == "application/pdf"
    assert "content-disposition" not in r.headers and "frame-ancestors 'self'" in r.headers["content-security-policy"]
    r = c.get(url + "가_나.pdf")
    assert r.content == pdf and r.headers["content-type"] == "application/octet-stream" and "attachment" in r.headers["content-disposition"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get(url + "a.docx").content == doc and c.get(url + "view/a.docx").status_code == 404  # 서식도 받기, 화면 보기는 PDF만
    box = keep(env) / "input"
    (box / "extra.pdf").write_bytes(pdf)  # 목록에 없는 파일
    for bad in ("extra.pdf", "nope.pdf", "..%2Fproject.json", "%2e%2e"):
        assert c.get(url + bad).status_code == 404 and c.get(url + "view/" + bad).status_code == 404, bad
    assert c.get("/api/docs/nope/inputs/a.docx").status_code == 404
    (box / "가_나.pdf").unlink()
    assert c.get(url + "가_나.pdf").status_code == 404
    try:
        (box / "가_나.pdf").symlink_to(box / "extra.pdf")
    except OSError:
        return  # 윈도우: 링크를 만들 권한 없음
    assert c.get(url + "가_나.pdf").status_code == 404 and c.get(url + "view/가_나.pdf").status_code == 404


def test_delete_view_and_busy(dc, env):
    """6: 지우기 / 그 프로젝트 실행이 도는 중이면 올리기 · 지우기 409, 승인 대기면 됨 / 보기는 정한 글롭만"""
    c = dc
    assert up(c, "a.docx", docx_bytes()).status_code == 201 and up(c, "b.txt", b"keep").status_code == 201
    w = work()
    (w / "draft" / "x").mkdir(parents=True)
    for rel, text in (("toc.md", "# 제목"), ("draft/01_개요.md", "## 개요"), ("draft/x/01_a.md", "숨김"),
                      ("draft/CLAUDE.md", "숨김"), ("secret.txt", "숨김")):
        (w / rel).write_text(text, encoding="utf-8")
    (w / "check").mkdir()
    (w / "check" / "1-1.json").write_text("{}", encoding="utf-8")
    r = c.get("/api/docs/p/view/text/a.docx.txt")
    assert r.status_code == 200 and r.text.strip() == "본문 글" and r.headers["content-type"] == "text/plain; charset=utf-8"
    for rel in ("toc.md", "draft/01_개요.md", "check/1-1.json"):
        assert c.get(f"/api/docs/p/view/{rel}").status_code == 200, rel
    for rel in ("draft/x/01_a.md", "draft/CLAUDE.md", "secret.txt", "project.json", "text/nope.txt", "text",
                "text/..%2Ftoc.md", "..%2Fp%2Ftoc.md", "text%5Ca.docx.txt"):
        assert c.get(f"/api/docs/p/view/{rel}").status_code == 404, rel
    assert c.get("/api/docs/nope/view/toc.md").status_code == 404
    assert set(c.get("/api/docs").json()["projects"][0]["views"]) == {
        "toc.md", "draft/01_개요.md", "check/1-1.json", "text/a.docx.txt", "text/b.txt.txt"}
    rid = hand_run(c, "p", "running")
    assert up(c, "c.txt", b"x").status_code == 409
    assert c.post("/api/docs/p/inputs/b.txt/delete", headers=ORIGIN).status_code == 409
    assert up(c, "c.txt", b"x", project="other").status_code == 201  # 다른 프로젝트는 된다
    listed = c.get("/api/docs").json()["projects"]
    assert [(p["name"], p["run"], p["status"]) for p in listed] == [("other", None, None), ("p", rid, "running")]
    meta(c, rid)["status"] = "waiting"
    assert up(c, "c.txt", b"x").status_code == 201  # 승인 대기 중에는 자료를 더할 수 있다
    assert c.post("/api/docs/p/inputs/b.txt/delete", headers=ORIGIN).status_code == 200
    assert not (keep(env) / "input" / "b.txt").exists() and not (w / "text" / "b.txt.txt").exists()
    assert [f["name"] for f in pj(env)["files"]] == ["a.docx", "c.txt"]
    assert c.post("/api/docs/p/inputs/b.txt/delete", headers=ORIGIN).status_code == 404
    assert c.post("/api/docs/nope/inputs/a.docx/delete", headers=ORIGIN).status_code == 404
    assert up(c, "b.txt", b"again").status_code == 201  # 지운 이름은 다시 올릴 수 있다


def test_remove_project(dc, env):
    """프로젝트째 지우기 = 보관(자료 · 서식) · 작업 폴더(글 · 초안 · 장) · 그 프로젝트의 실행 카드 ·
    실행이 만든 작업 결과. 도는 중이면 409, 승인 대기 · 멈춘 실행은 끝내고 지운다(조각 71), 다른 프로젝트는 그대로"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201 and up(c, "b.txt", b"y", project="other").status_code == 201
    (work() / "toc.md").write_text("# 목차", encoding="utf-8")
    rs = runs_of(c)
    done, mine = hand_run(c, "p", "done"), hand_run(c, "p", "waiting")
    other = hand_run(c, "other", "done")
    folder = env.var / "jobs" / "j1"
    (folder / "out").mkdir(parents=True)
    job = jobs.Job(folder, {"id": "j1", "tool": "docs_convert", "label": "변환", "status": "done", "progress": None,
                            "msg": None, "gpu": False, "threads": 1, "sandbox": "off", "rc": 0, "reason": None, "pid": None,
                            "pid_start": None, "pid_cmd": None, "created": "2026-12-18T00:00:00.000+00:00", "started": None,
                            "ended": None})
    job.set()
    rs.jobs.jobs["j1"] = job
    meta(c, done)["steps"] = {"convert:1:1": {"job": "j1"}, "draft:1:1": {}}
    stuck = hand_run(c, "p", "failed", resumable=True)
    for st in ("running", "stopping"):
        meta(c, mine).update(status=st)
        r = c.post("/api/docs/p/delete", headers=ORIGIN)
        assert r.status_code == 409 and "취소" in r.json()["detail"], st
    assert done in rs.runs and (keep(env) / "project.json").is_file()
    meta(c, mine).update(status="waiting")
    assert c.post("/api/docs/p/delete", headers=ORIGIN).status_code == 200
    assert not keep(env).exists() and not work().exists()
    assert done not in rs.runs and mine not in rs.runs and stuck not in rs.runs and not (rs.root / done).exists() and not (rs.root / mine).exists()
    assert "j1" not in rs.jobs.jobs and not folder.exists()
    assert other in rs.runs and (keep(env, "other") / "project.json").is_file()
    assert [x["name"] for x in c.get("/api/docs").json()["projects"]] == ["other"]
    assert c.get(f"/api/runs/{done}").status_code == 404
    assert c.post("/api/docs/p/delete", headers=ORIGIN).status_code == 404  # 이미 지움
    assert c.post("/api/docs/..%2Fother/delete", headers=ORIGIN).status_code == 404


# 7 ~ 9: 글 검사 · 원문 모음 · 판정 -------------------------------------------------------
def project_dir(tmp_path, texts: dict, drafts: dict) -> Path:
    w = tmp_path / "w"
    for sub in ("text", "draft"):
        (w / sub).mkdir(parents=True)
    for name, text in texts.items():
        (w / "text" / name).write_text(text, encoding="utf-8")
    for name, text in drafts.items():
        (w / "draft" / name).write_text(text, encoding="utf-8")
    return w


def test_norm_dates_and_numbers():
    """7: 날짜 네 꼴 · 연월 두 꼴이 같은 글자가 되고, 천 단위 쉼표를 지운다"""
    n = public_docs.norm
    days = [n(x).split() for x in ("2026.12.10", "2026. 12. 10.", "2026-12-10", "2026년 12월 10일", "２０２６．１２．１０")]
    assert all(d == ["20261210"] for d in days), days
    assert n("2026.12").split() == n("2026년 12월").split() == ["202612"] and n("2026. 3. 5.").split() == ["20260305"]
    assert n("1,234,567원").strip() == "1234567원" and n("1,23 과 12,3456") == "1,23 과 12,3456"
    assert n("3026.12.10").split() == ["3026.12.10"]  # 연도는 19 · 20으로 시작
    assert public_docs.numbers("총 1,234명(2012년 12월) 3.5배") == {"1234", "201212", "3.5"}


def test_text_checks(tmp_path):
    """7: 숫자(쉼표 · 줄 머리 번호 · 제목 번호 · [확인 필요] 안 · 2012 속 12) · 수식어 · 금칙어 · 자리표시 · 표지"""
    w = project_dir(tmp_path, {"계획.txt": SRC + " 2012년 실적 3.5배", "_요청.txt": "5쪽 분량"}, {
        "01_개요.md": "\n".join([
            "## 01 개요",                              # 제목 번호는 빼고
            "1. 예산은 1,234만 원이다",                 # 줄 머리 번호는 빼고 쉼표는 지운다
            "2.1 착수일은 2026. 12. 10.이다",
            "- 인력은 12명, 실적 3.5배, 분량 5쪽",
            "- 목표는 77건이다 [확인 필요: 근거 99]",   # 77만 근거 없음(99는 [확인 필요] 안)
            "3) 2012년 대비 20% 늘었다",                # 2012는 있고 20은 없다(2012 속 20 아님)
            "- 국내 최초이자 세계 수준의 독보적 기술"]),
        "02_효과.md": "## 효과\n- 시너지를 극대화한다\n- {{담당자}}가 정한다\n- 본 문서는 대 외 비 자료를 인용\n",
        "03_빈.md": "  \n", "x.md": "## 무시 9999", "4_한자리.md": "8888"})
    got = public_docs.check_drafts(w, slides=False)
    assert [(x["file"], x["line"], x["item"]) for x in got["numbers"]] == [
        ("01_개요.md", 5, "77"), ("01_개요.md", 6, "20")]
    assert [(x["line"], x["item"]) for x in got["modifiers"]] == [(7, "독보적"), (7, "세계 수준")]  # 최초는 원문에 있다
    assert [(x["file"], x["line"], x["item"]) for x in got["banned"]] == [
        ("02_효과.md", 2, "시너지"), ("02_효과.md", 2, "극대화")]
    assert [(x["line"], x["item"]) for x in got["placeholders"]] == [(3, "{{담당자}}")]
    assert [(x["line"], x["item"]) for x in got["todo"]] == [(5, "[확인 필요: 근거 99]")]
    assert [(m["word"], m["part"]) for m in got["marks"]] == [("대외비", "draft/02_효과.md:4")]
    assert got["slides"] == [] and got["files"] == ["01_개요.md", "02_효과.md"]  # 빈 파일 · 이름 꼴 밖은 안 본다


def test_slide_budget(tmp_path):
    """7 · 조각 20-1: 발표 자료는 ## 한 장에 글머리 5개 · 한 줄 40자 이하(표 줄 · > 메모 줄은 빼고), 장 안 줄글 문단 금지"""
    many = "## 첫 장\n" + "".join(f"- 항목 {i}\n" for i in range(6)) + "## 둘째 장\n- " + "가" * 41 + "\n- 짧은 줄\n설명하는 줄글\n"
    ok = ("# 문서 제목\n\n## 장\n" + "".join(f"- 항목 {i}\n" for i in range(4)) + "- " + "가" * 40 + "\n### 작은 제목\n"
          "| " + " | ".join(["열 이름이 긴 칸"] * 5) + " |\n> " + "메모는 길어도 된다 " * 10 + "\n")  # 표는 5열까지(20-2)
    w = project_dir(tmp_path, {"a.txt": "0 1 2 3 4 5"}, {"01_a.md": many, "02_b.md": ok})
    got = public_docs.check_drafts(w, slides=True)
    assert [(x["file"], x["line"], x["item"]) for x in got["slides"]] == [
        ("01_a.md", 1, "글머리 6개(5개까지)"), ("01_a.md", 9, "한 줄 41자(40자까지)"),
        ("01_a.md", 11, "줄글 문단(글머리 · 표로 씀)")]
    assert public_docs.check_drafts(w, slides=False)["slides"] == []


def test_filler_words(tmp_path):
    """조각 20-1: 부연 설명 말 · 제목을 되풀이하는 첫 글머리는 막는다. 발표 자료의 > 메모 줄은 보지 않는다"""
    text = "\n".join(["## 02 추진 배경", "- 추진 배경은 아래와 같다", "- 이 장에서는 시장을 본다", "> 참고로 메모는 괜찮다",
                      "## 효과", "- 비용 절감", "- 즉, 빠르다", "- 다음과 같이 추진"])
    w = project_dir(tmp_path, {"a.txt": "02"}, {"01_a.md": text})
    got = public_docs.check_drafts(w, slides=True)
    assert [(x["line"], x["item"]) for x in got["filler"]] == [
        (2, "아래와 같다"), (2, "제목 되풀이: 추진 배경"), (3, "이 장에서는"), (7, "즉,")]
    assert [(x["line"], x["item"]) for x in public_docs.check_drafts(w, slides=False)["filler"]] == [
        (2, "아래와 같다"), (2, "제목 되풀이: 추진 배경"), (3, "이 장에서는"), (4, "참고로"), (7, "즉,")]


def test_memo_lines(tmp_path):
    """조각 77: 발표 자료의 > 줄은 모두 표시(초안 마디가 한 번 고치게 함). 문서의 > 는 인용"""
    w = project_dir(tmp_path, {"a.txt": "6"}, {"01_a.md": "## 설정 저장\n- Backup 3단계\n> 이름에 'tag'가 없으면 다시 등록\n> 점검 배경\n>= 10\n"})
    assert [(x["line"], x["item"]) for x in public_docs.check_drafts(w, slides=True)["memo"]] == [
        (3, "이름에 'tag'가 없으면 다시 등록"), (4, "점검 배경")]
    assert public_docs.check_drafts(w, slides=False)["memo"] == []


def test_corpus_is_source_text_only(tmp_path):
    """8: 원문 모음은 text/*.txt(사람 글 포함)뿐: 목차 · 초안 · 검수 답 · 검사 결과에만 있는 숫자는 근거가 아니다"""
    w = project_dir(tmp_path, {"자료.txt": "근거 111", "_요청.txt": "요청 222", "_의견.txt": "의견 333", "메모.md": "444"},
                    {"01_a.md": "- 111 222 333 444 555 666\n", "02_b.md": "- 555\n"})
    (w / "toc.md").write_text("# 제목 666", encoding="utf-8")
    (w / "check").mkdir()
    (w / "check" / "1-1.json").write_text('{"n": 555}', encoding="utf-8")
    assert "111" in public_docs.corpus(w) and "444" not in public_docs.corpus(w) and "666" not in public_docs.corpus(w)
    assert [x["item"] for x in public_docs.check_drafts(w, slides=False)["numbers"]] == ["444", "555", "666", "555"]


def test_verdict_and_quotes(tmp_path):
    """9: 판정 해석(통과 · 실패 · 첫 줄 · JSON · 칸 모양 오류) / 인용 확인 / 첫 줄 통과 + 남은 근거 없음 -> 실패"""
    w = project_dir(tmp_path, {"계획.txt": "총 사업비는 삼억 원이며 국비 70%로 구성한다", "_요청.txt": "x"}, {})
    parse, judge = public_docs.parse_verdict, public_docs.judge
    assert parse(QA_OK) == {"pass": True, "missing": [], "sources": [], "unsupported": [], "reasons": []}
    assert parse(QA_BAD)["pass"] is False and parse(QA_BAD)["missing"] == ["일정"]
    assert parse("판정: 통과\n{}") == {"pass": True, "missing": [], "sources": [], "unsupported": [], "reasons": []}
    for bad in ("", "통과", "판정: 통과", "판정: 보류\n{}", "판정: 통과\n[]", "판정: 통과\n{", "판정: 통과\n{\"missing\": \"x\"}",
                "판정: 통과\n{\"missing\": [1]}", "판정: 통과\n{\"reasons\": [" + ", ".join(['"x"'] * 11) + "]}",
                "판정: 통과\n{\"sources\": [{\"item\": \"1\"}]}", "판정: 통과\n{\"extra\": []}",
                "설명입니다\n판정: 통과\n{}", "```\n판정: 통과\n{}\n```"):
        assert parse(bad) is None, bad
        assert judge(bad, w, [])["pass"] is False and judge(bad, w, [])["reason"] == "판정 형식 오류"

    def answer(head: str, **kw) -> str:
        return f"판정: {head}\n" + json.dumps({"missing": [], "sources": [], "unsupported": [], "reasons": []} | kw,
                                             ensure_ascii=False)

    src = {"item": "300000000", "file": "계획.txt", "quote": "총 사업비는 삼억 원이며"}
    got = judge(answer("통과", sources=[src]), w, ["300000000"])
    assert got["pass"] is True and got["left"] == [] and got["confirmed"] == [src]
    spaced = src | {"quote": "총사업비는  삼억 원 이며"}  # 빈칸은 지우고 견준다
    assert judge(answer("통과", sources=[spaced]), w, ["300000000"])["pass"] is True
    (w / "toc.md").write_text(src["quote"], encoding="utf-8")  # Claude가 쓴 글에 같은 인용: 경로 조각 검사만이 막는다
    for fake in (src | {"quote": "총 사업비는 오억 원이며 국비"}, src | {"quote": "삼억 원이며"},  # 지어냄 · 10자 미만
                 src | {"file": "없는.txt"}, src | {"file": "../w/text/계획.txt"}, src | {"file": "_요청.txt", "quote": "x" * 10},
                 src | {"file": "../toc.md"}, src | {"file": "../../w/text/계획.txt"}, src | {"item": "다른 항목"}):
        got = judge(answer("통과", sources=[fake]), w, ["300000000"])
        assert got["pass"] is False and got["left"] == ["300000000"] and got["reason"] == "판정과 근거 확인이 맞지 않음", fake
    assert judge(answer("통과"), w, [])["pass"] is True
    assert judge(answer("통과", missing=["일정"]), w, [])["reason"] == "판정과 근거 확인이 맞지 않음"
    assert judge(answer("통과", unsupported=["77"]), w, [])["pass"] is False
    got = judge(answer("실패", reasons=["01: 근거 없음"], sources=[src]), w, ["300000000"])
    assert got["pass"] is False and got["reason"] == "검수 실패" and got["left"] == []


# 10 · 11: 흐름 규칙 ---------------------------------------------------------------------
@pytest.fixture
def flow_rules():
    got = policy.load_flow_rules(turns.WORKFLOWS)["public_docs"]  # {"rules", "broken"}(조각 7과 합친 모양)
    assert got["broken"] is None
    rules = got["rules"]
    assert [r["id"] for r in rules] == ["docs_only"] and rules[0]["tools"] == ["*"]
    return rules


def hit(rules, w: Path, tool: str, path=None, cwd=None, **inp):
    hook = {"tool_name": tool, "tool_input": inp | ({} if path is None else {"file_path": path}), "cwd": str(cwd or w)}
    r = policy.decide(hook, ALL_ON, [os.path.realpath(w)], rules)
    return r and r["id"]


def test_flow_rule_only(flow_rules, tmp_path):
    """10: 5절의 지남 · 막음 전부, 상대 경로 + cwd, 다른 프로젝트, 보관 폴더 원본"""
    w, other, store = tmp_path / "pd" / "p", tmp_path / "pd" / "다른", tmp_path / "var" / "docs" / "p" / "input"
    for d in (w / "text", w / "draft" / "x", w / "check", w / "qa", other / "text", store):
        d.mkdir(parents=True)
    ok = [("Read", "text/계획서.docx.txt"), ("Read", "text/_요청.txt"), ("Read", "text/사용자요청.txt"), ("Read", "toc.md"), ("Read", "draft/01_개요.md"),
          ("Read", "check/1-1.json"), ("Write", "toc.md"), ("Write", "draft/01_개요.md"), ("Edit", "draft/12_끝.md"),
          ("Edit", "toc.md"), ("Read", str(w / "text" / "a.txt")), ("Write", str(w / "draft" / "01_a.md")),
          ("Read", "draft/../toc.md"), ("Read", "./text/a.txt")]
    for tool, path in ok:
        assert hit(flow_rules, w, tool, path) is None, (tool, path)
    assert hit(flow_rules, w, "Read", "../toc.md", cwd=w / "draft") is None  # 훅 입력의 cwd 기준
    no = [("Write", "draft/x/01_a.md"), ("Write", "draft/CLAUDE.md"), ("Write", "draft/1_a.md"), ("Write", "draft/01_a.txt"),
          ("Write", "text/a.txt"), ("Edit", "text/_요청.txt"), ("Edit", "text/사용자요청.txt"), ("Write", "check/1-1.json"), ("Edit", "check/1-1.json"),
          ("Write", ".claude/settings.json"), ("Write", "CLAUDE.md"), ("Write", ".mcp.json"), ("Read", "qa/1-1.json"),
          ("Read", "text/sub/a.txt"), ("Read", "text"), ("Read", "TOC.md"), ("Read", "toc.md/x"), ("Read", "a/toc.md"),
          ("Read", "../다른/text/a.txt"), ("Read", str(other / "text" / "a.txt")), ("Read", str(store / "원본.docx")),
          ("Read", str(REPO / "docs" / "usage.md")), ("Read", ""), ("Read", "text/a\0.txt"),
          ("Read", "Z:/없는드라이브/toc.md")]  # PC: 드라이브가 다르면 상대 경로를 못 만든다(예외 없이 막혀야 한다)
    for tool, path in no:
        assert hit(flow_rules, w, tool, path) is not None, (tool, path)
    for tool, path in [*no[:13], no[-1]]:
        assert hit(flow_rules, w, tool, path) == "docs_only", (tool, path)
    assert hit(flow_rules, w, "Read", "toc.md", cwd=w / "draft") == "docs_only"  # draft/toc.md
    for tool, inp in (("Bash", {"command": "cat text/a.txt"}), ("Agent", {"prompt": "x"}), ("Task", {"prompt": "x"}),
                      ("Glob", {"pattern": "**"}), ("Grep", {"pattern": "x"}), ("mcp__x__y", {}), ("WebFetch", {"url": "u"}),
                      ("NotebookEdit", {"notebook_path": "draft/01_a.md"}), ("Read", {}), ("Read", {"file_path": 3})):
        if not policy.shape_ok({"tool_name": tool, "tool_input": inp}):
            continue  # 모양 검사가 먼저 막는다(judge)
        assert hit(flow_rules, w, tool, **inp) is not None, tool
    assert hit(flow_rules, w, "Bash", command="ls") == "docs_only" and hit(flow_rules, w, "mcp__x__y") == "docs_only"
    assert hit((), w, "Read", "qa/1-1.json") is None and hit((), w, "Bash", command="ls") is None  # 흐름 규칙이 없으면 그대로
    assert policy.decide({"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(w)}, ALL_ON,
                         [str(w)], flow_rules)["id"] == "git_push"  # 전체 규칙이 먼저
    glob = policy.glob_ok
    assert glob("draft/01_a.md", ["draft/[0-9][0-9]_*.md"]) and not glob("draft/x/01_a.md", ["draft/[0-9][0-9]_*.md"])
    assert not glob("draft", ["draft/*"]) and not glob("a/b/c.txt", ["a/*"]) and glob("a/b", ["x", "a/*"])


def test_hang_rule(tmp_path):
    """조각 87: 지시문의 '불릿 내어쓰기'가 쓰라고 한 꼴은 모두 내어쓰기가 걸린다"""
    pytest.importorskip("pptx")
    docx = pytest.importorskip("docx")
    from pptx import Presentation
    flow = turns.WORKFLOWS / "public_docs"
    assert all("**불릿 내어쓰기(꼭 지킴)**" in (flow / n).read_text(encoding="utf-8") for n in ("doc_common_rules.md", "doc_ppt_rules.md"))
    sys.path.insert(0, str(DECK.parent))
    import convert
    import deck
    import deck_kit as kit
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    kit.bullets(s, 0, 0, 3 * kit.IN, ["가 글", "나 글"], 16)
    kit.stack(s, 0, 2 * kit.IN, 3 * kit.IN, [("다 글", 16, False, "1F2A37")], bullet="\u2713")
    kit.minimal_table(s, 0, 4 * kit.IN, 5 * kit.IN, [["머리"], ["\u2022 라 글\n\u2022 마 글"]])
    deck.no_word_break(prs)
    hung = [p.text.replace("\u00a0", " ") for tf, _ in deck.frames(s.shapes) for p in tf.paragraphs
            if int(p._p.pPr.get("marL") or 0) == -int(p._p.pPr.get("indent") or 0) > 0]
    assert hung == ["가 글", "나 글", "다 글", "라 글", "마 글"]
    out = tmp_path / "a.docx"
    convert.make_docx(["- 가\n  - 나\n1. 다\n"], {"{{제목}}": "", "{{부제}}": ""}, None, out)
    ps = docx.Document(str(out)).paragraphs
    assert [p.style.name for p in ps] == ["List Bullet", "List Bullet 2", "List Number"] and ps[2].paragraph_format.first_line_indent < 0


@DOCS
def test_doc_look(tmp_path):
    """조각 89: 지시문의 예시 초안이 절 띠 · 개요 표 · 카드 · 상자 · 칸 안 글머리로 나오고, 여느 표는 표로 남는다"""
    import docx
    from docx.oxml.ns import qn
    sys.path.insert(0, str(CONVERT.parent))
    import convert as conv
    import doc_look
    rules = (turns.WORKFLOWS / "public_docs" / "doc_word_rules.md").read_text(encoding="utf-8")
    text = rules.split("````markdown\n")[1].split("\n````")[0]
    tables = [b[1] for b in conv.blocks(text) if b[0] == "table"]
    assert [doc_look.kind(t) for t in tables] == ["kv", "cards", "grid", "grid"]
    plain = [["**구분**", "**값**"], ["예산", "3"], ["기간", "4"]]  # 머리만 굵은 표 · 아랫줄까지 굵으면 차례 카드
    assert doc_look.kind(plain) == "grid" and doc_look.kind([["**1년**", "**2년**"], ["**5억**", "**6억**"], ["가", "나"]]) == "cards"
    work = tmp_path / "w"
    (work / "draft").mkdir(parents=True)
    (work / "text").mkdir()
    (work / "text" / "a.txt").write_text(text, encoding="utf-8")
    (work / "draft" / "01_a.md").write_text(text, encoding="utf-8")
    got = public_docs.check_drafts(work, slides=False)
    assert not any(got[k] for k in ("banned", "placeholders", "filler", "numbers", "modifiers", "marks")), got
    code, res, out = convert(tmp_path, {"01_a.md": text + "\n\n`도구 가` `도구 나`\n"}, toc="# 창고 이전 회의록\n부제: 물류팀\n")
    assert code == 0 and doc_warnings(res) == [], res
    doc = docx.Document(out / "p.docx")
    assert [p.text for p in doc.paragraphs][:3] == ["창고 이전 회의록", "물류팀", "1. 회의 개요"]
    ruled = lambda d: [p.text for p in d.paragraphs if p._p.xpath("./w:pPr/w:pBdr")]
    assert ruled(doc) == ["물류팀"]
    _, _, bare = convert(tmp_path / "bare", {"01_a.md": "## 1. 개요\n\n글\n"}, toc="# 창고 이전 회의록\n")
    assert ruled(docx.Document(bare / "p.docx")) == ["창고 이전 회의록"]  # 부제가 없으면 제목 아래 선(조각 90)
    kv, cards, note, roles, warn, todo = doc.tables
    assert kv.cell(2, 1)._tc is kv.cell(2, 3)._tc and "출고를 멈추지 않음" in kv.cell(2, 1).text  # 빈 칸까지 넓힘
    assert len(cards.columns) == 5 and cards.cell(0, 0).paragraphs[0].text.replace("\u00a0", " ") == " 1안 · 최우선 \t 견적 대기 "
    fills = [t.cell(0, 0)._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")) for t in (note, warn)]
    assert fills == [doc_look.TINT, doc_look.AMBER_BG]
    hung = [p for p in roles.cell(1, 2).paragraphs if p.paragraph_format.first_line_indent]
    assert len(hung) == 2 and all(p.text.startswith("•\t") and p.paragraph_format.left_indent == -p.paragraph_format.first_line_indent for p in hung)
    alltext = "\n".join(p.text for t in doc.tables for r in t.rows for c in r.cells for p in c.paragraphs) + "\n".join(p.text for p in doc.paragraphs)
    assert not re.search(r"<br|\*\*|`", alltext)
    kids = [e.tag.split("}")[1] for e in doc.element.body]
    assert all(a != "tbl" or b != "tbl" for a, b in zip(kids, kids[1:]))  # 맞붙은 표는 Word가 하나로 합친다
    assert doc.sections[0].footer.paragraphs[0].text.startswith("창고 이전 회의록\t")
    # 카드로 가르지 않는 표: 상태 목록 · 합계 줄 · 항목 이름 열. 카드가 되어도 글은 빠지지 않는다
    for rows in ([["**파일**", "**상태**"], ["`가`", "`완료`"], ["`나`", "`예정`"]], [["**연도**", "**값**"], ["**합계**", "**10억**"], ["장비", "4억"], ["사람", "6억"]],
                 [["**구분**", "**2025**"], ["**합계**", "**10억**"], ["장비", "4억"]]):
        assert doc_look.kind(rows) == "grid", rows
    assert doc_look.lines("**가<br>나** `<br>`<br/>다") == ["**가**", "**나** `<br>`", "다"]
    md = ("| **1안<br>최우선** | **2안** |\n|---|---|\n| `대기` | `보류` |\n| **가<br>나** | 다 |\n\n> **냉장 물품**은 오늘 옮김\n> **둘째**도\n\n"
          "| 항목 | 증감 |\n|---|---|\n| 예산 | - 5 |\n")
    _, _, out = convert(tmp_path / "c", {"01_a.md": md})
    doc = docx.Document(out / "p.docx")
    got = [[c.text.replace("\u00a0", " ") for r in t.rows for c in r.cells] for t in doc.tables]
    assert got == [[" 1안 최우선 \t 대기 \n가\n나", "", " 2안 \t 보류 \n다"], ["냉장 물품은 오늘 옮김\n둘째도"], ["항목", "증감", "예산", "- 5"]]
    # 서식: 폭은 본문이 들어가는 구역에서, 쪽 설정이 없는 서식도 만든다
    t = docx.Document()
    t.add_paragraph("표지")
    t.sections[0].page_width, t.sections[0].page_height = t.sections[0].page_height, t.sections[0].page_width
    t.add_section()
    t.sections[1].page_width, t.sections[1].page_height = t.sections[1].page_height, t.sections[1].page_width
    at = t.add_paragraph("{{본문}}")
    side = t.sections[1].left_margin + t.sections[1].right_margin
    assert doc_look.Look(t, at).width == doc_look.Look(t).width == t.sections[1].page_width - side < doc_look.Look(t, t.paragraphs[0]).width
    t = docx.Document()
    t.element.body.remove(t.element.body.sectPr)
    assert doc_look.Look(t).width > 0
    # 절마다 #으로 써도 문서 제목은 들어간다
    _, _, out = convert(tmp_path / "b", {"01_a.md": "# 하나\n", "02_b.md": "# 둘\n"}, toc="# 창고 이전 회의록\n")
    assert [p.text for p in docx.Document(out / "p.docx").paragraphs] == ["창고 이전 회의록", "하나", "둘"]


def write_hooks(tmp_path, monkeypatch, text: str) -> None:
    """시험용 workflows/: public_docs/hooks.json만 바꿔 끼운다(graph.py 등은 등록표의 절대 경로로 그대로)"""
    d = tmp_path / "workflows" / "public_docs"
    d.mkdir(parents=True)
    (d / "hooks.json").write_text(text, encoding="utf-8")
    for name in ("doc_common_rules.md", "doc_qa.md"):
        shutil.copy(turns.WORKFLOWS / "public_docs" / name, d / name)
    monkeypatch.setattr(turns, "WORKFLOWS", tmp_path / "workflows")


def test_flow_rule_file_shape(tmp_path):
    """11: 모르는 칸 · check 종류 · 겹치는 id · 밖을 가리키는 글롭 -> 그 흐름만 고장(오류 글), 다른 흐름은 그대로"""
    base = {"id": "x_only", "name": "이름", "tools": ["*"], "check": "only", "allow": {"Read": ["a/*.txt"]}, "why": "이유"}
    cases = {"ok": [base], "words": [{"id": "w1", "name": "n", "tools": ["Bash"], "words": ["rm", ["git", "push"]], "why": "y"}],
             "not_list": {"a": 1}, "extra": [base | {"zz": 1}], "kind": [base | {"check": "nope"}],
             "dup": [base | {"id": "git_push"}], "twice": [base, base], "both": [base | {"words": ["x"]}],
             "neither": [{k: v for k, v in base.items() if k not in ("check", "allow")}],
             "up": [base | {"allow": {"Read": ["../x"]}}], "abs": [base | {"allow": {"Read": ["/etc/passwd"]}}],
             "empty": [base | {"allow": {"Read": [""]}}], "no_allow": [{k: v for k, v in base.items() if k != "allow"}],
             "tools": [base | {"tools": "Read"}], "json": "{"}
    for name, doc in cases.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "hooks.json").write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    (tmp_path / "none").mkdir()
    got = policy.load_flow_rules(tmp_path)
    assert set(got) == set(cases) and got["ok"]["broken"] is None and got["words"]["broken"] is None
    assert len(got["ok"]["rules"]) == 1 and got["words"]["rules"][0]["words"] == {"rm", ("git", "push")}
    assert all(isinstance(got[k]["broken"], str) and got[k]["broken"] and got[k]["rules"] == []
               for k in cases if k not in ("ok", "words")), got
    q = {"tool_name": "Bash", "tool_input": {"command": "git push origin"}, "cwd": "."}
    assert policy.decide(q, dict.fromkeys(ALL_ON, False), [], got["words"]["rules"])["id"] == "w1"  # 켜고 끄기와 무관


def turn_ctx(c, flow, w=None):
    return SimpleNamespace(session="s" * 32, token=uuid.uuid4().hex[:16], asked=set(), denied={}, fail=lambda r: None,
                           flow=flow, work=[os.path.realpath(w)] if w else None)


def ask(c, ctx, tool: str, **inp) -> dict:
    pol = c.app.state.policy
    pol.turns[ctx.token] = ctx
    q = {"turn": ctx.token, "hook": {"tool_name": tool, "tool_input": inp, "tool_use_id": uuid.uuid4().hex,
                                     "cwd": ctx.work[0] if ctx.work else "."}}
    try:
        return pol.judge(json.dumps(q).encode(), __import__("time").monotonic())
    finally:
        del pol.turns[ctx.token]


def test_flow_rule_attach(dc, env):
    """11: 흐름 맥락의 차례에만 붙고 등록 폴더는 그 작업 폴더 / 규칙 API로 끄기 404 / 규칙 화면에 읽기 전용"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201
    w = work()
    docs, plain = turn_ctx(c, "public_docs", w), turn_ctx(c, None)
    assert ask(c, docs, "Read", file_path="text/a.txt.txt") == {"allow": True}
    r = ask(c, docs, "Bash", command="ls")
    assert r["allow"] is False and "공공문서: 정한 도구 · 파일만" in r["reason"]
    assert ask(c, docs, "Read", file_path=str(keep(env) / "input" / "a.txt"))["allow"] is False
    assert ask(c, docs, "Write", file_path=str(env.work / "x.md"))["allow"] is False  # 등록 폴더는 그 작업 폴더 하나
    assert ask(c, plain, "Bash", command="ls") == {"allow": True}  # 일반 세션에는 안 붙는다
    assert ask(c, plain, "Write", file_path=str(env.work / "x.md")) == {"allow": True}
    assert ask(c, turn_ctx(c, "yolo_synth", env.work), "Bash", command="ls") == {"allow": True}  # 다른 흐름(조각 7 protect만, ls는 지남)
    rows = hook_rows(env)
    assert [(r["tool"], r["decision"], r["rule"]) for r in rows][:4] == [
        ("Read", "allow", None), ("Bash", "deny", "docs_only"), ("Read", "deny", "docs_only"), ("Write", "deny", "write_outside")]
    assert c.post("/api/rules/docs_only", json={"on": False}, headers=ORIGIN).status_code == 404
    body = c.get("/api/rules").json()
    assert "docs_only" not in [r["id"] for r in body["rules"]]
    flow = [f for f in body["flows"] if f["flow"] == "public_docs"]  # 흐름마다 한 줄(조각 7과 합친 모양, yolo_synth도 있음)
    assert flow == [{"flow": "public_docs", "broken": None, "rules": [
        {"id": "docs_only", "name": "공공문서: 정한 도구 · 파일만", "tools": ["*"], "why": flow[0]["rules"][0]["why"]}]}]
    assert ask(c, docs, "Bash", command="ls")["allow"] is False  # 끄려 해도 그대로


def test_flow_rule_broken_file(env, monkeypatch, tmp_path):
    """11: 깨진 hooks.json -> 상황판은 뜨고 그 흐름 차례의 도구 호출은 모두 막힘(이유) · 실행 시작 503, 다른 흐름은 그대로"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    write_hooks(tmp_path, monkeypatch, '[{"id": "docs_only", "name": "n", "tools": ["*"], "check": "nope", "why": "y"}]')
    with app_client(env) as c:
        login(c, env)
        assert up(c, "a.txt", b"x").status_code == 201
        r = ask(c, turn_ctx(c, "public_docs", work()), "Read", file_path="text/a.txt.txt")
        assert r["allow"] is False and r["reason"].startswith("흐름 규칙 파일 고장: ")
        assert ask(c, turn_ctx(c, None), "Bash", command="ls") == {"allow": True}
        assert hook_rows(env)[0]["rule"] == "flow_broken"
        r = start(c)
        assert r.status_code == 503 and r.json()["detail"].startswith("흐름 규칙 파일 고장: ") and runs_of(c).runs == {}
        flow = c.get("/api/rules").json()["flows"]
        assert [(x["flow"], x["rules"], bool(x["broken"])) for x in flow] == [("public_docs", [], True)]
        if has("langgraph"):
            r = c.post("/api/runs", json={"flow": "sample", "input": {"n": 1, "delay": 0}}, headers=ORIGIN)
            assert r.status_code == 202
            wait_for(lambda: meta(c, r.json()["id"])["status"] == "waiting", 60, "다른 흐름")


# 12 ~ 14: turns · jobs · flows ------------------------------------------------------------
def bare_run(c, project: str = "p") -> "flows.Run":
    rid = hand_run(c, project, "running")
    return runs_of(c).runs[rid]


def test_flow_session_dir_rules_and_init(dc, env):
    """12: 흐름 세션만 projects/<흐름>/ 아래 작업 폴더 · 일반 세션은 400 / rules 이름 · 파일 / 지침 인자 1개 / 시작 이벤트 도구 · MCP"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201
    store, runner, run = c.app.state.store, c.app.state.runner, bare_run(c)
    set_ctl(env, mode="echo")
    assert run.claude("a:1", "[공공문서 흐름] 하나", model="opus", tools=RWE, work_dir=str(work()), rules="doc_common_rules.md") == "[공공문서 흐름] 하나"
    call = calls(env)[-1]
    assert os.path.realpath(call["cwd"]) == os.path.realpath(work()) and argv_of(call, "--tools") == RWE
    assert call["argv"].count("--append-system-prompt-file") == 1
    assert Path(argv_of(call, "--append-system-prompt-file")) == turns.WORKFLOWS / "public_docs" / "doc_common_rules.md"
    assert argv_of(call, "--model") == "opus" and argv_of(call, "--permission-mode") == "auto"
    assert not [k for k in call["env"] if k.startswith("ANTHROPIC")]
    s = store.sessions[run.meta["session"]]
    assert (s.meta["flow"], s.meta["rules"], s.meta["work_dir"]) == (run.meta["id"], "doc_common_rules.md", str(work()))
    assert send(c, s.meta["id"]).status_code == 409  # 14: 프로젝트 세션에 채팅 409
    # 일반 세션(흐름 아님)은 프로젝트 폴더를 받지 않는다
    plain = store.sessions[make_session(c)]
    assert runner.update(plain, {"work_dir": str(work())}) is None
    assert runner.start(plain, "x") == (400, "등록하지 않은 작업 폴더입니다")
    assert runner.update(plain, {"work_dir": str(env.work), "rules": "doc_common_rules.md"}) is None
    assert runner.start(plain, "x")[0] == 400  # 흐름 세션이 아니면 흐름 지침 파일도 없다
    # 흐름 세션이어도 다른 흐름 자리 · 프로젝트 아래 폴더 · 없는 폴더는 400
    (work() / "draft").mkdir(exist_ok=True)
    (turns.PROJECTS / "yolo_synth" / "p").mkdir(parents=True)
    for bad in (str(work() / "draft"), str(turns.PROJECTS / "public_docs"), str(turns.PROJECTS / "yolo_synth" / "p"),
                str(turns.PROJECTS / "public_docs" / "없음"), str(turns.PROJECTS)):
        assert runner.update(s, {"work_dir": bad}) is None
        assert runner.start(s, "x") == (400, "등록하지 않은 작업 폴더입니다"), bad
    assert runner.update(s, {"work_dir": str(work())}) is None
    for bad in ("nope.md", "../yolo_synth/graph.py", "hooks.json", "graph.py", "RULES.md", "", 3):
        with pytest.raises(flows.StepFailed) as e:
            run.claude(f"b:{bad}", "[공공문서 흐름] 둘", model="opus", tools=RWE, work_dir=str(work()), rules=bad)
        assert e.value.reason == "저장된 지침 파일이 흐름 폴더에 없습니다", bad
    n = len(calls(env))
    # 시작 이벤트: 준 도구 밖 이름 · MCP 서버가 보이면 차례를 끈다
    for i, (ctl, word) in enumerate(((dict(init_tools=["Read", "Bash"]), "Bash"), (dict(init_mcp=[{"name": "srv", "status": "connected"}]), "srv"),
                                     (dict(init_tools="Read"), "tools"), (dict(init_mcp=None), "mcp_servers"))):
        set_ctl(env, mode="echo", **ctl)
        with pytest.raises(flows.StepFailed) as e:
            run.claude(f"c:{i}", "[공공문서 흐름] 셋", model="opus", tools="Read", work_dir=str(work()), fresh=True, rules="doc_qa.md")
        assert e.value.resumable
        errors = [ev["data"]["text"] for ev in store.sessions[run.meta["steps"][f"c:{i}"]["session"]].events if ev["kind"] == "error"]
        assert errors and errors[0].startswith("도구 구성이 다릅니다: ") and word in errors[0], errors
    assert len(calls(env)) == n + 4
    set_ctl(env, mode="echo", init_tools=["Read"])
    assert run.claude("d:1", "[공공문서 흐름] 넷", model="opus", tools="Read,Write", work_dir=str(work()), fresh=True, rules="doc_qa.md")
    qa = calls(env)[-1]
    assert Path(argv_of(qa, "--append-system-prompt-file")).name == "doc_qa.md" and argv_of(qa, "--session-id") and "--resume" not in qa["argv"]
    assert run.meta["steps"]["d:1"]["session"] != run.meta["session"]  # fresh: 호출마다 새 세션(실행의 세션은 그대로)
    # tools가 없는 일반 세션은 시작 이벤트의 도구 · MCP를 보지 않는다(지금과 같음)
    set_ctl(env, mode="echo", init_tools=["Bash"], init_mcp=[{"name": "srv"}])
    assert runner.update(plain, {"rules": None}) is None and runner.start(plain, "일반") is None
    wait_for(lambda: plain.meta["status"] == "idle", 20, "턴 끝")
    assert [ev["data"]["state"] for ev in plain.events if ev["kind"] == "turn"][-1] == "done"
    assert Path(argv_of(calls(env)[-1], "--append-system-prompt-file")) == turns.RULES


def test_flow_turn_through_hook(dc, env):
    """28(PC는 TCP 훅 소켓): 흐름 차례의 도구 호출이 훅을 거쳐 보관 폴더 원본 Read는 막히고 뽑은 글 Read는 지난다"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201
    run = bare_run(c)
    origin = str(keep(env) / "input" / "a.txt")
    set_ctl(env, calls=[{"name": "Read", "input": {"file_path": origin}},
                        {"name": "Read", "input": {"file_path": "text/a.txt.txt"}},
                        {"name": "Write", "input": {"file_path": "text/a.txt.txt", "content": "x"}},
                        {"name": "Bash", "input": {"command": "cat " + origin}}])
    run.claude("h:1", "[공공문서 흐름] 훅", model="opus", tools=RWE, work_dir=str(work()), rules="doc_common_rules.md")
    assert [(r["tool"], r["decision"], r["rule"]) for r in hook_rows(env)] == [
        ("Read", "deny", "docs_only"), ("Read", "allow", None), ("Write", "deny", "docs_only"), ("Bash", "deny", "docs_only")]


def test_text_field_and_convert_tool(dc, env):
    """13: text 칸(줄바꿈 지남 · 제어 글자 · 넘침 · 글 아님 400) / docs_convert의 fixed가 job.json에 · 요청으로는 못 넣음"""
    c = dc
    tool = {"fields": {"t": {"type": "text", "label": "글", "max": 10}}}
    chk = lambda v: jobs.check_fields(tool, {"t": v}, Path("."))  # noqa: E731
    assert chk("가\n나\t다") == {"t": "가\n나\t다"} and chk("x" * 10) == {"t": "x" * 10}
    assert chk("\u1100\u1161") == {"t": "\uac00"}  # NFC로 바꾼다(프로젝트 이름 잠금이 꼴에 따라 갈리지 않게)
    for bad in ("", "x" * 11, "a\x00b", "a\x1bb", "a\rb", "a\x7fb", "\ud800", 3, None, ["a"], True):
        assert chk(bad) == (400, "칸 값이 맞지 않습니다: 글"), repr(bad)
    assert jobs.check_fields(tool, {}, Path(".")) == (400, "빠진 칸이 있습니다: 글")
    assert up(c, "a.txt", b"x").status_code == 201
    (work() / "draft").mkdir()
    (work() / "draft" / "01_a.md").write_text("## 가\n", encoding="utf-8")
    post = lambda cfg: c.post("/api/jobs", json={"tool": "docs_convert", "config": cfg}, headers=ORIGIN)  # noqa: E731
    for extra in ({"root": "/x"}, {"store": "/x"}, {"logo_dir": "/x"}):
        assert post({"project": "p", "slides": False} | extra).json()["detail"] == "모르는 칸이 있습니다"
    r = post({"project": "p"})
    assert r.status_code == 202, r.text
    job = c.app.state.jobs.jobs[r.json()["id"]]
    wait_for(lambda: job.meta["status"] not in jobs.ACTIVE, 20, "작업 끝")
    assert json.loads((job.dir / "job.json").read_text(encoding="utf-8")) == {
        "project": "p", "slides": False, "logo": False, "team": "", "author": "",
        "root": str(turns.PROJECTS / "public_docs"), "store": str(env.var / "docs"), "logo_dir": os.path.abspath(env.var / "logo")}
    assert job.meta["status"] == "done" and job.meta["gpu"] is False and job.meta["threads"] == 1
    listed = next(t for t in c.get("/api/jobs").json()["tools"] if t["name"] == "docs_convert")
    assert set(listed) == {"name", "label", "gpu", "threads", "fields"} and str(env.var) not in json.dumps(listed)
    assert Path(jobs.tools(c.app.state.jobs.cfg | {"x": 1})["docs_convert"]["script"]).name == "fake_convert.py"
    assert Path(jobs.DOCS["script"]).is_file() and Path(public_docs.EXTRACT).is_file()


def test_registry_and_lock(dc, env, monkeypatch):
    """14: 등록표 / lock(같은 프로젝트가 승인 대기 · 이어 갈 수 있는 실패면 시작 409, 다른 프로젝트는 됨) / 그런 실행 취소 -> 풀림"""
    c = dc
    f = flows.FLOWS["public_docs"]
    assert (f["label"], f["group"], f["max_attempts"], f["claude_max"], f["lock"]) == ("공공문서", "Docs", 3, 32, "project")  # 상한 32: 조각 27
    assert [s[0] for s in f["steps"]] == ["analyze", "toc_gate", "draft", "draft_gate", "design", "check", "qa", "final_gate"]  # design: 조각 27 · draft_gate: 조각 49
    assert {k: v["type"] for k, v in f["fields"].items()} == {"project": "text", "request": "text", "slides": "bool", "purpose": "choice",
                                                              "mode": "choice", "grade": "choice", "max_pages": "int",
                                                              "logo": "bool", "team": "text", "author": "text"}  # 조각 70
    # 목적은 조각 91에서 되살림, RFP는 자료에서 알아봄, 앞 대화 잇지 않기 칸 없음
    assert f["fields"]["request"]["min"] == 0  # 요청은 선택(조각 17)
    assert f["fields"]["grade"]["options"] == list(public_docs.GRADES) and f["fields"]["grade"]["optional"]  # 대외비 없음
    assert (f["fields"]["project"]["max"], f["fields"]["request"]["max"], f["fields"]["max_pages"]["max"]) == (80, 4000, 200)
    monkeypatch.setattr(flows, "ENGINE", "ok")
    monkeypatch.setattr(flows.Runs, "_thread", lambda self, run, mode, answer: None)  # 스레드 없이 상태만 본다
    for status, resumable in (("waiting", False), ("failed", True), ("interrupted", True), ("running", False),
                              ("stopping", False)):
        rid = hand_run(c, "p", status, resumable)
        r = start(c)
        assert r.status_code == 409 and r.json()["detail"] == flows.LOCKED, status
        if status in flows.ACTIVE:
            runs_of(c).runs[rid].meta["status"] = "done"
            continue
        assert c.post(f"/api/runs/{rid}/cancel", headers=ORIGIN).status_code == 202, status  # 스레드가 없으니 바로 취소됨
        assert (meta(c, rid)["status"], meta(c, rid)["resumable"]) == ("cancelled", False)
        assert resume(c, rid, "continue").status_code == 409
    for status, resumable in (("failed", False), ("interrupted", False), ("done", False), ("cancelled", False)):
        rid = hand_run(c, "p", status, resumable)
        assert c.post(f"/api/runs/{rid}/cancel", headers=ORIGIN).status_code == 409, status  # 이어 갈 수 없는 것은 그대로 409
    hand_run(c, "q", "waiting")
    r = start(c)  # 다른 프로젝트가 승인 대기여도 된다(끝난 · 취소된 · 이어 갈 수 없는 실패는 잠그지 않음)
    assert r.status_code == 202, r.text
    assert start(c, project="q").status_code == 409 and start(c).status_code == 409
    runs_of(c).runs[r.json()["id"]].meta["status"] = "done"
    assert start(c, request="x" * 4001).status_code == 400 and start(c, project="").status_code == 400


# 16 ~ 23: 엔진 길 ---------------------------------------------------------------------------
@ENGINE
def test_nodes_match_steps(tmp_path):
    mod = flows.load_graph(flows.FLOWS["public_docs"]["graph"])
    run = SimpleNamespace(max_attempts=3, dir=tmp_path, node=lambda name, fn: fn, claude=None, tool=None)
    # reopen: 완성 뒤 수정 요청의 들머리(조각 71), 화면 · 기록에는 디자인 승인으로
    assert list(mod.build(run).nodes) == [s[0] for s in flows.FLOWS["public_docs"]["steps"]] + ["reopen"]


@ENGINE
def test_full_pass(dc, env):
    """16: 목차 승인 -> 초안 -> 검사 -> 검수 통과 -> 최종 승인. Claude 3번 · 변환 1개, 인자 · 세션 · 작업 폴더"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}, "목차를 썼습니다"), step(GOOD), step(answer=QA_OK)], logo=True, team="안전팀", author="아무개")
    m = meta(c, rid)
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "toc_gate", 1, 1)
    assert m["ask"]["md"] == TOC and m["ask"]["warn"] == [] and (m["ask"]["attempt"], m["ask"]["max"]) == (1, 3)
    assert blocks() == [(f"요청 · 작업 {rid[:8]}", "계획서 5쪽, 외부 제출용")]  # 조각 41: 사용자요청 한 파일
    assert "text/사용자요청.txt" in calls(env)[0]["stdin"] and "_요청" not in calls(env)[0]["stdin"]
    assert pj(env)["run"] == rid and pj(env)["session"] == m["session"]
    got = c.get(f"/api/runs/{rid}").json()["run"]
    assert got["files"] == [] and (got["project"], got["slides"]) == ("p", False)  # 변환 전(조각 22)
    m = to_final(c, rid)
    assert (m["status"], m["node"], m["claude_calls"], m["reason"]) == ("waiting", "final_gate", 3, None)
    ask = m["ask"]
    assert ask["verdict"] == "검수 통과" and ask["md"] == "" and ask["warn"] == []  # 남은 것이 없으면 빈 글
    job = c.app.state.jobs.jobs[m["steps"]["convert:1:1"]["job"]]
    assert ask["files"] == [{"job": job.meta["id"], "path": "p.docx", "size": ask["files"][0]["size"]},
                            {"job": job.meta["id"], "path": "p.pdf", "size": ask["files"][1]["size"]}]
    cfg = json.loads((job.dir / "job.json").read_text(encoding="utf-8"))
    assert (cfg["logo"], cfg["team"], cfg["author"]) == (True, "안전팀", "아무개")  # 문서에도(조각 105)
    assert c.get(f"/api/jobs/{job.meta['id']}/files/p.docx").status_code == 200  # 조각 5 받기 경로
    assert c.get(f"/api/runs/{rid}").json()["run"]["files"] == ask["files"]  # 마지막 변환 산출물(조각 22)
    assert len(c.app.state.jobs.jobs) == 1
    check = json.loads((work() / "check" / "1-1.json").read_text(encoding="utf-8"))
    assert check["blocked"] == [] and check["numbers"] == [] and check["pages"] == 1 and check["inputs"] == ["01_개요.md"]
    qa = json.loads((work() / "qa" / "1-1.json").read_text(encoding="utf-8"))
    assert qa["pass"] is True
    a, d, q = calls(env)
    for call in (a, d):
        assert argv_of(call, "--tools") == RWE and argv_of(call, "--model") == "opus"
        assert Path(argv_of(call, "--append-system-prompt-file")) == turns.WORKFLOWS / "public_docs" / "doc_common_rules.md"
        assert call["stdin"].startswith("[공공문서 흐름] ")
    assert argv_of(a, "--session-id") and argv_of(d, "--resume") == argv_of(a, "--session-id")  # 둘째는 같은 세션
    assert argv_of(q, "--tools") == "Read" and Path(argv_of(q, "--append-system-prompt-file")).name == "doc_qa.md"
    assert argv_of(q, "--session-id") not in (None, argv_of(a, "--session-id")) and "--resume" not in q["argv"]
    assert "check/1-1.json" in q["stdin"] and q["stdin"].startswith("[공공문서 흐름] ")
    for call in (a, d, q):
        assert os.path.realpath(call["cwd"]) == os.path.realpath(work()) and argv_of(call, "--permission-mode") == "auto"
        assert not [k for k in call["env"] if k.startswith("ANTHROPIC")]
        assert call["settings"]["hooks"]["PreToolUse"]  # 같은 턴 설정(훅 문지기)
    assert "계획.txt.txt" in a["stdin"] and "계획서 5쪽" in a["stdin"]
    assert resume(c, rid, "approve").status_code == 202
    assert wait_run(c, rid, "done", "failed")["status"] == "done" and len(calls(env)) == 3
    assert c.get(f"/api/runs/{rid}").json()["run"]["files"] == ask["files"]  # 최종 승인 뒤에도 받기 고리(조각 22)
    sessions = [s for s in c.app.state.store.sessions.values() if s.meta["flow"] == rid]
    assert len(sessions) == 2 and all(send(c, s.meta["id"]).status_code == 409 for s in sessions)  # 프로젝트 세션 + 검수 세션
    assert start(c).status_code == 202  # 끝난 실행은 잠그지 않는다


@ENGINE
def test_toc_reject_loop(dc, env):
    """17: 목차 거부 + 의견 -> 시도 2(의견이 사용자요청.txt 블록 · 프롬프트에), 거부 횟수 제한 없음 · 바로 앞과 같은 의견은 보내지 않음(조각 68) /
    목차가 없으면 실패 뒤 이어 하기는 다시 부른다"""
    c = dc
    rid = go(c, env, [step(), step({"toc.md": TOC}), step({"toc.md": TOC + "- 일정\n"}), step({"toc.md": TOC} | GOOD)])
    m = meta(c, rid)
    assert (m["status"], m["resumable"], m["claude_calls"]) == ("failed", True, 1) and "toc.md" in m["reason"]
    assert resume(c, rid, "continue").status_code == 202  # 같은 실행의 이어 하기: 그 마디를 다시 부른다(호출 1번 더)
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["claude_calls"], m["attempt"]) == ("waiting", 2, 1)
    assert blocks() == [(f"요청 · 작업 {rid[:8]}", "계획서 5쪽, 외부 제출용")] and not (keep(env) / "old").exists()  # 다시 돌아도 한 번
    assert resume(c, rid, "reject", "일정 절을 더해 주세요").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["attempt"], m["claude_calls"], m["ask"]["attempt"]) == ("waiting", 2, 3, 2)
    assert blocks()[1:] == [(f"의견 1 · 작업 {rid[:8]} · 요약 다시", "일정 절을 더해 주세요")]
    assert "일정 절을 더해 주세요" in calls(env)[-1]["stdin"] and "- 일정" in m["ask"]["md"]
    assert resume(c, rid, "reject", "둘째 의견").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["attempt"], m["claude_calls"]) == ("waiting", 3, 4)
    assert [b[1] for b in blocks()[1:]] == ["일정 절을 더해 주세요", "둘째 의견"]  # 앞 의견은 다시 쓰지 않는다
    assert "둘째 의견" in calls(env)[-1]["stdin"] and "맨 아래" in calls(env)[-1]["stdin"]
    assert resume(c, rid, "reject", "셋째").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["attempt"], m["claude_calls"], m["ask"]["note"]) == ("waiting", 4, 5, "")  # 3번째도 받는다
    assert resume(c, rid, "reject", " 셋째 ").status_code == 202  # 바로 앞과 같은 의견: Claude를 부르지 않고 같은 승인으로
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["attempt"], m["claude_calls"], m["ask"]["note"]) == ("waiting", 4, 5, "바로 앞과 같은 수정 요청입니다. 바꿔서 보내세요")
    assert [b[1] for b in blocks()[1:]] == ["일정 절을 더해 주세요", "둘째 의견", "셋째"]
    assert resume(c, rid, "reject", "넷째").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["attempt"], m["claude_calls"], m["ask"]["note"]) == ("waiting", 5, 6, "")
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert m["node"] == "draft_gate", m["reason"]
    assert resume(c, rid, "reject", "넷째").status_code == 202  # 단계가 바뀌면 같은 글도 받는다
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["ask"]["note"]) == ("draft_gate", "") and "넷째" in calls(env)[-1]["stdin"]


@ENGINE
def test_summary_and_draft_gate(dc, env):
    """조각 49: 요약 승인은 summary.md(없으면 toc.md)를 보이고 고치게 한다 -> 초안 승인: 장 글을 바로 고치고 [수정 요청]은 새 바퀴의
    초안부터(의견이 프롬프트에), [승인]은 고친 초안 그대로 다음으로(hold 없음). 같은 바퀴에서 저절로 다시 쓴 초안은 묻지 않는다"""
    c = dc
    summary = "## 요청\n- 계획서\n\n## 요점\n- 예산 1,234만 원\n"
    bad = {"draft/01_개요.md": "## 개요\n- 시너지를 낸다\n"}
    rid = go(c, env, [step({"summary.md": summary, "toc.md": TOC}), step(bad), step(bad), step(GOOD), step(answer=QA_OK)])
    m = meta(c, rid)
    assert (m["ask"]["file"], m["ask"]["md"]) == ("summary.md", summary) and "summary.md" in calls(env)[0]["stdin"]
    new = summary + "- 착수 12월\n"
    assert edit(c, "summary.md", new).status_code == 200 and meta(c, rid)["ask"]["md"] == new
    assert edit(c, "draft/01_개요.md", "x").status_code == 404  # 아직 없음
    assert up(c, "late.txt", "늦은 자료".encode()).status_code == 201  # 요약을 보고 더 올림(조각 65)
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["claude_calls"]) == ("draft_gate", 2) and "summary.md" in calls(env)[1]["stdin"]
    assert "text/late.txt.txt" in calls(env)[1]["stdin"]  # 초안이 읽게
    assert edit(c, "summary.md", summary).status_code == 409  # 지난 단계
    assert resume(c, rid, "redesign").status_code == 422
    assert resume(c, rid, "reject", "표로 정리").status_code == 202  # [수정 요청]
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["claude_calls"]) == ("draft_gate", 3) and "draft:2:1" in m["steps"]
    assert "표로 정리" in calls(env)[2]["stdin"] and "초안 승인에서 다시" in calls(env)[2]["stdin"]
    assert blocks()[-1] == (f"의견 1 · 작업 {rid[:8]} · 초안 다시", "표로 정리")
    mine = bad["draft/01_개요.md"] + "- 사람 줄\n"
    assert edit(c, "draft/01_개요.md", mine).status_code == 200
    ask = meta(c, rid)["ask"]
    assert "hold" not in ask and "actions" not in ask and blocks()[-1][1] == "+ - 사람 줄"
    toc = TOC.replace("# 시험 계획서", "# 고친 제목", 1)  # 표지(목차의 제목 · 부제)는 초안 승인에서도 고친다
    assert edit(c, "toc.md", toc).status_code == 200 and (work() / "toc.md").read_text(encoding="utf-8") == toc
    assert resume(c, rid, "approve").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")  # 금칙어에 막혀 저절로 다시 쓴 초안(draft:2:2)은 묻지 않고 디자인 승인까지
    assert (m["node"], m["attempt"], m["claude_calls"]) == ("final_gate", 2, 5), m["reason"]
    assert "convert:2:1" in m["steps"] and "draft:2:2" in m["steps"]


@ENGINE
def test_marks_in_request_feedback_and_output(dc, env):
    """18: 요청 -> 실패 · 호출 0 / 의견 -> 같은 승인으로 다시(호출 수 그대로) / 목차 · 초안 · 검수 답 -> 승인 상자 warn"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC})], request="대외비 자료를 참고해 계획서 작성")
    m = meta(c, rid)
    assert (m["status"], m["resumable"], m["claude_calls"]) == ("failed", False, 0)
    assert m["reason"] == "요청 글에 표지 낱말(대외비)이 있어 보내지 않았습니다" and calls(env) == []
    assert blocks() == []
    rid = go(c, env, [step({"toc.md": TOC + "\n표지 발견: 계획.txt (Confidential)\n"}),
                      step({"draft/01_개요.md": "## 개요\n- 본 자료는 영업비밀에 해당\n"}),
                      step(answer=QA_OK + "\n")], request="계획서")
    m = meta(c, rid)
    assert m["status"] == "waiting" and [(w["word"], w["part"]) for w in m["ask"]["warn"]] == [("confidential", "toc.md:9")]
    assert resume(c, rid, "reject", "보안과제 내용을 넣어 주세요").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "toc_gate", 1, 1)  # 시도 수 · 호출 수 그대로
    assert m["ask"]["warn"][0] == {"word": "보안과제", "part": "의견", "around": m["ask"]["warn"][0]["around"]}
    assert "보내지 않았습니다" in m["ask"]["note"] and not [b for b in blocks() if b[0].startswith("의견")]
    assert len(calls(env)) == 1
    m = to_final(c, rid)
    assert (m["status"], m["node"]) == ("waiting", "final_gate")  # 표지가 있어도 흐름은 멈추지 않는다
    parts = [(w["word"], w["part"]) for w in m["ask"]["warn"]]
    assert ("confidential", "toc.md:9") in parts and ("영업비밀", "draft/01_개요.md:2") in parts
    assert resume(c, rid, "reject", "대 외 비 문구 추가").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["claude_calls"]) == ("final_gate", 3) and m["ask"]["warn"][0]["part"] == "의견"


@ENGINE
def test_blocking_checks_skip_qa(dc, env):
    """19: 금칙어 · 자리표시 · 쪽 넘침 -> 검수 없이 다시 쓰기(그 시도에 검수 호출 없음), 3번째도 막히면 최종 승인 '검사 통과 못 함'"""
    c = dc
    bad = {"draft/01_개요.md": "## 개요\n- 시너지를 낸다\n- {{담당}}\n"}
    rid = go(c, env, [step({"toc.md": TOC}), step(bad), step(GOOD), step(answer=QA_OK)])
    m = to_final(c, rid)
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "final_gate", 2, 4)
    assert [argv_of(x, "--tools") for x in calls(env)] == [RWE, RWE, RWE, "Read"]  # 시도 1에는 검수가 없다
    first = json.loads((work() / "check" / "1-1.json").read_text(encoding="utf-8"))
    assert first["blocked"] == ["금칙어 1건", "자리표시 1건"]
    assert not (work() / "qa" / "1-1.json").exists() and (work() / "qa" / "1-2.json").exists()
    assert "금칙어" in calls(env)[2]["stdin"] and "check/1-1.json" in calls(env)[2]["stdin"]  # 다시 쓰기 프롬프트에 이유
    assert len(c.app.state.jobs.jobs) == 2  # 변환은 막혀도 돌린다
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    (keep(env) / "fake_convert.json").write_text(json.dumps({"pages": 9, "warnings": ["남은 자리표시: {{제목}}"]}), encoding="utf-8")
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD)], max_pages=5)
    m = to_final(c, rid)
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "final_gate", 3, 4)  # 목차 1 + 초안 3, 검수 0
    assert m["ask"]["verdict"].startswith("검사 통과 못 함") and "쪽 넘침(9쪽 > 5쪽)" in m["ask"]["md"] and len(m["ask"]["files"]) == 2
    last = json.loads((work() / "check" / "1-3.json").read_text(encoding="utf-8"))
    assert last["blocked"] == ["자리표시 1건", "쪽 넘침(9쪽 > 5쪽)"] and last["pages"] == 9


@ENGINE
def test_qa_fail_rounds_and_call_cap(dc, env, monkeypatch):
    """20: 검수 실패 3번 -> 최종 승인 '검수 통과 못 함' / 최종 거부 -> 새 바퀴 시도 1 / 호출 상한(조각 27)은 사람이 마지막으로 답한 뒤부터
    센다(조각 68): 거부를 거듭해도 실패하지 않고, 한 답 뒤 자동 고리가 상한을 넘으면 실패(이어 하기 없음)"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC})] + [step(GOOD), step(answer=QA_BAD)] * 30)
    m = to_final(c, rid, timeout=180)
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "final_gate", 3, 7)
    assert m["ask"]["verdict"] == "검수 통과 못 함" and "일정" in m["ask"]["md"]
    assert "일정이 없음" in calls(env)[3]["stdin"]  # 다시 쓰기 프롬프트에 검수 이유
    m = redraft(c, rid, "일정을 넣어 다시")
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "final_gate", 3, 13)
    assert (work() / "check" / "2-1.json").exists() and (work() / "qa" / "2-3.json").exists()  # 새 바퀴는 시도 1부터
    assert "일정을 넣어 다시" in calls(env)[7]["stdin"]
    for calls_now in (19, 25, 31, 37):  # 바퀴마다 초안 · 검수 3쌍, 32를 넘어도 사람이 답했으면 이어 간다
        m = redraft(c, rid, f"한 번 더 {calls_now}")
        assert (m["status"], m["node"], m["claude_calls"]) == ("waiting", "final_gate", calls_now)
    monkeypatch.setitem(flows.FLOWS["public_docs"], "claude_max", 4)
    assert resume(c, rid, "reject", "상한 보기").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert (m["node"], m["claude_calls"]) == ("draft_gate", 38)
    assert resume(c, rid, "approve").status_code == 202  # 이 답 뒤 검수 · 초안 · 검수 · 초안(4번) 다음 검수에서 막힘
    m = wait_run(c, rid, "failed", "waiting", timeout=180)
    assert (m["status"], m["resumable"], m["reason"], m["claude_calls"]) == ("failed", False, "Claude 호출 상한(4)", 42)
    bad = [step({"toc.md": TOC}), step(GOOD), step(answer="판정: 통과")]  # 형식 오류는 실패 1회
    rid = go(c, env, bad + [step(GOOD), step(answer=QA_OK)])
    m = to_final(c, rid)
    assert (m["node"], m["attempt"]) == ("final_gate", 2)
    assert json.loads((work() / "qa" / "1-1.json").read_text(encoding="utf-8"))["reason"] == "판정 형식 오류"


@ENGINE
def test_docs_lane_beside_other_flows(dc, env):
    """조각 22-1: 공공문서는 docs 줄. 다른 줄(합성)이 돌아도 시작되고, 공공문서끼리도 프로젝트가 다르면 같이 돈다(parallel).
    같은 프로젝트는 프로젝트 잠금(409 LOCKED)"""
    c = dc
    other = hand_run(c, "q", "running")
    runs_of(c).runs[other].meta["flow"] = "yolo_synth"
    rs = runs_of(c)
    assert rs._busy("docs") is None and rs._busy("main") == "YOLO 합성"
    runs_of(c).runs[other].meta["flow"] = "public_docs"
    assert rs._busy("docs") == "공공문서" and flows.FLOWS["public_docs"]["parallel"] is True
    rid = go(c, env, [step({"toc.md": TOC})])  # q가 도는 중에도 p는 시작
    assert meta(c, rid)["status"] == "waiting"
    rs.runs[rid].meta["status"] = "running"  # p가 도는 중이어도 다시 시작하면 그것은 프로젝트 잠금
    r = start(c)
    assert (r.status_code, r.json()["detail"]) == (409, flows.LOCKED)
    rs.runs[rid].meta["status"] = "waiting"


def test_docs_logo_flag(dc, env):
    """조각 70: 로고 두 장이 다 있을 때만 logo 참(화면이 스위치를 보임)"""
    flag = lambda: dc.get("/api/docs").json()["logo"]  # noqa: E731
    assert flag() is False
    (env.var / "logo").mkdir()
    (env.var / "logo" / "on-dark.png").write_bytes(b"x")
    (env.var / "logo" / "on-light.png").mkdir()  # 파일이 아님
    assert flag() is False
    (env.var / "logo" / "on-light.png").rmdir()
    (env.var / "logo" / "on-light.png").write_bytes(b"x")
    assert flag() is True


def test_docs_draft(dc, env):
    """작성 중: POST /api/docs/<이름>/draft. 없는 프로젝트는 만들고(자료 없이 목록에),
    있으면 project.json draft만 바꾼다(자료 목록 그대로). null이면 지움. 형식 · 이름이 틀리면 400(받은 값을 되돌리지 않음)"""
    c = dc
    d = {"request": "7장 발표", "format": "ppt", "grade": "public", "pages": "7", "logo": False, "team": "안전팀", "author": "홍길동",
         "purpose": "브리핑", "template": "보고.pptx"}
    assert c.post("/api/docs/새과제/draft", json={"draft": d}, headers=ORIGIN).status_code == 200
    p = next(x for x in c.get("/api/docs").json()["projects"] if x["name"] == "새과제")
    assert (p["files"], p["run"], p["ran"]) == ([], None, False) and {k: v for k, v in p["draft"].items() if k != "t"} == d
    assert p["draft"]["t"]
    assert up(c, "a.txt", b"x", project="새과제").status_code == 201  # 올리기는 draft를 지우지 않는다
    assert c.post("/api/docs/새과제/draft", json={"draft": d | {"request": "8장"}}, headers=ORIGIN).status_code == 200
    p = next(x for x in c.get("/api/docs").json()["projects"] if x["name"] == "새과제")
    assert [f["name"] for f in p["files"]] == ["a.txt"] and p["draft"]["request"] == "8장"
    old = {k: d[k] for k in ("request", "format", "grade", "pages")}  # 조각 70 전의 화면: 로고 · 팀 · 작성자 없이
    assert c.post("/api/docs/새과제/draft", json={"draft": old}, headers=ORIGIN).status_code == 200
    p = next(x for x in c.get("/api/docs").json()["projects"] if x["name"] == "새과제")
    assert (p["draft"]["logo"], p["draft"]["team"], p["draft"]["author"]) == (None, "", "")
    assert (p["draft"]["purpose"], p["draft"]["template"]) == ("일반", "")  # 조각 91 전의 화면
    assert c.post("/api/docs/새과제/draft", json={"draft": None}, headers=ORIGIN).status_code == 200
    p = next(x for x in c.get("/api/docs").json()["projects"] if x["name"] == "새과제")
    assert p["draft"] is None and [f["name"] for f in p["files"]] == ["a.txt"]
    assert c.post("/api/docs/없던것/draft", json={"draft": None}, headers=ORIGIN).status_code == 200  # 없는 것을 지우면 만들지 않음
    assert "없던것" not in [x["name"] for x in c.get("/api/docs").json()["projects"]]
    hand_run(c, "새과제", "done")
    assert next(x for x in c.get("/api/docs").json()["projects"] if x["name"] == "새과제")["ran"] is True
    for path, body in (("/api/docs/a b./draft", {"draft": d}), ("/api/docs/x/draft", {"draft": d | {"format": "hwp"}}),
                       ("/api/docs/x/draft", {"draft": d | {"pages": "1000"}}), ("/api/docs/x/draft", {"draft": d | {"team": "가" * 41}}), ("/api/docs/x/draft", {"draft": d | {"request": "가" * 4001}}),
                       ("/api/docs/x/draft", {})):
        r = c.post(path, json=body, headers=ORIGIN)
        assert r.status_code in (400, 422) and "가가가" not in r.text, (path, r.status_code)
    assert "x" not in [x["name"] for x in c.get("/api/docs").json()["projects"]]


@ENGINE
def test_previous_outputs_moved(dc, env):
    """21 · 22: 앞 실행의 산출물은 old/<앞 실행 id>/로 · 빈 초안은 변환 입력에 없음 / 프로젝트 세션 이어 쓰기(앞 대화 잇지 않기 칸은 없음)"""
    c = dc
    first = dict(GOOD) | {"draft/07_끝.md": "## 끝\n- 예산 1234\n", "draft/02_빈.md": " \n"}
    r1 = go(c, env, [step({"toc.md": TOC}), step(first), step(answer=QA_OK)])
    m = to_final(c, r1)
    inputs = c.app.state.jobs.jobs[m["steps"]["convert:1:1"]["job"]].events[-2]["data"]["result"]["inputs"]
    assert inputs == ["01_개요.md", "07_끝.md"]  # 빈 파일은 건너뛴다
    assert resume(c, r1, "approve").status_code == 202 and wait_run(c, r1, "done", "failed")["status"] == "done"
    sid1 = argv_of(calls(env)[0], "--session-id")
    assert "session" not in c.get("/api/docs").json()["projects"][0]  # 앞 대화 칸이 없어 목록에도 없음
    second = dict(GOOD) | {"draft/06_일정.md": "## 일정\n- 2026년 12월 10일 착수\n"}
    r2 = go(c, env, [step({"toc.md": TOC}), step(second), step(answer=QA_OK)], request="둘째 요청")
    old = keep(env) / "old" / r1
    assert (old / "draft" / "07_끝.md").exists() and (old / "toc.md").exists() and (old / "check" / "1-1.json").exists()
    assert (old / "qa" / "1-1.json").exists() and not (old / "text").exists()  # 사용자요청은 옮기지 않고 쌓는다(조각 41)
    assert blocks() == [(f"요청 · 작업 {r1[:8]}", "계획서 5쪽, 외부 제출용"), (f"요청 · 작업 {r2[:8]}", "둘째 요청")]
    assert (work() / "text" / "계획.txt.txt").exists()
    assert not list((work() / "draft").glob("*")) and not (work() / "check").exists()
    assert argv_of(calls(env)[3], "--resume") == sid1 and meta(c, r2)["session"] == meta(c, r1)["session"]  # 22: 같은 세션
    m = to_final(c, r2)
    inputs = c.app.state.jobs.jobs[m["steps"]["convert:1:1"]["job"]].events[-2]["data"]["result"]["inputs"]
    assert inputs == ["01_개요.md", "06_일정.md"]  # 앞 실행의 07은 섞이지 않는다
    assert resume(c, r2, "approve").status_code == 202 and wait_run(c, r2, "done", "failed")["status"] == "done"
    r3 = go(c, env, [step({"toc.md": TOC})])
    assert argv_of(calls(env)[-1], "--resume") == sid1 and meta(c, r3)["session"] == meta(c, r1)["session"]
    assert pj(env)["run"] == r3 and (keep(env) / "old" / r2 / "draft" / "06_일정.md").exists()
    assert start(c, project="없는프로젝트").status_code == 202  # 없는 프로젝트: 시작 준비에서 실패(이어 하기 없음)
    rid = [r for r in runs_of(c).runs if meta(c, r)["input"]["project"] == "없는프로젝트"][0]
    m = wait_run(c, rid, "failed", "waiting")
    assert (m["resumable"], m["claude_calls"]) == (False, 0) and "프로젝트" in m["reason"]


@ENGINE
def test_restart_and_convert_failure(env, monkeypatch, tmp_path):
    """23: 승인 대기에서 재시작 -> 그대로 -> 승인 -> 이어짐 / 변환 작업 실패 -> 실패(이어 하기) -> 이어 하기 -> 새 작업"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(jobs, "DOCS", jobs.DOCS | {"script": str(HERE / "fake_convert.py")})
    with app_client(env) as c:
        login(c, env)
        rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK)])
        assert meta(c, rid)["status"] == "waiting"
    (keep(env) / "fake_convert.json").write_text('{"fail": true}', encoding="utf-8")
    with app_client(env) as c:
        login(c, env)
        m = meta(c, rid)
        assert (m["status"], m["ask"]["md"]) == ("waiting", TOC)
        assert start(c).status_code == 409  # 재시작 뒤에도 프로젝트 잠금
        m = to_final(c, rid)
        assert (m["status"], m["resumable"], m["node"], m["claude_calls"]) == ("failed", True, "check", 2)
        assert m["reason"] == "convert:1:1 작업 실패: 종료 코드 1"
        failed_job = m["steps"]["convert:1:1"]["job"]
        (keep(env) / "fake_convert.json").unlink()
        assert resume(c, rid, "continue").status_code == 202
        m = wait_run(c, rid, "waiting", "failed")
        assert (m["status"], m["node"], m["claude_calls"]) == ("waiting", "final_gate", 3)  # 초안은 다시 쓰지 않는다
        assert m["steps"]["convert:1:1"]["job"] != failed_job and len(c.app.state.jobs.jobs) == 2


# 24 · 25: 변환 도구(진짜 라이브러리) ----------------------------------------------------------
def convert(tmp_path, drafts: dict, slides: bool = False, template: bytes | None = None, toc: str = "# 시험 문서\n",
            project: str = "p", **cover):
    """convert.py를 작업 실행기처럼 돌린다 -> (종료 코드, 결과, out 폴더)"""
    root, store, job = tmp_path / "pd", tmp_path / "store", tmp_path / f"job{uuid.uuid4().hex[:6]}"
    w = root / project
    (w / "draft").mkdir(parents=True, exist_ok=True)
    (store / project / "template").mkdir(parents=True, exist_ok=True)
    (w / "toc.md").write_text(toc, encoding="utf-8")
    for name, text in drafts.items():
        (w / "draft" / name).write_text(text, encoding="utf-8")
    if template is not None:
        (store / project / "template" / f"t.{'pptx' if slides else 'docx'}").write_bytes(template)
    (job / "out").mkdir(parents=True)
    (job / "job.json").write_text(json.dumps({"project": project, "slides": slides, "root": str(root), "store": str(store)} | cover),
                                  encoding="utf-8")
    r = subprocess.run([sys.executable, str(CONVERT), "--config", str(job / "job.json"), "--out", str(job / "out")],
                       capture_output=True, timeout=120, env=turns.child_env() | {"TMPDIR": str(job)})
    lines = [json.loads(x) for x in r.stdout.decode("utf-8").splitlines() if x.startswith("{")]
    return r.returncode, (lines[-1]["result"] if lines else r.stderr.decode("utf-8", "replace")), job / "out"


def doc_warnings(res: dict) -> list:
    """문서 내용에 대한 경고만(PDF · 쪽 수 경고는 soffice가 있고 없음에 따라 달라진다)"""
    return [w for w in res["warnings"] if "윈도우에서 확인" not in w]


MD = {"01_개요.md": "## 개요\n\n첫 문단은 **굵은 글**을 담는다\n\n### 배경\n\n- 첫 항목\n  - 둘째 단 항목\n- 둘째 항목\n\n"
                  "| 구분 | 값 |\n|---|---|\n| 예산 | 1,234 |\n",
      "02_빈.md": "\n", "03_일정.md": "# 일정\n\n착수는 2026. 12. 10.이다\n"}


@DOCS
def test_convert_docx(tmp_path):
    """24: 서식의 {{본문}} · {{제목}}, 제목 1 ~ 3 · 글머리 · 표 · 굵게, 작성자 비움, 갈라진 자리표시 경고, 빈 초안 건너뜀"""
    import docx

    code, res, out = convert(tmp_path / "a", MD)
    assert code == 0, res
    assert res["files"][0] == "p.docx" and res["inputs"] == ["01_개요.md", "03_일정.md"]
    doc = docx.Document(out / "p.docx")
    styles = [(p.style.name, p.text) for p in doc.paragraphs]
    assert ("Heading 2", "개요") in styles and ("Heading 3", "배경") in styles and ("Heading 1", "일정") in styles
    assert ("List Bullet", "첫 항목") in styles and ("List Bullet 2", "둘째 단 항목") in styles
    bold = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    assert bold == ["굵은 글"] and "첫 문단은 굵은 글을 담는다" in [p.text for p in doc.paragraphs]
    assert [[cell.text for cell in row.cells] for row in doc.tables[0].rows] == [["구분", "값"], ["예산", "1,234"]]
    assert doc.core_properties.author == "" and doc.core_properties.last_modified_by == ""
    fonts = doc.styles["Normal"].element.rPr.rFonts
    assert doc.styles["Normal"].font.name == "맑은 고딕" and fonts.get(docx.oxml.ns.qn("w:eastAsia")) == "맑은 고딕"
    # 서식: 머리말 · 앞 문단은 두고 {{본문}} 자리에 끼운다. {{제목}}은 글자 묶음 하나 안에 있을 때만 바뀐다
    t = docx.Document()
    t.core_properties.author = "서버 계정"
    t.sections[0].header.paragraphs[0].text = "머리말 {{제목}}"
    t.add_paragraph("표지: {{제목}}")
    split = t.add_paragraph()
    split.add_run("{{제")
    split.add_run("목}} 갈라짐")
    t.add_paragraph("{{본문}}")
    t.add_paragraph("서식의 맺음말")
    buf = io.BytesIO()
    t.save(buf)
    code, res, out = convert(tmp_path / "b", MD, template=buf.getvalue(), toc="# 도서관 개방 계획서\n\n## 01 개요\n")
    assert code == 0, res
    doc = docx.Document(out / "p.docx")
    texts = [p.text for p in doc.paragraphs]
    assert texts[0] == "표지: 도서관 개방 계획서" and texts[-1] == "서식의 맺음말" and "{{본문}}" not in texts
    assert texts.index("개요") < texts.index("일정") < texts.index("서식의 맺음말")
    assert doc.sections[0].header.paragraphs[0].text == "머리말 도서관 개방 계획서" and doc.core_properties.author == ""
    assert doc_warnings(res) == ["남은 자리표시: {{제목}}"] and "{{제목}} 갈라짐" in texts
    # {{본문}}이 없는 서식: 본문을 비우고 넣는다(쪽 설정 · 머리말 유지)
    t = docx.Document()
    t.sections[0].header.paragraphs[0].text = "남는 머리말"
    t.add_paragraph("지워질 안내문")
    buf = io.BytesIO()
    t.save(buf)
    code, res, out = convert(tmp_path / "c", {"01_a.md": "## 하나\n\n본문 줄\n"}, template=buf.getvalue())
    doc = docx.Document(out / "p.docx")
    assert code == 0 and [p.text for p in doc.paragraphs] == ["하나", "본문 줄"] and doc_warnings(res) == []
    assert doc.sections[0].header.paragraphs[0].text == "남는 머리말"
    if shutil.which("soffice") is None:  # PC: PDF · 쪽 수 없이 문서만
        assert res["pages"] is None and res["files"] == ["p.docx"] and not (out / "p.pdf").exists()


@DOCS
def test_convert_control_chars(tmp_path):
    """PDF에서 뽑거나 PPT에서 붙여 넣은 글의 제어 문자가 초안 · 표지에 있어도 만든다(XML에 못 쓰는 글자라 통째로 실패했음)"""
    import docx
    code, _, out = convert(tmp_path, {"01_a.md": "## 01 개요\n\n- 가\x0b나\x00다\n"}, toc="# 시험\x07 문서\n")
    assert code == 0
    assert [p.text for p in docx.Document(str(out / "p.docx")).paragraphs if p.text][-1] == "가 나다"


@DOCS
def test_convert_docx_names(tmp_path):
    """조각 105: 팀 · 작성자(왼쪽) · 로고(오른쪽, 밝은 바탕용)가 제목 아래
    한 줄로. 초안에 문서 제목이 있으면 그 아래, 서식이면 본문 자리 맨 앞. 셋 다 없으면 줄도 없고, 로고 파일이 없으면 경고만"""
    import docx
    from PIL import Image

    logos = tmp_path / "logo"
    logos.mkdir()
    Image.new("RGBA", (400, 80), "navy").save(logos / "on-light.png")
    who = {"logo": True, "team": "시설운영 2팀", "author": "아무개", "logo_dir": str(logos)}
    toc, body = "# 계획서\n부제: 2027년\n", {"01_a.md": "## 하나\n\n본문 줄\n"}

    def made(name, drafts=body, template=None, **cover):
        code, res, out = convert(tmp_path / name, drafts, toc=toc, template=template, **cover)
        assert code == 0, res
        doc = docx.Document(out / "p.docx")
        return doc, [p.text.strip() for p in doc.paragraphs], doc_warnings(res)

    doc, texts, warn = made("a", **who)
    assert (texts, warn) == (["계획서", "2027년", "시설운영 2팀 · 아무개", "하나", "본문 줄"], [])
    line, qn = doc.paragraphs[2], docx.oxml.ns.qn
    assert [r.text for r in line.runs if r.bold] == ["시설운영 2팀"] and line.paragraph_format.line_spacing == 1.0  # 고정 줄 높이면 로고가 잘림
    assert line._p.pPr.find(qn("w:pBdr")) is not None and doc.paragraphs[1]._p.pPr.find(qn("w:pBdr")) is None  # 머리 선은 이 줄 아래로
    pic, = doc.inline_shapes
    assert abs(pic.width / pic.height - 5) < 0.01 and doc.core_properties.author == ""
    assert made("b", {"01_a.md": "# 회의 결과\n\n본문 줄\n"}, **who)[1] == ["회의 결과", "시설운영 2팀 · 아무개", "본문 줄"]
    t = docx.Document()
    for x in ("표지 {{제목}}", "{{본문}}", "맺음말"):
        t.add_paragraph(x)
    buf = io.BytesIO()
    t.save(buf)
    doc, texts, warn = made("c", template=buf.getvalue(), **who)
    assert (texts, warn, len(doc.inline_shapes)) == (["표지 계획서", "시설운영 2팀 · 아무개", "하나", "본문 줄", "맺음말"], [], 1)
    doc, texts, _ = made("d", **who | {"logo": False, "team": ""})
    assert (texts[2], len(doc.inline_shapes)) == ("아무개", 0)
    assert made("e", **who | {"logo": False, "team": "", "author": ""})[1] == ["계획서", "2027년", "하나", "본문 줄"]
    doc, texts, warn = made("f", **who | {"logo_dir": str(tmp_path / "없음"), "team": "", "author": ""})
    assert (texts, len(doc.inline_shapes)) == (["계획서", "2027년", "하나", "본문 줄"], 0) and [w for w in warn if w.startswith("로고 없음")]


@DOCS
def test_convert_docx_list_title_widths(tmp_path):
    """조각 57: 번호 목록은 줄마다 한 문단(번호는 적힌 그대로, 날짜로 시작하는 줄은 번호 아님), 서식이 없으면
    맨 위에 제목 · 부제, 표 칸 폭은 글 폭대로(합 = 본문 폭). 서식이 있거나 초안이 # 제목으로 시작하면 제목을 더 넣지 않음"""
    import docx
    import pptx
    from docx.oxml.ns import qn

    toc = "# 점검 안내\n부제: 할 일만 정리\n\n## 01 차례\n"
    md = ("## 01 차례\n\n1. 목록 열기\n2. **대상** 선택\n  1) 안쪽\n\n- 상태 확인\n\n3. 11. 19.(목)까지 종료\n\n11. 19.(목) 10:00에 마감\n\n"
          "| 차례 | 할 일 |\n|---|---|\n| 1 | " + "목록에서 실행 중인 작업이 없는지 확인하고 " * 4 + "|\n")
    code, res, out = convert(tmp_path / "a", {"01_a.md": md}, toc=toc)
    assert code == 0 and doc_warnings(res) == [], res
    doc = docx.Document(out / "p.docx")
    assert [(p.style.name, p.text) for p in doc.paragraphs] == [
        ("Title", "점검 안내"), ("Subtitle", "할 일만 정리"), ("Heading 2", "01 차례"), ("List Number", "1.\t목록 열기"),
        ("List Number", "2.\t대상 선택"), ("List Number", "1)\t안쪽"), ("List Bullet", "상태 확인"),
        ("List Number", "3.\t11. 19.(목)까지 종료"), ("Normal", "11. 19.(목) 10:00에 마감")]
    nums = [p for p in doc.paragraphs if p.style.name == "List Number"]
    assert {p._p.pPr.numPr.numId.val for p in nums} == {0}  # Word가 번호를 한 번 더 붙이지 않게
    assert nums[2].paragraph_format.left_indent > nums[0].paragraph_format.left_indent == -nums[0].paragraph_format.first_line_indent
    t, sec = doc.tables[0], doc.sections[0]
    wide = sec.page_width - sec.left_margin - sec.right_margin
    ws = [c.width for c in t.columns]
    assert ws[0] < wide // 5 and abs(sum(ws) - wide) < 2000 and [c.width for c in t.rows[1].cells] == ws
    assert t._tbl.tblPr.find(qn("w:tblLayout")).get(qn("w:type")) == "fixed"
    assert all(r._tr.trPr.find(qn("w:cantSplit")) is not None for r in t.rows)  # 줄이 두 쪽에 갈라지지 않게
    _, _, out = convert(tmp_path / "b", {"01_a.md": "# 다른 제목\n\n글\n"}, toc=toc)
    assert [p.text for p in docx.Document(out / "p.docx").paragraphs] == ["다른 제목", "글"]
    _, _, out = convert(tmp_path / "c", {"01_a.md": "## 하나\n"}, toc="# 점검 안내\n")  # 부제 줄 없음
    assert [p.text for p in docx.Document(out / "p.docx").paragraphs] == ["점검 안내", "하나"]
    code, _, out = convert(tmp_path / "d", {"01_a.md": "## 하나\n\n1. 가\n2. 나\n"}, slides=True, toc=toc)
    body = next(p for p in pptx.Presentation(out / "p.pptx").slides[1].placeholders if p.placeholder_format.idx == 1)
    assert code == 0 and [p.text for p in body.text_frame.paragraphs] == ["1. 가", "2. 나"]


@DOCS
def test_convert_pptx_and_page_count(tmp_path):
    """25: 표지 장만 두고 ##마다 1장 · a:ea, soffice 없음 -> 문서만 + 경고, 손으로 만든 PDF의 쪽 세기 정규식"""
    import pptx

    slides = {"01_a.md": "## 추진 배경\n\n- 첫 항목\n  - 둘째 단\n- **굵은** 항목\n\n## 기대 효과\n\n- 하나\n", "02_b.md": "## 일정\n\n- 착수\n"}
    code, res, out = convert(tmp_path / "a", slides, slides=True, toc="# 발표 제목\n")
    assert code == 0, res
    prs = pptx.Presentation(out / "p.pptx")
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["발표 제목", "추진 배경", "기대 효과", "일정"] and res["files"][0] == "p.pptx"
    body = prs.slides[1].placeholders[1].text_frame
    assert [(p.text, p.level) for p in body.paragraphs] == [("첫 항목", 0), ("둘째 단", 1), ("굵은 항목", 0)]
    xml = prs.slides[1].shapes._spTree.xml
    assert '<a:ea typeface="맑은 고딕"' in xml and prs.core_properties.author == ""
    t = pptx.Presentation()  # 서식: 장 3개 중 표지만 남긴다
    for i in range(3):
        s = t.slides.add_slide(t.slide_layouts[0])
        s.shapes.title.text = "{{제목}}" if i == 0 else f"지울 장 {i}"
    t.core_properties.author = "서버 계정"
    buf = io.BytesIO()
    t.save(buf)
    code, res, out = convert(tmp_path / "b", slides, slides=True, template=buf.getvalue(), toc="# 서식 발표\n")
    prs = pptx.Presentation(out / "p.pptx")
    assert code == 0 and [s.shapes.title.text for s in prs.slides] == ["서식 발표", "추진 배경", "기대 효과", "일정"]
    assert prs.core_properties.author == "" and doc_warnings(res) == []
    if shutil.which("soffice") is None:
        assert res["pages"] is None and res["files"] == ["p.pptx"]
        assert any("soffice" in w for w in res["warnings"])
    spec = importlib.util.spec_from_file_location("docs_convert_under_test", CONVERT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pdf = tmp_path / "three.pdf"
    pdf.write_bytes(make_pdf(["a", "b", "c"]))
    assert mod.count_pages(pdf) == 3 and mod.PAGE.findall(make_pdf(["a", "b"])) == [b"/Type /Page"] * 2
    monkey = sys.modules.pop("pypdf", None)
    sys.modules["pypdf"] = None  # pypdf가 없으면 정규식으로 센다
    try:
        assert mod.count_pages(pdf) == 3
    finally:
        sys.modules.pop("pypdf")
        if monkey is not None:
            sys.modules["pypdf"] = monkey
    for bad in ({"project": "../p"}, {"project": "없는과제"}, {"slides": "x"}):  # 이름 규칙 · 폴더 · 칸 모양 -> 종료 2
        job = tmp_path / f"bad{uuid.uuid4().hex[:6]}"
        (job / "out").mkdir(parents=True)
        cfg = {"project": "p", "slides": False, "root": str(tmp_path / "a" / "pd"), "store": str(tmp_path / "a" / "store")} | bad
        (job / "job.json").write_text(json.dumps(cfg), encoding="utf-8")
        r = subprocess.run([sys.executable, str(CONVERT), "--config", str(job / "job.json"), "--out", str(job / "out")],
                           capture_output=True, timeout=60, env=turns.child_env())
        assert r.returncode == 2 and not list((job / "out").iterdir()), bad


def test_page_pictures(tmp_path, monkeypatch):
    """조각 22: PDF -> 장 그림 pages/p-<n>.png(pdftoppm, 긴 변 1280 · 200장까지). 없거나 실패하면 그림 없이
    지나간다. 조각 49: 그림이 있으면 한 파일 <이름>.html(스크립트 · 글 없음, 장 차례대로)"""
    spec = importlib.util.spec_from_file_location("docs_convert_pages", CONVERT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pdf, out = tmp_path / "p.pdf", tmp_path / "out"
    pdf.write_bytes(make_pdf(["a", "b"]))
    out.mkdir()
    real = shutil.which("pdftoppm")
    monkeypatch.setattr(mod.shutil, "which", lambda name: None)
    mod.to_pngs(pdf, out)
    assert list(out.iterdir()) == []
    seen = []

    def fake_run(argv, **kw):
        seen.append(argv)
        (out / "pages" / "p-1.png").write_bytes(b"\x89PNG")  # 시간 초과 전에 쓴 잘린 그림
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(mod.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    mod.to_pngs(pdf, out)  # 실패해도 예외 없이, 만들다 만 그림은 지운다
    assert list(out.iterdir()) == []
    assert seen == [["/usr/bin/pdftoppm", "-png", "-scale-to", "1280", "-l", "200", str(pdf), str(out / "pages" / "p")]]
    assert mod.to_html(out, "p") is None and list(out.iterdir()) == []
    (out / "pages").mkdir()
    for n in (10, 2, 1):
        (out / "pages" / f"p-{n}.png").write_bytes(b"\x89PNG%d" % n)
    assert mod.to_html(out, "이름") == "이름.html"
    page = (out / "이름.html").read_text(encoding="utf-8")
    got = [base64.b64decode(x) for x in re.findall(r'src="data:image/png;base64,([^"]+)"', page)]
    assert got == [b"\x89PNG1", b"\x89PNG2", b"\x89PNG10"] and "<title>이름</title>" in page and "<script" not in page
    shutil.rmtree(out / "pages")
    (out / "이름.html").unlink()
    if real:  # GPU 서버(poppler 있음): 실제 그림
        monkeypatch.undo()
        mod.to_pngs(pdf, out)
        assert sorted(p.name for p in (out / "pages").iterdir()) == ["p-1.png", "p-2.png"]


@DOCS
def test_convert_pptx_fit_table_notes(tmp_path):
    """조각 20-1: 글상자를 글에 맞춤 · PowerPoint에서 고쳐도 따라감, 표는 PowerPoint 표(글머리 아래 · 열 너비는 글 비율),
    > 줄은 발표 메모, 쓰지 않은 자리표시 지움, 그림 없음, 칸을 넘는 장은 '넘침' 경고"""
    import pptx
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.enum.text import MSO_AUTO_SIZE

    md = {"01_a.md": "## 목표\n\n- 비용 절감\n- 속도 개선\n\n> 발표 때 덧붙일 말\n\n"
                     "| 구분 | 2025 | 2026 |\n|---|---|---|\n| 예산 | 10 | 12 |\n\n"
                     "## 표만\n\n| 항목 | 아주 길게 늘어놓은 설명이 들어가는 열 |\n|---|---|\n| 가 | 나 |\n",
          "02_b.md": "## 넘치는 장\n\n" + "".join(f"- {'가나다라마 ' * 30}{i}\n" for i in range(5))}  # 16:9 본문 칸(20-2)도 넘게
    code, res, out = convert(tmp_path, md, slides=True, toc="# 발표\n")
    assert code == 0, res
    prs = pptx.Presentation(out / "p.pptx")
    cover, s1, s2, s3 = prs.slides
    wide = prs.slide_width
    assert [sh.placeholder_format.idx for sh in cover.placeholders] == [0]  # 빈 부제목 자리표시는 지움
    title, body = s1.shapes.title, s1.placeholders[1]
    assert title.width < wide * 0.3 and title.text_frame.word_wrap is False
    assert title.text_frame.auto_size == MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
    assert body.width < wide * 0.5 and body.text_frame.auto_size == MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
    assert [p.text for p in body.text_frame.paragraphs] == ["비용 절감", "속도 개선"]
    table = next(sh for sh in s1.shapes if sh.has_table)
    assert [[c.text for c in r.cells] for r in table.table.rows] == [["구분", "2025", "2026"], ["예산", "10", "12"]]
    assert table.top >= body.top + body.height and table.width < wide * 0.6
    assert s1.notes_slide.notes_text_frame.text == "발표 때 덧붙일 말"
    assert not [p for p in s2.placeholders if p.placeholder_format.idx == 1]  # 표만 있는 장: 본문 자리표시 없음
    cols = next(sh for sh in s2.shapes if sh.has_table).table.columns
    assert cols[1].width > cols[0].width * 3 and not s2.has_notes_slide
    assert not [sh for s in prs.slides for sh in s.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    over = [w for w in doc_warnings(res) if w.startswith("넘침")]
    assert len(over) == 1 and over[0].startswith("넘침: 4장 '넘치는 장'"), res["warnings"]


def test_overflow_blocks_draft(dc, env):
    """조각 20-1: 변환의 '넘침' 경고 -> 검수 없이 초안 다시(이유는 check/의 warnings)"""
    c = dc
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    (keep(env) / "fake_convert.json").write_text(json.dumps({"warnings": ["넘침: 2장 '개요' 본문이 칸보다 3줄 많음"]}),
                                                  encoding="utf-8")
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD)])
    m = to_final(c, rid)
    assert (m["node"], m["attempt"], m["claude_calls"]) == ("final_gate", 3, 4)  # 목차 1 + 초안 3, 검수 0
    first = json.loads((work() / "check" / "1-1.json").read_text(encoding="utf-8"))
    assert first["blocked"] == ["넘침 1건"] and "넘침" in calls(env)[2]["stdin"]


# 조각 20-2: 분위기 서식 고르고 채우기 ----------------------------------------------------------------
MOODS = ["공공 · 보고", "사무 · 개발", "제품 · 소개", "교육 · 강의"]
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
W169, H169 = 12192000, 6858000  # 16:9(13.333 x 7.5in)
KINDS = {"01_a.md": "\n".join([
    "## 1부 현황 {간지}", "지금 상황을 본다",
    "## 비교 {2단}", "### 지금", "- 수작업 검수", "- 하루 2회", "### 바뀐 뒤", "- 자동 검수", "- 실시간",
    "## 핵심 성과 {숫자}", "- **35%** 검수 시간 단축", "- **2배** 처리량", "- **0건** 누락",
    "## 추진 일정 {일정}", "- **1월** 착수", "- **3월** 시범 운영", "- **6월** 확대", "- **9월** 정식 운영",
    "## 예산 표", "예산은 2년에 나눈다", "| 구분 | 2025 | 2026 |", "|---|---|---|", "| 인건비 | 10 | 12 |", ""])}


def theme_of(prs) -> tuple:
    """서식의 테마 -> (색 이름 -> RRGGBB, (제목 · 본문 글꼴, latin · ea) -> 글꼴 이름)"""
    from lxml import etree
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT

    th = etree.fromstring(prs.slide_master.part.part_related_by(RT.THEME).blob)
    colors = {etree.QName(el).localname: el[0].get("val") if etree.QName(el[0]).localname == "srgbClr" else el[0].get("lastClr")
              for el in th.find(".//a:clrScheme", NS)}
    fonts = {(f, k): th.find(f".//a:{f}/a:{k}", NS).get("typeface") for f in ("majorFont", "minorFont") for k in ("latin", "ea")}
    return colors, fonts


def color_of(fill, colors: dict, cmap: dict):
    """a:solidFill · p:bgRef 아래의 색 -> RRGGBB(테마 이름은 마스터 clrMap으로 풂. lumMod 같은 변형은 보지 않음)"""
    if fill is None:
        return None
    c = fill.find("a:srgbClr", NS)
    if c is not None:
        return c.get("val")
    c = fill.find("a:schemeClr", NS)
    return None if c is None else colors[cmap.get(c.get("val"), c.get("val"))]


def bg_of(layout, colors: dict, cmap: dict) -> str:
    """레이아웃 바탕 색(레이아웃 -> 마스터 -> bg1)"""
    for el in (layout._element, layout.slide_master._element):
        bg = el.find("p:cSld/p:bg", NS)
        if bg is not None:
            fill = bg.find("p:bgPr/a:solidFill", NS)
            got = color_of(fill if fill is not None else bg.find("p:bgRef", NS), colors, cmap)
            if got:
                return got
    return colors[cmap["bg1"]]


def title_color(layout, colors: dict, cmap: dict) -> str:
    """레이아웃 제목 글 색(레이아웃 제목 자리표시의 lstStyle -> 마스터 제목 스타일 -> tx1)"""
    from pptx.enum.shapes import PP_PLACEHOLDER

    ph = next(sh for sh in layout.placeholders if sh.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
    for fill in (ph._element.find("p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr/a:solidFill", NS),
                 layout.slide_master._element.find("p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr/a:solidFill", NS)):
        got = color_of(fill, colors, cmap)
        if got:
            return got
    return colors[cmap["tx1"]]


def lum(rgb: str) -> float:
    c = [int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@DOCS
def test_mood_templates(tmp_path):
    """조각 20-2: 분위기 줄 -> 코드가 만든 16:9 서식(분위기마다 다른 테마 강조색, 테마 글꼴 latin · ea 맑은 고딕,
    글머리 레이아웃 장식은 테마 색 도형). 줄이 없거나 모르는 이름이면 공공 · 보고 + 경고, 이름의 띄어쓰기는 보지 않음"""
    import pptx
    from pptx.enum.dml import MSO_COLOR_TYPE

    md = {"01_a.md": "## 개요\n\n- 첫 항목\n- 둘째 항목\n"}
    accents = {}
    for i, mood in enumerate([*MOODS, "제품·소개", None, "화려함"]):
        line = "" if mood is None else f"분위기: {mood} (내용에 맞춰 고름)\n"
        code, res, out = convert(tmp_path / str(i), md, slides=True, toc=f"# 발표\n{line}\n## 01 개요\n")
        assert code == 0, res
        prs = pptx.Presentation(out / "p.pptx")
        colors, fonts = theme_of(prs)
        assert (prs.slide_width, prs.slide_height) == (W169, H169), mood
        assert set(fonts.values()) == {"맑은 고딕"}, (mood, fonts)
        deco = [sh for sh in prs.slides[1].slide_layout.shapes if not sh.is_placeholder]
        assert deco and all(sh.fill.fore_color.type == MSO_COLOR_TYPE.SCHEME for sh in deco), mood
        warn = [w for w in doc_warnings(res) if "분위기" in w]
        assert (len(warn) == 1 and "공공 · 보고" in warn[0]) if mood in (None, "화려함") else warn == [], (mood, res["warnings"])
        accents[mood] = colors["accent1"]
    assert len({accents[m] for m in MOODS}) == 4
    assert accents["제품·소개"] == accents["제품 · 소개"] and accents[None] == accents["화려함"] == accents["공공 · 보고"]


@DOCS
def test_mood_title_contrast(tmp_path):
    """조각 20-2: 분위기마다 표지 · 간지 · 글머리 장의 제목 글 색과 바탕 색 대비 4.5 이상. 제품 · 소개의 표지 · 간지는 진한 바탕에
    밝은 글. 글 색은 레이아웃 자리표시에 직접 지정(색 대응 바꾸기 clrMapOvr 없이)"""
    import pptx

    md = {"01_a.md": "## 1부 {간지}\n\n## 개요\n\n- 항목\n"}
    for i, mood in enumerate(MOODS):
        code, res, out = convert(tmp_path / str(i), md, slides=True, toc=f"# 발표\n분위기: {mood} (시험)\n")
        assert code == 0, res
        prs = pptx.Presentation(out / "p.pptx")
        colors, _ = theme_of(prs)
        cmap = dict(prs.slide_master._element.find("p:clrMap", NS).attrib)
        for n, s in enumerate(prs.slides):  # 표지 · 간지 · 글머리
            lay = s.slide_layout
            assert lay._element.find("p:clrMapOvr/a:overrideClrMapping", NS) is None, (mood, n)
            bg, fg = bg_of(lay, colors, cmap), title_color(lay, colors, cmap)
            assert contrast(bg, fg) >= 4.5, (mood, n, bg, fg)
            if mood == "제품 · 소개" and n < 2:
                assert lum(bg) < lum(fg), (n, bg, fg)


@DOCS
def test_slide_kinds(tmp_path):
    """조각 20-2: 장 유형 표시 -> 레이아웃 종류와 채우는 법(간지 · 2단 · 숫자 카드 · 일정 · 표 + 글 1줄), 장 제목엔 표시 없음.
    카드 · 점은 테마 색 도형이고 내용 칸(글머리 레이아웃 본문 자리) 안에 겹치지 않게, 표는 내용 칸 폭 전체, 그림 없음.
    DOCX 제목에도 표시를 뺌"""
    import docx
    import pptx
    from pptx.enum.dml import MSO_COLOR_TYPE
    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE

    code, res, out = convert(tmp_path / "a", KINDS, slides=True, toc="# 발표\n분위기: 사무 · 개발 (개발 보고)\n")
    assert code == 0, res
    assert doc_warnings(res) == [], res["warnings"]
    prs = pptx.Presentation(out / "p.pptx")
    _, sec, two, nums, plan, tab = prs.slides
    assert [s.slide_layout._element.get("type") for s in prs.slides] == [
        "title", "secHead", "twoTxTwoObj", "titleOnly", "titleOnly", "titleOnly"]
    assert [s.shapes.title.text for s in prs.slides] == ["발표", "1부 현황", "비교", "핵심 성과", "추진 일정", "예산 표"]
    assert [p.text_frame.text for p in sec.placeholders if p.placeholder_format.idx != 0] == ["지금 상황을 본다"]
    cols = {p.text_frame.text: p for p in two.placeholders if p.placeholder_format.idx != 0}
    assert set(cols) == {"지금", "수작업 검수\n하루 2회", "바뀐 뒤", "자동 검수\n실시간"}
    assert cols["지금"].left < cols["바뀐 뒤"].left and cols["수작업 검수\n하루 2회"].left < cols["자동 검수\n실시간"].left
    obj = next(lay for lay in prs.slide_layouts if lay._element.get("type") == "obj")
    body = next(p for p in obj.placeholders if p.placeholder_format.idx == 1)
    cx, cw = body.left, body.width

    def inside(sh) -> bool:
        return cx - 1 <= sh.left and sh.left + sh.width <= cx + cw + 1 and sh.top + sh.height <= prs.slide_height

    def boxes(slide) -> list:  # 자리표시가 아닌 글 있는 도형(왼쪽부터)
        return sorted((sh for sh in slide.shapes if not sh.is_placeholder and sh.has_text_frame and sh.text_frame.text),
                      key=lambda sh: sh.left)

    cards = boxes(nums)
    assert [c.text_frame.text for c in cards] == ["35%\n검수 시간 단축", "2배\n처리량", "0건\n누락"]
    assert all(c.text_frame.paragraphs[0].runs[0].font.bold and c.fill.fore_color.type == MSO_COLOR_TYPE.SCHEME for c in cards)
    assert len({c.width for c in cards}) == 1 and all(map(inside, cards))
    assert all(a.left + a.width <= b.left for a, b in zip(cards, cards[1:]))
    dots = sorted((sh for sh in plan.shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.auto_shape_type == MSO_SHAPE.OVAL),
                  key=lambda sh: sh.left)
    assert len(dots) == 4 and len({d.top for d in dots}) == 1
    assert all(inside(d) and d.fill.fore_color.type == MSO_COLOR_TYPE.SCHEME for d in dots)
    labels = boxes(plan)
    assert [sh.text_frame.text for sh in labels] == ["1월\n착수", "3월\n시범 운영", "6월\n확대", "9월\n정식 운영"]
    assert all(map(inside, labels))
    table = next(sh for sh in tab.shapes if sh.has_table)
    assert abs(table.left - cx) <= 1 and abs(table.width - cw) <= cw // 100 and inside(table)
    assert [sh.text_frame.text for sh in boxes(tab)] == ["예산은 2년에 나눈다"]
    assert boxes(tab)[0].top + boxes(tab)[0].height <= table.top
    assert not [sh for s in prs.slides for sh in s.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    code, res, out = convert(tmp_path / "d", KINDS, slides=False)
    assert code == 0, res
    assert not [p.text for p in docx.Document(out / "p.docx").paragraphs if "{" in p.text]


@DOCS
def test_cover_subtitle_and_toc_head_lines(tmp_path):
    """조각 20-2: toc.md의 부제 줄은 표지 부제 자리에(올린 서식은 {{부제}}). 분위기 · 부제 줄은 제목(첫 줄)을
    바꾸지 않고 장 글 · DOCX 본문에 들어가지 않으며, 표지 낱말 검사는 받음"""
    import docx
    import pptx

    toc = "# 도서관 개방 사업 계획\n분위기: 공공 · 보고 (기관 제출)\n부제: 2026년 1차 시범 사업\n\n## 01 개요\n"
    md = {"01_a.md": "## 개요\n\n- 첫 항목\n"}
    code, res, out = convert(tmp_path / "a", md, slides=True, toc=toc)
    assert code == 0, res
    prs = pptx.Presentation(out / "p.pptx")
    assert [(p.placeholder_format.idx, p.text_frame.text) for p in prs.slides[0].placeholders] == [
        (0, "도서관 개방 사업 계획"), (1, "2026년 1차 시범 사업")]
    texts = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame]
    assert not [t for t in texts if "분위기" in t or "부제:" in t]
    t = pptx.Presentation()  # 올린 서식 표지의 {{부제}}
    s = t.slides.add_slide(t.slide_layouts[0])
    s.shapes.title.text, s.placeholders[1].text = "{{제목}}", "{{부제}}"
    buf = io.BytesIO()
    t.save(buf)
    code, res, out = convert(tmp_path / "b", md, slides=True, template=buf.getvalue(), toc=toc)
    assert code == 0, res
    cover = pptx.Presentation(out / "p.pptx").slides[0]
    assert [p.text_frame.text for p in cover.placeholders] == ["도서관 개방 사업 계획", "2026년 1차 시범 사업"]
    assert doc_warnings(res) == []
    d = docx.Document()
    d.add_paragraph("표지: {{제목}}")
    d.add_paragraph("{{본문}}")
    buf = io.BytesIO()
    d.save(buf)
    code, res, out = convert(tmp_path / "c", {"01_a.md": "## 개요\n\n본문 줄\n"}, template=buf.getvalue(), toc=toc)
    texts = [p.text for p in docx.Document(out / "p.docx").paragraphs]
    assert code == 0 and texts[0] == "표지: 도서관 개방 사업 계획" and not [x for x in texts if "분위기" in x or "부제" in x]
    assert [m["word"] for m in public_docs.text_marks("toc.md", toc.replace("1차 시범", "대외비"))] == ["대외비"]


@DOCS
def test_template_layout_by_type_then_shape(tmp_path):
    """조각 20-2: 올린 서식은 레이아웃 종류(type)로 고르고, 종류가 없으면(cust) 자리표시 구성으로 고름(이름은 보지 않음).
    테마 · 장 크기 · 레이아웃은 서식 것 그대로(분위기 장식 없음), 분위기 줄이 없어도 경고 없음"""
    import pptx

    for drop in (False, True):
        t = pptx.Presentation()
        for i, lay in enumerate(t.slide_layouts):
            lay._element.cSld.set("name", f"L{i}")
            if drop:
                lay._element.attrib.pop("type", None)
        t.slides.add_slide(t.slide_layouts[0]).shapes.title.text = "{{제목}}"
        accent = theme_of(t)[0]["accent1"]
        buf = io.BytesIO()
        t.save(buf)
        code, res, out = convert(tmp_path / str(drop), KINDS | {"02_b.md": "## 개요\n\n- 항목\n"}, slides=True,
                                 template=buf.getvalue(), toc="# 발표\n")
        assert code == 0, res
        prs = pptx.Presentation(out / "p.pptx")
        assert [s.slide_layout.name for s in prs.slides][1:] == ["L2", "L4", "L5", "L5", "L5", "L1"], drop
        assert theme_of(prs)[0]["accent1"] == accent and (prs.slide_width, prs.slide_height) == (t.slide_width, t.slide_height)
        assert not [sh for lay in prs.slide_layouts for sh in lay.shapes if not sh.is_placeholder]
        assert not [w for w in doc_warnings(res) if "분위기" in w], res["warnings"]


def test_slide_kind_checks(tmp_path):
    """조각 20-2: 장 유형 꼴 · 유형별 글자 상한(모르는 표시 · 2단 · 숫자 · 일정 · 표 · 간지). 맞는 꼴은 통과하고(일정 6개는 글머리 5개
    상한을 받지 않음, 간지 · 표 장의 글 한 줄은 줄글이 아님), 문서에선 보지 않음. 유형 표시 속 숫자는 근거 숫자가 아님"""
    bad = ["## 모르는 장 {세로}", "- 항목",
           "## 비교 {2단}", "### 지금", "- " + "가" * 21, "### 바뀐 뒤", "- 자동",
           "## 한 칸 {2단}", "### 하나", "- 일", "- 이", "- 삼", "- 사", "- 오",
           "## 성과 {숫자}", "- **35%** 시간 단축",
           "## 성과 둘 {숫자}", "- **123456789** 값", "- **2배** " + "가" * 21, "- 굵게 없는 항목",
           "## 짧은 일정 {일정}", "- **1월** 착수", "- **3월** 시범",
           "## 긴 일정 {일정}", "- **2026년 1분기** 착수", "- **3월** " + "가" * 21, "- 6월 확대",
           "## 넓은 표", "| 가 | 나 | 다 | 라 | 마 | 바 |", "|---|---|---|---|---|---|", "| 1 | 2 | 3 | 4 | 5 | 6 |",
           "## 긴 표", "| 구분 | 값 | 비고 | 메모 |", "|---|---|---|---|", "| " + "가" * 16 + " | 1 | 2 | 3 |",
           *[f"| 줄{i} | 1 | 2 | 3 |" for i in range(6)],
           "## 3열 표", "| 가 | 나 | 다 |", "|---|---|---|", "| " + "나" * 31 + " | 1 | 2 |", "| " + "다" * 30 + " | 1 | 2 |",
           "## 간지 {간지}", "첫 줄", "둘째 줄"]
    ok = ["## 1부 {간지}", "지금 상황을 본다",
          "## 비교 {2단}", "### 지금", "- 수작업 검수", "### 바뀐 뒤", "- 자동 검수", "- 실시간 알림",
          "## 성과 {숫자}", "- **35%** 검수 시간 단축", "- **2배** 처리량",
          "## 일정 {일정}", *[f"- **{m}월** 할 일 {m}" for m in (1, 3, 6, 7, 8, 9)],
          "## 예산", "예산은 2년에 나눈다", "| 구분 | 2025 | 2026 |", "|---|---|---|", "| 인건비 | 10 | 12 |"]
    w = project_dir(tmp_path, {"a.txt": "자료"}, {"01_bad.md": "\n".join(bad) + "\n", "02_ok.md": "\n".join(ok) + "\n"})
    got = public_docs.check_drafts(w, slides=True)

    def at(line: str) -> int:
        return bad.index(line) + 1

    assert [(x["line"], x["item"]) for x in got["slides"] if x["file"] == "01_bad.md"] == [
        (at("## 모르는 장 {세로}"), "모르는 유형 표시 {세로}"),
        (at("- " + "가" * 21), "한 줄 21자(2단 20자까지)"),
        (at("## 한 칸 {2단}"), "2단: ### 1개(2개여야)"),
        (at("### 하나"), "2단: '하나' 글머리 5개(1 ~ 4개)"),
        (at("## 성과 {숫자}"), "숫자: 항목 1개(2 ~ 4개)"),
        (at("- **123456789** 값"), "숫자 값 9자(8자까지)"),
        (at("- **2배** " + "가" * 21), "숫자 설명 21자(20자까지)"),
        (at("- 굵게 없는 항목"), "숫자: '- **값** 설명' 꼴이 아님"),
        (at("## 짧은 일정 {일정}"), "일정: 항목 2개(3 ~ 6개)"),
        (at("- **2026년 1분기** 착수"), "일정 시기 9자(8자까지)"),
        (at("- **3월** " + "가" * 21), "일정 할 일 21자(20자까지)"),
        (at("- 6월 확대"), "일정: '- **시기** 할 일' 꼴이 아님"),
        (at("| 가 | 나 | 다 | 라 | 마 | 바 |"), "표: 6열(5열까지)"),
        (at("| 구분 | 값 | 비고 | 메모 |"), "표: 8줄(7줄까지)"),
        (at("| " + "가" * 16 + " | 1 | 2 | 3 |"), "표 칸 16자(4열 표는 15자까지)"),
        (at("| " + "나" * 31 + " | 1 | 2 |"), "표 칸 31자(3열 표는 30자까지)"),
        (at("## 간지 {간지}"), "간지: 글 2줄(1줄까지)")]
    assert [x for x in got["slides"] if x["file"] == "02_ok.md"] == []
    assert public_docs.check_drafts(w, slides=False)["slides"] == []
    n = project_dir(tmp_path / "n", {"a.txt": "자료"}, {"01_a.md": "## 비교 {2단}\n### 가\n- 나\n### 다\n- 라\n"})
    assert public_docs.check_drafts(n, slides=True)["numbers"] == []
    t = project_dir(tmp_path / "t", {"a.txt": "자료"}, {"01_a.md": "## 1부 {간지}\n| 가 | 나 |\n|---|---|\n| 다 | 라 |\n"})
    assert [x["item"] for x in public_docs.check_drafts(t, slides=True)["slides"]] == ["간지: 표 1개(표는 넣지 않음)"]


def test_rules_mention_moods_and_kinds():
    """조각 20-2 · 27(docs/docs_deck.md 6.2절): 흐름 지침에 분위기 줄 · 부제 줄 · 분위기 이름 4개. 발표 자료 초안은 내용만(장 유형 표시 · 유형별
    글자 상한은 없고 장 모양은 디자인 단계가 정함)"""
    text = (turns.WORKFLOWS / "public_docs" / "doc_common_rules.md").read_text(encoding="utf-8")
    for word in ("분위기:", "부제:", *MOODS, "디자인 단계가 정한다", "발표 메모(`> ` 줄)는 쓰지 않는다"):
        assert word in text, word
    for word in ("{간지}", "{2단}", "{숫자}", "{일정}"):
        assert word not in text, word
    # 덱 품질 5규칙(docs/docs_deck.md 6.1절): 장 수는 원문 분량에 · 같음 칸 장 금지 · 결론형 제목 · 색 도식 · 칩 · 고리 · 디자인 결함 보고
    for word in ("원문 분량", "같음", "결론", "URL"):
        assert word in text, word
    deck = (turns.WORKFLOWS / "public_docs" / "doc_ppt_rules.md").read_text(encoding="utf-8")
    for word in ("구역", "chips", "parts", "run.hyperlink.address", "표 위주", "휑한 장", "첫 시선"):
        assert word in deck, word


def test_cell_breaks_keep_sources(tmp_path):
    """조각 89: 표 칸을 <br>로 나누거나 <br> 꼴만 바뀌어도 Claude가 쓴 숫자가 사람이 친 말로 들어가지 않는다. 순위 이름표는 근거 숫자가 아님"""
    old = "| 이전 기간 93일<br/>총액 8700만 원 | 물류 |"
    assert "93" not in public_docs.added(old, "| 이전 기간<br>93일<br>총액 8700만 원 | 물류 |")
    got = public_docs.added(old, "| 이전 기간 93일<br>총액 8700만 원 | 전산 |")
    assert got == "~ 전산"
    w = tmp_path / "w"
    (w / "draft").mkdir(parents=True)
    (w / "text").mkdir()
    (w / "text" / "a.txt").write_text("두 곳을 견줌", encoding="utf-8")
    (w / "draft" / "01_a.md").write_text("## 1. 추진 배경\n\n- **추진 배경:** 낡음\n\n| **1안 · 먼저** | **2안** |\n|---|---|\n| 1안으로 | 7개 |\n", encoding="utf-8")
    got = public_docs.check_drafts(w, slides=False)
    assert [x["item"] for x in got["numbers"]] == ["7"] and [x["item"] for x in got["filler"]] == ["제목 되풀이: 추진 배경"]


def test_flow_files_and_settings():
    """흐름 지침 · 검수 기준 · 규칙 파일이 있고, 고정 거부에 흐름 지침 줄, 문서 도구는 기본 의존성(조각 20), projects/는 git 제외"""
    d = turns.WORKFLOWS / "public_docs"
    assert {p.name for p in d.iterdir() if p.is_file()} == {"graph.py", "doc_common_rules.md", "doc_qa.md", "doc_ppt_rules.md", "doc_word_rules.md", "hooks.json"}
    for name in ("doc_common_rules.md", "doc_qa.md", "doc_ppt_rules.md", "doc_word_rules.md"):  # doc_ppt_rules.md: 디자인 차례 지침(조각 27) · doc_word_rules.md: Word 초안 꼴(조각 89)
        text = (d / name).read_text(encoding="utf-8")
        assert "\r" not in text and "—" not in text and 10 <= len(text.splitlines()) <= 80, name
    assert "판정: 통과" in (d / "doc_qa.md").read_text(encoding="utf-8") and "[확인 필요:" in (d / "doc_common_rules.md").read_text(encoding="utf-8")
    deny = json.loads(turns.SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert "Edit(//mnt/data0/agent-dash/workflows/*/*.md)" in deny
    import tomllib
    proj = tomllib.loads((HERE.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert {"python-docx==1.2.0", "python-pptx==1.0.2", "pypdf==7.3.1"} <= set(proj["dependencies"])  # uv sync만 쳐도 빠지지 않게
    assert "docs" not in proj.get("optional-dependencies", {})
    assert "projects/" in (REPO / ".gitignore").read_text(encoding="utf-8").split("\n")
    for path in (d / "graph.py", Path(public_docs.__file__), REPO / "tools" / "docs" / "extract.py", CONVERT,
                 REPO / "tools" / "docs" / "style.py", REPO / "frontend" / "static" / "docs.js"):
        assert b"\r" not in path.read_bytes(), path.name


# 26 ~ 29: 리눅스에서만(GPU 서버) ----------------------------------------------------------------
@LINUX
def test_project_dirs_are_private_and_links_blocked(dc, env, flow_rules, tmp_path):
    """26: projects/ · 프로젝트 폴더 · 보관 폴더는 만들 때 700 / 밖을 가리키는 링크로 Read · Write 막음"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201
    for d in (turns.PROJECTS, turns.PROJECTS / "public_docs", work(), work() / "text", keep(env), keep(env) / "input"):
        assert d.stat().st_mode & 0o777 == 0o700, d
    assert (keep(env) / "input" / "a.txt").stat().st_mode & 0o077 == 0
    w = work()
    (w / "draft").mkdir()
    (tmp_path / "밖.md").write_text("밖", encoding="utf-8")
    os.symlink(tmp_path / "밖.md", w / "draft" / "01_링크.md")
    os.symlink(keep(env) / "input", w / "text" / "원본")
    os.symlink(keep(env) / "input" / "a.txt", w / "text" / "링크.txt")
    for tool, path in (("Read", "draft/01_링크.md"), ("Read", "text/링크.txt"), ("Read", "text/원본/a.txt")):
        assert hit(flow_rules, w, tool, path) == "docs_only", (tool, path)
    # 밖을 가리키는 링크에 쓰기는 전역 규칙 write_outside가 흐름 규칙보다 먼저 막는다
    assert hit(flow_rules, w, "Write", "draft/01_링크.md") == "write_outside"
    assert c.get("/api/docs/p/view/draft/01_링크.md").status_code == 404
    assert c.get("/api/docs/p/view/text/링크.txt").status_code == 404


@LINUX
def test_extract_memory_cap(dc, env, monkeypatch):
    """27: 글 뽑기 프로세스의 메모리 상한: 상한을 넘겨 쓰는 뽑기는 400(상황판은 그대로)"""
    c = dc
    monkeypatch.setattr(public_docs, "EXTRACT_MEM", 64 << 20)
    assert up(c, "big.docx", zipped({"word/document.xml": b"<w:t>" + b"a" * (150 << 20) + b"</w:t>"})).status_code == 400
    assert up(c, "small.txt", b"x").status_code == 201


@LINUX
def test_convert_job_in_bwrap(env, monkeypatch, tmp_path):
    """29: 변환 작업이 bwrap 안에서 가짜 변환으로 끝까지(보관 · 작업 폴더는 읽기만)"""
    if shutil.which("bwrap") is None:
        pytest.skip("bwrap 없음")
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(jobs, "DOCS", jobs.DOCS | {"script": str(HERE / "fake_convert.py")})
    edit_config(env, bwrap="bwrap")
    with app_client(env) as c:
        login(c, env)
        assert up(c, "a.txt", b"x").status_code == 201
        (work() / "draft").mkdir()
        (work() / "draft" / "01_a.md").write_text("## 가\n", encoding="utf-8")
        r = c.post("/api/jobs", json={"tool": "docs_convert", "config": {"project": "p"}}, headers=ORIGIN)
        job = c.app.state.jobs.jobs[r.json()["id"]]
        wait_for(lambda: job.meta["status"] not in jobs.ACTIVE, 30, "작업 끝")
        assert (job.meta["status"], job.meta["sandbox"]) == ("done", "on") and (job.dir / "out" / "p.docx").exists()


# 검토 반영(docs/docs_flow.md 12.3절) ----------------------------------------------
@pytest.mark.parametrize("case", ["missing", "empty", "other"])
def test_required_flow_rules(env, monkeypatch, tmp_path, case):
    """S1: 등록표가 꼭 있어야 한다고 적은 규칙(public_docs: docs_only)이 없음 · 빈 목록 · 다른 id만 -> 고장과 같은 길"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")
    other = '[{"id": "x_only", "name": "n", "tools": ["*"], "check": "only", "allow": {"Read": ["a/*.txt"]}, "why": "y"}]'
    write_hooks(tmp_path, monkeypatch, {"missing": "", "empty": "[]", "other": other}[case])
    if case == "missing":
        (tmp_path / "workflows" / "public_docs" / "hooks.json").unlink()
    assert flows.FLOWS["public_docs"]["rules"] == ["docs_only"]  # yolo_synth의 synth_protect는 이 시험 폴더에 흐름 폴더가 없어 안 봄
    assert flows.FLOWS["yolo_synth"]["rules"] == ["synth_protect"]
    with app_client(env) as c:
        login(c, env)
        assert up(c, "a.txt", b"x").status_code == 201
        for tool, inp in (("Read", {"file_path": "text/a.txt.txt"}), ("Write", {"file_path": "CLAUDE.md", "content": "x"}),
                          ("Read", {"file_path": str(keep(env) / "input" / "a.txt")})):
            r = ask(c, turn_ctx(c, "public_docs", work()), tool, **inp)
            assert r["allow"] is False and r["reason"].startswith("흐름 규칙 파일 고장: ") and "docs_only" in r["reason"], (tool, r)
        assert hook_rows(env)[0]["rule"] == "flow_broken"
        assert ask(c, turn_ctx(c, None), "Bash", command="ls") == {"allow": True}
        r = start(c)
        assert r.status_code == 503 and "docs_only" in r.json()["detail"] and runs_of(c).runs == {}
        flow = c.get("/api/rules").json()["flows"]
        assert [x["flow"] for x in flow if x["broken"]] == ["public_docs"]


def deck(n_common: int) -> bytes:
    """장마다 '보안과제'가 한 번인 슬라이드 n장 + 마지막 장에 '대외비 단가표'"""
    parts = {f"ppt/slides/slide{i}.xml": f"<p:sld><a:p><a:t>보안과제 {i}장</a:t></a:p></p:sld>" for i in range(1, n_common + 1)}
    parts[f"ppt/slides/slide{n_common + 1}.xml"] = "<p:sld><a:p><a:t>대외비 단가표</a:t></a:p></p:sld>"
    return zipped(parts)


def test_marks_cap_keeps_every_word(dc, env):
    """S2: 앞쪽의 흔한 낱말에 가려 뒤쪽 낱말이 잘리지 않는다: 보이는 자리에 낱말마다 하나 이상 · 낱말별 개수 · 잘림을 문구에"""
    c = dc
    r = up(c, "deck.pptx", deck(20))
    assert r.status_code == 409
    d = r.json()["detail"]
    assert len(d["marks"]) == public_docs.MARKS_CAP and {m["word"] for m in d["marks"]} == {"보안과제", "대외비"}
    assert d["mark_counts"] == {"보안과제": 20, "대외비": 1}
    assert "대외비 1곳" in d["msg"] and "21곳 중 20곳" in d["msg"]
    r = up(c, "deck.pptx", deck(20), confirm="1")
    assert r.status_code == 201 and pj(env)["files"][0]["mark_counts"] == {"보안과제": 20, "대외비": 1}
    assert pj(env)["files"][0]["marks"] == d["marks"]
    small = up(c, "s.txt", "보안과제 하나".encode()).json()["detail"]
    assert small["mark_counts"] == {"보안과제": 1} and "곳 중" not in small["msg"]  # 잘리지 않으면 잘림 문구 없음
    pick = public_docs.pick
    hits = [{"word": w, "part": p, "around": ""} for w, p in [("a", "1"), ("a", "1"), ("a", "2"), ("b", "3"), ("a", "1")]]
    assert [(h["word"], h["part"]) for h in pick(hits, 3)] == [("a", "1"), ("b", "3"), ("a", "2")]
    assert pick(hits, 10) == [hits[0], hits[3], hits[2], hits[1], hits[4]]


def test_form_label_is_not_a_mark(dc):
    """조각 68: 서식의 칸 이름('보안과제 여부')은 표지가 아니다. 칸의 값 · 다른 자리의 낱말은 그대로 걸린다"""
    c = dc
    assert up(c, "요구서.txt", "사업 구분 신규 보안과제 여부 일반과제".encode()).status_code == 201
    for k, no in enumerate(("보안과제 여부: 해당 없음", "대외비 여부 : 아니오", "영업비밀 여부 N", "보안과제 여부", "보안과제 여부 ■ 일반 □ 보안",
                              "보안과제 여부\n일반과제", "보안과제 여부 □ 보안 ■ 일반",
                              "- 보안과제 여부\n  - 답: 일반과제\n- 문의처", "- 보안과제 여부\n- 문의처 전화번호\n  - 답: 02")):
        assert up(c, f"아님{k}.txt", no.encode()).status_code == 201, no
    for yes in ("보안과제여부 보안과제", "보안과제 여부: Y", "보안과제 여부: 해당", "보안과제 여부 ■ 예 □ 아니오", "이 문서는 보안과제", "보안과제 여부 □ 일반 ■ 보안",
                "보안과제 여부 [ ]일반 [v]보안", "보안과제 여부\n□ 아니오 ■ 예", "보안과제 여부\n해당", "보안과제 여부 일반 ( ) 보안 (○)",
                "보안과제 여부: 여(○) 부( )", "보안과제 여부: 예 ■ 아니오 □", "보안과제 여부: 해당(○) 해당없음( )", "보안과제 여부\n보안 ☑ 일반 ☐",
                "보안과제 여부 ○ 일반 ● 보안", "과제명\n보안과제 여부\n연구기간\n가\n해당\n2024", "보안과제 여부\n1급", "- 보안과제 여부\n- 보안과제로 지정"):
        r = up(c, "보안.txt", yes.encode())
        assert r.status_code == 409 and r.json()["detail"]["mark_counts"]["보안과제"] >= 1, yes


@ENGINE
def test_long_bracket_title_runs(dc, env):
    """조각 68: 대괄호 · 빈칸이 든 80자 제목도 올리기 -> 시작 -> 요약 승인까지(실행 칸 40자 제한이 남아 있지 않게)"""
    c, name = dc, "[시범사업] 야간개방 (안) " + "가" * 64
    assert len(name) == 80 and up(c, "계획.txt", SRC.encode(), project=name).status_code == 201
    rid = go(c, env, [step({"toc.md": TOC})], project=name)
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["input"]["project"]) == ("waiting", name), m["reason"]


@ENGINE
def test_same_request_after_answer(dc, env):
    """조각 68: 추가 요청에 답을 더 적었거나 자료를 더했으면 글이 같아도 받는다. 아무것도 안 바꾸고 같은 글이면 막음.
    다시 쓰는 지시에는 사람이 고친 요약(답)을 먼저 읽으라는 말"""
    c = dc
    ask = "## 요청\n- 가\n\n## 추가 요청\n- 문의처 전화번호\n"
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    rid = go(c, env, [step({"toc.md": TOC, "summary.md": ask})] * 6)
    assert "먼저 읽고 반영" not in calls(env)[-1]["stdin"]

    def again():
        assert resume(c, rid, "reject", "반영해 주세요").status_code == 202
        m = wait_run(c, rid, "waiting", "failed")
        return m["claude_calls"], m["ask"]["note"][:5]
    assert again() == (2, "") and "먼저 읽고 반영" in calls(env)[-1]["stdin"]
    assert again() == (2, "바로 앞과")
    r = c.post("/api/docs/p/edit/summary.md", headers=ORIGIN,
               json={"text": ask + "  - 답: 02-000-0000\n", "sha": hashlib.sha256(ask.encode()).hexdigest()})
    assert r.status_code == 200, r.text
    assert again() == (3, "")
    assert again() == (3, "바로 앞과")
    assert resume(c, rid, "reject", "").status_code == 202  # 글 없이: 앞 의견을 지금 의견처럼 옮겨 적지 않는다
    assert wait_run(c, rid, "waiting", "failed")["claude_calls"] == 4
    assert "반영해 주세요" not in calls(env)[-1]["stdin"] and "사람 의견(" in calls(env)[-1]["stdin"]
    assert again() == (5, "") and "반영해 주세요" in calls(env)[-1]["stdin"]
    assert up(c, "더한 자료.txt", b"x").status_code == 201
    assert again() == (6, "")


def test_long_name_and_rollback(dc, env, monkeypatch):
    """S3: 저장 중 뒤 단계가 실패하면 앞 단계(원본 · 뽑은 글)를 되돌린다"""
    c = dc
    assert up(c, "a.txt", b"x").status_code == 201

    def broken(self, doc):
        raise OSError("disk full")
    save = public_docs.Project.save
    monkeypatch.setattr(public_docs.Project, "save", broken)
    r = up(c, "b.txt", b"y")
    assert r.status_code == 500
    monkeypatch.setattr(public_docs.Project, "save", save)
    assert [f["name"] for f in pj(env)["files"]] == ["a.txt"]
    assert sorted(p.name for p in (keep(env) / "input").iterdir()) == ["a.txt"]
    assert sorted(p.name for p in (work() / "text").iterdir()) == ["a.txt.txt"]
    assert not list((env.var / "docs").glob(".*"))
    assert up(c, "b.txt", b"y").status_code == 201  # 되돌린 뒤 같은 이름을 다시 올릴 수 있다


def test_extract_limits(dc, env, monkeypatch, tmp_path):
    """S4: 출력 상한은 읽는 도중에 자식을 끈다(시간 상한까지 기다리지 않음) / 뽑은 글 파일당 · 프로젝트 합계 상한 / 동시 글 뽑기 수"""
    c = dc
    fake, real = tmp_path / "flood.py", public_docs.EXTRACT
    fake.write_text("import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n", encoding="utf-8")
    monkeypatch.setattr(public_docs, "EXTRACT", fake)
    monkeypatch.setattr(public_docs, "EXTRACT_OUT", 1 << 20)
    monkeypatch.setattr(public_docs, "EXTRACT_S", 30)
    t0 = __import__("time").monotonic()
    assert up(c, "flood.txt", b"x").status_code == 400
    assert __import__("time").monotonic() - t0 < 15
    monkeypatch.setattr(public_docs, "EXTRACT", real)
    monkeypatch.setattr(public_docs, "TEXT_MAX", 100)
    monkeypatch.setattr(public_docs, "TEXT_TOTAL", 150)
    r = up(c, "big.txt", b"x" * 101)
    assert r.status_code == 400 and "뽑은 글이 너무 큽니다" in r.json()["detail"]
    assert up(c, "ok.txt", b"x" * 100).status_code == 201
    r = up(c, "more.txt", b"x" * 60)
    assert r.status_code == 400 and "합계" in r.json()["detail"]
    assert [f["name"] for f in pj(env)["files"]] == ["ok.txt"]
    slots = __import__("threading").BoundedSemaphore(1)
    monkeypatch.setattr(public_docs, "EXTRACT_SLOTS", slots)
    slots.acquire()
    r = up(c, "x.txt", b"x")
    assert r.status_code == 503 and "글 뽑기" in r.json()["detail"]
    slots.release()
    assert up(c, "x.txt", b"x").status_code == 201


@ENGINE
def test_grade_narrowed_after_upload(dc, env):
    """S5: 올린 뒤 넣어도 되는 등급을 좁히면, 설정 밖 등급 자료가 있는 프로젝트의 Claude 차례는 보내기 전에 실패(이어 하기 없음)"""
    c = dc
    assert up(c, "내부.txt", "내부 자료 12".encode(), grade="internal").status_code == 201
    runs_of(c).cfg["docs_grades"] = ["public"]
    c.app.state.docs.grades = ["public"]
    rid = go(c, env, [step({"toc.md": TOC})])
    m = meta(c, rid)
    assert (m["status"], m["resumable"], m["claude_calls"]) == ("failed", False, 0) and calls(env) == []
    assert m["reason"] == "설정 밖 등급 자료: 내부.txt. 지우고 다시 시작하세요"
    body = c.get("/api/docs").json()
    assert body["grades"] == ["public"] and body["projects"][0]["files"][0]["grade"] == "internal"
    assert c.post("/api/docs/p/inputs/내부.txt/delete", headers=ORIGIN).status_code == 200
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    rid = go(c, env, [step({"toc.md": TOC})])
    assert meta(c, rid)["status"] == "waiting"


def test_upper_case_extension(dc, env):
    """S6 · 2: 확장자가 대문자인 이름은 소문자 확장자로 저장한다(리눅스 변환 도구의 '*.docx' 글롭이 서식을 찾게)"""
    c = dc
    r = up(c, "양식.DOCX", docx_bytes(), kind="template")
    assert r.status_code == 201 and r.json()["name"] == "양식.docx"
    assert os.listdir(keep(env) / "template") == ["양식.docx"] and "양식.docx.txt" in os.listdir(work() / "text")
    assert up(c, "양식2.docx", docx_bytes(), kind="template").status_code == 409
    assert up(c, "양식.docx", docx_bytes()).status_code == 409  # 같은 이름(확장자 대소문자만 다름)
    assert up(c, "자료.TxT", b"x").json()["name"] == "자료.txt"


def test_open_runs_stay_listed(dc, env, monkeypatch):
    """1: 이어 갈 수 있는 실패 · 중단(프로젝트 잠금이 세는 것)은 끝난 실행 몫(DONE_LIST)에 밀려 목록에서 빠지지 않는다"""
    c = dc
    monkeypatch.setattr(flows, "DONE_LIST", 2)
    old = [hand_run(c, "p", "failed", True), hand_run(c, "q", "interrupted", True), hand_run(c, "r", "failed", False)]
    for rid in old:
        meta(c, rid)["created"] = "2000-01-01T00:00:00.000+00:00"
    new = [hand_run(c, "s", "done") for _ in range(3)]
    listed = [r["id"] for r in c.get("/api/workflows").json()["runs"]]
    assert set(old[:2]) <= set(listed) and old[2] not in listed and len([x for x in listed if x in new]) == 2


def test_unclosed_placeholder(tmp_path):
    """3: 닫지 않은 '{{'도 자리표시로 막는다"""
    w = project_dir(tmp_path, {"a.txt": "x"}, {"01_a.md": "## a\n- 담당: {{담당자\n- {{ \n- 닫음 {{이름}}\n- 홑 {x}\n"})
    got = public_docs.check_drafts(w, slides=False)["placeholders"]
    assert [(x["line"], x["item"].strip()) for x in got] == [(2, "{{담당자"), (3, "{{"), (4, "{{이름}}")]


def test_check_edges(tmp_path):
    """5: '- 1.' 줄 머리 번호 / 인용 10자 경계(9자는 안 됨)"""
    w = project_dir(tmp_path, {"a.txt": "가나다라마바사아자차카"}, {"01_a.md": "## a\n- 7. 항목\n* 8) 항목\n"})
    assert public_docs.check_drafts(w, slides=False)["numbers"] == []
    ok = public_docs.quote_ok
    assert ok(w, {"item": "x", "file": "a.txt", "quote": "가나다라마바사아자차"}) is True  # 10자
    assert ok(w, {"item": "x", "file": "a.txt", "quote": "가나다라마바사아자"}) is False  # 9자


def test_prepare_after_partial_move(tmp_path):
    """5: 옮기다 멈춘 뒤 다시 돈 때: old/에 이미 있는 것은 앞에 옮긴 것을 두고 작업 폴더 것을 지운다"""
    p = public_docs.Project(tmp_path / "root", tmp_path / "store", "p")
    (tmp_path / "root").mkdir()
    (tmp_path / "store").mkdir()
    p.make()
    p.save({"name": "p", "session": None, "run": "r1", "files": []})
    old = p.keep / "old" / "r1"
    old.mkdir(parents=True)
    (old / "toc.md").write_text("앞", encoding="utf-8")
    (p.work / "toc.md").write_text("새", encoding="utf-8")
    (p.work / "draft").mkdir()
    (p.work / "draft" / "01_a.md").write_text("초안", encoding="utf-8")
    public_docs.prepare(p, "r2", "요청")
    assert not (p.work / "toc.md").exists() and (old / "toc.md").read_text(encoding="utf-8") == "앞"
    assert (old / "draft" / "01_a.md").read_text(encoding="utf-8") == "초안" and p.load()["run"] == "r2"


@ENGINE
def test_qa_items_marks_and_page_limit(dc, env):
    """5: 수식어 후보도 검수에 넘김 · 표지가 든 검수 답 -> 최종 승인 warn · 쪽 수가 상한과 같으면 막지 않음"""
    c = dc
    draft = {"draft/01_개요.md": GOOD["draft/01_개요.md"] + "- 국내 독보적 기술이다\n"}
    answer = "판정: 통과\n" + json.dumps({"missing": [], "unsupported": [], "reasons": ["대외비 표시는 없음"], "sources": [
        {"item": "독보적", "file": "계획.txt.txt", "quote": "국내 최초 실증 사례이다"}]}, ensure_ascii=False)
    rid = go(c, env, [step({"toc.md": TOC}), step(draft), step(answer=answer)], max_pages=1)
    m = to_final(c, rid)
    assert (m["node"], m["attempt"], m["claude_calls"]) == ("final_gate", 1, 3) and m["ask"]["verdict"] == "검수 통과"
    assert "후보 1개" in calls(env)[2]["stdin"]
    # 조각 45(12-19 4바퀴 실측): 목차가 원문 이름을 줄여 적어도 검수가 열 수 있게 실제 원문 파일 이름을 준다(text/ 목록 읽기는 막힘)
    assert "원문 파일: text/계획.txt.txt\n" in calls(env)[2]["stdin"]
    assert ("대외비", "검수 답") in [(w["word"], w["part"]) for w in m["ask"]["warn"]]
    assert json.loads((work() / "check" / "1-1.json").read_text(encoding="utf-8"))["blocked"] == []


# 조각 17: Docs 조건(문서 형태 · 작업 방식 · 보안 등급) = 흐름 입력 칸. 목적(조각 91) ------------
COND = {"mode": "새로 작성", "grade": "public"}


def test_condition_text_and_old_input():
    """조건 절: 옛 실행(조건 칸 없음)은 빈 글. 칸이 있으면 목적 · RFP · 작업 방식 · 보안 등급(문서 형태는 slides 칸 그대로)"""
    old = {"project": "p", "request": "x", "slides": False, "max_pages": 0, "new_session": False}
    assert public_docs.conditions(old) == ""
    text = public_docs.conditions(old | {"purpose": "국책과제", "rfp": True, "mode": "기존 서식 편집", "grade": "internal"})
    assert text.startswith("\n조건: 목적 국책과제 · RFP 있음") and "기존 서식 편집" in text and "보안 등급 내부" in text
    assert public_docs.conditions(old | {"purpose": "일반", "rfp": False, "mode": "새로 작성", "grade": None}) == "\n조건: 작업 방식 새로 작성"  # 기본값은 적지 않음
    assert public_docs.conditions(old | COND) == "\n조건: 작업 방식 새로 작성 · 보안 등급 공개"  # 조각 17 실행: 있는 칸만
    assert public_docs.conditions(old | {"mode": "기존 서식 편집", "grade": None}) == \
        "\n조건: 작업 방식 기존 서식 편집(올린 서식의 구성 · 순서를 따른다)"
    # 조각 22-1: 적은 장 · 쪽 수는 그 수로 쓰게(0 = 무관이면 넣지 않음)
    assert public_docs.conditions(old | COND | {"slides": True, "max_pages": 3}) == \
        "\n조건: 작업 방식 새로 작성 · 보안 등급 공개 · 분량 3장(이 장 수로 쓴다)"
    assert public_docs.conditions(old | {"max_pages": 5}) == "\n조건: 분량 5쪽(이 쪽 수에 맞춘다)"


@pytest.mark.parametrize("bad", [{"mode": "edit"}, {"mode": None}, {"grade": "secret"}, {"grade": "대외비"}, {"purpose": "논문"}])
def test_condition_values_are_checked(dc, env, bad):
    r = start(dc, **(COND | bad))
    assert r.status_code == 400 and r.json()["detail"].startswith("칸 값이 맞지 않습니다"), r.text


@ENGINE
def test_purpose_reaches_prompts(dc, env):
    """조각 91: 고른 목적이 요약 · 초안 프롬프트의 조건 절에 들고, 뜻은 지침에 있다. 작성 중에도 남는다"""
    c, draft = dc, {"request": "", "format": "ppt", "purpose": "제안서"}
    assert c.post("/api/docs/q/draft", json={"draft": draft}, headers=ORIGIN).status_code == 200
    kept = next(p for p in c.get("/api/docs").json()["projects"] if p["name"] == "q")["draft"]
    assert kept["purpose"] == "제안서"
    assert c.post("/api/docs/q/draft", json={"draft": draft | {"purpose": "논문"}}, headers=ORIGIN).status_code == 422
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD)], purpose="국책과제", **COND)
    assert resume(c, rid, "approve").status_code == 202
    wait_run(c, rid, "waiting", "failed", "done")
    asked = [x["stdin"] for x in calls(env)]
    assert len(asked) == 2 and all("조건: 목적 국책과제 · 작업 방식" in x for x in asked), asked
    rules = (turns.WORKFLOWS / "public_docs" / "doc_common_rules.md").read_text(encoding="utf-8")
    assert all(x in rules for x in ("국책과제:", "브리핑:", "제안서:", "자료에 RFP"))


def test_template_shelf(dc, env):
    """조각 91 서식 보관함: 형식마다 여러 개, 작업 목록 · 프로젝트 이름과 섞이지 않음, 고르면 그 작업의 서식(같은 형식은 바꿈)으로 복사되고
    보관함에서 지워도 남음. 자료 이름과 겹침 · 없는 것 · 도는 실행 · 바깥 경로는 거절"""
    c, B = dc, "/api/docs/.tpl/inputs"
    def put(name, kind="template"):
        data = docx_bytes(f"<w:p><w:r><w:t>{name}</w:t></w:r></w:p>") if name.endswith("docx") else SRC.encode()
        return c.post(B, params={"name": name, "kind": kind, "grade": "public"}, content=data, headers=ORIGIN)
    assert [put(n).status_code for n in ("가.docx", "나.docx", "가.docx", "다.txt")] == [201, 201, 409, 400]
    assert put("다.txt", "source").status_code == 400  # 보관함에는 서식만
    got = c.get("/api/docs").json()
    assert [t["name"] for t in got["templates"]] == ["가.docx", "나.docx"] and got["projects"] == []
    for path in (".tpl/draft", ".tpl/template"):
        assert c.post(f"/api/docs/{path}", json={"draft": None, "name": "가.docx"}, headers=ORIGIN).status_code == 400
    assert c.post("/api/docs/.tpl/delete", headers=ORIGIN).status_code in (400, 404)
    use = lambda name, p="p": c.post(f"/api/docs/{p}/template", json={"name": name}, headers=ORIGIN)
    assert use("가.docx", "빈것").status_code == 200  # 자료 없이도: 프로젝트를 만듦
    assert c.post("/api/docs/빈것/delete", headers=ORIGIN).status_code == 200
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    assert use("../project.json").status_code == 404 and use("없음.docx").status_code == 404
    assert use("가.docx").status_code == 200 and use("나.docx").status_code == 200 and use("나.docx").status_code == 200
    files = c.get("/api/docs").json()["projects"][0]["files"]
    assert [(f["name"], f["kind"]) for f in files] == [("계획.txt", "source"), ("나.docx", "template")]
    kept = keep(env) / "template"
    assert use("").json() == {} and [f["name"] for f in c.get("/api/docs").json()["projects"][0]["files"] if f["kind"] == "template" and f.get("shelf")] == []
    assert not (kept / "나.docx").exists() and not (work() / "text" / "나.docx.txt").exists()  # '없음': 복사한 것만 뺌
    assert use("나.docx").json()["shelf"] is True
    assert [x.name for x in kept.iterdir()] == ["나.docx"] and kept.joinpath("나.docx").read_bytes() == (keep(env, ".tpl") / "template" / "나.docx").read_bytes()
    assert sorted(x.name for x in (work() / "text").iterdir()) == ["계획.txt.txt", "나.docx.txt"]
    assert c.post(f"{B}/나.docx/delete", headers=ORIGIN).status_code == 200
    assert [t["name"] for t in c.get("/api/docs").json()["templates"]] == ["가.docx"] and kept.joinpath("나.docx").is_file()
    assert c.post("/api/docs/q/inputs", params={"name": "가.docx", "kind": "source", "grade": "public"}, content=docx_bytes(), headers=ORIGIN).status_code == 201
    assert use("가.docx", "q").status_code == 409  # 자료와 같은 이름
    hand_run(c, "p", "waiting")
    assert use("가.docx").status_code == 409


@ENGINE
def test_empty_request_with_files(dc, env):
    """조각 17: 요청은 선택. 자료가 있으면 빈 요청으로도 돌고, 프롬프트의 요청 줄은 (없음)"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC})], request="", **COND)
    assert meta(c, rid)["status"] == "waiting"
    assert blocks() == [(f"요청 · 작업 {rid[:8]}", "(요청 없음: 올린 자료만)")]
    assert "\n요청: (없음)" in calls(env)[0]["stdin"]


@ENGINE
def test_empty_request_without_files_fails(dc, env):
    """자료(글)도 요청도 없으면 보내기 전에 실패(호출 0, 이어 하기 없음)"""
    c = dc
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    assert c.post("/api/docs/p/inputs/계획.txt/delete", headers=ORIGIN).status_code == 200
    set_ctl(env, script=[step({"toc.md": TOC})], script_from=len(calls(env)))
    r = start(c, request="", **COND)
    assert r.status_code == 202, r.text
    m = wait_run(c, r.json()["id"], "waiting", "failed", "done")
    assert (m["status"], m["resumable"], m["claude_calls"]) == ("failed", False, 0) and calls(env) == []
    assert m["reason"].startswith("자료도 요청도 없습니다")


@ENGINE
def test_conditions_reach_prompts(dc, env):
    """조건은 요청 글이 아닌 칸으로 오고, 목차 · 초안 프롬프트의 조건 절이 된다(사용자요청.txt는 사람이 쓴 요청만)"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK)], **COND)
    m = meta(c, rid)
    assert m["status"] == "waiting" and m["input"] | COND == m["input"]
    assert blocks()[-1][1] == "계획서 5쪽, 외부 제출용"
    to_final(c, rid)
    a, d, q = calls(env)
    for call in (a, d):
        assert "\n조건: 작업 방식 새로 작성 · 보안 등급 공개" in call["stdin"], call["stdin"]
        assert call["stdin"].startswith("[공공문서 흐름] ")
    shape = (turns.WORKFLOWS / "public_docs" / "doc_word_rules.md").read_text(encoding="utf-8").strip()
    assert shape in d["stdin"] and shape not in a["stdin"]  # 문서 꼴 · 예시는 Word 초안 차례에만(조각 89)


@ENGINE
def test_condition_grade_gate(dc, env):
    """보안 등급: 지금 설정(docs_grades) 밖이거나 그보다 높은 등급 자료가 있으면 보내기 전에 실패(호출 0, 이어 하기 없음)"""
    c = dc
    assert up(c, "계획.txt", SRC.encode()).status_code == 201
    assert up(c, "내부.txt", "내부 자료 12".encode(), grade="internal").status_code == 201
    rid = go(c, env, [step({"toc.md": TOC})], **COND)
    m = meta(c, rid)
    assert (m["status"], m["resumable"], m["claude_calls"]) == ("failed", False, 0) and calls(env) == []
    assert m["reason"] == "보안 등급(공개)보다 높은 등급 자료: 내부.txt. 등급을 바꾸거나 지우고 다시 시작하세요"
    runs_of(c).cfg["docs_grades"] = ["public"]
    rid = go(c, env, [step({"toc.md": TOC})], **(COND | {"grade": "internal"}))
    assert meta(c, rid)["reason"].startswith("보안 등급(내부)은 지금 설정 밖입니다") and calls(env) == []
    runs_of(c).cfg["docs_grades"] = ["public", "internal"]
    rid = go(c, env, [step({"toc.md": TOC})], **(COND | {"grade": "internal"}))
    assert meta(c, rid)["status"] == "waiting" and len(calls(env)) == 1


@ENGINE
def test_condition_edit_needs_template(dc, env):
    c = dc
    rid = go(c, env, [step({"toc.md": TOC})], **(COND | {"mode": "기존 서식 편집"}))
    m = meta(c, rid)
    assert (m["status"], m["claude_calls"]) == ("failed", 0) and m["reason"].startswith("기존 서식 편집인데 docx 서식이 없습니다")
    assert up(c, "양식.docx", docx_bytes(), kind="template").status_code == 201
    rid = go(c, env, [step({"toc.md": TOC})], **(COND | {"mode": "기존 서식 편집"}))
    assert meta(c, rid)["status"] == "waiting" and "올린 서식" in calls(env)[-1]["stdin"]


@ENGINE
def test_old_run_without_condition_fields(dc, env, monkeypatch):
    """조건 칸이 생기기 전의 실행(입력에 칸 없음)도 그대로 돈다: 조건 절 · 등급 검사 없음"""
    old = {k: v for k, v in flows.FLOWS["public_docs"]["fields"].items() if k not in COND}
    monkeypatch.setitem(flows.FLOWS["public_docs"], "fields", old)
    c = dc
    rid = go(c, env, [step({"toc.md": TOC})])
    m = meta(c, rid)
    assert m["status"] == "waiting" and not set(COND) & set(m["input"])
    assert "조건:" not in calls(env)[0]["stdin"]


# 조각 27: 발표 자료 디자인(Claude가 deck/build.py를 쓰고 만든 장을 보고 고침) ------------------------------------
DECK = REPO / "tools" / "docs" / "deck.py"
KIT_HEAD = "PLAN = \"[1] 표지\"\nimport sys\nfrom pptx import Presentation\nimport deck_kit as k\nprs = Presentation()\nprs.slide_width, prs.slide_height = k.W, k.H\n"


def build_py(*slides: str) -> str:
    """slides = 장마다 몸(s가 그 장). 표지 1장 + 장들을 저장하는 build.py"""
    body = "".join(f"s = prs.slides.add_slide(prs.slide_layouts[6])\n{x}\n" for x in slides)
    return KIT_HEAD + body + "prs.save(sys.argv[1])\n"


COVER = 'k.add_text(s, k.IN, k.IN, 6 * k.IN, k.line_h(32), "시험 발표", 32, bold=True, align="c")'
TABLE = ('k.add_text(s, k.IN, 0.6 * k.IN, 2 * k.IN, k.line_h(28), "개요", 28, bold=True)\n'
         'k.minimal_table(s, k.IN, 2 * k.IN, 8 * k.IN, [["항목", "값"], ["예산", "1,234만 원"]])')
OK_PY = build_py(COVER, TABLE)
ERR_PY = KIT_HEAD + "1 / 0\n"
OVER_PY = build_py(COVER, 'k.add_text(s, k.IN, k.IN, 2 * k.IN, 0.3 * k.IN, "예산은 1,234만 원이다 " * 8, 18)')
WORD_PY = build_py(COVER, 'k.add_text(s, k.IN, k.IN, 8 * k.IN, k.line_h(18), "시너지를 낸다", 18)')
DONE = "끝"


def deck_tool(tmp_path, build: str | None, template: bytes | None = None, pages: int = 0, bwrap=None, project: str = "p", brand: dict | None = None):
    """deck.py를 직접(조각 5 규약) -> (종료 코드, 결과, out 폴더)"""
    root, store, out = tmp_path / "root", tmp_path / "store", tmp_path / "out"
    (root / project / "deck").mkdir(parents=True, exist_ok=True)
    (store / project / "template").mkdir(parents=True)
    out.mkdir()
    (tmp_path / "tmp").mkdir()
    if build is not None:
        (root / project / "deck" / "build.py").write_text(build, encoding="utf-8")
    if template:
        (store / project / "template" / "서식.pptx").write_bytes(template)
    cfg = tmp_path / "job.json"
    cfg.write_text(json.dumps({"project": project, "build": build is not None, "pages": pages, "root": str(root),
                               "store": str(store), "bwrap": bwrap} | (brand or {})), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "LANG")} | {"TMPDIR": str(tmp_path / "tmp")}
    p = subprocess.run([sys.executable, str(DECK), "--config", str(cfg), "--out", str(out)], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=200)
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
    return p.returncode, next((x["result"] for x in lines if "result" in x), None), out


TITLES = ["[시범사업] 야간개방 (안) v1.5, 10% & 'A'", "가" * 80]


@DOCS
@pytest.mark.parametrize("title", TITLES)
def test_real_tools_take_every_title(tmp_path, title):
    """조각 68: 올리기가 받는 제목은 진짜 변환 도구(문서 · 발표 자료 · 디자인 코드)도 받는다. 도구에 옛 규칙(40자, 빈칸 · 괄호 없음)이 남아 있었다"""
    src = lambda p: re.search(r'^NAME = re\.compile\((.+?)\)  #', p.read_text(encoding="utf-8"), re.M)[1]  # noqa: E731
    assert src(CONVERT) == src(Path(public_docs.__file__))
    assert public_docs.project_name(title) == title
    for k, slides in enumerate((False, True)):
        code, res, out = convert(tmp_path / f"c{k}", MD, slides=slides, project=title)
        assert code == 0, res
        assert res["files"][0] == f"{title}.{'pptx' if slides else 'docx'}" and all((out / f).is_file() for f in res["files"])
    code, res, out = deck_tool(tmp_path / "d", build_py(COVER), pages=1, project=title)
    assert code == 0 and res["files"][0] == f"{title}.pptx" and all((out / f).is_file() for f in res["files"]), res


@DOCS
def test_deck_measure(tmp_path):
    """조각 27: 넘침 · 장 밖 · 겹침 · 그림 · 빈 자리 · 장 수는 막고, 넓은 상자 · 작은 글자는 알림. 예외: 카드 위 글상자 · 글 없는
    배경 도형(장보다 커도) · 가운데 정렬 · 표지 · 카드 안 이름표"""
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    (tmp_path / "pic").mkdir()
    (tmp_path / "pic" / "a.png").write_bytes(png)
    ok = build_py(
        'k.add_text(s, 0, 0, k.W, k.line_h(40), "표지는 넓어도 된다", 40)',
        'bg = s.shapes.add_shape(1, -k.IN, -k.IN, k.W + 2 * k.IN, k.H + 2 * k.IN)\n'  # 장보다 큰 배경(글 없음)
        'k.card(s, k.IN, k.IN, 5 * k.IN, 0.8 * k.IN)\n'
        'k.add_text(s, 1.2 * k.IN, 1.2 * k.IN, 4.6 * k.IN, k.line_h(18), "카드 안 이름", 18)\n'
        'k.add_text(s, 0, 4.5 * k.IN, k.W, k.line_h(24), "가운데 제목", 24, align="c")\n'
        'k.callout(s, 6.5 * k.IN, k.IN, 5 * k.IN, 0.8 * k.IN, "결론 한 줄", 16)\n'
        'k.flow(s, k.IN, 5.2 * k.IN, 11 * k.IN, [("착수", "12월", ""), ("보고", "1월", "")])')
    code, res, out = deck_tool(tmp_path / "ok", ok, pages=2)
    assert code == 0 and res["ok"] and res["pages"] == 2 and res["block"] == [], res
    assert not [w for w in res["warn"] if not w.startswith("soffice")], res["warn"]
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["slides"] == 2 and report["block"] == []
    text = (out / "text.md").read_text(encoding="utf-8")
    assert text.startswith("## 1장\n- 표지는 넓어도 된다\n") and "- 카드 안 이름" in text and "- 착수" in text
    bad = build_py(
        "pass",
        'k.add_text(s, k.IN, k.IN, 2 * k.IN, 0.3 * k.IN, "넘치는 글 " * 20, 18)\n'
        'k.add_text(s, 12.5 * k.IN, 6 * k.IN, 1.2 * k.IN, k.line_h(18), "장 밖", 18)\n'
        'k.add_text(s, 5 * k.IN, 3 * k.IN, 1.5 * k.IN, k.line_h(18, 2), "겹침 하나", 18)\n'
        'k.add_text(s, 5.2 * k.IN, 3.1 * k.IN, 1.5 * k.IN, k.line_h(18, 2), "겹침 둘", 18)\n'
        f's.shapes.add_picture({str(tmp_path / "pic" / "a.png")!r}, k.IN, 5 * k.IN)\n'
        'k.add_text(s, 0.5 * k.IN, 6.3 * k.IN, 10 * k.IN, k.line_h(20), "넓은 상자", 20)\n'
        'k.add_text(s, 9 * k.IN, 0.2 * k.IN, 1 * k.IN, k.line_h(9), "작은 글", 9)'
    ).replace("prs.save", "s = prs.slides.add_slide(prs.slide_layouts[1])\nprs.save")  # 제목 · 본문 자리표시를 비워 둠
    code, res, _ = deck_tool(tmp_path / "bad", bad, pages=2)
    assert code == 0 and res["ok"] and res["pages"] == 3
    kinds = [b.split(":")[0] for b in res["block"]]
    assert kinds == ["넘침", "그림", "장 밖", "겹침", "빈 자리표시", "빈 자리표시", "장 수 넘침"], res["block"]
    assert "1장" not in " ".join(res["block"])  # 빈 장(표지 자리)은 그냥 빈 장
    assert [w.split(":")[0] for w in res["warn"] if not w.startswith("soffice")] == ["세 줄 글", "작은 글자", "넓은 글상자", "면 없는 장"], res["warn"]


@DOCS
def test_deck_measure_design(tmp_path):
    """덱 품질 규칙 5(a)(b): 본문 장(간지 · 표지 빼고)이 4장 이상이고 표 장이 절반을 넘으면 표 장마다 '표 위주',
    글이 3 ~ 5줄(문단 + 표 줄)뿐인 본문 장은 '휑한 장'. 둘 다 알림(보고 고치기가 그 장 그림을 연다)"""
    def head(t):
        return f'k.add_text(s, k.IN, 0.5 * k.IN, 8 * k.IN, k.line_h(28), "{t}", 28, bold=True)\n'
    rows = '[["항목", "값"], ["가", "1"], ["나", "2"], ["다", "3"], ["라", "4"]]'
    table = lambda t: head(t) + f"k.minimal_table(s, k.IN, 2 * k.IN, 8 * k.IN, {rows})"
    full = head("카드") + "\n".join(f'k.add_text(s, k.IN, {1.5 + i * 0.6} * k.IN, 8 * k.IN, k.line_h(18), "줄 {i}", 18)'
                                    for i in range(6))
    thin = head("휑함") + 'k.add_text(s, k.IN, 2 * k.IN, 8 * k.IN, k.line_h(18, 2), "한 줄\\n두 줄", 18)'
    divider = head("간지")
    warns = lambda res: [w.split(" '")[0] for w in res["warn"] if w.startswith(("표 위주", "휑한"))]  # 넓은 글상자 등은 다른 시험
    code, res, _ = deck_tool(tmp_path / "t", build_py(COVER, table("표 1"), table("표 2"), table("표 3"), full, divider), pages=6)
    assert code == 0 and res["block"] == [] and warns(res) == ["표 위주: 2장", "표 위주: 3장", "표 위주: 4장"], res["warn"]
    assert "본문 3/4장이 표" in " ".join(res["warn"])
    code, res, _ = deck_tool(tmp_path / "f", build_py(COVER, table("표 1"), full, full, thin, divider), pages=6)
    assert code == 0 and res["block"] == [] and warns(res) == ["휑한 장: 5장"], res["warn"]
    code, res, _ = deck_tool(tmp_path / "s", build_py(COVER, table("표 1"), table("표 2"), divider), pages=4)
    assert warns(res) == [], res["warn"]  # 본문 4장 미만은 표 비율을 보지 않는다


@DOCS
def test_deck_measure_edge(tmp_path):
    """장 끝에서 0.15인치 안쪽까지 붙은 도형 · 글은 '가장자리' 알림(장마다 한 번, 어느 끝인지).
    장 끝에 닿거나 넘는 것(배경 · 띠 · 장 밖 막힘)은 일부러 붙인 것이라 보지 않는다"""
    near = ('k.card(s, 7 * k.IN, 5 * k.IN, 5 * k.IN, k.H - 5 * k.IN - int(0.06 * k.IN))\n'  # 아래 끝까지 0.06인치
            'k.add_text(s, 7.3 * k.IN, 5.3 * k.IN, 3 * k.IN, k.line_h(18), "속도 변화", 18)')
    bleed = ('band = s.shapes.add_shape(1, 0, k.H - int(0.3 * k.IN), k.W, int(0.3 * k.IN))\n'  # 아래 끝에 닿는 띠
             'bar = s.shapes.add_shape(1, 0, 0, int(0.1 * k.IN), k.H)\n'  # 왼쪽 끝에 닿는 막대
             'k.add_text(s, k.IN, k.IN, 6 * k.IN, k.line_h(18), "본문", 18)')
    side = 'k.add_text(s, k.W - 3.1 * k.IN, k.IN, 3 * k.IN, k.line_h(18), "오른쪽 끝", 18)'  # 오른쪽 끝까지 0.1인치
    code, res, _ = deck_tool(tmp_path / "e", build_py(COVER, near, bleed, side), pages=4)
    edges = [w for w in res["warn"] if w.startswith("가장자리")]
    assert code == 0 and res["block"] == [], res
    assert [w.split(" '")[0] for w in edges] == ["가장자리: 2장", "가장자리: 4장"], res["warn"]
    assert "아래 끝까지" in edges[0] and "오른쪽 끝까지" in edges[1]


@DOCS
def test_deck_no_word_break(tmp_path):
    """조각 45(12-19 비교 실측): PowerPoint는 한글을 글자 단위로 끊어 '데/이터'가 된다(서버 미리보기는 낱말 단위라 보고 고치기가
    못 봄). 만들기가 저장 전에 모든 장의 문단(글상자 · 도형 · 표 칸)에 낱말 끊지 않기(eaLnBrk=0)와 글마다 한국어 표시를 넣는다"""
    from pptx import Presentation
    from pptx.oxml.ns import qn
    body = (TABLE + '\nk.chips(s, k.IN, 5 * k.IN, ["데이터 백업"], 14)\n'
            'k.add_text(s, k.IN, 6 * k.IN, 4 * k.IN, k.line_h(18, 2), "프로젝트 목록에서 선택\\n둘째 문단", 18)')
    code, res, out = deck_tool(tmp_path / "w", build_py(COVER, body), pages=2)
    assert code == 0 and res["ok"], res
    slides = Presentation(str(out / "p.pptx")).slides
    paras = [p for s in slides for p in s._element.iter(qn("a:p"))]
    assert len(paras) >= 7 and all(p.pPr is not None and p.pPr.get("eaLnBrk") == "0" for p in paras)
    # 조각 47(12-20 PowerPoint 실측): eaLnBrk만으로는 그대로 글자 단위로 끊고, 글에 한국어 표시(lang ko-KR)가 있어야 낱말 단위로 바꾼다
    runs = [r for s in slides for r in s._element.iter(qn("a:rPr"))]
    assert len(runs) >= 7 and all(r.get("lang") == "ko-KR" for r in runs)


@DOCS
def test_deck_glue_dot_and_unit(tmp_path):
    """조각 47(8바퀴 심사 2 ~ 3명: 줄 첫머리에 '· 설정 유지', '2 / rps'로 숫자와 단위가 갈림): 만들기가 ' · '의 가운뎃점을 앞 낱말에,
    숫자 뒤 라틴 단위(2 rps)를 숫자에 붙임표 없는 빈칸(U+00A0)으로 묶는다. 측정 줄 나눔도 묶인 것을 한 낱말로 센다"""
    from pptx import Presentation
    body = 'k.add_text(s, k.IN, 2 * k.IN, 4 * k.IN, k.line_h(18, 2), "작업(Run) 중단 · 설정 유지 2 rps · 7.4 rps", 18)'
    code, res, out = deck_tool(tmp_path / "g", build_py(COVER, body), pages=2)
    assert code == 0 and res["ok"], res
    texts = [x.text_frame.text for x in Presentation(str(out / "p.pptx")).slides[1].shapes if x.has_text_frame]
    assert "작업(Run)\u00a0중단\u00a0· 설정 유지 2\u00a0rps\u00a0· 7.4\u00a0rps" in texts


@DOCS
def test_deck_hand_bullet(tmp_path):
    """조각 47(10바퀴 심사 3명: 손으로 쓴 '• 글'의 둘째 줄이 글머리 아래로 감김): 만들기가 '• '로 시작하는 문단을 글머리(buChar) +
    걸린 들여쓰기로 바꾸고 글에서 '• '를 뺀다(이미 글머리 · 들여쓰기가 있는 문단은 그대로). 측정 줄 셈은 들여쓴 만큼 좁게"""
    from pptx import Presentation
    from pptx.oxml.ns import qn
    body = ('k.add_text(s, k.IN, 2 * k.IN, 3 * k.IN, k.line_h(16, 4), "• 개발 · 서비스 프로젝트 모두 삭제\\n• 확인", 16)\n'
            'b = k.add_text(s, 5 * k.IN, 2 * k.IN, 3 * k.IN, k.line_h(16), "- 그대로", 16)\n'
            'b.text_frame.paragraphs[0]._p.get_or_add_pPr().set("marL", "0")')
    code, res, out = deck_tool(tmp_path / "b", build_py(COVER, body), pages=2)
    assert code == 0 and res["ok"], res
    boxes = [x for x in Presentation(str(out / "p.pptx")).slides[1].shapes if x.has_text_frame]
    ps = boxes[0].text_frame.paragraphs
    assert [p.text for p in ps] == ["개발\u00a0· 서비스 프로젝트 모두\u00a0삭제", "확인"]
    assert all(p._p.pPr.find(qn("a:buChar")) is not None and int(p._p.pPr.get("marL")) > 0 for p in ps)
    assert boxes[1].text_frame.text == "- 그대로" and boxes[1].text_frame.paragraphs[0]._p.pPr.find(qn("a:buChar")) is None


@DOCS
def test_deck_measure_cover_file_name(tmp_path):
    """조각 47(8바퀴 심사 3명: 표지에 원본 파일 이름 'WEB_..._안내.pdf'가 그대로 보임): 표지(1장) 글에 파일 이름(확장자)이 있으면 막는다.
    본문 장의 파일 이름(양식 안내 등)은 둔다"""
    cover = COVER + '\nk.add_text(s, k.IN, 5 * k.IN, 6 * k.IN, k.line_h(12), "출처: WEB_서비스_이전_사전준비_안내.pdf에서", 12)'
    body = 'k.add_text(s, k.IN, 2 * k.IN, 6 * k.IN, k.line_h(16), "제출 파일은 결과보고서.hwpx 하나", 16)'
    code, res, _ = deck_tool(tmp_path / "f", build_py(cover, body), pages=2)
    assert code == 0 and [b for b in res["block"] if b.startswith("파일 이름")] == [
        "파일 이름: 1장('WEB_서비스_이전_사전준비_안내.pdf': 표지에는 주제 · 부제만)"]
    chip = COVER + '\nk._pill(s, k.IN, 6 * k.IN, 2 * k.IN, 0.4 * k.IN, "결과보고서.hwp", 12, "1F8577", "FFFFFF")'  # 구조 문자열 원문 예시 칸
    code, res, _ = deck_tool(tmp_path / "f2", build_py(chip, body), pages=2)
    assert code == 0 and not [b for b in res["block"] if b.startswith("파일 이름")]


@DOCS
def test_deck_measure_chevron_and_cover_repeat(tmp_path):
    """조각 47(9바퀴 심사 3명: 꺾쇠가 점선 상자 테두리에 붙음 · 2명: 표지 부제와 출처가 같은 말 · 2명: ASCII '->'): 꺾쇠와 옆 상자
    사이 0.1in 미만은 block '꺾쇠 붙음'(꺾쇠를 품은 띠는 뺌), 표지 글상자끼리 두 글자 넘는 낱말이 절반 넘게 같으면 warn '표지
    되풀이', 만들기가 '->'를 '→'로"""
    from pptx import Presentation
    near = ('k.card(s, k.IN, 2 * k.IN, 2 * k.IN, k.IN)\nk.chevron(s, 3.05 * k.IN, 2.35 * k.IN, 0.2 * k.IN, 0.3 * k.IN)\n'
            'k.card(s, 3.3 * k.IN, 2 * k.IN, 2 * k.IN, k.IN)\n'
            'k.add_text(s, k.IN, 4 * k.IN, 6 * k.IN, k.line_h(16), "7.4rps -> 7.3rps", 16)')
    far = ('k.card(s, 0.5 * k.IN, 1.8 * k.IN, 8 * k.IN, 1.4 * k.IN, fill="F3F5F6", line=None)\n'
           'k.card(s, k.IN, 2 * k.IN, 2 * k.IN, k.IN)\nk.chevron(s, 3.2 * k.IN, 2.35 * k.IN, 0.2 * k.IN, 0.3 * k.IN)\n'
           'k.card(s, 3.6 * k.IN, 2 * k.IN, 2 * k.IN, k.IN)')
    cover = (COVER + '\nk.add_text(s, k.IN, 3 * k.IN, 8 * k.IN, k.line_h(20), "Acme Cloud 운영팀 · WEB 서비스 이전 사전 준비", 20)'
             '\nk.add_text(s, k.IN, 4 * k.IN, 8 * k.IN, k.line_h(12), "WEB 서비스 이전 전 사전 준비 안내", 12)')
    code, res, out = deck_tool(tmp_path / "c", build_py(cover, near, far), pages=3)
    assert code == 0 and [b.split("'")[0] for b in res["block"] if b.startswith("꺾쇠")] == ["꺾쇠 붙음: 2장 "], res["block"]
    assert [w.split("(")[0] for w in res["warn"] if w.startswith("표지")] == ["표지 되풀이: 1장"], res["warn"]
    texts = [x.text_frame.text for x in Presentation(str(out / "p.pptx")).slides[1].shapes if x.has_text_frame]
    assert "7.4rps → 7.3rps" in texts
    dates = (COVER + '\nk.add_text(s, k.IN, 3 * k.IN, 8 * k.IN, k.line_h(20), "11. 19. 10:00 ~ 11. 23. 09:00 · 95시간", 20)'
             '\nk.add_text(s, k.IN, 4 * k.IN, 8 * k.IN, k.line_h(12), "2026. 11. 19.(목) 10:00", 12)')  # 10바퀴: 날짜 숫자만 같음
    code, res, _ = deck_tool(tmp_path / "d", build_py(dates, far), pages=2)
    assert code == 0 and not [w for w in res["warn"] if w.startswith("표지")] and not [b for b in res["block"] if b.startswith("꺾쇠")]


@DOCS
def test_deck_measure_card_edge_and_cover_meta(tmp_path):
    """조각 47(11바퀴 심사 3명: 알약이 카드 아래 테두리에 0.025in로 붙음 · 표지 머리 글 '사용자 요청 사항'): 0.6in 넘는 카드 안
    채움 · 선 도형이 카드 아래 테두리와 0.1in 미만이면 block '카드 끝 붙음'(띠 안 칩 · 0.1in 이상 띄운 알약은 뺌), 표지 글에 요청 낱말이면
    warn '표지 메타 문구'"""
    h = 'h = k.fit_box("PT-20-30", 16, True)[1] + int(0.06 * k.IN)\n'
    stuck = h + ('k.card(s, k.IN, 2 * k.IN, 4 * k.IN, 1.5 * k.IN)\n'
                 'k.chips(s, 1.3 * k.IN, int(3.5 * k.IN) - h - int(0.03 * k.IN), ["PT-20-30"], pt=16)')
    fine = h + ('k.card(s, k.IN, 2 * k.IN, 4 * k.IN, 1.5 * k.IN)\n'
                'k.chips(s, 1.3 * k.IN, int(3.5 * k.IN) - h - int(0.2 * k.IN), ["PT-20-30"], pt=16)\n'
                'k.card(s, k.IN, 4 * k.IN, 6 * k.IN, 0.45 * k.IN, fill="F3F5F6", line=None)\n'
                'k.chips(s, 1.2 * k.IN, 4.05 * k.IN, ["경로"], pt=14)')
    cover = COVER + '\nk.add_text(s, k.IN, 0.8 * k.IN, 4 * k.IN, k.line_h(16), "사용자 요청 사항", 16)'
    code, res, _ = deck_tool(tmp_path / "e", build_py(cover, stuck, fine), pages=3)
    assert code == 0 and [b.split("'")[0] for b in res["block"] if b.startswith("카드 끝")] == ["카드 끝 붙음: 2장 "], res["block"]
    assert [w.split("'")[0] for w in res["warn"] if w.startswith("표지 메타")] == ["표지 메타 문구: 1장 "], res["warn"]


@DOCS
def test_deck_measure_foot_gap_and_nested_paren(tmp_path):
    """조각 47(13바퀴 심사 2명: 아래 상자가 꼬리에 0.06in로 붙음 · 'GEN(일반(잔흠집))'): 본문 아래 끝과 꼬리 사이 0.18in 미만이면 block
    '꼬리 붙음', 괄호 안 괄호는 warn '겹괄호'. 0.3in 띄운 장 · 괄호 하나는 걸지 않음"""
    def body(bottom, text):
        return ('k.frame(s, 2, 3, "본문 제목", source="출처: 안내문")\n'
                'for i in range(3):\n'
                '    k.add_text(s, k.IN, 2 * k.IN + i * 0.5 * k.IN, 6 * k.IN, k.line_h(18), f"확인 항목 {i + 1}", 18)\n'
                f'k.card(s, 0.6 * k.IN, {bottom} * k.IN - 0.8 * k.IN, 12.13 * k.IN, 0.8 * k.IN)\n'
                f'k.add_text(s, 0.8 * k.IN, {bottom} * k.IN - 0.6 * k.IN, 8 * k.IN, k.line_h(18), "{text}", 18)')
    code, res, _ = deck_tool(tmp_path / "f", build_py(COVER, body(6.92, "종류 GEN(일반(잔흠집))"), body(6.6, "종류 GEN 일반(잔흠집)")), pages=3)
    assert code == 0 and res["ok"], res
    assert [b.split("'")[0] for b in res["block"] if b.startswith("꼬리 붙음")] == ["꼬리 붙음: 2장 "], res["block"]
    assert [w.split("'")[:2] for w in res["warn"] if w.startswith("겹괄호")] == [["겹괄호: 2장 ", "GEN(일반(잔흠집))"]], res["warn"]


@DOCS
def test_deck_measure_uneven_cards(tmp_path):
    """조각 47(12바퀴 심사 3명: 나란한 A · B 카드 중 B만 3단계와 '수행' 띠 사이 0.92in가 빔): 같은 높이로 나란한 카드의 속 빈 띠
    차이가 0.5in 넘으면 block '카드 고르지 않음'. 두 카드가 고르면 걸지 않음"""
    def body(rows_b):
        return ('k.card(s, k.IN, 2 * k.IN, 4 * k.IN, 3 * k.IN)\nk.card(s, 5.5 * k.IN, 2 * k.IN, 4 * k.IN, 3 * k.IN)\n'
                'for i in range(4):\n'
                '    k.add_text(s, 1.2 * k.IN, 2.2 * k.IN + i * 0.62 * k.IN, 3.6 * k.IN, k.line_h(16), f"가 단계 {i + 1} 확인", 16)\n'
                f'for i in range({rows_b}):\n'
                '    k.add_text(s, 5.7 * k.IN, 2.2 * k.IN + i * 0.62 * k.IN, 3.6 * k.IN, k.line_h(16), f"나 단계 {i + 1} 확인", 16)\n'
                'k.add_text(s, 5.7 * k.IN, 4.5 * k.IN, 3.6 * k.IN, k.line_h(16), "수행으로 바뀌면 완료", 16)')
    code, res, _ = deck_tool(tmp_path / "u", build_py(COVER, body(1), body(3)), pages=3)
    assert code == 0 and [b.split("(")[0] for b in res["block"] if b.startswith("카드 고르지")] == ["카드 고르지 않음: 2장"], res["block"]


@DOCS
def test_deck_measure_uneven_bottom_and_sparse_box(tmp_path):
    """조각 47(15바퀴 심사 3명): 나란한 카드 2 ~ 3장(높이 2.5in 넘음) 중 하나만 아래가 0.5in 넘게 더 비면 block '카드 고르지 않음'
    (개발 · 서비스 카드 아래 0.8in, 확인 카드 0.2in). 높이 1.2in · 넓이 3in² 넘는 카드에 글이 높이의 40% 미만이면 block
    '휑한 상자'(4장 '공통' 세로 카드 35% · 한 줄뿐인 넓은 상자, 기준 덱 45% 넘음). 글을 카드에 맞춘 장은 걸지 않음"""
    rows = ('for j, n in enumerate(({a}, {b}, {a})):\n'
            '    k.card(s, (0.9 + j * 4) * k.IN, 1.8 * k.IN, 3.7 * k.IN, 3.2 * k.IN)\n'
            '    for i in range(n):\n'
            '        k.add_text(s, (1.1 + j * 4) * k.IN, (2 + i * 0.6) * k.IN, 3.3 * k.IN, k.line_h(16), f"단계 {{i + 1}} 확인 후 다음 차례로", 16)')
    sparse = ('k.card(s, k.IN, 1.8 * k.IN, 6 * k.IN, 1.7 * k.IN)\n'
              'k.add_text(s, 1.1 * k.IN, 1.8 * k.IN, 5.8 * k.IN, 1.7 * k.IN, "백업과 작업 중단 확인", 16, align="c", anchor="m")\n'
              'k.add_text(s, k.IN, 0.6 * k.IN, 8 * k.IN, k.line_h(28), "설정 유지 여부로 차례가 갈림", 28, bold=True)\n'
              'k.add_text(s, k.IN, 4 * k.IN, 8 * k.IN, k.line_h(16), "갈래마다 종료 전 차례를 확인", 16)')
    fit = ('k.card(s, k.IN, 1.8 * k.IN, 6 * k.IN, 1.9 * k.IN)\n'
           'for i in range(4):\n'
           '    k.add_text(s, 1.2 * k.IN, (1.9 + i * 0.42) * k.IN, 5.6 * k.IN, k.line_h(16), f"백업과 작업 중단 확인 {i + 1}번 항목 글", 16)')
    code, res, _ = deck_tool(tmp_path / "s", build_py(COVER, rows.format(a=5, b=5), rows.format(a=5, b=4), sparse, fit), pages=5)
    assert code == 0, res
    assert [b.split("(")[0] for b in res["block"] if b.startswith(("카드 고르지", "휑한 상자"))] == \
        ["카드 고르지 않음: 3장", "휑한 상자: 4장"], res["block"]


@DOCS
def test_deck_measure_orphan_line(tmp_path):
    """조각 47(8바퀴 심사 2명: ''프로젝트 Backup' / 클릭'처럼 마지막 줄에 한글 1 ~ 2자만 남음): 만들기가 끝 낱말을 앞 낱말에 묶고
    (deck_kit.GLUE), 묶이지 않는 글 조각 사이(끝 낱말만 다른 run)는 측정표 warn '외톨이 줄'. 한 줄 글 · 묶인 글은 걸지 않는다"""
    one = ('b = k.add_text(s, k.IN, 2 * k.IN, 2.2 * k.IN, k.line_h(16, 3), "대상 프로젝트 선택 후 프로젝트 Backup ", 16)\n'
           'b.text_frame.paragraphs[0].add_run().text = "클릭"')
    ok = 'k.add_text(s, k.IN, 4 * k.IN, 6 * k.IN, k.line_h(16), "대상 프로젝트 선택 후 Backup 클릭", 16)'
    glued = 'k.add_text(s, 5 * k.IN, 2 * k.IN, 2.2 * k.IN, k.line_h(16, 3), "대상 프로젝트 선택 후 프로젝트 Backup 클릭", 16)'
    code, res, _ = deck_tool(tmp_path / "o", build_py(COVER, one + "\n" + ok + "\n" + glued), pages=2)
    assert code == 0 and [w.split("(")[0] for w in res["warn"] if w.startswith("외톨이 줄")] == ["외톨이 줄: 2장 'TextBox 1'"], res["warn"]


@DOCS
def test_deck_text_keeps_link_address(tmp_path):
    """조각 45(12-19 4바퀴 실측): 장에는 짧은 이름만 보이고 주소는 고리로만 넣으므로, 장 글(deck/text.md)에는 고리 주소를 함께 적는다
    (검수가 원문 주소가 장에 들어갔는지 본다)"""
    body = ('b = k.add_text(s, k.IN, k.IN, 6 * k.IN, k.line_h(18), "준비 체크리스트", 18)\n'
            'b.text_frame.paragraphs[0].runs[0].hyperlink.address = "https://example.org/sheet?gid=1"')
    code, res, out = deck_tool(tmp_path / "h", build_py(COVER, body), pages=2)
    assert code == 0 and res["ok"], res
    assert "- 준비 체크리스트 (고리: https://example.org/sheet?gid=1)\n" in (out / "text.md").read_text(encoding="utf-8")
    assert not [w for w in res["warn"] if w.startswith("주소 노출")]  # 보이는 글에는 주소가 없다
    # 조각 47(6바퀴 심사 2명): PowerPoint는 고리 글을 테마의 기본 파란색으로 그린다. 고리 색 확장(hlinkClr tx)으로 run 색을 쓰게 한다
    from pptx import Presentation
    from pptx.oxml.ns import qn
    links = [h for sl in Presentation(str(out / "p.pptx")).slides for h in sl._element.iter(qn("a:hlinkClick"))]
    assert links and all(h.find(f"{qn('a:extLst')}/{qn('a:ext')}") is not None and "hlinkClr" in
                         h.find(f"{qn('a:extLst')}/{qn('a:ext')}")[0].tag and
                         h.find(f"{qn('a:extLst')}/{qn('a:ext')}")[0].get("val") == "tx" for h in links)


@DOCS
def test_deck_measure_layout(tmp_path):
    """조각 45(12-19 비교 심사): 카드 안에서 시작해 카드 끝을 넘는 것은 막고, 제목 아래 빈 띠 · 아래 빈 띠(본문 장 내용이 장 위
    72%에서 끝남, 꼬리 자리 빼고) · 제목 두 줄 · 긴 주소 노출은 알림. 장 틀을 지킨 장(제목 · 요지 · 본문 · 꼬리)은 걸리지 않는다"""
    title = lambda t, w=11, n=1: (f'k.add_text(s, 0.6 * k.IN, 0.7 * k.IN, {w} * k.IN, k.line_h(30, {n}), "{t}", 30, '
                                  'bold=True)\n')
    lines = lambda y0, n: "".join(f'k.add_text(s, 0.8 * k.IN, {y0 + 0.5 * i} * k.IN, 6 * k.IN, k.line_h(16), "본문 {i}", 16)\n'
                                  for i in range(n))
    foot = 'k.footer(s, "출처: 안내문", 2, 6)\n'
    good = (title("백업은 공유 드라이브로") + 'k.add_text(s, 0.6 * k.IN, 1.4 * k.IN, 10 * k.IN, k.line_h(16), "요지 한 줄", 16)\n'
            'k.card(s, 0.6 * k.IN, 2.0 * k.IN, 12.1 * k.IN, 4.5 * k.IN)\n' + lines(2.3, 6) + foot)
    gap = title("빈 띠 아래 본문") + 'k.card(s, 0.6 * k.IN, 3.2 * k.IN, 12.1 * k.IN, 3.3 * k.IN)\n' + lines(3.4, 5)
    low = title("위에서 끝나는 장") + lines(1.6, 5) + foot  # 꼬리는 본문으로 치지 않는다
    out = (title("카드 밖으로 나온 알약") + 'k.card(s, 0.6 * k.IN, 2.0 * k.IN, 5 * k.IN, 2 * k.IN)\n'
           'k.add_text(s, 0.8 * k.IN, 2.2 * k.IN, k.fit_box("알약 위 설명 글", 16)[0], k.line_h(16), "알약 위 설명 글", 16)\n'
           'k.chips(s, 0.9 * k.IN, 3.7 * k.IN, ["tag 넣어 개인 템플릿 등록"], 16)\n' + lines(4.5, 4))
    two = title("제목이 길어서 상자 폭을 넘어 두 줄로 떨어지는 장", 6, 2) + lines(2.0, 9)
    url = (title("체크리스트 시트") + lines(2.0, 8) + 'k.add_text(s, 0.8 * k.IN, 6.2 * k.IN, 11 * k.IN, k.line_h(12), '
           '"https://sheets.example.org/spreadsheets/d/0000000000000000000000/edit?gid=1000000000", 12)\n')
    code, res, _ = deck_tool(tmp_path / "l", build_py(COVER, good, gap, low, out, two, url), pages=7)
    assert code == 0 and res["ok"], res
    assert [b.split(" '")[0] for b in res["block"]] == ["카드 밖: 5장"], res["block"]
    kinds = [w.split(" '")[0].split("(")[0] for w in res["warn"]
             if w.startswith(("제목 아래", "아래 빈", "제목 두", "주소 노출"))]
    assert kinds == ["제목 아래 빈 띠: 3장", "아래 빈 띠: 4장", "제목 두 줄: 6장", "주소 노출: 7장"], res["warn"]


@DOCS
def test_deck_measure_surface(tmp_path):
    """조각 45(12-19 2바퀴 심사): 본문 글이 카드 · 띠 같은 면 없이 떠 있는 장(면 위 글이 4개 미만이고 떠 있는 글이 본문의 60% 이상)은
    '면 없는 장'(알림), 높이 1.5인치 넘는 카드 안 내용이 위로 쏠려 아래가 비면 '빈 카드'(조각 47부터 막음). 장마다 한 번"""
    title = 'k.add_text(s, 0.6 * k.IN, 0.75 * k.IN, 11 * k.IN, k.line_h(28), "제목", 28, bold=True)\n'
    lines = lambda x, y0, n: "".join(f'k.add_text(s, {x} * k.IN, {y0 + 0.5 * i} * k.IN, 4 * k.IN, k.line_h(16), "글 {i}", 16)\n'
                                     for i in range(n))
    floating = title + lines(0.8, 1.9, 5) + lines(6.8, 1.9, 5)
    surfaced = (title + 'k.card(s, 0.6 * k.IN, 1.8 * k.IN, 5.8 * k.IN, 3.0 * k.IN)\n' + lines(0.8, 1.9, 5)
                + 'k.card(s, 6.6 * k.IN, 1.8 * k.IN, 5.8 * k.IN, 4.6 * k.IN)\n' + lines(6.8, 1.9, 2) + lines(6.8, 5.6, 1))
    empty = (title + 'k.card(s, 0.6 * k.IN, 1.8 * k.IN, 5.8 * k.IN, 4.6 * k.IN)\n' + lines(0.8, 1.9, 3)
             + 'k.card(s, 6.6 * k.IN, 1.8 * k.IN, 5.8 * k.IN, 4.6 * k.IN)\n' + lines(6.8, 1.9, 2))
    code, res, _ = deck_tool(tmp_path / "s", build_py(COVER, floating, surfaced, empty), pages=4)
    assert code == 0 and [w.split("(")[0] for w in res["block"]] == ["빈 카드: 4장"], res
    kinds = [w.split(" '")[0].split("(")[0] for w in res["warn"] if w.startswith(("면 없는", "빈 카드"))]
    assert kinds == ["면 없는 장: 2장"], res["warn"]


@DOCS
def test_deck_measure_divider_and_round_back(tmp_path):
    """조각 45(12-19 4바퀴 심사): 12장까지의 덱에서 글 1 ~ 2줄뿐인 본문 자리 장(표지 빼고)은 '간지'(지우고 절 이름은 장 머리로),
    장 넓이 80% 넘게 덮는 둥근 도형 바탕은 '둥근 바탕'(네 귀퉁이가 흰색으로 보임). 둘 다 알림"""
    divider = 'k.add_text(s, k.IN, 3 * k.IN, 8 * k.IN, k.line_h(40, 2), "01\\n파일명 구조", 40, bold=True)'
    body = "\n".join(f'k.add_text(s, k.IN, {1 + 0.6 * i} * k.IN, 8 * k.IN, k.line_h(18), "줄 {i}", 18)' for i in range(6))
    round_back = 'k.card(s, 0, 0, k.W, k.H, fill="1B2431", line=None)\n' + body
    code, res, _ = deck_tool(tmp_path / "d", build_py(COVER, divider, body, round_back), pages=4)
    assert code == 0 and res["block"] == [], res
    kinds = [w.split(" '")[0].split("(")[0] for w in res["warn"] if w.startswith(("간지", "둥근 바탕"))]
    assert kinds == ["간지: 2장", "둥근 바탕: 4장"], res["warn"]
    many = build_py(COVER, divider, *[body] * 11)  # 13장: 긴 덱의 간지는 봐준다
    code, res, _ = deck_tool(tmp_path / "m", many, pages=13)
    assert not [w for w in res["warn"] if w.startswith("간지")], res["warn"]


@DOCS
def test_deck_measure_noise_and_split_label(tmp_path):
    """조각 47(5바퀴 진단): 지침이 시킨 꼬리(장 아래 0.75인치 안의 10pt 긴 출처)는 '작은 글자'가 아니고, 장 넓이 80% 넘는 바탕은
    '가장자리'가 아니다. 짧은 이름표가 한글 1 ~ 2자 줄로 갈리면(넣은 줄바꿈 · 좁은 폭) '쪼갠 이름표'. 뜻 있는 두 줄 이름표는 봐준다"""
    noise = ('s.shapes.add_shape(1, 0, 0, k.W - 305, k.H)\n'  # 표지 전면 바탕이 305 EMU 좁음
             'k.add_text(s, k.IN, k.IN, 8 * k.IN, k.line_h(18), "본문 한 줄", 18)\n'
             'k.footer(s, "출처: 2026 시험 안내문 · 예시로 표기 규칙 정리본 첫째 판", 2, 3)')
    labels = "\n".join(f'k.add_text(s, {1 + 2.2 * (i % 5)} * k.IN, {y} * k.IN, {w} * k.IN, k.line_h(18, 2), {t!r}, 18)'
                        for i, (y, w, t) in enumerate([(1, 2, "시작\n속도"), (1, 2, "모터/감속기 ·\n종류"), (1, 2, "비정상\n(FLT)"),
                                                       (1, 2, "1번 ON\n2번 ON"), (3, 1.4, "속도 변화 감지"), (3, 2, "날짜\n20200102")]))
    labels += '\nk.add_text(s, 3.2 * k.IN, 4.3 * k.IN, 5 * k.IN, k.line_h(44, 2), "백업 안내 공유 드라이브", 44, bold=True)'  # 제목 크기 두 줄은 봐준다
    code, res, _ = deck_tool(tmp_path / "n", build_py(COVER, noise, labels), pages=3)
    assert code == 0 and res["block"] == [], res
    assert not [w for w in res["warn"] if w.startswith(("작은 글자", "가장자리"))], res["warn"]
    split = [w.split("(")[0] for w in res["warn"] if w.startswith("쪼갠 이름표")]
    assert split == ["쪼갠 이름표: 3장 '시작 / 속도'", "쪼갠 이름표: 3장 '모터/감속기 · / 종류'",
                     "쪼갠 이름표: 3장 '속도 / 변화 감지'"], res["warn"]  # 끝 낱말 '감지'는 만들기가 앞 낱말에 묶음(GLUE)


@DOCS
def test_deck_measure_long_word(tmp_path):
    """조각 47(6바퀴 심사 3명 모두): 한 낱말이 상자 안 폭보다 넓으면 PowerPoint가 그 낱말을 글자 중간에서 끊는다('회전자/고정|자').
    서버 그림(LibreOffice · Noto)은 더 좁아 안 보이므로 측정(맑은 고딕 폭)이 막는다. 줄을 나눈 글 · 줄바꿈 끈 글 · 넓은 상자는 괜찮다"""
    body = ('k.add_text(s, 1 * k.IN, 1 * k.IN, 1.43 * k.IN, k.line_h(14, 2), "회전자/고정자 마모", 14)\n'
            'k.add_text(s, 3 * k.IN, 1 * k.IN, 1.43 * k.IN, k.line_h(14, 2), "회전자/\\n고정자 마모", 14)\n'
            'k.add_text(s, 5 * k.IN, 1 * k.IN, 2 * k.IN, k.line_h(14, 2), "회전자/고정자 마모", 14)\n'
            'k.add_text(s, 1 * k.IN, 3 * k.IN, 1.43 * k.IN, k.line_h(14, 3), "유도 정지, 동기식 정지, 직류 가동", 14)')
    code, res, _ = deck_tool(tmp_path / "l", build_py(COVER, body), pages=2)
    assert code == 0 and [b.split("(")[0] for b in res["block"]] == ["긴 낱말: 2장 '회전자/고정자'"], res


@DOCS
def test_deck_measure_empty_card(tmp_path):
    """조각 47(6 · 7바퀴 심사 3명: 단계 카드 '아래 40%가 비어 휑함'): 1.5in 넘는 카드마다 본다(한 줄에서 가장 찬 카드로
    보던 것은 7바퀴 4 · 5장(0.9 · 0.65 · 0.77)을 놓침). 내용이 카드 위 70%에서 끝나고 아래가 0.7in 넘게 비며 위보다
    아래가 0.3in 넘게 더 비면(위로 쏠림) 막는다. 세로 가운데 둔 큰 숫자 카드 · 아래가 조금만 빈 낮은 카드는 괜찮다"""
    four = "\n".join(f"{i}번째 줄 글" for i in range(1, 5))  # 네 줄: 2.4in 카드 위 약 63%에서 끝남(아래 0.9in 빔)
    full = "\n".join(f"{i}번째 줄 글" for i in range(1, 9))
    cards = lambda texts, h=2.4: "".join(
        f'k.card(s, {0.6 + 4.1 * i} * k.IN, 1.6 * k.IN, 3.9 * k.IN, {h} * k.IN)\n'
        f'k.add_text(s, {0.8 + 4.1 * i} * k.IN, 1.8 * k.IN, 3.5 * k.IN, k.line_h(16, {t.count(chr(10)) + 1}), {t!r}, 16)\n'
        for i, t in enumerate(texts))
    short = "\n".join(f"{i}번째 줄 글" for i in range(1, 3))  # 1.6in 카드에 두 줄: 위 60%에서 끝나도 아래 0.65in만 빔
    mid = ('k.card(s, 0.6 * k.IN, 1.6 * k.IN, 5 * k.IN, 4 * k.IN)\n'  # 큰 숫자를 세로 가운데: 위아래가 고르게 빔
           'k.add_text(s, 0.8 * k.IN, 2.9 * k.IN, 4.6 * k.IN, k.line_h(60), "18:00", 60, bold=True)\n')
    code, res, _ = deck_tool(tmp_path / "e", build_py(COVER, cards([four] * 3), cards([four, four, full]), cards([full] * 3),
                                                      cards([short] * 3, 1.6), mid), pages=6)
    got = [w.split("(")[0] for w in res["block"] if w.startswith("빈 카드")]
    assert code == 0 and got == ["빈 카드: 2장", "빈 카드: 3장"], res["block"]
    assert not [w for w in res["warn"] if w.startswith("빈 카드")], res["warn"]


@DOCS
def test_deck_measure_blank_cells(tmp_path):
    """조각 47(7바퀴 심사 2명: 구조 덱 2장 '글 없는 색 블록 약 60개라 3초 안에 읽히지 않음'): 글 없는 색 칸(0.2in 이상 높이 ·
    0.3 ~ 3in 폭, 다른 도형을 품지 않음)이 한 장에 12개 넘으면 막는다. 7바퀴 구조 덱 2장 36개, 기준 덱은 장마다 2개 이하.
    위치 칸(locator, 0.13in)과 글 있는 칩 · 글을 품은 카드는 세지 않는다"""
    grid = "".join(f'k.card(s, {0.6 + 0.75 * (i % 14)} * k.IN, {1.8 + 0.5 * (i // 14)} * k.IN, 0.7 * k.IN, 0.4 * k.IN, '
                   f'fill="3D5A80", line=None)\n' for i in range(28))
    named = "".join(f'k.chips(s, {0.6 + 0.9 * (i % 12)} * k.IN, {1.8 + 0.5 * (i // 12)} * k.IN, ["C{i}"])\n' for i in range(24))
    loc = "k.locator(s, 0.6 * k.IN, 6.6 * k.IN, SEG, 3)\n".replace("SEG", repr([("a", "b", "3D5A80", False)] * 16))
    held = "".join(f'k.card(s, {0.6 + 0.8 * i} * k.IN, 1.8 * k.IN, 0.7 * k.IN, 1 * k.IN, fill="EEF1F5")\n'
                   f'k.add_text(s, {0.6 + 0.8 * i} * k.IN, 2.2 * k.IN, 0.7 * k.IN, k.line_h(12), "칸{i}", 12)\n' for i in range(13))
    # 같은 자리 글상자로 이름을 얹은 칸 · 칸보다 조금 큰 글상자를 세로 가운데 둔 칩은 글 있는 칸(7바퀴 구조 덱 2장 36개 중 10개)
    over = "".join(f'k.card(s, {0.6 + 0.75 * (i % 14)} * k.IN, {1.8 + 0.5 * (i // 14)} * k.IN, 0.7 * k.IN, 0.4 * k.IN, '
                   f'fill="3D5A80", line=None)\n'
                   f'k.add_text(s, {0.6 + 0.75 * (i % 14)} * k.IN, {1.8 + 0.5 * (i // 14)} * k.IN, 0.7 * k.IN, 0.4 * k.IN, '
                   f'"V{i}", 12, color="FFFFFF", align="c", anchor="m")\n' for i in range(28))
    taller = "".join(f'k.card(s, {0.6 + 0.75 * (i % 14)} * k.IN, {1.8 + 0.6 * (i // 14)} * k.IN, 0.7 * k.IN, 0.3 * k.IN, '
                     f'fill="3D5A80", line=None)\n'
                     f'k.add_text(s, {0.6 + 0.75 * (i % 14)} * k.IN, {1.75 + 0.6 * (i // 14)} * k.IN, 0.7 * k.IN, k.line_h(14), '
                     f'"T{i}", 14, color="FFFFFF", align="c", anchor="m")\n' for i in range(14))
    code, res, _ = deck_tool(tmp_path / "b", build_py(COVER, grid, named + loc, held, over, taller), pages=6)
    got = [w.split("(")[0] for w in res["block"] if w.startswith("글 없는 색 칸")]
    assert code == 0 and got == ["글 없는 색 칸: 2장"], res["block"]


@DOCS
def test_deck_code_notes(tmp_path):
    """조각 47: build.py 맨 위 계획(PLAN = ...)이 없으면 '계획 없음', deck_kit에 있는 부품 이름을 build.py가 새로 정의하면
    '부품 다시 만듦: 이름'(장 틀 · 표지 · 꼬리 · 진행 · 주의 · 도식 낱말이 든 이름, kit을 읽고 쓰게). 작은 도우미 이름은 괜찮다"""
    bare = build_py(COVER).replace('PLAN = "[1] 표지"\n', "")
    bare = bare.replace("import deck_kit as k\n", "import deck_kit as k\ndef footer(s): pass\ndef badge(s): pass\n"
                        "def header(s): pass\ndef _rgb(x): pass\ndef rgb(h): pass\n")
    code, res, _ = deck_tool(tmp_path / "b", bare, pages=1)
    notes = [w for w in res["warn"] if w.startswith(("계획 없음", "부품 다시 만듦"))]
    assert code == 0 and res["block"] == [] and [w.split("(")[0] for w in notes] == ["계획 없음", "부품 다시 만듦: badge · footer · header"], res
    code, res, _ = deck_tool(tmp_path / "g", build_py(COVER), pages=1)
    assert not [w for w in res["warn"] if w.startswith(("계획 없음", "부품 다시 만듦"))], res["warn"]


@DOCS
def test_kit_cover_parts(tmp_path):
    """조각 45: 기준 덱의 되풀이 부품. 번호 배지 · 주의 상자(! 원 + 굵은 한 줄 + 설명) · 진행 알약(지금 단계만 채움, 오른쪽 끝
    맞춤) · 셰브론 · 꼬리(출처 왼쪽 · n / 전체 오른쪽). 분위기마다 표지 바탕(dark) · 연한 강조 바탕(soft), 구역 색 GROUPS"""
    sys.path.insert(0, str(REPO / "tools" / "docs"))
    try:
        import deck_kit as k
    finally:
        sys.path.pop(0)
    from pptx import Presentation
    assert all({"dark", "soft", "warn"} <= set(p) for p in k.PALETTES.values()) and len(k.GROUPS) >= 4
    prs = Presentation()
    prs.slide_width, prs.slide_height = k.W, k.H
    s = prs.slides.add_slide(prs.slide_layouts[6])
    b = k.badge(s, k.IN, k.IN, 0.5 * k.IN, "1", "1B2431")
    assert b.text_frame.text == "1" and b.width == b.height == int(0.5 * k.IN)
    a = k.alert(s, k.IN, 2 * k.IN, 8 * k.IN, 1.2 * k.IN, "3시간 이상 걸릴 수 있음", "미리 시작", accent="E8590C", fill="FFF1E8")
    assert [x.text_frame.text for x in a if x.has_text_frame and x.text_frame.text] == ["!", "3시간 이상 걸릴 수 있음", "미리 시작"]
    pills = k.progress(s, k.W - int(0.6 * k.IN), int(0.45 * k.IN), ["01 백업", "02 설정 저장", "03 종료"], 1, on="1B2431")
    assert [p.text_frame.text for p in pills] == ["01 백업", "02 설정 저장", "03 종료"]
    assert pills[-1].left + pills[-1].width == k.W - int(0.6 * k.IN)
    assert str(pills[1].fill.fore_color.rgb) == "1B2431" and str(pills[0].fill.fore_color.rgb) != "1B2431"
    assert k.chevron(s, 5 * k.IN, 4 * k.IN, 0.25 * k.IN, 0.4 * k.IN).width == int(0.25 * k.IN)
    cells = k.position_bar(s, k.IN, 6 * k.IN, 8 * k.IN, [("R", "C85A24"), ("MVT", "C85A24"), ("날짜", "66788A")], {1})
    assert [c.text_frame.text for c in cells] == ["R", "MVT", "날짜"] and cells[-1].left + cells[-1].width <= 9 * k.IN + 2
    assert str(cells[1].fill.fore_color.rgb) == "C85A24" and str(cells[0].fill.fore_color.rgb) != "C85A24"  # 지금 칸만 구역 색
    assert len({c.width for c in cells}) == 1 and all(c.top == 6 * k.IN for c in cells)
    left, right = k.footer(s, "출처: 안내문", 3, 6)
    assert (left.text_frame.text, right.text_frame.text) == ("출처: 안내문", "3 / 6") and right.left > left.left
    body = ('k.badge(s, k.IN, 2 * k.IN, 0.5 * k.IN, "1", "1B2431")\n'
            'k.alert(s, 2 * k.IN, 2 * k.IN, 9 * k.IN, 1.2 * k.IN, "3시간 이상 걸릴 수 있음", "미리 시작")\n'
            'k.progress(s, k.W - int(0.6 * k.IN), int(0.45 * k.IN), ["01 백업", "02 설정 저장"], 0)\n'
            'k.chevron(s, 5 * k.IN, 4.85 * k.IN, 0.25 * k.IN, 0.4 * k.IN)\n'
            'k.card(s, 0.6 * k.IN, 4.6 * k.IN, 12.1 * k.IN, 0.9 * k.IN)\n'
            'k.position_bar(s, 0.6 * k.IN, 6.3 * k.IN, 12.1 * k.IN, [("R", "C85A24"), ("MVT", "C85A24"), ("날짜", "66788A")], {0})\n'
            'k.footer(s, "출처: 안내문", 2, 2)')
    code, res, _ = deck_tool(tmp_path / "c", build_py(COVER, body), pages=2)
    assert code == 0 and res["block"] == [], res


@DOCS
def test_kit_chips_and_parts(tmp_path):
    """덱 품질 규칙 3: 열거 값은 알약 칩(글 폭에 맞춤, 한 줄), 긴 문자열 풀이는 구역 색 토큰(조각마다 색 칸 + 아래 같은
    색 이름표, 이름표가 넓으면 칸을 넓혀 겹치지 않음, 색 없는 조각은 글만). 측정표에 걸리지 않고 글은 text.md에"""
    sys.path.insert(0, str(REPO / "tools" / "docs"))
    try:
        import deck_kit as k
    finally:
        sys.path.pop(0)
    from pptx import Presentation
    from pptx.enum.dml import MSO_FILL
    prs = Presentation()
    prs.slide_width, prs.slide_height = k.W, k.H
    s = prs.slides.add_slide(prs.slide_layouts[6])
    chips = k.chips(s, k.IN, k.IN, ["150W", "100W", "50W"], 14, fill="EEF2F7", color="2F5597")
    assert [c.text_frame.text for c in chips] == ["150W", "100W", "50W"]
    assert chips[0].left + chips[0].width < chips[1].left and chips[2].width < chips[1].width
    assert {str(c.fill.fore_color.rgb) for c in chips} == {"EEF2F7"} and chips[0].top == k.IN
    toks = k.parts(s, k.IN, 3 * k.IN, [("PT", "2F5597", "지점 구분"), ("-", None, ""), ("A5B10", "E8590C", "설비 번호")], 24)
    assert [(t.text_frame.text, lab.text_frame.text if lab else None) for t, lab in toks] == [
        ("PT", "지점 구분"), ("-", None), ("A5B10", "설비 번호")]
    (ch, ch_lab), (dash, _), (num, num_lab) = toks
    assert str(ch.fill.fore_color.rgb) == "2F5597" and str(num.fill.fore_color.rgb) == "E8590C"
    color = lambda shape: str(shape.text_frame.paragraphs[0].runs[0].font.color.rgb)
    assert (color(ch_lab), color(num_lab), color(ch)) == ("2F5597", "E8590C", "FFFFFF")  # 이름표 = 그 조각 색, 조각 글은 흰색
    assert ch_lab.top >= ch.top + ch.height and abs((ch_lab.left + ch_lab.width / 2) - (ch.left + ch.width / 2)) < k.IN * 0.02
    assert ch_lab.left + ch_lab.width <= dash.left and dash.left + dash.width <= num_lab.left  # 넓은 이름표도 겹치지 않음
    assert dash.fill.type != MSO_FILL.SOLID  # 색 없는 조각은 채우지 않음
    body = ('k.chips(s, k.IN, k.IN, ["150W", "100W", "50W"], 14)\n'
            'k.parts(s, k.IN, 3 * k.IN, [("PT", "2F5597", "지점 구분"), ("-", None, ""), ("A5B10", "E8590C", "설비 번호")], 24)')
    code, res, out = deck_tool(tmp_path / "k", build_py(COVER, body), pages=2)
    assert code == 0 and res["block"] == [] and not [w for w in res["warn"] if not w.startswith(("soffice", "휑한", "아래 빈 띠"))], res
    text = (out / "text.md").read_text(encoding="utf-8")
    assert "- 150W" in text and "- A5B10" in text and "- 설비 번호" in text


@DOCS
def test_deck_tool_failures_and_template(tmp_path):
    """조각 27: build.py 오류 · 저장 안 함 · 없음은 ok 거짓 결과(종료 코드 0, 오류 끝 부분). 서식이 있으면 template.json"""
    code, res, _ = deck_tool(tmp_path / "e", ERR_PY)
    assert code == 0 and res["ok"] is False and "ZeroDivisionError" in res["error"] and res["pages"] is None
    code, res, _ = deck_tool(tmp_path / "n", KIT_HEAD)
    assert code == 0 and res["ok"] is False and "저장하지 않았습니다" in res["error"]
    from pptx import Presentation
    buf = io.BytesIO()
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    prs.save(buf)
    code, res, out = deck_tool(tmp_path / "t", None, template=buf.getvalue())
    info = json.loads((out / "template.json").read_text(encoding="utf-8"))
    assert code == 0 and res["ok"] and res["files"] == ["template.json"]
    assert info["slides"] == 1 and info["layouts"][0]["placeholders"][0]["type"] == "CENTER_TITLE"
    assert set(info["colors"]) >= {"dk1", "accent1"} and info["size"] == [prs.slide_width, prs.slide_height]
    use = KIT_HEAD.replace("Presentation()", "Presentation(sys.argv[2])") + (
        "for sid in list(prs.slides._sldIdLst):\n    prs.part.drop_rel(sid.rId)\n    prs.slides._sldIdLst.remove(sid)\n"
        "s = prs.slides.add_slide(prs.slide_layouts[5])\ns.shapes.title.text = '서식 제목'\nprs.save(sys.argv[1])\n")
    code, res, out = deck_tool(tmp_path / "u", use, template=buf.getvalue())
    assert code == 0 and res["ok"] and res["block"] == [] and "- 서식 제목" in (out / "text.md").read_text(encoding="utf-8")
    code, res, _ = deck_tool(tmp_path / "x", None)
    assert res == {"ok": True, "error": None, "pages": None, "files": [], "block": [], "warn": [], "missed": []}
    (tmp_path / "y").mkdir()
    code, res, _ = deck_tool(tmp_path / "y", OK_PY, bwrap="relative/bwrap")
    assert code == 2 and res is None  # bwrap은 절대 경로만


@LINUX
@DOCS
def test_deck_strict_box(tmp_path):
    """조각 27(GPU 서버): 엄격 칸은 네트워크 · 상황판 var · 홈 · 원본 build.py에 못 닿고 환경변수가 비며, 시간 상한이 결과 오류가 된다"""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        pytest.skip("bwrap 없음")
    probe = KIT_HEAD + f"""import os, socket, pathlib
seen = []
try:
    socket.create_connection((".".join(["1"] * 4), 53), timeout=3)  # 공개 DNS 주소(주소 글자를 저장소에 두지 않게)
    seen.append("net")
except OSError:
    pass
for p in ({str(HERE.parent / 'var')!r}, os.path.expanduser("~/.claude"), {str(tmp_path)!r}):
    if os.path.exists(p):
        seen.append(p)
try:
    open("/in/build.py", "a")
    seen.append("in")
except OSError:
    pass
seen += [k for k in os.environ if k not in ("PATH", "HOME", "LANG", "PYTHONPATH", "PWD")]
s = prs.slides.add_slide(prs.slide_layouts[6])
k.add_text(s, k.IN, k.IN, 8 * k.IN, k.line_h(18), " ".join(seen) or "막힘", 18)
prs.save(sys.argv[1])
"""
    code, res, out = deck_tool(tmp_path / "a", probe, bwrap=bwrap)
    assert code == 0 and res["ok"], res
    assert "- 막힘" in (out / "text.md").read_text(encoding="utf-8")
    code, res, _ = deck_tool(tmp_path / "b", "import time\ntime.sleep(300)\n", bwrap=bwrap)
    assert res["ok"] is False and res["error"].startswith("시간 넘김")


@LINUX
@DOCS
def test_deck_link_refused(tmp_path):
    """조각 48: build.py가 deck.pptx를 칸 밖 pptx로 가는 링크(상대 · 절대)로 두면 칸 밖 deck.py가 그 파일을 열어
    장 글 · 장 그림을 이 프로젝트로 옮긴다 -> 링크면 실패. 엄격 칸(bwrap)이 있으면 절대 링크로 한 번 더"""
    from pptx import Presentation
    other = tmp_path / "other.pptx"  # 다른 프로젝트 원본 자리
    Presentation().save(str(other))
    absolute = f"import os, sys\nos.symlink({str(other)!r}, sys.argv[1])\n"
    relative = f"import os, sys\nos.symlink(os.path.relpath({str(other)!r}, os.path.dirname(sys.argv[1])), sys.argv[1])\n"
    runs = [("abs", absolute, None), ("rel", relative, None)]
    if shutil.which("bwrap"):
        runs.append(("box", absolute, shutil.which("bwrap")))
    for name, build, bwrap in runs:
        code, res, out = deck_tool(tmp_path / name, build, bwrap=bwrap)
        assert code == 0 and res["ok"] is False and "링크" in res["error"], (name, res)
        assert not list(out.glob("*.pptx")) and not (out / "text.md").exists(), name


def test_check_deck_and_no_budget(tmp_path):
    """조각 27: 장 글(deck/text.md)도 금칙어 · 자리표시 · 부연 설명을 막고 근거 없는 숫자 · 수식어는 검수 후보로.
    budget 거짓이면 발표 자료 초안의 유형 · 글자 예산은 보지 않는다(> 메모 줄은 여전히 빼고)"""
    w = project_dir(tmp_path, {"a.txt": "예산 1234만 원"}, {"01_a.md": "## 장\n" + "".join(f"- 항목 {i}\n" for i in range(7))
                                                     + "> 참고로 메모\n"})
    assert public_docs.check_deck(w) == {k: [] for k in ("banned", "placeholders", "filler", "numbers", "modifiers")}
    (w / "deck").mkdir()
    (w / "deck" / "text.md").write_text("## 1장\n- 예산 1,234만 원\n- 시너지 {{담당}}\n- 다음과 같다 99\n> 참고로 최초 메모\n",
                                        encoding="utf-8")
    got = public_docs.check_deck(w)
    assert [(k, x["line"], x["item"]) for k in got for x in got[k]] == [
        ("banned", 3, "시너지"), ("placeholders", 3, "{{담당}}"), ("filler", 4, "다음과 같다"), ("numbers", 4, "99"),
        ("modifiers", 5, "최초")]
    assert all(x["file"] == "deck/text.md" for v in got.values() for x in v)
    assert public_docs.check_drafts(w, True)["slides"] and public_docs.check_drafts(w, True, budget=False)["slides"] == []
    assert public_docs.check_drafts(w, True, budget=False)["filler"] == []


def test_check_deck_skips_ordinal_labels(tmp_path):
    """조각 27 실측(12-18): 장 글에서 줄 전체가 두 자리까지의 숫자('- 01' · '- 3')인 장 번호 · 단계 차례 꾸밈은 근거 없음
    후보가 아니다(검수가 장 번호에 인용을 대지 않아 판정 불일치로 한 바퀴 더 돌았다). 글과 같이 있는 숫자 · 세 자리는 그대로 후보"""
    w = project_dir(tmp_path, {"a.txt": "x"}, {"01_a.md": "## 장\n- 항목\n"})
    (w / "deck").mkdir()
    (w / "deck" / "text.md").write_text("## 1장\n- 01\n- 02\n-  7 \n- 04 단계\n- 123\n- 5시간\n", encoding="utf-8")
    assert [(x["line"], x["item"]) for x in public_docs.check_deck(w)["numbers"]] == [(5, "04"), (6, "123"), (7, "5")]


def test_check_deck_skips_page_and_section_numbers(tmp_path):
    """조각 45(12-19 2바퀴 실측): 꼬리 쪽 번호('7 / 8') 줄과 장 머리의 목차 절 번호('01 파일명 구조', toc.md `## 01 ...`)는
    근거 없음 후보가 아니다(검수가 인용을 대지 않아 시도 2 ~ 3번을 더 돌았다). 목차에 없는 번호 · 글 속 분수는 그대로 후보"""
    w = project_dir(tmp_path, {"a.txt": "x"}, {"01_a.md": "## 장\n- 항목\n"})
    (w / "toc.md").write_text("# 제목\n\n## 01 파일명 구조\n- 근거: a\n\n## 02 약어\n", encoding="utf-8")
    (w / "deck").mkdir()
    (w / "deck" / "text.md").write_text("## 2장\n- 01 파일명 구조\n- 7 / 8\n-  2/8 \n- 02 약어\n- 03 없는 절\n- 3 / 4 배분\n",
                                        encoding="utf-8")
    assert [(x["line"], x["item"]) for x in public_docs.check_deck(w)["numbers"]] == [(6, "03"), (7, "3"), (7, "4")]


def test_flow_rule_deck_paths(flow_rules, tmp_path):
    """조각 27: 디자인 차례는 deck/의 코드 · 측정표 · 장 글 · 서식 정보 · 장 그림을 읽고 deck/build.py만 쓴다"""
    w = tmp_path / "pd" / "p"
    for d in ("text", "draft", "deck/pages", "deck/grid"):
        (w / d).mkdir(parents=True)
    for tool, path in (("Read", "deck/build.py"), ("Read", "deck/report.json"), ("Read", "deck/template.json"), ("Read", "deck/deck_kit.py"),
                       ("Read", "deck/text.md"), ("Read", "deck/grid/g-1.png"), ("Read", "deck/pages/p-01.png"),
                       ("Write", "deck/build.py"), ("Edit", "deck/build.py")):
        assert hit(flow_rules, w, tool, path) is None, (tool, path)
    for tool, path in (("Write", "deck/report.json"), ("Write", "deck/deck_kit.py"), ("Write", "deck/text.md"),
                       ("Edit", "deck/pages/p-1.png"), ("Read", "deck/x.py"), ("Read", "deck/pages/a/p-1.png"),
                       ("Write", "deck/build2.py"), ("Read", "deck/old/build.py"), ("Read", "deck/keep/0.py"), ("Edit", "deck/deck_kit.py")):
        assert hit(flow_rules, w, tool, path) == "docs_only", (tool, path)


def deck_job(c, m: dict, key: str):
    return c.app.state.jobs.jobs[m["steps"][key]["job"]]


@ENGINE
@DOCS
def test_slides_design_pass_and_redesign(dc, env):
    """조각 27: 발표 자료는 초안 -> 디자인(코드 · 실행 오류 고치기 · 보고 '끝') -> 검사 -> 검수 -> 최종 승인. 디자인 차례는
    doc_ppt_rules.md · 실행 세션과 다른 디자인 세션 하나. 디자인만 다시(redesign)는 초안 호출 없이 새 바퀴 디자인부터(새 세션)"""
    c = dc
    script = [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": ERR_PY}, "썼습니다"),
              step({"deck/build.py": OK_PY}, "고쳤습니다"), step(answer=DONE), step(answer=QA_OK),
              step({"deck/build.py": OK_PY}, "다시 짰습니다"), step(answer=DONE), step(answer=QA_OK)]
    rid = go(c, env, script, slides=True, max_pages=2)
    assert resume(c, rid, "redesign").status_code == 422  # 목차 승인은 받지 않는다
    m = to_final(c, rid, timeout=180)
    assert (m["status"], m["node"], m["claude_calls"], m["reason"]) == ("waiting", "final_gate", 6, None), m["reason"]
    assert m["ask"]["actions"] == ["redesign"] and m["ask"]["verdict"] == "검수 통과"
    paths = [f["path"] for f in m["ask"]["files"]]
    assert "p.pptx" in paths and all(x in ("p.pptx", "p.pdf", "p.html") or x.startswith("pages/") for x in paths)
    assert ("p.html" in paths) == ("pages/p-1.png" in paths)  # 조각 49: 장 그림이 있으면 HTML도
    assert "report.json" not in paths and "text.md" not in paths
    assert c.get(f"/api/runs/{rid}").json()["run"]["files"] == m["ask"]["files"]  # 카드의 장 그림 · 받기도 마지막 만들기(deck)
    a, d, code, fix, look, q = calls(env)
    for call in (code, fix, look):
        assert Path(argv_of(call, "--append-system-prompt-file")).name == "doc_ppt_rules.md" and argv_of(call, "--tools") == RWE
        assert call["stdin"].startswith("[공공문서 흐름] 디자인 단계")
    assert argv_of(code, "--session-id") not in (None, argv_of(a, "--session-id"))  # 디자인 세션은 따로
    assert argv_of(fix, "--resume") == argv_of(code, "--session-id")  # 실행 오류 고치기는 코드 세션을 이어 씀
    assert argv_of(look, "--resume") is None and argv_of(look, "--session-id") not in (None, argv_of(code, "--session-id"))  # 조각 47: 보기는 새 눈
    assert "PLAN" in code["stdin"] and "deck/deck_kit.py" in code["stdin"] and "- n장: 문제 -> 고칠 방법" in look["stdin"]
    assert (work() / "deck" / "deck_kit.py").read_bytes() == (REPO / "tools" / "docs" / "deck_kit.py").read_bytes()
    assert "분량 2장" in code["stdin"] and "서식이 없습니다" in code["stdin"]
    assert "원문 분량에 맞추고" in a["stdin"]  # 분석 프롬프트: 발표 자료 장 수 · 장 나누기(덱 품질 규칙 1)
    assert "[n] 장 제목" in a["stdin"] and "장 구상([n] 줄)대로" in d["stdin"] and "장 구상([n] 줄)대로" in code["stdin"]  # 조각 46: 장마다 구상 한 줄, 초안 · 디자인은 그대로
    assert "ZeroDivisionError" in fix["stdin"] and "deck/report.json" in look["stdin"] and "deck/text.md" in q["stdin"]
    assert list(m["slots"]) == ["design:1:1:1"] and m["slots"]["design:1:1:1"] != m["session"]
    assert [k for k in m["steps"] if k.startswith(("deck", "code", "fix", "look"))] == [
        "code:1:1:1", "deck:1:1:1:0", "fix:1:1:1:1", "deck:1:1:1:1", "look:1:1:1:1"]
    assert not [k for k in m["steps"] if k.startswith("convert")]  # 발표 자료는 변환 도구를 쓰지 않는다
    deck = work() / "deck"
    report = json.loads((deck / "report.json").read_text(encoding="utf-8"))
    assert report["slides"] == 2 and report["block"] == []
    assert "| 예산 | 1,234만 원 |" in (deck / "text.md").read_text(encoding="utf-8")
    check = json.loads((work() / "check" / "1-1.json").read_text(encoding="utf-8"))
    assert check["blocked"] == [] and check["layout"] == [] and check["pages"] == 2
    assert c.app.state.jobs.jobs[m["steps"]["deck:1:1:1:1"]["job"]].meta["tool"] == "docs_deck"
    assert resume(c, rid, "redesign", "표를 카드로").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", "done", timeout=180)
    assert (m["status"], m["node"], m["claude_calls"]) == ("waiting", "final_gate", 9), m["reason"]
    code2 = calls(env)[6]
    assert "표를 카드로" in code2["stdin"] and "디자인만 다시 짜기로" in code2["stdin"] and "바퀴 2" in code2["stdin"]
    assert argv_of(code2, "--session-id") not in (None, argv_of(code, "--session-id"))  # 디자인 시도마다 새 세션
    assert Path(argv_of(code2, "--append-system-prompt-file")).name == "doc_ppt_rules.md"  # 초안 호출 없음
    assert (work() / "check" / "2-1.json").exists() and (work() / "qa" / "2-1.json").exists()
    last = m["ask"]["files"]
    assert c.get(f"/api/runs/{rid}").json()["run"]["files"] == last != []  # 디자인만 다시 짠 뒤 새 판
    assert {f["job"] for f in last} == {m["steps"][[k for k in m["steps"] if k.startswith("deck:")][-1]]["job"]}
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    assert c.get(f"/api/runs/{rid}").json()["run"]["files"] == last  # 최종 승인 뒤에도


def ver_of(c, rid: str) -> tuple:
    r = c.get(f"/api/runs/{rid}").json()["run"]
    return r["status"], [(v["v"], v["note"]) for v in r["versions"]], r["version"], r["reopen"], {f["job"] for f in r["files"]}


@ENGINE
@DOCS
def test_versions_and_edit_after_done(dc, env):
    """조각 71: 완성 뒤 수정 요청 -> 새 버전(말한 것만 고치는 프롬프트) · 지난 버전을 골라 승인 · 요청하면 그때의 코드 · 초안 · 요청 글로 되돌림 ·
    고치다 취소하면 완성으로 · 지난 버전은 그대로 남음"""
    c, py = dc, lambda x: OK_PY + f"# {x}\n"
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": py("하나")}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    to_final(c, rid, timeout=180)
    assert ver_of(c, rid)[:4] == ("waiting", [(1, "")], 1, False)
    assert resume(c, rid, "approve", version=1).status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    first = ver_of(c, rid)
    assert first[:4] == ("done", [(1, "")], 1, True)
    assert resume(c, rid, "approve").status_code == 409 and resume(c, rid, "redesign", version=7).status_code == 409
    assert resume(c, rid, "redesign", "대외비 자료를 넣어").status_code == 422 and meta(c, rid)["status"] == "done"
    more = {"draft/01_개요.md": GOOD["draft/01_개요.md"] + "- 덧붙임\n"}
    set_ctl(env, script=[step({"deck/build.py": py("둘")} | more), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "표를 파랗게").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert (m["status"], m["node"]) == ("waiting", "final_gate"), m["reason"]
    code, look, _ = calls(env)[-3:]
    assert "의견에 적힌 것만 고치고" in code["stdin"] and "표를 파랗게" in code["stdin"] and "요청: 표를 파랗게" in look["stdin"]
    two = ver_of(c, rid)
    assert two[:4] == ("waiting", [(1, ""), (2, "표를 파랗게")], 2, False) and two[4] != first[4]
    assert "덧붙임" in (work() / "draft" / "01_개요.md").read_text(encoding="utf-8")
    # 지난 버전으로 되돌려 요청: 코드 · 요청 글이 1판, 새 버전은 3
    set_ctl(env, script=[step({}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "제목을 크게", version=1).status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert m["node"] == "final_gate" and (work() / "deck" / "build.py").read_text(encoding="utf-8") == py("하나"), m["reason"]
    said = (work() / "text" / public_docs.REQ).read_text(encoding="utf-8")
    assert "제목을 크게" in said and "표를 파랗게" not in said and "버전 1으로 되돌린" in calls(env)[-3]["stdin"]
    assert "덧붙임" not in (work() / "draft" / "01_개요.md").read_text(encoding="utf-8")
    assert ver_of(c, rid)[1:3] == ([(1, ""), (2, "표를 파랗게"), (3, "제목을 크게")], 3)
    # 지난 버전으로 승인: 화면 산출물도 그 버전
    assert resume(c, rid, "approve", version=2).status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    now = ver_of(c, rid)
    assert now[2] == 2 and now[4] == two[4] and (work() / "deck" / "build.py").read_text(encoding="utf-8") == py("둘")
    # 더 고치다 취소: 지난 버전에서 시작했어도 완성한 버전 2로, 글 · 코드도
    set_ctl(env, script=[step({"deck/build.py": py("넷")})], script_from=len(calls(env)), mode="hang")
    assert resume(c, rid, "redesign", "그만둘 요청", version=1).status_code == 202
    wait_for(lambda: meta(c, rid)["node"] == "design" or meta(c, rid)["status"] != "running", 30, "디자인 시작")
    c.post(f"/api/runs/{rid}/cancel", headers=ORIGIN)
    assert wait_run(c, rid, "done", "cancelled", "failed", "waiting", timeout=180)["status"] == "done"
    assert ver_of(c, rid) == now and (work() / "deck" / "build.py").read_text(encoding="utf-8") == py("둘")
    assert "그만둘 요청" not in (work() / "text" / public_docs.REQ).read_text(encoding="utf-8")
    # 취소한 뒤에도 다시 요청된다(남은 단계가 섞이지 않음)
    set_ctl(env, script=[step({"deck/build.py": py("다섯")}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)), mode="ok")
    assert resume(c, rid, "redesign", "다시").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert (m["status"], m["node"]) == ("waiting", "final_gate"), m["reason"]
    assert [v for v, _ in ver_of(c, rid)[1]] == [1, 2, 3, 5] and "버전 2으로 되돌린" in calls(env)[-3]["stdin"]
    # 만들지 못한 판: 앞 버전을 이번 결과로 보이지 않고, 앞 버전을 고르면 그 코드로 되돌린다
    set_ctl(env, script=[step({"deck/build.py": ERR_PY})], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "망가질 요청").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=240)
    bad = ver_of(c, rid)
    assert (m["status"], m["node"]) == ("waiting", "final_gate") and bad[1][-1][0] == bad[2] == m["version"] > 5 and not bad[4], m["reason"]
    assert resume(c, rid, "approve", version=5).status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    assert ver_of(c, rid)[2] == 5 and (work() / "deck" / "build.py").read_text(encoding="utf-8") == py("다섯")


@ENGINE
@DOCS
def test_edit_after_done_survives_failure(dc, env, monkeypatch):
    """조각 71: 요청을 그래프에 넣기 전에 끊기면 [이어 하기]가 그 요청으로 잇는다(말없이 완성으로 끝나지 않음). 초안 승인 대기에서
    취소해도 완성본으로 돌아가고 빈 초안도 그대로 보관된다. 되돌린 뒤 막힌 요청이 승인을 막지 않는다"""
    c = dc
    good = GOOD | {"draft/02_뺀절.md": ""}
    rid = go(c, env, [step({"toc.md": TOC}), step(good), step(answer=QA_OK)])
    to_final(c, rid)
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    draft = (work() / "draft" / "01_개요.md").read_text(encoding="utf-8")
    real = flows.load_graph
    monkeypatch.setattr(flows, "load_graph", lambda path: 1 / 0)
    assert resume(c, rid, "reject", "표 하나 더").status_code == 202
    m = wait_run(c, rid, "failed", "done")
    assert m["status"] == "failed" and m["resumable"] and m["pending"]["feedback"] == "표 하나 더"
    monkeypatch.setattr(flows, "load_graph", real)
    set_ctl(env, script=[step({"draft/01_개요.md": GOOD["draft/01_개요.md"] + "- 새 줄\n"}), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "continue").status_code == 202
    m = wait_run(c, rid, "waiting", "done", "failed")
    assert (m["status"], m["node"], m["pending"]) == ("waiting", "draft_gate", None) and "표 하나 더" in calls(env)[-1]["stdin"], m["reason"]
    assert c.get(f"/api/runs/{rid}").json()["run"]["again"] is True
    assert (work() / "draft" / "01_개요.md").read_text(encoding="utf-8") != draft
    assert c.post(f"/api/runs/{rid}/cancel", headers=ORIGIN).status_code == 202
    assert ver_of(c, rid)[:4] == ("done", [(1, "")], 1, True) and (work() / "draft" / "01_개요.md").read_text(encoding="utf-8") == draft
    assert (work() / "draft" / "02_뺀절.md").is_file()
    # 두 번째 판까지 간 뒤 1판을 골라 막히는 말을 보내도 '고친 초안' 막음이 생기지 않는다
    set_ctl(env, script=[step(good), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "reject", "다시").status_code == 202 and wait_run(c, rid, "waiting", "failed")["node"] == "draft_gate"
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "waiting", "failed")["node"] == "final_gate"
    assert resume(c, rid, "reject", "대외비", version=1).status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert m["node"] == "final_gate" and "hold" not in m["ask"] and "표지 낱말" in m["ask"]["note"]


@ENGINE
@DOCS
def test_versions_legacy_and_doc(dc, env):
    """조각 71: 보관을 넣기 전에 끝난 실행은 마지막 결과만 수정 요청(지난 것은 보기 · 받기만). 문서는 초안부터. 같은 프로젝트로 나중에 시작한
    작업이 있으면 받지 않는다. 고친 초안이 남아 있으면 다른 버전으로 넘어가지 않는다"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK), step(GOOD), step(answer=QA_OK)])
    to_final(c, rid)
    redraft(c, rid, "짧게")
    assert ver_of(c, rid)[1:3] == ([(1, ""), (2, "짧게")], 2)
    meta(c, rid)["ask"]["hold"] = public_docs.HOLD
    assert resume(c, rid, "reject", "x", version=1).status_code == 409
    del meta(c, rid)["ask"]["hold"]
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    shutil.rmtree(keep(env) / "versions")  # 옛 실행 꼴
    meta(c, rid).pop("version")
    assert ver_of(c, rid)[:4] == ("done", [(1, ""), (2, "")], 2, True)
    assert resume(c, rid, "redesign", "x").status_code == 409  # 문서에는 디자인만 다시가 없음
    r = resume(c, rid, "reject", "x", version=1)
    assert r.status_code == 409 and "보기와 받기만" in r.json()["detail"]
    set_ctl(env, script=[step(GOOD), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "reject", "표 하나 더").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=90)
    assert (m["status"], m["node"]) == ("waiting", "draft_gate"), m["reason"]
    assert "표 하나 더" in calls(env)[-1]["stdin"] and ver_of(c, rid)[1:3] == ([(1, ""), (2, "짧게")], 2)  # 이제 보관됨
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "waiting", "failed", timeout=90)["node"] == "final_gate"
    assert ver_of(c, rid)[1:3] == ([(1, ""), (2, "짧게"), (3, "표 하나 더")], 3)
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    go(c, env, [step({"toc.md": TOC})])
    assert ver_of(c, rid)[3] is False and resume(c, rid, "reject", "늦음").status_code == 409


@ENGINE
@DOCS
def test_slides_look_hands_on_and_reverts(dc, env):
    """조각 47: 보기마다 새 세션이 앞 보기가 고친 목록을 받는다. 마지막 만들기의 막는 것이 가장 나은 판보다 늘면 그 판의
    build.py로 되돌려 한 번 더 만든다(Claude 호출 없음)"""
    c = dc
    OK_PY = build_py('k.cover(s, "시험 발표")', TABLE)  # 조각 70: 작성창의 팀 · 작성자가 만들기까지 가서 cover()가 넣음
    script = [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": OK_PY}, "썼습니다"),
              step({"deck/build.py": OVER_PY}, "- 2장: 표가 작음 -> 글로 풀어 씀\n고쳤습니다"), step(answer=DONE), step(answer=QA_OK)]
    rid = go(c, env, script, slides=True, max_pages=2, team="안전 3팀", author="아무개")
    m = to_final(c, rid, timeout=180)
    assert (m["status"], m["node"], m["claude_calls"], m["reason"]) == ("waiting", "final_gate", 6, None), m["reason"]
    assert [k for k in m["steps"] if k.startswith(("deck", "look"))] == [
        "deck:1:1:1:0", "look:1:1:1:1", "deck:1:1:1:1", "look:1:1:1:2", "deck:1:1:1:2"]
    a, d, code, look1, look2, q = calls(env)
    ids = [argv_of(x, "--session-id") for x in (code, look1, look2)]
    assert None not in ids and len(set(ids)) == 3 and argv_of(look2, "--resume") is None
    assert "- 2장: 표가 작음 -> 글로 풀어 씀" in look2["stdin"] and "글로 풀어 씀" not in look1["stdin"]
    assert (work() / "deck" / "build.py").read_text(encoding="utf-8") == OK_PY  # 넘친 판에서 되돌림
    assert json.loads((work() / "deck" / "report.json").read_text(encoding="utf-8"))["block"] == []
    made = json.loads((deck_job(c, m, "deck:1:1:1:2").dir / "job.json").read_text(encoding="utf-8"))
    assert {k: made[k] for k in ("logo", "team", "author")} == {"logo": False, "team": "안전 3팀", "author": "아무개"}


@ENGINE
@DOCS
def test_slides_memo_fix_before_design(dc, env):
    """조각 77 · 47: 초안에 발표 메모(> 줄)가 있으면 디자인 전에 초안 세션이 한 번 고친다(할 일은 장 글로, 배경은 지움).
    고친 뒤에는 그대로 디자인으로"""
    c = dc
    memo = {"draft/01_개요.md": "## 개요\n\n- 예산은 1,234만 원이다\n> 용량이 부족하면 추가 드라이브를 신청\n"}
    script = [step({"toc.md": TOC}), step(memo), step(GOOD, "고쳤습니다"), step({"deck/build.py": OK_PY}), step(answer=DONE),
              step(answer=QA_OK)]
    rid = go(c, env, script, slides=True)
    m = to_final(c, rid, timeout=180)
    assert (m["status"], m["node"], m["claude_calls"], m["attempt"]) == ("waiting", "final_gate", 6, 1), m["reason"]
    got = calls(env)
    assert [Path(argv_of(x, "--append-system-prompt-file")).name for x in got] == [
        "doc_common_rules.md", "doc_common_rules.md", "doc_common_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md", "doc_qa.md"]
    assert "용량이 부족하면 추가 드라이브를 신청" in got[2]["stdin"] and "장 글" in got[2]["stdin"]
    assert "memo:1:1" in m["steps"]


def test_slides_pair_fix_before_design(dc, env):
    """조각 47(11 · 12바퀴 심사 3명: 초안 한 줄 '**위험** … · **소요 시간** …'을 디자인이 한 띠에 섞음): 글머리 한 줄에 굵은 이름표
    둘(앞 갈래 낱말 3개 넘음)이면 디자인 전에 초안 세션이 한 번 고친다. 범례('**1** 가동 · **0** 정지')는 걸지 않음"""
    c = dc
    pair = {"draft/01_개요.md": "## 개요\n\n- **위험** 지운 자료는 다시 살릴 수 없음 · **소요 시간** 옮기는 데 오래 걸릴 수 있음\n"
                                "- **1** 가동 · **0** 정지\n"}
    script = [step({"toc.md": TOC}), step(pair), step(GOOD, "고쳤습니다"), step({"deck/build.py": OK_PY}), step(answer=DONE),
              step(answer=QA_OK)]
    rid = go(c, env, script, slides=True)
    m = to_final(c, rid, timeout=180)
    assert (m["status"], m["node"], m["claude_calls"], m["attempt"]) == ("waiting", "final_gate", 6, 1), m["reason"]
    got = calls(env)
    assert "**위험** 지운 자료" in got[2]["stdin"] and "한 줄에 한 가지" in got[2]["stdin"] and "가동" not in got[2]["stdin"]
    assert "pair:1:1" in m["steps"] and "memo:1:1" not in m["steps"]


def test_slides_layout_and_content_branches(dc, env):
    """조각 27 고리: 레이아웃 결함만이면 초안은 그대로 디자인만 새 세션으로(2번까지), 그래도 막히면 초안으로. 장 글의 금칙어
    (내용 결함)는 디자인을 다시 짜지 않고 초안으로"""
    c = dc
    script = [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": OVER_PY}), step(answer=DONE),
              step({"deck/build.py": OVER_PY}), step(answer=DONE),  # 디자인 2: 그래도 넘침
              step(GOOD), step({"deck/build.py": WORD_PY}), step(answer=DONE),  # 초안 2 -> 장 글에 금칙어
              step(GOOD), step({"deck/build.py": OK_PY}), step(answer=DONE), step(answer=QA_OK)]
    rid = go(c, env, script, slides=True)
    m = to_final(c, rid, timeout=240)
    assert (m["status"], m["node"], m["attempt"], m["claude_calls"]) == ("waiting", "final_gate", 3, 13), m["reason"]
    got = calls(env)
    tools = [Path(argv_of(x, "--append-system-prompt-file")).name for x in got]
    assert tools == ["doc_common_rules.md", "doc_common_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md", "doc_common_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md",
                     "doc_common_rules.md", "doc_ppt_rules.md", "doc_ppt_rules.md", "doc_qa.md"]
    assert "측정에 막혔습니다" in got[4]["stdin"] and "넘침" in got[4]["stdin"] and "디자인 2/2" in got[4]["stdin"]
    assert argv_of(got[4], "--session-id") not in (None, argv_of(got[2], "--session-id"))
    assert "장 수 · 글 양을 줄이세요" in got[6]["stdin"]  # 디자인 2번 뒤 초안으로
    assert "금칙어" in got[9]["stdin"] and "측정" not in got[9]["stdin"]  # 장 글 금칙어 -> 바로 초안(디자인 다시 아님)
    assert set(m["slots"]) == {"design:1:1:1", "design:1:1:2", "design:1:2:1", "design:1:3:1"}


# 조각 41: 사용자요청 한 파일 · 목차 · 초안 직접 고치기 ------------------------------------------------------------
def test_request_note_file(tmp_path):
    """text/사용자요청.txt: 블록 덧붙이기 · 같은 열쇠는 한 번 · 옛 _요청 · _의견은 첫 블록으로 옮기고 지움 · 블록 상한 ·
    직접 고침 블록 바꿔 쓰기 · 지우기 · 사람이 친 말만(머리 · 고친 줄의 Claude 글이 원문 근거로 새지 않게)"""
    w = tmp_path / "w"
    (w / "text").mkdir(parents=True)
    (w / "text" / "_요청.txt").write_text("옛 요청", encoding="utf-8")
    (w / "text" / "_의견.txt").write_text("옛 의견\n", encoding="utf-8")
    public_docs.add_note(w, "요청 · 작업 abcd1234", "새 요청", key="요청 · 작업 abcd1234")
    public_docs.add_note(w, "요청 · 작업 abcd1234", "다시", key="요청 · 작업 abcd1234")
    public_docs.add_note(w, "의견 1 · 작업 abcd1234 · 목차 거부", "가" * 30000)
    text = (w / "text" / "사용자요청.txt").read_text(encoding="utf-8")
    assert re.findall(r"^## (.+?) \(\d\d-\d\d \d\d:\d\d\)$", text, re.M) == [
        "앞 요청 · 의견(옛 파일)", "요청 · 작업 abcd1234", "의견 1 · 작업 abcd1234 · 목차 거부"]
    assert "옛 요청" in text and "옛 의견" in text and "새 요청" in text and "\n다시" not in text
    assert not (w / "text" / "_요청.txt").exists() and not (w / "text" / "_의견.txt").exists()
    assert len(text.encode()) < public_docs.NOTE_MAX + 1000 and text.rstrip().endswith("(잘림)")
    head = "직접 고침 1 · toc.md · 작업 abcd1234"
    public_docs.set_note(w, head, "+ 첫 글")
    public_docs.set_note(w, "직접 고침 1 · draft/01_개요.md · 작업 abcd1234", "+ 초안 글")
    public_docs.set_note(w, head, "+ 바꾼 글")  # 같은 머리는 그 자리에서 바꿔 쓴다
    heads = re.findall(r"^## (.+?) \(", (w / "text" / "사용자요청.txt").read_text(encoding="utf-8"), re.M)
    assert heads[-2:] == [head, "직접 고침 1 · draft/01_개요.md · 작업 abcd1234"]
    text = (w / "text" / "사용자요청.txt").read_text(encoding="utf-8")
    assert "+ 바꾼 글" in text and "+ 첫 글" not in text
    public_docs.set_note(w, head, None)  # 처음 글로 되돌리면 블록째 지움
    assert head not in (w / "text" / "사용자요청.txt").read_text(encoding="utf-8")
    added = public_docs.added
    assert added("a\nb\n\n", "a\nc\n## 절\n") == "+ c\n+ ## 절\n(지운 줄 1개)"
    assert added("- 5장 · 7장 중 무엇\n", "- 5장 · 7장 중 무엇\n  - 답: 5장\n") == "+ - 답: 5장"  # 추가 요청의 답은 있던 말이어도 통째로(조각 65)
    assert added("a\nb", "a") == "(지운 줄 1개)" and added("a", "a\n\nb") == "+ b" and added("a\n", "\na") == "(빈 줄만 바뀜)"
    assert added("- 예산 52억 원 투입\n", "- 예산 52억 원 투입함\n") == "~ 투입함"  # 고친 줄은 새로 친 말만(52는 Claude 글)
    assert added("- 예산 52억 원\n- 끝 줄\n", "- 예산 53억 원\n- 끝 줄\n") == "~ 53억"
    assert added("가 나 다\n", "가 다\n") == "(말만 지운 줄 1개)"
    assert added("- 착수는 12월이다\n", "- 착수는 2027년 1월이다\n") == "~ 2027년 · 1월이다"  # 낱말 한가운데를 지운 것도 친 말
    assert added("첫째 줄 1\n둘째 줄 2\n셋째 줄 3\n", "셋째 줄 3\n첫째 줄 1\n둘째 줄 2\n") == "(옮긴 줄 1개)"
    # Claude 글(처음 글 · 다른 파일)에 이미 있는 낱말은 친 말이 아니다. 옮기며 고친 줄 · 다른 파일에서 옮긴 줄 · 크게 늘린 줄
    assert added("- 국내 최초 120억 시설\n- b\n- c\n", "- b\n- c\n- 국내 최초 120억 시설 완료\n") == "~ 완료\n(지운 줄 1개)"
    assert added("- a\n", "- a\n- 국내 유일 3천억 원\n", also="## 02\n- 국내 유일 3천억 원\n") == "(옮긴 줄 1개)"
    assert added("- 매출 35억\n", "- 2027년 목표 매출 35억 원\n") == "~ 2027년 · 목표 · 원"
    assert added("- 매출 35억\n", "- 2027년 목표 매출 35억 원 달성(정부 지원 포함)\n") == (
        "~ 2027년 · 목표 · 원 · 달성(정부 · 지원 · 포함)\n(지운 줄 1개)")  # 비슷하지 않은 새 줄도 Claude 낱말(35억)은 뺌
    assert added("- 착수 12월\n", "- 착수 35억 12월\n", also="- 35억\n") == "(옮긴 줄 1개)"  # 있던 말로만 고친 줄
    src = public_docs.corpus(w)
    assert src.count("옛 요청") == 1 and "+ 초안 글" in src  # 원문 모음에 든다(사람이 친 글 = 근거)
    assert "abcd1234" not in src and not re.search(r"\d\d-\d\d \d\d:\d\d", src)  # 블록 머리(시각 · 실행 id)는 빼고
    public_docs.set_note(w, "직접 고침 2 · toc.md · 작업 abcd1234", added("a\nb\nc\n", "a\n"))
    assert "(지운 줄 2개)" in (w / "text" / "사용자요청.txt").read_text(encoding="utf-8")
    assert "2" not in public_docs.numbers(public_docs.corpus(w))  # 수만 적는 줄도 빼고


@ENGINE
def test_edit_toc(dc, env):
    """목차 승인 대기에서 toc.md를 고치면 파일 · 승인 상자 글 · 사용자요청 '직접 고침 1' 블록(같은 승인 대기의 저장은 한 블록,
    처음 글로 되돌리면 블록 없음), [승인]하면 고친 목차로 초안. 보기는 x-sha, 저장은 그 sha가 맞을 때만.
    거절: 다른 단계 파일 · 경로 밖 · 없는 파일 · 표지 낱말 · 너무 김 · sha 다름 · 도는 중 · 다른 단계"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK)])
    assert meta(c, rid)["node"] == "toc_gate"
    r = c.get("/api/docs/p/view/toc.md")
    assert r.text == TOC and r.headers["x-sha"] == hashlib.sha256(TOC.encode()).hexdigest()
    head = f"직접 고침 1 · toc.md · 작업 {rid[:8]}"
    meta(c, rid)["ask"]["warn"] = [{"part": "toc.md", "word": "대외비"}, {"part": "toc.md:3", "word": "대외비"},
                                   {"part": "draft/01_개요.md:1", "word": "대외비"}]
    first = TOC.replace("## 요구 항목", "## 02 일정\n\n## 요구 항목")
    r = edit(c, "toc.md", first)
    assert r.status_code == 200 and r.json() == {"ok": True, "sha": hashlib.sha256(first.encode()).hexdigest()}
    assert [w["part"] for w in meta(c, rid)["ask"]["warn"]] == ["draft/01_개요.md:1"]  # 목차 경고는 뺌(파일 단위 포함)
    new = TOC.replace("## 요구 항목", "## 02 일정\n- 착수 12월\n\n## 요구 항목")
    assert edit(c, "toc.md", new).status_code == 200  # 같은 승인 대기의 두 번째 저장: 블록 하나, 처음 글과의 차이
    m = meta(c, rid)
    assert (work() / "toc.md").read_text(encoding="utf-8") == new and m["ask"]["md"] == new and m["status"] == "waiting"
    assert [b for b in blocks() if b[0].startswith("직접 고침")] == [(head, "+ ## 02 일정\n+ - 착수 12월")]
    n = len(blocks())
    assert edit(c, "toc.md", new).status_code == 200 and len(blocks()) == n  # 같은 글이면 그대로
    big = "가" * 200_001  # 60만 자 안이지만 60만 바이트 넘음
    for rel, text, code in (("draft/01_개요.md", "x", 404), ("text/계획.txt.txt", "x", 404), ("check/1-1.json", "{}", 404),
                            ("..%2Ftoc.md", "x", 404), ("toc.md", "대외비 표시 문서", 422), ("toc.md", "a" * 600_001, 422),
                            ("toc.md", big, 422)):
        r = edit(c, rel, text)
        assert r.status_code == code and "aaaaaaaa" not in r.text and "가가가가" not in r.text, (rel, r.status_code, r.text[:200])
    r = edit(c, "toc.md", "## 다른 목차\n", sha=hashlib.sha256(TOC.encode()).hexdigest())  # 그사이 바뀐 파일: 덮어쓰지 않음
    assert r.status_code == 412 and "바뀌어" in r.json()["detail"]
    assert (work() / "toc.md").read_text(encoding="utf-8") == new and len(blocks()) == n
    assert edit(c, "toc.md", "x", project="없는것").status_code == 404
    assert edit(c, "toc.md", TOC).status_code == 200  # 처음 글로 되돌림: 블록도 없음
    assert not [b for b in blocks() if b[0].startswith("직접 고침")]
    assert edit(c, "toc.md", new).status_code == 200
    m = to_final(c, rid)
    assert m["node"] == "final_gate" and (work() / "toc.md").read_text(encoding="utf-8") == new
    (work() / "summary.md").write_text("## 요청\n", encoding="utf-8")
    r = edit(c, "summary.md", "## 요청\n- 글\n")  # 최종 승인 대기에서는 요약을 고치지 않는다
    assert r.status_code == 409 and "요약 승인 대기" in r.json()["detail"]
    runs_of(c).runs[rid].meta["status"] = "running"
    assert edit(c, "draft/01_개요.md", "## 개요\n").status_code == 409  # 도는 중
    runs_of(c).runs[rid].meta["status"] = "waiting"
    (work() / "draft" / "02_큼.md").write_bytes(b"a" * (public_docs.EDIT_MAX + 1))  # 고칠 수 있는 크기를 넘으면 sha를 주지 않는다
    r = c.get("/api/docs/p/view/draft/02_큼.md")
    assert r.status_code == 200 and "x-sha" not in r.headers
    assert edit(c, "draft/02_큼.md", "## 큼\n").status_code == 412


@ENGINE
def test_edit_base_per_version(dc, env):
    """직접 고침의 처음 글은 Claude가 만든 판마다(목차: 시도, 초안: 검사 때 다이제스트 built). 고쳤다 되돌린 뒤 다음 시도,
    다시 묻기(의견 표지 낱말)에서도 Claude 글이 사람 글로 새지 않고, 같은 판이면 같은 블록. built가 없는 옛 최종 승인 대기는 409"""
    c = dc
    toc2 = TOC + "\n## 03 사업비 35억 원 국내 최초\n"
    rid = go(c, env, [step({"toc.md": TOC}), step({"toc.md": toc2}), step(GOOD), step(answer=QA_OK)])
    mine = lambda: [b for b in blocks() if b[0].startswith("직접 고침")]  # noqa: E731
    assert edit(c, "toc.md", TOC + "- 사람 줄 A\n").status_code == 200 and edit(c, "toc.md", TOC).status_code == 200
    assert not mine()  # 고쳤다 되돌림
    assert resume(c, rid, "reject", "목차 다시").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["ask"]["attempt"]) == ("toc_gate", 2)
    assert edit(c, "toc.md", toc2 + "- 사람 줄 B\n").status_code == 200
    head = f"직접 고침 2 · toc.md · 작업 {rid[:8]}"
    assert mine() == [(head, "+ - 사람 줄 B")]  # Claude가 다시 쓴 '35억 · 최초'는 블록에 없다
    assert resume(c, rid, "reject", "대외비 빼 줘").status_code == 202  # 다시 묻기: 같은 판
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["node"], m["ask"]["attempt"]) == ("toc_gate", 2)
    assert edit(c, "toc.md", toc2 + "- 사람 줄 B\n- 사람 줄 C\n").status_code == 200
    assert mine() == [(head, "+ - 사람 줄 B\n+ - 사람 줄 C")]  # 같은 블록
    assert edit(c, "toc.md", toc2).status_code == 200 and not mine()  # 그 판의 처음 글로 되돌리면 블록 없음
    m = to_final(c, rid)
    assert m["node"] == "final_gate" and isinstance(m["ask"]["built"], str)
    rel, body = next(iter(GOOD.items()))
    assert edit(c, rel, body.replace("1,234만 원", "1,500만 원")).status_code == 200
    assert mine() == [(f"직접 고침 3 · {rel} · 작업 {rid[:8]}", "~ 1,500만")]
    assert resume(c, rid, "reject", "대외비 빼 줘").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert m["node"] == "final_gate" and m["ask"]["hold"] == public_docs.HOLD  # 다시 물어도 hold
    assert edit(c, rel, body).status_code == 200 and not mine() and "hold" not in meta(c, rid)["ask"]
    meta(c, rid)["ask"].pop("built")  # 배포 전에 걸린 최종 승인 대기
    r = edit(c, rel, body + "- 사람 줄\n")
    assert r.status_code == 409 and "[수정 요청]" in r.json()["detail"]
    assert (work() / rel).read_text(encoding="utf-8") == body


@ENGINE
def test_edit_draft_rebuild_doc(dc, env):
    """최종 승인 대기에서 초안을 고치면 승인 상자에 hold · rebuild, [승인]은 409, 처음 글로 되돌리면 둘 다 빠짐.
    hold는 최종 승인 마디가 초안 다이제스트로 정하므로 다시 물어도(의견 표지 낱말 -> again) 남는다.
    고친 뒤의 [수정 요청]은 새 바퀴의 검사 · 변환부터(문서: Claude 없이 변환 + 검수 1번), 사람이 고친 초안 그대로.
    다음 승인 대기에서 고치면 '직접 고침 2'"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK), step(answer=QA_OK)])
    m = to_final(c, rid)
    assert (m["node"], m["claude_calls"]) == ("final_gate", 3) and "hold" not in m["ask"]
    assert resume(c, rid, "rebuild").status_code == 422  # 고치기 전에는 받지 않는다
    rel, old = "draft/01_개요.md", GOOD["draft/01_개요.md"]
    new = old + "- 참여 인력은 12명이다\n"
    assert edit(c, rel, new).status_code == 200
    m = meta(c, rid)
    assert "rebuild" in m["ask"]["actions"] and m["ask"]["hold"] == public_docs.HOLD and m["status"] == "waiting"
    assert blocks()[-1] == (f"직접 고침 1 · {rel} · 작업 {rid[:8]}", "+ - 참여 인력은 12명이다")
    r = resume(c, rid, "approve")
    assert r.status_code == 409 and r.json()["detail"] == m["ask"]["hold"]
    assert edit(c, rel, old).status_code == 200  # 되돌리면 hold · rebuild도 빠짐
    m = meta(c, rid)
    assert "hold" not in m["ask"] and "rebuild" not in (m["ask"].get("actions") or [])
    assert not [b for b in blocks() if b[0].startswith("직접 고침")]
    assert edit(c, rel, new).status_code == 200
    assert resume(c, rid, "rebuild", "대외비 내용은 빼 줘").status_code == 202  # 의견에 표지 낱말 -> 다시 묻는다
    m = wait_run(c, rid, "waiting", "failed")
    assert m["node"] == "final_gate" and "표지 낱말" in m["ask"]["note"]
    assert m["ask"]["hold"] == public_docs.HOLD and "rebuild" in m["ask"]["actions"]  # 마디가 다시 물어도 hold가 남는다
    assert resume(c, rid, "approve").status_code == 409
    assert resume(c, rid, "rebuild").status_code == 202
    m = wait_run(c, rid, "waiting", "failed")
    assert (m["status"], m["node"]) == ("waiting", "final_gate")
    assert m["claude_calls"] == 4 and calls(env)[-1]["stdin"].startswith("[공공문서 흐름] 검수 단계(바퀴 2")
    assert "convert:2:1" in m["steps"] and "draft:2:1" not in m["steps"] and "hold" not in m["ask"]
    assert (work() / "draft" / "01_개요.md").read_text(encoding="utf-8") == new
    assert edit(c, rel, new + "- 끝\n").status_code == 200  # 다음 승인 대기: 새 블록
    assert blocks()[-1] == (f"직접 고침 2 · {rel} · 작업 {rid[:8]}", "+ - 끝")
    assert edit(c, rel, new).status_code == 200 and "hold" not in meta(c, rid)["ask"]
    # 조각 77: 표지(목차의 제목 · 부제) · 절 이름도 여기서 고치고, 만든 것과 달라지면 hold
    toc = (work() / "toc.md").read_text(encoding="utf-8")
    assert edit(c, "toc.md", "# 새 표지\n" + toc).status_code == 200 and meta(c, rid)["ask"]["hold"] == public_docs.HOLD
    assert resume(c, rid, "approve").status_code == 409
    assert edit(c, "toc.md", toc).status_code == 200 and "hold" not in meta(c, rid)["ask"]
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"


def test_stale(tmp_path):
    """조각 77: 목차도 센다. 그 전에 만든 다이제스트(초안만)는 안 고쳤으면 그대로 승인된다"""
    w = project_dir(tmp_path, {}, {"01_a.md": "## 하나\n"})
    (w / "toc.md").write_text("# 표지\n", encoding="utf-8")
    new, old = public_docs.drafts_sha(w), public_docs.drafts_sha(w, toc=False)
    assert new != old and not public_docs.stale(w, new) and not public_docs.stale(w, old)
    (w / "toc.md").write_text("# 새 표지\n", encoding="utf-8")
    assert public_docs.stale(w, new)
    (w / "draft" / "01_a.md").write_text("## 둘\n", encoding="utf-8")
    assert public_docs.stale(w, old)


@ENGINE
def test_edit_toc_old_wait(dc, env, monkeypatch):
    """조각 77 전에 만들어 기다리는 실행(built가 초안만): 표지를 고치면 다시 물어도 hold가 남고, 되돌리면 풀린다"""
    c, real = dc, public_docs.drafts_sha
    monkeypatch.setattr(public_docs, "drafts_sha", lambda w, toc=True: real(w, False))
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK)])
    assert to_final(c, rid)["node"] == "final_gate"
    monkeypatch.setattr(public_docs, "drafts_sha", real)
    assert edit(c, "toc.md", "# 새 표지\n" + TOC).status_code == 200
    assert resume(c, rid, "rebuild", "대외비 내용은 빼 줘").status_code == 202  # 의견에 표지 낱말 -> 다시 묻는다
    m = wait_run(c, rid, "waiting", "failed")
    assert m["ask"]["hold"] == public_docs.HOLD and "rebuild" in m["ask"]["actions"]
    assert resume(c, rid, "approve").status_code == 409
    assert edit(c, "toc.md", TOC).status_code == 200 and "hold" not in meta(c, rid)["ask"]
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"


@ENGINE
def test_edit_draft_rebuild_slides(dc, env):
    """발표 자료: 고친 뒤의 [수정 요청]은 새 바퀴의 디자인부터(초안 호출 없이), 프롬프트에 사람이 고쳤다는 까닭"""
    c = dc
    script = [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": OK_PY}, "썼습니다"), step(answer=DONE),
              step(answer=QA_OK), step({"deck/build.py": OK_PY}, "다시 짰습니다"), step(answer=DONE), step(answer=QA_OK)]
    rid = go(c, env, script, slides=True, max_pages=2)
    m = to_final(c, rid, timeout=180)
    assert (m["node"], m["claude_calls"]) == ("final_gate", 5), m["reason"]
    assert edit(c, "draft/01_개요.md", GOOD["draft/01_개요.md"] + "- 국내 최초 실증 사례이다\n").status_code == 200
    assert sorted(meta(c, rid)["ask"]["actions"]) == ["rebuild", "redesign"]
    assert resume(c, rid, "rebuild").status_code == 202
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert (m["node"], m["claude_calls"]) == ("final_gate", 8), m["reason"]
    code = calls(env)[5]["stdin"]
    assert code.startswith("[공공문서 흐름] 디자인 단계(바퀴 2") and "사람이 초안을 직접 고쳤습니다" in code
    assert not [k for k in m["steps"] if k.startswith("draft:2")]


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
SLIDE_PY = build_py('k.cover(s, "시험 발표")',
                    'k.stack(s, k.IN, k.IN, 5 * k.IN, [("굵은 제목", 20, True, "1F2A37"), ("아래 설명 하나", 14, False, "5B6573")])\n'
                    'k._text(s, k.IN, 3 * k.IN, 6 * k.IN, "한 줄 글", 16)\n'
                    'k.minimal_table(s, k.IN, 4 * k.IN, 8 * k.IN, [["항목", "값"], ["예산", "1,234만 원"]])\n'
                    'k.bullets(s, 7 * k.IN, k.IN, 4 * k.IN, [[("앞 ", False, "1F2A37"), ("강조", True, "C00000"), (" 뒤", False, "1F2A37")], "둘째 줄"])')


def deck_text():
    sys.path.insert(0, str(DECK.parent))
    import deck_text as mod
    return mod


@DOCS
def test_deck_text(tmp_path):
    """조각 85: 만든 pptx의 글상자 찾기 · 바꾸기. 바뀐 토막 밖의 굵게 · 색은 그대로, 더한 줄은 앞 줄 꼴, 지운 줄은 문단째, 그 자리 글이 다르면 안 바꿈,
    상자가 글을 따라 커지고 줄어듦"""
    from pptx import Presentation
    dt = deck_text()
    code, res, out = deck_tool(tmp_path, SLIDE_PY)
    assert code == 0 and res["ok"], res
    load = lambda: Presentation(str(out / "p.pptx"))  # noqa: E731
    page = dt.boxes(load())[1]
    at = {"\n".join(p["t"] for p in b["ps"]): b for b in page}
    assert {"굵은 제목\n아래 설명 하나", "한 줄 글", "예산", "1,234만 원", "앞 강조 뒤\n둘째 줄"} <= set(at)
    head = at["굵은 제목\n아래 설명 하나"]
    assert [(p["b"], p["c"], p["a"]) for p in head["ps"]] == [(True, "1F2A37", "l"), (False, "5B6573", "l")] and head["ps"][0]["f"] > head["ps"][1]["f"]
    assert all(0 <= b[q] <= 1 for b in page for q in "xywh") and at["한 줄 글"]["n"] is True and at["예산"]["k"].endswith("/1,0")
    bul = at["앞 강조 뒤\n둘째 줄"]["ps"]
    assert bul[0]["r"] == [["앞 ", False, "1F2A37"], ["강조", True, "C00000"], [" 뒤", False, "1F2A37"]] and "r" not in bul[1]
    assert bul[0]["u"] == bul[1]["u"] == "•" and bul[0]["i"] > 0 and bul[1]["g"] > 0 and "u" not in head["ps"][0]
    prs = load()
    assert dt.apply(prs, [{"s": 2, "k": at["앞 강조 뒤\n둘째 줄"]["k"], "old": "앞 강조 뒤\n둘째 줄", "new": "앞 강조 뒤\n둘째 줄\n셋째"}]) == []
    more = next(b for b in dt.boxes(prs)[1] if b["k"] == at["앞 강조 뒤\n둘째 줄"]["k"])["ps"]
    assert more[2]["g"] == more[1]["g"] == bul[1]["g"] and more[2]["u"] == "•"  # 끝에 더한 줄도 같은 간격 · 글머리
    prs = load()
    e = lambda old, new, k=None: {"s": 2, "k": k or at[old]["k"], "old": old, "new": new}  # noqa: E731
    wide = next(x for x in prs.slides[1].shapes if x.has_text_frame and dt.flat(x.text_frame.text) == "한 줄 글").width
    assert dt.apply(prs, [e("앞 강조 뒤\n둘째 줄", "앞 강조함 뒤\n사이 줄\n둘째 줄"), e("굵은 제목\n아래 설명 하나", "굵은 제목"), e("1,234만 원", "2,000만 원"),
                          e("한 줄 글", "한 줄 글을 아주 길게 늘였습니다"), e("없는 글", "x", k="0"), e("예산", "x", k="9999")]) == [4, 5]
    frame = {k: (x, tf) for k, x, tf, _ in dt.frames(prs.slides[1])}
    many = frame[at["앞 강조 뒤\n둘째 줄"]["k"]][1].paragraphs
    assert [dt.flat(p.text) for p in many] == ["앞 강조함 뒤", "사이 줄", "둘째 줄"]
    assert [(r.text.replace("\u00a0", " "), r.font.bold) for r in many[0].runs] == [("앞 ", False), ("강조함", True), (" 뒤", False)]
    assert [dt.flat(p.text) for p in frame[head["k"]][1].paragraphs] == ["굵은 제목"] and dt.flat(frame[at["1,234만 원"]["k"]][1].text) == "2,000만 원"
    assert frame[at["한 줄 글"]["k"]][0].width > wide
    # 비우고 다시 채움: 비운 상자도 달라고 하면 줌
    prs = load()
    assert dt.apply(prs, [e("한 줄 글", "")]) == [] and "한 줄 글" not in str(dt.boxes(prs))
    back = next(b for b in dt.boxes(prs, [f"2:{at['한 줄 글']['k']}"])[1] if b["k"] == at["한 줄 글"]["k"])
    assert back["ps"][0]["t"] == "" and dt.apply(prs, [e("", "다시", k=back["k"])]) == []
    # 다시 보낸 것(이미 새 글)은 받음
    prs = load()
    again = e("한 줄 글", "새 줄")
    assert dt.apply(prs, [again]) == dt.apply(prs, [again]) == []
    # 앞뒤 두 곳을 고치거나 줄 가운데서 나눠도 굵게 · 색은 제 글에. 글머리 표시만 더한 것도 넣음
    prs = load()
    assert dt.apply(prs, [e("앞 강조 뒤\n둘째 줄", "맨 앞 강조 뒤쪽\n둘째 줄"), e("한 줄 글", "- 한 줄 글")]) == []
    frame = {k: tf for k, _, tf, _ in dt.frames(prs.slides[1])}
    assert [r.text.replace("\u00a0", " ") for r in frame[at["앞 강조 뒤\n둘째 줄"]["k"]].paragraphs[0].runs if r.font.bold] == ["강조"]
    assert frame[at["한 줄 글"]["k"]].text.startswith("- ")
    prs = load()
    assert dt.apply(prs, [e("앞 강조 뒤\n둘째 줄", "앞\n강조 뒤\n둘째 줄")]) == []
    halves = next(tf for k, _, tf, _ in dt.frames(prs.slides[1]) if k == at["앞 강조 뒤\n둘째 줄"]["k"]).paragraphs
    for more in ("하나\n둘\n앞 강조 뒤\n둘째 줄", "앞 강조 뒤\n가\n나\n둘째 줄\n다\n라"):
        prs2 = load()
        assert dt.apply(prs2, [e("앞 강조 뒤\n둘째 줄", more)]) == [] and more in ["\n".join(p["t"] for p in b["ps"]) for b in dt.boxes(prs2)[1]]
    assert [dt.flat(p.text) for p in halves] == ["앞", "강조 뒤", "둘째 줄"] and [r.text for r in halves[1].runs if r.font.bold] == ["강조"]
    # 늘였다 줄이면 상자도 돌아옴(커진 채면 옆 것과 겹친다고 계속 알림)
    prs = load()
    x = next(x for k, x, _, _ in dt.frames(prs.slides[1]) if k == at["한 줄 글"]["k"])
    assert dt.apply(prs, [e("한 줄 글", "하나\n둘\n셋\n넷")]) == [] and x.height > 3 * dt.height(load().slides[1].shapes[int(at["한 줄 글"]["k"])].text_frame, x.width) // 2
    assert dt.apply(prs, [{"s": 2, "k": at["한 줄 글"]["k"], "old": "하나\n둘\n셋\n넷", "new": "한 줄"}]) == [] and x.height == dt.height(x.text_frame, x.width)
    # 줄바꿈 끈 한 줄이 장 끝에 닿으면 줄을 넘김
    prs = load()
    assert dt.apply(prs, [e("한 줄 글", "아주 긴 제목 글 " * 12)]) == []
    x = next(x for k, x, _, _ in dt.frames(prs.slides[1]) if k == at["한 줄 글"]["k"])
    assert x.left + x.width <= prs.slide_width and x.text_frame.word_wrap is True


@DOCS
def test_deck_text_redo(tmp_path):
    """조각 85: 다시 만든 덱에 넣을 때 장의 글이 고칠 때와 같을 때만 넣음(같은 글의 다른 칸 · 다른 장은 그대로, 안 보이는 고친 글은 알림),
    요청으로 뺀 것(# 고침 뺌)은 넣지 않음, 물려받은 자리의 서식 상자도 폭이 남음, 글이 감긴 표의 아래 칸 자리"""
    from pptx import Presentation
    from pptx.util import Pt
    dt = deck_text()
    def made(name, py, edits=None):
        d = tmp_path / name
        d.mkdir()
        if edits:
            (d / "root" / "p" / "deck").mkdir(parents=True)
            (d / "root" / "p" / "deck" / "edits.json").write_text(json.dumps(edits, ensure_ascii=False), encoding="utf-8")
        code, res, out = deck_tool(d, py)
        assert code == 0 and res["ok"], res
        return Presentation(str(out / "p.pptx"))
    says = lambda prs, s=2: ["\n".join(p["t"] for p in b["ps"]) for b in dt.boxes(prs)[s - 1]]  # noqa: E731
    def page(*ts, more=""):
        return "\n".join([*(f"k.add_text(s, k.IN, {i / 2 + 0.5} * k.IN, 3 * k.IN, k.line_h(14), {t!r}, 14)" for i, t in enumerate(ts)), more])
    def grid(*rows, head=("항목", "계획", "실적")):
        return f"k.minimal_table(s, k.IN, 3 * k.IN, 8 * k.IN, {[list(head), *map(list, rows)]!r})"
    def state(prs, s, k):
        return next(t for x, t in dt.pages_of([list(dt.frames(prs.slides[s - 1]))])[0] if x == k)
    def fix(prs, st, *todo):
        """(장, 앞 글, 새 글, 같은 글 가운데 몇째)를 하나씩 저장한 것처럼"""
        for s, old, new, *nth in todo:
            ks = [k for k, t in dt.pages_of([list(dt.frames(prs.slides[s - 1]))])[0] if t == old]
            st, missed = dt.edit(prs, st, [{"s": s, "k": ks[nth[0] if nth else 0], "old": old, "new": new}])
            assert missed == [] and all(state(prs, e["s"], e["k"]) == e["to"] for e in st["edits"])
        return st
    n_ = iter(range(999))
    def deck(*slides):
        return made(f"n{next(n_)}", build_py(*slides))
    lost_ = lambda st: [(e["olds"][0], e["to"]) for e in st["lost"]]  # noqa: E731
    row = lambda *rows: page("일정", more=grid(*rows, head=("항목", "상태")))  # noqa: E731
    old, left = [("설계", "완료"), ("시공", "완료")], ("시공", "완료")
    # 한 버전 안: 같은 칸은 하나로 모으고, 처음 글로 돌아오면 없앰. 다시 보낸 것은 바뀐 것 없음, 그 자리 글이 다르면 못 넣음
    prs = deck(row(*old))
    st = fix(prs, None, (1, "완료", "진행 중"), (1, "진행 중", "보류"), (1, "설계", "기본설계"))
    assert [(e["olds"], e["to"], e["where"]) for e in st["edits"]] == [(["완료", "진행 중"], "보류", "표 '기본설계' 줄 '상태' 열"), (["설계"], "기본설계", "표 '보류' 줄 '항목' 열")]
    assert st["base"] == dt.pages_of([list(dt.frames(deck(row(*old)).slides[0]))])
    assert dt.edit(prs, st, [{"s": 1, "k": st["edits"][0]["k"], "old": "진행 중", "new": "보류"}]) == (st, [])
    assert dt.edit(prs, st, [{"s": 1, "k": st["edits"][0]["k"], "old": "없는 글", "new": "x"}, {"s": 9, "k": "0", "old": "", "new": "x"}])[1] == [0, 1]
    assert fix(prs, st, (1, "보류", "완료"), (1, "기본설계", "설계"))["edits"] == []
    # 다시 만든 덱(고친 것, 새 코드의 장들, 빠진 것, 나온 글). 고친 칸 말고 장의 글이 같을 때만 넣고 나머지는 손대지 않음
    want = [["일정", "항목", "상태", "기본설계", "보류", *left]]
    todo = [(1, "완료", "진행 중"), (1, "진행 중", "보류"), (1, "설계", "기본설계")]
    kpi = lambda t, *v: page(t, v[0], "완료율", v[1], "달성률")  # noqa: E731
    plans = lambda a, b, t="": (page("1안" + t, more=grid(("설계", a, "-"))), page("2안" + t, more=grid(("설계", b, "-"))))  # noqa: E731
    cost = lambda v, t="예산": page(t, more=grid(("설계", v, "-")))  # noqa: E731
    cards = lambda t, a, b: page(t, "시공", a, "감리", b, more="".join(f"k.card(s, 6 * k.IN, {i} * k.IN, 3 * k.IN, k.IN)\n" for i in (1, 3)))  # noqa: E731
    for n, (first, todo_, then, gone, out) in enumerate([
            *(([row(*old)], todo, [row((a, b), left)], [], want) for a in ("설계", "기본설계") for b in ("완료", "진행 중", "보류")),  # 코드에 어느 글이 있어도
            ([row(*old)], todo[:1], [row(("기획", "완료"), ("설계", "진행 중"), left)], [], None),  # 줄이 끼었지만 Claude가 이미 넣음
            ([row(*old)], todo[:1], [row(("기획", "완료"), ("설계", "완료"), left)], [("완료", "진행 중")], None),  # 빠뜨림
            ([row(*old)], todo[:1], [row(("설계", "완료"), ("감리", "진행 중"))], [("완료", "진행 중")], None),  # 새 글이 다른 줄에만
            ([page("일정", more=grid(("설계", "3월", "2월")))], [(1, "2월", "3월")], [page("사업 일정", more=grid(("설계", "3월", "2월")))], [("2월", "3월")], None),
            ([kpi("성과", "30%", "50%")], [(1, "30%", "50%")], [kpi("주요 성과", "30%", "50%")], [("30%", "50%")], None),
            ([kpi("성과", "30%", "50%")], [(1, "30%", "60%")], [kpi("주요 성과", "60%", "50%")], [], None),
            ([cards("현황", "예정", "예정")], [(1, "예정", "완료")], [cards("새 현황", "예정", "완료")], [("예정", "완료")], None),  # 글 없는 카드 바탕은 옆 글이 아님
            (plans("예정", "완료"), [(1, "예정", "완료")], plans("예정", "완료", " 새"), [("예정", "완료")], None),
            (plans("예정", "완료"), [(1, "예정", "완료"), (2, "완료", "보류")], plans("예정", "보류", " 새"), [("예정", "완료")], None),
            ([page("일정", more=grid(("설계", "3월", "4월")))], [(1, "3월", "4월"), (1, "4월", "5월", 1)], [page("사업 일정", more=grid(("설계", "3월", "5월")))], [("3월", "4월")], None),
            ([page("추진 계획", "가"), page("추진 일정", "나")], [(1, "추진 계획", "추진 일정"), (2, "추진 일정", "세부 일정")],
             [page("추진 계획", "가 고침"), page("세부 일정", "나 고침")], [("추진 계획", "추진 일정")], None),
            ([page("표지", "1"), page("인력", "15", "단계", "2")], [(2, "15", "18"), (2, "인력", "사람")],  # 제 쪽수를 적은 칸은 앞에 장이 끼어 바뀌어도 같은 장
             [page("표지", "1"), page("끼운 장", "2"), page("인력", "15", "단계", "3")], [], [["표지", "1"], ["끼운 장", "2"], ["사람", "18", "단계", "3"]]),
            ([page("표지"), page("화면"), page("화면")], [(3, "화면", "둘째 화면")], [page("표지"), page("끼운 장"), page("화면"), page("화면")], [("화면", "둘째 화면")], None),  # 글이 똑같은 장이 여럿이고 장이 밀리면 어느 장인지 모름
            ([page("표지"), page("화면"), page("화면")], [(3, "화면", "둘째 화면")], [page("표지"), page("화면"), page("화면")], [],
             [["표지"], ["화면"], ["둘째 화면"]]),  # 덱 전체가 그대로면 차례로
            ([page("표지"), page("화면"), page("화면")], [(3, "화면", "관리자 화면")], [page("표지"), page("관리자 화면"), page("화면")], [], None),  # 새 글로 쓰고 차례를 바꿈
            ([page("표지"), page("화면 1"), page("화면 2")], [(3, "화면 2", "화면 3"), (2, "화면 1", "화면 2")],
             [page("표지"), page("화면 1"), page("화면 2"), page("화면 3")], [], None),  # 번호를 밀고 앞에 한 장 더
            ([page("화면"), page("화면")], [(1, "화면", "첫 화면")], [page("새 표지"), page("화면")], [("화면", "첫 화면")], None),  # 남은 한 장이 어느 쪽인지 모름
            ([page("표지"), page("신청", "3", "서울"), page("신청", "3", "서울")], [(2, "서울", "부산"), (3, "서울", "대전")],  # 쪽수와 우연히 같은 값
             [page("표지"), page("끼운 장"), page("신청", "3", "서울"), page("신청", "3", "서울")], [("서울", "부산"), ("서울", "대전")], None),
            (plans("예정", "완료"), [(1, "예정", "완료"), (1, "설계", "기본설계")],  # 줄 이름도 고친 칸이 빠지면 다른 장의 옛 이름 줄로 착각하지 않음
             (page("1안 새", more=grid(("기본설계", "예정", "-"))), page("2안 새", more=grid(("설계", "완료", "-")))), [("예정", "완료")], None),
            ([cost("6억")], [(1, "6억", "9억")], [page("예산", more=grid(("설계", "9억", "-"), head=("항목", "금액", "실적")))], [], None),  # 열 이름만 바뀜
            ([cost("6억")], [(1, "6억", "9억")], [page("예산", more=grid(("기본설계", "9억", "-")))], [], None),  # 줄 이름만 바뀜
            ([page("표지"), page("화면"), page("화면")], [(3, "화면", "둘째 화면")], [page("표지"), page("화면"), page("화면"), page("화면")], [("화면", "둘째 화면")], None),
            ([page("제목", "빼 줄 글", "끝")], [(1, "빼 줄 글", "")], [page("제목", "빼 줄 글", "끝")], [], [["제목", "끝"]]),  # 비운 칸
            ([page("제목", "빼 줄 글", "끝")], [(1, "빼 줄 글", "")], [page("새 제목", "빼 줄 글", "끝")], [("빼 줄 글", "")], None),
            ([page("제목", "빼 줄 글", "끝")], [(1, "빼 줄 글", "")], [page("새 제목", "끝")], [], None)]):
        st = fix(deck(*first), None, *todo_)
        prs = deck(*then)
        before = [says(prs, s + 1) for s in range(len(then))]
        got = dt.rebuild(prs, st, set())
        after = [says(prs, s + 1) for s in range(len(then))]
        assert (lost_(got), after) == (gone, out or before), n
        assert all(state(prs, e["s"], e["k"]) == e["to"] for e in got["edits"]), n  # 자리는 새 덱의 것
        # 그 덱에서 또 다시 만들어도(코드 그대로) 같은 글
        prs = deck(*then)
        assert dt.rebuild(prs, got | {"lost": []}, set())["lost"] == [] and [says(prs, s + 1) for s in range(len(then))] == after, n
    # 새 버전에서 이어 고침 -> 또 다시 만듦: 거둔 값(9억)은 어디에도 안 남음. Claude가 처음 글로 되돌려 써도 마지막 글
    st = dt.rebuild(prs := deck(cost("9억")), fix(deck(cost("6억")), None, (1, "6억", "9억")), set())
    st = fix(prs, st, (1, "9억", "8억"))
    assert [(e["olds"], e["to"]) for e in st["edits"]] == [(["6억", "9억"], "8억")]
    for v in ("6억", "9억", "8억"):
        assert dt.rebuild(prs := deck(cost(v)), st, set())["lost"] == [] and "8억" in says(prs, 1)
    # 9억이 든 코드에서 처음 글로 되돌린 것도 지킴
    st = fix(prs := deck(cost("9억")), dt.rebuild(prs, fix(deck(cost("6억")), None, (1, "6억", "9억")), set()), (1, "9억", "6억"))
    dt.rebuild(prs := deck(cost("9억")), st, set())
    assert "6억" in says(prs, 1)
    # 가운데 고침을 빼도 다른 칸은 마지막 글로
    st = fix(deck(page("일정", more=grid(("시공", "6억", "-")))), None, (1, "6억", "9억"), (1, "시공", "공사"), (1, "9억", "7억"))
    got = dt.rebuild(prs := deck(page("일정", more=grid(("시공", "6억", "-")))), st, {st["edits"][1]["id"]})
    assert says(prs, 1)[-3:] == ["시공", "7억", "-"] and got["lost"] == [] and len(got["edits"]) == 1
    # 빠진 글: 같은 바퀴에서 코드에 넣으면 풀리고, 사람이 그 자리를 다시 고쳐도 풀림. 다른 장의 같은 이름 줄을 고친 것으로는 안 풀림
    st = dt.rebuild(prs := deck(*plans("예정", "완료", " 새")), fix(deck(*plans("예정", "완료")), None, (1, "예정", "진행")), set())
    assert lost_(st) == [("예정", "진행")] and lost_(fix(prs, st, (2, "완료", "보류"))) == [("예정", "진행")]
    assert lost_(fix(prs, st, (1, "예정", "시작"))) == []
    got = dt.rebuild(prs := deck(*plans("진행", "완료", " 새")), {"base": st["base"], "edits": [], "lost": st["lost"]}, set())
    assert got["lost"] == [] and [(e["s"], e["to"]) for e in got["edits"]] == [(1, "진행")]
    # 이름이 같은 줄이 둘 빠지면 다시 고친 것만 풀림
    twice = lambda t: page(t, more=grid(("설계", "예정"), ("설계", "대기"), head=("항목", "상태")))  # noqa: E731
    st = dt.rebuild(prs := deck(twice("새 일정")), fix(deck(twice("일정")), None, (1, "예정", "완료"), (1, "대기", "보류")), set())
    assert len({e["where"] for e in st["lost"]}) == 1 and lost_(fix(prs, st, (1, "예정", "끝"))) == [("대기", "보류")]
    # 열 이름이 바뀌고 같은 글이 여럿이어도 그 칸을 다시 고치면 풀림
    plan = lambda h, *v: page("일정", more=grid(*zip(("설계", "시공", "감리"), v), head=("항목", h)))  # noqa: E731
    st = dt.rebuild(prs := deck(plan("진행 상태", *["예정"] * 3)), fix(deck(plan("상태", *["예정"] * 3)), None, (1, "예정", "완료")), set())
    assert lost_(st) == [("예정", "완료")] and lost_(fix(prs, st, (1, "예정", "보류"))) == []
    # 다른 장의 같은 이름 자리를 같은 값으로 고치거나, 장이 밀려 그 번호가 된 다른 장을 고쳐도 알림은 남음
    who = lambda t: page(t, "담당 가", "끝")  # noqa: E731
    st = dt.rebuild(prs := deck(who("새 개요"), who("조직")), fix(deck(who("개요"), who("조직")), None, (1, "담당 가", "담당 나")), set())
    assert lost_(fix(prs, st, (2, "담당 가", "담당 나"))) == [("담당 가", "담당 나")]
    st = dt.rebuild(prs := deck(who("조직"), who("새 개요")), fix(deck(who("개요")), None, (1, "담당 가", "담당 나")), set())
    assert lost_(fix(prs, st, (1, "담당 가", "담당 다"))) == [("담당 가", "담당 나")]
    # 글머리 표시만 붙인 것도 지킴. 이미 글머리가 달린 줄에는 또 넣지 않음
    two = 'k.add_text(s, k.IN, 3 * k.IN, 4 * k.IN, 2 * k.line_h(14), "가 항목\\n나 항목", 14)'
    st = fix(deck(page("제목", more=two)), None, (1, "가 항목\n나 항목", "- 가 항목\n- 나 항목"))
    for m, body in enumerate((two, 'k.bullets(s, k.IN, 3 * k.IN, 5 * k.IN, ["가 항목", "나 항목"])')):
        prs = made(f"b{m}", build_py(page("제목", more=body)), st)
        assert [(p["t"], bool(p.get("u"))) for p in dt.boxes(prs)[0][-1]["ps"]] == [("가 항목", True), ("나 항목", True)], m
    # 만들기: edits.json의 것을 넣고 새 상태를 냄, 못 넣은 것은 알림, 뺀 것(# 고침 뺌)은 넣지 않음
    st = fix(deck('k.cover(s, "시험 발표")', row(*old)), None, (2, "완료", "진행 중"))
    prs = made("d", build_py('k.cover(s, "시험 발표")', row(*old)), st)
    assert says(prs).count("진행 중") == 1 and json.loads((tmp_path / "d" / "out" / "edits.json").read_text(encoding="utf-8")) == st
    assert says(made("e", build_py('k.cover(s, "시험 발표")', row(*old)) + f"\nif 1:\n    pass  # 고침 뺌: {st['edits'][0]['id']}\n", st)).count("완료") == 2
    made("w", build_py('k.cover(s, "시험 발표")', row(("기획", "완료"), *old)), st)
    assert f"고친 글 안 보임: 2장 표 '설계' 줄 '상태' 열 '완료' -> '진행 중' ({st['edits'][0]['id']})" in (tmp_path / "w" / "out" / "report.json").read_text(encoding="utf-8")
    prs = made("f", build_py('k.cover(s, "시험 발표")', grid(("가", "긴 설명 글 " * 30), ("나", "끝"), head=("항목", "상태"))))
    cells = {b["ps"][0]["t"]: b for b in dt.boxes(prs)[1]}
    assert cells["나"]["y"] > cells["가"]["y"] + cells["가"]["h"] * 3
    prs = Presentation()
    title = prs.slides.add_slide(prs.slide_layouts[0]).shapes.title
    title.text_frame.text = "추진 계획"
    was = (title.left, title.width)
    b = dt.boxes(prs)[0][0]
    assert abs(b["h"] - title.height / prs.slide_height) < 0.001
    title.text_frame.paragraphs[0].runs[0].font.size = Pt(60)
    assert dt.apply(prs, [{"s": 1, "k": b["k"], "old": "추진 계획", "new": "추진 계획\n둘\n셋\n넷"}]) == [] and (title.left, title.width) == was


def test_edit_state(tmp_path):
    """고친 글 상태의 서버 몫(조각 85): 근거에는 마지막 글만, 프롬프트 줄에는 빠졌던 것도, 디자인이 끝나야 새 상태로, 빠진 글은 다시 고치거나 뺄 때까지"""
    e = {"id": "a1b2c3", "s": 2, "k": "3/1,1", "olds": ["6억", "9억"], "new": "8억", "to": "8억", "where": "표 '설계' 줄 '금액' 열"}
    gone = e | {"id": "a1b2c4", "olds": ["가"], "new": "나", "to": "나"}
    assert public_docs.read_edits(tmp_path) == {"base": [], "edits": [], "lost": []}
    public_docs.take_edits(tmp_path, "a" * 32)
    assert not (tmp_path / public_docs.EDITS).exists()
    public_docs.put_file(tmp_path / public_docs.NEXT, json.dumps({"base": [], "edits": [e], "lost": [gone]}))
    public_docs.take_edits(tmp_path, "a" * 32)
    note = (tmp_path / "text" / public_docs.REQ).read_text(encoding="utf-8")
    assert "8억" in note and "9억" not in note and "나" in note and not (tmp_path / public_docs.NEXT).exists()
    assert [json.loads(x) for x in public_docs.edit_rows(tmp_path).split("\n")] == [
        ["a1b2c3", 2, "표 '설계' 줄 '금액' 열", ["6억", "9억"], "8억"], ["a1b2c4", 2, "표 '설계' 줄 '금액' 열", ["가"], "나"]]
    assert public_docs.lost_rows(public_docs.read_edits(tmp_path)) == ["2장 표 '설계' 줄 '금액' 열 '가' -> '나'"]
    # 앞 판에 있던 뺌 표시는 지워도 다시 붙음
    now, was = tmp_path / "build.py", [tmp_path / "0.py", tmp_path / "없음.py"]
    was[0].write_text("x\n    # 고침 뺌: a1b2c3 a1b2c4\n", encoding="utf-8")
    now.write_text("y  # 고침 뺌: a1b2c4", encoding="utf-8")
    for _ in range(2):
        public_docs.keep_drops(now, was)
        assert now.read_text(encoding="utf-8") == "y  # 고침 뺌: a1b2c4\n# 고침 뺌: a1b2c3\n"


def slide_post(c, rid: str, version: int, *edits):
    return c.post(f"/api/runs/{rid}/slides", json={"version": version, "edits": [dict(zip(("s", "k", "old", "new"), e)) for e in edits]}, headers=ORIGIN)


def slide_get(c, rid: str, version: int = 1) -> dict:
    r = c.get(f"/api/runs/{rid}/slides?version={version}")
    assert r.status_code == 200, r.text
    return {"\n".join(p["t"] for p in b["ps"]): (s, b["k"]) for s, page in enumerate(r.json()["slides"], 1) for b in page}


@ENGINE
@DOCS
def test_edit_slides(dc, env):
    """조각 85: 디자인 칸에서 고친 글이 Claude 없이 그 버전의 파일에 들어가고(번호 그대로), 다시 만든 디자인에도 남고,
    완성한 뒤에도 고친다. 도는 중 · 그사이 바뀜 · 표지 낱말 · 문서는 안 됨"""
    from pptx import Presentation
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    assert c.get(f"/api/runs/{rid}/slides?version=1").status_code == 404  # 아직 만든 것이 없음
    to_final(c, rid, timeout=180)
    first, n = ver_of(c, rid), len(calls(env))
    at = slide_get(c, rid)
    s, k = at["1,234만 원"]
    assert slide_post(c, rid, 1, (s, k, "1,234만 원", "대외비 원")).status_code == 422
    assert slide_post(c, rid, 1, (s, k, "다른 글", "x")).status_code == 412 and ver_of(c, rid) == first
    assert slide_post(c, rid, 1, (s, "../x", "a", "x")).status_code == 422 and slide_post(c, rid, 9, (s, k, "a", "x")).status_code == 404
    r = slide_post(c, rid, 1, (s, k, "1,234만 원", "9,876만 원"), (*at["예산"], "예산", "비용"))
    assert r.status_code == 200 and r.json() == {"ok": True, "over": []}, r.text
    now = ver_of(c, rid)
    assert now[:4] == first[:4] and now[4] != first[4] and len(calls(env)) == n and "hold" not in meta(c, rid)["ask"]
    assert {"9,876만 원", "비용"} <= set(slide_get(c, rid))
    note = (work() / "text" / public_docs.REQ).read_text(encoding="utf-8")
    assert "장 글 직접 고침 · 작업" in note and "9,876만" in note
    # 한 번 더: 앞서 고친 판의 작업은 지우고, 만든 덱(원래 작업)은 남김
    js = c.app.state.jobs.jobs
    assert slide_post(c, rid, 1, (s, k, "9,876만 원", "9,999만 원")).status_code == 200
    assert not (now[4] & set(js)) and first[4] <= set(js)
    # 다시 만든 디자인: 코드는 처음 글이어도 고친 글이 남고, Claude도 안다
    set_ctl(env, script=[step({}), step(answer=DONE), step(answer=QA_OK)], script_from=n)
    assert resume(c, rid, "redesign", "색을 바꿔 줘").status_code == 202
    assert slide_post(c, rid, 1, (s, k, "9,999만 원", "x")).status_code == 409  # 도는 중
    m = wait_run(c, rid, "waiting", "failed", timeout=180)
    assert m["node"] == "final_gate" and "9,999만 원" in calls(env)[n]["stdin"], m["reason"]
    assert {"9,999만 원", "비용"} <= set(slide_get(c, rid, 2)) and {"9,999만 원", "비용"} <= set(slide_get(c, rid, 1))
    # 완성한 뒤: 완성한 버전도, 지난 버전도 고친다. 지난 버전을 고쳐도 작업 폴더는 지금 버전 그대로
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    assert slide_post(c, rid, 2, (*slide_get(c, rid, 2)["비용"], "비용", "총비용")).status_code == 200
    here = (work() / "deck" / "edits.json").read_bytes()
    assert slide_post(c, rid, 1, (*slide_get(c, rid, 1)["비용"], "비용", "옛 비용")).status_code == 200
    assert (work() / "deck" / "edits.json").read_bytes() == here and "총비용" in here.decode()
    v = c.get(f"/api/runs/{rid}").json()["run"]
    doc = next(f for f in v["files"] if f["path"].endswith(".pptx"))
    got = Presentation(io.BytesIO(c.get(f"/api/jobs/{doc['job']}/files/{doc['path']}").content))
    assert v["status"] == "done" and any(q.text == "총비용" for x in got.slides[1].shapes if x.has_table for row in x.table.rows for q in row.cells)
    # 지난 버전으로 되돌려 요청하면 그 버전의 고친 글로
    set_ctl(env, script=[step({}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "제목을 크게", version=1).status_code == 202
    assert wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate"
    assert "옛 비용" in slide_get(c, rid, 3) and "총비용" not in slide_get(c, rid, 3)


@ENGINE
@DOCS
def test_edit_slides_revert_and_stop(dc, env, monkeypatch):
    """조각 85: 요청으로 되돌린 글은 다시 넣지 않고 다음 바퀴에도 안 살아남, 거둔 글은 근거로 남지 않음, 만들다 멈춘 작업은 고치지 않음,
    시간을 넘긴 저장은 작업도 지움"""
    c, js = dc, dc.app.state.jobs.jobs
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    to_final(c, rid, timeout=180)
    put = lambda v, old, new: slide_post(c, rid, v, (*slide_get(c, rid, v)[old], old, new)).status_code  # noqa: E731
    assert put(1, "1,234만 원", "9,876만 원") == put(1, "9,876만 원", "1,234만 원") == 200
    assert "9876" not in public_docs.numbers(public_docs.corpus(work()))
    assert put(1, "예산", "비용") == 200
    mark = public_docs.read_edits(work())["edits"][-1]["id"]
    set_ctl(env, script=[step({"deck/build.py": SLIDE_PY + f"\n# 고침 뺌: {mark}\n"}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    n = len(calls(env))
    assert resume(c, rid, "redesign", "표의 비용을 예산으로 되돌려 줘").status_code == 202
    assert wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate" and mark in calls(env)[n]["stdin"]
    assert "예산" in slide_get(c, rid, 2) and "비용" not in slide_get(c, rid, 2) and public_docs.read_edits(work())["edits"] == []
    # 버전 1에서 고친 글을 버전 2에서 또 고침: Claude가 버전 1의 글을 코드에 넣어 두었어도 마지막 글로, 거둔 숫자는 근거에서 빠짐
    assert put(2, "1,234만 원", "9,876만 원") == put(2, "값", "금액") == 200
    redo = SLIDE_PY.replace("1,234만 원", "9,876만 원").replace('"값"', '"금액"')
    assert redo.count("9,876만 원") == redo.count("금액") == 1
    set_ctl(env, script=[step({"deck/build.py": redo}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "색을 바꿔 줘").status_code == 202 and wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate"
    assert put(3, "9,876만 원", "1,234만 원") == put(3, "금액", "총액") == 200
    assert "9876" not in public_docs.numbers(public_docs.corpus(work()))
    set_ctl(env, script=[step({}), step(answer=DONE), step(answer=QA_OK)], script_from=len(calls(env)))
    assert resume(c, rid, "redesign", "제목을 크게").status_code == 202 and wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate"
    assert {"1,234만 원", "총액"} <= set(slide_get(c, rid, 4)) and not {"9,876만 원", "금액"} & set(slide_get(c, rid, 4))
    before = set(js)
    with monkeypatch.context() as m:
        m.setattr(public_docs, "TEXT_S", 0)
        assert put(4, "예산", "비용") == 500
    assert set(js) == before and "예산" in slide_get(c, rid, 4)
    run = runs_of(c).runs[rid]
    run.meta.update(status="failed", resumable=True)
    assert c.get(f"/api/runs/{rid}/slides?version=2").status_code == 409


@ENGINE
@DOCS
def test_edit_slides_dropped_in_round(dc, env, monkeypatch):
    """조각 85: 뺀 고친 글은 같은 바퀴에서 디자인을 다시 짜도, 이어 하기를 해도 되살아나지 않음(이어 하기는 끝난 코드 단계를 다시 부르지 않음).
    로고를 켠 덱도 고쳐짐"""
    c = dc
    (env.var / "logo").mkdir()
    for x in ("dark", "light"):
        (env.var / "logo" / f"on-{x}.png").write_bytes(PNG)
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True, logo=True)
    to_final(c, rid, timeout=180)
    put = lambda v: slide_post(c, rid, v, (*slide_get(c, rid, v)["예산"], "예산", "비용")).status_code  # noqa: E731
    assert put(1) == 200
    mark, n = public_docs.read_edits(work())["edits"][0]["id"], len(calls(env))
    bad = SLIDE_PY.replace("prs.save(", 'k.add_text(s, 12.5 * k.IN, 6 * k.IN, 1.2 * k.IN, k.line_h(18), "장 밖", 18)\nprs.save(')
    set_ctl(env, script=[step({"deck/build.py": bad + f"\n# 고침 뺌: {mark}\n"}), step(answer=DONE), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)],
            script_from=n)
    assert resume(c, rid, "redesign", "비용을 예산으로 되돌려 줘").status_code == 202
    assert wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate" and len(calls(env)) - n == 5
    assert "예산" in slide_get(c, rid, 2) and "비용" not in slide_get(c, rid, 2) and public_docs.read_edits(work())["edits"] == []
    assert put(2) == 200
    mark, n = public_docs.read_edits(work())["edits"][0]["id"], len(calls(env))
    set_ctl(env, script=[step({"deck/build.py": SLIDE_PY + f"\n# 고침 뺌: {mark}\n"}), step(answer=DONE), step(answer=QA_OK)], script_from=n)
    real, once = flows.Run.claude, []

    def stop_once(self, key, *args, **kw):
        if key.startswith("look:3") and not once:
            once.append(key)
            raise flows.StepFailed("한도", True)
        return real(self, key, *args, **kw)
    monkeypatch.setattr(flows.Run, "claude", stop_once)
    assert resume(c, rid, "redesign", "비용은 다시 예산으로").status_code == 202
    assert wait_run(c, rid, "waiting", "failed", timeout=180)["status"] == "failed" and once
    assert resume(c, rid, "continue").status_code == 202
    assert wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate" and len(calls(env)) - n == 3
    assert "예산" in slide_get(c, rid, 3) and "비용" not in slide_get(c, rid, 3) and public_docs.read_edits(work())["edits"] == []


@ENGINE
@DOCS
def test_edit_slides_lost(dc, env):
    """조각 85: 다시 만든 덱에서 사람이 고친 글이 빠지면 보기 단계가 자리 · id와 함께 꼭 넣으라고 알리고, 그래도 빠지면 디자인 칸에 보임.
    그 자리를 다시 고치면 알림이 사라지고 다음에도 되살아나지 않음"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    to_final(c, rid, timeout=180)
    lost = lambda v: c.get(f"/api/runs/{rid}/slides?version={v}").json()["lost"]  # noqa: E731
    put = lambda v, old, new: slide_post(c, rid, v, (*slide_get(c, rid, v)[old], old, new)).status_code  # noqa: E731
    assert put(1, "1,234만 원", "9,876만 원") == 200 and lost(1) == []
    mark, n = public_docs.read_edits(work())["edits"][0]["id"], len(calls(env))
    again = SLIDE_PY.replace('"한 줄 글"', '"새 한 줄"')  # 그 장의 다른 글이 바뀌고 고친 글은 빠짐
    assert again != SLIDE_PY
    set_ctl(env, script=[step({"deck/build.py": again}), step(answer=DONE), step(answer=QA_OK)], script_from=n)
    assert resume(c, rid, "redesign", "한 줄 글을 새로").status_code == 202 and wait_run(c, rid, "waiting", "failed", timeout=180)["node"] == "final_gate"
    code, look = (calls(env)[n + i]["stdin"] for i in (0, 1))
    assert "표 '예산' 줄 '값' 열" in code and f"[{mark}] 2장 표 '예산' 줄 '값' 열" in look and "어느 장이든" in look
    assert lost(2) == ["2장 표 '예산' 줄 '값' 열 '1,234만 원' -> '9,876만 원'"] and lost(1) == []
    assert put(2, "1,234만 원", "5,555만 원") == 200 and lost(2) == []
    assert [e["new"] for e in public_docs.read_edits(work())["edits"]] == ["5,555만 원"]


@ENGINE
@DOCS
@pytest.mark.parametrize("case", ["header", "look", "worse", "failed", "word", "same"])
def test_edit_slides_kept(dc, env, monkeypatch, case):
    """조각 85 보완: 열 이름이 바뀌어도 고친 숫자가 근거에 남음(다음 바퀴까지), 뺌 표시가 보기 · 되돌림에서 사라져도 거둔 글이
    안 되살아남, 만들기가 실패한 바퀴에서 빠진 글도 이어 감, 사람이 친 금칙어로 막지 않음, 글을 고쳤으면 같은 요청도 받음"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    to_final(c, rid, timeout=180)

    def put(v, old, new):
        assert slide_post(c, rid, v, (*slide_get(c, rid, v)[old], old, new)).status_code == 200

    def again(note, *steps):
        """수정 요청 한 바퀴 -> (Claude 호출들, 그 버전의 글, 빠진 글)"""
        n = len(calls(env))
        set_ctl(env, script=list(steps), script_from=n)
        assert resume(c, rid, "redesign", note).status_code == 202
        m = wait_run(c, rid, "waiting", "failed", timeout=180)
        got = c.get(f"/api/runs/{rid}/slides?version={m['version']}")
        return calls(env)[n:], (slide_get(c, rid, m["version"]), got.json()["lost"]) if got.status_code == 200 else None, m
    if case == "word":
        put(1, "한 줄 글", "시너지를 낸다")
        sent, (texts, lost), m = again("색을 바꿔 줘", step({}), step(answer=DONE), step(answer=QA_OK))
        assert len(sent) == 3 and "시너지를 낸다" in texts and lost == [] and not m["reason"]
        # 표 아래로 옮겨 빠졌다고 본 글도 막지 않음
        moved = SLIDE_PY.replace("한 줄 글", "끝 글").replace("prs.save(", 'k.add_text(s, k.IN, 6.5 * k.IN, 5 * k.IN, k.line_h(14), "시너지를 낸다", 14)\nprs.save(')
        sent, (texts, lost), m = again("표 아래로 옮겨 줘", step({"deck/build.py": moved}), step(answer=DONE), step(answer=QA_OK))
        assert len(sent) == 3 and "시너지를 낸다" in texts and len(lost) == 1 and not m["reason"]
        return
    if case == "same":
        again("표를 크게", step({}), step(answer=DONE), step(answer=QA_OK))
        put(2, "1,234만 원", "9,876만 원")
        sent, (texts, _), m = again("표를 크게", step({}), step(answer=DONE), step(answer=QA_OK))
        assert len(sent) == 3 and m["version"] == 3 and "9,876만 원" in texts
        return
    put(1, "1,234만 원", "9,876만 원")
    mark = public_docs.read_edits(work())["edits"][0]["id"]
    off = SLIDE_PY.replace("prs.save(", 'k.add_text(s, 12.5 * k.IN, 6 * k.IN, 1.2 * k.IN, k.line_h(18), "장 밖", 18)\nprs.save(')
    if case == "header":
        py = SLIDE_PY.replace('"1,234만 원"', '"9,876만 원"').replace('"값"', '"금액"')
        assert py.count("금액") == 1
        for note in ("값 열 이름을 금액으로 바꿔 줘", "글자를 조금 크게"):
            sent, (texts, lost), m = again(note, step({"deck/build.py": py}), step(answer=DONE), step(answer=QA_OK))
            assert len(sent) == 3 and "9,876만 원" in texts and lost == [] and not m["reason"], note
            assert "9,876만 원" in sent[0]["stdin"]
    elif case == "look":
        _, (texts, lost), _ = again("예산을 원래 값으로 되돌려 줘", step({"deck/build.py": SLIDE_PY + f"\n# 고침 뺌: {mark}\n"}),
                                    step({"deck/build.py": SLIDE_PY + "\n# x\n"}, answer="- 2장: 여백 -> 고침"), step(answer=DONE), step(answer=QA_OK))
        assert "1,234만 원" in texts and lost == [] and public_docs.read_edits(work())["edits"] == []
    elif case == "worse":
        _, (texts, lost), _ = again("예산을 원래 값으로", step({"deck/build.py": SLIDE_PY}),
                                    *[step({"deck/build.py": off + f"\n# 고침 뺌: {mark}\n"}, answer="- 2장: 가 -> 나")] * 2, step(answer=DONE), step(answer=QA_OK))
        assert "1,234만 원" in texts and "장 밖" not in texts and lost == []
    else:
        monkeypatch.setitem(flows.FLOWS["public_docs"], "max_attempts", 1)
        new = lambda py: py.replace('"한 줄 글"', '"새 한 줄"')  # noqa: E731
        _, got, _ = again("한 줄 글을 새로", step({"deck/build.py": new(off)}), step(answer=DONE), step({"deck/build.py": ERR_PY}), step({}), step({}), step(answer=QA_OK))
        assert got is None
        sent, (texts, lost), _ = again("다시 만들어 줘", step({"deck/build.py": new(SLIDE_PY)}), step(answer=DONE), step(answer=QA_OK))
        assert "9,876만 원" in sent[0]["stdin"] and lost == ["2장 표 '예산' 줄 '값' 열 '1,234만 원' -> '9,876만 원'"]


@ENGINE
@DOCS
def test_edit_slides_legacy_and_doc(dc, env):
    """조각 85: 버전 보관(조각 71) 전에 만든 지금 버전은 먼저 보관하고 고친다. 문서(DOCX)는 초안에서만"""
    c = dc
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step({"deck/build.py": SLIDE_PY}), step(answer=DONE), step(answer=QA_OK)], slides=True)
    to_final(c, rid, timeout=180)
    shutil.rmtree(keep(env) / "versions")
    meta(c, rid).pop("version")
    assert slide_post(c, rid, 1, (*slide_get(c, rid)["예산"], "예산", "비용")).status_code == 200
    assert "비용" in slide_get(c, rid) and ver_of(c, rid)[1:3] == ([(1, "")], 1)
    doc = public_docs.read_version(public_docs.Project(work().parent, keep(env).parent, "p"), rid, 1)
    assert doc["built"] and doc["verdict"] == "검수 통과"
    assert resume(c, rid, "approve").status_code == 202 and wait_run(c, rid, "done", "failed")["status"] == "done"
    assert "비용" in slide_get(c, rid)
    rid = go(c, env, [step({"toc.md": TOC}), step(GOOD), step(answer=QA_OK)], project="q")
    to_final(c, rid)
    assert c.get(f"/api/runs/{rid}/slides?version=1").status_code == 404
