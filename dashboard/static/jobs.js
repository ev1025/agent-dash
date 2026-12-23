// 조각 5 · 20 · 24 화면: 작업 관제 칸(상태 거르기 · 격리 경고 · 목록 · 진행 막대 · 취소 · 결과 파일 · 출력)
// main.js와 주고받는 것이 없는 독립 모듈. 서버의 글은 글자로만(textContent), 속성은 코드에 적은 값과 숫자 칸 범위뿐
// 흐름 칸(runs.js, 조각 9)이 el · request · 받기 고리(fileLink) · 목록 도우미를, 공공문서 칸(docs.js, 조각 11)이
// el · option · request · 큰 보기(showFiles)를, 판정 칸(gen.js)이 누를 수 있는 목록(pickList · markPick, 조각 14)을 가져다 쓴다
const $ = (id) => document.getElementById(id);
const box = $("jobs"), err = $("jobs-err");
const listBox = $("job-list"), view = $("job-view"), logBox = $("job-log"), bar = $("job-bar");
const STATE = { running: "실행중", stopping: "취소 중", done: "종료", failed: "실패", cancelled: "취소됨", interrupted: "중단됨" };
const ACTIVE = new Set(["running", "stopping"]);
const FAIL = new Set(["failed", "interrupted", "cancelled"]);
const FILTER_LABEL = { all: "전체", active: "실행중", fail: "실패 · 중단" };
const KEEP = 300;  // 기록 줄은 최근 것만

let data = null;     // 마지막 목록(GET /api/jobs)
let chosen = null;   // 보고 있는 작업 id
let after = 0;       // 받은 마지막 기록 번호(seq)
let filter = "all";  // 상태 거르기: all | active | fail
let pollTimer = 0, listKey = "", leaving = false;

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// 아이콘은 이 도우미 하나로(조각 23): 글자 기호(✕ · + · ↓) 대신 index.html의 그림 조각 #i-<이름>
const SVG = "http://www.w3.org/2000/svg";
export function icon(name) {
  const svg = document.createElementNS(SVG, "svg"), use = document.createElementNS(SVG, "use");
  svg.classList.add("i");
  svg.ariaHidden = "true";
  use.href.baseVal = `#i-${name}`;
  svg.append(use);
  return svg;
}

// 확인창은 이 하나로(조각 72, docs/ui.md): 브라우저 기본 confirm() 대신 index.html <dialog id="ask">. 글은 글자로만
// 제목 = 물음 한 문장, 본문 = 까닭 · 되돌릴 수 있나. 지우기 · 멈추기 · 끄기는 danger(빨간 확인 단추). Esc · 취소 단추는 아니오
export function ask(title, body = "", { ok = "확인", cancel = "취소", danger = false } = {}) {
  const box = $("ask");
  if (box.open) return Promise.resolve(false);  // 이미 묻는 중: 새 물음은 아니오
  $("ask-title").textContent = title;
  $("ask-body").textContent = body;
  $("ask-body").hidden = !body;
  $("ask-no").textContent = cancel;
  const go = $("ask-ok");
  go.textContent = ok;
  go.className = danger ? "btn bad" : "btn pri";
  box.returnValue = "";
  box.showModal();
  go.focus();
  return new Promise((resolve) => { box.onclose = () => resolve(box.returnValue === "ok"); });
}

export function option(value, text) {
  const o = el("option", "", text);
  o.value = value;
  return o;
}

const size = (n) => n < 1024 ? `${n}B` : n < 1048576 ? `${(n / 1024).toFixed(1)}KB` : `${(n / 1048576).toFixed(1)}MB`;
export const stamp = (iso) => (iso ? new Date(iso).toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit",
  minute: "2-digit", hour12: false }) : "");
const shown = () => box.open && document.visibilityState === "visible";

