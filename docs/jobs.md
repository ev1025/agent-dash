# 작업 실행기 · 파일

등록표에 있는 도구만 받아 바로 id를 돌려주고, 상황판과 따로 도는 프로세스(bwrap 격리)로 돌린다. 진행 기록 · 취소 · 재시작 정리 · GPU 0 확인 · 결과 파일 받기 · 화면 보기 · 파일 올리기 · 배경 저장소를 맡는다

- 코드: `backend/app/services/job_service.py`(실행기 전부) · `backend/app/api/job_router.py`(HTTP로 바꾸기만) · `backend/app/core/security.py`(`Guard`의 올리기 상한 · PDF 보안 머리) · `backend/app/services/turn_service.py`(`Session` · `kill_proc` · `kill_if_same` · `proc_identity` · `child_env`) · `frontend/static/jobs.js`(작업 칸 · 결과 파일 큰 보기) · `tools/sample/`(시험 도구)
- 시험: `backend/tests/test_jobs.py` · `frontend/tests/jobs.test.mjs` · 가짜 도구 `backend/tests/fake_tool.py` · 가짜 `nvidia-smi` `backend/tests/fake_nvidia_smi.py` · `test_web.py`(경로 표 · 정적 검사)
- 쓰는 곳: 3D 엔진 `docs/pose3d.md`(조각 6 · 8), 2D 생성 `docs/gen2d.md`(조각 10), 흐름 `docs/flows.md`(조각 9), 공공문서 변환 · 발표 자료 `docs/docs_flow.md`(조각 11) · `docs/docs_deck.md`(조각 27)

## 1. 정한 것 · 하지 않는 것

### 1.1 정한 것

설계에서 갈리는 3가지를 아래처럼 정했다

| # | 정한 것 | 내용 |
|---|---|---|
| 1 | GPU 시작 · 비키기 규칙 | GPU 0이 비었을 때만 시작(계산 프로세스 0개 · 사용 메모리 `gpu_idle_mib` 이하), 도는 중 다른 프로세스가 GPU 0에 오면 우리 작업을 바로 끈다(SIGKILL). 늘 떠 있는 상주 프로세스는 config `gpu_resident_mib`로 봐준다(4.2절) |
| 2 | 시험 도구를 운영 등록표에 둘지 | 둔다: `sample_count`(CPU) · `sample_gpu`(GPU 0에 계산 문맥 하나를 n초 쥠) |
| 3 | 거부 규칙 `Edit(//mnt/data0/agent-dash/tools/**)` | `claude_settings.json` 고정 거부 규칙에 둔다(`docs/rules.md`, 조각 3). 잃는 것: 상황판 세션에서 도구를 만들거나 고치지 못한다(이 저장소 작업에서 만든다) |

- 기본값으로 둔 것: 올리기 50MiB(모듈 상수), CPU 자리 8(config), 열어 둔 작업만 1초 조회(SSE 안 씀), 줄 세우지 않음, 작업 · 결과 · 올린 파일 자동 삭제 없음(합성 미리보기만 `forget`), 받기는 끝난 작업의 결과만, 취소는 확인 창, bwrap을 못 찾으면 시작하지 않음(config `bwrap: null`은 격리를 끄는 시험용), 기록 상한 작업당 1만 줄, 목록은 도는 작업 전부 + 끝난 것 50, 파일 목록 200개 + "더 있음"

### 1.2 하지 않는 것

| 하지 않는 것 | 잃는 것 | 다시 볼 때 |
|---|---|---|
| 줄 세우기(자리가 나면 자동 시작) | 거절만. 자리가 나면 다시 건다(학습 큐 409는 흐름이 받아 기다렸다 다시 건다, 4.4절) | - |
| 상황판 재시작을 넘어 살아남는 작업 | 재시작하면 "중단됨" | 범위 밖 |
| 작업 · 결과 · 올린 파일 자동 지우기 | 쌓인다(지우는 법은 `docs/usage.md`). 합성 미리보기 작업만 `Jobs.forget`이 지운다 | 자주 도는 작업이 더 생길 때 |
| 작업 폴더(`work_dirs`)의 파일 받기 | 작업 결과만 받는다 | 필요해질 때(같은 경로 검사로) |
| 올린 파일 지우기 · 이름 바꾸기 · 다시 받기 | 서버에서 직접 | 쌓여 불편할 때 |
| 작업 진행을 진행 흐름(SSE)으로 | 열어 둔 작업은 1초 조회(최대 1초 늦음) | 1초가 모자랄 때 |
| 도구별 CPU 묶기(`taskset` · cgroup) · IPC 나누기(`--unshare-ipc`) | 도구가 규약(스레드 수)을 지킨다고 믿음. 네트워크 끊기는 등록표 `net: false`인 도구만(3.3절) | 도구가 규약을 어길 때 |
| 도구 출력 크기 상한 | 도구가 디스크를 채울 수 있다(우리 코드) | - |
| 세션(Claude)이 작업 결과 읽기 | 고정 거부 규칙(`Read(…/backend/var/**)` · `Bash(*backend/var*)`)이 막는다 | 흐름이 결과를 넘길 때 |

## 2. 등록표

### 2.1 도구 칸

- 등록표는 `job_service.py`의 `tools(cfg)`: 코드의 `TOOLS` 사전 + config로 켜는 항목(2.4절). 화면으로 늘리지 않고, 바꾸려면 저장소에서 고쳐 배포한다
- 요청의 `tool`이 사전의 키와 정확히 같을 때만 받는다. 이름은 `^[a-z][a-z0-9_]{0,31}$`
- 스크립트 · 칸은 코드에 고정, config는 서버마다 다른 경로(실행기 · 기존 코드 폴더)와 켜기만

| 칸 | 뜻 | 규칙 |
|---|---|---|
| `label` | 화면 이름 | 40자 이하 |
| `script` | 실행할 스크립트 | 저장소 `tools/` 안의 절대 경로(시험이 확인) |
| `runner` | 실행기 | 절대 경로 목록. 시험 도구 · 문서 도구는 상황판 가상환경의 파이썬(`sys.executable`). `uv run`은 쓰지 않는다(bwrap 안에서 캐시 · 잠금 파일을 못 쓸 것이다, 미실측) |
| `gpu` | GPU 작업인지 | 참이면 "GPU 확인"(4절)을 거친다 |
| `threads` | 쓰는 프로세스 · 스레드 수 | 1 ~ 8. CPU 자리 셈과 스레드 수 환경변수 |
| `fields` | 설정 칸 | 2.2절 |
| `own` | 작업 칸 목록에서 숨김 | `POST /api/jobs`는 400 "이 도구는 합성 화면에서만 시작합니다". 화면 · 흐름이 `Jobs.start`를 직접 부른다 |
| `fixed` | config에서 오는 고정 칸 | 칸 검사 뒤에 `job.json`에 더한다. 요청에 같은 이름을 넣으면 모르는 칸(400) |
| `queue_gate` | 학습 큐 관문 | 4.4절 |
| `net` | 거짓이면 `--unshare-net` | 기본 참(3.3절) |
| `tmpfs` | 작업마다 빈 `/var/tmp` | 문서 도구의 LibreOffice 통신 파일 자리 |
| `limits` | systemd 묶음 속성 | `MemoryMax=4G` 꼴(3.3절) |

### 2.2 칸 종류 · 검사

- 공통: `label` · `default` · `optional`
- 칸 검사(`check_fields`, 시작할 때, 어긋나면 400)
  - 모르는 칸은 400 / 빠진 칸은 `default`로 채우고, `default`도 `optional`도 없으면 400. `optional` 칸을 보내지 않으면 `job.json`에 `null`(값으로 `null`을 보내면 400)
  - 400 문구는 고정 글과 등록표의 칸 이름만 쓰고 받은 칸 이름 · 값은 되돌리지 않는다(짝 없는 서로게이트가 든 값이 오류 응답을 깨지 않게)
- 값은 작업 폴더의 `job.json`(칸 값 객체, 띄우기 전에 한 번 씀)으로만 넘긴다. 명령줄에 넣지 않아 인자 주입이 없다

| 종류 | 규칙 | 바뀌는 값 |
|---|---|---|
| `int` | `bool`이 아닌 정수, `min` ~ `max` | 그대로 |
| `float` | `bool`이 아닌 수, `min` ~ `max`(본문의 `NaN` · `Infinity` · `1e999`는 범위 비교에서 걸림: 파이썬 `json.loads`가 받아 들인다) | 그대로 |
| `bool` | `true` · `false`만 | 그대로 |
| `choice` | `options` 목록의 글자만 | 그대로 |
| `multi` | `options`의 글자 1개 이상 · 겹침 없음 | 등록표 순서로 |
| `text` | 글 `min`(기본 1) ~ `max`자, 줄바꿈 · 탭 밖 제어 글자와 짝 없는 서로게이트는 400. `line`이면 줄바꿈 · 탭도 400 | NFC |
| `upload` | 올리기 이름 규칙(8.1절) + `var/uploads/`의 일반 파일(링크 아님) | 절대 경로 |
| `bg` | 배경 이름 규칙(9.2절) + `var/design/backgrounds/`의 일반 파일(파일 · 폴더 모두 링크 아님) | 절대 경로 |
| `job` | 칸의 `tool`(하나 또는 여럿)의 끝난(`done`) 작업 id | 그 작업의 `out/` 절대 경로 |
| `media` | 올린 그림 · 영상(칸 `exts`) 또는 원본 영상 폴더(config `raw_root`)의 영상 `raw/<상대 경로>`(조각 13, `docs/yolo_detect.md`) | 절대 경로 |
| `segments` | 영상 구간(조각 13, `docs/yolo_detect.md`) | 구간마다 층 실제 경로 |

### 2.3 등록된 도구

| 이름 | 켜지는 조건 | 자세한 곳 |
|---|---|---|
| `sample_count` | 늘(`TOOLS`) | 아래 |
| `sample_gpu` | 늘(`TOOLS`) | 아래 |
| `m3d_preview` · `m3d_batch` | config `m3d_python` · `m3d_src` | `docs/pose3d.md`(조각 6 · 8) |
| `body_preview` · `body_batch` | config `m3d_python` · `blender_exe` · `hbm_blend` | `docs/pose3d.md`(조각 6) |
| `zimage_gen` · `cond_look` | 생성 칸 11개(`GEN_KEYS`)가 다 있음 | `docs/gen2d.md`(조각 10) · `docs/yolo_detect.md`(조각 18) |
| `video_compose` | config `zimage_python` · `m3d_src` | `docs/yolo_detect.md`(조각 13) |
| `docs_convert` · `docs_deck` · `docs_text` | 공공문서 자리(`docs_store`, 상황판이 넣음) | `docs/docs_flow.md`(조각 11) · `docs/docs_deck.md`(조각 27 · 85) |

시험 도구(실행기는 둘 다 상황판 가상환경의 파이썬, 표준 라이브러리만)

| 이름 | 이름표 | 스크립트 | GPU | `threads` | 칸 |
|---|---|---|---|---|---|
| `sample_count` | 시험: 세기 | `tools/sample/count.py` | 아님 | 1 | `n` int 1 ~ 3600(기본 10) · `delay` float 0 ~ 10(기본 1) · `fail` bool(기본 거짓) · `input` upload(생략 가능) |
| `sample_gpu` | 시험: GPU 0 붙기 | `tools/sample/gpu_hold.py` | 예 | 1 | `seconds` int 1 ~ 600(기본 20) |

