"""근거 자리 찾기(조각 106): 목차 근거 줄의 괄호 글(쪽 · 절 제목 · 문구) -> 올린 PDF에서 그 부분이 있는 쪽과 세로 자리

글과 자리는 pdftotext -bbox-layout 출력에서(정규식만, 개체 확장 없음). 자리는 모두 쪽 크기에 대한 비율(0 ~ 1).
글과 같은 줄이 없으면 낱말이 가장 많이 모인 곳, 그것도 없으면 그 항목은 뺀다(모두 없으면 화면이 원본을 연다)
"""
import html
import re
import unicodedata
from typing import NamedTuple

PAGES_MAX = 6  # `2 ~ 40쪽`이라 적혀도 보일 쪽 수
WINDOW = 6  # 낱말이 모인 곳을 찾는 줄 수
AROUND = 0.1, 0.26  # 절 번호가 없는 글: 그 줄 위 · 아래로 보일 높이(표의 가운데 칸 이름이면 내용이 위아래에 있음)
LEAD, LEAST = 0.02, 0.12  # 절 제목 위 여유 · 가장 낮은 높이
HEAD, FOOT = 0.07, 0.93  # 쪽 머리말 · 꼬리말 자리
PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
LINE = re.compile(r'<line xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</line>', re.S)
WORD = re.compile(r"<word [^>]*>(.*?)</word>", re.S)
REF = re.compile(r"(\d+)\s*(?:쪽\s*)?(?:[~∼〜-]\s*(\d+)\s*)?(?:쪽|페이지)")
NUMBERED = re.compile(r"\s*(\d{1,2})\s*[.)]\s*\D")


class Line(NamedTuple):
    page: int  # 0부터
    box: tuple  # x0, y0, x1, y1
    key: str  # 글자 · 숫자만
    text: str


def key(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).lower() if c.isalnum())


def read(xml: str) -> tuple[list, list]:
    """bbox-layout 글 -> ([(폭, 높이)], [Line])"""
    sizes, lines = [], []
    for n, (w, h, body) in enumerate(PAGE.findall(xml)):
        w, h = float(w) or 1.0, float(h) or 1.0
        sizes.append((w, h))
        for *box, words in LINE.findall(body):
            text = html.unescape(" ".join(WORD.findall(words)))
            x0, y0, x1, y1 = map(float, box)
            lines.append(Line(n, (x0 / w, y0 / h, x1 / w, y1 / h), key(text), text))
    return sizes, lines


def same(lines: list, q: str, wrap: bool) -> int | None:
    """그 글이 있는 줄: 줄 전체가 같은 것 > 그 글로 시작 > 글씨가 큰 것 > 앞의 것(차례 쪽보다 본문 제목). wrap이면 다음 줄로 꺾인 것도"""
    best = None
    for i, a in enumerate(lines):
        at = a.key.find(q)
        if at < 0 and wrap and i + 1 < len(lines) and lines[i + 1].page == a.page:
            at = (a.key + lines[i + 1].key).find(q)
            at = at if at < len(a.key) else -1
        if at >= 0:
            score = (a.key == q, at == 0, round(a.box[3] - a.box[1], 3))
            if best is None or score > best[0]:
                best = score, i
    return best and best[1]


def near(lines: list, piece: str) -> int | None:
    """낱말(2자부터, 토씨가 달라도 되게 끝 글자는 뺌)의 절반 넘게가 모인 자리의 첫 줄"""
    words = {key(x)[:max(2, len(x) - 1)] for x in re.findall(r"[0-9A-Za-z가-힣]{2,}", piece)}
    best = len(words) / 2, None
    for i, a in enumerate(lines):
        if any(w in a.key for w in words):
            near_by = "\n".join(x.key for x in lines[i:i + WINDOW] if x.page == a.page)
            n = sum(w in near_by for w in words)
            best = (n, i) if n > best[0] else best
    return best[1]


