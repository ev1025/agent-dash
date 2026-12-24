// static/runs.js 시험: node --test tests/runs.test.mjs (node 22 이상). 가짜 DOM · 가짜 fetch로 승인 상자 · 버튼 · 요청 본문을 본다
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class El {  // runs.js · jobs.js가 쓰는 만큼만
  constructor() {
    this.kids = [];
    this.on = {};
    this.open = true;  // 펼쳐진 칸
    this.dataset = {};
  }
  focus() { document.activeElement = this; }
  scrollTo(x, y) { this.scrollTop = y; }
  get parentElement() { return this.parent; }
  get children() { return this.kids; }
  addEventListener(name, fn) { this.on[name] = fn; }
  detach() {  // 옮기기: 앞 부모에서 뺀다(실제 DOM처럼)
    const i = this.parent?.kids.indexOf(this) ?? -1;
    if (i >= 0) this.parent.kids.splice(i, 1);
    this.parent = null;
    this.detached = (this.detached || 0) + 1;  // 문서에서 떼인 횟수(초점 · 스크롤을 잃는 때)
  }
  insert(at, kids) {
    for (const k of kids) {
      if (k instanceof El) k.detach();
      k.parent = this;
      this.kids.splice(at(), 0, k);
    }
  }
  append(...kids) { this.insert(() => this.kids.length, kids); }
  before(...kids) { this.parent.insert(() => this.parent.kids.indexOf(this), kids); }
  after(...kids) {
    let n = 0;
    this.parent.insert(() => this.parent.kids.indexOf(this) + 1 + n++, kids);
  }
  replaceWith(k) {
    const p = this.parent, i = p.kids.indexOf(this);
    this.detach();
    p.insert(() => i, [k]);
  }
  contains(k) {
    for (let x = k; x; x = x.parent) if (x === this) return true;
    return false;
  }
  replaceChildren(...kids) {
    for (const k of [...this.kids]) if (k instanceof El) k.detach();
    this.kids = [];
    this.append(...kids);
  }
  remove() { this.detach(); }
  removeAttribute() {}
  get childElementCount() { return this.kids.length; }
  get firstElementChild() { return this.kids[0]; }
}

const els = {}, pending = [], fired = [];
const connected = (n) => { for (let x = n; x; x = x.parent) if (x === els.flows) return true; return false; };  // 흐름 칸 안(문서에 붙음)
globalThis.document = {
  getElementById: (id) => (els[id] ??= new El()),
  createElement: () => new El(),
  createElementNS: () => Object.assign(new El(), { href: { baseVal: "" }, classList: { add() {} } }),  // 아이콘(<svg> · <use>)
  createTextNode: (text) => ({ text }),
  visibilityState: "visible",
  addEventListener() {},
  dispatchEvent: (ev) => fired.push(ev),
};
globalThis.matchMedia = () => ({ matches: true, addEventListener() {} });
document.getElementById("flows").append(document.getElementById("run-list"));  // index.html: 목록은 aside#flows, 상세는 .dwork 안(여기서는 한곳에 붙임)
els.flows.append(document.getElementById("run-view"));
globalThis.setInterval = () => 0;  // 15초 목록 타이머는 돌리지 않는다
globalThis.setTimeout = () => 0;   // 다시 조회는 시험이 고르기로 부른다
globalThis.confirm = () => true;
// 확인창(jobs.js ask, 조각 72): 가짜 창은 열리면 globalThis.confirm("제목 본문")으로 바로 답하고 닫힌다(답은 다음 마이크로태스크)
{
  const get = document.getElementById, txt = (id) => get(id).textContent || "";
  const box = { open: false, returnValue: "", onclose: null, showModal() {
    box.returnValue = globalThis.confirm(`${txt("ask-title")} ${txt("ask-body")}`.trim()) ? "ok" : "";
    queueMicrotask(() => box.onclose?.());
  } };
  document.getElementById = (id) => (id === "ask" ? box : get(id));  // 시험이 요소 표를 비워도 같은 창
}
globalThis.location = { hash: "" };  // 카드 머리는 주소를 바꾼다(페이지)
globalThis.fetch = (url, opt) => new Promise((resolve) => pending.push({ url, opt, resolve }));
// runs.js는 같은 출처 주소 "/static/jobs.js"를 불러온다: 그 자리만 파일 주소로 바꿔 불러온다(가짜를 놓은 뒤에)
const jobsUrl = new URL("../static/jobs.js", import.meta.url).href;
const src = readFileSync(new URL("../static/runs.js", import.meta.url), "utf8");
const mdUrl = new URL("../static/md.js", import.meta.url).href;
const mod = await import("data:text/javascript," + encodeURIComponent(src.replace('"/static/jobs.js"', JSON.stringify(jobsUrl))
  .replace('"/static/model.js"', JSON.stringify(new URL("../static/model.js", import.meta.url).href))
  .replace('"/static/md.js"', JSON.stringify(mdUrl))));

