// 조각 17 · 22 · 49 화면: Docs 작성창(이름 · 올린 파일 칩 · 표지 확인 · 목적 · 형태 · 서식 · 요청 · 실행) · 서식 보관함과
// 고른 작업의 단계 칸(단계 탭마다 하나: 요약 = 절 카드 · 초안 = 큰 장 + 장 줄 + 제목 · 내용 칸 · 디자인 = 큰 장 그림 + 장 줄), 제목 줄의 받기.
// 목록 · 승인 · 이어 하기 · 취소는 runs.js. 서버의 글은 글자로만
// (textContent · 글자 노드), 속성은 코드에 적은 값 · 서버가 준 확장자 목록 · 고정 앞부분 + encodeURIComponent 조각뿐.
// 받기는 화면을 열 때 · 누른 뒤 · 고른 실행이 바뀔 때만
import { fill, edit, fresh, lineOf } from "/static/inplace.js";
import * as onSlide from "/static/slide.js";
import { el, icon, option, request, fileLink, showFiles, stamp, foldHead, ask } from "/static/jobs.js";
import { md, build } from "/static/md.js";
import { docsInput, billingLabel, applyKeyLabels } from "/static/model.js";

const $ = (id) => document.getElementById(id);
const screen = $("scr-docs"), err = $("docs-err"), nameIn = $("doc-name"), fileIn = $("doc-file");
const upBtn = $("doc-up"), marksBox = $("doc-marks"), filesBox = $("doc-files"), startBtn = $("docs-start");
const pagesBox = $("doc-pages"), dlBox = $("doc-dl"), draftStrip = $("draft-strip");
const pagesIn = $("docs-pages"), billIn = $("docs-bill"), teamIn = $("doc-team"), authorIn = $("doc-author"), logoIn = $("doc-logo"), tplIn = $("docs-tpl-pick"), draftsBox = $("doc-drafts");
const unit = () => fmt === "ppt" ? "장 수" : "쪽 수";
const KIND = { source: "자료", template: "서식" };

