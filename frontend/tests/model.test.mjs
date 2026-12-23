// static/model.js 시험: node --test tests/model.test.mjs (node 22 이상). 화면 틀의 계산만(DOM 없음):
// 주소 풀기 · 만들기, 사용 한도 칸, 알림 모으기, 한눈에 칸, 메뉴 표, 공공문서 조건 -> 단계
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseRoute, routeHash, limitView, windowLabel, notices, drawerModel, homeModel, navBadges, docsInput, usageText, turnLabel,
  dateKey, dateLabel, timeLabel, clockLabel, sortSessions, shortModel, engineLabel, filterSlash,
  splitAgyModel, resolveAgyModel, engineEfforts, engineModes, modeLabel,
  applyModelCatalog, getClaudeModels, getAgyFamilies, getEngineModels, BILL, applyKeyLabels, billingLabel } from "../static/model.js";

const SID = "a".repeat(32);
const NOW = Date.parse("2026-12-12T03:00:00Z");
const ago = (h) => new Date(NOW - h * 3600e3).toISOString();

test("주소: 화면 · 탭 · 세션 · 구조 단계를 풀고, 모르는 값은 기본으로", () => {
  assert.deepEqual(parseRoute(""), { screen: "home" });
  assert.deepEqual(parseRoute("#nowhere/x"), { screen: "home" });
  assert.deepEqual(parseRoute("#%E0%A4%A"), { screen: "home" });  // 깨진 퍼센트 글자
  assert.deepEqual(parseRoute("#jobs"), { screen: "jobs" });
  assert.deepEqual(parseRoute("#log"), { screen: "log" });
  assert.deepEqual(parseRoute(`#chat/${SID}`), { screen: "chat", sid: SID });
  assert.deepEqual(parseRoute("#chat/../x"), { screen: "chat", sid: null });
  assert.deepEqual(parseRoute(`#${SID}`), { screen: "chat", sid: SID });  // 예전 주소(#<세션 id>)
  // Design은 Yolo Detect 탭 하나: 단계 자세 · 조건 · 판정(샘플은 조건에서, 생성은 판정에서), run은 실행 전체 목록,
  // 옛 탭 주소도 그 칸으로(옛 영상 주소는 자세)
  for (const h of ["#design", "#design/"]) {  // 항목 고르는 화면
    assert.deepEqual(parseRoute(h), { screen: "design", tab: null, step: null }, h);
    assert.equal(routeHash(parseRoute(h)), "#design");
  }
  for (const [h, step] of [["#design/detect", "start"], ["#design/detect/", "start"], ["#design/detect/pose", "pose"], ["#design/detect/cond", "cond"],
    ["#design/detect/sample", "cond"], ["#design/detect/make", "judge"], ["#design/detect/judge", "judge"],
    ["#design/detect/run", "run"], ["#design/detect/video", "pose"], ["#design/detect/zzz", "pose"], ["#design/3d", "pose"],
    ["#design/batch", "cond"], ["#design/2d", "run"], ["#design/video", "pose"], ["#design/zzz", "pose"],
    ["#design/constructor", "pose"]]) {
    assert.deepEqual(parseRoute(h), { screen: "design", tab: "detect", step }, h);
  }
  assert.equal(routeHash(parseRoute("#design/2d")), "#design/detect/run");
  assert.deepEqual(parseRoute("#arch"), { screen: "arch", flow: false, cat: null, sub: null });
  assert.deepEqual(parseRoute("#arch/flow"), { screen: "arch", flow: true, cat: null, sub: null });
  assert.deepEqual(parseRoute("#arch/design/design_3d/design_3d_batch"),
    { screen: "arch", flow: false, cat: "design", sub: "design_3d_batch" });
  // Docs 페이지: 목록 · 새로 만들기 · 그 작업(실행 id). 모르는 값은 목록
  assert.deepEqual(["#docs", "#docs/new", `#docs/${SID}`, "#docs/x", "#docs/constructor"].map((h) => parseRoute(h).page), ["", "new", SID, "", ""]);
  for (const h of ["#home", "#jobs", "#rules", "#log", "#docs", "#docs/new", `#docs/${SID}`,
    "#design/detect", "#design/detect/pose", "#design/detect/cond",
    "#design/detect/judge", "#design/detect/run", `#chat/${SID}`, "#chat",
    "#arch", "#arch/flow", "#arch/yolo"]) {
    assert.equal(routeHash(parseRoute(h)), h, h);  // 오가도 같은 주소
  }
  assert.equal(routeHash({ screen: "arch", level: 3, cat: "docs", mid: "docs_ppt", sub: "docs_ppt_rfp" }),
    "#arch/docs/docs_ppt/docs_ppt_rfp");
});

