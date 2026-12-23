"""분위기 서식(조각 20-2): python-pptx 기본 서식에서 분위기마다 16:9 서식을 코드로 만든다(저장소에 서식 파일을 두지 않음)

- 바꾸는 것: 장 크기, 테마 12색 · 테마 글꼴(맑은 고딕, latin · ea · Hang), 마스터 글 스타일, 레이아웃 자리표시 위치 · 크기(넷 다 적음),
  레이아웃 장식 도형(테마 색 참조라 PowerPoint [디자인 > 색]을 바꾸면 같이 바뀜), 진한 바탕 레이아웃의 바탕 · 글 색
- 장 유형 -> 레이아웃: 레이아웃 종류(type) 차례로 찾고, 종류가 없는(cust) 레이아웃은 자리표시 구성으로 본다(이름은 보지 않음)
"""
import re

FONT = "맑은 고딕"
IN = 914400  # EMU / in
W, H = 12192000, 6858000  # 16:9(13.333 x 7.5in)
MX = int(0.6 * IN)  # 좌우 여백
CW = W - 2 * MX  # 내용 폭
TY, TH = int(0.4 * IN), int(0.9 * IN)  # 제목 자리
BY = int(1.45 * IN)  # 본문 위 끝
BH = H - BY - int(0.55 * IN)  # 본문 높이
GAP_COL = int(0.4 * IN)  # 2단 사이
COL = (CW - GAP_COL) // 2
HEAD_H = int(0.55 * IN)  # 2단 머리 칸
DEFAULT = "공공 · 보고"
ORDER = ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink")

# 분위기마다: 테마 12색(ORDER 차례) · 제목(크기, 색) · 표지 제목 크기 · 본문 1 ~ 3단 크기 · 숫자 카드 값 크기 · 장식 · 진한 표지/간지
MOODS = {
    "공공 · 보고": {"colors": ("1F1F1F", "FFFFFF", "1B2A4A", "EEF2F7", "2F5597", "1B2A4A", "7F8FA6", "C9A227", "5B9BD5",
                              "A5A5A5", "2F5597", "7030A0"),
                  "title": (28, "tx2"), "cover": 40, "body": (20, 18, 16), "number": 40, "deco": "band", "dark": False},
    "사무 · 개발": {"colors": ("262626", "FFFFFF", "333F48", "F2F4F5", "00897B", "455A64", "26A69A", "F9A825", "5C6BC0",
                              "8D6E63", "00897B", "6A1B9A"),
                  "title": (28, "tx2"), "cover": 40, "body": (20, 16, 14), "number": 40, "deco": "bar", "dark": False},
    "제품 · 소개": {"colors": ("1A1A1A", "FFFFFF", "1E2229", "F5F3F0", "E8590C", "1E2229", "F59F00", "868E96", "FD7E14",
                              "495057", "E8590C", "7048E8"),
                  "title": (32, "tx1"), "cover": 44, "body": (22, 18, 16), "number": 48, "deco": "underline", "dark": True},
    "교육 · 강의": {"colors": ("263238", "FFFDF7", "2E6B30", "F1F8E9", "388E3C", "F9A825", "8BC34A", "FFB300", "26A69A",
                              "795548", "388E3C", "6A1B9A"),
                  "title": (30, "tx2"), "cover": 40, "body": (24, 20, 18), "number": 44, "deco": "foot", "dark": False},
}
WANT = {"cover": ("title",), "section": ("secHead",), "bullets": ("obj",), "two": ("twoTxTwoObj", "twoObj", "obj"),
        "numbers": ("titleOnly", "obj"), "table": ("titleOnly", "obj"), "timeline": ("titleOnly", "obj")}
FOOT = {"dt", "ftr", "sldNum"}
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def key(text: str) -> str:
    return re.sub(r"[\s·・ㆍ]", "", text)


