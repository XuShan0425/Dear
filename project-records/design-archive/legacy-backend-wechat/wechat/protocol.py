"""
这个文件实现什么功能：安全解析微信普通消息/事件 XML，并归一化为最小入站记录。
它负责什么：限制报文大小、拒绝 DTD/实体和嵌套结构、校验官方字段、只保留文本正文或事件路由所需字段；超长文字在本层只是透传，由 worker 决定产品回复。
它不负责什么：不验签、不解密、不鉴权绑定、不持久化，也不保存图片/语音等媒体内容。
对外暴露什么：WeChatProtocolError、WeChatInbound、parse_envelope、parse_inbound_message。
依赖哪些关键模块：dataclasses、re、xml.etree.ElementTree。
"""
from dataclasses import dataclass
import re
import xml.etree.ElementTree as ET

# 协议层只挡住会造成解析/存储滥用的超大报文，产品限制（4000 字）由 worker 统一给温和提示。
# 16000 个字符按 UTF-8 上界（含四字节 emoji）仍小于 128 KiB；加密信封 Base64 后也留在 crypto 的 256 KiB 上限内。
MAX_XML_BYTES = 128 * 1024
MAX_TEXT_CHARS = 16000
_OPENID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_NUMBER_RE = re.compile(r"[0-9]{1,24}")
_FORBIDDEN_XML_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class WeChatProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class WeChatInbound:
    msg_type: str
    openid: str
    create_time: int
    msg_id: str = ""
    content: str = ""
    event: str = ""
    event_key: str = ""

    @property
    def kind(self) -> str:
        if self.msg_type == "text":
            return "text"
        if self.msg_type == "event":
            return "event"
        return "unsupported"


def _parse_fields(raw: bytes) -> dict:
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > MAX_XML_BYTES:
        raise WeChatProtocolError("XML 为空或超过大小限制")
    # 为什么先拒绝 DTD/实体：不依赖解析器是否扩展实体，直接消除 XXE 与实体膨胀的攻击面。
    if _FORBIDDEN_XML_RE.search(bytes(raw)):
        raise WeChatProtocolError("不接受带 DTD 或实体声明的 XML")
    try:
        root = ET.fromstring(bytes(raw), parser=ET.XMLParser())
    except (ET.ParseError, ValueError) as exc:
        raise WeChatProtocolError("XML 格式不合法") from exc
    if root.tag != "xml":
        raise WeChatProtocolError("XML 根节点不是 xml")
    fields = {}
    children = list(root)
    if len(children) > 64:
        raise WeChatProtocolError("XML 字段过多")
    for child in children:
        tag = child.tag
        if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", tag):
            raise WeChatProtocolError("XML 字段名不合法")
        if len(child) or tag in fields:
            raise WeChatProtocolError("XML 不支持嵌套或重复字段")
        value = child.text
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise WeChatProtocolError("XML 字段值不合法")
        fields[tag] = value
    return fields


def parse_envelope(raw: bytes) -> dict:
    fields = _parse_fields(raw)
    encrypted = fields.get("Encrypt", "")
    if not isinstance(encrypted, str) or not encrypted or len(encrypted) > 300000:
        raise WeChatProtocolError("缺少合法的 Encrypt 字段")
    return fields


def _required(fields: dict, key: str, max_length: int = 256) -> str:
    value = fields.get(key)
    if not isinstance(value, str) or not value or len(value) > max_length:
        raise WeChatProtocolError(f"缺少或非法的 {key} 字段")
    return value


def parse_inbound_message(xml_text: str, expected_account: str = "") -> WeChatInbound:
    if not isinstance(xml_text, str):
        raise WeChatProtocolError("解密结果不是文本")
    fields = _parse_fields(xml_text.encode("utf-8"))
    to_user = _required(fields, "ToUserName", 64)
    # 明文没有 appid 保护，配置了原始 ID 时确认消息确实是发给这个公众号的，减少串号输入。
    if expected_account and to_user != expected_account:
        raise WeChatProtocolError("消息接收方与配置不匹配")
    openid = _required(fields, "FromUserName", 128)
    if not _OPENID_RE.fullmatch(openid):
        raise WeChatProtocolError("OpenID 格式不合法")
    create_raw = _required(fields, "CreateTime", 12)
    if not create_raw.isdigit():
        raise WeChatProtocolError("CreateTime 格式不合法")
    msg_type = _required(fields, "MsgType", 32)
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", msg_type):
        raise WeChatProtocolError("MsgType 格式不合法")
    create_time = int(create_raw)
    if msg_type == "event":
        event = _required(fields, "Event", 64)
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", event):
            raise WeChatProtocolError("Event 格式不合法")
        event_key = fields.get("EventKey", "")
        if not isinstance(event_key, str) or len(event_key) > 256:
            raise WeChatProtocolError("EventKey 格式不合法")
        return WeChatInbound(msg_type="event", openid=openid, create_time=create_time,
                             event=event, event_key=event_key)
    msg_id = _required(fields, "MsgId", 24)
    if not _NUMBER_RE.fullmatch(msg_id):
        raise WeChatProtocolError("MsgId 格式不合法")
    if msg_type == "text":
        content = fields.get("Content", "")
        if not isinstance(content, str) or len(content) > MAX_TEXT_CHARS:
            raise WeChatProtocolError("文本内容超过长度限制")
        return WeChatInbound(msg_type="text", openid=openid, create_time=create_time,
                             msg_id=msg_id, content=content)
    # 本期只支持文字：图片/语音/视频等只留下类型与去重编号，不读取媒体 ID，更不把二进制写到磁盘。
    return WeChatInbound(msg_type=msg_type, openid=openid, create_time=create_time, msg_id=msg_id)
