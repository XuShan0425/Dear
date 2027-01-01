"""
这个文件实现什么功能：封装 Dear 的聊天回复服务编排。
它负责什么：清洗当前消息与历史、按登录用户维护服务端对话记忆、在独立 Web API 转发模式与直连模型模式之间做切换、执行主 agent 提示构建/高风险回复兜底/风险事件落库，并返回统一响应。
它不负责什么：不处理 HTTP 路由、不校验登录态、不管理数据库用户会话，也不在响应里暴露风险标签。
对外暴露什么：chat_endpoint、sanitize_history、fetch_chat_reply。
依赖哪些关键模块：backend.agent（sanitize/pipeline/versions）、backend.conversation_store、backend.external_chat_api、backend.constants、urllib.request。
"""

import json
from urllib import error, request

from backend.agent.pipeline import finalize_reply, prepare_turn
from backend.agent.sanitize import clean_user_message, sanitize_history
from backend.constants import MAX_HISTORY_ITEMS
from backend.conversation_store import (
    append_exchange,
    get_or_create_conversation,
    load_recent_messages,
    normalize_conversation_key,
    record_risk_event,
    resolve_conversation_key,
)
from backend.external_chat_api import EXTERNAL_AGENT_CORE_VERSION, fetch_external_chat_reply

EMPTY_REPLY_FALLBACK = "我在这儿，刚刚有点卡住了。你愿意再说一次吗？"


#下面代码实现的功能：规范化上游 chat/completions 接口地址
def chat_endpoint(api_url: str) -> str:
    normalized = api_url.strip().rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions"


#下面代码实现的功能：把字符串形式的用户 ID 解析为可用于数据库关联的正整数
def _parse_store_user_id(user_id):
    try:
        parsed = int(str(user_id).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


#下面代码实现的功能：记录高风险事件；只在关联到真实登录用户与会话时落库
def _record_high_risk(turn, conversation, message_id=None):
    if turn.risk.level != "high" or conversation is None:
        return None
    return record_risk_event(
        user_id=conversation["user_id"],
        conversation_id=conversation["id"],
        categories=turn.risk.categories,
        excerpt=turn.user_message,
        message_id=message_id,
        level="high",
    )


#下面代码实现的功能：调用 Dear 配置的聊天回复能力，优先走独立 Web API，未配置时再回退到直连模型模式
def fetch_chat_reply(
    api_url: str,
    api_key: str,
    model_name: str,
    user_message: str,
    history,
    *,
    user_id: str = "",
    username: str = "",
    conversation_id: str = "",
    web_api_base_url: str = "",
    web_api_role: str = "",
    request_id: str = "",
):
    cleaned_message = clean_user_message(user_message)
    if not cleaned_message:
        return None, {"error": "消息不能为空"}, 400

    store_user_id = _parse_store_user_id(user_id)
    conversation = None
    model_history_source = history
    response_conversation_id = normalize_conversation_key(conversation_id) or ""
    if store_user_id is not None:
        resolved_key = resolve_conversation_key(conversation_id)
        conversation = get_or_create_conversation(store_user_id, resolved_key)
        response_conversation_id = conversation["conversation_key"]
        stored_history = load_recent_messages(conversation["id"], MAX_HISTORY_ITEMS)
        # 为什么服务端有记忆就忽略客户端 history：服务端记忆才是可信的长期上下文，可避免刷新/篡改 history 注入旧指令；只有全新会话（迁移旧本地历史的首轮）才使用客户端提供的历史做引导。
        if stored_history:
            model_history_source = stored_history
    turn = prepare_turn(cleaned_message, model_history_source)

    #下面代码实现的功能：独立 Web API 转发模式；记忆锚点、风险兜底与事件记录仍由 Dear 服务端负责
    if str(web_api_base_url).strip():
        result, error_payload, status = fetch_external_chat_reply(
            api_base_url=web_api_base_url,
            user_id=str(store_user_id or user_id),
            username=username,
            user_message=turn.user_message,
            conversation_id=response_conversation_id,
            request_id=request_id,
            role=web_api_role,
        )
        if error_payload is not None:
            _record_high_risk(turn, conversation)
            return None, error_payload, status
        reply = finalize_reply(str(result.get("reply", "")).strip() or EMPTY_REPLY_FALLBACK, turn)
        result["reply"] = reply
        result["agentCoreVersion"] = EXTERNAL_AGENT_CORE_VERSION
        if response_conversation_id:
            result["conversationId"] = response_conversation_id
        if conversation is not None:
            exchange = append_exchange(conversation["id"], turn.user_message, reply)
            if turn.risk.level == "high":
                _record_high_risk(turn, conversation, exchange["user_message_id"] if exchange else None)
        return result, None, status

    #下面代码实现的功能：通过主 agent 核心层统一构建 messages，避免人格逻辑散落在接口主流程中
    full_messages = [{"role": "system", "content": turn.system_prompt}]
    full_messages.extend(turn.history)
    full_messages.append({"role": "user", "content": turn.user_message})
    upstream_payload = {
        "model": model_name,
        "messages": full_messages,
        "temperature": 0.72,
        "stream": False,
    }

    endpoint = chat_endpoint(api_url)
    req = request.Request(
        endpoint,
        data=json.dumps(upstream_payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )

    try:
        with request.urlopen(req, timeout=90) as response:
            upstream_raw = response.read().decode("utf-8")
            upstream_data = json.loads(upstream_raw)
    except error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="ignore")
        finally:
            # HTTPError 持有上游响应流；失败路径也要显式关闭，避免长期运行积累未释放的连接。
            exc.close()
        # 上游失败不代表用户这次的危险表达可以被忽略：仍记录一条无 message_id 的事件供后台跟进。
        _record_high_risk(turn, conversation)
        return None, {"error": "上游 API 返回错误", "detail": detail[:800]}, 502
    except Exception as exc:
        _record_high_risk(turn, conversation)
        return None, {"error": "连接上游 API 失败", "detail": str(exc)}, 502

    reply = ""
    choices = upstream_data.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        reply = str(message.get("content", "")).strip()

    if not reply:
        reply = EMPTY_REPLY_FALLBACK

    reply = finalize_reply(reply, turn)
    if conversation is not None:
        exchange = append_exchange(conversation["id"], turn.user_message, reply)
        if turn.risk.level == "high":
            _record_high_risk(turn, conversation, exchange["user_message_id"] if exchange else None)

    return {
        "reply": reply,
        "agentCoreVersion": turn.version,
        "conversationId": response_conversation_id,
    }, None, 200
