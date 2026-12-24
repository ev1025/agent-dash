"""공공문서 흐름(조각 11): 올린 파일 하나의 글 뽑기 + 표지 낱말 찾기. 표준 라이브러리만(PDF만 pypdf)

실행: <파이썬> -I extract.py <파일> <확장자> [<메모리 상한 바이트>]
출력: JSON 한 줄 {"text": Claude에 줄 글, "marks": [{"word", "part", "around"}]}. 실패는 종료 코드 1(이유는 stderr)
- 상황판이 짧은 자식 프로세스로 부른다(시간 상한은 부르는 쪽, 메모리 상한 · nice는 리눅스에서 여기서 건다)
- XML은 해석하지 않는다(정규식만: 개체 확장 없음). zip은 항목 수 · 푼 크기 합 상한
- marks()는 상황판(public_docs_service.py)이 경로로 불러 요청 · 의견 · 목차 · 초안 검사에도 쓴다
"""
import html
import json
import re
import sys
import unicodedata
import zipfile

ZIP_ITEMS = 5000  # 값은 배치 때 실제 서식 · 자료로 확인(docs/docs_flow.md '한계 · 미실측')
ZIP_BYTES = 200 << 20
MARK_KO = ("대외비", "영업비밀", "보안과제", "비밀문서", "급비밀")  # 빈칸을 지우고 부분 일치. '비밀' 하나는 비밀번호 헛걸림이 많아 뺌
# 서식 칸 '보안과제 여부'(조각 68): 값이 분명히 아니라는 뜻이거나 비었을 때만 표지가 아니다. 헷갈리면 표지로 보고 사람이 확인한다
NO = re.compile(r"[^0-9A-Za-z가-힣]*(?:일반(?:과제)?(?![가-힣])|해당\s*(?:사항\s*)?없|해당하지|아니|부(?![가-힣])|비대상|비해당|미해당|없음|[NnXx](?![A-Za-z]))")
YES = re.compile(r"(?<![비미])해당(?!\s*(?:사항\s*)?없|하지)|(?<![가-힣])(?:예|네|여)(?![가-힣])|(?<![A-Za-z])(?:[Yy]es|[YyOo])(?![A-Za-z])|있음|비밀|대외비|보안")
TICK = re.compile(r"[■☑☒▣√✓✔]|\[\s*[vVxX]\s*\]|\(\s*[vVoO○]\s*\)")
BOX = re.compile(TICK.pattern + r"|[□☐▢]|\[\s*\]|\(\s*\)")
CHAR = re.compile(r"[0-9A-Za-z가-힣]")
MARK_LATIN = ("confidential",)  # 소문자로, 앞뒤가 영문자가 아닐 때만
AROUND = 20
PER_PART = 5  # 한 부분에서 낱말마다 보이는 자리 수
TAG = re.compile(r"<[^>]*>")
ATTR = re.compile(r"=\s*(?:\"([^\"]*)\"|'([^']*)')")
PARA_END = re.compile(r"</(?:w|a|hp):p>|<(?:w|a|hp):(?:br|cr|lineBreak)\b[^>]*>")  # 문단 끝 · 문단 안 줄바꿈
TAB = re.compile(r"<w:tab\s*/>|<hp:tab\b[^>]*>")  # 글의 탭(속성 있는 w:tab은 탭 자리 정의)
BODY = {"docx": re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml"),
        "pptx": re.compile(r"ppt/(?:slides|notesSlides)/[^/]+\.xml"),
        "hwpx": re.compile(r"Contents/section\d+\.xml")}
XML_LIKE = (".xml", ".rels", ".vml")


def value_no(line: str) -> bool:
    """'여부' 칸의 값이 분명히 아니라는 뜻인가. 네모 칸은 이름보다 앞에 있고 체크가 하나일 때만 체크한 것을 본다"""
    box, char, ticks = BOX.search(line), CHAR.search(line), list(TICK.finditer(line))
    if not box:
        return bool(NO.match(line)) and not YES.search(line)
    return bool(char) and box.start() < char.start() and len(ticks) == 1 and bool(NO.match(line[ticks[0].end():]))


