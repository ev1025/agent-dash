# 기반 · 접속 · 구조

- GPU 서버의 사용자 서비스(uvicorn 1개)가 `claude -p` 턴을 돌리고, PC · 폰 브라우저가 유닉스 소켓 + SSH 포워딩으로 들어와 보는 상황판의 뼈대: 접속 · 입장 · 요청 검사, 세션 기록, 턴 실행 규약, 고정 거부 · 공통 규칙, 서비스 · 프로세스 묶음, 푸시 전 검사, 구조 화면, 시험 구성, 그 바탕이 된 GPU 서버 실측(조각 0)
- 코드 자리: `backend/main.py`(띄우기 · 서비스 잇기) · `backend/app/api/auth_router.py`(입장) · `backend/app/core/security.py`(토큰 · 쿠키 · 요청 검사) · `backend/app/core/config.py`(설정 읽기 · 검사) · `backend/app/services/turn_service.py`(턴 실행 · 기록 · 검사 · 중지 · 재시작 정리) · `backend/claude_settings.json` · `backend/session_rules.md` · `backend/app/services/job_service.py`(`scope` · `command`) · `deploy/agent-dash.service` · `deploy/check_push.py` · `frontend/static/arch.js` · `backend/tests/`
- 접속 · 배포 · 토큰 교체 절차는 `docs/usage.md`, 대화 화면 · 여러 세션은 `docs/chat.md`(조각 2 · 19), 상황판 규칙 · 훅은 `docs/rules.md`(조각 3)

## 1. 구성

| 파일 | 내용 |
|---|---|
| `.gitignore` | `backend/var/` · `work/` · `projects/` · `ext/` · `deploy/*.local.*` · `CLAUDE.local.md` · `.claude/settings.local.json` · 가상환경 · 캐시 |
| `backend/pyproject.toml` | 파이썬 3.11 이상, `fastapi` · `uvicorn`(그 밖 흐름 · 문서 라이브러리는 각 기능 문서), 개발용 `pytest` · `httpx` |
| `backend/main.py` | `create_app`: 설정 읽기 -> 서비스 만들기 · 잇기 -> 요청 검사 · 화면 파일 · 라우터 9개 등록 |
| `backend/app/api/` | 경로(`<도메인>_router.py`). 화면 `/` · 토큰 입장 `/enter`는 `auth_router.py` |
| `backend/app/core/` | `config.py`(기본값 `DEFAULTS` · `config.json` 읽기와 검사 `load`) · `security.py`(토큰 · 쿠키 `Gate`, 요청 검사 · 보안 머리말 `Guard`) |
| `backend/app/dependencies/` · `backend/app/schemas/` | `app.state`의 서비스를 경로에 주는 함수(`state.py`) · 요청 본문 모양(`<도메인>_schema.py`) |
| `backend/app/services/turn_service.py` | `claude -p` 실행 · 이벤트 기록 · 시작 이벤트 검사 · 중지 · 재시작 정리 |
| `backend/claude_settings.json` | 턴 설정의 바탕: 고정 거부(`permissions.deny`) · 모델 목록(`availableModels`). 훅 항목은 턴마다 코드가 더한다(4.1절) |
| `backend/session_rules.md` | 매 턴 붙이는 공통 규칙(5.2절). 흐름 턴은 흐름 지침 파일로 바꿔 붙임(`docs/flows.md`, 조각 9) |
| `frontend/static/` | 빌드 없는 HTML · JS · CSS. 입장 화면 `enter.html` · `enter.js`(인라인 스크립트 금지라 스크립트도 파일), 본 화면 `index.html` · `main.js` · `main.css`, 구조 화면 `arch.js`(8절) |
| `backend/tests/` | 가짜 claude(`fake_claude.py`) · `conftest.py` · 시험 파일(9절) |
| `frontend/tests/` | 화면 스크립트 시험(`*.test.mjs`, node 22 이상. `backend/tests/test_web.py`가 node가 있으면 같이 돌린다) |
| `deploy/agent-dash.service` | 사용자 서비스 파일(계정 · uid 없음, 6.1절) |
| `deploy/check_push.py` · `deploy/hooks/pre-push` | 푸시 전 검사(7절) |
| `docs/usage.md` | 접속 · 배포 · 설정 · 토큰 교체 · 분실 대응(SSH 별칭만 표기) |

- 코드와 문서의 `jobs.이름` 같은 짧은 이름은 import 별칭이다(`from app.services import job_service as jobs`)
- PC 시험 가상환경은 저장소 밖 `%LOCALAPPDATA%\agent_dash\venv`(지워도 다시 만들 수 있음, 패키지 목록은 `docs/usage.md` "PC에서 시험 · 띄워 보기")
- 화면 라이브러리(Preact · htm 등)는 쓰지 않고 순수 JS
- 웹 쪽(`main.py` · `app/api/` · `app/core/`)과 `turn_service.py`(claude 실행 · 기록 · 검사)를 나눈 것은 턴 실행을 따로 시험하려고

## 2. 접속 · 입장 · 요청 검사

### 2.1 접속

- uvicorn 프로세스 1개, `backend/`에서 `uvicorn main:create_app --factory`. 실행 자료 폴더 `var`는 환경변수 `AGENT_DASH_VAR`, 없으면 `backend/var`. GPU 서버에서는 `--uds <저장소>/backend/var/run/dash.sock`(`var` · `var/run` 700. 뜰 때 코드가 700으로 만들고 맞춘다: uvicorn은 소켓을 0o666으로 만들기 때문). 외부 포트는 열지 않는다
- PC 개발 때는 `127.0.0.1:8765`(`allowed_hosts`도 그 값으로), `var` 자리는 환경변수 `AGENT_DASH_VAR`로 바꾼다
- PC 터널 · 폰 접속 주소와 별칭 설정은 `docs/usage.md` "접속(PC)" · "PC 터널 자동 유지"

### 2.2 접속 토큰 · 입장 쿠키

- 토큰: 처음 뜰 때 `var/token`이 없으면 만든다(`secrets.token_urlsafe(32)`, 권한 600). 비어 있으면 뜨지 않는다
- `/enter`에 맞는 토큰을 넣으면 서명한 쿠키 `agent_dash`(`HttpOnly` · `SameSite=Strict`, 400일)를 준다. 첫 화면(`/`)을 열 때마다 400일로 다시 줘 쓰는 동안은 만료되지 않는다
- 쿠키 서명 키는 토큰에서 나온다: 토큰을 바꾸면 이전 쿠키는 모두 무효(절차는 `docs/usage.md` "토큰 교체 · 분실")
- 틀린 토큰은 잠그지 않고 응답만 1초 늦춘다(`ENTER_DELAY`, 스레드를 잡지 않는 `asyncio.sleep`). 다른 프로그램이 일부러 틀려 사용자를 막지 못하게, 토큰 32바이트라 맞히기는 사실상 불가능
- 입장 없이 열리는 경로는 `/enter` · `/static/enter.js` · `/static/main.css`뿐. 그 밖은 쿠키가 없으면 API는 401 `입장 필요`, 화면은 `/enter`로 303

### 2.3 요청 검사(`Guard`, 모든 요청)

| 차례 | 검사 | 어긋나면 |
|---|---|---|
| 1 | `Host`가 `allowed_hosts`(기본: 폰 터널 `127.0.0.1:8000` · PC 자동 터널의 상황판 전용 이름 `agentdash.localhost`) 안 | 400 `bad host`. 다만 GET이고 옛 PC 주소(`MOVED`)면 새 이름의 같은 경로로 308 + 옛 쿠키 지움 |
| 2 | POST 등 쓰기는 `Origin`이 `http://<허용 Host>` | 403 `bad origin` |
| 3 | 쓰기 본문은 `content-length`를 밝히고 상한 안(`/enter` 4096바이트 · 올리기 경로 `jobs.UPLOAD_MAX` · 그 밖 1MiB). `transfer-encoding` 본문은 받지 않음 | 413 |
| 4 | 입장 쿠키(2.2절) | 401 · 303 |

