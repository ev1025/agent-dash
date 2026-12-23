"""deploy/check_push.py: 올리지 않은 커밋에서 걸러야 할 것을 잡고, 찾은 값 · 걸린 이름은 출력하지 않는지.
훅(--pre-push)은 이번에 올리는 것만 보고, worktree에서도 본 저장소의 막는 목록으로 검사하는지"""
import importlib.util
import os
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "check_push.py"
HOOK = SCRIPT.parent / "hooks" / "pre-push"
IP = ".".join(["10", "20", "30", "40"])  # 이 파일이 검사에 걸리지 않게 조립
needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git이 있어야 함")


def repo(tmp_path):
    def git(*args, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              cwd=cwd or tmp_path, check=True, capture_output=True)

    def run(*args, cwd=None, stdin=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or tmp_path, input=stdin,
                              capture_output=True, text=True, encoding="utf-8")

    git("init", "-q", "-b", "main")
    return git, run


def block(tmp_path, data: bytes = "비밀단어\n".encode("utf-8")):
    path = tmp_path / "deploy" / "push_block.local.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


@needs_git
def test_check_push(tmp_path):
    git, run = repo(tmp_path)
    (tmp_path / "ok.md").write_text("접속은 127.0.0.1:8000, 버전 2.1.339\n", encoding="utf-8")
    git("add", "ok.md")
    git("commit", "-qm", "처음")
    r = run()
    assert r.returncode == 2 and "push_block" in r.stdout  # 막는 목록이 없으면 검사하지 않고 실패
    block(tmp_path)
    assert run().returncode == 0

    key = "sk-" + "ant-" + "a" * 20
    (tmp_path / "bad.md").write_text(f"서버 {IP}\n키 {key}\n비밀단어 들어감\n", encoding="utf-8")
    (tmp_path / "w.pt").write_bytes(b"\0")
    (tmp_path / "u16.txt").write_text(f"서버 {IP}\n", encoding="utf-16")
    (tmp_path / "비밀단어.md").write_text("x\n", encoding="utf-8")
    git("add", "bad.md", "w.pt", "u16.txt", "비밀단어.md")
    git("commit", "-qm", "비밀단어 넣음")
    (tmp_path / "bad.md").write_text("고침\n", encoding="utf-8")
    git("commit", "-qam", "고침")  # 파일만 고쳐도 앞 커밋에 남아 같이 올라간다
    r = run()
    assert r.returncode == 1
    for word in ("bad.md:1: IPv4", "bad.md:2: Anthropic 키", "bad.md:3: 막는 목록", "w.pt: 이진 파일",
                 "u16.txt: 이진 파일", "메시지: 막는 목록", "(이름을 가림): 파일 이름에 막는 목록"):
        assert word in r.stdout, r.stdout
    assert IP not in r.stdout and key not in r.stdout and "비밀단어" not in r.stdout