// 누를 수 있는 목록(조각 14, 작업 · 흐름 · 2D 실행이 같이 씀): 줄 = 단추(상태 배지 · 이름 · 시각), 고른 줄은 aria-current.
// 위아래 화살표로 줄을 옮기고 Enter · Space로 고른다. 최근 limit개(기본 PICK_N) + 더 보기, 고른 줄이 그 밖이면 그 줄까지 보인다
const PICK_N = 8;
const PILL = { waiting: "wait", running: "info", stopping: "info", failed: "bad", interrupted: "bad", done: "ok" };

// 접는 묶음 머리(Docs 왼쪽 목록, 조각 68): 단추(화살표 · 이름 · 개수). 누르면 그 묶음 줄(rows)을 숨기고, 접은 묶음은 이 브라우저에 남긴다
const FOLD = "agent_dash_docs_fold";
const folds = () => { try { return JSON.parse(localStorage.getItem(FOLD)) || []; } catch { return []; } };
const setFold = (name, open) => {
  try { localStorage.setItem(FOLD, JSON.stringify(folds().filter((x) => x !== name).concat(open ? [] : [name]))); } catch { /* 남기지 못해도 접기는 됨 */ }
};
export const unfold = (name) => setFold(name, true);
export function foldHead(name, tone, rows, total = rows.length) {  // total: 아직 안 받은 줄까지(더 보기)
  const h = el("h3", `lsec ${tone}`), b = el("button", "lsh");
  b.type = "button";
  b.append(icon("chev"), el("span", "", name), el("small", "", String(total)));
  const show = (open) => {
    b.ariaExpanded = String(open);
    for (const r of rows) r.hidden = !open;
  };
  show(!folds().includes(name));
  b.addEventListener("click", () => {
    const open = b.ariaExpanded !== "true";
    setFold(name, open);
    show(open);
  });
  h.append(b);
  return h;
}

export function pickRows(items, chosen, limit) {  // 목록은 서버가 새것 먼저로 준다
  const n = Math.max(limit, items.findIndex((x) => x.id === chosen) + 1);
  return { rows: items.slice(0, n), more: Math.max(0, items.length - n) };
}

export function markPick(box, id) {
  for (const b of box.children) if (b.dataset.id) b.ariaCurrent = b.dataset.id === id ? "true" : null;
}

// 실행 목록 도우미(판정 칸 gen.js · 흐름 칸 runs.js): 고른 실행 조회(1 · 5초)가 받은 것을 목록 조회(10 · 15초)를 기다리지 않고 목록에
export function patchRun(list, r) {  // 그 줄의 상태 · 단계 · 반복 · 기다림만
  const i = list.findIndex((x) => x.id === r.id), keys = ["status", "node", "attempt", "wait"];
  if (i < 0 || keys.every((k) => list[i][k] === r[k])) return list;  // 그대로면 같은 목록(다시 그리지 않음)
  return list.map((x, j) => (j === i ? { ...x, ...Object.fromEntries(keys.filter((k) => k in r).map((k) => [k, r[k]])) } : x));
}

export function withChosen(list, r) {  // 고른 실행 조회가 받은 실행이 목록에 없고 살아 있으면(막 시작 · 판정 대기) 맨 앞 줄로
  if (!r || list.some((x) => x.id === r.id) || !(ACTIVE.has(r.status) || r.status === "waiting")) return list;
  return [r, ...list];
}

export function nextPick(list, id, stale) {  // 목록을 그린 뒤 고를 실행. stale = 지금 고른 것보다 먼저 요청한 목록(막 시작한 실행이 아직 없음)
  if (id && (stale || list.some((r) => r.id === id))) return id;
  return (list.find((r) => r.status === "waiting") || list[0])?.id || null;
}

