// 화면 틀: 주소(#home · #arch/… · #design · #design/detect/<단계> · #docs · #chat/<id> · #jobs · #rules · #log)에 맞춰 화면 하나만 보이고,
// 메뉴 표 · 사용 한도 · 알림 서랍 · 한눈에를 그린다. 계산은 model.js, 수는 서버가 준 값만. 글은 textContent로만
// 모듈 칸(details#jobs · #rules)은 보이는 화면의 것만 펼친다: 각 모듈은 펼쳐 있을 때만 받는다. Docs 작성창 · 실행 카드는 docs.js · runs.js(화면을 열 때 받음)
import { parseRoute, limitView, notices, drawerModel, homeModel, navBadges, sortSessions, BILL, applyKeyLabels } from "/static/model.js";
import { setupArch } from "/static/arch.js";
import { el, icon, request, choose as chooseJob } from "/static/jobs.js";
import { scope, route as openDocs, refresh as refreshRuns } from "/static/runs.js";
import { setCond } from "/static/docs.js";
import { showGen, choose as chooseGen, runStep } from "/static/gen.js";

const $ = (id) => document.getElementById(id);
const SECTION = { home: "scr-home", arch: "scr-arch", design: "scr-design", docs: "scr-docs", chat: "chat",
  jobs: "scr-jobs", rules: "scr-rules", log: "scr-rules" };
const NAME = { home: "Overview", arch: "구조", design: "Design", docs: "Docs", chat: "Chat", jobs: "작업", rules: "규칙",
  log: "기록" };
const PANEL = { jobs: "jobs", rules: "rules", log: "rules" };
const RUN = { running: "실행중", stopping: "취소 중", waiting: "승인 대기", done: "종료", failed: "실패", cancelled: "취소됨",
  interrupted: "중단됨" };
const PILL = { waiting: "wait", running: "info", stopping: "info", failed: "bad", interrupted: "bad", done: "ok" };
const LIMIT_STATUS = { allowed_warning: "경고", rejected: "막힘" };
const READ_KEY = "agent_dash.read", POLL_MS = 15000, LIMIT_MS = 10000;

const st = { route: { screen: "home" }, list: null, current: null, wf: null, jobs: null, blocks: [] };
const view = $("view"), nav = $("nav"), notif = $("notif"), pop = $("limit-pop");
const arch = setupArch({ root: $("scr-arch"), setDocsCond: setCond, icon });  // 구조 화면의 Docs 고리: 문서 형태 · 목적

function link(cls, text, hash) {  // 같은 페이지(/) 안 주소만
  const a = el("a", cls, text);
  a.href = "/";
  a.hash = hash;
  return a;
}
const pill = (status, table) => el("span", `pill ${PILL[status] || "mut"}`, table[status] || status);
const clock = (t) => (t ? new Date(t).toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit",
  minute: "2-digit", hour12: false }) : "");
const ctx = () => ({ runs: st.wf?.runs || [], flows: st.wf?.flows || [], jobs: st.jobs?.jobs || [], blocks: st.blocks,
  sessions: st.list?.sessions || [], login: st.list?.login || null, gate: st.list?.gate || null, now: Date.now() });

