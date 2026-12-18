(() => {
  const worker = new Worker("worker.js");
  const waiting = new Map();
  let seq = 0;
  const realFetch = window.fetch.bind(window);
  const note = document.createElement("div");
  note.textContent = "Loading the dashboard…";
  note.style.cssText = "position:fixed;left:50%;top:12px;transform:translateX(-50%);z-index:9999;padding:8px 14px;"
    + "border-radius:8px;background:#2a78d6;color:#fff;font:14px system-ui,sans-serif";
  document.addEventListener("DOMContentLoaded", () => document.body.appendChild(note));
  worker.onmessage = e => {
    const m = e.data;
    if ("ready" in m) {
      window.SD_READY = m.ready;
      if (m.ready) note.remove(); else note.textContent = "Could not start: " + m.error;
      return;
    }
    const done = waiting.get(m.id);
    if (done) { waiting.delete(m.id); done(m); }
  };
  window.fetch = (input, opts = {}) => {
    const url = typeof input === "string" ? input : input.url;
    if (!url.startsWith("/api/")) return realFetch(input, opts);
    return new Promise(ok => {
      const id = ++seq;
      waiting.set(id, m => ok(new Response(m.text, {status: m.status, headers: {"Content-Type": m.ctype}})));
      worker.postMessage({id, method: (opts.method || "GET").toUpperCase(), url, body: opts.body || ""});
    });
  };
})();
