// 조각 63: 요약 카드의 글을 보이는 모양 그대로 고치기. 글 칸으로 바꾸지 않고
// contenteditable로 친 뒤 화면 요소에서 파일 글을 되만든다. 고치지 않은 줄은 파일의 글자 그대로 쓴다. 글은 글자 노드로만 넣는다(md.js build)
import { md, build, cells as split } from "/static/md.js";

const KV = /^- +([^:]{1,20}): *(.*)$/;
const BUL = /^[-*+] +(.*)$/;  // 이름 없는 글머리(목차 절, 조각 67)
const SUBL = /^(\s+(?:[-*+] +)?)(.*)$/;  // 들여쓴 줄: [앞 표시, 글]
const LIST = new Set(["UL", "OL"]);
const BLOCK = new Set(["P", "DIV", "H3", "H4", "PRE", "BLOCKQUOTE", "HR", "TABLE", "LI", "UL", "OL"]);
const one = (s) => s.replace(/\s*\n\s*/g, " ").trim();
const kids = (n) => [...n.childNodes];

export function parts(v) {  // 긴 값(50자 넘음)의 괄호 밖 ` · ` 나열을 낱개로(조각 56). 3개 안 되면 통째로
  // ponytail: `·`은 '와'로도 쓰여(봄 · 가을 행사) 띄어 쓰지 않은 한 낱말은 뒤와 붙임. 덜 나눌 뿐 글은 그대로
  if (v.length <= 50) return [v];
  const out = [""];
  for (let i = 0, depth = 0, word = ""; i < v.length; i++) {  // word: 마지막 ` · ` 뒤 글
    depth = Math.max(0, depth + "([".includes(v[i]) - ")]".includes(v[i]));
    if (!depth && v.startsWith(" · ", i)) {
      if (/\s/.test(word)) out.push("");
      else out[out.length - 1] += " · ";
      word = "";
      i += 2;
    } else {
      out[out.length - 1] += v[i];
      word += v[i];
    }
  }
  return out.length < 3 ? [v] : out;
}

// 화면 요소 -> 글 ----------------------------------------------------------------
function raw(n, plain) {  // 요소 안의 글: 굵게 · 코드 표시를 되살리고(plain이면 글자만) 줄 바꿈은 \n. nbsp는 편집기가 넣은 빈칸
  let out = "";
  for (const k of kids(n)) {
    if (k.nodeType === 3) out += k.data.replace(/\u00a0/g, " ");
    else if (k.tagName === "BR") out += "\n";
    else if (k.nodeType === 1) {
      const t = raw(k, plain), q = plain || !t.trim() ? "" : /^(STRONG|B)$/.test(k.tagName) ? "**" : k.tagName === "CODE" ? "`" : "";
      out += (BLOCK.has(k.tagName) && out && !out.endsWith("\n") ? "\n" : "") + q + t + q;
    }
  }
  return out;
}
const rawOf = (n, plain) => raw(n, plain).replace(/\n+$/, "");  // 끝 줄 바꿈은 편집기의 빈 줄 자리

function leaves(box) {  // 한 덩이로 다시 쓰는 요소들(차례대로): 목록은 항목마다, 덩이 밖에 흩어진 글은 모아 문단 하나
  const out = [];
  let loose = null;
  const walk = (n, list) => {
    for (const k of kids(n)) {
      const tag = k.tagName;
      if (LIST.has(tag)) loose = null, walk(k, k);
      else if (BLOCK.has(tag)) {
        loose = null;
        if (tag === "DIV" && kids(k).some((x) => BLOCK.has(x.tagName))) walk(k, null);  // 표를 감싼 칸
        else out.push({ el: k, list });
      } else {
        if (!loose) out.push(loose = { el: { childNodes: [] }, list });
        loose.el.childNodes.push(k);
      }
    }
    loose = null;
  };
  walk(box, null);
  return out;
}
const kept = new WeakMap();  // 표 칸 -> [파일 글, 그릴 때의 글]: 고치지 않은 칸은 파일 글자 그대로(조각 89)
const cell = (c) => rawOf(c).trim().replace(/[ \t]*\n[ \t]*/g, "<br>");  // 칸 안 줄바꿈은 <br>
const row = (tr) => `| ${kids(tr).map((c) => { const t = cell(c), o = kept.get(c); return o?.[1] === t ? o[0] : t; }).join(" | ")} |`;
function write({ el, list }, src = "") {  // 덩이 하나의 글. src: 그 덩이의 파일 글(표시 꼴을 이어 씀)
  const tag = el.tagName, t = rawOf(el, tag === "PRE");
  if (tag === "HR") return "---";
  if (tag === "TABLE") {
    const trs = kids(el).flatMap(kids), line = src.split("\n")[1] || `|${"---|".repeat(kids(trs[0]).length)}`;
    return [row(trs[0]), line, ...trs.slice(1).map(row)].join("\n");
  }
  if (!t.trim()) return "";
  if (tag === "PRE") {
    const f = src.split("\n");
    return `${f[0] || "```"}\n${t}\n${f.length > 1 && /^\s*(`{3,}|~{3,})\s*$/.test(f.at(-1)) ? f.at(-1) : "```"}`;
  }
  if (list) return (list.tagName === "UL" ? "- " : "") + t.replace(/\n(?![ \t])/g, "\n  ");
  if (tag === "BLOCKQUOTE") return t.replace(/^/gm, "> ");
  if (tag === "H3" || tag === "H4") return `${src.match(/^#+/)?.[0] || "###"} ${one(t)}`;
  return t;
}

