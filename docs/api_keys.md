# API 키 과금: 세션마다 API 키로

- 평소에는 구독 로그인으로 돈다. 세션 설정에서 '키 1' · '키 2'를 고른 세션의 턴만 API 키로 과금한다
- 고를 때 확인 창, 세션 목록 · 대화 머리 · 턴 줄에 API 표시, 턴마다 비용을 장부에 적는다
- 키마다 하루 상한을 둘 수 있다(config `key_daily_usd`, 기본은 상한 없음). 넘으면 새 턴을 거절한다
- 키 넣는 법 · 설정 칸은 `docs/usage.md` "API 키(세션마다 고름)", 흐름의 과금은 `docs/docs_flow.md` 3.7절

## 공식 문서로 확인한 것(2026-12-11)

| 물음 | 문서 내용 | 출처 |
|---|---|---|
| 인증 우선순위 | 클라우드 제공자 > `ANTHROPIC_AUTH_TOKEN` > `ANTHROPIC_API_KEY` > `apiKeyHelper` 출력 > `CLAUDE_CODE_OAUTH_TOKEN` > Anthropic 프로필 > 구독 로그인(`/login`). `-p`에서는 `ANTHROPIC_API_KEY`가 있으면 늘 그 키를 쓴다 | `code.claude.com/docs/en/authentication.md` "Authentication precedence", `code.claude.com/docs/en/env-vars.md`의 `ANTHROPIC_API_KEY` 줄 |
| `apiKeyHelper` | 시스템 셸(리눅스 `/bin/sh`, 윈도우 `cmd`)로 돌린 명령의 출력을 `X-Api-Key` · `Authorization: Bearer`로 보낸다. 칸 범위는 Any file. 값을 5분(`CLAUDE_CODE_API_KEY_HELPER_TTL_MS`로 바꿈) 보관하고 401 · 403이면 다시 돌린다. 오류 종료 · 시간 초과 · 빈 출력이면 3번 안에 `Your apiKeyHelper script is failing`으로 요청이 실패한다. 프로젝트 · 로컬 설정의 명령이 신뢰 확인을 기다리는 것은 대화형뿐 | `code.claude.com/docs/en/settings-reference.md#apikeyhelper`, `authentication.md` "Credential management", `env-vars.md`의 `CLAUDE_CODE_API_KEY_HELPER_TTL_MS` 줄 |
| `--settings`에서 듣는지 | `--settings`는 사용자 · 프로젝트 · 로컬 설정 위, 관리 설정 아래. 넣지 못하는 것은 Managed · Global config 칸과 일부 사용자 설정 칸(`prependPlugins` 등)이고 `apiKeyHelper`는 그 밖이다. `--bare`(`CLAUDE_CODE_SIMPLE`) 설명이 "`--settings`에 `apiKeyHelper`"를 인증 방법으로 든다 | `code.claude.com/docs/en/settings.md` "Settings precedence" · "Change a setting for one session", `env-vars.md`의 `CLAUDE_CODE_SIMPLE` 줄 |
| 돌던 세션의 설정 고침 | 설정 파일이 바뀌면 다시 읽어 `permissions` · `hooks` · `apiKeyHelper` 같은 자격 증명 helper 고침이 돌던 세션에 든다. 사용자 · 프로젝트 · 로컬 · 관리 설정이 대상 | `settings.md` "When edits take effect" |
| 거부 규칙이 덮는 것 | `Read` · `Edit` 거부는 내장 파일 도구(Grep · Glob은 best-effort)와, Claude Code가 분석하는 셸 명령의 넘겨주기 대상 · 파일 명령(`cat` · `head` · `tail` · `sed` · `tee`)에 걸린다. 파일 이름 없이 읽는 명령(`grep -r`)과 스스로 파일을 여는 스크립트는 못 막는다. `Bash` 규칙은 하위 명령(`&&` · `;` · `|` 등으로 나눈 것)의 글자에 맞추고 하나라도 맞으면 막는다. 같은 프로그램을 다른 꼴로 부르면 못 막아 보안 경계가 아니다 | `permissions.md` "Compound commands" · "What a Bash rule doesn't match" · "What `Read` and `Edit` rules cover" |
| 시작 이벤트 `apiKeySource` | 4가지만 낸다: `ANTHROPIC_API_KEY`(환경변수 키) · `apiKeyHelper`(helper가 낸 키) · `/login managed key`(Console 로그인이 저장한 키) · `none`(키 없음: claude.ai 로그인 · bearer · 클라우드) | `code.claude.com/docs/en/agent-sdk/typescript.md`의 `ApiKeySource` |
| 자식 프로세스 환경 | Claude Code가 띄우는 Bash · 훅 · stdio MCP 서버는 표지 `CLAUDECODE=1`을 받고, stdio MCP는 셸 환경을 물려받는다(`CLAUDE_CODE_MCP_ALLOWLIST_ENV=1`이면 기본 환경만). `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`은 자식 환경에서 자격 증명(`ANTHROPIC_API_KEY` 등)을 지우고 Claude Code 자신은 API 호출에 계속 쓴다. helper 출력을 자식 환경에 넣는다는 말은 문서에 없다 | `env-vars.md`의 `CLAUDECODE` · `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` · `CLAUDE_CODE_MCP_ALLOWLIST_ENV` 줄과 "What the subprocess environment scrub removes" |
| 비용 칸 | `ModelUsage.costUSD`는 클라이언트 쪽 추정값(청구서 아님). `modelUsage` · `total_cost_usd`는 호출 누적이고 재개한 대화는 이전 몫이 더해진다 | `agent-sdk/typescript.md`의 `ModelUsage` · `SDKResultMessage` |

