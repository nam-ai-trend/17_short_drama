# Short Drama Studio (Google Flow CLI Pipeline) - PRD

> **문서 목적:** 기존 Higgsfield(`Seedance 2.0 / 2.5`) 파이프라인의 검증된 숏폼 드라마 연출·일관성·후처리 노하우를 **100% 계승**하되, 실행 엔진을 **Google Flow CLI (`gflow-cli` / `flow`)**로 완전히 분리·독립 통합하기 위한 제품 요구사항 정의서(PRD)이다.

---

## 1. 프로젝트 개요 및 핵심 원칙 (Overview & Core Principles)

### 1.1 제품명 및 목표
- **제품명:** Short Drama Google Flow Pipeline (Dual-Engine Architecture)
- **목표:** 대본 기획 → 스토리 바이블 → 마스터 에셋 시트 → 브레이크다운(스토리보드) → 키프레임 → 영상 테이크 → 24fps 최종 컷·자막까지의 전 과정을 **Google Flow CLI (`flow`)**로 안정적으로 제작할 수 있게 한다.
- **대상 CLI:** `gflow-cli` (`flow` / `gflow`, 검증 기준 `v0.96.1+`)

### 1.2 절대 원칙: Higgsfield ↔ Flow 완전 격리 (Zero-Regression Isolation)
1. **코드 및 실행 경로 분리:** 기존 `pipeline/stage5_higgsfield.py` 및 Higgsfield CLI 호출 경로는 수정하지 않고 그대로 보존한다. Flow 전용 실행 로직은 별도 프로바이더 모듈(`pipeline/providers/flow_provider.py` 등)로 완전히 격리한다.
2. **프로젝트/세션 단위 엔진 선택:** 사용자가 `Higgsfield`와 `Google Flow` 중 하나를 명시적으로 선택하며, 선택된 엔진에 따라 **모델 목록, 레퍼런스 상한, 영상 길이 검증, 연속성 실행 전략, CLI 커맨드**가 독립적으로 라우팅된다.
3. **공통 자산 100% 재사용:** 대본(`.fountain`), 스토리 바이블(`bible.json`), 브레이크다운(`breakdown.json`), 연속성 판정(`continuity_plan.json`), 최종 컷·자막(`stage6_cut.py`)은 두 엔진이 공통 포맷으로 공유한다.

---

## 2. Higgsfield 제작 노하우 → Google Flow 이식 매트릭스

Higgsfield 파이프라인에서 실전 검증된 핵심 요소 중 **그대로 계승할 것**과 **Flow CLI 특성에 맞게 재설계할 것**을 명확히 구분한다.

### 2.1 100% 그대로 계승하는 공통 제작 자산
| 영역 | 계승 요소 | 적용 단계 |
|---|---|---|
| **서사 구조** | 인과적 서사 (`Why? → Bridge → Aha! → Earned Payoff`), 가변 러닝타임 (30초 고정 금지) | 기획 / Stage 1, 3 |
| **인물·배경 설계** | 역할별 안면 아키타입(획일적 아이돌 얼굴 금지), 배경 100% 무인화, 공간 배치(`상/중/하`, `좌/중/우`) 및 비례 명시 | Stage 1 (`bible.md`) |
| **마스터 시트 체계** | 16:9 마스터 시트 3종(캐릭터/배경/오브제) 생성 + 4인 단위 페이지 분할 + 정면(0~40%)/45도(40~65%)/전신(65~100%) 슬라이싱(`sheet.png` + `face.png`) | Stage 2 (`stage2_assets.py`) |
| **시네마틱 연출 v2.5** | 14대 카메라 라이브러리 & 광학 렌즈 매핑(`crash_zoom` 배제, 첫 프레임 앵커 락), 25대 신체 해부학적 감정 연기 라이브러리 | Stage 3, 5 |
| **공간·물리 규칙** | 180도 가상선 축 고정, 3D Z축 깊이 지목 규칙(대각선 앞쪽 지목, OTS 지목 샷 전진 `push-in` 금지), 정지 사진 금지(`Living Motion`), 소품 시선 오리엔테이션(피켓 금지) | Stage 3, 4, 5 |
| **오디오·대사 규칙** | 순수 다이제틱 사운드 전용(`Absolutely no music, only diegetic sounds`), 발화 전후 0.5초 호흡 버퍼, 수학적 발화 타임윈도우 블록, 렌더 직후 STT `end_cut_risk` 검수 | Stage 3, 5 |
| **장면 연속성 판정** | `continuity.py` Policy 7 (Antigravity CLI 기반 인접 샷 쌍 비교 → `keyframe` / `previous_frame` / `state_reference` / `needs_review`) | Stage 4, 5 |
| **최종 컷 & 자막** | 24fps 고정, Whisper STT 기반 무음 자동 트리밍(`lead 0.30s / tail 0.40s / ending 0.80s`), 대본 참조 Bigram 자모 오타 교정, 의미 단위 1줄 와이드(`53px`) 하드섭 번인 | Stage 6 (`stage6_cut.py`) |

