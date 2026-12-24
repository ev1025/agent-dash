// 조각 9 · 22 · 49 화면: Docs 왼쪽 작업 목록(승인 대기 · 멈춤 · 도는 중 · 완료, 접는 묶음) · 고른 작업의 제목 줄 · 단계 탭 · 승인 줄 · 이어 하기 · 취소.
// 시작은 작성창, 단계마다의 칸은 docs.js. 주소: #docs 목록(PC는 작성창도) · #docs/new 작성창 · #docs/<실행 id> 그 작업(shell.js가 route로 알림)
// 요청 · 받기 고리 · 목록 도우미는 jobs.js의 것을 쓴다. 서버의 글은 글자로만(textContent · 글자 노드),
// 속성은 코드에 적은 값뿐
import { el, request, fileLink, pickRows, stamp, patchRun, withChosen, foldHead, unfold, ask } from "/static/jobs.js";
import { billingLabel } from "/static/model.js";

const $ = (id) => document.getElementById(id);
const screen = $("scr-docs"), err = $("flows-err"), note = $("flows-note");
const listBox = $("run-list"), view = $("run-view"), logBox = $("run-log"), stepsBox = $("run-steps");
const STATE = { running: "실행중", stopping: "취소 중", waiting: "승인 대기", done: "종료", failed: "실패",
  cancelled: "취소됨", interrupted: "중단됨" };
const PILL = { waiting: "wait", running: "info", stopping: "info", failed: "bad", interrupted: "bad", done: "ok" };
const BAR = { waiting: "w", running: "n", stopping: "n", failed: "f", interrupted: "f" };  // 지금 단계 칸 색
const ACTIVE = new Set(["running", "stopping"]);
const KEEP = 300;  // 기록 줄은 최근 것만
const PAGE = 12;   // 목록은 12개씩(더 보기)
// 승인마다 [승인 이름, 다시 요청 단추, 승인 단추], 없는 노드는 기본값
const GATE = { toc_gate: ["요청 사항", "수정 요청", "승인하고 초안 만들기"], draft_gate: ["요청 사항", "수정 요청", "승인하고 디자인"],
  final_gate: ["요청 사항", "수정 요청", "승인하고 완료"] };

let data = null;     // 마지막 목록(GET /api/workflows)
let chosen = null;   // 보고 있는 실행 id(작업 페이지)
let last = null;     // 고른 실행 조회가 마지막에 받은 실행(목록에 아직 없는 막 시작한 실행도)
let lost = null;     // 열었으나 한 번도 못 받은 실행 id(지워진 작업의 주소 · 끊김): 앞 작업의 이름 · 단추를 남기지 않게 작업 칸을 숨김
let after = 0;       // 받은 마지막 기록 번호(seq)
let steps = new Map();  // 노드 -> 마지막 step 기록(단계 목록)
let curFlow = null;  // 고른 실행의 흐름(목록 밖으로 밀려난 실행도 상세의 flow로)
let limit = PAGE;   // 보이는 카드 수
let pollTimer = 0, listKey = "", askKey = "";
let only = null;     // 화면 틀(shell.js)이 정한 흐름: Docs 화면은 공공문서 실행만
const ASK_SHOWN = new Set(["md", "verdict", "files", "warn", "note", "attempt", "max", "hold", "actions", "built", "file"]);  // 승인 내용 중 따로 그리는 칸(조각 11 · 반복은 머리줄, 조각 22), 나머지는 JSON

const shown = () => !screen.hidden && document.visibilityState === "visible";
const flowOf = (name) => (data?.flows || []).find((f) => f.name === name);

function say(text) {
  err.textContent = text;
  err.hidden = !text;
}

async function send(path, opt, lost) {  // 답(r) 또는 null. 거절 문구는 이 칸의 오류 줄에
  try {
    const r = await request(path, opt);
    if (r.ok) return r;
    const d = (await r.json().catch(() => ({}))).detail;  // 검사 실패(422)는 목록으로 온다
    say(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : `오류 ${r.status}`);
  } catch (e) {
    if (e.message !== "입장 필요") say(lost);  // 401이면 request가 입장 화면으로 옮긴다
  }
  return null;
}