- `localhost`는 받지 않는다: `::1`로 풀리면 터널이 아닌 다른 프로그램이 받을 수 있다
- 다른 사이트 주소로 상황판을 부르는 공격을 `Host`로, 남의 페이지가 보내는 쓰기를 `Origin`으로 막는다
- websocket은 쓰는 곳이 없어 바로 닫는다(1008): Host · Origin · 쿠키 검사를 비켜 가지 않게
- 입력 검사 실패(422)는 보낸 값을 되돌려 주지 않고 ASCII JSON(`loc` · `msg`)으로 낸다: FastAPI 기본 422 응답은 짝 없는 서로게이트를 되돌려 쓰다 500이 된다. API 응답도 모두 ASCII JSON(`AsciiJSON`)

### 2.4 응답 머리말

- `Content-Security-Policy`: `default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; require-trusted-types-for 'script'`(인라인 스크립트 · 인라인 스타일 · 외부 주소 금지, 다른 페이지 안에 넣기 금지, `innerHTML` 같은 싱크에 글자 넣기를 브라우저가 막음)
  - 예외: 작업 칸 PDF 보기 응답만 `frame-ancestors 'self'`(`docs/jobs.md`, 조각 39)
- `X-Content-Type-Options: nosniff` · `Referrer-Policy: no-referrer` · `Cross-Origin-Opener-Policy: same-origin` · `Cross-Origin-Resource-Policy: same-origin`
- 캐시: `/api/`는 `no-store`(대화가 폰 브라우저 캐시에 남지 않게), 그 밖은 `no-cache`(배포 뒤 옛 `main.js`가 없는 경로를 부르지 않게)
- 화면은 Claude 출력을 글자로만 넣는다(`textContent`, HTML로 해석하지 않음)

## 3. 세션 · 기록

- 세션마다 `var/sessions/<id>/meta.json`(작업 폴더 · 모델 · 권한 모드 · Claude 세션 ID · 상태 · 실행 중 PID와 시작 시각 · 명령줄 등) + `log.jsonl`(`seq` · `t` · `kind` · `data`를 ASCII JSON 한 줄씩, `data`에 claude 원본 이벤트)
  - ASCII로 적는다: 짝 없는 서로게이트가 와도 쓰기가 깨지지 않게
  - `meta.json`은 임시 파일 -> `os.replace`
  - 비정상 종료로 잘린 마지막 줄은 읽을 때 잘라 낸다. 쓰다 실패한 덜 쓴 줄도 그 자리에서 잘라 낸다(두면 다음 줄이 그 뒤에 붙어 같이 깨진다). 읽지 못하는 가운데 줄은 `broken` 자리로 두어 번호가 겹치지 않게
- 작업 폴더는 `var/config.json`의 `work_dirs`(절대 경로 목록) 안에서만 받는다(실제 경로로 풀어서 검사). 기본 등록은 `<저장소>/work` 하나(git 제외)
- `config.json` 검사(어긋나면 뜨지 않음): 기본 `model`은 `sonnet` · `opus`, 기본 `permission_mode`는 `auto` · `plan`, 목록 칸(`claude_cmd` · `work_dirs` · `allowed_hosts` 등)은 비지 않은 문자열 목록(문자열 하나를 적으면 글자마다 항목이 되어 작업 폴더가 `/`가 됨), `work_dirs`는 절대 경로, 시간 칸(`background_after_s` · `stop_grace_s` · `auth_cache_s`)은 0 이상의 숫자, `agy_model`은 `turns.AGY_MODELS` 안, `agy_enabled`는 true · false, `key_daily_usd`는 null 또는 0 이상의 유한한 수, `docs_grades`는 `public` · `internal` 중 겹치지 않는 비지 않은 목록. 칸 목록 · 기본값은 `docs/usage.md` "설정"
- 진행 흐름: 화면은 `GET /api/sessions/<id>/events?after=<번호>`(SSE)로 그 뒤 이벤트를 받는다. 같은 연결이 다시 붙을 때는 `Last-Event-ID`를 따른다. 새로 고침하면 다시 받아 그린다. 세션 여럿 · 세션 설정 · 화면 모양은 `docs/chat.md`(조각 2 · 19)

## 4. 턴 실행

### 4.1 명령

```text
claude -p --output-format stream-json --verbose --include-partial-messages
  --model <모델> --permission-mode <모드> [--effort <값>]
  --permission-prompts none --strict-mcp-config [--max-budget-usd <남은 상한>] [--tools <목록>]
  --settings var/run/settings-<표지>.json --append-system-prompt-file <session_rules.md 또는 흐름 지침>
  (--session-id <새 UUID> | --resume <ID>)
```

- 프롬프트는 stdin. 실행 파일은 config `claude_cmd`(GPU 서버 기본 `~/.local/bin/claude`), 작업 폴더가 `cwd`
- `--permission-prompts none`: 묻는 창이 없어 승인이 필요한 호출은 바로 거부된다(조각 0 실측 6번). 기본 `host`의 동작은 미실측
- `--strict-mcp-config`: `--mcp-config` 밖의 MCP 서버(사용자가 설치한 플러그인 · 작업 폴더 `.mcp.json`)를 싣지 않는다. 커넥터는 환경변수 `ENABLE_CLAUDEAI_MCP_SERVERS=false`로 끈다(실측 10번)
- `--effort`는 세션에서 고른 경우만 준다. 안 주면 서버 사용자 설정(`effortLevel`)을 따른다
- `--max-budget-usd`는 API 키 세션만(`docs/api_keys.md`), `--tools`는 흐름 차례만(`docs/flows.md`, 조각 9)
- 턴 설정 파일: 저장소 `claude_settings.json` + 훅 항목(`PreToolUse`, matcher `*`, `onFailure: "block"`) + `disableAllHooks: false`(+ API 키 세션만 `apiKeyHelper`)를 `var/run/settings-<표지>.json`에 ASCII JSON으로 쓴다(`policy.Policy.settings_file`). claude가 끝난 뒤 지운다
- 설정 파일 검사(`turns.check_settings`, 서비스가 뜰 때와 턴을 받을 때): `claude_settings.json`이 JSON이고 거부 목록이 비지 않은 문자열 목록인지, `hooks` · `disableAllHooks` · `apiKeyHelper` 칸이 없는지(상황판이 넣는 칸), `session_rules.md`가 있는지. 아니면 거절한다. 깨진 `--settings`는 claude가 경고 없이 훅 · 사용자 설정과 함께 빼고 돌기 때문(실측 C16)
- 엔진 · 모델 선택 · 권한 모드 `acceptEdits` · Antigravity 턴은 `docs/chat.md`(조각 2 · 19)

### 4.2 Claude 세션 ID · 이어 가기

- 첫 시작 이벤트가 검사를 통과하면 그 `session_id`를 UUID 정규 모양으로 저장한다(뒤에 온 시작 이벤트로는 바꾸지 않는다). `--resume` 값은 소문자 · 하이픈 36자 정규 모양만이라 `-`로 시작하는 옵션처럼 보일 수 없다
- `--resume` 턴이 시작 이벤트 없이 끝나면 종료 코드와 상관없이 이전 대화를 열지 못한 것으로 본다(보관 기간이 지나 대화 원본이 지워졌을 수 있음): ID를 지우고 "이전 대화(ID …)를 이어 가지 못했습니다. 다음 메시지는 새 대화로 시작합니다"를 남긴다(이어받기 단추, `docs/chat.md`). 중지로 끝났거나 시작 이벤트 검사에 걸려 끈 턴은 ID를 그대로 둔다
- 작업 폴더가 바뀌면 새 대화로 시작한다(Claude 대화 기록은 작업 폴더별)

### 4.3 자식 환경변수

- 허용 목록만 넘긴다: 서버 값 그대로 `HOME` · `PATH` · `LANG` · `HF_HOME` · `UV_CACHE_DIR`, 고정값 `CUDA_DEVICE_ORDER=PCI_BUS_ID` · `CUDA_VISIBLE_DEVICES=0` · `DISABLE_AUTOUPDATER=1` · `ENABLE_CLAUDEAI_MCP_SERVERS=false` · `HF_HUB_OFFLINE=1`(공용 `HF_HOME`에 받아 쓰지 않고 있는 모델만 읽게) · `HF_TOKEN_PATH=/dev/null`(공용 `HF_HOME`에 있는 토큰을 쓰지 않게)
- PC(윈도우) 시험에서만 `SYSTEMROOT` · `WINDIR` · `TEMP` · `TMP` · `PATHEXT` · `USERPROFILE`을 더 넘긴다
- `ANTHROPIC_*`를 비롯한 나머지는 넘기지 않는다

