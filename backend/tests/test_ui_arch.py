"""구조 화면 정적 시험"""
import json
import re

from conftest import HERE
from static_text import read


def test_arch_links_and_paths():
    """조각 28: 구조 화면 표(arch.js DATA)의 이전 · 다음은 있는 노드를
    가리키고 서로 맞물린다(여럿이 한 노드로 모이는 것은 됨), 글 속 저장소 경로(backend/ · frontend/ · tools/ · workflows/)는 있는 파일"""
    src = read("arch.js")
    data = json.loads(re.search(r"const DATA = (\{.*?\n\});", src, re.S)[1])
    subs = {s["id"]: s for c in data["categories"] for m in c["mids"] for s in m["subs"]}
    for s in subs.values():
        if (p := s["prevId"]) is not None:
            assert subs[p]["nextId"] == s["id"], (s["id"], "prev", p)
        if (n := s["nextId"]) is not None:
            back = subs[n]["prevId"]
            assert back is not None and subs[back]["nextId"] == n, (s["id"], "next", n)
    texts = [t for s in subs.values() for t in [s["summary"], *s["pipeline"].values(), *s["slots"].values()] if t]
    paths = {m for t in texts for m in re.findall(r"(?:backend|frontend|tools|workflows)/[\w./-]+\.\w+", t)}
    assert paths and all((HERE.parent.parent / x).is_file() for x in paths), sorted(x for x in paths if not (HERE.parent.parent / x).is_file())


def test_head_groups_scoped():
    """구조 상세 처리 칸(sbx hl)이 머리줄 묶음 규칙(display: contents)에 걸려 입력 › 처리 › 결과가 깨지지 않게:
    머리줄 묶음 .hl · .hr 규칙은 header 안에서만 건다"""
    css = read("main.css")
    sels = [x.strip() for x in re.findall(r"([^{}]+)\{", css) if re.search(r"\.h[lr]\b", x) and ".sbx.hl" not in x]
    assert sels and all("header" in x for x in sels), [x for x in sels if "header" not in x]
