// 조각 2 화면: 세션 목록 · 진행 흐름(탭마다 연결 하나) · 화면 모양(k)별 그리기. 규칙 · 훅 기록은 rules.js(조각 3)
// 대화 화면(#chat/<세션>)과 그 안의 입력 칸. 목록을 받을 때마다 "sessions" 이벤트로 화면 틀(shell.js)에 넘긴다
// 서버의 글은 글자로만 넣는다(textContent · 글자 노드). 요소는 고정 태그, 속성은 코드에 적은 class뿐
import { md } from "/static/md.js";
import { setupRules } from "/static/rules.js";
import { icon, ask } from "/static/jobs.js";
import {
  turnLabel, dateKey, dateLabel, timeLabel, sortSessions, shortModel, engineLabel, filterSlash,
  effortLabel, splitAgyModel, resolveAgyModel, engineEfforts, engineModes, modeLabel,
  applyModelCatalog, getClaudeModels, getAgyFamilies, getEngineModels, applyKeyLabels, billingLabel,
} from "/static/model.js";

const $ = (id) => document.getElementById(id);
const log = $("log"), box = $("text"), sel = $("sessions"), slashBox = $("slash");
const ENDED = new Set(["stopped", "failed", "done", "interrupted"]);
const TAGS = new Set(["p", "h3", "h4", "pre", "code", "ul", "ol", "li", "blockquote",
  "table", "thead", "tbody", "tr", "th", "td", "hr", "br", "strong"]);
const BACKOFF = [2, 5, 10, 30];  // 닫힌 연결을 다시 여는 간격(초)
const LOST_SEND = "보냈는지 확인하지 못했습니다(대화에 내 글이 보이면 받은 것)";
const NEW_DRAFT = "__new__", TABS_KEY = "agent_dash.chat_tabs", SPLIT_KEY = "agent_dash.chat_split";
const MAX_PANES = 6, EDGE_SNAP = 0.28;
const AGY_SLASH = ["plan", "compact", "goal", "boost", "grill-me", "learn", "teamwork", "browser", "swarm"];

let list = null;          // 마지막 목록 조회(GET /api/sessions)
let current = null;       // 보고 있는 세션(null이면 '새 세션' 초안)
let paneSeq = 0;
const splitMap = new Map();  // spN -> 분할 창 슬롯
let layoutTree = { type: "leaf", id: "main" };
let activePaneId = "main";
let splitBootTree = null;
let dragState = null, suppressClickUntil = 0;
let refreshTimer = 0;
let sending = false, tunnelDown = false, leaving = false;
let listKey = "", draftInit = false;
let settingsSid = null, settingsAnchor = null;
let slashIdx = 0, slashHits = [];
let gateSeen = null;      // 마지막으로 본 규칙 변경 번호(gate.last.id). 처음 조회는 알림 없이 기준만 잡는다
const drafts = new Map(); // 세션마다 쓰던 글(메모리에만, 새 세션은 "__new__")
const attached = new Map(); // 세션마다 붙인 파일(drafts와 같은 칸). 하나로 두면 세션을 바꿀 때 다른 대화로 따라간다
const draft = { name: "", engine: "claude", model: "sonnet", permission_mode: "auto", effort: "medium", work_dir: "" };
let openTabs = [];
try {
  const raw = JSON.parse(localStorage.getItem(TABS_KEY) || "[]");
  if (Array.isArray(raw)) openTabs = [...new Set(raw.filter((x) => typeof x === "string" && /^[0-9a-f]{32}$/.test(x)))];
} catch { /* 처음 */ }
function parseSavedTree(raw) {
  if (!raw) return null;
  if (/^[0-9a-f]{32}$/.test(raw)) return { t: "p", d: "row", r: 0.5, a: { t: "m" }, b: { t: "s", sid: raw } };
  try {
    const v = JSON.parse(raw);
    if (Array.isArray(v)) {
      const ids = [...new Set(v.filter((x) => typeof x === "string" && /^[0-9a-f]{32}$/.test(x)))].slice(0, MAX_PANES - 1);
      return ids.reduce((acc, sid) => ({ t: "p", d: "row", r: 0.5, a: acc, b: { t: "s", sid } }), { t: "m" });
    }
    if (v && typeof v === "object" && (v.t === "p" || v.t === "m")) return v;
  } catch { /* 처음 */ }
  return null;
}
try {
  splitBootTree = parseSavedTree(localStorage.getItem(SPLIT_KEY));
} catch { /* 처음 */ }
const saveTabs = () => {
  try {
    localStorage.setItem(TABS_KEY, JSON.stringify(openTabs));
  } catch { /* 이번 화면에서만 */ }
};
function serializeTree(node) {
  if (!node) return null;
  if (node.type === "leaf") {
    if (node.id === "main") return { t: "m" };
    const slot = splitMap.get(node.id);
    if (!slot?.sid) return null;
    const tabs = slot.tabs.length ? [...slot.tabs] : [slot.sid];
    return { t: "s", sid: slot.sid, tabs };
  }
  const a = serializeTree(node.a);
  const b = serializeTree(node.b);
  if (a && b) return { t: "p", d: node.dir === "col" ? "col" : "row", r: Number(node.ratio.toFixed(4)), a, b };
  return a || b;
}
const saveSplit = () => {
  try {
    const tree = serializeTree(layoutTree);
    if (tree && tree.t === "p") localStorage.setItem(SPLIT_KEY, JSON.stringify(tree));
    else localStorage.removeItem(SPLIT_KEY);
  } catch { /* 이번 화면에서만 */ }
};
const addTab = (id) => {
  if (!id || openTabs.includes(id) || findSplitHoldingSession(id)) return;
  openTabs.push(id);
  saveTabs();
};
const sessionOf = (id) => list?.sessions.find((s) => s.id === id);
const hashSid = () => (/^#(?:chat\/)?([0-9a-f]{32})$/.exec(location.hash) || [])[1] || null;  // #chat/<id> · 예전 #<id>
const isChatHash = () => location.hash === "#chat" || location.hash.startsWith("#chat/") || /^#[0-9a-f]{32}$/.test(location.hash);
const openPaneSids = () => {
  const visible = new Set();
  if (current) visible.add(current);
  for (const sl of splitMap.values()) {
    if (sl.sid) visible.add(sl.sid);
  }
  return { activeSid: getPaneActiveSid(activePaneId), visibleSids: [...visible] };
};
const share = () => document.dispatchEvent(new CustomEvent("sessions", { detail: { list, current, ...openPaneSids() } }));
const when = (t) => new Date(t).toLocaleString("ko-KR");

// 요소 ----------------------------------------------------------------------
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function button(text, onClick) {
  const b = el("button", "", text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

function build(nodes, parent) {  // md() 트리 -> 요소: 고정 태그만, 글자는 글자 노드로
  for (const n of nodes) {
    if (typeof n === "string") {
      parent.append(document.createTextNode(n));
      continue;
    }
    const e = document.createElement(TAGS.has(n.tag) ? n.tag : "span");
    build(n.kids, e);
    if (n.tag === "table") {  // 표는 그 칸 안에서 옆으로 밀린다
      const wrap = el("div", "scroll");
      wrap.append(e);
      parent.append(wrap);
    } else parent.append(e);
  }
}

function option(value, text) {
  const o = el("option", "", text);
  o.value = value;
  return o;
}

function syncEmpty() {
  const empty = $("chat-empty");
  const show = !current && !log.childElementCount;
  $("chat-stage").classList.toggle("is-empty", show);
  empty.hidden = !show;
  if (!show) return;
  $("empty-title").textContent = "무엇을 도와드릴까요?";
  $("empty-sub").textContent = "탭이나 세션을 창 가장자리로 끌어다 놓으면 자유롭게 분할할 수 있습니다";
}

function syncSplitEmpty(slot) {
  const has = Boolean(slot.sid && sessionOf(slot.sid));
  slot.stage.classList.toggle("is-empty", !has);
  slot.empty.hidden = has;
}

const KEY_IDS = new Set(["key1", "key2"]);  // 과금(billing) API 키 코드
const resultText = (v) => v.text + (v.images ? `\n[그림 ${v.images}개]` : "");

function costText(v) {  // API 키 세션의 끝난 턴: 이번 몫 추정 비용
  if (!v.billing) return "";
  return `${KEY_IDS.has(v.billing) ? billingLabel(v.billing) : "API"} 비용 ${typeof v.cost === "number" ? `$${v.cost.toFixed(4)}` : "미확인"}`;
}

function setCopyIcon(btn, ok) {
  const ico = icon(ok ? "check" : "copy");
  if (ico) btn.replaceChildren(ico);
  btn.classList.toggle("copied", ok);
  btn.title = ok ? "복사됨" : "복사";
  btn.ariaLabel = ok ? "복사됨" : "복사";
}

async function copyText(text, btn) {
  if (!text || !navigator.clipboard?.writeText) return;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    return;
  }
  setCopyIcon(btn, true);
  clearTimeout(btn._copyTimer);
  btn._copyTimer = setTimeout(() => setCopyIcon(btn, false), 1400);
}

function makeCopyBtn(getText) {
  const b = el("button", "copy-btn");
  b.type = "button";
  setCopyIcon(b, false);
  b.addEventListener("click", () => copyText(getText(), b));
  return b;
}

// 대화 창 컨트롤러(왼쪽 주 창 · 오른쪽 분할 창 공용): 각각 독립된 SSE 연결 · 스크롤 · 마크다운/도구 상태
function createPane({ logEl, newerEl, turnEl, dotEl, getSid, onEmpty, onBusyChange, onHandoff, onSwitchModel, onQuickSend, onFocusInput }) {
  let es = null, lastSeq = 0, lastDate = "", allTurns = false, retry = 0, retryTimer = 0, watchTimer = 0;
  let stopping = false, streamBusy = false, stick = true, lastTop = 0, planned = false;
  let ctx = { msg: null, bubbles: new Map(), cards: new Map(), prompts: new Map(), others: new Set(), turnText: false, gated: new Set(), texts: new Map() };

  const atBottom = () => logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 80;
  logEl.addEventListener("scroll", () => {
    if (logEl.scrollTop < lastTop && logEl.scrollHeight - logEl.clientHeight - logEl.scrollTop > 1) stick = false;
    else if (atBottom() && logEl.scrollHeight > logEl.clientHeight) stick = true;
    lastTop = logEl.scrollTop;
    if (stick) newerEl.hidden = true;
  });
  function changed() {
    if (planned) return;
    planned = true;
    requestAnimationFrame(() => {
      planned = false;
      if (stick) {
        logEl.scrollTop = logEl.scrollHeight;
        lastTop = logEl.scrollTop;
      } else newerEl.hidden = false;
    });
  }
  newerEl.addEventListener("click", () => { stick = true; changed(); });

  function put(node) {
    logEl.append(node);
    onEmpty();
    changed();
    return node;
  }
  const line = (cls, text) => put(el("div", cls, text));

  function clear() {
    logEl.replaceChildren();
    lastSeq = 0;
    lastDate = "";
    streamBusy = stopping = false;
    stick = true;
    lastTop = 0;
    newerEl.hidden = true;
    turnEl.textContent = "";
    ctx = { msg: null, bubbles: new Map(), cards: new Map(), prompts: new Map(), others: new Set(), turnText: false, gated: new Set(), texts: new Map() };
    onEmpty();
  }

  function isPromptBlocked() {
    const s = sessionOf(getSid());
    if (!s) return true;
    return Boolean(s.archived) || s.status === "running" || (streamBusy && s.status !== "idle");
  }

  function syncPrompts() {
    const blocked = isPromptBlocked();
    for (const p of ctx.prompts.values()) p.sync(blocked);
  }

  function lockPrompts(label = "") {
    for (const p of ctx.prompts.values()) {
      if (p.done) continue;
      p.done = true;
      p.root.classList.add("is-done");
      if (label && !p.statusEl.textContent) p.statusEl.textContent = label;
      p.sync(true);
    }
  }

  function ensureDate(t) {
    const k = dateKey(t);
    if (!k || k === lastDate) return;
    lastDate = k;
    const d = el("div", "day-sep");
    d.append(el("span", "", dateLabel(t)));
    put(d);
  }

  function bubble(id, t) {
    let b = ctx.bubbles.get(id);
    if (!b) {
      ensureDate(t);
      b = { root: el("div", "claude"), done: el("div"), live: el("div", "live") };
      b.root.append(b.done, b.live);
      ctx.bubbles.set(id, b);
      put(b.root);
    }
    ctx.turnText = true;
    return b;
  }

  function setState(c, state) {
    c.state = state;
    c.text.textContent = [c.name, c.brief, state].filter(Boolean).join(" · ");
    c.root.className = state === "오류" || state.startsWith("막힘") ? "card bad" : "card";
  }

  function card(id, name, brief, input) {
    const c = { root: el("details", "card"), sum: el("summary"), text: el("span"), inp: el("pre", "", input ?? ""), out: el("pre"), name, brief };
    c.sum.append(icon("chev"), c.text);  // 접기 표시는 꺾쇠 하나(docs/ui.md '접기')
    c.root.append(c.sum);
    if (input) c.root.append(c.inp);
    c.root.append(c.out);
    ctx.cards.set(id, c);
    setState(c, "실행중");
    put(c.root);
    return c;
  }

  async function showFull(seq, find, show, note) {
    const sid = getSid();
    try {
      const r = await request(`/api/sessions/${sid}/events/${seq}`);
      const v = r.ok && (await r.json()).v.find(find);
      if (!v) throw new Error(`오류 ${r.status}`);
      show(v);
      note.remove();
    } catch {
      if (!leaving && getSid() === sid) line("error", "전체 내용을 받지 못했습니다");
    }
  }

  function fullNote(size, seq, find, show) {
    const note = el("p", "meta", `${size}자 중 일부 `);
    note.append(button("전체 보기", () => showFull(seq, find, show, note)));
    return note;
  }

  const DRAW = {
    user(v, _seq, t) {
      lockPrompts("응답 완료");
      ensureDate(t);
      ctx.texts.clear();
      const wrap = el("div", "uwrap");
      const b = el("div", "user", v.text);
      if (v.prefix_chars) b.append(el("div", "meta", `이전 대화 ${v.prefix_chars}자를 붙여 보냄`));
      const foot = el("div", "mfoot mfoot-u");
      const tm = timeLabel(t);
      if (tm) foot.append(el("span", "mtime", tm));
      foot.append(makeCopyBtn(() => v.text));
      wrap.append(b, foot);
      put(wrap);
      ctx.turnText = false;
      streamBusy = true;
      refreshSoon();
    },
    init() {},
    msg(v) { ctx.msg = v.id; },
    delta(v, _seq, t) {
      bubble(ctx.msg, t).live.textContent += v.text;
      changed();
    },
    text(v, _seq, t) {
      ctx.texts.set(v.id, v.text);
      const b = bubble(v.id, t);
      build(md(v.text), b.done);
      b.live.textContent = "";
      changed();
    },
    tool(v, seq) {
      if (ctx.cards.has(v.id)) return;
      const c = card(v.id, v.name, v.brief, v.input);
      if (v.input_size) {
        c.inp.after(fullNote(v.input_size, seq, (x) => x.k === "tool" && x.id === v.id, (x) => { c.inp.textContent = x.input; }));
      }
    },
    ask(v, _seq, t) {
      if (ctx.prompts.has(v.id)) return;
      ensureDate(t);
      const root = el("div", "prompt-card ask-card");
      const head = el("div", "prompt-head");
      const statusEl = el("span", "prompt-state");
      head.append(el("span", "", "선택 요청"), statusEl);
      root.append(head);

      const singleDirect = v.questions.length === 1 && !v.questions[0].multi;
      const picked = new Map();
      const customInputs = new Map();
      const optBtns = new Map();
      const p = { root, statusEl, done: false, submitting: false, sync: null };
      let submitBtn = null;

      function refreshAsk() {
        const disabled = p.done || p.submitting || isPromptBlocked();
        root.classList.toggle("is-busy", !p.done && (p.submitting || isPromptBlocked()));
        for (const row of optBtns.values()) {
          for (const entry of row) {
            entry.btn.disabled = disabled;
            const chosen = picked.get(entry.qi);
            entry.btn.classList.toggle("on", Boolean(chosen?.has(entry.label)));
          }
        }
        for (const ctrl of customInputs.values()) {
          ctrl.input.disabled = disabled;
          if (ctrl.sendBtn) ctrl.sendBtn.disabled = disabled || !ctrl.input.value.trim();
        }
        if (submitBtn) {
          let hasAny = false;
          for (let qi = 0; qi < v.questions.length; qi++) {
            const set = picked.get(qi);
            const custom = customInputs.get(qi)?.input.value.trim();
            if ((set && set.size > 0) || custom) {
              hasAny = true;
              break;
            }
          }
          submitBtn.disabled = disabled || !hasAny;
        }
      }
      p.sync = () => refreshAsk();

      async function submitAnswer(text, highlightBtn = null) {
        const sid = getSid();
        if (!sid || !text || p.done || p.submitting || isPromptBlocked()) return;
        p.submitting = true;
        if (highlightBtn) highlightBtn.classList.add("on");
        refreshAsk();
        const ok = await onQuickSend(sid, text);
        p.submitting = false;
        if (ok) lockPrompts("선택 완료");
        else {
          if (highlightBtn) highlightBtn.classList.remove("on");
          refreshAsk();
        }
      }

      function buildCombinedAnswer() {
        const lines = [];
        v.questions.forEach((q, qi) => {
          const vals = [...(picked.get(qi) || [])];
          const custom = customInputs.get(qi)?.input.value.trim();
          if (custom) vals.push(custom);
          if (!vals.length) return;
          if (v.questions.length === 1) lines.push(`선택: ${vals.join(", ")}`);
          else lines.push(`${q.header || `질문 ${qi + 1}`}: ${vals.join(", ")}`);
        });
        return lines.join("\n");
      }

      v.questions.forEach((q, qi) => {
        const qBox = el("div", "ask-q");
        if (q.header) qBox.append(el("span", "ask-tag", q.header));
        const title = el("div", "ask-title", q.question);
        if (q.multi) title.append(" ", el("span", "ask-multi", "복수 선택"));
        qBox.append(title);

        const optsWrap = el("div", "ask-opts");
        const qBtns = [];
        optBtns.set(qi, qBtns);
        picked.set(qi, new Set());
        for (const o of q.options) {
          const btn = el("button", "ask-opt");
          btn.type = "button";
          btn.append(el("span", "ask-opt-label", o.label));
          if (o.description) btn.append(el("span", "ask-opt-desc", o.description));
          btn.addEventListener("click", () => {
            if (p.done || p.submitting || isPromptBlocked()) return;
            if (singleDirect) {
              submitAnswer(o.label, btn);
              return;
            }
            const set = picked.get(qi);
            if (q.multi) {
              if (set.has(o.label)) set.delete(o.label);
              else set.add(o.label);
            } else {
              const had = set.has(o.label);
              set.clear();
              if (!had) set.add(o.label);
            }
            refreshAsk();
          });
          qBtns.push({ qi, label: o.label, btn });
          optsWrap.append(btn);
        }
        qBox.append(optsWrap);

        const otherWrap = el("div", "ask-other");
        const inp = el("input", "ask-input");
        inp.type = "text";
        inp.placeholder = "직접 입력…";
        inp.ariaLabel = `${q.question} 직접 입력`;
        otherWrap.append(inp);
        let inlineSend = null;
        if (singleDirect) {
          inlineSend = el("button", "btn sm pri ask-send", "전송");
          inlineSend.type = "button";
          inlineSend.disabled = true;
          inlineSend.addEventListener("click", () => {
            const val = inp.value.trim();
            if (val) submitAnswer(val);
          });
          inp.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              const val = inp.value.trim();
              if (val) submitAnswer(val);
            }
          });
          otherWrap.append(inlineSend);
        }
        inp.addEventListener("input", refreshAsk);
        customInputs.set(qi, { input: inp, sendBtn: inlineSend });
        qBox.append(otherWrap);
        root.append(qBox);
      });

      if (!singleDirect) {
        const foot = el("div", "prompt-foot");
        submitBtn = el("button", "btn sm pri prompt-submit", "선택 보내기");
        submitBtn.type = "button";
        submitBtn.addEventListener("click", () => {
          const txt = buildCombinedAnswer();
          if (txt) submitAnswer(txt);
        });
        foot.append(submitBtn);
        root.append(foot);
      }

      ctx.prompts.set(v.id, p);
      put(root);
      syncPrompts();
    },
    plan_exit(v, seq, t) {
      if (ctx.prompts.has(v.id)) return;
      ensureDate(t);
      const root = el("div", "prompt-card plan-card");
      const head = el("div", "prompt-head");
      const statusEl = el("span", "prompt-state");
      head.append(el("span", "", "계획 실행 승인"), statusEl);
      root.append(head);

      if (v.plan) {
        const body = el("div", "plan-body claude");
        build(md(v.plan), body);
        root.append(body);
        if (v.plan_size) {
          root.append(fullNote(v.plan_size, seq, (x) => x.k === "plan_exit" && x.id === v.id, (x) => {
            build(md(x.plan || ""), body);
          }));
        }
      }
      if (v.allowed?.length) {
        const perms = el("div", "plan-perms");
        perms.append(el("div", "plan-perms-title", "요청된 작업 권한"));
        for (const a of v.allowed) {
          perms.append(el("div", "plan-perm-item", a.tool ? `${a.tool}: ${a.prompt}` : a.prompt));
        }
        root.append(perms);
      }
      root.append(el("p", "meta plan-note", "승인하면 실행 모드로 전환해 바로 진행합니다."));

      const acts = el("div", "plan-acts");
      const autoBtn = el("button", "btn sm pri plan-btn", "승인 · 자동 실행");
      autoBtn.type = "button";
      const editBtn = el("button", "btn sm plan-btn", "승인 · 편집 허용");
      editBtn.type = "button";
      const reviseBtn = el("button", "btn sm ghost plan-btn", "수정 요청");
      reviseBtn.type = "button";
      acts.append(autoBtn, editBtn, reviseBtn);
      root.append(acts);

      const p = { root, statusEl, done: false, submitting: false, sync: null };
      p.sync = (blocked) => {
        const off = p.done || p.submitting || blocked;
        root.classList.toggle("is-busy", !p.done && (p.submitting || blocked));
        autoBtn.disabled = off;
        editBtn.disabled = off;
        reviseBtn.disabled = off;
      };

      async function approve(mode, text) {
        const sid = getSid();
        if (!sid || p.done || p.submitting || isPromptBlocked()) return;
        p.submitting = true;
        syncPrompts();
        const ok = await onQuickSend(sid, text, { permission_mode: mode });
        p.submitting = false;
        if (ok) lockPrompts("승인됨");
        else syncPrompts();
      }

      autoBtn.addEventListener("click", () => approve("auto", "계획을 승인합니다. 바로 진행해 주세요."));
      editBtn.addEventListener("click", () => {
        const s = sessionOf(getSid());
        const editMode = s?.engine === "agy" ? "accept-edits" : "acceptEdits";
        approve(editMode, "계획을 승인합니다. 편집 허용 모드로 진행해 주세요.");
      });
      reviseBtn.addEventListener("click", () => {
        const sid = getSid();
        if (sid && !p.done && !p.submitting) onFocusInput(sid);
      });

      ctx.prompts.set(v.id, p);
      put(root);
      syncPrompts();
    },
    res(v, seq) {
      if (ctx.prompts.has(v.id)) return;
      const c = ctx.cards.get(v.id) || card(v.id, "도구 결과", "");
      c.out.textContent = resultText(v);
      if (!ctx.gated.has(v.id)) setState(c, v.error ? "오류" : "종료");
      if (v.size) {
        c.root.append(fullNote(v.size, seq, (x) => x.k === "res" && x.id === v.id, (x) => { c.out.textContent = resultText(x); }));
      }
      changed();
    },
    out(v) { line("meta", `출력: ${v.text}`); },
    end(v, seq, t) {
      const sid = getSid();
      if (!ctx.turnText && v.text) {
        ctx.texts.set(`end-${seq}`, v.text);
        build(md(v.text), bubble(`end-${seq}`, t).done);
      }
      if (v.limit) {
        const row = line("error", `구독 한도(${v.limit}): ${v.text || v.errors.join(" ")}`);
        if ((v.limit === "opus" || v.limit === "fable") && sessionOf(sid)?.model === v.limit) {
          row.append(button("Sonnet으로 바꾸기", () => onSwitchModel(sid)));
        }
      } else if (v.login) {
        line("error", sessionOf(sid)?.engine === "agy"
          ? "GPU 서버에서 Antigravity 로그인이 필요합니다(터미널에서 agy login --no-browser). 로그인 뒤 다음 메시지로 이어 갑니다"
          : "GPU 서버에서 로그인이 필요합니다(터미널에서 claude 실행 -> /login). 로그인 뒤 다음 메시지로 이어 갑니다");
      } else {
        for (const e of v.errors) line(stopping ? "meta" : "error", e);
      }
      const denied = v.denied.filter((d) => !ctx.gated.has(d.id) && !ctx.prompts.has(d.id));
      if (denied.length) {
        line("error", `막힌 도구 호출 ${denied.length}건: ${denied.map((d) => `${d.name} · ${d.brief}`).join(", ")}`);
        for (const d of denied) if (ctx.cards.has(d.id)) setState(ctx.cards.get(d.id), "막힘");
      }
    },
    gate(v) {
      ctx.gated.add(v.id);
      line("error", `막힘: ${v.name} · ${v.tool} ${v.brief}${v.agent ? ` (${v.agent})` : ""}`);
      if (ctx.cards.has(v.id)) setState(ctx.cards.get(v.id), `막힘(${v.name})`);
    },
    turn(v, _seq, t) {
      turnEl.textContent = turnLabel(v.state);
      if (v.state === "answered" || (v.state === "done" && ctx.texts.size)) {
        const raw = [...ctx.texts.values()].filter(Boolean).join("\n\n").trim();
        ctx.texts.clear();
        const metaTxt = [timeLabel(t), costText(v)].filter(Boolean).join(" · ");
        if (metaTxt || raw) {
          ensureDate(t);
          const foot = el("div", "mfoot mfoot-a");
          if (metaTxt) foot.append(el("span", "mtime", metaTxt));
          if (raw) foot.append(makeCopyBtn(() => raw));
          put(foot);
        }
      }
      if (v.billing && (v.state === "stopped" || v.state === "failed")) line("meta", `이번 턴 ${costText(v)}`);
      if (v.state === "interrupted") line("meta", "상황판이 다시 떠서 이 턴은 중단됐습니다");
      if (v.state === "stopping") stopping = true;
      if (ENDED.has(v.state)) {
        streamBusy = stopping = false;
        for (const c of ctx.cards.values()) if (c.state === "실행중") setState(c, "결과 없음");
        refreshSoon();
      } else streamBusy = true;
      syncPrompts();
    },
    error(v) {
      const row = line("error", v.text);
      if (v.action === "handoff") row.append(button("이어받기", () => onHandoff(getSid())));
    },
    stderr(v) { line("stderr", v.text); },
    note(v) { line("meta", v.text); },
    sys(v) { line("meta", `시스템 이벤트: ${v.subtype}`); },
    other(v) {
      if (ctx.others.has(v.type)) return;
      ctx.others.add(v.type);
      line("meta", `모르는 이벤트: ${v.type}`);
    },
    broken() { line("meta", "읽지 못한 기록 한 줄"); },
  };

  function onData(raw) {
    let seq = "?";
    try {
      const d = JSON.parse(raw);
      seq = d.seq;
      if (d.seq <= lastSeq) return;
      if (!lastSeq && d.seq > 1 && !allTurns) {
        put(button("앞 기록 모두 보기", () => {
          allTurns = true;
          restart(true);
          stick = false;
        }));
      }
      lastSeq = d.seq;
      for (const v of d.v) if (Object.hasOwn(DRAW, v.k)) DRAW[v.k](v, d.seq, d.t);
      if (d.v.some((v) => v.k === "user" || v.k === "turn")) onBusyChange();
    } catch {
      line("error", `화면 처리 오류(seq ${seq})`);
    }
  }

  function dot(state) { dotEl.className = `dot ${state}`; }
  function alive() {
    clearTimeout(watchTimer);
    watchTimer = setTimeout(openStream, 45000);
  }
  function closeStream() {
    es?.close();
    es = null;
    clearTimeout(retryTimer);
    clearTimeout(watchTimer);
  }
  function openStream() {
    closeStream();
    const sid = getSid();
    if (!sid || document.hidden) return;
    const q = lastSeq ? `after=${lastSeq}` : `turns=${allTurns ? 0 : 20}`;
    const src = new EventSource(`/api/sessions/${sid}/events?${q}`);
    es = src;
    dot("wait");
    alive();
    src.onopen = () => {
      retry = 0;
      dot("ok");
    };
    src.onmessage = (m) => {
      if (src !== es) return;
      alive();
      onData(m.data);
    };
    src.addEventListener("ping", () => src === es && alive());
    src.addEventListener("reset", () => src === es && restart());
    src.onerror = () => {
      if (src !== es) return;
      if (src.readyState !== EventSource.CLOSED) return dot("wait");
      dot("bad");
      clearTimeout(retryTimer);
      retryTimer = setTimeout(openStream, BACKOFF[Math.min(retry++, BACKOFF.length - 1)] * 1000);
      refreshSoon();
    };
  }
  function restart(keepAll = false) {
    if (!keepAll) allTurns = false;
    clear();
    openStream();
  }
  return {
    line, clear, changed, openStream, closeStream, restart, syncPrompts,
    isBusy: () => streamBusy,
    isStopping: () => stopping,
    setStopping: (v) => { stopping = v; },
    setBusy: (v) => { streamBusy = v; syncPrompts(); },
    stickBottom: () => { stick = true; changed(); },
  };
}

