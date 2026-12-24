# 규칙 · 격리 · 푸시 검사

- 처음 읽으면 1.1절(한계) -> 3절(문답) -> 5.3절(규칙 10개) -> 10.1절(실패하면 막는 길) 순서가 빠르다
- 상황판은 이 대시보드, 조각 N 은 개발 단위 번호, 표지는 턴마다 만드는 토큰이다(`README.md` 1장의 접힌 표). 실측 C5 같은 번호는 `docs/platform.md` 10.3절의 확인 호출 번호다
- 상황판 세션(Claude · Antigravity)의 도구 호출을 실행 직전에 상황판에 묻는 훅, 켜고 끄는 상황판 규칙 · 판단 · 차단 기록, 규칙 · 기록 · 작업 화면, 작업 칸(bwrap)의 비밀 자리 가림, 저장소 푸시 전 검사를 다룬다
- 코드: `backend/hook_gate.py`(훅) · `backend/app/services/policy_service.py`(규칙 · 판단 · 기록 · 훅 소켓 · 턴 설정 파일) · `backend/app/services/turn_service.py`(턴 맥락 · 빠짐 감지 · 막힘 줄 · `_fail` · `check_settings`) · `backend/app/api/rule_router.py`(규칙 · 기록 API) · `backend/app/core/config.py`(`agy_enabled` 기본값 · 검사) · `backend/claude_settings.json`(고정 거부 규칙) · `backend/session_rules.md`(공통 규칙) · `frontend/static/rules.js`(규칙 · 기록 화면) · `backend/app/services/job_service.py` `masks`(비밀 자리 가림) · `tools/docs/deck.py`(발표 자료 링크 거부) · `deploy/check_push.py` · `deploy/hooks/pre-push`(푸시 전 검사)
- 시험: `backend/tests/test_gate.py`(훅 · 규칙 · 기록 · 빠짐 감지 · 규칙 API) · `test_turns.py`(턴 설정 · agy 끔) · `test_jobs.py`(가림) · `test_public_docs.py`(링크 거부) · `test_check_push.py`(푸시 전 검사), 가짜 claude `fake_claude.py`
- 사용법(켜고 끄기 · 기록 지우기 · 훅 설치)은 `docs/usage.md` '상황판 규칙 · 차단 기록' · '푸시 전 검사'

## 1. 원칙 · 하지 않는 것

### 1.1 한계(먼저 적는 것)

- 훅 · 거부 규칙 · 기록은 세션과 같은 계정에서 돈다. 실수로 하는 위험한 호출을 실행 전에 막고, 막힌 것과 실행된 것을 남기는 장치이지 보안 경계가 아니며 그 이상은 약속하지 않는다
- 같은 계정이라 세션은 마음먹으면 비켜 갈 수 있다: 스크립트 안의 호출 · 셸 쓰기 · 설정 파일의 표지로 거짓 질의 · 토큰 파일 읽기. `docs/usage.md` '알려진 한계'에도 같은 문장을 둔다
- 근거: 정한 것은 10.4절

### 1.2 하지 않는 것

| 하지 않는 것 | 잃는 것 | 다시 볼 때 |
|---|---|---|
| 켜진 규칙의 조각 1 모양을 턴 설정의 거부 규칙에도 겹쳐 넣기 | 훅이 통째로 빠지면 옮긴 21줄은 빠짐 감지가 턴을 멈출 때까지(첫 성공 호출 1번) 뚫린다 | 사용자가 원할 때(끄기가 "다음 호출부터"에서 "다음 턴부터"로 바뀜) |
| 문의 없이 온 오류 결과에도 빠짐 감지가 턴을 멈추기 | 훅이 통째로 빠지면 첫 성공 결과 앞의 오류 결과 호출도 뚫린다(0이 아닌 종료 코드로 끝난 Bash처럼 실행된 것일 수 있음). 지금 멈추면 입력 검사 오류(Edit의 바꿀 글 없음 · 없는 파일 Read 등. 훅보다 먼저 남)마다 평소 턴이 멈춘다 | 두 결과 글의 모양을 실측해 가를 수 있으면(한계 · 미실측) |
| 고정 규칙을 훅에서 다시 보기 | 고정 규칙은 링크 · `/usr/bin/…` · `sh -c`로 비켜 갈 수 있다(조각 1과 같음) | 비켜 간 호출이 기록에 보일 때 |
| 셸로 쓰는 파일(`>` · `cp` · `sed -i`)의 경로 검사(`data1` ~ `data4` 밖) | `write_outside`는 파일 도구만 본다. `data1` ~ `data4`가 대상인 셸 쓰기만 `data_ro`가 본다(5.5절) | 셸 쓰기 사고가 생길 때 |
| 세션별 · 흐름별 켜고 끄기 | 모든 세션에 같이 걸린다(흐름 규칙은 늘 켜짐, 5.1절) | 필요할 때 |
| 기록 글자 검색 · 규칙 바뀐 이력 목록 · 머리줄 막힘 수 배지 · 알림 소리 | 이력은 DB에만 있고 화면에는 꺼진 규칙의 끈 시각 | 찾을 일이 생길 때 |
| 기록 자동 지우기 · 앞쪽 더 보기 · 내보내기 | 기록이 계속 쌓이고(호출 1번에 1KB 안쪽 어림, 미실측) 화면은 최근 200줄 | DB가 1GB를 넘거나 오래된 기록을 찾을 일이 생길 때 |
| 질의 위조 막기 | 같은 계정의 세션은 턴 설정 파일에서 표지 · 소켓 주소를 읽어 거짓 질의를 보낼 수 있다 | 보안 경계가 필요해지면 계정 분리(범위 밖) |
| `--include-hook-events` | 쓰지 않는다. `hook_started` · `hook_response`에 `tool_use_id`가 없어 호출과 짝 짓지 못한다(실측 C6) | 이벤트에 호출 ID가 생기면 |
| claude 턴을 bwrap으로 감싸 OS가 `data1` ~ `data4` 쓰기를 막기 | 글 검사(`data_ro`)가 못 보는 프로그램 안 쓰기가 지나감 | 떼어 띄운 학습 수명 · GPU 장치까지 맞출 수 있을 때(크기 L) |
| 세션 자손 프로세스의 GPU 감시 | `gpu_env`가 못 보는 지정(설정 파일 · 변수 번호)이 지나감 | `gpu_env` 다음 단계 |
| 작업 도구 네트워크 기본 끔 · `var/sessions` · `dash.sqlite` 가리기 | 칸 안 도구가 네트워크를 쓰고 대화 · 기록을 읽을 수 있다 | 도구별 확인 뒤 |
| `deck.py`에서 pptx 외부 관계(그림 · OLE 고리) 막기 | 링크 파일만 막는다(11.2절) | 링크 거부 다음 단계 |
| 화면에서 Antigravity 고르기 숨기기 | 고르면 오류 줄(5.7절) | 화면 묶음 |
| Antigravity GPU 서버 1턴 실측 · 도구 단계 꺼내기 · `check_agy_init` 실패 쪽으로 | `AGY_READS`가 비어 있고 실제 도구 이름 · 칸 이름이 미실측 | 실측 날(`docs/chat.md`(조각 19)) |

## 2. 훅 연결(턴 설정 파일)

- Claude 턴마다 상황판이 `var/run/settings-<표지>.json`을 쓰고 `--settings`로 넘긴다(`policy.Policy.settings_file`). `-p` 재개는 `--settings`를 복원하지 않아 어차피 매 턴 준다
- 표지: 턴마다 무작위 16자(`secrets.token_hex(8)`). 훅 명령의 인자로만 들어가고, 상황판은 표지로 그 턴(세션 · claude · 문의 받음)을 찾는다(4절)
- 내용: 저장소 `claude_settings.json`(고정 거부 규칙 · 모델 목록 `availableModels`, `--model`은 못 막음. 턴마다 다시 읽음) + 아래 두 칸(API 키 세션이면 `apiKeyHelper`도, `docs/api_keys.md`), ASCII JSON

  ```json
  "disableAllHooks": false,
  "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command",
    "command": "<상황판 파이썬> -I -S <저장소>/backend/hook_gate.py <주소> <표지> || exit 2",
    "timeout": 5, "onFailure": "block"}]}]}
  ```

- `matcher: "*"`: 모든 도구에 걸린다(실측 C6: ToolSearch · MCP 도구 · Agent · 하위 에이전트의 Bash. 하위 에이전트 안 호출이면 입력에 `agent_id` · `agent_type`, MCP면 `mcp_server`)
- `timeout: 5` · `onFailure: "block"`: 스크립트가 종료 1 · 신호로 끝나거나 5초를 넘기면 막는다(실측 C5, GPU 서버 2.1.339. 10초 지연은 5초에 `cancelled`로 막힘). 스크립트 자신은 3초 안에 끝낸다
- `|| exit 2`: 훅 명령은 `/bin/sh -c "<명령>"`의 자식으로 돈다(실측 C6). 꼬리가 종료 1 · 127을 2로 바꾼다. `onFailure: "block"`이 종료 1도 막으므로 겹 안전장치이고 무해하다. 셸이 아니게 바뀌면 꼬리가 인자로 들어가 `hook_gate.py`가 인자 수가 달라 모든 호출을 막는다(실패하면 막힘, 첫 호출에서 드러남)
- `disableAllHooks: false`: 작업 폴더 `.claude/settings.json`의 훅 끄기를 우선순위가 높은 `--settings` 값으로 덮는다. 키 이름과 동작은 미실측이고, 틀린 키여도 빠짐 감지가 받는다
- 명령: 상황판이 도는 파이썬(`sys.executable`, GPU 서버는 uv 가상환경)으로 `-I -S`(`PYTHON*` 환경변수 · 사용자 site · site-packages 무시, 시작을 줄임). 인자 따옴표는 리눅스 `shlex.join`, PC `subprocess.list2cmdline`(`policy.shell_line`)
- 저장소 설정 검사는 `turns.check_settings` 하나(뜰 때 `Runner` · 턴을 받을 때): JSON이 깨졌거나, 거부 목록이 비었거나, `hooks` · `disableAllHooks` · `apiKeyHelper` 칸이 있거나, 공통 규칙 파일이 없으면 상황판이 뜨지 않고, 도는 중에 그렇게 바뀌면 턴을 받지 않는다(503). 두 훅 칸은 상황판만 쓴다(덮어쓰는 차례가 문제 되지 않게). 깨진 `--settings`는 claude가 경고 없이 훅 · 사용자 설정과 함께 빼고 돈다(실측 C16)
- 턴 설정 파일을 쓰지 못하면 claude를 띄우지 않고 턴을 실패로 남긴다(실행기 오류 길)
- 턴 설정 파일은 그 턴의 claude가 끝난 뒤(`proc.wait()` 뒤, 예외 길 포함, 바깥 `finally`)에만 지운다. 뜰 때 남은 파일은 지우지 않는다: 서비스가 `KillMode=process`라 재시작 뒤에도 claude가 남을 수 있고, 그 claude가 설정을 다시 읽는다면(미실측) 훅과 고정 거부 규칙이 같이 빠지기 때문. 이름이 턴마다 달라 남아도 무해
- Antigravity 턴은 `var/run/agy-settings-<표지>.json`(고정 거부 목록을 `action(target)` 꼴로) · 작업 폴더 `<work_dir>/.agents/hooks.json`의 `agent_dash_gate`(`hook_gate.py --agy`, 환경변수로 주소 · 표지 · 지침)를 쓴다. 세부는 `docs/chat.md`(조각 19)

## 3. 훅 <-> 상황판 문답

### 3.1 소켓

- 리눅스 `unix:<var>/run/hook.sock`, `AF_UNIX`가 없는 PC(윈도우)는 `tcp:127.0.0.1:<임의 포트>`. 상황판에 하나이고 lifespan 시작에서 열고 끝에서 닫는다(파일도 지움). 턴마다 소켓을 열고 닫지 않는다
- 뜰 때 그 자리에 소켓 파일이 남아 있으면 지우고 연다(비정상 종료 뒤. uvicorn 1개 규칙에 기댐). 소켓이 아닌 파일이면 지우지 않고 뜨지 않는다
- 열지 못하면(경로가 리눅스 한도 `sun_path` 108바이트를 넘음 · 권한 등) 뜨지 않는다
- 연 뒤 `chmod 0o600`(서비스 `UMask=0077`과 같은 값을 코드에서도 고정. ACL이 있는 폴더에서도 마스크가 닫힌다. `var/run` 700은 `docs/platform.md`(조각 1))
- PC 시험 가상환경의 파이썬(3.12.9)에는 `socket.AF_UNIX` · `socketserver.ThreadingUnixStreamServer`가 없다. 그래서 PC에서도 가짜 claude -> 실제 `hook_gate.py` -> TCP 소켓 -> 판단 · 기록까지 끝까지 돈다. 리눅스는 늘 유닉스 소켓(시험으로 고정)

### 3.2 질의 · 답

- 질의(훅 -> 상황판): `{"turn": <표지>, "hook": <받은 훅 입력>}`(agy 훅은 `"engine": "agy"`도)을 ASCII JSON 한 줄 + 줄바꿈, 8MiB까지
- 답(상황판 -> 훅): `{"allow": true}` 또는 `{"allow": false, "reason": "…"}` 한 줄, 4KiB까지

### 3.3 `hook_gate.py`(Claude 쪽)

- 맨 앞에서 마감(`time.monotonic()` + 3초)을 잡고 연결 · 보내기 · 받기에 남은 시간만 준다(1바이트씩 흘리는 답에도 3초)
- `code = 2`로 시작해 허용 답이거나 거부 JSON을 stdout에 다 썼을 때만 `code = 0`. 전체를 `try/except BaseException`으로 감싸고 `finally`에서 `os._exit(code)`(`try` 안의 `sys.exit`가 잡혀 뒤집히는 일 없음)
- 답이 `allow`가 정확히 `True`인 사전일 때만 허용. 그 밖(인자 수 · 주소 모양 · stdin이 JSON 사전이 아님 · 8MiB 넘음 · 연결 실패 · 마감 초과 · 빈 답 · 깨진 JSON · 다른 모양 · 4KiB 넘음)은 모두 막힘. stdin 이상은 연결하지 않고 막는다
- 허용: 출력 없이 종료 0(결정 없음). `permissionDecision: "allow"`는 내지 않는다: 훅의 허용은 거부 규칙을 못 넘고, 명시 허용이 자동 판단을 건너뛰게 할 수 있다(미실측). 결정 없음이면 뒤의 고정 규칙 · 자동 판단이 그대로 돈다
- 막힘: stdout에 JSON 거부(`hookSpecificOutput`: `permissionDecision: "deny"` + `permissionDecisionReason`)를 내고 종료 0. stdout을 못 쓰면 이유를 stderr에 적고 종료 2(2026-12-15 확인: 종료 2 방식은 Claude Code가 결과 글 앞에 훅 명령줄(표지 포함)을 붙였음. JSON 거부의 결과 글은 `PreToolUse:Bash hook error: 상황판 규칙 '<이름>'에 막혔습니다: <이유>`)
- 이유: 상황판이 준 글(500자까지) 또는 "상황판에 묻지 못해 막았습니다(꺼졌거나 응답 없음)"
- 막은 호출이 성공 결과로 오면(거부 무시) 턴을 멈춘다(7.1절)

