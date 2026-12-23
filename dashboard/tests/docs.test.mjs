// static/docs.js 시험(조각 17): node --test tests/docs.test.mjs (node 22 이상). 가짜 DOM · 가짜 fetch로
// 이름 한 칸 · 등급 칩 · 서식 체크 · 올리기(표지 확인) · 파일 목록 · 실행 · 결과 보기(rundrawn)를 본다
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class El {  // docs.js · jobs.js · md.js가 쓰는 만큼만
  constructor() {
    this.kids = [];
    this.on = {};
    this.value = "";
    this.dataset = {};
    this.cls = new Set();
    this.style = { setProperty: (k, v) => { this.style[k] = v; } };
    this.classList = { add: (c) => this.cls.add(c), remove: (c) => this.cls.delete(c),
      toggle: (c, on) => void (on ? this.cls.add(c) : this.cls.delete(c)) };
  }
  contains() { return false; }
  addEventListener(name, fn) { const was = this.on[name]; this.on[name] = was ? (e) => { was(e); fn(e); } : fn; }
  click() { this.clicked = (this.clicked || 0) + 1; }  // [올리기]가 숨은 파일 칸을 연다
  showModal() { this.open = true; }  // 장 그림 큰 보기(<dialog>)
  close() { this.open = false; }
  get children() { return this.kids; }
  get firstElementChild() { return this.kids[0]; }
  get lastElementChild() { return this.kids.at(-1); }
  append(...kids) { this.kids.push(...kids); for (const k of kids) k.up = this; }
  replaceChildren(...kids) { this.kids = []; this.append(...kids); }
  get nodeType() { return 1; }  // 요약 카드(inplace.js)가 읽는 만큼
  get childNodes() { return this.kids; }
  focus() { this.focused = true; }
  scrollTo() {}
  querySelectorAll() { return this.kids; }
  removeAttribute() {}
}

const els = {}, pending = [], asked = [], fired = [], docOn = {};
function chips(id, values) {  // 칩 줄: data-v 단추들
  els[id] = new El();
  els[id].kids = values.map((v) => Object.assign(new El(), { dataset: { v } }));
}
chips("dc-format", ["ppt", "doc"]);
chips("dc-purpose", ["일반", "국책과제", "브리핑", "제안서"]);
globalThis.document = {
  getElementById: (id) => (els[id] ??= new El()),
  createElement: (tag) => Object.assign(new El(), { tagName: tag.toUpperCase() }),
  createElementNS: () => Object.assign(new El(), { href: { baseVal: "" }, classList: { add() {} } }),
  createTextNode: (text) => ({ text, data: text, nodeType: 3 }),
  visibilityState: "visible",
  querySelector: (q) => (q === "dialog[open]" && els["file-view"]?.open ? els["file-view"] : null),
  addEventListener: (name, fn) => { docOn[name] = fn; },
  dispatchEvent: (ev) => fired.push(ev),
};
let onSize = null;  // 초안 장 틀 크기가 바뀔 때(ResizeObserver)
globalThis.ResizeObserver = class { constructor(fn) { onSize = fn; } observe() {} };
globalThis.matchMedia = () => ({ matches: true, addEventListener() {} });
const winOn = {};
globalThis.location = { hash: "" };  // 작성창(#docs/new)을 떠나면 작성 중으로 남긴다
globalThis.addEventListener = (name, fn) => { winOn[name] = fn; };
function go(hash) {  // 주소 바꾸기 + hashchange
  globalThis.location.hash = hash;
  winOn.hashchange();
}
globalThis.setInterval = () => 0;
globalThis.setTimeout = () => 0;
globalThis.confirm = (text) => asked.push(text) > 0;
// 확인창(jobs.js ask, 조각 72): 가짜 창은 열리면 globalThis.confirm("제목 본문")으로 바로 답하고 닫힌다(답은 다음 마이크로태스크)
{
  const get = document.getElementById, txt = (id) => get(id).textContent || "";
  const box = { open: false, returnValue: "", onclose: null, showModal() {
    box.returnValue = globalThis.confirm(`${txt("ask-title")} ${txt("ask-body")}`.trim()) ? "ok" : "";
    queueMicrotask(() => box.onclose?.());
  } };
  document.getElementById = (id) => (id === "ask" ? box : get(id));  // 시험이 요소 표를 비워도 같은 창
}
globalThis.fetch = (url, opt) => new Promise((resolve) => pending.push({ url, opt, resolve }));
const at = (name) => new URL(`../static/${name}`, import.meta.url).href;
const code = (name) => readFileSync(new URL(`../static/${name}`, import.meta.url), "utf8");
const mdAt = (text) => text.replace('"/static/md.js"', JSON.stringify(at("md.js")));
const dataUrl = (text) => "data:text/javascript," + encodeURIComponent(text);
const inplaceUrl = dataUrl(mdAt(code("inplace.js")));
const { parts } = await import(inplaceUrl);
const slideUrl = dataUrl(code("slide.js").replace('"/static/inplace.js"', JSON.stringify(inplaceUrl)).replace('"/static/jobs.js"', JSON.stringify(at("jobs.js"))));
const mod = await import(dataUrl(mdAt(code("docs.js"))
  .replace('"/static/slide.js"', JSON.stringify(slideUrl))
  .replace('"/static/inplace.js"', JSON.stringify(inplaceUrl))
  .replace('"/static/jobs.js"', JSON.stringify(at("jobs.js")))
  .replace('"/static/model.js"', JSON.stringify(at("model.js")))));
pending.splice(0);  // jobs.js가 불러올 때 낸 /api/jobs(이 시험과 무관)

const settle = () => new Promise((r) => setImmediate(r));
function reply(start, status, body, text, headers = {}) {  // 그 주소로 시작하는 가장 이른 요청에 답한다
  const i = pending.findIndex((p) => p.url.startsWith(start));
  assert.ok(i >= 0, `${start} 요청이 없음: ${pending.map((p) => p.url).join(" ")}`);
  const req = pending.splice(i, 1)[0];
  req.resolve({ status, ok: status < 300, json: async () => body, text: async () => text, headers: { get: (k) => headers[k] ?? null } });
  return req;
}
const listing = (grades, projects = []) => ({ projects, grades, exts: { source: ["pdf", "docx", "txt"], template: ["docx", "pptx"] },
  upload_max_mib: 50, keys: { limit: 10, spent: { key1: 1.5, key2: 0 } }, key_labels: { key1: "team_alpha" } });
const text = (n) => typeof n.text === "string" ? n.text : (n.textContent ?? "") + n.kids.map(text).join("");
function pick(id, v) {  // 칩 누르기(칩 줄의 click 하나가 받음)
  const btn = els[id].kids.find((b) => b.dataset.v === v);
  els[id].on.click({ target: { closest: () => btn } });
}
function arrow(key, target = {}, more = {}) {  // 화면 어디서나 누른 ←/→(조각 106). 받았으면 참
  let took = false;
  docOn.keydown({ key, target, preventDefault: () => { took = true; }, ...more });
  return took;
}
const pressed = (id) => els[id].kids.filter((b) => b.ariaPressed === "true").map((b) => b.dataset.v);
function typeName(v) {
  els["doc-name"].value = v;
  els["doc-name"].on.input();
}
const upload = () => els["doc-file"].on.change();  // 파일을 고르면 바로 올린다(조각 22)
const start = () => els["docs-form"].on.submit({ preventDefault() {} });
const TAKEN = "같은 이름의 프로젝트가 있습니다. 다른 이름을 적으세요";  // 새로 만들기는 늘 새 프로젝트
const P1 = { name: "과제1", run: "r1", status: "waiting", views: ["toc.md", "check/1-1.json"], session: true,
  files: [{ name: "계획 1.docx", kind: "source", grade: "public", size: 2048, marks: [{ word: "대외비" }] }] };

const NAME_MSG = String.raw`제목은 80자까지, / \ : * ? " < > | 는 못 쓰고 점으로 시작하거나 빈칸 · 점으로 끝나지 않게 적으세요`;
test("화면을 열면 목록을 받아 형태 칩. 등급 칩 없음(늘 공개, 조각 68). 이름 자동완성 없음, 있는 이름은 막음, 제목 규칙은 적는 동안 작성창 알림 줄에", async () => {
  els["scr-docs"].on.show();
  reply("/api/docs", 200, listing(["public"], [P1, { name: "빈것", run: null, status: null, views: [], files: [] }]));
  await settle();
  assert.equal(els["doc-names"], undefined);  // 이름 자동완성 없음
  const off = () => ["doc-file", "doc-up"].map((k) => Boolean(els[k].disabled));
  const tryUp = (b) => { els["doc-file"].clicked = undefined; els[b].on.click(); return [els["docs-err"].textContent, els["doc-file"].clicked]; };
  assert.deepEqual(off(), [false, false]);  // 등급을 고르지 않아도 올림
  // 이미 있는 이름: 그 파일이 붙지 않고 올리지도 않는다
  typeName("과제1");
  assert.deepEqual([els["doc-files"].kids, els["doc-files"].hidden], [[], true]);
  assert.deepEqual(tryUp("doc-up"), [TAKEN, undefined]);
  typeName("새과제");
  assert.deepEqual(tryUp("doc-up"), ["", 1]);  // 지난 알림은 지우고 파일 칸을 연다
  assert.equal(els["doc-tpl"], undefined);  // [서식] 단추 없음: 보관함으로
  // 제목 규칙(조각 68): 빈칸 · 괄호 · 점 · 80자까지. 어긋나면 적는 동안 작성창 알림 줄에(왼쪽 목록이 아님)
  for (const ok of ["과제 1 (초안) [v2]", "가".repeat(80), "a.b-c_d"]) {
    typeName(ok);
    assert.equal(els["docs-err"].textContent, "", ok);
  }
  for (const bad of ["a/b", "가".repeat(81), "과제.", "과제?", "a:b", ".a"]) {
    typeName(bad);
    assert.equal(els["docs-err"].textContent, NAME_MSG, bad);
  }
  typeName("과제");
  assert.equal(els["docs-err"].textContent, "");
  typeName("");
  assert.deepEqual(pressed("dc-format"), ["doc"]);  // 기본 DOCX
  assert.equal(els["doc-unit"].textContent, "쪽 수");  // 장 · 쪽 수 칸은 늘 보이고 이름은 형태를 따른다(조각 22-1)
  pick("dc-format", "ppt");
  assert.equal(els["doc-unit"].textContent, "장 수");
  pick("dc-format", "doc");
  assert.equal(els["docs-any"], undefined);  // [무관]은 없다: 비우면 무관
  assert.deepEqual([els["doc-fresh"], els["docs-newsess"]], [undefined, undefined]);  // 앞 대화 잇지 않기 칸 없음
  typeName("");
  pick("dc-format", "ppt");
  assert.deepEqual(pressed("dc-format"), ["ppt"]);
  mod.setCond({ format: "ppt", purpose: "국책과제" });  // 구조 화면의 Docs 고리(arch.js): 목적도(조각 91)
  assert.deepEqual([pressed("dc-format"), pressed("dc-purpose")], [["ppt"], ["국책과제"]]);
  pick("dc-purpose", "브리핑");
  assert.deepEqual([pressed("dc-format"), pressed("dc-purpose")], [["ppt"], ["브리핑"]]);
  mod.setCond({ format: "doc" });
  assert.deepEqual([pressed("dc-purpose")], [["일반"]]);
  assert.deepEqual(pressed("dc-format"), ["doc"]);
});

test("올리기: [자료]는 이름부터 보고 자료 확장자로 파일 칸을 열고, 고르면 바로 올림. 등급이 주소에, 표지 낱말 409는 걸린 자리를 보이고 확인 창 뒤 confirm=1로 다시 보낸다", async () => {
  els["doc-file"].clicked = undefined;  // 앞 시험이 누른 횟수를 지움
  typeName("");
  els["doc-up"].on.click();
  assert.deepEqual([els["docs-err"].textContent, els["doc-file"].clicked], ["이름을 적으세요", undefined]);
  typeName(" 과제 1 ");
  els["doc-file"].value = "앞에 고른 것.docx";
  els["doc-up"].on.click();
  assert.deepEqual([els["doc-file"].clicked, els["doc-file"].value, els["doc-file"].accept], [1, "", ".pdf,.docx,.txt"]);  // 같은 파일을 다시 골라도 change가 오게 비움
  let stopped = 0;
  els["doc-name"].on.keydown({ key: "Enter", preventDefault: () => stopped++ });  // 이름 칸 Enter는 실행(form 제출)이 아님
  els["doc-name"].on.keydown({ key: "a", preventDefault: () => stopped++ });
  els["doc-name"].on.keydown({ key: "Enter", isComposing: true, preventDefault: () => stopped++ });  // 조합 중(입력기 몫)
  assert.equal(stopped, 1);
  els["doc-file"].files = [];
  upload();  // 고르기를 취소함
  assert.deepEqual(pending.map((p) => p.url), []);
  const file = { name: "계획 1.docx", size: 10 };
  els["doc-file"].files = [file];
  upload();
  const first = reply("/api/docs/", 409, { detail: { msg: "표지 낱말이 있습니다. 대외비 문서면 올리지 마세요",
    marks: [{ word: "대외비", part: "word/header1.xml", around: "<i>본 문서는 대외비</i>" }] } });
  assert.equal(first.url, "/api/docs/%EA%B3%BC%EC%A0%9C%201/inputs?name=%EA%B3%84%ED%9A%8D+1.docx&kind=source&grade=public");
  assert.equal(first.opt.method, "POST");
  assert.equal(first.opt.body, file);
  await settle();
  assert.equal(els["doc-marks"].hidden, false);
  assert.equal(els["doc-mark-file"].textContent, "계획 1.docx");
  assert.deepEqual(els["doc-mark-list"].kids.map((k) => k.textContent), ["대외비 · word/header1.xml · …<i>본 문서는 대외비</i>…"]);
  assert.equal(els["docs-err"].textContent, "표지 낱말이 있습니다. 대외비 문서면 올리지 마세요");
  asked.length = 0;
  els["doc-confirm"].on.click();
  assert.equal(asked.length, 1);
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  const second = reply("/api/docs/", 201, { name: file.name });
  assert.ok(second.url.endsWith("&grade=public&confirm=1"), second.url);
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  assert.deepEqual([els["doc-name"].value, els["doc-file"].value, els["doc-marks"].hidden], ["과제 1", "", true]);  // 이름은 뗀 글로 남음
  els["doc-up"].on.click();  // 다시 자료로
  els["doc-file"].files = [{ name: "x.docx", size: 10 }];  // 표지 칸 [x]: 빼기(다시 보내지 않음)
  upload();
  assert.ok(pending.at(-1).url.endsWith("&kind=source&grade=public"));
  reply("/api/docs/", 409, { detail: { msg: "표지", marks: [{ word: "대외비", part: "", around: "x" }] } });
  await settle();
  assert.equal(els["docs-err"].textContent, "표지");
  els["doc-mark-x"].on.click();
  assert.deepEqual([els["doc-marks"].hidden, els["docs-err"].textContent], [true, ""]);
});

