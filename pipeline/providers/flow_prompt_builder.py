"""High-tension 10-pillar video & image prompt builder for Google Flow (Omni 1.2 Flash / Veo 3.1 / Nano Banana)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pipeline.common import read_json
from pipeline.providers import get_flow_video_spec, get_flow_image_spec


def score_shot_for_blocking(shot: Dict[str, Any]) -> int:
    """
    Score a shot's usefulness as a 3D spatial blocking/seating anchor frame.
    - 1-person close-ups / MCU score 0 (strictly excluded: zero room/seating info).
    - Multi-character wide/medium shots score highest.
    """
    if not isinstance(shot, dict):
        return 0
    chars = list(dict.fromkeys(shot.get("characters") or []))
    size = str(shot.get("size") or "").strip().lower()
    is_tight = any(k in size for k in ("close-up", "close up", "extreme close", "mcu"))
    if len(chars) <= 1 and is_tight:
        return 0
    size_bonus = 0
    if "wide" in size:
        size_bonus = 15
    elif "medium shot" in size or size == "medium":
        size_bonus = 8
    elif "medium close" in size:
        size_bonus = 2
    char_bonus = len(chars) * 10 if len(chars) >= 2 else 0
    return char_bonus + size_bonus


def _parse_time_range(raw: Any) -> Optional[Tuple[float, float]]:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-~–]\s*(\d+(?:\.\d+)?)", str(raw))
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def recommend_segment_generation_mode(
    segment: Dict[str, Any],
    continuity_mode: str,
    video_model: str,
    manual_override: Optional[str] = None,
    previous_segment: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Decide whether a Flow segment should execute as `r2v` or `i2v`.
    - Explicit manual override (`r2v` or `i2v`) ALWAYS takes priority (if the model supports it).
    - `previous_frame` uses `i2v` ONLY when every character in `segment` is already visible in
      the final shot of `previous_segment`; if any unseen character enters (e.g. close-up -> new speaker),
      auto-promotes to `r2v` on R2V-capable models so master character sheets prevent face drift.
    - `state_reference` defaults to `i2v` (2-step: combine previous final frame + master refs via `i2i`,
      then anchor the generated continuity keyframe into `i2v` so cuts stay visually continuous).
    - `keyframe` (scene transitions / opening segment) on R2V-capable models (e.g. Omni 1.2 Flash, ref_cap >= 5):
      * Multi-character (2+ characters) or multi-shot (2+ shots) scene-opening/transition segments
        default to `r2v` so every character stays 100% locked to their master character sheet.
      * Single-character, single-shot segments default to `i2v`.
    """
    spec = get_flow_video_spec(video_model)
    desired = (manual_override or segment.get("generation_mode") or "").strip().lower()
    if desired == "r2v":
        if not spec.get("supports_r2v", False):
            raise RuntimeError(
                f"{segment.get('id', 'seg')}: 선택한 모델({spec['name']})은 R2V를 지원하지 않습니다. "
                "I2V 모드로 전환하거나 Omni 1.2 Flash를 선택해 주세요."
            )
        return "r2v"
    if desired == "i2v":
        return "i2v"

    shots = segment.get("shots") or []
    chars = list(dict.fromkeys(
        list(segment.get("characters") or [])
        + [cid for s in shots for cid in (s.get("characters") or [])]
    ))

    if continuity_mode == "previous_frame":
        # Guard against face drift: if any character in this segment was NOT in the previous segment's final shot,
        # I2V has no face reference for them — auto-promote to R2V when supported.
        if previous_segment and spec.get("supports_r2v", False) and spec.get("ref_cap", 0) >= 5:
            prev_shots = previous_segment.get("shots") or []
            prev_end_chars = set(
                (prev_shots[-1].get("characters") or [])
                if prev_shots
                else (previous_segment.get("characters") or [])
            )
            if prev_end_chars and any(c not in prev_end_chars for c in chars):
                return "r2v"
        return "i2v"

    if continuity_mode == "state_reference":
        return "i2v"

    if spec.get("supports_r2v", False) and spec.get("ref_cap", 0) >= 5:
        if len(chars) >= 2 or len(shots) >= 2:
            return "r2v"
    return "i2v"


