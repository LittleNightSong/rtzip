"""Info-ZIP Unicode Path 扩展字段（0x7075）。

ZIP 的文件名字段是一串字节，早期打包工具通常按本地代码页写入，跨系统
读取时可能无法还原正确的 Unicode 文件名。Unicode Path 字段在原始文件名
之外额外保存一份 UTF-8 编码的文件名，其布局为::

    Version(1) + NameCRC32(4, little) + UnicodeName(n, UTF-8)

``NameCRC32`` 是原始文件名字段的 CRC32 校验值。只有校验值与当前文件名
一致时，``UnicodeName`` 才应被采用；否则应忽略整个扩展字段（例如打包
工具改写文件名后没有同步更新该字段）。
"""

import dataclasses
import zlib
from collections.abc import Buffer

from .errors import NotEnoughDataError, ZipError


class BadUnicodePathVersion(ZipError):
    """Unicode Path 扩展字段使用了不支持的版本号。

    :ivar version: 扩展字段中读到的版本号。
    """

    def __init__(self, version: int):
        """保存无法处理的版本号。

        :param version: 扩展字段中读到的版本号。
        """
        self.version = version
        super().__init__(version)


class UnicodePathCRCMismatch(ZipError):
    """Unicode Path 字段保存的 CRC32 与原始文件名不匹配。

    :ivar expected: 扩展字段中记录的 ``NameCRC32``。
    :ivar actual: 根据原始文件名重新计算的 CRC32。
    """

    def __init__(self, expected: int, actual: int):
        """保存期望值与实际计算值。

        :param expected: 扩展字段中记录的 ``NameCRC32``。
        :param actual: 根据原始文件名重新计算的 CRC32。
        """
        self.expected = expected
        self.actual = actual
        super().__init__(expected, actual)


@dataclasses.dataclass(slots=True, frozen=True)
class UnicodePath:
    """解析后的 Unicode Path 扩展字段（版本 1）。

    :ivar version: 字段版本，当前固定为 1。
    :ivar name_crc32: 原始文件名字段的 CRC32（小端无符号整数）。
    :ivar unicode_name: 原始文件名的 UTF-8 字节串（未解码）。
    """

    # Version(1) + NameCRC32(4, little) + UnicodeName(n, UTF-8)
    version: int
    name_crc32: int
    unicode_name: bytes

    def get_unicode_name(self) -> str:
        """把 ``UnicodeName`` 解码为字符串。

        :return: UTF-8 解码后的文件名。
        :raises UnicodeDecodeError: 扩展字段中的字节不是合法的 UTF-8。
        """
        return self.unicode_name.decode('utf-8')

    def is_valid_for(self, filename: Buffer) -> bool:
        """检查该扩展字段是否适用于给定的原始文件名。

        按规范，只有当扩展字段中的 ``NameCRC32`` 与原始文件名的 CRC32
        相同时，``UnicodeName`` 才可信。

        :param filename: ZIP 头中的原始文件名字节串。
        :return: CRC32 一致返回 ``True``。
        """
        return zlib.crc32(filename) == self.name_crc32

    def resolve_filename(self, filename: bytes) -> bytes:
        """返回应该采用的原始文件名。

        校验通过时返回 UTF-8 编码的 ``UnicodeName``，否则回退到传入的
        原始文件名。

        :param filename: ZIP 头中的原始文件名字节串。
        :return: 采用 Unicode 名称或原始名称的字节串。
        """
        return self.unicode_name if self.is_valid_for(filename) else filename

    @classmethod
    def parse_from(cls, data: Buffer) -> 'UnicodePath':
        """解析 Unicode Path 扩展字段的数据部分。

        :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
        :return: :class:`UnicodePath` 实例。
        :raises NotEnoughDataError: 数据不足 5 字节，无法容纳版本和 CRC。
        :raises BadUnicodePathVersion: 版本号不是当前支持的 1。
        """
        mem = memoryview(data).cast('B')
        if len(mem) < 5:
            raise NotEnoughDataError(5, len(mem))

        version = mem[0]
        if version != 1:
            raise BadUnicodePathVersion(version)

        # NameCRC32 是小端 4 字节，UnicodeName 占据剩余全部字节。
        name_crc32 = int.from_bytes(mem[1:5], 'little')
        unicode_name = bytes(mem[5:])
        return cls(version, name_crc32, unicode_name)


def parse_unicode_path_from(
        data: Buffer,
        filename: Buffer | None = None,
) -> UnicodePath:
    """解析 Unicode Path 扩展字段，并按需校验原始文件名。

    传入 ``filename`` 时会额外检查 ``NameCRC32``，校验失败则抛出
    :class:`UnicodePathCRCMismatch`。不传入时只做结构解析，调用方可随后
    使用 :meth:`UnicodePath.is_valid_for` 自行判断。

    :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
    :param filename: 可选的原始文件名字节串，用于 CRC32 校验。
    :return: :class:`UnicodePath` 实例。
    :raises NotEnoughDataError: 数据不足以容纳固定部分。
    :raises BadUnicodePathVersion: 版本号不是当前支持的 1。
    :raises UnicodePathCRCMismatch: 提供 ``filename`` 但 CRC32 不匹配。
    """
    field = UnicodePath.parse_from(data)

    if filename is not None and not field.is_valid_for(filename):
        raise UnicodePathCRCMismatch(
            field.name_crc32,
            zlib.crc32(filename),
        )

    return field


# 简写别名，便于调用方按字段名直接导入。
parse_unicode_path = parse_unicode_path_from