let data = null;  // 마지막 목록(GET /api/docs)
let fmt = "doc", purpose = "일반", tpl = "";  // 문서 형태 · 목적 칩 · 고른 서식(보관함)
const grade = "public";  // 작성창에서 올리는 자료는 늘 공개(표지 낱말 검사는 그대로)
// 프로젝트 제목: 서버 public_docs.NAME과 같은 규칙(적는 동안 알림, 판정은 서버)
const NAME_OK = /^(?![ .])(?:(?![/\\:*?"<>|\p{C}])[^\p{Z}]| ){1,80}(?<![ .])$/u;
const NAME_MSG = "제목은 80자까지, / \\ : * ? \" < > | 는 못 쓰고 점으로 시작하거나 빈칸 · 점으로 끝나지 않게 적으세요";
// 올릴 파일은 하나씩 차례로(조각 68). 고른 때의 보낼 곳을 파일마다 적는다: {file, run, to, grade, no}
// run = 요약 승인에서 더하는 자료면 그 작업의 프로젝트(""면 작성창, 조각 65) · to = 프로젝트 · no = 그때의 작성창(formNo)
let queue = [], job = null, skipped = [];  // 기다리는 파일 · 지금 파일 · 못 올린 파일과 까닭
let aim = "", formNo = 0;  // 파일 칸을 연 곳(run) · 작성창을 비울 때마다 +1
let idle = Promise.resolve(true), freed = null;  // 다 올릴 때까지(못 올린 것이 있으면 false)
const late = new Map();  // 떠난 작성창 · 작업의 못 올린 까닭: 다시 열 때 보인다
let hidden = 0;  // 마지막 표지 409에서 화면에 보이지 않은 자리 수(확인 창 문구에 넣는다)
let viewProject = "", drawnKey = "", drawnRun = null;  // 고른 공공문서 실행의 프로젝트 · 실행|상태|단계|파일 · 그 실행
let pick = "", pickAt = "", panelKey = "";  // 사람이 고른 단계 탭("" = 지금 단계를 따라감) · 그때의 지금 단계 · 그린 칸
let eds = [], showing = 0;  // 열린 파일들(요약 하나 · 초안 여럿) · 보기 차례(늦게 온 답은 버림, closeFiles가 올림)
let slides = [], slide = 0;  // 초안의 장들 {ed, sec, cover} · 큰 틀에 보이는 장
const verIn = $("doc-ver");
let verKey = "";
let shots = [], shot = 0;  // 장 그림 주소들 · 큰 장
let own = "";  // 이 작성창의 프로젝트: 여기서 올려 만들었거나 작성 중 카드로 연 것. 새로 만들기는 늘 새 프로젝트

const size = (n) => n < 1024 ? `${n}B` : n < 1048576 ? `${(n / 1024).toFixed(1)}KB` : `${(n / 1048576).toFixed(1)}MB`;
const enc = encodeURIComponent;
const name = () => nameIn.value.trim();
const project = (n) => (data?.projects || []).find((p) => p.name === n);
// 같은 이름의 다른 프로젝트: 그 파일 · 대화를 잇지 않게 막는다
const taken = (n) => n !== own && Boolean(project(n));
const mine = () => (own && name() === own ? project(own) : null);
const TAKEN = "같은 이름의 프로젝트가 있습니다. 다른 이름을 적으세요";

function line(box, text) {
  box.textContent = text;
  box.hidden = !text;
}
const say = (text) => line(err, text);
const startSay = (text) => line($("docs-start-err"), text);

async function send(path, opt, lost, ms, out = say) {  // 답(r) 또는 null. 401이면 request가 입장 화면으로 옮긴다
  try {
    return await request(path, opt, ms);
  } catch (e) {
    if (e.message !== "입장 필요") out(lost);
    return null;
  }
}

async function refused(r, out = say) {  // 거절 문구를 오류 줄에. 본문(detail)을 돌려준다
  const d = (await r.json().catch(() => ({}))).detail;
  out(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : d?.msg || `오류 ${r.status}`);
  return d;
}

// 목록 ------------------------------------------------------------------------
async function refresh(reload = false) {  // reload: 단계 칸의 파일도 다시 받는다(실행이 바뀜)
  const r = await send("/api/docs", {}, "공공문서 목록을 받지 못했습니다(연결 확인)");
  if (!r) return;
  if (!r.ok) return void refused(r);
  data = await r.json();
  applyKeyLabels(data.key_labels);  // 설정의 키 이름. 대화 목록(main.js) 응답을 기다리지 않는다: 이 화면이 먼저 뜨면 기본 이름이 남았다
  for (const o of billIn.children) o.textContent = billingLabel(o.value);
  $("doc-logo-row").hidden = !data.logo;  // 서버에 로고 파일이 있을 때만(조각 70)
  drawTpls();
  drawProject();
  drawDrafts();
  drawPanel(reload);
}

// 작성 중 ------------------------------
// 작성창(#docs/new)을 떠나면 쓰던 값을 서버 project.json draft로 남기고 작성창을 비운다. 목록의 '작성 중' 카드를 누르면 다시 채운다
const draftSay = (text) => line($("drafts-err"), text);
const saveDraft = (n, draft, out = draftSay) => send(`/api/docs/${enc(n)}/draft`, { method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify({ draft }) }, "작성 중인 것을 남기지 못했습니다(연결 확인)", undefined, out);

function reset() {  // 작성창 초기값
  nameIn.value = $("docs-req").value = pagesIn.value = teamIn.value = authorIn.value = "";
  logoIn.checked = true;
  billIn.value = "sub";
  fmt = "doc";
  purpose = "일반";
  tpl = "";
  formNo++;  // 올리던 파일은 그 프로젝트로 마저 올린다
  hidden = 0;
  own = "";
  say("");
  startSay("");
  drawFormat();
  drawProject();
  unask();
  lock();
}
function unask() {  // 표지 확인을 기다리던 파일은 빼고 나머지를 마저(작성창을 떠나면 확인할 수 없다)
  if (marksBox.hidden !== false) return;
  marksBox.hidden = true;
  if (!job) return;
  skip(job, "표지 낱말을 확인하지 않아 올리지 않았습니다");
  next();
}
const wrote = () => [$("docs-req"), pagesIn, teamIn, authorIn].some((x) => x.value.trim());  // 제목 말고 적은 것이 있는가
const lock = () => { nameIn.readOnly = [job, ...queue].some((j) => j && !j.run && here(j)); };  // 올리는 동안 제목은 그대로(파일이 두 작업으로 갈리지 않게)

async function leave() {  // 작성창을 떠날 때: 적은 것이 있으면 남긴 뒤 비움. 이름만 없으면 '제목없음_월일_시분초'
  const text = $("docs-req").value.trim(), t = new Date(), z = (x) => String(x).padStart(2, "0");
  const n = name() || (wrote() ? `제목없음_${z(t.getMonth() + 1)}${z(t.getDate())}_${z(t.getHours())}${z(t.getMinutes())}${z(t.getSeconds())}` : "");
  if (!n) return reset();
  // 남기지 못하면 작성창을 비우지 않고 까닭은 작성창 알림 줄에(돌아가 고칠 수 있게)
  if (taken(n)) return void say("같은 이름의 프로젝트가 있어 작성 중으로 남기지 않았습니다");
  const r = await saveDraft(n, { request: text, format: fmt, purpose, template: tplIn.value, grade, pages: pagesIn.value.trim(),
    logo: logoIn.checked, team: teamIn.value.trim(), author: authorIn.value.trim() }, say);
  if (!r) return;
  if (!r.ok) return void refused(r, say);
  draftSay("");
  reset();
  refresh();
}

let onNew = location.hash === "#docs/new";
addEventListener("hashchange", () => {  // 작성창 -> 다른 곳(목록 · 작업 · 다른 화면)
  const now = location.hash === "#docs/new";
  tplBox.close();  // 열린 채 화면이 바뀌면 숨은 창이 새 화면을 막는다
  const left = onNew && !now ? leave() : null;
  onNew = now;
  if (!now && location.hash !== "#docs") Promise.resolve(left).then(() => { if (!onNew) unask(); });  // 남기지 못해 그대로인 작성창도
});

async function openDraft(p) {  // '작성 중' 카드: 남긴 값을 작성창에 채우고 작성 페이지로. 쓰던 것이 있으면 먼저 남긴다(못 남기면 그대로)
  const d = p.draft;
  if (name() !== p.name && (name() || wrote())) {
    await leave();
    if (name() || wrote()) return;
  }
  formNo++;
  own = "";
  unask();
  nameIn.value = own = p.name;
  $("docs-req").value = d.request || "";
  pagesIn.value = d.pages || "";
  teamIn.value = d.team || "";
  authorIn.value = d.author || "";
  logoIn.checked = d.logo !== false;  // null = 고른 적 없음 -> 기본 켬
  fmt = d.format === "ppt" ? "ppt" : "doc";
  purpose = d.purpose || "일반";
  tpl = d.template || "";
  lock();
  say([taleOf("", p.name), tpl && !(data?.templates || []).some((f) => f.name === tpl) ? "고른 서식이 보관함에 없습니다" : ""].filter(Boolean).join(" / "));
  startSay("");
  drawFormat();
  drawProject();
  location.hash = "#docs/new";
}

async function dropDraft(p) {  // '작성 중' 지우기: 실행한 적 없는 프로젝트는 프로젝트째(올린 자료 · 서식도), 있으면 남긴 값만
  // 올리는 중이면 지운 뒤 다시 생기므로 막는다
  if ([job, ...queue].some((j) => j && !j.run && j.to === p.name)) return draftSay("아직 올리는 자료가 있습니다. 끝난 뒤 지우세요");
  if (!await ask(`'${p.name}' 작성 중인 것을 지울까요?`, p.ran ? "앞서 만든 작업은 그대로입니다"
    : "올린 자료 · 서식도 지우며 되돌릴 수 없습니다", { ok: "지우기", danger: true })) return;
  const r = p.ran ? await saveDraft(p.name, null)
    : await send(`/api/docs/${enc(p.name)}/delete`, { method: "POST" }, "지우기 요청의 답을 받지 못했습니다(연결 확인)", undefined, draftSay);
  if (!r) return;
  if (!r.ok) return void refused(r, draftSay);
  draftSay("");
  refresh();
}

function drawDrafts() {  // 왼쪽 목록의 '작성 중' 묶음(남긴 시각 새것 먼저): 이름 · 형태 · 자료 수 · 시각 | 휴지통
  const list = (data?.projects || []).filter((p) => p.draft).sort((a, b) => String(b.draft.t).localeCompare(String(a.draft.t)));
  const cards = list.map((p) => {
    const card = el("div", "rc draft"), head = el("button", "rc-h"), t = el("span", "rc-t"), m = el("span", "rc-m");
    const x = el("button", "btn icb ghost dx");
    head.type = x.type = "button";
    m.append(...[p.draft.format === "ppt" ? "PPT" : "DOCX", p.files.length ? `자료 ${p.files.length}개` : "", stamp(p.draft.t)]
      .filter(Boolean).map((s) => el("span", "", s)));
    t.append(el("b", "", p.name), m);
    head.append(t);
    head.addEventListener("click", () => openDraft(p));
    x.ariaLabel = x.title = "작성 중인 것 지우기";
    x.append(icon("trash"));
    x.addEventListener("click", () => dropDraft(p));
    card.dataset.draft = p.name;
    card.append(head, x);
    return card;
  });
  draftsBox.replaceChildren(foldHead("작성 중", "draft", cards), ...cards);
  draftsBox.hidden = !list.length;
}

function chips(id, now) {
  for (const b of $(id).querySelectorAll("button[data-v]")) b.ariaPressed = String(b.dataset.v === now);
}
function drawFormat() {  // 형태 · 목적 칩(조각 91) + 장 · 쪽 수 칸 이름(조각 22-1)
  chips("dc-format", fmt);
  chips("dc-purpose", purpose);
  $("doc-unit").textContent = unit();
  drawTpls();
}

// 서식 보관함(조각 91): 넣어 두면
// 작성창에서 형태에 맞는 것을 고르고, [실행] 때 서버가 그 작업으로 복사한다
const tplBox = $("tpl-dlg"), tplFile = $("tpl-file"), tplAdd = $("tpl-add");
const extOf = (n) => n.split(".").pop().toLowerCase();
function drawTpls() {  // 작성창 고르는 칸(형태에 맞는 서식이 있을 때만) + 보관함 목록
  const all = data?.templates || [], fit = all.filter((f) => extOf(f.name) === (fmt === "ppt" ? "pptx" : "docx"));
  tplIn.replaceChildren(option("", "서식 없음"), ...fit.map((f) => option(f.name, f.name.replace(/\.[^.]+$/, ""))));
  tplIn.value = fit.some((f) => f.name === tpl) ? tpl : "";
  tplIn.hidden = !fit.length;
  $("tpl-list").replaceChildren(...(all.length ? all.map((f) => {
    const li = el("li"), del = el("button", "btn icb ghost");
    del.type = "button";
    del.ariaLabel = `${f.name} 지우기`;
    del.append(icon("trash"));
    del.addEventListener("click", () => dropTpl(f.name));
    li.append(el("span", "ext", extOf(f.name).toUpperCase()), el("b", "", shortName(f.name)), el("small", "", size(f.size)), del);
    return li;
  }) : [el("li", "meta", "넣은 서식 없음")]));
}
const tplSay = (text) => line($("tpl-err"), text);
async function dropTpl(n) {
  if (!await ask(`'${n}' 서식을 지울까요?`, "앞서 이 서식으로 만든 작업은 그대로입니다", { ok: "지우기", danger: true })) return;
  tplSay("");
  const r = await send(`/api/docs/.tpl/inputs/${enc(n)}/delete`, { method: "POST" }, "지우기의 답을 받지 못했습니다(연결 확인)", undefined, tplSay);
  if (r && !r.ok) await refused(r, tplSay);
  refresh();
}
const tplQueue = [];
async function addTpls(files) {  // 하나씩 차례로(넣는 중에 더 놓으면 뒤에 붙음). 못 넣은 것은 까닭을 끝에 모아서
  tplQueue.push(...files);
  if (tplAdd.disabled || !tplQueue.length) return;
  tplAdd.disabled = true;
  tplSay("");
  const lost = [];
  while (tplQueue.length) {
    const f = tplQueue.shift(), why = await putTpl(f);
    if (why) lost.push(`${f.name}: ${why}`);
  }
  tplAdd.disabled = false;
  await refresh();
  tplSay(lost.join(" / "));
}
async function putTpl(file, confirmed) {  // 넣었으면 "", 아니면 까닭
  if (data && file.size > data.upload_max_mib * 1048576) return `파일이 너무 큽니다(${data.upload_max_mib}MiB까지)`;
  let why = "";
  const out = (t) => { why = t; }, q = new URLSearchParams({ name: file.name, kind: "template", grade });
  if (confirmed) q.set("confirm", "1");
  const r = await send(`/api/docs/.tpl/inputs?${q}`, { method: "POST", headers: { "content-type": "application/octet-stream" }, body: file },
    "올리기의 답을 받지 못했습니다(연결 확인)", 600000, out);
  if (!r) return why || "올리지 않았습니다";
  if (r.ok) return "";
  const d = await refused(r, out);
  if (r.status !== 409 || !Array.isArray(d?.marks)) return why;
  return await askMarks(d, file.name) ? putTpl(file, true) : "표지 낱말을 확인하지 않아 넣지 않았습니다";
}
$("docs-tpl").addEventListener("click", () => tplBox.showModal());
$("tpl-close").addEventListener("click", () => tplBox.close());
tplAdd.addEventListener("click", () => {
  tplFile.accept = (data?.exts?.template || []).map((x) => `.${x}`).join(",");
  tplFile.value = "";
  tplFile.click();
});
tplFile.addEventListener("change", () => addTpls([...(tplFile.files || [])]));
tplIn.addEventListener("change", () => { tpl = tplIn.value; });
export function setCond(c) {  // 구조 화면의 Docs 고리(arch.js): 문서 형태 · 목적
  fmt = c.format;
  purpose = c.purpose || "일반";
  drawFormat();
}

function drawProject() {  // 이 작성창의 프로젝트: 올린 파일 칩(이름 · 자료/서식 · 크기 · 지우기)
  const p = mine();
  filesBox.replaceChildren(...(p ? p.files : []).filter((f) => !f.shelf).map((f) => {  // 보관함에서 복사한 서식은 고르는 칸이 보인다
    const li = el("li", `fchip${f.kind === "template" ? " tpl" : ""}`), info = el("small");
    info.append(el("span", "", `${KIND[f.kind] || f.kind} · ${size(f.size)}${f.marks?.length ? " · 표지 확인함" : ""}`));
    const del = el("button", "x");
    del.append(icon("x"));
    del.type = "button";
    del.ariaLabel = `${f.name} 지우기`;
    del.addEventListener("click", () => remove(p.name, f.name));
    li.append(el("b", "", shortName(f.name)), info, del);
    return li;
  }));
  filesBox.hidden = !filesBox.childElementCount;
}

// 올리기 ------------------------------------------------------------------------
const here = (j) => j.run ? viewProject === j.run && onRun() : j.no === formNo || own === j.to;  // 그 파일을 고른 칸이 지금 화면에 있는가
const skip = (j, why) => skipped.push({ j, text: `${j.file.name}: ${why}` });
const keyFor = (run, to) => `${run ? "run" : "form"}\n${to}`;
function taleOf(run, to) {  // 떠난 사이 못 올린 까닭(한 번만)
  const k = keyFor(run, to), t = late.get(k) || "";
  late.delete(k);
  return t;
}
function tellLate() {  // 작업 페이지가 보일 때 그 작업의 못 올린 까닭을
  const lost = onRun() ? taleOf(viewProject, viewProject) : "";
  if (lost) editSay(lost);
}
function take(files, run = "") {  // 고르거나 끌어 놓은 파일을 차례 끝에
  const to = run || name(), why = !to ? "이름을 적으세요" : run ? "" : taken(to) ? TAKEN : NAME_OK.test(to) ? "" : NAME_MSG;
  if (why) return void (run ? editSay : say)(why);
  if (!files.length) return;
  queue.push(...files.map((file) => ({ file, run, to, grade: run ? runGrade() : grade, no: formNo })));
  lock();
  if (job) return;
  idle = new Promise((done) => { freed = done; });
  next();
}
async function upload(confirmed) {
  const j = job, { file, run, to } = j, out = (t) => { if (here(j)) (run ? editSay : say)(t); };
  if (data && file.size > data.upload_max_mib * 1048576) {
    skip(j, `파일이 너무 큽니다(${data.upload_max_mib}MiB까지)`);
    return next();
  }
  out("");
  marksBox.hidden = true;
  const q = new URLSearchParams({ name: file.name, kind: "source", grade: j.grade });
  if (confirmed) q.set("confirm", "1");
  upBtn.disabled = true;  // 올리는 동안
  if (run && here(j)) $("doc-state").textContent = "올리는 중";
  let why = "";
  const r = await send(`/api/docs/${enc(to)}/inputs?${q}`, { method: "POST",
    headers: { "content-type": "application/octet-stream" }, body: file }, "올리기의 답을 받지 못했습니다(연결 확인)", 600000, (t) => { why = t; });
  upBtn.disabled = false;
  if (run && $("doc-state").textContent === "올리는 중") $("doc-state").textContent = "";
  if (!r) {  // 연결이 끊김: 남은 파일도 보내지 않는다
    for (const x of [j, ...queue.splice(0)]) skip(x, why || "올리지 않았습니다");
    return next();
  }
  if (!r.ok) {
    const d = await refused(r, (t) => { why = t; });
    if (r.status !== 409 || !Array.isArray(d?.marks)) {  // 이 파일만 건너뛰고 다음 파일(까닭은 끝에 모아서)
      skip(j, why);
      return next();
    }
    if (!here(j) || (!run && onRun())) {  // 작업 페이지에서는 작성창이 안 보여 확인할 수 없다
      skip(j, "표지 낱말을 확인하지 않아 올리지 않았습니다");
      return next();
    }
    if (!run) {  // 표지 낱말: 걸린 자리를 보이고 다시 확인받는다
      out(why);
      return showMarks(d);
    }
    if (await askMarks(d, file.name)) return upload(true);
    return next();  // 이 파일만 빼고 다음 파일
  }
  if (!run && j.no === formNo) nameIn.value = own = to;
  await refresh();
  if (run && viewProject === run && !PANEL.sum.hidden) drawSum();  // 치던 글은 eds에 있어 그대로
  next();
}
function askMarks(d, name) {  // 표지 낱말이 걸린 파일을 올릴지(작업 페이지 · 서식 보관함)
  const at = d.marks.map((m) => `${m.word} · ${m.part || "본문"} · …${m.around}…`).join("\n");
  return ask("대외비 문서가 아닙니까?", `${name}\n${d.msg}\n\n${at}\n\n올리면 뽑은 글을 Claude가 읽고, 읽힌 내용은 회수되지 않습니다`, { ok: "올리기" });
}
function next() {  // 차례를 기다리는 다음 파일(표지 확인 · 빼기 · 올림 뒤). 끝나면 못 올린 까닭을 고른 칸에
  job = queue.shift() || null;
  lock();
  if (job) return upload(false);
  const lost = skipped;
  skipped = [];
  for (const k of new Set(lost.map(({ j }) => keyFor(j.run, j.to)))) {
    const of = lost.filter(({ j }) => keyFor(j.run, j.to) === k), t = of.map((x) => x.text).join(" / "), { j } = of.at(-1);
    if (here(j)) (j.run ? editSay : say)(t);
    else late.set(k, t);
  }
  freed?.(!lost.length);
}

function showMarks(d) {  // 서버는 낱말마다 하나 이상을 골라 보이고 낱말별 개수(mark_counts)를 준다
  $("doc-mark-file").textContent = job?.file.name || "";
  const counts = Object.entries(d.mark_counts || {});
  hidden = Math.max(0, counts.reduce((a, [, k]) => a + k, 0) - d.marks.length);
  const rest = hidden ? [el("li", "", `외 ${hidden}곳(낱말: ${counts.map(([w, k]) => `${w} ${k}곳`).join(" · ")})`)] : [];
  $("doc-mark-list").replaceChildren(...d.marks.map((m) =>
    el("li", "", `${m.word} · ${m.part || "본문"} · …${m.around}…`)), ...rest);
  marksBox.hidden = false;
}

async function remove(p, file) {
  if (!await ask(`'${file}'을 지울까요?`, "원본과 뽑은 글을 지웁니다. 이미 Claude가 읽은 내용은 회수되지 않습니다", { ok: "지우기", danger: true })) return;
  say("");
  const r = await send(`/api/docs/${enc(p)}/inputs/${enc(file)}/delete`, { method: "POST" },
    "지우기의 답을 받지 못했습니다(연결 확인)");
  if (r && !r.ok) await refused(r);
  refresh();
}

// 실행 --------------------------------------------------------------------------
async function start() {  // 화면 검사 뒤 POST /api/runs. 시작한 실행은 docsstarted로 흐름 칸(shell.js)이 고른다
  const n = name(), p = mine(), text = $("docs-req").value.trim();
  if (!n) return startSay("이름을 적으세요");
  if (taken(n)) return startSay(TAKEN);
  if ([job, ...queue].some((j) => j && !j.run && j.to === n)) {  // 덜 올라간 채로 시작하지 않게
    return startSay(marksBox.hidden === false ? "표지 낱말을 확인할 파일이 있습니다" : "자료를 올리는 중입니다");
  }
  if (!p && !tplIn.value) return startSay("자료를 먼저 올리세요");
  if (!p?.files.some((f) => !f.shelf) && !text) return startSay("자료를 올리거나 요청을 적으세요");
  const raw = pagesIn.value.trim(), pages = Number(raw);  // 비우면 무관(max_pages 0)
  if (raw && !(Number.isInteger(pages) && pages >= 1 && pages <= 200)) return startSay(`${unit()}는 1 ~ 200으로 적으세요`);
  const billing = billIn.value || "sub", spent = data.keys?.spent?.[billing];  // 과금(조각 69): 키면 확인 창
  if (billing !== "sub" && !await ask(`${billingLabel(billing)} 과금으로 시작할까요?`, `오늘 쓴 돈 ${typeof spent === "number" ? `$${spent.toFixed(2)}` : "미확인"}${data.keys?.limit == null ? "" : `, 하루 상한 $${data.keys.limit}`}`, { ok: "시작" })) return;
  startSay("");
  startBtn.disabled = true;
  const kind = fmt, values = { project: n, request: text, purpose, max_pages: raw ? pages : 0,  // 기다리는 동안 바꿔도 누른 때 값으로
    logo: Boolean(data.logo) && logoIn.checked, team: teamIn.value.trim(), author: authorIn.value.trim() };
  let files = p?.files || [];
  const copied = tplIn.value || files.some((f) => f.shelf);  // 고른 서식을 이 작업으로 복사, '없음'이면 앞서 복사한 것을 뺌
  if (copied) {
    const t = await send(`/api/docs/${enc(n)}/template`, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: tplIn.value }) }, "서식의 답을 받지 못했습니다(연결 확인)", undefined, startSay);
    if (!t?.ok) {
      startBtn.disabled = false;
      refresh();  // 답만 끊기고 복사됐을 수 있음
      return void (t && refused(t, startSay));
    }
    own ||= n;  // 자료 없이 시작: 여기서 만들어진 프로젝트가 이 작성창의 것
    const f = await t.json();
    files = [...files.filter((x) => !x.shelf && !(f.name && x.kind === "template" && extOf(x.name) === extOf(f.name))), ...(f.name ? [f] : [])];
  }
  const input = docsInput(kind, files, values);
  const r = await send("/api/runs", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ flow: "public_docs", input, ...(billing === "sub" ? {} : { billing, confirm_billing: true }) }) }, "시작 요청의 답을 받지 못했습니다(연결 확인)", undefined, startSay);
  startBtn.disabled = false;
  if (!r?.ok && copied) refresh();
  if (!r) return;
  if (!r.ok) return void refused(r, startSay);
  const id = (await r.json()).id;
  if (p?.draft) saveDraft(n, null);  // 시작했으면 작성 중은 지움(목록은 docsstarted 뒤 다시 받음)
  reset();  // 다음 [새로 만들기]는 초기값
  document.dispatchEvent(new CustomEvent("docsstarted", { detail: id }));
}

