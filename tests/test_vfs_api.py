import unittest
import zipfile
from pathlib import Path

from rtzip import RemoteZip, sources

samples = Path(__file__).parent.parent / 'samples'

CHUNK_SIZES = (1, 2, 7, 12, 13, 32, 64, 256, 1024, 2048, 8192)


class TestVFSApi(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        f = samples / 'multi-file-zip.zip'
        self.rz = await RemoteZip.open(sources.LocalFileSourceSync(f))

    async def test_multi_file_zip_chunk_sizes(self):
        """多文件 zip 在不同 chunk_size 下应保持一致。"""
        archive = samples / 'multi-file-zip.zip'

        with zipfile.ZipFile(archive) as zp:
            entries = [
                (info.filename.encode(), zp.read(info))
                for info in zp.infolist()
                if not info.is_dir()
            ]
            expected_names = sorted(i.filename.encode() for i in zp.infolist())

        for chunk_size in CHUNK_SIZES:
            with self.subTest(chunk_size=chunk_size):
                async with RemoteZip(
                        sources.LocalFileSourceSync(
                            archive,
                            chunk_size=chunk_size,
                        ),
                ) as rz:
                    self.assertListEqual(
                        sorted(rz.namelist),
                        expected_names,
                    )

                    for name, content in entries:
                        with self.subTest(filename=name, chunk_size=chunk_size):
                            self.assertEqual(await rz.read(name), content)

    async def test_multi_file_zip(self):
        rz = self.rz

        self.assertListEqual(
            list(sorted(rz.listdir(b'/'))),
            list(sorted([
                b'dir1',
                b'1.bin',
                b'2.bin',
                b'3.bin',
                b'4.bin',
            ]))
        )

        self.assertListEqual(
            list(sorted(rz.listdir(b'/dir1'))),
            list(sorted([
                b'subdir',
                b'1.bin',
                b'2.bin',
                b'3.bin',
                b'4.bin',
            ]))
        )

        self.assertListEqual(
            list(sorted(rz.rglob(b'*.bin'))),
            list(sorted(
                [
                    b'1.bin', b'2.bin', b'3.bin', b'4.bin',
                    b'dir1/1.bin', b'dir1/2.bin', b'dir1/3.bin', b'dir1/4.bin',
                    b'dir1/subdir/file.bin'
                ]
            ))
        )
