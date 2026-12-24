"""화면 틀 정적 시험: 머리줄 · 메뉴 · 한도 칩 · 알림 · Overview · 본문 여백, 여러 화면에 걸친 규칙(색 · 크기 · 아이콘)"""
import re

from static_text import STATIC, imports, read, rule


def test_nav_fold_before_paint():
    """접기 상태는 모듈(그린 뒤 실행)이 아니라 <head>의
    일반 스크립트 boot.js가 첫 그림 전에 <html class="mini">로 붙이고, CSS · 접기 단추도 그 자리를 본다"""
    index = read("index.html")
    head = index[:index.index("</head>")]
    assert '<script src="/static/boot.js"></script>' in head  # type=module · defer · async 없음(그리기 전에 실행)
    assert head.index("boot.js") < head.index('type="module"')
    boot = read("boot.js")
    shell = read("shell.js")
    key = re.search(r'FOLD_KEY = "([^"]+)"', shell).group(1)
    assert f'"{key}"' in boot and "document.documentElement.classList" in boot
    assert 'querySelector(".app").classList' not in shell and "document.documentElement.classList" in shell
    css = read("main.css")
    assert ".app.mini" not in css


def test_limit_chip_two_rows():
    """한도 칸 시안 B(리셋 글은 영어 Reset):
    칸 안에 5시간 · 주간 두 줄 막대 + 오른쪽 Reset 시각. 누르면 여는 창(창마다 줄)은 그대로"""
    index = read("index.html")
    pill = index[index.index('id="limit-pill"'):index.index("</button>", index.index('id="limit-pill"'))]
    assert 'id="limit-rows"' in pill and 'id="limit-reset"' in pill
    assert "limit-bar" not in index and "limit-pct" not in index
    shell = read("shell.js")
    assert 'el("small", "", "Reset")' in shell and "v.head" in shell
    css = read("main.css")
    assert "grid-template-columns: auto 56px auto;" in rule("#limit-rows")
    assert "display: contents;" in rule("#limit-rows .lim")
    # 글씨(한도 칸 · 창만): 공통 6단계의 가장 작은 단계(조각 23)
    for sel, size in (("#limit-rows", "var(--fs-6)"), ("#limit-reset", "var(--fs-6)")):
        assert f"font-size: {size};" in rule(sel), sel
    # 여는 창 시안 A:
    # 제목 줄 = Claude 마크 · Claude · 오른쪽 받은 시각(시:분), 창마다 한 줄 = 이름 · 막대 · % · 리셋(칸과 같은 시:분 · 월/일)
    assert '<symbol id="i-claude"' in index and 'icon("claude")' in shell
    assert 'el("b", "", "Claude")' in shell and "`받은 시각" not in shell  # 글자 없이 시:분만
    assert "color: #d97757;" in rule("#limit-pop .phead svg.i")
    assert "#limit-pop .lrow small" not in css and "ptitle" not in css
    # 아래로 따로 뜨지 않고 머리줄 위에 겹침
    # (있던 칩 자리를 덮는 꼴): 시안 A 상자(240px · 세로 줄) 그대로, 칩 자리만 덮고 알림 종은 남김:
    # 칩 묶음(.stat) 안 마지막 칸, 오른쪽 끝을 칩 묶음 오른쪽 끝에
    stat = index[index.index('<div class="stat">'):index.index('id="bell"')]
    assert 'id="limit-pop"' in stat
    assert "position: relative;" in rule(".stat") and "position: relative;" not in rule("header")
    pop = rule("#limit-pop")
    for word in ("top: -4px;", "right: 0;", "width: 240px;", "box-shadow"):
        assert word in pop, word
    assert "grid-template-columns: 46px minmax(0, 1fr) 32px 38px;" in rule("#limit-pop .lrow")
    assert "한도 닫기" not in shell and "lrows" not in shell and "top: 56px" not in css and "#limit-pop { left: 8px" not in css
    # 마우스는 올리면 열고 칩 묶음(열린 창 포함)을 벗어나면 닫음, 터치 · 키보드는 누르기
    assert '$("limit-pill").addEventListener("pointerenter", (e) => e.pointerType === "mouse" && setPop(true));' in shell
    assert '.addEventListener("pointerleave", (e) => e.pointerType === "mouse" && setPop(false));' in shell


