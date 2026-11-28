# Short Drama Google Flow Pipeline - 구현 및 웹 분리 운영 계획 (`PLAN_FLOW.md`)

> **기준 문서:** [`PRD_FLOW.md`](./PRD_FLOW.md)  
> **브랜치:** `upgrade_re01`  
> **핵심 목표:** 기존 Higgsfield 파이프라인을 100% 무손상 보존한 상태에서, **Google Flow CLI (`gflow-cli`) 전용 엔진 + 10대 고밀도 모션 연출 스킬 + 대시보드 양방향 모델 동기화·분리 운영 체계**를 단계적으로 구축한다.

---

## 1. 아키텍처 분리 설계 (Zero-Regression Isolation)

```text
pipeline/
├── stage5_higgsfield.py          # 🔒 기존 Higgsfield 경로 (무변경, 100% 보존)
├── stage4_keyframes.py           # 🔒 기존 Higgsfield 키프레임 경로 (공통 유틸만 재사용)
├── continuity.py                 # 🔁 공통 연속성 판정 (Policy 7 그대로 공유)
├── stage6_cut.py                 # 🔁 공통 24fps 컷 편집 + STT 오타교정 + 하드섭 (그대로 공유)
└── providers/                    # 🆕 엔진 분리 계층
    ├── __init__.py               # provider 판별 (`is_flow_model`, `resolve_provider`, 교차 검증)
    ├── flow_client.py            # gflow-cli 저수준 래퍼 (GFLOW_CLI_UPDATE_CHECK=0, --json, 프로필 직렬 락, jitter)
    ├── flow_prompt_builder.py    # 10대 고밀도 모션 프롬프트 빌더 (Named-Source Lighting, 1.5~3.8s S1~S6, Anti-Clone 등)
    └── flow_pipeline.py          # Flow 전용 Stage 2(t2i+2k업스케일) / Stage 4(i2i) / Stage 5(i2v/r2v/2단계 state_ref) 오케스트레이터
```

### 1.1 모델 ID 네임스페이스 분리 (충돌 0%)
- **Higgsfield 모델 ID (기존 그대로):** `seedance_2_0_mini`, `seedance_2_0`, `seedance_2_5`, `nano_banana_2_1`, `nano_banana_pro` 등
- **Google Flow 모델 ID (`flow:` 접두사 고정):**
  - **비디오:**
    - `flow:omni-1.2-flash` *(Flow 기본 / 3~15초 1초 단위 / R2V 최대 7장 / 360p·720p)*
    - `flow:omni-flash` *(4·6·8·10초 / R2V 최대 7장)*
    - `flow:veo-fast` *(4·6·8초 / R2V 최대 3장 / 고속 고품질)*
    - `flow:veo-lite` *(4·6·8초 / R2V 최대 3장 / 최저가)*
    - `flow:veo-quality` *(4·6·8초 / I2V 전용, R2V 불가)*
  - **이미지:**
    - `flow:nano-2.1` *(Flow 기본 / NARWHAL / 최대 10장 ref)*
    - `flow:nano-pro` *(GEM_PIX_2 / 고화질 디테일 / 최대 10장 ref)*
    - `flow:nano2-lite` *(HARBOR_SEAL / 경량 / 최대 3장 ref)*
    - `flow:imagen4` *(IMAGEN_3_5 / 최대 3장 ref)*

> **왜 `flow:` 접두사를 쓰나?**  
> `model.startswith("flow:")` 한 줄로 어느 계층(프론트엔드, API, CLI, 테스트)에서나 즉시 엔진을 판별할 수 있고, 향후 모델이 추가돼도 Higgsfield 모델 ID와 절대 충돌하지 않는다.

---

## 2. 웹 대시보드 분리 운영 및 양방향 자동 동기화 기획

### 2.1 상단 Global Model Curation Bar 개편
현재 `dashboard/index.html`의 상단 바(`globalVideoModel`, `globalImageModel`)를 **엔진 연동형 컨트롤 바**로 업그레이드한다:

```text
[ 엔진: (● Higgsfield) | (Google Flow) ]  |  비디오 모델: [▼]  |  이미지 모델: [▼]  |  [Flow 전용 상태바: 프로필 ▼ · ● 세션정상 · 2K업스케일 ☑ · 워터마크제거 ☑]
```

