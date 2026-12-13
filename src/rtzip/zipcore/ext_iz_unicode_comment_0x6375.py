"""Info-ZIP Unicode Comment 扩展字段（0x6375）。

该字段与 Unicode Path（0x7075）对应，用于保存条目注释的 UTF-8 版本，
避免注释在跨代码页读取时出现乱码。字段布局为::

    Version(1) + ComCRC32(4, little) + UnicodeComment(n, UTF-8)

``ComCRC32`` 是中央目录中原始注释字段的 CRC32。只有校验值与当前注释
一致时，``UnicodeComment`` 才应被采用，否则应忽略整个扩展字段。
"""

import dataclasses
import zlib
from collections.abc import Buffer

from .errors import NotEnoughDataError, ZipError


class BadUnicodeCommentVersion(ZipError):
    """Unicode Comment 扩展字段使用了不支持的版本号。

    :ivar version: 扩展字段中读到的版本号。
    """

    def __init__(self, version: int):
        """保存无法处理的版本号。

        :param version: 扩展字段中读到的版本号。
        """
        self.version = version
        super().__init__(version)


class UnicodeCommentCRCMismatch(ZipError):
    """Unicode Comment 字段保存的 CRC32 与原始注释不匹配。

    :ivar expected: 扩展字段中记录的 ``ComCRC32``。
    :ivar actual: 根据原始注释重新计算的 CRC32。
    """

    def __init__(self, expected: int, actual: int):
        """保存期望值与实际计算值。

        :param expected: 扩展字段中记录的 ``ComCRC32``。
        :param actual: 根据原始注释重新计算的 CRC32。
        """
        self.expected = expected
        self.actual = actual
        super().__init__(expected, actual)


@dataclasses.dataclass(slots=True, frozen=True)
class UnicodeComment:
    """解析后的 Unicode Comment 扩展字段（版本 1）。

    :ivar version: 字段版本，当前固定为 1。
    :ivar comment_crc32: 原始注释字段的 CRC32（小端无符号整数）。
    :ivar unicode_comment: 注释的 UTF-8 字节串（未解码）。
    """

    # Version(1) + CommentCRC32(4, little) + UnicodeComment(n, UTF-8)
    version: int
    comment_crc32: int
    unicode_comment: bytes

    def get_unicode_comment(self) -> str:
        """把 ``UnicodeComment`` 解码为字符串。

        :return: UTF-8 解码后的注释。
        :raises UnicodeDecodeError: 扩展字段中的字节不是合法的 UTF-8。
        """
        return self.unicode_comment.decode('utf-8')

    def is_valid_for(self, comment: Buffer) -> bool:
        """检查该扩展字段是否适用于给定的原始注释。

        按规范，只有当扩展字段中的 ``ComCRC32`` 与原始注释的 CRC32
        相同时，``UnicodeComment`` 才可信。

        :param comment: 中央目录条目中的原始注释字节串。
        :return: CRC32 一致返回 ``True``。
        """
        return zlib.crc32(comment) == self.comment_crc32

    def resolve_comment(self, comment: bytes) -> bytes:
        """返回应该采用的原始注释。

        校验通过时返回 UTF-8 编码的 ``UnicodeComment``，否则回退到传入的
        原始注释。

        :param comment: 中央目录条目中的原始注释字节串。
        :return: 采用 Unicode 注释或原始注释的字节串。
        """
        return self.unicode_comment if self.is_valid_for(comment) else comment

    @classmethod
    def parse_from(cls, data: Buffer) -> 'UnicodeComment':
        """解析 Unicode Comment 扩展字段的数据部分。

        :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
        :return: :class:`UnicodeComment` 实例。
        :raises NotEnoughDataError: 数据不足 5 字节，无法容纳版本和 CRC。
        :raises BadUnicodeCommentVersion: 版本号不是当前支持的 1。
        """
        mem = memoryview(data).cast('B')
        if len(mem) < 5:
            raise NotEnoughDataError(5, len(mem))

        version = mem[0]
        if version != 1:
            raise BadUnicodeCommentVersion(version)

        # ComCRC32 是小端 4 字节，UnicodeComment 占据剩余全部字节。
        comment_crc32 = int.from_bytes(mem[1:5], 'little')
        unicode_comment = bytes(mem[5:])
        return cls(version, comment_crc32, unicode_comment)


def parse_unicode_comment_from(
        data: Buffer,
        comment: Buffer | None = None,
) -> UnicodeComment:
    """解析 Unicode Comment 扩展字段，并按需校验原始注释。

    传入 ``comment`` 时会额外检查 ``ComCRC32``，校验失败则抛出
    :class:`UnicodeCommentCRCMismatch`。不传入时只做结构解析，调用方可
    随后使用 :meth:`UnicodeComment.is_valid_for` 自行判断。

    :param data: 扩展字段中 ``header_id`` 和 ``data_size`` 之后的数据。
    :param comment: 可选的原始注释字节串，用于 CRC32 校验。
    :return: :class:`UnicodeComment` 实例。
    :raises NotEnoughDataError: 数据不足以容纳固定部分。
    :raises BadUnicodeCommentVersion: 版本号不是当前支持的 1。
    :raises UnicodeCommentCRCMismatch: 提供 ``comment`` 但 CRC32 不匹配。
    """
    field = UnicodeComment.parse_from(data)

    if comment is not None and not field.is_valid_for(comment):
        raise UnicodeCommentCRCMismatch(
            field.comment_crc32,
            zlib.crc32(comment),
        )

    return field


# 简写别名，便于调用方按字段名直接导入。
parse_unicode_comment = parse_unicode_comment_from