def ink_end(pgm: bytes) -> float:
    """쪽 그림(pdftoppm -gray, P5)에서 꼬리말 위 마지막으로 무엇이 그려진 자리(글 · 그림 · 표). 읽지 못하면 1"""
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\s", pgm)
    w, h = (int(m[1]), int(m[2])) if m else (0, 0)
    if not w or not h or len(pgm) < m.end() + w * h:
        return 1.0
    rows = (y for y in range(int(h * FOOT), -1, -1) if min(pgm[m.end() + y * w:m.end() + (y + 1) * w]) < 240)
    return (next(rows, h - 1) + 1) / h


def find(xml: str, note: str) -> list:
    """[{"label", "page"(1부터), "top", "bottom", "w", "h", "hit": [x0, y0, x1, y1] | None}] 적힌 차례대로"""
    sizes, lines = read(xml)
    parts, found, i = [x.strip() for x in re.split(r"\s+·\s+|[,;]\s+", note) if key(x)][:12], [], 0
    while i < len(parts):  # (이름, 줄 번호 또는 None, 쪽들)
        for j in range(len(parts), i, -1):  # 제목 안에 ` · `가 든 것: 이어 붙인 글이 한 줄에 있으면 하나로
            at = same(lines, key("".join(parts[i:j])), j == i + 1)
            if at is not None:
                break
        label, ref = " · ".join(parts[i:j]), REF.search(parts[i])
        pages = []
        if at is None and ref:
            a, b = int(ref[1]), int(ref[2] or ref[1])
            pages = [n for n in range(a, min(b, a + PAGES_MAX - 1) + 1) if 1 <= n <= len(sizes)]
            rest = REF.sub(" ", parts[i])
            on = [x for x in lines if x.page + 1 in pages]
            hit = near(on, rest) if key(rest) else None
            at = lines.index(on[hit]) if hit is not None else None
        elif at is None:
            at = near(lines, label)
        found.append((label, at, pages))
        i = j
    starts, out = [at for _, at, _ in found if at is not None], []

    def shot(label: str, page: int, top: float, bottom: float, hit=None) -> None:
        w, h = sizes[page]
        for x in lines:  # 줄 가운데를 자르지 않게
            if x.page == page and hit and x.box[1] < top < x.box[3] <= hit[1]:
                top = x.box[3]
            if x.page == page and x.box[1] < bottom < x.box[3]:
                bottom = x.box[3]
        out.append({"label": label, "page": page + 1, "top": round(top, 4), "bottom": round(bottom, 4), "w": w, "h": h,
                    "hit": [round(x, 4) for x in hit] if hit else None})

    for label, at, pages in found:
        if at is None:
            for n in pages:
                shot(label, n - 1, 0, 1)
            continue
        a, no = lines[at], NUMBERED.match(label)
        after = lambda x: x.page > a.page or x.page == a.page and x.box[1] > a.box[1]  # noqa: E731
        ends = [lines[k] for k in starts if after(lines[k])]
        if no:  # `4. 제목` -> `5. …`로 시작하는 비슷한 크기의 줄 앞까지
            tall = 0.9 * (a.box[3] - a.box[1])
            ends += [x for x in lines if after(x) and (m := NUMBERED.match(x.text)) and int(m[1]) == int(no[1]) + 1 and x.box[3] - x.box[1] >= tall]
        end = min(ends, key=lambda x: (x.page, x.box[1]), default=None)
        top = max(0.0, a.box[1] - (LEAD if no else AROUND[0]))
        if not no or end is None:
            stop = end.box[1] - LEAD / 4 if end and end.page == a.page else 1.0
            shot(label, a.page, top, min(1.0, max(min(stop, 1.0 if no else a.box[1] + AROUND[1]), top + LEAST)), a.box)
            continue
        for n in range(a.page, min(end.page, a.page + PAGES_MAX - 1) + 1):
            stop = end.box[1] - LEAD / 4 if n == end.page else 1.0
            if n == a.page:
                shot(label, n, top, max(stop, top + LEAST), a.box)
            elif any(x.page == n and HEAD < x.box[1] < stop for x in lines):  # 다음 절이 쪽 맨 위면 그 쪽은 없음
                shot(label, n, 0.0, stop)
    return out