### 2.2 Google Flow CLI 특성에 맞게 재설계/추가하는 요소
| 항목 | Higgsfield (Seedance 2.0) | Google Flow CLI (`flow`) | Flow 설계 대응 |
|---|---|---|---|
| **이미지 생성** | `nano_banana_2_1` (`--image`, 최대 14장) | `flow image t2i` / `i2i` (`nano2.1` / `nano-pro`, `--ref` 최대 **10장**) | 기본 1K 생성. 4인 이상 마스터 시트는 `flow image upscale --scale 2k` 연계 |
| **비디오 모델 & 길이** | `seedance_2_0_mini` / `seedance_2_0` (4~15초 정수) | **`omni-1.2-flash`** (**3~15초 1초 단위**, 기본), `omni-flash` (4/6/8/10초), `veo-lite`/`veo-fast`/`veo-quality` (4/6/8초) | **기본 모델: `omni-1.2-flash`** (현재 브레이크다운과 100% 호환). Veo 선택 시 8초 초과 세그먼트 사전 경고 |
| **I2V + 레퍼런스 동시 전달** | `--start-image` + `--image-references` 동시 가능 | ❌ **분리됨**: `video i2v`는 `--initial-frame`(+선택 `--end-frame`) 전용이며 `--ref` 불가. `video r2v`는 `--ref` 전용(Omni 최대 7장, Veo 최대 3장)이며 시작 프레임 불가 | **키프레임 선고정(`i2i` 최대 10장) → `i2v` 애니메이션**을 표준으로 채택 + 특수 씬은 `r2v` 선택 지원 |
| **동영상 레퍼런스** | `--video-references` (무음 이전 테이크 mp4) | ❌ **미지원** (비디오 파일 레퍼런스 없음. 서버 연장 `video extend`만 8초 단위 존재) | `state_reference`를 **2단계 이미지 경유(`i2i` 상태 합성 → `i2v`)**로 재설계 |
| **워터마크** | 없음 | Flow/Veo 우측 하단 다이아몬드(스파클) 워터마크 발생 가능 | Stage 6 전 **선택적 `cut-mark` 자동 제거 후처리** 지원 |
| **인증 & 실행 방식** | API/토큰 기반 CLI | Chrome 브라우저 세션 기반(`ui_automation`), 동일 프로필 병렬 불가 | 프로필별 **직렬 실행 락**, 사전 `flow auth status` 점검, `GFLOW_CLI_UPDATE_CHECK=0` 강제, Anti-bot `jitter` |
| **프로젝트/에셋 관리** | 매 요청 파일 업로드 | `--project <flow_project_id>` 단위 에셋 재사용 | 드라마 프로젝트별 `flow_project.json`에 Flow 프로젝트 ID 매핑·재사용 |

---

## 3. 캐릭터·배경·소품 일관성 5대 전략 (Flow Consistency Architecture)

Flow는 `i2v`에서 `--ref`를 동시에 받지 못하고 `--video-references`도 없으므로, **일관성의 무게중심을 이미지 단계(`i2i`)와 스토리보드 설계 단계로 끌어올리는 5대 전략**을 표준화한다.

### 전략 1: 고해상도 16:9 마스터 시트 + `face.png` 분리 추출 (Stage 2)
- `flow image t2i` (또는 수동 오버라이드)로 16:9 마스터 시트 3종(`characters`, `scenes`, `props`) 생성.
- 캐릭터 시트는 4명 단위 페이지 분할 + `정면 얼굴(0~40%) / 45도 얼굴(40~65%) / 전신(65~100%)` 고정 그리드를 유지한다.
- 3인 이상 캐릭터 마스터 시트는 기본 1K 생성 직후 **`flow image upscale <media_id> --scale 2k`**를 자동 실행(설정으로 ON/OFF 가능)하여 슬라이싱된 `face.png`의 이목구비 해상도를 확보한다.
- 모든 에셋은 드라마 전용 Flow `--project <id>` 내부에 생성/업로드되어 이후 단계에서 동일 파일 재업로드 없이 참조된다.

