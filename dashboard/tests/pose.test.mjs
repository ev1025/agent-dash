// static/pose.js 시험: node --test tests/pose.test.mjs (node 22 이상)
// body_kp.json = 실제 엔진(Blender, run.py --serve) 결과 4개의 숫자만: a · b 배경 없음(같은 관절, 보기만 다름), c · d 배경 1280 × 720
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { groups, jointList, toBar, fromBar, handles, hit, toBg, live, around, seat, travel, paste, tint, ringAt, ringDeg, snap } from "../static/pose.js";

const F = JSON.parse(readFileSync(new URL("./body_kp.json", import.meta.url), "utf8"));
const boxed = (r) => {  // 실루엣 상자(box_bg)는 기록에 없어 관절 둘레로 어림: 아래 가운데 = 위치 칸(x · y)
  const X = r.values.x * r.bg_size[0], Y = r.values.y * r.bg_size[1], half = Math.max(...r.kp_bg.map((p) => Math.abs(p[0] - X))) + 6;
  return { ...r, box_bg: [X - half, Math.min(...r.kp_bg.map((p) => p[1])) - 6, X + half, Y] };
};
const far = (A, B) => Math.max(...A.map((p, i) => Math.hypot(p[0] - B[i][0], p[1] - B[i][1])));
const POSTURES = { stand: "일어섬", sit_chair: "앉음 · 의자", sit_floor: "앉음 · 바닥", lying_back: "누움 · 등대고",
  lying_front: "누움 · 엎드림", lying_side_l: "누움 · 옆으로 · 왼쪽", lying_side: "누움 · 옆으로 · 오른쪽" };

test("자세 3단계: 이름표 앞말로 묶고(등록표 순서), 뒷말이 세부, 세 번째 말이 방향(옆으로만)", () => {
  assert.deepEqual(groups(Object.keys(POSTURES), POSTURES), [
    { name: "일어섬", items: [{ value: "stand", sub: "" }] },
    { name: "앉음", items: [{ value: "sit_chair", sub: "의자" }, { value: "sit_floor", sub: "바닥" }] },
    { name: "누움", items: [{ value: "lying_back", sub: "등대고" }, { value: "lying_front", sub: "엎드림" },
      { value: "lying_side_l", sub: "옆으로", way: "왼쪽" }, { value: "lying_side", sub: "옆으로", way: "오른쪽" }] }]
    .map((g) => ({ ...g, items: g.items.map((i) => ({ way: "", ...i })) })));
});

test("관절 목록: 비울 수 있는 수 칸만, 축 칸을 관절로 묶고 이름은 축 이름표의 같은 앞말. 좌우가 있으면 부위와 쪽을 나눈다", () => {
  const j = (label) => ({ type: "float", label, min: 0, max: 1, optional: true });
  const fields = { posture: { type: "choice" }, pitch: { type: "float", label: "내려다보는 각", min: 0, max: 89 },
    background: { type: "upload", label: "배경", optional: true }, neck_0: j("목 숙임"), neck_1: j("목 옆 굽힘"),
    neck_2: j("목 돌림"), shoulder_l_0: j("왼쪽 어깨 굽힘"), shoulder_l_1: j("왼쪽 어깨 벌림"), shoulder_l_2: j("왼쪽 어깨 비틀기"),
    elbow_l: j("왼쪽 팔꿈치 굽힘") };
  assert.deepEqual(jointList(fields), [
    { joint: "neck", label: "목", part: "목", side: "", keys: ["neck_0", "neck_1", "neck_2"] },
    { joint: "shoulder_l", label: "왼쪽 어깨", part: "어깨", side: "왼쪽", keys: ["shoulder_l_0", "shoulder_l_1", "shoulder_l_2"] },
    { joint: "elbow_l", label: "왼쪽 팔꿈치", part: "팔꿈치", side: "왼쪽", keys: ["elbow_l"] }]);
});

test("관절 막대: 0도(정자세)가 가운데(0), 두 끝(-1 · 1)이 범위 끝. 굽힘만 있는 관절(0부터)은 왼쪽 끝이 0도", () => {
  assert.deepEqual([-60, -30, 0, 90, 180].map((v) => toBar(v, -60, 180)), [-1, -0.5, 0, 0.5, 1]);
  assert.deepEqual([-1, -0.5, 0, 0.5, 1].map((p) => fromBar(p, -60, 180)), [-60, -30, 0, 90, 180]);
  assert.deepEqual([toBar(0, 0, 150), toBar(75, 0, 150), fromBar(1, 0, 150)], [0, 0.5, 150]);
});

