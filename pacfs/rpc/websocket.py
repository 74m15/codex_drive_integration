"""Optional WebSocket transport for external Python nodes."""
import asyncio
import json


class WebSocketExchange:
    """Serialize requests on one connected websockets connection."""

    def __init__(self, connection):
        self.connection = connection
        self._lock = asyncio.Lock()

    async def __call__(self, request):
        async with self._lock:
            try:
                await self.connection.send(json.dumps(request))
                return json.loads(await asyncio.wait_for(self.connection.recv(), 60))
            except BaseException:
                await self.connection.close()
                raise


async def serve_connection(connection, server):
    async for message in connection:
        request = json.loads(message)
        await connection.send(json.dumps(await server.dispatch(request)))


class Relay:
    """Relay one authenticated owner connection to authenticated clients."""

    def __init__(self, owner_token, client_token):
        if not owner_token or not client_token or owner_token == client_token:
            raise ValueError("Distinct owner and client tokens are required")
        self._tokens = {"owner": owner_token.encode(), "client": client_token.encode()}
        self._owner = None

    async def __call__(self, connection):
        from hmac import compare_digest

        try:
            hello = json.loads(await asyncio.wait_for(connection.recv(), 5))
            role, token = hello["role"], hello["token"].encode()
        except (TimeoutError, ValueError, KeyError, TypeError, AttributeError):
            await connection.close(code=1008, reason="Invalid authentication")
            return
        if not isinstance(role, str) or role not in self._tokens or not compare_digest(token, self._tokens[role]):
            await connection.close(code=1008, reason="Invalid authentication")
            return
        if role == "owner":
            if self._owner is not None:
                await connection.close(code=1008, reason="Owner already connected")
                return
            self._owner = WebSocketExchange(connection)
            try:
                await connection.send('{"ready":true}')
                await connection.wait_closed()
            finally:
                self._owner = None
            return

        await connection.send('{"ready":true}')
        async for message in connection:
            try:
                request = json.loads(message)
                if not isinstance(request, dict) or not isinstance(request.get("id"), str):
                    raise ValueError
            except ValueError:
                await connection.close(code=1008, reason="Invalid JSON-RPC request")
                return
            owner = self._owner
            try:
                if owner is None:
                    raise ConnectionError
                response = await owner(request)
                if response.get("id") != request["id"]:
                    raise ValueError("Unmatched owner response")
            except Exception:
                response = {"jsonrpc": "2.0", "id": request["id"],
                            "error": {"code": -32001, "message": "Owner unavailable or outcome unknown"}}
            await connection.send(json.dumps(response))


async def authenticate(connection, role, token):
    await connection.send(json.dumps({"role": role, "token": token}))
    response = json.loads(await asyncio.wait_for(connection.recv(), 5))
    if response != {"ready": True}:
        raise PermissionError("Relay authentication failed")