### 전략 2: 키프레임 선(先)고정 → `i2v` 애니메이션 표준 경로 (`keyframe` 모드)
- **Stage 4 (Keyframes):** 씬 첫 프레임에 등장하는 인물(`face.png` + `sheet.png`) + 배경(`base.png`) + 핵심 소품(`sheet.png`, ≤2)을 조합(최대 10장 한도 준수)해 **`flow image i2i --aspect 9:16 --ref ...`**로 완벽한 9:16 시작 프레임을 먼저 만든다.
- **Stage 5 (Takes):** 검증된 키프레임을 **`flow video i2v --initial-frame <segXX.png> --model omni-1.2-flash --duration <N>`**에 넣어 움직임·표정·대사를 생성한다.
- **이유:** `i2i`(Nano Banana 2.1 / Pro)는 최대 10장 레퍼런스로 얼굴·의상·배경·소품을 정확히 고정하는 능력이 매우 높고, 이를 `i2v`의 첫 프레임으로 잠그면 비디오 모델이 얼굴이나 배경을 제멋대로 바꾸는 현상을 원천적으로 억제할 수 있다.

### 전략 3: 동일 구도 연속 동작 연결 (`previous_frame` 모드)
- `continuity_plan.json`에서 동일 장소·동일 시각·동일 구도로 판정된 세그먼트는 키프레임을 별도 생성하지 않는다.
- 직전 테이크(`seg(N-1)_take01.mp4`)의 마지막 프레임을 `extract_previous_end_frame()`으로 추출(검은 화면·단색 프레임 감지 시 중단)한 뒤, **`flow video i2v --initial-frame <prev_end.png>`**로 즉시 연결한다.
- *(확장 옵션)* 시작 상태와 종료 상태가 모두 명확한 브릿지 샷은 `--end-frame <target.png>` 보간(최대 10초) 또는 Veo `flow video extend` 옵션을 선택적으로 지원한다.

### 전략 4: 동일 장소 구도 전환 연결 (`state_reference` 모드 — 2단계 이미지 경유)
- Flow는 `--video-references`를 지원하지 않으므로, 동일 장소·동일 시각에서 카메라 앵글/화자가 바뀌는 경우 아래 **2단계 파이프라인**으로 물리적 상태(손, 소품, 의상, 조명)를 승계한다:
  1. **Step A (상태 반영 새 구도 이미지 생성):** `[직전 테이크 끝 프레임 PNG (참고 1: 현재 물리 상태·조명·배경 연속성)] + [현재 씬 인물 face.png/sheet.png] + [고정 장소 base.png] + [핵심 소품]` (총 10장 이하) → **`flow image i2i`**로 새 구도의 9:16 시작 프레임 생성.
     - 입력 해시(직전 테이크 + 프롬프트 + 레퍼런스 + 모델)로 캐싱(`state_ref_frames/segXX.png`)하여 재실행 시 불필요한 재생성을 방지한다.
     - 프롬프트에 *"이전 프레임의 구도를 복사하지 말고, 인물의 복장·손/소품 상태·공간 조명만 유지한 채 새 카메라 앵글로 촬영하라"*를 명시한다.
  2. **Step B (I2V 렌더링):** 생성된 `state_ref_frames/segXX.png`를 **`flow video i2v --initial-frame`**에 투입하여 영상 생성.

### 전략 5: 고밀도 멀티샷 텐션 씬을 위한 `r2v` 전략 (Omni 1.2 Flash 최대 7장 직결)
- **핵심 발견:** 12~15초 세그먼트 안에 4~6개의 촘촘한 컷 전환(Wide → OTS → Low Close → Profile → Extreme Close)을 몰아넣는 고긴장감 대치 씬에서는, `i2v`(시작 프레임 1장 고정)보다 **`flow video r2v --model omni-1.2-flash --ref ...` (최대 7장)**가 캐릭터·배경·소품 전원의 일관성을 모든 컷 전환에 걸쳐 유지하는 데 압도적으로 유리하다.
  - 예: `[Ref 1: 고정 장소 1장] + [Ref 2~4: 주요 인물 3명] + [Ref 5~6: 핵심 소품 2개] = 총 6장` → `omni-1.2-flash` 7장 한도 안에 완벽히 수납!