- 실측: 구독 로그인 턴의 `init.apiKeySource`는 20회 모두 `none`, `model_usage_since_last_result`(모델별 이번 몫, `costUSD` 포함)는 20회 모두 있었다
- 확인 못 한 것(미실측): 키 세션의 실제 `apiKeySource`, 키 세션의 `costUSD`, helper 키가 자식 환경에 들어가는지, Console 청구와 `costUSD`의 차이, `--max-budget-usd`에 닿으면 실제로 멈추는지

## 설계 결정

| 물음 | 결정 | 이유 |
|---|---|---|
| 키를 claude에 주는 길 | 키 세션의 턴 설정 파일에만 `apiKeyHelper` = `<상황판 파이썬> -I -S -c <키 파일을 읽어 내는 한 줄> <키 파일 경로>`. `ANTHROPIC_API_KEY` 환경변수는 쓰지 않는다 | 키 값이 claude 환경 · 자식(Bash · 훅 · MCP) 환경 · 인자 · 설정 파일 어디에도 없다(명령 줄 · `ps`에는 경로만). 우선순위상 helper(4)가 구독 로그인(7)보다 위라 로그인이 있어도 키로 간다 |
| 구독 세션 | 턴 설정 파일에 `apiKeyHelper` 칸이 없다. 자식 환경 허용 목록 그대로(`ANTHROPIC_*` 없음). 저장소 `claude_settings.json`에 `apiKeyHelper`가 있으면 턴 503 · 서비스가 뜨지 않음 | 키가 구독 세션으로 갈 길이 없다 |
| 시작 이벤트 검사 | 구독 세션은 `expect_key_sources`(기본 `["none"]`), 키 세션은 `api_key_sources`(기본 `["apiKeyHelper"]`, 문서 값). 다르면 턴을 멈춘다 | 서버 사용자 설정 · 작업 폴더 설정의 `apiKeyHelper`, 설정 `env`의 `ANTHROPIC_API_KEY`(helper보다 위)가 끼어들면 잡힌다. 실측 값이 다르면 config만 고친다 |
| 로그인 확인(`auth status`) | 키 세션도 지금처럼 구독 로그인(`authMethod` `claude.ai`)일 때만 턴을 받는다 | 바뀌는 코드가 없다. 구독 한도에 닿아도 로그인은 그대로라 키 세션은 돈다. `auth status`는 턴 설정 파일을 보지 않는다. 로그인 만료 때 키 세션만 돌리는 것은 필요해지면 그때 |
| Fable 금지 | 그대로(`--model`은 sonnet · opus만, 사용량에 Fable이 보이면 오류 줄) | 과금 방식과 무관 |
| 턴 비용 | 끝 이벤트(하위 에이전트 것 빼고)마다 `model_usage_since_last_result`의 `costUSD` 합(모델별). 그 칸이 없거나 모양이 다르면(음수 · float로 못 바꾸는 큰 정수 · 합이 float 끝을 넘음 포함) 턴 줄은 "미확인"이고, 장부에는 끝 이벤트의 `total_cost_usd`(0 이상의 유한한 수)를, 그것도 없거나 API가 답한(본 세션 글자 조각 · 사용량이 0이 아닌 답) 뒤의 끝 이벤트인데 0이면 그 키의 오늘 남은 상한을 다 쓴 것으로 센다(대화에 안내 줄). 중지 · 실패 뒤 온 끝 이벤트도 센다 | 누적 칸은 재개한 대화의 이전 몫이 섞여 턴 줄에는 쓰지 않지만, 상한에는 많이 세는 쪽이 안전하다(비용 칸이 빠진 CLI에서 상한이 끝까지 열려 있지 않게). 비정상 종료 끝 이벤트는 사용량 · 비용 칸이 0으로 올 수 있다(Agent SDK `cost-tracking.md`). 응답 전에 끝난 0과 CLI가 만든 답(로컬 명령 출력 · API 오류 글, model `<synthetic>`, 사용량 0)만 있는 0은 그대로(쓴 돈 없음, 틀린 키 턴이 그 키를 닫지 않게). 하위 에이전트 답은 글자 조각 없이 오지만 사용량이 있다(실측). 쓴 돈은 턴이 어떻게 끝났든 쓴 것 |
| 비용 장부 | `var/key_usage.json` = `{"day": 한국 날짜, "key1": $, "key2": $}`. 전체 잠금 안에서 읽고 임시 파일 -> `os.replace`. 읽지 못하면 키 턴 503(0으로 돌리지 않음), 지우면 두 키 모두 오늘 쓴 돈이 0부터. 키 턴의 claude가 도는 동안(끝 이벤트를 다 읽기 전) 기록 · 장부 쓰기가 실패하면 그 턴은 실패하고 상황판을 다시 띄울 때까지 키 턴 503(그 턴 비용이 장부에 없을 수 있다) | 임시 파일 -> `os.replace`로 써서 쓰다 끊겨도 깨지지 않는다 |
| 하루 상한 | 기본은 상한 없음(`key_daily_usd` `null`, 조각 68): 거절도 `--max-budget-usd`도 없고 장부 · 화면의 오늘 쓴 돈만 남는다. 수를 적으면 그 키의 오늘 쓴 돈이 그 이상일 때 턴 시작은 429, 백그라운드 뒤 같은 프로세스가 이어 도는 턴은 그 시작 이벤트 때 중지와 같은 길로 끈다(`Runner._halt`, 오류 줄). 0이면 키 세션을 모두 거절. 키 턴마다 claude 인자 `--max-budget-usd` = 그때 오늘 남은 상한(소수 4자리, 0.0001 미만이면 0.0001) | 한 턴 지출은 CLI가 도는 동안 추정 비용으로 세다가 그 값에 닿으면 멈춘다(print 모드 옵션, 하위 에이전트 몫 포함, 재개한 대화의 이전 몫은 셈에서 뺌, `cli-reference.md`. PC CLI 2.1.337 `--help`에 있음). 그래도 응답 하나 · 돌던 하위 에이전트만큼은 넘을 수 있다(문서, 실제로 멈추는지는 미실측). 닿으면 백그라운드 명령 · 하위 에이전트를 기다리지 않고 끝내므로 그 턴이 띄운 일이 끊길 수 있다(`headless.md` 'Background tasks at exit'). 같은 키를 고른 세션 여럿이 함께 돌면 모두 시작 검사를 지나 남은 상한의 세션 수 배까지 쓸 수 있다(동시 턴 상한 없음. 막으려면 `start`에서 같은 과금으로 도는 세션이 있으면 429, 지금은 막지 않음) |
| 키 파일 검사 | 턴 시작 때 `var/keys/<key1·key2>`가 있고 비지 않았는지(공백만이면 빈 것), 꼴(앞뒤 공백을 뺀 값이 영숫자 · `-` · `_` 한 줄, 16384자까지), 리눅스면 폴더 · 파일에 그룹 · 남 권한이 없는지(700 · 600). 어긋나면 503, 문구에는 키 이름 · 경로만 | 턴을 세기 전에 거절. 권한이 넓은 키는 쓰지 않는다. helper 출력이 요청 머리에 그대로 실려 이름표(`ANTHROPIC_API_KEY=` · `key1:`) · 따옴표 · BOM · 줄바꿈이 섞이면 claude 안에서 알기 어려운 인증 오류가 된다. 받는 글자는 CLI가 키를 저장할 때 받는 꼴과 같다 |
| 설정 API | `POST /api/sessions/{id}`에 `billing`(`sub` · `key1` · `key2`). 키로 바꿀 때는 `confirm_billing: true`가 없으면 400. 구독으로 돌릴 때는 확인 없음. 바뀌면 대화에 note 줄. 새 세션은 늘 구독 | 화면의 확인 창을 비켜 가는 요청도 확인 표시가 있어야 한다 |
| 화면 | 설정에 과금 고르기 + 확인 창(오늘 쓴 돈 · 상한), 목록 "· API", 머리 "API 키 1", 끝난 턴 줄에 비용(중지 · 실패한 턴은 끝 줄에 그 턴의 합). 모두 글자로만 | 정한 기본값 |

