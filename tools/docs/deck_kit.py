"""발표 자료 도우미(조각 27): 디자인 세션이 쓰는 deck/build.py가 골라 쓴다(엄격 칸 안, python-pptx만). convert.py도 글 폭 셈을 쓴다

- 글 폭은 맑은 고딕 기준 어림(한글 1em · 숫자 0.55em ...). 굵게는 1.07배
- 모양 도우미는 모두 글상자 · 도형 · 표(그림 없음)이고 한글 글꼴(라틴 · 동아시아 칸)을 함께 넣는다
- 장 틀(frame · side) · 표지(cover) · 위치 칸(locator) · 구조 부품(colored_line · anatomy · compare · columns · axis · tree)은 kit에서만 쓴다(조각 47).
  SEG = [(글, 칸 이름, 구역 색, 선택 칸인가), ...], 칸 사이 구분자 sep은 글 하나 또는 len(SEG) - 1개 목록(이으면 원문)
"""
import copy
import json
import re
import unicodedata
from pathlib import Path

FONT = "맑은 고딕"
IN, PT = 914400, 12700  # EMU / in · EMU / pt
W, H = 12192000, 6858000  # 16:9(13.333 x 7.5in)
LINE, BOLD, PAD = 1.35, 1.07, 0.15  # 줄 높이(글자 크기 배) · 굵게 폭 · 상자 여유
INSET_X, INSET_Y = 2 * 91440, 2 * 45720  # 글상자 안 여백(좌우 · 위아래 합, 기본값)
EM = {"wide": 1.0, "digit": 0.55, "upper": 0.63, "lower": 0.5, "space": 0.35, "other": 0.4}

# 저채도 바탕 · 흰 카드 · 주조(dark: 표지 · 단계 · 진행) + 강조(accent: 칩 · 고리 · 핵심) + 경고(warn: 기한 · 마감 · 주의만).
# soft = 주의 상자 바탕(warn의 아주 연한 색). 이름은 doc_common_rules.md 분위기와 같음. 조각 45(12-19 기준 덱 비교)
PALETTES = {
    "공공 · 보고": {"bg": "F4F6F9", "card": "FFFFFF", "ink": "1F2A37", "sub": "5B6573", "line": "D5DAE1",
                  "accent": "2F5597", "accent2": "C9A227", "dark": "1B2431", "warn": "E8590C", "soft": "FFF1E8"},
    "사무 · 개발": {"bg": "F3F5F6", "card": "FFFFFF", "ink": "1F2933", "sub": "52606D", "line": "D3D9DE",
                  "accent": "1F8577", "accent2": "5C6BC0", "dark": "1B2431", "warn": "E8590C", "soft": "FFF1E8"},
    "제품 · 소개": {"bg": "F6F4F1", "card": "FFFFFF", "ink": "1E2229", "sub": "5F646B", "line": "DDD8D2",
                  "accent": "E8590C", "accent2": "1E2229", "dark": "1E2229", "warn": "C2410C", "soft": "FDF0E9"},
    "교육 · 강의": {"bg": "F5F7F2", "card": "FFFFFF", "ink": "263238", "sub": "56635B", "line": "D6DDD3",
                  "accent": "1F8577", "accent2": "C85A24", "dark": "1E2A33", "warn": "E8590C", "soft": "FFF1E8"},
}
# 구역 색(내용이 실제로 구역으로 나뉠 때만: 파일 이름 칸 묶음 · 파이프라인 단계). 저채도, 흰 글 대비 4.5:1 이상
GROUPS = ["C85A24", "1F8577", "3D5A80", "A2741A", "66788A"]


def em(ch: str) -> float:
    if ch == "\u00b7":  # 가운뎃점: east_asian_width는 'A'지만 맑은 고딕 실측 0.24 ~ 0.28em(조각 47, PowerPoint 20pt)
        return EM["other"]
    if unicodedata.east_asian_width(ch) in "WFA":  # 한글 · 한자 · □ ○ 같은 기호
        return EM["wide"]
    if ch in " \u00a0":
        return EM["space"]
    if ch.isascii() and ch.isdigit():
        return EM["digit"]
    if ch.isascii() and ch.isalpha():
        return EM["upper" if ch.isupper() else "lower"]
    return EM["other"]


def text_w(text: str, pt: float) -> int:
    """글 폭(EMU)"""
    return int(sum(map(em, text)) * pt * PT)


WORD = re.compile(r"(?:[^\s]|\u00a0)+[ \t]*")  # 낱말 + 뒤 빈칸: 붙임표 없는 빈칸(U+00A0)으로 묶인 것은 한 낱말(조각 47, 만들기가 묶음)
# 만들기(deck.py no_word_break)가 글 조각마다 붙임표 없는 빈칸으로 묶는 자리(조각 47, 8바퀴 심사): 가운뎃점 열거는 짧은 갈래(낱말
# 3개 · 12자 안)를 한 덩이로, 가운뎃점은 앞 갈래에 붙이고 그 뒤에서만 줄을 바꿈(12바퀴 심사 3명: '환경 / 저장') · 숫자 뒤 라틴
# 단위(2 rps)는 숫자에 · 끝 낱말이 한글 1 ~ 2자 · 영문 숫자 1 ~ 2자(ON)면 앞 낱말에(외톨이 줄 막기). kit 줄 셈도 같은 묶음으로 센다
DOT = " \u00b7 "
GLUE = ((re.compile(r"[^\n\v]*" + DOT + r"[^\n\v]*"), lambda m: _items(m[0])), (re.compile(r"(\d) (?=[A-Za-z%]{1,4}(?![A-Za-z]))"), "\\1\u00a0"),
        (re.compile(r"(?<=\S) (?=(?:[가-힣]{1,2}|[A-Za-z0-9]{1,2})[.,)'’\"]?(?![^\n\v]))"), "\u00a0"),
        (re.compile(r"(?<=[가-힣]) 수 (?=[있없])"), "\u00a0수\u00a0"),  # '걸릴 수 있는'은 한 덩이(11바퀴 심사 3명: '걸릴 수 / 있는')
        (re.compile(r"(?<=[)일]) (?=\d{1,2}:\d{2})"), "\u00a0"))  # '19.(목) 10:00'은 한 덩이(14바퀴 심사 2명: '(목) / 10:00')


def _items(line: str) -> str:
    """가운뎃점 열거 한 줄: 짧은 갈래(낱말 3개 · 12자 안)는 붙임표 없는 빈칸으로 묶고, 가운뎃점은 앞 갈래에 붙임"""
    out = [s.replace(" ", "\u00a0") if 1 < len(s.split(" ")) <= 3 and len(s) <= 12 else s for s in line.split(DOT)]
    return "\u00a0\u00b7 ".join(out)


def glue(text: str, width: int = 0, pt: float = 0) -> str:
    """GLUE 묶기. width(EMU, 글이 놓일 안 폭) · pt를 주면 폭의 93%를 넘는 묶음은 풂(PowerPoint는 줄보다 넓은 묶음을 글자 중간에서
    끊음: '클 / 릭', 조각 47 검토 실측)"""
    out = text
    for pat, to in GLUE:
        out = pat.sub(to, out)
    if width and out != text:
        out = WORD.sub(lambda m: _fit(m[0], width * 0.93, pt), out)
    return out


def _fit(unit: str, room: float, pt: float) -> str:
    """폭을 넘는 묶음은 풂"""
    return unit.replace("\u00a0", " ") if "\u00a0" in unit and text_w(unit.rstrip(), pt) > room else unit


def hang_bullet(p, hang: int, char: str = "\u2022") -> None:
    """문단을 글머리(buChar) + 걸린 들여쓰기로(10바퀴 심사 3명: 둘째 줄이 글머리 아래로 감김): 첫 줄 글머리, 둘째 줄부터 글 시작에"""
    from pptx.oxml.ns import qn
    ppr = p._p.get_or_add_pPr()
    ppr.set("marL", str(int(hang)))
    ppr.set("indent", str(-int(hang)))
    bu = ppr.makeelement(qn("a:buChar"), {"char": char})
    after = next((c for c in ppr if c.tag in (qn("a:tabLst"), qn("a:defRPr"), qn("a:extLst"))), None)
    if after is None:
        ppr.append(bu)
    else:
        after.addprevious(bu)


def wrap(text: str, width: int, pt: float) -> int:
    """width(EMU) 안의 줄 수: 띄어쓰기 단위로 넘기고, 한 낱말이 폭보다 길면 글자 단위로 끊는다"""
    width, lines, cur = max(int(width), int(pt * PT)), 1, 0
    for word in WORD.findall(glue(text, width, pt)):
        tight, w = text_w(word.rstrip(), pt), text_w(word, pt)
        if cur and cur + tight > width:
            lines, cur = lines + 1, 0
        while tight > width:
            lines, tight, w = lines + 1, tight - width, w - width
        cur += w
    return lines


def fit_box(text: str, pt: float, bold: bool = False, pad: float = PAD) -> tuple[int, int]:
    """글에 맞는 상자 (폭, 높이) EMU: 줄마다 가장 긴 폭 x (굵게 1.07) x (1 + 여유) + 안 여백. 줄은 '\\n'으로만 나눈다"""
    lines = text.split("\n")
    w = max(text_w(x, pt) for x in lines) * (BOLD if bold else 1) * (1 + pad)
    return int(w) + INSET_X, int(len(lines) * pt * LINE * PT) + INSET_Y


def line_h(pt: float, lines: int = 1) -> int:
    """글 lines줄이 들어가는 글상자 높이(EMU, 안 여백 포함)"""
    return int(lines * pt * LINE * PT) + INSET_Y