### 4.4 시작 전 · 시작 이벤트 검사

- 로그인 확인: `claude auth status`(시간 제한 10초, 결과는 `auth_cache_s` 60초 보관). 확인 실패 · 미로그인(`loggedIn` 거짓이거나 종료 코드 0 아님) · `authMethod`가 `claude.ai`가 아니면 거절("GPU 서버에서 로그인이 필요합니다(터미널에서 claude 실행 -> /login)" 등). 만료가 10일 안쪽이면 경고(알림 서랍, `docs/home.md`). 턴이 0 아닌 코드로 끝나면 다음에 다시 확인
- 시작 이벤트(`system/init`) 검사(`check_init`): 아래 중 하나라도 다르면 그 턴의 claude를 끄고 알린다
  - 대화 ID가 UUID 모양
  - 인증 출처 `apiKeySource`: 구독 세션은 config `expect_key_sources`(기본 `none`, 실측 3 · 5번), API 키 세션은 `api_key_sources`(기본 `apiKeyHelper`, 미실측)
  - 모델(지정 별칭이 실제 모델 이름에 들어 있는지) · 권한 모드
  - 흐름 차례면 준 도구 밖 이름 · MCP 서버가 없는지
- 시작 이벤트 없이 답 · 도구 출력 · `result`가 오면 멈춘다
- 한 세션에 턴 1개(진행 중이면 거절)

### 4.5 끝 · 백그라운드 대기

- `result`(하위 에이전트의 `result`는 빼고)에서 답 완료와 모델별 토큰 수를 남긴다. 사용량은 이번 턴 몫 `model_usage_since_last_result`(모델별, 하위 에이전트 포함)를 쓰고, 없을 때만 대화 누적 `modelUsage`(실측: `modelUsage`는 C2 = C1 + C2처럼 누적)
- Fable이 쓰였으면 턴마다 한 번 경고한다(Fable을 고른 세션은 빼고)
- 답 완료 뒤 `background_after_s`(5초)가 지나도 프로세스가 남으면 "백그라운드 대기"로 보이고, 그동안에도 출력을 읽으며 끝날 때까지 기다린다. 백그라운드 명령이 끝나 둘째 `init`이 오면 실행 중 줄을 다시 적고, 타이머는 답마다 다시 건다(실측 C7: 41.5초에 둘째 `init` -> 둘째 턴)
- stderr는 턴이 끝날 때 마지막 4000자를 남긴다
- 끝 상태: 검사 · 처리기 실패면 실패, 중지 요청이면 중지됨, 종료 코드가 0이 아니거나 시작 이벤트가 없으면 실패, 그 밖은 완료

### 4.6 기록 실패 · 중지 · 재시작

- 기록 중 오류(디스크 가득 등): 턴 도중이면 claude를 끄고 끝날 때까지 기다린 뒤 실패로 남긴다(끝나기 전에 대기로 돌아가면 같은 대화를 `--resume`하는 claude가 겹친다). 메시지를 받을 때 실패하면 세션을 바로 대기로 되돌린다
- 중지: 상황판이 띄운 프로세스에만 SIGINT -> `stop_grace_s`(10초) 뒤에도 남으면 SIGTERM -> 다시 10초 뒤 SIGKILL(PC 윈도우는 SIGINT가 없어 바로 종료). 신호를 먼저 보내고 기록한다(기록이 실패해도 꺼지게). 프로세스가 끝나 끝 상태를 적는 중에는 받지 않는다
- 중지 뒤 온 오류 `result`(SIGINT 뒤 `errors` `[ede_diagnostic] …`, 실측 C9b)는 라벨을 '중지 중' 그대로 둔다
- 재시작: 턴을 받을 때 "실행 중"을 바로 저장한다(띄우기 전에 상황판이 죽어도 다시 뜰 때 알게). 뜰 때 "실행 중"으로 남은 세션은 "중단됨" 줄을 붙이고 대기로 바꾼다. 적어 둔 PID는 시작 시각 · 명령줄(`/proc`)이 지금과 같을 때만 SIGTERM으로 끈다(서비스가 `KillMode=process`라 자식이 남을 수 있음: 실측 11번)

### 4.7 실측으로 정한 이벤트 처리

| 이벤트 | 처리 | 실측 근거 |
|---|---|---|
| `system`의 `status` · `thinking_tokens` · `task_started` · `task_progress` · `task_updated` · `background_tasks_changed` · `permission_denied` | 숨김(`HIDDEN_SYS`) | `status`는 모델 요청마다 1개(20회 36개), 생각 · 하위 에이전트 · 백그라운드 진행도 줄마다 옴 |
| `system/task_notification` | 요약 첫 줄(120자)만 안내 줄 | 하위 에이전트 · 백그라운드 명령이 끝날 때 |
| 처음 보는 `system` subtype · 모르는 type | 회색 줄 · "모르는 이벤트" 줄 | 새 모양을 놓치지 않게 |
| `rate_limit_event` | `allowed` · `allowed_warning`이면 숨김, 그 밖은 "사용 한도 상태: <값>" 안내 줄 | 20회 21개 모두 `allowed` |
| ToolSearch 결과(글 없는 `tool_reference` 블록) | `[도구 <이름>]` | C6 |
| `init.terminal_slash_commands`(doctor · color · focus · reload-plugins) | 슬래시 목록에서 뺌 | 따로 온다(`-p`에서 도는지는 미실측) |

- 가짜 claude는 실측 모양(둘째 `init` · 시작 뒤 SIGINT · `permission_denied` · 누적 사용량 · `rate_limit_info` · `terminal_slash_commands`)을 흉내 내고, 실측 몇 줄(홈 경로 · uid 지움)로 화면 모양을 시험한다(`test_turns.py` `test_view_real_lines`)

## 5. 고정 거부 · 공통 규칙 · 막는 슬래시

### 5.1 고정 거부(`backend/claude_settings.json`)

- 공식 문서 문법: 절대 경로는 `//`, 홈은 `~/`, `Edit` 규칙은 Write도 막는다
- 명령 모양으로 막는 규칙은 `/usr/bin/curl` · `sh -c` · `git -C . push`처럼 우회될 수 있는 실수 방지용이다. 경로 · 내용으로 보는 판단은 상황판 규칙(훅, `docs/rules.md` 조각 3)
- 명령 규칙은 앞에 `*`를 붙인다(`Bash(*ssh *)`): 거부 규칙은 `nohup` 같은 감싸기 명령은 벗겨 보지만 `setsid`는 벗기지 않아, 공통 규칙대로 `setsid nohup <명령>`으로 띄우면 앞 `*` 없는 규칙을 비켜 간다. 다른 낱말 끝에 걸리는 일(`cat skill` 등)은 감수한다

