"""Small client for MicroPython ports with JSON and binascii.

Copy this module to the device/runtime and supply an asynchronous exchange
function implemented using its JS bridge or network transport.
"""
import binascii


_MAX_MESSAGE_BYTES = 16 * 1024 * 1024


class MessageLimit(OSError):
    pass


class Client:
    def __init__(self, exchange):
        self.exchange = exchange
        self.sequence = 0

    async def call(self, method, **params):
        self.sequence += 1
        request_id = str(self.sequence)
        response = await self.exchange({
            "jsonrpc": "2.0", "id": request_id, "method": "fs." + method, "params": params,
        })
        if response.get("id") != request_id or response.get("jsonrpc") != "2.0":
            raise OSError("Unmatched RPC response")
        if "error" in response:
            error = response["error"]
            if (error.get("data") or {}).get("kind") == "TransferLimitError":
                raise MessageLimit(error["message"])
            raise OSError(error["message"])
        return response["result"]

    async def _close(self, transfer_id):
        try:
            await self.call("close_transfer", transfer_id=transfer_id)
        except Exception:
            pass

    async def read_into(self, path, destination):
        """Download to an open binary stream and return the byte count."""
        transfer = await self.call("open_read", path=path)
        key = transfer["transfer_id"]
        offset = 0
        try:
            while True:
                result = await self.call("read_chunk", transfer_id=key, offset=offset)
                if result["eof"]:
                    return offset
                data = binascii.a2b_base64(result["data_b64"].encode())
                if not data or destination.write(data) != len(data):
                    raise OSError("Could not write the download chunk")
                offset += len(data)
        finally:
            await self._close(key)

    async def read(self, path):
        try:
            result = await self.call("read", path=path)
        except MessageLimit:
            from io import BytesIO
            destination = BytesIO()
            await self.read_into(path, destination)
            return destination.getvalue()
        return binascii.a2b_base64(result["data_b64"].encode())

    async def write_from(self, path, source, *, version=None, create_only=False):
        """Upload from an open binary stream."""
        transfer = await self.call("open_write", path=path, version=version, create_only=create_only)
        key = transfer["transfer_id"]
        offset = 0
        try:
            while True:
                data = source.read(transfer["chunk_size"])
                if not data:
                    break
                await self.call("write_chunk", transfer_id=key, offset=offset,
                                data_b64=binascii.b2a_base64(data).decode().strip())
                offset += len(data)
            return await self.call("finish_write", transfer_id=key, size=offset)
        except Exception:
            await self._close(key)
            raise

    async def write(self, path, data, *, version=None, create_only=False):
        if len(data) <= _MAX_MESSAGE_BYTES:
            try:
                return await self.call("write", path=path, version=version, create_only=create_only,
                                       data_b64=binascii.b2a_base64(data).decode().strip())
            except MessageLimit:
                pass
        from io import BytesIO
        return await self.write_from(path, BytesIO(data), version=version, create_only=create_only)
