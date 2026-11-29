"""基于 ``cryptography`` 的 WinZip AES 后端（已弃用）。

该实现为了复用 ``cryptography`` 的 AES-CTR 接口，需要按 16 字节块反复创建
Cipher 对象，性能明显低于 PyCryptodome 后端。新项目应优先使用
:mod:`rtzip.wzaes_backends.pycryptodome_impl`。
"""

# Written by DeepSeek
import warnings

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def pbkdf2_hmac_impl(pwd: bytes, length: int, salt: bytes, iterations: int) -> bytes:
    """使用 ``cryptography`` 实现 PBKDF2-HMAC-SHA1。

    :param pwd: 用户密码。
    :param length: 需要派生的密钥总长度。
    :param salt: 盐值。
    :param iterations: 迭代次数。
    :return: 派生出的密钥字节串。
    """
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA1(),
        length=length,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(pwd)  # 注意：密码需要单独传递


class CryptographyAESCipher:
    """``cryptography`` 的 AES-CTR 解密器适配器。

    由于需要保证跨 ``update`` 调用的块边界和计数器连续性，该类会缓存不足
    16 字节的尾部数据，并在下一次调用时拼接后继续解密。

    :ivar _d: 保留字段（当前实现未使用）。
    :ivar _enc_key: AES 密钥。
    :ivar _c: 下一个 16 字节块的计数器，从 1 开始。
    :ivar _b: 尚未凑满一个块的密文缓冲。
    """

    __slots__ = ('_d', '_enc_key', '_initial_value', '_c', '_b')

    def __init__(self, enc_key):
        """保存密钥并初始化计数器/缓冲区。

        :param enc_key: 16/24/32 字节的 AES 密钥。
        """
        self._enc_key = enc_key
        self._c = 1
        self._b = bytearray()

    @classmethod
    def get_cipher(cls, enc_key: bytes):
        """创建 AES-CTR 解密器。

        :param enc_key: AES 密钥。
        :return: :class:`CryptographyAESCipher` 实例。
        """
        return cls(enc_key)

    def update(self, encrypted_data: bytes) -> bytes:
        """解密一段密文，并缓存不足一个块的尾部。

        只有完整的 16 字节块会在本次调用中解密；剩余字节留到下一次
        :meth:`update` 或 :meth:`finalize`。

        :param encrypted_data: 任意长度的密文。
        :return: 本次能够解密出的明文。
        """
        self._b.extend(encrypted_data)
        buffer = bytearray()

        for offset in range(0, len(self._b), 16):
            data = self._b[offset:offset + 16]

            d = Cipher(
                algorithms.AES(self._enc_key),
                modes.CTR(self._c.to_bytes(16, 'little'))
            ).decryptor()

            if len(data) == 16:
                self._c += 1
                buffer.extend(d.update(data))

            else:
                self._b = self._b[offset:]
                break

        return buffer

    def finalize(self) -> bytes:
        """解密并返回缓冲区中的最后一个不完整块。

        :return: 剩余明文。
        """
        d = Cipher(
            algorithms.AES(self._enc_key),
            modes.CTR(self._c.to_bytes(16, 'little'))
        ).decryptor()

        k = d.update(self._b)
        print("K", k)
        return k


def install():
    """注册该后端，并发出弃用警告。

    注册后 WinZip AES 条目即可使用 ``cryptography`` 进行解密。
    """
    warnings.warn(
        "The 'cryptography' backend is deprecated and will be removed in version 1.0. "
        "We strongly recommend switching to 'pycryptodome' for better performance. "
        "To migrate, import `rtzip.backends.pycryptodome_impl` and call `install()`.",
        DeprecationWarning,
        stacklevel=2
    )

    from rtzip.aes256_support import install
    install(pbkdf2_hmac_impl, CryptographyAESCipher)
