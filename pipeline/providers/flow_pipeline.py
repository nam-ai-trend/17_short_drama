"""Google Flow CLI pipeline orchestrator (Stage 2, Stage 4, Stage 5) completely isolated from Higgsfield."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from PIL import Image

from pipeline.common import ensure_dir, read_json, write_json
from pipeline.continuity import ensure_continuity_plan
from pipeline.scene_state import planned_state_context
from pipeline.stage2_assets import (
    character_sheet_manifest_path,
    character_sheet_pending_path,
    prepare_assets,
    slice_project_master_assets,
    validate_master_assets,
    write_character_sheet_manifest,
)
from pipeline.stage4_keyframes import prepare_keyframe_tasks
from pipeline.stage5_higgsfield import (
    extract_previous_end_frame,
    load_continuity_modes,
)
from pipeline.providers import (
    get_flow_image_spec,
    get_flow_video_spec,
    load_provider_settings,
    save_provider_settings,
)
from pipeline.providers.flow_client import (
    build_i2i_cmd,
    build_i2v_cmd,
    build_image_upscale_cmd,
    build_r2v_cmd,
    build_t2i_cmd,
    classify_flow_error,
    ensure_flow_project,
    extract_media_id,
    run_flow_cmd,
    run_flow_with_fallback,
)
from pipeline.providers.flow_prompt_builder import (
    build_flow_state_ref_i2i_prompt,
    build_flow_video_prompt,
    recommend_segment_generation_mode,
    score_shot_for_blocking,
    select_flow_references,
)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_flow_duration(
    video_model: str,
    duration: Any,
    segment_id: str,
    *,
    has_end_frame: bool = False,
) -> int:
    """Validate segment duration against Flow video model constraints before any billable call."""
    spec = get_flow_video_spec(video_model)
    allowed = spec["durations"]
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or int(duration) != duration:
        raise ValueError(f"{segment_id}: Flow 영상 길이는 정수여야 합니다 (현재: {duration}).")
    val = int(duration)
    if has_end_frame and val > spec.get("max_end_frame_duration", max(allowed)):
        raise ValueError(
            f"{segment_id}: {spec['name']}에서 --end-frame 사용 시 최대 {spec['max_end_frame_duration']}초까지만 지원합니다 (현재: {val}초)."
        )
    if val not in allowed:
        raise ValueError(
            f"{segment_id}: {spec['name']}은(는) {allowed}초만 지원합니다 (현재: {val}초). "
            "3~15초 가변 길이를 쓰려면 Flow Omni 1.2 Flash를 선택하거나 브레이크다운 길이를 조정해 주세요."
        )
    return val


def flow_generation_modes_path(project_dir: Union[str, Path], episode_id: str = "EP001") -> Path:
    return Path(project_dir) / "episodes" / episode_id / "flow_generation_modes.json"


def load_flow_generation_modes(project_dir: Union[str, Path], episode_id: str = "EP001") -> Dict[str, str]:
    p = flow_generation_modes_path(project_dir, episode_id)
    if p.is_file():
        try:
            data = read_json(p)
            if isinstance(data, dict):
                return {k: v for k, v in data.items() if v in ("i2v", "r2v")}
        except Exception:
            pass
    return {}


def save_flow_generation_modes(
    project_dir: Union[str, Path],
    episode_id: str,
    updates: Dict[str, Optional[str]],
) -> Dict[str, str]:
    current = load_flow_generation_modes(project_dir, episode_id)
    for seg_id, mode in updates.items():
        if mode in ("i2v", "r2v"):
            current[seg_id] = mode
        elif mode in ("", "auto", None):
            current.pop(seg_id, None)
    write_json(flow_generation_modes_path(project_dir, episode_id), current)
    return current


def _maybe_remove_watermark(media_path: Path, log_fn: Optional[Callable[[str], None]] = None) -> None:
    """Optional post-processing using the installed `cut-mark` script (supports both video and image)."""
    cut_mark_script = Path.home() / ".gemini" / "config" / "skills" / "cut-mark" / "scripts" / "remove_watermark.py"
    if not cut_mark_script.is_file():
        if log_fn:
            log_fn("ℹ️ cut-mark 스크립트를 찾지 못해 워터마크 제거를 건너뜁니다.")
        return
    import subprocess
    import sys

    ext = media_path.suffix or ".mp4"
    backup_path = media_path.with_suffix(f".raw{ext}")
    if not backup_path.exists():
        shutil.copy2(media_path, backup_path)
    tmp_out = media_path.with_suffix(f".clean{ext}")
    res = subprocess.run(
        [sys.executable, str(cut_mark_script), str(media_path), "-o", str(tmp_out)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 0:
        os.replace(tmp_out, media_path)
        if log_fn:
            log_fn(f"✨ {media_path.name} Flow 워터마크 제거 완료 (원본 보존: {backup_path.name})")
    else:
        if tmp_out.exists():
            tmp_out.unlink()
        if log_fn:
            log_fn(f"⚠️ {media_path.name} 워터마크 제거 실패 — 원본 파일을 유지합니다.")


def _normalize_saved_png(path: Path) -> None:
    with Image.open(path) as img:
        img.load()
        img.convert("RGB").save(path, format="PNG")


def _image_sharpness_score(path: Path) -> float:
    """Compute a fast edge-energy sharpness score using Pillow (returns 0.0 for black/flat frames)."""
    from PIL import ImageFilter, ImageStat
    try:
        with Image.open(path) as img:
            gray = img.convert("L")
            base_std = ImageStat.Stat(gray).stddev[0]
            if base_std < 10.0:
                return 0.0
            edges = gray.filter(ImageFilter.FIND_EDGES)
            return float(ImageStat.Stat(edges).var[0])
    except Exception:
        return 0.0


def extract_best_blocking_anchor(
    project_dir: Union[str, Path],
    episode_id: str,
    segments: List[Dict[str, Any]],
    current_index: int,
    *,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Optional[Path]:
    """
    Find the highest-scoring wide/multi-character shot among preceding completed takes
    in the SAME location (1-person close-ups score 0 and are strictly excluded),
    extract 3 midpoint candidate frames via ffmpeg, and keep the sharpest frame
    as `keyframes/blocking_anchors/<location>.png`.
    """
    import re
    import subprocess
    from pipeline.common import resolve_binary

    if current_index <= 0:
        return None
    curr_loc = segments[current_index].get("location")
    if not curr_loc:
        return None

    ep_dir = Path(project_dir) / "episodes" / episode_id
    takes_dir = ep_dir / "takes"
    best: Optional[Tuple[int, int, Path, float, float]] = None  # (score, seg_idx, take_path, t_start, t_end)

    for prev_idx in range(current_index - 1, -1, -1):
        prev_seg = segments[prev_idx]
        if prev_seg.get("location") != curr_loc:
            continue
        take_path = takes_dir / f"{prev_seg['id']}_take01.mp4"
        if not take_path.is_file() or take_path.stat().st_size == 0:
            continue
        seg_dur = float(prev_seg.get("duration") or 8.0)
        for shot in prev_seg.get("shots") or []:
            score = score_shot_for_blocking(shot)
            if score < 15:
                continue
            m = re.search(r"(\d+(?:\.\d+)?)\s*[-~–]\s*(\d+(?:\.\d+)?)", str(shot.get("time") or ""))
            t0 = float(m.group(1)) if m else 0.0
            t1 = float(m.group(2)) if m else seg_dur
            t1 = min(t1, seg_dur)
            if t1 <= t0 + 0.4:
                continue
            cand = (score, prev_idx, take_path, t0, t1)
            if best is None or (cand[0], cand[1]) > (best[0], best[1]):
                best = cand

    if best is None:
        return None

    score, src_idx, take_path, t0, t1 = best
    out_dir = ensure_dir(ep_dir / "keyframes" / "blocking_anchors")
    anchor_path = out_dir / f"{curr_loc}.png"
    manifest_path = out_dir / f"{curr_loc}.json"
    src_hash = _file_sha256(take_path)
    if anchor_path.is_file() and anchor_path.stat().st_size > 0 and manifest_path.is_file():
        try:
            meta = read_json(manifest_path)
            if meta.get("source_sha256") == src_hash and meta.get("score") == score:
                return anchor_path
        except Exception:
            pass

    # Sample 3 interior timestamps avoiding 0.5s transition blur at shot edges
    pad = min(0.5, (t1 - t0) * 0.2)
    span_start, span_end = t0 + pad, max(t0 + pad + 0.1, t1 - pad)
    sample_times = [
        span_start + (span_end - span_start) * frac
        for frac in (0.25, 0.5, 0.75)
    ]

    ffmpeg_bin = resolve_binary("ffmpeg")
    best_frame: Optional[Tuple[float, Path]] = None
    tmp_files: List[Path] = []
    try:
        for i, ts in enumerate(sample_times):
            tmp_p = out_dir / f"_cand_{curr_loc}_{i}.png"
            tmp_files.append(tmp_p)
            res = subprocess.run(
                [ffmpeg_bin, "-y", "-ss", f"{ts:.2f}", "-i", str(take_path), "-vframes", "1", str(tmp_p)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if res.returncode == 0 and tmp_p.is_file() and tmp_p.stat().st_size > 0:
                sharp = _image_sharpness_score(tmp_p)
                if sharp > 0 and (best_frame is None or sharp > best_frame[0]):
                    best_frame = (sharp, tmp_p)
        if best_frame is None:
            return None
        _normalize_saved_png(best_frame[1])
        os.replace(best_frame[1], anchor_path)
        write_json(manifest_path, {
            "location": curr_loc,
            "source_segment": segments[src_idx]["id"],
            "source_sha256": src_hash,
            "score": score,
            "sharpness": round(best_frame[0], 2),
        })
        if log_fn:
            log_fn(f"🧭 공간 배치 앵커 자동 추출 완료: {segments[src_idx]['id']} ({t0:.1f}~{t1:.1f}s, score={score}) → {anchor_path.name}")
        return anchor_path
    finally:
        for tp in tmp_files:
            if tp.exists():
                tp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Stage 2: Flow Master Sheets (t2i + optional 2K upscale + Smart Slicing)
# ---------------------------------------------------------------------------

def run_flow_stage2_assets(
    project_dir: Union[str, Path],
    project_name: str,
    *,
    image_model: str = "flow:nano-3",
    skip_existing: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    proj_dir = Path(project_dir)
    settings = load_provider_settings(proj_dir)
    profile = settings.get("flow_profile") or None
    jitter = float(settings.get("jitter_seconds", 2.5))
    upscale_2k = bool(settings.get("upscale_master_2k", False))
    img_spec = get_flow_image_spec(image_model)

    bible_file = proj_dir / "bible.json"
    if bible_file.exists():
        prepare_assets(proj_dir, read_json(bible_file))
    plan_file = proj_dir / "assets" / "master_sheets_plan.json"
    if not plan_file.is_file():
        raise RuntimeError("마스터 시트 계획(master_sheets_plan.json)을 찾을 수 없습니다.")

    save_provider_settings(proj_dir, {"provider": "flow"})

    plan = read_json(plan_file)
    flattened: List[Tuple[str, Dict[str, Any]]] = []
    for category, meta in plan.items():
        pages = meta.get("pages") or [meta]
        if (
            category == "characters"
            and skip_existing
            and Path(meta["target_path"]).is_file()
            and not character_sheet_manifest_path(meta["target_path"]).exists()
        ):
            pages = [meta]
        flattened.extend((category, page) for page in pages)

    total = len(flattened)
    for idx, (cat, sheet_meta) in enumerate(flattened, 1):
        target_path = Path(sheet_meta["target_path"])
        ensure_dir(target_path.parent)
        if skip_existing and target_path.exists() and target_path.stat().st_size > 0:
            if log_fn:
                log_fn(f"⏭️ [{idx}/{total}] {target_path.name} 이미 존재하여 건너뜁니다.")
            continue

        if progress_fn:
            progress_fn(int((idx / max(total, 1)) * 85), f"Flow 마스터 시트 생성 중 ({idx}/{total}): {cat}")
        if log_fn:
            log_fn(f"🎨 [{idx}/{total}] Google Flow {img_spec['name']}로 '{cat}' 16:9 마스터 시트 생성 시작...")

        with tempfile.NamedTemporaryFile(dir=target_path.parent, suffix=".png", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            res = run_flow_with_fallback(
                lambda prof, pid: build_t2i_cmd(
                    sheet_meta["prompt"],
                    tmp_path,
                    model=img_spec["cli_model"],
                    aspect="16:9",
                    project_id=pid,
                    profile=prof,
                ),
                proj_dir,
                project_name,
                configured_profile=profile,
                jitter_seconds=jitter,
                log_fn=log_fn,
                runner=run_flow_cmd,
            )
            if res["returncode"] != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                raise RuntimeError(f"{target_path.name} Flow 마스터 시트 생성 실패: {classify_flow_error(res['stdout'], res['returncode'])}")
            used_profile = res.get("profile") or profile
            used_project_id = res.get("project_id") or None
            if used_project_id:
                save_provider_settings(proj_dir, {"provider": "flow", "flow_project_id": used_project_id})

            # Optional 2K upscale for dense sheets (especially 3+ characters)
            media_id = extract_media_id(res["json"])
            need_upscale = upscale_2k and media_id and (
                cat == "characters" or len(sheet_meta.get("item_ids") or []) >= 3
            )
            if need_upscale and media_id:
                if log_fn:
                    log_fn(f"🔍 {target_path.name} 2K 업스케일 요청 중 (media_id={media_id})...")
                up_dir = ensure_dir(target_path.parent / "_upscale_tmp")
                up_cmd = build_image_upscale_cmd(
                    media_id, up_dir, scale="2k", project_id=used_project_id, profile=used_profile
                )
                up_res = run_flow_cmd(up_cmd, profile=used_profile, jitter_seconds=1.0, log_fn=log_fn)
                if up_res["returncode"] == 0:
                    upscaled_files = sorted(up_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
                    if upscaled_files:
                        shutil.move(str(upscaled_files[0]), str(tmp_path))
                        if log_fn:
                            log_fn(f"✅ {target_path.name} 2K 업스케일 적용 완료!")
                shutil.rmtree(up_dir, ignore_errors=True)

            _normalize_saved_png(tmp_path)
            if bool(settings.get("remove_watermark", True)):
                _maybe_remove_watermark(tmp_path, log_fn=log_fn)
            if cat == "characters":
                character_sheet_pending_path(target_path).write_text("pending", encoding="utf-8")
            os.replace(tmp_path, target_path)
            if cat == "characters":
                write_character_sheet_manifest(target_path, sheet_meta.get("item_ids", []))
                character_sheet_pending_path(target_path).unlink(missing_ok=True)
            if log_fn:
                log_fn(f"✅ {target_path.name} 저장 완료!")
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    # Smart Slicing (shared 100% with Higgsfield pipeline)
    if progress_fn:
        progress_fn(92, "마스터 시트 스마트 슬라이싱 중...")
    bible = read_json(bible_file)
    for a_type in ("characters", "scenes", "props"):
        if bible.get(a_type):
            slice_project_master_assets(proj_dir, bible, a_type)
            if log_fn:
                log_fn(f"  ✅ {a_type} 슬라이싱 및 고해상도 face.png 추출 완료")
    validate_master_assets(proj_dir)
    if progress_fn:
        progress_fn(100, "Flow 마스터 시트 및 슬라이싱 완료")
    return {"success": True, "flow_project_id": flow_project_id, "sheets": total}


# ---------------------------------------------------------------------------
# Stage 4: Flow Keyframes (i2i for I2V keyframe segments; auto-skip R2V / linked)
# ---------------------------------------------------------------------------

def run_flow_single_keyframe(
    project_dir: Union[str, Path],
    project_name: str,
    episode_id: str,
    segment_id: str,
    *,
    image_model: str = "flow:nano-3",
    video_model: str = "flow:omni-1.2-flash",
    log_fn: Optional[Callable[[str], None]] = None,
) -> Path:
    proj_dir = Path(project_dir)
    settings = load_provider_settings(proj_dir)
    profile = settings.get("flow_profile") or None
    jitter = float(settings.get("jitter_seconds", 2.5))
    img_spec = get_flow_image_spec(image_model)

    validate_master_assets(proj_dir, episode_id=episode_id)
    tasks = prepare_keyframe_tasks(proj_dir, episode_id)
    task = next((t for t in tasks if t.get("segment_id") == segment_id), None)
    if not task:
        raise ValueError(f"{segment_id} 키프레임 작업 정보를 찾을 수 없습니다.")

    refs = [Path(p) for p in task.get("image_references", []) if Path(p).is_file()][: img_spec["ref_cap"]]
    target_kf_path = ensure_dir(proj_dir / "episodes" / episode_id / "keyframes") / f"{segment_id}.png"

    if log_fn:
        log_fn(f"🖼️ Google Flow {img_spec['name']}로 {segment_id} 키프레임 생성 (refs={len(refs)}/{img_spec['ref_cap']})...")
    if refs:
        cmd_builder = lambda prof, pid: build_i2i_cmd(
            task["prompt"],
            refs,
            target_kf_path,
            model=img_spec["cli_model"],
            aspect="9:16",
            project_id=pid,
            profile=prof,
        )
    else:
        cmd_builder = lambda prof, pid: build_t2i_cmd(
            task["prompt"],
            target_kf_path,
            model=img_spec["cli_model"],
            aspect="9:16",
            project_id=pid,
            profile=prof,
        )
    res = run_flow_with_fallback(
        cmd_builder,
        proj_dir,
        project_name,
        configured_profile=profile,
        jitter_seconds=jitter,
        log_fn=log_fn,
        runner=run_flow_cmd,
    )
    if res["returncode"] != 0 or not target_kf_path.is_file() or target_kf_path.stat().st_size == 0:
        raise RuntimeError(f"{segment_id} Flow 키프레임 생성 실패: {classify_flow_error(res['stdout'], res['returncode'])}")
    if res.get("project_id"):
        save_provider_settings(proj_dir, {"provider": "flow", "flow_project_id": res["project_id"]})
    _normalize_saved_png(target_kf_path)
    if bool(settings.get("remove_watermark", True)):
        _maybe_remove_watermark(target_kf_path, log_fn=log_fn)
    return target_kf_path


def run_flow_stage4_keyframes(
    project_dir: Union[str, Path],
    project_name: str,
    episode_id: str = "EP001",
    *,
    image_model: str = "flow:nano-3",
    video_model: str = "flow:omni-1.2-flash",
    skip_existing: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    proj_dir = Path(project_dir)
    validate_master_assets(proj_dir, episode_id=episode_id)
    plan = ensure_continuity_plan(proj_dir, episode_id, log_fn=log_fn)
    continuity_modes = load_continuity_modes(proj_dir, episode_id)
    gen_modes = load_flow_generation_modes(proj_dir, episode_id)
    breakdown = read_json(proj_dir / "episodes" / episode_id / "breakdown.json")
    seg_map = {s["id"]: s for s in breakdown.get("segments", [])}
    tasks = prepare_keyframe_tasks(proj_dir, episode_id)

    generated = 0
    skipped_r2v = 0
    skipped_linked = 0
    total = len(tasks)

    for idx, task in enumerate(tasks):
        seg_id = task["segment_id"]
        c_mode = continuity_modes.get(seg_id, plan["decisions"].get(seg_id, {}).get("mode", "keyframe")) if idx else "keyframe"
        g_mode = recommend_segment_generation_mode(seg_map.get(seg_id, {"id": seg_id}), c_mode, video_model, gen_modes.get(seg_id))
        target_kf = proj_dir / "episodes" / episode_id / "keyframes" / f"{seg_id}.png"

        if progress_fn:
            progress_fn(int(((idx + 1) / max(total, 1)) * 90), f"Flow 이미지 단계 ({idx + 1}/{total}): {seg_id}")

        if c_mode in ("previous_frame", "state_reference"):
            skipped_linked += 1
            if log_fn:
                msg = "직전 끝 프레임 I2V 연결" if c_mode == "previous_frame" else "영상 단계 2단계 상태 합성(i2i→i2v)"
                log_fn(f"🔗 [{idx + 1}/{total}] {seg_id}: {msg} — 키프레임 생성 생략.")
            continue
        if g_mode == "r2v":
            skipped_r2v += 1
            if log_fn:
                log_fn(f"🎬 [{idx + 1}/{total}] {seg_id}: Flow R2V 멀티샷 직결 모드 — 키프레임 생성 생략.")
            continue
        if skip_existing and target_kf.is_file() and target_kf.stat().st_size > 0:
            if log_fn:
                log_fn(f"⏭️ [{idx + 1}/{total}] {target_kf.name} 이미 존재하여 건너뜁니다.")
            continue

        run_flow_single_keyframe(
            proj_dir, project_name, episode_id, seg_id,
            image_model=image_model, video_model=video_model, log_fn=log_fn,
        )
        generated += 1

    if progress_fn:
        progress_fn(100, "Flow 이미지 단계 완료")
    if log_fn:
        log_fn(f"🎉 Flow 이미지 단계 완료: 키프레임 생성 {generated}장, R2V 직결 생략 {skipped_r2v}씬, 연속 연결 대기 {skipped_linked}씬.")
    return {"generated": generated, "skipped_r2v": skipped_r2v, "skipped_linked": skipped_linked}


# ---------------------------------------------------------------------------
# Stage 5: 2-Step State Reference i2i (Hash-Cached) + Flow Video Takes (i2v / r2v)
# ---------------------------------------------------------------------------

def _match_exposure_to_reference(
    target_path: Path,
    ref_path: Path,
    log_fn: Optional[Callable[[str], None]] = None,
) -> None:
    """Gently align a newly generated i2i keyframe's mean luma to the previous final frame to prevent cut flicker."""
    try:
        from PIL import ImageEnhance, ImageStat
        with Image.open(ref_path) as im_ref, Image.open(target_path) as im_tgt:
            ref_luma = float(ImageStat.Stat(im_ref.convert("L")).mean[0])
            tgt_luma = float(ImageStat.Stat(im_tgt.convert("L")).mean[0])
            if tgt_luma < 5.0 or abs(tgt_luma - ref_luma) <= 6.0:
                return
            factor = max(0.72, min(1.35, ref_luma / tgt_luma))
            adjusted = ImageEnhance.Brightness(im_tgt.convert("RGB")).enhance(factor)
            adjusted.save(target_path, format="PNG")
            if log_fn:
                log_fn(f"💡 노출 자동 매칭 보정: {target_path.name} (luma {tgt_luma:.1f} → {ref_luma:.1f}, factor={factor:.2f})")
    except Exception:
        pass


