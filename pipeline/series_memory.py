"""Series Continuity Ledger, HandoffPacket assembly, and production bible.json sync."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from pipeline.common import ensure_dir, read_json, validate_json, write_json
from pipeline.project_meta import (
    CONTINUITY_LEDGER_FILE,
    SERIES_BIBLE_FILE,
    episode_id_for,
    episode_index_of,
    resolve_episode_screenplay_path,
)


def _clean_str_list(values: Any) -> List[str]:
    if not isinstance(values, list):
        return []
    out: List[str] = []
    for item in values:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def init_continuity_ledger(
    series_bible: Dict[str, Any],
    raw_initial_ledger: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a schema-valid ContinuityLedger with an immutable INIT snapshot."""
    raw = raw_initial_ledger if isinstance(raw_initial_ledger, dict) else {}
    raw_chars = raw.get("characters") if isinstance(raw.get("characters"), dict) else {}
    raw_props = raw.get("props") if isinstance(raw.get("props"), dict) else {}
    raw_threads = raw.get("plot_threads") if isinstance(raw.get("plot_threads"), dict) else {}

    characters: Dict[str, Dict[str, Any]] = {}
    for ch in series_bible.get("characters") or []:
        if not isinstance(ch, dict) or not ch.get("id"):
            continue
        cid = str(ch["id"]).strip()
        rc = raw_chars.get(cid) if isinstance(raw_chars.get(cid), dict) else {}
        characters[cid] = {
            "location": str(rc.get("location") or "미정(1화 시작 위치)").strip(),
            "emotion": str(rc.get("emotion") or "일상/잠재 긴장").strip(),
            "wardrobe": str(rc.get("wardrobe") or ch.get("look") or "기본 의상").strip(),
            "knows": _clean_str_list(rc.get("knows")),
            "does_not_know": _clean_str_list(rc.get("does_not_know")),
            "relationships": {
                str(k): str(v)
                for k, v in (rc.get("relationships") or {}).items()
                if str(k).strip() and str(v).strip()
            },
        }

    props: Dict[str, Dict[str, Any]] = {}
    for pr in series_bible.get("props") or []:
        if not isinstance(pr, dict) or not pr.get("id"):
            continue
        pid = str(pr["id"]).strip()
        rp = raw_props.get(pid) if isinstance(raw_props.get(pid), dict) else {}
        props[pid] = {
            "owner": str(rp.get("owner") or "unassigned").strip(),
            "location": str(rp.get("location") or "초기 보관 위치").strip(),
            "condition": str(rp.get("condition") or "intact").strip(),
        }

    plot_threads: Dict[str, Dict[str, Any]] = {}
    for th in series_bible.get("plot_threads") or []:
        if not isinstance(th, dict) or not th.get("id"):
            continue
        tid = str(th["id"]).strip()
        rt = raw_threads.get(tid) if isinstance(raw_threads.get(tid), dict) else {}
        status = str(rt.get("status") or "planned").strip()
        if status not in ("planned", "planted", "escalated", "paid_off"):
            status = "planned"
        plot_threads[tid] = {
            "status": status,
            "last_updated_ep": rt.get("last_updated_ep"),
            "notes": str(rt.get("notes") or th.get("description") or "").strip(),
        }

    open_debts: List[Dict[str, Any]] = []
    for debt in raw.get("open_debts") or []:
        if not isinstance(debt, dict):
            continue
        open_debts.append({
            "from_ep": str(debt.get("from_ep") or "EP001").strip(),
            "due_ep": str(debt.get("due_ep") or "EP002").strip(),
            "description": str(debt.get("description") or "").strip(),
            "settled": bool(debt.get("settled", False)),
        })

    init_state = {
        "characters": copy.deepcopy(characters),
        "props": copy.deepcopy(props),
        "plot_threads": copy.deepcopy(plot_threads),
        "open_debts": copy.deepcopy(open_debts),
        "change_summary": "",
        "ending_beat_snapshot": "",
    }

    ledger: Dict[str, Any] = {
        "latest_episode": None,
        "characters": characters,
        "props": props,
        "plot_threads": plot_threads,
        "open_debts": open_debts,
        "episode_snapshots": {
            "INIT": init_state,
        },
    }
    return ledger


