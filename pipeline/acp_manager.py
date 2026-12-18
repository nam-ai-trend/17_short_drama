"""Agent Client Protocol (ACP) Manager for Short Drama Studio.

Pure-Python NDJSON-RPC 2.0 client over stdio that connects the web dashboard
to OAuth-authenticated local CLI agents (Gemini/AGY, Codex/GPT, Claude)
without using paid API key environment variables.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


PROTOCOL_VERSION = 1

BLOCKED_API_KEY_ENV_VARS = (
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
    "CODEX_PATH",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "VERTEX_API_KEY",
)

QUOTA_PATTERN = re.compile(
    r"individual quota reached|you.ve hit your usage limit|usage limit (?:has been )?reached",
    re.IGNORECASE,
)

AUTH_ERROR_PATTERN = re.compile(
    r"login|auth|sign in|unauthorized|credential|로그인",
    re.IGNORECASE,
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _has_command(cmd: str) -> bool:
    return bool(shutil.which(cmd))


def find_agy_binary() -> Optional[str]:
    candidates = [
        Path.home() / ".gemini" / "bin" / "agy",
        Path("/opt/homebrew/bin/agy"),
        Path("/usr/local/bin/agy"),
    ]
    for p in candidates:
        if p.exists() and os.access(p, os.X_OK):
            return str(p)
    found = shutil.which("agy")
    return found if found else None


def find_codex_acp_command(workspace_root: Path) -> Optional[Tuple[str, List[str]]]:
    direct = shutil.which("codex-acp")
    if direct:
        return (direct, [])
    local_bin = workspace_root / "node_modules" / ".bin" / "codex-acp"
    if local_bin.exists() and os.access(local_bin, os.X_OK):
        return (str(local_bin), [])
    # Fallback to stickman's installed codex-acp or npx
    if _has_command("npx"):
        return ("npx", ["-y", "@agentclientprotocol/codex-acp"])
    return None


def get_providers_info(workspace_root: Optional[Path] = None) -> List[Dict[str, Any]]:
    has_agy = bool(find_agy_binary())
    has_codex = _has_command("codex") or _has_command("codex-acp")
    has_claude = _has_command("claude") or _has_command("claude-agent-acp")
    return [
        {
            "id": "gemini",
            "name": "Gemini (AGY)",
            "subtitle": "Google AI Pro OAuth · agy acp",
            "installed": has_agy,
            "installHint": "brew install --cask antigravity-cli && agy",
        },
        {
            "id": "codex",
            "name": "Codex (GPT)",
            "subtitle": "ChatGPT OAuth · codex-acp",
            "installed": has_codex,
            "installHint": "npm i -g @openai/codex && codex login",
        },
        {
            "id": "claude",
            "name": "Claude",
            "subtitle": "Claude OAuth · claude-agent-acp",
            "installed": has_claude,
            "installHint": "npm i -g @anthropic-ai/claude-code && claude login",
        },
    ]


def resolve_provider_spawn(provider_id: str, workspace_root: Path) -> Tuple[str, List[str]]:
    if provider_id == "gemini":
        agy_bin = find_agy_binary()
        if agy_bin:
            return (agy_bin, ["acp"])
        raise RuntimeError(
            "Antigravity CLI(agy)를 찾을 수 없어. brew install --cask antigravity-cli 로 설치해줘."
        )
    if provider_id == "codex":
        cmd_pair = find_codex_acp_command(workspace_root)
        if cmd_pair:
            return cmd_pair
        raise RuntimeError(
            "Codex ACP 실행기(codex-acp / npx)를 찾을 수 없어. Node.js 및 codex CLI 설치를 확인해줘."
        )
    if provider_id == "claude":
        direct = shutil.which("claude-agent-acp")
        if direct:
            return (direct, [])
        if not _has_command("claude"):
            raise RuntimeError(
                "Claude Code CLI가 아직 설치되지 않았어. 터미널에서 `npm i -g @anthropic-ai/claude-code && claude login`으로 로그인해줘."
            )
        if _has_command("npx"):
            return ("npx", ["-y", "@agentclientprotocol/claude-agent-acp"])
        raise RuntimeError("npx를 찾을 수 없어. Node.js가 설치되어 있는지 확인해줘.")
    raise RuntimeError(f"지원하지 않는 ACP 프로바이더: {provider_id}")


def build_oauth_safe_env(base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Strip all API-key env vars so ACP agents only use subscription OAuth."""
    env = dict(os.environ if base_env is None else base_env)
    for key in BLOCKED_API_KEY_ENV_VARS:
        env.pop(key, None)
    return env


def safe_workspace_path(workspace_root: Path, raw_path: str) -> Path:
    root = workspace_root.resolve()
    candidate = Path(raw_path)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        raise PermissionError(f"프로젝트 폴더 외부 접근 차단: {raw_path}")
    return resolved