@needs_git
def test_check_push_sees_whole_push(tmp_path):
    """더한 줄이 없는 커밋 · 병합에만 든 내용 · 떨어진 HEAD · 태그 메시지 · 이름표까지 본다"""
    git, run = repo(tmp_path)
    block(tmp_path)

    def head():
        return git("rev-parse", "--short", "HEAD").stdout.decode().strip()

    (tmp_path / "a.md").write_text("처음\n", encoding="utf-8")
    (tmp_path / "w.pt").write_bytes(b"\0")
    git("add", "a.md", "w.pt")
    git("commit", "-qm", "처음")
    git("rm", "-q", "w.pt")
    git("commit", "-qm", "가중치 지움")
    r = run()
    assert r.returncode == 1  # 처음 커밋의 이진 파일은 걸리지만, 지운 커밋은 걸리지 않는다
    assert r.stdout.count("w.pt: 이진 파일") == 1, r.stdout

    expect = []
    git("commit", "-q", "--allow-empty", "-m", f"빈 커밋 {IP}")
    expect.append(f"커밋 {head()} 메시지: IPv4")
    (tmp_path / "x.md").write_text("x\n", encoding="utf-8")
    git("add", "x.md")
    git("commit", "-qm", "x")
    git("rm", "-q", "x.md")
    git("commit", "-qm", "지우기만 함 비밀단어")
    expect.append(f"커밋 {head()} 메시지: 막는 목록")

    git("checkout", "-q", "-b", "side")
    (tmp_path / "b.md").write_text("옆\n", encoding="utf-8")
    git("add", "b.md")
    git("commit", "-qm", "옆")
    git("checkout", "-q", "main")
    (tmp_path / "c.md").write_text("본\n", encoding="utf-8")
    git("add", "c.md")
    git("commit", "-qm", "본")
    git("merge", "-q", "--no-ff", "--no-commit", "side")
    (tmp_path / "evil.md").write_text(f"서버 {IP}\n", encoding="utf-8")
    git("add", "evil.md")
    git("commit", "-qm", "병합")
    expect.append(f"커밋 {head()} evil.md:1: IPv4")  # 병합 커밋에만 들어간 내용

    msg = tmp_path / "msg.txt"
    msg.write_text(f"설명\n\ndiff --git a/x b/x\n@@ 보기\n서버 {IP}\n", encoding="utf-8")
    git("commit", "-q", "--allow-empty", "-F", str(msg))
    expect.append(f"커밋 {head()} 메시지: IPv4")  # 메시지 속 diff 모양 줄 뒤도 메시지

    nfd = unicodedata.normalize("NFD", "비밀단어")  # 맥에서 만든 글자 모양
    (tmp_path / "d.md").write_text(f"서버는 {IP}.\n{nfd}\n", encoding="utf-8")
    git("add", "d.md")
    git("commit", "-qm", "문장 끝 주소 · NFD")
    expect += [f"커밋 {head()} d.md:1: IPv4", f"커밋 {head()} d.md:2: 막는 목록"]

    git("tag", "-a", "v1", "-m", f"태그 {IP}")
    expect.append("태그 v1 메시지: IPv4")
    git("branch", "fix-비밀단어")
    expect.append("(이름을 가림): 브랜치 · 태그 이름에 막는 목록")

    git("checkout", "-q", "--detach")
    (tmp_path / "e.md").write_text(f"{IP}\n", encoding="utf-8")
    git("add", "e.md")
    git("commit", "-qm", "떨어진 HEAD")
    expect.append(f"커밋 {head()} e.md:1: IPv4")

    r = run()
    assert r.returncode == 1
    for word in expect:
        assert word in r.stdout, f"{word}\n---\n{r.stdout}{r.stderr}"
    assert IP not in r.stdout and "비밀단어" not in r.stdout


@needs_git
def test_block_file_forms_and_root_commit(tmp_path):
    git, run = repo(tmp_path)
    git("config", "log.showRoot", "false")  # 첫 커밋의 내용을 숨기는 설정이 있어도 본다
    (tmp_path / "s.txt").write_text("비밀단어 있음\n", encoding="utf-8")
    git("add", "s.txt")
    git("commit", "-qm", "처음")
    path = block(tmp_path, "\ufeff비밀단어\r\n".encode("utf-8"))  # PowerShell 5.1이 만드는 BOM · CRLF
    r = run()
    assert r.returncode == 1 and "s.txt:1: 막는 목록 1번째 줄" in r.stdout, r.stdout + r.stderr
    path.write_text("# 주석만\n\n", encoding="utf-8")
    r = run()
    assert r.returncode == 2 and "push_block" in r.stdout  # 막을 것이 없으면 검사하지 않고 실패


@needs_git
def test_readme_images_allowed(tmp_path):
    """README 화면 그림 자리(docs/img/ 바로 아래의 PNG)만 이진 파일로 걸지 않는다. 다른 자리 · 다른 확장자 · 하위 폴더는 그대로"""
    git, run = repo(tmp_path)
    block(tmp_path)

    def add(*rels):
        for rel in rels:
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\x89PNG\0")
            git("add", rel)
        git("commit", "-qm", "그림")

    add("docs/img/home.png")
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr  # 허용한 그림뿐이면 통과
    blocked = ("docs/img/w.pt", "docs/shot.png", "img/home.png", "docs/img/sub/home.png", "x/docs/img/home.png",
               "docs/img/비밀단어.png")
    add(*blocked)
    r = run()
    assert r.returncode == 1 and " docs/img/home.png: 이진 파일" not in r.stdout, r.stdout + r.stderr
    for rel in blocked[:-1]:
        assert f" {rel}: 이진 파일" in r.stdout, r.stdout
    assert "(이름을 가림): 파일 이름에 막는 목록" in r.stdout and "비밀단어" not in r.stdout  # 그림 이름은 그대로 본다