### 2.2 비디오 ↔ 이미지 모델 양방향 자동 동기화 규칙 (핵심 요구사항)
1. **드롭다운 `<optgroup>` 구분:** `globalVideoModel`과 `globalImageModel` 모두 `<optgroup label="Higgsfield">`와 `<optgroup label="Google Flow">`로 나뉘어 표시된다.
2. **비디오 모델을 Flow(`flow:*`)로 변경 시:**
   - `activeProvider` → `"flow"` 자동 전환
   - `globalImageModel`이 Higgsfield 모델이면 → 자동으로 Flow 이미지 모델(`flow:nano-2.1` 또는 마지막 선택 Flow 이미지 모델)로 즉시 전환 + 토스트 알림 표시
   - Flow 전용 상태바(프로필, 세션 상태, 2K 업스케일, 워터마크 제거) 표시
3. **이미지 모델을 Flow(`flow:*`)로 변경 시:**
   - `activeProvider` → `"flow"` 자동 전환
   - `globalVideoModel`이 Higgsfield 모델이면 → 자동으로 Flow 비디오 모델(`flow:omni-1.2-flash` 또는 마지막 선택 Flow 비디오 모델)로 즉시 전환 + 토스트 알림 표시
4. **반대로 둘 중 하나를 Higgsfield 모델로 변경 시:**
   - `activeProvider` → `"higgsfield"` 자동 전환
   - 나머지 드롭다운도 Higgsfield 모델(`seedance_2_0_mini` / `nano_banana_2_1` 또는 마지막 선택 Higgsfield 모델)로 즉시 전환 + Flow 전용 상태바 숨김
5. **엔진 스위치 버튼 직접 클릭 시:**
   - 두 드롭다운 모두 해당 엔진의 마지막 선택(또는 기본) 모델로 일괄 전환.
6. **백엔드 이중 안전장치 (Defense in Depth):**
   - `/api/run_stage`, `/api/render_single_keyframe`, `/api/render_single_take`, `/api/run_auto_production` 진입 시 `validate_provider_pair(video_model, image_model)` 실행.
   - 만약 한쪽만 `flow:`이고 다른 쪽이 Higgsfield 모델이면 **크레딧 소진 전 HTTP 400으로 즉시 차단**한다.

### 2.3 프로젝트별 엔진 상태 영구 저장 (`provider_settings.json`)
- 저장 경로: `outputs/<project>/provider_settings.json`
- 저장 필드:
  ```json
  {
    "provider": "flow",
    "video_model": "flow:omni-1.2-flash",
    "image_model": "flow:nano-2.1",
    "flow_profile": "",
    "flow_project_id": "proj_xxxx",
    "upscale_master_2k": true,
    "remove_watermark": false,
    "jitter_seconds": 3.0
  }
  ```
- **분리 운영 효과:** 기존 Higgsfield 프로젝트(`rolex_chairman` 등)를 열면 자동으로 `Higgsfield` 모드로 복원되고, 새 Flow 프로젝트(`13_플로우테스트` 등)를 열면 자동으로 `Google Flow` 모드로 복원되어 프로젝트 간 설정이 절대 섞이지 않는다.

### 2.4 엔진별 단계 작동 차이 (웹 UI & 백엔드 분기)

