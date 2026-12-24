"""공공문서 변환 도구(조각 11, CPU): 초안 -> 서식 사본 docx 또는 pptx -> PDF(LibreOffice가 있으면) -> 쪽 수

규약(조각 5): <실행기> convert.py --config <작업>/job.json --out <작업>/out
config: project(프로젝트 이름) · slides(참이면 pptx) · root(작업 폴더 뿌리) · store(보관 폴더 뿌리) · logo(켬) · team · author · logo_dir(로고 자리,
        조각 105, 문서만: 제목 아래 한 줄. 없으면 끔 · 빈 글). root · store · logo_dir는 상황판이 넣는다
읽기: <root>/<project>/toc.md · draft/NN_<절>.md(이름 순, 빈 파일은 건너뜀) · <store>/<project>/template/*.docx|pptx(고치지 않음)
쓰기: out/<project>.docx|pptx(· .pdf · pages/p-<n>.png)와 TMPDIR뿐
결과 줄: {"result": {"pages": n 또는 null, "files": [...], "warnings": [...], "inputs": [모은 초안 파일]}}
종료 코드: 0 성공 · 1 실패(라이브러리 없음 · 깨진 서식 등) · 2 config · 프로젝트 폴더가 이상함
- 마크다운은 일부만: # ~ ### 제목, '- ' 글머리 · '1. ' 번호(2단까지, 번호는 적힌 글자 그대로), | 표, **굵게**, 빈 줄로 나눈 문단. 그 밖은 글자 그대로
  문서는 개요 표 · 카드 · 상자(>) · 알약(`코드`) · 칸 안 <br>도(doc_look.py)
- 서식이 없으면 문서는 doc_look.py의 꼴(맨 위에 toc.md 제목 · 부제), 발표 자료는 toc.md '분위기:' 줄의 분위기 서식(style.py). 글꼴은 맑은 고딕
  (동아시아 글꼴 칸도 따로 넣는다: 윈도우에서 열 문서). toc.md '부제:' 줄은 표지 부제 · 서식의 {{부제}}
- 문서 속성의 작성자 · 마지막 수정자를 비운다(서버 계정 이름이 들어가지 않게)
- soffice가 없으면 PDF · 쪽 수 없이 문서만 내고 경고(쪽 수는 윈도우에서)
"""
import argparse
import base64
import copy
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

NAME = re.compile(r"""(?![ .])[^/\\:*?"<>|]{1,80}(?<![ .])""")  # 프로젝트 이름 규칙(상황판 public_docs.NAME과 같음, 시험이 견줌)
FONT = "맑은 고딕"
SOFFICE_S = 300
PAGE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")  # pypdf가 없을 때의 쪽 세기(객체 묶음 PDF는 0 -> 못 셈)
CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\ufffe\uffff]")
PLACE = re.compile(r"\{\{[^{}]*\}\}")
BOLD = re.compile(r"\*\*(.+?)\*\*")
SEP = re.compile(r"^[\s|:-]+$")
KIND = re.compile(r"\s*(?<!\{)\{([^{}]*)\}(?!\})\s*$")  # ## 줄 끝의 장 유형 표시(조각 20-2, {{ }} 자리표시와 겹치지 않음)
KINDS = {"간지": "section", "2단": "two", "숫자": "numbers", "일정": "timeline"}
NUM = re.compile(r"(\d{1,2}[.)])\s+(?!\d{1,2}\.(?!\s*\d))(.+)")  # 번호 목록 줄. '11. 19.(목)' 같은 날짜로 시작하는 줄은 아님(조각 57)
CHIPS = re.compile(r"`[^`]+`(?:\s+`[^`]+`)*")  # 알약만 있는 줄(문서, 조각 89)
PAIR = re.compile(r"^\*\*(.+?)\*\*\s*(.*)$")  # 숫자 · 일정 항목 '**값** 설명'


def blocks(text: str) -> list:
    """마크다운 일부 -> [("h", 단계, 글) · ("li", 단, 글) · ("no", 단, "1. 글") · ("p", 글) · ("note", 글) · ("table", 줄들)]"""
    out, para, table = [], [], []

    def flush() -> None:
        if para:
            out.append(("p", " ".join(para)))
            para.clear()
        if table:
            rows = [[c.strip() for c in row.strip().strip("|").split("|")] for row in table if not SEP.match(row)]
            if rows:
                out.append(("table", rows))
            table.clear()

    for line in text.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        level = 2 if len(line) - len(line.lstrip()) >= 2 else 1
        m = re.match(r"(#{1,3})\s+(.*)", s)
        if s.startswith("|"):
            if para:
                flush()
            table.append(s)
            continue
        if table:
            flush()
        if not s:
            flush()
        elif m:
            flush()
            out.append(("h", len(m[1]), m[2].strip()))
        elif re.match(r"[-*+]\s+", s):
            flush()
            out.append(("li", level, re.sub(r"^[-*+]\s+", "", s)))
        elif n := NUM.match(s):
            flush()
            out.append(("no", level, f"{n[1]} {n[2]}"))
        elif s.startswith(">"):  # 발표 메모(문서에선 문단)
            flush()
            out.append(("note", s.lstrip(">").strip()))
        else:
            para.append(s)
    flush()
    return out