def load_continuity_ledger(project_dir: Union[str, Path]) -> Dict[str, Any]:
    path = Path(project_dir) / CONTINUITY_LEDGER_FILE
    if not path.exists():
        raise FileNotFoundError(f"Continuity Ledger not found: {path}")
    return read_json(path)


def save_continuity_ledger(project_dir: Union[str, Path], ledger: Dict[str, Any]) -> Path:
    ok, err = validate_json(ledger, "continuity_ledger.schema.json")
    if not ok:
        raise ValueError(f"Continuity Ledger 스키마 검증 실패: {err}")
    path = Path(project_dir) / CONTINUITY_LEDGER_FILE
    write_json(path, ledger)
    return path


def get_ledger_state_before(ledger: Dict[str, Any], episode_id: str) -> Dict[str, Any]:
    """Return the exact ledger state immediately prior to `episode_id`.

    Crucial for idempotent re-drafting and targeted rewrites so rewriting EP003 never
    contaminates EP003 with future knowledge from EP005.
    """
    ep_idx = episode_index_of(episode_id)
    snapshots = ledger.get("episode_snapshots") or {}
    if ep_idx == 1:
        base = snapshots.get("INIT")
        if isinstance(base, dict):
            return copy.deepcopy(base)

    # Walk backwards to the closest completed episode snapshot before episode_id
    for prev_idx in range(ep_idx - 1, 0, -1):
        prev_id = episode_id_for(prev_idx)
        snap = snapshots.get(prev_id)
        if isinstance(snap, dict):
            return copy.deepcopy(snap)

    if isinstance(snapshots.get("INIT"), dict):
        return copy.deepcopy(snapshots["INIT"])

    return {
        "characters": copy.deepcopy(ledger.get("characters") or {}),
        "props": copy.deepcopy(ledger.get("props") or {}),
        "plot_threads": copy.deepcopy(ledger.get("plot_threads") or {}),
        "open_debts": copy.deepcopy(ledger.get("open_debts") or []),
        "change_summary": "",
        "ending_beat_snapshot": "",
    }