// 단계 칸(조각 49) ----------------------------------------------------------
const PANEL = { sum: $("doc-sum"), draft: $("doc-draft"), design: $("doc-design") };
const WAIT = { sum: "요약을 만드는 중", draft: "초안을 쓰는 중", design: "디자인을 만드는 중" };
function kindOf(step) {  // 단계 탭(runs.js trackOf)의 data-node는 노드를 빈칸으로 이은 것 -> 그 칸
  const n = step.split(" ");
  return n.includes("toc_gate") ? "sum" : n.includes("draft") ? "draft" : n.includes("design") ? "design" : "";
}
const isPpt = () => drawnRun?.input?.slides !== false;

function autoStep() {  // 지금 단계의 탭: 끝났으면 마지막, 아직 시작 전이면 첫 탭
  const all = [...$("run-steps").children].map((li) => li.dataset.node);
  return (drawnRun?.status === "done" || drawnRun?.reopen ? all.at(-1) : all.find((s) => s.split(" ").includes(drawnRun?.node))) || all[0] || "";
}
function curStep() {  // 고른 탭. 작업이 다음 단계로 넘어가면 그 탭을 따라간다
  const at = autoStep();
  if (at !== pickAt) {
    pickAt = at;
    pick = "";
  }
  return pick || at;
}
function markSteps() {  // runs.js 단계 탭(조회마다 새로 그림): 지나왔거나 지금인 단계만 눌림. 승인 줄 · 만드는 중 · 받기는 고른 탭에 맞게
  const cur = curStep(), kind = kindOf(cur), here = cur === pickAt;
  for (const li of $("run-steps").children) {
    const on = Boolean(li.dataset.on), go = () => { pick = li.dataset.node; drawPanel(false); };
    li.classList.toggle("has", on);
    li.classList.toggle("sel", li.dataset.node === cur);
    li.tabIndex = on ? 0 : -1;
    li.role = on ? "button" : null;
    li.ariaPressed = on ? String(li.dataset.node === cur) : null;
    li.onclick = on ? go : null;
    li.onkeydown = on ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } } : null;
  }
  // 승인 줄(runs.js가 승인 대기 · 완성이면 보임)은 기다리는 단계에서만
  if (drawnRun.status === "waiting" || drawnRun.reopen) $("run-ask").hidden = !here;
  line($("doc-wait"), here && ["running", "stopping"].includes(drawnRun.status) ? WAIT[kind] || "" : "");
  dlBox.hidden = !dlBox.children.length || !(drawnRun.status === "done" || kind === "design");
  verIn.hidden = !(drawnRun.status === "done" || kind === "design") || verIn.children.length < 2 || ["running", "stopping"].includes(drawnRun.status);
}

