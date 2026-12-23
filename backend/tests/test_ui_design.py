"""Design(Yolo Detect: 목록 · 자세 · 조건 · 판정) 화면 정적 시험"""
import re

from app.services import synth_service as synth_py
from static_text import fit_css, imports, phone_css, read, rule


def test_synth_3d_view_modes_and_compact_panel():
    """내려보는 각 · 카메라 거리 · 몸 방향 스크롤을 없애고 사람 · 카메라 · 배경 패널을 하나로, [사람] [배경] 단추는
    보이는 그림만 바꿈: 오른쪽 칸 하나 = 자세 · 관절 · 배경(이름 · 고르기 · 사람 크기) · 자연어 -> 맨 아래 [되돌리기 화살표] [다음: 조건],
    [사람] [배경]은 자세 위, 배경 절은 맨 위. 그림 위 도구 줄 · 도움말 창 없음"""
    index = read("index.html")
    pane = index[index.index('id="synth-pane"'):index.index('id="synth-card"')]
    stage = index[index.index('id="synth-stage"'):index.index('id="synth-ctl"')]
    order = ['<h3>배경</h3>', 'id="synth-bg-name"', 'id="synth-bg-open"', 'id="synth-g-place"', 'id="synth-mode"', '<h3>자세</h3>', 'id="synth-posture"', 'id="synth-sub"', 'id="synth-way"',
             'id="synth-limb"', '<h3>관절</h3>', 'id="synth-joint"', 'id="synth-side"', 'id="synth-reset"', 'id="synth-g-joint"',
             '<form id="synth-edit">', '<h3>자연어로 고치기</h3>', '<div class="ask">',
             'id="synth-text" maxlength="500" rows="2"', 'id="synth-fix"', 'id="synth-note"',
             '</form>', 'id="synth-state"', '<div class="row fill pfoot">', 'id="synth-undo"', 'id="synth-go"']
    at = [pane.index(x) for x in order]
    assert at == sorted(at), order
    assert re.findall(r"<h3>([^<]+)</h3>", pane) == ["배경", "자세", "관절", "자연어로 고치기"]
    assert '<div id="synth-box"><canvas id="synth-canvas"' in stage and "<form" not in stage
    assert ('<div class="row" id="synth-mode" role="group" aria-label="보기"><button type="button" class="optc" id="synth-v-person">사람</button>'
            '<button type="button" class="optc" id="synth-v-bg">배경</button></div>') in pane and "synth-mode" not in stage
    for word in ("synth-tools", "synth-help", "synth-tip", "synth-zoom", "synth-depth", "synth-g-turn", "synth-g-camera", "synth-b-dist",
                 "synth-dist-v", "v-person\"", "v-bg\"", "카메라 · 배경"):
        assert word not in index.replace('id="synth-v-person"', "").replace('id="synth-v-bg"', ""), word
    assert re.search(r'id="synth-undo" aria-label="되돌리기" title="되돌리기 \(Ctrl\+Z\)" disabled><svg class="i"><use href="#i-undo"/></svg></button>', pane)
    assert '<symbol id="i-undo"' in index
    # 한 줄
    # 관절 고르기 칸 왼쪽을 아래 막대 왼쪽에 맞춤: 고르기 묶음은 막대 칸에(main.css 격자)
    # 조각 44: 초기화는 고르기 묶음 밖 = 격자 셋째(숫자) 칸
    assert ('<div class="row"><h3>관절</h3><div class="row" id="synth-jpick"><select id="synth-joint" aria-label="관절"></select>'
            '<div class="row" id="synth-side" role="group" aria-label="관절 쪽"></div></div>'  # 늘 보임, 없는 쪽은 꺼짐(조각 79)
            '<button type="button" class="btn icb" id="synth-reset" aria-label="관절 초기화" title="초기화"><svg class="i"><use href="#i-refresh"/></svg>'
            '</button></div>') in pane and "처음대로" not in index
    assert "#synth-jpick > select { align-self: stretch; }" in read("main.css")
    # 조각 86: PC에서 가운데 칸이 고르기 칸 + [왼쪽] [오른쪽]보다 좁으면 쪽 묶음이 아랫줄로 내려가 초기화 단추를 덮지 않고,
    # 두 줄이 돼도 제목 · 초기화는 첫 줄(고르기 칸)에 맞춘다. 폰은 한 줄 그대로(320px에서 줄이 나뉘면 제목이 두 줄로 깨짐).
    # 조각 88부터 조절 칸 최소 폭이 한 줄에 드는 폭이라 보통은 안 내려간다(브라우저 최소 글씨 크기처럼 칸이 더 좁아질 때의 대비)
    assert "#synth-limb > .row, #synth-jpick { gap: 6px; flex-wrap: nowrap; }" in read("main.css")
    for line in ("#synth-pane #synth-jpick { flex-wrap: wrap; }", "#synth-pane #synth-limb > .row { align-items: start; }",
                 "#synth-pane #synth-limb h3 { line-height: var(--ctl); }"):
        assert line in fit_css() and line not in phone_css(), line
    card = index[index.index('id="synth-card"'):index.index('class="cond-none')]
    assert '<div class="opts" id="synth-cond" hidden></div>' in card
    # 조각 80: 이름 · 예시
    assert ('<label class="rt" for="synth-prompt">프롬프트</label><textarea id="synth-prompt" maxlength="2000" rows="3"'
            ' placeholder="예: a person in a blue jacket and gray pants"></textarea>') in card
    css = read("main.css")
    assert ".v-person" not in css and ".v-bg" not in css  # 보기에 따라 숨는 칸 없음
    assert "#synth-mode { margin:" in css and "#synth-mode { position" not in css
    assert "#synth-body { display: grid; grid-template-columns: minmax(0, 1fr) var(--pane);" in css
    # 조각 88(조절 칸 최소 폭을 넓혀 관절 줄을 늘 한 줄로 두자는 안에 한 답): 조절 칸 최소 폭 = 관절 줄이 한 줄에 드는 폭.
    # 가운데 칸 = 고르기 칸 + 틈 + [왼쪽] [오른쪽], 나머지 = 테두리 2 + 안 여백 28 + 열 틈 20 + 제목 칸 3.6em(13px) + 숫자 칸 3.9em(12px) = 143.6px
    low = int(re.search(r"--pane: clamp\((\d+)px, 22vw, 380px\);", css).group(1))
    need = sum(int(re.search(pat, css).group(1)) for pat in (r"#synth-joint \{ flex: none; width: (\d+)px;", r"#synth-side \{ flex: none; width: (\d+)px;",
                                                               r"#synth-limb > \.row, #synth-jpick \{ gap: (\d+)px;"))
    assert low == 332 and need + 143.6 <= low, (low, need)
    for line in ("#synth-ctl .pane { gap: 0; padding: 2px 14px; }", "#synth-pane #synth-limb { grid-template-columns: 3.6em minmax(0, 1fr) auto; font-size: var(--fs-4); }",
                 '#synth .slide input[type="number"] { appearance: textfield; width: 3.9em;'):
        assert line in css, line  # 위 143.6px을 이루는 값
    assert '$("synth").classList.toggle("vperson", mode === "person");' in read("synth.js")


