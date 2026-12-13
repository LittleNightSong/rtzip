"""Info-ZIP 扩展时间戳字段（0x5455）。

该字段用 Unix 时间戳保存文件的修改、访问和创建时间。第一个字节是标志
位，后续时间戳按标志位顺序出现，每个占 4 字节小端有符号整数::

    Flags(1) + [Mtime(4)] + [Atime(4)] + [Ctime(4)]

标志位 bit 0/1/2 分别表示修改、访问、创建时间是否存在。由于某些
时间戳可以省略，解析时必须按标志位逐项读取，而不能假设三个时间总是
连续存在。
"""

import dataclasses
import datetime
import enum
from collections.abc import Buffer


class UTFlags(enum.IntFlag):
    """0x5455 扩展时间戳第一字节中的标志位枚举。"""

    has_modified_time = enum.auto()  # bit 0：存在修改时间
    has_access_time = enum.auto()  # bit 1：存在访问时间
    has_creation_time = enum.auto()  # bit 2：存在创建时间


@dataclasses.dataclass(slots=True, frozen=True)
class UnixTimestamp:
    """解析后的扩展时间戳字段。

    :ivar flags: 原始标志位字节。
    :ivar last_modified: 最后修改时间（Unix 时间戳）；不存在时为 ``None``。
    :ivar last_access: 最后访问时间（Unix 时间戳）；不存在时为 ``None``。
    :ivar creation_time: 创建时间（Unix 时间戳）；不存在时为 ``None``。
    """

    # Flags(1) + [Mtime(4)] + [Atime(4)] + [Ctime(4)]，均为小端有符号整数
    flags: int  # 0-0 byte
    # variant fields
    last_modified: int | None = None
    last_access: int | None = None
    creation_time: int | None = None

    def get_last_modified(self) -> datetime.datetime | None:
        """把修改时间时间戳转换为本地时区的朴素 ``datetime``。

        :return: 修改时间；字段不存在时返回 ``None``。
        """
        return datetime.datetime.fromtimestamp(
            self.last_modified,
        ) if self.last_modified else None

    def get_last_access(self) -> datetime.datetime | None:
        """把访问时间时间戳转换为本地时区的朴素 ``datetime``。

        :return: 访问时间；字段不存在时返回 ``None``。
        """
        return datetime.datetime.fromtimestamp(
            self.last_access,
        ) if self.last_access else None

    def get_creation_time(self) -> datetime.datetime | None:
        """把创建时间时间戳转换为本地时区的朴素 ``datetime``。

        :return: 创建时间；字段不存在时返回 ``None``。
        """
        return datetime.datetime.fromtimestamp(
            self.creation_time,
        ) if self.creation_time else None

    @classmethod
    def parse_from(cls, data: Buffer) -> 'UnixTimestamp':
        """解析扩展时间戳字段的数据部分。

        时间戳按标志位顺序读取，缺失的项会保持为 ``None``。

        :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
        :return: :class:`UnixTimestamp` 实例。
        """
        mem = memoryview(data).cast('B')
        flag = mem[0]

        # 指针从标志位之后开始，每成功读取一个时间戳就前移 4 字节。
        p = 1

        lm, la, ct = None, None, None

        if flag & UTFlags.has_modified_time:
            lm = int.from_bytes(
                mem[p:p + 4], byteorder='little', signed=True,
            )
            p += 4

        if flag & UTFlags.has_access_time:
            la = int.from_bytes(
                mem[p:p + 4], byteorder='little', signed=True,
            )
            p += 4

        if flag & UTFlags.has_creation_time:
            ct = int.from_bytes(
                mem[p:p + 4], byteorder='little', signed=True,
            )

        return cls(flag, lm, la, ct)