def pick(text: str | None) -> tuple[str, str | None]:
    """toc.md 분위기 줄의 글(이유 괄호 앞) -> (분위기 이름, 경고 또는 None). 띄어쓰기 · 가운뎃점은 보지 않음"""
    if text is None:
        return DEFAULT, f"분위기 줄 없음: {DEFAULT}로 만듦"
    name = text.split("(")[0].strip()
    got = next((m for m in MOODS if key(m) == key(name)), None)
    return (got, None) if got else (DEFAULT, f"모르는 분위기 '{name[:20]}': {DEFAULT}로 만듦")


def ph_type(ph) -> str:
    return ph._element.ph.get("type", "obj")


def shape_kind(layout) -> str | None:
    """자리표시 구성으로 본 레이아웃 꼴(종류가 없는 서식용)"""
    phs = [(ph_type(p), p._element.ph.get("orient", "horz")) for p in layout.placeholders if ph_type(p) not in FOOT]
    titles = [t for t, _ in phs if t in ("title", "ctrTitle")]
    rest = [t for t, _ in phs if t not in ("title", "ctrTitle")]
    if len(titles) != 1 or any(o != "horz" for _, o in phs):
        return None
    if titles[0] == "ctrTitle":
        return "title"
    if not rest:
        return "titleOnly"
    if rest == ["body"]:
        return "secHead"
    if rest == ["obj"]:
        return "obj"
    if all(t in ("body", "obj") for t in rest):
        return {4: "twoTxTwoObj", 2: "twoObj"}.get(len(rest))
    return None


def layout_for(prs, kind: str):
    """장 유형 -> 레이아웃: 원하는 종류마다 type이 같은 것, 없으면 종류 없는(cust) 레이아웃 중 구성이 같은 것"""
    for want in WANT[kind]:
        for lay in prs.slide_layouts:
            t = lay._element.get("type", "cust")
            if t == want or t == "cust" and shape_kind(lay) == want:
                return lay
    return layout_for(prs, "bullets") if kind != "bullets" else prs.slide_layouts[1 if len(prs.slide_layouts) > 1 else 0]


def content_rect(prs) -> tuple[int, int, int, int]:
    """내용 칸 = 글머리 레이아웃의 본문 자리(없으면 장의 가운데 90%)"""
    body = next((p for p in layout_for(prs, "bullets").placeholders if p.placeholder_format.idx == 1), None)
    if body is not None:
        return body.left, body.top, body.width, body.height
    sw, sh = prs.slide_width, prs.slide_height
    return sw // 20, sh // 4, sw * 9 // 10, sh * 2 // 3


def _put(shape, x, y, w, h) -> None:
    shape.left, shape.top, shape.width, shape.height = int(x), int(y), int(w), int(h)  # 넷 다 적음(하나라도 빠지면 0)


def _fill(parent, scheme: str) -> None:
    """parent(a:defRPr · a:bgPr 등)의 채움을 테마 색 하나로"""
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import qn

    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:blipFill", "a:pattFill", "a:grpFill"):
        for old in parent.findall(qn(tag)):
            parent.remove(old)
    at = 1 if len(parent) and parent[0].tag == qn("a:ln") else 0
    parent.insert(at, parse_xml(f'<a:solidFill xmlns:a="{NS_A}"><a:schemeClr val="{scheme}"/></a:solidFill>'))


def _lvl1(ph, algn=None, sz=None, b=None, color=None) -> None:
    """레이아웃 자리표시의 a:lstStyle 1단 서식"""
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import qn

    body = ph._element.find(qn("p:txBody"))
    lst = body.find(qn("a:lstStyle"))
    if lst is None:
        lst = parse_xml(f'<a:lstStyle xmlns:a="{NS_A}"/>')
        body.find(qn("a:bodyPr")).addnext(lst)
    lvl = lst.find(qn("a:lvl1pPr"))
    if lvl is None:
        lvl = parse_xml(f'<a:lvl1pPr xmlns:a="{NS_A}"/>')
        lst.insert(1 if len(lst) and lst[0].tag == qn("a:defPPr") else 0, lvl)
    if algn:
        lvl.set("algn", algn)
    d = lvl.find(qn("a:defRPr"))
    if d is None:
        d = parse_xml(f'<a:defRPr xmlns:a="{NS_A}"/>')
        ext = lvl.find(qn("a:extLst"))
        ext.addprevious(d) if ext is not None else lvl.append(d)
    if sz:
        d.set("sz", str(sz * 100))
    if b is not None:
        d.set("b", "1" if b else "0")
    if color:
        _fill(d, color)


