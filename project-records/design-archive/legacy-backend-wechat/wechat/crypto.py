"""
这个文件实现什么功能：微信回调签名校验、AES-256-CBC 消息加解密与 EncodingAESKey 解析。
它负责什么：只用标准库实现官方安全模式所需的密码学原语，校验 appid 与 PKCS#7 填充，拒绝畸形密文。
它不负责什么：不判断 HTTP 路由、不处理 access_token、不读写数据库，也不把加密误称为云端不可见。
对外暴露什么：WeChatCrypto、WeChatCryptoError、compute_signature、verify_signature、parse_aes_key。
依赖哪些关键模块：base64、hashlib、hmac、os、re、struct。
"""
import base64
import hashlib
import hmac
import os
import re
import struct

MAX_ENCRYPTED_CHARS = 256 * 1024


class WeChatCryptoError(ValueError):
    pass


def compute_signature(token: str, timestamp: str, nonce: str, *parts: str) -> str:
    pieces = [str(token), str(timestamp), str(nonce), *[str(part) for part in parts]]
    return hashlib.sha1("".join(sorted(pieces)).encode("utf-8")).hexdigest()


def verify_signature(token: str, timestamp: str, nonce: str, signature: str, *parts: str) -> bool:
    """固定时间比较；空值或非 40 位十六进制一律拒绝，避免把可选参数误当已验签。"""
    if not token or not timestamp or not nonce or not isinstance(signature, str):
        return False
    if not all(isinstance(part, str) and part for part in parts):
        return False
    if not re.fullmatch(r"[0-9a-fA-F]{40}", signature):
        return False
    expected = compute_signature(token, timestamp, nonce, *parts)
    return hmac.compare_digest(expected, signature.lower())


def parse_aes_key(encoded: str) -> bytes:
    if not isinstance(encoded, str) or not re.fullmatch(r"[A-Za-z0-9+/]{43}", encoded):
        raise WeChatCryptoError("EncodingAESKey 格式不合法")
    try:
        key = base64.b64decode(encoded + "=", validate=True)
    except Exception as exc:
        raise WeChatCryptoError("EncodingAESKey 解码失败") from exc
    if len(key) != 32:
        raise WeChatCryptoError("EncodingAESKey 长度不合法")
    return key


def _gf_mul(a: int, b: int) -> int:
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        high = a & 0x80
        a = (a << 1) & 0xFF
        if high:
            a ^= 0x1B
        b >>= 1
    return result


def _gf_pow(value: int, exponent: int) -> int:
    result = 1
    base = value
    while exponent:
        if exponent & 1:
            result = _gf_mul(result, base)
        base = _gf_mul(base, base)
        exponent >>= 1
    return result


def _rotl8(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (8 - shift))) & 0xFF


def _make_sbox() -> list:
    table = []
    for value in range(256):
        inverse = _gf_pow(value, 254)
        table.append(
            inverse ^ _rotl8(inverse, 1) ^ _rotl8(inverse, 2)
            ^ _rotl8(inverse, 3) ^ _rotl8(inverse, 4) ^ 0x63
        )
    return table


_SBOX = _make_sbox()
_INV_SBOX = [0] * 256
for _index, _value in enumerate(_SBOX):
    _INV_SBOX[_value] = _index
_MUL2 = [_gf_mul(i, 2) for i in range(256)]
_MUL3 = [_gf_mul(i, 3) for i in range(256)]
_MUL9 = [_gf_mul(i, 9) for i in range(256)]
_MUL11 = [_gf_mul(i, 11) for i in range(256)]
_MUL13 = [_gf_mul(i, 13) for i in range(256)]
_MUL14 = [_gf_mul(i, 14) for i in range(256)]


def _expand_key(key: bytes) -> bytes:
    if len(key) != 32:
        raise WeChatCryptoError("AES-256 需要 32 字节密钥")
    words = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    rcon = 1
    for i in range(8, 60):
        temp = list(words[i - 1])
        if i % 8 == 0:
            temp = [_SBOX[byte] for byte in temp[1:] + temp[:1]]
            temp[0] ^= rcon
            rcon = _MUL2[rcon]
        elif i % 8 == 4:
            temp = [_SBOX[byte] for byte in temp]
        words.append([left ^ right for left, right in zip(words[i - 8], temp)])
    return bytes(byte for word in words for byte in word)


def _add_round_key(state: list, round_keys: bytes, round_index: int) -> None:
    start = round_index * 16
    for i in range(16):
        state[i] ^= round_keys[start + i]


def _shift_rows(state: list, inverse: bool = False) -> list:
    out = [0] * 16
    direction = -1 if inverse else 1
    for row in range(4):
        for col in range(4):
            out[row + 4 * col] = state[row + 4 * ((col + direction * row) % 4)]
    return out


def _sub_bytes(state: list, table: list) -> list:
    return [table[byte] for byte in state]


def _mix_columns(state: list, inverse: bool = False) -> list:
    out = [0] * 16
    for col in range(4):
        a, b, c, d = state[4 * col:4 * col + 4]
        if not inverse:
            out[4 * col:4 * col + 4] = [
                _MUL2[a] ^ _MUL3[b] ^ c ^ d,
                a ^ _MUL2[b] ^ _MUL3[c] ^ d,
                a ^ b ^ _MUL2[c] ^ _MUL3[d],
                _MUL3[a] ^ b ^ c ^ _MUL2[d],
            ]
        else:
            out[4 * col:4 * col + 4] = [
                _MUL14[a] ^ _MUL11[b] ^ _MUL13[c] ^ _MUL9[d],
                _MUL9[a] ^ _MUL14[b] ^ _MUL11[c] ^ _MUL13[d],
                _MUL13[a] ^ _MUL9[b] ^ _MUL14[c] ^ _MUL11[d],
                _MUL11[a] ^ _MUL13[b] ^ _MUL9[c] ^ _MUL14[d],
            ]
    return out