def render_flow_state_reference_image(
    project_dir: Union[str, Path],
    project_name: str,
    episode_id: str,
    keyframe_task: Dict[str, Any],
    previous_id: str,
    *,
    image_model: str = "flow:nano-3",
    flow_project_id: Optional[str] = None,
    profile: Optional[str] = None,
    jitter: float = 2.5,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Path:
    """
    Step 1 of Flow's 2-step `state_reference` pipeline:
    Combine `[current scene refs] + [actual final frame of previous take]` via `flow image i2i`
    with SHA-256 fingerprint caching.
    """
    proj_dir = Path(project_dir)
    ep_dir = proj_dir / "episodes" / episode_id
    seg_id = keyframe_task["segment_id"]
    prev_take = ep_dir / "takes" / f"{previous_id}_take01.mp4"
    if not prev_take.is_file() or prev_take.stat().st_size == 0:
        raise RuntimeError(f"{seg_id}: 이전 영상 {previous_id}이 없어 Flow 2단계 상태 참고 이미지를 만들 수 없습니다.")

    img_spec = get_flow_image_spec(image_model)
    max_scene_refs = max(1, img_spec["ref_cap"] - 1)  # Reserve 1 slot for previous_end_frame
    refs = [Path(p) for p in keyframe_task.get("image_references", []) if Path(p).is_file()][:max_scene_refs]

    prev_digest = _file_sha256(prev_take)
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "engine": "flow",
                "previous": prev_digest,
                "prompt": keyframe_task["prompt"],
                "refs": [(str(p), _file_sha256(p)) for p in refs],
                "model": img_spec["cli_model"],
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    out_dir = ensure_dir(ep_dir / "keyframes" / "state_reference_flow")
    target = out_dir / f"{seg_id}_from_{previous_id}.png"
    manifest = out_dir / f"{seg_id}_from_{previous_id}.json"

    if target.is_file() and target.stat().st_size > 0 and manifest.is_file():
        try:
            if read_json(manifest).get("fingerprint") == fingerprint:
                with Image.open(target) as im:
                    im.verify()
                if log_fn:
                    log_fn(f"♻️ {seg_id}: Flow 2단계 상태 합성 이미지 캐시 적중 ({target.name})")
                return target
        except Exception:
            pass

    prev_frame = extract_previous_end_frame(proj_dir, episode_id, seg_id, previous_id)
    all_refs = refs + [prev_frame]
    i2i_prompt = build_flow_state_ref_i2i_prompt(keyframe_task["prompt"], len(all_refs))

    if log_fn:
        log_fn(f"🎨 {seg_id}: Flow 2단계 상태 합성(i2i) 생성 중 (refs={len(all_refs)}, 이전 끝프레임 포함)...")
    res = run_flow_with_fallback(
        lambda prof, pid: build_i2i_cmd(
            i2i_prompt,
            all_refs,
            target,
            model=img_spec["cli_model"],
            aspect="9:16",
            project_id=pid or flow_project_id,
            profile=prof,
        ),
        proj_dir,
        project_name,
        configured_profile=profile,
        jitter_seconds=jitter,
        log_fn=log_fn,
        use_project=flow_project_id is None and run_flow_cmd.__module__ == "pipeline.providers.flow_client",
        runner=run_flow_cmd,
    )
    if res["returncode"] != 0 or not target.is_file() or target.stat().st_size == 0:
        raise RuntimeError(f"{seg_id} Flow 상태 합성 이미지 생성 실패: {classify_flow_error(res['stdout'], res['returncode'])}")
    _normalize_saved_png(target)
    if bool(load_provider_settings(proj_dir).get("remove_watermark", True)):
        _maybe_remove_watermark(target, log_fn=log_fn)
    _match_exposure_to_reference(target, prev_frame, log_fn=log_fn)
    write_json(manifest, {
        "fingerprint": fingerprint,
        "previous_segment_id": previous_id,
        "image_model": image_model,
    })
    return target


def run_flow_single_take(
    project_dir: Union[str, Path],
    project_name: str,
    episode_id: str,
    segment_id: str,
    *,
    video_model: str = "flow:omni-1.2-flash",
    image_model: str = "flow:nano-3",
    log_fn: Optional[Callable[[str], None]] = None,
) -> Path:
    proj_dir = Path(project_dir)
    ep_dir = proj_dir / "episodes" / episode_id
    takes_dir = ensure_dir(ep_dir / "takes")
    settings = load_provider_settings(proj_dir)
    profile = settings.get("flow_profile") or None
    jitter = float(settings.get("jitter_seconds", 2.5))
    resolution = settings.get("flow_resolution") or "720p"
    remove_wm = bool(settings.get("remove_watermark", True))

    vid_spec = get_flow_video_spec(video_model)
    breakdown = read_json(ep_dir / "breakdown.json")
    segments = breakdown.get("segments", [])
    seg_index = next((i for i, s in enumerate(segments) if s.get("id") == segment_id), None)
    if seg_index is None:
        raise ValueError(f"{segment_id} 세그먼트를 breakdown.json에서 찾을 수 없습니다.")
    segment = segments[seg_index]

    duration = validate_flow_duration(video_model, segment.get("duration", 8), segment_id)
    plan = ensure_continuity_plan(proj_dir, episode_id, log_fn=log_fn)
    c_modes = load_continuity_modes(proj_dir, episode_id)
    g_modes = load_flow_generation_modes(proj_dir, episode_id)
    c_mode = c_modes.get(segment_id, plan["decisions"].get(segment_id, {}).get("mode", "keyframe")) if seg_index else "keyframe"
    prev_seg = segments[seg_index - 1] if seg_index else None
    g_mode = recommend_segment_generation_mode(
        segment, c_mode, video_model, g_modes.get(segment_id), previous_segment=prev_seg
    )

    save_provider_settings(proj_dir, {"provider": "flow"})

    bible = read_json(proj_dir / "bible.json") if (proj_dir / "bible.json").is_file() else {}
    names = {c["id"]: c.get("name", c["id"]) for c in bible.get("characters", []) if isinstance(c, dict) and c.get("id")}
    cont_ctx = planned_state_context(segments[seg_index - 1] if seg_index else None, segment, names)

    target_take = takes_dir / f"{segment_id}_take01.mp4"

    if g_mode == "r2v":
        blocking_anchor = extract_best_blocking_anchor(proj_dir, episode_id, segments, seg_index, log_fn=log_fn)
        base_ref_cap = vid_spec["ref_cap"] - (1 if blocking_anchor else 0)
        refs_meta = select_flow_references(proj_dir, segment, max_refs=max(1, base_ref_cap), prefer_single_sheet_per_char=True)
        if blocking_anchor and len(refs_meta) < vid_spec["ref_cap"]:
            loc_id = str(segment.get("location") or "scene")
            refs_meta.append({
                "kind": "blocking_anchor",
                "id": loc_id,
                "name": loc_id,
                "path": blocking_anchor,
            })
        if not refs_meta:
            raise RuntimeError(f"{segment_id}: R2V 생성에 필요한 마스터 에셋 레퍼런스가 없습니다. 2단계 마스터 시트를 먼저 생성해 주세요.")
        prompt = build_flow_video_prompt(
            proj_dir, segment, generation_mode="r2v", continuity_mode=c_mode, references=refs_meta, continuity_context=cont_ctx
        )
        if log_fn:
            log_fn(f"🎥 Google Flow {vid_spec['name']} R2V 렌더링: {segment_id} ({duration}초, refs={len(refs_meta)}/{vid_spec['ref_cap']})")
        cmd_builder = lambda prof, pid: build_r2v_cmd(
            prompt,
            [r["path"] for r in refs_meta],
            target_take,
            model=vid_spec["cli_model"],
            aspect="9:16",
            duration=duration,
            resolution=resolution if resolution in vid_spec["resolutions"] else None,
            project_id=pid,
            profile=prof,
        )
    else:
        # I2V path: resolve initial frame by continuity mode
        if c_mode == "previous_frame":
            previous_id = segments[seg_index - 1]["id"]
            init_frame = extract_previous_end_frame(proj_dir, episode_id, segment_id, previous_id)
        elif c_mode == "state_reference":
            previous_id = segments[seg_index - 1]["id"]
            kf_tasks = prepare_keyframe_tasks(proj_dir, episode_id)
            kf_task = next((t for t in kf_tasks if t["segment_id"] == segment_id), None)
            if not kf_task:
                raise RuntimeError(f"{segment_id}: state_reference 키프레임 계획 정보를 찾을 수 없습니다.")
            init_frame = render_flow_state_reference_image(
                proj_dir, project_name, episode_id, kf_task, previous_id,
                image_model=image_model, profile=profile, jitter=jitter, log_fn=log_fn,
            )
        else:
            init_frame = ep_dir / "keyframes" / f"{segment_id}.png"
            if not init_frame.is_file() or init_frame.stat().st_size == 0:
                raise RuntimeError(f"{segment_id} 키프레임({init_frame.name})이 없습니다. 먼저 4단계 키프레임을 생성하거나 R2V 모드로 전환해 주세요.")

        prompt = build_flow_video_prompt(
            proj_dir, segment, generation_mode="i2v", continuity_mode=c_mode, continuity_context=cont_ctx
        )
        if log_fn:
            log_fn(f"🎥 Google Flow {vid_spec['name']} I2V 렌더링: {segment_id} ({duration}초, mode={c_mode}, frame={init_frame.name})")
        cmd_builder = lambda prof, pid: build_i2v_cmd(
            init_frame,
            prompt,
            target_take,
            model=vid_spec["cli_model"],
            aspect="9:16",
            duration=duration,
            resolution=resolution if resolution in vid_spec["resolutions"] else None,
            project_id=pid,
            profile=prof,
        )

    res = run_flow_with_fallback(
        cmd_builder,
        proj_dir,
        project_name,
        configured_profile=profile,
        jitter_seconds=jitter,
        timeout=1200,
        log_fn=log_fn,
        runner=run_flow_cmd,
    )
    if res["returncode"] != 0 or not target_take.is_file() or target_take.stat().st_size == 0:
        raise RuntimeError(f"{segment_id} Flow 영상 생성 실패: {classify_flow_error(res['stdout'], res['returncode'])}")
    if res.get("project_id"):
        save_provider_settings(proj_dir, {"provider": "flow", "flow_project_id": res["project_id"]})

    if remove_wm:
        _maybe_remove_watermark(target_take, log_fn=log_fn)

    return target_take


def run_flow_stage5_takes(
    project_dir: Union[str, Path],
    project_name: str,
    episode_id: str = "EP001",
    *,
    video_model: str = "flow:omni-1.2-flash",
    image_model: str = "flow:nano-3",
    skip_existing: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    """Execute all Flow video takes sequentially, run STT review, and assemble Stage 6 final cut."""
    from pipeline.stage6_cut import build_final_cut, review_single_take

    proj_dir = Path(project_dir)
    ep_dir = proj_dir / "episodes" / episode_id
    takes_dir = ensure_dir(ep_dir / "takes")
    breakdown = read_json(ep_dir / "breakdown.json")
    segments = breakdown.get("segments", [])
    if not segments:
        raise RuntimeError("breakdown.json에 세그먼트가 없습니다.")

    # Pre-validate ALL segment durations BEFORE spending any credits
    for seg in segments:
        validate_flow_duration(video_model, seg.get("duration", 8), seg["id"])

    plan = ensure_continuity_plan(proj_dir, episode_id, log_fn=log_fn)
    c_modes = load_continuity_modes(proj_dir, episode_id)
    for seg_id, dec in plan.get("decisions", {}).items():
        if dec.get("mode") == "needs_review" and seg_id not in c_modes:
            raise RuntimeError(f"{seg_id}: 장면 연결 방식이 확정되지 않았습니다(needs_review). 대시보드에서 연결 방식을 선택한 뒤 진행해 주세요.")

    total = len(segments)
    rendered = 0
    skipped = 0
    for idx, seg in enumerate(segments, 1):
        seg_id = seg["id"]
        target_take = takes_dir / f"{seg_id}_take01.mp4"
        if skip_existing and target_take.is_file() and target_take.stat().st_size > 0:
            skipped += 1
            if progress_fn:
                progress_fn(int((idx / total) * 85), f"Flow 영상 건너뜀 ({idx}/{total}): {seg_id}")
            if log_fn:
                log_fn(f"⏭️ [{idx}/{total}] {target_take.name} 이미 생성됨 — 건너뜁니다.")
            continue

        if progress_fn:
            progress_fn(int((idx / total) * 85), f"Flow 비디오 렌더링 중 ({idx}/{total}): {seg_id}")
        run_flow_single_take(
            proj_dir, project_name, episode_id, seg_id,
            video_model=video_model, image_model=image_model, log_fn=log_fn,
        )
        rendered += 1

        if progress_fn:
            progress_fn(int((idx / total) * 85), f"{seg_id} 대사 STT 검수 중...")
        review = review_single_take(proj_dir, episode_id, seg_id)
        if review and review.get("needs_review") and log_fn:
            detail = "영상 끝 발화 잘림 의심" if review.get("end_cut_risk") else ("STT 실행 실패" if review.get("stt_error") else "대본과 발화 차이")
            log_fn(f"⚠️ {seg_id} 대사 확인 필요: {detail}.")
        elif review and log_fn:
            log_fn(f"✅ {seg_id} 대사 STT 비교 완료.")

    if progress_fn:
        progress_fn(92, "최종 컷 자동 합성 및 QA 리포트 생성 중 (FFmpeg 24fps)...")
    cut_res = build_final_cut(proj_dir, episode_id, burn_subtitles=True)
    if not cut_res.get("success"):
        raise RuntimeError(f"최종 컷 합성 실패: {cut_res.get('error', '알 수 없는 오류')}")
    qa_report = cut_res.get("qa_report") or {}
    if log_fn:
        speed_val = cut_res.get("playback_speed", 1.0)
        log_fn(f"⚡ 적용 배속: {speed_val:.2f}x (피치 유지 atempo + 자막 싱크)")
        failures = qa_report.get("dialogue_failures") or []
        if failures:
            bad_ids = ", ".join(f"{f['segment_id']}({f['similarity']:.2f})" for f in failures)
            log_fn(f"⚠️ [QA 경고] 대사 누락/짤림 의심 씬 발견: {bad_ids} — cut/qa_report.json 확인 필수!")
        else:
            log_fn("✅ [QA 통과] 전 씬 대사 발화 STT 일치도 정상 (0.85+).")
        luma_failures = qa_report.get("luminance_failures") or []
        if luma_failures:
            bad_luma = ", ".join(f"{f['from_seg']}→{f['to_seg']}(Δ{f['delta_luma']:+.1f})" for f in luma_failures)
            log_fn(f"⚠️ [QA 경고] 컷 경계 밝기 급변 감지: {bad_luma} — cut/qa_report.json 확인 필수!")
        else:
            log_fn("✅ [QA 통과] 컷 경계 밝기/노출 일관성 정상 (|ΔLuma| ≤ 18).")
        if qa_report.get("continuity_grid_path"):
            log_fn(f"🖼️ [QA 시각 그리드] {qa_report['continuity_grid_path']}")
        log_fn(f"🎉 Flow 최종 컷 완성: {cut_res.get('final_cut_path')}")
    if progress_fn:
        progress_fn(100, "Flow 전체 영상 렌더링 및 24fps 최종 컷 완료")
    return {
        "rendered": rendered,
        "skipped": skipped,
        "final_cut_path": cut_res.get("final_cut_path"),
        "qa_report": qa_report,
    }

