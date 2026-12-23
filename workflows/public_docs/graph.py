"""공공문서 흐름 public_docs(조각 11): 요약 · 장 구상(Opus) -> 요약 승인 -> 초안(Opus) -> 초안 승인 -> [발표 자료면
디자인(Opus 코드 · 만들기 · 보고 고치기, 조각 27)] -> 검사(글 검사 · 변환 · 쪽 수 · 측정표) -> 검수(새 세션 Opus, Read만) ->
디자인 승인 · 내려받기. 차례 · 갈래는 docs/docs_flow.md 3.1 · 3.2절 · docs/docs_deck.md 2절, 규약은 docs/flows.md 4.4절

- Claude는 원본을 읽지 않는다: 작업 폴더의 뽑은 글 · 목차 · 초안 · 검사 결과만(hooks.json의 허용 목록이 막음)
- 승인 마디는 interrupt와 읽기 · 순수 코드만. 사람 의견은 상태에 두고 다음 Claude 마디가 text/사용자요청.txt에 블록으로 덧붙인다
  (요청 · 의견 · 사람이 직접 고친 목차 · 초안을 한 파일에, 조각 41)
- 열쇠 · 프롬프트는 상태와 작업 폴더에서만 만든다(무작위 · 시각 없음). 프롬프트는 늘 고정 글로 시작한다(요청 · 의견이
  맨 앞에 와 슬래시 명령으로 돌지 않게)
"""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.services import public_docs_service as pd
from app.services.flow_service import StepFailed, job_result

HEAD = "[공공문서 흐름] "
WRITE_TOOLS, READ_TOOLS, MODEL = "Read,Write,Edit", "Read", "opus"
MD_MAX = pd.MD_MAX  # 승인 상자에 보이는 목차 글자 수
KIT = Path(__file__).resolve().parents[2] / "tools" / "docs" / "deck_kit.py"  # 디자인 세션이 읽는 부품(조각 47)
DESIGNS, FIXES, LOOKS = 2, 2, 3  # 디자인 시도(초안 시도마다) · 실행 오류 고치기 · 보고 고치기(디자인 시도마다, 조각 27)


class State(TypedDict, total=False):
    input: dict  # 실행 meta의 칸 값(project · request · slides · max_pages + 조각 14 조건 purpose · rfp · mode · grade)
    attempt: int  # 지금 고리의 시도(목차 고리 · 초안 고리를 따로 센다, 화면 "반복 n/3")
    round: int  # 초안 바퀴(최종 거부마다 +1)
    feedback: list  # 사람 의견(거부할 때마다 덧붙임)
    why: str  # 다시 쓰기 이유(직전 검사 · 검수)
    note: str  # 승인 상자에 보일 안내(의견에 표지 낱말이 있어 다시 묻는 때)
    note_marks: list
    decision: str
    said: list  # 마지막 수정 요청 [답 종류, 글, 자료 이름…](조각 68): 바로 이어 같은 것이 오면 막는다. 승인하면 비움
    next: str
    verdict: str  # 최종 승인에 보일 판정 줄
    summary: dict  # 최종 승인 요약 재료(쪽 수 · 확인 필요 수 · 숫자 인용 짝 · 이유)
    files: list  # 산출물 [{"job", "path", "size"}]
    qa_marks: list
    fail: str  # 끝 상태에 있으면 실패(이어 하기 없음)
    design: int  # 디자인 시도(초안 시도마다 1부터, 레이아웃 결함이면 +1, 조각 27)
    deck: dict  # 마지막 만들기 결과(job · ok · error · pages · block · warn · files)
    built: str  # Claude가 쓴 초안(초안 마디) · 산출물을 만든 초안(검사)의 다이제스트. 디자인 승인에서 지금 초안과 다르면 hold(조각 41)
    ver: int  # files를 만든 바퀴 = 버전 번호(조각 71)
    answer: dict  # 완성 뒤 수정 요청(flows._invoke가 넣음, reopen 마디가 씀)
    passed: int  # 초안을 승인한 바퀴(조각 49): 같은 바퀴에서 저절로 다시 쓴 초안은 다시 묻지 않는다


