from os import PathLike
from pathlib import Path
from typing import BinaryIO

Source = bytes | bytearray | memoryview | str | PathLike[str] | BinaryIO
Destination = str | PathLike[str] | BinaryIO


def read_source(source: Source) -> bytes:
    if isinstance(source, (str, PathLike)):
        return Path(source).read_bytes()
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source)
    data = source.read()
    if not isinstance(data, bytes):
        raise TypeError("Expected a binary stream")
    return data


def write_destination(data: bytes, destination: Destination | None) -> bytes | None:
    if destination is None:
        return data
    if isinstance(destination, (str, PathLike)):
        Path(destination).write_bytes(data)
    else:
        remaining = memoryview(data)
        while remaining:
            written = destination.write(remaining)
            if written is None or written <= 0:
                raise OSError("Could not write file contents to stream")
            remaining = remaining[written:]
    return None
