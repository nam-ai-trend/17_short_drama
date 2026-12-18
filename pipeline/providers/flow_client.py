"""Low-level Google Flow CLI (gflow-cli) wrapper with profile locking and defensive JSON parsing."""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from pipeline.common import get_env_setting, read_json, write_json

_PROFILE_LOCKS: Dict[str, threading.Lock] = {}
_PROFILE_LOCKS_GUARD = threading.Lock()
_LAST_CALL_TIME: Dict[str, float] = {}
_EXHAUSTED_PROFILES: Dict[str, float] = {}
_EXHAUSTED_TTL_SECONDS = 600.0
_AUTH_PROFILES_CACHE: Dict[str, Any] = {"ts": 0.0, "profiles": []}
_AUTH_PROFILES_TTL_SECONDS = 60.0

CREDIT_EXHAUSTED_KEYWORDS = (
    "insufficient credit",
    "insufficient_credits",
    "not enough credit",
    "out of credit",
    "no credits",
    "0 credits",
    "credit balance",
    "credits exhausted",
    "quota exceeded",
    "크레딧",
)


def resolve_flow_binary(configured: Optional[str] = None) -> str:
    """Locate the installed `flow` / `gflow` CLI binary."""
    if configured and Path(configured).is_file():
        return str(configured)
    for name in ("flow", "gflow"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path.home() / ".local" / "bin" / "flow",
        Path.home() / ".local" / "bin" / "gflow",
        Path("/opt/homebrew/bin/flow"),
        Path("/usr/local/bin/flow"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return configured or "flow"


def _get_profile_lock(profile: Optional[str]) -> threading.Lock:
    key = profile or "__default__"
    with _PROFILE_LOCKS_GUARD:
        if key not in _PROFILE_LOCKS:
            _PROFILE_LOCKS[key] = threading.Lock()
        return _PROFILE_LOCKS[key]


def build_flow_env() -> Dict[str, str]:
    env = os.environ.copy()
    env["GFLOW_CLI_UPDATE_CHECK"] = "0"
    env["COLUMNS"] = "240"
    env.setdefault("PYTHONUTF8", "1")
    return env


def parse_flow_json(stdout: str) -> Dict[str, Any]:
    """
    Extract JSON payload from `flow ... --json` stdout even if update banners or
    structlog lines precede or follow the JSON block.
    """
    text = (stdout or "").strip()
    if not text:
        return {}
    # Fast path: whole output is valid JSON
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"data": parsed}
    except json.JSONDecodeError:
        pass

    # Scan from the last '{' backwards for a complete JSON object
    decoder = json.JSONDecoder()
    candidates: List[Dict[str, Any]] = []
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[match.start():])
            if isinstance(obj, dict):
                candidates.append(obj)
        except json.JSONDecodeError:
            continue
    if candidates:
        # Prefer the last structured object that looks like a flow result (not a log event)
        for obj in reversed(candidates):
            if "event" not in obj or any(k in obj for k in ("output", "path", "media_id", "project_id", "id", "files", "videos", "images")):
                return obj
        return candidates[-1]
    return {}


def _apply_jitter(profile: Optional[str], jitter_seconds: float, log_fn: Optional[Callable[[str], None]] = None) -> None:
    if jitter_seconds <= 0:
        return
    key = profile or "__default__"
    last = _LAST_CALL_TIME.get(key)
    if last is not None:
        elapsed = time.monotonic() - last
        wait = random.uniform(max(0.5, jitter_seconds * 0.5), jitter_seconds)
        remaining = wait - elapsed
        if remaining > 0.1:
            if log_fn:
                log_fn(f"⏳ Flow anti-bot jitter 대기 {remaining:.1f}s...")
            time.sleep(remaining)


def is_credit_exhausted_error(stdout: str, returncode: int) -> bool:
    """Return True when gflow-cli failed due to depleted credits or quota."""
    if returncode == 0:
        return False
    low = (stdout or "").lower()
    return any(k in low for k in CREDIT_EXHAUSTED_KEYWORDS)