def test_design_editor_tone():
    """에디터 톤: 무채색 회색 + 인디고 하나(색은 모든 화면 공통, test_one_palette), 머리줄 상자 없는 단계 줄(번호는
    넣지 않음), 도트 작업판, 얇은 슬라이더 · 값 칸, 묶음 단추, 직접 꾸민 고르기 칸"""
    css = read("main.css")
    for line in (".s-design header :is(.tabs, .steps) { background: none; border: 0;",
                 "header > :is(.hl, .hr) { display: contents; }",  # 다른 화면 · 폰은 지금 줄 그대로
                 ".s-design header > :is(.hl, .hr) { display: flex; flex: 1 1 0; align-items: center;",  # 양옆 폭이 같아 단계가 정중앙
                 '.s-design #head-tabs::before { content: "/"; color: var(--tx4);',
                 ".crumb a { font-weight: 400; color: var(--tx3); text-decoration: none; }",
                 '.s-design header .steps a + a::before { content: "›"; position: absolute; left: -14px; color: var(--tx4);',
                 '.s-design header .steps a[aria-current="step"] { background: rgba(var(--ink), .1); color: var(--tx); }',  # 밑줄 대신 알약
                 "#synth-box { display: grid; place-items: center; overflow: hidden; isolation: isolate;", "radial-gradient(",
                 "#synth.vperson:not([data-step=\"cond\"]) #synth-canvas { mix-blend-mode: lighten; }",  # 깊이 그림의 검은 바탕 -> 도트
                 "::-webkit-slider-runnable-track { height: 4px;", "::-moz-range-track { height: 4px;",
                 "font-variant-numeric: tabular-nums", "#synth-joint::picker(select)",
                 ":is(#synth-mode, #synth-posture, #synth-sub, #synth-way, #synth-side) {", "#synth-go { flex: 1; }",
                 "#synth-pane #synth-limb { grid-template-columns: 3.6em minmax(0, 1fr) auto;",  # 이름 칸 고정: 관절을 바꿔도 막대가 움직이지 않게
                 "#synth-limb > .row, #synth-g-joint, #synth-g-joint > .slide) { display: grid; grid-template-columns: subgrid;"):
        assert line in css, line
    assert "inset 0 -2px 0 var(--a)" not in css
    assert "height: 56px" not in css  # 머리줄 · 메뉴 머리는 var(--head), 건너뛰기 고리(.jump)는 var(--h-lg)
    steps = read("index.html")
    steps = steps[steps.index('id="detect-steps"'):]
    assert not re.search(r">\s*\d", steps[:steps.index("</nav>")])


def test_synth_dialogs():
    """조각 18(배경을 폴더 단위로 보고 고르기):
    배경 고르기는 대화 상자(<dialog>, 닫기는 form method=dialog · Esc). 폴더 올리기는 HTML에 고정한
    webkitdirectory(스크립트는 속성을 넣지 않는다)"""
    index = read("index.html")
    box = lambda start: index[index.index(start):index.index("</dialog>", index.index(start))]  # noqa: E731
    bg = box('<dialog id="synth-bg-dlg"')
    at = [bg.index(x) for x in ('id="synth-bg-size"', '<form method="dialog">', 'id="synth-folders"', 'id="synth-bgs"',
                                'id="synth-up"', 'id="synth-updir"', 'id="synth-up-msg"')]
    assert at == sorted(at)
    assert '<input type="file" id="synth-up" multiple accept=".png,.jpg,.jpeg,.webp" aria-label="파일 올리기">' in bg
    assert '<input type="file" id="synth-updir" webkitdirectory multiple aria-label="폴더 올리기">' in bg
    scr = index[index.index('<section id="scr-design"'):index.index('<section id="scr-docs"')]
    assert scr.count("<dialog") == 5 and scr.count('<form method="dialog">') == 1  # 나머지 = 몸 방향 초기화 · 저장 물음 · 승인 장 받기 · 거부 사유(조각 81)
    css = read("main.css")
    for rule in ("dialog::backdrop, .amodal-bg {", ".bgs {", ".bgt {", ".bgs, .useds {", ".used {", ".pose {"):
        assert rule in css, rule
    assert ".help {" not in css and "popover" not in index  # 도움말 [?] · 안내 창은 지움(조각 36)
    assert "webkitdirectory" not in read("synth.js")


