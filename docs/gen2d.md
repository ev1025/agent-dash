# 2D 생성 · 조건

3D 묶음(Blender 깊이 · 실루엣)을 조건 삼아 Z-Image로 사람을 그리고, 자동 탈락 · 재시도 · 붙이기 · 후처리 · 라벨까지 만든 뒤 사람이 장마다 판정하는 기능. 조건(몸 방향 · 날씨 · 시간 · 카메라 · 옷 · 성별)의 모든 경우를 한 번씩 그리고, 샘플 2장을 먼저 보인다

- 2D 생성에는 이 저장소에 없는 별도 후처리 코드(config `m3d_src` 폴더의 `weather.py` · `m3_ext.py` · `img_box.py`, 필요한 함수는 4.3절)가 있어야 한다. `m3d_src`를 비워 두면 2D 생성(`zimage_gen`) · 조건 보기(`cond_look`) · 영상 합성(`video_compose`)이 등록되지 않고, 조건 칸의 시작은 3D 묶음까지만 돈다
- 생성 도구: `tools/design/2d/zimage/gen.py`(GPU 진입) · `post.py`(numpy · cv2 순수 함수) · 자체 시험 `test_post.py`
- 흐름: `workflows/yolo_synth/graph.py`(등록 `backend/app/services/flow_service.py` `FLOWS["yolo_synth"]`)
- 상황판: `backend/app/services/job_service.py`(등록 `ZIMAGE` · 큐 관문 · GPU 0 상주 허용 · 감시) · `backend/app/services/synth_service.py`(시작 · 상태 · 판정 기록 · zip · 그림 지우기)
- 화면: Design > Yolo Detect 조건 칸(`frontend/static/synth.js`) · 샘플 · 판정 칸(`frontend/static/gen.js`). 칸 나눔 · 판정 칸 세부는 `docs/yolo_detect.md`(조각 16 · 18)

## 1. 전체 길 · 요구 사항

### 1.1 길

1. 자세 칸에서 자세 · 카메라 · 배경을 정하고 미리보기
2. 조건 칸에서 몸 방향 · 조건 칩 · 프롬프트 · 샘플 몸 방향 -> [샘플 2장 만들기](K ≤ 2면 [K장 만들기], 생성 꺼짐이면 [이대로 시작])
3. `POST /api/synth/batch` -> 흐름 `yolo_synth`: `batch`(작업 `body_batch`, CPU) -> `sample`(작업 `zimage_gen`, 계획 1 · 2번) -> `sample_gate`(N > 2면 멈춤) -> `generate`(`zimage_gen`을 24장씩) -> `gallery`(멈춤, 장마다 승인 · 거부) -> `record`(`verdicts.json`)
4. 생성 한 장: 그리기(Z-Image-Turbo + ControlNet Union 깊이, 실루엣 둘레 inpaint) -> 사람 고르기 -> 자동 탈락이면 시드만 바꿔 다시 -> 붙이기 · 색 맞춤 -> 시간 · 구름 · 적외선 · 날씨 후처리 -> 상자
- Claude 호출 0. 승인분은 zip 내려받기(`docs/yolo_detect.md`(조각 29))로만 나간다

### 1.2 요구 사항

- 상황판 생성은 GPU 서버 GPU 0에서 허용
- 학습과 겹침: 같은 GPU를 쓰는 학습 큐가 학습 중이면 시작은 받고 생성 단계가 기다렸다가, 큐가 비면 시작한다
- 붙인 뒤 날씨 · 시간 · 카메라 후처리(사람을 만들어 오려 붙인 다음에 날씨 · 시간을 입혀야 배경과 색감이 맞는다)
- 합성 그림은 오래 두지 않고 자세 · 카메라 · 조건 값과 판정을 남겨 비교(그림 보관보다 어떤 자세 · 넣는 방식이 가장 정교한지 아는 것이 목적)
- 3D 화면에서 자세 · 카메라 · 프롬프트를 정하고 [만들기]로 생성까지
- 화면에 설명 문장을 붙이지 않는다(칸 이름 · 단추 글만)
- 2D 조합
  - 카메라 각도 · 자세 · 날씨 · 시간 · 프롬프트 · 배경 그림을 넣으면 샘플 두 장쯤을 보여 주고, 괜찮으면 정한 장 수만큼 만들어 확인한다. 각도는 카메라 기준 360도 돌린 몇 벌, 옷은 밝은색 · 어두운색, 사람은 성별 · 연령대를 고르거나 모두 만들 수 있게 한다
  - 3D 몸은 하나로 두고(프롬프트 + 키 비율로 조절) 성별 · 연령대를 여러 개 골라, 고른 대상만 조합해 한 번에 묶음으로 만든다(전체 고르기 · 풀기 포함)
  - 장 수는 숫자로 따로 정하지 않는다. 한 사람을 360도 여러 각도로 한 장씩 찍는 것이 한 벌이고, 고른 사람 종류마다 그 한 벌을 만든다. 기본 각도를 넣어 두고 뺄 각도만 표시해 빼며, 자세는 더할 수 있다
  - 날씨 · 시간 · 카메라 조건도 곱한다(장 수가 늘어도 됨). 사람 종류는 성별(남 · 여)만 나누고 연령 · 체형은 키 비율로 조절한다
- 눈 모습: 밝은 안개 속 쌓인 눈 · 그냥 쌓인 눈 · 눈이 오면서 쌓인 눈으로 나눈다. 밝을 때는 내리는 눈이 잘 찍히지 않고, 적외선에서는 눈 · 비가 하얗게 찍힌다
- 그 밖의 값 · 이름은 기본값(2절 · 3.4절)

### 1.3 하지 않는 것

| 하지 않는 것 | 잃는 것 | 다시 볼 때 |
|---|---|---|
| Claude 검수(QA) 단계 | 사람 판정만 | 요구가 있을 때 |
| 실제 실패 사례와 같은 배율 나란히 보기 | 판정은 그 실행의 장만 | 요구가 있을 때 |
| 의자 · 벤치 같이 붙이기 | 의자 앉음은 사람만 붙는다 | 앉음 장 판정 뒤 |
| 둘레 다시 그리기(배경 이음 재생성) | 가장자리는 색 맞춤 · 흐림만 | 판정 뒤 |
| 생성 결과를 원본 데이터셋 · 학습 목록에 바로 쓰기 | 승인분은 zip 내려받기로만 | 학습 쪽 절차가 정함 |
| 그림 오래 보관 | 지운 실행은 다시 만들어야 본다 | 저장이 필요해질 때 |
| 1280 × 720 밖 배경 | 다른 크기 배경으로는 생성 못 함 | `weather.py` 고정 크기를 풀 때 |
| 큐 자동 멈춤 · 학습 걸기 · 큐 고치기 | 큐는 사람이 다룸 | 요구가 있을 때 |
| 3D 여자 몸 · 아이 비율 · 직교표 | 성별 · 나이는 말 + 키 비율뿐, 두 차원 교차 칸은 비거나 치우칠 수 있음 | 판정 뒤 요구가 있을 때 |
| 3D 단계가 샘플 2장 몸만 먼저 그리기 | 장 수가 크면 샘플 전에 기다림이 김 | 흐름 구조를 바꿀 때 따로 |

## 2. 정한 값

| 항목 | 값 | 출처 |
|---|---|---|
| 생성 장비 | GPU 서버 GPU 0, 상황판 [만들기]만 | 요구 사항 |
| 학습과 겹침 | 큐가 학습 중이면 생성 단계가 기다렸다가 큐가 비면 시작(8절) | 요구 사항 |
| 후처리 차례 | 붙이기 + 색 맞춤 -> 시간 -> 구름 -> 적외선 -> 날씨 | 요구 사항(차례) · 기본값(값) |
| 그림 보관 | 최근 끝난 실행 5개(`KEEP_RUNS`)의 작업만, 판정 기록은 계속 | 요구 사항 · 기본값(5) |
| 생성 길 | 3D 묶음 깊이 -> Z-Image-Turbo + ControlNet Union 2.1(깊이), 실루엣 둘레 inpaint | 기본값 |
| 그리기 설정 | 9 steps · guidance 0 · 제어 세기 `CSCALE` 0.6(든 팔이 있는 장은 앞 3단계만 0.9, 7.2절) · 넓힘 28px(렌더 1024 기준) · 글 인코더 CPU | 기본값. 세기 0.8 · 0.9는 맨몸 깊이를 따라 전신복 · 등쪽 검은 맨몸 · 둘레 밝은 띠, 0.6은 옷 · 신발 · 머리카락이 나오고 자세는 그대로(같은 시드 후보 비교 12-13) |
| 라벨 클래스 | 누움(`lying_*`) = 1, 나머지 = 0(6절) | 기본값(2클래스) |
| 자동 탈락 | 7절 표 8가지 + 계획 잘림 | 기본값 |
| 재시도 | 자동 탈락에만, 시드만 바꿔 3번(시도 4번), 모델은 작업마다 한 번 올림 | 생성 규칙(`workflows/yolo_synth/CLAUDE.md`) |
| 통과 | 사람만(점수는 표시만) | 생성 규칙(`workflows/yolo_synth/CLAUDE.md`) |
| 장 수 | 경우 수 K = 보기 × 조건 칸마다 고른 값 수의 곱, 입력 칸 없음, `COUNT_MAX` 10,000 넘으면 거절(3절) | 요구 사항(1.2절) · 상한은 `docs/yolo_detect.md`(조각 18) |
| 생성 작업 하나 | 24장(`graph.CHUNK` = `render_batch.MAX` = `synth.BATCH_MAX`) | 결과 줄 64KiB · 비킬 때 잃는 몫 |
| 배경 | 1280 × 720 필수 | 기본값(`weather.py` 고정 크기) |
| 프롬프트 | 고정 머리말 + 사람 · 자세 말(+ 팔 말 · 얼굴 방향 말) + 옷 말 + 사용자 글 + 장면 말 + 끝말. 카메라 · 시간 · 날씨 말은 넣지 않음(후처리가 맡음, 5.2절) | 기본값(적외선 말은 옷 없는 회색 마네킹, 같은 시드 비교 12-13) |
| 금지 낱말 | 그림자(`BANNED`, 11.2절) | 생성 규칙(`workflows/yolo_synth/CLAUDE.md`) |
| GPU 상주 허용 | `gpu_resident_mib`(기본 0 = 상주 봐주지 않음) | 기본값 |
| GPU 붙기 | 도구가 torch import 직후 GPU를 먼저 잡음(감시 붙기 상한 120초 그대로) | 기본값 |
| RAM 문턱 | 시작 때 MemAvailable < 120GiB면 종료 1, 도는 중 자기 RSS > 40GiB 또는 MemAvailable < 80GiB면 종료 1 | 기본값 |
| 예상 시간 | 모델 올리기 110초(둘째 작업부터 13초) + 장당 7초, 최악은 장당 × 4 | GPU 서버 실측(18.2절) |
| 흐름 시작 | 조건 칸에서만(`own`), `POST /api/runs`는 400 | 기본값 |
| 생성 꺼짐일 때 시작 | 3D 묶음만 | 기본값 |

## 3. 조합 · 장 계획

### 3.1 등록표 · 상수

| 이름 | 값 | 같아야 하는 곳(대조 시험) |
|---|---|---|
| `jobs.CONDITIONS` | 날씨(맑음 · 구름 · 비 · 눈) · 시간(새벽 · 아침 · 점심 · 해질녘 · 저녁 · 야간) · 카메라(RGB · 적외선), `multi`, 기본 맑음 · 점심 · RGB | `post.ORDER` · `post.DEFAULT`(`test_batch`) |
| `jobs.PERSON` | 옷(무관 · 밝은 · 어두운, 기본 무관) · 성별(남 · 여, 기본 남), `multi`. 목록은 여기 한 곳 | `post.PERSON`이 값을 다 앎(`test_batch`) |
| `jobs.HEADS` | "0" ~ "330" 30°마다 12개(몸 방향 기본). 고를 수 있는 각은 1°마다(`heads` 칸 options 0 ~ 359) | |
| `jobs.COUNT_MAX` | 10,000 | `gen.COUNT_MAX` · 흐름 `count` `max` · `ZIMAGE` `count` `max` · `flow_schema.Resume` `decisions` · `reasons` 상한 · `GET /api/synth` `batch.gen.count_max`(`test_batch` · `test_synth`) |
| `jobs.BODY_BATCH["fields"]` | 몸 칸(보기 칸 뺌) + `heads` + 격자(`pitch` (20, 10, 1) · `dist` (4, 1, 1)) + `**CONDITIONS` + `**PERSON` + `scale`(`float` 0.5 ~ 1, 기본 1) | `rb.COND` = `list(CONDITIONS) + list(PERSON)`(`test_body` · `test_batch`) |
| `jobs.M3D_BATCH["fields"]` | 같이 `**PERSON`(mann3d 묶음도 `rb.COND`를 씀, manifest `conditions` 5칸) | `test_batch` |
| `render_batch.COND` | `("weather", "time", "camera", "clothes", "gender")` | 위 |
| `post.PERSON` | `{"clothes": ("무관", "밝은", "어두운"), "gender": ("무관", "남", "여")}`(성별 무관 = 옛 묶음 · 빈 칸) | `jobs.PERSON` |
| `graph.CHUNK` | 24 | `rb.MAX` · `synth.BATCH_MAX`(`test_batch`). 화면은 `GET /api/synth` `batch.gen.chunk`만 씀 |
| `synth.GEN_RELOAD_S` | 13(둘째 작업부터 모델 올리기, 실측 12 ~ 14초) | |
| `synth.PINS` · `synth.KEEP` | 4(담아 두는 미리보기 수) · 3(고정 밖에 남기는 끝난 미리보기 수) | |

- 옷 '무관' = 말하지 않음. 보통 값이라 `multi` 검사를 그대로 지나고, 무관과 다른 값을 같이 고르면 두 값으로 나눈다(섞임 검사 없음)
- 나이 · 체형은 칸 없이 키 비율(`scale`)

### 3.2 차원 · 몸 방향 · 자세

- 차원 6개, 차례 고정: `view`(보기 번호 0 ~ V − 1) -> `weather` · `time` · `camera` -> `clothes` · `gender`
- 보기 V = 고른 몸 방향 수 × `pitch_n` × `dist_n`. 3D 묶음은 고른 방향을 작은 각부터(`batch.plan`)
- 몸 방향: 기본 12개에서 빼거나 각도를 더함(마지막 하나는 못 뺌)
- 자세: 실행 하나 = 자세 하나. 자세가 여럿이면 자세마다 실행(`docs/yolo_detect.md`(조각 16))

### 3.3 `post.picked` · `post.plan`

