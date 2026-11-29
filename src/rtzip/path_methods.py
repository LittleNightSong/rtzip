"""ZIP 内部路径规范化工具。

ZIP 条目名是任意字节串，不是文件系统路径。这里只处理最基础的斜杠规范化，
不做 ``.``/``..`` 解析、大小写转换或平台路径转换。
"""
import re


def _ensure_end_with_sep(path: bytes) -> bytes:
    """确保路径以 ``/`` 结尾。

    对于空路径直接返回

    :param path: 路径字节串。
    :return: 原路径，或在末尾追加 ``/`` 后的新路径。
    """
    if not path:
        return b''

    return path if path[-1] == 47 else path + b'/'


def normpath(path: bytes, *, is_dir=False) -> bytes:
    """规范化 ZIP 条目路径。

    处理规则：

    * 合并连续的 ``/``；
    * 删除开头的一个或多个 ``/``，使路径成为相对路径；
    * ``is_dir=True`` 时确保末尾有 ``/``。
    * 空路径将直接返回

    该函数不会解析 ``.``、``..``，也不会处理 URL 编码。

    :param path: 原始 ZIP 条目名。
    :param is_dir: 是否按目录路径处理（在末尾补 ``/``）。
    :return: 规范化后的相对路径。
    """

    if not path:
        return path

    p = re.sub(rb'[/\\]+', b'/', path).removeprefix(b'/')

    if is_dir:
        return _ensure_end_with_sep(p)

    return p
