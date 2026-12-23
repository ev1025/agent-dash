// static/md.js 시험: node --test tests/md.test.mjs (node 22 이상, DOM 없이 도는 순수 함수)
import { test } from "node:test";
import assert from "node:assert/strict";
import { md } from "../static/md.js";

const TAGS = new Set(["p", "h3", "h4", "pre", "code", "ul", "ol", "li", "blockquote",
  "table", "thead", "tbody", "tr", "th", "td", "hr", "br", "strong"]);
const DANGER = "<img src=x onerror=alert(1)> [x](javascript:alert(1)) <script>alert(1)</script>";
const SAMPLE = [
  "# 제목", "**굵게** 와 `코드`, [링크](https://example.invalid)", "- 하나", "- 둘", "1. 첫째", "   - 들여쓴 줄",
  "> 인용", "", "| 이름 | 값 |", "|---|---|", "| a | 1 |", "", "---", DANGER, "`".repeat(3000),
  "```python", "print('닫히지 않은 울타리')",
].join("\n");

// 트리를 짧은 꼴로: 글자는 그대로, 요소는 [태그, ...자식]
const sx = (nodes) => nodes.map((n) => (typeof n === "string" ? n : [n.tag, ...sx(n.kids)]));
const flat = (nodes) => nodes.map((n) => (typeof n === "string" ? n : flat(n.kids))).join("");

function walk(nodes, fn) {
  for (const n of nodes) {
    fn(n);
    if (typeof n !== "string") walk(n.kids, fn);
  }
}

test("고정 태그만 · 속성 없음", () => {
  let count = 0;
  walk(md(SAMPLE), (n) => {
    if (typeof n === "string") return;
    count += 1;
    assert.ok(TAGS.has(n.tag), n.tag);
    assert.deepEqual(Object.keys(n).sort(), ["kids", "tag"]);
    assert.ok(Array.isArray(n.kids));
  });
  assert.ok(count > 10);
});

test("블록", () => {
  assert.deepEqual(sx(md("# 큰 제목\n## 둘\n### 셋\n###### 여섯")),
    [["h3", "큰 제목"], ["h3", "둘"], ["h4", "셋"], ["h4", "여섯"]]);
  assert.deepEqual(sx(md("####### 일곱")), [["p", "####### 일곱"]]);
  assert.deepEqual(sx(md("- 하나\n* 둘\n+ 셋")), [["ul", ["li", "하나"], ["li", "둘"], ["li", "셋"]]]);
  assert.deepEqual(sx(md("- 가\n\n- 나")), [["ul", ["li", "가"], ["li", "나"]]]);
  assert.deepEqual(sx(md("1. 첫째\n   - 들여씀\n2. **둘째**")),
    [["ol", ["li", "1. 첫째\n   - 들여씀"], ["li", "2. ", ["strong", "둘째"]]]]);
  assert.deepEqual(sx(md("- 점\n1. 번호")), [["ul", ["li", "점"]], ["ol", ["li", "1. 번호"]]]);
  assert.deepEqual(sx(md("> 인용\n>둘")), [["blockquote", "인용\n둘"]]);
  assert.deepEqual(sx(md("| a | b |\n|---|:-:|\n| 1 | **2** |\n|3|\n밖")), [
    ["table", ["thead", ["tr", ["th", "a"], ["th", "b"]]],
      ["tbody", ["tr", ["td", "1"], ["td", ["strong", "2"]]], ["tr", ["td", "3"]]]],
    ["p", "밖"]]);
  assert.deepEqual(sx(md("| 가<br>• **나** |\n|---|\n| 다<BR/>라 |\n\n마<br>바")), [  // 칸 안에서만 줄바꿈(조각 89)
    ["table", ["thead", ["tr", ["th", "가", ["br"], "• ", ["strong", "나"]]]], ["tbody", ["tr", ["td", "다", ["br"], "라"]]]],
    ["p", "마<br>바"]]);
  assert.deepEqual(sx(md("| **가<br>나** | `<br>` 표시 |\n|---|---|"))[0][1][1].slice(1), [["th", ["strong", "가", ["br"], "나"]], ["th", ["code", "<br>"], " 표시"]]);
  assert.deepEqual(sx(md("| 표 아님\n그냥 줄")), [["p", "| 표 아님\n그냥 줄"]]);
  assert.deepEqual(sx(md("위\n---\n아래")), [["p", "위"], ["hr"], ["p", "아래"]]);
  assert.deepEqual(sx(md("a\nb\n\n\nc")), [["p", "a\nb"], ["p", "c"]]);
  assert.deepEqual(sx(md("a\r\nb")), [["p", "a\nb"]]);
  assert.deepEqual(md(""), []);
  assert.deepEqual(md(null), []);
});

test("울타리 코드", () => {
  assert.deepEqual(sx(md("```js\nlet a = '<b>';\n  **x**\n```\n뒤")),
    [["pre", ["code", "let a = '<b>';\n  **x**"]], ["p", "뒤"]]);
  assert.deepEqual(sx(md("~~~\nx\n```\n~~~")), [["pre", ["code", "x\n```"]]]);
  assert.deepEqual(sx(md("```\n닫히지\n않음")), [["pre", ["code", "닫히지\n않음"]]]);
  assert.deepEqual(sx(md("````\n```\n````")), [["pre", ["code", "```"]]]);
});