def select_flow_references(
    project_dir: Path | str,
    segment: Dict[str, Any],
    *,
    max_refs: int,
    prefer_single_sheet_per_char: bool = True,
) -> List[Dict[str, Any]]:
    """
    Deterministically select ordered reference images within Flow's model cap:
      1. Location anchor (`assets/scenes/<loc>/base.png`)
      2. Characters appearing in any shot of the segment (`sheet.png`, plus `face.png` if cap allows)
      3. Key props (`assets/props/<prop>/sheet.png`)
    Returns list of dicts: {kind, id, name, path}.
    """
    proj = Path(project_dir)
    bible_path = proj / "bible.json"
    bible = read_json(bible_path) if bible_path.is_file() else {}
    char_meta = {c["id"]: c for c in bible.get("characters", []) if isinstance(c, dict) and c.get("id")}
    scene_meta = {s["id"]: s for s in bible.get("scenes", []) if isinstance(s, dict) and s.get("id")}
    prop_meta = {p["id"]: p for p in bible.get("props", []) if isinstance(p, dict) and p.get("id")}

    selected: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _add(kind: str, item_id: str, name: str, path: Path) -> None:
        if len(selected) >= max_refs:
            return
        if not path.is_file() or path.stat().st_size == 0:
            return
        key = str(path.resolve())
        if key in seen_paths:
            return
        seen_paths.add(key)
        selected.append({"kind": kind, "id": item_id, "name": name, "path": path})

    # 1. Location anchor
    loc_id = segment.get("location")
    if loc_id:
        scene_dir = proj / "assets" / "scenes" / str(loc_id)
        loc_name = (scene_meta.get(loc_id) or {}).get("name", loc_id)
        for cand in ("base.png", "sheet.png"):
            p = scene_dir / cand
            if p.is_file():
                _add("location", str(loc_id), str(loc_name), p)
                break

    # 2. All characters across segment & shots (preserve first-appearance order)
    char_ids: List[str] = []
    for cid in segment.get("characters") or []:
        if cid not in char_ids:
            char_ids.append(cid)
    for shot in segment.get("shots") or []:
        for cid in shot.get("characters") or []:
            if cid not in char_ids:
                char_ids.append(cid)

    # Decide if we have room for face.png + sheet.png or should pack 1 sheet.png per character
    props_ids = list(dict.fromkeys(segment.get("props") or []))
    needed_with_face = len(selected) + len(char_ids) * 2 + min(len(props_ids), 2)
    use_single_sheet = prefer_single_sheet_per_char or (needed_with_face > max_refs)

    for cid in char_ids:
        cdir = proj / "assets" / "characters" / str(cid)
        cname = (char_meta.get(cid) or {}).get("name", cid)
        sheet_p = cdir / "sheet.png"
        face_p = cdir / "face.png"
        if use_single_sheet:
            if sheet_p.is_file():
                _add("character", str(cid), str(cname), sheet_p)
            elif face_p.is_file():
                _add("character", str(cid), str(cname), face_p)
        else:
            if face_p.is_file():
                _add("character", str(cid), str(cname), face_p)
            if sheet_p.is_file():
                _add("character", str(cid), str(cname), sheet_p)

    # 3. Props (up to remaining cap)
    for pid in props_ids:
        pdir = proj / "assets" / "props" / str(pid)
        pname = (prop_meta.get(pid) or {}).get("name", pid)
        for cand in ("sheet.png", "base.png"):
            p = pdir / cand
            if p.is_file():
                _add("prop", str(pid), str(pname), p)
                break

    return selected


def _is_silent_audio_text(audio_txt: str) -> bool:
    low = (audio_txt or "").lower()
    if not low.strip():
        return True
    if any(k in low for k in ("no speech", "none yet", "대사 없음", "무대사")):
        return True
    return not any(k in low for k in ("speaks", "says", "dialogue", "발화", "대사", "'", '"'))


def _extract_audio_subrange(audio_txt: str, shot_range: Optional[Tuple[float, float]]) -> Optional[Tuple[float, float]]:
    """Extract an explicit speech window from `shots[].audio` if it fits inside `shot_range`."""
    if not audio_txt:
        return None
    # Patterns: "0.7s~2.6s", "0.7-2.6s", "starts at 3.4s and ends at 6.5s"
    m = re.search(r"(\d+(?:\.\d+)?)\s*s?\s*(?:-|~|to|and\s+ends\s+at)\s*(\d+(?:\.\d+)?)\s*s?", audio_txt, re.IGNORECASE)
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if b <= a:
        return None
    if shot_range is not None:
        s0, s1 = shot_range
        # Reject stale/misaligned timestamps outside the shot's actual time window
        if a < s0 - 0.15 or b > s1 + 0.15:
            return None
    return (a, b)


