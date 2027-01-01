"""
这个文件实现什么功能：微信回调验签、绑定事件路由、官网二维码服务，以及后台入站/出站处理器。
它负责什么：用官方安全模式解密入站包，快速排重并返回空 200；固定受理时的账号/绑定代次，解绑后撤销并丢弃旧任务；复用 Dear 主 agent 与记忆处理文字；高风险即便未绑定或模型失败也保留安全资源；按官方接口发送文字并有限重试。
它不负责什么：不启动 HTTP 服务、不渲染页面、不自动关注或群发、不存媒体、不保证外呼一定送达或撤回已在途的发送，也不把微信平台或远程模型描述为不可见。
对外暴露什么：WeChatService、WeChatRuntime、PortalError、WeChatSignatureError、split_outbound_text。
依赖哪些关键模块：wechat.config/client/crypto/protocol/store、backend.agent.policy/sanitize、backend.chat（默认适配器）。
"""
from datetime import timedelta
import hashlib
import logging
import os
import re
import secrets
import threading
import time

from backend.agent.policy import assess_user_risk, guard_reply
from backend.agent.sanitize import clean_user_message
from .client import WeChatAPIError, WeChatAPIClient
from .config import WeChatConfig
from .crypto import WeChatCrypto, WeChatCryptoError, verify_signature
from .protocol import WeChatInbound, WeChatProtocolError, parse_envelope, parse_inbound_message
from . import store

LOGGER = logging.getLogger(__name__)
SCENE_PREFIX = "d1_"
MAX_OUTBOX_ATTEMPTS = 3
REPLY_CHUNK_BYTES = 1800
MAX_REPLY_PARTS = 5
MAX_REPLY_CHARS = 20000
_QR_ISSUE_LOCK = threading.Lock()

BIND_SUCCESS = "绑定好了，这里是小墨。以后想说什么，都可以在这儿慢慢打给我。"
ALREADY_BOUND = "这个微信已经和这个 Dear 账号连在一起了。想说什么，直接发文字给我就好。"
OPENID_BOUND_OTHER = "这个微信已经绑定了另一个 Dear 账号。请先在原来账号的官网里解绑，再来连接现在的账号。"
USER_BOUND_OTHER = "这个 Dear 账号已经绑定了另一个微信。请先在官网解绑，再重新扫码。"
INVALID_QR = "这个二维码已经失效，或者不是有效的绑定码。回到 Dear 官网登录后重新生成一个，再用微信扫一下就好。"
UNBOUND = "我还没认出这是谁的微信。先到 Dear 官网登录你的账号，生成专属二维码，再用微信扫一下，就能在这里跟我聊天了。"
UNSUPPORTED = "我暂时只能读文字，还看不了图片、听不了语音或视频。你可以把想说的打成字发给我。"
EMPTY_TEXT = "你可以把想说的打成字发给我，我会在这儿看。"
TOO_LONG = "这段话有点长，微信这边一次接不住。可以分几段慢慢发给我。"
MODEL_FAILURE = "我刚刚有点没接上，不是你说得不对。过一会儿再跟我说一句，好吗？"
RETURN_BOUND = "你回来啦。想说什么，像刚才一样发文字给我就好。"
OVERFLOW_NOTE = "（中间有一段比较长，微信这边先收起来了。我还在这儿，你可以让我接着说。）"


class PortalError(Exception):
    def __init__(self, message: str, status: int):
        self.message = message
        self.status = status
        super().__init__(message)


class WeChatSignatureError(ValueError):
    pass


def split_outbound_text(text: str, max_bytes: int = REPLY_CHUNK_BYTES, max_parts: int = MAX_REPLY_PARTS) -> list:
    """按 UTF-8 字节安全切分；超长时只承诺送达开头和带安全资源的结尾，中间明确告知未送达，不静默丢弃。"""
    if not isinstance(text, str) or not text:
        return []
    if max_bytes < 128 or max_parts < 1:
        raise ValueError("切分限制过小")
    parts = []
    buffer = ""
    for char in text:
        if len((buffer + char).encode("utf-8")) > max_bytes:
            parts.append(buffer)
            buffer = char
        else:
            buffer += char
    if buffer:
        parts.append(buffer)
    if len(parts) <= max_parts:
        return parts
    if max_parts < 3:
        return [parts[-1]]
    return parts[:max_parts - 2] + [OVERFLOW_NOTE, parts[-1]]


