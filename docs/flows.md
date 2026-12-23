# 흐름 엔진

- 여러 단계(Claude 턴 · 작업 · 사람 승인)를 LangGraph 그래프로 잇고, 단계마다 체크포인트에 남겨 재시작 · 실패 뒤에도 멈춘 자리에서 잇는 엔진
- 코드: `backend/app/services/flow_service.py`(등록표 · 실행 상태 · 실행 스레드 · 단계 도우미) · `workflows/<이름>/graph.py`(흐름마다 그래프) · `backend/app/api/flow_router.py`(HTTP로 바꾸기만) · 시험 `backend/tests/test_flows.py`
- 흐름별 단계 · 칸은 그 기능 문서: `yolo_synth`는 `docs/gen2d.md`(조각 10 · 15) · `docs/yolo_detect.md`(조각 16 · 18 · 42 · 81), `public_docs`는 `docs/docs_flow.md`(조각 11 · 22 · 22-1 · 49 · 68 · 71)

## 1. 자리 · 파일

| 파일 | 무엇을 |
|---|---|
| `backend/app/services/flow_service.py` | 등록표 `FLOWS` · `Run`(조각 2 `Session` 꼴) · `Runs`(목록 · 시작 · 승인/거부 · 이어 하기 · 취소 · 재시작 정리 · 지우기) · 판정 함수 `turn_answer` · 단계 도우미(`node` · `claude` · `tool`) · `graph.py` 불러오기 `load_graph` · 실행 스레드 |
| `workflows/sample/graph.py` | 가짜 흐름 `sample` 6단계 `build(run)`(4.5절) |
| `workflows/yolo_synth/graph.py` · `workflows/public_docs/graph.py` | 실제 흐름(위 기능 문서) |
| `backend/main.py` | `Runs` 만들기 · 뜰 때 정리 · `app.state.flows` |
| `backend/app/api/flow_router.py` | 경로 5개(4.12절) · 디자인 칸 장 글 고치기 `/slides` 2개(`docs/docs_deck.md`(조각 85)) |
| `backend/app/schemas/flow_schema.py` | 요청 모양 `NewRun` · `Resume` · `SlideEdit` · `SlideEdits` |
| `backend/app/api/session_router.py` | 흐름 세션 채팅 409 |
| `backend/app/services/turn_service.py` | 세션 meta `tools`(None이면 안 줌, 글이면 `--tools <글>`) · `flow`(흐름 실행 id) · `rules`, `NEW_META` · `OPT_STR` · `check_meta`(`tools`는 `[A-Za-z]+(,[A-Za-z]+)*` 또는 빈 글) |
| `frontend/static/runs.js` | 흐름 실행 화면(4.13절) |
| `backend/claude_settings.json` | 거부 `Edit(//mnt/data0/agent-dash/workflows/**/*.py)` · `Bash(*workflows/*graph.py*)` |
| `backend/pyproject.toml` | `langgraph==1.3.0` · `langgraph-checkpoint-sqlite==3.1.3` |
| `backend/tests/test_flows.py` · `frontend/tests/runs.test.mjs` · `backend/tests/test_web.py` | 6절 시험 |
| `var/runs/<id>/` · `var/checkpoints.sqlite` | 실행 상태 · 기록(4.8절) · 체크포인트(4.10절) |

## 2. 범위 밖

| 하지 않는 것 | 잃는 것 | 다시 볼 때 |
|---|---|---|
| 동시 턴 · CPU · GPU 자리 줄 세우기 | 자리가 없으면 단계가 실패한다([이어 하기]로 다시). 큐 관문 도구 · `queue` 흐름의 기다림만 있음(4.6절) | 흐름이 자주 멈출 때 |
| 단계 시간 상한 | 멈춘 단계는 사람이 취소 | 무인으로 오래 돌릴 때 |
| 체크포인트 · 실행 폴더 자동 정리 | `var/runs/` · `checkpoints.sqlite`가 쌓인다(지우기는 `Runs.forget`을 부르는 공공문서 프로젝트 지우기뿐) | 크기가 문제 될 때(미실측) |
| 흐름 세션을 세션 목록에서 따로 묶기 | 실행마다 세션이 목록에 쌓인다(보관해도 흐름은 새 세션을 만들어 이어 감) | 흐름이 자주 돌 때 |
| 실행을 진행 흐름(SSE)에 싣기 | 연 실행만 조회 | 조각 2의 탭당 연결 규칙이 바뀔 때 |
| 그래프 그림 · 노드 끌어 옮기기 · 흐름 자동 스캔 | 단계 목록 · 직접 등록 | 범위 밖 |

## 3. 설계 결정(처음 계획과 다른 곳)

| 처음 계획 | 이 엔진 | 이유 |
|---|---|---|
| `registry.py`에 직접 등록 | 파일을 따로 두지 않고 `flow_service.py`의 `FLOWS` 사전 | 조각 5 `TOOLS`와 같은 꼴 |
| 검수 단계(QA): 새 `claude -p` · `--tools "Read,Grep,Glob"` · 판정 형식 | 엔진은 `run.claude(…, fresh=True)` · `work_dir` · `rules`만 주고, 판정 형식 · 작업 폴더는 첫 검수 흐름(조각 11, `docs/docs_flow.md`)이 정함 | 작업 폴더 · 결과 읽기 · 판정 형식이 흐름마다 다르다. 2.1.339에는 Grep · Glob이 없어 `--tools` 값은 실측으로 정한다 |
| "전부 가짜 단계"(정해진 답을 돌려주는 단계) | 가짜 흐름의 가이드 단계는 실제 턴 실행기를 지난다(시험은 가짜 claude, 운영은 7절 물음 4) | 흐름 턴의 길(세션 · 도구 끔 · 시작 이벤트 검사 · 호출 수)을 실제로 확인한다 |
| Claude 단계는 조각 1 턴 실행기 | 같음 + 단계마다 `--tools`로 도구를 줄인다(세션 meta `tools`, 가짜 가이드는 `""`) | 사람이 보지 않는 턴이라 최소 권한. `--tools`는 재개 때 복원되지 않아 매 턴 준다 |
| (적지 않음) | 흐름 세션은 보기만(채팅 입력 409) | 흐름이 바꾼 도구 · 모델로 사람 턴이 돌지 않고, 사람 턴이 다음 단계 시작(쉬는 중 검사)과 엇갈리지 않는다 |
| 동시 한도를 넘은 턴 · 작업 줄 세우기 | 줄 세우지 않는다: 거절 문구로 단계 실패, [이어 하기]로 다시 | 자리가 다 찬 때는 드물고(전체 동시 턴 상한은 없음, `docs/chat.md`), 기다리는 코드 · 시간 상한 · 취소 처리가 늘어난다 |
| (적지 않음) | 줄(lane)마다 동시에 도는 실행 1개(승인 대기는 세지 않음, 줄은 조각 22-1) | 체크포인트 쓰기가 겹치지 않고 턴 · GPU 자리 계산이 단순해진다 |
| 재시도 3회 상한 | 시도 수는 등록표 `max_attempts`(첫 시도 포함, 가짜 흐름 3). 노드는 `run.max_attempts`를 보고, 가짜 흐름은 검사 실패와 거부가 같은 수를 쓴다 | 화면 표기 "반복 n/3"과 맞춤 |
| (적지 않음) | 진행을 진행 흐름(SSE)에 싣지 않고 연 실행만 조회 | 조각 2의 탭당 연결 1개를 지키고 조각 5와 같은 길 |

## 4. 동작

### 4.1 패키지 · 환경변수

- `pyproject.toml` 의존성에 `langgraph==1.3.0` · `langgraph-checkpoint-sqlite==3.1.3`을 정확히 고정(2026-12-09 PyPI: 각각 파이썬 3.11 · 3.10 이상, sqlite 쪽은 `langgraph-checkpoint` 4.3.1 이상 5 미만을 끌어옴. PC 3.12.9 · GPU 서버 3.12.14로 맞음). 딸린 패키지는 고정하지 않음
- 직접 딸린 패키지: `langgraph` -> `langchain-core` · `langgraph-checkpoint` · `langgraph-prebuilt` · `langgraph-sdk` · `pydantic`(FastAPI로 이미 있음) · `xxhash`, `langgraph-checkpoint-sqlite` -> `aiosqlite` · `langgraph-checkpoint` · `sqlite-vec`
- 체크포인트 역직렬화 권고 CVE-2025-64439(3.0에서 고침) · CVE-2026-48775(4.1.1에서 고침)는 딸려 오는 4.3.1 이상이라 해당 없음
- 상황판 venv에 넣는다(PC `%LOCALAPPDATA%\agent_dash\venv`, GPU 서버 `backend/.venv`): uvicorn 프로세스 안에서 돌기 때문, 따로 venv · 프로세스는 두지 않음
- 없거나 깨져도 상황판은 뜬다: `flow_service.py`가 import 실패(ImportError 밖의 예외 포함, `except Exception`)를 받아 `ENGINE = "missing"`으로 두고 시작 · 승인/거부 · 이어 하기만 503. 엔진 없는 시험은 LangGraph 없이 돈다
- `flow_service.py` 맨 위(LangGraph import 전)에서 환경변수를 넣는다(`setdefault`가 아니라 덮어씀)
  - `LANGSMITH_TRACING` · `LANGSMITH_TRACING_V2` · `LANGCHAIN_TRACING_V2`를 `false`로. 설치한 langsmith 0.16.10의 판정(`utils.tracing_is_enabled`)은 `LANGSMITH_TRACING_V2` -> `LANGCHAIN_TRACING_V2` -> `LANGSMITH_TRACING` -> `LANGCHAIN_TRACING` 차례로 처음 있는 값을 봐서, 앞 두 이름을 덮어써야 물려받은 값과 상관없이 꺼진다(시험 24). API 키는 어디에도 두지 않음(키가 없어도 경고만 내고 보내기를 막지는 않음)
  - `LANGGRAPH_STRICT_MSGPACK=true`: 체크포인트를 읽을 때 안전한 형만 복원(끄면 등록되지 않은 형도 경고만 남기고 복원, 체크포인트 DB에 쓸 수 있으면 역직렬화 때 코드 실행이 될 수 있음). 이 값은 import 때 `checkpoint/serde/_msgpack.py`가 읽는다(설치한 1.3.0)
  - 상황판 프로세스 안의 값이라 자식(턴 · 작업)에는 원래대로 허용 목록(`turns.child_env`)만 간다
