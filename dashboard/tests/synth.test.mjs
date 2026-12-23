// static/synth.js 시험: node --test tests/synth.test.mjs (node 22 이상). 가짜 DOM · 가짜 fetch로 요청 본문 · 순번 · 칸 채우기 · 그림 위 끌기를 본다
// 결과 모양은 실제 엔진 결과(body_kp.json a: 배경 없음 512 × 512)에 칸 값만 바꿔 끼운다
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const drawn = [], arcs = [], shots = [], rects = [];  // 캔버스에 그은 선(moveTo) · 원(arc) 수, 그림을 옮겨 그린 자리(drawImage의 앞 x · y · w · h), 상자
let dash = false, tip = null;  // 마지막 점선의 끝(방향판: 가운데 사람이 보는 쪽)
const pen = new Proxy({}, { get: (t, k) => (k === "setLineDash" ? (d) => { dash = d.length > 0; } : k === "lineTo" ? (...a) => { if (dash) tip = a; }
  : k === "moveTo" ? () => drawn.push(1) : k === "arc" ? () => arcs.push(1)
  : k === "drawImage" ? (...a) => shots.push(a.slice(1, 5))
  : k === "strokeRect" ? (...a) => rects.push(a) : k === "getImageData" ? (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : t[k] ?? (() => {})), set: (t, k, v) => ((t[k] = v), true) });
class El {  // synth.js · jobs.js가 쓰는 만큼만
  constructor() {
    this.kids = [];
    this.on = {};
    this.open = true;
    this.hidden = false;
    this.classList = { on: new Set(), toggle(k, f = !this.on.has(k)) { this.on[f ? "add" : "delete"](k); }, add(k) { this.on.add(k); } };  // [최근] 두 줄(조각 32)
    this.dataset = {};  // 누를 수 있는 목록(jobs.js pickList, 조각 14)
    this.style = { props: {}, setProperty(k, v) { this.props[k] = String(v); } };  // 그림 비율 --ar(12-16 반응형)
  }
  addEventListener(name, fn) { this.on[name] = fn; }
  append(...kids) {
    for (const k of kids) k.parent = this;
    this.kids.push(...kids);
  }
  replaceChildren(...kids) {
    this.kids = [];
    this.append(...kids);
  }
  getContext() { return pen; }
  setPointerCapture() {}
  removeAttribute(k) { delete this[k]; }  // 진행 막대 value
  focus() { globalThis.focused = this; }
  showModal() { this.open = true; dialogs.add(this); }  // 대화 상자(조각 18 배경 고르기 · 쓴 자세)
  close() { this.open = false; }
  click() { this.clicked = (this.clicked || 0) + 1; }  // 숨은 받기 고리(조각 29 승인 장 받기)
  getBoundingClientRect() { return { left: 0, top: 0 }; }
  get children() { return this.kids; }
  get clientLeft() { return 0; }
  get clientTop() { return 0; }
  get clientWidth() { return 1000; }  // 그림이 화면에 보이는 크기(끌기 감도 · 포인터 -> 그림 px)
  get clientHeight() { return 500; }
  get parentElement() { return (this.parent ??= new El()); }
}

const els = {}, pending = [], timers = [], docOn = {};
const dialogs = new Set();  // showModal()로 연 요소: 열려 있는지는 open(시험이 직접 닫기도 한다)
globalThis.document = {
  querySelector: (q) => (q === "dialog[open]" ? [...dialogs].find((d) => d.open) ?? null : null),  // 판정 키는 열린 대화 상자가 있으면 안 받음(조각 86)
  getElementById: (id) => (els[id] ??= new El()),
  createElement: () => new El(),
  createElementNS: () => Object.assign(new El(), { href: { baseVal: "" } }),  // 그림 조각(jobs.js icon, 조각 23)
  visibilityState: "visible",
  addEventListener(name, fn) { (docOn[name] ??= []).push(fn); },  // 문서 전체 키(Ctrl+Z, 12-15)
  dispatchEvent(e) { for (const f of docOn[e.type] || []) f(e); },  // gen.js의 단계 사건(조각 16)
};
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
const boxes = new Map();  // 크기를 지켜보는 요소 -> 부를 함수
let onBox = null;  // 그림 자리 크기가 바뀔 때(ResizeObserver)
globalThis.ResizeObserver = class { constructor(fn) { this.fn = fn; } observe(el) { boxes.set(el, this.fn); if (el === els["synth-box"]) onBox = this.fn; } };
globalThis.matchMedia = () => ({ matches: true, addEventListener() {} });
let cols = "1fr 1fr 1fr 1fr 1fr 1fr";  // 자세 카드 칸 수(조각 33 [더보기]: 두 줄 = 칸 수 x 2 - [새로 만들기])
globalThis.getComputedStyle = () => ({ gridTemplateColumns: cols });
const ticks = [], winOn = {}, went = [];  // 되풀이(10초 자동 저장) · 창 사건(주소 바뀜) · history.replaceState로 되돌린 주소
globalThis.setInterval = (fn) => (ticks.push(fn), 0);
globalThis.addEventListener = (name, fn) => { winOn[name] = fn; };
globalThis.history = { replaceState: (s, t, url) => { went.push(url); globalThis.location.hash = url; } };
globalThis.setTimeout = (fn) => timers.push(fn);  // 0.2초 기다림은 시험이 부른다
globalThis.clearTimeout = () => {};
globalThis.requestAnimationFrame = (fn) => (fn(), 0);
globalThis.createImageBitmap = async () => ({ width: 512, height: 512, close() {} });
globalThis.fetch = (url, opt) => new Promise((resolve) => pending.push({ url, opt, resolve }));
AbortSignal.timeout = (ms) => Object.assign(new AbortController().signal, { ms });  // 요청마다 기다림(ms)을 본다
const wait = (url) => pending.find((p) => p.url === url).opt.signal.ms;
globalThis.location = { hash: "" };  // [다음: 조건] · 시작 · 샘플 그만두기가 옮기는 칸(조각 16)
els["synth"] = new El();
els["synth-box"] = Object.defineProperties(new El(), { clientWidth: { value: 1000, writable: true }, clientHeight: { value: 1000, writable: true } });  // 그림 자리(정사각: 시험 그림 512 × 512와 같은 비율)
els["synth"].hidden = true;
const here = (name) => JSON.stringify(new URL(`../static/${name}`, import.meta.url).href);
const src = readFileSync(new URL("../static/synth.js", import.meta.url), "utf8");
const genSrc = readFileSync(new URL("../static/gen.js", import.meta.url), "utf8").replace('"/static/jobs.js"', here("jobs.js"));
const patched = src.replace('"/static/jobs.js"', here("jobs.js")).replace('"/static/pose.js"', here("pose.js"))
  .replace('"/static/gen.js"', JSON.stringify("data:text/javascript," + encodeURIComponent(genSrc)));
const S = await import("data:text/javascript," + encodeURIComponent(patched));  // 계산 함수(조각 15)
const P = await import(new URL("../static/pose.js", import.meta.url).href);  // 사람 보기 자리(around)

const settle = () => new Promise((r) => setImmediate(r));
function take(url) {  // 그 주소로 온 가장 이른 요청
  const i = pending.findIndex((p) => p.url === url);
  assert.ok(i >= 0, `${url} 요청이 없음: ${pending.map((p) => p.url).join(" ")}`);
  return pending.splice(i, 1)[0];
}
async function reply(url, body, status = 200) {
  const req = take(url);
  req.resolve({ status, ok: status < 400, json: async () => body, blob: async () => ({}) });
  await settle();
  return req.opt && typeof req.opt.body === "string" ? JSON.parse(req.opt.body) : null;
}
const waiting = (url) => pending.filter((p) => p.url === url).length;
const verdicts = (body) => reply(pending.map((p) => p.url).find((u) => u.startsWith("/api/synth/verdicts")), body);  // 판정 기록(고른 끝난 실행이 있으면 ?run=)
const step = (s) => {  // 화면 틀(shell.js)이 Yolo Detect 칸을 여는 것처럼: #synth의 data-step + ①(자세) · ②(조건)면 show
  els["synth"].dataset.step = s;
  if (["start", "pose", "cond"].includes(s)) els["synth"].on.show();
};
const ours = () => pending.filter((p) => p.url.startsWith("/api/synth")).length;  // jobs.js가 혼자 부르는 /api/jobs는 빼고

const F = JSON.parse(readFileSync(new URL("./body_kp.json", import.meta.url), "utf8"));
const POSTURES = { stand: "일어섬", sit_chair: "앉음 · 의자", sit_floor: "앉음 · 바닥", lying_back: "누움 · 등대고",
  lying_front: "누움 · 엎드림", lying_side_l: "누움 · 옆으로 · 왼쪽", lying_side: "누움 · 옆으로 · 오른쪽" };
const num = (lo, hi, label = "칸") => ({ type: "float", label, min: lo, max: hi });
const jf = (label, lo, hi) => ({ type: "float", label, min: lo, max: hi, optional: true });
const FIELDS = { posture: { type: "choice", label: "자세", options: Object.keys(POSTURES), labels: POSTURES, default: "stand" },
  seed: { type: "int", label: "시드", min: 0, max: 9, default: 1 }, n: { type: "int", label: "렌더 크기(px)", min: 256, max: 1024 },
  pitch: num(0, 89, "내려다보는 각"), dist: num(1.5, 20, "카메라 거리"), head: num(0, 360, "몸 방향"),
  background: { type: "upload", label: "배경", optional: true }, x: num(0, 1, "위치 x"), y: num(0, 1, "위치 y"),
  size: num(0.05, 10, "사람 크기"), neck_0: jf("목 숙임", -50, 70), neck_1: jf("목 옆 굽힘", -45, 45), neck_2: jf("목 돌림", -80, 80),
  shoulder_r_0: jf("오른쪽 어깨 굽힘", -60, 180), shoulder_r_1: jf("오른쪽 어깨 벌림", -30, 180),
  shoulder_r_2: jf("오른쪽 어깨 비틀기", -90, 90), elbow_l: jf("왼쪽 팔꿈치 굽힘", 0, 150),
  elbow_r: jf("오른쪽 팔꿈치 굽힘", 0, 150) };
const DRAFT = { posture: "stand", seed: 1, pitch: 20, dist: 4, head: 0, x: 0.5, y: 0.8, size: 0.3 };
const J = { neck_0: 0.14, neck_1: 5.41, neck_2: -4.27, shoulder_r_0: -5.67, shoulder_r_1: 28.04, shoulder_r_2: 0.46, elbow_l: 7, elbow_r: 4.44 };
const int = (lo, hi, d) => ({ type: "int", label: "칸", min: lo, max: hi, default: d });
const HEADS = Array.from({ length: 12 }, (_, i) => String(i * 30));  // 몸 방향 기본 12개
const ANY = Array.from({ length: 360 }, (_, i) => String(i));  // 고를 수 있는 각(12-17)
const BATCH = { fields: { pitch_from: { ...num(0, 89), default: 20 }, pitch_step: { ...num(1, 89), default: 10 },
  pitch_n: int(1, 24, 1), dist_from: { ...num(1.5, 20), default: 4 }, dist_step: { ...num(0.1, 18.5), default: 1 },
  dist_n: int(1, 24, 1) },
  heads: { type: "multi", label: "몸 방향", options: ANY, default: HEADS },
  scale: { type: "float", label: "키 비율", min: 0.5, max: 1, default: 1 },
  cond: { weather: { type: "multi", label: "날씨", options: ["맑음", "구름", "비", "눈"], default: ["맑음"] },
    camera: { type: "multi", label: "카메라", options: ["RGB", "적외선"], default: ["RGB"] } } };
const SETUP = (more = {}) => ({ engine: true, fields: FIELDS, draft: { values: DRAFT, prompt: "", previews: [], updated: null },
  draft_broken: false, backgrounds: [{ name: "bg.png", size: 1 }], asking: false, used: [], batch: BATCH, groups: GROUPS, ...more });
const GROUPS = ["일어섬", "앉음", "쓰러짐", "누움"];  // 자세 분류(조각 33)
let now = { ...DRAFT, background: null, ...J };  // 가짜 엔진이 '실제로 쓴 값'으로 돌려줄 값(시험마다 바꿔 끼움)
const BOX = [176, 186, 328, 340];  // 실루엣 상자(렌더 px, 시험 값: 관절 17점 둘레)
const result = (more = {}) => ({ ...F.a, drag: F.a.drag, joints: F.a.joints, kp_names: F.a.kp_names, box: BOX,
  box_bg: [170, 180, 340, 340], moved: false, values: { ...now }, ...more });
async function done(id, more = {}) {  // 미리보기 · 끌기 답 + 그림 받기(배경 보기 preview.png · 사람 보기 depth.png)
  const url = waiting("/api/synth/drag") ? "/api/synth/drag" : "/api/synth/preview";
  const sent = await reply(url, { id, status: "done", result: result(more), reason: null, detail: null });
  const pic = pending.find((p) => p.url.startsWith(`/api/synth/previews/${id}/`));
  assert.ok(pic, `${id} 그림 요청이 없음`);
  await reply(pic.url, {});
  return sent;
}
const row = (group, key) => {  // 그 묶음의 슬라이더 줄 [값 글자, 입력](줄 자체는 .row)
  const keys = { place: ["size"], joint: Object.keys(J) }[group];  // 위치 · 몸 방향 · 내려다보는 각은 그림 끌기만, 거리는 고정
  const r = els["synth-g-" + group].kids[keys.indexOf(key)];
  return Object.assign([r.kids[1], r.kids[0]], { row: r });
};
const slider = (key) => row(key === "size" ? "place" : "joint", key);
const seen = (key) => canvasEl().ariaLabel.match({ head: /몸 방향 (\S+)/, pitch: /내려다보는 각 (\S+)/ }[key])[1];  // 끌기로만 바꾸는 두 값은 그림의 이름에
const tilt = (to) => {  // [사람] 보기에서 화살표로 내려다보는 각을 그 값까지(기다리는 시계는 마지막 하나만 남김)
  assert.equal(els["synth-v-person"].ariaPressed, "true");
  for (let d = to - Number(seen("pitch")); d; d -= Math.sign(d)) canvasEl().on.keydown(ev({ key: d > 0 ? "ArrowUp" : "ArrowDown" }));
  assert.equal(seen("pitch"), String(to));
  timers.splice(0, timers.length - 1);
};
const ev = (more = {}) => ({ prevented: false, preventDefault() { this.prevented = true; }, stopPropagation() {}, ...more });
const near = (a, b) => a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) < 1e-6);  // 소수 계산 오차 안
const canvasEl = () => els["synth-canvas"];
const PV = P.around(BOX, 512, 512);  // 사람 보기의 보이는 자리(렌더 px, 확대 없음)
const client = (name) => {  // 사람 보기: 결과의 렌더 점 -> 화면 좌표(가짜 캔버스 1000 × 500)
  const p = F.a.kp[F.a.kp_names.indexOf(name)];
  return { clientX: (p[0] - PV[0]) * 1000 / PV[2], clientY: (p[1] - PV[1]) * 500 / PV[3] };
};
const clientBg = (name) => {  // 배경 보기: 배경 px 점 -> 화면 좌표(512 × 512 그림 전체)
  const p = F.a.kp_bg[F.a.kp_names.indexOf(name)];
  return { clientX: p[0] * 1000 / 512, clientY: p[1] * 500 / 512 };
};
const texts = (id) => els[id].kids.map((k) => k.textContent);
const pressed = (id) => els[id].kids.map((k) => k.ariaPressed);
const tileName = (t) => t.kids[1]?.textContent ?? t.kids[0].textContent;  // 배경 고르기 칸의 이름(없음 칸은 글 하나)
const pickBg = (name) => {  // 배경 고르기 창을 열고 지금 폴더의 그 그림(null = 없음)을 누른다(조각 18)
  els["synth-bg-open"].on.click();
  els["synth-bgs"].kids.find((t) => tileName(t) === (name ?? "없음")).on.click();
};

test("열기: 자세 3단계 · 관절 목록을 만들고 초안 값으로 첫 미리보기(관절 · n 없음), 결과 값으로 칸을 채운 뒤 새 그림 경로로 받는다. 처음은 [사람] 탭, [카메라 · 배경]을 누르면 합성 그림(관절 점 없음)", async () => {
  assert.deepEqual([els["synth-v-person"].ariaPressed, els["synth-v-bg"].ariaPressed], ["true", "false"]);
  els["synth"].on.show();  // 화면 틀이 Design 탭을 연다
  await reply("/api/synth", SETUP({ draft: { values: DRAFT, prompt: "낮", previews: [], updated: null } }));
  assert.equal(els["synth-bg-size"].textContent, "");  // 생성 꺼짐: 배경 크기 제한 없음
  assert.deepEqual(texts("synth-posture"), ["일어섬", "앉음", "누움"]);
  assert.deepEqual(pressed("synth-posture"), ["true", "false", "false"]);
  assert.equal(els["synth-sub"].kids.length, 0);  // 일어섬은 세부가 없다
  assert.deepEqual(texts("synth-joint"), ["목", "어깨", "팔꿈치"]);  // 좌우는 따로 고른다
  assert.equal(els["synth-joint"].value, "목");
  assert.deepEqual([els["synth-side"].hidden, texts("synth-side"), els["synth-side"].kids.map((b) => Boolean(b.disabled)), pressed("synth-side")],
    [false, ["왼쪽", "오른쪽"], [true, true], ["false", "false"]]);  // 목 · 허리는 좌우가 없다: 숨기지 않고 꺼 둠(조각 79)
  assert.deepEqual(els["synth-g-joint"].kids.map((r) => r.hidden), [false, false, false, true, true, true, true, true]);
  assert.deepEqual(els["synth-g-joint"].kids.map((r) => r.textContent), ["숙임", "옆 굽힘", "돌림", "굽힘", "벌림", "비틀기", "굽힘", "굽힘"]);  // 관절 이름은 고르기 칸, 칸은 축만(12-16 반응형: 한 줄 슬라이더)
  assert.deepEqual(els["synth-g-joint"].kids.map((r) => r.kids[0].ariaLabel), ["목 숙임", "목 옆 굽힘", "목 돌림",
    "오른쪽 어깨 굽힘", "오른쪽 어깨 벌림", "오른쪽 어깨 비틀기", "왼쪽 팔꿈치 굽힘", "오른쪽 팔꿈치 굽힘"]);  // 화면 읽기는 온 이름
  assert.equal(canvasEl().ariaLabel, "미리보기 · 몸 방향 0 · 내려다보는 각 20");  // 두 값은 슬라이더 없이 그림 끌기로 함께
  assert.ok(["synth-g-turn", "synth-g-camera", "synth-b-dist_from", "synth-dist-v"].every((id) => !(id in els)));  // 카메라 거리 칸 없음
  assert.equal(slider("neck_0")[1].disabled, true);  // 결과가 올 때까지 관절 칸은 꺼 둔다(자세 기본값)
  assert.equal(slider("size")[1].disabled, true);  // 배경이 없으면 크기는 쓰이지 않는다
  assert.equal(els["synth-bg-name"].textContent, "없음");
  assert.equal(slider("elbow_r")[1].max, 150);  // 범위는 등록표에서
  assert.equal(els["synth-go"].disabled, true);
  assert.equal(els["synth-fix"].disabled, true);  // 관절이 비어 있으면 자연어 수정을 막는다(자세 기본값은 엔진만 안다)
  const sent = await done("p1");
  assert.ok(near(shots.at(-1), PV), String(shots.at(-1)));  // 사람 보기 = 깊이 그림을 사람 둘레로
  arcs.length = 0;
  els["synth-v-bg"].on.click();
  assert.deepEqual([els["synth-v-person"].ariaPressed, els["synth-v-bg"].ariaPressed], ["false", "true"]);
  await reply("/api/synth/previews/p1/preview.png", {});
  assert.equal(canvasEl().style.props["--ar"], "1");  // 그림 비율(512 × 512): main.css가 그림 자리 안에서 최대로(12-16 반응형)
  assert.match(sent.seq.tab, /^[a-z0-9]{16}$/);
  assert.deepEqual([sent.seq.n, sent.prompt, sent.values], [1, "낮", DRAFT]);
  assert.equal(slider("neck_0")[1].disabled, false);
  assert.equal(slider("neck_0")[0].value, "0.14");
  assert.equal(els["synth-go"].disabled, false);
  assert.equal(els["synth-err"].hidden, true);
  assert.equal(els["synth-fix"].disabled, false);
  assert.ok(["synth-dl", "synth-hud", "synth-seed", "synth-bg"].every((id) => !(id in els)));  // 받기 · 그림 위 값 · 시드 · 배경 목록 칸 없음(조각 18)
  assert.equal(arcs.length, 0);  // 배경 보기에서는 관절을 고치지 않는다
  assert.deepEqual(shots.at(-1), [0, 0, 512, 512]);  // 그림 전체
});

test("자세: 앞말을 누르면 그 첫 세부로 바로 미리보기(관절은 비움, 몸 방향은 그 자세의 정면), 세부를 누르면 그 자세, 되돌리기는 직전 값", async () => {
  els["synth-posture"].kids[2].on.click();  // 누움
  assert.deepEqual(texts("synth-sub"), ["등대고", "엎드림", "옆으로"]);
  assert.deepEqual(pressed("synth-sub"), ["true", "false", "false"]);
  assert.deepEqual(pressed("synth-posture"), ["false", "false", "true"]);
  assert.equal(els["synth-fix"].disabled, true);
  now = { ...DRAFT, posture: "lying_back", background: null, ...J };
  assert.deepEqual((await done("p2")).values, { ...DRAFT, posture: "lying_back" });
  assert.equal(els["synth-way"].hidden, true);
  els["synth-sub"].kids[2].on.click();  // 옆으로: 방향 줄이 생긴다
  now = { ...now, posture: "lying_side_l", head: 270 };
  assert.deepEqual((await done("p3a")).values, { ...DRAFT, posture: "lying_side_l", head: 270 });  // 누운 채 몸 앞이 카메라 쪽
  assert.deepEqual([els["synth-way"].hidden, texts("synth-way"), pressed("synth-way"), pressed("synth-sub")],
    [false, ["왼쪽", "오른쪽"], ["true", "false"], ["false", "false", "true"]]);
  els["synth-sub"].kids[2].on.click();  // 이미 옆으로
  assert.equal(waiting("/api/synth/preview"), 0);
  els["synth-way"].kids[1].on.click();
  now = { ...now, posture: "lying_side", head: 90 };
  assert.deepEqual((await done("p3")).values, { ...DRAFT, posture: "lying_side", head: 90 });
  els["synth-posture"].kids[1].on.click();  // 앉음
  assert.deepEqual(texts("synth-sub"), ["의자", "바닥"]);
  now = { ...now, posture: "sit_chair", head: 0 };
  assert.deepEqual((await done("p4")).values, { ...DRAFT, posture: "sit_chair" });  // 직전 자세의 방향이 남지 않는다
  els["synth-posture"].kids[1].on.click();  // 이미 앉음
  assert.equal(waiting("/api/synth/preview"), 0);
  assert.equal(els["synth-undo"].disabled, false);
  els["synth-undo"].on.click();
  now = { ...now, posture: "lying_side", head: 90 };
  assert.deepEqual((await done("p5")).values, { ...DRAFT, ...J, posture: "lying_side", head: 90 });
});

test("늦게 온 앞 요청의 답은 버린다(마지막으로 보낸 것만 쓴다)", async () => {
  els["synth-v-person"].on.click();
  await reply("/api/synth/previews/p5/depth.png", {});
  for (const v of [30, 35]) {
    tilt(v);
    timers.pop()();
  }
  assert.equal(wait("/api/synth/preview"), 90000);  // 엔진 첫 기동(서버 START_S 60 + PREVIEW_S 10)까지. 15초면 첫 그림이 늘 끊긴다(12-16 실측 20.9초)
  await reply("/api/synth/preview", { id: "old", status: "done", result: result(), reason: null, detail: null });
  assert.equal(pending.filter((p) => p.url.includes("/previews/")).length, 0);  // 옛 답으로는 그림을 받지 않는다
  now = { ...now, pitch: 35 };
  const sent = await done("p7");
  assert.deepEqual([sent.seq.n, sent.values.pitch], [8, 35]);
});

test("[사람]에서 점 밖을 끌면: 가로 = 몸 방향(한 바퀴 돌아감) · 세로 = 내려다보는 각(범위에서 멈춤), 끄는 동안 뼈대만, 떼면 미리보기", async () => {
  const c = canvasEl();
  timers.length = 0;
  c.on.pointerdown(ev({ pointerId: 1, clientX: 990, clientY: 10 }));
  drawn.length = 0;
  c.on.pointermove(ev({ pointerId: 1, clientX: 890, clientY: -40 }));  // 왼쪽 100px(폭 1000에 360도) · 위로 50px(높이 500에 89도)
  assert.deepEqual([seen("head"), seen("pitch")], ["54", "44"]);
  assert.equal(drawn.length, 19);  // 다시 투영한 COCO 뼈대 선 19개
  c.on.pointermove(ev({ pointerId: 1, clientX: -5000, clientY: -5000 }));
  assert.deepEqual([seen("head"), seen("pitch")], ["94", "89"]);
  assert.equal(waiting("/api/synth/preview") + timers.length, 0);
  c.on.pointerup(ev({ pointerId: 1 }));
  timers.pop()();
  now = { ...now, head: 94, pitch: 89 };
  const sent = await done("p8");
  assert.deepEqual([sent.values.head, sent.values.pitch], [94, 89]);
  c.on.pointerdown(ev({ pointerId: 3, clientX: 990, clientY: 10 }));  // 누르기만 하고 떼면 보내지 않는다
  c.on.pointerup(ev({ pointerId: 3 }));
  assert.equal(timers.length, 0);
  els["synth-v-bg"].on.click();
  await reply("/api/synth/previews/p8/preview.png", {});
});

test("휠 · 두 손가락 · +/-는 그림 확대(누른 자리 그대로, 8배까지), 카메라는 그대로. [배경] 보기의 끌기 · 화살표는 위치라 배경이 없으면 아무것도 안 바꾼다", async () => {
  const c = canvasEl(), shot = () => shots.at(-1);
  timers.length = 0;
  const wheel = ev({ deltaY: -100, clientX: 500, clientY: 250 });
  c.on.wheel(wheel);  // 가운데에서 굴려 올리면 확대
  assert.ok(wheel.prevented);
  const s = shot();
  assert.ok(s[2] < 512 && near([s[0] + s[2] / 2, s[1] + s[3] / 2], [256, 256]), String(s));  // 가운데는 그대로
  c.on.wheel(ev({ deltaY: -100, clientX: 0, clientY: 0 }));  // 왼쪽 위 모서리에서 더: 그 자리의 점은 그대로
  assert.ok(near(shot().slice(0, 2), s.slice(0, 2)) && shot()[2] < s[2], String(shot()));
  for (let i = 0; i < 40; i++) c.on.wheel(ev({ deltaY: -100, clientX: 500, clientY: 250 }));
  assert.ok(Math.abs(shot()[2] - 64) < 1e-6, String(shot()));  // 8배까지
  for (let i = 0; i < 40; i++) c.on.wheel(ev({ deltaY: 100, clientX: 500, clientY: 250 }));
  assert.deepEqual(shot(), [0, 0, 512, 512]);  // 굴려 내리면 전체까지
  assert.equal(ours() + timers.length, 0);  // 서버 일 없음
  c.on.pointerdown(ev({ pointerId: 1, clientX: 450, clientY: 250 }));
  c.on.pointerdown(ev({ pointerId: 2, clientX: 550, clientY: 250 }));
  c.on.pointermove(ev({ pointerId: 2, clientX: 650, clientY: 250 }));  // 벌리면 확대(손가락 사이 100 -> 200 = 2배), 가운데를 따라감
  assert.ok(near(shot(), [115.2, 128, 256, 256]), String(shot()));
  assert.deepEqual(["head", "pitch"].map(seen), ["94", "89"]);  // 두 손가락은 카메라를 바꾸지 않는다
  c.on.pointerup(ev({ pointerId: 2 }));
  c.on.pointerup(ev({ pointerId: 1 }));
  assert.equal(ours() + timers.length, 0);
  for (const key of ["ArrowDown", "ArrowRight"]) {
    const k = ev({ key });
    c.on.keydown(k);
    assert.deepEqual([k.prevented, seen("head"), seen("pitch"), timers.length], [true, "94", "89", 0], key);
  }
  for (const [key, w] of [["+", 204.8], ["-", 256]]) {  // 가운데를 두고 1.25배
    const k = ev({ key });
    c.on.keydown(k);
    assert.ok(k.prevented && Math.abs(shot()[2] - w) < 1e-6, `${key} ${shot()}`);
  }
  const other = ev({ key: "a" });
  c.on.keydown(other);
  assert.equal(other.prevented, false);
  c.on.pointerdown(ev({ pointerId: 3, clientX: 500, clientY: 250 }));  // 배경이 없으면 끌기(위치)는 안 함
  c.on.pointermove(ev({ pointerId: 3, clientX: 600, clientY: 300 }));
  c.on.pointerup(ev({ pointerId: 3 }));
  assert.deepEqual(["head", "pitch"].map(seen), ["94", "89"]);
  assert.equal(els["synth-state"].textContent, "위치는 배경을 고른 뒤에 옮깁니다");
  els["synth-v-person"].on.click();
  await reply("/api/synth/previews/p8/depth.png", {});
  tilt(88);
  timers.pop()();
  timers.length = 0;
  now = { ...now, head: 94, pitch: 88 };
  const sent = await done("p9");
  assert.deepEqual([sent.values.head, sent.values.pitch, sent.values.dist, sent.values.x, sent.values.y], [94, 88, 4, 0.5, 0.8]);  // 위치 그대로
  els["synth-v-bg"].on.click();
  await reply("/api/synth/previews/p9/preview.png", {});
  assert.deepEqual(shot(), [0, 0, 512, 512]);  // 보기를 바꾸면 확대는 처음으로
});

