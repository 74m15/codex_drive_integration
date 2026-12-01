"""Serialization boundary used by the browser's service worker and shell."""
import inspect
import json
from pathlib import Path
from uuid import uuid4

from . import VFSService
from ..backends.drive import DriveBackend
from ..backends.local import LocalBackend
from ..drive import GoogleDrive, OneDrive
from ..rpc.pyodide import remote_from_js

_ADMIN_METHODS = {
    "status", "mount", "unmount", "create_export", "revoke", "unregister_backend", "stop",
}


def error_info(error):
    return {"kind": type(error).__name__, "message": str(error), "errno": getattr(error, "errno", None)}


def raise_remote(error):
    import builtins
    from ..backends import ConflictError
    from ..vfs import MountError

    kind, message = error.get("kind"), error.get("message", "Service request failed")
    if kind == "ConflictError":
        raise ConflictError(message)
    if kind == "MountError":
        raise MountError(message)
    if error.get("errno") is not None:
        raise OSError(error["errno"], message)
    cls = getattr(builtins, kind or "", RuntimeError)
    if not isinstance(cls, type) or not issubclass(cls, Exception):
        cls = RuntimeError
    raise cls(message)


class Admin:
    """Direct administrative calls, also used by the terminal example."""

    def __init__(self, service):
        self.service = service

    async def request(self, method, **params):
        if method == "register_local":
            directory = Path(params["directory"])
            if params.get("create"):
                directory.mkdir(parents=True, exist_ok=True)
            self.service.register_backend(params["name"], LocalBackend(directory))
            return None
        if method not in _ADMIN_METHODS:
            raise ValueError(f"Unknown administrative method: {method}")
        result = getattr(self.service, method)(**params)
        return await result if inspect.isawaitable(result) else result


class BrowserHost:
    def __init__(self):
        self.service = VFSService()
        self.admin = Admin(self.service)
        self.connections = {}

    def register_peer(self, name, peer):
        self.service.register_backend(name, remote_from_js(peer))

    def register_drive(self, name, provider, root_id, getter):
        client = {"google": GoogleDrive, "microsoft": OneDrive}[provider]

        async def token(platform):
            return await getter(platform)

        self.service.register_backend(name, DriveBackend(client(token), root_id))

    async def request(self, method, payload):
        try:
            params = json.loads(payload)
            if method == "connect":
                connection = self.service.connect(params["name"])
                key = uuid4().hex
                self.connections[key] = connection
                result = key
            elif method == "disconnect":
                await self.service.disconnect(self.connections.pop(params["id"]))
                result = None
            else:
                result = await self.admin.request(method, **params)
            return json.dumps({"result": result})
        except Exception as error:
            return json.dumps({"error": error_info(error)})

    async def dispatch(self, key, payload):
        request = json.loads(payload)
        method = request.get("method")
        prefix = "projection."
        try:
            connection = self.connections[key]
            if isinstance(method, str) and method.startswith(prefix):
                result = await connection.operation(method[len(prefix):], request.get("params", {}))
                response = {"result": result}
            else:
                return json.dumps(await connection.rpc(request))
        except Exception as error:
            detail = error_info(error)
            response = {"error": detail if isinstance(method, str) and method.startswith(prefix) else
                        {"code": -32000, "message": detail["message"], "data": {"kind": detail["kind"]}}}
        return json.dumps({"jsonrpc": "2.0", "id": request.get("id"), **response})


class RemoteAdmin:
    """Administrative calls through an asynchronous JavaScript bridge."""

    def __init__(self, request):
        self._request = request

    async def request(self, method, **params):
        response = json.loads(await self._request(method, json.dumps(params)))
        if "error" in response:
            raise_remote(response["error"])
        return response["result"]