def test_bell_dot_and_notif_tabs():
    """종은 가장 왼쪽, 상세 서랍은 가장 오른쪽:
    종은 숫자 대신 빨간 점(수는 aria-label), 서랍은 종류 탭 + 알약 줄(한 글자 표 · 카드 · [열기] 단추 없음)"""
    index = read("index.html")
    shell = read("shell.js")
    css = read("main.css")
    at = index.index('<aside id="notif"')
    drawer = index[at:index.index("</aside>", at)]
    assert 'id="notif-tabs"' in drawer and 'id="notif-n"' not in drawer and 'id="notif-read"' in drawer
    for gone in ("kindMark", "noticeItem", "newtag", '"ngrp"'):
        assert gone not in shell, gone
    assert ".kind {" not in css and ".ni {" not in css and ".ngrp {" not in css
    assert '$("bell-n").hidden = !m.fresh;' in shell and "bell-n\").textContent" not in shell
    assert "border-radius: 50%;" in rule("#bell .n") and "width: 7px;" in rule("#bell .n")
    assert "width: 360px;" in rule("#notif")
    assert "drawerModel(notices(ctx()), read, notifTab)" in shell


def test_header_tabs_and_foldable_nav():
    """메뉴 접기: Design 탭은 머리줄 이름(crumb)
    바로 뒤(조각 16: Yolo Detect 하나), 넓은 화면에서 메뉴를 아이콘 폭으로 접고(이름은 화면 읽기용으로 남김) 접힘은 브라우저에 기억"""
    index = read("index.html")
    head = index[index.index("<header>"):index.index("</header>")]
    assert head.index('id="crumb"') < head.index('<nav class="tabs" id="head-tabs" aria-label="Design 탭" hidden>'
                                                 '<a href="#design/detect" data-t="detect">Yolo Detect</a></nav>')
    # 좌 · 중 · 우 세 칸: 이름 | 단계 | 한도 · 알림
    order = [head.index(x) for x in ('<div class="hl">', 'id="crumb"', 'id="head-tabs"', '<nav class="steps" id="detect-steps" aria-label="Yolo Detect 단계" hidden>',
                                     '<div class="hr">', 'id="limit-pill"', 'id="bell"')]
    assert order == sorted(order)
    assert '<a class="nv a-design" href="#design" data-s="design">' in index
    assert index.count('aria-label="Design 탭"') == 1
    assert 'id="nav-fold"' in index[index.index('<nav id="nav"'):index.index("</nav>", index.index('<nav id="nav"'))]
    assert 'class="logo"' not in index
    css = read("main.css")
    assert ".logo" not in css
    assert "@media (min-width: 761px) {\n  .mini .app { grid-template-columns: 68px minmax(0, 1fr); }" in css
    assert ".mini .app .nv .t { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }" in css
    shell = read("shell.js")
    assert '$("head-tabs").hidden = $("detect-steps").hidden = !r.step;' in shell  # 항목 고르는 화면에서는 이름 · 단계 없음
    boot = read("boot.js")  # 기본은 접힘(저장값 "0"일 때만 펼침), 저장소를 못 읽어도 접힘
    assert 'localStorage.getItem("agent_dash_nav_mini") !== "0"' in boot
    assert 'classList.add("mini");' in boot
    # 머리줄 주간 한도: 탭이 보일 때만 10초마다 GET /api/limits(서버가 /usage를 깨움)
    poll = shell[shell.index("async function pollLimits()"):]
    assert poll.index('if (document.visibilityState !== "visible") return;') < poll.index('getJSON("/api/limits")')
    for line in ("LIMIT_MS = 10000", 'document.addEventListener("visibilitychange", pollLimits);',
                 "setInterval(pollLimits, LIMIT_MS);", "limitView(st.limits ?? st.list?.limits, "):
        assert line in shell, line


def palette(css: str, head: str) -> dict:
    """색 벌 하나의 값(조각 99): head = ':root {'(밝은 화면, 크기 값도 여기) 또는 ':root[data-theme="dark"] {'"""
    block = css[css.index(head):css.index("}", css.index(head))]
    return dict(re.findall(r"(--[\w-]+): ([^;]+);", block))


DARK = ':root[data-theme="dark"] {'


