"""高层远程 ZIP 访问接口。

:class:`RemoteZip` 在 :class:`rtzip.LowLevelRemoteZip` 之上提供以规范化路径
为入口的异步 API：初始化时一次性读取 EOCD 和中央目录，之后可以同步查询
元数据，异步读取指定条目的内容。文件内容不会被缓存。
"""

import dataclasses
import datetime
from fnmatch import fnmatch
from typing import Callable, Generator

from . import structs as _structs
from .algorithm_register import is_algorithm_handler_available, get_algorithm_handler
from .context import Context
from .errors import UnsupportedAlgorithmError, BadZipError
from .lowlevel_remotezip import LowLevelRemoteZip
from .path_methods import normpath
from .path_methods import normpath as _normpath
from .protocols import DataSource, BinaryStream
from .structs import CDEntry, LocalFileHeader


async def _yield_single(v):
    """把单个值包装成只产生一个元素的异步生成器。

    :param v: 需要产出的值。
    :return: 异步生成器。
    """
    yield v


def check_header_and_entry(header: LocalFileHeader, entry: CDEntry, /):
    """交叉校验本地文件头与中央目录条目。

    比较文件名、压缩后大小、解压后大小、CRC32 和压缩算法；任一不一致都会
    抛出异常。该检查不比较加密标志、时间戳或扩展字段。

    :param header: 已解析的本地文件头。
    :param entry: 中央目录条目。
    :raises BadZipError: 关键字段不一致。
    """
    # 重点比对：文件名、各种大小、校验值

    cond = (
            header.filename == entry.filename
            and header.compress_size == entry.compress_size
            and header.file_size == entry.original_size
            and header.crc32 == entry.crc32
            and header.algorithm == entry.algorithm
    )

    if not cond:
        raise BadZipError('Validating local file header with central directory entry failed.')


def match_handler_for(entry: CDEntry, header: LocalFileHeader, ctx: Context):
    """为指定条目构造“原始数据流 -> 解压数据流”的处理函数。

    处理顺序为：先按需做 ZipCrypto 解密，再调用条目压缩算法对应的处理器。
    WinZip AES 条目的算法编号为 99，其注册处理器会自行完成 AES 解密并继续
    调用内部压缩算法。

    :param entry: 中央目录条目。
    :param header: 本地文件头。
    :param ctx: 当前上下文，需包含解密密码（如适用）。
    :return: 接收异步字节流并返回异步生成器的可调用对象。
    :raises UnsupportedAlgorithmError: 压缩算法没有注册处理器。
    """

    def handler(stream: BinaryStream):
        """把处理器应用到给定数据流。

        :param stream: 原始（可能已加密）的字节流。
        :return: 解压后的字节流。
        """
        if entry.is_encrypted and entry.algorithm != 99:
            # Zip Crypto
            from .zipcrypto_support import zipcrypto_wrapper
            wrapper = zipcrypto_wrapper(stream, header.crc32, ctx.pwd)
            return get_algorithm_handler(entry.algorithm)(wrapper, entry, header, ctx)

        else:
            wrapper = get_algorithm_handler(entry.algorithm)
            # print(wrapper)
            return wrapper(stream, entry, header, ctx)

    return handler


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
    :ivar _parsed_extra: 惰性解析后的扩展字段缓存。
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
    def os_external_attrs(self) -> _structs.OSExternalAttrs:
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


