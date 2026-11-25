import json
from urllib.parse import quote
from uuid import uuid4

from ._files import Destination, Source, read_source, write_destination
from ._http import Client, DriveError

FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
FILE_FIELDS = "id,name,mimeType,parents,size,description,properties,appProperties,createdTime,modifiedTime,webViewLink,trashed,shortcutDetails"


def _literal(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


class GoogleDrive(Client):
    """Google Drive v3 client. The user's My Drive root is named 'root'."""

    base_url = "https://www.googleapis.com"

    @staticmethod
    def _item(item_id):
        return "/drive/v3/files/" + quote(item_id, safe="")

    async def create_folder(self, name, parent_id="root"):
        result = await self._request(
            "POST", "/drive/v3/files", params={"fields": FILE_FIELDS},
            payload={"name": name, "mimeType": FOLDER_MIME_TYPE, "parents": [parent_id]},
        )
        return result.json()

    async def create_file(self, name, source: Source, parent_id="root", *,
                          content_type="application/octet-stream"):
        if "\r" in content_type or "\n" in content_type:
            raise ValueError("Invalid content type")
        data = read_source(source)
        metadata = {"name": name, "parents": [parent_id]}
        if len(data) > 5 * 1024 * 1024:
            return await self._upload_large(data, metadata, content_type)
        boundary = uuid4().hex
        while boundary.encode("ascii") in data:
            boundary = uuid4().hex
        metadata = json.dumps(metadata).encode("utf-8")
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + metadata
            + f"\r\n--{boundary}\r\nContent-Type: {content_type}\r\n\r\n".encode()
            + data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        result = await self._request(
            "POST", "/upload/drive/v3/files",
            params={"uploadType": "multipart", "fields": FILE_FIELDS},
            body=body, content_type=f"multipart/related; boundary={boundary}",
        )
        return result.json()

    async def _upload_large(self, data, metadata, content_type):
        session = await self._request(
            "POST", "/upload/drive/v3/files",
            params={"uploadType": "resumable", "fields": FILE_FIELDS},
            payload=metadata,
            headers={"X-Upload-Content-Type": content_type,
                     "X-Upload-Content-Length": str(len(data))},
        )
        upload_url = session.headers.get("location")
        if not upload_url:
            raise DriveError(session.status, "Google Drive did not expose the upload URL")
        result = await self._request(
            "PUT", upload_url, body=data, content_type=content_type,
            headers={"Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}"},
        )
        return result.json()

    async def read_file(self, item_id, destination: Destination | None = None, *,
                        export_mime_type=None):
        path = self._item(item_id)
        if export_mime_type:
            result = await self._request("GET", path + "/export",
                                         params={"mimeType": export_mime_type})
        else:
            result = await self._request("GET", path, params={"alt": "media"})
        return write_destination(result.body, destination)

    async def delete_file(self, item_id):
        """Permanently delete a Google Drive item."""
        await self._request("DELETE", self._item(item_id))

    async def move(self, item_id, parent_id):
        item = await self.get_metadata(item_id)
        if parent_id == "root":
            parent_id = (await self.get_metadata("root"))["id"]
        current = item.get("parents", [])
        if current == [parent_id]:
            return item
        params = {"fields": FILE_FIELDS}
        if parent_id not in current:
            params["addParents"] = parent_id
        previous = [parent for parent in current if parent != parent_id]
        if previous:
            params["removeParents"] = ",".join(previous)
        result = await self._request("PATCH", self._item(item_id), params=params, payload={})
        return result.json()

    async def get_metadata(self, item_id):
        result = await self._request("GET", self._item(item_id), params={"fields": FILE_FIELDS})
        return result.json()

    async def update_metadata(self, item_id, changes):
        result = await self._request("PATCH", self._item(item_id),
                                     params={"fields": FILE_FIELDS}, payload=dict(changes))
        return result.json()

    async def _list(self, query):
        params = {"q": query, "pageSize": 1000, "fields": f"nextPageToken,files({FILE_FIELDS})"}
        while True:
            page = (await self._request("GET", "/drive/v3/files", params=params)).json()
            for item in page.get("files", []):
                yield item
            token = page.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token

    def list_children(self, parent_id="root"):
        return self._list(f"trashed = false and {_literal(parent_id)} in parents")

    def search(self, text, *, parent_id=None):
        query = f"trashed = false and fullText contains {_literal(text)}"
        if parent_id is not None:
            query += f" and {_literal(parent_id)} in parents"
        return self._list(query)