- `post.picked(cond) -> dict`: manifest `conditions` -> `{칸: [고른 값]}`(ORDER 3칸 다음 PERSON 2칸, 값은 등록표 순). 빠짐 · 빈 목록은 ORDER 칸 `[DEFAULT]` · PERSON 칸 `["무관"]`, 목록이 아니거나 모르는 값이면 `ValueError`. 등록표에 없는 칸(옛 묶음의 `age`)은 보지 않는다
- `post.plan(dims, count, seed, first=()) -> list[dict]`, `dims = {"view": list(range(V)), **picked}`, `seed` = manifest `seed`
  - `full, rest = divmod(count, K)`: 모든 경우를 `full`번 + 나머지 `rest`줄. 나머지는 차원마다 값별 장 수 차 1 안(값 순서도 섞어 앞 값만 몰리지 않게), 마지막에 `random.Random(seed)`로 섞음
  - 입력(보기 수 · 고른 값 · N · 묶음 시드 · `first`)만으로 정해진다: 작업마다 다시 세어도 같은 계획
  - 샘플 = 계획 1 · 2번: 첫 줄 + 첫 줄과 다른 차원 수가 가장 많은 줄(같으면 앞 번호). 양산에서 다시 그리지 않는다
  - `first` = 샘플 k번의 보기 번호들(조각 62, 사용자가 고른 몸 방향): 1번 = 그 방향 보기의 줄, 2번 = 그 방향 보기 줄 가운데 1번과 다른 차원이 가장 많은 줄. 줄을 옮기기만 해서 나머지 계획 · 값별 장 수는 그대로. 그 방향이 계획에 없으면(N < K) 그 자리 줄의 보기만 바꾼다(그 방향 장 수가 1 어긋남). 두 칸이 같으면 그 방향 하나(2번은 그 방향 안에서 위 규칙)
  - ponytail 한계: 차원마다 고르게일 뿐, 두 차원 교차 칸(예 여 × 야간)은 비거나 치우칠 수 있다. 짝 전부가 필요하면 직교표
- 장 번호 i = 계획 차례 + 1(1 ~ N), 시도 시드 = `post.seeds(seed, i)`
- 값마다 장 수 = ⌊N ÷ m⌋ 또는 ⌈N ÷ m⌉(m = 그 차원 값 수). 새 실행은 N = K라 모든 경우를 한 번씩(`full` 1 · `rest` 0)
- N = K: `synth._make`가 등록표 검사를 지난 칸으로 센다(카드에 입력 칸 없음). K > `COUNT_MAX`면 400(11.2절)

### 3.4 기본값(장 수 설계)

| 항목 | 값 | 까닭 |
|---|---|---|
| 내장 몸 방향 | 0 ~ 330° 30°마다 12개 | 한 바퀴 다각도 |
| 기본 격자 | 내려다보는 각 20° 1개 · 거리 4m 1개 | 기본 = 한 사람 다각도 12장 |
| 키 비율 | 0.5 ~ 1(기본 1), 자세마다 | 나이 · 체형을 칸 없이 조절, 묶음 크기가 남 키라 1 이하 |
| 성별 기본 | 남(무관 없음) | 성별은 남 · 여만 나눔 |
| 같은 사람 옷 말 | 묶음 시드 · 성별 · 옷이 같으면 같은 문구(`person_seed`) | 한 사람의 다각도가 장마다 다른 옷이 되지 않게 |
| 옷 값 | 밝은 · 어두운 2개(어두운에 위아래 검은 옷도 듦, 5.2절) | 요구 사항 |
| 샘플 몸 방향 기본 | 자세 칸에서 맞춘 몸 방향 · 그 반대쪽에 가장 가까운 각(자세 칸이 0°이고 기본 12개면 0° · 180°) | 맞춘 각을 먼저 봄(조각 96), 반대쪽도 같이(조각 62) |

## 4. 생성 도구 `gen.py`

### 4.1 규약 · `job.json`

- 작업 규약(`docs/jobs.md`(조각 5)): `<zimage_python> gen.py --config job.json --out out`, stdout JSON 줄 `{"progress", "msg"}` / `{"result"}`, 종료 0 끝 · 1 실행 실패(모델 · GPU · RAM 문턱 · 상자 파일 검사) · 2 입력 오류(모델을 올리기 전). 문구 · 결과에 경로 없음
- torch · diffusers · ultralytics · transformers는 `load_gpu()` 안에서만 import. 그림자를 만드는 코드(`cast_shadow`)는 쓰지 않는다. guidance 0이라 부정 프롬프트가 듣지 않아 쓰지 않는다

| 칸 | 값 | 출처 |
|---|---|---|
| `batch` | 끝난 `body_batch` 작업의 `out/` 절대 경로 | 칸 종류 `job`이 작업 id를 바꿈(12.3절) |
| `background` | 배경 절대 경로(manifest `background`와 같은 이름) | 배경 칸 |
| `prompt` | 사용자 글(0 ~ 2000자) | 글 칸 |
| `count` | N(1 ~ `COUNT_MAX`). `null` · 없음 = V(옛 동작) | 흐름 |
| `start` · `stop` | 이 작업이 그릴 계획 자리 `[start, stop)`. `null` · 없음 = 0 · `count` | 흐름 |
| `samples` | 샘플 몸 방향 글자 1 ~ 2개(`"0"` ~ `"359"`, 겹침 없음). 없음 = 섞인 차례 | 흐름(조각 62) |
| `model` · `controlnet` · `yolo_seg` · `yolo_pose` · `m3d_src` | config 값 | `fixed` |

### 4.2 차례

1. 입력 확인(torch 없이, 어긋나면 종료 2): `job.json` 칸 · `prompt` 2000자 이하 · `count` · `start` · `stop`은 값이 있으면 `type is int`(bool 아님), 1 ≤ count ≤ `COUNT_MAX` · 0 ≤ start < stop ≤ count · stop − start ≤ `rb.MAX`(24)("입력 오류: count · start · stop") · `samples` 꼴 · `m3d_src`에 `weather.py` · `m3_ext.py` · `img_box.py`. manifest `n`(16의 배수) · `seed` · `cls`(0 · 1) · `posture`(`post.POSE` 열쇠) · `variants`, `conditions`는 `post.picked`로(틀리면 "묶음 목록(manifest.json)을 읽지 못했습니다"), `scale` 없으면 1 · 0.5 ~ 1 밖이면 "입력 오류: 묶음 목록의 scale(키 비율)은 0.5 ~ 1". 배경 이름 = manifest `background`(배경 없는 묶음은 생성하지 않음), 배경 크기 = 1280 × 720 = manifest `bg_size`. 변형마다 `name` · `head` · `pitch` · `dist` · `place {k, t}` · `box_bg` · `kp_bg`(17) · `sc`(17), `depth/` 16비트 · `mask/` png가 n × n
2. 환경: `HF_HUB_OFFLINE=1` · `YOLO_OFFLINE=1`(ultralytics가 불러올 때 온라인 확인을 하지 않고 사용 기록을 밖으로 보내지 않음), `model` 경로에 `/hub/`가 있으면 그 앞까지 + `/hub`를 `HF_HUB_CACHE`로. `XDG_CACHE_HOME` · `TORCH_HOME` · `YOLO_CONFIG_DIR` · `MPLCONFIGDIR` · `TRITON_CACHE_DIR`는 `$TMPDIR/<이름>`(bwrap에서 `/`는 읽기 전용). `OPENCV_IO_MAX_IMAGE_PIXELS` = 4096²(cv2를 불러오기 전)
3. RAM 지킴: 시작 때 한 번, 그 뒤 5초마다 스레드(`/proc/self/status` VmRSS · `/proc/meminfo` MemAvailable). 넘으면 `{"msg"}` 한 줄 뒤 종료 1
4. 계획 전체를 `post.plan`으로 세고 `[start, stop)`만 장 목록으로(장마다 이름 · 줄인 보기 행 · 조건 6칸 · 말)
5. `{"progress": 0, "msg": "모델 올리는 중"}` 뒤 `import torch` 바로 `torch.zeros(1, device="cuda")`(GPU 0을 먼저 잡아 감시의 붙기 상한 120초 안에 보이게)
6. 모델: `YOLO(yolo_seg)` · `YOLO(yolo_pose)`, `ZImageControlNetModel.from_single_file(controlnet, torch_dtype=bfloat16)`(forward를 `boost`로 감쌈, 7.2절), `ZImageControlNetInpaintPipeline.from_pretrained(model, controlnet=cn, torch_dtype=bfloat16)`, 글 인코더를 떼고 `.to("cuda")` 뒤 다시 붙임(CPU), `set_progress_bar_config(disable=True)`. ultralytics `crop_mask`를 상자 1.5배로 넓히는 패치(분할 마스크가 상자 밖 팔다리를 자르지 않게). API 이름은 GPU 서버 실제 생성으로 확인
7. 임베딩: 말마다 한 번(작업 안 캐시, 작업당 서로 다른 말 ≤ 24), `torch.no_grad()` 안에서 `encode_prompt` 뒤 `.detach()`(RAM 누수 막기). 시간 합은 `timing.embed_s`
8. 배경이 무채색(`post.gray`, 실제 적외선 영상)이면 RGB 요청도 적외선 후처리 · 눈 배경도 무채색
9. 눈 덮인 배경(이 작업에 눈 장이 있을 때만, 작업마다 한 번): 진행 줄 `"눈 덮인 배경 만드는 중"`, 같은 인페인트 파이프로 배경 전체를 다시 그림(마스크 전체, 조건 그림 = 배경 윤곽선 `post.canny`(Canny 100 · 200, 장면 구조를 지킴), 제어 세기 `SNOW_CSCALE` 0.8, 말 `post.SNOW_PROMPT[무채색]`(카메라 · 지붕을 말하면 그것을 그려 넣어 넣지 않음), 시드 = manifest seed). img2img는 세기 0.55 이하면 바닥 색이 그대로, 0.6 이상이면 구조물 · 배치가 바뀐 다른 장면이라 쓰지 않는다(12-13 실측). 비교용 후보 `SNOW_TRY`(지금 비어 있음)는 `out/snow_try_<세기>.jpg`(12-13 비교: 0.6은 구조가 무너지고 1.0은 장면 일부가 다른 것으로 바뀜). 눈 장은 이 배경 위에 그리고 붙인다
10. 장마다(7절 탈락 · 재시도): 그리기 -> 사람 고르기 -> 검사 -> 붙이기 -> 후처리 -> 상자 -> 저장
11. `out/result.json`을 쓰고 같은 내용을 `{"result": …}`로 낸다

- 진행 줄: 시도마다 `{"progress": (j − 1) / m, "msg": "i/전체 · 이름 · 시도 k"}`, 장 끝에 `{"progress": j / m, "msg": "i/전체 · 이름 · 통과"}`(탈락이면 사유). j = 작업 안 차례(1 ~ m, m = stop − start), i = 계획 번호. 전체 = N, 0부터 시작하는 작업(샘플)은 그 작업의 장 수(`stop`)

### 4.3 장 하나

- 보기 행 = manifest `variants[p["view"]]`, 장 이름 = `f"n{i:04d}_{보기 이름}"`(예 `n0001_v003_h120_p20_d40`)
- 키 비율 r = `post.height(p)` × manifest `scale` = `HEIGHT[성별]` × scale, 행 = `post.shrink(보기 행, r)`
- 말 = `post.prompt(posture, 사용자 글, 조건, person_seed(seed, p), 팔 말, 얼굴 방향 말)`. 팔 말 · 얼굴 방향 말은 보기(몸 방향 · 각)마다 계획 관절로(조각 55 · 64), 같은 보기는 같은 말
- 그리기(시도 k)
  - 렌더 공간(n × n, manifest `n`): 계획 실루엣 `mask/<이름>.png`, 깊이 `depth/<이름>.png`(16비트)
  - `control_image` = `post.ctrl_depth(깊이, DEPTH_SMOOTH)`(지금 0 = 다듬지 않음), `mask_image` = `post.grow(실루엣, post.grow_px(n))`, `image` = `post.plain(배경, 붙일 자리, n)`(붙일 자리 평균 밝기의 무채색 n × n, 눈 장은 눈 덮인 배경 기준)
  - `pipe(prompt_embeds=…, image=…, mask_image=…, control_image=…, controlnet_conditioning_scale=CSCALE, height=n, width=n, num_inference_steps=9, guidance_scale=0, generator=torch.Generator("cpu").manual_seed(시드))`, 든 팔이 있는 장은 앞 3단계만 0.9(7.2절)
  - 시드 = `post.seeds(manifest seed, i)[k]`
  - 비교용 사람 후보 `PERSON_TRY`((제어 세기, 깊이 다듬기 σ) 목록, 지금 비어 있음): 첫 시도 시드로 더 그려 `gen/<이름>_try_<세기>_<σ>.jpg`(붙이지 않음, 결과에 영향 없음). 12-13 비교에서 세기 0.6이 옷 · 등쪽 · 밝은 띠 모두 나아 `CSCALE`, σ6은 차이 없음(`DEPTH_SMOOTH` 0). 켜면 장마다 더 그려 시간 어림이 짧게 나오고 작업 파일 목록 상한(200)을 넘을 수 있다
- 사람 고르기: `yolo_seg.predict(그림, imgsz=n, conf=0.25, classes=[0], retina_masks=True)` -> 상자 · 확신도 · 마스크를 `post.pick`에
- 붙이기: 고른 마스크의 가장 큰 덩어리(`post.largest`) -> 물고 온 생성 바탕 빼기(`post.off_canvas`, 조각 97) -> 다시 가장 큰 덩어리 -> `feather` 투명도 -> `post.layer`(1px 깎기 · 변형의 `place {k, t}` affine으로 배경 공간 층) -> `post.blend`(색 맞춤 `harmonize(…, **post.HARM)`). 배경 공간에서 사람이 1px도 안 남으면 그 시도는 '작음'(재시도 대상)
- 후처리 적용 목록: 눈 장은 맨 앞에 `눈덮임`, 눈 장 차례대로 `post.SNOW_LOOK`(안개 · 덮임 · 합성눈)을 돌려 `apply_conditions(…, look=)`에
- 상자: 붙인 투명도 > 0.5의 상자(배경 px) -> `render_batch.box_text(상자, 1280, 720, cls=manifest cls)` -> `render_batch.check_box`로 다시 검사(어긋나면 종료 1, 라벨을 내지 않음)
- 점수(표시만): 상자 IoU(계획 대 고른 사람) · 마스크 IoU · 넓이비 · 확신도 · OKS(얼굴 검사 때 고른 자세 모델 관절 대 계획 관절, 렌더 공간. 한 장에 자세 모델 한 번) · `visibility`(둘레와 밝기 차 · 사람 안 무늬)
- `post.shrink(row, r)`: 원래 행을 고치지 않고 새 dict. 발밑 A = (`box_bg` 가로 가운데, `box_bg` 아래 끝), `place` k' = r k · t' = r t + (1 − r) A, `box_bg` · `kp_bg` = A + r (값 − A). r = 1이면 그대로. 렌더 공간(깊이 · 실루엣 · 자동 탈락 · 마스크 IoU)은 그대로, `(kp_bg − t) ÷ k`가 같아 OKS도 그대로, `plan_box` = 줄인 `box_bg`
- `post.HEIGHT = {"무관": 1, "남": 1, "여": 0.94}`(모든 r ≤ 1, 묶음 `size`는 남 키)
- 외부 코드(`m3d_src`, 이 저장소에 없음) 쓰기: `weather.py` · `m3_ext.py`는 파일에서 모듈로(`gen.load_mod`, 이름 캐시 없이), `img_box.py`는 꼭대기의 torch · ultralytics를 부르지 않게 `post.load_src(경로, ("feather", "harmonize", "visibility"))`로 함수 3개만(`iou`는 `post.iou`). 세 파일이 `m3d_src`에 없으면 종료 2
  - 있어야 하는 것: `weather.py`의 `apply(그림, 종류, rng, box=)` · 전역 `SOFT` · `SNOW_V`, `m3_ext.py`의 `post_dark(그림, 값 dict)`, `img_box.py`의 `feather(마스크)` · `harmonize(사람, 투명도, 둘레, rng, cmove, clo, llo)` · `visibility(그림, 사람 bool)`(값 2개). 가장 작은 꼴은 `test_post.py`의 `FAKE_SRC`
