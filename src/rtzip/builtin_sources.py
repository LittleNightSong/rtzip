"""内置的本地文件数据源。

:class:`LocalFileSourceSync` 适合直接读取本地磁盘上的 ZIP 文件，也常用于
测试和脚本。它使用阻塞式文件 I/O，不依赖任何第三方库。
"""

from .errors import NotEnoughDataError
from . import DataSource
import os


class LocalFileSourceSync(DataSource):
    """基于本地普通文件的同步数据源。

    实例创建时立即以二进制只读方式打开文件，并在整个生命周期内复用同一个
    文件对象。读取方法本身是 ``async`` 的，但内部使用阻塞式 ``seek``/``read``；
    对本地小文件足够简单，不建议用它读取会阻塞很久的网络文件系统。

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
        self.fp = open(file, 'rb')
        self.chunk_size = chunk_size

    async def read_range_stream(self, offset, length):
        """以固定大小的分块流式读取文件区间。

        当剩余数据不足一个分块时，只读取剩余长度并结束迭代。若文件在读取
        过程中被截断，会抛出 :class:`rtzip.NotEnoughDataError`。

        :param offset: 起始偏移量。
        :param length: 需要读取的总字节数。
        :return: 异步生成器，按 ``chunk_size`` 产生数据块。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self.fp.seek(offset)
        size = 0
        while True:
            elapsed = length - size

            if elapsed < self.chunk_size:
                data = self.fp.read(elapsed)

                if len(data) < elapsed:
                    raise NotEnoughDataError(length, size + len(data))

                yield data
                return

            else:
                data = self.fp.read(self.chunk_size)

                if len(data) < self.chunk_size:
                    raise NotEnoughDataError(length, size + len(data))

                yield data

            size += len(data)

    async def read_range(self, offset, length):
        """一次性读取文件中的指定区间。

        :param offset: 起始偏移量。
        :param length: 需要读取的字节数。
        :return: 长度为 ``length`` 的 ``bytes``。
        :raises NotEnoughDataError: 文件实际可用数据少于 ``length``。
        """
        self.fp.seek(offset)
        data = self.fp.read(length)
        if len(data) < length:
            raise NotEnoughDataError(length, len(data))
        return data

    async def get_total_size(self):
        """获取文件当前的总字节数。

        使用 ``fstat`` 而不是 ``seek`` 到末尾，避免改变文件位置。

        :return: 文件大小（``int``）。
        """
        return os.fstat(self.fp.fileno()).st_size

    async def close(self):
        """关闭底层文件对象。

        重复调用是安全的；关闭后不应再发起读取。
        """
        self.fp.close()