test("끌 점: 결과 drag의 점 중 화면 안(보임 1 · 2), 눈 · 귀는 빼고 코만. 자리는 배경 px", () => {
  const a = F.a, list = handles(a), names = list.map((h) => h.point);
  assert.ok(names.includes("right_wrist") && names.includes("nose") && names.includes("left_knee"), names.join(" "));
  assert.ok(!names.some((n) => /_(eye|ear)$/.test(n)) && !names.includes("left_hip"));
  for (const h of list) assert.deepEqual(h.xy, a.kp_bg[a.kp_names.indexOf(h.point)].slice(0, 2));
  const off = { ...a, kp_bg: a.kp_bg.map((p, i) => (i === 10 ? [p[0], p[1], 0] : p)) };  // 오른손목이 화면 밖
  assert.ok(!handles(off).some((h) => h.point === "right_wrist"));
  const c = { ...F.c, drag: a.drag, kp_names: a.kp_names }, mine = handles(c, c.kp);  // 사람 보기: 같은 점을 렌더 px로
  assert.deepEqual(mine.map((h) => h.point), handles(c).map((h) => h.point));
  for (const h of mine) assert.deepEqual(h.xy, c.kp[c.kp_names.indexOf(h.point)].slice(0, 2));
});

test("점 찾기: 반지름 안에서 가장 가까운 점, 없으면 null", () => {
  const list = [{ point: "a", xy: [0, 0] }, { point: "b", xy: [10, 0] }];
  assert.equal(hit(list, [6, 1], 8), "b");
  assert.equal(hit(list, [4, 0], 8), "a");
  assert.equal(hit(list, [30, 30], 8), null);
});

test("렌더 px -> 배경 px: 결과 place(배경 = 렌더 × k + t)가 kp -> kp_bg와 같다", () => {
  const c = F.c;
  assert.ok(far(c.kp.map((p) => toBg(c, p)), c.kp_bg) < 0.02);  // 결과 수는 소수 2 · 3 · 6자리
  assert.deepEqual(toBg(F.a, [3, 4]), [3, 4]);
});

test("보기 칸을 바꾸는 동안의 17점(배경 없음): 같은 값이면 결과 kp, 바꾼 값이면 그 값으로 엔진이 낸 kp와 0.1px 안", () => {
  const { a, b } = F;
  assert.ok(far(live(a, a.values, a.values).kp, a.kp) < 0.05);
  assert.ok(far(live(a, a.values, b.values).kp, b.kp) < 0.1, String(far(live(a, a.values, b.values).kp, b.kp)));
  assert.ok(far(live(b, b.values, a.values).kp, a.kp) < 0.1);
  const box = live(a, a.values, b.values).box;
  assert.ok(box[0] < box[2] && box[1] < box[3]);
});

test("배경이 있으면: 같은 값이면 kp_bg, 보기 · 위치 · 크기를 바꾸면 엔진 값과 사람 긴 변의 7% 안(붙이는 자리 어림)", () => {
  const [c, d] = [F.c, F.d].map(boxed);
  assert.ok(far(live(c, c.values, c.values).kp, c.kp_bg) < 0.05);
  for (const [r, s] of [[c, d], [d, c]]) {
    const xs = s.kp_bg.map((p) => p[0]), ys = s.kp_bg.map((p) => p[1]);
    const long = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    const err = far(live(r, r.values, s.values).kp, s.kp_bg) / long;
    assert.ok(err < 0.07, String(err));
  }
  assert.ok(far(live(c, c.values, c.values, true).kp, c.kp) < 0.05);  // 사람 보기: 배경이 있어도 렌더 px
});

test("위치 칸(12-17): 화면보다 작으면 배경 비율(밖이면 안으로), 크면 0 ~ 1이 사람의 한 끝에서 다른 끝까지(늘 화면을 덮음). 커지는 순간 튀지 않는다", () => {
  assert.deepEqual([0.5, 0, 1].map((v) => seat(v, 100, 1180, 1280)), [640, 100, 1180]);
  assert.deepEqual([0, 0.5, 1].map((v) => seat(v, 1000, 280, 1280)), [280, 640, 1000]);  // 폭 2000
  for (const v of [0, 0.3, 1]) assert.ok(Math.abs(seat(v, 639.99, 640.01, 1280) - seat(v, 640.01, 639.99, 1280)) < 0.1);
  const c = boxed(F.c), at = (more) => live(c, c.values, { ...c.values, ...more }).box;
  const big = at({ size: c.values.size * 20, x: 0.5, y: 1 }), low = at({ size: c.values.size * 20, x: 0.5, y: 0 });
  assert.ok(big[3] > c.bg_size[1] && low[3] < big[3], String([big, low]));  // y 1 = 머리 쪽이 보임, 0 = 발 쪽
  const [bw, bh] = [c.box_bg[2] - c.box_bg[0], c.box_bg[3] - c.box_bg[1]];
  assert.deepEqual(travel(c, c.values.size), c.bg_size);  // 작으면 배경 폭 · 높이가 곧 0 ~ 1
  const t = travel(c, c.values.size * 20);
  assert.ok(Math.abs(t[0] - (bw * 20 - c.bg_size[0])) < 1e-6 && Math.abs(t[1] - (bh * 20 - c.bg_size[1])) < 1e-6, String(t));
});

