"""ZIP 内部路径规范化工具。

ZIP 条目名在解码后是普通字符串，但语义上仍是压缩包内的路径，而不是
文件系统路径。这里只处理最基础的斜杠规范化，不做 ``.``/``..`` 解析、
大小写转换或平台路径转换。
"""
import re


def _ensure_end_with_sep(path: str) -> str:
    """确保路径以 ``/`` 结尾。

    对于空路径直接返回

    :param path: 路径字符串。
    :return: 原路径，或在末尾追加 ``/`` 后的新路径。
    """
    if not path:
        return ''

    return path if path[-1] == '/' else path + '/'


def normpath(path: str, *, is_dir=False) -> str:
    """规范化 ZIP 条目路径。

    处理规则：

    * 合并连续的 ``/``（以及 Windows 风格的 ``\\``）；
    * 删除开头的一个或多个 ``/``，使路径成为相对路径；
    * ``is_dir=True`` 时确保末尾有 ``/``。
    * 空路径将直接返回

    该函数不会解析 ``.``、``..``，也不会处理 URL 编码。

    :param path: 原始 ZIP 条目名（已解码的字符串）。
    :param is_dir: 是否按目录路径处理（在末尾补 ``/``）。
    :return: 规范化后的相对路径。
    """

    if not path:
        return path

    if not isinstance(path, str):
        raise TypeError(
            f'path must be str (decoded filename), not {type(path).__name__}',
        )

    p = re.sub(r'[/\\]+', '/', path).removeprefix('/')

    if is_dir:
        return _ensure_end_with_sep(p)

    return p
