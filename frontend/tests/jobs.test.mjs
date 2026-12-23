// static/jobs.js 시험: node --test tests/jobs.test.mjs (node 22 이상). 가짜 DOM · 가짜 fetch로 조회가 겹치는 순서를 만든다
import { test } from "node:test";
import assert from "node:assert/strict";

class El {  // jobs.js가 쓰는 만큼만
  constructor() {
    this.kids = [];
    this.on = {};
    this.open = true;  // 작업 칸(<details>)이 펼쳐져 있음
    this.dataset = {};
  }
  focus(o) { document.activeElement = this; this.focusOpt = o; }  // o = 초점 옵션(preventScroll)
  get parentElement() { return this.parent; }
  get children() { return this.kids; }
  addEventListener(name, fn) { this.on[name] = fn; }
  append(...kids) {
    for (const k of kids) k.parent = this;
    this.kids.push(...kids);
  }
  replaceChildren(...kids) {
    this.kids = [];
    this.append(...kids);
  }
  remove() { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); }
  removeAttribute() {}
  get childElementCount() { return this.kids.length; }
  get firstElementChild() { return this.kids[0]; }
}

const els = {}, docOn = {}, pending = [];
globalThis.document = {
  getElementById: (id) => (els[id] ??= new El()),
  createElement: (tag) => Object.assign(new El(), { tagName: tag.toUpperCase() }),
  createElementNS: (ns, tag) => Object.assign(new El(), { tagName: tag, classList: { add() {} }, href: { baseVal: "" } }),  // icon()
  visibilityState: "visible",
  addEventListener: (name, fn) => { docOn[name] = fn; },
};
for (const f of ["all", "active", "fail"]) {  // 조각 24: '끝' 거르기 뺌
  const b = Object.assign(new El(), { dataset: { f } });
  els["jobs-filter"] ??= new El();
  els["jobs-filter"].append(b);
}
globalThis.matchMedia = () => ({ matches: true, addEventListener() {} });
globalThis.setInterval = () => 0;  // 15초 목록 타이머는 돌리지 않는다
globalThis.fetch = (url, opt) => new Promise((resolve) => pending.push({ url, opt, resolve }));
await import("../static/jobs.js");  // 가짜를 놓은 뒤에 불러온다(불러올 때 요소를 찾고 목록을 받는다)

const settle = () => new Promise((r) => setImmediate(r));
const row = (id) => els["job-list"].kids.find((b) => b.dataset.id === id);  // 누를 수 있는 목록의 줄(단추)
const texts = (b) => b.kids.map((k) => k.textContent);
function reply(url, body) {  // 그 주소로 온 가장 이른 조회(GET)에 200으로 답한다(앞 시험이 남긴 POST는 두고)
  const i = pending.findIndex((p) => p.url === url && !p.opt?.method);
  assert.ok(i >= 0, `${url} 요청이 없음: ${pending.map((p) => p.url).join(" ")}`);
  pending.splice(i, 1)[0].resolve({ status: 200, ok: true, json: async () => body });
}
const job = { id: "j1", label: "가짜", status: "running", progress: null, msg: null, gpu: false, sandbox: "off",
  reason: null, created: null };
const lines = (...seqs) => seqs.map((seq) => ({ seq, kind: "progress", data: { p: null, msg: `줄 ${seq}` } }));

