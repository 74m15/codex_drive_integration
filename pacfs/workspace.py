"""Stage a mount into an ordinary Python workspace for existing programs."""
from dataclasses import dataclass
from hashlib import sha256

from .backends import ConflictError
from .backends.local import LocalBackend
from .paths import absolute, segments


def _join(root, suffix):
    return absolute(segments(root) + segments(suffix))


def _digest(data):
    return sha256(data).digest()


@dataclass(frozen=True)
class _File:
    digest: bytes
    version: str | None


class Workspace:
    """An explicit snapshot with a publish operation for edits and new files."""

    def __init__(self, fs, source, local):
        self.fs = fs
        self.source = source
        self.local = local
        self._files = {}
        self._directories = set()

    @classmethod
    async def checkout(cls, fs, source, directory):
        local = LocalBackend(directory)
        if await local.list("/"):
            raise FileExistsError("Workspace directory must be empty")
        result = cls(fs, source, local)
        prefix = segments(source)
        async for path, entry in fs.walk(source):
            relative = absolute(segments(path)[len(prefix):])
            if entry["kind"] == "directory":
                await local.mkdir(relative)
                result._directories.add(relative)
            else:
                contents = await fs.read(path)
                current = await fs.stat(path)
                if entry["version"] is not None and current["version"] != entry["version"]:
                    raise ConflictError(path)
                await local.write(relative, contents, create_only=True)
                result._files[relative] = _File(_digest(contents), current["version"])
        return result

    async def publish(self):
        """Upload changed and new files. Deletions remain explicit VFS operations."""
        todo = ["/"]
        updated = []
        while todo:
            directory = todo.pop()
            for entry in await self.local.list(directory):
                relative = _join(directory, "/" + entry["name"])
                target = _join(self.source, relative)
                if entry["kind"] == "directory":
                    if relative not in self._directories:
                        await self.fs.mkdir(target)
                        self._directories.add(relative)
                    todo.append(relative)
                    continue
                contents = await self.local.read(relative)
                digest = _digest(contents)
                previous = self._files.get(relative)
                if previous is not None and digest == previous.digest:
                    continue
                if previous is not None and previous.version is None:
                    raise NotImplementedError("Workspace publish requires conditional writes for existing files")
                current = await self.fs.write(target, contents, create_only=previous is None,
                                              version=previous.version if previous else None)
                self._files[relative] = _File(digest, current["version"])
                updated.append(target)
        return updated