## 동작

1. 설정에서 '키 1'을 고르고 저장 -> 확인 창 -> `POST {"billing": "key1", "confirm_billing": true}` -> meta `billing`, 대화에 note 줄
2. 메시지 -> 로그인 확인 -> `start`: 진행 중 · 이어받기 · 보관 -> `check_meta`(과금 값 포함) -> `check_settings` -> 키 파일 검사(503) -> 지난 키 턴의 claude가 도는 동안 기록 · 장부 쓰기 실패(503) -> 장부 읽기(503) · 상한(429) -> 실행
3. `_turn`: 오늘 남은 상한을 `--max-budget-usd`로 -> `settings_file(token, var/keys/key1)` -> claude가 helper를 돌려 키를 받는다(상황판 프로세스 · 기록은 키 값을 다루지 않는다. 키 파일 검사의 비었는지 · 꼴 보기만 읽고 버린다)
4. 시작 이벤트: `apiKeySource`가 `api_key_sources` 안인지. 백그라운드 뒤 이어진 턴의 시작 이벤트면 그 키가 상한 이상인지(이상이면 끔)
5. 끝 이벤트마다: 비용 -> 장부에 더함(모르면 누적값, 그것도 없거나 API가 답한 뒤 0이면 상한까지. claude가 도는 동안 기록 · 장부 쓰기가 실패하면 다시 띄울 때까지 키 턴 503) -> answered 줄에 `billing` · `cost`
6. 턴 끝 상태 줄에 `billing` · 그 턴 비용 합(끝 이벤트가 없거나 하나라도 모르면 `null`). 화면은 중지 · 실패한 턴에만 보인다(답 줄이 없을 수 있어서)

