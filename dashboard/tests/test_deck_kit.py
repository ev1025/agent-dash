"""조각 47: deck_kit 장 틀 · 표지 · 구조 부품(frame · cover · locator · colored_line · anatomy · axis · tree · 점선).
부품마다 모양 단언 + 그 부품으로 만든 장을 deck.py(측정표)에 넣어 막음 0 · 부품 탓 알림 0"""
import sys

import pytest

from test_public_docs import COVER, DOCS, REPO, build_py, deck_tool

SEG = [("[R1]", "반복", "66788A", False), ("MVT", "장비", "66788A", False), ("20200102", "날짜", "66788A", False),
       ("FLT", "상태", "C85A24", False), ("WEAR", "손상 유형", "C85A24", True)]
SEP = ["", "_", "_", "_"]
RAW = "[R1]MVT_20200102_FLT_WEAR"
MEAN = ["반복 촬영 번호", "장비 이름", "찍은 날(연월일)", "정상 NRM, 이상 FLT", "이상일 때만 붙는 손상 종류와 위치를 적는 칸"]
SEG8 = SEG[:3] + [("143005", "시각", "66788A", False), ("CAM2", "카메라", "3D5A80", False)] + SEG[3:] + [
    ("v3", "판", "1F8577", True)]
SEP8 = ["", "_", "_", "_", "_", "_", "_"]
MEAN8 = ["반복 촬영 번호", "장비 이름", "찍은 날(연월일)", "찍은 시각(시분초)", "카메라 번호", "정상 NRM, 이상 FLT",
         "이상일 때만 붙는 손상 종류", "판 번호"]  # 실제 길이의 뜻(8칸 좁은 카드에서 한글 1 ~ 2자 줄이 생기는 길이)
S17 = [(f"F{i}", f"칸{i}", "3D5A80", i % 5 == 4) for i in range(17)]
LONG_K = "2부 · 공유 드라이브로 옮기는 백업 절차"
FIVE = ["01 백업 준비", "02 드라이브 연결", "03 설정 저장", "04 확인", "05 종료"]
MVT16 = [("[R1]", "반복", "66788A", False), ("MVT", "고정", "66788A", False), ("20200102", "날짜", "66788A", False),
         ("0930", "시간", "66788A", False), ("FLT", "상태", "C85A24", False), ("WEAR", "손상 유형", "C85A24", True),
         ("LVL1", "손상 단계", "C85A24", True), ("PT-AA", "위치", "1F8577", False), ("150W", "정격", "3D5A80", False),
         ("AL", "재질", "3D5A80", False), ("MTR", "모터/축계", "3D5A80", False), ("INDUC", "종류", "3D5A80", False),
         ("001", "모터 상태", "A2741A", False), ("LD2", "전류+속도", "A2741A", False), ("T25", "온도", "A2741A", False),
         ("RV7.4-7.3", "속도 변화", "A2741A", True)]
MVT16_SEP = [""] + ["_"] * 14
MVT16_RAW = "[R1]MVT_20200102_0930_FLT_WEAR_LVL1_PT-AA_150W_AL_MTR_INDUC_001_LD2_T25_RV7.4-7.3"
HEAD = (f"SEG, SEP, SEG8, SEP8, S17 = {SEG!r}, {SEP!r}, {SEG8!r}, {SEP8!r}, {S17!r}\n"
        f"MVT16, MVT16_SEP = {MVT16!r}, {MVT16_SEP!r}\n")  # build.py 장 몸 앞에
# 부품이 만들면 안 되는 알림(장 구성 탓인 휑한 장 · 아래 빈 띠 · 계획 없음 등은 부품 시험이 아님)
BAD = ("넓은 글상자", "작은 글자", "가장자리", "제목 두 줄", "제목 아래 빈 띠", "둥근 바탕", "자동 줄임", "쪼갠 이름표",
       "빈 카드", "면 없는 장", "부품 다시 만듦")


@pytest.fixture
def k():
    sys.path.insert(0, str(REPO / "tools" / "docs"))
    try:
        import deck_kit
    finally:
        sys.path.pop(0)
    return deck_kit


@pytest.fixture
def new(k):
    """새 장(빈 배치)을 만드는 함수"""
    from pptx import Presentation
    prs = Presentation()
    prs.slide_width, prs.slide_height = k.W, k.H
    return lambda: prs.slides.add_slide(prs.slide_layouts[6])


def fill(shape) -> str:
    return str(shape.fill.fore_color.rgb)


def ink(shape) -> str:
    return str(shape.text_frame.paragraphs[0].runs[0].font.color.rgb)


def size(shape) -> float:
    return shape.text_frame.paragraphs[0].runs[0].font.size.pt


def dash(shape) -> list:
    return shape._element.xpath(".//a:prstDash/@val")


def texts(slide) -> dict:
    return {x.text_frame.text: x for x in slide.shapes if x.has_text_frame and x.text_frame.text}


def inside(a, b) -> bool:
    return b.left <= a.left and b.top <= a.top and a.left + a.width <= b.left + b.width and a.top + a.height <= b.top + b.height


def passes(path, *bodies, pages=None):
    """장 몸들을 build.py로 deck.py에 넣어 막음 0 · 부품 탓 알림 0"""
    if not bodies[0].startswith(("k.cover", COVER)):  # 부품 장은 본문 자리에서 잰다(1장은 표지 규칙, 조각 70)
        bodies, pages = (COVER, *bodies), (pages or len(bodies)) + 1
    code, res, _ = deck_tool(path, build_py(*(HEAD + b for b in bodies)), pages=pages or len(bodies))
    assert code == 0 and res["ok"] and not [b for b in res["block"] if not b.startswith("둥근 카드 위주")], res  # 덱 섞임은 부품 몫이 아님
    assert not [w for w in res["warn"] if w.startswith(BAD)], res["warn"]
    return res


@DOCS
def test_dashed(k, new, tmp_path):
    """선택 · 조건부 칸 표시는 하나: card · _pill · chips의 dashed = 1.5pt 점선(a:prstDash dash). 기본은 점선 없음"""
    from pptx.util import Pt
    s = new()
    c = k.card(s, k.IN, k.IN, 3 * k.IN, k.IN, line="C85A24", dashed=True)
    plain = k.card(s, k.IN, 2.5 * k.IN, 3 * k.IN, k.IN)
    assert dash(c) == ["dash"] and c.line.width == Pt(1.5) and str(c.line.color.rgb) == "C85A24"
    assert dash(plain) == [] and plain.line.width == Pt(0.75)
    p = k._pill(s, 5 * k.IN, k.IN, 2 * k.IN, 0.5 * k.IN, "WEAR", 15, "FFFFFF", "C85A24", dashed=True)
    assert dash(p) == ["dash"] and str(p.line.color.rgb) == "C85A24" and fill(p) == "FFFFFF" and ink(p) == "C85A24"
    assert dash(k._pill(s, 5 * k.IN, 2 * k.IN, 2 * k.IN, 0.5 * k.IN, "FLT", 15, "C85A24", "FFFFFF")) == []
    # 점선 꼴은 하나: chips 기본 채움(EEF2F7)이어도 흰 채움
    assert all(dash(x) == ["dash"] and fill(x) == "FFFFFF" for x in k.chips(s, k.IN, 4 * k.IN, ["SPOT", "CRK"], dashed=True))
    assert dash(k.chips(s, k.IN, 5 * k.IN, ["NRM"])[0]) == [] and fill(k.chips(s, k.IN, 6 * k.IN, ["NRM"])[0]) == "EEF2F7"
    with pytest.raises(ValueError):  # 선 없는 점선 카드는 조용히 넘기지 않음
        k.card(s, k.IN, k.IN, k.IN, k.IN, line=None, dashed=True)
    passes(tmp_path, COVER, 'k.card(s, 0.6 * k.IN, 1.5 * k.IN, 6 * k.IN, 1.2 * k.IN, line="C85A24", dashed=True)\n'
                            'k.add_text(s, 0.9 * k.IN, 1.8 * k.IN, 3 * k.IN, k.line_h(18), "선택 칸", 18)\n'
                            'k.chips(s, 0.6 * k.IN, 3.2 * k.IN, ["SPOT", "CRK"], dashed=True)')


@DOCS
def test_locator(k, new):
    """파일명 속 위치: 글 없는 작은 칸 줄, 켠 칸만 그 구역 색 · 나머지 off. 선택 칸도 점선 없이 같은 칸(조각 47 6바퀴 심사 3명:
    0.13in 칸의 점선이 PowerPoint에서 뭉친 덩어리로 보임. 선택 여부는 본문 칩 · 카드의 점선이 말함)"""
    s = new()
    cells = k.locator(s, k.IN, 6 * k.IN, SEG, {3})
    assert len(cells) == len(SEG) and [fill(c) for c in cells] == ["E2E7EC"] * 3 + ["C85A24", "E2E7EC"]
    assert not any(dash(c) for c in cells) and not any(c.text_frame.text for c in cells)
    assert {(c.width, c.height, c.top) for c in cells} == {(int(0.34 * k.IN), int(0.13 * k.IN), 6 * k.IN)}
    assert [c.left for c in cells] == [k.IN + i * int(0.39 * k.IN) for i in range(5)]
    on = k.locator(s, k.IN, 6.5 * k.IN, SEG, {4})
    assert fill(on[4]) == "C85A24" and not dash(on[4]) and fill(on[3]) == "E2E7EC"
    assert [fill(c) for c in k.locator(s, k.IN, 5 * k.IN, SEG, 3)] == [fill(c) for c in cells]  # 번호 하나도 됨
    assert fill(k.locator(s, k.IN, 5.5 * k.IN, SEG, 0)[0]) == "66788A"  # 0번도 켬(빈 값으로 보지 않음)
    for bad in (lambda: k.locator(s, k.IN, k.IN, [], {0}), lambda: k.colored_line(s, k.IN, k.IN, 5 * k.IN, []),
                lambda: k.anatomy(s, k.IN, k.IN, 5 * k.IN, [], [], top=False)):
        with pytest.raises(ValueError, match="seg가 비었음"):
            bad()


