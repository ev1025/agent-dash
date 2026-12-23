// static/gen.js 시험: node --test tests/gen.test.mjs (node 22 이상). Design 샘플 · 생성 · 판정 칸의 계산만(DOM 없음):
// 판정이 다 찼는지 · 단계 칸 목록 · 확대 칸 · 키 등. jobs.js(DOM을 잡음) 불러오기는 빈 함수로 바꿔 끼운다
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../static/gen.js", import.meta.url), "utf8");
const stub = src.replace(/^import .* from "\/static\/jobs\.js";$/m,
  "const el = () => ({}), option = el, pickList = el, markPick = el, patchRun = (l) => l, withChosen = (l) => l, nextPick = (l, id) => id, request = (...a) => globalThis.fakeRequest(...a);");
assert.notEqual(stub, src);
const { barJob, barText, boxLens, complete, detectStep, grabBox, hotValues, itemLabels, jobStep, keyOf, pullBox, runRow, stepRuns, tabOf, viewKeyOf, zoomAt } =
  await import("data:text/javascript," + encodeURIComponent(stub));

test("진행 막대의 작업: 도는 실행의 지금 단계 작업(마지막 작업). 학습 큐 · GPU 0을 기다리는 동안 · 끝난 실행 · 앞 단계 작업은 없음(앞 작업 값을 안 보임)", () => {
  const r = { status: "running", node: "generate", jobs: { batch: "b", generate: "g" } };
  assert.equal(barJob(r), "g");
  assert.equal(barJob({ ...r, node: "batch", jobs: { batch: "b" } }), "b");
  assert.equal(barJob({ ...r, wait: "학습 큐가 학습 중" }), null);
  assert.equal(barJob({ ...r, status: "waiting" }), null);
  assert.equal(barJob({ status: "running", node: "batch", jobs: {} }), null);
  assert.equal(barJob({ status: "running", node: "batch" }), null);
  assert.equal(barJob({ ...r, jobs: { batch: "b", sample: "s", generate: "g", generate_2: "g2" } }), "g2");  // 조각 15: 마지막 작업
  assert.equal(barJob({ ...r, node: "sample", jobs: { batch: "b", sample: "s" } }), "s");
  // 샘플 승인 직후: 샘플 확인이 다시 돌고 생성 단계가 첫 작업을 걸기 전에는 끝난 샘플 작업 글을 보이지 않는다
  for (const node of ["sample_gate", "generate"]) assert.equal(barJob({ ...r, node, jobs: { batch: "b", sample: "s" } }), null, node);
  assert.equal(barJob({ ...r, node: "sample", jobs: { batch: "b" } }), null);  // 묶음 단계가 끝나고 샘플 작업 전
});

test("진행 글: 도는 작업만 '작업 k/m · 작업 글', 끝난 앞 작업(생성 작업 사이 · 마지막 작업 끝 뒤)은 없음", () => {
  const job = (status) => ({ status, progress: 1, msg: "26/50 · n0026_v003 · 통과" });
  assert.equal(barText({ k: 2, m: 3 }, job("running")), "작업 2/3 · 26/50 · n0026_v003 · 통과");
  assert.equal(barText({ k: 2, m: 3 }, job("stopping")), "작업 2/3 · 26/50 · n0026_v003 · 통과");
  assert.equal(barText({ k: 2, m: null }, job("running")), "작업 2 · 26/50 · n0026_v003 · 통과");  // 서버 chunk 없음
  assert.equal(barText(null, job("running")), "26/50 · n0026_v003 · 통과");  // 옛 실행(장 수 없음)
  assert.equal(barText({ k: 1, m: 3 }, { status: "running", msg: null }), "작업 1/3 · ");
  for (const s of ["done", "failed", "cancelled", "interrupted", undefined]) assert.equal(barText({ k: 2, m: 3 }, job(s)), null, String(s));
  assert.equal(barText({ k: 2, m: 3 }, undefined), null);
});

