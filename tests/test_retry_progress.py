import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from drive_integration import DriveError, GoogleDrive, OneDrive, Progress, Response

from test_clients import ScriptedTransport, reply


class RetryProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_token_and_cap_delay_per_request(self):
        issued = []

        async def token(provider):
            issued.append(provider)
            return f"token-{len(issued)}"

        transport = ScriptedTransport(
            *(reply({}, status) for status in (401, 429, 503, 408, 500)),
            reply({"id": "first"}), reply({}, 502), reply({"id": "second"}),
        )
        client = GoogleDrive(token, max_retries=5, transport=transport)
        with patch("drive_integration._http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            await client.get_metadata("first")
            await client.get_metadata("second")
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 2, 4, 8, 8, 1])
        self.assertEqual(issued, ["google"] * 8)
        self.assertEqual([call[2]["Authorization"] for call in transport.calls],
                         [f"Bearer token-{i}" for i in range(1, 9)])

    async def test_default_budget_and_permanent_failure(self):
        transport = ScriptedTransport(*(reply({}, 503) for _ in range(5)), reply({}, 404))
        client = OneDrive(lambda _: "token", transport=transport)
        with patch("drive_integration._http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            for status in (503, 404):
                with self.assertRaises(DriveError) as error:
                    await client.get_metadata("item")
                self.assertEqual(error.exception.status, status)
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 2, 4, 8])
        self.assertEqual(len(transport.calls), 6)

    async def test_concurrent_operations_keep_independent_retry_counts(self):
        calls = {}

        async def transport(method, url, headers, body):
            item = url.split("?")[0].rsplit("/", 1)[-1]
            calls[item] = calls.get(item, 0) + 1
            if calls[item] <= {"first": 2, "second": 1}[item]:
                raise ConnectionError("temporary")
            return reply({"id": item})

        client = GoogleDrive(lambda _: "token", transport=transport)
        original_sleep = asyncio.sleep

        async def yield_control(_):
            await original_sleep(0)

        with patch("drive_integration._http.asyncio.sleep", side_effect=yield_control) as sleep:
            result = await asyncio.gather(client.get_metadata("first"), client.get_metadata("second"))
        self.assertEqual(result, [{"id": "first"}, {"id": "second"}])
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 1, 2])

    async def test_microsoft_download_retry_preserves_credential_boundary_and_progress(self):
        token = Mock(return_value="token")
        progress = AsyncMock()
        transport = ScriptedTransport(
            reply({"@microsoft.graph.downloadUrl": "https://download.example/signed"}),
            reply({}, 503), Response(200, b"data"),
        )
        client = OneDrive(token, transport=transport)
        with patch("drive_integration._http.asyncio.sleep", new_callable=AsyncMock):
            self.assertEqual(await client.read_file("file", on_progress=progress), b"data")
        token.assert_called_once_with("microsoft")
        self.assertTrue(all("Authorization" not in call[2] for call in transport.calls[1:]))
        self.assertEqual([call.args[0] for call in progress.await_args_list], [
            Progress("download", 0, None, 1), Progress("download", 0, None, 2),
            Progress("download", 4, 4, 2),
        ])

    async def test_upload_and_page_progress(self):
        progress = AsyncMock()
        transport = ScriptedTransport(
            reply({"id": "file"}),
            reply({"files": [{"id": "first"}], "nextPageToken": "next"}),
            reply({"files": [{"id": "second"}]}),
        )
        client = GoogleDrive(lambda _: "token", transport=transport)
        await client.create_file("file", b"data", on_progress=progress)
        self.assertEqual([file["id"] async for file in client.read_folder(on_progress=progress)],
                         ["first", "second"])
        self.assertEqual([call.args[0] for call in progress.await_args_list], [
            Progress("upload", 0, 4), Progress("upload", 4, 4),
            Progress("list", 1, None), Progress("list", 2, 2),
        ])

    async def test_callback_error_does_not_trigger_retry(self):
        transport = ScriptedTransport(Response(200, b"data"))
        client = GoogleDrive(lambda _: "token", transport=transport)

        async def progress(event):
            if event.completed:
                raise ConnectionError("callback error")

        with self.assertRaisesRegex(ConnectionError, "callback error"):
            await client.read_file("file", on_progress=progress)
        self.assertEqual(len(transport.calls), 1)