export function pickList(box, items, chosen, onPick, limit = PICK_N) {  // items = [{ id, status, badge, name, time, title(툴팁, 없어도 됨) }]
  if (!box.dataset.n) {
    box.dataset.n = String(limit);
    box.addEventListener("keydown", (e) => {
      const bs = [...box.children], i = bs.indexOf(document.activeElement), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (i < 0 || !step) return;
      e.preventDefault();
      bs[Math.min(bs.length - 1, Math.max(0, i + step))].focus();
    });
  }
  const focused = document.activeElement?.parentElement === box ? document.activeElement.dataset.id : null;
  const { rows, more } = pickRows(items, chosen, Number(box.dataset.n));
  box.replaceChildren(...rows.map((x) => {
    const b = el("button", "pick");
    b.type = "button";
    b.dataset.id = x.id;
    b.ariaCurrent = x.id === chosen ? "true" : null;
    if (x.title) b.title = x.title;
    b.append(el("span", `pill ${PILL[x.status] || "mut"}`, x.badge), el("span", "nm", x.name), el("span", "tm", x.time));
    b.addEventListener("click", () => onPick(x.id));
    return b;
  }));
  if (more) {
    const b = el("button", "pick more", `더 보기 · ${more}개`);
    b.type = "button";
    b.dataset.id = "";
    b.addEventListener("click", () => {
      const n = Number(box.dataset.n), cur = [...box.children].find((x) => x.ariaCurrent === "true")?.dataset.id ?? null;
      box.dataset.n = String(n + PICK_N);
      pickList(box, items, cur, onPick);
      box.children[n]?.focus();  // 새로 보인 첫 줄
    });
    box.append(b);
  }
  if (focused != null) [...box.children].find((b) => b.dataset.id === focused)?.focus({ preventScroll: true });  // 다시 그려도 보던 줄에(화면은 끌지 않음: 폰에서 누른 줄에 초점이 남아 10초 목록마다 목록 쪽으로 끌려 올라갔다)
}

// 요청: 15초 제한(올리기만 10분). 401이면 입장 화면으로. 거절 문구는 이 칸의 오류 줄에 ------------------
export async function request(path, opt = {}, ms = 15000) {
  const r = await fetch(path, { ...opt, signal: AbortSignal.timeout(ms) });
  if (r.status === 401) {
    leaving = true;
    location.href = "/enter";
    throw new Error("입장 필요");
  }
  return r;
}

function say(text) {
  err.textContent = text;
  err.hidden = !text;
}

async function refused(r) {  // 검사 실패(422)는 목록으로 온다
  const d = (await r.json().catch(() => ({}))).detail;
  say(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : `오류 ${r.status}`);
}

async function send(path, opt, lost, ms) {  // 답(r) 또는 null
  try {
    const r = await request(path, opt, ms);
    if (r.ok) return r;
    await refused(r);
  } catch {
    if (!leaving) say(lost);
  }
  return null;
}

// 목록 ------------------------------------------------------------------------
export function filterJobs(jobs, f) {
  const xs = jobs || [];
  if (f === "active") return xs.filter((j) => ACTIVE.has(j.status));
  if (f === "fail") return xs.filter((j) => FAIL.has(j.status));
  return xs;
}

export function durationText(j) {
  if (!j?.started || !j?.ended) return "";
  const s = Date.parse(j.started), e = Date.parse(j.ended);
  if (!Number.isFinite(s) || !Number.isFinite(e)) return "";
  const sec = Math.max(0, Math.round((e - s) / 1000));
  if (sec < 60) return `${sec}초`;
  const m = Math.floor(sec / 60);
  if (m < 60) return `${m}분 ${sec % 60}초`;
  return `${Math.floor(m / 60)}시간 ${m % 60}분`;
}

async function refresh() {
  const r = await send("/api/jobs", {}, "작업 목록을 받지 못했습니다(연결 확인)");
  if (!r) return;
  data = await r.json();
  drawBar();
  drawList();
}