def test_design_2d_judge_view_list_and_big_image():
    """조각 42(취소 탭처럼
    분류가 눈에 보이게): 위 줄 = 탭 [판정 대기] [완료] [취소](‹ ›는 조각 73, [실행 ▾]는 조각 78에서 뺌).
    조각 78: 작업 칸 = 큰 그림(왼쪽 위 장 글) -> 도구 줄(오른쪽 끝 [번호]/전체 · [확대 Z] · [승인 장 받기]) | 오른쪽 판정 칸(거부 사유 단추 ·
    기타 사유 한 줄 -> 승인 A, 다 판정하면 바로 보냄, 샘플 확인도 같은 꼴 · 의견 칸 없음, 조각 81) -> 실행 목록. 사유 없는 거부(X) 없음.
    취소 탭 = 이유 순위 | 칸 안 칸(몰린 조건 · 근거 장) · 수정안"""
    index = read("index.html")
    d2 = index[index.index('id="design-2d"'):index.index('id="scr-docs"')]
    # 조각 78: 그림 -> 도구 줄 | 판정 칸 -> 목록
    order = ['id="gen-filter"', 'id="gen-wait"', 'id="gen-end"', 'id="gen-quit"',
             'id="gen-none"', 'id="gen-view"', 'id="gen-msg"', 'id="gen-continue"', 'id="gen-cancel"',
             'id="gen-bar"', 'id="gen-look"', 'id="gen-big"', 'id="gen-label"', 'id="gen-tools"', 'id="gen-pos"', 'id="gen-total"',
             'id="gen-zoom"', 'id="gen-zip"', 'class="gen-right"', 'id="gen-judge"', 'id="gen-why"', 'id="gen-rl-edit"', 'id="gen-reasons"', 'id="gen-new-reason"',
             'id="gen-ok"', 'id="gen-more"', 'id="gen-save"', 'id="gen-runs"', 'id="gen-miss"', 'id="gen-miss-posture"', 'id="gen-miss-rank"', 'id="gen-miss-sum"',
             'id="gen-miss-head"', 'id="gen-miss-cond"', 'id="gen-miss-evh"', 'id="gen-miss-ev"', 'id="gen-miss-big"', 'id="gen-miss-at"',
             'id="gen-advise-box"', 'id="gen-advise"', 'id="gen-advise-msg"', 'id="gen-to-cond"', 'id="gen-advice"']
    at = [d2.index(x) for x in order]
    assert at == sorted(at), order
    for word in ('id="gen-big-meta"', 'id="gen-keys"', 'id="gen-gallery"', 'id="gen-drops"', "ggrid", 'id="gen-no"', 'id="gen-mark"',
                 'id="gen-stop"', 'id="gen-sample-row"', 'id="gen-save-row"', 'aria-keyshortcuts="X"', ">끝<", 'id="gen-back"', 'id="gen-fwd"',
                 "판정 저장 ·",  # 조각 73
                 'id="gen-runbar"', 'id="gen-pick"', 'id="gen-where"', 'id="gen-count"', "gen-left", "옮기지 않음",
                 "= 사유", "새 사유"):  # 조각 78
        assert word not in index, word
    assert "gen-help" not in index and 'id="gen-look" class="look" hidden' in d2
    look = d2[d2.index('id="gen-look"'):d2.index('id="gen-judge"')]
    # 조각 73(번호 단추와 이전 · 다음 단추를 없애고 1/12처럼 숫자만 남겨, 번호를 적어 바로 가기):
    # [번호]/전체 한 묶음, 키 ←/→는 그대로. 판정 칸의 [승인 장 받기]는 [확대] 옆
    assert ('<span class="pager" role="group" aria-label="장 번호"><input id="gen-pos" inputmode="numeric" autocomplete="off" aria-label="장 번호" '
            'title="번호를 넣고 Enter · ←/→ 이전 · 다음"><span id="gen-total" class="meta"></span></span>') in look
    for gone in ('id="gen-prev"', 'id="gen-next"', 'id="gen-items"', 'class="cell'):
        assert gone not in index, gone
    tools = look[look.index('id="gen-tools"'):]
    assert tools.index('<span class="sp"></span>') < tools.index('class="pager"')  # 조각 78: 번호 칸도 오른쪽 끝으로
    # 조각 103: 고친 장에만 도구 줄 왼쪽에 [상자 되돌리기], 변 위에서는 크기 고치기 커서
    assert tools.index('<button type="button" class="btn sm" id="gen-box-undo" title="고친 상자를 자동 상자로" hidden>상자 되돌리기</button>') < tools.index('<span class="sp"></span>')
    assert all(f'#gen-big[data-grab="{k}"] {{ cursor: {k}-resize; }}' in read("main.css") for k in ("ew", "ns", "nwse", "nesw"))
    # 장 글은 그림 왼쪽 위 반투명 글(조각 78)
    assert '<div class="big"><canvas id="gen-big"></canvas><span id="gen-label"></span></div>' in look
    # 조각 82: 취소 탭 근거 장의 글도 그림 왼쪽 위, 같은 꼴 한 벌
    assert '<div class="big"><canvas id="gen-miss-big" hidden></canvas><span id="gen-miss-at"></span></div>' in d2
    css = read("main.css")
    assert "#gen-label, #gen-miss-at { position: absolute;" in css and "#gen-miss-big[hidden] + #gen-miss-at { position: static;" in css
    assert ">이대로<" not in index and "이대로 ${" not in read("gen.js")  # 같은 기능은 같은 이름: 실행 칸도 [N장 만들기]
    assert tools.index('id="gen-zoom"') < tools.index('<button type="button" class="btn" id="gen-zip" hidden>승인 장 받기</button>') < tools.index("</div>")
    assert ('<button type="button" class="optc" id="gen-zoom" aria-pressed="true" aria-keyshortcuts="Z" '  # 합성한 사람 쪽 확대가 기본
            'title="사람 쪽 확대 (Z) · 그림 위 휠: 확대 · 축소 · 끌기: 옮기기 · 두 번 누르기: 처음 크기">확대</button>') in look
    judge = d2[d2.index('id="gen-judge"'):d2.index('id="gen-miss"')]
    assert '<button type="button" class="btn pri" id="gen-ok" title="승인 (A)" aria-keyshortcuts="A">승인</button>' in judge
    assert '<input id="gen-new-reason" maxlength="40" placeholder="기타 사유" aria-label="기타 사유" title="사유를 넣고 Enter" autocomplete="off">' in judge
    assert judge.index('id="gen-reasons"') < judge.index('id="gen-new-reason"') < judge.index('id="gen-ok"')  # 거부 먼저 · 승인 뒤(조각 78)
    assert 'id="gen-count"' not in judge  # 진행 수 없음
    assert "gen-feedback" not in index + read("gen.js") and "의견" not in judge  # 조각 81
    assert "<textarea" not in judge  # 사유는 한 줄 칸(여러 줄 글 칸을 쓰지 않음)
    # 조각 81: 제목 '거부' 옆 연필 -> 대화 상자(docs/ui.md 꼴)
    assert ('<div class="row"><p id="gen-why" class="meta"></p><span class="sp"></span><button type="button" class="btn icb" id="gen-rl-edit"'
            ' aria-label="거부 사유 고치기" title="거부 사유 고치기"><svg class="i"><use href="#i-pencil"/></svg></button></div>') in judge
    dlg = index[index.index('<dialog id="gen-rl-dlg"'):]
    dlg = dlg[:dlg.index("</dialog>")]
    for word in ('aria-labelledby="gen-rl-h"', '<h3 id="gen-rl-h">거부 사유</h3>', 'id="gen-rl" class="stack" role="list"',
                 '<input id="gen-rl-new" maxlength="40" placeholder="사유 추가"', 'id="gen-rl-add"', '<p id="gen-rl-err" class="error" role="alert" hidden></p>',
                 '<span class="sp"></span><button type="button" class="btn" id="gen-rl-close">취소</button><button type="button" class="btn pri" id="gen-rl-save">저장</button>'):
        assert word in dlg, word
    assert "그만 · 조건 고치기" not in index + read("gen.js")  # 샘플 확인도 제목 '거부'(조각 81: 판정 대기와 같게)
    assert '<button type="button" class="optc" id="gen-end">완료</button>' in d2  # 조각 42
    assert '<div class="box gen-list" title="[ · ] 앞 · 뒤 실행">' in d2  # 위 [실행 ▾] 대신 목록, 키는 툴팁
    assert '<button type="button" class="btn sm pri" id="gen-continue" hidden>이어 하기</button><button type="button" class="btn sm bad" id="gen-cancel" hidden>취소</button>' in d2
    assert '<div class="stack miss-pane">' in d2  # 취소 탭 오른쪽 칸(조각 78: 틀 어긋남 쪽을 뚜렷이 가름)
    # 승인 장 받기 창(조각 29): 폴더 이름 한 칸 -> [받기] = 승인 장 묶음(zip)을 내 PC로
    assert '<button type="button" class="btn" id="gen-zip" hidden>승인 장 받기</button>' in d2
    get = d2[d2.index('<dialog id="gen-get" aria-labelledby="gen-get-h">'):]
    get = get[:get.index("</dialog>")]
    order = ['for="gen-get-name">이름', 'id="gen-get-name" maxlength="60"', 'id="gen-get-path" class="meta"',
             'id="gen-get-err" class="error" role="alert" hidden', '<a id="gen-get-dl" download hidden></a>',
             'id="gen-get-close">닫기', 'class="btn pri" id="gen-get-go">받기']
    at = [get.index(x) for x in order]
    assert at == sorted(at), order
    # 수정안(조각 26 · 42): 취소 탭에서 자세를 고르면, 조건 카드에는 없다
    assert '<button type="button" class="btn" id="gen-advise" hidden>수정안 만들기</button>' in d2
    assert '<a class="btn" id="gen-to-cond" href="#design/detect/cond" hidden>조건으로</a>' in d2
    assert "synth-advise" not in index and "synth-advice" not in index
    assert '<button type="button" class="optc" id="gen-quit">취소</button>' in d2
    assert '<button type="button" class="btn sm bad" id="gen-cancel" hidden>취소</button>' in d2
    assert "progress:indeterminate" in read("main.css")  # 값을 모르는 동안 움직이는 띠
    css = read("main.css")
    assert ".gen-main { display: flex;" in css and ".gen-right { flex: none; width: var(--judge);" in css  # 큰 그림 | 판정 칸(시안 C)
    assert "justify-content: flex-end;" in rule(".gen-main")  # 그림이 없는 실행(만드는 중 · 실패)에서도 판정 칸 · 목록은 오른쪽(조각 86)
    assert "width: var(--pane);" in rule("#design-2d .gen-right")  # 판정 칸 아래 실행 목록(조건 칸 샘플은 판정 칸 폭 그대로)
    assert "display: none;" in rule("#synth-stage .gen-list")  # 조건 칸 샘플에는 실행 목록 없음
    assert "gen-side" not in d2 and "gen-runbar" not in css and "gen-where" not in css and "gen-count" not in css
    label = rule("#gen-label, #gen-miss-at")  # 그림 왼쪽 위 반투명 글(판정 보기 · 취소 탭 근거 장이 같이 씀, 조각 82): 누르기 · 휠은 그림이 받음, 빈 띠(--cx · --cy)는 건너뜀
    for word in ("position: absolute;", "var(--cx", "var(--cy", "background: #000b; color: #fff;", "pointer-events: none;"):
        assert word in label, word
    assert "position: relative;" in rule(".big")
    assert "background: var(--card2);" in rule(".miss-pane") and "border: 1px solid var(--line);" in rule(".miss-pane")  # 칸 안 칸(docs/ui.md)
    for word in ("#gen-keys", "gcard", "ggrid", ".gtbl", ".tscroll", ".vplay"):
        assert word not in css, word
    assert "cursor: zoom-in;" in re.search(r"#gen-big \{([^}]*)\}", css).group(1)