const settle = () => new Promise((r) => setImmediate(r));
const { patchRun, withChosen, nextPick } = await import(jobsUrl);  // 실행 목록 도우미(판정 칸 · 흐름 칸이 같이 씀)
function reply(url, body) {  // 그 주소로 온 가장 이른 요청에 200으로 답한다
  const i = pending.findIndex((p) => p.url === url);
  assert.ok(i >= 0, `${url} 요청이 없음: ${pending.map((p) => p.url).join(" ")}`);
  pending.splice(i, 1)[0].resolve({ status: 200, ok: true, json: async () => body });
}
const flow = { name: "f", label: "가짜 흐름", group: "AI", steps: [["guide", "가이드"], ["approve", "승인 대기"]],
  max_attempts: 3, claude_max: 10, fields: {} };
const run = { id: "r1", flow: "f", label: "가짜 흐름", reason: null, node: "approve", attempt: 1, claude_calls: 1,
  resumable: false, session: null, created: null, ended: null, session_name: null, input: {}, ask: null };
const rowText = (b) => typeof b === "string" ? b : [b.textContent, ...b.kids.map(rowText)].filter(Boolean).join(" · ");
const cards = () => els["run-list"].kids.filter((c) => c.dataset.id);  // 묶음 이름 줄 · 더 보기 빼고
const head = (c) => c.className?.startsWith("lsec") ? `${c.kids[0].kids[1].textContent}(${c.kids[0].kids[2].textContent})` : null;  // 접는 묶음 머리: 이름(개수)
const groups = () => els["run-list"].kids.map(head).filter(Boolean);
const shown = () => ["run-ask", "run-cancel", "run-continue"].map((id) => !els[id].hidden);
async function open(status, more = {}) {  // 실행 고르기 -> 조회 -> 그 답
  mod.choose("r1");  // 줄 누르기는 아래 '실행 목록' 시험
  reply("/api/runs/r1?after=0", { run: { ...run, status, ...more }, events: [], more: false });
  await settle();
}

test("승인 대기: 승인 상자 · 취소가 보이고 승인 내용은 글자 그대로, 거부는 의견과 함께 보낸다", async () => {
  reply("/api/workflows", { flows: [flow], runs: [{ ...run, status: "waiting" }], engine: "ok", broken: [] });
  await settle();
  await open("waiting", { ask: { guide: "<b>굵게</b>" } });
  assert.deepEqual(shown(), [true, false, false]);  // 기다릴 때는 취소가 없음(조각 71)
  assert.ok(els["run-ask-body"].textContent.includes('"guide": "<b>굵게</b>"'), els["run-ask-body"].textContent);
  document.getElementById("run-feedback").value = "더 밝게";  // 누를 때 처음 찾는 요소
  els["run-reject"].on.click();
  const req = pending.find((p) => p.url === "/api/runs/r1/resume");
  assert.equal(req?.opt.method, "POST");
  assert.deepEqual(JSON.parse(req.opt.body), { action: "reject", feedback: "더 밝게" });
  await open("running");
  assert.deepEqual(shown(), [false, true, false]);  // 도는 중은 상태 줄의 [작업 취소]
  els["run-cancel"].on.click();
  await settle();
  assert.equal(pending.find((p) => p.url === "/api/runs/r1/cancel")?.opt.method, "POST");
});

test("완성한 문서(조각 71): 승인 없이 수정 요청 칸만, 고른 버전과 함께 보낸다. 검사 결과는 만든 파일이 없을 때만", async () => {
  const docs = { flow: "public_docs", node: "final_gate", input: { project: "과제 1", slides: true } };
  await open("done", { ...docs, reopen: true });
  assert.deepEqual([shown(), els["run-approve"].hidden], [[true, false, false], true]);
  for (const [more, body] of [[{ picked: 1 }, { action: "redesign", feedback: "표를 크게", version: 1 }],
    [{ input: { ...docs.input, slides: false } }, { action: "reject", feedback: "표를 크게" }]]) {
    await open("done", { ...docs, reopen: true, ...more });
    pending.splice(0, pending.length);
    els["run-feedback"].value = "표를 크게";
    els["run-reject"].on.click();
    assert.deepEqual(JSON.parse(pending.find((p) => p.url === "/api/runs/r1/resume").opt.body), body);
  }
  await open("done", { ...docs, reopen: false });
  assert.deepEqual(shown(), [false, false, false], "나중 작업이 있으면 요청 칸도 없음");
  const gate = { md: "- 표가 넘침\n- 남은 [확인 필요] 2곳", verdict: "검수 통과 못 함", files: [{ job: "j", path: "a.pptx", size: 1 }] };
  const warn = () => [els["run-ask-warn"].hidden, els["run-ask-warn"].kids.map((k) => k.textContent)];
  await open("waiting", { ...docs, ask: gate });
  assert.deepEqual(warn(), [true, []], "만든 파일이 있으면 검사 결과를 보이지 않음");
  assert.equal(els["run-ask-body"].hidden, true, "검사 결과가 JSON으로 새지 않음");
  await open("waiting", { ...docs, ask: { ...gate, files: [] } });
  assert.deepEqual(warn(), [false, [gate.md]], "만들지 못하면 까닭");
  await open("waiting", { ...docs, node: "draft_gate", again: true, ask: {} });
  assert.deepEqual([shown(), els["run-cancel-t"].textContent], [[true, true, false], "수정 취소"], "완성본으로 돌아갈 길");
});