function relsOf(kind) {  // 그 칸이 여는 파일. summary.md가 없는 옛 실행의 요약 칸은 목차, 초안은 목차의 제목 · 부제 줄도(문서도 맨 위에 찍힘, 조각 57)
  const views = project(viewProject)?.views || [], toc = views.includes("toc.md") ? ["toc.md"] : [];
  if (kind === "sum") return views.includes("summary.md") ? ["summary.md"] : toc;
  if (kind !== "draft") return [];
  const drafts = views.filter((v) => /^draft\/\d\d_[^/]+\.md$/.test(v)).sort();
  return drafts.length ? [...toc, ...drafts] : [];
}
function drawPanel(reload) {  // 고른 탭의 칸. 같은 칸이면 치던 글 그대로 두고, reload면 파일을 다시 받는다
  if (!drawnRun) return;
  markSteps();
  const kind = kindOf(curStep()), rels = relsOf(kind);
  const key = JSON.stringify([viewProject, kind, rels, drawnRun.status === "waiting" ? drawnRun.node : ""]);
  if (key === panelKey && !reload) return;
  panelKey = key;
  closeFiles();
  for (const [k, box] of Object.entries(PANEL)) if (k !== kind || !rels.length) box.hidden = true;
  if (kind !== "design") onSlide.show(null, 0);
  if (kind === "design") {
    PANEL.design.hidden = !shots.length;
    goShot(shot);
  } else if (rels.length) openFiles(kind, rels);
}

// 디자인: 큰 장 그림 + 아래 장 줄
function strip(box, n, what, kid, go) {  // 장 줄(한 줄, 옆으로 넘김): 누르면 그 장
  box.replaceChildren(...Array.from({ length: n }, (_, i) => {
    const li = el("li"), b = el("button", "pgb");
    b.type = "button";
    b.ariaLabel = `${i + 1}장 ${what}`;
    b.addEventListener("click", () => go(i));
    b.append(kid(i));
    li.append(b, el("span", "no", String(i + 1)));
    return li;
  }));
}
function markStrip(box, now) {
  [...box.children].forEach((li, i) => { li.firstElementChild.ariaCurrent = i === now ? "true" : null; });
  const li = box.children[now];
  if (li && box.clientWidth) box.scrollTo({ left: li.offsetLeft - (box.clientWidth - li.offsetWidth) / 2 });  // 장 줄만 옆으로(화면은 그대로)
}
function thumb(i) {
  const img = el("img");
  const src = shots[i];
  img.src = src;
  img.alt = `${i + 1}장`;
  img.loading = "lazy";
  return img;
}
const bigImg = $("doc-big-img");
function goShot(i) {
  if (!shots.length) return onSlide.show(null, 0);
  shot = i;
  bigImg.src = shots[shot];
  bigImg.alt = `${shot + 1}장`;
  $("doc-no").textContent = `${shot + 1} / ${shots.length}`;
  markStrip(pagesBox, shot);
  // 만드는 중이 아니면 장 글을 그 자리에서 고친다(조각 85). 문서는 초안 칸에서
  const can = isPpt() && !["running", "stopping"].includes(drawnRun.status) && !(drawnRun.resumable && ["failed", "interrupted"].includes(drawnRun.status)) && kindOf(curStep()) === "design";
  onSlide.show(can ? { run: drawnRun.id, version: +verIn.value || drawnRun.version, job: shots[0] } : null, shot);
}

// 버전(조각 71): 고르면 장 그림 · 받기가 그 버전 것으로, 승인 · 수정 요청도 그 버전으로(runs.js가 picked를 보냄). 새 버전이 생기면 그리로
function drawVersions(r) {
  const vs = Array.isArray(r.versions) ? r.versions : [], key = JSON.stringify([r.id, r.version, vs.map((v) => v.v)]);
  if (key === verKey) return;
  verKey = key;
  verIn.replaceChildren(...vs.toReversed().map((v) => {
    const o = el("option", "", `버전 ${vs.indexOf(v) + 1}`), note = (v.note || "").replace(/\s+/g, " ");
    if (note) o.textContent += ` · ${note.length > 24 ? `${note.slice(0, 24)}…` : note}`;
    o.value = String(v.v);
    return o;
  }));
  verIn.value = String(r.version || "");
}
verIn.addEventListener("change", () => {
  if (!drawnRun) return;
  drawnRun.picked = +verIn.value;
  drawOutputs(filesOf(drawnRun));
  markSteps();
  if (kindOf(curStep()) === "design") {
    PANEL.design.hidden = !shots.length;
    editSay("");  // 앞 버전의 알림(이 버전의 것은 onSlide가 다시 적음)
    $("doc-state").textContent = "";
    goShot(shot);
  }
});
const filesOf = (r) => (["running", "stopping"].includes(r.status) ? null : r.versions?.find((v) => String(v.v) === verIn.value)?.files) || r.files;

// 만든 파일(run.files): 장 그림 pages/*.png는 디자인 칸, 나머지는 제목 줄의 받기(PPTX · DOCX, PDF, HTML)
function drawOutputs(files) {
  const ok = (Array.isArray(files) ? files : []).filter((f) => f && typeof f.job === "string" && typeof f.path === "string"
    && typeof f.size === "number");
  const pages = ok.filter((f) => /^pages\/p-\d+\.png$/.test(f.path)).sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }));
  const rank = (f) => ["pdf", "html"].indexOf(f.path.split(".").pop());
  const docs = ok.filter((f) => !pages.includes(f)).sort((a, b) => rank(a) - rank(b));
  // 그림 보기 경로: 고정 앞부분 + 인코딩 조각(경로는 위 꼴만)
  shots = pages.map((f) => "/api/jobs/" + encodeURIComponent(f.job) + "/image/" + f.path.split("/").map(encodeURIComponent).join("/"));
  shot = Math.min(shot, Math.max(0, shots.length - 1));
  strip(pagesBox, shots.length, "보기", thumb, goShot);
  dlBox.replaceChildren(...docs.map((f) => {  // 받기 고리는 jobs.js fileLink 그대로, 글 · 모양만(아이콘 + 확장자, 크기는 툴팁)
    const a = fileLink(f.job, f), ext = f.path.split(".").pop().toUpperCase();
    a.className = "btn sm";
    a.title = a.ariaLabel = `받기 ${ext} · ${size(f.size)}`;
    a.textContent = "";
    a.append(icon("down"), document.createTextNode(ext));
    return a;
  }));
}

