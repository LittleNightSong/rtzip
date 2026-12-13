"""基于 PyCryptodome 的 WinZip AES 后端（推荐）。"""

# Written by DeepSeek

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2
from Crypto.Hash import SHA1
from Crypto.Util import Counter


def pbkdf2_hmac_pycryptodome(pwd: bytes, length: int, salt: bytes, iterations: int) -> bytes:
    """使用 PyCryptodome 实现 PBKDF2-HMAC-SHA1。

    :param pwd: 用户密码。
    :param length: 需要派生的密钥总长度。
    :param salt: 盐值。
    :param iterations: 迭代次数。
    :return: 派生出的密钥字节串。
    """
    return PBKDF2(
        password=pwd,
        salt=salt,
        dkLen=length,
        count=iterations,
        hmac_hash_module=SHA1
    )


class PyCryptodomeAESCipher:
    """PyCryptodome 的 AES-CTR 解密器适配器。

    WinZip AES 使用从 1 开始的小端序计数器，PyCryptodome 的 ``Counter``
    可以直接表达这一语义。

    :ivar _cipher: 已初始化的 PyCryptodome 解密器。
    """

    __slots__ = ('_cipher',)

    def __init__(self, cipher):
        """包装一个已创建的 AES 解密器。

        :param cipher: 具有 ``decrypt`` 方法的 PyCryptodome 密码对象。
        """
        self._cipher = cipher

    @classmethod
    def get_cipher(cls, enc_key: bytes):
        """创建 AES-CTR 解密器。

        :param enc_key: 16/24/32 字节的 AES 密钥。
        :return: 新的 :class:`PyCryptodomeAESCipher` 实例。
        """
        ctr = Counter.new(128, little_endian=True, initial_value=1)
        cipher = AES.new(enc_key, AES.MODE_CTR, counter=ctr)
        return cls(cipher)

    def update(self, encrypted_data: bytes) -> bytes:
        """解密一段密文。

        :param encrypted_data: 任意长度的密文。
        :return: 与输入等长的明文。
        """
        return self._cipher.decrypt(encrypted_data)

    def finalize(self) -> bytes:
        """结束解密。

        CTR 模式没有需要额外输出的尾部数据，直接返回空字节串。

        :return: ``b''``。
        """
        # pycryptodome 的 CTR 模式没有 finalize，直接返回空
        return b''


def install(override: bool = False):
    """向 :mod:`rtzip.zipcore.aes256_support` 注册 PyCryptodome 的 PBKDF2 和 AES 实现。

    :param override: 是否覆盖已注册的 WinZip AES 算法处理器。
    """
    from rtzip.zipcore.aes256_support import install
    install(pbkdf2_hmac_pycryptodome, PyCryptodomeAESCipher, override=override)
