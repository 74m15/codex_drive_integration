import {Peer} from "../../pacfs/browser/rpc.mjs";
import {defaultPyodideURL, VFSAdminClient} from "../../pacfs/browser/service.mjs";

const settings = new URLSearchParams(location.search);
const wheelURL = new URL(settings.get("wheel") ?? "../../dist/pacfs-0.1.0-py3-none-any.whl", location.href).href;
const pyodideURL = new URL(settings.get("pyodide") ?? defaultPyodideURL, location.href).href;
const byId = id => document.getElementById(id);
const terminal = byId("terminal");
const status = byId("status");
const field = byId("line");

function output(text) {
  terminal.append(document.createTextNode(text));
  terminal.scrollTop = terminal.scrollHeight;
}

try {
  const admin = await VFSAdminClient.start({wheelURL, pyodideURL});
  await admin.request("register_local", {name: "work", directory: "/tmp/pacfs-shell", create: true});
  await admin.request("mount", {name: "work", path: "/work"});
  await admin.request("create_export", {name: "shell"});
  await admin.request("create_export", {name: "python", root: "/work"});
  const connection = await admin.connect("shell");
  const management = new MessageChannel();
  const managementPeer = new Peer(management.port1);
  managementPeer.handler = async payload => {
    const {id, method, params} = JSON.parse(payload);
    try {
      if (["connect", "register_drive", "register_directory"].includes(method)) {
        throw new Error("Questo comando richiede un handle fornito dal main thread.");
      }
      if (method === "stop") {
        await admin.stop();
        byId("native").disabled = byId("probe").disabled = true;
        return JSON.stringify({id, result: null});
      }
      return JSON.stringify({id, result: await admin.request(method, params)});
    } catch (error) {
      return JSON.stringify({id, error: error.detail ?? {message: error.message}});
    }
  };

  const shell = new Worker("./shell-worker.mjs", {type: "module"});
  shell.onmessage = ({data}) => {
    if (data.type === "output") output(data.text);
    else if (data.type === "prompt") {
      byId("prompt").textContent = data.prompt;
      field.disabled = byId("execute").disabled = false;
      field.focus();
      status.textContent = "Servizio VFS pronto";
    } else if (data.type === "exit") {
      status.textContent = "Shell chiusa";
      field.disabled = byId("execute").disabled = true;
      if (!admin.closed) admin.disconnect(connection.id).catch(() => {});
      managementPeer.close();
      management.port1.close();
      shell.terminate();
    } else if (data.type === "error") {
      status.textContent = "La shell si è fermata";
      output(data.text + "\n");
    }
  };
  shell.postMessage({port: connection.port, adminPort: management.port2, wheelURL, pyodideURL},
    [connection.port, management.port2]);
  byId("command").onsubmit = event => {
    event.preventDefault();
    if (field.disabled) return;
    output(byId("prompt").textContent + field.value + "\n");
    shell.postMessage({line: field.value});
    field.value = "";
    field.disabled = byId("execute").disabled = true;
  };

  byId("native").disabled = typeof showDirectoryPicker !== "function";
  byId("native").onclick = async () => {
    try {
      const handle = await showDirectoryPicker({mode: "read"});
      await admin.registerDirectory("pc", handle);
      await admin.request("mount", {name:"pc", path:"/pc", read_only:true});
      output("/pc montato in sola lettura\n");
    } catch (error) { output(error.message + "\n"); }
  };

  byId("probe").disabled = false;
  byId("probe").onclick = async () => {
    byId("probe").disabled = true;
    try {
      const connection = await admin.connect("python");
      const worker = new Worker("./projection-worker.mjs", {type: "module"});
      try {
        const result = await new Promise((resolve, reject) => {
          worker.onmessage = ({data}) => data.error ? reject(new Error(data.error)) : resolve(data);
          worker.onerror = event => reject(new Error(event.message));
          worker.postMessage({port: connection.port, pyodideURL, wheelURL, code: `
from pathlib import Path
path = Path("/virtual/projection.txt")
path.write_text("Scritto da pathlib nel worker Python", encoding="utf-8")
assert path.read_text(encoding="utf-8") == "Scritto da pathlib nel worker Python"
`}, [connection.port]);
        });
        output("Proiezione " + result.mode + " verificata. Leggi /work/projection.txt dalla shell.\n");
      } finally {
        worker.terminate();
        await admin.disconnect(connection.id);
      }
    } catch (error) {
      output(error.message + "\n");
    } finally { byId("probe").disabled = false; }
  };
} catch (error) {
  status.textContent = "Avvio non riuscito";
  output(error.message + "\n");
}
