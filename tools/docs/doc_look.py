"""Word 문서 꼴(조각 89): 서식이 없을 때의 쪽 · 스타일 · 꼬리말과, 초안 마크다운의 표 · > 줄 · `코드` 줄을 그리는 부품

새 표시를 만들지 않고 글 꼴로 가른다(초안 화면에서 그대로 읽히고 고칠 수 있게):
- 개요 표: 줄마다 이름 칸(1 · 3째)만 굵은 2 · 4열 표. 뒤 칸이 비면 값 칸을 끝까지 넓힘
- 카드: 머리 칸이 모두 굵고 바로 아랫줄만 모두 `상태`(견줌)이거나, 세 줄이고 아랫줄도 모두 굵은(차례 · 연차) 2 ~ 4열 표. 열 하나가 카드 하나
- 상자: 이어진 > 줄. 굵은 제목에 주의 · 유의 · 경고 · 위험 · 금지가 있으면 노란 상자, 아니면 푸른 상자
- 알약 줄: `코드`만 있는 줄. 표 칸의 <br>은 줄바꿈, 칸 안 '• ' · '- ' · '※ ' 줄은 내어쓰기
"""
import re

FONT = "맑은 고딕"
NAVY, TEAL, SLATE, INK, SUB, LINE = "1B365D", "0F766E", "64748B", "1F2937", "4B5563", "D1D5DB"
TINT, PALE, AMBER, AMBER_BG = "E8EFF8", "F3F8FA", "B45309", "FEF3C7"
STATES = (("불가|중단|지연|위험|실패", "991B1B", "FEE2E2"), ("완료|확정|합의|승인", "166534", "DCFCE7"),
          ("대기|예정|보류|검토|협의|미정", "92400E", AMBER_BG), ("", "3730A3", "E0E7FF"))
PART = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")
BR = re.compile(r"(`[^`]*`)|\s*<br\s*/?>\s*", re.I)  # `코드` 안의 것은 글자
MARK = re.compile(r"([•※]|-(?!\s+[\d.]))\s+(.*)")  # '- 5'는 음수
TITLE = re.compile(r"\*\*([^*]+)\*\*(?:\s+(.*))?")  # 상자 제목: 굵은 글 뒤가 빈칸 · 끝('**가**는 …'은 문장)
LABEL = re.compile("구분|항목|분류")
WARN = re.compile("주의|유의|경고|위험|금지")
P_AFTER = {"pBdr": ("shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
                    "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
                    "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange")}