@DOCS
def test_frame(k, new, tmp_path):
    """본문 장 틀: 머리 작은 글 · 오른쪽 위 진행 알약 · 제목 한 줄 30pt(안 들면 28pt) · 요지 · 꼬리(출처 또는 locator · n / 전체).
    본문 시작 y는 요지가 있으면 1.9in, 없으면 1.5in"""
    s = new()
    y = k.frame(s, 2, 5, "백업은 공유 드라이브로", kicker="백업 절차", lead="개인 폴더는 종료 때 지워진다", source="출처: 안내문",
                steps=["01 백업", "02 설정 저장", "03 종료"], step=0)
    assert y == int(1.9 * k.IN)
    t = texts(s)
    title, kick, lead = t["백업은 공유 드라이브로"], t["백업 절차"], t["개인 폴더는 종료 때 지워진다"]
    assert (title.left, title.top, size(title)) == (int(0.6 * k.IN), int(0.75 * k.IN), 30)
    assert title.text_frame.paragraphs[0].runs[0].font.bold and ink(title) == "1F2A37"
    assert (kick.left, kick.top, size(kick), ink(kick)) == (int(0.6 * k.IN), int(0.3 * k.IN), 14, "1F8577")
    assert (lead.top, size(lead), ink(lead)) == (int(1.4 * k.IN), 16, "5B6573")
    pills = [t[x] for x in ("01 백업", "02 설정 저장", "03 종료")]
    assert fill(pills[0]) == "1B2431" and fill(pills[1]) != "1B2431" and pills[-1].left + pills[-1].width == k.W - int(0.6 * k.IN)
    assert {p.height for p in pills} == {int(0.34 * k.IN)} and pills[0].top < kick.top + kick.height // 2 < pills[0].top + pills[0].height
    assert "2 / 5" in t and "출처: 안내문" in t
    long = "파일 이름 다섯 칸 가운데 뒤의 두 칸은 판정 결과까지 담는다"
    bw = k.W - int(1.2 * k.IN)
    assert k._lines(long, bw, 30, True) == 2 and k._lines(long, bw, 28, True) == 1  # 30pt면 두 줄, 28pt면 한 줄
    s2 = new()
    assert k.frame(s2, 3, 5, long, seg=SEG, active={3}) == int(1.5 * k.IN)
    t2 = texts(s2)
    assert size(t2[long]) == 28 and set(t2) == {long, "3 / 5"}  # 출처 없음 · 머리 글 없음
    cells = [x for x in s2.shapes if x.has_text_frame and not x.text_frame.text]
    assert len(cells) == len(SEG) and fill(cells[3]) == "C85A24" and cells[0].left == int(0.6 * k.IN) + k.INSET_X // 2
    assert abs((cells[0].top + cells[0].height / 2) - (t2["3 / 5"].top + t2["3 / 5"].height / 2)) <= 1  # 꼬리 줄 가운데
    s3 = new()  # 26pt로도 넘치는 제목은 넘친 줄만큼 본문이 내려간다
    assert k.frame(s3, 4, 5, long + " 그리고 판정 근거") == int(1.5 * k.IN) + k.line_h(26, 2) - k.line_h(26)
    s4 = new()  # 긴 머리 글 + 5단계: 머리 글 상자는 첫 알약 왼쪽에서 끝남(안 들면 알약 글 12 -> 10pt)
    k.frame(s4, 2, 3, "제목", kicker=LONG_K, steps=FIVE, step=1)
    t4 = texts(s4)
    assert t4[LONG_K].left + t4[LONG_K].width + int(0.2 * k.IN) <= t4[FIVE[0]].left and size(t4[LONG_K]) == 14
    assert t4[LONG_K].text_frame.word_wrap is False and {size(t4[x]) for x in FIVE} <= {12, 10}
    s5 = new()
    with pytest.raises(ValueError, match="한 줄에 안 들어감"):  # 10pt 알약으로도 안 되면 알림(장에 반쯤 그린 것 없음)
        k.frame(s5, 2, 3, "제목", kicker=LONG_K + " 그리고 설정 저장과 종료까지 한 번에", steps=FIVE, step=1)
    with pytest.raises(ValueError, match="진행 알약 글이 김"):  # 13바퀴(심사 2명): 알약은 번호 + 짧은 이름
        k.frame(s5, 2, 3, "제목", steps=["01 백업", "02 작업 중단 · 설정 저장"], step=1)
    with pytest.raises(ValueError, match="출처"):  # 긴 출처는 'n / 전체'와 겹치거나 장 밖으로 나감
        k.frame(s5, 2, 3, "제목", source="출처: " + "아주 긴 출처 문구 " * 12)
    assert len(s5.shapes) == 0
    body = lambda: "".join(f'k.add_text(s, 0.9 * k.IN, y + {0.25 + 0.7 * i} * k.IN, 5 * k.IN, k.line_h(16), "본문 {i}", 16)\n'
                           for i in range(6))
    plate = "k.card(s, 0.6 * k.IN, y, 12.133 * k.IN, 6.5 * k.IN - y)\n"
    res = passes(tmp_path, COVER,
                 'y = k.frame(s, 2, 4, "백업은 공유 드라이브로", kicker="백업 절차", lead="개인 폴더는 종료 때 지워진다", '
                 'source="출처: 안내문", steps=["01 백업", "02 설정 저장", "03 종료"], step=0)\n' + plate + body(),
                 f'y = k.frame(s, 3, 4, "{long}", kicker="파일 이름", seg=SEG, active={{3, 4}})\n' + plate + body(),
                 f'y = k.frame(s, 4, 4, "공유 드라이브 연결", kicker="{LONG_K}", steps={FIVE!r}, step=1)\n' + plate + body())
    assert not [w for w in res["warn"] if w.startswith(("휑한 장", "아래 빈 띠", "간지"))], res["warn"]


def png(path, color) -> None:
    from PIL import Image
    Image.new("RGBA", (400, 80), color).save(path)


@pytest.fixture
def branded(tmp_path):
    """상황판이 넣는 로고 자리(지어낸 그림) · 팀 · 작성자"""
    (tmp_path / "logo").mkdir()
    png(tmp_path / "logo" / "on-dark.png", "white")
    png(tmp_path / "logo" / "on-light.png", "navy")
    return {"logo": True, "team": "시설운영 2팀", "author": "아무개", "logo_dir": str(tmp_path / "logo")}


@DOCS
def test_cover(k, new, tmp_path, branded):
    """조각 70: 표지는 주제 · 부제 · 로고 · 팀 · 작성자뿐. 제목은 글씨를 줄여 한 줄(30pt까지), 팀 · 작성자 · 로고는 작성창
    값이라 cover()가 brand.json에서 스스로 넣는다. 바탕에 맞는 로고(어두운 바탕 = on-dark)만 쓰고, 끄면 그림이 없다"""
    import hashlib
    s = new()
    out = k.cover(s, "짧은 제목", "부제 한 줄")
    t = texts(s)
    assert size(t["짧은 제목\n부제 한 줄"]) == 48 and fill(out[0]) == "1B2431" and len(out) == 3  # 바탕 · 왼쪽 띠 · 글 하나
    long = "서재 이용 야간 개방 · 좌석 알림 4개년 운영 계획"
    s = new()
    k.cover(s, long)
    title = texts(s)[long]
    assert 30 <= size(title) < 44 and k._lines(long, title.width, size(title), True) == 1
    s = new()
    with pytest.raises(ValueError, match="표지"):
        k.cover(s, "아주 긴 제목 " * 40)
    assert len(s.shapes) == 0
    want = {f: hashlib.sha1((tmp_path / "logo" / f"on-{f}.png").read_bytes()).hexdigest() for f in ("dark", "light")}
    from pptx import Presentation
    for name, arg in (("dark", ""), ("light", ", light=True")):
        code, res, o = deck_tool(tmp_path / name, build_py(f'k.cover(s, "{long}", "2027년 신규 시설 배치안"{arg})'), pages=1, brand=branded)
        assert code == 0 and res["ok"] and res["block"] == [] and not [w for w in res["warn"] if "표지" in w or "로고" in w], res
        cover = Presentation(o / "p.pptx").slides[0]
        assert [x.image.sha1 for x in cover.shapes if x.shape_type == 13] == [want[name]]
        assert {"시설운영 2팀", "아무개"} <= {x.text_frame.text.replace("\xa0", " ") for x in cover.shapes if x.has_text_frame}
        said = (o / "text.md").read_text(encoding="utf-8")
        assert "2팀" not in said and "아무개" not in said and "4개년" in said  # 사람이 쓴 값은 원문 대조에서 뺌
    code, res, o = deck_tool(tmp_path / "off", build_py(f'k.cover(s, "{long}")'), pages=1, brand=branded | {"logo": False, "team": ""})
    assert res["block"] == [] and not [x for x in Presentation(o / "p.pptx").slides[0].shapes if x.shape_type == 13]
    code, res, _ = deck_tool(tmp_path / "gone", build_py(f'k.cover(s, "{long}")'), pages=1, brand=branded | {"logo_dir": str(tmp_path / "none")})
    assert res["ok"] and res["block"] == [] and [w for w in res["warn"] if w.startswith("로고 없음")]


