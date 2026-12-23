# 엔진 나 외부 자료

- git에는 넣지 않는다(실행 파일 · 모델은 저장소의 `ext/`(git 제외)에 둔다). 경로를 주는 차례: 상황판 작업은 `job.json`의 고정 칸 `blender_exe` · `hbm_blend`(config 같은 이름 칸에서 옴), 띄워 둔 채(`--serve`)와 손으로 돌릴 때는 `--blender` · `--blend`, 그다음 환경변수 `BLENDER_EXE` · `HBM_BLEND`
- Blender 스레드(`-t`): `job.json`의 `threads` 또는 `--threads`(상황판은 4, 0이면 모든 코어)
- 확인일: windows 2026-12-11 · linux 2026-12-12

| 자료 | 받은 곳 | 약관 | sha256 |
|---|---|---|---|
| Blender 4.5.17 LTS 휴대용(windows-x64 zip) | `download.blender.org` 공식 zip(`blender-4.5.17-windows-x64.zip`) | GPL(Blender 프로그램, 따로 실행만 하고 코드에 섞지 않음) | zip `282b9bfc14065d6341c0d70d83992f80bde09d99e0099bff260c94bbec93803d`(공식 sha256 파일과 같음) |
| Blender 4.5.17 LTS(linux-x64 tar.xz, GPU 서버) | `download.blender.org` 공식 tar.xz(`blender-4.5.17-linux-x64.tar.xz`) | GPL(위와 같음) | tar.xz `b7d09d1aa7c346fed1e56390e815dbf1589d47324734fbad9e2007fe75ca0b8d`(공식 sha256 파일과 같음) |
| Human Base Meshes 묶음 v1.4.1 | `download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip`(blender.org 데모 파일 쪽) | CC0(데모 쪽 표기, `.blend` 안 자산 정보 `license`도 CC0) | zip `811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515` · 안의 `human_base_meshes_bundle.blend` `3c121505651140ceb4d69fd1d8923f7788ffadd81672f5be14845a5f2c75c137` |

## 쓰는 것

- 물체 `GEO-body_male_realistic`(쉼 자세 A 자세, 키 1.684m, 기본 꼭짓점 10,582 · 다중 해상도 3단계)와 두 눈 물체만 남기고 나머지는 지운다
- 묶음에는 뼈대(armature)가 없다: `render.py`가 뼈 15개(골반 · 척추 · 머리 · 좌우 위팔 · 아래팔 · 손 · 허벅지 · 정강이 · 발)를 만들고 자동 가중치(`ARMATURE_AUTO`)로 붙인다. 관절 자리는 `kin.py`의 `MESH`(꼭짓점 단면을 재어 정함)
- 다중 해상도 렌더 단계 기본 1(환경변수 `HBM_LEVEL` 0 ~ 3)

## 여는 방식

- `blender -b --factory-startup`, `open_mainfile(..., use_scripts=False)`: 받은 `.blend` 안의 스크립트 · 파이썬 드라이버를 돌리지 않는다(`-Y` 안 씀)
- 묶음 안의 드라이버(`mask_arms` 등)는 다른 물체 것이라 "invalid driver" 경고만 나고 결과에 영향 없음