const post = (path, body) => send(path, { method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify(body || {}) }, "요청의 답을 받지 못했습니다(연결 확인)");

// 목록: 승인 대기를 놓치지 않게 다른 화면에 있어도 탭이 보이면 15초마다 ------------------------------
export async function refresh() {
  const r = await send("/api/workflows", {}, "흐름 목록을 받지 못했습니다(연결 확인)");
  if (!r) return;
  data = await r.json();
  data.runs = withChosen(data.runs, last?.id === chosen ? last : null);
  const notes = [data.engine === "ok" ? "" : "LangGraph 없음: 흐름을 시작하지 않습니다",
    data.broken.length ? `읽지 못한 실행 ${data.broken.length}개(서버에서 var/runs 확인)` : ""].filter(Boolean);
  note.textContent = notes.join(" · ");
  note.hidden = !notes.length;
  drawList();
}

const waitOf = (r) => ACTIVE.has(r.status) && r.wait ? `대기: ${r.wait}` : "";  // 학습 큐 · GPU 0이 빌 때까지

// 단계 탭 칸: 등록표 track 묶음(공공문서: 요약 · 초안 · 디자인, 조각 49), 없으면 단계마다 한 칸
const trackOf = (f) => f?.track || (f ? f.steps.map(([node, name]) => [name, [node]]) : []);

// 목록 묶음: 손이 가야 할 것 먼저. 멈춤 = 이어 갈 수 있는 실패 · 중단
const GROUP = ["승인 대기", "멈춤", "실행중", "완료"], TONE = ["wait", "stop", "run", "done"];
const groupOf = (r) => r.status === "waiting" ? 0 : r.resumable && r.status !== "cancelled" ? 1 : ACTIVE.has(r.status) ? 2 : 3;

function bar(r, f) {  // 단계 칸 막대(끝 d · 지금 n/w/f)
  const groups = trackOf(f), at = groups.findIndex((g) => g[1].includes(r.node)), done = r.status === "done";
  const cells = el("span", "sbar");
  cells.append(...groups.map((_, i) => el("i", done || i < at ? "d" : i === at ? BAR[r.status] || "" : "")));
  return cells;
}

function cardOf(r) {  // 목록 줄: 이름 / 형태 · 시각 | 상태 글 · 단계 막대(조각 104, 기다리는 까닭은 작업 칸에만). 누르면 그 작업 주소
  const card = el("article", "rc"), head = el("button", "rc-h"), meta = el("span", "rc-m");
  card.dataset.id = r.id;
  head.type = "button";
  meta.append(...[typeof r.slides === "boolean" ? (r.slides ? "PPT" : "DOCX") : "", stamp(r.created)].filter(Boolean)
    .map((t) => el("span", "", t)));
  if (!["waiting", "running", "done"].includes(r.status))  // 묶음 이름이 말하지 않는 상태(실패 · 취소됨 등)만 글로
    meta.append(el("span", `rc-s ${PILL[r.status] || ""}`.trim(), STATE[r.status] || r.status));
  meta.append(bar(r, flowOf(r.flow)));
  head.append(el("b", "", r.project || r.label), meta);
  head.addEventListener("click", () => { location.hash = `#docs/${encodeURIComponent(r.id)}`; });
  card.append(head);
  return card;
}

function place() {  // 고른 줄 표시 · 고른 작업이 있을 때만 오른쪽 작업 칸
  for (const c of listBox.children) {
    if (!c.dataset.id) continue;
    const on = c.dataset.id === chosen;
    if (on && c.ariaCurrent !== "true") c.scrollIntoView?.({ block: "nearest", inline: "nearest" });  // 긴 목록에서도 고른 작업이 보이게
    c.ariaCurrent = on ? "true" : null;
  }
  view.hidden = !chosen || chosen === lost;
}

