"""Project mode metadata (One-Shot vs Series) and cross-project Story Blueprint resolution."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from pipeline.common import ensure_dir, read_json, write_json
from pipeline.story_runtime import load_target_duration, save_target_duration

PROJECT_META_FILE = "project_meta.json"
STORY_BLUEPRINT_FILE = "story_blueprint.json"
SERIES_BIBLE_FILE = "series_bible.json"
SERIES_PROPOSALS_FILE = "series_proposals.json"
CONTINUITY_LEDGER_FILE = "continuity_ledger.json"
GLOBAL_REVIEW_FILE = "global_review.json"

VALID_PROJECT_TYPES = ("oneshot", "series")
VALID_ENTRY_MODES = ("ideation", "manuscript_split")
VALID_INHERITANCE_MODES = ("blueprint", "season2")
VALID_VISUAL_STYLES = ("all_three", "korean_realistic", "western_rofan", "chinese_glam")

VISUAL_STYLE_PRESETS: Dict[str, Dict[str, str]] = {
    "all_three": {
        "id": "all_three",
        "label": "🎨 3유형 1안씩 비교 (안1 서양풍 · 안2 중국풍 · 안3 한국풍)",
        "short_label": "3유형 비교",
        "character_directive": (
            "Proposal 1: Photorealistic European royal aristocracy (western_rofan); "
            "Proposal 2: Ultra-handsome East Asian flower-boy billionaire C-drama glam (chinese_glam); "
            "Proposal 3: Grounded realistic modern K-drama actors (korean_realistic)."
        ),
        "scene_directive": (
            "Proposal 1: Opulent baroque European palace & candlelit ballroom; "
            "Proposal 2: Sunlit ultra-luxury marble staircase billionaire mansion; "
            "Proposal 3: Authentic modern South Korean interior/city setting."
        ),
        "lighting_directive": "Match each proposal's designated visual_style lighting directive",
        "naming_directive": (
            "반드시 안 1은 visual_style='western_rofan'(서양 로판 귀족 작명·제복·드레스·궁전 + 찰진 한국어 막장 대사), "
            "안 2는 visual_style='chinese_glam'(중국풍 꽃미남·초호화 재벌 대저택 웹드), "
            "안 3은 visual_style='korean_realistic'(한국풍 찐 실사 드라마)으로 3개 유형을 1안씩 배정하세요!"
        ),
    },
    "korean_realistic": {
        "id": "korean_realistic",
        "label": "🇰🇷 한국풍 (찐 한국 실사 드라마)",
        "short_label": "한국풍 실사",
        "character_directive": (
            "Realistic Korean drama actors, natural everyday Korean facial features and authentic expressions, "
            "modern Seoul contemporary styling, grounded K-drama television cinematography"
        ),
        "scene_directive": (
            "Authentic modern South Korean architectural interiors and streets, realistic natural and tungsten lighting, "
            "Korean TV drama production design"
        ),
        "lighting_directive": "Grounded cinematic K-drama lighting, natural skin textures, crisp 35mm film realism",
        "naming_directive": "자연스러운 현대 한국인 이름과 한국 배경(서울·회사·가정·한정식집 등)을 사용하세요.",
    },
    "western_rofan": {
        "id": "western_rofan",
        "label": "🏰 서양풍 (유럽 로판·황실 귀족)",
        "short_label": "서양풍 로판",
        "character_directive": (
            "Authentic live-action British and Western European Caucasian film actors (100% Western European heritage, "
            "distinct European bone structure), real unretouched human skin pores, subtle natural imperfections, "
            "natural flyaway hair strands, realistic expressive eyes, photographed on ARRI Alexa / 35mm cinema lens. "
            "Authentic 19th-century European historical tailoring (heavy woven wool royal military uniforms with real brass "
            "buttons and braided gold epaulettes, genuine silk and velvet period gowns with hand-stitched embroidery, real "
            "metal and gemstone jewelry) — authentic BBC / HBO live-action period film photography (like Pride & Prejudice, "
            "The Crown, Bridgerton), strictly NO CGI, NO 3D render, NO digital painting, NO illustration, NO plastic airbrushed skin"
        ),
        "scene_directive": (
            "Real historical European palace interiors photographed on location on 35mm cinema film (Versailles, Vienna, "
            "and British stately home realism), authentic aged marble columns, real beeswax candles with natural warm flame "
            "falloff, heavy woven velvet drapes, genuine antique wood and gilt moldings — live-action period film production "
            "photography, strictly NO CGI, NO 3D game render, NO fantasy concept art"
        ),
        "lighting_directive": (
            "Naturalistic 35mm Kodak film / ARRI Alexa cinematography, authentic soft studio or practical candlelight falloff, "
            "subtle natural optical grain, realistic shadows and shallow depth of field, prestigious BBC/HBO live-action period "
            "drama film color grading"
        ),
        "naming_directive": (
            "서양 로판 귀족 작명(예: 아델라이드 공녀, 루시안 대공, 카시안 황태자, 벨라 공작부인 등)을 사용하되, "
            "대사는 찰진 한국어 K-막장 로판 말투(하오체/귀족 반말·존댓말 믹스)로 작성하세요. "
            "인물 외형(appearance) 영문 묘사 시 반드시 'Caucasian/European live-action actor' 인종과 실제 영화 배우 느낌의 자연스러운 피부·이목구비를 명시하세요."
        ),
    },
    "chinese_glam": {
        "id": "chinese_glam",
        "label": "✨ 중국풍 (꽃미남·초호화 재벌 웹드)",
        "short_label": "중국풍 꽃미남",
        "character_directive": (
            "Ultra-handsome East Asian idol-tier flower-boy male leads and porcelain-skin graceful female leads "
            "(sharp V-line jaw, glossy styled hair, charismatic intense gaze, C-drama / vertical billionaire web-drama visual), "
            "luxury designer tailored black/silk suits with lapel chains, high-fashion couture dresses and crisp chic outfits"
        ),
        "scene_directive": (
            "Ultra-luxurious billionaire mansion grand marble staircases with gold railings, towering sunlit floor-to-ceiling "
            "windows, floral arrangements, modern penthouse suites and glamorous high-society banquet halls"
        ),
        "lighting_directive": (
            "Luminous high-key luxury romance glow, soft sunlit rim light, spotless editorial beauty lighting, "
            "glamorous modern C-drama short-series aesthetic"
        ),
        "naming_directive": (
            "세련된 동아시아 현대 재벌/로맨스 웹드 감성의 이름과 초호화 저택·재벌가 배경을 사용하세요. "
            "대사는 자연스럽고 중독성 강한 한국어 숏드라마 구어체로 작성하세요."
        ),
    },
}


def get_visual_style_spec(project_or_style: Union[str, Path, None], for_rendering: bool = False) -> Dict[str, str]:
    """Return the visual style preset dictionary for a project directory or style ID."""
    sid: Optional[str] = None
    if isinstance(project_or_style, str) and project_or_style in VISUAL_STYLE_PRESETS:
        sid = project_or_style
    elif project_or_style is not None:
        p = Path(project_or_style)
        if p.exists():
            meta = load_project_meta(p)
            sid = meta.get("visual_style", "korean_realistic")
    if for_rendering and sid == "all_three":
        sid = "korean_realistic"
    return dict(VISUAL_STYLE_PRESETS.get(sid or "korean_realistic", VISUAL_STYLE_PRESETS["korean_realistic"]))

MIN_SERIES_EPISODES = 5
MAX_SERIES_EPISODES = 30
DEFAULT_SERIES_EPISODES = 8
DEFAULT_SERIES_DURATION = 75


def episode_id_for(index: int) -> str:
    idx = max(1, int(index))
    return f"EP{idx:03d}"


def episode_index_of(episode_id: str) -> int:
    match = re.fullmatch(r"EP(\d{3})", str(episode_id or "").strip().upper())
    if not match:
        raise ValueError(f"유효하지 않은 에피소드 ID입니다: {episode_id!r} (예: EP001)")
    return int(match.group(1))


def normalize_episode_count(value: Any, project_type: str = "series") -> int:
    if project_type == "oneshot":
        return 1
    try:
        count = int(value)
    except (TypeError, ValueError):
        return DEFAULT_SERIES_EPISODES
    return max(MIN_SERIES_EPISODES, min(MAX_SERIES_EPISODES, count))


def load_project_meta(project_dir: Union[str, Path]) -> Dict[str, Any]:
    """Load project_meta.json; missing files automatically fall back to legacy One-Shot mode."""
    pdir = Path(project_dir)
    meta_path = pdir / PROJECT_META_FILE
    existing_duration = load_target_duration(pdir)
    default_meta: Dict[str, Any] = {
        "project_type": "oneshot",
        "episode_count": 1,
        "target_duration": existing_duration,
        "genre_preset": "custom",
        "visual_style": "korean_realistic",
        "entry_mode": "ideation",
        "base_project": None,
        "inheritance_mode": "blueprint",
    }
    if not meta_path.exists():
        return default_meta
    try:
        raw = read_json(meta_path)
    except Exception:
        return default_meta
    if not isinstance(raw, dict):
        return default_meta

    ptype = str(raw.get("project_type") or "oneshot").strip().lower()
    if ptype not in VALID_PROJECT_TYPES:
        ptype = "oneshot"

    entry_mode = str(raw.get("entry_mode") or "ideation").strip().lower()
    if entry_mode not in VALID_ENTRY_MODES:
        entry_mode = "ideation"

    inh_mode = str(raw.get("inheritance_mode") or "blueprint").strip().lower()
    if inh_mode not in VALID_INHERITANCE_MODES:
        inh_mode = "blueprint"

    vstyle = str(raw.get("visual_style") or "korean_realistic").strip().lower()
    if vstyle not in VALID_VISUAL_STYLES:
        vstyle = "korean_realistic"

    try:
        target_duration = int(raw.get("target_duration") or existing_duration)
    except (TypeError, ValueError):
        target_duration = existing_duration
    target_duration = max(30, min(150, target_duration))

    base_project = str(raw.get("base_project") or "").strip() or None

    return {
        "project_type": ptype,
        "episode_count": normalize_episode_count(raw.get("episode_count"), project_type=ptype),
        "target_duration": target_duration,
        "genre_preset": str(raw.get("genre_preset") or "custom").strip() or "custom",
        "visual_style": vstyle,
        "entry_mode": entry_mode,
        "base_project": base_project,
        "inheritance_mode": inh_mode,
    }


def save_project_meta(project_dir: Union[str, Path], meta: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist project_meta.json while keeping story_settings.json aligned."""
    pdir = ensure_dir(project_dir)
    current = load_project_meta(pdir)
    merged = {**current, **(meta or {})}

    ptype = str(merged.get("project_type") or "oneshot").strip().lower()
    if ptype not in VALID_PROJECT_TYPES:
        raise ValueError(f"지원하지 않는 project_type입니다: {ptype!r}")

    entry_mode = str(merged.get("entry_mode") or "ideation").strip().lower()
    if entry_mode not in VALID_ENTRY_MODES:
        entry_mode = "ideation"

    inh_mode = str(merged.get("inheritance_mode") or "blueprint").strip().lower()
    if inh_mode not in VALID_INHERITANCE_MODES:
        inh_mode = "blueprint"

    vstyle = str(merged.get("visual_style") or "korean_realistic").strip().lower()
    if vstyle not in VALID_VISUAL_STYLES:
        vstyle = "korean_realistic"

    try:
        target_duration = int(
            merged.get("target_duration")
            or (DEFAULT_SERIES_DURATION if ptype == "series" else load_target_duration(pdir))
        )
    except (TypeError, ValueError):
        target_duration = DEFAULT_SERIES_DURATION if ptype == "series" else 60
    target_duration = max(30, min(150, target_duration))

    normalized: Dict[str, Any] = {
        "project_type": ptype,
        "episode_count": normalize_episode_count(merged.get("episode_count"), project_type=ptype),
        "target_duration": target_duration,
        "genre_preset": str(merged.get("genre_preset") or "custom").strip() or "custom",
        "visual_style": vstyle,
        "entry_mode": entry_mode,
        "base_project": str(merged.get("base_project") or "").strip() or None,
        "inheritance_mode": inh_mode,
    }
    write_json(pdir / PROJECT_META_FILE, normalized)

    # Keep story_settings.json synced for existing One-Shot / Stage 3 runtime helpers
    nearest_legacy = min((30, 45, 60, 75, 90, 120), key=lambda d: abs(d - target_duration))
    save_target_duration(pdir, nearest_legacy)
    return normalized


