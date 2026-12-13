# Rtzip

_以尽量少的数据传输读取远程 ZIP 文件。_

`rtzip` 是一个纯 Python 的异步 ZIP 读取库。它不绑定 HTTP 客户端、对象存储
SDK 或本地文件系统，只要求调用方提供一个能按区间读取字节的数据源。库会从
文件尾部定位 EOCD、读取中央目录，然后只请求目标条目所需的本地文件头和
压缩数据。

> 当前版本：`0.13.1`，要求 Python 3.12 及以上。

## 特性

- **数据源解耦**：通过 `DataSource` 协议接入 HTTP、S3、数据库或本地文件。
- **按需读取**：初始化只读取 EOCD 和中央目录；读取文件时只请求对应区间。
- **ZIP / ZIP64**：支持普通 ZIP 和 ZIP64 的大小、偏移量扩展。
- **文件名解码**：支持 EFS/UTF-8 标志与 Info-ZIP Unicode Path 扩展字段，
  缺失时回退到 CP437。
- **异步 API**：元数据查询为同步方法，网络读取和解压为异步接口。
- **可扩展压缩算法**：内置 store、deflate、bzip2、LZMA，可选 PPMd 和 Zstd。
- **加密条目**：支持传统 ZipCrypto 和 WinZip AES（AES 需要安装后端）。
- **低层接口**：`RemoteZip.lowlevel` 暴露原始结构解析能力，便于自行组合。

`rtzip` 不负责创建或修改 ZIP 文件，也不负责把条目解包到磁盘。

## 安装

```bash
pip install rtzip
```

使用 `uv`：

```bash
uv add rtzip
```

核心包没有强制运行时依赖。按需安装可选组件：

| 功能                                | 依赖                                           |
|-------------------------------------|------------------------------------------------|
| PPMd 解压                           | `pyppmd`                                       |
| WinZip AES + PyCryptodome           | `pycryptodome`                                 |
| WinZip AES + tgcrypto               | `tgcrypto-c-lectr`                             |
| WinZip AES + cryptography（已弃用） | `cryptography`                                 |
| HTTP 数据源示例                     | 任意异步 HTTP 客户端，例如 `httpx`、`niquests` |

## 快速开始

### 读取本地 ZIP

```python
import asyncio

from rtzip import RemoteZip
from rtzip.sources import LocalFileSourceSync


async def main():
  source = LocalFileSourceSync("example.zip")

  # open() 是异步类方法，会完成 EOCD 和中央目录的初始化
  rz = await RemoteZip.open(source)

  # 元数据查询是同步的
  print(rz.namelist)
  print(rz.total_files)
  print(rz.original_size("docs/readme.txt"))

  # 内容读取是异步的
  data = await rz.read("docs/readme.txt")
  print(data.decode("utf-8"))

  # 流式读取，适合大文件
  async for chunk in rz.stream("docs/readme.txt"):
    print(len(chunk))

  await rz.close_source()


asyncio.run(main())
```

也可以使用异步上下文管理器，进入时自动初始化、退出时自动关闭数据源：

```python
async with RemoteZip(LocalFileSourceSync("example.zip")) as rz:
    text = await rz.read_text("docs/readme.txt")
```

### 使用远程数据源

数据源只需实现六个方法。下面是一个基于 `httpx` 的 HTTP Range 示例；实际
使用时请根据服务端能力处理重定向、鉴权和 `Content-Range` 校验。

```python
import httpx

from rtzip import DataSource


class HTTPRangeSource(DataSource):
    def __init__(self, url: str, client: httpx.AsyncClient | None = None):
        self.url = url
        self._client = client
        self._owns_client = client is None

    async def setup(self):
        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=True)

    async def close(self):
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    async def get_total_size(self) -> int:
        await self.setup()
        response = await self._client.head(self.url)
        response.raise_for_status()
        return int(response.headers["Content-Length"])

    async def read_range_exactly(self, offset: int, length: int, /) -> bytes:
        await self.setup()
        headers = {"Range": f"bytes={offset}-{offset + length - 1}"}
        response = await self._client.get(self.url, headers=headers)
        response.raise_for_status()
        if response.status_code != 206:
            raise RuntimeError("服务器未返回 206 Partial Content")
        data = response.content
        if len(data) != length:
            raise RuntimeError(f"期望 {length} 字节，实际收到 {len(data)} 字节")
        return data

    async def read_range(self, offset: int, length: int, /) -> bytes:
        # 允许返回不足 length 字节的数据；这里直接复用精确读取
        return await self.read_range_exactly(offset, length)

    def read_range_stream_exactly(self, offset: int, length: int, /):
        async def generator():
            data = await self.read_range_exactly(offset, length)
            yield data

        return generator()
```

