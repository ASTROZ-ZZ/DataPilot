"""Workspace-local model configuration, priority resolution, and connection testing."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
from openai import DefaultHttpxClient, OpenAI

from datapilot.llm.adapter import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_MODELS,
    ModelSettings,
    OpenAICompatibleModel,
)
from datapilot.llm.models import ModelError, ModelErrorCode
from datapilot.studio.specs import StudioError

CONFIG_FILENAME = "model_config.json"

PROVIDER_PROFILES = {
    "deepseek": {
        "label": "DeepSeek 官方 API（已验证工具调用与语义规划）",
        "default_base_url": DEEPSEEK_BASE_URL,
        "models": tuple(sorted(DEEPSEEK_MODELS)),
        "default_model": DEEPSEEK_MODEL,
        "verified": True,
        "notice": "已通过本项目结构化工具调用、预算控制与语义规划验证。",
    },
    "openai-compatible": {
        "label": "OpenAI-Compatible 接口（兼容模式 · 待实际连接验证）",
        "default_base_url": "",
        "models": (),
        "default_model": "",
        "verified": False,
        "notice": (
            "兼容标准 Chat Completions 接口（需 HTTPS 或本机回环地址），"
            "不同服务商的 Function Calling 行为未经完整业务金标验证，请先测试连接。"
        ),
    },
}

PRIORITY_RULES = (
    "1. 当前工作区网页配置（若已保存且启用，存储在本地 0600 权限文件）",
    "2. 宿主环境变量 / .env（DEEPSEEK_API_KEY / OPENAI_API_KEY / DATAPILOT_MODEL_*）",
    "3. 本地确定性分析模式（未配置 API Key 时自动启用，无需外部网络即可完成完整分析流程）",
)


@dataclass(frozen=True)
class ResolvedModelStatus:
    active_source: str  # "workspace" | "environment" | "local_only"
    provider: str | None
    model: str | None
    base_url: str | None
    configured: bool
    verified_provider: bool
    workspace_saved: bool
    workspace_enabled: bool
    env_available: bool
    updated_at: str | None = None
    last_test_ok: bool | None = None
    last_test_at: str | None = None
    last_test_summary: str | None = None

    def public_summary(self) -> dict[str, object]:
        """Return a safe status summary with zero secret material."""
        source_labels = {
            "workspace": "网页端工作区配置",
            "environment": "宿主环境变量 / .env",
            "local_only": "本地确定性分析（未启用外部模型）",
        }
        return {
            "active_source": self.active_source,
            "active_source_label": source_labels.get(
                self.active_source, self.active_source
            ),
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "configured": self.configured,
            "verified_provider": self.verified_provider,
            "workspace_saved": self.workspace_saved,
            "workspace_enabled": self.workspace_enabled,
            "env_available": self.env_available,
            "has_api_key": self.configured,
            "updated_at": self.updated_at,
            "last_test_ok": self.last_test_ok,
            "last_test_at": self.last_test_at,
            "last_test_summary": self.last_test_summary,
        }


def _config_path(store) -> Path:
    return Path(store.root) / CONFIG_FILENAME


def _load_env_file(env_path: Path | None) -> dict[str, str]:
    if env_path is None or not env_path.is_file() or env_path.is_symlink():
        return {}
    values: dict[str, str] = {}
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            if key and val:
                values[key] = val
    except OSError:
        return {}
    return values


def _effective_env(
    env: Mapping[str, str] | None = None, *, env_file: Path | None = None
) -> dict[str, str]:
    base = dict(_load_env_file(env_file))
    runtime = os.environ if env is None else env
    for key, val in runtime.items():
        if val:
            base[key] = val
        elif key not in base:
            base[key] = val
    return base


def _read_workspace_raw(store) -> dict[str, object] | None:
    path = _config_path(store)
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise StudioError(
            "invalid_model_config", "Model configuration file must be a regular file."
        )
    if path.stat().st_mode & 0o077:
        raise StudioError(
            "invalid_model_config",
            "Model configuration file permissions are too open (expected 0600).",
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StudioError(
            "invalid_model_config", "Model configuration file is corrupted."
        ) from None
    if not isinstance(payload, dict):
        raise StudioError(
            "invalid_model_config", "Model configuration payload must be an object."
        )
    return payload


def _write_workspace_raw(store, payload: dict[str, object]) -> None:
    root = Path(store.root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = _config_path(store)
    if target.is_symlink():
        raise StudioError(
            "invalid_model_config", "Refusing to write through a symbolic link."
        )
    temp = root / f".model_config.{uuid4().hex}.tmp"
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, target)
        os.chmod(target, 0o600)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def build_model_settings(
    *,
    provider: str,
    api_key: str,
    base_url: str = "",
    model: str = "",
    timeout_s: float = 10.0,
    max_output_tokens: int = 512,
) -> ModelSettings:
    clean_provider = provider.strip()
    if clean_provider not in PROVIDER_PROFILES:
        raise StudioError("model_configuration", "不支持的模型服务商类型。")
    effective_url = base_url.strip() or (
        DEEPSEEK_BASE_URL if clean_provider == "deepseek" else ""
    )
    effective_model = model.strip() or (
        DEEPSEEK_MODEL if clean_provider == "deepseek" else ""
    )
    try:
        return ModelSettings(
            provider=clean_provider,
            base_url=effective_url,
            model=effective_model,
            api_key=api_key.strip(),
            timeout_s=timeout_s,
            max_output_tokens=max_output_tokens,
        )
    except ModelError:
        if clean_provider == "deepseek":
            allowed = ", ".join(sorted(DEEPSEEK_MODELS))
            raise StudioError(
                "model_configuration",
                f"DeepSeek 配置需使用官方地址 {DEEPSEEK_BASE_URL}、受支持模型（{allowed}）及非空 API Key。",
            ) from None
        raise StudioError(
            "model_configuration",
            "OpenAI-Compatible 配置需提供 HTTPS 地址（或本机 127.0.0.1/localhost 地址）、模型名称及非空 API Key。",
        ) from None


def save_model_config(
    store,
    *,
    provider: str,
    api_key: str | None = None,
    base_url: str = "",
    model: str = "",
    enabled: bool = True,
    timeout_s: float = 10.0,
    max_output_tokens: int = 512,
) -> ResolvedModelStatus:
    """Validate and atomically persist workspace model settings with 0600 permissions."""
    existing = _read_workspace_raw(store)
    effective_key = (api_key or "").strip()
    if not effective_key and existing and isinstance(existing.get("api_key"), str):
        effective_key = existing["api_key"].strip()
    if not effective_key:
        raise StudioError("model_configuration", "请输入有效的 API Key。")
    settings = build_model_settings(
        provider=provider,
        api_key=effective_key,
        base_url=base_url,
        model=model,
        timeout_s=timeout_s,
        max_output_tokens=max_output_tokens,
    )
    same_endpoint = bool(
        existing
        and existing.get("provider") == settings.provider
        and existing.get("base_url") == settings.base_url
        and existing.get("model") == settings.model
        and effective_key == existing.get("api_key")
    )
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    payload: dict[str, object] = {
        "provider": settings.provider,
        "base_url": settings.base_url,
        "model": settings.model,
        "api_key": settings.api_key,
        "timeout_s": settings.timeout_s,
        "max_output_tokens": settings.max_output_tokens,
        "enabled": bool(enabled),
        "updated_at": now,
        "last_test_ok": existing.get("last_test_ok") if same_endpoint else None,
        "last_test_at": existing.get("last_test_at") if same_endpoint else None,
        "last_test_summary": (
            existing.get("last_test_summary") if same_endpoint else None
        ),
    }
    _write_workspace_raw(store, payload)
    return inspect_model_status(store)


def delete_model_config(store) -> ResolvedModelStatus:
    path = _config_path(store)
    if path.is_symlink() or path.exists():
        path.unlink(missing_ok=True)
    return inspect_model_status(store)


def _env_settings(values: Mapping[str, str]) -> ModelSettings | None:
    explicit_provider = values.get("DATAPILOT_MODEL_PROVIDER", "").strip()
    candidates = (
        (explicit_provider,) if explicit_provider else ("deepseek", "openai-compatible")
    )
    for candidate in candidates:
        try:
            return ModelSettings.from_env(values, provider=candidate)
        except ModelError:
            continue
    return None


def resolve_model_settings(
    store,
    *,
    env: Mapping[str, str] | None = None,
    env_file: Path | None = Path(".env"),
) -> tuple[ModelSettings | None, ResolvedModelStatus]:
    """Resolve active ModelSettings following Workspace (0600) > Environment/.env > Local."""
    values = _effective_env(env, env_file=env_file if env is None else None)
    env_cfg = _env_settings(values)
    raw = _read_workspace_raw(store)

    ws_cfg: ModelSettings | None = None
    ws_enabled = False
    if raw is not None:
        ws_enabled = bool(raw.get("enabled", True))
        ws_cfg = build_model_settings(
            provider=str(raw.get("provider", "")),
            api_key=str(raw.get("api_key", "")),
            base_url=str(raw.get("base_url", "")),
            model=str(raw.get("model", "")),
            timeout_s=float(raw.get("timeout_s", 10.0)),
            max_output_tokens=int(raw.get("max_output_tokens", 512)),
        )

    if ws_cfg is not None and ws_enabled:
        return ws_cfg, ResolvedModelStatus(
            active_source="workspace",
            provider=ws_cfg.provider,
            model=ws_cfg.model,
            base_url=ws_cfg.base_url,
            configured=True,
            verified_provider=bool(PROVIDER_PROFILES[ws_cfg.provider]["verified"]),
            workspace_saved=True,
            workspace_enabled=True,
            env_available=env_cfg is not None,
            updated_at=str(raw["updated_at"]) if raw.get("updated_at") else None,
            last_test_ok=(
                bool(raw["last_test_ok"])
                if raw.get("last_test_ok") is not None
                else None
            ),
            last_test_at=str(raw["last_test_at"]) if raw.get("last_test_at") else None,
            last_test_summary=(
                str(raw["last_test_summary"]) if raw.get("last_test_summary") else None
            ),
        )

    if env_cfg is not None:
        return env_cfg, ResolvedModelStatus(
            active_source="environment",
            provider=env_cfg.provider,
            model=env_cfg.model,
            base_url=env_cfg.base_url,
            configured=True,
            verified_provider=bool(PROVIDER_PROFILES[env_cfg.provider]["verified"]),
            workspace_saved=ws_cfg is not None,
            workspace_enabled=ws_enabled,
            env_available=True,
            updated_at=(
                str(raw["updated_at"]) if raw and raw.get("updated_at") else None
            ),
            last_test_ok=(
                bool(raw["last_test_ok"])
                if raw and raw.get("last_test_ok") is not None
                else None
            ),
            last_test_at=(
                str(raw["last_test_at"]) if raw and raw.get("last_test_at") else None
            ),
            last_test_summary=(
                str(raw["last_test_summary"])
                if raw and raw.get("last_test_summary")
                else None
            ),
        )

    return None, ResolvedModelStatus(
        active_source="local_only",
        provider=ws_cfg.provider if ws_cfg else None,
        model=ws_cfg.model if ws_cfg else None,
        base_url=ws_cfg.base_url if ws_cfg else None,
        configured=False,
        verified_provider=False,
        workspace_saved=ws_cfg is not None,
        workspace_enabled=ws_enabled,
        env_available=False,
        updated_at=str(raw["updated_at"]) if raw and raw.get("updated_at") else None,
        last_test_ok=(
            bool(raw["last_test_ok"])
            if raw and raw.get("last_test_ok") is not None
            else None
        ),
        last_test_at=(
            str(raw["last_test_at"]) if raw and raw.get("last_test_at") else None
        ),
        last_test_summary=(
            str(raw["last_test_summary"])
            if raw and raw.get("last_test_summary")
            else None
        ),
    )


def inspect_model_status(
    store,
    *,
    env: Mapping[str, str] | None = None,
    env_file: Path | None = Path(".env"),
) -> ResolvedModelStatus:
    _, status = resolve_model_settings(store, env=env, env_file=env_file)
    return status


def probe_model_connection(
    settings: ModelSettings,
    *,
    store=None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, object]:
    """Run one explicit, user-triggered minimal connectivity ping with zero business data."""
    probe_settings = replace(
        settings, max_output_tokens=min(settings.max_output_tokens, 32)
    )
    client = None
    if transport is not None:
        client = OpenAI(
            api_key=probe_settings.api_key,
            base_url=probe_settings.base_url,
            timeout=probe_settings.timeout_s,
            max_retries=0,
            http_client=DefaultHttpxClient(
                follow_redirects=False,
                trust_env=False,
                transport=transport,
            ),
        )
    adapter = OpenAICompatibleModel(probe_settings, client=client, max_requests=1)
    started = perf_counter()
    ok = False
    error_code: str | None = None
    message = ""
    try:
        ok = adapter.smoke()
        if ok:
            if probe_settings.provider == "deepseek":
                message = "连接成功。DeepSeek 官方协议与最小响应校验通过。"
            else:
                message = (
                    "基础连通性验证成功（收到预期响应）。"
                    "注意：第三方 OpenAI-Compatible 服务的复杂工具调用仍属兼容模式，未经完整金标验证。"
                )
        else:
            error_code = "unexpected_reply"
            message = "服务端已响应，但返回内容不符合最小连通性契约（期望返回 OK）。"
    except ModelError as exc:
        error_code = exc.code.value
        descriptions = {
            ModelErrorCode.TIMEOUT: "连接超时，请检查网络或 API Base URL。",
            ModelErrorCode.TEMPORARY: "服务端暂时不可用或触发限流，请稍后重试。",
            ModelErrorCode.PROVIDER: "认证失败或请求被服务端拒绝，请核对 API Key 与模型名称。",
            ModelErrorCode.CONFIG: "模型配置参数未通过格式校验。",
            ModelErrorCode.RESPONSE: "服务端返回格式与 Chat Completions 契约不兼容。",
            ModelErrorCode.BUDGET: "已超出单次测试请求上限。",
        }
        message = descriptions.get(exc.code, "模型连接测试失败。")
    finally:
        elapsed_ms = round((perf_counter() - started) * 1000, 1)
        usage = adapter.usage[-1] if adapter.usage else None
        adapter.close()

    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    result: dict[str, object] = {
        "ok": ok,
        "provider": probe_settings.provider,
        "model": probe_settings.model,
        "base_url": probe_settings.base_url,
        "verified_provider": bool(
            PROVIDER_PROFILES[probe_settings.provider]["verified"]
        ),
        "elapsed_ms": elapsed_ms,
        "error_code": error_code,
        "message": message,
        "tested_at": now,
        "usage": (
            {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "total_tokens": usage.total_tokens,
            }
            if usage is not None
            else None
        ),
    }

    if store is not None:
        raw = _read_workspace_raw(store)
        if (
            raw is not None
            and raw.get("provider") == probe_settings.provider
            and raw.get("base_url") == probe_settings.base_url
            and raw.get("model") == probe_settings.model
        ):
            raw["last_test_ok"] = ok
            raw["last_test_at"] = now
            raw["last_test_summary"] = message
            _write_workspace_raw(store, raw)
    return result
