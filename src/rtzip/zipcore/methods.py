import datetime
import struct
from collections.abc import Buffer, Mapping

from .const import ZipFlags
from .errors import ZipError
from .ext_iz_unicode_path_0x7075 import UnicodePath

EXTRA_FIELD_HEADER = struct.Struct("<HH")

DEFAULT_FILENAME_ENCODING = 'cp437'
"""没有 UTF-8 标志位和 Unicode Path 扩展字段时使用的文件名编码。

ZIP 规范（APPNOTE）规定未设置 EFS（bit 11）的文件名使用 IBM Code Page 437。
"""


def decode_filename(
        filename: Buffer,
        flags: int,
        extra_fields: Mapping[int, bytes] | None = None,
) -> str:
    """把 ZIP 条目中的原始文件名字节串解码为 ``str``。

    解码顺序遵循 ZIP 规范：

    1. 通用目的标志位 bit 11（EFS）置位时，文件名本身就是 UTF-8；
    2. 否则若存在有效的 Info-ZIP Unicode Path 扩展字段（``0x7075``），
       使用其中保存的 UTF-8 文件名（要求 CRC32 与原始文件名一致）；
    3. 两者都不存在时，按 :data:`DEFAULT_FILENAME_ENCODING` 解码。

    如果 UTF-8 或 Unicode Path 的内容无法解码，会回退到下一种方式，最终
    总会回退到 :data:`DEFAULT_FILENAME_ENCODING`（CP437 可以映射任意字节）。

    :param filename: ZIP 头中的原始文件名字节串。
    :param flags: 条目的通用目的标志位。
    :param extra_fields: 已解析的扩展字段字典；``None`` 表示没有扩展字段。
    :return: 解码后的文件名。
    """
    raw = bytes(filename)

    if flags & ZipFlags.language:
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            pass

    if extra_fields is not None and (data := extra_fields.get(0x7075)) is not None:
        try:
            field = UnicodePath.parse_from(data)
        except ZipError:
            field = None

        if field is not None and field.is_valid_for(raw):
            try:
                return field.get_unicode_name()
            except UnicodeDecodeError:
                pass

    return raw.decode(DEFAULT_FILENAME_ENCODING)


def parse_extra_fields(buffer):
    """解析 ZIP 扩展字段序列。

    扩展字段的布局为若干个 ``(header_id, data_size, data)`` 三元组，直到
    缓冲区结束。数据不足 4 字节的尾部会被忽略；如果声明的数据长度超过剩余
    字节，则只返回实际存在的部分。

    :param buffer: 包含扩展字段的缓冲区。
    :return: ``header_id -> raw_data`` 的字典；重复 ID 时后出现的覆盖前面的。
    """
    res = {}

    buffer = memoryview(buffer)
    length = buffer.nbytes
    offset = 0

    while offset + 4 <= length:
        header_id, n_data = EXTRA_FIELD_HEADER.unpack_from(buffer, offset)

        offset += 4
        res[header_id] = buffer[offset: offset + n_data].tobytes()
        offset += n_data

    return res


def msdos_datetime_to_datetime(dos_date: int, dos_time: int) -> datetime.datetime:
    """把 MS-DOS 格式的日期和时间转换为 :class:`datetime.datetime`。

    ZIP 使用两个 16 位字段保存时间，秒的精度为 2 秒，且不带时区信息。
    返回的对象是“本地时间”语义的朴素 ``datetime``。

    :param dos_date: 16 位 MS-DOS 日期整数。
    :param dos_time: 16 位 MS-DOS 时间整数。
    :return: 对应的 ``datetime`` 对象（无时区）。
    :raises ValueError: 日期或时间字段超出合法范围。
    """
    # 解析日期
    year = ((dos_date >> 9) & 0x7F) + 1980  # 提取位 9-15，并加上 1980
    month = (dos_date >> 5) & 0x0F  # 提取位 5-8
    day = dos_date & 0x1F  # 提取位 0-4

    # 解析时间
    hour = (dos_time >> 11) & 0x1F  # 提取位 11-15
    minute = (dos_time >> 5) & 0x3F  # 提取位 5-10
    second = (dos_time & 0x1F) * 2  # 提取位 0-4，并乘以 2 得到实际秒数

    # 构造并返回 datetime 对象
    return datetime.datetime(year, month, day, hour, minute, second)
