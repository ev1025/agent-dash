"""발표 자료 만들기 도구(조각 27, CPU): Claude가 쓴 deck/build.py를 엄격 칸에서 돌려 pptx -> PDF -> 장 그림 · 연락판 · 측정표 · 장 글

규약(조각 5): <실행기> deck.py --config <작업>/job.json --out <작업>/out
config: project · build(거짓이면 서식 정보만) · pages(적은 장 수, 0 = 무관) · root · store(상황판이 넣음) ·
        base(끝난 만들기의 out/) · edits({"state" 그 버전의 edits.json 또는 null, "edits" 고친 글} JSON): 도구 docs_text만. build.py 대신 그 pptx에 edits를 넣는다(조각 85) ·
        logo(표지 로고 켬) · team · author(표지 글, 조각 70. 없으면 꺼짐 · 빈 글) · logo_dir(on-dark.png · on-light.png 자리, 상황판이 넣음)
        bwrap(엄격 칸 bwrap 경로, null이면 격리 없이 돌린다: 작업 격리를 끈 시험만)
읽기: <root>/<project>/deck/build.py(· edits.json: 사람이 고친 장 글, deck_text.rebuild가 넣음) · <store>/<project>/template/*.pptx(이름 순 첫째)
쓰기: out/<project>.pptx · .pdf · pages/p-<n>.png(폭 1280) · grid/g-<n>.png(장 4개씩 2 x 2) · report.json · text.md · edits.json(사람이 고친 글의 새 상태, deck_text.py) ·
      template.json(서식이 있을 때)과 TMPDIR뿐
결과 줄: {"result": {"ok", "error", "pages", "files", "block", "warn", "missed"(못 넣은 edits 차례)}}. build.py 실패 · 시간 넘김도 ok 거짓 결과(종료 코드 0)
종료 코드: 0 · 1 실패(라이브러리 없음) · 2 config · 프로젝트 폴더가 이상함

엄격 칸: 네트워크 · IPC · PID 따로(--unshare-all), 환경변수 비움, 읽기는 /usr · 파이썬 · in/(build.py · deck_kit.py · 서식 사본)만,
쓰기는 out/뿐, 120초 · 메모리 2GB · 파일 50MB. build.py는 `python build.py <저장할 pptx> [서식 pptx]`로 돈다
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import site
import subprocess
import sys
import unicodedata
from pathlib import Path

from convert import NAME, leftover, to_html, to_pdf, to_pngs
from deck_text import edit, rebuild
from deck_kit import INSET_X, INSET_Y, LINE, PT, WORD, glue, hang_bullet, text_w, wrap

FILE_NAME = re.compile(r"[^\s/\\'\"()]+\.(?:pdf|hwpx?|docx?|pptx?|xlsx?|txt|csv)(?![A-Za-z0-9])", re.I)  # 표지에 보인 파일 이름(조각 47)
from lxml import etree

HLINK = "http://schemas.microsoft.com/office/drawing/2018/hyperlinkcolor"

BUILD_S, MEM, FSIZE = 120, 2 << 30, 50 << 20
ERR_MAX = 2000  # 결과에 싣는 오류 끝 글자 수
OFF, OVERLAP, GROW = 0.01, 0.05, 1.05  # 장 밖 허용(장 크기 배) · 겹침(작은 쪽 넓이 배) · 넘침 허용(높이 배)
WIDE_X, WIDE_GAP = 1.6, 720000  # 넓은 글상자: 글 폭 x 1.6 < 상자 폭이고 2cm 넘게 빔
HERO = 40  # 본문 장에서 이 크기부터는 제목이 아니라 큰 숫자(조각 70)
DEFAULT_PT = 18  # 크기가 상속(자리표시 · 기본)이면 이 크기로 잰다
SPARSE = 5  # 휑한 장: 본문 장의 글이 이 줄 수 이하(제목 포함)
EDGE = 137160  # 가장자리: 장 끝에서 0.15인치 안쪽까지 붙음(닿거나 넘는 것은 일부러 붙인 띠 · 배경)
FOOT = {"dt", "ftr", "sldNum"}
# 조각 45(12-19 기준 덱 비교 심사): 카드 밖 · 제목 아래 빈 띠 · 아래 빈 띠 · 제목 두 줄 · 주소 노출
OUT_TOL = 45720  # 카드 밖: 카드 안에서 시작한 것이 카드 끝을 0.05인치 넘게 지남
TITLE_PT, TITLE_ZONE = 24, 0.3  # 제목: 장 위 30% 안에서 시작하는 24pt 이상 글(가장 큰 것)
TITLE_GAP = 822960  # 제목 아래 빈 띠: 제목 글 아래와 다음 것 사이 0.9인치 넘음
FOOT_GAP = 164592  # 꼬리 붙음: 본문 아래 끝과 꼬리 사이 0.18in 미만(13바퀴 심사 2명: 0.06in, 기준 덱 가장 좁은 곳 0.22in)
NEST = re.compile(r"[^\s(]*\([^()]*\([^()]*\)[^()]*\)")  # 겹괄호 'GEN(일반(잔흠집))'(13바퀴 심사 2명)
LOW, FOOT_ZONE = 0.72, 685800  # 아래 빈 띠: 본문 장 내용이 장 높이 72% 위에서 끝남(장 아래 0.75인치 안의 꼬리는 빼고)
BACK = 0.8  # 배경: 장 넓이의 80% 넘는 글 없는 도형(카드 밖 · 빈 띠 계산에서 뺌)
URL = re.compile(r"https?://\S{30,}")  # 주소 노출: 보이는 글에 긴 주소
TALL, FILL = 1371600, 0.7  # 빈 카드: 높이 1.5인치 넘는 카드마다 내용이 카드 위 70%에서 끝나고(조각 47 심사)
SLACK, TILT = 640080, 274320  # 아래가 0.7인치 넘게 비고 위보다 0.3인치 넘게 더 빔(위로 쏠림, 가운데 둔 큰 숫자는 괜찮다)
BLANK, BLANK_H, BLANK_W = 12, 182880, (274320, 2743200)  # 글 없는 색 칸: 한 장에 12개 넘음(높이 0.2in 이상 · 폭 0.3 ~ 3in)
SHORT = 12  # 간지: 이 장 수까지의 덱에서 글 1 ~ 2줄뿐인 장(표지 빼고)
FLOAT_MIN, FLOAT_SHARE, ON_MAX = 4, 0.6, 4  # 면 없는 장: 떠 있는 본문 글 4개 이상 · 본문 글의 60% 이상 · 면 위 글 4개 미만
GRID_W = 784  # 연락판 칸 폭(2칸 = 1568)
LABEL = 12  # 쪼갠 이름표: 띄어쓰기 빼고 이 글자 수까지의 이름표(조각 47)
BULLET = re.compile(r"^([\u2022\u00b7\u25aa\u25e6\u203b\u25cb\u25a0-])[ \u00a0]+")  # 손으로 쓴 글머리 '• '(10바퀴: 걸린 들여쓰기로)
CARD_MIN, FLUSH = 548640, 9144  # 카드 끝 붙음: 가로 · 세로 0.6in 넘는 카드 안 채움 · 선 도형이 카드 아래 테두리와 0.01in ~ NEAR
# (11바퀴 심사 3명: 0.025in가 붙어 보임. 0.01in 안은 일부러 맞댄 것: callout 왼쪽 띠 · 카드 바닥 띠)
META = re.compile(r"사용자 요청|요청 사항|요청하신")  # 표지 메타 문구(11바퀴 심사 3명: 표지 머리 '사용자 요청 사항')
UNEVEN, ROW_TALL, ROW_MAX = 457200, 2286000, 3  # 카드 고르지 않음: 나란한 같은 높이 카드의 속 빈 띠 차이 0.5in 넘음(12바퀴 심사 3명: B 카드만 0.92in 빔, 기준 덱 0.19in)
# 15바퀴 심사 3명: 나란한 카드 2 ~ 3장(2.5in 넘음) 중 하나만 아래가 0.8in 빔(다른 카드 0.2in). 기준 덱은 5칸 넘는 기둥 · 격자에만 있음
SPARSE_BOX, BOX_H, BOX_AREA = 0.4, 1097280, 3 * 914400 ** 2  # 휑한 상자: 1.2in · 3in² 넘는 카드에 글이 높이 40% 미만(15바퀴 '공통' 세로 카드 35%, 기준 덱 45% 넘음)
TIGHT = 0.95  # 맑은 고딕 실제 폭에 가까운 배(굵게 1.07배 어림을 되돌림): 여백 · 틈 셈은 이걸로
PANE_H, PANE_W, PANES = 548640, 1097280, 2  # 둥근 카드 위주(조각 70): 0.6 x 1.2in 넘는 둥근 판 2개부터(칩은 뺌)
BAND_W, BAND_H, LEAN = 4572000, 2926080, 201168  # 여백 어긋남: 폭 5in 넘고 높이 3.2in까지인 판 안 위아래 여백 차이 0.22in 넘음
SEAM = 274320  # 글 사이 틈: 굵은 제목과 바로 아래 설명 사이 0.3in 넘음
NEAR = 91440  # 꺾쇠 붙음: 꺾쇠와 옆 상자 사이 0.1in 미만(9바퀴 심사 3명: 0.065in가 붙어 보임, 기준 덱 0.14in 이상)


def strict(bwrap: str, inbox: Path, out: Path, argv: list) -> list:
    """엄격 칸 명령: 가상환경 파이썬 링크 대신 실제 실행 파일(링크 폴더를 거치면 칸 안에서 못 찾음, docs/docs_deck.md 3.1절)"""
    real, venv, base = os.path.realpath(sys.executable), sys.prefix, os.path.realpath(sys.base_prefix)
    pkgs = site.getsitepackages()[0]
    cmd = [bwrap, "--unshare-all", "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp",
           "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONPATH", pkgs, "--ro-bind", "/usr", "/usr"]
    for top in ("/bin", "/lib", "/lib64", "/sbin"):  # 요즘 리눅스는 /usr로 가는 링크
        if os.path.islink(top):
            cmd += ["--symlink", os.readlink(top), top]
        elif os.path.isdir(top):
            cmd += ["--ro-bind", top, top]
    for path in {venv, base, "/etc/fonts"}:
        if os.path.isdir(path):
            cmd += ["--ro-bind", path, path]
    return [*cmd, "--ro-bind", str(inbox), "/in", "--bind", str(out), "/out", "--tmpfs", "/tmp", "--proc", "/proc",
            "--dev", "/dev", "--chdir", "/out", "--die-with-parent", "--new-session", real, "-B", "-s", "/in/build.py", *argv]


def limit() -> None:  # 엄격 칸(과 그 안의 파이썬)이 물려받는 상한
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FSIZE, FSIZE))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


LOGOS = {"on-dark.png": "logo-dark.png", "on-light.png": "logo-light.png"}  # 서버 로고 자리 이름 -> kit이 읽는 이름


def logo_files(brand: dict) -> list:
    """쓸 로고 파일. 파일이 없으면 끈다(brand에 켬 여부 · 해시를 적음)"""
    files = [Path(brand["logo_dir"]) / x for x in LOGOS] if brand.get("logo") and brand.get("logo_dir") else []
    brand["logo"] = bool(files) and all(f.is_file() and not f.is_symlink() for f in files)
    brand["sha"] = [hashlib.sha1(f.read_bytes()).hexdigest() for f in files] if brand["logo"] else []
    return files if brand["logo"] else []


def put_brand(inbox: Path, brand: dict) -> None:
    """표지 값 brand.json과 로고 사본을 kit 옆에(cover()가 읽음, 조각 70)"""
    for f in logo_files(brand):
        shutil.copyfile(f, inbox / LOGOS[f.name])
    (inbox / "brand.json").write_text(json.dumps({k: brand.get(k) for k in ("logo", "team", "author")}, ensure_ascii=False), encoding="utf-8")


def run_build(bwrap: str | None, src: Path, template: Path | None, tmp: Path, brand: dict) -> tuple[Path | None, str | None]:
    """build.py를 돌린다 -> (만든 pptx, 오류). in/에는 사본만(build.py가 원본을 못 고침)"""
    inbox, box = tmp / "in", tmp / "build"
    shutil.rmtree(inbox, ignore_errors=True)
    shutil.rmtree(box, ignore_errors=True)
    inbox.mkdir(parents=True)
    box.mkdir()
    shutil.copyfile(src, inbox / "build.py")
    shutil.copyfile(Path(__file__).with_name("deck_kit.py"), inbox / "deck_kit.py")
    put_brand(inbox, brand)
    if template:
        shutil.copyfile(template, inbox / "template.pptx")
    if bwrap:
        cmd = strict(bwrap, inbox, box, ["/out/deck.pptx", *(["/in/template.pptx"] if template else [])])
    else:  # 시험(작업 격리 off): 격리 없이
        cmd = [sys.executable, "-B", str(inbox / "build.py"), str(box / "deck.pptx"),
               *([str(inbox / "template.pptx")] if template else [])]
    err = tmp / "build.err"
    try:
        with open(err, "wb") as f:
            rc = subprocess.run(cmd, cwd=box, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=f,
                                timeout=BUILD_S, preexec_fn=limit if os.name != "nt" else None).returncode
    except subprocess.TimeoutExpired:
        return None, f"시간 넘김({BUILD_S}초)"
    except OSError as e:
        return None, f"실행하지 못함: {e}"
    text = err.read_bytes()[-4 * ERR_MAX:].decode("utf-8", "replace")[-ERR_MAX:].strip()
    if rc != 0:
        return None, f"종료 코드 {rc}\n{text}" if text else f"종료 코드 {rc}(메모리 · 파일 크기 상한일 수 있음)"
    deck = box / "deck.pptx"
    if deck.is_symlink():  # 조각 48: 칸 밖의 이 프로그램이 링크를 따라 다른 프로젝트 pptx를 열지 않게
        return None, "deck.pptx가 링크입니다(sys.argv[1] 경로에 파일로 저장)"
    if not deck.is_file():
        return None, "deck.pptx를 저장하지 않았습니다(sys.argv[1] 경로에 저장)"
    return deck, None


# 서식 정보 -----------------------------------------------------------------------------
def template_info(path: Path) -> dict:
    """서식 배치 · 자리 · 테마 색 · 장 크기(디자인 세션이 deck/template.json으로 읽는다)"""
    from lxml import etree
    from pptx import Presentation
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn
    prs = Presentation(str(path))
    colors = {}
    theme = etree.fromstring(prs.slide_master.part.part_related_by(RT.THEME).blob)
    scheme = theme.find(f".//{qn('a:clrScheme')}")
    for slot in scheme if scheme is not None else ():
        name = etree.QName(slot).localname
        if len(slot) and (name in ("dk1", "lt1", "dk2", "lt2") or name.startswith("accent")):
            colors[name] = slot[0].get("val") if slot[0].tag == qn("a:srgbClr") else slot[0].get("lastClr")
    layouts = []
    for i, lay in enumerate(prs.slide_layouts):
        phs = [{"idx": ph.placeholder_format.idx, "type": str(ph.placeholder_format.type).split(".")[-1].split(" ")[0],
                "name": ph.name, "box": [ph.left, ph.top, ph.width, ph.height]} for ph in lay.placeholders]
        layouts.append({"index": i, "name": lay.name, "placeholders": phs})
    return {"size": [prs.slide_width, prs.slide_height], "colors": colors, "layouts": layouts,
            "slides": len(prs.slides), "note": "box는 EMU [x, y, 폭, 높이]. 서식의 장은 지우고 배치로 새로 만든다"}


# 측정표 ----------------------------------------------------------------------------
def size_of(p) -> tuple[float, bool]:
    """문단 글자 크기 · 굵게(첫 글 조각 -> 문단 기본 -> DEFAULT_PT)"""
    runs = [r for r in p.runs if r.text.strip()]
    f = runs[0].font if runs else p.font
    pt = f.size.pt if f.size else (p.font.size.pt if p.font.size else DEFAULT_PT)
    return pt, bool(f.bold or p.font.bold)


def need_h(tf, width: int, tight: float = 1) -> tuple[int, list]:
    """글상자에 필요한 높이(EMU) · 문단마다 (크기, 굵게, 줄 수, 글). tight는 글 폭 배(넉넉한 어림 대신 실제에 가깝게: TIGHT)"""
    wrap_on = tf.word_wrap is not False
    total, rows, gaps = 0, [], []
    for p in tf.paragraphs:
        text = "".join(r.text for r in p.runs) or p.text
        pt, bold = size_of(p)
        eff = pt * (1.07 if bold else 1) * tight
        ml = int(p._p.pPr.get("marL") or 0) if p._p.pPr is not None else 0  # 걸린 들여쓰기 글머리는 그만큼 좁음
        lines = wrap(text, width - ml, eff) if wrap_on and text.strip() else 1
        total += int(lines * LINE * pt * PT)
        gaps.append([0 if g is None or isinstance(g, float) else int(g) for g in (p.space_before, p.space_after)])
        rows.append((pt, bold, lines, text))
    if gaps:  # 첫 문단 앞 · 끝 문단 뒤 간격은 글을 밀지 않는다
        gaps[0][0] = gaps[-1][1] = 0
    return total + sum(map(sum, gaps)), rows


def split(text: str, width: int, pt: float) -> list:
    """wrap과 같은 셈으로 나눈 줄 글(띄어쓰기 단위, U+00A0으로 묶인 것은 한 낱말, 긴 한 낱말은 한 줄로 둔다)"""
    width, out, cur = max(int(width), int(pt * PT)), [], ""
    for word in WORD.findall(text):
        if cur and text_w((cur + word).rstrip(), pt) > width:
            out, cur = out + [cur], ""
        cur += word
    return out + [cur]


def split_label(tf, width: int) -> str:
    """짧은 이름표(같은 크기, 띄어쓰기 빼고 LABEL자까지)가 넣은 줄바꿈 · 좁은 폭으로 한글 1 ~ 2자 줄로 갈렸으면 'a / b'(조각 47).
    앞 줄이 한글 · 잇는 기호로 끝나거나 뒷줄이 한글로 시작할 때만('R1 / 반복' · '날짜 / 20200102' 같은 두 칸 이름표는 봐준다)"""
    paras = [(p.text, *size_of(p)) for p in tf.paragraphs if p.text.strip()]
    if not paras or len({(pt, b) for _, pt, b in paras}) > 1 or len(re.sub(r"\s", "", "".join(t for t, *_ in paras))) > LABEL \
            or paras[0][1] >= TITLE_PT:  # 제목 크기 두 줄은 '제목 두 줄' · 표지 제목 몫
        return ""
    if tf.word_wrap is False:  # 줄바꿈 끈 글은 폭으로 갈리지 않는다(넘침은 따로 막음)
        width = 1 << 40
    lines = [x.strip() for t, pt, b in paras for part in t.split("\v") for x in split(part, width, pt * (1.07 if b else 1))]
    lines = [x for x in lines if x]
    for i, x in enumerate(lines):
        if re.fullmatch(r"[가-힣]{1,2}", x) and ((i and re.search(r"[가-힣·/,(]$", lines[i - 1]))
                                                or (i + 1 < len(lines) and re.match(r"[가-힣]", lines[i + 1]))):
            return " / ".join(lines).replace("\u00a0", " ")
    return ""


DROP = re.compile(r"#\s*고침 뺌:(.*)")  # build.py: 요청으로 되돌리거나 바꾼, 사람이 고친 글의 id(edits.json, 조각 85)


def code_notes(code: str) -> list:
    """build.py 글 알림(조각 47): 맨 위 계획(PLAN)이 없음 · kit이 그리는 장 틀 · 표지 · 꼬리 · 진행 · 주의 · 도식을 다시 정의함
    (이름에 그 낱말이 든 함수: header · s_cover · posbar · add_footer 등. rgb 같은 작은 도우미는 봐준다)"""
    out = [] if re.search(r"^PLAN\s*=", code, re.M) else [
        "계획 없음(build.py 맨 위에 PLAN: 덱 결정 한 줄 + 장마다 꼴 | 부품 | 단위 수 | 첫 시선 | 강조 한 곳)"]
    again = sorted(set(re.findall(r"^def (\w*(?:frame|cover|header|footer|progress|posbar|position|locator|alert|badge|"
                                  r"chevron|anatomy|colored_line|axis|tree|compare|columns)\w*)\(", code, re.M)))
    if again:
        out.append(f"부품 다시 만듦: {' · '.join(again)}(deck/deck_kit.py의 부품을 부름)")
    return out


def any_text(group) -> bool:
    return any(any_text(s) if s.shape_type == 6 else (s.has_text_frame and s.text_frame.text.strip())
               or getattr(s, "has_table", False) or s._element.tag.endswith("}pic") for s in group.shapes)


def rounded(shape) -> bool:
    """둥근 사각형 도형인가"""
    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
    try:
        return shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and shape.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
    except (ValueError, NotImplementedError, AttributeError):
        return False


def filled(shape) -> bool:
    """채운 도형(알약 · 글 있는 카드)인가"""
    from pptx.enum.dml import MSO_FILL
    try:
        return shape.fill.type not in (None, MSO_FILL.BACKGROUND)
    except (TypeError, NotImplementedError, AttributeError):
        return False


def visible(shape, box, need: int, rows: list) -> tuple:
    """보이는 자리: 채운 도형(알약 · 카드 글)은 상자, 빈 글상자는 글이 차지하는 만큼(왼쪽 정렬 폭 · 세로 맞춤 높이)"""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    if filled(shape):
        return box
    tf = shape.text_frame
    h = min(box[3], need + INSET_Y)
    anchor = tf.vertical_anchor
    y = box[1] + (box[3] - h) // 2 if anchor == MSO_ANCHOR.MIDDLE else box[1] + box[3] - h if anchor == MSO_ANCHOR.BOTTOM \
        else box[1]
    left = all(p.alignment in (None, PP_ALIGN.LEFT) for p in tf.paragraphs if p.text.strip())
    w = min(box[2], max((text_w(t, pt * (1.07 if b else 1)) for pt, b, lines, t in rows if lines == 1), default=box[2])
            + INSET_X) if left and all(x[2] == 1 for x in rows) else box[2]
    return (box[0], y, w, h)


def no_word_break(prs) -> None:
    """모든 장의 문단에 낱말 끊지 않기(eaLnBrk=0) + 글마다 한국어 표시(lang ko-KR): PowerPoint는 한글을 글자 단위로 끊는다('데/이터').
    서버 미리보기(LibreOffice)는 낱말 단위라 보고 고치기가 못 본다(조각 45). eaLnBrk만으로는 그대로이고 한국어 표시가 있어야
    낱말 단위로 바꾼다(조각 47, 12-20 PowerPoint 실측). 측정(wrap)도 낱말 단위"""
    from pptx.oxml.ns import qn
    for slide in prs.slides:
        for p in slide._element.iter(qn("a:p")):
            p.get_or_add_pPr().set("eaLnBrk", "0")
        for tf, width in frames(slide.shapes):  # 줄 첫머리 '· 환경', '2 / rps' 갈림 · 외톨이 줄 막기(조각 47, 글이 놓일 폭 안에서만)
            for p in tf.paragraphs:
                pt, bold = size_of(p)
                head = p.runs[0] if p.runs else None
                bullet = head is not None and BULLET.match(head.text)
                ppr = p._p.get_or_add_pPr()
                if bullet and ppr.get("marL") is None and not any(c.tag.split("}")[-1].startswith("bu") for c in ppr):
                    head.text = head.text[bullet.end():]  # 손으로 쓴 '• 글'은 글머리 + 걸린 들여쓰기(10바퀴 심사 3명)
                    hang_bullet(p, int(pt * 1.1 * PT), bullet[1])
                for r in p.runs:
                    if r.text:  # ASCII 화살표는 →로(9바퀴 심사 2명)
                        r.text = glue(r.text.replace("->", "→"), width, pt * (1.07 if bold else 1))
        for r in slide._element.iter(qn("a:r")):
            rpr = r.get_or_add_rPr()
            rpr.set("lang", "ko-KR")
            rpr.set("altLang", "en-US")
        for h in slide._element.iter(qn("a:hlinkClick")):  # 고리 글은 테마 파란색 대신 run 색(조각 47, PowerPoint 실측)
            if h.find(qn("a:extLst")) is None:
                ext = etree.SubElement(etree.SubElement(h, qn("a:extLst")), qn("a:ext"))
                ext.set("uri", "{A12FA001-AC4F-418D-AE19-62706E023703}")
                etree.SubElement(ext, f"{{{HLINK}}}hlinkClr", nsmap={"ahyp": HLINK}).set("val", "tx")


def frames(shapes):
    """글틀과 그 안 폭(EMU) [(text_frame, 폭)]: 묶음 · 표 칸까지, 줄바꿈 끈 글은 폭 제한 없음"""
    for x in shapes:
        if x.shape_type == 6:  # 묶음(MSO_SHAPE_TYPE.GROUP)
            yield from frames(x.shapes)
        elif getattr(x, "has_table", False):
            for row in x.table.rows:
                for col, cell in zip(x.table.columns, row.cells):
                    yield cell.text_frame, col.width - cell.margin_left - cell.margin_right
        elif x.has_text_frame:
            tf = x.text_frame
            yield tf, 0 if tf.word_wrap is False or not x.width else x.width - tf.margin_left - tf.margin_right


def solid(shape) -> bool:
    """채움이나 실선 테두리가 있는 도형(눈에 보이는 상자)"""
    return filled(shape) or getattr(getattr(shape, "line", None) and shape.line.fill, "type", None) == 1


def chevron_near(shapes) -> str:
    """옆 상자(채움 · 선 있는 도형)에 0.1in 미만으로 붙은 꺾쇠 이름(꺾쇠를 품은 띠는 뺌)"""
    from pptx.enum.shapes import MSO_SHAPE

    def kind(x):
        try:
            return x.auto_shape_type
        except (ValueError, NotImplementedError, AttributeError):
            return None
    boxy = [(o, b) for o, b in shapes if solid(o)]
    for x, b in shapes:
        if kind(x) != MSO_SHAPE.CHEVRON:
            continue
        mid = b[1] + b[3] / 2
        for o, ob in boxy:
            if o is x or not ob[1] <= mid <= ob[1] + ob[3] or (ob[0] <= b[0] and ob[0] + ob[2] >= b[0] + b[2]):
                continue
            if -b[2] < b[0] - ob[0] - ob[2] < NEAR or -b[2] < ob[0] - b[0] - b[2] < NEAR:
                return x.name
    return ""


def inside(v, b) -> int:
    """v가 b 안에 든 넓이"""
    return max(0, min(v[0] + v[2], b[0] + b[2]) - max(v[0], b[0])) * max(0, min(v[1] + v[3], b[1] + b[3]) - max(v[1], b[1]))


def contains(a, b) -> bool:
    return a[0] <= b[0] and a[1] <= b[1] and a[0] + a[2] >= b[0] + b[2] and a[1] + a[3] >= b[1] + b[3]


def plain_text(text: str) -> str:
    """만들기가 바꾼 표지 글(묶은 빈칸 · 화살표 · 손 글머리, no_word_break)과 작성창 값을 같은 꼴로"""
    return re.sub(r"\s+", " ", BULLET.sub("", text.replace("->", "→").strip()).replace("\u00a0", " ")).strip()


def only_names(text: str, names) -> bool:
    """표지 줄이 작성창의 팀 · 작성자뿐인가('안전 3팀 · 아무개', '작성자: 아무개')"""
    left = plain_text(text)
    names = sorted((plain_text(n) for n in names if n), key=len, reverse=True)
    if not any(n in left for n in names):
        return False
    for n in names:
        left = left.replace(n, " ")
    return not re.sub(r"팀|작성자|[\s:·|/,()-]", "", left)


def cover_notes(slide, brand: dict, template: bool) -> tuple[list, list]:
    """표지는 주제 · 부제 · 로고 · 팀 · 작성자만(조각 70). (막음, 알림)"""
    block, warn = [], []
    texts = [x for x in slide.shapes if x.has_text_frame and x.text_frame.text.strip()]
    names = {k: plain_text(brand[k]) for k in ("team", "author") if brand.get(k)}
    said = plain_text(" ".join(x.text_frame.text for x in texts))
    lost = [ko for k, ko in (("team", "팀"), ("author", "작성자")) if k in names and names[k] not in said]
    lost += ["로고"] if brand.get("logo") and not any(sha(x) in brand["sha"] for x in slide.shapes) else []
    if lost:
        block.append(f"표지 빠짐: 1장({' · '.join(lost)}: cover()가 넣음, 서식 표지면 직접 넣음)")
    body = [x for x in texts if plain_text(x.text_frame.text) not in names.values()]
    layers = sum(1 for x in body for p in x.text_frame.paragraphs if p.text.strip())
    if not template and layers > 3:  # 주제 · 부제(두 줄까지)
        block.append(f"표지 글 많음: 1장({layers}덩이: 주제 · 부제 · 팀 · 작성자 · 로고만, 나머지는 본문 장으로)")
    rows = [row for x in body if x.width for row in need_h(x.text_frame, x.width - x.text_frame.margin_left - x.text_frame.margin_right)[1]]
    if rows and max(rows, key=lambda r: r[0])[2] > 1:
        warn.append("표지 제목 두 줄: 1장(글씨를 줄여 한 줄로, cover()가 30pt까지 줄임)")
    return block, warn


def sha(shape) -> str:
    try:
        return shape.image.sha1
    except (AttributeError, ValueError, KeyError):
        return ""


def measure(prs, want: int, brand: dict | None = None, template: bool = False) -> dict:
    """장마다 넘침 · 장 밖 · 겹침 · 그림 · 빈 자리를 막는 것으로, 넓은 글상자 · 작은 글자 · 표 위주 · 휑한 장 · 가장자리를 알림으로(docs/docs_deck.md 4절)"""
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
    from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
    sw, sh = prs.slide_width, prs.slide_height
    brand, panes = brand or {}, []  # panes: 둥근 카드가 PANES개 넘는 본문 장
    block, warn, body = [], [], []  # body: 본문 장 [(장 번호, 표 이름 또는 "")]
    for n, slide in enumerate(prs.slides, 1):
        content, plain = [], []  # 글 · 표 · 차트 · 그림이 있는 것 [(상자, 이름)] · 글 없는 도형 상자
        seen, heads = [], []  # 보이는 자리 [(상자, 이름)](글상자는 글이 차지하는 만큼) · 제목 후보 [(글 아래 끝, 크기, 줄 수, 이름)]
        words = []  # 글 [(보이는 자리, 이름, 채운 도형인가)]
        said, table, first = 0, "", ""  # 글 줄(문단 + 표 줄, 차트는 5) · 첫 표 이름 · 첫 글 도형 이름(휑한 장 · 표 위주)
        edge = ""  # 장 끝에 붙은 첫 도형(장마다 한 번)
        for shape in slide.shapes:
            box = (shape.left, shape.top, shape.width, shape.height)
            if None in box:
                continue
            name = shape.name
            ph = shape.placeholder_format.type if shape.is_placeholder else None
            if ph in (PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER):
                continue
            gaps = {"위": box[1], "아래": sh - box[1] - box[3], "왼쪽": box[0], "오른쪽": sw - box[0] - box[2]}
            side = next((k for k, d in gaps.items() if 0 < d < EDGE), None) if box[2] * box[3] <= BACK * sw * sh else None
            if side and not edge:
                edge = f"가장자리: {n}장 '{name}'({side} 끝까지 {gaps[side] / 360000:.1f}cm: 다른 장 여백만큼 띄움)"
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:  # 묶음은 바깥 테두리 하나로(안쪽 겹침은 안 봄)
                (content if any_text(shape) else plain).append((box, name) if any_text(shape) else box)
                said += any_text(shape)
                seen.append((box, name))
                continue
            if shape._element.tag.endswith("}pic"):  # 그림 · 채운 그림 자리표시(서식 배치 · 마스터 그림은 장 도형이 아님)
                if n > 1 or sha(shape) not in brand.get("sha", []):  # 표지 로고만 됨(조각 70)
                    block.append(f"그림: {n}장 '{name}'(글 · 도형 · 표로)")
                content.append((box, name))
                seen.append((box, name))
                continue
            has_text = shape.has_text_frame and shape.text_frame.text.strip()
            if shape.is_placeholder and not has_text and not getattr(shape, "has_table", False) \
                    and not getattr(shape, "has_chart", False):
                block.append(f"빈 자리표시: {n}장 '{name}'(지우거나 채움)")
                continue
            h = box[3]
            if getattr(shape, "has_table", False):
                tbl = shape.table
                h = 0
                said += sum(1 for row in tbl.rows if any(c.text.strip() for c in row.cells))
                table = table or name
                for row in tbl.rows:
                    cells = [c for c in row.cells]
                    hh = max((need_h(c.text_frame, tbl.columns[i].width - c.margin_left - c.margin_right)[0]
                              + c.margin_top + c.margin_bottom for i, c in enumerate(cells)), default=0)
                    h += max(row.height, hh)
                content.append(((box[0], box[1], box[2], h), name))
                seen.append(((box[0], box[1], box[2], h), name))
            elif getattr(shape, "has_chart", False):
                content.append((box, name))
                seen.append((box, name))
                said += 5
            elif has_text:
                tf = shape.text_frame
                said += sum(1 for p in tf.paragraphs if p.text.strip())
                first = first or name
                width = box[2] - tf.margin_left - tf.margin_right  # 안 여백은 상자에 적힌 대로(없으면 기본 0.1in · 0.05in)
                need, rows = need_h(tf, width)
                avail = box[3] - tf.margin_top - tf.margin_bottom
                auto = tf.auto_size
                if auto == MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT:
                    h = max(box[3], need + INSET_Y)
                elif auto == MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE:
                    if need > avail * GROW:
                        warn.append(f"자동 줄임: {n}장 '{name}'(글이 줄어 보임, 상자를 키우거나 글을 줄임)")
                elif need > avail * GROW:
                    block.append(f"넘침: {n}장 '{name}' 글이 상자보다 약 {round(need / max(avail, 1), 1)}배 김")
                if tf.word_wrap is False and any(text_w(t, pt * (1.07 if b else 1)) > width for pt, b, _, t in rows):
                    block.append(f"넘침: {n}장 '{name}' 줄바꿈 끈 글이 상자 폭보다 김")
                long = [w for p in tf.paragraphs if tf.word_wrap is not False for w in p.text.split()  # U+00A0에서도 끊김
                        if text_w(w, size_of(p)[0] * (1.07 if size_of(p)[1] else 1)) > width]
                if long:  # 조각 47: PowerPoint(맑은 고딕)는 상자보다 넓은 낱말을 글자 중간에서 끊는다. 서버 그림은 좁아 안 보임
                    block.append(f"긴 낱말: {n}장 '{long[0]}'(상자보다 넓어 PowerPoint가 글자 중간에서 끊음: 상자를 넓히거나 "
                                 "'/' 뒤 같은 끊을 자리에서 줄을 바꿈)")
                for pt, b, lines, t in rows if box[1] < sh - FOOT_ZONE else ():  # 꼬리는 지침이 시킨 10pt
                    if t.strip() and (pt < 10 or (pt < 12 and len(t.strip()) > 30)):
                        warn.append(f"작은 글자: {n}장 '{name}' {pt:g}pt")
                        break
                lone = next((t for p in tf.paragraphs if tf.word_wrap is not False and p.text.strip()
                             for t in [lone_tail(p.text, width, size_of(p)[0] * (1.07 if size_of(p)[1] else 1))] if t), "")
                if lone:  # 조각 47(8바퀴 심사 2명: ''프로젝트 Backup' / 클릭')
                    warn.append(f"외톨이 줄: {n}장 '{name}'(마지막 줄에 '{lone}'만 남음: 상자를 넓히거나 글을 줄임)")
                three = next((t for pt, b, lines, t in rows if lines >= 3 and t.strip() and pt < TITLE_PT), "") if n > 1 else ""
                if three:  # 15바퀴 심사 3명: 좁은 카드 글머리가 '중간저장본 · 주요 / 데이터를 공유 / 드라이브에 저장'(기준 덱 0개)
                    warn.append(f"세 줄 글: {n}장 '{three.strip()[:20]}'(한 문단이 3줄 넘음: 낱말을 줄여 2줄로, 상자를 넓히거나 "
                                "굵은 제목 + 회색 설명 두 단으로)")
                nest = next((m[0] for p in tf.paragraphs for m in [NEST.search(p.text)] if m), "")
                if nest:
                    warn.append(f"겹괄호: {n}장 '{nest}'(괄호 안 괄호: 'GEN 일반(잔흠집)'처럼 괄호 하나만)")
                cut = split_label(tf, width)
                if cut:
                    warn.append(f"쪼갠 이름표: {n}장 '{cut}'(폭을 넓히거나 글을 줄임, 넣은 줄바꿈을 지움)")
                seen.append((visible(shape, box, need, rows), name))
                words.append((seen[-1][0], name, filled(shape)))
                if box[1] < sh * TITLE_ZONE and TITLE_PT <= max(pt for pt, *_ in rows) < (HERO if n > 1 else 999):
                    v = seen[-1][0]
                    onside = any(b[3] > 0.95 * sh and b[2] < sw / 2 and contains(b, v) for b in plain)  # 왼쪽 면(kit side) 위 제목
                    heads.append((v[1] + v[3], max(pt for pt, *_ in rows), sum(x[2] for x in rows), name, onside))
                centered = all(p.alignment == PP_ALIGN.CENTER for p in tf.paragraphs if p.text.strip())
                if n > 1 and not centered and len(rows) == 1 and rows[0][2] == 1:
                    tw = text_w(rows[0][3], rows[0][0] * (1.07 if rows[0][1] else 1))
                    if tw * WIDE_X < width and width - tw > WIDE_GAP:
                        content.append(((box[0], box[1], box[2], h), name, "wide"))
                        continue
                content.append(((box[0], box[1], box[2], h), name))
            else:
                plain.append(box)
                if box[2] * box[3] < BACK * sw * sh and not shape._element.tag.endswith("}cxnSp"):  # 연결선은 카드를 지나도 된다
                    seen.append((box, name))
                elif rounded(shape) and box[2] * box[3] >= BACK * sw * sh and not any(w.startswith(f"둥근 바탕: {n}장") for w in warn):
                    warn.append(f"둥근 바탕: {n}장 '{name}'(장을 덮는 바탕은 직사각형으로: 네 귀퉁이가 흰색으로 보임)")
            if has_text and URL.search(shape.text_frame.text):
                warn.append(f"주소 노출: {n}장 '{name}'(보이는 글은 짧은 이름, 주소는 고리에만)")
        cards = [b for b in plain if b[2] * b[3] < BACK * sw * sh]
        shapes = [(x, (x.left, x.top, x.width, x.height)) for x in slide.shapes if None not in (x.left, x.top, x.width, x.height)]
        said_at = [b for x, b in shapes if x.has_text_frame and x.text_frame.text.strip()]  # 글 있는 도형 자리
        blank = [b for x, b in shapes  # 글 없는 채운 칸: 다른 도형을 품지 않고, 글 있는 도형이 얹히지 않음(같은 자리 글상자 등)
                 if not (x.has_text_frame and x.text_frame.text.strip()) and filled(x)
                 and BLANK_H <= b[3] <= 1097280 and BLANK_W[0] <= b[2] <= BLANK_W[1]
                 and not any(o is not x and inside(ob, b) >= ob[2] * ob[3] > 0 for o, ob in shapes)
                 and not any(inside(t, b) * 2 > b[2] * b[3] or (b[0] <= t[0] + t[2] / 2 <= b[0] + b[2]
                                                                 and b[1] <= t[1] + t[3] / 2 <= b[1] + b[3]) for t in said_at)]
        near = chevron_near(shapes)
        if near:  # 조각 47(9바퀴 심사 3명: 꺾쇠가 점선 상자 테두리에 붙음)
            block.append(f"꺾쇠 붙음: {n}장 '{near}'(상자와 0.1in 미만: 상자 사이를 0.4in 이상 띄우고 꺾쇠를 그 가운데에)")
        stuck = next((x.name for x, v in shapes if solid(x) for b in cards if b[2] > CARD_MIN and b[3] > CARD_MIN
                      and b[2] * b[3] > 2 * v[2] * v[3] and contains(b, v) and FLUSH < b[1] + b[3] - v[1] - v[3] < NEAR), "")
        if stuck:  # 조각 47(11바퀴 심사 3명: 알약이 카드 아래 테두리에 0.025in로 붙음, 기준 덱 0.1in 이상)
            block.append(f"카드 끝 붙음: {n}장 '{stuck}'(카드 아래 테두리와 0.1in 미만: 카드를 키우거나 안 도형을 올림)")
        if len(blank) > BLANK:  # 조각 47(7바퀴 심사 2명: 구조 덱 2장 글 없는 색 블록 격자 '3초 안에 읽히지 않음')
            block.append(f"글 없는 색 칸: {n}장({len(blank)}개: 칸마다 이름 · 값을 넣거나 묶음 기둥 · 칩으로, 빈 칸 격자 금지)")
        for v, name in seen:  # 카드(더 큰 도형) 안에서 시작해 절반 넘게 안에 있는데 카드 끝을 넘음(알약이 카드 아래로 삐져나옴)
            for b in cards:
                if v != b and b[2] * b[3] > v[2] * v[3] and b[0] <= v[0] < b[0] + b[2] - OUT_TOL \
                        and b[1] <= v[1] < b[1] + b[3] - OUT_TOL and inside(v, b) * 2 > v[2] * v[3] and (
                        v[0] + v[2] > b[0] + b[2] + OUT_TOL or v[1] + v[3] > b[1] + b[3] + OUT_TOL):
                    block.append(f"카드 밖: {n}장 '{name}'(카드 끝을 넘음: 카드를 키우거나 글을 줄임)")
                    break
        top = 0
        if n > 1 and heads:
            bottom, pt, lines, tname, narrow = max(heads, key=lambda x: (x[1], -x[0]))
            top = bottom
            if lines > 1 and not narrow:  # 왼쪽 면 제목(kit side)은 여러 줄
                warn.append(f"제목 두 줄: {n}장 '{tname}'(한 줄로 줄임)")
            below = [v[1] for v, nm in seen if nm != tname and v[1] >= bottom - OUT_TOL]
            if below and not narrow and min(below) - bottom > TITLE_GAP:
                warn.append(f"제목 아래 빈 띠: {n}장 '{tname}'({(min(below) - bottom) / 360000:.1f}cm: 본문을 올리거나 "
                            "제목 아래 요지 한 줄)")
        for item in content:
            (x, y, w, hh), name = item[0], item[1]
            if x < -sw * OFF or y < -sh * OFF or x + w > sw * (1 + OFF) or y + hh > sh * (1 + OFF):
                block.append(f"장 밖: {n}장 '{name}'")
            if len(item) > 2 and not any(contains(b, item[0]) for b in plain):  # 카드 안 이름표는 봐준다
                warn.append(f"넓은 글상자: {n}장 '{name}'(글에 맞게 줄임)")
        for i, (a, an, *_) in enumerate(content):
            for b, bn, *_ in content[i + 1:]:
                ix = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
                iy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
                small = min(a[2] * a[3], b[2] * b[3])
                if ix > 0 and iy > 0 and small > 0 and ix * iy > OVERLAP * small:
                    block.append(f"겹침: {n}장 '{an}' · '{bn}'")
        if edge:
            warn.append(edge)
        if n > 1 and said > 2:  # 표지 · 간지(글 2줄 이하)는 본문 장이 아니다
            body.append((n, table))
            low = max((v[1] + v[3] for v, _ in seen if v[1] < sh - FOOT_ZONE and v[3] < sh * 0.9), default=sh)
            foot = min((v[1] for v, _ in seen if v[1] >= sh - FOOT_ZONE), default=0)
            end = max(((v[1] + v[3], name) for v, name in seen if v[1] < sh - FOOT_ZONE and v[3] < sh * 0.9), default=None)
            if foot and end and foot - end[0] < FOOT_GAP:
                block.append(f"꼬리 붙음: {n}장 '{end[1]}'(꼬리와 {max(0, foot - end[0]) / 914400:.2f}in: 0.2in 넘게 띄움, 위 도식 "
                             "높이를 줄여 올림)")
            if low < sh * LOW:
                warn.append(f"아래 빈 띠: {n}장(내용이 장 위 {low * 100 // sh}%에서 끝남: 도식 · 큰 숫자를 키우거나 덩이를 넓게 "
                             "놓음, 글이 적은 카드를 늘리지 않음)")
            on = lambda v: any(inside(v, b) * 2 > v[2] * v[3] for b in cards)
            mid = [(v, fill or on(v)) for v, _, fill in words if v[1] >= top - OUT_TOL and v[1] < sh - FOOT_ZONE]
            floating = sum(not x for _, x in mid)
            bones = sum(1 for b in plain if b[1] >= top - OUT_TOL and b[1] < sh - FOOT_ZONE and b[2] * b[3] < BACK * sw * sh)  # 선 · 띠 · 면
            if bones < 2 and floating >= FLOAT_MIN and floating >= FLOAT_SHARE * len(mid) and len(mid) - floating < ON_MAX:
                warn.append(f"면 없는 장: {n}장(본문 글 {floating}개가 면 없이 떠 있음: 카드 · 띠 위에 묶음)")
            if sum(rounded(x) and x.text_frame.word_wrap is not False and b[3] > PANE_H and b[2] > PANE_W and b[2] * b[3] < BACK * sw * sh for x, b in shapes) >= PANES:
                panes.append(n)
            real = [(v, x, need_h(x.text_frame, b[2] - x.text_frame.margin_left - x.text_frame.margin_right, TIGHT))
                    for x, b in shapes if x.has_text_frame and x.text_frame.text.strip() and b[1] < sh - FOOT_ZONE
                    for v in [visible(x, b, need_h(x.text_frame, b[2] - x.text_frame.margin_left - x.text_frame.margin_right, TIGHT)[0],
                                      need_h(x.text_frame, b[2])[1])]]
            warn += seams(n, real, seen, cards) + leans(n, real, seen, cards)
            pillars = {b for x, b in shapes if x.name.startswith("기둥 ") or b[3] > 0.95 * sh}  # kit columns 기둥은 높이를 같게 둔다(9바퀴)
            for b in (b for b in cards if b[3] > TALL and b not in pillars):  # 카드마다(7바퀴: 줄에서 가장 찬 카드로 보면 나머지 빈 카드를 놓침)
                kids = [v for v, _ in seen if v != b and inside(v, b) * 2 > v[2] * v[3]]
                if not kids:
                    continue
                gap_top, gap_low = min(v[1] for v in kids) - b[1], b[1] + b[3] - max(v[1] + v[3] for v in kids)
                if (b[3] - gap_low) / b[3] < FILL and gap_low > SLACK and gap_low - gap_top > TILT:
                    block.append(f"빈 카드: {n}장(카드 아래 {gap_low / 914400:.1f}in가 빔: 카드 높이를 글에 맞추거나 "
                                 "번호 · 글을 가로로 놓아 낮춤, kit anatomy 줄이면 한 줄 안 뜻 길이를 고르게)")
                    break
            def hollow(b):  # 카드 속 가장 큰 세로 빈 띠(안 도형 사이)
                iv = sorted((v[1], v[1] + v[3]) for v, _ in seen if v != b and inside(v, b) * 2 > v[2] * v[3]
                            and v[2] * v[3] < b[2] * b[3] * 0.9)
                end, gap = (iv[0][1], 0) if iv else (0, 0)
                for t, e in iv[1:]:
                    gap, end = max(gap, t - end), max(end, e)
                return gap
            def kids(b):
                return [v for v, _ in seen if v != b and inside(v, b) * 2 > v[2] * v[3] and v[2] * v[3] < b[2] * b[3] * 0.9]

            def low_gap(b):  # 카드 속 아래 빈 띠
                return b[1] + b[3] - max((v[1] + v[3] for v in kids(b)), default=b[1] + b[3])
            twins = [(a, b) for i, a in enumerate(cards) for b in cards[i + 1:] if a[3] > TALL and abs(a[1] - b[1]) < OUT_TOL
                     and abs(a[3] - b[3]) < OUT_TOL and (a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0])]
            row = lambda a: sum(abs(a[1] - c[1]) < OUT_TOL and abs(a[3] - c[3]) < OUT_TOL for c in cards)
            if any(abs(hollow(a) - hollow(b)) > UNEVEN or (a[3] > ROW_TALL and row(a) <= ROW_MAX and a not in pillars
                                                          and abs(low_gap(a) - low_gap(b)) > UNEVEN) for a, b in twins):
                block.append(f"카드 고르지 않음: {n}장(나란한 카드 하나만 속이 빔: 줄 간격을 고르게 하거나, 한 카드에만 있는 덧붙임을 "
                             "장 아래 띠 · 앞 장으로 옮김)")
            hollowed = any(x.startswith(f"빈 카드: {n}장") for x in block)  # 같은 카드를 두 번 말하지 않음
            for b in (b for b in cards if not hollowed and b[3] > BOX_H and b[2] * b[3] > BOX_AREA and b not in pillars):
                ks = kids(b)
                if not ks:
                    continue
                y0, y1 = max(b[1], min(v[1] for v in ks)), min(b[1] + b[3], max(v[1] + v[3] for v in ks))
                share = max(0, y1 - y0) / b[3]  # 글이 차지한 높이 몫(가로는 짧은 줄 · 칩이 흔해 보지 않음)
                if share < SPARSE_BOX:
                    block.append(f"휑한 상자: {n}장(카드 {b[2] / 914400:.1f}x{b[3] / 914400:.1f}in 높이의 {share:.0%}만 글: 카드를 글 높이의 "
                                 "띠 행으로 줄이거나, 갈래 머리는 띠 위 작은 칩 · 장 위 한 줄로)")
                    break
            if said <= SPARSE:  # 덱 품질 5규칙의 5(b)(docs/docs_deck.md 6.1절)
                warn.append(f"휑한 장: {n}장 '{first or table}'(글 {said}줄: 이웃 장과 합치거나 채움)")
        elif n > 1 and said and len(prs.slides) <= SHORT:  # 조각 45: 짧은 덱의 간지는 장만 차지한다
            warn.append(f"간지: {n}장 '{first}'(글 {said}줄: {SHORT}장까지의 덱은 간지 없이, 절 이름은 장 머리 작은 글로)")
    if len(body) >= 4 and len(panes) * 2 > len(body):
        block.append(f"둥근 카드 위주: {', '.join(map(str, panes))}장(본문 {len(body)}장 중 {len(panes)}장이 둥근 카드 묶음: 절반까지만. 나머지는 "
                     "flow · rows · side · band · axis · 큰 숫자 · 표로 꼴을 바꿈)")
    tabled = [(n, t) for n, t in body if t]
    if len(body) >= 4 and len(tabled) * 2 > len(body):  # 5(a): 표 장이 본문의 절반을 넘음
        warn.extend(f"표 위주: {n}장 '{t}'(본문 {len(tabled)}/{len(body)}장이 표: 도식 · 카드 · 칩으로)" for n, t in tabled)
    count = len(prs.slides)
    if want and count > want:
        block.append(f"장 수 넘침: {count}장 > {want}장")
    elif want and count < want:
        warn.append(f"장 수 모자람: {count}장 < {want}장")
    if not count:
        block.append("장이 없습니다")
    cover = [p.text for x in (prs.slides[0].shapes if count else ()) if x.has_text_frame
             and getattr(x.fill, "type", None) != 1 for p in x.text_frame.paragraphs
             if not only_names(p.text, (brand.get("team"), brand.get("author")))]  # 채운 칩(구조 문자열 seg의 원문 예시 칸)은 빼고 글상자만(MSO_FILL.SOLID)
    named = next((m[0] for t in cover for m in [FILE_NAME.search(t)] if m), None)
    if named:  # 조각 47(8바퀴 심사 3명: 표지 출처에 원본 파일 이름)
        block.append(f"파일 이름: 1장('{named}': 표지에는 주제 · 부제만)")
    words = [(t, set(w for w in re.findall(r"[가-힣A-Za-z][가-힣A-Za-z0-9]*", t) if len(w) > 1)) for t in cover]  # 날짜 숫자는 뺌
    again = next(((a, b) for i, (a, x) in enumerate(words) for b, y in words[i + 1:]
                  if alike(x, y)), None)
    meta = next((t for t in cover if META.search(t)), "")
    if meta:  # 조각 47(11바퀴 심사 3명: 표지 머리 글 '사용자 요청 사항'이 요청문을 그대로 드러냄)
        warn.append(f"표지 메타 문구: 1장 '{meta[:20]}'(요청 낱말 금지, 주제 · 부제만)")
    if again:  # 조각 47(9바퀴 심사 2명: 부제와 출처가 같은 말)
        warn.append(f"표지 되풀이: 1장('{again[0][:24]}' · '{again[1][:24]}': 같은 말은 한 번, 부제에서 겹치는 말을 뺌)")
    if count:
        more = cover_notes(prs.slides[0], brand, template)
        block, warn = block + more[0], warn + more[1]
    return {"slides": count, "block": block, "warn": warn}


def alike(x: set, y: set) -> bool:
    """두 글의 낱말이 겹치나: 한쪽이 다른 쪽에 든 낱말('개방' · '야간개방')도 같은 말로. 2개 넘고 짧은 쪽의 1/3 넘음(조각 70)"""
    a, b = sorted((x, y), key=len)
    same = sum(any(w in v or v in w for v in b) for w in a)
    return same >= 2 and same * 3 > len(a)


def seams(n: int, real: list, seen: list, cards: list) -> list:
    """굵은 제목과 바로 아래 설명이 따로 놓여 벌어짐(조각 70): 왼쪽 끝이 같은 이웃 글상자끼리"""
    for v, x, (_, rows) in real:
        if not rows[0][1] or len(rows[0][3].strip()) < 2 or not 13 <= rows[0][0] < TITLE_PT:
            continue
        under = [(u, r) for u, y, (_, r) in real if y is not x and abs(u[0] - v[0]) < OUT_TOL and u[1] > v[1]]
        if under:
            u, r = min(under, key=lambda t: t[0][1])
            same = [b for b in cards if inside(v, b) * 2 > v[2] * v[3]] == [b for b in cards if inside(u, b) * 2 > u[2] * u[3]]
            if any(s[1] >= v[1] + v[3] - OUT_TOL and s[1] + s[3] <= u[1] + OUT_TOL and s[0] < v[0] + v[2] and v[0] < s[0] + s[2] for s, _ in seen):
                continue  # 사이에 표 · 축이 있음
            if same and not r[0][1] and r[0][0] < rows[0][0] and u[1] - v[1] - v[3] > SEAM - INSET_Y:
                return [f"글 사이 틈: {n}장 '{rows[0][3].strip()[:20]}'(설명과 {(u[1] - v[1] - v[3] + INSET_Y) / 914400:.1f}in 벌어짐: 제목과 설명을 stack 하나로)"]
    return []


def leans(n: int, real: list, seen: list, cards: list) -> list:
    """넓은 띠 · 판 하나 안에서 내용이 위나 아래로 쏠림(조각 70). 높이가 같은 짝이 옆에 있으면 뺌"""
    at = {x.name: v for v, x, _ in real}
    for b in cards:
        if b[2] < BAND_W or not PANE_H < b[3] < BAND_H or any(c != b and abs(c[1] - b[1]) < OUT_TOL and abs(c[3] - b[3]) < OUT_TOL for c in cards):
            continue
        kids = [at.get(name, v) for v, name in seen if v != b and inside(v, b) * 2 > v[2] * v[3] and v[2] * v[3] < b[2] * b[3] * 0.9]
        if not kids:
            continue
        up, low = min(k[1] for k in kids) - b[1], b[1] + b[3] - max(k[1] + k[3] for k in kids)
        if up >= 0 and low >= 0 and abs(up - low) > LEAN:
            return [f"여백 어긋남: {n}장(띠 안 위 {up / 914400:.1f}in · 아래 {low / 914400:.1f}in: 세로 가운데로, band나 stack(anchor='m'))"]
    return []


def link(p) -> str:
    """문단 글 조각의 고리 주소(장에는 짧은 이름만 보이고 주소는 고리에만 있다, 조각 45): ' (고리: 주소)'"""
    found = [r.hyperlink.address for r in p.runs if r.hyperlink.address]
    return f" (고리: {' · '.join(found)})" if found else ""


def lone_tail(text: str, width: int, pt: float) -> str:
    """넣은 줄바꿈 조각마다 줄을 나눠(측정 wrap과 같은 낱말 단위) 두 줄 넘는데 마지막 줄이 한글 1 ~ 2자(뒤 문장부호 빼고)면 그 줄.
    글자 폭 어림이 넉넉하므로 pt와 pt x 0.93 두 어림 모두에서 외톨이일 때만(조각 47 검토: 한 줄에 드는 글의 거짓 알림)"""
    def tail(part, size):
        lines = split(part, width, size)
        end = lines[-1].strip().rstrip(".,)'’\"")
        return end if len(lines) > 1 and re.fullmatch(r"[가-힣]{1,2}", end) else ""
    return next((t for part in text.split("\v") for t in [tail(part, pt)] if t and tail(part, pt * 0.93)), "")


def slide_text(prs, names=()) -> str:
    """장에 들어간 글(장 순서, 발표 메모는 > 줄, 고리 주소는 문단 뒤 괄호): 상황판 글 검사 · 검수가 읽는다.
    names(표지의 팀 · 작성자)는 사람이 작성창에 쓴 값이라 뺀다(원문에 없는 숫자 · 이름으로 걸리지 않게)"""
    out = []
    for n, slide in enumerate(prs.slides, 1):
        out.append(f"## {n}장")

        def walk(shapes):
            for shape in shapes:
                if shape.shape_type == 6:  # 묶음(MSO_SHAPE_TYPE.GROUP)
                    walk(shape.shapes)
                elif getattr(shape, "has_table", False):
                    out.extend("| " + " | ".join(c.text.replace("\n", " ") for c in row.cells) + " |"
                               for row in shape.table.rows)
                elif shape.has_text_frame:
                    out.extend(f"- {p.text}{link(p)}" for p in shape.text_frame.paragraphs
                               if p.text.strip() and not (n == 1 and only_names(p.text, names)))
        walk(slide.shapes)
        if slide.has_notes_slide:
            out.extend(f"> {line}" for line in slide.notes_slide.notes_text_frame.text.splitlines() if line.strip())
        out.append("")
    return "\n".join(out).replace("\u00a0", " ")  # 만들기가 묶은 빈칸은 글 검사 · 검수에 보통 빈칸으로


def grids(out: Path) -> None:
    """연락판 grid/g-<n>.png: 장 그림 4개씩 2 x 2(칸 폭 784, 왼쪽 위에 장 번호)"""
    from PIL import Image, ImageDraw
    pages = sorted((out / "pages").glob("p-*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem)))
    if not pages:
        return
    (out / "grid").mkdir(exist_ok=True)
    for g in range(0, len(pages), 4):
        shots = []
        for p in pages[g:g + 4]:
            with Image.open(p) as im:
                shots.append(im.convert("RGB").resize((GRID_W, max(1, im.height * GRID_W // im.width))))
        ch = max(s.height for s in shots)
        sheet = Image.new("RGB", (GRID_W * 2 + 8, ch * 2 + 8), "white")
        draw = ImageDraw.Draw(sheet)
        for i, s in enumerate(shots):
            x, y = (i % 2) * (GRID_W + 8), (i // 2) * (ch + 8)
            sheet.paste(s, (x, y))
            draw.rectangle((x, y, x + 34, y + 18), fill="black")
            draw.text((x + 6, y + 3), str(g + i + 1), fill="white")
        sheet.save(out / "grid" / f"g-{g // 4 + 1}.png")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
        name, build, want, bwrap = cfg["project"], cfg["build"], cfg["pages"], cfg["bwrap"]
        if not (isinstance(name, str) and NAME.fullmatch(unicodedata.normalize("NFC", name)) and type(build) is bool
                and type(want) is int and want >= 0 and (bwrap is None or (isinstance(bwrap, str) and os.path.isabs(bwrap)))
                and all(isinstance(cfg[k], str) and os.path.isabs(cfg[k]) for k in ("root", "store"))):
            raise ValueError
        brand = {"logo": cfg.get("logo") is True, "logo_dir": cfg.get("logo_dir")} | {
            k: " ".join(str(cfg.get(k) or "").split()) for k in ("team", "author")}
        name = unicodedata.normalize("NFC", name)
        work, keep = Path(cfg["root"]) / name, Path(cfg["store"]) / name
        if not (work.is_dir() and keep.is_dir()):
            raise ValueError
        base, kept, lost = cfg.get("base"), work / "deck" / "edits.json", []
        edits = json.loads(cfg["edits"] if base else kept.read_text(encoding="utf-8") if kept.is_file() else "null")
    except (OSError, ValueError, KeyError, TypeError):
        print("config · 프로젝트 폴더가 맞지 않습니다", file=sys.stderr)
        return 2
    out = Path(a.out)
    tmp = Path(os.environ.get("TMPDIR") or out.parent / "tmp")
    template = next(iter(sorted((keep / "template").glob("*.pptx"))), None)
    files, warn, missed = [], [], []

    def done(ok: bool, error: str | None = None, pages=None, block=()) -> int:
        print(json.dumps({"result": {"ok": ok, "error": error, "pages": pages, "files": files, "block": list(block),
                                     "warn": warn, "missed": missed}}, ensure_ascii=False), flush=True)
        return 0

    if template:
        try:
            (out / "template.json").write_text(json.dumps(template_info(template), ensure_ascii=False, indent=1),
                                               encoding="utf-8")
            files.append("template.json")
        except Exception as e:  # 깨진 서식: 만들기는 서식 없이도 된다
            warn.append(f"서식을 읽지 못함({type(e).__name__})")
            template = None
    if not build:
        return done(True)
    src = work / "deck" / "build.py"
    if base:
        made = next(iter(Path(base).glob("*.pptx")), None)
        if made is None:
            return done(False, "고칠 pptx가 없습니다")
        logo_files(brand)  # 표지 검사가 쓴다
    else:
        if not src.is_file():
            return done(False, "deck/build.py가 없습니다")
        print(json.dumps({"progress": 0.1, "msg": "build.py 실행"}), flush=True)
        made, error = run_build(bwrap, src, template, tmp, brand)
        if error:
            return done(False, error)
    from pptx import Presentation
    try:
        prs = Presentation(str(made))
    except Exception as e:
        return done(False, f"만든 pptx를 열지 못함({type(e).__name__}: {str(e)[:200]})")
    prs.core_properties.author = prs.core_properties.last_modified_by = ""
    if base:
        state, missed = edit(prs, edits["state"], edits["edits"])
    else:
        no_word_break(prs)  # 화면에서 고칠 때 본 글(글머리로 바뀐 뒤)과 같게
        state = rebuild(prs, edits, set(re.findall(r"[0-9a-f]{6}", " ".join(DROP.findall(src.read_text(encoding="utf-8", errors="replace"))))))
        lost = state["lost"]
    (out / "edits.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    no_word_break(prs)
    doc = out / f"{name}.pptx"
    prs.save(str(doc))
    files.append(doc.name)
    report = measure(prs, want, brand, bool(template))
    if not base and cfg.get("logo") is True and not brand["logo"]:
        report["warn"].append("로고 없음: 서버에 로고 파일이 없어 로고 없이 만듦")
    report["warn"][:0] = [f"고친 글 안 보임: {e['s']}장 {e['where']} '{e['olds'][0][:40]}' -> '{e['new'][:40]}' ({e['id']})" for e in lost]
    report["warn"] += [] if base else code_notes(src.read_text(encoding="utf-8", errors="replace"))
    texts = [p.text for s in prs.slides for shape in s.shapes if shape.has_text_frame for p in shape.text_frame.paragraphs]
    report["block"] += [f"남은 자리표시: {x}" for x in leftover(texts)]
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "text.md").write_text(slide_text(prs, {brand["team"], brand["author"]} - {""}), encoding="utf-8")
    files += ["report.json", "text.md"]
    print(json.dumps({"progress": 0.5, "msg": f"{report['slides']}장 · PDF"}), flush=True)
    pdf, problem = to_pdf(doc, out)
    if pdf:
        files.append(pdf.name)
        to_pngs(pdf, out)
        page = to_html(out, name)
        files += [page] if page else []
        try:
            grids(out)
        except Exception as e:
            warn.append(f"연락판을 만들지 못함({type(e).__name__})")
    if problem:
        warn.append(problem + "(장 그림 없음)")
    files += [f"{d}/{p.name}" for d in ("pages", "grid") for p in sorted((out / d).glob("*.png"))] if pdf else []
    warn += report["warn"]
    return done(True, None, report["slides"], report["block"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ImportError as e:
        print(f"문서 라이브러리 없음: {e}", file=sys.stderr)
        sys.exit(1)