@DOCS
def test_cover_notes(k, tmp_path, branded):
    """조각 70: 표지에 다른 것을 더하면 막고(`표지 글 많음`), 팀 · 작성자 · 로고가 빠지면 막고(`표지 빠짐`), 로고 아닌 그림과 본문 장의
    로고는 그림 막기에 걸린다. 부제가 제목 낱말을 되풀이하면(든 낱말도: 개방 · 야간개방) 알림"""
    bare = 'k.add_text(s, k.IN, k.IN, 6 * k.IN, k.line_h(32), "시험 발표", 32, bold=True)\n'
    many = "".join(f'k.add_text(s, k.IN, {2 + i} * k.IN, 6 * k.IN, k.line_h(16), "덧붙임 {i}", 16)\n' for i in range(3))
    _, res, _ = deck_tool(tmp_path / "a", build_py(bare + many), pages=1, brand=branded)
    assert [b.split("(")[0] + b.split("(")[1][:12] for b in res["block"]] == ["표지 빠짐: 1장팀 · 작성자 · 로고", "표지 글 많음: 1장4덩이: 주제 · 부제"], res
    body = 'k.logo(s, 5 * k.IN, 3 * k.IN)\n'
    _, res, _ = deck_tool(tmp_path / "b", build_py('k.cover(s, "시험 발표")', body), pages=2, brand=branded)
    assert [b.split(" '")[0] for b in res["block"]] == ["그림: 2장"], res
    rep = 'k.cover(s, "동네 서재 야간 개방 · 좌석 운영 계획", "동네 서재 야간개방 시스템")'
    _, res, _ = deck_tool(tmp_path / "c", build_py(rep), pages=1)
    assert [w for w in res["warn"] if w.startswith("표지 되풀이")], res
    two = 'k.add_text(s, k.IN, k.IN, 5 * k.IN, k.line_h(44, 2), "두 줄로 넘어가는 표지 제목입니다", 44, bold=True)'
    _, res, _ = deck_tool(tmp_path / "d", build_py(two), pages=1)
    assert [w for w in res["warn"] if w.startswith("표지 제목 두 줄")], res


FLOW = '[("기존 회원증", "이름을 넘겨줌", ""), ("좌석 배정", "창가 · 복도 자리, 지도에 위치 표시", "우리"), ("통합 출입 관리대 연결", "출입 값과 합침", ""), ("알림", "웹 · 문자", "우리")]'
ROWS = '[("열쇠 책임 넘어옴", "신청서에 제외 범위 적기"), ("당번 겹침", "모집 전 참여 뜻 확인"), ("명단 못 받음", "개관 3개월 안에 제공 약속")]'


@DOCS
def test_open_parts(k, new, tmp_path):
    """조각 70: 카드 없는 꼴. stack은 제목 줄 수와 상관없이 설명이 바로 아래(한 글상자), flow는 맡은 쪽만 색 띠 + 띠 위 이름,
    rows는 줄 사이에만 선, band는 각진 띠 안 세로 가운데, side는 왼쪽 전체 높이 면. 만든 장은 막음 0 · 부품 탓 알림 0"""
    from pptx.enum.shapes import MSO_SHAPE
    s = new()
    box = k.stack(s, 0, 0, 2 * k.IN, [("제목", 18, True, "111111"), ("설명 글", 14, False, "222222")])
    a, b = box.text_frame.paragraphs
    assert (a.text, b.text, round(b.space_before.pt, 1), a.runs[0].font.size.pt, b.runs[0].font.size.pt) == ("제목", "설명 글", 4.9, 18, 14)
    s = new()
    k.flow(s, 0.6 * k.IN, 1.6 * k.IN, 12.1 * k.IN, eval(FLOW))
    arrows = [x for x in s.shapes if x.shape_type == 1]
    assert {x.auto_shape_type for x in arrows} == {MSO_SHAPE.PENTAGON} and [fill(x) for x in arrows] == ["66788A", "2F5597"] * 2
    who = [x for x in s.shapes if x.has_text_frame and x.text_frame.text == "우리"]
    assert len(who) == 2 and all(x.top + x.height <= arrows[0].top for x in who)
    s = new()
    end = k.rows(s, 0.6 * k.IN, 1.6 * k.IN, 12.1 * k.IN, eval(ROWS), h=4 * k.IN)
    assert abs(end - 5.6 * k.IN) < 9 and sum(x.shape_type != 17 for x in s.shapes) == 2  # 선은 줄 사이 둘뿐
    s = new()
    end = k.band(s, 0, 4.8 * k.IN, k.W, "개관 전 확인", ["운영 주체", "담당 직원", "제외 범위"])
    plate, *words = s.shapes
    assert plate.auto_shape_type == MSO_SHAPE.RECTANGLE and all((x.top, x.height) == (plate.top, plate.height) for x in words)
    assert {x.text_frame.vertical_anchor for x in words} == {3} and end == plate.top + plate.height
    with pytest.raises(ValueError, match="6.6in"):
        k.band(new(), 0, 6 * k.IN, k.W, "개관 전 확인", ["운영 주체", "담당 직원"])
    with pytest.raises(ValueError, match="6.6in"):
        k.rows(new(), 0, 1.6 * k.IN, k.W, eval(ROWS), h=6 * k.IN)
    s = new()
    box = k.stack(s, 0, 0, 4 * k.IN, [("첫 줄\n둘째 줄", 16, False, "111111"), ("다음", 16, False, "111111")], bullet="•")
    pr = [p._p.pPr for p in box.text_frame.paragraphs]  # 넣은 줄바꿈은 새 글머리가 아니라 같은 들여쓰기
    assert [x.find(x.tag.replace("pPr", "buChar")) is not None for x in pr] == [True, False, True] and len({x.get("marL") for x in pr}) == 1
    s = new()
    x, y, w = k.side(s, 3, 9, "왼쪽 면에 놓은 여러 줄 결론 제목", "머리 글", "요지 한 줄")
    assert s.shapes[0].height == k.H and x > s.shapes[0].width and x + w == k.W - int(0.6 * k.IN) and "3 / 9" in texts(s)
    s = new()
    x, y2, w = k.side(s, 3, 9, "결론 제목", steps=["01 설계", "02 구현"], step=1)
    pills = [x for x in s.shapes if x.has_text_frame and x.text_frame.text in ("01 설계", "02 구현")]
    assert len(pills) == 2 and y2 > max(p.top + p.height for p in pills) and pills[-1].left + pills[-1].width == k.W - int(0.6 * k.IN)
    with pytest.raises(ValueError, match="네 줄"):
        k.side(new(), 3, 9, "아주 긴 제목 " * 20)
    base = 'y = k.frame(s, 2, 4, "맡는 일은 배정과 알림 두 가지", source="출처: 안내문")\n'
    res = passes(tmp_path, COVER,
                 base + f'y = k.flow(s, 0.6 * k.IN, y, 12.13 * k.IN, {FLOW})\n'
                 'k.band(s, 0.6 * k.IN, 5 * k.IN, 12.13 * k.IN, "우리 밖", ["안내판 배치", "책상 구매 · 설치"], fill="E9EDF2", ink="1F2A37")',
                 base + f'y = k.rows(s, 0.6 * k.IN, y, 12.13 * k.IN, {ROWS}, h=3 * k.IN)\n'
                 'k.band(s, 0, y + 0.2 * k.IN, k.W, "개관 전 확인", ["운영 주체", "담당 직원", "제외 범위"])',
                 'x, y, w = k.side(s, 4, 4, "왼쪽 면에 놓은 여러 줄 결론 제목", "머리 글", "요지 한 줄", "출처: 안내문")\n'
                 'k.stack(s, x, y, w, [("6개월", 60, True, "2F5597"), ("이어서 하는 통합 시범", 18, False, "222222")])\n'  # 큰 숫자는 제목이 아님
                 f'k.rows(s, x, 3 * k.IN, w, {ROWS}, h=3 * k.IN)')
    assert not [w for w in res["warn"] if w.startswith(("여백", "글 사이", "제목", "세 줄"))], res["warn"]