- 시험 끼우개: `gen.main(argv=None, load=None)`. `load(job, n)`이 `embed(글)` · `snowify(임베딩, 배경, 윤곽선 그림, 시드, 제어 세기) -> BGR 같은 크기` · `draw(임베딩, 바탕, 생성 자리, 깊이 틀, 시드, scale, early) -> BGR n × n` · `seg(그림) -> [(상자, 확신도, 마스크)]` · `pose(그림) -> [(상자, 17점, 확신도 | None)]` · `env`를 가진 객체를 돌려준다. 없으면 실제 GPU(`load_gpu`) + 오프라인 · 캐시 환경 + RAM 지킴. PC 시험은 가짜를 넘긴다

### 4.4 출력 · 결과 R

| 경로 | 내용 |
|---|---|
| `out/img/<이름>.jpg` | 최종 합성(JPEG 95), 통과한 장만 |
| `out/label/<이름>.txt` | YOLO 한 줄(클래스 = manifest `cls`), 통과한 장만 |
| `out/layer/<이름>.png` | 사람 층(배경 크기 BGRA, 붙인 자리 · 가장자리 그대로, 색 맞춤 · 조건 후처리 전), 통과한 장만. 영상 합성(`docs/yolo_detect.md`(조각 13))이 씀 |
| `out/gen/<이름>_a<k>.jpg` | 시도마다 생성 원본(n × n). 탈락 사유 보기용 |
| `out/snow.jpg` · `out/snow_try_*.jpg` | 눈 덮인 배경 · 비교용 후보(눈 장이 있을 때만) |
| `out/result.json` | 결과 R(아래, `{"result": R}`과 같음) |

| 칸 | 값 |
|---|---|
| `count` · `made` | 이 작업 장 수(stop − start) · 통과 수 |
| `prompts` | `{장 이름: words(...)}`: 장마다 바뀌는 조각만(계획 잘림 장 포함) |
| `prompt_frame` | `{"head": HEAD, "user": ONE 바꿈 뒤 사용자 글, "scene": SCENE, "tail": TAIL}`. 실제 말 = `", ".join`(head · `prompts[이름]` · user · scene · tail, 빈 것 뺌) = `post.prompt(...)` |
| `settings` | `{"steps": 9, "guidance": 0, "cscale": 0.6, "cscale_early": [0.9, 3], "depth_smooth", "grow", "n", "tries": 4, "seg_conf": 0.25, "drop", "post", "person"}`. `drop` = 자동 탈락 문턱 `{"person_conf", "pick_iou", "min_px", "blob", "fit_iou", "fit_area", "arm_far", "arm_hand", "face_conf"}`, `post` = 후처리 값 `{"time", "cloud", "ir", "weather", "bright", "snow_v", "dark_to", "ir_floor", "ir_lift", "gain", "bright_gain", "harmonize", "snow_look", "snow_cscale", "snow_prompt"}`(`snow_prompt`는 눈 배경을 만들었을 때만 글, 아니면 null), `person` = `{"who", "clothes", "height", "scale"}`. 문턱 · 값을 고친 뒤에도 옛 기록과 가르게 |
| `timing` | `{"load_s", "per_s", "total_s", "embed_s"}` |
| `env` | `{"torch", "diffusers", "transformers", "ultralytics", "gpu", "crop_wide"}` 판 · GPU 이름 · `crop_mask` 1.5배 패치가 불린 수(0이면 패치가 듣지 않음) |
| `items` | 장마다 `{"name", "i", "head", "pitch", "dist", "conditions"(5칸), "cls", "attempts": [{"seed", "drop"}], "drop", "img", "label", "layer", "box", "plan_box", "score", "applied"}`. 통과면 `drop` null · `img` · `label` · `layer` 경로(out 기준), 탈락이면 `drop` 사유 · `img` · `label` · `layer` · `box` · `score` null · `applied` 빈 목록. `i` = 계획 번호, `box` = 붙인 투명도 > 0.5의 정수 상자(배경 px, 끝 +1), `plan_box` = 줄인 `box_bg`. `score` = `{"box_iou", "mask_iou", "area_ratio", "conf", "oks", "vis_diff", "vis_tex"}`(`oks`는 자세 모델이 고른 사람을 못 잡으면 null). `applied` = 실제로 입힌 후처리(예 `["야간", "적외선", "비"]`, 눈 장 `["눈덮임", "안개"]`) |

- `prompts`를 전문으로 두지 않는 까닭: 사용자 글은 2000자까지라 24장 × 전문이면 결과 줄 상한(`jobs.RESULT_MAX` 64KiB, `ensure_ascii` 기준 한글 1자 6바이트)을 넘어 결과를 버린다(실행 실패). PC 어림(24장 · 시도 4번 · 조건 6칸 · 한글 2000자): 전문 약 333KB, 틀 한 번 약 44.7KB
- `gen.COUNT_MAX = 10_000`

## 5. 후처리 · 프롬프트 `post.py`

- 렌더 공간 = 3D 묶음의 n × n 화면(깊이 · 실루엣 · 생성 그림), 배경 공간 = 1280 × 720. 둘 사이는 변형의 `place {k, t}`: 배경 = k × 렌더 + t(Blender 엔진 `run.place`와 같은 식)
- 상자는 화소 경계 좌표 `[x0, y0, x1, y1]`(끝 = max + 1)

### 5.1 함수

| 함수 | 계약 |
|---|---|
| `SPAN = 1.2` | 깊이 그림 범위(선 키 단위) = 2 × `run.DEPTH_SPAN`. 시험이 `run.py` 글에서 읽어 대조 |
| `ctrl_depth(d16, smooth=0) -> uint8 (n, n, 3)` | mann3d 깊이 틀과 같은 꼴: 몸(값 > 0)은 `255 − 150 × (vmax − v) / (65534 / SPAN)`를 90 ~ 255로 자름, 바탕 0, 가우스 흐림 σ 1, 3채널. `smooth` > 0이면 그 전에 몸 안 깊이만 σ `smooth`로 흐림(실루엣 그대로) |
| `grow_px(n)` · `grow(mask, r)` · `edge(mask)` · `box_of(mask)` | `round(28 × n / 1024)` · 지름 2r + 1 타원으로 넓힘 · 바깥 1px 줄에 닿는지 · 참인 칸의 상자 |
| `warp(img, place, wh, interp)` | `[[k, 0, tx], [0, k, ty]]` affine. `INTER_AREA`이고 줄일 때는 먼저 `INTER_AREA`로 줄인 뒤 남은 몫만 옮김 |
| `plain(bg, mask_bg, n)` | 붙일 자리 평균 밝기의 무채색 그림(색 바탕이면 사람에 그 색이 번짐) |
| `off_canvas(mask, gen, plain)` | 사람 마스크에서 생성 바탕색 화소(바탕과 채널 차 ≤ `BG_TOL` 16 · 채도 ≤ `BG_CHROMA` 12)를 뺀다. 마스크 바깥 줄과 이어진 덩어리만(사람 안쪽 회색은 둠), 마스크의 `BG_MAX` 25% 넘게 빠지면 그대로(바탕과 같은 회색 옷). 분할이 손 끝 · 머리 옆 · 윤곽에서 바탕 회색을 물고 왔고 적외선 밝히기(`IR_LIFT`)가 그것을 흰 덩어리 · 흰 테로 만들었다. 실측 12-23(저장된 생성 그림 2장에 분할을 다시 돌림, CPU): 마스크의 2.7% · 3.6%가 빠지고 회색 테 · 덩어리가 없어짐, 바탕과 밝기가 같은 신발 밑창 끝이 조금 같이 빠짐 |
| `largest(m)` · `gray(img)` | 가장 큰 덩어리만 · 화소마다 (최대 − 최소 채널) 평균 < `GRAY_TOL` 2(실측: 적외선 0 · 낮 컬러 32) |
| `pick(boxes, confs, plan_box, area)` | 7.1절 '사람 없음' · '2명 이상'(셈은 확신도 0.25 이상만) |
| `iou(a, b)` · `around(box, w, h)` | 상자 IoU · 사방 25% 넓혀 그림 안으로 자른 정수 자리(색 맞춤 · 보임 재기 자리) |
| `check_mask(m, plan)` | 7.1절 '작음' · '조각남' · '생성 잘림' · '틀 어긋남' + `{"mask_iou", "area_ratio"}` |
| `plan_kp(row)` · `raised(kp, vis)` · `arms(kp, vis)` · `check_arms(m, plan, vis, area)` | 계획 관절을 렌더 공간으로 · 든 팔 손목 번호 · 팔 말 · '팔 어긋남'(7.2절) |
| `face(sc)` · `pose_of(poses, box)` · `check_face(sc, conf)` | 얼굴 방향 말 · 고른 사람의 자세 · '얼굴 방향'(7.3절) |
| `oks(pred, plan, vis, area)` | COCO 17점 시그마 |
| `picked(cond)` · `plan(dims, count, seed, first)` | 3.3절 |
| `height(cond)` · `person_seed(seed, cond)` · `shrink(row, r)` | 성별 키 비율 · 같은 사람 말 시드(묶음 시드 · 성별 · 옷 글자 시드) · 발밑 고정 줄임(4.3절) |
| `words(posture, cond, seed, arm, look)` · `frame(user)` · `prompt(posture, user, cond, seed, arm, look)` | 5.2절 |
| `canny(img)` | 윤곽선(Canny 100 · 200)만 255인 3채널: 눈 배경 조건 그림 |
| `seeds(seed, i, tries=4)` | `seed + 1000 × i + k`(k = 0 ~ 3) |
| `layer(gen, alpha, place, wh)` · `blend(bg, g_bg, a_bg, harmonize, rng)` · `paste(...)` | 투명도 1px 깎기 -> 배경 공간 층(색 · 투명도 float32) · 사람 상자를 사방 25% 넓힌 자리에서 `harmonize` -> 섞기 · 둘을 이은 것 |
| `layer_png` · `from_png` | 층 <-> BGRA png(투명도 0인 곳의 색은 0) |
| `apply_conditions(img, box, combo, seed, ext, gray_bg=False, look=None, alpha=None)` | 5.3절 차례. `ext` = `post_dark` · `weather` 모듈(시험이 바꿔 끼움). `gray_bg`: 시간 건너뜀 · 카메라를 적외선으로 봄. `alpha`: 붙인 사람의 배경 공간 투명도(적외선 조명) -> (그림, 적용 목록) |
| `load_src(path, names)` | ast로 이름이 맞는 최상위 함수 · 대입만 골라 `{"np", "cv2"}` 이름공간에서 실행(없는 이름은 KeyError) |
| `ORDER` · `DEFAULT` · `PERSON` · `POSE` · `WHO` · `CLOTHES` · `HEIGHT` · `HEAD` · `SCENE` · `TAIL` · `ONE` · `ARMS` · `FACE` · 문턱 · 후처리 값 | `ORDER` · `DEFAULT` · `PERSON` · `POSE` 열쇠는 등록표(`jobs.CONDITIONS` · `PERSON` · `POSTURES`)와 `test_batch`가 대조 |

### 5.2 프롬프트

- `words(posture, cond, seed, arm, look)` = 사람 + 자세 말(`POSE[posture]` 앞의 `a person`을 `WHO[성별]`로 한 번만 바꿈) + (빈칸) 팔 말 + `, ` 얼굴 방향 말 + `, ` 옷 말(무관이면 없음)
- `prompt(...)` = `", ".join`(머리말 `HEAD` · `words` · 사용자 글(`ONE` 바꿈) · `SCENE` · `TAIL`, 빈 것 뺌). `cond`가 없거나 사람 2칸이 다 무관이고 팔 · 얼굴 말이 없으면 조각 10 말과 글자까지 같다
- 옷 말 = `random.Random(seed).choice(CLOTHES[옷])`, seed = `person_seed(묶음 시드, p)`: 보기 · 조건이 달라도 같은 사람이면 같은 문구(한 사람의 다각도), 그리기 시드는 그대로 `seeds(seed, i)`

| 자리 | 말 |
|---|---|
| 머리말 `HEAD` | `CCTV security camera footage` |
| `stand` | `a person standing` |
| `sit_chair` | `a person sitting`(의자는 붙지 않으므로 말하지 않음) |
| `sit_floor` | `a person sitting on the ground` |
| `lying_back` | `a person lying on the ground on their back` |
| `lying_front` | `a person lying face down on the ground` |
| `lying_side` · `lying_side_l` | `a person lying on their side on the ground`(어느 쪽인지는 깊이 그림이 정함) |
| 사람 `WHO` | 무관 `a person` · 남 `a man` · 여 `a woman` |
| 팔 말 `ARMS`(조각 55) | 든 팔 1개 `with one arm stretched straight out above the head` · 2개 `with both arms stretched straight out above the head`. 든 팔이 없으면 없음 |
| 얼굴 방향 `FACE`(조각 64) | 계획 코 · 두 눈 보임(`sc`: 2 보임 · 1 카메라 반대쪽 · 0 화면 밖)이 다 2면 `facing the camera, face visible` · 다 1이면 `facing away from the camera, back of the head toward the camera, face not visible` · 섞이면 `head turned to the side, face seen in profile` · 0이 있거나 보임 꼴이 아니면(옛 묶음의 확신도) 없음 |
| 장면 `SCENE` | `daytime, outdoor`(카메라와 상관없이. 적외선 무채색 · 시간은 후처리) |
| 끝말 `TAIL` | `full body visible, fully clothed, wearing shoes, sharp focus, clear full body, realistic`(옷 · 신발이 빠지면 몸에 붙는 전신복 · 맨발로 그림) |
| 사용자 글 | 앞의 `a person in` · `a person wearing` · `one person in`은 `wearing`으로(사람을 두 번 말하면 옷을 흘림) |

- 얼굴 방향 말의 까닭: 생성 조건 그림은 사람 깊이 그림 하나라 앞모습 · 뒷모습이 거의 같다. 3D 계획에는 얼굴 점마다 카메라에서 보이는지가 이미 있다(Blender `kin.keypoints`. 예: 옆으로 누움 12방향 묶음에서 180° ~ 240°는 코 · 두 눈이 다 1, 90° · 120°는 다 2)
- `CLOTHES`
  - 밝은(8): `wearing a red jacket and blue jeans` · `wearing a white shirt and black pants` · `wearing a gray hoodie and light jeans` · `wearing a navy coat and beige pants` · `wearing a yellow jacket and gray pants` · `wearing a light gray jacket and blue jeans` · `wearing a white padded jacket and beige pants` · `wearing a sky blue shirt and khaki pants`
  - 어두운(12, 뒤 6개는 위아래 검은 옷): `wearing a dark navy jacket and dark jeans` · `wearing a charcoal gray coat and dark gray pants` · `wearing a dark brown coat and dark pants` · `wearing a dark green jacket and dark pants` · `wearing a dark gray hoodie and black jeans` · `wearing dark work clothes` · `wearing a black jacket and black pants` · `wearing a black hoodie and black pants` · `wearing a black padded coat and black trousers` · `dressed all in black, black top and black pants` · `wearing a long black padded coat and black pants` · `wearing a black tracksuit, black top and black pants`