class JsonRpcError(RuntimeError):
    def __init__(self, message: str, code: int = -32000, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


class JsonRpcStdioConnection:
    """Thread-safe NDJSON-RPC 2.0 bidirectional client over subprocess stdio."""

    def __init__(
        self,
        proc: subprocess.Popen,
        on_notification: Callable[[str, Dict[str, Any]], None],
        on_request: Callable[[str, Dict[str, Any]], Any],
        on_exit: Callable[[int], None],
    ):
        self.proc = proc
        self._on_notification = on_notification
        self._on_request = on_request
        self._on_exit = on_exit

        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: Dict[int, Dict[str, Any]] = {}
        self._next_id = 1
        self._closed = False
        self.stderr_tail: List[str] = []

        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _send_raw(self, payload: Dict[str, Any]) -> None:
        if self._closed or self.proc.stdin is None:
            raise RuntimeError("ACP 연결이 닫혀 있어.")
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self.proc.stdin.write(line)
            self.proc.stdin.flush()

    def request(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = 120.0,
    ) -> Any:
        with self._pending_lock:
            if self._closed:
                raise RuntimeError("ACP 연결이 닫혀 있어.")
            req_id = self._next_id
            self._next_id += 1
            ev = threading.Event()
            slot: Dict[str, Any] = {"event": ev, "result": None, "error": None}
            self._pending[req_id] = slot

        payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params

        try:
            self._send_raw(payload)
        except Exception:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise

        finished = ev.wait(timeout=timeout)
        with self._pending_lock:
            self._pending.pop(req_id, None)

        if not finished:
            raise TimeoutError(f"ACP 요청 시간 초과: {method}")
        if slot["error"] is not None:
            err = slot["error"]
            if isinstance(err, dict):
                raise JsonRpcError(
                    str(err.get("message") or f"ACP 오류 ({method})"),
                    code=int(err.get("code", -32000)),
                    data=err.get("data"),
                )
            raise RuntimeError(str(err))
        return slot["result"]

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._send_raw(payload)

    def _handle_incoming_request(self, msg_id: Any, method: str, params: Dict[str, Any]) -> None:
        try:
            result = self._on_request(method, params)
            self._send_raw({"jsonrpc": "2.0", "id": msg_id, "result": result if result is not None else {}})
        except Exception as exc:
            try:
                self._send_raw(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {"code": -32000, "message": str(exc)},
                    }
                )
            except Exception:
                pass

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        try:
            for raw_line in self.proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue

                has_id = "id" in msg and msg["id"] is not None
                method = msg.get("method")

                if method and has_id:
                    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                    threading.Thread(
                        target=self._handle_incoming_request,
                        args=(msg["id"], method, params),
                        daemon=True,
                    ).start()
                elif method and not has_id:
                    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                    try:
                        self._on_notification(method, params)
                    except Exception:
                        pass
                elif has_id:
                    with self._pending_lock:
                        slot = self._pending.get(msg["id"])
                    if slot is not None:
                        if "error" in msg and msg["error"] is not None:
                            slot["error"] = msg["error"]
                        else:
                            slot["result"] = msg.get("result")
                        slot["event"].set()
        finally:
            code = self.proc.wait()
            self._fail_all_pending(f"ACP 에이전트 프로세스가 종료되었어 (code {code}).")
            self._on_exit(code)

    def _read_stderr(self) -> None:
        if self.proc.stderr is None:
            return
        for raw_line in self.proc.stderr:
            line = raw_line.strip()
            if line:
                self.stderr_tail.append(line)
                if len(self.stderr_tail) > 20:
                    self.stderr_tail.pop(0)

    def _fail_all_pending(self, reason: str) -> None:
        with self._pending_lock:
            self._closed = True
            for slot in self._pending.values():
                if slot["error"] is None and slot["result"] is None:
                    slot["error"] = {"code": -32001, "message": reason}
                    slot["event"].set()

    def close(self) -> None:
        self._fail_all_pending("ACP 연결이 종료되었어.")
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass


