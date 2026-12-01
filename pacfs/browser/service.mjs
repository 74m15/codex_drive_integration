import {Peer} from "./rpc.mjs";

export const defaultPyodideURL = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/pyodide.mjs";

function serviceError(message) {
  return Object.assign(new Error(message?.message ?? "VFS service unavailable"), {detail: message});
}

export class VFSAdminClient {
  #sequence = 0;
  #pending = new Map();

  constructor(port, worker) {
    this.port = port;
    this.worker = worker;
    port.onmessage = ({data}) => {
      const call = this.#pending.get(data.id);
      if (call) {
        this.#pending.delete(data.id);
        clearTimeout(call.timer);
        if (data.error) {
          call.reject(serviceError(data.error));
        } else {
          if (call.method === "unregister_backend") {
            const peer = this.tokenPeers?.get(call.params.name);
            if (peer) {
              peer.close();
              peer.channel.close();
              this.tokenPeers.delete(call.params.name);
            }
          }
          call.resolve(data.result);
        }
      } else if (data.error) this.close(serviceError(data.error));
    };
    worker.addEventListener("error", event => this.close(new Error(event.message)));
  }

  static async start({wheelURL, pyodideURL = defaultPyodideURL, workerURL = new URL("./service-worker.mjs", import.meta.url)}) {
    const worker = new Worker(workerURL, {type: "module"});
    const channel = new MessageChannel();
    const admin = new VFSAdminClient(channel.port1, worker);
    worker.postMessage({port: channel.port2, wheelURL: new URL(wheelURL, location.href).href,
      pyodideURL: new URL(pyodideURL, location.href).href}, [channel.port2]);
    try {
      await admin.request("status", {}, {timeout: 60000});
      return admin;
    } catch (error) {
      admin.close(error);
      throw error;
    }
  }

  request(method, params = {}, {resource, transfer = [], timeout = 30000} = {}) {
    if (this.closed) return Promise.reject(new Error("VFS administration is closed"));
    return new Promise((resolve, reject) => {
      const id = String(++this.#sequence);
      const timer = setTimeout(() => {
        this.#pending.delete(id);
        reject(new Error("VFS administrative request timed out"));
      }, timeout);
      this.#pending.set(id, {resolve, reject, timer, method, params});
      try { this.port.postMessage({id, method, params, resource}, transfer); }
      catch (error) {
        clearTimeout(timer);
        this.#pending.delete(id);
        reject(error);
      }
    });
  }

  async connect(name) {
    return await this.request("connect", {name});
  }

  async disconnect(id) {
    return await this.request("disconnect", {id});
  }

  async registerDirectory(name, handle) {
    return await this.request("register_directory", {name}, {resource: handle});
  }

  async registerDrive(name, provider, getToken, {rootId = "root"} = {}) {
    const channel = new MessageChannel();
    const peer = new Peer(channel.port1);
    peer.handler = async payload => {
      const {id, params} = JSON.parse(payload);
      try {
        return JSON.stringify({jsonrpc: "2.0", id, result: await getToken(params.provider)});
      } catch {
        return JSON.stringify({jsonrpc: "2.0", id, error: {message: "Token provider failed"}});
      }
    };
    try {
      await this.request("register_drive", {name, provider, root_id: rootId},
        {resource: channel.port2, transfer: [channel.port2]});
    } catch (error) {
      peer.close();
      channel.port1.close();
      throw error;
    }
    (this.tokenPeers ??= new Map()).set(name, peer);
  }

  async stop() {
    await this.request("stop");
    this.close();
  }

  close(error = new Error("VFS administration is closed")) {
    if (this.closed) return;
    this.closed = true;
    for (const call of this.#pending.values()) {
      clearTimeout(call.timer);
      call.reject(error);
    }
    this.#pending.clear();
    for (const peer of this.tokenPeers?.values() ?? []) {
      peer.close();
      peer.channel.close();
    }
    this.port.close();
    this.worker.terminate();
  }
}
