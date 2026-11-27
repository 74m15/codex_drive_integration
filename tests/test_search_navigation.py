import json
import unittest

from drive_integration import (
    AmbiguousPathError, FOLDER_MIME_TYPE, GoogleDrive, OneDrive, Response, copy_between,
)
from test_clients import ScriptedTransport, params, reply


def google_folder(item_id, name, parent_id=None):
    return {"id": item_id, "name": name, "mimeType": FOLDER_MIME_TYPE,
            "parents": [parent_id] if parent_id else []}


class SearchNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_google_metadata_only_search_with_expression_and_native_query(self):
        filtered = {"id": "1", "name": "invoice.pdf", "size": "2048",
                    "appProperties": {"category": "tax"}, "modifiedTime": "2026-03-02T12:00:00Z"}
        small = {**filtered, "id": "2", "size": "512"}
        transport = ScriptedTransport(
            reply({"files": [small], "nextPageToken": "next"}),
            reply({"files": [filtered]}),
            reply({"files": [filtered]}),
        )
        google = GoogleDrive(lambda _: "token", transport=transport)
        expression = {"and": [
            {"field": "appProperties.category", "op": "eq", "value": "tax"},
            {"not": {"field": "name", "op": "starts_with", "value": "draft"}},
        ]}
        matches = google.search(filters={"min_size": 1024, "modified_after": "2026-03-01T00:00:00Z"},
                                expression=expression)
        self.assertEqual([item async for item in matches], [filtered])
        self.assertIn("modifiedTime > '2026-03-01T00:00:00Z'", params(transport.calls[0])["q"][0])
        self.assertEqual(params(transport.calls[1])["pageToken"], ["next"])
        query = "appProperties has { key='category' and value='tax' }"
        self.assertEqual([item async for item in google.search_native(query)], [filtered])
        self.assertEqual(params(transport.calls[2])["q"], [query])

    async def test_search_validation_and_onedrive_recursive_scope(self):
        folder = {"id": "dir", "name": "Archive", "folder": {}}
        document = {"id": "pdf", "name": "Invoice.pdf", "file": {"mimeType": "application/pdf"}}
        transport = ScriptedTransport(reply({"value": [folder]}), reply({"value": [document]}))
        one = OneDrive(lambda _: "token", transport=transport)

        async def predicate(item):
            return item["id"] == "pdf"

        with self.assertRaises(ValueError):
            one.search()
        with self.assertRaises(ValueError):
            one.search(filters={})
        with self.assertRaises(ValueError):
            one.search(expression={"or": []})
        self.assertEqual(transport.calls, [])
        matches = one.search("invoice", recursive=True, item_type="file", predicate=predicate,
                             filters={"mime_type": "application/pdf"})
        self.assertEqual([item async for item in matches], [document])
        self.assertTrue(transport.calls[0][1].endswith("/root/children"))
        self.assertTrue(transport.calls[1][1].endswith("/items/dir/children"))

    async def test_path_round_trip_and_ensure_folder(self):
        root = google_folder("root-id", "root")
        folder = google_folder("a", "A/B", "root-id")
        child = google_folder("b", "new", "a")
        transport = ScriptedTransport(
            reply(root), reply(folder), reply(root), reply({"files": [folder]}),
            reply({"files": []}), reply(child), reply(root), reply({"files": [folder]}),
            reply({"files": [child]}),
        )
        google = GoogleDrive(lambda _: "token", transport=transport)
        self.assertEqual(await google.get_path("a"), "/A%2FB")
        self.assertEqual(await google.ensure_folder("/A%2FB/new"), child)
        self.assertEqual(await google.resolve_path("/A%2FB/new/"), child)
        self.assertEqual(json.loads(transport.calls[5][3])["parents"], ["a"])

    async def test_path_fails_if_ambiguous_across_pages(self):
        root = google_folder("root-id", "root")
        transport = ScriptedTransport(
            reply(root),
            reply({"files": [google_folder("a", "Archive")], "nextPageToken": "next"}),
            reply({"files": [google_folder("b", "Archive")]}),
        )
        google = GoogleDrive(lambda _: "token", transport=transport)
        with self.assertRaises(AmbiguousPathError):
            await google.ensure_folder("/Archive")
        self.assertEqual(len(transport.calls), 3)

    async def test_google_folder_copy_and_self_copy_validation(self):
        root = google_folder("root-id", "root")
        source = google_folder("dir", "Dir", "root-id")
        target = google_folder("new", "Copy", "root-id")
        transport = ScriptedTransport(
            reply(source), reply(source),
            reply(source), reply(root), reply(target),
            reply({"files": [{"id": "file", "name": "binary"}]}),
            reply({"id": "new-file"}),
        )
        google = GoogleDrive(lambda _: "token", transport=transport)
        with self.assertRaises(ValueError):
            await google.copy_item("dir", "dir")
        self.assertEqual(await google.copy_item("dir", name="Copy"), target)
        self.assertIn("/drive/v3/files/file/copy?", transport.calls[-1][1])
        self.assertEqual(json.loads(transport.calls[-1][3]), {"parents": ["new"]})

    async def test_native_onedrive_copy_exposes_monitor(self):
        url = "https://tenant.example/monitor"
        transport = ScriptedTransport(
            reply({"id": "drive-root"}), reply({}, 202, {"location": url}),
            reply({"status": "completed"}),
        )
        one = OneDrive(lambda _: "token", transport=transport)
        monitor = await one.copy_item("file", name="copy")
        self.assertEqual(await one.get_copy_status(monitor), {"status": "completed"})
        self.assertEqual(json.loads(transport.calls[1][3]),
                         {"parentReference": {"id": "drive-root"}, "name": "copy"})
        self.assertEqual(transport.calls[2][2], {})

    async def test_cross_provider_copy_keeps_folder_structure_and_bytes(self):
        source = ScriptedTransport(
            reply(google_folder("dir", "Dir")),
            reply({"files": [{"id": "file", "name": "a.bin", "mimeType": "application/octet-stream"}]}),
            Response(200, b"binary"),
        )
        target = ScriptedTransport(reply({"id": "new", "name": "Dir"}), reply({"id": "new-file"}))
        google = GoogleDrive(lambda _: "token", transport=source)
        one = OneDrive(lambda _: "token", transport=target)
        self.assertEqual(await copy_between(google, "dir", one), {"id": "new", "name": "Dir"})
        self.assertIn("/items/new:/a.bin:/content", target.calls[1][1])
        self.assertEqual(target.calls[1][3], b"binary")
