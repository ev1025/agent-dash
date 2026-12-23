"""Docs 화면 정적 시험"""
import re

from static_text import imports, read


def test_docs_option_rows_have_titles():
    """Docs 칩 묶음(조각 22: 작성창 도구 줄의 묶음 단추)은 묶음 이름(aria-label)이 있다. 문서 형태 · 목적(조각 91), 등급 없음(조각 68)"""
    html = read("index.html")
    rows = re.findall(r'<(?:div|span) class="seg[^"]*" id="dc-(\w+)" role="group" aria-label="([^"]+)"><button', html)
    assert rows == [("purpose", "목적"), ("format", "문서 형태")]


def test_docs_one_box():
    """조각 17 · 22 · 22-1 · 49: Docs는 왼쪽 목록 + 오른쪽 작성창 하나(이름 · 올린 파일 칩 · 요청 · 도구 줄:
    형태 · 장 수(비우면 무관) · 자료 · 서식 · 실행) 또는 고른 작업. 등급 칩 없음(조각 68)"""
    html = read("index.html")
    docs = html[html.index('<section id="scr-docs"'):html.index('<section id="chat"')]
    # 고를 것은 위, 요청은 아래(조각 91). 고르는 줄은 한 줄, 안내 · 오류는 요청 줄 아래
    order = ['id="flows" class="dlist"', 'id="docs-new"', 'id="docs-tpl"', 'id="doc-drafts"', 'id="run-list"', '</aside>', 'id="doc-name"', 'id="dc-purpose"',
             'id="dc-format"', 'id="docs-pages"', 'id="docs-tpl-pick"', 'id="docs-bill"', 'id="doc-cover"', 'id="doc-team"', 'id="doc-author"', 'id="doc-logo"', 'id="doc-files"', 'id="doc-marks"', 'id="docs-req"', 'id="doc-up"',
             'id="doc-file"', 'id="docs-start"', 'id="docs-err"', 'id="docs-start-err"', '</form>',
             'id="run-view"']
    at = [docs.index(x) for x in order]
    assert at == sorted(at)
    # 이름 자동완성 · 앞 대화 잇지 않기 칸 없음
    assert '<input id="doc-name" maxlength="80" autocomplete="off"' in docs  # 제목 80자(조각 68)
    assert all(x not in html for x in ("dc-grade", "doc-grade-note", "docs-secret"))
    assert all(x not in html for x in ("doc-names", "datalist", "doc-fresh", "docs-newsess", "앞 대화"))
    assert '<input type="file" id="doc-file" aria-label="올릴 파일" multiple hidden>' in docs  # [자료]가 연다, 여러 개(조각 68)
    assert 'id="doc-up">' in docs and '</svg>자료</button>' in docs and 'id="doc-tpl"' not in html  # 서식은 보관함으로
    assert 'id="docs-tpl" aria-label="서식" title="서식">' in docs and '<dialog id="tpl-dlg"' in docs
    assert '<input type="text" id="docs-pages" maxlength="3" inputmode="numeric"' in docs  # 위아래 단추 없는 숫자 칸


def test_docs_cover_row():
    """조각 70 · 105: 팀 · 작성자 · 로고 스위치 줄. 형태와 상관없이 늘 보임(로고만 서버에 파일이 있을 때 docs.js가 보임), 설명 글 없음, 폰은 손가락 크기"""
    html, css, main = read("index.html"), read("docs.css"), read("main.css")
    row = html[html.index('<div id="doc-cover"'):html.index('<ul id="doc-files"')]
    assert row.startswith('<div id="doc-cover" class="cover-row">') and "doc-cover" not in read("docs.js")
    for k, name in (("team", "팀"), ("author", "작성자")):
        assert f'<input type="text" id="doc-{k}" maxlength="40" autocomplete="off" aria-label="{name}" placeholder="{name}">' in row
    assert '<label class="sw-l" id="doc-logo-row" hidden>로고<input type="checkbox" role="switch" class="sw" id="doc-logo"></label>' in row
    assert "<p" not in row and "<small" not in row
    assert ":is(.rule, .docs) .sw:checked {" in main  # 규칙 화면의 스위치를 같이 씀
    phone = css[css.index("@media (max-width: 760px)"):]
    assert '.docs .cover-row input[type="text"], .docs .sw-l { min-height: var(--h-lg); }' in phone


