"""Chat 화면 정적 시험"""
from static_text import phone_css, read, rule


def test_chat_body_one_step_smaller():
    """글씨 한 단계 작게: Chat 본문 · 말풍선 · 입력칸 · 도구 카드는
    --fs-4(PC 13 · 폰 14px), 답 줄 간격 1.6, 답 속 제목은 --fs-3 · --fs-4. 다른 화면의 기본 글씨(body --fs-3)는 그대로"""
    css = read("main.css")
    assert "font-size: var(--fs-4);" in rule(".claude") and "line-height: 1.6;" in rule(".claude")
    assert "font-size: var(--fs-4);" in rule(".user")
    assert "font-size: var(--fs-4);" in rule("#text, .stext")
    assert "font-size: var(--fs-4);" in rule(".card")
    assert "font-size: var(--fs-3);" in rule(".claude h3") and "font-size: var(--fs-4);" in rule(".claude h4")
    assert "font: var(--fs-3)/1.5 var(--font);" in rule("html, body")


def test_chat_head_groups_session_controls():
    """세션 탭 줄(#chat-tabs) · 얇은 대화 머리줄(#head: 이름 · 설정 ··· 팝오버) · 중앙 빈 화면 · 수직 분리된 메인 입력 카드(#chat-stage > #dock):
    클로드/안티그래비티 스타일 '+' 메뉴(파일 첨부 Ctrl+U · 슬래시 · 권한 모드 · 작업 폴더), 통합 모델·Effort 팝오버 · Zinc 팔레트"""
    index = read("index.html")
    chat = index[index.index('id="chat"'):index.index('id="scr-jobs"')]
    for sym in ('id="new"',):
        assert sym not in index
    for sym in ('id="i-pin"', 'id="i-more"', 'id="i-chev"', 'id="i-clip"', 'id="i-check"',
                'id="i-copy"', 'id="i-pencil"', 'id="i-star"', 'id="i-archive"', 'id="i-trash"',
                'id="i-prune"', 'id="i-card"'):
        assert sym in index, sym
    for gone in ('id="pin-ico"', 'id="more-ico"', 'id="copy-ico"', 'id="set-name"', 'id="set-save"', 'id="set-billing"', 'id="set-form"'):
        assert gone not in index, gone
    assert chat.index('id="pane-main"') < chat.index('id="chat-tabs"') < chat.index('id="head"') < chat.index('id="chat-stage"') < chat.index('id="log"') < chat.index('id="dock"')
    head = chat[chat.index('id="head"'):chat.index('id="chat-stage"')]
    assert 'id="head-more"' in head and 'id="settings"' not in head
    for word in ('id="sessions"', 'id="settings"', 'id="ren-act"', 'id="pin-act"', 'id="archive"', 'id="del-act"',
                 'id="settings-sep"', 'id="prune-open"', 'id="bill-open"', 'id="act-modal"', 'id="amodal-title"',
                 'id="amodal-list"', 'id="amodal-ok"'):
        assert word in chat, word
    dock = chat[chat.index('id="dock"'):chat.index('id="settings"')]
    assert 'id="sessions"' not in dock and 'id="settings"' not in dock and "toLine" not in index
    for word in ('id="composer"', 'id="attach-list"', 'id="attach-input"', 'id="chat-bar"',
                 'id="ctl-engine"', 'id="ctl-model"', 'id="ctl-effort"', 'id="ctl-mode"', 'id="ctl-dir"',
                 'id="plus-btn"', 'id="pop-plus"', 'id="attach-btn"', 'id="slash-btn"', 'id="pop-mode-seg"',
                 'id="pill-model"', 'id="pop-model"', 'id="pop-eng-seg"', 'id="pop-model-list"', 'id="pop-effort-seg"'):
        assert word in dock, word
    assert dock.index('id="composer"') < dock.index('id="attach-list"') < dock.index('id="text"') < dock.index('id="chat-bar"')
    css = read("main.css")
    for tok in ("background: var(--tx); color: var(--bg);", ".cstage", ".cbox", ".mpill", ".mpop-plus", ".mpop-model", ".meff", ".att", ".slash-list",
                ".smorebtn", ".head-more", "#settings.popbox", "#settings.popbox.is-archived", "width: 204px;",
                ".sact-row", ".sact-btn.bad:hover:not(:disabled)", ".smenu-item", ".sren-inp",
                ".amodal", ".amodal-list", ".abill-btn", ".day-sep", ".mfoot", ".copy-btn"):
        assert tok in css, tok
    assert "toLine" not in css and ".pinbtn" not in css
    phone = phone_css()
    assert ".head-more { display: inline-flex; }" in phone
    assert ".cmeta { order: 9; flex-basis: 100%; }" in phone  # 폰: 모델 줄은 고르기 줄 아래
    js = read("main.js")
    assert "${v.model} · ${v.mode}" not in js and "usageText(" not in js
    for word in ('from "/static/model.js";', "turnLabel", "dateKey", "dateLabel", "timeLabel", "copyText",
                 "openActionModal", "deleteSession", "/delete",
                 "commitsessionname", "renamesession", "filterSlash", "ctl-effort", "/attachments?name="):
        assert word in js, word


