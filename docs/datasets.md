# 데이터셋 묶기(서버 API만)

- 규칙(9:1 · 이름 꼴 · 덮어쓰기 거부 · 클래스 이름)은 기본값
- 화면은 없다. 구조도(`arch.js`) 칸 `yolo_dataset_link` "화면 없음(서버 API만)"
- 무엇: 2D 생성 실행(흐름 `yolo_synth`)의 판정 기록(`verdicts.json`)에서 승인 장만 실행 단위로 골라 `backend/var/datasets/<이름>/`에 ultralytics 꼴로 묶는다. 원본 데이터셋 · 학습 목록에는 쓰지 않는다. 판정 기록 · 생성 그림은 `synth.Synth`의 것을 읽기만 한다(승인 장마다 제 생성 작업)
- 꼴: `images/train` · `images/val` · `labels/train` · `labels/val` · `data.yaml`(`train` · `val` · `nc` · `names`, `path` 없음: 받은 zip을 어디에 풀어도 된다) · `dataset.json`(묶음 기록: 실행마다 승인 장 이름, 장마다 실행 · 장 이름 · 분할, 통계)
- 장 이름: `<실행 id 앞 8자>_<장 이름>`. 분할은 이 이름의 sha1(10으로 나눈 나머지 0이면 val): 같은 장은 어느 묶음에서나 같은 쪽
- 클래스: 묶음 manifest `cls`(Blender `batch.py` `CLS`)와 같은 2클래스 `0 person` · `1 falldown`. 라벨 줄이 이 꼴(클래스 + 0 ~ 1 수 넷)이 아니면 묶지 않는다(400)
- 같은 그림(바이트)이 여러 실행에 있으면 한 장만 넣고 `dup`으로 센다: train/val 겹침이 생기지 않는다
- 통계: 장 · 상자(train · val), 클래스별 장 · 상자(울트라리틱스 권장 클래스마다 1,500장 · 10,000상자 대비), 배경 장 비율(권장 10% 이하), train/val 겹침(같은 그림 바이트 수), `dup`, 권장값 `rec`
- API(`backend/app/api/dataset_router.py`, 처리는 `backend/app/services/dataset_service.py`)

| 요청 | 무엇 |
|---|---|
| `GET /api/datasets` | 고를 수 있는 실행(판정 기록 있는 것: id · 만든 때 · 상태 · 자세 · 프롬프트 · 승인 수 · 그림 남음) · 묶은 데이터셋(이름 · 만든 때 · 실행 수 · 통계, 기록이 깨지면 칸 null) · 클래스 이름 · 권장값 |
| `POST /api/datasets` `{"name", "runs": [실행 id…]}` | 묶기(201, `{"name", "stats"}`) |
| `GET /api/datasets/<이름>/zip` | 받기(파일 이름 `<이름>.zip`, 그림은 저장만 · 라벨 · 기록은 압축, 임시 zip은 받은 뒤 지움) |
| `POST /api/datasets/<이름>/delete` | 지우기(지워도 2D 판정 기록 · 그림은 남는다) |

- 거절: 이름 꼴(`[A-Za-z0-9_][A-Za-z0-9_-]{0,39}`) 밖 400 · 실행 1 ~ 100개 밖 400 · 같은 이름 409(덮어쓰지 않음) · 판정 기록 없는 실행 404 · 승인 장 없음 400 · 판정 기록의 장 이름 꼴이 틀림 400 · 생성 그림을 지운 실행 410 · 없는 데이터셋 404 · zip 못 만듦 500
- 쓰기: 잠금 하나 안에서 임시 폴더(`.<이름>.<uuid>`)에 담고 이름 바꾸기. 상황판이 다시 뜨면 남은 점 폴더 · 파일을 지운다

- 시험: `backend/tests/test_datasets.py`(묶기 · 분할 · 겹침 · 거절 · zip · 지우기)

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 14 | 데이터셋 묶기: 승인 장을 실행 단위로 골라 ultralytics 꼴 폴더 · zip으로 | 이 문서 전체 |
| 14 | 누를 수 있는 목록(`frontend/static/jobs.js` `pickList` · `markPick`, 작업 · 흐름 · 2D 실행이 같이 씀) | `docs/jobs.md` 10.1절 |
| 14 | 공공문서 흐름의 조건 칸(작업 방식 · 보안 등급) | `docs/docs_flow.md` 3.5절 |