- 쓰는 API
  - `StateGraph` · `START` · `END`, `add_conditional_edges(노드, 고르는 함수)`, 상태는 TypedDict이고 노드가 돌려준 칸만 덮어씀
  - `interrupt` · `Command(resume=…)`: 재개 때 그 노드를 처음부터 다시 실행, 재개 값이 `interrupt()`의 반환값
  - `SqliteSaver`(따로 설치) · `compile(checkpointer=)` · thread_id는 `{"configurable": {"thread_id": …}}`
  - `graph.get_state(cfg)`: `values` · `next`(빈 `()`면 그래프 끝) · `tasks[].interrupts`(걸린 승인)
  - `saver.get_tuple(cfg)`: 첫 체크포인트가 저장되기 전이면 `None`
  - `durability` `exit` · `async` · `sync`(뒤로 갈수록 단단함). 기본값은 `async`(설치한 1.3.0 `pregel/main.py`)라 늘 `sync`를 넘긴다(시험 21(나)가 넘긴 값을 봄)
  - `graph.update_state(cfg, 값, as_node=)`: 끝난 실행의 수정 요청(조각 71)만 씀
  - `SqliteSaver.delete_thread(id)`: 실행 지우기(`Runs.forget`)
  - 재귀 상한 기본 10,007 super-step(1.1.4부터, 넘으면 `GraphRecursionError`). 한 번의 `invoke`는 10단계 안팎이고 되돌림은 시도 수로만 묶인다
- 쓰지 않는 것: `AsyncSqliteSaver` · `RetryPolicy`(예외 자동 재시도 없음, 재시도는 그래프의 되돌림 길로) · drain(취소는 우리 깃발로) · `context=`(클로저로 충분) · 결과의 `__interrupt__`(`get_state`로 대신) · LangGraph Platform · LangSmith

### 4.2 어디서 도는가

- uvicorn 프로세스 안의 스레드에서 동기 `graph.invoke`. 따로 프로세스 없음(프로세스 1개 원칙)
- 실행 1번(시작 · 승인/거부 · 이어 하기)마다 daemon 스레드 1개(`run-<id>`), 승인 대기나 끝에서 스레드가 끝난다. 승인 대기 중에는 스레드 · DB 연결을 쥐지 않는다
- 비동기(`ainvoke`)를 쓰지 않는 이유: 단계가 기다리는 턴 실행기 · 작업 실행기가 모두 스레드 기반이라 동기 그대로가 짧다
- 턴 진행 · 화면 요청이 막히지 않음
  - 요청 처리기는 메모리 상태 · 기록만 읽는다(체크포인트 DB를 열지 않음. 예외: 공공문서의 옛 실행 보관 `Runs.state`, 조각 85)
  - 실행 스레드는 턴 · 작업 실행기의 잠금을 쥔 채 기다리지 않는다(`runner.start` · `jobs.start`를 부를 때만 잠깐). 단계 기다림은 0.2초(`POLL_S`) 조회
  - 작업의 `Popen`은 조각 5 실행 스레드가 한다
- 잠금: 실행 잠금(`Runs.lock`)은 상태 검사 · 바꾸기 · 끝 상태 적기만 짧게 쥐고, 그 안에서 턴 · 작업 실행기를 부르지 않는다. 잠금 순서는 실행 잠금 -> 실행 하나의 잠금(`run.lock`)
- 동시 실행
  - 줄(`lane_of`: 등록표 `lane`, 없으면 `main`)마다 도는 실행(`running` · `stopping`)은 1개. 승인 대기 · 끝난 것은 세지 않고, 학습 큐 · GPU 0 · 먼저 건 실행을 기다리는 실행(meta `wait`)도 세지 않는다. 다른 실행의 단계가 끝나길 기다리는 실행(`wait` = "다른 흐름 실행이 도는 중")은 센다(`Runs._busy`)
  - 막으면 409 "<막은 실행의 흐름 라벨> 실행이 도는 중입니다(승인 대기는 세지 않음). 끝난 뒤 다시"
  - 등록표 `queue` 흐름은 시작 · 재개를 받고, 작업을 걸 때 같은 줄의 앞선 실행이 비킬 때까지 기다린다(`Run._start`, 이유는 meta `wait`, 조각 16)
  - 등록표 `parallel` 흐름은 이 검사를 하지 않는다(공공문서, 조각 22-1)

### 4.3 등록표 FLOWS

- `flow_service.py`의 사전. 바꾸려면 저장소에서 고쳐 배포(config · 화면으로 늘리지 않음)
- 지금 흐름: `sample`(가짜 흐름, 4.5절) · `yolo_synth` · `public_docs`
- 칸
  - `label` · `group`(`AI` · `Design` · `Docs` 중)
  - `graph`: 저장소 `workflows/<이름>/graph.py` 절대 경로
  - `steps`: [노드 이름, 화면 이름] 목록(화면 단계 목록 차례, 노드 이름 겹침 없음)
  - `max_attempts`(1 이상) · `claude_max`(실행 1번의 Claude 호출 상한, 흐름마다. `own` 흐름은 0 가능, 그 밖은 1 이상)
  - `fields`: 조각 5 `TOOLS`의 칸 형식 그대로, 검사는 `jobs.check_fields`를 다시 씀(`choice` · `text` · `bool` 등 칸 종류가 저절로 따라옴. `fixed`는 `Jobs.start`가 도구에만 붙여 흐름 입력에는 없음)
  - 흐름마다 더 붙는 칸(그 기능 문서): `own`(합성 탭에서만 시작, `POST /api/runs`는 400, 조각 10) · `queue`(조각 16) · `lane` · `parallel`(조각 22-1) · `lock`(그 칸 값이 같은 끝나지 않은 실행이 있으면 시작 409, 조각 11) · `reopen`(끝난 실행의 수정 요청, 조각 71) · `rules`(꼭 있어야 하는 흐름 규칙 id, `docs/rules.md`) · `track`(화면 단계 줄 묶음, 노드를 차례대로 모두 덮음, 조각 49)
- 이름 규칙 `^[a-z][a-z0-9_]{0,31}$`(조각 5와 같음)
- `graph.py`는 실행 스레드마다 원본을 읽어 컴파일한다(`load_graph`: `compile` + `exec`)
  - `__pycache__`의 pyc는 읽지도 쓰지도 않는다: `graph.py` 고치기 거부가 pyc에는 걸리지 않음
  - 모듈은 `sys.modules`에 `agent_dash_flow_<흐름 폴더 이름>`으로 넣는다: LangGraph가 문자열 형 주석(`from __future__ import annotations`)을 풀 때 모듈을 찾음, 같은 이름이라 다시 불러와도 쌓이지 않음
  - 불러온 모듈을 들고 있지 않는다(캐시 없음): 불러오기 · 만들기(`build`)가 실패해도 고친 뒤 다음 실행 · 이어 하기에서 다시 읽음
  - 뜰 때 불러오지 않는다: 흐름 파일 오류나 LangGraph 없음이 상황판 전체를 막지 않게
  - 불러오기 · 만들기 실패는 그 실행의 "흐름 파일 오류: <예외>"

### 4.4 흐름 파일 규약(graph.py <-> 상황판)

- `build(run) -> StateGraph`(컴파일 전)만 낸다. 컴파일 · 체크포인터 · 실행은 상황판이 한다
- 시작 입력은 `{"input": 실행 meta의 칸 값, "attempt": 1}`
- `run`이 주는 것
  - `run.node(이름, 함수)`: 단계 감싸기(취소 확인, 지금 노드 · 시도를 meta에, 시작 · 끝 기록)
  - `run.claude(열쇠, 프롬프트, model=, tools="", work_dir=None, fresh=False, rules=None, slot=None)` -> 글(4.6절)
  - `run.tool(열쇠, 도구 이름, 칸)` -> `{"job", "result", "files"}`(4.6절)
  - `run.forget(열쇠)`: 열쇠의 단계 기록을 지움(답은 왔는데 결과물이 없어 실패로 끝낼 때 [이어 하기]가 그 단계를 다시 부르게)
  - `run.dir`(실행 폴더, 작은 결과용) · `run.max_attempts` · `run.meta`(읽기)
- 단계 함수는 `run`을 클로저로 받는다
- 지킬 것
  - 승인 단계에는 `interrupt(내용)`과 순수 코드만(내용과 같은 기록 덮어쓰기 정도). 내용은 JSON으로 쓸 수 있는 단순 값
  - `interrupt`를 넓은 `try/except`로 감싸지 않는다(멈춤이 예외로 동작). 감싸기 `run.node`도 예외를 잡지 않는다
  - 단계 열쇠와 프롬프트는 상태에서 만든다(예: `generate:{attempt}`), 무작위 · 시각 금지. 같은 열쇠면 같은 프롬프트
  - 프롬프트를 막는 슬래시 명령으로 시작하지 않는다(도우미가 검사해 실패)
  - 시도 상한은 `run.max_attempts`로 본다(숫자를 적지 않음)
  - 같은 열쇠의 Claude 답은 늘 다시 쓰인다: 답을 해석하지 못하면 `fail`로 끝내거나 열쇠에 다시 묻기 번호를 넣는다(예: `toc:{attempt}:{ask}`)
  - 끝 상태에 `fail`(글)이 있으면 그 실행은 실패(이어 하기 없음), 없으면 끝
  - 저장 단계는 같은 이름으로 덮어써(임시 파일 -> `os.replace`) 두 번 돌아도 같게
  - 노드 이름을 바꾸면 옛 체크포인트를 이어 가지 못한다: 옛 실행도 같은 단계 이름으로 이어 가게 둔다