test("작업 k/m: 나머지 생성(샘플 2장 뒤)의 몇째 작업인지만. 묶음 · 샘플 단계 · 작업이 하나뿐 · 옛 실행(장 수 없음)은 없음", () => {
  const r = (count, jobs) => ({ status: "running", input: { count }, jobs });
  assert.equal(jobStep(r(198, { batch: "b" }), 24), null);
  assert.equal(jobStep(r(198, { batch: "b", sample: "s" }), 24), null);
  assert.deepEqual(jobStep(r(198, { batch: "b", sample: "s", generate: "g" }), 24), { k: 1, m: 9 });
  assert.deepEqual(jobStep(r(50, { batch: "b", sample: "s", generate: "g", generate_2: "h" }), 24), { k: 2, m: 2 });
  assert.deepEqual(jobStep(r(50, { sample: "s", generate: "g" }), 12), { k: 1, m: 4 });  // 서버 chunk가 바뀌면 그 값으로
  assert.equal(jobStep(r(26, { sample: "s", generate: "g" }), 24), null);  // 작업 하나가 전부
  assert.equal(jobStep(r(2, { sample: "s" }), 24), null);
  for (const bad of [undefined, null, 0, -1, 2.5, "24"]) {  // 서버가 chunk를 주지 않으면(옛 서버) m 없이 k만
    assert.deepEqual(jobStep(r(50, { sample: "s", generate: "g" }), bad), { k: 1, m: null }, String(bad));
  }
  assert.equal(jobStep({ status: "running", input: {}, jobs: { batch: "b", generate: "g" } }, 24), null);
});

test("모델을 올리는 동안(진행 0)은 흐른 시간을 붙인다: 1분부터 '분 초', 기기 시계가 늦어도 0초부터, 진행이 있으면 글 그대로", () => {
  const at = Date.parse("2026-12-17T07:00:00Z"), job = (more) => ({ status: "running", progress: 0, msg: "모델 올리는 중", started: "2026-12-17T07:00:00Z", ...more });
  assert.equal(barText(null, job(), at + 45400), "모델 올리는 중 · 45초");
  assert.equal(barText({ k: 2, m: 9 }, job({ progress: null }), at + 80000), "작업 2/9 · 모델 올리는 중 · 1분 20초");
  assert.equal(barText(null, job(), at - 5000), "모델 올리는 중 · 0초");
  assert.equal(barText(null, job({ progress: 0.5, msg: "2/2 · n0002" }), at + 45000), "2/2 · n0002");
  assert.equal(barText(null, job({ started: null }), at), "모델 올리는 중");
});

test("판정이 다 찼는지(조각 42): 후보마다 승인 또는 사유 있는 거부, 빠짐 · 남는 이름 · 모르는 값이면 아직", () => {
  const cands = [{ name: "a" }, { name: "b" }];
  assert.equal(complete({ a: "approve", b: "reject" }, cands, { b: "자세 어색" }), true);
  assert.equal(complete({ a: "approve", b: "reject" }, cands), false);  // 사유 없는 거부
  assert.equal(complete({ a: "approve", b: "reject" }, cands, { b: "  " }), false);
  assert.equal(complete({ a: "approve", b: "approve" }, cands, { b: "자세 어색" }), true);  // 승인으로 바꾼 장의 남은 사유는 보지 않음
  assert.equal(complete({ a: "approve" }, cands), false);  // 빠짐
  assert.equal(complete({ a: "approve", b: "approve", c: "approve" }, cands), false);  // 남음
  assert.equal(complete({ a: "approve", c: "approve" }, cands), false);  // 수는 같고 이름이 다름
  assert.equal(complete({ a: "approve", b: "maybe" }, cands), false);
  assert.equal(complete({}, []), true);
});