P_AFTER |= {k: P_AFTER["pBdr"][P_AFTER["pBdr"].index(k) + 1:] for k in ("shd", "autoSpaceDE", "autoSpaceDN", "snapToGrid", "textAlignment")}
CELL_AFTER = {"tcBorders": ("shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
              "shd": ("noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
              "tcMar": ("textDirection", "tcFitText", "vAlign", "hideMark")}


def bold(text: str) -> bool:
    """칸 글이 통째로 굵음"""
    return bool(re.fullmatch(r"\*\*[^*]+\*\*", text.strip()))


def chip(text: str) -> bool:
    return bool(re.fullmatch(r"`[^`]+`", text.strip()))


def lines(text: str) -> list:
    """칸 글 -> 줄들. 굵은 글 안에서 나뉘면 줄마다 굵게"""
    text = BR.sub(lambda m: m[1] or "\n", text)
    text = re.sub(r"\*\*([^*]+)\*\*", lambda m: "\n".join(x and f"**{x}**" for x in m[1].split("\n")), text)
    return text.split("\n")


def kind(rows: list) -> str:
    """표 줄들 -> "kv"(개요) · "cards" · "grid"(여느 표)"""
    n = len(rows[0])
    if 2 <= n <= 4 and 3 <= len(rows) <= 6 and all(len(r) == n for r in rows) and all(map(bold, rows[0])):  # 머리만 굵은 표는 여느 표
        if all(map(chip, rows[1])) and not any(chip(c) for r in rows[2:] for c in r):
            return "cards"
        if len(rows) == 3 and all(map(bold, rows[1])) and not LABEL.search(rows[0][0]):
            return "cards"
    names = lambda r: bold(r[0]) and not any(bold(c) for c in r[1::2]) and all(bold(c) or not c for c in r[2::2])  # noqa: E731
    return "kv" if n in (2, 4) and all(len(r) <= n and names(r) for r in rows) else "grid"


def el(tag: str, **attrs):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    e = OxmlElement(f"w:{tag}")
    for k, v in attrs.items():
        e.set(qn(f"w:{k}"), str(v))
    return e


def put(pr, e, after: tuple) -> None:
    """스키마 차례에 맞게 넣는다(차례가 틀리면 Word가 파일을 못 연다). 같은 것이 있으면 바꿈"""
    for old in pr.findall(e.tag):
        pr.remove(old)
    pr.insert_element_before(e, *(f"w:{x}" for x in after))


def sides(tag: str, **s):
    """테두리 묶음: 쪽 = (굵기 1/8pt, 색[, 글과의 틈 pt])"""
    box = el(tag)
    for k in ("top", "left", "bottom", "right"):
        if k in s:
            box.append(el(k, val="single" if s[k][0] else "nil", sz=s[k][0], space=s[k][2] if len(s[k]) > 2 else 0, color=s[k][1]))
    return box


def shade(fill: str):
    return el("shd", val="clear", color="auto", fill=fill)


class Look:
    """doc에 그리는 도구. page()는 서식이 없을 때만 부른다"""

    def __init__(self, doc, at=None):
        """at: 본문이 들어갈 문단(서식의 {{본문}}). 폭은 그 자리의 구역에서, 없으면 끝 구역에서 잰다"""
        from docx.oxml.ns import qn
        from docx.shared import Mm
        self.doc = doc
        n = -1 if at is None else sum(1 for e in at._p.itersiblings(preceding=True) if e.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None)
        s = doc.sections[n] if len(doc.sections) else None
        page, left, right = (s.page_width, s.left_margin, s.right_margin) if s is not None else (None,) * 3
        side = Mm(25.4)  # 서식에 쪽 설정이 없을 때
        self.width = (page or Mm(210)) - (side if left is None else left) - (side if right is None else right)

    # 쪽 · 스타일 ------------------------------------------------------------------
    def page(self, title: str) -> None:
        from docx.enum.text import WD_TAB_ALIGNMENT
        from docx.oxml.ns import qn
        from docx.shared import Mm, Pt, RGBColor
        doc = self.doc
        s = doc.sections[0]
        conf = doc.settings.element
        for old in conf.findall(qn("w:compat")):
            conf.remove(old)
        compat = el("compat")  # Word 2013 꼴: 표 왼쪽 끝이 본문과 맞는다(옛 꼴은 칸 여백만큼 밖으로 나감)
        compat.append(el("compatSetting", name="compatibilityMode", uri="http://schemas.microsoft.com/office/word", val=15))
        put(conf, compat, ("docVars", "rsids", "attachedSchema", "themeFontLang", "clrSchemeMapping", "doNotIncludeSubdocsInStats", "shapeDefaults",
                           "decimalSymbol", "listSeparator"))
        s.page_width, s.page_height = Mm(210), Mm(297)
        s.left_margin = s.right_margin = Mm(16)
        s.top_margin, s.bottom_margin, s.footer_distance = Mm(17), Mm(17), Mm(9)
        self.width = s.page_width - s.left_margin - s.right_margin

        def style(name: str, pt: float, color: str, b=None, before: float = 0, after: float = 0):
            st = doc.styles[name]
            fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
            fonts.attrib.clear()  # 테마 글꼴 이름이 남으면 그쪽이 이긴다
            for k in ("ascii", "hAnsi", "eastAsia", "cs"):
                fonts.set(qn(f"w:{k}"), FONT)
            st.font.size, st.font.bold, st.font.italic, st.font.color.rgb = Pt(pt), b, False, RGBColor.from_string(color)
            rpr = st.element.rPr
            for old in rpr.findall(qn("w:spacing")) + rpr.findall(qn("w:kern")):
                rpr.remove(old)
            rpr.insert_element_before(el("spacing", val=-4), "w:w", "w:kern", "w:position", "w:sz", "w:szCs")  # 맑은 고딕은 자간이 넓다
            ppr = st.element.get_or_add_pPr()
            for k in ("autoSpaceDE", "autoSpaceDN", "snapToGrid"):  # '2026 년'처럼 벌어지는 틈을 끔
                put(ppr, el(k, val=0), P_AFTER[k])
            f = st.paragraph_format
            f.space_before, f.space_after, f.line_spacing = Pt(before), Pt(after), Pt(round(pt * 1.6, 1))  # 고정: 배수는 Word가 LibreOffice보다 1.3배 넓다
            return st

        base = style("Normal", 10, INK, after=4)
        base.element.rPr.append(el("lang", val="en-US", eastAsia="ko-KR"))  # 한글을 낱말 단위로 끊게
        for name, pt, color, before, after in (("Title", 17, NAVY, 0, 3), ("Heading 1", 14, NAVY, 14, 6), ("Heading 2", 12.5, NAVY, 14, 7),
                                               ("Heading 3", 11, INK, 8, 4)):
            st = style(name, pt, color, True, before, after)
            st.paragraph_format.keep_with_next = True
            for old in st.element.pPr.findall(qn("w:pBdr")):
                st.element.pPr.remove(old)
        style("Subtitle", 10.5, SUB, after=10)
        for name in ("Heading 1", "Heading 2"):  # 절 띠
            ppr = doc.styles[name].element.get_or_add_pPr()
            put(ppr, sides("pBdr", top=(4, TINT, 4), left=(36, NAVY), bottom=(4, TINT, 4)), P_AFTER["pBdr"])
            put(ppr, shade(TINT), P_AFTER["shd"])
            f = doc.styles[name].paragraph_format  # 띠 색은 왼쪽 들여쓰기부터라 글은 첫 줄 들여쓰기로 띄운다
            f.left_indent, f.first_line_indent = Pt(4.5), Pt(7)
        for name, left in (("List Bullet", 13), ("List Bullet 2", 26), ("List Number", 18)):
            f = style(name, 10, INK, after=3).paragraph_format
            f.left_indent, f.first_line_indent = Pt(left), Pt(-18 if name == "List Number" else -11)
            for c in doc.styles[name].element.pPr.findall(qn("w:contextualSpacing")):
                doc.styles[name].element.pPr.remove(c)
        p = s.footer.paragraphs[0]
        style("Footer", 8.5, SUB)
        p.paragraph_format.tab_stops.clear_all()
        p.paragraph_format.tab_stops.add_tab_stop(self.width, WD_TAB_ALIGNMENT.RIGHT)
        for t in doc.styles["Footer"].element.pPr.findall(qn("w:tabs")):
            doc.styles["Footer"].element.pPr.remove(t)
        put(p._p.get_or_add_pPr(), sides("pBdr", top=(4, LINE, 6)), P_AFTER["pBdr"])
        p.add_run(f"{title}\t")
        for i, code in enumerate(("PAGE", "NUMPAGES")):
            if i:
                p.add_run(" / ")
            f = el("fldSimple", instr=code)
            r = p.add_run("1")
            f.append(r._r)
            p._p.append(f)

    # 글 --------------------------------------------------------------------------
    def text(self, p, text: str, size=None, color=None, b=None) -> None:
        """**굵게** · `알약`을 나눠 넣는다"""
        pos = 0
        for m in PART.finditer(text):
            self.run(p, text[pos:m.start()], size, color, b)
            if m[1]:
                self.run(p, m[1], size, color, True)
            else:
                self.pill(p, m[2], NAVY, TINT)
            pos = m.end()
        self.run(p, text[pos:], size, color, b)

    def run(self, p, text: str, size=None, color=None, b=None):
        from docx.shared import Pt, RGBColor
        if not text:
            return None
        r = p.add_run(text)
        r.bold = b
        if size:
            r.font.size = Pt(size)
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
        return r

    def pill(self, p, text: str, color: str, fill: str, b=None) -> None:
        r = self.run(p, f"\u00a0{text.strip()}\u00a0".replace(" ", "\u00a0"), 9, color, b)
        r._r.get_or_add_rPr().append(shade(fill))

    def chips(self, text: str, left: float):
        from docx.shared import Pt
        p = self.doc.add_paragraph()
        p.paragraph_format.left_indent = Pt(left)
        for i, t in enumerate(re.findall(r"`([^`]+)`", text)):
            if i:
                p.add_run("  ")
            self.pill(p, t, NAVY, TINT)
        return p._p

    # 표 --------------------------------------------------------------------------
    def table(self, rows: int, widths: list):
        from docx.oxml.ns import qn
        t = self.doc.add_table(rows=rows, cols=len(widths))
        t.autofit = False
        pr = t._tbl.tblPr
        pr.append(el("tblCellMar"))  # 칸 여백은 칸마다. 표의 기본 여백만큼 왼쪽으로 나가지 않게 0
        for k in ("left", "right"):
            pr[-1].append(el(k, w=0, type="dxa"))
        look = pr.find(qn("w:tblLook"))
        if look is not None:
            pr.append(look)
        for col, w in zip(t.columns, widths):
            col.width = w  # LibreOffice는 열 너비를, Word는 칸 너비를 본다
            for c in col.cells:
                c.width = w
        for r in t.rows:  # 한 줄이 두 쪽에 갈라지지 않게
            r._tr.get_or_add_trPr().append(el("cantSplit"))
        return t

    def cell(self, c, fill=None, pad: tuple = (4, 6), **border) -> None:
        pr = c._tc.get_or_add_tcPr()
        put(pr, sides("tcBorders", **border), CELL_AFTER["tcBorders"])
        if fill:
            put(pr, shade(fill), CELL_AFTER["shd"])
        mar = el("tcMar")
        for k, v in (("top", pad[0]), ("left", pad[1]), ("bottom", pad[0]), ("right", pad[1])):
            mar.append(el(k, w=int(v * 20), type="dxa"))
        put(pr, mar, CELL_AFTER["tcMar"])

    def fill(self, c, text: str, size: float = 9.5, color=None, b=None, first: bool = True) -> None:
        """칸에 글을 줄(<br>)마다 한 문단으로. first면 빈 첫 문단부터 쓴다"""
        from docx.shared import Pt
        for i, line in enumerate(lines(text)):
            p = c.paragraphs[0] if first and i == 0 else c.add_paragraph()
            f, m = p.paragraph_format, MARK.fullmatch(line)
            f.space_before, f.space_after, f.line_spacing = Pt(0), Pt(1), Pt(round(size * 1.55, 1))
            if m:
                f.left_indent, f.first_line_indent = Pt(11), Pt(-11)
                f.tab_stops.add_tab_stop(Pt(11))
                self.run(p, ("•" if m[1] == "-" else m[1]) + "\t", size, color, b)
                line = m[2]
            self.text(p, line, size, color, b)

    def kv(self, rows: list):
        n = max(map(len, rows))
        name = int(self.width * 0.17)
        widths = [name, self.width // (n // 2) - name] * (n // 2)
        t = self.table(len(rows), widths)
        for i, r in enumerate(rows):
            r = r + [""] * (n - len(r))
            wide = n == 4 and not r[2] and not r[3]
            if wide:
                t.cell(i, 1).merge(t.cell(i, 3))
            for j in range(2 if wide else n):
                c, line = t.cell(i, j), (4, LINE)
                self.cell(c, None if j % 2 else TINT, top=line, left=line, bottom=line, right=line)
                self.fill(c, r[j], color=None if j % 2 else NAVY)
        return t._tbl

    def grid(self, rows: list, widths: list):
        t, line = self.table(len(rows), widths), (4, LINE)
        t.rows[0]._tr.get_or_add_trPr().append(el("tblHeader"))
        for i, r in enumerate(rows):
            for j in range(len(widths)):
                c = t.cell(i, j)
                self.cell(c, None if i else PALE, top=line, left=line, bottom=line, right=line)
                self.fill(c, r[j] if j < len(r) else "", color=None if i else NAVY, b=None if i else True)
                if not i:  # 머리 줄만 쪽 끝에 남지 않게
                    c.paragraphs[0].paragraph_format.keep_with_next = True
        return t._tbl

    def cards(self, rows: list):
        from docx.enum.text import WD_TAB_ALIGNMENT
        from docx.shared import Pt
        n, gap = len(rows[0]), int(self.width * 0.015)
        w = (self.width - gap * (n - 1)) // n
        t = self.table(1, [w if k % 2 == 0 else gap for k in range(2 * n - 1)])
        ranked = chip(rows[1][0])  # 상태 알약이 있으면 견줌 카드, 없으면 차례 · 연차 카드
        for k in range(2 * n - 1):
            c = t.cell(0, k)
            if k % 2:
                self.cell(c, pad=(0, 0), top=(0, "auto"), bottom=(0, "auto"))
                continue
            col, side = [r[k // 2] for r in rows], (4, LINE)
            tone = (NAVY, TEAL, SLATE, SLATE)[k // 2] if ranked else NAVY
            self.cell(c, None if ranked else "FAFAFA", (7, 8), top=(24, tone) if ranked else side, left=side, bottom=side, right=side)
            body = [x for x in col[2 if ranked else 1:] if x]
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(4 if ranked else 1)
            if ranked:
                p.paragraph_format.tab_stops.add_tab_stop(w - Pt(16), WD_TAB_ALIGNMENT.RIGHT)
                self.pill(p, " ".join(lines(col[0])).replace("**", ""), "FFFFFF", tone, True)
                state = col[1].strip("` ")
                p.add_run("\t")
                self.pill(p, state, *next((a, b) for words, a, b in STATES if re.search(words, state)), True)
            else:
                self.fill(c, col[0], 9.5, NAVY)
            for i, x in enumerate(body):
                head = i == 0 and len(body) > 1  # 첫 줄은 이름(견줌) · 값(연차)
                self.fill(c, x, 11.5 if head and ranked else 9.5, (INK if ranked else TEAL) if head else None if not ranked else NAVY if bold(x) else SUB,
                          True if head else None, first=False)
        return t._tbl

    def callout(self, notes: list):
        """상자: 첫 줄의 **제목**은 따로 한 줄"""
        from docx.shared import Pt
        m = TITLE.fullmatch(notes[0])
        warn = bool(m and WARN.search(m[1]))
        body = ([f"**{m[1]}**"] if m else []) + ([m[2]] if m and m[2] else [] if m else [notes[0]]) + notes[1:]
        t = self.table(1, [self.width - Pt(2)])  # 왼쪽 굵은 띠의 반만큼 밀린다
        none = (0, "auto")
        self.cell(t.cell(0, 0), AMBER_BG if warn else TINT, (7, 10), top=none, left=(36, AMBER if warn else NAVY), bottom=none, right=none)
        self.fill(t.cell(0, 0), "<br>".join(body), 10)
        return t._tbl

    def names(self, team: str, author: str, logo) -> object:
        """팀 · 작성자(왼쪽) · 로고 그림(오른쪽, 경로 또는 None) 한 줄(조각 105)"""
        from docx.enum.text import WD_TAB_ALIGNMENT
        from docx.shared import Mm
        p = self.doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.0  # 고정 줄 높이면 그림이 잘린다
        p.paragraph_format.tab_stops.add_tab_stop(self.width, WD_TAB_ALIGNMENT.RIGHT)
        put(p._p.pPr, el("textAlignment", val="center"), P_AFTER["textAlignment"])
        self.run(p, team, b=True)
        self.run(p, f"{' · ' if team else ''}{author}" if author else "")
        if logo:
            pic = p.add_run("\t").add_picture(str(logo), height=Mm(8))
            if pic.width > Mm(45):  # 아주 긴 로고
                pic.width, pic.height = Mm(45), int(pic.height * Mm(45) / pic.width)
            pic._inline.docPr.set("descr", "로고")
            for k in "LR":  # 없으면 LibreOffice가 그림 양옆을 3mm 띄운다
                pic._inline.set(f"dist{k}", "0")
        return p

    def rule(self, p) -> None:
        """문서 머리(부제가 없으면 제목) 아래 굵은 선"""
        from docx.shared import Pt
        put(p._p.get_or_add_pPr(), sides("pBdr", bottom=(18, NAVY, 8)), P_AFTER["pBdr"])
        p.paragraph_format.space_after = Pt(10)

    def spacer(self):
        """맞붙은 표가 Word에서 하나로 합쳐지지 않게 하는 낮은 빈 문단"""
        from docx.shared import Pt
        p = self.doc.add_paragraph()
        f = p.paragraph_format
        f.space_before = f.space_after = Pt(0)
        f.line_spacing = Pt(7)
        return p._p
