"""``rtzip.zipcore`` 的异常类型层次。

所有库内主动抛出的异常都继承自 :class:`ZipError`，因此调用方既可以选择
捕获具体的异常类型，也可以只捕获 :class:`ZipError` 来统一处理解析、解密
和算法相关的错误。数据源自身抛出的异常（例如网络错误）不会被包装。
"""


class ZipError(Exception):
    """``rtzip`` 所有异常的公共基类。"""


class UnsupportedAlgorithmError(ZipError):
    """请求的压缩算法没有注册对应的处理器。

    :ivar args: 第一个位置参数为无法处理的压缩算法编号（``int``）。
    """


class WrongPasswordError(ZipError):
    """缺少密码，或提供的密码无法通过加密数据校验。

    当调用方没有设置 :attr:`rtzip.Context.pwd` 时，异常的 ``args[0]`` 通常
    为 ``None``；密码错误时可能是具体的错误说明。
    """


class UnsupportedStrongEncryptionError(ZipError):
    """Zip 启用了不受主流支持的强加密特性"""


class BadZipError(ZipError):
    """ZIP 二进制结构不合法、截断或字段之间相互矛盾。"""


class WinzipAESError(ZipError):
    """WinZip AES 解密过程中的公共异常基类。"""


class BadWinzipAESData(WinzipAESError):
    """WinZip AES 数据布局或长度信息不合法。"""


class HMACError(WinzipAESError):
    """WinZip AES 数据的 HMAC 认证失败，通常意味着数据损坏或被篡改。"""


class NotEnoughDataError(BadZipError):
    """读取到的数据少于请求长度。

    :ivar require: 调用方请求的字节数。
    :ivar available: 数据源实际能够提供的字节数。
    :ivar args: ``(require, available)``。
    """

    def __init__(self, require, available):
        """保存请求长度和实际可用长度。

        :param require: 请求的字节数。
        :param available: 实际可用的字节数。
        """
        super().__init__(require, available)
        self.require = require
        self.available = available

    def __str__(self):
        """返回人类可读的错误描述。"""
        return f"require {self.require} byte(s) but only {self.available} available"