test("이 작성창이 올려 만든 프로젝트의 파일 칩(이름 · 자료/서식 · 크기 · 표지 확인 · 지우기, 조각 68: 등급 없음) · 지우기 확인 창. 같은 이름의 앞 프로젝트 파일은 붙지 않음", async () => {
  typeName("과제1");  // 앞서 있던 프로젝트
  assert.deepEqual([els["doc-files"].kids, els["doc-files"].hidden], [[], true]);
  els["scr-docs"].on.show();
  reply("/api/docs", 200, listing(["public"], [P1, { ...P1, name: "과제 1" }]));  // 앞 시험의 작성창이 올려 만든 것
  await settle();
  typeName("과제 1");
  const row = els["doc-files"].kids[0];
  assert.equal(row.className, "fchip");
  assert.equal(text(row), "계획 1.docx자료 · 2.0KB · 표지 확인함");
  assert.equal(row.kids[2].ariaLabel, "계획 1.docx 지우기");
  asked.length = 0;
  row.kids[2].on.click();
  assert.ok(asked[0].includes("회수되지 않습니다"));
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  const del = reply("/api/docs/", 200, { ok: true });
  assert.equal(del.url, "/api/docs/%EA%B3%BC%EC%A0%9C%201/inputs/%EA%B3%84%ED%9A%8D%201.docx/delete");
  await settle();
  reply("/api/docs", 200, listing(["public"], [{ ...P1, name: "과제 1", run: null, status: null, files: [
    { name: "내부.txt", kind: "source", grade: "internal", size: 10, marks: [] },
    { name: "양식.docx", kind: "template", grade: "public", size: 10, marks: [] }] }]));
  await settle();
  assert.deepEqual(els["doc-files"].kids.map(text), ["내부.txt자료 · 10B", "양식.docx서식 · 10B"]);
  assert.equal(els["doc-files"].kids[1].className, "fchip tpl");
  typeName("없는이름");
  assert.deepEqual([els["doc-files"].kids, els["doc-files"].hidden], [[], true]);
});

test("실행: 화면 검사 문구, 입력 = 이름 · 요청 · 세부 + 형태 · 서식 유무 · 가장 높은 등급, 시작하면 docsstarted, 거절은 그 문구. 이미 있는 이름은 막음", async () => {
  function run(name, req) {
    typeName(name);
    document.getElementById("docs-req").value = req;
    start();
  }
  async function made(name, files) {  // 이 작성창에서 올려 만든 프로젝트(새로 만들기는 늘 새 프로젝트)
    typeName(name);
    els["doc-file"].files = [{ name: "a.txt", size: 1 }];
    upload();
    reply("/api/docs/", 201, {});
    await settle();
    reply("/api/docs", 200, listing(["public", "internal"], [P1, { name, run: null, status: null, views: [], files }]));
    await settle();
  }
  els["scr-docs"].on.show();
  reply("/api/docs", 200, listing(["public", "internal"], [P1]));
  await settle();
  run("", "요청");
  assert.equal(els["docs-start-err"].textContent, "이름을 적으세요");
  run("새것", "요청");
  assert.equal(els["docs-start-err"].textContent, "자료를 먼저 올리세요");
  run("과제1", "요청");  // 앞서 있던 프로젝트: 그 파일 · 대화로 이어 시작하지 않는다
  assert.equal(els["docs-start-err"].textContent, TAKEN);
  await made("빈것", []);
  run("빈것", "  ");
  assert.equal(els["docs-start-err"].textContent, "자료를 올리거나 요청을 적으세요");
  for (const v of ["0", "201", "2.5", "x"]) {  // 장 · 쪽 수는 1 ~ 200, 비우면 무관
    document.getElementById("docs-pages").value = v;
    run("빈것", "요청");
    assert.equal(els["docs-start-err"].textContent, "쪽 수는 1 ~ 200으로 적으세요", v);
  }
  assert.deepEqual(pending.map((p) => p.url), []);
  pick("dc-format", "ppt");
  document.getElementById("docs-pages").value = "5";
  run("빈것", "요청만");  // 파일 없는 프로젝트도 요청이 있으면 보낸다(등급 칸 없음)
  const req2 = reply("/api/runs", 409, { detail: "이 프로젝트에 끝나지 않은 실행이 있습니다" });
  assert.deepEqual(JSON.parse(req2.opt.body).input, { project: "빈것", request: "요청만", purpose: "일반", max_pages: 5, logo: false, team: "", author: "", slides: true, mode: "새로 작성" });
  await settle();
  assert.equal(els["docs-start-err"].textContent, "이 프로젝트에 끝나지 않은 실행이 있습니다");
  document.getElementById("docs-pages").value = " ";
  run("빈것", "요청만");  // 비운 칸(공백만) = 무관 = max_pages 0
  const req3 = reply("/api/runs", 202, { id: "r10" });
  assert.equal(JSON.parse(req3.opt.body).input.max_pages, 0);
  assert.equal(JSON.parse(req3.opt.body).billing, undefined);  // 구독이면 과금 칸 없음
  await settle();
  run("빈것", "요청");  // 시작한 뒤의 새 작성창: 이제 있는 이름
  assert.equal(els["docs-start-err"].textContent, TAKEN);
  await made("과제2", [{ name: "양식.pptx", kind: "template", grade: "public", size: 10, marks: [] },
    { name: "내부.txt", kind: "source", grade: "internal", size: 10, marks: [] }]);
  pick("dc-format", "ppt");
  pick("dc-purpose", "제안서");
  document.getElementById("docs-pages").value = "5";
  fired.length = 0;
  els["docs-bill"].value = "key1";  // 과금(조각 69): 키면 확인 창에 오늘 쓴 돈 · 상한, 취소하면 시작하지 않음
  const yes = globalThis.confirm;
  let ask = "";
  globalThis.confirm = (t) => { ask = t; return false; };
  run("과제2", " 계획서 5쪽 ");
  assert.deepEqual(pending.map((p) => p.url), []);
  assert.ok(ask.startsWith("team_alpha 과금") && ask.includes("$1.50") && ask.includes("상한 $10"), ask);
  globalThis.confirm = yes;
  els["docs-bill"].value = "key1";
  run("과제2", " 계획서 5쪽 ");
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  const req = reply("/api/runs", 202, { id: "r9" });
  assert.equal(req.opt.method, "POST");
  assert.deepEqual(JSON.parse(req.opt.body), { flow: "public_docs", billing: "key1", confirm_billing: true, input: { project: "과제2", request: "계획서 5쪽",
    purpose: "제안서", max_pages: 5, logo: false, team: "", author: "", slides: true, mode: "기존 서식 편집", grade: "internal" } });
  await settle();
  assert.deepEqual(fired.filter((e) => e.type === "docsstarted").map((e) => e.detail), ["r9"]);
  assert.equal(els["docs-bill"].value, "sub");  // 다음 작성창은 다시 구독
  assert.deepEqual([els["doc-name"].value, document.getElementById("docs-req").value, document.getElementById("docs-pages").value,
    pressed("dc-format"), pressed("dc-purpose"), els["docs-start-err"].hidden], ["", "", "", ["doc"], ["일반"], true]);  // 시작하면 초기값
  document.getElementById("docs-pages").value = "";
});

const PV = "/api/docs/%EA%B3%BC%EC%A0%9C1/view/";
function stage(on = "111") {  // runs.js가 그린 세 단계 탭(묶은 칸은 노드를 빈칸으로 이음, 지나왔거나 지금인 탭만 data-on)
  const nodes = ["analyze toc_gate", "draft draft_gate", "design check qa final_gate"];
  const tabs = nodes.map((node, i) => Object.assign(new El(), { dataset: { node, on: on[i] === "1" ? "1" : "" } }));
  els["run-steps"] = Object.assign(new El(), { kids: tabs });
  return tabs;
}
const drawn = (r) => docOn.rundrawn({ detail: r });
const panels = () => ["doc-sum", "doc-draft", "doc-design"].filter((k) => els[k].hidden === false);
const walk = (n) => [n, ...(n.kids || []).flatMap(walk)];
const tagged = (id, tag) => walk(els[id]).filter((n) => n.tagName === tag);