- 흐름이 쓰는 붙임 자리
  - 검수 턴: `fresh=True`면 호출마다 새 세션(실행의 세션 칸은 그대로), `work_dir`로 작업 폴더를 고름(조각 11)
  - 프로젝트당 세션: 실행의 세션 칸(meta `session`)에 흐름이 미리 둔 id가 있으면 그 세션을 잇는다(공공문서, 조각 11)
  - 세션 칸 여럿: `slot`이면 실행 세션 대신 meta `slots`의 그 이름 세션(조각 27)
  - 흐름 지침: `rules`는 공통 규칙 대신 붙일 흐름 지침 파일 이름(`workflows/<흐름>/` 안, 조각 11)
  - 흐름별 `hooks.json` · 규칙: 흐름 세션의 차례에 그 흐름의 규칙 · 지침 · 프로젝트 폴더를 붙인다(`Runs`가 `runner.policy.flow_of`를 잇고, 실행 id -> 흐름 이름. `docs/rules.md`)
  - 과금: 실행 meta `billing`(`sub` · `key1` · `key2`, 시작 때 고름, 기본 `sub`, 조각 69)을 흐름 세션 만들기와 단계마다의 턴 설정에 넣는다. 키 파일 · 장부 · 상한 · 과금별 시작 이벤트 검사는 `runner.start`가 세션 턴과 같이 한다(API 키 모드, `docs/api_keys.md`)
  - 상황판 쪽 갈고리: `Runs.revert`(공공문서가 넣음, 조각 71) · `Runs.synth_use`(합성 탭이 넣음, `yolo_synth` 기록 단계)

### 4.5 가짜 흐름 sample

- 단계의 내용만 가짜이고 길(턴 실행기 · 작업 실행기)은 진짜다. 엔진 · 턴 · 작업 실행기 시험용, 화면에는 보이지 않고 API로만
- 등록: 라벨 "시험 흐름(가짜 단계)" · 묶음 `AI` · `max_attempts` 3 · `claude_max` 10(7절 물음 2) · 칸 `n`(생성 개수, int 1 ~ 100, 기본 3) · `bad`(검사 실패 횟수, 시험용 int 0 ~ 3, 기본 0) · `delay`(단계 간격 초, float 0 ~ 10, 기본 0.5)
- 상태(TypedDict): `input` · `attempt` · `guide` · `job` · `check` · `decision` · `feedback` · `saved` · `fail`

| 노드 | 하는 일 | 부작용 | 다시 돌 때 |
|---|---|---|---|
| `check_input` 입력 확인 | 칸 `n` · `bad` · `delay`가 있는지(순수, 빠지면 예외) | 없음 | 그대로 |
| `guide` 가이드 추출 | Claude 단계 `guide:{attempt}`: 생성 개수 · 사람 의견(거부 뒤)을 넣은 짧은 프롬프트, Sonnet · 도구 없음 | 턴 1번 | 열쇠의 턴이 성공으로 끝나 있으면 그 답만 읽음 |
| `generate` 생성 | 도구 단계 `generate:{attempt}`: `sample_count`(n · delay) | 작업 1개 | 열쇠의 작업이 결과와 함께 끝나 있으면 결과만 읽음 |
| `inspect` 검사 | 가짜 판정(순수): `attempt > bad`이고 결과 n이 맞으면 통과. 실패이고 시도가 남으면 `attempt + 1` | 없음 | 그대로 |
| `approve` 승인 대기 | `interrupt({attempt, max, check, job, guide 앞 500자})` -> 답 `{action, feedback}`. 거부이고 시도가 남으면 `attempt + 1` | 없음 | 처음부터 다시 돌아도 내용을 다시 만들 뿐 |
| `save` 저장 | `run.dir/saved.json`에 job · guide · attempt를 임시 파일 -> 바꾸기 | 파일 1개 | 덮어씀 |

- 길
  - `START -> check_input -> guide -> generate -> inspect`
  - `inspect`: 통과 -> `approve` / 실패이고 시도 남음 -> `generate`("시드만 바꿔 재시도" 꼴, 가이드는 다시 안 돎) / 실패이고 마지막 시도 -> `approve`(검사 실패를 승인 상자에 보임, 통과 여부는 사람이 정함)
  - `approve`: 승인 -> `save -> END` / 거부이고 시도 남음 -> `guide`(의견을 넣어 다시) / 거부이고 마지막 시도 -> `END`(`fail` "시도 3번을 다 썼습니다(마지막: 거부)")
- 한 실행의 Claude 호출은 많아야 3번(거부마다 가이드 1번), 작업은 많아야 3개
- 실제 흐름이 바꾸는 것은 프롬프트 · 도구 이름 · 판정뿐(길은 같음)

### 4.6 단계 종류

- 순수 단계: 파이썬만(입력 확인 · 검사 판정 · 저장)
- 판정 함수 `turn_answer(세션, after, 프롬프트)`: Claude 단계의 재사용과 끝 판정이 같이 쓴다
  - 세션 기록에서 `after` 뒤 `user` 기록 가운데 글이 프롬프트와 같은 첫 기록을 찾는다(조각 2는 붙인 이전 대화를 빼고 보낸 글만 적음)
  - 그 뒤(다음 `user` 기록 전)의 마지막 `turn` 끝 상태(`done` · `failed` · `stopped` · `interrupted`)와 마지막 `result`를 본다. 하위 에이전트의 `result`(`parent_tool_use_id`가 있음)는 턴 끝이 아니라 보지 않는다
  - 답: `("text", 답)`(끝 상태 `done`이고 `result`의 `is_error` 거짓) / `("running", "")`(끝 상태가 없고 세션이 쉬는 중 아님) / `("none", 마지막 result 글)`(그 밖: 기록 없음 · 실패 · 중지 · 중단됨)
- Claude 단계 `run.claude(key, prompt, model, tools, …)`
  1. 프롬프트 첫 낱말이 `/`로 시작하고 조각 2 `blocked_slash`에 걸리면 실패 "막는 슬래시 명령으로 시작하는 프롬프트입니다"(이어 하기 없음). U+FEFF는 빈칸으로 본 뒤 자른다(채팅 길 `session_schema.Message`와 같음)
  2. 열쇠 기록 `{"session", "after"}`가 있고 그 세션이 있으면 `turn_answer`: 글이면 돌려줌(호출 없음), 도는 중이면 8번으로, 없음이면 새 호출
  3. 상한: `claude_calls - cap_from >= claude_max`면 실패 "Claude 호출 상한(<값>)"(이어 하기 없음). `cap_from`은 사람이 마지막으로 답한(승인 · 거부 · 이어 하기) 때의 `claude_calls`(조각 68)
  4. 로그인: `runner.login_state()`의 `ok`가 거짓이면 "로그인 필요: <이유>"(이어 하기 됨). 사람 턴은 `session_router.message()`가 보므로 여기서도 부른다
  5. 세션(`_session`): 실행의 세션이 없거나 보관됐거나 작업 폴더가 다르면 `store.create`(이름 "흐름 · <라벨> · <id 앞 6자>", 작업 폴더 = `work_dir` 또는 `work_dirs` 첫 폴더, 권한 `auto`, `tools`, `flow` = 실행 id, 과금 = 실행 meta `billing`)로 만들고 실행 meta `session`(또는 `slots`)에 적음. `fresh`면 적지 않음
  6. 턴 설정: `runner.update(s, {"model", "tools", "permission_mode": "auto", "handoff": 거짓, "billing": 실행 meta billing, "flow": 실행 id, "rules"})`(쉬는 중일 때만, 아니면 실패 · 이어 하기 됨). 단계마다 다시 넣어 앞 단계의 모델 · 도구와 세션 API로 바뀐 권한 모드 · 이어받기 · 과금이 남지 않는다. `flow`도 다시 넣어 앞 실행이 만든 세션을 이어 쓰면 지금 실행의 것으로(흐름 규칙 · 지침 · 작업 폴더 검사가 이 실행을 봄)
  7. 열쇠 기록 `{"session", "after": 지금 기록 수}`를 실행 meta에 먼저 쓰고, 취소 깃발을 한 번 더 본 뒤(4 ~ 6번 사이에 온 취소, 로그인 확인은 최대 10초) `runner.start(s, prompt)`. 거절(409 · 429 · 503 · 400)이면 그 문구로 실패(이어 하기 됨, 남은 열쇠는 2번이 "없음"으로 넘김). 받으면 `claude_calls + 1`
  8. 세션이 `idle`이 될 때까지 0.2초 조회(턴 끝 기록이 적힌 뒤 `idle`이 됨). 취소 깃발이면 `runner.stop(s)` 한 번, 끝날 때까지 기다린 뒤 취소
  9. `turn_answer`가 글이면 돌려줌. 아니면 로그인을 다시 확인해(턴 실패 뒤 실행기가 로그인 보관을 비움) "로그인 필요" 또는 "Claude 단계 실패: <마지막 result 글 앞 200자, 없으면 '답 없음'>"(이어 하기 됨)
  - 흐름 턴도 `runner.start`를 지나므로 한 세션 1턴 · 문지기(조각 3 턴 설정) · 시작 이벤트 검사(인증 출처 · 모델 · 권한 모드)를 그대로 거친다
  - 모델은 단계마다 정해 넘긴다(기본값 없음). 판단 · 문서 작성은 Opus, 말을 값으로 바꾸는 단순 변환은 Sonnet. 가짜 가이드는 Sonnet
  - 흐름 세션은 세션 목록에 보이고 대화를 볼 수 있다. 채팅 입력은 409 "흐름이 쓰는 세션입니다(보기만)". 세션 요약 · `main.js`에는 `flow` 칸을 싣지 않음(서버가 막고 화면은 그 문구를 보임)