test("겹친 조회: 자동 선택 후 같은 기록을 두 번 그리지 않고 다음 조회는 받은 마지막 번호부터", async () => {
  reply("/api/jobs", { tools: [], jobs: [job], uploads: [], upload_max_mib: 50, sandbox: "off", broken: [],
    running: { gpu: null, threads: 1, cpu_slots: 8 } });
  await settle();                 // 펼친 상태 자동 선택 -> 조회 A(after=0)
  assert.equal(els["job-view"].hidden, false);
  assert.equal(els["job-empty"].hidden, true);
  docOn.visibilitychange();     // A의 답이 오기 전에 탭이 다시 보임(취소 뒤 조회도 같은 겹침) -> 조회 B(after=0)
  reply("/api/jobs/j1?after=0", { job, events: lines(1, 2), more: false });     // A
  await settle();
  reply("/api/jobs/j1?after=0", { job, events: lines(1, 2, 3), more: false });  // B: 그사이 한 줄 늘었다
  await settle();
  assert.deepEqual(els["job-log"].kids.map((k) => k.textContent), ["줄 1", "줄 2", "줄 3"]);
  docOn.visibilitychange();  // 다음 조회: 건너뛰는 기록이 없어야 한다
  assert.ok(pending.some((p) => p.url === "/api/jobs/j1?after=3"), pending.map((p) => p.url).join(" "));
});

test("choice 칸: 고르기 목록(기본값을 고름)이고 보낼 때 글자 그대로(jobs.js fieldForm)", async () => {
  const { fieldForm, fieldValues } = await import("../static/jobs.js");
  const box = document.createElement("div");
  const inputs = fieldForm(box, {
    preset: { type: "choice", label: "자세 틀", options: ["100", "모로a"], default: "모로a" },
  }, []);
  const sel = inputs[0][2];
  assert.equal(sel.tagName, "SELECT");
  assert.deepEqual(sel.kids.map((o) => [o.value, o.textContent]), [["100", "100"], ["모로a", "모로a"]]);
  assert.equal(sel.value, "모로a");  // 첫 항목이 아닌 기본값(첫 항목을 고르면 기본값을 버린 것)
  sel.value = "100";
  assert.deepEqual(fieldValues(inputs), { preset: "100" });  // 숫자 칸처럼 Number()로 바꾸면 "100"이 100이 되어 서버가 400
  sel.value = "모로a";
  assert.deepEqual(fieldValues(inputs), { preset: "모로a" });
});

test("상태 거르기(filterJobs) · 소요 시간(durationText)", async () => {
  const { filterJobs, durationText } = await import("../static/jobs.js");
  const xs = [
    { id: "a", status: "running" },
    { id: "b", status: "stopping" },
    { id: "c", status: "failed" },
    { id: "d", status: "interrupted" },
    { id: "e", status: "cancelled" },
    { id: "f", status: "done" },
  ];
  assert.deepEqual(filterJobs(xs, "all").map((x) => x.id), ["a", "b", "c", "d", "e", "f"]);
  assert.deepEqual(filterJobs(xs, "active").map((x) => x.id), ["a", "b"]);
  assert.deepEqual(filterJobs(xs, "fail").map((x) => x.id), ["c", "d", "e"]);
  assert.equal(durationText({ started: "2026-12-17T00:00:00Z", ended: "2026-12-17T00:00:45Z" }), "45초");
  assert.equal(durationText({ started: "2026-12-17T00:00:00Z", ended: "2026-12-17T00:03:05Z" }), "3분 5초");
  assert.equal(durationText({ started: "2026-12-17T00:00:00Z", ended: "2026-12-17T02:15:00Z" }), "2시간 15분");
  assert.equal(durationText({ started: "2026-12-17T00:00:00Z", ended: null }), "");
});

