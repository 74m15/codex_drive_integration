import {Peer, decodeBytes, encodeBytes} from "./rpc.mjs";

const REQUEST = "pacfs.projection";
const O_ACCMODE = 3, O_CREAT = 64, O_EXCL = 128, O_TRUNC = 512, O_APPEND = 1024;
const openHooks = new WeakMap();
const flagNames = {r: 0, "r+": 2, w: 577, "w+": 578, a: 1089, "a+": 1090};

function sharedCall(port, operation, params, timeout) {
  const state = new Int32Array(new SharedArrayBuffer(8));
  const buffer = new SharedArrayBuffer(512 * 1024);
  port.postMessage({type: REQUEST, operation, params, state: state.buffer, buffer});
  if (Atomics.wait(state, 0, 0, timeout) === "timed-out") {
    return {error: {kind: "TimeoutError"}};
  }
  if (Atomics.load(state, 0) !== 1) return {error: {kind: "OSError"}};
  const bytes = new Uint8Array(buffer, 0, Atomics.load(state, 1)).slice();
  return JSON.parse(new TextDecoder().decode(bytes));
}

function registerOpenHook(fs, path, hook) {
  let state = openHooks.get(fs);
  if (!state) {
    state = {original: fs.open, hooks: new Map()};
    fs.open = function (file, flags, mode) {
      const full = absolutePath(fs, typeof file === "string" ? file : fs.getPath(file));
      const match = [...state.hooks.keys()]
        .filter(root => full === root || full.startsWith(root + "/"))
        .sort((a, b) => b.length - a.length)[0];
      const native = () => state.original.call(fs, file, flags, mode);
      return match ? state.hooks.get(match)(full.slice(match.length) || "/", flags, native) : native();
    };
    openHooks.set(fs, state);
  }
  state.hooks.set(path, hook);
  return () => {
    state.hooks.delete(path);
    if (!state.hooks.size) {
      fs.open = state.original;
      openHooks.delete(fs);
    }
  };
}