```python
async with RemoteZip(HTTPRangeSource("https://example.com/archive.zip")) as rz:
    print(rz.namelist)
```

> [!WARNING]
> `rtzip` 默认信任数据源返回的长度和内容。一般来说，数据源应尽可能返回所需长度的数据，除非已经读到数据末尾

## 数据源协议

`rtzip.DataSource` 是一个结构化协议，不要求显式继承。完整接口如下：

```python
from typing import AsyncGenerator, Protocol


class DataSource(Protocol):
    async def read_range_exactly(self, offset, length, /) -> bytes | bytearray | memoryview: ...

    async def read_range(self, offset, length, /) -> bytes | bytearray | memoryview: ...

    def read_range_stream_exactly(self, offset, length, /) -> AsyncGenerator[bytes, None]: ...

    async def get_total_size(self) -> int: ...

    async def setup(self): ...

    async def close(self): ...
```

约定：

- 偏移量从 0 开始，区间语义为 `[offset, offset + length)`。
- `read_range_exactly` 与 `read_range_stream_exactly` 必须返回精确的
  `length` 字节，数据不足时应抛出异常；`read_range` 是宽松版本，允许在
  到达数据末尾时返回更短的结果。
- `read_range_stream_exactly` **不是** `async def`，它同步返回一个异步生成器；
  调用时不要 `await` 方法本身。
- `get_total_size` 必须返回完整数据源大小，用于从尾部扫描 EOCD。
- `setup` 在 `RemoteZip.init()` 读取 EOCD 和中央目录之前调用；`close` 应允许
  重复调用。由于 `get_total_size` 和区间读取可能发生在 `setup` 之前，数据源
  应在这些方法内部自行确保连接/会话已就绪。
- 若底层使用阻塞 I/O，请在数据源内部使用线程池，避免阻塞事件循环。

## 高层 API

`RemoteZip` 以规范化路径为统一入口。初始化后，EOCD、中央目录和
`FileInfo` 映射会缓存；**文件内容不会缓存**，每次读取都会重新请求数据源。

### 初始化与生命周期

```python
rz = RemoteZip(source)  # 仅构造，不读取数据
await rz.init()  # 读取 EOCD + 中央目录，并调用 source.setup()

rz = await RemoteZip.open(source)  # 构造 + init

async with RemoteZip(source) as rz:  # 进入时 init，退出时 close
    ...
```

`init()` 可以重复调用，但会重新扫描并覆盖元数据缓存。

### 元数据

| 成员                      | 说明                                             |
|---------------------------|--------------------------------------------------|
| `rz.eocd`                 | `EOCD` 或 `Zip64EOCD`；未初始化时抛 `ValueError` |
| `rz.namelist`             | 规范化、解码后的文件名列表（属性，不是方法）     |
| `rz.infolist`             | `FileInfo` 列表                                  |
| `rz.infomapping`          | `str -> FileInfo` 映射                           |
| `rz.total_files`          | 条目总数                                         |
| `rz.compute_total_size()` | 所有条目解压后大小之和                           |
| `rz.lowlevel`             | 底层 `LowLevelRemoteZip`                         |
| `rz.source`               | 当前数据源                                       |

```python
print(rz.namelist)
print(rz.infolist[0].filename)
print(rz.infomapping["docs/readme.txt"])

entry = rz.info("docs/readme.txt")
print(entry.file_size, entry.compress_size, entry.algorithm)
print(entry.is_dir)
print(entry.extra_fields)
```

`FileInfo` 是冻结的数据类，各字段含义如下：

- `filename`: 规范化、解码后的文件名（`str`）
- `file_size`: 解压后的文件大小
- `compress_size`: 压缩后大小
- `algorithm`: 压缩算法编号
- `last_modified`: 文件的最后修改时间
- `last_accessed`: 文件的最后访问时间；不可用时为 `None`
- `creation_time`: 文件的创建时间；不可用时为 `None`
- `volume`: 条目所在的分卷编号
- `crc`: CRC 校验值
- `internal_attrs`: 内部文件属性
- `external_attrs`: 外部文件属性
- `original_extra`: 原始拓展字段字节串
- `create_system`: 创建者使用的操作系统
- `create_version`: 创建者使用的 ZIP 版本
- `extract_version`: 解压所需的最低 ZIP 版本
- `header_offset`: 本地文件头偏移量
- `flags`: 通用目的标志位
- `comment`: 解码后的条目注释；没有注释时为空字符串
- `uid` / `gid`: Unix 文件所有者的用户/组 ID；不可用时为 `None`
- `origin_entry`: 对应的原始中央目录条目

