import dataclasses
import struct
from collections.abc import Buffer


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

        :return: 高字节值，常见取值见 :class:`rtzip.zipcore.const.ZipHostOS`。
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
            raise NotEnoughDataError(self.extra_length, len(buf) - offset)

        self.extra_data = bytes(buf[offset: offset + self.extra_length])
