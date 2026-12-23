// Design > Yolo Detect의 판정 칸(#design/detect/judge: 생성부터) · 조건 칸의 샘플(#design/detect/cond) · 실행 칸(#design/detect/run: 실행 전체).
// 판정 칸은 탭 셋(조각 42 · 76): 판정 대기 = 큰 그림(왼쪽 위 장 글) · [번호]/전체 | 판정 칸(사유 단추 = 그 사유로 거부 · 기타 사유 한 줄 · 승인)
// -> 실행 목록(키 [ · ]), 완료 = 오른쪽 목록(승인 장만 보임), 취소 = 안 쓴 장 모음(이유 순위 · 몰린 조건 · 근거 장 · 수정안).
// 조건 칸에서는 왼쪽 그림 자리에 [미리보기] | 샘플 실행 줄을 두고, 샘플을 고르면 실행 보기(#gen-view)를 그 자리로 옮겨 보인다.
// 샘플을 승인해 생성으로 넘어가면 판정 칸으로 따라간다. 조건 카드(synth.js)는 시작 뒤 choose로 새 실행을 고른다
// 키: ←/→ · ↑/↓ 장, A 승인 · 1 ~ 9 그 사유로 거부(판정하면 다음 장), [ · ] 실행, Z 확대. 그림을 누른 뒤 휠 확대 · 끌기 옮기기 · 두 번 누르기 처음대로
// 서버의 글은 글자로만(textContent), 그림은 fetch -> createImageBitmap -> 캔버스(요소에 주소를 넣지 않는다).
// 불러올 때는 DOM을 잡지 않고, 화면 틀(shell.js)이 칸을 열 때 showGen이 칸을 잇는다. 단계 줄은 화면 틀이 그린다(runStep)
import { el, option, request, pickList, markPick, patchRun, withChosen, nextPick, ask, icon } from "/static/jobs.js";

const FLOW = "yolo_synth";
const STATE = { running: "실행중", stopping: "취소 중", waiting: "판정 대기", done: "완료", failed: "실패", cancelled: "취소됨",
  interrupted: "중단됨" };
const ACTIVE = new Set(["running", "stopping"]);
const PAGE_S = 10000;
const KEYS = ["head", "pitch", "dist", "weather", "time", "camera", "clothes", "gender"];  // 장 글에 쓰는 칸(차례)
const SHORT = { head: ["몸 방향", "°"], pitch: ["내려다보는 각", "°"], dist: ["카메라 거리", ""] };  // 장 글의 보기 칸: 조건 칸 이름 · 단위(조각 78)
const VERDICT = { approve: "승인", reject: "거부" };
const REASONS = ["자세 어색", "몸 깨짐", "크기 · 위치", "빛 · 색", "합성 티", "그림자"];  // 기본 거부 사유(조각 42, 서버 synth.REASONS와 같음). 서버 목록을 받기 전에만
const KEY_N = 9;  // 번호 키가 붙는 사유 단추 수
const TABS = [["gen-wait", "wait", "판정 대기"], ["gen-end", "end", "완료"], ["gen-quit", "stop", "취소"]];  // 판정 칸 탭(tabOf)
const FULL = { x: 0, y: 0, s: 1 };  // 확대 칸: 보이는 왼쪽 위(그림 비율) · 보이는 폭(1 = 전부)
const NAME = /^[0-9A-Za-z가-힣_][0-9A-Za-z가-힣_.-]{0,59}$/;  // 승인 장 폴더 이름(서버 synth.LIST와 같음)

// 계산(노드 시험) ----------------------------------------------------------------------
export function complete(decisions, candidates, reasons = {}) {  // 후보마다 승인 또는 사유 있는 거부가 있고 남는 이름이 없을 때만 [판정 저장]
  const names = new Set(candidates.map((c) => c.name)), keys = Object.keys(decisions);
  return keys.length === names.size && keys.every((k) => names.has(k)
    && (decisions[k] === "approve" || (decisions[k] === "reject" && typeof reasons[k] === "string" && reasons[k].trim() !== "")));
}

export function jobStep(r, chunk) {  // 진행 글 '작업 k/m': 샘플 2장 뒤 나머지를 chunk장씩 만드는 작업 중 몇째인지. 묶음 · 샘플 단계 · 작업 하나가
  const n = r.input?.count;  // 전부면 없음. chunk = GET /api/synth의 batch.gen.chunk(서버 graph.CHUNK), 없으면(옛 서버) m 없이 k만
  const k = Object.keys(r.jobs || {}).filter((x) => /^generate(_\d+)?$/.test(x)).length;
  const m = Number.isInteger(chunk) && chunk > 0 ? Math.ceil((n - 2) / chunk) : null;
  return n == null || !k || m === 1 ? null : { k, m };
}

const alive = (r) => ACTIVE.has(r.status) || r.status === "waiting" || Boolean(r.resumable);  // 아직 안 끝난 실행(이어 할 수 있는 실패 포함)

export function detectStep(r) {  // 실행의 단계: "cond"(3D 묶음 · 샘플 · 샘플 확인) · "judge"(생성부터 · 끝난 실행). 단계 줄 · 단계 칸 목록
  return !r || (alive(r) && !/^(generate(_\d+)?|gallery|record)$/.test(r.node)) ? "cond" : "judge";
}

export function tabOf(r, counts = {}) {  // 판정 칸 탭(조각 42): 판정 대기(wait, 만드는 중 포함) · 완료(end = 승인 장이 있는 끝난 실행.
  if (alive(r)) return "wait";  // 판정 줄 수를 받기 전에는 완료) · 취소(stop = 나머지: 취소 · 이어 못 하는 실패 · 샘플에서 그만 · 승인 0장)
  return r.status === "done" && counts[r.id]?.[1] !== 0 ? "end" : "stop";
}

export function stepRuns(list, step, tab = "wait", counts = {}) {  // 칸의 실행 목록: 실행 칸은 전부, 판정 칸은 탭(tabOf)
  if (step === "run") return list;
  return list.filter((r) => detectStep(r) === step && (step !== "judge" || tabOf(r, counts) === tab));
}

export function runRow(r, names = {}, counts = {}, said = {}) {  // 실행 목록 줄: 배지 · 자세 · 장 수 · 승인 수(완료) · 의견. 단계 · 시각은 칸이 대신.
  // 샘플 확인에서 멈춘 실행의 배지는 '샘플 확인'(조각 82: '판정 대기'는 갤러리만)
  const posture = r.posture ?? r.input?.posture, n = r.count ?? r.input?.count, stop = tabOf(r, counts) === "stop";
  const c = r.status === "done" && !stop ? counts[r.id] : null;
  const name = [posture && (names[posture] || posture), n != null && `${n}장`,
    c?.[0] && `승인 ${c[1]}`, said[r.id]?.replace(/\s+/g, " ")].filter(Boolean).join(" · ");
  const status = stop && r.status === "done" ? "cancelled" : r.status;  // 끝났지만 쓸 장이 없음 = 취소
  const badge = status === "running" && r.wait ? "대기" : status === "waiting" && r.node === "sample_gate" ? "샘플 확인" : STATE[status] || status;
  return { id: r.id, status, badge, name: name || "생성" };
}

export function itemLabels(items) {  // 장 글: 장 사이에 값이 갈리는 칸만(없으면 장 이름), 자동 탈락은 이름 · 사유
  const val = (c, k) => (k in SHORT ? c[k] : c.conditions?.[k]) ?? "-";
  const text = (c, k) => (SHORT[k] ? `${SHORT[k][0]} ${val(c, k)}${val(c, k) === "-" ? "" : SHORT[k][1]}` : val(c, k));
  const live = items.filter((c) => !c.drop);
  const keys = KEYS.filter((k) => new Set(live.map((c) => val(c, k))).size > 1);
  return items.map((c) => (c.drop ? `${c.name} · ${c.drop}` : keys.length ? keys.map((k) => text(c, k)).join(" · ") : c.name));
}