const mainPane = createPane({
  logEl: log,
  newerEl: $("newer"),
  turnEl: $("turn"),
  dotEl: $("dot"),
  getSid: () => current,
  onEmpty: syncEmpty,
  onBusyChange: () => updateComposer(),
  onHandoff: (sid) => handoffOn(sid),
  onSwitchModel: (sid) => changeSession(sid, { model: "sonnet" }),
  onQuickSend: (sid, text, opts) => sendPromptText(sid, text, opts),
  onFocusInput: (sid) => focusPaneComposer(sid),
});
const line = (cls, text) => mainPane.line(cls, text);
const changed = () => mainPane.changed();
const clearLog = () => mainPane.clear();
const openStream = () => mainPane.openStream();
const closeStream = () => mainPane.closeStream();
const restart = () => mainPane.restart();

// 요청: 15초 제한(보내기만 45초). 401이면 입장 화면으로 ------------------------------------
async function request(path, opt = {}, ms = 15000) {
  const r = await fetch(path, { ...opt, signal: AbortSignal.timeout(ms) });
  if (r.status === 401) {
    leaving = true;
    location.href = "/enter";
    throw new Error("입장 필요");
  }
  return r;
}

async function post(path, body, lost = "요청의 답을 받지 못했습니다(연결 확인)") {  // 거절은 기록 칸에 오류 줄
  // 그사이 다른 세션으로 바꿨으면 어느 세션의 일인지 앞에 붙인다(못 보낸 글은 원래 세션 입력창에 남는다). 새 세션 만들기 · 규칙은 세션에 묶이지 않는다
  const sid = /^\/api\/sessions\/([0-9a-f]{32})/.exec(path)?.[1] ?? null;
  const say = (text) => {
    const slot = sid && sid !== current ? [...splitMap.values()].find((p) => p.sid === sid) : null;
    const t = sid && sid !== current && !slot ? `${sessionOf(sid)?.name || "(이름 없음)"}: ${text}` : text;
    if (slot) slot.ctrl.line("error", t);
    else line("error", t);
    if ($("chat").hidden) {  // 다른 화면(규칙 등)에서 막힌 요청: 머리줄 아래에
      $("dock-err").textContent = t;
      $("dock-err").hidden = false;
    }
  };
  try {
    const r = await request(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) },
      path.endsWith("/messages") ? 45000 : undefined);  // 보내기는 서버가 이어받기 요약(25초) · 로그인 확인(10초)을 마칠 때까지
    if (r.ok) return await r.json();
    const d = (await r.json().catch(() => ({}))).detail;  // 검사 실패(422)는 목록으로 온다
    say(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : `오류 ${r.status}`);
  } catch {
    if (!leaving) say(lost);
  }
  return null;
}

