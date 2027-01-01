"""
这个文件实现什么功能：解析并校验 Dear 服务端生产运行配置，避免把示例密码、明文管理 Cookie 或不可写的数据路径直接带上公网。
它负责什么：读取 DEAR_ENV、监听地址与端口、HTTP 工作线程与停机等待、生产管理员密码策略、数据库绝对路径、模型/外部 API 配置和额外门户来源；只在内存中检查，不回显秘密。
它不负责什么：不加载 .env 文件、不创建数据库或目录、不连接模型、不执行微信 API 请求，也不替代 TLS 反向代理。
对外暴露什么：ServerSettings、ServerConfigError、load_server_settings。
依赖哪些关键模块：标准库 dataclasses、ipaddress、math、os、pathlib、re、urllib.parse。
"""

from dataclasses import dataclass
import ipaddress
import math
import os
import re
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

ALLOWED_MODES = ("development", "production")
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8080
DEFAULT_HTTP_MAX_WORKERS = 32
MAX_HTTP_MAX_WORKERS = 128
DEFAULT_SHUTDOWN_GRACE_SECONDS = 5.0
MAX_SHUTDOWN_GRACE_SECONDS = 120.0
_ADMIN_USERNAME_RE = re.compile(r"[a-z0-9_-]{3,32}")
_KNOWN_PLACEHOLDER_PASSWORDS = frozenset({"change_me_now", "change-me-now", "changeme", "password", "password1234"})
_KNOWN_PLACEHOLDER_MODELS = frozenset({"replace_with_your_model_name"})


@dataclass(frozen=True)
class ServerSettings:
    """通过校验后的不可变启动参数；warnings 可公开打印，不含秘密。"""

    mode: str
    host: str
    port: int
    http_max_workers: int
    shutdown_grace_seconds: float
    warnings: tuple[str, ...] = ()


class ServerConfigError(ValueError):
    """生产配置不满足启动条件。errors 逐项列出变量名和修正方法，不携带密码/API key 原值。"""

    def __init__(self, errors):
        self.errors = tuple(str(item) for item in errors)
        super().__init__("；".join(self.errors))


def _text(env: Mapping, key: str, default: str = "") -> str:
    value = env.get(key, default)
    return default if value is None else str(value).strip()


def _http_url_problem(raw: str, name: str) -> str | None:
    """只校验形式；生产允许 HTTPS，明文 HTTP 仅允许回环地址上的本机模型/网关。"""
    try:
        parsed = urlsplit(raw)
        parsed_host = parsed.hostname
        parsed_port = parsed.port
    except ValueError:
        return f"{name} 不是合法的地址"
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return f"{name} 必须是以 http:// 或 https:// 开头的完整地址"
    # urlsplit 会把通配符和反斜杠留在 hostname 中；配置只接受可直接连接的精确主机。
    if any(ch in "*\\" or ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in parsed.hostname):
        return f"{name} 的主机名不合法"
    if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return f"{name} 不应包含用户名、密码、查询参数或片段"
    if parsed.scheme == "http":
        host = parsed_host.lower()
        loopback = host == "localhost"
        if not loopback:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False
        if not loopback:
            return f"{name} 在 production 模式必须使用 HTTPS；只有回环地址上的本机服务可用 HTTP"
    return None


def _reject_retired_wechat_settings(env: Mapping, errors: list[str]) -> None:
    """旧公众号变量不能悄悄恢复自动回复；生产环境显式拒绝残留配置，提示迁移到 OpenClaw Gateway。"""
    retired = (
        "WECHAT_APP_ID", "WECHAT_APP_SECRET", "WECHAT_TOKEN", "WECHAT_ENCODING_AES_KEY",
        "WECHAT_ENCRYPT_MODE", "WECHAT_ORIGINAL_ID", "WECHAT_API_BASE_URL", "WECHAT_QR_IMAGE_BASE_URL",
    )
    if any(str(env.get(key, "") or "").strip() for key in retired):
        errors.append("检测到已停用的 WECHAT_* 变量；Dear 不再运行公众号回调，请移除，并按 OpenClaw Gateway 官方流程独立配置微信通道")


def _parse_int(raw: str, name: str, low: int, high: int, errors: list[str]) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        errors.append(f"{name} 必须是 {low}..{high} 的整数")
        return low
    if not (low <= value <= high):
        errors.append(f"{name} 必须在 {low}..{high} 之间")
        return low
    return value


def _parse_seconds(raw: str, errors: list[str]) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        errors.append("DEAR_SHUTDOWN_GRACE_SECONDS 必须是有限数字")
        return DEFAULT_SHUTDOWN_GRACE_SECONDS
    if not math.isfinite(value) or not (0.1 <= value <= MAX_SHUTDOWN_GRACE_SECONDS):
        errors.append(f"DEAR_SHUTDOWN_GRACE_SECONDS 必须在 0.1..{MAX_SHUTDOWN_GRACE_SECONDS:g} 秒之间")
        return DEFAULT_SHUTDOWN_GRACE_SECONDS
    return value