| 단계 | Higgsfield 선택 시 (기존 유지) | Google Flow 선택 시 (신규 분리 경로) |
|---|---|---|
| **Stage 1·3 (바이블·브레이크다운)** | 기존 `bible.md`, `breakdown.md` 사용 | `flow-drama-director` 규칙 자동 주입: 1.5~3.8초 마이크로 샷(`S1`~`S6`), `generation_mode`(`i2v`/`r2v`), 광원·공간 기하학·심리 목표·배경 격리 메타데이터 생성. `veo-*` 선택 시 8초 초과 세그먼트 경고 표시 |
| **Stage 2 (마스터 시트)** | `higgsfield generate create` 16:9 | `flow image t2i --aspect 16:9 --project <id>` + (옵션 ON 또는 캐릭터 3인 이상 시) `flow image upscale --scale 2k` → 기존 `slice_master_sheet()`로 `sheet.png` + `face.png` 추출 |
| **Stage 4 (키프레임)** | `keyframe` / `state_reference` 앵커 생성 (`previous_frame`만 생략) | **세그먼트 모드별 차별 작동:**<br>• `r2v` 세그먼트 → **키프레임 생성 생략** (카드에 `"R2V 멀티샷 직결 (ref N장)"` 표시)<br>• `previous_frame` → **키프레임 생략** (`"직전 끝 프레임 I2V 연결"`)<br>• `state_reference` → **키프레임 생략** (`"영상 단계 2단계 상태합성 i2i→i2v"`)<br>• `keyframe` (`i2v`) → `flow image i2i --aspect 9:16 --ref ...` (최대 10장) 생성 |
| **Stage 5 (영상 테이크)** | `stage5_higgsfield.py` (Seedance `start_image` + `image_references` + `video_references` 동시 전달) | `flow_pipeline.py` 실행:<br>• `r2v` → `flow video r2v --ref ...` (Omni ≤7장, Veo ≤3장) + 10대 고밀도 모션 프롬프트<br>• `keyframe` → `flow video i2v --initial-frame <keyframes/segXX.png>`<br>• `previous_frame` → 끝 프레임 추출 → `flow video i2v --initial-frame <prev_end.png>`<br>• `state_reference` → **[1] `flow image i2i` (끝 프레임+인물/장소/소품, 해시 캐시) → [2] `flow video i2v`**<br>+ 프로필 직렬 락 + `jitter` + (옵션 시) `cut-mark` 워터마크 제거 + STT `end_cut_risk` 검수 |
| **Stage 6 (최종 컷)** | 24fps + 무음 트리밍 + STT 오타교정 + 하드섭 | **100% 동일 공유** (`stage6_cut.py`) |

---

## 3. 단계별 상세 구현 태스크 (Implementation Tasks)

### Task 1: Flow 전용 연출·스토리보드 스킬 제작 (`flow-drama-director`)
- **산출물:** `/Users/gwn/.gemini/config/skills/flow-drama-director/SKILL.md`
- **내용:**
  - 벤치마크에서 추출한 **10대 고밀도 모션·텐션 규칙** 완비 (실제 광원 지정, 100% 레퍼런스/신장/실물 크기 앵커, 보폭 기반 공간 기하학 + 카메라 측 고정 + 시선 벡터 맵, 진행형 오프닝, 수학적 발화 횟수/구간/침묵 잠금, 심리적 목표, 텐션 템포, 1.5~3.8초 마이크로 샷 6대 기재 항목, 보이스 캐스팅 대사, 5대 금지 + Anti-Clone Lock).
  - Flow 모델별 길이 예산(`omni-1.2-flash`: 3~15초 / `veo`: 4·6·8초) 및 `r2v`(멀티샷 ≤7장) vs `i2v`(초기 프레임 완전성) 결정 트리.
  - `breakdown.json` 작성 시 스토리보드에 자동 반영되는 필드 규격 및 자가 검증 체크리스트.

### Task 2: Flow CLI 저수준 클라이언트 (`pipeline/providers/flow_client.py`)
- `GFLOW_CLI_UPDATE_CHECK=0` 강제 주입 + subprocess 실행 + stdout 배너 오염 방어 JSON 파서.
- `check_auth_status(profile)` / `list_auth_profiles()`.
- `ensure_flow_project(project_dir, project_name, profile)` → `outputs/<project>/flow_project.json` 생성·재사용.
- 프로필 단위 `threading.Lock` (동일 프로필 Chromium 충돌 원천 방지) + 요청 간 `jitter` 삽입.
- 커맨드 빌더 및 실행기: `image_t2i`, `image_i2i`, `image_upscale`, `video_i2v`, `video_r2v`, `video_upscale`.

### Task 3: Flow 고밀도 모션 프롬프트 빌더 (`pipeline/providers/flow_prompt_builder.py`)
- `breakdown.json` + `bible.json` + 선택된 레퍼런스 리스트를 받아 **10대 모션 블루프린트** 형식의 Flow 전용 프롬프트 조립.
- `r2v` 모드: 번호 매긴 `Image reference 1..N` (장소 → 인물 → 소품, 모델 한도 초과 시 캐릭터당 `sheet.png` 1장 자동 압축) + `In frame only` + `Opening state` + `S1..SN` + `Restrictions (Anti-Clone 포함)`.
- `i2v` 모드: 시작 프레임 앵커 락 + 모션/시선/발화 윈도우/종료 `Living Motion` 중심 압축 프롬프트.
- `state_reference` 1단계 `i2i` 프롬프트: *"이전 끝 프레임의 구도를 복제하지 말고 복장·손/소품·조명만 유지한 채 새 앵글로 촬영"* 지시 + 입력 해시 계산.