- **모드 선택 기준 (자동/수동 라우팅):**
  - **`r2v` 권장:** 한 세그먼트(10~15초) 내 **3컷 이상 다중 앵글 전환**이 일어나거나, 첫 프레임에 없던 인물이 중간 컷에 등장하는 대치/토론 씬 (`omni-1.2-flash` 최대 7장, `veo` 최대 3장, 초과 시 캐릭터당 `sheet.png` 1장 압축).
  - **`i2v` 권장:** 직전 테이크 끝 프레임을 정확히 이어야 하는 **`previous_frame`**, 직전 상태를 2단계 이미지 합성으로 승계하는 **`state_reference`**, 또는 **1~2컷 중심의 구도 고정 씬(`keyframe`)**.

---

## 4. 고밀도 시네마틱 모션 & 텐션 엔진 (High-Tension Motion Architecture)

단조로운 정적 화자 샷을 탈피하고, 첨부 레퍼런스 영상 및 벤치마크 프롬프트 수준의 **촘촘하고 숨 막히는 긴장감과 정교한 모션**을 Flow에서 재현하기 위해 아래 **10대 모션·프롬프트 설계 원칙**을 표준화한다.

### 4.1 10대 모션·연출 구성 요소 (Mandatory Prompt Blueprint)
1. **실제 광원 지정 & 광학 질감 고정 (Named-Source Lighting & Realism Lock):**
   - 추상적 "cinematic lighting" 대신 **공간의 구체적 광원·방향·명암 대비·색감·공기감**을 명시한다.
   - 표준 문구: `Realism cinematic, real skin with pores and small marks, natural eyes, people and set lit only by this place's named sources: [창문/천장등 등 광원 위치, 빛이 떨어지는 영역 vs 어둡게 남는 영역(dim), contrast, 컬러 팔레트, still/clear air]. Framed on the rule of thirds, with a light anamorphic lens character: softly oval out-of-focus highlights in the background.`
2. **레퍼런스 100% 고정 + 신장·실물 크기 앵커 (Ref Lock + Scale Anchor):**
   - 모든 참조 이미지에 번호·역할·불변 상태·상대 키·실물 크기를 못 박는다.
   - 장소: `Image reference 1 (location ...): ..., 100% as in the reference; [문 닫힘 유지 등 불변 조건].`
   - 인물: `Image reference N (character ...): face, hair, body and clothes 100% as in the reference; [상대 신장: about half a head taller than X / 착석 유지 등].`
   - 소품: `Image reference M (prop ...): ..., 100% as in the reference; at its real size: one person holds it in one hand.`
3. **출연진 한정 + 보폭 기반 공간 기하학 + 카메라 측 고정 + 시선 벡터 맵:**
   - `In frame only:`로 등장인물 전원(나이·엑스트라 복장 톤 포함)을 한정한다.
   - 인물 간 거리를 **보폭/어깨너비(`about twelve paces`, `two body widths`, `one person's width`)**로 배치한다.
   - **카메라 측 잠금(Camera Side Lock):** `The camera always stays on the [window/panelling] side:`로 180도 가상선과 인물별 Screen Left/Right 영토를 선언한다.
   - **시선 벡터 맵:** 누구를 볼 때 어느 방향(`screen left` / `screen right`)으로 보는지 명시하고 `Eyelines never at the camera.`를 강제한다.
4. **오프닝 물리 블로킹 스냅샷 (`Opening state:`):**
   - 0.0초 시점의 **렌즈 최전경 → 중경 → 원경** 3단 깊이와, 정지 자세가 아닌 **진행 중인 미세 동작(`mid-stride`, `mid-turn`, `one hand lifting`)**으로 시작 상태를 정의한다.
5. **수학적 발화 횟수·구간·침묵 잠금 (Exact Speech Windowing):**
   - 인물별 총 발화 횟수 + 시작~종료 초 + 외곽 침묵 구간을 수학적으로 선언한다:
     - `[인물] speaks aloud [N] times between [X]s and [Y]s and never again; silent before [X]s and from [Y]s to the end.`
   - `All speech is in Korean. Only the words inside double quotation marks are ever spoken aloud; every voice direction and every other word of this text stays silent.` + 무대사 샷 명시(`No speech in S1, S6.`).
6. **인물별 심리적 목표 & 태도 동사 (Psychological Dramatic Objectives):**
   - 세그먼트 내 각 인물의 심리적 목표를 1문장으로 명시해 미세 표정과 긴장감을 유도한다:
     - `[인물] is out to [구체적 목적]; [신체적 태도] with [zeal / resilience / perseverance / persistence].`
7. **명시적 텐션 템포 태그 (`Pace:`):**
   - `Pace: tense` / `Pace: tense and building` / `Pace: sharp and confrontational` 등 세그먼트의 리듬 밀도를 최상단에 선언한다.
