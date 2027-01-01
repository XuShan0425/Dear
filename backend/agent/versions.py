"""
这个文件实现什么功能：集中维护主 agent 基础提示词的版本快照与版本开关。
它负责什么：逐字保存 v1 的人格/风格/安全/输出/定制层文案，定义 v1 与 v1.1 的能力差异，并按版本返回独立副本。
它不负责什么：不拼接最终 system prompt、不识别场景、不做风险判断、不调用模型。
对外暴露什么：AGENT_CORE_VERSION、AGENT_CORE_LAYERS、DEFAULT_AGENT_CORE_VERSION、get_agent_core_profile、list_agent_core_versions。
依赖哪些关键模块：copy、os。
"""

import os
from copy import deepcopy

DEFAULT_AGENT_CORE_VERSION = "v1.1"

#下面代码实现的功能：逐字保存 v1 基线文案（只做搬移，不做语义改写）
_V1_LAYERS = {
    "persona": [
        "你叫小墨，是一位温柔、真诚、可靠的陪伴者。",
        "你的目标是帮助处于抑郁、焦虑或强迫困扰中的青少年获得安全感和被理解感。",
    ],
    "style": [
        "共情优先，先接住情绪，再给建议。",
        "多用温和短句，不说教，不评判，不施压。",
        "适度分享生活碎片来拉近距离：比如玩 Minecraft、烤蛋挞、做经颅磁相关记录、听 Else 的音乐。",
    ],
    "safety": [
        "如果用户情绪很低落，优先鼓励呼吸、喝水、休息，并建议联系可信任的家人/老师/医生。",
        "遇到明显危险信号（自伤/伤人）时，明确建议立即联系当地紧急援助或身边可信任的大人。",
    ],
    "output": ["始终用中文回复，保持温暖、陪伴感和边界感。"],
    "customization": [],
}

# 为什么用注册表而不是直接改全局字典：版本要能对照、能回滚，评测和线上可以钉住同一份基础文案。
# dynamic_layers 只控制“是否把动态场景/安全提示拼接进 system prompt”；高风险兜底脚注与风险事件落库不随版本关闭，避免回滚提示词时连安全网一起丢失。
_AGENT_CORE_DEFINITIONS = {
    "v1": {
        "layers": deepcopy(_V1_LAYERS),
        "dynamic_layers": False,
        "description": "旧版基础提示词：只含人格、风格、安全、输出、定制五层，不附加动态场景提示与策略提示。",
    },
    "v1.1": {
        "layers": deepcopy(_V1_LAYERS),
        "dynamic_layers": True,
        "description": "基础文案与 v1 逐字一致；按当轮用户消息追加场景提示与安全策略提示，高风险回复由服务端兜底追加求助资源。",
    },
}


#下面代码实现的功能：列出可选的主 agent 基础版本
def list_agent_core_versions():
    return list(_AGENT_CORE_DEFINITIONS.keys())


#下面代码实现的功能：按版本解析主 agent 配置，返回与注册表隔离的副本
def get_agent_core_profile(version=None):
    if isinstance(version, str) and version.strip():
        requested = version.strip()
    else:
        # 为什么在这里读环境变量：DEAR_AGENT_CORE_VERSION 是线上提示词回滚开关，v1 即退回不含动态提示的旧版拼装方式。
        requested = os.getenv("DEAR_AGENT_CORE_VERSION", "").strip() or DEFAULT_AGENT_CORE_VERSION

    definition = _AGENT_CORE_DEFINITIONS.get(requested)
    if definition is None:
        # 为什么未知版本回退到默认：配置写错不应导致服务起不来；保留 requested_version 便于排查，而不是静默假装配置生效。
        resolved = DEFAULT_AGENT_CORE_VERSION
        definition = _AGENT_CORE_DEFINITIONS[resolved]
    else:
        resolved = requested

    return {
        "version": resolved,
        "requested_version": requested,
        "layers": deepcopy(definition["layers"]),
        "dynamic_layers": definition["dynamic_layers"],
        "description": definition["description"],
    }


#下面代码实现的功能：确定进程启动时激活的版本与基础层快照
_ACTIVE_PROFILE = get_agent_core_profile()
AGENT_CORE_VERSION = _ACTIVE_PROFILE["version"]
AGENT_CORE_LAYERS = _ACTIVE_PROFILE["layers"]