def _match_dialogue_to_shot_index(
    d: Dict[str, Any],
    idx: int,
    shots: Sequence[Dict[str, Any]],
    used_indices: set[int],
) -> Optional[int]:
    """Match a `dialogue[]` item to the shot that actually contains its speech."""
    if not shots:
        return None
    # 1. Explicit shot label like "S3"
    shot_ref = str(d.get("shot") or "").strip().upper()
    m_shot = re.match(r"^S(\d+)$", shot_ref)
    if m_shot:
        si = int(m_shot.group(1)) - 1
        if 0 <= si < len(shots):
            return si

    line = str(d.get("line") or d.get("text") or "").strip()
    snippet = line[:10] if len(line) >= 6 else line
    raw_speaker = str(d.get("character") or d.get("speaker") or "").strip()

    # 2. Exact line snippet match in shots[].audio
    if snippet:
        for i, sh in enumerate(shots):
            if snippet in str(sh.get("audio") or ""):
                return i

    # 3. Speaker match on a non-silent shot (prefer unused shot in order)
    for prefer_unused in (True, False):
        for i, sh in enumerate(shots):
            if prefer_unused and i in used_indices:
                continue
            if _is_silent_audio_text(str(sh.get("audio") or "")):
                continue
            sh_chars = [str(c) for c in (sh.get("characters") or [])]
            if raw_speaker and raw_speaker in sh_chars:
                return i

    # 4. Next non-silent unused shot
    for i, sh in enumerate(shots):
        if i not in used_indices and not _is_silent_audio_text(str(sh.get("audio") or "")):
            return i

    # 5. Fallback to positional index
    return min(idx, len(shots) - 1)


def _build_speech_window_lines(
    segment: Dict[str, Any],
    char_names: Dict[str, str],
) -> Tuple[List[str], List[str], List[str]]:
    """
    Build:
      - mathematical speech window lines (`X speaks aloud N times between A and B ...`)
      - formatted dialogue lines (`S# (A-B) Speaker to Target: "..."`)
      - silent shot IDs (`No speech in S1, S6.`)
    """
    shots = segment.get("shots") or []
    dialogues = segment.get("dialogue") or []
    speaker_windows: Dict[str, List[Tuple[float, float]]] = {}
    dialogue_lines: List[str] = []
    spoken_shot_indices: set[int] = set()

    for idx, d in enumerate(dialogues):
        if not isinstance(d, dict):
            continue
        raw_speaker = str(d.get("character") or d.get("speaker") or "").strip()
        speaker = char_names.get(raw_speaker, raw_speaker or "Speaker")
        line = str(d.get("line") or d.get("text") or "").strip()
        if not line:
            continue
        target_raw = str(d.get("to") or d.get("target") or "").strip()
        target = char_names.get(target_raw, target_raw)
        tone = str(d.get("tone") or d.get("delivery") or "").strip()
        voice = str(d.get("voice") or "").strip()

        matched_idx = _match_dialogue_to_shot_index(d, idx, shots, spoken_shot_indices)
        if matched_idx is not None:
            spoken_shot_indices.add(matched_idx)
            shot_label = f"S{matched_idx + 1}"
            matched_shot = shots[matched_idx]
        else:
            shot_label = str(d.get("shot") or f"S{idx + 1}")
            matched_shot = {}

        tr = _parse_time_range(d.get("time"))
        if tr is None and matched_shot:
            shot_tr = _parse_time_range(matched_shot.get("time"))
            audio_sub = _extract_audio_subrange(str(matched_shot.get("audio") or ""), shot_tr)
            if audio_sub is not None:
                tr = audio_sub
            elif shot_tr is not None:
                s0, s1 = shot_tr
                pad = min(0.3, max(0.0, (s1 - s0) * 0.1))
                tr = (round(s0 + pad, 1), round(s1 - pad, 1)) if (s1 - s0) >= 1.2 else shot_tr
        time_str = f"{tr[0]:.1f}-{tr[1]:.1f}s" if tr else ""
        if tr:
            speaker_windows.setdefault(speaker, []).append(tr)

        meta_parts = [p for p in [f"to {target}" if target else "", voice, tone] if p]
        meta_suffix = f", {', '.join(meta_parts)}" if meta_parts else ""
        if d.get("offscreen"):
            meta_suffix += ", off-screen voice, no face in sync"
        header = f"{shot_label} ({time_str}) {speaker}{meta_suffix}".strip() if time_str else f"{shot_label} {speaker}{meta_suffix}".strip()
        dialogue_lines.append(f'{header}: "{line}"')

    window_lines: List[str] = []
    for speaker, ranges in speaker_windows.items():
        start_min = min(r[0] for r in ranges)
        end_max = max(r[1] for r in ranges)
        count = len(ranges)
        times_word = "time" if count == 1 else "times"
        window_lines.append(
            f"{speaker} speaks aloud {count} {times_word} between {start_min:.1f}s and {end_max:.1f}s and never again; "
            f"silent before {start_min:.1f}s and from {end_max:.1f}s to the end."
        )

    silent_shots: List[str] = []
    for i, s in enumerate(shots):
        label = f"S{i + 1}"
        if i not in spoken_shot_indices and _is_silent_audio_text(str(s.get("audio") or "")):
            silent_shots.append(label)

    return window_lines, dialogue_lines, silent_shots


