import {Peer} from "../../pacfs/browser/rpc.mjs";

self.onmessage = async ({data: {port, runtimeURL}}) => {
  const peer = new Peer(port);
  try {
    const {loadMicroPython} = await import(runtimeURL);
    const runtime = await loadMicroPython();
    runtime.registerJsModule("pacfs_host", {
      exchange: request => peer.exchangeJSON(request),
    });
    const download = await fetch("../../pacfs/rpc/micropython.py");
    if (!download.ok) throw new Error("Client MicroPython non disponibile");
    await runtime.runPythonAsync(await download.text() + `
import json
from pacfs_host import exchange as exchange_json

async def exchange(request):
    return json.loads(await exchange_json(json.dumps(request)))

filesystem = Client(exchange)
await filesystem.write("/shared/micro.txt", b"Hello from MicroPython")
assert await filesystem.read("/shared/micro.txt") == b"Hello from MicroPython"
`);
    postMessage(await peer.call("list", {path: "/shared"}));
  } catch (error) {
    postMessage({error: error.message});
  } finally {
    peer.close();
    port.close();
  }
};