此外还提供 `is_dir` 属性，以及 `extra_fields`（扩展字段字典）和
`parse_external_attrs()`（按创建者主机系统解析外部属性）。

文件名与时间的解析规则：

- 文件名先看通用目的标志位 bit 11（EFS，UTF-8）；否则使用 CRC32 校验通过的
  Info-ZIP Unicode Path 扩展字段（`0x7075`）；两者都没有时按 CP437 解码。
- 修改时间依次尝试 NTFS 扩展字段（`0x000a`）、Info-ZIP 扩展时间戳
  （`0x5455`）和中央目录中的 MS-DOS 时间；访问时间与创建时间没有 DOS
  来源，缺失时为 `None`。

### 路径查询

```python
rz.exists("docs/readme.txt")  # 精确存在性
rz.is_dir("docs")  # 是否存在以 / 结尾的目录条目
rz.listdir("docs")  # 前缀匹配，只返回子项的名称
rz.listdir_info("docs")  # 同上，返回 FileInfo

for name in rz.rglob("*.py"):
    print(name)

for info in rz.rglob_info("docs/*"):
    print(info.filename)
```

路径规则：

- 条目名会先解码为 `str`（EFS/UTF-8 -> Unicode Path -> CP437），再参与
  规范化和匹配。
- 连续 `/` 会合并，开头的 `/` 会被移除；`/a//b` 与 `a/b` 等价。
- 不解析 `.`、`..`，也不做 URL 解码或大小写转换。
- `exists` 只查中央目录中的精确条目，不会因为存在子文件而推断父目录存在。
- `rglob` 使用 `fnmatch` 匹配完整路径，`*` 可以跨过 `/`。

### 内容读取

```python
data: bytearray = await rz.read("docs/readme.txt")
text: str = await rz.read_text("docs/readme.txt", encoding="utf-8")

async for chunk in rz.stream("docs/readme.txt"):
    ...

header = await rz.header("docs/readme.txt")
start, length = await rz.content_range("docs/readme.txt")
start, length, algorithm = await rz.range_and_algorithm("docs/readme.txt")
start, length, handler = await rz.range_and_handler("docs/readme.txt")
```

- `read` 会把完整内容加载进内存并返回 `bytearray`。
- `stream` 返回解压后的异步字节流。
- `header` 读取并解析本地文件头。
- `content_range` 读取本地文件头后返回精确的 `(start, length)`。
- `range_and_algorithm` 返回 `(start, length, algorithm)`；该实现不会执行
  头部与中央目录的交叉校验。
- `range_and_handler` 返回可直接作用于数据流的处理函数，加密条目会在其中
  自动解密。
- `predicted_content_range` 是不读取本地文件头的同步预测方法；当本地文件头
  的扩展字段与中央目录不同时可能不准确，需要精确结果时用 `content_range`。

## Context

`Context` 保存本次读取的配置。可以在构造 `RemoteZip` 时传入实例级上下文，
也可以在单次读取时传入临时上下文；临时上下文的显式设置会覆盖实例级设置。

```python
from rtzip import Context

ctx = Context(pwd=b"password")
rz = RemoteZip(source, ctx)

data = await rz.read("secret.txt", Context(pwd=b"another-password"))
```

当前可用的公开字段：

| 字段                             | 默认值  | 说明                                      |
|----------------------------------|---------|-------------------------------------------|
| `pwd`                            | `None`  | 解密密码，必须是 `bytes`                  |
| `eocd_scan_initial_chunk_size`   | `256`   | 扫描`EOCD`记录时使用的初始分块大小        |
| `eocd_scan_max_retry`            | `4`     | 扫描时最大尝试次数                        |
| `eocd_scan_retry_factor`           | `1`       | 一次扫描失败之后重设分块大小乘以的系数    |
| `read_validate_header_and_entry` | `False` | 是否交叉校验本地文件头与中央目录          |
| `read_size_max`                  | `None`  | 限制解压后数据的最大大小（防止 Zip Bomp） |
| `read_size_max_overflow`         | `None`  | 限制解压后数据超出声明大小                |
| `read_size_max_overflow_percent` | `None`  | 限制解压后数据超出声明大小的百分比        |
| `extras`                         | `{}`    | 未声明的扩展配置，详见下文                |