- 도구 단계 `run.tool(key, name, config)`
  1. 열쇠 작업이 `running` · `stopping`이면 3번으로(새로 띄우지 않음), `done`이고 작업 기록에 `result` 줄이 있으면 그 결과를 돌려줌
  2. 그 밖(열쇠 없음 · 작업이 목록에 없음 · `failed` · `cancelled` · `interrupted` · `result` 줄 없는 `done`)이면 취소 깃발을 본 뒤 작업 시작(`_start` -> `jobs.start(name, config)`). 거절이면 그 문구로 실패(이어 하기 됨). 받으면 열쇠 `{"job": id}`를 바로 쓰고, 쓰기가 실패하면 `jobs.cancel` 한 번 한 뒤 예외를 올림. `own` 흐름은 갈아 끼운 앞 실패 작업을 `jobs.forget`으로 지움
  3. 작업이 끝날 때까지 0.2초 조회(`jobs.jobs[id].meta["status"]`). 취소 깃발이면 `jobs.cancel(job)` 한 번, 끝날 때까지 기다린 뒤 취소
  4. `done`이고 `result` 줄이 있으면 `{"job", "result", "files"}`, 아니면 "<열쇠> 작업 <상태>: <이유>"로 실패(이어 하기 하면 새 작업). 상태 글: `done` "끝(결과 줄 없음)" · `failed` "실패" · `cancelled` "취소됨" · `interrupted` "중단됨"
  - 결과는 `result.json` 대신 작업 기록의 마지막 `result` 줄(조각 5 `_finish`가 적음)에서 읽는다: 결과 파일 쓰기 실패 · 지운 작업 폴더에서 같은 실패가 되풀이되지 않게
  - 조각 5 `_finish`는 결과가 없어도 `result` 줄을 늘 적고, `recover()`도 중단된 작업에 `result` 줄(값 `None`)을 적는다 -> 재사용은 상태 `done` + `result` 줄일 때만. "`result` 줄 없는 `done`"은 그 줄 쓰기가 실패한 때뿐
  - 큐 관문 도구(`queue_gate`)는 409(학습 큐가 학습 중 · GPU 0이 바쁨)면 거절하지 않고 5초(`WAIT_S`)마다 다시 보며 meta `wait`에 이유를 둔다. 학습 큐가 다시 돌아 비킨 작업(`jobs.QUEUE_BACK`)이면 다시 기다려 새 작업으로(`docs/yolo_detect.md`, 조각 16 · 18)
  - `queue` 흐름 · 큐 관문 도구는 걸기 전에 같은 줄의 앞선 실행(다른 도는 실행 · 먼저 건 기다리는 실행)이 있으면 걸지 않고 기다린다: 기다리던 실행은 하나씩, 건 순서대로. 앞선 실행 검사를 지나면 같은 잠금 안에서 `wait`를 지운다
  - 격리(bwrap) · GPU 확인 · CPU 자리는 조각 5 그대로. 흐름이 띄운 작업도 작업 목록에 보인다

### 4.7 멱등(두 번 하지 않기)

- `interrupt` 재실행
  - 재개(`Command(resume=…)`) 때 LangGraph는 승인 노드를 처음부터 다시 돌린다
  - 승인 노드에는 `interrupt`와 내용 만들기(순수)만 있고, 앞 단계는 `durability="sync"`로 이미 체크포인트에 끝으로 적혀 다시 돌지 않는다(성공한 노드의 쓰기는 남음)
- 단계 도중 죽음 · 예외
  - LangGraph는 마지막 체크포인트(앞 단계 끝)부터 그 단계를 처음부터 다시 돌린다(실패한 시도의 쓰기는 버림)
  - 그래서 단계 안에서 띄운 턴 · 작업은 상황판 쪽 열쇠 기록(실행 meta `steps`)으로 막는다(멱등 열쇠는 부작용 전에 오래 남는 곳에, 반환값에 기대지 않음)
  - 열쇠 = 노드 이름 + 시도 번호(체크포인트의 상태 값) -> 다시 돌아도 같은 열쇠
  - 기록은 띄우는 쪽이 먼저(턴: 띄우기 전, 작업: `start`가 돌려준 직후) -> 끝난 턴 · 작업은 결과만 읽는다("이미 만든 결과물은 건너뜀")
  - 체크포인트가 없어 시작 입력으로 처음부터 도는 길도 같은 열쇠라 끝난 턴 · 작업을 건너뛴다
  - 남는 틈: 작업 `start` 뒤 기록 전에 프로세스가 죽으면 그 작업은 고아(재시작 정리가 신원 대조로 끄고 중단됨), 다시 돌면 새 작업 1개. 기록 쓰기 예외면 그 작업을 취소하고 올린다
- 감싸기의 "시작" 기록은 재개 때 한 번 더 적힐 수 있다(화면은 마지막 상태만 씀)

### 4.8 실행 상태 · 기록(var/runs)

- 자리 `var/runs/<uuid4 hex>/`(700): `meta.json`(상태) · `events.jsonl`(기록) · 흐름의 작은 결과(`sample`은 `saved.json`, `yolo_synth`는 `verdicts.json`)
- `Run`은 조각 2 `Session`을 물려받고 `LOG = "events.jsonl"`(조각 5 `Job`과 같음). meta 쓰기는 `set()`(임시 파일 -> `os.replace`), 기록은 ASCII JSON 한 줄씩
- 실행 id = LangGraph `thread_id`(32자)
- meta 칸: id · flow · label · status · reason · input(검사한 시작 칸 값, 체크포인터 밖 접수 기록) · node · attempt · claude_calls · session · steps(열쇠 기록) · ask · resumable · created · started · ended · billing. 흐름이 쓰면 더해지는 칸: wait(기다림 이유) · cap_from(4.6절) · slots · finished · pending · version(조각 71)
- 뜰 때 meta만 읽고, 칸 형식이 틀리거나 등록표에서 빠진 흐름의 meta는 `broken` 목록(조각 5와 같음). `meta.json`이 없는 폴더(만들다 실패)는 무시
- 상태
  - `running`(스레드 도는 중) · `stopping`(취소 중) · `waiting`(승인 대기, 스레드 없음)
  - `done` · `failed` · `cancelled` · `interrupted`(재시작으로 중단됨)
  - [이어 하기]는 `failed` · `interrupted`이고 `resumable`일 때만. `fail`로 끝난 실행 · 취소 · 호출 상한 · 막는 슬래시는 `resumable` 거짓
  - 끝나지 않은 실행(`open_run`): 도는 중 · 취소 중 · 승인 대기 · 이어 갈 수 있는 실패 · 중단(등록표 `lock`이 세는 것, 목록에 늘 싣는 것)
- 기록 종류: `run`(상태 · 이유) · `step`(node · state `start`/`done` · attempt) · `ask`(승인 내용) · `answer`(승인/거부 · 의견 · 판정) · `error`(예외 글)
- 끝 상태 적기(`_end`): 실행 잠금 안에서 메모리를 먼저 바꾸고(`ended`는 승인 대기면 None), 승인 대기면 `ask` 기록, `run` 기록, meta 쓰기. 기록 · meta 쓰기가 실패해도 메모리 상태는 그대로 두고 `error` 기록을 남겨 본다

### 4.9 실행 스레드(시작 · 승인/거부 · 이어 하기마다 1번)

1. 연결 열기 · `graph.py` 불러오기(실행마다 원본에서) · `build(run).compile(checkpointer=saver)`. 실패는 "흐름 파일 오류"
2. 체크포인트 보기: `saver.get_tuple(cfg)`가 `None`이면 없음, 있으면 `graph.get_state(cfg)`의 `tasks[].interrupts`로 걸린 승인을 본다
3. 입력 고르기
   - 승인/거부(그리고 승인 칸이 더 받는 답): 걸린 승인이 있으면 `Command(resume=답)`. 없으면 실패 "멈춘 자리가 없습니다"(이어 하기 됨, 체크포인트를 지웠거나 흐름 파일이 바뀐 때)
   - 시작 · 이어 하기: 걸린 승인이 있으면 `invoke` 없이 승인 대기로(ask = 그 값, 걸린 `interrupt()`에 `None`을 넣는 동작에 기대지 않음). 체크포인트가 없으면 meta의 시작 입력, 있으면 `None`(마지막 체크포인트의 남은 일을 다시)
   - 끝난 실행의 수정 요청(`reopen`, 또는 meta `pending`이 남은 이어 하기): `update_state(…, as_node="final_gate")`로 넣고 거기서 잇는다. 체크포인트가 없으면 실패(이어 하기 없음)(조각 71, `docs/docs_flow.md`)
4. `graph.invoke(입력, cfg, durability="sync")`
5. 끝 판정 `graph.get_state(cfg)`: `next`가 비면 끝(`values["fail"]`이 있으면 실패 · 이어 하기 없음) / 걸린 승인이 있으면 승인 대기(`ask` 기록) / 그 밖은 실패 "멈춘 곳을 알 수 없습니다(다음 단계 …)"(이어 하기 됨). 취소 깃발을 받았는데 승인에 닿았거나 실패면 취소됨, 끝까지 갔으면 끝
6. 맨 바깥 예외: 취소 -> 취소됨 / 단계 도우미의 실패(`StepFailed`) -> 실패(이어 하기는 도우미가 정함) / `sqlite3.Error` -> "체크포인트 DB 오류: <글>" / 불러오기 · 만들기 실패 -> "흐름 파일 오류: <예외>" / 그 밖 -> "단계 오류: <예외 형>: <글>"(이어 하기 됨, `error` 기록). 끝 상태 적기가 실패해도 메모리 상태는 바꾼다(조각 5 `_run`과 같은 꼴)
7. 연결 닫기

### 4.10 체크포인트