function drawBar() {  // 거르기 칩의 수 · 격리 경고(꺼짐 · bwrap 없음일 때만)
  const jobs = data.jobs || [];
  const boxChip = $("jobs-stat-box");
  const sb = { off: "격리 꺼짐", missing: "bwrap 없음" }[data.sandbox] || "";
  boxChip.textContent = sb;
  boxChip.hidden = !sb;
  boxChip.title = data.sandbox === "missing" ? "bwrap이 없어 작업을 시작하지 않습니다" : "";
  const counts = { all: jobs.length, active: filterJobs(jobs, "active").length, fail: filterJobs(jobs, "fail").length };
  for (const b of $("jobs-filter").children) {
    const f = b.dataset?.f;
    if (!f) continue;
    const label = FILTER_LABEL[f] || f;
    const c = counts[f] || 0;
    b.textContent = c ? `${label} ${c}` : label;
    b.ariaPressed = String(f === filter);
  }
}

// 칸 폼(작업 · 흐름이 같이 씀): 등록표 칸 -> 입력 요소. 돌려준 [칸 이름, 칸, 요소]를 fillUploads · fieldValues에 넘긴다
export function fieldForm(boxEl, fields, uploads) {
  const out = [];
  boxEl.replaceChildren();
  for (const [key, f] of Object.entries(fields || {})) {
    let input;
    if (f.type === "bool") {
      input = el("input");
      input.type = "checkbox";
      input.checked = Boolean(f.default);
    } else if (f.type === "upload") {
      input = el("select");
    } else if (f.type === "choice") {  // 등록표 목록에서 고른다(폰에서 한글 틀 이름을 치지 않음)
      input = el("select");
      input.replaceChildren(...f.options.map((o) => option(o, o)));
      input.value = f.default;
    } else if (f.type === "text") {  // 글 칸(조각 11): 줄바꿈이 되는 글, 길이는 등록표의 max
      input = el("textarea");
      input.maxLength = f.max;
      input.rows = f.max > 200 ? 4 : 1;
    } else {
      input = el("input");
      input.type = "number";
      input.min = f.min;
      input.max = f.max;
      input.step = f.type === "int" ? "1" : "any";
      input.value = f.default ?? "";
    }
    const label = el("label", f.type === "bool" ? "check" : "stack", f.label);
    label.append(input);
    boxEl.append(label);
    out.push([key, f, input]);
  }
  fillUploads(out, uploads);
  return out;
}

function fillUploads(inputs, uploads) {  // upload 칸의 고르기 목록(올린 파일)
  for (const [, f, input] of inputs) {
    if (f.type !== "upload") continue;
    const keep = input.value;
    input.replaceChildren(...(f.optional ? [option("", "(없음)")] : []),
      ...(uploads || []).map((u) => option(u.name, `${u.name} · ${size(u.size)}`)));
    input.value = keep;
    if (input.selectedIndex < 0) input.selectedIndex = 0;
  }
}

export function fieldValues(inputs) {  // 비운 숫자 칸 · "(없음)"은 보내지 않는다(서버가 기본값)
  return Object.fromEntries(inputs.flatMap(([key, f, input]) => {
    if (f.type === "bool") return [[key, input.checked]];
    if (input.value === "") return [];
    return [[key, f.type === "upload" || f.type === "choice" || f.type === "text" ? input.value : Number(input.value)]];
  }));
}

const rowOf = (j) => ({ id: j.id, status: j.status, name: j.label, time: stamp(j.created),
  badge: ACTIVE.has(j.status) && j.progress != null ? `${Math.round(j.progress * 100)}%` : STATE[j.status] || j.status });

function drawList() {
  const rows = filterJobs(data.jobs, filter);
  $("job-none").hidden = rows.length > 0;
  const key = JSON.stringify([filter, rows.map((j) => [j.id, j.status, j.progress])]);
  if (key !== listKey) {
    listKey = key;
    pickList(listBox, rows.map(rowOf), chosen, choose);
  }
  if (!chosen && shown() && rows.length) {
    choose((rows.find((j) => ACTIVE.has(j.status)) || rows[0]).id);
    return;
  }
  $("job-empty").hidden = Boolean(chosen);
}