def test_chat_tabs_draft_and_pinning():
    """조각 19: 사이드바 + 새 세션 · SVG 더보기(...) 설정 단추(opensettings) · 인라인 이름 변경(renamesession), 상단 열린 탭(#chat-tabs), #chat은 항상 새 세션 초안,
    agy/claude 이중 에이전트 제어, 슬래시 전체 목록 · 바깥 클릭/Escape 닫기 및 tool 중복 카드 방지"""
    index = read("index.html")
    slist = index[index.index('class="slist"'):index.index('class="cmain"')]
    assert 'class="btn sm snew" href="#chat"' in slist and '<span>새 세션</span>' in slist
    assert '<nav id="chat-tabs" class="ctabs" aria-label="열린 세션 탭"></nav>' in index
    assert '<option value="agy">Antigravity</option>' in index
    shell = read("shell.js")
    for word in ("sortSessions", "smorebtn", "opensettings", 'icon("more")', "renamesession", "commitsessionname", "sren-inp"):
        assert word in shell, word
    for gone in ("📌", "pinbtn", "pin-ico", "pinsession"):
        assert gone not in shell, gone
    js = read("main.js")
    for word in ('"agent_dash.chat_tabs"', '"__new__"', "if (ctx.cards.has(v.id)) return;",
                 "agy login --no-browser", "Antigravity에 요청", "agy_login",
                 "#slash, #slash-btn, #text", "filterSlash("):
        assert word in js, word
    assert "list.sessions[0]" not in js and ".slice(0, 8)" not in js


