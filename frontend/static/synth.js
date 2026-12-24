// 조각 7 화면: 합성 탭(엔진 = 6-2 띄워 둔 Blender). 배경 · 자세 3단계 · 그림 위 끌기 · 보기 · 크기 슬라이더 · 고른 관절 하나의
// 슬라이더 · 손을 떼면 미리보기 · 자연어 수정 · 초안 · 쓴 자세 · 작업 자동 저장(10초) · 벗어날 때 저장 물음
// 오른쪽 칸은 하나(배경 · [사람] [배경] 보기 · 자세 · 관절(사람 보기만)). 배경 보기는 합성 그림(끌기 = 사람 위치), 사람 보기는
// 깊이 그림을 사람 둘레로 크게(관절 점 · 뼈대는 여기서만, 점 끌기 = 관절 · 그 밖 = 몸 방향 · 내려다보는 각). 휠 · 두 손가락 · +/- = 그림 확대
// 조각 8: [만들기] -> 확인 카드(구성 표 · 입력 시트 · 수량 · 시간 · 생성 규칙) -> 진행 막대 -> 확인 시트
// 조각 10: 생성 켜짐(GET /api/synth의 batch.gen)이면 카드에 프롬프트, 시작은 흐름(배경이 없거나 크기가 다르면 [시작]만 꺼짐)
// {run} -> 실행 칸
// 조각 15: 카드 = 몸 방향(각도 칸 · 초기화 아이콘 · 늘 펼친 방향판, 조각 37) · 조건 칩(둘 다 기억) · 구성 줄(장 수 = 경우 수 K), 시작은 [샘플 2장
// 만들기](흐름이 두 장을 보이고 멈춘다. K가 1 · 2면 [K장 만들기]: 멈춤 없이 갤러리까지)
// 조각 16: 자세(캔버스 · 조절 칸) -> [다음: 조건] -> 조건 카드(들어올 때마다 채움) -> 시작하면
// 샘플 · 생성 · 판정 칸(gen.js). 칸은 화면 틀(shell.js)이 #synth의 data-step으로 알린다. 실행 하나 = 자세 하나
// (여러 자세는 자세마다 [만들기]: 앞 실행 뒤에 차례로 돎)
// 조각 18: 시드 칸 · 받기 · 그림 위 값 없음(시작마다 새 시드), 배경 고르기 창(폴더 칩 · 그림 격자 · 파일 · 폴더 올리기), 쓴 자세 창.
// 조건 칸 그림판: 몸 방향을 더하거나 누르면 그 보기의 3D 미리보기(peek), 날씨 · 시간 · 카메라 칩을 켜면 배경에 그 조건을
// 입힌 그림(생성 켜짐)
// main.js와 주고받는 것이 없는 독립 모듈. 서버의 글은 글자로만(textContent), 속성은 등록표의 숫자 범위뿐
// 칸 범위는 서버 등록표(GET /api/synth의 fields)에서만 온다. 그림은 fetch -> createImageBitmap -> 캔버스(요소에 주소를 넣지 않는다)
import { el, icon, option, request, ask } from "/static/jobs.js";
import { groups, jointList, toBar, fromBar, handles, hit, toBg, live as reproject, around, travel, paste, tint, ringAt, ringDeg, snap } from "/static/pose.js";
import { choose as chooseRun, doneRun, sampleAsk, goOn, cardGoes } from "/static/gen.js";

const $ = (id) => document.getElementById(id);
const canvas = $("synth-canvas"), g = canvas.getContext("2d");
const jointSel = $("synth-joint");
const GROUPS = { place: ["size"] };  // 슬라이더 묶음(위치는 [배경], 몸 방향 · 내려다보는 각은 [사람] 보기의 그림 끌기만)
const FRONT = { lying_side_l: 270, lying_side: 90 };  // 자세를 고르면 정면: 0 = 몸 앞이 카메라 쪽, 옆으로 누우면 이 각
const DIST = 4;  // 카메라 거리는 고정: 사람 크기는 size가 정하고, 거리 4와 20의 관절 자리 차이는 키의 3%까지(실측)
const PLACE = ["x", "y", "size"];  // 배경이 있어야 쓰는 칸
const STEP = { x: 0.001, y: 0.001, size: 0.001 };  // 슬라이더 한 칸(나머지는 1, 위치는 끌기가 px 단위로). 범위는 등록표
const RATIO = "size", NOTCH = 90;  // 사람 크기는 비율 눈금(0.05 ~ 10: 같은 간격이면 작은 사람을 못 맞춘다), 눈금 수
const BONES = [[15, 13], [13, 11], [16, 14], [14, 12], [11, 12], [5, 11], [6, 12], [5, 6], [5, 7], [6, 8], [7, 9], [8, 10],
  [1, 2], [0, 1], [0, 2], [1, 3], [2, 4], [3, 5], [4, 6]];  // COCO 17점 뼈대
const GRAB = 22;  // 관절 점을 잡는 반지름(CSS px): 폰 손가락 44px
const DOT = 5;    // 관절 점을 그리는 반지름(CSS px)
const ABC = "abcdefghijklmnopqrstuvwxyz0123456789";
const TAB = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => ABC.charAt(b % 36)).join("");  // 이 화면의 순번 묶음
const sliders = new Map();  // 칸 이름 -> { input, out, row }
const touches = new Map();  // 그림 위에 닿은 포인터 id -> [x, y]
const KEYS = { person: { ArrowLeft: ["head", -2], ArrowRight: ["head", 2], ArrowUp: ["pitch", 1], ArrowDown: ["pitch", -1] },  // 그림에 초점이 있을 때
  bg: { ArrowLeft: ["x", -0.01], ArrowRight: ["x", 0.01], ArrowUp: ["y", -0.01], ArrowDown: ["y", 0.01] } };
const ZOOM_KEYS = { "+": 1.25, "=": 1.25, "-": 0.8, "_": 0.8 };  // 가운데를 두고 그림 확대 · 축소
const ZOOM = 8;      // 그림 확대 상한(배)
const WIDE = 4;      // [사람] 보기 축소 상한(기본 자리의 배, 조각 52)
const LOOKS = ["weather", "time", "camera"];  // 배경에 입혀 보는 조건(서버 cond_look 칸. 옷 · 성별은 생성에서만 보인다)
const IMG = /\.(png|jpe?g|webp)$/i;  // 올리는 그림(서버 IMAGES)
const THUMB = [160, 90], CARD = [240, 180];  // 배경 고르기 칸 · 쓴 자세 카드의 작은 그림(px)

let fields = null;   // 등록표 칸(GET /api/synth)
let values = {};     // 지금 칸 값(슬라이더가 아니라 이 값이 기준: 엔진이 채운 관절 값을 그대로 다시 보낸다)
let joints = [];     // 관절 목록 [{joint, label, keys}]
let pick = null;     // 슬라이더로 맞출 관절
let hand = "";       // 마지막으로 고른 쪽(왼쪽 · 오른쪽). 좌우 없는 관절을 거쳐도 지킨다
let last = null;     // 마지막 미리보기 { id, result, after(그림을 그린 칸 값의 sig) }
let bitmap = null;   // 보이는 그림(합성 · 깊이 · 막 고른 배경 파일)
let live = null;     // 움직이는 동안의 그림: 뼈대 { kp, box } · 흐리게만 { dim: true }(관절 칸: 손을 떼면 갱신) · 사람 모양 { body: true }(크기 · 위치)
let cut = null;      // 크기 · 위치를 움직이는 동안 바로 그릴 재료 { res(그 결과), body(실루엣 캔버스), bg(배경 원본), name(배경 이름) }
const undos = [];    // [되돌리기] · Ctrl+Z 여러 단계: 자세 · 관절 · 카메라 · 위치 · 시드 · 배경 · 자연어 수정 · 쓴 자세 직전 값, 50개까지
let lists = [], cur = "", usedRows = [], naming = null, dragged = false, tapped = ["", 0];  // 자세 목록 이름 · 고른 목록("" = 최근) · 받은 줄 · 이름 칸(null 없음, "" 새 목록, 이름 = 바꾸기) · 방금 끎 · 마지막 누름
let picking = null, pickTo = "";  // 고르는 자세 id(null = 고르기 아님, 조각 59) · 옮길 목록 기본값(마지막에 보던 · 옮긴 목록)
let rowsShown = 2, grp = "", groupNames = [];  // [최근]에 보이는 줄 수([더보기]마다 두 줄 더) · 고른 분류("" = 전체) · 분류 이름들(GET /api/synth, 조각 33)
let work = task();   // 지금 작업: 쓴 자세에 줄 하나로 자동 저장
let go = "";         // 저장을 물은 뒤 갈 주소
let gesture = false; // 끌기 · 휠 · 키 · 슬라이더가 이어지는 동안(미리보기를 보내면 끝): 그 처음 값 하나만 쌓는다
let grab = null;     // 그림 위 끌기: 카메라 { x, y, head, pitch } · 두 손가락 { span, dist } · 관절 { joint, root, base, from, at, x, y }
let moved = false;   // 이번 끌기에서 값이 바뀌었는지(누르기만 하고 떼면 보내지 않는다)
let seq = 0, timer = 0, raf = 0;
let poseN = 0, peekN = 0;  // 그림을 바꿀 마지막 미리보기 · 끌기와 마지막 조건 칸 보기(peek)의 순번(seq 하나를 나눠 쓴다)
let mode = "person"; // 보기(사람 먼저): "bg" 배경 = 합성 그림, "person" 사람 = 깊이 그림
let lens = null;     // 그림 확대 [x, y, s]: 기본 자리 안 왼쪽 위(비율) · 보이는 폭(비율 1/ZOOM ~ 1, [사람] 보기는 WIDE까지), null = 전체
let open = false;    // 마지막으로 보낸 미리보기 · 끌기의 답을 기다리는 중
let pulling = false, again = false;  // 끌기 답을 기다리는 중 · 그동안 미룬 미리보기가 있음
let fixing = false;  // 자연어 수정이 도는 중
let batch = null;    // 묶음 칸의 범위 · 기본값, 조건 목록, 장 수 상한(GET /api/synth의 batch, 엔진이 없으면 null)
let job = null;      // 도는 묶음 { id, events }
let cond = {};       // 생성 조건 { 칸: [고른 값] }(GET /api/synth의 batch.cond 목록, 이 브라우저에 기억). 묶음 목록에 남는다
let heads = [];      // 카드의 몸 방향(글자 "0" ~ "359", 작은 각부터. 기본은 등록표 기본값 12개)
const sampleAt = ["", ""];  // 샘플 두 장의 몸 방향(조각 62, 고른 각. 몸 방향에 없으면 기본)
let posed = "";     // 조건 칸을 마지막으로 열 때 자세 칸의 몸 방향(조각 96: 바뀌면 샘플 1번을 그 각으로)
let facing = 0;      // 왼쪽 그림이 보는 몸 방향(방향판에서 켜진 표 · 가운데 사람)
let turn = null;     // 방향판의 표를 끄는 중 { b(잡은 단추), to, at(잡은 자리의 각), x, y, moved }
const headUndos = [];  // 조건 칸 Ctrl+Z: 몸 방향을 고치기 직전 { heads, facing }, 50개까지
const COND_KEY = "agent_dash.cond", CARD_KEY = "agent_dash.card";  // 조건 칩 · 카드의 몸 방향 기억
const VIEW = ["pitch", "dist", "head"];  // 보기 칸(묶음은 이 셋 대신 방향 목록 heads · 각 하나)
let backgrounds = [];  // 배경 저장소의 그림(GET /api/synth의 backgrounds, 최근 순, 조각 34)
let folder = "";     // 배경 고르기 창에서 보는 폴더("" = 낱장)
let showing = "";    // 받는 중이거나 보이는 그림 주소(같은 그림은 다시 받지 않는다)
let man = null;      // 조건을 입힌 배경 위에 겹칠 사람 { res, body(배경 크기 실루엣, 못 받으면 null) }
let seen = null;     // 조건 칸에서 마지막으로 본 3D 보기 { id, result }(없으면 마지막 미리보기)
let advice = null;   // 수정안 { run, changes: [{ field, value, why, bad, from(그 실행 값), was(적용 전 카드 값), b([적용]) }], text(알림 글), bad(오류) }:
                     // 판정 칸 취소 탭(gen.js)에서 고른 자세의 가장 최근 끝난 실행 하나에만(조각 42)
let advising = false;
let worn = null;     // 마지막으로 본 조건 그림 { path, config }
let looking = false, lookNext = null;  // 조건 보기 작업이 도는 중 · 그동안 마지막으로 누른 조건
let uploading = false;
const thumbs = new Map(), shots = new Map(), thumbQ = [];  // 배경 고르기의 작은 그림 { c, pill } · 쓴 자세 카드 그림 · 받을 차례(받아 그리는 함수)
let thumbBusy = false;

// 카드 계산(조각 15, 노드 시험) ------------------------------------------------------------

export function cardHeads(saved, b) {  // 기억한 몸 방향 -> 등록표(b = GET /api/synth의 batch) 목록 안 것만 작은 각부터, 비면 기본 12개
  const hs = Array.isArray(saved?.heads) ? b.heads.options.filter((o) => saved.heads.includes(o)) : [];
  return hs.length ? hs : [...b.heads.default];
}