class RemoteZip:
    """远程 ZIP 文件的高层异步访问器。

    典型的生命周期：

    1. 构造实例（不会自动读取数据源）；
    2. 调用 :meth:`init`，或使用 :meth:`open` / ``async with`` 自动初始化；
    3. 使用同步方法查询元数据，使用异步方法读取内容；
    4. 调用 :meth:`close_source` 或退出 ``async with`` 关闭数据源。

    初始化后 EOCD、中央目录以及派生的文件名映射会被缓存；**文件内容不会
    被缓存**，每次 :meth:`read`/``stream`` 都会重新向数据源请求数据。

    条目路径统一经过 :func:`rtzip.path_methods.normpath` 规范化：合并连续
    斜杠并去掉开头的斜杠，但不解析 ``.``/``..``。
    """
    __slots__ = (
        'context', '_low', '_namelist', '_mapping',
        '_entries', '_raw_cd', '_raw_eocd'
    )

    structs = _structs
    """暴露 :mod:`rtzip.structs` 模块，便于访问结构类型和枚举。"""

    def __init__(
            self,
            source: DataSource,
            context: Context | None = None,
            lowlevel: LowLevelRemoteZip | None = None,
    ):
        """创建访问器，但不会读取任何数据。

        :param source: 数据源；若同时传入 ``lowlevel``，则使用后者的数据源。
        :param context: 默认上下文；未提供时创建空的 :class:`Context`。
        :param lowlevel: 可注入的底层访问器，主要用于测试或复用已有连接。
        """
        self._low = lowlevel or LowLevelRemoteZip(source)
        self.context: Context = context or Context()

        self._namelist: list[bytes] | None = None
        self._mapping: dict[bytes, FileInfo] | None = None
        self._entries: list[FileInfo] | None = None
        self._raw_cd: list[CDEntry] | None = None
        self._raw_eocd: _structs.EOCD | _structs.Zip64EOCD | None = None

    @property
    def eocd(self) -> _structs.EOCD | _structs.Zip64EOCD:
        """已读取的 EOCD 或 ZIP64 EOCD。

        :raises ValueError: 尚未调用 :meth:`init`。
        """
        if self._raw_eocd is None:
            raise ValueError("EOCD not fetched yet; call `init()` first.")

        return self._raw_eocd

    @property
    def lowlevel(self):
        """底层的 :class:`rtzip.LowLevelRemoteZip` 实例。"""
        return self._low

    @property
    def source(self) -> DataSource:
        """当前使用的数据源。"""
        return self._low.source

    @property
    def infolist(self) -> list[FileInfo]:
        """所有文件的 :class:`FileInfo` 列表（顺序与中央目录一致）。

        :raises ValueError: 尚未调用 :meth:`init`。
        """
        if self._entries is None:
            if self._raw_cd is None:
                raise ValueError("Central directory not fetched yet; call `init()` first.")

            self._entries = [
                FileInfo.from_entry(e)
                for e in self._raw_cd
            ]

        return self._entries  # type: ignore

    @property
    def namelist(self) -> list[bytes]:
        """所有文件的规范化文件名列表。

        :return: 文件名列表，顺序与中央目录一致。
        """
        if self._namelist is None:
            self._namelist = [i.filename for i in self.infolist]

        return self._namelist  # type: ignore

    @property
    def infomapping(self) -> dict[bytes, FileInfo]:
        """规范化文件名到 :class:`FileInfo` 的映射。

        如果 ZIP 中存在规范化后同名的条目，后出现的条目会覆盖先出现的。

        :return: 文件名映射。
        """
        if self._mapping is None:
            self._mapping = {
                i.filename: i
                for i in self.infolist
            }

        return self._mapping  # type:ignore

    @property
    def total_files(self):
        """中央目录中的条目总数。"""
        return len(self.infolist)

    def compute_total_size(self):
        """计算所有条目解压后大小之和。

        :return: 解压后总字节数。
        :raises ValueError: 尚未调用 :meth:`init`。
        """
        if self._raw_cd is None:
            raise ValueError("Central directory is not fetched. Please call `init()` first")

        return sum(
            i.file_size for i in self.infolist
        )

    async def init(self) -> None:
        """读取 EOCD 和中央目录，并初始化数据源。

        该方法会重新扫描并覆盖已有的元数据缓存，通常只需调用一次。

        :return: ``None``。
        """
        ctx = self.context
        self._raw_eocd = eocd = await self._low.scan_eocd(
            initial_chunk_size=ctx.eocd_scan_initial_chunk_size,
            max_retry=ctx.eocd_scan_max_retry,
            retry_factor=ctx.eocd_scan_retry_factor,
        )
        self._raw_cd = await self._low.list_central_directory_in(
            eocd.cd_offset, eocd.cd_size
        )
        await self.setup_source()

    async def close_source(self):
        """关闭底层数据源。"""
        await self.source.close()

    async def setup_source(self):
        """初始化底层数据源。"""
        await self.source.setup()

    async def __aenter__(self):
        """进入异步上下文时自动调用 :meth:`init`。"""
        await self.init()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        """退出异步上下文时关闭数据源。

        :param exc_type: 异常类型（若有）。
        :param exc: 异常实例（若有）。
        :param tb: 异常回溯（若有）。
        """
        await self.close_source()

    @classmethod
    async def open(cls, src: DataSource, ctx: Context | None = None) -> 'RemoteZip':
        """创建并初始化一个 :class:`RemoteZip`。

        等价于 ``rz = RemoteZip(src, ctx); await rz.init(); return rz``。

        :param src: 数据源。
        :param ctx: 上下文信息。
        :return: 已完成初始化的实例。
        """
        self = cls(src, ctx)
        await self.init()
        return self

    async def stream(self, filename: bytes, context: Context | None = None) -> BinaryStream:
        """流式读取并解压一个文件。

        不会把完整文件加载进内存；每个分块由数据源和解压器决定大小。
        不自动校验 CRC

        :param filename: 压缩包内的文件名（会自动规范化）。
        :param context: 本次读取的上下文；会覆盖实例级上下文中的显式设置。
        :return: 产生解压后数据块的异步生成器。
        """

        ctx = (self.context | context) if context else self.context
        info = self.info(filename)
        entry = info.raw_entry
        header, data_after = await self._low.parse_header_at(info.header_offset)
        header.fix_data_descriptor(entry)

        if ctx.read_validate_header_and_entry:
            check_header_and_entry(header, entry)

        if len(data_after) >= header.compress_size:
            raw_stream = _yield_single(data_after[:header.compress_size])

        else:
            start, length = info.header_offset + header.total_size, header.compress_size
            raw_stream = self._low.source.read_range_stream(start, length)

        if max_size := ctx.read_size_max:
            from .safety_wrappers import guard_max_size
            raw_stream = guard_max_size(raw_stream, max_size)

        elif max_overflow := ctx.read_size_max_overflow:
            from .safety_wrappers import guard_overflow_size
            raw_stream = guard_overflow_size(raw_stream, header.compress_size, max_overflow)

        elif max_overflow_percent := ctx.read_size_max_overflow_percent:
            from .safety_wrappers import guard_overflow_size_percent
            raw_stream = guard_overflow_size_percent(raw_stream, header.compress_size, max_overflow_percent)

        handler = match_handler_for(entry, header, ctx)

        async for i in handler(raw_stream):
            yield i

    async def read(self, filename: bytes, context: Context | None = None) -> bytearray | memoryview | bytes:
        """把文件完整读取并解压到内存。

        不自动校验 CRC

        :param filename: 压缩包内的文件名（会自动规范化）。
        :param context: 本次读取的上下文；会覆盖实例级上下文中的显式设置。
        :return: 文件内容；实际类型为 ``bytearray``。
        """

        stream = self.stream(filename, context)
        buf = bytearray()
        async for data in stream:
            buf.extend(data)

        return buf

    def listdir(self, path: bytes) -> list[bytes]:
        """列出以指定目录为前缀的所有条目的文件名。

        :param path: 目录路径（会自动规范化为以 ``/`` 结尾）。
        :return: 匹配的条目名列表。
        """
        path = normpath(path, is_dir=True)

        if not path:
            return [
                i
                for i in map(lambda x: x.removesuffix(b'/'), self.namelist)
                if i.count(b'/') == 0
            ]

        count = path.count(b'/')  # 中间的 n 个 / 加上尾部的一个 /
        lp = len(path)
        return [
            i[lp:]  # 移除目录前缀
            for i in map(lambda x: x.removesuffix(b'/'), self.namelist)
            if (
                    i.startswith(path)  # 处于这个目录下（不处理 .. 相对路径）
                    and i != path  # 防止目录本身被包含
                    and i.count(b'/') == count  # 检查目录层级一致
            )
        ]

    def listdir_info(self, path: bytes) -> list[FileInfo]:
        """列出以指定目录为前缀的所有 :class:`FileInfo`。

        与 :meth:`listdir` 一样是前缀匹配，结果包含子目录内容。

        :param path: 目录路径（会自动规范化为以 ``/`` 结尾）。
        :return: 匹配的 :class:`FileInfo` 列表。
        """
        path = normpath(path, is_dir=True)

        if not path:
            return [
                i
                for i in self.infolist
                if i.filename.count(b'/') < 2
            ]

        count = path.count(b'/')

        return [
            i
            for i in self.infolist
            if (
                i.filename.startswith(path)
                and i.filename != path
                and i.filename.removesuffix(b'/').count(b'/') == count
            )
        ]

    def exists(self, path: bytes) -> bool:
        """判断一个文件或显式目录条目是否存在。

        该判断只查中央目录中的精确条目，不会根据“存在子文件”推断目录存在。

        :param path: 文件名或目录名。
        :return: 存在返回 ``True``。
        """
        return normpath(path) in self.infomapping

    def is_dir(self, path: bytes) -> bool:
        """判断路径是否对应一个显式目录条目。

        目录条目通常以 ``/`` 结尾；仅有子文件但没有独立目录条目的路径会
        返回 ``False``。

        :param path: 路径。
        :return: 是目录条目返回 ``True``。
        """
        return self.exists(normpath(path, is_dir=True))

    def info(self, filename: bytes) -> FileInfo:
        """获取指定文件的元数据。

        :param filename: 文件名（会自动规范化）。
        :return: :class:`FileInfo` 对象。
        :raises KeyError: 文件不存在。
        """

        return self.infomapping[normpath(filename)]

    def original_size(self, filename: bytes) -> int:
        """获取文件解压后大小。

        :param filename: 文件名。
        :return: 解压后字节数。
        """
        return self.info(filename).file_size

    def compressed_size(self, filename: bytes) -> int:
        """获取文件压缩后大小。

        :param filename: 文件名。
        :return: 压缩后字节数。
        """
        return self.info(filename).compress_size

    def header_offset(self, filename: bytes) -> int:
        """获取本地文件头的起始偏移量。

        :param filename: 文件名。
        :return: 偏移量（从 0 开始）。
        """
        return self.info(filename).header_offset

    def predicted_content_range(self, filename: bytes) -> tuple[int, int]:
        """根据中央目录字段预测文件内容的区间。

        使用 :attr:`CDEntry.predicted_lfh_size` 计算头部长度，不读取本地
        文件头；当本地文件头的扩展字段与中央目录不一致时，结果可能不准确。
        需要精确区间时请使用异步的 :meth:`content_range`。

        :param filename: 文件名。
        :return: ``(起始偏移量, 长度)``。
        """
        entry = self.info(filename).raw_entry
        if entry is None:
            raise ValueError(f"Bad entry object for {filename!r}")

        start = entry.local_header_offset + entry.predicted_lfh_size  # Signature(4) + Header(26)
        length = entry.compress_size
        return start, length

    async def content_range(self, filename: bytes, context: Context | None = None) -> tuple[int, int]:
        """读取本地文件头并返回精确的文件内容区间。

        :param filename: 文件名。
        :param context: 本次读取的上下文。
        :return: ``(起始偏移量, 压缩后长度)``。
        :raises BadZipError: 启用交叉校验且头部与中央目录不一致。
        """

        context = (self.context | context) if context else self.context
        info = self.info(filename)

        header = await self.header(filename)

        if context.read_validate_header_and_entry:
            check_header_and_entry(header, info.raw_entry)

        return info.header_offset + header.total_size, info.compress_size

    async def range_and_algorithm(self, filename: bytes, context: Context | None = None) -> tuple[int, int, int]:
        """返回文件内容区间和压缩算法编号。

        该实现会读取本地文件头，但不会使用 ``context``，也不会执行头部与
        中央目录的交叉校验。

        :param filename: 文件名。
        :param context: 保留参数，当前未使用。
        :return: ``(起始偏移量, 压缩后长度, 算法编号)``。
        """
        info = self.info(filename)
        header = await self.header(filename)

        return info.header_offset + header.total_size, info.compress_size, header.algorithm

    async def range_and_handler(
            self,
            filename: bytes,
            context: Context | None = None
    ) -> \
            tuple[int, int, Callable[[BinaryStream], BinaryStream]]:
        """返回文件内容区间以及对应的解密/解压处理函数。

        处理函数接收数据源的异步字节流，返回解压后的异步字节流。对于加密
        条目，处理函数会自动完成解密（ZipCrypto 或已安装的 WinZip AES）。

        :param filename: 文件名。
        :param context: 本次读取的上下文。
        :return: ``(起始偏移量, 压缩后长度, handler)``。
        :raises UnsupportedAlgorithmError: 压缩算法或 AES 处理器未注册。
        :raises BadZipError: 启用交叉校验且头部与中央目录不一致。
        """
        ctx = self.context if context is None else (self.context | context)
        info = self.info(filename)

        if not is_algorithm_handler_available(info.algorithm):
            raise UnsupportedAlgorithmError(info.algorithm)

        header, _ = await self._low.parse_header_at(info.header_offset)

        if ctx.read_validate_header_and_entry:
            check_header_and_entry(header, info.raw_entry)

        handler = match_handler_for(entry=info.raw_entry, header=header, ctx=ctx)

        return info.header_offset + header.total_size, header.compress_size, handler

    async def header(self, filename: bytes) -> LocalFileHeader:
        """读取并解析指定文件的本地文件头。

        :param filename: 文件名。
        :return: :class:`rtzip.LocalFileHeader` 对象。
        """
        header, _ = await self._low.parse_header_at(self.info(filename).header_offset)
        return header

    async def read_text(self, filename: bytes, encoding='utf-8', errors='strict',
                        context: Context | None = None) -> str:
        """读取文本文件并解码。

        底层先调用 :meth:`read` 读取完整字节内容，再按指定编码解码。

        :param filename: 文件名。
        :param encoding: 文本编码，默认 ``utf-8``。
        :param errors: 解码错误处理方式，默认 ``strict``。
        :param context: 本次读取的上下文。
        :return: 解码后的文本。
        """
        return (await self.read(filename, context)).decode(encoding, errors=errors)

    def rglob(self, pattern: bytes) -> Generator[bytes, None, None]:
        """按 ``fnmatch`` 模式匹配规范化文件名。

        模式会与完整路径匹配，``*`` 也可以跨过 ``/``；它不会像文件系统的
        ``rglob`` 那样按目录层级解释模式。

        :param pattern: ``fnmatch`` 模式（``bytes``）。
        :return: 匹配的条目名生成器。
        """
        for file in self.namelist:
            if fnmatch(file, pattern):
                yield file

    def rglob_info(self, pattern: bytes) -> Generator[FileInfo, None, None]:
        """按 ``fnmatch`` 模式匹配并返回 :class:`FileInfo`。

        :param pattern: ``fnmatch`` 模式（``bytes``）。
        :return: 匹配到的 :class:`FileInfo` 生成器。
        """
        for filename, cd in self.infomapping.items():
            if fnmatch(filename, pattern):
                yield cd