8. **1.5~3.8초 초고밀도 마이크로 샷 시퀀스 (`S1`~`S6` per 12~15s segment):**
   - **핵심 모션 강화 기법:** 하나의 긴 대사(4~6초)도 한 샷에 뭉개지 않고 **2개 샷으로 쪼개어** 텐션을 끌어올린다 (예: OTS 발화 시작 2.1초 → 로우 앵글 클로즈업 핸드헬드 3.0초 / 프로필 2.0초 → 눈썹~입술 익스트림 클로즈업 스태틱 2.0초).
   - **모든 마이크로 샷(`S#`)의 6대 필수 기재 항목:**
     1. **초 단위 타임코드:** `S1 0.0-1.5s`, `S2 1.5-3.6s` (1.5~3.8초 간격)
     2. **해부학적 프레이밍 컷라인:** `cut at the collarbones`, `cut at the chest`, `extreme close, brows to lips`, `over X's shoulder`
     3. **공간 랜드마크 기준 카메라 물리 위치:** `from the window wall beside the near end of the long table, eye height`, `low, from the window-side corner`
     4. **카메라 무빙 교차 리듬:** `slow push in` ↔ `handheld` ↔ `static`(익스트림 클로즈업 압박용)을 연속 중복 없이 교차
     5. **렌즈 기준 정밀 시선·미세 동작·발화 싱크:** `eyes passing just right of the lens, level, and staying there`, `hand jabbing toward screen right`, `brows drawn level`, `jaw firm, mouth closed, shoulders rising and settling once`, `his voice begins as ... / his voice ends`
     6. **배경 격리(Background Isolation):** 샷 뒤쪽에 보이는 배경 요소를 딱 1~2개로 한정(`only blurred frosted glass behind him`, `only the dim wood panelling behind her`)하여 배경 환각·이질감 원천 차단
9. **화자→청자 보이스 캐스팅 대사 블록 (Voice & Target Dialogue Block):**
   - `S# (start-end) [화자] to [청자], [나이/성별 음색], [감정 톤]: "[한국어 대사]"`
   - 군중/오프스크린 대사는 `one voice from among them, no face in sync`로 립싱크 오류 방지.
10. **5대 철벽 금지 조항 (Restrictions & Anti-Clone Lock):**
    - 음악 전면 금지 (`no score, no soundtrack, no background music, no melody, no drone, no pad, no sting, no swell`)
    - 인위적 효과음 금지 (`no whoosh, no boom, no impact hit, no riser`)
    - 순수 다이제틱 사운드 전용 (`Only diegetic sound: the characters' voices and the natural sounds of this place`)
    - **엑스트라 얼굴 복제 금지 (`Anti-Clone Lock`):** `Background people never copy the face or hair of any image reference; each referenced character appears once, as themselves.`
    - 발화 창 외 립싱크 금지 (`No words but the quoted lines, each only inside its own Audio window; outside them no one on screen speaks, whispers or mouths a word.`)

### 4.2 Flow 15초 세그먼트 분할 호환 규칙
- 벤치마크 프롬프트(27~29초, `S1`~`S12`)는 `omni-1.2-flash` 최대 길이(15초)를 초과하므로, **Flow 파이프라인에서는 이를 12~15초 단위의 2개 연속 세그먼트로 자동 분할**한다:
  - 예: **Segment 1 (0~15s, `S1`~`S6`)** + **Segment 2 (0~14s, `S7`~`S12`)**
  - 두 세그먼트 사이는 `continuity.py`를 통해 `previous_frame` 또는 2단계 `state_reference`로 자연스럽게 연결하며, 동일한 `Named-Source Lighting`, `Camera Side Lock`, `Ref Lock` 블록을 공유해 이질감 없는 30~90초 드라마를 완성한다.

---

## 5. Google Flow 전용 연출·스토리보드 스킬 설계 (`flow-drama-director`)

Flow의 물리적 특성(`i2v` / `r2v` 분기, 모델별 길이 제약, 레퍼런스 상한)과 **제4절의 10대 고밀도 모션 엔진**이 **스토리보드(`breakdown.json`) 작성 시점부터 자동으로 반영**되도록 전용 스킬을 구축한다.

