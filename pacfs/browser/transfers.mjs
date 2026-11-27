const chunkSize = 1024 * 1024;
const maxUpload = 1024 ** 3;
const ttl = 600000;

export function transferHandler(backend, {decodeBytes, encodeBytes, FsError}) {
  const sessions = new Map();

  function prune() {
    const now = Date.now();
    for (const [id, entry] of sessions) {
      if (!entry.busy && now - entry.touched >= ttl) sessions.delete(id);
    }
  }

  function allocate(id, entry) {
    if (sessions.size >= 32) {
      const disposable = [...sessions].find(([, value]) => value.receipt && !value.busy);
      if (!disposable) throw new FsError("TransferLimitError", "Too many active transfers");
      sessions.delete(disposable[0]);
    }
    sessions.set(id, entry);
    return entry;
  }

  return async (method, params) => {
    prune();
    const {path, offset, data_b64, version, create_only, size, checksum} = params;
    let id = params.transfer_id;
    if (method === "open_read") {
      id = crypto.randomUUID();
      const blob = backend.readBlob ? await backend.readBlob(path) : new Blob([await backend.read(path)]);
      allocate(id, {mode: "read", blob, touched: Date.now()});
      return {transfer_id: id, chunk_size: chunkSize};
    }
    if (method === "open_write") {
      id ??= crypto.randomUUID();
      if (typeof id !== "string" || !id.length || id.length > 128) {
        throw new FsError("ValueError", "Invalid transfer ID");
      }
      const options = JSON.stringify([path, version ?? null, Boolean(create_only)]);
      let entry = sessions.get(id);
      if (!entry) {
        entry = allocate(id, {mode: "write", options, parts: [], size: 0, checksum: null});
      } else if (entry.mode !== "write" || entry.options !== options) {
        throw new FsError("ConflictError", "Transfer ID is already in use");
      }
      entry.touched = Date.now();
      return {transfer_id: id, chunk_size: chunkSize, offset: entry.size, committed: Boolean(entry.receipt)};
    }
    const entry = sessions.get(id);
    if (!entry) {
      if (method === "close_transfer") return null;
      throw new FsError("FileNotFoundError", "Transfer not found");
    }
    entry.touched = Date.now();
    if (entry.busy) throw new FsError("ConflictError", "Transfer request already in progress");
    if (method === "close_transfer") {
      if (!entry.receipt) sessions.delete(id);
      return null;
    }
    entry.busy = true;
    try {
      if (method === "read_chunk" && entry.mode === "read") {
        if (!Number.isSafeInteger(offset) || offset < 0 || offset > entry.blob.size) {
          throw new FsError("ValueError", "Invalid download offset");
        }
        const bytes = new Uint8Array(await entry.blob.slice(offset, offset + chunkSize).arrayBuffer());
        return {data_b64: encodeBytes(bytes), eof: !bytes.length};
      }
      if (entry.mode !== "write") throw new FsError("ValueError", "Invalid transfer method");
      if (method === "write_chunk") {
        if (entry.receipt) throw new FsError("ConflictError", "Upload already committed");
        if (typeof data_b64 !== "string" || data_b64.length > Math.ceil(chunkSize / 3) * 4) {
          throw new FsError("TransferLimitError", "Chunk is too large");
        }
        const data = decodeBytes(data_b64);
        if (!Number.isSafeInteger(offset) || offset < 0 || offset > entry.size ||
            !data.length || data.length > chunkSize) {
          throw new FsError("ValueError", "Invalid upload offset or chunk size");
        }
        if (offset < entry.size) {
          const end = offset + data.length;
          if (end > entry.size) throw new FsError("ConflictError", "Chunk overlaps staged data");
          const staged = new Uint8Array(await new Blob(entry.parts).slice(offset, end).arrayBuffer());
          if (staged.some((byte, index) => byte !== data[index])) {
            throw new FsError("ConflictError", "Chunk differs from staged data");
          }
        } else {
          if (entry.size + data.length > maxUpload) {
            throw new FsError("TransferLimitError", "Upload is too large");
          }
          entry.parts.push(new Blob([data]));
          entry.size += data.length;
        }
        return {offset: entry.size};
      }
      if (method === "finish_write") {
        if (size !== entry.size) throw new FsError("ValueError", "Upload length does not match");
        if (entry.receipt) {
          if ((checksum ?? null) !== entry.checksum) throw new FsError("ConflictError", "Checksum changed");
          return entry.receipt;
        }
        const [target, expected, exclusive] = JSON.parse(entry.options);
        const blob = new Blob(entry.parts);
        const options = {version: expected, createOnly: exclusive};
        entry.receipt = backend.writeBlob ? await backend.writeBlob(target, blob, options) :
          await backend.write(target, new Uint8Array(await blob.arrayBuffer()), options);
        entry.checksum = checksum ?? null;
        entry.parts = [];
        return entry.receipt;
      }
      throw new FsError("ValueError", "Invalid transfer method");
    } finally {
      entry.busy = false;
    }
  };
}