def runs(text: str) -> list:
    """**굵게**를 나눈 [(글, 굵게)]"""
    out, pos = [], 0
    for m in BOLD.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m[1], True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out or [("", False)]


def count_pages(pdf: Path) -> int | None:
    try:
        import pypdf
        return len(pypdf.PdfReader(str(pdf)).pages)
    except ImportError:
        n = len(PAGE.findall(pdf.read_bytes()))
        return n or None
    except Exception:  # noqa: BLE001  깨진 PDF: 못 셈(경고는 부르는 쪽)
        return None


def read(path: Path) -> str:
    """초안 · 목차 글. XML에 못 쓰는 제어 문자는 뺀다(PPT에서 붙여 넣은 줄바꿈 \\x0b · 쪽 넘김 \\x0c는 빈칸)"""
    return CONTROL.sub("", re.sub(r"[\x0b\x0c]", " ", path.read_text(encoding="utf-8", errors="replace")))


def leftover(texts) -> list:
    return sorted({m[0] for t in texts for m in PLACE.finditer(t)})


def fill_marks(paragraphs, marks: dict) -> None:
    """{{제목}} · {{부제}}는 글자 묶음(run) 하나 안에 있을 때만 바뀐다(갈라져 있으면 남은 자리표시로 경고)"""
    for p in paragraphs:
        for r in p.runs:
            for k, v in marks.items():
                if k in r.text:
                    r.text = r.text.replace(k, v)


def col_widths(rows: list, width: int, pt: float, full: bool = True) -> list:
    """표 열 너비(EMU): 열마다 가장 긴 글 폭(짧은 열은 그대로, 긴 열이 남은 폭을 나눔). full이면 합 = width(남으면 글 폭 비율로 늘림)"""
    cols = max(len(r) for r in rows)
    need = [int(max(text_w(plain(r[j]) if j < len(r) else "", pt) for r in rows) * FIT) + CELL_X for j in range(cols)]
    short = [n <= width / cols for n in need]
    fixed, rest = sum(n for n, s in zip(need, short) if s), sum(n for n, s in zip(need, short) if not s)
    if sum(need) <= width:
        widths = [int(n * width / sum(need)) for n in need] if full else need
    else:
        widths = [n if s else int(n * (width - fixed) / rest) for n, s in zip(need, short)]
    if full:
        widths[-1] += width - sum(widths)
    return widths