class AcpManager:
    """Manages ACP provider lifecycle, sessions, streaming chat, and permissions."""

    def __init__(
        self,
        workspace_root: Path,
        outputs_dir: Path,
        broadcast: Callable[[str, Any], None],
        spawn_resolver: Optional[Callable[[str, Path], Tuple[str, List[str]]]] = None,
    ):
        self.workspace_root = Path(workspace_root).resolve()
        self.outputs_dir = Path(outputs_dir).resolve()
        self.broadcast = broadcast
        self._spawn_resolver = spawn_resolver or resolve_provider_spawn

        self._lock = threading.RLock()
        self.provider_id: str = "gemini"
        self.status: str = "disconnected"  # disconnected | connecting | ready | prompting | auth_required | error
        self.logging_in: bool = False
        self.error: Optional[str] = None
        self.auto_approve: bool = True
        self.target: Dict[str, Optional[str]] = {"project": None, "episode": None}
        self.sessions_by_provider: Dict[str, str] = {}
        self.needs_context_replay: bool = False
        self.session_id: Optional[str] = None
        self.models: Optional[Dict[str, Any]] = None
        self.model_changing: bool = False
        self.agent_info: Optional[Dict[str, Any]] = None
        self.conn: Optional[JsonRpcStdioConnection] = None
        self.messages: List[Dict[str, Any]] = []
        self.active_assistant_id: Optional[str] = None
        self.pending_permissions: Dict[str, Dict[str, Any]] = {}

        self._prompt_done_event: Optional[threading.Event] = None
        self._last_prompt_result: Optional[Dict[str, Any]] = None

    # ── Chat Session Persistence ──────────────────────────────────────────

    def get_chat_file_path(self, target: Optional[Dict[str, Optional[str]]] = None) -> Optional[Path]:
        t = target if target is not None else self.target
        project = t.get("project")
        if not project:
            return None
        proj_dir = (self.outputs_dir / Path(project).name).resolve()
        if not proj_dir.exists() or self.outputs_dir not in proj_dir.parents:
            return None
        episode = t.get("episode")
        if episode:
            ep_dir = (proj_dir / "episodes" / Path(episode).name).resolve()
            if ep_dir.exists() and proj_dir in ep_dir.parents:
                return ep_dir / "chat_session.json"
        return proj_dir / "chat_session.json"

    def load_chat_from_disk(self, target: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, Any]:
        file_path = self.get_chat_file_path(target)
        if not file_path or not file_path.exists():
            return {"messages": [], "sessionsByProvider": {}, "providerId": self.provider_id}
        try:
            parsed = json.loads(file_path.read_text(encoding="utf-8"))
            return {
                "messages": parsed.get("messages") if isinstance(parsed.get("messages"), list) else [],
                "sessionsByProvider": (
                    parsed.get("sessionsByProvider")
                    if isinstance(parsed.get("sessionsByProvider"), dict)
                    else {}
                ),
                "providerId": parsed.get("providerId") or self.provider_id,
            }
        except Exception:
            return {"messages": [], "sessionsByProvider": {}, "providerId": self.provider_id}

    def save_chat_to_disk(self) -> None:
        file_path = self.get_chat_file_path()
        if not file_path:
            return
        try:
            payload = {
                "project": self.target.get("project"),
                "episode": self.target.get("episode"),
                "providerId": self.provider_id,
                "sessionsByProvider": self.sessions_by_provider,
                "messages": self.messages,
                "updatedAt": _now_ms(),
            }
            file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    # ── State Serialization & Broadcast ───────────────────────────────────

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "providerId": self.provider_id,
                "providers": get_providers_info(self.workspace_root),
                "status": self.status,
                "loggingIn": self.logging_in,
                "error": self.error,
                "autoApprove": self.auto_approve,
                "target": dict(self.target),
                "cwd": str(self.workspace_root),
                "sessionId": self.session_id,
                "agentInfo": self.agent_info,
                "models": self.models,
                "modelChanging": self.model_changing,
                "messages": list(self.messages),
                "pendingPermissions": [p["payload"] for p in self.pending_permissions.values()],
            }

    def emit_state(self) -> None:
        self.broadcast("acp-state", self.get_state())

    def set_auto_approve(self, value: Any) -> Dict[str, Any]:
        with self._lock:
            self.auto_approve = bool(value)
        self.emit_state()
        return {"ok": True, "autoApprove": self.auto_approve}

    def set_target(self, project: Optional[str], episode: Optional[str] = None) -> Dict[str, Any]:
        if not project:
            return {"ok": False, "message": "project 이름이 필요해."}
        norm_ep = str(episode).strip() if episode else None
        with self._lock:
            if self.target.get("project") == project and self.target.get("episode") == norm_ep:
                return {"ok": True, "state": self.get_state()}
            if self.status == "prompting" or self.model_changing:
                return {
                    "ok": False,
                    "message": "에이전트가 응답 중일 때는 대화방을 바꿀 수 없어. 먼저 응답을 중단해줘.",
                }

            self.target = {"project": project, "episode": norm_ep}
            saved = self.load_chat_from_disk(self.target)
            self.messages = saved["messages"]
            self.sessions_by_provider = saved["sessionsByProvider"]
            self.active_assistant_id = None
            self.session_id = None
            self.models = None
            self.needs_context_replay = False
            self.error = None
            should_rebind = self.conn is not None and self.status == "ready"

        if should_rebind:
            try:
                self._ensure_session_for_current_target()
            except Exception:
                with self._lock:
                    self.session_id = None

        self.emit_state()
        return {"ok": True, "state": self.get_state()}

    # ── Model Discovery & Switching ───────────────────────────────────────

    def update_models(self, response: Optional[Dict[str, Any]]) -> None:
        if not isinstance(response, dict):
            return
        config_options = response.get("configOptions")
        if isinstance(config_options, list):
            model_cfg = next(
                (
                    item
                    for item in config_options
                    if isinstance(item, dict)
                    and item.get("type") == "select"
                    and (item.get("category") == "model" or item.get("id") == "model")
                ),
                None,
            )
            if model_cfg:
                raw_opts = model_cfg.get("options") or []
                flat: List[Dict[str, Any]] = []
                for item in raw_opts:
                    if isinstance(item, dict) and isinstance(item.get("options"), list):
                        flat.extend(item["options"])
                    elif isinstance(item, dict):
                        flat.append(item)
                options = [
                    {
                        "id": item["value"],
                        "name": item.get("name") or item["value"],
                        "description": item.get("description") or None,
                    }
                    for item in flat
                    if isinstance(item, dict) and isinstance(item.get("value"), str)
                ]
                self.models = {
                    "currentId": model_cfg.get("currentValue"),
                    "options": options,
                    "configId": model_cfg.get("id"),
                    "method": "config",
                }
                return
            self.models = None
            return

        legacy_models = response.get("models")
        if isinstance(legacy_models, dict) and isinstance(legacy_models.get("availableModels"), list):
            options = [
                {
                    "id": item.get("modelId"),
                    "name": item.get("name") or item.get("modelId"),
                    "description": item.get("description") or None,
                }
                for item in legacy_models["availableModels"]
                if isinstance(item, dict) and item.get("modelId")
            ]
            self.models = {
                "currentId": legacy_models.get("currentModelId"),
                "options": options,
                "method": "legacy",
            }

    def set_model(self, model_id: str) -> Dict[str, Any]:
        with self._lock:
            if not self.conn or not self.session_id or self.status != "ready" or self.model_changing:
                return {"ok": False, "message": "연결 중이거나 응답 중일 때는 모델을 변경할 수 없어."}
            if not self.models or not any(o["id"] == model_id for o in self.models.get("options", [])):
                return {"ok": False, "message": "이 세션에서 지원하지 않는 모델이야."}
            if self.models.get("currentId") == model_id:
                return {"ok": True}
            self.model_changing = True
            conn = self.conn
            session_id = self.session_id
            models_snapshot = dict(self.models)

        self.emit_state()
        try:
            if models_snapshot.get("method") == "config":
                resp = conn.request(
                    "session/set_config_option",
                    {
                        "sessionId": session_id,
                        "configId": models_snapshot.get("configId"),
                        "value": model_id,
                    },
                )
            else:
                resp = conn.request(
                    "session/set_model",
                    {"sessionId": session_id, "modelId": model_id},
                )
            with self._lock:
                if isinstance(resp, dict) and resp.get("configOptions") is not None:
                    self.update_models(resp)
                elif models_snapshot.get("method") == "legacy":
                    self.models = {**models_snapshot, "currentId": model_id}
                else:
                    raise RuntimeError("모델 변경 결과를 확인할 수 없어.")
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "message": str(exc) or "모델 변경에 실패했어."}
        finally:
            with self._lock:
                self.model_changing = False
            self.emit_state()

    # ── Session Binding & Streaming Handlers ──────────────────────────────

    def _ensure_session_for_current_target(self) -> None:
        conn = self.conn
        if not conn:
            raise RuntimeError("ACP 연결이 없어.")
        saved_session_id = self.sessions_by_provider.get(self.provider_id)
        if saved_session_id:
            for method in ("session/resume", "session/load"):
                try:
                    resp = conn.request(
                        method,
                        {
                            "sessionId": saved_session_id,
                            "cwd": str(self.workspace_root),
                            "mcpServers": [],
                        },
                        timeout=30.0,
                    )
                    with self._lock:
                        self.session_id = saved_session_id
                        self.update_models(resp)
                        self.needs_context_replay = False
                    return
                except Exception:
                    pass

        resp = conn.request(
            "session/new",
            {"cwd": str(self.workspace_root), "mcpServers": []},
            timeout=30.0,
        )
        if not isinstance(resp, dict) or not resp.get("sessionId"):
            raise RuntimeError("ACP 세션 생성 응답에 sessionId가 없어.")
        with self._lock:
            self.session_id = resp["sessionId"]
            self.update_models(resp)
            self.sessions_by_provider[self.provider_id] = self.session_id
            self.needs_context_replay = len(self.messages) > 0
            self.save_chat_to_disk()

    def _push_message(self, msg: Dict[str, Any]) -> None:
        with self._lock:
            self.messages.append(msg)
            if len(self.messages) > 200:
                del self.messages[: len(self.messages) - 200]
            self.save_chat_to_disk()
        self.broadcast("acp-message", msg)

    def _ensure_assistant_message(self) -> Dict[str, Any]:
        with self._lock:
            if self.active_assistant_id:
                for m in reversed(self.messages):
                    if m.get("id") == self.active_assistant_id:
                        return m
            msg = {
                "id": f"asst_{_now_ms()}_{uuid.uuid4().hex[:4]}",
                "role": "assistant",
                "providerId": self.provider_id,
                "text": "",
                "thought": "",
                "tools": [],
                "createdAt": _now_ms(),
            }
            self.active_assistant_id = msg["id"]
            self.messages.append(msg)
        self.broadcast("acp-message", msg)
        return msg

    def _handle_notification(self, method: str, params: Dict[str, Any]) -> None:
        if method != "session/update":
            return
        update = params.get("update")
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        if not kind:
            return
        if params.get("sessionId") and params["sessionId"] != self.session_id:
            return

        if kind == "config_option_update":
            with self._lock:
                self.update_models(update)
            self.emit_state()
            return

        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            chunk_text = content.get("text", "") if content.get("type") == "text" else ""
            if chunk_text:
                msg = self._ensure_assistant_message()
                with self._lock:
                    msg["text"] += chunk_text
                self.broadcast("acp-message-update", msg)
            return

        if kind == "agent_thought_chunk":
            content = update.get("content") or {}
            chunk_text = content.get("text", "") if content.get("type") == "text" else ""
            if chunk_text:
                msg = self._ensure_assistant_message()
                with self._lock:
                    msg["thought"] += chunk_text
                self.broadcast("acp-message-update", msg)
            return

        if kind in ("tool_call", "tool_call_update"):
            msg = self._ensure_assistant_message()
            tool_id = update.get("toolCallId") or f"tool_{_now_ms()}"
            with self._lock:
                tool = next((t for t in msg["tools"] if t["id"] == tool_id), None)
                if not tool:
                    tool = {
                        "id": tool_id,
                        "title": update.get("title") or update.get("kind") or "도구 실행",
                        "kind": update.get("kind") or "other",
                        "status": update.get("status") or "in_progress",
                    }
                    msg["tools"].append(tool)
                else:
                    if update.get("title"):
                        tool["title"] = update["title"]
                    if update.get("kind"):
                        tool["kind"] = update["kind"]
                    if update.get("status"):
                        tool["status"] = update["status"]
            self.broadcast("acp-message-update", msg)

    def _handle_client_request(self, method: str, params: Dict[str, Any]) -> Any:
        if method == "session/request_permission":
            return self._handle_permission_request(params)

        if method == "fs/read_text_file":
            target = safe_workspace_path(self.workspace_root, str(params.get("path", "")))
            content = target.read_text(encoding="utf-8")
            return {"content": content}

        if method == "fs/write_text_file":
            target = safe_workspace_path(self.workspace_root, str(params.get("path", "")))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(params.get("content") or ""), encoding="utf-8")
            rel = str(target.relative_to(self.workspace_root))
            self.broadcast("acp-file-changed", {"path": rel, "ts": _now_ms()})
            return {}

        raise JsonRpcError(f"지원하지 않는 클라이언트 메서드: {method}", code=-32601)

    def _handle_permission_request(self, params: Dict[str, Any]) -> Dict[str, Any]:
        options = params.get("options") if isinstance(params.get("options"), list) else []

        def pick_allow() -> Optional[Dict[str, Any]]:
            for k in ("allow_once", "allow_always"):
                for o in options:
                    if o.get("kind") == k:
                        return o
            return options[0] if options else None

        def pick_reject() -> Optional[Dict[str, Any]]:
            for k in ("reject_once", "reject_always"):
                for o in options:
                    if o.get("kind") == k:
                        return o
            return None

        if self.auto_approve:
            chosen = pick_allow()
            if chosen:
                return {"outcome": {"outcome": "selected", "optionId": chosen["optionId"]}}
            return {"outcome": {"outcome": "cancelled"}}

        perm_id = f"perm_{_now_ms()}_{uuid.uuid4().hex[:4]}"
        tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        payload = {
            "id": perm_id,
            "title": tool_call.get("title") or "에이전트 작업 승인 요청",
            "kind": tool_call.get("kind") or "other",
            "options": [
                {
                    "optionId": o.get("optionId"),
                    "name": o.get("name"),
                    "kind": o.get("kind"),
                }
                for o in options
                if isinstance(o, dict)
            ],
        }
        ev = threading.Event()
        holder: Dict[str, Any] = {"event": ev, "optionId": None, "payload": payload}
        with self._lock:
            self.pending_permissions[perm_id] = holder
        self.emit_state()

        ev.wait()
        selected_id = holder.get("optionId")
        if selected_id:
            return {"outcome": {"outcome": "selected", "optionId": selected_id}}
        rej = pick_reject()
        if rej:
            return {"outcome": {"outcome": "selected", "optionId": rej["optionId"]}}
        return {"outcome": {"outcome": "cancelled"}}

    def resolve_permission(self, perm_id: str, option_id: Optional[str]) -> Dict[str, Any]:
        with self._lock:
            entry = self.pending_permissions.pop(perm_id, None)
        if not entry:
            return {"ok": False, "message": "이미 처리된 권한 요청이야."}
        entry["optionId"] = option_id or None
        entry["event"].set()
        self.emit_state()
        return {"ok": True}

    # ── Lifecycle: Connect / Disconnect / Auth ────────────────────────────

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            pending = list(self.pending_permissions.values())
            self.pending_permissions.clear()
            conn = self.conn
            self.conn = None
            self.session_id = None
            self.models = None
            self.agent_info = None
            self.active_assistant_id = None
            self.status = "disconnected"
            self.error = None

        for entry in pending:
            entry["optionId"] = None
            entry["event"].set()

        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

        self.emit_state()
        return {"ok": True}

    def connect(self, provider_id: Optional[str] = None) -> Dict[str, Any]:
        target_provider = provider_id or self.provider_id
        with self._lock:
            if self.model_changing:
                return {"ok": False, "message": "모델 변경이 끝난 뒤 다시 시도해줘."}
            if (
                self.conn is not None
                and self.provider_id == target_provider
                and self.status in ("ready", "prompting")
            ):
                return {"ok": True, "state": self.get_state()}

        self.disconnect()
        with self._lock:
            self.provider_id = target_provider
            self.status = "connecting"
            self.error = None
        self.emit_state()

        conn: Optional[JsonRpcStdioConnection] = None
        try:
            cmd, args = self._spawn_resolver(target_provider, self.workspace_root)
            proc = subprocess.Popen(
                [cmd, *args],
                cwd=str(self.workspace_root),
                env=build_oauth_safe_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )

            def _on_exit(code: int) -> None:
                with self._lock:
                    if self.conn is not conn:
                        return
                    self.conn = None
                    self.session_id = None
                    if self.status != "disconnected":
                        self.status = "error"
                        tail = " | ".join((conn.stderr_tail if conn else [])[-2:])
                        self.error = tail or f"ACP 에이전트가 종료되었어 (code {code}). 로그인 상태를 확인해줘."
                self.emit_state()

            conn = JsonRpcStdioConnection(
                proc=proc,
                on_notification=self._handle_notification,
                on_request=self._handle_client_request,
                on_exit=_on_exit,
            )
            with self._lock:
                self.conn = conn

            init_res = conn.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "clientCapabilities": {
                        "fs": {"readTextFile": True, "writeTextFile": True}
                    },
                    "clientInfo": {
                        "name": "short-drama-studio",
                        "title": "Short Drama Production Studio",
                        "version": "1.1.0",
                    },
                },
                timeout=30.0,
            )

            with self._lock:
                self.agent_info = (
                    init_res.get("agentInfo") if isinstance(init_res, dict) and init_res.get("agentInfo") else {"name": target_provider}
                )
            auth_methods = init_res.get("authMethods") if isinstance(init_res, dict) and isinstance(init_res.get("authMethods"), list) else []

            try:
                self._ensure_session_for_current_target()
            except Exception:
                oauth_methods = [
                    m
                    for m in auth_methods
                    if isinstance(m, dict)
                    and not re.search(r"api[-_]?key|vertex", f"{m.get('id', '')} {m.get('name', '')}", re.IGNORECASE)
                ]
                preferred = next(
                    (
                        m
                        for m in oauth_methods
                        if re.search(r"oauth|login|chatgpt|google|claude", f"{m.get('id', '')} {m.get('name', '')}", re.IGNORECASE)
                    ),
                    oauth_methods[0] if oauth_methods else None,
                )
                if not preferred:
                    raise RuntimeError(
                        "구독 OAuth 로그인이 필요해. [로그인하기] 버튼을 눌러 브라우저에서 로그인해줘."
                    )
                conn.request("authenticate", {"methodId": preferred["id"]}, timeout=60.0)
                self._ensure_session_for_current_target()

            with self._lock:
                self.status = "ready"
                self.error = None
                self.save_chat_to_disk()
            self.emit_state()
            return {"ok": True, "state": self.get_state()}
        except Exception as exc:
            msg = str(exc) or "ACP 연결에 실패했어. 해당 CLI 설치 및 로그인 상태를 확인해줘."
            is_auth_err = bool(AUTH_ERROR_PATTERN.search(msg))
            self.disconnect()
            with self._lock:
                self.status = "auth_required" if is_auth_err else "error"
                self.error = msg
            self.emit_state()
            return {"ok": False, "message": msg}

    def _resolve_auth_binary(self, provider_id: str) -> str:
        if provider_id == "gemini":
            agy_bin = find_agy_binary()
            if not agy_bin:
                raise RuntimeError("Antigravity CLI(agy)가 미설치 상태야.")
            return agy_bin
        if provider_id == "codex":
            found = shutil.which("codex")
            if not found:
                raise RuntimeError("codex CLI가 아직 설치되지 않았어.")
            return found
        if provider_id == "claude":
            found = shutil.which("claude")
            if not found:
                raise RuntimeError("claude CLI가 아직 설치되지 않았어.")
            return found
        raise RuntimeError(f"지원하지 않는 프로바이더야: {provider_id}")

    def _run_cli_auth(self, binary: str, args: List[str]) -> None:
        res = subprocess.run(
            [binary, *args],
            cwd=str(self.workspace_root),
            env=build_oauth_safe_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode != 0:
            raise RuntimeError(f"{binary} {' '.join(args)} 명령이 종료 코드 {res.returncode}로 끝났어.")

    def logout(self, provider_id: Optional[str] = None) -> Dict[str, Any]:
        target_provider = provider_id or self.provider_id
        if self.logging_in or self.status == "prompting":
            return {"ok": False, "message": "로그인 또는 응답이 끝난 뒤 다시 시도해줘."}
        try:
            binary = self._resolve_auth_binary(target_provider)
            if self.provider_id == target_provider:
                self.disconnect()
            with self._lock:
                self.sessions_by_provider.pop(target_provider, None)
                self.save_chat_to_disk()

            if target_provider == "claude":
                try:
                    self._run_cli_auth(binary, ["auth", "logout"])
                except Exception:
                    try:
                        self._run_cli_auth(binary, ["logout"])
                    except Exception:
                        pass
            else:
                try:
                    self._run_cli_auth(binary, ["logout"])
                except Exception:
                    pass

            with self._lock:
                self.status = "auth_required"
                self.error = None
            self.emit_state()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "message": str(exc) or "로그아웃에 실패했어."}

    def login(self, provider_id: Optional[str] = None, force_switch: bool = False) -> Dict[str, Any]:
        target_provider = provider_id or self.provider_id
        if self.logging_in:
            return {"ok": False, "message": "이미 로그인 절차가 진행 중이야. 열린 브라우저 창을 확인해줘."}
        with self._lock:
            self.provider_id = target_provider
            self.logging_in = True
            self.error = None
        self.emit_state()

        try:
            binary = self._resolve_auth_binary(target_provider)
            if force_switch:
                self.disconnect()
                with self._lock:
                    self.sessions_by_provider.pop(target_provider, None)
                    self.save_chat_to_disk()
                if target_provider == "claude":
                    try:
                        self._run_cli_auth(binary, ["auth", "logout"])
                    except Exception:
                        try:
                            self._run_cli_auth(binary, ["logout"])
                        except Exception:
                            pass
                else:
                    try:
                        self._run_cli_auth(binary, ["logout"])
                    except Exception:
                        pass

            if target_provider == "claude":
                try:
                    self._run_cli_auth(binary, ["auth", "login"])
                except Exception:
                    self._run_cli_auth(binary, ["login"])
            else:
                self._run_cli_auth(binary, ["login"])

            with self._lock:
                self.logging_in = False
            return self.connect(target_provider)
        except Exception as exc:
            with self._lock:
                self.logging_in = False
                self.status = "auth_required"
                self.error = str(exc) or "로그인에 실패했어."
            self.emit_state()
            return {"ok": False, "message": self.error}

    def reset_session(self) -> Dict[str, Any]:
        with self._lock:
            if self.model_changing or self.status == "prompting":
                return {"ok": False, "message": "응답 또는 모델 변경이 끝난 뒤 다시 시도해줘."}
            self.models = None
            self.messages = []
            self.active_assistant_id = None
            self.needs_context_replay = False
            self.sessions_by_provider.pop(self.provider_id, None)
            conn = self.conn if self.status == "ready" else None

        if conn is not None:
            try:
                resp = conn.request(
                    "session/new",
                    {"cwd": str(self.workspace_root), "mcpServers": []},
                    timeout=30.0,
                )
                with self._lock:
                    self.session_id = resp.get("sessionId")
                    self.update_models(resp)
                    if self.session_id:
                        self.sessions_by_provider[self.provider_id] = self.session_id
            except Exception as exc:
                with self._lock:
                    self.error = str(exc) or "새 세션 생성 실패"
        else:
            with self._lock:
                self.session_id = None

        with self._lock:
            self.save_chat_to_disk()
        self.emit_state()
        return {"ok": True, "state": self.get_state()}

    # ── Prompt Execution & Cancellation ───────────────────────────────────

    def send_prompt(self, text: str, context_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        trimmed = str(text or "").strip()
        if not trimmed:
            return {"ok": False, "message": "메시지를 입력해줘."}

        with self._lock:
            if self.status == "prompting" or self.model_changing:
                return {"ok": False, "message": "에이전트가 응답 중이거나 모델을 변경 중이야."}
            need_connect = self.conn is None or not self.session_id or self.status != "ready"

        if need_connect:
            conn_res = self.connect(self.provider_id)
            if not conn_res.get("ok"):
                return conn_res

        user_msg = {
            "id": f"user_{_now_ms()}_{uuid.uuid4().hex[:4]}",
            "role": "user",
            "text": trimmed,
            "createdAt": _now_ms(),
        }
        self._push_message(user_msg)

        with self._lock:
            self.active_assistant_id = None
            self.status = "prompting"
            self.error = None
            conn = self.conn
            session_id = self.session_id

            prompt_text = trimmed
            if isinstance(context_info, dict) and context_info.get("project"):
                proj = context_info["project"]
                ep = context_info.get("episode")
                ctx_path = f"outputs/{proj}/episodes/{ep}" if ep else f"outputs/{proj}"
                prompt_text = f"[현재 Short Drama Studio에서 보고 있는 프로젝트 폴더: {ctx_path}]\n\n{trimmed}"

            if self.needs_context_replay and len(self.messages) > 1:
                recent_lines = []
                for m in self.messages[-7:-1]:
                    speaker = "사용자" if m.get("role") == "user" else "에이전트"
                    snippet = str(m.get("text") or "")[:350]
                    if snippet:
                        recent_lines.append(f"{speaker}: {snippet}")
                if recent_lines:
                    prompt_text = "[이전 대화 이어가기 요약]\n" + "\n".join(recent_lines) + "\n\n[현재 요청]\n" + prompt_text
                self.needs_context_replay = False

            done_ev = threading.Event()
            self._prompt_done_event = done_ev
            self._last_prompt_result = None

        self.emit_state()

        def _worker() -> None:
            try:
                assert conn is not None and session_id is not None
                resp = conn.request(
                    "session/prompt",
                    {
                        "sessionId": session_id,
                        "prompt": [{"type": "text", "text": prompt_text}],
                    },
                    timeout=None,
                )
                with self._lock:
                    asst = next(
                        (m for m in reversed(self.messages) if m.get("id") == self.active_assistant_id),
                        None,
                    )
                    output = asst.get("text", "") if asst else ""
                    quota_reached = bool(QUOTA_PATTERN.search(output))
                    self.status = "ready"
                    self.active_assistant_id = None
                    self.save_chat_to_disk()
                self.emit_state()

                if quota_reached:
                    self._last_prompt_result = {
                        "ok": False,
                        "message": f"{self.provider_id} 사용량 한도에 도달해 에이전트 작업이 중단됐어. 사용 가능 시간을 확인하거나 다른 에이전트를 선택해줘.",
                    }
                else:
                    stop_reason = resp.get("stopReason") if isinstance(resp, dict) else None
                    if stop_reason and stop_reason != "end_turn":
                        self._last_prompt_result = {
                            "ok": False,
                            "message": f"에이전트 작업이 완료되지 않았어: {stop_reason}",
                        }
                    else:
                        self._last_prompt_result = {"ok": True, "stopReason": stop_reason, "text": output}
            except Exception as exc:
                with self._lock:
                    asst = next(
                        (m for m in reversed(self.messages) if m.get("id") == self.active_assistant_id),
                        None,
                    )
                    output = asst.get("text", "") if asst else ""
                    if QUOTA_PATTERN.search(output):
                        msg = f"{self.provider_id} 사용량 한도에 도달해 에이전트 작업이 중단됐어. 사용 가능 시간을 확인하거나 다른 에이전트를 선택해줘."
                    else:
                        msg = str(exc) or "응답 중 오류가 발생했어."
                    if asst and not asst.get("text"):
                        asst["text"] = f"오류: {msg}"
                        self.broadcast("acp-message-update", asst)
                    self.status = "ready" if self.conn is not None else "error"
                    self.error = msg
                    self.active_assistant_id = None
                    self.save_chat_to_disk()
                self.emit_state()
                self._last_prompt_result = {"ok": False, "message": msg}
            finally:
                done_ev.set()

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def send_prompt_and_wait(self, text: str, context_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        started = self.send_prompt(text, context_info)
        if not started.get("ok"):
            return started
        ev = self._prompt_done_event
        if ev is not None:
            ev.wait()
        return self._last_prompt_result or {"ok": True}

    def cancel_prompt(self) -> Dict[str, Any]:
        with self._lock:
            if not self.conn or not self.session_id or self.status != "prompting":
                return {"ok": False, "message": "실행 중인 응답이 없어."}
            conn = self.conn
            session_id = self.session_id
        try:
            conn.notify("session/cancel", {"sessionId": session_id})
            with self._lock:
                self.status = "ready"
                self.active_assistant_id = None
            self.emit_state()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "message": str(exc) or "취소 실패"}