def said_no(before: str, rest: str) -> bool:
    """표지 낱말 바로 뒤 글이 '여부' 칸이고 그 값이 아니라는 뜻이거나 비었는가. before는 그 줄의 낱말 앞 글"""
    m = re.match(r"\s*여\s*부", rest)
    if not m:
        return False
    line, _, more = rest[m.end():].partition("\n")
    if CHAR.search(line) or BOX.search(line):
        return value_no(line)
    line = next((x.strip() for x in more.splitlines() if CHAR.search(x)), "")  # 값이 아랫줄
    said = re.match(r"-?\s*답\s*:(.*)", line)
    if said:  # 요약의 추가 요청에 적은 답
        return not CHAR.search(said[1]) or value_no(said[1])
    if not line or before.lstrip().startswith("- ") and line.startswith(("- ", "#")) and not YES.search(line):
        return True  # 글이 끝났거나 다음 글머리: 빈 칸
    return value_no(line)


def marks(text: str, part: str = "") -> list:
    """표지 낱말이 걸린 자리: [{"word", "part", "around"(앞뒤 20자)}]. NFKC로 바꾼 뒤 본다(전각 · 호환 글자도 걸림)"""
    text = unicodedata.normalize("NFKC", text)
    at = [i for i, c in enumerate(text) if not c.isspace()]  # 빈칸을 지운 글의 글자마다 원래 자리
    packed, low, out = "".join(text[i] for i in at), text.lower(), []
    for word in MARK_KO:
        for m in [m for m in re.finditer(re.escape(word), packed) if not said_no(text[:at[m.start()]].rpartition("\n")[2], text[at[m.end() - 1] + 1:][:400])][:PER_PART]:
            out.append({"word": word, "part": part, "around": packed[max(0, m.start() - AROUND):m.end() + AROUND]})
    for word in MARK_LATIN:
        for m in list(re.finditer(rf"(?<![a-z]){word}(?![a-z])", low))[:PER_PART]:
            out.append({"word": word, "part": part, "around": " ".join(text[max(0, m.start() - AROUND):m.end() + AROUND].split())})
    return out


def decode(data: bytes) -> str:
    """XML 부분의 글자(UTF-16 BOM이면 그것, 아니면 UTF-8. 못 읽는 바이트는 바꿔 넣음)"""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8", "replace")


def plain(xml: str) -> str:
    """문단 끝 · 줄바꿈 · 탭을 글자로 바꾸고 태그를 지운 글"""
    return html.unescape(TAG.sub("", TAB.sub("\t", PARA_END.sub("\n", xml))))


def from_zip(path: str, ext: str) -> dict:
    texts, found = [], []
    with zipfile.ZipFile(path) as z:
        items = z.infolist()
        if len(items) > ZIP_ITEMS or sum(i.file_size for i in items) > ZIP_BYTES:
            raise ValueError("zip 항목 수 · 푼 크기 상한을 넘었습니다")
        for i in items:  # 읽는 양은 적힌 크기(file_size)까지다
            if not i.filename.lower().endswith(XML_LIKE):
                continue
            xml = decode(z.read(i))
            body = plain(xml)
            if BODY[ext].fullmatch(i.filename):
                texts.append(body)
            # 표지를 찾는 글: 태그 지운 글 + 모든 속성 값(워터마크 string · 민감도 레이블 · 문자 참조까지)
            attrs = " ".join(html.unescape(a or b) for a, b in ATTR.findall(xml))
            found += marks(f"{body}\n{attrs}", i.filename)
    return {"text": "\n".join(t.strip("\n") for t in texts if t.strip()), "marks": found}


def from_pdf(path: str) -> dict:
    import pypdf  # 없으면 ImportError: PDF 자료는 받지 않는다

    text = "\n".join((page.extract_text() or "") for page in pypdf.PdfReader(path).pages)
    if not text.strip():
        raise ValueError("글 없는 PDF는 받지 않습니다")
    return {"text": text, "marks": marks(text)}


def from_text(path: str) -> dict:
    with open(path, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp949")  # 둘 다 안 되면 오류
    return {"text": text, "marks": marks(text)}


def limit(mem: int) -> None:
    """리눅스: 주소 공간 상한 · nice 10(PC에는 resource가 없다)"""
    try:
        import os
        import resource
    except ImportError:
        return
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    os.nice(10)


def main(argv: list) -> int:
    path, ext = argv[1], argv[2]
    if len(argv) > 3:
        limit(int(argv[3]))
    if ext in BODY:
        out = from_zip(path, ext)
    elif ext == "pdf":
        out = from_pdf(path)
    else:
        out = from_text(path)
    sys.stdout.write(json.dumps(out) + "\n")  # ASCII JSON 한 줄
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:  # noqa: BLE001  어떤 실패든 종료 1(상황판은 "글을 뽑지 못했습니다")
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
