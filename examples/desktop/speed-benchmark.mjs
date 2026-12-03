import {encodeBytes} from "../../pacfs/browser/rpc.mjs";

export const speedBranches = ["/work", "/documenti"];
export const speedRepetitions = [20, 50, 100, 200, 500, 1000];
export const speedFiles = [
  {name: "piccolo", bytes: 4_000, label: "4 kB"},
  {name: "medio", bytes: 40_000, label: "40 kB"},
  {name: "grande", bytes: 400_000, label: "400 kB"},
  {name: "molto-grande", bytes: 4_000_000, label: "4 MB"},
  {name: "enorme", bytes: 40_000_000, label: "40 MB"},
];

export function speedMetrics(repetitions) {
  if (!speedRepetitions.includes(repetitions)) throw new RangeError("Numero di ripetizioni non valido.");
  // Two folder operations and five file operations per size in each trial.
  const total = repetitions * (2 + 5 * speedFiles.length);
  return {
    repetitions,
    status: "Preparazione dei rami VFS…",
    branches: speedBranches.map(path => ({
      path, total, completed: 0, fraction: 0, reads: 0, writes: 0, started: null, ended: null,
    })),
  };
}

async function writeSample(peer, path, size, signal, progress, payload) {
  const transfer_id = crypto.randomUUID();
  try {
    const {chunk_size} = await peer.call("open_write", {path, transfer_id, create_only: true});
    for (let offset = 0; offset < size; offset += chunk_size) {
      signal.throwIfAborted();
      const length = Math.min(chunk_size, size - offset);
      await peer.call("write_chunk", {transfer_id, offset, data_b64: payload(length)});
      progress(offset + length, size);
    }
    signal.throwIfAborted();
    await peer.call("finish_write", {transfer_id, size});
  } finally {
    await peer.call("close_transfer", {transfer_id}).catch(() => {});
  }
}

async function readSample(peer, path, size, signal, progress) {
  let total = 0;
  for await (const bytes of peer.readChunks(path)) {
    signal.throwIfAborted();
    total += bytes.length;
    progress(total, size);
  }
  if (total !== size) throw new Error("Lettura incompleta di " + path);
}

async function cleanSamples(peer, remaining) {
  const failed = [];
  for (const path of [...remaining].reverse()) {
    try { await peer.call("remove", {path}); }
    catch (error) {
      if (error.name !== "FileNotFoundError") failed.push(path);
    }
  }
  return failed;
}

export async function benchmarkVFS(peer, metrics, signal) {
  const runName = ".pacfs-speed-" + crypto.randomUUID();
  const remaining = new Set();

  async function create(path, action) {
    // Track requests before sending them. A timed-out call may still have committed.
    remaining.add(path);
    try { await action(); }
    catch (error) {
      if (error.name === "FileExistsError") remaining.delete(path);
      throw error;
    }
  }

  async function remove(path) {
    await peer.call("remove", {path});
    remaining.delete(path);
  }

  let failure;
  try {
    for (const branch of metrics.branches) {
      signal.throwIfAborted();
      metrics.status = "Verifica del ramo " + branch.path + "…";
      const info = await peer.call("stat", {path: branch.path});
      if (info.kind !== "directory") throw new Error("Il ramo " + branch.path + " deve essere una cartella.");
    }

    for (const branch of metrics.branches) {
      signal.throwIfAborted();
      metrics.status = "Preparazione del ramo " + branch.path + "…";
      const root = branch.path + "/" + runName;
      const folder = root + "/campione";
      await create(root, () => peer.call("mkdir", {path: root}));
      const payloads = new Map();
      const payload = length => {
        if (!payloads.has(length)) payloads.set(length, encodeBytes(new Uint8Array(length).fill(0xa5)));
        return payloads.get(length);
      };

      branch.started = performance.now();
      try {
        for (let trial = 1; trial <= metrics.repetitions; trial++) {
          const label = branch.path + " · " + trial + "/" + metrics.repetitions;
          async function measure(operation, action, file) {
            signal.throwIfAborted();
            metrics.status = label + " · " + operation + (file ? " " + file.label : "");
            branch.fraction = 0;
            await action();
            branch.completed++;
            branch.fraction = 0;
          }
          const progress = (bytes, total) => { branch.fraction = Math.min(bytes / total, .99); };

          await measure("Creazione cartella", () => create(folder, () => peer.call("mkdir", {path: folder})));
          for (const file of speedFiles) {
            const name = file.name + ".bin";
            const path = folder + "/" + name;
            await measure("Scrittura", () => create(path,
              () => writeSample(peer, path, file.bytes, signal, progress, payload)), file);
            branch.writes++;
            await measure("Metadati", async () => {
              const info = await peer.call("stat", {path});
              if (info.kind !== "file" || info.size !== file.bytes) {
                throw new Error("Dimensione inattesa per " + path);
              }
            }, file);
            await measure("Elenco", async () => {
              const entries = await peer.call("list", {path: folder});
              if (!entries.some(entry => entry.name === name)) throw new Error("File assente dall’elenco: " + path);
            });
            await measure("Lettura", () => readSample(peer, path, file.bytes, signal, progress), file);
            branch.reads++;
            await measure("Cancellazione file", () => remove(path), file);
          }
          await measure("Cancellazione cartella", () => remove(folder));
        }
      } finally {
        branch.ended = performance.now();
        branch.fraction = 0;
      }
    }
  } catch (error) {
    if (error !== signal.reason) failure = new Error(metrics.status + " · " + error.message, {cause: error});
  } finally {
    metrics.status = "Rimozione delle cartelle del test…";
    const failed = await cleanSamples(peer, remaining);
    if (failed.length) throw new Error("Pulizia incompleta: " + failed.join(", "), {cause: failure});
  }
  if (failure) throw failure;
  return signal.aborted ? "Interrotto · cartelle del test rimosse." : "Completato · cartelle del test rimosse.";
}