def test_design_pick_screen():
    """Design을 누르면 항목을 고르는 화면, 거기에 Yolo Detect 단추. 머리줄 Design도 그 화면으로:
    메뉴 Design · 머리줄 Design · 구조의 [Design 열기] = #design(항목 버튼), 항목 안에서만 머리줄 이름이 링크"""
    index, shell, css, arch = (read(f) for f in ("index.html", "shell.js", "main.css", "arch.js"))
    scr = index[index.index('<section id="scr-design"'):index.index('<section id="synth">')]
    assert ('<nav id="design-pick" aria-label="Design 항목" hidden><a href="#design/detect"><svg class="i"><use href="#i-target"/></svg>'
            '<b>Yolo Detect</b></a><button type="button" disabled><svg class="i"><use href="#i-image"/></svg><b>Image</b></button>'
            '<button type="button" disabled><svg class="i"><use href="#i-video"/></svg><b>Video</b></button></nav>') in scr
    assert '<symbol id="i-image"' in index and '<symbol id="i-video"' in index
    assert "#design-pick :is(a, button) { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; width: min(180px, 40vw); height: 140px;" in css
    assert "#design-pick button:disabled { opacity: .45; cursor: not-allowed; }" in css
    assert 'design: "#design",' in arch and '"#design/detect",' not in arch
    for line in ('$("design-pick").hidden = Boolean(r.step);', '$("synth").hidden = !synth;', '$("design-2d").hidden = synth || start || !r.step;',
                 '$("synth").dataset.step = r.step || "";',  # 고르는 화면에서는 3D 엔진 · 실행 칸을 깨우지 않는다
                 'if (r.step && !start && r.step !== "pose") showGen(r.step);', 'r.screen === "design" && r.step ? link("", NAME.design, "#design") : NAME[r.screen]'):
        assert line in shell, line
    assert "#design-pick[hidden] { display: none; }" in css
    assert "#design-pick { position: absolute; inset: 0; display: flex; flex-wrap: wrap; place-content: center; gap: 10px; }" in css