- 예: `CCTV security camera footage, a woman lying face down on the ground, wearing a dark navy jacket and dark jeans, <사용자 글>, daytime, outdoor, full body visible, fully clothed, wearing shoes, sharp focus, clear full body, realistic`

### 5.3 후처리

- 사진 전체, 차례대로. `post_dark(im, {g, k, gray, desat, noise, seed})`, seed = 그 장의 마지막 시도 시드

| 단계 | 조건 | 값 |
|---|---|---|
| 시간 | 새벽 | g 1.3 · k 0.65 · desat 0.4 · noise 2 |
| | 아침 | g 1.05 · k 0.92 |
| | 점심 | 없음 |
| | 해질녘 | g 1.1 · k 0.8 · desat 0.35 · noise 2 |
| | 저녁 | g 1.4 · k 0.6 · desat 0.5 · noise 3 |
| | 야간 | g 1.8 · k 0.42 · desat 0.65 · noise 4 |
| 구름 | 날씨 구름 | g 1 · k 0.88 · desat 0.3 |
| 적외선 | 카메라 적외선 또는 무채색 배경 | g 1 · k 1 · gray |
| 날씨 | 비 | 밝음이면 `렌즈빗방울`(`weather.SOFT = True`), 아니면 `비` |
| | 눈 | `look`: 안개(밝은 안개, `SOFT = False`) · 덮임(날씨 없음) · 합성눈(`weather.SNOW_V = SNOW_V`, 2) |

- 시간 목표(`DARK_TO`, 회색 평균): 새벽 75 · 아침 115 · 해질녘 85 · 저녁 55 · 야간 40, 적외선은 `IR_FLOOR` 70 이상. 직전 그림이 목표 이하면 건너뛰고, 후처리 뒤가 목표보다 어두우면 원래 그림과 섞어 목표까지만. 무채색 배경은 시간 없음
- 적외선 조명(`IR_LIFT` 0.6): 적외선이고 장면이 어두우면(회색 평균 ≤ 110) 붙인 사람(배경 공간 투명도)만 감마 0.6으로 밝힌다. 투명도 0.5 이하(배경이 반 넘게 섞인 가장자리)는 밝히지 않고 1에서 다 밝힌다(밝은 테두리 막기). 적용 목록에는 따로 적지 않음
- 세기: 컬러 카메라의 빗줄기 · 내리는 눈은 `GAIN`(비 0.5 · 합성눈 0.6)만큼 섞고 밝음이면 `BRIGHT_GAIN` 0.5를 더 곱함. 적외선은 그대로(하얗게)
- 밝음 = 그 단계 직전 그림의 회색 평균 > 110(`BRIGHT`, 밝은 장면에는 빗줄기 · 물줄기를 넣지 않음). `weather.apply(img, 종류, rng, box=붙인 사람 상자)`, rng = `np.random.default_rng(시드)`. 모듈 전역(`SOFT` · `SNOW_V`)은 장마다 부르기 전에 정함
- 색 맞춤 `HARM` = cmove 0.15 · clo 0.8 · llo 0.85(그 코드의 기본값은 옷 색이 둘레 색으로 바뀌고 비쳐 보임)
- 시간 · 날씨 값은 판정 뒤 고칠 기본값이다

## 6. 라벨 클래스

- 2클래스: 0 사람(섬 · 앉음 · 굽힘) · 1 쓰러짐(생성 사진은 누워 멈춘 자세만)
- `tools/design/3d/image/blender/batch.py` `CLS = {"lying_back": 1, "lying_front": 1, "lying_side_l": 1, "lying_side": 1}`, 그 밖은 0. manifest `cls`와 `box/<이름>.txt` 첫 칸을 이것으로(`rb.box_text(…, cls=…)`)
- `gen.py`는 manifest `cls`만 쓴다(클래스를 다시 정하지 않음). `render_batch.CLS = 1`(mann3d 엔진)은 그대로

## 7. 검사 · 재시도

### 7.1 자동 탈락

- 계획 잘림: 계획 실루엣이 렌더 가장자리에 닿은 장은 그리지 않고 `drop` "계획 잘림"(시도 0번)
- 시도마다 이 차례로 첫 사유 하나

| 사유 | 조건 |
|---|---|
| 사람 없음 | 확신도 ≥ 0.25(`PERSON_CONF`)인 사람이 없거나, 계획 상자와 IoU 최대가 < 0.3(`PICK_IOU`) |
| 2명 이상 | 상자 가운데가 inpaint 자리(넓힌 실루엣) 안에 든 사람이 2명 이상 |
| 작음 | 고른 마스크 < 80px(`MIN_PX`), 또는 배경 공간에 1px도 안 남음 |
| 조각남 | 가장 큰 덩어리 < 마스크의 60%(`BLOB`) |
| 생성 잘림 | 고른 마스크가 생성 그림 가장자리 1px에 닿음 |
| 틀 어긋남 | 계획 실루엣과 마스크 IoU < 0.6(`FIT_IOU`) 또는 넓이비(큰 쪽 / 작은 쪽) > 1.5(`FIT_AREA`) |
| 팔 어긋남 | 든 팔의 손 자리에서 고른 사람 마스크까지 거리 > 0.05 × √계획 넓이(7.2절, 든 팔이 없으면 재지 않음) |
| 얼굴 방향 | 앞 · 뒤 계획인데 자세 모델 코 · 두 눈 보임이 반대(7.3절, 옆 · 화면 밖 · 확신도 없음은 재지 않음) |

- 재시도: 사유가 있으면 다음 시드로(시도 최대 4번 = 첫 + 재시도 3번). 4번 다 탈락이면 마지막 사유로 `drop`
- 사람이 거부한 장은 다시 만들지 않는다(흐름에 다시 만들기 길이 없음)
- 점수는 표시만. 통과 여부는 사람이 판정에서 정한다
- 사유 글은 조건 고치기 수정안 프롬프트(`synth.ADVISE`)에도 설명이 실린다

### 7.2 든 팔(조각 55)

- 든 팔(`raised`): 보이는 손목(9 · 10)이 몸통 축(엉덩이 가운데 -> 어깨 가운데) 방향으로 얼굴 점(0 ~ 4)보다 멀면. 보기(몸 방향 · 각)마다 계획 관절로 정함
- 든 팔이 있는 장만
  - 사람 그리기: 앞 3단계만 제어 세기 0.9, 뒤 6단계는 0.6(`EARLY = (0.9, 3)`). `boost`가 ControlNet forward를 감싸 남은 단계 수 동안 세기를 0.9로(파이프라인은 단계마다 controlnet을 한 번 부르고 단계별 세기 인자가 없다). 눈 배경 다시 그리기는 그대로(0.8)
  - 팔 말(5.2절)
  - 자동 탈락 '팔 어긋남': 몸 틀 검사를 통과한 장에서 든 팔의 손 자리(손목 + `HAND` 0.5 × (손목 − 팔꿈치), 팔꿈치가 안 보이면 손목)에서 고른 사람 마스크까지 거리(마스크 안이면 0)가 `ARM_FAR` 0.05 × √계획 넓이보다 멀면 다음 시드로
- 든 팔이 없는 장(서기 · 손 내린 자세)은 앞 단계 세기 · 팔 말 · 팔 검사 모두 없음: 서기에 앞 단계 세기를 쓰면 옷이 몸에 붙음(전신복 · 맨다리)
- 팔 말은 앞 단계 세기와 같이 써야 가는 팔 자리에 물건(검은 판 · 쇠파이프)이 아니라 팔이 나온다
- 손 자리 검사는 자세 모델 손목이 아니라 생성 사람 마스크로: 자세 모델은 앉기 · 눕기 자세를 잘못 읽어(OKS 0.14 ~ 0.30) 팔이 그려진 장도 떨어뜨림

### 7.3 얼굴 방향(조각 66)

- 팔 검사까지 통과한 장에 자세 모델을 돌려, 고른 사람 상자와 IoU가 가장 큰 사람(≥ 0.3)의 코 · 두 눈 확신도를 셈(≥ `FACE_CONF` 0.5 = 보임)

| 계획(`face(sc)`) | 탈락 |
|---|---|
| 앞(코 · 두 눈 다 보임) | 보임 1개 이하 |
| 뒤(다 가림) | 보임 2개 이상 |
| 옆 · 얼굴 점이 화면 밖 · 옛 묶음(보임 꼴 아님) | 재지 않음(옆은 먼 눈도 확신도가 높게 나옴) |

- 자세 모델에 맞는 사람이 없거나 확신도가 없으면(보임 칸이 없는 자세 모델) 재지 않음
- 얼굴 방향 말(조각 64)만으로는 다 잡지 못해 더한 검사(옆으로 누움 12각 비교에서 150°는 말이 있어도 애매)

## 8. GPU · 학습 큐 관문

### 8.1 큐 관문(등록표 칸 `queue_gate`가 있는 도구, 지금 `zimage_gen`)

- `jobs.procs(root="/proc") -> list[tuple[int, str]] | None`: 셸 스크립트를 돌리는 프로세스(cmdline 첫 칸 이름이 `bash` · `sh`, 둘째 칸이 빈 글 · `-`로 시작하지 않음)의 (PID, 명령 줄(NUL을 빈칸으로)). 러너를 찾는 `pgrep -f` · `grep` · `bash -c` 명령 자체는 세지 않는다. 사용자 구분 없이 본다(러너가 다른 계정이어도 잡게). 막 끝난 PID(`FileNotFoundError` · `ProcessLookupError`)만 건너뛰고, 그 밖의 읽기 오류(권한)이거나 `/proc/self/mountinfo`의 `/proc` 줄에 `hidepid`(0 · off 밖)가 있거나 `/proc`가 없으면 None(관문은 닫힌 쪽)
- `jobs.kids(pid, root="/proc") -> list[str] | None`: `/proc/<pid>/task/<pid>/children`의 자식마다 `comm`. 막 끝난 자식은 건너뛰고, 프로세스가 막 끝났으면 [], 못 읽으면 None
- `Jobs.queue_state() -> "멈춤" | "빔" | "도는 중" | "읽지 못함" | "설정 없음"`: config `gpu_queue_runners`의 정규식에 맞는 러너가 없으면 "멈춤", 러너마다 자식이 `sleep`뿐이면 "빔"(러너는 큐 파일에 다음 줄이 없으면 `sleep 60`으로 쉼), 그 밖(학습 중 · 줄을 읽는 순간 · 자식 없음)은 "도는 중". `QUEUE_OPEN = ("멈춤", "빔")`
- `Jobs.start`: sandbox 확인 뒤 · GPU 확인 앞에서 "도는 중"이면 409 `QUEUE_BUSY` "학습 큐가 학습 중"(흐름 단계가 받아 기다림), `QUEUE_OPEN` 밖이면 503 "프로세스 목록을 읽지 못함"
- ponytail 한계: 러너는 셸 스크립트이고 쉴 때 `sleep`만 띄운다고 본다. 다른 꼴 러너가 생기면 셸 이름 목록 · 쉼 판정을 config로

### 8.2 GPU 0 상주 허용(config `gpu_resident_mib`, 모든 GPU 도구)

- `gpu_check() -> (문제 | None, 상주 PID frozenset)`
- GPU 0 위 프로세스가 있을 때: `gpu_resident_mib > 0`이고 모두 메모리 값이 있고([N/A] 없음) 합 ≤ `gpu_resident_mib`이면 상주로 봐줌, 아니면 409 "다른 프로세스에서 GPU 0 사용 중"
- 메모리: GPU 0 사용량 > `gpu_idle_mib` + 상주 합이면 409 "GPU 0 메모리 사용 중"
- 기본 0이면 하나라도 있으면 거절

### 8.3 감시(`_watch`)

- 상주 PID 묶음을 `job.residents`로 받아 `gpu_verdict(st, leader, want, seen, residents=frozenset(), cap=0)`
- 상주 PID는 남의 것으로 치지 않되, 상주 메모리 합 > `cap`이거나 [N/A]면 `RESIDENT_GREW` "상주 프로세스가 GPU 0을 더 쓰기 시작해 비켰습니다"
- 새 PID는 `YIELD`(비킴)
- `queue_gate` 도구면 `QUEUE_POLL_S`(1초)마다 `queue_state()`를 보고(GPU는 `GPU_POLL_S` 5초마다) "도는 중"이 연달아 두 번이면 `QUEUE_BACK` "학습 큐가 다시 돌아 비켰습니다"로 비킴(SIGKILL). 한 번만 보이는 것(러너가 깨어 큐 파일을 읽는 순간)으로는 비키지 않는다. 학습 프로세스가 GPU를 잡기 전(파이썬 · torch 올리기)에 비키려고 nvidia-smi보다 자주 본다
- 자식 환경: `CUDA_VISIBLE_DEVICES="0"` · `CUDA_DEVICE_ORDER=PCI_BUS_ID` · `HF_HUB_OFFLINE=1` · `HF_TOKEN_PATH=/dev/null`은 `turns.FIXED_ENV`. `HF_TOKEN_PATH`: 공용 `HF_HOME`의 `token`이 다른 사용자 것(권한 600)이면 `huggingface_hub`가 읽다가 `PermissionError`로 죽는다. 쓰는 모델은 모두 받아 둔 것이라 토큰이 필요 없다
- RAM: 도구 안(4.2절 3번)

### 8.4 흐름 쪽 기다림

- 생성 단계 시작이 409(큐 학습 중 · GPU 0 바쁨)면 `Run._start`가 거절하지 않고 `flows.WAIT_S`(5초)마다 다시 건다. 기다리는 동안 실행 meta `wait` = 이유(실행 목록 배지 "대기", 진행 막대 숨김), '도는 실행 1개'(`Runs._busy`)에 세지 않아 다른 흐름을 막지 않는다
- 이유가 `OTHER_RUN` "다른 흐름 실행이 도는 중"이면 센다: 그 실행은 다른 실행의 짧은 단계(예: 기록만인 판정 약 1초)가 끝나길 기다리는 것이라, 안 세면 그 낮잠 동안 새로 건 실행이 앞지른다
- 걸기 전에 실행 잠금 안에서 같은 줄(lane)의 앞선 실행을 본다(합성 흐름은 등록표 `queue`라 3D 묶음 작업도): 다른 도는 실행이 있으면 "다른 흐름 실행이 도는 중", 먼저 건 실행이 기다리면 "먼저 건 실행이 기다리는 중"(`AHEAD`)으로 걸지 않는다(기다리던 실행은 하나씩, 건 순서대로). 같은 이유면 meta를 다시 쓰지 않는다
- 생성 작업이 `QUEUE_BACK`으로 끝나면 같은 단계가 다시 기다려 새 작업으로(앞 작업은 `jobs.forget`). 취소하면 바로 끝. 503(못 읽음)은 실패 · 이어 하기 됨

## 9. 흐름 `yolo_synth`

