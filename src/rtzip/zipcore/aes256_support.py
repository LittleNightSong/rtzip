"""WinZip AES（AE-1/AE-2）解密支持。

WinZip AES 条目在 ZIP 中的压缩算法编号为 ``99``，真正的压缩算法、AES
强度等信息保存在扩展字段 ``0x9901`` 中。一个 AES 条目的数据布局为：

``salt | password-verifier(2) | AES-CTR(ciphertext) | HMAC-SHA1(mac)``

本模块使用 PBKDF2-HMAC-SHA1（1000 次迭代）派生加密密钥、认证密钥和 2 字节
校验值，校验密码后解密，并用 HMAC 校验密文完整性，最后把明文交给内部压缩
算法处理器。

密码学原语不由本模块直接实现，使用前必须通过
:func:`pbkdf2_hmac_implement` 和 :func:`aes_cipher_implement` 注册实现，
或调用 :func:`install` 一次性注册。现成的后端位于
:mod:`rtzip.wzaes_backends`。
"""

import dataclasses
import hashlib
import hmac
import struct
from typing import Protocol, runtime_checkable

from rtzip.context import Context
from rtzip.zipcore.errors import UnsupportedAlgorithmError, WrongPasswordError, BadWinzipAESData, HMACError
from rtzip.stream_io import StreamIO

AES_KEY_LEN_MAP = (None, 16, 24, 32)
"""AES 强度（1/2/3）对应的密钥长度（字节）。"""

AES_SALT_LEN_MAP = (None, 8, 12, 16)
"""AES 强度（1/2/3）对应的盐长度（字节）。"""


@dataclasses.dataclass(slots=True)
class AESExtraData:
    """WinZip AES 扩展字段（ID ``0x9901``）的结构。

    :ivar vendor_version: WinZip AES 版本字段（通常为 AE-1 或 AE-2）。
    :ivar vendor_id: 厂商标识，规范值为 ``AE``。
    :ivar strength: AES 强度：1=128 位、2=192 位、3=256 位。
    :ivar compression: 实际压缩算法编号。
    :ivar mac_length: 认证码长度；默认 10 字节。
    """
    __STRUCT__ = struct.Struct("<HHBH")

    vendor_version: int
    vendor_id: int  # 规范值为 0x4541（"AE"）
    strength: int  # 1=128bits, 2=192bits, 3=256bits
    compression: int
    mac_length: int = 10  # only available on AE-2

    @property
    def key_length(self) -> int:
        """AES 密钥长度（字节）。

        :return: 16、24 或 32。
        """
        return AES_KEY_LEN_MAP[self.strength]

    @property
    def salt_length(self) -> int:
        """盐长度（字节）。

        :return: 8、12 或 16。
        """
        return AES_SALT_LEN_MAP[self.strength]

    @property
    def lengths_key_salt(self) -> tuple[int, int]:
        """同时返回 ``(密钥长度, 盐长度)``。"""
        return self.key_length, self.salt_length

    @classmethod
    def unpack(cls, data):
        """从扩展字段原始字节解析 AES 参数。

        :param data: ``0x9901`` 扩展字段的数据部分。
        :return: :class:`AESExtraData` 实例。
        """
        data = memoryview(data)
        self = cls(*cls.__STRUCT__.unpack_from(data))
        if self.vendor_version == 3:
            self.mac_length = int.from_bytes(data[6:7], byteorder='little')

        return self


# 这些方法要求用户在初始化的时候设置，否则无法解密

_decrypt_helpers = {}
"""已注册的密码学原语：``'pbkdf2-hmac'`` 和 ``'aes-cipher'``。"""


class PBKDF2_HMAC_FunctionType(Protocol):
    """PBKDF2-HMAC-SHA1 函数协议。"""

    def __call__(self, pwd: bytes, length: int, salt: bytes, iterations: int) -> bytes:
        """派生密钥。

        :param pwd: 用户密码。
        :param length: 需要派生的密钥总长度。
        :param salt: 盐值。
        :param iterations: 迭代次数。
        :return: 长度为 ``length`` 的派生密钥。
        """
        ...