test("[사람] 보기: 깊이 그림을 사람 둘레로 크게, 뼈대 · 관절 점은 여기서만", async () => {
  arcs.length = 0;
  drawn.length = 0;
  els["synth-v-person"].on.click();
  assert.deepEqual([els["synth-v-bg"].ariaPressed, els["synth-v-person"].ariaPressed], ["false", "true"]);
  await reply("/api/synth/previews/p9/depth.png", {});
  assert.ok(near(shots.at(-1), PV), String(shots.at(-1)));  // 렌더 px의 사람 둘레(상자 1.3배, 캔버스 비율)
  assert.ok(arcs.length >= 11, String(arcs.length));  // 끌 수 있는 관절 점(눈 · 귀 뺌)
  assert.ok(drawn.length >= 19, String(drawn.length));  // 뼈대 선
  els["synth-v-person"].on.click();  // 이미 사람 보기: 그림을 다시 받지 않는다
  assert.equal(ours(), 0);
});

test("사람 보기는 그림 자리를 꽉 채운다: 캔버스 비율 = 자리 비율, 배경 보기는 그림 비율 그대로", async () => {
  const box = els["synth-box"], c = canvasEl();
  const go = async (id) => {  // 보기를 바꾸고 그 그림까지 받는다
    els[id].on.click();
    await reply(pending.find((p) => p.url.startsWith("/api/synth/previews/")).url, {});
  };
  box.clientHeight = 500;
  onBox();
  assert.deepEqual([c.width / c.height, Number(c.style.props["--ar"])], [2, 2]);
  await go("synth-v-bg");
  assert.equal(c.width / c.height, 1);  // 시험 그림 512 × 512
  box.clientHeight = 1000;
  await go("synth-v-person");
  assert.equal(c.width / c.height, 1);
});

test("관절 점: 누르기만 하면 그 점을 움직이는 관절을 고르고, 끌면 부모 관절에서 손가락까지 선, 떼면 끌기 1번", async () => {
  const c = canvasEl(), wrist = client("right_wrist");
  timers.length = 0;
  c.on.pointerdown(ev({ pointerId: 1, ...wrist }));
  c.on.pointerup(ev({ pointerId: 1 }));
  assert.equal(els["synth-joint"].value, "팔꿈치");
  assert.deepEqual([els["synth-side"].hidden, texts("synth-side"), pressed("synth-side"), els["synth-side"].kids.map((b) => Boolean(b.disabled))], [false, ["왼쪽", "오른쪽"], ["false", "true"], [false, false]]);
  assert.deepEqual(els["synth-g-joint"].kids.map((r) => r.hidden), [true, true, true, true, true, true, true, false]);
  assert.equal(ours() + timers.length, 0);
  c.on.pointerdown(ev({ pointerId: 2, ...client("right_elbow") }));
  c.on.pointerup(ev({ pointerId: 2 }));
  assert.equal(els["synth-joint"].value, "어깨");
  c.on.pointerdown(ev({ pointerId: 3, ...wrist }));
  drawn.length = 0;
  c.on.pointermove(ev({ pointerId: 3, clientX: wrist.clientX + 30, clientY: wrist.clientY - 20 }));
  assert.equal(drawn.length, 20);  // 뼈대 19 + 어깨 -> 손가락 선 하나(카메라 값은 그대로)
  assert.equal(seen("head"), "94");
  assert.equal(ours() + timers.length, 0);
  c.on.pointerup(ev({ pointerId: 3 }));
  now = { ...now, shoulder_r_0: 40, elbow_r: 60 };
  assert.equal(wait("/api/synth/drag"), 90000);
  const sent = await done("p10");
  assert.deepEqual([sent.preview, sent.point, sent.seq.n], ["p9", "right_wrist", 11]);
  assert.deepEqual(sent.values, { ...DRAFT, ...J, posture: "lying_side", pitch: 88, head: 94 });
  const p = F.a.kp[F.a.kp_names.indexOf("right_wrist")];  // 렌더 px로 끌고 배경 px로 보낸다(이 결과는 배경 없음 = 같은 값)
  const want = [p[0] + 30 * PV[2] / 1000, p[1] - 20 * PV[3] / 500];
  assert.ok(Math.hypot(sent.xy[0] - want[0], sent.xy[1] - want[1]) < 1e-6, String(sent.xy));
  assert.equal(slider("shoulder_r_0")[0].value, "40");  // 엔진이 새로 정한 관절 값
  assert.equal(slider("elbow_r")[0].value, "60");
  c.on.pointerdown(ev({ pointerId: 4, ...client("right_ankle") }));  // 놓은 뒤 뗄 때 취소되면 보내지 않는다
  c.on.pointermove(ev({ pointerId: 4, clientX: 10, clientY: 10 }));
  c.on.pointercancel(ev({ pointerId: 4 }));
  assert.equal(ours() + timers.length, 0);
});

test("끌기 답을 기다리는 동안 다른 칸을 바꾸면 미리보기를 미루고, 답이 오면 끌기가 정한 관절 + 바꾼 칸으로 한 번 보낸다", async () => {
  const c = canvasEl(), wrist = client("right_wrist");
  timers.length = 0;
  c.on.pointerdown(ev({ pointerId: 1, ...wrist }));  // (가) 카메라를 끄는 중에 끌기 답이 옴
  c.on.pointermove(ev({ pointerId: 1, clientX: wrist.clientX + 30, clientY: wrist.clientY - 20 }));
  c.on.pointerup(ev({ pointerId: 1 }));
  assert.equal(waiting("/api/synth/drag"), 1);
  c.on.pointerdown(ev({ pointerId: 2, clientX: 990, clientY: 10 }));
  c.on.pointermove(ev({ pointerId: 2, clientX: 940, clientY: 10 }));  // 몸 방향 94 - 18 = 76
  now = { ...now, shoulder_r_0: 50, elbow_r: 70 };
  await done("p10a");
  assert.equal(slider("shoulder_r_0")[0].value, "50");  // 끌기가 정한 관절
  assert.equal(seen("head"), "76");  // 보낸 뒤 바꾼 칸은 지금 값
  c.on.pointerup(ev({ pointerId: 2 }));
  timers.pop()();
  now = { ...now, head: 76 };
  const sent = await done("p10b");
  assert.deepEqual([sent.values.head, sent.values.shoulder_r_0, sent.values.elbow_r], [76, 50, 70]);
  c.on.pointerdown(ev({ pointerId: 3, ...wrist }));  // (나) 끌기 답 전에 카메라를 떼고 0.2초가 지남
  c.on.pointermove(ev({ pointerId: 3, clientX: wrist.clientX - 30, clientY: wrist.clientY }));
  c.on.pointerup(ev({ pointerId: 3 }));
  c.on.pointerdown(ev({ pointerId: 4, clientX: 990, clientY: 10 }));
  c.on.pointermove(ev({ pointerId: 4, clientX: 940, clientY: 10 }));  // 76 -> 58
  c.on.pointerup(ev({ pointerId: 4 }));
  timers.pop()();
  assert.equal(waiting("/api/synth/preview"), 0);  // 끌기 답을 기다린다
  now = { ...now, shoulder_r_0: 20, elbow_r: 30 };
  await done("p10c");
  assert.equal(waiting("/api/synth/preview"), 1);  // 답이 오면 바로 한 번
  now = { ...now, head: 58 };
  const again = await done("p10d");
  assert.deepEqual([again.values.head, again.values.shoulder_r_0, again.values.elbow_r], [58, 20, 30]);
  assert.equal(slider("shoulder_r_0")[0].value, "20");
});

test("관절 점은 보이는 그림 = 지금 칸 값이고 기다리는 요청이 없을 때만 잡고, 끄는 중에 답이 오면 그 끌기는 그만", async () => {
  const c = canvasEl(), wrist = client("right_wrist");
  const tryJoint = (id) => {  // 손목을 잡아 끌어 본다(관절이 아니면 카메라로 끌린다)
    c.on.pointerdown(ev({ pointerId: id, ...wrist }));
    c.on.pointermove(ev({ pointerId: id, clientX: wrist.clientX + 50, clientY: wrist.clientY }));
    c.on.pointerup(ev({ pointerId: id }));
  };
  timers.length = 0;
  els["synth-posture"].kids[1].on.click();  // (가) 자세를 바꿔 미리보기를 기다리는 중
  tryJoint(1);
  assert.equal(waiting("/api/synth/drag"), 0);
  assert.equal(seen("head"), "18");  // 카메라로 끌렸다(새 자세의 정면 0 + 18)
  timers.pop()();
  await reply("/api/synth/preview", { id: "old", status: "done", result: result(), reason: null, detail: null });  // 앞 요청(버림)
  now = { ...now, posture: "sit_chair", head: 18 };
  await done("p10e");
  c.on.pointerdown(ev({ pointerId: 2, clientX: 990, clientY: 10 }));  // (나) 카메라를 바꾼 미리보기가 실패: 그림은 옛 카메라
  c.on.pointermove(ev({ pointerId: 2, clientX: 990, clientY: 60 }));  // 내려다봄 88 -> 79
  c.on.pointerup(ev({ pointerId: 2 }));
  timers.pop()();
  await reply("/api/synth/preview", { id: null, status: "failed", result: null, reason: "엔진 오류", detail: "사람이 화면에 없습니다" });
  tryJoint(3);
  assert.equal(waiting("/api/synth/drag"), 0);
  timers.pop()();
  now = { ...now, pitch: 79, head: 36 };
  await done("p10f");
  c.on.pointerdown(ev({ pointerId: 4, ...wrist }));  // (다) 관절을 잡은 채 키로 각을 바꿈: 그 미리보기의 답이 오면 끌기를 그만둔다
  c.on.keydown(ev({ key: "ArrowUp" }));
  timers.pop()();
  now = { ...now, pitch: 80 };
  await done("p10g");
  c.on.pointermove(ev({ pointerId: 4, clientX: wrist.clientX + 50, clientY: wrist.clientY }));
  c.on.pointerup(ev({ pointerId: 4 }));
  assert.equal(ours() + timers.length, 0);
  c.on.pointerdown(ev({ pointerId: 5, ...wrist }));  // (라) 관절을 잡은 채 키, 그 미리보기를 보내기 전에 뗌: 끌기는 보내지 않는다
  c.on.keydown(ev({ key: "ArrowUp" }));
  c.on.pointermove(ev({ pointerId: 5, clientX: wrist.clientX + 50, clientY: wrist.clientY }));
  c.on.pointerup(ev({ pointerId: 5 }));
  assert.equal(ours(), 0);
  timers.pop()();
  now = { ...now, pitch: 81 };
  assert.equal((await done("p10g2")).values.pitch, 81);
  const p = F.a.kp[F.a.kp_names.indexOf("right_wrist")];  // (마) 관절을 잡은 채 휠로 확대: 손가락 아래 점은 그대로라 목표가 튀지 않는다
  c.on.pointerdown(ev({ pointerId: 6, ...wrist }));
  c.on.wheel(ev({ deltaY: -100, ...wrist }));
  c.on.pointermove(ev({ pointerId: 6, clientX: wrist.clientX, clientY: wrist.clientY + 10 }));
  c.on.pointerup(ev({ pointerId: 6 }));
  now = { ...now, shoulder_r_0: 12 };
  const sent = await done("p10g3", { place: { k: 2, t: [10, 20] } });  // 다음 시험: 렌더 -> 배경이 항등이 아닌 결과
  const v = shots.at(-1);  // 확대한 자리(새 그림에도 확대는 그대로)
  assert.ok(v[2] < PV[2], String(v));
  assert.ok(Math.hypot(sent.xy[0] - p[0], sent.xy[1] - (p[1] + 10 * v[3] / 500)) < 1e-6, `${sent.xy} ${v}`);
  c.on.wheel(ev({ deltaY: 100, clientX: 500, clientY: 250 }));  // 한 칸 되돌리면 기본 자리(사람 보기는 더 굴리면 축소, 조각 52)
  assert.ok(near(shots.at(-1), PV), String(shots.at(-1)));
});

test("[사람] 보기 축소(조각 52): 굴려 내리면 기본 자리보다 4배 넓게까지, 기본 자리(사람 둘레)는 늘 다 보임", () => {
  const c = canvasEl(), shot = () => shots.at(-1);
  assert.equal(els["synth-v-person"].ariaPressed, "true");
  assert.ok(near(shot(), PV), String(shot()));
  const middle = (v) => [v[0] + v[2] / 2, v[1] + v[3] / 2];
  c.on.wheel(ev({ deltaY: 100, clientX: 500, clientY: 250 }));  // 가운데에서 굴려 내리면 축소: 가운데는 그대로
  assert.ok(shot()[2] > PV[2] && near(middle(shot()), middle(PV)), String(shot()));
  const inside = () => shot()[0] <= PV[0] + 1e-6 && shot()[1] <= PV[1] + 1e-6 && shot()[0] + shot()[2] >= PV[0] + PV[2] - 1e-6
    && shot()[1] + shot()[3] >= PV[1] + PV[3] - 1e-6;
  c.on.wheel(ev({ deltaY: 100, clientX: 0, clientY: 0 }));  // 모서리에서 더: 사람 둘레는 화면 밖으로 나가지 않는다
  assert.ok(inside(), String(shot()));
  for (let i = 0; i < 40; i++) c.on.wheel(ev({ deltaY: 100, clientX: 900, clientY: 400 }));
  assert.ok(Math.abs(shot()[2] - 4 * PV[2]) < 1e-6 && inside(), String(shot()));  // 4배까지
  const k = ev({ key: "+" });
  c.on.keydown(k);  // +/-도 같은 범위
  assert.ok(k.prevented && Math.abs(shot()[2] - 3.2 * PV[2]) < 1e-6, String(shot()));
  for (let i = 0; i < 40; i++) c.on.wheel(ev({ deltaY: -100, clientX: 500, clientY: 250 }));
  assert.ok(Math.abs(shot()[2] - PV[2] / 8) < 1e-6, String(shot()));  // 확대는 그대로 8배까지
  for (let i = 0; i < 40; i++) c.on.wheel(ev({ deltaY: 100, clientX: 500, clientY: 250 }));
  els["synth-v-bg"].on.click();  // 보기를 바꾸면 처음으로
  els["synth-v-person"].on.click();
  assert.equal(els["synth-v-person"].ariaPressed, "true");
});

test("관절 끌기 목표 = 점 자리 + 움직인 만큼(점 옆을 눌러도 점이 손가락 자리로 튀지 않는다)", async () => {
  const c = canvasEl(), wrist = client("right_wrist"), p = F.a.kp[F.a.kp_names.indexOf("right_wrist")];
  timers.length = 0;
  c.on.pointerdown(ev({ pointerId: 1, clientX: wrist.clientX + 15, clientY: wrist.clientY }));  // 점 오른쪽 15 CSS px
  c.on.pointermove(ev({ pointerId: 1, clientX: wrist.clientX + 15, clientY: wrist.clientY + 10 }));  // 아래로 10 CSS px
  c.on.pointerup(ev({ pointerId: 1 }));
  now = { ...now, shoulder_r_0: 10 };
  const sent = await done("p10h");
  assert.equal(sent.point, "right_wrist");  // 렌더 px로 끌고 배경 px(× 2 + [10, 20])로 보낸다
  assert.ok(Math.hypot(sent.xy[0] - (p[0] * 2 + 10), sent.xy[1] - ((p[1] + 10 * PV[3] / 500) * 2 + 20)) < 1e-6, String(sent.xy));
});

test("고른 관절의 슬라이더: 끄는 동안은 흐리게만, 떼면 미리보기. [관절 처음대로]는 관절을 비워 보낸다", async () => {
  const shown = () => Object.keys(J).filter((k) => !slider(k).row.hidden);
  const part = (name) => { els["synth-joint"].value = name; els["synth-joint"].on.change(); };
  part("팔꿈치");
  assert.deepEqual(shown(), ["elbow_r"]);  // 고른 쪽(앞에서 고른 오른쪽)을 지킨다
  els["synth-side"].kids[0].on.click();
  assert.deepEqual([shown(), pressed("synth-side")], [["elbow_l"], ["true", "false"]]);
  part("목");
  assert.deepEqual([els["synth-side"].kids.map((b) => Boolean(b.disabled)), pressed("synth-side")], [[true, true], ["false", "false"]]);
  part("팔꿈치");
  assert.deepEqual(shown(), ["elbow_l"]);  // 좌우 없는 관절을 거쳐도 그 쪽
  part("어깨");  // 이 등록표에는 오른쪽 어깨뿐
  assert.deepEqual(shown(), ["shoulder_r_0", "shoulder_r_1", "shoulder_r_2"]);
  assert.deepEqual([els["synth-side"].kids.map((b) => Boolean(b.disabled)), pressed("synth-side")], [[true, false], ["false", "true"]]);  // 없는 왼쪽만 꺼짐
  drawn.length = 0;
  const bar = slider("shoulder_r_0")[1];  // -60 ~ 180: 막대 가운데가 0도(정자세)
  assert.deepEqual([bar.min, bar.max, bar.className, slider("elbow_r")[1].className, slider("size")[1].className || ""].map(String), ["-1", "1", "mid", "zero", ""]);
  bar.value = "0";
  bar.on.input();
  assert.equal(slider("shoulder_r_0")[0].value, "0");
  bar.on.keydown(ev({ key: "ArrowLeft" }));  // 화살표는 1도씩
  assert.equal(slider("shoulder_r_0")[0].value, "-1");
  assert.ok(Math.abs(Number(bar.value) + 1 / 60) < 1e-9, bar.value);
  assert.deepEqual([Number(bar.style.props["--v"]), Number(bar.style.props["--from"])].map((v) => v.toFixed(3)), ["0.500", "0.492"]);  // 가운데에서 손잡이까지 채운다
  drawn.length = 0;
  timers.length = 0;
  bar.value = "0.5";
  bar.on.input();
  assert.equal(slider("shoulder_r_0")[0].value, "90");
  assert.equal(drawn.length, 0);
  assert.equal(waiting("/api/synth/preview"), 0);
  slider("shoulder_r_0")[1].on.change();
  timers.pop()();
  now = { ...now, shoulder_r_0: 90 };
  assert.equal((await done("p11")).values.shoulder_r_0, 90);
  els["synth-reset"].on.click();
  now = { ...now, ...J };
  const sent = await done("p12");
  assert.ok(Object.keys(J).every((k) => !(k in sent.values)), JSON.stringify(sent.values));
  assert.equal(slider("shoulder_r_0")[0].value, "-5.67");
});

test("자연어 수정: 지금 값과 글을 보내고 답의 값으로 칸을 바꾼 뒤 미리보기, 거절 문구는 글자 그대로", async () => {
  document.getElementById("synth-text").value = " 오른팔을 머리 위로 ";  // 누를 때 처음 찾는 요소
  const go = els["synth-edit"].on.submit({ preventDefault() {} });
  assert.equal(els["synth-fix"].disabled, true);
  const before = { ...now };
  delete before.background;
  const sent = await reply("/api/synth/edit", { values: { ...before, shoulder_r_0: 170 }, note: "<b>올렸습니다</b>" });
  await go;
  assert.deepEqual(sent, { text: "오른팔을 머리 위로", values: before });
  assert.equal(els["synth-note"].textContent, "<b>올렸습니다</b>");
  assert.equal(slider("shoulder_r_0")[0].value, "170");
  assert.equal(els["synth-fix"].disabled, false);
  const next = await reply("/api/synth/preview", { id: null, status: "failed", result: null, reason: "엔진 오류",
    detail: "사람 상자가 배경보다 큽니다(size를 줄이거나 큰 배경)" });
  assert.equal(next.values.shoulder_r_0, 170);
  assert.equal(els["synth-err"].textContent, "엔진 오류: 사람 상자가 배경보다 큽니다(size를 줄이거나 큰 배경)");
  els["synth-text"].value = "다시";
  const again = els["synth-edit"].on.submit({ preventDefault() {} });
  await reply("/api/synth/edit", { detail: "Claude 답이 형식에 맞지 않습니다" }, 502);
  await again;
  assert.equal(els["synth-err"].textContent, "Claude 답이 형식에 맞지 않습니다");
  els["synth-undo"].on.click();  // 자연어 수정 직전 값으로
  const back = await done("p13");
  assert.equal(back.values.shoulder_r_0, -5.67);
  assert.equal(els["synth-err"].hidden, true);
});

test("쓴 자세(조각 18): 시작 화면을 열 때마다 목록을 받아 펼친다. 카드 = 자세 그림(사람 쪽만) · 아래 기능 단추(시간은 없음), 즐겨찾기 먼저 · 만든 차례(새것부터), 누르면 그 값으로 자세 칸", async () => {
  step("start");
  const USE = [{ values: { ...DRAFT, posture: "lying_back", seed: 4, head: 200, background: "bg.png", ...J }, count: 1, shot: "5a".repeat(20), box: [100, 200, 200, 260],
    kinds: { "내려받기": 1 }, first: "2026-12-01T10:00:00+00:00", last: "2026-12-11T10:00:00+00:00" },
  { values: { ...DRAFT, seed: 8, dist: 9 }, count: 5, kinds: { "양산": 4, "내려받기": 1 }, first: "2026-12-02T10:05:00+00:00",
    last: "2026-12-05T10:00:00+00:00" }];
  await reply("/api/synth", SETUP({ used: USE }));
  assert.equal(waiting("/api/synth/preview"), 0);
  const list = () => els["synth-used"].kids, words = (b) => b.kids.map((k) => k.textContent);
  assert.deepEqual(list().map((c) => c.kids[0].ariaLabel), ["일어섬", "누움 · 등대고"], "만든 차례(새것부터)");  // 화면 읽기용
  assert.deepEqual(list().map((c) => words(c.kids[0])), [["일어섬"], [undefined]], "그림이 아직 없는 줄만 그림 자리에 자세 이름");
  const SHOT = `/api/synth/used/${"5a".repeat(20)}.png`, n = shots.length;
  await reply(SHOT, {});
  assert.deepEqual(shots.slice(n).map((s) => s.map(Math.round)), [[85, 181, 130, 98]]);  // 사람 상자의 1.3배(카드 비율)
  list()[0].kids[0].on.click();
  assert.equal(globalThis.location.hash, "#design/detect/pose");
  await settle();
  const saved = await reply("/api/synth/save", { ok: true });  // 하던 작업은 목록에 남는다
  assert.ok(/^[0-9a-f]{32}$/.test(saved.id) && saved.values.posture);
  step("pose");
  await reply("/api/synth", SETUP({ used: USE }));
  now = { ...DRAFT, seed: 8, background: null, ...J };
  assert.deepEqual((await done("p14")).values, { ...DRAFT, seed: 8 });  // 기록에 없는 관절은 비워 자세가 정하게, 거리는 늘 4
  assert.equal(els["synth-undo"].disabled, true);  // 다른 작업을 열었다: 앞 작업으로는 되돌리지 않음(목록에 있음)
});

test("Ctrl+Z = [되돌리기] 여러 단계: ① 자세 칸 · 글 칸 밖에서만, 키 연타 · 슬라이더 한 번 끌기는 한 단계", async () => {
  els["synth"].dataset.step = "pose";
  const ctrlZ = (target = canvasEl(), more = {}) => {
    const e = ev({ ctrlKey: true, code: "KeyZ", key: "z", target, ...more });
    for (const f of docOn.keydown || []) f(e);
    return e;
  };
  timers.length = 0;
  const base = { ...now };  // 쓴 자세를 불러온 뒤 값
  for (let i = 0; i < 3; i++) canvasEl().on.keydown(ev({ key: "ArrowRight" }));  // 키 세 번(몸 방향 +6)
  timers.pop()();
  timers.length = 0;
  now = { ...base, head: base.head + 6 };
  assert.equal((await done("u1")).values.head, base.head + 6);
  for (const v of ["30", "35"]) {  // 슬라이더 한 번 끌기(입력 두 번)
    slider("elbow_r")[1].value = v;
    slider("elbow_r")[1].on.input();
  }
  slider("elbow_r")[1].on.change();
  timers.pop()();
  timers.length = 0;
  now = { ...now, elbow_r: 35 };
  await done("u2");
  els["synth"].dataset.step = "run";
  assert.equal(ctrlZ().prevented, false, "① 칸이 아니면 브라우저 몫");
  els["synth"].dataset.step = "pose";
  els["scr-design"].hidden = true;
  assert.equal(ctrlZ().prevented, false, "다른 화면(① 칸이 숨음)");
  els["scr-design"].hidden = false;
  assert.equal(ctrlZ({ tagName: "TEXTAREA" }).prevented, false, "글 칸에서는 글 되돌리기");
  assert.equal(ctrlZ({ tagName: "INPUT", type: "text" }).prevented, false);
  assert.equal(waiting("/api/synth/preview"), 0);
  assert.ok(ctrlZ().prevented);  // 슬라이더 끌기 앞으로
  now = { ...now, elbow_r: base.elbow_r };
  assert.deepEqual([(await done("u3")).values.elbow_r, els["synth-undo"].disabled], [base.elbow_r, false]);
  assert.ok(ctrlZ({ tagName: "INPUT", type: "range" }).prevented);  // 키 세 번 앞으로(한꺼번에). 슬라이더에 초점이 있어도
  now = { ...base };
  const back = await done("u4");
  assert.deepEqual([back.values.head, back.values.elbow_r], [base.head, base.elbow_r]);
});

// 만들기(조각 8) -------------------------------------------------------------
const marks = () => els["synth-heads"].kids;  // 방향판의 각도 표: [각 단추, × 단추]
const on = () => marks().map((m) => m.kids[0].textContent);  // 고른 방향
const mark = (h) => marks().find((m) => m.kids[0].textContent === `${h}°`);
const type = (v) => { els["synth-head-new"].value = v; els["synth-head-new"].on.change(); };  // 더할 각도를 적는 칸
const drop = () => { while (waiting("/api/synth/preview")) take("/api/synth/preview"); };  // 답하지 않고 버림(더 새 보기가 대신함)
const cut = (h) => (mark(h) ? mark(h).kids[1].on.click() : type(h));  // 있으면 ×로 빼고 없으면 더함
const plan = () => els["synth-start"].title.replace(/^모두 /, "");  // 장 수: 시작 단추 툴팁 "모두 N장"(조각 80 장 수 줄 뺌)

test("② 조건(조각 16): 미리보기가 끝나기 전에 ②를 열면 카드 대신 ①로 줄, 미리보기가 끝나면 그때 카드를 채운다. ②는 쓴 자세를 받지 않는다", async () => {
  timers.length = 0;
  tilt(25);
  timers.pop()();  // 미리보기를 보냄
  const asked = waiting("/api/synth");
  step("cond");  // 단계 줄 ②를 누름(답이 오기 전)
  assert.deepEqual([els["synth-card"].hidden, waiting("/api/synth")], [true, asked]);
  now = { ...now, pitch: 25 };
  await done("c1");
  assert.equal(els["synth-card"].hidden, false);
  step("pose");
  await reply("/api/synth", SETUP());  // ①에 들어오면 쓴 자세를 새로 받는다
  pending.length = 0;  // 칸을 오가며 받던 그림(이 시험에서는 보지 않는다)
});

