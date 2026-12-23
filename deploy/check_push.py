"""푸시 전 검사: 아직 올리지 않은 것(커밋의 더한 줄 · 메시지 · 작성자, 병합 내용, 브랜치 · 태그 이름, 태그 메시지)에서
저장소에 올리면 안 되는 것을 찾는다

실행: git push가 훅 deploy/hooks/pre-push로 부른다(--pre-push: git이 표준 입력으로 넘긴, 이번에 올리는 ref만.
설치는 docs/usage.md '푸시 전 검사'). 손으로는 python deploy/check_push.py(저장소 · worktree 안 어디서든, 모든 로컬
브랜치 · 태그 · HEAD)
- 127.0.0.1 밖의 IPv4 주소
- 개인 키 머리말 · 토큰 · API 키 모양, 사용자 홈 경로
- 이진 파일(이미지 · 영상 · 가중치 · 문서 · UTF-16 등 내용을 볼 수 없는 파일), UTF-8로 읽을 수 없는 줄. README 화면
  그림 자리 docs/img/ 바로 아래의 PNG만 예외(내용을 볼 수 없으니 넣기 전에 눈으로 확인)
- deploy/push_block.local.txt(git 제외, worktree에 없으면 본 저장소의 것)에 한 줄에 하나씩 적은 문자열: 서버 주소 ·
  계정 · 사람 이름 등. 이 파일이 없거나 막을 문자열이 없으면 실패
- 커밋 작성자 · 커미터의 이름 · 메일도 위 목록으로 본다. deploy/push_author.local.txt(같은 자리 규칙, 없어도 됨)에 한 줄에
  하나씩 적은 메일은 그 두 칸에서 메일 전체가 같을 때만 뺀다(이름과 메시지 · 내용의 같은 글은 그대로 걸림)
찾으면 커밋 · 위치 · 종류만 출력하고(찾은 값도, 걸리는 이름도 출력하지 않음) 종료 코드 1
"""
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

IPV4 = re.compile(r"(?<!\d)(?<!\d\.)(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")  # 문장 끝 마침표는 받고 1.2.3.4.5는 뺀다
# 사용자 홈 아래 이름: 윈도우(글 속 \\ · \/ 꼴도) · Git Bash · WSL · 리눅스 · 맥 · Claude Code 대화 폴더 이름(C--Users-<이름>-… ·
# -home-<이름>-…). 이름 첫 글자가 자리 표시(<사용자> · &lt; · $USER · %USERNAME% · {user} · ... · …) · 문장 부호이거나
# 앞이 글자 · 숫자 · . · ~ · -(상대 경로 · 웹 주소의 호스트 뒤)이면 걸지 않는다
NAME = r"[^\s\\/\"'<>$%{}\[\]()*`|:.…~&,;]"
SECRETS = {
    "개인 키": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "Anthropic 키": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    "GitHub 토큰": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{20,}"),
    "HF 토큰": re.compile(r"hf_[A-Za-z0-9]{30,}"),
    "AWS 키": re.compile(r"AKIA[0-9A-Z]{16}"),
    "Slack 토큰": re.compile(r"xox[abposr]-[A-Za-z0-9-]{10,}"),
    "OpenAI 등 sk- 키": re.compile(r"(?<![\w-])sk-(?!ant-)[A-Za-z0-9_-]{20,}"),
    "Google API 키": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "사용자 홈 경로": re.compile(rf"(?<![A-Za-z0-9])[A-Za-z]:[\\/]+(?i:users)[\\/]+{NAME}"
                            rf"|(?<![\w.~-])(?:/mnt)?/[A-Za-z]/(?i:users)/{NAME}"
                            rf"|(?<![\w.~-])/(?:home|Users)/{NAME}"
                            r"|(?<![\w.~-])(?:[A-Za-z]-)?-(?:home|Users)-[A-Za-z0-9]"),
}
IMG = re.compile(r"docs/img/[^/]+\.png")  # README 화면 그림 자리: 이 폴더 바로 아래 PNG만 이진 파일로 걸지 않는다(이름은 본다)
MARK = "\x01"  # 커밋 머리 줄 표시. 메시지 줄은 앞에 공백 한 칸을 붙여(%w) 이 표시나 diff 머리와 섞이지 않게 한다
NO_BLOCK = "deploy/push_block.local.txt가 없거나 비어 있어 검사하지 않았습니다: 서버 주소 · 계정 · 사람 이름을 한 줄에 하나씩 적는다"