### 9.1 등록(`flows.FLOWS["yolo_synth"]`)

- `label` "YOLO 합성", `own` 참(조건 칸 시작만, `POST /api/runs`는 400 "이 흐름은 합성 화면에서만 시작합니다"), `queue` 참(다른 실행이 돌아도 시작 · 답을 받고 작업마다 앞선 실행을 기다림), `max_attempts` 1 · `claude_max` 0, 규칙 `synth_protect`(`hooks.json`, `docs/rules.md`(조각 3))
- `steps`: `[["batch", "3D 묶음"], ["sample", "샘플"], ["sample_gate", "샘플 확인"], ["generate", "생성"], ["gallery", "판정"], ["record", "기록"]]`
- `fields`: `**BODY_BATCH["fields"]`(몸 방향 · 사람 2칸 · 키 비율 포함) + `background`(꼭) + `prompt`(`ZIMAGE`와 같음, `min` 0 · `max` 2000) + `count`(`int` 1 ~ `COUNT_MAX`, `optional`, 서버가 K를 넣음) + `samples`(`ZIMAGE`와 같음)
- `Runs.start(name, config, own=False)`: `check_fields` 뒤 업로드 · 배경 칸은 받은 이름으로 되돌려 실행 입력에 둔다(서버 경로를 입력에 두지 않고, `run.tool`이 작업 실행기에서 다시 바꾸게)
- `listing()`의 흐름 칸에 `own`, `detail()`의 `run`에 `jobs`(`{단계 열쇠: 작업 id}`), 목록 요약(`flows.summary`)에 입력 `count` · `posture`
- `Runs.synth_use`: `main.py`의 `create_app`이 `synth_tab.approved`를 넣음(기록 단계의 쓴 자세 '승인')
- `own` 흐름에서 `run.tool`이 끝난(결과 없는) 앞 작업을 새 작업으로 갈아 끼우면 앞 작업은 `jobs.forget`(어느 실행에도 안 걸려 그림 지우기가 못 지우므로)

### 9.2 상태 · 단계

- 상태 칸: `input` · `attempt` · `batch`(묶음 작업 id) · `gen`(첫 생성 작업 id = 샘플 작업, 옛 실행은 `generate` 작업) · `result`(합친 결과) · `decisions` · `reasons` · `boxes` · `stopped` · `pre` · `feedback` · `fail`
- N = `input["count"]`(새 실행은 늘 K), 없으면 V = (`len(heads)` 또는 옛 `head_n`) × `pitch_n` × `dist_n`(옛 실행)

| 단계 | 하는 일 |
|---|---|
| `batch` | `run.tool("batch", "body_batch", input에서 prompt · count · samples와 None 뺀 것)` |
| `sample` | `run.tool("sample", "zimage_gen", {batch, background, prompt, count: N, start: 0, stop: min(2, N), samples})` -> `gen` = 작업 id · `result` = `add(None, 작업 id, R)`. 결과 줄이 없으면 `fail` |
| `sample_gate` | `fail`이거나 N ≤ 2면 그대로 지남. 결과 꼴이 틀리면 `{"fail": "생성 결과 모양이 맞지 않습니다"}`. 아니면 '미판정' 기록을 한 번 쓰고(쓰기 실패는 넘어감) `interrupt(9.3절 꼴)`. 답 `approve` -> `{"feedback", "pre": {decisions, reasons}}`(미리 한 판정이 있으면 바로 기록), `reject` -> 후보마다 `reject` + 사유 + `stopped` 참 |
| `generate` | s = `len(result["items"])`(상태에 `result`가 없으면 0: 옛 체크포인트), `[s, N)`을 `CHUNK`씩 잘라 차례로 `run.tool(열쇠, "zimage_gen", {…, start: a, stop: b})`, 열쇠 = `generate` · `generate_2` · `generate_3` …. 결과마다 `add`. `gen`이 없으면 첫 작업 id |
| `gallery` | `fail`이면 지남. 후보 = 통과 장 전부(샘플 2장 포함), 후보 0이면 멈춤 없이 `record`(`decisions` 빈 dict). 있으면 판정 기록(샘플에서 미리 한 판정 · 샘플 확인 의견 포함)을 한 번 쓰고 `interrupt(내용)` -> 답의 `decisions` · `reasons` · 의견(샘플 확인 의견 + 갤러리 의견, 빈 것 빼고 줄바꿈으로 이음) |
| `record` | `run.dir / "verdicts.json"`을 임시 파일 -> `os.replace`(판정으로 덮어씀). 승인 1장 이상이면 `run.runs.synth_use(input, 실행 id)` |

- 길: `START -> batch -> sample -> sample_gate`, `sample_gate` 뒤 갈림 `after_sample`(`fail`이면 END, 상태에 `decisions`가 있으면(빈 dict 포함) `record`, 아니면 `generate`), `generate -> gallery`는 보통 edge(옛 체크포인트의 다음 단계 `generate` · `gallery`가 같은 이름 통로 `branch:to:<단계>`로 남게), `gallery` 뒤 갈림(`fail`이면 END, 아니면 `record`), `record -> END`
- `add(res, job, R)`: `res`가 None이면 `R`을 바탕으로. `items` += `[x | {"job": job} for x in R["items"]]`, `prompts` |= `R["prompts"]`, `count` · `made` 더함, `timing`은 목록 `[R["timing"] | {"job": job}, …]`, `settings` · `env` · `prompt_frame`은 첫 작업 것
- 한 단계 안의 작업 나눔이라 다시 돌면 끝난 작업은 결과만 받는다(`run.tool`). 학습 큐가 다시 돌아 비키면 그 열쇠만 새 작업(`QUEUE_BACK`), 그 밖 실패는 실패 · 이어 하기 됨 -> 이어 하면 끝난 앞 작업은 그대로
- N = 50이면 작업 3개(`sample` 2장 · `generate` 24장 · `generate_2` 24장)
- 샘플 미리 판정(`pre`) · 거부 사유(`reasons`) · 그만둠(`stopped`)의 세부는 `docs/yolo_detect.md`(조각 42 · 81)

### 9.3 멈춤 꼴

```json
{"kind": "sample", "job": "<샘플 작업 id>", "batch": "<묶음 작업 id>", "count": 50,
 "candidates": [{"name", "img", "box", "plan_box", "cls", "head", "pitch", "dist", "conditions", "score", "tries", "job"}],
 "drops": [{"name", "drop", "tries", "gen": "gen/<이름>_a<k>.jpg 또는 null", "job"}]}
```

- `gallery` 꼴: `kind` "gallery" · `job` = `gen` · `batch` · `candidates` · `drops`(위와 같은 칸, 옛 장은 `x.get("job") or gen`) + 샘플에서 미리 한 판정이 있으면 `pre: {decisions, reasons}`
- 두 장 다 자동 탈락이면 후보 0 · 탈락 2

### 9.4 재개(`POST /api/runs/<id>/resume`)

| 걸린 멈춤 | 몸 | 답 |
|---|---|---|
| `sample` 승인([N장 만들기]) | `{"action": "approve", "feedback"}` + 미리 한 판정이 있으면 `decisions`(후보 가운데 일부) · `reasons`(거부한 장마다) | 202 -> `generate`. 후보 밖 판정 422 "샘플 후보의 판정만 보내세요" |
| `sample` 그만두기 | `{"action": "reject", "feedback", "reasons"}`(후보마다 사유, 후보 0이면 없이) | 202 -> 후보 '거부' + 사유로 `record` -> 끝(`done`, 생성 작업 없음). 사유가 후보와 어긋나면 422 "그만두는 사유를 보내세요" |
| `gallery` | `approve` + `decisions` 열쇠 = 후보 이름 집합(10,000개까지) + 거부한 장마다 `reasons` | 202. 어긋나면 422 "장마다 승인 · 거부를 보내세요" · "거부한 장마다 사유를 보내세요" |
| `sample` 승인 · `gallery` + `boxes`(조각 103) | 고친 사람 상자 `{이름: [x0, y0, x1, y1]}`(후보 것만, 그림 px 정수) | 202. 후보 밖 422 "후보 장의 상자만 보내세요", 그림 밖 · 뒤집힘 422 "상자가 그림 밖이거나 뒤집혔습니다" |
| 그 밖 멈춤 + `decisions` | 아무 몸 | 422 "이 단계는 장별 판정을 받지 않습니다" |
| 실패 · 중단 | `{"action": "continue"}` | 이어 하기 |

- 합성 흐름은 등록표 `queue`라 다른 실행이 돌아도 시작 · 답을 받고(`BUSY` 409 없음), 작업은 `Run._start`가 앞선 실행이 비킬 때까지 기다려 건다(8.4절)
- 샘플 멈춤은 GPU를 쥐지 않고 '도는 실행'에 안 센다(`waiting`). 취소하면 그 자리에서 끝, 기록은 샘플 2줄 '미판정'
- 답 = `{"action", "feedback"}` + 보냈을 때만 `decisions` · `reasons`

## 10. 기록 · 보관 · 내려받기

### 10.1 판정 기록 `var/runs/<실행 id>/verdicts.json`(실행마다 1개, 덮어씀)

| 칸 | 값 |
|---|---|
| `run` · `created` | 실행 id · 실행 meta `created`(시각을 새로 재지 않아 다시 돌아도 같음) |
| `batch` · `gen` | 묶음 작업 id · 샘플 작업 id(옛 기록은 `generate` 작업) |
| `input` | 실행 입력(자세 · 시드 · 관절 값 · x · y · size · 배경 이름 · 몸 방향 · 조건 · 사람 2칸 · 키 비율 · 격자 · 프롬프트 · `count` · `samples`) |
| `prompts` · `prompt_frame` · `settings` · `env` | 합친 결과의 것(옛 기록은 `prompts` = 카메라 열쇠, `prompt_frame` 없음) |
| `timing` | 작업마다 목록(옛 기록은 dict) |
| `feedback` | 의견(샘플 확인 + 갤러리) |
| `stopped` | 샘플에서 그만둠 |
| `rows` | 장마다 `name` · `head` · `pitch` · `dist` · `conditions`(5칸, 옛 3칸) · `cls` · `seed`(마지막 시도, 계획 잘림이면 null) · `attempts` · `verdict`("승인" · "거부" · "자동 탈락", 판정 전 "미판정") · `drop` · `reason`(사람이 적은 거부 사유, 거부 줄만) · `score` · `box` · `plan_box` · `applied` · `job`(그 장을 그린 작업, 옛 장은 `gen`) |

- 판정 전 기록: 샘플 확인 · 갤러리에서 멈추기 전에 같은 꼴로 한 번('미판정'). 판정 대기 실행을 취소해도 자동 탈락 사유 · 시도 · 점수 · 의견이 남는다
- 고친 사람 상자(조각 103): 샘플 승인의 `boxes` -> 상태 `pre.boxes`(있을 때만 칸이 생김) -> 갤러리 멈춤 `pre.boxes` -> 갤러리 답 `boxes`가 최종(상태 `boxes`). 판정 줄은 그 장만 `box` = 고친 값 · `box_auto` = 자동 상자(후보 칸의 `box`는 자동 상자 그대로). `record`가 고친 장마다 라벨 파일 `out/label/<이름>.txt`를 다시 쓴 뒤(`runs.synth_label` = `synth.Synth.relabel`, 클래스 그대로 · 크기 `BG_SIZE`) `verdicts.json`을 씀. 라벨을 못 쓰면 그 단계가 실패. 승인 장 받기 · 자료 묶기는 그 라벨 파일을 읽음
- 장별 실제 말은 판정 줄에 넣지 않는다(장마다 조각은 `prompts`)
- 쓴 자세: 흐름 시작 때 '양산'(참조 = 실행 id), 승인 1장 이상이면 '승인'

### 10.2 그림 보관

- `synth.batch`가 생성 흐름을 시작한 뒤, 끝난(열리지 않은) `yolo_synth` 실행 중 최근 `KEEP_RUNS = 5`개를 뺀 나머지의 묶음 · 생성 작업을 `jobs.forget`. 열린 실행(판정 대기 · 이어 하기 됨)은 지우지 않는다. 판정 기록은 지우지 않는다

### 10.3 승인 장 쓰기

- 승인 zip(`GET /api/synth/runs/{rid}/approved.zip`): 승인 줄마다 `job`(없으면 `gen`) 작업에서 `images/<이름>.jpg` · `labels/<이름>.txt` + `verdicts.json`. 실행 폴더의 임시 파일로 묶고(수천 장이면 1GB쯤) 보낸 뒤 지움. 파일 이름 `approved_<rid 앞 8자>.zip`(`?name=`은 `docs/yolo_detect.md`(조각 29)). 승인 장 그림을 하나라도 지웠으면 410, 승인 0장이면 작업을 보지 않고 `verdicts.json`만
- 데이터셋(`dataset_service.py`, `docs/datasets.md`(조각 14)): 승인 장마다 `job`(없으면 `gen`) 작업에서 그림 · 라벨. 목록 `images` = 승인 줄의 작업이 다 남았는지(승인 0이면 `gen`)
- 영상(`video_service.py`, `docs/yolo_detect.md`(조각 13)): 고를 목록 `gens`는 흐름 실행 하나에 한 줄(실행 meta `steps`의 작업을 묶음, 줄 `id` · `created` · `posture` = 첫 작업(샘플), 장은 작업 차례 = 계획 차례, 장마다 `job`). 실행 밖 작업 · 옛 실행(작업 하나)은 그대로 한 줄, `GENS_LIST` 30은 줄 수. 부르는 쪽은 구간 `gen`에 고른 장의 `job`을 보낸다(장에 `job`이 없으면 줄 `id`, 화면 없음)
- `workflows/yolo_synth/CLAUDE.md`: "결과는 상황판 작업 폴더에만 두고 원본 데이터셋 · 학습 목록에 쓰지 않는다. 승인분은 zip 내려받기로만 나가고, 학습에 넣을지는 학습 쪽 절차가 정한다"

## 11. API

### 11.1 경로

| 경로 | 본문 · 답 | 거절 |
|---|---|---|
| `POST /api/synth/batch` | `{config, preview, prompt, samples}`. `config`에 몸 방향 · 조건 · 사람 2칸 · 키 비율. 생성 켜짐 -> 202 `{run}`(장 수 K를 흐름 입력 `count`에, 화면이 보낸 `count`는 없음), 꺼짐 -> 202 `{id}`(묶음 작업) | 11.2절 |
| `GET /api/synth` | `batch.fields` = 격자 6칸(각 · 거리), `batch.heads` · `batch.scale` = 등록표 칸, `batch.cond` = 조건 5줄(날씨 · 시간 · 카메라 · 옷 · 성별), `batch.gen` = `{on, load_s, per_s, tries, bg, reload_s, chunk, count_max}`, `draft.pins` | |
| `GET /api/synth/gen` | `{on, missing, queue, gpu}`. `gpu` = 빔 · 사용 중 · 읽지 못함(503) · 설정 없음 | 없음 |
| `GET /api/synth/verdicts?run=` | `{rows, counts, said, reasons}`: `rows` = 고른 실행의 줄 + `run` · `images`(그 줄의 `job`, 옛 줄은 `gen` 작업이 남았는지), `counts` = 실행마다 `[기록 줄 수, 승인 수]`, `said` = 실행마다 의견. 바뀐 파일만 다시 읽는다 | 없음 |
| `GET /api/synth/runs/{rid}/approved.zip` | zip(10.3절) | 404 없음 · `yolo_synth` 아님 · 기록 없음, 410 그림 지움 |
| `GET /api/workflows` · `GET /api/runs/{rid}` | 흐름에 `own` · `steps` · `fields`(`count`), `run.jobs` 열쇠 여럿(마지막 값 = 지금 도는 작업), 목록 줄에 `count` · `posture` | |
| `POST /api/runs` | `yolo_synth`면 400 | |
| `POST /api/runs/{rid}/resume` | 9.4절 | 422 |
| `POST /api/jobs` | `zimage_gen`은 `own`이라 400 | |
| `GET /api/jobs/{id}/image/{path}` | `img/` · `gen/`의 jpg | |

