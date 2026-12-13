import dataclasses
import enum

from rtzip.zipcore.const import ZipHostOS


class UnixFileTypes(enum.IntEnum):
    """Unix ``st_mode`` 高 4 位表示的文件类型。"""

    fifo = 1
    char_device = 2
    folder = 4
    block_device = 6
    norm = 8
    symlink = 10
    socket = 12


@dataclasses.dataclass(slots=True)
class UnixAttrs:
    """Unix 主机系统下的外部属性。

    :ivar st_mode: 低 12 位权限位（不含文件类型）。
    :ivar file_type: 文件类型；没有类型位时为 ``None``。
    """

    st_mode: int
    file_type: 'UnixFileTypes | None'

    @property
    def is_fifo(self):
        """是否为 FIFO/命名管道。"""
        return self.file_type == UnixFileTypes.fifo

    @property
    def is_char_device(self):
        """是否为字符设备。"""
        return self.file_type == UnixFileTypes.char_device

    @property
    def is_folder(self):
        """是否为目录。"""
        return self.file_type == UnixFileTypes.folder

    @property
    def is_block_device(self):
        """是否为块设备。"""
        return self.file_type == UnixFileTypes.block_device

    @property
    def is_norm(self):
        """是否为普通文件。"""
        return self.file_type == UnixFileTypes.norm

    @property
    def is_symlink(self):
        """是否为符号链接。"""
        return self.file_type == UnixFileTypes.symlink

    @property
    def is_socket(self):
        """是否为 Unix 套接字。"""
        return self.file_type == UnixFileTypes.socket

    @classmethod
    def from_short(cls, attrs: int):
        """从 32 位外部属性字段解析 Unix 属性。

        :param attrs: 中央目录中的 32 位外部属性。
        :return: :class:`UnixAttrs` 实例。
        """
        st_mode = (attrs >> 16) & 0xfff
        file_type = (attrs >> 28) & 0x0f
        return cls(
            st_mode,
            UnixFileTypes(file_type) if file_type else None,
        )


class MSDOSAttrFlags(enum.IntFlag):
    """MS-DOS 外部属性低字节中的文件属性位。"""

    ro = enum.auto()
    hidden = enum.auto()
    system = enum.auto()
    vol_label = enum.auto()
    directory = enum.auto()
    archive = enum.auto()


class MSDOSAttrs:
    """MS-DOS 主机系统下的外部属性。

    :ivar raw: 原始属性低字节。
    """

    def __init__(self, short):
        """保存原始属性值。

        :param short: 外部属性的低字节。
        """
        self.raw = short

    @property
    def ro(self):
        """是否只读。"""
        return bool(self.raw & MSDOSAttrFlags.ro)

    @property
    def system(self):
        """是否为系统文件。"""
        return bool(self.raw & MSDOSAttrFlags.system)

    @property
    def hidden(self):
        """是否为隐藏文件。"""
        return bool(self.raw & MSDOSAttrFlags.hidden)

    @property
    def vol_label(self):
        """是否为卷标。"""
        return bool(self.raw & MSDOSAttrFlags.vol_label)

    @property
    def directory(self):
        """是否为目录。"""
        return bool(self.raw & MSDOSAttrFlags.directory)

    @property
    def is_folder(self):
        """是否为目录（``directory`` 的别名）。"""
        return self.directory

    @property
    def archive(self):
        """是否设置了归档位。"""
        return bool(self.raw & MSDOSAttrFlags.archive)

    @classmethod
    def from_short(cls, attrs: int):
        """从 32 位外部属性字段解析 MS-DOS 属性。

        :param attrs: 中央目录中的 32 位外部属性。
        :return: :class:`MSDOSAttrs` 实例。
        """
        # external file attributes 的低字节对应 DOS 属性
        return cls(attrs & 0xFF)


OSXAttrs = UnixAttrs


def parse_external_attrs(attrs: int, host_os: int) -> 'OSExternalAttrs':
    """按创建者主机系统解析外部属性。

    :param attrs: 中央目录中的 32 位外部属性。
    :param host_os: 创建者主机系统编号，参见 :class:`rtzip.zipcore.const.ZipHostOS`。
    :return: MS-DOS、Unix 或 macOS 属性对象。
    :raises ValueError: 主机系统编号不受支持。
    """
    match host_os:
        case ZipHostOS.msdos:
            return MSDOSAttrs.from_short(attrs)
        case ZipHostOS.unix:
            return UnixAttrs.from_short(attrs)
        case ZipHostOS.osx:
            return OSXAttrs.from_short(attrs)
        case _:
            raise ValueError(f"Unsupported host OS: {host_os}")


OSExternalAttrs = (
    MSDOSAttrs | OSXAttrs | UnixAttrs
)
"""不同主机系统外部属性对象的联合类型。"""
