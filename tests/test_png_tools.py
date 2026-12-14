import io
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(root)] + sys.path):
    tool = runpy.run_path(str(root / "oai-png"))
png = tool["png_pack"]


def encoded(data):
    return b"".join(png.packed_blocks(io.BytesIO(data), len(data)))


class PngTests(unittest.TestCase):
    def test_round_trip(self):
        for size in (0, 1, png.BLOCK, png.BLOCK + 1):
            data = b"x" * size
            stream = encoded(data)
            self.assertEqual(len(stream), png.packed_size(size))
            output = io.BytesIO()
            png.unpack(io.BytesIO(stream), output)
            self.assertEqual(output.getvalue(), data)

    def test_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"

            def get(data, unpack=True):
                with patch.dict(tool["download"].__globals__, {
                    "request": lambda *_: io.BytesIO(data)
                }):
                    tool["download"]("dummy", {"id": "file-x", "filename": "a.png",
                                               "bytes": len(data)}, dest, unpack)

            valid = encoded(b"hello")
            for invalid in (png.PIXEL, valid[:-1], valid.replace(b"hello", b"world")):
                with self.assertRaises(ValueError):
                    get(invalid)
                self.assertFalse(dest.exists())
            damaged = bytearray(png.PIXEL)
            damaged[41] ^= 1  # Flip a byte inside IDAT.
            for unpack in (True, False):
                with self.assertRaisesRegex(ValueError, "CRC mismatch"):
                    get(damaged, unpack)
                self.assertFalse(dest.exists())
            get(png.PIXEL, False)
            self.assertEqual(dest.read_bytes(), png.PIXEL)
            dest.unlink()
            get(valid)
            with self.assertRaises(SystemExit):
                get(encoded(b"other"))
            self.assertEqual(dest.read_bytes(), b"hello")
            self.assertEqual(list(Path(tmp).iterdir()), [dest])