def test_one_palette():
    """색은 :root 값을 모든 화면 · 왼쪽 메뉴가 같이 쓰고,
    머리줄의 제목 · 한도 칸 · 종은 어느 화면에서나 같은 모양. 페이지 색은 메뉴 아이콘에만.
    조각 99: 색은 두 벌 = 밝은 화면(기본, 푸른 빛 바탕 +
    남색 메뉴) · 어두운 화면. 같은 이름을 두 벌이 다 정하고 화면마다 다시 정하지 않는다(왼쪽 메뉴만 제 글 · 선 색)"""
    css = read("main.css")
    light, dark = palette(css, ":root {"), palette(css, DARK)
    assert [light[k] for k in ("--bg", "--side", "--card", "--card2", "--code")] == ["#e6ecf6", "#24365e", "#ffffff", "#e6ecf5", "#eef2f9"]
    assert [dark[k] for k in ("--bg", "--side", "--card", "--card2", "--code")] == ["#0a0a0c", "#131316", "#1b1b20", "#24242a", "#0c0c0e"]
    assert 'color-scheme: light;\n}\n:root[data-theme="dark"] {' in css and "color-scheme: dark;\n}" in css[css.index(DARK):]
    color = {k for k, v in light.items() if re.match(r"#|rgba?\(|\d+, \d+, \d+$", v)}  # 색 값인 이름은 두 벌이 똑같이 가진다
    assert color == set(dark) and "--ink" in color and "--k4" in color, color ^ set(dark)
    nav = css[css.index("\n#nav {"):css.index("}", css.index("\n#nav {"))]  # 왼쪽 메뉴는 밝은 화면에서도 남색: 글 · 선 · 칩만 제 값
    scoped = set(re.findall(r"(--[\w-]+): var\(--nav-", nav))
    assert scoped == {"--tx", "--tx2", "--tx3", "--card2", "--line", "--line2"}
    for k in ("--bg", "--side", "--card", "--card2", "--elev", "--code", "--line", "--line2", "--tx", "--tx2", "--tx3", "--tx4", "--ink"):
        assert len(re.findall(rf"(?<![\w-]){k}:", css)) == 2 + (k in scoped or k == "--ink"), k  # 화면마다 다시 정하지 않음
    assert not re.search(r"\.s-\w+[^{}]*\{ --a:", css) and ".s-chat header" not in css and ".s-chat #bell" not in css
    for line in (".bc .cur { color: var(--tx); }", "header .icb { width: var(--h-sm); height: var(--h-sm); min-height: var(--h-sm); }"):  # 구조 제목의 상자 없음
        assert line in css, line
    for navy in ("#0b0f17", "#0e131e", "#131a26", "#192233", "#172034", "#101624", "#020617"):
        assert navy not in css, navy
    # 덧칠 · 글 회색은 값으로: 흰 덧칠 · Zinc 글색을 화면 규칙에 직접 쓰지 않는다(밝은 화면에서 안 보임)
    for f in ("main.css", "docs.css"):
        body = read(f).replace(css[:css.index("* { box-sizing")], "") if f == "main.css" else read(f)
        assert "rgba(255, 255, 255" not in body.replace(nav, ""), f
        assert not re.search(r"(?<![\w-])color: #(f4f4f5|e4e4e7|a1a1aa|71717a|52525b|fecaca);", body), f


def contrast(a: str, b: str) -> float:
    """WCAG 대비(#rrggbb 둘)"""
    def lum(h: str) -> float:
        r, g, bl = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        return sum(k * (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), (r, g, bl)))
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def test_light_contrast():
    """조각 101(밝은 화면 Docs 요약 칸의 글이 잘 읽히게): 밝은 벌의 글 회색 · 상태 색 · 강조색은 칸 · 칸 안 칸 ·
    화면 바탕 위에서 대비 하한을 지킨다(작은 보통 굵기 글이라 4.5 턱걸이로는 흐림). 칸 안 칸은 칸과 구분되는 만큼 진하다"""
    p = palette(read("main.css"), ":root {")
    for k, floor in (("--tx2", 9), ("--tx3", 6.5), ("--tx4", 4.5), ("--ok", 5), ("--warn", 5), ("--wait", 5), ("--bad", 5), ("--info", 5), ("--acc", 5.5)):
        for face in ("--card", "--card2", "--bg"):
            assert contrast(p[k], p[face]) >= floor, (k, face, round(contrast(p[k], p[face]), 2))
    assert contrast(p["--card"], p["--card2"]) >= 1.15 and contrast(p["--card2"], p["--elev"]) >= 1.15
    assert (p["--line"], p["--line2"]) == ("rgba(22, 34, 59, .18)", "rgba(22, 34, 59, .34)")