test("사용 한도: 주간 %, 리셋이 지난 창 · 없는 값은 —(가짜 수 없음), 창 이름표", () => {
  assert.deepEqual(limitView(null, 0), { pct: null, level: "", seen: null, rows: [], head: [], reset: null });
  const lim = { seen: "2026-12-12T02:00:00.000+00:00", windows: {
    seven_day_opus: { utilization: 0.9, resetsAt: 2000, status: "allowed" },
    seven_day: { utilization: 0.64, resetsAt: 2000, status: "allowed" },
    five_hour: { utilization: 0.231, resetsAt: 500, status: "allowed" },
    fable_week: { utilization: null, resetsAt: null, status: "rejected" } } };
  const v = limitView(lim, 1000);
  assert.equal(v.pct, 64);
  assert.equal(v.level, "warn");
  assert.equal(v.seen, lim.seen);
  assert.deepEqual(v.rows.map((r) => [r.label, r.pct, r.level]),
    [["Day", null, ""], ["Week", 64, "warn"], ["Fable", null, ""], ["Opus", 90, "bad"]]);  // 5시간 창은 리셋 지남
  assert.equal(v.rows[2].status, "rejected");
  // 머리줄 칸: 5시간 · 주간 두 줄, Reset은 두 창 중 가까운 리셋(지난 창은 뺌)
  // 창 이름은 영어: five_hour = Day, seven_day = Week, 모델별 주간은 모델 이름만(여는 창)
  assert.deepEqual(v.head.map((r) => [r.label, r.pct]), [["Day", null], ["Week", 64]]);
  assert.equal(v.reset, 2000);
  assert.equal(limitView(lim, 0).reset, 500);
  assert.equal(limitView({ seen: "t", windows: { five_hour: { utilization: 0.1 } } }, 0).pct, null);  // 주간 창이 없음
  assert.equal(windowLabel("seven_day_sonnet"), "Sonnet");
  assert.equal(windowLabel("weird"), "weird");
});

const FLOWS = [
  { name: "yolo_synth", label: "YOLO 합성(가짜 단계)", steps: [["check_input", "입력 확인"], ["guide", "가이드"], ["approve", "승인 대기"], ["save", "저장"]] },
  { name: "public_docs", label: "공공문서", steps: [["analyze", "분석"], ["toc_gate", "목차 승인"]] },
];
const run = (id, flow, status, more = {}) => ({ id, flow, label: flow, status, node: null, attempt: 1, resumable: false,
  reason: null, created: ago(1), ended: null, ...more });