def test_synth_start_screen_and_leave_dialog():
    """화면을 벗어날 때 저장 · 저장 안 함 · 취소를 고르게:
    #design/detect = 자세 생성 화면(첫 칸 [새로 만들기] · 자세 그림), 자세 칸의 [목록]은 없앰. 저장 물음은 #synth 밖(숨은 칸 안의 dialog는 안 뜬다)"""
    index, shell = (read(f) for f in ("index.html", "shell.js"))
    scr = index[index.index('<section id="scr-design"'):index.index('id="scr-docs"')]
    start = scr[scr.index('<section id="design-start" aria-labelledby="synth-used-h" hidden>'):scr.index('<section id="synth">')]
    at = [start.index(x) for x in ('<h3 id="synth-used-h">자세 생성</h3>', 'id="synth-lists"', 'class="useds"', 'id="synth-new"', '<b>새로 만들기</b>', 'id="synth-used"')]
    assert at == sorted(at)
    inner = scr[scr.index('<section id="synth">'):scr.index('<section id="design-2d"')]
    out = scr[scr.index('<section id="design-2d"'):]
    assert ">목록</a>" not in inner and "쓴 자세" not in index  # [목록] 없음 and "synth-used-sort" not in index and 'id="synth-saved"' in inner
    ask = out[out.index('<dialog id="synth-leave"'):]
    assert "작업하던 자세를 저장할까요?" in ask and 'id="synth-leave-err"' in ask
    assert re.findall(r'<button type="submit" class="[^"]+" value="(\w*)">(.+?)</button>', ask) == [("", "취소"), ("drop", "저장 안 함"), ("save", "저장")]
    for line in ('const synth = r.step === "pose" || r.step === "cond", start = r.step === "start";', '$("design-start").hidden = !start;',
                 'if (synth || start) $("synth").dispatchEvent(new Event("show"));'):
        assert line in shell, line
    assert "show();  // 입력창" not in shell  # Ctrl+K도 주소만 바꿔 저장 물음이 막을 수 있게



def test_pose_move_ui():
    """조각 59:
    제목 줄 오른쪽 [선택], 분류 줄과 카드 사이 고르기 줄(장 수 · 옮길 목록 · [옮기기] · [취소]), 고르는 동안 카드 체크 · 기능 단추 숨김"""
    index, css = read("index.html"), read("main.css")
    start = index[index.index('<section id="design-start"'):index.index('<section id="synth">')]
    head = start[start.index('<h3 id="synth-used-h">'):start.index('id="synth-lists"')]
    assert '<button type="button" class="btn sm" id="synth-pick">선택</button></div>' in head
    bar = start[start.index('<div class="row" id="synth-pickbar" hidden>'):start.index('class="useds"')]
    assert start.index('id="synth-groups"') < start.index('id="synth-pickbar"')
    at = [bar.index(x) for x in ('id="synth-pick-n"', '<select id="synth-pick-to" aria-label="옮길 목록">', 'id="synth-pick-go">옮기기<', 'id="synth-pick-x">취소<')]
    assert at == sorted(at)
    for line in ("#synth-pick { margin-left: auto; }", "#design-start.picking .used > .row { visibility: hidden; }",
                 '#design-start.picking .used.sel .pose::after { content: "✓";'):
        assert line in css, line
    assert '"/api/synth/used/move"' in read("synth.js")


def test_pose_start_layout():
    """조각 32(새 목록에서도 [새로 만들기]가 작아지지 않게 · 카드의 시간은 빼고
    아래에 기능 단추만 · 위 고르기 탭 왼쪽에 '목록 >'): 위에 고정, [새로 만들기]는 카드 크기, [최근]은 칸 수 x 2줄, 카드 아래는 단추만"""
    css = read("main.css")
    phone = phone_css()
    # 위치: 가운데 맞춤(margin: auto)이면 카드 수에 따라 움직임 -> 위에서 11vh로 고정, 폰은 위에 붙임
    assert "#design-start { display: flex; flex-direction: column; gap: 10px; width: min(1200px, 100%); min-height: 0; margin: 11vh auto 0; }" in css
    assert "  #design-start { margin-top: 0; }" in css[css.index("/* 폰 */"):]
    assert "#design-start .useds { grid-template-columns: repeat(auto-fill, minmax(min(160px, 47%), 1fr)); }" in css
    # [최근] 두 줄 + [더보기](조각 33): 칸 수는 synth.js가 그리드에서 읽어 숨김(CSS 칸 수 규칙 없음)
    assert "#design-start.recent" not in css and ".used[hidden] { display: none; }" in css
    index = read("index.html")
    start = index[index.index('<section id="design-start"'):index.index('<section id="synth">')]
    assert start.index('id="synth-lists"') < start.index('<div class="row" id="synth-groups" role="group" aria-label="분류" hidden></div>') < start.index('class="useds"')
    assert start.index('</div>\n          </div>') < start.index('<button type="button" class="btn sm" id="synth-more" hidden>더보기</button>')
    # 분류 줄(조각 51): 목록 칩(테두리 · 배경) 아래 단계 = 글자 탭, 고른 것만 밑줄
    tab = css[css.index("#synth-groups .optc {"):]
    assert "border: 0; border-bottom: 2px solid transparent;" in tab[:tab.index("}")] and "background: none;" in tab[:tab.index("}")]
    assert '#synth-groups .optc[aria-pressed="true"] { background: none; color: var(--tx); font-weight: 600; border-bottom-color: var(--a); }' in css
    assert '<symbol id="i-cog"' in index and 'tool("목록 설정", "cog",' in read("synth.js")  # 톱니(조각 54, 작업 메뉴의 i-gear와 다른 톱니 모양)
    assert "#synth-lists .sact-btn { width: var(--h-sm); align-self: stretch; }" in css  # [+] · 톱니 · 이름 칸 옆 [지우기]도 칩 높이(조각 54)
    # 자세 이름 · 분류(조각 33): 자세 칸 제목 줄 아래 한 줄
    pose = index[index.index('<div class="row"><h3>자세</h3>'):index.index('id="synth-posture"')]
    assert '<div class="row" id="synth-meta"><input id="synth-name" maxlength="40" placeholder="자세 이름" aria-label="자세 이름"><select id="synth-group" aria-label="분류"></select></div>' in pose
    assert ".pose .cap {" in css  # 카드 그림 위 이름
    assert '#synth-new::before { content: ""; padding-top: 75%; margin-right: -8px; }' in css  # 그림 4:3(CARD 240 x 180)
    assert "padding: calc(var(--h-xs) / 2 + 2px) 0;" in css[css.index("#synth-new {"):] and "#synth-new { padding-block: calc(var(--h) / 2 + 2px); }" in phone
    assert ".used > .row { gap: 0; flex-wrap: nowrap; padding: 2px 4px; }" in css and ".used .sact-btn { flex: 1; }" in css
    assert ".used .meta" not in css and ".used .sact-btn { min-height: var(--h); }" in phone