- `count.py`: `n`번 진행 줄 · `out/count.txt` · 결과 줄. 올린 파일을 주면 바이트 수(`input_bytes`), `fail`이면 종료 코드 1, config가 이상하면 2
- `gpu_hold.py`: 드라이버 라이브러리(`libcuda.so.1`)를 `ctypes`로 열어 GPU 0에 계산 문맥 하나를 만들고 64MiB를 잡아 `seconds`초 쥔 뒤 놓는다. 결과에 장치 UUID. 라이브러리가 없거나 드라이버 호출이 실패하면 종료 코드 1, config가 이상하면 2

### 2.4 config 칸 · 모듈 상수

config 칸(`jobs.DEFAULTS` · `jobs.check_config()`, 부르는 곳은 `core/config.py`의 `load`. 어긋나면 상황판이 뜨지 않음)

| 칸 | 기본 | 검사 | 뜻 |
|---|---|---|---|
| `bwrap` | `"bwrap"` | 비지 않은 문자열 또는 `null` | 격리 실행 파일. `null`은 격리 없이 도는 시험용(화면에 "격리 꺼짐", 운영에서 쓰지 않음) |
| `nvidia_smi` | `["nvidia-smi"]` | 비지 않은 문자열 목록 | GPU 조회 명령(시험은 가짜) |
| `gpu_uuid` | `null` | `null` 또는 `GPU-` + 8-4-4-4-12 소문자 16진 | GPU 0의 UUID. 없으면 GPU 작업은 503 |
| `gpu_idle_mib` | 1024 | 0 이상의 유한한 수 | 시작 전 "비어 있음"으로 보는 사용 메모리 상한(배치 때 맞추는 손잡이) |
| `gpu_resident_mib` | 0 | 0 이상의 유한한 수 | 봐주는 상주 프로세스 메모리 합(4.2절) |
| `cpu_slots` | 8 | 1 ~ 64 정수 | 도는 작업의 스레드 합 상한 |
| `gpu_queue_runners` | `null` | `null` 또는 정규식 1 ~ 20개(각 1 ~ 200자) | 같은 GPU를 쓰는 학습 큐 러너를 찾는 명령 줄 정규식(4.4절) |
| `m3d_python` · `m3d_src` · `blender_exe` · `hbm_blend` · `zimage_python` · `zimage_model` · `zimage_controlnet` · `yolo_seg` · `yolo_pose` · `raw_root`(원본 영상 폴더) | `null` | `null` 또는 절대 경로 문자열(NUL 없이: NUL이면 `Popen`이 `OSError`가 아닌 `ValueError`) | 도구 켜기 · 실행기 · 고정 칸(2.3절의 문서) |

- 모듈 상수(장비마다 맞출 값이 아니라서. 시험은 바꿔 끼운다): `UPLOAD_MAX` 50MiB · `UPLOAD_EXTS`(`png` · `jpg` · `jpeg` · `webp` · `json` · `txt` · `csv` · `mp4` · `webm`) · `GPU_ATTACH_S` 120 · `GPU_POLL_S` 5 · `QUEUE_POLL_S` 1 · `GPU_QUERY_S` 5 · `LOG_CAP` 1만 줄 · `LINE_MAX` 64KiB · `RESULT_MAX` 64KiB · `FILES_CAP` 200 · `DONE_LIST` 50 · `EVENTS_PAGE` 500 · `UPLOADS_LIST` 2000
- 취소 단계 올리기 기다림은 config `stop_grace_s`(기본 10초, `docs/platform.md`)

## 3. 실행

### 3.1 시작 순서

`Jobs.start`는 성공이면 id 문자열, 거절이면 `(HTTP 코드, 문구)`. `job_router.py`가 202 `{"id"}` 또는 HTTP 오류로 바꾼다

1. 도구가 등록표에 있는지(400 "등록되지 않은 도구입니다") -> 칸 검사(400) -> 고정 칸(`fixed`) 더하기
2. 격리: `bwrap` 설정이 있는데 `shutil.which`로 못 찾으면 503 "bwrap을 찾지 못했습니다(격리 없이 작업을 돌리지 않습니다)"
3. `queue_gate` 도구면 학습 큐 상태(4.4절): 도는 중 409 "학습 큐가 학습 중" · 못 읽음 503
4. GPU 도구면 메모리의 "GPU 작업 도는 중"을 먼저 본다(409 "GPU 작업이 이미 도는 중입니다", `nvidia-smi`를 부르지 않음)
5. GPU 도구면 시작 전 확인(잠금 밖, 4.2절): 503 · 409
6. [작업 잠금] GPU 작업 도는 중 다시 확인(409) -> CPU 자리(429 "CPU 자리가 모자랍니다(쓰는 중 n / 8). 기다리지 않습니다") -> 작업을 "실행 중"으로 사전에 넣음 -> [잠금 끝]
7. 폴더 `var/jobs/<id>/{out,tmp}`(`id`는 `uuid4().hex`) · `job.json` · `meta.json` · 첫 기록 -> 실행 스레드(`daemon=True`) 시작. 여기서 실패하면 사전에서 빼고 그 폴더를 지운 뒤 500 "작업 폴더 · 파일을 쓰지 못했습니다"

- 도는 수 · GPU 사용 · 스레드 합은 따로 세는 숫자 없이 작업 잠금 안에서 메모리의 작업 상태로 센다(실패 길에서 자리가 새지 않게). 잠금 순서는 작업 잠금 -> 작업 하나의 잠금뿐이고, 턴의 전체 잠금과 같이 쥐지 않는다
- CPU 자리: 도는 작업(GPU 작업 포함)의 `threads` 합 + 새 작업 ≤ `cpu_slots`. 넘으면 429이고 줄 세우지 않는다

### 3.2 실행 스레드

- 작업마다 하나, 프로세스가 끝날 때까지 산다. `Popen`은 이 스레드에서만 부른다
- 이유: `--die-with-parent`(`PR_SET_PDEATHSIG`)는 프로세스를 띄운 스레드가 끝나면 신호를 보낸다. FastAPI 동기 경로의 일꾼 스레드는 10초 넘게 쉬면 다음 호출 때 정리된다(anyio `MAX_IDLE_TIME = 10`). 요청 스레드에서 띄우면 작업이 그때 죽는다
- 스레드 전체를 `try/finally`로 감싸 `finally`에서 메모리 상태를 끝 상태로(정하지 못했으면 `failed` "상황판 오류") 바꾸고 `pid`를 비운다. 자리는 이때 돌아온다

### 3.3 명령

bwrap 켜짐(`command()`, `<작업>`은 `var/jobs/<id>`의 절대 경로)

```text
[systemd-run 앞머리] bwrap --unsetenv XDG_RUNTIME_DIR --unsetenv INVOCATION_ID
      --ro-bind / / --dev-bind /dev /dev --tmpfs /dev/shm --proc /proc
      [비밀 자리 가림] [--tmpfs /var/tmp]
      --bind <작업>/out <작업>/out --bind <작업>/tmp <작업>/tmp
      --unshare-pid [--unshare-net] --die-with-parent
      <실행기> <스크립트> --config <작업>/job.json --out <작업>/out
```

- 바탕(`--ro-bind / / --dev-bind /dev /dev --proc /proc --bind <허용> <허용>`)은 조각 0의 13번에서 잰 명령 그대로다(허용 폴더에만 써지고 GPU가 보임)
- `--tmpfs /dev/shm`: 13번 명령은 `/dev` 전체를 쓰기로 넘겨 `/dev/shm`(서버 공용 메모리 파일)에 써진다. 작업 전용으로 덮는다
- `--unshare-pid`: 작업이 따로 PID 공간을 갖고 bwrap이 그 첫 프로세스(PID 1)를 맡는다. 도구 본체가 끝나면 바깥 bwrap이 종료 코드를 들고 끝나고, PID 1이 죽으면 커널이 그 공간의 남은 프로세스(손자 · `setsid`로 뗀 것 포함)를 모두 끈다. 그래서 끝난 뒤 남은 프로세스를 따로 정리하는 코드를 두지 않는다
- `--die-with-parent`: 상황판이 죽거나 실행 스레드가 끝나면 바깥 bwrap과 그 PID 공간이 함께 끝난다
- `--new-session`은 쓰지 않는다: 쓰면 안쪽이 다른 묶음이 되어 묶음 신호가 닿지 않는다. 터미널이 없어(`stdin`은 `/dev/null`, 새 세션) 필요도 없다
- `--chdir`은 쓰지 않고 `Popen(cwd=out)`을 안쪽이 이어받는다. `--`도 넣지 않는다(명령 첫 낱말이 `/`로 시작해 옵션과 섞이지 않음)
- bwrap은 시작할 때 `shutil.which`가 돌려준 경로를 그대로 쓴다
- 앞머리 · 가림 · 등록표 칸(다른 조각이 더한 것)
  - systemd 묶음(`scope()`, 조각 25 `docs/platform.md`): `env XDG_RUNTIME_DIR=… systemd-run --user --scope --quiet --collect --description=agent-dash [-p <limits>] --`. 도구를 상황판과 다른 묶음에 띄워 systemd-oomd가 상황판째 끄지 않게. 셋 다 자기를 바꿔 실행(exec)해 PID · 입출력 · `--die-with-parent`가 그대로다. `systemd-run`이나 사용자 버스가 없으면 앞머리 없이. 앞머리가 더한 `XDG_RUNTIME_DIR` · `INVOCATION_ID`는 bwrap이 지운다
  - 비밀 자리 가림(`masks()`, 조각 48 `docs/rules.md`): `var/keys` · `var/run` · `~/.claude` · `~/.ssh` · `~/.config/gh` · `/run/user/<uid>`는 빈 읽기 전용 tmpfs, `var/token` · `~/.git-credentials` · `~/.netrc` · HF 토큰 파일은 빈 파일(`var/empty`)로 덮는다. 없는 자리는 뺀다
  - 등록표 `net: false` -> `--unshare-net`, `tmpfs: true` -> `--tmpfs /var/tmp`, `limits` -> 묶음 속성(조각 27 발표 자료, 공공문서 변환도 `net: false` · `tmpfs: true`)
- `command()`의 `args` · `binds`: 스크립트 인자와 쓰기 자리를 바꿔 같은 격리로 띄운다(합성의 띄워 둔 엔진 `--serve`. `var` 인자는 빠뜨리면 `TypeError`)
- bwrap 꺼짐(config `bwrap: null`, PC 시험용): `<실행기> <스크립트> --config <작업>/job.json --out <작업>/out`. `meta.json` · 목록 · 시작 기록에 `sandbox: "off"`, 화면에 "격리 꺼짐"

### 3.4 띄우기 · niceness · 환경변수

- `Popen` 인자: `start_new_session=True`(묶음 대표 = 첫 프로그램, 묶음 번호 = 그 PID, 윈도우는 무시됨) · `stdin=DEVNULL` · `stdout=PIPE` · `stderr=<작업>/stderr.log` · `cwd=<작업>/out`
- niceness 10: 띄운 직후 리눅스에서 `os.setpriority(os.PRIO_PGRP, 묶음 번호, 10)`. bwrap 켜고 끔 모두 같은 줄이고, 그 뒤에 뜨는 프로세스는 부모의 값을 물려받는다. 이미 끝난 묶음이면 무시, 윈도우는 건너뜀(함수가 없음)
- 띄운 직후 `meta.json`에 `pid` · `pid_start` · `pid_cmd`(`proc_identity`: `/proc`의 시작 시각 · 명령줄)와 `started`를 적는다
  - 앞머리(`env` · `systemd-run`)가 있으면 명령줄이 bwrap으로 바뀔 때까지 최대 2초 다시 읽는다(재시작 정리가 견줌). 바뀌는 순간 명령줄은 잠깐 빈 값이라(GPU 서버 실측 0.3 ~ 1.2ms) 빈 값에서 멈추지 않는다. 끝난 프로세스는 `poll`로 바로 빠진다