test("단계 칸(조각 49): 지금 단계가 저절로 보임(요약 = 절마다 카드 · 자료, 초안 = 장 틀, 디자인 = 큰 장 + 장 줄 + 받기), 지난 단계 탭은 눌러 보기, 앞 단계는 안 눌림, 승인 줄은 기다리는 단계에서만, 같은 조회면 다시 받지 않음", async () => {
  pending.splice(0);
  let tabs = stage("100");
  const r = { id: "r1", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제1", slides: true } };
  const P = { ...P1, views: ["summary.md", "toc.md"] };
  document.getElementById("run-ask").hidden = false;  // runs.js: 승인 대기면 승인 줄을 보인 뒤 rundrawn
  drawn(r);
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  assert.equal(reply(PV, 200, null, "## 요청\n- 발표 자료 <script>alert(1)</script>\n\n## 만들 것\n- 형태: 발표 자료\n- 분량: 5장\n", { "x-sha": "s1" }).url, `${PV}summary.md`);
  await settle();
  assert.deepEqual([panels(), els["run-ask"].hidden, els["doc-dl"].hidden, els["doc-wait"].hidden], [["doc-sum"], false, true, true]);
  const [sheet] = els["doc-sum"].kids;  // 문서 한 장(조각 65): 절마다 한 줄
  assert.deepEqual(sheet.kids.map((b) => b.kids[0].textContent), ["요청", "만들 것", "자료 1개"]);
  assert.ok(text(sheet).includes("<script>alert(1)</script>"));  // 글자로만
  assert.deepEqual(tagged("doc-sum", "DT").map(text), ["형태", "분량"]);
  assert.deepEqual(tabs.map((li) => [li.tabIndex, li.role, li.ariaPressed]), [[0, "button", "true"], [-1, null, null], [-1, null, null]]);
  assert.equal(tabs[1].onclick, null);
  drawn({ ...r });  // 같은 실행 · 상태 · 단계(조회마다 옴)
  assert.deepEqual(pending.map((p) => p.url), []);

  tabs = stage("110");  // 초안을 쓰는 중: 만드는 중 줄만
  els["run-ask"].hidden = true;
  drawn({ ...r, status: "running", node: "draft" });
  assert.deepEqual([els["doc-wait"].textContent, els["run-ask"].hidden], ["초안을 쓰는 중", true]);
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  assert.deepEqual([panels(), pending.length], [[], 0]);

  tabs = stage("110");
  els["run-ask"].hidden = false;
  const drafts = ["draft/01_구조.md", "draft/02_규칙.md"];
  drawn({ ...r, node: "draft_gate" });
  reply("/api/docs", 200, listing(["public"], [{ ...P, views: [...P.views, ...drafts, "check/1-1.json"] }]));
  await settle();
  reply(`${PV}toc.md`, 200, null, "# 표지 제목\n분위기: 교육\n부제: 안내\n\n## 01 구조\n", { "x-sha": "t1" });
  reply(`${PV}draft/01`, 200, null, "# 구조\n\n## 한 장\n\n- 가\n- 나\n- 다\n\n> 발표 메모\n\n## 두 장\n\n| a | b |\n|---|---|\n| 1 | 2 |\n", { "x-sha": "d1" });
  reply(`${PV}draft/02`, 200, null, "## 세 장\n\n글\n", { "x-sha": "d2" });
  await settle();
  const big = () => els["draft-wire"].kids[0];
  assert.deepEqual([panels(), els["draft-no"].textContent, els["draft-strip"].kids.length, big().className, text(big())],
    [["doc-draft"], "1 / 4", 4, "wire cover", "표지 제목안내"]);
  els["draft-strip"].kids[1].kids[0].on.click();
  assert.deepEqual([big().kids[2].className, big().kids[2].kids[0].kids.map(text)], ["bl c3", ["가", "나", "다"]]);
  assert.deepEqual([big().kids.length, text(big()).includes("메모")], [3, false]);  // 발표 메모(`> `)는 보이지 않음(조각 77)
  els["draft-strip"].kids[2].kids[0].on.click();  // 장 줄에서 고르기
  assert.deepEqual([els["draft-no"].textContent, big().kids[2].className, big().kids[2].kids[0].className], ["3 / 4", "bl c1", "scroll"]);
  // ←/→로 앞 · 다음 장: 끝에서는 멈추고, 글 치는 칸 · 조합 키 · 열린 창에서는 원래대로
  const no = () => els["draft-no"].textContent;
  els["file-view"].open = false;
  assert.deepEqual([arrow("ArrowRight"), no(), arrow("ArrowRight"), no(), arrow("ArrowLeft"), no()], [true, "4 / 4", false, "4 / 4", true, "3 / 4"]);
  for (const [t, more] of [[{ isContentEditable: true }], [{ closest: (q) => q.includes("input") }], [{}, { altKey: true }], [{}, { defaultPrevented: true }]]) assert.equal(arrow("ArrowLeft", t, more), false);
  els["file-view"].open = true;
  assert.equal(arrow("ArrowLeft"), false);
  els["file-view"].open = false;
  els["scr-docs"].hidden = true;
  assert.equal(arrow("ArrowLeft"), false);
  els["scr-docs"].hidden = false;
  assert.deepEqual([arrow("a"), no()], [false, "3 / 4"]);
  tabs[0].onclick();  // 지난 요약 보기: 승인 줄은 숨김, 읽기만
  reply(`${PV}summary.md`, 200, null, "## 요청\n- 글\n", { "x-sha": "s1" });
  await settle();
  assert.deepEqual([panels(), els["run-ask"].hidden, tabs[0].cls.has("sel"), walk(els["doc-sum"]).some((n) => n.cls?.has("can"))],
    [["doc-sum"], true, true, false]);
  assert.equal(arrow("ArrowLeft"), false);  // 요약에는 장이 없음
  els["run-ask"].hidden = false;  // 조회가 와도 고른 탭 그대로
  drawn({ ...r, node: "draft_gate" });
  assert.equal(els["run-ask"].hidden, true);
  pending.splice(0);
});

test("초안 장 틀(조각 57): 틀보다 긴 글은 글씨를 줄이고 절반에서도 넘치면 스크롤, 문서는 첫 장이 제목 · 부제인 세로 종이", async () => {
  pending.splice(0);
  const P9 = { name: "과제9", run: "w1", status: "waiting", views: ["summary.md", "toc.md", "draft/01_구조.md"], session: false, files: [] };
  const V = "/api/docs/%EA%B3%BC%EC%A0%9C9/view/";
  const open = async (id, slides) => {
    stage("110");
    drawn({ id, flow: "public_docs", status: "waiting", node: "draft_gate", input: { project: "과제9", slides } });
    reply("/api/docs", 200, listing(["public"], [{ ...P9, run: id }]));
    await settle();
    reply(`${V}toc.md`, 200, null, "# 점검 안내\n부제: 할 일만\n\n## 01 구조\n", { "x-sha": "t1" });
    reply(`${V}draft/01`, 200, null, "## 한 장\n\n1. 가\n2. 나\n", { "x-sha": "d1" });
    await settle();
  };
  const big = () => els["draft-wire"].kids[0];
  await open("w1", true);
  els["draft-strip"].kids[1].kids[0].on.click();
  const bl = big().kids[2];
  assert.deepEqual([bl.kids[0].kids.map(text), big().style["--fit"], bl.cls.has("more")], [["1. 가", "2. 나"], 1, false]);  // 번호는 적힌 그대로
  let tall = 370;  // 글씨 1배일 때 글 높이(틀 280)
  Object.defineProperties(bl, { clientHeight: { get: () => 280 }, scrollHeight: { get: () => tall * big().style["--fit"] } });
  onSize();
  assert.deepEqual([big().style["--fit"], bl.cls.has("more")], [0.75, false]);
  tall = 900;
  onSize();
  assert.deepEqual([big().style["--fit"], bl.cls.has("more")], [0.5, true]);
  tall = 100;  // 글을 줄이면 도로 커진다
  onSize();
  assert.deepEqual([big().style["--fit"], bl.cls.has("more")], [1, false]);
  await open("w2", false);
  assert.deepEqual([els["draft-no"].textContent, big().className, text(big())], ["1 / 2", "wire cover doc", "점검 안내할 일만"]);
  els["draft-strip"].kids[1].kids[0].on.click();
  assert.equal(big().className, "wire doc");
  pending.splice(0);
});

test("디자인 칸(조각 49): 누르지 않아도 첫 장이 크게, 장 줄에서 고름(양옆 화살표 · 크게 보기 창 없음), 받기는 PPTX · PDF · HTML 차례로 디자인 탭과 끝난 실행에서", async () => {
  pending.splice(0);
  let tabs = stage();
  const files = [{ job: "j 1", path: "pages/p-2.png", size: 1 }, { job: "j 1", path: "p.html", size: 5 }, { job: "j 1", path: "p.pdf", size: 10 },
    { job: "j 1", path: "p.pptx", size: 2048 }, { job: "j 1", path: "pages/p-1.png", size: 1 }, { job: 3, path: "x" }, null];
  const r = { id: "r1", flow: "public_docs", status: "waiting", node: "final_gate", input: { project: "과제1", slides: true }, files };
  drawn(r);
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  const img = (n) => `/api/jobs/j%201/image/pages/p-${n}.png`;
  assert.deepEqual([panels(), els["doc-big-img"].src, els["doc-no"].textContent, els["doc-dl"].hidden], [["doc-design"], img(1), "1 / 2", false]);
  assert.deepEqual(els["doc-dl"].kids.map((a) => [a.className, text(a), a.title, a.href]),
    [["btn sm", "PPTX", "받기 PPTX · 2.0KB", "/api/jobs/j%201/files/p.pptx"], ["btn sm", "PDF", "받기 PDF · 10B", "/api/jobs/j%201/files/p.pdf"],
      ["btn sm", "HTML", "받기 HTML · 5B", "/api/jobs/j%201/files/p.html"]]);
  const now = (id) => els[id].kids.findIndex((li) => li.kids[0].ariaCurrent === "true") + 1;
  const at = () => [els["doc-big-img"].src, now("doc-pages")];
  assert.deepEqual(els["doc-pages"].kids.map((li) => [li.kids[0].ariaLabel, li.kids[0].kids[0].src, li.kids[1].textContent]),
    [["1장 보기", img(1), "1"], ["2장 보기", img(2), "2"]]);
  els["doc-pages"].kids[1].kids[0].on.click();
  assert.deepEqual(at(), [img(2), 2]);
  const strip = els["doc-pages"], first = strip.kids[0].kids[0];
  strip.contains = () => true;  // 장 줄에 초점이 있으면 초점도 따라감
  assert.deepEqual([arrow("ArrowLeft"), ...at(), first.focused, arrow("ArrowLeft"), arrow("ArrowRight"), ...at()], [true, img(1), 1, true, false, true, img(2), 2]);
  delete strip.contains;
  tabs[0].onclick();  // 끝나기 전에는 받기도 디자인 탭에서만
  assert.deepEqual([panels(), els["doc-dl"].hidden], [[], true]);
  tabs[2].onclick();
  pending.splice(0);
  tabs = stage();
  drawn({ ...r, status: "done" });
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  assert.deepEqual([panels(), els["doc-dl"].hidden], [["doc-design"], false]);
  tabs[0].onclick();
  assert.equal(els["doc-dl"].hidden, false);  // 끝난 실행: 늘 보임
  pending.splice(0);
  drawn({ id: "s1", flow: "yolo_synth", status: "waiting", node: "approve", input: {} });  // 다른 흐름
  assert.deepEqual([panels(), els["doc-dl"].hidden, pending.length], [[], true, 0]);
});

test("끌어 놓기: Docs 화면 어디든 놓으면 자료로 바로 올림. 놓는 동안 작성창 표시, 파일 아닌 것은 받지 않음. 여러 파일은 차례로(조각 68)", async () => {
  const scr = els["scr-docs"], form = els["docs-form"];
  const ev = (files, types = ["Files"]) => ({ dataTransfer: { types, files }, relatedTarget: null, stopped: 0,
    preventDefault() { this.stopped++; } });
  typeName("과제3");
  const text1 = ev([], ["text/plain"]);
  scr.on.dragover(text1);  // 글 끌기: 받지 않음(브라우저 기본)
  assert.deepEqual([text1.stopped, form.cls.has("drop")], [0, false]);
  scr.on.dragover(ev([]));
  assert.equal(form.cls.has("drop"), true);
  scr.on.dragleave(ev([]));  // 화면 밖으로
  assert.equal(form.cls.has("drop"), false);
  const a = { name: "메모.txt", size: 5 };
  const d1 = ev([a]);
  scr.on.drop(d1);
  assert.equal(d1.stopped, 1);  // 브라우저가 파일을 열지 않게
  const r1 = reply("/api/docs/", 201, {});
  assert.ok(r1.url.endsWith("inputs?name=%EB%A9%94%EB%AA%A8.txt&kind=source&grade=public"), r1.url);
  assert.equal(r1.opt.body, a);
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  const b = { name: "틀.pptx", size: 5 };
  // 여러 파일(조각 68): 차례로 올림, 표지 낱말이 걸린 파일만 멈춰 확인받고 다음으로. 거절된 파일은 건너뛰고 까닭을 끝에
  const c = { name: "셋.txt", size: 5 }, d = { name: "넷.txt", size: 5 };
  scr.on.drop(ev([a, b, c, d]));
  const names = () => pending.filter((p) => p.url.includes("/inputs?")).map((p) => new URLSearchParams(p.url.split("?")[1]).get("name"));
  assert.deepEqual(names(), ["메모.txt"]);  // 한 번에 하나
  reply("/api/docs/", 201, {});
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  assert.deepEqual(names(), ["틀.pptx"]);
  reply("/api/docs/", 409, { detail: { msg: "표지", marks: [{ word: "대외비", part: "", around: "x" }] } });
  await settle();
  assert.deepEqual([names(), els["doc-marks"].hidden, els["doc-mark-file"].textContent], [[], false, "틀.pptx"]);  // 확인을 기다림
  els["doc-mark-x"].on.click();  // 이 파일은 빼고 다음
  assert.deepEqual(names(), ["셋.txt"]);
  reply("/api/docs/", 400, { detail: "글을 뽑지 못했습니다" });
  await settle();
  assert.deepEqual(names(), ["넷.txt"]);  // 거절된 파일만 건너뜀
  reply("/api/docs/", 201, {});
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  assert.deepEqual([names(), els["docs-err"].textContent], [[], "셋.txt: 글을 뽑지 못했습니다"]);
});

test("잘린 표지 자리는 '외 N곳(낱말별 개수)'와 확인 창 문구로, 확인 창을 취소하면 다시 보내지 않는다", async () => {
  typeName("과제2");
  els["doc-file"].files = [{ name: "deck.pptx", size: 10 }];
  upload();
  const shown = Array.from({ length: 20 }, (_, i) => ({ word: "보안과제", part: `ppt/slides/slide${i + 1}.xml`, around: "x" }));
  reply("/api/docs/", 409, { detail: { msg: "표지 낱말이 있습니다", marks: shown, mark_counts: { "보안과제": 20, "대외비": 1 } } });
  await settle();
  const items = els["doc-mark-list"].kids.map((k) => k.textContent);
  assert.equal(items.length, 21);
  assert.equal(items[20], "외 1곳(낱말: 보안과제 20곳 · 대외비 1곳)");
  asked.length = 0;
  globalThis.confirm = (t) => asked.push(t) < 0;  // 취소: 다시 보내지 않는다
  els["doc-confirm"].on.click();
  globalThis.confirm = (t) => asked.push(t) > 0;
  assert.ok(asked[0].includes("보이지 않은 자리 1곳"), asked[0]);
  assert.deepEqual(pending.map((p) => p.url), []);
});

test("탭이 다시 보이면 Docs 화면일 때만 목록을 다시 받는다", async () => {
  els["scr-docs"].hidden = true;
  docOn.visibilitychange();
  assert.deepEqual(pending.map((p) => p.url), []);
  els["scr-docs"].hidden = false;
  docOn.visibilitychange();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
});

test("장 그림 줄: 세로 휠도 옆으로 넘기고, 끝에 닿으면 화면 스크롤에 넘김", () => {
  for (const id of ["doc-pages", "draft-strip"]) {
    const strip = Object.assign(els[id], { scrollLeft: 0, clientWidth: 300, scrollWidth: 1000 });
    let stopped = 0;
    const wheel = (deltaY, deltaX = 0, deltaMode = 0) => strip.on.wheel({ deltaX, deltaY, deltaMode, preventDefault: () => stopped++ });
    wheel(120);
    assert.deepEqual([strip.scrollLeft, stopped], [120, 1]);
    wheel(-200);  // 왼쪽 끝 넘어서는 0에서 멈추는 것은 브라우저가
    assert.deepEqual([strip.scrollLeft, stopped], [-80, 2]);
    strip.scrollLeft = 0;
    wheel(-50);  // 왼쪽 끝: 화면 스크롤
    strip.scrollLeft = 700;
    wheel(50);  // 오른쪽 끝: 화면 스크롤
    wheel(10, 40);  // 가로 휠 · 손가락 쓸기는 브라우저 그대로
    assert.deepEqual([strip.scrollLeft, stopped], [700, 2]);
    strip.scrollLeft = 0;
    wheel(3, 0, 1);  // 줄 단위 휠(파이어폭스)
    assert.deepEqual([strip.scrollLeft, stopped], [120, 3]);
  }
});

test("작성 중: 작성창을 떠나면 남기고 비움, 목록 카드로 다시 채움 · 지우기, 시작하면 지움", async () => {
  els["scr-docs"].on.show();
  reply("/api/docs", 200, listing(["public"], [P1]));
  await settle();
  typeName("");  // 앞 시험이 남긴 칸
  document.getElementById("docs-req").value = "";
  go("#docs/new");
  go("");  // 빈 작성창은 남기지 않는다
  assert.deepEqual(pending.map((p) => p.url), []);
  go("#docs/new");
  typeName("새 과제");
  pick("dc-format", "ppt");
  pick("dc-purpose", "국책과제");
  document.getElementById("docs-req").value = " 7장 발표 ";
  document.getElementById("docs-pages").value = "7";
  go("#docs");
  const bad = reply("/api/docs/%EC%83%88%20%EA%B3%BC%EC%A0%9C/draft", 400, { detail: "프로젝트 이름이 맞지 않습니다" });
  assert.deepEqual(JSON.parse(bad.opt.body), { draft: { request: "7장 발표", format: "ppt", purpose: "국책과제", template: "", grade: "public", pages: "7", logo: true, team: "", author: "" } });
  await settle();
  assert.equal(els["docs-err"].textContent, "프로젝트 이름이 맞지 않습니다");  // 작성창 알림 줄에
  assert.notEqual(els["drafts-err"]?.hidden, false);  // 왼쪽 목록 알림 줄은 쓰지 않음
  assert.equal(els["doc-name"].value, "새 과제", "남기지 못하면 비우지 않는다");
  go("#docs/new");
  typeName("");
  go("#docs");  // 이름 없이 요청만: 제목없음_월일_시분초
  const anon = reply("/api/docs/", 200, { ok: true });
  assert.match(decodeURIComponent(anon.url), /^\/api\/docs\/제목없음_\d{4}_\d{6}\/draft$/);
  await settle();
  assert.deepEqual([els["doc-name"].value, document.getElementById("docs-req").value, document.getElementById("docs-pages").value,
    pressed("dc-format"), els["docs-err"].hidden], ["", "", "", ["doc"], true]);  // 새로 만들기는 초기값
  const D = { name: "새과제", run: null, status: null, views: [], files: [], ran: false,
    draft: { request: "7장 발표", format: "ppt", purpose: "국책과제", grade: "public", pages: "7", t: "2026-12-18T06:00:00+00:00" } };
  reply("/api/docs", 200, listing(["public"], [P1, D, { ...P1, name: "옛것", ran: true, draft: { request: "", format: "doc", grade: "", pages: "",
    t: "2026-12-17T06:00:00+00:00" } }]));
  await settle();
  go("#docs/new");
  typeName("과제1");  // 이미 있는 이름: 그 프로젝트에 남기지 않고, 고칠 수 있게 작성창도 비우지 않는다
  document.getElementById("docs-req").value = "남의 프로젝트에 남으면 안 됨";
  go("#docs");
  await settle();
  assert.deepEqual([pending.map((p) => p.url), els["docs-err"].textContent, els["doc-name"].value],
    [[], "같은 이름의 프로젝트가 있어 작성 중으로 남기지 않았습니다", "과제1"]);
  typeName("");
  document.getElementById("docs-req").value = "";
  const cards = els["doc-drafts"].kids.slice(1);  // 첫 줄은 묶음 이름
  assert.equal(text(els["doc-drafts"].kids[0]), "작성 중2");  // 접는 묶음 머리: 이름 · 개수(조각 68)
  assert.equal(els["doc-drafts"].hidden, false);
  assert.deepEqual(cards.map((c) => [c.dataset.draft, text(c.kids[0])]), [
    ["새과제", `새과제PPT${new Date(D.draft.t).toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })}`],
    ["옛것", `옛것DOCX자료 1개${new Date("2026-12-17T06:00:00+00:00").toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })}`]]);
  cards[0].kids[0].on.click();  // 다시 채우고 작성창으로
  assert.equal(globalThis.location.hash, "#docs/new");
  winOn.hashchange();
  assert.deepEqual([els["doc-name"].value, document.getElementById("docs-req").value, document.getElementById("docs-pages").value,
    pressed("dc-format"), pressed("dc-purpose")], ["새과제", "7장 발표", "7", ["ppt"], ["국책과제"]]);
  asked.length = 0;
  cards[1].kids[1].on.click();  // 실행한 적 있는 프로젝트: 남긴 값만 지움
  assert.match(asked[0], /앞서 만든 작업은 그대로/);
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual(JSON.parse(reply("/api/docs/%EC%98%9B%EA%B2%83/draft", 200, { ok: true }).opt.body), { draft: null });
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1, D]));
  await settle();
  els["doc-drafts"].kids[1].kids[1].on.click();  // 실행한 적 없는 프로젝트: 프로젝트째
  assert.match(asked[1], /올린 자료 · 서식도 지우며/);
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  reply("/api/docs/%EC%83%88%EA%B3%BC%EC%A0%9C/delete", 200, { ok: true });
  await settle();
  reply("/api/docs", 200, listing(["public"], [P1, { ...D, files: [{ name: "a.txt", kind: "source", grade: "public", size: 1, marks: [] }] }]));
  await settle();
  typeName("새과제");
  fired.length = 0;
  start();  // 시작하면 작성 중 지움 + 초기값
  reply("/api/runs", 202, { id: "r20" });
  await settle();
  assert.deepEqual(JSON.parse(reply("/api/docs/%EC%83%88%EA%B3%BC%EC%A0%9C/draft", 200, { ok: true }).opt.body), { draft: null });
  assert.deepEqual([fired.at(-1).detail, els["doc-name"].value], ["r20", ""]);
  go("#docs/run/r20");  // 시작 뒤 작업 페이지로: 빈 작성창이라 남기지 않음
  await settle();
  assert.deepEqual(pending.filter((p) => p.url.includes("/draft")).map((p) => p.url), []);
  pending.splice(0);
});

