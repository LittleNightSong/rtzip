import unittest

from rtzip import RemoteZip, sources
from rtzip import Zip64EOCD

ZIP64_CHUNK_SIZES = (64, 128, 512, 1024, 8192, 65536)


class Zip64Test(unittest.IsolatedAsyncioTestCase):
    async def test_offset_overflow(self):
        for chunk_size in ZIP64_CHUNK_SIZES:
            with self.subTest(chunk_size=chunk_size):
                src = sources.LocalFileSourceSync(
                    './samples/zip64_offset_overflow.zip',
                    chunk_size=chunk_size,
                )

                async with RemoteZip(src) as rz:
                    with self.subTest(msg="Check header offset"):
                        self.assertEqual(
                            rz.info(b'over').header_offset,
                            4294967430,
                            "偏移量识别不正确",
                        )
                    with self.subTest(msg="Check compress size"):
                        self.assertEqual(
                            rz.info(b'offset_overflow-1').compress_size,
                            2 * 1024 * 1024 * 1024,
                            "文件大小不正确",
                        )

    async def test_too_many_entries(self):
        for chunk_size in (8192, 65536):
            with self.subTest(chunk_size=chunk_size):
                src = sources.LocalFileSourceSync(
                    './samples/zip64_too_many_files.zip',
                    chunk_size=chunk_size,
                )

                async with RemoteZip(src) as rz:
                    self.assertEqual(len(rz.infolist), 100000)
                    self.assertEqual(rz.namelist[0], b'file_0')
                    self.assertEqual(rz.namelist[-1], b'file_99999')

    async def test_one_big_file(self):
        for chunk_size in ZIP64_CHUNK_SIZES:
            with self.subTest(chunk_size=chunk_size):
                src = sources.LocalFileSourceSync(
                    './samples/zip64_one_big_file.zip',
                    chunk_size=chunk_size,
                )

                async with RemoteZip(src) as rz:
                    self.assertIsInstance(rz.eocd, Zip64EOCD, "没有获取 Zip64EOCD")
                    self.assertEqual(
                        rz.original_size(b'big_4gb'),
                        4 * 1024 * 1024 * 1024,
                    )