test("학습 큐 · GPU 0을 기다리는 실행: 머리글에 '대기: 이유'(목록에는 없음), 대기가 끝나면 지운다", async () => {
  const list = async (wait) => {
    mod.refresh();
    reply("/api/workflows", { flows: [flow], runs: [{ ...run, status: "running", wait }], engine: "ok", broken: [] });
    await settle();
    return rowText(cards()[0]);
  };
  assert.ok(!(await list("학습 큐가 학습 중")).includes("대기"));
  await open("running", { wait: "학습 큐가 학습 중" });
  assert.ok(els["run-head"].textContent.includes("대기: 학습 큐가 학습 중"), els["run-head"].textContent);
  await open("running", { wait: null });
  assert.ok(!els["run-head"].textContent.includes("대기"), els["run-head"].textContent);
});

test("이어 갈 수 있는 실패: [이어 하기] · [취소](조각 11: 프로젝트 잠금 풀기)가 보이고, 이어 갈 수 없는 실패는 버튼이 없다", async () => {
  await open("failed", { resumable: true, reason: "단계 오류: x" });
  assert.deepEqual(shown(), [false, true, true]);
  await open("failed", { reason: "시도 3번을 다 썼습니다(마지막: 거부)" });
  assert.deepEqual(shown(), [false, false, false]);
});

test("[프로젝트 삭제]: 도는 중이 아닌 공공문서 실행에 보이고, 누르면 확인 뒤 그 프로젝트 지우기 · 고른 실행 풀기 · docsremoved", async () => {
  const docs = { flow: "public_docs", input: { project: "과제 1" } };
  for (const [status, more, hidden] of [["done", {}, false], ["cancelled", {}, false], ["failed", {}, false],
    ["failed", { resumable: true }, false], ["waiting", {}, false], ["running", {}, true], ["stopping", {}, true]]) {
    await open(status, { ...docs, ...more });
    assert.equal(els["run-delete"].hidden, hidden, `${status} ${JSON.stringify(more)}`);
  }
  await open("done", {});
  assert.equal(els["run-delete"].hidden, true, "다른 흐름은 없음");
  await open("done", docs);
  pending.splice(0, pending.length);
  fired.length = 0;
  els["run-delete"].on.click();
  await settle();
  const req = pending.find((x) => x.url === "/api/docs/%EA%B3%BC%EC%A0%9C%201/delete");
  assert.equal(req?.opt.method, "POST");
  reply(req.url, { ok: true });
  await settle();
  assert.equal(els["run-view"].hidden, true, "지운 실행은 풀린다");
  assert.equal(location.hash, "#docs", "지우면 목록 페이지로");
  assert.deepEqual(fired.filter((e) => e.type === "docsremoved").map((e) => e.detail), ["과제 1"]);
  pending.splice(0, pending.length);
});

test("승인 내용의 files · warn · note(조각 11): 파일은 받기 고리로, 나머지 칸만 JSON", async () => {
  await open("waiting", { ask: { attempt: 2, max: 3, extra: 1, note: "의견에 표지 낱말이 있어 보내지 않았습니다",
    md: "# 제목 <img src=x onerror=alert(1)>\n\n- **굵게**", warn: [{ word: "대외비", part: "toc.md:3", around: "<b>앞뒤</b>" }, null],
    files: [{ job: "j 1", path: "과제/결과 1.docx", size: 2048 }, { job: 3, path: "x" }, "y"] } });
  assert.deepEqual(JSON.parse(els["run-ask-body"].textContent), { extra: 1 });  // 반복 a/max는 머리줄에(조각 22)
  assert.equal(els["run-ask-body"].hidden, false);
  const warn = els["run-ask-warn"].kids.map((k) => k.textContent);
  assert.deepEqual(warn, ["의견에 표지 낱말이 있어 보내지 않았습니다", "표지 낱말 '대외비' · toc.md:3 · …<b>앞뒤</b>…"]);
  assert.equal(els["run-ask-warn"].hidden, false);
  const links = els["run-ask-files"].kids;
  assert.deepEqual(links.map((a) => [a.textContent, a.href]),
    [["과제/결과 1.docx · 2.0KB", "/api/jobs/j%201/files/%EA%B3%BC%EC%A0%9C/%EA%B2%B0%EA%B3%BC%201.docx"]]);
  await open("waiting", { ask: { attempt: 1, max: 3, md: "# 목차" } });  // 남는 칸이 없으면 JSON 칸을 숨긴다
  assert.equal(els["run-ask-body"].hidden, true);
  await open("waiting", { ask: ["목록 꼴"] });  // 객체가 아닌 승인 내용은 지금처럼 JSON 그대로
  assert.equal(els["run-ask-body"].textContent, JSON.stringify(["목록 꼴"], null, 2));
  assert.equal(els["run-ask-warn"].hidden, true);
  assert.equal(els["run-ask-files"].kids.length, 0);
});