def _format_micro_shots(segment: Dict[str, Any], char_names: Dict[str, str]) -> List[str]:
    shots = segment.get("shots") or []
    lines: List[str] = []
    for idx, shot in enumerate(shots, 1):
        t = str(shot.get("time") or "").strip()
        size = str(shot.get("size") or "medium").strip()
        angle = str(shot.get("angle") or "eye level").strip()
        movement = str(shot.get("movement") or "").strip()
        cam = str(shot.get("camera") or "").strip()
        visual = str(shot.get("visual") or "").strip()
        audio = str(shot.get("audio") or "").strip()

        cam_bits = [b for b in [size, angle, cam, movement] if b]
        # Avoid repeating identical phrase if camera already includes movement
        dedup_cam: List[str] = []
        for b in cam_bits:
            if not any(b.lower() in existing.lower() for existing in dedup_cam):
                dedup_cam.append(b)
        body = visual
        if audio and audio.lower() not in body.lower():
            body = f"{body} (Diegetic sound: {audio})" if body else f"Diegetic sound: {audio}"
        lines.append(f"S{idx} {t} · {', '.join(dedup_cam)} · {body}".strip())
    return lines


def _replace_entity_ids_with_names(text: str, id_to_name: Dict[str, str]) -> str:
    """Replace raw snake_case entity IDs (e.g. yoon_manager, chairman) with their exact display names."""
    if not text or not id_to_name:
        return text
    out = text
    # Sort longest ID first so partial overlaps never corrupt replacements
    for eid in sorted(id_to_name.keys(), key=len, reverse=True):
        name = id_to_name[eid]
        if not eid or not name or eid == name:
            continue
        # Match whole identifier (including possessive forms like yoon_manager's / yoon_manager’s)
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(eid)}(?![A-Za-z0-9_])", re.IGNORECASE)
        out = pattern.sub(name, out)
    return out


def _restrictions_block() -> str:
    return (
        "Restrictions:\n"
        "- No music of any kind: no score, no soundtrack, no background music, no melody, no drone, no pad, no sting, no swell.\n"
        "- No added sound effects: no whoosh, no boom, no impact hit, no riser.\n"
        "- Only diegetic sound: the characters' voices and the natural sounds of this place.\n"
        "- Background people never copy the face or hair of any image reference; each referenced character appears once, as themselves.\n"
        "- Never swap, blend, or copy faces, ages, or hairstyles between different referenced characters; every named character must strictly match their own assigned Image reference.\n"
        "- In over-the-shoulder (OTS) shots, the foreground shoulder character appears ONLY in the foreground and NEVER duplicated in the midground or background.\n"
        "- Never flip characters' screen-left / screen-right territories across cuts inside the same scene; keep the camera strictly on one consistent side of the 180-degree axis.\n"
        "- Respect real 3D room geometry and furniture contact: every seated character sits directly at the continuous table edge with the tabletop visibly before them—never place a character floating in an isolated chair without the table.\n"
        "- Respect 3D front/back occlusion: when filming a character seated with their back to a rear wall (head seat), ONLY that rear wall/glass appears behind them; characters sitting or standing across the table remain in front of them (off-screen toward the camera), NEVER placed behind their back in the background.\n"
        "- Never place an opposing character as a blurred background figure behind the speaker's back; keep opposing characters off-screen toward the camera or in separate clean single-person shots.\n"
        "- No words but the quoted lines, each only inside its own Audio window; outside them no one on screen speaks, whispers or mouths a word."
    )


