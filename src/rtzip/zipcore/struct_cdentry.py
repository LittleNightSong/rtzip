import dataclasses
import datetime
import struct
from collections.abc import Buffer
from typing import Self

from .const import ZipFlags
from .ext_external_attr import OSExternalAttrs, parse_external_attrs
from .methods import decode_filename, msdos_datetime_to_datetime, parse_extra_fields
from .errors import UnsupportedStrongEncryptionError, NotEnoughDataError


@dataclasses.dataclass(slots=True)
class CDEntry:
    """中央目录中的一个文件条目。

    ZIP 的中央目录由固定 46 字节头（含 4 字节签名）和三个变长字段组成。
    本类默认按“已跳过签名”的方式解析，因此字段偏移从签名之后开始。

    :ivar version_made_by: 创建者版本；高字节为主机系统，低字节为 ZIP 版本。
    :ivar extract_version: 解压所需的最低 ZIP 版本。
    :ivar flags: 通用目的标志位，可参考 :class:`rtzip.zipcore.const.ZipFlags`。
    :ivar algorithm: 压缩算法编号，可参考 :class:`rtzip.zipcore.const.ZipAlgorithms`。
    :ivar last_modified_time: MS-DOS 格式的修改时间。
    :ivar last_modified_date: MS-DOS 格式的修改日期。
    :ivar crc32: 文件内容的 CRC32 校验值（整数形式）。
    :ivar compress_size: 压缩后大小。
    :ivar original_size: 解压后大小。
    :ivar filename_len: 文件名长度。
    :ivar extra_len: 扩展字段长度。
    :ivar comment_len: 条目注释长度。
    :ivar volumn: 条目所在的分卷编号。
    :ivar internal_file_attrs: 内部文件属性。
    :ivar external_file_attrs: 外部文件属性，解释方式取决于主机系统。
    :ivar local_header_offset: 本地文件头的起始偏移量。
    :ivar filename: 文件名（原始字节，未解码）。
    :ivar raw_extra_fields: 原始扩展字段字节串。
    :ivar comment: 条目注释（原始字节）。
    :ivar _extra_fields: 惰性解析后的扩展字段缓存。
    """

    __STRUCT__ = struct.Struct("<HHHHHHIIIHHHHHII")

    version_made_by: int
    extract_version: int

    flags: int
    algorithm: int
    last_modified_time: int
    last_modified_date: int
    crc32: int
    compress_size: int
    original_size: int
    filename_len: int
    extra_len: int
    comment_len: int
    volumn: int
    internal_file_attrs: int
    external_file_attrs: int
    local_header_offset: int

    filename: bytes
    raw_extra_fields: bytes
    comment: bytes

    _extra_fields: dict[int, bytes] | None = dataclasses.field(default=None, repr=False)

    def get_filename(self) -> str:
        """解码后的文件名。

        解码顺序为 UTF-8 标志位 -> Unicode Path 扩展字段 -> CP437，详见
        :func:`rtzip.zipcore.methods.decode_filename`。

        :return: 解码后的文件名。
        """
        return decode_filename(self.filename, self.flags, self.get_extra_fields())

    def get_last_modified(self) -> datetime.datetime:
        """把 MS-DOS 日期/时间字段转换为 ``datetime``。

        :return: 无时区的朴素 ``datetime``。
        :raises BadZipError: 日期/时间字段不合法。
        """
        try:
            return msdos_datetime_to_datetime(
                self.last_modified_date,
                self.last_modified_time,
            )
        except ValueError:
            from .errors import BadZipError
            raise BadZipError("Bad MS-DOS format date/time.")

    def is_encrypted(self):
        """该条目是否使用了加密（传统加密或 WinZip AES）。

        :return: 是否加密。
        """
        return bool(self.flags & ZipFlags.encrypted)

    def is_strong_encryption(self):
        """是否设置了强加密标志位。

        :return: 是否启用强加密。
        """
        return bool(self.flags & ZipFlags.strong_encryption)

    def raise_for_strong_encryption(self):
        if self.is_strong_encryption():
            raise UnsupportedStrongEncryptionError()

    def get_create_system(self) -> int:
        """创建者使用的主机系统编号。

        :return: 高字节值，参见 :class:`rtzip.zipcore.const.ZipHostOS`。
        """
        return (self.version_made_by >> 8) & 0xFF

    def get_create_zip_ver(self) -> tuple[int, int]:
        """创建者使用的 ZIP 规范版本。

        :return: ``(主版本, 次版本)``。
        """
        zip_ver = (self.version_made_by & 0xFF)
        return divmod(zip_ver, 10)

    def get_extract_version(self) -> tuple[int, int]:
        return divmod(self.extract_version, 10)

    def get_external_attrs(self) -> OSExternalAttrs:
        """解析外部文件属性。

        :return: 对应主机系统的属性对象。
        :raises ValueError: 主机系统编号不受支持。
        """
        return parse_external_attrs(self.external_file_attrs, self.get_create_system())

    def is_folder(self):
        """该条目是否表示目录。

        首先基于外部文件属性判断，失败后回退到基于文件名末尾是否有 ``/`` 推断

        :return: 是否为目录。
        """
        try:
            return self.get_external_attrs().is_folder
        except ValueError:
            return self.filename.endswith(b'/')

    def is_zip64(self):
        """是否需要 ZIP64 扩展才能获得完整大小信息。

        :return: 是否包含 ZIP64 大小字段。
        """
        return (
                self.compress_size == 0xFFFFFFFF
                or self.original_size == 0xFFFFFFFF
                or self.local_header_offset == 0xFFFFFFFF
                or self.volumn == 0xFFFF
        )

    def has_data_descriptor(self):
        """是否使用了数据描述符（Data Descriptor）。

        使用数据描述符时，本地文件头中的 CRC 和大小字段可能为 0，应以中央
        目录中的值为准。

        :return: 是否启用数据描述符。
        """
        return bool(self.flags & ZipFlags.data_descriptor)

    def get_extra_fields(self) -> dict[int, bytes]:
        """惰性解析的扩展字段字典。

        映射关系为 ``header_id -> raw_data``，首次访问时会解析并缓存。

        :return: 扩展字段字典。
        """
        if getattr(self, '_extra_fields', None) is None:
            self._extra_fields = parse_extra_fields(self.raw_extra_fields)

        # pyrefly: ignore[bad-return]
        return self._extra_fields  # type: ignore

    def get_extra_field(self, id: int):
        return self.get_extra_fields()[id]

    @property
    def struct_size(self):
        """中央目录条目占用的总字节数。

        包含 4 字节签名、42 字节固定头和变长的文件名/扩展字段/注释。

        :return: 条目总长度。
        """
        # Signature (4) + Header(42) + Filename + Extra Fields + Comment
        return 46 + self.filename_len + self.extra_len + self.comment_len

    def predict_header_size(self):
        """根据中央目录字段预测本地文件头的大小（包含签名）。

        本地文件头的扩展字段可能与中央目录不同，因此该值只是预测值；需要
        精确偏移时应重新解析本地文件头。

        :return: 预测的本地文件头字节数。
        """
        return 30 + self.filename_len + self.extra_len
        # Signature(4) + LocalFileHeader(26) + Filename + Extra Fields

    def is_completed(self) -> bool:
        """文件名和扩展字段是否已经完整填充。

        该方法不检查注释字段。

        :return: 完整返回 ``True``。
        """
        return (
                self.filename_len == len(self.filename)
                and self.extra_len == len(self.raw_extra_fields)
        )

    # ---

    @classmethod
    def from_buffer(cls, buffer: Buffer, offset=4) -> Self:
        """从缓冲区解析中央目录条目。

        固定头解析完成后，如果缓冲区包含完整的变长字段，会自动调用
        :meth:`fix_missing` 填充文件名、扩展字段和注释。

        :param buffer: 包含条目数据的缓冲区。
        :param offset: 固定字段起始位置；默认跳过 4 字节签名。
        :return: :class:`CDEntry` 实例。
        """
        buffer = memoryview(buffer)
        values = cls.__STRUCT__.unpack_from(buffer, offset)
        self = cls(*values, filename=b'', comment=b'', raw_extra_fields=b'')

        if buffer.nbytes >= self.struct_size:
            self.fix_missing(buffer, offset + 42)

        return self

    def fix_missing(self, data_after: Buffer, offset: int):
        """从缓冲区填充变长的文件名、扩展字段和注释。

        :param data_after: 包含变长字段的缓冲区。
        :param offset: 文件名在缓冲区中的起始位置。
        :raises NotEnoughDataError: 缓冲区不足以容纳声明的变长字段。
        """
        buf = memoryview(data_after)
        filename_len, extra_len, comment_len = (
            self.filename_len,
            self.extra_len,
            self.comment_len,
        )

        if buf.nbytes < filename_len + extra_len + comment_len:
            raise NotEnoughDataError(
                filename_len + extra_len + comment_len,
                buf.nbytes - offset,
            )

        pos = offset
        self.filename = bytes(buf[pos:pos + filename_len])
        pos += filename_len

        self.raw_extra_fields = bytes(buf[pos:pos + extra_len])
        pos += extra_len

        self.comment = bytes(buf[pos:pos + comment_len])
        pos += comment_len

    def fix_zip64(self):
        """从 ZIP64 扩展字段（ID ``0x0001``）补全被置为哨兵值的字段。

        按 ZIP 规范顺序读取解压后大小、压缩后大小、本地文件头偏移量和分卷
        编号；只有对应字段当前为哨兵值时才覆盖。

        :raises NotEnoughDataError: 扩展字段长度不足。
        """
        if zip64_data := self.get_extra_fields().get(1):
            z = memoryview(zip64_data)
            length = len(z)
            offset = 0

            def readint(n=8, /):
                """从 ZIP64 扩展字段中读取一个小端整数。"""
                nonlocal offset
                offset += n
                if offset > length:
                    raise NotEnoughDataError(n, length - offset + n)

                return int.from_bytes(z[offset - n:offset], 'little')

            if self.original_size == 0xFFFFFFFF:
                self.original_size = readint()
            if self.compress_size == 0xFFFFFFFF:
                self.compress_size = readint()
            if self.local_header_offset == 0xFFFFFFFF:
                self.local_header_offset = readint()
            if self.volumn == 0xFFFF:
                self.volumn = readint(4)
