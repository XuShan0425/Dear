"""
这个文件实现什么功能：微信接入子包的公开入口。
它负责什么：导出配置、协议、API、运行时与门户错误类型，让 HTTP/后台服务无需了解内部模块布局。
它不负责什么：不在导入时联网、不读取 .env、不初始化数据库或启动线程。
对外暴露什么：WeChatConfig、load_wechat_config、WeChatService、WeChatRuntime、PortalError。
依赖哪些关键模块：同目录的 config、runtime。
"""
from .config import WeChatConfig, load_wechat_config
from .runtime import PortalError, WeChatRuntime, WeChatService

__all__ = ["WeChatConfig", "load_wechat_config", "WeChatService", "WeChatRuntime", "PortalError"]