test("[다음: 조건](조각 16 · 18): 칸을 바꾼 직후 꺼짐, 누르면 ② 주소로만. 몸 방향은 기본 12개, ×로 빼면 초기화가 켜지고 하나는 남는다. 고른 수가 장 수", async () => {
  assert.equal(els["synth-go"].disabled, false);  // 앞 시험의 미리보기가 끝났고 그 뒤 칸을 안 바꿈
  timers.length = 0;
  tilt(30);
  assert.equal(els["synth-go"].disabled, true);  // 칸을 바꾼 직후
  timers.pop()();
  now = { ...now, pitch: 30 };
  await done("p15");
  assert.equal(els["synth-go"].disabled, false);
  els["synth-go"].on.click();
  assert.equal(location.hash, "#design/detect/cond");  // 카드는 화면 틀이 조건 칸을 열 때
  step("cond");
  assert.equal(els["synth-card"].hidden, false);
  await reply("/api/synth/previews/p15/preview.png", {});  // 조건 그림판은 배경 보기 그림(사람 보기였어도, 조각 18)
  assert.deepEqual(shots.at(-1), [0, 0, 512, 512]);
  assert.equal(els["synth-start"].textContent, "이대로 시작");  // 생성 꺼짐: 3D 묶음(시간 줄 없음)
  const base = () => els["synth-heads-reset"].disabled;
  assert.deepEqual([on(), base(), plan(), els["synth-dial"].hidden], [HEADS.map((h) => `${h}°`), true, "12장", false]);
  assert.equal(els["synth-start"].title, "모두 12장");  // 판은 늘 펼침, 기본이면 초기화 꺼짐(조각 37)
  assert.equal(els["synth-start"].disabled, false);
  cut("0");
  assert.deepEqual([base(), marks().length, plan()], [false, 11, "11장"]);  // 기본 각이 빠지면 초기화가 켜짐
  for (const h of HEADS.slice(2)) cut(h);
  cut("30");  // 하나는 남긴다
  assert.deepEqual([on(), mark("30").kids[1].hidden, plan(), els["synth-start"].disabled], [["30°"], true, "1장", false]);
  drop();  // 보던 0을 빼서 30을 봄(아래 몸 방향판 시험)
  for (const h of ["0", "90"]) {  // 더하면 그 방향 3D 보기를 보낸다(답은 아래 시험에서)
    cut(h);
    await reply("/api/synth/preview", { id: h, status: "cancelled" });
  }
  cut("30");
  assert.deepEqual([on(), plan()], [["0°", "90°"], "2장"]);
  assert.equal(els["synth-start"].disabled, false);
});

test("조건 칩(조각 18): 줄 앞에 행 제목, 칸마다 여러 개 고르고 하나는 남는다, 기본은 등록표 기본값, 줄 끝 [전체] 없음", () => {
  const chips = (i) => els["synth-cond"].kids[i].kids.slice(1);  // 앞 = 행 제목
  assert.equal(els["synth-cond"].hidden, false);  // 조건 줄은 ② 카드 안(조각 16, 옛 #synth-cond-box 없음)
  assert.deepEqual(els["synth-cond"].kids.map((r) => r.ariaLabel), ["날씨", "카메라"]);
  assert.deepEqual(els["synth-cond"].kids.map((r) => [r.kids[0].className, r.kids[0].textContent]), [["rt", "날씨"], ["rt", "카메라"]]);
  assert.deepEqual(chips(0).map((b) => [b.textContent, b.ariaPressed]), [["맑음", "true"], ["구름", "false"], ["비", "false"], ["눈", "false"]]);
  assert.deepEqual(els["synth-cond"].kids.map((r) => r.kids[0].kids.length), [0, 0]);  // 제목 옆 ×n 없음
  chips(0)[2].on.click();  // 비
  chips(0)[1].on.click();  // 구름
  chips(0)[0].on.click();  // 맑음 끔
  assert.deepEqual(chips(0).map((b) => b.ariaPressed), ["false", "true", "true", "false"]);
  chips(1)[0].on.click();  // 하나뿐인 RGB는 끄지 않는다
  assert.deepEqual(chips(1).map((b) => b.ariaPressed), ["true", "false"]);
  assert.equal(plan(), "2장");  // 생성 꺼짐: 조건은 장 수를 곱하지 않음
  assert.equal(waiting("/api/synth/look"), 0);  // 생성 꺼짐: 조건 보기 그림 없음
});

test("조건 눌러 보기(조각 18): 각을 더하면 그 보기로 3D 미리보기 1장(peek: 초안 · 칸 값 그대로), 기다리는 동안 뼈대, 늦게 온 앞 답은 버림. 그림판은 끌기 · 휠 · 키 없음", async () => {
  timers.length = 0;
  drawn.length = 0;
  const ok = (id) => ({ id, status: "done", result: result(), reason: null, detail: null });
  cut("30");  // 더함
  assert.equal(drawn.length, 19 + 14);  // 답을 기다리는 동안 다시 투영한 뼈대 + 열린 방향판의 사람
  assert.equal(wait("/api/synth/preview"), 90000);
  const sent = await reply("/api/synth/preview", ok("k1"));
  const { background, ...want } = { ...now, head: 30 };
  assert.deepEqual([sent.peek, sent.values, seen("head")], [true, want, "0"]);  // 칸 값은 그대로
  await reply("/api/synth/previews/k1/preview.png", {});
  assert.deepEqual(shots.at(-1), [0, 0, 512, 512]);
  const c = canvasEl(), w = ev({ deltaY: -100, clientX: 500, clientY: 250 }), k = ev({ key: "ArrowRight" });
  c.on.wheel(w);
  c.on.keydown(k);
  c.on.pointerdown(ev({ pointerId: 1, clientX: 990, clientY: 10 }));
  c.on.pointermove(ev({ pointerId: 1, clientX: 890, clientY: 10 }));
  c.on.pointerup(ev({ pointerId: 1 }));
  assert.deepEqual([w.prevented, k.prevented, seen("head"), timers.length, waiting("/api/synth/preview")],
    [false, false, "0", 0, 0]);
  cut("60");
  cut("120");  // 앞 요청의 답은 버린다
  await reply("/api/synth/preview", ok("k4"));
  assert.equal(pending.filter((p) => p.url.includes("/previews/k4/")).length, 0);
  assert.equal((await reply("/api/synth/preview", ok("k5"))).values.head, 120);
  await reply("/api/synth/previews/k5/preview.png", {});
  for (const h of ["30", "60", "120"]) cut(h);  // 다시 0 · 90(보던 120을 빼면 90으로)
  assert.equal((await reply("/api/synth/preview", { id: "k6", status: "cancelled" })).values.head, 90);
  assert.deepEqual([on(), waiting("/api/synth/preview"), els["synth-start"].disabled], [["0°", "90°"], 0, false]);
});

test("몸 방향판(조각 37 늘 펼침): 고리를 누르거나 숫자로 더하고, 표를 끌어 고치고, ×로 뺀다", async () => {
  timers.length = 0;
  const ring = els["synth-ring"], ghost = document.getElementById("synth-ghost");
  const spot = (deg, k = 1) => { const p = P.ringAt(deg, k); return ev({ clientX: p[0] * 1000, clientY: p[1] * 500, pointerId: 1, pointerType: "mouse" }); };
  const viewed = async () => (await reply("/api/synth/preview", { id: "v", status: "cancelled" })).values.head;
  const here = () => marks().filter((m) => m.kids[0].ariaCurrent === "true").map((m) => m.kids[0].textContent);
  const looks = (deg) => { const p = P.ringAt(deg, 0.82); assert.deepEqual(tip, [p[0] * 1000, p[1] * 500], `${deg}도를 봄`); };
  type("");
  type("가");
  assert.deepEqual([on(), waiting("/api/synth/preview")], [["0°", "90°"], 0]);  // 숫자가 아니면 그대로
  type("90");  // 숫자로 고르면 그 각을 본다
  assert.deepEqual([on(), await viewed(), els["synth-dial"].hidden], [["0°", "90°"], 90, false]);
  ring.on.pointermove(spot(47));
  assert.deepEqual([ghost.hidden, ghost.textContent], [false, "+45°"]);  // 누르면 더해질 각(5° 눈금)
  looks(45);  // 가운데 사람 · 점선도 가리키는 각으로
  ring.on.pointermove(spot(47, 0.3));  // 고리에서 먼 곳
  assert.equal(ghost.hidden, true);
  looks(90);
  ring.on.click(spot(47, 0.3));
  assert.deepEqual(on(), ["0°", "90°"]);
  ring.on.pointermove(spot(2));  // 이미 있는 각
  assert.equal(ghost.hidden, true);
  looks(0);
  ring.on.pointerleave();
  looks(90);
  mark("0").on.pointerenter();  // 표를 가리켜도
  looks(0);
  mark("0").on.pointerleave();
  looks(90);
  assert.equal(waiting("/api/synth/preview"), 0);  // 가리키기만: 서버 일 없음
  ring.on.click(spot(47));
  assert.deepEqual([on(), here(), await viewed()], [["0°", "45°", "90°"], ["45°"], 45]);  // 더하고 왼쪽 그림도 그 방향으로
  ring.on.click(spot(91));  // 있는 각을 누르면 그 방향을 보기만
  assert.deepEqual([on().length, here(), await viewed()], [3, ["90°"], 90]);
  for (const [v, want] of [["", null], ["가", null], ["-30", 330], ["372", 12], ["45°", 45]]) {  // 숫자 칸: 한 바퀴 돌려 0 ~ 359, 숫자가 아니면 그대로
    type(v);
    assert.equal(els["synth-head-new"].value, "");
    if (want !== null) assert.equal(await viewed(), want, v);
  }
  assert.deepEqual(on(), ["0°", "12°", "45°", "90°", "330°"]);
  const b = mark("45").kids[0];  // 표 끌기 = 각 고치기
  b.on.pointerdown(spot(47));
  b.on.pointermove({ ...spot(47), clientX: spot(47).clientX + 2 });  // 손떨림은 끌기가 아님
  assert.equal(b.textContent, "45°");
  b.on.pointermove(spot(62));
  assert.deepEqual([b.textContent, waiting("/api/synth/preview")], ["60°", 0]);  // 끄는 동안은 뼈대만
  b.on.pointermove(spot(92));  // 90은 이미 있어 건너뜀
  assert.equal(b.textContent, "60°");
  b.on.pointermove(spot(112));
  b.on.pointerup(spot(112));
  assert.deepEqual([on(), here(), await viewed()], [["0°", "12°", "90°", "110°", "330°"], ["110°"], 110]);
  mark("110").kids[0].on.pointerdown(spot(110));  // 누르기만 하면 그 방향 보기
  mark("110").kids[0].on.pointerup(spot(110));
  mark("110").kids[0].on.click();
  assert.equal(globalThis.focused, mark("110").kids[0]);  // 표를 다시 그려도 키보드 자리가 그 각에 남는다
  assert.equal(await viewed(), 110);
  const held = mark("110").kids[0];  // 끌다가 취소되면 그대로
  held.on.pointerdown(spot(110));
  held.on.pointermove(spot(150));
  assert.equal(held.textContent, "150°");
  held.on.pointercancel(spot(150));
  assert.deepEqual([Boolean(mark("110")), Boolean(mark("150")), await viewed()], [true, false, 110]);
  const torn = mark("110").kids[0];  // 끄는 사이 새 그림이 와서 표를 다시 그리면 그 끌기는 버린다(새 표는 올리기만 해서는 안 움직임)
  torn.on.pointerdown(spot(110));
  torn.on.pointermove(spot(150));
  boxes.get(els["synth-dial"])();
  const anew = mark("110").kids[0];
  assert.notEqual(anew, torn);
  anew.on.pointermove(spot(200));
  anew.on.pointerup(spot(200));
  assert.deepEqual([anew.textContent, on(), waiting("/api/synth/preview")], ["110°", ["0°", "12°", "90°", "110°", "330°"], 0]);
  cut("110");  // 보던 각을 빼면 남은 각 중 가장 가까운 쪽을 본다
  assert.deepEqual([on(), plan(), here(), await viewed()], [["0°", "12°", "90°", "330°"], "4장", ["90°"], 90]);
  looks(90);
  cut("12");  // 안 보던 각을 빼면 그림은 그대로
  assert.deepEqual([here(), waiting("/api/synth/preview")], [["90°"], 0]);
  type("12");
  assert.equal(await viewed(), 12);
  for (const [gone, to] of [["12", 0], ["0", 330]]) {  // 한 바퀴를 넘어서도 가까운 쪽
    cut(gone);
    assert.equal(await viewed(), to);
  }
  for (const h of ["0", "12"]) {
    type(h);
    await viewed();
  }
  for (let a = 101; a <= 130; a += 1) {  // 개수 제한 없음
    type(String(a));
    await viewed();
  }
  ring.on.click(spot(200));
  assert.equal(await viewed(), 200);
  assert.equal(on().length, 35);
  for (const m of marks()) {  // 몰려도 표는 늘 제 각 자리
    const p = P.ringAt(parseFloat(m.kids[0].textContent));
    assert.deepEqual([m.style.left, m.style.top], [`${p[0] * 100}%`, `${p[1] * 100}%`], m.kids[0].textContent);
  }
});

test("초기화 아이콘(조각 37): 추가한 각이 없으면 바로 12개로, 추가하거나 고친 각이 있으면 묻고 [초기화]일 때만", () => {
  const base = els["synth-heads-reset"], ask = els["synth-heads-dlg"], twelve = HEADS.map((h) => `${h}°`), n = on().length;
  ask.close();
  base.on.click();
  assert.deepEqual([ask.open, on().length], [true, n]);  // 묻는 동안 그대로
  ask.returnValue = "";  // [취소] · Esc
  ask.on.close();
  assert.equal(on().length, n);
  ask.returnValue = "ok";  // [초기화]
  base.on.click();
  assert.equal(ask.returnValue, "");  // 앞 답이 남아 Esc가 초기화로 읽히지 않게
  ask.returnValue = "ok";
  ask.on.close();
  assert.deepEqual([on(), base.disabled], [twelve, true]);
  assert.equal(mark("210").kids[0].ariaCurrent, "true");  // 보던 200이 빠졌으면 가장 가까운 각으로
  ask.close();
  cut("60");
  assert.equal(base.disabled, false);
  base.on.click();  // 빠진 것뿐: 묻지 않고 다시 12개
  assert.deepEqual([ask.open, on(), base.disabled, els["synth-start"].disabled], [false, twelve, true, false]);
  for (const h of HEADS) if (!["0", "90"].includes(h)) cut(h);  // 아래 시험의 자리로
  drop();
});

test("몸 방향 고침: 더하기 · 고치기 · 빼기마다 초기화가 켜지고, Ctrl+Z로 한 단계씩(초기화도) 되돌린다", async () => {
  const base = els["synth-heads-reset"], ask = els["synth-heads-dlg"], fresh = els["synth-head-new"];
  const twelve = HEADS.map((h) => `${h}°`), lit = () => String(base.disabled);  // 꺼짐 = 기본 12개
  const viewed = async () => (await reply("/api/synth/preview", { id: "v", status: "cancelled" })).values.head;
  const ctrlZ = (target = {}) => {
    const e = ev({ ctrlKey: true, code: "KeyZ", key: "z", target });
    for (const f of docOn.keydown) f(e);
    return e.prevented;
  };
  const spot = (deg) => { const p = P.ringAt(deg); return ev({ clientX: p[0] * 1000, clientY: p[1] * 500, pointerId: 1 }); };
  base.on.click();
  assert.deepEqual([on(), lit()], [twelve, "true"]);
  mark("90").kids[0].on.click();
  assert.equal(await viewed(), 90);
  type("45");  // 더하기: 기본 12개가 다 있어도 초기화가 켜짐
  assert.deepEqual([on().length, lit(), await viewed()], [13, "false", 45]);
  assert.equal(ctrlZ({ tagName: "TEXTAREA" }), false);  // 프롬프트 칸은 글 되돌리기
  fresh.value = "7";
  assert.equal(ctrlZ(Object.assign(fresh, { tagName: "INPUT", type: "text" })), false);  // 숫자를 적는 중
  fresh.value = "";
  assert.equal(on().length, 13);
  assert.equal(ctrlZ(fresh), true);  // 숫자로 더한 바로 뒤(빈 칸에 커서)
  assert.deepEqual([on(), lit(), await viewed()], [twelve, "true", 90]);  // 보던 방향도 앞으로
  const b = mark("90").kids[0];  // 고치기
  b.on.pointerdown(spot(90));
  b.on.pointermove(spot(105));
  b.on.pointerup(spot(105));
  assert.deepEqual([Boolean(mark("105")), Boolean(mark("90")), lit(), await viewed()], [true, false, "false", 105]);
  ctrlZ();
  assert.deepEqual([on(), lit(), await viewed()], [twelve, "true", 90]);
  cut("60");  // 빼기
  assert.deepEqual([on().length, lit()], [11, "false"]);
  ctrlZ();
  assert.deepEqual([on(), lit(), waiting("/api/synth/preview")], [twelve, "true", 0]);  // 뺄 때처럼 그림은 그대로
  for (const h of ["44", "45", "46"]) {
    type(h);
    await viewed();
  }
  base.on.click();
  assert.equal(ask.open, true);
  assert.equal(ctrlZ(), false);  // 묻는 동안은 아님
  ask.close();
  ask.returnValue = "ok";
  ask.on.close();
  assert.deepEqual([on(), await viewed()], [twelve, 60]);  // 보던 46이 빠져 가장 가까운 60으로
  ctrlZ();  // 초기화도 되돌린다
  assert.deepEqual([on().length, await viewed()], [15, 46]);
  const held = mark("46").kids[0];  // 겹친 표를 끌어도 손가락이 간 만큼
  held.on.pointerdown(spot(46));
  held.on.pointermove(spot(54));
  assert.equal(held.textContent, "55°");
  held.on.pointerup(spot(54));
  assert.deepEqual([Boolean(mark("55")), Boolean(mark("46")), await viewed()], [true, false, 55]);
  for (const h of ["44", "45", "55", ...HEADS.filter((o) => !["0", "90"].includes(o))]) cut(h);  // 아래 시험의 자리로
  drop();
  assert.deepEqual([on(), waiting("/api/synth/preview")], [["0°", "90°"], 0]);
});

test("[이대로 시작]: 보기 칸 대신 몸 방향 목록 · 자세 칸의 각 하나 · 키 비율 1 · 미리보기 id(장 수 칸 없음), 몸 칸은 결과의 관절까지 그대로. 진행 막대 · 끝나면 시트", async () => {
  timers.length = 0;
  els["synth-start"].on.click();
  const sent = await reply("/api/synth/batch", { id: "b1" }, 202);
  assert.deepEqual(["confirmed" in sent, sent.preview, "count" in sent], [false, "p15", false]);  // 확인 칸 없음
  assert.deepEqual(["samples" in sent, els["synth-samples"].hidden], [false, true]);  // 샘플 몸 방향은 생성 켜짐만(조각 62)
  const { pitch, dist, head, background, seed, ...body } = now;  // 보기 칸 3개는 방향 목록 · 각 하나로 바뀐다
  const { seed: fresh, ...config } = sent.config;
  assert.ok(Number.isInteger(fresh) && fresh >= 0 && fresh <= 9, String(fresh));  // 시작마다 새 시드(등록표 범위, 조각 18)
  assert.deepEqual(config, { ...body, heads: ["0", "90"], pitch_from: 30, pitch_step: 10, pitch_n: 1, dist_from: 4, dist_step: 1,
    dist_n: 1, weather: ["구름", "비"], camera: ["RGB"], scale: 1 });  // 조건 칩(등록표 순)
  assert.equal((await reply("/api/synth/save", { ok: true })).values.pitch, pitch);  // 시작한 값까지 저장(서버가 쓴 줄과 합침), 여기서부터 새 작업: 나가도 묻지 않음
  await reply("/api/synth", SETUP({ used: [{ values: DRAFT, count: 1, kinds: { "양산": 1 }, first: "2026-12-11T10:00:00+09:00",
    last: "2026-12-11T10:00:00+09:00" }] }));  // 방금 남은 '양산' 기록을 목록에
  assert.equal(els["synth-used"].kids.length, 1);
  assert.equal(els["synth-start"].disabled, true);  // 도는 동안
  await reply("/api/jobs/b1?after=0", { job: { id: "b1", status: "running", progress: 0.5, msg: "2/4" },
    events: [{ kind: "job", data: { state: "running" } }], more: false });
  assert.equal(els["synth-bar"].hidden, false);
  assert.equal(els["synth-bar"].value, 0.5);
  assert.ok(els["synth-batch-msg"].textContent.includes("2/4"));
  timers.pop()();  // 1초 뒤
  await reply("/api/jobs/b1?after=1", { job: { id: "b1", status: "done", progress: 1, msg: "4/4" }, more: false,
    events: [{ kind: "result", data: { files: [], result: { count: 4, files: { depth: 4, box: 4 }, ignored: [], warnings: [] } } }] });
  assert.ok(els["synth-batch-msg"].textContent.includes("4장"));
  await reply("/api/jobs/b1/image/sheet.png", {});
  assert.equal(els["synth-sheet"].hidden, false);
  assert.equal(timers.length, 0);  // 끝나면 더 묻지 않는다
  assert.equal(els["synth-start"].disabled, false);  // 다음 묶음
});

test("묶음 실패면 기록의 끝 줄", async () => {
  timers.length = 0;
  els["synth-start"].on.click();
  await reply("/api/synth/batch", { id: "b2" }, 202);
  await reply("/api/synth", SETUP());
  await reply("/api/jobs/b2?after=0", { job: { id: "b2", status: "failed", progress: null, msg: null, reason: "설정 · 입력 오류" },
    more: false, events: [{ kind: "stderr", data: { text: "Traceback\n사람 상자가 배경보다 큽니다(size를 줄이거나 큰 배경)" } }] });
  assert.equal(els["synth-batch-msg"].textContent, "설정 · 입력 오류: 사람 상자가 배경보다 큽니다(size를 줄이거나 큰 배경)");
  assert.equal(pending.filter((p) => p.url.includes("sheet")).length, 0);
});

test("카드가 열린 뒤 자세 · 배경을 바꾸면 두 버튼이 꺼지고, 새 미리보기가 끝나면 시트 줄을 다시 채우고 버튼이 켜진다. 확인 칸은 없다", async () => {
  timers.length = 0;
  assert.equal(els["synth-card"].hidden, false);
  els["synth-prompt"].value = "a person walking";
  els["synth-prompt"].on.change();  // 프롬프트는 미리보기 요청에 실려 초안에 저장된다(몸은 그대로)
  assert.equal((await done("p15b")).prompt, "a person walking");
  assert.equal(els["synth-start"].disabled, false);
  const steps = [["p16", () => els["synth-posture"].kids[2].on.click(), { posture: "lying_back" }],
    ["p18", () => pickBg("bg.png"), { background: "bg.png" }]];
  for (const [id, act, change] of steps) {
    assert.equal(els["synth-start"].disabled, false, id);
    act();
    assert.equal(els["synth-go"].disabled, true, id);  // 보이는 그림과 몸이 달라졌다
    assert.equal(els["synth-start"].disabled, true, id);
    els["synth-start"].disabled = false;  // 눌림이 와도 시작 처리기가 다시 본다
    els["synth-start"].on.click();
    assert.equal(waiting("/api/synth/batch"), 0, id);
    now = { ...now, ...change };
    await done(id, change.background ? { bg_size: [1280, 720] } : {});
    assert.equal(els["synth-start"].disabled, false, id);
  }
  assert.deepEqual([slider("size")[1].disabled, els["synth-bg-name"].textContent], [false, "bg.png"]);  // 배경이 있으면 크기를 쓴다
  assert.equal(els["synth-go"].disabled, false);
  assert.equal("synth-ok" in els, false);
});

test("사람 크기: 0.05 ~ 10, 슬라이더는 비율 눈금(작은 사람도 잘게), 칸 값은 크기 그대로. 자연스러운 크기에서 한 칸 올려도 늘 커진다", async () => {
  const [out, input] = slider("size");
  assert.ok(near([input.min, input.max].map(Number), [Math.log(0.05), Math.log(10)]), `${input.min} ${input.max}`);
  assert.ok(Math.abs(input.value - Math.log(0.3)) < 1e-9, String(input.value));
  const put = (v) => {
    input.value = String(v);
    input.on.input();
    return Number(out.value);
  };
  assert.deepEqual([put(Math.log(10)), put(Math.log(0.05)), put(Math.log(2))], [10, 0.05, 2]);
  for (let at = 0.05, i = 0; i < 90; i++) {  // 화살표 키 한 칸 = 눈금 하나
    const next = put(Math.log(at) + Number(input.step));
    assert.ok(next > at || next === 10, `${at} -> ${next}`);
    at = next;
  }
  put(Math.log(0.3));
  timers.length = 0;
});

test("값 칸에 바로 적기(12-17): 범위로 자르고 눈금에 맞춰 미리보기, 빈 글은 되돌림, 채운 길이 --v. [되돌리기]로 돌아간다", async () => {
  const [out, input] = slider("elbow_r"), was = out.value, type = (v) => {
    out.value = v;
    out.on.change();
  };
  timers.length = 0;
  type("30.4");
  assert.deepEqual([out.value, Number(input.value), timers.length], ["30", 30, 1]);
  assert.ok(Math.abs(Number(input.style.props["--v"]) - (30 - input.min) / (input.max - input.min)) < 1e-6, input.style.props["--v"]);
  type("999");
  assert.equal(out.value, String(input.max));
  type("");
  assert.equal(out.value, String(input.max));
  assert.equal(out.ariaLabel, "오른쪽 팔꿈치 굽힘 값");
  const size = slider("size");
  size[0].value = "2";
  size[0].on.change();
  assert.ok(Math.abs(size[1].value - Math.log(2)) < 1e-9, String(size[1].value));  // 비율 눈금도 칸은 크기 그대로
  size[0].value = "0.3";
  size[0].on.change();
  input.value = was;
  input.on.input();
  timers.length = 0;
});

test("배경 고르기 창(조각 18): 폴더 칩(조각 34 배경 저장소 이름 '폴더/파일'의 앞, 없으면 낱장) · 그림 격자(하나씩 받아 작게), [폴더 올리기]는 그림만 '폴더_하위/파일'로 하나씩 올리고 목록을 다시 받아 그 폴더로, [파일 올리기]는 지금 폴더에(같은 이름은 건너뜀), 누르면 고르고 닫힘", async () => {
  timers.length = 0;
  step("pose");
  await reply("/api/synth", SETUP());
  els["synth-v-person"].on.click();
  await reply("/api/synth/previews/p18/depth.png", {});
  const dlg = document.getElementById("synth-bg-dlg"), tiles = () => els["synth-bgs"].kids.map(tileName);
  dlg.open = false;
  els["synth-bg-open"].on.click();
  assert.deepEqual([dlg.open, texts("synth-folders"), pressed("synth-folders"), tiles()], [true, ["낱장"], ["true"], ["없음", "bg.png"]]);
  await reply("/api/backgrounds/bg.png", {});  // 작은 그림(하나씩 받는다)
  els["synth-updir"].files = [{ name: "a.png", webkitRelativePath: "park/a.png" }, { name: "x.txt", webkitRelativePath: "park/x.txt" },
    { name: "b.jpg", webkitRelativePath: "park/night/b.jpg" }];
  els["synth-updir"].on.change();
  assert.equal(els["synth-up-msg"].textContent, "올리는 중 1/2");  // 그림만
  await reply("/api/backgrounds?name=park%2Fa.png", { name: "park/a.png" }, 201);
  assert.equal(els["synth-up-msg"].textContent, "올리는 중 2/2");
  await reply("/api/backgrounds?name=park_night%2Fb.jpg", { detail: "파일이 너무 큽니다" }, 413);
  await reply("/api/synth", SETUP({ backgrounds: [{ name: "park/a.png", size: 1 }, { name: "bg.png", size: 1 }] }));
  assert.deepEqual([els["synth-up-msg"].textContent, texts("synth-folders"), pressed("synth-folders"), tiles()],
    ["올림 1 · 실패 1(파일이 너무 큽니다)", ["낱장", "park"], ["false", "true"], ["없음", "a.png"]]);
  els["synth-up"].files = [{ name: "a.png" }, { name: "c.png" }];  // 지금 폴더(park)에 낱개: 같은 이름 a는 건너뜀
  els["synth-up"].on.change();
  await reply("/api/backgrounds?name=park%2Fc.png", { name: "park/c.png" }, 201);
  await reply("/api/synth", SETUP({ backgrounds: [{ name: "park/c.png", size: 1 }, { name: "park/a.png", size: 1 }, { name: "bg.png", size: 1 }] }));
  assert.deepEqual([els["synth-up-msg"].textContent, tiles()], ["올림 1 · 건너뜀 1", ["없음", "c.png", "a.png"]]);
  els["synth-folders"].kids[0].on.click();  // 낱장
  assert.deepEqual([pressed("synth-folders"), tiles()], [["true", "false"], ["없음", "bg.png"]]);
  els["synth-folders"].kids[1].on.click();
  els["synth-bgs"].kids[2].on.click();  // park의 a.png
  assert.deepEqual([dlg.open, els["synth-bg-name"].textContent], [false, "park/a.png"]);
  assert.deepEqual([els["synth-v-person"].ariaPressed, els["synth-v-bg"].ariaPressed], ["false", "true"]);  // 배경을 고르면 배경이 보이게
  await reply("/api/synth/previews/p18/preview.png", {});
  now = { ...now, background: "park/a.png" };
  assert.equal((await done("p19")).values.background, "park/a.png");
  assert.equal(ours(), 0);
});