- `synth_schema.Batch`에 `prompt` · `samples`(생성 켜짐만 봄), `flow_schema.Resume`에 `decisions`(`Field(max_length=COUNT_MAX)`) · `reasons`
- 연결(`create_app`): `synth_tab.runs = runs` · `runs.synth_use = synth_tab.approved`

### 11.2 `synth.batch` 생성 켜짐 갈래(`_make`)

- 차례: 미리보기 끝남 · 칸 검사 · 몸 칸이 카드의 미리보기와 같음 -> 배경 있음 -> 미리보기 결과 `bg_size == [1280, 720]` -> n % 16 -> 장 수 K -> 프롬프트 -> `samples` -> `queue_state` -> `gpu_check` -> `runs.start("yolo_synth", config | {"prompt", "count": K, "samples"}, own=True)` -> 쓴 자세 '양산' -> 그림 지우기(10.2절) -> `{run}`
- 큐 · GPU 0은 미리 보기만: 큐 "도는 중" · GPU 409는 받고 생성 단계가 기다린다(8.4절). 실제 관문은 생성 단계의 `Jobs.start`

| 상태 | 문구 |
|---|---|
| 400 | `배경이 없습니다(생성은 배경이 있어야 합니다)` · `배경은 1280 × 720이어야 합니다` · `렌더 크기는 16의 배수여야 합니다` |
| 400 | `만들 장 수(경우 수)가 K장입니다. 한 번에 10000장까지라 방향 · 조건을 줄여 주세요`(K > 10,000) |
| 400 | `칸 값이 맞지 않습니다: 옷`(사람 칸 · 몸 방향 모르는 값 · 빈 목록 · 성별 무관, `multi` 검사 문구) · 키 비율 0.5 ~ 1 밖 |
| 400 | `프롬프트는 2000자까지의 글입니다`(글이 아님 · null 포함) · `프롬프트에 쓰지 않는 낱말: <맞은 글>` |
| 400 | `샘플 몸 방향은 고른 몸 방향 가운데 1 ~ 2개입니다`(고른 방향 밖 · 3개 · 겹침 · 빈 목록 · 글자가 아님) |
| 503 | `프로세스 목록을 읽지 못함`(큐 읽지 못함 · 설정 없음) · GPU 상태를 읽지 못함 · `gpu_uuid` 없음 |

- `BANNED = re.compile(r"\bshadows?\b|그림자", re.I)`. 검사는 `unicodedata.normalize("NFKC", prompt)`에(자모로 나뉜 한글 · 전각 글자도 잡게), 흐름에 넘기는 글은 칸 검사 그대로
- `synth_service.py` 상수: `GEN_LOAD_S = 110` · `GEN_PER_S = 7` · `GEN_TRIES = 4` · `GEN_RELOAD_S = 13` · `KEEP_RUNS = 5` · `BG_SIZE = [1280, 720]` · `BATCH_MAX = 24`

## 12. config · 등록

### 12.1 config 칸(모두 서버 `config.json`, 저장소에 값 없음)

| 칸 | 기본 | 검사 | 뜻 |
|---|---|---|---|
| `zimage_python` | null | null 또는 NUL 없는 절대 경로 | 생성 가상환경 파이썬 |
| `zimage_model` | null | 같음 | Z-Image-Turbo snapshot 폴더(`<HF 캐시>/hub/models--Tongyi-MAI--Z-Image-Turbo/snapshots/<해시>`) |
| `zimage_controlnet` | null | 같음 | ControlNet Union 2.1 8steps safetensors 파일 |
| `yolo_seg` · `yolo_pose` | null | 같음 | yolo11x-seg.pt · yolo11x-pose.pt |
| `gpu_queue_runners` | null | null 또는 1 ~ 20개의 문자열 목록, 각 1 ~ 200자, `re.compile` 됨 | 큐 러너 명령 줄 정규식. `ps -eo args`에 보이는 꼴로, 디렉터리 없이 `"<러너 파일 이름> 0$"`(러너를 상대 · 절대 경로 어느 쪽으로 띄워도 맞게). 셸 스크립트 프로세스(8.1절 `procs`)에만 맞춰 본다 |
| `gpu_resident_mib` | 0 | 0 이상 유한한 수 | GPU 0 상주 허용 합(MiB) |

- 어긋나면 뜨지 않는다(`check_config`, 문구에 칸 이름만)
- 생성 켜짐 = `jobs.gen_missing(cfg) == []`. 보는 칸(`GEN_KEYS` 11칸): `m3d_python` · `m3d_src` · `blender_exe` · `hbm_blend` · `zimage_python` · `zimage_model` · `zimage_controlnet` · `yolo_seg` · `yolo_pose` · `gpu_queue_runners` · `gpu_uuid`. 하나라도 없으면 `zimage_gen` · `cond_look`이 등록표에 없고 생성 꺼짐(조건 칸 시작은 3D 묶음만)

### 12.2 등록 `zimage_gen`(`jobs.ZIMAGE`)

- `label` "2D 생성(Z-Image)", `gpu` 참 · `threads` 4 · `own` 참 · `queue_gate` 참
- `fields`: `batch`(`job`, `tool` `body_batch`) · `background`(`bg`) · `prompt`(`text`, `min` 0 · `max` 2000) · `count`(`int` 1 ~ `COUNT_MAX`) · `start`(`int` 0 ~ `COUNT_MAX` − 1) · `stop`(`int` 1 ~ `COUNT_MAX`) · `samples`(`multi`, 0 ~ 359). 뒤 넷은 `optional`(빠지면 job.json에 `null`). `start < stop` · 24장 판정은 도구가 한다
- `tools(cfg)`: `gen_missing(cfg)`가 비면 `ZIMAGE | {"runner": [zimage_python], "fixed": {"model", "controlnet", "yolo_seg", "yolo_pose", "m3d_src"}}`

### 12.3 칸 종류 `job`

- `check_fields(tool, config, uploads, done=None)`: 값이 `[0-9a-f]{32}`이고 `done(값, 칸의 tool)`이 경로를 주면 그 경로, 아니면 400 "칸 값이 맞지 않습니다: <칸>". `done`이 없으면(흐름 시작) 400
- `Jobs.done_out(jid, tool) -> str | None`: 그 작업이 있고 도구가 같고 상태 `done`이면 `out/` 절대 경로
- `Jobs.start`만 `done=self.done_out`을 넘긴다. 흐름 입력에는 작업 id만 들어간다

## 13. 실패 처리

| 상황 | 처리 |
|---|---|
| 생성 꺼짐(config 칸 없음) | 시작은 3D 묶음만 |
| 시작 때 큐가 학습 중 · GPU 0 바쁨 | 시작은 받고 생성 단계가 기다림(못 읽음 · 설정 없음만 503) |
| 프로세스 목록을 읽지 못함(권한 · `hidepid` 포함) | 503 |
| GPU 0에 남의 프로세스 · 메모리 | 409(상주 허용 안이면 지남), 흐름은 기다림 |
| 묶음이 끝난 뒤 생성 시작 때 큐 · GPU가 막음 | 생성 단계가 5초마다 다시 봄(먼저 건 실행부터) |
| 생성 중 큐 러너가 다시 돎 | 감시가 SIGKILL(`QUEUE_BACK`, 연달아 두 번 보면), 같은 단계가 다시 기다려 새 작업 |
| 생성 중 남의 PID · 상주 메모리 늘어남 | `YIELD` · `RESIDENT_GREW`, 실패 · 이어 하기 됨 |
| GPU 0에 120초 안에 안 붙음 · 다른 GPU에 붙음 | 작업 감시 그대로(`docs/jobs.md`(조각 5)) |
| RAM 문턱 | 도구가 `{"msg"}` 한 줄 뒤 종료 1 |
| 입력 틀림(배경 크기 · 이름 · n · 파일 없음 · count 자리) | 종료 2, '이어 하기 됨'(배경을 같은 이름으로 다시 올리면 이어 갈 수 있음). 이유 줄 "generate 작업 실패: 설정 · 입력 오류" |
| 모델 · 가중치 못 읽음(오프라인 캐시 없음 포함) | 종료 1, stderr 끝을 작업 기록에 |
| 상자 파일 검사 실패 | 종료 1(라벨을 내지 않음) |
| 모든 장 자동 탈락 | 갤러리 멈춤 없이 기록하고 끝 |
| `decisions` · `reasons` 빠짐 · 남음 · 값 틀림 | 422, 실행 상태는 그대로 대기 |
| 상황판 재시작 중 생성 | 작업은 `--die-with-parent`로 같이 끝남, 실행은 중단 -> 이어 하기(`docs/flows.md`(조각 9)) |
| 지운 실행의 zip | 410 |
| 결과 줄 모양이 틀림 · 결과 줄 없음 | `sample_gate` · `gallery`가 `fail` -> END(이어 하기 없음) |

- 유지하는 것: bwrap(`/` 읽기 전용, `out/` · `tmp/`만 쓰기, PID 공간), 자식 환경변수 허용 목록(`ANTHROPIC_*` 없음), 읽기 전용 디스크(`policy_service.py` `DATA_RO`)는 읽기만, `synth_protect` 규칙, 화면 `textContent`

## 14. 화면(조건 칸 · 진행)

- Design > Yolo Detect의 자세 -> 조건 -> 판정 칸 나눔 · 판정 칸 · 실행 칸은 `docs/yolo_detect.md`(조각 16 · 18 · 42 · 81 · 86). 여기는 생성에 붙은 조건 칸 부품과 진행 표시만
- 모든 글은 `textContent`, 모양은 CSS 클래스, 인라인 스크립트 · 스타일 · 외부 주소 없음

### 14.1 몸 방향 줄(조각 37)

- 줄: `몸 방향` 제목 · [각도 추가] 입력 칸(`#synth-head-new`) · 초기화 아이콘(`#synth-heads-reset`, 관절 초기화와 같은 아이콘 · 크기)
- 방향판(고리 · 각도 표)은 늘 펼침. 고리를 누르거나 숫자로 더하고, 표를 끌어 고치고, ×로 뺀다(하나는 남김)
- 초기화 아이콘: 더하거나 고친 각이 없으면 바로 기본 12개로, 있으면 묻고(`#synth-heads-dlg`) [초기화]일 때만. 이미 기본 12개면 꺼짐. Ctrl+Z로 되돌리기(더하기 · 고치기 · 빼기 · 초기화 하나 앞으로)

### 14.2 샘플 몸 방향(조각 62)

- 방향판 아래 [샘플] 두 칸(`#synth-s1` · `#synth-s2`, 생성 켜짐만 보임 · 보냄): 고른 몸 방향 가운데서 고름. 기본 = 자세 칸에서 맞춘 몸 방향 · 그 반대쪽에 가장 가까운 각. 고른 각을 몸 방향에서 빼면 그 칸은 기본으로(1번은 첫 각)
- 자세 칸의 몸 방향(조각 96): 조건 칸을 열 때 그 각(정수로 반올림)이 몸 방향 목록에 없으면 더한다(장 수도 그만큼, 기억에는 남기지 않고 목록을 고칠 때 같이 남음). 자세 칸의 각이 바뀐 뒤 처음 열면 샘플 1번 = 그 각 · 2번 = 기본, 같은 각으로 다시 열면 고른 샘플 방향 그대로
- 바꾸면 같은 설정의 샘플을 보는 중이어도 시작 단추가 다시 켜짐(카드 서명 `picks`에 듦)
- 보낸 값 -> 실행 입력 `samples`(각도 순) -> 샘플 · 생성 작업 칸 `samples`(작업마다 같은 계획, 묶음 칸에는 없음). 계획 규칙은 3.3절

### 14.3 프롬프트 · 시작 단추(조각 80)

- 줄 제목 `프롬프트`(수정안 줄 이름도). 비었으면 예시 `예: a person in a blue jacket and gray pants`. PC 창에서는 프롬프트 칸이 조건 칸의 남는 높이를 채움(낮은 창은 칸째 스크롤)
- 장 수 줄 없음: 장 수는 시작 단추 툴팁(`모두 N장`), 한 번에 만들 수 있는 장 수를 넘으면 시작 단추가 꺼지고 툴팁에 까닭
- 시작 단추 하나(`#synth-start`)
  - 왼쪽이 [미리보기]: `샘플 2장 만들기`(K ≤ 2면 `K장 만들기`, 생성 꺼짐이면 `이대로 시작`). 생성 켜짐이면 배경 없음 · 미리보기 배경이 1280 × 720이 아니면 꺼짐
  - 왼쪽이 샘플 확인 실행이고 그 샘플을 고른 뒤 카드(미리보기 값 · 몸 방향 · 조건 · 프롬프트 · 샘플 방향)를 고치지 않았으면: `N장 만들기` = 그 샘플대로 계속(`gen.js` `goOn`, 샘플 승인)
  - 샘플을 보다가 카드를 고치면 다시 `샘플 2장 만들기`(고친 설정으로 새 샘플)
  - 판정 칸의 [N장 만들기] (`#gen-more`)는 카드 단추가 그 샘플의 [N장 만들기]인 동안 숨김(`docs/yolo_detect.md`(조각 86))
- [미리보기] 칩 오른쪽 빈자리 없음: 빈 시각 칸(`.pick .tm:empty`)은 숨김(빈 칸 앞에도 칩 사이 틈 8px이 들어갔음. 다른 목록도 같음)

### 14.4 조건 칸 왼쪽 상자(조각 53)

- 조건 칸 왼쪽(`#synth-stage`)은 테두리 하나인 상자: 맨 위 [미리보기] · 샘플 실행 줄과 그 아래 그림이나 실행 보기가 한 상자 안. 위 끝 = 오른쪽 조건 칸 위 끝
- [미리보기]: 상자 전체가 도트 작업판(`--dots`, 자세 칸 그림 자리와 같은 바탕). 샘플 실행: 상자 바탕이 카드색(판정 단추 · 글 뒤에 도트 없음)
- 안의 그림판(`#synth-box`) · 실행 보기(`#gen-view`)는 테두리 · 바탕 · 여백 없음
- 상자 안 여백(조각 102): 761px 이상 16px(오른쪽 조건 칸 `.box`와 같음, 미리보기 · 샘플 실행 둘 다), 폰은 8px

### 14.5 진행 · 실행 줄(`gen.js` · `jobs.js`)

