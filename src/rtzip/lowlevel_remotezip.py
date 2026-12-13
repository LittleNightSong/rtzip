"""低层 ZIP 结构读取接口。

:class:`LowLevelRemoteZip` 只负责从数据源读取并解析 EOCD、中央目录和本地
文件头，不做路径规范化、不维护文件名映射，也不处理解密/解压。需要这些
能力时请使用 :class:`rtzip.RemoteZip`，或通过其 ``lowlevel`` 属性访问本类。
"""

import struct

from .protocols import DataSource
from .stream_io import StreamIO
from .zipcore import (
    EOCD, Zip64EOCD, LocalFileHeader, EOCD_SIGNATURE,
    ZIP64_EOCD_LOCATOR_SIGNATURE, ZIP64_EOCD_SIGNATURE, CDENTRY_SIGNATURE,
    BadZipError, CDEntry, LFH_SIGNATURE,
)


class LowLevelRemoteZip:
    """直接操作原始 ZIP 结构的异步读取器。

    所有方法都直接访问 :attr:`source`，不缓存解析结果；重复调用会重复读取
    数据源。该类的实例通常由 :class:`rtzip.RemoteZip` 创建并持有。
    """

    source: DataSource

    async def _read_range(self, offset, length):
        """从数据源读取精确区间。

        :param offset: 起始偏移量。
        :param length: 读取长度。
        :return: 数据源返回的二进制数据。
        """
        return await self.source.read_range_exactly(offset, length)

    def _read_range_stream(self, offset, length):
        """获取数据源的区间流。

        :param offset: 起始偏移量。
        :param length: 读取长度。
        :return: 异步生成器。
        """
        return self.source.read_range_stream_exactly(offset, length)

    __slots__ = ['source']

    def __init__(self, source: DataSource):
        """保存数据源引用。

        :param source: 符合 :class:`rtzip.DataSource` 协议的数据源。
        """
        self.source = source

    async def parse_eocd_at(self, offset: int):
        """解析位于指定偏移量的传统 EOCD。

        :param offset: EOCD 签名所在的偏移量。
        :return: :class:`rtzip.EOCD` 对象。
        :raises BadZipError: 签名不匹配。
        """
        data = await self._read_range(offset, 34)
        if data[:4] != EOCD_SIGNATURE:
            raise BadZipError("Wrong EOCD signature")

        eocd = EOCD.from_buffer(data)
        return eocd

    async def scan_eocd(
        self,
        initial_chunk_size: int = 256,
        max_retry: int = -1,
        retry_factor: int | float = 1,
    ) -> EOCD | Zip64EOCD:
        """从文件尾部向前扫描 EOCD，并按需解析 ZIP64 结构。

        扫描从数据源末尾开始，每次读取一个分块并查找 EOCD 签名。找到后会
        检查关键字段是否为 ZIP64 哨兵值；如果是，则继续读取 ZIP64 EOCD
        Locator 和 ZIP64 EOCD。

        :param initial_chunk_size: 首次读取的分块大小。
        :param max_retry: 最大尝试次数；``-1`` 表示不限制。
        :param retry_factor: 每次失败后分块大小的增长系数。
        :return: :class:`rtzip.EOCD` 或 :class:`rtzip.Zip64EOCD`。
        :raises BadZipError: EOCD、ZIP64 Locator 或 ZIP64 EOCD 签名错误。
        :raises RuntimeError: 达到最大重试次数仍未找到 EOCD，或数据源为空。
        """

        chunk_size = initial_chunk_size
        offset = await self.source.get_total_size()
        cnt = 0

        buffer = bytearray()
        while offset:
            cnt += 1

            read_len = min(offset, chunk_size)
            content = await self._read_range(offset - read_len, read_len)

            offset -= read_len

            _ = buffer
            buffer = bytearray(content)
            buffer.extend(_[:30])

            signature_pos = buffer.rfind(EOCD_SIGNATURE)
            if signature_pos != -1:
                eocd = EOCD.from_buffer(buffer, signature_pos + 4)
                # return cnt
                if (eocd.total_entries == 0xFFFFFFFF or eocd.cd_offset == 0xFFFFFFFF
                        or eocd.cd_size == 0xFFFFFFFF):
                    # 处理 zip64 扩展
                    # 我们需要解析 Locator 并定位到 Zip64 EOCD 获取信息
                    # zip64 locator 在 eocd 前的 20 字节处
                    # 字段包括 4 字节的签名，两个 8 字节数据

                    zip64_locator_offset = signature_pos - 20
                    # 检查需要的数据是否已经存在
                    if zip64_locator_offset < 0:
                        # print("--------------------Zero Padding")
                        data_before = await self._read_range(
                            offset - chunk_size - abs(zip64_locator_offset),
                            abs(zip64_locator_offset),
                        )

                        _ = bytearray(data_before)
                        _.extend(buffer)

                        buffer = _

                        zip64_locator_offset = 0

                    if buffer[
                        zip64_locator_offset: zip64_locator_offset + 4
                    ] != ZIP64_EOCD_LOCATOR_SIGNATURE:
                        raise BadZipError('Wrong zip64 EOCD locator signature')

                    zip64_eocd_disk_id, zip64_eocd_offset, zip64_total_disks = \
                        struct.unpack_from('<4xIQI', buffer, zip64_locator_offset)

                    # print(zip64_eocd_disk_id, zip64_eocd_offset, zip64_total_disks)

                    zip64_eocd_data = bytearray(
                        await self._read_range(zip64_eocd_offset, 96),
                    )

                    if zip64_eocd_data[:4] != ZIP64_EOCD_SIGNATURE:
                        raise BadZipError('Wrong zip64 EOCD signature')

                    zip64_eocd = Zip64EOCD.from_buffer(zip64_eocd_data)
                    # print(zip64_eocd)

                    extra_offset = zip64_eocd.header_size + 4  # 加上 4 字节的签名长度
                    extra_length = zip64_eocd.extra_length
                    extra_end = extra_offset + extra_length

                    # print(extra_offset, extra_end, buffer[extra_offset:extra_end])

                    if extra_end > len(zip64_eocd_data):
                        zip64_eocd_data.extend(
                            await self._read_range(
                                zip64_eocd_offset + 64,
                                extra_end - len(zip64_eocd_data),
                            ),
                        )

                    zip64_eocd.fix_missing(zip64_eocd_data, extra_offset)

                    return zip64_eocd
                else:
                    return eocd

            if max_retry != -1 and cnt >= max_retry:
                raise RuntimeError(f"Failed to find a EOCD after {cnt} retries")

            offset -= chunk_size
            chunk_size = int(chunk_size * retry_factor)
        else:
            raise RuntimeError(f"Failed to find a EOCD after {cnt} retries")

    async def parse_central_directory_in(
        self,
        offset: int,
        size: int,
        fix_zip64: bool = True,
    ):
        """流式解析指定区间内的中央目录条目。

        该异步生成器逐个产出 :class:`rtzip.CDEntry`。遇到正常结束（不足
        46 字节的固定头）时结束迭代。

        :param offset: 中央目录起始偏移量。
        :param size: 中央目录字节数。
        :param fix_zip64: 是否对每个条目应用 ZIP64 扩展修复。
        :return: :class:`rtzip.CDEntry` 的异步生成器。
        :raises BadZipError: 中央目录条目签名错误。
        """
        io = StreamIO(self._read_range_stream(offset, size))

        while True:
            # 读取一个 CDEntry 头
            try:
                header_data = await io.read_exactly(46)

                if header_data[:4] != CDENTRY_SIGNATURE:
                    raise BadZipError('Bad Central Directory Entry signature')

                entry = CDEntry.from_buffer(header_data)

                variant = entry.filename_len + entry.extra_len + entry.comment_len
                data_after = await io.read_exactly(variant)
                assert len(data_after) == variant
                entry.fix_missing(data_after, 0)

                if fix_zip64:
                    entry.fix_zip64()

                yield entry

            except EOFError:
                break

    async def list_central_directory_in(self, offset: int, size: int) -> list[CDEntry]:
        """读取指定区间内的全部中央目录条目。

        :param offset: 中央目录起始偏移量。
        :param size: 中央目录字节数。
        :return: :class:`rtzip.CDEntry` 列表。
        """
        files = [
            i async for i in self.parse_central_directory_in(offset, size)]

        return files

    async def parse_header_at(self, offset: int, fix_zip64: bool = True) -> \
            tuple[LocalFileHeader, bytes | memoryview | bytearray]:
        """解析位于指定偏移量的本地文件头。

        为了减少请求次数，读取时会预留 64 字节的变长字段；如果头部实际更长，
        会再次读取缺失部分。

        :param offset: 本地文件头签名所在的偏移量。
        :param fix_zip64: 是否应用 ZIP64 扩展修复。
        :return: ``(LocalFileHeader, 头部之后的数据)``；第二项可能包含文件内容
            的开头部分，长度取决于本次读取范围。
        :raises BadZipError: 本地文件头签名错误。
        """

        buffer = await self._read_range(offset, 94)  # 30 + 64: 预留64字节的变长字段

        if buffer[:4] != LFH_SIGNATURE:
            raise BadZipError('Bad Local File Header signature')

        # 仅头部模式解析 LocalFileHeader
        header = LocalFileHeader.from_buffer(buffer, 4)
        # print("Dict", dir(header))

        if header.struct_size > 94:
            _ = await self._read_range(offset + 94, header.struct_size - 94)
            buffer = bytes(buffer) + _

        header.fix_missing(buffer, 30)

        if fix_zip64:
            header.fix_zip64()

        # print(header)
        return header, buffer[header.struct_size:]  # 返回剩余的数据部分