function refreshSoon() {  // 끝난 턴마다 부르지 않게 0.3초로 모은다
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 300);
}

async function refresh() {
  if (document.hidden) return;
  try {
    const r = await request("/api/sessions");
    tunnelDown = false;
    if (r.ok) list = await r.json();
  } catch {
    tunnelDown = !leaving;
  }
  if (list) {
    if (list.key_labels) applyKeyLabels(list.key_labels);
    if (list.models) applyModelCatalog(list.models);
    if (!draftInit) {
      draftInit = true;
      if (list.model) draft.model = list.model;
      if (list.permission_mode) draft.permission_mode = list.permission_mode;
      if (list.work_dirs?.length) draft.work_dir = list.work_dirs[0];
    }
    if (list.models) fillModels($("ctl-engine").value || draft.engine, $("ctl-model").value || draft.model);
    const dirs = $("ctl-dir");
    if (dirs.options.length !== list.work_dirs.length) {
      dirs.replaceChildren(...list.work_dirs.map((w) => option(w, w)));
    }
    const prevLen = openTabs.length;
    openTabs = openTabs.filter((id) => Boolean(sessionOf(id)));
    if (openTabs.length !== prevLen) saveTabs();
    if (splitBootTree) {
      const boot = splitBootTree;
      splitBootTree = null;
      restoreBootTree(boot);
    }
    let splitTabsChanged = false;
    for (const p of [...splitMap.values()]) {
      const before = p.tabs.length;
      p.tabs = p.tabs.filter((id) => Boolean(sessionOf(id)));
      if (!p.tabs.length) closeSplit(p);
      else if (!p.sid || !sessionOf(p.sid)) setSlotSid(p, p.tabs[0]);
      else if (p.tabs.length !== before) splitTabsChanged = true;
    }
    if (splitTabsChanged) {
      saveSplit();
      drawTabs();
    }

    const want = hashSid();
    if (want) {
      if (sessionOf(want)) {
        if (want !== current) switchTo(want);
      } else {
        if (current !== null) switchTo(null);
        if (isChatHash()) history.replaceState(null, "", "#chat");
      }
    } else if (isChatHash()) {
      if (current !== null) switchTo(null);
    } else if (current && !sessionOf(current)) {
      switchTo(null);
    }

    const last = list.gate.last;  // 다른 기기 · 탭에서 바꾼 규칙도 15초 안에
    if (gateSeen !== null && last && last.id > gateSeen) {
      line("meta", `규칙 바뀜: ${last.name} ${last.on ? "켬" : "끔"}(${when(last.t)})`);
      rules.reload();
    }
    gateSeen = last?.id ?? 0;
  }
  drawHeader();
  drawTabs();
  drawList();
  drawHead();
  drawAllSplits();
  fillSettings();
  updateComposer();
  share();
}

// 그리기: 머리줄 · 상단 세션 탭 · 세션 목록 · 대화 머리줄 · 입력창 -------------------------------------
function drawHeader() {
  const warn = [];
  if (list) {
    const { login, agy_login, broken, gate } = list;
    const activeEng = current ? (sessionOf(current)?.engine || "claude") : (!$("chat").hidden ? draft.engine : "claude");
    if (activeEng === "agy") {
      if (agy_login && !agy_login.ok) warn.push(agy_login.reason);
      if (agy_login?.warn) warn.push(agy_login.warn);
    } else {
      if (login && !login.ok) warn.push(login.reason);
      if (login?.warn) warn.push(login.warn);
    }
    if (broken.length) warn.push(`읽지 못한 세션 ${broken.length}개: ${broken.join(", ")}`);
    if (gate.off.length) warn.push(`꺼진 규칙: ${gate.off.map((o) => `${o.name}(${when(o.t)})`).join(" · ")}`);
  }
  if (tunnelDown) warn.push("연결 안 됨: 터널(ssh -N) 확인");
  const text = warn.join(" · ");
  if ($("warn").textContent !== text) $("warn").textContent = text;  // 같은 경고를 15초마다 다시 알리지 않게
  $("warn").hidden = !warn.length;
}

function clampRatio(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(0.85, Math.max(0.15, n)) : 0.5;
}

function listLeaves(node, out = []) {
  if (!node) return out;
  if (node.type === "leaf") {
    out.push(node.id);
    return out;
  }
  listLeaves(node.a, out);
  listLeaves(node.b, out);
  return out;
}

const countLeaves = (node) => listLeaves(node).length;

function containsLeaf(node, id) {
  if (!node) return false;
  if (node.type === "leaf") return node.id === id;
  return containsLeaf(node.a, id) || containsLeaf(node.b, id);
}

function splitLeafInTree(node, targetId, newId, dir) {
  if (!node) return null;
  if (node.type === "leaf") {
    if (node.id !== targetId) return node;
    const splitDir = (dir === "left" || dir === "right") ? "row" : "col";
    const before = (dir === "left" || dir === "top");
    const added = { type: "leaf", id: newId };
    return { type: "split", dir: splitDir, ratio: 0.5, a: before ? added : node, b: before ? node : added };
  }
  return {
    type: "split",
    dir: node.dir,
    ratio: node.ratio,
    a: splitLeafInTree(node.a, targetId, newId, dir),
    b: splitLeafInTree(node.b, targetId, newId, dir),
  };
}

function removeLeafInTree(node, targetId) {
  if (!node) return null;
  if (node.type === "leaf") return node.id === targetId ? null : node;
  const a = removeLeafInTree(node.a, targetId);
  const b = removeLeafInTree(node.b, targetId);
  if (a && b) return { type: "split", dir: node.dir, ratio: node.ratio, a, b };
  return a || b;
}

function replaceLeafIdInTree(node, oldId, newId) {
  if (!node) return null;
  if (node.type === "leaf") return node.id === oldId ? { type: "leaf", id: newId } : node;
  return {
    type: "split",
    dir: node.dir,
    ratio: node.ratio,
    a: replaceLeafIdInTree(node.a, oldId, newId),
    b: replaceLeafIdInTree(node.b, oldId, newId),
  };
}

function swapLeavesInTree(node, idA, idB) {
  if (!node) return null;
  if (node.type === "leaf") {
    if (node.id === idA) return { type: "leaf", id: idB };
    if (node.id === idB) return { type: "leaf", id: idA };
    return node;
  }
  return {
    type: "split",
    dir: node.dir,
    ratio: node.ratio,
    a: swapLeavesInTree(node.a, idA, idB),
    b: swapLeavesInTree(node.b, idA, idB),
  };
}

const getPaneTabs = (paneId) => (paneId === "main" ? openTabs : (splitMap.get(paneId)?.tabs || []));
const getPaneActiveSid = (paneId) => (paneId === "main" ? current : (splitMap.get(paneId)?.sid || null));
const getPaneTabsEl = (paneId) => (paneId === "main" ? $("chat-tabs") : (splitMap.get(paneId)?.tabsEl || null));
const savePaneTabs = (paneId) => (paneId === "main" ? saveTabs() : saveSplit());

function findSplitHoldingSession(sid) {
  if (!sid) return null;
  for (const sl of splitMap.values()) {
    if (sl.sid === sid || sl.tabs.includes(sid)) return sl;
  }
  return null;
}

function findPaneHoldingSession(sid) {
  if (!sid) return null;
  if (current === sid || openTabs.includes(sid)) return "main";
  return findSplitHoldingSession(sid)?.id || null;
}

function pingPane(paneId) {
  const node = paneId === "main" ? $("pane-main") : splitMap.get(paneId)?.el;
  if (!node) return;
  node.classList.remove("is-ping");
  void node.offsetWidth;
  node.classList.add("is-ping");
  setTimeout(() => node.classList.remove("is-ping"), 550);
}

function setActivePane(paneId) {
  const next = (paneId === "main" || splitMap.has(paneId)) ? paneId : "main";
  const changedPane = activePaneId !== next;
  activePaneId = next;
  $("pane-main")?.classList.toggle("is-focused", activePaneId === "main");
  for (const sl of splitMap.values()) sl.el.classList.toggle("is-focused", sl.id === activePaneId);
  if (changedPane && list) share();
}

function activateTabInPane(paneId, sid) {
  setActivePane(paneId);
  if (paneId === "main") {
    if (current !== sid) switchTo(sid);
    else {
      drawTabs();
      drawList();
      share();
    }
    return;
  }
  const slot = splitMap.get(paneId);
  if (slot) {
    if (slot.sid !== sid) setSlotSid(slot, sid);
    else slot.el.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

function restoreBootTree(raw) {
  const mainKeep = hashSid() || current;
  const claimed = new Set(mainKeep ? [mainKeep] : []);
  const splitClaimed = new Set();
  const build = (n) => {
    if (!n || typeof n !== "object") return null;
    if (n.t === "m") return { type: "leaf", id: "main" };
    if (n.t === "s") {
      const savedTabs = Array.isArray(n.tabs)
        ? [...new Set(n.tabs.filter((x) => typeof x === "string" && sessionOf(x) && !claimed.has(x)))]
        : [];
      const sid = (n.sid && sessionOf(n.sid) && !claimed.has(n.sid)) ? n.sid : (savedTabs[0] || null);
      if (!sid || splitMap.size >= MAX_PANES - 1) return null;
      if (!savedTabs.includes(sid)) savedTabs.unshift(sid);
      for (const tid of savedTabs) {
        claimed.add(tid);
        splitClaimed.add(tid);
      }
      const slot = createSplitSlot(sid, savedTabs);
      return { type: "leaf", id: slot.id };
    }
    if (n.t === "p") {
      const a = build(n.a), b = build(n.b);
      if (a && b) return { type: "split", dir: n.d === "col" ? "col" : "row", ratio: clampRatio(n.r), a, b };
      return a || b;
    }
    return null;
  };
  let built = build(raw);
  if (!built) {
    saveSplit();
    return;
  }
  if (splitClaimed.size) {
    const nextMainTabs = openTabs.filter((id) => !splitClaimed.has(id));
    if (nextMainTabs.length !== openTabs.length) {
      openTabs = nextMainTabs;
      saveTabs();
    }
  }
  if (!containsLeaf(built, "main")) built = { type: "split", dir: "row", ratio: 0.5, a: { type: "leaf", id: "main" }, b: built };
  layoutTree = built;
  renderLayout();
  for (const slot of splitMap.values()) {
    slot.text.value = slot.sid ? (drafts.get(slot.sid) ?? "") : "";
    slot.ctrl.restart();
  }
  drawTabs();
  saveSplit();
  share();
}

function attachPaneHeaderDrag(headEl, getDragInfo) {
  headEl.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target.closest(".ctab, button, select, input, summary, a, details")) return;
    const info = getDragInfo();
    if (!info) return;
    beginDrag({ sid: info.sid, name: info.name, fromPaneId: info.paneId, fromTabIdx: -1, x: e.clientX, y: e.clientY });
  });
}

