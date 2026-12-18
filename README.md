# 🎬 Short Drama Studio — AI 숏폼 드라마 자동 제작 파이프라인

**유튜브 쇼츠 / 릴스 / 틱톡용 9:16 세로형 숏폼 드라마(단편 & 5~30화 시리즈)**를 레퍼런스 분석·대본 기획부터 캐릭터·배경·소품 마스터 시트, 컷별 키프레임, 멀티샷 I2V 비디오 렌더링, Whisper STT 정밀 자막 번인, 1.1배속 최종 컷 합성까지 **원스톱으로 제작하는 프로덕션 파이프라인 & 웹 스튜디오**입니다.

---

## ✨ 핵심 특징

- **듀얼 생성 엔진 (Higgsfield + Google Flow CLI)**:
  - **Higgsfield**: `nano_banana_2_1` / `nano_banana_3` (이미지) + `seedance_2_0_mini` / `seedance_2_0` (비디오)
  - **Google Flow CLI**: `flow:nano-3` (이미지) + `flow:omni-1.2-flash` (비디오), `cut-mark` 워터마크 자동 제거, 크레딧 소진 시 멀티 프로필 자동 폴백
- **내장 ACP(Agent Client Protocol) AI 에이전트 채팅 (`pipeline/acp_manager.py`)**:
  - 웹 대시보드에서 `agy acp`와 직접 대화하며 레퍼런스 쇼츠 분석부터 Step 1~최종 렌더링까지 자동 실행
  - 서버 싱글톤 + SSE 실시간 스트리밍 구조로 **브라우저를 새로고침해도 백그라운드 작업 유지 및 상태 자동 복구**
- **단편(One-Shot) & 5~30화 시리즈 듀얼 모드**:
  - Story Blueprint(시즌2/계승), Continuity Ledger(연속성 장부), 자동 Knowledge Leak/연재 검수(`series_review.py`), 에피소드별 증분 에셋 관리
  - **3대 비주얼 스타일 프리셋**: `korean_realistic`(한국 현대 실사) / `western_rofan`(유럽 로판·황실 귀족) / `chinese_glam`(중화풍 꽃미남·재벌)
- **강력한 인물·공간 일관성**:
  - 16:9 마스터 시트 3종(캐릭터/장소/소품) 자동 슬라이싱 + `face.png`/`sheet.png` 분리 + `previous_frame` / `state_reference` / `keyframe` 연속성 판별 + 이전 씬 무음 영상(`_muted.mp4`) 연속 참조
- **시네마틱 연출 & 과밀 방지 분할 엔진**:
  - 6대 공간 카메라 앵커, 16종 카메라 무브먼트, 180도 가상선 & 3차원(Z축) 공간 깊이 지시, 정지 사진(`tableau`) 금지
  - **강제 세그먼트 분할 규칙**: 기본 `6~10초`, 대사 최대 2턴 / 총 컷 수 최대 3컷(`1 shot = 1 cut`), 3명 이상 교차 리액션 씬 자동 분할, 대사 종료 후 `1.5~2.0초` 리액션 여운 확보
- **쇼츠 최적화 자막 · 1.1배속 · 자동 QA (`pipeline/stage6_cut.py`)**:
  - OpenAI Whisper 단어별 타임스탬프 1:1 싱크 + 대본 참조 Bigram 오타 교정 + 한국어 의미 단위 분할(보조용언/의존명사 보호, 구두점 없는 종결어미 인식, 고아 단어 병합, `max_len=18`) + `53px` 1줄 하드섭
  - **무대사 인트로/아웃트로 리액션 샷 보호** (`tail_pad=1.50s`, 마지막 씬 `1.80s`) + **기본 1.1배속 렌더링**(피치 유지 `atempo` + 자막 타임코드 자동 싱크)
  - 자동 후처리 QA 게이트(`qa_report.json`: STT 유사도·끝잘림·씬 경계 휘도·`continuity_grid.jpg`)

---

## 🗺️ 전체 파이프라인 아키텍처