async function getJSON(path) {
  try {
    const r = await request(path);
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

// 주소 -> 화면 ------------------------------------------------------------------------
function show() {
  const r = parseRoute(location.hash), prev = st.route, screen = r.screen;
  st.route = r;
  for (const id of new Set(Object.values(SECTION))) $(id).hidden = SECTION[screen] !== id;
  document.body.className = `s-${screen}`;
  for (const a of nav.querySelectorAll(".nv")) a.ariaCurrent = a.dataset.s === screen ? "page" : null;
  if (screen === "docs") {
    scope("public_docs");  // 작업 카드(runs.js)는 공공문서만(합성 흐름은 Yolo Detect 실행 칸)
    openDocs(r.page);  // 페이지: 새로 만들기 · 그 작업(왼쪽 목록은 늘, 조각 49)
  }
  for (const id of ["jobs", "rules"]) if ($(id).open !== (PANEL[screen] === id)) $(id).open = PANEL[screen] === id;
  if (screen === "docs") $("scr-docs").dispatchEvent(new Event("show"));  // docs.js: 목록을 받는다
  $("scr-rules").classList.toggle("only-log", screen === "log");
  $("scr-rules").classList.toggle("only-rules", screen === "rules");
  for (const a of document.querySelectorAll(".tabs a")) a.ariaCurrent = a.dataset.t === r.tab ? "page" : null;
  $("head-tabs").hidden = $("detect-steps").hidden = !r.step;  // Design 항목 안에서만: 항목 이름 · 단계 줄(12-16 반응형)
  if (screen === "design") {  // Yolo Detect(조각 16 · 18): 자세 · 조건은 합성 칸(#synth), 판정 · 실행 전체는 실행 칸. 샘플 두 장은 조건의 그림 자리(gen.js)
    const synth = r.step === "pose" || r.step === "cond", start = r.step === "start";
    $("design-pick").hidden = Boolean(r.step);  // #design = 항목 고르는 화면
    $("synth").dataset.step = r.step || "";  // synth.js · main.css가 칸을 안다(자세: 그림 · 조절 칸, 조건: 그림 · 카드)
    $("design-start").hidden = !start;  // 쓴 자세 목록 · [새로 만들기]
    $("synth").hidden = !synth;
    $("design-2d").hidden = synth || start || !r.step;
    if (synth || start) $("synth").dispatchEvent(new Event("show"));  // synth.js: 처음이면 설정, 조건이면 카드를 새로 채움, 자세면 쓴 자세
    if (r.step && !start && r.step !== "pose") showGen(r.step);  // gen.js: 그 단계의 실행 목록 · 진행 · 판정 보기(run이면 실행 전체)
    drawSteps();
  }
  if (screen === "arch") arch.show(r);
  view.classList.toggle("flowMode", screen === "arch" && arch.flow());
  if (screen !== prev.screen || r.step !== prev.step) view.scrollTop = 0;  // Yolo Detect 단계를 옮겨도 맨 위
  if (screen !== prev.screen) $("dock-err").hidden = true;  // 다른 화면에서 막힌 요청의 줄(main.js)은 화면을 옮기면 닫는다
  drawHead();
  drawHome();
  if (screen === "home" && prev.screen !== "home") poll();  // 들어올 때 새로 받는다: 방금 멈춘 작업이 도는 것으로 보이지 않게
  setMenu(false);
}

// 머리줄 `<`: 구조의 이전 단계(Docs는 왼쪽 목록이 대신)
const backOf = (r) => r.screen === "arch" ? arch.backHash() : "";

function drawHead() {  // 머리줄: 경로(구조는 단계마다) · 이전 단계 · 전체 흐름보기
  const r = st.route, crumb = $("crumb");
  if (r.screen === "arch") {
    const bc = el("nav", "bc");
    bc.ariaLabel = "구조 경로";
    arch.crumbs().forEach(([text, hash], i) => {
      if (i) {
        const sep = el("span", "sep", "/");
        sep.ariaHidden = "true";
        bc.append(sep);
      }
      const item = hash ? link("", text, hash) : el("span", "cur", text);
      if (!hash) item.ariaCurrent = "page";
      bc.append(item);
    });
    crumb.replaceChildren(bc);
    bc.scrollLeft = bc.scrollWidth;  // 좁은 화면: 지금 단계가 보이게 끝으로
  } else {
    crumb.replaceChildren(r.screen === "design" && r.step ? link("", NAME.design, "#design") : NAME[r.screen]);  // 칸 안에서는 고르는 화면으로 가는 고리
  }
  $("back-btn").hidden = !backOf(r);
  $("flow-toggle").hidden = r.screen !== "arch";
  $("flow-chk").checked = r.screen === "arch" && arch.flow();
  $("flow-toggle").classList.toggle("on", $("flow-chk").checked);
}

// 열고 닫기: 폰 메뉴 · 알림 서랍 · 한도 창 ----------------------------------------------------
const scrimSync = () => { $("scrim").hidden = !(nav.classList.contains("open") || notif.classList.contains("open")); };
function setMenu(on) {
  nav.classList.toggle("open", on);
  $("menu-btn").ariaExpanded = String(on);
  scrimSync();
}
function setNotif(on) {
  notif.classList.toggle("open", on);
  $("bell").ariaExpanded = String(on);
  scrimSync();
  if (on) {
    notifTab = "all";  // 열 때마다 전체부터
    drawNotices();
    notif.focus();
  }
}
function setPop(on) {
  pop.hidden = !on;
  $("limit-pill").ariaExpanded = String(on);
  drawLimits();
}
function closeAll() {
  setMenu(false);
  setNotif(false);
  setPop(false);
}

// 사용 한도: 칸은 5시간 · 주간 두 줄 + Reset · 누르면 창마다 ------------------------------------
function limBits(w) {  // 이름 · 막대 · %(칸과 여는 창이 같이 씀)
  const p = el("progress");
  p.max = 100;
  p.value = Math.min(100, w.pct ?? 0);
  return [el("b", "", w.label), p, el("em", "", w.pct == null ? "—" : `${w.pct}%`)];
}
const hhmm = (sec) => {  // 하루 안이면 시:분, 넘으면 월/일
  const d = new Date(sec * 1000);
  return sec * 1000 - Date.now() < 864e5 ? d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })
    : `${d.getMonth() + 1}/${d.getDate()}`;
};
function drawLimits() {
  const v = limitView(st.limits ?? st.list?.limits, Date.now() / 1000), reset = $("limit-reset");
  $("limit-rows").replaceChildren(...(v.head.length ? v.head.map((w) => {
    const row = el("span", `lim ${w.level}`);
    row.append(...limBits(w));
    return row;
  }) : [el("em", "", "한도 —")]));
  reset.hidden = v.reset == null;
  reset.replaceChildren(...(v.reset == null ? [] : [el("small", "", "Reset"), el("b", "", hhmm(v.reset))]));
  $("limit-pill").ariaLabel = v.head.length ? `Claude 사용 한도 ${v.head.map((w) => `${w.label} ${w.pct ?? "—"}%`).join(" · ")}`
    : "Claude 사용 한도: 받은 값 없음";
  if (pop.hidden) return;
  const rows = v.rows.map((w) => {  // 한 줄 = 이름 · 막대 · % · 리셋. 리셋 날짜 · 경고 · 막힘은 마우스 올림 글, 막힘은 빨강
    const row = el("div", `lrow lim ${w.status === "rejected" ? "bad" : w.level}`);
    row.title = [w.reset ? `리셋 ${clock(w.reset * 1000)}` : "", LIMIT_STATUS[w.status] || ""].filter(Boolean).join(" · ");
    row.append(...limBits(w), el("span", "rs", w.reset ? hhmm(w.reset) : ""));
    return row;
  });
  const head = el("div", "phead");  // 제목 줄: Claude 마크 · Claude · 오른쪽 받은 시각(시:분)
  head.append(icon("claude"), el("b", "", "Claude"), ...(v.seen ? [el("small", "", hhmm(new Date(v.seen).getTime() / 1000))] : []));
  pop.replaceChildren(head, ...(rows.length ? rows : [el("p", "muted", "받은 값 없음")]));
}

