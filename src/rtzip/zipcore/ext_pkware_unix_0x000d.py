"""PKWARE Unix 扩展字段（0x000d）。

PKZIP for Unix 2.50 引入该字段，用于保存 Unix 的访问时间、修改时间以及
文件所有者信息。字段只出现在本地文件头中，布局为::

    AcTime(4, little) + ModTime(4, little) + UID(2, little) + GID(2, little)
    + VariableData(n)

``AcTime`` 和 ``ModTime`` 是从 1970-01-01 00:00:00 UTC 起算的秒数，按
有符号 32 位整数保存；``UID`` 和 ``GID`` 是无符号 16 位整数。可变数据
部分用于保存符号链接/硬链接的目标文件名，或设备文件的主、次设备号。
"""

import dataclasses
import datetime
from collections.abc import Buffer

from .errors import NotEnoughDataError


@dataclasses.dataclass(slots=True, frozen=True)
class PKWareUnix:
    """解析后的 PKWARE Unix 扩展字段。

    :ivar atime: 最后访问时间，Unix 时间戳（秒）。
    :ivar mtime: 最后修改时间，Unix 时间戳（秒）。
    :ivar uid: 文件所有者的用户 ID。
    :ivar gid: 文件所有者的组 ID。
    :ivar data: 可变长度数据；链接条目中为链接目标，设备条目中为设备号。
    """

    # AcTime(4, little) + ModTime(4, little) + UID(2, little)
    # + GID(2, little) + VariableData(n)
    atime: int
    mtime: int
    uid: int
    gid: int
    data: bytes = b''

    def get_last_access(self) -> datetime.datetime:
        """把 ``AcTime`` 转换为本地时区的朴素 ``datetime``。

        :return: 最后访问时间。
        """
        return datetime.datetime.fromtimestamp(self.atime)

    def get_last_modified(self) -> datetime.datetime:
        """把 ``ModTime`` 转换为本地时区的朴素 ``datetime``。

        :return: 最后修改时间。
        """
        return datetime.datetime.fromtimestamp(self.mtime)

    @classmethod
    def parse_from(cls, data: Buffer) -> 'PKWareUnix':
        """解析 PKWARE Unix 扩展字段的数据部分。

        :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
        :return: :class:`PKWareUnix` 实例。
        :raises NotEnoughDataError: 数据不足 12 字节的固定部分。
        """
        mem = memoryview(data).cast('B')
        if len(mem) < 12:
            raise NotEnoughDataError(12, len(mem))

        # 时间字段是有符号 Unix 时间戳，UID/GID 是无符号 16 位整数。
        atime = int.from_bytes(mem[0:4], 'little', signed=True)
        mtime = int.from_bytes(mem[4:8], 'little', signed=True)
        uid = int.from_bytes(mem[8:10], 'little')
        gid = int.from_bytes(mem[10:12], 'little')

        # 剩余字节保存链接目标或设备号，原样保留供调用方解释。
        variable_data = bytes(mem[12:])
        return cls(atime, mtime, uid, gid, variable_data)


def parse_pkware_unix_from(data: Buffer) -> PKWareUnix:
    """解析 PKWARE Unix 扩展字段的数据部分。

    :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
    :return: :class:`PKWareUnix` 实例。
    :raises NotEnoughDataError: 数据不足 12 字节的固定部分。
    """
    return PKWareUnix.parse_from(data)


# 简写别名，便于调用方按字段名直接导入。
parse_pkware_unix = parse_pkware_unix_from