def test_design_yolo_detect_one_tab_steps():
    """조각 16 · 18(샘플과 조건을 한 칸으로): 머리줄
    단계 줄 자세 -> 조건 -> 판정(번호 · 영상 없음, 샘플 두 장은 조건의 왼쪽 그림 자리, 생성은 판정 목록). 조건은 자세와 같은
    틀(왼쪽 그림 · 오른쪽 카드, 넓으면 1 : 1), 미리보기 전이면 카드 대신 자세로 줄. 상태 칩 줄 · 까닭 글 없음"""
    index = read("index.html")
    start = index.index('<nav class="steps" id="detect-steps" aria-label="Yolo Detect 단계" hidden>')
    links = re.findall(r'<a href="(#design/detect(?:/\w+)?)" data-step="(\w+)">(.+?)</a>', index[start:index.index("</nav>", start)])
    assert links == [("#design/detect", "start", "목록"), ("#design/detect/pose", "pose", "자세"), ("#design/detect/cond", "cond", "조건"),
                     ("#design/detect/judge", "judge", "판정")]
    assert index.index("<header>") < start < index.index("</header>")  # 머리줄 Yolo Detect 탭 오른쪽(12-16 반응형)
    card = index[index.index('id="synth-card"'):index.index('class="cond-none')]
    assert '<a class="btn" href="#design/detect/pose">이전: 자세</a>' in card  # 칸 제목은 단계 줄이 대신(12-16 정리)
    assert '<button type="button" class="btn pri" id="synth-go" disabled>다음: 조건</button>' in index
    assert all(word in index for word in ('id="gen-none"', 'id="gen-reasons"')) and "synth-why" not in index
    css = read("main.css")
    assert "chips" not in css and "chips" not in index
    for rule in ('.cond-none, #synth[data-step="cond"] .d3only, #synth:not([data-step="cond"]) #synth-card { display: none; }',
                 '#synth[data-step="cond"] #synth-card[hidden] ~ .cond-none { display: block; }',
                 '.steps a[aria-current="step"] {'):
        assert rule in css, rule
    fit = fit_css()
    assert '#synth[data-step="cond"] #synth-body { grid-template-columns: minmax(0, 1fr) clamp(' in fit
    shell = read("shell.js")
    for line in ('$("synth").dataset.step = r.step || "";', 'document.addEventListener("detectstep", drawSteps);',
                 'a.ariaCurrent = a.dataset.step === now ? "step" : null;', "showGen(r.step);"):
        assert line in shell, line
    stage = index[index.index('<div id="synth-stage">'):index.index('<div id="synth-ctl"')]
    assert stage.index('id="synth-looks"') < stage.index('id="synth-box"')  # [미리보기] | 샘플 실행
    for rule in ('#synth:not([data-step="cond"]) :is(#synth-looks, #gen-view) { display: none; }',
                 '#synth[data-step="cond"][data-look="run"] #synth-box { display: none; }',
                 # 조각 53: 줄까지 한 상자(도트 작업판), 안은 테두리 · 바탕 없이
                 '#synth[data-step="cond"] #synth-stage { padding: 8px; border: 1px solid var(--line); border-radius: var(--r-lg); background: var(--dots); }',
                 '#synth[data-step="cond"] :is(#synth-box, #gen-view) { padding: 0; border: 0; border-radius: 0; background: none; }',
                 '#synth[data-step="cond"][data-look="run"] #synth-stage { background: var(--card); }'):
        assert rule in css, rule
    assert "background: var(--dots);" in css[css.index("#synth-box {"):]  # 자세 칸 그림 자리와 같은 바탕
    assert "drawBatches" not in shell and "t2d" not in shell + css and "video" not in shell


SHEET = '#synth[data-step="cond"]:has(#synth-sheet:not([hidden]))'