function drawList() {
  const runs = data.runs.filter((r) => !only || r.flow === only).sort((a, b) => groupOf(a) - groupOf(b));  // 묶음 안은 받은 차례(새것 먼저)
  const { rows, more } = pickRows(runs, chosen, limit);
  const key = JSON.stringify([only, limit, rows.map((r) => [r.id, r.status, r.attempt, r.wait, r.node, r.resumable])]);
  if (key !== listKey) {  // 받은 목록이 그대로면 다시 만들지 않는다
    listKey = key;
    const act = document.activeElement, fid = [...listBox.children].find((c) => c.dataset.id && c.firstElementChild === act)?.dataset.id;
    const kids = [...new Set(rows.map(groupOf))].flatMap((g) => {  // 묶음마다 접는 머리(조각 68) + 줄
      const cards = rows.filter((r) => groupOf(r) === g).map(cardOf);
      return [foldHead(GROUP[g], TONE[g], cards, runs.filter((r) => groupOf(r) === g).length), ...cards];
    });
    if (more) {
      const b = el("button", "btn ghost sm rmore", `더 보기 · ${more}개`);
      b.type = "button";
      b.addEventListener("click", () => {
        const next = rows.length;
        unfold(GROUP[groupOf(runs[next])]);  // 접힌 묶음이면 펴서 새 줄이 보이게
        limit += PAGE;
        drawList();
        [...listBox.children].filter((c) => c.dataset.id)[next]?.firstElementChild?.focus();  // 새로 보인 첫 줄로
      });
      kids.push(b);
    }
    listBox.replaceChildren(...kids);
    if (fid) [...listBox.children].find((c) => c.dataset.id === fid)?.firstElementChild.focus({ preventScroll: true });
  }
  place();
}

export function scope(name) {  // 화면 틀(shell.js): 이 흐름만 보이기(null이면 전부)
  if (name === only) return;
  only = name;
  listKey = "";
  if (data) drawList();
}

export function route(sub = "") {  // 화면 틀(shell.js): 주소 #docs/<sub>. 빈 값 = 목록(PC는 작성창도) · new = 작성창, 그 밖 = 그 실행의 작업 페이지
  const id = sub === "new" ? "" : sub;
  screen.dataset.page = id ? "run" : sub || "list";  // 페이지마다 숨기는 칸은 docs.css
  say("");
  if (id !== (chosen || "")) choose(id || null);
}

// 고른 실행 ----------------------------------------------------------------------
export function choose(id) {
  chosen = id;
  $("run-feedback").value = "";  // 다른 작업에 적던 글이 따라가지 않게
  after = 0;
  steps = new Map();
  logBox.replaceChildren();
  view.parentElement?.scrollTo(0, 0);  // 앞 작업을 내려 보던 자리가 남지 않게(조각 58)
  if (data && ![...listBox.children].some((c) => c.dataset.id === id) && data.runs.some((r) => r.id === id && (!only || r.flow === only))) {
    listKey = "";  // 보이는 줄 밖(더 보기 뒤 · 알림의 열기)이면 그 줄까지 그린다
    drawList();
  }
  place();
  poll();
}

function logLine(cls, text) {
  logBox.append(el("div", cls, text));
  while (logBox.childElementCount > KEEP) logBox.firstElementChild.remove();
  logBox.scrollTop = logBox.scrollHeight;
}

function stepName(node) {
  return (curFlow?.steps.find((s) => s[0] === node) || [node, node])[1];
}

const ANSWER = { approve: "승인", redesign: "수정 요청", rebuild: "수정 요청(고친 초안)", continue: "이어 하기" };  // 진행 기록의 답 이름
function addEvent(ev) {
  const d = ev.data || {};
  if (ev.kind === "step") {
    steps.set(d.node, d);
    logLine("meta", `${stepName(d.node)} ${d.state === "start" ? "시작" : "끝"}${d.attempt != null ? ` · 시도 ${d.attempt}` : ""}`);
  } else if (ev.kind === "run") {
    logLine(d.state === "failed" ? "error" : "", `${STATE[d.state] || d.state}${d.reason ? ` · ${d.reason}` : ""}`);
  } else if (ev.kind === "answer") {
    logLine("", `${ANSWER[d.action] || "수정 요청"}${d.feedback ? ` · 의견: ${d.feedback}` : ""}`);
  } else if (ev.kind === "error") {
    logLine("error", d.text);
  }
}