test("거르기 칩 셋 · 격리 경고 칩 · 메타 줄(조각 24: 자원 칩 · 새로고침 · 끝 거르기 · 결과 JSON 뺌)", async () => {
  const xs = [
    { ...job, id: "r1", label: "실행1", status: "running", created: "2026-12-17T00:01:00Z" },
    { ...job, id: "f1", label: "실패1", status: "failed", created: "2026-12-17T00:00:00Z" },
    { ...job, id: "d1", label: "완료1", status: "done", created: "2026-12-17T00:00:00Z" },
  ];
  docOn.visibilitychange();
  reply("/api/jobs", { tools: [], jobs: xs, uploads: [], upload_max_mib: 50, sandbox: "on", broken: [],
    running: { gpu: "r1", threads: 4, cpu_slots: 8 } });
  await settle();
  for (const gone of ["jobs-stat-run", "jobs-stat-cpu", "jobs-stat-gpu", "jobs-refresh", "job-result"]) assert.ok(!(gone in els), gone);
  assert.equal(els["jobs-stat-box"].hidden, true);
  assert.deepEqual(els["jobs-filter"].kids.map((b) => [b.textContent, b.ariaPressed]), [
    ["전체 3", "true"], ["실행중 1", "false"], ["실패 · 중단 1", "false"],
  ]);
  els["jobs-filter"].on.click({ target: els["jobs-filter"].kids[2] });  // 실패 · 중단
  assert.deepEqual(els["job-list"].kids.map((b) => b.dataset.id), ["f1"]);
  assert.equal(els["jobs-filter"].kids[2].ariaPressed, "true");
  els["jobs-filter"].on.click({ target: els["jobs-filter"].kids[0] });  // 다음 시험을 위해 전체로 복원
  assert.equal(els["job-list"].kids.length, 3);
  docOn.visibilitychange();
  reply("/api/jobs", { tools: [], jobs: xs, uploads: [], upload_max_mib: 50, sandbox: "missing", broken: [], running: null });
  await settle();
  assert.equal(els["jobs-stat-box"].hidden, false);
  assert.equal(els["jobs-stat-box"].textContent, "bwrap 없음");
});

test("메타 줄: 시작 · 걸린 시간 · 종료 코드 · 이유만(도구 id · GPU · 스레드 없음)", async () => {
  const { choose } = await import("../static/jobs.js");
  const j = { ...job, id: "m1", tool: "body_batch", label: "3D 묶음", status: "failed", gpu: true, threads: 4, rc: 2,
    sandbox: "on", reason: "렌더 실패", created: "2026-12-17T00:00:00Z", started: "2026-12-17T00:00:00Z", ended: "2026-12-17T00:03:05Z" };
  choose("m1");
  reply("/api/jobs/m1?after=0", { job: j, events: [], more: false });
  await settle();
  const head = els["job-head"].textContent;
  assert.match(head, /^시작 .+ · 3분 5초 · 종료 2 · 렌더 실패$/);
  for (const gone of ["body_batch", "GPU", "스레드"]) assert.ok(!head.includes(gone), gone);
});

test("fieldValues: 비운 숫자 칸 · '(없음)' 올린 파일은 보내지 않는다(서버가 기본값)", async () => {
  const { fieldValues } = await import("../static/jobs.js");
  const v = (value) => ({ value });
  assert.deepEqual(fieldValues([
    ["n", { type: "int" }, v("")],  // 보내면 Number("")가 0이 되어 기본값 대신 0으로 돈다
    ["bg", { type: "upload" }, v("")],
    ["seed", { type: "int" }, v("7")],
    ["pitch", { type: "float" }, v("12.5")],
    ["preset", { type: "choice" }, v("100")],
    ["flip", { type: "bool" }, { checked: false }],
  ]), { seed: 7, pitch: 12.5, preset: "100", flip: false });
});

test("text 칸(조각 11): 글 상자(길이 상한)이고 보낼 때 글자 그대로, 비우면 보내지 않는다", async () => {
  const { fieldForm, fieldValues } = await import("../static/jobs.js");
  const box = document.createElement("div");
  const inputs = fieldForm(box, { project: { type: "text", label: "프로젝트", max: 40 },
    request: { type: "text", label: "요청", max: 4000 } }, []);
  const [name, request] = inputs.map((x) => x[2]);
  assert.deepEqual([name.tagName, name.maxLength, request.tagName, request.maxLength], ["TEXTAREA", 40, "TEXTAREA", 4000]);
  name.value = "";
  request.value = "12\n쪽";  // 숫자처럼 보여도 Number()로 바꾸지 않는다
  assert.deepEqual(fieldValues(inputs), { request: "12\n쪽" });
});