test("사람 크기 · 위치를 움직이는 동안의 실루엣 자리 · 상자 = 엔진 run.place가 낸 값", () => {
  const res = { n: 512, box: [201, 126, 307, 424], bg_size: [1280, 720], place: { k: 0.820312, t: [47.551, 300.098] }, values: { size: 0.35 } };
  for (const [[x, y, size], box, k, t] of [  // run.place(선 사람 실루엣, 1280 × 720)의 답. 화면보다 큰 사람 · 가장자리까지
    [[0.2, 0.9, 0.35], [212.5, 403.5, 299.5, 648], 0.820312, [47.551, 300.098]],
    [[0.7, 0.5, 0.6], [821.5, 0, 970.5, 419.1], 1.406249, [539.016, -176.984]],
    [[0, 1, 0.05], [0, 685.1, 12.4, 720], 0.117187, [-23.996, 669.871]],
    [[1, 0, 0.9], [1056.4, 0, 1280, 628.6], 2.109374, [632.977, -265.226]],
    [[0.3, 0.8, 3], [11.3, -275.1, 756.7, 1820.2], 7.031246, [-1398.921, -1157.984]],
    [[0.5, 0, 10], [-602.2, -6264.4, 1882.2, 720], 23.437486, [-5301.903, -9206.275]]]) {
    const p = paste(res, { x, y, size });
    const at = [t[0] + 0.5 - k / 2, t[1] + 0.5 - k / 2, k * 512];  // 엔진의 t는 화소 가운데 기준, 캔버스는 화소 모서리 기준
    for (const [a, b] of [...p.at.map((v, i) => [v, at[i]]), ...p.box.map((v, i) => [v, box[i]])]) {
      assert.ok(Math.abs(a - b) < 0.06, `${[x, y, size]}: ${p.at} ${p.box}`);
    }
  }
});

test("실루엣 색: 흰 곳은 엔진 합성과 같은 파랑 절반, 검은 곳은 투명", () => {
  const d = new Uint8ClampedArray([255, 255, 255, 255, 0, 0, 0, 255]);
  tint(d);
  assert.deepEqual([...d.slice(0, 4), d[7]], [0, 128, 255, 127, 0]);
});

test("사람 보기 자리: 실루엣 상자 가운데, 캔버스 비율 그대로 상자를 1.3배로 덮는다(렌더 px)", () => {
  assert.deepEqual(around([100, 100, 200, 300], 512, 512), [20, 70, 260, 260]);  // 선 사람: 높이 200 × 1.3
  for (const [box, W, H] of [[[100, 100, 200, 300], 1280, 720], [[0, 0, 400, 100], 1280, 720], [[0, 0, 400, 100], 512, 512]]) {
    const [x, y, w, h] = around(box, W, H), bw = box[2] - box[0], bh = box[3] - box[1];
    assert.ok(Math.abs(w / h - W / H) < 1e-9 && Math.abs(Math.min(w / bw, h / bh) - 1.3) < 1e-9, String([x, y, w, h]));  // 캔버스 비율, 맞닿는 쪽이 1.3배
    assert.ok(Math.abs(x + w / 2 - (box[0] + box[2]) / 2) < 1e-9 && Math.abs(y + h / 2 - (box[1] + box[3]) / 2) < 1e-9);
  }
});

test("방향판 고리: 0°는 아래(카메라 쪽) · 90°는 오른쪽, 누른 자리 -> 각 · 고리에서 떨어진 정도, 5° 눈금", () => {
  const near = (a, b) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-9, `${a} ${b}`);
  const c = [0, 1].map((i) => (ringAt(90)[i] + ringAt(270)[i]) / 2), down = ringAt(0), right = ringAt(90);
  near(down, [c[0], down[1]]);
  near(right, [right[0], c[1]]);
  assert.ok(down[1] > c[1] && right[0] > c[0] && ringAt(180)[1] < c[1]);
  near(ringAt(40, 0), c);  // k = 0이면 고리 가운데
  for (const a of [0, 5, 75, 90, 200, 355]) {
    for (const k of [0.6, 1]) {
      const p = ringDeg(...ringAt(a, k));
      assert.ok(Math.abs(p.deg - a) < 1e-6 && Math.abs(p.r - k) < 1e-9, `${a} ${k} ${p.deg} ${p.r}`);
    }
  }
  assert.deepEqual([72.4, 72.6, 357.4, 357.6, -3, 361, 725].map(snap), [70, 75, 355, 0, 355, 0, 5]);
});

test("사람 보기로 다시 투영한 점은 카메라까지의 깊이를 함께 준다(방향판 사람의 앞뒤): 0°는 코가 카메라 쪽, 180°는 뒤쪽", () => {
  const b = F.b, depth = (head) => live(b, b.values, { ...b.values, head, pitch: 20 }, true).kp.map((p) => p[2]);
  const turned = depth(b.values.head + 180), kept = depth(b.values.head), gap = (d) => d[0] - d[15];
  assert.ok(kept.every((d) => d > 0) && gap(kept) * gap(turned) < 0, `${gap(kept)} ${gap(turned)}`);
});