test("[배경] 보기: 합성 그림, 끌기 = 사람 위치, 화살표 = 조금씩", async () => {
  assert.deepEqual(shots.at(-1), [0, 0, 512, 512]);
  const c = canvasEl(), w = clientBg("right_wrist");
  timers.length = 0;
  c.on.pointerdown(ev({ pointerId: 1, ...w }));  // 관절 점 자리여도 위치: 손가락이 움직인 배경 px만큼(100 CSS px = 51.2 px = 폭의 0.1)
  drawn.length = 0;
  c.on.pointermove(ev({ pointerId: 1, clientX: w.clientX + 100, clientY: w.clientY + 50 }));
  assert.equal(seen("head"), "0");  // 몸 방향은 그대로
  assert.equal(drawn.length, 0);  // 뼈대 없이 사람 상자만
  assert.equal(ours() + timers.length, 0);
  c.on.pointerup(ev({ pointerId: 1 }));
  timers.pop()();
  now = { ...now, x: 0.6, y: 0.9 };
  const sent = await done("p20");
  assert.deepEqual([sent.values.x, sent.values.y], [0.6, 0.9]);
  assert.equal(waiting("/api/synth/drag"), 0);
  for (const key of ["ArrowLeft", "ArrowUp"]) c.on.keydown(ev({ key }));
  assert.equal(seen("head"), "0");
  timers.pop()();
  now = { ...now, x: 0.59, y: 0.89 };
  const step = await done("p21");
  assert.deepEqual([step.values.x, step.values.y, step.values.head, step.values.pitch], [0.59, 0.89, sent.values.head, sent.values.pitch]);
  els["synth-v-person"].on.click();
  await reply("/api/synth/previews/p21/depth.png", {});
  assert.equal(els["synth-limb"].hidden, false);  // 관절 칸은 [사람] 보기에서만
  slider("size")[1].on.input();  // 사람 크기는 사람 보기에서 안 보이므로 움직이면 배경 보기로(칸은 한 패널)
  assert.deepEqual([els["synth-v-person"].ariaPressed, els["synth-v-bg"].ariaPressed, els["synth-limb"].hidden], ["false", "true", true]);
  await reply("/api/synth/previews/p21/preview.png", {});
  timers.length = 0;
});

test("[배경] 크기 · 위치: 움직이는 동안 배경 위에 사람 모양과 상자를 같은 자리에 바로 그리고, 답이 와도 새 그림을 받을 때까지 그대로 둔다. 사람 모양을 못 받으면 상자만", async () => {
  const PUT = { placed: [0.5, 0.8], n: 512, box: [201, 126, 307, 424], bg_size: [1280, 720], place: { k: 0.820312, t: [0, 0] } };
  const c = canvasEl(), [, input] = slider("size"), name = now.background;
  const size = (v) => {
    shots.length = rects.length = 0;
    input.value = String(Math.log(v));
    input.on.input();
  };
  const send = async (id) => {  // 손을 뗀 뒤의 미리보기 답(그림은 아직)
    input.on.change();
    timers.pop()();
    await reply("/api/synth/preview", { id, status: "done", result: result(PUT), reason: null, detail: null });
  };
  const same = (v) => {  // 배경 전체 + 사람 모양, 상자 = 사람 모양의 상자
    const p = P.paste({ ...result(PUT), values: { ...now, size: 0.35 } }, { ...now, size: v });
    assert.deepEqual(shots.slice(-2), [[0, 0, 1280, 720], [p.at[0], p.at[1], p.at[2], p.at[2]]]);
    const r = rects.at(-1), b = p.box.map(Math.round);
    assert.deepEqual([r[0] - 0.5, r[1] - 0.5, r[0] + r[2] + 0.5, r[1] + r[3] + 0.5], b);
  };
  timers.length = 0;
  size(0.35);
  now = { ...now, size: 0.35 };
  await send("c1");
  await reply("/api/synth/previews/c1/preview.png", {});
  size(0.5);  // 사람 모양을 아직 못 받음: 흐린 지난 그림 + 상자
  assert.deepEqual([shots.length, rects.length], [1, 1]);
  while (waiting("/api/backgrounds/" + name)) await reply("/api/backgrounds/" + name, {});  // 앞 시험이 남긴 작은 그림 요청까지
  await reply("/api/synth/previews/c1/mask.png", {});
  size(0.7);
  same(0.7);
  now = { ...now, size: 0.7 };
  shots.length = 0;
  await send("c2");
  assert.equal(waiting("/api/backgrounds/" + name), 0);  // 같은 배경은 다시 받지 않는다
  same(0.7);  // 그림을 받는 동안 옛 크기로 돌아가지 않는다
  shots.length = 0;
  await reply("/api/synth/previews/c2/preview.png", {});
  assert.equal(shots.length, 1);  // 엔진 그림 한 장
  await reply("/api/synth/previews/c2/mask.png", {}, 404);
  size(0.6);
  assert.deepEqual([shots.length, rects.length], [1, 1]);  // 사람 모양을 못 받았다: 상자만
  els["synth-v-person"].on.click();  // 움직이던 중에 [사람]: 깊이 그림만
  shots.length = 0;
  await reply("/api/synth/previews/c2/depth.png", {});
  assert.equal(shots.length, 1);
  els["synth-v-bg"].on.click();
  await reply("/api/synth/previews/c2/preview.png", {});
  size(0.3);
  now = { ...now, size: 0.3 };
  timers.length = 0;
});

// 카드 계산(조각 15) -------------------------------------------------------------
test("배경 폴더 이름(조각 34 배경 저장소): '폴더/파일'의 앞이 폴더(없으면 낱장 \"\", 낱장이 먼저), 올리는 이름 = 폴더 · 하위 폴더를 _로 잇고 / 뒤에 파일, NFC, 쓸 수 없는 글자는 _", () => {
  assert.deepEqual([S.folderOf("park/a.png"), S.folderOf("a.png"), S.folderOf("a__b.png")], ["park", "", ""]);
  assert.deepEqual(S.folders([{ name: "park/a.png" }, { name: "z.png" }, { name: "공원/c.jpg" }, { name: "park/b.png" }, { name: "b.png" }]),
    [["", ["z.png", "b.png"]], ["park", ["park/a.png", "park/b.png"]], ["공원", ["공원/c.jpg"]]]);  // 폴더는 올린 차례(최근 먼저)
  assert.deepEqual(S.folders([]), []);
  assert.deepEqual([S.upName("park/a.png"), S.upName("park/night/b.jpg"), S.upName("a.png", "park"), S.upName("a.png")],
    ["park/a.png", "park_night/b.jpg", "park/a.png", "a.png"]);
  assert.equal(S.upName("내 사진/밤 (1).jpg"), "내 사진/밤 (1).jpg");  // 한글 · 빈칸 · 괄호는 그대로
  assert.equal(S.upName("가/a.png"), "가/a.png");  // 맥에서 온 풀어 쓴 한글은 모아 씀
  assert.deepEqual([S.upName("a&b/c#d.png"), S.upName("x__y/z__w.png")], ["a_b/c_d.png", "x__y/z__w.png"]);  // __는 그대로(폴더 구분은 /)
});

test("카드 값 기억(조각 18): 몸 방향만. 더한 각도 기억하고 작은 각부터, 목록 밖은 버림(비면 12개), 옛 기억의 각 · 키 비율 · 담은 자세는 버린다", () => {
  for (const x of [null, "x", {}, { heads: "0" }, { heads: ["360", "15.5"] }]) assert.deepEqual(S.cardHeads(x, BATCH), HEADS, JSON.stringify(x));
  const old = { grid: { pitch_from: 40, pitch_n: 3 }, heads: ["90", "0", "15"], scale: 0.75, poses: [{ id: "a", values: {}, scale: 1, name: "가" }] };
  assert.deepEqual(S.cardHeads(old, BATCH), ["0", "15", "90"]);
});

// 만들기(조각 10): 생성 켜짐 설정으로 처음부터 연 두 번째 synth.js(같은 요소에 처리기를 다시 걸어 앞 모듈을 대신한다) ---------
const COND5 = { weather: BATCH.cond.weather,  // GET /api/synth batch.cond(서버 차례 5줄: 조건 3 + 사람 2)
  time: { type: "multi", label: "시간", options: ["새벽", "아침", "점심", "해질녘", "저녁", "야간"], default: ["점심"] },
  camera: BATCH.cond.camera,
  clothes: { type: "multi", label: "옷", options: ["무관", "밝은", "어두운"], default: ["무관"] },
  gender: { type: "multi", label: "성별", options: ["남", "여"], default: ["남"] } };
const GEN = { on: true, load_s: 110, per_s: 7, tries: 4, bg: [1280, 720], reload_s: 13, chunk: 24, count_max: 300 };
const memory = new Map();  // 카드 값 · 조건 칩 기억(생성 켜짐 시험부터)
const openGen = () => {  // ②를 연다
  location.hash = "";
  els["synth-go"].on.click();
  assert.equal(location.hash, "#design/detect/cond");
  step("cond");
  assert.equal(waiting("/api/synth/gen"), 0);  // 학습 큐 · GPU 0은 조건 화면에 띄우지 않는다(바쁘면 생성 단계가 기다림)
};

test("생성 켜짐(조각 16): 까닭 글 없이 [시작]만 꺼짐, 장 수 = 경우 수 K(칸 없음, 상한 넘으면 막음), K ≤ 2면 샘플 없이, 프롬프트를 실어 보내고 거절이면 ②에 남아 까닭, {run}이면 실행 칸으로", async () => {
  pending.length = 0;
  timers.length = 0;
  globalThis.localStorage = { getItem: (k) => memory.get(k) ?? null, setItem: (k, v) => void memory.set(k, String(v)) };
  await import("data:text/javascript," + encodeURIComponent(`${patched}\n// 생성 켜짐`));
  step("pose");
  await reply("/api/synth", SETUP({ batch: { ...BATCH, cond: COND5, gen: GEN }, draft: { values: { ...DRAFT, dist: 9, background: "bg.png" },
    prompt: "a person", previews: [], updated: null } }));
  now = { ...DRAFT, background: "bg.png", ...J };
  assert.equal((await done("g1", { bg_size: [1280, 720] })).values.dist, 4);  // 옛 초안의 거리도 4로
  assert.equal(els["synth-bg-size"].textContent, "1280 × 720");  // ① 배경 줄 제목 옆 생성 배경 크기(생성 꺼짐이면 빈 글)
  els["synth-go"].on.click();
  step("cond");
  openGen();
  assert.deepEqual([els["synth-start"].textContent, els["synth-start"].disabled], ["샘플 2장 만들기", false]);
  assert.equal(plan(), "12장");
  const row = (key) => els["synth-cond"].kids[Object.keys(COND5).indexOf(key)].kids;  // [행 제목, 칩 …]
  const tap = (key, ...names) => { for (const n of names) row(key).find((b) => b.textContent === n).on.click(); };
  assert.deepEqual(els["synth-cond"].kids.map((r) => r.ariaLabel), ["날씨", "시간", "카메라", "옷", "성별"]);
  assert.deepEqual(row("clothes").slice(1).map((b) => b.textContent), ["지정 안 함", "밝은", "어두운"]);  // 무관은 글만 '지정 안 함'
  row("time")[6].on.click();  // 야간: 배경에 그 조건을 입힌 그림 1장(누른 값 + 다른 줄은 고른 첫 값, CPU 작업 cond_look)
  assert.deepEqual(await reply("/api/synth/look", { id: "L1" }, 202),
    { config: { background: "bg.png", weather: "맑음", time: "야간", camera: "RGB" } });
  await reply("/api/jobs/L1?after=1000000", { job: { id: "L1", status: "running" }, events: [], more: false });
  timers.pop()();  // 잠시 뒤 다시
  await reply("/api/jobs/L1?after=1000000", { job: { id: "L1", status: "done" }, events: [], more: false });
  const worn = async (id, job) => {  // 조건을 입힌 배경 + 그 3D 보기의 사람(엔진 합성과 같은 색 · 상자)
    shots.length = rects.length = 0;
    await reply(`/api/jobs/${job}/image/look.jpg`, {});
    assert.deepEqual(shots, [], "사람을 받을 때까지 앞 그림 그대로");
    await reply(`/api/synth/previews/${id}/mask_bg.png`, {});
    assert.deepEqual([shots, rects], [[[0, 0], [0, 0, 1280, 720], [0, 0, 1280, 720]], [[170.5, 180.5, 169, 159]]]);  // 실루엣 칠하기 · 배경 · 사람
  };
  await worn("g1", "L1");  // 켠 조건을 배경에 입힘
  mark("90").kids[0].on.click();  // 방향을 바꿔도 입힌 조건은 그대로, 사람만 그 방향으로
  assert.equal((await reply("/api/synth/preview", { id: "g2", status: "done", result: result({ bg_size: [1280, 720] }), reason: null, detail: null })).values.head, 90);
  await worn("g2", "L1");
  shots.length = rects.length = 0;
  row("time")[6].on.click();  // 끄면 입힌 조건을 벗는다(엔진 합성 그림에는 사람 · 상자가 들어 있다)
  await reply("/api/synth/previews/g2/preview.png", {});
  assert.deepEqual([shots, rects], [[[0, 0, 1280, 720]], []]);
  row("time")[6].on.click();  // 다시 켜도 보던 방향의 사람
  await reply("/api/synth/look", { id: "L2" }, 202);
  await reply("/api/jobs/L2?after=1000000", { job: { id: "L2", status: "done" }, events: [], more: false });
  await worn("g2", "L2");
  mark("0").kids[0].on.click();  // 사람을 못 받으면 상자만
  await reply("/api/synth/preview", { id: "g3", status: "done", result: result({ bg_size: [1280, 720] }), reason: null, detail: null });
  shots.length = rects.length = 0;
  await reply("/api/jobs/L2/image/look.jpg", {});
  await reply("/api/synth/previews/g3/mask_bg.png", {}, 404);
  assert.deepEqual([shots, rects.length, els["synth-err"].hidden], [[[0, 0, 1280, 720]], 1, true]);
  tap("clothes", "밝은", "어두운", "지정 안 함");
  tap("gender", "여");
  assert.equal(waiting("/api/synth/look"), 0);  // 옷 · 성별은 생성에서만 보인다
  assert.equal(plan(), "96장");
  assert.deepEqual([els["synth-start"].textContent, els["synth-start"].disabled], ["샘플 2장 만들기", false]);
  tap("weather", "구름", "비", "눈");  // 날씨 4개: 384장
  assert.deepEqual([plan(), els["synth-start"].disabled], ["384장: 한 번에 300장까지라 방향 · 조건을 줄여 주세요", true]);
  assert.equal(waiting("/api/synth/look"), 1);  // 하나씩: 기다리는 사이 누른 것은 마지막만
  assert.equal((await reply("/api/synth/look", { detail: "생성이 꺼져 있습니다" }, 503)).config.weather, "구름");
  assert.equal(els["synth-err"].textContent, "조건 보기: 생성이 꺼져 있습니다");
  assert.equal((await reply("/api/synth/look", { id: "L3" }, 202)).config.weather, "눈");
  await reply("/api/jobs/L3?after=1000000", { job: { id: "L3", status: "failed", reason: "설정 · 입력 오류" }, events: [], more: false });
  assert.deepEqual([els["synth-err"].textContent, waiting("/api/synth/look")], ["조건 보기: 설정 · 입력 오류", 0]);
  tap("weather", "구름", "비", "눈");  // 다시 맑음만(끄기는 보지 않는다)
  row("time")[6].on.click();
  tap("clothes", "지정 안 함", "밝은", "어두운");
  tap("gender", "여");
  assert.deepEqual([plan(), waiting("/api/synth/look")], ["12장", 0]);
  for (const h of HEADS.slice(2)) cut(h);  // K = 2: 샘플 확인 없이 2장
  assert.equal(els["synth-start"].textContent, "2장 만들기");
  cut("30");  // K = 1
  assert.equal(els["synth-start"].textContent, "1장 만들기");
  for (const h of ["90", "180", "270"]) {  // 0 · 90 · 180 · 270
    cut(h);
    await reply("/api/synth/preview", { id: h, status: "cancelled" });
  }
  row("time")[6].on.click();
  await reply("/api/synth/look", { detail: "생성이 꺼져 있습니다" }, 503);  // (그림은 앞에서 봄)
  tap("clothes", "밝은", "어두운", "지정 안 함");
  tap("gender", "여");
  assert.equal(plan(), "32장");
  // 샘플 몸 방향(조각 62): 고른 방향 가운데서, 기본 = 첫 각 · 그 반대쪽
  const s1 = els["synth-s1"], s2 = els["synth-s2"];
  assert.deepEqual([els["synth-samples"].hidden, s1.kids.map((o) => o.value), s1.kids.map((o) => o.textContent), s1.value, s2.value],
    [false, ["0", "90", "180", "270"], ["0°", "90°", "180°", "270°"], "0", "180"]);
  s2.value = "270";
  s2.on.change();
  els["synth-start"].on.click();
  await reply("/api/synth/batch", { detail: "미리보기를 다시 띄워 주세요" }, 400);
  assert.deepEqual([els["synth-batch-msg"].textContent, els["synth-batch-msg"].className, els["synth-start"].disabled, location.hash],
    ["미리보기를 다시 띄워 주세요", "error", false, "#design/detect/cond"]);  // 거절이면 ②에 남아 까닭(오류 색)
  els["synth-start"].on.click();
  assert.equal(els["synth-batch-msg"].className, "meta");  // 진행 글은 보통 색
  const sent = await reply("/api/synth/batch", { run: "r1" }, 202);
  assert.deepEqual([sent.prompt, "count" in sent, sent.config.scale], ["a person", false, 1]);  // 장 수는 서버가 경우 수로 셈
  assert.deepEqual(sent.samples, ["0", "270"]);  // 고른 샘플 몸 방향
  assert.deepEqual([sent.config.heads, sent.config.time, sent.config.clothes, sent.config.gender],
    [["0", "90", "180", "270"], ["점심", "야간"], ["밝은", "어두운"], ["남", "여"]]);  // 등록표 순
  assert.equal(location.hash, "#design/detect/cond");  // 샘플은 조건에서 본다
  assert.ok(!els["gen-view"].hidden && waiting("/api/runs/r1?after=1000000"));  // 실행 칸은 막 시작한 실행을 보인다
  assert.equal(waiting("/api/jobs/undefined?after=0"), 0);  // 묶음 진행을 보지 않는다
  assert.equal(els["synth-card"].hidden, false);  // 조건은 그대로: 샘플을 보며 고친다
  const before = waiting("/api/synth/verdicts?run=r1");  // 고른 실행이 첫 조회에서 이미 끝이고 판정 줄이 없으면 목록 · 표를 다시 받는다
  await reply("/api/runs/r1?after=1000000", { run: { id: "r1", status: "done", node: "record", created: "2026-12-12T00:00:00Z",
    jobs: {}, input: {} }, events: [], more: false });
  assert.equal(waiting("/api/synth/verdicts?run=r1"), before + 1);
  openGen();  // 다시 열면 기억한 방향 · 조건
  assert.deepEqual([on().length, plan()], [4, "32장"]);
  assert.deepEqual(JSON.parse(memory.get("agent_dash.card")), { heads: ["0", "90", "180", "270"] });
  els["synth-bg-open"].on.click();
  await reply("/api/backgrounds/bg.png", {});  // 받은 그림 512 × 512: 생성 배경과 다름(고를 수는 있고 시작이 막는다)
  const tile = els["synth-bgs"].kids.find((t) => tileName(t) === "bg.png");
  assert.deepEqual([tile.kids[2].hidden, tile.kids[2].textContent], [false, "크기 다름"]);
  for (const [id, bg, size] of [["g2", null, null], ["g3", "bg.png", [640, 480]]]) {  // 배경 없음 · 1280 × 720 아님: 꺼짐만
    now = { ...now, background: bg };
    pickBg(bg);
    timers.length = 0;
    await done(id, size ? { bg_size: size } : {});
    openGen();
    assert.deepEqual([els["synth-start"].disabled, plan()], [true, "32장"], id);
  }
});

test("[만들기]는 실행 하나(조각 18): 각은 자세 칸 값 하나 · 키 비율 1, 옛 기억의 각 · 키 비율 · 담은 자세는 쓰지 않는다. 답을 기다리는 사이 ②를 다시 열면 ②에 남아 시작했다고 알린다", async () => {
  pending.length = 0;
  timers.length = 0;
  now = { ...now, background: "bg.png" };
  pickBg("bg.png");
  await done("q1", { bg_size: [1280, 720] });
  const { pitch, dist, head, ...body } = now;
  memory.set("agent_dash.card", JSON.stringify({ heads: ["0"], grid: { pitch_from: 40, pitch_step: 10, pitch_n: 3 }, scale: 0.6,
    poses: [{ id: "a", values: { ...body, posture: "stand" }, scale: 1, name: "가" }] }));
  openGen();
  assert.deepEqual([on(), plan(), els["synth-start"].textContent], [["0°"], "8장", "샘플 2장 만들기"]);
  els["synth-start"].on.click();
  assert.equal(els["synth-start"].disabled, true);  // 답을 기다리는 동안
  openGen();  // 그 사이 ②를 다시 엶(카드를 새로 채움)
  const { config, preview } = await reply("/api/synth/batch", { run: "r5" }, 202);
  assert.deepEqual([preview, config.pitch_from, config.pitch_n, config.dist_n, config.scale, config.heads], ["q1", pitch, 1, 1, 1, ["0"]]);
  assert.deepEqual([waiting("/api/synth/batch"), waiting("/api/synth/pins")], [0, 0]);
  assert.deepEqual([els["synth-batch-msg"].textContent, location.hash, els["synth-card"].hidden, els["synth-start"].disabled],
    ["앞에 누른 것은 시작함", "#design/detect/cond", false, false]);
});

