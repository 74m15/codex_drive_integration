import {Peer} from "../../pacfs/browser/rpc.mjs";

self.onmessage = async ({data}) => {
  const {port, adminPort, pyodideURL, wheelURL} = data;
  try {
    const {loadPyodide} = await import(pyodideURL);
    const pyodide = await loadPyodide();
    for (const stream of ["setStdout", "setStderr"]) {
      const decoder = new TextDecoder();
      pyodide[stream]({write: bytes => {
        postMessage({type: "output", text: decoder.decode(bytes, {stream: true})});
        return bytes.length;
      }});
    }
    await pyodide.loadPackage("micropip");
    const source = await fetch("../shell.py");
    if (!source.ok) throw new Error("Shell example unavailable");
    const admin = new Peer(adminPort);
    const filePeer = new Peer(port);
    let read;
    self.onmessage = ({data: {line}}) => {
      read?.(line);
      read = null;
    };
    pyodide.globals.set("wheel_url", wheelURL);
    pyodide.globals.set("shell_source", await source.text());
    pyodide.globals.set("file_peer", filePeer);
    pyodide.globals.set("admin_exchange", async (method, params) => {
      const response = await admin.exchangeJSON(JSON.stringify({
        jsonrpc: "2.0", id: "admin", method, params: JSON.parse(params),
      }));
      return response;
    });
    pyodide.globals.set("read_command", prompt => new Promise(resolve => {
      read = resolve;
      postMessage({type: "prompt", prompt});
    }));
    await pyodide.runPythonAsync(`
import micropip
await micropip.install(wheel_url)
from pacfs import VFS
from pacfs.rpc.pyodide import remote_from_js
from pacfs.service.browser import RemoteAdmin

namespace = {"__name__": "pacfs_shell"}
exec(compile(shell_source, "examples/shell.py", "exec"), namespace)
vfs = VFS()
vfs.mount("/", remote_from_js(file_peer))
async def read_line(prompt):
    return await read_command(prompt)

shell = namespace["Shell"](vfs, cwd="/work", admin=RemoteAdmin(admin_exchange), read_line=read_line)
await shell.run()
`);
    postMessage({type: "exit"});
  } catch (error) {
    postMessage({type: "error", text: error.message});
  } finally {
    port.close();
    adminPort.close();
  }
};