def test_layout_edges_and_fit():
    """정렬을 바로잡고, 스크롤이 필요 없는 화면의 스크롤을 없앰: 화면마다 다르던 폭 상한
    (규칙 · 기록 · Docs 980px, ② 조건 760px)을 없애 모든 화면의 좌우 끝을 머리줄과 맞추고, ① 자세 · ② 조건 · ⑤ 판정은 창 높이 안에
    들어가게 한다(1920 × 940 실측: ① 23px · ② 74px 넘침). 누를 수 있는 목록은 글이 길어도 칸 폭을 넘지 않는다(판정 장 목록 가로 17px).
    반응형으로, 어떤 해상도에서도 스크롤이 안 생기는 크기: PC 폭이면 Design 본문이 창 높이를 채우고
    그림은 남는 자리 안에서 그림 비율대로 최대(큰 화면이면 커짐)"""
    index = read("index.html")
    css = read("main.css")
    # 공통 본문 여백 · 폭 상한은 test_ui_shell.py test_view_edges
    # 자세 · 조건: 머리줄 높이를 빼는 고정 값 · 최소 300px 같은 숫자 없이 창 높이를 채운다. 조절 칸 안 스크롤 없음(조각 18)
    fit = fit_css()
    assert "@media (min-width: 761px) {" in fit
    for line in (".s-design #view { display: flex; flex-direction: column;", "container-type: size;",
                 "#synth-canvas { width: min(100cqw, 100cqh * var(--ar, 16 / 9)); }", ".pane > .pfoot { margin-top: auto; }"):
        assert line in fit, line
    assert "100dvh -" not in css and "max(300px" not in css and "72vh" not in css
    assert not re.search(r"#synth-pane[^{]*\{[^}]*overflow", css)
    # ② 조건: 왼쪽은 그림만, 오른쪽 조건 칸 = 몸 방향(각도 칸 · 초기화 아이콘 · 늘 펼친 방향판) · 생성 조건 · 프롬프트 + 맨 아래
    # [이전: 자세] · [시작](장 수 줄은 조각 80에서 뺌). 줄 제목은 모두 같은 제목 칸(.rt)
    card = index[index.index('id="synth-card"'):index.index('class="cond-none')]
    order = ['<div class="box pane cond-pane">', '<section aria-label="몸 방향">', 'id="synth-head-new"', 'id="synth-heads-reset"',
             '<div id="synth-dial">', 'id="synth-ring"', 'id="synth-heads"', 'id="synth-ghost"',
             '<section aria-label="생성 조건">', 'id="synth-cond"', '<section class="grow" aria-label="프롬프트">', 'id="synth-prompt"',
             '<div class="pfoot stack">',
             'href="#design/detect/pose">이전: 자세</a>', 'id="synth-start"', 'id="synth-bar"', 'id="synth-batch-msg"',
             'id="synth-sheet-box"']
    at = [card.index(x) for x in order]
    assert at == sorted(at), order
    # 조각 37: 제목 · 각도 칸 · 초기화 아이콘, 방향판은 늘 펼침
    assert ('<span class="rt">몸 방향</span><input id="synth-head-new" inputmode="numeric" maxlength="4" placeholder="각도 추가" autocomplete="off"'
            ' aria-label="각도 추가"><button type="button" class="btn icb" id="synth-heads-reset" aria-label="몸 방향 초기화" title="초기화">'
            '<svg class="i"><use href="#i-refresh"/></svg></button></div></div>') in card
    for gone in ("synth-heads-base", "synth-heads-more", "openDial"):
        assert gone not in index + css + read("synth.js"), gone
    assert '<span class="rt">몸 방향' in card
    assert "<h2>" not in card
    ask = index[index.index('<dialog id="synth-heads-dlg"'):]
    ask = ask[:ask.index("</dialog>")]
    assert "추가하거나 고친 각도를 지우고 기본으로 초기화할까요?" in ask and '<form method="dialog"' in ask
    assert re.search(r'<button type="submit" class="btn" value="">취소</button><button type="submit" class="btn pri" value="ok">초기화</button>', ask)
    # 조각 80: 아래쪽은 [이전: 자세] · [시작] · 진행만, 장 수는 시작 단추 툴팁
    foot = card[card.index('<div class="pfoot stack">'):]
    assert "장 수" not in card and "synth-plan" not in index + css + read("synth.js")
    assert "synth-time" not in index and "시간</span>" not in card
    assert "금지" not in index and "synth-ok" not in index and "synth-ban" not in index
    assert '<span class="sp"></span><button type="button" class="btn pri" id="synth-start" disabled>' in foot
    synth = read("synth.js")
    for word in ("학습 큐", "GPU 0",
                 "최악", "3D 약", "× 자세", "보기 ${"):  # 없앤 글
        assert word not in synth, word
    assert "#synth-card .pfoot" not in css  # 줄 제목 있는 줄이 없어 그 줄 높이 규칙도 뺌
    # 프롬프트가 남는 높이를 채움(조각 80: 아래 남는 자리는 프롬프트 칸으로): 절 · 칩 칸 · 줄이 늘고 글 칸이 줄 높이대로
    assert "#synth-card .grow, #synth-card .grow > .opts { flex: 1; }" in fit and "#synth-card .grow .row { align-items: stretch; }" in fit
    assert "#synth-prompt { height:" not in css
    # [미리보기] 칩 오른쪽 빈자리(조각 80): 빈 시각 칸 앞 틈 8px -> 빈 칸은 숨김
    assert ".pick .tm:empty { display: none; }" in css
    assert '#synth[data-step="cond"] :is(#synth-ctl, #synth-card) { display: contents; }' in fit  # PC: 왼쪽 그림, 오른쪽 조건 칸
    assert "3fr" not in css and ".cond-l" not in css and ".cond-r" not in css
    assert "display: flex; flex-direction: column;" in rule(".cond-pane")
    for line in ('#synth[data-step="cond"] :is(.cond-pane, .cond-none) { grid-area: 1 / 2; }',
                 '#synth[data-step="cond"] .cond-pane { overflow-y: auto; }',  # 낮은 창: 조건 목록만 스크롤
                 '#synth[data-step="cond"] .cond-pane > .pfoot { position: sticky; bottom: -2px; background: var(--card); padding-block: clamp(',  # 장 수 · 단추 줄은 늘 보임
                 '#scr-design :is(select, input:not([type="range"], [type="checkbox"], [type="file"])) { padding-block: 0; }',  # 숫자 칸도 칸 높이(--ctl)대로(1366 × 657 실측 37px)
                 SHEET + " #synth-stage { display: none; }", SHEET + " #synth-sheet-box { grid-area: 1 / 1; }",  # 확인 시트가 뜨면 그림 자리를 시트가 씀
                 "#synth-card .optc { padding: 0 clamp(",  # 좁은 창: 칩 여백을 줄여 칩 줄 수를 그대로(1024 × 600 실측 32px 넘침)
                 "#synth-dial { height: clamp("):  # 방향판 높이는 창 높이를 따라(낮은 창에서도 칸 스크롤 없이)
        assert line in fit, line
    assert "#synth-dial .mk.mine { z-index: 0; }" in css and "--mw" not in css  # 겹친 표: 기본 각이 더한 각 위, 가리킨 표가 맨 위(크기는 하나)
    assert "display: contents;" in rule("#synth-heads")  # 각도 표는 방향판 기준 자리(고리를 덮는 상자가 없어야 고리가 눌린다)
    assert "#synth-dial[hidden]" not in css and ".xn" not in css
    assert "touch-action: none;" in rule("#synth-dial .mk > button:first-child")  # 폰에서 표를 끌 때 화면이 굴러가지 않게
    assert "#synth-ctl .box" not in css and "display: flex;" in rule("#synth-pane")  # id + 클래스 규칙이 카드 격자를 덮던 것(12-16 실측)
    assert "grid3" not in css + index and ".hn" not in css  # 조건 칸은 칩 줄뿐(조각 18)
    # 실행 칸: 넓으면 왼쪽 실행 목록, 오른쪽 작업 칸(진행 · 판정 보기 · 판정 줄), 좁으면 한 줄
    d2 = index[index.index('id="design-2d"'):index.index('id="scr-docs"')]
    assert d2.index('id="gen-view"') < d2.index('id="gen-look"') < d2.index('class="gen-right"') < d2.index('id="gen-judge"') < d2.index('id="gen-runs"')
    assert "grid-template-columns: minmax(0, 1fr);" in rule("#gen-cols")  # 목록은 작업 칸 오른쪽(조각 78)
    assert "grid-template-columns: var(--pane) minmax(0, 1fr);" in rule(".gen-cols")  # 작업 화면은 왼쪽 목록 그대로
    phone = phone_css()
    assert ".gen-main { flex-direction: column; }" in phone and ".gen-right { width: auto; }" in phone  # 폰: 판정 칸 · 목록이 큰 그림 아래
    assert ".gen-cols { grid-template-columns: minmax(0, 1fr); gap: 8px; }" in phone  # 폰만 한 줄(작업 화면)
    assert "#gen-big { height: 100%; }" in fit  # 큰 그림은 남는 높이 전부(object-fit: contain, gen.js frac가 빈 띠를 뺌)