def test_css_vars_defined():
    """정하지 않은 변수를 쓰면 그 선언이 말없이 빠진다(대화 물음 칸 --r-md: 모서리가 각짐)"""
    js = "\n".join(p.read_text(encoding="utf-8") for p in STATIC.rglob("*.js"))
    for names in (("main.css", "docs.css"),):
        css = "\n".join(map(read, names))
        made = set(re.findall(r"(--[\w-]+)\s*:", css)) | set(re.findall(r'setProperty\("(--[\w-]+)"', js))
        assert not set(re.findall(r"var\((--[\w-]+)\)", css)) - made, names


def test_wait_color_is_not_warning():
    """승인 대기(사람 차례)는 경고와 다른 색(--wait): 밝은 화면의 경고색은 대비를 맞추면 갈색이라 상태 표시에는 쓰지 않는다.
    왼쪽 메뉴는 밝은 화면에서도 남색이라 제 상태 색을 두고(두 벌의 메뉴 바탕에서 대비 4.5 이상), 접은 메뉴의 테두리는 그 메뉴 아이콘 색"""
    main, docs = read("main.css"), read("docs.css")
    light, dark = palette(main, ":root {"), palette(main, DARK)
    assert light["--wait"] != light["--warn"] and dark["--wait"] != dark["--warn"]
    for line in (".pill.wait { color: var(--wait);", ".bdg.wait { border-color: var(--wait); color: var(--wait); }",
                 ".ic { box-shadow: 0 0 0 2px var(--a); }"):
        assert line in main, line
    for line in (".docs .lsec.wait { --dot: var(--wait); }", ".docs .sbar i.w { background: var(--wait); }", "gap: 8px; --now: var(--wait); }",
                 ".docs .ans .lab { flex: none; padding: 0 6px; font-size: var(--fs-4); color: var(--wait); }"):
        assert line in docs, line
    for f in ("jobs.js", "runs.js", "shell.js"):
        assert 'waiting: "wait"' in read(f), f
    nav = palette(main, "\n#nav {")
    for k in ("--ok", "--warn", "--wait", "--bad", "--info"):
        assert min(contrast(nav[k], p["--side"]) for p in (light, dark)) >= 4.5, k


def test_text_on_pictures():
    """그림 위 글처럼 바탕을 어둡게 고정한 글은 글색도 고정한다. 글색만 화면 색을 따라가면(--tx) 밝은 화면에서 어두운 바탕에 남색 글이 된다"""
    dark = r"background: (?:#000[0-9a-f]?|rgba\((?:0, 0, 0|9, 9, 11), [\d.]+\)|var\(--scrim\));"
    seen = []
    for f in ("main.css", "docs.css"):
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", read(f), flags=re.S)):
            if re.search(dark, body) and "color: " in body:
                assert not re.search(r"(?<![\w-])color: var\(", body), (f, sel.strip())
                seen.append(sel.strip())
    assert {".pose .cap", "#gen-label, #gen-miss-at", ".docs .stage > .no", ".docs .strip .no"} <= set(seen), seen


def test_theme_switch():
    """조각 99: 머리줄 알림 왼쪽 단추로 바꾸고 이 브라우저에 기억,
    첫 그림 전에 boot.js가 붙인다(인라인 스크립트 없음). 단추 그림은 밝은 화면 = 달 · 어두운 화면 = 해(CSS로만)"""
    index, css, shell, boot = read("index.html"), read("main.css"), read("shell.js"), read("boot.js")
    head = index[index.index('<div class="stat"'):index.index('id="notif"')] if '<div class="stat"' in index else index
    assert head.index('id="theme"') < head.index('id="bell"')
    for tok in ('id="theme" aria-label="어두운 화면" aria-pressed="false"', '<use href="#i-moon"/>', '<use href="#i-sun"/>', 'id="i-moon"', 'id="i-sun"'):
        assert tok in index, tok
    assert 'localStorage.getItem("agent_dash_theme") === "dark"' in boot and 'dataset.theme = "dark"' in boot
    assert 'const THEME_KEY = "agent_dash_theme";' in shell and '$("theme").addEventListener("click", () => setTheme(!dark()));' in shell
    assert '#theme .sun, [data-theme="dark"] #theme .moon { display: none; }' in css and '[data-theme="dark"] #theme .sun { display: block; }' in css
    assert index.index('src="/static/boot.js"') < index.index('src="/static/main.js"')


