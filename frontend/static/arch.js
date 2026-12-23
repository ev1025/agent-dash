// 구조 화면: 1단계(루트 · 대분류) -> 2단계(가지 트리, 중분류마다 접기) -> 3단계(소분류 상세) · 전체 흐름보기(이동 · 확대 · 영역 간 점선 흐름)
// 내용은 고정 표(DATA). 선은 캔버스에 그린다(SVG 속성 대입 없이). 글은 textContent로만

const DATA = {
  "root": {
    "id": "agent_dash",
    "title": "agent-dash",
    "subtitle": "세션 · 작업 · 흐름"
  },
  "crossFlows": [
    {
      "id": "synth_to_yolo",
      "label": "3D 가이드 → 2D 생성 → 검사",
      "color": "#22d3ee",
      "links": [
        {
          "from": "design_3d_batch",
          "to": "design_2d_gen"
        },
        {
          "from": "design_2d_gen",
          "to": "yolo_validator_slot"
        }
      ]
    },
    {
      "id": "docs_to_render",
      "label": "문서 조건 → 초안 → 변환",
      "color": "#a78bfa",
      "links": [
        {
          "from": "docs_ppt_rfp",
          "to": "docs_ppt_render_slot"
        },
        {
          "from": "docs_doc_rfp",
          "to": "docs_doc_convert_slot"
        }
      ]
    }
  ],
  "categories": [
    {
      "id": "yolo",
      "title": "YOLO",
      "subtitle": "검사 · 승인 · 데이터셋",
      "accent": "#10b981",
      "bg": "rgba(16, 185, 129, 0.13)",
      "border": "rgba(16, 185, 129, 0.45)",
      "mids": [
        {
          "id": "yolo_data_train",
          "title": "데이터",
          "desc": "승인 장 묶기",
          "subs": [
            {
              "id": "yolo_dataset_link",
              "title": "데이터셋 묶기",
              "slotStatus": "화면 없음(서버 API만)",
              "summary": "2D 생성 실행의 승인 장을 ultralytics 꼴 데이터셋으로 묶고 통계 · zip",
              "pipeline": {
                "input": "2D 생성 승인 장",
                "engine": "장 이름 해시 9:1 · 통계",
                "output": "var/datasets/<이름>(data.yaml) · zip"
              },
              "slots": {
                "runner": "backend/app/services/dataset_service.py",
                "ioContract": "docs/datasets.md",
                "policyHook": "data1 ~ data4 쓰기 막음: 파일 도구(고정 규칙) · 셸 쓰기 대상(상황판 규칙 data_ro)",
                "workflows": ""
              },
              "prevId": "yolo_hitl_slot",
              "nextId": null
            }
          ]
        },
        {
          "id": "yolo_val_infer",
          "title": "검사 · 승인",
          "desc": "yolo_synth 흐름",
          "subs": [
            {
              "id": "yolo_validator_slot",
              "title": "자동 검사",
              "slotStatus": "연결됨",
              "summary": "자동 탈락은 시드만 바꿔 3번까지 다시",
              "pipeline": {
                "input": "생성 그림",
                "engine": "자동 탈락 8가지(점수는 표시만)",
                "output": "통과 · 실패 · 시도 수"
              },
              "slots": {
                "runner": "tools/design/2d/zimage/gen.py · post.py",
                "ioContract": "out/result.json(drop · attempts)",
                "policyHook": "bwrap 쓰기 자리: 작업 out/ · tmp/(나머지 읽기 전용), 키 · 토큰 · ~/.ssh 등 비밀 자리는 가림(조각 48)",
                "workflows": "yolo_synth"
              },
              "prevId": "design_2d_gen",
              "nextId": "design_2d_post"
            },
            {
              "id": "yolo_hitl_slot",
              "title": "승인",
              "slotStatus": "연결됨",
              "summary": "Yolo Detect 판정에서 장마다 승인 · 거부",
              "pipeline": {
                "input": "검사 끝난 묶음",
                "engine": "LangGraph interrupt",
                "output": "장마다 판정 · 의견 기록"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "var/checkpoints.sqlite",
                "policyHook": "",
                "workflows": "yolo_synth"
              },
              "prevId": "design_2d_post",
              "nextId": "yolo_dataset_link"
            }
          ]
        }
      ]
    },
    {
      "id": "design",
      "title": "Design",
      "subtitle": "Yolo Detect 자세 ~ 판정",
      "accent": "#38bdf8",
      "bg": "rgba(56, 189, 248, 0.13)",
      "border": "rgba(56, 189, 248, 0.45)",
      "mids": [
        {
          "id": "design_3d",
          "title": "3D",
          "desc": "연결됨",
          "subs": [
            {
              "id": "design_3d_engine",
              "title": "3D 미리보기",
              "slotStatus": "연결됨 · 자세 7개 · 띄워 둔 엔진",
              "summary": "자세 · 관절 각 · 카메라 값으로 미리보기 · 깊이 · 마스크 · 뼈대를 그리고, 관절을 끌어 자세를 고친다",
              "pipeline": {
                "input": "자세 · 관절 각 · 카메라 · 배경",
                "engine": "Blender + CC0 인체(run.py --serve)",
                "output": "그림 5장 · 결과 JSON"
              },
              "slots": {
                "runner": "tools/design/3d/image/blender/run.py",
                "ioContract": "요청 한 줄 → 결과 한 줄 · out/<id>/",
                "policyHook": "도구 코드(tools/) · 엔진 외부 자료(ext/) 고치기 막음",
                "workflows": "Yolo Detect 자세 · 조건(몸 방향 보기)"
              },
              "prevId": null,
              "nextId": "design_3d_batch"
            },
            {
              "id": "design_3d_batch",
              "title": "배치 가이드",
              "slotStatus": "연결됨",
              "summary": "고른 몸 방향마다 한 장씩",
              "pipeline": {
                "input": "확정한 자세 · 몸 방향",
                "engine": "Blender + CC0 인체(batch.py)",
                "output": "미리보기 · 깊이 · 마스크 · 뼈대 · 상자 txt"
              },
              "slots": {
                "runner": "tools/design/3d/image/blender/batch.py",
                "ioContract": "job.json → out/",
                "policyHook": "도구 코드(tools/) · 엔진 외부 자료(ext/) 고치기 막음",
                "workflows": "Yolo Detect 조건 · 작업 body_batch(흐름 yolo_synth)"
              },
              "prevId": "design_3d_engine",
              "nextId": "design_2d_gen"
            }
          ]
        },
        {
          "id": "design_2d",
          "title": "2D",
          "desc": "생성 · 붙이기 · 후처리",
          "subs": [
            {
              "id": "design_2d_gen",
              "title": "이미지 생성",
              "slotStatus": "연결됨",
              "summary": "Z-Image로 사람을 그린다. GPU 0, 학습 큐가 돌면 빌 때까지 기다림",
              "pipeline": {
                "input": "가이드 · 프롬프트 · 날씨 · 시간 · 카메라",
                "engine": "Z-Image-Turbo",
                "output": "생성 그림"
              },
              "slots": {
                "runner": "tools/design/2d/zimage/gen.py",
                "ioContract": "",
                "policyHook": "",
                "workflows": "yolo_synth"
              },
              "prevId": "design_3d_batch",
              "nextId": "yolo_validator_slot"
            },
            {
              "id": "design_2d_post",
              "title": "붙이기 · 라벨",
              "slotStatus": "연결됨",
              "summary": "빈 바탕에 그린 사람을 배경에 붙이고 마스크로 상자를 만든다",
              "pipeline": {
                "input": "생성 그림 · 배경",
                "engine": "오려 붙이기",
                "output": "합성 그림 · 상자"
              },
              "slots": {
                "runner": "tools/design/2d/zimage/gen.py(post.py)",
                "ioContract": "",
                "policyHook": "",
                "workflows": "yolo_synth"
              },
              "prevId": "yolo_validator_slot",
              "nextId": "yolo_hitl_slot"
            }
          ]
        }
      ]
    },
    {
      "id": "docs",
      "title": "Docs",
      "subtitle": "PPT · 문서",
      "accent": "#a78bfa",
      "bg": "rgba(167, 139, 250, 0.14)",
      "border": "rgba(167, 139, 250, 0.45)",
      "mids": [
        {
          "id": "docs_ppt",
          "title": "PPT",
          "desc": "연결됨",
          "subs": [
            {
              "id": "docs_ppt_general",
              "title": "일반 발표",
              "slotStatus": "연결됨",
              "summary": "자료 → 요약 승인 → 초안 승인 → 디자인 승인 → pptx",
              "pipeline": {
                "input": "올린 자료(공개 · 내부 등급)",
                "engine": "public_docs 흐름",
                "output": "pptx"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "workflows/public_docs/graph.py",
                "policyHook": "docs_only: 정한 도구 · 파일만(workflows/public_docs/hooks.json)",
                "workflows": "public_docs"
              },
              "prevId": null,
              "nextId": "docs_ppt_render_slot"
            },
            {
              "id": "docs_ppt_rfp",
              "title": "국책과제 · RFP 발표",
              "slotStatus": "연결됨",
              "summary": "자료 → 요약 승인 → 초안 승인 → 디자인 승인 → pptx",
              "pipeline": {
                "input": "올린 자료 · RFP(공개 · 내부 등급)",
                "engine": "public_docs 흐름",
                "output": "pptx"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "workflows/public_docs/graph.py",
                "policyHook": "docs_only: 정한 도구 · 파일만(workflows/public_docs/hooks.json)",
                "workflows": "public_docs"
              },
              "prevId": null,
              "nextId": "docs_ppt_render_slot"
            },
            {
              "id": "docs_ppt_render_slot",
              "title": "변환 · 검사",
              "slotStatus": "연결됨",
              "summary": "Claude가 쓴 장 코드로 pptx를 만들고 PDF · 장 그림 · 측정표를 본다",
              "pipeline": {
                "input": "deck/build.py(디자인 단계의 Claude가 씀) · 서식",
                "engine": "tools/docs/deck.py",
                "output": "pptx · PDF · 장 그림 · 측정표"
              },
              "slots": {
                "runner": "작업 docs_deck",
                "ioContract": "job.json → out/",
                "policyHook": "bwrap 쓰기 자리: 작업 out/ · tmp/(나머지 읽기 전용), 키 · 토큰 · ~/.ssh 등 비밀 자리는 가림(조각 48)",
                "workflows": "public_docs"
              },
              "prevId": "docs_ppt_rfp",
              "nextId": null
            }
          ]
        },
        {
          "id": "docs_doc",
          "title": "문서",
          "desc": "연결됨",
          "subs": [
            {
              "id": "docs_doc_general",
              "title": "일반 보고서 · 기획서",
              "slotStatus": "연결됨",
              "summary": "자료 → 요약 승인 → 초안 승인 → 디자인 승인 → docx",
              "pipeline": {
                "input": "올린 자료(공개 · 내부 등급)",
                "engine": "public_docs 흐름",
                "output": "docx"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "workflows/public_docs/graph.py",
                "policyHook": "docs_only: 정한 도구 · 파일만(workflows/public_docs/hooks.json)",
                "workflows": "public_docs"
              },
              "prevId": null,
              "nextId": "docs_doc_convert_slot"
            },
            {
              "id": "docs_doc_national",
              "title": "국책과제 · 사업계획서",
              "slotStatus": "연결됨",
              "summary": "자료 → 요약 승인 → 초안 승인 → 디자인 승인 → docx",
              "pipeline": {
                "input": "올린 자료(공개 · 내부 등급)",
                "engine": "public_docs 흐름",
                "output": "docx"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "workflows/public_docs/graph.py",
                "policyHook": "docs_only: 정한 도구 · 파일만(workflows/public_docs/hooks.json)",
                "workflows": "public_docs"
              },
              "prevId": null,
              "nextId": "docs_doc_convert_slot"
            },
            {
              "id": "docs_doc_rfp",
              "title": "RFP 제안서",
              "slotStatus": "연결됨",
              "summary": "자료 → 요약 승인 → 초안 승인 → 디자인 승인 → docx",
              "pipeline": {
                "input": "올린 자료 · RFP(공개 · 내부 등급)",
                "engine": "public_docs 흐름",
                "output": "docx"
              },
              "slots": {
                "runner": "backend/app/services/flow_service.py",
                "ioContract": "workflows/public_docs/graph.py",
                "policyHook": "docs_only: 정한 도구 · 파일만(workflows/public_docs/hooks.json)",
                "workflows": "public_docs"
              },
              "prevId": null,
              "nextId": "docs_doc_convert_slot"
            },
            {
              "id": "docs_doc_convert_slot",
              "title": "변환 · 검사",
              "slotStatus": "연결됨",
              "summary": "초안을 docx로 바꾸고 PDF · 쪽 수를 본다",
              "pipeline": {
                "input": "목차 · 초안(md) · 서식 사본",
                "engine": "tools/docs/convert.py",
                "output": "docx · PDF(LibreOffice가 있을 때)"
              },
              "slots": {
                "runner": "작업 docs_convert",
                "ioContract": "job.json → out/",
                "policyHook": "bwrap 쓰기 자리: 작업 out/ · tmp/(나머지 읽기 전용), 키 · 토큰 · ~/.ssh 등 비밀 자리는 가림(조각 48)",
                "workflows": "public_docs"
              },
              "prevId": "docs_doc_rfp",
              "nextId": null
            }
          ]
        }
      ]
    }
  ]
};