test("실행 목록 줄(조각 18): 배지 = 상태(학습 큐를 기다리면 '대기'), 글 = 자세 · 장 수 · 승인 수(끝난 실행), 단계 · 시각 없음", () => {
  const names = { stand: "일어섬" };
  const r = { id: "r1", status: "waiting", node: "gallery", created: "2026-12-13T02:10:00Z", posture: "stand", count: 24 };
  const row = runRow(r, names, {});
  assert.deepEqual(row, { id: "r1", status: "waiting", badge: "판정 대기", name: "일어섬 · 24장" });  // 시각 칸 없음(단계는 칸이 대신)
  assert.equal(runRow({ ...r, status: "running", wait: "학습 큐가 학습 중", node: "generate" }, names).badge, "대기");
  assert.equal(runRow({ ...r, node: "sample_gate" }, names).badge, "샘플 확인");  // 조각 82: 샘플 확인에서 멈춤은 '판정 대기'가 아님(갤러리만)
  assert.equal(runRow({ ...r, status: "running", node: "sample_gate" }, names).badge, "실행중");
  const rows = { r1: [3, 2], r2: [1, 1] };  // 실행마다 [기록 줄 수, 승인 수]
  const end = { ...r, status: "done", node: "record" };
  assert.equal(runRow(end, names, rows).name, "일어섬 · 24장 · 승인 2");  // 끝: 승인 수(그 실행 줄만)
  assert.equal(runRow(end, names, {}).name, "일어섬 · 24장");  // 판정 줄을 아직 못 받음
  assert.equal(runRow({ ...r, status: "failed", node: "generate" }, names).name, "일어섬 · 24장");
  assert.equal(runRow({ ...r, posture: "x9" }, names).name, "x9 · 24장");  // 모르는 자세는 그대로
  assert.equal(runRow({ id: "r3", status: "done", node: "record" }, names).name, "생성");  // 옛 실행(자세 · 장 수 없음)
  assert.equal(runRow(end, names, rows).badge, "완료");  // 조각 42
  const two = { r1: [2, 0] };  // 샘플에서 그만둠: 의견이 목록에 보인다
  assert.deepEqual(runRow(end, names, two, { r1: "팔이 짧음\n어두움" }), { id: "r1", status: "cancelled", badge: "취소됨", name: "일어섬 · 24장 · 팔이 짧음 어두움" });
  assert.equal(runRow(end, names, rows, { r1: "좋음" }).name, "일어섬 · 24장 · 승인 2 · 좋음");
  assert.equal(runRow({ ...r, status: "cancelled" }, names, {}, {}).badge, "취소됨");
  const detail = { ...r, status: "running", node: "sample", input: { count: 2, posture: "stand" }, count: undefined, posture: undefined };
  assert.equal(runRow(detail, names).name, "일어섬 · 2장");  // 고른 실행(입력 칸이 있는 상세)
});

test("장 목록 줄 글: 장 사이에 값이 갈리는 칸만(몸 방향 · 내려다보는 각 · 카메라 거리 · 날씨 · 시간 · 카메라 · 옷 · 성별, 조각 78: 조건 칸 이름 · 단위), 없으면 장 이름, 자동 탈락은 이름 · 사유", () => {
  const c = (name, head, more = {}, cond = {}) => ({ name, head, pitch: 20, dist: 4,
    conditions: { weather: "맑음", time: "점심", camera: "RGB", clothes: "무관", gender: "남", ...cond }, ...more });
  assert.deepEqual(itemLabels([c("a", 0), c("b", 30, {}, { time: "야간" }), { name: "d", drop: "사람 없음" }]),
    ["몸 방향 0° · 점심", "몸 방향 30° · 야간", "d · 사람 없음"]);  // 탈락 장은 갈리는 칸을 세지 않는다
  assert.deepEqual(itemLabels([c("a", 0, { pitch: 30 }, { gender: "여" }), c("b", 0, { dist: 6 })]), ["내려다보는 각 30° · 카메라 거리 4 · 여", "내려다보는 각 20° · 카메라 거리 6 · 남"]);
  assert.deepEqual(itemLabels([c("a", 0), c("b", 0)]), ["a", "b"]);  // 갈리는 칸 없음
  assert.deepEqual(itemLabels([c("a", 90)]), ["a"]);  // 한 장
  assert.deepEqual(itemLabels([{ name: "v1", head: 0 }, { name: "v2", head: 90 }]), ["몸 방향 0°", "몸 방향 90°"]);  // 옛 줄(조건 칸 없음)
  assert.deepEqual(itemLabels([{ name: "v1", head: 0, pitch: 20 }, c("n2", 90, { pitch: undefined })]),
    ["몸 방향 0° · 내려다보는 각 20° · 카메라 거리 - · - · - · - · - · -", "몸 방향 90° · 내려다보는 각 - · 카메라 거리 4 · 맑음 · 점심 · RGB · 무관 · 남"]);  // 없는 칸은 "-"
  assert.deepEqual(itemLabels([]), []);
});

