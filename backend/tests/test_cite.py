"""근거 자리 찾기(조각 106, cite.py): 지어낸 bbox-layout 글로 자리 고르기, 진짜 poppler가 있으면 작은 PDF로 API까지"""
import shutil

import pytest

from app.utils import cite
from app.services import public_docs_service as public_docs
from app.services import turn_service as turns
from conftest import app_client, login
from test_public_docs import docx_bytes, make_pdf, up


@pytest.fixture(autouse=True)
def projects(tmp_path, monkeypatch):
    """뽑은 글을 저장소의 projects/에 쓰지 않게"""
    monkeypatch.setattr(turns, "PROJECTS", tmp_path / "projects")


def page(*lines) -> str:
    """쪽 하나(1000 x 1000): (세로 자리 %, 글자 높이 %, 글)"""
    body = "".join(f'<line xMin="100" yMin="{y * 10}" xMax="500" yMax="{(y + h) * 10}">'
                   + "".join(f'<word xMin="0" yMin="0" xMax="1" yMax="1">{w}</word>' for w in text.split()) + "</line>" for y, h, text in lines)
    return f'<page width="1000" height="1000">{body}</page>'


DOC = "".join([
    page((10, 1, "차례"), (12, 1, "1. 추진 배경 2"), (14, 1, "2. 이용 조건 2")),
    page((3, 1, "머리말 글"), (10, 2, "1. 추진 배경"), (15, 1, "배경은 이렇다"), (40, 2, "2. 이용 조건"), (45, 1, "1년차 이용 조사"), (90, 1, "이어지는 글")),
    page((3, 1, "머리말 글"), (8, 1, "앞 절의 남은 줄"), (20, 2, "3. 위험 &amp; 대응"), (50, 1, "유의 &#183; 고려사항"), (70, 1, "이용 신청서 제출 뒤 입장")),
    page((3, 1, "머리말 글"), (8, 2, "4. 일정"))])


def test_find():
    """절 제목은 다음 절 앞까지(차례 쪽이 아니라 본문, 쪽을 넘으면 이어서),
    번호 없는 글은 그 줄 둘레, `n쪽`은 그 쪽 전체, 꺾이거나 낱말만 맞는 글도 찾고 없는 글은 뺀다"""
    got = lambda note: [(r["label"], r["page"], r["top"], r["bottom"]) for r in cite.find(DOC, note)]  # noqa: E731
    assert got("1. 추진 배경 · 2. 이용 조건") == [("1. 추진 배경", 2, 0.08, 0.395), ("2. 이용 조건", 2, 0.38, 1.0), ("2. 이용 조건", 3, 0.0, 0.195)]
    first, _, rest = cite.find(DOC, "1. 추진 배경 · 2. 이용 조건")
    assert first["hit"] == [0.1, 0.1, 0.5, 0.12] and rest["hit"] is None and (first["w"], first["h"]) == (1000, 1000)
    assert got("3. 위험 & 대응") == [("3. 위험 & 대응", 3, 0.18, 1.0)]  # 다음 절이 쪽 맨 위: 머리말뿐인 쪽은 안 보임
    assert got("4. 일정") == [("4. 일정", 4, 0.06, 1.0)]
    assert got("유의 · 고려사항") == [("유의 · 고려사항", 3, 0.4, 0.76)]  # 제목 안의 ` · `
    assert got("2 ~ 3쪽, 9쪽") == [("2 ~ 3쪽", 2, 0, 1), ("2 ~ 3쪽", 3, 0, 1)]
    assert got("3쪽 신청서 제출")[0][:2] == ("3쪽 신청서 제출", 3) and cite.find(DOC, "3쪽 신청서 제출")[0]["hit"][1] == 0.7
    assert got("이용 신청서를 제출한 뒤")[0][1:] == (3, 0.6, 0.96)  # 토씨가 달라도
    assert got("없는 이야기") == [] and got("") == [] and cite.find("", "1. 추진 배경") == [] and cite.find("<page>", "1쪽") == []


def test_ink_end():
    """쪽 끝까지 보일 때 빈 바닥은 뺀다. 꼬리말(아래 7%)은 셈 밖, 읽지 못한 그림 · 빈 쪽은 끝까지"""
    draw = lambda *ys: b"P5\n4 100\n255\n" + b"".join(b"\xff\x10\xff\xff" if y in ys else b"\xff" * 4 for y in range(100))  # noqa: E731
    assert [round(cite.ink_end(x), 2) for x in (draw(10, 40), draw(10, 97), draw(), b"", draw(10)[:-9])] == [0.41, 0.11, 1.0, 1.0, 1.0]


def test_cite_routes(env, monkeypatch):
    """PDF만, 자료 목록에 있는 것만. 도구가 없거나(PC) 실패하면 자리는 빈 목록 · 그림은 404(화면이 원본을 연다). 쪽 번호 · 글 길이는 422"""
    calls = []
    monkeypatch.setattr(public_docs, "poppler", lambda *a: calls.append(a) or (DOC.encode() if a[0] == "pdftotext" else b"png"))
    with app_client(env) as c:
        login(c, env)
        assert up(c, "a.pdf", make_pdf(["hello"])).status_code == 201 and up(c, "b.docx", docx_bytes()).status_code == 201
        url = "/api/docs/p/inputs/"
        r = c.get(url + "cite/a.pdf", params={"note": "4. 일정"})
        assert r.status_code == 200 and [x["page"] for x in r.json()] == [4]
        r = c.get(url + "page/a.pdf?n=2")
        assert (r.content, r.headers["content-type"]) == (b"png", "image/png") and calls[-1][calls[-1].index("-f") + 1] == "2"
        for bad in ("b.docx", "nope.pdf"):
            assert c.get(url + f"cite/{bad}?note=x").status_code == c.get(url + f"page/{bad}?n=1").status_code == 404, bad
        for bad in ("page/a.pdf", "page/a.pdf?n=0", "page/a.pdf?n=x", "cite/a.pdf", "cite/a.pdf?note=" + "x" * 1001):
            assert c.get(url + bad).status_code in (400, 422), bad
        monkeypatch.setattr(public_docs, "poppler", lambda *a: None)
        assert c.get(url + "cite/a.pdf?note=1").json() == [] and c.get(url + "page/a.pdf?n=1").status_code == 404


@pytest.mark.skipif(not (shutil.which("pdftotext") and shutil.which("pdftoppm")), reason="poppler 없음(PC)")
def test_cite_real(env):
    with app_client(env) as c:
        login(c, env)
        assert up(c, "a.pdf", make_pdf(["1. Alpha part", "2. Beta part", "tail"])).status_code == 201
        url = "/api/docs/p/inputs/"
        one, = c.get(url + "cite/a.pdf", params={"note": "2. Beta part"}).json()
        assert (one["page"], one["w"], one["h"]) == (2, 612, 792) and 0.05 < one["hit"][1] < 0.1
        assert one["hit"][3] < one["bottom"] < 0.3  # 글 한 줄뿐인 쪽: 빈 바닥은 안 보임
        png = c.get(url + "page/a.pdf?n=2").content
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(png[16:20], "big") == public_docs.PDF_WIDTH
        assert c.get(url + "page/a.pdf?n=4").status_code == 404