test("왼쪽 목록(조각 49): 승인 대기 · 멈춤 · 도는 중 · 완료 묶음(조각 68: 접는 머리 · 색), 줄 = 이름 · 형태 · 시각 · 단계 막대, 누르면 그 작업 주소, 고른 줄 표시는 다시 받아도 그대로", async () => {
  const at = (id, status, more = {}) => ({ ...run, id, status, created: "2026-12-13T02:10:00Z", ...more });
  const runs = [at("g1", "done"), at("g2", "running", { node: "guide" }), at("g3", "failed", { resumable: true, node: "guide" }),
    at("g4", "waiting", { project: "과제", slides: true }), at("g5", "failed", { node: "guide", slides: false })];
  mod.route("");
  mod.refresh();
  reply("/api/workflows", { flows: [flow], runs, engine: "ok", broken: [] });
  await settle();
  assert.deepEqual(els["run-list"].kids.map((c) => c.dataset.id || head(c)),
    ["승인 대기(1)", "g4", "멈춤(1)", "g3", "실행중(1)", "g2", "완료(2)", "g1", "g5"]);
  const lsec = els["run-list"].kids.filter(head), done = lsec[3].kids[0];
  assert.deepEqual([lsec.map((c) => c.className), done.ariaExpanded], [["lsec wait", "lsec stop", "lsec run", "lsec done"], "true"]);
  done.on.click();  // 완료 접기: 그 묶음 줄만 숨김
  assert.deepEqual([done.ariaExpanded, cards().map((c) => Boolean(c.hidden))], ["false", [false, false, false, true, true]]);
  done.on.click();
  assert.deepEqual([done.ariaExpanded, cards().map((c) => Boolean(c.hidden))], ["true", [false, false, false, false, false]]);
  const row = (i) => {
    const [b, meta] = cards()[i].kids[0].kids, said = (k) => k.className?.startsWith("rc-s"), words = meta.kids.slice(0, -1);  // 상태 글은 막대 바로 왼쪽(조각 104)
    return [b.textContent, words.filter((k) => !said(k)).map((k) => k.textContent).filter((t) => !/:10/.test(t)), words.filter(said).map((k) => [k.className, k.textContent]),
      meta.kids.at(-1).kids.map((i) => i.className)];
  };
  // 묶음 이름이 말하지 않는 상태(실패 등)만 글로. 가짜 DOM: 빈 class는 넣지 않음
  assert.deepEqual([0, 1, 2, 3, 4].map(row), [["과제", ["PPT"], [], ["d", "w"]], ["가짜 흐름", [], [["rc-s bad", "실패"]], ["f", undefined]],
    ["가짜 흐름", [], [], ["n", undefined]], ["가짜 흐름", [], [], ["d", "d"]], ["가짜 흐름", ["DOCX"], [["rc-s bad", "실패"]], ["f", undefined]]]);
  cards()[0].kids[0].on.click();  // 고르기는 주소를 받은 화면 틀(shell.js)이 route로
  assert.equal(location.hash, "#docs/g4");
  mod.route("g4");
  assert.ok(pending.some((p) => p.url === "/api/runs/g4?after=0"));
  const on = () => cards().filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id);
  assert.deepEqual([on(), els["run-view"].hidden], [["g4"], false]);
  cards()[2].kids[0].focus();
  mod.refresh();
  reply("/api/workflows", { flows: [flow], runs: runs.map((r) => ({ ...r, attempt: 2 })), engine: "ok", broken: [] });
  await settle();
  assert.deepEqual([on(), document.activeElement], [["g4"], cards()[2].kids[0]]);  // 다시 그려도 고른 줄 · 초점 그대로
  pending.splice(0);
});

test("고른 작업의 머리 · 단계 탭(조각 49): 이름 · 형태(등급 없음, 조각 68), 지난 단계는 승인 · 지금 단계는 상태 · 앞 단계는 번호만, 지나왔거나 지금인 탭만 data-on. 묶은 탭 상태는 지금 노드. 끝나면 모두 승인", async () => {
  pending.splice(0);
  const tf = { ...flow, name: "t", steps: [["a", "가"], ["a_ok", "가 승인"], ["b", "나"], ["c", "다"]], track: [["요약", ["a", "a_ok"]], ["초안", ["b"]], ["디자인", ["c"]]] };
  const r = { ...run, id: "t1", flow: "t", status: "running", node: "b", input: { project: "과제", slides: true, grade: "internal" } };
  mod.refresh();
  reply("/api/workflows", { flows: [tf], runs: [r], engine: "ok", broken: [] });
  await settle();
  const step = (seq, node, state) => ({ seq, kind: "step", data: { node, state, attempt: 1 } });
  const draw = async (more, events) => {
    mod.choose("t1");
    reply("/api/runs/t1?after=0", { run: { ...r, ...more }, events, more: false });
    await settle();
    return els["run-steps"].kids.map((x) => [x.dataset.node, x.className ?? "", x.dataset.on, ...x.kids.map((k) => k.textContent ?? "")]);
  };
  const past = [step(1, "a", "done"), step(2, "a_ok", "done")];
  assert.deepEqual(await draw({}, [...past, step(3, "b", "start")]),
    [["a a_ok", "d", "1", "", "요약", "승인"], ["b", "now", "1", "2", "초안", "실행중"], ["c", "", "", "3", "디자인", ""]]);
  assert.deepEqual([els["run-name"].textContent, els["run-tags"].kids.map((k) => k.textContent), els["run-steps"].dataset.st], ["과제", ["PPT"], "info"]);
  assert.deepEqual((await draw({ status: "waiting", node: "a_ok" }, [step(1, "a", "done"), step(2, "a_ok", "start")])).map((x) => [x[1], x[2], x.at(-1)]),
    [["now", "1", "승인 대기"], ["", "", ""], ["", "", ""]]);
  assert.deepEqual((await draw({ status: "failed", node: "b", reason: "까닭" }, [...past, step(3, "b", "start")])).map((x) => [x[1], x.at(-1)]),
    [["d", "승인"], ["error", "실패"], ["", ""]]);
  assert.deepEqual([els["run-head"].textContent, els["run-head"].className], ["까닭", "rinfo bad"]);
  assert.ok((await draw({ status: "done", node: "c" }, past)).every((x) => x[1] === "d" && x[2] === "1" && x.at(-1) === "승인"));
  pending.splice(0);
});