- 띄우는 사이 취소가 왔으면 바로 끈다(취소와 같은 작업 잠금에서 `proc`를 넣고 취소 표시를 봄)
- `Popen`이 실패하면(실행기 없음 · `stderr.log` 열기 실패 등): `error` 기록 "실행하지 못했습니다: …" -> `failed` -> 자리 반납
- 환경변수: `child_env()`(`turn_service.py` 허용 목록 + 고정값, `ANTHROPIC_*` 없음, `HF_HUB_OFFLINE=1` 포함) + 작업 고정값

| 칸 | 값 | 이유 |
|---|---|---|
| `TMPDIR` | `<작업>/tmp` | `/tmp`는 bwrap 안에서 읽기 전용 |
| `PYTHONUNBUFFERED` | `1` | 진행 줄이 바로 온다 |
| `OMP_NUM_THREADS` · `MKL_NUM_THREADS` · `OPENBLAS_NUM_THREADS` | 도구의 `threads` | 수치 라이브러리가 코어를 다 쓰지 않게 |
| `CUDA_VISIBLE_DEVICES` | CPU 도구는 `""`, GPU 도구는 `"0"` | CPU 도구가 GPU를 잡아 GPU 확인을 비켜 가지 않게 |

### 3.5 줄 읽기 · 끝 처리

- 줄 읽기(`_read`): `stdout.readline(LINE_MAX)`(64KiB). 줄바꿈 없이 넘친 나머지는 다음 줄바꿈까지 읽어 버린다(`\r`로 진행을 그리는 도구도 메모리가 묶임). 바이트는 `replace`로 풀고, 해석은 `parse_line` 한 곳
- 진행 값 · 글은 메모리에만 두고 `meta.json`에는 끝날 때 한 번 적는다(줄마다 파일을 다시 쓰지 않게)
- 끝 처리(`_launch` 끝 -> `_finish`, 이 순서)
  1. stdout이 끝나면 `wait()` -> 감시를 멈추는 Event를 세운다(다른 스레드가 `wait()` 중이면 `poll()`은 `None`만 돌려준다) -> [작업 잠금] "끝내는 중" 표시(취소 409 · 감시는 아무것도 하지 않음)
  2. 아래 단계는 하나씩 감싸 하나가 실패해도 다음이 돈다(실패는 `error` 한 줄 "끝 처리 단계 실패(<단계>)", 그것도 못 쓰면 넘어감): stderr 끝 4000자 -> `out/` 훑기 -> 끝 상태 정하기 -> 도구 결과 검사 -> `result.json` -> `result` · `job` 끝 기록 -> `shutil.rmtree(tmp, ignore_errors=True)` -> `meta.json`(마지막: 상태가 끝으로 바뀌고 자리가 돌아오는 단계라 끝을 본 화면 · 시험에 `tmp/`가 남아 있지 않다)
- 작업 도중 기록이 실패하면(디스크 가득 등) 도구를 끄고(`kill_proc`, 묶음째) 끝날 때까지 기다린 뒤 `failed` "기록 실패: …"
- 남은 손자 프로세스(GPU 메모리를 쥔 일꾼 등)는 PID 공간이 끈다(bwrap이 꺼진 시험에서는 남을 수 있음: 한계)

## 4. GPU 확인

### 4.1 조회 · 해석

- 조회 2개. 시간 제한 `GPU_QUERY_S`(5초, 둘을 합쳐 화면의 요청 제한 15초 안), 환경변수는 `child_env()`. `nvidia-smi`는 `CUDA_VISIBLE_DEVICES`와 무관하게 모든 GPU를 보인다(조각 0의 13번)

```text
<nvidia_smi> --query-gpu=index,uuid,memory.used,memory.total --format=csv,noheader,nounits
<nvidia_smi> --query-compute-apps=gpu_uuid,pid,used_memory --format=csv,noheader,nounits
```

- 부르는 법(`query`): `Popen` + `communicate(timeout)`, 시간 초과면 kill만 하고 기다리지 않는다(`subprocess.run`은 kill 뒤 제한 없이 `wait()`해, 드라이버 문제로 D 상태가 된 `nvidia-smi`에 시작 요청 · 감시가 묶인다)
- 해석은 `gpu_state()` 한 곳이고 엄격하다(모르면 막는다): 종료 코드가 0이 아니거나 시간 초과거나 모양이 다른 줄이 하나라도 있으면(예: "No running processes found" 같은 글) "읽지 못함". 빈 줄은 건너뛴다(계산 프로세스가 없으면 빈 출력으로 가정). 프로세스 줄의 `used_memory`가 `[N/A]`여도 프로세스는 있는 것으로 센다. 실측과 다르면 이곳과 가짜만 고친다

### 4.2 시작 전 확인

`gpu_check()`, 잠금 밖, 다 통과해야 시작

| 확인 | 기준 | 어긋나면 |
|---|---|---|
| `gpu_uuid` 설정 | 있음(배치 때 GPU 0의 UUID를 적음, 적는 법 `docs/usage.md`) | 503 "gpu_uuid 설정 필요" |
| 조회 | 읽힘 | 503 "GPU 상태를 읽지 못함" |
| 0번의 UUID | `gpu_uuid`와 같음 | 503 "GPU 번호가 바뀌었습니다(재부팅 뒤 순서가 바뀌었을 수 있음)" |
| GPU 0의 계산 프로세스 | 0개(누구 것이든, 사용자 학습 포함). 단 `gpu_resident_mib` > 0이고 GPU 0 위 프로세스가 모두 메모리 값이 있고 그 합이 `gpu_resident_mib` 이하면 상주로 봐준다 | 409 "다른 프로세스에서 GPU 0 사용 중. 기다리지 않습니다" |
| GPU 0의 사용 메모리 | `gpu_idle_mib` + 봐준 상주 합 이하 | 409 "GPU 0 메모리 사용 중"(목록에 안 보이는 사용: 다른 컨테이너 등) |

- `gpu_idle_mib`(1024MiB)는 맞추는 손잡이다. 빈 GPU 0의 사용량을 배치 때 보고 그 + 여유로 맞춘다
- 봐준 상주 PID는 작업에 남겨(`Job.residents`) 감시가 남의 것으로 치지 않는다
- 0번 UUID가 맞는지 본 뒤에 띄우므로 조각 1의 고정값(`CUDA_DEVICE_ORDER=PCI_BUS_ID` · `CUDA_VISIBLE_DEVICES=0`)이 그 GPU를 가리킨다(조각 0의 12번). 번호는 재부팅 뒤 바뀔 수 있어 시작할 때마다 대조한다
- GPU 작업은 한 번에 1개(작업 잠금 안에서 상태로 셈)

### 4.3 도는 동안 감시

- GPU 작업마다 `daemon` 스레드 하나(`_watch`): 띄운 직후 한 번 · 그 뒤 `GPU_POLL_S`(5초)마다, 끝 Event가 서면 멈춤
- 우리 것(`owner`): PID가 묶음 대표와 같거나 `os.getpgid(PID)`가 묶음 번호와 같은 프로세스(PC는 PID만)
- 찾지 못하는 PID(`getpgid` 실패: 다른 컨테이너 · 막 끝난 우리 프로세스)는 두 번 연달아 보일 때만 남의 것. 찾을 수 있는 남의 PID는 한 번만 보여도 남의 것
- 끄는 경우(`gpu_verdict`)
  - 우리 것이 다른 UUID에 있음: "GPU 0이 아닌 GPU에 붙음"
  - `GPU_ATTACH_S`(120초) 안에 우리 것이 GPU 0에 한 번도 안 보임: "GPU 0에 붙지 않음"
  - 남의 계산 프로세스가 GPU 0에 옴: "다른 프로세스가 GPU 0을 쓰기 시작해 비켰습니다". 시작 전 확인과 띄우기 사이에 들어온 학습은 띄운 직후 첫 조회에서 잡힌다
  - 봐준 상주의 GPU 0 메모리 합이 `gpu_resident_mib`를 넘거나 `[N/A]`: "상주 프로세스가 GPU 0을 더 쓰기 시작해 비켰습니다"
  - 조회가 3번 연속 실패: "GPU 상태를 읽지 못해 비켰습니다"
  - `queue_gate` 도구는 학습 큐가 두 번 연달아 "도는 중": "학습 큐가 다시 돌아 비켰습니다"(4.4절)
- 끄는 법(`evict`): 묶음에 바로 SIGKILL(PC는 `kill()`). 취소의 단계 올리기를 쓰지 않는다: 비키는 동안 학습이 메모리 부족을 지지 않게
- 작업 잠금 안에서 도는 중일 때만 끈다. "끝내는 중"이거나 대표가 이미 끝났으면(실행 스레드가 거두기 전 포함, `exited()`: 리눅스 `waitid(WNOWAIT)` · PC `poll()`) 아무것도 하지 않는다(정상 종료가 감시 실패로 바뀌지 않게)
- 끈 이유는 `error` 기록과 끝 상태 `failed`의 이유로 남는다

### 4.4 학습 큐 관문(`queue_gate`)

- 2D 생성(조각 10, `docs/gen2d.md`)만 켠다. config `gpu_queue_runners`의 정규식이 명령 줄에 맞는 셸 스크립트 프로세스를 학습 큐 러너로 본다(`procs()` · `kids()`, 사용자 구분 없이 `/proc`)
- `queue_state()`: 멈춤(러너 없음) · 빔(러너마다 자식이 `sleep`뿐) · 도는 중(그 밖) · 읽지 못함(`/proc` 권한 · `hidepid` · PC) · 설정 없음. 멈춤 · 빔일 때만 시작
- 감시는 `QUEUE_POLL_S`(1초)마다 큐를 보고, 연달아 두 번 도는 중이면 비킨다(러너가 깨어 큐 파일을 읽는 순간으로는 비키지 않게)

## 5. 진행 기록 · 결과

### 5.1 작업 폴더

`var/jobs/<id>/`(`var`는 700, git 제외)

| 파일 | 쓰는 쪽 | 내용 |
|---|---|---|
| `job.json` | 실행기(띄우기 전 한 번) | 칸 값 객체(도구 입력). 도구는 이것만 읽는다 |
| `meta.json` | 실행기 | 상태(도구 · 이름표 · 상태 · 종료 코드 · 이유 · 진행 · `gpu` · `threads` · `pid` · `pid_start` · `pid_cmd` · 격리 · 시각). `Session.set()`(ASCII, 임시 파일 -> `os.replace`) |
| `events.jsonl` | 실행기 | 기록. 세션의 `log.jsonl`과 같은 줄(`seq` · `t` · `kind` · `data`, ASCII, 덜 쓴 줄 잘라 내기). `Job(Session)`의 `LOG = "events.jsonl"` |
| `result.json` | 실행기 | 끝 요약(5.4절) |
| `stderr.log` | 도구 | stderr를 파일로. 끝날 때 파일 끝에서 4000자만 읽어 기록에(파일 전체를 올리지 않음) |
| `out/` | 도구 | 결과 파일. 도구의 현재 폴더이자 쓸 수 있는 곳 |
| `tmp/` | 도구 | `TMPDIR`. 끝나면 지운다 |