@DOCS
def test_monotony_and_spacing(k, tmp_path):
    """조각 70: 본문 절반 넘게 둥근
    카드 묶음이면 막고, 띠 안 위아래 쏠림 · 제목과 설명 사이 틈은 알림. 각진 판 · 절반까지는 괜찮다"""
    head = 'k.add_text(s, 0.6 * k.IN, 0.6 * k.IN, 9 * k.IN, k.line_h(28), "제목", 28, bold=True)\n'
    cards = lambda r: head + "".join(
        f'k.card(s, {0.6 + 4 * i} * k.IN, 1.6 * k.IN, 3.6 * k.IN, 1.2 * k.IN, radius={r})\n'
        f'k.stack(s, {0.8 + 4 * i} * k.IN, 1.6 * k.IN, 3 * k.IN, [("이름 {i}", 18, True, "111111"), ("설명", 14, False, "222222")], h=1.2 * k.IN, anchor="m")\n'
        for i in range(3))
    round_, flat = cards(0.06), cards(0)
    _, res, _ = deck_tool(tmp_path / "a", build_py(COVER, round_, round_, round_, flat), pages=5)
    assert [b.split("(")[0] for b in res["block"]] == ["둥근 카드 위주: 2, 3, 4장"], res
    _, res, _ = deck_tool(tmp_path / "b", build_py(COVER, round_, round_, flat, flat), pages=5)
    assert res["block"] == [], res
    lean = head + 'k.callout(s, 0.6 * k.IN, 5 * k.IN, 12 * k.IN, 0.8 * k.IN, "가운데 글")\n' + ('k.card(s, 0.6 * k.IN, 1.6 * k.IN, 12 * k.IN, 1.8 * k.IN, radius=0)\n'
                   'k.add_text(s, 1 * k.IN, 1.8 * k.IN, 4 * k.IN, k.line_h(16), "위로 쏠린 글", 16)')
    gap = head + ('k.add_text(s, k.IN, 2 * k.IN, 3 * k.IN, k.line_h(18, 2), "한 줄 제목", 18, bold=True)\n'
                  'k.add_text(s, k.IN, 2 * k.IN + k.line_h(18, 2), 3 * k.IN, k.line_h(14), "설명", 14)')
    _, res, _ = deck_tool(tmp_path / "c", build_py(COVER, lean, gap), pages=3)
    got = [w.split("(")[0].split(" '")[0] for w in res["warn"] if w.startswith(("여백", "글 사이"))]
    assert got == ["여백 어긋남: 2장", "글 사이 틈: 3장"], res["warn"]


@DOCS
def test_measure_no_false_alarms(k, new, tmp_path, branded):
    """조각 70 보완: 작성창이 받는 이름(40자까지)은 길거나 바뀌는 글자가 있어도 표지가 안 막힘 · 축 · 주의 · 큰 칩은 둥근 카드로 세지 않음 ·
    제목과 주석 사이에 표가 있으면 틈이 아님 · 끝 문단 뒤 간격은 넘침이 아님 · side의 진행 알약이 왼쪽 면을 넘지 않음"""
    for i, team in enumerate(("가나다라마바사 아자차카타파하 거너더러머버서 어저처커터퍼허", "가" * 40, "가->나팀", "- 안전 3팀")):
        _, res, o = deck_tool(tmp_path / f"n{i}", build_py('k.cover(s, "야간 개방 운영 계획", "2026년 추진안")'), pages=1,
                              brand=branded | {"team": team, "author": "나" * 40})
        assert res["block"] == [] and not [w for w in res["warn"] if w.startswith(("가장자리", "표지"))], (team, res)
        assert "3팀" not in (o / "text.md").read_text(encoding="utf-8")
    base = 'y = k.frame(s, 2, 5, "기간은 여섯 달")\n'
    ax = base + 'y = k.axis(s, 0.9 * k.IN, y, 11.5 * k.IN, ("시작", "끝"), [(0.2, "가"), (0.7, "나")])\n' \
        'k.chips(s, k.IN, y + 0.3 * k.IN, ["150W 값", "100W 값", "50W 값"], pt=24)\nk.alert(s, 0.6 * k.IN, 5.4 * k.IN, 12.1 * k.IN, "늦으면 안 됨")'
    _, res, _ = deck_tool(tmp_path / "ax", build_py(COVER, ax, ax, ax, ax), pages=5)
    assert not [b for b in res["block"] if b.startswith("둥근 카드")], res["block"]
    table = base + 'k.add_text(s, 0.6 * k.IN, y, 4 * k.IN, k.line_h(18), "투입 인원", 18, bold=True)\n' \
        'y = k.minimal_table(s, 0.6 * k.IN, y + 0.4 * k.IN, 12 * k.IN, [["해", "명"], ["1", "2"], ["2", "3"]])\n' \
        'b = k.add_text(s, 0.6 * k.IN, 4.5 * k.IN, 4 * k.IN, k.line_h(14), "주석 한 줄", 14)\n' \
        'from pptx.util import Pt\nb.text_frame.paragraphs[-1].space_after = Pt(12)'
    _, res, _ = deck_tool(tmp_path / "t", build_py(COVER, table), pages=2)
    assert not [x for x in res["block"] + res["warn"] if x.startswith(("글 사이", "넘침"))], res
    s = new()
    x, *_ = k.side(s, 3, 9, "결론 제목", "STEP 02 · 공유 드라이브 연결 준비", steps=["01 설계", "02 구현", "03 시험", "04 배포", "05 정리"], step=1)
    assert min(v.left for v in s.shapes if v.has_text_frame and v.text_frame.text[:2] in ("01", "02", "03", "04", "05")) >= x
    kick, title = [next(v for v in s.shapes if v.has_text_frame and v.text_frame.text.startswith(w)) for w in ("STEP", "결론")]
    assert kick.top + kick.height <= title.top
    with pytest.raises(ValueError, match="진행 알약"):
        k.side(new(), 3, 9, "결론", steps=[f"0{i} 가나다라마바" for i in range(9)], step=1)


@DOCS
def test_colored_line(k, new, tmp_path):
    """원문 한 줄 색칠: 연한 판 위 글상자 하나, 칸마다 구역 색 굵은 조각 · 구분자는 회색. 글상자 글 == 원문, 좁으면 글자 줄임(최소 11pt)"""
    s = new()
    plate, box = k.colored_line(s, k.IN, k.IN, 8 * k.IN, SEG, sep=SEP)
    assert box.text_frame.text == RAW and plate.height >= int(0.58 * k.IN) and inside(box, plate)
    runs = box.text_frame.paragraphs[0].runs
    assert [(r.text, str(r.font.color.rgb)) for r in runs] == [
        ("[R1]", "66788A"), ("MVT", "66788A"), ("_", "8592A0"), ("20200102", "66788A"), ("_", "8592A0"), ("FLT", "C85A24"),
        ("_", "8592A0"), ("WEAR", "C85A24")]
    assert {r.font.size.pt for r in runs} == {18} and all(r.font.bold for r in runs if r.text != "_")
    assert fill(plate) == "F1F4F7" and len(box.text_frame.paragraphs) == 1
    _, narrow = k.colored_line(s, k.IN, 3 * k.IN, 3 * k.IN, SEG, sep=SEP)
    assert narrow.text_frame.text == RAW and 11 <= size(narrow) < 18
    for b in (box, narrow):  # 한 줄은 여유(PAD)까지 들어가게 줄이고(하한 11pt) 줄바꿈 끔(PowerPoint가 두 줄로 가르지 않게)
        assert b.text_frame.word_wrap is False and (size(b) == 11 or k.fit_box(RAW, size(b), True)[0] <= b.width)
        assert k.text_w(RAW, size(b) * k.BOLD) + k.INSET_X <= b.width  # 측정표 '줄바꿈 끈 글' 기준
    assert k.colored_line(s, k.IN, 5 * k.IN, 8 * k.IN, SEG)[1].text_frame.text == "[R1]_MVT_20200102_FLT_WEAR"
    with pytest.raises(ValueError):
        k.colored_line(s, k.IN, 6 * k.IN, 8 * k.IN, SEG, sep=["_"])
    passes(tmp_path, COVER, 'k.colored_line(s, 0.6 * k.IN, 1.5 * k.IN, 8 * k.IN, SEG, sep=SEP)\n'
                            'k.colored_line(s, 0.6 * k.IN, 3 * k.IN, 3 * k.IN, SEG, sep=SEP)\n'
                            'k.colored_line(s, 0.6 * k.IN, 4.5 * k.IN, 12.133 * k.IN, SEG8, sep=SEP8)')