test("누를 수 있는 목록의 줄 고르기(pickRows): 최근 n개 + 남은 수, 고른 줄이 n 밖이면 그 줄까지 보인다", async () => {
  const { pickRows } = await import("../static/jobs.js");
  const items = Array.from({ length: 25 }, (_, i) => ({ id: `j${i}` }));
  assert.deepEqual(pickRows(items, null, 8), { rows: items.slice(0, 8), more: 17 });
  assert.deepEqual(pickRows(items, "j13", 8), { rows: items.slice(0, 14), more: 11 });
  assert.deepEqual(pickRows(items, "j2", 8), { rows: items.slice(0, 8), more: 17 });
  assert.deepEqual(pickRows(items, "없음", 8).more, 17);
  assert.deepEqual(pickRows(items.slice(0, 3), "j0", 8), { rows: items.slice(0, 3), more: 0 });
});

test("작업 목록: 줄마다 상태 배지 · 이름 · 시각, 고른 줄 표시, 더 보기, 화살표로 줄 옮기기, 다시 받아도 고른 줄 유지", async () => {
  const many = Array.from({ length: 11 }, (_, i) => ({ ...job, id: `k${i}`, label: `작업 ${i}`, status: i ? "done" : "running",
    progress: i ? null : 0.42, created: "2026-12-13T01:05:00Z" }));
  const body = { tools: [], jobs: many, uploads: [], upload_max_mib: 50, sandbox: "off", broken: [],
    running: { gpu: null, threads: 1, cpu_slots: 8 } };
  docOn.visibilitychange();
  reply("/api/jobs", body);
  await settle();
  const list = els["job-list"];
  assert.equal(list.kids.length, 9);  // 최근 8개 + 더 보기
  assert.deepEqual(texts(row("k0")).slice(0, 2), ["42%", "작업 0"]);
  assert.equal(row("k0").kids[0].className, "pill info");
  assert.equal(row("k1").kids[0].className, "pill ok");
  assert.match(texts(row("k1"))[2], /13.*\d\d:05/);  // 날짜 · 시각
  row("k3").on.click();
  assert.ok(pending.some((p) => p.url === "/api/jobs/k3?after=0"));
  assert.deepEqual(list.kids.filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id), ["k3"]);
  const more = list.kids.at(-1);
  assert.match(more.kids.length ? texts(more).join("") : more.textContent, /더 보기.*3/);
  more.on.click();
  assert.equal(list.kids.length, 11);  // 다 보여서 더 보기 없음
  assert.deepEqual(list.kids.filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id), ["k3"]);
  row("k3").focus();
  let stopped = false;
  list.on.keydown({ key: "ArrowDown", preventDefault: () => { stopped = true; } });
  assert.ok(stopped && document.activeElement === row("k4"));
  assert.equal(row("k4").focusOpt, undefined, "화살표로 옮긴 줄은 보이게 밀어 줌(초점 기본)");
  list.on.keydown({ key: "ArrowUp", preventDefault() {} });
  list.on.keydown({ key: "ArrowUp", preventDefault() {} });
  assert.equal(document.activeElement, row("k2"));
  docOn.visibilitychange();
  reply("/api/jobs", { ...body, jobs: many.map((j) => ({ ...j, status: "done", progress: null })) });  // 목록이 바뀌어 다시 그림
  await settle();
  assert.deepEqual(list.kids.filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id), ["k3"]);
  assert.equal(document.activeElement, row("k2"));  // 보던 줄에 초점을 둔다
  assert.deepEqual(row("k2").focusOpt, { preventScroll: true }, "다시 그려 초점을 돌려줄 때는 화면을 끌지 않음(폰: 갤러리를 내리는 중 10초마다 목록으로 끌려 올라가던 것)");
});