使用 `|` 合并两个上下文，右侧对象**显式设置过**的字段优先：

```python
base = Context(pwd=b"a", read_validate_header_and_entry=True)
override = Context(pwd=b"b")
merged = base | override

assert merged.pwd == b"b"
assert merged.read_validate_header_and_entry is True
```

`extras` 会做浅合并。未声明的属性会写入 `extras`，读取时也可以从
`extras` 取值：

```python
ctx = Context()
ctx.retries = 3  # 等价于 ctx.extras["retries"] = 3
assert ctx.retries == 3
```

`Context | dict` 目前不受支持，执行该表达式会抛出 `TypeError`。

## 加密支持

### ZipCrypto

传统 ZipCrypto 条目只需在上下文中提供密码：

```python
rz = RemoteZip(source, Context(pwd=b"password"))
data = await rz.read("secret.txt")
```

ZipCrypto 的安全性很弱，仅用于兼容旧文件；新文件建议使用 WinZip AES。

### WinZip AES

AES 条目的算法编号为 `99`，需要先安装一个密码学后端。推荐 PyCryptodome：

```python
from rtzip import Context, RemoteZip
from rtzip.wzaes_backends import pycryptodome_impl

pycryptodome_impl.install()

async with RemoteZip(source, Context(pwd=b"password")) as rz:
    data = await rz.read("secret.txt")
```

也可以使用 `tgcrypto-c-lectr`：

```python
from rtzip.wzaes_backends import tgcrypto_c_lectr_impl

tgcrypto_c_lectr_impl.install()
```

`cryptography` 后端已弃用，仅用于兼容旧环境：

```python
from rtzip.wzaes_backends import cryptography_impl

cryptography_impl.install()
```

后端必须在读取 AES 条目之前安装，否则会抛出 `UnsupportedAlgorithmError`
或缺少 PBKDF2/AES 实现的 `ValueError`。

### 自定义密码学实现

可以只替换 PBKDF2 或 AES 解密器中的一个：

```python
from rtzip.zipcore.aes256_support import aes_cipher_implement, pbkdf2_hmac_implement


@pbkdf2_hmac_implement
def my_pbkdf2(pwd: bytes, length: int, salt: bytes, iterations: int) -> bytes: ...


@aes_cipher_implement
class MyAESCipher:
  @classmethod
  def get_cipher(cls, enc_key: bytes): ...

  def update(self, encrypted_data: bytes) -> bytes: ...

  def finalize(self) -> bytes: ...


from rtzip.zipcore.aes256_support import install

install()  # 注册算法 99 处理器；不会覆盖已有的 PBKDF2/AES 实现
```

`install(pbkdf2_hmac=None, aes_cipher=None, override=False)` 可以用参数直接
注册实现；`override=True` 会覆盖已注册的算法 99 处理器。

## 压缩算法

内置支持：

| 编号 | 算法      | 说明                        |
|------|-----------|-----------------------------|
| `0`  | store     | 不压缩                      |
| `8`  | deflate   | 标准 ZIP deflate            |
| `12` | bzip2     | 依赖标准库 `bz2`            |
| `14` | LZMA      | 解析 ZIP 的 LZMA 头         |
| `98` | PPMd      | 需要 `pyppmd`，默认延迟启用 |
| `93` | Zstandard | 仅 Python 3.14+，实验性     |

启用 PPMd：

```python
import pyppmd  # 必须在 rtzip 导入前，或在之后手动启用
from rtzip.handlers import ppmd_handler

ppmd_handler.handler_enable()

from rtzip import RemoteZip
```

如果先导入 `rtzip` 再导入 `pyppmd`，自动启用检查不会再次执行，此时请显式
调用 `ppmd_handler.handler_enable()`。

### 自定义压缩算法

```python
from rtzip import algorithm_handler


@algorithm_handler(0x000A)
async def my_algorithm(raw_data, entry, header, context):
    async for chunk in raw_data:
        yield decompress(chunk)
```

处理器签名为：

```python
async def handler(raw_data, entry, header, context) -> AsyncGenerator[bytes, None]:
    ...
```

