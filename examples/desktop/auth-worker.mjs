import {Peer} from "../../pacfs/browser/rpc.mjs";

const packageFiles = ["__init__.py", "console.py", "packages.py", "programs.py", "sso.py", "storage.py", "_bridge.py"];

self.onmessage = async ({data: {port, pyodideURL, packageURL}}) => {
  const peer = new Peer(port);
  try {
    const {loadPyodide} = await import(pyodideURL);
    const runtime = await loadPyodide();
    runtime.FS.mkdirTree("/tmp/pacfs-auth/pyterm");
    await Promise.all(packageFiles.map(async file => {
      const response = await fetch(new URL(file, packageURL));
      if (!response.ok) throw new Error("Cannot load pyterm." + file);
      runtime.FS.writeFile("/tmp/pacfs-auth/pyterm/" + file, await response.text());
    }));
    runtime.registerJsModule("pyterm_host", {
      flush() {},
      async rpc(method, args) {
        const response = JSON.parse(await peer.exchangeJSON(JSON.stringify({
          jsonrpc: "2.0", id: "sso", method, params: JSON.parse(args),
        })));
        if (response.error) {
          throw new Error(JSON.stringify({code: response.error.data?.code, message: response.error.message}));
        }
        return {json: JSON.stringify(response.result)};
      },
    });
    runtime.runPython(`
import json
import sys
sys.path.insert(0, "/tmp/pacfs-auth")
from pyterm import sso

async def access_token(provider, scope):
    try:
        return json.dumps({"token": await sso.aaccess_token(provider, [scope])})
    except sso.SSOError as error:
        return json.dumps({"error": str(error), "code": error.code})
`);
    const getToken = runtime.globals.get("access_token");
    peer.handler = async payload => {
      const {id, method, params} = JSON.parse(payload);
      try {
        if (method !== "token.get") throw new Error("Unknown token operation");
        const result = JSON.parse(await getToken(params.provider, params.scope));
        if (result.error) {
          return JSON.stringify({jsonrpc: "2.0", id, error: {
            message: result.error, data: {code: result.code},
          }});
        }
        return JSON.stringify({jsonrpc: "2.0", id, result: result.token});
      } catch (error) {
        return JSON.stringify({jsonrpc: "2.0", id, error: {
          message: error.message,
        }});
      }
    };
    postMessage({ready: true});
  } catch (error) {
    port.close();
    postMessage({error: error.message});
  }
};