### 5.1 스킬 개요
- **스킬명:** `flow-drama-director` (경로 예정: `/Users/gwn/.gemini/config/skills/flow-drama-director/SKILL.md`)
- **역할:** 대본 → 바이블 → 브레이크다운 → 키프레임/비디오 프롬프트 전 과정에서 Google Flow(Nano Banana + Omni 1.2 Flash / Veo 3.1)에 최적화된 **고밀도 1.5~3.8초 마이크로 샷 스토리보드**와 일관성 규칙을 강제한다.
- **적용 지점:**
  - Flow 엔진이 선택된 프로젝트의 Stage 1(바이블), Stage 3(브레이크다운), Stage 4(키프레임), Stage 5(비디오 프롬프트) 템플릿 및 에이전트 브릿지 프롬프트에 자동 주입.

### 5.2 스토리보드(`breakdown.json`)에 반드시 반영할 Flow 최적화 규칙
1. **초고밀도 1.5~3.8초 마이크로 샷 분할 & 무빙 교차:**
   - 12~15초 세그먼트 1개당 **4~6개의 마이크로 샷(`S1`~`S6`)**을 배치한다. 긴 대사는 발화 도중에도 OTS → 클로즈업, 프로필 → 눈썹-입술 익스트림 클로즈업으로 컷을 쪼개어 긴장감을 극대화한다.
   - 모든 샷에 **해부학적 컷라인(`cut at the collarbones`, `brows to lips`)**, **공간 랜드마크 기준 카메라 위치**, **렌즈 기준 시선 방향**, **배경 격리 요소**, **무빙 교차(`slow push in` ↔ `handheld` ↔ `static`)**를 의무 기재한다.
2. **세그먼트별 `generation_mode` (`i2v` vs `r2v`) 명시 및 초기 프레임 완전성 규칙:**
   - `i2v` 세그먼트: 시작 프레임에 없던 인물이 중간에 걸어 들어와 얼굴을 드러내는 연출을 금지한다.
   - `r2v` 세그먼트: 3컷 이상 다중 앵글 대치 씬이나 새 인물 등장 씬에 `generation_mode: "r2v"`를 명시하고, 필요한 레퍼런스 총합이 모델 한도(`omni-1.2-flash` ≤ 7장, `veo` ≤ 3장) 이내인지 검증한다.
3. **공간 기하학·조명·심리 목표 메타데이터 강제:**
   - 각 세그먼트(또는 씬)에 **실제 광원 묘사(`lighting_lock`)**, **보폭 기반 공간 배치(`spatial_blocking`)**, **카메라 측 잠금(`camera_side_lock`)**, **인물별 심리적 목표(`objectives`)**, **텐션 템포(`pace`)**를 기록해 Stage 5 프롬프트 조립기가 10대 모션 블록을 손실 없이 자동 조립할 수 있게 한다.
4. **인원 밀도 제한 & 엑스트라 복제 방지:**
   - 한 샷의 가시 인원은 가급적 **1~2인(미디엄, 바스트, 클로즈업, OTS)** 중심으로 설계하고, 3인 이상 풀샷은 오프닝 공간 확립(`S1`, 1.5초)에 배치한다. 엑스트라가 있을 경우 `Anti-Clone Lock`을 자동 포함한다.
5. **모델 연동 세그먼트 길이 예산:**
   - `omni-1.2-flash` 기준: **3~15초 정수** (고긴장감 멀티샷 권장 10~15초, 단독 리액션/인서트 4~8초).
   - `veo-3.1` 기준: **4 / 6 / 8초** (발화 실구간 최대 6.8초 이내, 8초 초과 씬 자동 분할 경고).
   - 발화 전후 침묵 버퍼 및 끝 경계 0.3초 이내 발화 금지 규칙 유지.
6. **`state_reference` 승계를 위한 `states` 정밀 기록:**
   - 모든 세그먼트의 `states[char_id]`에 **자세, 왼손/오른손 소품 접촉, 의상 변화, 시선 방향**을 의무 기록하여 `i2i` 2단계 상태 합성 시 물리적 오류가 없도록 한다.
7. **공통 연출 규칙 100% 유지:**
   - 14대 카메라 기법(`crash_zoom` 금지), 25대 감정 연기, 180도 축 고정, 3D Z축 지목 규칙, 소품 시선 오리엔테이션(피켓 금지), BGM·효과음 금지.

---

## 6. 기능 요구사항 (Functional Requirements)

### FR-FLOW-1: 듀얼 엔진 설정 및 완전 분리 라우팅
- `config.yaml`에 `provider: "higgsfield" | "flow"` 전역 기본값과 `flow:` 전용 섹션(기본 프로필, 이미지 모델, 비디오 모델, 해상도, 업스케일 여부, jitter, 워터마크 제거 여부)을 추가한다.
- 프로젝트별 `provider_settings.json`에 선택된 엔진·모델·Flow 프로젝트 ID를 저장하여, 프로젝트 A는 Higgsfield, 프로젝트 B는 Google Flow로 섞이지 않고 동시 관리할 수 있다.