def classify_flow_error(stdout: str, returncode: int) -> str:
    """Translate raw gflow-cli errors into clear, actionable Korean messages for the web UI."""
    text = (stdout or "").strip()
    low = text.lower()
    if is_credit_exhausted_error(text, returncode):
        return f"💳 Google Flow 크레딧이 부족합니다. Flow 계정의 크레딧을 충전하거나 다른 프로필로 전환해 주세요. ({text[-240:]})"
    if any(k in low for k in ("no sign-in", "not signed in", "session expired", "auth login", "unauthorized", "401")):
        return f"🔐 Google Flow 로그인 세션이 만료되었습니다. 터미널에서 `flow auth login` 실행 후 다시 시도해 주세요. ({text[-240:]})"
    if "403" in low or "waf" in low or "rate limit" in low:
        return f"⏳ Google Flow 요청 제한(403/Rate Limit)이 발생했습니다. 잠시 후 다시 시도해 주세요. ({text[-240:]})"
    if "duration" in low and ("cohort" in low or "refused" in low):
        return f"⏱️ 현재 Flow 계정/모델에서 해당 영상 길이 옵션을 지원하지 않습니다. ({text[-240:]})"
    return text[-360:] if text else f"Flow CLI 종료 코드 {returncode}"


def run_flow_cmd(
    cmd: Sequence[str],
    *,
    profile: Optional[str] = None,
    jitter_seconds: float = 0.0,
    timeout: int = 900,
    log_fn: Optional[Callable[[str], None]] = None,
    cwd: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Run a `flow` CLI command serialized per Chrome profile with live stdout capture."""
    lock = _get_profile_lock(profile)
    with lock:
        _apply_jitter(profile, jitter_seconds, log_fn=log_fn)
        proc = subprocess.Popen(
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=build_flow_env(),
            cwd=str(cwd) if cwd else None,
        )
        lines: List[str] = []
        deadline = time.monotonic() + timeout
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line)
                stripped = line.strip()
                if stripped and log_fn and not stripped.startswith("{") and len(stripped) < 220:
                    low = stripped.lower()
                    if any(k in low for k in ("credit", "error", "fail", "warn", "upload", "generat", "download", "크레딧")):
                        log_fn(f"[flow] {stripped}")
                if time.monotonic() > deadline:
                    proc.kill()
                    raise subprocess.TimeoutExpired(cmd=list(cmd), timeout=timeout)
            proc.wait(timeout=max(1, int(deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raw = "".join(lines)
            return {
                "returncode": 124,
                "stdout": raw + "\nFlow CLI timeout exceeded.",
                "json": {},
                "cmd": list(cmd),
            }
        _LAST_CALL_TIME[profile or "__default__"] = time.monotonic()
        raw_out = "".join(lines)
        payload = parse_flow_json(raw_out)
        return {
            "returncode": proc.returncode,
            "stdout": raw_out,
            "json": payload,
            "cmd": list(cmd),
        }


# ---------------------------------------------------------------------------
# Auth & Project Helpers
# ---------------------------------------------------------------------------

def list_auth_profiles(binary: Optional[str] = None, *, use_cache: bool = False) -> List[Dict[str, Any]]:
    """Parse `flow auth list` table into structured profile records."""
    now = time.monotonic()
    if use_cache and _AUTH_PROFILES_CACHE["profiles"] and (now - _AUTH_PROFILES_CACHE["ts"]) < _AUTH_PROFILES_TTL_SECONDS:
        return list(_AUTH_PROFILES_CACHE["profiles"])
    flow_bin = resolve_flow_binary(binary)
    try:
        res = subprocess.run(
            [flow_bin, "auth", "list"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=build_flow_env(),
            timeout=30,
        )
    except Exception:
        return []
    profiles: List[Dict[str, Any]] = []
    for line in (res.stdout or "").splitlines():
        if "│" not in line:
            continue
        cells = [c.strip() for c in line.split("│")[1:-1]]
        if len(cells) >= 4 and cells[1] and cells[1] not in ("Name", ""):
            profiles.append({
                "default": "●" in cells[0] or "*" in cells[0],
                "name": cells[1],
                "account": cells[2],
                "session": cells[3],
            })
    if profiles:
        _AUTH_PROFILES_CACHE["ts"] = now
        _AUTH_PROFILES_CACHE["profiles"] = list(profiles)
    return profiles


def resolve_flow_profile_name(
    spec: Optional[str],
    profiles: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    binary: Optional[str] = None,
) -> Optional[str]:
    """
    Resolve a profile name OR Google account ID/email (e.g. 'gwnam33333' or 'alt_account')
    to the exact `flow auth list` profile name.
    """
    raw = (spec or "").strip()
    if not raw:
        return None
    avail = list(profiles) if profiles is not None else list_auth_profiles(binary=binary, use_cache=True)
    if not avail:
        return raw

    raw_low = raw.lower()
    # 1. Exact profile name match first
    for p in avail:
        if str(p.get("name", "")).strip().lower() == raw_low:
            return str(p["name"]).strip()

    # 2. Match against Google account column (handles truncated emails like 'gwnam33333@…')
    raw_user = raw_low.split("@", 1)[0]
    for p in avail:
        acct = str(p.get("account", "")).strip().lower()
        if not acct:
            continue
        acct_clean = acct.rstrip("….")
        acct_user = acct_clean.split("@", 1)[0]
        if acct_user == raw_user or (len(acct_clean) >= 3 and raw_low.startswith(acct_clean)):
            return str(p["name"]).strip()

    return raw


def reset_exhausted_profiles() -> None:
    """Clear in-memory credit-exhaustion cooldown state."""
    _EXHAUSTED_PROFILES.clear()


def _mark_profile_exhausted(profile: Optional[str]) -> None:
    if profile:
        _EXHAUSTED_PROFILES[profile] = time.monotonic()


def _is_profile_exhausted(profile: Optional[str]) -> bool:
    if not profile:
        return False
    ts = _EXHAUSTED_PROFILES.get(profile)
    if ts is None:
        return False
    if (time.monotonic() - ts) >= _EXHAUSTED_TTL_SECONDS:
        _EXHAUSTED_PROFILES.pop(profile, None)
        return False
    return True


def get_flow_profile_chain(
    configured_profile: Optional[str] = None,
    *,
    profiles: Optional[Sequence[Dict[str, Any]]] = None,
    binary: Optional[str] = None,
    skip_exhausted: bool = True,
) -> List[Optional[str]]:
    """
    Build ordered Flow profile list:
    [project configured_profile (if set)] -> .env FLOW_PROFILE_PRIMARY -> .env FLOW_PROFILE_FALLBACKS (comma-separated).
    Falls back to [None] (CLI default profile) if none are configured.
    """
    avail = list(profiles) if profiles is not None else list_auth_profiles(binary=binary, use_cache=True)
    raw_specs: List[str] = []
    if configured_profile and str(configured_profile).strip():
        raw_specs.append(str(configured_profile).strip())

    env_primary = get_env_setting("FLOW_PROFILE_PRIMARY", "")
    if env_primary:
        raw_specs.append(env_primary)

    env_fallbacks = get_env_setting("FLOW_PROFILE_FALLBACKS", "")
    if env_fallbacks:
        for item in env_fallbacks.split(","):
            if item.strip():
                raw_specs.append(item.strip())

    resolved: List[Optional[str]] = []
    for spec in raw_specs:
        name = resolve_flow_profile_name(spec, profiles=avail, binary=binary)
        if name and name not in resolved:
            resolved.append(name)

    if not resolved:
        default_prof = next((p["name"] for p in avail if p.get("default")), None)
        return [default_prof] if default_prof else [None]

    if skip_exhausted and len(resolved) > 1:
        active = [p for p in resolved if not _is_profile_exhausted(p)]
        if active:
            return active
    return resolved


def check_auth_status(profile: Optional[str] = None, binary: Optional[str] = None) -> Dict[str, Any]:
    """Quickly inspect whether a Flow profile session is present."""
    profiles = list_auth_profiles(binary=binary, use_cache=False)
    if not profiles:
        return {"connected": False, "profile": profile or "", "profiles": [], "detail": "등록된 Flow 프로필을 찾지 못했습니다."}
    target_spec = profile or get_env_setting("FLOW_PROFILE_PRIMARY", "")
    target_name = resolve_flow_profile_name(target_spec, profiles=profiles, binary=binary) if target_spec else None
    selected = None
    if target_name:
        selected = next((p for p in profiles if p["name"] == target_name), None)
    if selected is None:
        selected = next((p for p in profiles if p["default"]), profiles[0])
    present = selected.get("session", "").lower() in ("present", "valid", "active", "ok")
    fallback_chain = get_flow_profile_chain(configured_profile=profile, profiles=profiles, skip_exhausted=False)
    return {
        "connected": present,
        "profile": selected["name"],
        "account": selected.get("account", ""),
        "session": selected.get("session", ""),
        "profiles": profiles,
        "fallback_chain": [p for p in fallback_chain if p],
    }


def flow_project_meta_path(project_dir: Union[str, Path]) -> Path:
    return Path(project_dir) / "flow_project.json"


def ensure_flow_project(
    project_dir: Union[str, Path],
    project_name: str,
    *,
    profile: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    binary: Optional[str] = None,
) -> Optional[str]:
    """Return persisted Flow project ID for this drama project and profile, creating one if absent."""
    meta_path = flow_project_meta_path(project_dir)
    profile_key = (profile or "").strip() or "__default__"
    saved: Dict[str, Any] = {}
    projects_by_profile: Dict[str, str] = {}

    if meta_path.is_file():
        try:
            loaded = read_json(meta_path)
            if isinstance(loaded, dict):
                saved = loaded
                if isinstance(saved.get("projects_by_profile"), dict):
                    projects_by_profile = {
                        str(k): str(v) for k, v in saved["projects_by_profile"].items() if v
                    }
                # Check exact profile match in map first
                if profile_key in projects_by_profile:
                    return projects_by_profile[profile_key]
                # Legacy format compatibility: only reuse when saved profile matches requested profile
                legacy_pid = saved.get("flow_project_id")
                legacy_prof = (saved.get("profile") or "").strip() or "__default__"
                if legacy_pid and legacy_prof == profile_key:
                    return str(legacy_pid)
                if legacy_pid and legacy_prof not in projects_by_profile:
                    projects_by_profile[legacy_prof] = str(legacy_pid)
        except Exception:
            pass

    flow_bin = resolve_flow_binary(binary)
    cmd = [flow_bin, "project", "create", "--title", f"ShortDrama_{project_name}", "--json"]
    if profile:
        cmd.extend(["--profile", profile])
    if log_fn:
        prof_label = f" (프로필: {profile})" if profile else ""
        log_fn(f"📁 Flow 전용 프로젝트 생성 중: ShortDrama_{project_name}{prof_label}")
    res = run_flow_cmd(cmd, profile=profile, timeout=180, log_fn=log_fn)
    if res["returncode"] == 0:
        data = res["json"]
        pid = data.get("project_id") or data.get("id") or data.get("projectId")
        if pid:
            projects_by_profile[profile_key] = str(pid)
            write_json(meta_path, {
                "flow_project_id": str(pid),
                "title": f"ShortDrama_{project_name}",
                "profile": profile or "",
                "projects_by_profile": projects_by_profile,
            })
            if log_fn:
                log_fn(f"✅ Flow 프로젝트 연결 완료: {pid}")
            return str(pid)
    if log_fn:
        log_fn(f"⚠️ Flow 프로젝트 ID 자동 생성 실패 — 임시 프로젝트 모드로 진행합니다.")
    return None


def run_flow_with_fallback(
    cmd_builder: Callable[[Optional[str], Optional[str]], Sequence[str]],
    project_dir: Union[str, Path],
    project_name: str,
    *,
    configured_profile: Optional[str] = None,
    jitter_seconds: float = 0.0,
    timeout: int = 900,
    log_fn: Optional[Callable[[str], None]] = None,
    binary: Optional[str] = None,
    use_project: bool = True,
    runner: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Execute a Flow CLI command across the configured profile chain
    (e.g., .env FLOW_PROFILE_PRIMARY -> FLOW_PROFILE_FALLBACKS).
    Automatically switches to the next profile and its own Flow project ID on credit exhaustion.
    """
    exec_fn = runner or run_flow_cmd
    chain = get_flow_profile_chain(configured_profile=configured_profile, binary=binary)
    last_res: Dict[str, Any] = {"returncode": 1, "stdout": "사용 가능한 Flow 프로필이 없습니다.", "json": {}, "cmd": []}

    for idx, prof in enumerate(chain):
        pid = (
            ensure_flow_project(project_dir, project_name, profile=prof, log_fn=log_fn, binary=binary)
            if use_project
            else None
        )
        cmd = cmd_builder(prof, pid)
        res = exec_fn(cmd, profile=prof, jitter_seconds=jitter_seconds, timeout=timeout, log_fn=log_fn)
        res["profile"] = prof or ""
        res["project_id"] = pid or ""
        last_res = res

        if res["returncode"] == 0:
            return res

        has_next = idx + 1 < len(chain)
        if has_next and is_credit_exhausted_error(res.get("stdout", ""), res.get("returncode", 1)):
            _mark_profile_exhausted(prof)
            next_prof = chain[idx + 1]
            if log_fn:
                log_fn(
                    f"💳 Flow 프로필 '{prof or 'default'}' 크레딧 소진 감지 → "
                    f"폴백 프로필 '{next_prof or 'default'}'로 자동 전환하여 재시도합니다..."
                )
            continue

        return res

    return last_res


# ---------------------------------------------------------------------------
# Pure Command Builders (Testable without spending credits)
# ---------------------------------------------------------------------------

def build_t2i_cmd(
    prompt: str,
    output_path: Union[str, Path],
    *,
    model: str = "nano-3",
    aspect: str = "16:9",
    project_id: Optional[str] = None,
    profile: Optional[str] = None,
    binary: Optional[str] = None,
) -> List[str]:
    cmd = [
        resolve_flow_binary(binary),
        "image", "t2i", prompt,
        "--model", model,
        "--aspect", aspect,
        "-n", "1",
        "--out-file", str(Path(output_path).resolve()),
        "--json",
    ]
    if project_id:
        cmd.extend(["--project", project_id])
    if profile:
        cmd.extend(["--profile", profile])
    return cmd


def build_i2i_cmd(
    prompt: str,
    refs: Sequence[Union[str, Path]],
    output_path: Union[str, Path],
    *,
    model: str = "nano-3",
    aspect: str = "9:16",
    project_id: Optional[str] = None,
    profile: Optional[str] = None,
    binary: Optional[str] = None,
) -> List[str]:
    if not refs:
        raise ValueError("flow image i2i requires at least one reference image.")
    cmd = [
        resolve_flow_binary(binary),
        "image", "i2i", prompt,
        "--model", model,
        "--aspect", aspect,
        "-n", "1",
        "--out-file", str(Path(output_path).resolve()),
        "--json",
    ]
    for ref in refs:
        cmd.extend(["--ref", str(Path(ref).resolve())])
    if project_id:
        cmd.extend(["--project", project_id])
    if profile:
        cmd.extend(["--profile", profile])
    return cmd


def build_image_upscale_cmd(
    media_id: str,
    out_dir: Union[str, Path],
    *,
    scale: str = "2k",
    project_id: Optional[str] = None,
    profile: Optional[str] = None,
    binary: Optional[str] = None,
) -> List[str]:
    cmd = [
        resolve_flow_binary(binary),
        "image", "upscale", str(media_id),
        "--scale", scale,
        "--out", str(Path(out_dir).resolve()),
    ]
    if project_id:
        cmd.extend(["--project", project_id])
    if profile:
        cmd.extend(["--profile", profile])
    return cmd


def build_i2v_cmd(
    initial_frame: Union[str, Path],
    prompt: str,
    output_path: Union[str, Path],
    *,
    model: str = "omni-1.2-flash",
    aspect: str = "9:16",
    duration: Optional[int] = None,
    resolution: Optional[str] = None,
    end_frame: Optional[Union[str, Path]] = None,
    project_id: Optional[str] = None,
    profile: Optional[str] = None,
    binary: Optional[str] = None,
) -> List[str]:
    cmd = [
        resolve_flow_binary(binary),
        "video", "i2v",
        "--initial-frame", str(Path(initial_frame).resolve()),
        prompt,
        "--model", model,
        "--aspect", aspect,
        "--count", "1",
        "--out-file", str(Path(output_path).resolve()),
        "--json",
    ]
    if end_frame:
        cmd.extend(["--end-frame", str(Path(end_frame).resolve())])
    if duration is not None:
        cmd.extend(["--duration", str(int(duration))])
    if resolution and model in ("omni-1.2-flash", "omni-1.2", "omni-flash"):
        cmd.extend(["--resolution", resolution])
    if project_id:
        cmd.extend(["--project", project_id])
    if profile:
        cmd.extend(["--profile", profile])
    return cmd


def build_r2v_cmd(
    prompt: str,
    refs: Sequence[Union[str, Path]],
    output_path: Union[str, Path],
    *,
    model: str = "omni-1.2-flash",
    aspect: str = "9:16",
    duration: Optional[int] = None,
    resolution: Optional[str] = None,
    project_id: Optional[str] = None,
    profile: Optional[str] = None,
    binary: Optional[str] = None,
) -> List[str]:
    if not refs:
        raise ValueError("flow video r2v requires at least one reference image.")
    cmd = [
        resolve_flow_binary(binary),
        "video", "r2v",
        prompt,
        "--model", model,
        "--aspect", aspect,
        "--count", "1",
        "--out-file", str(Path(output_path).resolve()),
        "--json",
    ]
    for ref in refs:
        cmd.extend(["--ref", str(Path(ref).resolve())])
    if duration is not None:
        cmd.extend(["--duration", str(int(duration))])
    if resolution and model in ("omni-1.2-flash", "omni-1.2", "omni-flash"):
        cmd.extend(["--resolution", resolution])
    if project_id:
        cmd.extend(["--project", project_id])
    if profile:
        cmd.extend(["--profile", profile])
    return cmd


def extract_media_id(payload: Dict[str, Any]) -> Optional[str]:
    """Extract Flow media UUID from a `flow ... --json` response."""
    if not isinstance(payload, dict):
        return None
    for key in ("media_id", "mediaId", "id", "uuid"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for list_key in ("images", "videos", "items", "results", "assets"):
        items = payload.get(list_key)
        if isinstance(items, list) and items and isinstance(items[0], dict):
            nested = extract_media_id(items[0])
            if nested:
                return nested
    return None

