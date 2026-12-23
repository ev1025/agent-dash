"""화면 정적 시험(test_web · test_ui_*)이 같이 쓰는 읽기 도우미"""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "frontend" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def imports(name: str) -> list[str]:
    """모듈이 `import … from "…"`로 부르는 지정자(따옴표째, 나온 차례)"""
    return re.findall(r"\bimport\b[^;]*?\bfrom\s*([\"'][^\"']*[\"'])", read(name))


def rule(sel: str) -> str:
    """main.css에서 줄 맨 앞 `sel {` 규칙(첫 것)의 본문"""
    return re.search(r"(?m)^" + re.escape(sel) + r" \{([^}]*)\}", read("main.css"))[1]


def phone_css() -> str:
    """main.css의 첫 폰 구간(@media (max-width: 760px))부터 파일 끝까지(뒤의 다른 구간도 들어감)"""
    css = read("main.css")
    return css[css.index("@media (max-width: 760px)"):]


def fit_css() -> str:
    """main.css의 'Design 창 맞춤' 구간: 그 주석부터 첫 줄머리 '}'까지"""
    css = read("main.css")
    fit = css[css.index("/* Design 창 맞춤"):]
    return fit[:fit.index("\n}")]
