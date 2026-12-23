// 조각 85: 디자인 칸의 장 그림 위에서 글을 바로 고치기. 장은 PPT를 찍은 그림이라 서버가 준 글상자
// 자리(GET /api/runs/<id>/slides)에 고치는 칸을 겹친다. 평소에는 글이 안 보이고(그림 그대로), 고치는 동안과 새 그림이 올 때까지만 그림의 바탕색 위에 보인다.
// 칸을 벗어나면 저장: 서버가 그 글을 PPT에 넣고 그림 · PDF를 다시 뽑는다(6초쯤, 그 사이 고친 것은 모아서 다음에)
import { edit, linesOf } from "/static/inplace.js";
import { el } from "/static/jobs.js";

const box = document.getElementById("doc-txt"), img = document.getElementById("doc-big-img");
const pend = new Map();  // 저장할 것: 실행|버전|장|자리 -> {run, version, s, k, old, new, lost [보냈지만 답을 못 받은 글]}
const told = new Map();  // 실행|버전 -> {state 상태 글, text 까닭, left 다시 보일 횟수(없으면 늘)}: 저장 뒤 칸을 다시 그리면 제목 줄 · 오류 줄이 비워져 다시 적는다
const long = new Map();  // 실행|버전 -> 고친 뒤 글이 넘치는 장들: 다른 장을 고쳐도 알림이 남게
const miss = new Map();  // 실행|버전 -> 다시 만들며 빠진 고친 글
let ui = null;  // docs.js가 준 것: send · refused · say · state · run(지금 보는 실행)
let at = null, page = 0, pages = null;  // 보이는 것 {run, version, job} · 장 차례 · 그 버전의 글상자
let turn = 0, busy = null, sending = new Set(), dirty = false, late = false, unread = false;  // unread: 장 글을 못 받았다고 알림 · sending: 보내는 중인 자리 · dirty: 치는 중(벗어나기 전) · late: 고치는 동안 새 그림이 와서 아직 다시 그리지 못함

const where = (a) => `${a.run}|${a.version}`;
const same = (a, b) => a && b && where(a) === where(b);
const keyOf = (a, s, k) => `${where(a)}|${s}|${k}`;
const said = (s, k) => pages?.[s - 1]?.find((b) => b.k === k)?.ps.map((p) => p.t).join("\n");
const typing = () => box.contains(document.activeElement);

export const setup = (x) => { ui = x; };
export const waiting = () => pend.size > 0 || dirty;
function tell(a, state, text, left = 0) {
  told.set(where(a), { state, text, left });
  if (at && !same(a, at)) {  // 다른 버전을 보는 사이 끝난 저장: 못 넣은 까닭만 어느 버전인지 붙여서
    if (a.run === ui.run() && text) ui.say([`버전 ${a.version}: ${text}`, ...notes(at)].join(" · "));
  } else if (a.run === ui.run()) retell(a);
}
function notes(a) {
  const over = [...long.get(where(a)) || []].sort((x, y) => x - y), gone = miss.get(where(a)) || [];
  return [...over.length ? [`${over.join(", ")}장: 글이 자리보다 깁니다`] : [],
    ...gone.length ? [`고친 글 빠짐: ${gone.slice(0, 3).join(", ")}${gone.length > 3 ? ` 외 ${gone.length - 3}곳` : ""}`] : []];
}
function retell(a) {
  const t = told.get(where(a));
  if (t?.state) ui.state(t.state);
  ui.say([...t?.text ? [t.text] : [], ...notes(a)].join(" · "));
}

export async function show(target, i) {  // target null = 고칠 수 없음(도는 중 · 문서). 고친 뒤에는 새 그림이 다 온 다음 칸을 다시 그린다
  const other = !same(target, at), moved = i !== page || other, stale = other || !at?.job || target.job !== at.job;
  page = i;
  at = stale && target ? { ...target, job: "" } : target;  // 장 글을 받은 뒤에야 그 작업으로: 받는 사이 장을 옮기면 다시 받게
  const my = ++turn;
  if (moved) box.replaceChildren();
  if (other) pages = null;
  if (!target) return;
  const t = told.get(where(target));
  if (t || notes(target).length) retell(target);
  if (t) {  // 버린 글의 까닭은 장 글 · 새 그림을 다시 받는 동안만: 다음에 열 때 또 보이지 않게
    if (t.left && !(t.left -= 1)) told.delete(where(target));
  }
  if (stale || !pages) {
    const r = await ui.send(`/api/runs/${encodeURIComponent(target.run)}/slides?version=${target.version}`, {}, "", 30000, () => {});
    const d = r?.ok ? await r.json().catch(() => null) : null;  // 고칠 수 없는 옛 버전 · 연결 끊김이면 그림만
    if (my !== turn) return;
    if (Array.isArray(d?.slides)) {
      pages = d.slides;
      at = target;
      const gone = d.lost || [], had = miss.get(where(target)) || [];
      miss.set(where(target), gone);
      if (unread || gone.join() !== had.join()) retell(target);
      unread = false;
    } else if (!pages && ![404, 409].includes(r?.status)) {  // 받아 둔 것이 있으면 그대로 쓴다
      unread = true;
      ui.say("장 글을 불러오지 못했습니다(장을 다시 누르면 다시 받음)");
    }
  }
  await img.decode?.().catch(() => {});
  if (my !== turn) return;
  if (typing()) late = true;
  else draw();
}

