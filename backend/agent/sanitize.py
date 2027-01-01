"""
这个文件实现什么功能：清洗进入主 agent 的用户消息与客户端历史。
它负责什么：去除不可见控制字符、统一换行、限制历史条数与单条长度、去掉旧前端在 history 末尾重复携带的当前消息。
它不负责什么：不做风险判断、不读写数据库、不生成提示词、不替调用方决定超长消息的业务报错文案。
对外暴露什么：clean_text、clean_user_message、sanitize_history。
依赖哪些关键模块：backend.constants。
"""

from backend.constants import MAX_HISTORY_ITEM_CHARS, MAX_HISTORY_ITEMS

# 为什么用 translate 而不是正则：只剔除终端/日志里不可见的控制字符，保留换行与制表符，让用户正常的换行表达不被破坏。
_CONTROL_CHAR_CODEPOINTS = {code: None for code in range(0x00, 0x20) if code not in (0x09, 0x0A, 0x0D)}
_CONTROL_CHAR_CODEPOINTS[0x7F] = None


#下面代码实现的功能：清洗单段文本并按需截断
def clean_text(value, max_chars=None):
    if not isinstance(value, str):
        return ""
    text = value.translate(_CONTROL_CHAR_CODEPOINTS)
    text = text.replace(chr(13) + chr(10), chr(10)).replace(chr(13), chr(10)).strip()
    if max_chars is not None and len(text) > max_chars:
        text = text[:max_chars].rstrip()
    return text


#下面代码实现的功能：清洗当前用户消息（不截断，超长由接口层明确拒绝）
def clean_user_message(raw_message):
    return clean_text(raw_message)


#下面代码实现的功能：清洗客户端携带的历史消息
def sanitize_history(raw_history, *, exclude_trailing_user=None):
    if not isinstance(raw_history, list):
        return []

    cleaned = []
    for item in raw_history:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in {"user", "assistant"}:
            continue
        text = clean_text(item.get("content"), MAX_HISTORY_ITEM_CHARS)
        if not text:
            continue
        cleaned.append({"role": role, "content": text})

    # 为什么只去掉末尾一条重复：旧版前端会把刚追加的当前消息再放进 history，造成模型看到两次相同提问；
    # 只比对末尾一条，避免把用户连续两次真的发同一句话误删。
    trailing_user = clean_text(exclude_trailing_user, MAX_HISTORY_ITEM_CHARS)
    if trailing_user and cleaned and cleaned[-1]["role"] == "user" and cleaned[-1]["content"] == trailing_user:
        cleaned.pop()

    return cleaned[-MAX_HISTORY_ITEMS:]