def test_docs_run_view():
    """조각 49 · 56: 고른 작업 = 제목 줄(받기 · 휴지통) -> 단계 탭 -> 그 단계의 칸(요약 카드 ·
    초안 큰 장(그 자리에서 고침) · 디자인 큰 장 + 장 줄) -> 승인 줄(다시 요청 입력칸 + 승인, 조각 100) -> 진행 기록. 뒤로 가기 `<`는 없다(목록이 늘 왼쪽에)"""
    html, css, main = read("index.html"), read("docs.css"), read("main.css")
    view = html[html.index('id="run-view"'):html.index('<section id="chat"')]
    order = ['class="rtop"', 'id="run-name"', 'id="doc-dl"', 'id="run-delete"', 'id="run-steps" class="dtabs"', 'class="rbar"', 'id="doc-wait"', 'id="run-continue"',
             'id="run-cancel"',  # 도는 중 · 멈춤 줄의 끝, 승인 대기에는 없음(조각 71)
             'id="doc-edit-err"', 'id="doc-sum"', 'id="draft-wire"', 'id="draft-strip"',
             'id="doc-big-img"', 'id="doc-txt"', 'id="doc-pages"',
             'id="run-ask"', 'id="run-gate"', 'id="run-feedback"', 'id="run-reject"', 'id="run-approve"', 'id="run-log"']  # 승인 줄은 미리보기 아래
    at = [view.index(x) for x in order]
    assert at == sorted(at)
    for gone in ("doc-zoom", 'id="doc-big"', 'id="run-redesign"', 'id="run-rebuild"', 'id="doc-out"', 'id="doc-views"', 'id="doc-view"', "doc-toc-edit", "docs-back",
                 'id="doc-prev"', 'id="doc-next"', 'id="draft-prev"', 'id="draft-next"', 'id="draft-t"', 'id="draft-b"'):  # 큰 장 양옆 화살표 없음
        assert gone not in html, gone
    assert '"arch"' in read("shell.js") and "#back-btn" not in css
    assert '<link rel="stylesheet" href="/static/docs.css">' in html
    for rule in ('.docs[data-page="run"] #docs-form, .docs[data-page="new"] #run-view { display: none; }',  # data-page는 runs.js
                 ".docs { height: 100%; display: grid; grid-template-columns: 280px minmax(0, 1fr); }"):
        assert rule in css, rule
    assert all(h in main for h in re.findall(r"#[0-9a-fA-F]{3,8}\b", css))  # 새 색 없이 main.css에 있는 값만
    assert "flex-wrap: wrap" in re.search(r"^\.docs \.tools \{[^}]*\}", css, re.M).group()  # 메뉴를 편 좁은 창에서도 [실행]이 칸 안에
    assert "#run-steps" not in main and "#docs-runs" not in main  # 옛 흐름 칸 모양은 지움


