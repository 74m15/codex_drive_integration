"""Use with a MicroPython port that provides an asynchronous JSON exchange hook.

Copy pacfs/rpc/micropython.py to the port as pacfs_rpc.py.
The embedding runtime implements exchange() using its MessagePort or WebSocket
bridge and can call demo(exchange).
"""
from pacfs_rpc import Client


async def demo(exchange):
    filesystem = Client(exchange)
    await filesystem.write("/shared/micro.txt", b"Hello from MicroPython")
    assert await filesystem.read("/shared/micro.txt") == b"Hello from MicroPython"
    return await filesystem.call("list", path="/shared")