def test_size_tokens():
    """조각 23:
    글씨 · 칸 높이 · 둥글기 · 아이콘 크기는 :root 변수로만. 글씨는 6단계(20 · 16 · 14.5 · 13 · 12 · 11px)"""
    css = read("main.css")
    root = css[css.index(":root {"):css.index("}", css.index(":root {"))]
    tok = dict(re.findall(r"(--[\w-]+): ([^;]+);", root))
    assert [tok[f"--fs-{i}"] for i in range(1, 7)] == ["20px", "16px", "14.5px", "13px", "12px", "11px"]
    want = {"--head": "52px", "--h-lg": "44px", "--h": "36px", "--h-sm": "32px", "--h-xs": "28px", "--h-2xs": "24px",
            "--ic": "18px", "--ic-sm": "14px", "--r-lg": "14px", "--r": "10px", "--r-sm": "8px", "--r-xs": "6px", "--r-pill": "999px"}
    assert {k: tok.get(k) for k in want} == want
    # 크기가 짝으로 정해진 곳만 px: 방향판 표(칸 · 빼기 단추), 한도 막대 폭, 구조 그림 선 · 확대 수
    allow = {"#synth-dial .mk, #synth-ghost", "#synth-dial .mk .x", ".lim progress", "#limit-rows progress", ".ffl i", ".ffz output"}
    for path in STATIC.glob("*.css"):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            sel = " ".join(sel.split())
            if sel == ":root" or sel.startswith(".docs .wire"):  # 초안 장 틀(조각 49): 장을 줄여 그린 그림이라 글씨도 장 폭에 비례(cqw)
                continue
            for prop, val in re.findall(r"(?<![\w-])([a-z-]+):\s*([^;]+?)\s*(?:;|$)", body):
                where = (path.name, sel, prop, val)
                if prop == "font-size":
                    assert val in ("inherit", "0") or re.fullmatch(r"var\(--fs-[\w-]+\)", val), where
                elif prop == "font":
                    assert val == "inherit" or ("var(--fs-" in val and not re.search(r"\d(px|r?em)\b", val)), where
                elif prop.endswith("radius"):
                    assert all(re.fullmatch(r"var\(--r[\w-]*\)|0|50%|inherit", t) for t in val.split()), where
                elif prop in ("height", "min-height", "width", "min-width") and (m := re.fullmatch(r"(\d+(?:\.\d+)?)px", val)):
                    assert not 16 <= float(m[1]) < 60 or sel in allow, where  # 칸 높이 · 정사각 단추는 var(--h-*) · var(--head)
                if prop in ("width", "height") and re.search(r"(svg\.i| \.i)$", sel):
                    assert val.startswith("var(--ic"), where


def test_one_dialog():
    """조각 72: 브라우저 기본 창(confirm · alert · prompt) 없이
    확인은 jobs.js ask() 하나(<dialog id="ask">). 대화 상자는 바탕 · 테두리 · 모서리 · 가림막 한 벌(docs/ui.md)"""
    for path in STATIC.glob("*.js"):
        code = re.sub(r"(?m)^\s*//.*$", "", path.read_text(encoding="utf-8"))
        assert not re.search(r"(?<![\w.])(confirm|alert|prompt)\(", code), path.name
    index = read("index.html")
    box = index[index.index('<dialog id="ask"'):index.index("</dialog>", index.index('<dialog id="ask"'))]
    for tok in ('class="dlg-q"', 'id="ask-title"', 'id="ask-body"', 'method="dialog"', 'value="ok" id="ask-ok"'):
        assert tok in box, tok
    jobs = read("jobs.js")
    assert "export function ask(title, body" in jobs and ".textContent = title" in jobs and ".textContent = body" in jobs
    css = read("main.css")
    root = css[css.index(":root {"):css.index("}", css.index(":root {"))]
    assert "--scrim:" in root
    look = "background: var(--card); color: var(--tx); border: 1px solid var(--line2); border-radius: var(--r-lg);"
    assert look in rule("dialog, .amodal")
    assert "background: var(--scrim);" in rule("dialog::backdrop, .amodal-bg")
    assert "background" not in rule(".amodal") and "border-radius" not in rule(".amodal")


