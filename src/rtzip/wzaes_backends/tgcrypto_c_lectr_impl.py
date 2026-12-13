"""基于 ``tgcrypto-lectr`` 的 WinZip AES 后端。

``tgcrypto-lectr`` 是 ``tgcrypto-c`` 的衍生版本，修改了 CTR 计数器字节序，
使其符合 WinZip AES 要求的小端序。
"""

import tgcrypto_lectr
import hashlib


def pbkdf2_hmac_impl(pwd, length, salt, iterations):
    """使用标准库 :func:`hashlib.pbkdf2_hmac` 实现 PBKDF2-HMAC-SHA1。

    :param pwd: 用户密码。
    :param length: 需要派生的密钥总长度。
    :param salt: 盐值。
    :param iterations: 迭代次数。
    :return: 派生出的密钥字节串。
    """
    return hashlib.pbkdf2_hmac(
        'sha1', pwd, salt, iterations, length
    )


class TGCryptoCipher:
    """``tgcrypto_lectr.CTRContext`` 的 AES-CTR 解密器适配器。

    :ivar ctx: 底层 CTR 上下文，计数器从 1 开始并按小端序递增。
    """

    def __init__(self, enc_key):
        """创建 CTR 解密上下文。

        :param enc_key: 16/24/32 字节的 AES 密钥。
        """
        self.ctx = tgcrypto_lectr.CTRContext(
            enc_key,
            (1).to_bytes(16, byteorder='little'),
            # 1
            # endian='big'
        )

    @classmethod
    def get_cipher(cls, enc_key):
        """创建并返回一个新的解密器。

        :param enc_key: AES 密钥。
        :return: :class:`TGCryptoCipher` 实例。
        """
        return cls(enc_key)

    def update(self, data):
        """解密一段密文。

        :param data: 任意长度的密文。
        :return: 与输入等长的明文。
        """
        return self.ctx.update(data)

    def finalize(self):
        """结束解密；CTR 模式无需输出尾部数据。

        :return: ``b''``。
        """
        return b''


def install(override: bool = False):
    """向 :mod:`rtzip.zipcore.aes256_support` 注册 tgcrypto 的 PBKDF2 和 AES 实现。

    :param override: 是否覆盖已注册的 WinZip AES 算法处理器。
    """
    from rtzip.zipcore.aes256_support import install
    install(pbkdf2_hmac_impl, TGCryptoCipher, override=override)
