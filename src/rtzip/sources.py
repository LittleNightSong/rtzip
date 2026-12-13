"""内置的本地文件数据源。

:class:`LocalFileSourceSync` 适合直接读取本地磁盘上的 ZIP 文件，也常用于
测试和脚本。它使用阻塞式文件 I/O，不依赖任何第三方库。
"""
import os
from typing import BinaryIO

from rtzip.zipcore import NotEnoughDataError
from .protocols import DataSource, BinaryData


class GenericIOSource(DataSource):
    """基于 :class:`typing.BinaryIO` 协议的同步数据源。
    读取方法本身是 ``async`` 的，但内部使用阻塞式 ``seek``/``read``；

    :ivar fobj: 使用的 IO 对象。
    :ivar chunk_size: 流式读取时单次从文件读取的最大字节数。
    """

    def __init__(self, fobj: BinaryIO, chunk_size=2048):
        self.fobj = fobj
        self.chunk_size = chunk_size

        if chunk_size <= 0:
            raise ValueError("chunk_size must be a positive integer")

    async def read_range_stream_exactly(self, offset, length):
        """以固定大小的分块流式读取文件区间。

        当剩余数据不足一个分块时，只读取剩余长度并结束迭代。若文件在读取
        过程中被截断，会抛出 :class:`rtzip.NotEnoughDataError`。

        :param offset: 起始偏移量。
        :param length: 需要读取的总字节数。
        :return: 异步生成器，按 ``chunk_size`` 产生数据块。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self.fobj.seek(offset)
        size = 0
        while size < length:
            read_len = min(self.chunk_size, length - size)
            data = self.fobj.read(read_len)

            if len(data) < read_len:
                raise NotEnoughDataError(length, size + len(data))

            size += len(data)
            if data:
                yield data

    async def read_range_exactly(self, offset, length):
        """一次性读取文件中的指定区间。

        :param offset: 起始偏移量。
        :param length: 需要读取的字节数。
        :return: 长度为 ``length`` 的 ``bytes``。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self.fobj.seek(offset)
        data = self.fobj.read(length)
        if len(data) < length:
            raise NotEnoughDataError(length, len(data))
        return data

    async def read_range(self, offset, length, /) -> BinaryData:
        self.fobj.seek(offset)
        return self.fobj.read(length)

    async def get_total_size(self):
        """获取文件当前的总字节数。

        优先使用 ``fstat`` 而不移动文件位置；对于 ``BytesIO`` 等没有真实
        文件描述符的对象，回退到“记录位置 -> 跳到末尾 -> 复原位置”的方式。

        :return: 文件大小（``int``）。
        """
        try:
            return os.fstat(self.fobj.fileno()).st_size
        except (AttributeError, OSError):
            import io
            pos = self.fobj.tell()
            self.fobj.seek(0, io.SEEK_END)
            size = self.fobj.tell()
            self.fobj.seek(pos)
            return size

    async def setup(self):
        """数据源在构造时已经就绪，无需额外初始化。"""
        return None

    async def close(self):
        """关闭底层文件对象。

        重复调用是安全的；关闭后不应再发起读取。
        """
        self.fobj.close()


class LocalFileSourceSync(DataSource):
    """基于本地普通文件的同步数据源。

    实例创建时不打开文件，而是在首次读取（或显式调用 :meth:`setup`）时以
    二进制只读方式打开，并在整个生命周期内复用同一个文件对象。读取方法本身
    是 ``async`` 的，但内部使用阻塞式 ``seek``/``read``；对本地小文件足够
    简单，不建议用它读取会阻塞很久的网络文件系统。

    :ivar file: 打开的文件路径或文件对象（原样保存）。
    :ivar fp: 已打开的二进制文件对象。
    :ivar chunk_size: 流式读取时单次从文件读取的最大字节数。
    """

    def __init__(self, file, chunk_size=2048):
        """打开本地文件并创建数据源。

        :param file: 文件路径，传给内置 :func:`open`。
        :param chunk_size: 流式读取的分块大小，单位为字节。
        """
        self.file = file
        if chunk_size <= 0:
            raise ValueError("chunk_size must be a positive integer")
        self.fp = None
        self.chunk_size = chunk_size

    async def read_range_stream_exactly(self, offset, length):
        """以固定大小的分块流式读取文件区间。

        当剩余数据不足一个分块时，只读取剩余长度并结束迭代。若文件在读取
        过程中被截断，会抛出 :class:`rtzip.NotEnoughDataError`。

        :param offset: 起始偏移量。
        :param length: 需要读取的总字节数。
        :return: 异步生成器，按 ``chunk_size`` 产生数据块。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self._ensure_open()
        self.fp.seek(offset)
        size = 0
        while size < length:
            read_len = min(self.chunk_size, length - size)
            data = self.fp.read(read_len)

            if len(data) < read_len:
                raise NotEnoughDataError(length, size + len(data))

            size += len(data)
            if data:
                yield data

    async def read_range_exactly(self, offset, length):
        """一次性读取文件中的指定区间。

        :param offset: 起始偏移量。
        :param length: 需要读取的字节数。
        :return: 长度为 ``length`` 的 ``bytes``。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self._ensure_open()
        self.fp.seek(offset)
        data = self.fp.read(length)
        if len(data) < length:
            raise NotEnoughDataError(length, len(data))
        return data

    async def read_range(self, offset, length, /) -> BinaryData:
        """一次性读取最多 ``length`` 字节；到达文件末尾时返回更短的数据。"""
        self._ensure_open()
        self.fp.seek(offset)
        return self.fp.read(length)

    async def get_total_size(self):
        """获取文件当前的总字节数。

        使用 ``fstat`` 而不是 ``seek`` 到末尾，避免改变文件位置。

        :return: 文件大小（``int``）。
        """
        self._ensure_open()
        return os.fstat(self.fp.fileno()).st_size

    def _ensure_open(self):
        """确保底层文件对象已经打开。

        读取与大小查询都可能在 :meth:`setup` 之前发生，因此这里做惰性打开，
        保证数据源在两种调用顺序下都能工作。
        """
        if self.fp is None:
            self.fp = open(self.file, "rb")

    async def setup(self):
        """显式打开底层文件；重复调用是安全的。"""
        self._ensure_open()

    async def close(self):
        """关闭底层文件对象。

        重复调用是安全的；关闭后不应再发起读取。
        """
        if self.fp is not None:
            self.fp.close()
            self.fp = None


def create_bytes_source(data: bytes, chunk_size=2048):
    """从内存字节串创建数据源。

    :param data: 完整的 ZIP 数据。
    :param chunk_size: 流式读取的分块大小。
    :return: 基于 :class:`io.BytesIO` 的 :class:`GenericIOSource`。
    """
    import io
    return GenericIOSource(io.BytesIO(data), chunk_size)