// 소분류 상세의 [해당 작업공간 열기] 행선지(주소 · 공공문서 조건)
const SUB_OPEN = {
  yolo_dataset_link: { hash: null },  // 화면 없음(서버 API만)
  yolo_validator_slot: { hash: "#design/detect/run" }, yolo_hitl_slot: { hash: "#design/detect/run" },  // Yolo Detect 칸(조각 16)
  design_3d_engine: { hash: "#design/detect/pose" }, design_3d_batch: { hash: "#design/detect/cond" },
  design_2d_gen: { hash: "#design/detect/run" }, design_2d_post: { hash: "#design/detect/run" },
  docs_ppt_general: { hash: "#docs/new", dc: { format: "ppt" } },  // Docs 고리: 문서 형태 · 목적(조각 91)
  docs_ppt_rfp: { hash: "#docs/new", dc: { format: "ppt", purpose: "국책과제" } },
  docs_ppt_render_slot: { hash: "#docs/new", dc: { format: "ppt" } },
  docs_doc_general: { hash: "#docs/new", dc: { format: "doc" } },
  docs_doc_national: { hash: "#docs/new", dc: { format: "doc", purpose: "국책과제" } },
  docs_doc_rfp: { hash: "#docs/new", dc: { format: "doc", purpose: "제안서" } },
  docs_doc_convert_slot: { hash: "#docs/new", dc: { format: "doc" } },
};
const WS_HASH = { yolo: "#design/detect/run", design: "#design", docs: "#docs" };  // YOLO 영역(검사 · 승인)의 화면은 Yolo Detect 실행 칸
const catMap = new Map(), subMap = new Map();
for (const cat of DATA.categories) {
  catMap.set(cat.id, cat);
  for (const mid of cat.mids) for (const sub of mid.subs) subMap.set(sub.id, { cat, mid, sub });
}