test("승인 줄(조각 49): 단계마다 승인 이름 · 다시 요청 · 승인 단추 글, 다른 작업을 고르면 적던 글을 비움, 공공문서 산출물 고리는 숨김", async () => {
  const labels = async (node, more = {}) => {
    await open("waiting", { flow: "public_docs", node, ask: { md: "# 글", files: [{ job: "j", path: "a.docx", size: 1 }] }, ...more });
    return ["run-gate", "run-reject", "run-approve"].map((id) => els[id].textContent);
  };
  assert.deepEqual(await labels("toc_gate"), ["요청 사항", "수정 요청", "승인하고 초안 만들기"]);
  assert.deepEqual(await labels("draft_gate"), ["요청 사항", "수정 요청", "승인하고 디자인"]);
  assert.deepEqual(await labels("final_gate"), ["요청 사항", "수정 요청", "승인하고 완료"]);
  assert.equal(els["run-ask-files"].hidden, true);
  assert.deepEqual(await labels("approve", { flow: "f" }), ["승인", "거부", "승인"]);
  els["run-feedback"].value = "적던 글";
  mod.choose("r1");
  assert.equal(els["run-feedback"].value, "");
  pending.splice(0);
});

test("샘플 확인 멈춤(조각 15 · 16 · 18): JSON 대신 Yolo Detect 조건 · 판정 칸 고리, 의견 · 승인 · 거부는 보이고 승인 몸에 장별 판정이 없다. 갤러리는 고리만", async () => {
  const ask = { kind: "sample", job: "j1", batch: "b1", count: 50, candidates: [{ name: "n0001_v000", job: "j1" }], drops: [] };
  await open("waiting", { ask });
  const link = els["run-ask-files"].kids;
  assert.deepEqual(link.map((a) => [a.textContent, a.hash]), [["Yolo Detect", "#design/detect/cond"]]);
  assert.equal(els["run-ask-body"].hidden, true);
  assert.deepEqual(["run-feedback", "run-approve", "run-reject"].map((id) => els[id].hidden), [false, false, false]);
  document.getElementById("run-feedback").value = "좋음";
  els["run-approve"].on.click();
  const req = pending.filter((p) => p.url === "/api/runs/r1/resume").pop();
  assert.deepEqual(JSON.parse(req.opt.body), { action: "approve", feedback: "좋음" });
  await open("waiting", { ask: { ...ask, kind: "gallery" } });  // 갤러리 판정은 장마다라 단추를 숨긴다(지금 그대로)
  assert.deepEqual(["run-feedback", "run-approve", "run-reject", "run-ask-body"].map((id) => els[id].hidden), [true, true, true, true]);
  assert.deepEqual(els["run-ask-files"].kids.map((a) => a.hash), ["#design/detect/judge"]);
  await open("waiting", { ask: { guide: "x" } });  // 다른 멈춤은 JSON
  assert.deepEqual(["run-feedback", "run-approve", "run-ask-body"].map((id) => els[id].hidden), [false, false, false]);
});

test("다시 요청 단추 하나(조각 27 · 41 · 49): 승인 칸이 rebuild를 받으면 rebuild, redesign을 받으면 redesign, 아니면 reject로 의견과 함께. hold가 있으면 [승인] 자리가 [고친 초안 반영](안내 글 없음)", async () => {
  const again = async (ask, feedback) => {
    await open("waiting", { ask });
    document.getElementById("run-feedback").value = feedback;
    els["run-reject"].on.click();
    return JSON.parse(pending.filter((p) => p.url === "/api/runs/r1/resume").pop().opt.body);
  };
  assert.deepEqual(await again({ md: "# 결과" }, "더 짧게"), { action: "reject", feedback: "더 짧게" });
  assert.deepEqual(await again({ md: "# 결과", actions: ["redesign"] }, "표를 카드로"), { action: "redesign", feedback: "표를 카드로" });
  assert.equal(els["run-approve"].hidden, false);
  const hold = "고친 초안을 먼저 반영하세요";
  assert.deepEqual(await again({ md: "# 결과", actions: ["redesign", "rebuild"], hold }, ""), { action: "rebuild", feedback: "" });
  assert.deepEqual([els["run-approve"].hidden, els["run-approve"].textContent, els["run-ask-warn"].hidden], [false, "고친 초안 반영", true]);
  await open("waiting", { ask: { hold, actions: ["rebuild"] }, versions: [{ v: 1 }, { v: 2 }], picked: 1 });
  els["run-approve"].on.click();
  assert.deepEqual(JSON.parse(pending.filter((p) => p.url === "/api/runs/r1/resume").pop().opt.body), { action: "rebuild", feedback: "" }, "늘 지금 글로");
  assert.ok(!els["run-ask-body"].textContent.includes("hold"));  // 보인 칸은 JSON에 다시 쓰지 않는다
  await open("running", {});
  assert.equal(els["run-approve"].hidden, false);
  pending.splice(0);
});