test("다시 그릴지(판정 대기 중 지워짐 고침): 판정 대기면 기록 줄이 바뀌어도 같은 열쇠(고른 판정을 지키게), 끝난 실행은 줄 판정이 바뀌면 다른 열쇠", () => {
  const wait = { id: "r1", status: "waiting", ask: { kind: "gallery", job: "g" } };
  const none = [], pending = [{ run: "r1", verdict: "미판정", images: true }];
  assert.equal(viewKeyOf(wait, none), viewKeyOf(wait, pending));  // 10초 갱신이 미판정 줄을 받아 와도 그대로
  assert.equal(viewKeyOf({ ...wait, ask: { kind: "sample", job: "s" } }, none),
    viewKeyOf({ ...wait, ask: { kind: "sample", job: "s" } }, pending));
  assert.notEqual(viewKeyOf(wait, none), viewKeyOf({ ...wait, ask: { kind: "gallery", job: "g2" } }, none));
  const done = { id: "r1", status: "done" };
  assert.notEqual(viewKeyOf(done, pending), viewKeyOf(done, [{ run: "r1", verdict: "승인", images: true }]));
  assert.equal(viewKeyOf(done, [{ run: "r2", verdict: "승인", images: true }]), viewKeyOf(done, none));  // 다른 실행 줄은 안 봄
});

test("실행의 단계: 3D 묶음 ~ 샘플 확인은 조건, 생성부터 · 끝난 실행은 판정", () => {
  const at = (more) => detectStep({ status: "running", node: "batch", ...more });
  assert.equal(detectStep(null), "cond");  // 고른 실행 없음
  for (const more of [{}, { node: null }, { node: "sample" }, { status: "waiting", node: "sample_gate" }, { status: "stopping", node: "sample" },
    { status: "interrupted", node: "sample", resumable: true }]) assert.equal(at(more), "cond", JSON.stringify(more));
  for (const more of [{ node: "generate" }, { status: "failed", node: "generate_2", resumable: true }, { status: "waiting", node: "gallery" },
    { node: "record" }, { status: "done", node: "record" }, { status: "cancelled", node: "sample_gate" },
    { status: "failed", node: "batch", resumable: false }]) assert.equal(at(more), "judge", JSON.stringify(more));
});

test("단계 칸 목록(조각 42): 조건은 샘플 단계 실행, 판정은 거르기 셋(완료 = 승인 장이 있는 끝난 실행), 실행 칸은 전부", () => {
  const r = (id, status, node, count = 50, resumable = false) => ({ id, status, node, count, resumable });
  const list = [r("s1", "running", "sample"), r("s2", "waiting", "sample_gate"), r("m1", "running", "generate"), r("j1", "waiting", "gallery"),
    r("e1", "done", "record"), r("f1", "failed", "generate_2", 50, true), r("f2", "failed", "gallery"), r("x1", "cancelled", "sample"),
    r("x2", "cancelled", "generate"), r("x3", "done", "record"), r("e3", "done", "record", 2)];
  const rows = { x3: [2, 0], e3: [2, 1], e1: [50, 3], e4: [50, 0] };  // [기록 줄 수, 승인 수]. x3 = 50장 중 샘플 두 장만 기록(샘플에서 그만둠)
  list.push(r("e4", "done", "record"));  // 끝났지만 승인 0장(모두 거부 · 탈락)
  const ids = (step, tab) => stepRuns(list, step, tab, rows).map((x) => x.id);
  assert.deepEqual(ids("cond"), ["s1", "s2"]);
  assert.deepEqual(ids("judge"), ["m1", "j1", "f1"]);  // 거르기 기본 = 판정 대기: 만드는 중 · 판정 멈춤 · 이어 할 수 있는 실패
  assert.deepEqual(ids("judge", "end"), ["e1", "e3"]);  // 완료 = 승인 장이 있는 끝난 실행만
  assert.deepEqual(ids("judge", "stop"), ["f2", "x1", "x2", "x3", "e4"]);  // 나머지(이어 못 하는 실패 · 취소 · 그만 · 승인 0장)
  assert.deepEqual([tabOf(list[3]), tabOf(list.at(-3), rows), tabOf(list.at(-3)), tabOf(list.at(-1), rows)], ["wait", "stop", "end", "stop"]);  // 판정 줄을 받기 전에는 완료
  assert.deepEqual(ids("run"), list.map((x) => x.id));
  assert.deepEqual(stepRuns([], "judge", "end"), []);
});