## 보안

- 키 값이 있는 곳: `var/keys/<이름>`(폴더 700 · 파일 600)과 claude · helper 프로세스 메모리, 요청 머리말뿐(상황판 코드 기준. 실제 CLI가 `~/.claude` 아래에 남기지 않는지와 요청이 가는 주소는 아래 '남는 위험')
- 키 값이 없는 곳(가짜 claude 시험으로 고정. 기록 · stderr 기록 · 진행 흐름은 CLI 출력을 그대로 담아 실제 CLI는 배치 때 확인): 세션 meta · 기록 · stderr 기록 · 진행 흐름(SSE) · API 응답 · 턴 설정 파일 · claude 인자 · claude 환경 · 비용 장부 · 가짜 claude 호출 기록
- 세션 도구가 키 파일을 읽는 것: 고정 거부 규칙은 글자 맞춤이라 흔한 꼴만 막는다(위 '거부 규칙이 덮는 것')
  - `Read(//<저장소>/backend/var/**)`(`<저장소>`는 턴 설정을 쓸 때 실제 저장소 자리로 바뀜. 상태 폴더를 `AGENT_DASH_VAR`로 옮겼으면 그 폴더의 읽기 · 셸 접근 거부도 더함): 내장 파일 도구와 Claude Code가 분석하는 `cat` · `head` 같은 파일 명령(절대 경로로 맞춤). 같은 명령 안의 `cd` 뒤 상대 경로를 맞게 푸는지는 미실측
  - `Bash(*backend/var*)` · `Bash(*keys/key*)`: 하위 명령 글자에 그 글자가 있을 때. `cd ../backend && cat var/keys/key1` · `python3 -c "…open('var/keys/key1')…"`는 둘째 규칙에 걸린다(시험은 fnmatch로 흉내)
  - 못 막는 것: `cd var/keys && cat key1`처럼 경로를 나눈 명령(앞 Bash 호출에서 옮긴 작업 폴더 포함) · 변수나 따옴표로 숨긴 경로 · 이름 없이 읽는 명령(`grep -r . .`) · 스스로 파일을 여는 스크립트 · 같은 계정 프로세스의 메모리 읽기
  - 읽히면 키 값이 기록(`log.jsonl`) · 화면 · 진행 흐름과 Anthropic으로 가는 대화에 남는다. 같은 길로 세션 `meta.json`의 `billing`을 고치면 상황판을 다시 띄운 뒤 확인 창 없이 키로 과금된다(뜰 때 읽은 값으로 돈다)
  - 구독 로그인 토큰(`~/.claude/.credentials.json`)과 같은 처지이고 보안 경계가 아니다. 근본 대책(샌드박스 `denyRead` · 상황판 전용 계정)은 필요해지면
