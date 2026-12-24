"""공공문서 흐름(조각 11)의 상황판 쪽: 프로젝트 두 자리 · 올리기(등급 · 표지 · 글 뽑기) · 목록 · 지우기 · 보기 ·
글 검사 · 판정 해석 · 인용 확인. 차례 · 규칙은 docs/docs_flow.md 3절

대외비의 경계는 하나다: GPU 서버에 올리지 않는다(등급 고르기 · 대외비 거절 · 저장 전 표지 검사). 원본 · 서식은 보관 폴더
(var/docs/<프로젝트>/, Claude가 닿지 않음)에, Claude가 읽는 것은 작업 폴더(projects/public_docs/<프로젝트>/)의 뽑은 글뿐이다
"""
import asyncio
import contextlib
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

from app.services import flow_service as flows
from app.services import job_service as jobs
from app.utils import cite
from app.services import policy_service as policy
from app.services.turn_service import child_env, loads, now_iso

FLOW = "public_docs"
EXTRACT = jobs.TOOLS_DIR / "docs" / "extract.py"
DECK_TEXT = jobs.TOOLS_DIR / "docs" / "deck_text.py"  # 만든 pptx의 글상자 자리(조각 85)
TEXT_S = 180  # 장 글을 넣고 다시 뽑는 작업을 기다리는 초
# 장비마다 맞출 값이 아닌 것은 모듈 상수(시험은 바꿔 끼운다). 값은 배치 때 실측(docs/docs_flow.md '한계 · 미실측')
EXTRACT_S = 60
EXTRACT_MEM = 2 << 30  # 리눅스 글 뽑기 프로세스의 주소 공간 상한
EXTRACT_OUT = 64 << 20  # 뽑기 출력 상한(ASCII JSON이라 한글은 글자마다 6바이트). 넘으면 읽기를 멈추고 자식을 끈다
EXTRACT_SLOTS = threading.BoundedSemaphore(2)  # 동시에 도는 글 뽑기 수(넘으면 503)
PDF_S, PDF_WIDTH = 30, 1400  # 근거 자리 찾기 · 쪽 그림(조각 106): 시간 상한 · 그림 폭 px
PDF_SLOTS = threading.BoundedSemaphore(2)  # 넘으면 기다린다(한 번에 쪽 그림 여러 장을 받음)
TEXT_MAX = 8 << 20  # 뽑은 글 파일당 상한(UTF-8 바이트)
TEXT_TOTAL = 32 << 20  # 프로젝트 원문 모음(text/*.txt) 합계 상한: 글 검사가 시도마다 전체를 정규화한다
GRADES = ("public", "internal")  # 넣어도 되는 등급 후보(config docs_grades가 고름). 대외비(secret)는 어느 설정에서도 받지 않는다
GRADE_LABEL = {"public": "공개", "internal": "내부"}
EXTS = {"source": ("pdf", "docx", "pptx", "hwpx", "md", "txt", "csv"), "template": ("docx", "pptx")}
SHELF = ".tpl"  # 서식 보관함(조각 91): 서식만 든 프로젝트 하나. 점으로 시작해 프로젝트 이름과 겹치지 않고 작업 목록에도 안 나온다
VIEW = ("summary.md", "toc.md", "draft/[0-9][0-9]_*.md", "check/*.json", "qa/*.json", "text/*.txt")  # 보기 API가 내주는 것
VIEW_MAX = 1 << 20
VIEWS_CAP = 300
MARKS_CAP = 20
BAD_CHARS = '/\\:*?"<>|'  # 파일 이름에 못 쓰는 글자(윈도우 기준: 받은 파일도 이 이름)
NAME = re.compile(r"""(?![ .])[^/\\:*?"<>|]{1,80}(?<![ .])""")  # 프로젝트 제목(= 작업 폴더 · 받는 파일 이름, 조각 68). 안 보이는 글자는 project_name이 막음
NAME_BYTES = 240  # 폴더 · 파일 이름 상한 255바이트에서 확장자 몫을 뺀 것(한글 80자)
NAME_RULE = "제목은 80자까지, / \\ : * ? \" < > | 는 못 쓰고 점으로 시작하거나 빈칸 · 점으로 끝나지 않게 적으세요"
OUTPUTS = ("summary.md", "toc.md", "draft", "check", "qa", "deck/edits.json", "deck/edits.next.json")  # 실행이 바뀌면 old/로 옮기는 것
REQ = "사용자요청.txt"  # text/의 사람 글 한 파일(요청 · 의견 · 직접 고침 블록을 프로젝트 내내 덧붙임, 조각 41)
NOTE_MAX = 20_000  # 블록 본문 상한(UTF-8 바이트)
MD_MAX = 20_000  # 승인 상자에 보이는 목차 글자 수(graph.py와 같이 씀)
EDIT = {"summary.md": ("toc_gate",), "toc.md": ("toc_gate", "draft_gate", "final_gate"), "draft/[0-9][0-9]_*.md": ("draft_gate", "final_gate")}  # 사람이 고칠 수 있는 파일 -> 그 파일을 고치는 승인 대기(조각 41 · 49 · 77)
EDIT_MAX = 600_000  # 고칠 수 있는 글(글자 수 · UTF-8 바이트 둘 다). 넘는 파일은 보기가 x-sha를 주지 않아 읽기만
EDIT_WHEN = "요약은 요약 승인 대기에서, 표지 · 초안은 초안 · 디자인 승인 대기에서만 고칩니다"
HOLD = "고친 초안을 먼저 반영하세요"
BUSY_RUN = "만드는 중입니다. [작업 취소]한 뒤 지우세요"
OLD_WAIT = "직접 고치기를 넣기 전에 걸린 승인 대기라 고칠 수 없습니다([수정 요청]하면 새 바퀴에서 고칠 수 있음)"
LOCK = threading.RLock()  # project.json 읽고 고쳐 쓰기 · 파일 놓기(올리기 · 지우기 · 흐름의 시작 준비가 같이 씀)
SECRET = "대외비 자료는 이 흐름에 넣지 않습니다. 필요한 내용은 내려받은 뒤 직접 채우세요"
BUSY = "다른 글 뽑기가 도는 중입니다. 잠시 뒤 다시"
NO_TEXT = "글을 뽑지 못했습니다(깨진 파일 · 글 없는 PDF · PDF 라이브러리 없음 · 너무 큰 압축 · 시간 초과). 저장하지 않았습니다"

# 글 검사 상수(AI 말투 · 근거가 필요한 수식어)
BANNED = ("시너지", "극대화", "혁신적인", "유기적인", "도모", "에 있어서", "되어지")
MODIFIERS = ("최초", "최고", "최대", "최다", "유일", "독보적", "세계 수준", "획기적", "압도적")
SLIDE_BULLETS, SLIDE_CHARS = 5, 40  # 조각 20-1: 한 장 글머리 · 한 줄 글자(표 줄 · > 메모 줄은 빼고)
FILLER = ("이 장에서는", "이번 장에서는", "다음과 같다", "다음과 같습니다", "아래와 같다", "아래와 같습니다", "살펴보면",
          "살펴보겠", "의미한다", "의미합니다", "라고 할 수 있", "참고로", "요약하면", "정리하면", "즉,")  # 부연 설명 말(조각 20-1)
TODO = re.compile(r"\[확인 필요:[^\]]*\]")
# 한 줄에 굵은 이름표 둘, 앞 갈래 글이 낱말 3개 넘음(조각 47, 11 · 12바퀴 심사 3명. 범례 '**1** 가동 · **0** 정지'는 뺌)
TWO_LABELS = re.compile(r"^\s*- \*\*[^*]+\*\* (?:[^*\u00b7 ]+ ){3,}\u00b7 \*\*[^*]+\*\*")


PLACE = re.compile(r"\{\{[^{}\n]*(?:\}\}?)?")  # 닫지 않은 '{{'도
NUM = re.compile(r"\d+(?:\.\d+)?")
COMMA = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_M, _D = r"(0?[1-9]|1[0-2])", r"(0?[1-9]|[12]\d|3[01])"
DATE = re.compile(rf"(?<![\d.])((?:19|20)\d\d)\s*(?:[.\-]|년)\s*{_M}\s*(?:[.\-]|월)\s*{_D}(?!\d)\s*(?:일|\.(?!\d))?")
MONTH = re.compile(rf"(?<![\d.])((?:19|20)\d\d)\s*(?:\.|년)\s*{_M}(?!\d)(?!\.\d)\s*월?")
# 줄 머리 · 제목 번호: 제목은 '## 01' · '## 2.1', 그 밖은 점 · 괄호가 붙은 것만('1.' · '2.1' · '1)' · '- 1.'). '- 300 명'의 300은 숫자다
HEAD_NO = re.compile(r"^\s*(?:#+\s*\d{1,3}(?:\.\d{1,3})*[.)]?|(?:[-*+]\s+)?\d{1,3}(?:(?:\.\d{1,3})+[.)]?|[.)]))(?=\s|$)")
BULLET = re.compile(r"^\s*[-*+]\s+")
BR = re.compile(r"<br\s*/?>", re.I)  # 표 칸 안 줄바꿈
RANK = re.compile(r"(?<![\d.,])[1-9]안(?!건)")  # 순위 이름표 '1안'(문서가 붙인 차례라 근거 숫자가 아님, 조각 89)
LABEL = re.compile(r"\s*(?:[-*+]\s+)?\d{1,2}\s*")  # 장 글에서 줄 전체가 두 자리까지 숫자: 장 번호 · 단계 차례 꾸밈(조각 27 실측)
PAGE_NO = re.compile(r"\s*(?:[-*+]\s+)?\d{1,3}\s*/\s*\d{1,3}\s*")  # 장 글 줄 전체가 꼬리 쪽 번호 'n / 전체'(조각 45)
SECTION_NO = re.compile(r"^\s*(?:[-*+]\s+)?(\d{1,2})(?=\s)")  # 장 머리 작은 글의 절 번호(목차 `## 01 ...`에 있을 때만, 조각 45)
KIND = re.compile(r"\s*(?<!\{)\{([^{}]*)\}(?!\})\s*$")  # 조각 20-2: ## 줄 끝 장 유형 표시(convert.py와 같음)
KINDS = ("간지", "2단", "숫자", "일정")
PAIR = re.compile(r"^\*\*(.+?)\*\*\s*(.*)$")  # 숫자 · 일정 항목 '**값** 설명'
TWO_CHARS, PAIR_CHARS = 20, (8, 20)  # 2단 한 줄 · 숫자 값과 일정 시기 · 설명과 할 일
TABLE_ROWS, TABLE_COLS = 7, 5  # 머리 줄 포함