@DOCS
def test_anatomy(k, new, tmp_path):
    """구조 풀이: 맨 위 색칠 줄 + 칸 하나당 카드 하나(카드 수 = 칸 수), 카드 = 칩 · 칸 이름 · 뜻. cols = min(8, 칸 수),
    같은 줄 카드 높이는 그 줄 가장 긴 뜻에 맞춤. 선택 칸 칩은 흰 채움 + 구역 색 점선 + 구역 색 글"""
    from pptx.enum.dml import MSO_FILL
    s = new()
    bottom = k.anatomy(s, 0.6 * k.IN, 1.5 * k.IN, 12.133 * k.IN, SEG, MEAN, cols=3, sep=SEP)
    cards = [x for x in s.shapes if x.has_text_frame and not x.text_frame.text and x.line.fill.type == MSO_FILL.SOLID]
    assert len(cards) == len(SEG) and bottom == max(c.top + c.height for c in cards)
    row1, row2 = cards[:3], cards[3:]
    assert len({(c.top, c.height) for c in row1}) == 1 and len({(c.top, c.height) for c in row2}) == 1
    assert row2[0].top > row1[0].top + row1[0].height and row2[0].height > row1[0].height  # 둘째 줄에 긴 뜻
    t = texts(s)
    assert t[RAW].top < row1[0].top  # 맨 위 색칠 줄
    for i, (text, name, color, opt) in enumerate(SEG):
        chip = next(x for x in s.shapes if x.has_text_frame and x.text_frame.text == text and x.top >= row1[0].top)
        assert inside(chip, cards[i]) and inside(t[name], cards[i]) and inside(t[MEAN[i]], cards[i])
        assert chip.top < t[name].top < t[MEAN[i]].top and size(chip) == 15
        assert (fill(chip), ink(chip), dash(chip)) == (("FFFFFF", color, ["dash"]) if opt else (color, "FFFFFF", []))
    assert size(t["손상 유형"]) == 11 and size(t[MEAN[4]]) == 14 and "\n" not in t[MEAN[4]].text_frame.text
    def cards_of(slide):  # 글 없는 테두리 도형 중 위치 칸(0.13in)이 아닌 것
        return [x for x in slide.shapes if x.has_text_frame and not x.text_frame.text and x.line.fill.type == MSO_FILL.SOLID
                and x.height > k.IN // 2]

    def chip_ok(slide, seg):  # 칩은 11pt 이상 · 제 카드 안
        cs = cards_of(slide)
        for text, *_ in seg:
            chip = next(x for x in slide.shapes if x.has_text_frame and x.text_frame.text == text and x.top >= cs[0].top)
            assert size(chip) >= 11 and any(inside(chip, c) for c in cs), text

    s8 = new()  # 짧은 칩 · 짧은 뜻 8칸은 한 줄(cols = min(8, 칸 수))
    short = [(t.replace("20200102", "0102"), *rest) for t, *rest in SEG8]
    k.anatomy(s8, 0.6 * k.IN, 1.5 * k.IN, 12.133 * k.IN, short, ["번호", "장비", "날", "시각", "카메라", "상태", "손상", "판"],
              sep=SEP8, top=False)
    assert len(cards_of(s8)) == 8 and len({(c.top, c.width, c.height) for c in cards_of(s8)}) == 1
    assert RAW not in texts(s8)
    chip_ok(s8, short)
    s8 = new()  # 8칸 + 실제 길이의 뜻: 한글 1 ~ 2자 줄이 생기면 뜻 13 · 12pt, 그래도 남으면 줄을 늘림(여기서는 4칸씩 두 줄)
    k.anatomy(s8, 0.6 * k.IN, 1.5 * k.IN, 12.133 * k.IN, SEG8, MEAN8, sep=SEP8)
    c8 = cards_of(s8)
    assert len(c8) == 8 and len({c.top for c in c8}) == 2 and all(c.width == c8[0].width for c in c8)
    assert all(len({(c.top, c.height) for c in c8 if c.top == top}) == 1 for top in {c.top for c in c8})
    chip_ok(s8, SEG8)
    assert all(12 <= size(texts(s8)[m]) <= 14 for m in MEAN8)
    s6 = new()  # 반폭(6in): 칩이 11pt로도 안 들면 줄을 늘림(넘침 없음)
    k.anatomy(s6, 0.6 * k.IN, 1.5 * k.IN, 6 * k.IN, SEG, ["번호", "이름", "날", "상태", "손상"], sep=SEP)
    assert len(cards_of(s6)) == len(SEG) and len({c.top for c in cards_of(s6)}) > 1
    chip_ok(s6, SEG)
    s17 = new()  # 17칸 + 두 줄 뜻: 장 아래(6.6in)를 넘으면 뜻 글자 -> 맨 위 색칠 줄 빼기, 그래도 넘으면 ValueError
    two = [f"{i}번 칸은 장비 이름을 적는 자리" for i in range(17)]
    y = k.frame(s17, 2, 2, "열일곱 칸", kicker="구조", seg=S17, active={1})
    bottom = k.anatomy(s17, 0.6 * k.IN, y, 12.133 * k.IN, S17, two)
    assert len(cards_of(s17)) == 17 and bottom <= k.FLOOR and not any("F0" in t and "F1" in t for t in texts(s17))
    n = len(s17.shapes)
    with pytest.raises(ValueError, match="장 두 개"):
        k.anatomy(s17, 0.6 * k.IN, y, 12.133 * k.IN, S17, [x + "이고 세 줄이 되도록 아주 길게 쓴 뜻" for x in two])
    assert len(s17.shapes) == n  # 그리기 전에 셈
    with pytest.raises(ValueError):
        k.anatomy(s8, 0.6 * k.IN, 5 * k.IN, 12 * k.IN, SEG, MEAN[:4])
    passes(tmp_path, COVER,
           f'y = k.frame(s, 2, 5, "파일 이름은 다섯 칸", kicker="구조", seg=SEG, active={{0, 1, 2, 3, 4}})\n'
           f'k.anatomy(s, 0.6 * k.IN, y, 12.133 * k.IN, SEG, {MEAN!r}, sep=SEP)',
           f'y = k.frame(s, 3, 5, "여덟 칸 이름", kicker="구조", source="출처: 안내문")\n'
           f'k.anatomy(s, 0.6 * k.IN, y, 12.133 * k.IN, SEG8, {MEAN8!r}, sep=SEP8)',
           f'y = k.frame(s, 4, 5, "반폭 풀이", kicker="구조", source="출처: 안내문")\n'
           f'k.anatomy(s, 0.6 * k.IN, y, 6 * k.IN, SEG, {["번호", "이름", "날", "상태", "손상"]!r}, sep=SEP)',
           f'y = k.frame(s, 5, 5, "열일곱 칸", kicker="구조", seg=S17, active={{1}})\n'
           f'k.anatomy(s, 0.6 * k.IN, y, 12.133 * k.IN, S17, {two!r})')


@DOCS
def test_axis(k, new, tmp_path):
    """가로 축: 막대 + 양 끝 글 + 핀 번호 원(가운데 x = x + 비율 * w) · 원 위 글(겹치면 아래 줄) + 치수선(곧은 선 3개, 겹치는
    구간은 다음 줄) · 가운데 글. 아래 끝 y"""
    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
    s = new()
    x, w = int(0.9 * k.IN), int(11.5 * k.IN)
    pins = [(0.1, "센서 A"), (0.15, "센서 B"), (0.5, "모터"), (1.0, "센서 D")]
    spans = [(0, 0.5, "30 m"), (0.5, 1, "20 m"), (0.1, 0.9, "전시 구간")]
    bottom = k.axis(s, x, 2 * k.IN, w, ("앞쪽", "뒤쪽"), pins, spans)
    circles = [c for c in s.shapes if c.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and c.auto_shape_type == MSO_SHAPE.OVAL]
    assert [c.text_frame.text for c in circles] == ["1", "2", "3", "4"] and {fill(c) for c in circles} == {"1F8577"}
    assert all(abs(c.left + c.width / 2 - (x + r * w)) <= 1 for c, (r, _) in zip(circles, pins))
    assert {c.width for c in circles} == {int(0.34 * k.IN)}
    t = texts(s)
    a, b = t["센서 A"], t["센서 B"]
    assert a.top < circles[0].top and b.top > circles[1].top + circles[1].height  # 가까운 핀 글은 위 · 아래로 나뉨
    assert t["앞쪽"].left == x and t["뒤쪽"].left + t["뒤쪽"].width == x + w and t["앞쪽"].top > circles[0].top
    lines = [c for c in s.shapes if c._element.tag.endswith("}cxnSp")]
    assert len(lines) == 3 * len(spans)
    rows = sorted({c.top for c in lines if c.height == 0})
    assert len(rows) == 2 and t["전시 구간"].top > t["30 m"].top == t["20 m"].top  # 겹치는 구간은 다음 줄
    assert t["30 m"].text_frame.word_wrap is False and a.text_frame.word_wrap is False  # 한 줄 글은 줄바꿈 끔('m' 폭 어림 차)
    one = new()  # 조각 47(6바퀴 심사 3명): 핀이 하나(마감 하나)면 원 안 '1'이 뜻 없이 보여 번호를 넣지 않는다. numbered=False도 같음
    k.axis(one, x, 2 * k.IN, w, ("11. 19.(목) 10:00", "11. 23.(월) 09:00"), [(0, "종료 기한")])
    k.axis(one, x, 4 * k.IN, w, ("", ""), [(0.2, "시작"), (0.8, "끝")], numbered=False)
    assert [c.text_frame.text for c in one.shapes
            if c.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and c.auto_shape_type == MSO_SHAPE.OVAL] == ["", "", ""]
    assert bottom == max(c.top + c.height for c in s.shapes)
    plate = s.shapes[0]  # 축 둘레 연한 판(글이 면 위에 놓이게): 맨 뒤, 가로 x ± 0.3in, 다른 도형을 모두 덮음
    assert fill(plate) == "F1F4F7" and (plate.left, plate.width) == (x - int(0.3 * k.IN), w + int(0.6 * k.IN))
    assert all(inside(c, plate) for c in list(s.shapes)[1:]) and plate.top + plate.height == bottom
    s0 = new()
    k.axis(s0, x, 2 * k.IN, w, pins=pins[:1], panel=None)
    assert "F1F4F7" not in [fill(c) for c in s0.shapes if c.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]

    def apart(p, q):  # 두 글상자가 안 겹침
        return p.left + p.width <= q.left or q.left + q.width <= p.left or p.top + p.height <= q.top or q.top + q.height <= p.top

    s2 = new()  # 끝에 붙은 가까운 핀(원은 안 겹침): 위 · 아래 줄이 다 차면 위로 한 줄 더(양 끝 글과도 안 겹침)
    near = [(0.0, "센서 A"), (0.03, "센서 B")]
    k.axis(s2, x, 2 * k.IN, w, ("앞쪽 쪽 끝", "뒤쪽"), near)
    t2 = texts(s2)
    boxes = [t2[x] for x in ("센서 A", "센서 B", "앞쪽 쪽 끝")]
    assert all(apart(p, q) for i, p in enumerate(boxes) for q in boxes[i + 1:]) and t2["센서 B"].top < t2["센서 A"].top
    s4 = new()  # 13바퀴: 원끼리 지름보다 가까우면(같은 자리 포함) 옆으로 벌림, 축 끝 핀은 안으로 당김
    k.axis(s4, x, 2 * k.IN, w, ("IN", "OUT"), [(0.3, "센서 A"), (0.3, "센서 B"), (1.0, "1번"), (1.0, "2번")])
    rings = sorted((c for c in s4.shapes if c.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and c.auto_shape_type == MSO_SHAPE.OVAL),
                   key=lambda c: c.left)
    mids = [c.left + c.width // 2 for c in rings]
    assert len(rings) == 4 and all(b - a >= rings[0].width for a, b in zip(mids, mids[1:])) and mids[-1] <= x + w
    assert mids[0] == x + round(0.3 * w) and mids[2] < x + w
    with pytest.raises(ValueError, match="축에 다 안 듦"):
        k.axis(new(), x, 2 * k.IN, int(0.5 * k.IN), pins=[(0.5, "가"), (0.5, "나"), (0.5, "다")])
    s3 = new()  # 좁은 구간 · 길이 0 구간의 글은 글 폭만큼(쪼개지지 않음), 축 안으로
    k.axis(s3, x, 2 * k.IN, w, ("앞쪽", "뒤쪽"), [(0.5, "모터")], [(0.40, 0.42, "전시 구간 3 m"), (0.6, 0.6, "한 점"), (1, 1, "끝")])
    t3 = texts(s3)
    for label in ("전시 구간 3 m", "한 점", "끝"):
        assert t3[label].text_frame.word_wrap is False and t3[label].width >= k.fit_box(label, 12)[0] - 1
        assert t3[label].left + t3[label].width <= x + w
    three = [(0.2, "센서 A"), (0.5, "모터"), (0.8, "센서 B")]
    passes(tmp_path, COVER, 'y = k.frame(s, 2, 4, "센서는 축계 따라 네 곳", kicker="위치", source="출처: 배치도")\n'
                            f'k.axis(s, 0.9 * k.IN, y + 0.3 * k.IN, 11.5 * k.IN, ("앞쪽", "뒤쪽"), {pins!r}, {spans!r})',
           'y = k.frame(s, 3, 4, "센서는 축계 따라 세 곳", kicker="위치", source="출처: 배치도")\n'
           f'k.axis(s, 0.9 * k.IN, y + 0.3 * k.IN, 11.533 * k.IN, ("앞쪽", "뒤쪽"), {three!r}, [(0, 0.5, "30 m"), (0.5, 1, "20 m")])',
           'y = k.frame(s, 4, 4, "앞쪽 가까운 센서 두 곳", kicker="위치", source="출처: 배치도")\n'
           f'k.axis(s, 0.9 * k.IN, y + 0.3 * k.IN, 11.5 * k.IN, ("앞쪽 쪽 끝", "뒤쪽"), {near!r}, [(0, 0.03, "1 m")])')


@DOCS
def test_tree(k, new, tmp_path):
    """갈래 나무: 뿌리 채움 상자 -> 갈래 채움 상자(흰 글) + 작은 설명 -> 잎 테두리 칩 + 뜻. 꺾은선 1.25pt, 수 = 갈래 + 잎"""
    from pptx.util import Pt
    s = new()
    branches = [("표면", "겉에서 보임", [("SPOT", "변색"), ("CRK", "균열")]),
                ("내부", "초음파로만", [("VOID", "빈 곳"), ("DELM", "층 벌어짐"), ("CORR", "부식")])]
    bottom = k.tree(s, 0.6 * k.IN, 1.8 * k.IN, "손상", branches, color="3D5A80")
    lines = [c for c in s.shapes if c._element.tag.endswith("}cxnSp")]
    assert len(lines) == len(branches) + 5 and {c.line.width for c in lines} == {Pt(1.25)}
    assert {c._element.xpath(".//a:prstGeom/@prst")[0] for c in lines} == {"bentConnector3"}
    t = texts(s)
    root, surf, deep = t["손상"], t["표면"], t["내부"]
    assert root.left == int(0.6 * k.IN) and fill(root) == "1F2A37" and ink(root) == "FFFFFF"
    assert (fill(surf), ink(surf)) == ("3D5A80", "FFFFFF") and surf.left > root.left + root.width
    assert surf.top + surf.height // 2 < root.top + root.height // 2 < deep.top + deep.height // 2
    leaves = [t[x] for x in ("SPOT", "CRK", "VOID", "DELM", "CORR")]
    assert {(c.left, c.width) for c in leaves} == {(leaves[0].left, leaves[0].width)} and leaves[0].left > surf.left + surf.width
    assert all((fill(c), ink(c), str(c.line.color.rgb)) == ("FFFFFF", "3D5A80", "3D5A80") for c in leaves)
    assert t["변색"].left > leaves[0].left + leaves[0].width and ink(t["변색"]) == "5B6573"
    assert t["겉에서 보임"].top >= surf.top + surf.height and bottom == max(c.top + c.height for c in s.shapes)
    s3 = new()  # 11바퀴: h를 주면 y ~ y + h 가운데에(위 · 아래 빈 띠가 같음)
    top, room = int(1.8 * k.IN), int(4 * k.IN)
    end = k.tree(s3, 0.6 * k.IN, top, "손상", branches, h=room)
    first = min(c.top for c in s3.shapes)
    assert len(s3.shapes) == len(s.shapes) and abs((first - top) - (top + room - end)) <= 1 and end - first == bottom - int(1.8 * k.IN)
    s2 = new()  # 잎이 많아 장 아래(6.6in)를 넘거나 갈래가 없으면 알림(장에 반쯤 그린 것 없음)
    many = [(b, d, [(f"{b}{i}", "뜻") for i in range(6)]) for b, d in (("표면", "겉"), ("내부", "속"))]
    with pytest.raises(ValueError, match="갈래를 장 두 개로"):
        k.tree(s2, 0.6 * k.IN, 1.5 * k.IN, "손상", many)
    with pytest.raises(ValueError, match="갈래가 없음"):
        k.tree(s2, 0.6 * k.IN, 1.5 * k.IN, "손상", [])
    assert len(s2.shapes) == 0
    passes(tmp_path, COVER, 'y = k.frame(s, 2, 2, "손상 유형 갈래", kicker="분류", source="출처: 판정 기준")\n'
                            f'k.tree(s, 0.6 * k.IN, y + 0.2 * k.IN, "손상", {branches!r})')


def test_anatomy_uneven(k, new, tmp_path):
    """조각 47: 한 줄 안 뜻 길이 차가 크면(뜻 높이 차 0.6in 넘음) 그 줄 카드는 제 글 높이로(같은 높이면 짧은 뜻 카드
    아래가 비어 측정 '빈 카드'가 막음). 줄 사이 위치는 그 줄 가장 긴 카드 기준 그대로"""
    from pptx.enum.dml import MSO_FILL
    long = MEAN[:4] + ["이상일 때만 붙는 손상 종류. 정상 파일은 이 칸이 없고, 손상이 여러 개면 가장 큰 손상 하나만 적으며, "
                       "종류 이름은 원문 표의 약어를 그대로 쓴다"]
    s = new()
    k.frame(s, 3, 9, "파일명 칸 풀이")
    bottom = k.anatomy(s, 0.9 * k.IN, 1.9 * k.IN, 11.53 * k.IN, SEG, long, sep=SEP)
    cards = [x for x in s.shapes if x.has_text_frame and not x.text_frame.text and x.line.fill.type == MSO_FILL.SOLID
             and x.height > k.IN // 2]
    assert len(cards) == 5 and len({c.top for c in cards}) == 1 and cards[4].height - cards[0].height > 0.6 * k.IN
    assert bottom == max(c.top + c.height for c in cards)
    passes(tmp_path / "uneven", 'k.frame(s, 3, 9, "파일명 칸 풀이")\n'
           f'k.anatomy(s, 0.9 * k.IN, 1.9 * k.IN, 11.53 * k.IN, SEG, {long!r}, sep=SEP)', pages=1)


def test_glue(k):
    """조각 47(8바퀴 심사): 가운뎃점 · 숫자 단위 · 끝 낱말(한글 1 ~ 2자)을 붙임표 없는 빈칸으로 묶음. 두 번 해도 같음. 가운뎃점 폭은
    맑은 고딕 실측(0.24 ~ 0.28em)에 맞춰 넓은 글자로 세지 않음"""
    got = k.glue("작업 중단 · 설정 유지 2 rps\n선택 후 Backup 클릭.")
    assert got == "작업\u00a0중단\u00a0· 설정 유지 2\u00a0rps\n선택 후 Backup\u00a0클릭." and k.glue(got) == got
    # 12바퀴(심사 3명 '환경 / 저장'): 가운뎃점 열거는 짧은 갈래(낱말 3개 · 12자 안)를 한 덩이로, 가운뎃점 뒤에서만 줄을 바꿈.
    # 폭을 넘는 갈래는 풂
    assert k.glue("11월 19일(목) 마감 전 할 일: 백업 · 설정 저장 · 프로젝트 종료") == \
        "11월 19일(목) 마감 전 할 일: 백업\u00a0· 설정\u00a0저장\u00a0· 프로젝트\u00a0종료"
    item = k.text_w("개인 템플릿 등록하기", 16)
    assert k.glue("설정 유지 시 Backup · 개인 템플릿 등록하기", 2 * item, 16) == "설정 유지 시 Backup\u00a0· 개인\u00a0템플릿\u00a0등록하기"
    assert k.glue("설정 유지 시 Backup · 개인 템플릿 등록하기", int(item * 0.9), 16) == "설정 유지 시 Backup\u00a0· 개인 템플릿 등록하기"
    assert k.glue("유도 · 동기식", int(k.text_w("유도", 16) * 0.9), 16) == "유도 · 동기식"
    assert k.glue("2023년 도입 장비 세 대") == "2023년 도입 장비 세\u00a0대" and k.glue("두 센서 모두 ON") == "두 센서 모두\u00a0ON"
    assert k.em("\u00b7") < 0.5
    assert k.glue("각각 3시간 이상 걸릴 수 있는 시간") == "각각 3시간 이상 걸릴\u00a0수\u00a0있는\u00a0시간"  # 11바퀴: '걸릴 수 / 있는'
    assert k.glue("확인할 수 없음, 3 수 있음") == "확인할\u00a0수\u00a0없음, 3 수\u00a0있음"
    assert k.glue("마감 2026. 11. 19.(목) 10:00까지") == "마감 2026. 11. 19.(목)\u00a010:00까지"  # 14바퀴 '(목) / 10:00'
    assert k.glue("19일 9:30 점검 시작함") == "19일\u00a09:30 점검 시작함"
    # 놓일 폭의 93%를 넘는 묶음은 풂(PowerPoint는 넘치는 묶음을 글자 중간에서 끊음 '클 / 릭'), 폭 안이면 묶음
    narrow = k.text_w("Backup 클", 16)
    assert k.glue("대상 Backup 클릭", narrow, 16) == "대상 Backup 클릭" and k.glue("대상 Backup 클릭", 3 * narrow, 16) == "대상 Backup\u00a0클릭"
    assert k.wrap("선택 후 Backup 클릭", k.text_w("선택 후 Backup ", 16) + 1, 16) == 2  # 묶인 끝 두 낱말이 함께 다음 줄


def test_bullets(k, new, tmp_path):
    """조각 47(10바퀴 심사 3명: 글머리마다 글상자를 따로 놓아 간격이 들쭉날쭉 · 둘째 줄이 글머리 아래로): 글머리는 한 글상자에 문단마다
    글머리(buChar) + 걸린 들여쓰기(marL = -indent) + 문단 뒤 간격 같게, numbered는 줄마다 번호 원 + 글. 조각 목록(굵게 · 색)도 됨"""
    from pptx.oxml.ns import qn
    items = ["실행 중인 작업(Run) 중단", [("설정 유지 시 ", False, "1F2A37"), ("Backup → 개인 템플릿 등록", True, "E8590C")],
             "개발 · 서비스 프로젝트 모두 삭제하고 실행 중인 프로젝트가 없는지 확인"]
    s = new()
    end = k.bullets(s, k.IN, 2 * k.IN, 3 * k.IN, items, 16)
    box = s.shapes[-1]
    ps = box.text_frame.paragraphs
    assert len(s.shapes) == 1 and len(ps) == 3 and end == box.top + box.height
    for p in ps:
        ppr = p._p.pPr
        assert ppr.find(qn("a:buChar")).get("char") == "\u2022" and int(ppr.get("marL")) == -int(ppr.get("indent")) > 0
    assert ps[0].space_after.pt == ps[1].space_after.pt == 8 and ps[1].runs[1].font.bold and str(ps[1].runs[1].font.color.rgb) == "E8590C"
    s = new()
    end = k.bullets(s, k.IN, 2 * k.IN, 4 * k.IN, items, 16, numbered=True)
    t = texts(s)
    nums = [t[str(i)] for i in (1, 2, 3)]
    rows = [x for x in s.shapes if x.has_text_frame and x.text_frame.text not in ("1", "2", "3")]
    assert len(rows) == 3 and all(n.left + n.width < r.left and r.top <= n.top < r.top + r.height for n, r in zip(nums, rows))
    assert rows[1].top - (rows[0].top + rows[0].height) == rows[2].top - (rows[1].top + rows[1].height) and end == rows[2].top + rows[2].height
    # 13바퀴(심사 3명: 번호 옆 긴 문장이 꼬리만 남기고 꺾임): (제목, 설명)은 굵은 제목 + 회색 설명(pt - 2) 두 단, 글 하나는 제목만
    two = [("공유 드라이브에 저장", "실행 중인 모델의 중간저장본 · 필요 파일"), "복사 결과 확인"]
    s = new()
    end = k.bullets(s, k.IN, 2 * k.IN, 4 * k.IN, two, 16, numbered=True, sub="5B6573")
    rows = [x for x in s.shapes if x.has_text_frame and x.text_frame.text not in ("1", "2")]
    p0, p1 = rows[0].text_frame.paragraphs
    assert len(rows) == 2 and p0.runs[0].font.bold and p0.runs[0].font.size.pt == 16 and not p1.runs[0].font.bold
    assert p1.runs[0].font.size.pt == 14 and str(p1.runs[0].font.color.rgb) == "5B6573" and len(rows[1].text_frame.paragraphs) == 1
    assert rows[0].height > rows[1].height and end == rows[1].top + rows[1].height
    passes(tmp_path / "bul", f'k.bullets(s, k.IN, 2 * k.IN, 3 * k.IN, {items!r}, 16)',
           f'k.bullets(s, k.IN, 2 * k.IN, 4 * k.IN, {items!r}, 16, numbered=True)',
           f'k.bullets(s, k.IN, 2 * k.IN, 4 * k.IN, {two!r}, 16, numbered=True)')


def test_anatomy_even_rows(k, new, tmp_path):
    """조각 47(8바퀴 심사 2명: 16칸을 6열로 놓아 마지막 줄 2칸이 빔): 칸 수를 나누어떨어지게 하는 열 수(16칸 -> 8열)를 먼저 대 보고,
    뜻 글자를 12pt까지 줄여 외톨이 줄 없이 들면 그것으로. 안 들면 받은 cols대로. WORD는 붙임표 없는 빈칸(U+00A0)으로 묶인 것을 한
    낱말로"""
    from pptx.enum.dml import MSO_FILL
    mean = ["1회차 반복", "공통 고정", "실험 날짜", "실험 시간", "비정상", "고정자 마모", "손상 1단계", "모두 ON", "150W 감속기",
            "합금", "모터", "유도 모터", "유도 정지", "정속 2 rps", "온도 25", "7.4 -> 7.3 rps"]
    s = new()
    k.anatomy(s, 0.6 * k.IN, 1.9 * k.IN, 12.13 * k.IN, MVT16, mean, cols=6, sep=MVT16_SEP, top=False)
    cards = [x for x in s.shapes if x.has_text_frame and not x.text_frame.text and x.line.fill.type == MSO_FILL.SOLID
             and x.height > k.IN // 2]
    tops = sorted({c.top for c in cards})
    assert len(cards) == 16 and [sum(c.top == t for c in cards) for t in tops] == [8, 8]
    assert k.WORD.findall("중단\u00a0· 설정 유지") == ["중단\u00a0· ", "설정 ", "유지"]
    passes(tmp_path / "even", 'k.frame(s, 7, 8, "비정상 예시 한 줄 풀이")\n'
           f'k.anatomy(s, 0.6 * k.IN, 1.9 * k.IN, 12.13 * k.IN, MVT16, {mean!r}, cols=6, sep=MVT16_SEP, top=False)', pages=1)


def test_anatomy_long_word(k, new, tmp_path):
    """조각 47(6바퀴 심사 3명 모두): 뜻의 한 낱말이 카드 글 폭보다 넓으면 PowerPoint가 글자 중간에서 끊는다('회전자/고정|자').
    구조 풀이는 뜻 글자를 줄여 낱말이 한 줄에 들게 한다(측정표 '긴 낱말'이 없음)"""
    seg = [(t.replace("20200102", "0102"), *rest) for t, *rest in SEG8]  # 8칸 한 줄에 드는 칩
    mean = ["번호", "장비", "날", "시각", "카메라", "상태", "회전자/고정자", "판"]
    passes(tmp_path, COVER, f'y = k.frame(s, 2, 2, "여덟 칸", kicker="구조", source="출처: 안내문")\n'
                            f'k.anatomy(s, 0.6 * k.IN, y, 12.133 * k.IN, {seg!r}, {mean!r}, cols=8, sep=SEP8)')


NRM16 = [("[R2]", "반복", "66788A", False), ("MVT", "고정", "66788A", False), ("20200101", "날짜", "66788A", False),
         ("1015", "시간", "66788A", False), ("NRM", "상태", "C85A24", False), None, None,
         ("PT-BB", "위치", "1F8577", False), ("150W", "정격", "3D5A80", False), ("AL", "재질", "3D5A80", False),
         ("MTR", "모터/축계", "3D5A80", False), ("SYNC", "종류", "3D5A80", False), ("011", "모터 상태", "A2741A", False),
         ("NL4", "전류+속도", "A2741A", False), ("T24", "온도", "A2741A", False), None]


@DOCS
def test_glossary(k, new, tmp_path):
    """조각 47(13 · 14바퀴 심사 3명: 값 -> 약어 대응을 표로 두면 밋밋): 약어 칩(같은 폭, 구역 색 채움) + 오른쪽 뜻, cols 열로 위에서
    아래로. 선택 칸은 점선. 뜻이 한 줄에 안 들면 ValueError(반쯤 그린 것 없음). 아래 끝 y"""
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    items = [("SEAT", "커플링 체결력"), ("BRNG", "베어링 손상"), ("SKEWED", "결합 불량"), ("PIT", "잔흠집"), ("WEAR", "회전자/고정자 마모"),
             ("GAP", "축받이 유격", True)]
    s = new()
    end = k.glossary(s, k.IN, 2 * k.IN, 10 * k.IN, items, "C85A24", 18, cols=2)
    t = texts(s)
    chips = [t[a] for a, *_ in items]
    assert len({c.width for c in chips}) == 1 and [c.top for c in chips[:3]] == [c.top for c in chips[3:]]
    assert chips[0].left < chips[3].left and all(t[m].left > c.left + c.width and t[m].top == c.top for (a, m, *_), c in zip(items, chips))
    assert str(chips[0].fill.fore_color.rgb) == "C85A24" and chips[5].line.dash_style == MSO_LINE_DASH_STYLE.DASH
    assert end == chips[2].top + chips[2].height
    n0 = len(s.shapes)
    with pytest.raises(ValueError, match="한 줄에 안 듦"):
        k.glossary(s, k.IN, 2 * k.IN, 3 * k.IN, items + [("LONG", "아주 긴 뜻 글이라 좁은 칸에 한 줄로 들지 않음")], cols=2)
    assert len(s.shapes) == n0
    passes(tmp_path / "glo", f'k.frame(s, 2, 9, "손상 유형은 축계 넷 · 모터 둘")\n'
                             f'k.glossary(s, 0.9 * k.IN, 2 * k.IN, 10 * k.IN, {items!r}, "C85A24", 18, cols=2)', pages=1)


def test_compare(k, new, tmp_path):
    """조각 47(7바퀴 심사 2명: 정상 예시가 비정상과 따로 놀아 무엇이 빠지는지 안 보임 -> 칩 두 줄을 같은 열에 맞춤): 갈래 예시 비교.
    줄마다 이름 아래 칩 줄, 같은 칸은 모든 줄에서 같은 x · 폭, 그 갈래에 없는 칸(None)은 회색 점선 '없음', 맨 아래 줄 밑에 칸 이름.
    본문 폭(11.53in)에 16칸이 12pt 이상으로 들고, 폭이 모자라면 ValueError(반쯤 그린 것 없음). 아래 끝 y"""
    names = [c[1] for c in MVT16]
    s = new()
    end = k.compare(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, [("비정상 예시", MVT16), ("정상 예시", NRM16)], names)
    pills = [x for x in s.shapes if x.has_text_frame and x.text_frame.text and x.text_frame.word_wrap is False
             and x.height < 0.6 * k.IN and x.text_frame.text not in names + ["비정상 예시", "정상 예시"]]
    tops = sorted({x.top for x in pills})
    rows = [sorted((x for x in pills if x.top == t), key=lambda x: x.left) for t in tops]
    assert len(rows) == 2 and [len(r) for r in rows] == [16, 16] and size(rows[0][0]) >= 12
    assert all(a.left == b.left and a.width == b.width for a, b in zip(*rows))
    assert [x.text_frame.text for x in rows[1]] == [c[0] if c else "없음" for c in NRM16]
    gone = [x for x in rows[1] if x.text_frame.text == "없음"]
    assert len(gone) == 3 and all(fill(x) == "FFFFFF" and dash(x) == ["dash"] for x in gone)
    assert fill(rows[0][4]) == "C85A24" and ink(rows[0][4]) == "FFFFFF"
    labels = [x for x in s.shapes if x.has_text_frame and x.text_frame.text in names]
    assert len(labels) == 16 and all(x.top >= rows[1][0].top + rows[1][0].height for x in labels)
    assert all(x.left + x.width <= 12.43 * k.IN for x in s.shapes) and end >= max(x.top + x.height for x in labels)
    assert texts(s)["비정상 예시"].top < rows[0][0].top < texts(s)["정상 예시"].top < rows[1][0].top
    n0 = len(s.shapes)
    with pytest.raises(ValueError, match="갈래 비교"):
        k.compare(s, 0.9 * k.IN, 5 * k.IN, 5 * k.IN, [("비정상 예시", MVT16), ("정상 예시", NRM16)], names)
    assert len(s.shapes) == n0
    with pytest.raises(ValueError, match="칸"):
        k.compare(s, 0.9 * k.IN, 5 * k.IN, 11 * k.IN, [("비정상 예시", MVT16[:3])], names)
    with pytest.raises(ValueError, match="6.6in"):  # anatomy · tree처럼 본문 아래 끝을 넘으면 그리기 전에 알림
        k.compare(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, [(f"예시 {i}", MVT16) for i in range(7)], names)
    with pytest.raises(ValueError, match="칸을 묶지 않음"):  # 14바퀴 심사 2명: 묶은 칩이면 칸끼리 짝이 안 보임
        k.compare(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, [("예시", [("150W_AL", "설비", "3D5A80", False)])], ["설비"])
    assert len(s.shapes) == n0
    passes(tmp_path / "cmp", f'NRM16 = {NRM16!r}\nk.frame(s, 2, 2, "정상은 손상 2칸 · 속도 변화 칸 없이 13칸")\n'
                             f'k.compare(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, [("비정상 예시", MVT16), ("정상 예시", NRM16)], '
                             f'{names!r})', pages=1)


@DOCS
def test_columns(k, new, tmp_path):
    """조각 47(7바퀴 심사 2명: 구조 장을 글 없는 색 칸 격자로 그리면 3초 안에 안 읽힘 -> 구역 묶음 기둥): 구역마다 기둥 하나(구역 색
    연한 바탕 + 구역 이름), 안에 그 구역 칸을 차례대로(번호 원 + 칸 이름 막대, 번호는 seg 차례 1부터, 선택 칸은 흰 채움 점선).
    기둥 높이는 모두 같게(9바퀴 심사 3명: 제각각이면 빈 구멍), groups 셋째 값은 칸 아래 설명 글. 구역에 없는 색 · 넓이 · 높이
    넘침은 ValueError. 아래 끝 y"""
    groups = [("실험 정보", "66788A"), ("상태 · 손상", "C85A24"), ("센서 위치", "1F8577"), ("설비", "3D5A80"),
              ("운전 조건", "A2741A")]
    s = new()
    end = k.columns(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, MVT16, groups)
    t = texts(s)
    heads = [t[g] for g, _ in groups]
    assert len({h.top for h in heads}) == 1 and [ink(h) for h in heads] == [c for _, c in groups]
    assert heads == sorted(heads, key=lambda h: h.left)
    bars = [t[c[1]] for c in MVT16]
    assert fill(bars[0]) == "66788A" and ink(bars[0]) == "FFFFFF"
    assert fill(bars[5]) == "FFFFFF" and dash(bars[5]) == ["dash"] and ink(bars[5]) == "C85A24"
    nums = [x for x in s.shapes if x.has_text_frame and x.text_frame.text.isdigit()]
    assert sorted(int(x.text_frame.text) for x in nums) == list(range(1, 17))
    plates = sorted((x for x in s.shapes if not (x.has_text_frame and x.text_frame.text) and x.height > 0.5 * k.IN),
                    key=lambda x: x.left)
    assert len(plates) == 5 and len({x.height for x in plates}) == 1 and all(x.name.startswith("기둥 ") for x in plates)
    assert all(inside(b, plates[[c for _, c in groups].index(c[2])]) for b, c in zip(bars, MVT16))
    assert end == max(x.top + x.height for x in plates) and all(x.left + x.width <= 12.43 * k.IN for x in s.shapes)
    n0 = len(s.shapes)
    with pytest.raises(ValueError, match="구역"):
        k.columns(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, MVT16, groups[:4])
    with pytest.raises(ValueError, match="6.6in"):
        k.columns(s, 0.9 * k.IN, 5.5 * k.IN, 11.53 * k.IN, MVT16, groups)
    with pytest.raises(ValueError, match="폭"):
        k.columns(s, 0.9 * k.IN, 2 * k.IN, 4 * k.IN, MVT16, groups)
    assert len(s.shapes) == n0
    noted = [g + (("PT- 뒤에 1번 · 2번 위치를 이어 씀", "PT-AC") if g[0] == "센서 위치" else ()) for g in groups]
    s = new()
    k.columns(s, 0.9 * k.IN, 2 * k.IN, 11.53 * k.IN, MVT16, noted)
    t = texts(s)
    note, plate, ex = t[noted[2][2]], next(x for x in s.shapes if x.name == "기둥 센서 위치"), t["PT-AC"]
    assert inside(note, plate) and inside(ex, plate) and t[MVT16[7][1]].top < ex.top < note.top and size(note) == 14  # 14바퀴
    assert str(ex.fill.fore_color.rgb) == "1F8577"
    passes(tmp_path / "col", f'k.frame(s, 2, 9, "파일명은 16칸을 다섯 묶음 차례로 이어 씀")\n'
                             f'k.columns(s, 0.9 * k.IN, 1.9 * k.IN, 11.53 * k.IN, MVT16, {noted!r})', pages=1)