test("알림: 승인 대기 · 이어 하기 · 하루 안의 실패 · 막힘 · 로그인만, 열 곳과 고유 키", () => {
  const runs = [
    run("w1", "yolo_synth", "waiting", { node: "approve", attempt: 2 }),
    run("d1", "public_docs", "waiting", { node: "toc_gate" }),
    run("f1", "yolo_synth", "interrupted", { node: "guide", resumable: true, ended: ago(30) }),
    run("f2", "yolo_synth", "failed", { reason: "시도 3번", ended: ago(2) }),
    run("f3", "yolo_synth", "failed", { ended: ago(30) }),  // 하루 지난 실패는 빼기
    run("ok", "yolo_synth", "done", { ended: ago(1) }),
  ];
  const jobs = [{ id: "j1", label: "3D", status: "failed", reason: "종료 2", ended: ago(1) },
    { id: "j2", label: "3D", status: "failed", ended: ago(48) }, { id: "j3", label: "x", status: "running", progress: 0.5 }];
  const blocks = [{ id: 7, t: ago(1), session: SID, tool: "Bash", summary: "git push", decision: "deny", rule: "git_push" },
    { id: 6, t: ago(40), session: SID, tool: "Bash", summary: "old", decision: "deny", rule: "x" }];
  const sessions = [{ id: SID, name: "정리" }];
  const items = notices({ runs, flows: FLOWS, jobs, blocks, sessions, login: { ok: false, reason: "로그인 필요" }, now: NOW });
  assert.deepEqual(items.map((n) => [n.kind, n.key]), [
    ["login", "login:로그인 필요"],
    ["approve", "run:w1:waiting:approve:2"], ["approve", "run:d1:waiting:toc_gate:1"],
    ["resume", "run:f1:interrupted"],
    ["runfail", "run:f2:failed"], ["jobfail", "job:j1"],
    ["blocked", "block:7"],
  ]);
  assert.deepEqual(items.find((n) => n.key === "run:d1:waiting:toc_gate:1").href, "#docs/d1");  // 그 작업 페이지
  const two = notices({ runs: [run("e1", "public_docs", "waiting", { node: "toc_gate" }), run("e2", "public_docs", "waiting", { node: "toc_gate" })],
    flows: FLOWS, now: NOW });
  assert.deepEqual(drawerModel(two, new Set(), "all").rows.map((g) => [g.n, g.href]), [[2, "#docs"]]);  // 같은 묶음이 여럿이면 목록
  assert.deepEqual(items.find((n) => n.key === "run:w1:waiting:approve:2").href, "#design/detect/run");  // 합성 흐름의 다른 멈춤은 실행 칸
  // 조각 18: 합성 흐름의 샘플 확인 · 판정 멈춤은 그 단계 칸으로
  const at = (node) => notices({ runs: [run("y", "yolo_synth", "waiting", { node })], flows: FLOWS, now: NOW })[0].href;
  assert.deepEqual(["sample_gate", "gallery", "approve"].map(at), ["#design/detect/cond", "#design/detect/judge", "#design/detect/run"]);
  assert.equal(items.find((n) => n.kind === "blocked").body, "정리 · git push");
  assert.equal(items.find((n) => n.kind === "approve").run, "w1");
  const text = (key) => { const n = items.find((x) => x.key === key); return [n.title, n.body]; };  // 승인 단계 이름은 제목에 한 번만
  assert.deepEqual(text("run:w1:waiting:approve:2"), ["[YOLO 합성(가짜 단계)] 승인 대기", ""]);
  assert.deepEqual(text("run:d1:waiting:toc_gate:1"), ["[공공문서] 목차 승인", ""]);
  assert.deepEqual(text("run:f1:interrupted"), ["[YOLO 합성(가짜 단계)] 이어 하기", "가이드"]);
  const warn = notices({ login: { ok: true, warn: "로그인 만료가 가깝습니다(2026-12-20)" }, now: NOW });
  assert.deepEqual(warn.map((n) => n.kind), ["login"]);
  assert.deepEqual(notices({ now: NOW }), []);
});

// 알림 서랍(상세 서랍은 가장 오른쪽 = 종류 탭 + 알약 줄)
test("알림 서랍: 종류 탭(있는 것만) · 같은 흐름 · 단계는 한 줄 · 안 읽음 · 실패 알약", () => {
  const flows = [{ name: "yolo_synth", label: "YOLO 합성", steps: [["gallery", "판정"]] }];
  const runs = [...["g1", "g2"].map((id) => run(id, "yolo_synth", "waiting", { node: "gallery" })),
    run("f1", "yolo_synth", "failed", { reason: "생성 실패", ended: ago(1) })];
  const items = notices({ runs, flows, login: { ok: true, warn: "로그인 만료가 가깝습니다(2026-12-20)" }, now: NOW });
  const read = new Set([items.find((n) => n.kind === "runfail").key]);
  const m = drawerModel(items, read, "all");
  assert.deepEqual(m.tabs.map((t) => [t.key, t.label, t.n]), [["all", "전체", 4], ["todo", "할 일", 2], ["login", "계정", 1], ["fail", "실패", 1]]);
  assert.equal(m.fresh, 3);
  assert.deepEqual(m.rows.map((r) => [r.title, r.n, r.tag, r.unread]), [
    ["로그인 만료 임박", 1, ["로그인", "info"], true],
    ["[YOLO 합성] 판정", 2, ["검수 대기", "wait"], true],
    ["[YOLO 합성] 실패", 1, ["실패", "bad"], false]]);
  const fail = drawerModel(items, read, "fail");
  assert.deepEqual([fail.tab, fail.rows.map((r) => r.title)], ["fail", ["[YOLO 합성] 실패"]]);
  assert.equal(drawerModel(items, read, "blocked").tab, "all");  // 없는 종류의 탭은 숨기고 전체로
  assert.deepEqual(drawerModel([], new Set(), "all"), { tabs: [{ key: "all", label: "전체", n: 0 }], tab: "all", rows: [], fresh: 0 });
});

