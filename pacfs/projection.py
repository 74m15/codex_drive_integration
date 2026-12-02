"""Path-scoped Python I/O fallback for a JSPI-capable Pyodide worker."""
import builtins
import errno
import io
import json
import os
import shutil
import stat
from base64 import b64decode, b64encode

from .backends import ConflictError
from .service.browser import raise_remote
from .service.files import file_mode

_projections = {}
_original = {}
_virtual_cwd = None


def _request(peer, method, params):
    from pyodide.ffi import can_run_sync, run_sync

    async def exchange():
        return json.loads(await peer.exchangeJSON(json.dumps({
            "jsonrpc": "2.0", "id": "projection", "method": "projection." + method, "params": params,
        })))

    if not can_run_sync():
        raise RuntimeError("Projected Python I/O requires runPythonAsync with JSPI")
    response = run_sync(exchange())
    if "error" in response:
        raise_remote(response["error"])
    return response["result"]


class ProjectedFile(io.RawIOBase):
    def __init__(self, projection, path, mode):
        super().__init__()
        self.projection = projection
        self.mode = mode
        self._flags = file_mode(mode)
        self.name = path
        result = projection.call("open_file", path=path, mode=mode)
        self.handle = result["handle"]
        self.block_size = result["block_size"]
        self.position = (result["size"] or 0) if self._flags.kind == "a" else 0
        projection.handles.add(self.handle)

    def readable(self):
        return self._flags.readable

    def writable(self):
        return self._flags.writable

    def seekable(self):
        return True

    def tell(self):
        return self.seek(0, os.SEEK_CUR)

    def seek(self, offset, whence=os.SEEK_SET):
        self._checkClosed()
        if whence == os.SEEK_SET:
            position = offset
        elif whence == os.SEEK_CUR:
            position = self.position + offset
        elif whence == os.SEEK_END:
            size = self.projection.call("size", handle=self.handle)
            if size is None:
                raise OSError(errno.ESPIPE, "Size is unavailable")
            position = size + offset
        else:
            raise ValueError("Invalid seek origin")
        if type(position) is not int or position < 0:
            raise ValueError("Invalid seek position")
        self.position = position
        return position

    def readinto(self, buffer):
        self._checkClosed()
        if not self.readable():
            raise io.UnsupportedOperation("read")
        view = memoryview(buffer).cast("B")
        result = self.projection.call("read_at", handle=self.handle, offset=self.position,
                                      length=min(len(view), self.block_size))
        data = b64decode(result["data_b64"])
        view[:len(data)] = data
        self.position += len(data)
        return len(data)

    def write(self, buffer):
        self._checkClosed()
        if not self.writable():
            raise io.UnsupportedOperation("write")
        data = memoryview(buffer).cast("B")[:self.block_size]
        if not data:
            return 0
        result = self.projection.call("write_at", handle=self.handle, offset=self.position,
                                      data_b64=b64encode(data).decode())
        self.position = result["offset"]
        return result["written"]

    def truncate(self, size=None):
        self._checkClosed()
        if not self.writable():
            raise io.UnsupportedOperation("truncate")
        return self.projection.call("truncate", handle=self.handle,
                                    size=self.position if size is None else size)

    def close(self):
        if self.closed:
            return
        if hasattr(self, "handle"):
            try:
                self.projection.call("close_file", handle=self.handle)
            except (ConflictError, FileExistsError, PermissionError):
                try:
                    self.projection.call("abort_file", handle=self.handle)
                except (OSError, RuntimeError):
                    pass
                self.projection.handles.discard(self.handle)
                super().close()
                raise
            self.projection.handles.discard(self.handle)
        super().close()


class Projection:
    def __init__(self, peer, path):
        self.peer = peer
        self.path = path
        self.handles = set()

    def call(self, operation, **params):
        return _request(self.peer, operation, params)

    def close(self):
        global _virtual_cwd
        if _projections.get(self.path) is not self:
            return
        if self.handles:
            raise OSError(errno.EBUSY, "Projection has open files")
        if _virtual_cwd is not None and _dispatch(_virtual_cwd)[0] is self:
            _virtual_cwd = None
        del _projections[self.path]
        if not _projections:
            for (module, attribute), original in _original.items():
                setattr(module, attribute, original)
            _original.clear()


def _dispatch(path, *, dir_fd=None):
    if not isinstance(path, (str, bytes, os.PathLike)):
        return None, path
    path = os.fspath(path)
    text = os.fsdecode(path)
    if not text or (dir_fd is not None and not os.path.isabs(text)):
        return None, path
    absolute = os.path.abspath(text)
    for root in sorted(_projections, key=len, reverse=True):
        if absolute == root or absolute.startswith(root + "/"):
            return _projections[root], absolute[len(root):] or "/"
    if _virtual_cwd is not None and not os.path.isabs(text):
        # A relative path that leaves the projection must reach the native
        # operation as an absolute path, since the native cwd is independent.
        path = os.fsencode(absolute) if isinstance(path, bytes) else absolute
    return None, path


def _chdir(path):
    global _virtual_cwd
    projection, resolved = _dispatch(path)
    if projection is None:
        _original[os, "chdir"](resolved)
        _virtual_cwd = None
        return
    if projection.call("stat", path=resolved)["kind"] != "directory":
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), path)
    _virtual_cwd = projection.path + resolved.rstrip("/")


def _getcwd():
    return _virtual_cwd if _virtual_cwd is not None else _original[os, "getcwd"]()


def _getcwdb():
    return os.fsencode(_virtual_cwd) if _virtual_cwd is not None else _original[os, "getcwdb"]()