test("결과 파일(탐색기 목록): 볼 수 있는 파일은 누르는 줄, 나머지는 받기 줄, 폴더는 개수 · 합계 크기를 단 접는 줄, 머리에 전체 개수 · 크기", async () => {
  const files = [{ path: "big.log", size: 2000000 }, { path: "clip.mp4", size: 300000 }, { path: "deck.pdf", size: 231406 },
    { path: "deck.pptx", size: 65523 }, { path: "grid/g-1.png", size: 166458 }, { path: "grid/g-2.png", size: 142184 },
    { path: "pages/p-01.png", size: 25921 }, { path: "pages/sub/x.png", size: 1000 }, { path: "report.json", size: 44 }];
  reply("/api/jobs/k3?after=0", { job: { ...job, id: "k3", status: "done" },  // 앞 시험이 고른 k3
    events: [{ seq: 1, kind: "result", data: { files, files_more: true, result: null } }], more: false });
  await settle();
  const name = (k) => k.textContent ?? k.kids[0].href.baseVal;  // 글 칸은 글자, 아이콘은 #i-<이름>
  const line = (r) => [r.tagName, r.className, ...r.kids.map(name)];
  const box = els["job-files"];
  assert.deepEqual(box.kids.map((k) => k.tagName), ["A", "BUTTON", "BUTTON", "A", "DETAILS", "DETAILS", "BUTTON", "P"]);  // 서버 순서, 폴더는 한 덩어리, 더 있음은 끝
  assert.deepEqual(line(box.kids[0]), ["A", "jrow", "#i-doc", "big.log", "1.9MB", "#i-down"]);  // 1MB 넘는 글은 받기
  assert.equal(box.kids[0].href, "/api/jobs/k3/files/big.log");  // 받기 고리는 fileLink 그대로
  assert.deepEqual(line(box.kids[1]), ["BUTTON", "jrow img", "#i-video", "clip.mp4", "293.0KB"]);  // 볼 수 있으면 받기 아이콘 없음
  assert.deepEqual(line(box.kids[2]), ["BUTTON", "jrow pdf", "#i-doc", "deck.pdf", "226.0KB"]);
  assert.equal(box.kids[2].type, "button");
  assert.deepEqual(line(box.kids[3]), ["A", "jrow ppt", "#i-doc", "deck.pptx", "64.0KB", "#i-down"]);
  assert.equal(box.kids[3].href, "/api/jobs/k3/files/deck.pptx");
  assert.deepEqual(line(box.kids[6]), ["BUTTON", "jrow", "#i-doc", "report.json", "44B"]);
  const [grid, pages] = box.kids.slice(4, 6);
  assert.deepEqual(line(grid.kids[0]), ["SUMMARY", "jrow", "#i-chev", "#i-folder", "grid", "2", "301.4KB"]);
  assert.deepEqual(grid.kids.slice(1).map(line), [["BUTTON", "jrow img", "#i-image", "g-1.png", "162.6KB"],
    ["BUTTON", "jrow img", "#i-image", "g-2.png", "138.9KB"]]);
  assert.deepEqual(line(pages.kids[0]).slice(4), ["pages", "2", "26.3KB"]);
  assert.deepEqual(pages.kids.slice(1).map((r) => r.kids[1].textContent), ["p-01.png", "sub/x.png"]);  // 더 깊은 폴더는 이름에 남는다
  assert.match(box.kids[7].textContent, /더 있습니다/);
  assert.equal(els["job-files-sum"].textContent, "9개 · 2.8MB");
  assert.equal(els["job-files-box"].hidden, false);
});

