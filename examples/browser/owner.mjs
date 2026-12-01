import {defaultPyodideURL} from "../../pacfs/browser/service.mjs";
import {DirectoryHandleBackend, IndexedDBBackend} from "../../pacfs/browser/backends.mjs";
import {connectRelay, Peer, serveBackend} from "../../pacfs/browser/rpc.mjs";

let runtime;
let serve;
let serveRelay;
let relay;

function attach(channel) {
  const peer = new Peer(channel);
  peer.handler = serve;
}

async function mountJavascript(name, backend) {
  const channel = new MessageChannel();
  const owner = new Peer(channel.port1);
  owner.handler = serveBackend(backend, crypto.randomUUID());
  runtime.globals.set("mount_peer", new Peer(channel.port2));
  runtime.globals.set("mount_path", name);
  runtime.runPython(`forest.mount(mount_path, remote_from_js(mount_peer))`);
}

self.onmessage = async ({data}) => {
  try {
    if (data.type === "start") {
      const {loadPyodide} = await import(defaultPyodideURL);
      runtime = await loadPyodide();
      await runtime.loadPackage("micropip");
      runtime.globals.set("wheel_url", data.wheel);
      await runtime.runPythonAsync(`
import json
from pathlib import Path

import micropip
await micropip.install(wheel_url)

from pacfs import VFS
from pacfs.backends.local import LocalBackend
from pacfs.rpc import Server
from pacfs.rpc.pyodide import remote_from_js

forest = VFS()
for name in ('local', 'shared'):
    path = Path('/tmp/pacfs-' + name)
    path.mkdir(exist_ok=True)
    forest.mount('/' + name, LocalBackend(path))
export_id = 'browser-' + __import__('uuid').uuid4().hex
server = Server(forest, export_id)
published = VFS()
published.mount('/shared', LocalBackend('/tmp/pacfs-shared'))
published_server = Server(published, export_id + '-public')

async def dispatch(payload):
    return json.dumps(await server.dispatch(json.loads(payload)))

async def dispatch_relay(payload):
    return json.dumps(await published_server.dispatch(json.loads(payload)))
`);
      const handler = runtime.globals.get("dispatch");
      serve = payload => handler(payload);
      const relayHandler = runtime.globals.get("dispatch_relay");
      serveRelay = payload => relayHandler(payload);
      await mountJavascript("/public", await IndexedDBBackend.open("demo"));
      await mountJavascript("/private", await IndexedDBBackend.open("demo", {scope: "private", tabId: data.tabId}));
      attach(data.port);
      postMessage({ready: true, message: "Mount Emscripten e IndexedDB pronti."});
    } else if (data.type === "add-client") {
      attach(data.port);
    } else if (data.type === "mount-pc") {
      await mountJavascript("/pc", new DirectoryHandleBackend(data.handle));
      postMessage({message: "Cartella disponibile su /pc. Ogni lettura apre un nuovo snapshot dal disco."});
    } else if (data.type === "relay") {
      relay?.close();
      relay = await connectRelay(data.url, "owner", data.token, serveRelay);
      postMessage({message: "Export /shared collegato al relay."});
    }
  } catch (error) {
    postMessage({message: error.message});
  }
};