// 배경 폴더(조각 18 · 34, 노드 시험): 배경 이름 = 저장소 기준 '파일' · '폴더/파일'(한 단계, 서버 이름 규칙 \w[\w .()-]*)
const part = (s) => s.normalize("NFC").replace(/[^\p{L}\p{N}_ .()-]/gu, "_");
export const folderOf = (name) => (name.includes("/") ? name.slice(0, name.indexOf("/")) : "");
const bgUrl = (name) => "/api/backgrounds/" + name.split("/").map(encodeURIComponent).join("/");
export function folders(list) {  // [[폴더, [이름 …]], …]: 낱장("")이 먼저, 나머지는 올린 차례(서버가 최근 순으로 준다)
  const m = new Map([["", []]]);
  for (const u of list) {
    const f = folderOf(u.name);
    if (!m.has(f)) m.set(f, []);
    m.get(f).push(u.name);
  }
  return Array.from(m).filter((kv) => kv[1].length);
}
export function upName(path, folder = "") {  // 올리는 이름: 폴더 · 하위 폴더를 _로 잇고 / 뒤에 파일
  const bits = path.split("/").map(part), file = bits.pop(), dir = [folder && part(folder), ...bits].filter(Boolean).join("_");
  return dir ? `${dir}/${file}` : file;
}

function stored(key) {  // 이 브라우저의 기억(없음 · 막힘 · 깨짐은 null)
  try {
    return JSON.parse(localStorage.getItem(key) || "null");
  } catch {
    return null;
  }
}
function store(key, v) {
  try {
    localStorage.setItem(key, JSON.stringify(v));
  } catch { /* 이번 화면에서만 */ }
}

function say(text) {
  $("synth-err").textContent = text;
  $("synth-err").hidden = !text;
}
const state = (text) => { $("synth-state").textContent = text; };
const note = (text) => { $("synth-note").textContent = text; };
const clean = (v) => Object.fromEntries(Object.entries(v).filter((kv) => kv[1] != null && kv[1] !== ""));  // 빈 칸은 보내지 않는다
const why = (a) => (typeof a.d.detail === "string" ? a.d.detail : `오류 ${a.status}`);
const blank = () => Object.fromEntries(joints.flatMap((j) => j.keys).map((k) => [k, null]));  // 관절을 비움 = 자세 기본값
const sig = (v) => {  // 칸 값 비교용(빈 칸 빼고, 칸 순서와 상관없이)
  const c = clean(v);
  return JSON.stringify(Object.keys(c).sort().map((k) => [k, c[k]]));
};
const fresh = () => Boolean(last && !open && sig(values) === last.after);  // 보이는 그림 = 지금 칸 값, 기다리는 답 없음

async function call(path, opt, ms) {  // { ok, status, d } 또는 null(연결 실패 · 시간 초과)
  try {
    const r = await request(path, opt, ms);
    return { ok: r.ok, status: r.status, d: await r.json().catch(() => ({})) };
  } catch {
    return null;
  }
}
const post = (path, body, ms, more = {}) => call(path, { method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify(body), ...more }, ms);
const WAIT = 90000;  // 미리보기 · 끌기 · 눌러 보기의 기다림: 엔진 첫 기동까지(서버 START_S 60 + PREVIEW_S 10초, 12-16 실측 20.9초)

// 칸 ---------------------------------------------------------------------------
function scale(key) {  // 막대 눈금: 크기는 비율, 관절은 0도(정자세)가 가운데, 그 밖은 값 그대로. to = 값 -> 막대, from = 막대 -> 값
  const f = fields[key];
  if (key === RATIO) return { min: Math.log(f.min), max: Math.log(f.max), step: Math.log(f.max / f.min) / NOTCH,
    to: Math.log, from: (p) => fit(key, Math.exp(p)), say: true };
  if (f.optional && f.min < 0) return { min: -1, max: 1, step: "any", mark: "mid",
    to: (v) => toBar(v, f.min, f.max), from: (p) => fit(key, fromBar(p, f.min, f.max)), say: true };
  return { min: f.min, max: f.max, step: STEP[key] || 1, mark: f.optional ? "zero" : "", to: (v) => v, from: (p) => p };
}

function slider(key, joint = "") {  // joint: 관절 이름(관절 칸 이름표는 축만, 관절은 고르기 칸이 보임. 12-16 반응형 한 줄 칸)
  const f = fields[key], name = f.label.split("(")[0], out = el("input"), input = el("input");  // 괄호 설명은 자연어 수정용
  const row = el("div", "slide", (joint && name.startsWith(joint) && name.slice(joint.length).trim()) || name);
  input.ariaLabel = name;  // 화면 읽기는 온 이름
  input.type = "range";
  const bar = scale(key);
  input.min = bar.min;
  input.max = bar.max;
  input.step = bar.step;
  if (bar.mark) input.className = bar.mark;  // 정자세(0도) 금: mid 가운데 · zero 왼쪽 끝(팔꿈치 · 무릎은 한쪽으로만 굽는다)
  out.ariaLabel = `${name} 값`;
  out.type = "number";
  out.min = f.min;
  out.max = f.max;
  out.step = "any";
  const put = (v) => {
    once();
    values = { ...values, [key]: v };
    gate();
  };
  input.addEventListener("input", () => {  // 끄는 동안: 값 글자와 뼈대만(서버 일 없음)
    const v = bar.from(Number(input.value));
    put(v);
    out.value = String(v);
    if (bar.say) input.ariaValueText = out.value;
    fill(input);
    drag(key);
  });
  input.addEventListener("change", later);  // 손을 떼면 미리보기
  if (bar.mark === "mid") input.addEventListener("keydown", (e) => {  // 눈금 간격이 고르지 않아 화살표는 1도씩 직접
    const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    if (!d) return;
    e.preventDefault();
    nudge({ [key]: values[key] + d });
    later();
  });
  out.addEventListener("change", () => {  // 값 칸에 바로 적기(12-17): 범위로 자른다, 빈 글은 되돌린다
    const v = out.value === "" ? values[key] : Number(out.value);
    if (!Number.isFinite(v)) return sync();
    put(fit(key, v));
    sync();
    drag(key);
    later();
  });
  row.append(input, out);
  sliders.set(key, { input, out, row, bar });
  return row;
}
const fill = (input) => {  // 채운 길이(main.css가 앞쪽 트랙을 칠한다)
  const v = (Number(input.value) - input.min) / (input.max - input.min) || 0, from = input.className === "mid" ? 0.5 : 0;
  input.style.setProperty("--from", Math.min(v, from));
  input.style.setProperty("--v", Math.max(v, from));
};

function build() {
  for (const [group, keys] of Object.entries(GROUPS)) $("synth-g-" + group).replaceChildren(...keys.map((k) => slider(k)));
  joints = jointList(fields);
  pick = joints.length ? joints[0].joint : null;
  $("synth-g-joint").replaceChildren(...joints.flatMap((j) => j.keys.map((k) => slider(k, j.label))));
  jointSel.replaceChildren(...[...new Set(joints.map((j) => j.part))].map((p) => option(p, p)));
}

function tool(text, i, fn, cls = "sact-btn") {  // 아이콘 + 툴팁만인 단추(카드 · 목록 줄)
  const b = el("button", cls);
  b.type = "button";
  b.title = b.ariaLabel = text;
  b.append(icon(i));
  b.addEventListener("click", fn);
  return b;
}
function chip(text, on, click) {
  const b = el("button", "optc", text);
  b.type = "button";
  b.ariaPressed = String(on);
  b.addEventListener("click", click);
  return b;
}

function posture() {  // 자세 3단계: 앞말(누움 · 앉음 · 일어섬) 줄 + 고른 앞말의 세부 줄
  const gs = groups(fields.posture.options, fields.posture.labels);
  const mine = gs.find((x) => x.items.some((i) => i.value === values.posture)) || gs[0];
  $("synth-posture").replaceChildren(...gs.map((x) => chip(x.name, x === mine, () => {
    if (x !== mine) setPosture(x.items[0].value);
  })));
  const now = mine.items.find((i) => i.value === values.posture) || mine.items[0];
  const subs = mine.items.filter((i, n) => i.sub && mine.items.findIndex((x) => x.sub === i.sub) === n);
  $("synth-sub").replaceChildren(...subs.map((i) => chip(i.sub, i.sub === now.sub, () => {
    if (i.sub !== now.sub) setPosture(i.value);
  })));
  $("synth-sub").hidden = !subs.length;
  const ways = mine.items.filter((i) => i.way && i.sub === now.sub);  // 방향 줄(옆으로만)
  $("synth-way").replaceChildren(...ways.map((i) => chip(i.way, i === now, () => {
    if (i !== now) setPosture(i.value);
  })));
  $("synth-way").hidden = !ways.length;
}

function limb() {  // 관절 고르기: 부위는 고르기 칸, [왼쪽] [오른쪽]은 옆 단추. 늘 보이고 그 부위에 없는 쪽은 꺼짐(조각 79, 목 · 허리는 둘 다)
  const mine = joints.find((j) => j.joint === pick), sides = joints.filter((j) => mine && j.part === mine.part && j.side);
  jointSel.value = mine ? mine.part : "";
  $("synth-side").replaceChildren(...["왼쪽", "오른쪽"].map((s) => {
    const j = sides.find((x) => x.side === s), b = chip(s, Boolean(j) && j === mine, () => j && choose(j.joint));
    b.disabled = !j;
    return b;
  }));
}

function setPosture(v) {  // 자세를 바꾸면 관절을 비워 그 자세의 기본값으로, 몸 방향은 정면
  keep();
  values = { ...values, posture: v, head: FRONT[v] || 0, ...blank() };
  sync();
  preview();
}

function sync() {  // 값 -> 칸. 비운 관절(엔진이 채우기 전) · 배경이 없을 때의 크기는 끈다
  for (const [key, s] of sliders) {
    const v = values[key], off = v == null || (PLACE.includes(key) && !values.background);
    s.input.disabled = off;
    s.row.classList.toggle("off", off);
    if (v != null) s.input.value = s.bar.to(v);
    if (v != null && s.bar.say) s.input.ariaValueText = String(v);
    s.out.value = v == null ? "" : String(v);
    s.out.disabled = off;
    fill(s.input);
  }
  const keys = (joints.find((j) => j.joint === pick) || { keys: [] }).keys;
  for (const j of joints) for (const k of j.keys) sliders.get(k).row.hidden = !keys.includes(k);
  limb();
  posture();
  canvas.ariaLabel = `미리보기 · 몸 방향 ${values.head} · 내려다보는 각 ${values.pitch}`;  // 슬라이더가 없는 두 값은 화면 읽기로
  $("synth-bg-name").textContent = values.background || "없음";
  $("synth-group").value = work.group || postGroup(values.posture);
  $("synth-undo").disabled = !undos.length;
  gate();  // 값이 바뀔 때마다 [다음] · [이대로 시작]도 다시 본다
}

// 작업 = { id, kept(목록에 남기기로 함: 저장했거나 저장된 줄에서 시작), base(처음 바꾸기 직전 값, null = 바꾼 것 없음), saved(서버에 있는 값의
// sig, null = 줄 없음), busy(앞 저장의 답: "" = 됨, 아니면 까닭), list(넣을 자세 목록: 연 줄의 목록, 새 작업은 고른 목록, null = 목록 밖),
// name · group(자세 이름 · 분류, "" = 없음 · 자세 앞말, 조각 33), meta0(연 때의 [이름, 분류]) }
function task(row) {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  const meta0 = [row?.name || "", row?.group || ""];
  return { id: row?.work || id, kept: Boolean(row?.work), base: null, saved: null, busy: Promise.resolve(""), list: (row ? row.list : cur) || null,
    name: meta0[0], group: meta0[1], meta0 };
}
const touched = (w) => w.name !== w.meta0[0] || w.group !== w.meta0[1];  // 이름 · 분류를 바꿈
const dirty = () => Boolean(work.base) && (sig(values) !== sig(work.base) || touched(work));
const postGroup = (p) => {  // 고르지 않은 분류 = 자세 앞말(누움 · 등대고 -> 누움)
  const w = String(fields?.posture.labels[p] ?? p).split(" · ")[0];
  return groupNames.includes(w) ? w : "";
};
const groupOf = (u) => u.group || postGroup(u.values.posture);
function showMeta() {  // 자세 칸의 이름 · 분류(작업을 열 때)
  $("synth-name").value = work.name;
  $("synth-group").value = work.group || postGroup(values.posture);
}
$("synth-name").addEventListener("input", () => {
  work.base ??= { ...values };  // 이름만 바꿔도 저장 · 벗어날 때 묻기
  work.name = $("synth-name").value;
});
$("synth-group").addEventListener("change", () => {
  work.base ??= { ...values };
  work.group = $("synth-group").value;  // 고르면 자세를 바꿔도 그대로
});