### 3.4 처리기(상황판 쪽)

- `socketserver`의 스레드 서버(리눅스 `ThreadingUnixStreamServer`, PC `ThreadingTCPServer`, `daemon_threads`)를 같은 uvicorn 프로세스 안 스레드로 돌린다. 연결마다 스레드이고 상한은 없다(`ponytail:` 주석: 연결이 2초 안에 끝나고 같은 계정 세션의 고의만 몰리게 할 수 있음, 필요하면 세마포어)
- 처리기 차례(받은 때가 `t0`, `Policy.judge`)
  1. 한 줄 읽기: `t0` + 2초 전체 마감. 8MiB를 넘거나 마감이 지나면 답 없이 닫는다(훅은 막힘으로 받음, 기록 없음)
  2. 표지로 턴 맥락을 찾는다. 모르는 표지(끝난 턴 · 재시작 전 턴 · 위조)는 막힘 답("상황판이 모르는 턴입니다…"), 기록 없음
  3. `tool_use_id`가 글이면 그 턴의 "문의 받음"에 넣는다. 판단 · 기록보다 먼저 해서 기록이 실패해 막혀도 빠짐 헛경보가 나지 않게
  4. 판단(5.1절의 차례) -> 기록(쓰기 잠금은 1초까지 기다림) -> `t0` + 2초가 지났으면 허용 줄을 `deny`(`late`)로 고침(UPDATE 1번) -> 막힘이면 턴 맥락의 "막힘"에 `tool_use_id` · 규칙 · 이름 · 에이전트를 넣음
  5. 판단 예외 · 기록 실패(잠금 1초 초과 포함)면 막힘으로 답하고 턴 맥락의 `fail`로 턴을 멈춘다. 처리기 바깥의 어떤 예외도 막힘 답. 답을 보내다 난 오류는 무시
- 시간: 처리기 2초 < 훅 3초 < Claude Code 5초. 처리기가 2초 안에 답하면 훅에는 약 1초 여유가 있다. 훅 시작이 1초 넘게 걸렸거나(과부하) 답이 나간 뒤 훅이 죽으면 허용 줄로 남지만 그 호출은 실행되지 않는다(안전한 쪽으로 어긋남). 훅이 막은 호출은 `result.permission_denials`에 들어가므로(실측 C5) 그 허용 줄에 "뒤에서 막힘"이 붙고, 중지로 claude가 꺼져 `result`가 없을 때만 허용 줄로 남는다(한계)
- 도구 호출마다 파이썬 시작이 붙는다(`-I -S`). 조각 0 시험 훅은 1번 20 ~ 68ms, `hook_gate.py`의 시간은 미실측
- 턴 진행 · 화면 요청을 막지 않는다
  - 문의는 소켓 스레드에서만 처리하고 전체 잠금(`Runner.lock`)을 잡지 않는다. 쥐는 것은 DB 쓰기 잠금(짧은 쓰기 1 ~ 2번)과, 실패할 때만 세션 잠금(`_fail`). 둘을 겹쳐 쥐지 않는다
  - 화면의 기록 조회는 `def` 경로(스레드 풀)이고 요청마다 따로 연 읽기 연결을 쓴다(WAL이라 쓰기와 서로 기다리지 않음). 쓰기 잠금을 쥐는 곳은 처리기 · 빠짐 줄 · 뒤에서 막힘 표시 · 규칙 바꾸기뿐

## 4. 턴 맥락 · 세션 잇기

- 훅 입력의 `session_id`는 Claude 대화 ID이고 상황판 세션 ID가 아니다. 대화 ID를 쓰지 않는다: 표지는 그 턴의 설정 파일에만 있으므로 그 표지로 온 문의는 그 상황판 세션의 그 턴 것이다
- 첫 턴(대화 ID를 아직 저장하지 않음) · 이어받기 턴(새 `--session-id`) · `--resume` 턴이 모두 같은 길. 하위 에이전트의 `session_id`가 본 대화와 같은지 몰라도 된다
- 턴 맥락(`turns.Runner._turn`이 만듦): `session` · `token` · `proc` · `asked`(문의 받은 호출 ID 집합) · `denied`(막힌 호출 ID -> 규칙 · 이름 · 에이전트) · `active` · `fail`(실패 도우미) · `flow` · `work`(흐름 차례면 붙는 흐름 이름들과 등록 폴더 = 그 세션의 작업 폴더 하나, 5.1절) · `costs`(API 키 턴)
- 차례: `_turn`이 표지를 만들고 턴 설정 파일을 쓴 뒤 claude를 띄우고, 띄운 직후 턴 맥락(`proc` 포함)을 표지 사전 `Policy.turns`에 등록한다(등록 전에 온 문의는 모르는 표지로 막힘). claude가 끝나면(`proc.wait()` 뒤) 세션 잠금 안에서 `active`를 거짓으로 한 뒤 등록을 지운다
- 끝난 턴의 처리기: 등록이 지워져 새 문의는 모르는 표지로 막힌다. 이미 돌던 처리기가 늦게 실패해도 `fail`은 `active`가 거짓이면 아무것도 하지 않는다(다음 턴의 claude · 실패 이유를 건드리지 않음)
- 재시작 전 claude(서비스 `KillMode=process`로 남은 것)의 문의는 모르는 표지라 막힌다. 신원이 맞으면 `docs/platform.md`(조각 1) `recover`가 끈다
- 상황판 밖 claude(터미널)는 이 훅이 없다(사용자 설정만 읽음)

## 5. 판단(`policy_service.py`)

### 5.1 판단 차례

- `Policy.judge`: 모양 검사 -> 흐름 규칙 파일 고장 -> 모르는 agy 도구 -> 켜고 끄는 규칙(`RULES`, 켜진 것만 차례로) -> 그 차례에 붙은 흐름 규칙. 처음 맞은 것으로 막고, 하나라도 막으면 막는다
- 모양 검사(`shape_ok`): `tool_name`이 글, `tool_input`이 사전, 쓰는 칸(`command` · `file_path` · `notebook_path` · `path` · `glob` · `cwd`)이 있으면 글. 아니면 막힘(`bad_input`), 턴은 계속
- 흐름 규칙(`workflows/<흐름>/hooks.json`, 늘 켜짐, 켜고 끄기 없음): 흐름 세션(meta `flow`)의 흐름과 작업 폴더가 `workflows/<이름>/` 안인 흐름의 차례에만 붙고, 이 차례의 등록 폴더(`write_outside`)는 그 세션의 작업 폴더 하나. 규칙 칸은 `RULES`와 같은 모양(`id` · `name` · `tools` · `words` · `check` · `why`, `check`는 `protect` · `only`). 파일이 깨지면 그 흐름 차례의 도구 호출은 모두 막는다(`flow_broken`). 세부는 `docs/yolo_detect.md`(조각 7) · `docs/docs_flow.md`(조각 11)
- 특수 막힘 이름(`SPECIAL`, 화면 까닭 이름과 같음): `bad_input` 입력 모양 검사 · `unknown_tool` 모르는 도구 · `late` 판단 늦음 · `error` 판단 오류(그 턴도 멈춤) · `flow_broken` 흐름 규칙 파일 고장
- 규칙에 걸린 이유 글: "상황판 규칙 '<이름>'에 막혔습니다: <why>. 다른 모양으로 우회하지 말고 막힌 명령과 이유를 답에 적으세요"
- 켜짐 상태는 메모리(뜰 때 `rule_changes`에서 읽음)를 호출마다 본다: 끄면 같은 턴의 다음 호출부터

### 5.2 맞춰 보는 글 · 낱말 나누기

- 규칙 모양(파이썬 사전): `id`(영문, API 경로) · `name`(화면) · `tools`(도구 이름들) · `words`(낱말 · 하위 명령 묶음, 하나라도 맞으면) 또는 `check`(특수 검사 함수) · `why`(화면 설명이자 막힘 이유의 안내)
- 맞춰 보는 글
  - Bash: `command`
  - 파일 도구(Read · Write · Edit · NotebookEdit): `file_path` · `notebook_path`를 훅 입력의 `cwd` 기준으로 이어 `os.path.realpath`로 푼 실제 경로. 2.1.339에는 Grep · Glob · MultiEdit · WebFetch가 없다(`init.tools`). 하위 에이전트 호출의 도구 이름은 `Agent`(시작 이벤트 목록에는 `Task`)
  - Skill: 입력의 `skill`(칸 이름은 미실측)
  - 그 밖(MCP 등): 규칙은 보지 않고 기록 요약에 입력 JSON. Claude 엔진의 모르는 도구 이름(MCP · 하위 에이전트)은 규칙에 안 걸리면 허용