- 진행 막대 = `barJob(r)`: 도는 중 · 기다림 아님이고 `r.jobs` 마지막 열쇠의 단계(`generate_2` -> `generate`) = `r.node`면 그 작업, 아니면 null(샘플 승인 직후 생성 작업 전에는 끝난 샘플 작업 글을 안 보임)
- 진행 글 = `barText(jobStep(r, chunk), 작업)`: 작업 `status`가 running · stopping일 때만 `작업 k/m · ` + 작업 `msg`(+ 모델 올리는 중이면 흐른 시간), 아니면 null(막대 · 글 숨김: 끝난 앞 작업 · 샘플 -> 생성 사이)
- `jobStep(r, chunk)`: k = `generate*` 열쇠 수, m = ⌈(N − 2) ÷ chunk⌉(chunk = `batch.gen.chunk`, 양의 정수가 아니면 m 없이 k만). N이 없거나 생성 작업 전이거나 m = 1이면 null
- 3D 묶음 단계의 진행 글은 개수 대신 `3D 준비`(그 단계는 N장 몸을 모두 그려 `12/12`처럼 샘플 2장보다 커 보였음, 조각 80)
- 실행 목록 도우미(`jobs.js`, 실행 목록 `runs.js`도 같이 씀): `patchRun(list, r)` = `r.id` 줄의 `status` · `node` · `attempt` · `wait`만 바꾼 새 목록(같으면 같은 목록) · `withChosen(list, r)` = 목록에 없는 도는 · 판정 대기 실행을 맨 앞에 · `nextPick(list, id, stale)` = 고르기 전에 요청한 늦은 목록은 고른 것을 바꾸지 않음
- `runs.js`: `ask.kind`가 `gallery` · `sample`이면 JSON 대신 Yolo Detect 칸 고리

### 14.6 판정 보기

- 판정 보기(`#gen-look`): 장 목록 + 큰 그림(`#gen-big`). 큰 그림은 고른 장 하나만 받는다(작업 그림 + 상자 실선 · 계획 상자 점선), 빨리 넘기면 마지막에 고른 장만 그림. 다음 장 미리 받기는 하지 않음
- 장 목록 글(`itemLabels`): 자동 탈락 = `이름 · 사유`, 그 밖은 탈락 아닌 장 사이에 값이 갈리는 칸만(몸 방향 · 내려다보는 각 · 카메라 거리 · 날씨 · 시간 · 카메라 · 옷 · 성별, 없는 값 `-`), 갈리는 칸이 없으면 장 이름
- 키: ↑/↓ · ←/→ = 이전 · 다음 장, A = 승인. 판정하면 다음 장으로. 거부 사유 키 · 확대 · 실행 넘기기와 판정 칸 세부는 `docs/yolo_detect.md`(조각 42 · 81)

## 16. 옛 실행 호환

- 대상: 조각 15 전 꼴의 `yolo_synth` 실행(입력에 `count` · 사람 칸 없음, `steps` = `batch` · `generate`, 후보에 `job` 없음)의 판정 대기 · 실패 · 중단

| 옛 것 | 처리 |
|---|---|
| 갤러리 판정 대기 | 새 `gallery`가 같은 자리에서 다시 돌아(재개 값을 받음) `record`까지. 장에 `job`이 없으면 `gen`, `conditions` 3칸 그대로 |
| 실패 · 중단의 [이어 하기], 다음 단계 `generate` | 새 `generate`: 상태에 `result`가 없어 0부터, N = V, 작업 1개(열쇠 `generate`, 앞 실패 작업은 `jobs.forget`). 샘플 멈춤 없이 갤러리로 |
| 다음 단계 `batch` | 새 길 그대로(N = V, V > 2면 샘플 멈춤도 거침) |
| `count` 없는 job.json(`null` 포함) | count = V · start 0 · stop V. 장 이름은 새 꼴 |
| 사람 칸 없는 manifest(3칸) | `post.picked`가 무관 |
| 나이 칸 있는 manifest · `scale` 없음 | `post.picked`가 나이 칸을 보지 않음 · 키 비율 1 |
| 몸 방향 격자(`head_from` · `head_step` · `head_n`) 입력 | N = `head_n` × `pitch_n` × `dist_n` |
| 옛 `verdicts.json`(`job` 없음 · `timing` dict · `prompts` 카메라 열쇠) | 비교 · zip · 데이터셋은 `gen`으로, 사람 열은 `-` |

- 시험: 옛 그래프(`backend/tests/old_synth_graph.py` = 조각 15 전의 `workflows/yolo_synth/graph.py` 그대로) + 가짜 생성기 낱말 `OLD`로 실행을 갤러리 대기까지 -> 등록표 `graph`를 새 파일로 바꿈 -> 판정 저장 -> 끝 · 기록 줄 `job` = `gen` · zip · 비교 줄 · 데이터셋 묶기. 같은 방법으로 생성 단계 실패 -> 새 그래프 [이어 하기] -> V장 작업 1개

## 17. 시험

- PC 명령: `backend`에서 상황판 venv `-m pytest`, `frontend`에서 `node --test tests/*.test.mjs`, numpy 파이썬으로 `python tools/design/2d/zimage/test_post.py`(종료 0 = 통과)

### 17.1 상황판 pytest

- 가짜
  - `backend/tests/fake_gen.py`(표준 라이브러리만): `job.json`과 묶음 manifest를 읽어 계획의 `[start, stop)` 장마다 진행 줄, `out/img/<이름>.jpg`(배경 바이트 그대로) · `out/label/<이름>.txt`(manifest 상자, 클래스 = manifest cls) · `out/layer/<이름>.png` · `out/gen/<이름>_a<k>.jpg`, 결과 R은 4.4절 꼴. 계획 · 말 · 줄인 상자는 `post.py`의 `ORDER` · `PERSON` · `DEFAULT` · `picked` · `plan` · `words` · `shrink` 등을 ast로 골라 표준 라이브러리 이름공간에서 실행(같은 식을 두 번 적지 않음, 상황판 venv에 numpy 없음)
  - 프롬프트 낱말: `DROP`(계획 번호 3의 배수가 '틀 어긋남', 시도 4번) · `ALLDROP`(전부) · `CUT`(계획 2번 '계획 잘림', 시도 0번) · `FAIL`(`{"msg"}` 한 줄 뒤 종료 1) · `BADIN`(종료 2) · `SLOW`(장마다 0.5초) · `TAIL`(마지막 작업만 장마다 2초) · `NOCOUNT`(count 없으면 종료 1) · `NOLAYER`(층 없는 예전 결과) · `OLD`(조각 15 전 결과: 장 이름 = 보기 이름 · 조건 3칸 · count 등 무시 · 보기마다 1장 · `prompts` 카메라 열쇠 · `prompt_frame` 없음)
  - 시험이 `jobs.ZIMAGE["script"]`를 `fake_gen.py`로, `jobs.procs` · `jobs.kids`를 목록 함수로 바꿔 끼움. nvidia-smi는 `fake_nvidia_smi.py`, 묶음은 `fake_body.py`(manifest `conditions` 5칸 · `scale` · `heads`)
- `backend/tests/test_gen.py`

| 시험 | 볼 것 |
|---|---|
| 등록 | 11칸이 다 있을 때만 `zimage_gen` 등록, 하나 빠지면 없음 · `missing`에 그 이름 |
| config 검사 | 경로 칸 상대 경로 · NUL, 정규식 목록 빈 것 · 21개 · 201자 · 컴파일 안 됨, `gpu_resident_mib` 음수 · inf · 문자열이면 뜨지 않음 |
| 큐 관문 | 러너가 학습 중이면 202 후 생성 단계가 기다림(meta `wait`) -> 러너가 쉬면 생성 / 기다리는 중 취소 / 기다리는 실행 둘: 다른 실행을 막지 않고 건 순서대로 하나씩 / 생성 중 학습 시작 -> 비켰다가 다시 기다려 새 작업 / 한 번 보인 학습은 비키지 않음 / 큐 상태 표 · `kids` 읽기 |
| 프로세스 목록 | 가짜 `/proc` 폴더: `bash <러너> 0` · `sh <러너> 2`만 셈, `pgrep -f` · `bash -c "ps … grep …"` · `grep` · 빈 cmdline 뺌, 막 끝난 PID 건너뜀, `hidepid=invisible` · 읽기 오류 · `/proc` 없음 -> None, `hidepid=0`은 셈 |
| 상주 허용 | GPU 0에 700MiB 프로세스: 한도 0이면 409, 1024면 지남, [N/A]면 409, 사용량 > idle + 상주면 409 |
| 감시 | 생성 중 상주 메모리가 한도를 넘음 -> `RESIDENT_GREW`, 새 PID -> `YIELD`, 러너 글 나타남 -> `QUEUE_BACK` |
| 칸 `job` | 없는 id · 도는 작업 · 다른 도구 작업 · 모양 틀림 -> 400, `POST /api/jobs` `zimage_gen` -> 400(own) |
| 흐름 끝까지 | `/api/synth/batch` -> `{run}` -> 묶음 -> 샘플 -> 생성 -> 갤러리 대기(판정 전 기록 '미판정'), `decisions` 빠짐 · 남음 · 틀린 값 -> 422, 맞는 값 -> 끝. `verdicts.json` 칸 · 쓴 자세 '승인' · zip에 승인 장만 |
| 장 수 · 작업 나눔 | K 50이면 작업 3개(2 + 24 + 24, 열쇠 `sample` · `generate` · `generate_2`) · 기록 50줄(`job` · 5칸) · N ≤ 2면 샘플 멈춤 없음 · 마지막 작업이 비키면 그 작업만 새로 · K 240 갤러리 판정 저장 202 |
| 샘플 확인 | 그만두기 -> 2줄 '거부' + 사유 + 끝(생성 작업 없음) · 승인 의견이 기록에 남음 · 미리 한 판정이 갤러리로 넘어감 · 생성 중 취소해도 남음 · 다른 실행이 돌아도 그만두기 202 · 샘플에 장별 판정 규칙 |
| 판정 저장과 다른 실행 | 실행 A 갤러리 대기 중 B를 시작해 도는 동안 A [판정 저장] 202 -> A 끝 · B 갤러리 대기 |
| 도구 끝 갈래 | `CUT` -> 계획 잘림(시도 0 · `gen` null · 기록 `seed` null), `BADIN` -> 종료 2 "설정 · 입력 오류" 이어 하기 됨, `FAIL` -> `{"msg"}` 한 줄이 작업 msg로 · 종료 1 |
| 모두 탈락 | `ALLDROP` -> 갤러리 없이 끝, 기록은 전부 '자동 탈락' |
| 그림 지우기 | 실행 6개 -> 가장 오래된 것의 작업 폴더 없음 · `verdicts.json` 남음 · zip 410, 판정 대기 실행은 남음 |
| own · 입력 | `POST /api/runs` `yolo_synth` 400, `/api/workflows`에 `own`, 실행 입력의 배경이 이름(절대 경로 아님) |
| 시작 거절 | 배경 없음 · 미리보기 배경 크기 다름 · n 1000 · 금지 낱말(`그림자` · NFD `그림자` · 전각 `ｓｈａｄｏｗ` 400, `a man running` · `달리는 사람` · `a brunette woman` 202) · 프롬프트 글 아님 · 2001자 · K 10,080 400 · 사람 칸 모르는 값 · 빈 목록 · 성별 무관 400 · 키 비율 0.5 시작 · 0.49 400 |
| 샘플 몸 방향 | 400 문구(고른 방향 밖 · 3개 · 겹침 · 빈 목록 · 글자가 아님) · 실행 입력 각도 순 · 샘플 작업 칸 · 묶음 칸에는 없음 · 안 보내면 빈 값 |
| 상태 | `/api/synth/gen`의 네 칸, 생성 꺼짐이면 3D 묶음만 `{id}` |
| 가짜 결과 꼴 | `fake_gen.py` R 칸 = 4.4절(맨 위 `prompt_frame` · `timing.embed_s` · `settings.person` · `settings.drop` 포함), 장 칸 집합 |
| 옛 실행 | 16절 두 가지 |

- `test_batch.py`: `batch.py` `CLS`를 ast로 읽어 `lying_*`만 1, `post.py` `ORDER` · `DEFAULT` · `POSE` · `PERSON` = 등록표, `rb.COND` = `CONDITIONS` + `PERSON`, `box_text` 클래스 인자, `gen.COUNT_MAX` = `jobs.COUNT_MAX` · 그래프 `CHUNK` = `rb.MAX`, `AGENT_DASH_M3D_PY`가 있으면 `test_post.py`를 돌림
- `test_body.py`: 실제 Blender 묶음(`lying_side` -> `cls == 1`) · `place`의 `k` · `t`
- `test_synth.py`: `/api/synth` `batch.cond` 5줄 · `heads` · `scale` · 고정 미리보기 · `gen` 칸
- `test_datasets.py` · `test_video.py`: 10.3절 규칙

### 17.2 도구 자체 시험 `test_post.py`

- `post.py`: `ctrl_depth`(가장 가까운 점 255 · 바탕 0 · 선 키만큼 뒤 = 105 근처 · 90 아래 없음, `SPAN == 2 × run.DEPTH_SPAN`, `smooth` 6은 실루엣 그대로) · `grow_px(1024) == 28` · `grow` · `edge` · `box_of` · `warp` = `run.place` · `plain` · `around` · `pick` · `check_mask` 넷 사유 · `canny` · `largest` · `gray` · `oks` · `picked` · `plan`(N < K 차원마다 값별 장 수 차 ≤ 1 · N ≥ K 모든 경우 ⌊N/K⌋번 이상 · 같은 시드 같은 계획 · 1 · 2번이 다른 차원 수 최대) · `plan` 샘플 방향(줄 옮김만 · 방향이 계획에 없음) · `shrink`(발밑 그대로 · 상자 r배 · `(kp − t) ÷ k` 불변 · 원래 행 안 바뀜) · 사람 말 표(`WHO` · `HEIGHT`가 `PERSON` 값을 다 덮음 · 모든 r ≤ 1 · 옷 말이 `CLOTHES[값]` 안) · `person_seed` · `seeds` · `prompt` · `apply_conditions` 차례(점심 · RGB · 맑음이면 적용 없음, 야간 + 비면 시간 -> 날씨, 밝은 그림에 비 -> 렌즈빗방울) · 시간 목표 · 적외선 조명 · `paste` · `layer` + `blend` = `paste` · `load_src`(꼭대기 torch를 부르지 않음)
- 팔 · 얼굴(조각 55 · 64 · 66): 든 팔 · 팔 말(서기 · 누움 · 비스듬, 한 팔 · 두 팔 · 가린 손목 · 축 없음, 말 자리) · 팔 어긋남(문턱 양쪽 · 팔꿈치 가림 · 든 팔 없음 · 넓이 0 · 그림 밖 손 자리) · `boost`(앞 3번만 0.9, 남은 단계 0이면 그대로) · 얼굴 방향 분류 · 말 자리 · 보기마다 프롬프트 · 얼굴 방향 탈락(앞 · 뒤 문턱 양쪽 · 옆 · 화면 밖 · 확신도 없음) · 자세 고르기(IoU 문턱)
- `gen.py` 모양: ast로 최상위 import가 표준 라이브러리 · `post` · `render_batch`뿐인지, 그림자 · 부정 프롬프트 없음, `torch.no_grad()` · `.detach()`
- `gen.main` + 가짜 생성기(같은 프로세스): 결과 칸 · 시드 · 파일 · 라벨 클래스 · 진행 줄 · 결과에 경로 없음, 서기(클래스 0) · 카메라 두 개(같은 말, 임베딩 1번), 계획 자르기(`start` 0 · `stop` 2가 계획 앞 2장 · 장 이름 `n<i>_<보기>` · 말마다 임베딩 1번 · 줄인 상자 = 성별 × `scale` · count 없는 job.json = 보기 수), 샘플 방향, 24장 최악(한글 2000자 · 시도 4번 · 조건 5칸) 결과 줄 < 64KiB, 눈 배경(세기 차례 · 후보 파일 · 조건 그림 = `canny(배경)` · 무채색), 사람 후보(첫 시도 시드 · 결과 같음), 든 팔이면 앞 단계 3 · 손 자리 빈 장 -> 다음 시드 통과, 뒤 계획에 얼굴 -> 다음 시드 통과, 입력 오류 종료 2(모델을 올리기 전 · 문구에 경로 없음), 상자 검사 실패 종료 1
- 명령 그대로(하위 프로세스): 입력 오류 종료 2, torch 없는 파이썬이면 모델 갈래까지 가서 종료 1 · 첫 줄 '모델 올리는 중' · 캐시 자리가 `TMPDIR` 아래
- 환경변수가 있으면: `AGENT_DASH_M3D_SRC`(외부 코드 폴더) = 실제 `weather` · `m3_ext`로 1280 × 720 `apply_conditions` · `img_box`에서 함수 3개, `AGENT_DASH_BLENDER` · `AGENT_DASH_HBM` = 실제 `batch.py` 묶음(누움 · 비 · 야간 · 적외선)을 `gen`이 끝까지(클래스 1 · 상자가 계획 상자와 IoU 0.8 이상)
- 실제 GPU 갈래(`load_gpu`)는 여기서 돌지 않는다(18절)