// 카드 글을 그리고 고치는 칸을 단다 ---------------------------------------------------
function prose(box, body) {  // 마크다운 카드: 그린 덩이마다 파일 글 · 뒤 빈 줄 · 다음 덩이를 적어 둔다
  const at = new Map(), made = new Map(), lines = body.split("\n");
  build(md(body, at), box, made);
  const old = new Map(), first = leaves(box);
  first.forEach((x, i) => {
    const span = at.get(made.get(x.el)), next = first[i + 1], to = next && at.get(made.get(next.el))[0];  // [첫 줄, 끝 줄 다음]
    const src = lines.slice(...span).join("\n");
    if (x.el.tagName === "TABLE") {
      const rows = src.split("\n").filter((_, i) => i !== 1).map(split);
      kids(x.el).flatMap(kids).forEach((tr, i) => kids(tr).forEach((c, j) => kept.set(c, [rows[i][j], cell(c)])));
    }
    old.set(x.el, { src, was: write(x, src), next: next?.el, gap: next ? "\n".repeat(to - span[1] + 1) : "" });
  });
  const now = () => {
    const all = leaves(box).map((x) => ({ ...x, o: old.get(x.el) })).map((x) => ({ ...x, t: write(x, x.o?.src) })).filter((x) => x.t);
    return all.map((x, i) => {
      const next = all[i + 1], t = x.o && x.t === x.o.was ? x.o.src : x.t;
      return t + (!next ? "" : x.o?.next === next.el ? x.o.gap : x.list && x.list === next.list ? "\n" : "\n\n");
    }).join("");
  };
  const start = now();
  return () => { const t = now(); return t === start ? body : t; };
}
const make = (tag, text = "", cls = "") => {
  const e = document.createElement(tag);
  if (text) e.append(document.createTextNode(text));
  if (cls) e.className = cls;
  return e;
};
// `- 이름: 값` 줄 카드: 값마다 고치는 칸, 이름은 그대로. rows: 줄 번호 -> [줄, 이름(없으면 null), 값], subs: 줄 번호 -> 그 아래 들여쓴 줄
// (조각 67: 들여쓴 줄은 값 아래 목록, 항목마다 앞 표시 그대로). opt.label(이름) = 보이는 이름, opt.cell(이름, 값) = 읽기만 칸 요소
// from: 줄 번호 -> 그 아래 `  - 근거: 값`의 값들(조각 106, 읽기만: opt.cell이 그림)
function table(box, lines, rows, subs, from, on, opt) {
  const dl = make("dl", "", "dkv"), cells = [];
  rows.forEach((m, i) => {
    const name = m[1] ? opt.label?.(m[1]) ?? m[1] : "", dd = make("dd", "", m[1] ? "" : "full"), fixed = m[1] && opt.cell?.(m[1], m[2]);
    if (m[1]) {
      const dt = make("dt", name);
      if (m[1].startsWith("근거")) dt.className = dd.className = "dim";  // 확인용 줄은 흐리게
      dl.append(dt);
    }
    dl.append(dd);
    const kids = subs.get(i) || [], refs = from.get(i) || [], v = (kids.length || refs.length) && !fixed ? make("div", "", "v") : dd;
    if (fixed) dd.append(fixed);
    else {
      const list = m[1] ? parts(m[2]) : [m[2]];  // 이름 없는 줄(장 구상)은 나누지 않음
      if (list.length > 1) {
        const ul = make("ul");
        ul.append(...list.map((x) => make("li", x)));
        v.replaceChildren(ul);
      } else if (m[2]) v.append(document.createTextNode(m[2]));
      if (v !== dd) dd.append(v);
      const value = () => leaves(v).map((x) => one(rawOf(x.el, true))).filter(Boolean).join(" · ");
      const was = value();
      cells.push({ at: [i], text: () => { const t = value(); return t === was ? m[0] : m[0].slice(0, m[0].length - m[2].length) + t; } });
      on?.(v, name, true);
    }
    for (const x of refs) {
      const d = make("div", "", "dim");
      d.append(opt.cell?.("근거", x) || document.createTextNode(`근거: ${x}`));
      dd.append(d);
    }
    if (!kids.length) return;
    const ul = make("ul", "", "sub"), src = new Map();
    for (const { line } of kids) {
      const { 1: mark, 2: t } = line.match(SUBL), li = make("li");
      build(md(t)[0]?.tag === "p" ? md(t)[0].kids : [t], li);
      src.set(li, { line, mark, was: rawOf(li) });
      ul.append(li);
    }
    dd.append(ul);
    cells.push({ at: kids.map((x) => x.i), text: () => {
      let mark = kids[0].line.match(SUBL)[1];
      return [...ul.childNodes].filter((li) => li.tagName === "LI").map((li) => {
        const o = src.get(li), t = one(rawOf(li));
        if (o) mark = o.mark;
        return !t ? null : o && t === o.was ? o.line : mark + t;
      }).filter((x) => x !== null).join("\n") || null;
    } });
    on?.(ul, `${name} 목록`, false);
  });
  box.append(dl);
  return () => {
    const fresh = new Map();
    for (const c of cells) {
      const t = c.text();
      c.at.forEach((i, k) => fresh.set(i, k ? null : t));
    }
    return lines.map((x, i) => fresh.has(i) ? fresh.get(i) : x).filter((x) => x !== null).join("\n");
  };
}

