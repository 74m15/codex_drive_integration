import {deepEqual, equal, rejects, throws} from "node:assert/strict";
import {webcrypto} from "node:crypto";
import {test} from "node:test";

import {benchmarkVFS, speedFiles, speedMetrics, speedRepetitions} from "../examples/desktop/speed-benchmark.mjs";

globalThis.crypto ??= webcrypto;

function testPeer(onCall = () => {}) {
  const parentOf = path => path.slice(0, path.lastIndexOf("/")) || "/";
  const entry = (path, kind = "directory", size = null) => ({name: path.split("/").at(-1), kind, size});
  const entries = new Map([
    ["/work", entry("/work")], ["/documenti", entry("/documenti")],
    ["/work/keep.txt", entry("/work/keep.txt", "file", 12)],
    ["/documenti/keep.txt", entry("/documenti/keep.txt", "file", 20)],
  ]);
  const before = [...entries];
  const transfers = new Map();
  const checked = path => {
    if (!entries.has(path)) throw Object.assign(new Error(path), {name: "FileNotFoundError"});
    return entries.get(path);
  };
  const create = (path, kind, size) => {
    if (entries.has(path)) throw Object.assign(new Error(path), {name: "FileExistsError"});
    checked(parentOf(path));
    entries.set(path, entry(path, kind, size));
  };

  return {
    entries, before, transfers,
    async call(method, params) {
      const {path, transfer_id, size, offset, data_b64} = params;
      const transfer = transfers.get(transfer_id);
      onCall(method, params, transfer?.path);
      switch (method) {
        case "stat": return checked(path);
        case "mkdir": return create(path, "directory");
        case "list":
          checked(path);
          return [...entries].filter(([target]) => parentOf(target) === path).map(([, info]) => info);
        case "open_write":
          equal(params.create_only, true);
          transfers.set(transfer_id, {path, length: 0});
          return {chunk_size: 4_000_000};
        case "write_chunk":
          equal(offset, transfer.length);
          transfer.length += data_b64.length / 4 * 3 - (data_b64.endsWith("==") ? 2 : Number(data_b64.endsWith("=")));
          break;
        case "finish_write":
          equal(transfer.length, size);
          create(transfer.path, "file", size);
          onCall("committed", params, transfer.path);
          break;
        case "close_transfer": transfers.delete(transfer_id); break;
        case "remove":
          checked(path);
          equal([...entries.keys()].some(target => parentOf(target) === path), false);
          entries.delete(path);
          break;
        default: throw new Error(method);
      }
    },
    async *readChunks(path) { yield {length: checked(path).size}; },
  };
}

test("VFS Speed performs all five file sizes and all operations on both branches", async () => {
  deepEqual(speedRepetitions, [20, 50, 100, 200, 500, 1000]);
  throws(() => speedMetrics(10), RangeError);
  const sizes = new Map();
  const peer = testPeer((method, {size}, path) => {
    if (method === "committed") {
      const branch = path.split("/")[1];
      if (!sizes.has(branch)) sizes.set(branch, []);
      sizes.get(branch).push(size);
    }
  });
  const metrics = speedMetrics(20);
  equal(await benchmarkVFS(peer, metrics, new AbortController().signal), "Completato · cartelle del test rimosse.");
  for (const branch of metrics.branches) {
    equal(branch.completed, 540);
    equal(branch.completed, branch.total);
    equal(branch.reads, 100);
    equal(branch.writes, 100);
    deepEqual(sizes.get(branch.path.slice(1)), Array.from({length: 20}, () => speedFiles.map(file => file.bytes)).flat());
  }
  deepEqual([...peer.entries], peer.before);
  equal(peer.transfers.size, 0);
});

test("Stop during a write on the second branch closes transfers and removes files and folders from both branches", async () => {
  const controller = new AbortController();
  const peer = testPeer((method, params, path) => {
    if (method === "write_chunk" && path.startsWith("/documenti/")) controller.abort();
  });
  const metrics = speedMetrics(20);
  equal(await benchmarkVFS(peer, metrics, controller.signal), "Interrotto · cartelle del test rimosse.");
  equal(metrics.branches[0].completed, 540);
  equal(metrics.branches[1].writes, 0);
  deepEqual([...peer.entries], peer.before);
  equal(peer.transfers.size, 0);
});

test("an error after a write commits still removes the committed file", async () => {
  const peer = testPeer(method => {
    if (method === "committed") throw new Error("Write acknowledgement lost");
  });
  await rejects(benchmarkVFS(peer, speedMetrics(20), new AbortController().signal), /Write acknowledgement lost/);
  deepEqual([...peer.entries], peer.before);
  equal(peer.transfers.size, 0);
});
