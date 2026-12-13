import datetime
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from rtzip import RemoteZip
from rtzip.fileinfo import FileInfo
from rtzip.sources import LocalFileSourceSync
from rtzip.zipcore import CDEntry
from rtzip.zipcore.const import ZipFlags
from rtzip.zipcore.ext_ntfs_0x000a import time_delta_100ns
from rtzip.zipcore.methods import decode_filename


def make_extra(*fields: tuple[int, bytes]) -> bytes:
    """把若干 ``(header_id, data)`` 编码为扩展字段字节串。"""
    return b''.join(
        struct.pack('<HH', header_id, len(data)) + data
        for header_id, data in fields
    )


def dos_datetime(date_time) -> tuple[int, int]:
    """把 ``datetime`` 元组转换为 MS-DOS 的 date/time 整数。"""
    year, month, day, hour, minute, second = date_time
    dos_date = ((year - 1980) << 9) | (month << 5) | day
    dos_time = (hour << 11) | (minute << 5) | (second // 2)
    return dos_date, dos_time


def ntfs_time(value: datetime.datetime | None) -> int:
    """把 ``datetime`` 转换为 NTFS 的 100 纳秒数；``None`` 编码为 0。"""
    if value is None:
        return 0

    return int(value.timestamp()) * 10_000_000 + time_delta_100ns


def make_entry(
        filename: bytes,
        *,
        flags: int = 0,
        extra: bytes = b'',
        comment: bytes = b'',
        date_time=(2024, 1, 2, 3, 4, 6),
        is_dir: bool = False,
) -> CDEntry:
    """构造一个用于测试的中央目录条目。"""
    dos_date, dos_time = dos_datetime(date_time)
    file_type = 4 if is_dir else 8
    external_attrs = (file_type << 28) | ((0o755 if is_dir else 0o644) << 16)

    return CDEntry(
        version_made_by=(3 << 8) | 20,  # Unix + ZIP 2.0
        extract_version=20,
        flags=flags,
        algorithm=0,
        last_modified_time=dos_time,
        last_modified_date=dos_date,
        crc32=0,
        compress_size=0,
        original_size=0,
        filename_len=len(filename),
        extra_len=len(extra),
        comment_len=len(comment),
        volumn=0,
        internal_file_attrs=0,
        external_file_attrs=external_attrs,
        local_header_offset=0,
        filename=filename,
        raw_extra_fields=extra,
        comment=comment,
    )


class DecodeFilenameTest(unittest.TestCase):
    def test_utf8_flag(self):
        name = '文档/说明.txt'.encode()

        self.assertEqual(
            decode_filename(name, ZipFlags.language, {}),
            '文档/说明.txt',
        )

    def test_unicode_path_extra(self):
        raw = b'legacy.txt'
        unicode_name = '文档.txt'.encode()
        data = bytes([1]) + struct.pack('<I', zlib.crc32(raw)) + unicode_name

        self.assertEqual(
            decode_filename(raw, 0, {0x7075: data}),
            '文档.txt',
        )

    def test_unicode_path_crc_mismatch_falls_back(self):
        raw = b'plain.txt'
        data = bytes([1]) + struct.pack('<I', 0xDEADBEEF) + '其它.txt'.encode()

        self.assertEqual(decode_filename(raw, 0, {0x7075: data}), 'plain.txt')

    def test_default_cp437(self):
        self.assertEqual(decode_filename(b'caf\x82.txt', 0, {}), 'café.txt')

    def test_invalid_utf8_falls_back(self):
        self.assertEqual(
            decode_filename(b'\x82.txt', ZipFlags.language, {}),
            'é.txt',
        )


class FileInfoTimeTest(unittest.TestCase):
    def test_ntfs_wins_over_ut_and_dos(self):
        ntfs_mtime = datetime.datetime(2020, 1, 1, 10, 0, 0)
        ntfs_atime = datetime.datetime(2020, 1, 2, 11, 0, 0)
        ntfs_ctime = datetime.datetime(2020, 1, 3, 12, 0, 0)

        ntfs = b'\0' * 4 + struct.pack(
            '<HHQQQ', 1, 24,
            ntfs_time(ntfs_mtime),
            ntfs_time(ntfs_atime),
            ntfs_time(ntfs_ctime),
        )
        ut = bytes([0b111]) + struct.pack(
            '<iii',
            int(datetime.datetime(2010, 1, 1).timestamp()),
            int(datetime.datetime(2011, 1, 1).timestamp()),
            int(datetime.datetime(2012, 1, 1).timestamp()),
        )

        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            extra=make_extra((0x000A, ntfs), (0x5455, ut)),
        ))

        self.assertEqual(info.last_modified, ntfs_mtime)
        self.assertEqual(info.last_accessed, ntfs_atime)
        self.assertEqual(info.creation_time, ntfs_ctime)

    def test_ut_wins_over_dos(self):
        mtime = datetime.datetime(2015, 6, 7, 8, 9, 10)
        access = datetime.datetime(2016, 6, 7, 8, 9, 10)
        created = datetime.datetime(2017, 6, 7, 8, 9, 10)
        ut = bytes([0b111]) + struct.pack(
            '<iii',
            int(mtime.timestamp()),
            int(access.timestamp()),
            int(created.timestamp()),
        )

        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            extra=make_extra((0x5455, ut)),
        ))

        self.assertEqual(info.last_modified, mtime)
        self.assertEqual(info.last_accessed, access)
        self.assertEqual(info.creation_time, created)

    def test_dos_fallback_when_ntfs_times_are_unset(self):
        ntfs = b'\0' * 4 + struct.pack('<HHQQQ', 1, 24, 0, 0, 0)
        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            extra=make_extra((0x000A, ntfs)),
            date_time=(2024, 1, 2, 3, 4, 6),
        ))

        self.assertEqual(info.last_modified, datetime.datetime(2024, 1, 2, 3, 4, 6))
        self.assertIsNone(info.last_accessed)
        self.assertIsNone(info.creation_time)


