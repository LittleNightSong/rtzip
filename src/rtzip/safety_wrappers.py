"""解压数据流的大小保护工具（实验性）。

这些包装器用于在解压过程中限制累计输出大小，防止 Zip Bomb。它们目前没有
被 :class:`rtzip.RemoteZip` 自动接入，``Context`` 中的 ``read_size_max*``
选项也还没有使用这里的功能，因此调用方需要自行包装数据流。

.. warning::
   当前 :func:`guard_max_size` 产生的是累计字节数，而不是原始数据块；这是
   一个尚未完成的实验实现，不建议在生产代码中依赖。
"""

from typing import AsyncGenerator


async def guard_max_size(gen: AsyncGenerator, max_size: int | float = float("inf")):
    """在累计输出超过上限时中断数据流。

    :param gen: 原始异步数据流。
    :param max_size: 允许的最大累计字节数。
    :return: 异步生成器；当前实现产生累计字节数。
    :raises OverflowError: 累计大小超过 ``max_size``。
    """
    t = 0

    async for i in gen:
        t += len(i)
        if t > max_size:
            raise OverflowError("Unzip stream is too large.")

        yield t


def guard_overflow_size(gen: AsyncGenerator, expected_size: int, max_overflow: int = 0):
    """按“期望大小 + 固定溢出量”限制数据流。

    :param gen: 原始异步数据流。
    :param expected_size: 元数据声明的解压后大小。
    :param max_overflow: 允许超出的绝对字节数。
    :return: 包装后的异步生成器。
    """
    return guard_max_size(gen, max_overflow + expected_size)


def guard_overflow_size_percent(gen: AsyncGenerator, expected_size: int, percent: float):
    """按“期望大小 × (1 + 百分比)”限制数据流。

    :param gen: 原始异步数据流。
    :param expected_size: 元数据声明的解压后大小。
    :param percent: 允许超出的比例，``0.1`` 表示 10%。
    :return: 包装后的异步生成器。
    """
    return guard_max_size(gen, expected_size * (percent + 1))


async def crc_validate_wrapper(gen: AsyncGenerator, crc32: int):
    """校验数据流的 CRC 值

    :param gen: 异步数据流
    :param crc32: 预期校验值
    :return: 包装后的一步生成器
    """

    import zlib
    crc = 0

    async for i in gen:
        crc = zlib.crc32(i, crc)
        yield i

    if crc != crc32:
        raise