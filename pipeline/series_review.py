"""Deterministic & hybrid quality auditors for Series proposals, Plot Threads, and Episodes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from pipeline.common import read_json
from pipeline.project_meta import (
    GLOBAL_REVIEW_FILE,
    SERIES_BIBLE_FILE,
    episode_id_for,
    episode_index_of,
    load_project_meta,
)

DEFAULT_MIN_SCORE = 7.0
LAZY_RECAP_PATTERNS = (
    r"지난\s*이야기",
    r"지난\s*화에서",
    r"앞선\s*화에서",
    r"previously\s+on",
)


def review_series_proposals(
    proposals: List[Dict[str, Any]],
    episode_count: int,
    blueprint: Optional[Dict[str, Any]] = None,
    inheritance_mode: str = "blueprint",
) -> Dict[str, Any]:
    """Validate 3-option series proposals for structural diversity, completeness, and anti-clone."""
    issues: List[Dict[str, Any]] = []
    if not isinstance(proposals, list) or len(proposals) != 3:
        issues.append({
            "severity": "blocker",
            "code": "PROP-COUNT",
            "message": f"시리즈 기획안은 정확히 3안이어야 합니다 (현재 {len(proposals) if isinstance(proposals, list) else 0}안).",
        })
        return {"passed": False, "issues": issues, "summary": "제안안 개수 미달"}

    genre_engines: List[str] = []
    hook_types: List[str] = []
    forbidden_terms: List[str] = []
    if blueprint and inheritance_mode == "blueprint":
        forbidden_terms = [
            str(t).strip()
            for t in (blueprint.get("anti_clone_forbidden_terms") or [])
            if len(str(t).strip()) >= 2
        ]

    for idx, prop in enumerate(proposals):
        label = f"안 {idx + 1} ({prop.get('title', '제목 없음')})"
        ge = str(prop.get("genre_engine") or "").strip().lower()
        ht = str(prop.get("hook_type") or "").strip().lower()
        if ge:
            genre_engines.append(ge)
        else:
            issues.append({"severity": "major", "code": f"PROP-{idx+1}-GENRE", "message": f"{label}: genre_engine 누락"})
        if ht:
            hook_types.append(ht)
        else:
            issues.append({"severity": "major", "code": f"PROP-{idx+1}-HOOKTYPE", "message": f"{label}: hook_type 누락"})

        engine = prop.get("series_engine") or {}
        theme = str(engine.get("debatable_theme") or "").strip()
        if not theme or len(theme.split()) < 2:
            issues.append({
                "severity": "minor",
                "code": f"PROP-{idx+1}-THEME",
                "message": f"{label}: debatable_theme은 한 단어가 아닌 대립 명제 문장이어야 합니다.",
            })
        if not str(engine.get("ending_anchor") or "").strip():
            issues.append({
                "severity": "major",
                "code": f"PROP-{idx+1}-ENDING",
                "message": f"{label}: 최종 결말 앵커(ending_anchor)가 비어 있습니다.",
            })

        fun = prop.get("fun_and_hooks") or {}
        if not str(fun.get("cold_open_0_3s") or "").strip():
            issues.append({
                "severity": "major",
                "code": f"PROP-{idx+1}-COLDOPEN",
                "message": f"{label}: 1화 0~3초 Cold Open 훅이 비어 있습니다.",
            })

        ep_plan = prop.get("episode_plan") or []
        if len(ep_plan) != episode_count:
            issues.append({
                "severity": "blocker",
                "code": f"PROP-{idx+1}-EPCOUNT",
                "message": f"{label}: 화별 구성표 개수 불일치 (기대 {episode_count}화, 실제 {len(ep_plan)}화).",
            })
        else:
            for e_idx, ep in enumerate(ep_plan):
                expected_id = episode_id_for(e_idx + 1)
                if e_idx < episode_count - 1 and not str(ep.get("cliffhanger") or "").strip():
                    issues.append({
                        "severity": "major",
                        "code": f"PROP-{idx+1}-{expected_id}-CLIFF",
                        "message": f"{label} {expected_id}: 다음 화 유도 클리프행어가 비어 있습니다.",
                    })
                if not str(ep.get("phase_result") or "").strip():
                    issues.append({
                        "severity": "minor",
                        "code": f"PROP-{idx+1}-{expected_id}-RESULT",
                        "message": f"{label} {expected_id}: 클리프행어 전 단계 결과(phase_result)가 비어 있습니다.",
                    })

        # Anti-clone check against base project's Story Blueprint
        if forbidden_terms:
            prop_blob = json.dumps(prop, ensure_ascii=False)
            cloned = [term for term in forbidden_terms if term in prop_blob]
            if cloned:
                issues.append({
                    "severity": "blocker",
                    "code": f"PROP-{idx+1}-ANTICLONE",
                    "message": f"{label}: 기준 프로젝트의 금지 고유명사/소재가 복제됨: {', '.join(cloned[:5])}",
                })

    if len(genre_engines) == 3 and len(set(genre_engines)) < 3:
        issues.append({
            "severity": "major",
            "code": "PROP-DUP-GENRE",
            "message": f"3안의 장르 엔진이 중복됩니다: {genre_engines}",
        })
    if len(hook_types) == 3 and len(set(hook_types)) < 3:
        issues.append({
            "severity": "major",
            "code": "PROP-DUP-HOOK",
            "message": f"3안의 오프닝 훅 타입이 중복됩니다: {hook_types}",
        })

    blockers = [i for i in issues if i["severity"] == "blocker"]
    majors = [i for i in issues if i["severity"] == "major"]
    passed = not blockers and not majors
    return {
        "passed": passed,
        "blocker_count": len(blockers),
        "major_count": len(majors),
        "issues": issues,
        "summary": "3안 구조·다양성·클리프행어·Anti-Clone 검수 통과" if passed else f"수정 필요 (blocker {len(blockers)}, major {len(majors)})",
    }


def audit_plot_threads(series_bible: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically audit Plot Thread Matrix and Episode Outline continuity."""
    issues: List[Dict[str, Any]] = []
    ep_count = int(series_bible.get("episode_count") or len(series_bible.get("episode_outlines") or []))
    outlines = series_bible.get("episode_outlines") or []
    threads = series_bible.get("plot_threads") or []

    if len(outlines) != ep_count:
        issues.append({
            "severity": "blocker",
            "code": "BIBLE-EPCOUNT",
            "message": f"episode_count({ep_count})와 episode_outlines 개수({len(outlines)})가 다릅니다.",
        })

    if not threads:
        issues.append({
            "severity": "major",
            "code": "THREAD-EMPTY",
            "message": "장기 서사를 묶는 Plot Thread(떡밥 원장)가 1개도 등록되지 않았습니다.",
        })

    thread_ids = set()
    for th in threads:
        if not isinstance(th, dict):
            continue
        tid = str(th.get("id") or "").strip()
        thread_ids.add(tid)
        try:
            p_idx = episode_index_of(th.get("planted_ep", ""))
            pay_idx = episode_index_of(th.get("payoff_ep", ""))
        except ValueError as exc:
            issues.append({"severity": "blocker", "code": f"THREAD-{tid}-ID", "message": str(exc)})
            continue

        if p_idx < 1 or p_idx > ep_count:
            issues.append({
                "severity": "blocker",
                "code": f"THREAD-{tid}-PLANT-RANGE",
                "message": f"떡밥 {tid}({th.get('title')}): 투하 화({th.get('planted_ep')})가 시즌 범위를 벗어납니다.",
            })
        if pay_idx < 1 or pay_idx > ep_count:
            issues.append({
                "severity": "blocker",
                "code": f"THREAD-{tid}-PAYOFF-RANGE",
                "message": f"떡밥 {tid}({th.get('title')}): 회수 화({th.get('payoff_ep')})가 시즌 범위를 벗어납니다.",
            })
        if pay_idx <= p_idx:
            issues.append({
                "severity": "blocker",
                "code": f"THREAD-{tid}-ORDER",
                "message": f"떡밥 {tid}({th.get('title')}): 회수 화({th.get('payoff_ep')})가 투하 화({th.get('planted_ep')})보다 앞서거나 같습니다.",
            })

        esc_indices: List[int] = []
        for esc in th.get("escalated_eps") or []:
            try:
                e_i = episode_index_of(esc)
                esc_indices.append(e_i)
                if not (p_idx < e_i < pay_idx):
                    issues.append({
                        "severity": "major",
                        "code": f"THREAD-{tid}-ESC-ORDER",
                        "message": f"떡밥 {tid}: 격화 화({esc})가 투하({th.get('planted_ep')})와 회수({th.get('payoff_ep')}) 사이에 있지 않습니다.",
                    })
            except ValueError:
                issues.append({"severity": "major", "code": f"THREAD-{tid}-ESC-ID", "message": f"잘못된 격화 화 ID: {esc}"})

        # Warn if a long-running thread sleeps for >= 5 episodes without escalation
        checkpoints = sorted([p_idx, *esc_indices, pay_idx])
        for a, b in zip(checkpoints, checkpoints[1:]):
            if b - a >= 5:
                issues.append({
                    "severity": "minor",
                    "code": f"THREAD-{tid}-GAP",
                    "message": f"떡밥 {tid}: {episode_id_for(a)}~{episode_id_for(b)} 사이 {b - a}화 동안 방치됩니다. 중간 격화 비트를 권장합니다.",
                })

    # Verify outline numbering, cliffhangers, and opening hooks
    for idx, outline in enumerate(outlines):
        expected_id = episode_id_for(idx + 1)
        ep_id = str(outline.get("episode_id") or "").strip().upper()
        if ep_id != expected_id:
            issues.append({
                "severity": "blocker",
                "code": f"OUTLINE-{expected_id}-SEQ",
                "message": f"아웃라인 순서 오류: 기대 {expected_id}, 실제 {ep_id}",
            })
        if idx > 0 and not str(outline.get("opening_hook") or "").strip():
            issues.append({
                "severity": "major",
                "code": f"OUTLINE-{expected_id}-OPEN",
                "message": f"{expected_id}: 직전 화 클리프행어를 받아치는 opening_hook이 비어 있습니다.",
            })
        if idx < len(outlines) - 1 and not str(outline.get("cliffhanger") or "").strip():
            issues.append({
                "severity": "major",
                "code": f"OUTLINE-{expected_id}-CLIFF",
                "message": f"{expected_id}: 엔딩 클리프행어가 비어 있습니다.",
            })

    blockers = [i for i in issues if i["severity"] == "blocker"]
    majors = [i for i in issues if i["severity"] == "major"]
    return {
        "passed": not blockers and not majors,
        "thread_count": len(threads),
        "blocker_count": len(blockers),
        "major_count": len(majors),
        "issues": issues,
    }


