"use strict";
// Seed search worker. The page starts one per processor core; seeds.wasm does the work (see seeds/).
let W, mem, stop = false;
const text = s => { const p = W.text(), b = new TextEncoder().encode(s.slice(0, 60)); const m = new Uint8Array(mem.buffer, p, 64); m.fill(0); m.set(b); return p; };
const read = p => { if (!p) return null; const m = new Uint8Array(mem.buffer); let e = p; while (m[e]) e++; return new TextDecoder().decode(m.slice(p, e)); };
async function load() {
  const wasi = new Proxy({}, { get: (_, k) => k === "proc_exit" ? () => { throw new Error("The seed search stopped unexpectedly"); } : () => 0 });
  const bytes = await (await fetch("/seeds.wasm")).arrayBuffer();
  W = (await WebAssembly.instantiate(bytes, { wasi_snapshot_preview1: wasi })).instance.exports;
  mem = W.memory; W._initialize();
}
function setup(version, conds) {
  const mc = W.version(text(version)), r = crypto.getRandomValues(new Uint32Array(2));
  W.setup(mc, r[0], r[1]);
  for (const c of conds) W.add(c.kind, c.id, c.radius);
}
function result(n) {
  const p = W.result(), v = new DataView(mem.buffer);
  return { seed: v.getBigInt64(p, true).toString(), spawn: [v.getInt32(p + 8, true), v.getInt32(p + 12, true)],
    at: [...Array(n).keys()].map(i => [0, 4, 8].map(o => v.getInt32(p + 16 + i * 12 + o, true))) };
}
const jobs = {
  // Everything that can be searched for in this version: [kind, id, name]
  list({ version }) {
    const mc = W.version(text(version)), all = [];
    for (const [kind, n] of [[0, 48], [1, 256]]) for (let id = 0; id < n; id++) { const t = read(W.name(mc, kind, id)); if (t) all.push([kind, id, t]); }
    postMessage({ list: all });
  },
  async search({ version, conds }) {
    setup(version, conds);
    let n = 20;
    while (!stop) {
      const t = performance.now(), r = W.search(n), ms = performance.now() - t;
      postMessage({ tried: Math.abs(r), found: r < 0 ? result(conds.length) : null });
      if (r > 0) n = Math.max(1, Math.min(1e7, Math.round(n * Math.min(8, 150 / Math.max(ms, 1)))));
      await new Promise(f => setTimeout(f));
    }
  },
};
let ready;
onmessage = async e => {
  try { await (ready ||= load()); await jobs[e.data.job](e.data); }
  catch (x) { postMessage({ error: x.message || String(x) }); }
};