```mermaid
flowchart LR
    S0["Step 0<br/>레퍼런스 / 대본 / 시리즈 기획<br/>(ACP 채팅 또는 UI)"] --> S1["Step 1<br/>스토리 바이블<br/>(bible.json)"]
    S1 --> S2["Step 2<br/>16:9 마스터 시트 3종<br/>자동 슬라이싱 & 얼굴 추출"]
    S1 --> S3["Step 3<br/>컷별 브레이크다운<br/>(breakdown.json, 6~10s 분할)"]
    S2 --> S4["Step 4<br/>9:16 키프레임<br/>& 연결 모드 판별"]
    S3 --> S4
    S4 --> S5["Step 5<br/>Higgsfield / Google Flow<br/>멀티샷 I2V·R2V 렌더링"]
    S5 --> S6["Step 6<br/>리액션 보호 Trim + Whisper STT<br/>의미 단위 자막 & 1.1x 합성 + QA"]
    S6 --> OUT["🎬 final_cut.mp4<br/>(24fps, 9:16, 1.1x)"]
```

---

## 🛠️ 사전 준비물 (Prerequisites)

macOS (Apple Silicon / Intel) 기준이며, **필수 도구**와 **선택 엔진/에이전트**로 나뉩니다.

### 1) 필수 도구
| 도구 | 용도 | 설치 / 확인 |
| :--- | :--- | :--- |
| **Homebrew** | macOS 패키지 관리자 | [brew.sh](https://brew.sh) (`brew --version`) |
| **Python 3.9+** | 파이프라인 및 대시보드 백엔드 서버 | `python3 --version` |
| **Node.js 18+ (npm / npx)** | Higgsfield CLI 설치 및 ACP 에이전트 어댑터 실행 | `brew install node` (`node -v`) |
| **FFmpeg / FFprobe** | 24fps 결합, 트림, 1.1배속, 자막 오버레이 | `brew install ffmpeg` |
| **OpenAI Whisper CLI** | 단어 단위 한국어 STT 타임스탬프 추출 (Stage 6 자막) | `brew install openai-whisper` |
| **yt-dlp** *(권장)* | 레퍼런스 쇼츠 URL 제목·자막 자동 수집 | `brew install yt-dlp` |
| **pnpm** *(선택)* | `pnpm dev` / `stop` / `restart` 단축 스크립트 실행 | `npm i -g pnpm` *(없으면 `python3 dashboard_server.py` 사용)* |

### 2) AI 생성 엔진 (최소 1개 이상 필수)
| 엔진 | 역할 | 설치 / 로그인 |
| :--- | :--- | :--- |
| **Higgsfield CLI (`hf`)** *(기본)* | 이미지(`nano_banana_*` 등) · 비디오(`seedance_2_0_*` 등) 생성 | `npm install -g @higgsfield/cli` → `higgsfield auth login` |
| **Google Flow CLI (`flow` / `gflow`)** *(선택)* | `flow:nano-3`, `flow:omni-1.2-flash` 생성 (멀티 프로필 폴백 지원) | Flow CLI 설치 후 `flow auth login` (`flow auth list`로 확인) |
| **cut-mark** *(선택)* | Flow 생성 영상·이미지의 우측 하단 워터마크 자동 제거 | `~/.gemini/config/skills/cut-mark/scripts/remove_watermark.py` 존재 시 자동 실행 *(없으면 건너뜀)* |

### 3) AI 에이전트 CLI (대본·바이블 생성 & 웹 ACP 채팅, 최소 1개 권장)
> 웹 ACP 채팅(`pipeline/acp_manager.py`)은 보안을 위해 **API 키 환경변수를 제거하고 구독 OAuth 세션만 사용**합니다.

| 에이전트 | 용도 | 설치 / 로그인 |
| :--- | :--- | :--- |
| **Antigravity CLI (`agy`)** *(기본)* | 파이프라인 브릿지(대본/바이블/브레이크다운) + Gemini ACP 채팅 | `brew install --cask antigravity-cli` *(또는 Antigravity IDE 설치)* → `agy login` |
| **Claude Code (`claude`)** *(선택)* | 웹 ACP 채팅에서 Claude 사용 | `npm i -g @anthropic-ai/claude-code && claude login` *(어댑터 `npx -y @agentclientprotocol/claude-agent-acp` 자동 실행)* |
| **OpenAI Codex (`codex`)** *(선택)* | 웹 ACP 채팅에서 Codex 사용 | `npm i -g @openai/codex && codex login` *(어댑터 `npx -y @agentclientprotocol/codex-acp` 자동 실행)* |

> *(대안)* CLI 없이 OpenAI API만 쓰고 싶다면 `.env`에 `OPENAI_API_KEY`를 입력해 대본·바이블 폴백으로 사용할 수 있습니다.

---

## 🚀 처음부터 설치 & 빠른 시작 (Quick Start)

### 1. 저장소 클론 및 Python 패키지 설치
```bash
git clone https://github.com/nam-ai-trend/17_short_drama.git
cd 17_short_drama

# 가상환경 권장 (선택)
python3 -m venv .venv && source .venv/bin/activate

# 필수 파이썬 패키지 설치
pip install -r requirements.txt
```

### 2. 외부 CLI 도구 설치 (macOS Homebrew 기준)
```bash
# 1) Node.js, FFmpeg, Whisper, yt-dlp
brew install node ffmpeg openai-whisper yt-dlp

# 2) (선택) pnpm 단축 명령어용
npm install -g pnpm

# 3) Higgsfield CLI 설치 및 로그인 (이미지/비디오 생성)
npm install -g @higgsfield/cli
higgsfield auth login

# 4) AI 에이전트 CLI 설치 및 로그인 (사용할 것만 선택)
#    - Antigravity (기본 / 대본·바이블 브릿지 & Gemini ACP)
brew install --cask antigravity-cli
agy login

#    - (선택) Claude Code ACP
npm install -g @anthropic-ai/claude-code
claude login

#    - (선택) OpenAI Codex ACP
npm install -g @openai/codex
codex login

# 5) (선택) Google Flow 엔진 사용 시
flow auth login
flow auth list
```

### 2-1. 설치 확인 (복사해서 한 번에 점검)
```bash
python3 --version
node -v
which ffmpeg && which whisper
higgsfield --version
agy --version
```
- Python 패키지(`requirements.txt`): `Pillow>=10.0.0`, `numpy>=1.24.0`, `PyYAML>=6.0`, `jsonschema>=4.17.0` (1단계 `pip install -r requirements.txt`로 자동 설치됩니다.)

### 3. 환경 변수 & 설정 파일 확인
```bash
cp .env.example .env
```
`.env`에서 필요한 선택 항목만 입력합니다:
- `OPENAI_API_KEY`: Antigravity CLI 대신 OpenAI API 폴백을 사용할 경우
- `FLOW_PROFILE_PRIMARY` / `FLOW_PROFILE_FALLBACKS`: Google Flow CLI 기본 프로필 및 크레딧 소진 시 자동 전환 프로필(쉼표 구분)
- `config.yaml`의 `paths.ffmpeg_bin`이 본인 PC의 `which ffmpeg` 경로와 일치하는지 확인하세요.

### 4. 웹 대시보드 실행 · 종료 · 재시작
```bash
# 가장 간단한 실행 (pnpm / npm)
pnpm dev

# 또는 Python 직접 실행 (종료 시 Ctrl + C)
python3 dashboard_server.py

# 백그라운드 실행
nohup python3 dashboard_server.py > dashboard_server.log 2>&1 &

# 종료 / 재시작
pnpm stop
pnpm restart
```
서버가 켜지면 브라우저에서 **[http://localhost:8899](http://localhost:8899)** 로 접속합니다.

> **보안 참고:** 로컬 개인 제작 환경 기준 `dashboard_server.py`는 `8899` 포트(`0.0.0.0`)와 `CORS: *`로 열려 있으며 ACP `auto_approve`가 기본 활성화되어 있습니다. **공용 Wi-Fi나 외부에 노출된 환경에서 실행하지 마세요.** (로컬 전용으로 더 잠그려면 `server_address`를 `127.0.0.1`로, `Access-Control-Allow-Origin`을 `http://localhost:8899`로 제한하세요.)

### 5. 대시보드 단계별 제작 워크플로우

| 탭 | 작업 내용 | 실전 팁 |
| :--- | :--- | :--- |
| **ACP 채팅 (사이드 패널)** | 자연어로 레퍼런스 URL 분석·전 단계 자동 제작 요청 | 새로고침해도 백그라운드 작업이 유지되며 상태가 자동 복구됨 |
| **1. 대본 (Script)** | 단편/시리즈 프로젝트 생성, 비주얼 스타일 선택, 레퍼런스 URL/메모로 시놉시스 3안 → 대본 생성 또는 직접 입력 | 대본 수정 후 반드시 **저장**을 누른 뒤 바이블 생성 |
| **2. 바이블 & 샷 (Step 2)** | `bible.json` + `breakdown.json` 자동 생성 및 6~10초 컷 분할 검수 | 대사 3턴 이상·3명 이상 교차 씬은 자동으로 2~3개 세그먼트로 분할됨 |
| **3. 에셋 (Assets)** | 16:9 마스터 시트 3종(캐릭터/장소/소품) 생성 및 자동 슬라이싱 | 마음에 안 드는 에셋은 개별 수동 업로드로 즉시 교체 |
| **4. 키프레임 (Keyframes)** | 첫 씬(`seg01`) 및 독립 씬(`keyframe`)의 9:16 시작 이미지 생성 & 연결 방식 확인 | `state_reference` / `previous_frame` 씬은 키프레임 비용 절약 |
| **5. 테이크 & 최종 컷** | **영상 생성** (Higgsfield / Flow 선택) → **최종 컷 합치기** (1.1x + 자막 + QA) | 중단 시 **미생성 항목만 이어하기**, 개별 컷은 **단독 렌더링** |

### 6. CLI 단독 실행 (최종 컷만 빠르게 재합성)
```bash
python3 -c "
from pipeline.stage6_cut import build_final_cut
print(build_final_cut('outputs/프로젝트명', 'EP001', burn_subtitles=True, trim_silence=True))
"
```
*(배속을 바꾸고 싶으면 `playback_speed=1.0` 또는 `1.2` 등을 직접 전달하세요. 미지정 시 `config.yaml` 기본값 `1.1`이 적용됩니다.)*

---

## 🧠 핵심 제작 규칙 & 고도화 기능

### 1. 과밀 방지 세그먼트 분할 (`templates/breakdown.md`, `pipeline/stage3_breakdown.py`, `pipeline/antigravity_bridge.py`)
- **기본 길이 `6~10초`**: `11~15초`는 1~2명 화자·3컷 이하의 예외적 경우에만 허용.
- **강제 분할 트리거** (하나라도 해당하면 같은 씬이라도 2~3개 세그먼트로 분할):
  1. 대사 **2턴 초과** (3~4턴 티키타카)
  2. 총 컷 수 **3컷 초과** + **`1 shot = 1 cut` 원칙** (한 shot 안에 숨겨진 컷 금지)
  3. **3명 이상**이 대사·리액션을 주고받는 다자간 씬
  4. 마지막 대사 후 **엔딩/리액션 여유 1.5초 미만**

### 2. 카메라 무빙 & 레퍼런스 관리 (`templates/breakdown.md`, `pipeline/stage5_higgsfield.py`)
- **6대 공간 카메라 앵커 & 3차원(Z축) 지목**: `Master Staging`, `3-tier OTS`, `Side Profile`, `Reverse Reaction`, `Macro Insert`, `Low/High Angle` 교차 및 `diagonally FORWARD` 전경 지목 규칙.
- **정지 사진(`tableau`) 금지**: 엔딩·침묵 샷에서도 연속적인 살아있는 동작을 강제.
- **Seedance 9장 총합 한도 엄수**: `start_image` 포함 최대 9장 자동 제한, 4명 이상 시 캐릭터당 `sheet.png` 통합 모드로 자동 전환.
- **소품 피켓 누수 차단 & 이전 영상 무음화(`_muted.mp4`)**: 대화 샷에서 서류 시트 자동 제외, 연속 참조 영상의 오디오 트랙 제거, Higgsfield 5xx 오류 자동 재시도.

### 3. Whisper STT 정밀 자막 & 리액션 보호 트림 (`pipeline/stage6_cut.py`)
- **단어별 타임스탬프 1:1 보존 + Bigram 오타 교정**: 대본 참조로 발화 뼈대는 유지하면서 오타만 자동 교정.
- **한국어 의미 단위 분할 (`max_len=18`)**:
  - **보조용언·의존명사·단위 앞 끊기 금지** (`EXACT_BOUND_FOLLOWERS` / `PREFIX_BOUND_FOLLOWERS`): `"어머님도 행복하게 / 해 드릴 수 있습니다."`, `"아침 먹으러 기사 식당 가 볼게요"`처럼 `"해 / 드릴"`, `"가 / 볼게요"` 갈라짐 차단.
  - **구두점 없는 문장 종결어미 인식** (`SENTENCE_ENDINGS`): Whisper가 마침표를 생략해도 문장 경계에서 정확히 분할.
  - **고아 단어 & 짧은 호칭 병합**: `"자네,"`나 `"볼게요"` 같은 1어절 짧은 조각이 단독으로 떨어지지 않도록 앞/뒤 청크와 자동 병합.
  - **SRT 화자명 일관성**: 영상 번인 자막과 동일하게 깔끔한 대사 텍스트만 출력.
- **리액션 샷 보호 스마트 트림**: `lead_pad=0.30s`, `tail_pad=1.50s` (마지막 씬 `1.80s`), `min_trim_threshold=0.80s`로 정상 리액션 여운을 보존하며, `_shot_has_spoken_dialogue()`로 **의도된 무대사 인트로·아웃트로 샷은 원본 끝까지 100% 보호**.
- **기본 1.1배속 & 자동 QA**: 피치 유지 `atempo=1.1` + 자막 타임코드 자동 보정 + `qa_report.json` & `continuity_grid.jpg` 생성.

---

## 🎨 지원 모델 목록

### Higgsfield 엔진 (`provider: "higgsfield"`)
- **비디오 모델 (12종):** `seedance_2_0_mini` *(기본, 4~15초)*, `seedance_2_0`, `seedance_2_5`, `magi_2`, `wan3_0`, `wan2_6`, `kling_4_0_flash`, `kling4_0`, `veo3_1_lite`, `veo3_1`, `grok_video_v15_lite`, `minimax_h3`
- **이미지 모델 (11종):** `nano_banana_2_1` *(기본)*, `nano_banana_3` *(최신 플래그십)*, `nano_banana_pro`, `nano_banana_2_lite`, `nano_banana_flash`, `seedream_5_0_flash`, `seedream_v5_lite`, `seedream_5_5`, `flux_3_image`, `gpt_image_2_6`, `text2image_soul_v2`

### Google Flow 엔진 (`provider: "flow"`)
- **비디오 모델 (1종):** `flow:omni-1.2-flash` *(3~15초 1초 단위, R2V 최대 7장, 360p/720p)*
- **이미지 모델 (5종):** `flow:nano-3` *(기본, 최대 14장 레퍼런스)*, `flow:nano-2.1` *(최대 10장)*, `flow:nano-pro` *(최대 10장)*, `flow:nano2-lite` *(최대 3장)*, `flow:imagen4` *(최대 3장)*

*(모델별 크레딧·배지 정보는 대시보드 상단 모델 선택 드롭다운에서 실시간 확인할 수 있습니다.)*

---

## ⚙️ 주요 설정 (`config.yaml`)

```yaml
provider: "higgsfield"          # 기본 생성 엔진: "higgsfield" | "flow"

flow:
  video_model: "flow:omni-1.2-flash"
  image_model: "flow:nano-3"
  resolution: "720p"
  remove_watermark: true        # cut-mark 워터마크 자동 제거
  jitter_seconds: 2.5

video:
  model: "seedance_2_0_mini"    # 기본 비디오 모델 (4~15초 정수)
  aspect_ratio: "9:16"
  resolution: "720p"
  fps: 24                       # 24fps 전역 고정
  playback_speed: 1.1           # 최종 컷 기본 배속 (피치 유지 1.1x + 자막 싱크)

image:
  model: "nano_banana_2_1"      # 마스터 시트 & 키프레임 기본 모델
```

---

## 📁 프로젝트 폴더 구조

```text
17_short_drama/
├── README.md                    # 설치 및 사용 가이드
├── requirements.txt             # 필수 Python 패키지 목록
├── .env.example                 # 환경 변수 예시 (.env 복사 후 사용)
├── config.yaml                  # 전역 엔진·모델·해상도·24fps·1.1x 배속 설정
├── dashboard_server.py          # 로컬 웹 대시보드 백엔드 서버 (포트 8899)
├── dashboard/index.html         # 단편/시리즈 5단계 스튜디오 + ACP 채팅 UI
├── run_pipeline.py              # CLI 파이프라인 진입점
├── pipeline/
│   ├── acp_manager.py           # ACP(Agent Client Protocol) 싱글톤 세션 & SSE 채팅 관리
│   ├── antigravity_bridge.py    # 시놉시스·대본·바이블·브레이크다운 생성 브릿지
│   ├── project_meta.py          # 프로젝트 메타데이터 & 3대 비주얼 스타일 프리셋
│   ├── series_engine.py         # 5~30화 시리즈 기획/생성 엔진
│   ├── series_memory.py         # Story Blueprint & Continuity Ledger 관리
│   ├── series_review.py         # Knowledge Leak / 연재 검수
│   ├── continuity.py            # 인접 씬 연결 모드 판별
│   ├── stage1_bible.py          # 스토리 바이블 스키마 검증 & 프롬프트 생성
│   ├── stage2_assets.py         # 16:9 마스터 시트 생성 & 자동 슬라이싱/얼굴 추출
│   ├── stage3_breakdown.py      # 에피소드 컷 분할 & 검증
│   ├── stage4_keyframes.py      # 9:16 키프레임 계획 & 멀티 레퍼런스 조합
│   ├── stage5_higgsfield.py     # Seedance I2V 프롬프트 조립, 연속성, 레퍼런스 관리
│   ├── stage6_cut.py            # 리액션 보호 Trim, Whisper STT 자막, 1.1x 합성, QA 게이트
│   └── providers/               # Google Flow CLI 격리 프로바이더 (flow_client/pipeline/prompt_builder)
├── templates/                   # 바이블·브레이크다운·시리즈·비디오·씬 프롬프트 템플릿
├── schemas/                     # JSON 스키마 정의 (bible, breakdown, series, ledger 등)
└── outputs/                     # 실행 시 자동 생성되는 프로젝트 산출물 (.gitignore 제외)
```

---

## 🔧 트러블슈팅 FAQ

- **코드 수정 후 대시보드에 반영이 안 돼요**
  - Python 모듈은 서버 시작 시 메모리에 로드되므로 수정 후 대시보드 서버를 재시작해야 합니다:
    ```bash
    pnpm restart
    # 또는: kill $(lsof -t -i :8899) 2>/dev/null; python3 dashboard_server.py
    ```
- **ACP 채팅 중 웹을 새로고침해도 되나요?**
  - 네! ACP 세션은 서버(`ACP_MANAGER`)에서 백그라운드로 유지되므로 새로고침해도 작업이 취소되지 않고 현재 상태와 메시지가 자동 복구됩니다.
- **영상 생성 중간에 끊겼어요 (크레딧 아끼고 싶어요)**
  - 5번 탭에서 **미생성 항목만 이어하기 (`skip_existing`)**를 선택하면 이미 완성된 `segXX_take01.mp4`는 건너뛰고 남은 씬부터 이어서 렌더링합니다.
- **자막·배속만 다시 뽑고 싶어요 (영상 재렌더링 없이)**
  - 5번 탭의 **최종 컷 합치기** 버튼은 기존 테이크를 재사용하므로 추가 크레딧 소모 없이 Whisper STT + 자막 번인 + 1.1배속 합본만 다시 수행합니다.