export function edit(h, label, flat, input, blur) {  // 요소 하나를 그 자리에서 고치는 칸으로. flat: 한 줄 값
  h.contentEditable = "true";
  h.role = "textbox";
  h.ariaMultiLine = "true";
  h.ariaLabel = `${label} 고치기`;
  h.spellcheck = false;
  h.addEventListener("beforeinput", (e) => guard(e, flat));
  h.addEventListener("input", (e) => {
    if (e.inputType === "insertParagraph") number();
    input();
  });
  h.addEventListener("blur", blur);
  h.addEventListener("paste", (e) => paste(e, flat));
  h.addEventListener("drop", (e) => e.preventDefault());  // 끌어다 놓기는 꾸밈까지 들어와 막는다
}
export const linesOf = (h) => rawOf(h, true);  // 문단마다 한 줄(조각 85 장 글)
export const lineOf = (h) => one(rawOf(h, true));  // 한 줄 값 칸의 글

// on = {label, input(고친 글), blur()}면 고치는 칸, 없으면 읽기만. opt.kv: true면 늘 이름-값 칸(이름 없는 글머리 · 들여쓴 줄도),
// false면 늘 글, 없으면 이름-값 줄만일 때 칸(조각 67)
export function fill(box, body, on, opt = {}) {
  const lines = body.split("\n"), rows = new Map(), subs = new Map(), from = new Map();
  let row = -1, ok = opt.kv !== false;
  lines.forEach((x, i) => {
    const b = opt.kv && x.match(BUL), m = (!b?.[1]?.startsWith("[") && x.match(KV)) || (b && [x, null, b[1]]);  // `[n] 장 제목: …`은 이름이 아님
    const ref = row >= 0 && opt.kv && x.match(/^\s+- 근거(?: 자료)?: *(\S.*)$/);
    if (ref) from.set(row, [...from.get(row) || [], ref[1]]);
    else if (m) rows.set(row = i, m);
    else if (/^\s+\S/.test(x) && row >= 0 && opt.kv) subs.set(row, [...subs.get(row) || [], { i, line: x }]);
    else if (x.trim()) ok = false;
  });
  let text = null;
  const host = (h, name, flat) => edit(h, `${on.label}${name ? ` · ${name}` : ""}`, flat, () => on.input(text()), on.blur);
  box.replaceChildren();
  if (ok && rows.size > (opt.kv ? 0 : 1)) text = table(box, lines, rows, subs, from, on ? host : null, opt);
  else {
    text = prose(box, body);
    if (on) host(box, "", false);
  }
}

