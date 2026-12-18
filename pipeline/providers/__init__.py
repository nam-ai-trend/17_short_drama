"""Dual-engine provider routing and validation (Higgsfield vs Google Flow)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pipeline.common import load_config, read_json, write_json

FLOW_PREFIX = "flow:"

DEFAULT_HIGGSFIELD_VIDEO = "seedance_2_0_mini"
DEFAULT_HIGGSFIELD_IMAGE = "nano_banana_2_1"
DEFAULT_FLOW_VIDEO = "flow:omni-1.2-flash"
DEFAULT_FLOW_IMAGE = "flow:nano-3"

FLOW_VIDEO_SPECS: Dict[str, Dict[str, Any]] = {
    "omni-1.2-flash": {
        "id": "flow:omni-1.2-flash",
        "cli_model": "omni-1.2-flash",
        "name": "Flow Omni 1.2 Flash",
        "badge": "Flow 전용 / 3~15초 1초단위 · R2V 최대 7장",
        "credits": "Google Flow",
        "tier": "standard",
        "provider": "flow",
        "durations": list(range(3, 16)),
        "max_end_frame_duration": 10,
        "ref_cap": 7,
        "resolutions": ["360p", "720p"],
        "supports_r2v": True,
    },
}

FLOW_IMAGE_SPECS: Dict[str, Dict[str, Any]] = {
    "nano-3": {
        "id": "flow:nano-3",
        "cli_model": "nano-3",
        "name": "Flow Nano Banana 3",
        "badge": "Flow 기본 / 최대 14장 레퍼런스",
        "credits": "Google Flow",
        "tier": "flagship",
        "provider": "flow",
        "ref_cap": 14,
    },
    "nano-2.1": {
        "id": "flow:nano-2.1",
        "cli_model": "nano-2.1",
        "name": "Flow Nano Banana 2.1",
        "badge": "최대 10장 레퍼런스",
        "credits": "Google Flow",
        "tier": "standard",
        "provider": "flow",
        "ref_cap": 10,
    },
    "nano-pro": {
        "id": "flow:nano-pro",
        "cli_model": "nano-pro",
        "name": "Flow Nano Banana Pro",
        "badge": "고화질 디테일 / 최대 10장 레퍼런스",
        "credits": "Google Flow",
        "tier": "flagship",
        "provider": "flow",
        "ref_cap": 10,
    },
    "nano2-lite": {
        "id": "flow:nano2-lite",
        "cli_model": "nano2-lite",
        "name": "Flow Nano Banana 2 Lite",
        "badge": "경량 시안 / 최대 3장 레퍼런스",
        "credits": "Google Flow",
        "tier": "budget",
        "provider": "flow",
        "ref_cap": 3,
    },
    "imagen4": {
        "id": "flow:imagen4",
        "cli_model": "imagen4",
        "name": "Flow Imagen 4",
        "badge": "실사 스틸 / 최대 3장 레퍼런스",
        "credits": "Google Flow",
        "tier": "standard",
        "provider": "flow",
        "ref_cap": 3,
    },
}

FLOW_VIDEO_MODELS: List[Dict[str, Any]] = list(FLOW_VIDEO_SPECS.values())
FLOW_IMAGE_MODELS: List[Dict[str, Any]] = list(FLOW_IMAGE_SPECS.values())


def is_flow_model(model: Optional[str]) -> bool:
    return bool(model and str(model).strip().startswith(FLOW_PREFIX))


def strip_flow_prefix(model: str) -> str:
    m = str(model or "").strip()
    if m.startswith(FLOW_PREFIX):
        return m[len(FLOW_PREFIX):]
    return m


def get_flow_video_spec(model: str) -> Dict[str, Any]:
    key = strip_flow_prefix(model)
    aliases = {"omni-1.2": "omni-1.2-flash", "omni_1_2_flash": "omni-1.2-flash", "omni_flash": "omni-flash"}
    key = aliases.get(key, key)
    if key not in FLOW_VIDEO_SPECS:
        raise ValueError(f"지원하지 않는 Flow 비디오 모델입니다: {model}")
    return FLOW_VIDEO_SPECS[key]


def get_flow_image_spec(model: str) -> Dict[str, Any]:
    key = strip_flow_prefix(model)
    aliases = {
        "nano3": "nano-3",
        "beluga": "nano-3",
        "beluga_thinking_med": "nano-3",
        "BELUGA_THINKING_MED": "nano-3",
        "nano2": "nano-2.1",
        "nano21": "nano-2.1",
        "nano2.1": "nano-2.1",
    }
    key = aliases.get(key, key)
    if key not in FLOW_IMAGE_SPECS:
        raise ValueError(f"지원하지 않는 Flow 이미지 모델입니다: {model}")
    return FLOW_IMAGE_SPECS[key]


def resolve_provider(
    explicit_provider: Optional[str] = None,
    video_model: Optional[str] = None,
    image_model: Optional[str] = None,
    project_dir: Optional[Path | str] = None,
) -> str:
    """Determine active provider ('higgsfield' or 'flow') consistently."""
    if explicit_provider in ("higgsfield", "flow"):
        return explicit_provider
    if is_flow_model(video_model) or is_flow_model(image_model):
        return "flow"
    if video_model or image_model:
        return "higgsfield"
    if project_dir:
        settings = load_provider_settings(project_dir)
        if settings.get("provider") in ("higgsfield", "flow"):
            return settings["provider"]
    cfg = load_config()
    return cfg.get("provider", "higgsfield")


def validate_provider_pair(
    video_model: Optional[str] = None,
    image_model: Optional[str] = None,
    explicit_provider: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """
    Validate that video_model and image_model belong to the same provider.
    Returns (provider, error_message_or_None).
    """
    v_is_flow = is_flow_model(video_model) if video_model else None
    i_is_flow = is_flow_model(image_model) if image_model else None

    if v_is_flow is not None and i_is_flow is not None and v_is_flow != i_is_flow:
        return (
            "flow" if (v_is_flow or i_is_flow) else "higgsfield",
            f"비디오 모델({video_model})과 이미지 모델({image_model})의 엔진이 서로 다릅니다. 둘 다 Google Flow 또는 둘 다 Higgsfield로 맞춰 주세요.",
        )

    detected = "flow" if (v_is_flow or i_is_flow) else "higgsfield"
    if explicit_provider in ("higgsfield", "flow"):
        if (v_is_flow is not None or i_is_flow is not None) and detected != explicit_provider:
            return (
                explicit_provider,
                f"선택된 엔진({explicit_provider})과 모델({video_model or image_model})이 일치하지 않습니다.",
            )
        return explicit_provider, None

    return detected, None


def provider_settings_path(project_dir: Path | str) -> Path:
    return Path(project_dir) / "provider_settings.json"


def default_provider_settings() -> Dict[str, Any]:
    cfg = load_config()
    flow_cfg = cfg.get("flow", {}) or {}
    provider = cfg.get("provider", "higgsfield")
    return {
        "provider": provider,
        "video_model": flow_cfg.get("video_model", DEFAULT_FLOW_VIDEO)
        if provider == "flow"
        else cfg.get("video", {}).get("model", DEFAULT_HIGGSFIELD_VIDEO),
        "image_model": flow_cfg.get("image_model", DEFAULT_FLOW_IMAGE)
        if provider == "flow"
        else cfg.get("image", {}).get("model", DEFAULT_HIGGSFIELD_IMAGE),
        "flow_profile": flow_cfg.get("profile", ""),
        "flow_project_id": "",
        "upscale_master_2k": bool(flow_cfg.get("upscale_master_2k", False)),
        "remove_watermark": bool(flow_cfg.get("remove_watermark", True)),
        "jitter_seconds": float(flow_cfg.get("jitter_seconds", 2.5)),
        "flow_resolution": flow_cfg.get("resolution", "720p"),
    }


def load_provider_settings(project_dir: Path | str) -> Dict[str, Any]:
    base = default_provider_settings()
    path = provider_settings_path(project_dir)
    if path.is_file():
        try:
            saved = read_json(path)
            if isinstance(saved, dict):
                base.update(saved)
        except Exception:
            pass
    return base


def save_provider_settings(project_dir: Path | str, updates: Dict[str, Any]) -> Dict[str, Any]:
    current = load_provider_settings(project_dir)
    current.update({k: v for k, v in updates.items() if v is not None})
    # Enforce provider consistency on save
    provider = current.get("provider", "higgsfield")
    if provider == "flow":
        if not is_flow_model(current.get("video_model")):
            current["video_model"] = DEFAULT_FLOW_VIDEO
        if not is_flow_model(current.get("image_model")):
            current["image_model"] = DEFAULT_FLOW_IMAGE
    else:
        if is_flow_model(current.get("video_model")):
            current["video_model"] = DEFAULT_HIGGSFIELD_VIDEO
        if is_flow_model(current.get("image_model")):
            current["image_model"] = DEFAULT_HIGGSFIELD_IMAGE
    write_json(provider_settings_path(project_dir), current)
    return current