def load_server_settings(environ: Mapping | None = None) -> ServerSettings:
    """读取配置；DEAR_ENV=production 时执行 fail-closed 校验，开发模式只校验会导致服务异常的参数。"""
    env = os.environ if environ is None else environ
    errors: list[str] = []
    warnings: list[str] = []

    mode = (_text(env, "DEAR_ENV", "development") or "development").lower()
    if mode not in ALLOWED_MODES:
        errors.append("DEAR_ENV 只能是 development 或 production")

    host = _text(env, "HOST", DEFAULT_HOST)
    if not host or any(ord(ch) <= 32 or ord(ch) == 127 for ch in host):
        errors.append("HOST 不能为空或包含空白/控制字符")
        host = DEFAULT_HOST

    port = _parse_int(_text(env, "PORT", str(DEFAULT_PORT)) or str(DEFAULT_PORT), "PORT", 1, 65535, errors)
    workers = _parse_int(
        _text(env, "DEAR_HTTP_MAX_WORKERS", str(DEFAULT_HTTP_MAX_WORKERS)) or str(DEFAULT_HTTP_MAX_WORKERS),
        "DEAR_HTTP_MAX_WORKERS", 1, MAX_HTTP_MAX_WORKERS, errors,
    )
    grace = _parse_seconds(
        _text(env, "DEAR_SHUTDOWN_GRACE_SECONDS", str(DEFAULT_SHUTDOWN_GRACE_SECONDS)) or str(DEFAULT_SHUTDOWN_GRACE_SECONDS),
        errors,
    )

    strict = mode == "production"
    admin_username = _text(env, "ADMIN_USERNAME", "").lower()
    admin_password = str(env.get("ADMIN_PASSWORD", "") or "")
    if strict:
        if not _ADMIN_USERNAME_RE.fullmatch(admin_username):
            errors.append("production 模式要求 ADMIN_USERNAME 为 3..32 位小写字母、数字、下划线或短横线")
        if not admin_password.strip():
            errors.append("production 模式必须设置 ADMIN_PASSWORD，不能沿用空值")
        elif not (12 <= len(admin_password) <= 128):
            errors.append("production 模式的 ADMIN_PASSWORD 长度必须为 12..128 位")
        elif admin_password.strip().lower() in _KNOWN_PLACEHOLDER_PASSWORDS or admin_password.lower() == admin_username:
            errors.append("production 模式的 ADMIN_PASSWORD 不能使用示例值或与管理员用户名相同")
        if _text(env, "COOKIE_SECURE", "false").lower() != "true":
            errors.append("production 模式必须在 HTTPS 反向代理后设置 COOKIE_SECURE=true")

        db_override = _text(env, "DEAR_DB_FILE", "")
        if not db_override:
            errors.append("production 模式必须显式设置 DEAR_DB_FILE 为数据目录内的绝对路径")
        else:
            db_path = Path(db_override)
            if not db_path.is_absolute():
                errors.append("production 模式的 DEAR_DB_FILE 必须是绝对路径")
            elif not db_path.parent.is_dir():
                errors.append("DEAR_DB_FILE 的上级目录不存在；请先创建并授权数据目录")
            elif db_path.exists() and not db_path.is_file():
                errors.append("DEAR_DB_FILE 指向的现有路径不是普通文件")

        origins = _text(env, "PORTAL_ALLOWED_ORIGINS", "")
        for origin in (item.strip() for item in origins.split(",") if item.strip()):
            try:
                parsed_origin = urlsplit(origin)
                parsed_origin.port
            except ValueError:
                errors.append("PORTAL_ALLOWED_ORIGINS 含非法来源地址")
                continue
            if (parsed_origin.scheme != "https" or not parsed_origin.hostname or parsed_origin.username is not None
                    or parsed_origin.password is not None or parsed_origin.path not in {"", "/"}
                    or parsed_origin.query or parsed_origin.fragment):
                errors.append("PORTAL_ALLOWED_ORIGINS 的额外来源必须是精确的 https://主机[:端口]，不能含路径或通配符")
            elif any(ch in "*\\" or ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in parsed_origin.hostname):
                errors.append("PORTAL_ALLOWED_ORIGINS 的主机名不合法，不能含通配符或反斜杠")

        external_base = _text(env, "CHAT_API_BASE_URL", "")
        if external_base:
            problem = _http_url_problem(external_base, "CHAT_API_BASE_URL")
            if problem:
                errors.append(problem)
        else:
            problem = _http_url_problem(_text(env, "API_URL", ""), "API_URL")
            if problem:
                errors.append(problem)
            api_key = _text(env, "API_KEY", "")
            if not api_key or api_key.lower().startswith("sk-xxxx") or api_key.lower() in _KNOWN_PLACEHOLDER_PASSWORDS:
                errors.append("production 模式必须设置真实 API_KEY（不能沿用示例占位值）")
            model_name = _text(env, "MODEL_NAME", "")
            if not model_name or model_name.lower() in _KNOWN_PLACEHOLDER_MODELS:
                errors.append("production 模式必须设置真实 MODEL_NAME（不能沿用示例占位值）")
        _reject_retired_wechat_settings(env, errors)
    else:
        direct_ready = all(_text(env, key, "") for key in ("API_URL", "API_KEY", "MODEL_NAME"))
        external_ready = bool(_text(env, "CHAT_API_BASE_URL", ""))
        if not direct_ready and not external_ready:
            warnings.append("尚未配置完整模型/外部回复服务；服务可启动，但聊天会失败")

    if errors:
        raise ServerConfigError(errors)
    return ServerSettings(
        mode=mode, host=host, port=port, http_max_workers=workers,
        shutdown_grace_seconds=grace, warnings=tuple(warnings),
    )