// 고른 작업 ----------------------------------------------------------------------
export function choose(id) {  // 화면 틀(shell.js)의 묶음 · 알림 고리도 부른다
  chosen = id;
  after = 0;
  logBox.replaceChildren();
  $("job-files").replaceChildren();
  $("job-files-box").hidden = true;
  $("job-empty").hidden = true;
  view.hidden = false;
  markPick(listBox, id);
  poll();
}

function logLine(cls, text) {
  logBox.append(el("div", cls, text));
  while (logBox.childElementCount > KEEP) logBox.firstElementChild.remove();
  logBox.scrollTop = logBox.scrollHeight;
}

export function fileLink(id, f) {  // 작업 결과 파일 받기 고리(흐름의 승인 상자도 쓴다): 고정 앞부분 + encodeURIComponent 조각뿐
  const a = el("a", "", `${f.path} · ${size(f.size)}`);
  a.href = "/api/jobs/" + encodeURIComponent(id) + "/files/" + f.path.split("/").map(encodeURIComponent).join("/");
  return a;
}

// 결과 파일 줄의 갈래(이름 끝으로 고름): 아이콘 · 색, 화면 보기의 경로 칸 · 요소(조각 39). 속성에는 여기 적은 값만 넣는다
const FILE_KINDS = [{ re: /\.pdf$/i, icon: "doc", cls: "jrow pdf", route: "view", tag: "iframe" },
  { re: /\.pptx?$/i, icon: "doc", cls: "jrow ppt" },
  { re: /\.(png|jpe?g|webp)$/i, icon: "image", cls: "jrow img", route: "image", tag: "img" }, { re: /\.gif$/i, icon: "image", cls: "jrow img" },
  { re: /\.(mp4|webm)$/i, icon: "video", cls: "jrow img", route: "video", tag: "video" }, { re: /\.mov$/i, icon: "video", cls: "jrow img" },
  { re: /\.(txt|md|json|csv|ya?ml|log)$/i, icon: "doc", cls: "jrow", route: "view", tag: "pre" }];
const TEXT_MAX = 1 << 20;  // 글 보기는 1MB까지(더 크면 받기)
const viewBox = $("file-view"), viewBody = $("file-view-body");
let views = [], viewJob = "";  // 볼 수 있는 결과 파일(목록 순서) · 그 작업
let group = [], viewAt = 0;  // 큰 보기에 띄운 묶음 {name, tag, src, link(받기 고리), text?(PDF를 못 여는 브라우저에 보일 글 주소)} · 번호

function fileRow(id, f, name) {  // 결과 파일 한 줄: 종류 아이콘 · 이름 · 크기. 볼 수 있으면 누르면 큰 보기, 아니면 받기(fileLink, 끝에 받기 아이콘)
  const kind = FILE_KINDS.find((k) => k.re.test(f.path)) || { icon: "doc", cls: "jrow" };
  const parts = [icon(kind.icon), el("span", "jname", name), el("span", "jsz", size(f.size))];
  if (kind.tag && !(kind.tag === "pre" && f.size > TEXT_MAX)) {
    const b = el("button", kind.cls), at = views.push({ f, kind }) - 1;
    b.type = "button";
    b.append(...parts);
    b.addEventListener("click", () => showFiles(views.map(jobView), at));
    return b;
  }
  const a = fileLink(id, f);
  a.className = kind.cls;
  a.replaceChildren(...parts, icon("down"));
  return a;
}

function jobView({ f, kind }) {
  const src = "/api/jobs/" + encodeURIComponent(viewJob) + "/" + kind.route + "/" + f.path.split("/").map(encodeURIComponent).join("/");
  return { name: f.path, tag: kind.tag, src, link: fileLink(viewJob, f) };
}