def test_one_fold():
    """조각 83: 접기 표시는 맨 앞 가는 선 꺾쇠 icon("chev") 하나
    (접힘 › · 펼침 ⌄). 브라우저 기본 세모는 전역 규칙으로 끄고 글자 세모(▾ · ▶ …)는 쓰지 않는다. 접는 머리 .lsh 는 공통 부품(docs/ui.md '접기')"""
    css, docs_css, index = read("main.css"), read("docs.css"), read("index.html")
    assert "list-style: none;" in rule("summary") and "display: none;" in rule("summary::-webkit-details-marker")  # 줄 맨 앞의 전역 규칙
    look = rule("summary > .i:first-child, .lsh > .i")
    assert "width: var(--ic-sm); height: var(--ic-sm);" in look and "color: var(--tx3);" in look
    assert "transform: rotate(-90deg);" in rule('details:not([open]) > summary > .i:first-child, .lsh[aria-expanded="false"] > .i')
    # 접는 머리 .lsh 는 main.css 한 벌: Docs 목록 묶음(jobs.js foldHead)과 Chat 보관함이 같이 쓴다. docs.css 에는 색 점만
    assert "min-height: var(--h-sm);" in rule(".lsh") and "border-radius: var(--r-pill);" in rule(".lsh small")
    for old in (".docs .lsh {", ".docs .lsh:hover", ".docs .lsh .i", ".docs .lsh[aria-expanded", ".docs .lsh small"):
        assert old not in docs_css, old
    assert "border-top: 1px solid var(--line);" in rule(".shelf:not(:first-child)") and ".shelf > summary {" not in css
    assert "display: flex; align-items: center;" in rule(".card summary")
    # 화면의 summary 는 꺾쇠를 맨 앞에: 숨긴 머리(.panel)만 빼고(홈 할 일 묶음은 조각 93에서 펼침을 없앰)
    chev = '<svg class="i" aria-hidden="true"><use href="#i-chev"/></svg>'
    heads = re.findall(r"<details([^>]*)>\s*<summary[^>]*>(.{0,70})", index)
    assert len(heads) == index.count("<summary") >= 3
    for attrs, after in heads:
        assert 'class="panel"' in attrs or after.startswith(chev), (attrs, after)
    tri, made = re.compile("[▾▸▴▿▼▶►▲◀◄]"), 0
    assert not tri.search(index)
    for path in STATIC.glob("*.js"):
        code = re.sub(r"//.*", "", path.read_text(encoding="utf-8"))
        assert not tri.search(code), path.name  # 접기 · 방향을 글자 세모로 그리지 않는다(아이콘으로)
        for m in re.finditer(r'(?:\b(?:el|mk)\((?:[^()"]*\? )?|createElement\()"summary"', code):
            made += 1
            assert 'icon("chev")' in code[m.end():m.end() + 260], (path.name, code[m.start():m.end() + 80])
    assert made >= 3
    jobs, shell, main = read("jobs.js"), read("shell.js"), read("main.js")
    fold = jobs[jobs.index("export function foldHead("):]
    assert 'el("button", "lsh")' in fold and 'b.append(icon("chev"), ' in fold[:fold.index("\n}\n")]
    assert 'el("summary", "lsh")' in shell and 'sum.append(icon("chev"), el("span", "", "보관함"), el("small", "", String(shelf.length)));' in shell
    assert 'c.sum.append(icon("chev"), c.text);' in main and "c.text.textContent = " in main and "c.sum.textContent" not in main
    ui = (STATIC.parent.parent / "docs" / "ui.md").read_text(encoding="utf-8")
    assert "| 접기 |" in ui and "test_one_fold" in ui


