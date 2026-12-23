"""만든 pptx의 장 글을 찾고 바꾸기(조각 85, 디자인 칸에서 바로 고치기)

자리표 k = 장 안 도형 차례 '4', 표 칸은 '4/행,열'. 상자 하나 = 글틀 하나, 문단은 줄로 센다
실행: python deck_text.py <pptx> [비워도 줄 상자 '장:k' ...] -> 표준 출력에 {"slides": [[상자, ...], ...]}
상자: {"k", "x", "y", "w", "h"(글이 놓인 자리, 장 폭 · 높이에 대한 비율), "n" 줄바꿈 끔, "ps": [{"t" 글, "f" 글자 크기(장 폭에 대한 비율), "b" 굵게, "c" 색 또는 null,
       "a" 정렬 l · c · r, "g" 앞 줄과의 간격 · "i" 들여쓰기(장 폭에 대한 비율), "u" 글머리 글자, "r" 꼴이 갈리면 조각 [[글, 굵게, 색], ...]}]}
"""
import copy
import difflib
import json
import os
import re
import sys
import unicodedata

PLAIN = {"pPr", "r", "endParaRPr"}  # 이것만 든 문단이 고칠 수 있는 글(줄 바꿈 표시 · 쪽 번호 같은 자동 글은 뺌)
PAGE = re.compile(r"(\d{1,3})(\s*/\s*\d{1,3})?")
LEAD = re.compile("^([\u2022\u00b7\u25aa\u25e6\u203b\u25cb\u25a0-])[ \u00a0]+")  # 만들기가 글머리로 바꾸는 앞 표시(deck.py BULLET)


def flat(text: str) -> str:
    """견줄 글: 만들기가 바꾸는 것(묶은 빈칸 · 화살표 · 손으로 쓴 글머리)을 같은 꼴로"""
    return "\n".join(LEAD.sub("", x).strip() for x in looks(text).split("\n"))


def looks(text: str) -> str:
    """글머리 표시까지 견줄 글"""
    text = unicodedata.normalize("NFC", text).replace("\u00a0", " ").replace("->", "\u2192")
    return "\n".join(x.strip() for x in text.split("\n"))


def text_of(tf) -> str:
    return "\n".join(p.text for p in tf.paragraphs)


def frames(slide):
    """고칠 수 있는 글틀 [(k, 도형, 글틀, 표 칸 자리 또는 None)]. ponytail: 묶음 안은 뺀다(kit은 묶음을 만들지 않음)"""
    def plain(tf):
        return all(c.tag.split("}")[-1] in PLAIN for p in tf.paragraphs for c in p._p)
    for i, x in enumerate(slide.shapes):
        if getattr(x, "has_table", False) and x.has_table:
            for r, row in enumerate(x.table.rows):
                for c, cell in enumerate(row.cells):
                    if not cell.is_spanned and plain(cell.text_frame):
                        yield f"{i}/{r},{c}", x, cell.text_frame, (r, c)
        elif getattr(x, "has_text_frame", False) and x.has_text_frame and not x.rotation and plain(x.text_frame):
            yield str(i), x, x.text_frame, None


def plain(text: str) -> str:
    return text.replace("\u00a0", " ")


def splice(runs: list, lo: int, hi: int, new: str) -> None:
    """조각들의 글 [lo, hi)를 new로: 걸친 첫 조각에 넣고 나머지는 지운 글만 뺀다. 사이에 넣는 것이면 앞 조각 끝에"""
    pos = 0
    for r in runs:
        t, a = r.text, pos
        pos += len(t)
        i, j = max(a, lo), min(pos, hi)
        if i < j or (lo == hi and a <= lo <= pos and new):
            r.text = t[:i - a] + new + t[j - a:]
            new = ""


