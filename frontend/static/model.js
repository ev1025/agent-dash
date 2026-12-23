// 화면 틀(shell.js)의 계산만: 주소 · 사용 한도 칸 · 알림 · 한눈에 · 메뉴 표 · 공공문서 조건 글 · 대화 턴 글(main.js). DOM 없이(시험: tests/model.test.mjs)
// 모든 수는 서버가 준 값에서만 만든다(없으면 null · 빈 목록, 화면은 "—")
const SCREENS = ["home", "arch", "design", "docs", "chat", "jobs", "rules", "log"];
const STEPS = ["pose", "cond", "judge", "run"];  // Design > Yolo Detect 칸(조각 18): 단계마다 칸 + 실행 전체 목록
const OLD_STEPS = { sample: "cond", make: "judge" };  // 샘플은 조건에, 생성은 판정에 합침
const OLD_TABS = { "3d": "pose", batch: "cond", "2d": "run" };  // 옛 탭 주소도 그 칸으로(영상 칸은 지움 -> 자세)
const ID = /^[0-9a-f]{32}$/;
const DAY = 864e5;
const ACTIVE = new Set(["running", "stopping"]);
const ENDED_BAD = new Set(["failed", "interrupted"]);

// 주소 ---------------------------------------------------------------------------
export function parseRoute(hash) {
  let raw = "";
  try {
    raw = decodeURIComponent(String(hash || "").replace(/^#/, ""));
  } catch {
    return { screen: "home" };
  }
  if (ID.test(raw)) return { screen: "chat", sid: raw };  // 예전 주소 #<세션 id>
  const parts = raw.split("/"), head = parts[0] || "home";
  if (!SCREENS.includes(head)) return { screen: "home" };
  if (head === "chat") return { screen: "chat", sid: ID.test(parts[1] || "") ? parts[1] : null };
  if (head === "design") {  // 항목은 Yolo Detect 하나. #design = 항목 고르는 화면(12-17)
    if (!parts[1]) return { screen: "design", tab: null, step: null };
    const step = parts[1] === "detect" ? OLD_STEPS[parts[2]] || parts[2] || "start" : OLD_TABS[parts[1]];  // 모르는 값(constructor 등 포함)은 아래에서 pose
    return { screen: "design", tab: "detect", step: step === "start" || STEPS.includes(step) ? step : "pose" };  // start = 쓴 자세 목록 · [새로 만들기]
  }
  if (head === "docs") return { screen: "docs", page: parts[1] === "new" || ID.test(parts[1] || "") ? parts[1] : "" };  // 목록 · 새로 만들기 · 그 작업
  if (head === "arch") {
    const flow = parts[1] === "flow";
    return { screen: "arch", flow, cat: flow ? null : parts[1] || null, sub: flow ? null : parts[3] || null };
  }
  return { screen: head };
}

export function routeHash(r) {
  if (r.screen === "chat") return r.sid ? `#chat/${r.sid}` : "#chat";
  if (r.screen === "docs") return r.page ? `#docs/${r.page}` : "#docs";
  if (r.screen === "design") return !r.step ? "#design" : r.step === "start" ? "#design/detect" : `#design/detect/${r.step}`;
  if (r.screen === "arch") {
    if (r.flow) return "#arch/flow";
    if (r.level === 3 || (r.level == null && r.sub)) return `#arch/${r.cat}/${r.mid}/${r.sub}`;
    if (r.level === 1 || (r.level == null && r.cat)) return `#arch/${r.cat}`;
    return "#arch";
  }
  return `#${r.screen}`;
}

// 대화 턴 글(main.js) · 에이전트/모델 표 · 세션 정렬 -----------------------------------------
const EFFORT_LABELS = new Map([
  ["low", "낮음"], ["medium", "중간"], ["high", "높음"], ["xhigh", "엑스트라"], ["max", "최대"],
]);
export const effortLabel = (v) => EFFORT_LABELS.get(v || "") || v || "";

const DEFAULT_CLAUDE_MODELS = [
  ["opus", "Opus 5.5"],
  ["fable", "Fable 5.2"],
  ["sonnet", "Sonnet 5.5"],
  ["haiku", "Haiku 5.5"],
];
const DEFAULT_AGY_FAMILIES = [
  ["gemini-4-neon", "Gemini 4 Neon", "Gemini 4 Neon", ["low", "medium", "high", "xhigh"], "high"],
  ["gemini-4-carbon", "Gemini 4 Carbon", "Gemini 4 Carbon", ["low", "medium", "high"], "high"],
  ["gemini-4-hydrogen", "Gemini 4 Hydrogen", "Gemini 4 Hydrogen", ["low", "medium", "high", "xhigh"], "high"],
  ["gemini-pro-orchestrator-neon", "Orchestrator (Neon)", "Orchestrator (Neon)", [], ""],
  ["gemini-pro-orchestrator", "Orchestrator (Carbon)", "Orchestrator (Carbon)", [], ""],
  ["gemini-pro-orchestrator-argon", "Orchestrator (Argon)", "Orchestrator (Argon)", [], ""],
  ["claude-opus-5-5", "Claude Opus 5.5", "Opus 5.5", ["low", "medium", "high"], "medium"],
  ["claude-sonnet-5-5", "Claude Sonnet 5.5", "Sonnet 5.5", ["low", "medium", "high"], "medium"],
];

let activeClaude = DEFAULT_CLAUDE_MODELS;
let activeAgy = DEFAULT_AGY_FAMILIES;
export const AGY_FAMILIES = DEFAULT_AGY_FAMILIES;
const expandAgy = (fams) => fams.flatMap(([fam, label, _short, effs]) => (
  effs.length ? effs.map((e) => [`${fam}-${e}`, `${label} (${effortLabel(e)})`]) : [[fam, label]]
));
export const ENGINE_MODELS = {
  claude: DEFAULT_CLAUDE_MODELS,
  agy: expandAgy(DEFAULT_AGY_FAMILIES),
};
export const getClaudeModels = () => activeClaude;
export const getAgyFamilies = () => activeAgy;
export const getEngineModels = (eng) => (eng === "agy" ? expandAgy(activeAgy) : activeClaude);

const MODEL_SHORT = new Map();
function rebuildModelShort() {
  MODEL_SHORT.clear();
  for (const r of activeClaude) MODEL_SHORT.set(r[0], r[1]);
  for (const r of activeAgy) {
    const fam = r[0], short = r[2], effs = r[3];
    if (effs.length) {
      for (const e of effs) MODEL_SHORT.set(`${fam}-${e}`, short);
    } else {
      MODEL_SHORT.set(fam, short);
    }
  }
}
rebuildModelShort();

export function applyModelCatalog(catalog) {
  if (!catalog || typeof catalog !== "object") return;
  if (Array.isArray(catalog.claude) && catalog.claude.length) {
    const nextC = catalog.claude
      .filter((r) => r && typeof r.id === "string" && r.id)
      .map((r) => [r.id, r.label || r.id]);
    if (nextC.length) activeClaude = nextC;
  }
  if (Array.isArray(catalog.agy) && catalog.agy.length) {
    const nextA = catalog.agy
      .filter((r) => r && typeof r.family === "string" && r.family)
      .map((r) => [
        r.family,
        r.label || r.family,
        r.short || r.label || r.family,
        Array.isArray(r.efforts) ? r.efforts : [],
        typeof r.default_effort === "string" ? r.default_effort : "",
      ]);
    if (nextA.length) activeAgy = nextA;
  }
  rebuildModelShort();
}

export const shortModel = (m) => MODEL_SHORT.get(m) || m || "";
export const engineLabel = (e) => (e === "agy" ? "Antigravity" : "Claude");

export function splitAgyModel(id) {
  for (const [fam, _label, _short, effs, defEff] of activeAgy) {
    if (!effs.length && id === fam) return { family: fam, effort: "", defaultEffort: "" };
    for (const e of effs) {
      if (id === `${fam}-${e}`) return { family: fam, effort: e, defaultEffort: defEff };
    }
  }
  const fb = activeAgy.find((r) => r[0] === "gemini-4-carbon") || activeAgy[0];
  return { family: fb[0], effort: fb[4] || "high", defaultEffort: fb[4] || "high" };
}

export function resolveAgyModel(family, effort) {
  const fb = activeAgy.find((r) => r[0] === "gemini-4-carbon") || activeAgy[0];
  const row = activeAgy.find((r) => r[0] === family) || fb;
  const fam = row[0], effs = row[3], defEff = row[4];
  if (!effs.length) return fam;
  const picked = effs.includes(effort) ? effort : defEff;
  return `${fam}-${picked}`;
}

const CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"];
export function engineEfforts(engine, model) {
  if (engine === "agy") {
    const { family } = splitAgyModel(model);
    const row = activeAgy.find((r) => r[0] === family);
    return (row ? row[3] : []).map((e) => [e, effortLabel(e)]);
  }
  return CLAUDE_EFFORTS.map((e) => [e, effortLabel(e)]);
}

const CLAUDE_MODES = [["auto", "자동"], ["acceptEdits", "편집 허용"], ["plan", "계획"]];
const AGY_MODES = [["auto", "자동"], ["accept-edits", "편집 허용"], ["plan", "계획"]];
export const engineModes = (engine) => (engine === "agy" ? AGY_MODES : CLAUDE_MODES);
export const modeLabel = (m) => (m === "acceptEdits" || m === "accept-edits" ? "편집 허용"
  : m === "plan" ? "계획" : m === "auto" || !m ? "자동" : m);

export function sortSessions(sessions) {
  const rank = (s) => (s.archived ? 2 : s.pinned ? 0 : 1);
  return [...(sessions || [])].sort((a, b) => {
    const r = rank(a) - rank(b);
    if (r) return r;
    const ua = a.updated || a.created || "", ub = b.updated || b.created || "";
    return ua < ub ? 1 : ua > ub ? -1 : 0;
  });
}

const TURN = { running: "실행중", answered: "답 완료", background: "백그라운드 대기", stopping: "중지 중",
  stopped: "중지됨", failed: "실패", interrupted: "중단됨" };
export const turnLabel = (state) => (state === "done" ? "" : TURN[state] || state);  // 끝(done)은 쉬는 상태라 비운다(12-15)

export function usageText(usage) {  // 이번 턴 몫. 입력은 캐시 읽기 · 쓰기를 더한 값, 모델 이름은 여럿일 때만(하나면 머리줄에 있음)
  const input = (u) => (u.inputTokens ?? 0) + (u.cacheReadInputTokens ?? 0) + (u.cacheCreationInputTokens ?? 0);
  const rows = Object.entries(usage || {}).map(([m, u]) => [m, `입력 ${input(u)} · 출력 ${u.outputTokens ?? 0}`]);
  if (rows.length < 2) return rows.length ? `토큰 ${rows[0][1]}` : "";
  return `토큰: ${rows.map(([m, t]) => `${m} ${t}`).join(" / ")}`;
}

const DATE_FMT = new Intl.DateTimeFormat("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "long" });
const TIME_FMT = new Intl.DateTimeFormat("ko-KR", { hour: "numeric", minute: "2-digit" });
const CLOCK_FMT = new Intl.DateTimeFormat("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const DAY_FMT = new Intl.DateTimeFormat("ko-KR", { month: "2-digit", day: "2-digit" });

export function dateKey(t) {
  if (!t) return "";
  const d = new Date(t);
  if (Number.isNaN(d.getTime())) return "";
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function dateLabel(t) {
  if (!t) return "";
  const d = new Date(t);
  return Number.isNaN(d.getTime()) ? "" : DATE_FMT.format(d);
}

export function timeLabel(t) {
  if (!t) return "";
  const d = new Date(t);
  return Number.isNaN(d.getTime()) ? "" : TIME_FMT.format(d);
}

export function clockLabel(t, now = Date.now()) {  // 기록 줄 시각(조각 24): 오늘 = 시:분, 어제 = "어제 시:분", 그 전 = 월. 일. 시:분
  const key = dateKey(t);
  if (!key) return "";
  const hm = CLOCK_FMT.format(new Date(t));
  if (key === dateKey(now)) return hm;
  return key === dateKey(now - 864e5) ? `어제 ${hm}` : `${DAY_FMT.format(new Date(t))} ${hm}`;
}

// 사용 한도(GET /api/sessions의 limits) ---------------------------------------------
const WINDOW = { five_hour: "Day", seven_day: "Week", seven_day_opus: "Opus", seven_day_sonnet: "Sonnet" };  // 모델별 주간은 이름만(여는 창)
const ORDER = ["five_hour", "seven_day"];

export const windowLabel = (key) => WINDOW[key] ?? (/fable/i.test(key) ? "Fable" : key);
export const limitLevel = (pct) => (pct == null ? "" : pct >= 85 ? "bad" : pct >= 60 ? "warn" : "");

export function limitView(limits, nowSec) {  // 리셋 시각이 지난 창은 그 뒤 값을 모르므로 null
  const wins = limits?.windows || {};
  const rank = (k) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
  const rows = Object.keys(wins).sort((a, b) => rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0))  // 나머지는 이름 순(로케일 무관)
    .map((key) => {
      const w = wins[key], fresh = w.resetsAt == null || w.resetsAt > nowSec;
      const pct = w.utilization != null && fresh ? Math.round(w.utilization * 100) : null;
      return { key, label: windowLabel(key), pct, level: limitLevel(pct), reset: fresh ? w.resetsAt : null, status: w.status };
    });
  const week = rows.find((r) => r.key === "seven_day"), head = rows.filter((r) => ORDER.includes(r.key));  // 머리줄 칸: 5시간 · 주간
  const resets = head.map((r) => r.reset).filter((t) => t != null);
  return { pct: week ? week.pct : null, level: week ? week.level : "", seen: limits?.seen ?? null, rows, head,
    reset: resets.length ? Math.min(...resets) : null };  // 칸의 Reset = 두 창 중 가까운 리셋
}

// 알림 · 한눈에 ---------------------------------------------------------------------
const GATE = new Map([["sample_gate", "cond"], ["gallery", "judge"]]);  // 합성 흐름이 멈춘 단계 -> 그 단계 칸(조각 18)
const hrefOf = (r) => (r.flow === "public_docs" ? `#docs/${r.id}` : `#design/detect/${(r.status === "waiting" && GATE.get(r.node)) || "run"}`);
const within = (iso, now, ms) => Boolean(iso) && now - Date.parse(iso) < ms;
const isToday = (iso, now) => Boolean(iso) && new Date(iso).toDateString() === new Date(now).toDateString();
const flowLabel = (flows, r) => (flows || []).find((f) => f.name === r.flow)?.label || r.label || r.flow;
const resumable = (r) => ENDED_BAD.has(r.status) && r.resumable;
const ownedJobs = (runs) => new Set(runs.flatMap((r) => r.job_ids || []));  // 실행이 띄운 작업: 따로 줄 · 알림 없이 그 실행 줄로
const overall = (j) => {  // 묶음 작업(2D 생성 24장씩)의 진행 글 앞 'i/전체'면 전체 중 비율, 아니면 작업 진행 값
  const m = /^(\d+)\/(\d+)\b/.exec(j.msg || "");
  return m && +m[2] ? m[1] / m[2] : j.progress ?? null;
};
const runTitle = (flows, r, what) => (what ? `[${flowLabel(flows, r)}] ${what}` : flowLabel(flows, r));  // 흐름 이름은 대괄호, 뒤에 단계 · 상태(조각 93)
// Overview 줄(조각 99): 흐름 이름 · 단계를 따로(흐름 이름은 흐린 글), 아이콘 · 기능 색(fn: docs · design)
const flowParts = (flows, r, what) => ({ flow: flowLabel(flows, r), what: what || "", ...(r.flow === "public_docs" ? { icon: "doc", fn: "docs" } : { icon: "cube", fn: "design" }) });
const stepOf = (flows, r) => (flows || []).find((f) => f.name === r.flow)?.steps.find((s) => s[0] === r.node)?.[1] || "";

function loginItems(login) {
  if (!login) return [];
  if (!login.ok) return [{ key: `login:${login.reason}`, kind: "login", title: "로그인 필요", body: login.reason || "", href: "" }];
  return login.warn ? [{ key: `login:${login.warn}`, kind: "login", title: "로그인 만료 임박", body: login.warn, href: "" }] : [];
}

function runItem(r, flows, kind) {  // 승인 대기는 그 단계 이름이 제목(같은 말을 두 번 쓰지 않음)
  const step = stepOf(flows, r), approve = kind === "approve";
  const what = approve ? step || "승인 대기" : { resume: "이어 하기", runfail: "실패" }[kind];
  const key = approve ? `run:${r.id}:waiting:${r.node}:${r.attempt}` : `run:${r.id}:${r.status}`;
  return { key, kind, title: runTitle(flows, r, what), ...flowParts(flows, r, what), run: r.id, href: hrefOf(r), time: r.ended || r.created,
    body: [approve ? "" : step, r.reason || ""].filter(Boolean).join(" · ") };
}

export function notices({ runs = [], flows = [], jobs = [], blocks = [], sessions = [], login = null, now = Date.now() } = {}) {
  const name = (sid) => sessions.find((s) => s.id === sid)?.name || String(sid || "").slice(0, 8), owned = ownedJobs(runs);
  return [
    ...loginItems(login),
    ...runs.filter((r) => r.status === "waiting").map((r) => runItem(r, flows, "approve")),
    ...runs.filter(resumable).map((r) => runItem(r, flows, "resume")),
    ...runs.filter((r) => r.status === "failed" && !r.resumable && within(r.ended, now, DAY)).map((r) => runItem(r, flows, "runfail")),
    ...jobs.filter((j) => j.status === "failed" && !owned.has(j.id) && within(j.ended, now, DAY)).map((j) => ({ key: `job:${j.id}`, kind: "jobfail",
      title: `작업 실패 · ${j.label}`, body: j.reason || "", href: "#jobs", job: j.id, time: j.ended })),
    ...blocks.filter((b) => b.decision === "deny" && within(b.t, now, DAY)).map((b) => ({ key: `block:${b.id}`, kind: "blocked",
      title: `막힌 명령 · ${b.tool}`, body: `${name(b.session)} · ${b.summary}`, href: "#log", time: b.t })),
  ];
}

// 한눈에(조각 21): 위 3칸 · 할 일 묶음 · 최근 작업 · 최근 세션
export const BILL = { sub: "구독", key1: "API 키 1", key2: "API 키 2" };
const DEFAULT_BILL = { ...BILL };
export function applyKeyLabels(labels) {
  BILL.key1 = typeof labels?.key1 === "string" && labels.key1.trim() ? labels.key1.trim() : DEFAULT_BILL.key1;
  BILL.key2 = typeof labels?.key2 === "string" && labels.key2.trim() ? labels.key2.trim() : DEFAULT_BILL.key2;
}
export const billingLabel = (code) => (
  code === "key1" ? BILL.key1 : code === "key2" ? BILL.key2 : code === "sub" ? BILL.sub : (code || BILL.sub)
);
const GEN_TOOLS = new Set(["zimage_gen", "video_compose"]);  // 이미지 · 비디오 생성
const PREVIEW = new Set(["body_preview", "m3d_preview", "cond_look"]);  // 그림 조작마다 도는 미리보기: 최근 작업에서 뺌
const FEED_MAX = 8, WEEK = 7 * DAY;
const TAG = { approve: ["승인 필요", "wait"], judge: ["검수 대기", "wait"], resume: ["이어 하기", "bad"], login: ["로그인", "info"],
  blocked: ["막힘", "bad"], runfail: ["실패", "bad"], jobfail: ["실패", "bad"] };
const iconOf = (tool) => (tool === "docs_convert" ? "doc" : GEN_TOOLS.has(tool) || /^(m3d|body)_/.test(String(tool)) ? "cube" : "list");

function groupTodo(todo) {  // 같은 종류 · 같은 제목(흐름 · 단계)은 한 줄, 줄을 누르면 첫 건의 칸으로
  const out = new Map();
  for (const n of todo) {
    const key = `${n.kind}:${n.title}`;
    if (out.has(key)) out.get(key).items.push(n);
    else out.set(key, { key, kind: n.kind, title: n.title, flow: n.flow || "", what: n.what || "", icon: n.icon || (n.kind === "jobfail" ? "list" : "shield"), fn: n.fn || "", href: n.href, items: [n] });
  }
  return [...out.values()].map((g) => {
    const judge = g.href.endsWith("/judge"), n = g.items.length;
    const href = n > 1 && g.href.startsWith("#docs/") ? "#docs" : g.href;  // 공공문서 여럿이면 작업 목록
    return { ...g, href, n, tag: TAG[judge ? "judge" : g.kind], count: `${n}건${g.kind === "approve" ? " 대기 중" : ""}`,
      body: n === 1 ? g.items[0].body : "" };
  });
}

// 알림 서랍: 종류 탭(있는 것만) + 한눈에와 같은 묶음 줄
const TABS = [["all", "전체", null], ["todo", "할 일", ["approve", "resume"]], ["login", "계정", ["login"]],
  ["fail", "실패", ["runfail", "jobfail"]], ["blocked", "막힘", ["blocked"]]];
export function drawerModel(items, read, tab) {
  const of = (kinds) => (kinds ? items.filter((n) => kinds.includes(n.kind)) : items);
  const tabs = TABS.map(([key, label, kinds]) => ({ key, label, n: of(kinds).length })).filter((t) => t.key === "all" || t.n);
  const cur = tabs.some((t) => t.key === tab) ? tab : "all";
  const rows = groupTodo(of(TABS.find((t) => t[0] === cur)[2])).map((g) => ({ ...g, unread: g.items.some((n) => !read.has(n.key)) }));
  return { tabs, tab: cur, rows, fresh: items.filter((n) => !read.has(n.key)).length };
}

function feedRows({ runs, flows, jobs, now }) {  // 도는 작업 -> 도는 실행 -> 하루 안에 끝난 것(최근 순)
  const FN = { doc: "docs", cube: "design" };
  const jobRow = (j) => ({ key: `job:${j.id}`, kind: "job", icon: iconOf(j.tool), fn: FN[iconOf(j.tool)] || "", title: j.label || j.tool, status: j.status,
    meta: ACTIVE.has(j.status) ? j.msg || "" : "", progress: ACTIVE.has(j.status) ? j.progress ?? null : null, href: "#jobs", job: j.id,
    time: j.ended || j.created });
  const owned = ownedJobs(runs);
  const runRow = (r) => {  // 도는 실행은 지금 도는 제 작업의 글 · 막대를 씀
    const step = stepOf(flows, r), live = ACTIVE.has(r.status) && jobs.find((j) => ACTIVE.has(j.status) && r.job_ids?.includes(j.id));
    return { key: `run:${r.id}`, kind: "run", ...flowParts(flows, r, step), status: r.status,
      title: runTitle(flows, r, step), meta: live?.msg || "",  // 끝난 줄의 까닭 글(GPU 메모리 부족 등)은 안 보임, 줄을 누르면 그 칸에
      progress: live ? overall(live) : null,
      href: hrefOf(r), run: r.id, time: r.ended || r.created };
  };
  const js = jobs.filter((j) => !PREVIEW.has(j.tool) && !owned.has(j.id)), rs = runs.filter((r) => r.status !== "waiting" && !resumable(r));  // 멈춤 · 이어 하기는 할 일에
  const ended = [...js.filter((j) => !ACTIVE.has(j.status) && within(j.ended, now, DAY)).map(jobRow),
    ...rs.filter((r) => !ACTIVE.has(r.status) && within(r.ended, now, DAY)).map(runRow)]
    .sort((a, b) => Date.parse(b.time) - Date.parse(a.time));
  return [...js.filter((j) => ACTIVE.has(j.status)).map(jobRow),
    ...rs.filter((r) => ACTIVE.has(r.status)).map(runRow), ...ended].slice(0, FEED_MAX);
}

export function homeModel({ runs = [], flows = [], jobs = [], blocks = [], sessions = [], login = null, now = Date.now() } = {}) {
  const count = (xs, f) => xs.filter(f).length, on = (r) => ACTIVE.has(r.status);
  const synth = runs.filter((r) => r.flow === "yolo_synth"), docs = runs.filter((r) => r.flow === "public_docs");
  const open = sortSessions(sessions).filter((s) => !s.archived);
  const groups = groupTodo(notices({ runs, flows, login, now }).filter((n) => n.kind !== "runfail"));  // 하루 안의 실패는 최근 작업에
  const today = count(blocks, (b) => b.decision === "deny" && isToday(b.t, now));
  if (today) groups.push({ key: "blocked-today", kind: "blocked", title: "오늘 막힌 명령", flow: "", what: "", icon: "shield", fn: "", href: "#log", items: [], n: today,
    tag: TAG.blocked, count: `${today}건`, body: "" });
  return {
    kpis: [  // 왼쪽 메뉴와 같은 셋(이름 · 아이콘 · 가는 곳). 2D 생성 · 영상 작업은 최근 작업에만
      { key: "design", title: "Design", icon: "cube", href: "#design/detect", sign: "plus", go: "새 합성",
        stats: [[count(synth, on), "진행 중"], [count(synth, (r) => r.status === "waiting"), "판정 대기"]] },
      { key: "docs", title: "Docs", icon: "doc", href: "#docs/new", sign: "plus", go: "새 문서",
        stats: [[count(docs, (r) => on(r) || r.status === "waiting"), "진행 중"],
          [count(docs, (r) => r.status === "done" && within(r.ended, now, WEEK)), "최근 7일 완료"]] },
      { key: "chat", title: "Chat", icon: "chat", href: "#chat", sign: "plus", go: "새 대화",
        stats: [[open.length, "활성"], [count(open, (s) => s.status === "running"), "응답 중"]] },
    ],
    groups,
    feed: feedRows({ runs, flows, jobs, now }),
    sessions: open.slice(0, 8).map((s) => ({ ...s, mark: s.engine === "agy" ? "agy" : "claude", meta: engineLabel(s.engine) })),  // 카드의 엔진 마크 · 그 이름(조각 99)
  };
}

// 메뉴 표 ---------------------------------------------------------------------------
export function navBadges({ runs = [], jobs = [], sessions = [], gate = null, blocks = [], now = Date.now() } = {}) {
  const flow = (name) => {
    const mine = runs.filter((r) => r.flow === name);
    if (mine.some((r) => r.status === "waiting")) return ["승인 대기", "wait"];
    if (mine.some((r) => ACTIVE.has(r.status))) return ["실행중", "info"];
    return mine.some(resumable) ? ["이어 하기", "bad"] : null;
  };
  const count = (n, text, cls) => (n ? [`${text} ${n}`, cls] : null);
  const active = jobs.filter((j) => ACTIVE.has(j.status));
  return {
    docs: flow("public_docs"),
    design: flow("yolo_synth") || count(active.filter((j) => /^(m3d|body)_/.test(String(j.tool))).length, "실행중", "info"),
    jobs: count(active.length, "실행중", "info"),
    chat: count(sessions.filter((s) => s.status === "running").length, "실행중", "info"),
    rules: count(gate?.off?.length || 0, "끔", "bad"),
    log: count(blocks.filter((b) => isToday(b.t, now)).length, "오늘 막힘", ""),
  };
}

// 공공문서 실행 입력(조각 17, 값 검사는 서버 flows.FLOWS public_docs 칸) ---------------------------------------------
// 로고 · 팀 · 작성자(조각 70)는 발표 자료의 표지에만: 문서면 빈 값
// 작업 방식 = 고른 형태(ppt -> .pptx, doc -> .docx)의 서식 파일이 있는지, 등급 = 올린 파일 중 가장 높은 등급(파일이 없으면 칸 없음)
export function docsInput(format, files, base) {  // base = { project, request, max_pages, logo, team, author }
  const ext = format === "ppt" ? ".pptx" : ".docx";
  const edit = files.some((f) => f.kind === "template" && f.name.toLowerCase().endsWith(ext));
  const grade = ["internal", "public"].find((g) => files.some((f) => f.grade === g));
  const cover = { logo: Boolean(base.logo), team: base.team || "", author: base.author || "" };  // PPT · DOCX 모두(조각 105)
  return { ...base, ...cover, slides: format === "ppt", mode: edit ? "기존 서식 편집" : "새로 작성", ...(grade ? { grade } : {}) };
}

export function filterSlash(names, query = "") {  // 접두사 일치 우선 + 부분 일치 전부 반환
  const xs = Array.isArray(names) ? names : [];
  const q = String(query || "").trim().toLowerCase();
  if (!q) return [...xs];
  const pre = [], sub = [];
  for (const n of xs) {
    const low = n.toLowerCase();
    if (low.startsWith(q)) pre.push(n);
    else if (low.includes(q)) sub.push(n);
  }
  return [...pre, ...sub];
}
