import {createElement, File, FileArchive, FileAudio, FileCode, FileImage, FileSpreadsheet,
  FileText, FileVideo, Folder} from "../../dist/desktop/vendor/lucide.mjs";
import {childPath, downloadItems, filesFromDrop, filesFromFolder, filesFromInput, uploadItems} from "./explorer-transfers.mjs";

const formats = [
  {icon: FileImage, type: "Immagine", extensions: "png jpg jpeg gif webp bmp avif ico", media: "img"},
  {icon: FileAudio, type: "Audio", extensions: "mp3 wav oga ogg flac aac m4a opus", media: "audio"},
  {icon: FileVideo, type: "Video", extensions: "mp4 webm ogv mov m4v", media: "video"},
  {icon: FileArchive, type: "Archivio", extensions: "zip gz tar bz2 xz 7z rar"},
  {icon: FileSpreadsheet, type: "Foglio di calcolo", extensions: "xlsx xls ods"},
  {icon: FileSpreadsheet, type: "Dati tabulari", extensions: "csv tsv", text: true},
  {icon: FileCode, type: "Codice", extensions: "py js mjs ts css html xml svg json yaml yml sh c cpp rs go sql toml", text: true},
  {icon: FileText, type: "Testo", extensions: "txt md log rst ini", text: true},
  {icon: FileText, type: "Documento", extensions: "pdf doc docx odt rtf epub"},
].flatMap(format => format.extensions.split(" ").map(extension => [extension, format]));
const fileTypes = new Map(formats);
const collator = new Intl.Collator("it", {numeric: true, sensitivity: "base"});
const number = new Intl.NumberFormat("it", {maximumFractionDigits: 1});

function classify(entry) {
  if (entry.kind === "directory") return {icon: Folder, type: "Cartella"};
  return fileTypes.get(entry.name.split(".").at(-1).toLowerCase()) ?? {icon: File, type: "File"};
}

function formatSize(bytes) {
  if (bytes == null) return "—";
  if (bytes < 1024) return number.format(bytes) + " B";
  const exponent = Math.min(4, Math.floor(Math.log(bytes) / Math.log(1024)));
  return number.format(bytes / 1024 ** exponent) + " " + ["B", "KiB", "MiB", "GiB", "TiB"][exponent];
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, handler, className) {
  const node = element("button", text, className);
  node.type = "button";
  node.onclick = handler;
  return node;
}

function parentPath(path) {
  return path.slice(0, path.lastIndexOf("/")) || "/";
}

function breadcrumbPaths(path) {
  const paths = ["/"];
  for (const part of path.split("/").filter(Boolean)) paths.push(childPath(paths.at(-1), part));
  return paths;
}

function sortEntries(entries) {
  return entries.sort((a, b) => Number(b.kind === "directory") - Number(a.kind === "directory") ||
    collator.compare(a.name, b.name));
}

function showError(error) {
  return {FileExistsError: "Esiste già un elemento con questo nome.",
    FileNotFoundError: "L’elemento non esiste più.", PermissionError: "Accesso negato o percorso in sola lettura.",
    NotADirectoryError: "Il percorso non è una cartella.",
    MountError: "L’operazione richiede una cartella all’interno di un mount VFS."}[error.name] ?? error.message;
}