- 도구가 읽는 파일과 실행기가 고쳐 쓰는 파일을 나눈다(PC는 다른 프로세스가 연 파일을 `os.replace`로 못 바꿈). `result.json`을 실행기가 쓰는 까닭: 도구는 `out/` · `TMPDIR`에만 쓸 수 있고, 도구가 죽어도 결과 파일이 남아야 한다

### 5.2 도구 규약

`docs/usage.md`에도 적음

- 명령: `<실행기> <스크립트> --config <작업>/job.json --out <작업>/out`
- stdout은 한 줄에 JSON 객체 하나, 줄마다 flush. 한 줄은 64KiB까지(넘으면 그 줄은 잘려 `stdout` 기록)
  - `{"progress": 0.42, "msg": "12/30장"}`: 둘 다 생략 가능. `progress`는 0 ~ 1(밖이거나 수가 아니면 버림, `NaN`도 버림), `msg`는 500자까지. `progress`가 버려지고 `msg`도 없으면 줄을 버린다
  - `{"result": {…}}`: 끝에 한 번(여럿이면 마지막). `json.dumps(…, allow_nan=False)`로 64KiB까지면 `result.json`에, 넘거나 `NaN` · `Infinity`가 들면 버리고 `error` 한 줄
  - 그 밖의 줄(JSON 아님 · 객체 아님 · 모르는 키만)은 `stdout` 기록(2000자까지)
- 종료 코드: 0 성공 / 1 실패 / 2 설정 · 입력 오류(파이썬 `argparse`와 같은 값) / 그 밖은 비정상 종료
- 지킬 것: `out/` · `TMPDIR`에만 쓴다 / 프로세스 · 스레드는 `OMP_NUM_THREADS` 이하 / `setsid` · 데몬으로 떼어 띄우지 않는다(묶음 신호가 안 닿음) / 내려받지 않는다(`HF_HUB_OFFLINE=1`) / 진행 줄은 1초에 10번 이하 / 정리 단계에 기대지 않는다(취소 · 비키기 때 SIGKILL로 끝날 수 있음)

### 5.3 기록 종류

| `kind` | `data` | 언제 |
|---|---|---|
| `job` | `state`(`running` · `stopping` · `done` · `failed` · `cancelled` · `interrupted`). 시작 때 `tool` · `gpu` · `threads` · `sandbox`, 끝에 `rc` · `reason`, 재시작 때 `killed_pid` | 상태가 바뀔 때 |
| `progress` | `p` · `msg` | 진행 줄 |
| `stdout` | `text` | 해석하지 못한 줄 |
| `stderr` | `text` | 끝(마지막 4000자) |
| `error` | `text` | 실행기가 적는 문제(GPU 감시 · 기록 상한 · 결과 크기 · 끝 처리 단계 실패 · 실행 실패 · 상황판 오류) |
| `result` | `files`(200개까지) · `files_more` · `result` | 끝, `job` 끝 상태 바로 앞. 재시작 정리도 적는다(`result` `null`) |

- 기록 상한: 작업 하나에 `LOG_CAP`(1만 줄). 넘으면 진행 · `stdout` 줄은 적지 않고 세기만 하며 끝에 `error` 한 줄. 진행 값은 메모리에서 계속 바뀌어 목록 · 막대에는 보인다. 끝의 `stderr` · `result` · `job`은 상한과 무관하게 적는다
- 짝 없는 서로게이트(잘못된 바이트는 `replace`, JSON 이스케이프 `\ud800`는 그대로 str)가 든 `msg` · `result`도 기록 · `meta.json` · `result.json` · API 응답이 모두 ASCII JSON이라 깨지지 않는다

### 5.4 끝 상태 · `result.json`

- 끝 상태(`end_state`): 실행기가 끈 이유(GPU 감시 · 기록 실패 · 실행 실패)가 있으면 `failed` + 그 이유 -> 아니고 취소를 받았으면 `cancelled` -> 아니면 종료 코드로 0 `done` / 2 `failed`("설정 · 입력 오류") / 그 밖 `failed`("종료 코드 n", 신호로 죽었으면 "신호 n")
- `result.json`

```json
{"id": "…", "tool": "sample_count", "state": "done", "rc": 0, "reason": null,
 "started": "…", "ended": "…", "files": [{"path": "count.txt", "size": 12}],
 "files_more": false, "result": {"n": 10, "input_bytes": 0}}
```

- 파일 목록(`scan_files`): `out/`을 링크를 따라가지 않고 폴더마다 이름 순으로 훑어(재귀 없이 스택으로, 깊은 폴더도 예외 없음) 일반 파일만, `FILES_CAP`(200)개까지. 넘으면 멈추고 `files_more: true`. 받기 조각 검사(8.2절)를 못 지나는 이름(UTF-8로 못 쓰는 이름 · 제어 · 방향 바꾸기 · 너비 없는 글자)과 읽지 못하는 항목(훑는 사이 지워짐 · 들어갈 수 없는 폴더)도 그것만 빼고 `files_more: true`(목록이 전부가 아니라는 뜻)

## 6. 취소 · 지우기 · 재시작

- 취소(`POST /api/jobs/{id}/cancel`, `Jobs.cancel`): 작업 잠금에서 상태가 `running`이고 취소 중 · 끝내는 중이 아닐 때만(아니면 409 "도는 작업이 아니거나 이미 취소 중 · 끝내는 중입니다"). 취소 표시 -> 신호 -> `job` `stopping` 기록 순(기록이 실패해도 꺼지게). 아직 안 떴으면 뜨자마자 실행 스레드가 끈다. 응답 202 `{"ok": true}`
- 끄는 순서(`turns.kill_proc`, 묶음째): 묶음에 SIGINT -> `stop_grace_s`(10초) -> SIGTERM -> 10초 -> SIGKILL. 대표가 아니라 묶음이 살아 있는 동안(`killpg(묶음, 0)`) 단계를 올린다. PC(윈도우)는 묶음 신호가 없어 `terminate()`
  - `cancel(job, grace)`: 기다림을 바꿀 수 있다(0이면 기다리지 않고 올림: 합성 미리보기 바꿔 띄우기, 조각 7 `docs/yolo_detect.md`)
  - bwrap 안에서: 바깥 bwrap이 SIGINT에 바로 죽으면 `--die-with-parent`로 도구도 SIGKILL을 받아 정리할 틈 없이 끝날 것이다(미실측). 결과 기록은 실행기가 하므로 도구의 정리에 기대지 않는다
- GPU 감시가 끄는 길은 이 단계 올리기를 쓰지 않고 바로 SIGKILL(4.3절)
- 지우기(`Jobs.forget`): 끝난 작업만 목록 · 디스크에서 지운다(합성 미리보기 자동 지우기). 작업 잠금 -> 작업 하나의 잠금 순서로, 끝 상태를 적는 `set()`이 끝난 뒤에 지운다. `meta.json`을 먼저 지워 폴더가 덜 지워져도(PC에서 남은 프로세스가 파일을 쥠) 다시 뜰 때 목록에 돌아오지 않는다
- 재시작(`Jobs.__init__` · `recover`, 뜰 때 요청을 받기 전에)
  - `var/jobs/*/meta.json`만 모두 읽는다(기록은 처음 볼 때 읽음). 읽지 못하거나 칸 형식이 다른 meta는 그 작업만 건너뛰고 `broken`에 id, meta가 없는 폴더(만들다 실패한 것)는 무시
  - 실행 중 · 취소 중으로 남은 작업: 적어 둔 PID의 시작 시각 · 명령줄이 지금과 같을 때만 묶음에 SIGTERM(`kill_if_same(group=True)`) -> `result` 기록(지금까지의 파일 목록, 도구 결과 `null`: 화면이 중단된 작업이 낸 파일도 받게) -> `job` `interrupted`(`killed_pid`) 기록 -> `meta.json` · `result.json`
  - 보통은 `--die-with-parent`로 이미 죽어 있다. 그것이 안 들으면 서비스가 `KillMode=process`라(조각 0의 11번) 도구가 남는데 이 대조 끄기가 받는다
  - `var/uploads/.*.part` · `var/design/backgrounds/.*.part`(올리는 도중 상황판이 죽어 남은 임시 파일)를 지운다
  - 정리의 쓰기가 실패하면 상황판이 뜨지 않는다(세션 정리와 같음). 끝나면 도는 작업 0, 자리 0
- 재시작 전 확인: `docs/usage.md` "이후 배포" 1단계에 "작업 칸의 도는 작업"(요약에 `pid`가 있음). 코드는 더하지 않는다

## 7. API

- 모든 경로가 `Guard`(Host · 쓰기의 Origin · 본문 크기 · 쿠키)를 지난다. `PUBLIC`은 늘리지 않는다. `/api/*`의 `no-store`도 `Guard`가 붙인다(`docs/platform.md`)
- 응답: 앱 기본 응답 클래스가 ASCII JSON(`AsciiJSON`, 조각 2 `docs/chat.md`)이라 도구가 낸 `msg` · `result`에 짝 없는 서로게이트가 있어도 500이 아니다. `HTTPException` 오류 응답은 `JSONResponse`(UTF-8)이고 문구가 고정 글이라 깨지지 않는다
- `{id}`는 메모리의 작업 사전에서 찾기만 하고 경로를 만들지 않는다(없으면 404 "없는 작업입니다")

| 경로 | 요청 | 응답 | 오류 |
|---|---|---|---|
| `GET /api/jobs` | - | `tools`(`own` 아닌 것: 이름 · 이름표 · `gpu` · `threads` · `fields`) · `jobs`(도는 작업 전부 + 최근 끝난 것 50, 새것 먼저, 요약) · `uploads`(최근 2000: `name` · `size`) · `upload_max_mib` · `running`(`gpu`: 도는 GPU 작업 id 또는 null · `threads` · `cpu_slots`) · `sandbox`(`on` · `off` · `missing`) · `broken` | 401 |
| `POST /api/jobs` | `tool`(64자까지) · `config`(객체, 기본 `{}`) | 202 `{"id"}` | 400 등록 안 된 도구(빈 이름 포함) · 칸 · `own` 도구 / 409 GPU 0 사용 중 · GPU 작업 도는 중 · 학습 큐 학습 중 / 429 CPU 자리 / 503 bwrap 없음 · `gpu_uuid` 없음 · GPU 조회 실패 · UUID 다름 · 프로세스 목록 못 읽음 / 500 폴더 · 파일 쓰기 실패 / 413 · 422 |
| `GET /api/jobs/{id}` | `after`(기본 0) | `job`(요약) · `events`(`seq` > `after`, 500개까지) · `more` | 404 · 422 |
| `POST /api/jobs/{id}/cancel` | - | 202 `{"ok": true}` | 404 · 409 도는 작업 아님 · 이미 취소 중 · 끝내는 중 |
| `GET /api/jobs/{id}/files/{path:path}` | - | 파일(내려받기) | 404 · 409 아직 도는 작업 |
| `GET /api/jobs/{id}/image/{path:path}` | - | 그림(`image/*`) | 404 · 409 |
| `GET /api/jobs/{id}/video/{path:path}` | - | 영상(`video/*`, Range 받음) | 404 · 409 |
| `GET /api/jobs/{id}/view/{path:path}` | - | PDF · 글자 | 404 · 409 |
| `POST /api/uploads?name=<이름>` | 본문 = 파일 바이트 그대로 | 201 `{"name", "size"}` | 400 이름 · 확장자 / 409 같은 이름 / 413 / 500 쓰기 실패 |
| `POST /api/backgrounds?name=<이름>` | 본문 = 파일 바이트 그대로 | 201 `{"name", "size"}` | 400 이름 · 확장자 · 폴더 / 409 / 413 / 500 |
| `GET /api/backgrounds/{이름}` | - | 배경 그림 | 404 |

