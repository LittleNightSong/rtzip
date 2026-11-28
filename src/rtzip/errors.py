"""``rtzip`` 的异常类型层次。

所有库内主动抛出的异常都继承自 :class:`RtZipError`，因此调用方既可以选择
捕获具体的异常类型，也可以只捕获 :class:`RtZipError` 来统一处理解析、解密
和算法相关的错误。数据源自身抛出的异常（例如网络错误）不会被包装。
"""


class RtZipError(Exception):
    """``rtzip`` 所有异常的公共基类。"""


class UnsupportedAlgorithmError(RtZipError):
    """请求的压缩算法没有注册对应的处理器。

    :ivar args: 第一个位置参数为无法处理的压缩算法编号（``int``）。
    """


class WrongPasswordError(RtZipError):
    """缺少密码，或提供的密码无法通过加密数据校验。

    当调用方没有设置 :attr:`rtzip.Context.pwd` 时，异常的 ``args[0]`` 通常
    为 ``None``；密码错误时可能是具体的错误说明。
    """


class BadZipError(RtZipError):
    """ZIP 二进制结构不合法、截断或字段之间相互矛盾。"""


class WinzipAESError(RtZipError):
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


class InvalidOffsetError(BadZipError):
    """请求的偏移量与数据源可用范围不匹配。

    该类目前保留给底层数据源或后续版本使用；``src/rtzip`` 的解析流程暂时
    没有直接抛出它。

    :ivar start: 请求的起始偏移量。
    :ivar length: 请求读取的长度。
    :ivar available: 数据源实际可用的大小。
    :ivar args: ``(start, length, available)``。
    """

    def __init__(self, start, length, available):
        """保存偏移量、长度和可用范围。

        :param start: 请求的起始偏移量。
        :param length: 请求读取的长度。
        :param available: 数据源实际可用的大小。
        """
        super().__init__(start, length, available)
        self.start = start
        self.length = length
        self.available = available

    def __str__(self):
        """返回人类可读的错误描述。"""
        return (
            f"invalid offset {self.start} + {self.length} "
            f"(available: {self.available})"
        )