export function fileExplorer(panel, {readOnly}) {
  const tree = panel.querySelector(".explorer-tree");
  const pathBar = panel.querySelector(".explorer-path");
  const fileArea = panel.querySelector(".explorer-files");
  const listing = panel.querySelector(".explorer-entries");
  const status = panel.querySelector(".explorer-status");
  const progress = panel.querySelector(".explorer-progress");
  const meter = progress.querySelector("progress");
  const detail = panel.querySelector(".explorer-detail");
  const detailBody = panel.querySelector(".explorer-detail-body");
  const zipDialog = panel.querySelector(".explorer-zip");
  const action = name => panel.querySelector('[data-action="' + name + '"]');
  const input = name => panel.querySelector('[data-input="' + name + '"]');
  const expanded = new Set(["/"]);
  const selected = new Set();
  const lifetime = new AbortController();
  let folders = new Map();
  let peer, cwd = "/", entries = [], busy = false, loading = true, closed = false;
  let navigation = 0, detailRequest = 0, previewURL;

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
  }

  function controls() {
    const active = Boolean(peer) && !loading && !closed;
    action("refresh").disabled = !peer || loading;
    action("upload").disabled = action("folder").disabled = !active || busy || readOnly;
    action("download").disabled = !active || busy || selected.size === 0;
    action("properties").disabled = !active || selected.size !== 1;
    const entry = entries.find(item => selected.has(item.name));
    action("preview").disabled = !active || selected.size !== 1 || entry?.kind === "directory";
    const selectAll = action("select-all");
    selectAll.disabled = !active || !entries.length;
    selectAll.checked = entries.length > 0 && selected.size === entries.length;
    selectAll.indeterminate = selected.size > 0 && !selectAll.checked;
  }

  function listingFor(path) {
    const cache = folders;
    if (!cache.has(path)) {
      const item = {};
      item.promise = peer.call("list", {path}).then(items => {
        item.entries = sortEntries(items);
        return item.entries;
      }).catch(error => {
        cache.delete(path);
        throw error;
      });
      cache.set(path, item);
    }
    return cache.get(path).promise;
  }

  function renderTree() {
    function branch(path, label) {
      const item = element("li");
      const row = element("div", undefined, "explorer-branch");
      const open = expanded.has(path);
      const toggle = button(open ? "▾" : "▸", async () => {
        if (expanded.delete(path)) renderTree();
        else {
          expanded.add(path);
          try { await listingFor(path); }
          catch (error) {
            expanded.delete(path);
            if (!closed) message(path + " · " + showError(error), true);
          }
          if (!closed) renderTree();
        }
      }, "tree-expand");
      toggle.setAttribute("aria-label", (open ? "Comprimi " : "Espandi ") + label);
      toggle.setAttribute("aria-expanded", String(open));
      const link = button(label, () => void navigate(path));
      if (cwd === path) link.setAttribute("aria-current", "location");
      row.append(toggle, link);
      item.append(row);
      if (open) {
        const children = element("ul");
        for (const entry of folders.get(path)?.entries ?? []) {
          if (entry.kind === "directory") children.append(branch(childPath(path, entry.name), entry.name));
        }
        item.append(children);
      }
      return item;
    }
    const root = element("ul");
    root.append(branch("/", "VFS"));
    tree.replaceChildren(root);
  }

  function renderFiles() {
    pathBar.replaceChildren(...breadcrumbPaths(cwd).map(path => {
      const crumb = button(path === "/" ? "VFS" : path.split("/").at(-1), () => void navigate(path));
      if (path === cwd) crumb.setAttribute("aria-current", "location");
      return crumb;
    }));
    listing.replaceChildren(...entries.map(entry => {
      const row = element("li");
      const select = element("input");
      select.type = "checkbox";
      select.setAttribute("aria-label", "Seleziona " + entry.name);
      select.checked = selected.has(entry.name);
      row.dataset.selected = String(select.checked);
      select.onchange = () => {
        if (select.checked) selected.add(entry.name);
        else selected.delete(entry.name);
        row.dataset.selected = String(select.checked);
        controls();
      };
      const format = classify(entry);
      const link = button(undefined, () => {
        if (entry.kind === "directory") void navigate(childPath(cwd, entry.name));
        else {
          selected.clear();
          selected.add(entry.name);
          renderFiles();
          void showDetails(entry, true);
          action("hide-detail").focus();
        }
      }, "explorer-entry");
      const icon = createElement(format.icon);
      icon.setAttribute("aria-hidden", "true");
      if (entry.kind === "directory") icon.classList.add("file-type-directory");
      link.append(icon, element("span", entry.name, "entry-name"),
        element("span", format.type, "entry-type"), element("span", formatSize(entry.size), "entry-size"));
      row.append(select, link);
      return row;
    }));
    controls();
  }

  function hideDetail() {
    detailRequest++;
    detail.hidden = true;
    detailBody.replaceChildren();
    if (previewURL) URL.revokeObjectURL(previewURL);
    previewURL = null;
  }

  async function navigate(path, refresh = false) {
    if (!peer || closed) return;
    const request = ++navigation;
    loading = true;
    controls();
    if (refresh) folders = new Map();
    try {
      let items;
      while (!items) {
        try { items = await listingFor(path); }
        catch (error) {
          if (!refresh || path === "/" || error.name !== "FileNotFoundError") throw error;
          path = parentPath(path);
        }
      }
      const breadcrumbs = breadcrumbPaths(path);
      for (const ancestor of breadcrumbs) expanded.add(ancestor);
      await Promise.allSettled([...expanded].map(listingFor));
      if (closed || navigation !== request) return;
      if (cwd !== path || refresh) {
        selected.clear();
        hideDetail();
      }
      cwd = path;
      entries = items;
      renderFiles();
      renderTree();
      message(entries.length === 0 ? "Cartella vuota." : entries.length + (entries.length === 1 ? " elemento" : " elementi"));
    } catch (error) {
      if (!closed && navigation === request) message(path + " · " + showError(error), true);
    } finally {
      if (!closed && navigation === request) {
        loading = false;
        controls();
      }
    }
  }

  async function showDetails(entry, preview) {
    hideDetail();
    const request = detailRequest;
    const path = childPath(cwd, entry.name);
    const format = classify(entry);
    detail.querySelector("h2").textContent = preview ? "Anteprima" : "Proprietà";
    detail.hidden = false;
    detailBody.textContent = "Caricamento…";
    try {
      if (!preview) {
        const info = await peer.call("stat", {path});
        if (request !== detailRequest) return;
        const properties = element("dl");
        for (const [label, value] of [["Nome", info.name], ["Percorso nel VFS", path], ["Tipo", format.type],
          ["Dimensione", info.size == null ? null : number.format(info.size) + " byte"],
          ["Versione", info.version]]) {
          if (value != null) properties.append(element("dt", label), element("dd", value));
        }
        detailBody.replaceChildren(properties);
        return;
      }
      if (!format.text && !format.media) {
        detailBody.textContent = "Anteprima non disponibile per questo formato.";
        return;
      }
      const limit = format.text ? 64 * 1024 : 32 * 1024 ** 2;
      if (format.media && entry.size > limit) {
        detailBody.textContent = "Il file supera il limite di 32 MiB per l’anteprima.";
        return;
      }
      let length = 0, truncated = false;
      const parts = [];
      for await (const chunk of peer.readChunks(path)) {
        if (request !== detailRequest) return;
        const readable = chunk.subarray(0, limit - length);
        parts.push(readable);
        length += readable.length;
        if (readable.length < chunk.length) { truncated = true; break; }
      }
      if (request !== detailRequest) return;
      if (format.media && truncated) {
        detailBody.textContent = "Il file supera il limite di 32 MiB per l’anteprima.";
      } else if (format.text) {
        const text = await new Blob(parts).text();
        if (request !== detailRequest) return;
        detailBody.replaceChildren(element("pre", text), ...(truncated ? [element("p", "Primi 64 KiB del file.")] : []));
      } else {
        const media = element(format.media);
        if (format.media === "img") media.alt = entry.name;
        else media.controls = true;
        previewURL = URL.createObjectURL(new Blob(parts));
        media.src = previewURL;
        media.onerror = () => { if (request === detailRequest) detailBody.textContent = "Il browser non riesce a riprodurre questo file."; };
        detailBody.replaceChildren(media);
      }
    } catch (error) {
      if (request === detailRequest) detailBody.textContent = showError(error);
    }
  }

  function askZip(name) {
    if (closed) return Promise.resolve("skip");
    zipDialog.querySelector("p").textContent = "Vuoi estrarre “" + name + "” in una sottocartella?";
    zipDialog.returnValue = "skip";
    return new Promise(resolve => {
      zipDialog.addEventListener("close", () => resolve(zipDialog.returnValue), {once: true});
      zipDialog.showModal();
    });
  }

  function report(label, done, total) {
    if (closed) return;
    progress.querySelector("span").textContent = label;
    if (total) {
      meter.max = total;
      meter.value = done;
    } else meter.removeAttribute("value");
  }

  async function transfer(label, operation) {
    if (busy || closed || !peer) return;
    busy = true;
    controls();
    progress.hidden = false;
    report(label, 0, null);
    message("");
    try { await operation(); }
    catch (error) {
      if (!closed && error.name !== "AbortError") message(showError(error), true);
    } finally {
      busy = false;
      progress.hidden = true;
      if (!closed) controls();
    }
  }

  function upload(source) {
    const target = cwd;
    return transfer("Preparazione caricamento…", async () => {
      const items = await source();
      if (closed || !items.length) return;
      const result = await uploadItems(peer, target, items, askZip, report, lifetime.signal);
      if (closed) return;
      await navigate(cwd, true);
      const first = result.errors[0];
      const skipped = result.skipped ? " · " + result.skipped + (result.skipped === 1 ? " saltato" : " saltati") : "";
      const failure = first ? " · " + result.errors.length + (result.errors.length === 1 ? " errore" : " errori") +
        " · " + first.path + ": " + showError(first.error) : "";
      message(result.uploaded + (result.uploaded === 1 ? " elemento caricato" : " elementi caricati") + skipped + failure, Boolean(first));
    });
  }

  action("refresh").onclick = () => void navigate(cwd, true);
  action("view").onchange = event => { listing.dataset.view = event.currentTarget.value; };
  action("upload").onclick = () => input("files").click();
  action("folder").onclick = () => {
    if (typeof showDirectoryPicker !== "function") input("folders").click();
    else void upload(async () => {
      let folder;
      try { folder = await showDirectoryPicker(); }
      catch (error) {
        if (error.name !== "SecurityError" && error.name !== "NotSupportedError") throw error;
        input("folders").click();
        return [];
      }
      const items = [];
      for await (const item of filesFromFolder(folder)) items.push(item);
      return items;
    });
  };
  for (const picker of [input("files"), input("folders")]) {
    picker.onchange = () => {
      const files = [...picker.files];
      picker.value = "";
      void upload(() => filesFromInput(files));
    };
  }
  fileArea.ondragover = event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    const accepted = !action("upload").disabled;
    event.dataTransfer.dropEffect = accepted ? "copy" : "none";
    fileArea.toggleAttribute("data-drop", accepted);
  };
  fileArea.ondragleave = event => {
    if (!fileArea.contains(event.relatedTarget)) fileArea.removeAttribute("data-drop");
  };
  fileArea.ondrop = event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    fileArea.removeAttribute("data-drop");
    if (!action("upload").disabled) {
      void upload(() => filesFromDrop(event.dataTransfer.items, event.dataTransfer.files));
    }
  };
  action("select-all").onchange = event => {
    selected.clear();
    if (event.currentTarget.checked) for (const entry of entries) selected.add(entry.name);
    renderFiles();
  };
  action("properties").onclick = () => void showDetails(entries.find(entry => selected.has(entry.name)), false);
  action("preview").onclick = () => void showDetails(entries.find(entry => selected.has(entry.name)), true);
  action("hide-detail").onclick = hideDetail;
  action("download").onclick = () => {
    const selection = entries.filter(entry => selected.has(entry.name));
    const directory = cwd;
    void transfer("Preparazione download…", async () => {
      await downloadItems(peer, directory, selection, report);
      if (!closed) message("Download completato.");
    });
  };
  controls();
  message("Connessione al VFS…");

  return {
    connect(connection) {
      peer = connection;
      void navigate("/");
    },
    fail(error) { message(showError(error), true); },
    focus() { (pathBar.querySelector('[aria-current="location"]') ?? action("view")).focus(); },
    close() {
      closed = true;
      lifetime.abort();
      hideDetail();
      if (zipDialog.open) zipDialog.close("skip");
    },
  };
}