function createSplitSlot(initialSid, initialTabs = []) {
  const id = `sp${++paneSeq}`;
  const pane = el("section", "cpane spane");
  pane.ariaLabel = "분할 세션";
  pane.dataset.pane = id;

  const tabsEl = el("nav", "ctabs");
  tabsEl.ariaLabel = "열린 세션 탭";
  tabsEl.dataset.pane = id;
  const tabs = [...new Set([...(initialTabs || []), ...(initialSid ? [initialSid] : [])].filter(Boolean))];

  const head = el("div", "chead shead");
  const dot = el("span", "dot wait");
  dot.title = "연결 상태";
  const titleEl = el("strong", "stitle");
  const infoWrap = el("span", "cmeta");
  const infoSpan = el("span", "split-info");
  const turnSpan = el("span", "split-turn");
  infoWrap.append(infoSpan, " ", turnSpan);
  const sp = el("span", "sp");
  head.append(dot, titleEl, infoWrap, sp);

  const stage = el("div", "cstage is-empty");
  const empty = el("div", "cempty");
  empty.append(el("strong", "", "분할 창"), el("p", "meta", "연결된 세션이 없습니다"));
  const logEl = el("div", "clog");
  logEl.role = "log";
  logEl.ariaLive = "polite";
  const newerEl = el("button", "btn sm newer-btn");
  newerEl.append(icon("chev"), "새 내용");
  newerEl.type = "button";
  newerEl.hidden = true;

  const dock = el("div", "sdock");
  const cwrap = el("div", "cwrap");
  const slashPop = el("div", "slash-pop");
  slashPop.hidden = true;
  const form = el("form", "cbox");
  const attList = el("div", "att-list");
  attList.hidden = true;
  const fileInput = el("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.hidden = true;
  fileInput.accept = $("attach-input")?.accept || "";
  const text = el("textarea", "stext");
  text.rows = 1;
  text.placeholder = "메시지 보내기";
  text.ariaLabel = "분할 세션 메시지";
  const cbar = el("div", "cbar");

  const plusWrap = el("div", "mwrap");
  const plusBtn = el("button", "mpill plus-btn");
  plusBtn.type = "button";
  plusBtn.ariaHasPopup = "menu";
  plusBtn.ariaExpanded = "false";
  plusBtn.ariaLabel = "추가 작업";
  plusBtn.title = "파일 첨부 · 명령";
  const pIco = icon("plus");
  if (pIco) plusBtn.append(pIco);
  const popPlus = el("div", "mpop mpop-plus");
  popPlus.role = "menu";
  popPlus.hidden = true;
  const attachBtn = el("button", "mopt");
  attachBtn.type = "button";
  const clipIco = icon("clip");
  if (clipIco) attachBtn.append(clipIco);
  attachBtn.append(el("span", "", "파일 또는 사진 추가"));
  const slashBtn = el("button", "mopt");
  slashBtn.type = "button";
  slashBtn.append(el("span", "mono mslash", "/"), el("span", "", "슬래시 명령어"));
  popPlus.append(attachBtn, slashBtn);
  plusWrap.append(plusBtn, popPlus);

  const modelWrap = el("div", "mwrap");
  const modelBtn = el("button", "mpill model-pill");
  modelBtn.type = "button";
  modelBtn.ariaHasPopup = "menu";
  modelBtn.ariaExpanded = "false";
  const popModel = el("div", "mpop mpop-model");
  popModel.role = "menu";
  popModel.hidden = true;
  const popTop = el("div", "mtop");
  const popEngSeg = el("div", "mseg");
  const engC = el("button", "mseg-b", "Claude");
  engC.type = "button";
  engC.dataset.eng = "claude";
  const engA = el("button", "mseg-b", "Antigravity");
  engA.type = "button";
  engA.dataset.eng = "agy";
  popEngSeg.append(engC, engA);
  const refreshBtn = el("button", "mref-btn");
  refreshBtn.type = "button";
  refreshBtn.ariaLabel = "모델 목록 갱신";
  refreshBtn.title = "모델 목록 갱신";
  const refIco = icon("refresh");
  if (refIco) refreshBtn.append(refIco);
  popTop.append(popEngSeg, refreshBtn);
  const popModelList = el("div", "mgrp");
  const popEffortSec = el("div");
  const popEffortHead = el("div", "mhead", "노력 수준");
  const popEffortSeg = el("div", "meff");
  popEffortSec.append(el("div", "msep"), popEffortHead, popEffortSeg);
  const popModeHead = el("div", "mhead", "권한 모드");
  const popModeSeg = el("div", "mseg mseg-3");
  popModel.append(popTop, popModelList, popEffortSec, el("div", "msep"), popModeHead, popModeSeg);
  modelWrap.append(modelBtn, popModel);

  const cbarSp = el("span", "sp");
  const stopBtn = el("button", "btn bad sm", "중지");
  stopBtn.type = "button";
  stopBtn.hidden = true;
  const sendBtn = el("button", "btn csend");
  sendBtn.type = "submit";
  sendBtn.ariaLabel = "보내기";
  sendBtn.title = "보내기";
  const sndIco = icon("send");
  if (sndIco) sendBtn.append(sndIco);
  cbar.append(plusWrap, modelWrap, cbarSp, stopBtn, sendBtn);
  form.append(attList, fileInput, text, cbar);
  cwrap.append(slashPop, form);
  dock.append(cwrap);
  stage.append(empty, logEl, newerEl, dock);
  pane.append(tabsEl, head, stage);

  const slot = {
    id, el: pane, tabsEl, tabs, dot, title: titleEl, info: infoSpan, turn: turnSpan,
    stage, empty, logEl, newerEl, dock, slashPop, form, attList, fileInput, text,
    plusBtn, popPlus, attachBtn, slashBtn, modelBtn, popModel, refreshBtn,
    popEngSeg, popModelList, popEffortSec, popEffortHead, popEffortSeg, popModeHead, popModeSeg,
    sendBtn, stopBtn,
    sid: initialSid || null, sending: false, pendingFiles: [], slashIdx: 0, slashHits: [], ctrl: null,
  };
  slot.ctrl = createPane({
    logEl, newerEl, turnEl: turnSpan, dotEl: dot,
    getSid: () => slot.sid,
    onEmpty: () => syncSplitEmpty(slot),
    onBusyChange: () => updateSplitComposer(slot),
    onHandoff: (sid) => handoffOn(sid),
    onSwitchModel: (sid) => changeSession(sid, { model: "sonnet" }),
    onQuickSend: (sid, text, opts) => sendPromptText(sid, text, opts),
    onFocusInput: (sid) => focusPaneComposer(sid),
  });

  attachPaneHeaderDrag(head, () => (slot.sid ? {
    sid: slot.sid,
    name: sessionOf(slot.sid)?.name || "(이름 없음)",
    paneId: slot.id,
  } : null));
  attachPaneHeaderDrag(tabsEl, () => (slot.sid ? {
    sid: slot.sid,
    name: sessionOf(slot.sid)?.name || "(이름 없음)",
    paneId: slot.id,
  } : null));
  plusBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleSlotMenu(slot, plusBtn, popPlus);
  });
  modelBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleSlotMenu(slot, modelBtn, popModel);
  });
  refreshBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    refreshModelsCatalog(refreshBtn);
  });
  attachBtn.addEventListener("click", () => {
    closeMenus();
    fileInput.click();
  });
  fileInput.addEventListener("change", (e) => {
    addSlotFiles(slot, e.target.files);
    e.target.value = "";
  });
  slashBtn.addEventListener("click", () => {
    closeMenus();
    if (!text.value) text.value = "/";
    updateSlotSlash(slot, true);
    text.focus();
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    sendSplit(slot);
  });
  text.addEventListener("keydown", (e) => {
    if (!slashPop.hidden && slot.slashHits.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        slot.slashIdx = (slot.slashIdx + (e.key === "ArrowDown" ? 1 : slot.slashHits.length - 1)) % slot.slashHits.length;
        markSlashActive(slashPop, slot.slashIdx);
        return;
      }
      if (e.key === "Tab" || (e.key === "Enter" && !e.ctrlKey && !e.metaKey && !e.shiftKey
          && text.value.startsWith("/") && !/\s/.test(text.value))) {
        e.preventDefault();
        pickToBox(text, slashPop, slot.slashHits[slot.slashIdx], slot);
        return;
      }
    }
    if (e.key === "Enter" && !e.isComposing && (!e.shiftKey || e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      sendSplit(slot);
    } else if (e.key === "Escape") {
      slashPop.hidden = true;
      slot.slashHits = [];
    }
  });
  text.addEventListener("input", () => updateSlotSlash(slot));
  text.addEventListener("paste", (e) => {
    if (!e.clipboardData?.files?.length) return;
    e.preventDefault();
    addSlotFiles(slot, e.clipboardData.files);
  });
  form.addEventListener("dragover", (e) => {
    if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
    e.preventDefault();
    form.classList.add("drag");
  });
  form.addEventListener("dragleave", () => form.classList.remove("drag"));
  form.addEventListener("drop", (e) => {
    form.classList.remove("drag");
    if (!e.dataTransfer?.files?.length) return;
    e.preventDefault();
    addSlotFiles(slot, e.dataTransfer.files);
  });
  stopBtn.addEventListener("click", async () => {
    if (!slot.sid || !await ask("이 턴을 멈출까요?", "", { ok: "멈추기", cancel: "닫기", danger: true })) return;
    slot.ctrl.setStopping(true);
    updateSplitComposer(slot);
    if (!(await post(`/api/sessions/${slot.sid}/stop`, {}))) slot.ctrl.setStopping(false);
    updateSplitComposer(slot);
    refreshSoon();
  });
  dot.addEventListener("click", () => slot.ctrl.openStream());

  splitMap.set(id, slot);
  return slot;
}

function buildLayoutNode(node) {
  if (node.type === "leaf") {
    const paneEl = node.id === "main" ? $("pane-main") : splitMap.get(node.id)?.el;
    if (paneEl) paneEl.style.flex = "";
    return paneEl || $("pane-main");
  }
  const group = el("div", `sp-group sp-${node.dir}`);
  const aEl = buildLayoutNode(node.a);
  const bEl = buildLayoutNode(node.b);
  aEl.style.flex = `${node.ratio} 1 0px`;
  bEl.style.flex = `${1 - node.ratio} 1 0px`;

  const bar = el("div", "sp-resizer");
  bar.dataset.dir = node.dir;
  bar.title = "끌어서 크기 조절 · 더블클릭 50:50";
  bar.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    bar.classList.add("on");
    const onMove = (ev) => {
      const rect = group.getBoundingClientRect();
      const raw = node.dir === "row"
        ? (rect.width ? (ev.clientX - rect.left) / rect.width : 0.5)
        : (rect.height ? (ev.clientY - rect.top) / rect.height : 0.5);
      node.ratio = clampRatio(raw);
      aEl.style.flex = `${node.ratio} 1 0px`;
      bEl.style.flex = `${1 - node.ratio} 1 0px`;
    };
    const onUp = () => {
      bar.classList.remove("on");
      removeEventListener("pointermove", onMove);
      removeEventListener("pointerup", onUp);
      removeEventListener("pointercancel", onUp);
      saveSplit();
    };
    addEventListener("pointermove", onMove);
    addEventListener("pointerup", onUp);
    addEventListener("pointercancel", onUp);
  });
  bar.addEventListener("dblclick", () => {
    node.ratio = 0.5;
    aEl.style.flex = "0.5 1 0px";
    bEl.style.flex = "0.5 1 0px";
    saveSplit();
  });

  group.append(aEl, bar, bEl);
  return group;
}

function renderLayout() {
  const panes = $("chat-panes"), preview = $("drop-preview");
  const root = buildLayoutNode(layoutTree);
  const existing = [...panes.children].filter((c) => c !== preview);
  for (const child of existing) {
    if (child !== root) child.remove();
  }
  if (root.parentElement !== panes) panes.insertBefore(root, preview);
  const n = countLeaves(layoutTree);
  panes.classList.toggle("is-split", n > 1);
  panes.classList.toggle("is-dense", n >= 3);
  setActivePane(activePaneId);
}

function promoteSplitToMain(preferSlotId = null) {
  let slot = preferSlotId && splitMap.has(preferSlotId) ? splitMap.get(preferSlotId) : null;
  if (!slot) {
    const firstId = listLeaves(layoutTree).find((lid) => lid !== "main" && splitMap.has(lid));
    slot = firstId ? splitMap.get(firstId) : null;
  }
  if (!slot) return false;
  if (slot.sid) drafts.set(slot.sid, slot.text.value);
  const withoutMain = removeLeafInTree(layoutTree, "main");
  const nextTree = replaceLeafIdInTree(withoutMain, slot.id, "main") || { type: "leaf", id: "main" };
  slot.ctrl.closeStream();
  splitMap.delete(slot.id);
  openTabs = slot.tabs.length ? [...slot.tabs] : (slot.sid ? [slot.sid] : []);
  saveTabs();
  layoutTree = nextTree;
  activePaneId = "main";
  renderLayout();
  switchTo(slot.sid || openTabs[0] || null);
  saveSplit();
  changed();
  return true;
}

function closeTabInPane(paneId, id) {
  if (paneId === "main") {
    const idx = openTabs.indexOf(id);
    if (idx === -1) return;
    openTabs.splice(idx, 1);
    saveTabs();
    if (id === current) {
      if (!openTabs.length && splitMap.size > 0) {
        promoteSplitToMain();
        return;
      }
      const next = openTabs[idx] ?? openTabs[idx - 1] ?? null;
      switchTo(next);
    } else {
      drawTabs();
    }
    return;
  }
  const slot = splitMap.get(paneId);
  if (!slot) return;
  const idx = slot.tabs.indexOf(id);
  if (idx === -1) return;
  slot.tabs.splice(idx, 1);
  if (!slot.tabs.length) {
    closeSplit(slot);
    return;
  }
  if (slot.sid === id) {
    const next = slot.tabs[idx] ?? slot.tabs[idx - 1] ?? null;
    setSlotSid(slot, next);
  } else {
    saveSplit();
    drawTabs();
  }
}

function detachTabFromPane(paneId, sid, preferPromoteSlotId = null) {
  if (paneId === "main") {
    const idx = openTabs.indexOf(sid);
    if (idx === -1) return;
    openTabs.splice(idx, 1);
    saveTabs();
    if (sid === current) {
      if (!openTabs.length && splitMap.size > 0) {
        promoteSplitToMain(preferPromoteSlotId);
        return;
      }
      switchTo(openTabs[idx] ?? openTabs[idx - 1] ?? null);
    } else {
      drawTabs();
    }
    return;
  }
  const slot = splitMap.get(paneId);
  if (!slot) return;
  const idx = slot.tabs.indexOf(sid);
  if (idx === -1) return;
  slot.tabs.splice(idx, 1);
  if (!slot.tabs.length) {
    closeSplit(slot);
    return;
  }
  if (slot.sid === sid) {
    setSlotSid(slot, slot.tabs[idx] ?? slot.tabs[idx - 1]);
  } else {
    saveSplit();
    drawTabs();
  }
}

function clearTabIndicators() {
  for (const bar of $("chat-panes").querySelectorAll(".ctabs")) {
    bar.classList.remove("drop-target");
    for (const t of bar.querySelectorAll(".ctab")) {
      t.classList.remove("drop-before", "drop-after", "dragging");
    }
  }
}

function hideDrag() {
  $("drag-ghost").hidden = true;
  $("drop-preview").hidden = true;
  clearTabIndicators();
  document.body.classList.remove("is-dragging-tab");
}

function beginDrag({ sid, name, fromPaneId, fromTabIdx, x, y }) {
  if (!sid) return;
  dragState = {
    sid,
    name: name || "(이름 없음)",
    fromPaneId: fromPaneId || null,
    fromTabIdx: typeof fromTabIdx === "number" ? fromTabIdx : -1,
    startX: x,
    startY: y,
    active: false,
    targetPaneId: null,
    targetDir: "",
    tabDropPaneId: null,
    tabDropIdx: -1,
    tabDropSide: "",
  };
}

function findTabBarDrop(clientX, clientY) {
  if (!dragState || (dragState.fromTabIdx < 0 && dragState.fromPaneId)) return null;
  const bars = [...$("chat-panes").querySelectorAll(".ctabs")];
  const bar = bars.find((b) => {
    const r = b.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom;
  });
  if (!bar) return null;
  const paneId = bar.dataset.pane || bar.closest(".cpane")?.dataset.pane || "main";
  bar.classList.add("drop-target");
  const tabEls = [...bar.querySelectorAll(".ctab")];
  let hitIdx = -1, side = "after";
  if (tabEls.length) {
    tabEls.forEach((elTab, i) => {
      if (hitIdx !== -1) return;
      const r = elTab.getBoundingClientRect();
      if (clientX <= r.right) {
        hitIdx = i;
        side = clientX < r.left + r.width * 0.5 ? "before" : "after";
      }
    });
    if (hitIdx === -1) hitIdx = tabEls.length - 1;
    tabEls[hitIdx].classList.add(side === "before" ? "drop-before" : "drop-after");
  }
  return { paneId, idx: hitIdx, side };
}

function findPaneDrop(clientX, clientY) {
  const panesEl = $("chat-panes");
  const cRect = panesEl.getBoundingClientRect();
  if (clientX < cRect.left || clientX > cRect.right || clientY < cRect.top || clientY > cRect.bottom) return null;
  const leaves = [...panesEl.querySelectorAll(".cpane")];
  let hit = leaves.find((elNode) => {
    const r = elNode.getBoundingClientRect();
    return clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom;
  });
  if (!hit) hit = leaves[0];
  if (!hit) return null;
  const pRect = hit.getBoundingClientRect();
  const paneId = hit.dataset.pane || "main";
  let allowEdge = false;
  if (dragState?.fromTabIdx >= 0) {
    const srcTabs = getPaneTabs(dragState.fromPaneId);
    const sameSoleDisplayed = srcTabs.length <= 1 && getPaneActiveSid(dragState.fromPaneId) === dragState.sid;
    if (paneId === dragState.fromPaneId) {
      allowEdge = !sameSoleDisplayed && countLeaves(layoutTree) < MAX_PANES;
    } else {
      allowEdge = countLeaves(layoutTree) < MAX_PANES || sameSoleDisplayed;
    }
  } else if (dragState?.fromPaneId) {
    allowEdge = paneId !== dragState.fromPaneId;
  } else {
    allowEdge = countLeaves(layoutTree) < MAX_PANES;
  }
  let dir = "center";
  if (allowEdge && pRect.width > 0 && pRect.height > 0) {
    const dL = (clientX - pRect.left) / pRect.width;
    const dR = (pRect.right - clientX) / pRect.width;
    const dT = (clientY - pRect.top) / pRect.height;
    const dB = (pRect.bottom - clientY) / pRect.height;
    const minD = Math.min(dL, dR, dT, dB);
    if (minD < EDGE_SNAP) {
      if (minD === dL) dir = "left";
      else if (minD === dR) dir = "right";
      else if (minD === dT) dir = "top";
      else dir = "bottom";
    }
  }
  if (dir === "center") {
    if (dragState?.fromPaneId === paneId && dragState.fromTabIdx < 0) return null;
    if (dragState?.fromPaneId === paneId && dragState.fromTabIdx >= 0 && dragState.sid === getPaneActiveSid(paneId)) return null;
  }
  const x = pRect.left - cRect.left, y = pRect.top - cRect.top, w = pRect.width, h = pRect.height;
  const pad = 4;
  if (dir === "left") return { paneId, dir, left: x + pad, top: y + pad, width: Math.max(40, w * 0.5 - pad - 2), height: Math.max(40, h - pad * 2), label: "왼쪽으로 분할" };
  if (dir === "right") return { paneId, dir, left: x + w * 0.5 + 2, top: y + pad, width: Math.max(40, w * 0.5 - pad - 2), height: Math.max(40, h - pad * 2), label: "오른쪽으로 분할" };
  if (dir === "top") return { paneId, dir, left: x + pad, top: y + pad, width: Math.max(40, w - pad * 2), height: Math.max(40, h * 0.5 - pad - 2), label: "위쪽으로 분할" };
  if (dir === "bottom") return { paneId, dir, left: x + pad, top: y + h * 0.5 + 2, width: Math.max(40, w - pad * 2), height: Math.max(40, h * 0.5 - pad - 2), label: "아래쪽으로 분할" };
  return { paneId, dir: "center", left: x + pad, top: y + pad, width: Math.max(40, w - pad * 2), height: Math.max(40, h - pad * 2), label: "이 창에 열기" };
}