def _load_flow_director_skill_body() -> str:
    """Read `~/.gemini/config/skills/flow-drama-director/SKILL.md` live (stripping YAML frontmatter)."""
    skill_path = Path.home() / ".gemini" / "config" / "skills" / "flow-drama-director" / "SKILL.md"
    if not skill_path.is_file():
        return ""
    try:
        raw = skill_path.read_text(encoding="utf-8").strip()
        if raw.startswith("---"):
            parts = raw.split("---", 2)
            if len(parts) == 3:
                raw = parts[2].strip()
        return raw
    except Exception:
        return ""


def build_flow_breakdown_director_brief() -> str:
    """
    Google Flow (Omni 1.2 Flash) high-tension storyboard rules injected into
    Stage 3 breakdown `brief` ONLY when the project provider is `flow`.
    Loads `~/.gemini/config/skills/flow-drama-director/SKILL.md` live so any
    updates to camera/transition/exposure/QA rules take effect immediately.
    """
    skill_body = _load_flow_director_skill_body()
    skill_section = (
        f"\n[LIVE SKILL DOCUMENT: flow-drama-director/SKILL.md — FOLLOW ALL TRANSITION, CAMERA, EXPOSURE & PACING RULES]\n{skill_body}\n"
        if skill_body else ""
    )
    return (
        "\n[GOOGLE FLOW OMNI 1.2 FLASH HIGH-TENSION DIRECTOR RULES — MANDATORY]\n"
        "1. Universal 2-Tier 3D Spatial Lock (CRITICAL — WORKS FOR ANY LOCATION/GENRE):\n"
        "   - TIER 1 (ONCE AT SCENE TOP in `first_state`): Define the space's fixed 3D arrangement (who faces whom, who sits/stands where relative to key furniture/landmarks) and lock ONE consistent camera-side axis (never flipping 180° head-on vs rear-on).\n"
        "   - TIER 2 (NO PER-SHOT LEFT/RIGHT RE-SPECIFICATION inside `shots[]`): Inside individual multi-shots (S1, S2, S3), DO NOT re-specify characters' screen-left/screen-right positions or wall left/right directions per shot — conflicting per-shot left/right tags cause 3D teleportation! Instead, specify ONLY framing/cut-line, target/OTS subject, camera movement, eyeline target, and acting/dialogue so the multi-shot video model preserves coherent 3D geometry from Tier 1.\n"
        "   - NO BLURRED OPPONENT BEHIND SPEAKER (CRITICAL): NEVER write 'blurred <opponent> in background' behind a speaker who faces them across a table/room! Opposing characters sit/stand OFF-SCREEN toward the camera—ONLY the real rear wall/glass/bookshelf appears behind the speaker. Putting an opponent in the background causes impossible back-to-front teleportation on the very next cut.\n"
        "   - PREFER 1-PERSON CLOSE-UP PING-PONG OVER LONG-TABLE 3-PERSON OTS: After 1 opening wide establishment shot in a location, avoid cramming 3 people across a long table into one narrow 9:16 OTS shot (which shrinks table length). Cut cleanly between isolated 1-person close-ups/profiles (against their own rear wall) and close evidence inserts.\n"
        "   - TABLE-CONTACT RULE: Seated characters always sit directly at the continuous table edge (no floating chairs).\n"
        "2. Character Name Consistency, Anti-Face-Swap & No OTS Self-Duplication (CRITICAL):\n"
        "   - In `first_state`, `shots[].camera`, `shots[].visual`, `shots[].audio`, and `exit_state`, ALWAYS refer to characters by their exact Korean display name from the bible (e.g. 소연, 윤팀장, 회장) — NEVER raw English snake_case IDs like `yoon_manager` or `chairman` (IDs belong only in `characters[]` and `speaker`).\n"
        "   - Whenever 2+ same-gender characters appear in the same segment, explicitly include a distinguishing age/hair cue (e.g. '60대 후반 백발의 회장' vs '40대 검은 머리의 윤팀장').\n"
        "   - NO OTS SELF-DUPLICATION: In an over-the-shoulder shot (`over X's shoulder`), character X exists ONLY as the blurred foreground shoulder/back-of-head — NEVER also describe X seated or standing in the midground/background.\n"
        "3. Tight Short-Form Duration Budget & Zero Dead-Air Pacing (CRITICAL):\n"
        "   - Zero dead air! Calculate duration tightly from real Korean drama speech speed (~8 non-space Korean chars/sec) with minimal 0.2-0.3s lead-in and 0.2-0.4s tail (e.g. 30-45 non-space chars -> 5-7s; 46-65 chars -> 7-9s; 66-85 chars -> 9-11s). NEVER pad segments with extra breathing room or 2-5 seconds of empty tail!\n"
        "   - HARD CAP ON SILENT SHOTS: Avoid standalone silent reaction shots in dialogue segments; if an evidence insert is essential, cap it at 1.0s max (NEVER 2-5s of silence). The final spoken line should end right near the clip end (0.2-0.5s before end, with zero wasted tail).\n"
        "   - EXACT PER-SHOT SPEECH TIMING: Inside `shots[].audio`, every speech onset/offset timestamp MUST fall strictly inside that shot's own `shots[].time` window (e.g. inside `0-5s`, write `0.2s~4.7s`). Pack 2 to 4 tight micro-shots (1-4.5s each) per segment and alternate camera movement.\n"
        "4. Mandatory Shot Fields (write into existing schema fields):\n"
        "   - `light_audio`: Name this place's exact practical light sources, lit vs dim areas, contrast/palette, and diegetic ambient sound (zero music).\n"
        "   - `shots[].camera`: Include anatomical cut-line (e.g. 'cut at the collarbones', 'brows to lips', 'over X shoulder'), exact room-landmark camera position on the locked 180-degree side, and movement.\n"
        "   - `shots[].visual`: Specify 3-tier depth, lens-relative eyeline vector, micro-action/breathing, and strict background isolation. Never write frozen tableaus.\n"
        "   - `shots[].audio`: Exact speech onset/offset window with >=0.5s buffer before/after and no speech ending within 0.3s of clip end.\n"
        "   - `first_state`: Opening physical blocking matching the locked scene map + active mid-motion start + 180-degree camera-side lock.\n"
        "   - `states`: Record every visible character's posture, left/right hand prop contact, and clothing.\n"
        "   - `must_hit`: Include each character's psychological dramatic objective in the scene.\n"
        "5. Consistency & R2V/I2V Safety:\n"
        "   - Keep duration strictly integer 3-15s (Omni 1.2 Flash). Keep total distinct assets per segment <=7 (1 location + <=4 characters + <=2 props) so multi-character segments run cleanly in R2V.\n"
        "   - Background extras must never copy any main character's face or hair.\n"
        + skill_section
    )


