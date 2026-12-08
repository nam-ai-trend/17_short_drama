# Short Drama Studio — Series Drama System PRD (`PRD_SERIES.md`)

## 1. 개요 및 목표 (Overview)
- **목적:** 기존 단편(One-Shot) 중심의 Short Drama Studio를 확장하여, **5~30화 규모의 연속 숏폼 드라마(Series, 편당 60~90초)**를 기획·집필·검수·에셋 관리·렌더링할 수 있는 **시리즈 제작 시스템**을 구축한다.
- **최우선 가치:**
  1. **재미·후킹 & 매끄러운 전회차 연결성:** 레퍼런스/구상 입력에서 흥행 설계도(`Story Blueprint`)를 추출하고, 체계적인 3안 시리즈 기획 → 떡밥 원장(`Plot Thread Matrix`) → `Continuity Ledger`(연속성 장부) → `Episode Handoff`(경계면 직결 계약) → `Local/Global Review` 4중 장치로 "매 화 끝에서 다음 화를 안 볼 수 없는" 완성도를 시스템 레벨에서 보장한다.
  2. **크로스-프로젝트 큰 틀 계승:** 첫 번째 프로젝트에서 추출한 `Story Blueprint`(구조·훅·리듬)를 두 번째 프로젝트 생성 시 베이스로 재사용(Anti-Clone)하거나, 선택적으로 시즌 2 세계관·인물 계승까지 지원한다.
  3. **기존 경로 100% 무손상 격리:** 기존 단편(`One-Shot`) 프로젝트와 `Higgsfield` (`stage5_higgsfield.py`) 및 `Google Flow` (`flow_pipeline.py`) 실행 경로는 단 1%의 회귀도 발생시키지 않는다.

---

## 2. 핵심 도메인 모델 (GLOSSARY.md 기준)
- **Project**: `One-Shot`(단편) 또는 `Series`(5~30화 시리즈). `project_meta.json`이 없는 기존 프로젝트는 자동으로 `One-Shot`으로 취급.
- **Story Blueprint**: 레퍼런스/기존 프로젝트에서 소재·인물을 제거하고 추출한 서사 구조 설계도(훅 공식, 갈등 에스컬레이션 리듬, 감정 파고 곡선, 화별 클리프행어 패턴).
- **Series Bible**: 시리즈 전체의 세계관, 핵심 시리즈 엔진, 입체 인물(겉/속 이중성·말투·숨겨진 균열), 공용 장소/소품, `Season Arc`, `Plot Thread`, `Episode Outlines`를 담은 최상위 프로덕션 문서.
- **Episode Outline**: 개별 회차의 오프닝 훅(0~3초), 핵심 갈등, 소사이다/반전(Payoff), 리얼리즘 앵커, 감정 강도(1~10), `Soft`/`Hard Cliffhanger`, 투하·회수 떡밥을 정의한 회차 설계 카드.
- **Continuity Ledger**: 회차 진행에 따라 갱신되는 인물별 위치·**지식(아는 것/모르는 것 — 스포일러 오류 방지)**·감정·관계, 핵심 소품 소유/손상, 떡밥 상태를 추적하는 단일 진실 장부.
- **Episode Handoff (`HandoffPacket`)**: 직전 화 최종 대사/물리·감정 상태 + 최근 화 요약 + `Continuity Ledger` + 다음 화 `Episode Outline`을 묶어 다음 화 집필에 주입하는 연속성 계약.

---

## 3. 기능 요구사항 (Functional Requirements)

### FR-S1: 프로젝트 모드 분기 및 크로스-프로젝트 계승
- `project_meta.json` 스키마:
  - `project_type`: `"oneshot" | "series"` (미존재 시 `"oneshot"` 폴백)
  - `episode_count`: `5` ~ `30` (기본 `8` 또는 `10`)
  - `target_duration`: `60 | 75 | 90` (편당 초, 기본 `75`)
  - `genre_preset`: 자유 장르 프리셋 (`revenge_chaebol`, `mystery_thriller`, `office_catharsis`, `warm_twist`, `romance_contract`, `senior_dignity`, `custom` 등)
  - `entry_mode`: `"ideation" | "manuscript_split"` (아이디어/레퍼런스 발상 vs 장문 원고 분석·분할)
  - `base_project`: `null | "<기존 프로젝트명>"`
  - `inheritance_mode`: `"blueprint" | "season2"` (기본 `"blueprint"` — 큰 틀 구조만 계승·Anti-Clone / `"season2"` — 세계관·인물·엔딩 연계)