function renderPaneTabBar(bar, paneId, tabsArr, activeSid, opts = {}) {
  if (!bar) return;
  bar.dataset.pane = paneId;
  const nodes = [];
  tabsArr.forEach((id, idx) => {
    const s = sessionOf(id);
    if (!s) return;
    const isAct = id === activeSid;
    const tab = el("div", isAct ? "ctab on" : "ctab");
    tab.role = "tab";
    tab.tabIndex = 0;
    tab.ariaSelected = String(isAct);
    tab.dataset.sid = id;
    tab.dataset.pane = paneId;
    tab.dataset.idx = String(idx);

    const go = el("span", "ctab-go");
    const name = s.name || "(이름 없음)";
    go.title = `${name} — 끌어서 창 분할 또는 탭 이동`;
    if (s.status === "running") go.append(el("i", "rdot"));  // 응답 중 점
    go.append(el("span", "cnm", name));

    const x = el("button", "ctab-x");
    x.append(icon("x"));
    x.type = "button";
    x.ariaLabel = `${name} 탭 닫기`;
    x.addEventListener("click", (e) => {
      e.stopPropagation();
      closeTabInPane(paneId, id);
    });

    tab.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".ctab-x")) return;
      beginDrag({ sid: id, name, fromPaneId: paneId, fromTabIdx: idx, x: e.clientX, y: e.clientY });
    });
    tab.addEventListener("click", (e) => {
      if (e.target.closest(".ctab-x") || Date.now() < suppressClickUntil) return;
      activateTabInPane(paneId, id);
    });
    tab.addEventListener("keydown", (e) => {
      if (e.target === x) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        activateTabInPane(paneId, id);
      }
    });
    tab.append(go, x);
    nodes.push(tab);
  });

  if (opts.showNew) {
    const add = el("button", "ctab-new");
    add.append(icon("plus"));
    add.type = "button";
    add.id = "tab-new";
    add.title = "새 세션";
    add.ariaLabel = "새 세션";
    add.ariaCurrent = activeSid === null ? "page" : null;
    add.addEventListener("click", () => {
      setActivePane("main");
      if (location.hash !== "#chat") location.hash = "#chat";
      if (current !== null) switchTo(null);
    });
    nodes.push(add);
  }
  bar.replaceChildren(...nodes);
}

function drawTabs() {
  renderPaneTabBar($("chat-tabs"), "main", openTabs, current, { showNew: true });
  for (const slot of splitMap.values()) {
    renderPaneTabBar(slot.tabsEl, slot.id, slot.tabs, slot.sid, { showNew: false });
  }
}

function drawList() {
  if (!list) return;
  const sorted = sortSessions(list.sessions);
  const label = (s) => `${s.status === "running" ? "● " : ""}${s.pinned ? "★ " : ""}${s.name || "(이름 없음)"}${s.engine !== "agy" && KEY_IDS.has(s.billing) ? ` · ${billingLabel(s.billing)}` : ""}`;
  const rows = sorted.map((s) => [s.id, label(s), s.archived]);
  const key = JSON.stringify([rows, current]);
  if (key === listKey) return;  // 그대로면 다시 만들지 않는다(펼친 목록이 닫히지 않게)
  listKey = key;
  const shelf = el("optgroup");
  shelf.label = "보관함";
  const live = [option("", "+ 새 세션")];
  for (const [id, text, archived] of rows) {
    if (archived) shelf.append(option(id, text));
    else live.push(option(id, text));
  }
  sel.replaceChildren(...live, ...(shelf.children.length ? [shelf] : []));
  sel.value = current ?? "";
}

function drawHead() {
  const s = sessionOf(current);
  const multiDir = (list?.work_dirs?.length || 0) > 1;
  $("title").textContent = s ? s.name || "(이름 없음)" : (draft.name.trim() || "새 세션");
  $("info").textContent = s
    ? [multiDir ? s.work_dir?.split(/[\\/]/).pop() : "", s.engine === "agy" || !KEY_IDS.has(s.billing) ? "" : billingLabel(s.billing),
      s.handoff ? "이어받기 대기" : ""].filter(Boolean).join(" · ")
    : (multiDir && draft.work_dir ? draft.work_dir.split(/[\\/]/).pop() : "");
}

// 화면 분할(VS Code/Antigravity 방식 이진 분할 트리 · 최대 6창) ------------------------------
function drawSplitHead(slot) {
  const s = sessionOf(slot.sid);
  const multiDir = (list?.work_dirs?.length || 0) > 1;
  slot.title.textContent = s ? (s.name || "(이름 없음)") : "세션 없음";
  slot.info.textContent = s
    ? [multiDir ? s.work_dir?.split(/[\\/]/).pop() : "", s.engine === "agy" || !KEY_IDS.has(s.billing) ? "" : billingLabel(s.billing),
      s.handoff ? "이어받기 대기" : ""].filter(Boolean).join(" · ")
    : "";
}

function syncSplitControls(slot) {
  const s = sessionOf(slot.sid);
  const eng = s ? (s.engine || "claude") : "claude";
  const model = s ? s.model : (eng === "agy" ? "gemini-4-carbon-high" : "sonnet");
  const eff = s ? (s.effort || "") : "";
  const activeEff = eng === "agy" ? (splitAgyModel(model).effort || eff) : eff;
  const mode = s ? (s.permission_mode || "auto") : "auto";
  const busy = Boolean(s) && s.status !== "idle" && slot.ctrl.isBusy();
  const disabled = !s || Boolean(s.archived) || busy;

  setModelPill(slot.modelBtn, eng, model, activeEff, mode, !s || Boolean(s.archived));
  slot.plusBtn.disabled = !s || Boolean(s.archived);
  slot.attachBtn.disabled = !s || Boolean(s.archived);
  slot.fileInput.disabled = !s || Boolean(s.archived);
  renderModelPop({
    popEngSeg: slot.popEngSeg,
    popModelList: slot.popModelList,
    popEffortSec: slot.popEffortSec,
    popEffortHead: slot.popEffortHead,
    popEffortSeg: slot.popEffortSeg,
    popModeHead: slot.popModeHead,
    popModeSeg: slot.popModeSeg,
    eng, model, effort: eff, mode, disabled,
    onEngine: (nextEng) => switchSessionEngine(slot.sid, nextEng),
    onModel: (nextModel, nextEff) => {
      closeMenus();
      changeSession(slot.sid, nextEff !== undefined ? { model: nextModel, effort: nextEff } : { model: nextModel });
    },
    onEffort: (nextModel, nextEff) => {
      changeSession(slot.sid, nextModel ? { model: nextModel, effort: nextEff } : { effort: nextEff });
    },
    onMode: (nextMode) => {
      closeMenus();
      changeSession(slot.sid, { permission_mode: nextMode });
    },
  });
  if (!slot.popModel.hidden) positionPop(slot.modelBtn, slot.popModel);
}

function updateSplitComposer(slot) {
  const s = sessionOf(slot.sid);
  const ready = Boolean(list) && Boolean(s);
  const archived = Boolean(s?.archived);
  const busy = Boolean(s) && slot.ctrl.isBusy() && s?.status !== "idle";
  const stoppingNow = slot.ctrl.isStopping();
  slot.sendBtn.hidden = busy;
  slot.stopBtn.hidden = !busy;
  slot.stopBtn.disabled = stoppingNow;
  slot.stopBtn.textContent = stoppingNow ? "중지 중" : "중지";
  slot.sendBtn.disabled = slot.sending || !ready || archived;
  slot.text.disabled = !ready || archived;
  slot.text.placeholder = !s
    ? "세션을 선택하세요"
    : archived ? "보관함의 세션" : s.engine === "agy" ? "Antigravity에 요청" : "Claude에 요청";
  syncSplitControls(slot);
  slot.ctrl.syncPrompts();
}

function drawAllSplits() {
  for (const slot of splitMap.values()) {
    drawSplitHead(slot);
    updateSplitComposer(slot);
  }
}

function setSlotSid(slot, sid) {
  if (slot.sid) drafts.set(slot.sid, slot.text.value);
  slot.sid = sid || null;
  if (slot.sid && !slot.tabs.includes(slot.sid)) slot.tabs.push(slot.sid);
  saveSplit();
  slot.pendingFiles = [];
  drawAttachTo(slot.attList, slot.pendingFiles);
  slot.slashPop.hidden = true;
  slot.slashHits = [];
  slot.text.value = slot.sid ? (drafts.get(slot.sid) ?? "") : "";
  slot.ctrl.restart();
  drawTabs();
  drawSplitHead(slot);
  updateSplitComposer(slot);
  changed();
  share();
}

function closeSplit(slot) {
  if (!splitMap.has(slot.id)) return;
  if (slot.sid) drafts.set(slot.sid, slot.text.value);
  slot.ctrl.closeStream();
  splitMap.delete(slot.id);
  if (activePaneId === slot.id) activePaneId = "main";
  const next = removeLeafInTree(layoutTree, slot.id);
  layoutTree = next || { type: "leaf", id: "main" };
  renderLayout();
  saveSplit();
  drawTabs();
  changed();
  share();
}

function dropTabIntoPaneBar(dstPaneId, sid, toIdx, fromPaneId, fromTabIdx) {
  if (!sid || !sessionOf(sid)) return;
  const dstTabs = getPaneTabs(dstPaneId);
  if (fromPaneId === dstPaneId && fromTabIdx >= 0) {
    let targetIdx = toIdx;
    if (targetIdx > fromTabIdx) targetIdx -= 1;
    if (targetIdx !== fromTabIdx && fromTabIdx < dstTabs.length) {
      const moved = dstTabs.splice(fromTabIdx, 1)[0];
      dstTabs.splice(targetIdx, 0, moved);
      savePaneTabs(dstPaneId);
      drawTabs();
    }
    return;
  }
  const existingIdx = dstTabs.indexOf(sid);
  let insertIdx = typeof toIdx === "number" && toIdx >= 0 ? toIdx : dstTabs.length;
  if (existingIdx !== -1) {
    dstTabs.splice(existingIdx, 1);
    if (existingIdx < insertIdx) insertIdx -= 1;
  }
  insertIdx = Math.max(0, Math.min(dstTabs.length, insertIdx));
  dstTabs.splice(insertIdx, 0, sid);
  savePaneTabs(dstPaneId);

  for (const sl of [...splitMap.values()]) {
    if (sl.id !== dstPaneId && (sl.tabs.includes(sid) || sl.sid === sid)) {
      detachTabFromPane(sl.id, sid);
    }
  }
  activateTabInPane(dstPaneId, sid);
  if (dstPaneId !== "main" && (openTabs.includes(sid) || current === sid)) {
    detachTabFromPane("main", sid, dstPaneId);
  }
  share();
}

function splitPaneAt(targetPaneId, dir, sid, fromPaneId, fromTabIdx = -1) {
  if (!sid || !sessionOf(sid)) return;
  if (!fromPaneId) {
    const holder = findPaneHoldingSession(sid);
    if (holder) {
      fromPaneId = holder;
      fromTabIdx = getPaneTabs(holder).indexOf(sid);
    }
  }
  if (dir === "center") {
    if (fromPaneId && fromTabIdx < 0) {
      if (fromPaneId === targetPaneId) return;
      layoutTree = swapLeavesInTree(layoutTree, fromPaneId, targetPaneId);
      setActivePane(targetPaneId);
      renderLayout();
      saveSplit();
      drawTabs();
      changed();
      share();
      return;
    }
    if (fromPaneId === targetPaneId && fromTabIdx >= 0) {
      activateTabInPane(targetPaneId, sid);
      return;
    }
    dropTabIntoPaneBar(targetPaneId, sid, getPaneTabs(targetPaneId).length, fromPaneId, fromTabIdx);
    return;
  }

  // 창 헤더 드래그: 창 자체를 대상 창 가장자리로 이동
  if (fromPaneId && fromTabIdx < 0) {
    if (fromPaneId === targetPaneId) return;
    const trimmed = removeLeafInTree(layoutTree, fromPaneId);
    if (trimmed && containsLeaf(trimmed, targetPaneId)) {
      layoutTree = splitLeafInTree(trimmed, targetPaneId, fromPaneId, dir);
      setActivePane(fromPaneId);
      renderLayout();
      saveSplit();
      drawTabs();
      changed();
      share();
    }
    return;
  }

  // 탭 드래그: 탭 하나만 떼어 새 분할 창을 만들고, 원본 창에 남은 유일한 활성 탭이면 창 자체를 이동
  if (fromPaneId && fromTabIdx >= 0) {
    const srcTabs = getPaneTabs(fromPaneId);
    const sameSoleDisplayed = srcTabs.length <= 1 && getPaneActiveSid(fromPaneId) === sid;
    if (sameSoleDisplayed) {
      if (fromPaneId === targetPaneId) return;
      const trimmed = removeLeafInTree(layoutTree, fromPaneId);
      if (trimmed && containsLeaf(trimmed, targetPaneId)) {
        layoutTree = splitLeafInTree(trimmed, targetPaneId, fromPaneId, dir);
        setActivePane(fromPaneId);
        renderLayout();
        saveSplit();
        drawTabs();
        changed();
        share();
      }
      return;
    }
    if (countLeaves(layoutTree) >= MAX_PANES) return;
    const slot = createSplitSlot(sid, [sid]);
    layoutTree = splitLeafInTree(layoutTree, targetPaneId, slot.id, dir);
    detachTabFromPane(fromPaneId, sid);
    setActivePane(slot.id);
    renderLayout();
    saveSplit();
    slot.text.value = drafts.get(sid) ?? "";
    slot.ctrl.restart();
    drawTabs();
    drawSplitHead(slot);
    updateSplitComposer(slot);
    changed();
    share();
    return;
  }

  if (countLeaves(layoutTree) >= MAX_PANES) return;
  const slot = createSplitSlot(sid, [sid]);
  layoutTree = splitLeafInTree(layoutTree, targetPaneId, slot.id, dir);
  setActivePane(slot.id);
  renderLayout();
  saveSplit();
  slot.text.value = drafts.get(sid) ?? "";
  slot.ctrl.restart();
  drawTabs();
  drawSplitHead(slot);
  updateSplitComposer(slot);
  changed();
  share();
}

async function uploadAttachments(sid, files, onErr) {
  const uploaded = [];
  for (const f of files) {
    try {
      const r = await request(`/api/sessions/${sid}/attachments?name=${encodeURIComponent(f.name)}`,
        { method: "POST", headers: { "content-type": "application/octet-stream" }, body: f }, 120000);
      if (!r.ok) {
        const d = (await r.json().catch(() => ({}))).detail;
        onErr(`${f.name}: ${typeof d === "string" ? d : `첨부 오류 ${r.status}`}`);
        return null;
      }
      uploaded.push(await r.json());
    } catch {
      if (!leaving) onErr(`${f.name}: 파일을 올리지 못했습니다(연결 확인)`);
      return null;
    }
  }
  return uploaded;
}

async function sendSplit(slot) {
  const sid = slot.sid;
  const text = slot.text.value.trim();
  if (!sid || (!text && !slot.pendingFiles.length) || slot.sendBtn.hidden || slot.sendBtn.disabled) return;
  slot.sending = true;
  updateSplitComposer(slot);
  const uploaded = slot.pendingFiles.length
    ? await uploadAttachments(sid, slot.pendingFiles, (msg) => slot.ctrl.line("error", msg))
    : [];
  if (!uploaded) {
    slot.sending = false;
    updateSplitComposer(slot);
    return;
  }
  const payloadText = uploaded.length
    ? `[첨부 파일]\n${uploaded.map((u) => `- ${u.path}`).join("\n")}\n\n${text || "첨부한 파일을 확인해 주세요."}`
    : text;
  const ok = await post(`/api/sessions/${sid}/messages`, { text: payloadText }, LOST_SEND);
  slot.sending = false;
  if (ok) {
    if (slot.sid === sid || drafts.get(sid)?.trim() === text) drafts.delete(sid);
    slot.pendingFiles = [];
    drawAttachTo(slot.attList, slot.pendingFiles);
    slot.slashPop.hidden = true;
    slot.slashHits = [];
    if (slot.sid === sid) {
      if (slot.text.value.trim() === text) slot.text.value = "";
      slot.ctrl.setBusy(true);
      slot.ctrl.stickBottom();
    }
    const s = sessionOf(sid);
    if (s) s.status = "running";
  }
  updateSplitComposer(slot);
  refreshSoon();
}

