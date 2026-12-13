"""``rtzip``：以尽量少的数据传输读取远程 ZIP 文件。

该包只依赖 Python 标准库完成 ZIP 结构解析（ZIP/ZIP64、中央目录、本地文件
头），不绑定 HTTP 客户端或云存储 SDK。数据源通过
:class:`rtzip.DataSource` 协议接入，压缩算法和 WinZip AES 解密后端均可按需
注册。

包顶层导出：

* :class:`RemoteZip`：高层异步访问接口，以规范化路径为入口。
* :class:`DataSource`：数据源协议。
* :class:`Context`：读取上下文。
* :class:`rtzip.zipcore.struct_eocd.EOCD`、:class:`rtzip.zipcore.struct_eocd.Zip64EOCD
`、:class:`rtzip.zipcore.struct_cdentry.CDEntry`、
  :class:`rtzip.zipcore.struct_local_header.LocalFileHeader`：ZIP 结构对象。
* 全部异常类型；以及 :func:`algorithm_handler`、
  :func:`get_algorithm_handler` 等算法注册工具。
"""

from rtzip.zipcore.errors import *
from . import handlers
from .algorithm_register import algorithm_handler, get_algorithm_handler
from .context import Context
from .lowlevel_remotezip import LowLevelRemoteZip
from .protocols import DataSource
from .remotezip import RemoteZip
from .sources import *
from .zipcore.struct_cdentry import CDEntry
from .zipcore.struct_eocd import EOCD, Zip64EOCD
from .zipcore.struct_local_header import LocalFileHeader


def __getattr__(name: str) -> object:
    if name == '__version__':
        from importlib.metadata import version
        return version('rtzip')

    else:
        raise AttributeError(name=name)