def build_flow_video_prompt(
    project_dir: Path | str,
    segment: Dict[str, Any],
    *,
    generation_mode: str = "i2v",
    continuity_mode: str = "keyframe",
    references: Optional[Sequence[Dict[str, Any]]] = None,
    continuity_context: str = "",
) -> str:
    """
    Assemble the 10-pillar high-tension Flow video prompt for either `r2v` or `i2v`.
    """
    proj = Path(project_dir)
    bible_path = proj / "bible.json"
    bible = read_json(bible_path) if bible_path.is_file() else {}
    char_meta = {c["id"]: c for c in bible.get("characters", []) if isinstance(c, dict) and c.get("id")}
    scene_meta = {s["id"]: s for s in bible.get("scenes", []) if isinstance(s, dict) and s.get("id")}
    prop_meta = {p["id"]: p for p in bible.get("props", []) if isinstance(p, dict) and p.get("id")}
    char_names = {cid: c.get("name", cid) for cid, c in char_meta.items()}
    all_entity_names: Dict[str, str] = {}
    all_entity_names.update(char_names)
    for sid, s in scene_meta.items():
        if s.get("name"):
            all_entity_names[sid] = str(s["name"])
    for pid, p in prop_meta.items():
        if p.get("name"):
            all_entity_names[pid] = str(p["name"])

    def _norm(text: str) -> str:
        return _replace_entity_ids_with_names(text, all_entity_names)

    blocks: List[str] = [
        "9:16",
        "STRICT RULE: Absolutely no music, only diegetic sounds.",
    ]

    # 1. Named-Source Optical & Skin Realism Lock
    loc_id = segment.get("location")
    loc_desc = (scene_meta.get(loc_id) or {}).get("description", "") if loc_id else ""
    lighting_lock = (
        segment.get("lighting_lock")
        or segment.get("light_audio")
        or loc_desc
        or "natural practical interior light matching the scene"
    )
    blocks.append(
        "Realism cinematic, real skin with pores and small marks, natural eyes, "
        f"people and set lit only by this place's named sources: {lighting_lock}. "
        "Framed on the rule of thirds, with a light anamorphic lens character: softly oval out-of-focus highlights in the background."
    )

    # 2. Mode-specific Visual Anchor (R2V numbered Image References vs I2V First-Frame Anchor)
    if generation_mode == "r2v" and references:
        ref_lines: List[str] = []
        for idx, ref in enumerate(references, 1):
            kind = ref["kind"]
            rid = ref["id"]
            name = ref["name"]
            if kind == "location":
                ref_lines.append(f"Image reference {idx} (location {name}): {name}, the set 100% as in the reference.")
            elif kind == "character":
                cmeta = char_meta.get(rid) or {}
                appearance = str(cmeta.get("appearance") or "").strip()
                look = str(cmeta.get("height_note") or cmeta.get("look") or "").strip()
                details = "; ".join(p for p in [appearance, look] if p)
                suffix = f"; {details}" if details else ""
                ref_lines.append(
                    f"Image reference {idx} (character {name}): {name}, face, hair, body and clothes 100% as in the reference{suffix}."
                )
            elif kind == "blocking_anchor":
                ref_lines.append(
                    f"Image reference {idx} (spatial blocking & seating anchor from preceding shot in {name}): "
                    "Preserve the exact 3D seating/standing positions, who sits vs stands on each side of the table, "
                    "furniture layout, and lighting shown in this anchor frame while filming the newly requested camera angles "
                    "(do NOT copy its exact camera framing)."
                )
            else:
                pdesc = (prop_meta.get(rid) or {}).get("description", "")
                scale_note = "at its real size: one person holds it in one hand"
                ref_lines.append(
                    f"Image reference {idx} (prop {name}): {name}"
                    + (f", {pdesc}" if pdesc else "")
                    + f", 100% as in the reference; {scale_note}."
                )
        blocks.append("\n".join(ref_lines))
    else:
        if continuity_mode == "previous_frame":
            blocks.append(
                "MANDATORY DIRECTION: Anchor the first frame strictly to the supplied initial frame (the exact final frame of the preceding clip). "
                "Continue the physical motion seamlessly without jarring jumps, frame tearing, or repeating earlier dialogue. "
                "EXPOSURE & COLOR-GRADE LOCK: Maintain the exact brightness, shadow depth, contrast, and color temperature of the initial frame throughout the clip — never brighten or shift lighting."
            )
        else:
            blocks.append(
                "MANDATORY DIRECTION: Anchor the first frame strictly to the supplied initial frame composition, "
                "then execute smooth, steady, progressive cinematic camera movement without sudden jarring jumps or frame tearing. "
                "EXPOSURE & COLOR-GRADE LOCK: Maintain the exact brightness, shadow depth, contrast, and color temperature of the initial frame throughout the clip — never brighten or shift lighting."
            )

    # 3. Exclusive Cast + Spatial Geometry + Camera Side Lock
    seg_chars = list(dict.fromkeys(
        list(segment.get("characters") or [])
        + [cid for s in (segment.get("shots") or []) for cid in (s.get("characters") or [])]
    ))
    cast_bits = []
    for cid in seg_chars:
        meta = char_meta.get(cid) or {}
        cname = meta.get("name", cid)
        role = meta.get("role", "")
        cast_bits.append(f"{cname} ({role})" if role else cname)
    spatial_line = segment.get("spatial_blocking") or ""
    axis_line = segment.get("camera_side_lock") or "Maintain a strict 180-degree camera-side axis across every cut; keep characters on their fixed screen-left / screen-right territories."
    cast_block = f"In frame only: {', '.join(cast_bits)}." if cast_bits else ""
    blocks.append(" ".join(p for p in [cast_block, spatial_line, axis_line, "Eyelines never at the camera."] if p))

    # 4. Opening Physical Blocking Snapshot & Continuity Context
    opening = _norm(str(segment.get("first_state") or ""))
    if opening:
        lock_note = (
            " Hold this exact 0.0s framing and screen-left/right placement continuously through S1 with zero 0.5s internal re-framing cut or left/right swap."
            if generation_mode == "r2v"
            else ""
        )
        blocks.append(f"Opening state: {opening}{lock_note}")
    if continuity_context:
        blocks.append(_norm(continuity_context.strip()))

    # 5. Mathematical Speech Windowing
    window_lines, dialogue_lines, silent_shots = _build_speech_window_lines(segment, char_names)
    if window_lines:
        blocks.append("\n".join(window_lines))

    # 6. Psychological Dramatic Objectives
    objectives = segment.get("objectives") or {}
    if isinstance(objectives, dict) and objectives:
        obj_lines = [f"{char_names.get(k, k)} is out to {_norm(str(v))}" for k, v in objectives.items() if v]
        if obj_lines:
            blocks.append("\n".join(obj_lines))

    # 7. Pace Tag & Snappy Delivery Guard
    pace = segment.get("pace") or "tense and building"
    blocks.append(f"Pace: {pace}")
    blocks.append(
        "DYNAMIC MOTION & CAMERA ENERGY: Execute decisive, expressive physical acting (sharp head turns, quick eye darts, "
        "bold hand/prop gestures) and clear, energetic camera motion (assertive push-in, crisp cut transitions, reactive framing) — "
        "NEVER linger in stiff, static, wooden poses."
    )
    if dialogue_lines:
        blocks.append(
            "Speech delivery: Brisk, crisp Korean drama pacing — speak immediately at the scheduled start time "
            "with zero dead-air hesitation, deliver every syllable clearly, and finish cleanly before the clip ends."
        )

    # 8. Micro-Shot Sequence (S1..SN)
    shot_lines = [_norm(line) for line in _format_micro_shots(segment, char_names)]
    if shot_lines:
        blocks.append("\n".join(shot_lines))

    exit_state = _norm(str(segment.get("exit_state") or ""))
    if exit_state:
        blocks.append(
            f"Ending living motion: {exit_state} "
            "(Continuous natural breathing, blinking, and subtle posture shifts—never freeze into a static photograph.)"
        )

    # 9. Voice Casting & Target Dialogue Block
    if dialogue_lines:
        blocks.append(
            "All speech is in Korean. Only the words inside double quotation marks are ever spoken aloud; "
            "every voice direction and every other word of this text stays silent.\n"
            + "\n".join(dialogue_lines)
        )
    if silent_shots:
        blocks.append(f"No speech in {', '.join(silent_shots)}.")

    # 10. Ironclad Restrictions (5대 금지 + Anti-Clone Lock)
    blocks.append(_restrictions_block())

    return "\n".join(b for b in blocks if b).strip()


