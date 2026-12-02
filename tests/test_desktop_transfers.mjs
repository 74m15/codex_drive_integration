import {deepEqual, equal, ok, rejects, throws} from "node:assert/strict";
import {test} from "node:test";

import {archiveParts, filesFromDrop, uploadItems} from "../examples/desktop/explorer-transfers.mjs";
import {decodeBytes, Peer} from "../pacfs/browser/rpc.mjs";

test("an RPC peer rejects new transfers immediately after it closes", async () => {
  const {port1, port2} = new MessageChannel();
  try {
    const peer = new Peer(port1);
    peer.close();
    await rejects(peer.call("list", {path: "/"}), /RPC peer closed/);
  } finally {
    port1.close();
    port2.close();
  }
});

test("ZIP entry paths must stay relative to the extraction folder", () => {
  deepEqual(archiveParts("archivio/sottocartella/"), ["archivio", "sottocartella"]);
  for (const path of ["../file.txt", "a/../file.txt", "a/./file.txt", "/file.txt",
    "C:/file.txt", "a\\file.txt", "a//file.txt", "a\0file.txt"]) {
    throws(() => archiveParts(path), Error, path);
  }
});

test("a drop can include multiple folders, empty subfolders and files", async () => {
  const blob = new Blob(["note"]);
  const file = {isFile: true, name: "note.txt", file: resolve => resolve(blob)};
  const directory = (name, children) => ({
    name, createReader() {
      const batches = [children, []];
      return {readEntries: resolve => resolve(batches.shift())};
    },
  });
  const drag = [directory("first", [directory("empty", [])]), directory("second", [file]), file]
    .map(entry => ({kind: "file", webkitGetAsEntry: () => entry}));
  deepEqual(await filesFromDrop(drag, []), [
    {path: "/first", directory: true},
    {path: "/first/empty", directory: true},
    {path: "/second", directory: true},
    {path: "/second/note.txt", file: blob},
    {path: "/note.txt", file: blob},
  ]);
});

test("uploads report chunk progress and use create-only writes after a collision", async () => {
  const calls = [];
  const peer = {async call(method, params) {
    calls.push([method, params]);
    if (method === "open_write") return {transfer_id: params.path, chunk_size: 2};
    if (method === "finish_write" && params.transfer_id.endsWith("existing.txt")) {
      throw Object.assign(new Error("Already exists"), {name: "FileExistsError"});
    }
  }};
  const files = ["existing.txt", "new.txt"].map(name => ({
    path: "/" + name,
    file: Object.assign(new Blob(["abcdef"]), {name}),
  }));
  const progress = [];
  const summary = await uploadItems(peer, "/work", files, () => {}, (...args) => progress.push(args));
  equal(summary.uploaded, 1);
  deepEqual(summary.errors.map(result => result.path), ["/work/existing.txt"]);
  ok(calls.filter(([method]) => method === "open_write").every(([, params]) => params.create_only));
  deepEqual(calls.filter(([method, params]) => method === "write_chunk" && params.transfer_id === "/work/new.txt")
    .map(([, params]) => [params.offset, new TextDecoder().decode(decodeBytes(params.data_b64))]),
  [[0, "ab"], [2, "cd"], [4, "ef"]]);
  deepEqual(calls.filter(([method]) => method === "close_transfer").map(([, params]) => params.transfer_id),
    ["/work/existing.txt", "/work/new.txt"]);
  ok(progress.some(([name, done]) => name === "/new.txt" && done > 1 && done < 2));
  deepEqual(progress.at(-1), ["/new.txt", 2, 2]);
});
