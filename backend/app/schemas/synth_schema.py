"""합성 탭: 요청 본문 모양"""
from typing import Any

from pydantic import BaseModel


class Preview(BaseModel):  # 모양 · 범위는 synth.Synth가 본다(400, 받은 값을 되돌리지 않음)
    seq: Any = None  # {tab: 탭 id 16자, n: 탭 안 번호}
    values: Any = None
    prompt: Any = ""
    peek: Any = False  # 조건 화면 눌러 보기(초안을 바꾸지 않음, 조각 18). 끌기는 보지 않는다


class Drag(Preview):  # 미리보기 칸 + 끌 점(모양 · 범위는 synth.Synth가 본다)
    preview: Any = None  # 끌 점을 잡은 미리보기 id
    point: Any = None  # 그 미리보기 result.drag의 점 이름
    xy: Any = None  # 놓은 자리(그 미리보기 그림 px)


class Edit(BaseModel):
    text: Any = None
    values: Any = None


class Look(BaseModel):  # 칸은 synth.Synth.look -> 작업 실행기가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None


class Advise(BaseModel):  # 모양 · 범위는 synth.Synth.advise가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None  # 조건 카드의 지금 값: 자세 + 고르는 칸
    prompt: Any = ""


class Save(BaseModel):  # 모양 · 범위는 synth.Synth.save가 본다(400, 받은 값을 되돌리지 않음)
    id: Any = None  # 작업 id 32자
    values: Any = None  # null = 그 줄을 지움
    list: Any = None  # 넣을 자세 목록(null = 목록 밖, 조각 31)
    name: Any = None  # 자세 이름 · 분류(null = 그대로, "" = 지움, 조각 33)
    group: Any = None


class ListName(BaseModel):  # 모양은 synth.Synth.add_list가 본다
    name: Any = None


class ListOrder(BaseModel):  # 모양은 synth.Synth.order_lists가 본다
    names: Any = None


class Reasons(BaseModel):  # 모양은 synth.Synth.set_reasons가 본다
    reasons: Any = None


class ListEdit(BaseModel):  # 모양은 synth.Synth.edit_list가 본다
    name: Any = None
    to: Any = ""  # 새 이름, null = 지움(빠지면 400)


class Mark(BaseModel):  # 모양은 synth.Synth.mark가 본다
    id: Any = None
    star: Any = ""  # true · false = 즐겨찾기, null = 지움


class Move(BaseModel):  # 모양은 synth.Synth.move가 본다
    ids: Any = None
    to: Any = None


class Pins(BaseModel):  # 모양 · 범위는 synth.Synth.pin이 본다
    ids: Any = None


class Batch(BaseModel):  # 모양 · 범위는 synth.Synth.batch가 본다(400, 받은 값을 되돌리지 않음)
    config: Any = None
    preview: Any = None  # 카드가 보인 합성 미리보기 id
    prompt: Any = None  # 생성 프롬프트(생성이 켜졌을 때만 봄). 장 수는 서버가 경우 수로(옛 화면의 count는 버림)
    samples: Any = None  # 샘플 몸 방향(조각 62, 생성이 켜졌을 때만 봄)