function flush(v = values) {  // 작업을 쓴 자세에 저장. 남긴 적 없고 처음 값 그대로면 그 줄을 지운다
  const w = work, meta = touched(w), to = w.kept || meta || sig(v) !== sig(w.base) ? sig(v) + (meta ? JSON.stringify([w.name, w.group]) : "") : null;
  if (to === w.saved) return w.busy;
  const body = { id: w.id, values: to && clean(v), list: w.list, ...(meta && { name: w.name, group: w.group }) };  // 이름 · 분류는 바꿨을 때만(아니면 서버가 그대로)
  w.saved = to;
  w.busy = w.busy.then(async () => {  // 앞 저장이 끝난 뒤에(늦게 온 앞 값이 덮지 않게). keepalive: 탭을 닫아도 보낸다
    const a = await post("/api/synth/save", body, 15000, { keepalive: true }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
    if (bad) w.saved = undefined;  // 다음에 다시 보낸다
    const d = new Date(), t = [d.getHours(), d.getMinutes()].map((n) => String(n).padStart(2, "0")).join(":");
    if (w === work) $("synth-saved").textContent = bad ? `저장 안 됨: ${bad}` : to ? `저장 ${t}` : "";
    return bad;
  });
  return w.busy;
}
function auto() {
  if (work.base) flush();
}
setInterval(auto, 10000);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") auto(); });

// 벗어나기: Yolo Detect 단계 밖으로 가는 주소는 바꾼 것이 있으면 되돌려 놓고 묻는다. 화면
// 틀보다 먼저 보려고 capture
addEventListener("hashchange", (e) => {
  if (location.hash.startsWith("#design/detect/") || !dirty()) return;
  e.stopImmediatePropagation();
  go = location.hash;
  history.replaceState(null, "", new URL(e.oldURL).hash);
  askLeave("");
}, { capture: true });
function askLeave(bad) {
  $("synth-leave-err").textContent = bad;
  $("synth-leave-err").hidden = !bad;
  $("synth-leave").returnValue = "";
  $("synth-leave").showModal();
}
$("synth-leave").addEventListener("close", async () => {
  const how = $("synth-leave").returnValue, base = work.base;
  if (!how || !base) return;  // 취소 · Esc
  if (how !== "save") Object.assign(work, { name: work.meta0[0], group: work.meta0[1] });
  const bad = await flush(how === "save" ? values : base);
  if (bad) return askLeave(bad);
  if (how === "save") work.kept = true;
  else swap(base);
  work.base = null;
  location.hash = go;
});

function swap(v) {  // 자세를 통째로 바꾼다: 되돌리기 · 지난 그림 · 기다리던 답은 버린다
  clearTimeout(timer);
  poseN = peekN = 0;
  open = pulling = again = gesture = false;
  last = live = cut = lens = grab = null;
  undos.length = 0;
  showing = "";
  values = v;
  setBitmap(null);
  say("");
  state("");
  sync();
}

function openPose(v, row) {  // 다른 작업을 연다: 새 자세(v = {}) 또는 쓴 자세 줄. 하던 작업은 목록에 남는다
  auto();
  swap({ ...Object.fromEntries(Object.entries(fields).filter((kv) => kv[0] !== "n").map(([k, f]) => [k, f.default ?? null])), ...v, dist: DIST });
  work = task(row);
  showMeta();
  $("synth-saved").textContent = "";
  setMode("person");
  location.hash = "#design/detect/pose";  // 그리기는 자세 칸이 열릴 때(show)
}

function keep() {  // [되돌리기]에 지금 값을 쌓는다(맨 위와 같으면 두 번 쌓지 않음)
  work.base ??= { ...values };
  const top = undos[undos.length - 1];
  if (top && JSON.stringify(top) === JSON.stringify(values)) return;
  undos.push({ ...values });
  if (undos.length > 50) undos.shift();
}

function once() {  // 이어지는 변경(끌기 · 휠 · 키 · 슬라이더)의 첫 번째에만 쌓는다
  if (!gesture) keep();
  gesture = true;
}

function back() {  // [되돌리기] · Ctrl+Z: 쌓은 값 하나 앞으로
  if (!undos.length) return;
  values = undos.pop();
  sync();
  preview();
}

function choose(joint) {  // 슬라이더로 맞출 관절(목록에 있을 때만)
  const j = joints.find((x) => x.joint === joint);
  if (!j) return;
  pick = joint;
  hand = j.side || hand;
  sync();
  redraw();
}

// 그리기 -------------------------------------------------------------------------
const person = () => mode === "person" && !at("cond");  // 조건 칸 그림판은 늘 배경 보기 · 확대 없음(조각 18)
const pic = () => (person() ? "depth.png" : "preview.png");  // 보기의 그림(고정 두 이름)
function view(W, H) {  // 보이는 자리 [x, y, w, h](그림 px, 캔버스 비율 그대로): 기본 자리(배경 보기 = 그림 전체, 사람 보기 = 렌더
  // px의 사람 둘레) 중 확대한 곳
  const b = person() && last ? around(last.result.box, W, H) : [0, 0, W, H];
  return lens && !at("cond") ? [b[0] + lens[0] * b[2], b[1] + lens[1] * b[3], lens[2] * b[2], lens[2] * b[3]] : b;
}

function ring(p, r, fill, line) {
  g.beginPath();
  g.arc(p[0], p[1], r, 0, 2 * Math.PI);
  g.fillStyle = fill;
  g.fill();
  g.strokeStyle = line;
  g.stroke();
}

function draw() {
  raf = 0;
  const size = last ? last.result.bg_size : bitmap ? [bitmap.width, bitmap.height] : [1280, 720];
  const box = $("synth-box"), pv = Boolean(last) && person();
  // 사람 보기는 그림 자리를 꽉 채운다(12-17): 캔버스 비율 = 자리 비율. 배경 보기는 잘리지 않게 그림 비율 그대로
  const W = size[0], H = pv && box.clientWidth && box.clientHeight ? Math.round(W * box.clientHeight / box.clientWidth) : size[1];
  const v = view(W, H), kx = W / v[2], ky = H / v[3];
  const edge = (b) => {  // 엔진 합성과 같은 사람 상자(배경 1px)
    g.lineWidth = kx;
    g.strokeStyle = "#00ff00";
    g.strokeRect((b[0] + 0.5 - v[0]) * kx, (b[1] + 0.5 - v[1]) * ky, (b[2] - b[0] - 1) * kx, (b[3] - b[1] - 1) * ky);
  };
  if (canvas.width !== W) canvas.width = W;
  if (canvas.height !== H) canvas.height = H;
  canvas.style.setProperty("--ar", W / H);  // 그림 비율: main.css가 그림 자리 안에서 최대로(12-16 반응형)
  g.clearRect(0, 0, W, H);
  if (pv) {  // 깊이 그림(렌더) 밖은 검게: 어두운 화면이면 main.css가 검은 곳에 도트 바탕을 비춘다(lighten)
    g.fillStyle = "#000";
    g.fillRect(0, 0, W, H);
  }
  if (live?.body && cut && !person()) {  // 크기 · 위치: 배경 원본 위에 지난 실루엣을 지금 값의 자리로(엔진 합성과 같은 색 · 1px 상자)
    const p = paste(cut.res, values);
    g.drawImage(cut.bg, (0 - v[0]) * kx, (0 - v[1]) * ky, W * kx, H * ky);
    g.drawImage(cut.body, (p.at[0] - v[0]) * kx, (p.at[1] - v[1]) * ky, p.at[2] * kx, p.at[2] * ky);
    return edge(p.box.map(Math.round));
  }
  g.globalAlpha = live ? 0.4 : 1;  // 움직이는 동안 지난 그림은 흐리게
  if (bitmap) g.drawImage(bitmap, v[0], v[1], v[2], v[3], 0, 0, W, H);
  if (man?.body) g.drawImage(man.body, 0, 0, W, H);  // 조건 칸은 확대가 없어 배경 px 그대로
  g.globalAlpha = 1;
  if (man && !live) edge(man.res.box_bg.map(Math.round));
  const px = W / Math.max(canvas.clientWidth, 1);  // CSS px 하나의 캔버스 px
  g.lineWidth = Math.max(2, 2 * px);
  if (!last || (live && !live.kp)) return;
  const at = (p) => [(p[0] - v[0]) * W / v[2], (p[1] - v[1]) * H / v[3]];
  const bones = (kp) => {
    g.beginPath();
    for (const bone of BONES) {
      const p = at(kp[bone[0]]), q = at(kp[bone[1]]);
      g.moveTo(p[0], p[1]);
      g.lineTo(q[0], q[1]);
    }
    g.stroke();
  };
  if (live) {  // 보기 · 위치: 다시 투영한 뼈대
    g.strokeStyle = "#00e676";
    const a = at(live.box), b = at(live.box.slice(2));
    g.strokeRect(a[0], a[1], b[0] - a[0], b[1] - a[1]);
    if (mode === "bg" && $("synth").dataset.step !== "cond") return;  // [배경]은 상자만
    g.strokeStyle = "#ffd400";
    return bones(live.kp);
  }
  if (!pv) return;  // 배경 보기: 엔진이 그린 그림만(관절은 사람 보기에서)
  const res = last.result;
  g.strokeStyle = "#ffd40099";
  bones(res.kp);
  for (const h of handles(res, res.kp)) ring(at(h.xy), DOT * px, h.point === grab?.joint ? "#ffd400" : "#00000000", "#ffd400");
  const mine = pick && res.joints && res.joints[pick];
  if (mine) ring(at(mine.xy), DOT * 1.6 * px, "#00000000", "#00e676");  // 슬라이더로 맞추는 관절
  if (grab && grab.joint) {  // 관절 끌기: 돌리는 첫 관절(그대로 있는 점)에서 손가락까지
    const a = at(grab.root), b = at(grab.at);
    g.strokeStyle = "#ffd400";
    g.beginPath();
    g.moveTo(a[0], a[1]);
    g.lineTo(b[0], b[1]);
    g.stroke();
    ring(b, DOT * px, "#ffd400", "#0f172a");
  }
}

function redraw() {  // 프레임에 한 번
  if (!raf) raf = requestAnimationFrame(draw);
}

function drag(key) {  // 칸을 움직이는 동안: 크기 · 위치는 사람 모양을 바로(아직 못 받았으면 상자만), 보기는 지난 결과를 다시 투영, 관절은
  // 흐리게만(손을 떼면 엔진 그림).
  // 사람 크기는 사람 보기에서 안 보여 배경 보기로 바꾼다
  if (!last) return;
  const cam = VIEW.includes(key), place = PLACE.includes(key);
  if (place && person()) setMode("bg");
  if (place && cut && cut.name === values.background) live = { body: true };
  else live = cam || place ? reproject(last.result, last.result.values, values, person()) : { dim: true };
  redraw();
}

function setBitmap(bmp, who = null) {
  if (bitmap) bitmap.close();
  bitmap = bmp;
  man = who;
  if (live?.body && fresh()) live = null;  // 지금 값의 엔진 그림이 왔다
  redraw();
}

async function bmpOf(path) {
  const r = await request(path);
  if (!r.ok) throw new Error(String(r.status));
  return createImageBitmap(await r.blob());
}

async function bodyOf(path) {  // 사람 마스크 -> 반투명 실루엣 캔버스(엔진 합성과 같은 색)
  const m = await bmpOf(path), body = el("canvas"), c = body.getContext("2d");
  body.width = m.width;
  body.height = m.height;
  c.drawImage(m, 0, 0);
  const px = c.getImageData(0, 0, m.width, m.height);
  m.close();
  tint(px.data);
  c.putImageData(px, 0, 0);
  return body;
}

const file = (id, name) => `/api/synth/previews/${encodeURIComponent(id)}/${name}`;  // 미리보기 그림 주소

async function picture(path, on = null) {  // 그림을 받아 그림판에(on = 그 위에 겹칠 사람의 3D 보기). 같은 그림은 다시 받지 않고, 받는 사이
  // 다른 그림을 부르면 버린다
  const key = on ? `${path} ${on.id}` : path;
  if (key === showing) return;
  showing = key;
  try {
    const a = await Promise.all([bmpOf(path), on && bodyOf(file(on.id, "mask_bg.png")).catch(() => null)]);
    if (showing !== key) return void a[0].close();
    setBitmap(a[0], on && { res: on.result, body: a[1] });
  } catch {
    if (showing !== key) return;
    showing = "";
    say("그림을 받지 못했습니다(다시 움직이면 새로 받습니다)");
  }
}
// 마지막 미리보기의 그림(배경 보기 합성 preview.png · 사람 보기 깊이 depth.png)
const show = () => picture(file(last.id, pic()));
function scene() {  // 조건 칸: 켜 둔 조건을 입힌 배경 + 보던 사람, 입힌 것이 없으면 엔진 합성 그대로
  const v = seen || last;
  if (worn && LOOKS.every((x) => !cond[x] || cond[x].includes(worn.config[x]))) return picture(worn.path, v);
  return picture(file(v.id, "preview.png"));
}

async function cutout() {  // 마지막 미리보기의 사람 모양 · 배경 원본(같은 배경이면 그대로)을 받아 둔다. 못 받으면 움직이는 동안 상자만
  const { id, result: res } = last, name = res.placed && res.values.background, old = cut;
  if (!name) return void (cut = null);
  try {
    const got = await Promise.all([old?.name === name ? old.bg : bmpOf(bgUrl(name)),
      bodyOf(file(id, "mask.png"))]);
    if (last.id !== id) return;
    cut = { res, body: got[1], bg: got[0], name };
    redraw();
  } catch {
    if (last.id === id) cut = null;
  }
}

// 미리보기 · 끌기 -------------------------------------------------------------------
function later() {  // 손을 뗀 뒤 0.2초 안에 다음 변경이 없으면 보낸다
  clearTimeout(timer);
  timer = setTimeout(preview, 200);
}

async function preview() {
  clearTimeout(timer);
  gesture = false;  // 보내는 값까지가 한 단계
  if (pulling) return void (again = true);  // 끌기 답이 정할 관절을 기다렸다가 한 번에
  const n = ++seq, sent = { ...values };
  poseN = n;
  peekN = 0;  // 기다리던 조건 칸 보기는 버린다(서버도 더 새 순번으로 바꾼다)
  open = true;
  got(n, sent, await post("/api/synth/preview", { seq: { tab: TAB, n }, values: clean(sent), prompt: $("synth-prompt").value }, WAIT));
}

async function pull(point, xy) {  // 관절 끌기 1번: 놓은 자리(그림 px)로 엔진이 사슬 관절 각을 정해 그린다
  keep();
  live = { dim: true };
  redraw();
  const n = ++seq, sent = { ...values };
  poseN = n;
  open = pulling = true;
  got(n, sent, await post("/api/synth/drag", { seq: { tab: TAB, n }, values: clean(sent), prompt: $("synth-prompt").value,
    preview: last.id, point, xy }, WAIT));
}

function got(n, sent, a) {  // 미리보기 · 끌기의 답(마지막으로 보낸 요청의 답만 쓴다). 미룬 미리보기가 있으면 이어서 보낸다
  if (n !== poseN) return;
  const redo = again;
  open = pulling = again = false;
  if (grab && grab.joint) {  // 그림이 바뀐다: 옛 그림에서 잡은 관절 끌기는 그만
    grab = null;
    moved = false;
  }
  answer(sent, a);
  if (redo) preview();
}

function answer(sent, a) {
  const held = live?.body ? live : null;
  live = null;
  redraw();
  if (!a) return say("미리보기의 답을 받지 못했습니다(연결 확인)");
  if (!a.ok) return say(why(a));
  const d = a.d, res = d.result;
  if (d.status === "cancelled") return;  // 서버가 더 새 요청으로 바꿔 띄웠다(다른 탭 포함)
  if (d.status !== "done") return say([d.reason, d.detail].filter(Boolean).join(": ") || "미리보기 실패");
  say("");
  // 그림을 그린 값 = 보낸 값 + 엔진이 실제로 쓴 값(비운 관절 · 끌기가 정한 관절 포함). 보낸 뒤 바꾼 칸만 지금 값을 둔다
  const pic = { ...sent, ...res.values };
  values = Object.fromEntries(Object.keys({ ...values, ...pic }).map((k) => [k, values[k] !== sent[k] ? values[k] : pic[k]]));
  last = { id: d.id, result: res, after: sig(pic) };
  if (held) {  // 새 그림을 받을 때까지 사람이 옛 크기 · 자리로 돌아가지 않게
    live = held;
    redraw();
  }
  seen = worn = null;
  if (!$("synth-card").hidden) {  // 카드가 열린 채 새 그림: 방향판도 새 몸 · 그 방향으로
    facing = res.values.head;
    drawHeads();
  }
  else if (at("cond")) openCard();  // 조건에서 미리보기를 기다렸다(자세를 거치지 않고 조건을 엶 · 처음 열 때)
  sync();
  state(res.moved ? "배경 안으로 밀었음" : "");
  show();
  cutout();
}

// 그림 위 끌기: 사람 보기의 관절 점에서 시작 = 관절(떼면 끌기 1번, 누르기만 = 그 점을 움직이는 관절 고르기), 점 밖 = 몸 방향(가로) ·
// 내려다보는 각(세로). 배경 보기는 어디를 끌어도 사람 위치. 끄는 동안 뼈대만, 떼면 미리보기. 휠 · 두 손가락 = 그림 확대(서버 일
// 없음). 마우스 · 손가락 같은 길
function fit(key, v) {  // 등록표 범위로 자르고 슬라이더 한 칸에 맞춘다. 몸 방향은 한 바퀴 돈다
  const f = fields[key], step = STEP[key] || 1, span = f.max - f.min;
  if (key === "head") v = ((v - f.min) % span + span) % span + f.min;
  return Number(Math.min(Math.max(Math.round(v / step) * step, f.min), f.max).toFixed(3));
}

function nudge(change) {
  once();
  for (const key of Object.keys(change)) values = { ...values, [key]: fit(key, change[key]) };
  moved = true;
  sync();
  drag(Object.keys(change)[0]);
}

function frac(x, y) {  // 화면 점 -> 캔버스 안 비율(0 ~ 1)
  const r = canvas.getBoundingClientRect();
  return [(x - r.left - canvas.clientLeft) / Math.max(canvas.clientWidth, 1),
    (y - r.top - canvas.clientTop) / Math.max(canvas.clientHeight, 1)];
}

function aim(at, f, s) {  // 기본 자리 안의 점 at(비율)이 화면 비율 f에 오게, 보이는 폭 s(1/ZOOM ~ 1, [사람] 보기는 WIDE까지)로 확대 · 축소
  s = Math.min(person() ? WIDE : 1, Math.max(1 / ZOOM, s));
  const put = (a, k) => Math.min(Math.max(a - k * s, Math.min(0, 1 - s)), Math.max(0, 1 - s));  // 확대는 기본 자리 안, 축소는 기본 자리가 다 보이게
  lens = Math.abs(s - 1) < 1e-9 ? null : [put(at[0], f[0]), put(at[1], f[1]), s];
  redraw();
}

function zoomBy(f, k) {  // 화면 비율 f의 점을 그대로 두고 k배(휠 · +/-)
  const r = lens || [0, 0, 1];
  aim([r[0] + f[0] * r[2], r[1] + f[1] * r[2]], f, r[2] / k);
}

function hold() {  // 지금 닿은 손가락으로 끌기 시작점을 다시 잡는다(손가락 수가 바뀔 때마다): 하나 = 사람 보기는 방향 · 각, 배경 보기는 위치(배경이 없으면 null), 둘 = 그림 확대
  const p = Array.from(touches.values());
  if (p.length >= 2) {
    const f = frac((p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2), r = lens || [0, 0, 1];
    return { span: Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]), s: r[2], at: [r[0] + f[0] * r[2], r[1] + f[1] * r[2]] };
  }
  if (!p.length) return null;
  if (mode === "person") return { x: p[0][0], y: p[0][1], head: values.head, pitch: values.pitch };
  return values.background ? { place: true, x: p[0][0], y: p[0][1], px: values.x, py: values.y,
    by: last ? travel(last.result, values.size) : [canvas.width, canvas.height] } : null;
}