for (const box of [pagesBox, draftStrip]) {  // 마우스 휠(세로)로도 옆으로 넘김, 끝에 닿으면 화면 스크롤
  box.addEventListener("wheel", (e) => {
    const d = Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY * (e.deltaMode ? 40 : 1) : 0;
    if (!d || (d > 0 ? box.scrollLeft + box.clientWidth >= box.scrollWidth - 1 : box.scrollLeft <= 0)) return;
    e.preventDefault();
    box.scrollLeft += d;
  }, { passive: false });
}
// 요약 · 초안 글 나누기: 제목 줄(# · ##)마다 한 덩이. 고치지 않은 덩이는 글자 그대로 되붙는다
export function parse(text) {
  const secs = [];
  let at = 0, head = { mark: "", title: "" };
  const cut = (end) => {
    const rest = text.slice(at, end), lead = rest.match(/^\n*/)[0], tail = rest.slice(lead.length).match(/\n*$/)[0];
    secs.push({ ...head, lead, body: rest.slice(lead.length, rest.length - tail.length), tail });
  };
  for (const m of text.matchAll(/^(#{1,2} +)(.*)$/gm)) {
    if (m.index) cut(m.index);
    head = { mark: m[1], title: m[2] };
    at = m.index + m[0].length;
  }
  cut(text.length);
  return secs;
}
export function join(secs) {
  return secs.reduce((out, s) => (out && !out.endsWith("\n") ? `${out}\n` : out) + s.mark + s.title
    + (s.body ? (s.lead || (s.mark ? "\n" : "")) + s.body : s.lead) + s.tail, "");
}
const SUB = /^부제:[ \t]*(.*)$/m;  // 표지(목차 `# 제목` 아래)의 부제 줄
// 발표 자료의 `> ` 줄(옛 초안의 발표 메모)은 보이지 않고, 그 장을 고치면 빠진다(조각 77)
const MEMO = /^(```|~~~)[^]*?(?:\n\1.*|$(?![^]))|^>(?:[ \t].*)?(?:\n|$)/gm;  // 코드 울타리(그대로 둠) 또는 메모 줄
const plain = (t) => {
  const out = isPpt() ? t.replace(MEMO, (m, fence) => fence ? m : "") : t;
  return out === t ? t : out.replace(/\n{3,}/g, "\n\n").replace(/^\n+|\n+$/g, "");
};
const bodyOf = (s) => s.cover ? s.sec.body.match(SUB)?.[1] || "" : plain(s.sec.body);
function setBody(s, v) {
  if (!s.cover) return void (s.sec.body = v);
  const one = v.replace(/\s*\n\s*/g, " ").trim(), row = one && `부제: ${one}`, b = s.sec.body;
  if (SUB.test(b)) s.sec.body = row ? b.replace(SUB, () => row) : b.replace(/^부제:.*\n?/m, "");
  else if (row) s.sec.body = /^분위기:/m.test(b) ? b.replace(/^분위기:.*$/m, (m) => `${m}\n${row}`) : `${row}\n${b}`;
}

// 직접 고치기(조각 41 · 49): 그 파일을 고치는 승인 대기면 단추 없이 바로 친다.
// 저절로 저장: 치다가 멈추면 · 칸을 벗어나면 · 답을 보내기 직전(runs.js docsflush). 서버는 보기 때 받은 sha가 지금 파일일 때만
// 저장한다(412면 그 파일은 더 저장하지 않음)
const EDIT = { "summary.md": ["toc_gate"], "toc.md": ["toc_gate", "draft_gate", "final_gate"] };  // public_docs_service.py EDIT과 같게
const editable = (rel) => drawnRun?.status === "waiting" && (EDIT[rel] || ["draft_gate", "final_gate"]).includes(drawnRun.node);
const editSay = (text) => line($("doc-edit-err"), text);
const filePath = (rel) => rel.split("/").map(enc).join("/");
onSlide.setup({ send, refused, say: editSay, state: (t) => { $("doc-state").textContent = t; }, run: () => drawnRun?.id });
const SAVE_MS = 1500;  // 치다가 이만큼 멈추면 저장
const unsaved = new Map();  // 닫을 때 저장하지 못한 글 {text, sha}: 같은 파일을 다시 열고 파일이 그대로면 되살린다
const keyOf = (p, rel) => `${p}\n${rel}`;
const textOf = (ed) => join(ed.secs);
const mark = (ed, text) => { if (eds.includes(ed)) $("doc-state").textContent = text; };  // 제목 줄 상태 글(닫힌 파일은 조용히)
const sayWhy = () => editSay(eds.find((x) => x.why)?.why || "");

function closeFiles() {  // 칸 비우기: 늦게 온 보기 답은 버리고(차례 +1), 저장하지 않은 글은 저장해 둔다
  showing++;
  const old = eds;
  eds = [];
  askTop([]);
  askEd = null;
  $("doc-state").textContent = "";
  editSay("");
  for (const ed of old) {
    if (textOf(ed) === ed.saved) continue;
    flush(ed).then((ok) => {  // 못 하면 까닭을 알리고 다시 열 때 되살린다(고친 글을 잃지 않게)
      if (ok) return;
      if (!ed.dead) unsaved.set(keyOf(ed.p, ed.rel), { text: textOf(ed), sha: ed.sha });
      editSay(`${ed.rel}: ${ed.why || "저장하지 못했습니다"}${ed.dead ? "" : "(다시 열면 고친 글이 남아 있습니다)"}`);
    });
  }
}
async function openFiles(kind, rels) {
  const n = showing, p = viewProject;
  const out = (t) => { if (n === showing) editSay(t); };  // 버린 앞 요청의 실패는 지금 칸에 적지 않는다
  const got = await Promise.all(rels.map(async (rel) => {
    const r = await send(`/api/docs/${enc(p)}/view/${filePath(rel)}`, {}, "파일을 받지 못했습니다(연결 확인)", undefined, out);
    if (!r) return null;
    if (!r.ok) return void await refused(r, out);
    return { rel, text: await r.text(), sha: r.headers.get("x-sha") };
  }));
  if (n !== showing) return;  // 그사이 다른 칸 · 실행을 골랐다
  eds = got.filter(Boolean).map(({ rel, text, sha }) => {
    const can = Boolean(sha) && editable(rel), kept = unsaved.get(keyOf(p, rel)), back = kept && kept.sha === sha && can;
    if (kept && kept.sha !== sha) unsaved.delete(keyOf(p, rel));  // 그사이 파일이 바뀌었으면 되살리지 않는다
    return { p, rel, sha, saved: text, secs: parse(back ? kept.text : text), can, timer: 0, busy: null, dead: false, why: "" };
  });
  if (eds.some((ed) => textOf(ed) !== ed.saved)) $("doc-state").textContent = "저장 전";
  if (kind === "sum") drawSum();
  else drawDraft();
}
function touch(ed) {  // 한 글자 칠 때마다
  if (ed.dead) return;
  mark(ed, "저장 전");
  clearTimeout(ed.timer);
  ed.timer = setTimeout(() => flush(ed), SAVE_MS);
}
async function flush(ed) {  // 저장할 것이 있으면 저장(한 번에 하나). 저장된 상태로 끝났는가
  clearTimeout(ed.timer);
  while (ed.busy) await ed.busy;
  if (ed.dead) return false;
  const text = textOf(ed);
  if (text === ed.saved) {  // 쳤다가 되돌림: 저장할 것 없음
    if ($("doc-state").textContent === "저장 전") mark(ed, "저장됨");
    return true;
  }
  mark(ed, "저장 중");
  ed.busy = save(ed, text);
  const ok = await ed.busy;
  ed.busy = null;
  return ok && flush(ed);  // 저장하는 사이 더 친 글
}
async function save(ed, text) {
  const out = (t) => { ed.why = t; if (eds.includes(ed)) sayWhy(); };
  const r = await send(`/api/docs/${enc(ed.p)}/edit/${filePath(ed.rel)}`, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ text, sha: ed.sha }) }, "저장하지 못했습니다(연결 확인)", undefined, out);
  if (!r?.ok) {
    if (r) {
      await refused(r, out);  // 칸은 그대로(고친 글을 잃지 않게)
      ed.dead = r.status === 409 || r.status === 412;  // 승인 대기가 끝남 · 그사이 파일이 바뀜: 더 저장하지 않음
    }
    mark(ed, "저장 못 함");
    return false;
  }
  ed.saved = text;
  ed.sha = (await r.json().catch(() => ({}))).sha;
  unsaved.delete(keyOf(ed.p, ed.rel));
  mark(ed, textOf(ed) === text ? "저장됨" : "저장 전");
  out("");
  document.dispatchEvent(new CustomEvent("docsedited"));  // runs.js: 승인 줄(고친 초안 알림)을 바로 다시
  return true;
}

// 요약 칸: 문서 한 장(조각 65), 절마다 한 줄(왼쪽 제목 · 오른쪽 글). 보이는 모양 그대로 고친다(inplace.js)
function heading(sec) {  // 절 제목: 표지(`#`)는 크게, `NN 제목`은 번호를 따로
  if (sec.mark.trim() === "#") return el("h3", "cov", sec.title);
  const h = el("h3"), m = sec.title.match(/^(\d{2}) +(.+)$/);
  if (!m) h.textContent = sec.title;
  else h.append(el("span", "no", m[1]), el("span", "", m[2]));
  return h;
}
function card(ed, sec) {
  const blk = el("section", "blk"), box = el("div", "claude"), last = { name: "" };
  fill(box, sec.body, ed.can ? {
    label: sec.title || "글",
    input: (text) => { sec.body = text; touch(ed); },
    blur: () => flush(ed),
  } : null, /^\s+- 근거(?: 자료)?: /m.test(sec.body) ? { kv: true, cell: (n, v) => n === "근거" ? fileChips(v, last) : null } : {});  // 요점마다 근거 칩(조각 106)
  if (sec.title) blk.append(heading(sec));
  blk.append(box);
  if (ed.can) blk.classList.add("can");
  return blk;
}
// 목차(조각 67): 절마다 위 머리줄([NN] 제목 · [N장]) · 아래 이름-값 칸. 이름은 화면에서만 바꿔 보인다
const PGS = /^- 쪽 배분: *((?:약 *)?(\d+(?:\.\d+)?) *(장|쪽))/m;
const pagesOf = (sec) => sec.body.match(PGS);
function totalOf(ed) {  // 총 장 수: 장 구상 `- [n]`의 가장 큰 n, 없으면 쪽 배분 합. 단위가 섞이면 없음
  const shots = ed.secs.flatMap((x) => [...x.body.matchAll(/^\s*- \[(\d+)\]/gm)].map((m) => +m[1]));
  if (shots.length) return `총 ${Math.max(...shots)}장`;
  const all = ed.secs.map(pagesOf).filter(Boolean), sum = all.reduce((n, m) => n + +m[2], 0);
  return all.length && all.every((m) => m[3] === all[0][3]) ? `총 ${sum}${all[0][3]}` : "";
}
const shortName = (name) => name.replace(/^[0-9a-f-]{36}_/i, "").replace(/(\.[a-z0-9]{2,5})\.txt$/i, "$1");  // 올릴 때 붙은 UUID · 뽑은 글 `.txt`는 안 보임
function sources(v, last) {  // 근거 자료 값 -> [{name, note}]. 파일 이름이 아닌 것이 섞이면 null(글 그대로)
  const out = [], parts = [""];
  let deep = 0;
  for (const x of v.split(/( · |, )/)) {  // 괄호 밖 나열만(괄호 안의 괄호도: `예산(안)`)
    if (!deep && /^( · |, )$/.test(x)) parts.push("");
    else {
      parts[parts.length - 1] += x;
      deep = Math.max(0, deep + x.split("(").length - x.split(")").length);
    }
  }
  for (const part of parts) {
    const m = part.match(/^(같은 파일|.+\.[A-Za-z0-9]{2,5})\s*(?:\((.*)\))?$/);
    const name = m?.[1] === "같은 파일" ? out.at(-1)?.name || last.name : m?.[1];
    if (!name) return null;
    out.push({ name, note: m[2] || "" });
  }
  return out;
}
function fileChips(v, last) {  // 파일 칩: 올린 자료면 누르면 큰 보기
  const list = sources(v, last), box = el("div", "fchips"), files = project(viewProject)?.files || [];
  if (!list) return null;
  last.name = list.at(-1).name;
  box.append(...list.map(({ name, note }) => {
    const i = files.findIndex((f) => f.name === name || `${f.name}.txt` === name), show = shortName(name);
    const c = el(i < 0 ? "span" : "button", "srcf");
    if (i >= 0) {
      c.type = "button";
      c.addEventListener("click", () => viewSource(files, i, note));
    }
    c.title = i < 0 ? name : files[i].name;
    c.append(el("span", "ext", show.split(".").pop().toUpperCase()), el("b", "", show), ...(note ? [el("small", "", note)] : []));
    return c;
  }));
  return box;
}
function tocCards(ed) {
  const last = { name: "" }, total = el("span", "badge");  // last: `같은 파일`이 가리키는 앞 절 파일
  const redraw = () => { total.textContent = totalOf(ed); total.hidden = !total.textContent; };
  redraw();
  return ed.secs.filter((x) => x.title || x.body).map((sec) => {
    const blk = el("section", "blk stack"), box = el("div", "claude"), cov = sec.mark.trim() === "#", no = /^\d{2} /.test(sec.title);
    const pgs = el("span", "pgs"), hd = el("div", cov ? "hd cov" : "hd");
    const page = () => { pgs.textContent = pagesOf(sec)?.[1] || ""; pgs.hidden = !pgs.textContent; };
    const on = (label) => ed.can ? { label, blur: () => flush(ed), input: (text) => { sec.body = text; page(); redraw(); touch(ed); } } : null;
    if (cov) {
      const lines = sec.body.split("\n"), k = lines.findIndex((x) => !/^(분위기|부제):/.test(x)), n = k < 0 ? lines.length : k;
      const head = lines.slice(0, n), rest = lines.slice(n);
      const m = head.find((x) => x.startsWith("분위기:"))?.match(/^분위기: *(.*?)(?: *\((.*)\))?$/);
      const mood = el("span", "badge mood", m?.[1] || ""), why = el("span", "why", m?.[2] || ""), subt = el("p", "sub", head.find((x) => x.startsWith("부제:"))?.replace(/^부제: */, "") || "");
      const put = (key, text) => {  // 머리의 그 줄만 바꿈
        head.splice(head.findIndex((x) => x.startsWith(key)), 1, `${key} ${text}`);
        on("").input([...head, ...rest].join("\n"));
      };
      const moodPut = () => put("분위기:", lineOf(mood) + (lineOf(why) ? ` (${lineOf(why)})` : ""));
      if (ed.can) {
        if (subt.textContent) edit(subt, "부제", true, () => put("부제:", lineOf(subt)), () => flush(ed));
        if (m) for (const [e, label] of [[mood, "분위기"], [why, "분위기 이유"]]) if (e.textContent) edit(e, label, true, moodPut, () => flush(ed));
      }
      const meta = el("div", "meta");
      meta.append(...[mood, why].filter((e) => e.textContent), total);
      hd.append(el("h3", "", sec.title), ...(subt.textContent ? [subt] : []), meta);
      blk.append(hd);
      if (rest.join("").trim()) {
        const o = on("표지");
        fill(box, rest.join("\n"), o && { ...o, input: (text) => { rest.splice(0, rest.length, ...text.split("\n")); o.input([...head, ...rest].join("\n")); } });
        blk.append(box);
      }
    } else {
      const req = sec.title === "요구 항목", h = heading(sec);
      if (req) {
        h.textContent = "요청 조건";
        blk.className += " req";
      }
      page();
      hd.append(h, ...(no ? [pgs] : []));
      if (sec.title) blk.append(hd);
      fill(box, sec.body, on(req ? "요청 조건" : sec.title || "글"), no ? { kv: true, label: (n) => n === "요구 항목" ? "다룰 내용" : n,
        cell: (n, v) => n.startsWith("근거") ? fileChips(v, last) : null } : { kv: req ? false : undefined });
      blk.append(box);
    }
    if (ed.can) blk.className += " can";
    return blk;
  });
}
async function viewSource(files, i, note = "") {  // 자료 누르면 큰 보기(조각 63): PDF는 원본, 그 밖은 뽑아 둔 글
  const list = files.map((f) => {
    const link = el("a"), text = "/api/docs/" + enc(viewProject) + "/view/text/" + enc(`${f.name}.txt`);
    link.href = "/api/docs/" + enc(viewProject) + "/inputs/" + enc(f.name);
    const own = "/api/docs/" + enc(viewProject) + "/inputs/view/" + enc(f.name);
    return /\.pdf$/i.test(f.name) ? { name: shortName(f.name), link, tag: "iframe", src: own, text } : { name: shortName(f.name), link, tag: "pre", src: text };
  });
  // 근거 칩(조각 106): 칩에 적힌 쪽 · 절 제목 · 문구가 있는 자리만
  const it = list[i], at = viewProject;
  if (note) it.paint = (pre, t) => paint(pre, t, note);  // 글로 보일 때(PDF가 아닌 자료 · PDF 보기가 없는 폰)
  if (note && it.tag === "iframe") {
    const r = await request("/api/docs/" + enc(at) + "/inputs/cite/" + enc(files[i].name) + "?note=" + enc(note)).catch(() => null);
    const found = r?.ok ? await r.json() : [];
    if (at !== viewProject) return;  // 기다리는 동안 다른 작업으로 옮김
    if (found.length) it.node = cuts(found, files[i].name);
    else it.name += " · 적힌 부분을 찾지 못해 전체";
  }
  showFiles(note ? [it] : list, note ? 0 : i);
}
function cuts(found, name) {  // 찾은 자리마다 그 쪽 그림을 잘라서: 이름 · 쪽 · 그림(그 글 줄은 칠함)
  const box = el("div", "cites"), pct = (x) => `${(100 * x).toFixed(2)}%`;
  box.append(...found.map((c) => {
    const fig = el("figure"), cap = el("figcaption"), cut = el("div", "cut"), img = el("img"), tall = c.bottom - c.top;
    cap.append(el("b", "", c.label), el("span", "", `${c.page}쪽`));
    cut.style.aspectRatio = `${c.w} / ${(c.h * tall).toFixed(2)}`;
    img.src = "/api/docs/" + enc(viewProject) + "/inputs/page/" + enc(name) + "?n=" + enc(c.page);
    img.alt = `${c.page}쪽 ${c.label}`;
    img.style.top = pct(-c.top / tall);
    cut.append(img);
    if (c.hit) {
      const h = c.hit, hit = el("i", "hit");  // 왼쪽 · 위 · 오른쪽 · 아래
      Object.assign(hit.style, { left: pct(h[0]), width: pct(h[2] - h[0]), top: pct((h[1] - c.top) / tall), height: pct((h[3] - h[1]) / tall) });
      cut.append(hit);
    }
    fig.append(cap, cut);
    return fig;
  }));
  return box;
}
function paint(pre, t, note) {  // 뽑은 글: 적힌 문구를 칠하고 첫 자리로. 빈칸 · 기호는 달라도 같은 글
  const spots = [];
  for (const p of note.split(/ · |[,;] /)) {
    const re = [...p.replace(/[^0-9A-Za-z가-힣]/g, "")].join("[^0-9A-Za-z가-힣]*");
    const m = re && (t.match(new RegExp(`(?<=^[^0-9A-Za-z가-힣\\n]*)${re}`, "im")) || t.match(new RegExp(re, "i")));  // 줄 머리(제목)에 있는 것 먼저
    if (m) spots.push([m.index, m.index + m[0].length]);
  }
  let end = 0;
  const out = [];
  for (const [a, b] of spots.sort((x, y) => x[0] - y[0])) {
    if (a < end) continue;
    out.push(document.createTextNode(t.slice(end, a)), el("mark", "", t.slice(a, b)));
    end = b;
  }
  if (!out.length) return;
  pre.replaceChildren(...out, document.createTextNode(t.slice(end)));
  out[1].scrollIntoView?.({ block: "center" });
}
// 추가 요청(조각 65): 항목마다 답 칸. 답은 그 항목 아래 `  - 답: …` 한 줄로
// 요약 파일에 남고 초안 단계가 읽는다(workflows/public_docs/doc_common_rules.md)
const ASK = new Set(["추가 요청", "확인할 것"]);  // 확인할 것 = 조각 65 앞 이름
function asksOf(body) {  // [{q: 물음 줄들, a: 답}]
  const items = [];
  for (const x of body.split("\n")) {
    const a = x.match(/^\s+- 답: *(.*)$/), last = items.at(-1);
    if (a && last) last.a = a[1];
    else if (last && /^\s+\S/.test(x)) last.q.push(x);
    else if (x.trim()) items.push({ q: [x], a: "" });
  }
  return items.filter((x) => !/^(- *)?없음([^가-힣]|$)/.test(x.q[0]));
}
function askRow(ed, sec, top) {  // 달라고 한 것이 없으면 null. top: 승인 줄 안(답할 수 있을 때), 아니면 요약 한 장의 한 줄
  const items = asksOf(sec.body), blk = el("section", top ? "askset" : "blk"), h = heading(sec), box = el("div", "asks");
  if (!items.length) return null;
  const todo = () => h.classList.toggle("todo", ed.can && items.some((x) => !x.a));
  box.append(...items.map((x) => {
    const row = el("div", "askq"), q = el("div", "claude"), said = x.q.join("\n").replace(/^- +/, "");
    build(md(said), q);
    row.append(q);
    if (ed.can) {
      const t = el("textarea");
      t.rows = 1;
      t.maxLength = 1000;
      t.value = x.a;
      t.placeholder = "답";
      t.spellcheck = false;
      t.ariaLabel = `답: ${said}`;
      t.addEventListener("input", () => {
        x.a = t.value.replace(/\s*\n\s*/g, " ").trim();
        sec.body = items.flatMap((y) => y.a ? [...y.q, `  - 답: ${y.a}`] : y.q).join("\n");
        todo();
        touch(ed);
      });
      t.addEventListener("blur", () => flush(ed));
      row.append(t);
    } else if (x.a) row.append(el("p", "", x.a));
    return row;
  }));
  todo();
  if (top) {
    const hd = el("div", "ah");
    hd.append(h, ...(canAdd() ? [addButton()] : []));
    blk.append(hd, box);
    return blk;
  }
  if (canAdd()) box.append(addButton());
  blk.append(h, box);
  return blk;
}
// 요약 승인에서 자료 더하기: 그 작업의 등급으로(더 높은 등급이면 서버가 다음 단계를 막는다, public_docs_service.py grade_problem)
const runGrade = () => drawnRun?.input?.grade || project(viewProject)?.files[0]?.grade || "";
const canAdd = () => drawnRun?.status === "waiting" && drawnRun.node === "toc_gate" && Boolean(runGrade());
function addButton() {
  const b = el("button", "btn sm add");
  b.type = "button";
  b.append(icon("plus"), el("span", "", "자료 추가"));
  b.addEventListener("click", () => openPicker(viewProject));
  return b;
}
let askEd = null;  // 승인 줄에 답 칸을 그린 파일
function askTop(rows) {  // 승인 줄 안의 답 칸(조각 68): 있으면 아래 요청 입력칸은 '그 밖에' 요청할 것
  const box = $("doc-asks"), note = $("run-feedback");
  box.replaceChildren(...rows);
  box.hidden = !rows.length;
  note.placeholder = note.ariaLabel = rows.length ? "그 밖에 요청할 것" : "고칠 점";
}
let sumRun = "";  // 요약 칸에 그린 실행
function drawSum() {
  const ed = eds[0], sheet = el("div", "sheet"), rows = (ed?.secs || []).filter((x) => x.title || x.body);
  const top = Boolean(ed?.can) && ed.rel !== "toc.md";  // 답할 수 있으면 승인 줄에서, 지난 요약이면 요약 한 장에서 답을 보기만
  const asks = rows.filter((x) => ASK.has(x.title)).map((x) => askRow(ed, x, top)).filter(Boolean);
  if (!top || ed !== askEd) askTop(top ? asks : []);  // 자료를 더한 뒤 다시 그릴 때는 치던 답 칸을 그대로 둔다
  askEd = top ? ed : null;
  if (ed?.rel === "toc.md") sheet.append(...tocCards(ed));
  else sheet.append(...(top ? [] : asks), ...rows.filter((x) => !ASK.has(x.title)).map((x) => card(ed, x)));
  const files = project(viewProject)?.files || [], add = !asks.length && canAdd();
  if (files.length || add) {
    const blk = el("section", "blk"), ul = el("ul", "srcs");
    ul.append(...files.map((f, i) => {
      const li = el("li"), b = el("button");
      b.type = "button";
      b.addEventListener("click", () => viewSource(files, i));
      b.append(el("span", "ext", f.name.split(".").pop().toUpperCase()), el("b", "", shortName(f.name)), el("small", "", `${KIND[f.kind] || ""} · ${size(f.size)}`));
      li.append(b);
      return li;
    }));
    const box = el("div", "mats");
    box.append(ul);
    if (add) box.append(addButton());
    blk.append(el("h3", "", `자료 ${files.length}개`), box);
    sheet.append(blk);
  }
  PANEL.sum.replaceChildren(sheet);
  PANEL.sum.hidden = !ed;
  if (sumRun !== drawnRun.id) PANEL.sum.scrollTop = 0;  // 다른 작업은 맨 위부터(조각 60: 숨겨도 스크롤 자리가 남음)
  sumRun = drawnRun.id;
  tellLate();
}

// 초안 칸: `##` 하나가 장 하나(문서면 절 하나). 큰 틀은 지금 장이고, 그 글을 눌러 그 자리에서 고친다(조각 76: 표시한 곳에서
// 바로 고치고, 오른쪽 고치기 화면은 없앰). 작은 장이 바로 따라온다
function kicker(ed) {  // 장 제목 위 작은 글: 디자인이 다는 목차의 절 이름(`## NN 이름`). 목차에 그 절이 하나가 아니면 파일 이름(읽기만)
  const head = ed.rel.slice(0, "draft/NN".length), no = head.slice(-2), toc = eds.find((x) => x.rel === "toc.md");
  const hits = (toc?.secs || []).filter((x) => x.mark.trim() === "##").map((sec) => ({ sec, m: sec.title.match(/^(\d{1,2})[.)]?(?:\s+(.*))?$/) }))
    .filter(({ m }) => m && +m[1] === +no);
  if (hits.length === 1 && eds.filter((x) => x.rel.startsWith(head)).length === 1) {  // 번호가 겹치면 어느 절인지 알 수 없다
    return { ed: toc, sec: hits[0].sec, no: hits[0].m[1], name: hits[0].m[2] || "" };
  }
  return { no, name: ed.rel.slice("draft/NN_".length, -".md".length).replaceAll("_", " ") };
}
function columns(body) {  // 발표 자료 장: 글머리 하나가 덩이 하나, 수에 따라 단 수(소제목 · 문단 · 표는 한 줄을 다 씀)
  const n = [...body.childNodes].flatMap((x) => x.tagName === "DIV" ? [...x.childNodes] : [x]).filter((x) => /^[UO]L$/.test(x.tagName)).reduce((sum, x) => sum + x.childNodes.length, 0);
  body.className = `bl ${n > 6 ? "c4" : n > 4 || n === 3 ? "c3" : n > 1 ? "c2" : "c1"}`;
}
function wire(s, box, live = false) {  // live: 큰 틀, 고칠 수 있는 파일이면 그 자리에서 고친다
  const body = el("div", "bl"), title = el("b", "t", s.sec.title), blur = () => flush(s.ed), out = [title, body];
  const grid = !s.cover && isPpt(), on = live && s.ed.can ? (put) => { put(); if (grid) columns(body); follow(s); } : null;
  if (s.cover) {
    const text = bodyOf(s);
    if (text) body.append(document.createTextNode(text));
    if (on) edit(body, "부제", true, () => on(() => setBody(s, lineOf(body))), blur);
  } else {
    const was = s.sec.body, shown = bodyOf(s), take = (t) => setBody(s, t === shown ? was : t);  // 되돌리면 파일 글 그대로(메모도)
    // 빈 장은 빈 덩이 하나
    fill(body, shown || (on && grid ? "- " : ""), on && { label: "장 내용", blur, input: (t) => on(() => take(t === "- " ? "" : t)) }, { kv: false });
    if (on) fresh(body, grid);
  }
  if (grid) {
    const k = kicker(s.ed), name = el("span", "", k.name), top = el("span", "k", `${k.no} `);
    top.append(name);
    out.unshift(top);
    if (on && k.ed?.can) {
      edit(name, "절 이름", true, () => {
        k.sec.title = `${k.no} ${lineOf(name)}`;
        fit(box);
        touch(k.ed);
        slides.forEach((x, i) => { if (x.ed === s.ed) fit(wire(x, thumbOf(i))); });
      }, () => flush(k.ed));
    }
  }
  body.dataset.ph = on ? (s.cover ? "부제" : "내용") : "";
  if (grid) columns(body);
  if (on) edit(title, "장 제목", true, () => on(() => { s.sec.title = lineOf(title); }), blur);
  box.className = `wire${s.cover ? " cover" : ""}${isPpt() ? "" : " doc"}`;
  box.replaceChildren(...out);
  return box;
}
function follow(s) {  // 큰 틀에서 친 것 -> 작은 장. 치는 틀은 다시 그리지 않는다(커서)
  fit(paper.firstElementChild);
  fit(wire(s, thumbOf(slide)));
  touch(s.ed);
}
function fit(w) {  // 장 틀보다 긴 글은 들어갈 때까지 글씨를 줄인다(절반까지, 그래도 넘치면 스크롤). 문서는 종이가 늘어나 넘치지 않음
  const bl = [...w.childNodes].at(-1), over = () => bl.scrollHeight > bl.clientHeight + 1;
  let k = 100;
  for (w.style.setProperty("--fit", 1); k > 50 && over(); w.style.setProperty("--fit", k / 100)) k -= 5;
  bl.classList.toggle("more", over());
}
const paper = $("draft-wire"), thumbOf = (i) => draftStrip.children[i].firstElementChild.firstElementChild;
function refit() {  // 화면에 보일 때 · 틀 크기가 바뀔 때(가려진 동안은 잴 수 없다)
  if (!slides.length || !paper.firstElementChild) return;
  fit(paper.firstElementChild);
  slides.forEach((_, i) => fit(thumbOf(i)));
}
new ResizeObserver(refit).observe(paper);
function drawDraft() {
  slides = eds.flatMap((ed) => ed.rel === "toc.md"
    ? ed.secs.filter((x) => x.mark.trim() === "#").slice(0, 1).map((sec) => ({ ed, sec, cover: true }))
    : ed.secs.filter((x) => x.mark.trim() === "##" || plain(x.body).trim()).map((sec) => ({ ed, sec })));
  strip(draftStrip, slides.length, "보기", (i) => wire(slides[i], el("div")), goSlide);
  PANEL.draft.hidden = !slides.length;
  goSlide(Math.min(slide, Math.max(0, slides.length - 1)));
  refit();
}
function goSlide(i) {
  if (!slides.length) return;
  slide = i;
  const s = slides[slide];
  paper.replaceChildren(wire(s, el("div"), true));
  paper.scrollTop = 0;
  fit(paper.firstElementChild);
  $("draft-no").textContent = `${slide + 1} / ${slides.length}`;
  markStrip(draftStrip, slide);
}

// ←/→ 앞 · 다음 장(조각 106): 글을 치는 칸 · 열린 창에서는 원래대로
document.addEventListener("keydown", (e) => {
  const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key], t = e.target;
  if (!d || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented || screen.hidden || !drawnRun) return;
  if (t.isContentEditable || t.closest?.("input, textarea, select") || document.querySelector("dialog[open]")) return;
  const draft = !PANEL.draft.hidden, box = draft ? draftStrip : pagesBox, now = draft ? slide : shot;
  if (!draft && PANEL.design.hidden || !box.children[now + d]) return;
  e.preventDefault();
  const held = box.contains(document.activeElement);
  (draft ? goSlide : goShot)(now + d);
  if (held) box.children[now + d].firstElementChild.focus({ preventScroll: true });  // 장 줄에서 눌렀으면 초점도 그 장으로
});

