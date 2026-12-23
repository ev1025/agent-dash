"""작업 · 규칙 · 기록 화면 정적 시험"""
import re

from static_text import phone_css, read


def test_jobs_monitor_only_ui():
    """작업 탭 관제 전용 화면: 불필요한 새 작업 · 파일 올리기 폼 제거, 자원 상태 바 · 상태 필터 · 공용 export 유지"""
    index = read("index.html")
    css = read("main.css")
    js = read("jobs.js")
    for gone in ('id="job-form"', 'id="up-form"', 'id="up-file"', 'id="job-tool"', 'id="job-fields"'):
        assert gone not in index, gone
    assert "#up-file" not in css and "#job-tool" not in css
    scr = index[index.index('<section id="scr-jobs"'):index.index('<section id="scr-rules"')]
    for keep in ('id="jobs-filter"', 'id="jobs-stat-box"', 'id="job-list"', 'id="job-empty"', 'id="job-view"',
                 'id="job-cancel"', 'id="job-files"', 'id="job-log"'):
        assert keep in scr, keep
    # 조각 24: 자원 칩 · 새로고침 · 끝 거르기 · 결과 JSON 뺌
    for gone in ('id="jobs-bar"', 'id="jobs-stat-run"', 'id="jobs-stat-cpu"', 'id="jobs-stat-gpu"', 'id="jobs-refresh"',
                 'data-f="done"', 'id="job-result"'):
        assert gone not in scr, gone
    for gone in ("jobs-stat-cpu", "jobs-refresh", "job-result", "jobs-sum", "cpu_slots"):
        assert gone not in js, gone
    assert "#job-result" not in css and ".jbar" not in css
    for exp in ("fieldForm", "fieldValues", "pickList", "fileLink", "choose", "request"):
        assert f"export function {exp}(" in js or f"export async function {exp}(" in js, exp


def test_rules_log_minimal():
    """조각 24: 규칙 = 스위치 줄 + 흐름 규칙 고장만,
    기록 = 칩 셋(문제만 · 막힘 · 전체, 처음 문제만) + 배지 · 무엇 · 시각 / 도구 · 까닭 · 세션 줄"""
    index = read("index.html")
    css = read("main.css")
    js = read("rules.js")
    scr = index[index.index('<section id="scr-rules"'):index.index("</section>", index.index('<section id="scr-rules"'))]
    for gone in ('id="ev-session"', 'id="ev-decision"', 'id="fixed"', 'id="fixed-list"', 'id="fixed-sum"'):
        assert gone not in scr, gone
    assert 'id="flow-rules"' in scr and 'id="rule-list"' in scr and 'id="ev-list"' in scr
    chips = re.findall(r'<button type="button" class="optc" data-d="(\w*)" aria-pressed="(\w+)">([^<]+)</button>', scr)
    assert chips == [("problem", "true", "문제만"), ("deny", "false", "막힘"), ("", "false", "전체")]
    assert 'id="ev-filter" role="group"' in scr
    assert 'check.role = "switch";' in js and "f.broken" in js and "fixed" not in js and "sessions()" not in js
    assert 'let decision = "problem"' in js
    for gone in ("#fixed", ".fixed {", "#ev-list > p"):
        assert gone not in css, gone
    assert re.search(r"\.ev \{[^}]*display: grid;", css)
    # 기록 줄 위계: 1줄 = 배지 · 무엇 · 시각, 2줄 = 도구 · 까닭 · 세션
    assert 'row.append(el("span", `pill ${res[1]}`, res[0]), sum, meta, when);' in js and "clockLabel(e.t)" in js
    assert re.search(r"\.ev \.sm \{[^}]*font-weight: 500;", css) and re.search(r"\.ev \.m \{[^}]*color: var\(--tx3\);", css)
    phone = phone_css()
    assert re.search(r"\.ev \.m \{ grid-row: 2; grid-column: 2 / -1; \}", phone)
    assert ".ev .who" not in css
