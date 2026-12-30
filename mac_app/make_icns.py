#!/usr/bin/env python3
"""Pack an iconset directory into a modern PNG-based macOS .icns file."""

import struct
import sys
from pathlib import Path


CHUNK_TYPES = (
    ("icon_16x16.png", b"icp4"),
    ("icon_16x16@2x.png", b"ic11"),
    ("icon_32x32.png", b"icp5"),
    ("icon_32x32@2x.png", b"ic12"),
    ("icon_128x128.png", b"ic07"),
    ("icon_128x128@2x.png", b"ic13"),
    ("icon_256x256.png", b"ic08"),
    ("icon_256x256@2x.png", b"ic14"),
    ("icon_512x512.png", b"ic09"),
    ("icon_512x512@2x.png", b"ic10"),
)


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: make_icns.py <iconset-dir> <output.icns>")
    iconset = Path(sys.argv[1])
    output = Path(sys.argv[2])
    chunks = []
    for filename, chunk_type in CHUNK_TYPES:
        data = (iconset / filename).read_bytes()
        chunks.append(chunk_type + struct.pack(">I", len(data) + 8) + data)
    payload = b"".join(chunks)
    output.write_bytes(b"icns" + struct.pack(">I", len(payload) + 8) + payload)


if __name__ == "__main__":
    main()