def test_chat_split_view():
    """대화 화면 분할(Split View): VS Code/Antigravity 방식 이진 분할 트리 · 상단 드롭다운 제거 · 각 창 '+' 및 모델/노력/모드 선택"""
    index = read("index.html")
    js = read("main.js")
    shell = read("shell.js")
    css = read("main.css")
    for tok in ('id="chat-panes"', 'id="drop-preview"', 'id="drag-ghost"', 'id="pop-refresh"',
                'id="i-send"', 'id="i-plus"', 'id="i-clip"', 'id="i-refresh"'):
        assert tok in index, tok
    for tok in ('id="send-ico"', 'id="plus-ico"', 'id="clip-ico"', 'id="split-ico"', 'id="i-split"', 'id="swap-ico"', 'id="i-swap"', 'id="x-ico"',
                '>기본</option>', "권한 모드 (Claude)", "실행 모드 (Antigravity)"):
        assert tok not in index, tok
    for tok in ('"agent_dash.chat_split"', '"sessiondragstart"', "MAX_PANES",
                "splitLeafInTree", "removeLeafInTree", "renderLayout", "beginDrag", "closeSplit",
                "renderPaneTabBar", "findTabBarDrop", "promoteSplitToMain", "swapLeavesInTree", "tabsEl",
                "findSplitHoldingSession", "findPaneHoldingSession", "pingPane", "openPaneSids",
                "modelPillLabel", "renderModelPop", "syncSplitControls", "stitle", "positionPop", "composedPath",
                "refreshModelsCatalog"):
        assert tok in js, tok
    for tok in ('"split-btn"', '"splitsession"', "split-sel", "drawSplitList", "swapBtn", "closeBtn",
                "권한 모드 (Claude)", "실행 모드 (Antigravity)"):
        assert tok not in js, tok
    head_fn = js[js.index("function drawHead()"):js.index("function drawSplitHead(")]
    assert "shortModel" not in head_fn and "engineLabel" not in head_fn and "modeLabel" not in head_fn
    for tok in ('"sessiondragstart"', "a.draggable = false", "is-open", "is-active"):
        assert tok in shell, tok
    for tok in ("splitbtn", '"splitsession"', '"split-ico"', "shortModel", "engineLabel", "sopen-tag"):
        assert tok not in shell, tok
    for tok in (".sp-group", ".sp-resizer", ".dprev", ".dghost", ".ctabs.drop-target", ".cpanes.is-split .ctabs",
                ".srow.is-active", ".cpanes.is-split .cpane", "panePing",
                ".stitle", ".mpill-t", ".mpill > *", ".slash-pop", ".mpop[hidden]",
                "width: 248px;", "height: 316px;", ".mtop", ".mref-btn"):
        assert tok in css, tok
    assert ".ctab-idx" not in css and ".sopen-tag" not in css
    assert "position: fixed;" in css[css.index(".mpop {"):css.index(".mpop[hidden]")]
    assert ".ctab-split" not in css and ".splitbtn" not in css and ".split-sel" not in css
    plus_pop = index[index.index('id="pop-plus"'):index.index('id="pill-model"')]
    model_pop = index[index.index('id="pop-model"'):index.index('id="mode-badge"')]
    assert 'id="pop-mode-seg"' not in plus_pop and 'id="pop-mode-seg"' in model_pop
    assert "grid-template-rows: minmax(0, 1fr);" in css[css.index("#chat {"):css.index(".slist {")]
    for text in (index, js, shell, css):
        assert "edot" not in text and "empty-eng" not in text


def test_interactive_prompt_cards():
    """선택 요청(AskUserQuestion) · 계획 실행 승인(ExitPlanMode) 대화형 카드가 메인 · 분할 창 공용으로 렌더링되고 안전하다"""
    js = read("main.js")
    css = read("main.css")
    for tok in ("ask(v, _seq, t)", "plan_exit(v, seq, t)", "sendPromptText", "focusPaneComposer",
                "lockPrompts", "syncPrompts", "onQuickSend", "onFocusInput", "ask-card", "plan-card",
                "선택 요청", "계획 실행 승인", "승인 · 자동 실행", "승인 · 편집 허용", "수정 요청"):
        assert tok in js, tok
    assert "!ctx.gated.has(d.id) && !ctx.prompts.has(d.id)" in js
    assert "if (ctx.prompts.has(v.id)) return;" in js
    for tok in (".prompt-card", ".ask-q", ".ask-opt", ".ask-opt.on", ".ask-input",
                ".plan-body", ".plan-acts", ".prompt-card.is-done"):
        assert tok in css, tok


def test_sidebar_click_replaces_active_tab():
    """왼쪽 목록 일반 클릭은 현재 활성 창의 활성 탭을 교체하고(새 세션 '+' 상태는 새 탭 추가), 이미 열린 세션이면 해당 탭으로 전환"""
    shell = read("shell.js")
    js = read("main.js")
    assert '"sessionpick"' in shell
    for tok in ("function openFromSidebar(", '"sessionpick"', "openTabs.splice(idx, 1, id)",
                "slot.tabs.splice(idx, 1, id)", "findPaneHoldingSession(id)"):
        assert tok in js, tok