- `raw_data`：压缩后的异步字节流；加密条目已完成解密。
- `entry`：对应的 `CDEntry`。
- `header`：对应的 `LocalFileHeader`，某些调用路径可能为 `None`。
- `context`：本次读取使用的合并后上下文。

注册时的注意事项：

- 默认禁止覆盖已注册的编号；需要覆盖时传 `override=True`。
- 使用 `define=True` 可以只定义处理器而不立即启用。
- 被装饰的函数会获得 `handler_enable()`、`handler_disable()` 和
  `handler_enable_force()` 三个方法。
- 也可以用 `add_algorithm_handler(handler, algorithm, override=False)` 直接
  注册已有函数。

## 低层 API

`LowLevelRemoteZip` 直接操作原始 ZIP 结构，不规范化路径、不建立文件名映射、
不自动解密或解压。大多数场景应优先使用 `RemoteZip`。

```python
from rtzip.lowlevel_remotezip import LowLevelRemoteZip

low = LowLevelRemoteZip(source)

eocd = await low.scan_eocd(
    initial_chunk_size=256,
    max_retry=4,
    retry_factor=2,
)

entries = await low.list_central_directory_in(eocd.cd_offset, eocd.cd_size)

header, data_after = await low.parse_header_at(entries[0].local_header_offset)
```

主要方法：

| 方法                                       | 说明                                   |
|--------------------------------------------|----------------------------------------|
| `parse_eocd_at(offset)`                    | 解析指定偏移量处的传统 EOCD            |
| `scan_eocd(...)`                           | 从尾部扫描 EOCD，并按需解析 ZIP64      |
| `parse_central_directory_in(offset, size)` | 异步生成中央目录条目                   |
| `list_central_directory_in(offset, size)`  | 返回中央目录条目列表                   |
| `parse_header_at(offset)`                  | 返回 `(LocalFileHeader, 头部后的数据)` |

## 错误处理

所有库内异常都继承自 `ZipError`：

| 异常                        | 含义                            |
|-----------------------------|---------------------------------|
| `UnsupportedAlgorithmError` | 压缩算法没有注册处理器          |
| `WrongPasswordError`        | 缺少密码或密码错误              |
| `UnsupportedStrongEncryptionError` | 使用了不支持的强加密特性 |
| `BadZipError`               | ZIP 结构不合法或字段矛盾        |
| `WinzipAESError`            | WinZip AES 错误基类             |
| `BadWinzipAESData`          | AES 数据布局或长度不合法        |
| `HMACError`                 | AES 数据 HMAC 校验失败          |
| `NotEnoughDataError`        | 数据源返回的数据不足            |

```python
from rtzip import ZipError, WrongPasswordError

try:
  data = await rz.read("secret.txt")
except WrongPasswordError:
  ...
except ZipError as exc:
  print(type(exc).__name__, exc)
```

数据源自身抛出的异常（例如 HTTP 错误）不会被包装，调用方可以按自己的
客户端类型捕获。

## 已知限制与安全说明

- **不校验内容完整性**：`read`/`stream` 不会用解压后的内容重新计算并比较
  CRC32，也不会校验解压后总大小。启用 `read_validate_header_and_entry` 只
  校验本地文件头与中央目录中的元数据是否一致。需要完整性保证时请在读取后
  自行校验。
- **信任数据源**：库假设数据源返回的长度准确，不对每次区间响应做防御性
  校验；恶意数据源可能构造出异常结构。
- **大小保护未接入**：`safety_wrappers` 目前是实验能力，尚未由高层 API
  自动应用。
- **分卷 ZIP**：结构字段会解析，但未实现跨分卷内容拼装，主要面向单文件 ZIP。
- **不落盘**：本库不提供解包到文件系统的 API，因此不涉及路径穿越写入；但
  条目名是不可信输入，调用方自行落盘时需要做路径校验。
- **ZipCrypto 不安全**：仅用于兼容旧格式，不应作为新数据的加密方案。
- **Zstd 实验性**：仅在 Python 3.14+ 可用，尚未经过完整测试。

## 开发与测试

项目使用 `uv` 管理环境和依赖：

```bash
uv sync
uv run pytest
```

测试使用 `samples/` 下的预生成 ZIP 样本，覆盖不同压缩算法、加密方式和
ZIP64 场景。

## 许可证

本项目采用 BSD 3-Clause License，全文参见 [LICENSE](LICENSE)。