export function zoomAt(lens, f, k) {  // 확대 칸을 k배(1/8 ~ 1배): 커서(f, 보이는 칸 비율) 밑 점은 그 자리, 그림 밖으로 나가지 않게
  const s = Math.min(1, Math.max(1 / 8, lens.s / k)), px = lens.x + f.x * lens.s, py = lens.y + f.y * lens.s;
  const clamp = (v) => Math.min(1 - s, Math.max(0, v));
  return { x: clamp(px - f.x * s), y: clamp(py - f.y * s), s };
}

export function boxLens(b, W, H) {  // [확대]의 확대 칸: 사람 상자가 그림 폭 · 높이의 절반(1 ~ 4배), 상자를 가운데에. 상자가 없으면 전체
  if (!Array.isArray(b)) return FULL;
  const s = Math.min(1, Math.max(1 / 4, 2 * Math.max((b[2] - b[0]) / W, (b[3] - b[1]) / H)));
  return zoomAt({ x: (b[0] + b[2]) / 2 / W - s / 2, y: (b[1] + b[3]) / 2 / H - s / 2, s }, { x: 0, y: 0 }, 1);
}

export function grabBox(b, p, tol) {  // 사람 상자 고치기(조각 103): 점 p(그림 px)가 tol 안에 닿은 변 -> "l" · "r" · "t" · "b"와 모서리("lt" · "rb" …), 아니면 ""
  if (!Array.isArray(b) || p.x < b[0] - tol || p.x > b[2] + tol || p.y < b[1] - tol || p.y > b[3] + tol) return "";
  const pick = (v, lo, hi, a, z) => (Math.abs(v - lo) <= tol && Math.abs(v - lo) <= Math.abs(v - hi) ? a : Math.abs(v - hi) <= tol ? z : "");
  return pick(p.x, b[0], b[2], "l", "r") + pick(p.y, b[1], b[3], "t", "b");  // 좁은 상자에서도 가까운 쪽 하나만
}

export function pullBox(b, edges, p, W, H, min = 4) {  // 잡은 변을 p까지: 그림 안 · 맞은편 변에서 min px 이상(뒤집히지 않음) · 정수
  const r = b.map(Math.round), c = (v, lo, hi) => Math.min(hi, Math.max(lo, Math.round(v)));
  return [edges.includes("l") ? c(p.x, 0, r[2] - min) : r[0], edges.includes("t") ? c(p.y, 0, r[3] - min) : r[1],
    edges.includes("r") ? c(p.x, r[0] + min, W) : r[2], edges.includes("b") ? c(p.y, r[1] + min, H) : r[3]];
}

export function getNames(r, names = {}) {  // 승인 장 받기 이름(조각 29): 내 PC 폴더 기본값
  const label = (names[r.posture ?? r.input?.posture] || "자세").replaceAll(" · ", "_"), c = r.created || "";
  return { folder: `합성_${label}_${c.slice(5, 7) + c.slice(8, 10)}` };
}

export function keyOf(e, n) {  // 판정 보기 키 -> ["move", ±1] 장 · ["run", ±1] 실행 · ["zoom"] · ["ok"] · ["why", i](n = 번호 단추 수, 판정 멈춤만), 그 밖은 null
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
  if (step) return ["move", step];
  const run = { BracketLeft: -1, BracketRight: 1 }[e.code];  // 자판 자리(한글 입력 중에도)
  if (run) return ["run", run];
  if (e.code === "KeyZ") return ["zoom"];
  if (e.code === "KeyA") return n > 0 ? ["ok"] : null;
  const d = /^(?:Digit|Numpad)([1-9])$/.exec(e.code || "");
  return d && d[1] - 1 < n ? ["why", d[1] - 1] : null;
}

export function hotValues(table, reason) {  // 몰린 조건(조각 42): 칸마다 그 사유가 나온 값(비율 높은 차례). 칸 전체 비율의 2배 이상 · 2장 이상이면 hot
  return Object.entries(table).flatMap(([key, vals]) => {
    const cells = Object.entries(vals), K = cells.reduce((s, [, c]) => s + (c.bad[reason] || 0), 0);
    if (!K) return [];
    const N = cells.reduce((s, [, c]) => s + c.n, 0);
    const rows = cells.filter(([, c]) => c.bad[reason]).map(([value, c]) => ({ value, k: c.bad[reason], n: c.n }))
      .sort((a, b) => b.k / b.n - a.k / a.n || b.k - a.k);
    return [{ key, base: [K, N], rows: rows.map((x) => ({ ...x, hot: x.k >= 2 && x.k / x.n >= (2 * K) / N })) }];
  });
}

// 화면 ----------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const here = () => (view === "cond" ? !$("synth").hidden && $("synth").dataset.step === "cond" : !$("design-2d").hidden);
const shown = () => !$("scr-design").hidden && here() && document.visibilityState === "visible";  // 화면 칸까지(다른 화면이면 멈춤)
const PREVIEW = "preview";  // 조건 칸 그림 줄의 [미리보기](실행 id 자리)

let wired = false, chosen = null, runs = [], rows = [], counts = {}, said = {}, run = null, viewKey = "", timer = 0;
let decisions = {}, reasons = {}, cands = [], labels = {}, chunk = null;  // 판정 · 거부 사유(장마다) · 후보 · 자세 이름표 · 생성 작업 하나의 장 수
let boxes = {};  // 고친 사람 상자 {이름: [x0, y0, x1, y1]}(조각 103: 판정과 같이 답에 실어 보냄)
let preset = false, carded = false;  // 샘플에서 미리 한 판정만으로 다 찬 갤러리(바로 보내지 않음) · 조건 카드 시작 단추가 고른 샘플의 [N장 만들기]인 중
let pool = [], sending = false;  // 서버 사유 목록(10초마다, 바뀌면 단추를 다시 그림) · 답 기다림
let step = "cond";  // 고른 실행의 단계(detectStep): 바뀌면 문서에 detectstep을 보내 단계 줄(shell.js)이 다시 그린다
let view = "run", tab = "wait", shownTab = "", order = [];  // 보는 칸(cond · judge · run) · 판정 칸 탭 · 그린 탭 · 탭 목록 차례([ ])
let listed = null;  // 지금 목록을 요청할 때 고른 실행: 그 뒤에 고른 실행(막 시작)은 목록에 아직 없어도 그대로 둔다
let items = [], texts = [], at = 0, mode = "", look = null, ticket = 0, loading = false;  // 판정 보기: 장 · 장 글 · 고른 장 · judge(갤러리)
// · plain(샘플) · done(끝) · 보는 실행 · 큰 그림 차례(빨리 넘기면 마지막 장만 그림) · 고른 장 그림을 받는 중(판정 꺼짐)
let ship = { r: null, n: 0 };  // 승인 장 받기 창: 실행 · 승인 장 수
let bmp = null, lens = FULL, near = true, armed = false, drag = null;  // 큰 그림 비트맵 · 확대 칸 · [확대] 켜짐(장을 넘겨도 그대로) · 그림을 누름(휠 확대) · 끄는 중
let miss = null, missPosture = "", missRun = null, missWant = "", why0 = "", missTicket = 0, evTicket = 0, bigTicket = 0;  // 취소 탭 모음
let condNames = {};  // 몰린 조건의 칸 이름(GET /api/synth batch)
export const runStep = () => step;
export const doneRun = () => (view === "judge" && tab === "stop" ? missRun : null);  // 수정안(synth.js)의 실행: 취소 탭에서 고른 자세의 가장 최근 끝난 실행
export function sampleAsk() {  // 조건 칸 왼쪽의 샘플 확인 실행 -> { id, count, ok }: 조건 카드 시작 단추가 [N장 만들기](조각 80)
  const a = view === "cond" && run?.id === chosen ? askOf(run) : null;
  return a?.kind === "sample" ? { id: run.id, count: a.count, ok: !sending && goable() } : null;  // 모두 거부 · 둘 다 자동 탈락이면 꺼짐
}
const boxOf = (c) => (c && boxes[c.name]) || c?.box;  // 보이는 상자: 고쳤으면 고친 것
function fixed() {  // 답에 싣는 고친 상자(후보 것만), 없으면 칸째 뺌
  const b = Object.fromEntries(cands.filter((c) => boxes[c.name]).map((c) => [c.name, boxes[c.name]]));
  return Object.keys(b).length ? { boxes: b } : {};
}
export function goOn() {  // [N장 만들기]: 그 샘플대로 계속. 미리 한 판정(일부 장만이어도 됨) · 고친 상자는 같이 보내 갤러리가 이어 받는다(조각 81 · 103)
  if (mode !== "plain" || sending || !goable()) return;
  send({ action: "approve", feedback: "", ...(Object.keys(decisions).length ? { decisions, reasons: whys() } : {}), ...fixed() });
}
const moreOff = () => mode !== "plain" || (view === "cond" && carded);  // 판정 칸 [N장 만들기] 숨김: 샘플 확인이 아님 · 조건 카드 단추가 대신함
export function cardGoes(on) {  // 조건 카드 시작 단추가 그 샘플의 [N장 만들기]인지(synth.js gate). 카드가 닫혔거나 다르면 판정 칸 단추로 이어 만든다(조각 86)
  carded = on;
  $("gen-more").hidden = moreOff();
}
const runShown = () => document.dispatchEvent(new Event("detectrun"));  // 보는 실행 · 칸이 바뀜 -> synth.js가 수정안 줄을 다시 그림