// 판정 보기(gen.js, 조각 15): synth.js가 불러온 것과 같은 모듈을 가짜 DOM으로 -----------------------------------------
test("Yolo Detect 판정: 진행 '작업 k/m', 판정 보기(조각 42): 큰 그림 · 번호 띠 | 판정 칸, 화살표로 장, A 승인 · 1 ~ 9 = 그 사유로 거부 뒤 다음 장, 새 사유는 한 줄 칸 + Enter. 샘플은 [N장 만들기] · 모두 거부하면 그만두고 조건 고치기, 실행 칸의 끝난 실행은 판정 그대로", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));
  const shot = (job, name, dir = "img") => waiting(`/api/jobs/${job}/image/${dir}/${name}.jpg`);
  const key = (more) => {  // 문서 전체 키(판정 보기 · Ctrl+Z가 같이 받음)
    const e = ev({ key: "", code: "", ...more });
    for (const f of docOn.keydown || []) f(e);
    return e;
  };
  const c5 = (more) => ({ weather: "맑음", time: "점심", camera: "RGB", clothes: "무관", gender: "남", ...more });
  const FLOW = { name: "yolo_synth", steps: [["sample_gate", "샘플 확인"], ["gallery", "판정"]] };
  const R2 = { id: "r2", flow: "yolo_synth", status: "running", node: "generate", created: "2026-12-14T01:00:00Z",
    input: { count: 50, posture: "stand" }, jobs: { batch: "b", sample: "s", generate: "g" }, ask: null };
  const run = async (more) => reply("/api/runs/r2?after=1000000", { run: { ...R2, ...more }, events: [], more: false });
  const stepped = [];  // 단계 줄(shell.js)이 받는 사건(조각 16): 고른 실행의 단계가 바뀔 때만(모듈은 앞 시험과 같아 처음 단계는 모름)
  document.addEventListener("detectstep", () => stepped.push(G.runStep()));
  pending.length = 0;
  timers.length = 0;
  location.hash = "#design/detect/run";
  G.showGen();
  await reply("/api/synth", { fields: { posture: { labels: POSTURES } }, batch: { ...BATCH, cond: COND5, gen: { ...GEN, chunk: 12 } } });  // 작업 k/m의 m은 서버 chunk · 몰린 조건의 칸 이름
  await reply("/api/workflows", { flows: [FLOW], runs: [R2] });
  await verdicts({ rows: [{ run: "r0", verdict: "승인", conditions: c5({ clothes: "어두운", time: "야간" }) },
    { run: "r0", verdict: "거부", conditions: c5({}) }] });
  assert.ok(!("gen-table" in els) && !("gen-key" in els));  // 판정 비교 표 없음(조각 18)
  await run({});
  await reply("/api/jobs/g?after=1000000", { job: { status: "running", progress: 0.5, msg: "14/50 · n0014_v003 · 시도 1" } });
  assert.equal(els["gen-msg"].textContent, "작업 1/4 · 14/50 · n0014_v003 · 시도 1");
  assert.equal(els["gen-bar"].value, 0.5);
  assert.deepEqual([G.runStep(), stepped.at(-1)], ["judge", "judge"]);  // 생성 작업부터 판정
  G.choose("r2");  // 생성 작업 사이(앞 작업 끝 · 다음 작업 전): 샘플 -> 생성 사이와 같은 꼴(막대 · 글 없음)
  await run({});
  await reply("/api/jobs/g?after=1000000", { job: { status: "done", progress: 1, msg: "26/50 · n0026_v003 · 통과" } });
  assert.deepEqual([els["gen-bar"].hidden, els["gen-msg"].textContent], [true, ""]);
  G.choose("r2");
  await run({ jobs: { ...R2.jobs, generate_2: "g2" } });
  assert.equal(els["gen-bar"].hidden, true);  // 새 작업 글을 받기 전에는 앞 작업 막대를 다시 보이지 않음
  await reply("/api/jobs/g2?after=1000000", { job: { status: "running", progress: 0.1, msg: "27/50 · n0027_v001 · 시도 1" } });
  assert.deepEqual([els["gen-bar"].hidden, els["gen-msg"].textContent], [false, "작업 2/4 · 27/50 · n0027_v001 · 시도 1"]);
  G.choose("r2");
  await run({ jobs: { ...R2.jobs, generate_2: "g2" } });
  await reply("/api/jobs/g2?after=1000000", { job: { status: "running", progress: 0, msg: "모델 올리는 중" } });
  assert.deepEqual([els["gen-bar"].hidden, "value" in els["gen-bar"]], [false, false]);  // 값을 모르는 막대(움직이는 띠, main.css)
  G.choose("r2");  // 3D 몸 단계는 N장 몸을 모두 그린다: 개수 대신 '3D 준비'(조각 80)
  await run({ node: "batch", jobs: { batch: "b" } });
  await reply("/api/jobs/b?after=1000000", { job: { status: "running", progress: 0.25, msg: "12/50" } });
  assert.deepEqual([els["gen-bar"].hidden, els["gen-bar"].value, els["gen-msg"].textContent], [false, 0.25, "3D 준비"]);

  const cand = (name, more = {}) => ({ name, img: `img/${name}.jpg`, box: [1, 2, 3, 4], plan_box: [1, 2, 3, 4], head: 120, pitch: 20,
    dist: 4, conditions: c5({}), score: { mask_iou: 0.8, oks: 0.7 }, tries: 1, job: "s", ...more });
  const SAMPLE = { kind: "sample", job: "s", batch: "b", count: 50, drops: [],
    candidates: [cand("n0001_v003", { conditions: c5({ time: "야간", clothes: "어두운", gender: "여" }) }),
      cand("n0002_v010", { conditions: c5({ gender: "남" }) })] };
  const badge = () => els["gen-runs"].kids[0].kids.slice(0, 2).map((x) => x.textContent);
  const total = () => els["gen-total"].textContent;  // 번호 칸(조각 73: 번호 띠 · [이전] · [다음] 대신 [번호]/전체)
  const label = () => els["gen-label"].textContent;  // 고른 장: 거부 · 자동 탈락의 사유 · 장 사이에 갈리는 칸(조각 78: 승인은 안 적음, 그림 왼쪽 위)
  const cur = () => Number(els["gen-pos"].value) - 1;
  const shown = (...ids) => ids.map((id) => !els[id].hidden);
  const whys = () => els["gen-reasons"].kids.map((b) => b.kids.map((k) => k.textContent).join(" "));
  const why = (text) => els["gen-reasons"].kids.find((b) => b.kids.at(-1).textContent === text);
  const typed = (text, more = {}) => {  // 새 사유 한 줄 칸 + Enter
    els["gen-new-reason"].value = text;
    const e = ev({ key: "Enter", ...more });
    els["gen-new-reason"].on.keydown(e);
    return e;
  };
  const SIX = ["자세 어색", "몸 깨짐", "크기 · 위치", "빛 · 색", "합성 티", "그림자"];  // 기본 사유
  assert.deepEqual(badge(), ["실행중", "일어섬 · 50장"]);  // 10초 목록이 받은 줄: 자세 · 장 수(단계 · 시각은 칸이 대신, 조각 18)
  G.choose("r2");
  await run({ status: "waiting", node: "sample_gate", ask: SAMPLE });
  assert.deepEqual(badge(), ["샘플 확인", "일어섬 · 50장"]);  // 고른 실행 조회가 바꾼 상태를 목록 줄에도 바로. 샘플 확인 꼬리표(조각 82)
  assert.deepEqual([G.runStep(), stepped.at(-1)], ["cond", "cond"]);  // 샘플 확인 = 조건
  assert.equal(els["gen-look"].hidden, false);
  assert.deepEqual([total(), cur(), els["gen-pos"].value, label()], ["/2", 0, "1", "야간 · 어두운 · 여"]);  // 글은 장 사이에 갈리는 칸만
  assert.deepEqual(shown("gen-judge", "gen-ok", "gen-more", "gen-save"), [true, true, true, false]);  // 샘플도 장별 판정(조각 81), 실행 칸은 판정 칸의 [N장 만들기]
  const NUM = SIX.map((w, i) => `${i + 1} ${w}`);  // 판정 대기와 같은 꼴 · 번호 키(조각 81)
  assert.deepEqual([els["gen-more"].textContent, els["gen-why"].textContent, whys()], ["50장 만들기", "거부", NUM]);  // 조건 칸 시작 단추와 같은 이름(조각 82)
  assert.deepEqual([shot("s", "n0001_v003"), shot("s", "n0002_v010")], [1, 0]);  // 큰 그림은 고른 장 하나만 받는다
  await reply("/api/jobs/s/image/img/n0001_v003.jpg", {});
  const down = key({ key: "ArrowDown" });
  assert.deepEqual([down.prevented, cur(), els["gen-pos"].value, label(), shot("s", "n0002_v010")], [true, 1, "2", "점심 · 무관 · 남", 1]);
  key({ key: "ArrowRight" });  // 끝에서 멈춤
  assert.equal(cur(), 1);
  await reply("/api/jobs/s/image/img/n0002_v010.jpg", {});
  els["gen-more"].on.click();  // 판정 전에도 [N장 만들기](의견 칸 없음, 조각 81)
  why("자세 어색").on.click();  // 답이 오기 전 다른 단추: 판정하지 않음(두 번 눌러 409 없게)
  assert.deepEqual([els["gen-more"].disabled, why("자세 어색").disabled, waiting("/api/runs/r2/resume"), els["gen-ok"].ariaPressed],
    [true, true, 1, "false"]);
  assert.deepEqual(await reply("/api/runs/r2/resume", {}, 202), { action: "approve", feedback: "" });
  assert.equal(location.hash, "#design/detect/run");  // [N장 만들기]: 실행 칸에 남음
  await run({ status: "running", node: "generate", jobs: { batch: "b", sample: "s" } });  // 승인 직후: 생성 작업을 걸기 전
  assert.deepEqual([els["gen-bar"].hidden, els["gen-msg"].textContent, waiting("/api/jobs/s?after=1000000")], [true, "", 0]);
  assert.equal(els["gen-look"].hidden, true);  // 도는 동안은 판정 보기 없음
  assert.equal(key({ key: "ArrowUp" }).prevented, false);  // 볼 장이 없으면 키를 가로채지 않는다
  G.choose("r2");
  await run({ status: "waiting", node: "sample_gate", ask: SAMPLE });
  assert.deepEqual([cur(), els["gen-more"].disabled, why("자세 어색").disabled], [0, false, true]);  // 다시 그리면 첫 장부터, 그림이 오기 전에는 판정 꺼짐
  await reply("/api/jobs/s/image/img/n0001_v003.jpg", {});
  assert.equal(key({ code: "Digit2", key: "2" }).prevented, true);  // 2 = 몸 깨짐으로 그 장만 거부 -> 다음 장(조각 81)
  assert.deepEqual([waiting("/api/runs/r2/resume"), cur(), els["gen-more"].disabled], [0, 1, false]);
  while (shot("s", "n0002_v010") > 1) take("/api/jobs/s/image/img/n0002_v010.jpg");  // 앞에서 끝 장을 다시 고를 때 받던 그림(버림)
  await reply("/api/jobs/s/image/img/n0002_v010.jpg", {});
  key({ code: "KeyA", key: "a" });  // 승인: 다 판정해도 보내지 않음(만들기는 판정 칸 · 조건 카드의 [N장 만들기])
  assert.deepEqual([waiting("/api/runs/r2/resume"), els["gen-ok"].ariaPressed, label()], [0, "true", "점심 · 무관 · 남"]);
  const said = [];
  globalThis.confirm = (q) => said.push(q) && false;  // 확인창을 닫음
  assert.deepEqual([typed("팔이 짧음", { isComposing: true }).prevented, waiting("/api/runs/r2/resume")], [false, 0]);  // 한글 조합 중 Enter는 글자 확정
  typed("  ");
  assert.equal(said.length, 0);  // 빈 사유는 판정하지 않음
  assert.equal(typed(" 팔이 짧음 ").prevented, true);  // 기타 사유로 거부: 두 장 모두 거부 -> 물어봄
  await settle();
  assert.deepEqual([said, waiting("/api/runs/r2/resume"), els["gen-more"].disabled, label(), els["gen-new-reason"].value],
    [["그만두고 조건을 고칠까요? 샘플을 모두 거부했습니다. 판정과 사유를 기록하고 이 실행을 끝냅니다. 되돌릴 수 없습니다"], 0, true,
      "거부 · 팔이 짧음 · 점심 · 무관 · 남", ""]);  // 창을 닫으면 판정 그대로(모두 거부라 [N장 만들기]는 꺼짐)
  assert.equal(els["ask-no"].textContent, "닫기");  // 실행을 끝내는 물음의 취소 단추(docs/ui.md 2절)
  assert.deepEqual(whys(), NUM);  // 기타 사유는 단추에 붙지 않음(조각 81)
  // 연필: 거부 사유 목록 고치기(조각 81)
  const rl = () => els["gen-rl"].kids.map((r) => r.kids[1].value), rlRow = (i) => els["gen-rl"].kids[i].kids;  // 줄 = [손잡이, 글 칸, 지우기]
  els["gen-rl-edit"].on.click();
  assert.deepEqual([rl(), rlRow(0)[2].disabled], [SIX, false]);
  rlRow(0)[1].value = "자세 이상";
  rlRow(0)[1].on.input();  // 고치기
  rlRow(5)[2].on.click();  // 지우기(그림자)
  els["gen-rl-new"].value = " 손 뭉개짐 ";
  els["gen-rl-add"].on.click();  // 추가
  els["gen-rl-new"].value = "몸 깨짐";
  els["gen-rl-add"].on.click();  // 겹치면 더하지 않음
  assert.deepEqual([els["gen-rl-err"].textContent, rl().length, els["gen-rl-new"].value], ["이미 있는 사유입니다", 6, "몸 깨짐"]);
  const up = ev({ key: "ArrowUp", altKey: true });
  rlRow(5)[1].on.keydown(up);  // Alt+↑: 한 칸 위로, 초점도 따라감
  assert.deepEqual([up.prevented, rl(), globalThis.focused === rlRow(4)[1]],
    [true, ["자세 이상", "몸 깨짐", "크기 · 위치", "빛 · 색", "손 뭉개짐", "합성 티"], true]);
  const carried = {}, dt = { setData: (k, v) => { carried[k] = v; }, getData: (k) => carried[k] };
  rlRow(0)[0].on.dragstart(ev({ dataTransfer: dt }));  // 손잡이를 끌어 셋째 줄에 놓음
  els["gen-rl"].kids[2].on.drop(ev({ dataTransfer: dt }));
  const EDITED = ["몸 깨짐", "크기 · 위치", "자세 이상", "빛 · 색", "손 뭉개짐", "합성 티"];
  assert.deepEqual(rl(), EDITED);
  els["gen-rl-save"].on.click();
  assert.deepEqual(await reply("/api/synth/reasons", { reasons: EDITED }), { reasons: EDITED });  // 목록째 저장
  assert.deepEqual([els["gen-rl-dlg"].open, whys()], [false, EDITED.map((w, i) => `${i + 1} ${w}`)]);  // 창 닫힘 · 단추 = 저장한 목록
  els["gen-rl-edit"].on.click();
  assert.deepEqual(rl(), EDITED);
  for (let i = 0; i < 5; i++) rlRow(0)[2].on.click();
  assert.deepEqual([rl(), rlRow(0)[2].disabled], [["합성 티"], true]);  // 하나는 남김
  els["gen-rl-save"].on.click();
  await reply("/api/synth/reasons", { detail: "사유 목록을 저장하지 못했습니다" }, 500);  // 거절: 창에 까닭, 단추는 앞 목록
  assert.deepEqual([els["gen-rl-err"].textContent, whys().length], ["사유 목록을 저장하지 못했습니다", 6]);
  els["gen-rl-close"].on.click();
  els["gen-rl-edit"].on.click();
  els["gen-rl-save"].on.click();
  await reply("/api/synth/reasons", { reasons: SIX });  // (뒤 시험은 기본 목록으로)
  assert.deepEqual(whys(), NUM);
  globalThis.confirm = () => true;
  why("빛 · 색").on.click();  // 같은 장을 다시 판정: 물어보고 그만두기
  await settle();
  assert.deepEqual(await reply("/api/runs/r2/resume", { detail: "승인 대기 중인 실행이 아닙니다" }, 409),
    { action: "reject", feedback: "", reasons: { n0001_v003: "몸 깨짐", n0002_v010: "빛 · 색" } });  // 장마다 그 사유
  assert.deepEqual([els["gen-err"].textContent, why("자세 어색").disabled, location.hash], ["승인 대기 중인 실행이 아닙니다", false, "#design/detect/run"]);
  why("빛 · 색").on.click();
  await settle();
  await reply("/api/runs/r2/resume", {}, 202);
  assert.equal(location.hash, "#design/detect/cond");  // 그만두면 조건을 고쳐 다시(조각 16)
  G.choose("r2");
  await run({ status: "waiting", node: "sample_gate", ask: { ...SAMPLE, candidates: [], drops: [
    { name: "n0001_v003", drop: "사람 없음", tries: 4, job: "s", gen: "gen/n0001_v003_a3.jpg" },
    { name: "n0002_v010", drop: "틀 어긋남", tries: 4, job: "s", gen: "gen/n0002_v010_a3.jpg" }] } });
  assert.deepEqual([els["gen-more"].disabled, els["gen-ok"].disabled, why("자세 어색").disabled, total(), label()],
    [true, true, false, "/2", "자동 탈락 · 틀 어긋남"]);  // 둘 다 자동 탈락: 사유 = 그만두기, 보던 장 자리 그대로
  globalThis.confirm = (q) => said.push(q) && true;
  why("합성 티").on.click();
  await settle();
  assert.equal(said.at(-1), "그만두고 조건을 고칠까요? 사유를 기록하고 이 실행을 끝냅니다. 되돌릴 수 없습니다");  // 거부한 장이 없으니 글도 다름
  assert.deepEqual(await reply("/api/runs/r2/resume", {}, 202), { action: "reject", feedback: "합성 티", reasons: {} });  // 누른 사유 = 실행의 의견
  globalThis.confirm = () => true;
  location.hash = "#design/detect/run";
  G.choose("r2");

  const old = cand("n0004_v002");
  delete old.job;  // 옛 장: 멈춤의 작업
  await run({ status: "waiting", node: "gallery", ask: { kind: "gallery", job: "s", batch: "b",
    drops: [{ name: "n0005_v001", drop: "사람 없음", tries: 3, job: "g", gen: "gen/n0005_v001_a2.jpg" }],
    candidates: [cand("n0001_v003"), cand("n0003_v001", { job: "g", head: 150 }), old] } });
  assert.deepEqual([total(), label()], ["/4", "몸 방향 120°"]);  // 자동 탈락 장은 끝에
  assert.deepEqual([G.runStep(), stepped.at(-1)], ["judge", "judge"]);  // 갤러리 = 판정
  assert.ok(stepped.every((s, i) => s !== stepped[i - 1]), stepped.join());  // 같은 단계로는 다시 보내지 않는다
  assert.deepEqual(shown("gen-ok", "gen-more", "gen-save"), [true, false, false]);  // 갤러리: 저장 단추 없음(조각 73)
  assert.ok(!("gen-feedback" in els));  // 의견 칸 없음(조각 81)
  assert.deepEqual([els["gen-why"].textContent, whys()], ["거부", NUM]);  // 제목 '거부'(조각 78), 기타 사유는 단추에 안 붙음(조각 81)
  assert.ok(!("gen-count" in els));  // 진행 수 없음(조각 78)
  assert.deepEqual([shot("s", "n0001_v003"), els["gen-ok"].disabled, why("자세 어색").disabled], [1, true, true]);  // 그림이 오기 전에는 판정 단추가 꺼짐
  key({ code: "KeyA", key: "a" });  // 그림이 오기 전에는 판정하지 않는다(보이는 그림과 다른 장을 판정하지 않게)
  assert.deepEqual([els["gen-ok"].ariaPressed, cur()], ["false", 0]);
  await reply("/api/jobs/s/image/img/n0001_v003.jpg", {});
  assert.deepEqual(["--cx", "--cy"].map((k) => els["gen-big"].parentElement.style.props[k]), ["250px", "0px"]);  // 장 글은 그림 왼쪽 위(512 × 512가 1000 × 500 칸 가운데: 왼쪽 빈 띠 250)
  assert.equal(els["gen-ok"].disabled, false);
  const NEAR = [0, 0, 128, 128], WHOLE = [0, 0, 512, 512], zoomed = () => [els["gen-zoom"].ariaPressed, shots.at(-1)];  // 상자 [1, 2, 3, 4]: 4배
  assert.deepEqual(zoomed(), ["true", NEAR]);  // [확대]가 기본
  els["gen-zoom"].on.click();
  assert.deepEqual(zoomed(), ["false", WHOLE]);  // 풀면 배경 그대로
  els["gen-big"].on.dblclick();
  assert.deepEqual(zoomed(), ["false", WHOLE]);
  els["gen-zoom"].on.click();
  els["gen-big"].on.pointerdown(ev({ clientX: 0, clientY: 0 }));
  els["gen-big"].on.wheel(ev({ clientX: 0, clientY: 0, deltaY: 100 }));
  assert.notDeepEqual(zoomed(), ["true", NEAR]);
  els["gen-big"].on.dblclick();  // 두 번 누르기: 버튼이 정한 처음 크기로
  assert.deepEqual(zoomed(), ["true", NEAR]);
  const area = { closest: (q) => (q === "#design-2d" ? {} : null) };  // 초점이 실행 칸 안(큰 그림 · 판정 단추)
  assert.equal(key({ code: "KeyZ", key: "ㅋ", target: area }).prevented, true);  // Z = [확대](아래 장에도 그대로 남는다)
  assert.deepEqual(zoomed(), ["false", WHOLE]);
  const away = key({ code: "Digit1", key: "1", target: { closest: () => null } });  // 초점이 실행 칸 밖(메뉴 · 알림 서랍 · 단계 줄): 판정 없음
  assert.deepEqual([away.prevented, why("자세 어색").ariaPressed, cur()], [false, "false", 0]);
  const x = key({ code: "Numpad1", key: "1", target: area });  // 1 = 첫 사유로 거부 -> 다음 장
  assert.deepEqual([x.prevented, cur()], [true, 1]);
  assert.equal(shot("g", "n0003_v001"), 1);  // 장마다 작업
  key({ key: "ArrowDown", repeat: true });  // 누르고 있기(자동 반복)는 무시
  assert.equal(cur(), 1);
  const view = { closest: () => null, contains: (n) => n === els["design-2d"] };  // 빈 곳 · 그림판을 누르면 초점은 main#view(tabindex -1): 실행 칸을 품은 칸이면 받는다
  const fromView = key({ key: "ArrowDown", target: view });
  assert.deepEqual([fromView.prevented, cur(), shot("s", "n0004_v002")], [true, 2, 1]);  // 옛 장은 멈춤의 작업
  const drew = shots.length;
  await reply("/api/jobs/g/image/img/n0003_v001.jpg", {});  // 넘긴 뒤에 온 앞 장 그림: 그리지 않고 본 장도 아님
  assert.equal(shots.length, drew);
  await reply("/api/jobs/s/image/img/n0004_v002.jpg", {}, 410);  // 셋째 그림 받기 실패
  key({ key: "ArrowUp" });
  await reply("/api/jobs/g/image/img/n0003_v001.jpg", {});
  assert.equal(shots.length, drew + 1);
  assert.deepEqual(zoomed(), ["false", WHOLE]);  // 장을 넘겨도 고른 보기 그대로
  els["gen-zoom"].on.click();
  els["gen-ok"].on.click();  // 단추 = A: 승인 -> 다음 장
  assert.equal(cur(), 2);
  await reply("/api/jobs/s/image/img/n0004_v002.jpg", {}, 410);
  key({ key: "ArrowUp" });
  assert.deepEqual([els["gen-ok"].ariaPressed, label()], ["true", "몸 방향 150°"]);  // 판정한 장으로 돌아오면 그 판정이 눌려 있음(글에 승인은 없음)
  await reply("/api/jobs/g/image/img/n0003_v001.jpg", {});
  why("몸 깨짐").on.click();  // 사유 단추로 바꾸기 -> 다음 장
  assert.equal(cur(), 2);
  await reply("/api/jobs/s/image/img/n0004_v002.jpg", {}, 410);
  els["gen-pos"].value = "x";
  els["gen-pos"].on.change();  // 숫자가 아니면 보던 장 번호로
  assert.deepEqual([cur(), waiting("/api/jobs/s/image/img/n0001_v003.jpg")], [2, 0]);
  els["gen-pos"].value = "1";
  els["gen-pos"].on.change();  // 번호를 넣고 Enter = 그 장
  assert.deepEqual([cur(), why("자세 어색").ariaPressed, total(), label()], [0, "true", "/4", "거부 · 자세 어색 · 몸 방향 120°"]);
  await reply("/api/jobs/s/image/img/n0001_v003.jpg", {});
  typed("발이 묻힘");  // 기타 사유: 이 장을 그 사유로 거부 -> 다음 장, 단추에는 더하지 않음(조각 81)
  assert.deepEqual([cur(), whys().at(-1), els["gen-new-reason"].value, label()], [1, "6 그림자", "", "거부 · 몸 깨짐 · 몸 방향 150°"]);
  assert.deepEqual([waiting("/api/runs/r2/resume"), els["gen-save"].hidden], [0, true]);  // 덜 판정하면 보내지 않음
  await reply("/api/jobs/g/image/img/n0003_v001.jpg", {});
  key({ key: "ArrowDown" });
  await reply("/api/jobs/s/image/img/n0004_v002.jpg", {}, 410);
  key({ code: "KeyA" });  // 그림 받기 실패 장도 받기가 끝나면 판정. 마지막 장 판정 = 바로 보냄(조각 73)
  assert.deepEqual([cur(), waiting("/api/runs/r2/resume")], [3, 1]);
  assert.equal(shot("g", "n0005_v001_a2", "gen"), 1);  // 자동 탈락 장: 마지막 생성 원본
  assert.deepEqual([els["gen-ok"].disabled, why("자세 어색").disabled, label()], [true, true, "자동 탈락 · 사람 없음"]);
  await reply("/api/jobs/g/image/gen/n0005_v001_a2.jpg", {});
  key({ code: "Digit1" });  // 탈락 장은 판정하지 않음
  assert.deepEqual([why("자세 어색").ariaPressed, pending.filter((x) => x.url === "/api/runs/r2/resume").length], ["false", 1]);
  const typing = key({ key: "ArrowUp", target: { closest: (q) => (q.includes("input") ? {} : null) } });  // 글 칸에서는 글 칸의 키
  assert.deepEqual([typing.prevented, cur()], [false, 3]);
  assert.deepEqual(await reply("/api/runs/r2/resume", {}, 202), { action: "approve", feedback: "",
    decisions: { n0001_v003: "reject", n0003_v001: "reject", n0004_v002: "approve" }, reasons: { n0001_v003: "발이 묻힘", n0003_v001: "몸 깨짐" } });

  await run({ status: "done", node: "record" });  // 막 끝남: 목록 · 판정 줄을 다시 받는다
  await reply("/api/workflows", { flows: [FLOW], runs: [{ ...R2, status: "done", node: "record" }] });
  await reply("/api/synth/verdicts?run=r2", { counts: { r2: [3, 1] }, rows: [
    { run: "r2", name: "n0001_v003", verdict: "승인", job: "s", images: true, attempts: [{}], conditions: c5({}), head: 0 },
    { run: "r2", name: "v001", verdict: "거부", images: true, attempts: [{}], conditions: c5({}), head: 90 },  // 옛 줄: job · 사유 없음
    { run: "r2", name: "n0009_v001", verdict: "자동 탈락", drop: "틀 어긋남", job: "g", images: true, attempts: [{}, {}],
      conditions: c5({}), head: 0 }] });
  assert.deepEqual(badge(), ["완료", "일어섬 · 50장 · 승인 1"]);  // 조각 42
  assert.deepEqual([total(), label()], ["/3", "몸 방향 0°"]);  // 실행 칸: 판정 그대로 읽기만(승인은 안 적음)
  assert.deepEqual([shown("gen-judge"), "gen-where" in els], [[false], false]);  // 옮기지 않음 글 없음(조각 78)
  key({ key: "ArrowDown" });
  assert.deepEqual([shot("g", "v001"), label()], [1, "거부 · 몸 방향 90°"]);  // 옛 줄은 실행의 generate 작업
  key({ key: "ArrowDown" });
  assert.deepEqual([shot("g", "n0009_v001_a1", "gen"), label()], [1, "자동 탈락 · 틀 어긋남"]);  // 탈락 줄: 마지막 시도 원본
  assert.equal(els["gen-zip"].hidden, false);
  assert.equal(els["gen-zip"].hidden, false);

  // 승인 장 받기 창(조각 29): 폴더 이름을 정해 zip으로 내 PC에
  const dl = document.getElementById("gen-get-dl"), dlg = document.getElementById("gen-get");
  const go = els["gen-get-go"];
  dlg.open = false;
  els["gen-zip"].on.click();
  assert.equal(dlg.open, true);
  assert.deepEqual([els["gen-get-name"].value, els["gen-get-path"].textContent], ["합성_일어섬_1214", "합성_일어섬_1214.zip · images 1 · labels 1"]);
  els["gen-get-name"].value = "../x";
  go.on.click();
  assert.deepEqual([els["gen-get-err"].hidden, dl.clicked, dlg.open], [false, undefined, true]);  // 이름 꼴이 틀리면 받지 않음
  els["gen-get-name"].value = "내_폴더";
  els["gen-get-name"].on.input();
  assert.deepEqual([els["gen-get-err"].hidden, els["gen-get-path"].textContent], [true, "내_폴더.zip · images 1 · labels 1"]);
  go.on.click();
  assert.deepEqual([dl.href, dl.clicked, dlg.open],
    ["/api/synth/runs/r2/approved.zip?name=" + encodeURIComponent("내_폴더"), 1, false]);
  els["gen-zip"].on.click();
  assert.equal(els["gen-get-name"].value, "합성_일어섬_1214");  // 열 때마다 기본 이름
  const wrote = [];  // 조각 74: 저장 자리 고르는 창이 있으면 고른 파일로 흘려 씀
  globalThis.showSaveFilePicker = async (o) => (wrote.push(o.suggestedName), { name: "고른.zip", createWritable: async () => "w" });
  go.on.click();
  await settle();
  assert.deepEqual([wrote, els["gen-get-path"].textContent, go.disabled], [["합성_일어섬_1214.zip"], "받는 중: 고른.zip", true]);
  take("/api/synth/runs/r2/approved.zip?name=" + encodeURIComponent("합성_일어섬_1214")).resolve({ ok: true, status: 200,
    body: { pipeTo: async (w) => wrote.push(w) } });
  await settle();
  assert.deepEqual([wrote.at(-1), els["gen-get-path"].textContent, go.disabled, dlg.open], ["w", "받음: 고른.zip", false, true]);
  globalThis.showSaveFilePicker = async () => { throw new Error("AbortError"); };  // 고르기를 닫으면 아무것도 받지 않음
  go.on.click();
  await settle();
  assert.equal(pending.some((x) => x.url.includes("approved.zip")), false);
  delete globalThis.showSaveFilePicker;
  els["gen-get-close"].on.click();
});

test("Yolo Detect 실행 목록: [만들기] 전에 요청한 10초 목록이 늦게 와도 막 고른 실행 그대로, 고른 실행 조회가 받은 새 실행은 목록 맨 앞 줄로 바로", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈(고른 실행 r2)
  pending.length = 0;
  timers.length = 0;
  const FLOW = { name: "yolo_synth", steps: [["generate", "생성"], ["gallery", "판정"]] };
  const OLD = { id: "r0", flow: "yolo_synth", status: "waiting", node: "gallery", created: "2026-12-13T01:00:00Z", input: {}, jobs: {},
    ask: null };
  const NEW = { id: "r9", flow: "yolo_synth", status: "running", node: "batch", created: "2026-12-14T02:00:00Z", input: { count: 24 },
    jobs: {}, ask: null };
  const list = async () => {  // 10초 갱신의 두 답(목록에는 막 시작한 r9가 아직 없음)
    await reply("/api/workflows", { flows: [FLOW], runs: [OLD] });
    await verdicts({ rows: [] });
  };
  const ids = () => els["gen-runs"].kids.map((b) => b.dataset.id);
  const cur = () => els["gen-runs"].kids.filter((b) => b.ariaCurrent === "true").map((b) => b.dataset.id);
  G.showGen();  // 10초 갱신이 목록을 요청한 사이
  G.choose("r9");  // [만들기]가 막 시작한 실행을 고름(synth.js)
  await list();  // 고르기 전에 요청한 목록이 고른 실행 조회 답보다 먼저 옴
  assert.equal(waiting("/api/runs/r0?after=1000000"), 0, "판정 대기 r0으로 바뀜");
  await reply("/api/runs/r9?after=1000000", { run: NEW, events: [], more: false });
  assert.deepEqual([ids(), cur()], [["r9", "r0"], ["r9"]], "고른 실행 조회가 받은 r9를 맨 앞 줄로");
  G.showGen();  // 다음 10초 갱신(고른 뒤 요청한 목록)에도 아직 r9가 없음
  await list();
  assert.deepEqual([ids(), cur()], [["r9", "r0"], ["r9"]], "도는 고른 실행은 목록에 남김");
  assert.equal(waiting("/api/runs/r0?after=1000000"), 0);
  G.showGen();  // 조각 36: 받은 실행 전부, [더 보기] 없음
  await reply("/api/workflows", { flows: [FLOW], runs: [OLD, ...Array.from({ length: 12 }, (_, i) => ({ ...OLD, id: `w${i}` }))] });
  await verdicts({ rows: [] });
  assert.deepEqual([ids().length, ids().includes("")], [14, false]);
});