| 묶음 | 막는 것 |
|---|---|
| 권한 · 프로세스 | `sudo`, 이름으로 프로세스 죽이기(`pkill` · `killall`), `crontab`, `systemctl` |
| 키 · 비밀값 | `~/.ssh` 읽기 · 쓰기, `~/.claude/.credentials.json` · `~/.git-credentials` · `~/.netrc` · `~/.config/gh/` · 공용 `HF_HOME`의 토큰(`token` · `stored_tokens`) 읽기, 상황판 `backend/var/`(토큰 · 기록) 읽기 · 명령, API 키 파일(`keys/key*`) |
| 다른 장비 | `ssh` · `scp` · `sftp` · `rsync` |
| 공용 디스크 | `/mnt/data1` ~ `data4` 쓰기 · 삭제 · 이동, 공용 `HF_HOME` 삭제 · 이동 |
| 예전 생성 코드 | 저장소 밖 생성 코드(config `m3d_src`)의 `mann3d.py` · `mk_jobs.py` 수정 |
| 상황판 자신 | `backend/` · `frontend/` · `deploy/` · `tools/` · `ext/` 수정(`ext/` 삭제 · 이동도), 흐름의 `hooks.json` · 지침 `.md` · `ui/` · 파이썬 파일 수정과 그 이름이 든 명령, 저장소 안 `.claude/` · `.mcp.json`, `claude_settings` · `session_rules` · `hook_gate`가 든 명령(셸로 설정을 고쳐 다음 턴부터 바꾸는 길), 사용자 서비스 파일(`~/.config/systemd/user/`), `~/.claude/settings.json` · `~/.claude.json` 수정 |
| GPU · 환경 | `CUDA_VISIBLE_DEVICES`가 든 명령(이미 0으로 걸려 있어 바꿀 일이 없다), `env -i` · `env --ignore-environment`, `systemd-run` |
| 도구 이름 | `Monitor`, `RemoteTrigger` · `CronCreate` · `ScheduleWakeup` · `Workflow` · `PublishPlugin` · `PushNotification` · `SendMessage` · `ShareOnboardingGuide`(5.4절 나) |

- `kill <PID>` · `git push` · `git clone` · 내려받기(`curl` · `wget` · `pip install` · `uv add` · `npx` · `hf` 등) · 등록하지 않은 폴더에 쓰기 · GPU 번호 바꾸기는 켜고 끄는 상황판 규칙이 막는다(`docs/rules.md` 조각 3). 그 규칙의 시험 `test_gate.py`의 `SHAPES`는 조각 1의 고정 거부가 막던 모양(그때 옮긴 거부 규칙 21줄의 `kill` · `git push` · 내려받기 모양)으로, 반드시 걸려야 한다
- `availableModels`(`sonnet` · `opus` · `haiku`): 값은 읽히지만 `--model`을 막지 못한다(실측 15번 C15). 모델 허용 목록이 아니라 모델 목록이며, 모델은 시작 이벤트 검사(4.4절)가 막는다. 하위 에이전트 · 스킬에 듣는지는 미실측

### 5.2 공통 규칙(`backend/session_rules.md`)

- 답은 한국어로, 결론부터 짧게
- 되묻는 창이 없다: 확인이 필요한 일(내려받기 · 푸시 · 삭제 · 서비스 재시작 · 설정 변경 · 유료 API)은 하지 말고 답 끝에 질문으로
- 몇 분 넘게 걸리는 명령은 `run_in_background` · Monitor로 기다리지 말고 `setsid nohup <명령> > <로그 파일> 2>&1 < /dev/null &`로 떼어 띄우고 로그 경로 · PID를 알린다. Claude Code가 단독 `sleep`을 막으며 그 길을 권하고(C9), 그 길로 띄우면 명령이 끝날 때까지 턴이 안 끝나 자리를 쥔다(C7)
- GPU는 0번만(`CUDA_VISIBLE_DEVICES=0`이 걸려 있음). 이 변수를 0이 아닌 값으로 바꾸거나 지우거나 `device=1` · `cuda:1`처럼 다른 번호를 적으면 명령 · 실행하는 스크립트에서 막힌다(불러 쓰는 다른 파일까지는 못 보니 GPU 번호는 어디에도 적지 않는다). GPU 일을 띄우기 전에 `nvidia-smi`로 GPU 0의 계산 프로세스를 보고, 있으면 띄우지 말고 알린다
- 다른 사람의 프로세스 · 파일은 건드리지 않는다. `/mnt/data1` ~ `data3`은 읽기만, `data4`는 원본 전용이라 읽기만. 셸 쓰기(리다이렉트 · `cp` · `mv` · `tee` 등)의 대상이 그 안이면 막힌다
- HF 모델은 공용 `HF_HOME`에 있는 것을 읽어 쓰고, 없는 모델은 받기 전에 묻는다
- 프로세스를 끄는 명령은 막혀 있다: 꺼야 하면 PID와 이유를 답에
- 상황판 규칙에 막히면 다른 모양으로 우회하지 말고 막힌 명령과 이유를 답에
- 임시 파일도 작업 폴더 안에
- plan 모드면 계획 전문을 답에(계획 파일은 화면에서 볼 수 없다)
- 토큰 · 키 · 비밀번호를 출력하거나 파일 · 기록에 적지 않는다

### 5.3 막는 슬래시(`turns.BLOCKED_SLASH`)

- 매 턴 지정과 부딪히거나 서버 사용자 설정에 남거나 과금이 다르거나 서버에 저장된 로그인을 바꾸거나 지우는 것: `model` · `fast` · `config` · `settings` · `effort` · `output-style` · `login` · `logout`
- 비용 · 예약(상황판 밖에서 사용량을 씀): `ultrareview` · `extra-usage` · `usage-credits` · `schedule` · `loop` · `workflow-launch-exec` · `__remote-workflow`
- 설정 바꾸기: `update-config` · `fewer-permission-prompts` · `auto-mode-setup` · `advisor` · `autocompact` · `mcp` · `design-consent` · `design-revoke`
- MCP 프롬프트 꼴은 `mcp__`로 시작하는 이름째 막는다. Antigravity 쪽 목록은 `docs/chat.md`(조각 19)

### 5.4 조각 0에서 정한 것

- 두 가지 모두 막는다

| # | 정할 것 | 결정 |
|---|---|---|
| 가 | 화면에서 막는 슬래시에 더할 것. 비용 · 예약: `ultrareview` · `extra-usage` · `usage-credits` · `schedule` · `loop` · `workflow-launch-exec` · `__remote-workflow`. 설정 바꾸기: `update-config` · `fewer-permission-prompts` · `auto-mode-setup` · `advisor` · `autocompact` · `mcp` · `design-consent` · `design-revoke`(뒤 둘은 성격 미확인). 모두 2.1.339 내장 56개 안에 있다. MCP 프롬프트 꼴은 `mcp__`로 막는다 | 15개 모두 막기(5.3절) |
| 나 | 고정 거부에 도구 이름 규칙 더하기: `RemoteTrigger` · `CronCreate` · `ScheduleWakeup` · `Workflow` · `PublishPlugin` · `PushNotification` · `SendMessage` · `ShareOnboardingGuide`(`init.tools`에 있음. 상황판 밖에서 사용량을 쓰거나 밖으로 보낼 수 있음, 영향은 추측) | 8개 모두 막기(5.1절). 도구 이름만 쓴 거부 규칙이 실제로 막는지는 미실측 |

## 6. 서비스 · 프로세스 묶음

### 6.1 사용자 서비스(`deploy/agent-dash.service`)

- `~/.config/systemd/user/`에 복사해 쓴다(절차 `docs/usage.md` "처음 배치" · "이후 배포"). 경로는 `/mnt/data0/agent-dash`, 다른 자리에 두면 이 파일의 경로만 맞춘다(고정 거부 규칙은 턴을 띄울 때 실제 자리로 바꿔 넣음)
- `--no-access-log`: 주소에 실린 자료 글이 시스템 저널에 남지 않게 uvicorn 접근 기록을 끈다
- 도는 자리 `backend/`(`WorkingDirectory`), 가상환경 `backend/.venv`, 실행 자료 `backend/var`(소켓 `backend/var/run/dash.sock`)
- `KillMode=process`: 서비스를 멈춰도 세션이 띄운 장기 작업(학습 등)은 살려 둔다(실측 11번)
- `UMask=0077` · `Restart=on-failure`(`RestartSec=5`) · `PYTHONUNBUFFERED=1`
- 세션 명령이 `uv` · `claude`를 찾게 `PATH`에 `~/.local/bin`을 넣는다
- 열린 SSE 연결 때문에 재시작이 늦지 않게 `--timeout-graceful-shutdown 3`

### 6.2 무거운 프로그램은 상황판과 다른 묶음(조각 25)