function under(b) {  // 글 자리의 바탕색: 그림에서 그 자리에 가장 많은 색
  const c = document.createElement("canvas"), g = c.getContext?.("2d", { willReadFrequently: true });
  if (!g || !img.naturalWidth) return [255, 255, 255];
  c.width = 80;
  c.height = 40;
  g.imageSmoothingEnabled = false;
  g.drawImage(img, b.x * img.naturalWidth, b.y * img.naturalHeight, Math.max(1, b.w * img.naturalWidth), Math.max(1, b.h * img.naturalHeight), 0, 0, 80, 40);
  const d = g.getImageData(0, 0, 80, 40).data, n = new Map();
  let best = 0;
  for (let i = 0; i < d.length; i += 4) {
    const v = d[i] << 16 | d[i + 1] << 8 | d[i + 2];
    n.set(v, (n.get(v) || 0) + 1);
    if (n.get(v) >= (n.get(best) || 0)) best = v;
  }
  return [best >> 16, best >> 8 & 255, best & 255];
}

function draw() {
  late = false;
  box.replaceChildren(...(pages?.[page] || []).map((b) => field(page + 1, b)));
}
function field(s, b) {
  const h = el("div", b.n ? "tx nw" : "tx"), key = keyOf(at, s, b.k), mine = at, was = pend.get(key), first = said(s, b.k);
  h.style.left = `${b.x * 100}%`;
  h.style.top = `${b.y * 100}%`;
  h.style.width = `${b.w * 100}%`;
  h.style.minHeight = `${b.h * 100}%`;
  const lines = (list) => h.replaceChildren(...list.map((t, i) => {
    const p = b.ps[Math.min(i, b.ps.length - 1)], rich = p.r && p.t === t, e = el("p", p.u ? "bu" : "", rich ? "" : t);
    if (rich) {  // 한 줄 안에서 굵게 · 색이 갈리면 조각마다
      e.append(...p.r.map(([x, bold, c]) => {
        const q = el("span", "", x);
        q.style.fontWeight = bold ? "700" : "400";
        if (c) q.style.color = `#${c}`;
        return q;
      }));
    }
    if (!t) e.append(document.createElement("br"));
    e.style.fontSize = `${p.f * 100}cqw`;
    e.style.marginTop = `${p.g * 100}cqw`;
    e.style.fontWeight = p.b ? "700" : "400";
    e.style.textAlign = { c: "center", r: "right" }[p.a] || "left";
    if (p.i) e.style.paddingLeft = `${p.i * 100}cqw`;
    if (p.u) e.dataset.u = p.u;
    if (p.c) e.style.color = `#${p.c}`;
    return e;
  }));
  const on = () => {
    const c = under(b);
    h.style.background = `rgb(${c.join(" ")})`;
    h.style.boxShadow = `0 0 0 4px rgb(${c.join(" ")})`;
    h.style.color = c[0] * 0.3 + c[1] * 0.59 + c[2] * 0.11 > 140 ? "#1F2A37" : "#FFFFFF";  // 글 색을 모르는 상자(테마 색)
    h.classList.add("on");
  };
  lines((was ? was.new : said(s, b.k)).split("\n"));
  if (was) on();
  let begin = null;  // 칸에 들어올 때의 글
  edit(h, `${s}장 글`, false, () => {
    dirty = true;
    if (!h.children.length) lines([""]);  // 다 지워도 글자 꼴이 남게
  }, () => {
    dirty = false;
    const now = linesOf(h);
    if (now === begin && !pend.has(key)) {  // 치지 않음: 그사이 새 글을 받았어도 옛 글로 덮지 않는다
      h.classList.remove("on");
      h.style.background = h.style.boxShadow = "";
      setTimeout(() => { if (late && !typing()) draw(); }, 0);
      return;
    }
    const old = (same(mine, at) ? said(s, b.k) : null) ?? first;
    if (now === old.replace(/\n+$/, "") && !sending.has(key) && !pend.get(key)?.lost?.length) {
      if (pend.delete(key)) {
        tell(mine, "", "");
        ui.state("");
      }
      h.classList.remove("on");
      h.style.background = h.style.boxShadow = "";
    } else {
      pend.set(key, { ...mine, s, k: b.k, new: now, old, lost: pend.get(key)?.lost });
      start();
    }
    setTimeout(() => { if (late && !typing()) draw(); }, 0);  // 옆 칸으로 옮긴 것이면 그 칸을 마친 뒤
  });
  h.addEventListener("focus", () => {
    begin = linesOf(h);
    on();
  });
  h.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    e.preventDefault();
    lines((said(s, b.k) ?? first).split("\n"));  // 고치기 전 글로
    h.blur();
  });
  return h;
}