test("직접 고치기(조각 41): 답을 보내기 전에 docs.js가 고친 글을 저장(docsflush), 저장하지 못하면 보내지 않음 · 진행 기록의 rebuild는 그 이름", async () => {
  const text = (n) => typeof n.text === "string" ? n.text : (n.textContent ?? "") + n.kids.map(text).join("");
  let saved = false;
  const plain = document.dispatchEvent;
  document.dispatchEvent = (ev) => {  // docs.js 대신: 글 칸이 있으면 저장 약속을 넣는다
    fired.push(ev);
    if (ev.type === "docsflush") ev.detail.push(Promise.resolve(saved));
  };
  await open("waiting", { flow: "public_docs", node: "toc_gate", ask: { md: "# 목차" } });
  pending.splice(0);
  els["run-approve"].on.click();
  await settle();
  assert.ok(!pending.some((p) => p.url.endsWith("/resume")), "저장하지 못하면 보내지 않음");
  assert.ok(els["flows-err"].textContent.includes("저장하지 못해"));
  saved = true;
  els["run-approve"].on.click();
  await settle();
  const req = pending.filter((p) => p.url === "/api/runs/r1/resume").pop();
  assert.deepEqual(JSON.parse(req.opt.body), { action: "approve", feedback: "" });
  document.dispatchEvent = plain;
  pending.splice(0);
  mod.choose("r1");
  reply("/api/runs/r1?after=0", { run: { ...run, status: "waiting", ask: { md: "# 결과" } }, more: false,
    events: [{ seq: 1, kind: "answer", data: { action: "rebuild" } }, { seq: 2, kind: "answer", data: { action: "redesign" } }] });
  await settle();
  const log = text(els["run-log"]);
  assert.ok(log.includes("수정 요청(고친 초안)") && log.includes("수정 요청수정 요청") === false, log);
});

test("실행 목록 줄(jobs.js: 판정 칸 · 흐름 칸이 같이 씀): 고른 실행의 새 상태 · 단계 · 반복 · 대기를 그 줄에만, 바뀐 게 없거나 목록에 없으면 같은 목록", () => {
  const a = { id: "a", status: "running", node: "sample", wait: null, created: "2026-12-14T01:00:00Z", label: "YOLO 합성" };
  const b = { id: "b", status: "done", node: "record", wait: null, created: "2026-12-13T01:00:00Z" };
  const list = [a, b];
  const got = patchRun(list, { ...a, status: "waiting", node: "sample_gate", ask: { kind: "sample" }, input: { count: 50 } });
  assert.deepEqual(got, [{ ...a, status: "waiting", node: "sample_gate" }, b]);
  assert.equal(got[1], b);  // 다른 줄은 그대로
  assert.deepEqual(list, [a, b]);  // 원래 목록은 그대로
  assert.equal(patchRun(list, { ...a, wait: "학습 큐가 학습 중" })[0].wait, "학습 큐가 학습 중");
  assert.equal(patchRun(list, { ...a, ask: null, jobs: { batch: "x" } }), list);  // 줄 칸이 같으면 다시 그리지 않음
  assert.equal(patchRun(list, { id: "c", status: "running", node: "batch", wait: null }), list);
  assert.equal(patchRun(list, { ...a, attempt: 2 })[0].attempt, 2);  // 흐름 칸 줄의 반복 n/3
});

test("막 시작한 실행(jobs.js): 시작 전에 요청한 10초 목록이 늦게 와도 고른 실행을 바꾸지 않고, 도는 · 판정 대기 실행은 목록에 없어도 줄로 넣는다", () => {
  const a = { id: "a", status: "waiting", node: "gallery", wait: null, created: "2026-12-13T01:00:00Z" };
  const b = { id: "b", status: "done", node: "record", wait: null, created: "2026-12-12T01:00:00Z" };
  const n = { id: "n", status: "running", node: "batch", wait: null, created: "2026-12-14T01:00:00Z", ask: null, input: { count: 50 }, jobs: {} };
  const list = [a, b];
  // withChosen: 고른 실행 조회가 받은 것 -> 목록에 없고 아직 살아 있으면(도는 중 · 판정 대기) 맨 앞에
  assert.deepEqual(withChosen(list, n).map((r) => r.id), ["n", "a", "b"]);
  assert.equal(withChosen(list, a), list);  // 이미 있으면 같은 목록
  assert.equal(withChosen(list, null), list);
  assert.equal(withChosen(list, { ...n, status: "done" }), list);  // 끝난 옛 실행은 되살리지 않음(목록에서 빠진 것)
  assert.deepEqual(withChosen(list, { ...n, status: "waiting" }).map((r) => r.id), ["n", "a", "b"]);
  // nextPick: 고를 실행
  assert.equal(nextPick(list, "a", false), "a");  // 목록에 있으면 그대로
  assert.equal(nextPick(list, "n", true), "n");  // 고르기 전에 요청한 목록(늦게 옴)에 없으면 그대로
  assert.equal(nextPick(list, "n", false), "a");  // 고른 뒤 요청한 목록에도 없으면 판정 대기 실행
  assert.equal(nextPick([b], "n", false), "b");  // 판정 대기가 없으면 맨 앞
  assert.equal(nextPick([], "n", false), null);
  assert.equal(nextPick(list, null, true), "a");  // 고른 게 없으면 늘 고름
});