function setRun(r) {  // 고른 실행의 단계가 바뀌면 단계 줄을 다시 그리고, 조건에서 샘플을 보던 중 생성으로 넘어가면 판정 칸으로 따라간다
  const was = run?.id === r?.id ? step : null;
  run = r;
  const now = detectStep(r);
  if (now === step) return;
  step = now;
  if (r && was === view && view === "cond" && alive(r)) location.hash = "#design/detect/judge";  // 취소 · 실패는 조건에 남아 사유를 본다
  document.dispatchEvent(new Event("detectstep"));
}

function say(text) {
  $("gen-err").textContent = text;
  $("gen-err").hidden = !text;
}

async function get(path) {
  try {
    const r = await request(path);
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

async function post(path, body, tell = say, ms) {  // 답 본문(되면) 또는 false. 거절 · 연결 실패 글은 tell로
  try {
    const r = await request(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }, ms);
    if (r.ok) return await r.json().catch(() => ({}));
    const d = (await r.json().catch(() => ({}))).detail;
    tell(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : `오류 ${r.status}`);
  } catch (e) {
    if (e.message !== "입장 필요") tell("요청의 답을 받지 못했습니다(연결 확인)");
  }
  return false;
}

async function load(job, path) {  // 작업 그림 하나 -> 비트맵(못 받으면 null)
  try {
    const r = await request(`/api/jobs/${encodeURIComponent(job)}/image/${path.split("/").map(encodeURIComponent).join("/")}`);
    return r.ok ? await createImageBitmap(await r.blob()) : null;
  } catch {
    return null;
  }
}

function keep(b) {  // 보는 장의 비트맵(앞 장 것은 닫음)
  if (bmp && bmp !== b) bmp.close();
  bmp = b;
}

function drawBig() {  // 큰 그림: 확대 칸만큼 잘라 캔버스 가득, 사람 상자 실선도 같은 비율로
  if (!bmp) return;
  const cv = $("gen-big"), W = bmp.width, H = bmp.height, { x, y, s } = lens, b = boxOf(items[at]), g = cv.getContext("2d");
  if (cv.width !== W || cv.height !== H) {
    cv.width = W;
    cv.height = H;
  }
  g.drawImage(bmp, x * W, y * H, s * W, s * H, 0, 0, W, H);
  fit();
  if (!Array.isArray(b)) return;
  g.lineWidth = Math.max(2, W / 400);
  g.strokeStyle = "#22d3ee";
  g.strokeRect((b[0] - x * W) / s, (b[1] - y * H) / s, (b[2] - b[0]) / s, (b[3] - b[1]) / s);
  if (!canBox()) return;
  const h = g.lineWidth * 3;  // 모서리 손잡이 점: 변 · 모서리를 끌어 크기를 고칠 수 있는 장만(조각 103)
  g.fillStyle = g.strokeStyle;
  for (const px of [b[0], b[2]]) for (const py of [b[1], b[3]]) g.fillRect((px - x * W) / s - h / 2, (py - y * H) / s - h / 2, h, h);
}

function fit() {  // 장 글 자리(조각 78): 그림 왼쪽 위. 캔버스는 object-fit: contain이라 빈 띠(--cx · --cy)만큼 민다
  const cv = $("gen-big"), W = cv.width, H = cv.height, k = W && H ? Math.min(cv.clientWidth / W, cv.clientHeight / H) : 0;
  cv.parentElement.style.setProperty("--cx", `${k ? (cv.clientWidth - W * k) / 2 : 0}px`);
  cv.parentElement.style.setProperty("--cy", `${k ? (cv.clientHeight - H * k) / 2 : 0}px`);
}

function home() {  // 처음 크기: [확대]가 눌려 있으면 사람 쪽, 아니면 배경 그대로
  lens = near && bmp ? boxLens(boxOf(items[at]), bmp.width, bmp.height) : FULL;
  $("gen-zoom").ariaPressed = String(near);
  drawBig();
}

const judging = () => mode === "judge" || mode === "plain";  // 장마다 판정하는 꼴: 갤러리 · 샘플 확인(조각 81)
const canBox = () => judging() && !loading && !sending && Boolean(bmp) && !items[at]?.drop && Array.isArray(boxOf(items[at]));  // 상자를 고칠 수 있는 장

function verdictOf(c) {  // 번호 칸 색 · 장 글: 승인 · 거부 · 자동 탈락(판정 전 · 미판정은 null)
  if (c.drop) return "자동 탈락";
  if (judging()) return VERDICT[decisions[c.name]] || null;
  return mode === "done" && (c.verdict === "승인" || c.verdict === "거부") ? c.verdict : null;
}

function labelOf(i) {  // 고른 장의 글(그림 왼쪽 위): 거부 · 자동 탈락과 그 사유 · 장 사이에 갈리는 칸. 승인은 안 적음(조각 78)
  const c = items[i], v = verdictOf(c), why = c.drop || (v === "거부" ? (judging() ? reasons[c.name] : c.reason) : null);
  return [v !== "승인" && v, why, !c.drop && texts[i]].filter(Boolean).join(" · ");
}

const reasonList = () => (pool.length ? pool : REASONS);  // 사유 단추 = 서버 목록(조각 81: 쓴 사유를 붙이지 않음, 연필로 고침)
const keyN = () => (judging() ? Math.min(KEY_N, reasonList().length) : 0);
const whys = () => Object.fromEntries(Object.entries(reasons).filter(([k]) => decisions[k] === "reject"));  // 거부한 장의 사유만
const allOut = () => cands.every((c) => decisions[c.name] === "reject");  // 샘플 후보가 모두 거부(또는 둘 다 자동 탈락)
const goable = () => !allOut();  // 샘플대로 계속할 수 있음: 승인 · 판정 전인 장이 있음

function markJudge() {  // 판정 칸(갤러리 · 샘플 같은 꼴, 조각 81): '거부' · 연필 | 사유 단추 · 기타 사유 · [승인](그림을 받는 동안 · 탈락 장은 꺼짐).
  // 갤러리는 다 판정하면 바로 보냄(조각 73, [판정 다시 보내기]는 보내지 못했을 때만. 미리 한 판정으로 처음부터 다 찼으면 [판정 보내기]를
  // 눌러 보냄), 샘플은 조건 카드 [N장 만들기] · 모두 거부면 그만두기
  const c = items[at], gallery = mode === "judge", d = c && decisions[c.name];
  const none = mode === "plain" && !cands.length;  // 샘플 둘 다 자동 탈락: 사유 단추 = 그만두기
  const can = !sending && (none || (judging() && Boolean(c) && !c.drop && !loading));
  $("gen-ok").hidden = !judging();
  $("gen-ok").disabled = !can || none;
  $("gen-ok").ariaPressed = String(d === "approve");
  $("gen-more").hidden = moreOff();  // 조건 칸은 카드 시작 단추가 [N장 만들기]인 동안 그 단추가 대신(조각 80 · 86)
  $("gen-more").disabled = sending || !goable();
  for (const b of $("gen-reasons").children) {
    b.disabled = !can;
    b.ariaPressed = String(d === "reject" && reasons[c.name] === b.dataset.v);
  }
  $("gen-new-reason").disabled = !can;
  $("gen-why").textContent = "거부";  // 샘플도 같은 제목(조각 78 · 81)
  $("gen-rl-edit").disabled = !pool.length;  // 서버 목록을 받은 뒤에만: 받기 전의 기본 6개를 저장하면 서버 목록을 덮어쓴다(조각 86)
  $("gen-save").hidden = !gallery || !complete(decisions, cands, reasons);
  $("gen-save").textContent = preset ? "판정 보내기" : "판정 다시 보내기";
  $("gen-save").title = preset ? "" : "보내지 못한 판정을 다시 보냄";
  $("gen-save").disabled = sending;
  $("gen-label").textContent = c ? labelOf(at) : "";
  $("gen-box-undo").hidden = !(judging() && c && boxes[c.name]);  // 고친 장에만 [상자 되돌리기]
  if (mode === "plain" && view === "cond") document.dispatchEvent(new Event("detectlook"));  // 조건 카드 [N장 만들기] 켬 · 끔
}

function show(i) {  // 판정 보기: i번째 장을 큰 그림 · 판정 칸에(확대는 처음대로)
  if (!items.length) return;
  at = Math.max(0, Math.min(items.length - 1, i));
  const c = items[at], cv = $("gen-big"), me = ++ticket;
  $("gen-pos").value = String(at + 1);  // 번호 칸(조각 73: 번호 띠 · [이전] · [다음] 대신 번호를 넣어 바로 가기)
  $("gen-total").textContent = `/${items.length}`;
  cv.ariaLabel = c.name;
  keep(null);  // 앞 장 그림은 받는 동안 흐리게 남는다(확대 · 옮기기는 꺼짐)
  drag = null;
  loading = Boolean(c.img);
  markJudge();
  if (!c.img) {
    cv.width = cv.height = 0;
    cv.classList.toggle("none", true);
    return;
  }
  cv.classList.toggle("wait", true);
  load(c.job, c.img).then((b) => {
    if (me !== ticket) return void b?.close();
    keep(b);
    loading = false;
    cv.classList.toggle("wait", false);
    cv.classList.toggle("none", !b);
    home();
    markJudge();
  });
}

function judge(v, why) {  // 고른 장 판정(갤러리 · 샘플 멈춤, 그림 받기가 끝난 뒤) -> 다음 장. 되면 true
  const c = items[at];
  if (!judging() || loading || sending || !c || c.drop) return false;
  decisions = { ...decisions, [c.name]: v };
  if (why) reasons = { ...reasons, [c.name]: why };
  if (at < items.length - 1) show(at + 1);
  else markJudge();
  if (!complete(decisions, cands, reasons)) return true;
  if (mode === "judge") {
    if (!preset) save();  // 마지막 장을 판정하면 바로 보냄(조각 73). 미리 다 찬 갤러리는 여러 장을 고칠 수 있게 [판정 보내기]로(조각 86)
  } else if (allOut()) quit();  // 샘플: 모두 거부일 때만 물어봄(조각 81)
  return true;
}

async function quit(why = "") {  // 샘플 그만두기: 물어본 뒤 후보마다 그 사유로 기록하고 끝 -> 조건 칸. 창을 닫으면 판정 그대로(바꿀 수 있음).
  // 후보가 없으면(둘 다 자동 탈락) 누른 사유 why를 실행의 의견으로 남긴다
  const none = !cands.length;
  if (!await ask("그만두고 조건을 고칠까요?", `${none ? "사유" : "샘플을 모두 거부했습니다. 판정과 사유"}를 기록하고 이 실행을 끝냅니다. 되돌릴 수 없습니다`,
    { ok: "그만두기", cancel: "닫기", danger: true })) return false;
  const ok = await send({ action: "reject", feedback: none ? why : "",
    reasons: Object.fromEntries(cands.map((c) => [c.name, reasons[c.name]])) });
  if (ok) {
    choose(null);
    location.hash = "#design/detect/cond";  // 조건을 고쳐 다시(조각 16)
  }
  return ok;
}

function save() {  // 갤러리 판정 보내기: 거부한 장마다 사유(서버도 검사)
  if (!complete(decisions, cands, reasons)) return;
  send({ action: "approve", feedback: "", decisions, reasons: whys(), ...fixed() });
}

function reject(text) {  // 사유로 고른 장 거부(사유 없는 거부는 없음, 조각 42) -> true/false. 기타 사유는 단추에 더하지 않음(조각 81).
  const why = String(text ?? "").trim();  // 샘플 둘 다 자동 탈락이면 그만두기 -> 답 Promise
  if (!why) return false;
  return mode === "plain" && !cands.length ? quit(why) : judge("reject", why);
}

function drawReasons() {  // 사유 단추: 앞 KEY_N개에 번호 키(갤러리 · 샘플)
  const numbered = judging();
  $("gen-reasons").replaceChildren(...reasonList().map((w, i) => {
    const b = el("button", "optc why");
    b.type = "button";
    b.dataset.v = w;
    if (numbered && i < KEY_N) {
      b.ariaKeyShortcuts = String(i + 1);
      b.append(el("kbd", "", String(i + 1)));
    }
    b.append(el("span", "", w));
    b.addEventListener("click", () => reject(w));
    return b;
  }));
  markJudge();
}

// 거부 사유 목록 고치기(조각 81):
// '거부' 옆 연필 -> 창 안에서 글 고치기 · 지우기(하나는 남김) · 추가 · 끌기(Alt+↑/↓) -> [저장]이면 목록째 서버에
let draft = [];
function sayRl(text) {
  $("gen-rl-err").textContent = text;
  $("gen-rl-err").hidden = !text;
}
function moveRl(from, to) {
  if (from === to || !(from >= 0 && from < draft.length && to >= 0 && to < draft.length)) return;
  draft.splice(to, 0, draft.splice(from, 1).pop());
  drawRl();
}
function drawRl() {
  $("gen-rl").replaceChildren(...draft.map((w, i) => {
    const row = el("div", "row"), grip = el("span", "grip"), box = el("input", ""), del = el("button", "btn icb");
    row.role = "listitem";
    grip.draggable = true;
    grip.title = "끌어서 차례";
    grip.append(icon("menu"));
    box.value = w;
    box.maxLength = 40;
    box.ariaLabel = `사유 ${i + 1}`;
    box.autocomplete = "off";
    box.addEventListener("input", () => draft.splice(i, 1, box.value));
    box.addEventListener("keydown", (e) => {  // Alt+↑/↓: 차례
      const to = i + ({ ArrowUp: -1, ArrowDown: 1 }[e.key] || NaN);
      if (!e.altKey || !(to >= 0 && to < draft.length)) return;
      e.preventDefault();
      moveRl(i, to);
      $("gen-rl").children[to].children[1].focus();
    });
    del.type = "button";
    del.ariaLabel = del.title = "지우기";
    del.disabled = draft.length < 2;
    del.append(icon("trash"));
    del.addEventListener("click", () => {
      draft.splice(i, 1);
      drawRl();
    });
    grip.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/plain", String(i));
      e.dataTransfer.setDragImage?.(row, 12, 12);
    });
    row.addEventListener("dragover", (e) => {
      e.preventDefault();
      row.classList.toggle("over", true);
    });
    row.addEventListener("dragleave", () => row.classList.toggle("over", false));
    row.addEventListener("drop", (e) => {
      e.preventDefault();
      row.classList.toggle("over", false);
      moveRl(Number(e.dataTransfer.getData("text/plain")), i);
    });
    row.append(grip, box, del);
    return row;
  }));
}
function addRl() {
  const box = $("gen-rl-new"), w = box.value.trim();
  if (!w) return;
  if (draft.some((x) => x.trim() === w)) return sayRl("이미 있는 사유입니다");
  sayRl("");
  draft = [...draft, w];
  box.value = "";
  drawRl();
}
async function saveRl() {
  const a = await post("/api/synth/reasons", { reasons: draft.map((w) => w.trim()).filter(Boolean) }, sayRl);
  if (!a) return;
  pool = a.reasons;
  drawReasons();
  $("gen-rl-dlg").close();
}
function openRl() {
  draft = [...reasonList()];
  sayRl("");
  $("gen-rl-new").value = "";
  drawRl();
  $("gen-rl-dlg").showModal();
}