def retext(p, new: str) -> None:
    """문단 글 바꾸기: 낱말로 견줘 바뀐 토막만 그 자리의 글 조각에 넣는다(굵게 · 색이 다른 조각을 지킴)"""
    runs = list(p.runs)
    if not runs:
        p.add_run().text = new
        return
    a, b = (re.findall(r"\w+|\W", plain(t)) for t in ("".join(r.text for r in runs), new))
    at = lambda words, i: len("".join(words[:i]))  # noqa: E731
    for op, i1, i2, j1, j2 in reversed(difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()):
        if op == "equal":
            continue
        old, put_, lo = "".join(a[i1:i2]), "".join(b[j1:j2]), at(a, i1)
        top = min(len(old), len(put_))
        pre = next((i for i in range(top) if old[i] != put_[i]), top)
        suf = next((i for i in range(top - pre) if old[-1 - i] != put_[-1 - i]), top - pre)
        splice(runs, lo + pre, lo + len(old) - suf, put_[pre:len(put_) - suf])


def even(paras: list) -> None:
    """끝에 줄을 더하기 전: 끝 문단만 뒤 간격이 없으면(kit bullets) 앞 문단 것을 준다"""
    if len(paras) > 1 and paras[-1].space_after is None and paras[-2].space_after is not None:
        paras[-1].space_after = paras[-2].space_after


def put(tf, new: str) -> None:
    """글틀의 글을 new(줄마다 문단)로. 그대로인 줄은 손대지 않고, 더한 줄은 앞 문단의 꼴을 따른다"""
    from pptx.text.text import _Paragraph
    paras, lines = list(tf.paragraphs), new.split("\n")
    ops = difflib.SequenceMatcher(None, [plain(p.text) for p in paras], [plain(x) for x in lines], autojunk=False).get_opcodes()
    if any(op != "equal" and i2 == len(paras) and j2 - j1 > i2 - i1 for op, i1, i2, j1, j2 in ops):
        even(paras)
    src = [copy.deepcopy(p._p) for p in paras]  # 더할 줄의 본: 고치기 전 문단(줄 가운데서 나눠도 뒤쪽 꼴이 남게)
    for op, i1, i2, j1, j2 in reversed(ops):
        if op == "equal":
            continue
        n = min(i2 - i1, j2 - j1)
        for p, line in zip(paras[i1:i1 + n], lines[j1:j1 + n]):
            retext(p, line)
        at = i1 + n
        top = paras[0]._p
        for line in reversed(lines[j1 + n:j2]):
            el = copy.deepcopy(src[max(at - 1, 0)])
            if at:
                paras[at - 1]._p.addnext(el)
            else:  # 맨 위에 더하는 줄은 방금 넣은 줄 앞에
                top.addprevious(el)
                top = el
            retext(_Paragraph(el, tf), line)
        for p in paras[at:i2]:
            p._p.getparent().remove(p._p)


def height(tf, w: int) -> int:
    """폭 w인 상자에서 글이 차지하는 높이(여백까지)"""
    from deck import need_h
    return need_h(tf, max(1, w - tf.margin_left - tf.margin_right))[0] + tf.margin_top + tf.margin_bottom