export function showFiles(list, i) {  // 파일 큰 보기(<dialog>, Docs 장 그림 큰 보기와 같은 꼴): 그림 · 영상 · PDF(틀) · 글. 끝에서 다음은 처음으로
  group = list;
  viewAt = (i + group.length) % group.length;
  const v = group[viewAt], bare = v.tag === "iframe" && navigator.pdfViewerEnabled === false;  // 브라우저에 PDF 보기가 없다(폰 크롬 등)
  const asText = !v.node && (v.tag === "pre" || (bare && v.text));
  let m = el(asText ? "pre" : v.tag);
  if (asText) {  // 글은 받아서 글자로
    m.textContent = "읽는 중…";
    request(bare ? v.text : v.src).then((r) => (r.ok ? r.text() : `읽지 못했습니다(${r.status})`)).catch(() => "읽지 못했습니다")
      .then((t) => { m.textContent = t; v.paint?.(m, t); });
  } else if (v.node) {  // 부르는 쪽이 만든 것(Docs 근거 자리, 조각 106)
    m = v.node;
  } else if (bare) {
    m = el("p", "meta", "이 브라우저는 PDF를 화면 안에서 보여 주지 못합니다. 받아서 여세요");
  } else {
    m.src = v.src;
    m.title = v.name;  // 틀 이름(읽기 도구)
    if (v.tag === "img") m.alt = v.name;
    if (v.tag === "video") m.controls = true;
  }
  viewBody.replaceChildren(m);
  $("file-view-no").textContent = group.length > 1 ? `${viewAt + 1} / ${group.length}` : "";
  $("file-view-prev").hidden = $("file-view-next").hidden = group.length < 2;
  $("file-view-name").textContent = v.name;
  const get = v.link;
  get.className = "btn sm";
  get.title = "받기";
  get.replaceChildren(icon("down"));
  $("file-view-get").replaceChildren(get);
  if (!viewBox.open) viewBox.showModal();
}
$("file-view-prev").addEventListener("click", () => showFiles(group, viewAt - 1));
$("file-view-next").addEventListener("click", () => showFiles(group, viewAt + 1));
$("file-view-x").addEventListener("click", () => viewBox.close());
viewBox.addEventListener("click", (e) => { if (e.target === viewBox) viewBox.close(); });  // 바깥(배경)을 누르면 닫힘. Esc는 <dialog>가
viewBox.addEventListener("keydown", (e) => {  // ←/→ 이전 · 다음(영상에 초점이 있으면 영상이 앞뒤로 옮긴다)
  const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (d && e.target.tagName !== "VIDEO") showFiles(group, viewAt + d);
});
viewBox.addEventListener("close", () => viewBody.replaceChildren());  // 닫으면 비운다(영상 멈춤 · 틀 내림)

function drawResult(id, d) {  // 끝난 뒤: 결과 파일 탐색기 목록(도구가 돌려준 값 원문은 보이지 않음, 조각 24)
  const files = d.files || [], rows = [], dirs = new Map();  // 맨 위 파일은 줄, 폴더는 접힌 한 줄 아래에(서버 순서 그대로)
  views = [];
  viewJob = id;
  for (const f of files) {
    const cut = f.path.indexOf("/");
    if (cut < 0) {
      rows.push(fileRow(id, f, f.path));
      continue;
    }
    const dir = f.path.slice(0, cut);
    if (!dirs.has(dir)) {
      dirs.set(dir, { box: el("details"), rows: [], bytes: 0 });
      rows.push(dirs.get(dir).box);
    }
    const g = dirs.get(dir);
    g.rows.push(fileRow(id, f, f.path.slice(cut + 1)));  // 더 깊은 폴더는 이름에 남긴다
    g.bytes += f.size;
  }
  for (const [dir, g] of dirs) {
    const head = el("summary", "jrow");
    head.append(icon("chev"), icon("folder"), el("span", "jname", dir), el("span", "jn", String(g.rows.length)),
      el("span", "jsz", size(g.bytes)));
    g.box.append(head, ...g.rows);
  }
  if (d.files_more) rows.push(el("p", "meta", "파일이 더 있습니다(서버에서 직접)"));
  $("job-files").replaceChildren(...rows);
  $("job-files-sum").textContent = files.length ? `${files.length}개 · ${size(files.reduce((n, f) => n + f.size, 0))}` : "";
  $("job-files-box").hidden = !(files.length || d.files_more);
}