def test_design_review_fixes():
    """조각 16 보완: 진행 막대 이름, 생성 배경 크기 칸,
    1101px 이상 왼쪽 칸(실행 목록 · 판정) 붙박이, 폰 실행 목록 줄 · 머리줄 탭 44px, 장 목록 초점 테두리 안쪽, 단계가 바뀌면 본문 맨 위"""
    index = read("index.html")
    for bar in ("synth-bar", "gen-bar"):
        assert re.search(rf'<progress id="{bar}" [^>]*aria-label="[^"]+"', index), bar
    assert re.search(r'<h3 id="synth-bg-h">배경 고르기</h3>\s*<span id="synth-bg-size" class="meta"></span>', index)  # 고르는 창 제목 옆
    css = read("main.css")
    fit = fit_css()
    assert re.search(r"\.gen-list \{[^}]*overflow-y: auto;", fit)  # 실행 목록이 길면 목록만 스크롤(12-16 반응형: 붙박이 대신 창 높이)
    assert ".gen-right { box-sizing: content-box; padding: 4px; margin: -4px; }" in fit  # 조각 102: 스크롤 칸이 초점 테두리(2px + 띄움 2px) 양옆을 자르지 않게, 폭 · 자리는 그대로
    assert '#synth[data-step="cond"] #synth-stage { padding: 16px; }' in fit and '#synth-stage { padding: 16px; }' not in phone_css()  # 조각 102: 왼쪽 상자 안 여백 = 오른쪽 칸(.box) 16px, 폰은 8px 그대로
    phone = phone_css()
    assert ".pick, header .tabs a, header .steps a { min-height: var(--h-lg); }" in phone  # 앞 규칙(.pick 40px · 머리줄 32px)이 이기던 것
    assert ".gen-list { scrollbar-width: none; }" in css  # 막대 없이 스크롤(조각 36. 장 번호 띠는 조각 73에서 뺌)
    assert ".gen-list::-webkit-scrollbar { display: none; }" in css
    assert "textarea { resize: none; }" in css and "resize: vertical" not in css  # 글 칸 크기 손잡이 없음(조각 36)
    shell = read("shell.js")
    assert "if (screen !== prev.screen || r.step !== prev.step) view.scrollTop = 0;" in shell


def test_design_ids_and_modules():
    """Design 모듈 의존(synth.js -> jobs · pose · gen, gen.js -> jobs) · 미리보기 기다림, 있어야 할 칸과 지운 칸 · 단계 번호"""
    assert imports("synth.js") == ['"/static/jobs.js"', '"/static/pose.js"', '"/static/gen.js"']
    assert imports("gen.js") == ['"/static/jobs.js"']  # 판정 칸(조각 10)
    # 미리보기 · 끌기 기다림 > 서버가 기다리는 엔진 첫 기동 + 한 번(짧으면 첫 그림이 늘 끊긴다)
    assert int(re.search(r"const WAIT = (\d+);", read("synth.js"))[1]) > (synth_py.START_S + synth_py.PREVIEW_S) * 1000
    index = read("index.html")
    for word in ('id="synth"', 'id="synth-canvas"', 'id="synth-heads"', 'id="detect-steps"', 'id="synth-bg-dlg"'):  # 조각 15 · 16 · 18
        assert word in index, word
    for word in ('id="synth-count"', 'id="synth-all"', 'id="synth-dirs"',  # 장 수 칸 · 방향 칩 대신 경우 수 K · 몸 방향 빼기
                 'id="synth-close"', 'id="design-batch"', 'id="batch-list"',  # 조각 16
                 'id="synth-pose', 'id="synth-scale"', 'id="synth-b-', 'id="synth-pitch-v"', 'id="synth-heads-n"',  # 조각 18(초기화 아이콘은 조각 37에서 다시)
                 'id="synth-heads-x"', 'id="synth-plan-f"', 'id="synth-sheet-in"', "cond-in",  # 프롬프트는 오른쪽 칸
                 'href="#design/3d"', 'href="#design/batch"', 'href="#design/2d"', 'href="#design/video"', "card-side", "batch-none",
                 # 조각 18: [받기] · 그림 위 값 · 시드 · 배경 고르기 칸(대화 상자로) · 영상 칸 · 판정 비교 · 실행 머리줄 · 본 장 승인/거부
                 'id="synth-dl"', 'id="synth-hud"', 'id="synth-seed"', 'id="synth-bg"', 'id="design-video"', 'id="vid-', "gen-cmp",
                 'id="gen-key"', 'id="gen-cross"', 'id="gen-table"', 'id="gen-head"', 'id="gen-bulk"', 'id="gen-seen-ok"',
                 'href="#design/detect/video"', 'href="#design/detect/run"'):
        assert word not in index, word
    assert not re.search("[\u2460-\u2473]", index + read("arch.js"))  # 조각 18: 단계 번호(① ~ ⑥) 없음


def test_synth_slider_touch():
    """조각 61: 터치 화면에서
    자세 막대는 손잡이만 잡힌다(막대 위를 쓸면 화면이 넘어감). 손잡이는 22px, 채움 · 0도 금은 손잡이 폭(--tw)을 따른다"""
    css = read("main.css")
    touch = re.search(r"@media \(pointer: coarse\) \{(.*?)\n\}", css, re.S)[1]
    for want in ('#synth .slide input[type="range"] { --tw: 22px; pointer-events: none; }',
                 '#synth .slide input[type="range"]::-webkit-slider-thumb { pointer-events: auto; }',
                 '#synth .slide input[type="range"]::-moz-range-thumb { pointer-events: auto; }'):
        assert want in touch, want
    assert "--tw: 14px;" in css and "calc(var(--tw) / 2 + var(--v, 0) * (100% - var(--tw)))" in css
    assert "width: var(--tw); height: var(--tw); margin-top: calc((4px - var(--tw)) / 2);" in css
    assert "#synth .slide input.zero { background-position: calc(var(--tw) / 2 - 1px) center; }" in css
    assert "100% - 14px" not in css and "margin-top: -5px" not in css