def apply_ledger_delta(
    ledger: Dict[str, Any],
    episode_id: str,
    delta: Optional[Dict[str, Any]],
    change_summary: str = "",
    ending_beat_snapshot: str = "",
) -> Dict[str, Any]:
    """Apply an episode's state delta onto the exact prior snapshot and record a new snapshot."""
    updated = copy.deepcopy(ledger)
    base_state = get_ledger_state_before(updated, episode_id)
    characters = copy.deepcopy(base_state.get("characters") or {})
    props = copy.deepcopy(base_state.get("props") or {})
    plot_threads = copy.deepcopy(base_state.get("plot_threads") or {})
    open_debts = copy.deepcopy(base_state.get("open_debts") or [])

    d = delta if isinstance(delta, dict) else {}

    # 1. Update characters (newly_learned automatically moves secrets out of does_not_know)
    for cid, cdelta in (d.get("characters") or {}).items():
        if not isinstance(cdelta, dict):
            continue
        cur = characters.setdefault(
            cid,
            {
                "location": "",
                "emotion": "",
                "wardrobe": "",
                "knows": [],
                "does_not_know": [],
                "relationships": {},
            },
        )
        for field in ("location", "emotion", "wardrobe"):
            val = str(cdelta.get(field) or "").strip()
            if val:
                cur[field] = val

        newly_learned = _clean_str_list(cdelta.get("newly_learned"))
        knows = list(cur.get("knows") or [])
        for fact in newly_learned:
            if fact not in knows:
                knows.append(fact)
        cur["knows"] = knows

        if "still_does_not_know" in cdelta and isinstance(cdelta["still_does_not_know"], list):
            still_unknown = _clean_str_list(cdelta["still_does_not_know"])
        else:
            still_unknown = list(cur.get("does_not_know") or [])
        # Remove any fact that matches newly_learned (exact or substring match)
        learned_lower = [f.lower() for f in newly_learned]
        filtered_unknown = [
            u for u in still_unknown
            if not any(l in u.lower() or u.lower() in l for l in learned_lower)
        ]
        cur["does_not_know"] = filtered_unknown

        rels = dict(cur.get("relationships") or {})
        for other_id, rel_desc in (cdelta.get("relationships") or {}).items():
            if str(other_id).strip() and str(rel_desc).strip():
                rels[str(other_id).strip()] = str(rel_desc).strip()
        cur["relationships"] = rels

    # 2. Update props
    for pid, pdelta in (d.get("props") or {}).items():
        if not isinstance(pdelta, dict):
            continue
        cur_p = props.setdefault(pid, {"owner": "unassigned", "location": "", "condition": "intact"})
        for field in ("owner", "location", "condition"):
            val = str(pdelta.get(field) or "").strip()
            if val:
                cur_p[field] = val

    # 3. Update plot threads
    for tid, tdelta in (d.get("plot_threads") or {}).items():
        if not isinstance(tdelta, dict):
            continue
        cur_t = plot_threads.setdefault(tid, {"status": "planned", "last_updated_ep": None, "notes": ""})
        status = str(tdelta.get("status") or cur_t.get("status") or "planned").strip()
        if status in ("planned", "planted", "escalated", "paid_off"):
            cur_t["status"] = status
        cur_t["last_updated_ep"] = episode_id
        notes = str(tdelta.get("notes") or "").strip()
        if notes:
            cur_t["notes"] = notes

    # 4. Update debts (settle matching debts, append new ones)
    settled_terms = [s.lower() for s in _clean_str_list(d.get("settled_debt_descriptions"))]
    for existing in open_debts:
        desc_lower = str(existing.get("description") or "").lower()
        if any(term in desc_lower or desc_lower in term for term in settled_terms):
            existing["settled"] = True

    existing_keys = {(x.get("from_ep"), x.get("due_ep"), x.get("description")) for x in open_debts}
    for nd in d.get("new_debts") or []:
        if not isinstance(nd, dict):
            continue
        desc = str(nd.get("description") or "").strip()
        if not desc:
            continue
        entry = {
            "from_ep": str(nd.get("from_ep") or episode_id).strip(),
            "due_ep": str(nd.get("due_ep") or episode_id).strip(),
            "description": desc,
            "settled": bool(nd.get("settled", False)),
        }
        key = (entry["from_ep"], entry["due_ep"], entry["description"])
        if key not in existing_keys:
            open_debts.append(entry)
            existing_keys.add(key)

    snapshot = {
        "characters": characters,
        "props": props,
        "plot_threads": plot_threads,
        "open_debts": open_debts,
        "change_summary": str(change_summary or "").strip(),
        "ending_beat_snapshot": str(ending_beat_snapshot or "").strip(),
    }
    updated.setdefault("episode_snapshots", {})[episode_id] = copy.deepcopy(snapshot)

    # Set top-level current state to the highest recorded episode snapshot
    recorded_eps = sorted(
        (k for k in updated["episode_snapshots"] if re.fullmatch(r"EP\d{3}", k)),
        key=episode_index_of,
    )
    if recorded_eps:
        latest = recorded_eps[-1]
        latest_snap = updated["episode_snapshots"][latest]
        updated["latest_episode"] = latest
        updated["characters"] = copy.deepcopy(latest_snap["characters"])
        updated["props"] = copy.deepcopy(latest_snap["props"])
        updated["plot_threads"] = copy.deepcopy(latest_snap["plot_threads"])
        updated["open_debts"] = copy.deepcopy(latest_snap["open_debts"])
    return updated


