import base64
import json
import tempfile
import unittest
from contextlib import aclosing
from io import BytesIO
from pathlib import Path

from pacfs import VFS
from pacfs.backends import ConflictError
from pacfs.backends.local import LocalBackend
from pacfs.rpc import MAX_BYTES, RemoteBackend, Server, TransferLimitError
from pacfs.rpc.micropython import Client


class TransferTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.backend = LocalBackend(self.root)

    async def test_legacy_byte_calls_transfer_more_than_sixteen_mib(self):
        server = Server(self.backend, "owner")
        max_message = 24 * 1024 * 1024
        methods = []

        async def transport(request):
            methods.append(request["method"])
            self.assertLess(len(json.dumps(request)), max_message)
            response = await server.dispatch(request)
            self.assertLess(len(json.dumps(response)), max_message)
            return response

        client = RemoteBackend(transport)
        await client.write("/small", b"short")
        self.assertEqual(await client.read("/small"), b"short")
        self.assertEqual(methods, ["fs.write", "fs.read"])
        data = bytes(range(256)) * ((MAX_BYTES // 256) + 100)
        entry = await client.write("/large", data, create_only=True)
        self.assertEqual(entry["size"], len(data))
        self.assertEqual(await client.read("/large"), data)
        self.assertGreater(methods.count("fs.write_chunk"), 1)
        self.assertGreater(methods.count("fs.read_chunk"), 1)

    async def test_streams_through_two_exports_with_progress(self):
        owner = Server(self.backend, "owner", max_bytes=16, chunk_size=7)
        proxy = VFS()
        proxy.mount("/mount", RemoteBackend(owner.dispatch))
        intermediate = Server(proxy, "proxy", max_bytes=24, chunk_size=11)
        filesystem = VFS()
        filesystem.mount("/remote", RemoteBackend(intermediate.dispatch))
        source = BytesIO(b"prefix--" + bytes(range(83)))
        source.seek(8)
        seen = []

        async def progress(item):
            seen.append(item)

        await filesystem.write_from("/remote/mount/file", source, chunk_size=17, on_progress=progress)
        self.assertFalse(source.closed)
        output = BytesIO()
        self.assertEqual(await filesystem.read_into("/remote/mount/file", output, chunk_size=5,
                                                   on_progress=progress), 83)
        self.assertFalse(output.closed)
        self.assertEqual(output.getvalue(), bytes(range(83)))
        self.assertEqual([(item.operation, item.completed) for item in seen if item.total is not None],
                         [("upload", 83), ("download", 83)])

    async def test_resume_after_lost_chunk_and_commit_responses(self):
        server = Server(self.backend, "owner", max_bytes=4, chunk_size=3)
        pending_errors = {"fs.write_chunk", "fs.finish_write"}

        async def unreliable(request):
            response = await server.dispatch(request)
            if request["method"] in pending_errors:
                pending_errors.remove(request["method"])
                raise ConnectionError("Reply lost after operation")
            return response

        for _ in range(2):
            with self.assertRaises(ConnectionError):
                await RemoteBackend(unreliable).write("/file", b"repeat me", create_only=True,
                                                      mutation_id="stable")
            if pending_errors:
                self.assertFalse((self.root / "file").exists())
        client = RemoteBackend(server.dispatch)
        entry = await client.write("/file", b"repeat me", create_only=True, mutation_id="stable")
        self.assertEqual(entry["size"], 9)
        with self.assertRaises(ConflictError):
            await client.write("/file", b"different", create_only=True, mutation_id="stable")
        self.assertEqual((self.root / "file").read_bytes(), b"repeat me")

    async def test_chunk_offsets_checksum_limits_and_cancel_leave_original_intact(self):
        (self.root / "file").write_bytes(b"original")
        server = Server(self.backend, "owner", chunk_size=4, max_transfer_bytes=6)
        client = RemoteBackend(server.dispatch)
        session = await client._call("open_write", path="/file")
        key = session["transfer_id"]

        async def chunk(offset, data):
            return await client._call("write_chunk", transfer_id=key, offset=offset,
                                      data_b64=base64.b64encode(data).decode())

        with self.assertRaises(ValueError):
            await chunk(1, b"abc")
        await chunk(0, b"abc")
        await chunk(0, b"abc")
        with self.assertRaises(ConflictError):
            await chunk(0, b"abd")
        with self.assertRaises(TransferLimitError):
            await chunk(3, b"wxyz")
        with self.assertRaises(ConflictError):
            await client._call("finish_write", transfer_id=key, size=3, checksum="wrong")
        await client._call("close_transfer", transfer_id=key)
        self.assertEqual((self.root / "file").read_bytes(), b"original")

    async def test_download_retries_chunk_and_closes_on_early_exit(self):
        (self.root / "file").write_bytes(b"contents")
        server = Server(self.backend, "owner", chunk_size=4)
        client = RemoteBackend(server.dispatch)
        transfer = await client._call("open_read", path="/file")
        key = transfer["transfer_id"]
        first = await client._call("read_chunk", transfer_id=key, offset=0)
        self.assertEqual(await client._call("read_chunk", transfer_id=key, offset=0), first)
        await client._call("close_transfer", transfer_id=key)

        async with aclosing(client.iter_read("/file")) as chunks:
            self.assertEqual(await anext(chunks), b"cont")
        self.assertFalse(server._transfers.sessions)

    async def test_stream_failure_keeps_existing_destination_path(self):
        destination = self.root / "local.txt"
        destination.write_bytes(b"keep")
        fs = VFS()
        fs.mount("/backend", self.backend)
        with self.assertRaises(FileNotFoundError):
            await fs.read_into("/backend/missing", destination)
        self.assertEqual(destination.read_bytes(), b"keep")

    async def test_micropython_client_falls_back_to_chunks(self):
        server = Server(self.backend, "owner", max_bytes=4, chunk_size=3)
        client = Client(server.dispatch)
        await client.write("/micro", b"more than four bytes")
        self.assertEqual(await client.read("/micro"), b"more than four bytes")