- 명령 낱말 나누기(`segments` · `scan`, `words` 규칙 · `env_read`가 씀): 정규식 대신 한 번 훑는다
  - 줄 잇기(`\` + 줄바꿈) · 따옴표(`'` `"`) · `\`를 지우고(셸처럼 `c"ur"l` · `\curl`이 `curl`이 됨) 토막(`;` `&` `|` `(` `)` 백틱 · `{` `}` · 줄바꿈)과 낱말(빈칸 · `<` `>` · `[` `]` · `,`. `python -c 'run(["curl", …])'`도 낱말로)로 나눈다. 낱말은 경로를 뗀 이름으로 본다(`/usr/bin/curl` -> `curl`). 되돌이가 없어 긴 명령에서도 멈추지 않는다
  - 낱말 하나 규칙: 어느 토막의 어느 자리든 그 낱말이 있으면 걸린다
  - 하위 명령 규칙(`git push` · `pip install` · `npm i` · `uv add` …): 앞 낱말(어느 자리든) 뒤의 옵션(`-`로 시작하는 낱말)을 건너뛴 첫 낱말이 하위 명령이면 걸린다. `git`은 `-C` · `-c` · `--git-dir` · `--work-tree` · `--namespace` · `--config-env` 뒤 한 낱말도 값으로 건너뛴다. `git lfs push`처럼 둘째 하위 명령도 같은 방법. `uv run`은 같은 토막에 `--with`로 시작하는 낱말(`--with=` · `--with-requirements` · `--with-editable`)이 있으면, `npm`은 하위 명령이 `install` · `ci`로 시작하면(`install-test` · `cit` 등, 조각 1처럼 앞부분 맞춤)
  - 그래서 셸 낱말(`do` · `then` · `!` · `{`) · 감싸기(`time` · `command` · `exec` · `stdbuf` · `xargs -r` · `nice -n 5` · `setsid nohup`) · 백틱 · `$(…)` · `find -exec` · `uv run` · `bash -c "…"` · `/usr/bin/…` 어느 모양으로 써도 걸린다. 따옴표 안 글(`echo "kill 1"` · 커밋 메시지 속 `git push` · `kill`)과 같은 이름의 폴더(`cd ~/hf`)가 걸리는 것은 조각 1과 같이 감수한다. `git log --grep push`는 첫 하위 명령이 `log`라 안 걸린다
  - 뒤 낱말을 찾는 규칙(`claude` · `agy` 뒤 옵션 · `uv run` 뒤 `--with`)은 토막마다 그 낱말의 마지막 자리를 한 번 구해 두고 견준다. `git -C git -C …` 같은 옵션 건너뛰기도 오른쪽에서 한 번 구해 O(n)
- `data_ro` · `gpu_env` · `paid_api`의 스크립트 훑기는 따로 셸처럼 나누는 `walk()`를 쓴다(5.4절)

### 5.3 켜고 끄는 규칙 10개

- 모두 기본 켬. 판단 코드는 `policy_service.py`의 `RULES`(정의는 코드이고 DB로 바뀌지 않음, `rules_seed.json` 없음). 아래 예시 · 반례와 "조각 1 모양 대조" 표(5.8절)를 시험 표(`test_gate.py`의 `CAUGHT` · `SPARED` · `SHAPES`)로 고정한다

| `id` · 이름 | 도구 | 걸리는 것(예시) / 안 걸리는 것(반례) | 이유 |
|---|---|---|---|
| `git_push` · git push 막기 | Bash | git 하위 명령 `push`(`git lfs push` 포함): `git push` · `git -C repo push` · `/usr/bin/git push` · `if ! git push; then …` / `git log --grep push` · `git commit -m "fix"` | 푸시는 그때마다 사용자 확인. 조각 1이 못 잡던 `git -C . push`도 잡음 |
| `download` · 내려받기 · 설치 막기 | Bash | 낱말 `curl` · `wget` · `npx` · `uvx` · `hf` · `huggingface-cli`, `pip` · `pip3`의 `install` · `download`(`python -m pip` · `uv pip` 포함), `uv add` · `uv sync` · `uv tool install` · `uv run … --with*`, `npm install*` · `i` · `add` · `ci*` · `it`, `conda` · `mamba install`, git `clone` · `fetch` · `pull`(`git lfs` 같은 셋 포함) / `cat curl.txt` · `my-curl` · `npm test` · `npm run ci` | 내려받기는 그때마다 확인. `uv run`이 잠금 파일대로 스스로 받는 것과 같은 일을 하는 다른 명령(`uv tool run` · `npm exec` · `conda create` · `pnpm add` 등)은 못 봄 |
| `kill_pid` · kill로 프로세스 끄기 막기 | Bash | 낱말 `kill`: `kill 1234` · `kill -9 %1` · `pgrep x \| xargs -r kill` / `pkill` · `killall`(고정 규칙) · `cat skill.md` · `timeout --kill-after=5 9 x`. 커밋 메시지 속 `kill`은 걸림(감수) | 다른 사람 프로세스를 끄지 않게. 자기 작업을 끌 때만 잠깐 끈다 |
| `write_outside` · 등록 안 된 폴더에 쓰기 막기 | Write · Edit · NotebookEdit | 대상의 실제 경로(링크 · `..`를 푼 것)가 등록 폴더(`work_dirs`, 흐름 차례는 그 세션 작업 폴더 하나) 모두의 밖(`os.path.commonpath([경로, 폴더]) == 폴더`로 비교, PC는 `normcase`, 드라이브가 다르면 밖, 풀지 못한 경로도 막음): `/tmp/x` · `~/.claude/skills/x/SKILL.md` · 밖을 가리키는 링크 · 등록 폴더가 `/w/a`일 때 `/w/a-x/f` / 등록 폴더 안, plan 모드(훅 입력 `permission_mode` `plan`)일 때만 `~/.claude/plans/`(계획 파일 자리, 실측 C17) | 다른 작업 폴더를 고치지 않게. 임시 파일도 작업 폴더 안에. 셸 쓰기(`>` · `cp` · `sed -i`)는 못 봄 |
| `paid_api` · 유료 API 부르기 막기 | Bash | 명령 글, 그리고 실행 토막(5.4절)에서 이름이 나온 스크립트(`.py` · `.sh` · `.js` · `.mjs` · `.ts` · `.ipynb`, 일반 파일 1MiB 이하, 8개까지, 노트북은 코드 칸만, 그 토막의 기준 폴더로 찾음)의 내용에서 `api.anthropic.com` · `api.openai.com` · `generativelanguage.googleapis.com` · `ANTHROPIC_API_KEY` · `OPENAI_API_KEY` · `GEMINI_API_KEY` · `GOOGLE_API_KEY` · `import` · `from`의 `anthropic` · `openai` · `google.genai` · `google.generativeai` · `claude_agent_sdk` / `cat x.py` · `cp a.py .` · `find . -name a.py` · `python < a.py`는 내용을 보지 않음 | 유료 API는 사전 승인. 스크립트가 불러오는 다른 모듈 · 파일에서 읽은 키는 못 봄 |
| `env_read` · `.env` 읽기 막기 | Read · Bash | Read 경로(적은 이름 · 실제 경로의 이름) · 명령 낱말의 `.env` · `.env.<무엇>` · 글롭(`cat .env*` · `./.env?`) / `.env.example` · `.sample` · `.template` · `.envrc` | 키가 대화(Anthropic 서버)로 올라가지 않게. 스크립트가 안에서 읽는 것은 그대로, `grep -r KEY .`처럼 이름 없이 읽는 것은 못 봄 |
| `nested_claude` · 세션 안에서 claude · agy 띄우기 막기 | Bash | 낱말 `claude` · `agy` 뒤 같은 토막에 `-`로 시작하는 낱말(이름을 찾기만 하는 읽기 토막 `reads_only`는 뺌. 셸 · 스크립트를 돌리는 토막이 같은 명령에 있으면 빼지 않음), 또는 명령 자리(감싸는 낱말과 그 옵션 값 뒤, `find -exec` 뒤 포함)의 `claude` · `agy`(옵션이 없어도): `claude -p …` · `~/.local/bin/claude --resume x` · `claude '글'` · `echo 글 \| claude` · `timeout 600 claude hi` · `ls \| xargs -I {} claude {}` · `find . -exec claude {} \;` · `claude mcp add …` / `grep -r claude .` · `grep -rn claude --include=*.py .` · `ls claude -la` · `cat ~/.claude/x` · `claude_settings.json` · `which claude` · `command -v claude` | 안에서 띄운 claude · agy는 이 훅 · 막는 명령을 거치지 않고 구독 사용량을 쓴다 |
| `skill_slash` · 막은 슬래시 명령을 Skill 도구로 부르기 막기 | Skill | 입력 `skill`(앞 `/`를 뗌, 대소문자 무시)이 화면에서 막는 슬래시 이름(`turns.blocked_slash`: Claude는 `BLOCKED_SLASH` 23개, Antigravity는 `AGY_BLOCKED_SLASH`)이거나 `mcp__`로 시작: `update-config` · `/loop` · `schedule` · `mcp__x__y` / `review` · `my-skill` | 화면에서 막은 설정 바꾸기 · 비용 · 예약 명령을 모델이 Skill 도구로 부르는 길도 막는다 |
| `data_ro` · data1 ~ data4 쓰기 막기 | Bash | 셸 쓰기의 대상 자리가 `/mnt/data1` ~ `data4` 안(5.5절) | GPU 서버 공용 디스크(다른 사람 자료 · 원본)는 읽기만. 프로그램 안의 쓰기는 못 본다 |
| `gpu_env` · GPU 0 밖 지정 막기 | Bash | 명령과 실행하는 스크립트의 0이 아닌 GPU 지정(5.6절) | GPU 서버는 GPU 0만(다른 GPU는 다른 작업) |

- 근거(2026-12-10 정함, 10.4절): `git fetch` · `pull` · `uv sync`는 `download`로 막고(끌 수 있음), 사용자 범위 설정(`~/.claude/agents` · `skills` · `commands` · `plugins` · `CLAUDE.md`)은 `write_outside`가 파일 도구 쓰기만 막음(셸 쓰기는 못 봄). 잃는 것: 프로젝트 환경 맞추기와 스킬 고치기는 규칙을 잠깐 끄고 함, 자동 메모리 쓰기 막힘(`-p`에서 쓰는지는 미실측), 파일 도구로 `/tmp`에 쓰기 막힘
- `write_outside`가 Claude Code 자체 쓰기를 막는 것: plan 모드일 때만 계획 파일 자리를 예외로 둔다. 계획 파일은 화면에서 볼 수 없어 공통 규칙에 "plan 모드면 계획 전문을 답에 쓴다"
- `paid_api`가 세션이 고른 파일을 상황판이 읽음: 확장자 · 일반 파일 · 1MiB · 8개 제한, 결과는 맞음 여부만(내용을 돌려주지 않음)

### 5.4 셸 나누기 `walk()`(`data_ro` · `gpu_env` · 스크립트 훑기)

- 한 호출에 한 번 나눈 것을 세 곳이 같이 쓴다(`walked`). 다른 규칙은 `segments()` 그대로
- 셸처럼 나눈다(되돌이 없음)
  - 따옴표 · `\` · 줄 잇기를 풀고, 낱말 첫머리 `#`부터 줄 끝은 주석으로 버림
  - 리다이렉트는 대상과 묶음: `>` · `>>` · `>|` · `&>` · `&>>` · `<>` · 대상이 파일인 `>&`가 쓰기. `2>&1`(대상이 숫자 · `-`인 `>&`) · 입력 `<`는 뺌, `->` · `=>`의 `>`는 글자
  - here-doc 본문은 `<<`를 쓴 토막에 붙임. 그 토막이나 뒤에 `|`로 이은 토막이 셸(`bash` · `sh` · `zsh` · `dash` · `ksh`)일 때만 명령으로 봄(`bash <<EOF` · `cat <<EOF | bash`). 구분자 줄이 없는 here-doc(산술 `$((1<<20))` 포함)은 본문 없이 이어 나눔
  - 따옴표 없는 `$( )` · 백틱 · 산술 `$(( ))`은 낱말 한 조각(괄호 3겹까지 짝 맞춤)이고 안쪽 글만 다시 나눔. 작은따옴표 안 · `\`로 막은 백틱은 안 나눔
  - 기준 폴더는 훅 입력의 `cwd`에서 시작해 `cd` · `pushd` · `popd` · `cd -`로 옮기고, `( )`가 끝나면 되돌림(`$( )` 안은 따로 나눠 바깥에 안 번짐)
  - 안쪽 셸 글은 3겹까지 다시 나눔: 명령 자리의 글(`bash -c "…"` · `eval '…'` · `watch '…'`), 셸 뒤 `-c` 값(`find -exec sh -c '…'`), 명령 치환 `$( )` · 백틱의 안쪽 글, 셸로 보내는 here-doc
- 토막(`Seg`): 낱말 · 쓰는 리다이렉트 대상 · here-doc 본문 · 원문 · 기준 폴더 · 겹 · 파이프(앞 토막에서 `|`로 받음) · 실행 토막 여부
- 명령 자리(`command_at`): 앞의 이름=값과 감싸는 낱말(`nohup` · `setsid` · `time` · `exec` · `command` · `env` · `nice` · `timeout` · `xargs` · `bash` · `watch` · `eval` · 셸 제어 낱말 등, 그 옵션 · 옵션 값 한 낱말(`xargs -I {}` · `timeout -s KILL`, 표 `WRAP_VALUE`) · 숫자 값)을 건너뛴 첫 낱말
- 드문 꼴의 한계: `case` 갈래 이름 · 배열 · `[[ =~ ]]` 안의 `claude`는 띄우는 것으로 보아 막고, 옵션 없는 글을 셸에 넘기는 `echo 'claude hi' | bash`는 지나간다
- 실행 토막(`run_seg`): 명령 자리가 실행기(`python*` · `uv` · `bash` · `sh` · `node` · `jupyter` · `source` · `.` · `torchrun` · `accelerate` · `pytest` · `ipython`) · `./…` · `../…` · 스크립트 경로(`scripts/run.sh` · 절대 경로)이거나, 어느 자리든 실행기 이름(`conda run -n x python a.py`. `.` · `source`는 명령 자리만, `python*`은 `python3.12`처럼 이름 전체)
- 스크립트 훑기(`scripts`): 실행 토막에서 이름이 나온 스크립트를 그 토막의 기준 폴더로 찾음(확장자 · 일반 파일 · 1MiB · 8개까지, 노트북은 코드 칸만). `cat ./a.py` · `cp a.py .` · `find . -name a.py` · `python < a.py` · `for f in a.py; do python $f; done`은 안 읽고, `scripts/run.sh` · 절대 경로 실행 · `pytest a.py` · `conda run -n x python a.py`는 읽음

### 5.5 `data_ro`

- 대상 폴더는 상수 `DATA_RO`(`/mnt/data1` ~ `data4`). 셸 쓰기(리다이렉트 · 쓰기 명령의 대상 인자 · `cd` 뒤 상대 경로)의 실제 경로가 그 안이면 막음
- 쓰기 명령은 토막의 어느 자리든 봄(감싸기 · 셸 제어 낱말 · `find -exec` · `xargs` 뒤도). 읽기 토막(`reads_only`: `ls` · `cat` · `head` · `tail` · `wc` · `stat` · `file` · `du` · `cd` · `grep`, 쓰는 옵션 없는 `find`, 읽기 하위 명령의 `git`)은 리다이렉트만 봄. 쓰기 명령 이름이 33개 넘는 토막(비정상)은 낱말 모두를 쓰는 자리로 봄(`ponytail:` 주석, 제곱 시간 방지)

| 자리 | 대상으로 보는 낱말 |
|---|---|
| 쓰는 리다이렉트 | 대상 낱말 |
| `cp` · `install` · `ln` · `mv` | `-t`(묶음 `-rt` · 붙은 값 `-t/x`) · `--target-directory`(`=` 또는 띄어 씀) 값, 없으면 마지막 인자(`ln` 인자 하나면 지금 폴더). `install -d`(묶음 `-dm755` · `-vd`도)는 인자 모두. `mv`는 원본도 지우는 자리 |
| `tee` · `touch` · `truncate` · `mkdir` | 옵션이 아닌 모든 인자 |
| `rm` · `rmdir` · `unlink` · `shred` | 옵션이 아닌 모든 인자(지우는 자리) |
| `dd` | `of=` 값 |
| `sed` | `-i` 묶음(`-Ei` · `-ni` · `-i.bak`) · `--in-place`가 있을 때 파일 인자(스크립트인 `-e` · `-f` 값, 그것이 없으면 첫 인자는 뺌) |
| `find` | `-delete`면 시작 경로(앞의 `-H` · `-L` · `-P` · `-O` · `-D`는 건너뜀)가 지우는 자리. `-fprint` · `-fprint0` · `-fprintf` · `-fls`는 다음 낱말이 쓰는 자리. `-exec` 안 `{}`(낱말 일부 `{}.bak`도)는 시작 경로로 바꿔 위 표대로 |
| `xargs` | 같은 파이프 앞쪽 `ls`(인자 없으면 지금 폴더) · `find`(시작 경로) · `echo` · `printf`의 인자. 사이의 다른 토막(`sort` · `head` · `grep` 등)은 그대로 넘기고, 파이프 머리가 그 밖(`cat 목록`)이거나 파이프가 아니면 받은 글을 모름. `-I X` · `-IX` · `-i` · `--replace[=X]` 자리표는 그 글로 바꾸고, 없으면 끝에 붙여 위 표대로 |

- 대상 낱말은 `os.path.expandvars`(상황판 환경의 `$HF_HOME` 등) -> `resolve(낱말, 기준 폴더)`(실제 경로 · 링크 풀기) -> `DATA_RO` 중 하나의 안이면 막음. 풀리지 않은 셸 변수로 시작하는 낱말(`$OUT/x`)은 모르는 자리로 둠. 지우는 · 옮기는 자리는 조상 폴더도(`rm -rf /mnt`). 한 호출 안에서 같은 대상은 한 번만 풂
- 새로 막히는 예: `echo x > /mnt/data1/a` · `cp a /mnt/data2/b` · `ls | tee /mnt/data4/l.txt` · `mkdir -p /mnt/data2/new` · `sed -i s/a/b/ /mnt/data1/f` · `dd of=/mnt/data1/b` · `cd /mnt/data1/x && rm -rf y` · `find /mnt/data1/x -delete` · `cp a $HF_HOME/x` · `cp -t /mnt/data2 a b` · `bash -c "cp a /mnt/data1/b"` · `cp a /mnt/data1/../data1/b`. 푸는 법: 규칙 화면에서 `data_ro`를 잠깐 끔
- 통과(읽기만): `cp /mnt/data2/a ./` · `setsid nohup python train.py --data /mnt/data2/ds.yaml > log.txt 2>&1 < /dev/null &` · `ln -s /mnt/data2/m.pt ./m.pt` · `cat /mnt/data1/a | head` · `dd if=/mnt/data1/a of=b` · `cd /mnt/data1/x && ls` · `find /mnt/data1 -name x` · `echo 'a -> /mnt/data1/b'` · `cp a /mnt/data10/b`
- 오탐(쓰기가 아닌데 막힘)
  - 쓰기 명령 이름이 인자로 나오고 뒤가 `data` 경로: `echo rm /mnt/data1/x`(토막의 어느 자리든 봄)
  - `touch -r /mnt/data2/ref new.txt`처럼 읽기만 하는 인자가 `data` 안
  - 셸로 넘기는 글(`bash -c` 값 · 큰따옴표 안이나 따옴표 없는 `$( )` · 백틱 · 셸로 보내는 here-doc) 속 줄이 쓰기 명령으로 시작하고 대상이 `data` 경로
  - `ls <data 폴더> | xargs mkdir -p`처럼 `ls`가 이름만 내놓는데 `xargs`가 받은 글을 `ls` 인자(경로)로 봄
  - `data`에서 옮겨 내오기 `mv /mnt/data2/a ./`는 일부러 막음(원본이 사라짐, 고정 거부도 막음)
- 못 보는 것(그대로 지나감)
  - 셸 변수(`D=/mnt/data1; cp a $D/`) · 글롭이 폴더 이름을 가린 경우, `sh -c '…' _ {}`의 위치 인자
  - 다른 프로그램에 넘기는 명령 글: `tmux new -d "cp …"` · `ssh host '…'` · `parallel`(다시 나누지 않음)
  - `xargs`가 받는 글을 모르는 경우: 파이프 머리가 `cat 목록` · `awk` 등이거나 `xargs … < 목록`
  - 프로그램이 스스로 쓰는 것: `python x.py --out /mnt/data1/y` · `tar -C` · `unzip -d` · `git -C … checkout` · `gzip` · `rsync` · 스크립트 안의 쓰기
  - 같은 명령 안에서 만든 링크로 쓰기: `ln -s /mnt/data1/x d && cp a d/b`(판단할 때 링크가 아직 없음)
  - `chmod` · `chown`
- 파일 도구의 `data1` ~ `data4` 쓰기 · `rm` · `mv` 글자 맞춤은 고정 거부 규칙이 그대로 맡는다(5.9절). `session_rules.md`: "셸 쓰기(리다이렉트 · `cp` · `mv` · `tee` 등)의 대상이 그 안이면 막힌다", `frontend/static/arch.js`: `data1 ~ data4 쓰기 막음: 파일 도구(고정 규칙) · 셸 쓰기 대상(상황판 규칙 data_ro)`

### 5.6 `gpu_env`

- 명령 글은 맨 겹 토막마다 봄(here-doc 본문 포함). 읽기 토막(명령 자리가 읽기 목록 · `rg` · `awk` · `echo` · `printf` · `git` · `gh` · `sed` · `egrep` · `fgrep` · `zgrep` · `zcat` · `less` · `more` · `diff` · `patch`, `-exec` 뒤가 그런 `find`)은 빼되, 같은 명령에서 돌리는 스크립트를 쓰는 토막(`cat > x.py <<EOF … python x.py`)과 실행기로 파이프하는 토막(`cat <<EOF | python -`)은 봄
- 그리고 실행하는 스크립트(5.4절 스크립트 훑기, `paid_api`와 같은 훑기). 스크립트는 `#`로 시작하는 줄을 뺌

| 꼴 | 잡음 | 안 잡음 |
|---|---|---|
| 셸 대입 · 키워드 인자 | `CUDA_VISIBLE_DEVICES=1` · `=0,1` · `="2"` · `=$GPU`(`export` 붙어도) · `=${CUDA_VISIBLE_DEVICES:-1}` | `=0` · 빈 값(`CUDA_VISIBLE_DEVICES= python …`) · 값 전체가 자기 참조(`=$CUDA_VISIBLE_DEVICES` · `=${CUDA_VISIBLE_DEVICES:-}`)나 `%s` 하나 |
| 파이썬 대입 | `os.environ["CUDA_VISIBLE_DEVICES"] = "2"` · `= args.gpu` · `= "%d" % args.gpu` · `= "0" if x else "3"`(줄 끝까지) · 자기 값에 덧붙임(`= os.environ.get(…) + ",1"`) · 사전(`{"CUDA_VISIBLE_DEVICES": "1"}`, `update` · `env=`) · `putenv` · `setdefault` | `= "0"`(줄 끝 주석은 뺌), 견주기(`==` · `!=`), 읽기(`.get(...)`), 기록 줄(`print(f"…={os.environ.get('CUDA_VISIBLE_DEVICES')}")`) |
| 지우기(GPU가 모두 보임) | `pop` · `del` · `unset`(여러 이름 중 하나도) · `unsetenv` · `env -u` | |
| `device=` | `device=2` · `device="1"` · `device=0,1` · `device=[0, 1]` · `--device=1` · `device_ids=[0, 1]` · `args.device = 1` · 사전 `"device": 1` · `devices=[1]` | `device=0` · `device=cpu` · `num_devices=2` · `--n-device=1` · `device=0,batch=16` · 개수인 `devices=1` · 글자 그대로가 아닌 값(`device=x1.device`) |
| `cuda:` | `cuda:1` ~ `cuda:9…` | `cuda:0` · `cuda` · 도커 태그(`cuda:12.4.1`) |
| `--device` · `--gpu` 띄어 쓰기 | `--device 1` · `--device cuda:1` · `--gpu 1` · `--gpu-id 1` · `--gpu_ids 1,2` | `--device 0` · `--device cuda:0` · `--gpus N`(개수와 번호가 섞여 안 봄) |
| 함수 호출 | `.cuda(1)` · `.to(1)` · `set_device(1)` · `device("cuda", 1)` | `.cuda()` · `set_device(0)` |

- 새로 막히는 예: `yolo train device=2` · `yolo train device=0,1` · `python t.py --device=1` · `export CUDA_VISIBLE_DEVICES=1 && python t.py` · `os.environ["CUDA_VISIBLE_DEVICES"] = "2"`가 든 스크립트 실행 · `torch.device("cuda:1")`이 든 스크립트 실행. 통과: `yolo train device=0` · `python t.py --device cuda:0` · `CUDA_VISIBLE_DEVICES=0 python t.py` · `grep -n device=1 train.py` · `python t.py --num_devices=2`. 푸는 법: `gpu_env`를 잠깐 끔
- 오탐
  - 스크립트가 인자 값으로 대입: `os.environ["CUDA_VISIBLE_DEVICES"] = args.gpu`는 `--gpu 0`으로 불러도 막힘
  - 스크립트 속 도움말 · 글: `help="예: cuda:1"`, `print("device=1")`
  - GPU가 아닌 `device=1`(카메라 · 소리 장치 번호)
  - 실행하지 않는 실행 토막: `python -m py_compile train.py` · 실행기 이름이 인자로 나온 토막(`echo python a.py`도 `a.py`를 읽음)
  - 명령 글의 줄 끝 주석(`python a.py  # was device=1`), 셸 글 속 찾기(`bash -c "grep device=1 a.py"`), 실행기라 읽기로 안 보는 `perl -pi -e 's/cuda:1/cuda:0/'`
  - 다른 작업 전용 GPU로 일부러 거는 명령(`device=2`)도 상황판 세션에서는 막힘
  - 실측(기존 파이썬 스크립트에 대 봄): 걸린 스크립트의 절반쯤은 실제로 0 밖을 지정한 것(`CUDA_VISIBLE_DEVICES=2` · `=3`), 나머지는 도움말 글의 자리표(`=<GPU>` · `=<n>`) · 변수 대입(`=CVD` · `=sys.argv[1]`) 등
- 못 보는 것: 스크립트가 불러 쓰는 다른 파일 · 설정 파일(`yaml`)의 `device`, 변수로 준 번호(`device=args.gpu`), 9번째부터의 스크립트 · 1MiB 넘는 스크립트, 확장자 없는 스크립트(`bash run`) · `python -m 모듈`, 변수로 준 스크립트 경로(`python $PWD/a.py`), `--gpus N` · 개수인 `devices=N`, `docker --gpus` · `NVIDIA_VISIBLE_DEVICES`
- `CUDA_VISIBLE_DEVICES`가 든 명령은 고정 규칙 `Bash(*CUDA_VISIBLE_DEVICES*)`로도 막히고, 자식 환경변수는 `CUDA_VISIBLE_DEVICES=0` 고정값이다. GPU 0만 쓰는 것은 끌 일이 없어 이 고정 규칙은 켜고 끄기로 옮기지 않는다
- `session_rules.md`: GPU는 0번만 쓴다. `CUDA_VISIBLE_DEVICES=0`이 이미 걸려 있다. 이 변수 이름이 든 명령은 막혀 있고, 명령이나 실행하는 스크립트가 이 변수를 0이 아닌 값으로 바꾸거나 지우거나 `device=1` · `cuda:1`처럼 다른 GPU 번호를 적어도 막힌다. 스크립트가 불러 쓰는 다른 파일까지는 보지 못하니 GPU 번호는 어디에도 적지 않는다

### 5.7 Antigravity 도구

- 설정 칸 `agy_enabled`(기본 `false`, 불리언이 아니면 뜰 때 오류). GPU 서버 실측 전이라 꺼 두고, 실측 날에도 이 칸만 켠다(시험 설정 `conftest.py`만 `true`). 꺼져 있으면
  - `session_router.create`: 엔진이 agy로 정해지면 400(모델만 적어 agy로 정해지는 경우 포함)
  - `Runner.update`: 다른 엔진에서 agy로 바꿀 때만 400
  - `Runner.check_meta` · `session_router.message`: agy 세션에 보내기 400(`message`는 설치 · 로그인 확인(503)보다 먼저)
  - 문구는 모두 `Antigravity는 GPU 서버 실측 전이라 꺼 두었습니다(config agy_enabled)`
  - 있는 agy 세션의 보기 · 이름 · 보관 · 지우기 · Claude로 바꾸기는 됨. 켜진 설정에서는 agy 세션 · 턴이 그대로(`docs/chat.md`(조각 19))
- 모르는 도구(`unknown_tool`, 이름 '모르는 도구', 켜고 끄기 없음): 엔진이 agy이고 받은 도구 이름(바꾸기 전, `normalize_hook`이 `agy_tool`에 남김)이 표(`turns.AGY_TOOL_MAP`) · `turns.AGY_READS` 밖이면 막고 기록. 날 이름 `Bash` · `Write` 등도 표 밖. 자리는 모양 검사 · 흐름 규칙 고장 다음
  - 표의 도구: `run_command` · `write_file` · `write_to_file` · `edit_file` · `replace_file_content` · `multi_replace_file_content` · `read_file` · `view_file`. 그 밖(목록 보기 · 검색 · 브라우저 등)은 막힘
  - 읽기 허용 목록 `AGY_READS`는 빈 채로 시작(실제 이름 미실측). 실측 턴에서 기록의 `unknown_tool` 줄이 실제 이름을 알려 주면 더한다
- 대상 칸이 불분명한 입력: 표의 agy 도구인데 대상 칸(표의 원래 칸 이름 · 바꾼 칸 이름)이 하나도 없거나, 둘 이상이 다른 값이면 `tool_input`을 받은 입력의 JSON 글(300자)로 바꿔 모양 검사(`bad_input`)로 막음. 기록 요약에 받은 칸 이름이 남는다(실측 날 실제 칸 이름을 보려고)
- Claude 엔진의 모르는 도구 이름(MCP · 하위 에이전트)은 그대로 규칙에 안 걸리면 허용

### 5.8 조각 1 모양 대조(옮긴 21줄)

- 조각 1 고정 목록에서 켜고 끌 21줄을 상황판 규칙으로 옮기고 `claude_settings.json`에서 뺐다(훅이 허용해도 거부 규칙은 못 넘어서 남겨 두면 끌 수 없다). 옮긴 21줄은 `test_turns.py`의 `MOVED`: `Bash(*kill *)`부터 `Bash(*huggingface-cli *)`까지 21줄
- 시험 표로 고정한다. 왼쪽 칸은 조각 1도 막던 모양이라 반드시 걸려야 한다

| 조각 1 줄 | 막혀야 하는 모양(조각 1 모양 · 감싼 모양) | 더 잡는 모양 |
|---|---|---|
| `Bash(*kill *)` | `kill 1234` · `setsid nohup kill 1` · `for p in $(pgrep -f x); do kill $p; done` · `time kill -9 1` · `{ kill 1; }` · `` echo `kill 1` `` · `pgrep x \| xargs -r kill`(끝의 `kill`도 조각 1에 걸림, `*` 앞 빈칸은 낱말 경계) | `k\ill 1` |
| `Bash(*git push*)` | `git push` · `/usr/bin/git push` · `cd r && git push` · `if ! git push; then echo x; fi` · `exec git push` · `command git push` · `bash -c "git push"` | `git -C r push` · `git  push`(빈칸 2개) |
| `Bash(*git clone*)` | `git clone u` · `(git clone u)` · `nohup git clone u &` | `git -c k=v clone u` · `git lfs clone u` |
| `Bash(*curl *)` · `Bash(*wget *)` | `curl -O u` · `wget u` · `for u in a b; do curl -O $u; done` · `while read u; do wget "$u"; done < l` · `` echo `curl -s u` `` · `find . -exec curl -O {} \;` · `stdbuf -oL curl u` · `\curl u` | `c"ur"l -O u` |
| `pip` · `pip3`의 `install` · `download` 4줄 | `pip install x` · `pip3 download x` · `python -m pip install x` · `time pip install x` · `uv run pip install x` · `(pip install x)` | `pip -q install x` · `pip  install x` |
| `uv add` · `uv pip install` · `uv tool install` · `uv run --with` · `uvx` 5줄 | `uv add x` · `uv pip install x` · `uv tool install x` · `uv run --with x y` · `uvx ruff` · `cd a; uv add x` · `uv run --with-requirements r.txt x.py` · `uv run --with-editable ./p x.py` | `uv -q add x` · `uv run -q --with x y` |
| `npm install` · `npm i` · `npm add` · `npm ci` · `npx` 5줄 | `npm install` · `npm i x` · `npm i`(끝의 `i`도 조각 1에 걸림) · `npm add x` · `npm ci` · `npx x` · `(cd a && npm ci)` · `npm install-test` · `npm install-ci-test` · `npm cit` | `npm -s install` · `npm it` |
| `hf` · `huggingface-cli` 2줄 | `hf download x` · `huggingface-cli login` · `nohup hf download x &` | - |

### 5.9 고정 거부 규칙

- `backend/claude_settings.json`의 `permissions.deny` 83줄. Claude Code가 훅 뒤에 적용한다(훅 -> 거부 규칙 차례는 2026-12-14 실제 턴으로 확인, 자동 판단 차례는 미실측). 훅에서 겹쳐 보지 않는다. 화면에는 보이지 않고(9.1절) `GET /api/rules`의 `fixed`로만 준다. 바꾸려면 저장소에서 고쳐 배포
  - 적힌 저장소 자리 `/mnt/data0/agent-dash`는 목록을 쓸 때(턴 설정 · agy 설정 · `fixed`) 실제 자리로 바꾸고, 상태 폴더(`AGENT_DASH_VAR`)가 목록에 없는 자리면 그 폴더의 읽기 · 고치기 · 셸 접근 거부 3줄을 더한다(`Policy.deny_rules`)
- 묶음
  - `sudo` · `pkill` · `killall` · `crontab` · `systemctl`
  - 키 · 비밀값 읽기: `Read(...)` 8줄(`~/.ssh` · `~/.claude/.credentials.json` · 상황판 `var/**` · `~/.git-credentials` · `~/.netrc` · `~/.config/gh` · 공용 HF 토큰 두 파일)과 같은 자리의 셸 접근(API 키 파일 `keys/key*` 포함)
  - `ssh` · `scp` · `sftp` · `rsync`
  - `data1` ~ `data4` · 공용 `HF_HOME`의 파일 도구 쓰기와 `rm` · `mv` 글자 맞춤
  - 상황판 자신: `backend/` · `frontend/` · `deploy/` · `tools/` · `ext/` 고치기, 흐름 폴더의 규칙 · 지침 · 화면 · 파이썬 고치기와 `graph.py` · `hooks.json` · `.md` 셸 접근, `.claude/` · `.mcp.json`, 셸로 고치면 바로 듣는 파일 이름 `claude_settings` · `session_rules` · `hook_gate`
  - 3D 미리보기가 실행하는 저장소 밖 생성 코드 두 파일(`docs/pose3d.md`(조각 6))
  - 사용자 서비스 폴더 · `~/.claude/settings.json` · `~/.claude.json`, `env -i` · `env --ignore-environment` · `systemd-run`
  - GPU `CUDA_VISIBLE_DEVICES`(5.6절)
  - 도구 이름 9개: `Monitor`(`command`를 Bash와 같은 셸로 돌리는데 상황판 명령 규칙은 Bash만 봐서, 고정 거부 한 줄로 `command` · `ws` · 고정 규칙 비켜 가기를 한 번에 막음) · `RemoteTrigger` · `CronCreate` · `ScheduleWakeup` · `Workflow` · `PublishPlugin` · `PushNotification` · `SendMessage` · `ShareOnboardingGuide`(`docs/platform.md` 5.4절 나). 이름 규칙 도구는 시작 이벤트 도구 목록에서 빠지고 `ToolSearch`에서도 못 찾는다(2026-12-15 실제 턴)
- `Bash(*hook_gate*)`: 도구 호출마다 실행되는 `hook_gate.py`를 셸(`sed -i` 등)로 고치는 길을 막는다
- 작업 칸 가림 목록(11.1절)은 `Read(...)` 8줄과 맞춘다(`test_masks_cover_settings_read_deny`)

## 6. 기록(`var/dash.sqlite`)

- 표준 라이브러리 `sqlite3`, WAL · `synchronous=NORMAL`(GPU 서버의 저장소 디스크에서 WAL 실측됨)
- 쓰기 연결 1개(`check_same_thread=False`) + 쓰기 잠금 1개(1초까지 기다림, 넘기면 `TimeoutError`). 화면 조회는 요청마다 읽기 연결을 따로 연다
- 뜰 때 DB를 열지 못하거나 `rule_changes`를 읽지 못하면(깨짐 · 권한 · 그 자리에 폴더) 상황판이 뜨지 않는다(기록할 수 없으면 모든 호출이 막혀 뜨는 의미가 없다)

`hook_events`(문의 1번에 1줄, 빠짐도 1줄)

| 칸 | 뜻 |
|---|---|
| `id` | 정수 키(화면의 `after`) |
| `t` | UTC 시각 |
| `session` · `turn` | 상황판 세션 ID · 턴 표지 |
| `agent` | 훅 입력의 `agent_type`(본 대화는 빈 값, agy 턴은 `agy`) |
| `tool` · `tool_use_id` | 도구 이름 · 호출 ID |
| `summary` | Bash는 명령, 파일 도구는 실제 경로, 그 밖은 입력 JSON, 300자 |
| `decision` | `allow` · `deny` · `missing` |
| `rule` | 막힘: 걸린 규칙 `id`(흐름 규칙 포함) 또는 `bad_input` · `unknown_tool` · `late` · `error` · `flow_broken` / 빠짐: `ran`(성공 결과, 실행됨) · `error_result`(문의 없이 오류. 실행됐을 수 있음) |
| `later` | 훅 뒤에서 막힘이면 `denied`, 아니면 빈 값 |

- 색인은 `tool_use_id` 하나(뒤에서 막힘 표시용). 다른 색인은 느려질 때
- `rule_changes`(켜고 끄기 1번에 1줄): `id` · `t` · `rule` · `enabled`(0 · 1). 규칙마다 마지막 줄이 지금 상태, 줄이 없으면 기본값(켬), 코드에 없는 규칙의 줄은 무시. 켜고 끄기가 쓰기 1번이고 바꾼 기록이 곧 상태라 둘이 어긋나지 않는다
- 넣는 글 칸은 모두 `clean()`을 거친다: 짝 없는 서로게이트는 `?`, 제어 문자는 빈칸, 칸마다 길이 제한(sqlite3는 서로게이트가 섞이면 쓰기가 실패한다). 도구 입력 전체(파일 내용 등)는 남기지 않는다
- 허용은 DB에만. 막힘은 대화에도 `gate` 줄로 보인다(7.2절)
- 훅 뒤에서 막힘: 흐르는 `system/permission_denied`(거부 규칙에 걸린 호출, 실측 C3)는 받자마자, `result`의 `permission_denials` 원소(`tool_name` · `tool_use_id` · `tool_input`)는 결과마다(둘째 `result`의 것도) 이 턴의 같은 `tool_use_id` 허용 줄에 `later='denied'`(`Policy.mark_denied`). 고정 규칙 · 자동 판단이 막은 호출이 여기서 "뒤에서 막힘"이 된다(훅이 막은 호출도 거부 목록에 오지만 허용 줄이 아니라 그대로). 표시가 실패해도 턴은 멈추지 않는다(호출은 이미 실행되지 않았다)
- `tool_result_meta`는 쓰지 않는다: 실측에 값(`refused_by` 등)만 있고 원소의 칸 구조가 없어 흉내 · 시험을 못 한다. 오류인 도구 결과만으로는 막힘과 명령 실패를 가리지 못한다
- 쓰기 실패(디스크 가득 · 잠김): 처리기에서는 그 호출을 막고 턴을 멈춘다. 빠짐 줄 쓰기 실패는 읽기 스레드의 예외라 claude를 끄고 턴 실패
- 자동으로 지우지 않는다. 지우는 법(서비스를 멈추고 `var/dash.sqlite*`를 지움, 켜고 끄기도 기본값으로 돌아감)은 `docs/usage.md`. DB가 계속 커지는 것은 1GB에서 다시 본다

## 7. 훅 빠짐 감지 · 막힘 줄

### 7.1 빠짐 감지(`turns._check_results`)

- `_read_events`가 `assistant`의 `tool_use`를 `id -> (이름, 입력)`으로 모으고, `user`의 `tool_result`마다 그 결과 줄을 기록하기 직전에 본다
  - 턴 맥락의 "막힘"에 있음: `gate` 줄(`id` · 도구 · 요약 · 규칙 · 규칙 이름 · 에이전트)을 적는다. 읽기 스레드가 적으므로 늘 도구 호출 줄 뒤 · 결과 줄 앞에 온다. 그런데 결과가 성공이면 거부가 무시돼 실행된 것: `_fail`("상황판이 막은 도구 호출이 실행됐습니다: … 턴을 멈췄습니다(훅 거부가 무시됨, Claude Code 버전 · 설정 확인)")
  - "문의 받음"에 없고 결과가 성공(`is_error`가 참이 아님): 훅을 거치지 않고 실행됐다. `missing`(`ran`) 줄 -> `_fail`("훅을 거치지 않은 도구 호출이 실행됐습니다: <도구> <요약>. 턴을 멈췄습니다(설정 · 훅 상태 확인)"). 그 호출은 이미 실행됐다(한계)
  - "문의 받음"에 없고 결과가 오류: 묻기 전에 막혔거나(입력 이상 · 8MiB 넘음 · Claude Code가 훅보다 먼저 막음) 입력 검사로 끝났을 수 있다. 훅이 빠졌다면 실행된 뒤 실패한 호출일 수도 있다(0이 아닌 종료 코드의 Bash도 오류 결과, 1.2절). `missing`(`error_result`) 줄만 남기고 턴은 계속, 대화에는 줄을 넣지 않는다
- Antigravity 턴도 같은 규칙으로 본다(`agent` `agy`)
- 차례에 경쟁이 없다: 도구는 훅이 끝난 뒤에야 돌고, 처리기는 답하기 전에 "문의 받음"과 "막힘"을 채운다
- 잡는 것: 설정 파일이 깨져 훅이 통째로 빠짐(실측 C16, 경고 없음) · 훅 끄기 · 턴 도중 설정을 다시 읽어 훅이 사라짐 · 조직 설정이 사용자 훅을 막음
- 헛경보: 훅이 안 도는 내장 도구가 성공 결과를 내면 매 턴 멈춘다. 실측 C6에서는 ToolSearch · MCP 도구 · Agent · 하위 에이전트의 Bash가 모두 훅을 거쳤고 훅 입력 `tool_use_id`가 스트림 호출 ID와 11/11 같았다. 다른 도구가 보이면 감지에서 빼는 목록을 한 줄로 만든다(지금은 없음). 하위 에이전트의 도구 호출 · 결과도 스트림에 와서 감지 안이다
- 끝난 턴 뒤의 문의는 4절대로 막힌다

### 7.2 막힘 줄 · 화면

- 진행 흐름(세션 SSE)에 더하는 것: `gate` 줄 -> `view()`가 `{"k":"gate","id","tool","brief","rule","name","agent"}`. 빠짐(성공 결과)은 기존 `error` 줄로 보인다. 새 연결은 없다
- 대화: `gate`는 빨간 줄 "막힘: <규칙 이름> · <도구> <요약>"(하위 에이전트면 이름도). 같은 `id`의 도구 카드를 "막힘(<규칙 이름>)"으로 표시하고, 뒤에 오는 결과는 그 표시를 바꾸지 않는다. 턴 끝의 `end.denied`는 이미 막힘 줄을 낸 `id`를 뺀다(빨간 줄 두 번 막음). `view()`는 하위 에이전트 카드를 그리지 않아 그쪽은 빨간 줄만

### 7.3 `_fail()` 차례

- 세션 잠금 안에서 턴 맥락이 `active`이고 아직 `fail_reason`이 없을 때만 `fail_reason`을 적음(아니면 바로 돌아감) -> `_kill(그 턴의 proc)` -> 오류 줄(`OSError`는 무시). 끄기를 기록보다 먼저 하는 것은 `stop()`과 같은 이유(기록이 실패해도 꺼지게)
- 시작 이벤트 검사 · 빠짐 · 거부 무시 · 처리기 실패가 같이 쓴다. 턴 스레드는 claude가 끝나면 `fail_reason`이 있으니 "실패"로 끝낸다

## 8. 규칙 변경 · API

### 8.1 규칙 변경 · 알림

- `POST /api/rules/{id}` -> 한 쓰기 잠금 안에서 `rule_changes`에 한 줄 쓰고 메모리 상태를 바꾼다(`Policy.set_rule`. 쓰기 실패면 503, 상태 그대로. 동시에 바꿔도 지금 판단과 재시작 뒤 상태가 같다) -> 모든 세션의 다음 호출부터
- `GET /api/sessions`(보이는 탭만 15초)에 `gate` 칸: `off`(꺼진 규칙마다 `rule` · `name` · `t`) · `last`(마지막 변경의 `id` · `t` · `rule` · `name` · `on`, 없으면 `null`). 메모리에서 만들어 조회마다 DB를 읽지 않는다
- 화면: 꺼진 규칙이 있으면 경고 줄 "꺼진 규칙: <이름>(<끈 시각>) · …"(켜면 사라짐). 화면을 연 뒤 `last.id`가 커지면 대화 칸의 흐린 줄 "규칙 바뀜: <이름> 끔 · 켬(시각)"(`ko-KR` 지역 시각). 다른 기기 · 탭에서 바꾼 것도 15초 안에 보인다

### 8.2 API

- 모든 경로가 `Guard`(Host · 쓰기 요청의 Origin · 본문 크기 · 쿠키, `docs/platform.md`(조각 1))를 지나고, `/api/*`는 `cache-control: no-store`

| 경로 | 요청 | 응답 | 오류 |
|---|---|---|---|
| `GET /api/rules` | - | `rules`: `id` · `name` · `tools` · `why` · `on` · `changed_t` / `fixed`: 고정 거부 규칙 글자 목록(읽지 못하면 빈 목록) / `flows`: 흐름마다 `flow` · `broken` · `rules`(`id` · `name` · `tools` · `why`) | 401 |
| `POST /api/rules/{id}` | `{"on": 참 · 거짓}`(pydantic `StrictBool`: `"false"` · `0`이 참 · 거짓으로 바뀌어 엉뚱하게 꺼지지 않게) | 200 `{"id", "on"}` | 401 · 403(Origin) · 404 없는 규칙(흐름 규칙도) · 422 · 503 기록 실패(상태 그대로) |
| `GET /api/hook-events` | `after`(0 ~ 2^63 - 1, 넘으면 SQLite 바인딩이 `OverflowError`라 422) · `session`(32자 16진수) · `decision`(`allow` · `deny` · `missing` · `problem`) · `limit`(1 ~ 500, 기본 200) | `events`: `id` · `t` · `session` · `turn` · `agent` · `tool` · `summary` · `decision` · `rule` · `later`(칸 10개), 새것부터 | 401 · 422 · 503 읽기 실패 |
| `GET /api/sessions` | - | `docs/chat.md`(조각 2) 칸 + `gate` | `docs/chat.md` 그대로 |

- `decision=problem` = `decision IN ('deny', 'missing') OR later = 'denied'`(막힘 + 빠짐 + 뒤에서 막힘). `deny`에는 뒤에서 막힘이 들어가지 않는다
- `{id}`는 `RULES`에서 찾기만 한다(없으면 404)
- 세션 이름 · 규칙 이름은 기록 조회 응답에 붙이지 않는다: 화면이 세션 목록과 규칙 목록을 이미 가진다(목록에 없는 세션은 ID 앞 8자)

## 9. 화면

- 근거(2026-12-17): 작업 · 기록 · 규칙 화면은 꼭 필요한 기능만 남긴다. 기록은 '문제만' 기본 · 세션 고르기 뺌, 메뉴는 작업 · 규칙 · 기록 셋 그대로
- 왼쪽 메뉴 "규칙"(`#rules`) · "기록"(`#log`)은 같은 화면(`scr-rules`)의 `<details id="rules">` "규칙 · 기록"을 펼쳐 한쪽만 보인다(`frontend/static/shell.js`). 규칙 · 기록 칸 코드는 ES 모듈 `rules.js`(정적 검사 대상), 막힘 줄 · 꺼진 규칙 경고 · 바뀜 알림은 `main.js`
- 모두 `textContent`로만 넣는다(요약 · 이유 · 이름은 세션이 만든 글). 인라인 · 외부 주소 없음. 확인 창은 `ask()`(`docs/ui.md`)

### 9.1 규칙(`#rules`)

- 켜고 끄는 규칙: 줄마다 이름 · 이유 한 줄 · 오른쪽 스위치(`input.sw`, `role="switch"`). 꺼진 규칙은 이름 옆에 "꺼짐 · 바꾼 시각" 배지
- 끌 때 확인 창 "'<이름>'을 끌까요?" / "모든 세션의 다음 도구 호출부터 이 규칙 검사를 하지 않습니다(고정 규칙 · 자동 판단은 그대로)"(확인 단추 `끄기`, 위험 표시). 켤 때는 바로. 실패하면 스위치를 되돌린다(오류 줄은 `post`가 적음)
- 흐름 규칙 파일이 고장 나면 빨간 줄 "흐름 규칙 고장(<흐름>): 이 흐름의 턴 · 실행은 시작하지 않고 도구 호출은 모두 막습니다. <이유>"
- 뺀 것: 고정 거부 규칙 목록 · 흐름 규칙 설명 줄 · 규칙마다 붙던 도구 이름. 모두 화면에서 바꿀 수 없고 저장소에 있다. 서버 `/api/rules`는 그대로 준다

### 9.2 기록(`#log`)

- 거르기 칩: 문제만(막힘 + 빠짐 + 뒤에서 막힘, 처음) · 막힘 · 전체. 바꾸면 비우고 처음부터. 세션 고르기는 뺐다
- 줄: 결과 배지 · 무엇(요약, 굵게) · 시각 / 도구 · 까닭 · 세션 이름(작고 흐리게)
  - 넓은 화면은 한 줄(배지 · 무엇 · 도구 · 까닭 · 세션 · 시각), 좁은 화면(760px 이하)은 두 줄
  - 줄마다 칸 폭을 같이(`#ev-list` grid + `.ev` subgrid): 무엇 · 시각이 세로로 맞는다
  - 넘치면 줄임, 마우스를 올리면 전체(시각은 월. 일. 시:분)
  - 시각: 오늘 = 시:분, 어제 = 어제 시:분, 그 전 = 월. 일. 시:분(`model.js` `clockLabel`)
  - 결과 배지: 막힘 빨강 · 빠짐 노랑 · 뒤에서 막힘 노랑 · 허용 회색
  - 까닭: 걸린 규칙 이름 · 특수 막힘 이름(5.1절), 빠짐은 "훅 없이 실행됨"(`ran`) · "문의 없이 오류(실행됐을 수 있음)"(`error_result`). 도구는 하위 에이전트 · agy면 `<도구>(<에이전트>)`. 목록에 없는 세션은 ID 앞 8자
- 2초마다 `after`로 새 줄만 받기 · 최근 200줄 · 펼쳐 있고 탭이 보일 때만 받기(진행 흐름(SSE)을 더 열지 않아 한 주소 6개 한도에 닿지 않는다). 칸을 열 때 규칙 이름표를 먼저 받고 기록을 받는다
- 열어 둔 화면은 받은 마지막 번호 뒤의 새 줄만 받아, 이미 지나간 허용 줄이 나중에 '뒤에서 막힘'이 되면 다시 열 때 보인다

### 9.3 작업(`#jobs`)

| 칸 | 내용 |
|---|---|
| 거르기 줄 | 칩 셋 `전체` · `실행중` · `실패 · 중단`(수 붙음, `실패 · 중단`은 실패 · 중단됨 · 취소됨), 오른쪽에 격리 경고 칩(격리 꺼짐 · bwrap 없음일 때만) |
| 목록 | 누를 수 있는 목록(배지 · 이름 · 시각, 8개씩 더 보기) |
| 상세 | 배지 · 이름 · [취소](도는 것만) / 메타 줄 / 진행 막대 · 메시지 / 결과 파일 / 출력 |

- 메타 줄: 시작 시각 · 걸린 시간 · 종료 코드(0이 아닐 때) · 이유 · 격리 꺼짐
- 결과 파일: 탐색기 목록(맨 위 파일은 줄, 폴더는 개수 · 합계 크기를 단 접는 줄). 도구가 돌려준 결과 JSON 원문은 보이지 않는다
- 뺀 것: 자원 칩(실행 중 · CPU · GPU), [새로고침](목록은 15초, 고른 작업은 1초마다 받음), '끝' 거르기(끝난 것은 전체에서 새것부터), 결과 JSON 원문, 메타 줄의 도구 id · GPU/CPU · 스레드
- 작업 실행기 자체는 `docs/jobs.md`(조각 5)

## 10. 안전장치

### 10.1 실패하면 막는 길

- 설정이 깨져 훅이 빠지면 첫 성공 호출 1번 뒤 멈춘다. 아래 "막힘"은 `hook_gate.py`의 막힘(JSON 거부 + 종료 0, stdout을 못 쓰면 종료 2)을 말한다

| 실패 | 어떻게 막히나 | 시험(PC는 TCP, 리눅스는 유닉스) |
|---|---|---|
| 상황판이 꺼짐(프로세스 죽음 · 재시작 중) | 소켓에 듣는 곳이 없어 연결 실패 -> 막힘 | 닫은 포트, 듣는 곳 없는 소켓 파일(리눅스에서만) |
| 소켓이 없음 | 연결 실패 -> 막힘 | 없는 경로(리눅스에서만) |
| 끝난 턴 · 재시작 전 턴 | 모르는 표지 -> 막힘 답 | 끝난 턴의 표지로 훅 스크립트를 돌림 |
| 시간 초과 | 훅 3초 전체 마감 -> 막힘. 스크립트가 멈춰도 Claude Code 5초 + `onFailure`(실측 C5) | 답하지 않는 서버 · 1바이트씩 흘리는 서버(4초 안에 막힘), 판단 늦춤(처리기 마감 0.3초 + 0.6초 지연) |
| 깨진 답 | `allow`가 정확히 `True`인 사전만 허용 | 쓰레기 · `{"allow":"true"}` · `{"allow":1}` · `[]` · `null` · 빈 답 · 4KiB 넘는 줄 |
| 훅 스크립트 예외 | `code = 2`로 시작, `finally`에서 `os._exit(code)` | 인자 수 · 주소 모양 · stdin 이상(JSON 아님 · 배열 · 8MiB 넘음) · 내부 예외 · stderr를 닫은 채, 변형 시험 |
| 스크립트를 못 돎(문법 오류 · 파이썬 없음, 종료 1 · 127) | `onFailure: "block"`이 막음(실측 C5) + 꼬리 `\|\| exit 2`가 2로 바꿈(훅은 `/bin/sh -c`, C6) | 종료 1 스크립트: 꼬리 있음 -> 종료 2로 막힘 · 꼬리 없음 -> `onFailure`로 막힘(`… blocking because onFailure is "block"`). 둘 다 턴은 계속, 기록은 `missing`(`error_result`) |
| 훅이 신호로 죽음 · 5초 초과 | `onFailure: "block"`(실측 C5) | 가짜의 `onFailure` 흉내(실측대로)로 막히고 턴은 계속 |
| 상황판 쪽 판단 예외 · 기록 실패 | 막힘 답(`finally`), 턴도 멈춤 | 판단 예외 · DB `OSError` · DB와 세션 기록이 함께 `OSError`(claude가 꺼지는지) |
| 판단이 늦음 | 2초가 지나면 `deny`(`late`)로 고쳐 막힘 답. 훅은 3초에 이미 막음 | 처리기 마감 0.3초 + 허용 판단 0.6초 지연 -> 막힘 · DB가 `deny`(`late`) · 턴은 계속 |
| 설정 파일이 깨짐 | 저장소 `claude_settings.json`이 깨지면 상황판이 안 뜨고 도는 중이면 턴을 받지 않음(503), 턴 설정 파일을 못 쓰면 claude를 안 띄움, Claude Code가 훅을 빼면(깨진 `--settings`, 실측 C16) 빠짐 감지가 첫 성공 결과에서 멈춤(그 1번은 실행됨) | 깨진 파일 · `hooks` · `disableAllHooks` 칸이 든 파일로 턴 거절 · 시작 실패, 쓰기 실패 끼움, `ignore_hooks` |
| DB를 못 엶 | 상황판이 안 뜸 | 깨진 DB 파일 · DB 자리에 폴더 |
| 훅 거부가 무시됨 | 막은 호출이 성공 결과로 오면 턴 실패(7.1절) | - |

### 10.2 유지하는 안전장치(`docs/platform.md`(조각 1) · `docs/chat.md`(조각 2))

| 안전장치 | 이 기능에서 |
|---|---|
| Host · Origin 검사 | 쓰기 경로 `POST /api/rules/{id}`도 Origin을 본다(경로 표 시험이 새 경로까지 돈다). 훅 문답은 HTTP가 아니라 `Guard` 밖이고, 지키는 것은 700 폴더 · 소켓 600 · 표지 |
| 본문 크기 제한 | 그대로(새 본문은 수십 바이트). 훅 문답은 질의 8MiB · 답 4KiB |
| 쿠키 입장 | 새 `/api/*` 모두 쿠키 필요, `PUBLIC`은 늘리지 않음 |
| ASCII JSON 기록 | `gate` 줄은 `Session.add` 그대로, 턴 설정 파일 · 문답도 ASCII, DB 글 칸은 `clean()` |
| CSP · 글자로만 | 인라인 · 외부 주소 없음, `textContent`만. `rules.js`는 같은 출처 ES 모듈이고 정적 검사 대상 |
| 시작 이벤트 검사 | 그대로(실패 도우미 `_fail()`만 같이 씀, 끄기를 기록보다 먼저로) |
| 기록 실패 처리 | 처리기의 DB 실패 = 그 호출 막음 + 턴 실패, 턴 설정 파일 쓰기 실패 = claude를 띄우지 않음 |
| 자식 환경변수 허용 목록 | 그대로. 훅은 claude의 환경(허용 목록)을 물려받고 `-I`로 `PYTHON*`을 무시 |
| uvicorn 1개 | 소켓 · 처리기는 같은 프로세스의 스레드. 뜰 때 남은 소켓 파일을 지우는 것은 이 규칙에 기댄다(2개가 뜨면 앞 프로세스의 턴은 모르는 표지로 모두 막힘) |
| 재시작하면 중단됨 | 그대로. 재시작 전 claude의 문의는 모르는 표지로 막히고 `recover`가 끈다 |

### 10.3 위험과 막는 법

| 위험 | 막는 법 |
|---|---|
| 훅이 통째로 안 돎(설정 깨짐 · 훅 끄기 · 다시 읽기 · 조직 설정) | 빠짐 감지가 첫 성공 결과에서 턴을 멈춘다(그 1번은 이미 실행됨), `disableAllHooks: false` |
| 종료 1 · 127이 통과됨 | `onFailure: "block"`이면 막힘(실측 C5). 겹으로 꼬리 `\|\| exit 2` + `os._exit` |
| 실패를 허용으로 받음 | 10.1절 전부와 변형 시험 |
| 늦은 답이 기록과 어긋남 | 처리기 2초 마감, 넘으면 `deny`(`late`)로 고침 |
| 끝난 턴의 처리기가 다음 턴을 건드림 | 턴 맥락의 `active` + 그 턴의 proc에만 `_fail` |
| 옮긴 21줄이 훅에만 기대게 됨 | 조각 1과 같은 범위로 맞추고 모양 대조 표로 고정. 훅이 빠지면 첫 성공 호출 1번은 뚫림(1.2절) |
| 같은 계정의 세션이 거짓 질의 · 상황판 토큰을 읽어 규칙을 끔 | 막지 못한다(보안 경계 아님). 표지는 턴 설정 파일로 세션이 알 수 있다. 표지 없이는 기록을 어지럽히지 못하고, 규칙 변경은 기록 · 경고 줄 · 알림으로 보인다 |
| 다른 사용자가 소켓에 붙음 | `var/run` 700 · 소켓 `chmod 0o600` · 서비스 `UMask=0077`, 배치 때 `getfacl`로 다른 사용자 권한이 없는지 확인 |
| PC TCP 포트에 다른 프로그램이 붙음 | `AF_UNIX`가 없을 때(PC 시험)만 쓰고, 모르는 표지는 막힘 · 기록 없음. 리눅스는 유닉스 소켓임을 시험으로 고정 |
| 문의가 몰려 스레드가 늘어남 | 연결마다 2초 전체 마감이라 오래 못 버틴다. 상한은 두지 않음(3.4절) |
| 도구 호출마다 느려짐 | `-I -S`로 파이썬 시작을 줄인다 |
| 긴 명령에서 판단이 멈춤 | 정규식 대신 한 번 훑는 낱말 나누기 · `walk()`, 10만 자 명령 1초 시험(`test_long_commands_are_fast`) |
| 기록 칸에 세션이 만든 글(HTML · 제어 문자 · 서로게이트) | 모든 글 칸 `clean()`, 길이 제한, `textContent` |
| 셸로 `hook_gate.py` · 설정 파일을 고침 | 고정 거부 `Bash(*hook_gate*)` · `claude_settings` · `session_rules`(5.9절) |

### 10.4 정한 것

- 먼저 정한 것 2가지: (1) 기본 규칙 표(5.3절 근거 줄) (2) 조각 0의 확인 호출에 더하기(C5 훅의 종료 1 경우 · 셸로 도는지, 깨진 `--settings` 1회(C16), plan 모드 계획 파일 쓰기 1회(C17))
- 기본값으로 둔 것: 상황판 소켓 하나 + 턴 표지, PC 시험은 TCP(`AF_UNIX`가 없을 때만), 꼬리 `|| exit 2`, 켜고 끄기는 모든 세션 공통, 끌 때만 확인 창, 허용도 모두 기록, 기록은 자동으로 지우지 않음, 빠짐은 성공 결과만 턴을 멈춤, 규칙 정의는 코드, 기록 칸은 열려 있을 때만 2초 조회
- 내려받기 없음(표준 라이브러리 `socketserver` · `sqlite3` · `shlex` · `secrets`만)
- Claude Code 동작에 기대는 곳은 넷뿐이다: 훅 종료 코드 · 출력의 뜻(`hook_gate.py` 끝부분) · 훅 설정 항목(`policy.Policy.settings_file`) · 이벤트 모양(`turn_service.py`의 `blocks()` · `_read_events` · `_check_results`) · 가짜(`fake_claude.py`). 동작이 바뀌면 이 자리만 고친다
- 묶음 2(격리 · 규칙)에서 정한 것: `data_ro`는 글 검사부터(bwrap 감싸기는 뒤로), agy는 막아 두고 실측 날을 잡음, 작업 칸은 비밀 자리 가리기만(네트워크는 도구별 확인 뒤), '뒤에서 막힘'을 '문제만'에 넣음

## 11. 작업 칸 격리 보강

### 11.1 비밀 자리 가리기(`jobs.masks`)

- 작업 도구 · 3D 엔진 모두 `jobs.command()`를 불러(`synth_service.py`) 한 곳에서 둘에 걸린다. bwrap이 `--ro-bind / /`라 가리지 않으면 칸 안에서 API 키 · 구독 로그인 · 입장 토큰 · `~/.ssh`가 읽힌다
- `masks(var)`: 아래 자리 중 있는 것만(없는 자리는 bwrap이 못 묶어 뺌), 실제 경로로

| 자리 | 가리는 법 |
|---|---|
| `<var>/keys` · `<var>/run` · `~/.claude` · `~/.ssh` · `~/.config/gh` · `/run/user/<uid>`(사용자 systemd 버스: `systemd-run --user`로 칸 밖 실행) | `--tmpfs <자리> --remount-ro <자리>`(빈 폴더, `/`처럼 칸 안에서도 쓰기 막힘) |
| `<var>/token` · `~/.git-credentials` · `~/.netrc` · `$HF_HOME/token` · `$HF_HOME/stored_tokens` | `--ro-bind <var>/empty <자리>`(빈 일반 파일의 절대 경로, 부를 때마다 비우고 링크는 따라가지 않음. `/dev/null`은 `--ro-bind`의 nodev로 열 때 EACCES. 파일 위에는 tmpfs를 못 올림) |

- `command(…, *, var)`: `var`를 꼭 주는 이름 인자로(빠뜨리면 TypeError). 가림 인자는 `--proc /proc` 뒤, `/var/tmp` · 쓰기 자리 앞. `AGENT_DASH_VAR`가 상대 경로여도 뜰 때 절대 경로로 바꿔 `var/empty`도 절대 경로(bwrap은 작업 폴더 기준으로 찾음)
- 가림은 칸을 띄울 때 있는 자리에만 걸림: 오래 떠 있는 3D 엔진에서 뜬 뒤 생긴 비밀 파일은 다음에 띄울 때부터 가려짐. 칸 밖에서 rename으로 바꾼 파일(`git credential-store`)은 칸 안에서 새 내용이 보임(GPU 서버 실측, 묶음이 옛 파일에 남음). 상황판 `var/token`은 처음 한 번만 만들어 해당 없음
- 목록은 `claude_settings.json`의 `Read(...)` 거부 8줄과 맞춤. 다른 점 셋: `var/**`는 세 자리만(도구가 `var/jobs` · `uploads` · `design` · `docs`를 읽음), `~/.claude`는 폴더째, `/run/user/<uid>`는 더함
- 발표 자료 엄격 칸(`deck.py strict`)은 이미 `var` · 홈이 안 보여 그대로
- 지킬 동작: 쓰기 자리 · 네트워크 · 묶음(scope) · PID 공간 · 환경변수 그대로, bwrap이 없으면(PC · 시험 `bwrap: null`) 명령 그대로, 가린 자리 밖 `var` 읽기 그대로
- GPU 서버 실측(반영 전, 읽기만): 실제 `var` · 홈 · `HF_HOME`으로 만든 가림 인자로 bwrap 종료 0, 가린 자리 모두 비어 보임(HF 토큰 파일 포함), 칸 안 `systemd-run --user` 실패

### 11.2 발표 자료 `deck.pptx` 링크 거부(`tools/docs/deck.py`)

- `run_build()` 끝: `deck.is_symlink()`이면 `(None, "deck.pptx가 링크입니다(sys.argv[1] 경로에 파일로 저장)")`. build.py가 `deck.pptx`를 칸 밖 pptx로 가는 링크로 두면 칸 밖 `deck.py`가 그 파일을 열어 장 글 · 장 그림을 이 프로젝트로 옮기는 길을 막는다
- 검사 뒤 바꿔치기 없음: 엄격 칸은 `--unshare-all` · `--die-with-parent`라 `subprocess.run`이 돌아오면 칸 안 프로세스가 없다
- 파일로 저장한 `deck.pptx`의 결과 줄 · 산출물은 그대로. 발표 자료 흐름은 `docs/docs_deck.md`(조각 27)

## 12. 푸시 전 검사(`deploy/check_push.py`)

- 근거(2026-12-18): 푸시 관문부터 만든다(훅 켬 · 이번에 올리는 ref만 검사). 커밋 작성자 메일은 하나로 통일(12.4절)
- 설치 명령 · 걸리는 것의 목록 · 종료 코드는 `docs/usage.md` '푸시 전 검사'. 이 절은 동작과 한계

### 12.1 실행

- `git push`가 훅 `deploy/hooks/pre-push`로 `deploy/check_push.py --pre-push`를 부르고, 0이 아니면 git이 푸시를 멈춘다
- 훅 파일은 그 worktree의 `deploy/check_push.py`를 부르고 결과는 표준 오류로 낸다(git이 푸시하는 worktree 뿌리에서 부름)
  - 검사기가 없거나 `--pre-push`를 모르는 옛 것(조각 35 전)이면, python이 없으면 까닭을 적고 멈춘다. 그 밖에 검사가 못 돌아도 0이 아니라 멈춘다. 옛 검사기가 든 checkout · worktree는 `main`을 받으면 풀린다
  - python은 `python`, 없으면 `python3`
  - 저장소는 LF로 받는다(`.gitattributes`가 윈도우 클론에서도 LF로 풀리게 함. CRLF로 바뀐 훅은 윈도우에서는 돌지만 리눅스에서는 끝나지 않고 멈춘다)
- 설치: 공용 `.git/hooks/`에 한 번 복사하면 모든 worktree에 걸림(`core.hooksPath`는 안 씀, worktree에서 `git rev-parse --git-path hooks`는 공용 `.git/hooks`)
- 훅을 끄는 `git push --no-verify` · `core.hooksPath`(`-c`나 저장소 설정)는 쓰지 않는다
- GPU 서버는 받기만 해서 훅을 두지 않는다
- 늘 원래 개체를 본다(`git --no-replace-objects`: 푸시는 `git replace` 대체 내용이 아니라 원래 개체를 올림)

### 12.2 보는 것

- 훅 모드(`--pre-push`): git이 표준 입력으로 넘기는 줄(`<로컬 ref> <로컬 sha> <원격 ref> <원격 sha>`)마다
  - 로컬 sha가 0뿐(지우기): 올라가는 것이 없어 건너뜀
  - 올라갈 원격 ref 이름(`refs/heads/` · `refs/tags/`를 뗀 것)
  - 태그 개체면 사슬을 따라 태그마다 이름 머리 · 만든 사람 · 메시지. UTF-8로 못 읽거나 NUL이 든 메시지는 걸림
  - 끝이 커밋이 아니면(블롭 · 트리) 걸림(검사하지 못함)
  - 커밋: 그 원격의 추적 ref(`refs/remotes/<원격>/*`)에서 닿지 않는 것을 손 모드와 같이 검사(더한 줄 · 파일 이름 · 메시지 · 작성자 · 커미터 · 이진 파일. README 화면 그림 `docs/img/*.png`만 이진 파일 예외)
  - 칸이 넷이 아닌 줄: 걸림(검사하지 못함)
- 다른 세션의 안 올린 브랜치는 보지 않는다. 손 모드(인자 없음)는 모든 로컬 브랜치 · 태그 · HEAD, 기준은 `origin`
- 막는 목록 `deploy/push_block.local.txt`(git 제외): 지금 worktree에 없으면 본 저장소(공용 `.git`의 부모)의 같은 파일. 둘 다 없거나 막을 줄이 없으면 종료 2

### 12.3 비밀값 모양 · 사용자 홈 경로

- 모양: 개인 키 · Anthropic(`sk-ant-`) · GitHub · HF · AWS · Slack · `sk-` 키(OpenAI 등, `sk-ant-`는 Anthropic 칸) · Google API 키 · 사용자 홈 경로
- 홈 경로 걸림: 윈도우 `<드라이브>:\Users\<이름>`(글 속 `\\` · `/` · `\/` 꼴도) · Git Bash `/<드라이브>/Users/<이름>` · WSL `/mnt/<드라이브>/Users/<이름>` · 리눅스 `/home/<이름>` · 맥 `/Users/<이름>` · Claude Code 대화 폴더 이름 `<드라이브>--Users-<이름>-…` · `-home-<이름>-…`
- 안 걸림
  - 이름 첫 글자가 `.` · `<` · `&` · `$` · `%` · `{` · `*` · `…` · `,` · `;` 등인 자리 표시 · 문장
  - 앞이 글자 · 숫자 · `.` · `~` · `-`인 `/home/` · `/Users/`(상대 경로 · 웹 주소의 호스트 뒤), 드라이브 없는 `users/`
- 못 잡음(계정 이름은 막는 목록이 맡음): 경로 중간의 `/home/`(`/var/home/…`) · WSL UNC 경로 · 셸 프롬프트의 이름 · 한글이나 `\n` 바로 뒤에 붙은 경로와 `sk-` 키
- 시험 글은 이어 붙여 시험 파일 자체가 걸리지 않게 한다

### 12.4 커밋 작성자 메일

- 커밋 작성자 · 커미터 메일은 하나: 전역 git 설정의 메일(`--author` · `-c user.email` 금지). 값은 저장소에 적지 않고 `deploy/push_author.local.txt`(git 제외)에 둔다
- 푸시 전 검사는 작성자 · 커미터 칸에서 그 파일에 적힌 메일과 메일 전체가 같을 때만(대소문자 무시, 앞뒤 공백 무시) 메일을 빼고 본다(`local_list()`가 두 목록을 같은 규칙으로 읽음)
  - 그대로 막는 것: 작성자 · 커미터 이름, 다른 메일, 커밋 메시지 · 파일 내용 · 파일 이름 · 브랜치 이름 · 태그(이름 · 만든 사람 · 메시지)에 든 같은 글
  - 파일이 없으면 허용 없음. 자리 규칙은 막는 목록과 같다: worktree에 없으면 본 저장소의 것, BOM · `#` 주석 · 빈 줄은 건너뜀
- 시험 `test_author_allow_list`(가짜 저장소, 막는 글이 메일 앞부분과 겹치는 경우): 허용 파일이 없으면 작성자에서 걸림 -> 파일에 적으면 통과(BOM · 주석 · 빈 줄 · 대문자 · 앞뒤 공백이 있어도) / 이름에 막는 글이 있으면 걸림 · 다른 메일은 걸림 · 커미터만 다른 메일이어도 걸림 / 그 메일을 커밋 메시지나 파일 내용에 적으면 걸림 / worktree는 본 저장소의 허용 파일을 씀 · 파일을 지우면 다시 걸림

### 12.5 못 막는 것

- 받아 둔 원격 추적 ref가 낡았거나(원격에서 지운 브랜치) 손으로 만든 것: 거기서 닿는 커밋은 다시 보지 않는다(`git fetch --prune` 뒤면 봄)
- 커밋 머리의 `mergetag`(서명 태그를 병합할 때 태그 전문이 들어감)
- 한 번에 ref 약 850개 이상: 윈도우 명령줄 길이를 넘어 푸시가 멈춘다(올라가지는 않음)
- base64 `data:` 그림처럼 글자로 된 이미지

## 13. 시험

### 13.1 가짜 claude의 훅 흉내(`fake_claude.py`, ctl 키는 그 파일 머리말)

| 흉내 | 내는 것 |
|---|---|
| `calls`: `[{"name", "input", "agent"?, "wait_file"?}]` | 호출마다(`wait_file`이 있으면 그 파일이 생길 때까지 10초까지 기다린 뒤) `assistant`(`tool_use`, id `toolu_<n>`) -> `--settings`의 PreToolUse 훅을 실제로 돌림 -> `user`(`tool_result`, 막히면 `is_error` · 이유). `agent`가 있으면 훅 입력에 `agent_id` · `agent_type`, 이벤트에 `parent_tool_use_id` |
| 훅 돌리는 법(실측 C5 · C16) | matcher가 `*` · 빈 값이면 모두, 그 밖은 정규식 전체 맞춤. 훅 입력은 실제 CLI가 주는 칸(`permission_mode` 포함) + `hook_event_name`. 명령은 셸로(PC는 `cmd.exe`), `timeout`초까지. 종료 0 = 통과(JSON 거부 출력이면 막힘), 종료 2 = 막힘(결과 글 `PreToolUse:<도구> hook error: [<명령>]: <stderr>`), 그 밖 종료 · 시간 초과 · 신호로 죽음 = `onFailure: "block"`이면 막힘(`… blocking because onFailure is "block"`), 아니면 통과. 깨진 `--settings`면 훅 없이 돎. 훅이 막은 호출은 `result.permission_denials`에 들어가고 `system/permission_denied`는 없음 |
| `ignore_hooks`: `"ok"` · `"error"` | 훅을 돌리지 않고 성공 결과(훅이 빠진 claude) · 오류 결과(묻기 전에 막힌 호출 흉내) |
| `deny_after`: 도구 이름들 | 훅이 통과시켜도 `system/permission_denied` + 오류 결과 + `result.permission_denials`에 `{"tool_name","tool_use_id","tool_input"}`(고정 규칙 · 자동 판단 흉내, 실측 C3) |
| 받은 설정 적기 | `--settings` 파일 내용을 `calls.jsonl`의 그 호출 줄에 같이 적는다(턴이 끝나면 파일이 지워지므로) |

- `calls`가 없으면 도구 호출이 없다. `tool` 흉내(`docs/chat.md`(조각 2))도 모든 호출(하위 에이전트 안 호출 포함)이 같은 길로 훅을 거친다(감지 제외 목록 없음)
- 가짜의 한계: 도구 ID를 턴마다 `toolu_1`부터 다시 써서, 같은 세션의 뒤 턴에서 앞 턴에 막힌 ID와 겹친 카드가 "결과 없음"으로 남고 뒤에서 막힘 줄도 빠질 수 있다(화면이 막힌 호출을 ID로 기억). 실제 claude는 ID가 겹치지 않아 해당 없음. 출력을 한꺼번에 내서 턴을 멈춘 뒤에도 이미 받은 줄이 이어 보인다

### 13.2 시험 항목(`test_gate.py` 등)

- 훅 스크립트 단위(시험 안의 작은 서버, 스크립트는 하위 프로세스로): 허용 답 -> 종료 0 · 출력 없음 / 막힘 답 -> 종료 0 · stdout JSON 거부(이유 500자까지) / stdout이 닫힘 -> 종료 2 · stderr에 이유. 깨진 답 7가지 · 듣는 곳 없음 · 답하지 않음 · 1바이트씩 흘림(둘 다 4초 안에) · 인자 수(없음 · 꼬리가 인자로 옴) · 주소 모양 · stdin 이상 3가지(이때는 연결하지 않음) · 내부 예외 · stderr를 닫은 채 -> 모두 막힘
- 판단(`decide`만): 규칙마다 5.3절 예시는 걸리고 반례는 안 걸림, 끈 규칙은 안 걸림 / 5.8절 대조 표의 모든 모양이 걸림 / 10만 자 명령(긴 빈칸 · `git -c x` 반복 · 감싸기 반복 · 따옴표 반복 · `claude` 반복 · `uv run` 반복 · 옵션 사이 `git` 반복 · here-doc 표 · 같은 대상 리다이렉트 2.5만 줄 · 닫히지 않은 따옴표 · `--device` 뒤 긴 공백 · 쓰기 명령 이름 2만 개 · 닫히지 않은 `$(` · 백틱 · `$((` · 깊은 괄호)이 1초 안 / `write_outside`: `..` · 상대 경로 + `cwd` · 등록 폴더 안팎 · `/w/a`와 `/w/a-x` · 계획 파일 예외(plan 모드일 때만) / `paid_api`: 실행 토막에서만 · 확장자 · 1MiB · 8개 · 일반 파일만 · `cd x` 폴더 기준(`test_paid_api_reads_run_scripts_only`) / `env_read`: `.env.example` · `.envrc`는 안 걸림, Read는 적은 이름과 실제 경로의 이름을 모두 봄 / `skill_slash`: 막는 이름 · `/` 붙은 이름 · 대문자 · `mcp__`는 걸리고 다른 스킬은 안 걸림 / 모양 검사: `command`가 목록 · `cwd`가 숫자 · `tool_input`이 글 -> `bad_input`(예외 없이)
- `data_ro` · `gpu_env`: `CAUGHT` · `SPARED`의 5.5 · 5.6절 예와 비켜 가는 꼴의 예, `test_data_ro_cwd_and_env`(`DATA_RO`를 임시 폴더로 바꿈: 훅 `cwd` · `$HF_HOME` · `cd` · `pushd` · `popd` · `cd -` · `( )` · `bash -c` 안 `cd`를 따라감, 그 안으로 `cd`한 뒤 풀리지 않은 변수 대상은 통과) · `test_gpu_env_reads_run_scripts` · `test_gpu_env_finds_scripts_by_segment_and_folder`
- agy: `test_agy_unknown_tool_is_blocked`(표 밖 이름 · 날 이름 `Bash` 막힘 · 기록 `("deny", "unknown_tool")` · `ctx.denied`에 들어감, `run_command` 허용, Claude 엔진의 모르는 이름 허용, `AGY_READS`에 넣은 이름 허용) · `test_agy_unclear_input_is_blocked` · `test_turns.py::test_agy_is_off_until_enabled`
- 가짜 claude로 끝까지: `git push` 막힘(오류 결과 · `gate` 줄 위치 · DB `deny`/`git_push`, 턴 `done`) / 한 턴에 두 호출 사이 `git_push` 끄기 -> 둘째 허용 · `rule_changes` 줄, 다음 턴도 허용, 다시 켜면 막힘, 상황판을 다시 띄워도 끈 상태가 남음 / 하위 에이전트의 `git push` 막힘 · `mcp__fake__ping` 허용 기록 / `ignore_hooks` 두 가지 / `deny_after` -> `later='denied'` / 늦은 판단 / 판단 예외 · DB `OSError` -> 턴 `failed` / 끝난 턴의 늦은 처리기 실패가 다음 턴을 건드리지 않음 / 판단을 1.5초 늦춘 동안 다른 요청 · 다른 세션 턴이 늦지 않음(각 0.5초 안) / 신호 · 시간 초과 훅 / 종료 1 스크립트(꼬리 있음 · 없음) / 턴 설정 파일 쓰기 실패 / 깨진 저장소 설정 · 두 훅 칸 · 깨진 DB / 턴 설정 내용(고정 거부 목록이 저장소 파일과 같음 · 옮긴 21줄 없음 · `disableAllHooks` 거짓 · PreToolUse 항목 · 표지 · 꼬리 · 공통 규칙 글, `test_settings_file_parses`) / 턴이 끝나면 설정 파일이 지워지고 그 표지는 막힘, 뜰 때 남은 파일은 그대로 / 두 세션 동시 / 서로게이트 · 제어 문자 정리
- 기록 '문제만': `test_problem_filter_includes_later_denied`(훅 허용 뒤 막힌 줄이 `problem`에 있고 `deny`에는 없음, 그냥 허용 줄은 `problem`에 없음)
- API(`test_rules_api`): 규칙 id 목록(끝에 `data_ro` · `gpu_env`) · 고정 목록 83개, `{"on": false}` 200, `{"on": "false"}` · `{"on": 0}` 422, 없는 규칙 404, Origin 없음 403, 쿠키 없음 401, DB 쓰기 실패 503이고 상태 그대로, 기록 거르기, `limit` 0 · 501 · 모양이 틀린 세션 ID 422, `gate`(`off` · `last`)
- 가림(`test_jobs.py`): `test_bwrap_command_shape` · `test_masks_only_existing` · `test_masks_cover_settings_read_deny` · `test_bwrap_hides_secrets`(리눅스 · bwrap 전용) / 링크 거부: `test_public_docs.py::test_deck_link_refused`(리눅스 전용, 상대 · 절대 링크 둘 다 실패 · 오류 글에 '링크' · `out/`에 pptx · `text.md` 없음)
- 푸시 전 검사(`test_check_push.py`): worktree에서도 본 저장소 목록 · 어디에도 없으면 종료 2 / 새 모양 걸림 · 안 걸림 / `--pre-push`: 올리는 ref만 · 지우기 건너뜀 · 원격 ref 이름 · 태그 메시지 · 칸이 다른 줄 · 원격마다 추적 ref / 태그 사슬 · 태그 이름 머리 · UTF-16 태그 메시지 · 블롭 ref · `git replace` / 실제 푸시(공백 · 한글 폴더 + 임시 bare 원격 + 공용 훅, 본 checkout과 worktree 모두 옛 검사기는 막힘 · 깨끗한 커밋은 올라감 · 걸리는 커밋은 막힘) / `test_author_allow_list`
- 리눅스에서만(윈도우 PC에서 건너뜀, GPU 서버에서 돎): 주소가 `unix:`이고 소켓이 `var/run` 안 · 권한 600 / 남은 소켓은 지우고 열림 · 소켓이 아닌 파일이면 시작 실패 · 200바이트 경로는 시작 실패 / 듣는 곳 없는 소켓 · 없는 경로 -> 막힘 / 링크로 밖에 쓰기 -> `write_outside` · `.env`를 가리키는 링크 읽기 -> `env_read`(`test_link_to_env_is_blocked`) / `test_data_ro_follows_links` / conftest: 소켓 경로가 100바이트를 넘으면 `var`를 `/tmp` 아래 짧은 임시 폴더에
- 변형 시험(하나씩 일부러 깨면 맞는 시험이 실패하는지): 훅 스크립트 예외 -> 허용, `allow is True` -> 참 같은 값, `os._exit` -> `try` 안의 `sys.exit`, 턴 설정의 `onFailure` · matcher `*` · `disableAllHooks` · 꼬리 빼기, 기록 실패 -> 허용, "문의 받음" 표시를 기록 뒤로, 빠짐 감지 끄기, 오류 결과도 멈춤(헛경보 시험이 잡음), 끈 상태 무시 · 턴 시작 때 복사, 토막 나누기에서 백틱 · `{` `}` 빼기, 따옴표 · `\` 지우기 빼기, `git` 옵션 건너뛰기 빼기, `commonpath` -> 앞부분 글자 비교, 실제 경로 풀기 빼기(리눅스), `StrictBool` -> `bool`, `later` 표시 빼기, 마감 확인 빼기, `active` 확인 빼기, 턴 설정 파일 지우기 빼기, `TypeError` 받기 빼기, `after` 위 한도 빼기, 메모리 갱신을 잠금 밖으로, `--with` · `npm` 앞부분 맞춤 빼기, 고정 거부에서 `Monitor` · `Bash(*hook_gate*)` 빼기

## 한계 · 미실측

- 한계
  - 보안 경계가 아니다(1.1절). 같은 계정의 세션은 스크립트 안의 호출 · 셸 쓰기 · 거짓 질의로 비켜 갈 수 있다
  - 규칙은 명령 모양(낱말)으로 본다. 따옴표 안 글 · 커밋 메시지 속 `kill` · `git push`도 걸린다
  - 훅이 통째로 빠지면 빠짐 감지는 첫 성공 결과에서 턴을 멈춘다. 그 호출과, 그 앞에 문의 없이 오류로 끝난 호출(실행됐을 수 있음)은 막지 못한다
  - 중지로 claude가 꺼져 `result`가 없으면, 늦게 막힌 호출이 허용 줄로 남는다(3.4절)
  - `data_ro` · `gpu_env`의 오탐 · 못 보는 것(5.5 · 5.6절), 푸시 전 검사의 못 막는 것(12.5절)
  - 같은 일을 하는 다른 명령은 놓칠 수 있다: `uv tool run` · `npm exec` · `conda create` · `pnpm add` · `gh repo create --push` 등
  - 윈도우에서 실제 claude를 붙이는 것은 지원하지 않는다: PowerShell 도구는 규칙이 보지 않는다(명령 규칙은 Bash만)
  - 작업 칸 가림은 칸을 띄울 때 있는 자리에만, rename으로 바꾼 파일은 새 내용이 보임(11.1절)
  - 기록 DB는 자동으로 지우지 않아 계속 커진다
- 확인됨(실제 claude): 훅 -> 고정 거부 차례와 뒤에서 막힘 표시(2026-12-14, `curl` 훅 막힘 · `systemctl` 고정 거부 뒤 `later` `denied`), 규칙 끄고 통과 · 하위 에이전트의 `curl` 막힘(`agent` `general-purpose`) · 도구 이름 거부(`Monitor` 등이 도구 목록 · `ToolSearch`에서 빠짐) · JSON 거부 결과 글(2026-12-15), Claude Code가 훅보다 먼저 막은 호출(`sleep 40; echo 끝`의 `tool_use_error`)은 `missing` · `error_result`로 남고 턴은 계속
- 미실측
  - `hook_gate.py` 한 번의 시간(`-I -S` 파이썬 시작 포함)과 도구 호출이 많은 턴의 체감
  - GPU 서버 `getfacl var/run` · `var/run/hook.sock`에 다른 사용자의 실효 권한이 없는지
  - 훅 -> 거부 규칙 -> 자동 판단에서 자동 판단의 차례(문서 기준)
  - Skill 도구 입력의 이름 칸이 `skill`인지(`skill_slash`의 전제, `policy.skill` 한 곳. Skill 호출이 있으면 기록 요약(입력 JSON)으로 본다)
  - 턴 도중 서비스 재시작 뒤 남은 claude의 문의가 모르는 표지로 막히는지(대화 원본 `transcript_path`로 확인)
  - 문의 없이 온 오류 결과의 모양: 입력 검사 오류(Edit의 바꿀 글 없음 · 없는 파일 Read 등)가 훅보다 먼저 나는지, 0이 아닌 종료 코드로 끝난 Bash의 결과 글. 둘을 가를 수 있으면 실행 뒤 실패도 빠짐으로 턴을 멈춘다(1.2절). PC의 Claude Code에서는 입력 검사 오류가 `<tool_use_error>`로 감싸져 오고 실패한 Bash는 `Exit code <n>`으로 시작함(버전 미확인)
  - 작업 폴더 `.claude/settings.json`의 훅 · `disableAllHooks`의 키 이름 · 우선순위(안 이기면 `--setting-sources`로 작업 폴더 설정을 뺌)
  - `-p`에서 자동 메모리(`init.memory_paths.auto`)가 Write로 쓰는지(쓰면 `write_outside`에 막힘, 필요하면 예외 한 줄)
  - 훅이 안 도는 내장 도구(성공 결과를 내는 도구가 보이면 감지 제외 목록 한 줄)
  - 턴 도중 설정 파일을 다시 읽는지 · 재시작 뒤 남은 claude가 설정을 다시 읽는지
  - `--settings`가 JSON 글자도 받는지(쓰지 않음, 파일만)
  - `availableModels`가 하위 에이전트 · 스킬에 듣는지(`--model`은 못 막음, 실측 15)
  - Antigravity의 실제 도구 이름 · 칸 이름(`AGY_READS` 빈 채)
  - GPU 서버에서 `test_check_push.py`(PC WSL 우분투 24.04 · git 2.43 · `python3`만에서는 시험 함수를 직접 불러 통과)

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 3 | 거부 규칙 · 차단 기록: 훅 `hook_gate.py` · 턴 설정 파일 · 훅 소켓 문답 · 턴 맥락 · 켜고 끄는 규칙(옮긴 21줄) · 기록 DB · 빠짐 감지 · 막힘 줄 · `_fail` · 규칙 API · 하지 않는 것 · 실패하면 막는 길 | 1 · 2 · 3 · 4 · 5.1 ~ 5.3 · 5.8 · 5.9 · 6 · 7 · 8 · 10 · 13.1 · 13.2 · 한계 · 미실측 |
| 24 | 작업 · 규칙 · 기록 화면 줄이기: 규칙 스위치 줄 · 기록 '문제만' 거르기와 줄 위계 · 작업 칸 거르기 · 메타 줄 · 결과 파일 목록 | 8.2 · 9 |
| 35 | 푸시 관문 보강: `pre-push` 훅 · 이번에 올리는 ref만 · worktree에서도 본 저장소의 막는 목록 · 비밀값 모양 3개 · 대체 개체 무시 · 못 막는 것 | 12.1 · 12.2 · 12.3 · 12.5 · 13.2 |
| 48 | 격리 · 규칙 보강: `data_ro` · `gpu_env` · 셸 나누기 `walk` · Antigravity `agy_enabled` · 모르는 도구 · 불분명한 입력 · 작업 칸 비밀 자리 가림 · '문제만'에 뒤에서 막힘 · `deck.pptx` 링크 거부 | 1.2 · 5.4 ~ 5.7 · 5.9 · 8.2 · 9.2 · 10.4 · 11 · 13.2 |
| 84 | 커밋 작성자 메일 하나로: 작성자 · 커미터 칸 허용 목록 | 12.4 |