def rgb(hexstr: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(hexstr)


def korean(font, name: str = FONT) -> None:
    """글꼴을 라틴 · 동아시아 칸에 함께(한글이 윈도우에서 다른 글꼴로 바뀌지 않게). font = run.font 또는 paragraph.font"""
    from pptx.oxml.ns import qn
    font.name = name
    rpr = font._rPr
    latin = rpr.find(qn("a:latin"))
    ea = rpr.find(qn("a:ea"))
    if ea is None:
        ea = copy.deepcopy(latin)
        ea.tag = qn("a:ea")
        latin.addnext(ea)
    ea.set("typeface", name)


def add_text(slide, x, y, w, h, text: str, pt: float, bold: bool = False, color: str = "1F2A37", align: str = "l",
             anchor: str = "t"):
    """글상자(줄바꿈 켬 · 자동 맞춤 끔). '\\n'마다 문단. align l · c · r, anchor t · m · b"""
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Pt
    box = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = box.text_frame
    tf.word_wrap, tf.auto_size = True, MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[anchor]
    for i, line in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
        run = p.add_run()
        run.text = line
        run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), bold, rgb(color)
        korean(run.font)
    return box


TAB_MAX = 10  # 진행 알약 글 길이(번호 포함)


def bullets(slide, x, y, w, items: list, pt: float = 16, color: str = "1F2A37", gap: float = 0.5, numbered: bool = False,
            mark: str = "1B2431", sub: str = "5B6573") -> int:
    """글머리 목록(10바퀴 심사 3명: 글머리마다 글상자를 따로 놓으면 간격이 들쭉날쭉 · 둘째 줄이 글머리 아래로). items = 글 또는
    [(글, 굵게, 색), ...] 조각 목록. 글머리는 한 글상자에 문단마다 '•'(걸린 들여쓰기 · 문단 사이 pt x gap), numbered면 줄마다
    번호 원(mark 색, 흰 번호) + 글(같은 간격). numbered의 (제목, 설명) 글 둘은 굵은 제목 + 아래 설명(sub 색, pt - 2) 두 단
    (13바퀴 심사 3명: 번호 옆 긴 문장이 PowerPoint에서 꼬리만 남기고 꺾임, 기준 덱은 두 단). 아래 끝 y"""
    from pptx.util import Pt
    pair = lambda t: isinstance(t, tuple) and len(t) == 2 and all(isinstance(x, str) for x in t)
    if numbered and any(pair(t) for t in items):
        return _steps(slide, x, y, w, items, pt, color, gap, mark, sub)
    runs = [[(t, False, color)] if isinstance(t, str) else list(t) for t in items]
    eff = lambda r: pt * (BOLD if any(b for _, b, _ in r) else 1)
    plain = lambda r: "".join(t for t, _, _ in r)
    step, one = int(pt * gap * PT), int(pt * LINE * PT)

    def fill(p, r):
        for t, b, c in r:
            run = p.add_run()
            run.text = t
            run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), b, rgb(c)
            korean(run.font)
    if not numbered:
        hang = int(pt * 1.1 * PT)
        n = [wrap(plain(r), int(w) - INSET_X - hang, eff(r)) for r in runs]
        box = add_text(slide, x, y, w, sum(n) * one + step * (len(runs) - 1) + INSET_Y, "", pt)
        tf = box.text_frame
        for i, r in enumerate(runs):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            if i == 0:
                for old in list(p.runs):
                    old._r.getparent().remove(old._r)
            fill(p, r)
            hang_bullet(p, hang)
            if i < len(runs) - 1:
                p.space_after = Pt(pt * gap)
        return box.top + box.height
    d, sp = int(one * 0.85), int(0.12 * IN)
    ry = int(y)
    for i, r in enumerate(runs):
        tw = int(w) - d - sp
        h = line_h(pt, wrap(plain(r), tw - INSET_X, eff(r)))
        badge(slide, x, ry + INSET_Y // 2 + (one - d) // 2, d, str(i + 1), mark, pt=max(12, round(pt * 0.75)))
        box = add_text(slide, int(x) + d + sp, ry, tw, h, "", pt)
        p = box.text_frame.paragraphs[0]
        for old in list(p.runs):
            old._r.getparent().remove(old._r)
        fill(p, r)
        ry += h + step
    return ry - step


def _steps(slide, x, y, w, items, pt, color, gap, mark, sub) -> int:
    """bullets(numbered)의 두 단 꼴: 줄마다 번호 원 + 굵은 제목 한 줄 + 설명(sub 색, pt - 2). 글 하나는 제목만"""
    from pptx.util import Pt
    one, d, sp, step = int(pt * LINE * PT), int(pt * LINE * PT * 0.85), int(0.12 * IN), int(pt * gap * PT)
    ry, tw = int(y), int(w) - int(pt * LINE * PT * 0.85) - int(0.12 * IN)
    for i, t in enumerate(items):
        title, desc = t if isinstance(t, tuple) else (t, "")
        n1 = wrap(title, tw - INSET_X, pt * BOLD)
        n2 = wrap(desc, tw - INSET_X, pt - 2) if desc else 0
        h = line_h(pt, n1) + (line_h(pt - 2, n2) - INSET_Y if n2 else 0)
        badge(slide, x, ry + INSET_Y // 2 + (one - d) // 2, d, str(i + 1), mark, pt=max(12, round(pt * 0.75)))
        bw = min(tw, max(text_w(title, pt * BOLD), text_w(desc, pt - 2) if desc else 0) + INSET_X + int(0.05 * IN))
        tf = add_text(slide, int(x) + d + sp, ry, bw, h, title, pt, True, color).text_frame  # 글에 맞춘 폭(넓은 글상자 알림)
        if desc:
            p = tf.add_paragraph()
            run = p.add_run()
            run.text = desc
            run.font.size, run.font.bold, run.font.color.rgb = Pt(pt - 2), False, rgb(sub)
            korean(run.font)
        ry += h + step
    return ry - step


def _dash(shape, color: str) -> None:
    """선택 · 조건부 칸 테두리: color 1.5pt 점선(a:prstDash dash). 덱 전체에서 이 하나(흰 채움 + 구역 색 점선 + 구역 색 글)"""
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    from pptx.util import Pt
    shape.line.color.rgb, shape.line.width = rgb(color), Pt(1.5)
    shape.line.dash_style = MSO_LINE_DASH_STYLE.DASH


def card(slide, x, y, w, h, fill: str = "FFFFFF", line: str | None = "D5DAE1", radius: float = 0.06,
         dashed: bool = False):
    """카드(글 없음, 그림자 없음, radius 0이면 각진 판). 글은 그 위에 stack · add_text로. dashed면 테두리를 line 색 1.5pt 점선(line 없으면 ValueError)"""
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Pt
    if dashed and not line:
        raise ValueError("점선 카드는 line 색이 있어야 함")
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, int(x), int(y), int(w), int(h))
    if radius:
        shape.adjustments[0] = radius
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(fill)
    if line and dashed:
        _dash(shape, line)
    elif line:
        shape.line.color.rgb, shape.line.width = rgb(line), Pt(0.75)
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def callout(slide, x, y, w, h, text: str, pt: float = 16, accent: str = "2F5597", fill: str = "EEF2F7",
            ink: str = "1F2A37"):
    """주의 · 결론 띠: 연한 바탕 + 왼쪽 강조 막대 + 글"""
    from pptx.enum.shapes import MSO_SHAPE
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(x), int(y), int(w), int(h))
    band.fill.solid()
    band.fill.fore_color.rgb = rgb(fill)
    band.line.fill.background()
    band.shadow.inherit = False
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(x), int(y), int(0.08 * IN), int(h))
    bar.fill.solid()
    bar.fill.fore_color.rgb = rgb(accent)
    bar.line.fill.background()
    bar.shadow.inherit = False
    pad = int(0.25 * IN)
    return add_text(slide, x + pad, y, w - pad - int(0.1 * IN), h, text, pt, color=ink, anchor="m")


def _border(cell, color: str | None) -> None:
    """칸 테두리: 위 · 아래만 얇은 가로선(color 없으면 없음), 세로선 없음"""
    from lxml import etree
    from pptx.oxml.ns import qn
    tc_pr = cell._tc.get_or_add_tcPr()
    for side in ("L", "R", "T", "B"):
        old = tc_pr.find(qn(f"a:ln{side}"))
        if old is not None:
            tc_pr.remove(old)
    for i, side in enumerate(("L", "R", "T", "B")):
        ln = etree.Element(qn(f"a:ln{side}"))
        if side in ("T", "B") and color:
            ln.set("w", "9525")
            fill = etree.SubElement(ln, qn("a:solidFill"))
            etree.SubElement(fill, qn("a:srgbClr")).set("val", color)
        else:
            ln.set("w", "0")
            etree.SubElement(ln, qn("a:noFill"))
        tc_pr.insert(i, ln)  # 테두리는 채우기보다 앞(스키마 차례)


def minimal_table(slide, x, y, w, rows: list, pt: float = 14, head: str = "EEF1F5", line: str = "D5DAE1",
                  ink: str = "1F2A37", col_w: list | None = None, row_h: int | None = None):
    """미니멀 표: 연한 머리 줄 · 얇은 가로선 · 세로선 · 줄무늬 없음. rows = [[칸 글, ...], ...](첫 줄이 머리)"""
    from pptx.oxml.ns import qn
    from pptx.util import Pt
    n_rows, n_cols = len(rows), max(len(r) for r in rows)
    row_h = row_h or int(pt * LINE * PT) + 2 * 91440
    frame = slide.shapes.add_table(n_rows, n_cols, int(x), int(y), int(w), row_h * n_rows)
    table = frame.table
    pr = table._tbl.tblPr
    pr.set("firstRow", "0")
    pr.set("bandRow", "0")
    style = pr.find(qn("a:tableStyleId"))
    if style is not None:
        style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # 스타일 없음 · 눈금 없음
    widths = col_w or [int(w) // n_cols] * n_cols
    for i, cw in enumerate(widths):
        table.columns[i].width = int(cw)
    for r, row in enumerate(rows):
        table.rows[r].height = row_h
        for c in range(n_cols):
            cell = table.cell(r, c)
            cell.text = str(row[c]) if c < len(row) else ""
            cell.margin_left = cell.margin_right = int(0.1 * IN)
            cell.margin_top = cell.margin_bottom = int(0.05 * IN)
            _border(cell, line)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(head if r == 0 else "FFFFFF")
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), r == 0, rgb(ink)
                    korean(run.font)
    return frame