def build_flow_state_ref_i2i_prompt(base_keyframe_prompt: str, prior_ref_index: int) -> str:
    """Build the Step-1 `flow image i2i` prompt for 2-step `state_reference` continuity."""
    return (
        f"{base_keyframe_prompt}\n"
        f"Reference image {prior_ref_index} is the ACTUAL final frame of the preceding shot. "
        "Use it as a strict continuity anchor for the shared characters' hands, held props, clothing, room architecture, AND exact lighting/exposure. "
        f"STRICT EXPOSURE & COLOR-GRADE LOCK: Match the EXACT overall brightness, shadow depth, contrast, and warm color temperature of Reference image {prior_ref_index}. "
        "Do NOT brighten the room, do NOT lift dark shadows, do NOT boost HDR/saturation, and do NOT shift the lighting mood between cuts. "
        "NO AWKWARD JUMP-CUT RULE: Because this is a deliberate cut, change the camera distance and angle decisively (at least a 45-degree angle shift OR a 2-step framing jump such as 3-person medium shot → tight solo close-up / low-angle hero shot). "
        "Never produce a slightly shifted version of the same framing — either match smoothly or cut boldly. "
        "Keep permanent architectural landmarks spatially consistent while allowing natural perspective change. "
        "Include ONLY the people specified for the current shot; never clone extra background faces."
    )