const start = () => (busy ||= save().finally(() => { busy = null; }));  // 하나 도는 동안 쌓인 것은 이어서 한꺼번에
export async function flush(run = at?.run) {  // 그 실행의 고친 글을 다 저장했는가. 기다리는 사이 치던 글도 저장한다
  let bad;
  do {
    if (typing()) document.activeElement.blur();
    bad = await start();
  } while (typing() && dirty);
  return ![...bad.keys(), ...pend.keys()].some((key) => key.startsWith(`${run}|`));
}
async function save() {  // -> 이번에 못 넣은 것: 자리 -> 까닭
  const bad = new Map(), why = (a) => [...new Set([...bad].filter(([key]) => key.startsWith(`${where(a)}|`)).map(([, t]) => t))].join(" · ");
  const stuck = new Map(), held = (key) => stuck.has(key) && stuck.get(key) === pend.get(key);  // 남겨 둔 못 넣은 글: 다른 글의 저장을 막지 않고, 다시 고치면 보낸다
  let single = false;
  for (;;) {
    const one = [...pend].find(([key]) => !held(key))?.[1];
    if (!one) return bad;
    const list = [...pend].filter(([key, e]) => !held(key) && same(e, one)).slice(0, single ? 1 : 200).map(([key, e]) => [key, { ...e }]);  // 보낸 그대로(그사이 더 고쳐도)
    for (const [key] of list) bad.delete(key);
    tell(one, "저장 중", why(one));
    sending = new Set(list.map(([key]) => key));
    let said_ = "";
    const out = (t) => { said_ = t; };
    const r = await ui.send(`/api/runs/${encodeURIComponent(one.run)}/slides`, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ version: one.version, edits: list.map(([, e]) => ({ s: e.s, k: e.k, old: e.old, new: e.new })) }) },
    "저장하지 못했습니다(연결 확인)", 240000, out);
    sending = new Set();
    if (!r?.ok) {
      if (r) await ui.refused(r, out);
      if (list.length > 1 && [400, 412, 422, 500].includes(r?.status)) {  // 하나 때문에 묶음째 거절된다: 하나씩 다시
        single = true;
        continue;
      }
      const again = r?.status === 412 && pend.get(list[0][0]);
      if (again?.lost?.length) {  // 답을 못 받은 저장이 실은 들어가 있었다: 그 글에서 이어
        again.old = again.lost.pop();
        continue;
      }
      single = false;
      const gone = [404, 409, 412].includes(r?.status);  // 다시 보내도 안 되는 것: 지금 글로 되돌린다
      for (const [key, e] of list) {
        const now = pend.get(key);
        if (!r && now) now.lost = [...now.lost || [], e.new];
        if (gone || (r && now?.new === now?.old)) pend.delete(key);
        else if (now?.new === e.new) stuck.set(key, now);  // 보내는 사이 더 고쳤으면 그 글을 보낸다
        bad.set(key, list.length > 1 || !r ? said_ : `${e.s}장: ${said_}`);
      }
      tell(one, "저장 못 함", why(one), gone ? 2 : 0);
      if (gone && same(one, at)) {  // 장 글을 다시 받아 그린다(다른 칸을 치는 중이면 벗어난 뒤에)
        const a = at;
        at = { ...a, job: "" };
        show(a, page);
      }
      if (!r || gone) document.dispatchEvent(new CustomEvent("docsedited"));  // 저장은 됐거나 다른 곳에서 고쳤을 수 있다: 지금 파일로 다시
      continue;
    }
    const over = (await r.json().catch(() => ({}))).over || [], fine = new Set(list.map(([, e]) => e.s));
    long.set(where(one), new Set([...[...long.get(where(one)) || []].filter((s) => !fine.has(s)), ...over]));
    for (const [key, e] of list) {
      const now = pend.get(key);
      if (now?.new === e.new) pend.delete(key);
      else if (now) {  // 저장하는 사이 더 고쳤거나 되돌린 것
        now.old = e.new;
        now.lost = undefined;
      }
      const b = same(e, at) && pages?.[e.s - 1]?.find((x) => x.k === e.k);
      if (b) b.ps = e.new.split("\n").map((t, i) => ({ ...b.ps[Math.min(i, b.ps.length - 1)], t, r: b.ps[i]?.t === t ? b.ps[i].r : undefined }));  // 바뀐 줄의 조각(r)은 옛 글이라 버린다
    }
    tell(one, "저장됨", why(one));
    document.dispatchEvent(new CustomEvent("docsedited"));  // runs.js: 새 그림 · 받기 파일로 다시
  }
}