@runtime_checkable
class AESDecryptor(Protocol):
    """AES-CTR 解密器协议。

    WinZip AES 使用 128 位、从 1 开始的小端序计数器。实现方在内部维护
    计数器状态，调用方只需要按顺序传入密文块。
    """

    @classmethod
    def get_cipher(cls, enc_key: bytes, /) -> 'AESDecryptor':
        """创建 AES-CTR 解密器实例。

        :param enc_key: 16、24 或 32 字节的 AES 密钥。
        :return: 处于可解密状态的实例。
        :raises ValueError: 密钥长度不合法。
        """
        ...

    def update(self, encrypted_data: bytes, /) -> bytes:
        """解密一段密文。

        可以在同一实例上多次调用，内部计数器会在调用之间保持连续。

        :param encrypted_data: 任意长度的密文。
        :return: 与输入等长的明文。
        """
        ...

    def finalize(self, /) -> bytes:
        """完成解密并返回尾部明文。

        调用后实例不应再被使用。

        :return: 剩余明文；对于 CTR 模式通常为空。
        """
        ...


def pbkdf2_hmac_implement[T: PBKDF2_HMAC_FunctionType](func: T) -> T:
    """注册 PBKDF2-HMAC-SHA1 实现。

    库本身不依赖任何密码学库，因此使用 WinZip AES 前必须注册一个实现。
    注册后原样返回函数，可用作装饰器。

    :param func: 接收 ``(pwd, length, salt, iterations)`` 并返回派生密钥的函数。
    :return: 传入的函数本身。
    """
    _decrypt_helpers['pbkdf2-hmac'] = func
    return func


def aes_cipher_implement[T: type[AESDecryptor]](cls: T) -> T:
    """注册 AES-CTR 解密器类。

    该类需要实现 :class:`AESDecryptor` 协议。注册后原样返回类，可用作
    装饰器。

    :param cls: 解密器类。
    :return: 传入的类本身。
    """
    _decrypt_helpers['aes-cipher'] = cls
    return cls


def call_pbkdf2_hmac(pwd: bytes, length: int, salt: bytes, iterations: int):
    """调用已注册的 PBKDF2-HMAC 实现。

    :param pwd: 用户密码。
    :param length: 派生密钥长度。
    :param salt: 盐值。
    :param iterations: 迭代次数。
    :return: 派生密钥。
    :raises KeyError: 尚未注册 PBKDF2 实现。
    """
    return _decrypt_helpers['pbkdf2-hmac'](pwd, length, salt, iterations)


def get_cipher(enc_key: bytes) -> AESDecryptor:
    """调用已注册的 AES 解密器工厂。

    :param enc_key: AES 密钥。
    :return: 新的解密器实例。
    :raises KeyError: 尚未注册 AES 解密器。
    """
    return _decrypt_helpers['aes-cipher'].get_cipher(enc_key)


class CipherWrapper:
    """把解密和 HMAC 更新组合成一个可调用对象。

    :ivar _c: AES-CTR 解密器。
    :ivar _h: 用于认证密文的 HMAC 对象。
    """

    def __init__(self, chipher: AESDecryptor, hmac_obj: hmac.HMAC, /):
        """保存解密器和 HMAC 对象。

        :param chipher: AES 解密器。
        :param hmac_obj: 已用认证密钥初始化的 HMAC 对象。
        """
        self._c = chipher
        self._h = hmac_obj

    def __call__(self, data=None):
        """更新 HMAC 并解密数据，或在无参数时结束解密。

        :param data: 需要处理的密文；为 ``None`` 时调用解密器的
            ``finalize()``。
        :return: 解密后的明文。
        """
        if data is not None:
            self._h.update(data)
            return self._c.update(data)
        else:
            return self._c.finalize()


def get_decrypt_info(pwd, key_len, salt, /):
    """由密码、密钥长度和盐派生加密密钥、认证密钥和校验值。

    WinZip AES 使用 PBKDF2-HMAC-SHA1，派生长度为
    ``2 * key_len + 2``，其中前 ``key_len`` 字节为加密密钥，接着
    ``key_len`` 字节为 HMAC 密钥，最后 2 字节为密码校验值。

    :param pwd: 用户密码。
    :param key_len: AES 密钥长度（16/24/32）。
    :param salt: 盐值。
    :return: ``(enc_key, hmac_key, checksum)``。
    """
    key_material = call_pbkdf2_hmac(pwd, 2 * key_len + 2, salt, 1000)
    enc_key = key_material[:key_len]
    hmac_key = key_material[key_len:key_len * 2]
    checksum = key_material[-2:]

    return enc_key, hmac_key, checksum