- 작업 도구(조각 5)가 키 파일을 읽는 것: bwrap이 `/`를 통째로 읽기 전용으로 묶지만(`job_service.py` `command`) `jobs.masks()`가 `var/keys` · `var/run` · `var/token`과 사용자 인증 자리를 빈 자리로 덮어(조각 48) 도구는 키 파일을 읽지 못한다(`docs/jobs.md` '한계 · 미실측'). 기존 생성 코드를 빌려 도는 `m3d_preview`(조각 6)도 같은 칸 안이다
- 기존 안전장치 그대로: Host · Origin 검사, 본문 크기 제한, 쿠키 입장, CSP, 화면은 글자로만, 자식 환경변수 허용 목록, 고정 거부 규칙, 훅 문지기, 등록 폴더 검사
- 남는 위험
  - 작업 폴더 `.claude/settings.json`의 `apiKeyHelper`는 구독 세션에서도 돈다(시작 이벤트 검사가 턴을 멈추지만 명령은 이미 돈 뒤). 작업 폴더 설정의 훅과 같은 처지이고 등록 폴더는 사용자 것
  - 시작 이벤트 검사는 턴 처음에만 한다. 돌던 턴도 사용자 · 프로젝트 · 로컬 · 관리 설정의 고침을 다시 읽어(위 '돌던 세션의 설정 고침') 턴 도중 작업 폴더 설정에 `env`의 `ANTHROPIC_API_KEY`(helper보다 위)나 구독 세션의 `apiKeyHelper`가 들어가면 남은 호출이 다른 과금으로 갈 수 있다(미실측). `--settings`의 우리 helper는 사용자 · 프로젝트 · 로컬 설정의 `apiKeyHelper`보다 위라 그 셋에는 덮이지 않는다
  - 관리 설정의 `apiKeyHelper`는 우리 것을 덮는데 `apiKeySource`가 같은 값(`apiKeyHelper`)이라 검사를 지난다. GPU 서버에 관리 설정이 없는지 배치 때 본다
  - 설정 `env`의 `ANTHROPIC_BASE_URL` · 프록시(`HTTPS_PROXY` 등)가 서버 사용자 설정 · 작업 폴더 설정 · 관리 설정에 있으면 helper 키가 그 주소로 간다(시작 이벤트 검사로 못 잡음). 세션 도구로 그 파일들을 고치는 것은 고정 거부 규칙(`Edit(…/.claude/**)` · `Bash(*.claude/settings*)` · `Edit(~/.claude/settings.json)`)이 막고(Edit 규칙은 저장소 안 폴더만. 저장소 밖 과제 폴더를 등록하면 그 폴더의 `.claude/settings*.json` Edit · Write는 고정 규칙 밖이라 CLI의 보호 경로 처리만 남는다: auto 모드는 분류기가 정함, `permission-modes.md` 'Protected paths'. 실제로 막히는지는 미실측), 스크립트로 고치는 길은 키 파일을 바로 읽는 것과 같은 처지. 턴 설정에 `ANTHROPIC_BASE_URL`을 박는 고침은 그 값이 있을 때 CLI 동작이 미실측이라 하지 않음(배치 때 그 칸들이 없는지만 본다)
  - 끝 이벤트 없이 끝난 턴(끄기 유예 뒤 SIGKILL · 상황판 재시작)은 그 사이 쓴 돈이 장부에 들어가지 않는다(SIGKILL이면 끝 줄이 비용 미확인, 재시작이면 비용 줄 없음). 중지는 SIGINT부터라 대개 오류 끝 이벤트가 온다(실측)