### Task 4: Flow 파이프라인 오케스트레이터 (`pipeline/providers/flow_pipeline.py`) & `config.yaml`
- `config.yaml`에 `provider: "higgsfield"` 기본값 및 `flow:` 섹션 추가(기존 `video`/`image` 키 무변경).
- Stage 2(마스터 시트 + 2K 업스케일), Stage 4(키프레임 `i2i`, `r2v`/`previous_frame`/`state_reference` 자동 스킵), Stage 5(`r2v` / `i2v` / 2단계 `state_reference` 해시 캐시 / 길이·해상도·레퍼런스 사전 검증 / 선택적 `cut-mark` 연동) 구현.
- `run_pipeline.py`에 `--provider flow` CLI 플래그 추가.

### Task 5: 웹 대시보드 API & UI 분리 통합 (`dashboard_server.py`, `dashboard/index.html`)
- **신규 API:**
  - `GET /api/models` 확장: `higgsfield` + `flow` 모델 목록(`provider` 태그 포함) 및 각 엔진 기본값 반환.
  - `GET /api/flow/status`: `flow auth list` + 기본 프로필 세션 상태 반환.
  - `POST /api/provider_settings`: 프로젝트별 `provider_settings.json` 저장.
  - `POST /api/segment_generation_mode`: 세그먼트별 `i2v` / `r2v` 오버라이드 저장.
- **기존 실행 API 분기:** `execute_stage_task`, `execute_single_keyframe_task`, `execute_single_take_task`, `execute_auto_production` 최상단에서 `validate_provider_pair()` 후 `provider == "flow"`면 `flow_pipeline`으로 라우팅, `"higgsfield"`면 기존 코드 그대로 실행.
- **UI 구현:**
  - 엔진 스위치 + 비디오/이미지 드롭다운 **양방향 자동 동기화** + Flow 전용 상태바.
  - Stage 3 브릿지 요청 시 Flow 프로젝트면 `flow-drama-director` 지침 자동 전달.
  - Stage 4/5 카드에 Flow 모드별 배지(`R2V 6 refs`, `I2V Keyframe`, `I2V Prev Frame`, `2-Step State Ref`) 및 `i2v`/`r2v` 토글 표시.

### Task 6: 무과금 단위 테스트 & 실전 검증
- `tests/test_flow_provider.py`:
  - `flow:` 접두사 판별 & 양방향 모델 불일치(HTTP 400) 차단 테스트
  - `omni-1.2-flash`(3~15초, 7 ref) / `veo`(4·6·8초, 3 ref) / `veo-quality`(0 ref) 사전 검증 테스트
  - 2단계 `state_reference` 해시 캐시 히트/미스 테스트
  - 10대 모션 프롬프트 빌더 출력 검증 (`Restrictions`, `Anti-Clone`, `Image reference 1..N`, 발화 윈도우)
  - 기존 전체 테스트 스위트(`PYTHONPATH=. python3 tests/run_all_tests.py`) 100% 통과(Higgsfield 무회귀 증명)
- 실전 테스트: `flow auth status` 확인 후 3~4세그먼트 미니 프로젝트로 Stage 2 → 4 → 5 → 6 E2E 검증.

---

## 4. 완료 기준 (Definition of Done)
1. 기존 Higgsfield 프로젝트 실행 및 기존 테스트 8종이 100% 동일하게 통과한다.
2. 대시보드에서 비디오/이미지 중 어느 하나를 Flow로 바꾸면 나머지 하나가 즉시 Flow 모델로 자동 동기화되며, 서버에서도 불일치 조합이 차단된다.
3. Flow 프로젝트의 스토리보드에 1.5~3.8초 고밀도 마이크로 샷과 `i2v`/`r2v`·광원·공간 기하학·심리 목표가 반영되고, Stage 2→4→5→6이 끊김 없이 완주된다.

