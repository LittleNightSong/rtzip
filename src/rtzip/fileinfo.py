import dataclasses
import datetime

from rtzip.zipcore import CDEntry
from rtzip.zipcore.const import ZipFlags
from rtzip.zipcore.errors import ZipError
from rtzip.zipcore.ext_external_attr import OSExternalAttrs
from rtzip.zipcore.ext_iz_new_unix_0x7875 import parse_new_unix_from
from rtzip.zipcore.ext_iz_unicode_comment_0x6375 import UnicodeComment
from rtzip.zipcore.ext_ntfs_0x000a import NTFSTime, parse_ntfs_extra
from rtzip.zipcore.ext_timestamp_0x5455 import UnixTimestamp
from rtzip.zipcore.methods import DEFAULT_FILENAME_ENCODING
from .path_methods import normpath as _normpath


def _load_ntfs_time(extra_fields) -> NTFSTime | None:
    """从 NTFS 扩展字段（``0x000a``）读取时间。

    字段缺失或内容不合法时返回 ``None``，让调用方继续尝试其它时间来源。

    :param extra_fields: 已解析的扩展字段字典。
    :return: 第一个 ``0x0001`` 子字段中的时间；不可用时为 ``None``。
    """
    data = extra_fields.get(0x000A)
    if data is None:
        return None

    try:
        times = parse_ntfs_extra(data)
    except (ZipError, ValueError, IndexError):
        return None

    return times[0] if times else None


def _load_unix_timestamp(extra_fields) -> UnixTimestamp | None:
    """从 Info-ZIP 扩展时间戳字段（``0x5455``）读取时间。

    :param extra_fields: 已解析的扩展字段字典。
    :return: 解析结果；字段缺失或内容不合法时为 ``None``。
    """
    data = extra_fields.get(0x5455)
    if data is None:
        return None

    try:
        return UnixTimestamp.parse_from(data)
    except (ZipError, ValueError, IndexError):
        return None


def _resolve_times(
        entry: CDEntry,
        extra_fields,
) -> tuple[datetime.datetime, datetime.datetime | None, datetime.datetime | None]:
    """按 NTFS -> UT -> DOS 的顺序确定条目的时间。

    修改时间一定会返回：前两种扩展字段都不可用时回退到中央目录中的
    MS-DOS 时间。访问时间和创建时间没有 DOS 来源，缺失时为 ``None``。

    :param entry: 中央目录条目。
    :param extra_fields: 已解析的扩展字段字典。
    :return: ``(最后修改时间, 最后访问时间, 创建时间)``。
    """
    ntfs = _load_ntfs_time(extra_fields)
    ut = _load_unix_timestamp(extra_fields)

    last_modified = ntfs.mtime if ntfs is not None else None
    last_accessed = ntfs.atime if ntfs is not None else None
    creation_time = ntfs.ctime if ntfs is not None else None

    if ut is not None:
        if last_modified is None:
            last_modified = ut.get_last_modified()
        if last_accessed is None:
            last_accessed = ut.get_last_access()
        if creation_time is None:
            creation_time = ut.get_creation_time()

    if last_modified is None:
        # DOS 时间是无损回退：解析失败时让 BadZipError 继续向上传播。
        last_modified = entry.get_last_modified()

    return last_modified, last_accessed, creation_time


def _decode_comment_bytes(raw: bytes, flags: int) -> str:
    """按 EFS 标志位解码原始注释。

    :param raw: 原始注释字节串。
    :param flags: 条目的通用目的标志位。
    :return: 解码后的注释。
    """
    if flags & ZipFlags.language:
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            pass

    return raw.decode(DEFAULT_FILENAME_ENCODING)


def _resolve_comment(entry: CDEntry, extra_fields) -> str:
    """解码条目注释，优先使用 Unicode Comment 扩展字段（``0x6375``）。

    与文件名一致，注释也遵循通用目的标志位 bit 11（EFS）：置位时按 UTF-8
    解码，否则回退到 CP437。

    :param entry: 中央目录条目。
    :param extra_fields: 已解析的扩展字段字典。
    :return: 解码后的注释；没有注释时为空字符串。
    """
    raw = entry.comment
    data = extra_fields.get(0x6375)
    if data is not None:
        try:
            field = UnicodeComment.parse_from(data)
        except (ZipError, ValueError, IndexError):
            field = None

        if field is not None and field.is_valid_for(raw):
            try:
                return field.get_unicode_comment()
            except UnicodeDecodeError:
                pass

    return _decode_comment_bytes(raw, entry.flags)


def _resolve_owner(extra_fields) -> tuple[int | None, int | None]:
    """从新版 Unix 扩展字段（``0x7875``）读取 UID/GID。

    :param extra_fields: 已解析的扩展字段字典。
    :return: ``(uid, gid)``；字段缺失或不可用时均为 ``None``。
    """
    data = extra_fields.get(0x7875)
    if data is None:
        return None, None

    try:
        owner = parse_new_unix_from(data)
    except (ZipError, ValueError, IndexError):
        return None, None

    return owner.uid, owner.gid