test("조각 18: 머리 줄 없이 진행 글 한 줄(도는 작업이 없으면 대기 · 사유), [이어 하기]는 답이 올 때까지 꺼짐 · 거절이면 다시 켬", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈(고른 실행 r9)
  pending.length = 0;
  timers.length = 0;
  const R9 = { id: "r9", flow: "yolo_synth", status: "running", node: "batch", created: "2026-12-14T02:00:00Z", input: { count: 24 },
    jobs: {}, ask: null };
  G.showGen();
  await reply("/api/runs/r9?after=1000000", { run: { ...R9, wait: "학습 큐가 학습 중" }, events: [], more: false });
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [R9] });
  await verdicts({ rows: [] });
  assert.deepEqual([els["gen-msg"].textContent, els["gen-bar"].hidden, "gen-head" in els], ["대기: 학습 큐가 학습 중", true, false]);
  const cancels = () => waiting("/api/runs/r9/cancel");  // 도는 · 기다리는 실행의 [취소]
  let yes = false;
  globalThis.confirm = () => yes;
  assert.equal(els["gen-cancel"].hidden, false);
  els["gen-cancel"].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.equal(cancels(), 0);  // 물음에 아니요
  yes = true;
  els["gen-cancel"].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  els["gen-cancel"].on.click();  // 답이 오기 전 두 번째 누름: 보내지 않음
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual([cancels(), els["gen-cancel"].disabled], [1, true]);
  await reply("/api/runs/r9/cancel", { detail: "도는 실행이 아닙니다" }, 409);
  assert.deepEqual([els["gen-err"].textContent, els["gen-cancel"].disabled], ["도는 실행이 아닙니다", false]);
  els["gen-cancel"].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  await reply("/api/runs/r9/cancel", {}, 202);
  const shot = (name, verdict) => ({ run: "r9", name, verdict, job: "s", images: true, attempts: [{}], conditions: {}, head: 0 });
  await reply("/api/runs/r9?after=1000000", { run: { ...R9, status: "stopping" }, events: [], more: false });
  assert.equal(els["gen-cancel"].hidden, true);
  timers.splice(0).forEach((f) => f());
  await reply("/api/runs/r9?after=1000000", { run: { ...R9, status: "cancelled", reason: "취소" }, events: [], more: false });
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [{ ...R9, status: "cancelled" }] });
  await reply("/api/synth/verdicts?run=r9", { rows: [shot("n1", "미판정"), shot("n2", "미판정")], said: { r9: "팔이 짧음" } });
  assert.deepEqual([els["gen-cancel"].hidden, G.runStep(), els["gen-total"].textContent], [true, "judge", "/2"]);  // 취소해도 만든 샘플은 본다
  timers.splice(0).forEach((f) => f());
  await settle();
  assert.equal(els["gen-msg"].textContent, "팔이 짧음");  // 적어 둔 의견
  G.choose("r9");
  await reply("/api/runs/r9?after=1000000", { run: { ...R9, status: "failed", resumable: true, reason: "중단" }, events: [], more: false });
  els["gen-continue"].on.click();
  els["gen-continue"].on.click();  // 답이 오기 전 두 번째 누름: 보내지 않음
  assert.deepEqual([els["gen-continue"].hidden, els["gen-continue"].disabled, waiting("/api/runs/r9/resume")], [false, true, 1]);
  await reply("/api/runs/r9/resume", { detail: "이어 갈 수 있는 실패 · 중단 실행이 아닙니다" }, 409);
  assert.deepEqual([els["gen-err"].textContent, els["gen-continue"].disabled], ["이어 갈 수 있는 실패 · 중단 실행이 아닙니다", false]);
  els["gen-continue"].on.click();
  assert.deepEqual(await reply("/api/runs/r9/resume", {}, 202), { action: "continue" });
  await reply("/api/runs/r9?after=1000000", { run: R9, events: [], more: false });  // 이어 감: 다시 그리면 단추를 켜 둔다(숨음)
  assert.deepEqual([els["gen-continue"].hidden, els["gen-continue"].disabled], [true, false]);
});

test("판정 대기 실행은 다시 받지 않고(장이 수천이면 답이 1MB 넘음) 10초 목록에서 상태 · 단계가 바뀌었을 때만 받는다", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));
  const W = { id: "w9", flow: "yolo_synth", status: "waiting", node: "gallery", created: "2026-12-17T03:00:00Z", input: { count: 24 }, count: 24, jobs: {},
    ask: { kind: "gallery", job: "g", candidates: [], drops: [] } };
  const list = async (more) => {
    G.showGen("run");
    await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [{ ...W, ask: undefined, ...more }] });
    await verdicts({ rows: [], counts: {}, said: {} });
  };
  const asked = () => waiting("/api/runs/w9?after=1000000");
  pending.length = timers.length = 0;
  G.choose("w9");
  await reply("/api/runs/w9?after=1000000", { run: W, events: [], more: false });
  assert.deepEqual([timers.length, asked()], [0, 0]);
  await list({});
  pending.length = 0;
  ticks.at(-1)();
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [{ ...W, ask: undefined }] });
  await verdicts({ rows: [], counts: {}, said: {} });
  assert.equal(asked(), 0);
  ticks.at(-1)();
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [{ ...W, ask: undefined, status: "running", node: "record" }] });
  await verdicts({ rows: [], counts: {}, said: {} });
  assert.equal(asked(), 1);  // 다른 화면에서 판정을 저장함
  pending.length = 0;
});

test("샘플은 조건에서: 왼쪽 그림 = [미리보기] | 샘플 실행, 시작 단추 [N장 만들기](조각 80)면 판정으로 따라가고 모두 거부해 그만두기 · 취소는 조건에 남는다. 같은 설정은 샘플을 보는 동안 다시 시작하지 못한다", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈(고른 실행 r9)
  const S1 = { id: "s1", flow: "yolo_synth", status: "waiting", node: "sample_gate", resumable: false, created: "2026-12-17T01:00:00Z",
    input: { count: 50, posture: "stand" }, count: 50, posture: "stand", jobs: { batch: "b", sample: "s" }, ask: { kind: "sample", job: "s", batch: "b",
      count: 50, drops: [], candidates: ["n1", "n2"].map((name) => ({ name, img: `img/${name}.jpg`, box: null, conditions: {}, head: 0, job: "s" })) } };
  const J1 = { id: "j1", flow: "yolo_synth", status: "waiting", node: "gallery", resumable: false, created: "2026-12-16T01:00:00Z", input: {}, jobs: {} };
  const list = async (...runs) => {
    await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs });
    await verdicts({ rows: [], said: {} });
  };
  const run = (more = {}) => reply("/api/runs/s1?after=1000000", { run: { ...S1, ...more }, events: [], more: false });
  const chips = () => els["synth-looks"].kids.map((b) => b.kids.slice(0, 2).map((x) => x.textContent).filter(Boolean).join(" "));
  const cur = () => els["synth-looks"].kids.findIndex((b) => b.ariaCurrent === "true");
  const seen = () => [els["synth"].dataset.look || "", !els["gen-view"].hidden];
  const start = () => [els["synth-start"].textContent, els["synth-start"].disabled];
  const key = (target) => {
    const e = ev({ key: "ArrowDown", code: "", target });
    for (const f of docOn.keydown || []) f(e);
    return e.prevented;
  };
  now = { ...now, background: "bg.png" };
  pickBg("bg.png");
  await done("w1", { bg_size: [1280, 720] });
  pending.length = timers.length = 0;
  els["synth"].hidden = false;
  G.choose(null);
  openGen();
  G.showGen("cond");
  await list(J1);
  assert.deepEqual([els["synth-looks"].hidden, seen()], [true, ["", false]]);  // 샘플 실행이 없으면 줄도 없고, 판정 실행은 고르지 않는다
  assert.equal(els["gen-view"].parentElement, els["synth-stage"]);
  G.showGen("cond");
  await list(S1, J1);
  assert.deepEqual([els["synth-looks"].hidden, chips(), cur(), seen()], [false, ["미리보기", "샘플 확인 일어섬 · 50장"], 0, ["", false]]);  // 카드가 있으면 미리보기부터
  els["synth-looks"].kids[1].on.click();
  await run();
  assert.deepEqual([cur(), seen(), els["gen-total"].textContent, els["gen-more"].hidden, start()], [1, ["run", true], "/2", true, ["50장 만들기", false]]);
  await reply("/api/jobs/s/image/img/n1.jpg", {});
  assert.equal(key({ closest: (q) => (q === "#synth" ? {} : null) }), false);  // 초점이 조건 칸: 키를 가로채지 않는다
  assert.equal(key({ closest: (q) => (q === "#gen-view" ? {} : null) }), true);
  await reply("/api/jobs/s/image/img/n2.jpg", {});
  els["synth-looks"].kids[0].on.click();
  assert.deepEqual([cur(), seen(), key({ closest: () => null, contains: () => true }), start()], [0, ["", false], false, ["샘플 2장 만들기", false]]);  // [미리보기]: 새 샘플

  els["synth-start"].on.click();  // 시작: 조건에 남아 그 샘플을 본다
  await reply("/api/synth/batch", { run: "s1" }, 202);
  assert.deepEqual([location.hash, seen(), els["synth-start"].disabled], ["#design/detect/cond", ["run", true], true]);
  const row = (k) => els["synth-cond"].kids[["weather", "time", "camera", "clothes", "gender"].indexOf(k)].kids;
  const tap = (k, text) => row(k).find((b) => b.textContent === text).on.click();
  tap("clothes", "밝은");
  assert.deepEqual([els["synth-start"].disabled, seen()], [false, ["run", true]]);  // 고치면 다시 시작할 수 있다(옷은 미리보기에 안 보여 샘플 그대로)
  tap("clothes", "밝은");
  assert.equal(els["synth-start"].disabled, true);
  tap("weather", "비");
  assert.deepEqual(seen(), ["", false]);  // 배경에 입혀 보는 조건을 누르면 미리보기로
  tap("weather", "비");
  assert.equal(els["synth-start"].disabled, false);

  els["synth-looks"].kids[1].on.click();
  await run();
  while (waiting("/api/jobs/s/image/img/n2.jpg")) await reply("/api/jobs/s/image/img/n2.jpg", {});  // 보던 둘째 장 그대로
  els["gen-reasons"].kids[0].on.click();  // 사유 = 그 장만 거부(조각 81: 바로 그만두지 않음)
  assert.deepEqual([waiting("/api/runs/s1/resume"), start()], [0, ["50장 만들기", false]]);
  els["gen-pos"].value = "1";
  els["gen-pos"].on.change();
  while (waiting("/api/jobs/s/image/img/n1.jpg")) await reply("/api/jobs/s/image/img/n1.jpg", {});
  globalThis.confirm = () => false;
  els["gen-reasons"].kids[1].on.click();  // 두 장 모두 거부: 물어봄. 창을 닫으면 그대로, [N장 만들기]는 꺼짐
  await settle();
  assert.deepEqual([waiting("/api/runs/s1/resume"), start()], [0, ["50장 만들기", true]]);
  globalThis.confirm = () => true;
  while (waiting("/api/jobs/s/image/img/n2.jpg")) await reply("/api/jobs/s/image/img/n2.jpg", {});  // 판정하면 다음 장으로 넘어와 있음
  els["gen-reasons"].kids[0].on.click();  // 다시 판정하면 다시 물어봄 -> 그만두기
  await settle();
  assert.deepEqual(await reply("/api/runs/s1/resume", {}, 202), { action: "reject", feedback: "", reasons: { n1: "몸 깨짐", n2: "자세 어색" } });
  assert.deepEqual([location.hash, seen()], ["#design/detect/cond", ["", false]]);
  els["synth-looks"].kids[1].on.click();
  await run({ status: "running", node: "sample", ask: null });
  timers.splice(0).forEach((f) => f());
  await run({ status: "cancelled", ask: null });
  assert.deepEqual([location.hash, seen()], ["#design/detect/cond", ["run", true]]);  // 취소: 조건에 남아 만든 것 · 사유를 본다
  G.choose("s1");
  await run();
  tap("clothes", "밝은");  // 샘플을 보다가 카드를 고치면 고친 설정으로 새 샘플
  assert.deepEqual([start(), seen()], [["샘플 2장 만들기", false], ["run", true]]);
  tap("clothes", "밝은");
  assert.deepEqual(start(), ["50장 만들기", false]);  // 되돌리면 그 샘플대로
  while (waiting("/api/jobs/s/image/img/n1.jpg")) await reply("/api/jobs/s/image/img/n1.jpg", {});
  els["gen-reasons"].kids[1].on.click();  // 첫 장만 거부하고 계속(둘째 장은 판정 전)
  assert.deepEqual([waiting("/api/runs/s1/resume"), start()], [0, ["50장 만들기", false]]);
  els["synth-start"].on.click();
  assert.deepEqual(start(), ["50장 만들기", true]);  // 답이 올 때까지 꺼짐
  assert.deepEqual(await reply("/api/runs/s1/resume", {}, 202),  // 미리 한 판정을 같이 보냄: 갤러리가 이어 받는다(조각 81)
    { action: "approve", feedback: "", decisions: { n1: "reject" }, reasons: { n1: "몸 깨짐" } });
  await run({ status: "running", node: "sample_gate", ask: null });
  timers.splice(0).forEach((f) => f());
  await run({ status: "running", node: "generate", ask: null });
  assert.equal(location.hash, "#design/detect/judge");  // [N장 만들기]: 만드는 동안부터 판정
  G.showGen("judge");
  assert.deepEqual([els["gen-view"].parentElement, els["synth"].dataset.look], [els["gen-cols"], ""]);
  timers.splice(0).forEach((f) => f());
  const shot = (n) => `/api/jobs/g/image/img/${n}.jpg`;
  await run({ status: "waiting", node: "gallery", ask: { kind: "gallery", job: "g", batch: "b", drops: [],
    pre: { decisions: { n1: "reject" }, reasons: { n1: "몸 깨짐" } },  // 샘플 확인에서 미리 한 판정(조각 81)
    candidates: ["n1", "n2", "n3"].map((name) => ({ name, img: `img/${name}.jpg`, box: null, conditions: {}, head: 0, job: "g" })) } });
  assert.deepEqual([els["gen-pos"].value, els["gen-total"].textContent, els["gen-save"].hidden, waiting(shot("n1"))], ["2", "/3", true, 0]);  // 판정 전인 첫 장부터
  els["gen-pos"].value = "1";
  els["gen-pos"].on.change();
  assert.deepEqual([els["gen-label"].textContent, els["gen-reasons"].kids[1].ariaPressed], ["거부 · 몸 깨짐 · n1", "true"]);  // 채워 보임(바꿀 수 있음)
  for (const n of ["n2", "n3"]) {
    els["gen-pos"].value = n.slice(1);
    els["gen-pos"].on.change();
    while (waiting(shot(n))) await reply(shot(n), {});
    els["gen-ok"].on.click();
  }
  assert.deepEqual(await reply("/api/runs/s1/resume", {}, 202),  // 마지막 장을 판정하면 미리 한 판정까지 한 번에
    { action: "approve", feedback: "", decisions: { n1: "reject", n2: "approve", n3: "approve" }, reasons: { n1: "몸 깨짐" } });

  pending.length = 0;
  G.choose(null);
  els["synth-card"].hidden = true;  // 미리보기가 아직 없으면 기다리는 샘플부터
  G.showGen("cond");
  await list(S1, J1);
  assert.deepEqual([waiting("/api/runs/s1?after=1000000"), seen()], [1, ["run", true]]);
  await run();
  const names = () => els["gen-reasons"].kids.map((b) => b.kids.at(-1).textContent);
  assert.equal(names().length, 6);  // 사유 목록을 받기 전: 기본 6개
  G.showGen("cond");
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [S1, J1] });
  await verdicts({ rows: [], said: {}, reasons: ["가", "나"] });
  assert.deepEqual(names(), ["가", "나"]);  // 멈춤보다 늦게 온(다른 화면에서 고친) 목록으로 단추를 다시
  G.showGen("cond");
  await list(S1, J1);
  assert.equal(names().length, 6);  // (뒤 시험은 기본 목록으로)
  G.choose(null);
});

test("샘플 이어 만들기(조각 86): 이 화면이 시작하지 않은 샘플의 [N장 만들기]는 답 뒤에 다시 눌러도 새 샘플을 걸지 않고, 누르는 순간 뜻이 바뀌었으면 글만 바꾼다. 프롬프트는 적는 즉시 새 샘플 · 되돌리면 미리보기가 다시 돌았어도 [N장 만들기]. 카드가 다르거나 닫히면 판정 칸 단추가 대신하고 칸을 옮기면 다시 본다. 연필은 서버 사유 목록을 받은 뒤에, 미리 다 찬 갤러리는 [판정 보내기]를 눌러야, 대화 상자가 열려 있으면 판정 키를 안 받는다", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈(앞에서 시작한 실행은 s1)
  const cand = (job) => (name) => ({ name, img: `img/${name}.jpg`, box: null, conditions: {}, head: 0, job });
  const S2 = { id: "s2", flow: "yolo_synth", status: "waiting", node: "sample_gate", resumable: false, created: "2026-12-19T01:00:00Z",
    input: { count: 50, posture: "stand" }, count: 50, posture: "stand", jobs: { batch: "b", sample: "s" },
    ask: { kind: "sample", job: "s", batch: "b", count: 50, drops: [], candidates: ["n1", "n2"].map(cand("s")) } };
  const S3 = { ...S2, id: "s3" };  // 다른 화면에서 시작한 샘플 확인 실행 하나 더
  const SIX = ["자세 어색", "몸 깨짐", "크기 · 위치", "빛 · 색", "합성 티", "그림자"];
  const list = async (runs, reasons) => {
    await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs });
    await verdicts({ rows: [], said: {}, ...(reasons && { reasons }) });
  };
  const run = (r, more = {}) => reply(`/api/runs/${r.id}?after=1000000`, { run: { ...r, ...more }, events: [], more: false });
  const start = () => [els["synth-start"].textContent, els["synth-start"].disabled];
  const more = () => [els["gen-more"].hidden, els["gen-more"].textContent];
  const sent = (r) => [waiting(`/api/runs/${r.id}/resume`), waiting("/api/synth/batch")];  // 이어 가기 · 새 샘플 요청 수
  const shots = async (name, job = "s") => {
    const url = `/api/jobs/${job}/image/img/${name}.jpg`;
    while (waiting(url)) await reply(url, {});
  };
  const key = (more) => {  // 초점이 body(창 안에서 줄을 지운 뒤처럼)일 때의 문서 키
    const e = ev({ key: "", code: "", target: { closest: () => null, contains: () => true }, ...more });
    for (const f of docOn.keydown || []) f(e);
    return e.prevented;
  };
  const text0 = els["synth-prompt"].value;
  els["synth-prompt"].value = `${text0} 가방`;  // 앞 시험에서 시작한 카드와 다른 카드(새로 고친 화면처럼 이 화면이 시작한 설정이 아님)
  now = { ...now, background: "bg.png" };
  pickBg("bg.png");
  await done("x1", { bg_size: [1280, 720] });
  pending.length = timers.length = 0;
  els["synth"].hidden = false;
  G.choose(null);
  openGen();
  G.showGen("cond");
  await list([S2, S3]);
  assert.deepEqual([els["synth-card"].hidden, els["gen-view"].hidden], [false, true]);  // 카드가 열려 있으면 미리보기부터

  els["synth-looks"].kids[1].on.click();  // 새로 고친 화면처럼: 이 화면이 시작하지 않은 샘플 확인 실행
  await run(S2);
  await shots("n1");
  assert.deepEqual([start(), more()[0], els["gen-rl-edit"].disabled], [["50장 만들기", false], true, true]);  // 사유 목록을 받기 전: 연필 꺼짐
  G.showGen("cond");
  await list([S2, S3], SIX);
  await run(S2);
  assert.equal(els["gen-rl-edit"].disabled, false);  // 받은 뒤에 켜짐(받기 전의 기본 6개를 저장하면 서버 목록을 덮어씀)

  els["synth-start"].on.click();
  assert.deepEqual([sent(S2), start()], [[1, 0], ["50장 만들기", true]]);  // 답이 올 때까지 꺼짐
  assert.deepEqual(await reply("/api/runs/s2/resume", {}, 202), { action: "approve", feedback: "" });
  assert.deepEqual([sent(S2), start()], [[0, 0], ["샘플 2장 만들기", true]]);  // 답 직후: [N장 만들기]가 켜진 채 남지 않고 같은 카드의 새 샘플도 꺼짐
  els["synth-start"].on.click();  // 두 번 누름
  await settle();
  assert.deepEqual(sent(S2), [0, 0]);
  await run(S2, { status: "running", node: "sample_gate", ask: null });
  els["synth-start"].on.click();  // 생성으로 넘어가기 전의 늦은 누름
  await settle();
  assert.deepEqual([sent(S2), start()], [[0, 0], ["샘플 2장 만들기", true]]);

  pending.length = timers.length = 0;
  G.choose("s3");
  await run(S3);
  await shots("n1");
  assert.deepEqual([start(), more()], [["50장 만들기", false], [true, "50장 만들기"]]);
  const text = els["synth-prompt"].value;
  els["synth-prompt"].value = `${text} 모자`;
  els["synth-prompt"].on.input();  // 적는 즉시(글 칸을 떠나기 전): 새 샘플, 그 샘플대로 이어 만들기는 판정 칸 단추
  assert.deepEqual([start(), more()], [["샘플 2장 만들기", false], [false, "50장 만들기"]]);
  els["synth-prompt"].on.change();  // 글 칸을 떠남: 미리보기가 다시 돈다(새 id)
  await done("x2", { bg_size: [1280, 720] });
  els["synth-prompt"].value = text;
  els["synth-prompt"].on.input();
  assert.deepEqual([start(), more()[0]], [["50장 만들기", false], true]);  // 되돌리면 미리보기 id가 달라도 그 샘플대로
  els["synth-prompt"].on.change();
  await done("x3", { bg_size: [1280, 720] });
  assert.deepEqual(start(), ["50장 만들기", false]);
  els["synth-prompt"].value = `${text} 모자`;  // 사건 없이 글만 바뀐 채 누름: 단추 글은 아직 [50장 만들기]
  els["synth-start"].on.click();
  await settle();
  assert.deepEqual([sent(S3), start()], [[0, 0], ["샘플 2장 만들기", false]]);  // 아무것도 보내지 않고 글만 바뀜
  els["synth-prompt"].value = text;
  els["synth-prompt"].on.input();
  assert.deepEqual(start(), ["50장 만들기", false]);

  pending.length = 0;
  els["synth-card"].hidden = true;  // 카드가 닫힘(미리보기를 기다림 · 실패): 판정 칸 단추로 이어 만든다
  G.showGen("cond");
  assert.deepEqual([more()[0], els["gen-more"].disabled], [false, false]);
  els["synth-card"].hidden = false;
  G.showGen("cond");
  assert.equal(more()[0], true);
  G.showGen("run");  // 같은 실행을 고른 채 실행 칸으로: 판정 칸 단추
  assert.deepEqual([more()[0], els["gen-view"].parentElement], [false, els["gen-cols"]]);
  G.showGen("cond");
  assert.deepEqual([more()[0], start()], [true, ["50장 만들기", false]]);  // 조건 칸으로 돌아오면 카드 단추가 대신

  pending.length = 0;  // 미리 다 찬 갤러리: 샘플 두 장을 모두 판정했고 나머지는 자동 탈락
  G.choose("s3");
  await run(S3, { status: "running", node: "generate", ask: null, jobs: { ...S3.jobs, generate: "g" } });
  G.showGen("judge");
  pending.length = timers.length = 0;
  G.choose("s3");
  await run(S3, { node: "gallery", jobs: { ...S3.jobs, generate: "g" }, ask: { kind: "gallery", job: "g", batch: "b",
    drops: [], pre: { decisions: { n1: "reject", n2: "approve" }, reasons: { n1: "몸 깨짐" } }, candidates: ["n1", "n2"].map(cand("g")) } });
  assert.deepEqual([els["gen-pos"].value, els["gen-save"].hidden, els["gen-save"].textContent, els["gen-save"].title], ["1", false, "판정 보내기", ""]);
  await shots("n1", "g");
  els["gen-rl-edit"].on.click();  // 사유 목록 창이 열려 있는 동안: 키가 뒤 그림을 넘기거나 판정하지 않는다
  assert.deepEqual([els["gen-rl-dlg"].open, key({ key: "ArrowRight" }), key({ code: "KeyA", key: "a" }), key({ code: "Digit1", key: "1" })],
    [true, false, false, false]);
  assert.deepEqual([els["gen-pos"].value, els["gen-label"].textContent, sent(S3)[0]], ["1", "거부 · 몸 깨짐 · n1", 0]);
  els["gen-rl-close"].on.click();
  assert.equal(key({ code: "KeyA", key: "a" }), true);  // 닫으면 다시 받는다: 첫 장을 승인으로 바꿈
  assert.deepEqual([els["gen-pos"].value, sent(S3)[0]], ["2", 0]);  // 다 찬 채 열린 갤러리는 바로 보내지 않는다(둘째 장도 고칠 수 있게)
  await shots("n2", "g");
  els["gen-reasons"].kids[0].on.click();
  assert.deepEqual([sent(S3)[0], els["gen-save"].hidden], [0, false]);
  els["gen-save"].on.click();
  assert.deepEqual(await reply("/api/runs/s3/resume", {}, 202),
    { action: "approve", feedback: "", decisions: { n1: "approve", n2: "reject" }, reasons: { n2: "자세 어색" } });

  pending.length = timers.length = 0;
  G.choose(null);
  G.showGen("cond");
  await list([]);  // (뒤 시험은 기본 사유 목록 · 고른 실행 없음 · 앞 프롬프트로)
  assert.equal(els["gen-reasons"].kids.length, 6);
  els["synth-prompt"].value = text0;
});

