# Short Drama Studio — Series Drama Implementation Plan (`PLAN_SERIES.md`)

> 기준 문서: `PRD_SERIES.md`, `GLOSSARY.md`, `docs/adr/0006-series-drama-architecture.md`

---

## Phase 1: 시리즈 스토리·대본 코어 엔진 & 외부 스킬 통합 (최우선)

### 1.1 외부 스킬 설치 및 작법 공식 흡수
- 설치 완료/분석 대상 7종:
  - `zenstory-ai/drama-skills`: `short-drama-develop`, `short-drama-write`, `short-drama-review`, `short-drama-novel-analyze`
  - `jtydhr88/screenwriting-skills`: `sw-series-engine-bible`, `sw-series-structure`, `sw-korean-french-screenwriting`
- 위 7개 스킬 + `17_long_auto` (`ContinuityLedger`, `HandoffPacket`, `Soft/Hard Cliff`, `Local/Global Review`) + `scenarix` (`Plot Thread Matrix` + 점수화)의 핵심 기법을 한국어 9:16 숏드라마 시리즈 전용 스킬(`~/.gemini/config/skills/series-drama-writer/SKILL.md`)과 프로젝트 프롬프트 템플릿에 통합.

### 1.2 스키마 & 프롬프트 템플릿 신설
- JSON Schemas (`schemas/`):
  - `story_blueprint.schema.json` — 흥행 구조 설계도 (Hook DNA, 갈등 상승 곡선, 클리프행어 패턴, 리듬, Anti-Clone 시그니처)
  - `series_bible.schema.json` — `Series Bible`, `Season Arc`, `Plot Threads`, `Episode Outlines`, 입체 인물/장소/소품
  - `continuity_ledger.schema.json` — 회차별 스냅샷(인물 지식·위치·감정·관계, 소품 상태, 떡밥 상태, 직전 화 종결부)
- Prompt Templates (`templates/`):
  - `series_blueprint.md` — 레퍼런스/원고 → `Story Blueprint` 추출 (소재 제거, 구조만 추출)
  - `series_proposals.md` — 레퍼런스/구상/원고/기준 프로젝트 → 6항목 체계적 3안 시리즈 기획서
  - `series_bible.md` — 선택된 안 + 피드백 → `Series Bible` + `Plot Thread Matrix` + 전체 `Episode Outlines` + 초기 `ContinuityLedger`
  - `series_episode_script.md` — `HandoffPacket` 기반 60~90초 Fountain 대본 집필 + 갱신된 `ContinuityLedger` 출력
  - `series_review.md` — `Local Review`(4항목 10점 채점 + Knowledge Leak 감사) & `Global Boundary Review`(경계면 전수 검사)

### 1.3 코어 파이프라인 모듈 구현 (`pipeline/`)
- `pipeline/project_meta.py`:
  - `project_meta.json` 읽기/쓰기/검증, 미존재 시 `oneshot` 자동 폴백, 프로젝트 목록 메타(타입/화수/진행률) 조회, `base_project` 목록 및 `Story Blueprint` 로드.
- `pipeline/series_memory.py`:
  - `ContinuityLedger` 초기화·화별 스냅샷 저장·복원(특정 화 재작성 시 직전 화 스냅샷으로 롤백!).
  - `build_handoff_packet(project_dir, episode_id)`: `Series Bible` + 직전 화 스냅샷 `ContinuityLedger` + 최근 화 요약 + 직전 화 최종 대사/행동(`previous_ending`) + 현재 화 `Episode Outline` + 다음 화 예고 훅(`next_outline_preview`) 조립.
  - `sync_series_bible_to_production_bible(project_dir)`: `series_bible.json`의 공용 캐릭터·장소·소품(`appears_in`, `variants` 포함) + `episodes[]`를 기존 `bible.json` 스키마에 100% 호환되게 동기화.
- `pipeline/series_review.py`:
  - 결정론적 + 구조적 검증기:
    1. `review_series_proposals(proposals, episode_count, blueprint)`: 3안의 장르 엔진/후킹 공식 중복 검사, 화수 일치 여부, 각 화 클리프행어 누락, Anti-Clone 위반(기준 프로젝트 고유명사 복제) 검사.
    2. `audit_plot_threads(series_bible)`: 투하 전 회수, 미회수(`payoff_ep` 누락/초과), 중반 방치 떡밥 검사.
    3. `review_episode_script_deterministic(screenplay, outline, prev_screenplay, ledger)`: 분량(60~90초 대사량 예산), 0~3초 Cold Open 대사/행동 존재, `does_not_know` 키워드 기반 1차 Knowledge Leak 감지, 엔딩 클리프행어 밀도 체크.
    4. `summarize_series_health(project_dir)`: 전체 화별 Local Review 4항목 점수 + Global Boundary 이슈 집계.