### FR-S2: `Story Blueprint` 추출 & 체계적 3안 시리즈 기획서 (Stop Gate A)
- **입력 유연성:** 레퍼런스 영상 URL, 레퍼런스 텍스트/대본, 대략적 구상 메모, 기존 프로젝트(`base_project`) 중 1개 이상 자유 조합.
- **Blueprint 추출:** 입력 레퍼런스에서 소재를 분리하고 흥행 구조(Hook DNA, 갈등 상승 곡선, 클리프행어 리듬, 반전 타이밍, 감정 파고)를 `story_blueprint.json`에 저장.
- **체계적 3안 제안 (`series_proposals.json`):** 3개 안은 서로 다른 장르 엔진·후킹 공식·반전 구조를 갖도록 강제(자동 다양성 검증)하며, 각 안마다 아래 6항목을 필수로 포함:
  1. 제목 · 로그라인 · 장르 엔진 · 핵심 재미 포인트
  2. 시리즈 엔진 (5~30화 갈등 지속 동력)
  3. 핵심 후킹 설계 (1화 0~3초 Cold Open + 시즌 미스터리 질문)
  4. 주요 인물 3~5인 (겉모습 vs 내면 균열 + 대립 구도)
  5. 전체 기승전결 (`Season Arc`: 1막 유입 / 2막 격화·중간 대반전 / 3막 클라이맥스·카타르시스)
  6. **전체 화별 미니 구성표 (`EP001` ~ `EPn`)**: 화 제목, 핵심 줄거리(2~3문장), 재미·반전 비트, 엔딩 클리프행어(`Soft`/`Hard`) 한 줄
- **피드백 리파인 루프:** 선택된 안(또는 2개 안의 장점 조합)에 사용자 피드백을 반영해 수정한 뒤 Stop Gate A 확정 → `series_bible.json` + 초기 `continuity_ledger.json` + 동기화된 `bible.json` 생성.

### FR-S3: 4중 재미·후킹 & 연결성 보장 장치
1. **Plot Thread Matrix (떡밥 원장):** 모든 `Plot Thread`에 `planted_ep`, `escalated_eps[]`, `payoff_ep`를 명시하고, 시즌 끝까지 미회수(`open`)되거나 투하 전 회수되는 오류를 결정론적 + LLM으로 검증.
2. **Cliffhanger ↔ Cold Open 직결 계약:** `EP N` 마지막 3~8초 클리프행어(질문/위기/폭로)가 `EP N+1` 첫 0~3초 Cold Open에서 감정·시공간 리셋 없이 즉시 이어지도록 강제(요약 내레이션 금지).
3. **Continuity Ledger (연속성 장부):** 매 화 집필 후 인물별 위치·지식(`knows[]` / `does_not_know[]`)·감정·관계·소품 상태·떡밥 상태를 갱신. 아직 발생하지 않은 사건이나 타인의 비밀을 캐릭터가 아는 척하는 **Knowledge Leak(지식 유출)** 차단.
4. **Local Review & Global Boundary Review (자동 채점 & 타겟 리라이팅):**
   - **Local Review (화별):** ① 0~3초 오프닝 훅(10점), ② 화중 재미·반전 밀도(10점), ③ 엔딩 클리프행어 강도(10점), ④ 직전 화 연결성 & 설정 일치(10점) 자동 채점. 7점 미만 항목은 구체적 수정안 + 원클릭 타겟 리라이팅 제공.
   - **Global Boundary Review (전체):** `EP1 끝↔EP2 시작`, `EP2 끝↔EP3 시작` 등 모든 회차 경계면의 감정 리셋·순간이동·장기 떡밥 회수 누락을 전수 검사하고 문제 화만 타겟 보정.

### FR-S4: 점진적 화별 대본 집필 & 체크포인트 (Stop Gate B)
- 전체 아웃라인 확정 후 **`[다음 1화 쓰기]`** 및 **`[범위/전체 배치 쓰기(예: EP001~EP005)]`** 모두 지원.
- 화마다 `episodes/EPnnn/screenplay.fountain`, `episodes/EPnnn/episode_review.json`, `continuity_ledger.json`(화별 스냅샷 포함)을 즉시 체크포인트 저장.
- **대본이 확정된 화부터는 전체 N화 집필 완료 전이라도 즉시 Stage 2~6(에셋·브레이크다운·키프레임·테이크·컷) 실행 가능.**
- 편당 60~90초 9:16 숏폼 Fountain 포맷(짧은 구어체 티키타카 대사 + 관찰 가능한 액션/표정, 롱폼 산문체 배제).