test("수정안(조각 26 · 42): 취소 탭에서 자세를 고르면 그 자세의 가장 최근 끝난 실행에 쓴 조건 · 프롬프트로 [수정안 만들기], [적용]을 누른 칸만 조건 카드에(다시 누르면 앞 값). 옛 실행은 까닭 한 줄, 판정부터 열면 설정만 받는다", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈
  const D1 = { id: "d1", flow: "yolo_synth", status: "done", node: "record", resumable: false, created: "2026-12-18T01:00:00Z", count: 24,
    posture: "lying_front", jobs: {}, input: { posture: "lying_front", heads: ["0", "150", "180", "210"], weather: ["맑음", "비"], time: ["점심"],
      camera: ["RGB"], clothes: ["무관"], gender: ["남"], prompt: "a person lying on the floor", count: 24, pitch_n: 1 } };
  const D2 = { ...D1, id: "d2", created: "2026-12-17T01:00:00Z" };  // 같은 자세의 앞 실행: 고르지 않음
  const D0 = { ...D1, id: "d0", posture: "sit_floor", created: "2026-12-18T02:00:00Z", input: { posture: "sit_floor", weather: ["맑음"], prompt: "", count: 12 } };  // 옛 꼴: 몸 방향 · 사람 칸 없음
  const W = { ...D1, id: "w1", status: "waiting", node: "gallery", created: "2026-12-18T03:00:00Z" };  // 판정 대기: 고르지 않음
  const MISS = { rank: [], table: {}, items: {}, postures: ["lying_front", "sit_floor"], runs: { stopped: 0, cancelled: 0 } };
  const lines = () => els["gen-advice"].kids.map((b) => [b.kids[0].kids[0].textContent, b.kids[0].kids[1].textContent, b.kids[1].textContent]);
  const apply = (i) => els["gen-advice"].kids[i].kids[0].kids.at(-1);
  const clothes = () => els["synth-cond"].kids[3].kids.slice(1);
  const picked = () => clothes().filter((b) => b.ariaPressed === "true").map((b) => b.textContent);
  const box = () => [!els["gen-advise"].hidden, els["gen-advise-msg"].textContent, !els["gen-to-cond"].hidden, lines().length];
  const posture = async (p, r) => {  // 취소 탭의 자세 고르기 -> 그 자세의 모음 + 가장 최근 끝난 실행
    els["gen-miss-posture"].value = p;
    els["gen-miss-posture"].on.change();
    await reply(`/api/synth/misses${p ? `?posture=${p}` : ""}`, MISS);
    if (r) await reply(`/api/runs/${r.id}?after=1000000`, { run: r, events: [], more: false });
  };
  const hid = els["synth"].hidden;
  pending.length = timers.length = 0;
  now = { ...now, background: "bg.png" };
  pickBg("bg.png");
  await done("v1", { bg_size: [1280, 720] });
  memory.set("agent_dash.card", JSON.stringify({ heads: ["0", "150", "180"] }));
  openGen();
  assert.ok(!("synth-advise" in els) && !("synth-advice" in els));  // 조건 카드에는 없다
  const none = clothes().find((b) => b.textContent === "지정 안 함");
  if (none.ariaPressed !== "true") none.on.click();
  for (const b of clothes()) if (b !== none && b.ariaPressed === "true") b.on.click();
  const prompt = els["synth-prompt"].value;
  els["synth"].hidden = true;  // 판정 칸(화면 틀이 단계를 적는다)
  els["synth"].dataset.step = "judge";
  G.choose(null);
  G.showGen("judge");
  els["gen-wait"].on.click();
  pending.length = 0;
  G.choose("w1");
  await reply("/api/runs/w1?after=1000000", { run: W, events: [], more: false });
  assert.deepEqual(box(), [false, "", false, 0]);  // 판정 대기에는 없다
  els["gen-quit"].on.click();  // 취소 탭: 실행 목록 대신 모음
  await reply("/api/synth/misses", MISS);
  ticks.at(-1)();  // 10초 목록(실행마다 자세)
  await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs: [W, D0, D1, D2] });
  await verdicts({ rows: [], counts: { d1: [24, 3], d0: [12, 2], d2: [24, 1] } });
  assert.deepEqual([box(), els["gen-miss-posture"].kids.map((o) => o.textContent)], [[false, "", false, 0], ["전체 자세", "누움 · 엎드림", "앉음 · 바닥"]]);  // 전체에는 없다
  pending.length = 0;
  await posture("lying_front", D1);  // 그 자세의 가장 최근 끝난 실행(앞 실행 d2 · 판정 대기 w1은 아님)
  assert.deepEqual([box(), waiting("/api/synth/advise")], [[true, "", false, 0], 0]);  // 누를 때만 묻는다
  els["gen-advise"].on.click();
  assert.equal(els["gen-advise"].disabled, true);
  els["gen-advise"].on.click();  // 답을 기다리는 동안은 한 번만
  assert.equal(waiting("/api/synth/advise"), 1);
  const sent = await reply("/api/synth/advise", { note: "사람을 조금 키워 보세요", changes: [
    { field: "heads", value: ["0", "45"], why: "<b>뒤쪽</b>이 어긋남", bad: [[22, 36], [0, 18]] },
    { field: "clothes", value: ["밝은"], why: "배경에 묻힘", bad: [[3, 8], [0, 0]] },
    { field: "prompt", value: "a person in an orange jacket", why: "구분", bad: null }] });
  const { count, pitch_n, prompt: used, ...card } = D1.input;
  assert.deepEqual(sent, { config: card, prompt: used });  // 카드가 아니라 그 실행에 쓴 조건
  assert.deepEqual(Object.keys(sent.config), ["posture", "heads", "weather", "time", "camera", "clothes", "gender"]);
  assert.deepEqual([els["gen-advise"].disabled, box()], [false, [true, "사람을 조금 키워 보세요", true, 3]]);
  assert.deepEqual(lines(), [["몸 방향", "150 · 180 · 210 빼기, 45 추가", "<b>뒤쪽</b>이 어긋남 · 탈락 · 거부 22/36(남는 값 0/18)"],
    ["옷", "지정 안 함 빼기, 밝은 추가", "배경에 묻힘 · 탈락 · 거부 3/8"], ["프롬프트", "a person in an orange jacket", "구분"]]);
  assert.deepEqual([on(), picked(), els["synth-prompt"].value], [["0°", "150°", "180°"], ["지정 안 함"], prompt]);  // 아직 그대로
  apply(0).on.click();
  assert.deepEqual([on(), JSON.parse(memory.get("agent_dash.card")).heads, apply(0).ariaPressed, apply(1).ariaPressed],
    [["0°", "45°"], ["0", "45"], "true", "false"]);
  apply(0).on.click();  // 다시 누르면 앞 값(그 실행 값이 아니라 카드에 있던 값)
  assert.deepEqual([on(), apply(0).ariaPressed], [["0°", "150°", "180°"], "false"]);
  apply(1).on.click();
  assert.deepEqual([picked(), JSON.parse(memory.get("agent_dash.cond")).clothes, apply(1).ariaPressed], [["밝은"], ["밝은"], "true"]);
  apply(1).on.click();
  assert.deepEqual([picked(), apply(1).ariaPressed], [["지정 안 함"], "false"]);
  apply(2).on.click();  // 프롬프트는 미리보기에 실려 초안에 저장된다
  assert.deepEqual([els["synth-prompt"].value, apply(2).ariaPressed, waiting("/api/synth/preview")], ["a person in an orange jacket", "true", 1]);
  apply(2).on.click();
  assert.deepEqual([els["synth-prompt"].value, apply(2).ariaPressed], [prompt, "false"]);
  pending.length = 0;
  await posture("sit_floor", D0);  // 옛 꼴: 단추 대신 까닭 한 줄, 앞 실행의 수정안은 버린다
  assert.deepEqual(box(), [false, "조건 기록이 없는 옛 실행이라 수정안을 만들 수 없습니다", false, 0]);
  pending.length = 0;
  await posture("lying_front", D1);
  assert.deepEqual([box(), waiting("/api/synth/advise")], [[true, "", false, 0], 0]);
  els["gen-advise"].on.click();
  await reply("/api/synth/advise", { detail: "이 자세의 거부 · 탈락이나 적어 둔 의견 기록이 없습니다" }, 400);
  assert.deepEqual([box(), els["gen-advise-msg"].className], [[true, "이 자세의 거부 · 탈락이나 적어 둔 의견 기록이 없습니다", false, 0], "error"]);
  els["gen-advise"].on.click();
  await reply("/api/synth/advise", { changes: [], note: "" });
  assert.deepEqual([box(), els["gen-advise-msg"].className], [[true, "바꿀 것 없음", false, 0], "meta"]);
  els["gen-advise"].on.click();
  await reply("/api/synth/advise", { changes: [{ field: "heads", value: ["0"], why: "", bad: null }], note: "남김" });
  pending.length = 0;
  G.showGen("cond");  // 조건 칸(샘플 자리)에는 없다
  assert.deepEqual(box(), [false, "", false, 0]);
  pending.length = 0;
  G.showGen("judge");  // 다시 들어오면 모음 · 실행을 새로 받는다. 같은 실행이면 수정안 그대로(Claude를 또 부르지 않게)
  await reply("/api/synth/misses?posture=lying_front", MISS);
  await reply("/api/runs/d1?after=1000000", { run: D1, events: [], more: false });
  assert.deepEqual([box(), waiting("/api/synth/advise")], [[true, "남김", true, 1], 0]);

  // 판정부터 연 화면(조건 카드 설정을 아직 안 받음): 누를 때 설정만 받고 미리보기는 돌리지 않는다
  await import("data:text/javascript," + encodeURIComponent(`${patched}\n// 판정부터`));
  pending.length = 0;
  els["gen-advise"].on.click();
  await reply("/api/synth", SETUP({ batch: { ...BATCH, cond: COND5, gen: GEN }, draft: { values: { ...DRAFT, background: "bg.png" }, prompt: "",
    previews: [], updated: null } }));
  assert.deepEqual([waiting("/api/synth/preview"), waiting("/api/synth/advise")], [0, 1]);
  await reply("/api/synth/advise", { changes: [{ field: "heads", value: ["0", "45"], why: "", bad: null }], note: "" });
  assert.deepEqual(lines().map((l) => l[1]), ["150 · 180 · 210 빼기, 45 추가"]);
  apply(0).on.click();  // 카드 기억에서 몸 방향을 꺼내 바꾼다
  assert.deepEqual([JSON.parse(memory.get("agent_dash.card")).heads, apply(0).ariaPressed, waiting("/api/synth/preview")], [["0", "45"], "true", 0]);
  apply(0).on.click();
  assert.deepEqual(JSON.parse(memory.get("agent_dash.card")).heads, ["0", "150", "180"]);
  G.choose(null);
  els["synth"].hidden = hid;
});

test("완료 · 취소(조각 42): 완료 = 승인 장이 있는 실행(승인 장만 보임), 판정 대기 = 오른쪽 목록, 저장하면 승인 장이 있으면 완료 · 없으면 취소로. 취소 = 이유 순위 · 몰린 조건 · 근거 장", async () => {
  const G = await import("data:text/javascript," + encodeURIComponent(genSrc));  // 앞 시험과 같은 모듈(취소 탭)
  const R = (id, more = {}) => ({ id, flow: "yolo_synth", status: "done", node: "record", resumable: false, created: "2026-12-18T01:00:00Z",
    count: 24, posture: "stand", input: { count: 24, posture: "stand" }, jobs: { generate: "g" }, ask: null, ...more });
  const gallery = { kind: "gallery", job: "g", batch: "b", count: 24, drops: [], candidates: [{ name: "n1", img: "img/n1.jpg", box: null,
    pitch: 20, dist: 4, conditions: {}, head: 0, job: "g" }] };
  const E1 = R("e1"), E2 = R("e2"), E0 = R("e0"), W1 = R("w1", { status: "waiting", node: "gallery" }), W2 = R("w2", { status: "running", node: "generate" });
  const W3 = R("w3", { status: "waiting", node: "gallery", created: "2026-12-18T05:00:00Z" });
  const COUNTS = { e1: [3, 2], e2: [3, 1], e0: [3, 0] };  // [기록 줄 수, 승인 수]: e0 = 승인 0장
  const list = async (runs, more = {}) => {
    await reply("/api/workflows", { flows: [{ name: "yolo_synth" }], runs });
    await verdicts({ rows: [], counts: COUNTS, ...more });
  };
  const run = (r, more = {}) => reply(`/api/runs/${r.id}?after=1000000`, { run: { ...r, ...more }, events: [], more: false });
  const row = (run, name, verdict, reason = null) => ({ run, name, verdict, reason, job: "g", images: true, attempts: [{}], conditions: {}, head: 0,
    ...(verdict === "자동 탈락" ? { drop: "틀 어긋남" } : {}) });
  const ids = (id) => els[id].kids.map((b) => b.dataset.id);
  const cells = () => els["gen-total"].textContent;
  const area = { closest: (q) => (q === "#design-2d" ? {} : null) };
  const key = (more) => {
    const e = ev({ key: "", code: "", target: area, ...more });
    for (const f of docOn.keydown || []) f(e);
    return e;
  };
  pending.length = timers.length = 0;
  els["gen-miss-posture"].value = "";  // 앞 시험이 고른 자세를 푼다(전체)
  els["gen-miss-posture"].on.change();
  G.choose(null);
  els["gen-end"].on.click();  // 완료 탭
  pending.length = 0;
  G.showGen("judge");
  await list([W2, W1, E1, E2, E0]);
  assert.deepEqual([els["design-2d"].dataset.tab, els["gen-end"].textContent, ids("gen-runs")],
    ["end", "완료", ["e1", "e2"]]);  // 승인 0장(e0)은 취소
  await run(E1);
  await list([W2, W1, E1, E2, E0], { rows: [row("e1", "n1", "승인"), row("e1", "n2", "거부", "자세 어색"), row("e1", "n3", "자동 탈락"), row("e1", "n4", "승인")] });
  assert.equal(cells(), "/2");  // 완료는 승인 장만
  assert.equal(key({ code: "BracketRight", key: "]" }).prevented, true);  // ] = 다음 실행
  await run(E2);
  await list([W2, W1, E1, E2, E0], { rows: [row("e2", "m1", "승인")] });
  assert.equal(els["gen-runs"].kids[1].ariaCurrent, "true");

  pending.length = 0;  // 완료 탭에서 받던 그림(e1 n1 · e2 m1)은 버린다
  els["gen-wait"].on.click();  // 판정 대기도 오른쪽 목록(조각 78: 위 [실행 ▾] 뺌), 판정 대기부터
  const at = () => els["gen-runs"].kids.map((b) => [b.dataset.id, b.kids[0].textContent, b.ariaCurrent]);
  assert.deepEqual([els["design-2d"].dataset.tab, at(), "gen-pick" in els], ["wait", [["w2", "실행중", null], ["w1", "판정 대기", "true"]], false]);
  key({ code: "BracketLeft", key: "[" });  // [ = 앞 실행(‹ › 단추는 뺌, 조각 73)
  assert.deepEqual([at()[0][2], waiting("/api/runs/w2?after=1000000")], ["true", 1]);
  els["gen-runs"].kids[1].on.click();
  await run(W1, { ask: gallery });
  await reply("/api/jobs/g/image/img/n1.jpg", {});
  key({ code: "KeyA" });  // 한 장뿐: 판정 = 바로 보냄
  await reply("/api/runs/w1/resume", { detail: "다른 작업이 도는 중입니다" }, 409);
  assert.deepEqual([els["gen-save"].hidden, els["gen-save"].disabled, els["gen-err"].textContent], [false, false, "다른 작업이 도는 중입니다"]);  // 못 보내면 [판정 다시 보내기]
  assert.deepEqual([els["gen-save"].textContent, els["gen-save"].title], ["판정 다시 보내기", "보내지 못한 판정을 다시 보냄"]);
  els["gen-save"].on.click();
  assert.deepEqual(await reply("/api/runs/w1/resume", {}, 202), { action: "approve", feedback: "", decisions: { n1: "approve" }, reasons: {} });
  await run(W1, { status: "done" });
  await list([W2, { ...W1, status: "done" }, E2, E1, E0], { counts: { ...COUNTS, w1: [1, 1] }, rows: [row("w1", "n1", "승인")] });
  assert.deepEqual([els["design-2d"].dataset.tab, ids("gen-runs"), els["gen-runs"].kids[0].ariaCurrent], ["end", ["w1", "e2", "e1"], "true"]);  // 저장하면 바로 완료

  pending.length = 0;  // 완료로 옮긴 w1의 그림 요청은 버린다
  G.choose("w3");
  await run(W3, { ask: gallery });
  await reply("/api/jobs/g/image/img/n1.jpg", {});
  key({ code: "Digit2", key: "2" });  // 2 = 몸 깨짐 -> 바로 보냄
  assert.deepEqual((await reply("/api/runs/w3/resume", {}, 202)).reasons, { n1: "몸 깨짐" });
  await run(W3, { status: "done" });
  pending.length = 0;
  G.showGen("judge");
  await list([{ ...W3, status: "done" }, E2, E1, E0], { counts: { ...COUNTS, w3: [1, 0] } });
  assert.deepEqual([els["design-2d"].dataset.tab, els["gen-view"].hidden, els["gen-miss"].hidden, waiting("/api/synth/misses")],
    ["stop", true, false, 1]);  // 승인 0장: 바로 취소(모음)

  const mi = (i, reason, auto = false) => ({ run: "e1", created: "2026-12-18T01:00:00Z", posture: "stand", name: `m${i}`, job: "g",
    img: `img/m${i}.jpg`, box: auto ? null : [1, 2, 3, 4], reason, auto, head: 30, conditions: { weather: "맑음" }, images: true });
  const MISS = { rank: [{ reason: "자세 어색", n: 30, auto: false }, { reason: "틀 어긋남", n: 2, auto: true }],
    table: { heads: { 0: { n: 40, bad: { "자세 어색": 10 } }, 30: { n: 20, bad: { "자세 어색": 20, "틀 어긋남": 2 } } },
      weather: { 맑음: { n: 60, bad: { "자세 어색": 30, "틀 어긋남": 2 } } } },
    items: { "자세 어색": Array.from({ length: 24 }, (_, i) => mi(i, "자세 어색")), "틀 어긋남": [mi(90, "틀 어긋남", true), mi(91, "틀 어긋남", true)] },
    postures: ["stand"], runs: { stopped: 1, cancelled: 2 } };
  await reply("/api/synth/misses", MISS);
  const rank = () => els["gen-miss-rank"].kids.map((b) => [b.kids[0].textContent, !b.kids[1].hidden, b.kids[2].textContent, b.kids[3].value, b.kids[3].max]);
  const conds = () => els["gen-miss-cond"].kids.map((r) => r.kids.map((k) => k.textContent));
  const hot = () => els["gen-miss-cond"].kids.map((r) => r.kids.filter((k) => k.className === "pill warn").map((k) => k.textContent));
  assert.deepEqual([rank(), els["gen-miss-rank"].kids[0].ariaCurrent], [[["자세 어색", false, "30", 30, 30], ["틀 어긋남", true, "2", 2, 30]], "true"]);  // 많이 나온 이유부터
  assert.deepEqual([els["gen-miss-sum"].textContent, els["gen-miss-head"].textContent, els["gen-miss-evh"].textContent],
    ["거부 30장 · 자동 탈락 2장 · 샘플에서 그만둔 실행 1 · 취소한 실행 2", "자세 어색 · 30장", "근거 장 24/30"]);  // 장 수 · 실행 수를 가름(조각 82)
  assert.equal(els["gen-miss-evh"].title, "최근 24장만 보임");
  assert.deepEqual([conds(), hot()], [[["몸 방향", "30° 20/20", "0° 10/40", "전체 30/60"], ["날씨", "맑음 30/60", "전체 30/60"]], [["30° 20/20"], []]]);  // 몰린 값만 강조
  const thumbs = els["gen-miss-ev"].kids;
  assert.deepEqual([thumbs.length, waiting("/api/jobs/g/image/img/m0.jpg"), waiting("/api/jobs/g/image/img/m1.jpg")], [24, 1, 0]);  // 작은 그림은 하나씩 차례로
  await reply("/api/jobs/g/image/img/m0.jpg", {});
  assert.equal(waiting("/api/jobs/g/image/img/m1.jpg"), 1);
  thumbs[0].on.click();  // 누르면 크게
  await reply("/api/jobs/g/image/img/m0.jpg", {});
  assert.deepEqual([els["gen-miss-big"].hidden, els["gen-miss-at"].textContent], [false, "일어섬 · 몸 방향 30° · 맑음"]);
  assert.deepEqual([thumbs[0].className ?? "", thumbs[0].ariaCurrent, thumbs[1].ariaCurrent], ["", "true", null]);  // 누른 장 표시(전역 .ev와 안 겹치게 클래스 없음)
  els["gen-miss-rank"].kids[1].on.click();  // 다른 이유
  assert.deepEqual([els["gen-miss-head"].textContent, els["gen-miss-evh"].textContent, els["gen-miss-ev"].kids.length, els["gen-miss-big"].hidden, hot()],
    ["틀 어긋남 · 2장", "근거 장 2", 2, true, [["30° 2/20"], []]]);
  assert.equal(els["gen-miss-evh"].title, "");
  assert.deepEqual(els["gen-miss-posture"].kids.map((o) => [o.value, o.textContent]), [["", "전체 자세"], ["stand", "일어섬"]]);
  pending.length = 0;  // 다시 열 때 받던 w3 조회는 버린다
  els["gen-miss-posture"].value = "stand";
  els["gen-miss-posture"].on.change();
  assert.deepEqual([waiting("/api/synth/misses?posture=stand"), waiting("/api/runs/w3?after=1000000")], [1, 1]);  // 그 자세의 가장 최근 끝난 실행(수정안)
  pending.length = 0;
  els["gen-wait"].on.click();
  G.choose(null);
});

// Yolo Detect 시작 화면 · 자동 저장 · 저장 물음 -----------------
const BASE = { posture: "stand", seed: 1, pitch: 20, dist: 4, head: 0, x: 0.5, y: 0.8, size: 0.3 };  // 등록표 기본값
const FULL = Object.fromEntries(Object.entries(FIELDS).map(([k, f]) => [k, k in BASE ? { ...f, default: BASE[k] } : f]));
const ROW = { values: { ...DRAFT, posture: "lying_back", head: 200, background: "bg.png", ...J }, count: 0, kinds: {}, work: "ab".repeat(16),
  first: "2026-12-17T01:02:00+00:00", last: "2026-12-17T01:02:00+00:00" };
const START = (more = {}) => SETUP({ fields: FULL, draft: { values: { ...DRAFT, head: 77 }, prompt: "", previews: [], updated: null }, used: [ROW], ...more });
const auto = () => ticks.filter((f) => f.name === "auto").at(-1)();  // 10초마다
const leave = (to, from = "#design/detect/pose") => {  // 주소가 to로 바뀜 -> 저장 물음이 막았는지
  let stopped = false;
  globalThis.location.hash = to;
  winOn.hashchange({ oldURL: `http://x/${from}`, stopImmediatePropagation() { stopped = true; } });
  return stopped;
};
const ask = () => document.getElementById("synth-leave");
const answer = (v) => { ask().open = false; ask().returnValue = v; return ask().on.close(); };
const saves = () => waiting("/api/synth/save");
async function begin(name) {  // 새로 연 화면의 시작 화면에서 [새로 만들기] -> 자세 칸의 첫 그림까지
  pending.length = timers.length = ticks.length = went.length = 0;
  ask().open = false;
  await import("data:text/javascript," + encodeURIComponent(`${patched}\n// ${name}`));
  step("start");
  await reply("/api/synth", START());
  assert.equal(waiting("/api/synth/preview"), 0, "고르기 전에는 그리지 않는다");
  globalThis.location.hash = "#design/detect";
  await els["synth-new"].on.click();
  assert.equal(globalThis.location.hash, "#design/detect/pose");
  step("pose");
  await reply("/api/synth", START());
  now = { ...BASE, background: null, ...J };
  assert.deepEqual((await done(`${name}1`)).values, BASE, "초안이 아니라 등록표 기본값");
}

test("시작 화면: [새로 만들기] = 기본값, 목록은 돌아올 때마다 새로 받고 고르면 그 자세로 자세 칸. 카드 아래는 기능 단추만", async () => {
  await begin("ka");
  step("start");
  await reply("/api/synth", START());
  assert.deepEqual([els["synth-used"].kids.length, saves(), waiting("/api/synth/preview")], [1, 0, 0]);  // 바꾼 것이 없으면 저장도 없다
  const [card, foot] = els["synth-used"].kids[0].kids;
  assert.deepEqual(foot.kids.map((b) => b.ariaLabel), ["사본", "즐겨찾기", "삭제"], "시간 없이 기능 단추만(조각 32)");
  assert.equal(els["synth-more"].hidden, true, "[최근]이 두 줄 안이면 [더보기] 없음");
  globalThis.location.hash = "#design/detect";
  card.on.click();
  assert.equal(globalThis.location.hash, "#design/detect/pose");
  step("pose");
  now = { ...ROW.values };
  assert.deepEqual((await done("w2")).values, { ...ROW.values });
});

test("자세 생성 화면의 즐겨찾기 · 삭제: 별표 = 맨 앞으로, 삭제는 물어보고, 답으로 온 목록으로 바로 다시 그린다", async () => {
  await begin("kf");
  step("start");
  const A = { ...ROW, id: "a1", star: false }, B = { ...ROW, id: "b2", star: false, work: "cd".repeat(16), first: "2026-12-16T01:02:00+00:00" };
  await reply("/api/synth", START({ used: [A, B] }));
  const cards = () => els["synth-used"].kids.map((c) => c.kids[1]), stars = () => cards().map((f) => f.kids[1].ariaPressed);
  const [, star, trash] = cards()[1].kids;  // 사본 · 별 · 삭제(시간은 안 보임, 조각 32)
  assert.deepEqual([star.ariaLabel, star.ariaPressed, trash.ariaLabel], ["즐겨찾기", "false", "삭제"]);
  star.on.click();
  assert.deepEqual(await reply("/api/synth/used", { used: [A, { ...B, star: true }] }), { id: "b2", star: true });
  assert.deepEqual(stars(), ["true", "false"], "즐겨찾기가 더 오래된 것이어도 앞");
  cards()[0].kids[1].on.click();
  assert.deepEqual(await reply("/api/synth/used", { used: [A, B] }), { id: "b2", star: false });
  const asked = [];
  globalThis.confirm = (t) => (asked.push(t), false);
  cards()[0].kids[2].on.click();
  await settle();
  assert.deepEqual([asked, waiting("/api/synth/used")], [["이 자세를 지울까요?"], 0]);
  globalThis.confirm = () => true;
  cards()[0].kids[2].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual(await reply("/api/synth/used", { used: [B] }), { id: "a1", star: null });
  assert.equal(cards().length, 1);
  cards()[0].kids[2].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  await reply("/api/synth/used", { detail: "없는 자세입니다" }, 404);
  assert.deepEqual([els["synth-used-err"].textContent, cards().length], ["없는 자세입니다", 1]);
});

test("자세 카드 [+] = 사본: 그 값으로 새 작업을 열어 원본 줄은 그대로, 바꾸면 새 줄", async () => {
  await begin("kp");
  step("start");
  await reply("/api/synth", START({ used: [{ ...ROW, id: "r1" }] }));
  const [copy, star] = els["synth-used"].kids[0].kids[1].kids;
  assert.deepEqual([copy.ariaLabel, copy.title, star.ariaLabel], ["사본", "사본", "즐겨찾기"]);
  globalThis.location.hash = "#design/detect";
  copy.on.click();
  assert.equal(globalThis.location.hash, "#design/detect/pose");
  step("pose");
  now = { ...ROW.values };
  assert.deepEqual((await done("c1")).values, { ...ROW.values });
  els["synth-sub"].kids[1].on.click();  // 엎드림
  now = { ...now, posture: "lying_front" };
  await done("c2");
  auto();
  await settle();
  const sent = await reply("/api/synth/save", { ok: true });
  assert.ok(sent.id !== ROW.work && /^[0-9a-f]{32}$/.test(sent.id) && sent.values.posture === "lying_front");  // 원본 작업 줄이 아닌 새 줄
});