def test_icons_one_helper():
    """조각 23: 아이콘은 index.html 그림 조각 + jobs.js icon() 하나로. 단추의 글자 기호(✕ · × · ✓ · ↓ · ● · − · →)와
    숨은 틀 복제(cloneIco · <span id="*-ico">)는 없앰. <option> 안 글자 · 문장 속 기호는 그대로"""
    index = read("index.html")
    js = {n: read(n) for n in ("main.js", "shell.js", "synth.js", "arch.js", "jobs.js")}
    assert 'id="i-minus"' in index and '-ico" hidden' not in index
    assert [n for n, t in js.items() if "function icon(" in t] == ["jobs.js"] and "cloneIco" not in js["main.js"]
    assert 'setupArch({ root: $("scr-arch"), setDocsCond: setCond, icon })' in js["shell.js"]
    for old in ("✓ 승인", "✕ 거부", "↓ 새 내용"):
        assert old not in index and old not in js["main.js"], old
    for name, old in (("main.js", '"ctab-x", "×"'), ("main.js", '"ctab-new", "+"'), ("main.js", 'go.append("● ")'), ("main.js", '"✓" : "✕"'),
                      ("shell.js", '"running" ? "● "'), ("synth.js", '"x", "×"'), ("arch.js", '"−" : "+"'), ("arch.js", '"arr", "→"'), ("arch.js", 'zb("−"')):
        assert old not in js[name], (name, old)


def test_home_overview_layout():
    """조각 21: 위 3칸(3열) · 할 일 묶음 · 최근 작업 · 최근 세션 [+ 새 대화].
    한 글자 표 없음. 조각 99: 할 일 | 최근 작업 반반, 아래에 최근 세션 네 칸 카드,
    위 3칸은 기능 색, 줄은 아이콘 + 흐린 흐름 이름, 할 일 · 최근 작업은 칸 안 스크롤"""
    index = read("index.html")
    css = read("main.css")
    shell = read("shell.js")
    home = index[index.index('id="scr-home"'):index.index('id="scr-arch"')]
    for tok in ('id="home-kpis"', 'id="home-todo"', 'id="home-feed"', 'id="home-sessions"', 'href="#chat"', "새 대화",
                "할 일", "최근 작업", "최근 세션"):
        assert tok in home, tok
    assert "todoCard" not in index and "todoCard" not in css
    assert "grid-template-columns: repeat(3, minmax(0, 1fr));" in rule(".kpis")
    assert "grid-template-columns: repeat(2, minmax(0, 1fr));" in rule(".hgrid")  # 할 일 | 최근 작업 반반
    assert ".s-home .main" not in css  # 색은 :root 값(test_one_palette): 한눈에도 따로 정하지 않음
    grid = home[home.index('class="hgrid"'):home.index('class="sess"')]  # 반반 칸에는 할 일 · 최근 작업, 최근 세션은 그 아래 전체 폭
    assert grid.index('id="home-todo"') < grid.index('id="home-feed"') and 'id="home-sessions"' not in grid and 'class="grid col"' not in home
    assert '<a class="btn pri sm" href="#chat">' in home and '<div id="home-sessions"></div>' in home
    assert "grid-template-columns: repeat(4, minmax(0, 1fr));" in rule("#home-sessions")
    assert "height: calc(5 * var(--h-lg) + 4px); overflow-y: auto;" in rule("#home-todo, #home-feed")
    # 위 3칸: 기능 색(값 --k2 ~ --k4)을 옅게 깐 바탕 · 색 아이콘 칸 · 색 숫자, 수 0은 흐리게
    assert ".k-design { --a: var(--k2); } .k-docs { --a: var(--k3); } .k-chat { --a: var(--k4); }" in css
    assert "background: color-mix(in srgb, var(--a) 3%, var(--card));" in rule(".kpi") and "font-size: var(--fs-d0);" in rule(".kv b")
    assert 'el("div", `kpi k-${k.key}`)' in shell
    # 줄: 아이콘 칸(기능 색) + 흐름 이름은 상자 없는 흐린 글
    assert 'b.append(el("span", "fname", x.flow), x.what);' in shell and "color: var(--tx3);" in rule(".fname") and "background" not in rule(".fname")
    assert "row.append(rowIcon(g), t, tip(" in shell and "a.append(rowIcon(f), t, tip(pill(f.status, RUN))" in shell
    # 최근 세션 카드: 이름 아래 글 없이 엔진 마크(그림 조각)
    sess = shell[shell.index("function homeSession"):shell.index("function drawHome")]
    assert "mark.append(icon(`logo-${s.mark}`));" in sess and "mark.ariaLabel = mark.title = s.meta;" in sess and '"small"' not in sess
    for logo in ('<symbol id="i-logo-claude" viewBox="0 0 24 24"><use href="#i-claude"/></symbol>', '<symbol id="i-logo-agy" viewBox="0 0 24 24">'):
        assert logo in index, logo
    sprite = index[index.index('<svg class="sprite"'):index.index("</svg>")]
    assert "style=" not in sprite and len(re.findall(r'id="([^"]+)"', sprite)) == len(set(re.findall(r'id="([^"]+)"', sprite)))  # CSP · id 겹침
    assert 'done: "종료"' in shell and 'running: "실행중"' in shell
    draw = shell[shell.index("function drawHome"):]
    draw = draw[:draw.index("\n}\n")]
    assert "kindMark" not in draw and "<details" not in draw  # 한 글자 표 없음, 글은 el(textContent)로만
    # 조각 93: 줄 전체가 고리, 단추 · 펼침 없음
    todo = shell[shell.index("function todoRow"):shell.index("const ACTIVE_ROW")]
    assert 'link("gsum", "", g.href)' in todo and "follow(g.items[0])" in todo
    for gone in ("g.act", "gact", "details", "summary", "gsub", "openGroups"):
        assert gone not in todo, gone
    for gone in (".gact", ".gsub", "summary.gsum", ".grow + .grow"):
        assert gone not in css, gone
    assert "border-top: 1px solid var(--line);" in rule(".glist > * + *, .hlist > * + *")
    assert "color-mix(in srgb, var(--acc) 7%, transparent)" in rule("a.gsum:hover, a.hrow:hover")
    # 칸 제목은 또렷한 큰 글(조각 99 시안: 눈길이 먼저 가게), 줄과 같은 왼쪽 끝
    assert "color: var(--tx);" in rule(".bh h2") and "font-size: var(--fs-2);" in rule(".bh h2") and "padding: 0 4px;" in rule(".bh")
    # 메뉴 · 머리줄 이름: 위 3칸 이름(Design · Docs · Chat)과 같은 말
    nav = index[index.index('<nav id="nav"'):index.index("</nav>", index.index('<nav id="nav"'))]
    for s, label in (("home", "Overview"), ("chat", "Chat")):
        assert re.search(rf'data-s="{s}">.*?<b>{label}</b>', nav), s
        assert f'{s}: "{label}"' in shell, s
    assert "한눈에" not in nav and "<b>대화</b>" not in nav