function stepCls(node, r) {  // 기록의 마지막 step과 실행 상태로 칸 색: 끝 d · 도는 중 · 승인 대기 now · 멈춤 error(칸 아래 글은 없음)
  const s = steps.get(node);
  if (!s) return "";
  if (s.state === "done") return r.node === node && r.status === "waiting" ? "now" : "d";
  return r.node === node && (ACTIVE.has(r.status) || r.status === "waiting") ? "now" : "error";
}

function drawAsk(ask) {  // files -> 내려받기 고리(조각 5 받기 경로), warn · note -> 경고 줄, 나머지 칸은 JSON
  const key = JSON.stringify(ask);
  if (key === askKey) return;  // 5초마다 다시 받아도 읽던 자리를 지킨다
  askKey = key;
  const a = ask && typeof ask === "object" && !Array.isArray(ask) ? ask : {};
  const warn = $("run-ask-warn"), files = $("run-ask-files");
  const marks = (Array.isArray(a.warn) ? a.warn : []).filter((w) => w && typeof w === "object");
  const why = Array.isArray(a.files) && !a.files.length && a.md;  // 만든 파일이 없는 판만 그 까닭(그 밖의 검사 결과는 안 보임)
  warn.replaceChildren(...[a.note, why].filter((x) => typeof x === "string" && x).map((x) => el("div", "", x)),
    ...marks.map((w) => el("div", "", `표지 낱말 '${w.word}' · ${w.part || "본문"} · …${w.around}…`)));
  warn.hidden = !warn.childElementCount;
  files.replaceChildren(...(Array.isArray(a.files) ? a.files : [])
    .filter((x) => x && typeof x.job === "string" && typeof x.path === "string" && typeof x.size === "number")
    .map((x) => fileLink(x.job, x)));
  const rest = Object.fromEntries(Object.entries(a).filter((kv) => !ASK_SHOWN.has(kv[0])));
  $("run-ask-body").textContent = JSON.stringify(a === ask ? rest : ask, null, 2);
  if (a.kind === "gallery" || a.kind === "sample") {  // 장마다 판정 · 샘플 두 장은 Yolo Detect 판정 · 조건 칸에서(조각 10 · 15 · 16 · 18)
    const link = el("a", "btn", "Yolo Detect");
    link.href = "/";
    link.hash = a.kind === "sample" ? "#design/detect/cond" : "#design/detect/judge";
    files.replaceChildren(link);
    $("run-ask-body").textContent = "";
  }
}

