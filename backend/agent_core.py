"""
这个文件实现什么功能：作为旧版 `backend.agent_core` 的兼容门面，继续向路由层/脚本/文档暴露稳定入口。
它负责什么：再导出当前生效的版本号、基础层配置、system prompt 与 messages 构建函数。
它不负责什么：不再承载具体 prompt 文本或拼接逻辑；具体实现位于 backend.agent 包（versions/pipeline/scenes/policy/sanitize）。
对外暴露什么：AGENT_CORE_VERSION、AGENT_CORE_LAYERS、build_system_prompt、build_agent_messages。
依赖哪些关键模块：backend.agent.versions、backend.agent.pipeline。
"""

from backend.agent.pipeline import build_agent_messages, build_system_prompt
from backend.agent.versions import AGENT_CORE_LAYERS, AGENT_CORE_VERSION

__all__ = [
    "AGENT_CORE_VERSION",
    "AGENT_CORE_LAYERS",
    "build_system_prompt",
    "build_agent_messages",
]