def test_new_secret_shapes():
    """OpenAI 등 sk- 키 · Google API 키 · 사용자 홈 경로. 자리 표시 · 상대 경로 · 주소 속은 걸지 않는다"""
    spec = importlib.util.spec_from_file_location("check_push", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    u, b, home = "Us" + "ers", "\\", "/ho" + "me"  # 이 파일이 검사에 걸리지 않게 조립
    hits = {
        "OpenAI 등 sk- 키": ["sk-" + "proj-" + "a1" * 12, "KEY=sk-" + "A" * 24],
        "Google API 키": ["AI" + "za" + "B" * 35],
        "사용자 홈 경로": [f"C:{b}{u}{b}tester{b}x", f"c:/{u.lower()}/tester", f"C:{b * 2}{u}{b * 2}tester",
                       f"file:///C:/{u}/tester", f"/c/{u}/tester/a", f"/mnt/d/{u}/tester", f"{home}/tester/.ssh",
                       f"/{u}/tester/Desktop", f'"{home}/tester"', f"C:/{u}//tester", f"C:{b}/{u}{b}/tester",
                       "projects/C--" + "Us" + "ers-tester-x", "/tmp/claude-1000/-ho" + "me-tester-work"],
    }
    misses = {
        "OpenAI 등 sk- 키": ["sk-" + "ant-" + "a" * 30, "task-" + "a" * 30, "my-sk-" + "a" * 30, "sk-short"],
        "Google API 키": ["AI" + "za" + "B" * 10],
        "사용자 홈 경로": [f"C:{b}{u}{b}<사용자>", f"C:{b}{u}{b}%USERNAME%", f"{home}/$USER", f"{home}/{{user}}",
                       f"{home}/.../x", f"/{u}/…", f"src{home}/tester", f"~{home}/tester", f"./{u}/tester",
                       "https://api.github.com/" + "users/tester", "docker:/" + "users/tester",
                       f"{home}/&lt;사용자&gt;/x", f"리눅스 {home}/, 맥 /{u}/ 아래", "--ho" + "me-dir x",
                       ".nav-ho" + "me-x", "get-Us" + "ers-list"],
    }
    for kind, texts in hits.items():
        for text in texts:
            assert mod.SECRETS[kind].search(text), (kind, text)
    for kind, texts in misses.items():
        for text in texts:
            assert not mod.SECRETS[kind].search(text), (kind, text)


@needs_git
def test_worktree_uses_main_block_list(tmp_path):
    """worktree에는 막는 목록이 없으므로 본 저장소(공용 .git의 부모)의 것으로 검사한다"""
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git, run = repo(main)
    (main / "a.md").write_text("처음\n", encoding="utf-8")
    git("add", "a.md")
    git("commit", "-qm", "처음")
    git("worktree", "add", "-q", "-b", "side", str(wt))
    (wt / "s.md").write_text("비밀단어\n", encoding="utf-8")
    git("add", "s.md", cwd=wt)
    git("commit", "-qm", "옆", cwd=wt)
    r = run(cwd=wt)
    assert r.returncode == 2 and "push_block" in r.stdout  # 어디에도 없으면 검사하지 않고 실패
    block(main)
    r = run(cwd=wt)
    assert r.returncode == 1 and "s.md:1: 막는 목록 1번째 줄" in r.stdout, r.stdout + r.stderr


@needs_git
def test_author_allow_list(tmp_path):
    """작성자 · 커미터 메일도 막는 목록으로 본다. deploy/push_author.local.txt에 적은 메일은 작성자 · 커미터 칸에서
    메일 전체가 같을 때만 뺀다(대소문자 무시, worktree는 본 저장소의 목록). 이름 · 다른 메일 · 메시지 · 파일 내용의
    같은 글은 그대로 걸린다"""
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git, run = repo(main)
    block(main, b"blk12\n")
    mail = "blk123@example.invalid"

    def commit(msg, name="t", email=mail, cwd=main, amend=True, env=None):
        args = ["-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "--allow-empty", "-m", msg]
        cmd = ["git", *args, *(["--amend", "--reset-author"] if amend else [])]
        subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, env={**os.environ, **(env or {})})

    commit("처음", amend=False)
    r = run()
    assert r.returncode == 1 and "작성자: 막는 목록 1번째 줄" in r.stdout and mail not in r.stdout, r.stdout
    allow = main / "deploy" / "push_author.local.txt"
    allow.write_text(f"\ufeff# 내 커밋 메일\n\n  {mail.upper()}  \n", encoding="utf-8")
    assert run().returncode == 0  # 메일 전체가 같으면 통과(BOM · 주석 · 빈 줄 · 대소문자 · 앞뒤 공백)

    commit("처음", name="blk12 사람")
    assert run().returncode == 1  # 이름은 그대로 검사
    commit("처음", email="x" + mail)
    assert run().returncode == 1  # 목록에 없는 메일
    commit("처음", email=mail + ".kr")
    assert run().returncode == 1
    commit("처음", env={"GIT_COMMITTER_EMAIL": "blk12@example.invalid"})
    r = run()
    assert r.returncode == 1 and "작성자: 막는 목록" in r.stdout  # 커미터가 다른 메일
    commit(f"보낸 사람 {mail}")
    r = run()
    assert r.returncode == 1 and "메시지: 막는 목록" in r.stdout and "작성자" not in r.stdout  # 메시지는 그대로 검사
    commit("처음")
    assert run().returncode == 0
    (main / "who.md").write_text(f"연락 {mail}\n", encoding="utf-8")
    git("add", "who.md")
    commit("연락처", amend=False)
    r = run()
    assert r.returncode == 1 and "who.md:1: 막는 목록" in r.stdout and "작성자" not in r.stdout  # 파일 내용도 그대로
    git("reset", "-q", "--hard", "HEAD~1")
    assert run().returncode == 0

    git("worktree", "add", "-q", "-b", "side", str(wt))  # worktree에는 목록이 없다: 본 저장소의 것
    commit("옆", cwd=wt, amend=False)
    assert run(cwd=wt).returncode == 0
    allow.unlink()
    assert run(cwd=wt).returncode == 1 and run().returncode == 1  # 목록이 없으면 전처럼 걸림


@needs_git
def test_pre_push_sees_only_what_is_pushed(tmp_path):
    """훅(--pre-push): git이 표준 입력으로 넘긴 줄만 본다. 지우기는 건너뛰고, 올릴 ref 이름 · 태그 메시지도 본다"""
    git, run = repo(tmp_path)
    block(tmp_path)
    zero = "0" * 40

    def sha(rev):
        return git("rev-parse", rev).stdout.decode().strip()

    def push(*lines):
        return run("--pre-push", "origin", "url", stdin="".join(f"{line}\n" for line in lines))

    (tmp_path / "a.md").write_text("처음\n", encoding="utf-8")
    git("add", "a.md")
    git("commit", "-qm", "처음")
    git("checkout", "-q", "-b", "other")
    (tmp_path / "b.md").write_text(f"서버 {IP}\n", encoding="utf-8")
    git("add", "b.md")
    git("commit", "-qm", "다른 세션의 안 올린 커밋")
    git("checkout", "-q", "main")
    assert run().returncode == 1  # 손으로 돌리면 모든 로컬 브랜치를 본다

    r = push(f"refs/heads/main {sha('main')} refs/heads/main {zero}")
    assert r.returncode == 0, r.stdout + r.stderr  # 올리는 main만 본다
    r = push(f"refs/heads/other {sha('other')} refs/heads/other {zero}")
    assert r.returncode == 1 and "b.md:1: IPv4" in r.stdout, r.stdout + r.stderr
    r = push(f"(delete) {zero} refs/heads/other {sha('other')}")
    assert r.returncode == 0, r.stdout + r.stderr  # 지우기는 올라가는 것이 없다
    r = push(f"refs/heads/main {sha('main')} refs/heads/fix-비밀단어 {zero}")
    assert r.returncode == 1 and "올릴 ref 이름에 막는 목록" in r.stdout and "비밀단어" not in r.stdout
    git("tag", "-a", "v1", "-m", f"태그 {IP}")
    r = push(f"refs/tags/v1 {sha('v1')} refs/tags/v1 {zero}")
    assert r.returncode == 1 and "태그 v1 메시지: IPv4" in r.stdout, r.stdout + r.stderr
    assert IP not in r.stdout
    r = push("칸이 다른 줄")
    assert r.returncode == 1 and "검사하지 못함" in r.stdout

    git("update-ref", "refs/remotes/origin/other", "other")  # origin에 이미 있다고 받아 둔 것
    line = f"refs/heads/other {sha('other')} refs/heads/other {zero}"
    assert push(line).returncode == 0
    r = run("--pre-push", "public", "url", stdin=line + "\n")  # 다른 원격에는 없다: 다시 본다
    assert r.returncode == 1 and "b.md:1: IPv4" in r.stdout, r.stdout + r.stderr


@needs_git
def test_pre_push_tags_and_objects(tmp_path):
    """훅: 태그 사슬의 태그마다 이름 머리 · 메시지를 보고, UTF-8이 아닌 태그 메시지 · 커밋이 아닌 개체는 걸고,
    대체 개체(git replace)가 있어도 실제로 올라가는 커밋을 본다"""
    git, run = repo(tmp_path)
    block(tmp_path)
    zero = "0" * 40

    def sha(rev):
        return git("rev-parse", rev).stdout.decode().strip()

    def push(ref, obj):
        return run("--pre-push", "origin", "url", stdin=f"{ref} {obj} {ref} {zero}\n")

    (tmp_path / "a.md").write_text("처음\n", encoding="utf-8")
    git("add", "a.md")
    git("commit", "-qm", "처음")
    git("tag", "-a", "inner", "-m", f"안쪽 {IP}")
    git("tag", "-a", "outer", "inner", "-m", "깨끗함")
    r = push("refs/tags/outer", sha("outer"))
    assert r.returncode == 1 and "태그 outer 메시지: IPv4" in r.stdout, r.stdout + r.stderr  # 안쪽 태그
    git("tag", "-a", "fix-비밀단어", "-m", "깨끗함")
    r = push("refs/tags/v1", sha("fix-비밀단어"))
    assert r.returncode == 1 and "태그 v1 메시지: 막는 목록" in r.stdout  # 태그 개체 속 이름 머리
    (tmp_path / "u16.txt").write_text(f"태그 {IP}\n", encoding="utf-16")
    git("tag", "-a", "v16", "-F", str(tmp_path / "u16.txt"))
    r = push("refs/tags/v16", sha("v16"))
    assert r.returncode == 1 and "태그 v16: UTF-8로 읽을 수 없는 메시지" in r.stdout, r.stdout + r.stderr
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], input=f"{IP}\n".encode(), cwd=tmp_path,
                          check=True, capture_output=True).stdout.decode().strip()
    r = push("refs/tags/b", blob)
    assert r.returncode == 1 and "b: 커밋이 아닌 개체" in r.stdout, r.stdout + r.stderr

    git("checkout", "-q", "-b", "x")
    (tmp_path / "x.md").write_text(f"서버 {IP}\n", encoding="utf-8")
    git("add", "x.md")
    git("commit", "-qm", "x")
    git("checkout", "-q", "main")
    (tmp_path / "y.md").write_text("깨끗함\n", encoding="utf-8")
    git("add", "y.md")
    git("commit", "-qm", "y")
    git("replace", sha("x"), sha("main"))  # 로컬에서는 x가 깨끗한 커밋으로 보인다
    r = push("refs/heads/x", sha("x"))
    assert r.returncode == 1 and "x.md:1: IPv4" in r.stdout, r.stdout + r.stderr


