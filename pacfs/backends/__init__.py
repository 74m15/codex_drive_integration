"""Backend interface. Paths are absolute within the backend's namespace."""

from typing import Protocol, TypedDict


BACKEND_METHODS = ("stat", "list", "read", "write", "mkdir", "remove", "rename")


class Entry(TypedDict):
    name: str
    kind: str
    size: int | None
    version: str | None


class ConflictError(OSError):
    """A requested write would overwrite a different revision."""


class Backend(Protocol):
    async def stat(self, path: str) -> Entry: ...
    async def list(self, path: str) -> list[Entry]: ...
    async def read(self, path: str) -> bytes: ...
    async def write(self, path: str, data: bytes, *, version=None, create_only=False) -> Entry: ...
    async def mkdir(self, path: str) -> Entry: ...
    async def remove(self, path: str) -> None: ...
    async def rename(self, source: str, target: str) -> None: ...