async function pollLimits() {  // 탭이 보일 때만(서버가 claude -p "/usage"를 깨움, 토큰 0)
  if (document.visibilityState !== "visible") return;
  const got = await getJSON("/api/limits");
  if (!got) return;
  st.limits = got.limits;
  drawLimits();
}

// 알림: 서버 값으로 만든 항목, 읽음은 이 브라우저에만 ----------------------------------------------
let read = new Set();
try {
  const v = JSON.parse(localStorage.getItem(READ_KEY) || "[]");
  if (Array.isArray(v)) read = new Set(v.filter((x) => typeof x === "string"));
} catch { /* 처음 */ }
function markRead(keys) {
  for (const k of keys) read.add(k);
  try {
    localStorage.setItem(READ_KEY, JSON.stringify([...read].slice(-300)));
  } catch { /* 이번 화면에서만 */ }
  drawNotices();
  drawHome();
}
const pickRun = (id, href) => { if (href.startsWith("#design/detect/")) chooseGen(id); };  // 합성 흐름은 Yolo Detect 실행 칸. 공공문서는 주소(#docs/<id>)가 고른다
function follow(n) {  // 고리가 주소를 바꾸고, 여기서는 그 실행 · 작업을 고른다
  if (n.run) pickRun(n.run, n.href);
  if (n.job) chooseJob(n.job);
  markRead([n.key]);
}