def _load_marks():
    """표지 낱말 함수는 글 뽑기 도구의 것을 경로로 불러 같이 쓴다(낱말 목록이 한 곳에만 있게)"""
    spec = importlib.util.spec_from_file_location("agent_dash_docs_extract", EXTRACT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.marks


marks = _load_marks()


def shown(path: str) -> bool:
    """발표 자료 만들기 결과 중 화면에 내는 것: 받을 문서 · 장 그림(연락판 · 측정표 · 장 글은 디자인 단계 안에서만)"""
    return path.endswith((".pptx", ".pdf", ".html")) or path.startswith("pages/")


def project_name(name) -> str | None:
    """프로젝트 이름 규칙. 맞으면 NFC로 바꾼 이름, 아니면 None(경로를 만들기 전에 늘 이것을 지난다)"""
    if not isinstance(name, str) or policy.LONE.search(name):
        return None
    name = unicodedata.normalize("NFC", name)
    return name if NAME.fullmatch(name) and name.isprintable() and len(name.encode()) <= NAME_BYTES else None


def box_name(name) -> str | None:
    """올리기 · 지우기가 받는 곳: 서식 보관함 또는 프로젝트"""
    return SHELF if name == SHELF else project_name(name)


def file_name(name, exts) -> str | None:
    """올린 파일 이름(조각 68): 거절하지 않고 못 쓰는 글자는 _로, 앞의 점 · _ · 빈칸은 떼고(_로 시작하는 글 파일은 자료로 안 읽음)
    길면 줄인다. 확장자는 소문자(리눅스 변환 도구의 '*.docx' 글롭이 대소문자를 가린다). 받지 않는 확장자 · 빈 이름이면 None"""
    if not isinstance(name, str):
        return None
    stem, _, ext = unicodedata.normalize("NFC", name).rpartition(".")
    ext = ext.lower()
    if ext not in exts:
        return None
    stem = "".join("_" if c in BAD_CHARS or not c.isprintable() else c for c in stem).lstrip(" ._")
    stem = stem.encode()[:255 - len(f".{ext}.txt")].decode(errors="ignore").rstrip(" .")
    return f"{stem}.{ext}" if stem else None


def pick(hits: list, cap: int = MARKS_CAP) -> list:
    """걸린 자리 cap개: 처음 보는 낱말 -> 처음 보는 (낱말, 부분) -> 나머지 차례로(앞쪽의 흔한 낱말에 뒤 낱말이 가리지 않게)"""
    words, places, rank = set(), set(), []
    for i, h in enumerate(hits):
        rank.append((0 if h["word"] not in words else 1 if (h["word"], h["part"]) not in places else 2, i))
        words.add(h["word"])
        places.add((h["word"], h["part"]))
    return [hits[i] for _, i in sorted(rank)[:cap]]


def counts(hits: list) -> dict:
    """낱말별 걸린 자리 수(부분마다 낱말당 extract.PER_PART곳까지 센 것)"""
    out = {}
    for h in hits:
        out[h["word"]] = out.get(h["word"], 0) + 1
    return out


def text_marks(part: str, text: str) -> list:
    """목차 · 초안의 표지 낱말: 줄마다 보고(자리 = 파일:줄), 줄을 넘어 갈라진 것은 파일 단위로"""
    hits = [h for i, line in enumerate(text.splitlines(), 1) for h in marks(line, f"{part}:{i}")]
    return pick(hits or marks(text, part))


# 프로젝트 두 자리 ---------------------------------------------------------------------
class Project:
    """작업 폴더(work: Claude가 닿는 곳)와 보관 폴더(keep: 서버만 쓰는 곳). 이름은 project_name을 지난 것만"""

    def __init__(self, root, store, name: str):
        self.name, self.work, self.keep = name, Path(root) / name, Path(store) / name

    def load(self) -> dict | None:
        """project.json. 없거나 깨졌으면 None"""
        try:
            doc = loads((self.keep / "project.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        ok = isinstance(doc, dict) and isinstance(doc.get("files"), list) and all(
            isinstance(f, dict) and isinstance(f.get("name"), str) and f.get("kind") in EXTS for f in doc["files"])
        return doc if ok else None

    def save(self, doc: dict) -> None:
        tmp = self.keep / "project.json.tmp"
        tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        os.replace(tmp, self.keep / "project.json")

    def make(self) -> None:
        """없는 폴더를 700으로(projects/부터: 올린 파일에서 나온 글도 다른 사용자가 읽지 못하게)"""
        for d in (self.work.parent.parent, self.work.parent, self.work, self.work / "text",
                  self.keep, self.keep / "input", self.keep / "template"):
            d.mkdir(mode=0o700, exist_ok=True)


def drafts(work: Path) -> list:
    """비지 않은 초안 draft/NN_<절>.md를 이름 순으로(빈 파일 = 목차에서 뺀 절)"""
    return [p for p in sorted((work / "draft").glob("[0-9][0-9]_*.md"))
            if p.is_file() and p.read_text(encoding="utf-8", errors="replace").strip()]


# 사용자요청.txt에서 원문 근거가 아닌 줄: 블록 머리(시각 · 실행 id · 번호)와 수만 적는 줄
NOTE_LINE = re.compile(r"^(## .* \(\d\d-\d\d \d\d:\d\d\)|\((지운 줄|말만 지운 줄|옮긴 줄) \d+개\)|\(빈 줄만 바뀜\)|\(잘림\))$")


def source_text(path: Path) -> str:
    """원문으로 볼 글: text/의 파일 글, 사용자요청.txt는 사람이 친 줄만(NOTE_LINE을 뺌)"""
    text = path.read_text(encoding="utf-8", errors="replace")
    return "\n".join(x for x in text.splitlines() if not NOTE_LINE.match(x)) if path.name == REQ else text


def corpus(work: Path) -> str:
    """원문 모음: text/*.txt(뽑은 글 + 사람이 친 요청 · 의견 · 고친 말)만. Claude가 쓴 목차 · 초안 · 검수 답은 넣지 않는다"""
    return "\n".join(source_text(p) for p in sorted((work / "text").glob("*.txt")) if p.is_file())


def _req_read(work: Path) -> str:
    """사용자요청.txt 글. 아직 없으면 옛 _요청 · _의견 파일을 첫 블록으로(쓸 때 옛 파일을 지움)"""
    path = work / "text" / REQ
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    if not text:
        old = "\n".join(x.read_text(encoding="utf-8", errors="replace").strip()
                        for x in (work / "text" / "_요청.txt", work / "text" / "_의견.txt") if x.is_file()).strip()
        if old:
            text = f"## 앞 요청 · 의견(옛 파일) ({time.strftime('%m-%d %H:%M')})\n{old}\n\n"
    return text


def _req_write(work: Path, text: str) -> None:
    path = work / "text" / REQ
    tmp = path.with_name(REQ + ".tmp")
    tmp.write_bytes(text.encode("utf-8", "replace"))
    os.replace(tmp, path)
    for name in ("_요청.txt", "_의견.txt"):
        (work / "text" / name).unlink(missing_ok=True)


def _block(head: str, body: str) -> str:
    raw = body.strip().encode("utf-8")
    body = raw[:NOTE_MAX].decode("utf-8", "ignore") + ("\n(잘림)" if len(raw) > NOTE_MAX else "")
    return f"## {head} ({time.strftime('%m-%d %H:%M')})\n{body}\n\n"


def add_note(work: Path, head: str, body: str, key: str | None = None) -> None:
    """text/사용자요청.txt에 블록 `## <머리> (<월-일 시:분>)` + 본문을 덧붙인다(부르는 쪽이 LOCK). key가 있으면 그 머리의 블록이
    이미 있을 때 넘긴다(마디가 다시 돌아도 한 번)"""
    text = _req_read(work)
    if key and re.search(rf"^## {re.escape(key)}[ (]", text, re.M):
        return
    _req_write(work, text + _block(head, body))


def set_note(work: Path, head: str, body: str | None) -> None:
    """직접 고침 블록: 그 머리의 블록을 제자리에서 바꿔 쓰고(없으면 덧붙임), body가 None이면 지운다(부르는 쪽이 LOCK)"""
    text = _req_read(work)
    block = "" if body is None else _block(head, body)
    text, n = re.subn(rf"^## {re.escape(head)} \(\d\d-\d\d \d\d:\d\d\)\n.*?(?=^## |\Z)", lambda _: block, text,
                      count=1, flags=re.M | re.S)
    _req_write(work, text if n else text + block)


def typed(old: str, new: str) -> list:
    """고친 한 줄에서 사람이 친 말: 새로 넣거나 바꾼 글자가 든 낱말, 낱말 한가운데 글자를 지운 낱말(12월 -> 1월)(빈칸으로 나눔)"""
    hit = set()
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op in ("replace", "insert"):
            hit.update(range(j1, j2))
        elif op == "delete" and 0 < j1 < len(new) and not new[j1 - 1].isspace() and not new[j1].isspace():
            hit.add(j1)
    return [m.group() for m in re.finditer(r"\S+", new) if hit.intersection(range(m.start(), m.end()))]


def words(text: str) -> list:
    """낱말: 빈칸으로 나눈 것 가운데 글자 · 숫자가 든 것(`-` · `##` 같은 표시는 뺌)"""
    return [w for w in re.findall(r"\S+", text) if re.search(r"\w", w)]


def added(old: str, new: str, also: str = "") -> str:
    """직접 고침 블록 본문: 사람이 친 것만(Claude 글이 원문 근거로 새지 않게). 처음 글(old) · 같은 판의 다른 파일
    Claude 글(also)에 이미 있는 낱말은 친 말로 치지 않는다. 새 줄은 낱말이 모두 새것이면 `+ 줄`, 고친 줄(비슷한 줄의 바뀜) · 있던
    말이 섞인 새 줄은 `~ 친 말 · 친 말`, 지운 줄 · 말만 지운 줄 · 있던 글로만 된 줄(옮긴 줄)은 수만. 빈 줄은 세지 않음"""
    old, new, also = (BR.sub(" ", s) for s in (old, new, also))  # 칸 안 줄바꿈은 낱말 사이(조각 89): 줄만 나눠도 Claude 글이 친 말이 되지 않게
    a, b = ([x.strip() for x in s.splitlines() if x.strip()] for s in (old, new))
    olds, news, known = set(a), set(b), set(words(old + "\n" + also))
    out, gone, cut, moved = [], 0, 0, 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        moved += sum(y in olds for y in b[j1:j2])
        left = [x for x in a[i1:i2] if x not in news]
        for y in (y for y in b[j1:j2] if y not in olds):
            if y.startswith("- 답: "):  # 추가 요청의 답(조각 65): 물음에 있던 낱말로 답해도 사람 말
                out.append(f"+ {y}")
                continue
            x = next((x for x in left if difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= .5), None)
            if x is None:
                fresh = [w for w in words(y) if w not in known]
                if fresh == words(y):
                    out.append(f"+ {y}")
                elif fresh:
                    out.append("~ " + " · ".join(fresh))
                else:
                    moved += 1
                continue
            left.remove(x)
            hit = [w for w in typed(x, y) if re.search(r"\w", w)]
            fresh = [w for w in hit if w not in known]
            if fresh:
                out.append("~ " + " · ".join(fresh))
            elif hit:
                moved += 1
            else:
                cut += 1
        gone += len(left)
    tail = [f"({k} {v}개)" for k, v in (("지운 줄", gone), ("말만 지운 줄", cut), ("옮긴 줄", moved)) if v]
    return "\n".join(out + tail) or "(빈 줄만 바뀜)"


def drafts_sha(work: Path, toc: bool = True) -> str:
    """초안 파일들(draft/NN_*.md, 빈 파일 포함) · 목차(표지 제목 · 부제 · 절 이름, 조각 77)의 다이제스트: 산출물을 만든 글과 지금 글이
    같은가(조각 41 hold)"""
    h = hashlib.sha256()
    for path in [*([work / "toc.md"] if toc else []), *sorted((work / "draft").glob("[0-9][0-9]_*.md"))]:
        if path.is_file():
            h.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def stale(work: Path, built: str) -> bool:
    """산출물을 만든 글(built)과 지금 글이 다른가. 목차를 세지 않던 때(조각 77 전)에 만든 것은 초안만
    견주므로, 사람이 고친 목차는 부르는 쪽이 edited로 더 본다"""
    return built not in (drafts_sha(work), drafts_sha(work, toc=False))


def prepare(p: Project, run_id: str, request: str) -> dict:
    """실행의 시작 준비(다시 돌아도 한 번만): 앞 실행의 산출물을 old/<앞 실행 id>/로 옮기고 실행 id를 적고, 요청을
    사용자요청.txt에 블록으로 덧붙인다(조각 41).
    project.json 내용을 돌려준다. 프로젝트가 없으면 ValueError"""
    with LOCK:
        doc = p.load()
        if doc is None or not p.work.is_dir():
            raise ValueError("프로젝트가 없습니다(공공문서 칸에서 자료를 먼저 올리세요)")
        if doc.get("run") != run_id:
            old = p.keep / "old" / (doc.get("run") if isinstance(doc.get("run"), str) else "first")
            for rel in OUTPUTS:
                src = p.work / rel
                if src.exists():
                    (old / rel).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    if (old / rel).exists():  # 옮기다 멈춘 뒤 다시 돈 때: 앞에 옮긴 것을 둔다
                        shutil.rmtree(src) if src.is_dir() else src.unlink()
                    else:
                        shutil.move(str(src), str(old / rel))
            doc["run"] = run_id
            p.save(doc)
        head = f"요청 · 작업 {run_id[:8]}"
        add_note(p.work, head, request.strip() or "(요청 없음: 올린 자료만)", key=head)
        return doc


# 버전(조각 71): 디자인 승인 칸에 올라온 결과마다 그때의 글 · 디자인 코드 · 상태. 만든 파일은 작업 결과에 있어 이름만
KEPT = ("files", "summary", "verdict", "deck", "built", "qa_marks", "feedback", "ver")
EDITS = "deck/edits.json"  # 사람이 디자인 칸에서 고친 장 글(조각 85, 꼴은 deck_text.py): 그 버전의 덱 자리로 적혀 있고, 다시 만들면 새 덱의 자리로 옮긴다
DROP = re.compile(r"#\s*고침 뺌:(.*)")  # tools/docs/deck.py와 같은 꼴
NEXT = "deck/edits.next.json"  # 디자인이 도는 동안의 새 상태(검사 단계가 EDITS로)
KEEP_FILES = ("summary.md", "toc.md", "deck/build.py", EDITS, f"text/{REQ}")


def points(s: dict | None) -> str:
    """검사 요약에서 남은 것만 불릿으로. 화면은 만든 파일이 없을 때만 까닭으로 보인다"""
    s = s or {}
    lines = [*(s.get("reasons") or []), *([f"남은 [확인 필요] {s['todo']}곳"] if s.get("todo") else []), *(s.get("warnings") or [])]
    return "\n".join(f"- {x}" for x in dict.fromkeys(lines))


def version_ids(p: Project, rid: str) -> list:
    home = p.keep / "versions" / rid
    return sorted(int(d.name) for d in (home.iterdir() if home.is_dir() else ()) if d.name.isdigit())


def read_version(p: Project, rid: str, v: int) -> dict | None:
    try:
        return loads((p.keep / "versions" / rid / str(v) / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def keep_version(p: Project, rid: str, v: int, state: dict) -> None:
    """버전 v를 한 번만 적는다(승인 마디는 답이 올 때 다시 돌므로 있으면 둔다). 다 적은 뒤 이름을 바꿔 반쪽이 남지 않게"""
    d = p.keep / "versions" / rid / str(v)
    if d.is_dir():
        return
    tmp = d.with_name(f"{v}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(mode=0o700, parents=True)
    with LOCK:
        # 빈 초안(목차에서 뺀 절)도: built 다이제스트가 빈 파일까지 센다
        for rel in (*KEEP_FILES, *(f"draft/{f.name}" for f in (p.work / "draft").glob("[0-9][0-9]_*.md"))):
            if (p.work / rel).is_file():
                (tmp / rel).parent.mkdir(exist_ok=True)
                shutil.copyfile(p.work / rel, tmp / rel)
    doc = {k: state.get(k) for k in KEPT} | {"ver": v}
    (tmp / "version.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d)


def read_edits(folder: Path, rel: str = EDITS) -> dict:
    """작업 폴더나 버전 폴더의 고친 장 글(deck_text.py의 상태)"""
    path = folder / rel
    return loads(path.read_text(encoding="utf-8")) if path.is_file() else {"base": [], "edits": [], "lost": []}


def edit_rows(folder: Path) -> str:
    """디자인 프롬프트에 넣을 고친 글(JSON 줄, 빠졌던 것도). 길면 앞의 것부터 뺀다"""
    st = read_edits(folder)
    rows = [json.dumps([e["id"], e["s"], e["where"], [x for x in e["olds"] if x != e["to"]], e["new"]], ensure_ascii=False) for e in st["edits"] + st["lost"]]
    while sum(map(len, rows)) > 20_000 and len(rows) > 1:
        rows.pop(0)
    return "\n".join(rows)


def lost_rows(state: dict) -> list:
    """다시 만들며 빠진 고친 글(읽을 글)"""
    return [f"{e['s']}장 {e['where']} '{e['olds'][0]}' -> '{e['new']}'" for e in state["lost"]]


def put_edits(folder: Path, rid: str, state: dict) -> None:
    """고친 글과, 검사 근거(사용자요청.txt)의 그 블록을 같이 적는다. 근거는 마지막 글만(거둔 숫자가 남지 않게). 빠졌다고 본 글도: 옆 글만 바뀌고 덱에는 있을 수 있다"""
    put_file(folder / EDITS, json.dumps(state, ensure_ascii=False))
    lines = [t for e in state["edits"] + state["lost"] for t in added(e["olds"][0], e["new"]).split("\n") if t[:2] in ("+ ", "~ ")]
    (folder / "text").mkdir(mode=0o700, exist_ok=True)
    set_note(folder, f"장 글 직접 고침 · 작업 {rid[:8]}", "\n".join(lines) or None)


def take_edits(folder: Path, rid: str) -> None:
    """디자인이 끝난 덱의 고친 글 상태(NEXT)로 바꾼다. 디자인이 도는 동안은 옛 상태 그대로: 만들 때마다 처음부터 옮기고, 이어 하기의 프롬프트도 같게"""
    path, state = folder / NEXT, read_edits(folder, NEXT)
    if path.is_file():
        put_edits(folder, rid, state)
        path.unlink()


def keep_drops(build: Path, before: list) -> None:
    """앞 판(before)에 있던 `# 고침 뺌: <id>` 줄이 지금 build.py에 없으면 다시 붙인다: 보고 고치거나 앞 판으로 되돌리며 빠지면 거둔 글이 되살아난다"""
    now = build.read_text(encoding="utf-8", errors="replace")
    ids = {x for p in before if p.is_file() for t in DROP.findall(p.read_text(encoding="utf-8", errors="replace")) for x in re.findall(r"[0-9a-f]{6}", t)}
    gone = sorted(ids - {x for t in DROP.findall(now) for x in re.findall(r"[0-9a-f]{6}", t)})
    if gone:
        put_file(build, f"{now.rstrip()}\n# 고침 뺌: {' '.join(gone)}\n")


def put_file(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def slide_boxes(path: str, blank: list) -> list | None:
    """만든 pptx의 글상자(deck_text.boxes). 못 읽으면 None. 자리는 글 뽑기와 같이 쓴다(없으면 Busy)"""
    if not EXTRACT_SLOTS.acquire(timeout=20):
        raise Busy
    try:
        got = subprocess.run([sys.executable, "-s", str(DECK_TEXT), path, *blank], stdin=subprocess.DEVNULL,
                             capture_output=True, env=child_env(), timeout=EXTRACT_S)
        out = loads(got.stdout) if got.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        EXTRACT_SLOTS.release()
    return out["slides"] if isinstance(out, dict) and isinstance(out.get("slides"), list) else None


def load_version(p: Project, rid: str, v: int) -> dict | None:
    """버전 v의 글 · 코드를 작업 폴더로 되돌리고 상태(KEPT)를 준다. 그 뒤 더 생긴 초안은 지운다. 없으면 None(아무것도 안 바꿈)"""
    d, doc = p.keep / "versions" / rid / str(v), read_version(p, rid, v)
    if doc is None:
        return None
    with LOCK:
        for f in (p.work / "draft").glob("[0-9][0-9]_*.md"):
            f.unlink()
        (p.work / EDITS).unlink(missing_ok=True)
        for f in sorted(x for x in d.rglob("*") if x.is_file() and x.name != "version.json"):
            dst = p.work / f.relative_to(d)
            dst.parent.mkdir(mode=0o700, exist_ok=True)
            shutil.copyfile(f, dst)
    return {k: doc.get(k) for k in KEPT}  # 그때 없던 값도 비워서 준다(뒤에 쌓인 의견이 상태에 남지 않게)


def edited(p: Project, rid: str, ver: str) -> bool:
    """이 승인 대기에서 사람이 고친 것이 남아 있는가(판 ver의 처음 글 `edits/<실행>/<n>-<ver>/`과 지금 파일이 다름, Docs.edit이 만듦)"""
    home = p.keep / "edits" / rid
    keeps = [d for d in (home.iterdir() if home.is_dir() else ()) if ver and d.name.partition("-")[2] == ver]
    return any(f.read_bytes() != (p.work / f.relative_to(d)).read_bytes()
               for d in keeps for f in d.rglob("*") if f.is_file() and (p.work / f.relative_to(d)).is_file())


def set_session(p: Project, sid: str | None) -> None:
    """프로젝트 세션 id를 project.json에 되적는다(다음 실행이 이어 씀)"""
    with LOCK:
        doc = p.load()
        if doc is not None and doc.get("session") != sid:
            p.save(doc | {"session": sid})


# 글 검사 ---------------------------------------------------------------------------
def norm(text: str) -> str:
    """원문과 초안을 같은 꼴로: NFKC -> 숫자 안 천 단위 쉼표 지움 -> 날짜 네 꼴은 20261210, 연월 두 꼴은 202612(연도는 19 · 20으로 시작)"""
    t = COMMA.sub("", unicodedata.normalize("NFKC", text))
    t = DATE.sub(lambda m: f" {m[1]}{int(m[2]):02d}{int(m[3]):02d} ", t)
    return MONTH.sub(lambda m: f" {m[1]}{int(m[2]):02d} ", t)


def numbers(text: str) -> set:
    """글의 숫자 낱말 집합(긴 숫자의 일부는 같은 숫자가 아니다: 2012 속 12)"""
    return set(NUM.findall(norm(text)))


def check_drafts(work: Path, slides: bool, budget: bool = True) -> dict:
    """초안 글 검사. 걸린 것은 {"file", "line", "item"}. 막는 것: banned · placeholders · slides · filler ·
    pair(발표 자료 글머리 한 줄에 굵은 이름표 둘) / 검수가 가르는 것:
    numbers · modifiers / 표시만: todo · memo(발표 자료의 > 줄: 장에 들어가지 않음, 조각 77) / 승인 상자 경고: marks. budget 거짓: 장 유형 · 글자 예산(slides)을 보지 않는다
    (발표 자료를 디자인 단계가 코드로 짜는 길, 조각 27: 초안은 내용만)"""
    slides_budget = slides and budget
    src = corpus(work)
    have, src_n = numbers(src), unicodedata.normalize("NFKC", src)
    out = {k: [] for k in ("banned", "placeholders", "slides", "filler", "numbers", "modifiers", "todo", "marks", "memo", "pair")}
    out["files"] = []
    for path in drafts(work):
        name, text = path.name, path.read_text(encoding="utf-8", errors="replace")
        out["files"].append(name)
        out["marks"] += text_marks(f"draft/{name}", text)
        section, bullets, head, kind, body = 0, 0, "", None, []  # 지금 장(## 줄) · 글머리 수 · 장 제목(번호 · 표시 뺌) · 유형 · 줄들

        def add(kind: str, line: int, item: str) -> None:
            out[kind].append({"file": name, "line": line, "item": item})

        def close() -> None:
            """장 하나의 유형 꼴 · 상한(조각 20-1 글머리 5개, 20-2 유형별)"""
            if not (slides_budget and section):
                return
            texts = [(i, s) for i, s in body if s and not s.startswith(("#", "|", ">"))]  # 장에 보이는 글 줄
            items = [(i, BULLET.sub("", s)) for i, s in texts if BULLET.match(s)]
            tables = []  # [[(줄 번호, 칸들)]]
            for n, (i, s) in enumerate(body):
                if s.startswith("|"):
                    if not (n and body[n - 1][1].startswith("|")):
                        tables.append([])
                    if not re.fullmatch(r"[\s|:-]+", s):
                        tables[-1].append((i, [c.strip().replace("**", "") for c in s.strip("|").split("|")]))
            for rows in (t for t in tables if t):
                cols = max(len(c) for _, c in rows)
                if cols > TABLE_COLS:
                    add("slides", rows[0][0], f"표: {cols}열({TABLE_COLS}열까지)")
                if len(rows) > TABLE_ROWS:
                    add("slides", rows[0][0], f"표: {len(rows)}줄({TABLE_ROWS}줄까지)")
                cap = 30 if cols <= 3 else 15
                for i, cells in rows:
                    if max(map(len, cells)) > cap:
                        add("slides", i, f"표 칸 {max(map(len, cells))}자({cols}열 표는 {cap}자까지)")
            if kind == "간지":
                if len(texts) > 1:
                    add("slides", section, f"간지: 글 {len(texts)}줄(1줄까지)")
                if tables:
                    add("slides", section, f"간지: 표 {len(tables)}개(표는 넣지 않음)")
                return
            if kind is None and len(tables) == 1 and len(texts) <= 1:
                return  # 표 장: 글 한 줄은 줄글이 아님
            for i, s in texts:
                if not BULLET.match(s):
                    add("slides", i, "줄글 문단(글머리 · 표로 씀)")
            if kind is None and bullets > SLIDE_BULLETS:
                add("slides", section, f"글머리 {bullets}개({SLIDE_BULLETS}개까지)")
            elif kind == "2단":
                heads = [n for n, (_, s) in enumerate(body) if s.startswith("### ")]
                if len(heads) != 2:
                    add("slides", section, f"2단: ### {len(heads)}개(2개여야)")
                for a, b in zip(heads, [*heads[1:], len(body)]):
                    n = sum(1 for _, s in body[a + 1:b] if BULLET.match(s))
                    if not 1 <= n <= 4:
                        add("slides", body[a][0], f"2단: '{body[a][1][4:].strip()}' 글머리 {n}개(1 ~ 4개)")
            elif kind in ("숫자", "일정"):
                lo, hi, a, b = (2, 4, "값", "설명") if kind == "숫자" else (3, 6, "시기", "할 일")
                if not lo <= len(items) <= hi:
                    add("slides", section, f"{kind}: 항목 {len(items)}개({lo} ~ {hi}개)")
                for i, item in items:
                    m = PAIR.match(item)
                    if m is None:
                        add("slides", i, f"{kind}: '- **{a}** {b}' 꼴이 아님")
                        continue
                    for label, value, cap in ((a, m[1], PAIR_CHARS[0]), (b, m[2].strip(), PAIR_CHARS[1])):
                        if len(value) > cap:
                            add("slides", i, f"{kind} {label} {len(value)}자({cap}자까지)")

        for i, line in enumerate(text.splitlines(), 1):
            for word in BANNED:
                if word in line:
                    add("banned", i, word)
            for m in PLACE.finditer(line):
                add("placeholders", i, m[0])
            for m in TODO.finditer(line):
                add("todo", i, m[0])
            mark = KIND.search(line) if line.startswith("## ") else None
            shown = line[:mark.start()] if mark else line  # 유형 표시는 장에 안 보이고 근거 숫자도 아님
            bare = HEAD_NO.sub(" ", RANK.sub(" ", norm(TODO.sub(" ", shown))))
            for num in NUM.findall(bare):
                if num not in have:
                    add("numbers", i, num)
            for word in MODIFIERS:
                if word in line and word not in src_n:
                    add("modifiers", i, word)
            s, note = line.strip(), slides and bool(re.match(r">(?:\s|$)", line))  # 발표 메모 줄은 장에 안 보인다
            if note:
                add("memo", i, s.lstrip("> ")[:60])
            if slides and TWO_LABELS.match(line):  # '- **위험** 복구 불가 · **소요 시간** 3시간': 디자인이 한 띠에 두 주제를 섞음
                add("pair", i, s[:60])
            for word in () if note else FILLER:
                if word in line:
                    add("filler", i, word)
            if line.startswith("## "):
                close()
                section, bullets, body = i, 0, []
                head, kind = re.sub(r"^#+\s*", "", HEAD_NO.sub("", shown)).strip(), mark and mark[1].strip()
                if slides_budget and kind and kind not in KINDS:
                    add("slides", i, f"모르는 유형 표시 {{{kind}}}")
                if kind not in KINDS:
                    kind = None
            else:
                body.append((i, s))
            if BULLET.match(line):
                bare_head = head.replace(" ", "")
                if not bullets and len(bare_head) >= 2 and BULLET.sub("", line).replace("**", "").replace(" ", "").startswith(bare_head):
                    add("filler", i, f"제목 되풀이: {head}")
                bullets += 1
            n = len(BULLET.sub("", shown).strip())
            cap = TWO_CHARS if kind == "2단" and not line.startswith("## ") else SLIDE_CHARS
            if slides_budget and not s.startswith(("|", ">")) and n > cap:
                add("slides", i, f"한 줄 {n}자({'2단 ' if cap == TWO_CHARS else ''}{cap}자까지)")
        close()
    out["slides"].sort(key=lambda x: (x["file"], x["line"]))
    return out


def check_deck(work: Path) -> dict:
    """장에 들어간 글(deck/text.md, 조각 27 디자인 단계가 만든 장) 검사: 금칙어 · 자리표시 · 부연 설명(발표 메모 > 줄 빼고)은
    막고, 원문에 없는 숫자 · 수식어는 검수 후보로. 걸린 것은 check_drafts와 같은 꼴(file "deck/text.md")"""
    out = {k: [] for k in ("banned", "placeholders", "filler", "numbers", "modifiers")}
    path = work / "deck" / "text.md"
    if not path.is_file():
        return out
    src = corpus(work)
    have, src_n = numbers(src), unicodedata.normalize("NFKC", src)
    toc = work / "toc.md"
    sections = set(re.findall(r"(?m)^##\s+(\d{1,2})(?=\s)", toc.read_text(encoding="utf-8", errors="replace"))) \
        if toc.is_file() else set()
    state = read_edits(work)
    typed = "\n".join(e["new"] for e in state["edits"] + state["lost"])  # 사람이 장에서 직접 친 말은 막지 않는다(조각 85)
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.startswith("## ") or PAGE_NO.fullmatch(line):  # 장 번호 줄(도구가 씀) · 꼬리 쪽 번호
            continue
        m = SECTION_NO.match(line)
        if m and m[1] in sections:
            line = line[m.end():]

        def add(kind: str, item: str) -> None:
            out[kind].append({"file": "deck/text.md", "line": i, "item": item})
        for word in BANNED:
            if word in line and word not in typed:
                add("banned", word)
        for m in PLACE.finditer(line):
            add("placeholders", m[0])
        if not line.lstrip().startswith(">"):
            for word in FILLER:
                if word in line and word not in typed:
                    add("filler", word)
        for num in [] if LABEL.fullmatch(line) else NUM.findall(HEAD_NO.sub(" ", norm(TODO.sub(" ", line)))):
            if num not in have:
                add("numbers", num)
        for word in MODIFIERS:
            if word in line and word not in src_n:
                add("modifiers", word)
    return out


# 검수 판정 ---------------------------------------------------------------------------
def parse_verdict(answer: str) -> dict | None:
    """검수 답 해석: 첫 줄 '판정: 통과' 또는 '판정: 실패', 그 뒤가 JSON 객체(missing · sources · unsupported · reasons).
    모양이 다르면 None(판정 형식 오류)"""
    head, _, rest = answer.strip().partition("\n")
    if head.strip() not in ("판정: 통과", "판정: 실패"):
        return None
    try:
        v = loads(rest)
    except ValueError:
        return None
    if not isinstance(v, dict) or set(v) - {"missing", "sources", "unsupported", "reasons"}:
        return None
    out = {"pass": head.strip() == "판정: 통과"} | {k: v.get(k, []) for k in ("missing", "sources", "unsupported", "reasons")}
    texts = all(isinstance(out[k], list) and all(isinstance(x, str) for x in out[k])
                for k in ("missing", "unsupported", "reasons"))
    sources = isinstance(out["sources"], list) and all(
        isinstance(s, dict) and set(s) == {"item", "file", "quote"} and all(isinstance(x, str) for x in s.values())
        for s in out["sources"])
    return out if texts and sources and len(out["reasons"]) <= 10 else None


def quote_ok(work: Path, source: dict) -> bool:
    """검수가 댄 근거 인용이 원문에 실제로 있는가: text/<file>이 있고 빈칸을 지운 quote(10자 이상)가 빈칸을 지운 그 글에 있다"""
    quote = "".join(source["quote"].split())
    if len(quote) < 10 or jobs.path_parts(source["file"]) != [source["file"]]:
        return False
    try:
        path = work / "text" / source["file"]
        return path.is_file() and quote in "".join(source_text(path).split())
    except (OSError, ValueError):
        return False


def judge(answer: str, work: Path, items: list) -> dict:
    """검수 답 + 검사의 근거 없음 항목(items) -> 판정. 통과 = 첫 줄 통과 · missing 빔 · unsupported 빔 · 남은 근거 없음 없음"""
    v = parse_verdict(answer)
    if v is None:
        return {"pass": False, "reason": "판정 형식 오류", "verdict": None, "confirmed": [], "left": list(items)}
    confirmed = [s for s in v["sources"] if quote_ok(work, s)]
    left = [i for i in items if i not in {s["item"] for s in confirmed}]
    ok = v["pass"] and not v["missing"] and not v["unsupported"] and not left
    reason = "" if ok else "판정과 근거 확인이 맞지 않음" if v["pass"] else "검수 실패"
    return {"pass": ok, "reason": reason, "verdict": v, "confirmed": confirmed, "left": left}


# 올리기 · 목록 · 지우기 · 보기 ---------------------------------------------------------
class Busy(Exception):
    """동시 글 뽑기 수(EXTRACT_SLOTS)가 찼다"""


def capture(argv: list, secs: int) -> bytes | None:
    """자식 프로세스 1번의 출력. 못 띄움 · 시간 넘김 · 0 아닌 종료 · 출력 상한(EXTRACT_OUT) 넘김은 None"""
    try:
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=child_env()) as proc:
            timer = threading.Timer(secs, proc.kill)
            timer.start()
            try:
                data = proc.stdout.read(EXTRACT_OUT + 1)
                if len(data) > EXTRACT_OUT:
                    proc.kill()
                code = proc.wait()
            finally:
                timer.cancel()
    except OSError:
        return None
    return data if code == 0 and len(data) <= EXTRACT_OUT else None


def poppler(tool: str, *args: str) -> bytes | None:
    """올린 PDF에 poppler 도구 1번(메모리 상한은 prlimit). 도구가 없으면(PC) None"""
    exe, guard = shutil.which(tool), shutil.which("prlimit")
    if exe is None:
        return None
    with PDF_SLOTS:
        return capture([*([guard, f"--as={EXTRACT_MEM}"] if guard else []), exe, *args], PDF_S)


def cites(path: str, note: str) -> list:
    """목차 근거 줄의 괄호 글이 가리키는 자리(조각 106, cite.py). 못 찾으면 빈 목록"""
    xml, out, ends = poppler("pdftotext", "-bbox-layout", path, "-"), [], {}
    for r in cite.find(xml.decode("utf-8", "replace"), note) if xml else []:
        n = r["page"]  # 빈 바닥은 뺀다
        if n not in ends:
            ends[n] = cite.ink_end(poppler("pdftoppm", "-gray", "-singlefile", "-f", str(n), "-l", str(n), "-r", "36", path) or b"")
        r["bottom"] = round(min(r["bottom"], max(ends[n] + cite.LEAD, r["top"] + cite.LEAST)), 4)
        out.append(r)
    return out


def page_png(path: str, n: int) -> bytes | None:
    """PDF 한 쪽 그림(png). 없는 쪽은 None"""
    return poppler("pdftoppm", "-png", "-singlefile", "-f", str(n), "-l", str(n), "-scale-to-x", str(PDF_WIDTH), "-scale-to-y", "-1", path) or None


def extract(path: Path, ext: str) -> dict | None:
    """글 뽑기 자식 프로세스 1번 -> {"text", "marks"(전부)}. 시간 넘김 · 0 아닌 종료 · 출력 형식 오류 · 출력 상한 넘김은 None.
    출력은 상한까지만 읽고 넘으면 자식을 끈다(상황판이 출력 전체를 메모리에 들지 않게). 자리가 없으면 Busy"""
    if not EXTRACT_SLOTS.acquire(blocking=False):
        raise Busy
    try:
        data = capture([sys.executable, "-I", str(EXTRACT), str(path), ext, str(EXTRACT_MEM)], EXTRACT_S)
        out = None if data is None else loads(data)
    except ValueError:
        return None
    finally:
        EXTRACT_SLOTS.release()
    ok = (isinstance(out, dict) and isinstance(out.get("text"), str) and isinstance(out.get("marks"), list)
          and all(isinstance(m, dict) and set(m) == {"word", "part", "around"}
                  and all(isinstance(x, str) for x in m.values()) for m in out["marks"]))
    if not ok:
        return None
    return {"text": out["text"], "marks": [{k: policy.clean(m[k], 200) for k in ("word", "part", "around")}
                                           for m in out["marks"]]}


GRADE_NAME = {"public": "공개", "internal": "내부"}


def conditions(inp: dict) -> str:
    """목차 · 초안 프롬프트의 조건 절(조각 14): 입력에 있는 칸만. 목적 일반은 적지 않는다. RFP는 조각 17 전 실행에만 있다(지금은 자료에서 알아봄).
    조건 칸이 생기기 전의 실행(입력에 칸 없음)은 빈 글"""
    parts = [f"목적 {inp['purpose']}"] if inp.get("purpose") not in (None, "일반") else []
    parts += ["RFP 있음"] if inp.get("rfp") else []
    if inp.get("mode"):
        parts.append(f"작업 방식 {inp['mode']}" + ("(올린 서식의 구성 · 순서를 따른다)" if inp["mode"] == "기존 서식 편집" else ""))
    parts += [f"보안 등급 {GRADE_NAME[inp['grade']]}"] if inp.get("grade") else []
    if inp.get("max_pages"):  # 조각 22-1: 적은 장 · 쪽 수로 쓰게(0 = 무관). 검사 단계는 넘치면 막는다
        parts.append(f"분량 {inp['max_pages']}장(이 장 수로 쓴다)" if inp.get("slides") else f"분량 {inp['max_pages']}쪽(이 쪽 수에 맞춘다)")
    return f"\n조건: {' · '.join(parts)}" if parts else ""


def grade_problem(p: Project, grades, grade) -> str | None:
    """조건의 보안 등급(조각 14): 지금 설정(config docs_grades) 밖이거나 그보다 높은 등급 자료가 있으면 문구. 칸이 없으면(옛 실행) None"""
    if grade is None:
        return None
    if grade not in grades:
        return f"보안 등급({GRADE_NAME[grade]})은 지금 설정 밖입니다(config docs_grades)"
    over = [f["name"] for f in (p.load() or {"files": []})["files"]
            if f.get("grade") in GRADES and GRADES.index(f["grade"]) > GRADES.index(grade)]
    return f"보안 등급({GRADE_NAME[grade]})보다 높은 등급 자료: {', '.join(over)[:200]}. 등급을 바꾸거나 지우고 다시 시작하세요" if over else None


def out_of_grade(p: Project, grades) -> list:
    """project.json의 파일 중 지금 넣어도 되는 등급(config docs_grades) 밖인 것의 이름(올린 뒤 설정을 좁힌 때)"""
    return [f["name"] for f in (p.load() or {"files": []})["files"] if f.get("grade") not in grades]


class Docs:
    """공공문서 프로젝트 자료. 처리는 여기, public_docs_router.py는 HTTP로 바꾸기만"""

    def __init__(self, cfg: dict, runs: "flows.Runs"):
        self.root, self.store, self.runs = Path(cfg["docs_root"]), Path(cfg["docs_store"]), runs
        self.logos = [Path(cfg["docs_logo"]) / f"on-{x}.png" for x in ("dark", "light")]  # 표지 · 문서 머리에 넣을 로고(저장소 밖 var/logo, 조각 70)
        self.grades = list(cfg["docs_grades"])
        self.text_lock = threading.Lock()  # ponytail: 장 글 저장은 한 번에 하나(모든 프로젝트). 여럿이 같이 고치면 프로젝트마다
        runs.revert = lambda run, v: load_version(self._project(run), run.meta["id"], v)
        self.store.mkdir(mode=0o700, exist_ok=True)
        for part in self.store.glob(".*.part"):  # 올리는 도중 상황판이 죽어 남은 임시 파일
            with contextlib.suppress(OSError):
                part.unlink()

    def _project(self, run) -> Project:
        return Project(self.root, self.store, run.meta["input"].get("project") or "")

    def run_of(self, name: str):
        """이 프로젝트의 끝나지 않은 실행(프로젝트 잠금과 같은 뜻) 또는 None"""
        return next((r for r in list(self.runs.runs.values()) if r.meta["flow"] == FLOW
                     and r.meta["input"].get("project") == name and flows.open_run(r.meta)), None)

    def outputs(self, run) -> list:
        """화면에 보일 산출물(조각 22 결과 받기): 멈춰 있으면 지금 버전(조각 71)의 것, 도는 중 · 버전이 없으면 마지막 작업의 것"""
        if run.meta["status"] not in flows.ACTIVE:
            now = next((x for x in self.versions(run) if x["v"] == run.meta.get("version")), None)
            if now:
                return now["files"]
        keys = [k for k in run.meta["steps"] if k.startswith(("convert:", "deck:"))]
        return self._made(run, keys[-1]) if keys else []

    def versions(self, run) -> list:
        """이 실행의 버전 [{v: 바퀴 번호, note: 그 버전을 만든 요청 글, files}] 옛것 먼저(조각 71). 보관한 것 + 보관하기 전의
        것은 단계 기록에서(바퀴마다 마지막 작업, 아직 만드는 바퀴는 뺌). 만들지 못한 바퀴(files 빈)는 지금 버전일 때만"""
        p, rid = self._project(run), run.meta["id"]
        kept = {v: doc for v in version_ids(p, rid) if (doc := read_version(p, rid, v))}
        made, now = {}, 0
        for k in run.meta["steps"]:
            kind, r = k.split(":")[0], k.split(":")[1:2]
            if r and r[0].isdigit() and kind not in ("analyze",):
                now = max(now, int(r[0]))
                if kind in ("convert", "deck"):
                    made[int(r[0])] = k
        old = {v: k for v, k in made.items() if (v < min(kept) if kept else v < now or run.meta["node"] == "final_gate")}
        cur = run.meta.get("version") or (max(made, default=None) if run.meta["node"] == "final_gate" else None)
        out, last = [], []
        for v in sorted({*kept, *old}):
            files = kept[v].get("files") if v in kept else self._made(run, old[v])
            if not files and v != cur:
                continue
            said = (kept.get(v) or {}).get("feedback") or []
            out.append({"v": v, "note": said[-1] if out and said and said != last else "", "files": files or []})
            last = said
        return out

    def view_of(self, run) -> dict:
        """실행 상세에 더할 칸: files · versions · version(지금 버전) · reopen(완성 뒤 수정 요청을 받는가) · again(완성본을 더 고치는 중인가)"""
        vs = self.versions(run)
        return {"files": self.outputs(run), "versions": vs, "version": self._version(run, vs),
                "reopen": run.meta["status"] in ("done", "cancelled") and any(x["files"] for x in vs) and self._last(run)
                and (bool(version_ids(self._project(run), run.meta["id"])) or self._whole(run)),
                "again": bool(run.meta.get("finished")) and flows.open_run(run.meta)}

    @staticmethod
    def _whole(run) -> bool:
        """버전 보관 전에 끝난 실행: 작업 폴더가 마지막 버전 그대로인가(다음 바퀴를 만들다 취소했으면 아님)"""
        return run.meta["status"] == "done" or run.meta["node"] == "final_gate"

    def _version(self, run, vs: list) -> int | None:
        return run.meta["version"] if any(x["v"] == run.meta.get("version") for x in vs) else vs[-1]["v"] if vs else None

    def _last(self, run) -> bool:
        """작업 폴더가 이 실행의 것인가(같은 프로젝트로 나중에 시작한 실행이 없는가)"""
        p = self._project(run)
        return (p.load() or {}).get("run") == run.meta["id"] and self.run_of(p.name) in (None, run)

    def answer(self, run, action: str, feedback: str, version: int | None) -> tuple[int, str] | None:
        """승인 · 거부 · 이어 하기 + 버전 고르기 · 완성 뒤 수정 요청(조각 71). 검사 뒤 flows.resume으로"""
        m, ask, vs = run.meta, run.meta.get("ask") or {}, self.versions(run)
        now, ids = self._version(run, vs), version_ids(self._project(run), m["id"])
        again = m["status"] in ("done", "cancelled")
        if not again and (version is None or action == "continue" or m["node"] != "final_gate"):
            return self.runs.resume(run, action, feedback)
        if not again and version == now:  # 지금 버전 = 고르지 않은 것
            return self.runs.resume(run, action, feedback)
        version = now if version is None else version
        if not any(x["v"] == version for x in vs):
            return 409, "없는 버전입니다"
        if version not in ids and not (again and not ids and version == now and self._whole(run)):
            return 409, "버전 보관을 넣기 전에 만든 버전이라 보기와 받기만 됩니다"
        if not again:
            if isinstance(ask.get("hold"), str):
                return 409, HOLD
            return self.runs.resume(run, action, feedback, version=version)
        if action not in ("reject", "redesign") or (action == "redesign" and not m["input"].get("slides")):
            return 409, "승인 대기 중인 실행이 아닙니다"
        if not self._last(run):
            return 409, "같은 프로젝트로 나중에 시작한 작업이 있어 이 작업은 고칠 수 없습니다"
        hits = marks(feedback, "의견")
        if hits:
            return 422, f"의견에 표지 낱말({hits[0]['word']})이 있어 보내지 않았습니다. 고쳐서 다시 보내세요"
        return self.runs.resume(run, action, feedback, version=version, reopen=True)

    def _made(self, run, key: str) -> list:
        """그 단계의 변환(convert:) · 발표 자료 만들기(deck:, 조각 27) 작업이 끝났으면 산출물 [{job, path, size}], 아니면 []. 만들기는 받을 것(shown)만"""
        rec = run.meta["steps"][key]
        job = self.runs.jobs.jobs.get(rec.get("job")) if isinstance(rec, dict) else None
        got = flows.job_result(job) if job else None
        return [{"job": job.meta["id"], "path": f["path"], "size": f["size"]} for f in (got or {}).get("files") or []
                if key.startswith("convert:") or shown(f["path"])]

    def _views(self, p: Project) -> list:
        """보기 API로 볼 수 있는 파일(작업 폴더 기준 경로)"""
        out = []
        for pattern in VIEW:
            for path in sorted(p.work.glob(pattern)):
                rel = path.relative_to(p.work).as_posix()
                if path.is_file() and not path.is_symlink() and policy.glob_ok(rel, VIEW):
                    out.append(rel)
        return out[:VIEWS_CAP]

    def listing(self) -> dict:
        projects = []
        with contextlib.suppress(OSError):
            for d in sorted(self.store.iterdir()):
                p = Project(self.root, self.store, d.name)
                doc = p.load() if project_name(d.name) == d.name else None
                if doc is None:
                    continue
                run = self.run_of(d.name)
                projects.append({"name": d.name, "files": doc["files"], "views": self._views(p),
                                 "run": run and run.meta["id"], "status": run and run.meta["status"],
                                 "draft": doc["draft"] if isinstance(doc.get("draft"), dict) else None,  # 작성 중
                                 "ran": any(r.meta["flow"] == FLOW and r.meta["input"].get("project") == d.name
                                            for r in list(self.runs.runs.values()))})  # 실행 카드가 있는지(작성 중 지우기가 봄)
        return {"projects": projects, "grades": self.grades, "exts": {k: list(v) for k, v in EXTS.items()},
                "templates": [{"name": f["name"], "size": f["size"]} for f in self._shelf()], "upload_max_mib": jobs.UPLOAD_MAX >> 20,
                "logo": all(x.is_file() and not x.is_symlink() for x in self.logos)}  # 둘 다 있어야 작성창에 로고 스위치

    def _shelf(self) -> list:
        return (Project(self.root, self.store, SHELF).load() or {"files": []})["files"]

    def use_template(self, project: str, name: str) -> dict | tuple[int, str]:
        """작성창에서 고른 보관함 서식을 그 프로젝트의 서식으로 복사(조각 91). 같은 형식의 앞 서식과 앞서 복사한 것(shelf)은 바꾼다.
        이름이 비면 앞서 복사한 것만 뺀다('없음'인데 남은 파일이 쓰이지 않게: 만들기는 폴더의 서식을 그대로 쓴다)"""
        proj = project_name(project)
        if proj is None:
            return 400, NAME_RULE
        with LOCK:
            shelf, p = Project(self.root, self.store, SHELF), Project(self.root, self.store, proj)
            entry, doc = next((f for f in self._shelf() if f["name"] == name), None), p.load()
            if name and entry is None:
                return 404, "없는 서식입니다"
            if doc is None and (p.keep / "project.json").exists():
                return 409, "프로젝트 기록을 읽을 수 없습니다"
            if self.run_of(proj):
                return 409, "이 프로젝트에 끝나지 않은 실행이 있습니다"
            doc = doc or {"files": []}  # 자료 없이 요청 + 서식만으로도 시작
            ext = name.rsplit(".", 1)[-1]
            old = [f for f in doc["files"] if f["kind"] == "template" and (f.get("shelf") or name and f["name"].rsplit(".", 1)[-1].lower() == ext)]
            rest = [f for f in doc["files"] if f not in old]
            if any(f["name"] == name for f in rest):
                return 409, "서식과 같은 이름의 자료가 있습니다(자료를 지우거나 이름을 바꿔 올리세요)"
            entry = entry and entry | {"shelf": True}
            pairs = [(shelf.keep / "template" / name, p.keep / "template" / name),
                     (shelf.work / "text" / f"{name}.txt", p.work / "text" / f"{name}.txt")] if entry else []
            try:
                p.make()
                for src, dst in pairs:
                    tmp = dst.with_name(f".{uuid.uuid4().hex}.part")
                    shutil.copyfile(src, tmp)
                    os.replace(tmp, dst)
                p.save(doc | {"files": [*rest, *([entry] if entry else [])]})
            except OSError:
                for _, dst in pairs:
                    for part in [*dst.parent.glob(".*.part"), *([] if any(f["name"] == name for f in old) else [dst])]:
                        with contextlib.suppress(OSError):
                            part.unlink()  # 목록에 없는 서식이 남아 쓰이지 않게
                return 500, "파일을 쓰지 못했습니다"
            for f in old:
                if f["name"] != name:
                    for path in (p.keep / "template" / f["name"], p.work / "text" / f"{f['name']}.txt"):
                        with contextlib.suppress(OSError):
                            path.unlink()
        return entry or {}

    def _refuse(self, p: Project, name: str, kind: str) -> tuple[int, str] | None:
        """그 프로젝트 실행이 도는 중 · 같은 이름 · 같은 형식 서식이 이미 있음 · 기록이 깨짐 -> 409"""
        run = self.run_of(p.name)
        if run and run.meta["status"] in flows.ACTIVE:
            return 409, "이 프로젝트의 실행이 도는 중입니다(Claude가 읽는 동안에는 자료를 바꾸지 않음). 승인 대기 · 끝난 뒤 다시"
        doc = p.load()
        if doc is None and (p.keep / "project.json").exists():  # 빈 목록으로 덮지 않게
            return 409, "프로젝트 기록(project.json)을 읽지 못했습니다"
        files = (doc or {"files": []})["files"]
        if any(f["name"] == name for f in files):
            return 409, "같은 이름의 파일이 이미 있습니다(지운 뒤 다시 올리세요)"
        ext = name.rsplit(".", 1)[-1].lower()
        if kind == "template" and p.name != SHELF and any(f["kind"] == "template" and f["name"].rsplit(".", 1)[-1].lower() == ext for f in files):
            return 409, f"{ext} 서식이 이미 있습니다(형식마다 1개: 지운 뒤 다시 올리세요)"
        return None

    async def upload(self, project: str, name: str, kind: str, grade: str, confirm: bool, chunks) -> tuple[int, dict | str]:
        """본문을 받아 글을 뽑고 표지를 본 뒤 원본은 보관 폴더, 뽑은 글은 작업 폴더에. 차례는 docs/docs_flow.md 4 · 9절.
        등급 · 이름이 맞지 않으면 본문을 읽지 않고 거절한다"""
        proj = box_name(project) if kind == "template" else project_name(project)
        if proj is None:
            return 400, NAME_RULE
        if kind not in EXTS:
            return 400, "종류가 맞지 않습니다(source · template)"
        if grade not in self.grades:  # 대외비 · 빈 값 · 넣어도 되는 등급 밖(1차 경계)
            return 400, SECRET if grade == "secret" else (
                f"등급을 고르세요. 지금 넣어도 되는 등급: {' · '.join(GRADE_LABEL[g] for g in self.grades)}")
        name = file_name(name, EXTS[kind])
        if name is None:
            return 400, f"이 형식은 올릴 수 없습니다({' · '.join(EXTS[kind])}만)"
        ext = name.rsplit(".", 1)[1]
        p = Project(self.root, self.store, proj)
        problem = self._refuse(p, name, kind)
        if problem:
            return problem
        tmp, size, sha = self.store / f".{uuid.uuid4().hex}.part", 0, hashlib.sha256()
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > jobs.UPLOAD_MAX:
                        return 413, "요청 본문이 너무 큽니다"
                    sha.update(chunk)
                    await asyncio.to_thread(f.write, chunk)
            try:
                got = await asyncio.to_thread(extract, tmp, ext)
            except Busy:
                return 503, BUSY
            if got is None:
                return 400, NO_TEXT
            text = got["text"].encode("utf-8", "replace")
            if len(text) > TEXT_MAX:
                return 400, f"뽑은 글이 너무 큽니다({len(text) >> 10}KiB, 파일당 {TEXT_MAX >> 20}MiB까지)"
            shown, n = pick(got["marks"]), counts(got["marks"])
            if got["marks"] and not confirm:  # 보조 검사: 걸린 자리를 보이고 다시 확인받는다(기준은 사람이 고른 등급)
                cut = f", 아래는 {len(got['marks'])}곳 중 {len(shown)}곳" if len(shown) < len(got["marks"]) else ""
                words = " · ".join(f"{w} {k}곳" for w, k in n.items())
                return 409, {"msg": f"표지 낱말이 있습니다(낱말: {words}{cut}). 대외비 문서면 올리지 마세요",
                             "marks": shown, "mark_counts": n}
            entry = {"name": name, "kind": kind, "grade": grade, "size": size, "sha256": sha.hexdigest(),
                     "marks": shown, "mark_counts": n, "t": now_iso()}
            with LOCK:
                problem = self._refuse(p, name, kind)
                if problem:
                    return problem
                have = sum(x.stat().st_size for x in (p.work / "text").glob("*.txt") if x.is_file())
                if have + len(text) > TEXT_TOTAL:
                    return 400, f"프로젝트 원문 합계가 {TEXT_TOTAL >> 20}MiB를 넘습니다(안 쓰는 자료를 지우세요)"
                p.make()
                keep, out = p.keep / ("template" if kind == "template" else "input") / name, p.work / "text" / f"{name}.txt"
                try:  # 한 묶음: 뒤 단계가 실패하면 앞 단계(원본 · 뽑은 글)를 지운다(목록에 없는 파일이 남지 않게)
                    os.replace(tmp, keep)
                    out.write_bytes(text)
                    doc = p.load() or {"name": proj, "session": None, "run": None, "files": []}
                    p.save(doc | {"files": [*doc["files"], entry]})
                except OSError:
                    for path in (keep, out):
                        with contextlib.suppress(OSError):
                            path.unlink()
                    raise
        except OSError:
            return 500, "파일을 쓰지 못했습니다"
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return 201, entry

    def save_draft(self, project: str, draft: dict | None) -> tuple[int, str] | None:
        """작성 중: 작성창 값(요청 · 형태 · 등급 · 장 수, 형식은 public_docs_schema.DocDraft)을
        project.json draft에 + 적은 시각. 없는 프로젝트는 만든다(자료 없이도 목록 · 이름 제안에 보임). None이면 지움(실행 시작 · 목록에서 지움)"""
        proj = project_name(project)
        if proj is None:
            return 400, NAME_RULE
        with LOCK:
            p = Project(self.root, self.store, proj)
            doc = p.load()
            if doc is None and (p.keep / "project.json").exists():
                return 409, "프로젝트 기록(project.json)을 읽지 못했습니다"
            if doc is None and draft is None:
                return None
            if doc is None:
                p.make()
                doc = {"files": []}
            if draft is None:
                doc.pop("draft", None)
            else:
                doc["draft"] = draft | {"t": now_iso()}
            p.save(doc)
        return None

    def delete(self, project: str, name: str) -> tuple[int, str] | None:
        """원본 · 뽑은 글 · 목록 줄을 지운다. 이미 Claude가 읽은 내용은 회수되지 않는다(화면이 알림)"""
        proj = box_name(project)
        with LOCK:
            p = Project(self.root, self.store, proj) if proj else None
            doc = p.load() if p else None
            entry = next((f for f in doc["files"] if f["name"] == name), None) if doc else None
            if entry is None:
                return 404, "없는 파일입니다"
            run = self.run_of(proj)
            if run and run.meta["status"] in flows.ACTIVE:
                return 409, "이 프로젝트의 실행이 도는 중입니다. 승인 대기 · 끝난 뒤 다시"
            for path in (p.keep / ("template" if entry["kind"] == "template" else "input") / entry["name"],
                         p.work / "text" / f"{entry['name']}.txt"):
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
            p.save(doc | {"files": [f for f in doc["files"] if f is not entry]})
        return None

    @staticmethod
    def _text_of(job) -> str | None:
        """장 글 고치기 작업의 프로젝트"""
        with contextlib.suppress(OSError, ValueError):
            return loads((job.dir / "job.json").read_text(encoding="utf-8"))["project"]
        return None

    def remove(self, project: str) -> tuple[int, str] | None:
        """프로젝트째 지우기: 보관 폴더(자료 · 서식) · 작업 폴더(뽑은 글 · 초안 · 장) · 그 프로젝트의 실행 카드와
        실행이 만든 작업 결과. 승인 대기 · 멈춘 실행은 끝내고 지운다(조각 71), 도는 중이면 409. 흐름 세션 기록(var/sessions)은 남는다"""
        proj = project_name(project)
        if proj is None:
            return 404, "없는 프로젝트입니다"
        with LOCK:
            p = Project(self.root, self.store, proj)
            runs = [r for r in list(self.runs.runs.values()) if r.meta["flow"] == FLOW and r.meta["input"].get("project") == proj]
            if not (runs or p.keep.is_dir() or p.work.is_dir()):
                return 404, "없는 프로젝트입니다"
            if any(r.meta["status"] in flows.ACTIVE for r in runs):
                return 409, BUSY_RUN
            for run in runs:
                if flows.open_run(run.meta) and (self.runs.cancel(run) or flows.open_run(run.meta)):  # 그사이 돌기 시작함
                    return 409, BUSY_RUN
            # ponytail: 확인과 지우기 사이에 같은 프로젝트 [실행]이 새로 뜨는 경우는 막지 않는다(사람 하나가 쓰는 화면)
            for run in runs:
                ids = [rec.get("job") for rec in run.meta["steps"].values() if isinstance(rec, dict)]
                if not self.runs.forget(run):
                    return 409, BUSY_RUN
                for job in filter(None, (self.runs.jobs.jobs.get(j) for j in ids if isinstance(j, str))):
                    self.runs.jobs.forget(job)
            for job in list(self.runs.jobs.jobs.values()):  # 장 글을 저장하다 끊겨 실행에 적히지 않은 것(조각 85)
                if job.meta["tool"] == "docs_text" and self._text_of(job) == proj:
                    self.runs.jobs.forget(job)
            with contextlib.suppress(OSError):
                (p.keep / "project.json").unlink()  # 목록에서 먼저 빠지게
            shutil.rmtree(p.keep, ignore_errors=True)
            shutil.rmtree(p.work, ignore_errors=True)
        return None

    def edit(self, project: str, rel: str, text: str, sha: str) -> dict | tuple[int, str]:
        """사람이 목차 · 초안을 직접 고침(조각 41): 그 파일을 고치는 승인 대기(EDIT)에서만, 화면이 받은 글(sha)이 지금 파일일 때만,
        표지 낱말이 있으면 저장하지 않음. 파일을 바꿔 넣고 사용자요청.txt의 '직접 고침 <n>' 블록(승인 대기 한 번 · 파일 하나에 하나,
        Claude가 만든 그 판(요약 · 목차: 시도, 초안: 다이제스트 built)의 처음 글과의 차이)을 바꿔 쓰고, 승인 상자도 고친다
        (요약: 보일 글 · 디자인 승인의 초안: hold + rebuild). built가 없는 옛 디자인 승인 대기는 409
        답은 {"ok", "sha"}(새 sha)"""
        proj, parts = project_name(project), jobs.path_parts(rel)
        rel = "/".join(parts) if parts else ""
        nodes = next((n for g, n in EDIT.items() if policy.glob_ok(rel, (g,))), None)
        if proj is None or nodes is None:
            return 404, "없는 파일입니다"
        data = text.encode("utf-8", "replace")
        if len(data) > EDIT_MAX:
            return 422, f"글이 너무 깁니다({EDIT_MAX // 1000}KB까지)"
        hits = marks(text)
        if hits:
            return 422, f"표지 낱말({hits[0]['word']})이 있어 저장하지 않았습니다"
        new_sha = hashlib.sha256(data).hexdigest()
        with LOCK:
            work = os.path.realpath(self.root / proj)
            path = os.path.join(work, *parts)
            if not (os.path.realpath(path) == path and os.path.isfile(path)):  # 링크 · 대소문자만 다른 이름은 없는 것으로
                return 404, "없는 파일입니다"
            run = self.run_of(proj)
            with self.runs.lock:  # 승인 · 거부와 겹치지 않게(잠금 차례: LOCK -> runs.lock)
                m = run.meta if run else {}
                if m.get("status") != "waiting" or m.get("node") not in nodes or not isinstance(m.get("ask"), dict):
                    return 409, EDIT_WHEN
                with open(path, "rb") as f:
                    raw = f.read(EDIT_MAX + 1)
                if len(raw) > EDIT_MAX or hashlib.sha256(raw).hexdigest() != sha:
                    return 412, "그사이 파일이 바뀌어 저장하지 않았습니다(이 칸을 다시 열어 지금 글을 확인하세요)"
                if raw == data:
                    return {"ok": True, "sha": new_sha}
                rid, ask, node = m["id"], dict(m["ask"]), m["node"]
                # 처음 글은 Claude가 만든 판마다(되돌린 번호 · 다시 묻기로 옛 처음 글이 기준이 되지 않게). 같은 판이면
                # 다시 물어도 같은 처음 글 · 같은 블록 번호. 판 폴더 `<n>-<판>`은 지우지 않으므로 번호도 다시 쓰지 않는다
                built, attempt = ask.get("built"), ask.get("attempt")
                if node == "toc_gate":
                    ver = f"toc{attempt}" if type(attempt) is int else None
                else:
                    ver = built[:16] if isinstance(built, str) and re.fullmatch(r"[0-9a-f]{64}", built) else None
                if ver is None:
                    return 409, OLD_WAIT
                home = self.store / proj / "edits" / rid
                have = {d.name.partition("-")[2]: int(d.name.partition("-")[0]) for d in
                        (home.iterdir() if home.is_dir() else ()) if d.name.partition("-")[0].isdigit()}
                n = have.get(ver) or 1 + max(have.values(), default=0)
                keep = home / f"{n}-{ver}"  # 처음 글(보관 폴더, Claude가 닿지 않음)
                base = keep / rel
                also = []  # 같은 판의 다른 파일 Claude 글(처음 글, 아직 안 고쳤으면 지금 파일): 옮겨 붙인 Claude 글을 친 말로 치지 않게
                for q in [Path(work) / "summary.md", Path(work) / "toc.md", *drafts(Path(work))]:
                    r2 = q.relative_to(work).as_posix()
                    src = keep / r2 if (keep / r2).is_file() else q
                    if r2 != rel and src.is_file():
                        also.append(src.read_text(encoding="utf-8", errors="replace"))
                if not base.is_file():
                    base.parent.mkdir(parents=True, exist_ok=True)
                    base.write_bytes(raw)
                tmp = path + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
                first = base.read_text(encoding="utf-8", errors="replace")
                set_note(Path(work), f"직접 고침 {n} · {rel} · 작업 {rid[:8]}",
                         None if first == text else added(first, text, "\n".join(also)))
                part = lambda w: str(w.get("part", "")) if isinstance(w, dict) else ""  # noqa: E731
                ask |= {"warn": [w for w in ask.get("warn") or []
                                              if not (part(w) == rel or part(w).startswith(rel + ":"))]}
                if node == "toc_gate":
                    if ask.get("file", "toc.md") == rel:
                        ask["md"] = text[:MD_MAX]
                elif node == "final_gate":  # 산출물을 만든 초안(마디가 준 built)과 달라졌으면 반영 전 승인을 막는다, 되돌리면 풂
                    changed = stale(Path(work), built) or edited(Project(self.root, self.store, proj), rid, ver)
                    acts = [x for x in ask.get("actions") or [] if x != "rebuild"] + (["rebuild"] if changed else [])
                    ask = {k: v for k, v in ask.items() if k not in ("hold", "actions")} | (
                        {"actions": acts} if acts else {}) | ({"hold": HOLD} if changed else {})
                run.set(ask=ask)
        return {"ok": True, "sha": new_sha}

    def _slides(self, run, version: int) -> list | tuple[int, str]:
        """장 글을 보고 고칠 수 있는 버전이면 그 파일 목록(조각 85): 도는 중이 아니고, 그 버전에 pptx가 있을 때"""
        if run.meta["flow"] != FLOW or not run.meta["input"].get("slides"):
            return 404, "발표 자료가 아닙니다"
        if run.meta["status"] in flows.ACTIVE:
            return 409, "만드는 중에는 고칠 수 없습니다"
        if run.meta["status"] in ("failed", "interrupted") and run.meta["resumable"]:  # 이어 하기는 이미 만든 덱을 그대로 써 고친 글이 빠진다
            return 409, "만들다 멈춘 작업입니다. 이어 하거나 취소한 뒤 고치세요"
        vs = self.versions(run)
        files = next((x["files"] for x in vs if x["v"] == version), None)
        if not any(f["path"].endswith(".pptx") for f in files or []):
            return 404, "없는 버전입니다"
        if version not in version_ids(self._project(run), run.meta["id"]) and not (
                version == self._version(run, vs) and self._last(run) and self._whole(run)):
            return 409, "버전 보관을 넣기 전에 만든 버전이라 보기와 받기만 됩니다"
        return files

    def slides(self, run, version: int) -> dict | tuple[int, str]:
        """디자인 칸에 겹칠 글상자: {"job": 그 파일을 만든 작업, "slides": 장마다 상자, "lost": 다시 만들며 빠진 고친 글}"""
        files = self._slides(run, version)
        if isinstance(files, tuple):
            return files
        doc = next(f for f in files if f["path"].endswith(".pptx"))
        job = self.runs.jobs.jobs.get(doc["job"])
        path = self.runs.jobs.file(job, doc["path"]) if job else (404, "없는 파일입니다")
        if isinstance(path, tuple):
            return path
        state = read_edits(self._project(run).keep / "versions" / run.meta["id"] / str(version))
        blank = {f"{e['s']}:{e['k']}" for e in state["edits"] if not e["new"].strip()}
        try:
            got = slide_boxes(path, sorted(blank))
        except Busy:
            return 503, BUSY
        return {"job": doc["job"], "slides": got, "lost": lost_rows(state)} if got is not None else (500, "장의 글을 읽지 못했습니다")

    def edit_slides(self, run, version: int, edits: list) -> dict | tuple[int, str]:
        """장 글 직접 고치기(조각 85): edits [{s, k, old, new}]를 그 버전의 pptx에 넣고 PDF · 그림을 다시 뽑아(작업 docs_text, Claude 없음)
        그 버전의 파일을 바꾼다. 하나라도 그 자리의 글이 old가 아니면(그사이 바뀜) 412로 아무것도 바꾸지 않는다.
        답은 {"ok", "over": 고친 장 중 이제 글이 넘치는 장}"""
        hits = marks("\n".join(e["new"] for e in edits))
        if hits:
            return 422, f"표지 낱말({hits[0]['word']})이 있어 저장하지 않았습니다"
        js, rid = self.runs.jobs, run.meta["id"]
        with self.text_lock:
            files = self._slides(run, version)
            if isinstance(files, tuple):
                return files
            inp = run.meta["input"]
            base = next(f["job"] for f in files if f["path"].endswith(".pptx"))
            home = self._project(run).keep / "versions" / rid / str(version)
            state = read_edits(home) if (home / EDITS).is_file() else None
            jid = js.start("docs_text", {"project": inp["project"], "base": base, "edits": json.dumps({"state": state, "edits": edits}, ensure_ascii=False),
                                         **{k: inp.get(k) or jobs.COVER[k]["default"] for k in jobs.COVER}})
            if isinstance(jid, tuple):
                return jid
            job, until = js.jobs[jid], time.monotonic() + TEXT_S
            while job.meta["status"] in jobs.ACTIVE and time.monotonic() < until:
                time.sleep(0.1)
            got = flows.job_result(job) or {}
            out = got.get("result") if isinstance(got.get("result"), dict) else {}
            made = [{"job": jid, "path": f["path"], "size": f["size"]} for f in got.get("files") or [] if shown(f["path"])]
            pages = lambda fs: sum(f["path"].startswith("pages/") for f in fs)  # noqa: E731
            why = ((412, "그사이 장이 바뀌어 저장하지 않았습니다(지금 글을 보고 다시 고치세요)") if out.get("ok") and out.get("missed")
                   else None if out.get("ok") and pages(made) == pages(files) else (500, "고친 글을 PPT에 넣지 못했습니다"))
            why = why or self._keep_text(run, version, files, made, loads((job.dir / "out" / "edits.json").read_text(encoding="utf-8")))
            if why:
                if job.meta["status"] in jobs.ACTIVE:
                    js.cancel(job)
                until = time.monotonic() + js.cfg["stop_grace_s"] + 5
                while not js.forget(job) and jid in js.jobs and time.monotonic() < until:  # 다 꺼진 뒤에 지워진다
                    time.sleep(0.1)
                return why
            if base in js.jobs and js.jobs[base].meta["tool"] == "docs_text":  # 앞서 고친 판(같은 버전)은 이제 쓰는 곳이 없다
                js.forget(js.jobs[base])
        touched = {e["s"] for e in edits}
        over = {int(m[1]) for x in out.get("block") or [] if (m := re.match(r"(?:넘침|장 밖|카드 밖|겹침): (\d+)장", str(x)))}
        return {"ok": True, "over": sorted(over & touched)}

    def _keep_text(self, run, version: int, files: list, made: list, state: dict) -> tuple[int, str] | None:
        """다시 뽑은 파일 · 고친 글을 그 버전에 적는다. 뽑는 사이 실행이 움직였으면 적지 않는다"""
        p, rid = self._project(run), run.meta["id"]
        moved = 409, "그사이 작업이 바뀌어 저장하지 않았습니다"
        with LOCK, self.runs.lock:
            if self.runs.runs.get(rid) is not run or self._slides(run, version) != files:
                return moved
            home, now = p.keep / "versions" / rid / str(version), version == self._version(run, self.versions(run)) and self._last(run)
            if not home.is_dir():  # 버전 보관(조각 71) 전에 만든 지금 버전
                keep_version(p, rid, version, self.runs.state(run))
            doc = read_version(p, rid, version)
            if doc is None:
                return moved
            for folder in [home, *([p.work] if now else [])]:  # 작업 폴더도: 이 버전에서 바로 다시 만들 때 쓴다
                put_edits(folder, rid, state)
            put_file(home / "version.json", json.dumps(doc | {"files": made}, ensure_ascii=False))
            run.set(steps=run.meta["steps"] | {f"text:{version}": {"job": made[0]["job"]}},
                    **({} if run.meta.get("version") else {"version": version}))
        return None

    def input_file(self, project: str, name: str) -> str | tuple[int, str]:
        """올린 원본(조각 63 자료 미리보기 · 받기): 자료 목록에 있는 이름의 실제 일반 파일 경로. 링크는 없는 것으로"""
        proj = project_name(project)
        p = Project(self.root, self.store, proj) if proj else None
        entry = next((f for f in (p.load() or {}).get("files", []) if f["name"] == name), None) if p else None
        if entry is None:
            return 404, "없는 파일입니다"
        path = os.path.join(os.path.realpath(p.keep), "template" if entry["kind"] == "template" else "input", entry["name"])
        return path if os.path.realpath(path) == path and os.path.isfile(path) else (404, "없는 파일입니다")

    def view(self, project: str, rel: str) -> dict | tuple[int, str]:
        """보기: 작업 폴더의 정한 글롭(VIEW)에 맞는 실제 일반 파일의 글(VIEW_MAX까지) + sha(고칠 수 있는 크기면, 조각 41)"""
        proj, parts = project_name(project), jobs.path_parts(rel)
        if proj is None or parts is None or not policy.glob_ok("/".join(parts), VIEW):
            return 404, "없는 파일입니다"
        work = os.path.realpath(self.root / proj)
        real = os.path.realpath(os.path.join(work, *parts))
        if not (real == os.path.join(work, *parts) and os.path.isfile(real)):  # 링크 · 대소문자만 다른 이름은 없는 것으로
            return 404, "없는 파일입니다"
        with open(real, "rb") as f:
            raw = f.read(VIEW_MAX)
        return {"text": raw.decode("utf-8", "replace"), "sha": hashlib.sha256(raw).hexdigest() if len(raw) <= EDIT_MAX else None}