# @algorithm_handler(0x0063)
async def zip_aes_stream_decryptor(
        io: StreamIO,
        compress_size: int,
        aes_extra: AESExtraData,
        pwd: bytes, ctx: Context,
        /
):
    """解密一个 WinZip AES 数据流并校验 HMAC。

    输入 ``io`` 应定位在 AES 条目的内容开头（即盐值之前），并且只覆盖该
    条目的 ``compressed_size`` 字节。函数先读取盐值和 2 字节校验值，验证
    密码，再流式解密，最后比较 HMAC。

    :param io: 包装了条目数据的 :class:`rtzip.stream_io.StreamIO`。
    :param compress_size: 中央目录记录的压缩后大小。
    :param aes_extra: 已解析的 :class:`AESExtraData`。
    :param pwd: 用户密码。
    :param ctx: 上下文信息 :class:`Context`
    :return: 产生解压前明文数据块的异步生成器。
    :raises BadWinzipAESData: 长度信息不合法或数据流末尾存在多余数据。
    :raises WrongPasswordError: 未提供密码或密码校验失败。
    :raises HMACError: 数据完整性校验失败。
    """

    mac_length = aes_extra.mac_length
    key_len, salt_len = aes_extra.lengths_key_salt

    enc_header_len = salt_len + 2

    encrypted_data_len = compress_size - enc_header_len - mac_length
    if encrypted_data_len < 0:
        raise BadWinzipAESData(
            f'Invalid compressed_size: {compress_size} '
            f'(enc_header_len={enc_header_len}, mac_length={mac_length})'
        )

    enc_header = await io.read_exactly(enc_header_len)

    salt = enc_header[:salt_len]
    quick_check = enc_header[salt_len: salt_len + 2]

    # 获取派生密钥
    enc_key, hmac_key, checksum = get_decrypt_info(pwd, key_len, bytes(salt))

    # print(f"Vendor Version: {aes_extra.vendor_version}")
    # print(f"Strenth: {aes_extra.strength}")
    # print(f"User Password: {pwd}")
    # print(f"Zip Salt: {salt} ({len(salt)})")
    # print(F"HMAC Length: {mac_length}")
    # print(F"ENC Key: {enc_key}")
    # print(F"HMAC Key: {hmac_key}")
    # print(F"Check: {checksum} vs. {quick_check}")

    if checksum != quick_check:
        raise WrongPasswordError()

    # 流式解密
    # 同时需要校验

    c = get_cipher(enc_key)
    h = hmac.new(
        key=hmac_key,
        digestmod=hashlib.sha1
    )

    cipher = CipherWrapper(c, h)

    size = 0
    given_hmac: bytearray | None = None

    stream = io.stream_elapsed()
    async for chunk in stream:  # 开始遍历真正的数据
        size += len(chunk)  # 累计大小

        if size < encrypted_data_len:  # 目前接受的数据还不超过
            # 正常迭代、解密和更新校验值
            yield cipher(chunk)
        elif size == encrypted_data_len:  # 恰好等于，直接跳出
            break
        else:  # 已接收大小超过了预期大小
            pos = encrypted_data_len - size  # 这应该是一个负索引

            yield cipher(chunk[:pos])
            given_hmac = chunk[pos:]  # 先把多出来的数据放进 given_hmac 里面
            # 它的长度也许还不够 mac_length
            break

    await stream.aclose()

    if x := cipher():  # 调用 finalize
        yield x

    # 补齐 MAC 数据
    if given_hmac is None:  # 恰好读到了文件数据流的结尾，主动获取 hmac
        given_hmac = await io.read_exactly(mac_length)
    elif len(given_hmac) < mac_length:  # 有部分数据但不全
        given_hmac = await io.read_exactly(mac_length - len(given_hmac))
    elif len(given_hmac) > mac_length:  # 超过了，有问题，报错
        raise BadWinzipAESData("Extra data at end of the stream.")

    if ctx.aes256_check_hmac:  # 实现控制标志
        digest = h.digest()[:mac_length]  # 提取数据的 HMAC 校验值
        if not hmac.compare_digest(digest, given_hmac):  # 比较
            raise HMACError('HMAC mismatch')

    if not await io.check_eof():
        raise BadWinzipAESData("Extra data at end of the stream.")