// 치는 동안: 항목 나누기 · 합치기 · 되돌리기는 브라우저가 한다. 모양이 풀리는 것만 막는다 ------------------
const item = () => {  // 커서가 있는 글머리 항목
  const n = getSelection()?.anchorNode;
  return (n?.nodeType === 1 ? n : n?.parentElement)?.closest("li") || null;
};
function atStart(li) {  // 커서가 항목 맨 앞
  const s = getSelection();
  if (!s.isCollapsed) return false;
  const r = document.createRange();
  r.selectNodeContents(li);
  r.setEnd(s.anchorNode, s.anchorOffset);
  return !r.toString();
}
function guard(e, flat) {  // flat: 값 칸(한 줄 글 또는 글머리)
  const t = e.inputType, li = item(), empty = li && !li.textContent.trim();
  if (t.startsWith("format") || t === "insertHorizontalRule" || t.endsWith("List")) return e.preventDefault();
  if (t === "insertLineBreak" && flat) return e.preventDefault();
  if (t === "insertParagraph" && (li ? empty : flat)) return e.preventDefault();  // 빈 항목에서 Enter는 목록을 빠져나간다
  if (t.startsWith("delete") && t.endsWith("Backward") && li && !li.previousElementSibling && atStart(li)) {  // 첫 항목 맨 앞: 글머리가 풀린다
    e.preventDefault();
    if (empty && li.nextElementSibling) document.execCommand("forwardDelete");  // 빈 첫 항목은 지운다
  }
}
export function fresh(box, list) {  // 글을 다 지운 칸은 새로 시작(지운 자리에 소제목 · 메모 꼴이 남는다): list면 빈 글머리, 아니면 문단. 명령이라 Ctrl+Z로 돌아간다
  const bare = (s) => s.replace(/\s/g, "");
  const start = (e) => {  // 명령 안에서 난 input에서는 브라우저가 다른 명령을 받지 않으므로 wipe가 따로 부른다
    const all = leaves(box), x = all.at(0);
    if (all.length !== 1 || x.list || e.inputType?.startsWith("history") || !(list ? /^(P|DIV|H3|H4|BLOCKQUOTE)$/ : /^(H3|H4|BLOCKQUOTE)$/).test(x.el.tagName) || lineOf(x.el)) return;
    document.execCommand("formatBlock", false, "div");
    if (list) document.execCommand("insertUnorderedList");
  };
  box.addEventListener("input", start);
  const wipe = (e) => {  // 모두 고르고 바로 치거나 붙이면 먼저 지운다. 한글 조합은 시작되면 막을 수 없어 그 전 keydown(229)에서
    if (e.type === "keydown" ? e.keyCode !== 229 : e.type === "beforeinput" && e.inputType !== "insertText") return;
    const s = getSelection();
    if (s.isCollapsed || bare(s.toString()) !== bare(box.textContent)) return;
    document.execCommand("delete");
    start(e);
  };
  box.addEventListener("keydown", wipe);
  box.addEventListener("beforeinput", wipe);
  box.addEventListener("paste", wipe, true);
}
function number() {  // 번호 목록의 새 항목: 앞 번호 다음. ponytail: 뒤 번호는 다시 매기지 않음
  const li = item(), m = li?.parentElement.tagName === "OL" && li.previousElementSibling?.textContent.match(/^(\d+)([.)]) /);
  if (m && !/^\d+[.)] /.test(li.textContent)) document.execCommand("insertText", false, `${+m[1] + 1}${m[2]} `);
}
function paste(e, flat) {  // 글자만. 글머리 안이면 줄마다 항목(앞의 글머리 표시는 뗌), 한 줄 값이면 한 줄로
  e.preventDefault();
  const li = item(), text = (e.clipboardData?.getData("text/plain") || "").replace(/\r\n?|\v/g, "\n");  // \v: PowerPoint의 Shift+Enter
  const rows = li ? text.split("\n").map((x) => x.replace(/^\s*[-*+•] +/, "").trimEnd()).filter(Boolean) : flat ? [one(text)] : text.trimEnd().split("\n");
  rows.forEach((x, i) => {
    if (i) document.execCommand("insertParagraph");
    if (x) document.execCommand("insertText", false, x);
  });
}
