// 마크다운 부분 집합(끝난 답에만): 글 -> 블록 트리. 노드는 {tag, kids}이고 kids는 글자 또는 같은 꼴
// md()는 DOM을 모르고 속성을 만들지 않는다(main.js가 고정 태그로 요소를 만들고 글자는 글자 노드로만 넣는다).
// 공공문서 보기(docs.js · inplace.js)는 아래 build()로 같은 일을 한다(조각 11)
// 줄 단위로 한 번 훑고 겹친 반복이 있는 정규식은 쓰지 않는다(긴 글에서 멈추지 않게)

const node = (tag, kids = []) => ({ tag, kids });
const gap = (ch) => ch === " " || ch === "\t";
const LISTS = new Set(["ul", "ol"]);

function indent(line) {  // 앞 빈칸의 글자 수 k와 칸 수 w(탭은 4칸)
  let k = 0, w = 0;
  for (; gap(line[k]); k++) w += line[k] === "\t" ? 4 : 1;
  return { k, w };
}

// ``` · ~~~ 3개 이상으로 여는 줄(언어 이름은 버림). 앞 빈칸은 0 ~ 3칸, 목록 항목 안(deep)이면 더 깊어도 된다.
// 백틱 울타리 뒤에 백틱이 또 있으면 줄 안 코드
function fenceOf(line, deep) {
  const { k: s, w } = indent(line);
  const c = line[s];
  if ((!deep && w > 3) || (c !== "`" && c !== "~")) return null;
  let e = s;
  while (line[e] === c) e++;
  return e - s >= 3 && !(c === "`" && line.indexOf("`", e) >= 0) ? { c, n: e - s, w } : null;
}

function unindent(line, w) {  // 여는 줄의 칸 수(w)까지만 앞 빈칸을 뗀다(탭은 4칸이라 넘치면 남긴다)
  let k = 0, n = 0;
  while (gap(line[k]) && (n += line[k] === "\t" ? 4 : 1) <= w) k++;
  return line.slice(k);
}

function closes(line, f) {  // 같은 글자로만 된 여는 줄 이상 길이의 줄. 여는 줄보다 3칸 넘게 더 들여쓰면 코드 내용
  const { k, w } = indent(line);
  const t = line.slice(k).trimEnd();
  if (w > f.w + 3 || t.length < f.n) return false;
  for (const ch of t) if (ch !== f.c) return false;
  return true;
}

function heading(line) {  // # 1 ~ 6개 + 빈칸. 폰에서 크지 않게 두 크기
  let n = 0;
  while (n < 7 && line[n] === "#") n++;
  if (n < 1 || n > 6 || !gap(line[n])) return null;
  return node(n <= 2 ? "h3" : "h4", inline(line.slice(n + 1).trim()));
}

function listItem(line) {  // 평평한 목록. 번호 목록은 번호 글자를 그대로 둔다
  if ("-*+".includes(line[0]) && gap(line[1])) return { tag: "ul", text: line.slice(2) };
  let n = 0;
  while (n < 9 && line[n] >= "0" && line[n] <= "9") n++;
  return n && (line[n] === "." || line[n] === ")") && gap(line[n + 1]) ? { tag: "ol", text: line } : null;
}

const isSep = (line) => line.includes("-") && /^[\s|:-]+$/.test(line);

export function cells(line) {  // 표 줄 -> 칸 글들
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|")) t = t.slice(0, -1);
  return t.split("|").map((c) => c.trim());
}
function row(line, tag) {
  return node("tr", cells(line).map((c) => node(tag, inline(c, true))));
}

const TAGS = new Set(["p", "h3", "h4", "pre", "code", "ul", "ol", "li", "blockquote",
  "table", "thead", "tbody", "tr", "th", "td", "hr", "br", "strong"]);

export function build(nodes, parent, made) {  // md() 트리 -> 요소: 고정 태그만, 글자는 글자 노드로, 표는 그 칸 안에서 옆으로 밀린다. made: 요소 -> 노드
  for (const n of nodes) {
    if (typeof n === "string") {
      parent.append(document.createTextNode(n));
      continue;
    }
    const e = document.createElement(TAGS.has(n.tag) ? n.tag : "span");
    made?.set(e, n);
    build(n.kids, e, made);
    if (n.tag === "table") {
      const wrap = document.createElement("div");
      wrap.className = "scroll";
      wrap.append(e);
      parent.append(wrap);
    } else parent.append(e);
  }
}