// 그리기 도구 ------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function link(cls, text, hash) {
  const a = el("a", cls, text);
  a.href = "/";  // 같은 페이지(/) + 아래 hash
  a.hash = hash;
  return a;
}
function node(tag, cls, cat, title, desc) {  // 노드: 제목 줄 + 설명(button이면 span만)
  const n = el(tag, `node ${cls} c-${cat ? cat.id : "root"}`);
  const head = el("span", "nt"), name = el("span", "nn", title);
  head.append(name);
  n.append(head);
  if (desc) n.append(el("span", "d", desc));
  if (tag === "button") n.type = "button";
  return n;
}
const go = (hash) => { location.hash = hash; };
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

// 접힘 상태: 중분류마다 따로, 이 브라우저에 남긴다(전체 흐름보기를 껐다 켜도 그대로)
const OPEN_KEY = "agent_dash.arch_open";
const folded = new Set((() => {
  try {
    const v = JSON.parse(localStorage.getItem(OPEN_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
})());
function fold(id) {
  if (folded.has(id)) folded.delete(id);
  else folded.add(id);
  try {
    localStorage.setItem(OPEN_KEY, JSON.stringify([...folded]));
  } catch { /* 저장 못 해도 이번 화면에서는 접힘 */ }
}

// 선: 캔버스(SVG 속성을 쓰지 않음). 좌표는 배율(rect / offset)로 나눠 배율 없는 값으로: 줌 전환 첫 프레임부터 노드와 같이 커진다
function elbow(g, x1, y1, x2, y2) {
  const dy = y2 - y1, mx = x1 + Math.max(14, (x2 - x1) * 0.5);
  g.moveTo(x1, y1);
  if (Math.abs(dy) < 8) return g.lineTo(x2, y2);
  const s = Math.sign(dy), r = Math.min(14, Math.abs(dy) / 2, (x2 - x1) / 4);
  g.lineTo(mx - r, y1);
  g.quadraticCurveTo(mx, y1, mx, y1 + s * r);
  g.lineTo(mx, y2 - s * r);
  g.quadraticCurveTo(mx, y2, mx + r, y2);
  g.lineTo(x2, y2);
}
function indent(g, x1, y1, x2, y2) {  // 좁은 화면(세로 쌓기): 부모 아래 -> 자식 왼쪽
  const r = Math.max(2, Math.min(10, (x2 - x1) / 2, (y2 - y1) / 2));
  g.moveTo(x1, y1);
  g.lineTo(x1, y2 - r);
  g.quadraticCurveTo(x1, y2, x1 + r, y2);
  g.lineTo(x2, y2);
}
function fitCanvas(cv, w, h, scale) {  // 캔버스 픽셀 = 배치 크기 × 화면 배율
  const d = (window.devicePixelRatio || 1) * scale;
  if (cv.width !== Math.round(w * d)) cv.width = Math.round(w * d);
  if (cv.height !== Math.round(h * d)) cv.height = Math.round(h * d);
  const g = cv.getContext("2d");
  g.setTransform(d, 0, 0, d, 0, 0);
  g.clearRect(0, 0, w, h);
  return g;
}

export function setupArch({ root, setDocsCond, icon }) {  // icon: shell.js가 넘김(이 파일은 아무것도 불러오지 않음)
  const st = { flow: false, level: 0, cat: null, mid: null, sub: null };
  let key = null, saved = "#arch", nodes = new Map(), stage = null, canvas = null, ro = null, raf = 0;
  const ff = { x: 36, y: 36, z: 0.74, lines: [], flows: [] };
  let ffBox = null, ffDrag = null;

  function resolve(r) {  // 주소 -> 단계(없는 이름은 한 단계 위로)
    if (r.flow) return { flow: true, level: 0, cat: null, mid: null, sub: null };
    const s = r.sub && subMap.get(r.sub);
    if (s && s.cat.id === r.cat) return { flow: false, level: 3, cat: s.cat.id, mid: s.mid.id, sub: s.sub.id };
    if (r.cat && catMap.has(r.cat)) return { flow: false, level: 1, cat: r.cat, mid: null, sub: null };
    return { flow: false, level: 0, cat: null, mid: null, sub: null };
  }

  // 장면 -------------------------------------------------------------------------
  function scene0() {
    const r = DATA.root, wrap = el("div", "tree"), cols = el("div", "tcols"), a = el("div", "tcol root"), b = el("div", "tcol mid");
    const rootNode = node("div", "rootn", null, r.title, r.subtitle);
    nodes.set("root", rootNode);
    a.append(rootNode);
    for (const c of DATA.categories) {
      const n = node("button", "", c, c.title, c.subtitle);
      n.addEventListener("click", () => go(`#arch/${c.id}`));
      nodes.set(`cat_${c.id}`, n);
      b.append(n);
    }
    cols.append(a, b);
    return [tree(wrap, cols)];  // 화면 이름은 머리줄에만
  }

  function scene1() {
    const c = catMap.get(st.cat), cols = el("div", "tcols"), a = el("div", "tcol root"), brs = el("div", "brs");
    const up = node("button", "rootn up", c, c.title, c.subtitle);
    up.ariaLabel = `${c.title} · 위 단계로`;
    up.addEventListener("click", () => go("#arch"));
    nodes.set(`cat_${c.id}`, up);
    a.append(up);
    for (const m of c.mids) {
      const open = !folded.has(m.id), br = el("div", "br"), ms = el("div", "ms"), ss = el("div", "ss");
      const n = node("div", "", c, m.title, m.desc), tog = el("button", "tog");
      tog.append(icon(open ? "minus" : "plus"));
      tog.type = "button";
      tog.ariaExpanded = String(open);
      tog.ariaLabel = `${m.title} ${open ? "접기" : "펼치기"}`;
      tog.title = open ? "접기" : "펼치기";
      tog.addEventListener("click", () => {  // 같은 화면: 줌 없이 그 자리에서
        fold(m.id);
        render(false);
        nodes.get(`tog_${m.id}`)?.focus();
      });
      n.firstChild.append(tog);
      nodes.set(`mid_${m.id}`, n);
      nodes.set(`tog_${m.id}`, tog);
      ms.append(n);
      if (open) {
        for (const s of m.subs) {
          const sn = node("button", "sm", c, s.title, s.slotStatus);
          sn.addEventListener("click", () => go(`#arch/${c.id}/${m.id}/${s.id}`));
          nodes.set(`sub_${s.id}`, sn);
          ss.append(sn);
        }
      }
      br.append(ms, ss);
      brs.append(br);
    }
    cols.append(a, brs);
    const h = el("div", "row end");
    h.append(link(`wsGo c-${c.id}`, `${c.title} 열기`, WS_HASH[c.id]));
    return [h, tree(el("div", "tree"), cols)];
  }

  function scene3() {
    const { cat, mid, sub } = subMap.get(st.sub), art = el("article", `l3 c-${cat.id}`);
    const pv = sub.prevId && subMap.get(sub.prevId), nx = sub.nextId && subMap.get(sub.nextId);
    const hd = el("div", "hd"), left = el("div"), bdgs = el("div", "bdgs");
    bdgs.append(el("span", "slotb", sub.slotStatus));  // 갈래 · 이름은 머리줄 경로에 있다
    left.append(bdgs, el("p", "ds", sub.summary));
    const o = SUB_OPEN[sub.id] || { hash: WS_HASH[cat.id] };
    hd.append(left);
    if (o.hash) {  // 화면이 없는 칸(hash null)은 [열기] 없음
      const open = link("wsGo", "열기", o.hash);
      if (o.dc) open.addEventListener("click", () => setDocsCond(o.dc));
      hd.append(open);
    }
    const pipe = el("section"), flow3 = el("div", "flow3");
    const box = (small, text, hl) => {
      const d = el("div", hl ? "sbx hl" : "sbx");
      d.append(el("small", "", small), el("span", "", text));
      return d;
    };
    const arr = () => {  // 단계 사이 화살표: 아래 꺾쇠를 오른쪽으로 돌림(폰은 .arr째 아래로)
      const d = el("div", "arr");
      d.append(icon("chev"));
      return d;
    };
    flow3.append(box("입력", sub.pipeline.input), arr(), box("처리", sub.pipeline.engine, true), arr(), box("결과", sub.pipeline.output));
    pipe.append(flow3);
    const spec = el("section", "spec2");
    for (const [label, text, mono] of [["실행", sub.slots.runner, true], ["파일", sub.slots.ioContract, true],
      ["막는 규칙", sub.slots.policyHook, false], ["쓰는 곳", sub.slots.workflows, false]]) {
      if (!text) continue;
      const d = el("div", "spx");
      d.append(el("small", "", label), el("div", mono ? "mono" : "", text));
      spec.append(d);
    }
    const jump = el("nav", "jump");
    jump.ariaLabel = "연결 모듈";
    const hop = (e, dir) => {
      if (!e) return el("div");
      const a = link(dir === "nx" ? "nx" : "", "", `#arch/${e.cat.id}/${e.mid.id}/${e.sub.id}`);
      const small = el("small");
      if (dir === "nx") small.append(`다음 (${e.cat.title})`, icon("back"));
      else small.append(icon("back"), `이전 (${e.cat.title})`);
      a.append(small, el("b", "", e.sub.title));
      return a;
    };
    jump.append(hop(pv, "pv"), hop(nx, "nx"));
    art.append(hd, pipe, spec, jump);
    return [art];
  }

  function sceneFlow() {
    const vp = el("div", "ffv"), box = el("div", "ffc"), x = el("div", "ffx"), cats = el("div", "ffcats");
    canvas = el("canvas", "lines");
    canvas.ariaHidden = "true";
    const rootNode = node("div", "rootn ffn ffroot", null, DATA.root.title);
    nodes.set("root", rootNode);
    for (const c of DATA.categories) {
      const row = el("div", "ffcat"), cn = node("div", "ffn ffc1", c, c.title), mids = el("div", "ffmids");
      nodes.set(`cat_${c.id}`, cn);
      for (const m of c.mids) {
        const mr = el("div", "ffmid"), mn = node("div", "ffn", c, m.title), subs = el("div", "ffsubs");
        nodes.set(`mid_${m.id}`, mn);
        for (const s of m.subs) {
          const sn = node("button", "ffn s", c, s.title);
          sn.addEventListener("click", () => go(`#arch/${c.id}/${m.id}/${s.id}`));
          nodes.set(`sub_${s.id}`, sn);
          subs.append(sn);
        }
        mr.append(mn, subs);
        mids.append(mr);
      }
      row.append(cn, mids);
      cats.append(row);
    }
    x.append(rootNode, cats);
    box.append(canvas, x);
    const legend = el("div", "ffl");
    for (const f of DATA.crossFlows) {
      const item = el("span", `xf xf-${f.id}`);
      item.append(el("i"), document.createTextNode(f.label));
      legend.append(item);
    }
    const zoom = el("div", "ffz"), label = el("output", "", "");
    const zb = (face, aria, fn) => {  // face: 글자 또는 그림
      const b = el("button");
      b.append(face);
      b.type = "button";
      if (aria) b.ariaLabel = aria;
      b.addEventListener("click", fn);
      return b;
    };
    zoom.append(zb(icon("minus"), "축소", () => setZoom(ff.z - 0.12)), label, zb(icon("plus"), "확대", () => setZoom(ff.z + 0.12)), zb("맞춤", "", fit));
    vp.append(box, legend, zoom);
    ffBox = { vp, box, label };
    vp.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button")) return;
      ffDrag = { x: e.clientX, y: e.clientY, ox: ff.x, oy: ff.y };
      vp.setPointerCapture(e.pointerId);
      vp.classList.add("grab");
    });
    vp.addEventListener("pointermove", (e) => {
      if (!ffDrag) return;
      ff.x = ffDrag.ox + e.clientX - ffDrag.x;
      ff.y = ffDrag.oy + e.clientY - ffDrag.y;
      apply();
    });
    const end = () => {
      ffDrag = null;
      vp.classList.remove("grab");
    };
    vp.addEventListener("pointerup", end);
    vp.addEventListener("pointercancel", end);
    stage = vp;
    return [vp];
  }

  function tree(wrap, cols) {
    canvas = el("canvas", "lines");
    canvas.ariaHidden = "true";
    wrap.append(canvas, cols);
    stage = wrap;
    return wrap;
  }

  // 전체 흐름: 이동 · 배율은 CSSOM(transform)으로
  function apply() {
    if (!ffBox) return;
    ffBox.box.style.transform = `translate(${ff.x}px, ${ff.y}px) scale(${ff.z})`;
    ffBox.label.textContent = `${Math.round(ff.z * 100)}%`;
  }
  function setZoom(z) {
    ff.z = Math.min(1.4, Math.max(0.3, Math.round(z * 100) / 100));
    apply();
    measureFlow();
  }
  function fit() {
    if (!ffBox) return;
    const { vp, box } = ffBox, w = box.offsetWidth, h = box.offsetHeight;
    if (!w || !vp.clientWidth) return;
    ff.z = Math.min(0.92, Math.max(0.3, Math.min((vp.clientWidth - 48) / w, (vp.clientHeight - 80) / h)));
    ff.x = Math.max(8, (vp.clientWidth - w * ff.z) / 2);
    ff.y = Math.max(8, (vp.clientHeight - h * ff.z) / 2);
    apply();
    measureFlow();
  }

  function rectOf(id, R, k) {
    const e = nodes.get(id);
    if (!e || !e.isConnected) return null;
    const r = e.getBoundingClientRect();
    return { l: (r.left - R.left) / k, r: (r.right - R.left) / k, t: (r.top - R.top) / k, b: (r.bottom - R.top) / k,
      m: (r.top + r.height / 2 - R.top) / k };
  }

  function drawTree() {
    if (!stage || !canvas || !stage.offsetWidth) return;
    const W = stage.offsetWidth, H = stage.offsetHeight, R = stage.getBoundingClientRect(), k = R.width / W || 1;
    const g = fitCanvas(canvas, W, H, 1), pairs = [];
    if (st.level === 0) for (const c of DATA.categories) pairs.push(["root", `cat_${c.id}`, c.accent]);
    else {
      const c = catMap.get(st.cat);
      for (const m of c.mids) {
        pairs.push([`cat_${c.id}`, `mid_${m.id}`, c.accent]);
        if (!folded.has(m.id)) for (const s of m.subs) pairs.push([`mid_${m.id}`, `sub_${s.id}`, c.accent]);
      }
    }
    g.lineWidth = 1.6;
    g.lineCap = g.lineJoin = "round";
    for (const [a, b, col] of pairs) {
      const p = rectOf(a, R, k), q = rectOf(b, R, k);
      if (!p || !q) continue;
      g.beginPath();
      if (q.l > p.r + 10) elbow(g, p.r, p.m, q.l, q.m);
      else indent(g, p.l + 15, p.b, q.l, q.m);
      g.globalAlpha = 0.45;
      g.strokeStyle = col;
      g.stroke();
      g.beginPath();
      g.arc(q.l, q.m, 2.6, 0, Math.PI * 2);
      g.globalAlpha = 0.85;
      g.fillStyle = col;
      g.fill();
    }
    g.globalAlpha = 1;
  }

  function measureFlow() {  // 선 모양을 한 번 재 두고(줌 · 크기 바뀔 때), 그리기는 매 프레임 점선만 민다
    if (!ffBox || !canvas) return;
    const box = ffBox.box, W = box.offsetWidth, H = box.offsetHeight;
    if (!W) return;
    const R = box.getBoundingClientRect(), z = R.width / W || ff.z;
    const at = (id, side) => {
      const r = rectOf(id, R, z);
      return r && { x: side === "r" ? r.r : r.l, y: r.m };
    };
    ff.lines = [];
    ff.flows = [];
    const line = (p, q, col, w, o) => p && q && ff.lines.push({ p, q, col, w, o });
    for (const c of DATA.categories) {
      line(at("root", "r"), at(`cat_${c.id}`, "l"), c.accent, 1.8, 0.42);
      for (const m of c.mids) {
        line(at(`cat_${c.id}`, "r"), at(`mid_${m.id}`, "l"), c.accent, 1.6, 0.38);
        for (const s of m.subs) line(at(`mid_${m.id}`, "r"), at(`sub_${s.id}`, "l"), c.accent, 1.4, 0.34);
      }
    }
    DATA.crossFlows.forEach((f, i) => {
      for (const l of f.links) {
        const p = at(`sub_${l.from}`, "r"), q = at(`sub_${l.to}`, "r");
        if (p && q) ff.flows.push({ p, q, cx: Math.max(p.x, q.x) + 54 + i * 28, col: f.color });
      }
    });
    ff.size = [W, H];
    paintFlow(0);
  }

  function paintFlow(t) {
    if (!ff.size || !canvas) return;
    const g = fitCanvas(canvas, ff.size[0], ff.size[1], Math.max(1, ff.z));
    g.lineCap = g.lineJoin = "round";
    for (const { p, q, col, w, o } of ff.lines) {
      g.beginPath();
      elbow(g, p.x, p.y, q.x, q.y);
      g.globalAlpha = o;
      g.lineWidth = w;
      g.strokeStyle = col;
      g.stroke();
    }
    g.globalAlpha = 1;
    for (const { p, q, cx, col } of ff.flows) {
      g.beginPath();
      g.setLineDash([7, 7]);
      g.lineDashOffset = -((t / 1200) * 28) % 28;
      g.moveTo(p.x, p.y);
      g.bezierCurveTo(cx, p.y, cx, q.y, q.x, q.y);
      g.lineWidth = 2.2;
      g.strokeStyle = col;
      g.stroke();
      g.setLineDash([]);
      for (const e of [p, q]) {
        g.beginPath();
        g.arc(e.x, e.y, 4, 0, Math.PI * 2);
        g.fillStyle = col;
        g.fill();
      }
    }
  }

  function loop(t) {  // 점선 흐름: 전체 흐름보기가 보일 때만
    raf = 0;
    if (!st.flow || root.hidden || document.hidden || reduced.matches) return;
    paintFlow(t);
    raf = requestAnimationFrame(loop);
  }

  const draw = () => (st.flow ? measureFlow() : drawTree());

  function render(zoomDir) {  // zoomDir: "in" · "out" · false(같은 화면, 줌 없음)
    nodes = new Map();
    canvas = stage = ffBox = null;
    const scene = el("div", `scene${zoomDir ? (zoomDir === "out" ? " zo" : " zi") : ""}${st.flow ? " flowscene" : ""}`);
    scene.append(...(st.flow ? sceneFlow() : st.level === 3 ? scene3() : st.level === 1 ? scene1() : scene0()));
    root.replaceChildren(scene);
    root.classList.toggle("flowMode", st.flow);
    ro?.disconnect();
    if (st.flow) {
      apply();
      requestAnimationFrame(() => (ff.size ? measureFlow() : fit()));
      if (!raf) raf = requestAnimationFrame(loop);
    } else draw();  // 노드와 같은 첫 프레임에 선도 함께
    if (zoomDir) scene.addEventListener("animationend", draw, { once: true });
    if (stage) {
      ro = new ResizeObserver(() => draw());
      ro.observe(stage);
    }
  }

  return {
    // 주소에 맞춰 보이기. 같은 단계면 다시 그리지 않는다(이미 열린 단계를 눌러도 줌 · 다시 읽기 없음)
    show(route) {
      const next = resolve(route), k = [next.flow, next.level, next.cat, next.sub].join("|");
      if (k === key) {
        if (st.flow && !raf) raf = requestAnimationFrame(loop);
        return;
      }
      const dir = key === null ? "in" : next.flow ? "in" : st.flow ? "out" : next.level >= st.level ? "in" : "out";
      if (!next.flow) saved = routeHashOf(next);
      Object.assign(st, next);
      key = k;
      render(dir);
    },
    flow: () => st.flow,
    toggleFlow(on) { go(on ? "#arch/flow" : saved); },  // 끄면 켜기 전 단계로(접힘 상태는 그대로)
    backHash() {
      if (st.flow) return saved;
      return st.level === 3 ? `#arch/${st.cat}` : st.level === 1 ? "#arch" : null;
    },
    crumbs() {  // [글, 주소(지금 단계면 null)]
      const out = [["agent-dash", st.flow || st.level > 0 ? "#arch" : null]];
      if (st.flow) out.push(["전체 흐름보기", null]);
      else {
        if (st.level >= 1) out.push([catMap.get(st.cat).title, st.level === 1 ? null : `#arch/${st.cat}`]);
        if (st.level === 3) out.push([subMap.get(st.sub).sub.title, null]);
      }
      return out;
    },
    redraw: draw,
  };
}

function routeHashOf(s) {
  if (s.level === 3) return `#arch/${s.cat}/${s.mid}/${s.sub}`;
  return s.level === 1 ? `#arch/${s.cat}` : "#arch";
}