def _deco(layout, x, y, w, h, color, prst: str = "rect") -> None:
    """레이아웃 장식 도형(테마 색, 그림자 · 테두리 없음). 자리표시보다 뒤에 깐다"""
    from pptx.oxml.ns import qn
    from pptx.oxml.shapes.autoshape import CT_Shape

    tree = layout.shapes._spTree
    sid = max([int(e.get("id")) for e in tree.iter(qn("p:cNvPr"))] + [1]) + 1
    sp = CT_Shape.new_autoshape_sp(sid, f"장식 {sid}", prst, int(x), int(y), int(w), int(h))
    style = sp.find(qn("p:style"))
    if style is not None:
        sp.remove(style)
    tree.insert(2, sp)  # p:nvGrpSpPr · p:grpSpPr 다음 = 맨 뒤
    shape = next(s for s in layout.shapes if s.shape_id == sid)
    shape.fill.solid()
    shape.fill.fore_color.theme_color = color
    shape.line.fill.background()


def _dark(layout) -> None:
    """진한 바탕(tx2) + 자리표시 글은 밝은 테마 색(bg1)"""
    from pptx.oxml import parse_xml

    bg = parse_xml(f'<p:bg xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{NS_A}">'
                   '<p:bgPr><a:solidFill><a:schemeClr val="tx2"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>')
    layout._element.cSld.insert(0, bg)
    for ph in layout.placeholders:
        if ph_type(ph) not in FOOT:
            _lvl1(ph, color="bg1")