test("큰 그림 확대 칸(조각 18): 커서 밑 점이 그 자리에 남고, 1/8 ~ 1배 · 그림 밖으로 안 나감", () => {
  const FULL = { x: 0, y: 0, s: 1 };
  assert.deepEqual(zoomAt(FULL, { x: 0.5, y: 0.5 }, 2), { x: 0.25, y: 0.25, s: 0.5 });  // 가운데 2배
  assert.deepEqual(zoomAt(FULL, { x: 0, y: 0 }, 2), { x: 0, y: 0, s: 0.5 });  // 왼쪽 위 모서리
  assert.deepEqual(zoomAt({ x: 0.25, y: 0.125, s: 0.5 }, { x: 0.5, y: 0.25 }, 2), { x: 0.375, y: 0.1875, s: 0.25 });
  let lens = FULL;
  for (let i = 0; i < 10; i++) lens = zoomAt(lens, { x: 0.5, y: 0.5 }, 2);
  assert.deepEqual(lens, { x: 0.4375, y: 0.4375, s: 0.125 });  // 8배에서 멈춤
  assert.deepEqual(zoomAt(lens, { x: 0.5, y: 0.5 }, 1 / 16), FULL);  // 끝까지 줄이면 처음대로
  assert.deepEqual(zoomAt({ x: -0.3, y: 0.9, s: 0.5 }, { x: 0, y: 0 }, 1), { x: 0, y: 0.5, s: 0.5 });  // 옮기기(1배): 그림 안으로
});

test("[확대]: 사람 상자가 그림 폭 · 높이의 절반, 1 ~ 4배, 상자가 가운데, 그림 밖으로 안 나감", () => {
  const FULL = { x: 0, y: 0, s: 1 };
  assert.deepEqual(boxLens([400, 200, 600, 400], 1000, 800), { x: 0.25, y: 0.125, s: 0.5 });  // 높이 1/4 -> 2배
  assert.deepEqual(boxLens([490, 390, 510, 410], 1000, 800), { x: 0.375, y: 0.375, s: 0.25 });  // 작은 사람: 4배까지
  assert.deepEqual(boxLens([0, 700, 20, 800], 1000, 800), { x: 0, y: 0.75, s: 0.25 });  // 모서리: 그림 안으로
  assert.deepEqual(boxLens([100, 100, 500, 700], 1000, 800), FULL);  // 절반보다 큰 사람: 그대로
  assert.deepEqual(boxLens(undefined, 1000, 800), FULL);  // 상자 없음(자동 탈락)
});

test("판정 보기 키(조각 42): 화살표 = 장, A = 승인 · 1 ~ 9 = 그 사유로 거부(판정 칸, 있는 사유만), [ · ] = 실행, Z = 확대. X(사유 없는 거부) · Ctrl · Alt · Meta는 없음", () => {
  for (const [key, step] of [["ArrowDown", 1], ["ArrowRight", 1], ["ArrowUp", -1], ["ArrowLeft", -1]]) {
    assert.deepEqual(keyOf({ key, code: key }, 0), ["move", step], key);
  }
  assert.deepEqual(keyOf({ key: "a", code: "KeyA" }, 6), ["ok"]);
  assert.deepEqual(keyOf({ key: "ㅁ", code: "KeyA" }, 6), ["ok"]);  // 한글 자판도 같은 자리
  assert.deepEqual([keyOf({ key: "1", code: "Digit1" }, 6), keyOf({ key: "6", code: "Numpad6" }, 6)], [["why", 0], ["why", 5]]);
  assert.equal(keyOf({ key: "7", code: "Digit7" }, 6), null);  // 단추가 없는 번호
  assert.equal(keyOf({ key: "0", code: "Digit0" }, 6), null);
  assert.equal(keyOf({ key: "x", code: "KeyX" }, 6), null);  // 사유 없는 거부는 없앰
  assert.equal(keyOf({ key: "a", code: "KeyA" }, 0), null);  // 판정 멈춤이 아니면(사유 단추 0개) 승인 · 사유 없음
  assert.equal(keyOf({ key: "1", code: "Digit1" }, 0), null);
  assert.deepEqual([keyOf({ key: "[", code: "BracketLeft" }, 0), keyOf({ key: "]", code: "BracketRight" }, 6)], [["run", -1], ["run", 1]]);
  assert.deepEqual(keyOf({ key: "ㅋ", code: "KeyZ" }, 0), ["zoom"]);
  for (const mod of ["ctrlKey", "metaKey", "altKey"]) assert.equal(keyOf({ key: "ArrowDown", code: "ArrowDown", [mod]: true }, 6), null, mod);
  assert.equal(keyOf({ key: "Enter", code: "Enter" }, 6), null);
});

