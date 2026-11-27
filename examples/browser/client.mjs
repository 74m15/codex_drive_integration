import {Peer} from "../../pacfs/browser/rpc.mjs";

self.onmessage = async ({data: {port}}) => {
  const peer = new Peer(port);
  try {
    await peer.writeFile("/shared/from-worker.txt", new TextEncoder().encode("Ciao dal secondo worker"));
    postMessage(await peer.call("list", {path: "/shared"}));
  } catch (error) {
    postMessage({error: error.message});
  } finally {
    peer.close();
    port.close();
  }
};