function spot(e) {  // 포인터 -> 그림 px(보이는 자리 · 화면 배율을 풀어서)
  const v = view(canvas.width, canvas.height), f = frac(e.clientX, e.clientY);
  return [v[0] + f[0] * v[2], v[1] + f[1] * v[3]];
}

canvas.addEventListener("pointerdown", (e) => {
  if (!fields || at("cond")) return;  // 조건 칸 그림판은 보기만
  canvas.setPointerCapture(e.pointerId);
  touches.set(e.pointerId, [e.clientX, e.clientY]);
  if (touches.size === 1) {
    moved = false;
    if (mode === "person") {  // 관절 점(렌더 px)은 보이는 그림 = 지금 칸 값일 때만
      const res = !live && fresh() ? last.result : null, p = spot(e), list = res ? handles(res, res.kp) : [];
      const point = res && hit(list, p, GRAB * view(canvas.width, canvas.height)[2] / Math.max(canvas.clientWidth, 1));
      if (point) {  // 목표 = 점 자리 + 움직인 만큼(점 옆을 눌러도 튀지 않게)
        const base = list.find((h) => h.point === point).xy;
        grab = { joint: point, root: res.joints[res.drag[point][0]].xy, base, from: p, at: base, x: e.clientX, y: e.clientY };
        return redraw();
      }
    } else if (!values.background) state("위치는 배경을 고른 뒤에 옮깁니다");  // 배경이 없으면 엔진이 위치를 쓰지 않는다
  }
  grab = hold();  // 두 번째 손가락이 닿으면 관절 끌기 · 위치를 그만두고 확대
});
canvas.addEventListener("pointermove", (e) => {
  if (!grab || !touches.has(e.pointerId)) return;
  touches.set(e.pointerId, [e.clientX, e.clientY]);
  const p = Array.from(touches.values()), f = fields;
  if (grab.joint) {
    const q = spot(e);
    grab.at = [grab.base[0] + q[0] - grab.from[0], grab.base[1] + q[1] - grab.from[1]];
    if (Math.hypot(e.clientX - grab.x, e.clientY - grab.y) > 4) moved = true;  // 손 떨림은 누르기로 본다
    return redraw();
  }
  if (grab.place) {  // 손가락이 움직인 그림 px만큼(확대해도 손가락 아래 그대로) -> 위치 칸
    const v = view(canvas.width, canvas.height);
    return nudge({ x: grab.px + (e.clientX - grab.x) * v[2] / Math.max(canvas.clientWidth, 1) / grab.by[0],
      y: grab.py + (e.clientY - grab.y) * v[3] / Math.max(canvas.clientHeight, 1) / grab.by[1] });
  }
  if ("span" in grab) {  // 두 손가락: 처음 가운데 아래 점이 지금 가운데를 따라가며 손가락 사이 비로 확대
    if (p.length >= 2) {
      aim(grab.at, frac((p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2),
        grab.s * grab.span / Math.max(Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]), 1));
    }
  } else {
    nudge({ head: grab.head + (p[0][0] - grab.x) / Math.max(canvas.clientWidth, 1) * (f.head.max - f.head.min),
      pitch: grab.pitch - (p[0][1] - grab.y) / Math.max(canvas.clientHeight, 1) * (f.pitch.max - f.pitch.min) });
  }
});
function lift(e) {
  if (!touches.delete(e.pointerId)) return;
  const was = grab;
  grab = hold();  // 두 손가락 중 하나를 떼면 남은 손가락으로 이어 끈다
  if (was && was.joint) {
    grab = null;
    redraw();
    if (e.type === "pointercancel") return;
    if (moved) return void (fresh() && pull(was.joint, toBg(last.result, was.at)));  // 렌더 px -> 배경 px. 끄는 사이 칸이 바뀌었으면 보내지 않는다
    const chain = last.result.drag[was.joint];
    return choose(chain[chain.length - 1]);
  }
  if (!touches.size && moved) later();
}
canvas.addEventListener("pointerup", lift);
canvas.addEventListener("pointercancel", (e) => lift({ pointerId: e.pointerId, type: "pointercancel" }));
canvas.addEventListener("wheel", (e) => {  // 그림 확대: 카메라는 그대로
  if (!fields || at("cond")) return;
  e.preventDefault();  // 페이지가 굴러가지 않게
  zoomBy(frac(e.clientX, e.clientY), Math.exp(-e.deltaY * (e.deltaMode ? 30 : 1) / 450));  // 휠 한 칸(100px) 약 1.25배, 터치패드는 잘게
}, { passive: false });
canvas.addEventListener("keydown", (e) => {
  const k = KEYS[mode][e.key], z = ZOOM_KEYS[e.key];
  if ((!k && !z) || !fields || at("cond")) return;
  e.preventDefault();
  if (z) return zoomBy([0.5, 0.5], z);
  if (mode === "bg" && !values.background) return state("위치는 배경을 고른 뒤에 옮깁니다");
  nudge({ [k[0]]: values[k[0]] + k[1] });
  later();
});

// 자세 생성 화면의 카드(시간은 없고 아래에
// 기능 단추만): 저장한 작업 · 실제로 쓴 자세(서버가 남김)의 그림 + 사본 · 별표 · 삭제. 그림을 누르면 그 자세를 엶 -----------------------------------
function shot(u) {  // 카드 그림: 그 자세 미리보기의 깊이 그림에서 사람 쪽만(서버가 줄마다 남긴 것, 없으면 빈칸)
  const key = u.shot + u.first;
  let c = shots.get(key);
  if (c) return c;
  c = el("canvas", "thumb");
  c.width = CARD[0];
  c.height = CARD[1];
  shots.set(key, c);
  thumbQ.push(async () => {
    const bmp = await bmpOf(`/api/synth/used/${u.shot}.png`);
    c.getContext("2d").drawImage(bmp, ...(Array.isArray(u.box) ? around(u.box, ...CARD) : [0, 0, bmp.width, bmp.height]), 0, 0, ...CARD);
    bmp.close();
  });
  pump();
  return c;
}

