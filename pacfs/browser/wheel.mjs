/** Install the bytes fetched and checked for this runtime. */
export async function installWheel(pyodide, wheelURL) {
  const url = new URL(wheelURL);
  const filename = decodeURIComponent(url.pathname.split("/").at(-1));
  if (!/^[\w.-]+\.whl$/.test(filename)) {
    throw new Error("The wheel URL must point to a named .whl file.");
  }

  let response;
  try {
    response = await fetch(url, {cache: "no-cache"});
  } catch (error) {
    throw new Error(`Could not download the wheel at ${url.pathname}. Check the URL and CORS.`, {cause: error});
  }
  if (!response.ok) {
    throw new Error(`Could not download the wheel at ${url.pathname} (HTTP ${response.status}).`);
  }
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes[0] !== 0x50 || bytes[1] !== 0x4b || bytes[2] !== 0x03 || bytes[3] !== 0x04) {
    const type = response.headers.get("Content-Type")?.toLowerCase();
    const format = type?.includes("text/html") ? "HTML" : "a non-ZIP response";
    throw new Error(`The server returned ${format} instead of the wheel at ${url.pathname}. Check the static file route.`);
  }

  try {
    await pyodide.loadPackage("micropip");
  } catch (error) {
    throw new Error("Could not load micropip. Check the files served by the Pyodide distribution.", {cause: error});
  }

  const dir = "/tmp/pacfs-wheel-" + crypto.randomUUID();
  const path = dir + "/" + filename;
  pyodide.FS.mkdir(dir);
  let globals;
  try {
    pyodide.FS.writeFile(path, bytes);
    globals = pyodide.toPy({wheel_uri: "emfs:" + path});
    await pyodide.runPythonAsync("import micropip\nawait micropip.install(wheel_uri)", {globals});
  } catch (error) {
    if (String(error).includes("zipfile.BadZipFile")) {
      throw new Error(`The wheel at ${url.pathname} is corrupt. Build it again and replace the served file.`, {cause: error});
    }
    throw error;
  } finally {
    globals?.destroy();
    if (pyodide.FS.analyzePath(path).exists) pyodide.FS.unlink(path);
    pyodide.FS.rmdir(dir);
  }
}
