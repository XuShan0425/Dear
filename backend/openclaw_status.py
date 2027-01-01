"""
这个文件实现什么功能：读取 OpenClaw 微信通道的本机接入就绪状态，供 Dear 账号门户与管理后台如实展示。
它负责什么：只读检测 openclaw 命令与 OpenClaw 状态目录是否存在，返回稳定的状态码、公开说明与官方操作边界；不生成或伪造二维码，不启动登录，不发送微信消息，不导入旧公众号运行时。
它不负责什么：不安装 OpenClaw、不运行扫码登录、不读取或回传 OpenClaw 凭据与聊天内容；检测到命令或目录不等于微信已授权、Gateway 在线或消息可送达。
对外暴露什么：OPENCLAW_CHANNEL_ID、OPENCLAW_PLUGIN、inspect_openclaw_runtime、build_portal_channel_status。
依赖哪些关键模块：标准库 os、shutil、pathlib、datetime；腾讯维护的 OpenClaw 外部插件由部署者独立安装，本模块不导入它。
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil

OPENCLAW_CHANNEL_ID = "openclaw-weixin"
OPENCLAW_PLUGIN = "@tencent-weixin/openclaw-weixin"
OPENCLAW_DOCS_URL = "https://docs.openclaw.ai/channels/wechat"


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def inspect_openclaw_runtime(env=None):
    """仅做不会改变系统的轻量探测；任何不确定状态都返回不可用。"""
    source = os.environ if env is None else env
    cli_detected = bool(shutil.which("openclaw"))
    raw_state_dir = str(source.get("OPENCLAW_STATE_DIR", "") or "").strip()
    # 官方默认把扫码后的账号凭据存入 ~/.openclaw；这里只判断目录存在，绝不列出或读取其中的文件。
    state_dir = Path(raw_state_dir).expanduser() if raw_state_dir else Path.home() / ".openclaw"
    try:
        state_directory_detected = state_dir.is_dir()
    except OSError:
        state_directory_detected = False
    if not cli_detected:
        state = "cli_missing"
        label = "尚未接入"
        title = "OpenClaw 微信服务尚未接入"
        summary = "部署主机未检测到 openclaw 命令。当前不会生成登录二维码，微信消息也不会进入 Dear。"
        detail = "请先由部署者按 OpenClaw 官方文档安装 Gateway 与腾讯维护的微信插件；接入完成前，网页注册和登录仍可正常使用。"
    else:
        state = "unverified"
        label = "待验证"
        title = "检测到 OpenClaw，但尚不能确认微信在线"
        summary = "主机上存在 openclaw 命令。这只说明命令可见，不等于 Gateway 在线、插件已启用或微信账号已授权。"
        detail = "官网不会启动或冒充官方扫码登录。请部署者在 Gateway 所在机器检查插件与通道状态，确认真实可用后再更新本实例的接入说明。"
    return {
        "provider": "openclaw",
        "channel_id": OPENCLAW_CHANNEL_ID,
        "plugin": OPENCLAW_PLUGIN,
        "state": state,
        "state_label": label,
        "title": title,
        "summary": summary,
        "detail": detail,
        "available": False,
        "connected": False,
        "qr_supported_on_site": False,
        "cli_detected": cli_detected,
        "state_directory_detected": state_directory_detected,
        "checked_at": _utc_now_iso(),
        "docs_url": OPENCLAW_DOCS_URL,
        "official_steps": [
            "在运行 OpenClaw Gateway 的机器安装并启用腾讯维护的 openclaw-weixin 插件。",
            "在同一台机器运行 openclaw channels login --channel openclaw-weixin，启动官方 QR 登录。",
            "由本人用手机微信扫码并确认；登录凭据由 OpenClaw 保存在自己的状态目录。",
        ],
        "boundary": "这是 OpenClaw Gateway 侧的微信通道授权，不是关注公众号、公众号自动回复或 Dear 注册用户的专属绑定码；Dear 官网当前不生成二维码。",
    }


def build_portal_channel_status():
    """对外只暴露展示所需字段，避免将主机路径、命令探测细节暴露给普通用户。"""
    info = inspect_openclaw_runtime()
    return {
        "provider": info["provider"],
        "channel_id": info["channel_id"],
        "plugin": info["plugin"],
        "state": info["state"],
        "state_label": info["state_label"],
        "title": info["title"],
        "summary": info["summary"],
        "detail": info["detail"],
        "available": info["available"],
        "connected": info["connected"],
        "qr_supported_on_site": info["qr_supported_on_site"],
        "checked_at": info["checked_at"],
    }