def build(name: str):
    """분위기 이름 -> 장이 없는 16:9 Presentation"""
    import pptx
    from lxml import etree
    from pptx.enum.dml import MSO_THEME_COLOR as TC
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn

    m = MOODS[name]
    prs = pptx.Presentation()
    scale = W / prs.slide_width
    master, layouts = prs.slide_master, list(prs.slide_layouts)
    seen = [(ph, ph.left, ph.top, ph.width, ph.height) for holder in (master, *layouts) for ph in holder.placeholders]
    prs.slide_width, prs.slide_height = W, H
    for ph, x, y, w, h in seen:  # 먼저 다 읽고 쓴다(레이아웃 값은 마스터에서 물려받으므로)
        if None not in (x, y, w, h):
            _put(ph, x * scale, y, w * scale, h)
    shift = int(0.22 * IN) if m["deco"] == "bar" else 0  # 제목 앞 세로 막대 자리
    title_box = (MX + shift, TY, CW - shift, TH)

    # 테마 색 · 글꼴
    part = master.part.part_related_by(RT.THEME)
    root = etree.fromstring(part.blob)
    scheme = root.find(f".//{{{NS_A}}}clrScheme")
    for tag, val in zip(ORDER, m["colors"]):
        el = scheme.find(f"{{{NS_A}}}{tag}")
        for child in list(el):
            el.remove(child)
        etree.SubElement(el, f"{{{NS_A}}}srgbClr", val=val)
    for f in ("majorFont", "minorFont"):
        font = root.find(f".//{{{NS_A}}}{f}")
        for tag in ("latin", "ea"):
            font.find(f"{{{NS_A}}}{tag}").set("typeface", FONT)
        for s in font.findall(f"{{{NS_A}}}font"):
            if s.get("script") == "Hang":
                s.set("typeface", FONT)
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # 마스터 글 스타일 · 자리표시
    styles = master._element.find(qn("p:txStyles"))
    t1 = styles.find(qn("p:titleStyle")).find(qn("a:lvl1pPr"))
    t1.set("algn", "l")
    d = t1.find(qn("a:defRPr"))
    d.set("sz", str(m["title"][0] * 100))
    d.set("b", "1")
    _fill(d, m["title"][1])
    body_style = styles.find(qn("p:bodyStyle"))
    for i, sz in enumerate(m["body"], 1):
        body_style.find(qn(f"a:lvl{i}pPr")).find(qn("a:defRPr")).set("sz", str(sz * 100))
    for ph in master.placeholders:
        t = ph_type(ph)
        if t == "title":
            _put(ph, *title_box)
        elif t == "body":
            _put(ph, MX, BY, CW, BH)

    # 레이아웃 자리표시
    for lay in layouts:
        t = lay._element.get("type")
        phs = [p for p in lay.placeholders if ph_type(p) not in FOOT]
        for p in phs:
            for d in p._element.iter(qn("a:defRPr")):  # 기본 서식의 4:3용 크기 · 대문자 바꿈을 지워 마스터 글 스타일을 따름
                d.attrib.pop("cap", None)
                if ph_type(p) not in ("title", "ctrTitle"):
                    d.attrib.pop("sz", None)
            if ph_type(p) == "title":
                _put(p, *title_box)
        if t == "obj":
            for p in phs:
                if ph_type(p) == "obj":
                    _put(p, MX, BY, CW, BH)
        elif t == "twoObj":
            for i, p in enumerate(sorted((p for p in phs if ph_type(p) == "obj"), key=lambda p: p.left)):
                _put(p, MX + i * (COL + GAP_COL), BY, COL, BH)
        elif t == "twoTxTwoObj":
            for kind, y, h in (("body", BY, HEAD_H), ("obj", BY + HEAD_H + int(0.1 * IN), BH - HEAD_H - int(0.1 * IN))):
                for i, p in enumerate(sorted((p for p in phs if ph_type(p) == kind), key=lambda p: p.left)):
                    _put(p, MX + i * (COL + GAP_COL), y, COL, h)
                    if kind == "body":
                        _lvl1(p, b=True)
        elif t == "secHead":
            for p in phs:
                if ph_type(p) == "title":
                    _put(p, MX, int(2.5 * IN), CW, int(1.2 * IN))
                    _lvl1(p, algn="l", sz=36, b=True)
                else:
                    _put(p, MX, int(3.8 * IN), CW, int(0.8 * IN))
        elif t == "title":
            for p in phs:
                if ph_type(p) == "ctrTitle":
                    _put(p, MX, int(2.2 * IN), CW, int(1.4 * IN))
                    _lvl1(p, algn="l", sz=m["cover"], b=True)
                else:
                    _put(p, MX, int(3.75 * IN), CW, int(0.8 * IN))
                    _lvl1(p, algn="l", sz=20)

    # 진한 표지 · 간지, 장식
    for lay in layouts:
        t = lay._element.get("type")
        if m["dark"] and t in ("title", "secHead"):
            _dark(lay)
        if t not in ("title", "secHead", "obj", "twoObj", "twoTxTwoObj", "titleOnly"):
            continue
        if m["deco"] == "band":
            _deco(lay, 0, 0, W, int(0.14 * IN), TC.TEXT_2)
        elif m["deco"] == "foot":
            _deco(lay, 0, H - int(0.15 * IN), W, int(0.15 * IN), TC.ACCENT_2)
        elif m["deco"] == "bar" and t not in ("title", "secHead"):
            _deco(lay, MX, TY + int(0.2 * IN), int(0.07 * IN), TH - int(0.4 * IN), TC.ACCENT_1)
        elif m["deco"] == "bar":
            _deco(lay, MX, int(2.0 * IN), int(1.0 * IN), int(0.07 * IN), TC.ACCENT_1)
        elif m["deco"] == "underline" and t in ("title", "secHead"):
            _deco(lay, MX, int(2.0 * IN), int(1.2 * IN), int(0.08 * IN), TC.ACCENT_1)
        elif m["deco"] == "underline":
            _deco(lay, MX, TY + TH + int(0.02 * IN), int(0.9 * IN), int(0.06 * IN), TC.ACCENT_1)
    return prs
