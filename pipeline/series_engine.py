"""Phase 1 Series Story & Continuity Engine.

Orchestrates:
1. Story Blueprint extraction & cross-project inheritance (blueprint / season2)
2. Structured 3-option Series Proposals + feedback refinement + diversity/anti-clone audit
3. Stop Gate A: Series Bible + Plot Thread Matrix + Episode Outlines + ContinuityLedger + bible.json sync
4. Stop Gate B: Episode drafting (1-by-1 or batch with checkpoints) using HandoffPacket + Local Review + targeted rewrite
5. Global Boundary Review across all EP N <-> EP N+1 seams & Plot Thread payoffs
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from pipeline.antigravity_bridge import (
    extract_json_object,
    fetch_reference_context,
    run_antigravity_prompt,
)
from pipeline.common import ensure_dir, read_json, render_template, validate_json, write_json
from pipeline.project_meta import (
    GLOBAL_REVIEW_FILE,
    SERIES_BIBLE_FILE,
    SERIES_PROPOSALS_FILE,
    STORY_BLUEPRINT_FILE,
    derive_blueprint_from_series_bible,
    episode_id_for,
    episode_index_of,
    get_visual_style_spec,
    load_base_project_blueprint,
    load_project_meta,
    load_season2_context,
    resolve_episode_screenplay_path,
    save_project_meta,
)
from pipeline.series_memory import (
    apply_ledger_delta,
    build_handoff_packet,
    extract_ending_excerpt,
    get_ledger_state_before,
    init_continuity_ledger,
    load_continuity_ledger,
    save_continuity_ledger,
    sync_series_bible_to_production_bible,
)
from pipeline.series_review import (
    DEFAULT_MIN_SCORE,
    audit_plot_threads,
    merge_local_review,
    review_episode_script_deterministic,
    review_series_proposals,
)

SERIES_SKILL_PATH = Path.home() / ".gemini" / "config" / "skills" / "series-drama-writer" / "SKILL.md"


def _load_series_skill_excerpt() -> str:
    if SERIES_SKILL_PATH.exists():
        return SERIES_SKILL_PATH.read_text(encoding="utf-8", errors="ignore")[:3800]
    return ""


def _invoke_llm(
    prompt: str,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    timeout: int = 600,
) -> str:
    skill_excerpt = _load_series_skill_excerpt()
    full_prompt = (
        f"[SERIES DRAMA WRITER CRAFT RULES]\n{skill_excerpt}\n\n{prompt}"
        if skill_excerpt
        else prompt
    )
    if llm_fn is not None:
        return llm_fn(full_prompt)
    return run_antigravity_prompt(full_prompt, timeout=timeout, log_fn=log_fn)


def _format_ref_context_text(ref_ctx: Dict[str, Any], raw_text: str = "") -> str:
    parts: List[str] = []
    if ref_ctx.get("title"):
        parts.append(f"Title: {ref_ctx['title']}")
    if ref_ctx.get("uploader"):
        parts.append(f"Channel: {ref_ctx['uploader']}")
    if ref_ctx.get("description"):
        parts.append(f"Description: {ref_ctx['description']}")
    if ref_ctx.get("transcript"):
        parts.append(f"Transcript:\n{ref_ctx['transcript']}")
    if raw_text.strip():
        parts.append(f"Provided Text:\n{raw_text.strip()[:8000]}")
    return "\n\n".join(parts) or "(레퍼런스 본문 없음 — 메모/구상 기반으로 구조 추출)"


def extract_story_blueprint(
    project_dir: Union[str, Path],
    reference_url: str = "",
    reference_text: str = "",
    notes: str = "",
    genre_preset: str = "custom",
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Extract a reusable Story Blueprint (structure only, anti-clone terms isolated)."""
    pdir = ensure_dir(project_dir)
    if log_fn:
        log_fn("🧬 레퍼런스/구상에서 Story Blueprint(흥행 구조 설계도) 추출 중...")

    ref_ctx = fetch_reference_context(reference_url) if reference_url.strip() else {}
    combined_text = _format_ref_context_text(ref_ctx, reference_text)

    prompt = render_template(
        "series_blueprint.md",
        {
            "source_project": pdir.name,
            "reference_url": reference_url.strip() or "(none)",
            "genre_preset": genre_preset or "custom",
            "notes": notes.strip() or "(none)",
            "reference_text": combined_text,
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    blueprint = extract_json_object(raw)
    blueprint.setdefault("source_project", pdir.name)
    blueprint.setdefault("anti_clone_forbidden_terms", [])

    ok, err = validate_json(blueprint, "story_blueprint.schema.json")
    if not ok:
        raise ValueError(f"Story Blueprint 스키마 검증 실패: {err}")

    write_json(pdir / STORY_BLUEPRINT_FILE, blueprint)
    if log_fn:
        log_fn(f"✅ Story Blueprint 저장 완료 ({pdir.name}/{STORY_BLUEPRINT_FILE})")
    return blueprint


def _normalize_proposals_payload(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    proposals = raw.get("proposals")
    if not isinstance(proposals, list):
        raise ValueError("LLM 응답에 'proposals' 배열이 없습니다.")
    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(proposals):
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["index"] = idx
        normalized.append(entry)
    return normalized


def generate_series_proposals(
    project_dir: Union[str, Path],
    reference_url: str = "",
    notes: str = "",
    reference_text: str = "",
    episode_count: Optional[int] = None,
    target_duration: Optional[int] = None,
    entry_mode: Optional[str] = None,
    genre_preset: Optional[str] = None,
    visual_style: Optional[str] = None,
    base_project: Optional[str] = None,
    inheritance_mode: Optional[str] = None,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Generate 3 structurally distinct, episode-by-episode Series Proposals.

    Supports:
    - Ideation mode (reference URL / rough notes)
    - Manuscript split mode (existing long draft -> N-episode split)
    - Cross-project inheritance from `base_project` (`blueprint` anti-clone OR `season2`)
    """
    pdir = ensure_dir(project_dir)
    meta = load_project_meta(pdir)
    updated_meta = save_project_meta(
        pdir,
        {
            "project_type": "series",
            "episode_count": episode_count if episode_count is not None else meta.get("episode_count", 8),
            "target_duration": target_duration if target_duration is not None else meta.get("target_duration", 75),
            "entry_mode": entry_mode or meta.get("entry_mode", "ideation"),
            "genre_preset": genre_preset or meta.get("genre_preset", "custom"),
            "visual_style": visual_style or meta.get("visual_style", "korean_realistic"),
            "base_project": base_project if base_project is not None else meta.get("base_project"),
            "inheritance_mode": inheritance_mode or meta.get("inheritance_mode", "blueprint"),
        },
    )

    ep_count = updated_meta["episode_count"]
    dur = updated_meta["target_duration"]
    e_mode = updated_meta["entry_mode"]
    g_preset = updated_meta["genre_preset"]
    v_style = updated_meta["visual_style"]
    v_spec = get_visual_style_spec(v_style)
    b_proj = updated_meta["base_project"]
    inh_mode = updated_meta["inheritance_mode"]
    outputs_dir = pdir.parent

    story_blueprint: Optional[Dict[str, Any]] = None
    season2_context: Optional[Dict[str, Any]] = None

    if b_proj:
        if log_fn:
            log_fn(f"🔗 기준 프로젝트 '{b_proj}'에서 큰 틀 계승 로드 중 (모드: {inh_mode})...")
        story_blueprint = load_base_project_blueprint(outputs_dir, b_proj)
        if inh_mode == "season2":
            season2_context = load_season2_context(outputs_dir, b_proj)
        if story_blueprint:
            write_json(pdir / STORY_BLUEPRINT_FILE, story_blueprint)
    elif reference_url.strip() or reference_text.strip():
        story_blueprint = extract_story_blueprint(
            pdir,
            reference_url=reference_url,
            reference_text=reference_text,
            notes=notes,
            genre_preset=g_preset,
            llm_fn=llm_fn,
            log_fn=log_fn,
        )

    ref_ctx = fetch_reference_context(reference_url) if reference_url.strip() else {}
    combined_notes = notes.strip()
    if reference_text.strip():
        combined_notes = f"{combined_notes}\n\n[원고/참고 텍스트]\n{reference_text.strip()[:10000]}".strip()
    elif ref_ctx.get("transcript"):
        combined_notes = f"{combined_notes}\n\n[레퍼런스 자막 요약]\n{ref_ctx['transcript'][:3000]}".strip()

    if log_fn:
        log_fn(f"🎬 {ep_count}화 시리즈 3안 기획서 생성 중 (편당 {dur}초, 진입: {e_mode})...")

    prompt = render_template(
        "series_proposals.md",
        {
            "project_name": pdir.name,
            "episode_count": ep_count,
            "last_episode_id": episode_id_for(ep_count),
            "target_duration": dur,
            "entry_mode": e_mode,
            "genre_preset": g_preset,
            "visual_style": v_style,
            "visual_style_label": v_spec["label"],
            "visual_naming_directive": v_spec["naming_directive"],
            "visual_character_directive": v_spec["character_directive"],
            "visual_scene_directive": v_spec["scene_directive"],
            "reference_url": reference_url.strip() or "(none)",
            "notes": combined_notes or "(사용자 메모 없음)",
            "story_blueprint": story_blueprint,
            "inheritance_mode": inh_mode,
            "season2_context": season2_context,
            "refinement_feedback": "",
            "previous_proposals": "",
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    parsed = extract_json_object(raw)
    proposals = _normalize_proposals_payload(parsed)

    review = review_series_proposals(
        proposals,
        episode_count=ep_count,
        blueprint=story_blueprint,
        inheritance_mode=inh_mode,
    )

    payload: Dict[str, Any] = {
        "project": pdir.name,
        "episode_count": ep_count,
        "target_duration": dur,
        "entry_mode": e_mode,
        "genre_preset": g_preset,
        "base_project": b_proj,
        "inheritance_mode": inh_mode,
        "reference_url": reference_url.strip(),
        "notes": notes.strip(),
        "proposals": proposals,
        "review": review,
    }
    write_json(pdir / SERIES_PROPOSALS_FILE, payload)
    if log_fn:
        log_fn(f"✅ 시리즈 3안 생성 완료 — 검수 결과: {review['summary']}")
    return payload


def refine_series_proposals(
    project_dir: Union[str, Path],
    feedback: str,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Refine existing 3 series proposals with user feedback before Stop Gate A."""
    pdir = Path(project_dir)
    prop_path = pdir / SERIES_PROPOSALS_FILE
    if not prop_path.exists():
        raise FileNotFoundError(f"기존 시리즈 제안서가 없습니다: {prop_path}")
    prev = read_json(prop_path)
    meta = load_project_meta(pdir)
    ep_count = meta["episode_count"]
    dur = meta["target_duration"]
    inh_mode = meta["inheritance_mode"]

    bp_path = pdir / STORY_BLUEPRINT_FILE
    story_blueprint = read_json(bp_path) if bp_path.exists() else None
    season2_context = (
        load_season2_context(pdir.parent, meta["base_project"])
        if meta.get("base_project") and inh_mode == "season2"
        else None
    )

    if log_fn:
        log_fn("✏️ 사용자 피드백을 반영해 시리즈 3안 기획서 다듬는 중...")

    prompt = render_template(
        "series_proposals.md",
        {
            "project_name": pdir.name,
            "episode_count": ep_count,
            "last_episode_id": episode_id_for(ep_count),
            "target_duration": dur,
            "entry_mode": meta["entry_mode"],
            "genre_preset": meta["genre_preset"],
            "visual_style": meta.get("visual_style", "korean_realistic"),
            "visual_style_label": get_visual_style_spec(meta.get("visual_style")).get("label", ""),
            "visual_naming_directive": get_visual_style_spec(meta.get("visual_style")).get("naming_directive", ""),
            "visual_character_directive": get_visual_style_spec(meta.get("visual_style")).get("character_directive", ""),
            "visual_scene_directive": get_visual_style_spec(meta.get("visual_style")).get("scene_directive", ""),
            "reference_url": prev.get("reference_url") or "(none)",
            "notes": prev.get("notes") or "(none)",
            "story_blueprint": story_blueprint,
            "inheritance_mode": inh_mode,
            "season2_context": season2_context,
            "refinement_feedback": feedback.strip(),
            "previous_proposals": prev.get("proposals") or [],
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    parsed = extract_json_object(raw)
    proposals = _normalize_proposals_payload(parsed)
    review = review_series_proposals(
        proposals,
        episode_count=ep_count,
        blueprint=story_blueprint,
        inheritance_mode=inh_mode,
    )

    payload = {
        **prev,
        "proposals": proposals,
        "review": review,
        "last_feedback": feedback.strip(),
    }
    write_json(prop_path, payload)
    if log_fn:
        log_fn(f"✅ 시리즈 3안 리파인 완료 — 검수 결과: {review['summary']}")
    return payload


def _normalize_series_bible_data(
    raw: Dict[str, Any],
    selected: Dict[str, Any],
    ep_count: int,
    target_duration: int,
) -> Dict[str, Any]:
    """Sanitize real LLM output so minor omitted fields satisfy series_bible.schema.json."""
    sb = dict(raw)
    sb["title"] = str(sb.get("title") or selected.get("title") or "Short Drama Series").strip()
    sb["logline"] = str(sb.get("logline") or selected.get("logline") or sb["title"]).strip()
    sb["tone"] = str(sb.get("tone") or selected.get("tone") or "Cinematic 9:16 vertical short drama series").strip()
    sb["genre_engine"] = str(sb.get("genre_engine") or selected.get("genre_engine") or "revenge_reversal").strip()
    sb["hook_type"] = str(sb.get("hook_type") or selected.get("hook_type") or "confrontation").strip()
    sb["episode_count"] = ep_count
    sb["target_duration"] = target_duration

    sel_eng = selected.get("series_engine") or {}
    eng = dict(sb.get("series_engine") or {})
    for k in ("premise_concept", "central_conflict", "debatable_theme", "central_question", "story_pattern", "ending_anchor"):
        eng[k] = str(eng.get(k) or sel_eng.get(k) or sb["logline"]).strip()
    sb["series_engine"] = eng

    sel_arc = selected.get("season_arc") or {}
    arc = dict(sb.get("season_arc") or {})
    for k in ("act1_setup", "act2_escalation", "midpoint_reversal", "act3_climax", "resolution"):
        arc[k] = str(arc.get(k) or sel_arc.get(k) or sb["logline"]).strip()
    sb["season_arc"] = arc

    def _slug(val: Any, fb: str) -> str:
        s = re.sub(r"[^a-z0-9_]+", "_", str(val or "").strip().lower()).strip("_")
        return s if s and re.match(r"^[a-z]", s) else fb

    norm_chars = []
    seen_c = set()
    for i, ch in enumerate(sb.get("characters") or []):
        if not isinstance(ch, dict):
            continue
        cid = _slug(ch.get("id") or ch.get("name"), f"char_{i+1}")
        while cid in seen_c:
            cid = f"{cid}_{i+1}"
        seen_c.add(cid)
        entry = dict(ch)
        entry["id"] = cid
        entry["name"] = str(entry.get("name") or cid).strip()
        entry["aliases"] = [str(a).strip() for a in (entry.get("aliases") or []) if str(a).strip()]
        entry["role"] = str(entry.get("role") or "주연").strip()
        entry["personality"] = str(entry.get("personality") or entry.get("surface_vs_crack") or "입체적 인물").strip()
        entry["appearance"] = str(entry.get("appearance") or "Photorealistic cinematic actor").strip()
        entry["voice"] = str(entry.get("voice") or entry.get("speech_style") or "또렷한 한국어 연기 톤").strip()
        entry["look"] = str(entry.get("look") or entry["appearance"]).strip()
        entry["observable"] = bool(entry.get("observable", True))
        if entry.get("landmine_ep") and not re.fullmatch(r"EP\d{3}", str(entry["landmine_ep"]).strip().upper()):
            entry.pop("landmine_ep", None)
        elif entry.get("landmine_ep"):
            entry["landmine_ep"] = str(entry["landmine_ep"]).strip().upper()
        if "appears_in" in entry:
            entry["appears_in"] = [
                str(e).strip().upper() for e in (entry.get("appears_in") or [])
                if re.fullmatch(r"EP\d{3}", str(e).strip().upper())
            ]
        norm_chars.append(entry)
    sb["characters"] = norm_chars

    norm_scenes = []
    seen_s = set()
    for i, sc in enumerate(sb.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        sid = _slug(sc.get("id") or sc.get("name"), f"scene_{i+1}")
        while sid in seen_s:
            sid = f"{sid}_{i+1}"
        seen_s.add(sid)
        entry = dict(sc)
        entry["id"] = sid
        entry["name"] = str(entry.get("name") or sid).strip()
        entry["description"] = str(entry.get("description") or entry.get("summary") or f"Cinematic location: {entry['name']}").strip()
        s_raw = str(entry.get("setting") or "interior").lower()
        entry["setting"] = "exterior" if ("ext" in s_raw or "out" in s_raw) else "interior"
        if "time" in entry:
            tv = str(entry["time"]).strip().capitalize()
            if tv in ("Day", "Night"):
                entry["time"] = tv
            else:
                entry.pop("time", None)
        if "appears_in" in entry:
            entry["appears_in"] = [
                str(e).strip().upper() for e in (entry.get("appears_in") or [])
                if re.fullmatch(r"EP\d{3}", str(e).strip().upper())
            ]
        norm_scenes.append(entry)
    sb["scenes"] = norm_scenes

    norm_props = []
    seen_p = set()
    for i, pr in enumerate(sb.get("props") or []):
        if not isinstance(pr, dict):
            continue
        pid = _slug(pr.get("id") or pr.get("name"), f"prop_{i+1}")
        while pid in seen_p:
            pid = f"{pid}_{i+1}"
        seen_p.add(pid)
        entry = dict(pr)
        entry["id"] = pid
        entry["name"] = str(entry.get("name") or pid).strip()
        entry["description"] = str(entry.get("description") or entry.get("symbolic_meaning") or entry["name"]).strip()
        if "appears_in" in entry:
            entry["appears_in"] = [
                str(e).strip().upper() for e in (entry.get("appears_in") or [])
                if re.fullmatch(r"EP\d{3}", str(e).strip().upper())
            ]
        norm_props.append(entry)
    sb["props"] = norm_props

    norm_threads = []
    for i, th in enumerate(sb.get("plot_threads") or []):
        if not isinstance(th, dict):
            continue
        entry = dict(th)
        tid = str(entry.get("id") or f"T{i+1:02d}").strip().upper()
        if not re.fullmatch(r"T\d{2,3}", tid):
            tid = f"T{i+1:02d}"
        entry["id"] = tid
        entry["title"] = str(entry.get("title") or f"떡밥 {tid}").strip()
        entry["description"] = str(entry.get("description") or entry.get("debt_note") or entry["title"]).strip()
        pe = str(entry.get("planted_ep") or "EP001").strip().upper()
        p_idx = episode_index_of(pe) if re.fullmatch(r"EP\d{3}", pe) else 1
        p_idx = max(1, min(ep_count - 1, p_idx)) if ep_count >= 2 else 1
        entry["planted_ep"] = episode_id_for(p_idx)

        pay = str(entry.get("payoff_ep") or episode_id_for(ep_count)).strip().upper()
        pay_idx = episode_index_of(pay) if re.fullmatch(r"EP\d{3}", pay) else ep_count
        pay_idx = max(p_idx + 1, min(ep_count, pay_idx)) if ep_count >= 2 else 1
        entry["payoff_ep"] = episode_id_for(pay_idx)

        raw_esc = [
            episode_index_of(str(e).strip().upper())
            for e in (entry.get("escalated_eps") or [])
            if re.fullmatch(r"EP\d{3}", str(e).strip().upper())
        ]
        valid_esc = sorted({idx for idx in raw_esc if p_idx < idx < pay_idx})
        if raw_esc and not valid_esc and (pay_idx - p_idx) >= 2:
            valid_esc = [(p_idx + pay_idx) // 2]
        entry["escalated_eps"] = [episode_id_for(idx) for idx in valid_esc]
        norm_threads.append(entry)
    sb["plot_threads"] = norm_threads

    norm_outlines = []
    sel_plan = selected.get("episode_plan") or []
    char_ids = [c["id"] for c in norm_chars]
    scene_ids = [s["id"] for s in norm_scenes]
    for i, o in enumerate(sb.get("episode_outlines") or []):
        if not isinstance(o, dict):
            continue
        fb = sel_plan[i] if i < len(sel_plan) and isinstance(sel_plan[i], dict) else {}
        ep_id = episode_id_for(i + 1)
        entry = dict(o)
        entry["episode_id"] = ep_id
        entry["title"] = str(entry.get("title") or fb.get("title") or f"{i+1}화").strip()
        entry["summary"] = str(entry.get("summary") or fb.get("summary") or entry["title"]).strip()
        entry["opening_hook"] = str(entry.get("opening_hook") or f"{ep_id} 0~3초 직결 훅").strip()
        entry["goal"] = str(entry.get("goal") or entry["title"]).strip()
        entry["conflict"] = str(entry.get("conflict") or entry["summary"]).strip()
        entry["turn"] = str(entry.get("turn") or fb.get("fun_twist_beat") or "결정적 반전").strip()
        entry["phase_result"] = str(entry.get("phase_result") or fb.get("phase_result") or "단계 결과 낙정").strip()
        entry["cliffhanger"] = str(entry.get("cliffhanger") or fb.get("cliffhanger") or "충격 반전 절단").strip()
        ct = str(entry.get("cliffhanger_type") or fb.get("cliffhanger_type") or ("Finale" if i + 1 == ep_count else "Hard")).strip().capitalize()
        entry["cliffhanger_type"] = ct if ct in ("Hard", "Soft", "Finale") else ("Finale" if i + 1 == ep_count else "Hard")
        it = str(entry.get("information_tool") or "surprise").strip().lower()
        entry["information_tool"] = it if it in ("dramatic_irony", "surprise", "mystery", "suspense") else "surprise"
        try:
            ei = float(entry.get("emotional_intensity", fb.get("emotional_intensity", 8)))
        except (TypeError, ValueError):
            ei = 8.0
        entry["emotional_intensity"] = max(1.0, min(10.0, ei))
        entry["realism_anchor"] = str(entry.get("realism_anchor") or "핵심 증거 소품").strip()
        entry["handoff_state"] = str(entry.get("handoff_state") or f"{ep_id} 종료 직후 긴장 대치 상태").strip()
        entry["characters"] = [str(c).strip() for c in (entry.get("characters") or char_ids[:2]) if str(c).strip()]
        entry["locations"] = [str(l).strip() for l in (entry.get("locations") or scene_ids[:1]) if str(l).strip()]
        norm_outlines.append(entry)
    sb["episode_outlines"] = norm_outlines
    return sb


def confirm_series_proposal(
    project_dir: Union[str, Path],
    proposal_index: int = 0,
    feedback: str = "",
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Stop Gate A: Compile the selected proposal into Series Bible, Ledger, Blueprint & bible.json."""
    pdir = ensure_dir(project_dir)
    prop_path = pdir / SERIES_PROPOSALS_FILE
    if not prop_path.exists():
        raise FileNotFoundError(f"시리즈 제안서 파일이 없습니다: {prop_path}")
    prop_data = read_json(prop_path)
    proposals = prop_data.get("proposals") or []
    if not (0 <= proposal_index < len(proposals)):
        raise IndexError(f"유효하지 않은 proposal_index={proposal_index} (총 {len(proposals)}안)")

    selected = proposals[proposal_index]
    meta = load_project_meta(pdir)
    chosen_style = str(selected.get("visual_style") or "").strip().lower()
    if chosen_style in ("korean_realistic", "western_rofan", "chinese_glam"):
        meta = save_project_meta(pdir, {"visual_style": chosen_style})
    ep_count = meta["episode_count"]
    dur = meta["target_duration"]

    if log_fn:
        log_fn(f"📘 선택안 '{selected.get('title')}' (비주얼 유형: {meta.get('visual_style')}) → Series Bible & Plot Thread Matrix 컴파일 중...")

    v_spec = get_visual_style_spec(meta.get("visual_style"), for_rendering=True)
    prompt = render_template(
        "series_bible.md",
        {
            "project_name": pdir.name,
            "episode_count": ep_count,
            "last_episode_id": episode_id_for(ep_count),
            "target_duration": dur,
            "visual_style": v_spec["id"],
            "visual_style_label": v_spec["label"],
            "visual_character_directive": v_spec["character_directive"],
            "visual_scene_directive": v_spec["scene_directive"],
            "visual_lighting_directive": v_spec["lighting_directive"],
            "selected_proposal": selected,
            "feedback": feedback.strip(),
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    parsed = extract_json_object(raw)

    raw_bible = parsed.get("series_bible") if isinstance(parsed.get("series_bible"), dict) else parsed
    series_bible = _normalize_series_bible_data(raw_bible, selected, ep_count=ep_count, target_duration=dur)

    ok, err = validate_json(series_bible, "series_bible.schema.json")
    if not ok:
        raise ValueError(f"Series Bible 스키마 검증 실패: {err}")

    write_json(pdir / SERIES_BIBLE_FILE, series_bible)

    # Initialize Continuity Ledger with immutable INIT snapshot
    ledger = init_continuity_ledger(series_bible, parsed.get("initial_ledger"))
    save_continuity_ledger(pdir, ledger)

    # Sync shared assets & episodes to production bible.json (100% compatible with Stages 2–6)
    production_bible = sync_series_bible_to_production_bible(pdir, series_bible)

    # Always ensure this project has a Story Blueprint so Project 2 can inherit its structure!
    bp_path = pdir / STORY_BLUEPRINT_FILE
    if not bp_path.exists():
        derived_bp = derive_blueprint_from_series_bible(series_bible, source_project=pdir.name)
        write_json(bp_path, derived_bp)

    thread_audit = audit_plot_threads(series_bible)
    if log_fn:
        log_fn(
            f"✅ Series Bible & Continuity Ledger 확정 완료 "
            f"(떡밥 {thread_audit['thread_count']}개, 감사 통과={thread_audit['passed']})"
        )

    return {
        "series_bible": series_bible,
        "continuity_ledger": ledger,
        "production_bible": production_bible,
        "thread_audit": thread_audit,
    }


def _strip_fountain_fences(text: str) -> str:
    cleaned = (text or "").strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\n(.*)\n```$", cleaned, flags=re.DOTALL)
    if m:
        cleaned = m.group(1).strip()
    return cleaned + ("\n" if cleaned else "")


def _dialogue_char_budget(target_duration: int) -> tuple[int, int]:
    # Korean short-drama speaking pace (~3.2 - 4.8 chars/sec, scaled strictly to target_duration)
    low = max(60, int(target_duration * 3.2))
    high = max(low + 35, int(target_duration * 4.8))
    return low, high


def _dialogue_turn_budget(target_duration: int) -> tuple[int, int]:
    # Proportional dialogue turn count (~1 turn per 4-6s) so 30s scripts stay ~5-8 turns instead of bloated 14-20 turns
    t_min = max(4, int(round(target_duration / 5.5)))
    t_max = max(t_min + 2, int(round(target_duration / 3.8)))
    return t_min, t_max


def _scene_count_hint(target_duration: int) -> str:
    if target_duration <= 40:
        return "1~2개"
    if target_duration <= 65:
        return "2~3개"
    return "2~4개"


def _run_llm_local_review(
    episode_id: str,
    screenplay: str,
    handoff_packet: Dict[str, Any],
    deterministic_report: Dict[str, Any],
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    prompt = render_template(
        "series_review.md",
        {
            "review_mode": "local",
            "review_payload": {
                "episode_id": episode_id,
                "outline": handoff_packet.get("current_outline"),
                "previous_cliffhanger": handoff_packet.get("previous_cliffhanger"),
                "previous_ending": handoff_packet.get("previous_ending"),
                "continuity_ledger_before": handoff_packet.get("continuity_ledger"),
                "deterministic_checks": deterministic_report,
                "screenplay": screenplay,
            },
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    return extract_json_object(raw)


def draft_episode(
    project_dir: Union[str, Path],
    episode_id: str,
    feedback: str = "",
    auto_review: bool = True,
    auto_rewrite_below: float = DEFAULT_MIN_SCORE,
    max_rewrites: int = 2,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Draft (or rewrite) a single episode using HandoffPacket + Local Review + Ledger checkpoint."""
    pdir = Path(project_dir)
    ep_id = episode_id.strip().upper()
    series_bible = read_json(pdir / SERIES_BIBLE_FILE)
    ledger = load_continuity_ledger(pdir)

    handoff = build_handoff_packet(pdir, ep_id, series_bible=series_bible, ledger=ledger)
    ep_dir = ensure_dir(pdir / "episodes" / ep_id)
    write_json(ep_dir / "handoff_packet.json", handoff)

    target_duration = int(series_bible.get("target_duration") or 75)
    ep_count = int(series_bible.get("episode_count") or len(series_bible.get("episode_outlines") or []))
    d_min, d_max = _dialogue_char_budget(target_duration)
    t_min, t_max = _dialogue_turn_budget(target_duration)
    scene_hint = _scene_count_hint(target_duration)

    existing_sp_path = resolve_episode_screenplay_path(pdir, ep_id)
    existing_draft = existing_sp_path.read_text(encoding="utf-8", errors="ignore") if existing_sp_path else ""

    def _call_draft(rewrite_instructions: Optional[Dict[str, Any]] = None, prev_draft: str = "") -> Dict[str, Any]:
        prompt = render_template(
            "series_episode_script.md",
            {
                "episode_id": ep_id,
                "episode_count": ep_count,
                "target_duration": target_duration,
                "dialogue_char_min": d_min,
                "dialogue_char_max": d_max,
                "turn_min": t_min,
                "turn_max": t_max,
                "scene_hint": scene_hint,
                "handoff_packet": handoff,
                "rewrite_instructions": rewrite_instructions or "",
                "previous_draft": prev_draft,
            },
        )
        raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
        return extract_json_object(raw)

    if log_fn:
        log_fn(f"✍️ {ep_id} 대본 집필 중 (직전 화 연결 & 연속성 장부 주입)...")

    initial_rewrite = (
        {"user_feedback": feedback.strip(), "protected_highlights": []}
        if feedback.strip()
        else None
    )
    draft_result = _call_draft(rewrite_instructions=initial_rewrite, prev_draft=existing_draft if initial_rewrite else "")
    screenplay = _strip_fountain_fences(str(draft_result.get("screenplay") or ""))

    ledger_before = get_ledger_state_before(ledger, ep_id)
    det_report = review_episode_script_deterministic(
        screenplay,
        outline=handoff["current_outline"],
        ledger_before=ledger_before,
        characters_meta=series_bible.get("characters") or [],
        target_duration=target_duration,
    )

    if auto_review:
        if log_fn:
            log_fn(f"🔍 {ep_id} 독립 Local Review (훅·재미·클리프행어·연결성 4항목 채점) 중...")
        llm_rev = _run_llm_local_review(ep_id, screenplay, handoff, det_report, llm_fn=llm_fn, log_fn=log_fn)
        review_report = merge_local_review(det_report, llm_rev, min_score=auto_rewrite_below)
    else:
        review_report = merge_local_review(det_report, None, min_score=auto_rewrite_below)

    # Targeted auto-rewrite if below threshold or blocker found (protecting highlights!)
    rewrite_attempts = 0
    best_draft_result = draft_result
    best_screenplay = screenplay
    best_review = review_report

    while auto_review and best_review.get("needs_rewrite") and rewrite_attempts < max_rewrites:
        rewrite_attempts += 1
        if log_fn:
            log_fn(
                f"🔁 {ep_id} 기준 미달({best_review['overall_score']}점, {best_review['below_threshold_axes']}) "
                f"→ 하이라이트 보호 타겟 리라이팅 #{rewrite_attempts}..."
            )
        protected = list(
            dict.fromkeys(
                (best_draft_result.get("protected_highlights") or [])
                + (best_review.get("protected_highlights") or [])
            )
        )
        rewrite_payload = {
            "attempt": rewrite_attempts,
            "below_threshold_axes": best_review.get("below_threshold_axes", []),
            "knowledge_leaks": best_review.get("knowledge_leaks", []),
            "issues": best_review.get("issues", []),
            "protected_highlights": protected,
        }
        cand_result = _call_draft(rewrite_instructions=rewrite_payload, prev_draft=best_screenplay)
        cand_sp = _strip_fountain_fences(str(cand_result.get("screenplay") or ""))
        cand_det = review_episode_script_deterministic(
            cand_sp,
            outline=handoff["current_outline"],
            ledger_before=ledger_before,
            characters_meta=series_bible.get("characters") or [],
            target_duration=target_duration,
        )
        cand_llm_rev = _run_llm_local_review(ep_id, cand_sp, handoff, cand_det, llm_fn=llm_fn, log_fn=log_fn)
        cand_review = merge_local_review(cand_det, cand_llm_rev, min_score=auto_rewrite_below)

        # Keep improved draft (fewer blockers or higher overall score)
        prev_blockers = sum(1 for i in best_review["issues"] if i.get("severity") == "blocker")
        cand_blockers = sum(1 for i in cand_review["issues"] if i.get("severity") == "blocker")
        if cand_blockers < prev_blockers or (
            cand_blockers == prev_blockers and cand_review["overall_score"] >= best_review["overall_score"]
        ):
            best_draft_result = cand_result
            best_screenplay = cand_sp
            best_review = cand_review

    # Checkpoint save: screenplay + episode_review + updated ContinuityLedger
    sp_path = ep_dir / "screenplay.fountain"
    sp_path.write_text(best_screenplay, encoding="utf-8")
    best_review["rewrite_attempts"] = rewrite_attempts
    write_json(ep_dir / "episode_review.json", best_review)

    updated_ledger = apply_ledger_delta(
        ledger,
        episode_id=ep_id,
        delta=best_draft_result.get("updated_ledger_delta"),
        change_summary=str(best_draft_result.get("episode_change_summary") or ""),
        ending_beat_snapshot=str(best_draft_result.get("ending_beat_snapshot") or ""),
    )
    save_continuity_ledger(pdir, updated_ledger)

    if log_fn:
        log_fn(
            f"✅ {ep_id} 저장 완료 — 점수 {best_review['overall_score']}/10 "
            f"(판정: {best_review['verdict']}, 리라이팅 {rewrite_attempts}회)"
        )

    return {
        "episode_id": ep_id,
        "screenplay_path": str(sp_path),
        "screenplay": best_screenplay,
        "review": best_review,
        "continuity_ledger": updated_ledger,
        "change_summary": str(best_draft_result.get("episode_change_summary") or ""),
        "ending_beat_snapshot": str(best_draft_result.get("ending_beat_snapshot") or ""),
    }


def draft_episodes_batch(
    project_dir: Union[str, Path],
    start_ep: str = "EP001",
    end_ep: Optional[str] = None,
    auto_review: bool = True,
    auto_rewrite_below: float = DEFAULT_MIN_SCORE,
    max_rewrites: int = 2,
    on_checkpoint: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Draft a range of episodes sequentially, checkpointing after every episode."""
    pdir = Path(project_dir)
    series_bible = read_json(pdir / SERIES_BIBLE_FILE)
    ep_count = int(series_bible.get("episode_count") or len(series_bible.get("episode_outlines") or []))
    s_idx = episode_index_of(start_ep)
    e_idx = episode_index_of(end_ep) if end_ep else ep_count
    if s_idx > e_idx or s_idx < 1 or e_idx > ep_count:
        raise ValueError(f"유효하지 않은 에피소드 범위: {start_ep} ~ {end_ep or episode_id_for(ep_count)}")

    results: List[Dict[str, Any]] = []
    for idx in range(s_idx, e_idx + 1):
        ep_id = episode_id_for(idx)
        res = draft_episode(
            pdir,
            episode_id=ep_id,
            auto_review=auto_review,
            auto_rewrite_below=auto_rewrite_below,
            max_rewrites=max_rewrites,
            llm_fn=llm_fn,
            log_fn=log_fn,
        )
        results.append(res)
        if on_checkpoint:
            on_checkpoint(ep_id, res)

    return {
        "project": pdir.name,
        "range": [episode_id_for(s_idx), episode_id_for(e_idx)],
        "completed_count": len(results),
        "episodes": [
            {
                "episode_id": r["episode_id"],
                "overall_score": r["review"]["overall_score"],
                "verdict": r["review"]["verdict"],
            }
            for r in results
        ],
    }


def run_global_boundary_review(
    project_dir: Union[str, Path],
    auto_rewrite_affected: bool = False,
    llm_fn: Optional[Callable[[str], str]] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Audit all EP N <-> EP N+1 boundaries and Plot Thread payoffs across the entire series."""
    pdir = Path(project_dir)
    series_bible = read_json(pdir / SERIES_BIBLE_FILE)
    ledger = load_continuity_ledger(pdir)
    ep_count = int(series_bible.get("episode_count") or len(series_bible.get("episode_outlines") or []))

    drafted: List[Dict[str, Any]] = []
    for idx in range(1, ep_count + 1):
        ep_id = episode_id_for(idx)
        sp_path = resolve_episode_screenplay_path(pdir, ep_id)
        if not sp_path or not sp_path.exists():
            continue
        text = sp_path.read_text(encoding="utf-8", errors="ignore").strip()
        drafted.append({
            "episode_id": ep_id,
            "opening_excerpt": text[:700],
            "ending_excerpt": extract_ending_excerpt(text, max_chars=700),
            "change_summary": (ledger.get("episode_snapshots") or {}).get(ep_id, {}).get("change_summary", ""),
        })

    if not drafted:
        raise ValueError("Global Review를 실행할 집필된 에피소드 대본이 없습니다.")

    if log_fn:
        log_fn(f"🌐 Global Boundary Review 실행 중 (집필 완료 {len(drafted)}화 경계면 + 떡밥 원장 감사)...")

    thread_audit = audit_plot_threads(series_bible)
    prompt = render_template(
        "series_review.md",
        {
            "review_mode": "global",
            "review_payload": {
                "series_title": series_bible.get("title"),
                "series_engine": series_bible.get("series_engine"),
                "plot_threads": series_bible.get("plot_threads"),
                "deterministic_thread_audit": thread_audit,
                "continuity_ledger_latest": {
                    "latest_episode": ledger.get("latest_episode"),
                    "plot_threads": ledger.get("plot_threads"),
                    "open_debts": ledger.get("open_debts"),
                },
                "drafted_episodes": drafted,
            },
        },
    )
    raw = _invoke_llm(prompt, llm_fn=llm_fn, log_fn=log_fn)
    report = extract_json_object(raw)
    report["deterministic_thread_audit"] = thread_audit
    report["drafted_episode_ids"] = [d["episode_id"] for d in drafted]
    write_json(pdir / GLOBAL_REVIEW_FILE, report)

    rewritten: List[str] = []
    if auto_rewrite_affected:
        affected = [
            str(e).strip().upper()
            for e in (report.get("affected_episodes") or [])
            if re.fullmatch(r"EP\d{3}", str(e).strip().upper())
        ]
        # Build per-episode fix instructions from global boundary checks & issues
        for ep_id in sorted(set(affected), key=episode_index_of):
            ep_fixes: List[str] = []
            for bc in report.get("boundary_checks") or []:
                if bc.get("from_ep") == ep_id or bc.get("to_ep") == ep_id:
                    if str(bc.get("fix_instruction") or "").strip():
                        ep_fixes.append(f"[{bc.get('from_ep')}->{bc.get('to_ep')}] {bc['fix_instruction']}")
            for iss in report.get("issues") or []:
                if ep_id in (iss.get("episode_ids") or []) and str(iss.get("fix_instruction") or "").strip():
                    ep_fixes.append(f"[{iss.get('code', 'GLOBAL')}] {iss['fix_instruction']}")
            if ep_fixes:
                draft_episode(
                    pdir,
                    episode_id=ep_id,
                    feedback="\n".join(ep_fixes),
                    auto_review=True,
                    max_rewrites=0,
                    llm_fn=llm_fn,
                    log_fn=log_fn,
                )
                rewritten.append(ep_id)

    report["auto_rewritten_episodes"] = rewritten
    write_json(pdir / GLOBAL_REVIEW_FILE, report)
    if log_fn:
        log_fn(
            f"✅ Global Boundary Review 완료 — 판정: {report.get('verdict')} "
            f"(연결성 점수: {report.get('overall_cohesion_score')}, 타겟 리라이팅: {rewritten})"
        )
    return report

