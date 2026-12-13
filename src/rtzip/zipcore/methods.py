import datetime
import struct

EXTRA_FIELD_HEADER = struct.Struct("<HH")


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