export function md(text, at) {  // at(Map)을 주면 덩이 · 목록 항목 -> 그 글의 [첫 줄, 끝 줄 다음](조각 63: 고치지 않은 줄을 그대로 두려고)
  const lines = String(text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  const put = (n, from, to) => { out.push(n); at?.set(n, [from, to]); };
  let para = null, from = 0;  // 모으는 문단 줄 · 그 첫 줄
  let item = null;  // 들여쓴 줄을 붙일 목록 항목
  const endItem = () => {
    if (item) item.li.kids = inline(item.text);
    item = null;
  };
  const end = () => {
    if (para) put(node("p", inline(para.join("\n"))), from, from + para.length);
    para = null;
    endItem();
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = fenceOf(line, item !== null || (!para && LISTS.has(out[out.length - 1]?.tag)));
    if (fence) {  // 닫는 줄이 없으면 끝까지
      end();
      const body = [], top = i;
      for (i++; i < lines.length && !closes(lines[i], fence); i++) body.push(unindent(lines[i], fence.w));
      put(node("pre", [node("code", [body.join("\n")])]), top, Math.min(i + 1, lines.length));
      continue;
    }
    if (!line.trim()) {
      end();
      continue;
    }
    if (item && gap(line[0])) {  // 중첩 목록의 들여쓰기 등은 항목에 글자 그대로
      item.text += `\n${line}`;
      at?.set(item.li, [at.get(item.li)[0], i + 1]);
      continue;
    }
    const h = heading(line);
    if (h) {
      end();
      put(h, i, i + 1);
      continue;
    }
    if (/^-{3,}\s*$/.test(line)) {
      end();
      put(node("hr"), i, i + 1);
      continue;
    }
    if (line[0] === "|" && i + 1 < lines.length && isSep(lines[i + 1])) {  // 표: 둘째 줄이 구분선인 묶음
      end();
      const rows = [], top = i;
      for (i += 2; i < lines.length && lines[i][0] === "|"; i++) rows.push(row(lines[i], "td"));
      put(node("table", [node("thead", [row(line, "th")]), node("tbody", rows)]), top, i);
      i--;
      continue;
    }
    const li = listItem(line);
    if (li) {  // 앞 블록이 같은 종류의 목록이면(빈 줄을 사이에 둬도) 이어 붙인다
      end();
      const last = out[out.length - 1];
      const list = last?.tag === li.tag ? last : node(li.tag);
      if (list !== last) out.push(list);
      item = { li: node("li"), text: li.text };
      list.kids.push(item.li);
      at?.set(item.li, [i, i + 1]);
      continue;
    }
    if (line[0] === ">") {
      end();
      const body = [], top = i;
      for (; i < lines.length && lines[i][0] === ">"; i++) body.push(lines[i].slice(lines[i][1] === " " ? 2 : 1));
      put(node("blockquote", inline(body.join("\n"))), top, i);
      i--;
      continue;
    }
    endItem();
    if (!para) from = i;
    (para ??= []).push(line);
  }
  end();
  return out;
}

// 줄 안: `코드` · **굵게** · [글](주소) -> "글 (주소)" 글자. 나머지(그림 · HTML · 기울임 · 취소선)는 글자 그대로
// 한 번 못 찾은 짝은 다시 찾지 않고(no*), 찾은 "]"는 지나갈 때까지 다시 쓴다(rb): 글 길이에 비례
const BR = /^<br\s*\/?>/i;
const broken = (s) => s.split(/<br\s*\/?>/i).flatMap((x, i) => [...(i ? [node("br")] : []), ...(x ? [x] : [])]);
function inline(s, cell) {  // cell: 표 칸. 코드 밖의 <br>은 줄바꿈(조각 89)
  const out = [];
  let buf = "";
  let noTick = false, noStar = false, noBracket = false, noClose = false, rb = -1;
  const push = (n) => {
    if (buf) out.push(buf);
    buf = "";
    out.push(n);
  };
  for (let i = 0; i < s.length;) {
    const c = s[i];
    if (c === "`" && !noTick) {
      const j = s.indexOf("`", i + 1);
      if (j < 0) noTick = true;
      else if (j > i + 1) {
        push(node("code", [s.slice(i + 1, j)]));
        i = j + 1;
        continue;
      }
    } else if (c === "*" && s[i + 1] === "*" && !noStar) {
      const j = s.indexOf("**", i + 2);
      if (j < 0) noStar = true;
      else {
        if (j > i + 2) push(node("strong", cell ? broken(s.slice(i + 2, j)) : [s.slice(i + 2, j)]));
        else buf += "****";  // 빈 굵게는 글자 그대로
        i = j + 2;
        continue;
      }
    } else if (cell && c === "<" && BR.test(s.slice(i, i + 8))) {
      push(node("br"));
      i = s.indexOf(">", i) + 1;
      continue;
    } else if (c === "[" && s[i - 1] !== "!" && !noBracket) {
      if (rb < i) rb = s.indexOf("]", i + 1);
      if (rb < 0) noBracket = true;
      else if (s[rb + 1] === "(" && !noClose) {
        const k = s.indexOf(")", rb + 2);
        if (k < 0) noClose = true;
        else {
          buf += `${s.slice(i + 1, rb)} (${s.slice(rb + 2, k)})`;
          i = k + 1;
          continue;
        }
      }
    }
    buf += c;
    i++;
  }
  if (buf) out.push(buf);
  return out;
}