test("표지 줄(조각 70 · 105): 팀 · 작성자는 PPT · DOCX 모두, 로고 스위치는 서버에 로고가 있을 때만(처음 켬). 작성 중에 남고 다시 채움, 시작 입력에 실림, 새로 만들기는 초기값", async () => {
  const [team, author, logo] = ["doc-team", "doc-author", "doc-logo"].map((k) => els[k]);
  const now = () => [team.value, author.value, logo.checked];
  const D = { name: "표지", run: null, status: null, views: [], ran: false, files: [{ name: "a.txt", kind: "source", grade: "public", size: 1, marks: [] }] };
  const list = (on, draft) => ({ ...listing(["public"], [{ ...D, draft }]), logo: on });
  const old = { request: "", format: "ppt", grade: "public", pages: "", t: "2026-12-22T06:00:00+00:00" };  // 조각 70 전에 남긴 것
  async function show(on, draft) {
    els["scr-docs"].on.show();
    reply("/api/docs", 200, list(on, draft));
    await settle();
  }
  async function begin() {  // [실행] -> 보낸 입력. 작성 중을 지우는 요청까지 답한다
    start();
    const { input } = JSON.parse(reply("/api/runs", 202, { id: "r70" }).opt.body);
    await settle();
    pending.splice(0);
    return [input.slides, input.logo, input.team, input.author];
  }
  function openCard() {
    go("#docs");
    els["doc-drafts"].kids[1].kids[0].on.click();
    winOn.hashchange();
  }
  await show(false, old);
  assert.deepEqual([els["doc-logo-row"].hidden, ...now()], [true, "", "", true]);
  openCard();
  assert.deepEqual([pressed("dc-format"), ...now()], [["ppt"], "", "", true]);  // 옛 작성 중 = 초기값
  assert.deepEqual(await begin(), [true, false, "", ""]);  // 서버에 로고가 없으면 끔으로 보냄

  await show(true, old);
  assert.equal(els["doc-logo-row"].hidden, false);
  openCard();
  team.value = " 안전팀 ";
  author.value = "홍길동";
  logo.checked = false;
  let stopped = 0;
  for (const x of [team, author]) x.on.keydown({ key: "Enter", preventDefault: () => stopped++ });  // 실행이 시작되지 않게
  assert.equal(stopped, 2);
  go("#docs");  // 떠나면 남긴다
  const { draft } = JSON.parse(reply("/api/docs/%ED%91%9C%EC%A7%80/draft", 200, { ok: true }).opt.body);
  assert.deepEqual([draft.logo, draft.team, draft.author], [false, "안전팀", "홍길동"]);
  await settle();
  assert.deepEqual(now(), ["", "", true]);  // 새로 만들기는 초기값
  reply("/api/docs", 200, list(true, { ...draft, t: old.t }));
  await settle();
  openCard();
  assert.deepEqual(now(), ["안전팀", "홍길동", false]);
  logo.checked = true;
  assert.deepEqual(await begin(), [true, true, "안전팀", "홍길동"]);
  assert.deepEqual(now(), ["", "", true]);

  await show(true, { ...draft, logo: true, t: old.t });
  openCard();
  pick("dc-format", "doc");
  assert.deepEqual(await begin(), [false, true, "안전팀", "홍길동"]);
  go("");
  pending.splice(0);
});

test("parse · join(조각 49): 고치지 않은 글은 글자 그대로, 고친 절만 바뀜", () => {
  for (const t of ["", "글만\n", "# a\n", "# a\n\n## b\n\n- c\n\n\n## d\n", "앞\n\n## b\n글", "## b\n### 작은 제목\n글\n## c"]) assert.equal(mod.join(mod.parse(t)), t);
  const secs = mod.parse("## a\n\n- 하나\n\n## b\n\n글\n");
  secs[0].body = "- 둘";
  secs[1].title = "비";
  assert.equal(mod.join(secs), "## a\n\n- 둘\n\n## 비\n\n글\n");
  const bare = mod.parse("## a\n## b\n");
  bare[0].body = "- 새 줄";
  assert.equal(mod.join(bare), "## a\n- 새 줄\n## b\n");
});

test("요약 카드 칸 스크롤(조각 60): 다른 작업을 열면 맨 위부터, 같은 작업을 다시 받으면 보던 자리 그대로", async () => {
  stage("100");
  const P = (name, run) => ({ name, run, status: "waiting", views: ["summary.md"], session: false, files: [] });
  const list = listing(["public"], [P("과제A", "s1"), P("과제B", "s2")]);
  const open = async (id, project, node = "toc_gate") => {
    pending.splice(0);
    drawn({ id, flow: "public_docs", status: "waiting", node, input: { project, slides: true } });
    reply("/api/docs", 200, list);
    await settle();
    reply(`/api/docs/${encodeURIComponent(project)}/view/summary.md`, 200, null, "## 요청\n- 가\n", { "x-sha": "s1" });
    await settle();
  };
  await open("s1", "과제A");
  assert.equal(els["doc-sum"].scrollTop, 0);
  els["doc-sum"].scrollTop = 300;
  docOn.docsremoved();  // 같은 작업을 다시 받음
  reply("/api/docs", 200, list);
  await settle();
  assert.equal(els["doc-sum"].scrollTop, 300);
  await open("s2", "과제B");
  assert.equal(els["doc-sum"].scrollTop, 0);
});

