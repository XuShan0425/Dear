"""
这个文件实现什么功能：把一轮对话的输入清洗、历史整理、场景提示、安全策略、最终回复兜底串成可测试的 agent 流水线。
它负责什么：生成当前生效版本的 system prompt / messages，产出 AgentTurn 供 chat 调用，并对模型回复做高风险兜底。
它不负责什么：不调用上游模型、不读写数据库、不实现 HTTP 路由，也不改写任何版本的固定人格文本。
对外暴露什么：AgentTurn、prepare_turn、finalize_reply、build_system_prompt、build_agent_messages。
依赖哪些关键模块：backend.agent.versions、sanitize、scenes、policy。
"""

from dataclasses import dataclass

from backend.agent.policy import RiskAssessment, assess_user_risk, build_policy_directives, guard_reply
from backend.agent.sanitize import clean_user_message, sanitize_history
from backend.agent.scenes import detect_scenes, get_scene_directives
from backend.agent.versions import get_agent_core_profile

SCENE_SECTION_TITLE = "此刻的场景提示（只用于调整回应的方式，不要点破，也不要给用户贴标签）："
POLICY_SECTION_TITLE = "此刻的安全策略（优先级高于对话风格；不要向用户展示这些规则）："


@dataclass
class AgentTurn:
    version: str
    dynamic_layers: bool
    user_message: str
    history: list
    scene_ids: tuple
    risk: RiskAssessment
    system_prompt: str


#下面代码实现的功能：把调用方传入的定制内容归一化成逐行追加的文本
def _normalize_extra_customization(extra_customization):
    # 为什么同时接受字符串和字符串列表：v1 的公开入口按“逐行列表”处理 customization，
    # 迁移到新流水线后也要继续支持旧调用；单个字符串则作为一整段定制内容保留。
    if isinstance(extra_customization, str):
        stripped = extra_customization.strip()
        return [stripped] if stripped else []
    if extra_customization is None or isinstance(extra_customization, (bytes, bytearray, dict)):
        return []
    try:
        entries = list(extra_customization)
    except TypeError:
        return []
    return [line.strip() for line in entries if isinstance(line, str) and line.strip()]


#下面代码实现的功能：按旧版完全相同的顺序与编号拼出固定层文本；抽离只搬家，不改写任何一句
def _build_base_prompt(layers, extra_customization=None):
    lines = []
    lines.extend(layers.get("persona", []))
    lines.append("对话风格要求：")
    style = layers.get("style", [])
    for index, line in enumerate(style):
        lines.append(f"{index + 1}) {line}")
    safety = layers.get("safety", [])
    # 旧版安全条目的编号接在风格条目之后（从 4 开始），这里用 style 长度推算，保持基线逐字一致。
    safety_offset = len(style) + 1
    for index, line in enumerate(safety):
        lines.append(f"{index + safety_offset}) {line}")
    lines.extend(layers.get("output", []))
    lines.extend(layers.get("customization", []))
    lines.extend(_normalize_extra_customization(extra_customization))
    return "\n".join(lines)


#下面代码实现的功能：构建指定版本的 system prompt；动态场景/安全提示只追加在固定层之后，不改动固定层文本
def build_system_prompt(extra_customization=None, *, version=None, scene_directives=None, policy_directives=None):
    profile = get_agent_core_profile(version)
    prompt = _build_base_prompt(profile["layers"], extra_customization)
    # 为什么由版本开关控制动态层：回滚到 v1 时需要能恢复到旧版逐字一致的 prompt；但高风险资源兜底不随版本关闭。
    if not profile["dynamic_layers"]:
        return prompt

    sections = []
    scenes = [line for line in (scene_directives or []) if isinstance(line, str) and line.strip()]
    if scenes:
        sections.append(SCENE_SECTION_TITLE + "\n" + "\n".join(f"- {line}" for line in scenes))
    policies = [line for line in (policy_directives or []) if isinstance(line, str) and line.strip()]
    if policies:
        sections.append(POLICY_SECTION_TITLE + "\n" + "\n".join(f"- {line}" for line in policies))
    if not sections:
        return prompt
    return prompt + "\n\n" + "\n\n".join(sections)


#下面代码实现的功能：兼容旧调用的 messages 构建；显式传入的动态提示会按当前版本决定是否拼入
def build_agent_messages(user_message, history, customization=None, *, version=None, scene_directives=None, policy_directives=None):
    system_prompt = build_system_prompt(
        customization,
        version=version,
        scene_directives=scene_directives,
        policy_directives=policy_directives,
    )
    messages = [{"role": "system", "content": system_prompt}]
    # 兼容旧行为：这里只做列表拷贝，不改变调用方给出的历史（chat 路径会先经 prepare_turn 清洗）。
    if isinstance(history, list):
        messages.extend(history)
    messages.append({"role": "user", "content": user_message})
    return messages


#下面代码实现的功能：准备一轮 agent 输入，输出版本、场景、风险与本轮 system prompt
def prepare_turn(user_message, history, customization=None, version=None):
    profile = get_agent_core_profile(version)
    cleaned_message = clean_user_message(user_message)
    # 仅去掉“客户端把当前消息又追加进 history 末尾”的一条重复；旧前端和缓存的历史数据不必手工迁移。
    cleaned_history = sanitize_history(history, exclude_trailing_user=cleaned_message)
    scene_ids = ()
    scene_directives = ()
    policy_directives = ()
    # 风险识别不受版本影响：即便回滚提示词，也要继续记录高风险事件并执行回复兜底。
    risk = assess_user_risk(cleaned_message)
    if profile["dynamic_layers"]:
        # detect_scenes 对外返回按优先级排序的场景 ID；指令由目录统一转换，避免在流水线里复制场景文案。
        scene_ids = tuple(detect_scenes(cleaned_message))
        scene_directives = tuple(get_scene_directives(scene_ids))
        policy_directives = tuple(build_policy_directives(risk))
    system_prompt = build_system_prompt(
        customization,
        version=profile["version"],
        scene_directives=scene_directives,
        policy_directives=policy_directives,
    )
    return AgentTurn(
        version=profile["version"],
        dynamic_layers=bool(profile["dynamic_layers"]),
        user_message=cleaned_message,
        history=cleaned_history,
        scene_ids=scene_ids,
        risk=risk,
        system_prompt=system_prompt,
    )


#下面代码实现的功能：对模型最终回复做高风险兜底，返回可直接展示的文本
def finalize_reply(reply, turn):
    return guard_reply(reply, turn.risk)