test("흐름 칸 목록: 고른 실행 조회가 받은 상태 · 반복을 15초 목록을 기다리지 않고 그 줄에, 막 시작한 실행 줄도 바로", async () => {
  pending.splice(0, pending.length);  // 앞 시험이 남긴 답 없는 요청(가장 이른 요청에 답하므로)
  const q1 = { ...run, id: "q1", status: "running", attempt: 1 };
  mod.choose("q1");
  reply("/api/runs/q1?after=0", { run: q1, events: [], more: false });
  await settle();
  mod.refresh();
  reply("/api/workflows", { flows: [flow], runs: [q1], engine: "ok", broken: [] });
  await settle();
  mod.choose("q1");  // 다음 조회(1초 타이머 대신)
  reply("/api/runs/q1?after=0", { run: { ...q1, status: "waiting", attempt: 2 }, events: [], more: false });
  await settle();
  const row = els["run-list"].kids.find((b) => b.dataset.id === "q1");
  assert.deepEqual([groups(), rowText(row).includes("실패")], [["승인 대기(1)"], false]);
  mod.choose("q2");  // [시작]이 막 만든 실행(목록에 아직 없음)
  reply("/api/runs/q2?after=0", { run: { ...run, id: "q2", status: "running" }, events: [], more: false });
  await settle();
  assert.deepEqual(cards().map((b) => b.dataset.id), ["q1", "q2"]);
  assert.deepEqual(cards().filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id), ["q2"]);
  mod.refresh();  // 고른 뒤 요청한 목록에도 막 시작한 q2가 아직 없을 수 있다: 조회가 받은 q2 줄 · 합계는 남긴다
  reply("/api/workflows", { flows: [flow], runs: [{ ...q1, status: "waiting", attempt: 2 }], engine: "ok", broken: [] });
  await settle();
  assert.deepEqual(cards().map((b) => b.dataset.id), ["q1", "q2"], "목록이 조회가 받은 q2를 지움");
});

test("흐름 화면(그 흐름만)에서 막 시작: 시작 전에 요청한 목록이 늦게 와도 고른 실행을 바꾸지 않고, 고른 실행이 목록에 없어도 다른 실행을 저절로 고르지 않는다(페이지)", async () => {
  pending.splice(0, pending.length);  // 앞 시험이 남긴 답 없는 요청(가장 이른 요청에 답하므로)
  mod.scope("f");
  mod.refresh();  // 시작 전에 나간 15초 목록
  mod.choose("q3");
  reply("/api/workflows", { flows: [flow], runs: [{ ...run, id: "q1", status: "waiting" }], engine: "ok", broken: [] });  // q3가 없는 옛 목록이 q3 조회 답보다 먼저 옴
  await settle();
  assert.ok(!pending.some((p) => p.url === "/api/runs/q1?after=0"), "그 흐름의 다른 실행으로 바뀜");
  reply("/api/runs/q3?after=0", { run: { ...run, id: "q3", status: "running" }, events: [], more: false });
  await settle();
  assert.deepEqual(cards().filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id), ["q3"]);
  assert.ok(cards().some((c) => c.dataset.id === "q3"));
  mod.refresh();  // q3가 든 새 목록: 고른 q3를 다시 고르지 않는다(다시 고르면 기록을 비우고 처음부터 다시 조회)
  reply("/api/workflows", { flows: [flow], runs: [{ ...run, id: "q3", status: "running" }, { ...run, id: "q1", status: "waiting", attempt: 2 }], engine: "ok", broken: [] });
  await settle();
  assert.ok(!pending.some((p) => p.url === "/api/runs/q3?after=0"), "고른 q3를 다시 고름");
  mod.choose("q3");  // 끝난 실행 조회는 목록을 다시 받는다: 그 목록(고른 뒤 요청)에 없어도 승인 대기 실행으로 옮기지 않는다
  reply("/api/runs/q3?after=0", { run: { ...run, id: "q3", status: "cancelled" }, events: [], more: false });
  await settle();
  reply("/api/workflows", { flows: [flow], runs: [{ ...run, id: "q1", status: "waiting" }], engine: "ok", broken: [] });
  await settle();
  assert.ok(!pending.some((p) => p.url === "/api/runs/q1?after=0"), "다른 실행을 저절로 고름");
  pending.splice(0, pending.length);
  mod.scope(null);
});

test("고른 실행을 그리면 rundrawn 사건(조각 17: 공공문서 결과 보기가 받는다), detail은 받은 실행 그대로", async () => {
  fired.length = 0;
  await open("waiting", { input: { project: "과제1" } });
  const ev = fired.filter((e) => e.type === "rundrawn").at(-1);
  assert.equal(ev?.detail.id, "r1");
  assert.deepEqual(ev.detail.input, { project: "과제1" });
});

