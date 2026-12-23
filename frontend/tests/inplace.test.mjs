// static/inplace.js 시험(조각 63): node --test tests/inplace.test.mjs. 보이는 모양 그대로 고친 글 -> 파일 글. 가짜 DOM으로 글 되만들기만 본다
// (커서 · Enter · 붙여 넣기는 브라우저 몫)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.childNodes = []; this.on = {}; }
  append(...kids) { for (const k of kids) this.childNodes.push(typeof k === "string" ? txt(k) : k); }
  replaceChildren(...kids) { this.childNodes = []; this.append(...kids); }
  addEventListener(name, fn) { this.on[name] = fn; }
  set textContent(v) { this.childNodes = [txt(v)]; }
  get textContent() { return this.childNodes.map((n) => n.nodeType === 3 ? n.data : n.textContent).join(""); }
}
const txt = (data) => ({ nodeType: 3, data });
const mk = (tag, ...kids) => { const e = new El(tag); e.append(...kids); return e; };
globalThis.document = { createElement: (t) => new El(t), createTextNode: txt };
const at = (name) => new URL(`../static/${name}`, import.meta.url).href;
const src = readFileSync(new URL("../static/inplace.js", import.meta.url), "utf8");
const { fill } = await import("data:text/javascript," + encodeURIComponent(src.replace('"/static/md.js"', JSON.stringify(at("md.js")))));

function open(body, can = true, opt) {
  const box = mk("div"), got = [];
  fill(box, body, can && { label: "요점", input: (v) => got.push(v), blur() {} }, opt);
  const all = (n) => [n, ...(n.childNodes || []).flatMap(all)];
  const tags = (t) => all(box).filter((n) => n.tagName === t);
  const hosts = all(box).filter((n) => n.contentEditable);
  const typed = (h = hosts[0]) => { h.on.input({}); return got.at(-1); };
  return { box, tags, hosts, typed };
}

test("안 고치면 파일 글 그대로: 빈 줄 · 여러 글머리 꼴 · 번호 · 굵게 · 코드 · 고리 · 표 · 울타리 · 인용 · 이어진 줄", () => {
  for (const body of ["- 가\n- 나", "* 가\n\n\n+ 나\n1. 하나\n2) 둘", "분위기: 사무\n부제: 안내", "앞 글:\n- **굵게** 와 `코드`\n  - 이어진 줄\n- [글](https://a.b)\n\n뒷글",
    "| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n```js\nx\n```\n> 메모\n\n---\n#### 소제목\n끝", "- 가: 1\n\n- 나:  둘", "", "- 형태: 발표\n- 분량: 5장"]) {
    const o = open(body);
    for (const h of o.hosts) assert.equal(o.typed(h), body);
  }
});

test("글머리 카드: 카드 글이 한 칸, 고친 줄만 바뀌고 나머지는 글자 그대로. 새 항목 · 지운 항목 · 빈 항목 · 굵게 · 줄 바꿈", () => {
  const o = open("* 가 **센** 말\n\n+ [글](https://a.b)\n- 다");
  assert.deepEqual([o.hosts.length, o.hosts[0], o.hosts[0].role, o.hosts[0].ariaLabel], [1, o.box, "textbox", "요점 고치기"]);
  const [a, b, c] = o.tags("LI"), ul = o.tags("UL");
  c.textContent = "다\u00a0라";  // 빈칸을 이어 치면 크롬은 nbsp를 넣는다
  assert.equal(o.typed(), "* 가 **센** 말\n\n+ [글](https://a.b)\n- 다 라");
  a.childNodes.at(-1).data = " 말씀";
  assert.equal(o.typed(), "- 가 **센** 말씀\n\n+ [글](https://a.b)\n- 다 라");
  ul[0].childNodes.splice(1, 0, mk("li", "새 줄"), mk("li", mk("br")));  // Enter로 만든 항목, 빈 항목은 뺌
  assert.equal(o.typed(), "- 가 **센** 말씀\n- 새 줄\n+ [글](https://a.b)\n- 다 라");
  ul[0].childNodes.splice(ul[0].childNodes.indexOf(b), 1);
  assert.equal(o.typed(), "- 가 **센** 말씀\n- 새 줄\n- 다 라");
  c.replaceChildren("다", mk("br"), "라", mk("br"));
  assert.equal(o.typed(), "- 가 **센** 말씀\n- 새 줄\n- 다\n  라");
  o.box.replaceChildren();
  assert.equal(o.typed(), "");
  o.box.append("그냥 친 ", mk("b", "글"), mk("p", "둘째"));  // 다 지우고 친 글은 문단
  assert.equal(o.typed(), "그냥 친 **글**\n\n둘째");
});

