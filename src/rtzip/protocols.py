"""远程 ZIP 数据源协议。

``rtzip`` 不绑定具体的存储或网络实现，只要求调用方提供一个符合
:class:`DataSource` 的对象。数据源负责按字节区间读取数据：精确读取方法
必须返回请求长度的数据，宽松读取方法则允许在数据末尾提前结束；ZIP 结构
解析由 :class:`rtzip.RemoteZip` 完成。
"""

import typing
from typing import AsyncGenerator

BinaryData = bytes | bytearray | memoryview
"""ZIP 读取流程中传递的二进制数据类型。"""

BinaryStream = AsyncGenerator[BinaryData, None]
"""异步二进制数据流。"""


class DataSource(typing.Protocol):
    """随机访问二进制数据源需要实现的协议。

    该协议是结构化的（structural typing）：不要求显式继承，只要实现了
    下面六个方法即可传给 :class:`rtzip.RemoteZip`。所有区间读取都使用
    “起始偏移量 + 长度”的语义，偏移量从 0 开始。

    实现方需要注意：

    * ``read_range_exactly`` 和 ``read_range_stream_exactly`` 必须返回准确
      长度的数据；``read_range`` 允许返回不超过 ``length`` 的数据。
    * ``read_range_stream_exactly`` 是同步方法，返回异步生成器/异步迭代器；
      调用时不要 ``await`` 这个方法本身。
    * 异步读取方法会在事件循环中执行，底层若使用阻塞 I/O，应考虑自行
      放到线程池中，避免阻塞其他协程。
    """

    async def read_range_exactly(self, offset, length, /) -> BinaryData:
        """读取指定的一段数据。

        :param offset: 数据起始偏移量，从 0 开始。
        :param length: 需要读取的字节数。
        :return: 长度为 ``length`` 的二进制数据。
        :raises Exception: 数据源无法提供足够数据时应抛出异常。
        """

    async def read_range(self, offset, length, /) -> BinaryData:
        """读取最长为某大小的一段数据

        :param offset: 数据起始偏移量，从 0 开始
        :param length: 最大返回的长度
        :return: 长度不大于 ``length`` 的二进制数据
        """

    def read_range_stream_exactly(self, offset, length, /) -> BinaryStream:
        """以异步流的方式读取指定的一段数据。

        返回一个异步生成器（或实现 ``__aiter__``/``__anext__`` 的异步
        迭代器），所有分块拼接后的总长度必须等于 ``length``。

        :param offset: 数据起始偏移量，从 0 开始。
        :param length: 需要读取的字节数。
        :return: 产生二进制分块的异步生成器。
        :raises Exception: 数据源在无法提供足够数据时应抛出异常
        """

    async def get_total_size(self) -> int:
        """获取数据源的总大小。

        该值用于从文件尾部反向扫描 EOCD。无法获取大小或大小不可信时，
        应抛出异常中断操作，而不是返回猜测值。

        :return: 数据源的字节总数。
        """

    async def setup(self):
        """初始化数据源。

        :meth:`rtzip.RemoteZip.init` 在读取 EOCD 和中央目录之前调用该
        方法。默认实现为空操作，数据源可以在这里建立连接或准备会话。

        注意：``get_total_size`` 和区间读取可能在 ``setup`` 之前发生，因此
        这些方法自身也应确保连接/会话已经就绪（或可安全地按需创建）。
        """
        ...

    async def close(self):
        """关闭数据源并释放其占用的资源。

        默认实现为空操作。该方法应允许重复调用。
        """
        ...
