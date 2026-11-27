"""Run with python -m examples.relay {relay,owner,client}."""
import argparse
import asyncio
import json
import os

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from pacfs import VFS
from pacfs.backends.local import LocalBackend
from pacfs.rpc import RemoteBackend, Server
from pacfs.rpc.websocket import Relay, WebSocketExchange, authenticate, serve_connection

_MAX_MESSAGE = 24 * 1024 * 1024


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("relay", "owner", "client"))
    parser.add_argument("--url", default="ws://127.0.0.1:8765")
    parser.add_argument("--directory")
    parser.add_argument("--path", default="/")
    parser.add_argument("--read-only", action="store_true")
    options = parser.parse_args()
    if options.role == "relay":
        relay = Relay(os.environ["PACFS_OWNER_TOKEN"], os.environ["PACFS_CLIENT_TOKEN"])
        async with serve(relay, "127.0.0.1", 8765, max_size=_MAX_MESSAGE):
            print("Relay listening on loopback", flush=True)
            await asyncio.Future()
    else:
        if options.role == "owner" and not options.directory:
            parser.error("--directory is required for owner")
        token = os.environ["PACFS_" + options.role.upper() + "_TOKEN"]
        async with connect(options.url, max_size=_MAX_MESSAGE) as connection:
            await authenticate(connection, options.role, token)
            if options.role == "owner":
                forest = VFS()
                forest.mount("/", LocalBackend(options.directory), read_only=options.read_only)
                print("Export connected", flush=True)
                await serve_connection(connection, Server(forest, "local-owner"))
            else:
                remote = RemoteBackend(WebSocketExchange(connection))
                print(json.dumps(await remote.list(options.path), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