function fillUsed(rows) {  // [최근]은 쓴 줄 · 작업 줄(두 줄씩, clip), 목록은 그 목록의 줄. 즐겨찾기 먼저, 그 안은 만든 차례(새것부터)
  usedRows = rows || [];
  chips();
  const all = usedRows.filter(cur ? (u) => u.list === cur : (u) => u.count || u.work).sort((a, b) => Boolean(b.star) - Boolean(a.star) || (a.first < b.first ? 1 : -1));
  // 분류 칩(조각 33): [전체] + 있는 분류만
  const have = groupNames.filter((x) => all.some((u) => groupOf(u) === x));
  if (!have.includes(grp)) grp = "";
  $("synth-groups").replaceChildren(...[["", "전체", all.length], ...have.map((x) => [x, x, all.filter((u) => groupOf(u) === x).length])].map(([x, text, k]) => {
    const b = chip(`${text} `, x === grp, () => { grp = x; rowsShown = 2; fillUsed(usedRows); });
    b.append(el("span", "n", String(k)));  // 개수는 흐린 글자(조각 51: 분류 줄은 목록 줄 아래 단계)
    return b;
  }));
  $("synth-groups").hidden = !all.length;
  const list = grp ? all.filter((u) => groupOf(u) === grp) : all;
  $("synth-pick").disabled = !all.length || !lists.some((s) => s !== cur);
  if (picking) picking = $("synth-pick").disabled ? null : new Set(all.filter((u) => picking.has(u.id)).map((u) => u.id));  // 지우거나 옮긴 줄은 뺌
  const name = (v) => (fields && fields.posture.labels[v.posture]) || v.posture;
  $("synth-used").replaceChildren(...list.map((u) => {
    const card = el("div", "used"), pic = el("button", "pose"), foot = el("div", "row");
    pic.type = "button";
    pic.ariaLabel = u.name || name(u.values);
    pic.append(u.shot ? shot(u) : el("span", "thumb", name(u.values)));
    if (u.name) pic.append(el("span", "cap", u.name));  // 이름은 그림 왼쪽 위(조각 33)
    const mark = () => {
      card.classList.toggle("sel", picking.has(u.id));
      pic.ariaPressed = String(picking.has(u.id));
    };
    if (picking) mark();
    pic.addEventListener("click", () => {  // 기록에 없는 칸은 기본값(관절은 자세가 정함). 고르는 중이면 고름 · 뺌
      if (!picking) return openPose(u.values, u);
      if (!picking.delete(u.id)) picking.add(u.id);
      mark();
      pickBar();
    });
    // [+] 사본: 그 값으로 새 작업. 원본 줄은 그대로, 바꾸면 새 줄(같은 값의 줄은 하나라 바꾸기 전에는 목록이 그대로)
    const copy = tool("사본", "plus", () => openPose(u.values, { list: u.list }));
    const star = tool("즐겨찾기", "star", () => markPose(u, !u.star)), trash = tool("삭제", "trash", () => markPose(u, null));
    star.ariaPressed = String(Boolean(u.star));
    foot.append(copy, star, trash);
    card.append(pic, foot);
    return card;
  }));
  pickBar();
  clip();
}
// 골라 옮기기(조각 59): [선택] ->
// 카드를 눌러 고르고 옮길 목록(지금 목록 빼고) [옮기기]. 목록을 바꾸거나 [취소]면 끝
function pickBar() {
  const to = $("synth-pick-to"), names = lists.filter((s) => s !== cur);
  $("design-start").classList.toggle("picking", Boolean(picking));
  $("synth-pick").hidden = Boolean(picking);
  $("synth-pickbar").hidden = !picking;
  if (!picking) return;
  $("synth-pick-n").textContent = `${picking.size}개`;
  to.replaceChildren(...names.map((s) => option(s, s)));
  to.value = names.includes(pickTo) ? pickTo : names[0];
  $("synth-pick-go").disabled = !picking.size;
}
$("synth-pick").addEventListener("click", () => {
  picking = new Set();
  fillUsed(usedRows);
});
$("synth-pick-x").addEventListener("click", () => {
  picking = null;
  fillUsed(usedRows);
});
$("synth-pick-to").addEventListener("change", () => { pickTo = $("synth-pick-to").value; });
$("synth-pick-go").addEventListener("click", async () => {
  const ids = [...picking], to = $("synth-pick-to").value;
  const a = await post("/api/synth/used/move", { ids, to }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
  $("synth-used-err").textContent = bad;
  if (bad) return;
  if (usedRows.some((u) => u.work === work.id && ids.includes(u.id))) work.list = to;  // 열어 둔 작업의 줄: 다음 저장도 그 목록에
  picking = null;
  pickTo = to;
  fillUsed(a.d.used);
});
function clip() {  // [최근]은 rowsShown줄만: 그리드 칸 수 x 줄 - [새로 만들기] 한 칸(조각 33 [더보기])
  const cards = [...$("synth-used").children], cols = getComputedStyle($("synth-used").parentElement).gridTemplateColumns.split(" ").length;
  const n = cur ? Infinity : cols * rowsShown - 1;
  cards.forEach((c, i) => { c.hidden = i >= n; });
  $("synth-more").hidden = cards.length <= n;
}
new ResizeObserver(clip).observe($("synth-used").parentElement);  // 폭이 바뀌거나 화면이 보일 때 칸 수대로
$("synth-more").addEventListener("click", () => {
  rowsShown += 2;
  clip();
});
// 자세 목록(조각 31: 내 자세는 [최근]으로 두고
// 고정): 칩 [최근](고정) [목록 장 수](끌기 · Alt+←/→로 순서, 두 번 누름 · F2 = 이름 바꾸기 · 지우기, 조각 32) [+] [톱니](조각 54). 목록을 고른 채
// 만들거나 고치면 그 목록에 저장
function fillLists(names, rows = usedRows) {
  lists = names || [];
  if (!lists.includes(cur)) cur = "";
  if (naming && !lists.includes(naming)) naming = null;
  fillUsed(rows);
}
function chips() {
  const f = document.activeElement?.dataset?.name, n = (name) => usedRows.filter((u) => u.list === name).length;
  const box = naming === null ? [] : nameBox(naming), add = naming === "" ? box : [tool("새 목록", "plus", () => { naming = ""; chips(); })];
  // 톱니(조각 54): 고른 목록 자리에 이름 칸 + [지우기], 다시 누르면 닫힘
  const set = tool("목록 설정", "cog", () => { naming = naming === cur ? null : cur; chips(); }, naming && naming === cur ? "sact-btn on" : "sact-btn");
  set.disabled = !cur;  // [최근]은 고정
  set.addEventListener("pointerdown", (e) => e.preventDefault());  // 눌러도 이름 칸이 초점을 잃어 먼저 닫히지 않게
  const row = $("synth-lists");
  row.replaceChildren(chip("최근", !cur, () => pickList("")), ...lists.flatMap((s) => (s === naming ? box
    : [movable(chip(`${s} ${n(s)}`, s === cur, () => pickList(s)), s)])), ...add, set);
  if (box.length) box[0].focus();
  else if (f) chipOf(f)?.focus();  // 다시 그려도 키보드 초점은 그 목록에
}
const chipOf = (name) => [...$("synth-lists").children].find((b) => b.dataset.name === name);  // 이름 칸 옆 [지우기]가 끼면 자리 번호로는 못 찾음
function dropBtn(name) {  // [지우기]: 물어보고 그 목록의 자세까지(조각 32 · 54 이름 칸 옆)
  return tool(`${name} 지우기`, "trash", async () => {
    if (await ask(`${name} 목록을 지울까요?`, `그 안의 자세 ${usedRows.filter((u) => u.list === name).length}장도 지웁니다`, { ok: "지우기", danger: true })) editList(name, null);
  }, "sact-btn bad");
}
function pickList(name) {
  if (dragged) return;  // 끌어 놓은 뒤 따라오는 누름
  const t = performance.now(), again = name && tapped[0] === name && t - tapped[1] < 400;  // 두 번 누름(다시 그려도 이어지게 직접 잰다)
  tapped = again ? ["", 0] : [name, t];
  if (again) naming = name;
  else {
    if (cur && cur !== name) pickTo = cur;
    picking = null;
    cur = name;
    rowsShown = 2;  // 목록을 바꾸면 두 줄 · 전체 분류로
    grp = "";
  }
  fillUsed(usedRows);
}
function movable(b, name) {  // 목록 칩: 다른 목록 칩 위로 끌어 놓거나(터치는 가로로) Alt+←/→
  let x0 = null;
  b.dataset.name = name;
  b.classList.add("movable");
  b.addEventListener("pointerdown", (e) => { if (e.button === 0) x0 = e.clientX; });
  b.addEventListener("pointermove", (e) => {
    if (x0 === null || (!dragged && Math.abs(e.clientX - x0) < 8)) return;
    if (!dragged) b.setPointerCapture(e.pointerId);
    dragged = true;
    b.classList.toggle("drag", true);
    b.style.setProperty("--dx", `${e.clientX - x0}px`);
  });
  const end = (e) => {
    if (x0 === null) return;
    x0 = null;
    b.classList.toggle("drag", false);
    b.style.setProperty("--dx", "0px");
    if (!dragged) return;
    setTimeout(() => { dragged = false; });  // 바로 뒤 누름만 막는다
    const hit = (o) => { const r = o.getBoundingClientRect(); return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; };
    const onto = [...$("synth-lists").children].find((o) => o !== b && o.dataset.name && hit(o));
    if (onto && e.type === "pointerup") move(name, onto.dataset.name);
  };
  b.addEventListener("pointerup", end);
  b.addEventListener("pointercancel", end);
  b.addEventListener("keydown", (e) => {
    if (e.key === "F2") {  // 이름 바꾸기(두 번 누름과 같음)
      naming = name;
      return chips();
    }
    const i = lists.indexOf(name), to = lists[i + ({ ArrowLeft: -1, ArrowRight: 1 }[e.key] || NaN)];
    if (!e.altKey || !to) return;
    e.preventDefault();
    move(name, to);
    chipOf(name).focus();
  });
  return b;
}
async function move(name, onto) {  // name을 onto 자리로: 바로 다시 그리고 저장이 안 되면 되돌린다
  const old = lists, names = old.filter((s) => s !== name);
  names.splice(old.indexOf(onto), 0, name);
  fillLists(names);
  const a = await post("/api/synth/lists/order", { names }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
  $("synth-used-err").textContent = bad;
  fillLists(bad ? old : a.d.lists);
}
function nameBox(old) {  // 이름 칸: [+](old "") · 이름 바꾸기(그 칩 자리, [지우기]가 붙음). Enter = 저장(안 되면 칸을 남김), Esc · 칸 밖 = 그만
  const box = el("input", "optc"), del = old ? dropBtn(old) : null;
  box.ariaLabel = box.placeholder = old ? `${old} 새 이름` : "새 목록 이름";
  box.value = old;
  box.maxLength = 60;
  const quit = () => {
    if (naming === null) return;
    naming = null;
    chips();
  };
  const out = (e) => { if (!del || (e.relatedTarget !== del && e.relatedTarget !== box)) quit(); };  // [지우기]로 옮겨 가는 동안은 둔다
  box.addEventListener("blur", out);
  box.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") return quit();
    const name = box.value.trim();
    if (e.key !== "Enter" || e.isComposing || !name) return;  // 한글 조합을 끝내는 Enter는 넘긴다
    e.preventDefault();
    if (name === old) return quit();
    if (old) return editList(old, name);
    const a = await post("/api/synth/lists", { name }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
    $("synth-used-err").textContent = bad;
    if (bad) return;
    naming = null;
    cur = name;
    fillLists(a.d.lists);
  });
  if (!del) return [box];
  del.addEventListener("pointerdown", (e) => e.preventDefault());  // 눌러도 이름 칸이 초점을 잃어 닫히지 않게
  del.addEventListener("blur", out);
  del.addEventListener("keydown", (e) => { if (e.key === "Escape") quit(); });
  return [box, del];
}
async function editList(name, to) {  // 이름 바꾸기(to) · 지우기(to = null, 그 목록의 자세까지): 고른 목록 · 작업 중인 자세도 따라간다
  const a = await post("/api/synth/lists/edit", { name, to }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
  $("synth-used-err").textContent = bad;
  if (bad) return;
  naming = null;
  if (cur === name) cur = to || "";
  if (work.list === name) work.list = to;
  fillLists(a.d.lists, a.d.used);
}

async function markPose(u, star) {  // 별표 켬 · 끔, null = 지움
  if (star === null && !await ask("이 자세를 지울까요?", "", { ok: "지우기", danger: true })) return;
  const a = await post("/api/synth/used", { id: u.id, star }), bad = !a ? "연결 확인" : a.ok ? "" : why(a);
  $("synth-used-err").textContent = bad;
  if (bad) return;
  if (star === null && u.work === work.id) work.kept = false;  // 열어 둔 작업의 줄: [저장 안 함]이 다시 만들지 않게
  fillUsed(a.d.used);
}
$("synth-new").addEventListener("click", async () => {  // 설정을 못 받았으면 자세 칸이 까닭을 보인다
  if (fields || await setup()) openPose({});
  else location.hash = "#design/detect/pose";
});

const shownAs = (o) => (o === "무관" ? "지정 안 함" : o);
// 생성 조건 칩: 칸마다 여러 개, 하나는 남긴다 ---------------------------------------------------
function buildCond(saved = stored(COND_KEY) || {}) {  // 무관은 '지정 안 함'으로 보인다(조각 18, [전체] 없음)
  const defs = batch?.cond || {};
  cond = Object.fromEntries(Object.entries(defs).map(([k, f]) => {
    const v = Array.isArray(saved[k]) ? f.options.filter((o) => saved[k].includes(o)) : [];
    return [k, v.length ? v : [...f.default]];
  }));
  $("synth-cond").hidden = !Object.keys(defs).length;
  $("synth-cond").replaceChildren(...Object.entries(defs).map(([k, f]) => {
    const group = el("div", "row");  // Docs 칩 줄처럼 앞에 행 제목
    group.role = "group";
    group.ariaLabel = f.label;
    const set = (v) => {
      cond = { ...cond, [k]: v };
      paint();
      store(COND_KEY, cond);
      gate();
    };
    const bs = f.options.map((o) => chip(shownAs(o), false, () => {
      const on = cond[k].includes(o);
      if (on && cond[k].length === 1) return;
      set(f.options.filter((x) => (x === o ? !on : cond[k].includes(x))));
      if (!LOOKS.includes(k) || !last) return;
      chooseRun(null);  // 샘플을 보던 중이면 미리보기로
      if (on) scene();  // 입혀 보던 조건을 껐으면 벗는다
      else look(k, o);  // 켠 조건을 배경에 입혀 본다
    }));
    const paint = () => bs.forEach((b, i) => { b.ariaPressed = String(cond[k].includes(f.options[i])); });
    paint();
    group.append(el("span", "rt", f.label), ...bs);
    return group;
  }));
}

// 조건(조각 8 · 10 · 15 · 16 · 18): 카드의 몸 · 각 = 지금 미리보기, 카드에서 고르는 것은 몸 방향과 생성 조건뿐. [만들기] 한 번 =
// 실행 하나. 장 수 = 경우 수 K(모든 경우 한 번씩, 서버가 다시 셈) -------
const ready = () => Boolean(batch && last && sig(values) === last.after);  // 미리보기 뒤 칸을 안 바꿈
const at = (step) => !$("scr-design").hidden && $("synth").dataset.step === step;  // 보이는 Yolo Detect 칸(화면 틀이 적음)

const bodyNow = () => Object.fromEntries(Object.entries(clean(values)).filter((kv) => !VIEW.includes(kv[0])));  // 보기 칸은 카드가
const keepCard = () => store(CARD_KEY, { heads });

function plan() {  // 카드 칸 -> { ok, k(경우 수), text(장 수) }. 시간 어림 줄은 없앰
  const gn = batch.gen?.on ? batch.gen : null;
  const k = heads.length * (gn ? Object.values(cond).reduce((n, v) => n * v.length, 1) : 1);  // 3D 묶음만(생성 꺼짐)이면 조건은 곱하지 않음
  return gn && k > gn.count_max ? { ok: false, k, text: `${k}장: 한 번에 ${gn.count_max}장까지라 방향 · 조건을 줄여 주세요` }
    : { ok: true, k, text: `모두 ${k}장` };
}

function genBlocked() {  // [시작]을 막음: 배경 없음 · 1280 × 720이 아님(까닭 글은 없앰). 생성 자리가
  if (!batch.gen?.on) return false;  // 바쁘면 받아 두고 생성 단계가 기다린다(서버)
  const size = last.result.bg_size, bg = batch.gen.bg;
  return !values.background || !size || size[0] !== bg[0] || size[1] !== bg[1];
}

let begun = "", begunRun = null;  // 마지막에 시작하거나 이어 만든 설정 · 실행: 그 실행을 보는 동안은 같은 설정으로 다시 시작하지 않는다(고치거나 [미리보기]로 가면 켜짐)
// 카드 서명: 미리보기는 id 대신 그림을 그린 값(다시 돌아 id가 바뀌어도 값을 되돌리면 같다, 조각 86)
const picks = () => JSON.stringify([last?.after, heads, cond, $("synth-prompt").value, sampleHeads()]);
let looked = { id: null, picks: "" }, going = false;  // 왼쪽에 고른 샘플 확인 실행 · 그때 카드(막 시작한 실행은 시작한 설정) · 시작 단추 = [N장 만들기]
function startAs() {  // 시작 단추의 글 · 켜짐을 정한다 -> 참이면 [N장 만들기](고른 샘플대로 계속), 거짓이면 새 샘플 · 꺼짐
  $("synth-start").disabled = true;  // 카드가 비었거나 미리보기가 없으면 꺼 둔다
  if ($("synth-card").hidden || !batch) return false;
  const s = sampleAsk();
  if (s?.id !== looked.id) looked = { id: s?.id ?? null, picks: s && s.id === begunRun ? begun : picks() };
  if (s && looked.picks === picks()) {  // 샘플 확인을 보며 카드를 그대로 두면 [N장 만들기]: 그 샘플대로 계속(조각 80, 고치면 새 샘플)
    $("synth-start").textContent = `${s.count}장 만들기`;
    $("synth-start").title = "";
    $("synth-start").disabled = !s.ok;
    return true;
  }
  if (!last) return false;  // 새 샘플은 미리보기가 있어야
  const p = plan(), stop = genBlocked();
  $("synth-start").textContent = !batch.gen?.on ? "이대로 시작"
    : p.k <= 2 ? `${p.k}장 만들기` : "샘플 2장 만들기";  // K ≤ 2면 샘플 확인 없이 끝까지
  $("synth-start").title = p.text;  // 장 수 · 넘으면 까닭(조각 80 장 수 줄 뺌)
  $("synth-start").disabled = !(p.ok && ready() && !job && !stop) || ($("synth").dataset.look === "run" && begun === picks());
  return false;
}
function gate() {
  $("synth-fix").disabled = fixing || joints.some((j) => j.keys.some((k) => values[k] == null));  // 자세 기본값은 엔진만 안다
  $("synth-go").disabled = !ready();
  going = startAs();
  cardGoes(going);  // 카드가 닫혔거나 그 샘플과 다르면 판정 칸의 [N장 만들기]가 대신한다(조각 86)
}
document.addEventListener("detectlook", gate);
document.addEventListener("detectrun", gate);  // 고른 실행이 샘플 확인에 닿음

const busy = (text, bad = false) => {  // 시작 · 진행 글. 거절 · 실패는 오류 색
  $("synth-batch-msg").textContent = text;
  $("synth-batch-msg").className = bad ? "error" : "meta";
};

// 몸 방향(방향판): 고리를 누르거나 숫자로 더하고, 표를 끌어
// 고치고, ×로 뺀다(하나는 남김). 더하거나 누른 방향은 왼쪽 그림으로 보인다
function setHeads(next, see) {  // 보던 각이 빠지면 see, 없으면 남은 각 중 가장 가까운 쪽을 본다
  const to = batch.heads.options.filter((h) => next.includes(h)), seen = String(facing), gone = heads.includes(seen) && !to.includes(seen);
  if (String(to) === String(heads)) return;
  headUndos.push({ heads, facing });
  if (headUndos.length > 50) headUndos.shift();
  applyHeads(to);
  const far = (h) => Math.abs((h - facing + 540) % 360 - 180);  // 한 바퀴를 넘어서도
  if (gone) face(see ?? to.reduce((a, h) => (far(h) < far(a) ? h : a)));
}

function backHeads() {  // 더하기 · 고치기 · 빼기 · 초기화 하나 앞으로. 보던 방향이 바뀌었으면 그것도
  const u = headUndos.pop();
  if (!u) return;
  applyHeads(u.heads);
  if (u.facing !== facing) face(u.facing);
}

function applyHeads(next) {
  heads = next;
  keepCard();
  drawHeads();
  gate();
}

function face(h) {  // 그 방향으로 3D 보기
  facing = Number(h);
  drawHeads();
  peek({ head: facing });
}

function addHead(n) {
  if (!Number.isFinite(n)) return;
  const h = String((Math.round(n) % 360 + 360) % 360);
  if (!heads.includes(h)) setHeads([...heads, h]);
  face(h);
}

const extra = () => heads.some((h) => !batch.heads.default.includes(h));  // 더하거나 고친 각이 있음

function drawHeads() {  // 표는 늘 제 각 자리: 몰리면 겹치고, 가리키거나 고른 표가 위로(main.css)
  $("synth-heads-reset").disabled = !extra() && heads.length === batch.heads.default.length;  // 기본 12개면 꺼짐, 더하거나 고치거나 빼면 켜짐(조각 37)
  $("synth-heads").replaceChildren(...heads.map(mark));
  drawRing();
  drawSamples();
}
// 샘플 몸 방향(조각 62): 생성 켜짐만, 고른 방향 가운데서.
// 기본 = 첫 각 · 그 반대쪽에 가장 가까운 각(앞 · 뒤를 먼저 본다)
function sampleHeads() {
  const a = heads.includes(sampleAt[0]) ? sampleAt[0] : heads[0], far = (h) => Math.abs((Number(h) - Number(a) + 360) % 360 - 180);
  return [a, heads.includes(sampleAt[1]) ? sampleAt[1] : [...heads].sort((x, y) => far(x) - far(y))[0]];
}
function drawSamples() {
  $("synth-samples").hidden = !batch.gen?.on;
  sampleHeads().forEach((h, k) => {
    const s = $(`synth-s${k + 1}`);
    s.replaceChildren(...heads.map((x) => option(x, `${x}°`)));
    s.value = h;
  });
}
["synth-s1", "synth-s2"].forEach((id, k) => $(id).addEventListener("change", () => {
  sampleAt.splice(k, 1, $(id).value);
  gate();  // 바꾸면 같은 실행을 다시 시작할 수 있다(picks)
}));

const put = (e, p) => {
  e.style.left = `${p[0] * 100}%`;
  e.style.top = `${p[1] * 100}%`;
};
const onRing = (e) => {  // 포인터 자리 -> 각 · 고리에서 떨어진 정도
  const c = $("synth-ring"), r = c.getBoundingClientRect();
  return ringDeg((e.clientX - r.left) / Math.max(c.clientWidth, 1), (e.clientY - r.top) / Math.max(c.clientHeight, 1));
};

function mark(h) {  // 각도 표 = 각 단추(누르면 보기 · 끌면 고치기) + 오른쪽 위 ×
  const m = el("span", batch.heads.default.includes(h) ? "mk" : "mk mine"), b = el("button", "", `${h}°`), x = el("button", "x");
  x.append(icon("x"));
  b.type = x.type = "button";
  b.ariaCurrent = facing === Number(h) ? "true" : null;
  x.ariaLabel = `${h}도 빼기`;
  x.hidden = heads.length < 2;
  put(m, ringAt(Number(h)));
  m.append(b, x);
  m.addEventListener("pointerenter", () => { if (!turn) drawRing(Number(h)); });
  m.addEventListener("pointerleave", () => { if (!turn) drawRing(); });
  x.addEventListener("click", () => {
    if (heads.length < 2) return;
    const i = heads.indexOf(h);
    setHeads(heads.filter((o) => o !== h));
    $("synth-heads").children[Math.min(i, heads.length - 1)].children[1].focus();  // 다시 그려도 키보드 자리를 잃지 않게
  });
  b.addEventListener("click", () => {  // 끈 뒤에는 표를 다시 그려 이 단추가 없다
    face(h);
    $("synth-heads").children[heads.indexOf(h)].children[0].focus();
  });
  b.addEventListener("pointerdown", (e) => {
    b.setPointerCapture(e.pointerId);
    turn = { b, to: h, at: onRing(e).deg, x: e.clientX, y: e.clientY, moved: false };
  });
  b.addEventListener("pointermove", (e) => {
    if (turn?.b !== b || (!turn.moved && Math.hypot(e.clientX - turn.x, e.clientY - turn.y) < 4)) return;
    turn.moved = true;
    const to = String(snap(Number(h) + onRing(e).deg - turn.at));
    if (to === turn.to || (to !== h && heads.includes(to))) return;  // 이미 있는 각은 건너뜀
    turn.to = to;
    b.textContent = `${to}°`;
    put(m, ringAt(Number(to)));
    drawRing(Number(to));
    if (!last || open) return;
    live = reproject(last.result, last.result.values, { ...values, head: Number(to) }, false);  // 끄는 동안 왼쪽은 뼈대만
    redraw();
  });
  const drop = (keep) => {
    const t = turn;
    turn = null;
    if (t?.b !== b || !t.moved) return;  // 끄는 사이 표를 다시 그렸으면(새 미리보기의 답) 그 끌기는 버린 것
    facing = Number(h);  // 되돌리면 고치기 전 각을 본다
    if (keep && t.to !== h) setHeads(heads.map((o) => (o === h ? t.to : o)), t.to);
    else face(h);
  };
  b.addEventListener("pointerup", () => drop(true));
  b.addEventListener("pointercancel", () => drop(false));
  return m;
}

const LIMBS = [[5, 7, 9], [6, 8, 10], [11, 13, 15], [12, 14, 16]];  // 팔 · 다리(COCO 번호)
function drawRing(way = facing) {  // 고리 + 가운데 사람(지금 자세). way = 사람 · 점선이 향하는 각: 보는 방향, 가리키는 동안은 그 각
  const c = $("synth-ring"), W = c.clientWidth, H = c.clientHeight, px = globalThis.devicePixelRatio || 1;
  if (!W || !last) return;
  c.width = Math.round(W * px);
  c.height = Math.round(H * px);
  const r = c.getContext("2d"), mid = ringAt(0, 0), side = ringAt(90), low = ringAt(0), tip = ringAt(way, 0.82);
  r.scale(px, px);
  r.lineCap = r.lineJoin = "round";
  r.strokeStyle = "#8492a644";  // 밝은 · 어두운 화면 모두에서 보이는 회색
  r.lineWidth = 16;
  r.beginPath();
  r.ellipse(mid[0] * W, mid[1] * H, (side[0] - mid[0]) * W, (low[1] - mid[1]) * H, 0, 0, 7);
  r.stroke();
  r.strokeStyle = "#818cf8";
  r.lineWidth = 2;
  r.setLineDash([3, 5]);
  r.beginPath();
  r.moveTo(mid[0] * W, mid[1] * H);
  r.lineTo(tip[0] * W, tip[1] * H);
  r.stroke();
  r.setLineDash([]);
  // 고리와 같은 높이(20°)에서 본 사람. 크기는 선 사람이 판 높이의 0.36배
  const res = last.result, s = 0.36 * H, k = s / 1.6 * res.camera.dist_m / res.camera.f;
  const kp = reproject(res, res.values, { ...res.values, head: way, pitch: 20 }, true).kp;
  const xs = kp.map((p) => p[0]), ys = kp.map((p) => p[1]), x0 = (Math.min(...xs) + Math.max(...xs)) / 2, y1 = Math.max(...ys);
  const foot = mid[1] * H + Math.min(0.07 * H, (y1 - Math.min(...ys)) * k / 2);
  const at = kp.map((p) => [mid[0] * W + (p[0] - x0) * k, foot + (p[1] - y1) * k, p[2]]);
  const mean = (is) => [0, 1, 2].map((n) => is.reduce((t, i) => t + at[i][n], 0) / is.length);
  const zs = LIMBS.map((is) => mean(is)[2]), near = Math.min(...zs), deep = Math.max(...zs) - near || 1, ear = mean([3, 4]), neck = mean([5, 6]);
  const line = (pts, w) => {
    r.lineWidth = w * s;
    r.beginPath();
    pts.forEach((p, i) => (i ? r.lineTo(p[0], p[1]) : r.moveTo(p[0], p[1])));
    r.stroke();
  };
  const dot = (p, w, h) => {
    r.beginPath();
    r.ellipse(p[0], p[1], w * s, h * s, 0, 0, 7);
    r.fill();
  };
  const parts = LIMBS.map((is, i) => [zs[i], () => line(is.map((j) => at[j]), i < 2 ? 0.058 : 0.082)]);
  parts.push([mean([5, 6, 11, 12])[2], () => {
    line([5, 6, 12, 11, 5].map((j) => at[j]), 0.1);
    r.fill();
    line([neck, ear], 0.06);
    dot(ear, 0.062, 0.076);
  }]);
  for (const [z, draw] of parts.sort((a, b) => b[0] - a[0])) {  // 먼 곳부터, 가까울수록 밝게
    const t = Math.min(Math.max(1 - (z - near) / deep, 0), 1);
    r.strokeStyle = r.fillStyle = `hsl(236 ${34 + 20 * t}% ${40 + 22 * t}%)`;
    draw();
  }
  if (at[0][2] > ear[2] + 0.02) return;
  r.fillStyle = "#e0e7ff";  // 얼굴이 이쪽
  dot(at[0], 0.03, 0.022);
}

$("synth-heads-reset").addEventListener("click", () => {  // 초기화: 더하거나 고친 각이 없으면 바로, 있으면 묻고
  if (!extra()) return setHeads(batch.heads.default);
  $("synth-heads-dlg").returnValue = "";
  $("synth-heads-dlg").showModal();
});
$("synth-heads-dlg").addEventListener("close", () => {
  if ($("synth-heads-dlg").returnValue === "ok") setHeads(batch.heads.default);
});
$("synth-head-new").addEventListener("change", () => {
  const n = parseFloat($("synth-head-new").value);
  $("synth-head-new").value = "";
  addHead(n);
});
const newAt = (e) => {  // 고리를 누르면 고를 각(고리에서 멀면 null)
  const p = onRing(e);
  return p.r > 0.72 && p.r < 1.35 ? snap(p.deg) : null;
};
$("synth-ring").addEventListener("click", (e) => {
  const a = newAt(e);
  if (a !== null) addHead(a);
});
$("synth-ring").addEventListener("pointermove", (e) => {  // 더해질 각을 먼저 보인다(사람도 그쪽으로)
  const a = e.pointerType === "touch" ? null : newAt(e), ok = a !== null && !heads.includes(String(a));
  drawRing(a ?? facing);
  $("synth-ghost").hidden = !ok;
  $("synth-ring").style.cursor = ok ? "copy" : "";
  if (!ok) return;
  $("synth-ghost").textContent = `+${a}°`;
  put($("synth-ghost"), ringAt(a));
});
$("synth-ring").addEventListener("pointerleave", () => {
  $("synth-ghost").hidden = true;
  drawRing();
});
new ResizeObserver(() => { if (batch) drawHeads(); }).observe($("synth-dial"));

// 조건 칸 그림판(조각 18): 몸 방향을 더하거나 누르면 그 보기의
// 3D 미리보기 1장(peek: 초안 · 칸 값은 그대로), 날씨 · 시간 · 카메라 칩을 켜면 배경에 그 조건을 입힌 그림(생성 켜짐, CPU 작업)
async function peek(change) {
  if (!last || !at("cond") || open) return;  // 몸을 바꾼 미리보기를 기다리는 동안은 보지 않는다(같은 순번 묶음)
  const v = { ...values, ...change }, n = ++seq;
  peekN = n;
  live = reproject(last.result, last.result.values, v, false);  // 답을 기다리는 동안 다시 투영한 뼈대
  redraw();
  const a = await post("/api/synth/preview", { seq: { tab: TAB, n }, values: clean(v), prompt: $("synth-prompt").value, peek: true }, WAIT);
  if (n !== peekN) return;  // 더 새 보기 · 미리보기를 보냈거나 자세 칸으로 감
  live = null;
  redraw();
  if (!a) return say("미리보기의 답을 받지 못했습니다(연결 확인)");
  if (!a.ok) return say(why(a));
  const d = a.d;
  if (d.status === "cancelled") return;
  if (d.status !== "done") return say([d.reason, d.detail].filter(Boolean).join(": ") || "미리보기 실패");
  say("");
  seen = { id: d.id, result: d.result };
  scene();
}

function look(k, o) {  // 누른 값 + 다른 줄은 고른 첫 값. 하나씩 돌고, 도는 사이 누른 것은 마지막만 이어서
  if (!batch?.gen?.on || !values.background) return;
  const config = { background: values.background,
    ...Object.fromEntries(LOOKS.filter((x) => cond[x]).map((x) => [x, x === k ? o : cond[x][0]])) };
  if (looking) return void (lookNext = config);
  lookRun(config);
}

async function lookRun(config) {
  looking = true;
  const a = await post("/api/synth/look", { config });
  if (a && a.ok) return lookPoll(a.d.id, config);
  lookEnd(a ? why(a) : "답을 받지 못했습니다(연결 확인)");
}

async function lookPoll(id, config) {  // 0.5초마다. 끝나면 그림(조건 칸에 있을 때만, 사람은 보던 3D 보기의 것), 실패면 까닭
  const a = await call(`/api/jobs/${encodeURIComponent(id)}?after=1000000`, {});
  if (!a || !a.ok) return lookEnd("진행을 받지 못했습니다(연결 확인)");
  const s = a.d.job;
  if (s.status === "running" || s.status === "stopping") return void setTimeout(() => lookPoll(id, config), 500);
  if (s.status === "done" && at("cond")) {
    worn = { path: `/api/jobs/${encodeURIComponent(id)}/image/look.jpg`, config };
    await scene();
  }
  lookEnd(s.status === "done" ? "" : s.reason || s.status);
}

function lookEnd(fail) {  // 하나 끝: 까닭을 보이고 기다리던 조건을 이어서
  say(fail ? `조건 보기: ${fail}` : "");
  looking = false;
  const next = lookNext;
  lookNext = null;
  if (next) lookRun(next);
}

// 수정안(조각 26 · 42): 판정 의견 · 거부 사유 · 자동 탈락 기록으로 Claude가 낸 바꿀 값. 취소 탭의 모음 아래에 두고(그 실행에 쓴 조건이 기준),
// [적용]을 누른 칸만 조건 카드에 들어가고 다시 누르면 앞 값으로
const cardOf = (k) => (k === "heads" ? heads : k === "prompt" ? $("synth-prompt").value : cond[k]);
function setCard(k, v) {
  if (k === "heads") return setHeads(v);
  if (k === "prompt") {
    $("synth-prompt").value = v;
    gate();
    return preview();  // 프롬프트는 미리보기 요청에 실려 초안에 저장된다
  }
  cond = { ...cond, [k]: v };
  store(COND_KEY, cond);
  buildCond(cond);
  gate();
  if (LOOKS.includes(k) && worn && $("synth").dataset.look !== "run") scene();  // 입혀 보던 조건이 빠졌으면 벗는다
}

const adviceKeys = () => ["posture", "heads", ...Object.keys(batch.cond)];  // 서버 advise의 config 칸(자세 + 카드 칸)
const oldRun = (r) => Boolean(batch) && [...adviceKeys(), "prompt"].some((k) => r.input?.[k] == null);  // 조각 15 전 꼴: 몸 방향 · 사람 칸이 없음
const pressAdvice = () => { for (const c of advice?.changes || []) c.b.ariaPressed = String(String(cardOf(c.field)) === String(c.value)); };

function drawAdvice() {  // 수정안의 실행 · 칸이 바뀔 때(gen.js detectrun)와 답을 받을 때. 다른 실행이면 앞 수정안은 버린다
  const r = doneRun(), old = Boolean(r && oldRun(r));
  if (r && advice?.run !== r.id) advice = null;
  const a = r ? advice : null;
  $("gen-advise").hidden = !r || old;
  $("gen-advise-msg").textContent = old ? "조건 기록이 없는 옛 실행이라 수정안을 만들 수 없습니다" : a?.text || "";
  $("gen-advise-msg").className = a?.bad ? "error" : "meta";
  $("gen-to-cond").hidden = !a?.changes.length;
  $("gen-advice").replaceChildren(...(a?.changes || []).map((c) => {
    const name = c.field === "prompt" ? "프롬프트" : c.field === "heads" ? batch.heads.label : batch.cond[c.field].label;
    const diff = (x, y, word) => { const d = x.filter((v) => !y.includes(v)); return d.length ? `${d.map(shownAs).join(" · ")} ${word}` : ""; };
    const what = c.field === "prompt" ? c.value : [diff(c.from, c.value, "빼기"), diff(c.value, c.from, "추가")].filter(Boolean).join(", ");
    const out = c.bad?.[0], rest = c.bad?.[1], rate = out?.[1] ? `탈락 · 거부 ${out.join("/")}${rest[1] ? `(남는 값 ${rest.join("/")})` : ""}` : "";
    const line = el("div", "row"), box = el("div", "advice");
    c.b = chip("적용", false, () => {
      if (c.b.ariaPressed === "true") setCard(c.field, c.was);
      else {
        c.was = cardOf(c.field);
        setCard(c.field, c.value);
      }
      pressAdvice();
    });
    line.append(el("span", "rt", name), el("span", "what", what), c.b);
    box.append(line, el("p", "meta", [c.why, rate].filter(Boolean).join(" · ")));
    return box;
  }));
  pressAdvice();
}
document.addEventListener("detectrun", drawAdvice);

$("gen-advise").addEventListener("click", async () => {  // 그 실행에 쓴 조건 · 프롬프트와 판정 기록으로 Claude 1번(누를 때만)
  const r = doneRun();
  if (advising || !r) return;
  const stop = (text) => {
    advising = $("gen-advise").disabled = false;
    if (text) advice = { run: r.id, changes: [], text, bad: true };
    drawAdvice();
  };
  advising = $("gen-advise").disabled = true;
  if (!fields && !(await setup())) return stop("합성 설정을 받지 못했습니다(연결 확인)");  // 판정부터 연 화면: 카드 설정만
  if (!heads.length) heads = cardHeads(stored(CARD_KEY), batch);  // 조건 칸을 아직 안 열었으면 기억한 몸 방향
  if (oldRun(r)) return stop("");
  const config = Object.fromEntries(adviceKeys().map((k) => [k, r.input[k]])), from = { ...config, prompt: r.input.prompt };
  const keep = advice?.run === r.id ? advice.changes : [];
  advice = { run: r.id, changes: keep, text: "Claude가 기록을 보는 중(최대 90초)" };
  drawAdvice();
  const a = await post("/api/synth/advise", { config, prompt: from.prompt }, 100000);
  advising = $("gen-advise").disabled = false;
  if (doneRun()?.id !== r.id) return;  // 기다리는 사이 다른 실행을 봄
  advice = !a || !a.ok ? { run: r.id, changes: keep, text: a ? why(a) : "답을 받지 못했습니다(연결 확인)", bad: true }
    : { run: r.id, changes: a.d.changes.map((c) => ({ ...c, from: from[c.field], was: from[c.field] })),
      text: a.d.note || (a.d.changes.length ? "" : "바꿀 것 없음") };
  drawAdvice();
});

function openCard() {  // 조건 칸에 들어올 때마다 카드를 새로 채운다. 미리보기가 아직이면 카드 대신 자세로 줄(main.css .cond-none)
  $("synth-card").hidden = !ready();
  if (!ready()) return;
  heads = cardHeads(stored(CARD_KEY), batch);
  seen = worn = null;
  facing = last.result.values.head;
  // 자세 칸에서 맞춘 몸 방향(조각 96): 목록에 없으면 더하고
  // (기억에는 남기지 않음) 샘플 1번으로. 같은 자세 각으로 다시 열면 고른 샘플 방향 그대로
  const own = String((Math.round(facing) % 360 + 360) % 360);
  if (!heads.includes(own)) heads = batch.heads.options.filter((h) => h === own || heads.includes(h));
  if (own !== posed) sampleAt.splice(0, 2, posed = own, "");
  drawHeads();
  $("synth-bar").hidden = true;
  $("synth-sheet").hidden = true;
  job = null;
  busy("");
  gate();
}
$("synth-go").addEventListener("click", () => {  // [다음: 조건]: 주소만, 카드는 화면 틀이 조건 칸을 열 때(show)
  if (ready()) location.hash = "#design/detect/cond";
});
$("synth-start").addEventListener("click", async () => {
  const was = going;
  gate();  // 꺼짐만 믿지 않고 지금 칸으로 다시 본다(그림 = 몸 · 범위)
  if ($("synth-start").disabled || was !== going) return;  // 누르는 순간 뜻이 바뀌었으면(이어 만들기 <-> 새 샘플) 글만 바꾸고 멈춘다(조각 86)
  if (going) {
    begun = picks();  // 이어 만든 실행을 보는 동안 같은 카드로 새 샘플을 시작하지 않는다(두 번 누름)
    begunRun = looked.id;
    return void goOn();
  }
  const mine = { id: null, events: [] };
  job = mine;
  gate();
  busy("시작하는 중");
  // 몸 칸은 그 미리보기 결과 값 그대로(엔진이 채운 관절 포함: 서버가 그 결과와 견준다), 보기 칸 3개 대신 방향 목록 · 자세 칸의 각 하나
  const seed = fields.seed.min + crypto.getRandomValues(new Uint32Array(1))[0] % (fields.seed.max - fields.seed.min + 1);  // 시작마다 새 시드
  const a = await post("/api/synth/batch", { config: { ...bodyNow(), heads, pitch_from: values.pitch, pitch_step: batch.fields.pitch_step.default,
    pitch_n: 1, dist_from: DIST, dist_step: 1, dist_n: 1, ...cond, scale: batch.scale.default, seed }, preview: last.id, prompt: $("synth-prompt").value,
    ...(batch.gen?.on && { samples: [...new Set(sampleHeads())] }) });
  const ok = Boolean(a && a.ok), here = job === mine;  // here 아님 = 기다리는 사이 조건 칸을 다시 엶(카드를 새로 채움): 옮기지 않고 알리기만
  if (!ok || !here) {
    if (here) job = null;
    gate();
    return busy(ok ? "앞에 누른 것은 시작함" : a ? why(a) : "시작의 답을 받지 못했습니다(연결 확인)", !ok);
  }
  if (work.base) flush();  // 시작한 자세는 쓴 줄로 남는다: 자동 저장 줄은 서버가 지운다
  work = task({ list: work.list });  // 이어서 고치는 자세도 같은 목록에
  $("synth-saved").textContent = "";
  call("/api/synth", {}).then((r) => r && r.ok && fillUsed(r.d.used));  // 방금 남은 '양산' 기록
  if (a.d.run) {  // 생성 켜짐: 흐름(묶음 -> 샘플 -> 생성 -> 갤러리)의 샘플을 왼쪽 그림 자리에서 본다
    job = null;
    busy("");
    begun = picks();
    begunRun = a.d.run;
    chooseRun(a.d.run);
    gate();
    return;
  }
  mine.id = a.d.id;  // 생성 꺼짐: 묶음의 진행 · 시트(조건 칸에서)
  $("synth-bar").value = 0;
  $("synth-bar").hidden = false;
  watch();
});

async function watch() {  // 진행(1초마다, 조건 카드가 보이는 동안만)
  const mine = job;
  if (!mine || !at("cond") || $("synth-card").hidden) return;
  const a = await call(`/api/jobs/${encodeURIComponent(mine.id)}?after=${mine.events.length}`, {});
  if (mine !== job) return;
  if (!a || !a.ok) {
    busy("진행을 받지 못했습니다(1초 뒤 다시)");
    return void setTimeout(watch, 1000);
  }
  mine.events.push(...a.d.events);
  const s = a.d.job;
  $("synth-bar").value = s.progress || 0;
  if (s.status === "running" || s.status === "stopping" || a.d.more) {
    busy(s.msg || "실행중");
    return void setTimeout(watch, 1000);
  }
  job = null;
  gate();
  if (s.status !== "done") {  // 실패 · 취소 · 중단: 조각 5 기록의 끝 줄
    const said = mine.events.filter((e) => e.kind === "stderr" || e.kind === "error").pop();
    return busy([s.reason || s.status, said ? String(said.data.text).trim().split("\n").pop() : ""].filter(Boolean).join(": "), true);
  }
  const ev = mine.events.filter((e) => e.kind === "result").pop(), res = ev && ev.data.result;
  busy(res ? `${res.count}장 끝 · 깊이 ${res.files.depth} · 상자 ${res.files.box} · 파일은 작업 칸에서 받기` : "끝 · 파일은 작업 칸에서 받기");
  try {
    const r = await request(`/api/jobs/${encodeURIComponent(mine.id)}/image/sheet.png`);
    if (!r.ok) throw new Error(String(r.status));
    const bmp = await createImageBitmap(await r.blob()), sheet = $("synth-sheet");
    sheet.width = bmp.width;
    sheet.height = bmp.height;
    sheet.getContext("2d").drawImage(bmp, 0, 0);
    bmp.close();
    sheet.hidden = false;
  } catch {
    busy("시트 그림을 받지 못했습니다(작업 칸에서 sheet.png 받기)");
  }
}
$("synth-sheet").addEventListener("click", () => $("synth-sheet").classList.toggle("big"));  // 375px에서 2배

// 누르기 -------------------------------------------------------------------------
jointSel.addEventListener("change", () => {
  const same = joints.filter((j) => j.part === jointSel.value);
  choose((same.find((j) => j.side === hand) || same[0] || {}).joint);
});
$("synth-reset").addEventListener("click", () => {  // 관절 초기화: 모두 비워 자세 기본값
  keep();
  values = { ...values, ...blank() };
  sync();
  preview();
});
$("synth-prompt").addEventListener("change", preview);  // 프롬프트는 미리보기 요청에 실려 초안에 저장된다
$("synth-prompt").addEventListener("input", gate);  // 적는 즉시 시작 단추의 뜻([N장 만들기] <-> 새 샘플)을 다시 본다(조각 86)

// 배경 고르기 창(조각 18): 폴더 칩 · 그림 격자 · 올리기 -------
function fillBgs() {  // 폴더 칩 + 그 폴더의 그림 격자('없음' 칸 먼저, 지금 배경은 aria-current)
  const fs = folders(backgrounds);
  if (!fs.some((kv) => kv[0] === folder)) folder = fs.length ? fs[0][0] : "";
  $("synth-folders").replaceChildren(...fs.map(([f]) => chip(f || "낱장", f === folder, () => {
    folder = f;
    fillBgs();
  })));
  const tile = (name, kids) => {
    const b = el("button", "bgt");
    b.type = "button";
    b.ariaCurrent = String(name === (values.background || null));
    b.append(...kids);
    b.addEventListener("click", () => setBg(name));
    return b;
  };
  const names = fs.find((kv) => kv[0] === folder)?.[1] || [];
  $("synth-bgs").replaceChildren(tile(null, [el("span", "", "없음")]), ...names.map((name) => {
    const t = thumb(name);
    return tile(name, [t.c, el("span", "", folder ? name.slice(folder.length + 1) : name), t.pill]);
  }));
}

function setBg(name) {  // 고르면 닫고 그 배경으로 미리보기(같은 것이어도 다시)
  $("synth-bg-dlg").close();
  if (name) setMode("bg");  // 고른 배경이 보이게
  keep();
  values = { ...values, background: name };
  sync();
  preview();
}

function thumb(name) {  // 작은 그림 캔버스 · '크기 다름'(생성 켜짐이고 생성 배경 크기와 다를 때). 처음 볼 때 받을 차례에 넣는다
  let t = thumbs.get(name);
  if (t) return t;
  t = { c: el("canvas", "thumb"), pill: el("span", "pill warn", "크기 다름") };
  t.c.width = THUMB[0];
  t.c.height = THUMB[1];
  t.pill.hidden = true;
  thumbs.set(name, t);
  thumbQ.push(async () => {
    const bmp = await bmpOf(bgUrl(name)), k = Math.min(THUMB[0] / bmp.width, THUMB[1] / bmp.height);
    t.c.getContext("2d").drawImage(bmp, (THUMB[0] - bmp.width * k) / 2, (THUMB[1] - bmp.height * k) / 2, bmp.width * k, bmp.height * k);
    const bg = batch?.gen?.on ? batch.gen.bg : null;
    t.pill.hidden = !(bg && (bmp.width !== bg[0] || bmp.height !== bg[1]));
    bmp.close();
  });
  pump();
  return t;
}

async function pump() {  // 작은 그림을 하나씩 받는다(올린 그림이 많아도 요청이 몰리지 않게)
  if (thumbBusy) return;
  thumbBusy = true;
  while (thumbQ.length) {
    try {
      await thumbQ.shift()();
    } catch { /* 작은 그림 없이 이름만 */ }
  }
  thumbBusy = false;
}

async function upload(list) {  // 하나씩 올린다(같은 이름은 건너뜀). 하나라도 올렸으면 목록을 다시 받아 첫 파일의 폴더로
  if (uploading || !list.length) return;
  const have = new Set(backgrounds.map((u) => u.name)), todo = list.filter((x) => !have.has(x.name));
  const msg = (text) => { $("synth-up-msg").textContent = text; };
  let ok = 0, bad = 0, why1 = "", first = "";
  uploading = true;
  for (const [i, x] of todo.entries()) {
    msg(`올리는 중 ${i + 1}/${todo.length}`);
    const a = await call("/api/backgrounds?name=" + encodeURIComponent(x.name), { method: "POST",
      headers: { "content-type": "application/octet-stream" }, body: x.file }, 600000);
    if (a && a.ok) {
      ok += 1;
      first ||= a.d.name;
    } else {
      bad += 1;
      why1 ||= a ? why(a) : "연결 확인";
    }
  }
  uploading = false;
  const skip = list.length - todo.length;
  msg([ok ? `올림 ${ok}` : "", skip ? `건너뜀 ${skip}` : "", bad ? `실패 ${bad}(${why1})` : ""].filter(Boolean).join(" · "));
  if (!ok) return;
  const a = await call("/api/synth", {});
  if (a && a.ok) backgrounds = a.d.backgrounds;
  folder = folderOf(first);
  fillBgs();
}

const pickFiles = (input, name) => {  // 고른 파일 중 그림만 [{ name: 올리는 이름, file }]
  const list = Array.from(input.files || []).filter((f) => IMG.test(f.name)).map((f) => ({ name: name(f), file: f }));
  input.value = "";
  return list;
};
$("synth-bg-open").addEventListener("click", () => {
  folder = folderOf(values.background || "");
  fillBgs();
  $("synth-bg-dlg").showModal();
});
$("synth-up").addEventListener("change", () => upload(pickFiles($("synth-up"), (f) => upName(f.name, folder))));  // 지금 폴더에
$("synth-updir").addEventListener("change", () => upload(pickFiles($("synth-updir"), (f) => upName(f.webkitRelativePath || f.name))));

$("synth-edit").addEventListener("submit", async (e) => {  // 자연어 수정: Claude 1회
  e.preventDefault();
  const text = $("synth-text").value.trim(), btn = $("synth-fix");
  if (!text || btn.disabled || !fields) return;
  fixing = true;
  gate();
  say("");
  note("Claude가 값을 고치는 중(최대 90초)");
  const a = await post("/api/synth/edit", { text, values: clean(values) }, 100000);
  fixing = false;
  gate();
  note("");
  if (!a) return say("자연어 수정의 답을 받지 못했습니다(연결 확인)");
  if (!a.ok) return say(why(a));
  keep();
  values = { ...values, ...a.d.values, dist: DIST };
  note(a.d.note);
  $("synth-text").value = "";
  sync();
  preview();
});

new ResizeObserver(redraw).observe($("synth-box"));  // 창 크기가 바뀌면 사람 보기의 비율도
$("synth-undo").addEventListener("click", back);
document.addEventListener("keydown", (e) => {  // Ctrl+Z = [되돌리기](조건 칸은 몸 방향): 글 칸 밖(글 칸은 브라우저의 글 되돌리기, 빈 각도 칸은 예외)
  if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.code !== "KeyZ" || !(at("pose") || at("cond"))) return;
  const t = e.target, cond = at("cond");
  if (cond && ($("synth-card").hidden || $("synth-heads-dlg").open)) return;
  if (t && !(t === $("synth-head-new") && !t.value) && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && t.type !== "range") || t.isContentEditable)) return;
  e.preventDefault();
  if (cond) backHeads();
  else back();
});
function paintMode() {  // 보기 단추 · 관절 칸
  $("synth").classList.toggle("vperson", mode === "person");
  $("synth-limb").hidden = mode === "bg";  // 관절 칸은 [사람]에서만
  $("synth-v-bg").ariaPressed = String(mode === "bg");
  $("synth-v-person").ariaPressed = String(mode === "person");
}
function setMode(m) {  // 보기 바꾸기: 확대는 처음으로, 그림은 그 보기의 것을 새로 받는다(받는 동안 비움)
  if (m === mode) return;
  mode = m;
  if (live?.body) live = null;
  lens = null;
  paintMode();
  if (!last) return redraw();
  setBitmap(null);
  show();
}
$("synth-v-bg").addEventListener("click", () => setMode("bg"));
$("synth-v-person").addEventListener("click", () => setMode("person"));
paintMode();

