import {Peer} from "../../pacfs/browser/rpc.mjs";

const byId = id => document.getElementById(id);
const show = result => { byId("result").textContent = typeof result === "string" ? result : JSON.stringify(result, null, 2); };
const worker = new Worker("./owner.mjs", {type: "module"});
const changes = new BroadcastChannel("pacfs-example");
let peer;

worker.onmessage = ({data}) => {
  show(data.message);
  if (data.ready) {
    for (const button of ["demo", "folder", "share", "list", "read", "micro"]) byId(button).disabled = false;
  }
};
worker.onerror = error => show(error.message);

async function tabId() {
  const key = "pacfs.example.id";
  // A duplicated tab can inherit sessionStorage. Claim its namespace for
  // this document's lifetime so a live copy receives a different ID.
  let id = sessionStorage.getItem(key) ?? crypto.randomUUID();
  if (navigator.locks) {
    const claim = candidate => new Promise((resolve, reject) => {
      navigator.locks.request("pacfs-private:" + candidate, {ifAvailable: true}, lock => {
        resolve(Boolean(lock));
        if (lock) return new Promise(() => {});
      }).catch(reject);
    });
    if (!await claim(id)) {
      id = crypto.randomUUID();
      await claim(id);
    }
  }
  sessionStorage.setItem(key, id);
  return id;
}

byId("start").onclick = async () => {
  byId("start").disabled = true;
  const page = await tabId();
  const channel = new MessageChannel();
  peer = new Peer(channel.port1);
  worker.postMessage({
    type: "start", wheel: new URL(byId("wheel").value, location.href).href,
    tabId: page, port: channel.port2,
  }, [channel.port2]);
};

async function runClient(script, runtimeURL) {
  const child = new Worker(script, {type: "module"});
  const channel = new MessageChannel();
  const result = new Promise((resolve, reject) => {
    child.onmessage = ({data}) => data.error ? reject(new Error(data.error)) : resolve(data);
    child.onerror = reject;
  });
  child.postMessage({port: channel.port1, runtimeURL}, [channel.port1]);
  worker.postMessage({type: "add-client", port: channel.port2}, [channel.port2]);
  try { return await result; }
  finally { child.terminate(); }
}

byId("micro").onclick = async () => {
  try {
    const url = new URL(byId("micro-url").value, location.href).href;
    show(await runClient("./micropython-worker.mjs", url));
  } catch (error) {
    show(error.message);
  }
};

byId("demo").onclick = async () => {
  try {
    const result = await runClient("./client.mjs");
    const bytes = text => new TextEncoder().encode(text);
    await peer.writeFile("/public/hello.txt", bytes("Dati condivisi"));
    await peer.writeFile("/private/hello.txt", bytes("Dati del tab"));
    const shared = await peer.readFile("/shared/from-worker.txt");
    show({mount: await peer.call("list", {path: "/"}), secondWorker: result,
      fromMain: new TextDecoder().decode(shared)});
    changes.postMessage("public updated");
  } catch (error) {
    show(error.message);
  }
};

changes.onmessage = async () => {
  if (!peer) return;
  try { show({public: await peer.call("list", {path: "/public"})}); }
  catch (error) { show(error.message); }
};

byId("folder").onclick = async () => {
  try {
    const handle = await window.showDirectoryPicker({mode: "readwrite"});
    worker.postMessage({type: "mount-pc", handle});
  } catch (error) {
    show(error.message);
  }
};

byId("share").onclick = () => {
  worker.postMessage({type: "relay", url: byId("relay").value, token: byId("token").value});
  byId("token").value = "";
};

for (const method of ["list", "read"]) {
  byId(method).onclick = async () => {
    try {
      const path = byId("path").value;
      if (method === "read") show(new TextDecoder().decode(await peer.readFile(path)));
      else show(await peer.call("list", {path}));
    } catch (error) {
      show(error.message);
    }
  };
}