function drawRun(r, f) {
  $("run-name").textContent = r.input?.project || r.label;
  $("run-tags").replaceChildren(...[typeof r.input?.slides === "boolean" ? el("span", "dtag", r.input.slides ? "PPT" : "DOCX") : "",
    r.input?.purpose && r.input.purpose !== "일반" ? el("span", "dtag", r.input.purpose) : "",  // 조각 91
    ...[r.billing && r.billing !== "sub" && (r.billing_label || billingLabel(r.billing)), ["cancelled", "stopping"].includes(r.status) && STATE[r.status]]  // 그 밖의 상태는 단계 탭에
      .filter(Boolean).map((t) => el("span", "dtag", t))].filter(Boolean));
  $("run-head").textContent = [r.reason || "", waitOf(r)].filter(Boolean).join(" · ");  // 멈춘 까닭 · 기다림만
  $("run-head").className = `rinfo${r.reason && !ACTIVE.has(r.status) ? " bad" : ""}`;
  stepsBox.dataset.st = PILL[r.status] || "";  // 지금 단계 색 = 상태 꼬리표 · 목록 막대 색
  const track = trackOf(f), at = r.status === "done" ? track.length - 1 : track.findIndex((g) => g[1].includes(r.node));
  stepsBox.replaceChildren(...track.map(([name, nodes], i) => {
    const now = nodes.includes(r.node) ? r.node : nodes.findLast((n) => steps.has(n));  // 칸 상태 = 지금 노드, 아니면 기록 있는 마지막 노드
    const li = el("li", r.status === "done" ? "d" : now ? stepCls(now, r) : "");
    li.dataset.node = nodes.join(" ");  // 공공문서: 누르면 그 단계의 칸(docs.js markSteps)
    // 지나왔거나 지금인 단계만 눌림. 만든 버전이 있으면 디자인은 언제나(다시 고치는 동안에도 보고 받게, 조각 71)
    li.dataset.on = i <= at || (r.versions?.length && nodes.includes("final_gate")) ? "1" : "";
    const past = i < at || r.status === "done", st = past ? "승인" : i === at ? STATE[r.status] || "" : "";
    li.append(el("span", "c", past ? "" : String(i + 1)), el("span", "l", name), el("small", "st", f.track ? st : ""));
    return li;
  }));
  const asking = r.status === "waiting", again = r.reopen === true, kind = asking ? r.ask?.kind : null, gallery = kind === "gallery";
  const gate = GATE[again ? "final_gate" : r.node] || ["승인", "거부", "승인"];
  $("run-gate").textContent = gate[0];
  $("run-reject").textContent = gate[1];
  const edited = asking && typeof r.ask?.hold === "string";  // 고친 초안을 반영하기 전(조각 41, 서버도 승인은 409): 승인 자리가 반영 단추
  $("run-approve").textContent = edited ? "고친 초안 반영" : gate[2];
  $("run-ask").className = again ? "approve calm" : "approve";
  $("run-ask").hidden = !(asking || again);  // again: 완성한 문서의 수정 요청(조각 71)
  $("run-ask-files").hidden = r.flow === "public_docs";  // 공공문서 산출물은 디자인 칸 · 제목 줄(docs.js)에서
  for (const id of ["run-feedback", "run-approve", "run-reject"]) $(id).hidden = gallery;  // 샘플 확인은 승인 · 거부만이라 여기서도
  if (again) $("run-approve").hidden = true;
  if (asking || again) drawAsk(asking ? r.ask : {});
  else askKey = "";
  $("run-ask-body").hidden = gallery || kind === "sample" || ["", "{}"].includes($("run-ask-body").textContent);
  const resumable = r.resumable && (r.status === "failed" || r.status === "interrupted");
  $("run-continue").hidden = !resumable;
  $("run-cancel").hidden = !(r.status === "running" || resumable || (asking && r.again));
  $("run-cancel-t").textContent = r.again ? "수정 취소" : "작업 취소";  // 완성본을 더 고치는 중이면 완성본으로 돌아감  // 승인 대기는 도는 것이 없어 뺌(공공문서는 휴지통, 조각 71). 이어 갈 수 있는 실패 · 중단도 취소(프로젝트 잠금 풀기)
  // 프로젝트째 지우기: 도는 중만 빼고(승인 대기 · 멈춤은 서버가 끝내고 지움, 조각 71)
  $("run-delete").hidden = r.flow !== "public_docs" || ACTIVE.has(r.status);
  document.dispatchEvent(new CustomEvent("rundrawn", { detail: r }));  // 공공문서 결과 보기(docs.js, 조각 17)
}

async function poll() {  // 고른 실행: 칸이 펼쳐지고 탭이 보일 때만, 도는 동안 1초 · 승인 대기 5초(more면 바로)
  clearTimeout(pollTimer);
  const id = chosen;
  if (!id || !shown()) return;
  const r = await send(`/api/runs/${encodeURIComponent(id)}?after=${after}`, {}, "실행 상태를 받지 못했습니다(연결 확인)");
  if (id !== chosen) return;  // 그사이 다른 실행을 골랐다
  if (!r) {
    if (last?.id !== id) lost = id;
    place();
    pollTimer = setTimeout(poll, 5000);
    return;
  }
  const d = await r.json();
  curFlow = flowOf(d.run.flow);
  for (const ev of d.events) {
    if (ev.seq <= after) continue;  // 겹친 조회가 이미 그린 줄
    addEvent(ev);
    after = ev.seq;
  }
  drawRun(d.run, curFlow);
  last = d.run;
  if (lost === id) {
    lost = null;
    place();
    say("");
  }
  const next = data && withChosen(patchRun(data.runs, d.run), d.run);
  if (next && next !== data.runs) {  // 목록 줄 상태 · 단계도 머리글과 같이
    data.runs = next;
    drawList();
  }
  if (d.more) poll();
  else if (ACTIVE.has(d.run.status)) pollTimer = setTimeout(poll, 1000);
  else if (d.run.status === "waiting") pollTimer = setTimeout(poll, 5000);  // 다른 탭이 승인 · 취소할 수 있다
  else refresh();  // 끝 상태를 받으면 멈추고 목록을 맞춘다
}