test("페이지(조각 49): 고르지 않으면 목록(list, PC는 오른쪽에 작성창)이고 작업을 저절로 고르지 않음, route(id)는 그 작업(run), route('')는 풀기. 보이는 줄 밖 실행을 고르면 그 줄까지 그린다", async () => {
  pending.splice(0);
  const docsFlow = { ...flow, name: "public_docs", label: "공공문서" };
  const many = Array.from({ length: 30 }, (_, i) => ({ ...run, id: `m${i}`, flow: "public_docs", project: `P${i}`, status: i ? "done" : "waiting" }));
  mod.route("");
  mod.scope("public_docs");
  mod.refresh();
  reply("/api/workflows", { flows: [docsFlow, flow], runs: [{ ...run, id: "y1", status: "running" }, ...many], engine: "ok", broken: [] });
  await settle();
  assert.deepEqual([els["scr-docs"].dataset.page, els["run-view"].hidden, pending.length], ["list", true, 0]);  // 좁은 창은 목록만(조각 58), PC는 작성창도
  assert.ok(!cards().some((c) => c.dataset.id === "y1"), "다른 흐름은 줄이 없음");
  assert.equal(cards().length, 12);
  const more = els["run-list"].kids.at(-1);
  assert.equal(more.textContent, "더 보기 · 18개");
  more.on.click();
  assert.equal(cards().length, 24);
  assert.equal(document.activeElement, cards()[12].kids[0]);  // 새로 보인 첫 줄로 초점
  // 묶음 머리의 개수는 아직 안 보이는 줄까지, 접힌 묶음에서 [더 보기]를 누르면 펴짐(조각 68)
  const keep = globalThis.localStorage, kept = new Map();
  globalThis.localStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => void kept.set(k, v) };
  const head = () => els["run-list"].kids.filter((c) => c.className?.startsWith("lsec")).at(-1).kids[0];
  assert.equal(head().kids.at(-1).textContent, "29");
  head().on.click();
  assert.ok(cards().slice(1).every((c) => c.hidden));
  els["run-list"].kids.at(-1).on.click();
  assert.ok(cards().length === 30 && cards().every((c) => !c.hidden));
  globalThis.localStorage = keep;
  els["run-view"].parentElement.scrollTop = 600;
  mod.route("m29");  // 알림의 열기 · 더 보기 밖
  assert.equal(els["run-view"].parentElement.scrollTop, 0);  // 다른 작업은 맨 위부터(조각 58)
  assert.deepEqual([els["scr-docs"].dataset.page, cards().at(-1).dataset.id, els["run-view"].hidden], ["run", "m29", false]);
  mod.route("new");
  assert.deepEqual([els["scr-docs"].dataset.page, els["run-view"].hidden, cards().some((c) => c.ariaCurrent === "true")], ["new", true, false]);
  pending.splice(0);
  mod.scope(null);
});

test("답 보내기(조각 68): 자료를 올리느라 기다리는 사이 다른 작업을 열어도 누른 작업에만 보냄", async () => {
  await open("waiting");
  pending.splice(0);
  let free;
  const old = document.dispatchEvent;
  document.dispatchEvent = (e) => { if (e.type === "docsflush") e.detail.push(new Promise((r) => { free = r; })); return old(e); };
  els["run-feedback"].value = "이것만";
  els["run-approve"].on.click();
  document.dispatchEvent = old;
  mod.route("r2");
  pending.splice(0);
  free(true);
  await settle();
  const sent = pending.filter((p) => p.url.endsWith("/resume"));
  assert.deepEqual(sent.map((p) => [p.url, JSON.parse(p.opt.body)]), [["/api/runs/r1/resume", { action: "approve", feedback: "이것만" }]]);
  pending.splice(0);
});

test("받지 못한 작업: 지워진 작업의 주소(뒤로 가기)를 열면 앞에 보던 작업의 이름 · 단추를 남기지 않음, 다시 받으면 보임", async () => {
  mod.route("r1");
  await open("waiting");
  pending.splice(0);
  mod.route("gone");
  pending.splice(0, 1)[0].resolve({ status: 404, ok: false, json: async () => ({ detail: "없는 실행입니다" }) });
  await settle();
  assert.deepEqual([els["run-view"].hidden, els["flows-err"].textContent], [true, "없는 실행입니다"]);
  mod.refresh();  // 15초 목록이 와도 그대로
  reply("/api/workflows", { flows: [flow], runs: [{ ...run, status: "waiting" }], engine: "ok", broken: [] });
  await settle();
  assert.equal(els["run-view"].hidden, true);
  mod.route("r1");
  await open("waiting");
  assert.equal(els["run-view"].hidden, false);
  pending.splice(0);
  mod.choose("r1");  // 보던 작업의 조회가 끊긴 것이면 보던 내용은 남긴다
  pending.splice(0, 1)[0].resolve({ status: 503, ok: false, json: async () => ({ detail: "잠시" }) });
  await settle();
  assert.equal(els["run-view"].hidden, false);
  mod.route("");
  pending.splice(0);
});
