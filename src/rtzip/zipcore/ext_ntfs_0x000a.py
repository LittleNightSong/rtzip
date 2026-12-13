"""NTFS 扩展字段（0x000a）。

该字段由 Windows NTFS 打包工具写入，用于保存比 MS-DOS 时间戳更高精度的
文件时间。字段开头是 4 字节保留区，之后是若干 ``(tag, size, data)``
子字段::

    Reserved(4)
    + Tag(2, little) + Size(2, little) + Data(Size)
    + ...

目前定义的子字段只有 0x0001（Mtime/Atime/Ctime），每个时间都是自
1601-01-01 UTC 起算的 100 纳秒数。
"""

import dataclasses
import datetime
from collections.abc import Buffer

from .errors import ZipError


class UndefinedNTFSExtra(ZipError):
    """NTFS 扩展字段中包含未定义的子字段标签。

    :ivar tag: 无法识别的子字段标签。
    """

    def __init__(self, tag: int):
        """保存无法识别的子字段标签。

        :param tag: 无法识别的子字段标签。
        """
        self.tag = tag
        super().__init__(f'NTFS extra tag {tag} is not defined')


# 1601-01-01 到 1970-01-01 之间的 100 纳秒数，用于把 NTFS 时间换算为
# Unix 时间戳。
time_delta_100ns = 116_444_736_000_000_000


@dataclasses.dataclass(slots=True, frozen=True)
class NTFSTime:
    """NTFS 子字段 0x0001 中的三个时间。

    :ivar mtime: 最后修改时间；未设置时为 ``None``。
    :ivar atime: 最后访问时间；未设置时为 ``None``。
    :ivar ctime: 创建时间；未设置时为 ``None``。
    """

    # 0x0001
    # Mtime, Atime, Ctime (8, 8, 8), from 1601-01-01 UTC, ( n/100ns )

    mtime: datetime.datetime | None
    atime: datetime.datetime | None
    ctime: datetime.datetime | None

    @classmethod
    def parse_from(cls, data: Buffer) -> 'NTFSTime':
        """解析 0x0001 子字段中的三个时间。

        :param data: 子字段数据，布局为 ``<QQQ``（小端 8 字节整数）。
        :return: :class:`NTFSTime` 实例。
        """
        mem = memoryview(data).cast('Q', (3,))
        mtime_100ns, atime_100ns, ctime_100ns = mem[0], mem[1], mem[2]

        def convert(value: int) -> datetime.datetime | None:
            """把 1601 纪元的 100 纳秒数转换为本地时区的朴素时间。

            值为 0 表示该时间未设置（常见于只写修改时间的打包工具）。
            """
            if value == 0:
                return None

            # 1 秒 = 10,000,000 个 100 纳秒。
            return datetime.datetime.fromtimestamp(
                (value - time_delta_100ns) / 10_000_000,
            )

        return cls(
            mtime=convert(mtime_100ns),
            atime=convert(atime_100ns),
            ctime=convert(ctime_100ns),
        )


def parse_ntfs_extra(data: Buffer) -> list[NTFSTime]:
    """解析 NTFS 扩展字段的数据部分。

    :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据，
        包含开头的 4 字节保留区。
    :return: 解析出的时间子字段列表。
    :raises UndefinedNTFSExtra: 遇到未定义的子字段标签。
    """
    # 前 4 字节是保留区，不参与子字段解析。
    mem = memoryview(data).cast('B')[4:]
    length = len(mem)
    pos = 0

    ls = []
    while pos < length:
        tag = int.from_bytes(mem[pos:pos + 2], byteorder='little')
        size = int.from_bytes(mem[pos + 2:pos + 4], byteorder='little')

        field = mem[pos + 4:pos + 4 + size]
        match tag:
            case 0x0001:
                ls.append(NTFSTime.parse_from(field))
            case _:
                raise UndefinedNTFSExtra(tag)

        # 每个子字段都是 4 字节头加变长数据。
        pos += 4 + size

    return ls