// 조각 21: 위 3칸 · 할 일 묶음 · 최근 작업 · 최근 세션
test("한눈에: 위 3칸 수 · 같은 흐름 · 단계 할 일은 한 줄 · 최근 작업(도는 것 먼저, 미리보기 · 할 일 뺌) · 세션", () => {
  const flows = [{ name: "yolo_synth", label: "YOLO 합성", steps: [["batch", "3D 묶음"], ["sample_gate", "샘플 확인"], ["gallery", "판정"]] },
    FLOWS[1]];
  const m = homeModel({
    runs: [...["g1", "g2", "g3"].map((id) => run(id, "yolo_synth", "waiting", { node: "gallery" })),
      run("s1", "yolo_synth", "running", { node: "batch" }), run("d0", "public_docs", "done", { ended: ago(30) }),
      run("d1", "public_docs", "done", { ended: ago(24 * 8) }), run("d2", "public_docs", "waiting", { node: "toc_gate" }),
      run("i1", "yolo_synth", "interrupted", { resumable: true, ended: ago(2) }),
      run("f1", "yolo_synth", "failed", { reason: "생성 실패", ended: ago(3) })],
    flows,
    jobs: [{ id: "z1", tool: "zimage_gen", label: "2D 생성", status: "running", progress: 0.4, msg: "8/24", created: ago(1) },
      { id: "z2", tool: "zimage_gen", label: "2D 생성", status: "done", created: ago(3), ended: ago(2) },
      { id: "v1", tool: "video_compose", label: "영상 합성", status: "done", ended: ago(30) },
      { id: "p1", tool: "body_preview", label: "미리보기", status: "done", ended: ago(0.1) },
      { id: "c1", tool: "docs_convert", label: "문서 변환", status: "failed", reason: "종료 1", ended: ago(5) }],
    blocks: [{ id: 1, t: ago(1), decision: "deny" }, { id: 2, t: ago(2), decision: "deny" }],
    sessions: [{ id: "s1", name: "가", status: "running", engine: "claude", model: "sonnet", permission_mode: "auto", billing: "sub" },
      { id: "s2", name: "나", engine: "agy", model: "gemini-4-neon-high", billing: "sub", pinned: true },
      { id: "s3", name: "다", archived: true }],
    login: { ok: true }, now: NOW,
  });
  // 위 3칸 = 왼쪽 메뉴의 Design · Docs · Chat: 2D 생성 · 영상 작업은 칸 없이 최근 작업에만, 문서는 7일 안에 끝난 공공문서
  assert.deepEqual(m.kpis.map((k) => [k.key, k.title, k.icon, k.href, k.sign, k.stats]), [
    ["design", "Design", "cube", "#design/detect", "plus", [[1, "진행 중"], [3, "판정 대기"]]],
    ["docs", "Docs", "doc", "#docs/new", "plus", [[1, "진행 중"], [1, "최근 7일 완료"]]],  // [새 문서] = 새로 만들기 페이지
    ["chat", "Chat", "chat", "#chat", "plus", [[2, "활성"], [1, "응답 중"]]],
  ]);
  // 할 일: 판정 3건은 한 줄, 알약 글 · 수. 흐름 이름은 대괄호, 단추 글 · 시도 수 없음(조각 93)
  assert.deepEqual(m.groups.map((g) => [g.kind, g.title, g.tag, g.n, g.count, g.href, g.body]), [
    ["approve", "[YOLO 합성] 판정", ["검수 대기", "wait"], 3, "3건 대기 중", "#design/detect/judge", ""],
    ["approve", "[공공문서] 목차 승인", ["승인 필요", "wait"], 1, "1건 대기 중", "#docs/d2", ""],
    ["resume", "[YOLO 합성] 이어 하기", ["이어 하기", "bad"], 1, "1건", "#design/detect/run", ""],
    ["blocked", "오늘 막힌 명령", ["막힘", "bad"], 2, "2건", "#log", ""],
  ]);
  assert.ok(m.groups.every((g) => !("act" in g)));
  // 줄 앞 아이콘 · 기능 색 · 흐름 이름과 단계(조각 99: 화면은 대괄호 대신 흐름 이름을 흐린 글로)
  assert.deepEqual(m.groups.map((g) => [g.icon, g.fn, g.flow, g.what]), [["cube", "design", "YOLO 합성", "판정"], ["doc", "docs", "공공문서", "목차 승인"],
    ["cube", "design", "YOLO 합성", "이어 하기"], ["shield", "", "", ""]]);
  assert.deepEqual(m.groups[0].items.map((n) => n.run), ["g1", "g2", "g3"]);
  assert.equal(new Set(m.groups.map((g) => g.key)).size, m.groups.length);
  // 최근 작업: 도는 작업 -> 도는 실행 -> 하루 안에 끝난 것(최근 순)
  assert.deepEqual(m.feed.map((f) => f.key), ["job:z1", "run:s1", "job:z2", "run:f1", "job:c1"]);
  const [z1, s1] = m.feed;
  assert.deepEqual([z1.title, z1.meta, z1.progress, z1.icon, z1.job, z1.href], ["2D 생성", "8/24", 0.4, "cube", "z1", "#jobs"]);
  assert.deepEqual([s1.title, s1.run, s1.href, s1.icon], ["[YOLO 합성] 3D 묶음", "s1", "#design/detect/run", "cube"]);
  assert.deepEqual(m.feed.map((f) => [f.fn, f.flow || "", f.what || ""]), [["design", "", ""], ["design", "YOLO 합성", "3D 묶음"],
    ["design", "", ""], ["design", "YOLO 합성", ""], ["docs", "", ""]]);
  // 끝난 줄에는 까닭 글이 없다(조각 99): 도는 줄만 진행 글
  assert.deepEqual(m.feed.map((f) => f.meta), ["8/24", "", "", "", ""]);
  assert.equal(m.feed[4].icon, "doc");
  // 세션: 엔진 마크와 그 이름만(조각 99: 모델 · 모드 · 과금 · 고정 글 없음), 고정 먼저
  assert.deepEqual(m.sessions.map((s) => [s.id, s.mark, s.meta]), [["s2", "agy", "Antigravity"], ["s1", "claude", "Claude"]]);
});

