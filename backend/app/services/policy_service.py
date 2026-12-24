"""조각 3 상황판 규칙: 켜고 끄는 규칙 · 낱말 나누기 · 판단 · 기록(var/dash.sqlite) · 훅 소켓과 처리기 · 턴 설정 파일
조각 7 · 11 흐름 규칙: workflows/<흐름>/hooks.json(늘 켜짐)을 뜰 때 읽어 그 흐름의 차례에만 붙인다

훅(hook_gate.py)이 도구 호출마다 턴 표지(턴마다 무작위 16자)와 함께 묻는다. 상황판은 표지로 그 턴(Runner가 등록한 턴 맥락)을
찾아 판단 · 기록한 뒤 허용 · 막힘을 답한다. 실수로 하는 위험한 호출을 막고 남기는 장치이지 보안 경계가 아니다(같은 계정)
"""
import contextlib
import fnmatch
import itertools
import json
import os
import re
import shlex
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

from app.services import flow_service as flows
from app.services import turn_service as turns
from app.services.turn_service import DASH, blocked_slash, loads, now_iso

GATE = DASH / "hook_gate.py"
REPO = "/mnt/data0/agent-dash"  # claude_settings.json에 적힌 저장소 자리(Policy.deny_rules가 실제 자리로 바꾼다)
TAIL = " || exit 2"  # 훅 명령은 /bin/sh -c로 돈다(실측 C6). 스크립트를 못 돌린 종료 1 · 127도 2(막힘)로
HOOK_S = 5  # Claude Code의 훅 시간 제한. 넘기면 onFailure "block"으로 막힌다(실측 C5)
ANSWER_S = 2.0  # 처리기 마감(받은 때부터) < 훅 마감 3초 < HOOK_S. 넘긴 허용은 late로 막는다
MAX_Q = 8 << 20  # 질의 한 줄
PLANS = Path.home() / ".claude" / "plans"  # plan 모드가 계획을 Write로 쓰는 자리(실측 C17)
UNIX = hasattr(socketserver, "ThreadingUnixStreamServer")  # 없는 PC(윈도우)는 127.0.0.1 임의 포트 TCP로 같은 문답
DB_ERRORS = (sqlite3.Error, OSError)  # 쓰기 잠금 1초 초과(TimeoutError)도 OSError
# API 키 세션의 apiKeyHelper가 돌리는 한 줄: 인자로 받은 키 파일 내용(앞뒤 공백 뺌)을 낸다. 따옴표 없이(셸 인용이 단순하게)
KEY_READ = "import sys,pathlib;sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes().strip())"

# 낱말 나누기 · 규칙 ------------------------------------------------------------------
SEG = re.compile(r"[;&|()`{}\n]")  # 토막 구분
WORD = re.compile(r"[\s<>\[\],]+")  # 낱말 구분([ ] ,: python -c 'run(["curl", …])'도 낱말로)
GIT_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}  # 값 한 낱말을 받는 git 옵션
RUNS = {"uv", "bash", "sh", "node", "jupyter", "source", ".", "torchrun", "accelerate", "pytest",
        "ipython"}  # 스크립트를 실행하는 낱말(python*, ./… 도)
RUN_ANY = RUNS - {".", "source"}  # 어느 자리든 실행기로 보는 이름(. · source는 명령 자리만)
SCRIPTS = (".py", ".sh", ".js", ".mjs", ".ts", ".ipynb")
PAID = re.compile(r"api\.anthropic\.com|api\.openai\.com|generativelanguage\.googleapis\.com"
                  r"|(?:ANTHROPIC|OPENAI|GEMINI|GOOGLE)_API_KEY"
                  r"|\b(?:import|from)\s+(?:anthropic|openai|google\.genai|google\.generativeai|claude_agent_sdk)\b")
FIELDS = ("command", "file_path", "notebook_path", "path", "glob", "cwd")  # 있으면 글이어야 하는 칸(모양 검사)
LONE = re.compile("[\ud800-\udfff]")
CTRL = re.compile("[\x00-\x1f\x7f-\x9f]")


def shell_line(argv: list) -> str:
    """claude가 시스템 셸(리눅스 /bin/sh, PC는 cmd)로 돌리는 명령 줄(훅 · apiKeyHelper)"""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def name_of(w: str) -> str:
    """경로를 뗀 이름(/usr/bin/curl -> curl). 옵션 낱말은 그대로(--with=a/b)"""
    return w if w.startswith("-") else w.rsplit("/", 1)[-1]


def pieces(cmd: str) -> list:
    """명령 -> 토막 글들. 셸처럼 줄 잇기 · 따옴표 · \\를 지우고(c"ur"l -> curl) 한 번 훑는다(되돌이 없음)"""
    return SEG.split(cmd.replace("\\\n", "").translate(str.maketrans("", "", "'\"\\")))


def segments(cmd: str) -> list:
    """명령 -> 토막(낱말 목록)들"""
    return [[w for w in WORD.split(seg) if w] for seg in pieces(cmd)]


def skip_to(names: list, values: set) -> list:
    """nxt[i] = i부터 옵션(values 옵션은 값 한 낱말도)을 건너뛴 첫 낱말 자리. 오른쪽에서 한 번 구한다(git -C git -C …도 O(n))"""
    n = len(names)
    nxt = [n] * (n + 2)
    for i in range(n - 1, -1, -1):
        w = names[i]
        nxt[i] = i if not w.startswith("-") else nxt[min(i + 2, n)] if w in values else nxt[i + 1]
    return nxt


def scan(segs: list) -> set:
    """찾은 것: 모든 낱말 이름 · (낱말, 하위 명령) · (낱말, 하위 명령, 둘째 하위 명령) · 'uv run --with' · 'claude -'.
    낱말은 토막의 어느 자리든 앞 낱말이 된다(감싸기 · 셸 낱말 · bash -c 속 명령도 걸림)"""
    found = set()
    for words in segs:
        names = [name_of(w) for w in words]
        n = len(names)
        found.update(names)
        git, plain = skip_to(names, GIT_VALUE), skip_to(names, set())
        last_opt = max((i for i, w in enumerate(names) if w.startswith("-")), default=-1)  # 뒤 낱말은 마지막 자리와 견준다
        # --with= · --with-requirements · --with-editable도(조각 1 *uv run --with*처럼 앞부분)
        last_with = max((i for i, w in enumerate(names) if w.startswith("--with")), default=-1)
        for i, w in enumerate(names):
            nxt = git if w == "git" else plain
            j = nxt[i + 1]
            if j < n:
                found.add((w, names[j]))
                if nxt[j + 1] < n:
                    found.add((w, names[j], names[nxt[j + 1]]))
                if w == "uv" and names[j] == "run" and last_with > j:
                    found.add("uv run --with")
                # npm install-test · cit 등: 조각 1 *npm install* · *npm ci*처럼 앞부분
                if w == "npm" and names[j].startswith(("install", "ci")):
                    found.add(("npm", "install"))
            if w == "claude" and last_opt > i:
                found.add("claude -")
            if w == "agy" and last_opt > i:
                found.add("agy -")
    return found


def resolve(path: str, cwd: str) -> str | None:
    """훅 입력의 cwd 기준 실제 경로(링크 · ..를 푼 것). 풀지 못하면 None"""
    try:
        return os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    except (OSError, ValueError, TypeError):  # NUL 글자 · 글이 아닌 cwd(모양 검사에 걸린 입력의 기록 요약) 등
        return None


def inside(path: str, folder: str) -> bool:
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # 드라이브가 다름
        return False


def outside(q) -> bool:
    raw = q.inp.get("file_path", q.inp.get("notebook_path"))
    if not isinstance(raw, str):
        return False
    real = resolve(raw, q.cwd)
    if real is None:
        return True
    if q.mode == "plan" and inside(real, os.path.realpath(PLANS)):
        return False
    return not any(inside(real, d) for d in q.work)