def _extract_fountain_dialogue_blocks(screenplay: str) -> List[Dict[str, str]]:
    """Parse lightweight speaker -> dialogue pairs from a Fountain screenplay."""
    lines = (screenplay or "").splitlines()
    blocks: List[Dict[str, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        is_scene_heading = bool(re.match(r"^(INT\.|EXT\.|INT/EXT\.|EST\.|#)", line, flags=re.IGNORECASE))
        is_cue = (
            bool(line)
            and not is_scene_heading
            and not line.startswith(("[", "(", ">", "/*"))
            and len(line) <= 28
            and not re.search(r"[.!?。]$", line)
            and i + 1 < len(lines)
            and bool(lines[i + 1].strip())
            and not re.match(r"^(INT\.|EXT\.)", lines[i + 1].strip(), flags=re.IGNORECASE)
        )
        if is_cue:
            speaker = re.sub(r"\s*\([^)]*\)\s*", "", line).strip()
            dialog_lines: List[str] = []
            j = i + 1
            while j < len(lines) and lines[j].strip():
                dl = lines[j].strip()
                if not (dl.startswith("(") and dl.endswith(")")):
                    dialog_lines.append(dl)
                j += 1
            if dialog_lines:
                blocks.append({"speaker": speaker, "text": " ".join(dialog_lines)})
            i = j
        else:
            i += 1
    return blocks


def review_episode_script_deterministic(
    screenplay: str,
    outline: Dict[str, Any],
    ledger_before: Dict[str, Any],
    characters_meta: Optional[List[Dict[str, Any]]] = None,
    target_duration: int = 75,
) -> Dict[str, Any]:
    """Run deterministic structural, pacing, lazy-recap, and heuristic Knowledge Leak checks."""
    issues: List[Dict[str, Any]] = []
    ep_id = str(outline.get("episode_id") or "EP001").upper()
    ep_idx = episode_index_of(ep_id)
    text = (screenplay or "").strip()

    if not text:
        issues.append({"severity": "blocker", "code": f"DET-{ep_id}-EMPTY", "message": "대본 본문이 비어 있습니다."})
        return {"issues": issues, "dialogue_chars": 0, "estimated_speech_seconds": 0.0, "knowledge_leaks": []}

    # 1. Scene heading check
    if not re.search(r"^(INT\.|EXT\.|INT/EXT\.)", text, flags=re.IGNORECASE | re.MULTILINE):
        issues.append({
            "severity": "major",
            "code": f"DET-{ep_id}-FOUNTAIN",
            "message": "표준 Fountain 씬 헤더(INT./EXT.)가 누락되었습니다.",
        })

    # 2. Lazy recap check on EP002+
    opening_chunk = text[:260]
    if ep_idx >= 2:
        for pat in LAZY_RECAP_PATTERNS:
            if re.search(pat, opening_chunk, flags=re.IGNORECASE):
                issues.append({
                    "severity": "major",
                    "code": f"DET-{ep_id}-LAZY-RECAP",
                    "message": "EP002+ 오프닝에 '지난 이야기'식 요약 문구가 감지되었습니다. 0~3초 직결 Cold Open으로 고치세요.",
                })
                break

    # 3. Spoken dialogue budget & tiki-taka turn density check (Hard QA Gate — prevents dead-air scripts)
    dialogue_blocks = _extract_fountain_dialogue_blocks(text)
    dialogue_chars = sum(len(re.sub(r"\s+", "", b["text"])) for b in dialogue_blocks)
    turn_count = len(dialogue_blocks)
    est_speech_sec = round(dialogue_chars / 4.6, 1) if dialogue_chars else 0.0

    min_chars = max(90, int(target_duration * 3.2))
    max_chars = int(target_duration * 6.8)
    min_turns = max(5, int(round(target_duration / 5.5)))

    if dialogue_chars < min_chars:
        deficit = min_chars - dialogue_chars
        issues.append({
            "severity": "blocker",
            "code": f"DET-{ep_id}-SHORT",
            "category": "mid_fun_density",
            "message": f"대사량이 목표({target_duration}초) 대비 심각하게 부족합니다 ({dialogue_chars}자 / 최소 {min_chars}자, 약 {est_speech_sec}초). 이대로 영상화하면 컷당 4~5초씩 멍 때리는 데드 에어가 발생합니다.",
            "fix_instruction": f"최소 {deficit}자 이상 대사를 보강해 총 {min_chars}~{int(target_duration * 5.0)}자 범위로 맞추세요. 인물의 반박·끼어들기·물증 추궁·감정 폭발 티키타카를 추가하고 정적 지문을 줄이세요.",
        })
    elif dialogue_chars > max_chars:
        issues.append({
            "severity": "major",
            "code": f"DET-{ep_id}-OVERFLOW",
            "category": "mid_fun_density",
            "message": f"대사량이 목표({target_duration}초) 대비 과밀합니다 ({dialogue_chars}자, 약 {est_speech_sec}초). 숏폼 호흡에 맞게 압축하세요.",
            "fix_instruction": f"불필요한 중복 설명을 줄여 {min_chars}~{max_chars}자 이내로 압축하세요.",
        })

    if turn_count < min_turns:
        issues.append({
            "severity": "blocker",
            "code": f"DET-{ep_id}-SPARSE-TURNS",
            "category": "mid_fun_density",
            "message": f"대사 턴 수가 목표({target_duration}초) 대비 너무 적습니다 ({turn_count}턴 / 최소 {min_turns}턴). 1컷 1단문 느린 호흡을 유발합니다.",
            "fix_instruction": f"대사 턴 수를 최소 {min_turns}턴 이상으로 늘려, 한 인물이 말하면 0.3~0.5초 만에 상대가 즉각 반박·추궁·역공하는 숏폼 티키타카 리듬으로 재구성하세요.",
        })

    dead_air_stage_hits = re.findall(
        r"(침묵이\s*흐르|정적이\s*흐르|말없이\s*(바라|노려|응시)|길게\s*(노려|바라|침묵)|한참\s*동안|숨죽인\s*적막)",
        text,
    )
    if len(dead_air_stage_hits) >= 3:
        issues.append({
            "severity": "major",
            "code": f"DET-{ep_id}-DEAD-AIR-STAGE",
            "category": "mid_fun_density",
            "message": f"무대사 정적/침묵 지문이 {len(dead_air_stage_hits)}회 과다 사용되었습니다.",
            "fix_instruction": "불필요한 침묵·노려보기 지문을 삭제하고 즉각적인 대사 공방이나 소품 액션으로 교체하세요.",
        })

    # 4. Heuristic Knowledge Leak check:
    # Build speaker alias -> char_id lookup
    alias_to_cid: Dict[str, str] = {}
    for ch in characters_meta or []:
        if not isinstance(ch, dict) or not ch.get("id"):
            continue
        cid = str(ch["id"]).strip()
        alias_to_cid[cid.lower()] = cid
        if ch.get("name"):
            alias_to_cid[str(ch["name"]).strip().lower()] = cid
        for al in ch.get("aliases") or []:
            if str(al).strip():
                alias_to_cid[str(al).strip().lower()] = cid

    knowledge_leaks: List[Dict[str, str]] = []
    ledger_chars = (ledger_before or {}).get("characters") or {}
    # Track phrases spoken by OTHER characters earlier in the episode (if someone reveals it first, it's not a leak)
    revealed_in_episode: List[str] = []

    for block in dialogue_blocks:
        spk_raw = block["speaker"].strip()
        cid = alias_to_cid.get(spk_raw.lower())
        line_text = block["text"]
        if cid and cid in ledger_chars:
            unknowns = ledger_chars[cid].get("does_not_know") or []
            for secret in unknowns:
                secret_str = str(secret or "").strip()
                if len(secret_str) < 3:
                    continue
                # Extract salient tokens (>= 2 chars) or exact phrase
                tokens = [tok for tok in re.findall(r"[가-힣A-Za-z0-9]{2,}", secret_str) if len(tok) >= 2]
                matched = False
                if secret_str in line_text:
                    matched = True
                elif len(tokens) >= 2 and sum(1 for t in tokens if t in line_text) >= min(2, len(tokens)):
                    matched = True
                already_revealed = any(
                    (secret_str in prev) or (len(tokens) >= 2 and sum(1 for t in tokens if t in prev) >= min(2, len(tokens)))
                    for prev in revealed_in_episode
                )
                if matched and not already_revealed:
                    knowledge_leaks.append({
                        "character": cid,
                        "evidence": f"{spk_raw}: {line_text[:100]}",
                        "violated_secret": secret_str,
                    })
                    issues.append({
                        "severity": "blocker",
                        "code": f"DET-{ep_id}-LEAK-{cid}",
                        "message": f"Knowledge Leak 의심: {spk_raw}({cid})가 아직 모르는 비밀('{secret_str}')을 먼저 발화했습니다.",
                    })
        revealed_in_episode.append(line_text)

    return {
        "episode_id": ep_id,
        "dialogue_chars": dialogue_chars,
        "estimated_speech_seconds": est_speech_sec,
        "dialogue_turn_count": len(dialogue_blocks),
        "knowledge_leaks": knowledge_leaks,
        "issues": issues,
    }


def merge_local_review(
    deterministic_report: Dict[str, Any],
    llm_review: Optional[Dict[str, Any]],
    min_score: float = DEFAULT_MIN_SCORE,
) -> Dict[str, Any]:
    """Merge deterministic invariant checks with LLM 4-axis hook/continuity scoring."""
    det_issues = list(deterministic_report.get("issues") or [])
    det_leaks = list(deterministic_report.get("knowledge_leaks") or [])

    llm = llm_review if isinstance(llm_review, dict) else {}
    raw_scores = llm.get("scores") if isinstance(llm.get("scores"), dict) else {}
    scores = {
        "opening_hook": float(raw_scores.get("opening_hook", 8.0)),
        "mid_fun_density": float(raw_scores.get("mid_fun_density", 8.0)),
        "cliffhanger_strength": float(raw_scores.get("cliffhanger_strength", 8.0)),
        "continuity_consistency": float(raw_scores.get("continuity_consistency", 8.0)),
    }
    if det_leaks:
        scores["continuity_consistency"] = min(scores["continuity_consistency"], 4.0)
    has_density_blocker = any(
        str(i.get("code") or "").endswith(("-SHORT", "-SPARSE-TURNS"))
        for i in det_issues
    )
    if has_density_blocker:
        scores["mid_fun_density"] = min(scores["mid_fun_density"], 5.5)

    overall_score = round(sum(scores.values()) / 4.0, 2)
    llm_issues = list(llm.get("issues") or [])
    all_issues = det_issues + llm_issues
    all_leaks = det_leaks + [l for l in (llm.get("knowledge_leaks") or []) if l not in det_leaks]

    has_blocker = any(str(i.get("severity") or "").lower() == "blocker" for i in all_issues)
    below_threshold = [k for k, v in scores.items() if v < min_score]
    needs_rewrite = has_blocker or bool(below_threshold) or str(llm.get("verdict") or "").upper() == "REVISE"

    if needs_rewrite:
        verdict = "REVISE"
    elif all_issues:
        verdict = "APPROVE_WITH_NOTES"
    else:
        verdict = "APPROVE"

    return {
        "episode_id": deterministic_report.get("episode_id") or llm.get("episode_id"),
        "verdict": verdict,
        "needs_rewrite": needs_rewrite,
        "scores": scores,
        "overall_score": overall_score,
        "below_threshold_axes": below_threshold,
        "metrics": {
            "dialogue_chars": deterministic_report.get("dialogue_chars", 0),
            "estimated_speech_seconds": deterministic_report.get("estimated_speech_seconds", 0.0),
            "dialogue_turn_count": deterministic_report.get("dialogue_turn_count", 0),
        },
        "knowledge_leaks": all_leaks,
        "issues": all_issues,
        "protected_highlights": list(llm.get("protected_highlights") or []),
        "summary": str(llm.get("summary") or ("자동 검수 통과" if not needs_rewrite else "보완 리라이팅 필요")).strip(),
    }


def summarize_series_health(project_dir: Union[str, Path]) -> Dict[str, Any]:
    """Aggregate Series Bible thread audit, per-episode scores, and global boundary review."""
    pdir = Path(project_dir)
    meta = load_project_meta(pdir)
    sb_path = pdir / SERIES_BIBLE_FILE
    series_bible = read_json(sb_path) if sb_path.exists() else None
    thread_audit = audit_plot_threads(series_bible) if series_bible else None

    episode_scores: List[Dict[str, Any]] = []
    ep_count = int((series_bible or {}).get("episode_count") or meta.get("episode_count") or 0)
    for idx in range(1, ep_count + 1):
        ep_id = episode_id_for(idx)
        ep_dir = pdir / "episodes" / ep_id
        rev_path = ep_dir / "episode_review.json"
        has_script = any((ep_dir / f"screenplay{ext}").exists() for ext in (".fountain", ".txt", ".md"))
        has_breakdown = (ep_dir / "breakdown.json").exists()
        has_cut = (ep_dir / "cut" / "final_cut.mp4").exists()
        rev = read_json(rev_path) if rev_path.exists() else None
        episode_scores.append({
            "episode_id": ep_id,
            "has_script": has_script,
            "has_breakdown": has_breakdown,
            "has_cut": has_cut,
            "verdict": rev.get("verdict") if isinstance(rev, dict) else None,
            "overall_score": rev.get("overall_score") if isinstance(rev, dict) else None,
            "scores": rev.get("scores") if isinstance(rev, dict) else None,
            "needs_rewrite": rev.get("needs_rewrite") if isinstance(rev, dict) else False,
        })

    global_path = pdir / GLOBAL_REVIEW_FILE
    global_review = read_json(global_path) if global_path.exists() else None

    scored_vals = [e["overall_score"] for e in episode_scores if isinstance(e.get("overall_score"), (int, float))]
    avg_score = round(sum(scored_vals) / len(scored_vals), 2) if scored_vals else None

    return {
        "project_type": meta.get("project_type"),
        "episode_count": ep_count,
        "average_episode_score": avg_score,
        "drafted_count": sum(1 for e in episode_scores if e["has_script"]),
        "thread_audit": thread_audit,
        "episodes": episode_scores,
        "global_review": global_review,
    }