test("한눈에: 빈 상태 · 로그인 줄 · 최근 작업 8줄 상한", () => {
  const m = homeModel({ login: { ok: false, reason: "로그인 필요" }, now: NOW });
  assert.deepEqual(m.kpis.map((k) => k.stats.map((s) => s[0])), [[0, 0], [0, 0], [0, 0]]);
  assert.deepEqual(m.groups.map((g) => [g.kind, g.title, g.tag, g.href, g.body]),
    [["login", "로그인 필요", ["로그인", "info"], "", "로그인 필요"]]);
  assert.deepEqual([m.feed, m.sessions], [[], []]);
  const jobs = Array.from({ length: 12 }, (_, i) => ({ id: `j${i}`, tool: "body_batch", label: "3D 묶음", status: "done", ended: ago(i + 1) }));
  assert.deepEqual(homeModel({ jobs, now: NOW }).feed.map((f) => f.job), ["j0", "j1", "j2", "j3", "j4", "j5", "j6", "j7"]);
});

// 실행이 띄운 작업은 줄을 만들지 않고 도는 실행 줄이 그 작업의 글 · 막대(198장 중 몇 장)를 씀
test("한눈에 최근 작업: 실행이 띄운 작업은 흐름 줄 하나로, 알림의 작업 실패도 실행 줄이 대신함", () => {
  const flows = [{ name: "yolo_synth", label: "YOLO 합성", steps: [["sample", "샘플"], ["generate", "생성"]] }];
  const runs = [run("s1", "yolo_synth", "running", { node: "generate", job_ids: ["js", "jg1", "jg2"] }),
    run("s2", "yolo_synth", "running", { node: "sample", reason: "이어 하기", job_ids: ["jb"] }),
    run("s3", "yolo_synth", "done", { node: "record", ended: ago(1), job_ids: ["jf"] })];
  const jobs = [{ id: "jg2", tool: "zimage_gen", label: "2D 생성", status: "running", progress: 0.9, msg: "48/198 · n0048 · 시도 4", created: ago(0.1) },
    { id: "jg1", tool: "zimage_gen", label: "2D 생성", status: "done", msg: "26/198 · n0026 · 통과", created: ago(0.3), ended: ago(0.1) },
    { id: "js", tool: "zimage_gen", label: "2D 생성", status: "done", created: ago(0.5), ended: ago(0.4) },
    { id: "jb", tool: "body_batch", label: "3D 묶음", status: "running", progress: 0.5, msg: "자세 3개", created: ago(0.2) },
    { id: "jf", tool: "zimage_gen", label: "2D 생성", status: "failed", reason: "종료 1", created: ago(2), ended: ago(1.5) },
    { id: "z9", tool: "zimage_gen", label: "2D 생성", status: "running", progress: 0.25, msg: "2/8", created: ago(0.2) }];
  const feed = homeModel({ runs, flows, jobs, now: NOW }).feed;
  assert.deepEqual(feed.map((f) => f.key), ["job:z9", "run:s1", "run:s2", "run:s3"]);  // 따로 띄운 작업만 작업 줄
  const [z9, s1, s2, s3] = feed;
  assert.deepEqual([z9.meta, z9.progress], ["2/8", 0.25]);
  assert.deepEqual([s1.title, s1.meta, s1.progress, s1.status], ["[YOLO 합성] 생성", "48/198 · n0048 · 시도 4", 48 / 198, "running"]);
  assert.deepEqual([s2.meta, s2.progress], ["자세 3개", 0.5]);  // 글에 i/전체가 없으면 작업 진행 값
  assert.deepEqual([s3.meta, s3.progress], ["", null]);  // 끝난 실행은 막대 없음
  const kinds = notices({ runs, flows, jobs, now: NOW }).map((n) => n.key);
  assert.ok(!kinds.includes("job:jf"));  // 실행이 띄운 작업의 실패는 알림에서 뺌
  assert.ok(notices({ jobs, now: NOW }).some((n) => n.key === "job:jf"));  // 실행을 모르면 그대로
});