function fillModels(engine, selected) {
  const rows = getEngineModels(engine);
  const selEl = $("ctl-model");
  selEl.replaceChildren(...rows.map(([v, label]) => option(v, label)));
  const valid = rows.some(([v]) => v === selected);
  const fallback = engine === "agy" ? (list?.agy_model || "gemini-4-carbon-high") : (list?.model || "sonnet");
  selEl.value = valid ? selected : fallback;
  syncControls();
}

async function refreshModelsCatalog(btn) {
  const btns = [btn, $("pop-refresh"), ...[...splitMap.values()].map((p) => p.refreshBtn)].filter(Boolean);
  for (const b of btns) {
    b.disabled = true;
    b.classList.add("spin");
  }
  try {
    const res = await post("/api/models/refresh", {});
    if (res?.models) {
      if (list) list.models = res.models;
      applyModelCatalog(res.models);
      fillModels($("ctl-engine").value || draft.engine, $("ctl-model").value || draft.model);
      drawAllSplits();
      const stamp = res.models.updated ? `모델 목록 갱신 (${when(res.models.updated)})` : "모델 목록 갱신";
      for (const b of btns) b.title = stamp;
    }
  } finally {
    for (const b of btns) {
      b.disabled = false;
      b.classList.remove("spin");
    }
  }
}

let pendingFiles = [];

const fmtBytes = (n) => (n < 1024 ? `${n}B` : n < 1048576 ? `${(n / 1024).toFixed(1)}KB` : `${(n / 1048576).toFixed(1)}MB`);

function drawAttachTo(boxEl, files) {
  boxEl.hidden = !files.length;
  boxEl.replaceChildren(...files.map((f, idx) => {
    const chip = el("span", "att");
    chip.title = `${f.name} · ${fmtBytes(f.size)}`;
    chip.append(el("span", "", `${f.name} (${fmtBytes(f.size)})`));
    const rm = el("button");
    rm.append(icon("x"));
    rm.type = "button";
    rm.ariaLabel = `${f.name} 첨부 취소`;
    rm.addEventListener("click", () => {
      files.splice(idx, 1);
      drawAttachTo(boxEl, files);
    });
    chip.append(rm);
    return chip;
  }));
}

const drawAttach = () => drawAttachTo($("attach-list"), pendingFiles);

function pushFilesTo(filesArray, incoming, boxEl, onErr) {
  const xs = [...(incoming || [])];
  if (!xs.length) return;
  for (const f of xs) {
    if (filesArray.length >= 10) {
      onErr("한 번에 최대 10개까지 첨부할 수 있습니다");
      break;
    }
    if (f.size > 20 * 1048576) {
      onErr(`${f.name}: 20MiB를 넘어 첨부할 수 없습니다`);
      continue;
    }
    if (f.size === 0) {
      onErr(`${f.name}: 빈 파일은 첨부할 수 없습니다`);
      continue;
    }
    filesArray.push(f);
  }
  drawAttachTo(boxEl, filesArray);
}

const addFiles = (files) => pushFilesTo(pendingFiles, files, $("attach-list"), (m) => line("error", m));
const addSlotFiles = (slot, files) => pushFilesTo(slot.pendingFiles, files, slot.attList, (m) => slot.ctrl.line("error", m));

function closeMenus(except = null) {
  for (const [bid, pid] of [["plus-btn", "pop-plus"], ["pill-model", "pop-model"]]) {
    const p = $(pid);
    if (p === except) continue;
    p.hidden = true;
    $(bid).ariaExpanded = "false";
  }
  for (const slot of splitMap.values()) {
    if (slot.popPlus !== except) {
      slot.popPlus.hidden = true;
      slot.plusBtn.ariaExpanded = "false";
    }
    if (slot.popModel !== except) {
      slot.popModel.hidden = true;
      slot.modelBtn.ariaExpanded = "false";
    }
  }
}

function modelPillLabel(eng, model, effort, mode) {
  const mLabel = eng === "agy"
    ? shortModel(model)
    : (getClaudeModels().find((r) => r[0] === model)?.[1] || shortModel(model));
  const eff = eng === "agy" ? (splitAgyModel(model).effort || effort || "") : (effort || "medium");
  const effText = eff ? effortLabel(eff) : "";
  return [engineLabel(eng), mLabel, effText, modeLabel(mode || "auto")].filter(Boolean).join(" · ");
}

function setModelPill(btn, eng, model, effort, mode, disabled) {
  const label = modelPillLabel(eng, model, effort, mode);
  btn.title = label;
  btn.disabled = Boolean(disabled);
  const existing = btn.querySelector(".mpill-t");
  if (existing) {
    if (existing.textContent !== label) existing.textContent = label;
    return;
  }
  const nodes = [el("span", "mpill-t", label)];
  const chev = icon("chev");
  if (chev) nodes.push(chev);
  btn.replaceChildren(...nodes);
}

function renderModelPop({
  popEngSeg, popModelList, popEffortSec, popEffortHead, popEffortSeg,
  popModeHead, popModeSeg, eng, model, effort, mode, disabled,
  onEngine, onModel, onEffort, onMode,
}) {
  const activeEff = eng === "agy" ? (splitAgyModel(model).effort || effort || "") : (effort || "medium");
  for (const b of popEngSeg.children) {
    b.classList.toggle("on", b.dataset.eng === eng);
    b.disabled = disabled;
    b.onclick = () => {
      if (!disabled && b.dataset.eng !== eng) onEngine(b.dataset.eng);
    };
  }

  const chkSvg = () => icon("check");
  if (eng === "agy") {
    const curFam = splitAgyModel(model).family;
    popModelList.replaceChildren(...getAgyFamilies().map(([fam, label]) => {
      const on = fam === curFam;
      const b = el("button", on ? "mopt on" : "mopt");
      b.type = "button";
      b.disabled = disabled;
      b.append(el("span", "", label));
      if (on) {
        const c = chkSvg();
        if (c) {
          c.classList.add("chk");
          b.append(c);
        }
      }
      b.addEventListener("click", () => {
        const nextModel = resolveAgyModel(fam, activeEff);
        const nextEff = splitAgyModel(nextModel).effort;
        onModel(nextModel, nextEff);
      });
      return b;
    }));
  } else {
    popModelList.replaceChildren(...getClaudeModels().map(([val, label]) => {
      const on = val === model;
      const b = el("button", on ? "mopt on" : "mopt");
      b.type = "button";
      b.disabled = disabled;
      b.append(el("span", "", label));
      if (on) {
        const c = chkSvg();
        if (c) {
          c.classList.add("chk");
          b.append(c);
        }
      }
      b.addEventListener("click", () => onModel(val));
      return b;
    }));
  }

  const effRows = engineEfforts(eng, model);
  popEffortSec.hidden = !effRows.length;
  popEffortHead.textContent = "노력 수준";
  popEffortSeg.replaceChildren(...effRows.map(([v, label]) => {
    const b = el("button", v === activeEff ? "on" : "", label);
    b.type = "button";
    b.disabled = disabled;
    b.addEventListener("click", () => {
      if (eng === "agy") {
        const nextModel = resolveAgyModel(splitAgyModel(model).family, v);
        onEffort(nextModel, v);
      } else {
        onEffort(null, v);
      }
    });
    return b;
  }));

  popModeHead.textContent = "권한 모드";
  popModeSeg.replaceChildren(...engineModes(eng).map(([v, label]) => {
    const b = el("button", v === mode ? "mseg-b on" : "mseg-b", label);
    b.type = "button";
    b.dataset.mode = v;
    b.disabled = disabled;
    b.addEventListener("click", () => {
      if (!disabled) onMode(v);
    });
    return b;
  }));
}

function applyModelAndEffort(model, effort) {
  $("ctl-model").value = model;
  $("ctl-effort").value = effort;
  if (!current) {
    draft.model = model;
    draft.effort = effort;
    drawHead();
    syncEmpty();
    syncControls();
    return;
  }
  change({ model, effort });
}

function syncControls() {
  const eng = $("ctl-engine").value || "claude";
  const mSel = $("ctl-model");
  const model = mSel.value || (eng === "agy" ? "gemini-4-carbon-high" : "sonnet");
  const eff = $("ctl-effort").value || "";
  const activeEff = eng === "agy" ? (splitAgyModel(model).effort || eff) : eff;
  const mode = $("ctl-mode").value || "auto";

  setModelPill($("pill-model"), eng, model, activeEff, mode, mSel.disabled);
  $("mode-badge").hidden = true;
  $("attach-btn").disabled = $("attach-input").disabled;

  renderModelPop({
    popEngSeg: $("pop-eng-seg"),
    popModelList: $("pop-model-list"),
    popEffortSec: $("pop-effort-sec"),
    popEffortHead: $("pop-effort-head"),
    popEffortSeg: $("pop-effort-seg"),
    popModeHead: $("pop-mode-head"),
    popModeSeg: $("pop-mode-seg"),
    eng, model, effort: eff, mode, disabled: mSel.disabled,
    onEngine: (nextEng) => {
      $("ctl-engine").value = nextEng;
      $("ctl-engine").dispatchEvent(new Event("change"));
    },
    onModel: (nextModel, nextEff) => {
      closeMenus();
      if (eng === "agy") {
        applyModelAndEffort(nextModel, nextEff);
      } else {
        mSel.value = nextModel;
        mSel.dispatchEvent(new Event("change"));
      }
    },
    onEffort: (nextModel, nextEff) => {
      if (eng === "agy") {
        applyModelAndEffort(nextModel, nextEff);
      } else {
        $("ctl-effort").value = nextEff;
        $("ctl-effort").dispatchEvent(new Event("change"));
      }
    },
    onMode: (nextMode) => {
      closeMenus();
      $("ctl-mode").value = nextMode;
      $("ctl-mode").dispatchEvent(new Event("change"));
    },
  });

  const chkSvg = () => icon("check");
  const dirSel = $("ctl-dir");
  $("pop-dir-sec").hidden = dirSel.hidden || !dirSel.options.length;
  $("pop-dir-list").replaceChildren(...[...dirSel.options].map((o) => {
    const b = el("button", o.value === dirSel.value ? "mopt on" : "mopt");
    b.type = "button";
    b.disabled = dirSel.disabled;
    b.append(el("span", "", o.value.split(/[\\/]/).pop() || o.value));
    if (o.value === dirSel.value) {
      const c = chkSvg();
      if (c) {
        c.classList.add("chk");
        b.append(c);
      }
    }
    b.addEventListener("click", () => {
      dirSel.value = o.value;
      closeMenus();
      dirSel.dispatchEvent(new Event("change"));
    });
    return b;
  }));
  if (!$("pop-model").hidden) positionPop($("pill-model"), $("pop-model"));
}

function positionPop(btn, pop) {
  const r = btn.getBoundingClientRect();
  const spaceAbove = r.top - 16;
  const spaceBelow = innerHeight - r.bottom - 16;
  if (spaceAbove >= 220 || spaceAbove >= spaceBelow) {
    pop.style.top = "";
    pop.style.bottom = `${Math.round(innerHeight - r.top + 6)}px`;
    pop.style.maxHeight = `${Math.max(180, Math.min(460, Math.floor(spaceAbove)))}px`;
  } else {
    pop.style.bottom = "";
    pop.style.top = `${Math.round(r.bottom + 6)}px`;
    pop.style.maxHeight = `${Math.max(180, Math.min(460, Math.floor(spaceBelow)))}px`;
  }
  const pw = pop.offsetWidth || 272;
  const lx = Math.min(Math.max(10, r.left), Math.max(10, innerWidth - pw - 10));
  pop.style.left = `${Math.round(lx)}px`;
}

function toggleMenu(btn, pop) {
  if (!pop.hidden) {
    closeMenus();
    return;
  }
  closeMenus(pop);
  slashBox.hidden = true;
  slashHits = [];
  for (const sl of splitMap.values()) {
    sl.slashPop.hidden = true;
    sl.slashHits = [];
  }
  closeSettings();
  syncControls();
  pop.hidden = false;
  positionPop(btn, pop);
  btn.ariaExpanded = "true";
}

function toggleSlotMenu(slot, btn, pop) {
  if (!pop.hidden) {
    closeMenus();
    return;
  }
  closeMenus(pop);
  slashBox.hidden = true;
  slashHits = [];
  for (const sl of splitMap.values()) {
    sl.slashPop.hidden = true;
    sl.slashHits = [];
  }
  closeSettings();
  syncSplitControls(slot);
  pop.hidden = false;
  positionPop(btn, pop);
  btn.ariaExpanded = "true";
}

addEventListener("resize", () => { closeMenus(); closeSettings(); });
$("slist").addEventListener("scroll", () => closeSettings(), { passive: true });

$("plus-btn").addEventListener("click", (e) => {
  e.stopPropagation();
  toggleMenu($("plus-btn"), $("pop-plus"));
});
$("pill-model").addEventListener("click", (e) => {
  e.stopPropagation();
  toggleMenu($("pill-model"), $("pop-model"));
});
$("pop-refresh").addEventListener("click", (e) => {
  e.stopPropagation();
  refreshModelsCatalog($("pop-refresh"));
});
$("attach-btn").addEventListener("click", () => {
  closeMenus();
  $("attach-input").click();
});
$("attach-input").addEventListener("change", (e) => {
  addFiles(e.target.files);
  e.target.value = "";
});

function updateComposer() {
  const s = sessionOf(current);
  const ready = Boolean(list) && (current === null || Boolean(s));
  const archived = Boolean(s?.archived);
  const busy = Boolean(s) && mainPane.isBusy() && s?.status !== "idle";  // 끝 줄을 못 적은 턴(디스크 가득 등)에 묶이지 않게 목록 상태도 본다
  const stoppingNow = mainPane.isStopping();
  const eng = s ? (s.engine || "claude") : draft.engine;
  $("send").hidden = busy;
  $("stop").hidden = !busy;
  $("stop").disabled = stoppingNow;
  $("stop").textContent = stoppingNow ? "중지 중" : "중지";
  $("send").disabled = sending || !ready || archived;
  box.disabled = $("plus-btn").disabled = $("slash-btn").disabled = !ready || archived;  // 도는 동안에도 다음 글은 써 둘 수 있다
  $("attach-input").disabled = !ready || archived || sending;
  box.placeholder = archived ? "보관함의 세션" : eng === "agy" ? "Antigravity에 요청" : "Claude에 요청";
  $("ctl-engine").disabled = !ready || busy || archived || Boolean(s?.flow);
  $("ctl-model").disabled = !ready || busy || archived;
  $("ctl-effort").disabled = !ready || busy || archived;
  $("ctl-mode").disabled = !ready || busy || archived;
  $("ctl-dir").hidden = !list || Boolean(s) || list.work_dirs.length < 2;
  $("ctl-dir").disabled = !ready;
  syncControls();
  syncSettings();
  mainPane.syncPrompts();
}

function positionSettings(anchor, pop) {
  const r = anchor.getBoundingClientRect();
  const pw = pop.offsetWidth || 204;
  const ph = pop.offsetHeight || 120;
  let lx = r.right + 6;
  let ty = r.top;
  if (lx + pw > innerWidth - 10) {
    lx = r.right - pw;
    ty = r.bottom + 6;
  }
  lx = Math.min(Math.max(10, lx), Math.max(10, innerWidth - pw - 10));
  ty = Math.min(Math.max(10, ty), Math.max(10, innerHeight - ph - 10));
  pop.style.left = `${Math.round(lx)}px`;
  pop.style.top = `${Math.round(ty)}px`;
}

function closeSettings() {
  const pop = $("settings");
  if (pop) pop.hidden = true;
  if (settingsAnchor) settingsAnchor.ariaExpanded = "false";
  for (const b of document.querySelectorAll('.smorebtn[aria-expanded="true"], #head-more[aria-expanded="true"]')) {
    b.ariaExpanded = "false";
  }
  settingsSid = null;
  settingsAnchor = null;
}

let modalState = null;

