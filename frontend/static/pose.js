// 조각 7 · 6-2: 합성 탭의 순수 계산(화면 요소를 쓰지 않는다). 엔진 결과(run.py) 칸만 읽는다
// groups(): 자세 3단계 묶음, jointList(): 관절 칸 묶음, handles() · hit(): 끌 관절 점, toBg(): 렌더 px -> 배경 px,
// live(): 보기 · 위치 칸을 바꾸는 동안의 17점(결과 kp3를 엔진과 같은 카메라 식으로 다시 투영, 서버 일 없음),
// around(): 사람 보기(깊이 그림)의 기본 자리, ringAt() · ringDeg() · snap(): 조건 칸 몸 방향판
const rad = (d) => d * Math.PI / 180;
const bounds = (pts) => [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])),
  Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];

// 자세 이름표 "누움 · 등대고" -> 앞말 "누움"으로 묶고 뒷말 "등대고"가 세부(없으면 ""), 세 번째 말이 방향(옆으로의 왼쪽 · 오른쪽). 묶음 · 세부 순서는 등록표 순서
export function groups(options, labels) {
  const out = [];
  for (const value of options) {
    const words = String(labels[value] ?? value).split(" · "), name = words[0];
    let g = out.find((x) => x.name === name);
    if (!g) out.push((g = { name, items: [] }));
    g.items.push({ value, sub: words[1] || "", way: words[2] || "" });
  }
  return out;
}

// 관절 칸(비울 수 있는 수 칸) -> [{joint, label, part, side, keys}](part 부위 · side 왼쪽/오른쪽, 좌우가 없으면 ""). 축 칸 "shoulder_l_0"은 관절 "shoulder_l"로 묶고,
// 관절 이름은 축 이름표들의 같은 앞말(한 축이면 끝 낱말을 뺀 것: "왼쪽 팔꿈치 굽힘" -> "왼쪽 팔꿈치")
export function jointList(fields) {
  const out = [];
  for (const [key, f] of Object.entries(fields)) {
    if (f.type !== "float" || !f.optional) continue;
    const joint = key.replace(/_\d$/, "");
    let j = out.find((x) => x.joint === joint);
    if (!j) out.push((j = { joint, labels: [], keys: [] }));
    j.keys.push(key);
    j.labels.push(f.label.split(" "));
  }
  return out.map(({ joint, labels, keys }) => {
    let n = labels.length > 1 ? 0 : labels[0].length - 1;
    while (labels.length > 1 && labels.every((w) => w[n] !== undefined && w[n] === labels[0][n])) n += 1;
    const words = labels[0].slice(0, n), sided = /_[lr]$/.test(joint) ? 1 : 0;
    return { joint, label: words.join(" "), part: words.slice(sided).join(" "), side: sided ? words[0] : "", keys };
  });
}

// 관절 각 v <-> 막대 자리 p: 0도(정자세)가 0(막대 가운데), 범위의 두 끝이 -1 · 1. 양쪽 범위가 달라도(-60 ~ 180) 가운데는 0도
export const toBar = (v, lo, hi) => v / (v < 0 ? -lo : hi);
export const fromBar = (p, lo, hi) => p * (p < 0 ? -lo : hi);

// 끌 수 있는 점(결과 drag의 점) 중 화면 안(보임 1 · 2). 얼굴은 코 하나만(눈 · 귀는 코와 같은 목을 돌린다). 자리 = kp의 px
// (기본 배경 px, 사람 보기는 res.kp = 렌더 px)
export function handles(res, kp = res.kp_bg) {
  return Object.keys(res.drag || {}).filter((name) => !/_(eye|ear)$/.test(name)).flatMap((point) => {
    const p = kp[res.kp_names.indexOf(point)];
    return p && p[2] > 0 ? [{ point, xy: [p[0], p[1]] }] : [];
  });
}

// xy에서 반지름 r 안의 가장 가까운 점 이름(없으면 null)
export function hit(list, xy, r) {
  let best = null, d = r;
  for (const h of list) {
    const e = Math.hypot(h.xy[0] - xy[0], h.xy[1] - xy[1]);
    if (e <= d) {
      best = h.point;
      d = e;
    }
  }
  return best;
}

// 위치 칸 v(0 ~ 1) -> 사람 자리(배경 px). a ~ b = 화면 안에 다 들어오는 자리, L = 배경 폭 · 높이. 사람이 화면보다 크면(a > b) 0 ~ 1이
// 사람의 한 끝 ~ 다른 끝(늘 화면을 덮음). 엔진 run.seat와 같은 식
export const seat = (v, a, b, L) => (a <= b ? Math.min(Math.max(v * L, a), b) : b + v * (a - b));

// 사람 크기가 size일 때 위치 칸 x · y의 0 ~ 1에 해당하는 배경 px(Shift+끌기가 손가락을 그대로 따라가게)
export function travel(res, size) {
  const r = size / res.values.size, b = res.box_bg;
  return [0, 1].map((i) => {
    const s = (b[i + 2] - b[i]) * r, L = res.bg_size[i];
    return res.placed && s > L ? s - L : L;
  });
}

// 렌더 px -> 배경(= preview.png) px: 배경 = 렌더 × k + t
export const toBg = (res, p) => [p[0] * res.place.k + res.place.t[0], p[1] * res.place.k + res.place.t[1]];