test("결과 파일 큰 보기: 그림 · 영상 · PDF(틀) · 글(받아서 글자로), 이전 · 다음 · ←/→는 볼 수 있는 파일을 돌고, 닫으면 비운다", async () => {
  const dlg = els["file-view"], body = els["file-view-body"], box = els["job-files"];
  dlg.open = false;
  dlg.showModal = () => { dlg.open = true; };
  dlg.close = () => { dlg.open = false; dlg.on.close(); };  // 브라우저는 닫을 때 close를 보낸다
  const shown = () => [els["file-view-no"].textContent, els["file-view-name"].textContent, body.kids[0].tagName, body.kids[0].src];
  box.kids[4].kids[1].on.click();  // grid/g-1.png
  assert.equal(dlg.open, true);
  assert.deepEqual(shown(), ["3 / 7", "grid/g-1.png", "IMG", "/api/jobs/k3/image/grid/g-1.png"]);  // 볼 수 있는 7개 중(목록 순서)
  assert.equal(body.kids[0].alt, "grid/g-1.png");
  const get = els["file-view-get"].kids[0];  // 받기는 fileLink 그대로
  assert.deepEqual([get.tagName, get.href, get.title, get.kids[0].kids[0].href.baseVal],
    ["A", "/api/jobs/k3/files/grid/g-1.png", "받기", "#i-down"]);
  els["file-view-next"].on.click();
  assert.deepEqual(shown(), ["4 / 7", "grid/g-2.png", "IMG", "/api/jobs/k3/image/grid/g-2.png"]);
  box.kids[1].on.click();  // 영상은 재생 막대와
  assert.deepEqual(shown(), ["1 / 7", "clip.mp4", "VIDEO", "/api/jobs/k3/video/clip.mp4"]);
  assert.equal(body.kids[0].controls, true);
  els["file-view-prev"].on.click();  // 처음에서 이전은 끝(report.json): 글은 받아서 글자로
  assert.deepEqual(shown().slice(0, 3), ["7 / 7", "report.json", "PRE"]);
  const pre = body.kids[0];
  assert.equal(pre.textContent, "읽는 중…");
  const i = pending.findIndex((p) => p.url === "/api/jobs/k3/view/report.json");
  assert.ok(i >= 0, pending.map((p) => p.url).join(" "));
  pending.splice(i, 1)[0].resolve({ status: 200, ok: true, text: async () => '{\n "score": 1\n}' });
  await settle();
  assert.equal(pre.textContent, '{\n "score": 1\n}');
  dlg.on.keydown({ key: "ArrowRight", target: dlg });  // 끝에서 다음은 처음
  assert.deepEqual(shown(), ["1 / 7", "clip.mp4", "VIDEO", "/api/jobs/k3/video/clip.mp4"]);
  dlg.on.keydown({ key: "ArrowRight", target: body.kids[0] });  // 영상에 초점이 있으면 영상이 받는다(앞뒤 옮기기)
  assert.equal(els["file-view-no"].textContent, "1 / 7");
  dlg.on.keydown({ key: "ArrowRight", target: dlg });
  assert.deepEqual(shown(), ["2 / 7", "deck.pdf", "IFRAME", "/api/jobs/k3/view/deck.pdf"]);
  assert.equal(body.kids[0].title, "deck.pdf");
  Object.defineProperty(navigator, "pdfViewerEnabled", { value: false, configurable: true });  // 폰 크롬처럼 PDF 보기가 없으면 안내
  try {
    dlg.on.keydown({ key: "ArrowLeft", target: dlg });
    dlg.on.keydown({ key: "ArrowRight", target: dlg });
    assert.deepEqual([body.kids[0].tagName, els["file-view-name"].textContent], ["P", "deck.pdf"]);
    assert.match(body.kids[0].textContent, /받아서/);
  } finally {
    delete navigator.pdfViewerEnabled;
  }
  dlg.on.click({ target: body });  // 안쪽을 누르면 그대로
  assert.equal(dlg.open, true);
  dlg.on.click({ target: dlg });  // 바깥(배경)을 누르면 닫히고 보기 칸을 비운다(영상 멈춤)
  assert.equal(dlg.open, false);
  assert.equal(body.kids.length, 0);
  box.kids[2].on.click();
  els["file-view-x"].on.click();  // 닫기 단추
  assert.equal(dlg.open, false);
});