document.addEventListener("docsflush", (e) => {  // runs.js: 답을 보내기 직전. 이 작업에 올리던 자료도 다 올린 뒤에
  e.detail.push(...eds.filter((ed) => ed.can).map(flush), onSlide.flush(drawnRun?.id));
  if ([job, ...queue].some((j) => j?.run && j.run === viewProject)) e.detail.push(idle);
});
addEventListener("beforeunload", (e) => {  // 저장하지 않은 글이 있으면 탭을 닫을 때 브라우저가 묻는다
  if (unsaved.size || onSlide.waiting() || eds.some((ed) => !ed.dead && textOf(ed) !== ed.saved)) e.preventDefault();
});

document.addEventListener("docsremoved", () => refresh());  // runs.js [프로젝트 삭제] 뒤 목록 · 칩 다시

document.addEventListener("rundrawn", (e) => {  // runs.js: 고른 실행을 그림(조회마다)
  const r = e.detail, docs = r?.flow === "public_docs";
  if (!docs || !drawnKey.startsWith(`${r.id}|`)) {  // 다른 실행: 칸을 비우고 처음부터
    closeFiles();
    pick = pickAt = panelKey = drawnKey = viewProject = "";
    slide = shot = 0;
    for (const box of [...Object.values(PANEL), dlBox, $("doc-wait")]) box.hidden = true;
  }
  drawnRun = docs ? r : null;
  if (!docs) return;
  drawVersions(r);
  if (verIn.value) r.picked = +verIn.value;
  viewProject = r.input?.project || "";
  const key = `${r.id}|${r.status}|${r.node}|${JSON.stringify(filesOf(r) || [])}`, same = key === drawnKey;
  drawnKey = key;
  if (!same) drawOutputs(filesOf(r));
  markSteps();  // 단계 탭은 조회마다 새로 그려진다
  if (same) return tellLate();
  refresh(true);
});