def _encrypt_block(block: bytes, round_keys: bytes) -> bytes:
    state = list(block)
    _add_round_key(state, round_keys, 0)
    for round_index in range(1, 14):
        state = _sub_bytes(_shift_rows(state), _SBOX)
        state = _mix_columns(state)
        _add_round_key(state, round_keys, round_index)
    state = _sub_bytes(_shift_rows(state), _SBOX)
    _add_round_key(state, round_keys, 14)
    return bytes(state)


def _decrypt_block(block: bytes, round_keys: bytes) -> bytes:
    state = list(block)
    _add_round_key(state, round_keys, 14)
    for round_index in range(13, 0, -1):
        state = _sub_bytes(_shift_rows(state, True), _INV_SBOX)
        _add_round_key(state, round_keys, round_index)
        state = _mix_columns(state, True)
    state = _sub_bytes(_shift_rows(state, True), _INV_SBOX)
    _add_round_key(state, round_keys, 0)
    return bytes(state)


def _pkcs7_pad(data: bytes, block_size: int = 32) -> bytes:
    padding = block_size - (len(data) % block_size)
    return data + bytes([padding]) * padding


def _pkcs7_unpad(data: bytes, block_size: int = 32) -> bytes:
    if not data or len(data) % block_size:
        raise WeChatCryptoError("密文填充长度不合法")
    padding = data[-1]
    if not (1 <= padding <= block_size) or data[-padding:] != bytes([padding]) * padding:
        raise WeChatCryptoError("密文填充校验失败")
    return data[:-padding]


class WeChatCrypto:
    """入站安全模式适配器；出站密钥仅用于回环测试和协议向量校验。"""

    def __init__(self, token: str, aes_key: str, app_id: str):
        if not token or not app_id:
            raise WeChatCryptoError("缺少 token 或 app_id")
        self._token = token
        self._app_id = app_id
        self._key = parse_aes_key(aes_key)
        self._iv = self._key[:16]
        self._round_keys = _expand_key(self._key)

    def signature(self, timestamp: str, nonce: str, encrypted: str) -> str:
        return compute_signature(self._token, timestamp, nonce, encrypted)

    def verify_encrypted(self, timestamp: str, nonce: str, signature: str, encrypted: str) -> bool:
        return verify_signature(self._token, timestamp, nonce, signature, encrypted)

    def decrypt(self, encrypted: str) -> str:
        if not isinstance(encrypted, str) or not encrypted or len(encrypted) > MAX_ENCRYPTED_CHARS:
            raise WeChatCryptoError("加密消息长度不合法")
        try:
            cipher = base64.b64decode(encrypted, validate=True)
        except Exception as exc:
            raise WeChatCryptoError("加密消息不是合法 Base64") from exc
        if not cipher or len(cipher) % 16 or len(cipher) > MAX_ENCRYPTED_CHARS:
            raise WeChatCryptoError("密文长度不合法")
        previous = self._iv
        chunks = []
        for offset in range(0, len(cipher), 16):
            block = cipher[offset:offset + 16]
            decrypted = _decrypt_block(block, self._round_keys)
            chunks.append(bytes(a ^ b for a, b in zip(decrypted, previous)))
            previous = block
        raw = _pkcs7_unpad(b"".join(chunks))
        if len(raw) < 20:
            raise WeChatCryptoError("密文内容太短")
        message_length = struct.unpack("!I", raw[16:20])[0]
        if message_length > len(raw) - 20:
            raise WeChatCryptoError("密文消息长度不合法")
        message_end = 20 + message_length
        message_bytes = raw[20:message_end]
        suffix = raw[message_end:]
        # 为什么必须校验 appid：同一套参数可能被复用来解密其他公众号的消息，只有发送方标识能绑定到本应用。
        if not hmac.compare_digest(suffix, self._app_id.encode("utf-8")):
            raise WeChatCryptoError("密文 appid 不匹配")
        try:
            return message_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WeChatCryptoError("密文不是合法 UTF-8") from exc

    def encrypt(self, plaintext: str, random_prefix: bytes = None) -> str:
        """用于协议向量和本地往返验证；生产入站处理不会调用它。"""
        if not isinstance(plaintext, str):
            raise WeChatCryptoError("明文必须是字符串")
        nonce_bytes = os.urandom(16) if random_prefix is None else random_prefix
        if not isinstance(nonce_bytes, bytes) or len(nonce_bytes) != 16:
            raise WeChatCryptoError("随机前缀必须是 16 字节")
        message = plaintext.encode("utf-8")
        raw = nonce_bytes + struct.pack("!I", len(message)) + message + self._app_id.encode("utf-8")
        padded = _pkcs7_pad(raw)
        previous = self._iv
        chunks = []
        for offset in range(0, len(padded), 16):
            block = bytes(a ^ b for a, b in zip(padded[offset:offset + 16], previous))
            encrypted = _encrypt_block(block, self._round_keys)
            chunks.append(encrypted)
            previous = encrypted
        return base64.b64encode(b"".join(chunks)).decode("ascii")