def git(*args: str, cwd: Path | None = None) -> bytes:
    # 대체 개체(git replace)를 따르지 않는다: 푸시는 원래 개체를 올린다
    return subprocess.run(["git", "--no-replace-objects", "-c", "core.quotePath=false", *args], cwd=cwd,
                          capture_output=True, check=True).stdout


def norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()  # 맥에서 만든 NFD 이름도 같은 글자로 본다


def local_list(root: Path, name: str) -> list[str]:
    """deploy/<name>의 줄(빈 줄 · # 주석은 빼고 norm으로). 없으면 빈 목록"""
    path = root / "deploy" / name
    if not path.exists():  # worktree에는 없다: 본 저장소(공용 .git의 부모)의 것
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
        path = Path(common).parent / "deploy" / name
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []  # BOM이 붙어도
    return [norm(w.strip()) for w in lines if w.strip() and not w.strip().startswith("#")]


def main() -> int:
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    blocked = local_list(root, "push_block.local.txt")
    if not blocked:
        print(NO_BLOCK)
        return 2
    own = {f"<{mail}>" for mail in local_list(root, "push_author.local.txt")}  # 커밋 작성자 · 커미터 칸에서만 허용하는 메일

    def kinds(text: str) -> list[str]:
        out = []
        if any(ip != "127.0.0.1" and all(int(p) <= 255 for p in ip.split(".")) for ip in IPV4.findall(text)):
            out.append("IPv4 주소")
        out += [f"{kind} 모양" for kind, rx in SECRETS.items() if rx.search(text)]
        low = norm(text)
        out += [f"막는 목록 {i}번째 줄" for i, w in enumerate(blocked, 1) if w in low]
        return out

    def shown(name: str) -> str:  # 이름 자체가 걸리면 이름을 출력하지 않는다
        return "(이름을 가림)" if kinds(name) else name

    hook = sys.argv[1:2] == ["--pre-push"]
    remote = sys.argv[2] if hook and len(sys.argv) > 2 else "origin"  # 훅은 올리는 원격(이름이나 주소)
    found, revs = [], []
    if hook:  # git이 표준 입력으로 넘긴 '<로컬 ref> <sha> <원격 ref> <sha>' 줄만
        for line in sys.stdin.buffer.read().decode("utf-8", "replace").splitlines():
            parts = line.split()
            if len(parts) != 4:
                found.append("훅 입력에 칸이 넷이 아닌 줄(검사하지 못함)")
                continue
            obj, name = parts[1], parts[2].removeprefix("refs/heads/").removeprefix("refs/tags/")
            if not obj.strip("0"):  # 지우기: 올라가는 것이 없다
                continue
            found += [f"(이름을 가림): 올릴 ref 이름에 {k}" for k in kinds(name)]
            while (kind := git("cat-file", "-t", obj, cwd=root).strip()) == b"tag":  # 태그 사슬: 태그마다
                hdr, _, msg = git("cat-file", "tag", obj, cwd=root).partition(b"\n\n")
                obj = hdr.split(b"\n", 1)[0].split()[1].decode()  # 머리 첫 줄 'object <sha>'
                text = b"\n".join(x for x in hdr.split(b"\n") if not x.startswith((b"object ", b"type ")))
                text = (text + b"\n\n" + msg).decode("utf-8", "replace")  # 태그 이름 · 만든 사람 · 메시지
                if "\ufffd" in text or "\0" in text:  # UTF-16 · cp949 메시지 등
                    found.append(f"태그 {shown(name)}: UTF-8로 읽을 수 없는 메시지")
                found += [f"태그 {shown(name)} 메시지: {k}" for k in kinds(text)]
            if kind == b"commit":
                revs.append(obj)
            else:  # 블롭 · 트리를 가리키는 ref: git log가 건너뛴다
                found.append(f"{shown(name)}: 커밋이 아닌 개체(검사하지 못함)")
    else:  # 손: 모든 로컬 브랜치 · 태그 이름과 태그 메시지, 커밋은 떨어진 HEAD에서 만든 것도
        for ref in git("for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/tags",
                       cwd=root).decode("utf-8", "replace").splitlines():
            found += [f"(이름을 가림): 브랜치 · 태그 이름에 {k}" for k in kinds(ref)]
        tags = git("for-each-ref", "--format=%(refname:short)%00%(taggername) %(taggeremail)%0a%(contents)%00",
                   "refs/tags", cwd=root).decode("utf-8", "replace").split("\0")
        for name, body in zip(tags[0::2], tags[1::2]):
            found += [f"태그 {shown(name.strip())} 메시지: {k}" for k in kinds(body)]
        has_head = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=root,
                                  capture_output=True).returncode == 0
        revs = ["--branches", "--tags", *(["HEAD"] if has_head else [])]

    # 원격 추적 ref(refs/remotes/<원격>/*)에서 닿지 않는 커밋: 병합 커밋에만 든 내용도(first-parent), 첫 커밋도(--root)
    # 본다. 지운 파일의 머리는 보되 지운 이진 파일은 걸지 않는다. 이름 바꾸기는 새 파일로 본다(--no-renames)
    log = git("log", *revs, "--not", f"--remotes={remote}",
              "-p", "-U0", "--root", "--no-renames", "--diff-merges=first-parent", "--no-color", "--no-ext-diff",
              "--no-textconv", f"--format={MARK}%h%n%an <%ae>%n%cn <%ce>%n%w(0,1,1)%B", cwd=root) if revs else b""
    commit, head, path, no, deleted = "", 0, None, None, False
    for raw in log.split(b"\n"):
        line = raw.decode("utf-8", "replace")
        if line.startswith(MARK):
            commit, head, path, no = line[1:], 2, None, None
            continue
        if head:
            head -= 1
            at = f"커밋 {commit} 작성자"
            who, _, mail = line.rpartition(" ")  # '이름 <메일>'
            if norm(mail) in own:  # 허용한 메일: 메일 전체가 같을 때만 빼고 이름은 그대로 본다
                line = who
        elif path is None and not line.startswith("diff --git "):
            at = f"커밋 {commit} 메시지"
        elif line.startswith("diff --git "):
            rest = line[len("diff --git a/"):]  # "<경로> b/<경로>"
            half = rest[:(len(rest) - 3) // 2]
            path, no, deleted = (half if rest == f"{half} b/{half}" else rest), None, False
            found += [f"커밋 {commit} {shown(path)}: 파일 이름에 {k}" for k in kinds(path)]
            continue
        elif line.startswith("@@ "):
            no = int(re.search(r"\+(\d+)", line).group(1))
            continue
        elif no is None:  # 파일 머리(mode · index · --- · +++ · Binary files)
            deleted = deleted or line.startswith("deleted file mode")
            if line.startswith("Binary files ") and not deleted and not IMG.fullmatch(path):
                found.append(f"커밋 {commit} {shown(path)}: 이진 파일(내용을 검사할 수 없음)")
            continue
        elif line.startswith("+"):
            at, line, no = f"커밋 {commit} {shown(path)}:{no}", line[1:], no + 1
        else:
            continue
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            found.append(f"{at}: UTF-8로 읽을 수 없는 줄")
        found += [f"{at}: {k}" for k in kinds(line)]
    found = list(dict.fromkeys(found))
    print("\n".join(found) or "이상 없음")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