test("자세 목록(조각 31): 칩 [최근] [목록 장 수] … [+] [톱니](조각 54), 목록을 고른 채 만들거나 고치면 그 목록에 저장", async () => {
  await begin("kl");
  const K = "set_예시", { work: _w, ...bare } = ROW, KROW = { ...bare, id: "c".repeat(40), list: K, shot: "d".repeat(40), box: [1, 2, 3, 4] };
  const MORE = { lists: [K, "b"], used: [ROW, KROW] }, row = () => els["synth-lists"];
  const chips = () => row().kids.map((b) => [b.ariaLabel ?? b.textContent, b.ariaPressed]);  // [+] · 톱니는 아이콘 + 툴팁(조각 54)
  step("start");
  await reply("/api/synth", START(MORE));
  assert.deepEqual(chips(), [["최근", "true"], [`${K} 1`, "false"], ["b 0", "false"], ["새 목록", undefined], ["목록 설정", undefined]]);
  assert.equal(els["synth-used"].kids.length, 1, "[최근] = 쓴 줄 · 작업 줄(넣어 둔 목록 줄은 목록에만)");
  row().kids[1].on.click();
  assert.deepEqual([chips()[1][1], chips()[0][1], els["synth-new"].hidden, els["synth-used"].kids.length], ["true", "false", false, 1]);
  assert.equal(waiting(`/api/synth/used/${KROW.shot}.png`), 1, "카드 = 3D 깊이 그림");
  globalThis.location.hash = "#design/detect";
  els["synth-used"].kids[0].kids[0].on.click();  // 목록 카드를 고치면 그 목록에 새 줄
  step("pose");
  now = { ...BASE, background: "bg.png", ...KROW.values };
  await done("l1");
  els["synth-sub"].kids[1].on.click();
  now = { ...now, posture: "lying_front" };
  await done("l2");
  auto();
  await settle();
  const one = await reply("/api/synth/save", { ok: true });
  assert.deepEqual([one.list, one.values.posture], [K, "lying_front"]);
  step("start");
  await reply("/api/synth", START(MORE));
  assert.deepEqual([chips()[0][1], chips()[1][1], els["synth-used"].kids.length], ["true", "false", 1], "돌아오면 [최근](조각 38)");

  row().kids[0].on.click();
  const [, kc, bc] = row().kids, at = (b, left, right) => { b.getBoundingClientRect = () => ({ left, right, top: 0, bottom: 30 }); };
  at(kc, 60, 160);
  at(bc, 170, 230);
  const ev = (clientX) => ({ button: 0, pointerId: 1, clientX, clientY: 10, type: "pointerup" });
  const drop = (b, x) => {  // 끌어 놓기 -> 끈 뒤 누름을 막는 짧은 표시를 푸는 함수
    const n = timers.length;
    b.on.pointerdown(ev(100));
    b.on.pointermove(ev(x));
    b.on.pointerup(ev(x));
    return () => timers.splice(n, 1)[0]?.();
  };
  drop(kc, 104)();
  assert.equal(waiting("/api/synth/lists/order"), 0, "조금 움직인 것은 누름");
  drop(kc, 300)();
  assert.equal(waiting("/api/synth/lists/order"), 0, "목록 칩 밖에 놓으면 그대로");
  const reset = drop(kc, 200);
  assert.deepEqual(chips().map((c) => c[0]), ["최근", "b 0", `${K} 1`, "새 목록", "목록 설정"], "놓은 자리로 바로");
  kc.on.click();
  assert.equal(chips()[0][1], "true", "끈 뒤의 누름은 목록을 바꾸지 않는다");
  reset();
  assert.deepEqual(await reply("/api/synth/lists/order", { lists: ["b", K] }), { names: ["b", K] });
  const key = (b, k) => b.on.keydown({ altKey: true, key: k, preventDefault() {} });
  key(row().kids[1], "ArrowLeft");
  assert.equal(waiting("/api/synth/lists/order"), 0, "[최근] 앞으로는 못 감");
  key(row().kids[2], "ArrowLeft");
  assert.equal(globalThis.focused.textContent, `${K} 1`, "옮긴 칩에 초점");
  await reply("/api/synth/lists/order", { detail: "목록이 바뀌었습니다" }, 400);
  assert.deepEqual([chips().map((c) => c[0]), els["synth-used-err"].textContent], [["최근", "b 0", `${K} 1`, "새 목록", "목록 설정"], "목록이 바뀌었습니다"], "실패하면 되돌림");

  const plus = row().kids.at(-2);
  assert.deepEqual([plus.title, plus.className, plus.kids.length, plus.textContent], ["새 목록", "sact-btn", 1, undefined], "[+] = 아이콘 + 툴팁만(조각 54)");
  plus.on.click();
  const box = row().kids.at(-2);
  assert.equal(globalThis.focused, box, "[+] 자리에 이름 칸");
  box.on.keydown({ key: "Escape", preventDefault() {} });
  assert.equal(row().kids.at(-2).ariaLabel, "새 목록");
  row().kids.at(-2).on.click();
  const name = row().kids.at(-2);
  name.value = " 새목록 ";
  name.on.keydown({ key: "Enter", isComposing: true, preventDefault() {} });
  assert.equal(waiting("/api/synth/lists"), 0, "한글 조합 중 Enter는 넘김");
  name.on.keydown({ key: "Enter", preventDefault() {} });
  assert.deepEqual(await reply("/api/synth/lists", { detail: "이미 있는 목록입니다" }, 409), { name: "새목록" });
  assert.deepEqual([row().kids.at(-2), els["synth-used-err"].textContent], [name, "이미 있는 목록입니다"], "실패하면 칸을 남겨 고친다");
  name.on.keydown({ key: "Enter", preventDefault() {} });
  await reply("/api/synth/lists", { lists: ["b", K, "새목록"] });
  assert.deepEqual([chips().at(-3), chips().at(-1)[0], els["synth-used"].kids.length], [["새목록 0", "true"], "목록 설정", 0], "만든 목록으로");
  await els["synth-new"].on.click();  // 목록 안에서 새로 만들기 -> 그 목록에 저장
  step("pose");
  now = { ...BASE, background: null, ...J };
  await done("l3");
  els["synth-posture"].kids[2].on.click();
  now = { ...now, posture: "lying_back" };
  await done("l4");
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).list, "새목록");
  step("start");
  await reply("/api/synth", START({ lists: [K] }));
  assert.deepEqual(chips().map((c) => c[1]), ["true", "false", undefined, undefined], "고른 목록이 없어지면 [최근]으로");
});

test("목록 [+] · 톱니(조각 54): 톱니 = 고른 목록 자리에 이름 칸 + 휴지통, [최근]이면 꺼짐, 다시 누르면 닫힘", async () => {
  await begin("ld");
  const K = "set_예시", { work: _w, ...bare } = ROW, KROW = { ...bare, id: "c".repeat(40), list: K };
  const row = () => els["synth-lists"], names = () => row().kids.map((b) => b.dataset.name ?? b.ariaLabel ?? b.textContent), gear = () => row().kids.at(-1);
  step("start");
  await reply("/api/synth", START({ lists: [K, "b", "c"], used: [ROW, KROW] }));
  assert.deepEqual(names(), ["최근", K, "b", "c", "새 목록", "목록 설정"], "고른 칩 옆 휴지통 없음");
  assert.deepEqual([gear().title, gear().className, gear().kids.length, gear().textContent, gear().disabled], ["목록 설정", "sact-btn", 1, undefined, true], "[최근]이면 꺼짐, 아이콘 + 툴팁만");
  row().kids[2].on.click();
  assert.deepEqual([names(), gear().disabled], [["최근", K, "b", "c", "새 목록", "목록 설정"], false]);
  const g = gear();
  g.on.pointerdown({ preventDefault() { g.kept = true; } });
  g.on.click();
  assert.deepEqual([g.kept, names(), globalThis.focused, row().kids[2].value, gear().className], [true, ["최근", K, "b 새 이름", "b 지우기", "c", "새 목록", "목록 설정"], row().kids[2], "b", "sact-btn on"], "고른 목록 자리에 이름 칸 + 휴지통, 누를 때 칸 초점을 뺏지 않음");
  gear().on.click();
  assert.deepEqual([names(), gear().className], [["최근", K, "b", "c", "새 목록", "목록 설정"], "sact-btn"], "다시 누르면 닫힘");
  gear().on.click();
  row().kids[2].value = "b2";
  row().kids[2].on.keydown({ key: "Enter", preventDefault() {} });
  assert.deepEqual(await reply("/api/synth/lists/edit", { lists: [K, "b2", "c"], used: [ROW, KROW] }), { name: "b", to: "b2" });
  assert.deepEqual(names(), ["최근", K, "b2", "c", "새 목록", "목록 설정"], "바꾼 이름을 고른 채 닫힘");
  row().kids[1].on.click();
  gear().on.click();
  const asked = [];
  globalThis.confirm = (q) => (asked.push(q), false);
  row().kids[2].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual([asked, waiting("/api/synth/lists/edit")], [[`${K} 목록을 지울까요? 그 안의 자세 1장도 지웁니다`], 0]);
  globalThis.confirm = () => true;
  row().kids[2].on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual(await reply("/api/synth/lists/edit", { lists: ["b2", "c"], used: [ROW] }), { name: K, to: null });
  assert.deepEqual([names(), gear().disabled], [["최근", "b2", "c", "새 목록", "목록 설정"], true], "지운 목록을 보고 있었으면 [최근]으로");
});

test("목록 이름 바꾸기 · 지우기(조각 32): 두 번 누름 · F2 = 그 자리에 이름 칸 + [지우기], Enter = 바꿈(작업 중인 자세도 따라감), 지우기는 물어보고 그 목록의 자세까지", async () => {
  await begin("kr");
  const K = "set_예시", { work: _w, ...bare } = ROW, KROW = { ...bare, id: "c".repeat(40), list: K }, START2 = START({ lists: [K, "b"], used: [ROW, KROW] });
  const row = () => els["synth-lists"], chips = () => row().kids.map((b) => [b.textContent, b.ariaPressed]), t0 = performance.now;
  let t = 1000;
  performance.now = () => t;
  step("start");
  await reply("/api/synth", START2);
  row().kids[1].on.click();
  assert.equal(els["synth-more"].hidden, true, "목록은 다 보임");
  globalThis.location.hash = "#design/detect";
  await els["synth-new"].on.click();  // 그 목록의 작업
  step("pose");
  now = { ...BASE, background: null, ...J };
  await done("r1");
  els["synth-posture"].kids[2].on.click();
  now = { ...now, posture: "lying_back" };
  await done("r2");
  step("start");
  await reply("/api/synth", START2);

  t += 500;
  row().kids[1].on.click();  // 느린 두 번째 누름 = 그냥 누름
  assert.equal(row().kids[1].textContent, `${K} 1`);
  t += 200;
  row().kids[1].on.click();  // 두 번 누름
  const box = row().kids[1], del = row().kids[2];
  assert.deepEqual([box.value, globalThis.focused, del.ariaLabel, row().kids.length], [K, box, `${K} 지우기`, 6]);
  box.on.blur({ relatedTarget: del });
  assert.equal(row().kids[1], box, "[지우기]로 옮겨 가는 동안은 칸을 둔다");
  box.on.keydown({ key: "Escape", preventDefault() {} });
  assert.deepEqual(chips()[1], [`${K} 1`, "true"]);
  row().kids[1].on.keydown({ key: "F2", preventDefault() {} });
  const name = row().kids[1];
  name.value = " k2 ";
  name.on.keydown({ key: "Enter", isComposing: true, preventDefault() {} });
  assert.equal(waiting("/api/synth/lists/edit"), 0, "한글 조합 중 Enter는 넘김");
  name.on.keydown({ key: "Enter", preventDefault() {} });
  assert.deepEqual(await reply("/api/synth/lists/edit", { detail: "이미 있는 목록입니다" }, 409), { name: K, to: "k2" });
  assert.deepEqual([row().kids[1], els["synth-used-err"].textContent], [name, "이미 있는 목록입니다"], "실패하면 칸을 남겨 고친다");
  name.on.keydown({ key: "Enter", preventDefault() {} });
  await reply("/api/synth/lists/edit", { lists: ["k2", "b"], used: [ROW, { ...KROW, list: "k2" }] });
  assert.deepEqual(chips(), [["최근", "false"], ["k2 1", "true"], ["b 0", "false"], [undefined, undefined], [undefined, undefined]], "바꾼 목록을 고른 채");
  row().kids[2].on.keydown({ key: "F2", preventDefault() {} });
  row().kids[2].value = "b";
  row().kids[2].on.keydown({ key: "Enter", preventDefault() {} });
  assert.deepEqual([waiting("/api/synth/lists/edit"), chips()[2][0]], [0, "b 0"], "같은 이름이면 닫기만");

  t += 1000;
  row().kids[2].on.click();
  t += 100;
  row().kids[2].on.click();
  const trash = row().kids[3], asked = [];
  globalThis.confirm = (q) => (asked.push(q), false);
  trash.on.pointerdown({ preventDefault() { trash.kept = true; } });
  trash.on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual([trash.kept, asked, waiting("/api/synth/lists/edit")], [true, ["b 목록을 지울까요? 그 안의 자세 0장도 지웁니다"], 0]);
  globalThis.confirm = () => true;
  trash.on.click();
  await settle();  // 확인창(ask) 답 뒤에 보낸다
  assert.deepEqual(await reply("/api/synth/lists/edit", { lists: ["k2"], used: [ROW, { ...KROW, list: "k2" }] }), { name: "b", to: null });
  assert.deepEqual(chips(), [["최근", "true"], ["k2 1", "false"], [undefined, undefined], [undefined, undefined]], "지운 목록을 보고 있었으면 [최근]으로");
  performance.now = t0;

  step("pose");
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).list, "k2", "작업 중인 자세도 새 이름으로");
});

test("자세 골라 옮기기(조각 59): [선택] -> 카드를 누르면 고름(열지 않음), 옮길 목록은 지금 목록 빼고(기본 = 마지막에 보던 · 옮긴 목록), [옮기기] = 답으로 다시 그리고 끝. 작업 중인 자세도 따라감", async () => {
  await begin("mv");
  const name = els["synth-name"];
  name.value = "옮길 자세";
  name.on.input();
  auto();
  await settle();
  const wid = (await reply("/api/synth/save", { ok: true })).id, { work: _w, ...bare } = ROW;
  const W = { ...ROW, id: "1".repeat(40), work: wid }, A = { ...ROW, id: "2".repeat(40), first: "2026-12-16T05:00:00+00:00" }, B = { ...bare, id: "3".repeat(40), count: 1, first: "2026-12-16T01:02:00+00:00" };
  const row = () => els["synth-lists"], cards = () => els["synth-used"].kids, pick = els["synth-pick"], bar = els["synth-pickbar"], to = els["synth-pick-to"];
  const sel = () => cards().map((c) => c.classList.on.has("sel")), shown = () => [pick.hidden, bar.hidden, els["design-start"].classList.on.has("picking")];
  step("start");
  await reply("/api/synth", START({ lists: ["a", "b"], used: [W, A, B] }));
  assert.deepEqual([pick.disabled, shown()], [false, [false, true, false]]);
  row().kids[1].on.click();  // a를 보다가
  row().kids[0].on.click();  // [최근]으로: 옮길 목록 기본값 = a
  pick.on.click();
  assert.deepEqual([shown(), els["synth-pick-n"].textContent, to.kids.map((o) => o.value), to.value, els["synth-pick-go"].disabled], [[true, false, true], "0개", ["a", "b"], "a", true]);
  const hash = globalThis.location.hash, before = ours();
  cards()[0].kids[0].on.click();
  assert.deepEqual([sel(), cards()[0].kids[0].ariaPressed, els["synth-pick-n"].textContent, els["synth-pick-go"].disabled, globalThis.location.hash, ours()], [[true, false, false], "true", "1개", false, hash, before], "누르면 고름(자세 칸을 열지 않음)");
  cards()[0].kids[0].on.click();
  assert.deepEqual([sel(), els["synth-pick-n"].textContent], [[false, false, false], "0개"], "다시 누르면 뺌");
  cards()[0].kids[0].on.click();
  cards()[2].kids[0].on.click();
  to.value = "b";
  to.on.change();
  els["synth-pick-go"].on.click();
  await reply("/api/synth/used/move", { detail: "없는 자세가 있습니다(새로 고침)" }, 404);
  assert.deepEqual([els["synth-used-err"].textContent, shown(), sel()], ["없는 자세가 있습니다(새로 고침)", [true, false, true], [true, false, true]], "실패하면 고른 채로");
  els["synth-pick-go"].on.click();
  assert.deepEqual(await reply("/api/synth/used/move", { used: [{ ...W, list: "b" }, A, { ...B, list: "b" }] }), { ids: [W.id, B.id], to: "b" });
  assert.deepEqual([els["synth-used-err"].textContent, shown(), sel(), row().kids[2].textContent], ["", [false, true, false], [false, false, false], "b 2"], "옮기면 끝");
  pick.on.click();
  assert.equal(to.value, "b", "다음에도 방금 옮긴 목록");
  els["synth-pick-x"].on.click();
  assert.deepEqual(shown(), [false, true, false]);
  row().kids[2].on.click();  // b: 옮길 목록은 a만
  pick.on.click();
  assert.deepEqual([to.kids.map((o) => o.value), to.value], [["a"], "a"]);
  row().kids[1].on.click();  // 목록을 바꾸면 고르기 끝
  assert.deepEqual([shown(), pick.disabled], [[false, true, false], true], "빈 목록 a: 고를 자세가 없음");
  step("start");
  await reply("/api/synth", START({ lists: [], used: [W] }));
  assert.equal(pick.disabled, true, "옮길 목록이 없음");

  step("pose");
  name.value = "옮긴 자세";
  name.on.input();
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).list, "b", "작업 중인 자세도 옮긴 목록으로");
});

test("자동 저장: 바꾼 뒤 10초마다 · 탭이 숨을 때 작업 하나 = 줄 하나로, 그대로면 보내지 않고, 되돌려 처음과 같아지면 그 줄을 지운다. 실패는 글로 남고 다시 보낸다", async () => {
  await begin("kb");
  await auto();
  assert.equal(saves(), 0);  // 아직 바꾼 것이 없음
  els["synth-posture"].kids[2].on.click();  // 누움
  now = { ...now, posture: "lying_back" };
  await done("a1");
  auto();
  await settle();
  const one = await reply("/api/synth/save", { ok: true });
  assert.ok(/^[0-9a-f]{32}$/.test(one.id) && one.values.posture === "lying_back" && one.values.neck_0 === J.neck_0);
  await settle();
  assert.match(els["synth-saved"].textContent, /^저장 \d\d:\d\d$/);
  await auto();
  assert.equal(saves(), 0);  // 그대로
  els["synth-sub"].kids[1].on.click();  // 엎드림
  now = { ...now, posture: "lying_front" };
  await done("a2");
  document.visibilityState = "hidden";
  docOn.visibilitychange.at(-1)();
  document.visibilityState = "visible";
  await settle();
  const two = await reply("/api/synth/save", { detail: "자세를 저장하지 못했습니다" }, 500);
  assert.deepEqual([two.id, two.values.posture], [one.id, "lying_front"]);
  await settle();
  assert.equal(els["synth-saved"].textContent, "저장 안 됨: 자세를 저장하지 못했습니다");
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).values.posture, "lying_front");  // 다시 보냄
  els["synth-undo"].on.click();
  els["synth-undo"].on.click();
  now = { ...BASE, background: null, ...J };
  pending.splice(pending.findIndex((p) => p.url === "/api/synth/preview"), 1);  // 앞 되돌리기의 답은 버려진다
  await done("a3");
  auto();
  await settle();
  assert.deepEqual(await reply("/api/synth/save", { ok: true }), { id: one.id, values: null, list: null });
  assert.equal(leave("#chat"), false);  // 처음과 같으면 묻지 않는다
});

test("벗어날 때: Yolo Detect 안에서는 묻지 않고, 밖으로 가면 멈추고 묻는다. 취소 = 그대로, 저장 = 남기고 감, 저장 안 함 = 줄을 지우고 처음 자세로", async () => {
  await begin("kc");
  els["synth-posture"].kids[2].on.click();
  now = { ...now, posture: "lying_back" };
  await done("c1");
  for (const h of ["#design/detect/cond", "#design/detect/judge"]) assert.equal(leave(h), false, h);
  for (const h of ["#design/detect", "#chat", "#home"]) {  // 시작 화면으로 가는 것도 벗어남
    assert.equal(leave(h), true, h);
    assert.deepEqual([ask().open, globalThis.location.hash], [true, "#design/detect/pose"], h);
    await answer("");
    assert.deepEqual([globalThis.location.hash, saves()], ["#design/detect/pose", 0], "취소");
  }
  leave("#chat");
  let gone = answer("save");
  await settle();
  const kept = await reply("/api/synth/save", { detail: "자세를 저장하지 못했습니다" }, 500);
  await gone;
  assert.deepEqual([ask().open, els["synth-leave-err"].textContent, globalThis.location.hash],
    [true, "자세를 저장하지 못했습니다", "#design/detect/pose"], "못 남기면 남아서 알린다");
  gone = answer("save");
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).id, kept.id);
  await gone;
  assert.deepEqual([globalThis.location.hash, leave("#chat")], ["#chat", false]);
  step("pose");  // 돌아와 이어서 고치면 같은 줄
  await reply("/api/synth", START());
  els["synth-sub"].kids[1].on.click();
  now = { ...now, posture: "lying_front" };
  await done("c2");
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).id, kept.id);
  leave("#home");
  gone = answer("drop");
  await settle();
  const undone = await reply("/api/synth/save", { ok: true });
  await gone;
  assert.deepEqual([undone.id, undone.values.posture], [kept.id, "lying_back"], "남겨 둔 줄은 저장해 둔 값으로");
  assert.equal(globalThis.location.hash, "#home");
  step("pose");
  await reply("/api/synth", START());
  assert.equal((await done("c3")).values.posture, "lying_back");
});

test("저장 안 함: 남긴 적 없는 새 작업이면 자동 저장 줄을 지운다. 새로 고침 뒤에는 초안과 같은 저장 줄을 이어 쓴다", async () => {
  await begin("kd");
  els["synth-posture"].kids[2].on.click();
  now = { ...now, posture: "lying_back" };
  await done("d1");
  auto();
  await settle();
  const one = await reply("/api/synth/save", { ok: true });
  leave("#chat");
  const gone = answer("drop");
  await settle();
  assert.deepEqual(await reply("/api/synth/save", { ok: true }), { id: one.id, values: null, list: null });
  await gone;
  pending.length = 0;
  await import("data:text/javascript," + encodeURIComponent(`${patched}\n// 새로 고침`));
  step("pose");
  const v = { ...ROW.values, seed: 5 };  // 초안에는 시드가 있고 줄에는 없다
  const { seed, ...bare } = ROW.values;
  await reply("/api/synth", START({ draft: { values: v, prompt: "", previews: [], updated: null }, used: [{ ...ROW, values: bare }] }));
  now = { ...v };
  await done("d2");
  els["synth-posture"].kids[0].on.click();
  now = { ...now, posture: "stand" };
  await done("d3");
  auto();
  await settle();
  assert.equal((await reply("/api/synth/save", { ok: true })).id, ROW.work);
});

test("자세 이름 · 분류(조각 33): 자세 칸의 이름 칸 · 분류 칸, 바꾸면 저장(이름 · 분류만 바꿔도), 고르지 않은 분류는 자세 앞말", async () => {
  await begin("nm");
  const name = els["synth-name"], grp = els["synth-group"];
  assert.deepEqual([grp.kids.map((o) => o.value), grp.value, name.value], [GROUPS, "일어섬", ""], "새 자세: 이름 없음, 분류는 자세(일어섬)");
  name.value = "앞으로 쓰러짐 1";
  name.on.input();
  assert.ok(leave("#chat"), "이름만 바꿔도 벗어날 때 묻는다");
  ask().close();
  auto();
  await settle();
  let body = await reply("/api/synth/save", { ok: true });
  assert.deepEqual([body.name, body.group, body.values.posture], ["앞으로 쓰러짐 1", "", "stand"]);
  els["synth-posture"].kids[2].on.click();  // 누움: 고르지 않은 분류는 따라간다
  assert.equal(grp.value, "누움");
  now = { ...now, posture: "lying_back" };
  await done("nm2");
  grp.value = "쓰러짐";
  grp.on.change();
  els["synth-posture"].kids[1].on.click();  // 앉음: 고른 분류는 그대로
  assert.equal(grp.value, "쓰러짐");
  now = { ...now, posture: "sit_chair" };
  await done("nm3");
  auto();
  await settle();
  body = await reply("/api/synth/save", { ok: true });
  assert.deepEqual([body.name, body.group, body.values.posture], ["앞으로 쓰러짐 1", "쓰러짐", "sit_chair"]);

  const NAMED = { ...ROW, work: undefined, count: 2, id: "d".repeat(40), name: "넘어짐", group: "쓰러짐" };
  step("start");
  await reply("/api/synth", START({ used: [NAMED] }));
  els["synth-used"].kids[0].kids[0].on.click();
  step("pose");
  assert.deepEqual([name.value, grp.value], ["넘어짐", "쓰러짐"], "연 줄의 이름 · 분류");
  auto();
  await settle();
  assert.equal(saves(), 0, "바꾼 것이 없으면 저장도 없다");
  name.value = "넘어짐 2";
  name.on.input();
  auto();
  await settle();
  body = await reply("/api/synth/save", { ok: true });
  assert.deepEqual([body.name, body.group, body.values], ["넘어짐 2", "쓰러짐", NAMED.values], "쓴 줄은 이름만 고친다(서버가 같은 값 줄을 찾음)");
});

test("분류 칩 · 카드 이름 · [최근] 더보기(조각 33): 두 줄(칸 수 x 2 - 1장)씩, 분류를 고르면 그 분류만, 목록은 다 보임", async () => {
  await begin("mo");
  cols = "1fr 1fr 1fr 1fr";  // 4칸: 두 줄 = 7장
  const rows = Array.from({ length: 20 }, (_, i) => ({ ...ROW, id: String(i).padStart(40, "0"), work: String(i).padStart(32, "0"),
    first: `2026-12-18T00:${String(59 - i).padStart(2, "0")}:00+00:00`, values: { ...ROW.values, posture: i % 4 ? "lying_back" : "stand", head: i },
    ...(i < 3 && { group: "쓰러짐" }), ...(i === 0 && { name: "넘어짐" }) }));
  step("start");
  await reply("/api/synth", START({ used: rows, lists: ["k"] }));
  const cards = () => els["synth-used"].kids, shown = () => cards().filter((c) => !c.hidden).length, more = els["synth-more"];
  const chips = () => els["synth-groups"].kids.map((b) => [b.textContent + b.kids.map((k) => k.textContent).join(""), b.ariaPressed]);
  assert.deepEqual([cards().length, shown(), more.hidden], [20, 7, false]);
  assert.deepEqual(chips(), [["전체 20", "true"], ["일어섬 4", "false"], ["쓰러짐 3", "false"], ["누움 13", "false"]], "있는 분류만, 자세 앞말이 기본");
  assert.deepEqual(els["synth-groups"].kids[1].kids.map((k) => [k.className, k.textContent]), [["n", "4"]], "개수는 흐린 글자 칸(조각 51)");
  const pic = cards()[0].kids[0];
  assert.deepEqual([pic.ariaLabel, pic.kids.at(-1).className, pic.kids.at(-1).textContent], ["넘어짐", "cap", "넘어짐"], "이름은 그림 위에");
  assert.equal(cards()[1].kids[0].kids.length, 1, "이름이 없으면 그림만");
  more.on.click();
  assert.deepEqual([shown(), more.hidden], [15, false]);
  more.on.click();
  assert.deepEqual([shown(), more.hidden], [20, true]);
  cols = "1fr 1fr";
  boxes.get(els["synth-used"].parentElement)();  // 폭이 줄면 칸 수대로 다시(지금 여섯 줄)
  assert.equal(shown(), 11);
  els["synth-groups"].kids[2].on.click();
  assert.deepEqual([cards().length, shown(), chips()[2][1]], [3, 3, "true"], "쓰러짐만, 두 줄로");
  els["synth-groups"].kids[0].on.click();
  assert.equal(shown(), 3, "분류를 바꾸면 두 줄로");
  els["synth-lists"].kids[1].on.click();
  assert.deepEqual([cards().length, els["synth-groups"].hidden, more.hidden], [0, true, true], "빈 목록: 분류 칩 · 더보기 없음");
  // 조각 38: 목록에 들어오면 늘 [최근] · 두 줄 · 전체 분류
  const enter = async () => {
    step("run");
    step("start");
    const now = [els["synth-lists"].kids[0].ariaPressed, chips()[0][1], cards().length, shown()];
    await reply("/api/synth", START({ used: rows, lists: ["k"] }));
    return now;
  };
  assert.deepEqual(await enter(), ["true", "true", 20, 3], "고른 목록 -> 들어오자마자 [최근](답을 기다리지 않음)");
  more.on.click();
  els["synth-groups"].kids[2].on.click();
  more.on.click();
  assert.deepEqual(await enter(), ["true", "true", 20, 3], "펼친 줄 · 고른 분류도 처음으로");
  cols = "1fr 1fr 1fr 1fr 1fr 1fr";
});

test("샘플 한 장은 자세 칸에서 맞춘 몸 방향(조각 96): 그 각이 몸 방향에 없으면 더하고 샘플 1번으로, 저절로 더한 각은 기억하지 않는다", async () => {
  pending.length = 0;
  timers.length = 0;
  const card = memory.get("agent_dash.card"), was = now;
  memory.delete("agent_dash.card");
  await import("data:text/javascript," + encodeURIComponent(`${patched}\n// 자세 각 샘플`));
  step("pose");
  await reply("/api/synth", SETUP({ batch: { ...BATCH, cond: COND5, gen: GEN }, draft: { values: { ...DRAFT, head: 47, background: "bg.png" },
    prompt: "a person", previews: [], updated: null } }));
  now = { ...DRAFT, head: 47, background: "bg.png", ...J };
  assert.equal((await done("q1", { bg_size: [1280, 720] })).values.head, 47);
  els["synth-go"].on.click();
  step("cond");
  openGen();
  const s1 = els["synth-s1"], s2 = els["synth-s2"];
  assert.deepEqual([s1.kids.length, s1.value, s2.value], [13, "47", "240"]);  // 기본 12개 + 자세 칸의 47°, 2번은 그 반대쪽에 가장 가까운 각
  assert.equal(memory.has("agent_dash.card"), false);
  s1.value = "0";  // 고른 것은 그대로 둔다(같은 자세 각으로 조건을 다시 열어도)
  s1.on.change();
  openGen();
  assert.deepEqual([s1.kids.length, s1.value], [13, "0"]);
  if (card !== undefined) memory.set("agent_dash.card", card);
  now = was;
});