test("메뉴 표: 승인 대기 > 도는 중 > 이어 하기, 작업 · 대화 · 규칙 · 기록의 수", () => {
  const b = navBadges({
    runs: [run("a", "yolo_synth", "running"), run("b", "yolo_synth", "waiting"), run("c", "public_docs", "failed", { resumable: true })],
    jobs: [{ tool: "m3d_batch", status: "running" }, { tool: "sample", status: "stopping" }, { tool: "m3d_preview", status: "done" },
      { tool: "body_batch", status: "running" }],
    sessions: [{ status: "running" }, { status: "idle" }], gate: { off: [{ rule: "x" }] },
    blocks: [{ t: ago(1) }, { t: ago(30) }], now: NOW,
  });
  // 합성 흐름 표는 Design에(판정 칸이 Design > Yolo Detect), 흐름 표가 없을 때만 3D 작업 수
  assert.deepEqual(b, { docs: ["이어 하기", "bad"], design: ["승인 대기", "wait"],
    jobs: ["실행중 3", "info"], chat: ["실행중 1", "info"], rules: ["끔 1", "bad"], log: ["오늘 막힘 1", ""] });
  assert.deepEqual(navBadges({ jobs: [{ tool: "body_batch", status: "running" }], now: NOW }).design, ["실행중 1", "info"]);
  assert.deepEqual(navBadges({ now: NOW }), { docs: null, design: null, jobs: null, chat: null, rules: null, log: null });
});

test("공공문서 실행 입력(조각 17): 작업 방식 = 고른 형태의 서식 유무, 등급 = 올린 자료의 가장 높은 등급(없으면 칸 없음), 목적 · RFP 칸 없음", () => {
  const base = { project: "p", request: "계획서 5쪽", max_pages: 5 };
  const files = [{ name: "양식.PPTX", kind: "template", grade: "public" }, { name: "내부.txt", kind: "source", grade: "internal" },
    { name: "공개.pdf", kind: "source", grade: "public" }];
  const none = { logo: false, team: "", author: "" };  // 표지에 넣을 것(조각 70): 없으면 끔 · 빈 글, 문서면 적었어도 뺀다
  const cover = { logo: true, team: "안전팀", author: "홍길동" };
  assert.deepEqual(docsInput("ppt", [], { ...cover }), { ...cover, slides: true, mode: "새로 작성" });
  assert.deepEqual(docsInput("doc", [], { ...cover }), { ...cover, slides: false, mode: "새로 작성" });
  assert.deepEqual(docsInput("ppt", files, base), { ...base, ...none, slides: true, mode: "기존 서식 편집", grade: "internal" });
  assert.deepEqual(docsInput("doc", files, base), { ...base, ...none, slides: false, mode: "새로 작성", grade: "internal" });  // docx 서식 없음
  assert.deepEqual(docsInput("doc", [{ name: "a.docx", kind: "source", grade: "public" }], { request: "" }),
    { request: "", ...none, slides: false, mode: "새로 작성", grade: "public" });  // 자료로 올린 docx는 서식이 아님
  assert.deepEqual(docsInput("ppt", [], { request: "x" }), { request: "x", ...none, slides: true, mode: "새로 작성" });
});