function addEvent(id, ev) {
  const d = ev.data || {};
  if (ev.kind === "progress" && d.msg != null) logLine("", d.msg);
  else if (ev.kind === "stdout") logLine("meta", d.text);
  else if (ev.kind === "stderr") logLine("stderr", d.text);
  else if (ev.kind === "error") logLine("error", d.text);
  else if (ev.kind === "result") drawResult(id, d);
}

function drawHead(j) {
  const pill = $("job-pill");
  pill.className = `pill ${PILL[j.status] || "mut"}`;
  pill.textContent = ACTIVE.has(j.status) && j.progress != null ? `${Math.round(j.progress * 100)}%` : (STATE[j.status] || j.status);
  $("job-title").textContent = j.label;
  $("job-head").textContent = [j.started || j.created ? `시작 ${stamp(j.started || j.created)}` : "", durationText(j),
    j.rc != null && j.rc !== 0 ? `종료 ${j.rc}` : "", j.reason || "", j.sandbox === "off" ? "격리 꺼짐" : ""].filter(Boolean).join(" · ");
  bar.hidden = !ACTIVE.has(j.status) && j.progress == null;
  if (j.progress == null) bar.removeAttribute("value");  // 값 없는 막대
  else bar.value = j.progress;
  const msg = j.status === "interrupted" ? "상황판이 다시 떠서 이 작업은 중단됐습니다" : (j.msg ?? "");
  $("job-msg").textContent = msg;
  $("job-msg").hidden = !msg;
  $("job-cancel").hidden = j.status !== "running";
}

async function poll() {  // 고른 작업이 도는 동안 · 칸이 펼쳐지고 탭이 보일 때만 1초마다(more면 바로)
  clearTimeout(pollTimer);
  const id = chosen;
  if (!id || !shown()) return;
  const r = await send(`/api/jobs/${encodeURIComponent(id)}?after=${after}`, {}, "작업 상태를 받지 못했습니다(연결 확인)");
  if (id !== chosen) return;  // 그사이 다른 작업을 골랐다
  if (!r) {
    pollTimer = setTimeout(poll, 5000);
    return;
  }
  const d = await r.json();
  for (const ev of d.events) {
    if (ev.seq <= after) continue;  // 겹친 조회(취소 · 다시 보임)가 이미 그린 줄: 수로 더하면 뒤 기록을 건너뛴다
    addEvent(id, ev);
    after = ev.seq;
  }
  drawHead(d.job);
  if (d.more) poll();
  else if (ACTIVE.has(d.job.status)) pollTimer = setTimeout(poll, 1000);
  else refresh();  // 끝 상태를 받으면 멈추고 목록을 맞춘다
}

// 누르기 ------------------------------------------------------------------------
$("jobs-filter").addEventListener("click", (e) => {
  const b = e.target?.closest?.("button[data-f]") || (e.target?.dataset?.f ? e.target : null);
  if (!b) return;
  filter = b.dataset.f;
  listKey = "";
  if (data) {
    drawBar();
    drawList();
  }
});

$("job-cancel").addEventListener("click", async () => {
  if (!chosen || !await ask("이 작업을 취소할까요?", "", { ok: "작업 취소", cancel: "닫기", danger: true })) return;
  await send(`/api/jobs/${encodeURIComponent(chosen)}/cancel`, { method: "POST" }, "취소 요청의 답을 받지 못했습니다(연결 확인)");
  refresh();
  poll();
});

box.addEventListener("toggle", () => {
  if (!box.open) return;
  if (data) drawList();
  refresh();
  poll();
});
document.addEventListener("visibilitychange", () => {  // 숨으면 멈추고(shown) 보이면 바로 한 번
  if (!shown()) return;
  refresh();
  poll();
});
refresh();  // 처음 한 번(그 뒤 15초마다)
setInterval(() => { if (shown()) refresh(); }, 15000);