def make_docx(drafts: list, marks: dict, template: Path | None, out: Path, team: str = "", author: str = "", logo: Path | None = None) -> list:
    import docx
    from docx.oxml.ns import qn
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph

    doc, warnings = docx.Document(str(template) if template else None), []
    body = doc.element.body
    anchor = next((p for p in doc.paragraphs if p.text.strip() == "{{본문}}"), None) if template else None
    if template and anchor is None:  # 자리가 없으면 본문을 비우고 넣는다(쪽 설정 sectPr · 머리말 · 꼬리말은 남는다)
        for child in list(body):
            if child.tag != qn("w:sectPr"):
                body.remove(child)
    missing = set()

    def styled(name: str):
        try:
            return doc.styles[name]
        except KeyError:  # 서식에 없는 스타일은 본문 스타일로 넣고 경고
            missing.add(name)
            return None

    look = doc_look.Look(doc, anchor)
    levels = [b[:2] for t in drafts for b in blocks(t)]
    own = levels[:1] == [("h", 1)] and levels.count(("h", 1)) == 1  # 초안에 문서 제목(하나뿐인 맨 앞 #)이 있음
    if not template:  # 기본 서식: A4 · 글꼴 · 절 띠 · 꼬리말(조각 89)
        look.page(marks["{{제목}}"])
        for style, mark in (("Title", "{{제목}}"), ("Subtitle", "{{부제}}")):
            if marks[mark] and not own:
                look.text(doc.add_paragraph(style=style), marks[mark])
    names = look.names(team, author, logo) if team or author or logo else None
    if not template and not own:
        for p in doc.paragraphs[-1:]:  # 머리의 끝 줄 아래에(부제 · 이름 줄이 없으면 제목, 조각 90)
            look.rule(p)
    made, was = [names._p] if names else [], "h"  # 끝에 붙인 요소들(자리표시가 있으면 그 앞으로 옮긴다) · 앞 덩이 종류(표 꼴은 "t")

    def tabled(e) -> None:
        nonlocal was
        if was == "t":
            made.append(look.spacer())
            e.addprevious(made[-1])
        elif was != "h":  # 글 바로 아래 표
            Paragraph(made[-1], doc).paragraph_format.space_after = Pt(8)
        made.append(e)
        was = "t"

    for text in drafts:
        for group in joined(blocks(text)):
            b = group[0]
            if b[0] == "table":
                shape = doc_look.kind(b[1])
                if shape == "grid":
                    size = 9.5
                    long = [[max((plain(x) for x in doc_look.lines(c)), key=len) for c in r] for r in b[1]]
                    tabled(look.grid(b[1], col_widths(long, look.width, size)))
                else:
                    tabled(getattr(look, shape)(b[1]))
                continue
            if b[0] == "note":
                tabled(look.callout([x[1] for x in group]))
                continue
            if b[0] == "p" and CHIPS.fullmatch(b[1]):
                made.append(look.chips(b[1], 13 if was == "li" else 0))
                was = "p"
                continue
            name = {"h": f"Heading {b[1]}", "li": "List Bullet" if b[1] == 1 else "List Bullet 2",
                    "no": "List Number"}.get(b[0])
            p = doc.add_paragraph(style=styled(name) if name else None)
            if was == "t" and b[0] != "h":  # 표 바로 아래 글
                p.paragraph_format.space_before = Pt(8)
            was = b[0]
            if b[0] == "no":  # 번호는 글자로, Word 저절로 번호는 끔(사이에 표 · 글머리가 끼거나 절이 바뀌어도 적힌 번호 그대로)
                p._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = 0
                p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Pt(18 * b[1]), Pt(-18)
                p.add_run(b[2].split(" ", 1)[0] + "\t")
            look.text(p, KIND.sub("", b[-1]) if b[0] == "h" else b[-1].split(" ", 1)[1] if b[0] == "no" else b[-1])  # 장 유형 표시는 발표 자료에만
            made.append(p._p)
    if names and own:  # 초안의 제목 아래로
        made.insert(1, made.pop(0))
        made[0].addnext(made[1])
    if anchor is not None:
        for e in made:
            anchor._p.addprevious(e)
        body.remove(anchor._p)
    parts = [doc, *(x for s in doc.sections for x in (s.header, s.footer))]
    paragraphs = [p for part in parts for p in part.paragraphs]
    paragraphs += [p for part in parts for t in part.tables for row in t.rows for c in row.cells for p in c.paragraphs]
    fill_marks(paragraphs, marks)
    doc.core_properties.author = doc.core_properties.last_modified_by = ""
    doc.save(str(out))
    warnings += [f"서식에 없는 스타일(본문 스타일로 넣음): {n}" for n in sorted(missing)]
    return warnings + [f"남은 자리표시: {x}" for x in leftover(p.text for p in paragraphs)]


def joined(items: list) -> list:
    """이어진 > 줄을 상자 하나로 묶는다(굵은 제목으로 시작하는 줄은 새 상자)"""
    out = []
    for b in items:
        if b[0] == "note" and out and out[-1][0][0] == "note" and not doc_look.TITLE.fullmatch(b[1]):
            out[-1].append(b)
        else:
            out.append([b])
    return out


# 글상자 맞춤(조각 20-1): 글 폭은 글자 종류별 폭(em, 맑은 고딕 PC 실측을 반올림)으로 잰다. 받는 PC는 맑은 고딕,
# 서버 미리보기는 Noto Sans CJK KR(한글 폭은 둘 다 1em)이라 글꼴 파일 없이 근사하고 폭에 여유를 둔다
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 파일로 불러도(시험) 옆 모듈(deck_kit · style)을 찾게
import doc_look  # noqa: E402
from deck_kit import EM, PT, em, text_w, wrap  # noqa: E402,F401  글 폭 셈은 발표 자료 도우미와 같이(조각 27)

FIT, LINE, SPACE = 1.1, 1.35, 0.2  # 폭 여유 10% · 줄 높이(맑은 고딕 1.33em) · 문단 앞 간격(글자 크기 배)
GAP = 114300  # 글머리 상자와 표 사이(0.125in)
TABLE_PT = 18  # 표 글자 크기 상한(본문 1단보다 크지 않게)
CELL_X, CELL_Y = 2 * 91440, 2 * 45720  # 표 칸 안 여백(좌우 · 위아래 합)


def plain(text: str) -> str:
    return BOLD.sub(r"\1", text)


