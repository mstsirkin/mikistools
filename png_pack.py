#!/usr/bin/env python3
"""Pack a file into a one-pixel PNG or recover it without interpreting the data."""
import argparse
import base64
import os
from pathlib import Path
import struct
import sys
import tempfile
import zlib

PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8"
    "AAQUBAScY42YAAAAASUVORK5CYII="
)
BLOCK = 1024 * 1024


def chunk(tag, data):
    crc = zlib.crc32(data, zlib.crc32(tag))
    return struct.pack(">I4s", len(data), tag) + data + struct.pack(">I", crc)


def packed_size(size):
    return len(PIXEL) + size + 12 * max(1, (size + BLOCK - 1) // BLOCK)


def packed_blocks(src, size):
    yield PIXEL[:-12]
    # An empty file still needs one payload chunk.
    while True:
        data = read_exact(src, min(size, BLOCK))
        yield chunk(b"ziPa", data)
        size -= len(data)
        if not size:
            break
    yield PIXEL[-12:]


def pack(src, out):
    for block in packed_blocks(src, os.fstat(src.fileno()).st_size):
        out.write(block)


def read_exact(src, size):
    data = src.read(size)
    if len(data) != size:
        raise ValueError("Truncated input.")
    return data


def read_png(src, out, *, extract):
    """Validate each chunk while copying the PNG or just its payload."""
    signature = read_exact(src, 8)
    if signature != PIXEL[:8]:
        raise ValueError("Invalid PNG signature.")
    if not extract:
        out.write(signature)
    found = False
    while True:
        header = read_exact(src, 8)
        size, tag = struct.unpack(">I4s", header)
        if not extract:
            out.write(header)
        if size > 0x7fffffff or (tag == b"IEND" and size):
            raise ValueError("Invalid PNG chunk size.")
        crc = zlib.crc32(tag)
        while size:
            data = read_exact(src, min(size, BLOCK))
            crc = zlib.crc32(data, crc)
            if not extract or tag == b"ziPa":
                out.write(data)
            size -= len(data)
        stored = read_exact(src, 4)
        if struct.unpack(">I", stored)[0] != crc:
            raise ValueError("PNG CRC mismatch.")
        if not extract:
            out.write(stored)
        if tag == b"ziPa":
            found = True
        if tag == b"IEND":
            if src.read(1):
                raise ValueError("Unexpected data after PNG end.")
            if extract and not found:
                raise ValueError("No packed file found.")
            return


def unpack(src, out):
    read_png(src, out, extract=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pack", "unpack"])
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="new file to create")
    args = parser.parse_args()
    src = args.source
    packing = args.action == "pack"
    if not src.is_file():
        parser.error(f"Expected a regular file: {src}")
    if not packing and not args.output and src.suffix.lower() != ".png":
        parser.error("Use -o for a source without a .png extension.")
    dest = args.output or (Path(str(src) + ".png") if packing else src.with_suffix(""))
    if os.path.lexists(dest):
        parser.error(f"{dest} already exists. Choose another path with -o.")
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder) / "output"
        with src.open("rb") as inp, tmp.open("xb") as out:
            (pack if packing else unpack)(inp, out)
        os.link(tmp, dest)
    print(f"Saved {dest}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        sys.exit(str(e))
