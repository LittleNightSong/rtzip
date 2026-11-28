"""压缩算法处理器的注册与查找。

处理器负责把一个“原始压缩字节流”转换为“解压后的字节流”。注册表以 ZIP
规范中的压缩算法编号为键，``RemoteZip`` 在读取文件时按需查找对应的处理器。
"""

from typing import AsyncGenerator, Protocol, runtime_checkable

from .context import Context
from .errors import UnsupportedAlgorithmError
from .structs import CDEntry, LocalFileHeader

type IndexAcceptedTypes = bytes | bytearray | memoryview
"""处理器输入/输出流中允许出现的二进制类型。"""


@runtime_checkable
class AlgorithmHandler(Protocol):
    """压缩算法处理器协议。

    处理器是一个可调用对象，接收原始数据流和条目信息，返回解压后的异步
    生成器。``raw_data`` 只包含压缩后的文件内容（加密条目在此之前已经由
    解密包装器处理），不包含本地文件头。
    """

    def __call__(
            self,
            raw_data: AsyncGenerator[IndexAcceptedTypes, None],
            entry: CDEntry,
            header: LocalFileHeader | None,
            context: Context,
            /
    ) -> AsyncGenerator[IndexAcceptedTypes, None]:
        """处理一个条目的压缩数据流。

        :param raw_data: 原始压缩数据流（异步生成器）。
        :param entry: 当前文件对应的中央目录条目。
        :param header: 当前文件的本地文件头；某些调用路径可能为 ``None``。
        :param context: 本次读取使用的上下文。
        :return: 产生解压后数据块的异步生成器。
        """
        ...


algorithm_mapping: dict[int, AlgorithmHandler] = {}
"""压缩算法编号到处理器的全局注册表。"""


def algorithm_handler(algorithm: int, override=False, define: bool = False):
    """把函数注册为指定压缩算法的处理器。

    这是最常用的注册方式。被装饰的函数仍然是普通函数，但会额外获得三个
    属性：

    * ``handler_enable()``：启用该处理器；若编号已被其他处理器占用则报错。
    * ``handler_disable()``：仅当注册表中仍是该处理器时将其移除。
    * ``handler_enable_force()``：无条件覆盖注册表中的同名编号。

    ``define=True`` 时只创建处理器并附加上述方法，不立即写入注册表，适合
    依赖可选第三方库、需要延迟启用的算法。

    :param algorithm: ZIP 压缩算法编号（例如 deflate 为 8）。
    :param override: 允许覆盖已注册的处理器；默认在编号冲突时抛出
        :class:`ValueError`。
    :param define: 只定义处理器，不立即启用。
    :return: 装饰器函数。
    :raises ValueError: 编号已注册且 ``override`` 为假。
    """
    if not override and algorithm in algorithm_mapping:
        raise ValueError(f"Algorithm {algorithm} is already registered")

    def decorator(func: AlgorithmHandler):
        """为处理器附加启用/禁用方法，并按需写入注册表。

        :param func: 被装饰的处理器函数。
        :return: 原函数，附加了 ``handler_*`` 方法。
        """
        func.__rtzip_algorithm__ = algorithm

        def handler_enable():
            """启用该处理器；若编号已被其他函数占用则抛出 ``ValueError``。"""
            if algorithm_mapping.get(algorithm, func) is not func:
                raise ValueError(f"Algorithm {algorithm} is already registered")

            algorithm_mapping[algorithm] = func

        def handler_disable():
            """从注册表中移除该处理器（仅当当前注册的是它）。"""
            if algorithm_mapping.get(algorithm) is func:
                del algorithm_mapping[algorithm]

        def handler_enable_force():
            """强制把该处理器写入注册表，覆盖已有处理器。"""
            algorithm_mapping[algorithm] = func

        func.handler_enable = handler_enable
        func.handler_disable = handler_disable
        func.handler_enable_force = handler_enable_force

        if not define:
            algorithm_mapping[algorithm] = func

        return func

    return decorator


def add_algorithm_handler(handler, algorithm: int | None = None, override=False):
    """直接向注册表添加一个已经存在的处理器。

    与装饰器版本不同，该函数不会给 ``handler`` 附加启用/禁用方法，也不会
    修改其 ``__rtzip_algorithm__`` 属性。

    :param handler: 符合 :class:`AlgorithmHandler` 协议的可调用对象。
    :param algorithm: 压缩算法编号；为 ``None`` 时尝试读取
        ``handler.__rtzip_algorithm__``。
    :param override: 允许覆盖已注册的处理器。
    :raises ValueError: 未提供编号且处理器没有 ``__rtzip_algorithm__``，
        或编号冲突且 ``override`` 为假。
    """
    if algorithm is None:
        try:
            algorithm = handler.__rtzip_algorithm__
        except AttributeError:
            raise ValueError("Algorithm ID must be provided or set in handler.__rtzip_algorithm__")

    if not override and algorithm in algorithm_mapping:
        raise ValueError(f"Algorithm {algorithm} is already registered")

    algorithm_mapping[algorithm] = handler


def get_algorithm_handler(algorithm: int) -> AlgorithmHandler:
    """获取指定压缩算法的处理器。

    :param algorithm: ZIP 压缩算法编号。
    :return: 已注册的处理器。
    :raises UnsupportedAlgorithmError: 该编号没有注册处理器。
    """
    try:
        return algorithm_mapping[algorithm]
    except KeyError:
        raise UnsupportedAlgorithmError(algorithm)


def get_algorithm_handler_safe(algorithm: int) -> AlgorithmHandler | None:
    """获取处理器；编号未注册时返回 ``None`` 而不抛异常。

    :param algorithm: ZIP 压缩算法编号。
    :return: 处理器或 ``None``。
    """
    return algorithm_mapping.get(algorithm)


def is_algorithm_handler_available(algorithm: int) -> bool:
    """判断某个压缩算法是否已有注册的处理器。

    :param algorithm: ZIP 压缩算法编号。
    :return: 已注册返回 ``True``，否则返回 ``False``。
    """
    return algorithm in algorithm_mapping