- `pipeline/series_engine.py`:
  - LLM 직접 호출(OpenAI `gpt-4.1` JSON/Text) + Antigravity 브릿지 폴백을 모두 지원하는 End-to-End Phase 1 오케스트레이터:
    - `extract_story_blueprint(...)`
    - `generate_series_proposals(...)` (발상 모드 + 원고 분할 모드 + 기준 프로젝트 Blueprint/Season2 계승)
    - `refine_series_proposals(...)` (피드백 기반 기획안 다듬기)
    - `confirm_series_proposal(...)` → `series_bible.json` + `continuity_ledger.json` + `bible.json` 생성
    - `draft_episode(...)` (1화 집필 + Local Review + 기준 미달 시 선택적 자동 리라이팅 + `ContinuityLedger` 갱신 + 체크포인트 저장)
    - `draft_episodes_batch(...)` (`start_ep`..`end_ep` 순차 배치 집필 + 화별 체크포인트 콜백)
    - `run_global_boundary_review(...)` (전체 화 경계면·떡밥 감사 + 문제 화 타겟 리라이팅)
- `pipeline/antigravity_bridge.py` 최소 보강:
  - `normalize_bible_data`가 `appears_in`과 `variants` 필드를 버리지 않고 보존하도록 수정 (기존 단편 호환 100% 유지).
  - `process_bible_and_breakdown_request` / `process_breakdown_feedback_request`가 시리즈 모드일 때 `episodes/<ep>/screenplay.fountain`을 우선 읽고 직전 화 종료 상태를 `previous` 컨텍스트로 주입할 수 있도록 확장.

### 1.4 Phase 1 검증 (`tests/test_series_engine.py`)
- `project_meta` 단편 하위 호환성 테스트 (기존 프로젝트 자동 `oneshot`)
- `Story Blueprint` 크로스-프로젝트 계승 & Anti-Clone 검증 테스트
- 3안 시리즈 기획서 다양성·화별 구성·클리프행어 검증 테스트
- `Plot Thread Matrix` 미회수/역전 떡밥 감사 테스트
- `ContinuityLedger` 화별 스냅샷·롤백 & `HandoffPacket` 직전 화 종결부 주입 테스트
- `Local Review` 4항목 채점·Knowledge Leak 감지·타겟 리라이팅 & `Global Boundary Review` 테스트
- `series_bible.json` → `bible.json` 동기화 스키마 검증 테스트
- 기존 19개 회귀 테스트 + 7개 Flow 테스트 전체 통과 확인

---

## Phase 2: 시리즈 대시보드 UI & 단편/시리즈 프로젝트 분기
- `dashboard_server.py`:
  - `POST /api/create_project`: `project_type`, `episode_count`, `target_duration`, `genre_preset`, `entry_mode`, `base_project`, `inheritance_mode` 지원.
  - `GET /api/projects`: 프로젝트 메타 목록(타입/화수/진행률) 함께 반환(기존 클라이언트 하위 호환).
  - `GET /api/project_data?project=...&episode=EP001`: 모든 기존 엔드포인트(`run_stage`, `continuity`, `flow_generation_mode`, `reroll_keyframe`, `rerender_take`, `run_auto_pipeline`)의 `EP001` 하드코딩 제거 → `episode` 파라미터화(기본값 `EP001`).
  - 시리즈 전용 API 추가: `/api/series/proposals`, `/api/series/confirm`, `/api/series/draft_episode`, `/api/series/draft_batch`, `/api/series/global_review`, `/api/series/rewrite_episode`.
- `dashboard/index.html`:
  - `+ New Project` 모달에 `단편(One-Shot)` | `시리즈(Series)` 전환 + 화수(5~30)/목표시간/기준 프로젝트 계승 선택 UI.
  - 단편 프로젝트 열기: 기존 5탭 UI 100% 무손상 유지.
  - 시리즈 프로젝트 열기: 상단 에피소드 스위처 바(`EP001..EPn`) + `[1. 시리즈 기획실]` · `[2. 공용 에셋 풀]` · `[3. 에피소드 스튜디오]` 3대 워크스페이스 렌더링.

---

## Phase 3: 공용 에셋 증분 확장 & 듀얼 엔진(Flow/Higgsfield) 렌더링 연동
- `pipeline/stage2_assets.py`:
  - Append-Only 마스터 시트 페이지 생성 (기존 페이지 레이아웃 불변 보존).
  - 캐릭터/장소 의상·상태 변형(`variants/`) 개별 레퍼런스 생성/오버라이드 지원.
  - 시리즈 모드에서 `validate_master_assets(..., episode_id=...)` 에피소드 스코프 검증 (단편 모드 기존 전체 검증 100% 유지).
- `pipeline/stage3_breakdown.py` & `flow_prompt_builder.py`:
  - `EP002+` 오프닝 0~3초 직결 Cold Open(필요 시 1초 Match-Cut) + 엔딩 클리프행어 Micro Dolly-In Freeze → Cut to Black 카메라 지시 자동 주입.
  - 직전 화 `breakdown.json`의 최종 세그먼트 `exit_state`를 다음 화 브레이크다운 `previous` 컨텍스트에 자동 연결.
- 실제 5화 테스트 시리즈 프로젝트 E2E 검증 (Higgsfield & Flow 회귀 테스트 포함).

