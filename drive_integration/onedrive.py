from urllib.parse import quote

from ._files import Destination, Source, read_source, write_destination
from ._http import Client, DriveError

_DRIVE = "/v1.0/me/drive"
_CHUNK_SIZE = 10 * 320 * 1024
_SIMPLE_UPLOAD_LIMIT = 10 * 1024 * 1024


class OneDrive(Client):
    """Microsoft Graph client for the signed-in user's default OneDrive."""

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
                          content_type="application/octet-stream", conflict_behavior="fail"):
        path = self._item(parent_id) + ":/" + quote(name, safe="") + ":"
        data = read_source(source)
        if len(data) <= _SIMPLE_UPLOAD_LIMIT:
            result = await self._request(
                "PUT", path + "/content",
                params={"@microsoft.graph.conflictBehavior": conflict_behavior},
                body=data, content_type=content_type,
            )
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
            if result.status in (200, 201):
                return result.json()
        raise DriveError(202, "OneDrive did not finalize the upload session")

    async def read_file(self, item_id, destination: Destination | None = None):
        # Graph /content redirects. Fetch the preauthenticated URL directly so
        # browser CORS checks do not encounter an authenticated redirect.
        item = await self.get_metadata(item_id)
        download_url = item.get("@microsoft.graph.downloadUrl")
        if not download_url:
            raise ValueError("OneDrive item does not provide a file download URL")
        result = await self._request("GET", download_url, authenticate=False)
        return write_destination(result.body, destination)

    async def delete_file(self, item_id):
        """Send a OneDrive item to the recycle bin."""
        await self._request("DELETE", self._item(item_id))

    async def move(self, item_id, parent_id):
        if parent_id == "root":
            parent_id = (await self.get_metadata("root"))["id"]
        return await self.update_metadata(item_id, {"parentReference": {"id": parent_id}})

    async def get_metadata(self, item_id):
        return (await self._request("GET", self._item(item_id))).json()

    async def update_metadata(self, item_id, changes):
        return (await self._request("PATCH", self._item(item_id), payload=dict(changes))).json()

    async def _list(self, path):
        while path:
            page = (await self._request("GET", path)).json()
            for item in page.get("value", []):
                yield item
            path = page.get("@odata.nextLink")

    def list_children(self, parent_id="root"):
        return self._list(self._item(parent_id) + "/children")

    def search(self, text, *, parent_id=None):
        query = quote(text.replace("'", "''"), safe="")
        return self._list(self._item(parent_id or "root") + f"/search(q='{query}')")