### FR-S5: 시리즈 전용 대시보드 UI & 단편 무손상 보존 (Phase 2)
- 단일 대시보드(`dashboard_server.py` + `dashboard/index.html`) 내 프로젝트 생성 시 `단편(One-Shot)` vs `시리즈(Series)` 분기.
- **단편 선택 시:** 기존 5탭 UI 100% 그대로 유지.
- **시리즈 선택 시:** 상단 에피소드 스위처 바(`EP001`..`EPn` 상태 배지) + 3대 작업 영역:
  1. `시리즈 기획실 (Series Room)`: 레퍼런스/원고/기준 프로젝트 선택 → 3안 비교 & 피드백 → `Series Bible` / `Season Arc` / `Plot Thread Matrix` / `Continuity Ledger` / `Global Review`
  2. `공용 에셋 풀 (Asset Pool)`: 공용 캐릭터·장소·소품 마스터 시트(증분 페이지) + 의상/장소 Variant 관리
  3. `에피소드 스튜디오 (Episode Studio)`: 선택된 `EPnnn`의 대본(Handoff + Local Review 점수) → 브레이크다운 → 키프레임 → 테이크(Flow/Higgsfield) → 최종 컷

### FR-S6: 공용 에셋 증분 확장 & 클리프행어 영상 연출 (Phase 3)
- `stage2_assets.py`:
  - **Append-Only Master Sheet Pages:** 뒷화 신규 에셋 추가 시 기존 생성된 페이지 무효화 금지, 새 페이지 증분 생성.
  - **Variant 카드:** `assets/characters/<id>/variants/<variant_id>.png` 지원 (의상/상태 변화).
  - **에피소드 스코프 검증:** 시리즈 모드에서 `EPnnn` 렌더링 시 해당 화에 등장하는 에셋만 준비 여부 검증 (단편 모드 기존 검증 100% 보존).
- **카메라 모션 & 연출 계승:** 기존 `Camera-Emotion Sync` + `flow-drama-director`(1.5~3.8s 마이크로샷, 2-Tier 3D Lock) 100% 계승 + **`EP002+` 0~3초 직결 Cold Open(필요 시 1초 Match-Cut) & 엔딩 클리프행어 Micro Dolly-In Freeze → Cut to Black** 규칙 추가.

---

## 4. 파일시스템 레이아웃 (`outputs/<project>/`)
```text
outputs/<project>/
├── project_meta.json                 # project_type: "series", episode_count, base_project, inheritance_mode
├── story_blueprint.json              # 레퍼런스/기획에서 추출한 흥행 서사 구조 설계도 (타 프로젝트 계승용)
├── series_proposals.json             # 체계적 3안 시리즈 기획서 + 다양성/후킹 검수 결과
├── series_bible.json                 # Series Bible + Season Arc + Plot Threads + Episode Outlines
├── continuity_ledger.json            # 회차별 누적 연속성 장부 (인물 지식/위치/소품/떡밥 스냅샷)
├── global_review.json                # 전회차 경계면·떡밥 회수 종합 감사 리포트
├── bible.json                        # 공용 캐릭터/장소/소품 동기화본 (Stage 2~6 무손상 호환)
├── provider_settings.json            # Higgsfield / Google Flow 듀얼 엔진 설정
├── assets/                           # 공용 Asset Pool (Append-Only 마스터 시트 + variants/)
└── episodes/
    ├── EP001/
    │   ├── screenplay.fountain       # 1화 숏폼 대본 (Fountain)
    │   ├── handoff_packet.json       # 1화 집필 시 주입된 인수인계 패킷
    │   ├── episode_review.json       # Local Review 4항목 점수 & 수정 제안
    │   ├── breakdown.json            # 기존 Stage 3 출력 그대로 재사용
    │   ├── keyframes/                # 기존 Stage 4 그대로 재사용
    │   ├── takes/                    # 기존 Stage 5 (Higgsfield/Flow) 그대로 재사용
    │   └── cut/                      # 기존 Stage 6 그대로 재사용
    └── EP002/ ...
```

---

## 5. 비기능 요구사항 & 안전장치
- **Zero Regression:** 기존 회귀 테스트 19/19 + Flow 단위 테스트 7/7 항상 100% 통과. `stage5_higgsfield.py` 수정 금지.
- **실행 경로:** OpenAI(`gpt-4.1` 등 설정 모델) 직접 호출 + API 미설정/수동 모드 시 Antigravity 브릿지 파일 큐 폴백.
- **Anti-Clone:** 타 프로젝트 `Story Blueprint` 계승 시 인물명·직업·고유 소재 복제 금지 자동 검증.

