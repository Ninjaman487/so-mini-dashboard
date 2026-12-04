importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.2/full/pyodide.js");

let py, web, dirty = false, saving = false;
const ready = (async () => {
  py = await loadPyodide();
  py.FS.mkdirTree("/data");
  py.FS.mount(py.FS.filesystems.IDBFS, {}, "/data");
  await new Promise((ok, bad) => py.FS.syncfs(true, e => (e ? bad(e) : ok())));
  const zip = await (await fetch("app.zip", {cache: "no-cache"})).arrayBuffer();
  py.unpackArchive(zip, "zip", {extractDir: "/app"});
  py.runPython("import sys; sys.path.insert(0, '/app')");
  web = py.pyimport("stellar_dashboard.web");
  web.start("/data");
  setInterval(() => { if (web.tick() > 0) dirty = true; }, 1000);
  setInterval(save, 5000);
})();
ready.then(() => postMessage({ready: true}), e => postMessage({ready: false, error: String(e)}));

function save() {
  if (!dirty || saving) return;
  dirty = false; saving = true;
  py.FS.syncfs(false, () => { saving = false; });
}

onmessage = async e => {
  const {id, method, url, body} = e.data;
  try {
    await ready;
    const out = web.handle(method, url, body || "").toJs();
    if (method === "POST") dirty = true;
    postMessage({id, status: out[0], ctype: out[1], text: out[2]});
  } catch (err) {
    postMessage({id, status: 500, ctype: "application/json", text: JSON.stringify({ok: false, why: String(err)})});
  }
};