// 모델 · 모드는 대화 머리줄 한 곳. 턴 끝 사용량 줄은 모델이 하나면 이름 없이, 여럿(하위 에이전트 등)이면 모델마다
test("턴 사용량 줄: 모델 하나는 이름 없이, 여럿은 모델마다, 입력은 캐시 읽기 · 쓰기를 더함", () => {
  assert.equal(usageText({ "claude-sonnet-5-5": { inputTokens: 10, outputTokens: 5 } }), "토큰 입력 10 · 출력 5");
  assert.equal(usageText({ "claude-opus-5-5": { inputTokens: 1, cacheReadInputTokens: 20, cacheCreationInputTokens: 3, outputTokens: 4 } }),
    "토큰 입력 24 · 출력 4");
  assert.equal(usageText({ "claude-sonnet-5-5": { inputTokens: 10, outputTokens: 5 }, "claude-haiku-5-5": { inputTokens: 3 } }),
    "토큰: claude-sonnet-5-5 입력 10 · 출력 5 / claude-haiku-5-5 입력 3 · 출력 0");
  for (const u of [undefined, null, {}]) assert.equal(usageText(u), "");
});

test("턴 상태 글: 끝(done)은 쉬는 상태라 비우고, 도는 중 · 중지 · 실패 · 중단은 글, 모르는 값은 그대로", () => {
  assert.equal(turnLabel("done"), "");
  assert.deepEqual(["running", "answered", "background", "stopping", "stopped", "failed", "interrupted"].map(turnLabel),
    ["실행중", "답 완료", "백그라운드 대기", "중지 중", "중지됨", "실패", "중단됨"]);
  assert.equal(turnLabel("zzz"), "zzz");
});

test("기록 줄 시각(clockLabel, 조각 24): 오늘 = 시:분 · 어제 = 어제 시:분 · 그 전 = 월. 일. 시:분", () => {
  const now = new Date(2026, 11, 12, 16, 28).getTime();
  const at = (d, h, m) => new Date(2026, 11, d, h, m).toISOString();
  assert.equal(clockLabel(at(12, 9, 5), now), "09:05");
  assert.equal(clockLabel(at(12, 0, 7), now), "00:07");
  assert.equal(clockLabel(at(11, 23, 59), now), "어제 23:59");
  assert.equal(clockLabel(at(9, 0, 7), now), "12. 09. 00:07");
  for (const bad of [undefined, null, "", "invalid-date"]) assert.equal(clockLabel(bad, now), "");
});

test("대화 날짜 구분선(dateKey · dateLabel) 및 시각(timeLabel) 계산", () => {
  const t1 = "2026-12-16T05:10:00+09:00";
  const t2 = "2026-12-17T14:44:00+09:00";
  assert.equal(dateKey(t1), "2026-12-16");
  assert.equal(dateKey(t2), "2026-12-17");
  assert.notEqual(dateKey(t1), dateKey(t2));
  assert.ok(dateLabel(t2).includes("2026") && dateLabel(t2).includes("17"));
  assert.ok(timeLabel(t2).length > 0);
  for (const bad of [undefined, null, "", "invalid-date"]) {
    assert.equal(dateKey(bad), "");
    assert.equal(dateLabel(bad), "");
    assert.equal(timeLabel(bad), "");
  }
});

