// static/main.js(보내기) · enter.js 시험: node --test tests/main.test.mjs. 모듈째 부르지 않고 볼 함수 글만 떼어 가짜 요소로 돌린다
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("입장 거절 글: 검사 실패(422)의 목록 · 연결 끊김도 읽을 글로", async () => {
  const els = { "enter-form": { addEventListener: (_, fn) => { els.go = () => fn({ preventDefault() {} }); } }, msg: {}, token: { value: "x".repeat(300) } };
  let answer;
  new Function("document", "fetch", "location", readFileSync(new URL("../static/enter.js", import.meta.url), "utf8"))(
    { getElementById: (id) => els[id] }, () => answer(), {});
  const no = (status, detail) => async () => ({ ok: false, status, json: async () => ({ detail }) });
  answer = no(401, "토큰이 틀립니다");
  await els.go();
  assert.equal(els.msg.textContent, "토큰이 틀립니다");
  answer = no(422, [{ loc: ["body", "token"], msg: "String should have at most 256 characters" }]);
  await els.go();
  assert.equal(els.msg.textContent, "토큰이 틀립니다");
  answer = async () => { throw new TypeError("Failed to fetch"); };
  await els.go();
  assert.equal(els.msg.textContent, "연결하지 못했습니다(연결 확인)");
});

test("새 세션으로 보내기 · 세션 바꾸기: 실패하면 적은 글 · 파일이 남고, 보내지면 비우고, 다른 세션으로 따라가지 않는다", async () => {
  const src = readFileSync(new URL("../static/main.js", import.meta.url), "utf8");
  const cut = (head) => { const at = src.indexOf(head); assert.ok(at >= 0, head); return src.slice(at, src.indexOf("\n}\n", at) + 2); };
  const run = ({ uploaded, sent, during, creating, sid = null }) => new Function("uploaded", "sent", "during", "creating", "sid", `
    const drafts = new Map(), attached = new Map(), NEW_DRAFT = "new", draft = {}, LOST_SEND = "", els = {}, slashBox = {}, list = { sessions: [] };
    let current = sid, sending = false, pendingFiles = ["f1"], slashHits = [];
    const box = { value: "긴 요청" }, history = { replaceState() {} }, location = {};
    const $ = (id) => (els[id] ??= {}), nop = () => {}, updateComposer = nop, addTab = nop, line = nop, drawAttach = nop, refreshSoon = nop;
    const closeSettings = nop, findSplitHoldingSession = () => null, setActivePane = nop, fillSettings = nop, restart = nop, drawHeader = nop,
      drawTabs = nop, drawList = nop, drawHead = nop, updateSlash = nop, share = nop;
    const mainPane = { setBusy: nop, stickBottom: nop }, sessionOf = (id) => list.sessions.find((s) => s.id === id);
    const add = (f) => pendingFiles.push(f);
    const post = async (path) => path === "/api/sessions" ? (creating?.({ box, switchTo, add }), { id: "s1" }) : sent;
    const sentFiles = [], look = () => ({ text: box.value, files: [...pendingFiles] });
    const uploadAttachments = async (id, files) => { sentFiles.push(...files); during?.({ box, switchTo, add }); return uploaded; };
    ${cut("function switchTo(id) {")}
    ${cut("async function send() {")}
    return send().then(() => ({ ...look(), sentFiles, at: (id) => { switchTo(id); return look(); } }));`)(uploaded, sent, during, creating, sid);
  const up = [{ path: "a" }], ok = { ok: true };
  for (const r of [await run({ uploaded: null, sent: null }), await run({ uploaded: up, sent: null })]) {
    assert.deepEqual([r.text, r.files], ["긴 요청", ["f1"]]);
    assert.deepEqual(r.at("other"), { text: "", files: [] });  // 다른 세션 · 새 세션 입력창에는 없다
    assert.deepEqual(r.at(null), { text: "", files: [] });
    assert.deepEqual(r.at("s1"), { text: "긴 요청", files: ["f1"] });  // 돌아오면 그대로
  }
  let r = await run({ uploaded: up, sent: ok });
  assert.deepEqual([r.text, r.files, r.sentFiles], ["", [], ["f1"]]);
  r = await run({ uploaded: up, sent: ok, during: ({ box, add }) => { box.value = "다음 요청"; add("f2"); } });  // 올리는 사이 쓴 다음 글 · 붙인 파일
  assert.deepEqual([r.text, r.files, r.sentFiles], ["다음 요청", ["f2"], ["f1"]]);
  r = await run({ uploaded: up, sent: ok, sid: "s0", during: ({ box, switchTo, add }) => { switchTo("s2"); box.value = "둘째"; add("f3"); } });  // 올리는 사이 옮겨 감
  assert.deepEqual([r.text, r.files], ["둘째", ["f3"]]);
  assert.deepEqual(r.at("s0"), { text: "", files: [] });
  r = await run({ uploaded: null, sent: null, creating: ({ switchTo, add }) => { switchTo("s2"); add("f4"); } });  // 새 세션을 만드는 사이 옮겨 감
  assert.deepEqual([r.text, r.files], ["긴 요청", ["f1"]]);
  assert.deepEqual(r.at("s2"), { text: "", files: ["f4"] });
});

test("보내기는 서버의 이어받기 요약(25초) · 로그인 확인(10초)보다 오래 기다린다", async () => {
  const src = readFileSync(new URL("../static/main.js", import.meta.url), "utf8"), at = src.indexOf("async function post(");
  const seen = {};
  const post = new Function("request", `const current = null; ${src.slice(at, src.indexOf("\n}\n", at) + 2)} return post;`)(
    async (path, opt, ms = 15000) => { seen[path] = ms; return { ok: true, json: async () => ({}) }; });
  const messages = `/api/sessions/${"a".repeat(32)}/messages`;
  await post(messages, {});
  await post("/api/sessions", {});
  assert.ok(seen[messages] > 35000);
  assert.equal(seen["/api/sessions"], 15000);
});
