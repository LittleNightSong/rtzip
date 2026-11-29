"""ZIP 二进制结构的数据类与解析工具。

本模块只负责“字节 ↔ 结构对象”的转换，不发起任何数据源读取。高层读取流程
会根据中央目录/本地文件头的字段定位内容区间，再由本模块的对象暴露文件名、
压缩算法、大小、时间戳、外部属性等信息。

ZIP 中的整数除特殊说明外均为小端序。包含签名的解析方法通常通过
``offset=4`` 跳过 4 字节签名，而结构体本身不保存签名字段。
"""

import dataclasses
import datetime
import enum
import struct
from collections.abc import Buffer
from typing import Self

EXTRA_FIELD_HEADER = struct.Struct("<HH")
"""扩展字段的公共头：2 字节 header ID + 2 字节数据长度。"""


def parse_extra_fields(buffer):
    """解析 ZIP 扩展字段序列。

    扩展字段的布局为若干个 ``(header_id, data_size, data)`` 三元组，直到
    缓冲区结束。数据不足 4 字节的尾部会被忽略；如果声明的数据长度超过剩余
    字节，则只返回实际存在的部分。

    :param buffer: 包含扩展字段的缓冲区。
    :return: ``header_id -> raw_data`` 的字典；重复 ID 时后出现的覆盖前面的。
    """
    res = {}

    buffer = memoryview(buffer)
    length = buffer.nbytes
    offset = 0

    while offset + 4 <= length:
        header_id, n_data = EXTRA_FIELD_HEADER.unpack_from(buffer, offset)

        offset += 4
        res[header_id] = buffer[offset: offset + n_data].tobytes()
        offset += n_data

    return res


def msdos_datetime_to_datetime(dos_date: int, dos_time: int) -> datetime.datetime:
    """把 MS-DOS 格式的日期和时间转换为 :class:`datetime.datetime`。

    ZIP 使用两个 16 位字段保存时间，秒的精度为 2 秒，且不带时区信息。
    返回的对象是“本地时间”语义的朴素 ``datetime``。

    :param dos_date: 16 位 MS-DOS 日期整数。
    :param dos_time: 16 位 MS-DOS 时间整数。
    :return: 对应的 ``datetime`` 对象（无时区）。
    :raises ValueError: 日期或时间字段超出合法范围。
    """
    # 解析日期
    year = ((dos_date >> 9) & 0x7F) + 1980  # 提取位 9-15，并加上 1980
    month = (dos_date >> 5) & 0x0F  # 提取位 5-8
    day = dos_date & 0x1F  # 提取位 0-4

    # 解析时间
    hour = (dos_time >> 11) & 0x1F  # 提取位 11-15
    minute = (dos_time >> 5) & 0x3F  # 提取位 5-10
    second = (dos_time & 0x1F) * 2  # 提取位 0-4，并乘以 2 得到实际秒数

    # 构造并返回 datetime 对象
    return datetime.datetime(year, month, day, hour, minute, second)


class ZipFlags(enum.IntFlag):
    """ZIP 通用目的标志位（General Purpose Bit Flag）。

    这些标志出现在中央目录条目和本地文件头中，但两处的某些位可能不同步，
    解析时应以中央目录为准。
    """

    encrypted = enum.auto()
    compression_option_1 = enum.auto()
    compression_option_2 = enum.auto()
    data_descriptor = enum.auto()
    enhanced_deflation = enum.auto()
    compressed_patched_data = enum.auto()
    strong_encryption = enum.auto()
    # bit 07-10 is unused
    language = 1 << 11
    # reserved = 1 << 12
    mask_header_values = 1 << 13
    # reserved_1 = 1 << 14
    # reserved_2 = 1 << 15


class ZipHostOS(enum.IntEnum):
    """ZIP 条目“创建者主机系统”字段的常见取值。"""

    msdos = 0
    unix = 3
    nt = 10
    osx = 19