- 요약 칸: `id` · `tool` · `label` · `status` · `progress` · `msg` · `gpu` · `threads` · `sandbox` · `rc` · `reason` · `pid` · `created` · `started` · `ended`
- `GET /api/jobs/{id}`가 오래된 작업의 기록을 처음 읽을 때는 `asyncio.to_thread`로 읽는다
- 받기(`files`)는 합성 도구 작업이면 그 자세를 '쓴 자세'로 남긴다(`synth_tab.use_job`, 기록을 못 써도 받기는 그대로). 보기(`image` · `video` · `view`)는 남기지 않는다
- 탭당 연결 1개(조각 2 `docs/chat.md`)와의 관계
  - 작업은 진행 흐름(SSE)을 쓰지 않는다. 탭의 연결은 보는 세션 하나 그대로다
  - 열어 둔 작업 하나만 1초마다 `GET /api/jobs/{id}?after=<마지막 seq>`로 받는다. 요청 하나가 끝나면 연결을 놓으므로 한 주소 6개 한도를 쥐고 있지 않는다
  - 목록(`GET /api/jobs`)은 `jobs.js`가 스스로 15초마다 받는다(칸이 펼쳐지고 탭이 보일 때)

## 8. 올리기 · 받기 · 화면 보기

### 8.1 올리기