def stack(slide, x, y, w, items: list, h: int = 0, gap: float = 0.35, align: str = "l", anchor: str = "t", bullet: str = ""):
    """글 여러 층(제목 · 설명)을 글상자 하나에: items = [(글, pt, 굵게, 색), ...]. 층 사이는 다음 층 pt x gap이라 제목이 한 줄이든 두 줄이든
    틈이 같다(조각 70: 제목 자리를 두 줄로 잡아 한 줄 제목 아래가 벌어짐). h 없으면 글 높이. bullet이면 층마다 그 글머리. 글상자"""
    from pptx.util import Pt
    hang = lambda pt: int(pt * 1.4 * PT) if bullet else 0
    need = sum(int(_lines(t, int(w) - hang(pt), pt, b) * pt * LINE * PT) for t, pt, b, _ in items)
    need += sum(int(pt * gap * PT) for _, pt, _, _ in items[1:]) + INSET_Y
    box = add_text(slide, x, y, w, max(int(h), need), "\n".join(t for t, *_ in items), items[0][1], align=align, anchor=anchor)
    paras = iter(box.text_frame.paragraphs)
    for i, (text, pt, bold, color) in enumerate(items):
        for j, _ in enumerate(text.split("\n")):
            p = next(paras)
            for run in p.runs:
                run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), bold, rgb(color)
            if i and j == 0:
                p.space_before = Pt(pt * gap)
            if bullet and j:  # 넣은 줄바꿈의 둘째 줄은 새 항목이 아님: 들여쓰기만
                p._p.get_or_add_pPr().set("marL", str(hang(pt)))
            elif bullet:
                hang_bullet(p, hang(pt), bullet)
    return box