@dataclasses.dataclass(slots=True, kw_only=True, frozen=True)
class FileInfo:
    """面向用户的不可变文件元数据快照。

    由 :meth:`FileInfo.from_entry` 从 :class:`rtzip.CDEntry` 转换而来。
    文件名默认会被 :func:`rtzip.path_methods.normpath` 规范化，因此与
    ``infolist``/``infomapping`` 中的键一致。

    时间字段优先使用精度更高的扩展字段：修改时间依次尝试 NTFS
    （``0x000a``）、Info-ZIP 时间戳（``0x5455``）和 MS-DOS 时间；访问时间
    与创建时间没有 DOS 来源，缺失时为 ``None``。

    :ivar filename: 规范化、解码后的文件名。
    :ivar file_size: 解压后大小。
    :ivar compress_size: 压缩后大小。
    :ivar algorithm: 压缩算法编号。
    :ivar last_modified: 文件的最后修改时间。
    :ivar last_accessed: 文件的最后访问时间；不可用时为 ``None``。
    :ivar creation_time: 文件的创建时间；不可用时为 ``None``。
    :ivar volume: 条目所在的分卷编号（字段名保留历史拼写）。
    :ivar crc: CRC32 校验值。
    :ivar internal_attrs: 内部文件属性。
    :ivar external_attrs: 外部文件属性。
    :ivar original_extra: 原始扩展字段。
    :ivar create_system: 创建者操作系统。
    :ivar create_version: 创建者使用的 ZIP 版本。
    :ivar extract_version: 解压所需的最低 ZIP 版本。
    :ivar header_offset: 本地文件头偏移量。
    :ivar flags: 通用目的标志位。
    :ivar comment: 解码后的条目注释；没有注释时为空字符串。
    :ivar uid: Unix 文件所有者的用户 ID；不可用时为 ``None``。
    :ivar gid: Unix 文件所有者的组 ID；不可用时为 ``None``。
    :ivar origin_entry: 对应的原始中央目录条目。
    """

    filename: str
    file_size: int
    compress_size: int
    algorithm: int

    last_modified: datetime.datetime
    last_accessed: datetime.datetime | None
    creation_time: datetime.datetime | None

    volume: int
    crc: int

    internal_attrs: int
    external_attrs: int
    original_extra: bytes

    create_system: int
    create_version: tuple[int, int]
    extract_version: int

    header_offset: int

    flags: int

    comment: str
    uid: int | None
    gid: int | None

    origin_entry: CDEntry

    @property
    def extra_fields(self):
        """惰性解析的扩展字段字典（``header_id -> raw_data``）。

        :return: 扩展字段字典；首次访问后会缓存在对象上。
        """
        return self.origin_entry.get_extra_fields()

    def parse_external_attrs(self) -> OSExternalAttrs:
        """按创建者主机系统解析外部文件属性。

        :return: MS-DOS、Unix 或 macOS 属性对象。
        """
        return self.origin_entry.get_external_attrs()

    @property
    def is_dir(self) -> bool:
        """是否为目录条目。

        以规范化后的文件名是否以 ``/`` 结尾判断。

        :return: 目录条目返回 ``True``。
        """
        return self.filename.endswith('/')

    @property
    def real_algorithm(self) -> int:
        """实际压缩算法编号。

        WinZip AES 条目（编号 99）的真实算法记录在 ``0x9901`` 扩展字段中。

        :return: 解压时实际使用的算法编号。
        """
        if self.algorithm == 99:
            aes_extra = self.extra_fields[0x9901]
            real_algorithm = int.from_bytes(aes_extra[5:6])
            return real_algorithm
        return self.algorithm

    @classmethod
    def from_entry(
            cls,
            e: CDEntry, *,
            normpath: bool = True
    ) -> 'FileInfo':
        """从中央目录条目创建 :class:`FileInfo`。

        :param e: 原始中央目录条目。
        :param normpath: 是否规范化文件名；目录条目会自动补末尾 ``/``。
        :return: 新的 :class:`FileInfo` 实例。
        """
        extra_fields = e.get_extra_fields()
        filename = e.get_filename()

        if normpath:
            filename = _normpath(filename, is_dir=e.is_folder())

        last_modified, last_accessed, creation_time = _resolve_times(e, extra_fields)
        uid, gid = _resolve_owner(extra_fields)

        return cls(
            filename=filename,
            file_size=e.original_size,
            compress_size=e.compress_size,
            algorithm=e.algorithm,

            last_modified=last_modified,
            last_accessed=last_accessed,
            creation_time=creation_time,

            volume=e.volumn,
            crc=e.crc32,

            internal_attrs=e.internal_file_attrs,
            external_attrs=e.external_file_attrs,

            original_extra=e.raw_extra_fields,

            create_system=e.get_create_system(),
            create_version=e.get_create_zip_ver(),
            extract_version=e.extract_version,

            header_offset=e.local_header_offset,

            flags=e.flags,

            comment=_resolve_comment(e, extra_fields),
            uid=uid,
            gid=gid,

            origin_entry=e
        )
