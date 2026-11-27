from collections import deque
from urllib.parse import quote, unquote

from ._progress import notify


class AmbiguousPathError(ValueError):
    """Multiple items match one component of a path."""


def _segments(path):
    if not isinstance(path, str):
        raise TypeError("path must be a string")
    return (part for part in path.split("/") if part and part != ".")


def _encoded_name(name):
    return "%2E" * len(name) if name in (".", "..") else quote(name, safe="")


class Navigation:
    async def _child(self, parent_id, name):
        match = None
        async for item in self.list_children(parent_id):
            if self._same_name(item["name"], name):
                if match is not None:
                    raise AmbiguousPathError(f"Multiple children named {name!r} in {parent_id!r}")
                match = item
        return match

    def _same_name(self, actual, expected):
        return actual == expected

    async def _resolve(self, path, start_id, create):
        segments = _segments(path)
        item = await self.get_metadata("root" if path.startswith("/") else start_id)
        for segment in segments:
            if not self._is_folder(item):
                raise NotADirectoryError(item["name"])
            if segment == "..":
                parent = self._parent_id(item)
                if parent is not None:
                    item = await self.get_metadata(parent)
                continue
            name = unquote(segment)
            child = await self._child(item["id"], name)
            if child is None:
                if not create:
                    raise FileNotFoundError(path)
                child = await self.create_folder(name, item["id"])
            item = child
        if (create or path.endswith("/")) and not self._is_folder(item):
            raise NotADirectoryError(path)
        return item

    async def resolve_path(self, path, *, start_id="root"):
        """Return item metadata for an absolute or relative path."""
        return await self._resolve(path, start_id, False)

    async def ensure_folder(self, path, *, start_id="root"):
        """Return an existing folder or create missing path components."""
        return await self._resolve(path, start_id, True)

    async def get_path(self, item_id):
        """Return the absolute, percent-escaped path relative to the drive root."""
        root = await self.get_metadata("root")
        root_id = root["id"]
        parts = []
        seen = set()
        while item_id != root_id and item_id != "root":
            if item_id in seen:
                raise ValueError("Parent cycle")
            seen.add(item_id)
            item = await self.get_metadata(item_id)
            parts.append(_encoded_name(item["name"]))
            item_id = self._parent_id(item)
            if item_id is None:
                raise ValueError("Item is outside the drive root")
        return "/" + "/".join(reversed(parts))

    async def walk(self, parent_id="root", *, max_depth=None, on_progress=None):
        """Yield descendant metadata in breadth-first order, excluding the root."""
        if max_depth is not None and (
            isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0
        ):
            raise ValueError("max_depth must be a non-negative integer")
        folders = deque([(parent_id, 0)])
        seen = {parent_id}
        completed = 0
        while folders:
            folder_id, depth = folders.popleft()
            if max_depth is not None and depth >= max_depth:
                continue
            async for item in self.list_children(folder_id):
                item_id = item["id"]
                if item_id in seen:
                    continue
                seen.add(item_id)
                if self._is_folder(item):
                    folders.append((item_id, depth + 1))
                completed += 1
                await notify(on_progress, "walk", completed)
                yield item
        await notify(on_progress, "walk", completed, completed)


async def copy_between(source, item_id, destination, parent_id="root", *, name=None,
                       export_mime_type=None, on_progress=None):
    """Copy a file or folder between Google Drive and OneDrive."""
    if source.provider == destination.provider:
        raise ValueError("copy_between requires different providers")
    pending = deque([(await source.get_metadata(item_id), parent_id, name)])
    result = None
    completed = 0
    while pending:
        item, target, override = pending.popleft()
        target_name = item["name"] if override is None else override
        if source._is_folder(item):
            copied = await destination.create_folder(target_name, target)
            async for child in source.list_children(item["id"]):
                pending.append((child, copied["id"], None))
        else:
            mime_type = (item.get("file") or {}).get("mimeType") or item.get("mimeType")
            options = {}
            if source.provider == "google" and mime_type and mime_type.startswith("application/vnd.google-apps."):
                if not export_mime_type:
                    raise ValueError(f"Google native file {item['name']!r} requires export_mime_type")
                options["export_mime_type"] = export_mime_type
                mime_type = export_mime_type
            data = await source.read_file(item["id"], **options)
            copied = await destination.create_file(target_name, data, target,
                                                  content_type=mime_type or "application/octet-stream")
        if result is None:
            result = copied
        completed += 1
        await notify(on_progress, "copy", completed, None if pending else completed)
    return result
