import {DirectoryHandleBackend, IndexedDBBackend} from "./backends.mjs";
import {Peer, serveBackend} from "./rpc.mjs";

function sharedReply(request, response) {
  const state = new Int32Array(request.state);
  const bytes = new TextEncoder().encode(response);
  const target = new Uint8Array(request.buffer);
  if (bytes.length > target.length) {
    Atomics.store(state, 0, -1);
  } else {
    target.set(bytes);
    Atomics.store(state, 1, bytes.length);
    Atomics.store(state, 0, 1);
  }
  Atomics.notify(state, 0);
}

self.onmessage = async ({data}) => {
  self.onmessage = null;
  const admin = data.port;
  try {
    const {loadPyodide} = await import(data.pyodideURL);
    const pyodide = await loadPyodide();
    await pyodide.loadPackage("micropip");
    pyodide.globals.set("wheel_url", data.wheelURL);
    await pyodide.runPythonAsync(`
import micropip
await micropip.install(wheel_url)
from pacfs.service.browser import BrowserHost
host = BrowserHost()
`);
    const host = pyodide.globals.get("host");
    const peers = new Map();
    const resources = new Map();

    function expose(id, port) {
      const peer = new Peer(port);
      peer.handler = payload => host.dispatch(id, payload);
      port.addEventListener("message", async ({data: request}) => {
        if (request?.type !== "pacfs.projection") return;
        try {
          const result = await host.dispatch(id, JSON.stringify({
            method: "projection." + request.operation, params: request.params,
          }));
          sharedReply(request, result);
        } catch {
          sharedReply(request, JSON.stringify({error: {kind: "OSError", message: "VFS request failed"}}));
        }
      });
      peers.set(id, peer);
    }

    async function addBrowserBackend(name, backend) {
      const link = new MessageChannel();
      const provider = new Peer(link.port1);
      const consumer = new Peer(link.port2);
      provider.handler = serveBackend(backend, crypto.randomUUID());
      try { host.register_peer(name, consumer); }
      catch (error) {
        link.port1.close();
        link.port2.close();
        throw error;
      }
      resources.set(name, () => {
        provider.close();
        consumer.close();
        link.port1.close();
        link.port2.close();
        backend.database?.close();
      });
    }

    admin.onmessage = async ({data: {id, method, params, resource}}) => {
      try {
        let response;
        if (method === "register_indexeddb") {
          const backend = await IndexedDBBackend.open(params.database ?? params.name,
            {scope: params.scope ?? "public", tabId: params.tab_id});
          try { await addBrowserBackend(params.name, backend); }
          catch (error) { backend.database.close(); throw error; }
          response = {result: null};
        } else if (method === "register_directory") {
          await addBrowserBackend(params.name, new DirectoryHandleBackend(resource));
          response = {result: null};
        } else if (method === "register_drive") {
          const peer = new Peer(resource);
          try {
            host.register_drive(params.name, params.provider, params.root_id, async provider => {
              const reply = JSON.parse(await peer.exchangeJSON(JSON.stringify({
                jsonrpc: "2.0", id: "token", method: "token.get", params: {provider},
              })));
              if (reply.error || typeof reply.result !== "string") throw new Error("Token unavailable");
              return reply.result;
            });
          } catch (error) {
            peer.close();
            resource.close();
            throw error;
          }
          resources.set(params.name, () => { peer.close(); resource.close(); });
          response = {result: null};
        } else {
          response = JSON.parse(await host.request(method, JSON.stringify(params)));
        }
        if (!response.error && method === "connect") {
          const link = new MessageChannel();
          expose(response.result, link.port2);
          admin.postMessage({id, result: {id: response.result, port: link.port1}}, [link.port1]);
          return;
        }
        if (!response.error && method === "disconnect") {
          const peer = peers.get(params.id);
          peer?.close();
          peer?.channel.close();
          peers.delete(params.id);
        }
        if (!response.error && method === "unregister_backend") {
          resources.get(params.name)?.();
          resources.delete(params.name);
        }
        admin.postMessage({id, ...response});
        if (!response.error && method === "stop") {
          for (const peer of peers.values()) {
            peer.close();
            peer.channel.close();
          }
          for (const dispose of resources.values()) dispose();
          admin.close();
          self.close();
        }
      } catch (error) {
        admin.postMessage({id, error: {kind: "RuntimeError", message: error.message}});
      }
    };
  } catch (error) {
    admin.postMessage({error: {message: error.message}});
  }
};