def extract_ending_excerpt(screenplay_text: str, max_chars: int = 900) -> str:
    """Extract the closing beats/lines of an episode screenplay for direct Cold Open handoff."""
    text = (screenplay_text or "").strip()
    if not text:
        return ""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    collected: List[str] = []
    total = 0
    for block in reversed(blocks):
        if collected and total + len(block) > max_chars:
            break
        collected.append(block)
        total += len(block) + 2
    return "\n\n".join(reversed(collected))[-max_chars:]


def build_handoff_packet(
    project_dir: Union[str, Path],
    episode_id: str,
    series_bible: Optional[Dict[str, Any]] = None,
    ledger: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble the Episode HandoffPacket injected into the episode screenwriter."""
    pdir = Path(project_dir)
    sb = series_bible if isinstance(series_bible, dict) else read_json(pdir / SERIES_BIBLE_FILE)
    lg = ledger if isinstance(ledger, dict) else load_continuity_ledger(pdir)

    outlines = sb.get("episode_outlines") or []
    outline_map = {str(o.get("episode_id") or "").upper(): o for o in outlines if isinstance(o, dict)}
    ep_id = episode_id.strip().upper()
    if ep_id not in outline_map:
        raise KeyError(f"series_bible.json에 {ep_id} 아웃라인이 없습니다.")

    current_outline = outline_map[ep_id]
    ep_idx = episode_index_of(ep_id)
    next_id = episode_id_for(ep_idx + 1)
    next_outline = outline_map.get(next_id)

    state_before = get_ledger_state_before(lg, ep_id)
    snapshots = lg.get("episode_snapshots") or {}

    recent_summaries: List[str] = []
    for prev_idx in range(max(1, ep_idx - 3), ep_idx):
        pid = episode_id_for(prev_idx)
        snap = snapshots.get(pid) or {}
        summary = str(snap.get("change_summary") or outline_map.get(pid, {}).get("summary") or "").strip()
        if summary:
            recent_summaries.append(f"[{pid}] {summary}")

    previous_ending = ""
    previous_ending_snapshot = ""
    previous_cliffhanger = ""
    if ep_idx > 1:
        prev_id = episode_id_for(ep_idx - 1)
        prev_sp_path = resolve_episode_screenplay_path(pdir, prev_id)
        if prev_sp_path and prev_sp_path.exists():
            previous_ending = extract_ending_excerpt(prev_sp_path.read_text(encoding="utf-8", errors="ignore"))
        prev_snap = snapshots.get(prev_id) or {}
        previous_ending_snapshot = str(prev_snap.get("ending_beat_snapshot") or "").strip()
        prev_outline = outline_map.get(prev_id) or {}
        previous_cliffhanger = str(prev_outline.get("cliffhanger") or "").strip()

    char_ids = set(current_outline.get("characters") or [])
    loc_ids = set(current_outline.get("locations") or [])

    active_characters = [
        c for c in (sb.get("characters") or [])
        if isinstance(c, dict) and (not char_ids or c.get("id") in char_ids)
    ]
    active_locations = [
        s for s in (sb.get("scenes") or [])
        if isinstance(s, dict) and (not loc_ids or s.get("id") in loc_ids)
    ]
    active_props = [
        p for p in (sb.get("props") or [])
        if isinstance(p, dict) and (not p.get("appears_in") or ep_id in p.get("appears_in"))
    ]

    due_debts = [
        d for d in (state_before.get("open_debts") or [])
        if isinstance(d, dict) and not d.get("settled") and d.get("due_ep") == ep_id
    ]
    threads_due = [
        t for t in (sb.get("plot_threads") or [])
        if isinstance(t, dict)
        and (
            t.get("planted_ep") == ep_id
            or ep_id in (t.get("escalated_eps") or [])
            or t.get("payoff_ep") == ep_id
        )
    ]

    return {
        "episode_id": ep_id,
        "episode_count": sb.get("episode_count", len(outlines)),
        "target_duration": sb.get("target_duration", 75),
        "series_title": sb.get("title", ""),
        "tone": sb.get("tone", ""),
        "series_engine": sb.get("series_engine", {}),
        "season_arc": sb.get("season_arc", {}),
        "current_outline": current_outline,
        "next_outline_preview": {
            "episode_id": next_id,
            "title": next_outline.get("title", ""),
            "opening_hook": next_outline.get("opening_hook", ""),
        } if next_outline else None,
        "previous_cliffhanger": previous_cliffhanger,
        "previous_ending_snapshot": previous_ending_snapshot,
        "previous_ending": previous_ending,
        "recent_episode_summaries": recent_summaries,
        "continuity_ledger": {
            "characters": state_before.get("characters", {}),
            "props": state_before.get("props", {}),
            "plot_threads": state_before.get("plot_threads", {}),
            "open_debts": state_before.get("open_debts", []),
        },
        "due_debts_this_episode": due_debts,
        "plot_threads_active_this_episode": threads_due,
        "active_characters": active_characters,
        "active_locations": active_locations,
        "active_props": active_props,
    }


def _slug_id(val: Any, fallback: str) -> str:
    raw = str(val or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
    if not cleaned or not re.match(r"^[a-z]", cleaned):
        return fallback
    return cleaned


def _sanitize_variants(raw_variants: Any, is_scene: bool = False) -> Optional[Dict[str, Dict[str, Any]]]:
    if not isinstance(raw_variants, dict):
        return None
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in raw_variants.items():
        if not isinstance(v, dict):
            continue
        vid = _slug_id(k, "")
        if not vid:
            continue
        name = str(v.get("name") or vid).strip()
        text = str(v.get("text") or name).strip()
        entry: Dict[str, Any] = {"name": name, "text": text}
        if str(v.get("from") or "").strip():
            from_id = _slug_id(v["from"], "")
            if from_id:
                entry["from"] = from_id
        if is_scene:
            tv = str(v.get("time") or "").strip().capitalize()
            if tv in ("Day", "Night"):
                entry["time"] = tv
        out[vid] = entry
    return out or None


def sync_series_bible_to_production_bible(
    project_dir: Union[str, Path],
    series_bible: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Sync shared assets & episodes from series_bible.json to schema-valid bible.json.

    Keeps existing Stage 2 (assets), Stage 3 (breakdown), Stage 4 (keyframes),
    Stage 5 (Higgsfield & Flow), and Stage 6 (cut) 100% compatible without changes.
    """
    pdir = ensure_dir(project_dir)
    sb = series_bible if isinstance(series_bible, dict) else read_json(pdir / SERIES_BIBLE_FILE)

    characters: List[Dict[str, Any]] = []
    seen_c = set()
    for idx, ch in enumerate(sb.get("characters") or []):
        if not isinstance(ch, dict):
            continue
        cid = _slug_id(ch.get("id") or ch.get("name"), f"char_{idx + 1}")
        while cid in seen_c:
            cid = f"{cid}_{idx + 1}"
        seen_c.add(cid)
        observable = bool(ch.get("observable", True))
        entry: Dict[str, Any] = {
            "id": cid,
            "name": str(ch.get("name") or cid).strip() or cid,
            "aliases": _clean_str_list(ch.get("aliases")),
            "role": str(ch.get("role") or "주연").strip(),
            "personality": str(ch.get("personality") or ch.get("surface_vs_crack") or "입체적 성격").strip(),
            "appearance": str(ch.get("appearance") or "Korean adult, cinematic realistic portrait").strip(),
            "voice": str(ch.get("voice") or ch.get("speech_style") or "자연스러운 한국어 어조").strip(),
            "observable": observable,
        }
        if observable:
            entry["look"] = str(ch.get("look") or entry["appearance"]).strip()
        else:
            entry["reason"] = str(ch.get("reason") or "Offscreen character").strip()
        appears = [e for e in _clean_str_list(ch.get("appears_in")) if re.fullmatch(r"EP\d{3}", e)]
        if appears:
            entry["appears_in"] = appears
        variants = _sanitize_variants(ch.get("variants"), is_scene=False)
        if variants:
            entry["variants"] = variants
        characters.append(entry)

    scenes: List[Dict[str, Any]] = []
    seen_s = set()
    for idx, sc in enumerate(sb.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        sid = _slug_id(sc.get("id") or sc.get("name"), f"scene_{idx + 1}")
        while sid in seen_s:
            sid = f"{sid}_{idx + 1}"
        seen_s.add(sid)
        setting_raw = str(sc.get("setting") or "interior").strip().lower()
        setting = "exterior" if "ext" in setting_raw or "out" in setting_raw else "interior"
        entry_s: Dict[str, Any] = {
            "id": sid,
            "name": str(sc.get("name") or sid).strip() or sid,
            "description": str(sc.get("description") or "Modern Korean realistic location").strip(),
            "setting": setting,
        }
        tv = str(sc.get("time") or "").strip().capitalize()
        if tv in ("Day", "Night"):
            entry_s["time"] = tv
        appears = [e for e in _clean_str_list(sc.get("appears_in")) if re.fullmatch(r"EP\d{3}", e)]
        if appears:
            entry_s["appears_in"] = appears
        variants = _sanitize_variants(sc.get("variants"), is_scene=True)
        if variants:
            entry_s["variants"] = variants
        scenes.append(entry_s)

    props: List[Dict[str, Any]] = []
    seen_p = set()
    for idx, pr in enumerate(sb.get("props") or []):
        if not isinstance(pr, dict):
            continue
        pid = _slug_id(pr.get("id") or pr.get("name"), f"prop_{idx + 1}")
        while pid in seen_p:
            pid = f"{pid}_{idx + 1}"
        seen_p.add(pid)
        entry_p: Dict[str, Any] = {
            "id": pid,
            "name": str(pr.get("name") or pid).strip() or pid,
            "description": str(pr.get("description") or "Detailed cinematic prop").strip(),
        }
        if str(pr.get("text") or "").strip():
            entry_p["text"] = str(pr["text"]).strip()
        appears = [e for e in _clean_str_list(pr.get("appears_in")) if re.fullmatch(r"EP\d{3}", e)]
        if appears:
            entry_p["appears_in"] = appears
        variants = _sanitize_variants(pr.get("variants"), is_scene=False)
        if variants:
            entry_p["variants"] = variants
        props.append(entry_p)

    episodes: List[Dict[str, Any]] = []
    beats: List[Dict[str, Any]] = []
    for idx, outline in enumerate(sb.get("episode_outlines") or []):
        if not isinstance(outline, dict):
            continue
        ep_id = str(outline.get("episode_id") or episode_id_for(idx + 1)).strip().upper()
        episodes.append({
            "id": ep_id,
            "title": str(outline.get("title") or ep_id).strip(),
            "summary": str(outline.get("summary") or "").strip(),
            "end_hook": str(outline.get("cliffhanger") or "다음 화로 이어지는 반전").strip(),
        })
        beats.append({
            "lines": [idx + 1, idx + 1],
            "seconds": float(sb.get("target_duration") or 75),
            "event": f"[{ep_id}] {str(outline.get('summary') or outline.get('title') or '').strip()}",
        })

    production_bible: Dict[str, Any] = {
        "title": str(sb.get("title") or "Short Drama Series").strip(),
        "logline": str(sb.get("logline") or "").strip(),
        "tone": str(sb.get("tone") or "Cinematic Korean 9:16 short drama series").strip(),
        "characters": characters,
        "scenes": scenes,
        "beats": beats or [{"lines": [1, 1], "seconds": 75.0, "event": str(sb.get("logline") or "Series")}],
        "episodes": episodes or [{"id": "EP001", "title": "1화", "summary": str(sb.get("logline") or ""), "end_hook": ""}],
        "red_line_issues": [],
    }
    if props:
        production_bible["props"] = props

    ok, err = validate_json(production_bible, "bible.schema.json")
    if not ok:
        raise ValueError(f"동기화된 bible.json이 스키마 검증을 통과하지 못했습니다: {err}")

    write_json(pdir / "bible.json", production_bible)
    return production_bible