// res = 지난 결과, was = 그 결과의 칸 값, now = 지금 칸 값 -> {kp: 17점 배경 px, box}(render면 렌더 px와 카메라까지 깊이: 사람 보기)
// 엔진(kin.camera · project)과 같은 식: 몸은 골반 둘레로 몸 방향만큼 돌고, 카메라는 골반을 내려다보는 각 · 거리에서 본다.
// 배경이 없으면 렌더가 곧 그림이라 정확하다. 배경이 있으면 붙이는 자리(실루엣 상자 아래 가운데)를 관절 상자 아래 가운데로
// 어림해 자리(seat) 차만큼 옮기고 size 비로 키운다(실제 엔진 값과 사람 긴 변의 몇 % 차이, 손을 떼면 엔진 그림)
export function live(res, was, now, render = false) {
  const cam = res.camera, c = cam.c, a = rad(now.head - was.head), p = rad(now.pitch);
  const D = cam.dist_m / was.dist * now.dist, f = cam.f / was.dist * now.dist;  // 거리(m) · 초점(px)은 dist에 비례
  const ca = Math.cos(a), sa = Math.sin(a), fy = Math.cos(p), fz = -Math.sin(p);  // 시선 = (0, fy, fz), 화면 아래 = (0, fz, -fy)
  const uv = res.kp3.map((q) => {
    const x = ca * q[0] - sa * q[1], y = sa * q[0] + ca * q[1] + D * fy, z = q[2] + D * fz, d = y * fy + z * fz;
    return [f * x / d + c, f * (y * fz - z * fy) / d + c, d];
  });
  if (!res.placed || render) return { kp: uv, box: bounds(uv) };
  const k = res.place.k * now.size / was.size, b0 = bounds(res.kp), b1 = bounds(uv);
  const at = toBg(res, [(b0[0] + b0[2]) / 2, b0[3]]);
  const b = res.box_bg, W = res.bg_size[0], H = res.bg_size[1];
  const foot = (v) => {
    const r = v.size / was.size, w = (b[2] - b[0]) * r, h = (b[3] - b[1]) * r;
    return [seat(v.x, w / 2, W - w / 2, W), seat(v.y, h, H, H)];
  };
  const to = foot(now), from = foot(was), ax = at[0] + to[0] - from[0], ay = at[1] + to[1] - from[1];
  const kp = uv.map((q) => [ax + (q[0] - (b1[0] + b1[2]) / 2) * k, ay + (q[1] - b1[3]) * k]);
  return { kp, box: bounds(kp) };
}

// 실루엣(mask.png, 렌더 px)을 칸 값 now의 크기 · 위치로 배경에 붙이는 자리 at [x, y, 변]과 실루엣 상자 box(배경 px). 크기 · 위치는 다시
// 렌더하지 않고 늘이고 옮기는 것뿐이라 엔진 그림과 같은 자리다(run.place와 같은 식, t만 화소 모서리 기준)
export function paste(res, now) {
  const x0 = res.box[0], y0 = res.box[1], x1 = res.box[2], y1 = res.box[3], W = res.bg_size[0], H = res.bg_size[1], k = res.place.k * now.size / res.values.size;
  const w = k * (x1 - x0), h = k * (y1 - y0), x = seat(now.x, w / 2, W - w / 2, W), y = seat(now.y, h, H, H);
  return { at: [x - k * (x0 + x1) / 2, y - k * y1, k * res.n], box: [x - w / 2, y - h, x + w / 2, y] };
}

// 흑백 실루엣 화소(RGBA) -> 엔진 합성과 같은 파랑 절반, 빈 곳 투명
export function tint(d) {
  const px = new Uint32Array(d.buffer);  // 한 화소 = A B G R(리틀 엔디언)
  px.set(px.map((v) => (v & 255) >> 1 << 24 | 0xff8000));
}

// 사람 보기의 기본 자리 [x, y, w, h](렌더 px): 실루엣 상자 box 가운데에 캔버스 비율(W / H) 그대로, 상자를 1.3배로 덮는다.
// 렌더 밖으로 나가도 자르지 않는다(깊이 그림 밖은 검게 칠함)
export function around(box, W, H) {
  const w = Math.max(box[2] - box[0], (box[3] - box[1]) * W / H) * 1.3, h = w * H / W;
  return [(box[0] + box[2]) / 2 - w / 2, (box[1] + box[3]) / 2 - h / 2, w, h];
}

// 방향판(조건 칸 몸 방향): 눕힌 고리 위의 자리(판 폭 · 높이의 비율, k = 고리 1 · 가운데 0). 0°는 아래(카메라 쪽),
// 90°는 오른쪽(몸 방향 90이면 몸 앞이 그림 오른쪽)
const RING = { x: 0.5, y: 0.535, w: 0.433, h: 0.36 };
export const ringAt = (deg, k = 1) => [RING.x + k * RING.w * Math.sin(rad(deg)), RING.y + k * RING.h * Math.cos(rad(deg))];
export function ringDeg(fx, fy) {  // 누른 자리 -> 각 deg(0 이상 360 미만) · 고리에서 떨어진 정도 r(고리 위 = 1)
  const x = (fx - RING.x) / RING.w, y = (fy - RING.y) / RING.h;
  return { deg: (Math.atan2(x, y) * 180 / Math.PI + 360) % 360, r: Math.hypot(x, y) };
}
export const snap = (deg) => ((Math.round(deg / 5) * 5) % 360 + 360) % 360;  // 5° 눈금