- `var/checkpoints.sqlite`(+ WAL의 `-wal` · `-shm`). var 700 · 서비스 `UMask=0077`이라 600
- `dash.sqlite`(조각 3)와 따로: 스키마가 LangGraph 몫이고, 조각 3의 쓰기 연결 1개 · 잠금 대기에 흐름 쓰기가 끼지 않게
- 연결은 실행 스레드 1번마다 열고 닫는다: `sqlite3.connect(경로, timeout=5, check_same_thread=False)` + `SqliteSaver(conn)`
  - LangGraph가 노드를 부른 스레드와 다른 스레드에서 저장할 수 있어 `check_same_thread=False`. 저장기는 자체 `threading.Lock`을 쓰고, 표 만들기(`setup`, WAL로 바꿈)는 처음 커서에서 저절로, 커서마다 커밋(설치한 3.1.3)
  - 요청 처리기는 이 DB를 열지 않는다(화면은 실행 meta · 기록만, 예외는 4.2절)
- `durability="sync"`: 단계가 끝날 때마다 다음 단계 전에 저장(가장 단단한 값)
- 직렬화: 기본 `JsonPlusSerializer`(msgpack · JSON), pickle 대체 꺼짐(기본) + 엄격 msgpack(4.1절). 상태 값은 글 · 수 · 사전 · 목록뿐
- 뜰 때 열지 않는다: DB가 깨져도 상황판은 뜨고, 그 실행이 "체크포인트 DB 오류"로 보인다
- 실행 지우기(`Runs.forget`, 끝난 실행만)는 그 thread의 체크포인트도 `delete_thread`로 지운다

### 4.11 재시작 · 이어 하기 · 취소

- 뜰 때 차례: 세션마다 `runner.recover` -> `job_runner.recover()` -> 공공문서 준비 -> `Runs.recover()`
  - `running` -> `interrupted`("상황판이 다시 떠서 멈췄습니다", resumable), `stopping` -> `cancelled`, `waiting`은 그대로(체크포인트에 멈춘 자리가 있음). 자동 재실행 없음, [이어 하기]를 눌러야 재개
  - 흐름의 턴 · 작업은 조각 2 · 5의 재시작 정리가 이미 중단됨으로 바꾸고 신원이 같은 프로세스만 끈다
- 승인/거부 · [이어 하기]: 4.9절 3번. 재시작 뒤에도 같은 thread_id로 된다
- 취소
  - 승인 대기 · 이어 갈 수 있는 실패 · 중단: 스레드가 없으니 바로 `cancelled`(등록표 `lock`을 풀 수 있게)
  - 도는 중: 깃발 + `stopping`. 단계가 기다리는 작업 · 턴을 끄고 끝날 때까지 기다린 뒤 `cancelled`. 순수 단계 사이에서는 다음 노드 시작에서 멈추고, 단계 안에서도 턴 · 작업을 띄우기 바로 앞에서 다시 봄
  - 취소된 실행은 이어 하지 않는다(새로 시작)
  - 완성한 것을 더 고치다 그만두면 취소됨 대신 완성으로 돌아간다(조각 71)

### 4.12 API

| 경로 | 요청 | 응답 | 오류 |
|---|---|---|---|
| `GET /api/workflows` | - | `{"flows": [{name, label, group, steps, max_attempts, claude_max, fields, own, track}], "runs": [요약], "engine": "ok" · "missing", "broken": [id]}`. runs는 끝나지 않은 것 전부 + 최근 끝난 것 50개, 새것 먼저 | - |
| `POST /api/runs` | `{"flow", "input": {}, "billing": "sub", "confirm_billing": false}` | 202 `{"id"}` | 400 모르는 흐름 · 칸 · `own` 흐름 · 키 과금인데 확인 없음 / 503 LangGraph 없음 · 흐름 규칙 파일 고장 · 키 문제 / 409 같은 `lock` 값의 끝나지 않은 실행 · 같은 줄에 도는 실행(`queue` · `parallel` 흐름 제외) / 422 형식 / 500 폴더 쓰기 실패(되돌림) |
| `GET /api/runs/{rid}?after=n` | - | `{"run": 요약 + ask · input · jobs(열쇠 -> 작업 id) · session_name, "events": [최대 500줄], "more"}` | 404 |
| `POST /api/runs/{rid}/resume` | `{"action": "approve" · "reject" · "continue" · (승인 칸의 `actions`), "feedback": ""}`(의견 2000자까지, 앞뒤 빈칸 자름) + 흐름이 받는 칸(`decisions` · `reasons` · `version` · `boxes`) | 202 `{"ok": true}` | 409 상태가 맞지 않음(승인/거부는 승인 대기만, 이어 하기는 이어 갈 수 있는 실패 · 중단만) · 승인 전에 할 일(`ask.hold`) · 다른 실행이 도는 중(`queue` · `parallel` 흐름 제외) / 503 LangGraph 없음 / 422 형식 · 그 단계가 받지 않는 답 · 판정 · 사유 / 500 상태 쓰기 · 다시 띄우기 실패 / 404 |
| `POST /api/runs/{rid}/cancel` | - | 202 `{"ok": true}` | 409 도는 · 승인 대기 · 이어 갈 수 있는 실행이 아니거나 이미 취소 중 / 404 |

- 요약 칸: id · flow · label · status · reason · node · attempt · claude_calls · resumable · session · created · ended · wait · billing + 입력의 count · posture · project · slides + job_ids(이 실행이 단계마다 띄운 작업)
- 주소의 실행 id는 사전에서 찾기만 한다(경로를 만들지 않음, 조각 5와 같음)
- 시작 차례: 등록표(400) -> `own`(400) -> 칸 검사(400) -> 엔진(503) -> 흐름 규칙 파일 고장(503) -> 키 문제(503, `billing`이 `sub`가 아닐 때) -> [실행 잠금: `lock`(409) -> 도는 실행(409, `queue` · `parallel` 흐름 제외) -> 사전 자리 잡기] -> 폴더 · meta(`running`, 시작 입력) · 기록 · 스레드(실행 잠금 밖, 조각 5 `jobs.start`와 같은 꼴). 쓰기가 실패하면 사전에서 빼고 폴더를 지운 뒤 500 "실행 폴더 · 파일을 쓰지 못했습니다"
- 승인/거부 · 이어 하기 · 취소도 상태 검사와 바꾸기를 한 잠금 안에서 한다(같은 실행을 두 탭에서 누르면 두 번째는 409)
  - 재개의 상태 쓰기 실패는 메모리를 되돌리고 500 "실행 상태를 쓰지 못했습니다". 그 뒤 기록 · 스레드 실패는 실패(이어 하기 됨) "실행을 다시 띄우지 못했습니다(기록 · 스레드)" + 500
  - 장별 판정 · 사유(`decisions` · `reasons`)의 검사는 `docs/gen2d.md` · `docs/yolo_detect.md`(조각 10 · 42 · 81), 공공문서의 답은 `public_docs.Docs.answer`를 지남(`docs/docs_flow.md`)
- 흐름 세션 채팅: `POST /api/sessions/{sid}/messages`는 meta `flow`가 있는 세션이면 409
- 진행 표시: 진행 흐름(SSE)에 싣지 않는다. 화면이 연 실행만 조회(`?after=n`), 목록은 15초(4.13절)
- 처리는 `flow_service.py`, `flow_router.py`는 HTTP로 바꾸기만(조각 5와 같음). 새 경로도 `Guard`(Host · Origin · 쿠키 입장) 아래

### 4.13 화면

- 흐름 실행 화면은 `frontend/static/runs.js`(Docs 작업 목록 · 단계 탭 · 승인 줄, 생김새는 `docs/docs_flow.md` 조각 22 · 49). `yolo_synth` 실행은 Yolo Detect 화면이 다룬다(`docs/yolo_detect.md`)
- 엔진 쪽에서 지키는 것
  - import는 같은 출처 `/static/<있는 파일>.js`만(`jobs.js`의 `el` · `request`(401이면 입장 화면) 등, 시험 9)
  - 글은 모두 `textContent` · 글자 노드, 속성은 코드에 적은 값과 칸 범위뿐. 승인 내용(Claude 글 포함)은 글자로만
  - 조회: 도는 실행 1초 · 승인 대기 실행 5초(다른 탭의 승인 · 취소를 따라감) · 목록은 탭이 보일 때 15초
  - 기록 줄은 최근 300줄
  - 엔진 없음이면 "LangGraph 없음: 흐름을 시작하지 않습니다"를 보인다
  - 상태 이름: 실행중 · 취소 중 · 승인 대기 · 종료 · 실패 · 취소됨 · 중단됨. [이어 하기]는 resumable일 때만, [취소]는 확인 창을 거침

## 5. 보안 · 실패 처리

### 5.1 유지하는 것

| 기존 안전장치 | 흐름에서 |
|---|---|
| Host · Origin 검사 · 쿠키 입장 | 흐름 경로 7개(`flow_router.py`)도 `Guard` 아래(경로 시험에 들어감) |
| 본문 크기 제한 | 1MiB 그대로, 입력은 등록표 칸만 · 의견 2000자 |
| CSP `default-src 'self'` · `textContent` · 인라인 스크립트/스타일 · 외부 주소 금지 | `runs.js`도 같은 정적 검사. 승인 내용(Claude 글 포함)은 글자로만 |
| 자식 환경변수 허용 목록(`ANTHROPIC_*` 금지) | 흐름은 자식을 직접 띄우지 않는다(턴 · 작업 실행기만). LangSmith · 엄격 msgpack 값은 상황판 프로세스 안에만 |
| uvicorn 프로세스 1개 | 흐름은 스레드 |
| 재시작하면 돌던 것은 "중단됨" | 도는 실행은 중단됨, 자동 재실행 없음, 승인 대기는 그대로 |
| 턴 시작 검사(`runner.start`) | 흐름 턴도 같은 검사를 지남(전체 동시 턴 상한은 없음) + 실행당 Claude 호출 상한 |
| 막는 슬래시(조각 2) | 흐름 프롬프트 첫 낱말도 같은 검사, 흐름 세션은 채팅 입력이 없음 |
| 훅 문지기 · 거부 규칙(조각 3) | 흐름 턴도 같은 턴 설정. `graph.py` 고치기 거부 2줄. `write_outside`는 흐름 세션 작업 폴더가 등록 폴더라 걸리지 않음 |
| 작업 격리 · GPU 규칙(조각 5) | 흐름의 도구 단계는 `jobs.start`만 거친다 |
| `var/` 700 | `runs/` · `checkpoints.sqlite`도 그 아래 |

