import dataclasses
import datetime

from .structs import CDEntry, OSExternalAttrs
from .path_methods import normpath as _normpath


@dataclasses.dataclass(slots=True, kw_only=True, frozen=True)
class FileInfo:
    """面向用户的不可变文件元数据快照。

    由 :meth:`FileInfo.from_entry` 从 :class:`rtzip.CDEntry` 转换而来。
    文件名默认会被 :func:`rtzip.path_methods.normpath` 规范化，因此与
    ``infolist``/``infomapping`` 中的键一致。

    :ivar filename: 规范化后的文件名（``bytes``）。
    :ivar file_size: 解压后大小。
    :ivar compress_size: 压缩后大小。
    :ivar algorithm: 压缩算法编号。
    :ivar last_modified: 文件的最后修改日期，精确到 2s。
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
    :ivar raw_entry: 对应的原始中央目录条目。
    """

    filename: bytes
    file_size: int
    compress_size: int
    algorithm: int

    last_modified: datetime.datetime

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

    raw_entry: CDEntry

    @property
    def extra_fields(self):
        """惰性解析的扩展字段字典（``header_id -> raw_data``）。

        :return: 扩展字段字典；首次访问后会缓存在对象上。
        """
        return self.raw_entry.extra_fields

    @property
    def is_dir(self):
        """文件名是否以 ``/`` 结尾，表示目录条目。"""
        return self.filename.endswith(b'/')

    @property
    def os_external_attrs(self) -> OSExternalAttrs:
        return self.raw_entry.os_external_attrs

    @property
    def real_algorithm(self) -> int:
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
        filename = _normpath(
            e.filename, is_dir=e.is_folder
        ) if normpath else e.filename
        return cls(
            filename=filename,
            file_size=e.original_size,
            compress_size=e.compress_size,
            algorithm=e.algorithm,

            last_modified=e.last_modified_datetime,

            volume=e.disk_id,
            crc=e.crc32,

            internal_attrs=e.internal_file_attrs,
            external_attrs=e.external_file_attrs,

            original_extra=e.raw_extra_fields,

            create_system=e.create_system,
            create_version=e.create_zip_ver,
            extract_version=e.extract_version,

            header_offset=e.local_header_offset,

            flags=e.flags,

            raw_entry=e
        )