test("세션 정렬(상단 고정 · 한눈에) 및 에이전트/모델 짧은 이름", () => {
  const ss = [
    { id: "u1", updated: "2026-12-16T02:00:00Z", pinned: false, archived: false },
    { id: "a1", updated: "2026-12-16T05:00:00Z", pinned: true, archived: true },
    { id: "p1", updated: "2026-12-16T01:00:00Z", pinned: true, archived: false },
    { id: "p2", updated: "2026-12-16T04:00:00Z", pinned: true, archived: false },
    { id: "u2", updated: "2026-12-16T03:00:00Z", pinned: false, archived: false },
  ];
  assert.deepEqual(sortSessions(ss).map((s) => s.id), ["p2", "p1", "u2", "u1", "a1"]);
  assert.deepEqual(homeModel({ sessions: ss, now: NOW }).sessions.map((s) => s.id), ["p2", "p1", "u2", "u1"]);
  assert.equal(engineLabel("agy"), "Antigravity");
  assert.equal(engineLabel("claude"), "Claude");
  assert.equal(shortModel("gemini-4-carbon-high"), "Gemini 4 Carbon");
  assert.equal(shortModel("gemini-4-neon-xhigh"), "Gemini 4 Neon");
  assert.equal(shortModel("gemini-4-neon-low"), "Gemini 4 Neon");
  assert.equal(shortModel("claude-opus-5-5-high"), "Opus 5.5");
  assert.equal(shortModel("sonnet"), "Sonnet 5.5");
  assert.equal(shortModel("opus"), "Opus 5.5");
  assert.equal(shortModel("fable"), "Fable 5.2");
  assert.equal(shortModel("haiku"), "Haiku 5.5");
  assert.deepEqual(splitAgyModel("gemini-4-neon-xhigh"), { family: "gemini-4-neon", effort: "xhigh", defaultEffort: "high" });
  assert.equal(resolveAgyModel("gemini-4-carbon", "xhigh"), "gemini-4-carbon-high");
  assert.equal(resolveAgyModel("gemini-4-neon", "xhigh"), "gemini-4-neon-xhigh");
  assert.equal(resolveAgyModel("gemini-pro-orchestrator", "high"), "gemini-pro-orchestrator");
  assert.deepEqual(engineEfforts("claude", "sonnet").map(([v]) => v), ["low", "medium", "high", "xhigh", "max"]);
  assert.deepEqual(engineEfforts("agy", "gemini-4-neon-high").map(([v]) => v), ["low", "medium", "high", "xhigh"]);
  assert.deepEqual(engineEfforts("agy", "gemini-4-carbon-high").map(([v]) => v), ["low", "medium", "high"]);
  assert.deepEqual(engineEfforts("agy", "gemini-pro-orchestrator"), []);
  assert.deepEqual(engineModes("claude").map(([v]) => v), ["auto", "acceptEdits", "plan"]);
  assert.deepEqual(engineModes("agy").map(([v]) => v), ["auto", "accept-edits", "plan"]);
  assert.equal(modeLabel("auto"), "자동");
  assert.equal(modeLabel("plan"), "계획");
  assert.equal(modeLabel("acceptEdits"), "편집 허용");
  assert.equal(modeLabel("accept-edits"), "편집 허용");
});

test("슬래시 명령 걸러내기(filterSlash): 8개 상한 없이 전체 반환 · 접두사 일치 우선 + 부분 일치", () => {
  const cmds = ["compact", "clear", "review", "code-review", "security-review", "design", "design-sync", "goal", "plan", "simplify"];
  assert.deepEqual(filterSlash(cmds, ""), cmds);
  assert.equal(filterSlash(cmds, "").length, 10);
  assert.deepEqual(filterSlash(cmds, "REVIEW"), ["review", "code-review", "security-review"]);
  assert.deepEqual(filterSlash(cmds, "design"), ["design", "design-sync"]);
});

test("모델 카탈로그 동적 갱신(applyModelCatalog): 새 버전·새 모델 추가 반영 후 기본 복원", () => {
  const snapC = getClaudeModels();
  const snapA = getAgyFamilies();
  applyModelCatalog({
    claude: [
      { id: "opus", label: "Opus 6.0", short: "Opus 6.0", version: "6.0" },
      { id: "sonnet", label: "Sonnet 5.5", short: "Sonnet 5.5", version: "5.5" },
    ],
    agy: [
      { family: "gemini-5-nova", label: "Gemini 5 Nova", short: "Gemini 5 Nova", efforts: ["low", "high"], default_effort: "high" },
    ],
  });
  try {
    assert.equal(shortModel("opus"), "Opus 6.0");
    assert.equal(shortModel("gemini-5-nova-high"), "Gemini 5 Nova");
    assert.equal(resolveAgyModel("gemini-5-nova", "medium"), "gemini-5-nova-high");
    assert.deepEqual(engineEfforts("agy", "gemini-5-nova-high").map(([v]) => v), ["low", "high"]);
    assert.ok(getEngineModels("claude").some(([id, lbl]) => id === "opus" && lbl === "Opus 6.0"));
    assert.ok(getEngineModels("agy").some(([id]) => id === "gemini-5-nova-high"));
  } finally {
    applyModelCatalog({ claude: snapC, agy: snapA });
  }
});

test("API 키 표시 이름(applyKeyLabels · billingLabel): 설정값 반영 후 기본 복원", () => {
  try {
    applyKeyLabels({ key1: "team_alpha", key2: "team_beta" });
    assert.equal(BILL.key1, "team_alpha");
    assert.equal(BILL.key2, "team_beta");
    assert.equal(billingLabel("key1"), "team_alpha");
    assert.equal(billingLabel("key2"), "team_beta");
    assert.equal(billingLabel("sub"), "구독");
  } finally {
    applyKeyLabels({});
  }
  assert.equal(BILL.key1, "API 키 1");
  assert.equal(BILL.key2, "API 키 2");
});
