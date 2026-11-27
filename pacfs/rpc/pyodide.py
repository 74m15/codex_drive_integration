"""Bridge a Pyodide runtime to a JavaScript JSON-RPC peer."""
import json


def remote_from_js(peer):
    from . import RemoteBackend

    async def exchange(request):
        return json.loads(await peer.exchangeJSON(json.dumps(request)))

    return RemoteBackend(exchange)


def serve_on_js(server, peer):
    """Return the retained PyProxy. Destroy it after detaching the peer."""
    from pyodide.ffi import create_proxy

    async def dispatch(payload):
        return json.dumps(await server.dispatch(json.loads(payload)))

    proxy = create_proxy(dispatch)
    peer.handler = proxy
    return proxy
