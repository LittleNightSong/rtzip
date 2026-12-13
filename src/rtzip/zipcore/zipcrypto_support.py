"""传统 PKZIP（ZipCrypto）加密流的解密实现。

ZipCrypto 使用三个 32 位密钥和 CRC32 表生成密钥流，安全性很弱，仅用于兼容
旧 ZIP 文件。该模块不处理 WinZip AES；AES 支持见 :mod:`rtzip.zipcore.aes256_support`。

解密流程会先校验 12 字节加密头中的最后一个校验字节，随后按字节流式解密
文件内容。ZIP 条目本身仍需要由对应的压缩算法处理器继续解压。
"""

from typing import AsyncGenerator, Any

from rtzip.zipcore.errors import WrongPasswordError

_crc_table = None
"""惰性生成的 CRC32 查找表，供 ZipCrypto 密钥更新使用。"""


def get_crc_table():
    """获取（并在首次调用时生成）CRC32 查找表。

    :return: 长度为 256 的整数列表，每个元素是 32 位 CRC 值。
    """
    global _crc_table
    if _crc_table is None:
        table = [0] * 256
        for i in range(256):
            crc = i
            for j in range(8):
                if crc & 1:
                    crc = 0xEDB88320 ^ (crc >> 1)
                else:
                    crc >>= 1

            table[i] = crc & 0xFFFFFFFF

        _crc_table = table

    return _crc_table


def crc_update_keys(pwd: bytes, k0, k1, k2):
    """用整段密码初始化三个 ZipCrypto 密钥。

    :param pwd: 用户密码。
    :param k0: 初始密钥 0。
    :param k1: 初始密钥 1。
    :param k2: 初始密钥 2。
    :return: 更新后的 ``(k0, k1, k2)``。
    """
    for b in pwd:
        k0, k1, k2 = crc_update_keys_byte(b, k0, k1, k2)

    return k0, k1, k2


def crc_update_keys_byte(b: int, k0, k1, k2):
    """用一个明文字节更新三个 ZipCrypto 密钥。

    :param b: 明文字节（0-255）。
    :param k0: 当前密钥 0。
    :param k1: 当前密钥 1。
    :param k2: 当前密钥 2。
    :return: 更新后的 ``(k0, k1, k2)``。
    """
    t = get_crc_table()

    k0 = t[(k0 ^ b) & 0xFF] ^ (k0 >> 8)
    k0 &= 0xFFFFFFFF

    k1 = (k1 + (k0 & 0xFF)) & 0xFFFFFFFF
    k1 = (k1 * 0x08088405 + 1) & 0xFFFFFFFF

    k2 = t[(k2 ^ ((k1 >> 24) & 0xFF)) & 0xFF] ^ (k2 >> 8)
    k2 &= 0xFFFFFFFF

    return k0, k1, k2


def crc_keys_from_bytes(pwd: bytes):
    """由密码计算 ZipCrypto 的初始三密钥。

    :param pwd: 用户密码。
    :return: ``(k0, k1, k2)`` 三元组。
    """
    k0, k1, k2 = 0x12345678, 0x23456789, 0x34567890
    return crc_update_keys(pwd, k0, k1, k2)


def decrypt_byte(k2: int) -> int:
    """根据密钥 2 计算当前密钥流字节。

    :param k2: 当前密钥 2。
    :return: 0-255 的密钥流字节。
    """
    temp = k2 | 3
    return ((temp * (temp ^ 1)) >> 8) & 0xFF


async def zipcrypto_wrapper(
        raw_data: AsyncGenerator[bytes | bytearray | memoryview, None],
        crc32: int,
        pwd: Any | None
) -> AsyncGenerator[bytes, None]:
    """解密一个 ZipCrypto 加密的数据流。

    输入流应是**加密后**的文件内容（包含 12 字节加密头），输出是解密后的
    压缩数据，可直接交给算法处理器继续解压。

    :param raw_data: 加密数据流。
    :param crc32: 中央目录中记录的 CRC32，用于校验加密头最后一个字节。
    :param pwd: 密码；``None`` 会立即抛出 :class:`WrongPasswordError`。
    :return: 产生解密后明文块的异步生成器。
    :raises WrongPasswordError: 未提供密码，或加密头校验失败。
    """
    if pwd is None:
        raise WrongPasswordError(None)

    buffer = bytearray()

    keys = crc_keys_from_bytes(pwd)

    # Get encrypted header
    while 12 > len(buffer):
        buffer.extend(await anext(raw_data))

    encrypted_header = buffer[:12]
    buffer = buffer[12:]

    for b in range(12):
        k = decrypt_byte(keys[2])
        dec = encrypted_header[b] ^ k

        keys = crc_update_keys_byte(dec, *keys)

        if b == 11 and dec != ((crc32 >> 24) & 0xFF):
            raise WrongPasswordError("Wrong Password")

    # 开始解密文件的数据
    data = bytearray()

    for b in buffer:
        k = decrypt_byte(keys[2])
        dec = b ^ k

        data.append(dec)

        keys = crc_update_keys_byte(dec, *keys)

    buffer.clear()
    del buffer

    yield bytes(data)

    async for chunk in raw_data:
        data.clear()

        for b in chunk:
            k = decrypt_byte(keys[2])
            dec = b ^ k

            data.append(dec)

            keys = crc_update_keys_byte(dec, *keys)

        yield bytes(data)