test("몰린 조건(조각 42): 칸마다 그 사유가 나온 값만, 비율 높은 차례. 그 칸 전체 비율의 2배 이상 · 2장 이상이면 강조", () => {
  const table = {
    heads: { 0: { n: 10, bad: { "자세 어색": 1 } }, 30: { n: 4, bad: { "자세 어색": 3, "빛 · 색": 1 } }, 60: { n: 4, bad: {} }, 90: { n: 2, bad: { "자세 어색": 1 } } },
    weather: { 맑음: { n: 10, bad: { "자세 어색": 3 } }, 비: { n: 10, bad: { "자세 어색": 2 } } },
    time: { 점심: { n: 20, bad: { "빛 · 색": 1 } } },
  };
  assert.deepEqual(hotValues(table, "자세 어색"), [
    { key: "heads", base: [5, 20], rows: [{ value: "30", k: 3, n: 4, hot: true }, { value: "90", k: 1, n: 2, hot: false },
      { value: "0", k: 1, n: 10, hot: false }] },  // 90: 비율 1/2(2배 이상)이지만 1장뿐
    { key: "weather", base: [5, 20], rows: [{ value: "맑음", k: 3, n: 10, hot: false }, { value: "비", k: 2, n: 10, hot: false }] }]);  // time: 그 사유 없음
  assert.deepEqual(hotValues(table, "없는 사유"), []);
  assert.deepEqual(hotValues({}, "자세 어색"), []);
});

test("조각 103 사람 상자 고치기: 변 · 모서리 가까이(tol)를 잡고, 끌면 그 변만 그림 안 · 맞은편 변에서 4px 이상 · 정수로", () => {
  const b = [100, 50, 300, 250];
  assert.equal(grabBox(b, { x: 102, y: 150 }, 5), "l");
  assert.equal(grabBox(b, { x: 296, y: 150 }, 5), "r");
  assert.equal(grabBox(b, { x: 200, y: 47 }, 5), "t");
  assert.equal(grabBox(b, { x: 200, y: 254 }, 5), "b");
  assert.equal(grabBox(b, { x: 98, y: 52 }, 5), "lt");
  assert.equal(grabBox(b, { x: 303, y: 248 }, 5), "rb");
  assert.equal(grabBox(b, { x: 200, y: 150 }, 5), "");  // 상자 안: 확대 칸 옮기기
  assert.equal(grabBox(b, { x: 90, y: 150 }, 5), "");  // 멀리 밖
  assert.equal(grabBox(b, { x: 100, y: 300 }, 5), "");  // 변의 연장선 위(상자 밖)
  assert.equal(grabBox(null, { x: 1, y: 1 }, 5), "");  // 상자 없는 장(자동 탈락)
  assert.equal(grabBox([100, 50, 106, 250], { x: 104, y: 150 }, 5), "r");  // 좁은 상자: 가까운 쪽 하나만
  assert.equal(grabBox([100, 50, 106, 250], { x: 102, y: 150 }, 5), "l");
  assert.deepEqual(pullBox(b, "l", { x: 80.4, y: 999 }, 1280, 720), [80, 50, 300, 250]);  // 잡은 변만 움직임
  assert.deepEqual(pullBox(b, "rb", { x: 350.6, y: 400 }, 1280, 720), [100, 50, 351, 400]);
  assert.deepEqual(pullBox(b, "lt", { x: -30, y: -5 }, 1280, 720), [0, 0, 300, 250]);  // 그림 안
  assert.deepEqual(pullBox(b, "rb", { x: 5000, y: 5000 }, 1280, 720), [100, 50, 1280, 720]);
  assert.deepEqual(pullBox(b, "l", { x: 500, y: 0 }, 1280, 720), [296, 50, 300, 250]);  // 뒤집히지 않음(4px 남김)
  assert.deepEqual(pullBox(b, "b", { x: 0, y: 0 }, 1280, 720), [100, 50, 300, 54]);
  assert.deepEqual(pullBox([100.4, 50.6, 300.2, 250.5], "r", { x: 310, y: 0 }, 1280, 720), [100, 51, 310, 251]);  // 보내는 값은 모두 정수
});