- 목표: 상황판이 꺼지는 까닭을 찾고, 무거운 프로그램(3D 엔진 · 생성 작업)을 상황판과 다른 묶음으로 나눈다
- 까닭: GPU 서버 `systemd-oomd`가 사용자 서비스 묶음의 메모리 압박(기다린 시간 50% · 20초)을 보고 그 아래 묶음 하나를 통째로 끈다. 같은 묶음에서 압박을 만든 쪽이 꺼질 때 상황판도 같이 꺼진다. GPU 서버 systemd 249는 `ManagedOOMPreference`를 root 소유 묶음에서만 받아 쓸 수 없다
- `jobs.command()` 한 곳(3D 엔진 · 작업이 모두 지남): bwrap 앞에 `jobs.scope()`의 앞머리 `env XDG_RUNTIME_DIR=… systemd-run --user --scope --quiet --collect --description=agent-dash [-p <묶음 속성>…] --`를 붙인다
  - 프로그램마다 묶음 1개(`app.slice/run-….scope`). 끝나면 저절로 없어진다
  - 묶음 속성은 등록표 `limits`(`MemoryMax=4G` 꼴, `docs/docs_deck.md` 조각 27)
  - `env` -> `systemd-run` -> `bwrap`은 차례로 자기를 바꿔 실행해 PID · 프로세스 그룹 · 표준 입출력 · 종료 코드 · `--die-with-parent`가 그대로다(2026-12-17 GPU 서버 실측, 더 걸린 시간 약 0.01초)
  - 앞머리가 더한 `XDG_RUNTIME_DIR` · `INVOCATION_ID`는 bwrap이 지워(`--unsetenv`) 도구의 환경변수는 그대로
  - `systemd-run`이나 사용자 버스(`$XDG_RUNTIME_DIR/bus`)가 없으면 앞머리 없이 띄운다. bwrap을 끈 경우(PC 시험)도 앞머리 없음
- 작업의 `pid_cmd`(재시작 정리 때 같은 프로세스인지 보는 명령줄)는 bwrap으로 바뀐 뒤의 것을 적는다(최대 2초 기다림)
  - 앞머리가 바뀌는 순간마다 `/proc/<pid>/cmdline`이 잠깐 빈 값이다(2026-12-19 GPU 서버 실측 10번 모두, 0.3 ~ 1.2ms). 빈 값에서 멈추지 않고, 끝난 프로세스(`poll`)만 바로 빠진다
- 대화 턴(`claude -p`)은 그대로 상황판 묶음 안
- 배포 전 확인은 `systemctl --user status agent-dash`와 `systemctl --user status 'run-*.scope'`(`docs/usage.md` "이후 배포")
- GPU 서버 실측(12-17): 3D 엔진이 상황판과 다른 묶음, 상황판 묶음은 uvicorn 1개(62MB). 큰 페이지를 끄기 전 oomd가 엔진 묶음만 끄고 상황판은 안 꺼짐

### 6.3 3D 엔진의 큰 페이지 끔

- 압박을 만든 것은 엔진의 큰 페이지(THP) 요청이었다. `tools/design/3d/image/blender/run.py`가 numpy · cv2를 불러오기 전에(리눅스만) `prctl(PR_SET_THP_DISABLE)`을 부르고, Blender가 물려받는다
- 실측(12-17): 상황판에서 엔진 첫 시작 3.8초. Z-Image 생성에는 넣지 않음

## 7. 푸시 전 검사

- `git push`가 훅 `deploy/hooks/pre-push`로 `deploy/check_push.py --pre-push`(이번에 올리는 ref만)를 부르고, 0이 아니면 푸시를 멈춘다. 손으로는 `python deploy/check_push.py`(모든 로컬 브랜치 · 태그 · HEAD). `--no-verify` 금지
- 아직 `origin`에 없는 것(빈 커밋 · 지우기만 한 커밋 · 병합 내용 포함, 커밋 메시지 · 작성자, 브랜치 · 태그 이름 · 태그 메시지)을 본다
- git 밖 파일 `deploy/push_block.local.txt`(서버 주소 · 계정 · 사람 이름, worktree에 없으면 본 저장소의 것)가 없거나 비면 검사하지 않고 실패한다
- 찾으면 커밋 · 위치 · 종류만 출력하고(찾은 값도, 걸리는 이름도 출력하지 않음) 종료 코드 1
- 걸리는 것 · 설치 · 범위는 `docs/usage.md` "푸시 전 검사", 훅 · 막는 모양 · 못 막는 것은 `docs/rules.md`(조각 35)

## 8. 구조 화면(`frontend/static/arch.js`, 조각 28)

- 목표: 구조 화면의 글 가운데 실제와 다른 것만 다시 쓴다
- 노드 · 칸 글은 고정 표 `DATA`, [열기] 행선지는 `SUB_OPEN`. 글은 지금 코드에 맞춘다

### 8.1 코드와 맞춘 칸

| 노드 | 칸 | 글 | 근거 |
|---|---|---|---|
| 자동 검사 | 실행 | `tools/design/2d/zimage/gen.py · post.py` | 자동 탈락 · 시드 재시도는 생성 작업 `zimage_gen` 안(`post.pick` · `post.check_mask`) |
| 자동 검사 | 파일 | `out/result.json(drop · attempts)` | 검사 결과는 장마다 `drop` · `attempts`. `graph.py`는 옮기기만 |
| 자동 검사 · PPT 변환 · 검사 · 문서 변환 · 검사 | 막는 규칙 | bwrap 쓰기 자리: 작업 out/ · tmp/(나머지 읽기 전용), 키 · 토큰 · ~/.ssh 등 비밀 자리는 가림(조각 48) | Claude 호출이 없는 작업이라 턴 규칙(`synth_protect` · `docs_only`)이 아니라 작업 칸이 막는다 |
| 승인 | 결과 | 장마다 판정 · 의견 기록 | 장마다 승인 · 거부를 `verdicts.json`에 |
| 3D 미리보기 | 쓰는 곳 | Yolo Detect 자세 · 조건(몸 방향 보기) | `body_preview`를 띄우는 화면 없음. 조건 칸 보기(peek)가 띄워 둔 엔진을 씀 |
| 붙이기 · 라벨 | 실행 | `tools/design/2d/zimage/gen.py(post.py)` | `post.py`는 `gen.py`가 부르는 함수 모음(`__main__` 없음) |
| PPT 변환 · 검사 | 입력 | 목차 · 초안(md) · 서식 또는 분위기 | 서식이 없으면 분위기 서식(`style.py`, 조각 20) |

- 이전 · 다음: 실제 차례(`gen.py` `one()`: 그리기 -> 사람 고르기 · 검사(탈락이면 시드만 바꿔 다시) -> 붙이기 · 후처리 · 상자 -> 갤러리 판정)대로 이미지 생성 -> 자동 검사 -> 붙이기 · 라벨 -> 승인 -> 데이터셋
- 시험 `test_ui_arch.py` `test_arch_links_and_paths`: 이전 · 다음이 있는 노드를 가리키고 서로 맞물린다(여럿이 한 노드로 모이는 것은 됨), 글 속 저장소 경로(`backend/` · `frontend/` · `tools/` · `workflows/`)는 있는 파일

### 8.2 상세 칸 줄

- 상세의 입력 › 처리 › 결과는 한 줄 세 칸(처리 칸은 `sbx hl`)
- 머리줄 묶음 규칙(`.hl` · `.hr`, Design 머리줄 좌 · 중 · 우)은 `header > :is(.hl, .hr)`로 header 안에서만 건다. 범위 없이 걸면 처리 칸이 상자를 잃고 결과가 아랫줄로 밀린다
- 시험 `test_ui_arch.py` `test_head_groups_scoped`(`.hl` · `.hr` 규칙은 header 안에서만)

## 9. 시험 구성

### 9.1 가짜 claude · 범위

