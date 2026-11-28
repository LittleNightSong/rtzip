"""ZIP 内部路径规范化工具。

ZIP 条目名是任意字节串，不是文件系统路径。这里只处理最基础的斜杠规范化，
不做 ``.``/``..`` 解析、大小写转换或平台路径转换。
"""


def _remove_consecutive_duplicates(data: bytes, byte: int = b'/'[0]) -> bytes:
    """删除连续重复的分隔符。

    使用单次遍历实现，保留首个分隔符，后续连续出现的同一字节会被跳过。

    :param data: 待处理的字节串。
    :param byte: 需要去重的字节值，默认为 ``/`` 的 ASCII 码。
    :return: 去重后的新字节串；空输入原样返回。
    """
    if not data:
        return data

    result = bytearray()
    prev = None
    for b in data:
        if b == byte and prev == byte:
            continue  # 跳过重复的
        result.append(b)
        prev = b
    return bytes(result)


def _ensure_end_with_sep(path: bytes) -> bytes:
    """确保路径以 ``/`` 结尾。

    :param path: 路径字节串。
    :return: 原路径，或在末尾追加 ``/`` 后的新路径。
    """
    return path if path[-1] == b'/' else path + b'/'


def normpath(path: bytes, *, is_dir=False) -> bytes:
    """规范化 ZIP 条目路径。

    处理规则：

    * 合并连续的 ``/``；
    * 删除开头的一个或多个 ``/``，使路径成为相对路径；
    * ``is_dir=True`` 时确保末尾有 ``/``。

    该函数不会解析 ``.``、``..``，也不会处理反斜杠或 URL 编码。空路径在
    ``is_dir=True`` 时没有可追加的末尾位置，属于调用方应避免的输入。

    :param path: 原始 ZIP 条目名。
    :param is_dir: 是否按目录路径处理（在末尾补 ``/``）。
    :return: 规范化后的相对路径。
    """
    p = _remove_consecutive_duplicates(path).removeprefix(b'/')
    if is_dir:
        return _ensure_end_with_sep(p)
    return p