let notifTab = "all";  // 서랍 종류 탭(이 화면에서만)
function drawerRow(g) {  // 한 줄: 안 읽음 점 · 제목(+ 한 건이면 내용) · N건 · 알약. 누르면 그 칸으로 가고 묶음 전체 읽음
  const row = g.href ? link(`nrow${g.unread ? " new" : ""}`, "", g.href) : el("button", `nrow${g.unread ? " new" : ""}`);
  if (!g.href) row.type = "button";
  const t = el("span", "t");
  t.append(el("b", "", g.title));
  if (g.body) t.append(el("small", "", g.body));
  row.append(el("span", "ud"), t, ...(g.n > 1 ? [el("span", "gn", `${g.n}건`)] : []), el("span", `pill ${g.tag[1]}`, g.tag[0]));
  row.addEventListener("click", () => {
    if (g.href) {
      follow(g.items[0]);
      setNotif(false);
    }
    markRead(g.items.map((n) => n.key));
  });
  return row;
}
function drawNotices() {
  const m = drawerModel(notices(ctx()), read, notifTab);
  $("bell-n").hidden = !m.fresh;  // 종은 수 대신 점(수는 읽는 이름에)
  $("bell").ariaLabel = `알림: 안 읽음 ${m.fresh}개`;
  if (!notif.classList.contains("open")) return;
  notifTab = m.tab;
  $("notif-tabs").replaceChildren(...m.tabs.map((t) => {
    const b = el("button", "", `${t.label} ${t.n}`);
    b.type = "button";
    b.ariaPressed = String(t.key === m.tab);
    b.addEventListener("click", () => {
      notifTab = t.key;
      drawNotices();
    });
    return b;
  }));
  $("notif-list").replaceChildren(...(m.rows.length ? m.rows.map(drawerRow) : [el("p", "muted", "처리할 것이 없습니다")]));
}

// 한눈에 ---------------------------------------------------------------------------
function sessionLink(s, cls) {
  const a = link(cls, "", `#chat/${s.id}`);
  const billing = s.engine !== "agy" && s.billing && s.billing !== "sub" ? (BILL[s.billing] || s.billing) : "";
  const note = [
    s.status === "running" ? "응답 중" : "",
    s.handoff ? "이어받기" : "",
    billing,
    s.updated ? clock(s.updated) : "",
  ].filter(Boolean).join(" · ");
  const b = el("b", "", s.name || "(이름 없음)");
  if (s.status === "running") b.prepend(el("i", "rdot"));  // 응답 중 점(조각 23: 글자 ● 대신)
  a.append(b);
  if (note) a.append(el("small", "", note));
  return a;
}

function kpiCard(k) {  // 위 3칸(조각 21): 이름 · 오른쪽 위 시작(+) · 바로가기(→), 수 둘
  const box = el("div", `kpi k-${k.key}`), head = el("div", "kh"), go = link(`kgo ${k.sign}`, "", k.href), nums = el("div", "kv");
  go.ariaLabel = go.title = k.go;
  go.append(icon(k.sign === "plus" ? "plus" : "chev"));
  head.append(icon(k.icon), el("span", "", k.title), go);
  for (const [n, label] of k.stats) {
    const s = el("div");
    s.append(el("b", n ? "" : "z", String(n)), el("small", "", label));
    nums.append(s);
  }
  box.append(head, nums);
  return box;
}

const tip = (e) => Object.assign(e, { title: e.textContent });  // 좁은 칸에서 점이 된 알약의 글(마우스 올림)
function rowIcon(x) {  // 줄 앞 아이콘 칸: 기능(fn)이 있으면 그 기능 색
  const ic = el("span", x.fn ? `hic k-${x.fn}` : "hic");
  ic.append(icon(x.icon));
  return ic;
}
function rowTitle(x) {  // 흐름 이름은 흐린 글로 앞에, 뒤에 단계(조각 99: 대괄호 대신). 흐름이 없으면 제목 그대로
  if (!x.flow || !x.what) return el("b", "", x.title);
  const b = el("b");
  b.append(el("span", "fname", x.flow), x.what);
  return b;
}
function todoRow(g) {  // 같은 흐름 · 단계 = 한 줄: 아이콘 · 제목 · 알약 · N건. 줄을 누르면 첫 건의 칸으로(조각 93: 단추 · 펼침 없음)
  const row = g.href ? link("gsum", "", g.href) : el("div", "gsum"), t = el("span", "t");
  t.append(rowTitle(g));
  if (g.body) t.append(el("small", "", g.body));
  row.append(rowIcon(g), t, tip(el("span", `pill ${g.tag[1]}`, g.tag[0])), el("span", "gn", g.count));
  if (g.href && g.items[0]) row.addEventListener("click", () => follow(g.items[0]));
  return row;
}