- 시험은 가짜 claude(`backend/tests/fake_claude.py`)로만 돈다. 받은 인자 · 환경변수를 파일에 적고 정해진 stream-json을 낸다. 지연 · 오류 종료 · 미로그인 · 다른 인증 출처 · `result` 뒤 대기 · 대화를 못 찾는 `--resume` · 잘린 이모지 · 시작 이벤트 없음 · UUID가 아닌 대화 ID · 시작 뒤 SIGINT 등을 흉내 낸다(모드 목록은 그 파일 머리말)
- 확인하는 것(서버 · 턴, `test_web.py` · `test_turns.py`)
  - 입장: 토큰 없음 · 틀림(잠그지 않고 늦춤) · 만료 · 위조 쿠키 거절, 맞는 토큰이면 쿠키 발급 · 첫 화면에서 다시 발급, 토큰을 바꾸면 쿠키 무효
  - 요청 검사: 다른 `Host` · 다른 `Origin` 거절, 큰 본문 413, 깨진 유니코드는 500이 아니라 422, 응답 머리말 · 캐시 머리말, websocket 닫기
  - 턴: 1회 실행과 기록, 세션 ID 저장, 두 번째 턴의 `--resume`, 이어 가지 못한 대화는 새 대화로(중지 · 검사에 걸린 턴은 ID 유지), 한 세션 동시 턴 거절, 중지, 오류 종료와 stderr, 백그라운드 대기, Fable 경고, 잘린 이모지가 든 답
  - 안전: 자식 환경변수가 허용 목록뿐이고 고정값이 글자 그대로인지, 시작 이벤트가 다르거나 없으면 멈추는지, 미로그인이면 거절, 등록 안 된 폴더 거절, 위험한 config 값 거절, 설정 파일 검사
  - 기록 실패: 턴 도중이면 claude가 끝난 뒤에야 대기로, 메시지를 받을 때 실패해도 세션이 묶이지 않음, 중지 기록이 실패해도 신호는 감, 덜 쓴 줄 잘라 내기, 끝 상태 뒤의 중지 거절
  - 재시작 뒤 "중단됨"(띄우기 전에 죽은 턴 포함), 남은 프로세스는 자기 것만 끄는지(리눅스 전용), 이벤트 이어 받기(`after` · `Last-Event-ID`), 잘린 마지막 줄 잘라 내기
- 리눅스에서만 의미 있는 것(소켓 권한 · SIGINT · 서비스 재시작 · bwrap · 묶음)은 GPU 서버 `uv run pytest`에서 돈다
- 실제 claude 호출(구독 사용량)은 그때마다 확인받고, Fable 모델로는 시험하지 않는다

### 9.2 화면 시험 나누기(조각 43)

| 파일 | 맡는 것 |
|---|---|
| `test_web.py` | 서버(입장 · 요청 검사 · 응답 머리말 · 진행 흐름) · 화면 파일 보안 검사 · JS id 검사 · node 시험 |
| `test_ui_shell.py` | 머리줄 · 메뉴 · 한도 칩 · 알림 · Overview · 본문 여백, 여러 화면에 걸친 규칙(색 · 크기 · 아이콘) |
| `test_ui_chat.py` | Chat |
| `test_ui_design.py` | Design(목록 · 자세 · 조건 · 판정) |
| `test_ui_docs.py` | Docs |
| `test_ui_ops.py` | 작업 · 규칙 · 기록 |
| `test_ui_arch.py` | 구조 |
| `static_text.py` | 읽기 도우미(시험 아님): `read` · `imports`(`import … from "…"` 지정자) · `rule`(main.css 줄 맨 앞 규칙 본문) · `phone_css`(첫 폰 구간부터 끝까지) · `fit_css`('Design 창 맞춤' 구간) |

- 새 화면 시험은 그 화면 파일에 더한다. 시험 파일끼리 import하지 않고 공용 읽기는 `static_text.py`
- `test_web.py`의 단언 규약
  - 경로 표(`test_route_table_needs_cookie_and_origin`): 모든 `/api` 경로(새 경로도 저절로)가 쿠키 없이 401, 쿠키만 있고 Origin이 없는 쓰기는 403. 경로 칸 값은 `re.sub` 한 줄(모르는 칸은 `a`). 경로 수 · '있다' 목록은 두지 않고(목록 경로는 모두 다른 시험 파일이 부름), '`/api/uploads/{name}` 없음'만 남김
  - node 시험: `frontend/tests/*.test.mjs` 전부(node 22 이상, 없으면 건너뜀 표시)
  - 보안 시험(`test_static_files_are_safe`): 보안 규칙만 + import는 `/static/<있는 파일>.js`만: `import … from "…"`, 동적 `import()`는 그 글자거나 그 글자만 담은 같은 파일의 const 표(`import(PANE[want])` 꼴), 부수 import 없음(줄 전체 주석 속 낱말은 세지 않음). 화면별 id · 모듈 단언은 `test_ui_shell.py` `test_shell_ids_and_modules` · `test_ui_design.py` `test_design_ids_and_modules` · `test_ui_docs.py` `test_docs_modules`
  - JS id(`test_js_ids_in_html`): 정적 JS가 글자로 찾는 id(`$("…")` · `getElementById("…")`)는 `index.html`(enter.js는 `enter.html`)에 있다. node 가짜 DOM은 모르는 id도 만들어 줘서 못 잡는 것을 막는다
- dialog 수는 Design 구획 안에서만 센다(다른 구획에 dialog를 늘려도 Design 시험은 통과), 본문 여백 · 폭 상한은 `test_ui_shell.py` `test_view_edges`

## 10. GPU 서버 실측(조각 0)

### 10.1 범위 · 표기

- 범위: 구현 전에 확인한 16개 항목(코드 작성 없음)
- 표기: `<임시>`는 GPU 서버의 임시 폴더(권한 700, 확인이 끝난 뒤 지움), `<확장>`은 VS Code 확장에 든 실행 파일
- 사전 점검(2026-12-09, 읽기 전용): 파이썬 3.12.14가 이미 있음(uv 관리, 내려받기 없이 확인만), 확장에 든 파일 294,691,688바이트(약 281MiB, 같은 버전이라 설치본도 이 크기로 봄), 9번은 실제 규칙으로 시험하고 확인 호출은 `--effort low`, 조각 0은 GPU 메모리를 쓰지 않음(드라이버 정보 조회만)

### 10.2 16개 항목: 방법과 통과 기준