def _default_chat_adapter(*, user_id, username, conversation_key, message, request_id):
    # 延迟导入：既有服务/测试仍可在加载环境变量后再构造数据库和微信配置，不增加旧模块间循环依赖。
    from backend.chat import fetch_chat_reply
    data, error_payload, status = fetch_chat_reply(
        os.getenv("API_URL", ""), os.getenv("API_KEY", ""), os.getenv("MODEL_NAME", ""),
        message, [], user_id=str(user_id), username=username, conversation_id=conversation_key,
        web_api_base_url=os.getenv("CHAT_API_BASE_URL", ""),
        web_api_role=os.getenv("CHAT_API_ROLE", ""), request_id=request_id,
    )
    return data, error_payload, status


class WeChatService:
    def __init__(self, config: WeChatConfig, *, client=None, chat_fn=None, now_fn=None, retry_base_seconds: float = 2):
        if not config.ready:
            raise ValueError("微信配置不完整")
        self.config = config
        self.client = client or WeChatAPIClient(config)
        self.chat_fn = chat_fn or _default_chat_adapter
        self.now_fn = now_fn or store.now_utc
        self.retry_base_seconds = max(0, float(retry_base_seconds))
        self.crypto = WeChatCrypto(config.token, config.aes_key, config.app_id) if config.mode == "aes" else None

    # ---------- 官方回调入口与绑定 ----------
    def _verify_url(self, params: dict) -> str:
        timestamp = params.get("timestamp", "")
        nonce = params.get("nonce", "")
        echostr = params.get("echostr", "")
        if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{1,20}", timestamp or ""):
            raise WeChatSignatureError("timestamp 不合法")
        if not isinstance(nonce, str) or not (1 <= len(nonce) <= 128) or any(ord(ch) < 33 or ord(ch) > 126 for ch in nonce):
            raise WeChatSignatureError("nonce 不合法")
        if not isinstance(echostr, str) or not (1 <= len(echostr) <= 2048) or any(ord(ch) < 33 or ord(ch) > 126 for ch in echostr):
            raise WeChatSignatureError("echostr 不合法")
        # 官方 URL 验证使用 token/timestamp/nonce 三项签名，安全模式也原样回显 echostr；POST 才使用四段 msg_signature。
        if not verify_signature(self.config.token, timestamp, nonce, params.get("signature", "")):
            raise WeChatSignatureError("URL 验签失败")
        return echostr

    def _decode_callback(self, params: dict, raw_body: bytes) -> WeChatInbound:
        timestamp = params.get("timestamp", "")
        nonce = params.get("nonce", "")
        if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{1,20}", timestamp or ""):
            raise WeChatSignatureError("timestamp 不合法")
        if not isinstance(nonce, str) or not (1 <= len(nonce) <= 128) or any(ord(ch) < 33 or ord(ch) > 126 for ch in nonce):
            raise WeChatSignatureError("nonce 不合法")
        if self.config.mode == "aes":
            try:
                envelope = parse_envelope(raw_body)
                encrypted = envelope["Encrypt"]
            except WeChatProtocolError as exc:
                raise WeChatProtocolError("无法读取加密信封") from exc
            if not self.crypto.verify_encrypted(timestamp, nonce, params.get("msg_signature", ""), encrypted):
                raise WeChatSignatureError("消息验签失败")
            try:
                plaintext = self.crypto.decrypt(encrypted)
            except WeChatCryptoError as exc:
                raise WeChatSignatureError("消息解密校验失败") from exc
            return parse_inbound_message(plaintext, self.config.original_id)
        if not verify_signature(self.config.token, timestamp, nonce, params.get("signature", "")):
            raise WeChatSignatureError("消息验签失败")
        return parse_inbound_message(raw_body.decode("utf-8"), self.config.original_id)

    def verify_url(self, params: dict) -> str:
        return self._verify_url(params)

    def handle_callback(self, params: dict, raw_body: bytes) -> tuple:
        """验签/解密失败抛错；合法包完成持久排重或绑定后立即返回空串，模型调用由后台 worker 执行。"""
        inbound = self._decode_callback(params, raw_body)
        self._accept_inbound(inbound, self.now_fn())
        return 200, ""

    @staticmethod
    def _event_dedupe(inbound: WeChatInbound) -> str:
        key_hash = hashlib.sha256(inbound.event_key.encode("utf-8")).hexdigest()[:16]
        return f"evt:{inbound.openid}:{inbound.create_time}:{inbound.event}:{key_hash}"

    def _accept_inbound(self, inbound: WeChatInbound, now) -> None:
        if inbound.kind == "text":
            store.accept_text(f"msg:{inbound.openid}:{inbound.msg_id}", inbound.openid, inbound.content, now)
            return
        if inbound.kind == "unsupported":
            store.accept_automatic_reply(
                f"media:{inbound.openid}:{inbound.msg_id}", "unsupported", inbound.openid, [UNSUPPORTED], now, "unsupported_type"
            )
            return
        self._accept_event(inbound, now)

    def _queue_notice(self, inbound_id: int, openid: str, text: str, now, prefix: str = "auto", owner=None) -> None:
        item = {"dedupe_key": f"{prefix}:{inbound_id}:0", "openid": openid, "content": text}
        if owner is None:
            store.enqueue_outbox_current([item], now)
        else:
            store.enqueue_outbox_for_owner([item], now, owner_user_id=owner[0], binding_token=owner[1])

    def _accept_event(self, inbound: WeChatInbound, now) -> None:
        dedupe_key = self._event_dedupe(inbound)
        event = inbound.event.lower()
        scene = None
        if event in {"subscribe", "scan"}:
            candidate = inbound.event_key
            if event == "subscribe" and candidate.startswith("qrscene_"):
                candidate = candidate[len("qrscene_"):]
            elif event == "subscribe":
                candidate = ""
            if candidate.startswith(SCENE_PREFIX):
                scene = candidate
        if scene is not None:
            # 尝试绑定，包括超长/已过期/非本系统的 d1_ 场景；所有分支给固定提示并消费同一个事件幂等键。
            result = store.bind_from_event(dedupe_key, inbound.openid, scene[:64], now)
            if result["result"] == "duplicate" or result["inbound_id"] is None:
                return
            messages = {
                "bound": BIND_SUCCESS, "already_bound": ALREADY_BOUND,
                "openid_bound_other": OPENID_BOUND_OTHER, "user_bound_other": USER_BOUND_OTHER,
                "invalid_qr": INVALID_QR,
            }
            # 绑定/冲突结果已知道对应绑定对象时传入该代次；期间若恰好解绑，这条提示也不能发给后来的绑定。
            owner = (result["user_id"], result["conversation_key"]) if result.get("conversation_key") else None
            self._queue_notice(result["inbound_id"], inbound.openid, messages[result["result"]], now, owner=owner)
            return
        if event == "subscribe":
            # 普通关注（无本系统二维码）不改绑定关系；已绑定用户重新关注时给一次简短招呼，未绑定则引导绑定。
            link = store.link_for_openid(inbound.openid)
            text = RETURN_BOUND if link else UNBOUND
            store.accept_automatic_reply(dedupe_key, "event", inbound.openid, [text], now, "subscribe_notice")
            return
        store.record_ignored_event(dedupe_key, inbound.openid, "ignored_event", now)

    # ---------- 官网门户操作 ----------
    def portal_snapshot(self, user_id: int) -> dict:
        link = store.link_for_user(user_id)
        challenge = None if link else store.challenge_for_user(user_id, self.now_fn())
        qr = {"status": "ready", "expires_at": challenge["expires_at"]} if challenge else {"status": "none"}
        # available 表示服务端凭据配置完整，不等于微信已审核通过或接口一定可达；页面需保留这个区分。
        return {
            "available": bool(self.config.ready), "mode": self.config.mode,
            "bound": bool(link), "bound_at": link["bound_at"] if link else None, "qr": qr,
        }

    def issue_qr(self, user_id: int, *, rotate: bool = False) -> dict:
        if not self.config.ready:
            raise PortalError("微信接入还没有配置好", 503)
        with _QR_ISSUE_LOCK:
            if store.link_for_user(user_id) is not None:
                raise PortalError("这个账号已经绑定微信了，如需更换请先解绑", 409)
            existing = store.challenge_for_user(user_id, self.now_fn())
            if existing is not None and not rotate:
                return self.portal_snapshot(user_id)
            scene = SCENE_PREFIX + secrets.token_urlsafe(32)
            try:
                qr = self.client.create_bind_qr(scene, self.config.qr_ttl_seconds)
            except WeChatAPIError as exc:
                raise PortalError("微信二维码暂时没生成出来，请稍后再试", 502) from None
            ticket = qr.get("ticket") if isinstance(qr, dict) else None
            if not isinstance(ticket, str) or not ticket:
                raise PortalError("微信二维码返回不完整，请稍后再试", 502)
            ttl = qr.get("expire_seconds", self.config.qr_ttl_seconds)
            if isinstance(ttl, bool) or not isinstance(ttl, int) or not (1 <= ttl <= 2592000):
                ttl = self.config.qr_ttl_seconds
            now = self.now_fn()
            store.save_challenge(user_id, store.hash_scene(scene), ticket, now + timedelta(seconds=ttl), now)
            return self.portal_snapshot(user_id)

    def portal_qr_image(self, user_id: int) -> tuple:
        if not self.config.ready:
            raise PortalError("微信接入还没有配置好", 503)
        challenge = store.challenge_for_user(user_id, self.now_fn())
        if challenge is None:
            raise PortalError("二维码已失效，请回到官网刷新", 404)
        try:
            return self.client.fetch_qr_image(challenge["ticket"])
        except WeChatAPIError as exc:
            raise PortalError("微信二维码图片暂时取不到，请稍后再试", 502) from None

    def unbind(self, user_id: int) -> dict:
        store.unbind_user(user_id, now=self.now_fn())
        return {"ok": True, "bound": False}

    # ---------- 入站处理 ----------
    def _enqueue_reply(self, inbound_id: int, openid: str, text: str, now, *, owner_user_id, binding_token):
        """返回 None 表示原绑定已失效（不得入队）；整数表示仍匹配且成功写入/已存在。"""
        parts = split_outbound_text(text)
        jobs = [{"dedupe_key": f"reply:{inbound_id}:{index}", "openid": openid, "content": part} for index, part in enumerate(parts)]
        if not jobs:
            return 0
        return store.enqueue_outbox_for_owner(
            jobs, now, owner_user_id=owner_user_id, binding_token=binding_token
        )

    def process_next_inbound(self) -> bool:
        job = store.claim_inbound()
        if job is None:
            return False
        inbound_id = job["id"]
        openid = job["openid"]
        owner_user_id = job.get("target_user_id")
        binding_token = job.get("binding_token")
        now = self.now_fn()
        # 身份只认受理时固定的目标；不能根据此刻谁绑定了同一个微信来重新认领旧文字。
        def enqueue_and_finish(text: str, terminal: str, error_code: str) -> None:
            inserted = self._enqueue_reply(
                inbound_id, openid, text, now, owner_user_id=owner_user_id, binding_token=binding_token,
            )
            if inserted is None:
                store.finish_inbound(inbound_id, "failed", "ownership_changed", self.now_fn())
            else:
                store.finish_inbound(inbound_id, terminal, error_code, self.now_fn())

        content = clean_user_message(job.get("content") or "")
        if not content:
            enqueue_and_finish(EMPTY_TEXT, "done", "empty")
            return True
        if len(content) > 4000:
            enqueue_and_finish(TOO_LONG, "done", "too_long")
            return True
        risk = assess_user_risk(content)
        link = None
        if owner_user_id is not None or binding_token is not None:
            live = store.link_for_openid(openid)
            if (live is not None and owner_user_id is not None and binding_token is not None
                    and live["user_id"] == owner_user_id and live["conversation_key"] == binding_token):
                link = live
            if link is None:
                # 原账号已解绑或该微信已重绑；不调用模型、不发回复。旧任务即使此刻才被领取也不能串到新账号。
                store.finish_inbound(inbound_id, "failed", "ownership_changed", self.now_fn())
                return True
        if owner_user_id is None and binding_token is None:
            # 未绑定不调用模型；但明确危险表达仍经同一策略附加求助资源，不能因账号门槛丢掉安全兜底。
            reply = guard_reply(UNBOUND, risk)
            # 入队时再次验证仍未绑定；若期间已有新账号接入，旧未绑定提示作废，不发给新账号。
            enqueue_and_finish(reply, "done", "unbound")
            return True
        terminal, error_code = "done", ""
        try:
            data, _error, status = self.chat_fn(
                user_id=link["user_id"], username=link["username"], conversation_key=link["conversation_key"],
                message=content, request_id=f"wechat-{inbound_id}",
            )
            raw_reply = data.get("reply") if isinstance(data, dict) else None
            if status != 200 or _error is not None or not isinstance(raw_reply, str) or not raw_reply.strip():
                raise ValueError("model_failed")
            reply = guard_reply(raw_reply.strip()[:MAX_REPLY_CHARS], risk)
        except Exception:
            terminal, error_code = "failed", "model_failed"
            reply = guard_reply(MODEL_FAILURE, risk)
        # 模型调用期间可能解绑/重绑：只有原绑定仍有效才入队；解绑已落库的 failed/unbound 也不会被这里覆盖。
        enqueue_and_finish(reply, terminal, error_code)
        return True

    # ---------- 出站处理 ----------
    def process_next_outbox(self) -> bool:
        job = store.claim_outbox(self.now_fn())
        if job is None:
            return False
        now = self.now_fn()
        # 领取即标记 sending；若与解绑并发，解绑会把它取消清正文。发送前必须再校验，旧回复绝不改投新绑定。
        if not store.outbound_owner_matches(job["openid"], job.get("target_user_id"), job.get("binding_token")):
            store.finish_outbox(job["id"], "failed", "ownership_changed", now)
            return True
        content = job.get("content")
        if not isinstance(content, str) or not content.strip():
            store.finish_outbox(job["id"], "failed", "empty_reply", now)
            return True
        try:
            self.client.send_text(job["openid"], content)
        except Exception as exc:
            api_error = isinstance(exc, WeChatAPIError)
            code = exc.code if api_error else "unexpected"
            retryable = exc.retryable if api_error else True
            attempts = int(job.get("attempts", 0))
            if retryable and attempts < MAX_OUTBOX_ATTEMPTS:
                delay = self.retry_base_seconds * (2 ** max(0, attempts - 1))
                store.finish_outbox(job["id"], "pending", code, now, now + timedelta(seconds=delay))
            else:
                store.finish_outbox(job["id"], "failed", code, now)
            return True
        store.finish_outbox(job["id"], "sent", "", self.now_fn())
        return True

    def drain(self, max_steps: int = 1000) -> int:
        """测试和人工维护用：在调用线程内处理当前可执行的入站和到期出站任务。"""
        steps = 0
        while steps < max_steps:
            did = self.process_next_inbound()
            if not did:
                did = self.process_next_outbox()
            if not did:
                break
            steps += 1
        return steps

    def prune(self, now=None) -> dict:
        return store.prune_wechat_runtime(now or self.now_fn())


class WeChatRuntime:
    """单进程守护线程；重启只自动继续尚未领取的 pending。processing/sending 没有租约恢复，中断会到 48 小时清理，见运行限制文档。"""

    def __init__(self, service: WeChatService, *, poll_interval: float = 0.3, prune_interval_seconds: float = 300):
        self.service = service
        self.poll_interval = max(0.01, float(poll_interval))
        self.prune_interval_seconds = max(1, float(prune_interval_seconds))
        self._stop = threading.Event()
        self._thread = None
        self._last_prune = 0.0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="dear-wechat-runtime", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            if not self._thread.is_alive():
                self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            worked = False
            try:
                worked = self.service.process_next_inbound() or self.service.process_next_outbox()
                now_mono = time.monotonic()
                if now_mono - self._last_prune >= self.prune_interval_seconds:
                    self.service.prune()
                    self._last_prune = now_mono
            except Exception as exc:
                # 只记录异常类型，不打印微信正文、OpenID、token 或带凭据的 URL；尚未领取的 pending 留待下次轮询，已领取任务不自动恢复。
                LOGGER.error("wechat runtime iteration failed: %s", type(exc).__name__)
            if not worked:
                self._stop.wait(self.poll_interval)