test("문단 · 번호 · 표 · 인용 · 소제목을 고쳐도 그 꼴로", () => {
  const o = open("분위기: 사무\n부제: 안내\n\n1. 하나\n2. 둘\n\n#### 소\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n> 메모\n> 둘\n\n```js\nx\n```");
  o.tags("P")[0].textContent = "분위기: 사무\n부제: 새 안내";
  o.tags("LI")[1].textContent = "2. 셋";
  o.tags("H4")[0].textContent = "소제목";
  o.tags("TD")[1].textContent = "3\n4";
  o.tags("BLOCKQUOTE")[0].textContent = "메모\n셋";
  o.tags("CODE")[0].textContent = "y\n";
  assert.equal(o.typed(), "분위기: 사무\n부제: 새 안내\n\n1. 하나\n2. 셋\n\n#### 소제목\n\n| 가 | 나 |\n|---|---|\n| 1 | 3<br>4 |\n\n> 메모\n> 셋\n\n```js\ny\n```");
});

test("표 칸의 줄바꿈(조각 89): 나눈 칸만 <br>로, 고치지 않은 칸은 <br> 꼴 · 빈칸까지 글자 그대로, 굵은 칸을 나눠도 다시 열면 굵게", () => {
  const o = open("| 가<br><br>나<br/> |  **앞뒤** | `<br>` |\n|---|---|---|\n| 1 |  2 | 3 |");
  o.tags("STRONG")[0].replaceChildren("앞", mk("br"), "뒤");
  const saved = "| 가<br><br>나<br/> | **앞<br>뒤** | `<br>` |\n|---|---|---|\n| 1 | 2 | 3 |";
  assert.equal(o.typed(), saved);
  const again = open(saved);
  assert.deepEqual([again.typed(), again.tags("STRONG")[0].childNodes.map((n) => n.tagName || n.data)], [saved, ["앞", "BR", "뒤"]]);
});

test("이름 · 값 표: 값마다 한 칸(이름은 그대로), 나눠 보이던 값은 ` · `로 다시, 줄 바꿈은 한 줄로, 다른 줄은 글자 그대로", () => {
  const long = "19일 기한 · 점검 일정 · 할 일 3가지(중간저장본 · 데이터 백업, 작업 중단 · 설정 확인) · 주의 사항(공유 드라이브 백업 경로)";
  const o = open(`-  근거 자료: a.pdf (1쪽)\n\n- 요구 항목: ${long}\n- 쪽 배분:  1장`);
  assert.deepEqual([o.box.contentEditable, o.hosts.map((h) => [h.tagName, h.ariaLabel])],
    [undefined, [["DD", "요점 · 근거 자료 고치기"], ["DD", "요점 · 요구 항목 고치기"], ["DD", "요점 · 쪽 배분 고치기"]]]);
  const li = o.tags("LI"), ul = o.tags("UL")[0];
  assert.equal(li.length, 4);
  li[1].textContent = "점검 시각";
  ul.childNodes.push(mk("li", "새 항목"), mk("li", mk("br")));
  assert.equal(o.typed(o.hosts[1]), `-  근거 자료: a.pdf (1쪽)\n\n- 요구 항목: ${long.replace("점검 일정", "점검 시각")} · 새 항목\n- 쪽 배분:  1장`);
  o.hosts[2].textContent = "2장\n이상 ";
  assert.ok(o.typed(o.hosts[2]).endsWith("새 항목\n- 쪽 배분:  2장 이상"));
  o.hosts[2].textContent = "";
  assert.ok(o.typed(o.hosts[2]).endsWith("- 쪽 배분:  "));
});