test("요약 직접 고치기(조각 41 · 49): 카드 글이 보이는 모양 그대로 고치는 칸(조각 63, 글 칸으로 바뀌지 않음), 저절로 저장(멈춤 · 벗어남 · 답 직전) · 상태 글 · 오류 줄 · 412면 더 저장 안 함, 조회에도 치던 칸 그대로", async () => {
  const tabs = stage("100"), timers = [];
  globalThis.setTimeout = (fn) => timers.push(fn);
  const flush = () => {  // runs.js가 답을 보내기 전에 부르는 것
    const wait = [];
    docOn.docsflush({ detail: wait });
    return wait;
  };
  const VIEW = "/api/docs/%EA%B3%BC%EC%A0%9C9/view/summary.md", EDIT = "/api/docs/%EA%B3%BC%EC%A0%9C9/edit/summary.md";
  const P = { name: "과제9", run: "e1", status: "waiting", views: ["summary.md", "toc.md"], session: false, files: [] };
  const r = { id: "e1", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제9", slides: true } };
  const box = () => walk(els["doc-sum"]).filter((n) => n.className === "claude");
  const type = (...rows) => {  // 요점 카드의 항목을 이렇게 고쳐 침
    const ul = box()[1].kids[0];
    ul.kids = rows.map((x) => Object.assign(new El(), { tagName: "LI", kids: [document.createTextNode(x)] }));
    box()[1].on.input({});
  };
  const state = () => els["doc-state"].textContent;
  pending.splice(0);
  drawn(r);
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  reply(VIEW, 200, null, "## 요청\n- 가\n\n## 요점\n- 나\n", { "x-sha": "s1" });
  await settle();
  const a = box()[1];
  assert.deepEqual([state(), box().map((b) => [b.contentEditable, b.role, b.ariaLabel]), a.on.click],
    ["", [["true", "textbox", "요청 고치기"], ["true", "textbox", "요점 고치기"]], undefined]);
  type("나", "다");
  assert.deepEqual([state(), pending.filter((p) => p.url.includes("/edit/")).length], ["저장 전", 0]);
  fired.length = 0;
  timers.pop()();  // 치다가 멈추면 저장
  const req = reply(EDIT, 200, { ok: true, sha: "s2" });
  assert.deepEqual([req.opt.method, JSON.parse(req.opt.body)], ["POST", { text: "## 요청\n- 가\n\n## 요점\n- 나\n- 다\n", sha: "s1" }]);
  await settle();
  assert.deepEqual([state(), fired.map((e) => e.type)], ["저장됨", ["docsedited"]]);  // 승인 줄을 바로 다시 받게(runs.js)
  drawn({ ...r });  // 조회(5초)가 와도
  docOn.visibilitychange();  // 탭이 다시 보여 목록을 다시 받아도
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  assert.equal(box()[1], a);
  type("대외비");
  const li = a.kids[0].kids[0];
  a.on.blur();  // 벗어나면 바로 저장, 다시 그리지 않음
  assert.deepEqual([box()[1] === a, a.kids[0].kids[0] === li, tagged("doc-sum", "TEXTAREA").length], [true, true, 0]);
  const marked = reply(EDIT, 422, { detail: "표지 낱말(대외비)이 있어 저장하지 않았습니다" });
  assert.equal(JSON.parse(marked.opt.body).sha, "s2");
  await settle();
  assert.deepEqual([state(), els["doc-edit-err"].textContent], ["저장 못 함", "표지 낱말(대외비)이 있어 저장하지 않았습니다"]);
  let stopped = 0;
  winOn.beforeunload({ preventDefault: () => stopped++ });  // 저장 안 한 글이 있으면 탭을 닫을 때 브라우저가 묻는다
  assert.equal(stopped, 1);
  type("라");
  const wait = flush();  // 답 직전: 저장 뒤 보낸다
  reply(EDIT, 200, { ok: true, sha: "s3" });
  assert.deepEqual([wait.length, await wait[0], els["doc-edit-err"].hidden], [2, true, true]);  // 둘째는 장 글(조각 85)
  assert.equal(await flush()[0], true);  // 저장할 것이 없으면 바로
  winOn.beforeunload({ preventDefault: () => stopped++ });
  assert.equal(stopped, 1);
  type("마");
  a.on.blur();
  reply(EDIT, 412, { detail: "그사이 파일이 바뀌어 저장하지 않았습니다" });  // 다른 곳에서 고침: 더 저장하지 않음
  await settle();
  assert.equal(state(), "저장 못 함");
  assert.equal(await flush()[0], false);  // 답도 보내지 않게
  assert.ok(!pending.some((p) => p.url.includes("/edit/")));
  assert.ok(tabs[0].cls.has("sel"));
  pending.splice(0);
  globalThis.setTimeout = () => 0;
});

test("초안 장 틀에서 바로 고치기(조각 76): 큰 장이 곧 고치는 칸(오른쪽 칸 없음), 친 틀은 다시 그리지 않고 작은 장이 따라옴, 고치지 않은 줄은 글자 그대로, 소제목은 단 수에 안 셈, 읽기만이면 못 고침", async () => {
  const B = "/api/docs/%EA%B3%BC%EC%A0%9C7/", D = "draft/01_%EA%B5%AC%EC%A1%B0.md", body = "### 흐름\n- **카메라** 영상\n- 분석\n\n### 제외\n* 센서";
  const P = { name: "과제7", run: "h1", status: "waiting", views: ["toc.md", "draft/01_구조.md"], session: false, files: [] };
  const open = async (id, sha, text = body) => {
    pending.splice(0);
    stage("110");
    drawn({ id, flow: "public_docs", status: "waiting", node: "draft_gate", input: { project: "과제7", slides: true } });
    reply("/api/docs", 200, listing(["public"], [{ ...P, run: id }]));
    await settle();
    reply(`${B}view/toc.md`, 200, null, "# 제목\n분위기: 교육\n\n## 01 구조\n", { "x-sha": "t1" });
    reply(`${B}view/${D}`, 200, null, `## 한 장\n\n${text}\n`, sha);
    await settle();
  };
  const big = () => els["draft-wire"].kids[0], thumb = (i) => text(els["draft-strip"].kids[i].kids[0]), put = (n, t) => { n.kids = [document.createTextNode(t)]; };
  await open("h1", { "x-sha": "d1" });
  put(big().kids[1], "부제\n글");  // 표지 부제 · 제목은 한 줄
  big().kids[1].on.input({});
  put(big().kids[0], "새 제목");
  big().kids[0].on.input({});
  assert.equal(thumb(0), "새 제목부제 글");
  big().kids[0].on.blur();
  assert.equal(JSON.parse(reply(`${B}edit/toc.md`, 200, { ok: true, sha: "t2" }).opt.body).text, "# 새 제목\n분위기: 교육\n부제: 부제 글\n\n## 01 구조\n");
  await settle();
  els["draft-strip"].kids[1].kids[0].on.click();
  const w = big(), bl = w.kids[2], [, ul] = bl.kids;
  assert.deepEqual([bl.contentEditable, bl.className, text(w)], ["true", "bl c3", "01 구조한 장흐름카메라 영상분석제외센서"]);
  const li = Object.assign(new El(), { tagName: "LI" });
  put(li, "알림");
  ul.append(li);
  bl.on.input({ inputType: "insertText" });
  assert.deepEqual([big() === w, bl.className, thumb(1)], [true, "bl c2", "01 구조한 장흐름카메라 영상분석알림제외센서"]);
  bl.on.blur();
  assert.equal(JSON.parse(reply(`${B}edit/${D}`, 200, { ok: true, sha: "d2" }).opt.body).text, `## 한 장\n\n${body.replace("- 분석", "- 분석\n- 알림")}\n`);
  await settle();
  const typed = async (id, was, now) => {  // 옛 초안의 발표 메모(`> `)는 보이지 않고, 그 장을 고치면 빠진다(조각 77)
    await open(id, { "x-sha": id }, was);
    els["draft-strip"].kids[1].kids[0].on.click();
    const p = Object.assign(new El(), { tagName: "P" }), b = big().kids[2];
    assert.equal(text(big()).includes("메모") || thumb(1).includes("메모"), false);
    put(p, "새 글");
    b.kids = [p];
    b.on.input({ inputType: "insertText" });
    b.on.blur();
    assert.equal(JSON.parse(reply(`${B}edit/${D}`, 200, { ok: true, sha: `${id}2` }).opt.body).text, `## 한 장\n\n${now}\n`);
    await settle();
  };
  await typed("h3", "> 메모", "새 글");
  await typed("h4", "- 가\n\n> 메모 1\n\n> 메모 2", "새 글");
  await open("h5", { "x-sha": "h5" }, "- 가\n\n```\n> 셸\n```\n\n> 메모");  // 울타리 안은 글, 쳤다가 되돌리면 파일 글 그대로
  els["draft-strip"].kids[1].kids[0].on.click();
  assert.deepEqual([text(big()).includes("> 셸"), text(big()).includes("메모")], [true, false]);
  const g = big().kids[2], [ul5, ...rest] = g.kids, old = ul5.kids[0].kids;
  put(ul5.kids[0], "가X");
  g.on.input({ inputType: "insertText" });
  ul5.kids[0].kids = old;
  g.on.input({ inputType: "insertText" });
  g.on.blur();
  await settle();
  assert.deepEqual([rest.length, pending.some((x) => x.url.includes("/edit/"))], [1, false]);
  await open("h2", {});  // sha 없음 = 읽기만
  els["draft-strip"].kids[1].kids[0].on.click();
  assert.deepEqual([big().kids[0].kids.at(-1).contentEditable, big().kids[1].contentEditable, big().kids[2].contentEditable], [undefined, undefined, undefined]);
  pending.splice(0);
});

test("표지 · 장 위 작은 글(조각 77): 디자인 승인에서도 고침. 작은 글은 목차의 절 이름이고 번호는 그대로, 같은 절의 장마다 따라옴, 저장은 목차에만. 목차에 그 절이 없거나 번호가 겹치면 파일 이름(읽기만)", async () => {
  const B = "/api/docs/%EA%B3%BC%EC%A0%9C7/", D = "draft/01_%EA%B5%AC%EC%A1%B0.md";
  const P = { name: "과제7", run: "k1", status: "waiting", views: ["toc.md", "draft/01_구조.md", "draft/02_끝.md", "draft/03_가.md", "draft/03_나.md"], session: false, files: [] };
  pending.splice(0);
  const tabs = stage("111");
  drawn({ id: "k1", flow: "public_docs", status: "waiting", node: "final_gate", input: { project: "과제7", slides: true } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  tabs[1].onclick();
  reply(`${B}view/toc.md`, 200, null, "# 제목\n\n## 01 구조\n- [2] 장\n\n## 03 가\n\n## 요구 항목\n", { "x-sha": "t1" });
  reply(`${B}view/${D}`, 200, null, "# 구조\n\n## 한 장\n\n- 가\n\n## 두 장\n\n- 나\n", { "x-sha": "d1" });
  reply(`${B}view/draft/02`, 200, null, "## 세 장\n\n- 다\n", { "x-sha": "e1" });
  reply(`${B}view/draft/03`, 200, null, "## 네 장\n", { "x-sha": "f1" });
  reply(`${B}view/draft/03`, 200, null, "## 다섯 장\n", { "x-sha": "f2" });
  await settle();
  const big = () => els["draft-wire"].kids[0], thumb = (i) => text(els["draft-strip"].kids[i].kids[0]);
  assert.deepEqual([big().kids[0].contentEditable, big().kids[1].contentEditable], ["true", "true"]);
  els["draft-strip"].kids[3].kids[0].on.click();
  assert.deepEqual([text(big().kids[0]), big().kids[0].kids.at(-1).contentEditable], ["02 끝", undefined]);
  els["draft-strip"].kids[5].kids[0].on.click();
  assert.deepEqual([text(big().kids[0]), big().kids[0].kids.at(-1).contentEditable], ["03 나", undefined]);
  els["draft-strip"].kids[1].kids[0].on.click();
  const k = big().kids[0].kids.at(-1);
  assert.deepEqual([text(big().kids[0]), text(k), k.contentEditable], ["01 구조", "구조", "true"]);
  k.kids = [document.createTextNode("참여\n범위")];
  k.on.input({});
  assert.deepEqual([thumb(1), thumb(2), thumb(3)], ["01 참여 범위한 장가", "01 참여 범위두 장나", "02 끝세 장다"]);
  k.on.blur();
  assert.equal(JSON.parse(reply(`${B}edit/toc.md`, 200, { ok: true, sha: "t2" }).opt.body).text, "# 제목\n\n## 01 참여 범위\n- [2] 장\n\n## 03 가\n\n## 요구 항목\n");
  await settle();
  assert.equal(pending.some((x) => x.url.includes("/edit/")), false);
  pending.splice(0);
});

test("초안 직접 고치기(조각 49): 큰 장에 치면 작은 장에 바로, 그 장의 파일만 저장. 표지는 목차의 제목 · 부제. 칸을 닫을 때 못 저장한 글은 다시 열면 되살림, 도는 중 · sha 없음은 읽기만, 버린 보기 답은 무시", async () => {
  const B = "/api/docs/%EA%B3%BC%EC%A0%9C8/", D = "draft/01_%EA%B5%AC%EC%A1%B0.md";
  const P = { name: "과제8", run: "f1", status: "waiting", views: ["summary.md", "toc.md", "draft/01_구조.md"], session: false, files: [] };
  const r = { id: "f1", flow: "public_docs", status: "waiting", node: "draft_gate", input: { project: "과제8", slides: true } };
  const TOC = "# 제목\n분위기: 교육\n\n## 01 구조\n";
  const open = async (draft, sha = { "x-sha": "d1" }) => {
    reply(`${B}view/toc.md`, 200, null, TOC, { "x-sha": "t1" });
    reply(`${B}view/${D}`, 200, null, draft, sha);
    await settle();
  };
  const state = () => els["doc-state"].textContent, big = () => text(els["draft-wire"].kids[0]);
  const thumbs = () => els["draft-strip"].kids.map((li) => text(li.kids[0]));
  const part = (i) => els["draft-wire"].kids[0].kids[i], TITLE = 1, BODY = 2;
  const typeIn = (i, v) => {  // 큰 장에 침: 제목은 글자, 내용은 글머리 줄
    const one = (x) => { const li = Object.assign(new El(), { tagName: "LI" }); li.append(document.createTextNode(x.slice(2))); return li; };
    const ul = Object.assign(new El(), { tagName: "UL" });
    if (v.startsWith("- ")) ul.append(...v.split("\n").map(one));
    part(i).kids = [v.startsWith("- ") ? ul : document.createTextNode(v)];
    part(i).on.input({ inputType: "insertText" });
  };
  let tabs = stage("110");
  pending.splice(0);
  drawn(r);
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  await open("## 한 장\n\n- 가\n");
  typeIn(1, "부제 글");  // 표지: 부제 줄이 없으면 분위기 줄 아래에
  part(1).on.blur();
  assert.equal(JSON.parse(reply(`${B}edit/toc.md`, 200, { ok: true, sha: "t2" }).opt.body).text, "# 제목\n분위기: 교육\n부제: 부제 글\n\n## 01 구조\n");
  await settle();
  els["draft-strip"].kids[1].kids[0].on.click();
  typeIn(TITLE, "첫\n장");  // 제목은 한 줄
  typeIn(BODY, "- 가\n- 대외비");
  assert.deepEqual([thumbs()[1], state()], ["01 구조첫 장가대외비", "저장 전"]);
  tabs[0].onclick();  // 다른 단계로: 남은 글 저장
  reply(`${B}edit/${D}`, 422, { detail: "표지 낱말(대외비)이 있어 저장하지 않았습니다" });
  reply(`${B}view/summary.md`, 200, null, "## 요청\n- 글\n", { "x-sha": "s1" });
  await settle();
  assert.equal(els["doc-edit-err"].textContent, "draft/01_구조.md: 표지 낱말(대외비)이 있어 저장하지 않았습니다(다시 열면 고친 글이 남아 있습니다)");
  let stopped = 0;
  winOn.beforeunload({ preventDefault: () => stopped++ });  // 되살릴 글이 남아 있으면 탭을 닫을 때 묻는다
  assert.equal(stopped, 1);
  tabs[1].onclick();
  await open("## 한 장\n\n- 가\n");  // 파일이 그대로(sha 같음)면 고친 글
  assert.deepEqual([big(), state()], ["01 구조첫 장가대외비", "저장 전"]);
  typeIn(BODY, "- 가\n- 나");
  part(BODY).on.blur();
  assert.deepEqual(JSON.parse(reply(`${B}edit/${D}`, 200, { ok: true, sha: "d2" }).opt.body), { text: "## 첫 장\n\n- 가\n- 나\n", sha: "d1" });
  await settle();
  assert.equal(state(), "저장됨");
  typeIn(BODY, "- 가");  // 쳤다가 되돌리면 저장 없이 '저장됨'
  typeIn(BODY, "- 가\n- 나");
  part(BODY).on.blur();
  await settle();
  assert.deepEqual([state(), pending.length], ["저장됨", 0]);
  winOn.beforeunload({ preventDefault: () => stopped++ });
  assert.equal(stopped, 1);
  tabs[0].onclick();  // 열고 바로 다른 탭: 버린 보기 요청의 연결 실패는 오류 줄에 적지 않음
  const late = pending.splice(0);
  tabs[1].onclick();
  late.forEach((p) => p.resolve(undefined));
  await open("## 첫 장\n\n- 가\n", {});  // 너무 큰 파일(sha 없음)은 읽기만
  assert.deepEqual([els["doc-edit-err"].hidden, part(BODY).contentEditable, part(TITLE).contentEditable], [true, undefined, undefined]);
  assert.equal(state(), "");
  tabs = stage("110");
  drawn({ ...r, status: "running", node: "draft" });  // 돌기 시작하면 읽기만
  reply("/api/docs", 200, listing(["public"], [{ ...P, status: "running" }]));
  await settle();
  await open("## 첫 장\n\n- 가\n");
  assert.equal(part(BODY).contentEditable, undefined);
  assert.equal(els["doc-wait"].textContent, "초안을 쓰는 중");
  pending.splice(0);
});

test("요약 카드 읽기(조각 56): 긴 값의 괄호 밖 ` · ` 나열은 글머리, 띄어 쓰지 않은 한 낱말은 뒤와 붙임, 짧거나 2개 이하면 그대로, 근거 줄은 흐리게, 절 번호 · 표지 제목", async () => {
  const a = "19일 기한 · 점검 일정 · 할 일 3가지(중간저장본 · 데이터 백업, 작업 중단 · 설정 확인, 모든 프로젝트 직접 종료) · 주의 사항(공유 드라이브 백업 경로, 임시 공간 삭제 위험)";
  assert.deepEqual(parts(a), ["19일 기한", "점검 일정", "할 일 3가지(중간저장본 · 데이터 백업, 작업 중단 · 설정 확인, 모든 프로젝트 직접 종료)",
    "주의 사항(공유 드라이브 백업 경로, 임시 공간 삭제 위험)"]);
  const b = "설정 유지 필요 / 불필요 두 갈래 순서 · Backup 단계(개인설정은 저장 안 됨) · 개발 · 서비스 프로젝트 DELETE 삭제 · 두 목록에 실행 중 프로젝트 없음 확인";
  assert.deepEqual(parts(b), ["설정 유지 필요 / 불필요 두 갈래 순서", "Backup 단계(개인설정은 저장 안 됨)", "개발 · 서비스 프로젝트 DELETE 삭제",
    "두 목록에 실행 중 프로젝트 없음 확인"]);
  for (const v of ["발표 자료 · 5장 · 공개", "두 갈래는 한 장에 좌우로 비교하고 차례를 화살표로 · 점검 뒤 재생성은 19일 할 일이 아니라 넣지 않음",
    "중간저장본백업 · 데이터백업확인 · 작업중단확인 · 환경유지여부확인 · 모든프로젝트직접종료 · 공유드라이브경로확인"]) assert.deepEqual(parts(v), [v]);
  assert.deepEqual(parts("백업 단계(가 · 나) · 작업 중단 확인 단계 · 설정 유지 여부를 정해 Backup 시작 · 모든 프로젝트 종료"),
    ["백업 단계(가 · 나)", "작업 중단 확인 단계", "설정 유지 여부를 정해 Backup 시작", "모든 프로젝트 종료"]);  // 괄호 안 한 낱말은 붙이는 기준이 아님

  pending.splice(0);
  stage("100");
  const P = { name: "과제56", run: "s56", status: "waiting", views: ["toc.md"], session: false, files: [] };  // summary.md 없는 옛 실행: 요약 칸 = 목차
  drawn({ id: "s56", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제56", slides: true } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  reply("/api/docs/%EA%B3%BC%EC%A0%9C56/view/toc.md", 200, null,
    `# 표지 제목\n분위기: 교육\n부제: 안내\n\n## 01 할 일\n- 근거 자료: a.pdf.txt (1쪽)\n- 요구 항목: ${a}\n- 쪽 배분: 1장\n`, { "x-sha": "t1" });
  await settle();
  const [cover, sec] = els["doc-sum"].kids[0].kids, h = (blk) => blk.kids[0];
  assert.deepEqual([h(cover).className, text(h(cover))], ["hd cov", "표지 제목안내교육총 1장"]);  // 조각 67: 제목 · 부제 · [분위기] · [총 N장]
  assert.deepEqual(h(sec).kids.map((n) => [n.className, text(n)]), [[undefined, "01할 일"], ["pgs", "1장"]]);
  const dt = tagged("doc-sum", "DT"), dd = tagged("doc-sum", "DD");
  assert.deepEqual(dt.map((n) => [text(n), n.className]), [["근거 자료", "dim"], ["다룰 내용", undefined], ["쪽 배분", undefined]]);
  assert.deepEqual([dd[0].className, text(dd[0]), text(dd[2])], ["dim", "PDFa.pdf1쪽", "1장"]);
  assert.deepEqual(walk(dd[1]).filter((n) => n.tagName === "LI").map(text), parts(a));
});

test("목차 화면(조각 67): 절 머리 [NN] 제목 + [N장], 하위 줄도 이름-값, 근거 자료는 칩(UUID · .txt 뗌, 같은 파일은 앞 파일), 요청 조건, 머리 배지", async () => {
  pending.splice(0);
  stage("100");
  const U = "00000000-0000-4000-8000-000000000067_";
  const P = { name: "과제67", run: "s67", status: "waiting", views: ["toc.md"], session: false, files: [{ name: `${U}양식.pdf`, kind: "source", size: 9 }] };
  drawn({ id: "s67", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제67", slides: true } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  const TOC = `# 파일명 안내\n분위기: 교육 · 강의 (규칙 안내)\n부제: 새 양식\n\n## 01 구조\n- 근거 자료: ${U}양식.pdf.txt (파일명 구조)\n- 요구 항목: 규칙\n- 쪽 배분: 2장\n  - 평일 구조\n  - 주말\n\n## 02 약어\n- 근거 자료: 같은 파일 (표)\n- 요구 항목: 약어\n- 쪽 배분: 4장\n\n## 요구 항목\n- 요청: 안내\n- 속도 변화는 있는 경우만\n`;
  reply("/api/docs/%EA%B3%BC%EC%A0%9C67/view/toc.md", 200, null, TOC, { "x-sha": "t1" });
  await settle();
  const [cover, s1, s2, req, mats] = els["doc-sum"].kids[0].kids, hd = (b) => b.kids[0];
  assert.deepEqual([cover.className, text(hd(cover).kids[0]), text(hd(cover).kids[1]), hd(cover).kids[2].kids.map(text)],
    ["blk stack can", "파일명 안내", "새 양식", ["교육 · 강의", "규칙 안내", "총 6장"]]);
  assert.deepEqual([s1.className, hd(s1).kids.map(text), hd(s2).kids.map(text), text(hd(req)), req.className],
    ["blk stack can", ["01구조", "2장"], ["02약어", "4장"], "요청 조건", "blk stack req can"]);
  const chip = (b) => walk(b).filter((n) => n.className === "srcf");
  assert.deepEqual([chip(s1).map(text), chip(s2).map(text), chip(s1)[0].title], [["PDF양식.pdf파일명 구조"], ["PDF양식.pdf표"], `${U}양식.pdf`]);
  assert.deepEqual(walk(s1).filter((n) => n.className === "sub").map((u) => u.kids.map(text)), [["평일 구조", "주말"]]);
  assert.deepEqual([walk(req).filter((n) => n.tagName === "DL").length, walk(req).filter((n) => n.tagName === "LI").map(text)], [0, ["요청: 안내", "속도 변화는 있는 경우만"]]);
  assert.equal(walk(mats).find((n) => n.tagName === "B").textContent, "양식.pdf");  // 자료 줄도 같은 이름
  // 근거 칩(조각 106): 적힌 자리만 잘라서, 못 찾으면 원본 전체와 그렇다는 말
  const Q = `/api/docs/%EA%B3%BC%EC%A0%9C67/inputs/cite/${encodeURIComponent(`${U}양식.pdf`)}?note=`, view = els["file-view-body"];
  Object.defineProperty(navigator, "pdfViewerEnabled", { value: false, configurable: true });  // 폰에서도 잘린 그림
  chip(s1)[0].on.click();
  assert.equal(reply(Q, 200, [{ label: "파일명 구조", page: 2, top: 0.2, bottom: 0.7, w: 600, h: 800, hit: [0.1, 0.25, 0.5, 0.3] }]).url, Q + encodeURIComponent("파일명 구조"));
  await settle();
  delete navigator.pdfViewerEnabled;
  const [cap, cut] = view.kids[0].kids[0].kids, [img, hit] = cut.kids;
  assert.deepEqual([els["file-view-name"].textContent, view.kids[0].className, cap.kids.map(text)], ["양식.pdf", "cites", ["파일명 구조", "2쪽"]]);
  assert.deepEqual([cut.style.aspectRatio, img.style.top, img.src], ["600 / 400.00", "-40.00%", Q.replace("/cite/", "/page/").replace("note=", "n=2")]);
  assert.deepEqual([hit.style.left, hit.style.width, hit.style.top, hit.style.height], ["10.00%", "40.00%", "10.00%", "10.00%"]);
  chip(s2)[0].on.click();
  reply(Q, 200, []);
  await settle();
  assert.deepEqual([els["file-view-name"].textContent, view.kids[0].tagName], ["양식.pdf · 적힌 부분을 찾지 못해 전체", "IFRAME"]);
  const sub = walk(hd(cover)).find((n) => n.className === "sub");
  const write = (h, t) => { h.replaceChildren(document.createTextNode(t)); h.on.input({}); };
  write(sub, "바뀐 부제");
  write(walk(s2).filter((n) => n.tagName === "DD")[2], "3장");
  assert.deepEqual([text(hd(s2).kids[1]), text(hd(cover).kids[2].kids[2])], ["3장", "총 5장"]);
  sub.on.blur();
  assert.equal(JSON.parse(reply("/api/docs/%EA%B3%BC%EC%A0%9C67/edit/toc.md", 200, { ok: true, sha: "t2" }).opt.body).text,
    TOC.replace("새 양식", "바뀐 부제").replace("4장", "3장"));  // 고친 두 줄만 바뀜(칩 줄 · 하위 줄은 글자 그대로)
  await settle();
});

test("요약 요점의 근거 칩(조각 106): 요점 아래 `- 근거:` 줄은 누르는 칩으로, 고치는 칸 밖. 요점을 고쳐도 근거 줄은 글자 그대로", async () => {
  pending.splice(0);
  stage("100");
  const P = { name: "과제71", run: "s71", status: "waiting", views: ["summary.md", "toc.md"], session: false, files: [{ name: "a.pdf", kind: "source", size: 9 }] };
  drawn({ id: "s71", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제71", slides: true } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  const S71 = "## 요점\n- 기간: 3년\n  - 근거: a.pdf (2. 기간)\n- 이름 없는 요점\n  - 근거: 사람이 적은 글\n- 예산: 1억\n";
  reply("/api/docs/%EA%B3%BC%EC%A0%9C71/view/summary.md", 200, null, S71, { "x-sha": "s1" });
  await settle();
  const dds = walk(els["doc-sum"]).filter((n) => n.tagName === "DD");
  assert.deepEqual(dds.map((d) => d.kids.map(text)), [["3년", "PDFa.pdf2. 기간"], ["이름 없는 요점", "근거: 사람이 적은 글"], ["1억"]]);
  assert.deepEqual([dds[0].contentEditable, dds[0].kids[0].contentEditable, dds[0].kids[1].contentEditable], [undefined, "true", undefined]);
  walk(dds[0]).find((n) => n.className === "srcf").on.click();
  reply("/api/docs/%EA%B3%BC%EC%A0%9C71/inputs/cite/a.pdf?note=", 200, []);
  await settle();
  dds[0].kids[0].replaceChildren(document.createTextNode("4년"));
  dds[0].kids[0].on.input({});
  dds[0].kids[0].on.blur();
  assert.equal(JSON.parse(reply("/api/docs/%EA%B3%BC%EC%A0%9C71/edit/summary.md", 200, { ok: true, sha: "s2" }).opt.body).text, S71.replace("3년", "4년"));
  await settle();
});

test("근거 칩 · 글 자료(조각 106): 뽑은 글에서 적힌 문구를 칠하고 그 자리로. 줄 머리에 있는 것 먼저, 괄호 안의 괄호도 한 칩", async () => {
  pending.splice(0);
  stage("100");
  const P = { name: "과제70", run: "s70", status: "waiting", views: ["toc.md"], session: false, files: [{ name: "a.docx", kind: "source", size: 9 }] };
  drawn({ id: "s70", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제70", slides: false } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  reply("/api/docs/%EA%B3%BC%EC%A0%9C70/view/toc.md", 200, null, "# 가\n\n## 01 나\n- 근거 자료: a.docx.txt (총 기간 · 예산(안) · 없는 말)\n", { "x-sha": "t1" });
  await settle();
  const chips = walk(els["doc-sum"]).filter((n) => n.className === "srcf");
  assert.deepEqual(chips.map(text), ["DOCXa.docx총 기간 · 예산(안) · 없는 말"]);
  chips[0].on.click();
  reply("/api/docs/%EA%B3%BC%EC%A0%9C70/view/text/a.docx.txt", 200, null, "예산 (안)은 뒤에\n총기간 3년\n1) 예산(안): 1억\n끝");
  await settle();
  const pre = els["file-view-body"].kids[0];
  assert.deepEqual([pre.tagName, pre.kids.filter((k) => k.tagName === "MARK").map(text), pre.kids.map(text).join("")],
    ["PRE", ["예산 (안", "총기간"], "예산 (안)은 뒤에\n총기간 3년\n1) 예산(안): 1억\n끝"]);
});

test("자료 미리보기(조각 63): 자료 줄을 누르면 큰 보기. PDF는 원본(못 여는 브라우저는 뽑아 둔 글), 그 밖은 뽑아 둔 글, 받기는 원본", async () => {
  pending.splice(0);
  stage("100");
  const files = [{ name: "가 나.pdf", kind: "source", size: 2048 }, { name: "b.docx", kind: "template", size: 10 }];
  const P = { name: "과제61", run: "s61", status: "waiting", views: ["summary.md"], session: false, files };
  drawn({ id: "s61", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제61", slides: true } });
  reply("/api/docs", 200, listing(["public"], [P]));
  await settle();
  const B = "/api/docs/%EA%B3%BC%EC%A0%9C61/", PDF = `${B}inputs/%EA%B0%80%20%EB%82%98.pdf`;
  reply(`${B}view/summary.md`, 200, null, "## 요청\n- 가\n", { "x-sha": "s1" });
  await settle();
  const dlg = els["file-view"], body = els["file-view-body"];
  dlg.showModal = () => { dlg.open = true; };
  const shown = () => [els["file-view-no"].textContent, els["file-view-name"].textContent, body.kids[0].tagName, body.kids[0].src, els["file-view-get"].kids[0].href];
  const rows = tagged("doc-sum", "BUTTON").filter((b) => b.className !== "btn sm add");
  assert.deepEqual(rows.map((b) => b.kids.map((k) => k.textContent)), [["PDF", "가 나.pdf", "자료 · 2.0KB"], ["DOCX", "b.docx", "서식 · 10B"]]);
  rows[0].on.click();
  assert.deepEqual([dlg.open, ...shown()], [true, "1 / 2", "가 나.pdf", "IFRAME", PDF.replace("/inputs/", "/inputs/view/"), PDF]);
  els["file-view-next"].on.click();
  assert.deepEqual(shown(), ["2 / 2", "b.docx", "PRE", undefined, `${B}inputs/b.docx`]);
  reply(`${B}view/text/b.docx.txt`, 200, null, "뽑은 <b>글</b>");
  await settle();
  assert.equal(body.kids[0].textContent, "뽑은 <b>글</b>");
  Object.defineProperty(navigator, "pdfViewerEnabled", { value: false, configurable: true });  // 폰 크롬 등
  try {
    rows[0].on.click();
    assert.equal(body.kids[0].tagName, "PRE");
    reply(`${B}view/text/%EA%B0%80%20%EB%82%98.pdf.txt`, 200, null, "쪽 글");
    await settle();
    assert.equal(body.kids[0].textContent, "쪽 글");
  } finally {
    delete navigator.pdfViewerEnabled;
  }
});

test("추가 요청(조각 65): 항목마다 답 칸, 답은 그 항목 아래 한 줄로 저장, 지우면 처음 글, 없음뿐이면 안 보임, 자료는 그 작업에 그 등급으로 더함", async () => {
  pending.splice(0);
  stage("100");
  const P = { name: "과제64", run: "s64", status: "waiting", views: ["summary.md"], session: false, files: [] };
  const r = { id: "s64", flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: "과제64", slides: true, grade: "internal" } };
  const B = "/api/docs/%EA%B3%BC%EC%A0%9C64/", heads = () => els["doc-sum"].kids[0].kids.map((b) => b.kids[0]);
  const open = async (md, run = r) => {
    drawn(run);
    reply("/api/docs", 200, listing(["public", "internal"], [P]));
    await settle();
    reply(`${B}view/summary.md`, 200, null, md, { "x-sha": "s1" });
    await settle();
  };
  const src = "## 요청\n- 가\n\n## 추가 요청\n- 문의처 전화번호\n- 점검 시간표\n  (있으면 표로)\n  - 답: 9시\n";
  await open(src);
  // 답 칸은 승인 줄 안(요청 입력칸 바로 위, 조각 68), 요약 한 장에는 되풀이하지 않음
  const [tel, time] = tagged("doc-asks", "TEXTAREA"), head = tagged("doc-asks", "H3")[0];
  assert.deepEqual([els["doc-asks"].hidden, els["run-feedback"].placeholder, tagged("doc-sum", "TEXTAREA").length], [false, "그 밖에 요청할 것", 0]);
  assert.deepEqual([tel.value, time.value, head.textContent, heads().map((h) => h.textContent)], ["", "9시", "추가 요청", ["요청"]]);
  assert.equal(head.cls.has("todo"), true);  // 빈 답이 있음
  tel.value = " 02-000\n0000 ";
  tel.on.input();
  assert.equal(head.cls.has("todo"), false);
  tel.on.blur();
  const sent = pending.at(-1);
  assert.equal(sent.url, `${B}edit/summary.md`);
  assert.equal(JSON.parse(sent.opt.body).text, src.replace("전화번호\n", "전화번호\n  - 답: 02-000 0000\n"));
  reply(sent.url, 200, { ok: true, sha: "s2" });
  await settle();
  tel.value = "";
  tel.on.input();
  tel.on.blur();
  assert.equal(JSON.parse(pending.at(-1).opt.body).text, src);  // 지우면 처음 글
  reply(pending.at(-1).url, 200, { ok: true, sha: "s1" });
  await settle();

  els["scr-docs"].dataset.page = "run";
  const add = tagged("doc-asks", "BUTTON").find((b) => b.className === "btn sm add");
  assert.ok(text(add).includes("자료 추가"));
  add.on.click();
  els["doc-file"].files = [{ name: "시간표.pdf", size: 10 }];
  els["doc-file"].on.change();
  const up = pending.at(-1), q = new URL(up.url, "http://x").searchParams;
  assert.deepEqual([up.url.startsWith(`${B}inputs?`), q.get("kind"), q.get("grade"), q.get("confirm")], [true, "source", "internal", null]);
  const n = asked.length;
  reply(up.url, 409, { detail: { msg: "표지 낱말이 있습니다", marks: [{ word: "대외비", part: "1쪽", around: "앞 대외비 뒤" }], mark_counts: { 대외비: 1 } } });
  await settle();
  assert.ok(asked.length === n + 1 && asked.at(-1).includes("앞 대외비 뒤"));  // 확인 창에서 표지 자리를 보인 뒤에만 다시 보냄
  assert.equal(new URL(pending.at(-1).url, "http://x").searchParams.get("confirm"), "1");
  reply(pending.at(-1).url, 201, {});
  await settle();
  reply("/api/docs", 200, listing(["public", "internal"], [{ ...P, files: [{ name: "시간표.pdf", kind: "source", grade: "internal", size: 10 }] }]));
  await settle();
  assert.equal(heads().at(-1).textContent, "자료 1개");
  assert.equal(els["doc-name"].value === "과제64", false);  // 작성창 이름은 건드리지 않음
  delete els["scr-docs"].dataset.page;

  await open("## 요청\n- 가\n\n## 확인할 것\n- 없음\n", { ...r, id: "s65" });
  assert.deepEqual([heads()[0].textContent, tagged("doc-sum", "TEXTAREA").length, heads().some((h) => h.textContent === "확인할 것")], ["요청", 0, false]);
  assert.deepEqual([els["doc-asks"].hidden, els["run-feedback"].placeholder], [true, "고칠 점"]);  // 물은 것이 없으면 답 칸도 없음
});

const F = (...names) => names.map((name) => ({ name, size: 5 }));
const sentTo = () => pending.filter((p) => p.url.includes("/inputs?")).map((p) => decodeURIComponent(p.url.split("/")[3]) + " <- " + new URLSearchParams(p.url.split("?")[1]).get("name"));
const listed = (list) => {  // 목록 요청에만 답(올리기 요청이 앞에 있어도)
  pending.unshift(...pending.splice(pending.findIndex((p) => p.url === "/api/docs"), 1));
  reply("/api/docs", 200, listing(["public"], list));
};
const choose = (files) => { els["doc-file"].files = files; upload(); };
const MARKS = { detail: { msg: "표지", marks: [{ word: "대외비", part: "", around: "x" }] } };
const done = async (list) => { reply(pending.find((p) => p.url.includes("/inputs?")).url, 201, {}); await settle(); listed(list); await settle(); };

test("올리기 차례(조각 68): 작성창을 떠나도 고른 파일은 그 프로젝트로 마저 올리고 빈 작성창을 다시 채우지 않음, 못 올린 까닭은 다시 열 때. 덜 올라갔으면 시작하지 않음, 확인을 기다리는 동안 더 고른 파일은 뒤에 붙음", async () => {
  pending.splice(0);
  go("#docs/new");
  typeName("새3");
  document.getElementById("docs-req").value = "";
  els["doc-up"].on.click();
  choose(F("a.txt", "b.txt", "c.txt"));
  start();
  assert.equal(els["docs-start-err"].textContent, "자료를 올리는 중입니다");
  assert.deepEqual(sentTo(), ["새3 <- a.txt"]);
  go("#docs");  // 올리는 중에 떠남
  reply("/api/docs/%EC%83%883/draft", 200, { ok: true });
  await settle();
  const D = { name: "새3", run: null, status: null, views: [], files: F("a.txt"), ran: false, draft: { request: "", format: "doc", grade: "public", pages: "", t: "2026-12-21T06:00:00+00:00" } };
  listed([D]);
  await settle();
  await done([D]);
  assert.deepEqual([els["doc-name"].value, sentTo()], ["", ["새3 <- b.txt"]]);
  reply("/api/docs/%EC%83%883/inputs", 409, MARKS);  // 떠난 작성창: 확인 칸을 띄우지 않고 뺌
  await settle();
  assert.deepEqual([els["doc-marks"].hidden, sentTo()], [true, ["새3 <- c.txt"]]);
  await done([D]);
  assert.deepEqual([sentTo(), els["docs-err"].textContent], [[], ""]);
  els["doc-drafts"].kids[1].kids[0].on.click();  // 다시 엶
  winOn.hashchange();
  assert.equal(els["docs-err"].textContent, "b.txt: 표지 낱말을 확인하지 않아 올리지 않았습니다");

  choose(F("d.txt", "e.txt"));
  reply("/api/docs/%EC%83%883/inputs", 409, MARKS);
  await settle();
  assert.equal(els["doc-marks"].hidden, false);
  start();
  assert.equal(els["docs-start-err"].textContent, "표지 낱말을 확인할 파일이 있습니다");
  choose(F("f.txt"));  // 확인 칸은 그대로, 차례 끝에
  assert.deepEqual([els["doc-marks"].hidden, sentTo()], [false, []]);
  els["doc-mark-x"].on.click();
  assert.deepEqual(sentTo(), ["새3 <- e.txt"]);
  await done([D]);
  assert.deepEqual(sentTo(), ["새3 <- f.txt"]);
  await done([D]);
  typeName("");
  go("#docs");
});

test("요약 승인에서 여러 자료(조각 68): 다른 작업으로 옮겨도 처음 작업에 올림, 치던 답 칸은 그대로, 답을 보내기 전에 다 올라가기를 기다림", async () => {
  pending.splice(0);
  els["scr-docs"].dataset.page = "run";
  stage("100");
  const P = (n) => ({ name: n, run: n, status: "waiting", views: ["summary.md"], session: false, files: F("원본.txt") });
  const list = [P("갑"), P("을")], R = (n) => ({ id: n, flow: "public_docs", status: "waiting", node: "toc_gate", input: { project: n, slides: true, grade: "public" } });
  const open = async (n) => {
    drawn(R(n));
    listed(list);
    await settle();
    reply(`/api/docs/${encodeURIComponent(n)}/view/summary.md`, 200, null, "## 요청\n- 가\n\n## 추가 요청\n- 번호\n", { "x-sha": "s1" });
    await settle();
  };
  const add = () => tagged("doc-asks", "BUTTON").find((b) => b.className === "btn sm add").on.click();
  await open("갑");
  add();
  choose(F("a.txt", "b.txt", "c.txt"));
  const box = tagged("doc-asks", "TEXTAREA")[0];
  await done(list);
  assert.equal(tagged("doc-asks", "TEXTAREA")[0], box);  // 다시 만들지 않음
  const wait = [];
  docOn.docsflush({ detail: wait });
  let all = null;
  Promise.all(wait).then((x) => { all = x.every(Boolean); });
  await settle();
  assert.equal(all, null);  // 아직 올리는 중
  await open("을");
  add();  // 고르지 않고 닫음
  await done(list);
  assert.deepEqual(sentTo(), ["갑 <- c.txt"]);
  await done(list);
  assert.deepEqual([all, sentTo()], [true, []]);

  // 작업 페이지를 떠난 사이 실패: 까닭은 그 작업을 다시 열 때(다른 작업을 거쳐도)
  await open("갑");
  add();
  choose(F("더.pdf"));
  els["scr-docs"].dataset.page = "list";
  reply("/api/docs/%EA%B0%91/inputs", 400, { detail: "글을 뽑지 못했습니다" });
  await settle();
  els["scr-docs"].dataset.page = "run";
  await open("을");
  assert.equal(els["doc-edit-err"].textContent, "");
  await open("갑");
  assert.equal(els["doc-edit-err"].textContent, "더.pdf: 글을 뽑지 못했습니다");

  // 작성창에서 올리던 파일의 표지 답이 작업 페이지에서 옴: 숨은 확인 칸을 띄우지 않고 차례를 이어 감
  els["scr-docs"].dataset.page = "list";
  go("#docs");
  typeName("디");
  els["doc-up"].on.click();
  choose(F("d.txt"));
  els["scr-docs"].dataset.page = "run";
  add();
  choose(F("e.txt"));
  reply("/api/docs/%EB%94%94/inputs", 409, MARKS);
  await settle();
  assert.deepEqual([els["doc-marks"].hidden, sentTo()], [true, ["갑 <- e.txt"]]);
  await done(list);
  delete els["scr-docs"].dataset.page;
  typeName("");
});

test("올리기 차례(조각 68, 여러 작성 중): 올리는 동안 제목 잠금 · 그 작성 중은 못 지움, 다른 작성 중을 열면 쓰던 것을 남기고 제목이 되돌아가지 않음, 표지 확인을 두고 작업으로 가도 그 작업의 올리기가 막히지 않음", async () => {
  pending.splice(0);
  go("#docs/new");
  typeName("에이");
  els["doc-up"].on.click();
  choose(F("a1.txt"));
  assert.equal(els["doc-name"].readOnly, true);
  const card = (n) => ({ name: n, run: null, status: null, views: [], files: [], ran: false, draft: { request: `${n}의 요청`, format: "doc", grade: "public", pages: "", t: "2026-12-21T06:00:00+00:00" } });
  docOn.docsremoved();
  listed([card("비")]);
  await settle();
  els["doc-drafts"].kids[1].kids[0].on.click();  // 올리는 중에 다른 작성 중을 엶
  reply("/api/docs/%EC%97%90%EC%9D%B4/draft", 200, { ok: true });
  await settle();
  assert.deepEqual([els["doc-name"].value, els["doc-name"].readOnly], ["비", false]);
  listed([card("비"), card("에이")]);
  await settle();
  const n = asked.length, a = els["doc-drafts"].kids.find((c) => c.dataset.draft === "에이");
  a.kids[1].on.click();
  assert.deepEqual([asked.length, els["drafts-err"].textContent], [n, "아직 올리는 자료가 있습니다. 끝난 뒤 지우세요"]);
  await done([card("비"), card("에이")]);
  assert.deepEqual([els["doc-name"].value, document.getElementById("docs-req").value, sentTo()], ["비", "비의 요청", []]);

  typeName("");
  document.getElementById("docs-req").value = "";
  go("#docs");
  typeName("씨");
  els["doc-up"].on.click();
  choose(F("c.txt"));
  reply("/api/docs/%EC%94%A8/inputs", 409, MARKS);
  await settle();
  assert.equal(els["doc-marks"].hidden, false);
  go("#docs/갑");
  await settle();
  assert.deepEqual([els["doc-marks"].hidden, els["docs-err"].textContent, els["doc-name"].readOnly], [true, "c.txt: 표지 낱말을 확인하지 않아 올리지 않았습니다", false]);
  typeName("");
});

test("디자인 칸에서 장 글 바로 고치기(조각 85): 그림 위에 글상자마다 칸, 벗어나면 저장(고치는 사이 쌓인 것은 한꺼번에), 못 넣은 것은 까닭 · 되돌림, 도는 중 · 문서는 칸 없음", async () => {
  pending.splice(0);
  stage();
  const files = (j) => [{ job: j, path: "pages/p-1.png", size: 1 }, { job: j, path: "pages/p-2.png", size: 1 }, { job: j, path: "p.pptx", size: 9 }];
  const r = { id: "z1", flow: "public_docs", status: "waiting", node: "final_gate", input: { project: "과제1", slides: true }, files: files("j1"), version: 2,
    versions: [{ v: 2, note: "", files: files("j1") }] };
  const p = (t, b = false) => ({ t, f: 0.02, b, c: "1F2A37", a: "l", g: 0 }), B = (k, ...ps) => ({ k, x: 0.1, y: 0.2, w: 0.5, h: 0.1, n: false, ps });
  const deck = { job: "j1", slides: [[B("3", p("제목", true), p("설명"))], [B("0", p("둘째 장"))]] }, url = "/api/runs/z1/slides";
  const tick = async () => { for (let i = 0; i < 6; i++) await settle(); };
  const open = async (run, d = deck) => {
    drawn(run);
    reply("/api/docs", 200, listing(["public"], [P1]));
    await tick();
    if (d) reply(`${url}?version=2`, 200, d);
    await tick();
  };
  const boxes = () => els["doc-txt"].kids, lines = (h) => h.kids.map((x) => x.textContent), sent = () => pending.filter((q) => q.url === url).map((q) => JSON.parse(q.opt.body));
  const type = (h, ...t) => { h.on.focus(); h.kids = t.map((x) => Object.assign(new El(), { tagName: "P", kids: [{ nodeType: 3, data: x }] })); h.on.input({}); h.on.blur(); };
  await open(r);
  assert.deepEqual([boxes().map(lines), boxes()[0].contentEditable, boxes()[0].style.left, boxes()[0].kids[0].style.fontSize, boxes()[0].kids[0].style.fontWeight],
    [[["제목", "설명"]], "true", "10%", "2cqw", "700"]);
  const h = boxes()[0];
  type(h, "제목", "설명");  // 그대로면 저장하지 않음
  assert.deepEqual(sent(), []);
  type(h, "새 제목", "설명", "더한 줄");
  assert.deepEqual(sent(), [{ version: 2, edits: [{ s: 1, k: "3", old: "제목\n설명", new: "새 제목\n설명\n더한 줄" }] }]);
  assert.equal(els["doc-state"].textContent, "저장 중");
  els["doc-pages"].kids[1].kids[0].on.click();  // 저장하는 사이 다음 장을 고침: 앞의 것이 끝난 뒤에
  await tick();
  assert.deepEqual(boxes().map(lines), [["둘째 장"]]);
  type(boxes()[0], "둘째");
  assert.equal(sent().length, 1);
  fired.splice(0);
  reply(url, 200, { ok: true, over: [1] });
  await tick();
  assert.deepEqual([sent(), fired.some((e) => e.type === "docsedited"), `${els["doc-state"].textContent} ${els["doc-edit-err"].textContent}`],
    [[{ version: 2, edits: [{ s: 2, k: "0", old: "둘째 장", new: "둘째" }] }], true, "저장 중 1장: 글이 자리보다 깁니다"]);
  const wait = [];
  docOn.docsflush({ detail: wait });  // 승인 직전: 저장이 끝나야 보냄. 못 넣으면 false + 까닭, 칸은 지금 글로
  reply(url, 412, { detail: "그사이 장이 바뀌어 저장하지 않았습니다" });
  await tick();
  assert.equal((await Promise.all(wait)).every(Boolean), false);
  assert.equal(els["doc-edit-err"].textContent, "2장: 그사이 장이 바뀌어 저장하지 않았습니다 · 1장: 글이 자리보다 깁니다");
  reply(`${url}?version=2`, 200, deck);
  await tick();
  assert.deepEqual(boxes().map(lines), [["둘째 장"]]);
  type(boxes()[0], "대외비");  // 다시 고치면 되는 것은 친 글을 남김
  reply(url, 422, { detail: "표지 낱말(대외비)이 있어 저장하지 않았습니다" });
  await tick();
  const ask = { preventDefault() { this.stop = true; } };
  winOn.beforeunload(ask);
  assert.deepEqual([boxes()[0].cls.has("on"), ask.stop], [true, true]);
  type(boxes()[0], "둘째 장");  // 처음 글로 되돌리면 저장할 것 없음
  assert.deepEqual([els["doc-edit-err"].textContent, sent().length], ["1장: 글이 자리보다 깁니다", 0]);
  // 치는 중에도 닫기 전에 물음 · 보내는 사이 되돌리면 되돌린 글도 보냄 · 묶음이 거절되면 하나씩 · 다른 작업의 못 저장한 글이 막지 않음
  const h2 = boxes()[0], { waiting: stops } = await import(slideUrl);
  assert.equal(stops(), false);
  h2.on.input({});
  assert.equal(stops(), true);
  type(h2, "잘못");
  type(h2, "둘째 장");
  reply(url, 200, { ok: true, over: [] });
  await tick();
  assert.deepEqual(sent().map((x) => x.edits), [[{ s: 2, k: "0", old: "잘못", new: "둘째 장" }]]);
  els["doc-pages"].kids[0].kids[0].on.click();
  await tick();
  type(boxes()[0], "가");
  reply(url, 200, { ok: true, over: [] });
  await tick();
  assert.equal(sent().length, 1);
  type(boxes()[0], "나");  // 보내는 사이 두 장을 고침 -> 한 묶음
  els["doc-pages"].kids[1].kids[0].on.click();
  await tick();
  type(boxes()[0], "다");
  reply(url, 200, { ok: true, over: [] });
  await tick();
  assert.equal(sent()[0].edits.length, 2);
  reply(url, 412, { detail: "바뀜" });
  await tick();
  assert.equal(sent()[0].edits.length, 1);
  reply(url, 412, { detail: "바뀜" });
  await tick();
  assert.equal(sent()[0].edits.length, 1);
  reply(`${url}?version=2`, 200, deck);
  await tick();
  reply(url, 200, { ok: true, over: [] });
  await tick();
  assert.deepEqual([sent().length, els["doc-edit-err"].textContent, stops()], [0, "1장: 바뀜", false]);
  // 저장 중 · 버린 까닭 표시, 나쁜 글 하나가 뒤의 저장을 막지 않음, 답을 잃은 저장, 기다리는 사이 친 글, 장 글 못 받음
  const state = () => [els["doc-state"].textContent, els["doc-edit-err"].textContent];
  const page_ = async (i) => { els["doc-pages"].kids[i].kids[0].on.click(); await tick(); };
  const ok = async () => { reply(url, 200, { ok: true, over: [] }); await tick(); };
  await page_(0);
  type(boxes()[0], "대외비");
  reply(url, 422, { detail: "표지 낱말" });
  await tick();
  assert.deepEqual(state(), ["저장 못 함", "1장: 표지 낱말"]);
  await page_(1);
  type(boxes()[0], "멀쩡");
  assert.equal(sent()[0].edits.length, 2);
  reply(url, 422, { detail: "표지 낱말" });
  await tick();
  assert.equal(sent()[0].edits[0].new, "대외비");
  reply(url, 422, { detail: "표지 낱말" });
  await tick();
  assert.deepEqual(sent()[0].edits.map((x) => x.new), ["멀쩡"]);
  await page_(1);
  assert.equal(state()[0], "저장 중");  // 칸을 다시 그려도
  await ok();
  assert.deepEqual([state(), sent().length, stops()], [["저장됨", "1장: 표지 낱말"], 0, true]);
  await page_(0);
  type(boxes()[0], "좋은 글");
  await ok();
  assert.deepEqual([state(), stops()], [["저장됨", ""], false]);
  type(boxes()[0], "가");  // 답을 잃음(실은 저장됨) -> 더 고친 글도 들어감
  fired.splice(0);
  pending.splice(pending.findIndex((q) => q.url === url), 1)[0].resolve(Promise.reject(new Error("끊김")));
  await tick();
  assert.deepEqual([state()[0], fired.some((e) => e.type === "docsedited")], ["저장 못 함", true]);
  type(boxes()[0], "가나");
  assert.equal(sent()[0].edits[0].old, "좋은 글");
  reply(url, 412, { detail: "바뀜" });
  await tick();
  assert.deepEqual(sent()[0].edits.map((x) => [x.old, x.new]), [["가", "가나"]]);
  await ok();
  let at1 = null;  // 치는 중인 칸
  els["doc-txt"].contains = () => at1 !== null;
  document.activeElement = { blur() { const h3 = at1; at1 = null; h3.on.blur(); } };
  type(boxes()[0], "다라");
  const wait2 = [];
  docOn.docsflush({ detail: wait2 });
  at1 = boxes()[0];
  at1.on.focus();
  at1.kids = [Object.assign(new El(), { tagName: "P", kids: [{ nodeType: 3, data: "마바" }] })];
  at1.on.input({});
  await ok();
  assert.deepEqual(sent()[0].edits.map((x) => [x.old, x.new]), [["다라", "마바"]]);
  await ok();
  assert.deepEqual([(await Promise.all(wait2)).every(Boolean), stops()], [true, false]);
  type(boxes()[0], "버릴 글");  // 버린 글: 다른 칸을 치는 중이어도 장 글을 다시 받고, 까닭은 한 번만 다시 보인다
  at1 = boxes()[0];
  reply(url, 412, { detail: "바뀜" });
  await tick();
  assert.ok(pending.some((q) => q.url === `${url}?version=2`));
  assert.equal(state()[1], "1장: 바뀜");
  reply(`${url}?version=2`, 200, deck);
  await tick();
  at1 = null;
  await page_(1);
  els["doc-edit-err"].textContent = "";
  await page_(0);
  assert.equal(state()[1], "");
  els["doc-txt"].contains = () => false;
  // 거절된 글을 다른 글이 저장되는 동안 다시 고치면 그것도 보냄
  type(boxes()[0], "대외비");
  await page_(1);
  type(boxes()[0], "둘");
  reply(url, 422, { detail: "표지 낱말" });
  await tick();
  assert.deepEqual(sent()[0].edits.map((x) => x.new), ["둘"]);
  await page_(0);
  type(boxes()[0], "괜찮은 글");
  await ok();
  assert.deepEqual(sent()[0].edits.map((x) => x.new), ["괜찮은 글"]);
  await ok();
  assert.deepEqual([state(), stops()], [["저장됨", ""], false]);
  // 저장 뒤 굵게가 섞인 줄: 옛 조각이 아니라 새 글이 남음(장 글을 다시 못 받아도, Esc를 해도)
  const rich = { ...p("매출: 100억"), r: [["매출", true, null], [": 100억", false, null]] };
  drawn({ ...r, files: files("j8"), versions: [{ v: 2, note: "", files: files("j8") }] });
  reply("/api/docs", 200, listing(["public"], [P1]));
  await tick();
  reply(`${url}?version=2`, 200, { job: "j8", slides: [[B("3", rich, p("설명"))], [B("0", p("둘"))]], lost: ["1장 '가' 다음 '1' -> '2'"] });
  await tick();
  assert.equal(state()[1], "고친 글 빠짐: 1장 '가' 다음 '1' -> '2'");
  type(boxes()[0], "매출: 200억", "설명");
  await ok();
  await page_(1);
  await page_(0);
  const h5 = boxes()[0], all = (x) => x.kids?.length ? x.kids.map(all).join("") : x.textContent ?? x.data ?? "";
  assert.deepEqual(h5.kids.map(all), ["매출: 200억", "설명"]);
  h5.on.focus();
  h5.blur = () => {};
  h5.on.keydown({ key: "Escape", preventDefault() {} });
  assert.deepEqual(h5.kids.map(all), ["매출: 200억", "설명"]);
  h5.on.blur();
  assert.deepEqual([sent(), state()[1]], [[], "고친 글 빠짐: 1장 '가' 다음 '1' -> '2'"]);
  // 묶음이 거절되면 하나씩: 답을 잃은 글 때문에 서버에 닿지도 않은 글의 앞 글이 바뀌지 않음. 400도 하나씩
  const drop = async () => { pending.splice(pending.findIndex((q) => q.url === url), 1)[0].resolve(Promise.reject(new Error("끊김"))); await tick(); };
  type(boxes()[0], "나", "설명");
  await drop();
  type(boxes()[0], "나다", "설명");
  await drop();
  await page_(1);
  type(boxes()[0], "새 둘");
  await drop();
  const has = new Map([["3", "나\n설명"], ["0", "둘"]]);  // 서버에는 첫 글만 들어감
  const wait3 = [];
  docOn.docsflush({ detail: wait3 });
  await tick();
  for (let i = 0; i < 12 && sent().length; i++) {
    const { edits } = sent()[0], bad = edits.some((x) => has.get(x.k) !== x.old);
    if (!bad) for (const x of edits) has.set(x.k, x.new);
    reply(url, bad ? 412 : 200, bad ? { detail: "바뀜" } : { ok: true, over: [] });
    await tick();
  }
  assert.deepEqual([[...has.values()], stops(), (await Promise.all(wait3)).every(Boolean)], [["나다\n설명", "새 둘"], false, true]);
  type(boxes()[0], "나쁜 글");
  reply(url, 400, { detail: "칸 값" });
  await tick();
  await page_(0);
  type(boxes()[0], "둘", "설명");
  assert.equal(sent()[0].edits.length, 2);
  reply(url, 400, { detail: "칸 값" });
  await tick();
  reply(url, 400, { detail: "칸 값" });
  await tick();
  assert.equal(sent()[0].edits[0].new, "둘\n설명");
  await ok();
  assert.ok(state()[1].startsWith("2장: 칸 값"));
  await page_(1);
  type(boxes()[0], "둘");
  await ok();
  await page_(0);
  type(boxes()[0], "괜찮은 글");
  await ok();
  assert.equal(stops(), false);
  // 답을 두 번 잃음(첫 글은 실은 저장됨): 412면 보낸 글을 하나씩 앞 글로 써 봄, 친 글은 버리지 않음
  type(boxes()[0], "하나");
  await drop();
  type(boxes()[0], "하나둘");
  await drop();
  type(boxes()[0], "하나둘셋");
  const olds = [];
  for (let i = 0; i < 2; i++) {
    olds.push(sent()[0].edits[0].old);
    reply(url, 412, { detail: "바뀜" });
    await tick();
  }
  assert.deepEqual([olds, sent()[0].edits.map((x) => [x.old, x.new])], [["괜찮은 글", "하나둘"], [["하나", "하나둘셋"]]]);
  await ok();
  assert.equal(stops(), false);
  // 치지 않고 들어왔다 나가면 그사이 다른 곳에서 고친 글을 덮지 않음
  const h4 = boxes()[0];
  h4.on.focus();
  drawn({ ...r, files: files("j9"), versions: [{ v: 2, note: "", files: files("j9") }] });
  reply("/api/docs", 200, listing(["public"], [P1]));
  await tick();
  reply(`${url}?version=2`, 200, { job: "j9", slides: [[B("3", p("남이 고침"))], [B("0", p("둘"))]] });
  await tick();
  h4.on.blur();
  assert.deepEqual(sent(), []);
  // 지난 버전을 골라 고치면 그 버전의 새 그림 · 받기로
  const two = { ...r, files: files("j1"), versions: [{ v: 1, note: "", files: files("o1") }, { v: 2, note: "", files: files("j1") }] };
  drawn(two);
  els["doc-ver"].value = "1";
  els["doc-ver"].on.change?.({});
  await tick();
  assert.match(els["doc-big-img"].src, /o1/);
  drawn({ ...two, versions: [{ v: 1, note: "", files: files("o2") }, two.versions[1]] });
  reply("/api/docs", 200, listing(["public"], [P1]));
  await tick();
  assert.match(els["doc-big-img"].src, /o2/);
  pending.splice(0);
  // 버전을 바꾸면 앞 버전의 알림은 남지 않음
  const four = { ...two, id: "z4" }, at4 = (v) => `/api/runs/z4/slides?version=${v}`, slides = (t) => [[B("3", p(t))], [B("0", p(`${t} 둘`))]];
  const pick = async (v) => { els["doc-ver"].value = v; els["doc-ver"].on.change?.({}); await tick(); };
  await open(four, null);
  reply(at4(2), 200, { job: "j1", slides: slides("가"), lost: ["1장 '가' -> '나'"] });
  await tick();
  assert.equal(els["doc-edit-err"].textContent, "고친 글 빠짐: 1장 '가' -> '나'");
  await pick("1");
  assert.equal(els["doc-edit-err"].textContent, "");
  reply(at4(1), 200, { job: "o1", slides: slides("옛") });
  await tick();
  await pick("2");
  assert.equal(els["doc-edit-err"].textContent, "고친 글 빠짐: 1장 '가' -> '나'");
  reply(at4(2), 200, { job: "j1", slides: slides("가") });
  await tick();
  // 저장이 도는 사이 다른 버전을 보면 끝난 저장의 알림이 그 버전 것처럼 붙지 않음. 못 넣은 까닭은 어느 버전인지 붙여서
  const at4url = "/api/runs/z4/slides", err4 = () => els["doc-edit-err"].textContent;
  for (const [code, body, now] of [[200, { ok: true, over: [1] }, "고친 글 빠짐: 1장 '다' -> '라'"], [500, { detail: "안 됨" }, /^버전 2: 1장: .+고친 글 빠짐: 1장 '다' -> '라'$/]]) {
    type(boxes()[0], `긴 글 ${code}`);
    await pick("1");
    reply(at4(1), 200, { job: "o1", slides: slides("옛"), lost: ["1장 '다' -> '라'"] });
    await tick();
    reply(at4url, code, body);
    await tick();
    if (typeof now === "string") assert.equal(err4(), now);
    else assert.match(err4(), now);
    await pick("2");
    reply(at4(2), 200, { job: "j1", slides: slides("가") });
    await tick();
  }
  // 같은 버전에 새 그림이 와서 장 글을 받는 사이 장을 옮기면 다시 받음(앞 답은 버려짐)
  drawn({ ...four, files: files("j2"), versions: [four.versions[0], { v: 2, note: "", files: files("j2") }] });
  reply("/api/docs", 200, listing(["public"], [P1]));
  await tick();
  await page_(1);
  for (let i = 0; i < 2; i++) reply(at4(2), 200, { job: "j2", slides: slides("새") });
  await tick();
  assert.deepEqual(boxes().map(lines), [["새 둘"]]);
  pending.splice(0);
  await open({ ...r, id: "z3" }, null);  // 장 글을 못 받으면 알리고, 다시 받으면 지움
  reply("/api/runs/z3/slides", 503, { detail: "바쁨" });
  await tick();
  assert.match(els["doc-edit-err"].textContent, /불러오지 못했습니다/);
  await page_(0);
  reply("/api/runs/z3/slides", 200, deck);
  await tick();
  assert.equal(els["doc-edit-err"].textContent, "");
  pending.splice(0);
  await open({ ...r, status: "running" }, null);
  assert.deepEqual([boxes().length, pending.filter((q) => q.url.startsWith(url)).length], [0, 0]);
  await open({ ...r, id: "z2", input: { project: "과제1", slides: false } }, null);
  assert.deepEqual([boxes().length, pending.filter((q) => q.url.includes("/slides")).length], [0, 0]);
  pending.splice(0);
});

test("서식 보관함(조각 91): 넣기(여러 개 · 표지 확인 · 끌어 놓기) · 지우기, 형태에 맞는 것만 고르기, 작성 중에 남음, [실행] 때 그 작업으로 복사한 뒤 기존 서식 편집으로 시작", async () => {
  const box = els["tpl-dlg"], pickEl = els["docs-tpl-pick"];
  box.showModal = () => { box.open = true; };
  box.close = () => { box.open = false; };
  const D = { name: "서식과제", run: null, status: null, views: [], ran: false, files: [{ name: "a.txt", kind: "source", grade: "public", size: 1, marks: [] }] };
  const list = (templates, draft) => ({ ...listing(["public"], [{ ...D, draft }]), templates });
  const TPL = [{ name: "보고.pptx", size: 2048 }, { name: "공문.docx", size: 10 }];
  pending.splice(0);
  go("#docs");
  els["scr-docs"].on.show();
  reply("/api/docs", 200, list([]));
  await settle();
  assert.equal(pickEl.hidden, true);  // 넣은 것이 없으면 고르는 칸 없음
  assert.deepEqual(els["tpl-list"].kids.map(text), ["넣은 서식 없음"]);
  els["docs-tpl"].on.click();
  assert.equal(box.open, true);
  els["tpl-add"].on.click();
  assert.deepEqual([els["tpl-file"].clicked, els["tpl-file"].accept], [1, ".docx,.pptx"]);
  els["tpl-file"].files = [{ name: "보고.pptx", size: 2048 }, { name: "공문.docx", size: 10 }, { name: "틀.docx", size: 10 }];
  els["tpl-file"].on.change();
  assert.ok(reply("/api/docs/.tpl/inputs?", 201, {}).url.endsWith("&kind=template&grade=public"));
  await settle();
  asked.length = 0;
  reply("/api/docs/.tpl/inputs?", 409, { detail: { msg: "표지", marks: [{ word: "대외비", part: "", around: "x" }] } });
  await settle();
  assert.equal(asked.length, 1);
  assert.ok(reply("/api/docs/.tpl/inputs?", 201, {}).url.endsWith("&confirm=1"));
  await settle();
  reply("/api/docs/.tpl/inputs?", 409, { detail: "같은 이름의 파일이 이미 있습니다" });
  await settle();
  reply("/api/docs", 200, list(TPL));
  await settle();
  assert.equal(els["tpl-err"].textContent, "틀.docx: 같은 이름의 파일이 이미 있습니다");
  assert.deepEqual(els["tpl-list"].kids.map(text), ["PPTX보고.pptx2.0KB", "DOCX공문.docx10B"]);
  const ev = { dataTransfer: { types: ["Files"], files: [{ name: "새것.pptx", size: 5 }] }, relatedTarget: null, preventDefault() {} };
  els["scr-docs"].on.dragover(ev);
  assert.deepEqual([box.cls.has("drop"), els["docs-form"].cls.has("drop")], [true, false]);
  els["scr-docs"].on.drop(ev);  // 창이 열려 있으면 자료가 아니라 서식으로
  els["scr-docs"].on.drop({ ...ev, dataTransfer: { types: ["Files"], files: [{ name: "b.pptx", size: 5 }] } });  // 넣는 중에 더 놓으면 뒤에 붙음
  reply("/api/docs/.tpl/inputs?name=%EC%83%88%EA%B2%83.pptx", 201, {});
  await settle();
  reply("/api/docs/.tpl/inputs?name=b.pptx", 201, {});
  await settle();
  reply("/api/docs", 200, list(TPL));
  await settle();
  els["tpl-list"].kids[1].kids[3].on.click();
  await settle();
  reply("/api/docs/.tpl/inputs/%EA%B3%B5%EB%AC%B8.docx/delete", 200, { ok: true });
  await settle();
  const old = { request: "", format: "ppt", template: "보고.pptx", grade: "public", pages: "", t: "2026-12-22T06:00:00+00:00" };
  reply("/api/docs", 200, list(TPL, old));
  await settle();
  els["tpl-close"].on.click();
  els["doc-drafts"].kids[1].kids[0].on.click();  // 작성 중을 다시 엶: 고른 서식도
  winOn.hashchange();
  assert.deepEqual([pickEl.hidden, pickEl.kids.map((o) => o.value), pickEl.value], [false, ["", "보고.pptx"], "보고.pptx"]);
  pick("dc-format", "doc");
  assert.deepEqual([pickEl.kids.map((o) => o.value), pickEl.value], [["", "공문.docx"], ""]);  // 형태에 맞는 것만
  pick("dc-format", "ppt");
  assert.equal(pickEl.value, "보고.pptx");
  start();
  const bad = reply("/api/docs/%EC%84%9C%EC%8B%9D%EA%B3%BC%EC%A0%9C/template", 404, { detail: "없는 서식입니다" });
  assert.deepEqual(JSON.parse(bad.opt.body), { name: "보고.pptx" });
  await settle();
  assert.deepEqual([els["docs-start-err"].textContent, els["docs-start"].disabled], ["없는 서식입니다", false]);  // 서식 없이 시작하지 않음
  const copy = { name: "보고.pptx", kind: "template", grade: "public", size: 2048, shelf: true };
  const again = list(TPL, old);
  again.projects[0].files.push(copy);
  reply("/api/docs", 200, again);
  await settle();
  assert.equal(els["doc-files"].kids.length, 1);  // 복사한 서식은 칩이 아니라 고르는 칸이 보임
  pickEl.value = "";
  pickEl.on.change();
  start();  // '없음'으로 바꾸면 앞서 복사한 것을 뺀 뒤 새로 작성
  assert.deepEqual(JSON.parse(reply("/api/docs/%EC%84%9C%EC%8B%9D%EA%B3%BC%EC%A0%9C/template", 200, {}).opt.body), { name: "" });
  await settle();
  assert.equal(JSON.parse(reply("/api/runs", 409, { detail: "자리 없음" }).opt.body).input.mode, "새로 작성");
  await settle();
  reply("/api/docs", 200, list(TPL, old));
  await settle();
  pickEl.value = "보고.pptx";
  pickEl.on.change();
  start();
  pick("dc-format", "doc");  // 기다리는 동안 바꿔도 누른 때 값으로
  reply("/api/docs/%EC%84%9C%EC%8B%9D%EA%B3%BC%EC%A0%9C/template", 200, copy);
  await settle();
  const sent = JSON.parse(reply("/api/runs", 202, { id: "r91" }).opt.body).input;
  assert.equal(sent.slides, true);
  assert.deepEqual([sent.mode, sent.template], ["기존 서식 편집", undefined]);
  await settle();
  assert.equal(pickEl.value, "");  // 다음 작성창은 없음
  box.open = true;
  go("#chat");
  assert.equal(box.open, false);  // 화면이 바뀌면 닫힘(열린 채면 다른 화면을 못 누름)
  pending.splice(0);
});
