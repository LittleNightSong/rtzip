import tempfile
import unittest
from pathlib import Path

from rtzip import NotEnoughDataError
from rtzip.sources import LocalFileSourceSync


class LocalFileSourceTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_range_has_no_empty_chunk(self):
        """区间长度是 chunk_size 整数倍时，末尾不应产生空分块。"""
        data = b'0123456789abcdef'

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.bin'
            path.write_bytes(data)

            src = LocalFileSourceSync(path, chunk_size=5)
            chunks = [c async for c in src.read_range_stream_exactly(1, 10)]

        self.assertEqual(b''.join(chunks), data[1:11])
        self.assertTrue(all(chunks), '读取区间末尾不应产生空分块')

    async def test_empty_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.bin'
            path.write_bytes(b'abc')

            src = LocalFileSourceSync(path, chunk_size=2)
            chunks = [c async for c in src.read_range_stream_exactly(1, 0)]

        self.assertEqual(chunks, [])

    async def test_invalid_chunk_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.bin'
            path.write_bytes(b'abc')

            for chunk_size in (0, -1):
                with self.subTest(chunk_size=chunk_size):
                    with self.assertRaises(ValueError):
                        LocalFileSourceSync(path, chunk_size=chunk_size)

    async def test_truncated_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.bin'
            path.write_bytes(b'abc')

            src = LocalFileSourceSync(path, chunk_size=2)
            with self.assertRaises(NotEnoughDataError):
                [c async for c in src.read_range_stream_exactly(0, 5)]