### FR-FLOW-2: Flow 세션/프로필 관리 및 프로젝트 매핑
- 대시보드 및 CLI에서 `flow auth status` / `flow auth list`로 현재 로그인된 기본 프로필과 세션 유효성을 사전 확인한다.
- 프로젝트 최초 Flow 실행 시 `flow project create --title "<project_name>" --json`으로 전용 Flow 프로젝트를 생성하고 `outputs/<project>/flow_project.json`에 ID를 영구 저장한다.
- 모든 `flow` subprocess 호출 시 `GFLOW_CLI_UPDATE_CHECK=0` 환경변수와 `--json`, `-o <output_path>` 옵션을 강제한다.

### FR-FLOW-3: Stage 2 — Flow 마스터 시트 생성 & 2K 업스케일
- `flow image t2i`로 16:9 캐릭터/배경/오브제 마스터 시트 3종을 생성한다.
- 설정이 켜져 있거나 캐릭터가 3인 이상일 때 `flow image upscale <media_id> --scale 2k`를 수행한 뒤, 기존 `slice_master_sheet()`로 `sheet.png` + `face.png`를 추출한다.
- 수동 이미지 오버라이드(Human-in-the-loop) 우선순위는 기존과 동일하게 유지한다.

### FR-FLOW-4: Stage 4 — Flow 키프레임 생성 (`i2i`)
- `keyframe` 모드 세그먼트에 대해 `flow image i2i --aspect 9:16 --model <nano2.1|nano-pro> --project <id> --ref ... -o <segXX.png> --json`을 호출한다.
- 레퍼런스 상한(모델별 10장 또는 3장)을 사전 검증하며, 초과 시 우선순위(등장인물 `face.png` > 배경 `base.png` > 등장인물 `sheet.png` > 핵심 소품)에 따라 자동 정리한다.
- `previous_frame` 및 `state_reference` 세그먼트는 Stage 4에서 선행 키프레임을 만들지 않고 이미지 카드에 연결 방식을 명시한다.

### FR-FLOW-5: Stage 5 — Flow 비디오 테이크 렌더링 (`i2v` / `r2v` / 2단계 `state_reference`)
- 세그먼트의 연속성 모드 및 사용자 설정에 따라 아래 3가지 경로로 자동 라우팅한다:
  1. `keyframe` → `flow video i2v --initial-frame <keyframes/segXX.png>`
  2. `previous_frame` → 직전 테이크 끝 프레임 추출 → `flow video i2v --initial-frame <prev_end.png>`
  3. `state_reference` → `flow image i2i` (직전 끝 프레임 + 인물/장소/소품 ref, 해시 캐시) → `flow video i2v --initial-frame <state_ref_frames/segXX.png>`
  4. `r2v` (사용자/스토리보드 명시 선택 시) → `flow video r2v --ref ...` (모델별 ref 상한 사전 검증)
- 모델별 `--duration` 및 `--resolution` 제약(`omni-1.2-flash`: 3~15초 / `360p|720p`, `omni-flash`: 4/6/8/10초, `veo`: 4/6/8초)을 **유료 제출 전에 사전 검증**한다.
- 동일 프로필 병렬 실행을 막기 위해 프로세스 락(직렬 큐)을 적용하고, 연속 생성 간 설정 가능한 `jitter`(예: 2~5초)를 삽입한다.
- 생성 완료 직후 기존과 동일하게 STT `end_cut_risk` 검수를 자동 수행한다.

### FR-FLOW-6: 선택적 워터마크 제거(`cut-mark`) 및 1080p 업스케일
- Flow/Veo 출력 영상의 우측 하단 워터마크 제거 옵션(`remove_watermark: true/false`)을 제공한다. 활성화 시 Stage 5 저장 직후 또는 Stage 6 합본 전 `cut-mark` 로직으로 클린본을 생성한다(원본 보존).
- 필요 시 `flow video upscale <media_id> --scale 1080p` 단건/일괄 업스케일 액션을 제공한다.

