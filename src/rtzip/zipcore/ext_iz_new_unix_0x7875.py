"""Info-ZIP 新版 Unix 扩展字段（0x7875）。

该字段用于保存 Unix 文件所有者的 UID 和 GID。版本 1 的布局为::

    Version(1)
    + UIDSize(1) + UID(n, little)
    + GIDSize(1) + GID(m, little)

UID/GID 的长度由各自的长度字节决定，因此不能假设它们固定为 4 字节。
"""

import dataclasses
from collections.abc import Buffer

from .errors import NotEnoughDataError, ZipError


class BadNewUnixVersion(ZipError):
    """新版 Unix 扩展字段使用了不支持的版本号。

    :ivar version: 扩展字段中读到的版本号。
    """

    def __init__(self, version: int):
        """保存无法处理的版本号。

        :param version: 扩展字段中读到的版本号。
        """
        self.version = version
        super().__init__(version)


@dataclasses.dataclass(slots=True, frozen=True)
class NewUnix_v1:
    """新版 Unix 扩展字段版本 1 的内容。

    :ivar uid: 文件所有者的用户 ID。
    :ivar gid: 文件所有者的组 ID。
    """

    # UIDSize(1) + UID(n, little) + GIDSize(1) + GID(m, little)
    uid: int
    gid: int

    @classmethod
    def parse_from(cls, data: Buffer) -> 'NewUnix_v1':
        """解析版本 1 的字段内容（不含版本号本身）。

        :param data: 版本号之后的字段数据。
        :return: :class:`NewUnix_v1` 实例。
        :raises NotEnoughDataError: 数据不足以容纳长度字节或对应的 ID。
        """
        mem = memoryview(data).cast('B')
        length = len(mem)

        # UID 前有一个长度字节，长度可以为 0（此时 UID 视为 0）。
        if length < 1:
            raise NotEnoughDataError(1, length)

        pos = 0
        uid_size = mem[pos]
        pos += 1
        if length < pos + uid_size:
            raise NotEnoughDataError(pos + uid_size, length)

        uid = int.from_bytes(mem[pos:pos + uid_size], 'little')
        pos += uid_size

        # GID 与 UID 采用相同的“长度字节 + 小端整数”编码。
        if length < pos + 1:
            raise NotEnoughDataError(pos + 1, length)

        gid_size = mem[pos]
        pos += 1
        if length < pos + gid_size:
            raise NotEnoughDataError(pos + gid_size, length)

        gid = int.from_bytes(mem[pos:pos + gid_size], 'little')

        return cls(uid, gid)


def parse_new_unix_from(data: Buffer) -> NewUnix_v1:
    """解析新版 Unix 扩展字段，并按版本分派。

    :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
    :return: 对应版本的字段对象；目前只支持版本 1。
    :raises NotEnoughDataError: 数据为空，无法读取版本号。
    :raises BadNewUnixVersion: 版本号不是当前支持的 1。
    """
    mem = memoryview(data).cast('B')
    if len(mem) < 1:
        raise NotEnoughDataError(1, len(mem))

    version = mem[0]
    if version != 1:
        raise BadNewUnixVersion(version)

    return NewUnix_v1.parse_from(mem[1:])