test("줄 안", () => {
  assert.deepEqual(sx(md("**굵게** 와 `코드` 끝")), [["p", ["strong", "굵게"], " 와 ", ["code", "코드"], " 끝"]]);
  assert.deepEqual(sx(md("`<b>**x**</b>`")), [["p", ["code", "<b>**x**</b>"]]]);
  assert.deepEqual(sx(md("[글](https://a.example/x)")), [["p", "글 (https://a.example/x)"]]);
  assert.deepEqual(sx(md("![그림](x.png)")), [["p", "![그림](x.png)"]]);
  assert.deepEqual(sx(md("*기울임* ~~취소~~ <b>html</b> ** 빈")), [["p", "*기울임* ~~취소~~ <b>html</b> ** 빈"]]);
  assert.deepEqual(sx(md("`` 와 **** 와 [미완")), [["p", "`` 와 **** 와 [미완"]]);
});

test("위험한 글은 글자로 남는다", () => {
  const tree = md(DANGER);
  assert.equal(flat(tree), "<img src=x onerror=alert(1)> x (javascript:alert(1)) <script>alert(1)</script>");
  assert.deepEqual(sx(tree).map((b) => b[0]), ["p"]);
  walk(md(SAMPLE), (n) => {
    if (typeof n !== "string") assert.ok(!("href" in n) && !("src" in n) && !("style" in n));
  });
  assert.ok(flat(md(SAMPLE)).includes("<script>alert(1)</script>"));
  assert.equal(sx(md(SAMPLE)).at(-1)[0], "pre"); // 닫히지 않은 울타리는 끝까지
});

test("반복 글자 수만 개도 1초 안에", () => {
  const inputs = ["`".repeat(30000), "*".repeat(30000), "[".repeat(30000), "**a".repeat(10000),
    "[a](".repeat(8000), "#".repeat(30000), "|".repeat(30000), ">".repeat(30000), "-".repeat(30000),
    "| a |\n|---|\n".repeat(3000), "- x\n".repeat(10000), "```\n".repeat(10000), "가 ".repeat(50000)];
  for (const s of inputs) {
    const t0 = performance.now();
    const tree = md(s);
    const ms = performance.now() - t0;
    assert.ok(ms < 1000, `${JSON.stringify(s.slice(0, 12))}: ${ms}ms`);
    assert.ok(Array.isArray(tree));
  }
});

test("들여쓴 울타리(앞 빈칸 3칸까지): 목록 항목을 끝내고 코드 블록, 내용은 그만큼 내어 씀", () => {
  assert.deepEqual(sx(md("1. 설치:\n   ```bash\n   npm install\n   ```\n2. 실행")),
    [["ol", ["li", "1. 설치:"]], ["pre", ["code", "npm install"]], ["ol", ["li", "2. 실행"]]]);
  assert.deepEqual(sx(md("  ```\n  code\n    더 들여씀\n  ```")), [["pre", ["code", "code\n  더 들여씀"]]]);
  assert.deepEqual(sx(md("    ```\n    x")), [["p", "    ```\n    x"]]); // 4칸은 울타리가 아님
});

test("닫는 줄도 여는 줄보다 3칸 넘게 · 탭으로 더 들여쓰면 코드 내용", () => {
  assert.deepEqual(sx(md('```python\ndef f():\n    """예:\n    ```\n    """\n```\n뒤')),
    [["pre", ["code", 'def f():\n    """예:\n    ```\n    """']], ["p", "뒤"]]);
  assert.deepEqual(sx(md("```\na\n\t```\nb\n   ```")), [["pre", ["code", "a\n\t```\nb"]]]);
});

test("목록 항목 안(빈 줄 뒤 포함) 울타리는 4칸 넘게 · 탭으로 들여써도 코드 블록", () => {
  assert.deepEqual(sx(md("- 단계:\n  - 하위\n    ```bash\n    npm i\n    ```\n- 다음")),
    [["ul", ["li", "단계:\n  - 하위"]], ["pre", ["code", "npm i"]], ["ul", ["li", "다음"]]]);
  assert.deepEqual(sx(md("10. 설치:\n    ```\n    npm i\n         ```\n    ```")),
    [["ol", ["li", "10. 설치:"]], ["pre", ["code", "npm i\n     ```"]]]);
  assert.deepEqual(sx(md("- 탭:\n\t```\n\tx\n\t```")), [["ul", ["li", "탭:"]], ["pre", ["code", "x"]]]);
  assert.deepEqual(sx(md("- 빈 줄 뒤:\n\n    ```\n    x\n    ```")), [["ul", ["li", "빈 줄 뒤:"]], ["pre", ["code", "x"]]]);
  assert.deepEqual(sx(md("문단\n\n    ```\n    x")), [["p", "문단"], ["p", "    ```\n    x"]]); // 목록 밖은 그대로
});

test("울타리 안 줄은 여는 줄의 칸 수까지만 뗀다(탭은 4칸이라 1 ~ 3칸 울타리 안의 탭은 남음)", () => {
  assert.deepEqual(sx(md("  ```\n  all:\n\tgcc a.c\n  ```")), [["pre", ["code", "all:\n\tgcc a.c"]]]);
});