function syncSettings() {
  const targetSid = !$("settings").hidden ? settingsSid : current;
  const s = sessionOf(targetSid);
  const ready = Boolean(list) && Boolean(s);
  const busy = Boolean(s) && s.status !== "idle";
  const archived = Boolean(s?.archived);
  const eng = s ? (s.engine || "claude") : draft.engine;
  $("settings").classList.toggle("is-archived", archived);
  $("ren-act").hidden = archived;
  $("pin-act").hidden = archived;
  $("del-act").hidden = !archived;
  $("settings-sep").hidden = archived;
  $("prune-open").hidden = archived;
  $("bill-open").hidden = archived;
  $("ren-act").disabled = !ready || busy;
  $("pin-act").disabled = !ready;
  $("archive").disabled = !ready || busy;
  $("del-act").disabled = !ready || busy || !archived;
  $("prune-open").disabled = !ready || busy;
  $("bill-open").disabled = !ready || busy;
  $("pin-act").classList.toggle("on", Boolean(s?.pinned));
  $("pin-act").title = s?.pinned ? "즐겨찾기 해제" : "즐겨찾기";
  $("pin-act").ariaLabel = s?.pinned ? "즐겨찾기 해제" : "즐겨찾기";
  $("archive").classList.toggle("on", archived);
  $("archive").title = archived ? "보관함에서 꺼내기" : "보관";
  $("archive").ariaLabel = archived ? "보관함에서 꺼내기" : "보관";
  $("prune-tag").hidden = !s?.handoff;
  $("bill-tag").textContent = eng === "agy" ? "구독" : billingLabel(s?.billing || "sub");
  if (!$("settings").hidden && settingsSid) {
    if (settingsAnchor && !settingsAnchor.isConnected) {
      const nextAnchor = [...$("slist").querySelectorAll(".smorebtn")].find((b) => b.dataset.sid === settingsSid);
      if (nextAnchor) {
        settingsAnchor = nextAnchor;
        settingsAnchor.ariaExpanded = "true";
      }
    }
    if (settingsAnchor?.isConnected) positionSettings(settingsAnchor, $("settings"));
  }
}

function openSettingsFor(sid, anchor) {
  const pop = $("settings");
  if (!pop.hidden && settingsSid === sid && settingsAnchor === anchor) {
    closeSettings();
    return;
  }
  closeMenus();
  slashBox.hidden = true;
  slashHits = [];
  for (const sl of splitMap.values()) {
    sl.slashPop.hidden = true;
    sl.slashHits = [];
  }
  if (settingsAnchor && settingsAnchor !== anchor) settingsAnchor.ariaExpanded = "false";
  settingsSid = sid ?? null;
  settingsAnchor = anchor || null;
  pop.hidden = false;
  syncSettings();
  if (settingsAnchor) {
    settingsAnchor.ariaExpanded = "true";
    positionSettings(settingsAnchor, pop);
  }
}

function closeActionModal() {
  const bg = $("act-modal");
  if (bg) bg.hidden = true;
  modalState = null;
}

function openActionModal(kind, sid) {
  const s = sessionOf(sid);
  if (!s) return;
  const eng = s.engine || "claude";
  const isAgy = eng === "agy";
  modalState = { kind, sid, billing: s.billing || "sub" };
  $("amodal-title").textContent = kind === "prune" ? "가지치기" : kind === "delete" ? "세션 삭제" : "과금 변경";

  const makeRow = (ok, text, tag) => {
    const row = el("div", "amodal-row");
    const l = el("div", "amodal-l");
    const ic = icon(ok ? "check" : "x");
    ic.classList.add(ok ? "amodal-ok-ic" : "amodal-no-ic");
    l.append(ic, el("span", "", text));
    const tg = el("span", ok ? "amodal-tag" : "amodal-tag warn", tag);
    row.append(l, tg);
    return row;
  };

  const rows = kind === "prune"
    ? [
        [true, "핵심 요약 (목표 · 결정 · 수정 파일 · 남은 일)", "자동 생성"],
        [true, "직전 2~3턴 원문 · 작업 폴더 파일", "그대로 유지"],
        [false, "기존 긴 로그 · 이전 세션 ID (다음 메시지부터)", "새 방 분리"],
      ]
    : kind === "delete"
      ? [
          [false, `${s.name || "(이름 없음)"} 대화 기록 · 요약`, "영구 삭제"],
          [true, "작업 폴더의 코드 · 문서 파일", "그대로 유지"],
        ]
      : (isAgy
          ? [[false, "Antigravity 세션은 구독 과금만 지원합니다", "변경 불가"]]
          : [
              [true, "현재 세션 메모리 · 대화 흐름", "100% 유지"],
              [true, "요약 · 새 방 생성 없이 같은 세션 이어쓰기", "결제만 변경"],
              [true, "다음 턴부터 선택한 결제 수단 즉시 적용", "언제든 복구"],
            ]);

  $("amodal-list").replaceChildren(...rows.map(([ok, text, tag]) => makeRow(ok, text, tag)));

  const billBox = $("amodal-bill");
  billBox.replaceChildren();
  billBox.hidden = !(kind === "billing" && !isAgy);
  if (!billBox.hidden) {
    const keys = list?.keys;
    for (const k of ["sub", "key1", "key2"]) {
      const b = el("button", modalState.billing === k ? "abill-btn on" : "abill-btn");
      b.type = "button";
      b.dataset.bill = k;
      const spent = keys?.spent?.[k];
      const sub = k === "sub" ? "월 구독" : (typeof spent === "number" ? `오늘 $${spent.toFixed(2)}${keys.limit == null ? "" : ` / $${keys.limit}`}` : "쓴 만큼 과금");
      b.append(el("span", "", billingLabel(k)), el("small", "", sub));
      b.addEventListener("click", () => {
        modalState.billing = k;
        for (const x of billBox.querySelectorAll(".abill-btn")) x.classList.toggle("on", x.dataset.bill === k);
      });
      billBox.append(b);
    }
  }

  const okBtn = $("amodal-ok");
  okBtn.className = kind === "delete" ? "btn bad" : "btn pri";  // 대화 상자 단추 한 꼴(조각 72, docs/ui.md)
  okBtn.hidden = kind === "billing" && isAgy;
  okBtn.textContent = kind === "prune" ? (s.handoff ? "적용 해제" : "적용") : kind === "delete" ? "삭제" : "변경 적용";
  $("act-modal").hidden = false;
}

async function deleteSession(sid) {
  const ok = await post(`/api/sessions/${sid}/delete`, {});
  if (!ok) return;
  drafts.delete(sid);
  attached.delete(sid);
  if (list?.sessions) list.sessions = list.sessions.filter((s) => s.id !== sid);
  const holder = findPaneHoldingSession(sid);
  if (holder) closeTabInPane(holder, sid);
  else if (current === sid) switchTo(null);
  drawList();
  share();
  await refresh();
}

// 세션 · 설정 ---------------------------------------------------------------
function openFromSidebar(id) {
  if (!id || !sessionOf(id)) return;
  closeSettings();
  const holder = findPaneHoldingSession(id);
  if (holder) {
    const switchedPane = holder !== activePaneId;
    activateTabInPane(holder, id);
    if (switchedPane) pingPane(holder);
    if (!$("chat").hidden) {
      const wantHash = current ? `#chat/${current}` : "#chat";
      if (location.hash !== wantHash) history.replaceState(null, "", wantHash);
    }
    drawList();
    share();
    return;
  }
  const targetPaneId = (activePaneId === "main" || splitMap.has(activePaneId)) ? activePaneId : "main";
  if (targetPaneId === "main") {
    if (current && openTabs.includes(current)) {
      const idx = openTabs.indexOf(current);
      openTabs.splice(idx, 1, id);
      saveTabs();
    } else {
      addTab(id);
    }
    switchTo(id);
    return;
  }
  const slot = splitMap.get(targetPaneId);
  if (!slot) {
    switchTo(id);
    return;
  }
  const idx = slot.sid ? slot.tabs.indexOf(slot.sid) : -1;
  if (idx !== -1) slot.tabs.splice(idx, 1, id);
  else slot.tabs.push(id);
  setSlotSid(slot, id);
  if (!$("chat").hidden) {
    const wantHash = current ? `#chat/${current}` : "#chat";
    if (location.hash !== wantHash) history.replaceState(null, "", wantHash);
  }
  drawList();
}
document.addEventListener("sessionpick", (e) => openFromSidebar(e.detail?.id));

function switchTo(id) {
  closeSettings();
  const existingSplit = id ? findSplitHoldingSession(id) : null;
  if (existingSplit) {
    activateTabInPane(existingSplit.id, id);
    pingPane(existingSplit.id);
    if (!$("chat").hidden) {
      const wantHash = current ? `#chat/${current}` : "#chat";
      if (location.hash !== wantHash) history.replaceState(null, "", wantHash);
    }
    drawList();
    share();
    return;
  }
  drafts.set(current ?? NEW_DRAFT, box.value);
  attached.set(current ?? NEW_DRAFT, pendingFiles);
  current = id || null;
  if (current) addTab(current);
  setActivePane("main");
  box.value = drafts.get(current ?? NEW_DRAFT) ?? "";
  pendingFiles = attached.get(current ?? NEW_DRAFT) ?? [];
  drawAttach();
  if (!$("chat").hidden) {
    const wantHash = current ? `#chat/${current}` : "#chat";
    if (location.hash !== wantHash) history.replaceState(null, "", wantHash);  // 대화 화면일 때만 주소에
  }
  fillSettings(true);
  restart();
  drawHeader();
  drawTabs();
  drawList();
  drawHead();
  updateComposer();
  updateSlash();
  share();
}

function fillSettings(forceName = false) {
  const s = sessionOf(current);
  const eng = s ? (s.engine || "claude") : draft.engine;
  $("ctl-engine").value = eng;
  fillModels(eng, s ? s.model : draft.model);
  $("ctl-effort").value = s ? (s.effort || (eng === "claude" ? "medium" : "")) : draft.effort;
  $("ctl-mode").value = s ? s.permission_mode : draft.permission_mode;
  if (!s && list?.work_dirs?.length) {
    if (!draft.work_dir || !list.work_dirs.includes(draft.work_dir)) draft.work_dir = list.work_dirs[0];
    $("ctl-dir").value = draft.work_dir;
  }
  syncEmpty();
  syncControls();
  syncSettings(forceName);
}

async function changeSession(sid, fields) {
  if (!sid) return false;
  const s = await post(`/api/sessions/${sid}`, fields);
  if (s && sessionOf(s.id)) Object.assign(sessionOf(s.id), s);
  drawHeader();
  drawTabs();
  drawList();
  drawHead();
  drawAllSplits();
  fillSettings(true);
  updateComposer();
  refreshSoon();
  share();
  return Boolean(s);
}

async function sendPromptText(sid, text, opts = {}) {
  if (!sid || !text) return false;
  const s = sessionOf(sid);
  if (!s || s.archived || s.status === "running") return false;
  if (opts.permission_mode && s.permission_mode !== opts.permission_mode) {
    const switched = await changeSession(sid, { permission_mode: opts.permission_mode });
    if (!switched) return false;
  }
  const ok = await post(`/api/sessions/${sid}/messages`, { text }, LOST_SEND);
  if (!ok) return false;
  s.status = "running";
  if (current === sid) {
    mainPane.setBusy(true);
    mainPane.stickBottom();
  }
  for (const sl of splitMap.values()) {
    if (sl.sid === sid) {
      sl.ctrl.setBusy(true);
      sl.ctrl.stickBottom();
      updateSplitComposer(sl);
    }
  }
  updateComposer();
  refreshSoon();
  return true;
}

function focusPaneComposer(sid) {
  if (current === sid) {
    setActivePane("main");
    box.focus();
    return;
  }
  for (const sl of splitMap.values()) {
    if (sl.sid === sid) {
      setActivePane(sl.id);
      sl.text.focus();
      return;
    }
  }
}

const change = (fields) => changeSession(current, fields);

function handoffOn(sid = current) {
  if (sid) openActionModal("prune", sid);
}

sel.addEventListener("change", () => switchTo(sel.value || null));
$("head-more").addEventListener("click", (e) => {
  e.stopPropagation();
  openSettingsFor(current, $("head-more"));
});
document.addEventListener("opensettings", (e) => {
  const { id, anchor } = e.detail || {};
  if (id && anchor) openSettingsFor(id, anchor);
});
document.addEventListener("click", (e) => {
  const pop = $("settings");
  const path = e.composedPath();
  if (!pop.hidden && !path.includes(pop) && !(settingsAnchor && path.includes(settingsAnchor))) closeSettings();
  if (!e.composedPath().some((n) => n?.classList?.contains?.("mwrap"))) closeMenus();
  if (!slashBox.hidden && !e.target.closest("#slash, #slash-btn, #text")) {
    slashBox.hidden = true;
    slashHits = [];
  }
  for (const sl of splitMap.values()) {
    if (!sl.slashPop.hidden && !sl.slashPop.contains(e.target) && e.target !== sl.text && !sl.slashBtn.contains(e.target)) {
      sl.slashPop.hidden = true;
      sl.slashHits = [];
    }
  }
});
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "u" && !$("chat").hidden && !$("attach-input").disabled) {
    e.preventDefault();
    closeMenus();
    $("attach-input").click();
    return;
  }
  if (e.key !== "Escape") return;
  slashBox.hidden = true;
  slashHits = [];
  for (const sl of splitMap.values()) {
    sl.slashPop.hidden = true;
    sl.slashHits = [];
  }
  closeSettings();
  closeActionModal();
  closeMenus();
});
async function switchSessionEngine(sid, eng) {
  const s = sessionOf(sid);
  if (!s || eng === (s.engine || "claude")) return false;
  const mapMode = (m) => (eng === "agy" ? (m === "acceptEdits" ? "accept-edits" : m) : (m === "accept-edits" ? "acceptEdits" : m));
  const mapEffort = (model, eff) => (eng === "agy" ? splitAgyModel(model).effort : eff);
  if (eng === "agy" && s.billing !== "sub" && KEY_IDS.has(s.billing)) {
    if (!await ask("구독 과금으로 바꿀까요?", "Antigravity 세션은 구독 과금만 지원합니다. 구독 과금으로 바꾸고 에이전트를 전환합니다", { ok: "바꾸기" })) return false;
  }
  const valid = getEngineModels(eng).some(([v]) => v === s.model);
  const nextModel = valid ? s.model : (eng === "agy" ? (list?.agy_model || "gemini-4-carbon-high") : (list?.model || "sonnet"));
  await changeSession(sid, {
    engine: eng,
    model: nextModel,
    permission_mode: mapMode(s.permission_mode || "auto"),
    effort: mapEffort(nextModel, s.effort || "medium"),
  });
  return true;
}