## 실패 처리

| 경우 | 동작 |
|---|---|
| 키 파일 없음 · 빔 · 읽지 못함 | 503 "API 키 1 파일(var/keys/key1)이 없거나 비었습니다". 하루 수 · 장부를 세지 않음 |
| 키 파일 꼴이 다름(영숫자 · `-` · `_` 한 줄이 아님 · 16384자 넘음) | 503 "… 꼴이 다릅니다: 키 한 줄만 둡니다(이름표 · 따옴표 · BOM · 가운데 공백 · 줄바꿈 없이)". 하루 수 · 장부를 세지 않음 |
| 키 폴더 · 파일 권한이 넓음(리눅스) | 503 "… 권한이 넓습니다(폴더 700 · 파일 600)" |
| 장부를 읽지 못함 | 키 턴 503(구독 턴은 영향 없음). 파일을 지우면 두 키 모두 오늘 쓴 돈이 0부터(상한이 다시 열림) |
| 오늘 쓴 돈 ≥ 상한 | 429, 한국 시간 자정에 풀림 |
| 이어진 턴의 시작 이벤트 때 오늘 쓴 돈 ≥ 상한 | 중지와 같은 길로 끄고 오류 줄 "… 하루 상한에 닿아 이어진 턴을 멈췄습니다"(끝 상태 `stopped`) |
| 키 턴의 claude가 도는 동안 기록 · 장부 읽기 · 쓰기 실패(끝 이벤트 · 이어진 턴 때 포함) | 예외 -> claude를 끄고 실패 줄. 그 비용이 장부에 없을 수 있어 상황판을 다시 띄울 때까지 키 턴 503(디스크 · 권한 확인). claude를 띄우기 전 · 끝난 뒤의 기록 실패는 그 턴만 실패(쓴 돈이 없거나 이미 장부에 있다) |
| `apiKeySource`가 고른 과금과 다름 | 턴을 멈추고 오류 줄(대화는 잃지 않음) |
| helper 실패(검사 뒤 키 파일이 사라짐) | claude가 3번 안에 요청 실패 -> 오류 끝 이벤트(문서) |
| 이번 몫 비용 칸 없음 · 음수 | 턴 줄에 "비용 미확인". 장부에는 `total_cost_usd`(안내 줄 "누적값(…)을 장부에 더했습니다"), 그것도 없으면 오늘 남은 상한을 다 쓴 것으로(오류 줄, 그 키는 자정까지 429) |
| API가 답한 뒤 끝 이벤트의 비용이 0(비정상 종료 끝 이벤트) | 턴 줄 "비용 미확인", 오늘 남은 상한을 다 쓴 것으로(오류 줄 "이번 비용을 알 수 없어 …", 그 키는 자정까지 429) |
| CLI가 만든 답(틀린 키 · API 오류 · 로컬 명령)만 있고 비용 0 | 0 그대로(그 키를 닫지 않음) |
| 한 턴 지출이 `--max-budget-usd`에 닿음 | CLI가 멈추고 오류 끝 이벤트(문서의 `error_max_budget_usd`, 비용 칸 있음) -> 다른 끝 이벤트처럼 장부에 더함(실제 모양은 미실측) |