function drawLook(list, kind, id, start = 0) {  // 판정 보기 다시 그리기: 같은 실행의 같은 꼴(끝난 실행의 판정 줄 갱신 등)이면 보던 장, 아니면 start
  const keepAt = look === `${id}/${kind}` ? at : start;
  ticket++;
  items = list;
  mode = kind;
  look = `${id}/${kind}`;
  texts = itemLabels(items);
  $("gen-look").hidden = !items.length;
  show(keepAt);
}

const askOf = (r) => r.status === "waiting" && (r.ask?.kind === "gallery" || r.ask?.kind === "sample") ? r.ask : null;
const lacks = (r) => !alive(r) && !rows.some((x) => x.run === r.id && (r.status !== "done" || x.verdict !== "미판정"));  // 끝난 실행인데 판정 줄을 아직 못 받음
const note = (r) => (r.status === "running" && r.wait ? `대기: ${r.wait}` : said[r.id] || r.reason || "");  // 진행 글이 없을 때: 학습 큐 · GPU 0 기다림 · 적어 둔 의견 · 사유

export function viewKeyOf(r, rows) {  // 다시 그릴지: 판정 대기면 멈춤만 본다(10초 갱신이 미판정 줄을 받아 와도 고른 판정이 남게)
  const ask = askOf(r), mine = ask ? [] : rows.filter((x) => x.run === r.id);
  return JSON.stringify([r.id, r.status, ask && [ask.kind, ask.job], mine.map((x) => [x.verdict, x.images])]);
}

