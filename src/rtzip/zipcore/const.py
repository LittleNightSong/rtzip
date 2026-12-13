import enum


class ZipFlags(enum.IntFlag):
    """ZIP 通用目的标志位（General Purpose Bit Flag）。

    这些标志出现在中央目录条目和本地文件头中，但两处的某些位可能不同步，
    解析时应以中央目录为准。
    """

    encrypted = enum.auto()
    compression_option_1 = enum.auto()
    compression_option_2 = enum.auto()
    data_descriptor = enum.auto()
    enhanced_deflation = enum.auto()
    compressed_patched_data = enum.auto()
    strong_encryption = enum.auto()
    # bit 07-10 is unused
    language = 1 << 11
    # reserved = 1 << 12
    mask_header_values = 1 << 13
    # reserved_1 = 1 << 14
    # reserved_2 = 1 << 15


class ZipHostOS(enum.IntEnum):
    """ZIP 条目“创建者主机系统”字段的常见取值。"""

    msdos = 0
    unix = 3
    nt = 10
    osx = 19


class ZipAlgorithms(enum.IntEnum):
    """ZIP 规范中定义的压缩算法编号（部分常见值）。

    编号 99 表示 WinZip AES 加密封装；真正的压缩算法记录在 AES 扩展字段中。
    """

    none = 0
    shrunk = 1
    reduced_with_compression_factor_1 = 2
    reduced_with_compression_factor_2 = 3
    reduced_with_compression_factor_3 = 4
    reduced_with_compression_factor_4 = 5
    imploded = 6
    # reserved = 7
    deflated = 8
    enhanced_deflated = 9
    pkware_dcl_imploded = 10
    bz2 = 12
    lzma = 14
    ibm_terse = 18
    ibm_lz77_z = 19
    zstd = 93
    ppmd_v1_rev1 = 98
    aes256 = 99