const ACTIVE_ROW = new Set(["running", "stopping"]);
function feedRow(f) {  // 최근 작업 한 줄: 아이콘 · 이름(+ 도는 것만 진행 막대 · 진행 글) · 상태 · 시각
  const a = f.href ? link("hrow", "", f.href) : el("div", "hrow"), t = el("span", "t");
  t.append(rowTitle(f));
  if (ACTIVE_ROW.has(f.status)) {  // 도는 것은 막대(값이 없으면 흐르는 막대)
    const bar = el("progress");
    bar.ariaLabel = "진행";
    if (f.progress != null) bar.value = f.progress;
    t.append(bar);
  }
  if (f.meta) t.append(el("small", "", f.meta));
  a.append(rowIcon(f), t, tip(pill(f.status, RUN)), el("span", "tm", clock(f.time)));
  if (f.job) a.addEventListener("click", () => chooseJob(f.job));
  if (f.run) a.addEventListener("click", () => pickRun(f.run, f.href));
  return a;
}

function homeSession(s) {  // 최근 세션 카드: 엔진 마크(그림 조각, 이름은 읽는 글 · 마우스 올림) · 이름 · 시각 · 응답 중
  const a = link("hrow", "", `#chat/${s.id}`), t = el("span", "t"), mark = el("span", `emark ${s.mark}`);
  mark.role = "img";
  mark.ariaLabel = mark.title = s.meta;
  mark.append(icon(`logo-${s.mark}`));
  t.append(el("b", "", s.name || "(이름 없음)"));
  a.append(mark, t);
  if (s.status === "running") a.append(tip(el("span", "pill info", "응답 중")));
  a.append(el("span", "tm", clock(s.updated)));
  return a;
}

function drawHome() {
  if (st.route.screen !== "home") return;
  const m = homeModel(ctx()), waiting = m.groups.reduce((sum, g) => sum + g.n, 0);
  $("home-kpis").replaceChildren(...m.kpis.map(kpiCard));
  $("home-todo-n").textContent = waiting ? String(waiting) : "";
  $("home-todo").replaceChildren(...(m.groups.length ? m.groups.map(todoRow) : [el("p", "muted", "할 일 없음")]));
  $("home-feed").replaceChildren(...(m.feed.length ? m.feed.map(feedRow) : [el("p", "muted", "최근 작업 없음")]));
  $("home-sessions").replaceChildren(...(m.sessions.length ? m.sessions.map(homeSession) : [el("p", "muted", "세션 없음")]));
}

// 메뉴 표 · 메뉴 아래 · 대화 목록 -------------------------------------------------------
function drawBadges() {
  for (const [key, val] of Object.entries(navBadges(ctx()))) {
    const b = $(`b-${key}`);
    b.hidden = !val;
    if (!val) continue;
    b.textContent = val[0];
    b.className = `bdg ${val[1]}`;
  }
}