function drawRun(r) {
  setRun(r);
  $("gen-continue").hidden = !(r.resumable && (r.status === "failed" || r.status === "interrupted"));
  $("gen-cancel").hidden = r.status !== "running";
  const end = r.status === "done" && tabOf(r, counts) === "end";
  const only = view === "judge" && end;  // 판정 칸의 완료는 승인 장만
  const ask = askOf(r), sample = ask?.kind === "sample", mine = rows.filter((x) => x.run === r.id && (!only || x.verdict === "승인"));
  const key = viewKeyOf(r, rows) + only;
  if (key === viewKey) return;  // 다시 받아도 고른 판정 · 펼친 칸을 지킨다
  viewKey = key;
  runShown();
  $("gen-continue").disabled = sending;
  $("gen-judge").hidden = !ask;
  $("gen-zip").hidden = true;
  decisions = { ...ask?.pre?.decisions };  // 샘플 확인에서 미리 한 판정(조각 81: 갤러리 멈춤에만 실려 옴, 바꿀 수 있음)
  reasons = { ...ask?.pre?.reasons };
  boxes = { ...ask?.pre?.boxes };  // 샘플에서 고친 상자(조각 103)
  cands = ask ? ask.candidates : [];
  preset = ask?.kind === "gallery" && complete(decisions, cands, reasons);
  if (ask) {  // 장마다 작업(c.job), 옛 장은 멈춤의 작업. 자동 탈락은 끝에(마지막 생성 원본). 미리 판정한 장은 건너뛰고 첫 판정 전 장부터
    drawLook([...ask.candidates.map((c) => ({ ...c, job: c.job || ask.job })),
      ...(ask.drops || []).map((d) => ({ ...d, job: d.job || ask.job, img: d.gen || null, box: null }))], sample ? "plain" : "judge", r.id,
    Math.max(0, cands.findIndex((c) => !decisions[c.name])));
    $("gen-new-reason").value = "";
    $("gen-more").textContent = `${ask.count}장 만들기`;  // 조건 칸 시작 단추와 같은 이름(조각 82)
    drawReasons();
  } else if ((r.status === "done" || r.status === "cancelled") && mine.length) {  // 줄마다 작업(x.job), 옛 줄은 실행의 generate
    const job = (x) => x.job || r.jobs?.generate, ok = mine.filter((x) => x.verdict === "승인");
    const drop = (x) => x.verdict === "자동 탈락";
    drawLook([...mine.filter((x) => !drop(x)).map((x) => ({ ...x, drop: null, job: job(x), img: x.images ? `img/${x.name}.jpg` : null })),
      ...mine.filter(drop).map((x) => ({ ...x, drop: x.drop || "자동 탈락", job: job(x), box: null,
        img: x.images && x.attempts.length ? `gen/${x.name}_a${x.attempts.length - 1}.jpg` : null }))], "done", r.id);
    $("gen-zip").hidden = !(ok.length && ok.every((x) => x.images));
    ship.n = ok.length;
  } else drawLook([], "", r.id);
}

export function barJob(r) {  // 도는 작업 = 마지막 작업, 지금 단계(열쇠 generate_2의 단계는 generate)의 것만: 샘플 승인 직후 생성 작업을
  const last = Object.entries(r.jobs || {}).at(-1);  // 걸기 전에는 끝난 샘플 작업 글을 보이지 않는다
  return (ACTIVE.has(r.status) && !r.wait && last && last[0].replace(/_\d+$/, "") === r.node && last[1]) || null;
}

export function barText(step, job, now = Date.now()) {  // 진행 글: 도는 작업만. 끝난 앞 작업(생성 작업 사이 · 마지막 작업 뒤)은 null(barJob과 같은 꼴)
  if (!ACTIVE.has(job?.status)) return null;
  const s = !job.progress && job.started ? Math.max(0, Math.floor((now - Date.parse(job.started)) / 1000)) : null;  // 모델 올리는 중: 흐른 시간
  return (step ? `작업 ${step.k}${step.m ? `/${step.m}` : ""} · ` : "") + (job.msg || "")
    + (s === null ? "" : ` · ${s < 60 ? "" : `${Math.floor(s / 60)}분 `}${s % 60}초`);
}

async function progress(r) {  // 도는 단계의 작업 진행(묶음 · 생성). 막대는 그 작업이 도는 것을 받은 뒤에만 보인다
  const jid = barJob(r), bar = $("gen-bar");
  const d = jid && await get(`/api/jobs/${encodeURIComponent(jid)}?after=1000000`);
  if (r !== run || (jid && !d)) return;  // 못 받으면 지난 표시 그대로
  const text = jid ? barText(jobStep(r, chunk), r.node === "batch" ? { ...d.job, msg: "3D 준비" } : d.job) : null;  // 3D 단계는 N장 몸을
  // 모두 그려 'i/N'이 샘플 2장보다 커 보였다(조각 80): 개수 없이
  bar.hidden = text === null;
  if (text !== null && d.job.progress) bar.value = d.job.progress;
  else bar.removeAttribute("value");  // 아직 모름: 움직이는 띠
  $("gen-msg").textContent = text ?? note(r);
}