### FR-FLOW-7: 대시보드 UI 통합 (비침습적 분리)
- 프로젝트 헤더에 **엔진 선택기 (`Higgsfield` | `Google Flow`)**를 추가한다.
- `Google Flow` 선택 시:
  - `/api/models?provider=flow`가 Flow 전용 이미지/비디오 모델 목록(`nano2.1`, `nano-pro`, `omni-1.2-flash`, `omni-flash`, `veo-fast`, `veo-lite`)을 반환한다.
  - Flow 프로필 선택 드롭다운 + 세션 상태 표시(`flow auth status`) + Flow 프로젝트 ID 링크를 표시한다.
  - 세그먼트 카드에 `i2v` / `r2v` 선택 및 워터마크 제거 토글을 제공한다.
- `Higgsfield` 선택 시 기존 UI와 동작이 100% 동일하게 유지된다.

### FR-FLOW-8: 테스트 및 무과금 검증 체계
- 모든 Flow CLI 커맨드 조립, 레퍼런스 상한 압축, 모델별 길이 검증, 2단계 `state_reference` 해시 캐시, JSON 파싱(`GFLOW_CLI_UPDATE_CHECK=0`), Higgsfield 비회귀(Zero-Regression)를 단위 테스트(`tests/test_flow_provider.py` 등)로 무과금 검증한다.

---

## 7. 비기능 요구사항 및 리스크 관리 (NFR & Risks)

| 리스크 | 원인 | 완화 전략 |
|---|---|---|
| **Higgsfield 파이프라인 오염/회귀** | 기존 코드에 `if provider == 'flow'`를 난잡하게 섞을 경우 | `pipeline/providers/` 어댑터 계층으로 완전 분리, 기존 테스트 스위트 100% 통과 유지 |
| **브라우저 세션 만료 / WAF 403** | `gflow-cli`는 `ui_automation` 기반 | 실행 전 `flow auth status` 체크, 만료 시 `flow auth renew` 안내, 요청 간 `jitter` 삽입, 자동 무한 재시도 금지(크레딧 보호) |
| **동일 프로필 병렬 충돌** | Chromium `user-data-dir` 락 | 동일 프로필 직렬 실행 락 강제 (다중 프로필 분산은 추후 확장) |
| **stdout 배너로 인한 JSON 파싱 실패** | `gflow-cli` 업데이트 알림 박스 출력 | 모든 subprocess에 `GFLOW_CLI_UPDATE_CHECK=0` 강제 + JSON 라인 추출 파서 방어 |
| **계정 코호트별 duration 미지원** | Flow 서버 코호트에 따라 duration UI 미노출 가능 | CLI 사전 거절(무과금) 에러를 대시보드에 명확히 표시하고 `--duration` 생략 폴백 옵션 제공 |
| **Veo 8초 고정 시 대사 잘림** | 9~15초 세그먼트를 Veo로 렌더할 경우 | 사전 경고 차단 + Veo 선택 시 브레이크다운 7초 이하 모드 권장 + 짧은 씬은 Stage 6 무음 트리밍 활용 |

---

## 8. 구현 로드맵 (Implementation Phases)

1. **Phase 1 — 설계 문서 & Flow 전용 연출 스킬 구축**
   - `PRD_FLOW.md` 확정 (본 문서)
   - `flow-drama-director` 스킬 작성 및 `templates/breakdown.md` / `templates/video-prompts.md`와 연계되는 Flow 전용 프롬프트 규칙 정의
2. **Phase 2 — Flow 프로바이더 코어 모듈 분리 구현**
   - `pipeline/providers/flow_provider.py` 구현 (`t2i`, `i2i`, `i2v`, `r2v`, `upscale`, `project`, `auth`, `state_reference` 2단계 합성, 레퍼런스 상한/길이 사전 검증)
   - `config.yaml`에 `flow` 설정 섹션 추가 (기존 `video`/`image` 키 무변경)
   - 무과금 단위 테스트 스위트 작성 및 통과 확인
3. **Phase 3 — 대시보드 & CLI 듀얼 엔진 라우팅 연결**
   - `dashboard_server.py` 및 `dashboard/index.html`에 `Higgsfield | Google Flow` 엔진 스위치 및 Flow 모델/프로필 UI 추가
   - `run_pipeline.py`에 `--provider flow` 옵션 추가
   - 선택적 `cut-mark` 워터마크 제거 후처리 훅 연결
4. **Phase 4 — 실전 E2E 검증**
   - `flow auth status` 세션 확인 → 소규모 테스트 프로젝트(3~4세그먼트)로 Stage 2 → 4 → 5(`keyframe`, `previous_frame`, `state_reference`) → 6 전 구간 실전 검증
   - `omni-1.2-flash` vs `veo-fast` 품질·일관성·발성 비교 및 `handover.md` 업데이트