def code_cells(text: str) -> str:
    """노트북(.ipynb)의 코드 칸 글(JSON 이스케이프를 푼 것). 노트북 모양이 아니면 그대로"""
    with contextlib.suppress(ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return "\n".join("".join(c["source"]) for c in json.loads(text)["cells"] if c.get("cell_type") == "code")
    return text


def run_seg(words: list) -> bool:
    """스크립트를 돌리는 토막: 명령 자리가 실행기(RUNS · python*) · ./… · 스크립트 경로(scripts/run.sh)이거나, 어느 자리든
    실행기 이름(conda run … python x.py. 자리를 가리는 . · source는 명령 자리만)"""
    i = command_at(words)
    w = words[i] if i < len(words) else ""
    return (name_of(w) in RUNS or w.startswith(("./", "../")) or w.lower().endswith(SCRIPTS)
            or any(name_of(x) in RUN_ANY or PYTHON.fullmatch(name_of(x)) for x in words))


def scripts(q):
    """실행 토막(run_seg)에서 이름이 나온 스크립트(확장자 · 일반 파일 · 1MiB · 8개까지)의 글을 하나씩. 그 토막의 기준 폴더
    (cd · pushd 뒤)로 찾고, 노트북은 코드 칸만"""
    n = 0
    for s in walked(q):
        if not s.run:
            continue
        for w in [w for w in s.words if w.lower().endswith(SCRIPTS)]:
            if (n := n + 1) > 8:
                return
            path = os.path.join(s.base, os.path.expanduser(w))
            with contextlib.suppress(OSError, ValueError):
                if os.path.isfile(path) and os.path.getsize(path) <= 1 << 20:
                    with open(path, "rb") as f:
                        text = f.read(1 << 20).decode("utf-8", "replace")
                    yield code_cells(text) if w.lower().endswith(".ipynb") else text


def paid(q) -> bool:
    """명령 글, 그리고 실행하는 스크립트의 내용"""
    cmd = q.inp.get("command")
    if not isinstance(cmd, str):
        return False
    return bool(PAID.search(cmd)) or any(PAID.search(t) for t in scripts(q))


def nested(q) -> bool:
    """claude · agy를 띄우는 명령: 뒤에 옵션이 붙은 낱말(어느 자리든. 이름을 찾기만 하는 읽기 토막은 빼되, 셸 · 스크립트를 돌리는
    토막이 같이 있으면 빼지 않음: cat <<< 'claude -p' | bash), 또는 명령 자리 · find -exec 뒤의 이름(셸에서는
    옵션 없는 claude '글' · echo 글 | claude 도 묻고 끝나는 꼴로 돈다). 자리만 묻는 command -v claude는 뺀다"""
    flags = {"claude -", "agy -"}
    if q.found & flags and (any(s.run for s in walked(q))
                            or any(scan([s]) & flags and not reads_only(s) for s in q.segs)):
        return True
    segs = [s.words for s in walked(q)]
    for w in segs[:]:
        if "find" in map(name_of, w):
            at = [k for k, x in enumerate(w) if x in ("-exec", "-execdir", "-ok", "-okdir")]
            segs += [w[a + 1:b] for a, b in zip(at, [*at[1:], len(w)])]
    for words in segs:
        i = command_at(words)
        if i < len(words) and name_of(words[i]) in ("claude", "agy") and not (
                "command" in words[:i] and {"-v", "-V"} & set(words[:i])):
            return True
    return False


def is_env(name: str) -> bool:
    """.env · .env.<무엇> · 글롭(.env* · .env?). 견본 이름은 뺀다"""
    return name == ".env" or (name[:5] in (".env.", ".env*", ".env?") and name[5:] not in ("example", "sample", "template"))


def env_file(q) -> bool:
    if q.tool == "Bash":
        return any(isinstance(w, str) and is_env(w) for w in q.found)
    raw = q.inp.get("file_path")
    if not isinstance(raw, str):
        return False
    return is_env(os.path.basename(raw)) or is_env(os.path.basename(resolve(raw, q.cwd) or ""))


def skill(q) -> bool:
    name = q.inp.get("skill")  # Skill 도구의 입력 칸 이름(미실측)
    return isinstance(name, str) and blocked_slash(name.strip().lstrip("/"), getattr(q, "engine", "claude"))


# 조각 48: GPU 서버 제약(data1 ~ data4 읽기만 · GPU 0만)을 명령 글자가 아니라 대상 자리 · 값으로 본다 ---------------
# 셸처럼 나눈다: 낱말 첫머리 #부터 줄 끝은 주석, 따옴표 · \는 풀고, 리다이렉트는 대상과 묶고, here-doc 본문은 따로(되돌이 없음)
BQ = r"`(?:[^`\\]++|\\.)*+`"
_IN = rf"""[^()'"`\\]++|'[^']*+'|"(?:[^"\\]++|\\.)*+"|{BQ}|\\."""  # $( ) 안 글: 괄호는 아래에서 3겹까지
for _ in range(3):
    _IN = rf"{_IN}|\((?:{_IN})*+\)"
SUBS = re.compile(rf"\$\((?:{_IN})*+\)|{BQ}", re.S)  # 명령 치환 $( ) · `…`(산술 $(( ))도 한 덩이)
TOK = re.compile(rf"""(?P<sp>[^\S\n]+|\\\n)|(?P<c>\#[^\n]*)|(?P<r>\d*(?:&>>?|>>|>\||>&|<<<|<<-?|<&|<>|[<>]))
                     |(?P<w>(?:{SUBS.pattern}|[-=]>|\\.|'[^']*+'|"(?:[^"\\]++|\\.)*+"|[^\s;&|()`<>'"\\=$-]++|[-='"\\$])+)
                     |(?P<o>[;&|()`\n])""", re.X | re.S)
UNQ = re.compile(r"""'([^']*+)'|"((?:[^"\\]++|\\.)*+)"|\\(.)""", re.S)
DQ = re.compile(r'\\([$`"\\\n])')  # 큰따옴표 안에서 \가 푸는 글자
OUTS = {">", ">>", ">|", "&>", "&>>", ">&", "<>"}  # 쓰는 리다이렉트(>&는 대상이 숫자 · -면 fd 복사)
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
NESTED = re.compile(r"[\s;&|<>`]|\$\(")  # 셸에 넘기는 글로 볼 낱말
CFLAG = re.compile(r"-\w*c")  # bash -c · -lc
Seg = namedtuple("Seg", "words outs bodies raw base depth pipe run")  # pipe: 앞 토막에서 |로 받음, run: run_seg
DATA_RO = ("/mnt/data1", "/mnt/data2", "/mnt/data3", "/mnt/data4")
WRAPS = {"nohup", "setsid", "time", "exec", "command", "builtin", "env", "nice", "ionice", "stdbuf", "timeout", "xargs",
         "bash", "sh", "watch", "eval", "if", "then", "else", "elif", "do", "while", "until", "!", "{"}  # 명령 앞에 붙는 낱말
SKIP = re.compile(r"[A-Za-z_]\w*=.*|-.*|\d[\d.]*[smhd]?")  # 앞의 이름=값 · 감싸기 옵션 · 숫자
FILE_WRITES = {"tee", "touch", "truncate", "mkdir"}  # 옵션이 아닌 인자 모두가 쓰는 자리
REMOVES = {"rm", "rmdir", "unlink", "shred"}  # 인자 모두(지우기라 조상 폴더도)
WRITERS = {"cp", "install", "ln", "mv", "dd", "sed", "find", *FILE_WRITES, *REMOVES}
XARGS_VALUE = {"-n", "-P", "-L", "-s", "-d", "-E", "-a"}  # 값 한 낱말을 받는 xargs 옵션
WRAP_VALUE = {"xargs": XARGS_VALUE | {"-I"}, "timeout": {"-s", "-k", "--signal", "--kill-after"}, "exec": {"-a"},
              "env": {"-u", "-C", "--unset", "--chdir"}, "stdbuf": {"-i", "-o", "-e"}}  # 감싸는 낱말 -> 값 한 낱말을 받는 옵션
TARGET_OPT = re.compile(r"-[A-Za-z]*?t(.*)")  # cp · mv · ln · install의 -t(묶음 -rt · 붙은 값 -t/x도)


def unquote(w: str) -> str:
    def part(m):
        if m[1] is not None:
            return m[1]
        if m[2] is not None:
            return DQ.sub(lambda d: "" if d[1] == "\n" else d[1], m[2])
        return "" if m[3] == "\n" else m[3]
    return UNQ.sub(part, w)


def heredoc(cmd: str, pos: int, delim: str, tabs: bool) -> tuple[str, int]:
    """pos부터 구분자 줄까지 -> (본문, 구분자 줄 다음 자리). 구분자 줄이 없으면 본문 없이 그 자리부터 명령으로 본다
    (산술 (( 1<<2 ))도 여기로 온다)"""
    j = pos
    while j < len(cmd):
        k = cmd.find("\n", j)
        k = len(cmd) if k < 0 else k
        if (cmd[j:k].lstrip("\t") if tabs else cmd[j:k]) == delim:
            return cmd[pos:j], k + 1
        j = k + 1
    return "", pos


def command_at(words: list) -> int:
    """토막의 명령 자리: 앞의 이름=값과 감싸는 낱말(그 옵션 · 옵션 값 · 숫자 값) · 셸 제어 낱말을 건너뛴 첫 낱말"""
    i, wrap, value = 0, "", False
    while i < len(words):
        if value:  # 옵션 값(xargs -I {} · timeout -s KILL). 한 낱말만: env -u -u claude의 claude는 명령
            value = False
        elif name_of(words[i]) in WRAPS:
            wrap = name_of(words[i])
        elif (i or "=" in words[i]) and SKIP.fullmatch(words[i]):
            value = words[i] in WRAP_VALUE.get(wrap, ())
        else:
            break
        i += 1
    return i


def shell_at(words: list) -> bool:
    """명령 자리나 그 앞 감싸기가 셸인 토막(bash <<EOF · timeout 9 bash -s)"""
    return any(name_of(x) in SHELLS for x in words[:command_at(words) + 1])


def subs_of(raw: str) -> list:
    """낱말 원문 속 명령 치환의 글. 작은따옴표 안 · \\로 막은 것은 셸이 돌리지 않으므로 뺀다"""
    if "`" not in raw and "$(" not in raw:
        return []
    live = UNQ.sub(lambda u: u[0] if u[2] is not None else " ", raw)
    return [x[2:-1] if x[0] == "$" else x[1:-1] for x in SUBS.findall(live) if x.strip("$()` \n")]


def walk(cmd: str, base: str, depth: int = 0) -> list:
    """명령 -> 토막(Seg: 낱말 · 쓰는 리다이렉트 대상 · here-doc 본문 · 원문 · 기준 폴더 · 겹 · 파이프)들. cd · pushd · popd · cd - ·
    ( )로 기준 폴더를 옮기고, 셸에 넘기는 글(명령 자리의 글 · 셸 -c 값 · $( ) · 백틱 · 셸로 보내는 here-doc)은 3겹까지 들어가 본다.
    here-doc 본문은 <<를 쓴 토막에 붙인다"""
    out, keep, dirs, old, line, last = [], [], [], base, [], None
    words, outs, bodies, subs, docs, redir, start, pos, n = [], [], [], [], [], None, 0, 0, len(cmd)
    while True:
        m = TOK.match(cmd, pos) if pos < n else None
        kind = m.lastgroup if m else "o"
        if kind == "w":
            w = unquote(m["w"])
            subs += subs_of(m["w"])
            if redir is None:
                words.append(w)
            elif redir in ("<<", "<<-"):
                docs.append((w, redir == "<<-", bodies, words))
            elif redir in OUTS and not (redir == ">&" and (w.isdigit() or w == "-")):
                outs.append(w)
            redir = None
        elif kind == "r":
            redir = m["r"].lstrip("0123456789")
        if kind != "o":
            pos = m.end()
            continue
        op, end, nxt = (m["o"], m.start(), m.end()) if m else ("", n, n)
        if words or outs or subs or docs and docs[-1][3] is words:
            line.append(seg := Seg(words, outs, bodies, cmd[start:end], base, depth, last == "|", run_seg(words)))
            out.append(seg)
            last = op
            i = command_at(words)
            c = name_of(words[i]) if i < len(words) else ""
            arg = next((w for w in words[i + 1:] if w[:1] != "-" or w == "-"), None)
            if c in ("cd", "pushd"):
                new = old if arg == "-" else resolve(os.path.expandvars(arg or "~"), base) or base
                dirs += [base] if c == "pushd" else []
                old, base = base, new
            elif c == "popd" and dirs:
                old, base = base, dirs.pop()
            if depth < 3:
                for k, w in enumerate(words):
                    if NESTED.search(w) and (k == i or k > 1 and CFLAG.fullmatch(words[k - 1])
                                             and any(name_of(x) in SHELLS for x in words[:k - 1])):
                        out += walk(w, base, depth + 1)
                for t in subs:
                    out += walk(t, base, depth + 1)
        else:
            last = "|" if op == "|" and last == ")" else None  # (…) | x 는 파이프, a || b 는 아님
        if op == "\n" and docs:
            # 셸로 보내는 here-doc: <<를 쓴 토막이나 그 뒤 | 로 이어진 토막이 셸(bash <<EOF · cat <<EOF | bash)
            shell, at = [False] * (len(line) + 1), {id(t.words): k for k, t in enumerate(line)}
            for k in range(len(line) - 1, -1, -1):
                shell[k] = shell_at(line[k].words) or k + 1 < len(line) and line[k + 1].pipe and shell[k + 1]
            for delim, tabs, owner, owner_words in docs:
                body, nxt = heredoc(cmd, nxt, delim, tabs)
                owner.append(body)
                if depth < 3 and shell[at.get(id(owner_words), len(line))]:
                    out += walk(body, base, depth + 1)
            docs = []
        if op == "\n":
            line = []
        words, outs, bodies, subs, redir, start = [], [], [], [], None, nxt
        if op == "(":
            keep.append(base)
        elif op == ")" and keep:
            base = keep.pop()
        if not m:
            return out
        pos = nxt


def walked(q) -> list:
    """이 호출의 셸 토막(규칙 여럿이 한 번 나눈 것을 같이 쓴다)"""
    if getattr(q, "walked", None) is None:
        cmd = q.inp.get("command")
        q.walked = walk(cmd, q.cwd) if isinstance(cmd, str) else []
    return q.walked


def find_start(rest: list) -> list:
    """find 인자 -> 시작 경로(앞의 -H · -L · -P · -O<n> · -D <값>은 건너뜀, 없으면 지금 폴더)"""
    k = 0
    while k < len(rest) and (rest[k] in ("-H", "-L", "-P", "-D") or rest[k].startswith("-O")):
        k += 2 if rest[k] == "-D" else 1
    return [*itertools.takewhile(lambda w: w[:1] not in "-(!", rest[k:])] or ["."]


def targets(words: list) -> tuple[list, list]:
    """쓰기 명령(words[0])의 (쓰는 자리, 옮기거나 지우는 자리). 읽기 인자(cp의 원본 등)는 넣지 않는다"""
    c, rest = name_of(words[0]), words[1:]
    args = [w for w in rest if not w.startswith("-")]
    if c in ("cp", "install", "ln", "mv"):  # -t · --target-directory 또는 마지막 인자(ln 하나면 지금 폴더). mv는 원본도
        to = []
        for j, w in enumerate(rest):
            nxt = rest[j + 1] if j + 1 < len(rest) else ""
            if w.startswith("--t") and "--target-directory".startswith(w.split("=", 1)[0]):
                to.append(w.split("=", 1)[1] if "=" in w else nxt)
            elif not w.startswith("--") and (m := TARGET_OPT.fullmatch(w)):
                to.append(m[1] or nxt)
        if c == "install" and any(re.match(r"-[A-Za-z]*d", w) or w == "--directory" for w in rest):  # -d · -dm755 · -vd
            return args, []
        dest = to or (args[-1:] if len(args) > 1 else ["."] if c == "ln" and args else [])
        return dest, ([w for w in args if w not in to] if to else args[:-1]) if c == "mv" else []
    if c in FILE_WRITES:
        return args, []
    if c in REMOVES:
        return [], args
    if c == "dd":
        return [w[3:] for w in rest if w.startswith("of=")], []
    if c == "sed" and any(re.match(r"-[A-Za-z]*i", w) or w.startswith("--in-place") for w in rest):
        files, script, value = [], False, False  # 스크립트(-e · -f 값, 없으면 첫 인자)는 빼고 파일만
        for w in rest:
            if value:
                value = False
            elif w in ("-e", "-f", "--expression", "--file"):
                script = value = True
            elif w.startswith(("-e", "-f", "--expression=", "--file=")):
                script = True
            elif not w.startswith("-"):
                files.append(w)
        return files if script else files[1:], []
    if c == "find":  # -fprint · -fprint0 · -fprintf · -fls는 다음 낱말에 쓴다
        prints = [rest[k + 1] for k, w in enumerate(rest[:-1]) if w in ("-fprint", "-fprint0", "-fprintf", "-fls")]
        return prints, find_start(rest) if "-delete" in rest else []
    return [], []


LISTS = {"ls", "find", "echo", "printf"}  # 내놓는 글이 인자(경로)인 명령: 파이프 뒤 xargs가 받는다


def fill(words: list, mark: str, values: list) -> list:
    """자리표 mark가 든 낱말을 values 하나하나로 바꾼 낱말들(find {} · xargs -I). 값이 없으면 그대로"""
    return [x for w in words for x in ([w.replace(mark, v) for v in values] if values and mark in w else [w])]


def xargs_words(words: list, j: int, feed: list) -> list:
    """xargs(words[j])가 파이프로 받은 글(feed)을 넣은 낱말: -I X · -IX · -i · --replace[=X] 자리표는 바꾸고, 없으면 끝에 붙인다"""
    mark, k = None, j + 1
    while k < len(words) and words[k].startswith("-"):
        w = words[k]
        if w in ("-i", "--replace"):
            mark = "{}"
        elif w.startswith("--replace="):
            mark = w[10:]
        elif w[:2] in ("-I", "-i"):
            mark = w[2:] or (words[k + 1] if k + 1 < len(words) else "")
            k += w == "-I"
        elif w in XARGS_VALUE:
            k += 1
        k += 1
    return words[:k] + fill(words[k:], mark, feed) if mark else words + feed


def data_ro(q) -> bool:
    """셸 쓰기(리다이렉트 · 쓰기 명령의 대상 인자 · cd 뒤 상대 경로)의 실제 경로가 DATA_RO 안이면 막음. 지우기 · 옮기기의 원본은
    조상 폴더도. 쓰기 명령은 토막의 어느 자리든(감싸기 · find -exec · xargs 뒤도) 본다. find의 {}는 시작 경로, xargs는 같은
    파이프 앞쪽 ls · find · echo의 인자로 채운다(사이의 sort · head · grep 등은 거름). 변수는 상황판 환경으로 풀고($HF_HOME),
    풀리지 않은 셸 변수 · 프로그램 안의 쓰기 · 글롭은 못 본다"""
    data, seen, feeds = [os.path.realpath(p) for p in DATA_RO], {}, {}

    def hit(w: str, base: str, up: bool = False) -> bool:
        if (w, base, up) not in seen:  # 같은 대상이 여러 번(표를 쓰는 리다이렉트 등)이어도 경로는 한 번 푼다
            x = os.path.expandvars(w)
            got = None if x.startswith("$") else resolve(x, base)  # 풀리지 않은 변수($OUT/x)는 모르는 자리
            seen[w, base, up] = got is not None and any(inside(got, d) or up and inside(d, got) for d in data)
        return seen[w, base, up]

    for s in walked(q):
        words, names = s.words, [name_of(w) for w in s.words]
        feed = feeds.get(s.depth, []) if s.pipe else []
        start = find_start(words[names.index("find") + 1:]) if "find" in names else None
        if start:
            words = fill(words, "{}", start)
        if "xargs" in names:
            words = xargs_words(words, names.index("xargs"), feed)
        if any(hit(w, s.base) for w in s.outs):
            return True
        if not reads_only(words):
            at = [j for j, w in enumerate(words) if name_of(w) in WRITERS]
            if len(at) > 32:  # ponytail: 쓰기 명령 이름이 아주 많은 토막(비정상)은 낱말 모두를 쓰는 자리로 본다(제곱 시간 방지)
                if any(hit(w, s.base) for w in words):
                    return True
                at = []
            for j in at:
                cut = words[j:] if name_of(words[j]) == "find" else [*itertools.takewhile(lambda x: x not in (";", "+"),
                                                                                           words[j:])]
                writes, removes = targets(cut)
                if any(hit(x, s.base) for x in writes) or any(hit(x, s.base, True) for x in removes):
                    return True
        i = command_at(s.words)
        c = names[i] if i < len(names) else ""
        if c in LISTS:
            feeds[s.depth] = start or [w for w in s.words[i + 1:] if not w.startswith("-")] or (["."] if c == "ls" else [])
        elif not s.pipe:
            feeds[s.depth] = []  # 파이프 머리가 cat 등이면 내놓는 글(파일 내용)을 모른다
    return False


GPU_SET = [re.compile(r"""CUDA_VISIBLE_DEVICES=(?!=)("[^"\n]*"|'[^'\n]*'|[^\s;)}]*)"""),  # 셸 X=값 · 키워드 인자
           re.compile(r"CUDA_VISIBLE_DEVICES['\"]?[ \t]*\][ \t]*=(?!=)([^\n#;]{0,200})"),  # os.environ[...] = 값(줄 끝까지)
           re.compile(r"""CUDA_VISIBLE_DEVICES['"][ \t]*:[ \t]*("[^"\n]*"|'[^'\n]*'|[^\n,}]{0,200})"""),  # 사전 {…: 값}
           re.compile(r"(?:putenv|setdefault)\([ \t]*['\"]CUDA_VISIBLE_DEVICES['\"][ \t]*,([^)\n]{0,200})")]
GPU_DEL = re.compile(r"(?:\bpop\(|\bdel\b[^\n]{0,80}\[|\bunsetenv\(|(?<![\w-])-u[ \t]*|--unset[= ]"
                     r"|\bunset(?:[ \t]+(?!['\"]?CUDA_VISIBLE_DEVICES\b)[\w'\"-]+){0,8}+[ \t]+)"
                     r"['\"]?CUDA_VISIBLE_DEVICES\b")  # 지우면 GPU가 모두 보인다(unset A CUDA_VISIBLE_DEVICES도)
GPU_NUM = [re.compile(r"(?<![\w-])(?:-{0,2}device(?:_ids)?[ \t]*=[ \t]*|--device[ \t]+|--gpu(?:[-_]ids?)?(?:[ \t]*=[ \t]*|[ \t]+)"
                      r"|['\"]device['\"][ \t]*:[ \t]*|devices[ \t]*=[ \t]*(?=\[))(\[[^\]\n]{0,200}\]|['\"]?[\d,]+)"),
           re.compile(r"cuda:[ \t]*(\d+)(?![\d.])"),  # 도커 태그 cuda:12.4.1은 빼고
           re.compile(r"(?:\.cuda|\.to|set_device)\([ \t]*['\"]?(?:cuda:)?(\d+)"),
           re.compile(r"device\([ \t]*['\"]cuda['\"][ \t]*,[ \t]*(\d+)")]
GPU_READS = {"rg", "awk", "echo", "printf", "git", "gh", "sed", "egrep", "fgrep", "zgrep", "zcat", "less", "more", "diff",
             "patch"}  # 명령 글에 GPU 번호가 있어도 GPU를 고르지 않는 명령(READS와 함께, 이름=값 · 감싸기 뒤 명령 자리로 본다)
GPU_SELF = re.compile(r"""%[sd]|\$\{?CUDA_VISIBLE_DEVICES(?::?-0?)?\}?"""
                      r"""|os\.environ(?:\.get\(|\[)[ \t]*['"]?CUDA_VISIBLE_DEVICES(?:['"][^)\]\n]*[)\]])?""")
PYTHON = re.compile(r"python[\d.]*")


def gpu_value(v: str) -> bool:
    """CUDA_VISIBLE_DEVICES 값이 0 · 빈 값 밖(변수 포함)인가. 값 전체가 자기 참조($CUDA_VISIBLE_DEVICES · environ.get(…)) 하나나
    %s 하나면 기록 줄로 본다"""
    v = v.strip().rstrip(",)}").strip().strip("'\"{} ")
    return v not in ("0", "") and not GPU_SELF.fullmatch(v)


def gpu_hit(text: str) -> bool:
    """CUDA_VISIBLE_DEVICES를 0 · 빈 값이 아닌 값으로 바꾸거나 지우는 것, device= · --device · device_ids= · cuda:N · .cuda(N) ·
    set_device(N) · device("cuda", N)의 글자 그대로 값에 1 ~ 9가 든 것(변수 값은 못 본다)"""
    return (any(gpu_value(v) for rx in GPU_SET for v in rx.findall(text)) or bool(GPU_DEL.search(text))
            or any(re.search("[1-9]", v) for rx in GPU_NUM for v in rx.findall(text)))


def gpu_reads(words: list) -> bool:
    """GPU를 고르지 않는 토막: 읽기 · 글 도구(이름=값 · 감싸기 뒤 명령 자리로), -exec 뒤도 그런 find"""
    i = command_at(words)
    c = name_of(words[i]) if i < len(words) else ""
    if c == "find":
        return all(name_of(words[k + 1]) in READS | GPU_READS for k in range(i, len(words) - 1)
                   if words[k].startswith(("-exec", "-ok")))
    return reads_only(words) or c in READS | GPU_READS


def gpu_env(q) -> bool:
    """명령 글(맨 겹 토막마다, here-doc 본문 포함). 읽기 · GPU_READS 토막은 빼되, 같은 명령에서 돌리는 스크립트를 쓰거나(cat > x.py
    <<EOF … python x.py) 파이프로 실행기에 넘기면(cat <<EOF | python -) 본다. 그리고 실행하는 스크립트(# 주석 줄 빼고)"""
    segs = walked(q)
    ran = {os.path.basename(w) for s in segs if s.run for w in s.words if w.lower().endswith(SCRIPTS)}
    top = [s for s in segs if s.depth == 0]
    feeds = [False] * (len(top) + 1)  # 뒤에 | 로 이어진 토막 중 실행기가 있음
    for k in range(len(top) - 2, -1, -1):
        feeds[k] = top[k + 1].pipe and (top[k + 1].run or feeds[k + 1])
    for k, s in enumerate(top):
        if not gpu_reads(s.words) or feeds[k] or any(os.path.basename(o) in ran for o in s.outs):
            if gpu_hit(s.raw) or any(gpu_hit(b) for b in s.bodies):
                return True
    return any(gpu_hit("\n".join(x for x in t.splitlines() if not x.lstrip().startswith("#"))) for t in scripts(q))


# 켜고 끄는 규칙(기본 모두 켬). 도구 이름은 훅 입력의 tool_name(2.1.339에는 Grep · Glob · MultiEdit · WebFetch가 없다)
RULES = [
    {"id": "git_push", "name": "git push 막기", "tools": ["Bash"], "why": "푸시는 그때마다 사용자가 확인한다",
     "words": {("git", "push"), ("git", "lfs", "push")}},
    {"id": "download", "name": "내려받기 · 설치 막기", "tools": ["Bash"], "why": "내려받기 · 설치는 그때마다 사용자가 확인한다",
     "words": {"curl", "wget", "npx", "uvx", "hf", "huggingface-cli", "uv run --with", ("uv", "add"), ("uv", "sync"),
               ("uv", "tool", "install"), ("conda", "install"), ("mamba", "install"),
               *((p, s) for p in ("pip", "pip3") for s in ("install", "download")),
               *(("npm", s) for s in ("install", "i", "add", "ci", "it")),
               *(("git", s) for s in ("clone", "fetch", "pull")), *(("git", "lfs", s) for s in ("clone", "fetch", "pull"))}},
    {"id": "kill_pid", "name": "kill로 프로세스 끄기 막기", "tools": ["Bash"],
     "why": "다른 사람의 프로세스를 끄지 않게(자기 작업을 끌 때만 잠깐 끈다)", "words": {"kill"}},
    {"id": "write_outside", "name": "등록 안 된 폴더에 쓰기 막기", "tools": ["Write", "Edit", "NotebookEdit"],
     "why": "다른 작업 폴더를 고치지 않게(임시 파일도 작업 폴더 안에). 셸로 쓰는 것은 못 본다", "check": outside},
    {"id": "paid_api", "name": "유료 API 부르기 막기", "tools": ["Bash"], "why": "유료 API는 사전 승인", "check": paid},
    {"id": "env_read", "name": ".env 읽기 막기", "tools": ["Read", "Bash"], "why": "키가 대화(Anthropic 서버)로 올라가지 않게",
     "check": env_file},
    {"id": "nested_claude", "name": "세션 안에서 claude · agy 띄우기 막기", "tools": ["Bash"],
     "why": "안에서 띄운 claude · agy는 이 훅 · 막는 명령을 거치지 않고 구독 사용량을 쓴다", "check": nested},
    {"id": "skill_slash", "name": "막은 슬래시 명령을 Skill 도구로 부르기 막기", "tools": ["Skill"],
     "why": "모델 · 설정 · 로그인을 바꾸거나 비용 · 예약이 드는 명령(화면에서 막는 슬래시 명령과 같은 목록)", "check": skill},
    {"id": "data_ro", "name": "data1 ~ data4 쓰기 막기", "tools": ["Bash"],
     "why": "GPU 서버 공용 디스크(다른 사람 자료 · 원본)는 읽기만. 셸 쓰기의 대상 자리를 본다(프로그램 안의 쓰기는 못 본다)",
     "check": data_ro},
    {"id": "gpu_env", "name": "GPU 0 밖 지정 막기", "tools": ["Bash"],
     "why": "GPU 서버는 GPU 0만(다른 GPU는 다른 작업이 쓴다). 명령과 실행하는 스크립트의 GPU 번호를 본다", "check": gpu_env},
]
SPECIAL = {"bad_input": ("입력 모양 검사", "도구 입력 모양이 달라 상황판이 막았습니다"),
           "unknown_tool": ("모르는 도구", "상황판이 모르는 Antigravity 도구라 막았습니다(GPU 서버 실측 뒤 허용 목록에 더함)"),
           "late": ("판단 늦음", "상황판 판단이 늦어 막았습니다(시간 초과)"),
           "error": ("판단 오류", "상황판 판단 · 기록에 실패해 막았습니다. 이 턴은 멈춥니다"),
           "flow_broken": ("흐름 규칙 파일 고장", "흐름 규칙 파일 고장")}  # 이유 글 뒤에 오류를 붙인다(judge)


# 흐름 규칙(workflows/<흐름>/hooks.json, 조각 7 · 11) ----------------------------------------
# 칸은 위 RULES와 같고(id · name · tools · words · check · why) check 종류마다 칸이 하나 붙는다(protect: paths, only: allow).
# tools의 "*"는 모든 도구. 붙는 차례: 흐름 세션(meta flow) 또는 작업 폴더가 workflows/<흐름>/ 안인 세션(Policy.flows_of). 켜고 끄기 없음
READS = {"ls", "cat", "head", "tail", "wc", "stat", "file", "du", "cd", "grep"}  # 보호 폴더를 건드려도 되는 명령(읽기만)
GIT_READS = {"log", "show", "status", "diff", "blame", "ls-files", "rev-parse", "grep"}
FIND_WRITES = ("-delete", "-exec", "-ok", "-fprint", "-fls")  # 앞부분 맞춤(-execdir · -okdir · -fprintf · -fprint0도)
GIT_RUNS = ("-c", "--config-env", "-O", "--open-files-in-pager", "--ext-diff", "--textconv")  # 앞부분 맞춤: 명령을 띄우는 git 옵션


def reads_only(words: list) -> bool:
    """토막 하나가 읽기 목록의 명령인가: 첫 낱말이 READS, 쓰는 옵션이 없는 find, 하위 명령이 GIT_READS인 git(--output 없이,
    설정 값 · 페이저 · 외부 diff로 명령을 띄우는 옵션 GIT_RUNS 없이). 빈 토막은 참"""
    names = [name_of(w) for w in words]
    if not names or names[0] in READS:
        return True
    if names[0] == "find":
        return not any(w.startswith(FIND_WRITES) for w in names)
    if names[0] == "git":
        j = skip_to(names, GIT_VALUE)[1]
        return j < len(names) and names[j] in GIT_READS and not any(w.startswith(("--output", *GIT_RUNS)) for w in names)
    return False


def make_protect(paths):
    """check 'protect'(조각 7): 보호 폴더(paths, 절대 경로) 쓰기 막기. 파일 도구는 대상의 실제 경로가 보호 폴더 안이면 막는다.
    Bash는 낱말(= 뒤쪽 · 짧은 옵션에 붙은 -o<경로>도) 중 하나라도 실제 경로가 보호 폴더 안이거나 보호 폴더의 조상이면(cd <조상> 뒤
    상대 경로 · 조상째 지우기), 모든 토막이 읽기 목록이고 명령 글에 >가 없을 때만 허용. 쓰기 낱말 목록이 아니라 읽기 목록이라
    셸 안 프로그램의 쓰기(python x.py --out <보호>/y)도 막힌다. 변수 · 글롭은 풀지 못한다"""
    if not (isinstance(paths, list) and paths and all(
            isinstance(p, str) and p and "\0" not in p and (p.startswith("/") or os.path.isabs(p)) for p in paths)):
        raise ValueError("paths는 절대 경로 목록(비지 않음)")
    real = [os.path.realpath(p) for p in paths]  # 보호 폴더가 링크여도 실제 경로로 견준다

    def kept(path: str, cwd: str) -> bool:  # 풀지 못한 경로(NUL 등)는 막는 쪽으로
        got = resolve(path, cwd)
        return got is None or any(inside(got, p) or inside(p, got) for p in real)

    def parts(w: str) -> list:
        return w.split("=") + ([w[2:]] if w[:1] == "-" and w[1:2] not in ("-", "") and len(w) > 2 else [])

    def protect(q) -> bool:
        if q.tool != "Bash":
            raw = q.inp.get("file_path", q.inp.get("notebook_path"))
            return isinstance(raw, str) and kept(raw, q.cwd)
        cmd = q.inp.get("command")
        # ponytail: 낱말마다 실제 경로를 푼다(파일 시스템 조회). 아주 긴 명령은 판단이 늦어 late로 막힌다(안전 쪽). 필요하면 낱말 수 상한
        if not isinstance(cmd, str) or not any(kept(p, q.cwd) for p in {p for seg in q.segs for w in seg for p in parts(w)}):
            return False
        return ">" in cmd or not all(reads_only(seg) for seg in q.segs)

    return protect


def glob_ok(rel: str, globs) -> bool:
    """'/'로 나눈 조각 수까지 같게, 조각마다 fnmatchcase(대소문자 구분, *는 /를 넘지 않음)로 글롭 하나에 맞는가"""
    parts = rel.split("/")
    return any(len(g) == len(parts) and all(fnmatch.fnmatchcase(p, x) for p, x in zip(parts, g))
               for g in (g.split("/") for g in globs))


def make_only(allow):
    """check 'only'(조각 11): allow = {도구: [작업 폴더 기준 글롭]}. 도구가 allow에 없거나, file_path를 훅 입력의 cwd 기준
    실제 경로로 푼 것이 작업 폴더(q.work의 첫 폴더) 안에서 글롭 하나에 맞지 않으면 막는다(참)"""
    ok = isinstance(allow, dict) and allow and all(
        isinstance(k, str) and isinstance(v, list) and v and all(
            isinstance(g, str) and "\\" not in g and all(p not in ("", ".", "..") for p in g.split("/")) for g in v)
        for k, v in allow.items())
    if not ok:
        raise ValueError("allow는 {도구: [작업 폴더 기준 글롭]}(비지 않음, 절대 경로 · .. · 역슬래시 없이)")

    def only(q) -> bool:
        globs, raw = allow.get(q.tool), q.inp.get("file_path")
        if globs is None or not isinstance(raw, str) or "\0" in raw or not q.work:  # NUL: PC는 realpath가 예외 없이 지난다
            return True
        real, root = resolve(raw, q.cwd), q.work[0]
        if real is None or real == root or not inside(real, root):
            return True
        return not glob_ok(os.path.relpath(real, root).replace(os.sep, "/"), globs)

    return only


FLOW_CHECKS = {"protect": ("paths", make_protect), "only": ("allow", make_only)}  # check 종류 -> (붙는 칸, 검사 함수 만들기)
FLOW_KEYS = {"id", "name", "tools", "words", "check", "why"}


def flow_rule(x, seen: set) -> dict:
    """hooks.json의 규칙 하나를 모양 검사하고 RULES와 비슷한 꼴로(words는 집합, check는 종류 글 그대로 + 붙는 칸,
    검사 함수는 test). 어긋나면 ValueError"""
    text = lambda v: isinstance(v, str) and bool(v) and "\0" not in v  # noqa: E731
    if not isinstance(x, dict):
        raise ValueError("규칙은 객체여야 합니다")
    kind = x.get("check")
    extra = FLOW_CHECKS[kind][0] if isinstance(kind, str) and kind in FLOW_CHECKS else None
    if set(x) - FLOW_KEYS - {extra}:
        raise ValueError(f"모르는 칸: {', '.join(sorted(map(str, set(x) - FLOW_KEYS - {extra})))[:80]}")
    if not all(text(x.get(k)) for k in ("id", "name", "why")):
        raise ValueError("id · name · why는 비지 않은 글")
    if x["id"] in seen:
        raise ValueError(f"겹치는 id: {x['id'][:40]}")
    if not (isinstance(x.get("tools"), list) and x["tools"] and all(text(t) for t in x["tools"])):
        raise ValueError("tools는 비지 않은 글 목록")
    if ("words" in x) == ("check" in x):
        raise ValueError("words와 check 중 하나만")
    out = {k: x[k] for k in ("id", "name", "tools", "why")}
    if "words" in x:
        words = x["words"]
        if not (isinstance(words, list) and words and all(
                isinstance(w, str) and w or isinstance(w, list) and w and all(isinstance(p, str) and p for p in w)
                for w in words)):
            raise ValueError("words는 낱말 또는 낱말 목록의 목록")
        out["words"] = {w if isinstance(w, str) else tuple(w) for w in words}
    elif extra is None:
        raise ValueError(f"모르는 check 종류: {str(kind)[:40]}")
    else:
        out |= {"check": kind, extra: x.get(extra), "test": FLOW_CHECKS[kind][1](x.get(extra))}
    seen.add(x["id"])
    return out


def load_flow_rules(root: Path) -> dict:
    """<root>/<흐름>/hooks.json -> {흐름: {"rules": [...], "broken": 이유 또는 None}}. 상황판이 뜰 때 한 번(고치면 다시 띄운다).
    파일이 없는 흐름은 항목이 없다. 단 등록표(flows.FLOWS)에 rules(꼭 있어야 하는 규칙 id)가 있는 흐름은 폴더가 있는데 파일이 없거나
    그 id가 빠지면 고장(규칙 0개로 조용히 돌지 않게). 읽기 · 모양 실패도 고장(규칙 없음 + 이유). 고장이어도 상황판은 뜬다:
    그 흐름이 붙는 턴은 시작 503(turns) · 도는 차례의 도구 호출은 모두 막음(judge) · 그 흐름 실행 시작은 503(flows).
    id는 전체 규칙 · 다른 흐름과도 겹치지 않게. 문구에 경로는 넣지 않는다"""
    root, out, seen = Path(root), {}, {r["id"] for r in RULES} | set(SPECIAL)
    for path in sorted(root.glob("*/hooks.json")):
        name = path.parent.name
        try:
            doc = loads(path.read_text(encoding="utf-8"))
            if not isinstance(doc, list):
                raise ValueError("규칙 목록(JSON 배열)이어야 합니다")
            mine = set(seen)  # 이 파일의 id는 파일이 통째로 맞을 때만 쓴 것으로 친다
            out[name] = {"rules": [flow_rule(x, mine) for x in doc], "broken": None}
            seen = mine
        except OSError:
            out[name] = {"rules": [], "broken": f"{name}/hooks.json: 읽지 못했습니다"}
        except (ValueError, TypeError) as e:
            out[name] = {"rules": [], "broken": clean(f"{name}/hooks.json: {type(e).__name__}: {e}", 200)}
    for name, f in flows.FLOWS.items():
        need = f.get("rules") or ()
        if not need or not (root / name).is_dir() or (out.get(name) or {}).get("broken"):
            continue
        lost = [x for x in need if x not in {r["id"] for r in (out.get(name) or {"rules": []})["rules"]}]
        if name not in out:
            out[name] = {"rules": [], "broken": f"{name}/hooks.json: 없습니다(이 흐름은 규칙 파일이 있어야 합니다: {', '.join(need)})"}
        elif lost:
            out[name] = {"rules": [], "broken": f"{name}/hooks.json: 꼭 있어야 하는 규칙 없음: {', '.join(lost)}"}
    return out


def normalize_hook(hook: dict, engine: str = "claude") -> dict:
    """Antigravity PreToolUse 입력(toolCall)을 상황판 공통 모양(tool_name · tool_input · cwd · tool_use_id)으로"""
    if engine != "agy" or not isinstance(hook, dict):
        return hook
    tc = hook.get("toolCall") if isinstance(hook.get("toolCall"), dict) else (
        hook.get("tool_call") if isinstance(hook.get("tool_call"), dict) else None)
    raw_name = (tc.get("toolName") or tc.get("name")) if tc else hook.get("tool_name")
    if tc is not None:
        raw_args = tc["args"] if "args" in tc else (tc["arguments"] if "arguments" in tc else tc.get("input"))
    else:
        raw_args = hook.get("tool_input")
    spec = turns.AGY_TOOL_MAP.get(raw_name) if isinstance(raw_name, str) else None
    tool_name = spec[0] if spec else raw_name
    if isinstance(raw_args, dict) and spec is not None:
        tool_input = dict(raw_args)
        _, src_keys, dst_key = spec
        if dst_key not in tool_input:
            for k in src_keys:
                if k in tool_input:
                    tool_input[dst_key] = tool_input[k]
                    break
        # 조각 48: 대상 칸이 없거나 이름이 다른 칸 둘이 다른 값이면 agy가 무엇을 돌릴지 몰라 모양 검사에서 막는다.
        # 글로 바꿔 두면 모양 검사가 막고 기록 요약에 받은 칸 이름이 남는다(GPU 서버 실측 때 실제 칸 이름을 보려고)
        if len({json.dumps(raw_args[k], sort_keys=True, default=str) for k in {*src_keys, dst_key} if k in raw_args}) != 1:
            tool_input = json.dumps(raw_args, ensure_ascii=False, default=str)[:300]
    else:
        tool_input = raw_args
    ctx_obj = hook.get("context") if isinstance(hook.get("context"), dict) else {}
    if "cwd" in hook:
        cwd = hook["cwd"]
    elif "cwd" in ctx_obj:
        cwd = ctx_obj["cwd"]
    elif isinstance(raw_args, dict) and "Cwd" in raw_args:
        cwd = raw_args["Cwd"]
    elif isinstance(hook.get("workspacePaths"), list) and hook["workspacePaths"]:
        cwd = hook["workspacePaths"][0]
    else:
        cwd = ""
    tid = hook.get("tool_use_id") or (tc.get("id") or tc.get("tool_use_id") if tc else None) or hook.get("stepId") or hook.get("step_id")
    mode = hook.get("permission_mode") or hook.get("mode") or ctx_obj.get("mode")
    agent = hook.get("agent_type") or ctx_obj.get("agent_type")
    out = {"tool_name": tool_name, "tool_input": tool_input, "cwd": cwd, "agy_tool": raw_name}
    if tid is not None:
        out["tool_use_id"] = tid
    if mode is not None:
        out["permission_mode"] = mode
    if agent is not None:
        out["agent_type"] = agent
    return out


def shape_ok(hook: dict) -> bool:
    inp = hook.get("tool_input")
    return (isinstance(hook.get("tool_name"), str) and isinstance(inp, dict)
            and all(isinstance(v, str) for k, v in [*inp.items(), *hook.items()] if k in FIELDS))


def decide(hook: dict, on: dict, work: list, flow=(), engine: str = "claude") -> dict | None:
    """켜진 규칙을 차례로 보고 처음 맞은 규칙, 그다음 그 차례에 붙은 흐름 규칙(flow, 늘 켜짐). 하나라도 막으면 막는다.
    모양 검사를 지난 훅 입력만 받는다"""
    inp, tool = hook["tool_input"], hook["tool_name"]
    segs = segments(inp["command"]) if tool == "Bash" and isinstance(inp.get("command"), str) else []
    q = SimpleNamespace(tool=tool, inp=inp, cwd=hook.get("cwd") or "", mode=hook.get("permission_mode"), segs=segs,
                        found=scan(segs), work=work, engine=engine)
    for r in RULES:
        if on.get(r["id"]) and tool in r["tools"] and (r["words"] & q.found if "words" in r else r["check"](q)):
            return r
    for r in flow:
        if (tool in r["tools"] or "*" in r["tools"]) and (r["words"] & q.found if "words" in r else r["test"](q)):
            return r
    return None


def clean(v, n: int) -> str:
    """기록 글 칸: 짝 없는 서로게이트 -> '?', 제어 문자 -> 빈칸, n자까지(sqlite3는 서로게이트가 섞이면 쓰기가 실패한다)"""
    return CTRL.sub(" ", LONE.sub("?", "" if v is None else str(v)[:n]))


def summary(tool, inp, cwd: str) -> str:
    """기록 요약: Bash는 명령, 파일 도구는 실제 경로, 그 밖은 입력 JSON(clean이 300자로 자른다)"""
    if not isinstance(inp, dict):
        return repr(inp)[:300]
    raw = inp.get("file_path", inp.get("notebook_path"))
    if tool == "Bash" and isinstance(inp.get("command"), str):
        return inp["command"]
    if tool in ("Read", "Write", "Edit", "NotebookEdit") and isinstance(raw, str):
        return resolve(raw, cwd) or raw
    return json.dumps(inp, ensure_ascii=False, default=str)[:300]


# 기록 · 소켓 ---------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS hook_events(id INTEGER PRIMARY KEY, t TEXT, session TEXT, turn TEXT, agent TEXT, tool TEXT,
  tool_use_id TEXT, summary TEXT, decision TEXT, rule TEXT, later TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS hook_events_tool_use_id ON hook_events(tool_use_id);
CREATE TABLE IF NOT EXISTS rule_changes(id INTEGER PRIMARY KEY, t TEXT, rule TEXT, enabled INTEGER);
"""


class Handler(socketserver.BaseRequestHandler):
    """훅 연결 하나: 한 줄 읽기(받은 때부터 ANSWER_S 전체 마감, 8MiB까지) -> 판단 · 기록 -> 답 한 줄"""

    def handle(self):
        t0, conn, data = time.monotonic(), self.request, bytearray()
        try:
            while True:
                left = t0 + ANSWER_S - time.monotonic()
                if left <= 0:
                    return  # 답 없이 닫는다: 훅은 막힘으로 받는다(기록 없음)
                conn.settimeout(left)
                chunk = conn.recv(1 << 16)
                data += chunk
                if not chunk or len(data) > MAX_Q:
                    return
                if b"\n" in chunk:
                    break
        except OSError:
            return
        try:
            reply = self.server.policy.judge(bytes(data), t0)
        except Exception:  # noqa: BLE001  어떤 예외도 막힘 답
            reply = {"allow": False, "reason": SPECIAL["error"][1]}
        with contextlib.suppress(OSError):  # 훅이 이미 끝났으면(마감 · 중지) 무시
            conn.sendall(json.dumps(reply).encode() + b"\n")


class Policy:
    """규칙 켜짐 상태(메모리, 호출마다 봄) · 기록 DB(쓰기 연결 1개 + 잠금) · 훅 소켓 · 턴 맥락 등록(표지 -> 턴)"""

    def __init__(self, var: Path, work_dirs: list):
        self.db_path, self.run = var / "dash.sqlite", var / "run"
        self.work = [os.path.realpath(d) for d in work_dirs]
        self.turns: dict = {}  # 표지 -> 턴 맥락(Runner._turn이 claude를 띄운 직후 등록, 끝나면 지움)
        self.addr = self.server = None
        self.lock = threading.Lock()
        self._hooks_lock = threading.Lock()
        self.flows = load_flow_rules(turns.WORKFLOWS)  # 흐름 규칙(뜰 때 한 번 읽는다. 바꾸려면 저장소에서 고쳐 다시 띄운다)
        self.flow_of = lambda rid: None  # 흐름 실행 id -> 흐름 이름(flows.Runs가 만들 때 잇는다)
        try:  # 깨짐 · 권한 · 그 자리에 폴더: 기록할 수 없으면 모든 호출이 막혀 뜨는 의미가 없다
            self.db = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None, timeout=1)
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            self.state = {r["id"]: (True, None) for r in RULES}  # 규칙 -> (켬, 바꾼 시각). 바꾼 기록의 마지막 줄이 지금 상태
            self.last = None
            for i, t, rule, on in self.db.execute("SELECT id, t, rule, enabled FROM rule_changes ORDER BY id"):
                if rule in self.state:  # 코드에 없는 규칙의 줄은 무시
                    self.state[rule], self.last = (bool(on), t), {"id": i, "t": t, "rule": rule, "on": bool(on)}
        except sqlite3.Error as e:
            raise RuntimeError(f"기록 DB(var/{self.db_path.name})를 열지 못했습니다: {e}") from e

    # 소켓(lifespan) ---------------------------------------------------------------
    def open(self) -> None:
        try:
            if UNIX:
                path = self.run / "hook.sock"
                if path.is_socket():  # 비정상 종료 뒤 남은 소켓(uvicorn 1개 규칙에 기댐). 소켓이 아닌 파일이면 아래에서 실패
                    path.unlink()
                server = socketserver.ThreadingUnixStreamServer(str(path), Handler)
                os.chmod(path, 0o600)  # 서비스 UMask와 같은 값을 코드에서도(var/run 700은 조각 1)
                self.addr = f"unix:{path}"
            else:
                server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
                self.addr = f"tcp:127.0.0.1:{server.server_address[1]}"
        except OSError as e:  # 경로가 sun_path 108바이트를 넘음 · 권한 · 그 자리에 다른 파일
            raise RuntimeError(f"훅 소켓을 열지 못했습니다: {e}") from e
        # ponytail: 연결마다 스레드(상한 없음). 연결은 ANSWER_S 안에 끝나고 같은 계정 세션의 고의만 몰리게 할 수 있다. 필요하면 세마포어
        server.daemon_threads, server.policy, self.server = True, self, server
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()

    def close(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            if UNIX:
                with contextlib.suppress(OSError):
                    (self.run / "hook.sock").unlink()
        self.db.close()

    # 턴 설정 파일 ------------------------------------------------------------------
    def deny_rules(self) -> list:
        """고정 거부 목록(저장소 claude_settings.json). 규칙은 절대 경로 글자로 맞춰 보므로 적힌 저장소 자리(REPO)를 실제 자리로
        바꾸고, 목록에 없는 자리에 둔 상태 폴더(AGENT_DASH_VAR, 토큰 · API 키)는 읽기 · 고치기 · 셸 접근 거부를 더한다"""
        raw = loads(turns.SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]
        repo, var = ("/" + p.as_posix().lstrip("/") for p in (DASH.parent, self.run.parent))
        rules = [r.replace("/" + REPO, "/" + repo) for r in raw]
        return rules if f"Read(/{var}/**)" in rules else [*rules, f"Read(/{var}/**)", f"Edit(/{var}/**)",
                                                          f"Bash(*{var.lstrip('/')}*)"]

    def settings_file(self, token: str, key: Path | None = None) -> Path:
        """var/run/settings-<표지>.json = 저장소 claude_settings.json + 훅 항목(ASCII JSON). 못 쓰면 예외(claude를 띄우지 않음).
        key(API 키 세션의 키 파일)가 있을 때만 apiKeyHelper: 키 파일을 읽어 내는 명령이라 키 값은 이 파일 · claude 인자 ·
        환경에 없다(구독 세션에는 이 칸이 없다, docs/api_keys.md)"""
        data = loads(turns.SETTINGS.read_text(encoding="utf-8"))
        data["permissions"]["deny"] = self.deny_rules()
        cmd = shell_line([sys.executable, "-I", "-S", str(GATE), self.addr, token]) + TAIL
        data |= {"disableAllHooks": False,  # 작업 폴더 설정의 훅 끄기를 덮는다
                 "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
                     {"type": "command", "command": cmd, "timeout": HOOK_S, "onFailure": "block"}]}]}}
        if key:
            data["apiKeyHelper"] = shell_line([sys.executable, "-I", "-S", "-c", KEY_READ, str(key)])
        path = self.run / f"settings-{token}.json"
        path.write_text(json.dumps(data, indent=1), encoding="ascii")
        return path

    def agy_settings_file(self, token: str) -> Path:
        """var/run/agy-settings-<표지>.json = 저장소 claude_settings.json의 거부 목록을 Antigravity action(target) 꼴로"""
        deny = []
        for rule in self.deny_rules():
            if rule.startswith("Bash(") and rule.endswith(")"):
                rx = "".join(".*" if c == "*" else re.escape(c) for c in rule[5:-1])
                deny.append(f"command(regex:{rx})")
            elif rule.startswith("Read(") and rule.endswith(")"):
                t = rule[5:-1]
                deny.append(f"read_file({t[1:] if t.startswith('//') else t})")
            elif rule.startswith("Edit(") and rule.endswith(")"):
                t = rule[5:-1]
                deny.append(f"write_file({t[1:] if t.startswith('//') else t})")
        path = self.run / f"agy-settings-{token}.json"
        path.write_text(json.dumps({"permissions": {"deny": deny}}, indent=1), encoding="ascii")
        return path

    def ensure_agy_hooks(self, work_dir: str) -> Path:
        """Antigravity 턴 전용: <work_dir>/.agents/hooks.json에 agent_dash_gate(SessionStart + PreToolUse) 원자적 병합"""
        path = Path(work_dir) / ".agents" / "hooks.json"
        cmd = shell_line([sys.executable, "-I", "-S", str(GATE), "--agy"])
        entry = {
            "enabled": True,
            "SessionStart": [{"hooks": [{"type": "command", "command": cmd, "timeout": HOOK_S}]}],
            "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": cmd, "timeout": HOOK_S}]}],
        }
        with self._hooks_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                doc = loads(path.read_text(encoding="utf-8"))
                if not isinstance(doc, dict):
                    raise ValueError(".agents/hooks.json이 객체가 아닙니다")
            else:
                doc = {}
            if doc.get("agent_dash_gate") != entry:
                doc["agent_dash_gate"] = entry
                tmp = path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                os.replace(tmp, path)
        return path

    # 흐름 규칙 -------------------------------------------------------------------------
    def flows_of(self, m: dict) -> list:
        """세션 meta -> 이 차례에 붙는 흐름 이름(규칙 파일이 없는 흐름도): (가) 흐름 세션(meta flow = 실행 id)의 흐름,
        (나) 작업 폴더가 workflows/<이름>/ 안인 흐름. (가)가 있어 작업 폴더가 흐름 폴더 밖인 흐름 차례(조각 11 프로젝트 폴더)에도 붙는다"""
        names = {self.flow_of(m["flow"]) if m.get("flow") else None, turns.first_under(m.get("work_dir"), turns.WORKFLOWS)}
        return sorted(n for n in names if isinstance(n, str))

    def flow_problem(self, m: dict) -> str | None:
        """이 세션의 턴에 붙을 흐름 규칙 파일이 깨졌으면 문구(턴 시작 503)"""
        return next((f"흐름 규칙 고장: {self.flows[n]['broken']}" for n in self.flows_of(m)
                     if n in self.flows and self.flows[n]["broken"]), None)

    def flows_view(self) -> list:
        """GET /api/rules의 flows 칸(읽기 전용): 흐름마다 규칙과 고장 이유"""
        return [{"flow": n, "broken": f["broken"],
                 "rules": [{k: r[k] for k in ("id", "name", "tools", "why")} for r in f["rules"]]}
                for n, f in sorted(self.flows.items())]

    # 판단 · 기록 ---------------------------------------------------------------------
    def on(self) -> dict:
        return {k: v[0] for k, v in self.state.items()}

    @contextlib.contextmanager
    def _locked(self):
        """쓰기 잠금(1초까지 기다림) 안의 쓰기 연결"""
        if not self.lock.acquire(timeout=1):
            raise TimeoutError("기록 쓰기 잠금을 1초 안에 얻지 못했습니다")
        try:
            yield self.db
        finally:
            self.lock.release()

    def _write(self, sql: str, args: tuple) -> int:
        """쓰기 한 번. 새 줄 id"""
        with self._locked() as db:
            return db.execute(sql, args).lastrowid

    def record(self, ctx, agent, tool, tid, text, decision: str, rule) -> int:
        return self._write("INSERT INTO hook_events(t, session, turn, agent, tool, tool_use_id, summary, decision, rule) "
                           "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (now_iso(), clean(ctx.session, 32), clean(ctx.token, 16), clean(agent, 100), clean(tool, 100),
                            clean(tid, 100), clean(text, 300), decision, rule))

    def judge(self, data: bytes, t0: float) -> dict:
        """질의 한 줄 -> 답. 모르는 표지는 기록 없이 막음. 판단 예외 · 기록 실패면 막고 그 턴을 멈춘다(턴 맥락의 fail)"""
        try:
            q = loads(data)
            ctx = self.turns.get(q.get("turn")) if isinstance(q, dict) and isinstance(q.get("turn"), str) else None
        except ValueError:
            ctx = None
        if ctx is None:  # 끝난 턴 · 재시작 전 턴 · 거짓 질의
            return {"allow": False, "reason": "상황판이 모르는 턴입니다(끝난 턴 · 재시작 전 턴). 막았습니다"}
        engine = q.get("engine") if isinstance(q, dict) and isinstance(q.get("engine"), str) else "claude"
        hook_raw = q["hook"] if isinstance(q.get("hook"), dict) else {}
        hook = normalize_hook(hook_raw, engine)
        tid, agent = hook.get("tool_use_id"), hook.get("agent_type")
        if engine == "agy" and not agent:
            agent = "agy"
        if isinstance(tid, str):
            ctx.asked.add(tid)  # 판단 · 기록보다 먼저: 기록이 실패해 막혀도 빠짐 헛경보가 나지 않게
        hit, rule, error = None, None, None
        # 흐름 차례(턴 맥락의 flow): 그 흐름의 규칙을 더 보고, 등록 폴더는 그 세션의 작업 폴더 하나(턴 맥락의 work)
        names = getattr(ctx, "flow", None)
        got = [self.flows[n] for n in ([names] if isinstance(names, str) else names or ()) if n in self.flows]
        broken = next((f["broken"] for f in got if f["broken"]), None)
        flow = [r for f in got for r in f["rules"]]
        try:
            if not shape_ok(hook):
                rule = "bad_input"
            elif broken:  # 고장 난 흐름 규칙 파일: 그 흐름 차례의 도구 호출은 모두 막는다
                rule = "flow_broken"
            elif engine == "agy" and hook.get("agy_tool") not in turns.AGY_TOOL_MAP.keys() | turns.AGY_READS:
                rule = "unknown_tool"  # 조각 48: 표에 없는 agy 도구(날 이름 Bash 등 포함)는 상황판 규칙을 모두 비켜 간다
            else:
                try:
                    hit = decide(hook, self.on(), getattr(ctx, "work", None) or self.work, flow, engine)
                except Exception as e:  # noqa: BLE001
                    rule, error = "error", e
                rule = hit["id"] if hit else rule
            tool = hook.get("tool_name")
            row = self.record(ctx, agent, tool, tid, summary(tool, hook.get("tool_input"), hook.get("cwd") or ""),
                              "deny" if rule else "allow", rule)
            if rule is None and time.monotonic() - t0 > ANSWER_S:  # 늦은 허용: 훅은 이미 마감으로 막았을 수 있다
                self._write("UPDATE hook_events SET decision = 'deny', rule = 'late' WHERE id = ?", (row,))
                rule = "late"
        except Exception as e:  # noqa: BLE001  기록 실패(잠금 1초 초과 포함)
            rule, error = "error", e
        if error is not None:
            ctx.fail(f"상황판 판단 · 기록에 실패해 도구 호출을 막고 턴을 멈췄습니다: {error!r}")
            return {"allow": False, "reason": SPECIAL["error"][1]}
        if rule is None:
            return {"allow": True}
        name, reason = (hit["name"], f"상황판 규칙 '{hit['name']}'에 막혔습니다: {hit['why']}. "
                        "다른 모양으로 우회하지 말고 막힌 명령과 이유를 답에 적으세요") if hit else SPECIAL[rule]
        if rule == "flow_broken":
            reason = f"{reason}: {broken}"
        if isinstance(tid, str):  # 읽기 스레드가 결과 줄 앞에 막힘 줄을 적는다
            ctx.denied[tid] = {"rule": rule, "name": name, "agent": clean(agent, 100)}
        return {"allow": False, "reason": reason}

    def missing(self, ctx, tid: str, tool, inp, cwd: str, ran: bool, agent: str = "") -> None:
        """훅을 거치지 않은 도구 결과 1줄(성공 ran · 오류 error_result). 실패하면 예외(읽기 스레드: claude를 끄고 턴 실패)"""
        self.record(ctx, agent, tool, tid, summary(tool, inp, cwd), "missing", "ran" if ran else "error_result")

    def mark_denied(self, token: str, tid) -> None:
        """훅이 허용한 뒤 고정 규칙 · 자동 판단에 막힌 호출 표시. 실패해도 턴은 그대로(호출은 실행되지 않았다)"""
        if isinstance(tid, str):
            with contextlib.suppress(*DB_ERRORS):
                self._write("UPDATE hook_events SET later = 'denied' WHERE turn = ? AND tool_use_id = ? "
                            "AND decision = 'allow'", (token, tid))

    # 화면 ---------------------------------------------------------------------------
    def set_rule(self, rid: str, on: bool) -> None:
        """기록이 된 뒤에만 메모리 상태를 바꾼다(실패하면 예외 · 상태 그대로). 모든 세션의 다음 호출부터"""
        t = now_iso()
        with self._locked() as db:  # 한 잠금 안에서: 동시에 바꿔도 지금 판단(메모리)과 재시작 뒤 상태(DB 마지막 줄)가 같다
            i = db.execute("INSERT INTO rule_changes(t, rule, enabled) VALUES(?, ?, ?)", (t, rid, int(on))).lastrowid
            self.state[rid], self.last = (on, t), {"id": i, "t": t, "rule": rid, "on": on}

    def rules_view(self) -> list:
        return [{"id": r["id"], "name": r["name"], "tools": r["tools"], "why": r["why"], "on": self.state[r["id"]][0],
                 "changed_t": self.state[r["id"]][1]} for r in RULES]

    def fixed(self) -> list:
        """고정 거부 규칙(저장소 claude_settings.json, 화면은 읽기 전용). 읽지 못하면 빈 목록(턴도 503으로 거절됨)"""
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            return self.deny_rules()
        return []

    def gate_view(self) -> dict:
        """GET /api/sessions의 gate 칸: 꺼진 규칙 · 마지막 변경(메모리에서 만든다)"""
        names = {r["id"]: r["name"] for r in RULES}
        return {"off": [{"rule": k, "name": names[k], "t": t} for k, (on, t) in self.state.items() if not on],
                "last": self.last and self.last | {"name": names[self.last["rule"]]}}

    def events(self, after: int, session: str | None, decision: str | None, limit: int) -> list:
        """기록 조회(새것부터). 요청마다 읽기 연결을 따로 연다(WAL이라 쓰기와 서로 기다리지 않음)"""
        sql, args = "SELECT id, t, session, turn, agent, tool, summary, decision, rule, later FROM hook_events WHERE id > ?", [after]
        for col, v in (("session", session), ("decision", decision)):
            if v == "problem":  # 기록 화면 '문제만'(조각 24): 막힘 + 빠짐 + 뒤에서 막힘(조각 48)
                sql += " AND (decision IN ('deny', 'missing') OR later = 'denied')"
            elif v:
                sql, args = f"{sql} AND {col} = ?", [*args, v]
        with contextlib.closing(sqlite3.connect(self.db_path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(f"{sql} ORDER BY id DESC LIMIT ?", (*args, limit))]
