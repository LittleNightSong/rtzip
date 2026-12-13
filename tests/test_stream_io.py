import unittest

from rtzip.stream_io import StreamIO


async def make_stream(chunks):
    for chunk in chunks:
        yield chunk


class StreamIOTest(unittest.IsolatedAsyncioTestCase):
    async def test_read_exactly_across_chunks(self):
        io = StreamIO(make_stream([b'ab', b'', b'cd', b'ef']))

        self.assertEqual(await io.read_exactly(4), b'abcd')
        self.assertEqual(await io.read_exactly(2), b'ef')

    async def test_read_all_keeps_last_byte(self):
        io = StreamIO(make_stream([b'ab', b'', b'cd']))

        self.assertEqual(await io.read(), b'abcd')

    async def test_stream_elapsed_after_partial_read(self):
        io = StreamIO(make_stream([b'abcd', b'ef', b'gh']))

        self.assertEqual(await io.read_exactly(3), b'abc')
        rest = b''.join([chunk async for chunk in io.stream_elapsed()])

        self.assertEqual(rest, b'defgh')

    async def test_read_exactly_raises_on_eof(self):
        io = StreamIO(make_stream([b'ab', b'']))

        with self.assertRaises(EOFError):
            await io.read_exactly(3)