def make_pptx(drafts: list, marks: dict, template: Path | None, out: Path, mood: str = "") -> list:
    """##마다 1장. 장 유형(## 줄 끝 {간지} {2단} {숫자} {일정}, 표 하나 + 글 1줄 이하면 표 장, 그 밖은 글머리)마다 레이아웃을 골라
    채운다(조각 20-2). 서식이 없으면 분위기 서식(style.py)을 만든다. 글상자는 글에 맞추고(PowerPoint에서 고쳐도 따라가게 spAutoFit)
    쓰지 않은 자리표시는 지운다. 숫자 카드 · 일정은 테마 색 도형. > 줄은 발표 메모. 칸을 넘으면 '넘침' 경고"""
    import pptx
    import style
    from pptx.enum.dml import MSO_THEME_COLOR as TC
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.shapes import PP_PLACEHOLDER as PP
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    mood = mood or style.DEFAULT
    prs = pptx.Presentation(str(template)) if template else style.build(mood)
    pts = {"number": 36, "body": (20, 18, 16)} if template else style.MOODS[mood]  # 카드 · 일정 · 표 장 글 크기
    ids = prs.slides._sldIdLst
    for sld in list(ids)[1:]:  # 서식은 슬라이드 배치만 쓴다: 첫 장(표지)만 두고 지운다
        prs.part.drop_rel(sld.rId)
        ids.remove(sld)
    made_cover = not len(prs.slides)
    if made_cover:
        cover = prs.slides.add_slide(style.layout_for(prs, "cover"))
        cover.shapes.title.text = "{{제목}}"
        for ph in cover.placeholders:
            if ph.placeholder_format.type == PP.SUBTITLE:
                ph.text = "{{부제}}"
    for shape in prs.slides[0].shapes:
        if shape.has_text_frame:
            fill_marks(shape.text_frame.paragraphs, marks)

    def east_asian(paragraph) -> None:
        if template:
            return
        for r in paragraph.runs:  # 한글은 동아시아 글꼴 칸(a:ea)을 따로 넣는다
            r.font.name = FONT
            rpr = r._r.get_or_add_rPr()
            ea = rpr.find(qn("a:ea"))
            if ea is None:
                ea = copy.deepcopy(rpr.find(qn("a:latin")))
                ea.tag = qn("a:ea")
                rpr.find(qn("a:latin")).addnext(ea)
            ea.set("typeface", FONT)

    def inherited(shape, get):
        """장 자리표시 -> 레이아웃 -> 마스터 자리표시 차례로 get(요소)가 처음 준 값"""
        base = shape
        while base is not None:
            v = get(base._element)
            if v is not None:
                return v
            base = getattr(base, "_base_placeholder", None)
        return None

    def lvl(shape, level: int, get):
        """글 수준(0부터)의 서식 값: 자리표시 차례의 a:lstStyle, 없으면 마스터 글 스타일(p:txStyles)"""
        tag = f"a:lvl{level + 1}pPr"
        first = lambda xs: next((v for v in map(get, xs) if v is not None), None)  # noqa: E731
        v = inherited(shape, lambda e: first(e.xpath(f"./p:txBody/a:lstStyle/{tag}")))
        if v is None:
            kind = "titleStyle" if shape.placeholder_format.type in (PP.TITLE, PP.CENTER_TITLE) else "bodyStyle"
            v = first(shape.part.slide_layout.slide_master.element.xpath(f"./p:txStyles/p:{kind}/{tag}"))
        return v

    def size(shape, level: int) -> float:
        sz = lvl(shape, level, lambda e: next((r.get("sz") for r in e.findall(qn("a:defRPr"))), None))
        return int(sz) / 100 if sz else 18.0

    def body_attr(shape, name: str):
        return inherited(shape, lambda e: next((b.get(name) for b in e.xpath("./p:txBody/a:bodyPr")), None))

    def insets(shape) -> tuple[int, int]:
        """글상자 안 여백(좌우 합, 위아래 합)"""
        get = lambda name, d: int(body_attr(shape, name) or d)  # noqa: E731
        return get("lIns", 91440) + get("rIns", 91440), get("tIns", 45720) + get("bIns", 45720)

    def place(shape, x, y, w, h, one_line: bool) -> None:
        shape.left, shape.top, shape.width, shape.height = int(x), int(y), int(w), int(h)  # 넷 다 적어 레이아웃 값을 덮는다
        shape.text_frame.word_wrap = not one_line  # 한 줄 상자는 줄바꿈 없음 + 글에 맞춰 상자 크기 바뀜
        shape.text_frame.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT

    def fit_title(shape) -> bool:
        """제목 상자를 글에 맞춘다(정렬 · 세로 기준점 유지). 칸 높이를 넘으면 자리 그대로 두고 참"""
        text, pt = shape.text_frame.text, size(shape, 0)
        x, y, w, h = shape.left, shape.top, shape.width, shape.height
        dx, dy = insets(shape)
        need = int(text_w(text, pt) * FIT) + dx
        one = need <= w
        nw, nh = (need if one else w), int((1 if one else wrap(text, w - dx, pt)) * LINE * pt * PT) + dy
        if nh > h:
            place(shape, x, y, w, h, False)
            return True
        algn, anchor = lvl(shape, 0, lambda e: e.get("algn")) or "l", body_attr(shape, "anchor") or "t"
        nx = x if algn == "l" else x + w - nw if algn == "r" else x + (w - nw) // 2
        ny = y if anchor == "t" else y + h - nh if anchor == "b" else y + (h - nh) // 2
        place(shape, nx, ny, nw, nh, one)
        return False

    def fit_body(shape) -> int:
        """글머리 상자: 가장 긴 줄이 칸 폭의 60%보다 짧으면 그 폭으로, 높이는 줄 수에 맞춤 -> 상자 아래 끝"""
        x, y, w = shape.left, shape.top, shape.width
        dx, dy = insets(shape)
        rows = [(size(shape, p.level), int(lvl(shape, p.level, lambda e: e.get("marL")) or 0), p.text)
                for p in shape.text_frame.paragraphs]
        need = int(max(m + text_w(t, pt) for pt, m, t in rows) * FIT) + dx
        nw = need if need < w * 0.6 else w
        nh = dy + sum(int((wrap(t, nw - dx - m, pt) * LINE + SPACE) * pt * PT) for pt, m, t in rows)
        place(shape, x, y, nw, nh, False)
        return y + nh

    def add_table(slide, rows: list, x: int, y: int, width: int, pt: float, full: bool = False):
        """PowerPoint 표: 열 너비는 col_widths, 줄 높이는 줄 수에 맞춤"""
        cols = max(len(r) for r in rows)
        rows = [r + [""] * (cols - len(r)) for r in rows]
        widths = col_widths(rows, width, pt, full)
        heights = [int(max(wrap(plain(c), wd - CELL_X, pt) for c, wd in zip(r, widths)) * LINE * pt * PT) + CELL_Y
                   for r in rows]
        shape = slide.shapes.add_table(len(rows), cols, int(x), int(y), sum(widths), sum(heights))
        for j, wd in enumerate(widths):
            shape.table.columns[j].width = wd
        for i, (r, ht) in enumerate(zip(rows, heights)):
            shape.table.rows[i].height = ht
            for j, cell in enumerate(r):
                p = shape.table.cell(i, j).text_frame.paragraphs[0]
                for part, bold in runs(cell):
                    run = p.add_run()
                    run.text, run.font.size, run.font.bold = part, Pt(pt), True if bold else None
                east_asian(p)
        return shape

    def drop_empty(slide) -> None:
        for ph in list(slide.placeholders):  # 빈 "텍스트를 입력하십시오" 상자가 남지 않게
            if not (ph.has_text_frame and ph.text_frame.text.strip()):
                ph._element.getparent().remove(ph._element)

    def fill_list(shape, items: list) -> None:
        """글머리 상자에 [(단, 글)]: 단 -1(### 줄)은 굵은 1단"""
        frame = shape.text_frame
        for i, (level, item) in enumerate(items):
            p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            p.level = max(level, 0)
            for part, bold in runs(item):
                p.add_run().text = part
                p.runs[-1].font.bold = True if bold or level < 0 else None
            east_asian(p)

    def write(frame, lines: list, align=PP_ALIGN.CENTER) -> None:
        """글 도형 · 글상자에 [(글, pt, 굵게, 테마 색 또는 None)] 문단들"""
        frame.word_wrap = True
        for i, (text, pt, bold, color) in enumerate(lines):
            p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            p.alignment = align
            for part, b in runs(text):
                r = p.add_run()
                r.text, r.font.size, r.font.bold = part, Pt(pt), True if bold or b else None
                if color is not None:
                    r.font.color.theme_color = color
            east_asian(p)

    def lines_h(lines: list, width: int) -> int:
        """write로 넣을 문단들의 높이(안 여백 포함, 도형 · 글상자 기본 여백)"""
        return sum(int(wrap(plain(t), width - 182880, pt) * LINE * pt * PT) for t, pt, *_ in lines) + 91440

    def add_box(slide, x, y, w, lines: list, align=PP_ALIGN.CENTER):
        """글에 맞춘 글상자(폭 고정, 높이는 글에 따라감)"""
        box = slide.shapes.add_textbox(int(x), int(y), int(w), lines_h(lines, w))
        write(box.text_frame, lines, align)
        box.text_frame.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
        return box

    def add_shape(slide, prst, x, y, w, h, color):
        """테마 색 도형(기본 그림자 · 테두리 없음, PowerPoint [디자인 > 색]을 따라감)"""
        s = slide.shapes.add_shape(prst, int(x), int(y), int(w), int(h))
        st = s._element.find(qn("p:style"))
        if st is not None:
            s._element.remove(st)
        s.fill.solid()
        s.fill.fore_color.theme_color = color
        s.line.fill.background()
        return s

    def pair(text: str) -> tuple[str, str]:
        """'**값** 설명' -> (값, 설명). 꼴이 다르면 (글, '')"""
        m = PAIR.match(text)
        return (plain(m[1]), m[2].strip()) if m else (plain(text), "")

    def by_left(slide, kind: str) -> list:
        return sorted((p for p in slide.placeholders if style.ph_type(p) == kind), key=lambda p: p.left)

    if made_cover:
        for ph in cover.placeholders:
            if ph.has_text_frame and ph.text_frame.text:
                east_asian(ph.text_frame.paragraphs[0])
                fit_title(ph)
        drop_empty(cover)

    deck = []  # [{"title", "kind", "items": [(단, 글)], "tables": [줄들], "notes": [글]}], 단 -1은 ### 줄
    for text in drafts:
        for b in blocks(text):
            if b[0] == "h" and b[1] == 2:  # ##마다 1장
                m = KIND.search(b[2])
                deck.append({"title": KIND.sub("", b[2]), "kind": KINDS.get(m[1].strip()) if m else None,
                             "items": [], "tables": [], "notes": []})
            elif not deck or b[0] == "h" and b[1] == 1:  # 첫 ## 앞의 글 · 문서 제목 줄은 슬라이드에 넣지 않는다
                continue
            elif b[0] in ("table", "note"):
                deck[-1][b[0] + "s"].append([[" ".join(doc_look.lines(c)) for c in r] for r in b[1]] if b[0] == "table" else b[1])
            else:
                deck[-1]["items"].append((-1 if b[0] == "h" else 1 if b[0] in ("li", "no") and b[1] == 2 else 0, b[-1]))

    warnings = []
    cx, cy, cw, ch = style.content_rect(prs)  # 내용 칸: 숫자 · 일정 · 표 장은 이 안에서 나눈다
    for n, sd in enumerate(deck, len(prs.slides) + 1):
        items, kind = sd["items"], sd["kind"]
        groups = []  # 2단: [(### 글, [(단, 글)])]
        for level, item in items:
            if level < 0 or not groups:
                groups.append((item if level < 0 else "", []))
            if level >= 0:
                groups[-1][1].append((level, item))
        if kind is None:
            kind = "table" if len(sd["tables"]) == 1 and len(items) <= 1 else "bullets"
        if kind in ("numbers", "timeline") and not [1 for lv, _ in items if lv >= 0] or kind == "two" and (
                len(groups) != 2 or not all(g[0] for g in groups)) or kind == "section" and sd["tables"]:
            kind = "bullets"  # 꼴이 어긋난 장(검사가 따로 막음)은 글머리로 다 보여 준다
        slide = prs.slides.add_slide(style.layout_for(prs, kind))
        head = slide.shapes.title
        cols = by_left(slide, "obj") if kind == "two" else []
        if kind == "two" and len(cols) < 2:
            kind = "bullets"
        body = next((s for s in slide.placeholders if s.placeholder_format.idx == 1), None) if kind == "bullets" else None
        ax, ay, aw, ah = (body.left, body.top, body.width, body.height) if body is not None else (cx, cy, cw, ch)
        problems, y = [], ay
        if head is not None:
            head.text = sd["title"]
            east_asian(head.text_frame.paragraphs[0])
            if fit_title(head):
                problems.append("제목이 칸보다 김")
        pt = size(body, 0) if body is not None else pts["body"][0]
        if kind == "bullets" and body is not None and items:
            fill_list(body, items)
            y = fit_body(body) + GAP
        elif kind == "section":
            sub = next((p for p in slide.placeholders if p.placeholder_format.idx != 0), None)
            if sub is not None and items:
                fill_list(sub, [(0, t) for _, t in items])
                if fit_title(sub):
                    problems.append("글이 칸보다 김")
        elif kind == "two":
            heads = by_left(slide, "body")
            ay, ah = cols[0].top, cols[0].height
            for i, (name, rows) in enumerate(groups):
                if len(heads) >= 2:
                    heads[i].text = name
                    east_asian(heads[i].text_frame.paragraphs[0])
                    fit_title(heads[i])
                else:  # 머리 칸이 없는 2단 레이아웃: 머리는 굵은 첫 줄
                    rows = [(-1, name), *rows]
                fill_list(cols[i], rows)
                y = max(y, fit_body(cols[i]) + GAP)
        elif kind == "numbers":  # 카드 n개: 내용 칸 폭을 n등분(간격 0.3in), 높이는 가장 긴 카드에 맞춤
            cards = [[(v, pts["number"], True, TC.ACCENT_1), *([(d, pts["body"][1], False, TC.TEXT_1)] if d else [])]
                     for v, d in (pair(t) for lv, t in items if lv >= 0)]
            gap = int(0.3 * 914400)
            w = (cw - gap * (len(cards) - 1)) // len(cards)
            h = max(lines_h(c, w) for c in cards) + int(0.4 * 914400)
            top = cy + max(0, (ch - h) // 2)
            for i, c in enumerate(cards):
                card = add_shape(slide, MSO_SHAPE.RECTANGLE, cx + i * (w + gap), top, w, h, TC.BACKGROUND_2)
                card.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                write(card.text_frame, c)
            y = top + h + GAP
        elif kind == "timeline":  # 가로 선 + 점 n개 + 점 아래 '시기 · 할 일' 글상자, 칸 폭을 n등분
            stops = [[(v, pts["body"][0], True, TC.ACCENT_1), *([(d, pts["body"][1], False, TC.TEXT_1)] if d else [])]
                      for v, d in (pair(t) for lv, t in items if lv >= 0)]
            slot, dot, pad, bar = cw // len(stops), int(0.28 * 914400), int(0.1 * 914400), int(0.05 * 914400)
            lh = max(lines_h(m, slot - pad) for m in stops)
            top = cy + max(0, (ch - dot - pad - lh) // 2)
            if len(stops) > 1:
                add_shape(slide, MSO_SHAPE.RECTANGLE, cx + slot // 2, top + (dot - bar) // 2, slot * (len(stops) - 1), bar,
                          TC.ACCENT_1)
            for i, m in enumerate(stops):
                add_shape(slide, MSO_SHAPE.OVAL, cx + slot * i + (slot - dot) // 2, top, dot, dot, TC.ACCENT_1)
                add_box(slide, cx + slot * i + pad // 2, top + dot + pad, slot - pad, m)
            y = top + dot + pad + lh + GAP
        elif kind == "table":  # 글 1줄은 표 위, 표는 내용 칸 폭 전체
            if items:
                y = add_box(slide, cx, cy, cw, [(items[0][1], pt, False, None)], PP_ALIGN.LEFT).height + cy + GAP
            t = add_table(slide, sd["tables"][0], cx, y, cw, min(TABLE_PT, pt), full=True)
            y = t.top + t.height + GAP
        for rows in sd["tables"] if kind != "table" else []:
            t = add_table(slide, rows, ax, y, aw, min(TABLE_PT, pt))
            y = t.top + t.height + GAP
        if sd["notes"]:
            notes = slide.notes_slide.notes_text_frame
            notes.text = "\n".join(sd["notes"])
            for p in notes.paragraphs:
                east_asian(p)
        drop_empty(slide)
        if y - GAP > ay + ah:
            problems.append(f"글 · 표가 칸보다 약 {math.ceil((y - GAP - ay - ah) / (LINE * pt * PT))}줄 김")
        if problems:
            warnings.append(f"넘침: {n}장 '{sd['title']}' {' · '.join(problems)}")
    prs.core_properties.author = prs.core_properties.last_modified_by = ""
    prs.save(str(out))
    texts = [p.text for s in prs.slides for shape in s.shapes if shape.has_text_frame for p in shape.text_frame.paragraphs]
    return warnings + [f"남은 자리표시: {x}" for x in leftover(texts)]


def to_pdf(doc: Path, out: Path) -> tuple[Path | None, str | None]:
    """LibreOffice로 PDF(사용자 프로필은 작업마다 TMPDIR 아래). 없거나 실패면 (None, 경고)"""
    soffice = shutil.which("soffice")
    if soffice is None:
        return None, "soffice 없음: PDF · 쪽 수는 윈도우에서 확인"
    profile = Path(os.environ.get("TMPDIR") or out) / "lo_profile"
    try:
        subprocess.run([soffice, "--headless", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf",
                        "--outdir", str(out), str(doc)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=SOFFICE_S, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"PDF 변환 실패({type(e).__name__}): 쪽 수는 윈도우에서 확인"
    pdf = doc.with_suffix(".pdf")
    return (pdf, None) if pdf.is_file() else (None, "PDF 변환 결과가 없음: 쪽 수는 윈도우에서 확인")


def to_pngs(pdf: Path, out: Path) -> None:
    """장 그림 out/pages/p-<n>.png(디자인 칸 미리보기, 긴 변 1280, 200장까지). pdftoppm이 없거나 실패하면
    그림 없이 지나간다"""
    exe = shutil.which("pdftoppm")
    if exe is None:
        return
    try:
        (out / "pages").mkdir(exist_ok=True)
        subprocess.run([exe, "-png", "-scale-to", "1280", "-l", "200", str(pdf), str(out / "pages" / "p")],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError):
        shutil.rmtree(out / "pages", ignore_errors=True)  # 만들다 만(잘린) 그림은 내지 않는다


def to_html(out: Path, name: str) -> str | None:
    """장 그림을 한 파일에 넣은 out/<이름>.html(조각 49): 스크립트 · 글 없이 그림만 아래로 이어 붙인다. 그림이 없으면 None"""
    shots = sorted((out / "pages").glob("p-*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem)))
    if not shots:
        return None
    body = "\n".join(f'<img alt="{i}" src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}">'
                     for i, p in enumerate(shots, 1))
    (out / f"{name}.html").write_text(
        f'<!DOCTYPE html>\n<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{html.escape(name)}</title><style>body{{margin:0;background:#18181b}}"
        f"img{{display:block;width:100%;max-width:1280px;margin:0 auto 16px}}</style></head><body>\n{body}\n</body></html>\n",
        encoding="utf-8")
    return f"{name}.html"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
        name, slides = cfg["project"], cfg["slides"]
        if not (isinstance(name, str) and NAME.fullmatch(unicodedata.normalize("NFC", name)) and type(slides) is bool
                and all(isinstance(cfg[k], str) and os.path.isabs(cfg[k]) for k in ("root", "store"))):
            raise ValueError
        name = unicodedata.normalize("NFC", name)
        work, keep = Path(cfg["root"]) / name, Path(cfg["store"]) / name
        if not (work.is_dir() and keep.is_dir()):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        print("config · 프로젝트 폴더가 맞지 않습니다", file=sys.stderr)
        return 2
    team, author = (" ".join(str(cfg.get(k) or "").split()) for k in ("team", "author"))
    logo = Path(cfg["logo_dir"]) / "on-light.png" if cfg.get("logo") is True and cfg.get("logo_dir") else None  # 종이는 밝은 바탕
    out, ext = Path(a.out), "pptx" if slides else "docx"
    files = [p for p in sorted((work / "draft").glob("[0-9][0-9]_*.md"))
             if p.is_file() and p.read_text(encoding="utf-8", errors="replace").strip()]
    drafts = [read(p) for p in files]
    toc = read(work / "toc.md") if (work / "toc.md").is_file() else ""
    lines = [line.strip() for line in toc.splitlines() if line.strip()]
    head = {}  # 첫 줄(제목) 아래 첫 # 줄 앞의 '분위기:' · '부제:' 줄(조각 20-2)
    for line in lines[1:]:
        if line.startswith("#"):
            break
        key, sep, value = line.partition(":")
        if sep and key.strip() in ("분위기", "부제"):
            head.setdefault(key.strip(), value.strip())
    marks = {"{{제목}}": (lines[0].lstrip("#").strip() if lines else "") or name, "{{부제}}": head.get("부제", "")}
    template = next(iter(sorted((keep / "template").glob(f"*.{ext}"))), None)
    doc = out / f"{name}.{ext}"
    print(json.dumps({"progress": 0.1, "msg": f"초안 {len(files)}개"}), flush=True)
    if slides:
        import style
        mood, problem = style.pick(head.get("분위기")) if template is None else ("", None)
        warnings = make_pptx(drafts, marks, template, doc, mood) + ([problem] if problem else [])
    else:
        lost = logo is not None and (logo.is_symlink() or not logo.is_file())
        warnings = make_docx(drafts, marks, template, doc, team, author, None if lost else logo)
        warnings += ["로고 없음: 서버에 로고 파일이 없어 로고 없이 만듦"] if lost else []
    print(json.dumps({"progress": 0.6, "msg": doc.name}), flush=True)
    pdf, problem = to_pdf(doc, out)
    pages = count_pages(pdf) if pdf else None
    page = None
    if pdf:
        to_pngs(pdf, out)
        page = to_html(out, name)
    if problem:
        warnings.append(problem)
    elif pages is None:
        warnings.append("쪽 수를 세지 못함: 윈도우에서 확인")
    print(json.dumps({"result": {"pages": pages, "files": [doc.name, *([pdf.name] if pdf else []), *([page] if page else [])],
                                 "warnings": warnings, "inputs": [p.name for p in files]}}), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ImportError as e:  # python-docx · python-pptx가 없다(uv sync 전)
        print(f"문서 라이브러리 없음: {e}", file=sys.stderr)
        sys.exit(1)
