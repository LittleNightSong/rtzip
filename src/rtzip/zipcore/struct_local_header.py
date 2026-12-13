import dataclasses
import datetime
import struct
from collections.abc import Buffer
from typing import Self

from .const import ZipFlags
from .errors import BadZipError, NotEnoughDataError
from .methods import decode_filename, msdos_datetime_to_datetime, parse_extra_fields
from .struct_cdentry import CDEntry


@dataclasses.dataclass(slots=True)
class LocalFileHeader:
    """ZIP 的本地文件头（Local File Header）。

    本地文件头位于文件内容之前，包含该条目的元数据。使用数据描述符时，
    这里的 CRC 和大小字段可能不可靠，应与中央目录条目交叉校验。

    :ivar extract_version: 解压所需的最低 ZIP 版本。
    :ivar flags: 通用目的标志位。
    :ivar algorithm: 压缩算法编号。
    :ivar last_modified_time: MS-DOS 格式的修改时间。
    :ivar last_modified_date: MS-DOS 格式的修改日期。
    :ivar crc32: 文件内容的 CRC32 校验值。
    :ivar compress_size: 压缩后大小。
    :ivar file_size: 解压后大小。
    :ivar filename_len: 文件名长度。
    :ivar extra_len: 扩展字段长度。
    :ivar filename: 文件名（原始字节）。
    :ivar raw_extra_fields: 原始扩展字段字节串。
    :ivar _extra_fields: 惰性解析后的扩展字段缓存。
    """
    __STRUCT__ = struct.Struct("<HHHHHIIIHH")

    extract_version: int
    flags: int
    algorithm: int
    last_modified_time: int
    last_modified_date: int
    crc32: int
    compress_size: int
    file_size: int
    filename_len: int
    extra_len: int

    filename: bytes
    raw_extra_fields: bytes

    _extra_fields: dict[int, bytes] | None = None

    def get_extra_fields(self) -> dict[int, bytes]:
        """惰性解析的扩展字段字典。

        映射关系为 ``header_id -> raw_data``，首次访问时解析并缓存。

        :return: 扩展字段字典。
        """
        if self._extra_fields is None:
            self._extra_fields = parse_extra_fields(self.raw_extra_fields)

        return self._extra_fields

    def get_extra_field(self, id: int):
        return self.get_extra_fields()[id]

    def get_filename(self) -> str:
        """解码后的文件名。

        解码顺序为 UTF-8 标志位 -> Unicode Path 扩展字段 -> CP437，详见
        :func:`rtzip.zipcore.methods.decode_filename`。

        :return: 解码后的文件名。
        """
        return decode_filename(self.filename, self.flags, self.get_extra_fields())

    def get_last_modified(self) -> datetime.datetime:
        """文件的最后修改时间。

        :return: 无时区的朴素 ``datetime``。
        :raises BadZipError: 日期/时间字段不合法。
        """
        try:
            return msdos_datetime_to_datetime(
                self.last_modified_date,
                self.last_modified_time,
            )
        except ValueError:
            raise BadZipError("Bad MS-DOS format date/time.")

    @property
    def struct_size(self) -> int:
        """本地文件头的总大小（包含 4 字节签名）。

        :return: 头部字节数。
        """
        # Signature(4) + Header(26) + Filename(n) + Extra Fields(m)
        return 30 + self.filename_len + self.extra_len

    def fix_zip64(self):
        """从 ZIP64 扩展字段补全大小信息。

        读取扩展字段 ``0x0001`` 中的前两个 8 字节整数，分别作为解压后大小
        和压缩后大小；当前实现会无条件覆盖这两个字段。

        :raises struct.error: ZIP64 扩展字段不足 16 字节。
        """
        if zip64_data := self.get_extra_fields().get(0x0001):
            original_size, compressed_size = struct.unpack('<QQ', zip64_data)
            self.file_size = original_size
            self.compress_size = compressed_size

    def fix_data_descriptor(self, entry: CDEntry):
        """使用中央目录条目回填 CRC 和大小字段。

        这通常用于处理 data descriptor 场景：打包时本地文件头中的这些字段
        可能为 0，而中央目录中保存了最终值。

        :param entry: 对应的中央目录条目。
        """
        if self.flags & ZipFlags.data_descriptor:
            self.file_size = entry.original_size
            self.compress_size = entry.compress_size
            self.crc32 = entry.crc32

    @classmethod
    def from_buffer(cls, buffer: Buffer, offset: int = 4) -> Self:
        """从缓冲区解析本地文件头。

        固定头解析完成后，如果缓冲区包含完整的变长字段，会自动调用
        :meth:`fix_missing` 填充文件名和扩展字段。

        :param buffer: 包含头部数据的缓冲区。
        :param offset: 固定字段起始位置；默认跳过 4 字节签名。
        :return: :class:`LocalFileHeader` 实例。
        """
        # 解析固定头部
        buf = memoryview(buffer)
        values = cls.__STRUCT__.unpack_from(buffer, offset)
        self = cls(
            *values,
            filename=b'',
            raw_extra_fields=b'',
        )  # 先置 filename 等变长字段为空，再在后期填充

        if buf.nbytes - offset >= self.struct_size:
            self.fix_missing(buffer, offset + 26)

        return self

    def is_completed(self) -> bool:
        """文件名和扩展字段是否已经完整填充。

        :return: 完整返回 ``True``。
        """
        return (
                self.filename_len == len(self.filename)
                and self.extra_len == len(self.raw_extra_fields)
        )

    def fix_missing(self, data_after: Buffer, offset: int):
        """从缓冲区填充文件名和扩展字段。

        :param data_after: 包含变长字段的缓冲区。
        :param offset: 文件名在缓冲区中的起始位置。
        :raises NotEnoughDataError: 缓冲区不足以容纳文件名。
        """
        buf = memoryview(data_after)
        pos = offset

        if buf.nbytes - offset < self.filename_len:
            raise NotEnoughDataError(self.filename_len, buf.nbytes - offset)

        _ = self.filename_len
        self.filename = bytes(buf[pos:pos + _])
        pos += _

        _ = self.extra_len
        self.raw_extra_fields = bytes(buf[pos:pos + _])
        pos += _

        return self