async function poll() {  // 고른 실행: 도는 동안 1초, 끝나면 목록을 한 번 더. 판정 대기는 장 목록이 커서 10초 목록이 바뀌었을 때만(refresh)
  clearTimeout(timer);
  const id = chosen;
  if (!id || !shown()) return;
  const d = await get(`/api/runs/${encodeURIComponent(id)}?after=1000000`);
  if (id !== chosen) return;
  if (!d) return void (timer = setTimeout(poll, 5000));
  const was = run?.id === id ? run.status : null;
  drawRun(d.run);
  progress(d.run);
  const next = withChosen(patchRun(runs, d.run), d.run);
  if (next !== runs) {  // 목록 줄 배지도 같이
    runs = next;
    drawList();
  }
  if (ACTIVE.has(d.run.status)) timer = setTimeout(poll, 1000);
  else if (d.run.status !== "waiting" && ((was && was !== d.run.status) || lacks(d.run))) refresh();  // 막 끝남 · 판정 줄 받기
}

export function choose(id) {  // 실행 고르기(목록 · [실행 ▾] · 조건 카드가 막 시작한 실행 · 알림)
  chosen = id;
  viewKey = "";
  setRun(null);
  markPick($("gen-runs"), id);
  markPick($("synth-looks"), id || PREVIEW);
  $("gen-view").hidden = !id;
  onLook();
  poll();
}

function onLook() {  // 조건 칸의 왼쪽 그림: 샘플 실행(run) · 미리보기(""). synth.js가 시작 단추를 다시 본다
  const look = view === "cond" && chosen ? "run" : "";
  if (($("synth").dataset.look || "") === look) return;
  $("synth").dataset.look = look;
  document.dispatchEvent(new Event("detectlook"));
}

function drawLooks() {  // 조건 칸의 그림 줄: [미리보기] | 샘플 단계 실행(막 취소 · 실패한 고른 실행은 남김). 미리보기가 아직 없으면 샘플부터
  const list = runs.filter((r) => detectStep(r) === "cond" || r.id === chosen);
  $("synth-looks").hidden = !list.length;
  pickList($("synth-looks"), [{ id: PREVIEW, name: "미리보기" }, ...list.map((r) => runRow(r, labels, counts, said))], chosen || PREVIEW,
    (id) => choose(id === PREVIEW ? null : id));
  if (!chosen && list.length && $("synth-card").hidden) choose(list[0].id);
}

function drawList() {  // 이 칸(단계)의 실행만. 판정 칸은 탭: 고른 실행이 판정 칸의 실행이면 탭도 그 실행 쪽으로(저장하면 바로 완료 · 취소로)
  if (view === "cond") return drawLooks();
  const mine = runs.find((r) => r.id === chosen);
  if (view === "judge" && mine && detectStep(mine) === "judge") tab = tabOf(mine, counts);
  const t = view === "judge" ? tab : view;
  if (t !== shownTab) {  // 탭이 바뀜: 취소 모음 보이기 · 숨기기
    shownTab = t;
    $("design-2d").dataset.tab = t;
    $("gen-miss").hidden = t !== "stop";
    runShown();
    if (t === "stop") {
      loadMisses();
      pickMissRun();
    }
  }
  for (const [id, x] of TABS) $(id).ariaPressed = String(tab === x);
  if (t === "stop") {  // 취소: 실행 목록 대신 안 쓴 장 모음
    order = [];
    $("gen-none").hidden = true;
    if (chosen) choose(null);
    return;
  }
  order = stepRuns(runs, view, tab, counts);  // [ · ] 차례
  pickList($("gen-runs"), order.map((r) => runRow(r, labels, counts, said)), chosen, choose, Infinity);  // 더 보기 없이 전부(조각 36)
  $("gen-none").hidden = order.length > 0;
  const pick = nextPick(order, chosen, !mine && listed !== chosen);  // 목록을 받은 뒤에 고른 실행만 목록 밖이어도 그대로
  if (pick !== chosen) choose(pick);
}

async function refresh() {  // 실행 목록 · 판정 줄 · 모은 사유
  if (!shown()) return;
  const asked = chosen;  // 목록을 요청할 때 고른 것: 답이 오기 전에 [만들기]가 새 실행을 고르면 이 목록에는 그 실행이 없다
  const want = run && lacks(run) ? run.id : "";
  const got = await Promise.all([get("/api/workflows"), get(`/api/synth/verdicts${want && `?run=${encodeURIComponent(want)}`}`)]);
  const wf = got[0], v = got[1];
  if (v) {  // 장마다의 판정 줄은 고른 끝난 실행 것만, 한 번(실행 하나가 수천 줄)
    if (want && want === run?.id) rows = v.rows;
    counts = v.counts || {};
    said = v.said || {};
    if (JSON.stringify(v.reasons || []) !== JSON.stringify(pool)) {  // 사유 목록이 바뀜(멈춤보다 늦게 옴 · 다른 화면에서 고침): 단추 다시
      pool = v.reasons || [];
      drawReasons();
    }
    if (run) {  // 막 끝난 실행의 판정 줄 · 의견
      drawRun(run);
      if (!ACTIVE.has(run.status)) $("gen-msg").textContent = note(run);
    }
  }
  if (wf) {
    const now = wf.runs.find((r) => r.id === run?.id);  // 판정 대기가 다른 화면에서 이어졌으면 다시 받는다
    if (now && run.status === "waiting" && (now.status !== "waiting" || now.node !== run.node)) poll();
    runs = withChosen(wf.runs.filter((r) => r.flow === FLOW), run?.id === chosen ? run : null);
    listed = asked;
    drawList();
  }
}

async function send(body) {  // 멈춘 실행 이어 가기: 답이 올 때까지 판정 · 이어 하기 단추를 잠가 두 번 보내지 않는다. 되면 true
  if (!chosen || sending) return false;
  say("");
  sending = true;
  $("gen-continue").disabled = true;
  markJudge();
  document.dispatchEvent(new Event("detectlook"));  // 조건 카드 [N장 만들기]도 잠금 · 풂
  const ok = await post(`/api/runs/${encodeURIComponent(chosen)}/resume`, body);
  sending = false;
  $("gen-continue").disabled = false;
  if (ok) choose(chosen);  // 다시 그림
  else markJudge();
  document.dispatchEvent(new Event("detectlook"));  // 고른 실행을 비운 뒤에 알린다: 답 직후 카드 단추가 [N장 만들기]로 켜진 채 남지 않게(조각 86)
  return Boolean(ok);
}

function cycle(d) {  // [ · ]: 탭 목록 차례로 앞 · 뒤 실행(끝에서 멈춤)
  const i = order.findIndex((r) => r.id === chosen), r = order[Math.max(0, Math.min(order.length - 1, i + d))];
  if (r && r.id !== chosen) choose(r.id);
}

// 취소 탭: 안 쓴 장 모음(조각 42).
// 자세(전체 · 하나) -> 이유 순위 -> 고른 이유가 몰린 조건 · 근거 장. 자세를 고르면 그 자세의 가장 최근 끝난 실행으로 수정안(synth.js) ---------
async function loadMisses() {
  const me = ++missTicket;
  const d = await get(`/api/synth/misses${missPosture && `?posture=${encodeURIComponent(missPosture)}`}`);
  if (me !== missTicket || !d) return;
  miss = d;
  if (!d.rank.some((x) => x.reason === why0)) why0 = d.rank[0]?.reason ?? "";  // 많이 나온 이유부터
  drawMiss();
}

const missAt = (it) => [labels[it.posture] || it.posture, it.head != null && `몸 방향 ${Math.round(it.head) % 360}°`,
  ...KEYS.slice(3).map((k) => it.conditions?.[k])].filter(Boolean).join(" · ");