let slistKey = "", shelfOpen = false, editingSid = null;
document.addEventListener("renamesession", (e) => {
  const id = e.detail?.id;
  if (!id) return;
  editingSid = id;
  slistKey = "";
  drawSlist();
});
function drawSlist() {
  const activeInp = document.activeElement;
  if (editingSid && slistKey !== "" && activeInp?.classList?.contains("sren-inp") && activeInp?.dataset?.sid === editingSid) {
    return;
  }
  const ss = sortSessions(st.list?.sessions || []);
  const focusedSid = st.activeSid ?? st.current;
  const visSet = new Set(st.visibleSids || (st.current ? [st.current] : []));
  const key = JSON.stringify([ss.map((s) => [s.id, s.name, s.engine, s.status, s.billing, s.handoff, s.archived, s.pinned, s.updated]), BILL.key1, BILL.key2, focusedSid, [...visSet], editingSid]);
  if (key === slistKey) return;  // 그대로면 다시 만들지 않는다(펼친 보관함이 닫히지 않게)
  slistKey = key;
  const item = (s) => {
    const isActive = s.id === focusedSid;
    const isOpen = visSet.has(s.id);
    const rowCls = ["srow", s.pinned ? "pinned" : "", isOpen ? "is-open" : "", isActive ? "is-active" : ""].filter(Boolean).join(" ");
    const row = el("div", rowCls);
    if (editingSid === s.id) {
      const inp = document.createElement("input");
      inp.type = "text";
      inp.className = "sren-inp";
      inp.maxLength = 60;
      inp.value = s.name || "";
      inp.dataset.sid = s.id;
      inp.ariaLabel = "세션 이름 변경";
      let settled = false;
      const done = (save) => {
        if (settled) return;
        settled = true;
        const next = inp.value.trim();
        editingSid = null;
        slistKey = "";
        if (save && next && next !== s.name) {
          document.dispatchEvent(new CustomEvent("commitsessionname", { detail: { id: s.id, name: next } }));
        } else {
          drawSlist();
        }
      };
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); done(true); }
        else if (e.key === "Escape") { e.preventDefault(); done(false); }
      });
      inp.addEventListener("blur", () => done(true));
      row.append(inp);
      queueMicrotask(() => { if (inp.isConnected) { inp.focus(); inp.select(); } });
      return row;
    }
    const a = sessionLink(s, "sbtn");
    a.ariaCurrent = isActive ? "true" : null;
    a.draggable = false;
    a.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      document.dispatchEvent(new CustomEvent("sessiondragstart", {
        detail: { id: s.id, name: s.name || "(이름 없음)", x: e.clientX, y: e.clientY, pointerId: e.pointerId },
      }));
    });
    a.addEventListener("click", (e) => {
      if (document.body.dataset.dragClickBlock && Date.now() < Number(document.body.dataset.dragClickBlock)) {
        e.preventDefault();
        return;
      }
      if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey && e.button === 0 && !$("chat").hidden) {
        e.preventDefault();
        document.dispatchEvent(new CustomEvent("sessionpick", { detail: { id: s.id } }));
      }
    });
    const more = el("button", "btn icb ghost smorebtn");
    more.append(icon("more"));
    more.type = "button";
    more.dataset.sid = s.id;
    more.ariaExpanded = "false";
    more.ariaLabel = "세션 설정";
    more.title = "세션 설정";
    more.addEventListener("click", (e) => {
      e.stopPropagation();
      document.dispatchEvent(new CustomEvent("opensettings", { detail: { id: s.id, anchor: more } }));
    });
    row.append(a, more);
    return row;
  };
  const out = ss.filter((s) => !s.archived).map(item), shelf = ss.filter((s) => s.archived);
  if (shelf.length) {
    const d = el("details", "shelf"), sum = el("summary", "lsh");  // 접는 머리(docs/ui.md '접기'): 꺾쇠 · 이름 · 개수
    d.open = shelfOpen;
    d.addEventListener("toggle", () => { shelfOpen = d.open; });
    sum.append(icon("chev"), el("span", "", "보관함"), el("small", "", String(shelf.length)));
    d.append(sum, ...shelf.map(item));
    out.push(d);
  }
  $("slist").replaceChildren(...(out.length ? out : [el("span", "muted", "세션 없음")]));
}

function drawSteps() {  // Yolo Detect 단계 줄: 지금 칸(실행 전체 칸이면 고른 실행의 단계, gen.js runStep)
  if (st.route.screen !== "design") return;
  const now = st.route.step === "run" ? runStep() : st.route.step;
  for (const a of $("detect-steps").children) a.ariaCurrent = a.dataset.step === now ? "step" : null;
}
document.addEventListener("detectstep", drawSteps);  // gen.js: 고른 실행의 단계가 바뀜

document.addEventListener("docsstarted", (e) => {  // docs.js: 시작한 공공문서 실행의 작업 페이지로
  location.hash = `#docs/${encodeURIComponent(e.detail)}`;
  refreshRuns();
});