test("읽기만이면 고치는 칸이 없다", () => {
  for (const body of ["- 가\n- 나", "- 형태: 발표\n- 분량: 5장"]) assert.equal(open(body, false).hosts.length, 0);
});

const TOC = "- 근거 자료: a.pdf.txt (2쪽)\n- 요구 항목: 구조\n- 쪽 배분: 2장\n  - 평일: `_`로 잇는 차례\n  - 주말: 다른 점만\n- [3] 결론 한 줄 장";
test("목차 절(조각 67): 하위 줄이 있어도 이름-값 칸. 하위 줄은 들여쓴 목록, 이름 없는 글머리는 줄 전체 칸, 안 고치면 글자 그대로", () => {
  const o = open(TOC, true, { kv: true, label: (n) => n === "요구 항목" ? "다룰 내용" : n });
  assert.deepEqual(o.tags("DT").map((n) => n.textContent), ["근거 자료", "다룰 내용", "쪽 배분"]);
  assert.deepEqual(o.tags("DD").map((n) => n.className), ["dim", undefined, undefined, "full"]);
  const sub = o.tags("UL").find((n) => n.className === "sub");
  assert.deepEqual([sub.childNodes.map((li) => li.textContent), o.tags("CODE").map((n) => n.textContent)], [["평일: _로 잇는 차례", "주말: 다른 점만"], ["_"]]);
  assert.deepEqual(o.hosts.map((h) => h.ariaLabel), ["요점 · 근거 자료 고치기", "요점 · 다룰 내용 고치기", "요점 · 쪽 배분 고치기", "요점 · 쪽 배분 목록 고치기", "요점 고치기"]);
  for (const h of o.hosts) assert.equal(o.typed(h), TOC);
  sub.childNodes[1].childNodes[0].data = "주말: 접수 칸만 빠짐";
  sub.childNodes.push(mk("li", "새 줄"), mk("li", mk("br")));
  assert.equal(o.typed(o.hosts[3]), TOC.replace("다른 점만", "접수 칸만 빠짐").replace("\n- [3]", "\n  - 새 줄\n- [3]"));
  o.hosts[2].textContent = "3장";
  o.hosts[4].textContent = "[3] 결론";
  assert.ok(o.typed(o.hosts[2]).includes("- 쪽 배분: 3장\n  - 평일: `_`로 잇는 차례\n") && o.typed(o.hosts[4]).endsWith("\n- [3] 결론"));
  sub.replaceChildren();
  assert.equal(o.typed(o.hosts[3]), TOC.replace(/\n {2}- .*/g, "").replace("2장", "3장").replace("결론 한 줄 장", "결론"));
});

test("칩 칸(조각 67): cell이 돌려준 요소는 읽기만이고 그 줄은 글자 그대로. kv false면 이름-값 줄만이어도 글머리", () => {
  const chip = mk("span", "칩");
  const o = open(TOC, true, { kv: true, cell: (n) => n === "근거 자료" ? chip : null });
  assert.deepEqual([o.tags("DD")[0].childNodes, o.hosts.length], [[chip], 4]);
  o.hosts[0].textContent = "새 구조";
  assert.equal(o.typed(o.hosts[0]), TOC.replace("요구 항목: 구조", "요구 항목: 새 구조"));
  const l = open("- 형태: 발표\n- 분량: 5장", true, { kv: false });
  assert.deepEqual([l.tags("DL").length, l.tags("LI").length, l.typed()], [0, 2, "- 형태: 발표\n- 분량: 5장"]);
  assert.equal(open(TOC, false, { kv: true }).hosts.length, 0);
  const long = "- [2] 별관 2층 열람실: 일시 오후 2시 · 장소 별관 2층 열람실 · 신청서를 시설안내실에 제출 · 그림: 큰 숫자 하나";  // 장 구상 줄은 나누지 않음
  const f = open(long, true, { kv: true });
  assert.deepEqual([f.tags("LI").length, f.tags("DD")[0].textContent, f.typed()], [0, long.slice(2), long]);
});
