"""
这个文件实现什么功能：读取并校验微信官方账号接入所需配置。
它负责什么：从环境变量构造不可变配置，校验明文/安全模式、回调凭据与二维码有效期；控制密钥不出现在 repr。
它不负责什么：不访问微信 API、不落库、不签发二维码。
对外暴露什么：WeChatConfig、load_wechat_config。
依赖哪些关键模块：dataclasses、os、urllib.parse。
"""

from dataclasses import dataclass, field
import os
import re
from urllib.parse import urlsplit

DEFAULT_WECHAT_API_BASE = "https://api.weixin.qq.com"
# 官方换取二维码图片的域名与业务 API 不同；把差异放在配置层，避免真实部署把带 ticket 的换图请求发错主机。
DEFAULT_WECHAT_QR_IMAGE_BASE = "https://mp.weixin.qq.com"
DEFAULT_WECHAT_QR_TTL_SECONDS = 1800


@dataclass(frozen=True)
class WeChatConfig:
    app_id: str = ""
    app_secret: str = field(default="", repr=False)
    token: str = field(default="", repr=False)
    aes_key: str = field(default="", repr=False)
    mode: str = "aes"
    original_id: str = ""
    api_base_url: str = DEFAULT_WECHAT_API_BASE
    qr_image_base_url: str = ""
    qr_ttl_seconds: int = DEFAULT_WECHAT_QR_TTL_SECONDS
    errors: tuple = ()

    @property
    def ready(self) -> bool:
        return not self.errors

    def resolved_qr_image_base(self) -> str:
        """官方 API 换图走 mp.weixin.qq.com；受控网关可用独立变量覆盖，未指定时沿用该网关。"""
        if self.qr_image_base_url:
            return self.qr_image_base_url
        if self.api_base_url.rstrip("/") == DEFAULT_WECHAT_API_BASE:
            return DEFAULT_WECHAT_QR_IMAGE_BASE
        return self.api_base_url.rstrip("/")

    def __repr__(self):
        return (
            f"WeChatConfig(mode={self.mode!r}, ready={self.ready!r}, "
            f"original_id={self.original_id!r}, qr_ttl_seconds={self.qr_ttl_seconds!r})"
        )


def load_wechat_config(environ=None) -> WeChatConfig:
    """缺省或只填了一部分时返回不可用配置，而不是让旧 Dear 启动失败。"""
    env = os.environ if environ is None else environ
    app_id = str(env.get("WECHAT_APP_ID", "")).strip()
    app_secret = str(env.get("WECHAT_APP_SECRET", "")).strip()
    token = str(env.get("WECHAT_TOKEN", "")).strip()
    aes_key = str(env.get("WECHAT_ENCODING_AES_KEY", "")).strip()
    mode = str(env.get("WECHAT_ENCRYPT_MODE", "aes")).strip().lower() or "aes"
    original_id = str(env.get("WECHAT_ORIGINAL_ID", "")).strip()
    base = str(env.get("WECHAT_API_BASE_URL", DEFAULT_WECHAT_API_BASE)).strip().rstrip("/")
    image_base = str(env.get("WECHAT_QR_IMAGE_BASE_URL", "")).strip().rstrip("/")
    raw_ttl = str(env.get("WECHAT_QR_TTL_SECONDS", str(DEFAULT_WECHAT_QR_TTL_SECONDS))).strip()

    # 为什么全空也算可用性不足：缺凭据不能启动真实 worker，也不能伪造绑定二维码；但历史页面/本地聊天应该照常工作。
    # 仅看真正的接入凭据；默认基础 URL/TTL 永远非空，不能据此把空配置误判成“有配置但格式错误”。
    if not any((app_id, app_secret, token, aes_key, original_id)):
        return WeChatConfig(mode=mode, api_base_url=base, qr_ttl_seconds=DEFAULT_WECHAT_QR_TTL_SECONDS, errors=("未配置微信接入",))
    errors = []
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", app_id):
        errors.append("WECHAT_APP_ID 缺失或格式不合法")
    if not (1 <= len(app_secret) <= 128) or any(ord(ch) <= 32 or ord(ch) == 127 for ch in app_secret):
        errors.append("WECHAT_APP_SECRET 缺失或格式不合法")
    if not (3 <= len(token) <= 128) or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
        errors.append("WECHAT_TOKEN 缺失或格式不合法")
    if mode not in {"plain", "aes"}:
        errors.append("WECHAT_ENCRYPT_MODE 只能是 aes 或 plain")
    if mode == "aes" and not re.fullmatch(r"[A-Za-z0-9+/]{43}", aes_key):
        errors.append("安全模式需要 43 位 WECHAT_ENCODING_AES_KEY")
    if original_id and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", original_id):
        errors.append("WECHAT_ORIGINAL_ID 格式不合法")
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        errors.append("WECHAT_API_BASE_URL 格式不合法")
    if image_base:
        parsed_image = urlsplit(image_base)
        if parsed_image.scheme not in {"http", "https"} or not parsed_image.netloc or parsed_image.username or parsed_image.password or parsed_image.query or parsed_image.fragment:
            errors.append("WECHAT_QR_IMAGE_BASE_URL 格式不合法")
    try:
        ttl = int(raw_ttl)
    except (TypeError, ValueError):
        ttl = 0
    if not (300 <= ttl <= 2592000):
        errors.append("WECHAT_QR_TTL_SECONDS 需在 300..2592000 之间")
    return WeChatConfig(
        app_id=app_id, app_secret=app_secret, token=token, aes_key=aes_key,
        mode=mode, original_id=original_id, api_base_url=base,
        qr_image_base_url=image_base,
        qr_ttl_seconds=ttl, errors=tuple(errors),
    )