def flow(slide, x, y, w, items: list, accent: str = "2F5597", ink: str = "1F2A37", sub: str = "5B6573", off: str = "66788A",
         pt: float = 18, gap: int = int(0.16 * IN)) -> int:
    """가로 차례(카드 없음): 이어지는 화살표 띠 안에 번호, 그 아래 제목 · 설명(stack). items = [(제목, 설명, 맡은 쪽 이름 또는 ""), ...].
    맡은 쪽이 있는 단계만 accent 띠 + 띠 위에 그 이름 글(번호와 다른 꼴: 조각 70). 아래 끝 y"""
    from pptx.enum.shapes import MSO_SHAPE
    n, bh = len(items), int(0.46 * IN)
    cw = (int(w) - gap * (n - 1)) // n
    top = int(y) + (line_h(14) if any(i[2] for i in items) else 0)
    end = top
    for i, (title, desc, who) in enumerate(items):
        cx, color = int(x) + i * (cw + gap), accent if who else off
        if who:
            _text(slide, cx, y, cw, who, 14, True, accent)
        _label(_shape(slide, MSO_SHAPE.PENTAGON, cx + INSET_X // 2, top, cw - INSET_X // 2, bh, color), str(i + 1), 16, "FFFFFF")
        layers = [(title, pt, True, accent if who else ink)] + ([(desc, pt - 3, False, sub)] if desc else [])
        box = stack(slide, cx, top + bh + int(0.12 * IN), cw, layers)
        end = max(end, box.top + box.height)
    return end


def rows(slide, x, y, w, items: list, h: int = 0, accent: str = "2F5597", ink: str = "1F2A37", sub: str = "5B6573",
         line: str = "D5DAE1", pt: float = 18, head: float = 0.36, numbered: bool = True) -> int:
    """번호 줄(카드 없음): 큰 번호 글 · 굵은 머리(폭의 head) · 오른쪽 글, 줄 사이에만 얇은 선. items = [(머리, 글), ...](위험 -> 대책,
    조건 -> 처리처럼 짝인 것. 머리와 글 자리가 뜻을 가르니 '대응' 같은 이름표를 달지 않는다). h는 전체 높이(없으면 글에 맞춤). 아래 끝 y"""
    x, y, w, n = int(x), int(y), int(w), len(items)
    nw = int(0.75 * IN) if numbered else 0
    hw = int((w - nw) * head)
    tw = w - nw - hw - int(0.3 * IN)
    need = [max(line_h(pt, _lines(a, hw, pt, True)), line_h(pt - 2, _lines(b, tw, pt - 2)), line_h(28) if numbered else 0) + int(0.3 * IN)
            for a, b in items]
    _floor(y + max(int(h), sum(need)), "번호 줄")
    extra = max(0, (int(h) - sum(need)) // n)
    for i, (a, b) in enumerate(items):
        rh = need[i] + extra
        if i:
            _line(slide, x + INSET_X // 2, y, x + w, y, line, 0.75)  # 글 왼쪽 끝에 맞춤
        if numbered:
            add_text(slide, x, y, nw, rh, str(i + 1), 28, True, accent, anchor="m")
        add_text(slide, x + nw, y, min(hw, fit_box(a, pt, True)[0]), rh, a, pt, True, ink, anchor="m")
        if b:
            add_text(slide, x + w - tw, y, min(tw, fit_box(b, pt - 2)[0]), rh, b, pt - 2, color=sub, anchor="m")
        y += rh
    return y


def band(slide, x, y, w, head: str, items: list, h: int = 0, fill: str = "1B2431", ink: str = "FFFFFF", pt: float = 16,
         bullet: str = "\u2713", head_w: int = int(2.3 * IN)) -> int:
    """각진 띠: 왼쪽 굵은 머리 · 오른쪽 글 목록, 둘 다 세로 가운데(위아래 여백이 같음). x = 0 · w = W면 장 끝까지 채우고 글은 본문
    여백에. h 없으면 글 + 위아래 0.25in. 아래 끝 y"""
    x, w = int(x), int(w)
    pad = int(0.6 * IN) if x == 0 else int(0.3 * IN)
    lx = x + pad + (head_w if head else 0)
    lw = x + w - pad - lx
    layers = [(t, pt, False, ink) for t in items]
    box = stack(slide, lx, y, lw, layers, gap=0.45, bullet=bullet if len(items) > 1 else "")
    h = max(int(h), box.height + int(0.5 * IN))
    _undo(slide, len(slide.shapes) - 1)
    _floor(int(y) + h, "띠")
    card(slide, x, y, w, h, fill=fill, line=None, radius=0)
    if head:
        add_text(slide, x + pad, y, min(head_w - int(0.2 * IN), fit_box(head, pt + 4, True)[0]), h, head, pt + 4, True, ink, anchor="m")
    stack(slide, lx, y, lw, layers, h=h, gap=0.45, anchor="m", bullet=bullet if len(items) > 1 else "")
    return int(y) + h


def _pill(slide, x, y, w, h, text: str, pt: float, fill: str, color: str, radius: float = 0.5, dashed: bool = False):
    """둥근 도형 안 가운데 굵은 글 한 줄(줄바꿈 끔). chips · parts가 쓴다. dashed면 선택 칸 꼴 하나(흰 채움 + 글 색 1.5pt 점선)"""
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Pt
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(x), int(y), int(w), int(h))
    shape.adjustments[0] = radius
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb("FFFFFF" if dashed else fill)
    if dashed:
        _dash(shape, color)
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    tf = shape.text_frame
    tf.word_wrap, tf.auto_size, tf.vertical_anchor = False, MSO_AUTO_SIZE.NONE, MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run = p.add_run()
    run.text = text
    run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), True, rgb(color)
    korean(run.font)
    return shape


def chips(slide, x, y, labels: list, pt: float = 14, fill: str = "EEF2F7", color: str = "2F5597", gap: int | None = None,
          dashed: bool = False):
    """열거 값 알약 칩(150W · 100W · 50W를 2열 표 대신): 글 폭에 맞춘 알약, 왼쪽부터 한 줄. 도형 목록을 돌려준다"""
    gap = int(0.12 * IN) if gap is None else gap
    out, cx = [], int(x)
    for text in labels:
        w, h = fit_box(text, pt, bold=True)
        w += int(pt * PT)  # 둥근 양 끝
        out.append(_pill(slide, cx, y, w, h + int(0.06 * IN), text, pt, fill, color, dashed=dashed))
        cx += w + gap
    return out


def parts(slide, x, y, items: list, pt: float = 24, label_pt: float | None = None, ink: str = "1F2A37",
          gap: int | None = None):
    """긴 문자열 풀이(색 해부도): items = [(글, 구역 색 또는 None, 이름표)]. 조각마다 그 색 칸(흰 굵은 글)을 이어 놓고 아래에
    같은 색 이름표. 색 None은 칸 없이 글만(구분자). 이름표가 조각보다 넓으면 그 자리를 넓혀 겹치지 않게. [(조각, 이름표 또는 None)]"""
    label_pt = label_pt or max(10, round(pt * 0.5))
    gap = int(0.08 * IN) if gap is None else gap
    tall = fit_box("가", pt, bold=True)[1] + int(0.1 * IN)
    out, cx = [], int(x)
    for text, color, label in items:
        tw = fit_box(text, pt, bold=True)[0] + (int(pt * PT * 0.6) if color else 0)
        lw = fit_box(label, label_pt, bold=True)[0] if label and color else 0
        slot = max(tw, lw)
        tx = cx + (slot - tw) // 2
        if color:
            tok = _pill(slide, tx, y, tw, tall, text, pt, color, "FFFFFF", radius=0.15)
        else:
            tok = add_text(slide, tx, y, tw, tall, text, pt, bold=True, color=ink, align="c", anchor="m")
        lab = None
        if lw:
            lab = add_text(slide, cx + (slot - lw) // 2, int(y) + tall + int(0.06 * IN), lw, line_h(label_pt), label,
                           label_pt, bold=True, color=color, align="c")
        out.append((tok, lab))
        cx += slot + gap
    return out


def _shape(slide, kind, x, y, w, h, fill: str | None, line: str | None = None, width: float = 0.75):
    """채운 도형(그림자 없음). fill None은 비움"""
    from pptx.util import Pt
    shape = slide.shapes.add_shape(kind, int(x), int(y), int(w), int(h))
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = rgb(fill)
    else:
        shape.fill.background()
    if line:
        shape.line.color.rgb, shape.line.width = rgb(line), Pt(width)
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _label(shape, text: str, pt: float, color: str, bold: bool = True) -> None:
    """도형 안 가운데 한 줄 글(줄바꿈 끔, 안 여백 0)"""
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Pt
    tf = shape.text_frame
    tf.word_wrap, tf.auto_size, tf.vertical_anchor = False, MSO_AUTO_SIZE.NONE, MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run = p.add_run()
    run.text = text
    run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), bold, rgb(color)
    korean(run.font)


def badge(slide, x, y, d, text: str, fill: str = "1B2431", color: str = "FFFFFF", pt: float | None = None):
    """번호 · 기호 원(지름 d): 단계 번호 1 · 2 · 3, 주의 '!'. 원에는 모서리 값을 주지 않는다(PowerPoint가 못 엶)"""
    from pptx.enum.shapes import MSO_SHAPE
    shape = _shape(slide, MSO_SHAPE.OVAL, x, y, d, d, fill)
    _label(shape, text, pt or round(int(d) / PT * 0.45), color)
    return shape


def alert(slide, x, y, w, h, title: str, body: str = "", accent: str = "E8590C", fill: str = "FFF1E8",
          ink: str = "1F2A37", pt: float = 17):
    """주의 상자: 연한 강조 바탕 + 강조색 '!' 원 + 굵은 한 줄(강조색) + 설명(선택). 덱 전체에서 같은 모양으로. [상자, 원, 글...]"""
    from pptx.enum.shapes import MSO_SHAPE
    box = card(slide, x, y, w, h, fill=fill, line=None, radius=0)
    pad, d = int(0.25 * IN), int(min(0.5 * IN, int(h) - 0.2 * IN))
    mark = badge(slide, int(x) + pad, int(y) + (int(h) - d) // 2, d, "!", accent)
    tx = int(x) + pad + d + int(0.2 * IN)
    tw, th, bh = int(x) + int(w) - pad - tx, line_h(pt), line_h(pt * 0.85) if body else 0
    ty = int(y) + max(int(0.05 * IN), (int(h) - th - bh) // 2)
    out = [box, mark, add_text(slide, tx, ty, tw, th, title, pt, bold=True, color=accent)]
    if body:
        out.append(add_text(slide, tx, ty + th, tw, bh, body, pt * 0.85, color=ink))
    return out


def progress(slide, right, y, labels: list, active: int, pt: float = 12, on: str = "1B2431", off: str = "EEF1F5",
             on_ink: str = "FFFFFF", off_ink: str = "5B6573", gap: int | None = None, h: int | None = None):
    """진행 알약(오른쪽 위 '01 백업 · 02 설정 저장 · 03 종료'): 오른쪽 끝을 right에 맞추고 active(0부터, 두 단계가 한 장이면
    (1, 2) 같은 모음)만 채움. h 없으면 글에 맞춤"""
    active = {active} if isinstance(active, int) else set(active or ())
    gap = int(0.1 * IN) if gap is None else gap
    sizes = [(fit_box(t, pt, bold=True)[0] + int(pt * PT * 1.6), int(h) if h else fit_box(t, pt)[1] + int(0.08 * IN))
             for t in labels]
    cx = int(right) - sum(w for w, _ in sizes) - gap * (len(labels) - 1)
    out = []
    for i, (text, (w, h)) in enumerate(zip(labels, sizes)):
        out.append(_pill(slide, cx, y, w, h, text, pt, on if i in active else off, on_ink if i in active else off_ink))
        cx += w + gap
    return out


def chevron(slide, x, y, w, h, color: str = "AEB7C3"):
    """단계 사이 꺾쇠(›)"""
    from pptx.enum.shapes import MSO_SHAPE
    return _shape(slide, MSO_SHAPE.CHEVRON, x, y, w, h, color)


def footer(slide, text: str, n: int, total: int, color: str = "5B6573", pt: float = 10, margin: int | None = None):
    """꼬리: 왼쪽 출처 · 덱 이름, 오른쪽 'n / 전체'(장 아래 끝에서 0.35인치 위, 좌우 여백 margin)"""
    margin = int(0.6 * IN) if margin is None else int(margin)
    num = f"{n} / {total}"
    lw, lh = fit_box(text, pt)
    rw, _ = fit_box(num, pt)
    y = H - int(0.35 * IN) - lh
    return (add_text(slide, margin, y, lw, lh, text, pt, color=color),
            add_text(slide, W - margin - rw, y, rw, lh, num, pt, color=color, align="r"))


def position_bar(slide, x, y, w, cells: list, active, h: int | None = None, pt: float = 10, gap: int | None = None,
                 off: str = "E5E8EC", off_ink: str = "8A94A3"):
    """위치 막대(장 아래 '파일명 속 위치' 등): cells = [(이름, 구역 색)]을 같은 폭 칸으로 잇고 active(번호 모음, 0부터)만 그 색으로
    채움(흰 글), 나머지는 연회색. 이 장이 전체 구조 중 어디를 다루는지"""
    gap = int(0.04 * IN) if gap is None else gap
    h = int(0.32 * IN) if h is None else int(h)
    n = len(cells)
    cw = (int(w) - gap * (n - 1)) // n
    return [_pill(slide, int(x) + i * (cw + gap), y, cw, h, text, pt, color if i in active else off,
                  "FFFFFF" if i in active else off_ink, radius=0.15) for i, (text, color) in enumerate(cells)]


# 장 틀 · 표지 · 구조 부품(조각 47): 디자인 세션은 이것만 부른다(바퀴마다 새로 만들지 않음) -----------------------------
KICK, PILL = int(0.3 * IN), int(0.34 * IN)  # 머리 작은 글 위 끝 · 진행 알약 높이(제목 글과 0.15in 넘게 띄움, 조각 70)
FLOOR = H - int(0.9 * IN)  # 본문 아래 끝(6.6in, 꼬리 자리 위): anatomy · tree가 넘으면 ValueError


def _floor(end, what: str) -> None:
    if end > FLOOR + int(0.02 * IN):
        raise ValueError(f"{what}가 6.6in 아래로 넘침({end / IN:.2f}in): 위로 옮기거나 글 · 항목을 줄임")


def _lines(text: str, w, pt: float, bold: bool = False) -> int:
    """폭 w(EMU, 안 여백 포함) 글상자의 줄 수: 측정표(deck.py need_h)와 같은 셈. '\\n'마다 문단"""
    return sum(wrap(t, int(w) - INSET_X, pt * (BOLD if bold else 1)) for t in text.split("\n"))


def _orphan(text: str, w, pt: float) -> bool:
    """폭 w 글상자에서 한글 1 ~ 2자만 남는 줄이 생기나(측정표 '쪼갠 이름표'와 같은 줄 나눔: 띄어쓰기 단위), 또는 상자보다 넓은
    낱말이 있나(PowerPoint가 글자 중간에서 끊음, 측정표 '긴 낱말')"""
    width, lines, cur = max(int(w) - INSET_X, int(pt * PT)), [], ""
    if any(text_w(x, pt) > width for x in text.split()):  # 묶음(U+00A0)은 폭 안일 때만 남으므로(glue) 낱말은 빈칸마다
        return True
    for word in WORD.findall(glue(text, width, pt)):
        if cur and text_w((cur + word).rstrip(), pt) > width:
            lines, cur = lines + [cur], ""
        cur += word
    return bool(lines) and any(re.fullmatch(r"[가-힣]{1,2}", x.strip()) for x in lines + [cur])


def _undo(slide, n0: int) -> None:
    """n0번째 뒤로 더한 도형을 지움(ValueError 전에: 장에 반쯤 그린 것이 남지 않게)"""
    for shape in list(slide.shapes)[n0:]:
        shape._element.getparent().remove(shape._element)


def _text(slide, x, y, w, text: str, pt: float, bold: bool = False, color: str = "1F2A37", align: str = "l"):
    """폭 w 자리의 글상자: 글 폭에 맞춘 상자를 align 쪽에 붙이고(넓은 글상자 알림 피함), 높이는 줄넘김 셈만큼"""
    bw = min(int(w), fit_box(text, pt, bold)[0])
    x = int(x) + {"l": 0, "c": (int(w) - bw) // 2, "r": int(w) - bw}[align]
    lines = _lines(text, bw, pt, bold)
    box = add_text(slide, x, y, bw, line_h(pt, lines), text, pt, bold, color, align)
    if lines == 1:  # 한 줄 글은 줄바꿈 끔: 폭 어림보다 넓은 글자('m' 등)로 PowerPoint가 두 줄로 가르지 않게
        box.text_frame.word_wrap = False
    return box


def _run(p, text: str, pt: float, bold: bool, color: str):
    """문단에 글 조각 하나 더함(한글 글꼴)"""
    from pptx.util import Pt
    run = p.add_run()
    run.text = text
    run.font.size, run.font.bold, run.font.color.rgb = Pt(pt), bold, rgb(color)
    korean(run.font)
    return run


def _line(slide, x1, y1, x2, y2, color: str, pt: float = 1.0, elbow: bool = False):
    """연결선(곧은 선 또는 꺾은선). 측정표는 연결선을 카드 밖 · 겹침에서 보지 않는다"""
    from pptx.enum.shapes import MSO_CONNECTOR
    from pptx.util import Pt
    kind = MSO_CONNECTOR.ELBOW if elbow else MSO_CONNECTOR.STRAIGHT
    c = slide.shapes.add_connector(kind, int(x1), int(y1), int(x2), int(y2))
    c.line.color.rgb, c.line.width = rgb(color), Pt(pt)
    c.shadow.inherit = False  # 기본 서식의 그림자 끔
    return c


def _mix(a: str, b: str, t: float) -> str:
    """색 a에 b를 t만큼 섞음(hex)"""
    return "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02X}" for i in (0, 2, 4))


def _pieces(seg: list, sep) -> list:
    """보이는 조각 [(글, 칸 번호 또는 None(구분자))]: 이으면 원문. 빈 구분자는 뺀다"""
    if not seg:
        raise ValueError("seg가 비었음")
    seps = [sep] * (len(seg) - 1) if isinstance(sep, str) else list(sep)
    if len(seps) != len(seg) - 1:
        raise ValueError(f"sep 목록은 칸 수 - 1 = {len(seg) - 1}개")
    out = []
    for i, cell in enumerate(seg):
        out.append((cell[0], i))
        if i < len(seps) and seps[i]:
            out.append((seps[i], None))
    return out


def _seg_pill(slide, x, y, w, h, cell, pt: float):
    """구조 칸 칩: 구역 색 채움 + 흰 굵은 글, 선택 칸은 흰 채움 + 구역 색 점선 + 구역 색 글"""
    text, _, color, opt = cell
    return _pill(slide, x, y, w, h, text, pt, "FFFFFF" if opt else color, color if opt else "FFFFFF", radius=0.15,
                 dashed=bool(opt))


def locator(slide, x, y, seg: list, active, cell_w: int = int(0.34 * IN), cell_h: int = int(0.13 * IN),
            gap: int = int(0.05 * IN), off: str = "E2E7EC"):
    """파일명 속 위치(장 꼬리): 글 없는 작은 칸 줄. active(켤 칸 번호 모음, 0부터)만 그 칸 구역 색, 나머지 off.
    선택 칸도 점선 없이 같은 칸(0.13in 칸의 점선은 PowerPoint에서 뭉친 덩어리로 보임). active는 번호 하나여도 됨. 칸 도형 목록"""
    if not seg:
        raise ValueError("seg가 비었음")
    active = {active} if isinstance(active, int) else set(active or ())
    return [card(slide, int(x) + i * (int(cell_w) + int(gap)), y, cell_w, cell_h, fill=c[2] if i in active else off,
                 line=None, radius=0.3) for i, c in enumerate(seg)]


def frame(slide, n: int, total: int, title: str, kicker: str = "", lead: str = "", source: str = "", steps=None,
          step=None, seg=None, active=None, color: str = "1F8577", ink: str = "1F2A37", sub: str = "5B6573",
          dark: str = "1B2431") -> int:
    """본문 장 틀(덱 전체 같은 자리): 머리 작은 글 kicker(14pt) · 같은 줄 오른쪽 끝 진행 알약(steps, step만 dark) · 제목 한 줄
    30pt(본문 폭에 안 들면 28 · 26pt) · 요지 lead 한 줄(16pt) · 꼬리(seg면 왼쪽 locator, 아니면 출처 · 오른쪽 'n / 전체').
    본문 시작 y(EMU): lead 있으면 1.9in, 없으면 1.5in(26pt로도 넘친 제목은 넘친 줄만큼 아래).
    머리 글이 알약 왼쪽에 한 줄로 안 들면 알약 글을 10pt로, 그래도 안 들거나 출처가 꼬리 한 줄에 안 들면 ValueError.
    알약 글은 번호 + 짧은 이름 10자까지('02 설정 저장', 13바퀴 심사 2명: '02 작업 중단 · 설정 저장'은 길어 제목과 겨룸)"""
    m = int(0.6 * IN)
    long = [t for t in steps or () if len(t) > TAB_MAX]
    if long:
        raise ValueError(f"진행 알약 글이 김('{long[0]}'): 번호 + 짧은 이름 {TAB_MAX}자까지('02 설정 저장'), 긴 이름은 머리 글에")
    bw = W - 2 * m
    if source and not seg and fit_box(source, 10)[0] > bw - fit_box(f"{n} / {total}", 10)[0] - int(0.3 * IN):
        raise ValueError("출처가 꼬리 한 줄에 안 들어감: 출처를 줄임")
    kw, n0 = bw, len(slide.shapes)
    for ppt in (12, 10) if steps else (12,):  # 알약 가운데를 머리 글 가운데에
        if steps:
            pills = progress(slide, W - m, KICK + line_h(14) // 2 - PILL // 2, steps, step, pt=ppt, on=dark, h=PILL)
            kw = pills[0].left - m - int(0.2 * IN)
        if kw > 0 and (not kicker or _lines(kicker, kw, 14, True) == 1):
            break
        _undo(slide, n0)
    else:
        raise ValueError("머리 글 · 진행 알약이 한 줄에 안 들어감: 머리 글이나 단계 이름을 줄임")
    if kicker:
        _text(slide, m, KICK, kw, kicker, 14, True, color)
    pt = next((p for p in (30, 28, 26) if _lines(title, bw, p, True) == 1), 26)
    extra = _text(slide, m, int(0.75 * IN), bw, title, pt, True, ink).height - line_h(pt)
    y = int(1.5 * IN) + extra
    if lead:  # 제목 상자와 0.0125in 겹침(겹침 기준 5% 아래)
        box = _text(slide, m, int(1.4 * IN) + extra, bw, lead, 16, color=sub)
        y = box.top + box.height + int(0.1 * IN)
    left, _ = footer(slide, source, n, total, color=sub)
    if seg:
        locator(slide, m + INSET_X // 2, left.top + left.height // 2 - int(0.065 * IN), seg, active)  # 글 왼쪽 끝에 맞춤
    if seg or not source:
        left._element.getparent().remove(left._element)
    return y


def side(slide, n: int, total: int, title: str, kicker: str = "", lead: str = "", source: str = "", fill: str = "1B2431",
         color: str = "C9D2DA", sub: str = "5B6573", w: int = int(4.1 * IN), steps=None, step=None) -> tuple:
    """본문 장 틀 둘째 꼴: 왼쪽 전체 높이 색 면에 머리 글 · 제목(28pt, 네 줄 넘으면 26 · 24pt) · 요지, 오른쪽은 비움. frame 장이 이어질 때
    섞는다. steps · step이면 오른쪽 위에 frame과 같은 진행 알약. 오른쪽 본문 자리 (x, y, 폭)"""
    m, n0 = int(0.6 * IN), len(slide.shapes)
    card(slide, 0, 0, w, H, fill=fill, line=None, radius=0)
    pt = next((p for p in (28, 26, 24) if _lines(title, w - 2 * m, p, True) <= 4), 0)
    if not pt:
        _undo(slide, n0)
        raise ValueError("왼쪽 면 제목이 네 줄을 넘음: 제목을 줄이거나 frame()으로")
    top = int(1.15 * IN)
    if kicker:  # 두 줄 머리 글이면 제목을 그만큼 아래로
        box = _text(slide, m, int(0.75 * IN), w - 2 * m, kicker, 14, True, color)
        top = max(top, box.top + box.height + int(0.05 * IN))
    stack(slide, m, top, w - 2 * m, [(title, pt, True, "FFFFFF")] + ([(lead, 16, False, color)] if lead else []), gap=0.9)
    x = w + m
    num, y = f"{n} / {total}", H - int(0.35 * IN) - line_h(10)
    _text(slide, x, y, W - m - x, num, 10, color=sub, align="r")
    if source:
        _text(slide, x, y, W - m - x - int(0.9 * IN), source, 10, color=sub)
    for ppt in (12, 10) if steps else ():
        n1 = len(slide.shapes)
        if progress(slide, W - m, KICK + line_h(14) // 2 - PILL // 2, steps, step, pt=ppt, on=fill, h=PILL)[0].left >= x:
            break
        _undo(slide, n1)
    else:
        if steps:
            _undo(slide, n0)
            raise ValueError("진행 알약이 오른쪽 자리에 안 들어감: 단계 이름을 줄이거나 frame()으로")
    return x, int(1.0 * IN if steps else 0.8 * IN), W - m - x


def brand() -> dict:
    """작성창에서 정한 표지 값(만들기가 옆에 놓는 brand.json): team · author · logo(켬)"""
    try:
        return json.loads(Path(__file__).with_name("brand.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def logo(slide, right, mid, light: bool = False, h: int = int(0.36 * IN)):
    """회사 로고(켰을 때만, 아니면 None): 오른쪽 끝 right · 세로 가운데 mid에. light면 밝은 바탕용. 표지에만 쓰고 cover()는 스스로 부른다"""
    path = Path(__file__).with_name("logo-light.png" if light else "logo-dark.png")
    if not brand().get("logo") or not path.is_file():
        return None
    pic = slide.shapes.add_picture(str(path), 0, 0, height=int(h))
    if pic.width > 3 * IN:  # 아주 긴 로고
        pic.height, pic.width = int(pic.height * 3 * IN / pic.width), 3 * IN
    pic.left, pic.top, pic.name = int(right) - pic.width, int(mid) - pic.height // 2, "로고"
    return pic


def cover(slide, title: str, sub: str = "", dark: str = "1B2431", accent: str = "2F5597", light: bool = False) -> list:
    """표지: 주제 · 부제, 아래 띠에 팀 · 작성자(왼쪽) · 로고(오른쪽)뿐(조각 70). 팀 · 작성자 · 로고는 작성창 값이라 넘기지 않는다(없으면
    띠도 없음). 제목은 48pt에서 30pt까지 줄여 한 줄(그래도 넘치면 36pt 두 줄). light면 밝은 바탕. 도형 목록"""
    n0, who, m = len(slide.shapes), brand(), int(0.8 * IN)
    ink, gray = ("1F2A37", "5B6573") if light else ("FFFFFF", "C9D2DA")
    base = "FFFFFF" if light else dark
    lw, bh = W - 2 * m, int(1.15 * IN)
    card(slide, 0, 0, W, H, fill=base, line=None, radius=0)
    card(slide, 0, 0, int(0.3 * IN), H, fill=accent, line=None, radius=0)
    names = [(who.get("team"), True, ink), (who.get("author"), False, gray)]
    foot = bool(who.get("logo") or any(t for t, *_ in names))
    if foot:
        card(slide, int(0.3 * IN), H - bh, W - int(0.3 * IN), bh, fill="EEF1F5" if light else _mix(dark, "FFFFFF", 0.08), line=None, radius=0)
        names = [x for x in names if x[0]]
        x, y, room = m, H - bh // 2, lw - int(3.3 * IN)  # room: 로고 왼쪽
        if all(_lines(t, lw // 3, 18, b) == 1 for t, b, _ in names):  # 나란히
            for text, bold, color in names:
                box = _text(slide, x, y - line_h(18) // 2, lw // 3, text, 18, bold, color)
                x = box.left + box.width + int(0.15 * IN)
        else:  # 긴 이름(작성창 40자까지)은 두 줄로 쌓고 한 줄에 들 때까지 줄임
            pts = [next((p for p in (18, 16, 14, 12) if _lines(t, room, p, b) == 1), 11) for t, b, _ in names]
            y -= sum(map(line_h, pts)) // 2
            for (text, bold, color), pt in zip(names, pts):
                y += _text(slide, x, y, room, text, pt, bold, color).height
        logo(slide, W - m, H - bh // 2, light)
    pt = next((p for p in range(48, 29, -1) if _lines(title, lw, p, True) == 1), 36)
    room = H - (bh if foot else 0)
    layers = [(title, pt, True, ink)] + ([(sub, 20, False, gray)] if sub else [])
    box = stack(slide, m, 0, lw, layers, gap=0.8)
    if box.height > room - int(1.2 * IN):
        _undo(slide, n0)
        raise ValueError("표지 글이 넘침: 제목 · 부제를 줄임")
    box.top = (room - box.height) // 2
    return list(slide.shapes)[n0:]


def colored_line(slide, x, y, w, seg: list, pt: float = 18, sep="_", panel: str = "F1F4F7", sep_color: str = "8592A0"):
    """원문 한 줄 색칠: 연한 판(높이 약 0.58in) 위 글상자 하나, 칸마다 그 구역 색 굵은 글 조각 · 구분자는 sep_color.
    폭에 안 들면(여유 PAD 포함) 0.5pt씩(최소 11pt) 줄이고, 한 줄이면 줄바꿈 끔. 글상자 글 == 원문. (판, 글상자)"""
    pieces, pt, lines, ph = _line_fit(seg, sep, w, pt)
    pad, th = int(0.2 * IN), line_h(pt, lines)
    plate = card(slide, x, y, w, ph, fill=panel, line=None)
    box = add_text(slide, int(x) + pad, int(y) + (ph - th) // 2, int(w) - 2 * pad, th, pieces[0][0], pt, True, seg[0][2])
    for t, i in pieces[1:]:
        _run(box.text_frame.paragraphs[0], t, pt, i is not None, sep_color if i is None else seg[i][2])
    if lines == 1:  # _text와 같은 까닭(폭 어림보다 넓은 글자로 PowerPoint가 두 줄로 가르지 않게)
        box.text_frame.word_wrap = False
    return plate, box


def _line_fit(seg: list, sep, w, pt: float) -> tuple:
    """색칠 줄 (조각, 글자 크기, 줄 수, 판 높이): 한 줄(여유 PAD 포함)에 들 때까지 0.5pt씩(최소 11pt)"""
    pieces = _pieces(seg, sep)
    text, iw = "".join(t for t, _ in pieces), int(w) - 2 * int(0.2 * IN)
    while pt > 11 and fit_box(text, pt, True)[0] > iw:
        pt -= 0.5
    lines = _lines(text, iw, pt, True)
    return pieces, pt, lines, max(int(0.58 * IN), line_h(pt, lines) + int(0.1 * IN))


def anatomy(slide, x, y, w, seg: list, meanings: list, cols=None, sep="_", top: bool = True) -> int:
    """구조 풀이: 맨 위 colored_line(top) + 칸 하나당 카드 하나(합치지 않음, 카드 수 = len(seg)). 카드 = 위 칩(_seg_pill 15pt) ·
    칸 이름(11pt 회색) · 뜻(14pt, 줄넘김은 상자 폭에). cols = min(8, 칸 수), 같은 줄 카드는 그 줄 가장 긴 뜻에 높이를 맞춘다
    (뜻 높이 차가 0.6in 넘는 줄은 카드마다 제 글 높이). 칸 수가 cols로 나누어떨어지지 않으면 나누어떨어지는 열 수(8까지, 16칸 -> 8)를
    먼저 쓴다(마지막 줄 빈 칸이 2개 이상일 때, 뜻 12pt까지 외톨이 줄 없이 들 때만).
    명세와 다른 곳(넘침 · 쪼갠 이름표 · 꼬리 덮음을 피함):
    - 칩이 칸에 안 들면 0.5pt씩 11pt까지 줄이고, 그래도 안 들면 줄을 하나씩 늘린다(cols = ceil(칸 수 / 줄 수))
    - 뜻 · 칸 이름에 한글 1 ~ 2자만 남는 줄이 생기면 그 줄 뜻을 13 · 12pt로, 그래도 남으면 줄을 늘린다(cols 최소 4)
    - 아래 끝이 FLOOR(6.6in)를 넘으면 뜻 글자 -> 맨 위 색칠 줄 빼기 순서로 맞추고, 그래도 넘으면 ValueError(장 두 개로 나눔)
    아래 끝 y"""
    if not seg:
        raise ValueError("seg가 비었음")
    if len(meanings) != len(seg):
        raise ValueError("뜻은 칸마다 하나")
    x, y, w, n = int(x), int(y), int(w), len(seg)
    gap, pad, edge, sub = int(0.1 * IN), int(0.12 * IN), int(0.04 * IN), int(0.06 * IN)  # 글상자는 안 여백이 있어 edge만
    head = _line_fit(seg, sep, w, 18)[3] + int(0.2 * IN)

    def chip(text, pt):  # 칩 폭: 글 + 좌우 안 여백 0.08in(8열 16칸이 본문 폭에 들게, 조각 47)
        return int(text_w(text, pt * BOLD) * (1 + PAD)) + int(0.16 * IN)

    def plan(cols, cap, top):  # 배치 셈(그리지 않음). 칩이 11pt로도 안 들면 None
        cw = (w - gap * (cols - 1)) // cols
        iw, tw = cw - 2 * (edge + INSET_X // 2), cw - 2 * edge  # 칩 폭 · 글상자 폭(보이는 글 왼쪽 끝 = 칩 왼쪽 끝)
        pt = next((p / 2 for p in range(30, 21, -1) if all(chip(c[0], p / 2) <= iw for c in seg)), None)
        if pt is None:
            return None
        ch = fit_box("가", pt, True)[1] + int(0.06 * IN)
        rows, h, bad = [], head if top else 0, False
        for r in range(0, n, cols):
            row = range(r, min(r + cols, n))
            mpt = next((p for p in (14, 13, 12) if p <= cap and not any(_orphan(meanings[i], tw, p) for i in row)), cap)
            bad = bad or any(_orphan(meanings[i], tw, mpt) or _orphan(seg[i][1], tw, 11) for i in row)
            nh = max(line_h(11, _lines(seg[i][1], tw, 11)) for i in row)
            mh = max(line_h(mpt, _lines(meanings[i], tw, mpt)) for i in row)
            rows.append((row, mpt, nh, mh))
            h += 2 * pad + ch + sub + nh + mh + gap
        return {"cw": cw, "tw": tw, "pt": pt, "ch": ch, "rows": rows, "top": top, "h": h - gap, "bad": bad}

    first = cols or min(8, n)
    counts = sorted({first} | {-(-n // r) for r in range(1, n + 1) if -(-n // r) < first}, reverse=True)
    holes = -n % first  # 마지막 줄 빈 칸 수: 2개 이상이면(16칸 6열) 나누어떨어지는 열 수를 먼저(조각 47)
    even = next((c for c in range(first, 9) if n % c == 0), None) if holes >= 2 else None
    fits, got = False, None
    for t in (True, False) if top else (False,):
        got = next((p for cap in ((14, 13, 12) if even else ()) for p in [plan(even, cap, t)]  # 고른 줄(뜻 12pt까지, 외톨이 없이)
                    if p is not None and y + p["h"] <= FLOOR and not p["bad"]), None)
        if got:
            break
        for cap in (14, 13, 12):
            fallback = None
            for c in counts:
                p = plan(c, cap, t)
                fits = fits or p is not None
                if p is None or y + p["h"] > FLOOR:
                    continue
                if not p["bad"]:
                    got = p
                    break
                fallback = fallback or p
                if c <= min(4, first):
                    break
            got = got or fallback
            if got:
                break
        if got:
            break
    if not got:
        raise ValueError("칩 글이 카드 한 칸에도 안 들어감" if not fits else
                         "구조 풀이가 장 아래(6.6in)를 넘음: 뜻 · 칸 글을 줄이거나 자리를 넓힘(장 두 개로 나눌 일이면 답에 적음)")
    if got["top"]:
        colored_line(slide, x, y, w, seg, sep=sep)
        y += head
    cw, tw, pt, ch = got["cw"], got["tw"], got["pt"], got["ch"]
    for row, mpt, nh, mh in got["rows"]:
        own = [line_h(mpt, _lines(meanings[i], tw, mpt)) for i in row]
        even = mh - min(own) <= int(0.6 * IN)  # 뜻 높이 차가 크면 카드마다 제 글 높이(같은 높이면 짧은 뜻 카드 아래가 빔)
        for j, i in enumerate(row):
            cx = x + j * (cw + gap)
            card(slide, cx, y, cw, 2 * pad + ch + sub + nh + (mh if even else own[j]))
            tag = _seg_pill(slide, cx + edge + INSET_X // 2, y + pad, chip(seg[i][0], pt), ch, seg[i], pt)
            tag.text_frame.margin_left = tag.text_frame.margin_right = int(0.08 * IN)
            add_text(slide, cx + edge, y + pad + ch + sub, tw, nh, seg[i][1], 11, color="5B6573")
            add_text(slide, cx + edge, y + pad + ch + sub + nh, tw, mh if even else own[j], meanings[i], mpt)
        y += 2 * pad + ch + sub + nh + mh + gap
    return y - gap


def axis(slide, x, y, w, ends=("", ""), pins=(), spans=(), color: str = "1F8577", ink: str = "1F2A37",
         panel: str | None = "F1F4F7", numbered: bool | None = None) -> int:
    """가로 축(위치 · 거리 · 기간 · 일정): 연한 판(panel, None이면 없음) 위 연회색 막대 + 양 끝 글(막대 아래, 12pt) +
    pins = [(비율 0 ~ 1, 글)]마다 번호 원(가운데 x = x + 비율 * w) · 원 위 글(겹치면 막대 아래 줄, 거기도 겹치면 위로 한 줄씩 더) +
    spans = [(비율 a, 비율 b, 글)]마다 막대 아래 치수선(양 끝 짧은 세로선 · 가운데 글, 글 · 선이 겹치는 구간은 다음 줄).
    판은 가로 [x - 0.3in, x + w + 0.3in](본문 폭이면 x = 0.9in · w = 11.533in), 세로 y ~ 아래 끝. 원끼리 지름보다 가까우면 옆으로
    벌림(같은 자리 '1번 ON · 2번 ON', 13바퀴: 디자인 세션이 겹침 알림에 축을 버리고 글 나열로 감). 원이 축에 다 안 들면
    ValueError. 원 안 번호는 numbered(None이면 핀 2개 이상일 때만, 마감 하나에 '1'은 뜻이 없음). 아래 끝 y"""
    x, y, w = int(x), int(y), int(w)
    numbered = len(pins) > 1 if numbered is None else numbered
    d, bar, lh, gap = max(int(0.34 * IN), fit_box(str(len(pins)), 11, True)[0]), int(0.18 * IN), line_h(12), int(0.04 * IN)
    cxs, step = [x + round(r * w) for r, _ in pins], d + int(0.06 * IN)
    order = sorted(range(len(pins)), key=lambda i: (cxs[i], i))
    for a, b in zip(order, order[1:]):  # 겹치면 오른쪽으로 밀고, 축 끝을 넘으면 거꾸로 당김
        cxs[b] = max(cxs[b], cxs[a] + step)
    for b, a in zip(order[::-1], order[-2::-1]):
        cxs[b] = min(cxs[b], x + w) if b == order[-1] else cxs[b]
        cxs[a] = min(cxs[a], cxs[b] - step)
    if pins and (cxs[order[0]] < x - d // 2 or cxs[order[-1]] > x + w):
        raise ValueError(f"핀 원 {len(pins)}개가 축에 다 안 듦(지름 {d / IN:.2f}in): 축을 넓히거나 핀을 줄임")
    ew = [min(w // 2, fit_box(t, 12, True)[0]) if t else 0 for t in ends]  # 양 끝 글 폭(_text가 맞추는 상자)
    rows = {-1: [(x, x + ew[0]), (x + w - ew[1], x + w)]}  # 글 줄마다 차지한 가로 구간: -1 아래 줄, 0 원 바로 위, 1 그 위 ...
    place = []
    for cx, (_, text) in zip(cxs, pins):
        tw = fit_box(text, 12)[0] if text else 0
        lx = min(max(cx - tw // 2, x), x + w - tw)
        k = next(k for k in (0, -1, *range(1, len(pins))) if all(lx + tw <= a or lx >= b for a, b in rows.get(k, ())))
        if text:
            rows.setdefault(k, []).append((lx, lx + tw))
        place.append((k, lx, tw, text))
    up = max([k + 1 for k in rows if k >= 0] + [1 if pins else 0])  # 위 줄 수
    py = int(0.15 * IN) if panel else 0
    plate = card(slide, x - int(0.3 * IN), y, w + int(0.6 * IN), 1, fill=panel, line=None, radius=0) if panel else None
    mid = y + py + (up * lh + gap + d // 2 if pins else bar // 2)
    below = mid + max(d, bar) // 2 + gap
    card(slide, x, mid - bar // 2, w, bar, fill="D5DAE1", line=None, radius=0.5)
    bottom = mid + max(d, bar) // 2
    for text, align in zip(ends, "lr"):
        if text:
            box = _text(slide, x + (0 if align == "l" else w - w // 2), below, w // 2, text, 12, True, ink, align)
            bottom = max(bottom, box.top + box.height)
    for i, (cx, (k, lx, tw, text)) in enumerate(zip(cxs, place)):
        badge(slide, cx - d // 2, mid - d // 2, d, str(i + 1) if numbered else "", color, pt=11)
        if text:
            ty = below if k < 0 else y + py + (up - 1 - k) * lh
            _text(slide, lx, ty, tw, text, 12, color=ink, align="c")
            bottom = max(bottom, ty + lh)
    sy, tick, lines = bottom + int(0.12 * IN), int(0.08 * IN), []
    for a, b, text in spans:  # 글 폭은 구간보다 좁지 않게(구간 가운데, 축 안으로 당김)
        x1, x2 = x + round(a * w), x + round(b * w)
        tw = max(x2 - x1, fit_box(text, 12)[0] if text else 0)
        tx = min(max((x1 + x2) // 2 - tw // 2, x), x + w - tw)
        lo, hi = min(x1, tx), max(x2, tx + tw)
        k = next((k for k, row in enumerate(lines) if all(hi <= p or lo >= q for p, q in row)), len(lines))
        if k == len(lines):
            lines.append([])
        lines[k].append((lo, hi))
        ly = sy + k * (2 * tick + lh + int(0.12 * IN))
        _line(slide, x1, ly + tick, x2, ly + tick, "8592A0")
        for e in (x1, x2):
            _line(slide, e, ly, e, ly + 2 * tick, "8592A0")
        bottom = max(bottom, ly + 2 * tick)
        if text:
            box = _text(slide, tx, ly + 2 * tick, tw, text, 12, color=ink, align="c")
            bottom = max(bottom, box.top + box.height)
    if plate:
        plate.height = bottom + py - y
        bottom = y + plate.height
    return bottom


def tree(slide, x, y, root: str, branches: list, color: str = "3D5A80", ink: str = "1F2A37", leaf_w=None, h: int = 0) -> int:
    """갈래 나무: 뿌리 상자(ink 채움) -> 갈래 상자(color 채움 · 흰 글, 아래 작은 설명) -> 잎 테두리 칩(color 글) + 뜻(회색).
    branches = [(갈래, 설명, [(잎, 뜻), ...]), ...]. 연결은 꺾은선 1.25pt(갈래 수 + 잎 수). h를 주면 y ~ y + h 가운데에(11바퀴: 디자인
    세션이 높이 셈을 따로 지음). 갈래가 없거나 아래 끝이 FLOOR(6.6in)를 넘으면 ValueError. 아래 끝 y"""
    from pptx.util import Pt
    if not branches:
        raise ValueError("갈래가 없음")
    x, y, n0 = int(x), int(y), len(slide.shapes)
    if h:  # 한 번 그려 높이를 재고 지운 뒤 가운데에 다시 그림
        tall = tree(slide, x, y, root, branches, color, ink, leaf_w) - y
        _undo(slide, n0)
        return tree(slide, x, y + max(0, (int(h) - tall) // 2), root, branches, color, ink, leaf_w)
    col, row_gap, gray = int(0.45 * IN), int(0.1 * IN), "5B6573"
    rh, bh, lh = (fit_box("가", pt, True)[1] + int(0.1 * IN) for pt in (16, 15, 14))
    rw = fit_box(root, 16, True)[0] + int(16 * PT)
    bw = max(max(fit_box(b, 15, True)[0] + int(15 * PT), fit_box(d, 12)[0] if d else 0) for b, d, _ in branches)
    leaf_w = leaf_w or max((fit_box(t, 14, True)[0] + int(14 * PT) for *_, ls in branches for t, _ in ls), default=0)
    bx = x + rw + col
    lx = bx + bw + col
    mx = lx + int(leaf_w) + int(0.12 * IN)
    cy, mids = y, []
    for b, d, leaves in branches:
        top, ends = cy, []
        for t, note in leaves:
            chip = _pill(slide, lx, cy, leaf_w, lh, t, 14, "FFFFFF", color)
            chip.line.color.rgb, chip.line.width = rgb(color), Pt(1)
            ends.append(cy + lh // 2)
            low = cy + lh
            if note:
                box = _text(slide, mx, cy + (lh - line_h(12)) // 2, W - int(0.6 * IN) - mx, note, 12, color=gray)
                low = max(low, box.top + box.height)
            cy = low + row_gap
        dh = line_h(12) if d else 0
        blk = max(cy - row_gap - top, bh + dh)
        by = top + (blk - bh - dh) // 2
        _pill(slide, bx, by, bw, bh, b, 15, color, "FFFFFF", radius=0.15)
        if d:
            _text(slide, bx, by + bh, bw, d, 12, color=gray)
        for e in ends:
            _line(slide, bx + bw, by + bh // 2, lx, e, color, 1.25, elbow=True)
        mids.append(by + bh // 2)
        cy = top + blk + int(0.25 * IN)
    bottom = cy - int(0.25 * IN)
    ry = y + (bottom - y - rh) // 2
    _pill(slide, x, ry, rw, rh, root, 16, ink, "FFFFFF", radius=0.15)
    for mid in mids:
        _line(slide, x + rw, ry + rh // 2, bx, mid, color, 1.25, elbow=True)
    if max(bottom, ry + rh) > FLOOR:
        _undo(slide, n0)
        raise ValueError(f"갈래 나무가 장 아래(6.6in)를 넘음({max(bottom, ry + rh) / IN:.2f}in): 갈래 · 잎 글을 줄이거나 자리를 넓힘(갈래를 장 두 개로 나눌 일이면 답에 적음)")
    return max(bottom, ry + rh)


def compare(slide, x, y, w, rows: list, names: list, pt: float = 14, low: float = 12, label: str = "5B6573",
            none: str = "AEB7C3") -> int:
    """갈래 예시 비교(조각 47, 7바퀴 심사: 비정상 · 정상 예시를 장 둘에 따로 두면 무엇이 빠지는지 안 보임). rows = [(줄 이름, 칸 목록)],
    칸은 SEG 꼴 (글, 칸 이름, 구역 색, 선택 칸인가) 또는 None(그 갈래에 없는 칸: 회색 점선 '없음'). 줄마다 이름(12pt 굵게) 아래
    칩 줄, 같은 칸은 모든 줄에서 같은 x · 폭(칸마다 가장 넓은 칩 · 칸 이름에 맞추고 남는 폭은 고르게), 맨 아래 줄 밑에
    칸 이름(names, 10pt 한 줄, 안 여백 0). 폭이 모자라면 칩 글을 0.5pt씩(최소 low) 줄이고 그래도 안 되면 ValueError. 아래 끝 y"""
    n, gap, pad, npt = len(names), int(0.05 * IN), int(0.05 * IN), 10
    if not rows or any(len(cells) != n for _, cells in rows):
        raise ValueError(f"갈래 비교: 줄마다 칸 {n}개(names 수와 같게, 그 갈래에 없는 칸은 None)")
    merged = next((c[0] for _, cells in rows for c in cells if c and "_" in c[0]), "")
    if merged:  # 14바퀴 심사 2명: '150W_AL_MTR_INDUC_001' 한 칩이면 칸끼리 짝이 안 보임
        raise ValueError(f"갈래 비교: 칸을 묶지 않음('{merged}'): SEG 칸마다 칩 하나, 칸 이름도 칸마다")

    def need(p):  # 칸마다 폭: 칩(좌우 안 여백 pad) · 칸 이름(한 줄, 안 여백 0) 중 넓은 것
        return [int(max(max(text_w(c[0] if c else "없음", p * BOLD) * (1 + PAD) + 2 * pad for c in col),
                        text_w(names[j], npt) * (1 + PAD))) for j, col in enumerate(zip(*(cells for _, cells in rows)))]

    p = next((q / 2 for q in range(int(pt * 2), int(low * 2) - 1, -1) if sum(need(q / 2)) + gap * (n - 1) <= int(w)), None)
    if p is None:
        raise ValueError("갈래 비교가 폭을 넘음: 칸 이름 · 값을 줄이거나 폭을 넓힘(칸이 너무 많으면 답에 적음)")
    cols = need(p)
    cols = [c + (int(w) - sum(cols) - gap * (n - 1)) // n for c in cols]
    xs = [int(x) + sum(cols[:j]) + gap * j for j in range(n)]
    rh, cy = fit_box("가", p, True)[1] + int(0.06 * IN), int(y)
    if cy + len(rows) * (line_h(12) + int(0.04 * IN) + rh + int(0.15 * IN)) - int(0.09 * IN) + line_h(npt) > FLOOR:
        raise ValueError("갈래 비교가 장 아래(6.6in)를 넘음: 줄을 줄이거나 위로 올림(줄이 너무 많으면 답에 적음)")
    for name, cells in rows:
        head = _text(slide, x, cy, w, name, 12, True, label)
        head.text_frame.margin_left = 0  # 줄 이름 글을 칩 왼쪽 끝에 맞춤
        cy = head.top + head.height + int(0.04 * IN)
        for j, c in enumerate(cells):
            shape = _seg_pill(slide, xs[j], cy, cols[j], rh, c, p) if c else \
                _pill(slide, xs[j], cy, cols[j], rh, "없음", p, "FFFFFF", none, radius=0.15, dashed=True)
            shape.text_frame.margin_left = shape.text_frame.margin_right = pad
        cy += rh + int(0.15 * IN)
    cy -= int(0.09 * IN)
    for j in range(n):
        tag = add_text(slide, xs[j], cy, cols[j], line_h(npt), names[j], npt, color=label, align="c")
        tag.text_frame.margin_left = tag.text_frame.margin_right = 0
        tag.text_frame.word_wrap = False
    return cy + line_h(npt)


NOTE = 14  # columns 기둥 아래 설명 글(14바퀴 심사 3명: 12pt 회색 3줄은 작음)


def glossary(slide, x, y, w, items: list, color: str = "3D5A80", pt: float = 18, cols: int = 1, ink: str = "1F2A37",
             gap: float = 0.14) -> int:
    """약어 목록(13 · 14바퀴 심사 3명: 값 -> 약어 대응을 표로 두면 밋밋, 기준 덱은 칩 + 뜻): items = [(약어, 뜻)] 또는
    (약어, 뜻, 선택 칸인가). 줄마다 약어 칩(color 채움 · 흰 굵은 글, 모든 칩 같은 폭, 선택 칸은 흰 채움 + 점선) + 오른쪽 뜻(pt, ink).
    cols 열로 위에서 아래로 채움. 뜻이 칸에 한 줄로 안 들거나 아래 끝이 FLOOR를 넘으면 ValueError(그리기 전). 아래 끝 y"""
    if not items:
        raise ValueError("약어 목록이 비었음")
    rows, colgap, sp = -(-len(items) // cols), int(0.3 * IN), int(0.15 * IN)
    cw = (int(w) - colgap * (cols - 1)) // cols
    chip_w, h = max(fit_box(t[0], pt, True)[0] for t in items) + int(pt * PT), fit_box("가", pt, True)[1] + int(0.1 * IN)
    step, room = h + int(gap * IN), cw - chip_w - sp
    long = next((t[1] for t in items if wrap(t[1], room - INSET_X, pt) > 1), "")
    if long:
        raise ValueError(f"약어 목록: 뜻이 한 줄에 안 듦('{long}'): 뜻을 줄이거나 열을 줄이거나 폭을 넓힘")
    if int(y) + rows * step - int(gap * IN) > FLOOR:
        raise ValueError("약어 목록이 장 아래(6.6in)를 넘음: 열을 늘리거나 위로 올림")
    for k, item in enumerate(items):
        c, r = divmod(k, rows)
        cx, ry, opt = int(x) + c * (cw + colgap), int(y) + r * step, len(item) > 2 and item[2]
        _pill(slide, cx, ry, chip_w, h, item[0], pt, color, color if opt else "FFFFFF", radius=0.15, dashed=bool(opt))
        tw = min(room, text_w(item[1], pt) + INSET_X + int(0.05 * IN))
        add_text(slide, cx + chip_w + sp, ry, tw, h, item[1], pt, color=ink, anchor="m")
    return int(y) + rows * step - int(gap * IN)


def columns(slide, x, y, w, seg: list, groups: list, pt: float = 14, low: float = 12) -> int:
    """구역 묶음 기둥(조각 47, 7바퀴 심사: 구조 장을 글 없는 색 칸 격자로 그리면 3초 안에 안 읽힘). seg = SEG(차례대로),
    groups = [(구역 이름, 구역 색)]: 구역마다 기둥 하나(구역 색 연한 바탕 + 위에 구역 이름 16pt 굵게 구역 색), 안에 그 구역
    칸을 seg 차례대로 한 줄씩(번호 원(seg 차례 1부터) + 칸 이름 막대: 구역 색 채움 · 흰 굵은 글, 선택 칸은 흰 채움 + 구역 색 점선
    · 같은 색 글). 기둥 폭은 이름 폭에 맞추고 남는 폭은 고르게, 높이는 모두 같게(9바퀴 심사 3명: 제각각이면 빈 구멍).
    groups 셋째 값(있으면)은 칸 아래 설명 글 14pt, 넷째 값(있으면)은 그 위 예시 칩(구역 색 채움, 칸 1 ~ 2개 구역: ('위치', 색,
    'PT- 뒤에 1번 · 2번', 'PT-AC'), 14바퀴 심사 2명: 칸 하나 기둥이 작은 글뿐이면 아래 절반이 빔).
    칸 색이 groups에 없음 · 폭이 모자람(글자 low까지 줄여도) · 아래 끝이 FLOOR를 넘음은 ValueError(그리기 전). 아래 끝 y"""
    notes = [g[2] if len(g) > 2 else "" for g in groups]
    examples = [g[3] if len(g) > 3 else "" for g in groups]
    groups = [tuple(g[:2]) for g in groups]
    colors = [c for _, c in groups]
    if any(c[2] not in colors for c in seg):
        raise ValueError("구역 묶음 기둥: seg 칸 색이 groups 구역 색에 없음(구역마다 (이름, 색))")
    pad, gap, rg = int(0.15 * IN), int(0.2 * IN), int(0.1 * IN)
    members = [[(i, c) for i, c in enumerate(seg) if c[2] == color] for color in colors]

    def need(p):  # 기둥마다 폭: 구역 이름 · (번호 원 + 사이 + 막대) 중 넓은 것 + 좌우 안쪽
        d = fit_box("가", p, True)[1]
        return [max(fit_box(name, 16, True)[0], max((d + int(0.08 * IN) + fit_box(c[1], p, True)[0] + int(p * PT)
                                                    for _, c in cells), default=0)) + 2 * pad
                for (name, _), cells in zip(groups, members)]

    p = next((q / 2 for q in range(int(pt * 2), int(low * 2) - 1, -1) if sum(need(q / 2)) + gap * (len(groups) - 1) <= int(w)),
             None)
    if p is None:
        raise ValueError("구역 묶음 기둥이 폭을 넘음: 칸 이름 · 구역 이름을 줄이거나 폭을 넓힘")
    rh, hh = fit_box("가", p, True)[1], line_h(16)
    cols = need(p)
    cols = [c + (int(w) - sum(cols) - gap * (len(cols) - 1)) // len(cols) for c in cols]
    tall = lambda k: pad + hh + int(0.08 * IN) + k * (rh + rg) - rg + pad
    note_h = [(rh + rg if e else 0) + (rg + line_h(NOTE, wrap(t, cw - 2 * pad, NOTE)) if t else 0)
              for t, e, cw in zip(notes, examples, cols)]
    full = max(tall(len(m)) + nh for m, nh in zip(members, note_h))
    if int(y) + full > FLOOR:
        raise ValueError("구역 묶음 기둥이 장 아래(6.6in)를 넘음: 위로 올리거나 칸 수를 줄임(장 두 개로 나눌 일이면 답에 적음)")
    cx, bottom = int(x), int(y)
    for (name, color), cells, cw, note, ex in zip(groups, members, cols, notes, examples):
        card(slide, cx, y, cw, full, fill=_mix(color, "FFFFFF", 0.88), line=None, radius=0).name = f"기둥 {name}"
        head = _text(slide, cx + pad, int(y) + pad, cw - 2 * pad, name, 16, True, color)
        head.text_frame.margin_left = 0
        ry = int(y) + pad + hh + int(0.08 * IN)
        for i, c in cells:
            badge(slide, cx + pad, ry, rh, str(i + 1), color)
            bx = cx + pad + rh + int(0.08 * IN)
            _seg_pill(slide, bx, ry, cx + cw - pad - bx, rh, (c[1], "", color, c[3]), p)
            ry += rh + rg
        if ex:
            _pill(slide, cx + pad, ry, min(cw - 2 * pad, fit_box(ex, p, True)[0] + int(p * PT)), rh, ex, p, color, "FFFFFF",
                  radius=0.15)
            ry += rh + rg
        if note:
            _text(slide, cx + pad, ry, cw - 2 * pad, note, NOTE, False, "5B6573").text_frame.margin_left = 0
        bottom = int(y) + full
        cx += cw + gap
    return bottom
