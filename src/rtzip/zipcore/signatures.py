"""ZIP 文件格式中使用的固定签名常量。

这些常量均为 ZIP 规范中定义的 4 字节文件头签名，解析器通过它们判断当前
读取到的结构类型。所有常量都是 :class:`bytes`，不包含字节序信息。
"""

EOCD_SIGNATURE = b'PK\x05\x06'
"""中央目录结束记录（End of Central Directory，EOCD）的签名。"""

CDENTRY_SIGNATURE = b'PK\x01\x02'
"""中央目录条目（Central Directory Entry）的签名。"""

LFH_SIGNATURE = b'PK\x03\x04'
"""本地文件头（Local File Header）的签名。"""

ZIP64_EOCD_LOCATOR_SIGNATURE = b'PK\x06\x07'
"""ZIP64 中央目录结束记录定位器（ZIP64 EOCD Locator）的签名。"""

ZIP64_EOCD_SIGNATURE = b'PK\x06\x06'
"""ZIP64 中央目录结束记录（ZIP64 EOCD）的签名。"""