def _assert(conn, error_msg):
    """在条件为假时抛出 :class:`ValueError`。

    :param conn: 需要检查的值。
    :param error_msg: 失败时的错误消息。
    """
    if not conn:
        raise ValueError(error_msg)


def zip_aes_wrapper(raw_data, entry, header, ctx, /):
    """WinZip AES 条目的算法处理器。

    该函数负责从本地文件头读取 AES 扩展字段，校验后端是否已注册，解密
    AES 外层，然后调用内部压缩算法处理器。

    :param raw_data: 加密的原始数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头（需包含 ``0x9901`` 扩展字段）。
    :param ctx: 当前上下文，必须提供 ``pwd``。
    :return: 解压后的异步数据流。
    :raises WrongPasswordError: 未提供密码。
    :raises ValueError: 尚未注册 PBKDF2 或 AES 实现。
    :raises UnsupportedAlgorithmError: 内部压缩算法没有处理器。
    """
    # 延迟导入，避免 `rtzip.algorithm_register` -> `rtzip.zipcore` 的循环导入
    from rtzip.algorithm_register import (
        get_algorithm_handler,
        is_algorithm_handler_available,
    )

    if ctx.pwd is None:
        raise WrongPasswordError(None)

    _assert(_decrypt_helpers.get(
        'aes-cipher'
    ), "You didn't register a AESCipher type, please register it by `aes_cipher_implement` decorator first")
    _assert(_decrypt_helpers.get(
        'pbkdf2-hmac'
    ), "You didn't register a PBKDF2-HMAC function, please register it by `pbkdf2_hmac_implement` decorator first")

    raw_aes_extra = header.get_extra_fields()[0x9901]
    aes_extra = AESExtraData.unpack(raw_aes_extra)

    # 获取解密后的压缩格式
    algorithm = aes_extra.compression

    if not is_algorithm_handler_available(algorithm):
        raise UnsupportedAlgorithmError(algorithm)

    return get_algorithm_handler(algorithm)(
        zip_aes_stream_decryptor(
            StreamIO(raw_data),
            entry.compress_size,
            aes_extra,
            ctx.pwd, ctx
        ),
        entry, header, ctx
    )


def install(
        pbkdf2_hmac: PBKDF2_HMAC_FunctionType | None = None,
        aes_cipher: type[AESDecryptor] | None = None, /,
        override: bool = False
):
    """注册 WinZip AES 所需的密码学原语并启用算法 99。

    传入 ``pbkdf2_hmac`` 或 ``aes_cipher`` 时，会先覆盖对应的已注册实现；
    未传入的部分沿用之前通过装饰器注册的实现。随后在算法 99 尚未注册，或
    ``override=True`` 时注册 :func:`zip_aes_wrapper`。

    :param pbkdf2_hmac: PBKDF2-HMAC-SHA1 实现。
    :param aes_cipher: AES-CTR 解密器类。
    :param override: 是否覆盖已注册的算法 99 处理器。
    """
    # 延迟导入，避免 `rtzip.algorithm_register` -> `rtzip.zipcore` 的循环导入
    from rtzip.algorithm_register import (
        algorithm_handler,
        is_algorithm_handler_available,
    )

    pbkdf2_hmac_implement(pbkdf2_hmac) if pbkdf2_hmac else None
    aes_cipher_implement(aes_cipher) if aes_cipher else None
    # algorithm_handler(0x0063)(zip_aes_wrapper) if not is_algorithm_handlier_available(0x0063) else None

    if not is_algorithm_handler_available(0x63) or override:
        algorithm_handler(0x63, override=True)(zip_aes_wrapper)