// 받기: 흐름 · 작업 · 오늘 막힌 명령(15초, 탭이 보일 때). 세션 목록은 main.js가 "sessions"로 넘긴다 ----------------
function drawAll() {
  drawBadges();
  drawNotices();
  drawHome();
  drawLimits();
  drawSlist();
}
async function poll() {
  if (document.visibilityState !== "visible") return;
  const got = await Promise.all([getJSON("/api/workflows"), getJSON("/api/jobs"), getJSON("/api/hook-events?decision=deny&limit=100")]);
  if (got[0]) st.wf = got[0];
  if (got[1]) st.jobs = got[1];
  if (got[2]) st.blocks = got[2].events;
  drawAll();
}
document.addEventListener("sessions", (e) => {
  st.list = e.detail.list;
  if (st.list?.key_labels) applyKeyLabels(st.list.key_labels);
  st.current = e.detail.current;
  st.activeSid = e.detail.activeSid ?? e.detail.current ?? null;
  st.visibleSids = Array.isArray(e.detail.visibleSids)
    ? e.detail.visibleSids
    : (e.detail.current ? [e.detail.current] : []);
  drawAll();
});
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {  // 어느 화면에서나 대화 입력창으로
    e.preventDefault();
    if (st.route.screen !== "chat") {
      addEventListener("hashchange", () => $("text").focus(), { once: true });  // 화면이 바뀐 뒤(저장 물음이 막으면 그대로)
      location.hash = "#chat";
      return;
    }
    $("text").focus();
    return;
  }
  if (e.key !== "Escape") return;
  if (!pop.hidden || notif.classList.contains("open") || nav.classList.contains("open")) return closeAll();
  if (e.target.closest?.("input, textarea, select") || st.route.screen !== "arch") return;
  const back = arch.backHash();
  if (back) location.hash = back;
});
document.addEventListener("click", (e) => {
  if (!pop.hidden && !e.target.closest("#limit-pop, #limit-pill")) setPop(false);
});
$("menu-btn").addEventListener("click", () => setMenu(!nav.classList.contains("open")));
const FOLD_KEY = "agent_dash_nav_mini";  // 메뉴 접기(넓은 화면만): 이 브라우저에 기억. 첫 표시는 boot.js가 그리기 전에
const folded = () => document.documentElement.classList.contains("mini");
function setFold(on) {
  document.documentElement.classList.toggle("mini", on);
  $("nav-fold").ariaPressed = String(on);
  $("nav-fold").ariaLabel = on ? "메뉴 펴기" : "메뉴 접기";
  try {
    localStorage.setItem(FOLD_KEY, on ? "1" : "0");
  } catch { /* 이번 화면에서만 */ }
}
$("nav-fold").addEventListener("click", () => setFold(!folded()));
const THEME_KEY = "agent_dash_theme";  // 화면 색(조각 99): 밝은 화면이 기본, 어두운 화면은 이 브라우저에 기억. 첫 표시는 boot.js가 그리기 전에
const dark = () => document.documentElement.dataset.theme === "dark";
function setTheme(on) {
  if (on) document.documentElement.dataset.theme = "dark";
  else delete document.documentElement.dataset.theme;
  $("theme").ariaPressed = String(on);
  try {
    localStorage.setItem(THEME_KEY, on ? "dark" : "light");
  } catch { /* 이번 화면에서만 */ }
}
$("theme").addEventListener("click", () => setTheme(!dark()));
setTheme(dark());  // boot.js가 붙인 상태로 단추만 맞춤
for (const a of nav.querySelectorAll(".nv")) a.title = a.querySelector(".t b").textContent;  // 접었을 때 이름
setFold(folded());  // boot.js가 붙인 상태로 단추 글만 맞춤
nav.addEventListener("click", (e) => {
  if (!e.target.closest("a.nv")) return;
  setMenu(false);
  setFold(true);
});
$("bell").addEventListener("click", () => setNotif(!notif.classList.contains("open")));
$("notif-close").addEventListener("click", () => {
  setNotif(false);
  $("bell").focus();
});
$("notif-read").addEventListener("click", () => markRead(notices(ctx()).map((n) => n.key)));
$("scrim").addEventListener("click", closeAll);
$("limit-pill").addEventListener("click", () => setPop(pop.hidden));
// 마우스는 올리면 열고 칩 묶음(.stat, 열린 창 포함)을 벗어나면 닫음. 터치 · 키보드는 누르기 그대로
$("limit-pill").addEventListener("pointerenter", (e) => e.pointerType === "mouse" && setPop(true));
$("limit-pill").closest(".stat").addEventListener("pointerleave", (e) => e.pointerType === "mouse" && setPop(false));
$("back-btn").addEventListener("click", () => {
  const back = backOf(st.route);
  if (back) location.hash = back;
});
$("flow-chk").addEventListener("change", () => arch.toggleFlow($("flow-chk").checked));
document.addEventListener("visibilitychange", poll);
document.addEventListener("visibilitychange", pollLimits);
addEventListener("hashchange", show);
matchMedia("(max-width: 760px)").addEventListener("change", () => setMenu(false));  // 메뉴를 연 채 넓어지면 가림막만 남는다
setInterval(poll, POLL_MS);
setInterval(pollLimits, LIMIT_MS);
show();
poll();
pollLimits();
