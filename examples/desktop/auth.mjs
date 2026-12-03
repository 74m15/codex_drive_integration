import {Peer} from "../../pacfs/browser/rpc.mjs";

function reply(id, value, error) {
  return JSON.stringify(error ? {jsonrpc: "2.0", id, error: {
    code: -32000, message: error.message, data: {code: error.code ?? "error"},
  }} : {jsonrpc: "2.0", id, result: value});
}

const providerNames = {google: "Google", microsoft: "Microsoft"};

export function desktopAuth({terminalURL, pyodideURL}) {
  const dialog = document.querySelector("#sso-dialog");
  const title = document.querySelector("#sso-title");
  const description = document.querySelector("#sso-description");
  const notice = document.querySelector("#sso-notice");
  let handlerPromise;
  let tokenPeerPromise;

  function interact({provider, scopes, signal}, start) {
    if (signal?.aborted || dialog.open) {
      return Promise.reject(Object.assign(new Error("Accesso già in corso o annullato"), {code: "busy"}));
    }
    title.textContent = "Accedi con " + providerNames[provider];
    description.textContent = (scopes ?? []).join(", ");
    const proceed = dialog.querySelector("[data-continue]");
    const cancel = dialog.querySelector("[data-cancel]");
    proceed.disabled = false;
    return new Promise((resolve, reject) => {
      const abort = () => finish(null, Object.assign(new Error("Accesso annullato"), {code: "cancelled"}));
      const onCancel = event => { event.preventDefault(); abort(); };
      let finished = false;
      function finish(value, error) {
        if (finished) return;
        finished = true;
        signal?.removeEventListener("abort", abort);
        dialog.removeEventListener("cancel", onCancel);
        proceed.onclick = cancel.onclick = null;
        dialog.close();
        if (error) reject(error);
        else resolve(value);
      }
      proceed.onclick = () => {
        proceed.disabled = true;
        try { Promise.resolve(start()).then(value => finish(value), error => finish(null, error)); }
        catch (error) { finish(null, error); }
      };
      cancel.onclick = abort;
      dialog.addEventListener("cancel", onCancel);
      signal?.addEventListener("abort", abort, {once: true});
      dialog.showModal();
    });
  }

  function showNotice(provider, text, actionLabel, action) {
    clearNotice(provider);
    const row = document.createElement("section");
    const textNode = document.createElement("span");
    const button = document.createElement("button");
    row.dataset.provider = provider;
    textNode.textContent = text;
    button.textContent = actionLabel;
    button.onclick = action;
    row.append(textNode, button);
    notice.append(row);
  }

  function clearNotice(provider) {
    for (const row of notice.children) {
      if (row.dataset.provider === provider) {
        row.remove();
        return;
      }
    }
  }

  function handlers() {
    handlerPromise ??= (async () => {
      const {createSSO} = await import(new URL("sso.js", terminalURL));
      const configUrl = new URL("./sso.json", import.meta.url);
      const {handlers} = createSSO({
        configUrl,
        ui: {interact, notice: showNotice, clearNotice},
      });
      const response = await fetch(configUrl, {cache: "no-cache"});
      let config;
      if (response.ok) {
        try { config = await response.json(); }
        catch (error) {
          throw new Error("Il server non restituisce JSON valido per examples/desktop/sso.json.", {cause: error});
        }
      }
      if (response.ok && !config?.microsoft?.redirect_uri) {
        await handlers["sso.configure"]({provider: "microsoft",
          config: {redirect_uri: new URL("auth/redirect.html", terminalURL).href}});
      }
      return handlers;
    })().catch(error => {
      handlerPromise = undefined;
      throw error;
    });
    return handlerPromise;
  }

  function accept(port) {
    const peer = new Peer(port);
    const controller = new AbortController();
    peer.handler = async payload => {
      const {id, method, params} = JSON.parse(payload);
      try {
        const methods = await handlers();
        if (!Object.hasOwn(methods, method)) throw new Error("Operazione SSO sconosciuta");
        return reply(id, await methods[method](params, {signal: controller.signal}));
      } catch (error) {
        return reply(id, null, error);
      }
    };
    return {peer, close() {
      controller.abort();
      peer.close();
      port.close();
    }};
  }

  function tokenPeer() {
    tokenPeerPromise ??= (async () => {
      const channel = new MessageChannel();
      const worker = new Worker(new URL("./auth-worker.mjs", import.meta.url), {type: "module"});
      const connection = accept(channel.port1);
      try {
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error("Timeout in avvio del worker SSO")), 60000);
          worker.onmessage = ({data}) => {
            clearTimeout(timer);
            if (data.ready) resolve();
            else reject(new Error(data.error));
          };
          worker.onerror = event => {
            clearTimeout(timer);
            reject(new Error(event.message));
          };
          worker.postMessage({port: channel.port2, pyodideURL,
            packageURL: new URL("pylib/pyterm/", terminalURL).href}, [channel.port2]);
        });
      } catch (error) {
        connection.close();
        worker.terminate();
        throw error;
      }
      return connection.peer;
    })().catch(error => {
      tokenPeerPromise = undefined;
      throw error;
    });
    return tokenPeerPromise;
  }

  return {
    accept,
    async token(provider, scope) {
      const peer = await tokenPeer();
      const response = JSON.parse(await peer.exchangeJSON(JSON.stringify({
        jsonrpc: "2.0", id: "token", method: "token.get", params: {provider, scope},
      })));
      if (response.error) throw Object.assign(new Error(response.error.message), {code: response.error.data?.code});
      return response.result;
    },
  };
}