def test_view_edges():
    """정렬을 바로잡고, 스크롤이 필요 없는 화면의 스크롤을 없앰: 화면마다 다르던 폭 상한
    (규칙 · 기록 · Docs 980px, ② 조건 760px)을 없애 모든 화면의 좌우 끝을 머리줄과 맞춘다. 누를 수 있는 목록은 글이 길어도 칸 폭을 넘지 않는다"""
    css = read("main.css")
    # 공통: 본문 여백은 머리줄 왼쪽 여백(18px)과 같게, 폭 상한 없음, 목록 열은 칸 폭 안
    assert "padding: 16px 18px;" in rule("#view")
    assert "max-width: 980px;" not in css and "max-width: 760px;" not in css  # 칸 폭 상한만(폰 구간 @media는 그대로)
    assert "grid-template-columns: minmax(0, 1fr);" in rule(".plist")
    assert "grid-template-columns: repeat(auto-fill, minmax(min(440px, 100%), 1fr));" in rule(".rl")  # 켜고 끄는 규칙: 넓으면 두 열
    assert ".stack > .meta:empty" in css  # 빈 안내 줄이 칸 사이 간격만 남기지 않게


def test_shell_ids_and_modules():
    """화면 틀: index.html이 부르는 모듈, shell.js의 모듈 의존, 머리줄 칸과 지운 칸(GPU 칸)"""
    index = read("index.html")
    for name in ("main.js", "jobs.js", "runs.js", "synth.js", "docs.js", "shell.js"):
        assert f'<script type="module" src="/static/{name}">' in index, name
    # 화면 틀(shell.js): 계산(model.js) · 구조 화면(arch.js) · 작업 · 흐름 · Docs · Design 실행 칸 모듈만
    assert imports("shell.js") == ['"/static/model.js"', '"/static/arch.js"', '"/static/jobs.js"', '"/static/runs.js"',
                                   '"/static/docs.js"', '"/static/gen.js"']
    for word in ('id="limit-pill"', 'id="notif"', 'id="scr-arch"'):
        assert word in index, word
    assert 'id="gpu"' not in index  # GPU 칸 지움, 연결 점은 끊겼을 때만
    assert ".dot:not(.bad) { display: none; }" in read("main.css")