### 5.2 흐름이 만드는 위험

| 위험 | 막는 법 |
|---|---|
| `graph.py`는 상황판 프로세스 안에서 돈다(문지기 밖, 토큰 · 설정을 읽을 수 있는 권한) | 등록표의 고정 경로(저장소 코드)의 원본만 컴파일해 불러옴(`__pycache__`의 pyc는 쓰지 않음). 세션 거부 `Edit(//mnt/data0/agent-dash/workflows/**/*.py)` · `Bash(*workflows/*graph.py*)` + 조각 3 `write_outside`. 흐름 코드는 PC에서 git으로만 바꾼다. 한계: 같은 계정이라 거부 규칙은 실수 방지 수준(상대 경로 셸 쓰기 등은 비켜 감) |
| 사람이 보지 않는 Claude 턴 | 단계마다 `--tools`로 줄임(가짜 가이드는 도구 없음), 실행당 호출 상한, 문지기 그대로, 프롬프트 막는 슬래시 검사, 대화는 세션 목록에서 볼 수 있음 |
| 체크포인트 역직렬화(DB에 쓸 수 있으면 코드 실행) | 엄격 msgpack(안전한 형만) · pickle 대체 꺼짐. 같은 계정 세션은 거부 규칙 `Read(…/backend/var/**)` · `Bash(*backend/var*)`(실수 방지)만 막는다 |
| LangSmith로 자료가 나감 | 추적 이름 3개(`LANGSMITH_TRACING_V2` · `LANGCHAIN_TRACING_V2` · `LANGSMITH_TRACING`)를 import 전에 `false`로 덮어씀(판정 차례는 4.1절, 시험 24), 키는 두지 않음(키가 없어도 경고만 내고 보내기를 막는 장치가 아님), 배치 때 바깥 연결 확인 |
| Claude 단계가 다른 턴의 답을 씀(시작 거절 뒤 같은 세션에서 돈 다른 턴 등) | 판정 함수가 `after` 뒤 이 프롬프트의 `user` 기록과 그 턴의 끝 상태만 봄, 흐름 세션은 보기만 |
| 같은 실행을 두 탭에서 승인 · 이어 하기, 시작 요청이 거의 같이 옴 | 상태 검사 · 바꾸기 · 넣기를 실행 잠금 한 번 안에서, 두 번째는 409 |
| `interrupt` 재실행 · 단계 재실행으로 일을 두 번 | 승인 노드는 `interrupt`만, 일은 단계 열쇠 기록으로 결과만 다시 읽음(4.7절) |
| 실행 스레드가 예외로 끝나 "실행 중"에 묶임 | 스레드 맨 바깥에서 받아 끝 상태를 적고, 적기가 실패해도 메모리 상태는 바꿈 |
| 단계가 끝나지 않음(도구 · claude가 멈춤) | [취소] -> 작업 취소 · 턴 중지 -> 끝날 때까지 기다린 뒤 취소됨 |
| 배포로 `graph.py`가 바뀐 뒤 옛 체크포인트를 이어 감 | 노드 이름을 바꾸는 배포 전에는 승인 대기 · 중단 실행을 끝내거나 취소(`docs/usage.md` 재시작 확인). 이어 가다 오류면 실패와 이유를 보임 |
| 거부 의견이 프롬프트로 들어감 | 사용자 본인의 글, 2000자, 가짜 가이드 단계는 도구 없음 |

### 5.3 실패 경로(어느 것도 조용히 넘어가지 않게)

| 경로 | 잡는 곳 | 상태 · 화면 | 이어 하기 |
|---|---|---|---|
| 노드 예외(날것) | 실행 스레드(`invoke` 밖) | 실패 · "단계 오류: <예외>" + `error` 기록 | 됨(그 단계부터) |
| 시도 소진(가짜 흐름 3번) | 그래프: 검사 실패 3번 -> 승인 상자에 검사 실패를 보임 / 3번째 거부 -> `fail` | 승인 대기(검사 실패 표시) / 실패 · "시도 3번을 다 썼습니다" | 안 됨(새 실행) |
| 취소 | 깃발 -> 단계 기다림이 작업 취소 · 턴 중지 | 취소 중 -> 취소됨 | 안 됨 |
| 로그인 만료 | Claude 단계 전 `login_state`, 턴 실패 뒤 다시 확인 | 실패 · "로그인 필요: <이유>"(머리줄 로그인 표시와 같음) | 됨(로그인한 뒤) |
| 체크포인트 DB 잠김 · 깨짐 | `sqlite3.Error`(5초 기다린 뒤) | 실패 · "체크포인트 DB 오류: <글>" | 됨(체크포인트가 없으면 시작 입력으로) |
| 턴 · 작업 시작 거절(도는 턴 · 키 상한 · CPU · GPU · bwrap 없음) | 단계 도우미 | 실패 · 거절 문구 그대로 | 됨 |
| 작업 실패 · 턴 실패 | 단계 도우미 | 실패 · "<열쇠> 작업 <상태>: <이유>" · "Claude 단계 실패: <글>" | 됨(새 작업 · 턴) |
| Claude 호출 상한 | 단계 도우미 | 실패 · "Claude 호출 상한(<값>)" | 안 됨 |
| 막는 슬래시로 시작하는 프롬프트 | 단계 도우미 | 실패 · "막는 슬래시 명령으로 시작하는 프롬프트입니다" | 안 됨 |
| 흐름 파일 불러오기 · 만들기 실패 | 실행 스레드 | 실패 · "흐름 파일 오류: <예외>" | 됨(고친 뒤, 체크포인트가 없으면 시작 입력으로) |
| 승인/거부 때 멈춘 자리 없음 | 실행 스레드 | 실패 · "멈춘 자리가 없습니다" | 됨(처음부터, 끝난 턴 · 작업은 건너뜀) |
| 그래프가 멈췄는데 걸린 승인이 없음 | 실행 스레드 | 실패 · "멈춘 곳을 알 수 없습니다(다음 단계 …)" | 됨 |
| Claude 답 해석 실패 | 흐름 | 흐름이 정함(`fail` 또는 다시 묻기 번호) | 흐름이 정함 |
| 상황판 재시작 · 비정상 종료 | 뜰 때 정리 | 중단됨 | 됨 |

## 6. 테스트(가짜 claude · 가짜 도구)

### 6.1 가짜

- 가짜에 더할 흉내는 없다. 이미 있는 것으로 된다
  - `fake_claude.py`: `echo`(받은 프롬프트를 답으로 -> 의견이 들어갔는지) · `logged_in` false(로그인) · `limit`(턴 실패) · `hang`(취소). 호출마다 `calls.jsonl`(호출 수 · `--tools` · `--model` 확인)
  - `tools/sample/count.py`(`sample_count`): n · delay(느린 단계). 실행기 경로를 없는 파일로 바꾸면 작업 실패(시험에서 monkeypatch)
  - config `bwrap: null`(격리 끔)로 PC에서도 작업이 돈다(조각 5와 같음)
  - 시작 거절 · 다른 턴은 `runner.start`를 409 거절로 바꿔 끼우는 monkeypatch와 `runner.start` 직접 호출로 만든다
- 엔진 시험은 가짜 흐름 `sample`로 돈다

### 6.2 pytest 표

- `test_flows.py`의 시험 docstring 번호가 이 표의 번호. 엔진 = LangGraph 필요(없으면 `skipif`로 건너뜀), 리눅스만 = `LINUX` 표시

