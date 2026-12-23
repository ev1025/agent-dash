// 조각 3 · 24 화면: 규칙 켜고 끄기(스위치 줄) · 흐름 규칙 고장 경고 · 훅 기록(펼쳐 있고 보이는 동안만 2초마다 after로 받는다)
// 서버의 글은 글자로만 넣는다(textContent). 요소 · 요청 도우미는 main.js가 넘긴다
import { stamp, ask } from "/static/jobs.js";
import { clockLabel } from "/static/model.js";

const $ = (id) => document.getElementById(id);
const SPECIAL = { bad_input: "입력 모양 검사", late: "판단 늦음", error: "판단 오류", flow_broken: "흐름 규칙 파일 고장",
                  unknown_tool: "모르는 도구" };
const POLL_MS = 2000, MAX_ROWS = 200;
const RESULT = { deny: ["막힘", "bad"], missing: ["빠짐", "warn"], later: ["뒤에서 막힘", "warn"], allow: ["허용", "mut"] };  // 기록 줄 배지

export function setupRules({ request, post, el, sessionOf, refreshSoon }) {
  const box = $("rules"), rows = $("ev-list"), chips = $("ev-filter");
  let names = {}, after = 0, gen = 0, timer = 0;
  let decision = "problem";  // 기록 거르기: problem(막힘 + 빠짐 + 뒤에서 막힘, 처음) | deny | ""(전체)

  async function loadRules() {
    try {
      const r = await request("/api/rules");
      if (!r.ok) throw new Error(`오류 ${r.status}`);
      const d = await r.json();
      const flows = d.flows || [];  // 흐름 규칙(workflows/<흐름>/hooks.json): 읽기 전용이라 고장만 알린다(고장 난 흐름은 턴 · 실행이 막힘)
      names = Object.fromEntries(d.rules.concat(flows.flatMap((f) => f.rules)).map((x) => [x.id, x.name]));
      $("flow-rules").replaceChildren(...flows.filter((f) => f.broken).map((f) =>
        el("p", "error", `흐름 규칙 고장(${f.flow}): 이 흐름의 턴 · 실행은 시작하지 않고 도구 호출은 모두 막습니다. ${f.broken}`)));
      $("rule-list").replaceChildren(...d.rules.map(ruleRow));
    } catch {
      $("rule-list").replaceChildren(el("p", "error", "규칙을 받지 못했습니다"));
    }
  }

  function ruleRow(x) {  // 이름(꺼졌으면 배지) / 이유 · 오른쪽 스위치
    const row = el("label", "rule"), text = el("span", "rtx"), name = el("b", "", x.name), check = el("input", "sw");
    if (!x.on) name.append(el("span", "pill bad", x.changed_t ? `꺼짐 · ${stamp(x.changed_t)}` : "꺼짐"));
    text.append(name, el("small", "", x.why));
    check.type = "checkbox";
    check.role = "switch";
    check.checked = x.on;
    check.addEventListener("change", async () => {
      const on = check.checked;
      if (!on && !await ask(`'${x.name}'을 끌까요?`, "모든 세션의 다음 도구 호출부터 이 규칙 검사를 하지 않습니다(고정 규칙 · 자동 판단은 그대로)", { ok: "끄기", danger: true })) {
        check.checked = true;
        return;
      }
      check.disabled = true;
      const ok = await post(`/api/rules/${x.id}`, { on });
      check.disabled = false;
      if (!ok) check.checked = !on;  // 실패하면 스위치를 되돌린다(오류 줄은 post가 적는다)
      else {
        loadRules();
        refreshSoon();  // 머리줄의 꺼진 규칙 경고
      }
    });
    row.append(text, check);
    return row;
  }

  function eventRow(e) {  // 1줄 = 결과 배지 · 무엇(요약) · 시각, 2줄 = 도구 · 까닭 · 세션 이름(폰은 두 줄, 넓으면 한 줄)
    const s = sessionOf(e.session);
    const res = RESULT[e.decision === "allow" && e.later === "denied" ? "later" : e.decision] || RESULT.deny;
    const why = e.decision === "missing" ? (e.rule === "ran" ? "훅 없이 실행됨" : "문의 없이 오류(실행됐을 수 있음)")
      : e.decision === "allow" ? "" : names[e.rule] || SPECIAL[e.rule] || e.rule;
    const tool = e.agent ? `${e.tool}(${e.agent})` : e.tool, rest = [why, s ? s.name || "(이름 없음)" : e.session.slice(0, 8)].filter(Boolean);
    const row = el("div", "ev"), sum = el("span", "sm", e.summary), meta = el("span", "m"), when = el("span", "t", clockLabel(e.t));
    meta.append(el("span", "tl", tool), ...rest.map((x) => ` · ${x}`));
    sum.title = e.summary;
    meta.title = [tool, ...rest].join(" · ");
    when.title = stamp(e.t);
    row.append(el("span", `pill ${res[1]}`, res[0]), sum, meta, when);
    return row;
  }

  async function poll() {
    clearTimeout(timer);
    if (!box.open || document.hidden) return;
    const mine = gen;
    const q = new URLSearchParams({ after, limit: MAX_ROWS });
    if (decision) q.set("decision", decision);
    try {
      const r = await request(`/api/hook-events?${q}`);
      const got = r.ok ? (await r.json()).events : [];
      if (mine !== gen) return;  // 그사이 거르기를 바꿨거나 다시 시작함: 그쪽이 이어 받는다
      if (got.length) {  // 새것부터 온다
        after = got[0].id;
        rows.prepend(...got.map(eventRow));
        while (rows.children.length > MAX_ROWS) rows.lastElementChild.remove();
      }
    } catch {
      if (mine !== gen) return;
    }
    timer = setTimeout(poll, POLL_MS);
  }

  function resume() {  // 받던 것은 버리고(after는 그대로) 바로 다시 받는다
    gen++;
    poll();
  }

  function restart() {  // 거르기를 바꾸면 비우고 처음부터
    after = 0;
    rows.replaceChildren();
    resume();
  }

  box.addEventListener("toggle", async () => {
    if (!box.open) return clearTimeout(timer);
    await loadRules();  // 기록 줄의 규칙 이름표(names)를 먼저: 기록이 먼저 오면 규칙 id가 찍혔다
    restart();
  });
  chips.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-d]");
    if (!b || b.dataset.d === decision) return;
    decision = b.dataset.d;
    for (const c of chips.children) c.ariaPressed = String(c === b);
    restart();
  });
  document.addEventListener("visibilitychange", () => !document.hidden && box.open && resume());
  return { reload: () => box.open && loadRules() };  // 다른 기기 · 탭에서 규칙을 바꿨을 때
}