- `POST /api/uploads?name=<이름>`, 본문은 파일 바이트 그대로(`application/octet-stream`). `python-multipart`가 없어 폼 대신이고 내려받기가 필요 없다
- 크기: `Guard`가 올리기 경로(`/api/uploads` · `/api/backgrounds` 등)만 `UPLOAD_MAX`(50MiB)로 `Content-Length`를 본다(넘으면 본문을 읽기 전에 413). 길이를 밝히지 않는 본문 거절은 그대로다(브라우저 `fetch`에 파일을 주면 길이가 붙음). 처리기도 받은 바이트를 세어 넘으면 413
- 이름 규칙(`upload_name`, 어긋나면 400): NFC로 바꾼 뒤 `\w[\w .()-]*\.([A-Za-z0-9]+)` 전체 일치 + 그 확장자를 소문자로 바꿔 `UPLOAD_EXTS`에 있음 + UTF-8 255바이트 이하
  - 이 하나로 `/` · `\` · NUL · 줄바꿈 · 제어 글자 · 방향 바꾸기 글자(`U+202E`) · 짝 없는 서로게이트 · 앞의 `.`(`.` · `..` · 숨은 파일 · `.part` 임시 파일과 안 겹침) · 앞의 `-` · 끝의 `.` · 빈칸이 걸린다
  - 확장자는 ASCII 글자로만 맞춘다(대소문자 무시 일치를 쓰면 켈빈 기호 `K` · 긴 s `ſ` 같은 글자가 `k` · `s`로 통과)
  - 확장자 목록은 부르는 쪽이 바꿀 수 있다(공공문서 자료 · 서식, 배경)
- 저장: `var/uploads/`(700 아래) 한 폴더
  - 임시 파일 `.<uuid>.part`를 `O_WRONLY | O_CREAT | O_EXCL | O_BINARY`(PC 글자 모드를 막음, 리눅스는 0), 권한 600으로 만들고 덩어리마다 `asyncio.to_thread`로 쓴다
  - 다 받으면 `os.link(임시, 이름)`: 같은 이름이 있으면 `FileExistsError` -> 409 "같은 이름의 파일이 이미 있습니다"(덮어쓰지 않음, 올리기 잠금 · 있는지 확인이 필요 없음)
  - 끝나면(성공 · 끊김 · 크기 초과 · 쓰기 실패) 임시 파일을 지운다. 쓰기 실패는 500 "파일을 쓰지 못했습니다"
- 디스크 여유는 미리 재지 않는다
- 상황판은 올린 파일을 덮어쓰거나 지우지 않는다(지우는 법은 `docs/usage.md`)
- 목록(`uploaded`): 이름 규칙을 지나는 일반 파일(링크 · `.part` 제외), 고친 시각이 새것 먼저 `UPLOADS_LIST`(2000)개. `upload` 칸 검사와 같은 규칙이라 골라도 400이 되는 이름이 목록에 나오지 않는다
- 도구에는 `upload` 칸에서 절대 경로로 넘긴다. bwrap 안에서는 읽기 전용으로 보인다

### 8.2 받기

- `GET /api/jobs/{id}/files/{path:path}`(`Jobs.file`): 그 작업의 `out/` 안만, 하위 폴더 파일까지(Starlette 기본 변환자 `[^/]+`는 `/`를 받지 않아 `path` 변환자)
- 순서
  1. `id`는 사전에서 찾기만 한다(404)
  2. 끝난 작업만(도는 중이면 409 "작업이 끝난 뒤 받을 수 있습니다")
  3. 경로 조각 검사(`path_parts`): `/`로 나눠 조각마다 비지 않음 · `.` · `..` 아님 · 역슬래시 없음 · 제어 · 방향 바꾸기 · 너비 없는 글자(Cc · Cf) 없음 · UTF-8로 쓸 수 있음(404 "없는 파일입니다"). 절대 경로는 빈 첫 조각으로, `%2e%2e`는 서버가 `..`로 풀어 넘겨 여기서 걸린다
  4. `realpath(out/경로)`가 `realpath(out)` 안(404, 밖을 가리키는 링크 · 중간 폴더 링크가 여기서 걸림)
  5. 일반 파일(404. 폴더 등을 주면 `FileResponse`가 500을 내므로 먼저 거름)
  6. `FileResponse(실제 경로, filename=경로의 마지막 조각, media_type="application/octet-stream")`: Starlette가 `Content-Disposition: attachment`(한글 이름은 `filename*=utf-8''…`) · `Content-Length`를 붙이고, `Guard`가 `no-store` · `nosniff` · CSP를 붙인다. 브라우저에서 열리지 않고 저장된다
- 링크 수 · `O_NOFOLLOW` 검사는 두지 않는다: bwrap 안에서는 하드 링크가 마운트를 넘지 못하고(`link(2)` EXDEV), 도구는 읽을 수 있는 것을 어차피 `out/`에 복사할 수 있다. 끝난 작업만 받아 검사와 열기 사이에 바꿔칠 도구도 없다(bwrap 켜짐: 도구가 PID 공간과 함께 끝남)

### 8.3 화면 보기(그림 · 영상 · PDF · 글)

- 목표: 작업 칸 결과 파일을 내려받지 않고 그 자리에서 본다(PDF 포함)
- 세 경로 모두 받기와 같은 경로 검사(`Jobs.file`: 끝난 작업 · 조각 검사 · 실제 경로 · 일반 파일) 뒤 형식을 본다

| 경로 | 검사 | 응답 형식 |
|---|---|---|
| `/api/jobs/<id>/image/<경로>` | `image_type`: 이름 끝 png · jpg · jpeg · webp이고 첫 바이트가 그 형식(PNG 8바이트 · JPEG `FF D8 FF` · WebP `RIFF....WEBP`). SVG는 없다 | `image/*`, 아니면 404 "없는 그림입니다" |
| `/api/jobs/<id>/video/<경로>` | `video_type`: 이름 끝 mp4 · webm이고 첫 바이트가 그 형식(MP4 `....ftyp` · WebM `1A 45 DF A3`) | `video/*`(Range는 `FileResponse`가 받음), 아니면 404 "없는 영상입니다" |
| `/api/jobs/<id>/view/<경로>` | `view_type`: 이름 끝 `.pdf`이고 첫 바이트가 `%PDF-` -> PDF / 글 이름 끝(`txt` · `md` · `json` · `csv` · `yaml` · `yml` · `log`) -> 글자 | `application/pdf` · `text/plain; charset=utf-8`, 그 밖 404 "화면에서 볼 수 없는 파일입니다" |

- 보안 머리: `application/pdf` 응답만 CSP의 `frame-ancestors 'self'`(우리 화면의 틀에만, 남의 사이트는 그대로 막힘, `core/security.py` `PDF_CSP`). 그 밖은 `'none'` 그대로
- `view_type`은 공공문서 원본 PDF 보기(`/api/docs/<프로젝트>/inputs/view/<이름>`, 조각 63 `docs/docs_flow.md`)도 쓴다
- 글은 서버가 크기를 보지 않는다. 1MB 상한은 화면(10.2절)이 정한다

## 9. 저장소 지도 · 배경

- 폴더 지도를 먼저 두고, DB는 설명 정보가 커질 때 다시 본다
- 지금은 DB를 들이지 않음: 그림은 DB를 써도 폴더에 둔다. 설명 정보(자세 기록 · 목록)는 파일로 충분

### 9.1 지도(`backend/var/`)

| 폴더 | 담는 것 |
|---|---|
| `design/backgrounds/` | 배경 그림. 낱장은 맨 위, 폴더는 한 단계(`<폴더>/<파일>`). 상황판이 뜰 때 700으로 만든다 |
| `design/poses/` | 자세 기록 `used.jsonl` · 목록 순서 `lists.json` · 자세 그림 `used/<키>.png`(`synth_service.py`, `docs/pose3d.md`) |
| `synth/body/` | 자세 편집기 작업 파일만: 초안 `draft.json` · 미리보기 `out/` · `tmp/` · 엔진 로그 |
| `uploads/` | `POST /api/uploads`로 올린 파일(칸 종류 `upload` · `media`가 받음. 지금 화면(`frontend/static/*.js`)에는 이 경로로 올리는 곳이 없고 API로만). 배경은 넣지 않음 |
| `jobs/` · `runs/` · `checkpoints.sqlite` | 작업 · 흐름 실행 기록과 결과 |

### 9.2 배경 이름 · 칸 종류 `bg`

- 값 = 저장소 기준 이름: `파일.png` 또는 `폴더/파일.png`(`bg_name`)
  - 폴더 이름 규칙은 올린 파일 이름의 앞부분(`\w[\w .()-]*`, UTF-8 255바이트 이하), 파일은 올리기 이름 규칙에 확장자 `png` · `jpg` · `jpeg` · `webp`. NFC로 바꿔 본다
  - 하위 폴더째 올리면 폴더 이름을 `_`로 이어 한 단계로(`가/나/a.png` -> `가_나/a.png`, 화면 `synth.js`가 이름을 만듦)
- 칸 종류 `bg`: 자세 미리보기 · 묶음(Blender · mann3d) · 2D 생성 · 조건 보기 · 흐름 `yolo_synth`의 배경 칸
  - 서버가 `design/backgrounds/`의 일반 파일(링크 아님, 링크 폴더 아님, `bg_path`)만 받아 절대 경로로 바꿈
  - 실행 입력 · 자세 기록에는 이름만 남김
- 영상 합성의 배경(칸 종류 `media`)은 `uploads/` 그대로

### 9.3 배경 API

- `GET /api/backgrounds/{이름}`: 배경 그림(`bg_path` + 첫 바이트가 그림일 때만, 그 밖 404). 배경 고르기 창이 쓴다
- `POST /api/backgrounds?name=<이름>`: 배경 올리기(8.1절과 같은 길: 50MiB · 임시 파일 · `os.link`, 같은 이름 409, 폴더는 없으면 700으로 만듦, 폴더가 링크거나 폴더가 아니면 400 "폴더가 맞지 않습니다")
- 목록(`backgrounds_list`): 맨 위 그림 + 폴더 한 단계 안 그림(링크 · 규칙 밖 제외), 이름 = `파일` · `폴더/파일`, 최근 것부터 `UPLOADS_LIST`(2000)개. `GET /api/synth`의 `backgrounds` 칸으로 나간다(`docs/yolo_detect.md`)

## 10. 화면

### 10.1 작업 칸(`#jobs`, `frontend/static/jobs.js`)

- 독립 ES 모듈. `main.js`와 주고받는 것이 없다. 실행 목록(`runs.js`) · 공공문서 칸(`docs.js`) · 판정 칸(`gen.js`)이 도우미(`el` · `option` · `request` · `fieldForm` · `fieldValues` · `fileLink` · `pickList` · `ask` · `showFiles`)를 가져다 쓴다
- 칸 구성(조각 24 `docs/rules.md`): 거르기 줄(칩 셋 `전체` · `실행중` · `실패 · 중단`(실패 · 중단됨 · 취소됨), 수 붙음, 격리 경고 칩 "격리 꺼짐" · "bwrap 없음"은 그때만) / 누를 수 있는 목록(배지 · 이름 · 시각, 조각 14) / 상세(배지 · 이름 · [취소](도는 것만) · 메타 줄 · 진행 막대 · 메시지 · 결과 파일 · 출력)
  - 메타 줄: 시작 시각 · 걸린 시간 · 종료 코드(0이 아닐 때) · 이유 · 격리 꺼짐
  - 작업을 시작하는 칸 폼 · 올리기는 이 칸에 없다(도구는 흐름 · 합성 화면 · Docs가 시작)
- 요청 도우미: `fetch` + `AbortSignal.timeout` 15초(올리기만 10분), 401이면 `location.href = "/enter"`. 거절 문구는 대화 기록 칸이 아니라 이 칸의 오류 줄에
- 상태 이름: 실행중 · 취소 중 · 종료 · 실패 · 취소됨 · 중단됨("상황판이 다시 떠서 이 작업은 중단됐습니다")
- 진행 막대: 값은 요약의 `progress`(없으면 값 없는 막대), 끝난 작업은 진행 값이 없으면 막대를 숨김
- 기록 줄: 진행 글 · `stdout` · `stderr` · `error`, 최근 300줄만 남긴다. 도구 결과 원문은 보이지 않는다(조각 24)
- 결과 파일: 맨 위 파일은 줄, 폴더는 접힌 한 줄(파일 수 · 크기) 아래에(서버 순서 그대로), `files_more`면 "파일이 더 있습니다(서버에서 직접)"
- [취소]: 확인창 `ask("이 작업을 취소할까요?")`(조각 72 `docs/home.md`, 브라우저 `confirm()` 아님)
- 조회: 고른 작업이 실행 중 · 취소 중이고 칸이 펼쳐져 있고 탭이 보일 때만 1초마다(`more`면 바로 다음). 끝 상태를 받으면 멈추고 목록을 다시 받는다. 숨으면 멈추고 보이면 바로 한 번. 조회 실패는 5초 뒤 다시
  - `after`는 받은 기록 수가 아니라 받은 마지막 `seq`로 두고 그 이하 줄은 건너뛴다. 취소 · 다시 보임으로 조회가 겹쳐도 같은 줄을 두 번 그리거나 뒤 기록(stderr 끝 · 결과 파일)을 건너뛰지 않는다. 늦게 온 답이 머리줄을 1초 안 앞 상태로 그릴 수는 있다
- 만드는 법: `createElement` + `textContent`만. 속성은 코드에 적은 고정값과 숫자 칸 범위의 속성 대입뿐
  - 받기 고리는 `fileLink` 한 곳: `a.href = "/api/jobs/" + encodeURIComponent(id) + "/files/" + (조각마다 encodeURIComponent)`. `test_web.py`가 그 줄(`FILE_LINK`)이 정확히 1번인지 본다
  - 이름은 서버가 거른 것만 온다(올리기 이름 규칙 · 파일 목록의 조각 검사). 그래서 `encodeURIComponent`가 짝 없는 서로게이트로 `URIError`를 내지 않는다

### 10.2 결과 파일 큰 보기

결과 파일 줄을 누르면 받지 않고 화면 위 큰 보기로 연다. 볼 수 없는 파일만 받기(줄 끝 ↓)

| 파일 | 보기 | 주소 |
|---|---|---|
| png · jpg · jpeg · webp | 그림 | `/api/jobs/<id>/image/<경로>` |
| mp4 · webm | 영상(재생 막대) | `/api/jobs/<id>/video/<경로>` |
| pdf | 브라우저 PDF 보기를 틀(iframe)에 | `/api/jobs/<id>/view/<경로>` |
| txt · md · json · csv · yaml · yml · log, 1MB 이하 | 글자 그대로(`textContent`) | 같은 `/view/` |
| 그 밖(pptx · docx · zip · gif · mov · 1MB 넘는 글) | 받기 | `/files/` |

- 갈래는 이름 끝으로 고른다(`FILE_KINDS`: 아이콘 · 색 · 경로 낱말 `image` · `video` · `view` · 요소). 글 1MB는 `TEXT_MAX`(1 << 20)
- `<dialog id="file-view">` 하나: 위 보기 칸, 아래 줄(이전 · n / N · 다음 · 경로 · 받기 · 닫기). Docs 장 그림 큰 보기와 같은 꼴(`showFiles`는 Docs도 씀)
- 이전 · 다음은 그 작업의 볼 수 있는 파일 전체(목록 순서), 끝에서 다음은 처음으로. ←/→ 키도(영상에 초점이 있으면 영상이 받음). 바깥(배경)을 누르거나 Esc면 닫힘
- 닫으면 보기 칸을 비운다(영상 멈춤 · 틀 내림)
- 브라우저에 PDF 보기가 없으면(`navigator.pdfViewerEnabled` 거짓) 틀 대신 "이 브라우저는 PDF를 화면 안에서 보여 주지 못합니다. 받아서 여세요"(Docs처럼 글 주소가 있으면 글로)
- 정적 검사(`test_web.py`): `jobs.js`의 `.src`는 고정 앞부분 + 인코딩 조각 주소 하나(`VIEW_SRC`)뿐, 경로 낱말은 `image` · `video` · `view`만

## 11. 보안

### 11.1 지키는 것

| 안전장치 | 작업에서 |
|---|---|
| Host · Origin 검사 | `Guard` 그대로. 쓰기 경로(시작 · 취소 · 올리기)도 Origin을 본다. 요청 검사 표 시험에 새 경로가 들어간다 |
| 본문 크기 제한 | 그대로(입장 4KiB · 나머지 1MiB, 길이를 밝히지 않는 본문 거절). 올리기 경로만 `UPLOAD_MAX`, 처리기도 바이트를 센다 |
| 쿠키 입장 | 모든 경로에 쿠키가 필요하다. 내려받기 링크도 같은 출처라 쿠키가 가고(`SameSite=Strict`), 다른 사이트에서 건 링크에는 안 간다 |
| ASCII JSON | `events.jsonl` · `meta.json` · `job.json` · `result.json` · API 응답 기본값 |
| CSP 머리말 | 그대로(PDF 보기만 `frame-ancestors 'self'`). `jobs.js`는 `src`로만 부르고 외부 주소 · 인라인이 없다(정적 검사). 내려받기 응답에도 같은 머리말 |
| 글자로만(`textContent`) | 도구 이름표 · 칸 이름 · 진행 글 · 파일 이름 · 글 보기 모두 글자로. 주소는 고정 앞부분 + `encodeURIComponent` 조각뿐 |
| 프로세스 신원 | 띄운 직후 PID · 시작 시각 · 명령줄을 적고, GPU 작업은 GPU 0에 붙었는지 감시해 아니면 끈다 |
| 기록 실패 처리 | 작업 도중 기록이 실패하면 도구를 끄고 끝날 때까지 기다린 뒤 실패로 남긴다. 시작 때 실패하면 사전에서 빼고 폴더를 지운다. 끝 처리 단계 실패는 다음 단계를 막지 않고 `finally`가 자리를 돌려준다 |
| 자식 환경변수 허용 목록 | `child_env()` + 작업 고정값뿐. `nvidia-smi` 조회도 `child_env()` |
| uvicorn 1개 | 작업 상태와 자리 셈이 프로세스 메모리에 있어 여러 프로세스로 띄우면 "GPU 작업 1개"가 깨진다 |
| 재시작하면 중단됨 | 남은 프로세스는 시작 시각 · 명령줄이 같을 때만 묶음째 끈다 |

### 11.2 위험과 막는 법

| 위험 | 막는 법 |
|---|---|
| 아무 명령이나 실행 | 등록표(코드)의 이름만, 스크립트 · 실행기 경로는 고정(실행기는 config), 값은 `job.json`으로만 |
| 세션(Claude)이 등록된 스크립트를 고쳐 실행기로 돌림 | 고정 거부 규칙 `Edit(//mnt/data0/agent-dash/tools/**)`. 셸로 쓰는 길(`>` · `cp` · `sed -i`)은 못 막아(`write_outside`도 파일 도구만, `docs/rules.md`) 실수 방지 수준 |
| 도구가 출력 폴더 밖에 씀 | bwrap(`/` 읽기 전용, `out/` · `tmp/`만 쓰기, `/dev/shm`은 작업 전용), bwrap을 못 찾으면 시작하지 않음, 꺼진 상태는 화면에 "격리 꺼짐" |
| 도구가 비밀 파일을 읽음 | `masks()`가 키 · 소켓 · 입장 토큰 · 사용자 인증 자리를 칸 안에서 가린다(3.3절, 조각 48) |
| 도구가 상황판보다 오래 삶 | `--die-with-parent` + PID 공간(`--unshare-pid`) + 묶음 신호 + 재시작 때 신원 대조 끄기 |
| 요청 스레드가 정리되며 작업이 죽음 | `Popen`은 작업 전용 스레드에서만(프로세스가 끝날 때까지 산다) |
| 남의 프로세스를 끔 | 우리가 띄운 묶음(새 세션, 묶음 번호 = 첫 프로그램 PID)에만 숫자로 신호. 재시작 때는 PID · 시작 시각 · 명령줄이 같을 때만. 이름으로 찾아 끄지 않는다. GPU 위의 남의 프로세스에는 신호를 보내지 않고 우리 작업이 비킨다 |
| GPU 0에서 학습과 겹침 | 시작 전 확인 · 감시 · 바로 SIGKILL로 비킴 · GPU 작업 1개 · 학습 큐 관문(생성) |
| CPU를 다 씀 | 스레드 합 `cpu_slots` · niceness 10 · 스레드 수 환경변수 |
| 주소의 작업 ID · 파일 경로로 밖의 파일을 읽음 | ID는 사전에서 찾기만, 경로는 11.3절 |
| 받은 파일이 브라우저에서 열려 스크립트로 돎 | 받기는 `attachment` · `application/octet-stream` · `nosniff` · CSP. 보기는 첫 바이트가 맞는 그림 · 영상 · PDF와 `text/plain`만(HTML · SVG 없음) |
| 도구 출력이 너무 많아 기록 · 메모리가 큼 | 작업당 1만 줄 · 한 줄 64KiB · `msg` 500자 · `stdout` 2000자 · `stderr`는 파일 끝 4000자만 읽음 · 결과 64KiB |
| 칸 값 · 도구 출력의 `NaN` · 서로게이트로 응답이 깨짐 | 칸 검사 400(유한한 수만), 400 문구에 받은 값 없음, 결과는 `allow_nan=False`를 지나야 받음, 응답 · 기록 · 상태 파일 모두 ASCII JSON |
| `nvidia-smi`가 멈춤 | `Popen` + `communicate(5초)`, 시간 초과면 kill만 하고 기다리지 않음. 감시는 3번 연속 실패면 끈다 |
| 끝 처리 중 예외로 작업이 "실행 중"에 남음 | 실행 스레드 `finally`에서 메모리 상태를 끝으로, 단계마다 감쌈 |
| 디스크 가득 | 올리기는 임시 파일을 지우고 500, 시작은 되돌리고 500, 도구는 스스로 실패(종료 코드 1) |

### 11.3 경로 탈출

| 탈출 | 올리기 이름 | 받기 · 보기 경로 | 도구 쓰기(출력 폴더) | 파일 목록 · `upload` 칸 |
|---|---|---|---|---|
| `..` · `.` | `\w`로 시작해야 해 400 | 조각 검사 404. 글자 그대로의 `..`는 브라우저 · httpx가 보내기 전에 지우고, `%2e%2e`는 서버가 `..`로 풀어 여기서 걸림 | 경로를 어떻게 써도 `out/` · `tmp/` 밖은 읽기 전용 마운트(bwrap) | 목록은 `scandir` 이름이라 해당 없음. `upload`는 올리기 이름 규칙 |
| 절대 경로 · `/` · `\` | 허용 글자가 아니라 400 | 빈 첫 조각 · 역슬래시 404 | 위와 같음 | `upload`는 이름 하나를 `var/uploads/`에 붙인다 |
| 심볼릭 링크 | 임시 파일은 `O_EXCL`(있으면 링크여도 실패), 최종은 `os.link`(링크가 있어도 `FileExistsError` 409) | `realpath`가 `out/` 안이어야 함(밖을 가리키는 파일 · 중간 폴더 링크 404, 안을 가리키는 링크는 받음) | 링크로 밖을 가리켜도 쓰기는 읽기 전용 마운트에 막힘. `tmp/` 지우기는 `shutil.rmtree`(링크를 따라가지 않음) | 목록은 링크를 따라가지 않고 일반 파일만. `upload` · `bg`는 링크면 400 |
| 제어 글자 · 방향 바꾸기 · 너비 없는 글자 · 서로게이트 | NFC 뒤 허용 정규식 밖이라 400 | 조각 검사 404 | 해당 없음 | 받기 조각 검사를 못 지나는 이름은 목록에서 빼고 `files_more` |
| 하드 링크 | 해당 없음 | 검사하지 않음: bwrap 안에서는 마운트를 못 넘고(`link(2)` EXDEV), 도구는 읽을 수 있는 것을 어차피 복사할 수 있다 | 같은 이유 | 같은 이유 |

### 11.4 GPU 점유를 잘못 읽는 경우

| 경우 | 막는 법 |
|---|---|
| `nvidia-smi` 실패 · 시간 초과 · 모양 다른 줄 · 모르는 글 | 엄격 해석: 시작 전 503, 감시는 3번 연속이면 끈다 |
| 다른 컨테이너의 프로세스가 목록에 안 보임 | 시작 전 사용 메모리 `gpu_idle_mib`로 409. 도는 동안 새로 온 것은 못 잡음(한계) |
| 사용 메모리 `[N/A]` | 프로세스는 있는 것으로 센다. 상주로 봐주지 않는다(시작 전 409, 감시 중이면 비킴) |
| 재부팅 뒤 GPU 번호가 바뀜 | 0번 UUID가 `gpu_uuid`가 아니면 503 |
| 우리 GPU 작업이 도는 중 | 메모리 상태로 먼저 409, 조회하지 않음 |
| 시작 전 확인과 띄우기 사이에 학습이 들어옴 | 띄운 직후 첫 감시 조회에서 남의 것 -> 우리 작업 SIGKILL |
| 막 끝난 우리 프로세스가 `getpgid`에서 안 보임 | 두 번 연달아 보일 때만 남의 것 |
| 감시 조회 중에 우리 프로세스가 끝남 | "끝내는 중"이거나 대표가 끝났으면(`exited()`) 감시는 아무것도 하지 않는다 |
| 우리 손자(데이터 로더 일꾼)가 GPU에 붙음 | 바깥에서 본 묶음 번호가 대표 PID와 같으면 우리 것 |

## 12. 시험

- 작업 시험은 claude를 부르지 않는다(가짜 claude 설정 그대로). GPU는 가짜 `nvidia-smi`로만 본다. 실제 GPU를 쓰는 시험은 없다: `gpu_hold.py`를 직접 돌리는 시험은 PC(윈도우)에서만 돈다(GPU 서버에는 `libcuda.so.1`이 있어 그대로 돌면 계산 문맥을 만든다)
- bwrap은 PC에서 끈다(config `bwrap: null`). 명령은 만드는 함수를 PC에서도 시험하고, 실제 격리는 리눅스 · bwrap이 있을 때만
- 리눅스에서만 도는 시험은 `skipif`로 표시한다: `/proc/self/stat`이 있고 `os.killpg`가 있을 때(`LINUX`) · `shutil.which("bwrap")`이 찾을 때(`BWRAP`). GPU 서버의 `uv run pytest`에서 돈다
- conftest: config에 `bwrap: null` · 가짜 `nvidia_smi` · 가짜 `gpu_uuid`를 더하고, 시험용 등록표(`jobs.TOOLS`를 바꿔 끼움) · `start_job` · `wait_job` · `job_events` 도우미. 모듈 상수는 바꿔 끼운다
- 윈도우 가상환경의 `python.exe`는 실제 파이썬을 자식으로 띄우는 실행기다: `Popen`의 PID와 도구의 `getpid()`가 다르고 도구의 `getppid()`가 `Popen`의 PID. 그래서 가짜 도구는 PC에서 부모 PID를 GPU 목록에 적는다(리눅스는 자기 PID)

PC에서 도는 범위와 리눅스에서만 도는 시험

| 갈래 | PC(윈도우) | 리눅스에서만(GPU 서버) |
|---|---|---|
| 등록 · 칸 · API · 응답 ASCII · 경로 표 · 정적 검사 | 모두 | - |
| 실행 · 진행 · 결과 · 끝 처리 · 기록 상한 | 모두(bwrap 끔) | niceness 10(bwrap 끔) |
| 요청 스레드보다 오래 사는 작업 | `Popen`을 부른 스레드가 그 작업의 실행 스레드 | 곧 끝나는 스레드로 시작한 작업이 끝까지(bwrap) |
| 취소 | 대표 프로세스(`terminate`) · 상태 | 묶음째(`child`) · `stubborn` 단계 올리기 |
| 재시작 | `interrupted` · `broken` · `.part` 지우기 | 신원이 같은 남은 묶음만 끔(손자까지) |
| GPU(가짜 `nvidia-smi`) | 시작 전 · 감시 · 두 번 보기(PID로 우리 것, `getpgid`를 가짜로 끼워 보이는 남의 PID) | 손자 PID를 묶음 번호로 우리 것 · 비킬 때 바로 SIGKILL(`stubborn`) |
| 올리기 | 이름 · 크기 · 409 · 쓰기 실패 | 권한 600 |
| 받기 · 보기 | 조각 검사 · 하위 폴더 · 머리말 · 끝난 작업만 · PDF · 글 형식 | 링크(밖 · 안 · 중간 폴더) · UTF-8이 아닌 이름 |
| bwrap | 명령 만들기 함수(가림 · 묶음 · 등록표 칸 포함) · 못 찾으면 503 | 탈출(`/dev/shm` · 다른 마운트 포함) · PID 공간 · 종료 코드 · 현재 폴더 · niceness · 상황판과 다른 묶음 |
| `gpu_hold.py` 직접 실행 | 종료 코드 1(라이브러리 없음) | 돌리지 않음 |

가짜 도구(`backend/tests/fake_tool.py`, `job.json`의 칸으로 동작을 정함)

| 칸 | 하는 것 |
|---|---|
| `steps` · `delay` | 진행 줄 n개, 줄 사이 초 |
| `rc` | 끝 종료 코드(0 · 1 · 2 · 7) |
| `result` | 마지막 `{"result": …}` 줄(`NaN`이 든 것 · 64KiB 넘는 것 포함. 넘는 것은 한글 1만 5천 자: 줄은 UTF-8 약 45KB라 줄 상한 안이고 ASCII JSON으로는 약 90KB라 결과 상한 밖) |
| `noise` | JSON 아닌 줄 · 배열 JSON · 2000자 넘는 줄 · 범위 밖 `progress`(1.5 · 글자 · `NaN`) · `msg` · `result`에 JSON 이스케이프 `\ud800` · UTF-8이 아닌 바이트 |
| `long` | 줄바꿈 없는 200KiB(`\r`로 진행을 그리는 꼴) 뒤 보통 진행 줄(시험은 `LINE_MAX`를 1000으로 바꿔 끼워 잘린 길이까지 봄) |
| `flood` | 진행 줄 n개를 쉬지 않고(기록 상한) |
| `files` | `out/` 아래 파일 · 하위 폴더 · 한글 이름 · 바깥을 가리키는 링크 · 안을 가리키는 링크 · 바깥을 가리키는 중간 폴더 링크 · UTF-8이 아닌 이름(리눅스) |
| `escape` | out 밖(작업 폴더 · `var` · 시험 임시 폴더 · `/tmp` · 홈 · `/run/user/<uid>` · `/dev/shm`)과 `out` · `TMPDIR`에 쓰기를 해 보고 결과에 담는다 |
| `dump` | argv · 환경변수 · 현재 폴더 · niceness · config를 작업의 `out/dump.json`에 |
| `stubborn` | SIGINT · SIGTERM을 무시한다(리눅스) |
| `child` | 손자 프로세스를 띄운다. 명령줄에 시험마다 다른 표시를 넣어 바깥 `/proc`에서 찾는다(PID 공간 안의 PID는 바깥과 다름) |
| `leave` | 손자(같은 표시)를 남기고 본체만 끝난다 |
| `gpu` | 가짜 `nvidia-smi` 상태 파일에 자기 PID(또는 손자 PID)와 UUID를 적어 GPU에 붙은 것처럼(bwrap 끔에서만 PID가 바깥과 같음) |
| `stderr` | stderr에 n자(끝 4000자만 남는지) |

- 가짜 `nvidia-smi`(`backend/tests/fake_nvidia_smi.py --state <파일>`): 상태 파일의 `gpus`(`[번호, UUID, 사용, 전체]`, 기본은 0번 = 설정의 UUID · 사용 5) · `apps`(`[UUID, PID, 사용]`)로 두 조회에 답한다. 없는 PID를 적으면 다른 컨테이너의 프로세스 흉내. `mode`: `ok` · `fail`(종료 코드 9) · `garbage`(모양 다른 줄) · `hang`(시간 제한 상수보다 오래 잠) · `na`(사용 메모리 `[N/A]`) · `noproc_text`("No running processes found" 한 줄). 부를 때마다 호출 수를 적는다
- 화면 시험 `frontend/tests/jobs.test.mjs`(가짜 DOM · 가짜 fetch, pytest의 node 시험이 같이 돌림): 겹친 조회, 결과 파일 줄 모양(볼 수 있으면 단추, 아니면 받기 고리), 큰 보기의 갈래 · 주소 · 넘기기 · 키 · 닫기, PDF 보기 없음 안내
- 변형 시험: 새 안전장치를 하나씩 일부러 깨면 맞는 시험이 실패하는지 본다(등록표 · 칸 검사 · 400 문구 · bwrap 쓰기 묶기 · bwrap 없음 거절 · 빈 `CUDA_VISIBLE_DEVICES` · 상태로 세기 · 시작 실패 되돌리기 · 실행 스레드의 `Popen` · 끝 처리 `finally` · 줄 길이 상한 · GPU 시작 전 · 감시 · 두 번 보기 · 바로 SIGKILL · 묶음 신호 · 신원 대조 재시작 · `.part` 지우기 · 응답 ASCII · 올리기 이름 규칙 · 같은 이름 409 · 받기 조각 검사 · 실제 경로 · 일반 파일 · 끝난 작업만 · 내려받기 머리말 · 기록 상한 · 경로 표 · `seq` 건너뛰기 · `exited()`)

## 한계 · 미실측

한계
- bwrap은 쓰기만 막는다: 도구는 사용자가 읽을 수 있는 것 중 `masks()`가 가리지 않은 것을 모두 읽는다. 키 파일 `var/keys` · 입장 토큰 `var/token` · 소켓 `var/run` · 사용자 인증 자리는 칸 안에서 가린다(조각 48 `docs/rules.md`, `docs/api_keys.md` '보안'). 도구는 저장소에 고정된 우리 코드이고, `m3d_preview`(조각 6)는 config `m3d_src`의 저장소 밖 생성 코드를 `m3d_python`으로 돌리며, 새 3D 엔진(`body_preview` · `body_batch` · 합성 탭 엔진)은 저장소 밖 실행 파일 Blender와 인체 모델(config `blender_exe` · `hbm_blend`, sha256은 `tools/design/3d/image/blender/ASSETS.md`)을 돌린다(GPU 서버 자리 `/mnt/data0/agent-dash/ext/`는 고정 거부 규칙이 세션의 고치기 · 지우기 · 옮기기를 막음). 네트워크도 열려 있다(`net: false`인 공공문서 변환 · 발표 자료 빼고). 같은 계정이라 받아들인다
- 격리는 실수 방지이지 경계가 아니다: `--ro-bind`여도 유닉스 소켓 연결은 된다(커널 동작, GPU 서버 미실측). 사용자 서비스 관리자로 밖에서 띄우는 길(`systemd-run --user`)은 `/run/user/<uid>` 가림이 막는다
- `/dev`를 통째로 넘기고 `/dev/shm`만 덮어 `/dev/mqueue` · SysV IPC에 남는 쓰기는 막지 않는다(`--unshare-ipc`는 GPU 서버 미실측이라 더하지 않음)
- 비킬 때까지(감시 간격 + 조회 시간) 몇 초 동안 학습이 메모리 부족으로 죽을 수 있다(미실측, 재현하지 않는다: 학습을 해칠 수 있음). `nvidia-smi`에 안 보이는 사용은 시작 전에만 사용 메모리로 잡고, 도는 동안 새로 온 안 보이는 사용은 못 잡는다. 세션(Claude)이 띄운 GPU 일은 이 확인을 거치지 않는다
- `--die-with-parent` · PID 공간이 생각대로 안 들어 바깥 bwrap만 죽고 안쪽이 남으면, 재시작 때 신원을 대조할 수 없어 끄지 않는다
- 묶음이 모두 끝난 직후 같은 번호의 새 묶음이 생기면 단계 올리기 신호가 갈 수 있다(PID는 차례로 나눠 주어 20초 안에 한 바퀴 돌 일이 사실상 없음)
- bwrap이 꺼진 때(시험): 도구가 `setsid`로 떼어 띄운 프로세스와 본체가 끝난 뒤 남은 손자에 신호가 닿지 않는다(규약으로 금지). 남은 손자가 물려받은 stdout을 쥐고 있으면 줄 읽기가 끝나지 않아 작업이 "실행 중"에 남고 자리를 쥔다. 리눅스는 취소(묶음 신호)로 풀리고 PC는 안 풀린다. 대표가 끝난 뒤 남은 손자는 감시도 끄지 않는다
- 올린 파일 이름은 주소에 실린다. 시스템 저널에 남지 않게 서비스는 uvicorn 접근 기록을 끈다(`--no-access-log`). 서비스 파일 없이 손으로 띄울 때는 이 옵션을 직접 준다
- PC(윈도우)는 묶음 신호가 없어 취소가 대표 프로세스만 끄고, 상황판을 끄면 도구가 끝까지 돈다(PC 시험 한계)
- 학습 큐 관문은 러너가 셸 스크립트이고 쉴 때 `sleep`만 띄운다고 본다(다른 꼴 러너면 셸 이름 · 쉼 판정을 config로)

GPU 서버 리눅스 · bwrap 시험으로 확인한 가정(틀리면 오른쪽을 고친다)

| 가정 | 확인한 시험 | 틀리면 |
|---|---|---|
| bwrap이 안쪽 명령의 종료 코드를 그대로 돌려준다 | 종료 코드 1 · 2 · 7 | 끝 상태를 `result` 줄 기준으로 |
| `--unshare-pid`: 본체가 끝나거나 바깥 bwrap이 죽으면 PID 공간의 남은 프로세스가 모두 끝난다 | `child` · `leave` | 빼고 대표가 끝난 뒤 `killpg`로 남은 묶음을 끈다(약 5줄) |
| `Popen(cwd=out)`을 bwrap 안쪽이 이어받는다 | `dump` | `--chdir <out>`을 더한다 |
| `--tmpfs /dev/shm`이 `--dev-bind /dev` 위에 따로 붙는다 | 탈출 시험의 `/dev/shm` | 빼고 한계로 적는다 |
| `--ro-bind / /`가 사용자가 쓸 수 있는 다른 마운트(`/run/user/<uid>` 등)도 읽기 전용으로 묶는다 | 탈출 시험의 다른 마운트 | 그 마운트를 `--ro-bind`로 따로 덮는다 |
| 띄운 직후 `setpriority(PRIO_PGRP)`로 묶음의 모든 프로세스(bwrap 안쪽 포함)가 10(bwrap이 안쪽을 막 만드는 순간과 겹치면 빠질 수 있는 아주 짧은 창) | `dump`(bwrap 켜고 끔) | bwrap 켜짐에만 안쪽에 `nice -n 10`을 다시 넣는다 |

미실측(배치 · 실제 도구로 확인하고 틀리면 오른쪽을 고친다)

| 미실측 | 가정 | 확인 | 틀리면 |
|---|---|---|---|
| `--die-with-parent` | 상황판이 죽으면 바깥 bwrap · 도구가 함께 끝난다 | 긴 작업 도중 서비스 재시작 -> 남은 프로세스 없음 | 재시작 때 신원 대조 끄기에 기댄다(지금도 있음) |
| 묶음 SIGINT | 바깥 bwrap이 바로 죽고 도구는 SIGKILL로 끝난다(정리 시간 없음), 신호가 안쪽에 닿는다 | 취소 -> 끝나는 시간 | 도구 정리가 필요해지면 안쪽 PID에만 먼저 보낸다 |
| 읽기 전용 홈 | 도구가 홈 캐시(`~/.cache` 등)에 못 써도 돈다 | 실제 도구 | `XDG_CACHE_HOME` · `MPLCONFIGDIR`를 작업 `tmp/`로 |
| 빈 `CUDA_VISIBLE_DEVICES` | CPU 도구에 GPU가 안 보인다 | `sample_gpu`를 CPU 도구 환경으로 한 번 돌려 실패 확인 | `-1`로 바꿔 보고, 그래도 보이면 등록표의 `gpu`만 믿는다 |
| `nvidia-smi` 출력 | 계산 프로세스가 없으면 빈 출력, 숫자 칸은 정수, 남의 프로세스도 보인다 | 빈 GPU 0 · 학습 중 각각 조회(읽기만) | `gpu_state()`와 가짜만 고친다 |
| `nvidia-smi`의 PID | 상황판이 보는 PID와 같다(서버가 컨테이너 안이면 다를 수 있음) | `sample_gpu` 1회 | 붙음 감시 · 비키기를 "시작 뒤 GPU 0 계산 프로세스 수"로 바꾸거나 뺀다 |
| 빈 GPU 0의 사용 메모리 | 1024MiB 아래 | 빈 GPU 0 조회 | `gpu_idle_mib` |
| 조회 시간 | 1초 안팎(시간 제한 5초) | 시간 재기 | 시간 제한 · 감시 간격 |
| 계산 문맥 메모리 | `sample_gpu`(문맥 + 64MiB)가 계산 프로세스 목록에 보이고 수백 MiB를 쓴다 | `sample_gpu` 1회 | - |
| GPU 서버 코어 수 | 8 자리가 여유 있다 | `nproc` | `cpu_slots` |
| 하드 링크 | `var/`가 있는 파일 시스템이 `os.link`를 받는다 | 올리기 1회 | 올리기 잠금 + 있는지 확인 + `os.replace`(약 +5줄) |
| 본문 전 413 | 브라우저가 413 응답 대신 연결 오류를 볼 수 있다 | 화면을 거치지 않고 1회 | 문구만 |
| 터널 너머 올리기 | 50MiB가 10분 안에 간다 | PC · 폰에서 1회 | 상한 · 시간 제한 |
| 폰 Chrome 올리기 · 내려받기 | 파일 고르기 창 · `filename*` 한글 이름이 된다 | 폰 | - |
| 안드로이드 크롬의 PDF 틀 | 못 보여 주면 받기 안내가 뜬다(`navigator.pdfViewerEnabled`) | 폰 | - |
| 배경 수백 장 폴더 첫 열기 | 배경 고르기 창이 견딜 만한 시간에 연다 | 폰 · PC에서 1회 | - |

## 조각 찾아보기

| 조각 | 무엇 | 이 문서의 절 |
|---|---|---|
| 5 | 긴 작업 실행기 · 파일: 등록표 · 칸 검사 · bwrap 실행 · 진행 기록 · 취소 · 재시작 정리 · GPU 0 확인 · 올리기 · 받기 · 작업 칸 · 시험 | 1 ~ 8.2 · 10.1 · 11 · 12 · 한계 · 미실측 |
| 34 | 작업별 저장소 지도: 배경 저장소 `var/design/backgrounds/`(칸 종류 `bg` · 배경 올리기 · 보기 · 목록) · 자세 기록 `var/design/poses/` · `uploads/`는 올린 파일만 | 9 · 2.2(`bg`) · 6(`.part` 지우기) |
| 39 | 작업 칸 결과 파일 화면 보기: `/view/` 경로(PDF 첫 바이트 · 글 이름 끝) · PDF만 `frame-ancestors 'self'` · 큰 보기 창 | 8.3 · 10.2 |
