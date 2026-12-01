import {mountProjection} from "../../pacfs/browser/projection.mjs";

self.onmessage = async ({data: {port, wheelURL, pyodideURL, code}}) => {
  try {
    const {loadPyodide} = await import(pyodideURL);
    const runtime = await loadPyodide();
    await runtime.loadPackage("micropip");
    runtime.globals.set("wheel_url", wheelURL);
    await runtime.runPythonAsync("import micropip\nawait micropip.install(wheel_url)");
    const projection = await mountProjection(runtime, port, "/virtual");
    try {
      await runtime.runPythonAsync(code);
      postMessage({mode: projection.mode});
    } finally {
      projection.close();
    }
  } catch (error) {
    postMessage({error: error.message});
  } finally {
    port.close();
  }
};
