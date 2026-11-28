"""High-tension 10-pillar video & image prompt builder for Google Flow (Omni 1.2 Flash / Veo 3.1 / Nano Banana)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pipeline.common import read_json
from pipeline.providers import get_flow_video_spec, get_flow_image_spec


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
) -> str:
    """
    Decide whether a Flow segment should execute as `r2v` or `i2v`.
    - `previous_frame` and `state_reference` always use `i2v` (anchored to extracted frame or 2-step i2i frame).
    - Explicit manual override (`r2v` or `i2v`) is honored if the model supports it.
    - Otherwise, multi-shot confrontation segments (>= 3 shots) on R2V-capable models default to `r2v`
      when `generation_mode` is not pinned to `i2v`, so all characters/location/props stay locked across cuts.
    """
    spec = get_flow_video_spec(video_model)
    if continuity_mode in ("previous_frame", "state_reference"):
        return "i2v"
    desired = (manual_override or segment.get("generation_mode") or "").strip().lower()
    if desired == "r2v":
        if not spec.get("supports_r2v", False):
            raise RuntimeError(
                f"{segment.get('id', 'seg')}: 선택한 모델({spec['name']})은 R2V를 지원하지 않습니다. "
                "I2V 모드로 전환하거나 Omni 1.2 Flash / Veo Fast를 선택해 주세요."
            )
        return "r2v"
    if desired == "i2v":
        return "i2v"

    # Automatic routing for `keyframe` continuity segments:
    # 3+ micro-shots inside a single segment benefit strongly from multi-ref R2V (up to 7 refs on Omni)
    shots = segment.get("shots") or []
    if spec.get("supports_r2v", False) and spec.get("ref_cap", 0) >= 5 and len(shots) >= 3:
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
    spoken_shot_labels: set[str] = set()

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
        shot_label = str(d.get("shot") or f"S{min(idx + 1, max(len(shots), 1))}")
        spoken_shot_labels.add(shot_label)

        tr = _parse_time_range(d.get("time"))
        if tr is None and idx < len(shots):
            tr = _parse_time_range(shots[idx].get("time"))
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
    for i, s in enumerate(shots, 1):
        label = f"S{i}"
        audio_txt = str(s.get("audio") or "").lower()
        if label not in spoken_shot_labels and not any(k in audio_txt for k in ("speaks", "says", "dialogue", "대사")):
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


def _restrictions_block() -> str:
    return (
        "Restrictions:\n"
        "- No music of any kind: no score, no soundtrack, no background music, no melody, no drone, no pad, no sting, no swell.\n"
        "- No added sound effects: no whoosh, no boom, no impact hit, no riser.\n"
        "- Only diegetic sound: the characters' voices and the natural sounds of this place.\n"
        "- Background people never copy the face or hair of any image reference; each referenced character appears once, as themselves.\n"
        "- No words but the quoted lines, each only inside its own Audio window; outside them no one on screen speaks, whispers or mouths a word."
    )


def build_flow_breakdown_director_brief() -> str:
    """
    Concise Google Flow (Omni 1.2 Flash) high-tension storyboard rules injected into
    Stage 3 breakdown `brief` ONLY when the project provider is `flow`.
    All instructions map cleanly onto existing `breakdown.schema.json` fields.
    """
    return (
        "\n[GOOGLE FLOW OMNI 1.2 FLASH HIGH-TENSION DIRECTOR RULES — MANDATORY]\n"
        "1. Micro-Shot Density (2-4s cuts inside 10-15s segments): Pack 3 to 6 tight micro-shots per 10-15s confrontation segment. "
        "Split long dialogue lines across 2 cuts (e.g. OTS onset -> low close-up handheld, or side profile -> extreme close-up brows-to-lips static). "
        "Never repeat the same camera setup or movement in consecutive shots; alternate slow push in / handheld / static.\n"
        "2. Mandatory Shot Fields (write into existing schema fields):\n"
        "   - `light_audio`: Name this place's exact practical light sources, lit vs dim areas, contrast/palette, and diegetic ambient sound (zero music).\n"
        "   - `shots[].camera`: Include anatomical cut-line (e.g. 'cut at the collarbones', 'brows to lips', 'over X shoulder'), "
        "exact physical camera position anchored to a room landmark, and movement.\n"
        "   - `shots[].visual`: Specify 3-tier depth (foreground/midground/background), lens-relative eyeline vector (e.g. 'eyes passing just right of the lens, level'), "
        "micro-action/breathing, and strict background isolation (e.g. 'only blurred frosted glass behind him'). Never write frozen tableaus.\n"
        "   - `shots[].audio`: Exact speech onset/offset window with >=0.5s buffer before/after and no speech ending within 0.3s of clip end.\n"
        "   - `first_state`: Opening physical blocking in paces/body-widths + active mid-motion start + 180-degree camera-side lock.\n"
        "   - `states`: Record every visible character's posture, left/right hand prop contact, and clothing for 2-step state_reference handoff.\n"
        "   - `must_hit`: Include each character's psychological dramatic objective in the scene.\n"
        "3. Consistency & R2V/I2V Safety:\n"
        "   - Keep duration strictly integer 3-15s (Omni 1.2 Flash). Limit 3+ person wide shots to the opening establishment shot; keep dialogue/reaction shots to 1-2 people.\n"
        "   - For I2V-style single/two-shot segments, do NOT have a new character walk in from off-screen mid-clip; cut to a new segment or pack multi-shot confrontations (3+ shots) into one R2V-friendly segment with <=7 total assets (1 location + <=4 characters + <=2 props).\n"
        "   - Background extras must never copy any main character's face or hair.\n"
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
                extra = (char_meta.get(rid) or {}).get("height_note") or (char_meta.get(rid) or {}).get("look") or ""
                suffix = f"; {extra}" if extra else ""
                ref_lines.append(
                    f"Image reference {idx} (character {name}): {name}, face, hair, body and clothes 100% as in the reference{suffix}."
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
                "Continue the physical motion seamlessly without jarring jumps, frame tearing, or repeating earlier dialogue."
            )
        else:
            blocks.append(
                "MANDATORY DIRECTION: Anchor the first frame strictly to the supplied initial frame composition, "
                "then execute smooth, steady, progressive cinematic camera movement without sudden jarring jumps or frame tearing."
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
    opening = segment.get("first_state") or ""
    if opening:
        blocks.append(f"Opening state: {opening}")
    if continuity_context:
        blocks.append(continuity_context.strip())

    # 5. Mathematical Speech Windowing
    window_lines, dialogue_lines, silent_shots = _build_speech_window_lines(segment, char_names)
    if window_lines:
        blocks.append("\n".join(window_lines))

    # 6. Psychological Dramatic Objectives
    objectives = segment.get("objectives") or {}
    if isinstance(objectives, dict) and objectives:
        obj_lines = [f"{char_names.get(k, k)} is out to {v}" for k, v in objectives.items() if v]
        if obj_lines:
            blocks.append("\n".join(obj_lines))

    # 7. Pace Tag
    pace = segment.get("pace") or "tense and building"
    blocks.append(f"Pace: {pace}")

    # 8. Micro-Shot Sequence (S1..SN)
    shot_lines = _format_micro_shots(segment, char_names)
    if shot_lines:
        blocks.append("\n".join(shot_lines))

    exit_state = segment.get("exit_state") or ""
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
        "Use it ONLY as a continuity anchor for the shared characters' hands, held props, clothing, and room lighting/architecture. "
        "Do NOT copy its camera angle or frame composition—render the newly requested camera angle cleanly. "
        "Keep permanent architectural landmarks spatially consistent while allowing natural perspective change. "
        "Include ONLY the people specified for the current shot; never clone extra background faces."
    )