def test_docs_narrow_list_page():
    """조각 58: 좁은 창은 목록 화면 따로. 옆으로 미는 줄 없음, 작업 · 작성 화면에는 [목록] 고리와 오류 줄만"""
    html, css = read("index.html"), read("docs.css")
    links = re.findall(r'<a class="btn golist" href="#docs">.*?</a>', html)
    assert len(links) == 2 and all(x.endswith("</svg>목록</a>") for x in links)
    name = html[html.index('<div class="cmp-name">'):html.index('id="doc-files"')]
    top = html[html.index('<div class="rtop">'):html.index('id="run-steps"')]
    assert "golist" in name and top.index('id="run-tags"') < top.index("golist") < top.index('id="doc-dl"')
    assert re.search(r"^\.docs \.golist \{ display: none; \}", css, re.M)
    narrow = css[css.index("@media (max-width: 900px)"):css.index("@media (max-width: 760px)")]
    for rule in ('.docs[data-page="list"] .dwork, .docs:not([data-page="list"]) .dlist:not(:has(> .error:not([hidden]))),', ".docs .golist { display: inline-flex;"):
        assert rule in narrow, rule
    assert "overflow: auto hidden" not in narrow and ".rlist .rc" not in narrow


def test_docs_summary_scrolls_alone():
    """조각 60: 넓은 창의 요약은 카드 칸만 스크롤, 좁은 창은 화면 전체"""
    css = read("docs.css")
    wide = re.search(r"@media \(min-width: 901px\) \{\n  \.docs \.dsum \{([^}]*)\}", css)
    assert wide and "flex: 1 1 0;" in wide[1] and "overflow-y: auto;" in wide[1]
    assert "overflow-y" not in re.search(r"^\.docs \.dsum \{([^}]*)\}", css, re.M)[1]


def test_docs_answer_row_small():
    """조각 65: 승인 줄 단추는 작은 높이, 폰만 손가락 크기"""
    css = read("docs.css")
    for rule in (".docs .ans > .btn {", ".docs .rbar .btn {"):
        assert "min-height: var(--h-sm);" in re.search(re.escape(rule) + "([^}]*)", css)[1], rule
    phone = css[css.index("@media (max-width: 760px)"):]
    assert ".docs .ans > .btn, .docs .rbar .btn { min-height: var(--h-lg); }" in phone


def test_docs_step_and_label_tone():
    """조각 101: 남은 단계 칸은 칸 색 + 선(화면 바탕 위에서 보이게), 올림은 덧칠(밝은 화면의 흰 칸에서도
    보임). 요약 칸의 이름 칸은 굵은 보조 글색, 분위기 칩 · 절 번호는 강조색 바탕"""
    css = read("docs.css")
    step = re.search(r"\.docs \.dtabs li \{([^}]*)", css)[1]
    assert "background: var(--card);" in step and "color: var(--tx2);" in step and "box-shadow: inset 0 0 0 1px var(--line);" in step
    assert css.index(".docs .dtabs li {") < css.index(".docs .dtabs li.sel { box-shadow: inset 0 0 0 2px; }")  # 보는 단계 테두리가 이김
    assert ".docs .dtabs li.has:hover { background-image: linear-gradient(rgba(var(--ink), .06), rgba(var(--ink), .06)); }" in css
    assert "brightness(" not in css[css.index(".docs .dtabs {"):css.index(".docs .rbar {")]
    assert ".docs .dkv dt { color: var(--tx2); font-weight: 600; }" in css
    tint = "background: color-mix(in srgb, var(--acc) 13%, var(--card));"
    assert tint in re.search(r"\.docs \.blk \.hd h3 \.no \{([^}]*)", css)[1] and tint in re.search(r"\.docs \.meta \.mood \{([^}]*)", css)[1]


def test_docs_modules():
    """Docs 모듈 의존: runs.js -> jobs · md, docs.js -> inplace · slide · jobs · md · model, slide.js -> inplace · jobs, inplace.js -> md"""
    assert imports("runs.js") == ['"/static/jobs.js"', '"/static/model.js"']  # 같은 출처만(model.js는 키 이름, 조각 69)
    assert imports("slide.js") == ['"/static/inplace.js"', '"/static/jobs.js"']
    assert imports("inplace.js") == ['"/static/md.js"']
    assert imports("docs.js") == ['"/static/inplace.js"', '"/static/slide.js"', '"/static/jobs.js"', '"/static/md.js"', '"/static/model.js"']  # + 실행 입력 계산(조각 17)