### 17.3 노드 시험

- `synth.test.mjs`: 몸 방향판(고리 · 숫자로 더하기 · 끌어 고치기 · × 빼기) · 초기화 아이콘(꺼짐/켜짐 · 묻기 · 되돌리기) · 샘플 몸 방향(기본 0° · 180°, 고른 값을 보냄, 생성 꺼짐이면 칸 숨김 · 안 보냄) · 시작 단추 글 · 툴팁(장 수 넘음) · 샘플 확인에서 `50장 만들기` -> approve · 카드를 고치면 `샘플 2장 만들기` · 3D 단계 진행 글 `3D 준비` · 조건 칸에서 `#gen-more` 숨김
- `gen.test.mjs`: `barText` 도는 작업만 · `barJob` 마지막 작업(`generate_2`) · 앞 단계 작업은 null · `jobStep` 서버 chunk · chunk 없음 · `runRow` · `itemLabels`
- `runs.test.mjs`: 샘플 멈춤 고리 · `patchRun` · `withChosen` · `nextPick`
- `test_ui_design.py`: 몸 방향 줄 순서 · 지운 요소 · 방향판 늘 펼침, 조건 칸 왼쪽 상자 규칙 3줄 · `#synth-box`의 `--dots`, 프롬프트 절 · 예시 · 채움 규칙, 장 수 줄 없음, `.pick .tm:empty`

## 18. GPU 서버 설정 · 실측

### 18.1 설정 절차

- GPU 서버 접속 · 설정 · 상황판 재시작은 사용자 확인 뒤. 생성 때문에 학습 큐를 멈추지 않는다: GPU 0 러너는 큐 파일에 다음 줄이 없으면 `sleep 60`으로 쉬고(이때 "빔") 생성은 그때 돈다. 생성 중 큐에 줄이 붙어 학습이 시작되면 생성이 비킨다

1. GPU 0 러너 명령 줄을 `ps -eo args`로 보고(첫 칸이 `bash` · `sh`이고 둘째 칸이 러너 파일인지) `gpu_queue_runners`를 디렉터리 없이 `"<러너 파일 이름> 0$"` 꼴로 정한다. GPU 0 프로세스별 메모리가 숫자로 나오는지 `nvidia-smi --query-compute-apps=gpu_uuid,pid,used_memory --format=csv`로 확인
2. 생성 가상환경에서 import 확인: `<zimage_python> -c "import torch, diffusers, transformers, ultralytics; from diffusers import ZImageControlNetModel, ZImageControlNetInpaintPipeline; print(torch.__version__, diffusers.__version__, torch.cuda.is_available())"`
3. 서버 config 칸: 12.1절 7칸 + `gpu_uuid`. `gpu_resident_mib`는 1단계 상주 값 + 여유(약 1024). 상황판 재시작
4. 관문이 러너를 잡는지: `GET /api/synth/gen`의 `queue`가 "빔" 또는 "도는 중"인지. "멈춤"이면 정규식이 틀린 것이라 멈추고 고친다. "읽지 못함"이면 `/proc` 권한 · `hidepid` 마운트 · `/proc/<러너>/task/<러너>/children`을 본다
5. 1장 묶음: 모델 올리기 시간 · 장당 시간 · GPU 0 최고 메모리 · 프로세스 RSS · MemAvailable · nvidia-smi PID가 GPU 0에만 · PID 묶음(pgid = bwrap PID)이 감시에 우리 것으로 잡히는지 · 결과 `env.crop_wide`가 0보다 큰지(0이면 1.5배 패치가 듣지 않음)
6. 지켜볼 것: `nvidia-smi` 프로세스 · 메모리, `free -g`, 작업 `stderr.log`, 서버에 메모리 감시가 따로 돌면 우리 프로세스를 끄지 않는지

### 18.2 실측(GPU 서버 2026-12-13, 조각 15 전 꼴 생성)

- 생성 PID는 GPU 0에만, 감시가 우리 것으로 봄(비킴 없음), stderr는 폐기 예정 경고만(오프라인 · 내려받기 오류 없음), `env.crop_wide` > 0(패치가 들음)

| 항목 | 값 |
|---|---|
| 모델 올리기 | 첫 실행 104초, 그 뒤 12 ~ 14초(디스크 캐시로 의심) |
| 장당 | 5.5 ~ 6.9초 |
| 24장 생성 작업 전체 | 144 · 179초([만들기]부터 판정 대기까지 163 · 198초) |
| 3D 묶음(Blender) | 1장 3 ~ 4초, 24장 15 ~ 16초 |
| GPU 0 최고 | 전체 25,665MiB(생성 PID 24,914MiB), 사용률 100% |
| 생성 프로세스 RSS 최고 | 18,608MiB(모델 올리는 중), 생성 중 13,000 ~ 14,400MiB |
| MemAvailable 최저 | 358,731MiB |
| 24장 눕기(야간, 조건 8조합) | 시도 30번 · 재시도 6(2명 이상 3 · 틀 어긋남 2 · 사람 없음 1), 최종 24/24 |
| 24장 바닥 앉음(주간, 조건 4조합) | 재시도 0 |
| 큐 판정 1회(GPU 서버 프로세스 약 890개) | 4.3ms(1초마다 코어 1개의 0.43%) |
| 학습 감지 -> 생성 비킴(실제 `/proc` · 가짜 학습) | 1.6초 |

- 그림에서 본 것(판정 전): 옷 프롬프트 무시 2/5(재킷이 반팔 · 반바지로), 내려다보는 각 10의 발 쪽 눕기는 사람으로 알아보기 어려움, 정면 45도 바닥 앉음이 서서 숙인 모습, 야간 · 적외선 일부가 너무 어두움, 밝은 배경의 '눈'은 안개만

### 18.3 팔 · 얼굴 실측(GPU 서버 GPU 0, 12-21)

- 팔(조각 55): 팔 빠진 눕기 입력 같은 시드 4장 × 변형

| 변형 | 통과 | 팔 |
|---|---|---|
| 세기 0.6 | 1/4 | 4장 모두 팔이 몸 옆(통과 장 마스크 0.684 · OKS 0.214) |
| 팔 말만 | 1/4 | 몸이 뒤집히는 장이 나옴 |
| 앞 3단계 0.9 · 앞 5단계 0.9 | 4/4 · 4/4 | 몸은 실루엣대로, 가는 팔 자리에 검은 판 · 쇠파이프 같은 물건(손은 4장 중 1장) |
| 팔 말 + 앞 3단계 0.9 | 4/4 | 4장 모두 머리 너머로 뻗은 팔 · 손. 전신복 · 맨몸 없음(재킷 · 머리카락 · 신발 그대로) |

- 손목 거리(√계획 넓이 몫): 세기 0.6 0.47 ~ 1.0, 팔 말 + 앞 3단계 0.04 ~ 0.32
- 다른 자세(시드 4개): 서기(든 팔 없음)에 늘 앞 단계 0.9면 옷이 몸에 붙음(전신복 · 맨다리 같은 장 2), 바닥 앉기(한 팔 듦)는 자세 모델 손목 검사로 자동 탈락 3(자세 모델이 잘못 읽음)
- 손 자리에서 생성 마스크까지 거리(36장): 손 빠짐 · 손 대신 물건 0.07 ~ 0.24, 팔이 그려진 장 0 ~ 0.04, 앉기 1장 0.16 -> 문턱 0.05. 지금 설정(서기 = 앞 단계 없음, 앉기 · 눕기 = 팔 말 + 앞 3단계): 서기 · 앉기 · 눕기 4/4 통과
- 실제 묶음 12 보기: 팔이 머리 너머로 나간 보기만 팔 말(양팔 4 · 한 팔 2 · 없음 6)
- 얼굴 방향 말(조각 64, 옆으로 누움 12각 · 시드 같음): 눈으로 맞음 말 없음 8/12 -> 말 있음 11/12(90 · 210 · 300이 맞게 바뀜, 150은 둘 다 애매), 나빠진 각 없음
- 얼굴 방향 검사(조각 66, 비교 생성 24장 + 재시도 7장, `yolo11x-pose` 추론만)

| 계획(3D 코 · 두 눈) | 장 | 자세 모델 확신도 ≥ 0.5인 수 |
|---|---|---|
| 뒤, 눈으로 뒤통수 | 말 있음 마지막 장 8 · 말 없음 0 · 240 · 270 · 330 | 0 ~ 1(240° · 말 있음 30°는 코 0.57 ~ 0.61) |
| 뒤, 눈으로 얼굴 보임 | 말 없음 210 · 300 | 3 |
| 뒤, 애매 | 말 없음 30(옆얼굴 일부) · 180(머리카락이 보이는데 코 0.82) | 2 · 3 |
| 앞 | 90 · 120 마지막 장 | 2 ~ 3 |
| 옆 | 60 · 150 | 2 ~ 3(먼 눈도 높게 나옴) |

- 7.3절 규칙을 대면: 말 없음 판은 뒤 계획 4장(30 · 180 · 210 · 300)이 다시 생성 대상, 말 있음 판은 0장

## 한계 · 미실측

| 항목 | 확인 때 |
|---|---|
| 실제 학습이 GPU 0을 잡는 시점 대비 비키기(가짜 학습으로는 1.6초) | 큐에 학습이 붙을 때 |
| 후처리 값(시간 · 구름 · 적외선 · 날씨)이 배경과 맞는지 · 의자 앉음 · 둘레 다시 그리기 생략의 영향 · 자동 탈락 문턱(0.3 · 0.6 · 1.5 · 80px · 60%) | 판정 뒤 |
| 임베딩 시간(CPU) · 눈 배경(작업마다) · 다시 올리기 · 결과 줄 실제 크기 | GPU 서버 소량 실측 |
| 여 · 키 비율 0.5를 곱한 작은 사람의 생성 품질과 '틀 어긋남' 탈락률 · 12방향 × 조건 곱(예 96 · 240장) 실제 시간 | GPU 서버 실측 |
| 팔 어긋남 탈락률(문턱은 세 입력 36장으로만 맞춤) · 얼굴 방향 탈락률(한 자세 실측 문턱) · 서기 · 앉기에서 자세 모델 얼굴 점 확신도 | 실제 생성 |
| 샘플 몸 방향의 실제 생성 · 화면 | GPU 서버 생성을 켤 때 |
| 폰: 초기화 아이콘 · 조건 칸 왼쪽 상자 · 프롬프트 칸 · 실제 [N장 만들기] 누름 | 폰 화면 확인 때 |
| 판정 보기 장 수천 장의 응답 크기 · 그리기 시간 | 큰 실행 판정 때 |
| `post.HEIGHT` 여 0.94는 기본값(통계 원문 미확인) | |
| diffusers 0.41 API 이름은 문서로 확인하지 않음(GPU 서버 실제 생성으로 확인) | |
| 장 수 1 · 2 실행의 단계 낱말(머리줄 `샘플` · 시작 단추 `K장 만들기`)을 맞출지 | 정하지 않음 |

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 10 | 이미지 생성 연결(Z-Image): 생성 도구 · 후처리 · 자동 탈락 · 큐 관문 · GPU 0 상주 허용 · 흐름 `yolo_synth` · 판정 기록 · zip · config | 1 · 2 · 4 · 5 · 6 · 7.1 · 8 · 9 · 10 · 11 · 12 · 13 · 17 · 18.1 · 18.2 |
| 15 | 조합 생성: 장 수 = 경우 수 · 장 계획 · 사람 칸 · 샘플 2장 · 24장씩 작업 · 옛 실행 호환 · 판정 보기 | 1.2 · 3 · 4 · 5.2 · 9 · 10 · 11 · 14.5 · 14.6 · 16 · 17 |
| 37 | 조건의 몸 방향 줄: [각도 추가] · 초기화 아이콘 · 방향판 늘 펼침 | 14.1 |
| 53 | 조건 칸 왼쪽을 한 상자로 | 14.4 |
| 55 | 생성 팔: 든 팔 앞 3단계 세기 0.9 · 팔 말 · 자동 탈락 '팔 어긋남' | 5.2 · 7.2 · 18.3 |
| 62 | 샘플 2장의 몸 방향 고르기 | 3.3 · 4.1 · 11.2 · 14.2 |
| 64 | 생성 얼굴 방향 말 | 5.2 · 18.3 |
| 66 | 생성 얼굴 방향 검사(자동 탈락 '얼굴 방향') | 7.3 · 18.3 |
| 80 | 조건 칸 프롬프트 · 시작 단추 [N장 만들기] · 장 수 줄 뺌 · 진행 막대 '3D 준비' | 14.3 · 14.5 |
| 95 | 대기 문구: 실행 칸 `대기: 이유`(목록 꼬리표 `대기`) · GPU 이유 글 `다른 프로세스에서 GPU 0 사용 중` · `GPU 0 메모리 사용 중` | 8.2 · 8.4 |
| 96 | 샘플 한 장은 자세 칸에서 맞춘 몸 방향(목록에 없으면 더함) | 3.4 · 14.2 |
| 97 | 누끼가 물고 온 생성 바탕 빼기(`post.off_canvas`) | 4.3 · 5.1 |
| 102 | 조건 칸 왼쪽 상자 안 여백 16px(761px 이상) | 14.4 |
| 103 | 고친 사람 상자: 답의 `boxes` · 판정 줄 `box` · `box_auto` · 라벨 파일 다시 쓰기 | 9.2 · 9.4 · 10.1 |