def is_series_project(project_dir: Union[str, Path]) -> bool:
    return load_project_meta(project_dir).get("project_type") == "series"


def resolve_episode_screenplay_path(
    project_dir: Union[str, Path],
    episode_id: str = "EP001",
) -> Optional[Path]:
    """Resolve the screenplay file for a given episode.

    - Series projects: look inside episodes/<episode_id>/screenplay.{fountain,txt,md} first.
    - One-Shot projects: preserve existing project-root screenplay.{fountain,txt,md} behavior.
    """
    pdir = Path(project_dir)
    ep_dir = pdir / "episodes" / episode_id
    if is_series_project(pdir):
        for ext in (".fountain", ".txt", ".md"):
            cand = ep_dir / f"screenplay{ext}"
            if cand.exists():
                return cand
        return None

    for ext in (".fountain", ".txt", ".md"):
        cand = pdir / f"screenplay{ext}"
        if cand.exists():
            return cand
    return None


def list_projects_with_meta(outputs_dir: Union[str, Path]) -> List[Dict[str, Any]]:
    """Return metadata summaries for all projects in outputs_dir."""
    root = Path(outputs_dir)
    if not root.exists():
        return []
    items: List[Dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        meta = load_project_meta(child)
        episodes_dir = child / "episodes"
        drafted_episodes: List[str] = []
        completed_cuts: List[str] = []
        if episodes_dir.exists():
            for ep_dir in sorted(episodes_dir.iterdir()):
                if not ep_dir.is_dir() or not re.fullmatch(r"EP\d{3}", ep_dir.name):
                    continue
                if any((ep_dir / f"screenplay{ext}").exists() for ext in (".fountain", ".txt", ".md")):
                    drafted_episodes.append(ep_dir.name)
                if (ep_dir / "cut" / "final_cut.mp4").exists():
                    completed_cuts.append(ep_dir.name)
        items.append({
            "name": child.name,
            **meta,
            "has_blueprint": (child / STORY_BLUEPRINT_FILE).exists(),
            "has_series_bible": (child / SERIES_BIBLE_FILE).exists(),
            "drafted_episodes": drafted_episodes,
            "completed_cuts": completed_cuts,
        })
    return items


def load_base_project_blueprint(
    outputs_dir: Union[str, Path],
    base_project_name: str,
) -> Optional[Dict[str, Any]]:
    """Load story_blueprint.json from a prior project (or synthesize a lightweight fallback from bible.json)."""
    if not base_project_name:
        return None
    base_dir = Path(outputs_dir) / base_project_name
    if not base_dir.exists():
        return None

    bp_path = base_dir / STORY_BLUEPRINT_FILE
    if bp_path.exists():
        try:
            data = read_json(bp_path)
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    # Fallback: synthesize structural blueprint from an existing Series Bible or One-Shot Bible
    sb_path = base_dir / SERIES_BIBLE_FILE
    if sb_path.exists():
        try:
            sb = read_json(sb_path)
            return derive_blueprint_from_series_bible(sb, source_project=base_project_name)
        except Exception:
            pass

    bible_path = base_dir / "bible.json"
    if bible_path.exists():
        try:
            bible = read_json(bible_path)
            forbidden = [
                str(c.get("name") or "").strip()
                for c in (bible.get("characters") or [])
                if isinstance(c, dict) and str(c.get("name") or "").strip()
            ]
            forbidden.extend(
                str(s.get("name") or "").strip()
                for s in (bible.get("scenes") or [])
                if isinstance(s, dict) and str(s.get("name") or "").strip()
            )
            return {
                "source_project": base_project_name,
                "source_summary": str(bible.get("logline") or bible.get("title") or "").strip(),
                "genre_family": "short_drama_reversal",
                "emotional_promise": str(bible.get("tone") or "긴장감과 감정적 카타르시스").strip(),
                "hook_dna": {
                    "opening_hook_type": "confrontation",
                    "opening_mechanism": "첫 0~3초 시각 갈등 및 기이한 행동으로 호기심 훅 선타격",
                    "central_question_pattern": "주인공이 불리한 구조 속에서 숨겨진 진실과 증거로 판을 뒤집을 수 있는가?",
                },
                "conflict_engine_pattern": "억압/오해 → 물증 포착 → 권력·감정 역전 → 대가와 여운",
                "story_pattern_per_episode": "직전 위기 직결 → 소목표 시도 → 물증/정보 반전 → 다음 화 클리프행어",
                "escalation_rhythm": [
                    {"phase": "1막 도입 훅", "ratio_range": "0-20%", "emotional_intensity": 6, "structural_goal": "즉각적 갈등과 핵심 질문 투하"},
                    {"phase": "2막 갈등 격화", "ratio_range": "20-55%", "emotional_intensity": 8, "structural_goal": "질적 위기 상승과 떡밥 심화"},
                    {"phase": "미드포인트 대반전", "ratio_range": "55-75%", "emotional_intensity": 9, "structural_goal": "판도를 뒤집는 정보 폭탄"},
                    {"phase": "3막 최종 폭발", "ratio_range": "75-100%", "emotional_intensity": 10, "structural_goal": "모든 떡밥 회수와 대카타르시스"},
                ],
                "cliffhanger_patterns": ["정보 폭탄 직후 절단", "결정적 물증 발견 순간 발각 위기"],
                "information_tools": ["dramatic_irony", "surprise", "mystery", "suspense"],
                "anti_clone_forbidden_terms": sorted(set(forbidden)),
            }
        except Exception:
            pass
    return None


def derive_blueprint_from_series_bible(
    series_bible: Dict[str, Any],
    source_project: str,
) -> Dict[str, Any]:
    """Derive a reusable Story Blueprint directly from a confirmed Series Bible."""
    engine = series_bible.get("series_engine") or {}
    outlines = series_bible.get("episode_outlines") or []
    forbidden: List[str] = []
    for ch in series_bible.get("characters") or []:
        if isinstance(ch, dict):
            name = str(ch.get("name") or "").strip()
            if name:
                forbidden.append(name)
            for alias in ch.get("aliases") or []:
                if str(alias).strip():
                    forbidden.append(str(alias).strip())
    for sc in series_bible.get("scenes") or []:
        if isinstance(sc, dict) and str(sc.get("name") or "").strip():
            forbidden.append(str(sc["name"]).strip())
    for pr in series_bible.get("props") or []:
        if isinstance(pr, dict) and str(pr.get("name") or "").strip():
            forbidden.append(str(pr["name"]).strip())

    cliff_patterns = [
        f"{o.get('cliffhanger_type', 'Hard')} Cliff ({o.get('information_tool', 'surprise')})"
        for o in outlines[:-1]
        if isinstance(o, dict)
    ]
    unique_cliffs = list(dict.fromkeys(cliff_patterns))[:4] or ["정보 폭탄 직후 절단"]
    info_tools = list(
        dict.fromkeys(
            str(o.get("information_tool") or "").strip()
            for o in outlines
            if isinstance(o, dict) and str(o.get("information_tool") or "").strip()
        )
    ) or ["dramatic_irony", "surprise", "mystery", "suspense"]

    return {
        "source_project": source_project,
        "source_summary": str(series_bible.get("logline") or series_bible.get("title") or "").strip(),
        "genre_family": str(series_bible.get("genre_engine") or "short_drama_series").strip(),
        "emotional_promise": str(series_bible.get("tone") or "고밀도 숏폼 몰입과 카타르시스").strip(),
        "hook_dna": {
            "opening_hook_type": str(series_bible.get("hook_type") or "confrontation").strip(),
            "opening_mechanism": str(
                (outlines[0].get("opening_hook") if outlines and isinstance(outlines[0], dict) else "")
                or "0~3초 강렬한 시각 갈등과 핵심 질문 선타격"
            ).strip(),
            "central_question_pattern": str(
                engine.get("central_question") or "주인공이 적대적 환경에서 진실을 밝혀내고 판을 뒤집을 수 있는가?"
            ).strip(),
        },
        "conflict_engine_pattern": str(engine.get("central_conflict") or "비대칭 갈등과 정보 격차의 연쇄 충돌").strip(),
        "story_pattern_per_episode": str(
            engine.get("story_pattern") or "직전 클리프행어 직결 → 소결과 낙정 → 새 부채 생성 + 엔딩 클리프행어"
        ).strip(),
        "escalation_rhythm": [
            {"phase": "1막 도입 훅", "ratio_range": "0-20%", "emotional_intensity": 6, "structural_goal": "즉각적 갈등 진입 및 핵심 떡밥 투하"},
            {"phase": "2막 갈등 격화", "ratio_range": "20-55%", "emotional_intensity": 8, "structural_goal": "대가 상승과 인물 지뢰 점화"},
            {"phase": "미드포인트 대반전", "ratio_range": "55-75%", "emotional_intensity": 9, "structural_goal": "게임의 규칙을 바꾸는 정보 폭탄"},
            {"phase": "3막 최종 폭발·회수", "ratio_range": "75-100%", "emotional_intensity": 10, "structural_goal": "모든 떡밥 회수와 결말 보상"},
        ],
        "cliffhanger_patterns": unique_cliffs,
        "information_tools": info_tools,
        "anti_clone_forbidden_terms": sorted(set(forbidden)),
    }


def load_season2_context(
    outputs_dir: Union[str, Path],
    base_project_name: str,
) -> Optional[Dict[str, Any]]:
    """Load Season 1 world, characters, ending state, and unresolved threads for Season 2 continuation."""
    if not base_project_name:
        return None
    base_dir = Path(outputs_dir) / base_project_name
    sb_path = base_dir / SERIES_BIBLE_FILE
    if not sb_path.exists():
        return None
    try:
        sb = read_json(sb_path)
    except Exception:
        return None
    ledger_path = base_dir / CONTINUITY_LEDGER_FILE
    ledger = read_json(ledger_path) if ledger_path.exists() else {}
    return {
        "season1_project": base_project_name,
        "title": sb.get("title"),
        "logline": sb.get("logline"),
        "series_engine": sb.get("series_engine"),
        "season_arc": sb.get("season_arc"),
        "characters": [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "role": c.get("role"),
                "surface_vs_crack": c.get("surface_vs_crack", ""),
            }
            for c in (sb.get("characters") or [])
            if isinstance(c, dict)
        ],
        "final_ledger_state": {
            "latest_episode": ledger.get("latest_episode"),
            "characters": ledger.get("characters", {}),
            "open_debts": [d for d in (ledger.get("open_debts") or []) if not d.get("settled")],
        },
    }

