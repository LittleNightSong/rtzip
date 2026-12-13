"""内置的压缩算法处理器。

模块导入时会注册以下几类 ZIP 压缩算法：

* ``0x0000`` store（不压缩）；
* ``0x0008`` deflate；
* ``0x000C`` bzip2；
* ``0x000E`` LZMA；
* ``0x0062`` PPMd（依赖 ``pyppmd``，延迟启用）；
* ``0x005D`` Zstandard（仅 Python 3.14+，实验性）。

所有处理器都接收“压缩后的原始字节流”，返回“解压后的字节流”。CRC 校验、
解压后大小校验等完整性检查不在处理器中完成，由调用方负责。
"""

import sys

from .zipcore import BadZipError
from .algorithm_register import algorithm_handler
from .stream_io import StreamIO


@algorithm_handler(0x0008)
async def deflate_handler(gen, entry, header, ctx):
    """解压 ZIP 中的 raw deflate 数据。

    ZIP 的 deflate 条目没有 zlib/gzip 头，因此使用 ``wbits=-15`` 的原始
    deflate 模式。

    :param gen: 压缩数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 解压后的异步数据流。
    """
    import zlib
    decompresser = zlib.decompressobj(-15)  # 禁用 zlib 头部
    async for chunk in gen:
        yield decompresser.decompress(chunk)
    remaining = decompresser.flush()
    if remaining:
        yield remaining


@algorithm_handler(0x0000)
def raw_handler(gen, entry, header, ctx):
    """处理 store（未压缩）条目。

    直接返回原始数据流，不复制、不缓冲。

    :param gen: 原始数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 与输入相同的异步数据流。
    """
    return gen


@algorithm_handler(0x000E)
async def lzma_handler(gen, entry, header, ctx):
    """解压 ZIP 的 LZMA 条目。

    ZIP LZMA 在压缩数据前带有 2 字节版本信息、2 字节属性长度和 5 字节
    LZMA1 属性。处理器会解析这些字段，并使用 raw LZMA1 解码器解压。

    :param gen: 压缩数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 解压后的异步数据流。
    :raises BadZipError: LZMA 属性长度不是 5。
    :raises lzma.LZMAError: 数据提前结束或带有尾随数据。
    """
    import lzma

    stream = StreamIO(gen)

    lzma_header = memoryview(await stream.read_exactly(4)).cast('b')

    # useless fields
    # major: int = lzma_header[0]
    # minor: int = lzma_header[1]

    properties_size = int.from_bytes(lzma_header[2:4], 'little')

    if properties_size != 5:
        raise BadZipError(f'Wrong LZMA properties size (expected 5, but {properties_size} found)')

    properties = memoryview(await stream.read_exactly(properties_size))

    byte = properties[0]

    lc = byte % 9
    lp = (byte // 9) % 5
    pb = byte // 45

    dict_size = int.from_bytes(properties[1:5], byteorder='little')

    filters = [
        {
            "id": lzma.FILTER_LZMA1,
            "dict_size": dict_size,
            "lc": lc,
            "lp": lp,
            "pb": pb,
        }
    ]

    decompressor = lzma.LZMADecompressor(lzma.FORMAT_RAW, None, filters=filters)

    async for chunk in stream.stream_elapsed():
        data = decompressor.decompress(chunk)
        if data:
            yield data

    if not decompressor.eof:
        raise lzma.LZMAError(
            'LZMA compressed data stream ended unexpectedly (EOF not reached) – data may be truncated or corrupted')

    if decompressor.unused_data:
        raise lzma.LZMAError(
            f'LZMA stream contains {len(decompressor.unused_data)} bytes of trailing data after the end marker'
            f' – possibly concatenated streams or extra metadata'
        )


@algorithm_handler(0x000C)
async def bz2_handler(gen, entry, header, ctx):
    """解压 ZIP 的 bzip2 条目。

    :param gen: 压缩数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 解压后的异步数据流。
    :raises ValueError: 数据提前结束或带有尾随数据。
    """
    import bz2
    decompressor = bz2.BZ2Decompressor()

    async for chunk in gen:
        if chunk:
            data = decompressor.decompress(chunk)
            if data:
                yield data

    if not decompressor.eof:
        raise ValueError(
            "BZIP2 compressed data stream ended unexpectedly (EOF not reached) – "
            "data may be truncated or corrupted"
        )

    if decompressor.unused_data:
        raise ValueError(
            f"BZIP2 stream contains {len(decompressor.unused_data)} bytes of trailing data after the end marker – "
            f"possibly concatenated streams or extra metadata"
        )


async def zstd_handler(gen, entry, header, ctx):
    """解压 ZIP 的 Zstandard 条目（实验性，尚未经过完整测试）。

    该处理器只在 Python 3.14 及以上版本注册，因为标准库
    ``compression.zstd`` 从 3.14 才开始提供。它在 ZIP 中的压缩算法编号为
    ``93``（``0x005D``）。

    :param gen: 压缩数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 解压后的异步数据流。
    :raises ValueError: 数据提前结束或带有尾随数据。
    """
    import warnings
    warnings.warn("ZStandard support is experimental and has not been tested")

    import compression.zstd as zstd
    decompressor = zstd.ZstdDecompressor()
    async for chunk in gen:
        data = decompressor.decompress(chunk)
        if data:
            yield data

    if not decompressor.eof:
        raise ValueError(
            "ZStandard compressed data stream ended unexpectedly (EOF not reached) – "
            "data may be truncated or corrupted"
        )

    if decompressor.unused_data:
        raise ValueError(
            f"ZStandard stream contains {len(decompressor.unused_data)} bytes of trailing data after the end marker – "
            f"possibly concatenated streams or extra metadata"
        )


@algorithm_handler(define=True, algorithm=0x62)
async def ppmd_handler(gen, entry, header, ctx):
    """解压 ZIP 的 PPMd（PPMd8/PPMd7）条目。

    ZIP 的 PPMd 数据以 2 字节模型参数开头：模型阶数、内存大小和恢复方法。
    该处理器依赖第三方 ``pyppmd``，默认只定义不启用；导入 ``pyppmd`` 后
    再次导入本模块会调用 ``handler_enable()`` 自动启用，调用方也可以手动
    调用 ``ppmd_handler.handler_enable()``。

    :param gen: 压缩数据流。
    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文。
    :return: 解压后的异步数据流。
    """
    import pyppmd

    stream = StreamIO(gen)

    ppmd_header = await stream.read_exactly(2)  # zip ppmd 有两字节的压缩头
    w = int.from_bytes(ppmd_header, 'little')

    mmo = (w & 0x0F) + 1
    sas_mib = ((w >> 4) & 0xFF) + 1
    sas = sas_mib << 20
    wrm = ((w >> 12) & 0x0F)

    dec = pyppmd.PpmdDecompressor(mmo, sas, restore_method=wrm)

    async for chunk in stream.stream_elapsed():
        if data := dec.decompress(chunk):
            yield data


if sys.version_info >= (3, 14):
    algorithm_handler(0x005D)(zstd_handler)

if sys.modules.get('pyppmd'):
    ppmd_handler.handler_enable()