## 흐름 · 도구에 붙일 자리(흐름은 조각 69에서 구현, `docs/docs_flow.md` 3.7절)

- 작업 흐름(조각 9)의 Claude 단계
  - 흐름 턴은 실행 meta의 `billing`(기본 `sub`)으로 돈다. `Run._session`이 그 값으로 흐름 세션을 만들고, `Run.claude`가 단계마다 턴 설정과 같이 다시 넣어 세션 API(확인 플래그)로 고른 키가 다음 단계에 남지 않는다(대화에 "과금: 구독" note 줄, `test_flows.py::test_claude_step`)
  - 흐름 시작 폼에 과금 고르기(기본 구독, 키면 확인 창 + `confirm_billing`). 흐름 meta에 `billing`. 도중에는 바꾸지 않는다
  - Claude 단계의 턴은 세션 턴과 같은 길: `Policy.settings_file(token, 키 파일)`, `check_init`의 과금별 기대값, 같은 장부 · 상한(턴 시작 전 검사, 끝 이벤트마다 더함)
- API를 직접 부르는 도구(조각 6 등록표)
  - 등록표에 API 도구 표시가 있는 도구만, 작업 시작 때 키를 고른 경우만 키를 준다(기본 구독 = 키 없음)
  - 가리기는 됨: `jobs.masks()`가 `var/keys`를 빈 tmpfs로 덮어 지금은 어느 도구도 키를 읽지 못한다(조각 48, 위 '보안'). "고른 경우만 · 키 파일 하나만"은 이 위에서 성립한다
  - 주는 길: 키 파일 하나를 읽기 전용으로 묶어 넣고(`--ro-bind var/keys/<이름> <고정 경로>`) 도구는 그 파일을 읽어 SDK에 넘긴다. 묶는 자리는 `out/` 밖 고정 경로(`out/`은 받기 API로 내려받힌다). 환경변수 · 인자 · `job.json` · 기록에는 넣지 않는다
  - 비용: 도구가 끝 줄 `result`에 비용(달러)을 적으면 실행기가 장부에 더한다. 없으면 "미확인". 시작 전 상한 검사는 세션과 같다
  - 세션 Bash의 `paid_api` 규칙(유료 API 부르기 막기)은 그대로 둔다(세션 안 스크립트는 키를 받지 않는다)

## 테스트(`backend/tests/test_keys.py`, 가짜 claude)