@needs_git
def test_pre_push_hook_real_push(tmp_path):
    """실제 git push: 공용 .git/hooks/에 둔 훅이 푸시하는 worktree의 검사기를 부르고, 걸리면 원격에 아무것도
    안 올라간다(공백 · 한글 폴더, 본 checkout과 worktree)"""
    base = tmp_path / "바탕 화면 x"
    main, wt, remote = base / "main", base / "wt", base / "remote.git"
    main.mkdir(parents=True)
    git, _ = repo(main)
    git("init", "-q", "--bare", str(remote))
    git("remote", "add", "origin", str(remote))
    hooks = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.decode().strip()) / "hooks"
    shutil.copy(HOOK, hooks / "pre-push")
    (hooks / "pre-push").chmod(0o755)
    block(main)
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")])}

    def commit(cwd, name, text):
        (cwd / name).write_text(text, encoding="utf-8")
        git("add", name, cwd=cwd)
        git("commit", "-qm", name, cwd=cwd)

    def push(cwd, ref):
        return subprocess.run(["git", "push", "-q", "origin", ref], cwd=cwd, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)

    def on_remote(ref):
        r = subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=remote, capture_output=True, text=True)
        return r.stdout.strip()

    for cwd, ref in ((main, "main"), (wt, "side")):
        if cwd == wt:
            git("worktree", "add", "-q", "-b", "side", str(wt), "origin/main")  # 막힌 커밋은 빼고
        (cwd / "deploy").mkdir(exist_ok=True)
        commit(cwd, f"ok_{ref}.md", "깨끗함\n")
        (cwd / "deploy" / "check_push.py").write_text("print('옛 검사기')\n", encoding="utf-8")
        r = push(cwd, ref)
        assert r.returncode != 0 and "옛 것" in r.stderr and not on_remote(ref), r.stdout + r.stderr
        shutil.copy(SCRIPT, cwd / "deploy" / "check_push.py")  # 그 worktree의 검사기(커밋하지 않음)
        r = push(cwd, ref)
        assert r.returncode == 0 and "이상 없음" in r.stdout + r.stderr, r.stdout + r.stderr
        good = on_remote(ref)
        assert good
        commit(cwd, f"bad_{ref}.md", f"서버 {IP}\n")
        r = push(cwd, ref)
        assert r.returncode != 0 and f"bad_{ref}.md:1: IPv4" in r.stdout + r.stderr, r.stdout + r.stderr
        assert on_remote(ref) == good  # 원격은 그대로