def build(run) -> StateGraph:
    top = run.max_attempts

    def project(st) -> pd.Project:
        cfg, name = run.runs.cfg, pd.project_name(st["input"]["project"])
        if name is None:
            raise StepFailed("프로젝트 이름이 맞지 않습니다", False)
        return pd.Project(cfg["docs_root"], cfg["docs_store"], name)

    def read(path: Path) -> str:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def write(path: Path, text: str) -> None:  # 같은 이름으로 덮어써 두 번 돌아도 같게
        path.parent.mkdir(mode=0o700, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(text.encode("utf-8", "replace"))
        os.replace(tmp, path)

    def opinions(p: pd.Project, st, label: str) -> str:
        """아직 안 적힌 사람 의견을 text/사용자요청.txt에 블록으로(원문 모음에 든다, 의견 번호 · 실행마다 한 번).
        label = 그 의견을 받은 승인 답. 마지막 의견을 프롬프트에 붙일 글로 돌려준다"""
        notes, rid = st.get("feedback") or [], run.meta["id"][:8]
        with pd.LOCK:
            for i, note in enumerate(notes, 1):
                pd.add_note(p.work, f"의견 {i} · 작업 {rid} · {label}", note, key=f"의견 {i} · 작업 {rid}")
        now = (st.get("said") or ["", ""])[1]  # 이번 답에 적은 글. 비었으면(답 · 고친 글만) 앞 의견을 지금 의견처럼 옮겨 적지 않는다
        return (f"\n사람 의견(text/{pd.REQ} 맨 아래 블록, 앞 블록의 요청 · 의견 · 직접 고침도 지킴)" + (f": {now}" if now else "")) if notes else ""

    def label(st) -> str:  # 초안 바퀴의 아직 안 적힌 의견은 직전 초안 승인 · 디자인 승인 답에서 왔다
        return {"redraft": "초안 다시", "redesign": "디자인 다시", "rebuild": "고친 초안으로 다시 만들기"}.get(st.get("decision"), "디자인 승인 거부")

    def ask_claude(p: pd.Project, key: str, prompt: str, tools: str, rules: str, fresh: bool = False,
                   slot: str | None = None) -> str:
        why = pd.grade_problem(p, run.runs.cfg["docs_grades"], run.meta["input"].get("grade"))  # 조건의 보안 등급(조각 14)
        if why:
            raise StepFailed(why, False)
        bad = pd.out_of_grade(p, run.runs.cfg["docs_grades"])  # 올린 뒤 설정을 좁힌 때: 보내기 전에 멈춘다
        if bad:
            raise StepFailed(f"설정 밖 등급 자료: {', '.join(bad)[:200]}. 지우고 다시 시작하세요", False)
        return run.claude(key, prompt, model=MODEL, tools=tools, work_dir=str(p.work), fresh=fresh, rules=rules, slot=slot)

    def analyze(st):
        p, inp, a = project(st), st["input"], st["attempt"]
        hits = pd.marks(inp["request"])
        if hits:  # 보내기 전에: 고쳐서 새로 시작한다
            raise StepFailed(f"요청 글에 표지 낱말({hits[0]['word']})이 있어 보내지 않았습니다", False)
        try:
            doc = pd.prepare(p, run.meta["id"], inp["request"])
        except ValueError as e:
            raise StepFailed(str(e), False) from e
        ext = "pptx" if inp["slides"] else "docx"
        if inp.get("mode") == "기존 서식 편집" and not any(
                f.get("kind") == "template" and f["name"].rsplit(".", 1)[-1].lower() == ext for f in doc.get("files") or []):
            raise StepFailed(f"기존 서식 편집인데 {ext} 서식이 없습니다(공공문서 칸에서 서식을 올리거나 새로 작성으로)", False)
        if run.meta["session"] is None and isinstance(doc.get("session"), str):
            run.set(session=doc["session"])  # 프로젝트 세션을 이어 쓴다(보관됐거나 없으면 도우미가 새로 만든다)
        texts = sources(p)
        if not texts and not inp["request"].strip():  # 요청은 선택(조각 17): 둘 다 없으면 보낼 것이 없다
            raise StepFailed("자료도 요청도 없습니다(자료를 올리거나 요청을 적고 새로 시작하세요)", False)
        again = ("지금 summary.md · toc.md에 사람이 고친 글과 `추가 요청`의 `- 답:` 줄이 있을 수 있으니 먼저 읽고 반영하세요. " if a > 1 else "")
        prompt = (f"{HEAD}분석 · 요약 단계(시도 {a}). {again}text/{pd.REQ}(맨 아래가 지금 요청 · 의견)와 text/의 자료를 읽고 사람이 볼 요약을 summary.md에, "
                  f"목차(구상)를 toc.md에 쓰세요(둘이 어긋나지 않게). "
                  f"만드는 것은 {'발표 자료(pptx)' if inp['slides'] else '문서(docx)'}입니다."
                  + (" 장 수 · 장 나누기는 지침대로 합니다(원문 분량에 맞추고, 같음 · 동일로 칸을 채우는 장은 두지 않음)."
                     " 장마다 구상 한 줄 `- [n] 장 제목: 들어갈 것(덩이 n개) · 그림: 덩이마다 꼴`을 씁니다([1]은 표지, 초안이 이 장 목록대로 쓰입니다)."
                     if inp["slides"] else "") + f"{pd.conditions(inp)}\n"
                  f"자료 파일: {', '.join('text/' + t for t in texts) or '(없음)'}\n요청: {inp['request'] or '(없음)'}{opinions(p, st, '요약 다시')}")
        key = f"analyze:{a}"
        ask_claude(p, key, prompt, WRITE_TOOLS, "doc_common_rules.md")
        pd.set_session(p, run.meta["session"])
        if not read(p.work / "toc.md").strip():
            run.forget(key)  # [이어 하기]는 이 마디를 다시 부른다(호출 1번 더)
            raise StepFailed("목차 파일(toc.md)이 없거나 비었습니다", True)
        return {}

    def sources(p: pd.Project) -> list:
        """원문 파일 이름(text/의 뽑은 글, 요청 · 옛 메모 파일 빼고)"""
        return sorted(x.name for x in (p.work / "text").glob("*.txt") if not x.name.startswith("_") and x.name != pd.REQ)

    def gate_marks(st) -> list:
        return (st.get("note_marks") or [])

    def toc_gate(st):
        p, a = project(st), st["attempt"]
        rel = "summary.md" if read(p.work / "summary.md").strip() else "toc.md"  # 요약이 없으면(옛 실행 등) 장 구상을
        warn = [w for f in ("summary.md", "toc.md") for w in pd.text_marks(f, read(p.work / f))]
        ans = interrupt({"attempt": a, "max": top, "note": st.get("note") or "", "file": rel,
                         "md": read(p.work / rel)[:MD_MAX], "warn": gate_marks(st) + warn})
        if ans["action"] == "approve":
            return {"decision": "approve", "said": [], "attempt": 1, "round": 1, "design": 1, "note": "", "note_marks": [], "why": ""}
        return rejected(st, ans, {"attempt": a + 1}, ver=f"toc{a}")  # 수정 요청은 횟수 제한 없음(조각 68)

    def rejected(st, ans, move: dict, decision: str = "reject", ver: str | None = None) -> dict:
        """거부: 의견에 표지 낱말이 있으면 보내지 않고 같은 승인으로 다시(시도 수 그대로), 아니면 의견을 쌓고 move대로"""
        note = (ans.get("feedback") or "").strip()
        ver, p = ver or (st.get("built") or "")[:16], project(st)
        fixed = pd.edit_rows(p.work)  # 장 글을 고쳤으면(조각 85) 같은 요청도 다시 만든다
        now = [decision, note, *sources(p), *([f"버전 {ans['version']}"] if ans.get("version") else []),
               *([f"고친 글 {hashlib.sha256(fixed.encode()).hexdigest()[:12]}"] if fixed else [])]
        # 같은 승인에서 바로 앞과 같은 수정 요청(두 번 눌림 등, 조각 68). 그사이 답 · 글을 고쳤거나 자료를 더했으면 다른 요청이다
        if note and st.get("said") == now and not pd.edited(p, run.meta["id"], ver):
            return {"decision": "again", "note": "바로 앞과 같은 수정 요청입니다. 바꿔서 보내세요", "note_marks": []}
        hits = pd.marks(note, "의견")
        if hits:
            return {"decision": "again", "note": f"의견에 표지 낱말({hits[0]['word']})이 있어 보내지 않았습니다. 고쳐서 다시 보내세요",
                    "note_marks": hits}
        return {"decision": decision, "said": now, "note": "", "note_marks": [],
                "feedback": (st.get("feedback") or []) + ([note] if note else [])} | move

    def draft(st):
        p, r, a = project(st), st["round"], st["attempt"]
        why = f"\n다시 쓰는 이유: {st['why']}" if st.get("why") else ""
        prompt = (f"{HEAD}초안 단계(바퀴 {r}, 시도 {a}/{top}). 사람이 승인한 요약 summary.md와 목차 toc.md대로 절마다 "
                  f"draft/NN_<절>.md를 쓰거나 고치세요(사람이 요약을 고쳐 목차와 어긋나면 toc.md부터 맞춥니다)"
                  f"{'(발표 자료는 장 구상([n] 줄)대로: 장 하나가 ## 하나)' if st['input']['slides'] else ''}. "
                  f"만드는 것은 {'발표 자료(pptx)' if st['input']['slides'] else '문서(docx)'}입니다.{pd.conditions(st['input'])}\n"
                  f"자료 파일(요약 뒤에 사람이 더 올린 것이 있으면 읽고 반영): {', '.join('text/' + t for t in sources(p)) or '(없음)'}"
                  f"{why}{opinions(p, st, label(st))}")
        if not st["input"]["slides"]:  # 문서 꼴 · 예시(조각 89)는 Word를 만들 때만
            prompt += "\n\n" + read(Path(__file__).with_name("doc_word_rules.md"))
        key = f"draft:{r}:{a}"
        ask_claude(p, key, prompt, WRITE_TOOLS, "doc_common_rules.md")
        if not pd.drafts(p.work):
            run.forget(key)
            raise StepFailed("비지 않은 초안 파일(draft/NN_<절>.md)이 없습니다", True)
        memo = pd.check_drafts(p.work, slides=True, budget=False)["memo"] if st["input"]["slides"] else []
        if memo:  # 조각 77: 발표 메모는 쓰지 않는다. > 줄은 장에 안 들어가니 디자인 전에 한 번 고친다(할 일이 빠지지 않게, 조각 47)
            lines = "\n".join(f"- {x['file']} {x['line']}줄: {x['item']}" for x in memo[:10])
            ask_claude(p, f"memo:{r}:{a}", f"{HEAD}초안 고치기(바퀴 {r}, 시도 {a}/{top}): 발표 메모(> 줄)는 쓰지 않습니다. 아래 줄과 그 "
                       f"밖의 > 줄을 모두 없애세요. 읽는 사람이 할 일 · 조건이면 그 단계 장의 장 글(- 줄)로 옮기고, 배경 · 경위면 지웁니다.\n{lines}",
                       WRITE_TOOLS, "doc_common_rules.md")
        pair = pd.check_drafts(p.work, slides=True, budget=False)["pair"] if st["input"]["slides"] else []
        if pair:  # 조각 47(11 · 12바퀴 심사 3명): 한 줄에 두 가지면 디자인이 한 띠에 두 주제를 섞는다
            lines = "\n".join(f"- {x['file']} {x['line']}줄: {x['item']}" for x in pair[:10])
            ask_claude(p, f"pair:{r}:{a}", f"{HEAD}초안 고치기(바퀴 {r}, 시도 {a}/{top}): 아래 줄은 굵은 이름표 둘을 한 줄에 "
                       f"이었습니다. 한 줄에 한 가지만 두고(줄을 나눔), 같은 경고가 다른 장에 있으면 한 곳에만 두세요.\n{lines}",
                       WRITE_TOOLS, "doc_common_rules.md")
        return {"built": pd.drafts_sha(p.work)}

    def draft_gate(st):
        """초안 승인(조각 49): 장마다 제목 · 내용을 보고 바로 고친 뒤 디자인으로. 다시 요청은 새 바퀴의 초안부터"""
        p, r = project(st), st["round"]
        warn = gate_marks(st) + [w for f in pd.drafts(p.work) for w in pd.text_marks(f"draft/{f.name}", read(f))]
        built = st.get("built")
        ans = interrupt({"attempt": st["attempt"], "max": top, "note": st.get("note") or "", "warn": pd.pick(warn, pd.MARKS_CAP * 2)}
                        | ({"built": built} if isinstance(built, str) else {}))
        if ans["action"] == "approve":
            return {"decision": "approve", "said": [], "note": "", "note_marks": [], "passed": r}
        return rejected(st, ans, {"round": r + 1, "attempt": 1, "design": 1, "why": "초안 승인에서 다시 쓰기로 했습니다"}, "redraft")

    def land(p: pd.Project, job: dict) -> None:
        """만들기 결과를 deck/로: 지난 장 그림 · 연락판 · 측정표 · 장 글을 먼저 지운다(지난 만들기와 섞이지 않게, docs/docs_deck.md 2.4절)"""
        deck = p.work / "deck"
        for d in ("pages", "grid"):
            shutil.rmtree(deck / d, ignore_errors=True)
        for f in ("report.json", "text.md", "edits.next.json"):
            (deck / f).unlink(missing_ok=True)
        j = run.runs.jobs.jobs.get(job["job"])
        if j and (j.dir / "out" / "edits.json").is_file():
            shutil.copyfile(j.dir / "out" / "edits.json", p.work / pd.NEXT)
        for f in (job["files"] or []) if j else []:
            rel = f["path"]
            if rel.startswith(("pages/", "grid/")) or rel in ("report.json", "text.md", "template.json"):
                dst = deck / rel
                dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                shutil.copyfile(j.dir / "out" / rel, dst)

    def cover(inp: dict) -> dict:  # 표지 값(조각 70 · 105). 없는 옛 실행은 끔 · 빈 글
        return {"logo": bool(inp.get("logo")), "team": inp.get("team") or "", "author": inp.get("author") or ""}

    def make_deck(p: pd.Project, key: str, inp: dict, build: bool = True) -> dict:
        job = run.tool(key, "docs_deck", {"project": p.name, "build": build, "pages": inp.get("max_pages") or 0} | cover(inp))
        land(p, job)
        out = job["result"] if isinstance(job["result"], dict) else {}
        return {"job": job["job"], "ok": out.get("ok") is True, "error": str(out.get("error") or "")[-2000:],
                "pages": out.get("pages") if type(out.get("pages")) is int else None,
                "block": [str(x) for x in out.get("block") or []][:50], "warn": [str(x) for x in out.get("warn") or []][:50],
                "files": [{"job": job["job"], "path": f["path"], "size": f["size"]} for f in job["files"] or []
                          if pd.shown(f["path"])]}

    def finished(answer: str) -> bool:  # 보고 고치기 답의 마지막 줄이 '끝'
        lines = [x.strip(" .\t") for x in answer.strip().splitlines() if x.strip()]
        return bool(lines) and lines[-1] == "끝"

    def design(st):
        """발표 자료 디자인(조각 27): 디자인 세션(시도마다 새 세션 칸)이 kit 사본을 읽고 deck/build.py(맨 위 PLAN)를 쓰고, 만들기(엄격 칸)
        -> 실행 오류면 고치기(FIXES번, 같은 세션) -> 새 세션이 장 그림을 보고 고치기(LOOKS바퀴, 답 '끝'이면 멈춤, 조각 47).
        마지막 판의 막는 것이 가장 나은 판보다 많으면 그 판으로 되돌려 다시 만든다. 열쇠는 상태에서만(되풀이해도 같은 차례)"""
        p, inp, r, a = project(st), st["input"], st["round"], st["attempt"]
        d = st.get("design") or 1
        base, slot = f"{r}:{a}:{d}", f"design:{r}:{a}:{d}"
        deck, keep = p.work / "deck", p.work / "deck" / "keep"  # keep/: 만들기마다 build.py 사본(세션은 못 읽음)
        keep.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(KIT, deck / "deck_kit.py")
        template = any((p.keep / "template").glob("*.pptx"))
        if template:  # 서식 정보 deck/template.json
            make_deck(p, f"deckinfo:{base}", inp, build=False)

        def ask(key: str, prompt: str) -> str:
            return ask_claude(p, key, prompt, WRITE_TOOLS, "doc_ppt_rules.md", slot=slot)

        # 만든 덱에 말한 것만 고치는 판인가(조각 71): 디자인 승인 · 완성 뒤의 수정 요청에 글이 있을 때
        note = (st.get("said") or ["", ""])[1] if st.get("decision") == "redesign" and (deck / "build.py").is_file() else ""
        want = f"분량 {inp['max_pages']}장(이 장 수로 만든다). " if inp.get("max_pages") else ""
        why = f"\n다시 짜는 이유: {st['why']}" if st.get("why") else ""
        # 셋 다 없으면 말하지 않는다: 이 칸이 생기기 전 실행의 되풀이가 같은 프롬프트로 끝난 답을 다시 쓰게(조각 70)
        brand = (f" 서식 표지에 넣을 값: 팀 {inp.get('team') or '없음'} · 작성자 {inp.get('author') or '없음'} · 로고 "
                 f"{'켬(kit logo())' if inp.get('logo') else '끔'}." if inp.get("team") or inp.get("author") or inp.get("logo") else "")
        typed = pd.edit_rows(p.work)  # 이번에 바뀐 것은 check가 적는다(여기서 적으면 이어 하기의 프롬프트가 달라짐)
        if typed:  # 만들기는 글이 그대로인 장에만 넣는다(조각 85)
            why += ("\n사람이 장에서 바로 고친 글이 있습니다: build.py에도 새 글로 씁니다. 지금 요청이 그 글을 되돌리거나 바꾸거나 지우라고 하면 요청대로 쓰고 "
                    "build.py에 `# 고침 뺌: <id> ...` 줄을 더합니다. 한 줄에 하나씩 [id, 장, 자리, [앞 글, ...], 새 글]:\n" + typed)
        key = f"code:{base}"
        ask(key, f"{HEAD}디자인 단계(바퀴 {r}, 시도 {a}/{top}, 디자인 {d}/{DESIGNS}). 디자인 지침대로 toc.md와 draft/의 초안을 "
                 f"발표 자료로 만드는 python-pptx 코드를 deck/build.py에 쓰세요"
                 + ("(지금 deck/build.py가 사람이 본 덱입니다: 의견에 적힌 것만 고치고 말하지 않은 장 · 꼴 · 색 · 글은 그대로 둡니다(발표자 노트는 있으면 뺌). 장 글이나 장 수를 "
                    "바꾸라는 의견이면 이번에는 toc.md의 장 구상과 draft/도 같이 고칩니다). " if note else "(있으면 지금 초안에 맞게 새로 쓰거나 고칩니다). ")
                 + f"장 수 · 차례 · 장 글은 사람이 승인한 초안(draft/, ## 하나가 장 하나)대로, 표지 · 그림 꼴은 toc.md의 장 구상([n] 줄)대로 합니다. 먼저 deck/deck_kit.py(부품)를 읽고, build.py 맨 위에 "
                 f'PLAN = """..."""(덱 결정 한 줄 + 장마다 `[n] 꼴 | 부품 | 단위 수 | 첫 시선 | 강조 한 곳`)을 쓴 뒤 그대로 짭니다. {want}'
                 + ("서식이 있습니다: deck/template.json을 읽고 서식 파일로 만드세요." + brand if template
                    else "서식이 없습니다: 내용에 맞게 디자인을 정하세요.") + f"{pd.conditions(inp)}{why}{opinions(p, st, label(st))}")
        if not (p.work / "deck" / "build.py").is_file():
            run.forget(key)
            raise StepFailed("deck/build.py가 없습니다", True)
        i = fixes = looks = 0
        best, fixed = None, []  # best: (막는 것 수, 판 번호) 실행된 판 중 막는 것이 가장 적은 마지막 판 · 앞 보기들이 고친 목록
        while True:
            if f"deck:{base}:{i}" not in run.meta["steps"]:  # 되풀이(이어 하기) 때는 지난 사본을 지금 판으로 덮지 않는다
                pd.keep_drops(deck / "build.py", [keep / f"{n}.py" for n in range(i)])
                shutil.copyfile(deck / "build.py", keep / f"{i}.py")
            got = make_deck(p, f"deck:{base}:{i}", inp)
            if got["ok"] and (best is None or len(got["block"]) <= best[0]):
                best = (len(got["block"]), i)
            i += 1
            if not got["ok"]:
                if fixes >= FIXES:
                    break
                fixes += 1
                ask(f"fix:{base}:{fixes}", f"{HEAD}디자인 단계: deck/build.py 실행이 실패했습니다(고치기 {fixes}/{FIXES}). 오류를 보고 "
                                           f"build.py를 고치세요.\n오류 끝 부분:\n{got['error'] or '(없음)'}")
                continue
            if looks >= LOOKS:
                break
            looks += 1
            lost = pd.read_edits(p.work, pd.NEXT)["lost"]
            shots = sorted((deck / "pages").glob("p-*.png"), key=lambda x: int(re.sub(r"\D", "", x.stem) or 0))
            answer = ask_claude(
                p, f"look:{base}:{looks}",
                f"{HEAD}디자인 단계: 이 덱({got['pages']}장)을 처음 보는 검토자로 보고 고치세요(보기 {looks}/{LOOKS}). "
                "deck/build.py 맨 위 PLAN과 deck/report.json(막는 것 · 알림)을 읽고, "
                + (f"모든 장 그림({', '.join('deck/pages/' + x.name for x in shots)})을 차례로 여세요(연락판 deck/grid/는 장끼리 견줄 때만). " if shots
                   else "장 그림이 없습니다(변환기 없음): deck/text.md를 읽으세요. ")
                + "답 첫머리에 `- n장: 문제 -> 고칠 방법`을 심한 것부터 6개까지 쓰고 그대로 deck/build.py를 고칩니다. "
                + ("다시 볼 수 없는 마지막 보기라 확실한 결함만 작게 고칩니다(글 줄이기 · 폭 · 줄바꿈). " if looks == LOOKS else "")
                + "고칠 것이 없으면 build.py를 그대로 두고 답을 '끝' 한 단어로 쓰세요"
                + (f"\n이 덱은 사람이 이미 본 덱에서 요청한 것만 고친 것입니다. 요청: {note}\n요청이 반영됐는지 먼저 보고, 그 밖의 장은 막는 것만 고칩니다" if note else "")
                + ("\n사람이 장에서 바로 고친 글이 이 덱에 안 보입니다: 어느 장이든 새 글을 build.py에 넣습니다. 요청이 되돌리거나 바꾸거나 지우라고 한 글이면 "
                   "넣지 않고 `# 고침 뺌: <id>` 줄을 더합니다. [id] 장 자리 '앞 글' -> '새 글':\n" + "\n".join(f"[{e['id']}] {t}" for e, t in zip(lost, pd.lost_rows({"lost": lost}))) if lost else "")
                + ("\n앞 보기가 고친 것(되돌리지 않음):\n" + "\n".join(fixed[-12:]) if fixed else ""),
                WRITE_TOOLS, "doc_ppt_rules.md", fresh=True)
            new = [x.strip() for x in answer.splitlines() if re.match(r"\s*(?:[-*]|\d+\.)\s*\**\s*\d[\d,~ ·]*장", x)]
            fixed += new
            if finished(answer) and not new:  # 목록을 쓰고 고친 답은 '끝'이어도 한 번 더 만든다
                break
        if best and (not got["ok"] or len(got["block"]) > best[0]):  # 마지막 고침이 망침: 가장 나은 판으로
            shutil.copyfile(keep / f"{best[1]}.py", deck / "build.py")
            pd.keep_drops(deck / "build.py", [keep / f"{n}.py" for n in range(i)])
            got = make_deck(p, f"deck:{base}:{i}", inp)
        return {"deck": got, "design": d}

    def check(st):
        p, inp, r, a = project(st), st["input"], st["round"], st["attempt"]
        slides = inp["slides"]
        pd.take_edits(p.work, run.meta["id"])
        res = pd.check_drafts(p.work, slides, budget=not slides)  # 발표 자료는 디자인 단계가 짠다(초안은 내용만, 조각 27)
        layout, left, over = [], [], []
        if slides:
            deck = st.get("deck") or {}
            for k, v in pd.check_deck(p.work).items():  # 장에 들어간 글도
                res[k] += v
            pages, warnings, files, inputs = deck.get("pages"), list(deck.get("warn") or []), deck.get("files") or [], None
            layout = list(deck.get("block") or []) if deck.get("ok") else [f"만들기 실패: {(deck.get('error') or '-')[:300]}"]
        else:
            job = run.tool(f"convert:{r}:{a}", "docs_convert", {"project": p.name, "slides": False} | cover(inp))  # 막혀도 돌린다
            out = job["result"] if isinstance(job["result"], dict) else {}
            pages, warnings, inputs = out.get("pages"), [str(w) for w in out.get("warnings") or []], out.get("inputs")
            left = [w for w in warnings if "{{" in w]  # 만든 문서에 남은 자리표시(조용한 실패)
            over = [w for w in warnings if w.startswith("넘침")]  # 변환이 잰 글상자 넘침(조각 20-1)
            files = [{"job": job["job"], "path": f["path"], "size": f["size"]} for f in job["files"] or []]
        content = [f"{name} {n}건" for name, n in (("금칙어", len(res["banned"])), ("자리표시", len(res["placeholders"]) + len(left)),
                                                  ("슬라이드 글자 예산", len(res["slides"])), ("부연 설명", len(res["filler"])),
                                                  ("한 줄 두 가지", len(res.get("pair") or [])),
                                                  ("넘침", len(over))) if n]
        if not slides and inp["max_pages"] and type(pages) is int and pages > inp["max_pages"]:
            content.append(f"쪽 넘침({pages}쪽 > {inp['max_pages']}쪽)")
        blocked = content + layout
        doc = res | {"round": r, "attempt": a, "blocked": blocked, "pages": pages, "warnings": warnings, "inputs": inputs,
                     "layout": layout}
        write(p.work / "check" / f"{r}-{a}.json", json.dumps(doc, ensure_ascii=False, indent=1))
        summary = {"pages": pages, "todo": len(res["todo"]), "warnings": warnings[:10], "reasons": blocked[:20], "pairs": []}
        state = {"files": files, "summary": summary, "qa_marks": [], "built": pd.drafts_sha(p.work), "ver": r}
        if not blocked:
            return state | {"next": "qa"}
        d = st.get("design") or 1
        if layout and not content and d < DESIGNS:  # 레이아웃 결함만: 초안은 그대로 디자인만 새 세션으로
            return state | {"next": "design", "design": d + 1,
                            "why": f"측정에 막혔습니다({'; '.join(layout[:10])}). deck/report.json을 읽고 고치세요"}
        if a < top:  # 검수 없이 다시 쓴다(Claude 호출을 아낌)
            return state | {"next": "draft", "attempt": a + 1, "design": 1,
                            "why": f"검사에 막혔습니다({', '.join(content + layout[:5])}). check/{r}-{a}.json을 읽고 고치세요"
                                   + ("(디자인을 다시 짜도 막혔으면 장 수 · 글 양을 줄이세요)" if layout and not content else "")}
        return state | {"next": "final_gate", "verdict": "검사 통과 못 함"}

    def qa(st):
        p, r, a = project(st), st["round"], st["attempt"]
        res = json.loads(read(p.work / "check" / f"{r}-{a}.json") or "{}")
        items = sorted({x["item"] for k in ("numbers", "modifiers") for x in res.get(k) or []})
        opinions(p, st, label(st))  # 문서의 [고친 초안으로 다시 만들기]는 초안 · 디자인 없이 여기로 온다
        prompt = (f"{HEAD}검수 단계(바퀴 {r}, 시도 {a}/{top}). 검수 기준대로 draft/의 초안"
                  f"{'과 만든 장의 글(deck/text.md)' if st['input']['slides'] else ''}을 요청 · 의견(text/{pd.REQ}) · 목차(toc.md) · "
                  f"원문(text/)과 견주고, 검사 결과 check/{r}-{a}.json의 근거 없음 후보 {len(items)}개마다 원문 인용을 대거나 "
                  f"근거 없음으로 두세요.\n원문 파일: {', '.join('text/' + t for t in sources(p)) or '(없음)'}\n"
                  "답은 정한 두 줄 형식으로만 씁니다")
        answer = ask_claude(p, f"qa:{r}:{a}", prompt, READ_TOOLS, "doc_qa.md", fresh=True)
        got = pd.judge(answer, p.work, items)
        write(p.work / "qa" / f"{r}-{a}.json", json.dumps(got | {"round": r, "attempt": a}, ensure_ascii=False, indent=1))
        v = got["verdict"] or {}
        reasons = [got["reason"], *v.get("reasons", []), *(f"빠진 요구: {x}" for x in v.get("missing", [])),
                   *(f"근거 없음: {x}" for x in [*v.get("unsupported", []), *got["left"]])]
        summary = st["summary"] | {"reasons": [x for x in reasons if x][:20],
                                   "pairs": [f"{s['item']} <- {s['file']}: {s['quote'][:80]}" for s in got["confirmed"]][:20]}
        state = {"summary": summary, "qa_marks": pd.marks(answer, "검수 답")}
        if got["pass"]:
            return state | {"next": "final_gate", "verdict": "검수 통과"}
        if a < top:
            return state | {"next": "draft", "attempt": a + 1, "design": 1,
                            "why": f"검수에서 실패했습니다({'; '.join(summary['reasons'][:10])})"}
        return state | {"next": "final_gate", "verdict": "검수 통과 못 함"}

    def restore(p: pd.Project, v: int) -> dict:
        """버전 v의 글 · 디자인 코드를 작업 폴더로 되돌리고 그때의 상태를 준다(조각 71). 장 그림 · 측정표는 그 작업 결과에서"""
        got = pd.load_version(p, run.meta["id"], v)
        if got is None:
            raise StepFailed(f"버전 {v}의 보관 파일이 없습니다", False)
        jid = next((f["job"] for f in got.get("files") or []), "")
        job = run.runs.jobs.jobs.get(jid)
        if job and run.meta["input"].get("slides"):
            land(p, {"job": jid, "files": (job_result(job) or {}).get("files") or []})
        run.set(version=v)
        return got

    def final_gate(st):
        p, r, a, s = project(st), st["round"], st["attempt"], st.get("summary")
        v = st.get("ver") or r
        pd.keep_version(p, run.meta["id"], v, st)
        run.set(version=v)
        warn = gate_marks(st) + pd.text_marks("toc.md", read(p.work / "toc.md")) + (st.get("qa_marks") or [])
        for path in pd.drafts(p.work):
            warn += pd.text_marks(f"draft/{path.name}", read(path))
        # 사람이 초안을 고쳐 산출물을 만든 초안과 달라졌으면 승인 전에 다시 만들게(조각 41). 마디가 직접 보므로 다시 물어도 남는다
        built = st.get("built")
        edited = isinstance(built, str) and (pd.stale(p.work, built) or pd.edited(p, run.meta["id"], built[:16]))
        acts = (["redesign"] if st["input"]["slides"] else []) + (["rebuild"] if edited else [])  # redesign = 디자인만 다시(조각 27)
        ans = interrupt({"attempt": a, "max": top, "note": st.get("note") or "", "md": pd.points(s), "verdict": st.get("verdict") or "",
                         "files": st.get("files") or [], "warn": pd.pick(warn, pd.MARKS_CAP * 2)}
                        | ({"actions": acts} if acts else {}) | ({"hold": pd.HOLD} if edited else {})
                        | ({"built": built} if isinstance(built, str) else {}))
        if ans["action"] == "approve" and edited:  # 서버(flows.resume)가 hold로 막지만, 그 사이 고친 경우에도 반영 전 산출물로 끝나지 않게
            return {"decision": "again", "note": "", "note_marks": []}
        if ans.get("version") in (None, v):
            return settle(st, ans | {"version": None})
        back = restore(p, ans["version"])  # 지난 버전을 골라 승인 · 수정 요청(조각 71). 고친 초안이 있으면 서버가 막는다
        return back | settle(st | back, ans)

    def settle(st, ans) -> dict:
        """디자인 승인의 답 -> 다음 상태. ans version = 지난 버전으로 되돌린 뒤인가"""
        r, old = st["round"], (f". 버전 {ans['version']}으로 되돌린 뒤입니다(그 뒤에 한 요청은 지킬 것이 아님)" if ans.get("version") else "")
        move = {"round": r + 1, "attempt": 1, "design": 1}  # 새 바퀴는 시도 1부터
        if ans["action"] == "approve":
            return {"decision": "approve", "said": [], "note": "", "note_marks": []}
        if ans["action"] == "rebuild":  # 사람이 고친 초안 그대로 새 바퀴의 디자인(발표 자료) · 검사(문서)부터(조각 41)
            return rejected(st, ans, move | {"passed": r + 1, "why": f"사람이 초안을 직접 고쳤습니다(표지 · 절 이름은 toc.md, text/{pd.REQ} 맨 아래 "
                                             "'직접 고침'). 고친 초안대로 만드세요"}, "rebuild")
        if ans["action"] == "redesign":  # 초안 그대로 새 바퀴의 디자인부터
            return rejected(st, ans, move | {"passed": r + 1, "why": f"디자인 승인에서 디자인만 다시 짜기로 했습니다{old}"}, "redesign")
        return rejected(st, ans, move | {"why": f"디자인 승인에서 거부됐습니다{old}"})

    def reopen(st):
        """완성(또는 버전이 있는 취소) 뒤의 수정 요청(조각 71): 고른 버전으로 되돌리고 디자인 승인의 답과 같게"""
        p, ans, last = project(st), st["answer"], st.get("ver") or st["round"]
        if not pd.version_ids(p, run.meta["id"]):  # 버전 보관 전에 끝난 실행: 지금 작업 폴더가 마지막 버전
            pd.keep_version(p, run.meta["id"], ans["version"], st)
        back = restore(p, ans["version"]) | {"said": [], "answer": {}}
        return back | settle(st | back, ans | ({"version": None} if ans["version"] == last == st["round"] else {}))  # 고치다 취소한 바퀴가 있으면 되돌린 것을 알림

    def after_toc(st):
        if st["decision"] == "again":
            return "toc_gate"
        if st["decision"] == "approve":
            return "draft"
        return END if st.get("fail") else "analyze"

    def to_make(st):
        return "design" if st["input"]["slides"] else "check"

    def after_draft_gate(st):
        return {"again": "draft_gate", "approve": to_make(st)}.get(st["decision"], "draft")

    def after_final(st):
        return {"again": "final_gate", "approve": END, "redesign": "design",
                "rebuild": to_make(st), "reopen": "reopen"}.get(st["decision"], "draft")

    g = StateGraph(State)
    for name, fn in (("analyze", analyze), ("toc_gate", toc_gate), ("draft", draft), ("draft_gate", draft_gate),
                     ("design", design), ("check", check), ("qa", qa), ("final_gate", final_gate)):
        g.add_node(name, run.node(name, fn))
    g.add_node("reopen", run.node("final_gate", reopen))  # 기록 · 화면에는 디자인 승인으로
    g.add_edge(START, "analyze")
    g.add_edge("analyze", "toc_gate")
    g.add_conditional_edges("toc_gate", after_toc, ["toc_gate", "draft", "analyze", END])
    g.add_conditional_edges("draft", lambda st: to_make(st) if st.get("passed") == st["round"] else "draft_gate",
                            ["draft_gate", "design", "check"])
    g.add_conditional_edges("draft_gate", after_draft_gate, ["draft_gate", "draft", "design", "check"])
    g.add_edge("design", "check")
    g.add_conditional_edges("check", lambda st: st["next"], ["draft", "design", "qa", "final_gate"])
    g.add_conditional_edges("qa", lambda st: st["next"], ["draft", "final_gate"])
    for name in ("final_gate", "reopen"):
        g.add_conditional_edges(name, after_final, ["final_gate", "draft", "design", "check", "reopen", END])
    return g