// 누르기 ------------------------------------------------------------------------
async function answer(action, now = false) {  // now: 고른 버전이 아니라 지금 글로(고친 초안 반영)
  const id = chosen, feedback = $("run-feedback").value;  // 누른 때의 작업: 저장 · 올리기를 기다리는 사이 다른 작업을 열어도 그리로 보내지 않는다
  if (!id) return;
  say("");
  const wait = [];  // docs.js: 열린 글 칸(목차 · 초안)의 남은 글을 먼저 저장(조각 41). 저장하지 못하면 보내지 않는다
  document.dispatchEvent(new CustomEvent("docsflush", { detail: wait }));
  if (wait.length && !(await Promise.all(wait)).every(Boolean)) return void (id === chosen && say("고친 글이나 자료를 저장하지 못해 보내지 않았습니다"));
  const version = now || action === "continue" ? null : last?.id === id ? last.picked : null;  // 고른 버전(docs.js, 조각 71)
  const r = await post(`/api/runs/${encodeURIComponent(id)}/resume`, { action, feedback, ...(version ? { version } : {}) });
  if (r && action !== "continue" && id === chosen) $("run-feedback").value = "";
  refresh();
  poll();
}

$("run-approve").addEventListener("click", () => {
  const edited = typeof last?.ask?.hold === "string";
  answer(edited ? "rebuild" : "approve", edited);
});
$("run-reject").addEventListener("click", () => {  // 다시 요청: 디자인 승인이면 고친 초안으로(rebuild) · 디자인만(redesign), 아니면 그 단계부터
  const acts = last?.reopen ? (last.input?.slides ? ["redesign"] : []) : Array.isArray(last?.ask?.actions) ? last.ask.actions : [];
  answer(["rebuild", "redesign"].find((x) => acts.includes(x)) || "reject");
});
document.addEventListener("docsedited", () => poll());  // docs.js가 목차 · 초안을 고침: 승인 상자(목차 글 · hold)를 바로 다시
$("run-continue").addEventListener("click", () => answer("continue"));
$("run-cancel").addEventListener("click", async () => {
  if (!chosen || !await (last?.again ? ask("수정을 그만두고 완성본으로 돌아갈까요?", "", { ok: "그만두기", cancel: "닫기" })
    : ask("이 작업을 멈출까요?", "만든 파일은 남고, 같은 프로젝트로 언제든 새로 만들 수 있습니다(멈춘 자리부터 이어 하지는 않음)", { ok: "멈추기", cancel: "닫기", danger: true }))) return;
  say("");
  await post(`/api/runs/${encodeURIComponent(chosen)}/cancel`);
  refresh();
  poll();
});

$("run-delete").addEventListener("click", async () => {
  const p = last?.flow === "public_docs" ? last.input?.project : "";
  if (!p || !await ask(`'${p}' 프로젝트를 지울까요?`, "자료 · 서식 · 초안 · 이 프로젝트의 실행 · 만든 파일을 모두 지우며 되돌릴 수 없습니다", { ok: "지우기", danger: true })) return;
  say("");
  if (!await post(`/api/docs/${encodeURIComponent(p)}/delete`)) return;
  choose(null);
  location.hash = "#docs";
  refresh();
  document.dispatchEvent(new CustomEvent("docsremoved", { detail: p }));  // docs.js: 프로젝트 목록 다시
});

screen.addEventListener("show", () => {  // shell.js: Docs 화면을 열 때
  refresh();
  poll();
});
document.addEventListener("visibilitychange", () => {  // 숨으면 멈추고 보이면 바로 한 번
  if (document.visibilityState !== "visible") return;
  refresh();
  poll();
});
refresh();  // 처음 한 번(그 뒤 15초마다)
setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 15000);
