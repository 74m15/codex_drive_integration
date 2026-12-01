"""Open file state owned by the service."""
from base64 import b64decode, b64encode
from contextlib import aclosing
from dataclasses import dataclass
from errno import EBADF
from tempfile import TemporaryFile

from ..streams import CHUNK_SIZE, source_chunks

# A round trip fits in the projection's shared response buffer.
FILE_BLOCK = 128 * 1024


@dataclass(frozen=True)
class Mode:
    kind: str
    update: bool

    @property
    def readable(self):
        return self.kind == "r" or self.update

    @property
    def writable(self):
        return self.kind != "r" or self.update


def file_mode(mode):
    if (not isinstance(mode, str) or not mode or set(mode) - set("rwxa+bt")
            or len(set(mode)) != len(mode) or ("b" in mode and "t" in mode)):
        raise ValueError(f"Invalid file mode: {mode!r}")
    kinds = [kind for kind in mode if kind in "rwxa"]
    if len(kinds) != 1:
        raise ValueError(f"Invalid file mode: {mode!r}")
    return Mode(kinds[0], "+" in mode)


class OpenFile:
    def __init__(self, path, mode, entry, stream=None):
        self.path = path
        self.mode = mode
        self.version = entry["version"] if entry else None
        self.create_only = entry is None
        self.size = (entry["size"] if entry else 0) if mode.kind not in ("w", "x") else 0
        self.dirty = mode.kind in ("w", "x") or entry is None
        self.stream = stream
        self.source = None
        self.loaded = 0

    @classmethod
    async def open(cls, fs, path, mode):
        try:
            entry = await (fs.stat(path) if mode.writable else fs.stat_metadata(path))
        except FileNotFoundError:
            if mode.kind == "r":
                raise
            entry = None
        if entry and entry["kind"] == "directory":
            raise IsADirectoryError(path)
        if entry and mode.kind == "x":
            raise FileExistsError(path)
        if not mode.writable:
            return cls(path, mode, entry, await fs.open_reader(path))

        result = cls(path, mode, entry, TemporaryFile())
        try:
            if entry is not None and mode.kind in ("r", "a"):
                async with aclosing(fs.iter_read(path)) as chunks:
                    async for chunk in chunks:
                        result.stream.write(chunk)
                result.size = result.stream.tell()
            return result
        except BaseException:
            await result.dispose()
            raise

    async def read_at(self, fs, offset, length):
        if not self.mode.readable:
            raise OSError(EBADF, "File is not open for reading")
        if type(offset) is not int or type(length) is not int or offset < 0 or not 0 <= length <= FILE_BLOCK:
            raise ValueError("Invalid read interval")
        if not length:
            return {"data_b64": ""}
        if self.stream is None:
            self.stream = TemporaryFile()
            self.source = fs.iter_read(self.path)
        if self.source is not None:
            self.stream.seek(self.loaded)
            while self.loaded < offset + length:
                chunk = await anext(self.source, b"")
                if not chunk:
                    await self.source.aclose()
                    self.source = None
                    self.size = self.loaded
                    break
                self.loaded += self.stream.write(chunk)
        self.stream.seek(offset)
        return {"data_b64": b64encode(self.stream.read(length)).decode("ascii")}

    def write_at(self, offset, data_b64):
        if not self.mode.writable:
            raise OSError(EBADF, "File is not open for writing")
        if type(offset) is not int or offset < 0 or len(data_b64) > ((FILE_BLOCK + 2) // 3) * 4:
            raise ValueError("Invalid write interval")
        data = b64decode(data_b64, validate=True)
        if len(data) > FILE_BLOCK:
            raise ValueError("Write block is too large")
        if self.mode.kind == "a":
            offset = self.size
        self.stream.seek(offset)
        written = self.stream.write(data)
        self.dirty |= bool(written)
        self.size = max(self.size, offset + written)
        return {"written": written, "offset": offset + written}

    def truncate(self, size):
        if not self.mode.writable:
            raise OSError(EBADF, "File is not open for writing")
        if type(size) is not int or size < 0:
            raise ValueError("Invalid truncate size")
        self.stream.truncate(size)
        self.size = size
        self.dirty = True
        return size

    async def commit(self, fs):
        if self.dirty:
            self.stream.seek(0)
            await fs.write_chunks(self.path, source_chunks(self.stream, CHUNK_SIZE),
                                  version=self.version, create_only=self.create_only)

    async def dispose(self):
        if self.source is not None:
            await self.source.aclose()
        if self.stream is not None:
            self.stream.close()