| # | 시험 | 엔진 | 리눅스만 |
|---|---|---|---|
| 1 | 등록표 모양: 이름 규칙 · 묶음 3개 중 · `graph.py` 있음 · 칸 형식(`check_fields`를 지남) · 단계 이름 겹침 없음 · 상한(`own`은 0 이상, 그 밖 1 이상) · `track`이 노드를 차례대로 덮음 · `sample` 값 | - | - |
| 2 | 엔진 없음(monkeypatch): 목록은 `engine: "missing"`, 시작 · 이어 하기 · 승인 503, 승인 대기 취소는 됨 | - | - |
| 2(나) | 깨진 설치: LangGraph import가 ImportError 밖의 예외(가짜 모듈) -> `flows`는 불러와지고 엔진 없음 | - | - |
| 3 | 시작 검사: 모르는 흐름 · 모르는 칸 · 범위 밖 400(받은 값을 되돌리지 않음), 본문 모양 422 | - | - |
| 3(나) | 쓰기 실패 되돌림: 시작의 meta 쓰기 실패 -> 500 · 사전 · 폴더 되돌림 / 재개의 상태 쓰기 실패 -> 500 · 승인 대기 그대로 | - | - |
| 4 | 재시작 정리: meta를 손으로 둔 실행 `running` -> 중단됨(resumable) · `stopping` -> 취소됨 · `waiting` 그대로(ask 유지) · 깨진 meta는 broken | - | - |
| 5 | 상태 검사: 승인 대기 취소 -> 취소됨, 다시 취소 409, 취소된 것 승인 409, 끝난 것 이어 하기 409, 없는 id 404, 의견 2001자 422 | - | - |
| 6 | 도구 단계(`Run.tool` 직접): 같은 열쇠 두 번 -> 작업 1개 · 같은 결과 / 실패한 작업의 열쇠 -> 새 작업 / `result` 줄 없는 `done` 작업(메모리에서 줄을 지워 만듦) -> 새 작업 / 열쇠 작업이 도는 중 -> 새로 안 띄우고 기다림 / 열쇠 기록 실패 -> 작업 취소 + 예외 / 기다리는 중 취소 -> 작업 취소 + 취소 / 시작 거절 -> 실패(문구) | - | - |
| 7 | Claude 단계(`Run.claude` 직접): 첫 호출 1번(`--tools ""` · `--model sonnet`) / 같은 열쇠 다시 -> 호출 없음 / 턴 실패(`limit`) 뒤 -> 새 호출 / 시작 거절(`runner.start` 409) 뒤 같은 세션에서 다른 턴이 끝남 -> 그 답을 쓰지 않고 새 호출 1번 / 로그인 없음 -> "로그인 필요" · 호출 없음 / 상한 -> 실패 · 호출 없음 / 막는 슬래시로 시작(U+FEFF로 가린 것 포함) -> 실패 · 호출 없음 / 보관한 흐름 세션 -> 새 세션 / 세션 API로 권한 모드 `plan` · 이어받기 켬 · 과금 키 1(확인 플래그, 키 파일 있음) 뒤 다른 모델 · 도구의 단계 -> 그 턴은 지정 모델 · 도구 · `auto` · `--resume` · 실행의 과금(구독 실행이면 턴 설정에 `apiKeyHelper` 없음 · 키 지문 없음 · meta `billing` `sub`) / `hang` 중 취소 -> 턴 중지 + 취소 | - | - |
| 7(나) | 열쇠 기록은 `runner.start` 전 / 열쇠의 턴이 도는 중(띄운 뒤 스레드가 죽은 꼴) -> 새로 부르지 않고 기다려 그 답 | - | - |
| 7(다) | 턴 도중 로그인이 끝나 턴 실패 -> 다시 확인해 "로그인 필요"(이어 하기 됨) | - | - |
| 8 | 세션 `tools` · `flow` 칸: 없음이면 `--tools` 안 줌, `""`면 줌, 이상한 값은 턴 시작 400, 흐름 세션에 채팅 보내기 409 | - | - |
| 9 | 정적 · 경로 검사(`test_web.py`): `runs.js` 금지 단어 · import 대상 · 파일 목록 · 태그, 흐름 경로 401/403(`{rid}`는 규칙 경로와 같은 바꿈 값, `Guard`가 경로 값을 보기 전에 막음) | - | - |
| 9(나) | 화면 동작(node `frontend/tests/runs.test.mjs`, 가짜 DOM · fetch, `test_web.py`가 돌림): 승인 대기 -> 승인 상자 · 취소 보임, 승인 내용은 글자 그대로, 거부 요청 `{action, feedback}` / 이어 갈 수 있는 실패 -> [이어 하기] · [취소], 이어 갈 수 없는 실패 -> 버튼 없음 | - | - |
| 10 | 노드 이름 = 등록표 단계 이름 | O | - |
| 11 | 승인에서 멈춤: 승인 대기 · ask 시도 1 · 검사 통과, 단계 시작/끝 기록, Claude 1번 · 작업 1개 | O | - |
| 12 | 승인 -> 끝, `saved.json`, Claude 1번 · 작업 1개 그대로(재개가 일을 다시 안 함) | O | - |
| 13 | 거부 + 의견 -> 시도 2 승인 대기, 두 번째 프롬프트에 의견(echo), 3번째 거부 -> 실패 · 이어 하기 409 | O | - |
| 14 | 검사 실패 `bad` 2 -> 시도 3에서 통과, 작업 3개 · Claude 1번(가이드 다시 안 돎). `bad` 3 -> 승인 상자에 검사 실패, 승인하면 끝 | O | - |
| 15 | 승인 대기에서 재시작(앱을 다시 만듦) -> 그대로 승인 대기 -> 승인 -> 끝 | O | - |
| 16 | 끝 상태를 못 적고 죽은 꼴: 승인 대기까지 간 뒤 meta를 `running`으로 되돌리고 다시 띄움 -> 중단됨 -> 이어 하기 -> `invoke` 없이 승인 대기(ask = 걸린 값), Claude 1번 · 작업 1개 그대로 | O | - |
| 17 | 단계 도중 강제 종료: 하위 프로세스에서 실행 -> 생성 작업 중 SIGKILL -> 다시 띄움 -> 중단됨 -> 이어 하기 -> 생성만 새로(작업 2개: 중단됨 1 · 끝 1), 가이드 안 돎(Claude 1번), 남은 도구 프로세스가 꺼짐 | O | O: PC는 가상환경 `python.exe`가 실제 파이썬을 자식으로 띄워 강제 종료가 손자까지 안 닿고, 남은 프로세스 신원 대조가 `/proc` 기반 |
| 18 | 작업 실패 길: 실행기 경로를 없는 파일로 -> 실패(이유) · resumable -> 되돌리고 이어 하기 -> 승인 대기, Claude 1번 | O | - |
| 19 | 로그인 만료: `logged_in` false -> 실패 "로그인 필요" · 호출 없음 -> true로 -> 이어 하기 -> 승인 대기 | O | - |
| 20 | 도는 중 취소: delay 크게 -> 취소 -> 취소 중 -> 취소됨, 작업 취소됨, 이어 하기 409 | O | - |
| 20(나) | 단계 감싸기 확인 뒤에 온 취소(`_invoke`를 바꿔 끼움): 승인 대기 · 실패로 끝나면 취소됨(ask 없음 · 이어 하기 없음), 끝까지 가면 끝 | O | - |
| 20(다) | 깃발이 선 뒤: 노드 감싸기 · Claude 단계 · 도구 단계 모두 띄우지 않고 취소(턴 · 작업 0개) | - | - |
| 21 | 체크포인트 DB 잠김: 시험이 `BEGIN EXCLUSIVE`를 쥔 채 시작(기다림 상수를 줄임) -> 실패 "체크포인트 DB 오류" · resumable -> 풀고 이어 하기 -> 체크포인트가 없어 시작 입력으로 -> 승인 대기 | O | - |
| 21(나) | 단계마다 저장(`durability="sync"`): 넘긴 값이 `sync`(설치본 기본 `async`와 구별), 생성 작업이 도는 동안 체크포인트에 가이드 단계 끝이 이미 있음 | O | - |
| 22 | 동시성: 도는 중 두 번째 시작 409, 첫 실행이 승인 대기면 됨 / 같은 실행에 승인 두 번 -> 둘째 409 | O | - |
| 23 | 호출 상한은 사람이 마지막으로 답한 뒤부터 셈: `claude_max` 1 -> 거부(사람 답) 뒤 가이드는 다시 부름 / `claude_max` 0 -> 첫 가이드에서 실패 "Claude 호출 상한(0)" · resumable 거짓 | O | - |
| 24 | `flows` import 뒤 환경변수: `LANGSMITH_TRACING` "false" · `LANGGRAPH_STRICT_MSGPACK` "true", 엔진이 있으면 추적 이름 4개를 모두 true로 둔 하위 프로세스에서 import 뒤 langsmith 판정이 꺼짐 | - | - |
| 25 | 체크포인트 없는 실행: (가) 첫 시작에서 흐름 파일 오류(불러오기 `SyntaxError` -> 만들기 `RuntimeError`) -> 실패 · resumable -> 같은 자리에서 고친 뒤 이어 하기 -> 승인 대기 (나) 승인 대기에서 체크포인트 파일을 지움 -> 승인 -> 실패 "멈춘 자리가 없습니다" · resumable -> 이어 하기 -> 처음부터 돌되 가이드 · 생성은 열쇠로 건너뜀(Claude 1번 · 작업 1개 그대로) -> 승인 대기 | O | - |
| 25(나) | `load_graph`는 원본을 컴파일해 불러옴(`__pycache__`에 머리가 맞는 pyc가 있어도 실행하지 않음 · `sys.modules`에 넣음) | - | - |
| 26 | 노드 날것 예외: `saved.json` 자리를 폴더로 -> 승인 -> 실패 "단계 오류" · resumable -> 폴더 지우고 이어 하기 -> 끝, 저장만 다시(Claude 1번 · 작업 1개 그대로) | O | - |

- 번호 없는 엔진 시험(같은 파일): 판정 함수 `turn_answer`(이 프롬프트의 기록만) · 흐름 시작의 과금(조각 69) · 다른 실행이 돌 때 답을 받는 것은 `queue` 흐름만 · `_busy`가 세는 실행 · `queue` 흐름 작업은 같은 줄만 기다림(조각 22-1) · 앞선 실행 검사 뒤 `wait` 지우기(조각 18) · 공공문서 표지 칸(조각 70)
- 엔진 없이 도는 것: 1 ~ 9 · 24 · 2(나) · 3(나) · 7(나) · 7(다) · 9(나) · 20(다) · 25(나). 등록 · API 검사 · 재시작 정리 · 상태 검사 · 단계 도우미 멱등(작업 · 턴 실제 실행기 + 가짜) · 화면 정적 검사 · 화면 동작(node)
- 엔진이 있어야 도는 것: 10 ~ 23 · 25 · 26 · 20(나) · 21(나). 17은 리눅스(GPU 서버 `uv run pytest`)에서만. PC에서 가까운 길은 18 · 26(예외 뒤 그 노드만 다시) · 21(나)(단계마다 저장)이고, 강제 종료 길은 GPU 서버의 17로만 본다

### 6.3 브라우저 확인

| 검증 줄(조각 9) | PC · 가짜 claude | 배치 뒤(GPU 서버, PC · 폰 Chrome) |
|---|---|---|
| 가짜 흐름이 승인 단계에서 멈추고, 승인/거부에 따라 이어지거나 재시도되는지 | `docs/usage.md`의 가짜 claude 띄우기로 가짜 흐름 시작 -> 승인 대기 -> 거부 + 의견 -> 반복 2/3 -> 승인 -> 끝. 폰 너비(375)에서 버튼 · 의견 칸이 보이는지 | 같은 순서, 가이드 실제 Claude 2턴(그때 확인받음) |
| 서버를 재시작해도 멈춘 자리에서 재개되는지 | 승인 대기에서 uvicorn을 끄고 다시 띄움 -> 그대로 승인 대기 -> 승인 -> 끝 | 서비스 재시작(확인받음) 뒤 같은 확인. 아래 줄에서 승인 대기에 닿은 실행을 이어 써서 턴을 늘리지 않음 |
| 단계 도중 재시작 뒤 [이어 하기]로 이어지는지 | delay를 크게 해 생성 중 uvicorn을 끄고 다시 띄움 -> 중단됨 + [이어 하기] -> 생성부터 다시, Claude 호출 수 그대로 | 같은 확인 + 남은 `count.py` 프로세스 없음(`ps`), 가이드 실제 Claude 1턴 |