$("ctl-engine").addEventListener("change", async () => {
  const eng = $("ctl-engine").value;
  const mapMode = (m) => (eng === "agy" ? (m === "acceptEdits" ? "accept-edits" : m) : (m === "accept-edits" ? "acceptEdits" : m));
  const mapEffort = (model, eff) => (eng === "agy" ? splitAgyModel(model).effort : eff);
  if (!current) {
    draft.engine = eng;
    fillModels(eng, draft.model);
    draft.model = $("ctl-model").value;
    draft.permission_mode = mapMode(draft.permission_mode);
    draft.effort = mapEffort(draft.model, draft.effort);
    fillSettings();
    updateComposer();
    drawHead();
    drawHeader();
    updateSlash();
    return;
  }
  const ok = await switchSessionEngine(current, eng);
  if (!ok) $("ctl-engine").value = sessionOf(current)?.engine || "claude";
});
$("ctl-model").addEventListener("change", () => {
  const model = $("ctl-model").value;
  if (!current) {
    draft.model = model;
    drawHead();
    syncEmpty();
    syncControls();
    return;
  }
  change({ model });
});
$("ctl-effort").addEventListener("change", () => {
  const effort = $("ctl-effort").value;
  if (!current) {
    draft.effort = effort;
    drawHead();
    syncEmpty();
    syncControls();
    return;
  }
  change({ effort });
});
$("ctl-mode").addEventListener("change", () => {
  const permission_mode = $("ctl-mode").value;
  if (!current) {
    draft.permission_mode = permission_mode;
    drawHead();
    syncEmpty();
    syncControls();
    return;
  }
  change({ permission_mode });
});
$("ctl-dir").addEventListener("change", () => {
  if (!current) {
    draft.work_dir = $("ctl-dir").value;
    drawHead();
    syncControls();
  }
});
const activeSettingsSid = () => (!$("settings").hidden ? settingsSid : current);
document.addEventListener("commitsessionname", (e) => {
  const { id, name } = e.detail || {};
  if (id && name) changeSession(id, { name });
});
$("ren-act").addEventListener("click", () => {
  const sid = activeSettingsSid();
  closeSettings();
  if (sid) document.dispatchEvent(new CustomEvent("renamesession", { detail: { id: sid } }));
});
$("pin-act").addEventListener("click", () => {
  const sid = activeSettingsSid();
  if (sid) changeSession(sid, { pinned: !sessionOf(sid)?.pinned });
});
$("archive").addEventListener("click", async () => {
  const sid = activeSettingsSid();
  if (!sid) return;
  await changeSession(sid, { archived: !sessionOf(sid)?.archived });
  closeSettings();
});
$("del-act").addEventListener("click", () => {
  const sid = activeSettingsSid();
  closeSettings();
  if (sid) openActionModal("delete", sid);
});
$("prune-open").addEventListener("click", () => {
  const sid = activeSettingsSid();
  closeSettings();
  if (sid) openActionModal("prune", sid);
});
$("bill-open").addEventListener("click", () => {
  const sid = activeSettingsSid();
  closeSettings();
  if (sid) openActionModal("billing", sid);
});
$("amodal-cancel").addEventListener("click", closeActionModal);
$("act-modal").addEventListener("click", (e) => {
  if (e.target === $("act-modal")) closeActionModal();
});
$("amodal-ok").addEventListener("click", async () => {
  if (!modalState) return;
  const { kind, sid, billing } = modalState;
  const s = sessionOf(sid);
  closeActionModal();
  if (!s) return;
  if (kind === "prune") {
    await changeSession(sid, { handoff: !s.handoff });
  } else if (kind === "delete") {
    await deleteSession(sid);
  } else if (kind === "billing" && billing !== s.billing) {
    await changeSession(sid, KEY_IDS.has(billing) ? { billing, confirm_billing: true } : { billing });
  }
});

// 입력 · 보내기 · 중지 · 슬래시 목록 ---------------------------------------------------
async function send() {
  const text = box.value.trim();
  if ((!text && !pendingFiles.length) || $("send").hidden || $("send").disabled) return;  // 도는 중 · 보관 · 보내는 중(Ctrl+Enter도)
  sending = true;
  $("dock-err").hidden = true;
  updateComposer();
  const files = [...pendingFiles];
  let sid = current;
  if (!sid) {
    const body = {
      name: draft.name,
      engine: draft.engine,
      model: draft.model,
      permission_mode: draft.permission_mode,
      effort: draft.effort,
    };
    if (!$("ctl-dir").hidden && draft.work_dir) body.work_dir = draft.work_dir;
    const created = await post("/api/sessions", body);
    if (!created) {
      sending = false;
      updateComposer();
      return;
    }
    draft.name = "";
    drafts.delete(NEW_DRAFT);
    if (list && !sessionOf(created.id)) list.sessions.unshift(created);
    addTab(created.id);
    sid = created.id;
    drafts.set(sid, text);  // 적은 글은 새 세션 입력창으로 옮긴다: 첨부 · 보내기가 실패해도 남게
    attached.set(sid, current ? files : pendingFiles);  // 만드는 사이 다른 세션으로 옮겼으면 pendingFiles는 그 세션 것
    switchTo(sid);
    drafts.delete(NEW_DRAFT);
    attached.delete(NEW_DRAFT);
  }
  const uploaded = files.length
    ? await uploadAttachments(sid, files, (msg) => line("error", msg))
    : [];
  if (!uploaded) {
    sending = false;
    updateComposer();
    return;
  }
  const payloadText = uploaded.length
    ? `[첨부 파일]\n${uploaded.map((u) => `- ${u.path}`).join("\n")}\n\n${text || "첨부한 파일을 확인해 주세요."}`
    : text;
  const ok = await post(`/api/sessions/${sid}/messages`, { text: payloadText }, LOST_SEND);  // 못 받으면 입력은 남긴다
  sending = false;
  if (ok) {
    if (current === sid || drafts.get(sid)?.trim() === text) drafts.delete(sid);
    const left = (current === sid ? pendingFiles : attached.get(sid) ?? []).filter((f) => !files.includes(f));
    attached.set(sid, left);
    if (current === sid) {
      pendingFiles = left;
      drawAttach();
      if (box.value.trim() === text) box.value = "";  // 보내는 사이 쓴 다음 글은 남긴다
      mainPane.setBusy(true);
    }
    const s = sessionOf(sid);
    if (s) s.status = "running";  // 목록 조회 전에도 [중지]가 바로 보이게
    slashBox.hidden = true;
    slashHits = [];
    if (current === sid) {  // 내가 보낸 글은 위로 올려 둔 채였어도 따라간다
      mainPane.stickBottom();
    }
  }
  updateComposer();
  refreshSoon();
}

function markSlashActive(boxEl, idx) {
  const items = boxEl.querySelectorAll(".slash-list button");
  items.forEach((b, i) => b.classList.toggle("on", i === idx));
  items[idx]?.scrollIntoView({ block: "nearest" });
}

const slashActive = () => markSlashActive(slashBox, slashIdx);

function pickToBox(textEl, boxEl, name, state) {
  const t = textEl.value;
  textEl.value = `/${name} ${t.startsWith("/") ? t.replace(/^\S*\s*/, "") : t}`;
  boxEl.hidden = true;
  state.slashHits = [];
  textEl.focus();
}

function renderSlashFor({ textEl, boxEl, s, eng, force, onHits, onHover, onPick }) {
  const t = textEl.value;
  const typing = t.startsWith("/") && !/\s/.test(t);
  const names = (s?.slash?.length ? s.slash : null) ?? (list?.slash?.[eng]) ?? (eng === "agy" ? AGY_SLASH : []);
  const q = typing ? t.slice(1) : "";
  const hits = filterSlash(names, q);
  if ((!force && !typing) || (names.length && !hits.length)) {
    boxEl.hidden = true;
    onHits([]);
    return;
  }
  onHits(hits);
  const hd = el("div", "slash-hd");
  hd.append(el("span", "", "슬래시 명령"), el("span", "", `${hits.length}개`));
  const wrap = el("div", "slash-list");
  if (names.length) {
    wrap.append(...hits.map((n, i) => {
      const b = button(`/${n}`, () => onPick(n));
      if (i === 0) b.className = "on";
      b.addEventListener("mouseenter", () => {
        onHover(i);
        for (const btn of wrap.children) btn.classList.toggle("on", btn === b);
      });
      return b;
    }));
  } else {
    wrap.append(el("span", "meta", "첫 턴 뒤에 목록이 생깁니다"));
  }
  boxEl.replaceChildren(hd, wrap);
  boxEl.hidden = false;
}

function updateSlash(force) {  // 입력창이 /로 시작하고 아직 빈칸이 없을 때, 또는 [/] 버튼
  const s = sessionOf(current);
  const eng = s ? (s.engine || "claude") : draft.engine;
  renderSlashFor({
    textEl: box, boxEl: slashBox, s, eng, force,
    onHits: (hits) => { slashHits = hits; slashIdx = 0; },
    onHover: (i) => { slashIdx = i; },
    onPick: (n) => pick(n),
  });
}

function updateSlotSlash(slot, force) {
  const s = sessionOf(slot.sid);
  const eng = s ? (s.engine || "claude") : "claude";
  renderSlashFor({
    textEl: slot.text, boxEl: slot.slashPop, s, eng, force,
    onHits: (hits) => { slot.slashHits = hits; slot.slashIdx = 0; },
    onHover: (i) => { slot.slashIdx = i; },
    onPick: (n) => pickToBox(slot.text, slot.slashPop, n, slot),
  });
}

function pick(name) {  // 쓰던 글은 명령 뒤에 남긴다
  const t = box.value;
  box.value = `/${name} ${t.startsWith("/") ? t.replace(/^\S*\s*/, "") : t}`;
  slashBox.hidden = true;
  slashHits = [];
  box.focus();
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  send();
});
box.addEventListener("keydown", (e) => {
  if (!slashBox.hidden && slashHits.length) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      slashIdx = (slashIdx + (e.key === "ArrowDown" ? 1 : slashHits.length - 1)) % slashHits.length;
      slashActive();
      return;
    }
    if (e.key === "Tab" || (e.key === "Enter" && !e.ctrlKey && !e.metaKey && !e.shiftKey
        && box.value.startsWith("/") && !/\s/.test(box.value))) {
      e.preventDefault();
      pick(slashHits[slashIdx]);
      return;
    }
  }
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {  // 폰에서 Enter는 줄 바꿈, 보내기는 버튼
    e.preventDefault();
    send();
  } else if (e.key === "Escape") {
    slashBox.hidden = true;
    slashHits = [];
  }
});
box.addEventListener("input", () => updateSlash());
box.addEventListener("paste", (e) => {
  if (!e.clipboardData?.files?.length) return;
  e.preventDefault();
  addFiles(e.clipboardData.files);
});
$("composer").addEventListener("dragover", (e) => {
  if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
  e.preventDefault();
  $("composer").classList.add("drag");
});
$("composer").addEventListener("dragleave", () => $("composer").classList.remove("drag"));
$("composer").addEventListener("drop", (e) => {
  $("composer").classList.remove("drag");
  if (!e.dataTransfer?.files?.length) return;
  e.preventDefault();
  addFiles(e.dataTransfer.files);
});
$("slash-btn").addEventListener("click", () => {  // + 메뉴 안 [슬래시 명령어] -> 닫고 팔레트 열기
  closeMenus();
  if (!box.value) box.value = "/";
  updateSlash(true);
  box.focus();
});
$("stop").addEventListener("click", async () => {
  if (!current || !await ask("이 턴을 멈출까요?", "", { ok: "멈추기", cancel: "닫기", danger: true })) return;
  mainPane.setStopping(true);
  updateComposer();
  if (!(await post(`/api/sessions/${current}/stop`, {}))) mainPane.setStopping(false);
  updateComposer();
  refreshSoon();
});
$("dot").addEventListener("click", () => openStream());
$("chat-tabs").dataset.pane = "main";
$("chat-panes").addEventListener("pointerdown", (e) => {
  const pane = e.target.closest(".cpane");
  if (pane) setActivePane(pane.dataset.pane || "main");
});
attachPaneHeaderDrag($("head"), () => (current ? {
  sid: current,
  name: sessionOf(current)?.name || "(이름 없음)",
  paneId: "main",
} : null));
attachPaneHeaderDrag($("chat-tabs"), () => (current ? {
  sid: current,
  name: sessionOf(current)?.name || "(이름 없음)",
  paneId: "main",
} : null));

document.addEventListener("sessiondragstart", (e) => {
  const det = e.detail;
  if (!det?.id) return;
  const holder = findPaneHoldingSession(det.id);
  const fromTabIdx = holder ? getPaneTabs(holder).indexOf(det.id) : -1;
  beginDrag({ sid: det.id, name: det.name, fromPaneId: holder, fromTabIdx, x: det.x, y: det.y });
});

addEventListener("pointermove", (e) => {
  if (!dragState) return;
  if (!dragState.active) {
    if (Math.hypot(e.clientX - dragState.startX, e.clientY - dragState.startY) < 6) return;
    dragState.active = true;
    document.body.classList.add("is-dragging-tab");
    $("drag-ghost").textContent = dragState.name;
    $("drag-ghost").hidden = false;
  }
  $("drag-ghost").style.transform = `translate3d(${e.clientX + 14}px, ${e.clientY + 14}px, 0)`;

  clearTabIndicators();
  const srcBar = dragState.fromTabIdx >= 0 ? getPaneTabsEl(dragState.fromPaneId) : null;
  const srcTab = srcBar ? srcBar.querySelectorAll(".ctab")[dragState.fromTabIdx] : null;
  if (srcTab) srcTab.classList.add("dragging");

  const tabHit = isChatHash() ? findTabBarDrop(e.clientX, e.clientY) : null;
  if (tabHit) {
    $("drop-preview").hidden = true;
    dragState.targetPaneId = null;
    dragState.targetDir = "";
    dragState.tabDropPaneId = tabHit.paneId;
    dragState.tabDropIdx = tabHit.idx;
    dragState.tabDropSide = tabHit.side;
    return;
  }
  dragState.tabDropPaneId = null;
  dragState.tabDropIdx = -1;
  dragState.tabDropSide = "";

  const drop = isChatHash() ? findPaneDrop(e.clientX, e.clientY) : null;
  const prev = $("drop-preview");
  if (!drop) {
    prev.hidden = true;
    dragState.targetPaneId = null;
    dragState.targetDir = "";
    return;
  }
  prev.hidden = false;
  prev.style.left = `${drop.left}px`;
  prev.style.top = `${drop.top}px`;
  prev.style.width = `${drop.width}px`;
  prev.style.height = `${drop.height}px`;
  $("drop-preview-lbl").textContent = drop.label;
  dragState.targetPaneId = drop.paneId;
  dragState.targetDir = drop.dir;
});

addEventListener("pointerup", () => {
  if (!dragState) return;
  const d = dragState;
  dragState = null;
  hideDrag();
  if (!d.active) return;
  suppressClickUntil = Date.now() + 260;
  document.body.dataset.dragClickBlock = String(suppressClickUntil);
  if (d.tabDropPaneId) {
    const toIdx = d.tabDropIdx >= 0
      ? d.tabDropIdx + (d.tabDropSide === "after" ? 1 : 0)
      : getPaneTabs(d.tabDropPaneId).length;
    dropTabIntoPaneBar(d.tabDropPaneId, d.sid, toIdx, d.fromPaneId, d.fromTabIdx);
    return;
  }
  if (d.targetPaneId && d.targetDir) {
    splitPaneAt(d.targetPaneId, d.targetDir, d.sid, d.fromPaneId, d.fromTabIdx);
  }
});

addEventListener("pointercancel", () => {
  if (!dragState) return;
  dragState = null;
  hideDrag();
});

addEventListener("keydown", (e) => {
  if (e.key === "Escape" && dragState?.active) {
    dragState = null;
    hideDrag();
  }
});

// 숨은 탭은 연결을 닫고 목록 조회도 멈춘다. 보이면 받은 번호 다음부터 다시 연다
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    closeStream();
    for (const p of splitMap.values()) p.ctrl.closeStream();
    return;
  }
  openStream();
  for (const p of splitMap.values()) p.ctrl.openStream();
  refresh();
});
addEventListener("pageshow", (e) => {
  if (!e.persisted) return;
  openStream();
  for (const p of splitMap.values()) p.ctrl.openStream();
  refresh();
});
addEventListener("online", () => {
  openStream();
  for (const p of splitMap.values()) p.ctrl.openStream();
  refresh();
});
addEventListener("hashchange", () => {  // 세션 목록 고리(#chat/<id>) · 대화 메뉴(#chat)
  const want = hashSid();
  if (want) {
    if (list) {
      if (sessionOf(want)) {
        if (want !== current) switchTo(want);
      } else {
        if (current !== null) switchTo(null);
        if (isChatHash()) history.replaceState(null, "", "#chat");
      }
    }
  } else if (isChatHash()) {
    if (current !== null) switchTo(null);
  }
  drawHeader();
  if (location.hash.startsWith("#chat")) changed();  // 숨은 동안 그린 기록은 높이가 0이라, 보일 때 맨 아래로 다시 맞춘다
});
const rules = setupRules({ request, post, el, sessionOf, refreshSoon });
clearLog();
fillSettings(true);
renderLayout();
drawTabs();
drawHead();
drawAllSplits();
updateComposer();  // 첫 목록 조회 전에는 보내기 · 입력을 끈다
refresh();
setInterval(refresh, 15000);