function drawMiss() {
  const m = miss, cur = m.rank.find((x) => x.reason === why0), top = m.rank[0]?.n || 1;
  $("gen-miss-posture").replaceChildren(option("", "전체 자세"), ...m.postures.map((p) => option(p, labels[p] || p)));
  $("gen-miss-posture").value = missPosture;
  $("gen-miss-rank").replaceChildren(...m.rank.map((x) => {  // 이유 · 자동 탈락 표시 · 수 · 막대
    const b = el("button", "pick"), auto = el("span", "pill mut", "자동"), bar = el("progress");
    b.type = "button";
    b.ariaCurrent = x === cur ? "true" : null;
    auto.hidden = !x.auto;
    bar.max = top;
    bar.value = x.n;
    b.append(el("span", "nm", x.reason), auto, el("span", "tm", String(x.n)), bar);
    b.addEventListener("click", () => {
      why0 = x.reason;
      drawMiss();
    });
    return b;
  }));
  const sum = (auto) => m.rank.filter((x) => x.auto === auto).reduce((s, x) => s + x.n, 0);
  $("gen-miss-sum").textContent = `거부 ${sum(false)}장 · 자동 탈락 ${sum(true)}장 · 샘플에서 그만둔 실행 ${m.runs.stopped} · 취소한 실행 ${m.runs.cancelled}`;
  $("gen-miss-head").textContent = cur ? `${cur.reason} · ${cur.n}장` : "안 쓴 장 없음";
  $("gen-miss-cond").replaceChildren(...(cur ? hotValues(m.table, cur.reason) : []).map(({ key, base, rows: vals }) => {  // 칸마다 그 이유가
    const r = el("div", "row");  // 나온 값(비율 높은 차례, 몰린 값은 강조) · 칸 전체
    r.append(el("span", "rt", condNames[key] || key),
      ...vals.map((x) => el("span", x.hot ? "pill warn" : "pill", `${key === "heads" ? `${x.value}°` : x.value} ${x.k}/${x.n}`)),
      el("span", "meta", `전체 ${base[0]}/${base[1]}`));
    return r;
  }));
  const ev = (cur && m.items[cur.reason]) || [];
  const cut = Boolean(cur) && ev.length < cur.n;  // 근거 장은 최근 것만 받는다: 보이는 수/전체(조각 82, 다 보이면 수만)
  $("gen-miss-evh").textContent = !cur ? "" : cut ? `근거 장 ${ev.length}/${cur.n}` : `근거 장 ${ev.length}`;
  $("gen-miss-evh").title = cut ? `최근 ${ev.length}장만 보임` : "";
  bigTicket++;
  $("gen-miss-big").hidden = true;
  $("gen-miss-at").textContent = "";
  drawEvidence(ev);
}

async function drawEvidence(list) {  // 근거 장: 작은 그림(사람 쪽을 잘라서, 자동 탈락은 전체)을 하나씩 차례로 받는다
  const me = ++evTicket;
  const cells = list.map((it) => {
    const b = el("button"), cv = el("canvas");  // 클래스 없음: 전역 .ev(기록 줄)와 겹친다
    b.type = "button";
    b.title = missAt(it);
    b.append(cv);
    b.addEventListener("click", () => {
      for (const x of cells) x.ariaCurrent = x === b ? "true" : null;
      missBig(it);
    });
    return b;
  });
  $("gen-miss-ev").replaceChildren(...cells);
  for (const [i, it] of list.entries()) {
    const bm = it.img && await load(it.job, it.img);
    if (me !== evTicket) return void bm?.close();
    if (!bm) continue;
    const cv = cells[i].children[0], W = bm.width, H = bm.height, { x, y, s } = boxLens(it.box, W, H);
    cv.width = 160;
    cv.height = Math.round((160 * H) / W);
    cv.getContext("2d").drawImage(bm, x * W, y * H, s * W, s * H, 0, 0, cv.width, cv.height);
    bm.close();
  }
}

async function missBig(it) {  // 근거 장 크게: 그림 전체 + 사람 상자, 그 장의 글은 그림 왼쪽 위(조각 82, 판정 보기와 같은 자리)
  const me = ++bigTicket, cv = $("gen-miss-big"), b = it.box;
  $("gen-miss-at").textContent = missAt(it);
  const bm = it.img && await load(it.job, it.img);
  if (me !== bigTicket) return void bm?.close();
  cv.hidden = !bm;
  if (!bm) return;
  cv.scrollIntoView?.({ block: "nearest" });  // 근거 장 아래에 연다(누른 격자가 밀리지 않게)
  const g = cv.getContext("2d");
  cv.width = bm.width;
  cv.height = bm.height;
  g.drawImage(bm, 0, 0);
  bm.close();
  if (!Array.isArray(b)) return;
  g.lineWidth = Math.max(2, cv.width / 400);
  g.strokeStyle = "#22d3ee";
  g.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
}

async function pickMissRun() {  // 수정안의 실행: 고른 자세의 가장 최근 끝난 실행(받는 동안은 앞 실행 그대로), 전체 자세면 없음
  const r = missPosture ? runs.filter((x) => x.status === "done" && (x.posture ?? x.input?.posture) === missPosture)
    .sort((a, b) => (b.created || "").localeCompare(a.created || ""))[0] : null;
  missWant = r?.id || "";
  if (!r) {
    missRun = null;
    return runShown();
  }
  const d = await get(`/api/runs/${encodeURIComponent(r.id)}?after=1000000`);
  if (missWant !== r.id) return;
  missRun = d?.run || null;
  runShown();
}

// 승인 장 받기 창(조각 29): 이름을 정해 zip으로 내 PC에(조각 74: 저장 자리를 고르는 창) --------------------------------
function sayGet(text) {
  $("gen-get-err").textContent = text;
  $("gen-get-err").hidden = !text;
}

function openGet() {
  ship = { ...ship, r: run };
  $("gen-get-name").value = getNames(run, labels).folder;
  sayGet("");
  drawGet();
  $("gen-get").showModal();
}

function drawGet() {  // 경로 줄: zip 이름 · 장 수
  $("gen-get-path").textContent = `${$("gen-get-name").value.trim()}.zip · images ${ship.n} · labels ${ship.n}`;
}

function goGet() {
  const name = $("gen-get-name").value.trim();
  if (!NAME.test(name)) return sayGet("이름은 한글 · 영문 · 숫자 · _로 시작해 _ . -까지 60자");
  return saveZip(ship.r, name);
}

async function saveZip(r, name) {  // 내 PC(조각 74): 저장 자리 고르는 창 -> 그 파일로 흘려 씀. 창이 없는 브라우저(Firefox · Safari ·
  // http 주소)는 숨은 고리로 브라우저 받기 폴더에. 주소 = 고정 앞부분 + 인코딩 조각(고리에 한 번 넣고 받기도 그 주소로)
  $("gen-get-dl").href = "/api/synth/runs/" + encodeURIComponent(r.id) + "/approved.zip?name=" + encodeURIComponent(name);
  if (!globalThis.showSaveFilePicker) {
    $("gen-get-dl").click();
    return $("gen-get").close();
  }
  let file;
  try {
    file = await globalThis.showSaveFilePicker({ suggestedName: `${name}.zip`, types: [{ description: "zip", accept: { "application/zip": [".zip"] } }] });
  } catch {
    return;  // 고르기를 닫음
  }
  sayGet("");
  $("gen-get-go").disabled = true;
  $("gen-get-path").textContent = `받는 중: ${file.name}`;
  try {
    const res = await fetch($("gen-get-dl").href);
    if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail || `받지 못했습니다(${res.status})`);
    await res.body.pipeTo(await file.createWritable());
    $("gen-get-path").textContent = `받음: ${file.name}`;
  } catch (e) {
    drawGet();
    sayGet(String(e.message || e));
  }
  $("gen-get-go").disabled = false;
}