- PC 확인(2026-12-11, 가짜 claude · 시험용 가짜 키): 위 세 줄 모두 됨. 거부 의견의 `<b>`는 글자로만(요소 0개), 의견은 다음 시도의 가이드 턴 프롬프트에 들어감(Sonnet · `--tools ""` · auto · 같은 세션 이어 하기 · 구독). 생성 도중 재시작 -> "중단됨 · 상황판이 다시 떠서 멈췄습니다", 생성 "멈춤" -> [이어 하기] -> 생성부터(가이드 Claude 호출 1/10 그대로). 흐름 세션 채팅은 409(입력 글은 남음), 이 세션에서 API 키 1을 골라도 다음 가이드 턴 전에 구독으로 되돌아가고 그 턴은 helper 없음. 375px 한 열 · `scrollWidth` 375, CSP 위반 · 스크립트 오류 없음. 이 확인 뒤 화면은 Docs 작업 목록으로 바뀜(4.13절)

### 6.4 GPU 서버 배치 때 확인할 것(미실측)

- `uv sync`로 두 패키지 설치(내려받기 확인), 딸린 패키지 목록 · `.venv` 크기 증가를 기록
- 뜬 뒤 `GET /api/workflows`의 engine "ok", 오류 줄 없음
- `var/checkpoints.sqlite`(+ `-wal` · `-shm`) 권한 600 · `var/` 700(저장소를 둔 디스크의 기본 ACL이 var 아래로 새지 않는지 `getfacl`)
- 흐름이 도는 동안 uvicorn 프로세스의 바깥 연결이 없는지(`ss -tnp`): LangSmith로 나가지 않음. 서비스 환경에 `LANGSMITH_*` · `LANGCHAIN_*`(특히 `LANGCHAIN_TRACING`)가 있는지
- `uv run pytest`로 17(리눅스 전용) 포함 전체, 17 통과 필수
- 브라우저 확인 3줄(재시작은 확인받음), 실제 Claude 3 ~ 4턴
- 검수 실측 1턴(7절 물음 3): GPU 서버 임시 폴더에 임시 스킬 `.claude/skills/qa-probe/SKILL.md`(정해진 낱말을 답하게) -> 그 폴더에서 상황판 턴과 같은 플래그(`--permission-prompts none` · `--strict-mcp-config`) · 허용 목록 환경에 `--tools "Read,Grep,Glob"` · `--model sonnet` · `--effort low`로 `/qa-probe` 1번 -> `init.tools` · 오류 여부 · 답에 그 낱말이 있는지(안 불리면 스킬 내용을 프롬프트에 붙이는 길로) -> 결과 기록, 임시 폴더 지움

## 7. 정한 것

- 정한 것(2026-12-10): 1 (가) 구현 시작 때 PC 시험 venv에 받음(어림 패키지 29개 · 약 4.8MB) · 2 상한 10 · 3 (가) 배치 확인에 1턴 · 4 (가) 부름. 3 · 4의 실제 claude 호출은 그때마다 확인받는다

| # | 물음 | 정한 것 | 이유 |
|---|---|---|---|
| 1 | LangGraph 내려받기(`langgraph==1.3.0` · `langgraph-checkpoint-sqlite==3.1.3` + 딸린 패키지, PC 시험 venv · GPU 서버 `backend/.venv`) | (가) 구현 시작 때 PC venv에 받기 | 승인 멈춤 · 재개 · 실패 길을 PC에서 돌린 뒤 배치 |
| 2 | 흐름 1회당 Claude 호출 상한. 흐름마다 등록표 칸 `claude_max` | 가짜 흐름 10 | 가짜 흐름은 많아야 3번. 다른 흐름 값은 그 흐름이 정함(`yolo_synth` 0 · `public_docs` 32) |
| 3 | 검수(QA) 스킬 실측: 도구를 줄인 `claude -p`에서 `/qa-<분야>`가 불리는지, 2.1.339에 없는 Grep · Glob을 `--tools`에 넣을 때의 처리. 실제 claude 1턴(Sonnet · `--effort low`, 임시 스킬) | (가) 이 엔진 배치 확인에 1턴(엔진 쪽 새 세션 · 판정 형식은 첫 검수 흐름에서) | 처음 계획 범위대로이고 조각 11 설계가 이 실측을 따른다. 코드 없이 1턴 |
| 4 | 운영(GPU 서버)의 가짜 흐름 가이드 단계가 실제 Claude를 부를지("가짜 단계 = 정해진 답"이라는 뜻과 다름) | (가) 부름(Sonnet · 도구 없음 · 시도마다 1턴) | 흐름 턴의 길을 실제로 확인할 수 있고, 실제 호출은 그때마다 확인받음 |

## 8. 설치본에서 확인한 것(PC, `langgraph` 1.3.0 · `langgraph-checkpoint-sqlite` 3.1.3)

- `SqliteSaver`: 자체 `threading.Lock` · 처음 커서에서 `setup()` 저절로(WAL + 표 만들기) · 커서마다 커밋
- 엄격 msgpack 값은 import 때 `checkpoint/serde/_msgpack.py`가 읽음 -> `flow_service.py` 맨 위에서 덮어씀(시험 24). 엄격 모드에서 승인 내용 · 재개 값이 복원됨(엔진 시험)
- 노드 예외 뒤 `invoke(None)`은 실패한 노드만 다시 돎(18 · 26, 탐침). 노드 안의 사용자 예외는 감싸이지 않고 올라옴
- `invoke` 안의 `sqlite3` 오류도 감싸이지 않고 올라오고 그 단계의 쓰기는 버려짐(탐침: 실행 도중 잠김). 시험 21의 잠김은 `invoke` 전 `saver.get_tuple`에서 같은 오류("체크포인트 DB 오류: database is locked")
- 체크포인트 없는 thread에 `invoke(None)`은 `EmptyInputError`(탐침, 코드는 기대지 않음)
- `langsmith`(0.16.10)는 import되지만 추적 판정은 꺼짐: 판정 차례가 `LANGSMITH_TRACING_V2` 먼저라 이 이름도 덮어씀(시험 24)
- `sqlite-vec` 윈도우 휠로 설치됨
- 설치 전 PC venv(파이썬 3.12.9 · SQLite 3.45.3)에는 `langgraph` · `langchain_core` · `langsmith` · `aiosqlite` · `ormsgpack`이 없었음(2026-12-10 `find_spec`)

## 한계 · 미실측

- 실측(GPU 서버, 실제 Claude): 견본 흐름 1회(2026-12-15: 가이드 1회 뒤 승인 단계에서 멈춤 · 승인 -> 끝, `--tools ""`의 시작 이벤트 `tools`는 빈 목록), 공공문서 흐름은 검수까지(2026-12-21, `docs/docs_flow.md` 한계 · 미실측 절)
- 미실측: 물음 3의 검수 스킬(`/qa-<분야>`) 실측 1턴과 6.4절 배치 확인 목록
- GPU 서버의 딸린 패키지 목록 · `.venv` 크기
- 강제 종료 뒤 `invoke(None)`이 그 노드만 다시 도는지 · 남은 도구 프로세스가 꺼지는지 -> 시험 17(리눅스)
- 승인 값을 받은 직후(승인 단계 끝 저장 전) 죽으면 다시 묻는지 · 받은 값이 남는지(어느 쪽이든 부작용 없음)
- `langsmith`가 import 때 네트워크를 쓰는지(물려받은 환경이 켜도 판정이 꺼지는 것은 PC 시험 24) -> 배치 때 바깥 연결 확인
- `LANGCHAIN_TRACING`(옛 v1 이름)이 true인 환경은 `invoke`가 콜백을 만들 때 langchain_core가 `RuntimeError`(v1 추적은 더 이상 없음)를 내 흐름이 "단계 오류"로 멈춘다(자료는 나가지 않고 조용히 넘어가지도 않음, 탐침 · 설치본 `callbacks/manager.py`). 막으려면 맨 위 덮어쓰기에 1줄
- 도구를 줄인 `-p`에서 스킬이 불리는지 · `--tools`에 없는 이름의 처리 -> 물음 3
- `graph.py`를 고친 뒤 멈춰 있던 체크포인트를 이어 가는지(노드 이름이 같으면 될 것으로 봄)
- 0.2초 조회의 부담(무시할 만하다고 봄) · 실행 1번의 체크포인트 크기
- 기대지 않아 확인하지 않는 것: 걸린 `interrupt()`에 `invoke(None)`, 멈춘 자리 없는 thread에 `Command(resume=…)`
- 남는 틈(과금): Claude 단계 6번 `runner.update`와 7번 `runner.start` 사이(같은 스레드의 몇 줄)에 세션 API로 과금을 바꾸면 그 한 턴은 바꾼 과금으로 돈다. 확인 창을 지난 사용자 선택이고 하루 비용 상한은 그대로 걸림. 막으려면 흐름 세션의 과금 바꾸기를 409로(지금은 막지 않음)
- 재개의 기록 · 스레드 실패 길(500 "실행을 다시 띄우지 못했습니다")은 시험 없음
- 목록의 접힌 줄 · 실행 수는 목록 조회 주기(15초)만큼 늦게 바뀜
- 화면 동작은 가짜 DOM 시험과 2026-12-11 PC 브라우저 확인까지, Docs 작업 목록으로 바뀐 뒤의 엔진 쪽 화면은 `docs/docs_flow.md` 몫

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 9 | 작업 흐름 엔진(LangGraph): 등록표 · 흐름 파일 규약 · 단계 도우미 · 멱등 · 실행 상태 · 체크포인트 · 재시작 · API · 시험 | 1 ~ 8 · 한계 · 미실측(동작 4절, API 4.12절, 흐름 파일 규약 4.4절, 테스트 표 6.2절) |