let loading = null;
const setup = () => (loading ||= load().then(() => Boolean(fields)).finally(() => { loading = null; }));  // 설정을 받았는지
async function load() {
  const a = await call("/api/synth", {});
  if (!a || !a.ok) return say("합성 설정을 받지 못했습니다(연결 확인)");
  const d = a.d;
  $("synth-off").hidden = d.engine;
  $("synth-body").hidden = !d.engine;
  if (!d.engine) return;
  fields = d.fields;
  batch = d.batch;
  backgrounds = d.backgrounds;
  groupNames = d.groups || [];
  $("synth-group").replaceChildren(...groupNames.map((x) => option(x, x)));
  $("synth-bg-size").textContent = batch?.gen?.on ? batch.gen.bg.join(" × ") : "";  // 생성 켜짐만: 배경이 이 크기여야 함
  buildCond();
  values = { ...d.draft.values, dist: DIST };
  $("synth-prompt").value = d.draft.prompt;
  build();
  fillLists(d.lists, d.used);
  work = task(d.used.find((u) => u.work && sig({ ...u.values, dist: DIST, seed: values.seed }) === sig(values)));  // 새로 고침: 저장해 둔 작업을 이어서
  sync();
  showMeta();
  note(d.draft_broken ? "초안을 읽지 못해 처음 값으로 시작했습니다(이번 미리보기부터 새로 저장)" : "");
  if (!at("start") && !at("judge")) preview();  // 판정 칸(수정안이 설정만 받음)에서는 미리보기를 돌리지 않는다
}

$("synth").addEventListener("show", () => {  // 화면 틀(shell.js)이 자세 · 조건 칸을 열 때마다
  if (!fields) return void setup();  // 처음: 설정 -> 첫 미리보기(조건 칸이면 끝날 때 카드). 시작 화면은 설정만
  if (at("cond")) openCard();
  else {  // 시작 · 자세: 조건 칸의 보기는 버리고, 다른 칸에서 쓴 자세 · 올린 배경도 보이게
    peekN = 0;
    live = null;
    if (at("start")) {  // 목록에 들어오면 늘 [최근] · 두 줄 · 전체 분류(조각 38)
      cur = grp = "";
      rowsShown = 2;
      fillUsed(usedRows);
    }
    call("/api/synth", {}).then((a) => {
      if (!a || !a.ok) return;
      backgrounds = a.d.backgrounds;
      fillLists(a.d.lists, a.d.used);
    });
  }
  if (at("start")) return;
  if (last) show();  // 칸마다 그림이 다르다(조건 칸 = 배경 보기)
  else if (!open) preview();  // 새로 연 자세
  redraw();  // 확대는 자세 칸만
});
