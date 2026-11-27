from urllib.parse import quote

from ._files import Destination, Source, read_source, write_destination
from ._http import Client, DriveError
from ._progress import ProgressCallback, notify

_DRIVE = "/v1.0/me/drive"
_CHUNK_SIZE = 10 * 320 * 1024
_SIMPLE_UPLOAD_LIMIT = 10 * 1024 * 1024


class OneDrive(Client):
    """Microsoft Graph client for the signed-in user's default OneDrive."""

    provider = "microsoft"
    base_url = "https://graph.microsoft.com"

    @staticmethod
    def _item(item_id):
        if item_id == "root":
            return _DRIVE + "/root"
        return _DRIVE + "/items/" + quote(item_id, safe="")

    async def create_folder(self, name, parent_id="root", *, conflict_behavior="fail"):
        result = await self._request(
            "POST", self._item(parent_id) + "/children",
            payload={"name": name, "folder": {},
                     "@microsoft.graph.conflictBehavior": conflict_behavior},
        )
        return result.json()

    async def create_file(self, name, source: Source, parent_id="root", *,
                          content_type="application/octet-stream", conflict_behavior="fail",
                          on_progress: ProgressCallback | None = None):
        path = self._item(parent_id) + ":/" + quote(name, safe="") + ":"
        return await self._upload(path, read_source(source), content_type, conflict_behavior, on_progress)

    async def write_file(self, item_id, source: Source, *,
                         content_type="application/octet-stream",
                          on_progress: ProgressCallback | None = None):
        """Replace the contents of an existing file by ID."""
        return await self._upload(self._item(item_id), read_source(source),
                                  content_type, "replace", on_progress)

    async def _upload(self, path, data, content_type, conflict_behavior, on_progress):
        await notify(on_progress, "upload", 0, len(data))
        if len(data) <= _SIMPLE_UPLOAD_LIMIT:
            result = await self._request(
                "PUT", path + "/content",
                params={"@microsoft.graph.conflictBehavior": conflict_behavior},
                body=data, content_type=content_type,
            )
            await notify(on_progress, "upload", len(data), len(data))
            return result.json()

        session = await self._request(
            "POST", path + "/createUploadSession",
            payload={"item": {"@microsoft.graph.conflictBehavior": conflict_behavior}},
        )
        upload_url = session.json()["uploadUrl"]
        for start in range(0, len(data), _CHUNK_SIZE):
            chunk = data[start:start + _CHUNK_SIZE]
            end = start + len(chunk) - 1
            result = await self._request(
                "PUT", upload_url, authenticate=False, body=chunk,
                content_type="application/octet-stream",
                headers={"Content-Range": f"bytes {start}-{end}/{len(data)}"},
            )
            await notify(on_progress, "upload", end + 1, len(data))
            if result.status in (200, 201):
                return result.json()
        raise DriveError(202, "OneDrive did not finalize the upload session")

    async def read_file(self, item_id, destination: Destination | None = None, *,
                        on_progress: ProgressCallback | None = None):
        # Graph /content redirects. Fetch the preauthenticated URL directly so
        # browser CORS checks do not encounter an authenticated redirect.
        item = await self.get_metadata(item_id)
        download_url = item.get("@microsoft.graph.downloadUrl")
        if not download_url:
            raise ValueError("OneDrive item does not provide a file download URL")
        result = await self._request("GET", download_url, authenticate=False,
                                     download_progress=on_progress)
        return write_destination(result.body, destination)

    async def delete_file(self, item_id):
        """Send a OneDrive item to the recycle bin."""
        await self._request("DELETE", self._item(item_id))

    async def delete_folder(self, folder_id):
        """Send a folder and its contents to the recycle bin."""
        if "folder" not in await self.get_metadata(folder_id):
            raise ValueError("Expected a OneDrive folder")
        await self.delete_file(folder_id)

    async def move(self, item_id, parent_id):
        if parent_id == "root":
            parent_id = (await self.get_metadata("root"))["id"]
        return await self.update_metadata(item_id, {"parentReference": {"id": parent_id}})

    async def get_metadata(self, item_id):
        return (await self._request("GET", self._item(item_id))).json()

    async def update_metadata(self, item_id, changes):
        return (await self._request("PATCH", self._item(item_id), payload=dict(changes))).json()

    async def _list(self, path, on_progress, item_type=None):
        completed = 0
        while path:
            page = (await self._request("GET", path)).json()
            items = [item for item in page.get("value", []) if item_type is None or item_type in item]
            path = page.get("@odata.nextLink")
            completed += len(items)
            await notify(on_progress, "list", completed, None if path else completed)
            for item in items:
                yield item

    def list_children(self, parent_id="root", *, on_progress: ProgressCallback | None = None):
        return self._list(self._item(parent_id) + "/children", on_progress)

    def read_folder(self, folder_id="root", *, on_progress: ProgressCallback | None = None):
        """Iterate over the folder's direct children."""
        return self.list_children(folder_id, on_progress=on_progress)

    def search(self, text, *, parent_id=None, item_type=None,
               on_progress: ProgressCallback | None = None):
        if item_type not in (None, "file", "folder"):
            raise ValueError("item_type must be 'file', 'folder', or None")
        query = quote(text.replace("'", "''"), safe="")
        return self._list(self._item(parent_id or "root") + f"/search(q='{query}')",
                          on_progress, item_type)
