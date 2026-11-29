import unittest
from pathlib import Path

from rtzip import RemoteZip, sources

samples = Path(__file__).parent.parent / 'samples'


class TestVFSApi(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        f = samples / 'multi-file-zip.zip'
        self.rz = await RemoteZip.open(sources.LocalFileSourceSync(f))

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