- 과금 칸: 새 세션 `billing` `sub`, 목록 요약에 있음, 손으로 고친 값(`key9`)은 턴 400, 글이 아닌 값은 읽지 못한 세션
- 설정 API: 키로 바꾸기(키 1 · 키 2)는 `confirm_billing` 없이 400 · 있으면 200 + note 줄, 모르는 값 422, 구독으로는 확인 없이, 턴 도는 중 409
- 턴 설정 · 실행: 키 세션만 `apiKeyHelper`(helper가 키를 냄: SHA-256 대조), 구독 세션은 칸 없음 · `apiKeySource` `none`
- 키 값 새지 않음: 키 세션 턴 뒤 var 아래 모든 파일(키 폴더 빼고) · 호출 기록(인자 · 환경 · 턴 설정) · 진행 흐름 · API 응답에 가짜 키 글자가 없다
- 시작 이벤트 검사: 키 세션이 `ANTHROPIC_API_KEY` · `none`을 받으면, 구독 세션이 `apiKeyHelper`를 받으면 턴을 멈춘다
- 비용 · 장부: 턴 줄 `cost`, 장부(한국 날짜) 누적, 둘째 끝 이벤트도 더함, 구독 턴은 비용 칸이 있어도 장부 밖, 날짜가 바뀌면 0부터, `GET /api/sessions`의 `keys`
- 비용 셈 규칙: 모델별 합, 하위 에이전트의 끝 이벤트는 장부 밖, 음수 · float로 못 바꾸는 큰 정수 · 합이 float 끝을 넘음 · API가 답한 뒤 0이면 미확인, 중지 · 실패 뒤 온 끝 이벤트도 장부에 들고 끝 상태 줄에 그 턴 비용
- 비용을 모를 때: 이번 몫 칸이 없으면 턴 줄은 미확인 · 장부는 누적값이라 상한이 닫힌다(셋째 턴 429), 비용 칸이 하나도 없으면 그 키를 오늘 닫는다. API가 답한 뒤(답 · 글자 조각만 · 하위 에이전트 답만) 0으로 온 비정상 종료 끝 이벤트(이번 몫 0 · 누적값만 0 두 꼴)도 그 키를 오늘 닫고 '누적값' 안내가 없다. 응답 전 0 · CLI가 만든 답(API 오류 · 로컬 명령) 뒤 0은 그대로, 앞 끝 이벤트까지의 답은 다음 끝 이벤트에 넘기지 않는다
- 이어진 턴: 첫 답으로 상한에 닿으면 이어진 턴을 끈다(둘째 답 없음 · 오류 줄 · `stopped`)
- 한 턴 지출 상한: 키 턴 인자 `--max-budget-usd`가 그때 남은 상한(상한 0.3: 0.3000 -> 0.0500, 상한 0.25003: 0.2500 -> 바닥 0.0001), 구독 턴에는 없음
- 장부 쓰기 · 키 턴 도중 기록 쓰기 실패: 그 턴은 실패, 다음 키 턴 503(다른 키 세션도, 구독 턴은 202). 구독 턴 도중 기록 쓰기 실패 뒤 키 턴은 202
- 거절: 키 파일 없음 · 빔 · 공백만(503, 하루 수 안 셈), 꼴이 다른 키 파일 8꼴(이름표 · `ANTHROPIC_API_KEY=` · 따옴표 · `key1:` · 가운데 줄바꿈 · BOM · 가운데 공백 · 2만 자, 503 · claude 안 띄움), 상한 이상 429(재시작해도), 깨진 장부 503(큰 정수 포함), 상한 0이면 늘 거절
- 권한 700 · 600(리눅스 전용 skipif)
- 저장소 설정에 `apiKeyHelper`가 있으면 503 · 뜨지 않음, config 검사(`api_key_sources` · `key_daily_usd`, 큰 정수 포함)
- 흔한 꼴의 키 파일 읽기 명령이 고정 거부 규칙 글자에 걸리는지(하위 명령별 맞춤을 fnmatch로 흉내, 막지 못하는 꼴은 위 '보안'), 화면 파일에 과금 고르기 · 확인 표시가 있는지

## 미실측 · 배치 때 확인

- Console 사용량과 `costUSD`(추정값)의 차이
- helper 명령 줄(`ps`)에 경로만 보이는지
- 틀린 · 만료된 키로 돈 턴의 끝 이벤트 문구: "Please run /login"이 들어 있으면 화면이 구독 로그인 안내(GPU 서버에서 `/login`)를 띄울 수 있다(키 세션에는 맞지 않는 안내). 그 턴의 답 줄이 사용량 0인지(아니면 돈을 안 쓴 그 턴이 키를 자정까지 닫는다)
- `--max-budget-usd`: 키 턴이 그 값에 닿으면 멈추는지 · 띄운 백그라운드 명령이 꺼지는지, 끝 이벤트 모양 · 비용 칸(작은 상한을 config로 준 시험 턴 1번)