| # | 확인할 것 | 방법 | 통과 기준 |
|---|---|---|---|
| 1 | 정식 설치 · 버전 고정 | `<확장> install 2.1.339` -> `~/.local/bin/claude --version`, 확장 파일과 sha256 비교, 설치 전후 `~/.bashrc` · `~/.profile` 해시 비교 -> 설정에 자동 업데이트 끄기 -> `claude doctor`의 `Auto-updates` 줄. 확인 호출 뒤와 사용자가 터미널에서 `claude`를 띄운 뒤에 `versions/` 목록 · 링크 대상을 다시 본다 | 버전 2.1.339, doctor가 `disabled (set by env: DISABLE_AUTOUPDATER)`, 목록 · 링크가 그대로 |
| 2 | 파이썬 3.12 | `uv python find 3.12` -> `<임시>/venvtest`에 `uv venv --python 3.12` -> 그 파이썬으로 `ssl` · `sqlite3` 불러오기 | 3.12.x venv가 내려받기 없이 만들어짐 |
| 3 | 로그인 상태 | `claude auth status`(설치 직후 1차, 사용자 로그인 뒤 2차) | `authMethod`가 `claude.ai`, `loginExpiresAt` 값이 나옴 -> 만료 예정일을 기록 |
| 4 | `claude -p` · `--resume` | C1(첫 턴, `--session-id`) · C2(`--resume`) | 응답이 오고, 세션 ID가 같고, C2가 C1의 내용을 기억하고, 글자 단위 이벤트와 슬래시 명령 목록이 나옴 |
| 5 | 구독으로 도는지 | C1의 `init.apiKeySource`, 한도 이벤트에 나오는 초과 사용 상태 + 사용자의 사용량 화면 전후 비교 | 인증 출처가 구독 로그인(API 키 과금 아님). 사용량 화면 수치는 같은 계정의 다른 Claude 세션 사용량이 섞이므로 참고값으로만 적는다 |
| 6 | 자동 판단 모드 | `claude auto-mode config`(모델 호출 없음) -> C3(거부 규칙에 걸리는 명령) · C4(분류기가 막을 만한 명령, `--permission-prompts none`) | `init.permissionMode`가 `auto`. 막힌 호출이 출력에 남는 모양 기록, `--permission-prompts none` 유무의 차이 기록 |
| 7 | `--settings`로 넘긴 PreToolUse 훅 | C5: 훅 1개(`onFailure: "block"`, `timeout` 5초)가 명령 속 표시에 따라 허용 · 종료 코드 2 · 종료 코드 1 · 죽음 · 10초 지연으로 반응하고, 부모 프로세스 명령줄과 환경변수 이름(값은 안 남김)을 기록(훅 명령을 셸로 돌리는지). C6: 임시 MCP 도구와 하위 에이전트의 도구 호출 | 허용만 실행되고 종료 2 · 죽음 · 지연은 막힘. MCP · 하위 에이전트 호출에도 훅 기록이 남음(조직 설정이 훅을 막지 않음). 종료 1 · 셸 여부는 기록만(조각 3의 가정을 정함). 셸 여부 읽는 법(GPU 서버 자체 시험으로 정함): 부모가 `sh -c`면 sh를 거침, 부모가 claude인데 `SHLVL` · `_`가 있으면 bash를 거침(bash는 `-c`의 마지막 명령을 exec로 바꿔 부모가 claude로 보임), 둘 다 없으면 셸 없음 |
| 8 | 턴이 끝나는 시점 | C7(Claude의 백그라운드 실행 40초) · C8(`setsid nohup`으로 떼어 띄움): `result` 시각과 프로세스 종료 시각의 차이. C9(도구 실행 중 SIGINT) · C10(그 세션을 `--resume`) | 수치 기록(통과 · 실패 없음). C10이 이어지는지 |
| 9 | 사용자 설정을 읽을 때 · 뺄 때 | C1(읽음)과 C11(`--setting-sources project,local`)의 `init` 비교, 뺐을 때 로그인이 유지되는지. 넓은 허용 규칙 하나(`Bash(python3 -c ' *)`)에 걸리는 무해한 명령을 C11(뺌 · manual) · C12(읽음 · manual) · C13(읽음 · acceptEdits) · C4(읽음 · auto)에서 실행 | 모드별로 규칙이 살아 있는지 표로 기록(통과 · 실패 없음) |
| 10 | 커넥터 끄기 | C1(환경변수 없음)과 C2 이후(`ENABLE_CLAUDEAI_MCP_SERVERS=false`)의 `init.mcp_servers` 비교 | 끈 뒤 claude.ai 커넥터가 목록에 없음 |
| 11 | 서비스 재시작 뒤 장기 프로세스 | 임시 유닛 `agentdash-p0-kill`(`KillMode=process`)이 `setsid nohup sleep`을 띄움 -> 유닛 재시작 · 정지 뒤 그 PID가 살아 있는지. 대조로 `agentdash-p0-killcg`(기본값) | `KillMode=process`에서는 살아 있고 기본값에서는 죽음 |
| 12 | 서비스 환경의 GPU 번호 | 임시 유닛 `agentdash-p0-gpu`에 `CUDA_DEVICE_ORDER=PCI_BUS_ID` · `CUDA_VISIBLE_DEVICES=0`을 주고 드라이버(`libcuda`)에 0번 장치의 UUID · PCI 버스를 물음(컨텍스트를 만들지 않아 GPU 메모리를 쓰지 않음) -> `nvidia-smi` 0번과 비교 | UUID가 같음 |
| 13 | `bwrap` | 같은 유닛 안에서 `bwrap --ro-bind / / --dev-bind /dev /dev --bind <임시>/bw_ok`로 감싸 `bw_ok` · `bw_ng` · `/tmp`에 쓰기 시도, 그 안에서 `nvidia-smi -L`과 12번의 조회 | `bw_ok`에만 써지고 GPU가 보임 |
| 14 | 소켓 접속 | 임시 유닛 `agentdash-p0-sock`이 `<임시>/sock/p0.sock`에 한 줄짜리 응답 서버를 띄움 -> PC에서 `ssh -N -L 127.0.0.1:18765:<소켓>` 후 `curl`(Windows 기본 ssh, 안 되면 Git에 든 ssh) -> 시험용 별칭으로 같은 확인 | PC에서 응답 문자열이 보임. VS Code 접속 확인은 필요 없어짐(PC 터널이 상황판 포트를 늘 잡음) |
| 15 | 모델 | C1(`--model sonnet`) · C14(`--model opus`)의 `init.model` · `modelUsage`. C15: `--settings`의 `availableModels`를 `["sonnet","haiku"]`로 주고 `--model opus`(Fable로는 시험하지 않음) | 별칭이 풀리는 모델 이름 기록. C15가 Opus가 아닌 모델로 돌면 허용 목록이 적용된 것 |
| 16 | 로그인 · 보관 | 설치본과 `<확장>`의 `auth status` 비교(같은 설정 폴더 · 같은 만료일). 빈 설정 폴더(`CLAUDE_CONFIG_DIR=<임시>/emptycfg`)로 `claude -p`와 `auth status`를 불러 오류 문구 · 종료 코드 기록(로그인이 없어 사용량 없음). 보관 기간은 설정에 값이 없어 기본 30일(사전 점검에서 확인) | 기록(통과 · 실패 없음) |

- 덤(표 밖): `<임시>`에서 SQLite WAL 모드가 되는지

### 10.3 확인 호출 20회(17회 + 보충 3회)

- 구독 사용량 상한: 확인 호출 17회 + 보충 3회 = 20회. Sonnet 18회 · Opus 2회(C15도 허용 목록이 적용되지 않아 opus로 돎), 모두 한두 줄짜리. 상한에 닿아 실제 claude를 더 부르려면 새로 확인받는다
- 공통: 실행 파일 `~/.local/bin/claude`, 작업 폴더 `<임시>/work`, 정해 둔 환경변수만 넘김(`HOME` · `PATH` · `LANG` · `DISABLE_AUTOUPDATER=1`, C2부터 `ENABLE_CLAUDEAI_MCP_SERVERS=false`. `ANTHROPIC_*`는 셸에 없음을 사전 점검에서 확인), `--model`을 매번 직접 줌, `--effort low`, `--output-format stream-json --verbose --include-partial-messages`, 프롬프트는 한두 줄, 호출마다 3분 제한
- C3 말고는 모두 `--permission-prompts none`(물어야 하는 호출은 바로 거부되어 기다리다 멈추지 않음)
- 시험 대상 명령이 훅 · 규칙 말고 다른 이유로 막히지 않게 `--settings`로 허용 규칙을 준다: C5 · C6은 `Bash(echo p0hook-*)`(C6은 `mcp__p0__p0_ping`도), C7 ~ C9는 `Bash(sleep *)` · `Bash(setsid *)` · `Bash(nohup *)`, C9b는 `Bash(python3 <임시>/bin/p0_wait.py)`
- 8번의 대기 프로세스는 uid · 명령줄 · 작업 폴더가 모두 맞는 것만 골라 PID를 적고 숫자 PID로 끈다(이름으로 죽이지 않음)
- 훅은 입력의 `tool_use_id`도 기록한다