for (const [id, set] of [["dc-format", (v) => { fmt = v; }], ["dc-purpose", (v) => { purpose = v; }]]) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button[data-v]");
    if (!b) return;
    set(b.dataset.v);
    drawFormat();
  });
}
upBtn.addEventListener("click", () => {  // [자료]: 이름부터 보고 파일 칸을 열고, 고르면 바로 올린다
  const why = !name() ? "이름을 적으세요" : taken(name()) ? TAKEN : "";
  say(why);
  if (why) return;
  openPicker();
});
function openPicker(run = "") {
  aim = run;
  fileIn.accept = (data?.exts?.source || []).map((x) => `.${x}`).join(",");
  fileIn.value = "";  // 실패한 파일을 다시 골라도 change가 오게
  fileIn.click();
}
// 여러 개 고르기. 올리는 중에 더 고르면 뒤에 붙는다
fileIn.addEventListener("change", () => take([...(fileIn.files || [])], aim));
const form = $("docs-form"), isFile = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
function undrag() {
  form.classList.remove("drop");
  PANEL.sum.classList.remove("drop");
  tplBox.classList.remove("drop");
}
const onRun = () => screen.dataset.page === "run";  // 작업 페이지에서는 그 작업의 요약 승인에만 더한다(조각 65)
screen.addEventListener("dragover", (e) => {  // 끌어 놓기: Docs 화면 어디든 자료, 서식 보관함이 열려 있으면 서식
  if (!isFile(e)) return;
  e.preventDefault();
  if (tplBox.open) return void tplBox.classList.add("drop");
  if (onRun()) return void (canAdd() && PANEL.sum.classList.add("drop"));
  form.classList.add("drop");
});
screen.addEventListener("dragleave", (e) => {
  if (!screen.contains(e.relatedTarget)) undrag();
});
screen.addEventListener("drop", (e) => {
  if (!isFile(e)) return;
  e.preventDefault();  // 브라우저가 파일을 열지 않게
  undrag();
  if (tplBox.open) return void addTpls([...(e.dataTransfer.files || [])]);
  const run = onRun();
  if (run && !canAdd()) return;
  take([...(e.dataTransfer.files || [])], run ? viewProject : "");
});
$("doc-mark-x").addEventListener("click", () => {
  marksBox.hidden = true;
  say("");
  next();  // 이 파일만 빼고 다음 파일
});
$("doc-confirm").addEventListener("click", async () => {
  const more = hidden ? `(보이지 않은 자리 ${hidden}곳 포함)` : "";
  if (await ask("대외비 문서가 아닙니까?", `걸린 자리를 확인했습니다${more}. 올리면 뽑은 글을 Claude가 읽고, 읽힌 내용은 회수되지 않습니다`, { ok: "올리기" })) upload(true);
});
$("docs-form").addEventListener("submit", (e) => {
  e.preventDefault();
  start();
});
nameIn.addEventListener("input", () => {
  drawProject();
  if (name() && !NAME_OK.test(name())) say(NAME_MSG);
  else if (err.textContent === NAME_MSG) say("");
});
for (const x of [nameIn, teamIn, authorIn, logoIn]) x.addEventListener("keydown", (e) => {  // 이름 · 팀 · 작성자 칸 Enter로 실행이 시작되지 않게(작성창 form 안). 한글 조합 중 Enter는 입력기에 맡김
  if (e.key === "Enter" && !e.isComposing) e.preventDefault();
});
screen.addEventListener("show", () => refresh());  // shell.js: Docs 화면을 열 때
document.addEventListener("visibilitychange", () => {
  if (!screen.hidden && document.visibilityState === "visible") refresh();
});
logoIn.checked = true;
drawFormat();