class FileInfoExtraTest(unittest.TestCase):
    def test_unicode_comment(self):
        raw = b'legacy'
        data = bytes([1]) + struct.pack('<I', zlib.crc32(raw)) + '注释'.encode()

        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            comment=raw,
            extra=make_extra((0x6375, data)),
        ))

        self.assertEqual(info.comment, '注释')

    def test_comment_cp437_fallback(self):
        info = FileInfo.from_entry(make_entry(b'a.txt', comment=b'caf\x82'))

        self.assertEqual(info.comment, 'café')

    def test_new_unix_uid_gid(self):
        data = (
            bytes([1, 4]) + (1000).to_bytes(4, 'little')
            + bytes([4]) + (100).to_bytes(4, 'little')
        )

        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            extra=make_extra((0x7875, data)),
        ))

        self.assertEqual((info.uid, info.gid), (1000, 100))

    def test_directory_name_and_flag(self):
        info = FileInfo.from_entry(make_entry(b'dir', is_dir=True))

        self.assertEqual(info.filename, 'dir/')
        self.assertTrue(info.is_dir)


class UnicodeFilenameIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_utf8_filename_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'unicode.zip'
            with zipfile.ZipFile(archive, 'w') as zp:
                zp.writestr('中文/说明.txt', '内容')

            async with RemoteZip(LocalFileSourceSync(archive)) as rz:
                self.assertListEqual(rz.namelist, ['中文/说明.txt'])
                self.assertListEqual(rz.listdir('中文'), ['说明.txt'])
                self.assertEqual(rz.info('中文/说明.txt').filename, '中文/说明.txt')
                self.assertEqual(
                    await rz.read('中文/说明.txt'),
                    '内容'.encode(),
                )


class PathTypeTest(unittest.TestCase):
    def test_bytes_path_is_rejected(self):
        from rtzip.path_methods import normpath

        with self.assertRaises(TypeError):
            normpath(b'a/b')


class CommentFlagsTest(unittest.TestCase):
    def test_utf8_comment_flag(self):
        info = FileInfo.from_entry(make_entry(
            b'a.txt',
            flags=ZipFlags.language,
            comment='注释'.encode(),
        ))

        self.assertEqual(info.comment, '注释')