def _open(module):
    def open_file(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None,
                  closefd=True, opener=None):
        projection, resolved = _dispatch(file)
        if not projection:
            return _original[module, "open"](resolved, mode, buffering, encoding, errors, newline, closefd, opener)
        if not closefd or opener is not None:
            raise ValueError("A projected file uses the service opener")
        flags = file_mode(mode)
        binary = "b" in mode
        if binary and (encoding is not None or errors is not None or newline is not None):
            raise ValueError("Text parameters require a text mode")
        if buffering == 0 and not binary:
            raise ValueError("Unbuffered streams must be binary")
        raw = ProjectedFile(projection, resolved, mode)
        if buffering == 0:
            return raw
        size = buffering if buffering > 1 else io.DEFAULT_BUFFER_SIZE
        if flags.update:
            buffer = io.BufferedRandom(raw, size)
        elif flags.writable:
            buffer = io.BufferedWriter(raw, size)
        else:
            buffer = io.BufferedReader(raw, size)
        return buffer if binary else io.TextIOWrapper(buffer, encoding=encoding, errors=errors,
                                                      newline=newline, line_buffering=buffering == 1)
    return open_file


def _stat(projection, path, entry):
    directory = entry["kind"] == "directory"
    mode = stat.S_IFDIR | 0o755 if directory else stat.S_IFREG | 0o644
    inode = hash((projection.path, path)) & 0x7fff_ffff
    return os.stat_result((mode, inode, 1, 1, 0, 0, entry["size"] or 0, 0, 0, 0))


class _DirEntry:
    def __init__(self, name, path, metadata):
        self.name = name
        self.path = path
        self.metadata = metadata

    def __fspath__(self):
        return self.path

    def is_dir(self, *, follow_symlinks=True):
        return self.metadata["kind"] == "directory"

    def is_file(self, *, follow_symlinks=True):
        return self.metadata["kind"] == "file"

    def is_symlink(self):
        return False

    def stat(self, *, follow_symlinks=True):
        return _os_path("stat")(self.path)

    def inode(self):
        return self.stat().st_ino


class _Scandir:
    def __init__(self, entries):
        self.entries = iter(entries)

    def __iter__(self):
        return self

    def __next__(self):
        return next(self.entries)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.entries = iter(())


def _os_path(method):
    def call(path=".", *args, **kwargs):
        if _virtual_cwd is not None and path is None and method in ("listdir", "scandir"):
            path = "."
        dir_fd = kwargs.get("dir_fd")
        projection, resolved = _dispatch(path, dir_fd=dir_fd)
        if not projection:
            return _original[os, method](resolved, *args, **kwargs)
        if dir_fd is not None:
            raise NotImplementedError("Projected paths do not support dir_fd")
        if method in ("stat", "lstat"):
            return _stat(projection, resolved, projection.call("stat", path=resolved))
        if method in ("listdir", "scandir"):
            items = projection.call("list", path=resolved)
            path = os.fspath(path)
            names = [item["name"] for item in items]
            if isinstance(path, bytes):
                names = [os.fsencode(name) for name in names]
            if method == "listdir":
                return names
            return _Scandir(_DirEntry(name, os.path.join(path, name), item) for name, item in zip(names, items))
        if method == "mkdir":
            return projection.call("mkdir", path=resolved)
        item = projection.call("stat", path=resolved)
        if method == "rmdir" and item["kind"] != "directory":
            raise NotADirectoryError(path)
        if method != "rmdir" and item["kind"] == "directory":
            raise IsADirectoryError(path)
        return projection.call("remove", path=resolved)
    return call


def _rename(source, target, *, src_dir_fd=None, dst_dir_fd=None):
    origin, old = _dispatch(source, dir_fd=src_dir_fd)
    destination, new = _dispatch(target, dir_fd=dst_dir_fd)
    if origin is None and destination is None:
        return _original[os, "rename"](old, new, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
    if origin is not destination:
        raise OSError(errno.EXDEV, "Cannot rename across projections")
    if src_dir_fd is not None or dst_dir_fd is not None:
        raise NotImplementedError("Projected paths do not support dir_fd")
    if old != new:
        origin.call("rename", source=old, target=new)


def _copymode(src, dst, *, follow_symlinks=True):
    projection, resolved = _dispatch(dst)
    if projection is None:
        return _original[shutil, "copymode"](src, resolved, follow_symlinks=follow_symlinks)
    # The VFS exposes synthetic modes. Validate the operands without calling
    # native chmod on a path that only exists in the projection.
    os.stat(src, follow_symlinks=follow_symlinks)
    projection.call("stat", path=resolved)


def mount_python(peer, path):
    from pyodide.ffi import can_run_sync

    if not can_run_sync():
        raise RuntimeError("A projected filesystem requires shared memory or JSPI")
    path = os.path.abspath(path)
    if path == "/" or path in _projections:
        raise ValueError("Invalid or already projected path")
    projection = Projection(peer, path)
    projection.call("stat", path="/")
    if not _projections:
        wrappers = {(module, "open"): _open(module) for module in (builtins, io)}
        wrappers.update({(os, name): _os_path(name) for name in
                         ("stat", "lstat", "listdir", "scandir", "mkdir", "rmdir", "unlink", "remove")})
        wrappers[os, "chdir"] = _chdir
        wrappers[os, "getcwd"] = _getcwd
        wrappers[os, "getcwdb"] = _getcwdb
        wrappers[os, "rename"] = _rename
        wrappers[shutil, "copymode"] = _copymode
        for (module, attribute), wrapper in wrappers.items():
            _original[module, attribute] = getattr(module, attribute)
            setattr(module, attribute, wrapper)
    _projections[path] = projection
    return projection