function wire() {
  $("gen-zip").addEventListener("click", openGet);
  $("gen-get-name").addEventListener("input", () => { sayGet(""); drawGet(); });
  $("gen-get-close").addEventListener("click", () => $("gen-get").close());
  $("gen-get-go").addEventListener("click", goGet);
  $("gen-continue").addEventListener("click", () => send({ action: "continue" }));
  $("gen-save").addEventListener("click", save);
  $("gen-more").addEventListener("click", goOn);  // 실행 칸의 샘플 확인: [N장 만들기]
  $("gen-rl-edit").addEventListener("click", openRl);
  $("gen-rl-add").addEventListener("click", addRl);
  $("gen-rl-new").addEventListener("keydown", (e) => {  // 사유 추가 칸 + Enter(한글 조합 중 Enter는 글자 확정)
    if (e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    addRl();
  });
  $("gen-rl-close").addEventListener("click", () => $("gen-rl-dlg").close());
  $("gen-rl-save").addEventListener("click", saveRl);
  $("gen-new-reason").addEventListener("keydown", (e) => {  // 기타 사유 + Enter = 그 사유로 거부(한글 조합 중 Enter는 글자 확정)
    if (e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    const box = $("gen-new-reason"), got = reject(box.value), clear = (ok) => { if (ok) box.value = ""; };
    if (got instanceof Promise) got.then(clear);
    else clear(got);
  });
  $("gen-cancel").addEventListener("click", async () => {
    if (!chosen || $("gen-cancel").disabled || !await ask("이 실행을 취소할까요?", "", { ok: "실행 취소", cancel: "닫기", danger: true })) return;
    say("");
    $("gen-cancel").disabled = true;
    const ok = await post(`/api/runs/${encodeURIComponent(chosen)}/cancel`);
    $("gen-cancel").disabled = false;
    if (ok) choose(chosen);
  });
  for (const [id, t, name] of TABS) {  // 판정 칸 탭
    $(id).textContent = name;
    $(id).addEventListener("click", () => {
      if (tab === t) return;
      tab = t;
      choose(null);
      drawList();
    });
  }
  $("gen-miss-posture").addEventListener("change", () => {
    missPosture = $("gen-miss-posture").value;
    loadMisses();
    pickMissRun();
  });
  $("gen-ok").addEventListener("click", () => judge("approve"));
  $("gen-pos").addEventListener("change", () => {  // 번호를 넣고 Enter(또는 칸을 떠남): 그 장으로, 숫자가 아니면 보던 장 번호로
    const n = Number.parseInt($("gen-pos").value, 10);
    if (Number.isFinite(n)) show(n - 1);
    else $("gen-pos").value = String(at + 1);
  });
  const cv = $("gen-big");
  new ResizeObserver(fit).observe(cv);  // 창 크기가 바뀌면 장 글 자리도
  const frac = (e) => {  // 그림 위 자리(보이는 칸 비율, object-fit: contain의 빈 띠는 뺌)
    const b = cv.getBoundingClientRect(), k = Math.min(b.width / cv.width, b.height / cv.height), w = cv.width * k, h = cv.height * k;
    return { x: (e.clientX - b.left - (b.width - w) / 2) / w, y: (e.clientY - b.top - (b.height - h) / 2) / h };
  };
  const spot = (e) => {  // 그림 px 자리 · 손이 닿는 폭(화면 8px을 그림 px로)
    const f = frac(e), b = cv.getBoundingClientRect();
    return { x: (lens.x + f.x * lens.s) * cv.width, y: (lens.y + f.y * lens.s) * cv.height,
      tol: 8 * lens.s / Math.min(b.width / cv.width, b.height / cv.height) };
  };
  const CURSOR = { l: "ew", r: "ew", t: "ns", b: "ns", lt: "nwse", rb: "nwse", rt: "nesw", lb: "nesw" };
  const grab = (e) => {  // 그 자리에서 잡히는 상자 변(고칠 수 있는 장만)
    if (!canBox()) return "";
    const p = spot(e);
    return grabBox(boxOf(items[at]), p, p.tol);
  };
  cv.addEventListener("pointerdown", (e) => {  // 누르면 휠 확대가 켜지고(그림 밖으로 나가면 꺼짐), 상자 변이면 크기 고치기(조각 103), 확대 중이면 끌어 옮긴다
    armed = true;
    const edges = grab(e);
    if (!edges && (!bmp || lens.s >= 1)) return;
    drag = edges ? { edges } : { ...frac(e), lens };
    cv.setPointerCapture?.(e.pointerId);
  });
  cv.addEventListener("pointermove", (e) => {
    if (!drag) cv.dataset.grab = CURSOR[grab(e)] || "";  // 변 가까이에서 커서가 바뀜
    if (drag?.edges) {
      const c = items[at];
      if (!canBox()) return;  // 끄는 사이 장이 넘어감 · 답을 보냄
      boxes = { ...boxes, [c.name]: pullBox(boxOf(c), drag.edges, spot(e), cv.width, cv.height) };
      drawBig();
      $("gen-box-undo").hidden = false;
      return;
    }
    if (!drag || !bmp) return;
    const f = frac(e), { x, y, s } = drag.lens;
    lens = zoomAt({ x: x - (f.x - drag.x) * s, y: y - (f.y - drag.y) * s, s }, { x: 0, y: 0 }, 1);
    drawBig();
  });
  for (const name of ["pointerup", "pointercancel"]) cv.addEventListener(name, () => { drag = null; });
  cv.addEventListener("pointerleave", () => { armed = false; });
  cv.addEventListener("wheel", (e) => {
    if (!armed || !bmp) return;
    e.preventDefault();
    lens = zoomAt(lens, frac(e), e.deltaY < 0 ? 1.25 : 0.8);
    drawBig();
  }, { passive: false });
  cv.addEventListener("dblclick", home);
  $("gen-box-undo").addEventListener("click", () => {  // 자동 상자로
    const { [items[at]?.name]: _, ...rest } = boxes;
    boxes = rest;
    drawBig();
    markJudge();
  });
  $("gen-zoom").addEventListener("click", () => {
    near = !near;
    home();
  });
  document.addEventListener("keydown", (e) => {  // 판정 보기 키: 잡는 단계(capture)에서 받아 실행 목록의 화살표(초점 옮기기)보다 먼저
    const t = e.target;  // 글 칸 · 고르기 칸 · 창 안은 그대로, 실행 칸 밖(다른 화면 칸) · 취소 모음도 그대로. 누르고 있기는 무시
    // 대화 상자가 열려 있으면 안 받는다: 창 안에서 줄을 지워 초점이 body로 빠져도 뒤 그림을 넘기거나 판정하지 않게(조각 86)
    if (!shown() || document.querySelector("dialog[open]") || (view === "judge" && tab === "stop")
      || t?.closest?.("input, textarea, select, dialog")) return;
    const area = view === "cond" ? "gen-view" : "design-2d";
    if (t?.closest && !t.closest("#" + area) && !t.contains?.($(area))) return;  // body · main#view는 실행 칸을 품음
    const k = keyOf(e, keyN());
    if (k === null || (k[0] === "run" ? view === "cond" : !items.length || !chosen)) return;  // 실행 넘기기는 판정 · 실행 칸만
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat) return;
    if (k[0] === "move") show(at + k[1]);
    else if (k[0] === "run") cycle(k[1]);
    else if (k[0] === "zoom") {
      near = !near;
      home();
    } else if (k[0] === "ok") judge("approve");
    else reject(reasonList()[k[1]]);
  }, true);
  setInterval(refresh, PAGE_S);
  document.addEventListener("visibilitychange", () => {
    refresh();
    poll();
  });
}

export async function showGen(next = "run") {  // 화면 틀이 조건 · 판정 · 실행 칸을 열 때마다
  view = next;
  shownTab = "";  // 다시 들어오면 탭 꼴 · 취소 모음을 새로
  const box = $(view === "cond" ? "synth-stage" : "gen-cols");
  if ($("gen-view").parentElement !== box) box.append($("gen-view"));
  if (view === "cond" && run && detectStep(run) === "judge") choose(null);  // 판정에서 보던 실행은 조건에서는 놓는다
  runShown();  // synth.js가 시작 단추를 다시 보고 판정 칸 [N장 만들기] 숨김(cardGoes)도 이 칸에 맞춘다
  onLook();
  $("gen-top").hidden = view !== "judge";
  if (!wired) {
    wired = true;
    wire();
    const d = await get("/api/synth");
    labels = d?.fields?.posture?.labels || {};
    chunk = d?.batch?.gen?.chunk ?? null;
    condNames = { heads: d?.batch?.heads?.label, ...Object.fromEntries(Object.entries(d?.batch?.cond || {}).map(([k, f]) => [k, f.label])) };
  }
  drawList();
  refresh();
  poll();
}