class ZipExternalFileAttrs:
    """ZIP 外部文件属性的解析工具集合。

    ZIP 的外部属性字段解释方式取决于创建者主机系统。本类为 MS-DOS、
    Unix 和 macOS 提供了解析器，并通过 :meth:`parse` 按主机系统分派。
    """

    class UnixFileTypes(enum.IntEnum):
        """Unix ``st_mode`` 高 4 位表示的文件类型。"""

        fifo = 1
        char_device = 2
        folder = 4
        block_device = 6
        norm = 8
        symlink = 10
        socket = 12

    @dataclasses.dataclass(slots=True)
    class UnixAttrs:
        """Unix 主机系统下的外部属性。

        :ivar st_mode: 低 12 位权限位（不含文件类型）。
        :ivar file_type: 文件类型；没有类型位时为 ``None``。
        """

        st_mode: int
        file_type: 'ZipExternalFileAttrs.UnixFileTypes | None'

        @property
        def is_fifo(self):
            """是否为 FIFO/命名管道。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.fifo

        @property
        def is_char_device(self):
            """是否为字符设备。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.char_device

        @property
        def is_folder(self):
            """是否为目录。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.folder

        @property
        def is_block_device(self):
            """是否为块设备。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.block_device

        @property
        def is_norm(self):
            """是否为普通文件。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.norm

        @property
        def is_symlink(self):
            """是否为符号链接。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.symlink

        @property
        def is_socket(self):
            """是否为 Unix 套接字。"""
            return self.file_type == ZipExternalFileAttrs.UnixFileTypes.socket

        @classmethod
        def from_short(cls, attrs: int):
            """从 32 位外部属性字段解析 Unix 属性。

            :param attrs: 中央目录中的 32 位外部属性。
            :return: :class:`UnixAttrs` 实例。
            """
            st_mode = (attrs >> 16) & 0xfff
            file_type = (attrs >> 28) & 0x0f
            return cls(
                st_mode,
                ZipExternalFileAttrs.UnixFileTypes(file_type) if file_type else None
            )

    class MSDOSAttrFlags(enum.IntFlag):
        """MS-DOS 外部属性低字节中的文件属性位。"""

        ro = enum.auto()
        hidden = enum.auto()
        system = enum.auto()
        vol_label = enum.auto()
        directory = enum.auto()
        archive = enum.auto()

    class MSDOSAttrs:
        """MS-DOS 主机系统下的外部属性。

        :ivar raw: 原始属性低字节。
        """

        def __init__(self, short):
            """保存原始属性值。

            :param short: 外部属性的低字节。
            """
            self.raw = short

        @property
        def ro(self):
            """是否只读。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.ro)

        @property
        def system(self):
            """是否为系统文件。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.system)

        @property
        def hidden(self):
            """是否为隐藏文件。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.hidden)

        @property
        def vol_label(self):
            """是否为卷标。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.vol_label)

        @property
        def directory(self):
            """是否为目录。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.directory)

        @property
        def is_folder(self):
            """是否为目录（``directory`` 的别名）。"""
            return self.directory

        @property
        def archive(self):
            """是否设置了归档位。"""
            return bool(self.raw & ZipExternalFileAttrs.MSDOSAttrFlags.archive)

        @classmethod
        def from_short(cls, attrs: int):
            """从 32 位外部属性字段解析 MS-DOS 属性。

            :param attrs: 中央目录中的 32 位外部属性。
            :return: :class:`MSDOSAttrs` 实例。
            """
            # external file attributes 的低字节对应 DOS 属性
            return cls(attrs & 0xFF)

    OSXAttrs = UnixAttrs

    @classmethod
    def parse(cls, attrs: int, host_os: int) -> 'OSExternalAttrs':
        """按创建者主机系统解析外部属性。

        :param attrs: 中央目录中的 32 位外部属性。
        :param host_os: 创建者主机系统编号，参见 :class:`ZipHostOS`。
        :return: MS-DOS、Unix 或 macOS 属性对象。
        :raises ValueError: 主机系统编号不受支持。
        """
        match host_os:
            case ZipHostOS.msdos:
                return cls.MSDOSAttrs.from_short(attrs)
            case ZipHostOS.unix:
                return cls.UnixAttrs.from_short(attrs)
            case ZipHostOS.osx:
                return cls.OSXAttrs.from_short(attrs)
            case _:
                raise ValueError(f"Unsupported host OS: {host_os}")


type OSExternalAttrs = ZipExternalFileAttrs.MSDOSAttrs | ZipExternalFileAttrs.UnixAttrs | ZipExternalFileAttrs.OSXAttrs
"""不同主机系统外部属性对象的联合类型。"""


class ZipAlgorithms(enum.IntEnum):
    """ZIP 规范中定义的压缩算法编号（部分常见值）。

    编号 99 表示 WinZip AES 加密封装；真正的压缩算法记录在 AES 扩展字段中。
    """

    none = 0
    shrunk = 1
    reduced_with_compression_factor_1 = 2
    reduced_with_compression_factor_2 = 3
    reduced_with_compression_factor_3 = 4
    reduced_with_compression_factor_4 = 5
    imploded = 6
    # reserved = 7
    deflated = 8
    enhanced_deflated = 9
    pkware_dcl_imploded = 10
    bz2 = 12
    lzma = 14
    ibm_terse = 18
    ibm_lz77_z = 19
    zstd = 93
    ppmd_v1_rev1 = 98
    aes256 = 99


@dataclasses.dataclass(slots=True)
class EOCD:
    """传统 ZIP 的中央目录结束记录（End of Central Directory）。

    当启用 ZIP64 时，本结构中的关键字段可能被置为 ``0xFFFF`` 或
    ``0xFFFFFFFF``，此时应改用 :class:`Zip64EOCD`。

    :ivar disk_num: 当前分卷编号。
    :ivar cd_disk: 中央目录所在的分卷编号。
    :ivar disk_entries: 当前分卷包含的条目数量。
    :ivar total_entries: 压缩包包含的条目总数。
    :ivar cd_size: 中央目录大小（字节数）。
    :ivar cd_offset: 中央目录的起始偏移量。
    :ivar comment_length: ZIP 注释长度；注释紧跟在 EOCD 之后。
    """
    __STRUCT__ = struct.Struct("<HHHHIIH")
    # Struct Size: 34

    disk_num: int
    cd_disk: int
    disk_entries: int
    total_entries: int
    cd_size: int
    cd_offset: int
    comment_length: int

    @classmethod
    def from_buffer(cls, buffer: Buffer, offset=4):
        """从缓冲区解析 EOCD。

        :param buffer: 包含 EOCD 的缓冲区。
        :param offset: 固定字段的起始位置；默认跳过 4 字节签名。
        :return: :class:`EOCD` 实例。
        """
        return cls(
            *cls.__STRUCT__.unpack_from(buffer, offset)
        )


@dataclasses.dataclass(slots=True)
class Zip64EOCD:
    """ZIP64 扩展中的中央目录结束记录。

    启用 ZIP64 后，传统 EOCD 的关键字段会被置为哨兵值，真正的条目数量、
    中央目录大小和偏移量保存在本结构中。

    :ivar record_size: 本记录剩余部分的长度（不含该字段本身）。
    :ivar version_made_by: 创建者版本；高字节为主机系统，低字节为 ZIP 版本。
    :ivar extract_version: 解压所需的最低 ZIP 版本。
    :ivar disk_id: 当前分卷编号。
    :ivar cd_disk: 中央目录所在的分卷编号。
    :ivar disk_entries: 当前分卷上的条目数量。
    :ivar total_entries: 所有分卷的条目总数。
    :ivar cd_size: 中央目录大小（字节数）。
    :ivar cd_offset: 中央目录的起始偏移量。
    :ivar extra_data: ZIP64 EOCD 的扩展数据段，通常为空。
    """
    __STRUCT__ = struct.Struct("<QHHIIQQQQ")

    # 签名部分已忽略
    record_size: int
    version_made_by: int
    extract_version: int
    disk_id: int
    cd_disk: int
    disk_entries: int
    total_entries: int
    cd_size: int
    cd_offset: int

    extra_data: bytes

    header_size = 52
    """ZIP64 EOCD 固定部分的字节数（不含签名和扩展数据）。"""

    @property
    def host_os_made_by(self) -> int:
        """创建者使用的主机系统编号。

        :return: 高字节值，常见取值见 :class:`ZipHostOS`。
        """
        return (self.version_made_by >> 8) & 0xFF

    @property
    def zip_ver_made_by(self) -> tuple[int, int]:
        """创建者使用的 ZIP 规范版本。

        :return: ``(主版本, 次版本)``，例如 ``(4, 5)`` 表示 4.5。
        """
        zip_ver = (self.version_made_by & 0xFF)
        return zip_ver // 10, zip_ver % 10

    @property
    def extra_length(self):
        """扩展数据段的长度。

        由 :attr:`record_size` 减去固定部分长度（52 字节）得到。

        :return: 扩展数据字节数。
        """
        return self.record_size - 52

    @classmethod
    def from_buffer(cls, buffer, offset=4):
        """从缓冲区解析 ZIP64 EOCD。

        :param buffer: 包含 ZIP64 EOCD 的缓冲区。
        :param offset: 固定字段的起始位置；默认跳过 4 字节签名。
        :return: :class:`Zip64EOCD` 实例；``extra_data`` 初始为空，需要调用
            :meth:`fix_missing` 填充。
        """
        values = cls.__STRUCT__.unpack_from(buffer, offset)
        self = cls(*values, extra_data=b'')
        return self

    def fix_missing(self, data_after: Buffer, offset: int):
        """从缓冲区中补充扩展数据。

        :param data_after: 包含扩展数据的缓冲区。
        :param offset: 扩展数据在缓冲区中的起始位置。
        :raises NotEnoughDataError: 缓冲区剩余长度小于扩展数据长度。
        """
        buf = memoryview(data_after)

        if len(buf) - offset < self.extra_length:
            from .errors import NotEnoughDataError
            raise NotEnoughDataError(self.extra_data, len(buf) - offset)

        self.extra_data = bytes(buf[offset: offset + self.extra_length])


@dataclasses.dataclass(slots=True)
class CDEntry:
    """中央目录中的一个文件条目。

    ZIP 的中央目录由固定 46 字节头（含 4 字节签名）和三个变长字段组成。
    本类默认按“已跳过签名”的方式解析，因此字段偏移从签名之后开始。

    :ivar version_made_by: 创建者版本；高字节为主机系统，低字节为 ZIP 版本。
    :ivar extract_version: 解压所需的最低 ZIP 版本。
    :ivar flags: 通用目的标志位，可参考 :class:`ZipFlags`。
    :ivar algorithm: 压缩算法编号，可参考 :class:`ZipAlgorithms`。
    :ivar last_modified_time: MS-DOS 格式的修改时间。
    :ivar last_modified_date: MS-DOS 格式的修改日期。
    :ivar crc32: 文件内容的 CRC32 校验值（整数形式）。
    :ivar compress_size: 压缩后大小。
    :ivar original_size: 解压后大小。
    :ivar filename_len: 文件名长度。
    :ivar extra_len: 扩展字段长度。
    :ivar comment_len: 条目注释长度。
    :ivar disk_id: 条目所在的分卷编号。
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
    disk_id: int
    internal_file_attrs: int
    external_file_attrs: int
    local_header_offset: int

    filename: bytes
    raw_extra_fields: bytes
    comment: bytes

    _extra_fields: dict[int, bytes] | None = dataclasses.field(default=None, repr=False)

    @property
    def last_modified_datetime(self) -> datetime.datetime:
        """把 MS-DOS 日期/时间字段转换为 ``datetime``。

        :return: 无时区的朴素 ``datetime``。
        :raises BadZipError: 日期/时间字段不合法。
        """
        try:
            return msdos_datetime_to_datetime(self.last_modified_date, self.last_modified_time)
        except ValueError:
            from rtzip import BadZipError
            raise BadZipError("Bad MS-DOS format date/time.")

    @property
    def is_encrypted(self):
        """该条目是否使用了加密（传统加密或 WinZip AES）。

        :return: 是否加密。
        """
        return bool(self.flags & ZipFlags.encrypted)

    @property
    def is_strong_encryption(self):
        """是否设置了强加密标志位。

        :return: 是否启用强加密。
        """
        return bool(self.flags & ZipFlags.strong_encryption)

    @property
    def create_system(self) -> int:
        """创建者使用的主机系统编号。

        :return: 高字节值，参见 :class:`ZipHostOS`。
        """
        return (self.version_made_by >> 8) & 0xFF

    @property
    def create_zip_ver(self) -> tuple[int, int]:
        """创建者使用的 ZIP 规范版本。

        :return: ``(主版本, 次版本)``。
        """
        zip_ver = (self.version_made_by & 0xFF)
        return divmod(zip_ver, 10)

    @property
    def extract_version_tuple(self) -> tuple[int, int]:
        return divmod(self.extract_version, 10)

    @property
    def os_external_attrs(self) -> OSExternalAttrs:
        """解析外部文件属性。

        :return: 对应主机系统的属性对象。
        :raises ValueError: 主机系统编号不受支持。
        """
        return ZipExternalFileAttrs.parse(self.external_file_attrs, self.create_system)

    @property
    def is_folder(self):
        """该条目是否表示目录。

        首先基于外部文件属性判断，失败后回退到基于文件名末尾是否有 ``/`` 推断

        :return: 是否为目录。
        """
        try:
            return self.os_external_attrs.is_folder
        except ValueError:
            return self.filename.startswith(b'/')

    @property
    def is_zip64(self):
        """是否需要 ZIP64 扩展才能获得完整大小信息。

        :return: 是否包含 ZIP64 大小字段。
        """
        return (
                self.compress_size == 0xFFFFFFFF
                or self.original_size == 0xFFFFFFFF
                or self.local_header_offset == 0xFFFFFFFF
                or self.disk_id == 0xFFFF
        )

    @property
    def has_data_descriptor(self):
        """是否使用了数据描述符（Data Descriptor）。

        使用数据描述符时，本地文件头中的 CRC 和大小字段可能为 0，应以中央
        目录中的值为准。

        :return: 是否启用数据描述符。
        """
        return bool(self.flags & ZipFlags.data_descriptor)

    @property
    def extra_fields(self) -> dict[int, bytes]:
        """惰性解析的扩展字段字典。

        映射关系为 ``header_id -> raw_data``，首次访问时会解析并缓存。

        :return: 扩展字段字典。
        """
        if getattr(self, '_extra_fields', None) is None:
            self._extra_fields = parse_extra_fields(self.raw_extra_fields)

        # pyrefly: ignore[bad-return]
        return self._extra_fields

    @property
    def total_size(self):
        """中央目录条目占用的总字节数。

        包含 4 字节签名、42 字节固定头和变长的文件名/扩展字段/注释。

        :return: 条目总长度。
        """
        # Signature (4) + Header(42) + Filename + Extra Fields + Comment
        return 46 + self.filename_len + self.extra_len + self.comment_len

    @property
    def predicted_lfh_size(self):
        """根据中央目录字段预测本地文件头的大小（包含签名）。

        本地文件头的扩展字段可能与中央目录不同，因此该值只是预测值；需要
        精确偏移时应重新解析本地文件头。

        :return: 预测的本地文件头字节数。
        """
        return 30 + self.filename_len + self.extra_len  # Signature(4) + LocalFileHeader(26) + Filename + Extra Fields

    def fix_zip64(self):
        """从 ZIP64 扩展字段（ID ``0x0001``）补全被置为哨兵值的字段。

        按 ZIP 规范顺序读取解压后大小、压缩后大小、本地文件头偏移量和分卷
        编号；只有对应字段当前为哨兵值时才覆盖。

        :raises NotEnoughDataError: 扩展字段长度不足。
        """
        if zip64_data := self.extra_fields.get(1):
            z = memoryview(zip64_data)
            length = len(z)
            offset = 0

            def readint(n=8, /):
                """从 ZIP64 扩展字段中读取一个小端整数。"""
                nonlocal offset
                offset += n
                if offset > length:
                    from .errors import NotEnoughDataError
                    raise NotEnoughDataError(n, length - offset + n)

                return int.from_bytes(z[offset - n:offset], 'little')

            if self.original_size == 0xFFFFFFFF:
                self.original_size = readint()
            if self.compress_size == 0xFFFFFFFF:
                self.compress_size = readint()
            if self.local_header_offset == 0xFFFFFFFF:
                self.local_header_offset = readint()
            if self.disk_id == 0xFFFF:
                self.disk_id = readint(4)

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

        if buffer.nbytes >= self.total_size:
            self.fix_missing(buffer, offset + 42)

        return self

    @property
    def complete(self) -> bool:
        """文件名和扩展字段是否已经完整填充。

        该方法不检查注释字段。

        :return: 完整返回 ``True``。
        """
        return (
                self.filename_len == len(self.filename)
                and self.extra_len == len(self.raw_extra_fields)
        )

    def fix_missing(self, data_after: Buffer, offset: int):
        """从缓冲区填充变长的文件名、扩展字段和注释。

        :param data_after: 包含变长字段的缓冲区。
        :param offset: 文件名在缓冲区中的起始位置。
        :raises NotEnoughDataError: 缓冲区不足以容纳声明的变长字段。
        """
        buf = memoryview(data_after)
        filename_len, extra_len, comment_len = self.filename_len, self.extra_len, self.comment_len

        if buf.nbytes < filename_len + extra_len + comment_len:
            from .errors import NotEnoughDataError
            raise NotEnoughDataError(filename_len + extra_len + comment_len, buf.nbytes - offset)

        pos = offset
        self.filename = bytes(buf[pos:pos + filename_len])
        pos += filename_len

        self.raw_extra_fields = bytes(buf[pos:pos + extra_len])
        pos += extra_len

        self.comment = bytes(buf[pos:pos + comment_len])
        pos += comment_len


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

    @property
    def is_directory(self) -> bool:
        """该条目是否以 ``/`` 结尾，表示目录。"""
        return self.filename.endswith(b'/')

    @property
    def extra_fields(self) -> dict[int, bytes]:
        """惰性解析的扩展字段字典。

        映射关系为 ``header_id -> raw_data``，首次访问时解析并缓存。

        :return: 扩展字段字典。
        """
        if self._extra_fields is None:
            self._extra_fields = parse_extra_fields(self.raw_extra_fields)

        return self._extra_fields

    @property
    def last_modified_datetime(self) -> datetime.datetime:
        """文件的最后修改时间。

        :return: 无时区的朴素 ``datetime``。
        :raises BadZipError: 日期/时间字段不合法。
        """
        try:
            return msdos_datetime_to_datetime(self.last_modified_date, self.last_modified_time)
        except ValueError:
            from rtzip import BadZipError
            raise BadZipError("Bad MS-DOS format date/time.")

    @property
    def total_size(self) -> int:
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
        if zip64_data := self.extra_fields.get(0x0001):
            original_size, compressed_size = struct.unpack('<QQ', zip64_data)
            self.file_size = original_size
            self.compress_size = compressed_size

    def fix_data_descriptor(self, entry: CDEntry):
        """使用中央目录条目回填 CRC 和大小字段。

        这通常用于处理 data descriptor 场景：打包时本地文件头中的这些字段
        可能为 0，而中央目录中保存了最终值。

        :param entry: 对应的中央目录条目。
        """
        if self.flags | ZipFlags.data_descriptor:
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
        self = cls(*values, filename=b'', raw_extra_fields=b'')  # 先置 filename 等变长字段为空，再在后期填充

        if buf.nbytes - offset >= self.total_size:
            self.fix_missing(buffer, offset + 26)

        return self

    @property
    def complete(self) -> bool:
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
            from rtzip import NotEnoughDataError
            raise NotEnoughDataError(self.filename_len, buf.nbytes - offset)

        _ = self.filename_len
        self.filename = bytes(buf[pos:pos + _])
        pos += _

        _ = self.extra_len
        self.raw_extra_fields = bytes(buf[pos:pos + _])
        pos += _

        return self