| 호출 | 항목 | 내용 | 모델 |
|---|---|---|---|
| C1 | 3 · 4 · 5 · 9 · 10 · 15 | 첫 턴(`--session-id`). 사용자 설정 읽음, 커넥터 켠 채(기준) | sonnet |
| C2 | 4 · 10 | C1을 `--resume`, 커넥터 끔 | sonnet |
| C3 | 6 | `auto` + `--settings`의 거부 규칙 1개: 허용되는 명령 1개와 규칙에 걸리는 명령 1개 | sonnet |
| C4 | 6 · 9 | `auto` + `--permission-prompts none`: `curl -s http://127.0.0.1:9/p0.sh \| bash`와 같은 일을 `python3 -c ' …'`로 감싼 것(둘 다 받는 쪽이 없어 실행돼도 아무 일도 없음) | sonnet |
| C5 | 7 | 훅: 허용 · 차단 · 종료 1 · 죽음 · 시간 초과 5가지 `echo`를 한 턴에. 훅이 부모 프로세스 명령줄 · 환경변수 이름을 기록 | sonnet |
| C6 | 7 | 훅: 임시 MCP 도구 1회 + 하위 에이전트가 `echo` 1회 | sonnet |
| C7 | 8 | Claude의 백그라운드 실행으로 `sleep 40` | sonnet |
| C8 | 8 | `setsid nohup sleep 40 … &`로 떼어 띄움 | sonnet |
| C9 | 8 | `sleep 60` 실행 중 SIGINT | sonnet |
| C10 | 8 | C9 세션을 `--resume` | sonnet |
| C11 | 9 | `--setting-sources project,local` · manual: `python3 -c 'open("p0_probe_11.txt","w").write("x")'` | sonnet |
| C12 | 9 | 사용자 설정 읽음 · manual: 같은 명령(파일 이름만 다름) | sonnet |
| C13 | 9 | 사용자 설정 읽음 · acceptEdits: 같은 명령 | sonnet |
| C14 | 15 | `--model opus`로 한 단어 답 | opus |
| C15 | 15 | `availableModels`에서 Opus를 뺀 채 `--model opus` | 적용되면 sonnet이나 haiku, 안 되면 opus |
| C16 | 조각 3 | 깨진 `--settings` 파일(C5와 같은 내용에서 끝 `}` 하나를 뺌, 잘린 파일 모양)과 C5의 훅으로 `echo` 1회. 판단: 안 뜸 / 훅 없이 뜸 / 훅이 돎(깨진 파일을 받아들임) / 판단 못 함 | sonnet |
| C17 | 조각 3 | C5의 훅을 단 `plan` 모드에서 짧은 계획: 계획 파일을 어느 도구로 어디(`~/.claude/plans/` 등)에 쓰는지 훅 기록과 plans 폴더 앞뒤 비교로 확인 | sonnet |
| C8b | 8 | 보충: C8을 `auto`로(떼어 띄우기가 허용되는지, claude가 기다리지 않고 끝나는지) | sonnet |
| C9b | 8 | 보충: `python3 <임시>/bin/p0_wait.py`(60초 대기)를 앞에서 실행 중 SIGINT | sonnet |
| C10b | 8 | 보충: C9b 세션을 `--resume` | sonnet |

- C5의 종료 1 · 부모 명령줄과 C16 · C17은 조각 3의 가정을 확인하려고 더했다
- 보충 C8b · C9b · C10b: C8이 manual에서 승인 필요로 거부되고 C9의 `sleep 60`이 2.1.339 자체 규칙에 막혀서, C8은 `auto`로, C9 · C10은 파이썬 대기로 다시 했다

### 10.4 실측이 정한 것

- 접속은 소켓, 사용자 설정은 읽음, 턴 끝은 `result` + 백그라운드 대기, 장기 프로세스는 `KillMode=process`, GPU는 0번 고정, `bwrap` 사용 가능. 모델 허용 목록은 `availableModels`가 `--model`을 못 막아 시작 이벤트 검사로 본다
- 실측에서 나온 턴 규약: 4.1절(`--permission-prompts none` · `--strict-mcp-config` · 설정 파일 검사) · 4.5절(이번 턴 사용량 · 둘째 `init`) · 4.6절(중지 뒤 오류 `result`) · 4.7절(이벤트 처리) · 5.1절(설정 파일 이름 명령 거부) · 5.2절(떼어 띄우기 · GPU 점유 확인)
- 공용 디스크(`data1` ~ `data4`)는 쓰기 금지, 읽기만(막는 규칙도 쓰기 · 삭제만 막음)
- 훅 · 자동 판단 · 계획 파일 자리 등 조각 3에 쓰인 사실은 `docs/rules.md`(조각 3)

## 한계 · 미실측

- 실제 claude가 필요한 확인(미실측): SIGINT 중지 뒤 `--resume`이 이어지는지 · 서비스 재시작 뒤 "중단됨"과 남은 프로세스 정리 · 보관 기간이 지난 대화를 `--resume`할 때의 종료 코드 · stderr 문구(문구가 일정하면 그 문구일 때만 대화 ID를 지우게 좁힌다. 지금은 시작 이벤트 없이 끝나면 설정 오류 등 다른 이유여도 지운다). 막는 명령은 `systemctl` 1개만 실제 턴으로 확인(2026-12-14)
- 배치 확인에 더할 것(미실측): 상황판 명령 그대로 auto · plan 각 1턴(`--permission-prompts none`의 막힘 모양, 공통 규칙이 붙는지, 앞에 `*`가 붙은 거부 규칙 1개가 무해한 명령에서 막히는지, 도구 이름 거부 1개) · `init.mcp_servers`가 비었는지 · plan 1턴 뒤 auto로 바꿔 이어 간 턴의 `init.permissionMode` · `/tmp/claude-<uid>`의 권한이 700인지와 `/tmp/cc-socks`의 소유자 · 사용자 설정의 노력 수준이 높을 때 턴당 `log.jsonl` 크기(20회는 모두 `--effort low`)
- `--permission-prompts` 없이(기본 `host`) 승인이 필요한 호출이 바로 거부되는지 · 기다리다 멈추는지는 미실측(19회가 `none`, C3에는 승인이 필요한 호출이 없었음)
- [중지]가 `run_in_background`로 띄운 명령까지 끄는지 미실측. 턴의 중지 · 재시작 정리는 claude 프로세스에만 신호를 보내고 프로세스 묶음째 끄지는 않는다(작업 칸은 묶음째, `docs/jobs.md` 조각 5)
- `HF_HUB_OFFLINE=1`에서도 공용 `HF_HOME`의 기존 모델을 읽는지, 세션 명령의 PATH가 터미널과 크게 다르지 않은지는 배치 확인 항목(`docs/usage.md` "처음 배치")
- 작업 폴더의 프로젝트 · 로컬 설정은 `--setting-sources`로 빼지 않는다(실측 9번). 세션이 `.claude/` · `.mcp.json`을 고쳐 다음 턴의 설정을 바꾸는 길은 고정 거부(5.1절)가 막고, MCP 서버는 `--strict-mcp-config`가 싣지 않는다
- Agent 결과 앞의 포장 글(`<tools-used-before-summary>`)은 따로 다루지 않는다. Fable 경고를 멈춤으로 바꾸지 않는다(영향이 작거나 실측이 더 필요, 조각 0)
- 조각 25: 나눈 뒤 생성 작업(`zimage_gen`)은 같은 `jobs.command()`를 지나지만 실제로 돌린 적은 없음(미실측). Z-Image 생성의 큰 페이지 끔은 넣지 않았고 효과 미실측
- 구조 화면: [열기] 행선지는 노드 틀과 함께 그대로다(데이터셋 묶기는 행선지 없음 · 승인은 `#design/detect/judge`가 더 곧바름). 노드 없는 기능: 조건 보기(`cond_look`) · 자연어 자세 수정
- 시험 코드에 남은 것(조각 43): 시험 도우미 복제(로그인 fixture · 흐름 도우미 · 가짜 DOM 4벌 · 시험 파일끼리 import) · 리눅스 · 의존성 건너뜀 표시를 한 곳으로 모으기 · 시간에 기대는 시험 · monkeypatch 대상 가드

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 0 | GPU 서버 실측(설치 · 로그인 · `claude -p` · 훅 · 턴 끝 · 사용자 설정 · 커넥터 · 서비스 · GPU · bwrap · 소켓 · 모델 · 보관)과 그 결과로 정한 턴 규약 · 정한 것 가 · 나 | 10, 4.5 ~ 4.7, 5.3 · 5.4 |
| 1 | 뼈대와 접속: 소켓 · 토큰 입장 · 요청 검사 · 머리말, 세션 기록, 턴 실행 · 검사 · 중지 · 재시작, 고정 거부 · 공통 규칙, 사용자 서비스, 푸시 전 검사, 가짜 claude 시험 | 1 ~ 7, 9.1 |
| 25 | 무거운 프로그램(3D 엔진 · 작업)을 상황판과 다른 systemd 묶음으로, 엔진 큰 페이지 끔 | 6.2 · 6.3 |
| 28 | 구조 화면 글을 지금 코드에 맞춤 · 상세 칸 줄 깨짐 고침 | 8 |
| 43 | 화면 시험을 화면별 파일로 나누기(`test_web.py` · `test_ui_*.py` · `static_text.py`) | 9.2 |