function installEmscripten(pyodide, port, mountpoint, timeout) {
  const fs = pyodide.FS;
  const errno = JSON.parse(pyodide.runPython(`
import errno, json
json.dumps({name: getattr(errno, name) for name in (
 'ENOENT', 'EEXIST', 'ENOTDIR', 'EISDIR', 'EROFS', 'EACCES', 'EBUSY', 'EINVAL',
 'EIO', 'ETIMEDOUT', 'ESPIPE', 'ENOSYS', 'EXDEV', 'EAGAIN')})
`));
  const names = {FileNotFoundError: "ENOENT", FileExistsError: "EEXIST", NotADirectoryError: "ENOTDIR",
    IsADirectoryError: "EISDIR", PermissionError: "EACCES", TimeoutError: "ETIMEDOUT",
    ConflictError: "EAGAIN", ValueError: "EINVAL", NotImplementedError: "ENOSYS", MountError: "EXDEV"};
  const fail = code => { throw new fs.ErrnoError(errno[code]); };
  const handles = new Set();

  function call(operation, params) {
    let reply;
    try { reply = sharedCall(port, operation, params, timeout); }
    catch { fail("EIO"); }
    if (reply.error) throw new fs.ErrnoError(reply.error.errno ?? errno[names[reply.error.kind] ?? "EIO"]);
    return reply.result;
  }

  call("stat", {path: "/"});
  if (openHooks.get(fs)?.hooks.has(mountpoint)) fail("EBUSY");
  const parent = fs.lookupPath(mountpoint, {parent: true}).node;
  let createdDirectory = false;
  try { fs.stat(mountpoint); }
  catch (error) {
    if (error.errno !== errno.ENOENT) throw error;
    if (!parent || !fs.isDir(parent.mode)) fail("ENOTDIR");
    fs.mkdir(mountpoint);
    createdDirectory = true;
  }
  if (fs.readdir(mountpoint).some(name => name !== "." && name !== "..")) fail("EBUSY");

  const openFrames = [];
  const inodes = new Map();
  let nextInode = 1;
  const path = node => node.parent === node ? "/" : childPath(node.parent, node.name);
  const childPath = (node, name) => (path(node) === "/" ? "" : path(node)) + "/" + name;
  const openScope = node => openFrames.at(-1)?.path === path(node) ? openFrames.at(-1) : null;

  function createNode(parent, name, mode) {
    const node = fs.createNode(parent, name, mode, 0);
    node.node_ops = ops;
    node.stream_ops = streams;
    if (parent) fs.hashRemoveNode(node);
    return node;
  }

  const ops = {
    getattr(node) {
      const current = path(node);
      const entry = call("stat", {path: current});
      const size = entry.size ?? 0;
      if (!inodes.has(current)) inodes.set(current, nextInode++);
      const time = new Date(0);
      return {dev: 5931, ino: inodes.get(current), mode: node.mode, nlink: 1, uid: 0, gid: 0, rdev: 0,
        size, atime: time, ctime: time, mtime: time, blksize: 4096, blocks: Math.ceil(size / 512)};
    },
    setattr(node, attr, stream) {
      if (attr.size !== undefined && !openScope(node)) {
        if (!stream?.pacfs) fail("ENOSYS");
        call("truncate", {handle: stream.pacfs.handle, size: attr.size});
      }
      if (attr.mode !== undefined) node.mode = attr.mode;
    },
    lookup(node, name) {
      const entry = call("stat", {path: childPath(node, name)});
      return createNode(node, name, entry.kind === "directory" ? 0o40777 : 0o100666);
    },
    mknod(node, name, mode) {
      const target = childPath(node, name);
      if (fs.isDir(mode)) call("mkdir", {path: target});
      else if (fs.isFile(mode)) {
        const scope = openFrames.at(-1);
        if (scope?.path === target) scope.created = true;
        else {
          const {handle} = call("open_file", {path: target, mode: "x"});
          call("close_file", {handle});
        }
      } else fail("ENOSYS");
      return createNode(node, name, mode);
    },
    readdir(node) { return [".", "..", ...call("list", {path: path(node)}).map(item => item.name)]; },
    unlink(node, name) {
      const target = childPath(node, name);
      call("remove", {path: target});
      inodes.delete(target);
    },
    rmdir(node, name) {
      const target = childPath(node, name);
      call("remove", {path: target});
      inodes.delete(target);
    },
    rename(old, parent, name) {
      const source = path(old);
      const target = childPath(parent, name);
      if (source !== target) {
        call("rename", {source, target});
        for (const key of inodes.keys()) {
          if (key === source || key.startsWith(source + "/")) inodes.delete(key);
        }
      }
      old.name = name;
      old.parent = parent;
    },
  };

  const streams = {
    open(stream) {
      if (fs.isDir(stream.node.mode)) return;
      const frame = openScope(stream.node);
      const flags = frame?.flags ?? stream.flags;
      const access = flags & O_ACCMODE;
      const kind = frame?.created && flags & O_EXCL ? "x"
        : flags & O_TRUNC ? "w" : flags & O_APPEND ? "a" : "r";
      const update = access === 2 || (kind === "r" && access === 1);
      const mode = (access !== 0 && frame?.created && kind === "r" ? "w" : kind) + (update ? "+" : "");
      stream.pacfs = call("open_file", {path: path(stream.node), mode});
      handles.add(stream.pacfs.handle);
    },
    read(stream, bytes, offset, length, position) {
      const data = decodeBytes(call("read_at", {handle: stream.pacfs.handle, offset: position,
        length: Math.min(length, stream.pacfs.block_size)}).data_b64);
      bytes.set(data, offset);
      return data.length;
    },
    write(stream, bytes, offset, length, position) {
      let written = 0;
      while (written < length) {
        const count = Math.min(length - written, stream.pacfs.block_size);
        const block = new Uint8Array(bytes.buffer, bytes.byteOffset + offset + written, count);
        const result = call("write_at", {handle: stream.pacfs.handle, offset: position + written,
          data_b64: encodeBytes(block)});
        written += result.written;
      }
      return written;
    },
    llseek(stream, offset, whence) {
      const size = whence === 2 && stream.pacfs ? call("size", {handle: stream.pacfs.handle}) : 0;
      if (size === null) fail("ESPIPE");
      const position = offset + (whence === 1 ? stream.position : size);
      if (position < 0) fail("EINVAL");
      return position;
    },
    close(stream) {
      if (!stream.pacfs) return;
      const {handle} = stream.pacfs;
      try { call("close_file", {handle}); }
      catch (error) {
        // The Emscripten descriptor is released even when close fails.
        try { call("abort_file", {handle}); } catch { /* the service owns cleanup */ }
        throw error;
      } finally { handles.delete(handle); }
    },
  };
  fs.mount({mount: () => createNode(null, "/", 0o40777)}, {}, mountpoint);
  const unregister = registerOpenHook(fs, mountpoint, (relative, flags, native) => {
    openFrames.push({path: relative, flags: typeof flags === "string" ? flagNames[flags] : flags});
    try { return native(); }
    finally { openFrames.pop(); }
  });
  return {mode: "emscripten", close() {
    if (handles.size) fail("EBUSY");
    fs.unmount(mountpoint);
    unregister();
    if (createdDirectory) fs.rmdir(mountpoint);
  }};
}

function absolutePath(fs, path) {
  const parts = (path.startsWith("/") ? path : fs.cwd() + "/" + path).split("/");
  const result = [];
  for (const part of parts) {
    if (part === "..") result.pop();
    else if (part && part !== ".") result.push(part);
  }
  return "/" + result.join("/");
}

export async function mountProjection(pyodide, port, path, {timeout = 15000} = {}) {
  const mountpoint = absolutePath(pyodide.FS, path);
  if (mountpoint === "/") throw new Error("Choose a projection below the runtime root");
  const shared = globalThis.crossOriginIsolated && typeof SharedArrayBuffer !== "undefined" &&
    typeof Atomics.wait === "function" && typeof DedicatedWorkerGlobalScope !== "undefined" &&
    self instanceof DedicatedWorkerGlobalScope && typeof pyodide.FS.createNode === "function" &&
    typeof pyodide.FS.hashRemoveNode === "function";
  if (shared) return installEmscripten(pyodide, port, mountpoint, timeout);

  const peer = new Peer(port);
  pyodide.globals.set("_pacfs_projection_peer", peer);
  pyodide.globals.set("_pacfs_projection_path", mountpoint);
  try {
    const projection = await pyodide.runPythonAsync(`
from pacfs.projection import mount_python
mount_python(_pacfs_projection_peer, _pacfs_projection_path)
`);
    return {mode: "python", close() { projection.close(); projection.destroy(); peer.close(); }};
  } catch (error) {
    peer.close();
    throw error;
  } finally {
    pyodide.globals.delete("_pacfs_projection_peer");
    pyodide.globals.delete("_pacfs_projection_path");
  }
}
