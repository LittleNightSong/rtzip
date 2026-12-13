"""把异步字节流包装成支持精确读取的缓冲流。

:class:`StreamIO` 位于“数据源分块流”和“ZIP 结构解析器”之间：解析器需要
按固定长度读取（例如先读 46 字节的中央目录条目头），而底层数据源只保证
任意分块。该类负责缓存、切片和跨分块读取。
"""

from contextlib import contextmanager

from .protocols import BinaryStream


class StreamIO:
    """带内部缓冲的异步流读取器。

    该类不是线程安全的，也不支持并发读取：同一时刻只允许一个读取操作，
    重入会抛出 :class:`RuntimeError`。流只能被顺序消费，已读过的数据不会
    被保留（内部缓冲会定期压缩或清空）。

    :ivar _data_generator: 底层异步数据源。
    :ivar _buffer: 尚未消费的字节缓冲区。
    :ivar _pos: 当前读取位置在 ``_buffer`` 中的索引。
    :ivar _in_use: 是否有读取操作正在进行。
    :ivar _at_eof: 底层生成器是否已经耗尽。
    """

    __slots__ = ('_data_generator', '_buffer', '_buffer_limit', '_pos', '_in_use', '_at_eof')

    def __init__(
            self,
            async_gen: BinaryStream,
            buffer_limit: int = 8192,
    ):
        """包装一个异步字节流。

        :param async_gen: 产生二进制分块的异步生成器。
        """
        self._data_generator = async_gen
        self._pos = 0
        self._buffer_limit = buffer_limit
        self._buffer = bytearray()
        self._at_eof = False

        self._in_use = False

    @property
    def buffer_limit(self):
        return self._buffer_limit

    def _check_in_use(self):
        """在开始新的读取前检查是否存在并发读取。

        :raises RuntimeError: 已有一个读取操作正在使用该流。
        """
        if self._in_use:
            raise RuntimeError("StreamIO is already in use.")

    @contextmanager
    def _use(self):
        """把当前操作标记为“使用中”，并在退出时复位。

        使用上下文管理器可以保证即使读取过程中抛出异常，``_in_use`` 也会
        被正确清除。
        """
        self._check_in_use()
        self._in_use = True
        try:
            yield
        finally:
            self._in_use = False

    def _advance_pos(self, pos: int):
        """推进读取位置，并按需回收已经消费的缓冲区。

        当累计消费达到 ``buffer_limit`` 字节时，直接删除缓冲区前缀；当刚好读到缓冲区
        末尾时，清空整个缓冲区，避免无界增长。

        :param pos: 本次消费的字节数。
        """
        self._pos += pos
        if self._pos >= self._buffer_limit:
            del self._buffer[:self._pos]
            self._pos = 0

        elif self._pos == len(self._buffer) != 0:
            self._buffer = bytearray()
            self._pos = 0

    @property
    def available(self) -> int:
        """缓冲区中尚未消费的字节数。"""
        return len(self._buffer) - self._pos

    async def _load_data(self, n: int = -1):
        if n == -1:
            async for i in self._data_generator:
                self._buffer.extend(i)

            self._at_eof = True
            return True

        if n < 0:
            raise ValueError("Invalid n")

        sentinel = object()
        while self.available < n:
            chunk = await anext(self._data_generator, sentinel)
            if chunk is sentinel:
                self._at_eof = True
                break
            if chunk:
                self._buffer.extend(chunk)

        return self.available >= n

    def _consume(self, n: int) -> bytearray:
        if n < 0:
            n = self.available
        data = self._buffer[self._pos:self._pos + n]
        self._advance_pos(n)
        return data

    @property
    def at_eof(self):
        """底层数据流是否已经读完。"""
        return self._at_eof

    @property
    def in_use(self):
        """当前是否有读取操作正在进行。"""
        return self._in_use

    async def check_eof(self):
        with self._use():
            try:
                self._buffer.extend(await anext(self._data_generator))
            except StopAsyncIteration:
                self._at_eof = True

        return self._at_eof

    async def read_exactly(self, n: int = 1) -> bytearray:
        """精确读取 ``n`` 个字节。

        如果底层流在凑满 ``n`` 字节之前结束，会抛出 :class:`EOFError`；
        已缓存但不足 ``n`` 的数据不会被返回。

        :param n: 需要读取的字节数，必须是非负整数。
        :return: 长度为 ``n`` 的 ``bytearray``。
        :raises ValueError: ``n`` 为负数。
        :raises EOFError: 底层流提前结束。
        :raises RuntimeError: 存在并发读取。
        """
        with self._use():
            ok = await self._load_data(n)

            if not ok:
                raise EOFError() from None

            return self._consume(n)

    async def read(self, n: int = -1) -> bytearray:
        """最多读取 ``n`` 个字节。

        ``n=-1`` 时读取剩余全部数据；其他负数会抛出 :class:`ValueError`。
        当 ``n >= 0`` 且底层流不足 ``n`` 字节时，返回实际读到的全部数据，
        不会抛异常。

        :param n: 需要读取的字节数，或 ``-1`` 表示读到流末尾。
        :return: 读取到的数据；流已结束时可能为空。
        :raises ValueError: ``n`` 是除 ``-1`` 以外的负数。
        :raises RuntimeError: 存在并发读取。
        """
        with self._use():
            await self._load_data(n)
            return self._consume(n)

    async def stream_elapsed(self):
        """先产出缓冲区中的剩余数据，再继续产出底层流的剩余分块。

        该方法适合“已经用 :meth:`read_exactly` 解析完头部，接下来要把剩余
        内容原样交给解压器”的场景。迭代完成后 :attr:`at_eof` 会被置为
        ``True``。

        :return: 异步生成器，按块产生剩余数据。
        :raises RuntimeError: 存在并发读取。
        """
        with self._use():
            if len(self._buffer) != self._pos:
                data = memoryview(self._buffer)[self._pos:]
                self._buffer = bytearray()
                self._pos = 0
                yield data

            async for chunk in self._data_generator:
                yield chunk

            self._at_eof = True