def grow(shape, tf, wide: int, full_: bool) -> None:
    """바탕 없는 글상자는 늘어난 글만큼 키우고, 글에 꼭 맞던 상자(full_: 앞서 키운 것)는 줄어든 글만큼 줄인다(맞춤 쪽은 제자리, wide = 장 폭): 측정이 상자 크기가 아니라 옆 것 · 장 끝과 정말 부딪히는지를 보게.
    줄바꿈 끈 글이 장 끝에 닿으면 거기서 줄을 넘긴다"""
    from deck import filled, need_h
    from deck_kit import IN, text_w
    x, y, w, h = shape.left, shape.top, shape.width, shape.height
    if filled(shape) or None in (x, y, w, h):
        return
    padx = tf.margin_left + tf.margin_right
    _, rows = need_h(tf, max(1, w - padx))
    if tf.word_wrap is False:
        full = int(max(text_w(t, pt * (1.07 if b else 1)) for pt, b, _, t in rows)) + padx
        side, edge = tf.paragraphs[0].alignment, IN // 2  # PP_ALIGN 2 가운데 · 3 오른쪽
        room = {2: 2 * min(x + w // 2, wide - x - w // 2) - 2 * edge, 3: x + w - edge}.get(side, wide - x - edge)
        to = max(w, min(full, room))
        x -= {2: (to - w) // 2, 3: to - w}.get(side, 0)
        w = to
        if full > w:
            tf.word_wrap = True
    more = height(tf, w) - h
    more = more if full_ else max(0, more)
    y -= {3: more // 2, 4: more}.get(tf.vertical_anchor, 0)  # MSO_ANCHOR 3 가운데 · 4 아래
    shape.left, shape.top, shape.width, shape.height = x, y, w, h + more  # 넷 다: 서식에서 물려받은 자리는 하나만 적으면 나머지가 0이 된다


def said(frame) -> str:
    return flat(text_of(frame[2]))


def change(frame, new: str, wide: int) -> None:
    _, shape, tf, cell = frame
    tight = cell is None and None not in (shape.width, shape.height) and height(tf, shape.width) >= shape.height
    put(tf, new)
    if cell is None:
        grow(shape, tf, wide, tight)


def apply(prs, edits: list) -> list:
    """고친 글 [{"s" 장, "k", "old", "new"}]을 그 자리에 넣는다 -> 못 넣은 것의 차례(그 자리의 글이 old가 아님)"""
    decks, missed = [list(frames(s)) for s in prs.slides], []
    for n, e in enumerate(edits):
        f = next((f for f in decks[e["s"] - 1] if f[0] == e["k"]), None) if 0 < e["s"] <= len(decks) else None
        if f is None or said(f) not in (flat(e["old"]), flat(e["new"])):
            missed.append(n)
        elif said(f) == flat(e["old"]) and plain(text_of(f[2])) != plain(e["new"]):  # 이미 새 글이면 답을 못 받아 다시 보낸 것
            change(f, e["new"], prs.slide_width)
    return missed


# 버전마다의 상태(edits.json): {"base": build.py가 만든 장마다 [[k, 글], ...], "edits": 그 위에 사람이 고친 칸, "lost": 다시 만들며 빠진 것}.
# 고친 칸 {"id", "s" 장, "k", "olds" 지나온 글들(처음 것부터), "new" 마지막 글, "to" 견줄 글, "where" 읽을 자리}. 자리는 늘 그 버전의 덱 것이라
# 어느 칸인지 짐작할 일이 없다. 다시 만들 때만 rebuild가 새 덱의 자리로 옮긴다


def unled(tf, new: str) -> str:
    """이미 글머리가 달린 줄에는 사람이 친 글머리 표시를 또 넣지 않는다"""
    led = {flat(p.text) for p in tf.paragraphs if p._p.pPr is not None and any(c.tag.endswith(("}buChar", "}buAutoNum")) for c in p._p.pPr)}
    return "\n".join(LEAD.sub("", x) if flat(x) in led else x for x in new.split("\n"))


def pages_of(decks: list) -> list:
    return [[[f[0], said(f)] for f in h] for h in decks]


def beside(page: list, i: int) -> list:
    """page[i]의 옆 글 둘: 표 칸은 그 줄의 (자기 말고) 첫 글 · 그 열의 머리 글, 상자는 앞뒤에서 가장 가까운 글. 없으면 빈 글"""
    k = page[i][0]
    if "/" not in k:
        return [next((t for _, t in side if t), "") for side in (reversed(page[:i]), page[i + 1:])]
    shape, at = k.split("/")
    r, c = at.split(",")
    row = next((t for x, t in page if x != k and x.startswith(f"{shape}/{r},") and t), "")
    return [row, next((t for x, t in page if x == f"{shape}/0,{c}"), "") if r != "0" else ""]


def spot(page: list, i: int) -> str:
    """사람과 Claude가 읽을 자리"""
    k = page[i][0]
    a, b = (x.replace("\n", " ")[:30] for x in beside(page, i))
    if "/" in k:
        r, c = map(int, k.split("/")[1].split(","))
        return f"표 {repr(a) if a else r + 1} 줄 {repr(b) if b else c + 1} 열"
    return " · ".join([f"{sum(1 for _, t in page[:i + 1] if t)}번째 글", *([f"{a!r} 다음"] if a else []), *([f"{b!r} 앞"] if b else [])])


def there(page: list, i: int, e: dict) -> bool:
    """page[i]가 빠진 고친 글 후보 e의 자리로 보이는가: 옆 글이 e["names"](자리마다 글 목록)에, 상자는 앞뒤 하나만, 표 칸은 줄 · 열 이름이 다 맞음.
    줄이나 열의 이름만 바뀐 칸(차례는 그대로고 옛 이름이 그 표에 없음)도 같은 자리다"""
    k = page[i][0]
    hits = [b in x for x, b in zip(e["names"], beside(page, i))]
    if not (e["cell"] and "/" in k) or all(hits) or not any(hits):
        return any(hits)
    shape, at = k.split("/")
    miss = hits.index(False)  # 0 줄 이름 · 1 열 이름
    side = [t for x, t in page if x.startswith(f"{shape}/") and x.split("/")[1].split(",")[1 - miss] == "0"]
    return at.split(",")[miss] == e["k"].split("/")[1].split(",")[miss] and not {*e["names"][miss]} - {""} & {*side}


def found(pages: list, e: dict) -> list:
    """e의 새 글(비운 것이면 옛 글)이 e의 자리에 있는 칸 [(장 차례, k)]. 다른 것도 걸리므로 수로 견준다"""
    text = e["to"] or e["was"]
    return [(n, k) for n, page in enumerate(pages) for i, (k, t) in enumerate(page) if t == text and there(page, i, e)]


def seen(pages: list, e: dict) -> list | None:
    """빠진 고친 글 후보 e가 보이는 칸. 고친 직후 덱에 보이던 수보다 적으면(비운 글이면 옛 글이 더 많으면) None = 빠짐"""
    hits = found(pages, e)
    if e["to"]:
        return hits if len(hits) >= e["seen"] else None
    return [] if len(hits) <= e["seen"] else None


def again(lost: list, pages: list, s: int, i: int) -> dict | None:
    """사람이 지금 고치는 칸(pages: 고치기 전 덱)이 자리인 빠진 글: 옛 글이 그대로 있는 칸, 없으면 자리가 맞는 칸이 덱에서 그 하나뿐일 때만
    (장 수가 그대로면 그 장에서 하나). 모르겠으면 알림을 남긴다"""
    for e in lost:
        spots = [(n + 1, j, t in e["olds"]) for n, page in enumerate(pages) for j, (_, t) in enumerate(page)
                 if spot(page, j) == e["where"] or (e["cell"] or t in e["olds"]) and there(page, j, e)]
        spots = [x[:2] for x in spots if x[2]] or [x[:2] for x in spots]
        if len(spots) > 1 and len(pages) == e["of"]:
            spots = [x for x in spots if x[0] == e["s"]]
        if spots == [(s, i)]:
            return e
    return None


def name(state: dict, pages: list) -> dict:
    """고친 칸마다 지금 글로 읽을 자리를 적는다"""
    for e in state["edits"]:
        page = pages[e["s"] - 1]
        e["where"] = spot(page, next(i for i, x in enumerate(page) if x[0] == e["k"]))
    return state


def edit(prs, state: dict | None, edits: list) -> tuple[dict, list]:
    """사람이 고친 글을 그 버전의 덱에 넣는다 -> (새 상태, 못 넣은 것의 차례). state가 없으면(이 기능 전에 만든 덱) 지금 글을 바탕으로"""
    decks = [list(frames(s)) for s in prs.slides]
    pages = pages_of(decks)
    state = state or {"base": pages, "edits": [], "lost": []}
    done, lost = {(e["s"], e["k"]): e for e in state["edits"]}, state["lost"]
    missed = apply(prs, edits)
    for n, e in enumerate(edits):
        old, to, at = flat(e["old"]), flat(e["new"]), (e["s"], e["k"])
        if n in missed or plain(e["old"]) == plain(e["new"]):
            continue
        gone = again(lost, pages, e["s"], next(i for i, x in enumerate(pages[e["s"] - 1]) if x[0] == e["k"]))
        lost = [x for x in lost if x is not gone]
        was = done.get(at) or {"id": os.urandom(3).hex(), "s": e["s"], "k": e["k"], "olds": []}
        done[at] = was | {"olds": list(dict.fromkeys([*was["olds"], old])), "new": e["new"], "to": to}
        if done[at]["olds"][0] == to == next((t for k, t in state["base"][e["s"] - 1] if k == e["k"]), None) and plain(e["new"]) == to:
            del done[at]  # 처음 글로 되돌림
    pages = pages_of(decks)
    return name(state | {"edits": list(done.values()), "lost": lost}, pages), missed


def rebuild(prs, state: dict | None, out: set) -> dict:
    """다시 만든 덱에 사람이 고친 글을 넣는다 -> 새 상태(자리는 이 덱의 것). out = 요청으로 뺀 것의 id.
    고친 칸 말고 글이 모두 같은 장에만 넣는다: 덱 전체가 같은 차례거나, 옛 장과 새 장이 서로 하나로만 정해질 때(글이 똑같은 장이 여럿이면 모름): 비슷한 칸을 어림으로 찾으면 다른 칸 · 다른 장의 숫자가 조용히 바뀐다.
    장이 달라졌으면 Claude가 build.py에 이미 썼어야 하므로 보이는지만 보고, 안 보이면 "lost"(만들기가 알리고 Claude나 사람이 넣는다)"""
    decks = [list(frames(s)) for s in prs.slides]
    fresh = pages_of(decks)
    state = state or {"base": [], "edits": [], "lost": []}
    base, mine = state["base"], [{} for _ in state["base"]]
    for e in state["edits"]:
        mine[e["s"] - 1][e["k"]] = e
    now = [[[k, by[k]["to"] if k in by else t] for k, t in page] for page, by in zip(base, mine)]  # 사람이 본 덱

    def like(j: int, page: list, no: int) -> bool:
        """page(no번째 장)가 고친 칸 말고 base[j]와 같은 글인가. 제 쪽수를 적은 칸은 앞에 장이 끼면 바뀌므로 같은 것으로"""
        def own(t: str, n: int) -> bool:
            m = PAGE.fullmatch(t)
            return bool(m) and int(m[1]) == n
        return len(page) == len(base[j]) and all(
            (mine[j][k]["id"] in out or y in (t, *mine[j][k]["olds"], mine[j][k]["to"])) if k in mine[j] else t == y or own(t, j + 1) and own(y, no)
            for (k, t), (_, y) in zip(base[j], page))
    fits = [[n for n, x in enumerate(fresh) if like(j, x, n + 1)] for j in range(len(base))]
    whole = len(fresh) == len(base) and all(j in x for j, x in enumerate(fits))
    kept, left = {}, []
    for j, page in enumerate(base):
        live = [(i, mine[j][k]) for i, (k, _) in enumerate(page) if k in mine[j] and mine[j][k]["id"] not in out]
        if not live:
            continue
        n = j if whole else fits[j][0] if len(fits[j]) == 1 and sum(fits[j][0] in x for x in fits) == 1 else None
        for i, e in live:
            if n is None:
                names = [list(dict.fromkeys([x, *(y for o in mine[j].values() if o["to"] == x and o is not e for y in o["olds"])])) for x in beside(now[j], i)]
                e = {k: e[k] for k in ("id", "s", "k", "olds", "new", "to", "where")} | {"was": page[i][1], "cell": "/" in e["k"], "names": names, "of": len(base)}
                left.append(e | {"seen": len(found(now, e))})
                continue
            k, tf = fresh[n][i][0], decks[n][i][2]
            new = unled(tf, e["new"])
            if looks(text_of(tf)) != looks(new):
                change(decks[n][i], new, prs.slide_width)
            elif e["olds"][0] == e["to"] == plain(e["new"]):
                continue
            kept[n, k] = e | {"s": n + 1, "k": k}
    pages, lost = pages_of(decks), []
    for e in left + [e for e in state["lost"] if e["id"] not in out]:
        hits = seen(pages, e)
        if hits is None:
            lost.append(e)
        elif free := [x for x in hits if x not in kept]:
            n, k = min(free, key=lambda x: (abs(x[0] + 1 - e["s"]), x[1] != e["k"]))
            kept[n, k] = {k: e[k] for k in ("id", "olds", "new", "to")} | {"s": n + 1, "k": k}
    return name({"base": fresh, "edits": list(kept.values()), "lost": lost}, pages)


def heights(table) -> list:
    """표의 줄 높이: 글이 감기면 그림에서는 적힌 높이보다 늘어난다(deck.py measure와 같은 셈)"""
    from deck import TIGHT, need_h
    cols = list(table.columns)
    return [max(row.height, *(need_h(c.text_frame, max(1, cols[i].width - c.margin_left - c.margin_right), TIGHT)[0] + c.margin_top + c.margin_bottom
                              for i, c in enumerate(row.cells) if not c.is_spanned and not c.is_merge_origin), 0) for row in table.rows]


def boxes(prs, blank=()) -> list:
    """장마다 글이 있는 상자. blank('장:k')는 사람이 비운 상자라 글이 없어도 준다(다시 채울 수 있게)"""
    from pptx.enum.text import PP_ALIGN
    from deck import TIGHT, need_h
    from deck_kit import PT
    w, h = prs.slide_width, prs.slide_height
    side, out = {PP_ALIGN.CENTER: "c", PP_ALIGN.RIGHT: "r"}, []
    for n, slide in enumerate(prs.slides, 1):
        out.append([])
        rows_of = {}
        for k, x, tf, cell in frames(slide):
            if not text_of(tf).strip() and f"{n}:{k}" not in blank:
                continue
            if cell:
                t, (r, c) = x.table, cell
                own = t.cell(r, c)
                cols, tall = list(t.columns), rows_of.get(k.partition("/")[0]) or heights(t)
                box = [x.left + sum(q.width for q in cols[:c]), x.top + sum(tall[:r]),
                       sum(q.width for q in cols[c:c + (own.span_width if own.is_merge_origin else 1)]),
                       sum(tall[r:r + (own.span_height if own.is_merge_origin else 1)])]
                pad, rows_of[k.partition("/")[0]] = own, tall
            else:
                box, pad = [x.left, x.top, x.width, x.height], tf
                if None in box:
                    continue
            inner = max(1, box[2] - pad.margin_left - pad.margin_right)
            need, rows = need_h(tf, inner, TIGHT)  # 그림에 맞는 자리라 실제에 가까운 폭으로
            free = box[3] - pad.margin_top - pad.margin_bottom - need  # 글이 상자보다 길면 음수(가운데 · 아래 맞춤은 위로 넘친다)
            top = {3: free // 2, 4: free}.get(pad.vertical_anchor, 0)  # MSO_ANCHOR 3 가운데 · 4 아래
            if cell or not x.is_placeholder:  # 서식 자리표시는 글 크기 · 맞춤을 물려받아 글 자리를 모른다: 상자 전체를 준다
                box = [box[0] + pad.margin_left, box[1] + pad.margin_top + top, inner, need]
            ps, after = [], 0
            emu = lambda g: 0 if g is None or isinstance(g, float) else int(g)  # noqa: E731  배수 간격은 0으로 본다
            rgb = lambda q: str(q.font.color.rgb) if q.font.color is not None and q.font.color.type == 1 else None  # noqa: E731  1 = 정한 색(RGB)
            for p, (pt, bold, _, _) in zip(tf.paragraphs, rows):
                run = next((q for q in p.runs if q.text.strip()), p.runs[0] if p.runs else None)
                ppr = p._p.pPr
                mark = next((q.get("char") for q in ppr if q.tag.endswith("}buChar")), None) if ppr is not None else None
                parts = [[q.text.replace("\u00a0", " "), q.font.bold if q.font.bold is not None else bold, rgb(q)] for q in p.runs]
                gap, after = after + emu(p.space_before), emu(p.space_after)
                ps.append({"t": p.text.replace("\u00a0", " "), "f": round(pt * PT / w, 5), "b": bold,
                           "c": rgb(run) if run is not None else None, "a": side.get(p.alignment, "l"), "g": round(gap / w, 5) if ps else 0,
                           **({"i": round(int(ppr.get("marL") or 0) / w, 5)} if ppr is not None and ppr.get("marL") else {}),
                           **({"u": mark} if mark else {}), **({"r": parts} if len({tuple(q[1:]) for q in parts}) > 1 else {})})
            out[-1].append({"k": k, **{q: round(v / d, 5) for q, v, d in zip("xywh", box, (w, h, w, h))},
                            "n": tf.word_wrap is False, "ps": ps})
    return out


if __name__ == "__main__":
    from pptx import Presentation
    print(json.dumps({"slides": boxes(Presentation(sys.argv[1]), sys.argv[2:])}))
