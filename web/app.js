"use strict";
// ---------------------------------------------------------------- basics
const $ = (s, r = document) => r.querySelector(s);
function h(tag, props, ...kids) {
  const [t, ...cls] = tag.split(".");
  const e = document.createElement(t || "div");
  if (cls.length) e.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k in e && k !== "list" && k !== "style") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter(x => x != null && x !== false));
  return e;
}
class Fail extends Error { constructor(m, code, detail) { super(m); this.code = code; this.detail = detail; } }
async function post(url, body) {
  let r;
  try { r = await fetch(url, { method: "POST", body: JSON.stringify(body || {}) }); }
  catch { throw new Fail("The app stopped responding. Close it and open it again."); }
  const d = await r.json().catch(() => ({ error: "Unexpected answer from the app" }));
  if (!r.ok) throw new Fail(d.error, d.code, d.detail);
  return d;
}
const call = (method, params) => post("/api/call", { method, params });
const size = n => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1000 && i < 4) { n /= 1000; i++; } return (i && n < 10 ? n.toFixed(1) : Math.round(n)) + " " + u[i]; };
const dur = s => { const m = Math.round(s / 60), d = Math.floor(m / 1440), hr = Math.floor(m / 60) % 24; return d ? `${d} d ${hr} h` : m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };
const when = t => { if (!t) return "never"; const d = new Date(t * 1000), n = new Date(); const o = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  if (d.toDateString() === n.toDateString()) return "today " + d.toLocaleTimeString("en-GB", o);
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() !== n.getFullYear() && { year: "numeric" }), ...o }); };

// ---------------------------------------------------------------- messages
const toasts = {};
function toast(id, text, { title, progress, err, stay } = {}) {
  let t = toasts[id];
  if (!t) { t = toasts[id] = h("div.toast"); $("#tray").append(t); }
  clearTimeout(t.timer);
  t.className = "toast" + (err ? " err" : "");
  t.replaceChildren(...[title && h("b", {}, title), h("span", {}, text),
    progress != null && progress < 1 && h("span.bar", {}, h("i", { style: `width:${Math.round(progress * 100)}%` }))].filter(Boolean));
  const gone = () => { t.remove(); delete toasts[id]; };
  t.onclick = err ? gone : null;
  t.open = !!stay; t.miss = false;
  if (!stay) t.timer = setTimeout(gone, err ? 12000 : 4500);
}
let nid = 0;
const ok = m => m && typeof m === "string" && toast("n" + ++nid, m);
const oops = e => toast("n" + ++nid, e.message || String(e), { err: true });
/** Run an action from a button: disable it while it works and show what went wrong. */
const act = fn => async ev => {
  const b = ev?.currentTarget; if (b?.tagName === "BUTTON") b.disabled = true;
  try { await fn(ev); } catch (e) { oops(e); } finally { if (b) b.disabled = false; }
};

function dialog(title, body, { confirm = "OK", danger, wide, cancel = "Cancel" } = {}) {
  return new Promise(res => {
    const d = h("dialog" + (wide ? ".wide" : ""), {},
      h("form", { method: "dialog" }, h("h2", {}, title), body,
        h("div.row", {}, cancel && h("button", { type: "button", onclick: () => d.close("") }, cancel),
          confirm && h("button.go" + (danger ? ".danger" : ""), { value: "ok" }, confirm))));
    d.addEventListener("close", () => { d.remove(); res(d.returnValue === "ok" ? d : null); });
    document.body.append(d); d.showModal();
    ($("[autofocus]", d) || $("input,select,textarea", d) || $("button.go", d))?.focus();
  });
}
const sure = (title, text, confirm, danger = true) => dialog(title, h("p", {}, text), { confirm, danger });
const field = (label, input, hint) => h("label.f", {}, h("span", {}, label), input, hint && h("small", {}, hint));
const check = (label, props) => h("label.c", {}, h("input", { type: "checkbox", ...props }), h("span", {}, label));
const options = (list, val) => list.map(o => { const [v, t] = Array.isArray(o) ? o : [o, o]; return h("option", { value: v, selected: v === val }, t); });

function pick(accept, multiple) {
  return new Promise(r => { const i = h("input", { type: "file", accept, multiple }); i.onchange = () => r([...i.files]); i.click(); });
}
function upload(file) {
  const id = "u" + ++nid;
  return new Promise((res, rej) => {
    const x = new XMLHttpRequest(), start = Date.now(); if (PHONE) { Phone.app("busy", true); x.onloadend = () => Phone.app("busy", false); }
    x.open("POST", "/api/upload");
    x.upload.onprogress = e => toast(id, e.loaded < e.total ? `${size(e.loaded)} of ${size(e.total)}` : "Finishing", { title: "Uploading " + file.name, progress: e.loaded / e.total, stay: true });
    x.onload = () => { toasts[id]?.remove(); delete toasts[id]; const d = JSON.parse(x.responseText || "{}"); x.status === 200 ? res(d.tmp) : rej(new Fail(d.error)); };
    x.onerror = () => { toasts[id]?.remove(); delete toasts[id]; rej(new Fail("The upload was interrupted")); };
    x.send(file);
  });
}
const download = p => h("a", { href: "/api/download?path=" + encodeURIComponent(p), download: "" }).click();

// ---------------------------------------------------------------- landscape
const BIOMES = [["#4c9a5b", "#7a5a40", "#8a8f96"], ["#d9c07a", "#c2a35f", "#a5875a"], ["#e8f0f4", "#a9bcc8", "#7d8b97"], ["#c56b3e", "#a54f33", "#7c3d30"], ["#2f7a5d", "#5a4a3a", "#6d7780"], ["#8fae4a", "#6d5a3b", "#83888c"]];
const SKIES = { running: ["#4f9fd0", "#a9d7ec"], starting: ["#6d7fb5", "#f0b987"], paused: ["#5a5f96", "#e29a72"], sleeping: ["#0f1c38", "#2c4468"], off: ["#5d6a75", "#8b98a2"] };
function landscape(cv, name, state) {
  const key = name + state + cv.clientWidth + "x" + cv.clientHeight;
  if (cv.key === key || !cv.clientWidth) return; cv.key = key;
  const px = cv.clientHeight < 60 ? 3 : 7, W = cv.width = Math.ceil(cv.clientWidth / px), H = cv.height = Math.ceil(cv.clientHeight / px), g = cv.getContext("2d");
  let s = 7; for (const c of name) s = Math.imul(s ^ c.charCodeAt(0), 16777619) >>> 0;
  const biome = BIOMES[s % 6], seed = s;
  const rnd = i => { let x = Math.imul(i ^ seed, 2654435761) >>> 0; x ^= x >>> 15; x = Math.imul(x, 2246822519) >>> 0; return ((x ^ (x >>> 13)) >>> 0) / 4294967296; };
  const noise = (x, f) => { const a = Math.floor(x / f), t = (x / f - a), u = t * t * (3 - 2 * t); return rnd(a + f * 1000) * (1 - u) + rnd(a + 1 + f * 1000) * u; };
  const mix = (a, b, t) => { const p = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)), A = p(a), B = p(b); return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * t))})`; };
  const [top, low] = SKIES[state] || SKIES.off, bands = 7;
  for (let i = 0; i < bands; i++) { g.fillStyle = mix(top, low, i / (bands - 1)); g.fillRect(0, Math.floor(H * i / bands), W, Math.ceil(H / bands) + 1); }
  if (state === "sleeping") for (let i = 0; i < W * H / 60; i++) { g.fillStyle = rnd(i + 5e4) > .6 ? "#fff" : "#9fb4d6"; g.fillRect(Math.floor(rnd(i + 6e4) * W), Math.floor(rnd(i + 7e4) * H * .6), 1, 1); }
  const r = Math.max(3, Math.round(H / 6)), sx = Math.round(W * .8);
  if (state !== "off") { g.fillStyle = state === "sleeping" ? "#e4e9f2" : state === "running" ? "#fff0b0" : "#ffd08a"; g.fillRect(sx, Math.round(H * (state === "running" ? .1 : state === "sleeping" ? .14 : .42)), r, r); }
  const dark = { running: 0, starting: .28, paused: .32, sleeping: .66, off: .12 }[state], tone = c => mix(c, state === "off" ? "#7d8891" : "#101c33", state === "off" ? .72 : dark);
  for (const [layer, base, amp, fade] of [[0, .5, .3, .45], [1, .32, .26, 0]])
    for (let x = 0; x < W; x++) {
      const y = H - Math.round(H * (base * .6 + amp * (noise(x + layer * 900, 22) * .7 + noise(x + layer * 900, 7) * .3)));
      const [a, b, c] = biome.map(k => fade ? mixRgb(tone(k), low, fade) : tone(k));
      g.fillStyle = c; g.fillRect(x, y, 1, H); g.fillStyle = b; g.fillRect(x, y, 1, Math.max(2, H / 9)); g.fillStyle = a; g.fillRect(x, y, 1, Math.max(1, Math.round(H / 26)));
    }
  function mixRgb(a, b, t) { const A = a.match(/\d+/g).map(Number), B = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16)); return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * t))})`; }
}
const paint = () => document.querySelectorAll("canvas[data-name]").forEach(c => landscape(c, c.dataset.name, c.dataset.state));
const scene = (name, state) => { const c = h("canvas", { "aria-hidden": "true" }); c.dataset.name = name; c.dataset.state = state; return c; };
addEventListener("resize", paint);

// ---------------------------------------------------------------- state
const S = { status: null, info: null, host: "", page: null, lost: false };
const server = n => S.status?.servers.find(s => s.name === n);
const running = () => S.status?.servers.find(s => ["running", "starting", "paused"].includes(s.state));
const isUp = s => ["running", "starting", "paused"].includes(s.state);
const says = s => ({
  running: s.online ? `${s.online} of ${s.max} online` : "Running, nobody online", starting: "Starting",
  paused: "Paused, waiting for players", sleeping: "Asleep, wakes when someone joins", off: "Off" })[s.state];
// a planned stop counts down on the page between two status answers
const stopText = name => { const p = server(name)?.stopping; if (!p) return "";
  const n = Math.max(0, Math.round((p.until - Date.now()) / 1000)), two = x => String(x).padStart(2, "0"), hr = Math.floor(n / 3600);
  return n ? `${p.off ? "Turns off" : "Stops"} in ${hr ? hr + ":" + two(Math.floor(n / 60) % 60) : Math.floor(n / 60)}:${two(n % 60)}` : "Stopping"; };
const stopLine = s => s.stopping && h("p.shade", {}, h("b.num", { "data-stop": s.name }, stopText(s.name)));
setInterval(() => document.querySelectorAll("[data-stop]").forEach(e => { e.textContent = stopText(e.dataset.stop); }), 1000);

let polling = 0;
async function refresh() {
  if (!S.info || S.lost) return;
  const n = ++polling;
  try {
    const st = await call("status"); if (n !== polling) return;
    for (const s of st.servers) if (s.stopping) s.stopping.until = Date.now() + s.stopping.left * 1000;
    S.status = st; S.page?.update?.(); sidebar();
    for (const j of st.jobs) onJob({ ...j });
    // a task that ended while we were disconnected sends no final message
    for (const k in toasts) if (k[0] === "j" && toasts[k].open && !st.jobs.some(j => "j" + j.id === k)) { if (toasts[k].miss) { toasts[k].remove(); delete toasts[k]; S.page?.done?.({}); } else toasts[k].miss = true; }
  } catch (e) { if (!S.status) oops(e); }
}
setInterval(() => { if (!document.hidden) refresh(); }, 4000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

const finished = new Set();
function onJob(j) {
  if (j.state === "running") { if (!finished.has(j.id)) toast("j" + j.id, j.text, { title: j.title, progress: j.progress, stay: true }); return; }
  finished.add(j.id);
  toast("j" + j.id, j.text, { title: j.state === "error" ? j.title : null, err: j.state === "error" });
  refresh(); S.page?.done?.(j); if (j.report) showReport(j);
}
let ws;
function listen() {
  ws = new WebSocket(`ws://${location.host}/api/events`);
  ws.onmessage = m => {
    const e = JSON.parse(m.data);
    if (e.event === "job") onJob(e);
    else if (e.event === "log") S.page?.log?.(e);
    else if (e.event === "update") U.progress?.(e.progress);
    else if (e.event === "icons") Icons.progress?.(e.progress);
    else if (e.event === "connection") {
      if (e.state === "ready") { S.lost = false; route(); refresh(); ok("Connected again"); }
      else if (e.state === "closed") { S.info = null; S.lost = false; login(e.error); }
      else { S.lost = true; banner(); }
    }
  };
  ws.onclose = () => setTimeout(listen, 1500);
}
function banner() { const b = $(".lost"); if (S.lost && !b) $("main")?.prepend(h("div.lost", {}, "Connection lost. Trying to reconnect. Tasks already started keep going on the server.")); else if (!S.lost) b?.remove(); }

// ---------------------------------------------------------------- sign in
async function login(msg, left) {
  document.title = "Server Panel"; S.page = null;
  const st = await fetch("/api/state").then(r => r.json()).catch(() => ({ saved: {} })), sv = st.saved; S.canNotify = st.canNotify;
  const host = h("input", { value: sv.host || "", placeholder: "100.101.102.103", required: true, autocomplete: "off", spellcheck: false, name: "host" }),
    port = h("input", { type: "number", min: 1, max: 65535, value: sv.port || 22, required: true, name: "port" }),
    user = h("input", { value: sv.user || "", required: true, autocomplete: "off", spellcheck: false, name: "user" }),
    pass = h("input", { type: "password", placeholder: sv.hasPassword ? "Saved" : "", name: "password", autocomplete: "off" }),
    keep = h("input", { type: "checkbox", checked: sv.hasPassword }), note = h("div", {}), go = h("button.go", {}, "Connect");
  const show = (t, err, extra) => note.replaceChildren(h("div.note" + (err ? ".err" : ""), { role: "alert" }, h("p", {}, t), extra));
  if (msg) show(msg, true);
  let trust = "";
  const f = h("form", { onsubmit: async e => {
    e.preventDefault(); Phone.retry = null; go.disabled = true; go.textContent = "Connecting"; note.replaceChildren();
    try {
      const r = await post("/api/connect", { host: host.value.trim(), port: +port.value, user: user.value.trim(), password: pass.value, remember: keep.checked, useSaved: !!sv.hasPassword, trust });
      S.info = r.info; S.host = r.host; S.status = null; S.lost = false; frame(); route(); refresh(); if (PHONE) Phone.register().catch(() => { });
    } catch (x) {
      trust = "";
      if (x.code === "key_new" || x.code === "key_changed") {
        show(x.message, x.code === "key_changed", [h("p", {}, "Its fingerprint: ", h("code", {}, x.detail)),
          h("button", { type: "button", style: "margin-top:8px", onclick: () => { trust = x.detail; f.requestSubmit(); } }, "Trust and connect")]);
      } else if (x.code === "approval") { const u = x.detail.match(/https:\/\/login\.tailscale\.com\/\S+/)[0]; show(x.message, false, h("p", {}, h("a", { href: u, target: "_blank", rel: "noreferrer" }, u)));
      } else { show(x.message, true, x.detail && h("details", {}, h("summary", {}, "Details"), h("code", {}, x.detail))); if (x.code === "auth") pass.focus(); }
    } finally { go.disabled = false; go.textContent = "Connect"; }
  } }, h("h1", {}, "Connect to your server"), note,
    h("div.pair", {}, field("Address", host), field("Port", port)), field("Username", user), field("Password", pass),
    st.canRemember && h("label.c", {}, keep, h("span", {}, `Remember the password on this ${PHONE ? "phone" : "PC"}`)), h("div", {}, go));
  $("#app").replaceChildren(h("div.gate", {}, f, h("div.sky", {}, scene("server panel", "running"))));
  paint();
  if (!PHONE) return (!sv.host ? host : !sv.user ? user : pass).focus();
  // Signs in by itself with the saved password, once Tailscale is on.
  Phone.bars(); const known = sv.host && sv.user && sv.hasPassword && !msg && !left;
  const begin = Phone.retry = () => { if (!f.isConnected || go.disabled) return; const t = Phone.tailscale(host.value.trim()); if (t) note.replaceChildren(t); else { if (note.querySelector("button")) note.replaceChildren(); if (known) f.requestSubmit(); } };
  begin();
}

// ---------------------------------------------------------------- frame and routes
function frame() {
  $("#app").replaceChildren(h("div.frame", {},
    h("nav", {}, ...(PHONE ? Phone.nav : [["servers", "Servers"], ["files", "Storage"], ["terminal", "Terminal"], ...(S.canNotify ? [["notifications", "Notifications"]] : [])]).map(([p, t]) => h("a", { href: "#/" + p, "data-p": p }, PHONE && glyph(p), t)), h("div.machine", { id: "machine" }), h("div.version", { id: "version" })),
    h("main", {})));
  versionLine();
}
function batterySays(b) {
  // an estimate: steps of 5 minutes from an hour up, so that it does not jump at every refresh
  const t = b.left == null ? "" : b.left < 60 ? "less than a minute" : "about " + dur(b.left >= 3600 ? Math.round(b.left / 300) * 300 : b.left), w = b.watts ? `, using ${b.watts < 10 ? b.watts.toFixed(1) : Math.round(b.watts)} W` : "";
  if (b.state === "charging") return `Charging, ${t ? `${b.limit < 100 ? b.limit + "%" : "full"} in ${t}` : "working out the time"}`;
  if (b.state === "discharging") return `${b.plugged ? "Plugged in but draining" : "On battery"}, ${t ? t + " left" + w : "working out the time left"}`;
  return b.state === "full" ? "Plugged in, full" : "Plugged in, not charging";
}
function sidebar() {
  const m = $("#machine"), y = S.status?.system; if (!m || !y) return;
  const heat = (v, warm, hot) => v >= hot ? ".hot" : v >= warm ? ".warm" : ".fine", b = y.battery;
  const line = (t, v, c) => [h("dt", {}, t), h("dd", {}, h("span.bar" + c, {}, h("i", { style: `width:${Math.round(v * 100)}%` }))), h("dd.num.load" + c, {}, Math.round(v * 100) + "%")];
  const low = b && (b.state === "charging" || b.level > 30 ? ".fine" : b.level > 15 ? ".warm" : ".hot");
  m.replaceChildren(h("b", {}, y.host), h("dl", {}, y.cpu != null && line("CPU", y.cpu, heat(y.cpu, .6, .85)), line("RAM", y.mem, heat(y.mem, .75, .9)), line("Disk", y.disk, heat(y.disk, .75, .9)), b && line("Battery", b.level / 100, low)),
    b ? h("p.small.power", {}, batterySays(b)) : "",
    h("p.small.soft", {}, [y.temp && [h("span.load" + heat(y.temp, 70, 85), {}, `${Math.round(y.temp)} °C`), ", "], "on for ", dur(y.uptime)]),
    h("button.flat.small", { style: "margin:6px 0 0 -10px", onclick: act(async () => { await post("/api/disconnect"); S.info = null; login(); }) }, "Disconnect"));
}
function route() {
  if (!S.info || !$("main")) return;
  const [p, a, b] = location.hash.slice(2).split("/").map(decodeURIComponent);
  S.page?.leave?.(); S.page = null;
  document.querySelectorAll("nav a").forEach(x => { const on = x.dataset.p === (p === "s" || p === "base" ? "servers" : PHONE && p === "notifications" ? "laptop" : p || "servers"); x.classList.toggle("on", on); on ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current"); });
  const m = $("main"); m.replaceChildren(); m.scrollTop = 0;
  const f = { files: pageFiles, terminal: pageTerminal, base: pageBase, s: () => pageServer(a, b || "overview"), ...(S.canNotify && { notifications: pageNotify }), ...(PHONE && { laptop: Phone.laptop, notifications: Phone.notifications }) }[p] || pageServers;
  $(".frame").classList.toggle("inner", PHONE && ["s", "notifications", "base"].includes(p));
  S.page = f(a) || {}; S.page.update?.(); banner(); paint(); if (PHONE) Phone.bars();
}
addEventListener("hashchange", route);
const go = p => { location.hash = "#/" + p; };
const link = (s, tab) => "#/s/" + encodeURIComponent(s) + (tab ? "/" + tab : "");

// ---------------------------------------------------------------- server actions
const start = s => act(async () => {
  const o = running();
  if (o && o.name !== s.name) {
    const who = o.online ? `${o.players.join(", ") || o.online + " players"} will be disconnected. ` : "Nobody is online there. ";
    if (!await sure(`Switch from ${o.name} to ${s.name}?`, `${o.name} is running, and the laptop runs one server at a time. ${who}Its world is saved first.`, `Stop ${o.name}, start ${s.name}`, !!o.online)) return;
  }
  await call("start", { name: s.name }); refresh();
});
const stop = s => act(async () => {
  const off = h("input", { type: "radio", name: "m", value: "off", style: "width:18px;min-height:18px;margin:2px 0 0" }), nap = h("input", { type: "radio", name: "m", checked: true, style: "width:18px;min-height:18px;margin:2px 0 0" });
  const at = h("select", { onchange: () => hint() }, options([["0", "Now"], ["1", "In 1 minute"], ["5", "In 5 minutes"], ["10", "In 10 minutes"], ["15", "In 15 minutes"], ["30", "In 30 minutes"], ["60", "In 1 hour"], ["120", "In 2 hours"]], "0")), note = h("p.small.soft", { role: "status" });
  const hint = () => { if (PHONE) setTimeout(() => { const b = $("dialog[open] button.go"); if (b) b.classList.add("danger"), b.textContent = +at.value ? "Stop " + at.selectedOptions[0].text.toLowerCase() : "Stop now"; }); note.textContent = +at.value ? "Players get a warning in the game chat now and again as the time runs out, the last one 10 seconds before. You can cancel it, and it also works with this app closed." : "Players get no warning."; };
  hint();
  if (!await dialog(`Stop ${s.name}?`, [s.online > 0 && h("p", {}, `${s.players.join(", ") || s.online + " players"} will be disconnected.`),
    s.watched && h("label.c", {}, nap, h("span", {}, h("b", {}, "Put it to sleep"), h("br"), h("span.soft", {}, "It starts again when someone joins"))),
    s.watched && h("label.c", {}, off, h("span", {}, h("b", {}, "Turn it off"), h("br"), h("span.soft", {}, "Nobody can start it by joining"))), PHONE ? Phone.times(at) : field("When", at), note], { confirm: "Stop", danger: s.online > 0 })) return;
  const how = { name: s.name, off: off.checked || !s.watched };
  await (+at.value ? call("stop_later", { ...how, minutes: +at.value }) : call("stop", how)); refresh();
});
const keepOn = s => s.stopping && h("button", { onclick: act(async () => { await call("stop_cancel", { name: s.name }); ok("The stop is cancelled"); refresh(); }) }, "Cancel stop");
const restart = s => act(async () => { if (s.online && !await sure(`Restart ${s.name}?`, `${s.players.join(", ") || s.online + " players"} will be disconnected for about a minute.`, "Restart")) return; await call("restart", { name: s.name }); refresh(); });
function controls(s) {
  if (isUp(s)) return [keepOn(s), h("button", { onclick: stop(s) }, "Stop"), s.state !== "starting" && h("button", { onclick: restart(s) }, "Restart")];
  return [h("button.go", { onclick: start(s) }, "Start"),
    s.state === "sleeping" ? h("button", { onclick: act(async () => { await call("stop", { name: s.name, off: true }); refresh(); }) }, "Turn off")
      : !running() && h("button", { title: "The server starts by itself when someone joins", onclick: act(async () => { await call("sleep", { name: s.name }); refresh(); }) }, "Let players wake it"), keepOn(s)];
}

// ---------------------------------------------------------------- servers
function pageServers() {
  const box = h("div", {}), m = $("main"); let last = "";
  m.append(h("div.page", {}, h("div.head", {}, h("h1", {}, "Servers"), !PHONE && h("a.btn", { href: "#/base" }, "Base plugins"), h("button", { onclick: act(createServer), "aria-label": "New server" }, PHONE ? [glyph("plus", 20), "New"] : "New server")), box));
  return { update() {
    if (!S.status) { box.replaceChildren(h("p.empty", {}, "Loading your servers")); return; }
    const key = JSON.stringify(S.status.servers.map(s => ({ ...s, stopping: s.stopping?.id, uptime: Math.floor((s.uptime || 0) / 60) }))); if (key === last) return; last = key;
    const main = S.status.servers.find(isUp) || S.status.servers.find(s => s.state === "sleeping"), rest = S.status.servers.filter(s => s !== main).sort((a, b) => (b.last || 0) - (a.last || 0));
    box.replaceChildren(...[main && h("div.sky.hero", {}, scene(main.name, main.state), h("a.name.shade", { href: link(main.name) }, main.name),
      h("p.shade", {}, says(main) + (isUp(main) && main.uptime ? `, up ${dur(main.uptime)}` : "")), h("p.shade", {}, main.players.join(", ")), stopLine(main), PHONE ? h("div.row", {}, h("a.btn" + (isUp(main) ? ".go" : ""), { href: link(main.name) }, "Open"), controls(main)) : h("div.row.wrap", {}, controls(main), h("a.btn", { href: link(main.name), style: "color:var(--ink)" }, "Open"))),
      rest.length ? h("div.list", {}, rest.map(s => h("div.item", {}, h("div.sky.thumb", {}, scene(s.name, s.state)),
        h("div.grow", {}, h("a.t", { href: link(s.name) }, s.name), h("p.small.soft", {}, `${s.version ? "Paper " + s.version : "No Paper file"}, ${PHONE ? "" : "last "}used ${when(s.last)}`)), s.boot && h("span.tag", {}, "At laptop start"), h("button", { onclick: start(s) }, "Start"))))
        : !main && h("p.empty", {}, "There are no servers in your home folder yet. Create the first one with New server."),
      PHONE && Phone.row(null, "Base plugins", "Plugins you can add to any server", "#/base")].filter(Boolean));
    paint();
  } };
}
async function createServer() {
  const [vs, base] = await Promise.all([call("versions"), call("base_list").catch(() => [])]), withBase = h("input", { type: "checkbox", checked: true }), name = h("input", { required: true, pattern: "[A-Za-z0-9][A-Za-z0-9._\\-]{0,40}", placeholder: "bedwars", autofocus: true, title: "Letters, digits, dots, - and _" }),
    ver = h("select", {}, options(vs)), mode = h("select", {}, options([["survival", "Survival"], ["creative", "Creative"], ["adventure", "Adventure"]])), diff = h("select", {}, options([["peaceful", "Peaceful"], ["easy", "Easy"], ["normal", "Normal"], ["hard", "Hard"]], "easy")),
    seed = h("input", { placeholder: "Random" }), online = h("input", { type: "checkbox" }), eula = h("input", { type: "checkbox", required: true }), seeds = seedFinder(seed, () => ver.value);
  ver.addEventListener("change", seeds.reload);
  const yes = await dialog("New server", [field("Name", name, "Also the folder name on the laptop"), field("Paper version", ver), h("div.grid2", { style: "grid-template-columns:1fr 1fr" }, field("Game mode", mode), field("Difficulty", diff)), field("World seed", seed), seeds.el,
    base.length ? h("label.c", {}, withBase, h("span", {}, "Add the base plugins", h("br"), h("span.soft.small", {}, `${base.length === 1 ? base[0].title : base.length + " plugins"}, in the versions that fit this server.`))) : [],
    h("label.c", {}, online, h("span", {}, "Check Minecraft accounts", h("br"), h("span.soft.small", {}, "Off matches your other servers. Turn it on if everyone owns the game: then nobody can join under your name."))),
    h("label.c", {}, eula, h("span", {}, "I accept the ", h("a", { href: "https://aka.ms/MinecraftEULA", target: "_blank", rel: "noreferrer" }, "Minecraft EULA")))], { confirm: "Create server" });
  seeds.close(); if (!yes) return;
  await call("create", { name: name.value, version: ver.value, gamemode: mode.value, difficulty: diff.value, seed: seed.value.trim(), online_mode: online.checked, eula: eula.checked, base: base.length > 0 && withBase.checked });
}

// ---------------------------------------------------------------- one server
const TABS = { overview: ["Overview", tabOverview], players: ["Players", tabPlayers], console: ["Console", tabConsole], chat: ["Chat", tabChat], worlds: ["Worlds", tabWorlds], datapacks: ["Datapacks", tabDatapacks], plugins: ["Plugins", tabPlugins], history: ["History", tabHistory], settings: ["Settings", tabSettings] };
function pageServer(name, tab) {
  const stopping = PHONE && tab === "stop"; if (!TABS[tab]) tab = "overview";
  const m = $("main"), full = ["console", "chat"].includes(tab), sub = PHONE && tab !== "overview", band = h(sub ? "header.bar" : "div.sky.band", {}), body = h("div" + (full ? ".grow" : ".page"), full ? { style: "display:flex;flex-direction:column;min-height:0" } : {});
  const page = h("div.page.full", full ? {} : { style: "height:auto" }, band, !PHONE && h("div.tabs", {}, Object.entries(TABS).map(([k, [t]]) => h("a" + (k === tab ? ".on" : ""), { href: link(name, k), "aria-current": k === tab ? "page" : null }, t))), body);
  m.append(page); $(".tabs .on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  let last = "", inner;
  const up = () => {
    const s = server(name); if (!S.status) return;
    if (!s) { page.replaceChildren(h("div.page", {}, h("h1", {}, `${name} is not on the laptop any more`), h("p", { style: "margin-top:12px" }, h("a.btn", { href: "#/servers" }, "Back to servers")))); return; }
    const key = JSON.stringify([s.state, s.online, s.players, s.version, s.watched, s.boot, s.stopping?.id, Math.floor((s.uptime || 0) / 60), !!running()]);
    if (key !== last) { last = key; if (sub) band.replaceChildren(...Phone.bar(TABS[tab][0], `${name}, ${says(s)[0].toLowerCase()}${says(s).slice(1)}`, link(name))); else band.replaceChildren(scene(name, s.state), h("div", {}, h("h1.shade", {}, PHONE && h("a.up", { href: "#/servers", "aria-label": "Back to servers" }, glyph("back", 26)), name), h("p.shade", {}, `${says(s)}${isUp(s) && s.uptime ? `, up ${dur(s.uptime)}` : ""}. ${s.version ? "Paper " + s.version : ""}`), stopLine(s)), h("div.row" + (PHONE ? "" : ".wrap"), {}, controls(s))); paint(); }
    if (!inner) inner = TABS[tab][1](body, name, s) || {};
    inner.update?.(s);
    if (stopping && !up.asked) { up.asked = true; history.replaceState(null, "", link(name)); if (isUp(s)) stop(s)(); }
  };
  return { update: up, log: e => e.server === name && inner?.log?.(e), done: j => inner?.done?.(j), leave: () => inner?.leave?.() };
}
const cmd = (name, text) => call("command", { name, text });

async function managePlayer(name, p) {
  const { ops } = await call("people", { name }), b = (t, c, danger) => h("button" + (danger ? ".danger" : ""), { type: "button", onclick: act(async () => { if (danger && !await sure(`${t} ${p}?`, danger, t)) return; await cmd(name, c); ok(`${t}: sent`); }) }, t);
  await dialog(p, [h("div.quick", {}, b("Survival", `gamemode survival ${p}`), b("Creative", `gamemode creative ${p}`), b("Spectator", `gamemode spectator ${p}`), b("Heal", `effect give ${p} minecraft:instant_health 1 10`)),
    h("div.quick", {}, ops.includes(p) ? b("Remove operator", `deop ${p}`) : b("Make operator", `op ${p}`), b("Kick", `kick ${p}`, "They can join again right away."), b("Ban", `ban ${p}`, "They can't join again until you use the command pardon."))], { confirm: "Done", cancel: "" });
}
function tabOverview(box, name) {
  const pl = h("div", {}), quick = h("div.quick", {}), saved = h("div.quick", {}), recent = h("div", {}); let last = "", ppl = {}, hub;
  if (PHONE) hub = Phone.hub(box, name, quick, saved, act(add)); else box.append(h("div.cols", {}, h("div", {}, h("section", {}, h("h2", {}, "Players online"), pl), h("section", {}, h("h2", {}, "Recent activity"), recent)),
    h("div", {}, h("section", {}, h("h2", {}, "World"), quick), h("section", {}, h("div.row", {}, h("h2.grow", {}, "Your commands"), h("button.flat", { onclick: act(add) }, "Add")), saved))));
  const Q = [["Day", "time set day"], ["Night", "time set night"], ["Clear weather", "weather clear"], ["Rain", "weather rain"], ["Peaceful", "difficulty peaceful"], ["Easy", "difficulty easy"], ["Normal", "difficulty normal"], ["Hard", "difficulty hard"], ["Save now", "save-all"]];
  const one = ([t, c]) => h("button", { title: c, onclick: act(async () => { await cmd(name, c); ok(t + ": sent"); }) }, t);
  quick.append(...(PHONE ? [Q[0], Q[1], ["Clear", Q[2][1]], Q[3], Q[8]].map(one) : Q.map(one)), PHONE ? h("button", { onclick: () => Phone.sheet("Difficulty", Q.slice(4, 8).map(one)) }, "Difficulty") : "");
  let list = [];
  const draw = () => saved.replaceChildren(...(list.length ? list.map((c, i) => h("span.row", { style: "gap:0" }, h("button", { title: c.cmd, onclick: act(async () => { await cmd(name, c.cmd); ok(c.name + ": sent"); }) }, c.name),
    h("button.flat", { title: "Remove " + c.name, "aria-label": "Remove " + c.name, onclick: act(async () => { if (!await sure(`Remove ${c.name}?`, c.cmd, "Remove")) return; list.splice(i, 1); await call("saved_commands_set", { commands: list }); draw(); }) }, "×"))) : PHONE ? [] : [h("p.soft", {}, "Save commands you type often. They appear here on every server.")]));
  async function add() {
    const n = h("input", { required: true, maxLength: 30, placeholder: "Keep inventory" }), c = h("input", { required: true, placeholder: "gamerule keepInventory true" });
    if (!await dialog("Add a command", [field("Button name", n), field("Command", c, "Without the slash")], { confirm: "Add" })) return;
    list.push({ name: n.value.trim(), cmd: c.value.trim().replace(/^\//, "") }); await call("saved_commands_set", { commands: list }); draw();
  }
  call("saved_commands").then(l => { list = l; draw(); }).catch(oops);
  if (PHONE) return { update(s) { quick.querySelectorAll("button").forEach(b => b.disabled = !isUp(s)); hub(s); } };
  call("people", { name }).then(p => { ppl = p; last = ""; S.page?.update?.(); }).catch(() => { });
  call("history", { name, days: 14 }).then(d => { const ev = d.events.filter(e => !["command", "say"].includes(e[1])).slice(-12).reverse(); recent.replaceChildren(ev.length ? eventTable(ev) : h("p.soft", {}, "Nothing happened in the last two weeks.")); }).catch(oops);
  return { update(s) {
    quick.querySelectorAll("button").forEach(b => b.disabled = !isUp(s));
    const k = JSON.stringify([s.players, s.online, s.state, ppl.ops]); if (k === last) return; last = k;
    pl.replaceChildren(s.players.length ? h("div.list", {}, s.players.map(p => h("div.item", {}, h("b.grow", {}, p, ppl.ops?.includes(p) && [" ", h("span.tag", {}, "operator")]), h("button", { onclick: act(async () => { await managePlayer(name, p); ppl = await call("people", { name }); last = ""; S.page?.update?.(); }) }, "Manage")))) : h("p.soft", {}, isUp(s) ? "Nobody is online." : "The server is not running."));
  } };
}
const WORD = { join: "joined", leave: "left", start: "Server started", stop: "Server stopped" };
function eventTable(ev) {
  return h("table", {}, h("tbody", {}, ev.map(([t, k, p, x]) => h("tr", {}, h("td.soft.num.small", { style: "width:120px;white-space:nowrap" }, when(t)),
    h("td", {}, k === "start" || k === "stop" ? h("span.soft", {}, WORD[k]) : [h("b", {}, p), " ", k === "chat" || k === "say" ? "said: " + x : k === "command" ? h("code", { style: "font-family:var(--mono);font-size:13px" }, x) : x || WORD[k]])))));
}

// ---------------------------------------------------------------- players and the map around them
const nice = id => { const t = String(id).replace(/^minecraft:/, "").replace(/[_/]/g, " "); return t === "tnt" ? "TNT" : t[0].toUpperCase() + t.slice(1); };
const DIMS = { "minecraft:overworld": "Overworld", "minecraft:the_nether": "Nether", "minecraft:the_end": "The End" };
const dimName = d => DIMS[d] || nice(d);
const b64 = t => Uint8Array.from(atob(t), c => c.charCodeAt(0));
const ago = s => s < 50 ? "less than a minute ago" : s < 5400 ? `${Math.max(1, Math.round(s / 60))} min ago` : dur(s) + " ago";

function tabPlayers(box, name) {
  const cv = h("canvas", { "aria-label": "Map around the player" }), under = h("p.small.soft.num.under", {}), info = h("p.small.soft", {}), list = h("div", {}), blank = h("div.blank", {}), map = h("div.map", {}, cv, blank),
    area = h("select", { "aria-label": "Map size", onchange: () => again() }, options([["64", "Close"], ["128", "Medium"], ["256", "Far"]], "128")),
    view = h("select", { "aria-label": "View", onchange: () => again() }, options([["", "Automatic view"], ["sky", "From the sky"], ["level", "At the player's height"]])),
    auto = h("input", { type: "checkbox", checked: true }), now = h("button", { onclick: act(() => load()) }, "Refresh"), save = h("button", { title: "Runs save-all, so the map shows the world as it is now", onclick: act(async () => { await call("world_save", { name, dir: me()?.dir }); await load(); }) }, "Save world and refresh");
  const wrap = h("div.players", { hidden: true }, h("div", {}, map, PHONE && Phone.zoom(area), under), h("div", {}, h("div.row.wrap.view", { style: "margin-bottom:12px" }, !PHONE && area, view), h("div.row.wrap", {}, now, save), h("label.c", { style: "margin:12px 0" }, auto, h("span", {}, "Refresh every minute")), list, info));
  const none = h("p.empty", {}, "Loading"); box.append(none, wrap);
  let who = "", people = [], pic = null, gone = false, busy = null, seen = null, turn = 0;
  const me = () => people.find(p => p.name === who);
  const at = p => p.pos.map(Math.floor);

  function draw() {
    if (!cv.clientWidth) return;
    const k = devicePixelRatio || 1, W = cv.width = cv.height = Math.round(cv.clientWidth * k), g = cv.getContext("2d"); g.clearRect(0, 0, W, W);
    if (!pic) return;
    const f = W / pic.size; g.imageSmoothingEnabled = false; g.drawImage(pic.img, 0, 0, W, W);
    g.font = `650 ${13 * k}px Onest, sans-serif`; g.textAlign = "center"; g.lineJoin = "round";
    for (const p of [...people].sort((a, b) => (a.name === who) - (b.name === who))) {
      if (p.dir !== pic.dir) continue;
      const x = (p.pos[0] - pic.x0) * f, y = (p.pos[2] - pic.z0) * f, r = 6 * k; if (x < 0 || y < 0 || x > W || y > W) continue;
      g.fillStyle = p.name === who ? "#ffd23f" : "#fff"; g.strokeStyle = "#10202e"; g.lineWidth = 2.5 * k; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); g.stroke();
      const half = g.measureText(p.name).width / 2 + 4 * k, tx = Math.min(W - half, Math.max(half, x)), ty = y < 26 * k || p.name !== who && y < W - 26 * k ? y + 22 * k : y - 12 * k; // the chosen player's name above, others below
      g.lineWidth = 4 * k; g.strokeText(p.name, tx, ty); g.fillStyle = "#fff"; g.fillText(p.name, tx, ty);
    }
  }
  cv.onpointermove = e => {
    if (!pic) return; const b = cv.getBoundingClientRect(), x = Math.floor((e.clientX - b.left) / b.width * pic.size), z = Math.floor((e.clientY - b.top) / b.height * pic.size), i = z * pic.size + x, y = pic.height[i];
    if (!(x >= 0 && z >= 0 && x < pic.size && z < pic.size)) return;
    under.textContent = `${y > -32768 ? nice(pic.names[pic.block[i]]) + ", " : "Not known, "}${x + pic.x0} / ${y > -32768 ? y : "?"} / ${z + pic.z0}`;
  };
  cv.onpointerleave = () => { if (!PHONE) legend(); };
  const legend = () => { const p = me(); under.textContent = p ? `${who}: ${at(p).join(" / ")}, ${dimName(p.dim)}. North is up. ${PHONE ? "Tap" : "Point at"} the map to see blocks.` : ""; };

  function rows() {
    list.replaceChildren(h("div.list", {}, people.map(p => h("div.item" + (p.name === who ? ".on" : ""), {}, h("button.flat.grow.who", { "aria-pressed": String(p.name === who), onclick: () => { who = p.name; again(); } }, h("b", {}, p.name), h("span.small.soft.num", {}, `${at(p).join(" / ")}, ${dimName(p.dim)}`)),
      h("button", { onclick: act(() => bag(p.name)) }, PHONE ? "Items" : "Inventory"), PHONE && h("button.dots", { "aria-label": "Manage " + p.name, onclick: act(() => managePlayer(name, p.name)) }, glyph("more"))))));
  }
  async function picture(t) {
    const p = me(); rows(); legend(); if (!p) return;
    const say = (m, s) => { blank.replaceChildren(h("p", {}, m)); blank.hidden = false; info.textContent = s || ""; };
    if (!p.dir) { pic = null; draw(); return say("The map files of this world were not found."); }
    const [x, y, z] = at(p), roof = p.dim === "minecraft:the_nether", get = lvl => fetch("/api/map?" + new URLSearchParams({ dir: p.dir, x, z, r: area.value, ...(lvl && { y: y + 1 }) })).then(async r => { const d = await r.json(); if (!r.ok) throw new Fail(d.error); return d; });
    let level = view.value === "level" || !view.value && roof, m = await get(level), read = m.read, ms = m.ms;
    const mid = m.size * (m.size >> 1) + (m.size >> 1);
    if (!view.value && !level && new Int16Array(b64(m.height).buffer)[mid] > y + 8) { level = true; m = await get(true); read += m.read; ms += m.ms; } // under the ground
    if (gone || t !== turn) return;
    const rgb = b64(m.rgb), n = m.size, img = h("canvas", { width: n, height: n }), g = img.getContext("2d"), d = g.createImageData(n, n);
    const height = new Int16Array(b64(m.height).buffer);
    for (let i = 0; i < n * n; i++) { d.data[4 * i] = rgb[3 * i]; d.data[4 * i + 1] = rgb[3 * i + 1]; d.data[4 * i + 2] = rgb[3 * i + 2]; d.data[4 * i + 3] = height[i] > -32768 ? 255 : 0; }
    g.putImageData(d, 0, 0); pic = { ...m, dir: p.dir, img, height, block: new Uint16Array(b64(m.block).buffer) };
    blank.hidden = true; draw();
    const cost = `This refresh read ${size(read)} from the laptop in ${(ms / 1000).toFixed(1)} s.`;
    if (!m.chunks) say("The game has not saved this area yet. Use Save world and refresh, or wait: it saves by itself every few minutes.", cost);
    else info.textContent = `${m.saved ? `The game last saved this spot ${ago(Math.max(0, p.now - m.saved))}. ` : "The spot where the player stands is not saved yet. "}${level ? "Showing the player's height: dark areas are solid. " : ""}${cost}`;
  }
  // One refresh at a time: a slow connection must not pile them up.
  const load = () => busy ||= (async () => {
    const t = ++turn;
    try {
      const r = await call("positions", { name }); if (gone) return;
      people = r.players.map(p => ({ ...p, now: r.now }));
      if (!me()) who = people[0]?.name || "";
      none.hidden = !!people.length; wrap.hidden = !people.length;
      if (!people.length) { none.textContent = !isUp(server(name) || {}) ? "The server is not running." : r.online ? "The server did not answer in time. It may be busy; try again in a moment." : "Nobody is online. Players appear here with their position and a map."; if (r.online) none.append(" ", h("button", { onclick: act(load) }, "Try again")); return; }
      await picture(t);
    } finally { busy = null; }
  })();
  const again = () => { rows(); picture(++turn).catch(oops); };
  const timer = setInterval(() => { if (auto.checked && !document.hidden && !S.lost && people.length) load().catch(() => { info.textContent = "The last refresh failed. The next one is in a minute."; }); }, 60000);
  const size2 = new ResizeObserver(draw); size2.observe(map);

  const bag = p => showInventory(name, p);
  return { leave: () => { gone = true; clearInterval(timer); size2.disconnect(); }, update(s) {
    const k = isUp(s) + s.players.join(); if (k === seen) return; seen = k; load().catch(e => { none.textContent = e.message; });
  } };
}

// ---------------------------------------------------------------- inventory
// The pictures come from the game itself (itemicons.go). Without them the slots show names.
const Icons = { ready: false, wear: {} };
const icon = q => "/api/icon?" + new URLSearchParams(q);
const ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"];
const WORN = { head: "helmet", chest: "chestplate", legs: "leggings", feet: "boots", offhand: "shield" };
const itemName = i => { const p = i.potion && i.potion !== "water" ? " of " + nice(i.potion.replace(/^(long|strong)_/, "")).toLowerCase() : i.potion ? " of water" : "";
  return i.id === "potion" && i.potion === "water" ? "Water bottle" : nice(i.id) + p; };

async function showInventory(name, player) {
  const load = () => call("inventory", { name, player }), box = h("div.inv", {}), tip = h("div.tip", { role: "tooltip", hidden: true }), note = h("p.small.soft", {}), boxes = h("div.boxes", {}), bar = h("i", {}), loading = h("div", { hidden: true }, h("p.small", {}, "Getting the item pictures from Mojang. This happens once, about 41 MB."), h("span.bar", { style: "margin-top:6px" }, bar));
  let [v, st] = await Promise.all([load(), fetch("/api/icons").then(r => r.json())]); Object.assign(Icons, st);

  const digits = n => Icons.ready ? h("span.digits", { "aria-hidden": "true" }, [...String(n)].map(c => h("i", { style: `--c:${c}` }))) : h("b.digits", {}, n);
  const holds = i => /(^|_)(bundle|shulker_box)$/.test(i.id) || i.inside?.length > 0;
  // the slots of a shulker box as they are, or what a bundle holds in the order the game shows it
  const contents = (i, make) => { const grid = !/bundle$/.test(i.id) && i.inside.every(x => x.slot >= 0 && x.slot < 27);
    return h("div.cells" + (grid ? "" : ".few"), {}, grid ? [...Array(27).keys()].map(k => make(i.inside.find(x => x.slot === k))) : i.inside.map(make)); };
  // Opened bundles and boxes, each inside the one before. A path is a slot, then places inside.
  let path = [];
  const lead = p => p.slice(1).reduce((i, k) => i?.inside?.[k], v.items.find(i => i.slot === p[0]));
  function showOpen() {
    while (path.length && !holds(lead(path) || {})) path.pop();
    boxes.replaceChildren(...path.map((_, n) => { const p = path.slice(0, n + 1), i = lead(p);
      return h("div.open", {}, h("div.head", {}, h("b", {}, i.name || itemName(i)), h("button", { type: "button", onclick: () => { path = path.slice(0, n); tip.hidden = true; showOpen(); } }, "Close")),
        i.inside.length ? contents(i, x => slot(x, "", x && [...p, i.inside.indexOf(x)])) : h("p.small", {}, "Empty")); }));
    boxes.lastElementChild?.scrollIntoView({ block: "nearest" });
  }
  function hint(i, el) {
    const box = holds(i), pics = box && Icons.ready && i.inside.length, more = pics ? 0 : (i.inside?.length || 0) - 5, wear = i.wear || Icons.wear[i.id];
    tip.replaceChildren(h("p" + (Object.keys(i.ench).length ? ".magic" : ""), {}, i.name ? h("em", {}, i.name) : itemName(i)), ...[i.name && h("p.dim", {}, itemName(i)), Object.entries(i.ench).map(([k, l]) => h("p.dim", {}, `${nice(k)}${l === 1 && /^(mending|silk_touch|infinity|flame|channeling|multishot|aqua_affinity|binding_curse|vanishing_curse)$/.test(k) ? "" : " " + (ROMAN[l] || l)}`)),
      i.potion.startsWith("long_") && h("p.dim", {}, "Lasts longer"), i.potion.startsWith("strong_") && h("p.dim", {}, "Level II"), pics ? contents(i, x => slot(x, "", null)) : (i.inside || []).slice(0, 5).map(x => h("p", {}, `${x.name || itemName(x)} x${x.count}`)), more > 0 && h("p", {}, h("em", {}, `and ${more} more...`)), box && h("p.dim", {}, i.inside.length ? "Click to open" : "Empty"), wear && i.damage > 0 && h("p", {}, `Durability: ${wear - i.damage} / ${wear}`)].flat().filter(Boolean));
    tip.hidden = false;
    const a = el.getBoundingClientRect(), t = tip.getBoundingClientRect(), wide = a.right + 6 + t.width > innerWidth - 4;
    tip.style.left = Math.max(4, wide ? innerWidth - t.width - 4 : a.right + 6) + "px"; tip.style.top = Math.max(4, Math.min(innerHeight - t.height - 4, wide ? a.top - t.height - 6 : a.top - 6)) + "px";
  }
  function slot(i, empty, at) {
    if (!i) return h("span.cell" + (empty && Icons.ready ? ".hint" : ""), empty && Icons.ready ? { style: `--p:url("${icon({ sprite: "container/slot/" + empty })}")` } : {});
    const q = { id: i.id, ...(i.potion && { potion: i.potion }), ...(i.color != null && { color: i.color }) }, wear = i.wear || Icons.wear[i.id], left = wear ? 1 - i.damage / wear : 1, words = () => h("span.words", {}, i.name || itemName(i));
    const shiny = Object.keys(i.ench).length > 0 || i.id === "enchanted_golden_apple" || i.id === "nether_star" || i.id === "experience_bottle" || i.id === "enchanted_book";
    const el = h("button.cell", { type: "button", "aria-label": `${i.count > 1 ? i.count + " " : ""}${i.name || itemName(i)}${Object.entries(i.ench).map(([k, l]) => `, ${nice(k)} ${l}`).join("")}`, onpointerenter: () => hint(i, el), onfocus: () => hint(i, el), onclick: () => { if (!at || !holds(i)) return hint(i, el); path = at; tip.hidden = true; showOpen(); }, onpointerleave: () => { tip.hidden = true; }, onblur: () => { tip.hidden = true; } });
    if (Icons.ready) {
      const src = icon(q), img = h("img", { alt: "", src, draggable: false, onload: () => img.classList.toggle("flat", img.naturalWidth < 64), onerror: () => { img.replaceWith(words()); el.querySelector(".glint")?.remove(); } });
      el.append(img); if (shiny) el.append(h("span.glint", { style: `--p:url("${src}")` }));
    } else el.append(words());
    if (i.damage > 0 && left < 1) el.append(h("span.wear", {}, h("i", { style: `width:${Math.max(0, Math.round(left * 13)) / 13 * 100}%;background:hsl(${Math.max(0, left) * 120} 100% 50%)` })));
    if (i.count > 1) el.append(digits(i.count));
    return el;
  }
  // ten hearts or drumsticks for a value of up to 20
  const row = (n, kind) => { const full = { heart: ["hud/heart/container", "hud/heart/full", "hud/heart/half"], food: ["hud/food_empty", "hud/food_full", "hud/food_half"] }[kind], pic = s => `url("${icon({ sprite: s })}")`;
    return h("span.stat", { role: "img", "aria-label": `${kind === "heart" ? "Health" : "Food"} ${n} of 20` }, [...Array(10).keys()].map(i => h("i", { style: `background-image:${n > 2 * i + 1 ? pic(full[1]) + "," : n > 2 * i ? pic(full[2]) + "," : ""}${pic(full[0])}` }))); };
  function draw() {
    const at = k => v.items.find(i => i.slot === k), life = Math.ceil(v.health), worn = k => at(k) || {};
    const fig = { figure: 1 }; for (const k of ["head", "chest", "legs", "feet"]) { fig[k] = worn(k).id || ""; if (worn(k).color != null) fig[k + "c"] = worn(k).color; }
    box.replaceChildren(h("div.top", {}, h("div.worn", {}, ["head", "chest", "legs", "feet"].map(k => slot(at(k), WORN[k], [k]))),
      h("div.figure", {}, Icons.ready && h("img", { alt: "", src: icon(fig) })), h("div.off", {}, slot(at("offhand"), "shield", ["offhand"])),
      h("div.stats", {}, Icons.ready ? [row(life, "heart"), row(v.food, "food")] : [h("span", {}, `Health ${life} of 20`), h("span", {}, `Food ${v.food} of 20`)], h("span.lvl", {}, `Level ${v.level}`))),
      h("div.cells", {}, [...Array(27).keys()].map(i => slot(at(i + 9), "", [i + 9]))), h("div.cells", {}, [...Array(9).keys()].map(i => slot(at(i), "", [i]))));
    showOpen();
  }
  draw();
  const again = h("button", { type: "button", onclick: act(async () => { v = await load(); tip.hidden = true; draw(); }) }, "Refresh");
  if (!Icons.ready) {
    loading.hidden = false; Icons.progress = p => { bar.style.width = Math.round(p * 100) + "%"; };
    post("/api/icons").then(() => { Icons.ready = true; draw(); }).catch(e => { note.textContent = e.message + " Open the inventory again to retry."; }).finally(() => { loading.hidden = true; Icons.progress = null; });
  }
  await dialog(player, h("div.invbox", {}, box, boxes, loading, note, h("div", {}, again), tip), { confirm: "Done", cancel: "" });
}

function lineEl(l) {
  const m = l.match(/^(\[[\d:]+)( |\] \[[^\]]*\/)(INFO|WARN|ERROR|FATAL)?(.*)$/), c = /(\/| )(ERROR|FATAL)\]/.test(l) || /^\s+at |Exception/.test(l) ? "span.e" : /(\/| )WARN\]/.test(l) ? "span.w" : "span";
  const i = l.indexOf("]: "); return m && i > 0 ? h(c, {}, h("span.t", {}, l.slice(1, 9) + "  "), l.slice(i + 3) + "\n") : h(c, {}, l + "\n");
}
// One live log at a time. Leaving a tab waits a moment, so it can't cancel the next tab's feed.
let unfollowTimer;
const follow = name => { clearTimeout(unfollowTimer); return call("subscribe", { name }); };
const unfollow = () => { clearTimeout(unfollowTimer); unfollowTimer = setTimeout(() => call("subscribe", { name: "" }).catch(() => { }), 3000); };
const past = {};
function entry(name, placeholder, send, cls = "") {
  const hist = past[name + cls] ||= []; let at = hist.length;
  const i = h("input", { placeholder, maxLength: 600, "aria-label": placeholder, spellcheck: false, autocomplete: "off", onkeydown: e => {
    if (e.key === "ArrowUp" && at > 0) { i.value = hist[--at]; e.preventDefault(); } else if (e.key === "ArrowDown" && at < hist.length) { i.value = hist[++at] || ""; e.preventDefault(); } } }), b = h("button.go", { "aria-label": "Send" }, PHONE ? glyph("send") : "Send");
  return { el: h("form.entry" + cls, { onsubmit: async e => { e.preventDefault(); const v = i.value.trim(); if (!v) return; b.disabled = true; try { await send(v); hist.push(v); at = hist.length; i.value = ""; } catch (x) { oops(x); } b.disabled = false; i.focus(); } }, i, b),
    enable: on => { i.disabled = b.disabled = !on; i.placeholder = on ? placeholder : "Start the server to type here"; } };
}
function tabConsole(box, name) {
  const log = h("pre.log", { tabIndex: 0, "aria-label": "Server console" }), en = entry(name, "Type a command, without the slash", v => cmd(name, v.replace(/^\//, "")));
  const add = ls => { const low = log.scrollHeight - log.scrollTop - log.clientHeight < 40; log.append(...ls.filter(Boolean).map(lineEl)); while (log.childNodes.length > 3000) log.firstChild.remove(); if (low) log.scrollTop = log.scrollHeight; };
  box.append(log, en.el);
  follow(name).then(l => { add(l.length ? l : ["No log yet. It appears when the server starts."]); log.scrollTop = log.scrollHeight; }).catch(oops);
  let on; return { log: e => { if (e.reset) log.replaceChildren(); add(e.lines); }, update: s => { if (on !== isUp(s)) en.enable(on = isUp(s)); }, leave: unfollow };
}
function tabChat(box, name) {
  const c = h("div.chat", { tabIndex: 0 }), en = entry(name, "Write to everyone on the server", v => cmd(name, "say " + v), ".talk"); let any = false;
  const fresh = (p, x) => Date.now() > until || !tail.includes(p + "\n" + x);
  const add = (t, p, x, soft) => { const low = c.scrollHeight - c.scrollTop - c.clientHeight < 60; if (!any) { c.replaceChildren(); any = true; } c.append(h("p" + (soft ? ".soft" : ""), {}, h("time", {}, t), h(soft ? "span" : "b", {}, p), soft ? " " + x : ": " + x)); if (low) c.scrollTop = c.scrollHeight; };
  const old = h("p.note", { hidden: true, style: "margin:0" }, "This server was started without Cyrillic support, so Cyrillic shows up as question marks. Restart it once to fix this. Messages already lost stay as they are.");
  c.append(h("p.soft", {}, "No messages yet.")); box.append(old, c, en.el);
  let ready = false, until = 0; const tail = [], early = []; // listen first, so nothing sent while the history loads is missed
  follow(name).then(() => call("history", { name, days: 7 })).then(d => { for (const [t, k, p, x] of d.events.slice(-300)) if (p) { if (k === "chat" || k === "say") add(when(t), p, x); else if (k !== "command") add(when(t), p, x || WORD[k], true); } c.scrollTop = c.scrollHeight; tail.push(...d.events.slice(-12).map(x => x[2] + "\n" + x[3])); ready = true; until = Date.now() + 1500; for (const l of early) line(l); }).catch(oops);
  const line = l => { const i = l.indexOf("]: "), t = l.slice(1, 6), m = l.slice(i + 3); let r;
    if (r = m.match(/^(?:\[Not Secure\] )?<([^>]+)> (.*)/)) fresh(r[1], r[2]) && add(t, r[1], r[2]); else if (r = m.match(/^(?:\[Not Secure\] )?\[Server\] (.*)/)) fresh("Server", r[1]) && add(t, "Server", r[1]); else if (r = m.match(/^(\S+) (joined|left) the game$/)) add(t, r[1], r[2], true); };
  let on; return { log: e => { for (const l of e.lines) ready ? line(l) : early.push(l); },
    update: s => { old.hidden = !s.ascii; if (on !== isUp(s)) en.enable(on = isUp(s)); }, leave: unfollow };
}

const willStop = name => { const s = server(name); return isUp(s) ? ` The server stops for this and starts again${s.online ? `; ${s.players.join(", ") || "players"} will be disconnected` : ""}.` : ""; };
async function resetWorld(name, seed0) {
  const t = h("input", { required: true, pattern: name.replace(/[.*+?^${}()|[\]\\\-]/g, "\\$&"), autocomplete: "off", title: name }), k = h("input", { type: "checkbox", checked: true }), seed = h("input", { value: seed0, placeholder: "Random" }), seeds = seedFinder(seed, () => server(name)?.version);
  const yes = await dialog(`Reset the world of ${name}?`, [h("p", {}, `Builds, inventories, advancements and player statistics are deleted. A backup is made first.${willStop(name)}`), h("label.c", {}, k, h("span", {}, "Keep datapacks")), field("New seed", seed), seeds.el, field(`Type ${name} to confirm`, t)], { confirm: "Reset world", danger: true });
  seeds.close(); if (!yes) return;
  await call("world_reset", { name, keep_datapacks: k.checked, seed: seed.value.trim() });
}
function tabWorlds(box, name) {
  const load = () => call("worlds", { name }).then(draw).catch(oops);
  box.append(h("p.soft", {}, "Loading worlds")); load();
  function draw(d) {
    box.replaceChildren(h("section", {}, h("div.row.wrap", {}, h("h2.grow", {}, "Worlds"), h("button", { onclick: act(addMap) }, "Add a map (.zip)")),
      h("div.list", {}, d.worlds.map(w => h("div.item", {}, h("div.grow", {}, h("b", {}, w.name), " ", w.active && h("span.tag", {}, "In use"), h("p.small.soft", {}, w.modified ? `${size(w.size)}, saved ${when(w.modified)}` : "Created when the server starts")),
        more(w.name, w.modified && h("button", { onclick: act(() => call("world_backup", { name, world: w.name })) }, "Back up"),
        w.modified && h("button", { onclick: () => download(`${S.info.home}/${name}/${w.name}`) }, "Download"),
        w.active ? w.modified && h("button.danger", { onclick: act(() => resetWorld(name, d.seed)) }, "Reset") : [h("button", { onclick: act(async () => { if (await sure(`Use ${w.name}?`, `${name} will load this world. The current one stays in the list.${willStop(name)}`, "Use this world", false)) await call("world_activate", { name, world: w.name }); }) }, "Use"),
          h("button.danger", { onclick: act(async () => { if (!await sure(`Delete ${w.name}?`, "It moves to the trash in Storage, where you can restore it.", "Delete")) return; await call("world_delete", { name, world: w.name }); load(); }) }, "Delete")]))))),
      h("section", {}, h("h2", {}, "Backups"), d.backups.length ? h("div.list", {}, d.backups.map(b => h("div.item", {}, h("div.grow", {}, h("b", {}, when(b.time)), h("p.small.soft.cut", {}, `${size(b.size)}, ${b.kind === "auto" ? "made automatically before a change" : b.file}`)),
        more("Backup from " + when(b.time), h("button", { onclick: act(async () => { if (await sure("Restore this backup?", `The world from ${when(b.time)} replaces the current one, which is backed up first.${willStop(name)}`, "Restore")) await call("world_restore", { name, path: b.path }); }) }, "Restore"),
        h("button", { onclick: () => download(b.path) }, "Download"),
        h("button.danger", { onclick: act(async () => { if (!await sure("Delete this backup?", "It moves to the trash in Storage.", "Delete")) return; await call("trash", { paths: [b.path] }); load(); }) }, "Delete"))))) : h("p.soft", {}, "No backups yet. Resetting a world makes one automatically and keeps the last three.")));
  }
  async function addMap() {
    const [f] = await pick(".zip"); if (!f) return;
    const tmp = await upload(f), roots = await call("map_inspect", { path: tmp });
    const root = h("select", {}, options(roots.map(r => [r, r.replace(/\/$/, "") || "(top of the zip)"]))), n = h("input", { required: true, pattern: "[A-Za-z0-9_][A-Za-z0-9_. \\-]{0,60}", title: "Latin letters, digits, spaces, dots, - and _", value: (roots[0].split("/").slice(-2)[0] || f.name.replace(/\.zip$/i, "")).replace(/[^A-Za-z0-9_.-]+/g, "_").replace(/^[^A-Za-z0-9_]+/, "") || "map" }), use = h("input", { type: "checkbox", checked: true });
    if (!await dialog("Add this map", [roots.length > 1 && field("World in the zip", root), field("World name", n), h("label.c", {}, use, h("span", {}, "Use it now.", h("span.soft", {}, willStop(name)))), h("p.small.soft", {}, `Maps usually need the Minecraft version they were made for. ${name} runs ${server(name).version}.`)], { confirm: "Add map" })) return;
    await call("map_import", { name, path: tmp, world: n.value.trim(), root: root.value, activate: use.checked });
  }
  return { done: load };
}

// ---------------------------------------------------------------- seed search
// The search runs in seeds.js on this computer, never on the laptop.
const SEED_VERSIONS = ["26.4", "26.3", "26.2", "26.1", "1.21.11", "1.21.9", "1.21.6", "1.21.5", "1.21.4", "1.21.3", "1.21.1", "1.20.6", "1.19.4", "1.19.2", "1.18.2", "1.17.1", "1.16.5", "1.16.1", "1.15.2", "1.14.4", "1.13.2"];
const vnum = v => { const [a, b = 0, c = 0] = v.split(".").map(Number); return a * 1e6 + b * 1e3 + c; };
/** The rules a version uses: the first known version that is the same or newer, within the same series. */
function seedRules(v) {
  if (!/^[\d.]+$/.test(v || "") || vnum(v) < vnum("1.13")) return null;
  const series = x => x.split(".").slice(0, 2).join("."), same = SEED_VERSIONS.filter(x => series(x) === series(v)).reverse();
  return same.find(x => vnum(x) >= vnum(v)) || same.pop() || (vnum(v) > vnum(SEED_VERSIONS[0]) ? SEED_VERSIONS[0] : null);
}
const PLACES = { desert_pyramid: "Desert temple", jungle_pyramid: "Jungle temple", swamp_hut: "Witch hut", monument: "Ocean monument", mansion: "Woodland mansion", fortress: "Nether fortress", bastion_remnant: "Bastion", ruined_portal_nether: "Ruined portal (Nether)" };
const NETHER = ["fortress", "bastion_remnant", "ruined_portal_nether", "nether_wastes", "soul_sand_valley", "crimson_forest", "warped_forest", "basalt_deltas"];
const place = id => PLACES[id] || (id[0].toUpperCase() + id.slice(1)).replace(/_/g, " ");
const Seeds = { rules: "", want: [], found: [], tried: 0, time: 0 };   // kept, so a dialog closed by accident loses nothing

/** Folded search under a seed field in a dialog. version() is the Minecraft version of the world; "Use" fills the field. */
function seedFinder(seed, version) {
  const Z = Seeds; let workers = [], list = [], lister, t0 = 0, error = "", tick, early = false;
  const names = h("datalist", { id: "places" }), input = h("input", { placeholder: "Village, cherry grove, bastion", autocomplete: "off", onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); add(); } } });
  input.setAttribute("list", "places"); input.setAttribute("form", "");      // not part of the dialog's own form
  const chosen = h("div", {}), go = h("button", { type: "button", onclick: () => workers.length ? stop() : search() }), state = h("p.small.soft.grow", { role: "status" }), results = h("div", {}), note = h("p.small.soft", {}),
    body = h("div.seeds", {}, h("div.row", { style: "align-items:flex-end" }, h("div.grow", {}, field("Structure or biome", input)), h("button", { type: "button", onclick: () => add() }, "Add")), names, chosen, h("div.row", {}, go, state), results, note),
    no = h("p.small.soft", { hidden: true }, "The search works for Minecraft 1.13 and newer."),
    el = h("details", { ontoggle: () => { if (el.open && !list.length) reload(); } }, h("summary", {}, "Find a seed by structures and biomes"), no, body);
  input.addEventListener("input", e => { if (e.inputType === "insertReplacementText" || !e.inputType) { if (list.some(p => p.label === input.value)) add(); } });
  seed.addEventListener("input", () => drawFound());
  const say = t => { error = t; status(); };

  const clear = () => { Z.found = []; Z.tried = Z.time = 0; error = ""; };
  function reload() {
    stop(); lister?.terminate(); list = []; early = false; names.replaceChildren();
    const rules = seedRules(version()); no.hidden = !!rules; body.hidden = !rules;
    if (!rules || !el.open) return;
    if (Z.rules !== rules) { clear(); Z.rules = rules; }
    tick ||= setInterval(() => { if (workers.length) status(); }, 500);
    lister = new Worker("/seeds.js");
    lister.onmessage = ({ data }) => {
      lister.terminate(); if (data.error) return say(data.error);
      list = data.list.filter(p => !/^end_|^nether_fossil$/.test(p[2])).map(([kind, id, key]) => ({ kind, id, key, label: place(key) }));
      for (const p of list) if (p.kind && list.some(q => !q.kind && q.label === p.label)) p.label += " (biome)";
      list.sort((a, b) => a.label.localeCompare(b.label));
      names.replaceChildren(...list.map(p => h("option", { value: p.label }, p.kind ? "Biome" : "Structure")));
      const lost = Z.want.filter(w => !list.some(p => p.key === w.key && p.kind === w.kind));
      if (lost.length) { error = `Not in Minecraft ${version()}, so removed: ${lost.map(w => w.label).join(", ")}.`; Z.want = Z.want.filter(w => !lost.includes(w)); }
      for (const w of Z.want) w.id = list.find(p => p.key === w.key && p.kind === w.kind).id;
      draw(); if (early) { early = false; add(); }
    };
    lister.postMessage({ job: "list", version: rules }); draw();
  }
  function add() {
    const q = input.value.trim().toLowerCase(); if (!q) return;
    if (!list.length) { early = true; return; }          // the names are still loading
    const norm = s => s.toLowerCase(), hits = list.filter(p => norm(p.label).includes(q) || p.key.replace(/_/g, " ").includes(q)), exact = hits.find(p => norm(p.label) === q || p.key.replace(/_/g, " ") === q);
    const p = exact || (hits.length === 1 && hits[0]);
    if (!p) return say(hits.length ? `Which one: ${hits.slice(0, 8).map(x => x.label).join(", ")}?` : `Minecraft ${version()} has no structure or biome called "${input.value.trim()}".`);
    input.value = ""; input.focus(); error = "";
    if (Z.want.some(w => w.key === p.key && w.kind === p.kind)) return;
    if (Z.want.length === 10) return say("Ten places at once is the limit.");
    stop(); clear(); Z.want.push({ ...p, radius: p.key === "stronghold" ? 2000 : Z.want.at(-1)?.key !== "stronghold" && Z.want.at(-1)?.radius || 500 }); draw();
  }
  function search() {
    if (input.value.trim()) { add(); if (input.value.trim()) return; }      // typed, but not added yet
    if (!Z.want.length) return input.focus();
    const bad = chosen.querySelector("input:invalid"); if (bad) return bad.reportValidity();
    if (Z.found.length % 5 === 0) Z.goal = Z.found.length + 5;
    error = ""; t0 = performance.now();
    const n = Math.max(1, Math.min(8, (navigator.hardwareConcurrency || 2) - 1));
    workers = [...Array(n)].map(() => {
      const w = new Worker("/seeds.js");
      w.onerror = () => { error = "The seed search could not start. Restart the app."; stop(); };
      w.onmessage = ({ data }) => {
        if (!workers.includes(w)) return;
        if (data.error) { error = data.error; return stop(); }
        Z.tried += data.tried;
        if (data.found && !Z.found.some(f => f.seed === data.found.seed)) { Z.found.push(data.found); if (Z.found.length >= Z.goal) return stop(); draw(); }
      };
      w.postMessage({ job: "search", version: Z.rules, conds: Z.want.map(({ kind, id, radius }) => ({ kind, id, radius })) });
      return w;
    });
    draw();
  }
  function stop() { if (workers.length) { workers.forEach(w => w.terminate()); workers = []; Z.time += performance.now() - t0; } draw(); }
  function status() {
    const on = workers.length > 0, sec = (Z.time + (on ? performance.now() - t0 : 0)) / 1000;
    go.textContent = on ? "Stop" : Z.found.length ? "Find more" : "Search";
    state.textContent = error || (!Z.want.length ? "Add at least one structure or biome." : on ? `Searching, ${Z.tried.toLocaleString("en-GB")} seeds checked in ${Math.round(sec)} s.${!Z.found.length && sec > 60 ? " This combination is rare. A larger distance helps most." : ""}`
      : Z.tried ? `${Z.tried.toLocaleString("en-GB")} seeds checked.` : "");
  }
  const distance = p => { const i = h("input.num", p); i.setAttribute("form", ""); return i; };
  function draw() {
    chosen.replaceChildren(Z.want.length ? h("div.list", {}, Z.want.map(w => h("div.item", {}, h("div.grow", {}, h("b", {}, w.label), h("p.small.soft", {}, NETHER.includes(w.key) ? "In the Nether, from a portal at spawn" : w.key === "stronghold" ? "Never closer than about 1,200 blocks" : w.kind ? "Biome" : "Structure")),
      h("label.row.small", {}, "within ", distance({ type: "number", min: w.key === "stronghold" ? 1200 : 16, max: w.key === "stronghold" ? 3000 : 2000, required: true, value: w.radius, style: "width:92px", "aria-label": `Distance to ${w.label} in blocks`, oninput: e => { if (e.target.validity.valid) { const v = Math.round(+e.target.value); if (workers.length) { workers.forEach(x => x.terminate()); workers = []; } w.radius = v; clear(); drawFound(); } } }), " blocks"),
      h("button", { type: "button", "aria-label": `Remove ${w.label}`, onclick: () => { stop(); clear(); Z.want = Z.want.filter(x => x !== w); draw(); } }, "Remove")))) : "");
    drawFound();
  }
  function drawFound() {
    status();
    results.replaceChildren(...Z.found.map(f => h("div.item", {}, h("div.grow", {}, h("b.num", {}, f.seed), h("p.small.soft", {}, `Spawn is near X ${f.spawn[0]}, Z ${f.spawn[1]}`), Z.want.map((w, i) => {
      const [x, y, z] = f.at[i], k = NETHER.includes(w.key) ? 8 : 1;
      return h("p.small", {}, `${w.label}: X ${x}, ${y ? `Y ${y}, ` : ""}Z ${z}${k > 1 ? " in the Nether" : ""}, ${Math.round(Math.hypot(x - f.spawn[0] / k, z - f.spawn[1] / k))} blocks away`);
    })), h("button", { type: "button", disabled: seed.value.trim() === f.seed, "aria-label": `Use seed ${f.seed}`, onclick: () => { stop(); seed.value = f.seed; drawFound(); } }, seed.value.trim() === f.seed ? "In use" : "Use"))));
    results.className = Z.found.length ? "list" : "";
    const v = version() || "", rules = Z.rules;
    note.textContent = `Distances are measured from the spawn point. The search runs on this computer, not on the laptop.${vnum(v) > vnum(SEED_VERSIONS[0]) ? ` Minecraft ${v} is newer than this search knows, so it uses the rules of ${rules}: check a seed before you rely on it.` : ""} Datapacks that change world generation make the results wrong.`;
  }
  return { el, reload, close: () => { stop(); lister?.terminate(); clearInterval(tick); } };
}

const toggle = (on, label, fn) => h("label.c", { style: "align-items:center" }, h("input", { type: "checkbox", checked: on, "aria-label": label, style: "margin:0", onchange: async e => { e.target.disabled = true; try { await fn(e.target.checked); } catch (x) { e.target.checked = !e.target.checked; oops(x); } e.target.disabled = false; } }));
/** Search box that finds plugins or datapacks on the internet and installs the build for this server. */
function finder(name, kind) {
  const what = kind + "s", q = h("input", { type: "search", placeholder: kind === "plugin" ? "Plugin name, for example LuckPerms" : "Datapack name, for example Terralith", "aria-label": `Search ${what} by name`, maxLength: 100, spellcheck: false, autocomplete: "off" }), b = h("button.go", {}, "Search"), out = h("div", { "aria-live": "polite" });
  let last = "", n = 0;
  const count = x => x >= 1e6 ? (x / 1e6).toFixed(1) + "M" : x >= 1e3 ? Math.round(x / 1e3) + "K" : String(x);
  const install = r => act(async () => {
    if (r.installed && !await sure(`Update ${r.title}?`, `The newest version for this server replaces the installed one. ${kind === "plugin" ? "The old .jar goes to the trash and its settings stay." : "The old file goes to the trash if it came from this search."}`, "Update", false)) return;
    await call("addon_install", { name, kind, source: r.source, id: r.id, title: r.title });
  });
  const key = act(async () => {
    const i = h("input", { type: "password", autocomplete: "off" });
    if (!await dialog("CurseForge API key", [h("p", {}, "CurseForge lets apps search and download only with a personal key. Create one at ", h("a", { href: "https://console.curseforge.com/", target: "_blank", rel: "noreferrer" }, "console.curseforge.com"), ", then paste it here. It is stored on the laptop."), field("API key", i, "Leave empty to turn CurseForge off")], { confirm: "Save" })) return;
    await call("curseforge_key", { key: i.value }); ok("Saved"); search();
  });
  function draw(d) {
    out.replaceChildren(...[...d.problems.map(p => h("p.small.warn", { style: "margin-top:10px" }, p + ".")),
      d.results.length ? h("div.list", {}, d.results.map(r => h("div.item", {}, h("div.grow", {}, h("a.t", { href: r.page, target: "_blank", rel: "noreferrer", title: "Open its page" }, r.title), " ", h("span.tag", {}, r.site), r.installed && [" ", h("span.tag", {}, "Installed")],
        h("p.small.soft.cut", { title: r.info }, r.info), h("p.small.soft", {}, [r.author && "by " + r.author, count(r.downloads) + " downloads"].filter(Boolean).join(", "), r.block && h("span.warn", {}, ". " + r.block))),
        r.block ? h("a.btn", { href: r.page, target: "_blank", rel: "noreferrer" }, "Open page") : h("button", { onclick: install(r) }, r.installed ? "Update" : "Install"))))
        : h("p.soft", { style: "margin-top:12px" }, `Nothing found for ${d.version} on ${d.sites.join(", ") || "any site"}. Check the spelling, or try a shorter name.`),
      h("div.row.wrap.small.soft", { style: "margin-top:8px" }, `Shown for Minecraft ${d.version}, from ${d.sites.join(", ")}.`, h("button.flat.small", { onclick: key }, d.key ? "Change CurseForge key" : "Add CurseForge"), h("button.flat.small", { onclick: () => { last = ""; n++; q.value = ""; out.replaceChildren(); } }, "Close"))].filter(Boolean));
  }
  async function search(quiet) {
    const m = ++n; if (!quiet) { b.disabled = true; out.replaceChildren(h("p.soft", { style: "margin-top:12px" }, "Searching")); }
    try { const d = await call("addon_search", { name, kind, query: last }); if (m === n) draw(d); }
    catch (e) { if (m === n && !quiet) { out.replaceChildren(); oops(e); } } finally { b.disabled = false; }
  }
  return { el: h("div.find", {}, h("form", { onsubmit: e => { e.preventDefault(); last = q.value.trim(); if (last) search(); } }, q, b), out),
    again: () => { if (last) search(true); } };
}
function tabDatapacks(box, name) {
  const find = finder(name, "datapack"), load = () => call("datapacks", { name }).then(draw).catch(oops); load();
  const add = async files => { for (const f of files) { try { ok(await call("datapack_add", { name, path: await upload(f), filename: f.name })); } catch (e) { oops(new Fail(`${f.name}: ${e.message}`)); } } load(); };
  dropzone(box, add);
  function draw(d) {
    box.replaceChildren(h("div.head", {}, h("div.grow", {}, h("h2", {}, "Datapacks"), h("p.small.soft", {}, `In the world ${d.world}. Changes apply right away while the server runs. World generation packs need a new world.`)), h("button.go", { onclick: act(async () => add(await pick(".zip", true))) }, "Add datapacks (.zip)")), find.el,
      d.packs.length ? h("div.list", {}, d.packs.map(p => h("div.item", {}, toggle(p.enabled, "Enable " + p.name, async on => { ok(await call("datapack_toggle", { name, pack_name: p.name, enabled: on })); load(); }),
        h("div.grow" + (p.enabled ? "" : ".soft"), {}, h("b", {}, p.name.replace(/\.zip$/, "")), h("p.small.soft", {}, p.broken ? h("span.bad", {}, "Broken: pack.mcmeta can't be read") : p.info || size(p.size))),
        more(p.name, h("button.danger", { onclick: act(async () => { if (!await sure(`Delete ${p.name}?`, "It moves to the trash in Storage.", "Delete")) return; ok(await call("datapack_delete", { name, pack_name: p.name, enabled: p.enabled })); load(); }) }, "Delete"))))) : h("p.empty", {}, "No datapacks in this world. Search for one by name, or " + (PHONE ? "add .zip files." : "drop .zip files here.")));
  }
  return { done: () => { load(); find.again(); } };
}
function tabPlugins(box, name) {
  let dirty = false; const find = finder(name, "plugin"), load = () => Promise.all([call("plugins", { name }), call("base_list")]).then(([l, b]) => draw(l, new Set(b.map(p => p.title.toLowerCase())))).catch(oops); load();
  const touched = () => { if (isUp(server(name))) dirty = true; load(); };
  const add = async files => { for (const f of files) { try { await call("plugin_add", { name, path: await upload(f), filename: f.name }); ok(f.name + " was added"); } catch (e) { oops(new Fail(`${f.name}: ${e.message}`)); } } touched(); };
  dropzone(box, add);
  function draw(l, base) {
    box.replaceChildren(...[h("div.head", {}, h("div.grow", {}, h("h2", {}, "Plugins"), h("p.small.soft", {}, "Changes apply after a restart.")), h("button", { onclick: act(() => copyPlugins(name)) }, "Copy plugins"), h("button.go", { onclick: act(async () => add(await pick(".jar", true))) }, "Add plugins (.jar)")), find.el,
      dirty && h("div.note.row", { style: "margin-bottom:14px" }, h("span.grow", {}, "Restart the server to apply your changes."), h("button", { onclick: ev => { dirty = false; restart(server(name))(ev); load(); } }, "Restart")),
      l.length ? h("div.list", {}, l.map(p => h("div.item", {}, toggle(p.enabled, "Enable " + p.title, async on => { await call("plugin_toggle", { name, folder: p.folder, file: p.file, enabled: on }); touched(); }),
        h("div.grow" + (p.enabled ? "" : ".soft"), {}, h("b", {}, p.title), " ", h("span.soft.small", {}, p.version), h("p.small.soft.cut", {}, p.broken ? h("span.bad", {}, "Not a readable plugin") : p.info || p.file)),
        more(p.title, !p.broken && (base.has(p.title.toLowerCase()) ? h("a.tag", { href: "#/base", title: "Open the base plugins" }, "In base") : h("button.flat", { title: "Keep a copy that you can add to any server", onclick: act(async () => { ok(await call("base_add", { name, files: [p.file] })); load(); }) }, "Add to base")),
        h("button.danger", { onclick: act(async () => { if (!await sure(`Delete ${p.title}?`, "The .jar moves to the trash. The plugin's settings folder stays.", "Delete")) return; await call("plugin_delete", { name, folder: p.folder, file: p.file }); touched(); }) }, "Delete"))))) : h("p.empty", {}, "No plugins yet. Search for one by name, or " + (PHONE ? "add .jar files." : "drop .jar files here."))].filter(Boolean));
  }
  return { done: j => { if (/Restart the server to use it$/.test(j.text || "")) dirty = true; load(); find.again(); } };
}

/** Checkbox list. Returns the element and the chosen file names. */
function chooser(items, row, on = () => true) {
  const boxes = items.map(p => [p, h("input", { type: "checkbox", checked: on(p), disabled: p.how === "none" })]);
  return { el: h("div.list.choose", {}, boxes.map(([p, i]) => h("label.item", {}, i, h("div.grow", {}, row(p))))), files: () => boxes.filter(([, i]) => i.checked).map(([p]) => p.file) };
}
/** Dialog that copies plugins to a server from the base set or another server, in versions that fit. */
async function copyPlugins(name) {
  const base = await call("base_list"), others = S.status.servers.filter(s => s.name !== name && s.version), from = h("select", {}, options([...(base.length ? [[".base", `Base plugins (${base.length})`]] : []), ...others.map(s => [s.name, `${s.name} (${s.version})`])]));
  if (!from.options.length) { ok("There are no other servers and no base plugins to copy from."); return; }
  const out = h("div", { "aria-live": "polite" }), keep = h("input", { type: "checkbox" }), keepRow = h("label.c", {}, keep, h("span", {}, "Copy their settings too", h("br"), h("span.soft.small", {}))); let list, n = 0;
  const what = p => p.how === "none" ? h("span.bad", {}, `Can't be added: it ${p.why}`)
    : p.how === "copy" ? "Same Minecraft version, so the same file"
      : p.how === "site" ? `Newest version for this server from ${p.site}: ${p.to}`
        : p.how === "near" ? h("span.warn", {}, `Made for ${p.made}, from ${p.site}: ${p.to}. It may not work`)
          : h("span.warn", {}, "No version for this server was found. The same file is copied and may not work");
  const load = async () => {
    const m = ++n, src = from.value; list = null; keepRow.hidden = true; go.disabled = true; out.replaceChildren(h("p.soft", {}, "Looking for the versions that fit this server"));
    try {
      const d = await call("transfer_plan", { name, source: src }); if (m !== n) return;
      list = chooser(d.plugins, p => [h("b", {}, p.title), " ", h("span.soft.small", {}, p.version), !p.enabled && [" ", h("span.tag", {}, "Off")], p.installed != null && [" ", h("span.tag", {}, `${name} has ${p.installed || "it"}`)], h("p.small.soft", {}, what(p))], p => p.enabled && p.how !== "none" && p.installed == null);
      out.replaceChildren(...[...d.problems.map(p => h("p.small.warn", {}, p + ".")), d.plugins.length ? list.el : h("p.soft", {}, "There are no plugins here.")]);
      const some = d.plugins.some(p => p.settings); keepRow.hidden = !some; keep.disabled = d.running; if (d.running) keep.checked = false;
      $(".small", keepRow).textContent = d.running ? `Stop ${src} first: settings copied while it runs can be damaged.` : "Also what they saved, such as homes and permissions. Settings that this server already has stay.";
      go.disabled = !d.plugins.some(p => p.how !== "none");
    } catch (e) { if (m === n) out.replaceChildren(h("p.bad", {}, e.message)); }
  };
  from.addEventListener("change", load);
  const done = dialog(`Copy plugins to ${name}`, [field("From", from), out, keepRow], { confirm: "Add plugins" }), go = $("dialog:last-of-type button.go"); load();
  const yes = await done; n++; if (!yes || !list) return;
  await call("transfer", { name, source: from.value, files: list.files(), settings: keep.checked && !keepRow.hidden });
}
/** What happened to each plugin. A toast is too short for that. */
function showReport(j) {
  const bad = j.report.filter(r => r.state === "failed"), look = j.report.filter(r => r.state === "check"), fine = j.report.filter(r => r.state === "done" || r.state === "same");
  if (!bad.length && !look.length) return;                 // the toast says it all
  const part = (t, l, c) => l.length ? h("section", {}, h("h3", {}, t), h("div.list", {}, l.map(r => h("div.item", {}, h("div.grow", {}, r.title && h("b", {}, r.title), h("p.small." + c, {}, r.text + (/[.!?]$/.test(r.text) ? "" : "."))))))) : [];
  dialog(j.text.replace(/\. Restart the server to use it$/, "").replace(/^.*its world\. /, ""), [part("Not added", bad, "bad"), part("Check these", look, "warn"), part("Fine", fine, "soft")], { confirm: "OK", cancel: "" });
}
function pageBase() {
  const box = h("div", {}), load = () => call("base_list").then(draw).catch(oops); $("main").append(PHONE ? h("header.bar", {}, Phone.bar("Base plugins", "For any server", "#/servers")) : "", h("div.page", {}, box)); load();
  const add = async files => { for (const f of files) { try { await call("base_upload", { path: await upload(f), filename: f.name }); ok(f.name + " was added"); } catch (e) { oops(new Fail(`${f.name}: ${e.message}`)); } } load(); };
  dropzone(box, add);
  const take = act(async () => {
    const from = h("select", {}, options(S.status.servers.map(s => s.name))), out = h("div", {}); let list, n = 0;
    const show = async () => { const m = ++n; list = null; try { const l = (await call("plugins", { name: from.value })).filter(p => !p.broken); if (m !== n) return; list = chooser(l, p => [h("b", {}, p.title), " ", h("span.soft.small", {}, p.version)], p => p.enabled); out.replaceChildren(l.length ? list.el : h("p.soft", {}, "This server has no plugins.")); } catch (e) { oops(e); } };
    from.addEventListener("change", show); show();
    if (!await dialog("Add plugins to the base", [field("Server", from), out], { confirm: "Add to base" }) || !list) return;
    ok(await call("base_add", { name: from.value, files: list.files() })); load();
  });
  function draw(l) {
    box.replaceChildren(h("div.head", {}, !PHONE && h("h1", {}, "Base plugins"), S.status?.servers.length ? h("button", { onclick: take }, "Add from a server") : [], h("button.go", { onclick: act(async () => add(await pick(".jar", true))) }, "Add plugins (.jar)")),
      h("p.soft", { style: "margin-bottom:14px;max-width:70ch" }, "Plugins you want on every server, whatever its Minecraft version. Add them on a server's Plugins tab with Copy plugins, or when you create a server. The app finds the version of each plugin that fits."),
      l.length ? h("div.list", {}, l.map(p => h("div.item", {}, h("div.grow", {}, h("b", {}, p.title), " ", h("span.soft.small", {}, p.version), p.site && [" ", h("span.tag", {}, p.site)], h("p.small.soft.cut", {}, p.info || p.file)),
        h("button.danger", { onclick: act(async () => { if (!await sure(`Remove ${p.title} from the base?`, "Servers that have it keep it.", "Remove")) return; await call("base_remove", { file: p.file }); load(); }) }, "Remove")))) : h("p.empty", {}, "No base plugins yet. Add them from a server, or " + (PHONE ? "from .jar files." : "drop .jar files here.")));
  }
  return { done: load };
}
function tabHistory(box, name) {
  let days = 7, kind = "";
  const sel = h("select", { style: "width:auto", "aria-label": "Period", onchange: () => { days = +sel.value; load(); } }, options([[1, "Last 24 hours"], [7, "Last 7 days"], [30, "Last 30 days"], [0, "Everything"]].map(([a, b]) => [String(a), b]), "7")),
    ks = h("select", { style: "width:auto", "aria-label": "Show", onchange: () => { kind = ks.value; drawEv(); } }, options([["", "Everything"], ["join leave", "Joins and leaves"], ["event advancement", "Deaths and advancements"], ["chat say", "Chat"], ["command", "Commands"], ["start stop", "Server"]])), chart = h("div", {}), evs = h("div", {}); let data;
  box.append(h("section", {}, h("div.row.wrap", {}, h("h2.grow", {}, "Who played when"), sel), chart), h("section", {}, h("div.row.wrap", {}, h("h2.grow", {}, "What happened"), ks), evs));
  const load = () => call("history", { name, days }).then(d => { data = d; chart.replaceChildren(gantt(d)); drawEv(); }).catch(oops); load();
  function drawEv() { const e = data.events.filter(x => !kind || kind.split(" ").includes(x[1])).slice(-400).reverse(); evs.replaceChildren(e.length ? eventTable(e) : h("p.soft", {}, "Nothing in this period.")); }
}
function gantt({ sessions }) {
  if (!sessions.length) return h("p.soft", {}, "Nobody played in this period.");
  const tot = {}; sessions.forEach(([p, a, b]) => tot[p] = (tot[p] || 0) + b - a);
  const ps = Object.keys(tot).sort((a, b) => tot[b] - tot[a]), t0 = Math.min(...sessions.map(s => s[1])), t1 = Math.max(...sessions.map(s => s[2])), pad = Math.max(60, (t1 - t0) * .01), A = t0 - pad, B = t1 + pad;
  const W = 1000, L = 170, R = 34, H = ps.length * R + 58, x = t => L + (t - A) / (B - A) * (W - L - 8), NS = "http://www.w3.org/2000/svg";
  const e = (t, a, txt) => { const n = document.createElementNS(NS, t); for (const k in a) n.setAttribute(k, a[k]); if (txt != null) n.textContent = txt; return n; };
  const svg = e("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Play sessions per player" }), ev = sessions.flatMap(([, a, b]) => [[a, 1], [b, -1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let n = 0, prev, both = 0; for (const [t, d] of ev) { if (n > 1 && t > prev) { both += t - prev; svg.append(e("rect", { x: x(prev), width: Math.max(.5, x(t) - x(prev)), y: 0, height: ps.length * R, fill: "#e3a83c", opacity: .28 })); } n += d; prev = t; }
  const steps = [300, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800, 1209600, 2592000], st = steps.find(s => (B - A) / s <= 8) || 7776000, off = new Date(A * 1000).getTimezoneOffset() * 60;
  let day = ""; for (let t = Math.ceil((A - off) / st) * st + off; t < B; t += st) { const d = new Date(t * 1000), ds = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); svg.append(e("line", { x1: x(t), x2: x(t), y1: 0, y2: ps.length * R, stroke: "currentColor", opacity: .15 }));
    const tm = st < 86400 ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : ds; svg.append(e("text", { x: x(t), y: ps.length * R + 18, "text-anchor": "middle", class: "ax" }, tm)); if (st < 86400 && ds !== day) { svg.append(e("text", { x: x(t), y: ps.length * R + 34, "text-anchor": "middle", class: "ax" }, ds)); day = ds; } }
  const col = ["#3a7fb5", "#c4583a", "#3f9160", "#8a63b0", "#b08a1e", "#3b9c9c", "#b04f7e", "#6b7b8a"];
  ps.forEach((p, i) => { svg.append(e("text", { x: 0, y: i * R + 21, "font-weight": 600 }, p.slice(0, 14)), e("text", { x: L - 10, y: i * R + 21, "text-anchor": "end", class: "ax" }, dur(tot[p])));
    for (const [q, a, b] of sessions) if (q === p) { const r = e("rect", { x: x(a), y: i * R + 6, width: Math.max(2, x(b) - x(a)), height: R - 12, fill: col[i % 8] }); r.append(e("title", {}, `${p}: ${when(a)} to ${when(b)}, ${dur(b - a)}`)); svg.append(r); } });
  return h("div", {}, h("p", { style: "margin-bottom:10px" }, both ? `Two or more players were online together for ${dur(both)}, shown in yellow.` : "Players were never online at the same time."), h("div.gantt", {}, svg));
}

const SET = [["motd", "Text in the server list"], ["max-players", "Player limit", "n"], ["gamemode", "Game mode", ["survival", "creative", "adventure", "spectator"]], ["difficulty", "Difficulty", ["peaceful", "easy", "normal", "hard"]], ["view-distance", "View distance (chunks)", "n"], ["simulation-distance", "Simulation distance (chunks)", "n"], ["spawn-protection", "Spawn protection (blocks)", "n"], ["level-seed", "Seed for new worlds"], ["resource-pack", "Resource pack link"], ["server-port", "Port", "n"],
  ["pvp", "Players can hurt each other", "b"], ["hardcore", "Hardcore", "b"], ["white-list", "Only players on the whitelist", "b"], ["allow-flight", "Allow flying in survival", "b"], ["enable-command-block", "Command blocks", "b"], ["allow-nether", "Nether", "b"], ["force-gamemode", "Reset game mode when a player joins", "b"], ["online-mode", "Check Minecraft accounts", "b"]];
function tabSettings(box, name, s0) {
  const load = () => call("settings", { name }).then(draw).catch(oops); load();
  function draw(p) {
    const inp = {}, text = [], bools = [], s = server(name) || s0;
    for (const [k, t, type] of SET) { if (!(k in p) && k !== "motd") continue; const v = p[k] ?? "";
      if (type === "b") { inp[k] = h("input", { type: "checkbox", checked: v === "true" }); bools.push(h("label.c", {}, inp[k], h("span", {}, t, k === "online-mode" && [h("br"), h("span.small.soft", {}, "Off: anyone who can reach the server can join under any name, including yours")]))); }
      else { inp[k] = Array.isArray(type) ? h("select", {}, options(type.includes(v) ? type : [v, ...type], v)) : h("input", { value: v, ...(type === "n" && { type: "number", min: 0 }) }); text.push(field(t, inp[k])); } }
    const save = async again => {
      const ch = {}; for (const k in inp) { const v = inp[k].type === "checkbox" ? String(inp[k].checked) : inp[k].value; if (v !== (p[k] ?? "")) ch[k] = v; }
      if (Object.keys(ch).length) { await call("settings_set", { name, changes: ch }); Object.assign(p, ch); }
      if (again) await restart(server(name))(); else ok(Object.keys(ch).length ? "Saved. Settings apply when the server starts" : "Nothing to save");
    };
    const jar = h("select", { onchange: act(async () => { await call("set_jar", { name, jar: jar.value }); ok("Saved. Used at the next start"); }) }, options(s.jars, s.jar));
    box.replaceChildren(h("section", {}, h("h2", {}, "Game"), h("div.grid2", {}, text), h("div.grid2", { style: "margin-top:20px" }, bools), h("div.row.wrap", { style: "margin-top:20px" }, h("button.go", { onclick: act(() => save()) }, "Save"), isUp(s) && h("button", { onclick: act(() => save(true)) }, "Save and restart"), h("button.flat", { onclick: act(() => edit(`${S.info.home}/${name}/server.properties`, load)) }, "Edit all settings as text"))),
      h("section", {}, h("h2", {}, "This server"), h("div.grid2", {}, field("Paper file", jar),
        h("div", {}, h("label.c", { style: "margin-top:26px" }, h("input", { type: "checkbox", checked: s.boot, onchange: async e => { try { await call("set_boot", { name: e.target.checked ? name : null }); ok(e.target.checked ? `${name} waits for players after the laptop starts` : "No server starts with the laptop"); refresh(); } catch (x) { oops(x); } } }), h("span", {}, "Wait for players when the laptop starts", h("br"), h("span.small.soft", {}, "Only one server can do this"))))),
        h("div.row.wrap", { style: "margin-top:16px" }, h("button", { onclick: () => go("files/" + encodeURIComponent(`${S.info.home}/${name}`)) }, "Open folder"),
          isUp(s) && h("button.danger", { onclick: act(async () => { if (await sure(`Force ${name} to stop?`, "Use this only if the normal stop does not work. The last few minutes of the world may be lost.", "Force stop")) await call("stop", { name, force: true }); }) }, "Force stop"),
          h("button.danger", { onclick: act(async () => { const t = h("input", { required: true, autocomplete: "off", pattern: name.replace(/[.*+?^${}()|[\]\\\-]/g, "\\$&"), title: name }); if (!await dialog(`Delete ${name}?`, [h("p", {}, "The whole server, with its worlds and plugins, moves to the trash in Storage. You can restore it from there."), field(`Type ${name} to confirm`, t)], { confirm: "Delete server", danger: true })) return; await call("server_delete", { name }); go("servers"); refresh(); }) }, "Delete server"))));
  }
}

// ---------------------------------------------------------------- storage
function dropzone(el, fn) {
  let n = 0; const on = e => [...(e.dataTransfer?.types || [])].includes("Files");
  el.addEventListener("dragenter", e => { if (on(e)) { n++; el.classList.add("drop"); } }); el.addEventListener("dragleave", e => { if (on(e) && --n <= 0) { n = 0; el.classList.remove("drop"); } });
  el.addEventListener("dragover", e => on(e) && e.preventDefault()); el.addEventListener("drop", e => { if (!on(e)) return; e.preventDefault(); n = 0; el.classList.remove("drop"); fn([...e.dataTransfer.files]); });
}
addEventListener("dragover", e => e.preventDefault()); addEventListener("drop", e => e.preventDefault());
async function edit(path, then) {
  const f = await call("text_read", { path }), t = h("textarea", { value: f.text, spellcheck: false, readOnly: !f.writable, "aria-label": path });
  if (!await dialog(path.split("/").pop(), t, { wide: true, confirm: f.writable && "Save", cancel: f.writable ? "Cancel" : "Close" })) return;
  try { await call("text_write", { path, text: t.value.replace(/\r\n/g, "\n"), mtime: f.mtime }); ok("Saved"); then?.(); }
  catch (e) { oops(e); }
}
const ICON = d => { const i = h("span.ico", { "aria-hidden": "true" }); i.innerHTML = d ? '<svg viewBox="0 0 18 15" width="18" height="15"><path fill="#cf9a3a" d="M0 1h7l2 2h9v12H0z"/><path fill="#e8b955" d="M0 5h18v10H0z"/></svg>' : '<svg viewBox="0 0 18 15" width="18" height="15"><path fill="none" stroke="currentColor" opacity=".55" d="M3.5.5h7l4 4v10h-11zM10.500.5v4h4"/></svg>'; return i; };
const TEXT = /\.(txt|log|json|ya?ml|properties|sh|py|toml|cfg|conf|ini|md|mcmeta|mcfunction|csv|service|env|bat|js|html|css|xml)$|^\.[a-z_]+$/i;
function pageFiles(path) {
  const box = h("div.page", {}), H = S.info.home; $("main").append(box);
  if (path === "trash") return trash(box); if (path === "cleanup") return clean(box);
  path = path || S.info.files; const P = (a, b) => (a === "/" ? "" : a) + "/" + b, open = p => go("files/" + encodeURIComponent(p));
  let data, sort = ["name", 1]; const chosen = new Set();
  const load = () => call("ls", { path }).then(d => { data = d; path = d.path; chosen.clear(); draw(); }).catch(e => { box.replaceChildren(h("h1", {}, "Storage"), h("p.empty.bad", {}, e.message), h("button", { onclick: () => open(S.info.files) }, "Go to My files")); });
  const add = async fs => { for (const f of fs) { try { await call("upload_done", { tmp: await upload(f), path: P(path, f.name) }); ok(f.name + " was uploaded"); } catch (e) { oops(new Fail(`${f.name}: ${e.message}`)); } } load(); };
  dropzone(box, fs => data?.writable ? add(fs) : oops(new Fail("You can't add files to this folder")));
  const spots = [["My files", S.info.files], ["Backups", H + "/backups"], ["Home folder", H], ["Whole laptop", "/"]];
  function draw() {
    const its = data.items.sort((a, b) => b.dir - a.dir || (sort[0] === "name" ? a.name.localeCompare(b.name, undefined, { numeric: true }) : a[sort[0]] - b[sort[0]]) * sort[1]), hid = box.hid, list = its.filter(i => hid || !i.name.startsWith("."));
    const parts = path.split("/").filter(Boolean), th = (k, t, c = "") => h("th" + c, {}, h("button.flat", { style: "padding:0;min-height:0;font-weight:550", onclick: () => { sort = [k, sort[0] === k ? -sort[1] : k === "name" ? 1 : -1]; draw(); } }, t + (sort[0] === k ? (sort[1] > 0 ? " ↑" : " ↓") : ""))), sel = () => [...chosen].map(n => P(path, n));
    const bar = h("div.row.wrap", { style: "min-height:42px;margin:8px 0" });
    const tools = () => bar.replaceChildren(...items()), items = () => [!chosen.size ? [data.writable && h("button.go", { onclick: act(async () => add(await pick("", true))) }, "Upload"), data.writable && h("button", { onclick: act(async () => { const n = h("input", { required: true }); if (await dialog("New folder", field("Name", n), { confirm: "Create" })) { await call("mkdir", { path, name: n.value.trim() }); load(); } }) }, "New folder"),
        h("label.c", { style: "margin-left:auto" }, h("input", { type: "checkbox", checked: !!hid, onchange: e => { box.hid = e.target.checked; draw(); } }), "Show hidden files")]
      : [h("b", {}, `${chosen.size} selected`), h("button", { onclick: () => sel().forEach((p, i) => setTimeout(download, i * 700, p)) }, "Download"),
        chosen.size === 1 && h("button", { onclick: act(async () => { const [o] = chosen, n = h("input", { value: o, required: true }); if (await dialog("Rename", field("New name", n), { confirm: "Rename" }) && n.value.trim() !== o) { await call("rename", { path: P(path, o), name: n.value.trim() }); load(); } }) }, "Rename"),
        chosen.size === 1 && /\.zip$/i.test([...chosen][0]) && h("button", { onclick: act(() => call("extract", { path: sel()[0] })) }, "Unzip"),
        h("button", { onclick: act(async () => { const to = await folder(path); if (to) { await call("move", { paths: sel(), to }); load(); } }) }, "Move"),
        chosen.size === 1 && data.items.find(i => i.name === [...chosen][0])?.dir && h("button", { onclick: act(async () => ok(`${[...chosen][0]}: ${size(await call("size", { path: sel()[0] }))}`)) }, "Folder size"),
        h("button.danger", { onclick: act(async () => { if (!await sure(chosen.size === 1 ? `Delete ${[...chosen][0]}?` : `Delete ${chosen.size} items?`, "They move to the trash, where you can restore them.", "Delete")) return; try { await call("trash", { paths: sel() }); } finally { load(); } }) }, "Delete")]].flat().filter(Boolean);
    const dots = i => h("button.flat.dots", { "aria-label": "More for " + i.name, onclick: () => { chosen.clear(); chosen.add(i.name); Phone.sheet(i.name, items().slice(1)); } }, glyph("more"));
    tools();
    box.replaceChildren(h("div.head", {}, h("h1", {}, "Storage"), !PHONE && h("a.btn", { href: "#/files/cleanup" }, "Free up space"), h("a.btn", { href: "#/files/trash" }, "Trash")),
      h("div.shortcuts", {}, spots.filter(x => !PHONE || x[0] !== "Home folder").map(([t, p]) => h("button" + (p === path ? PHONE ? ".on" : ".go" : ""), { onclick: () => open(p) }, PHONE && glyph({ "My files": "file", Backups: "clock" }[t] || "laptop"), t)), PHONE && h("a.btn", { href: "#/files/cleanup" }, glyph("clean"), "Free up space"), h("select", { "aria-label": "Server folders", style: "width:auto", onchange: e => e.target.value && open(e.target.value) }, h("option", { value: "" }, "Server folders"),
        (S.status?.servers || []).map(s => h("optgroup", { label: s.name }, [["", "Everything"], ["/" + s.level, "World"], ["/plugins", "Plugins"], [`/${s.level}/datapacks`, "Datapacks"], ["/logs", "Logs"]].map(([d, t]) => h("option", { value: `${H}/${s.name}${d}`, selected: path === `${H}/${s.name}${d}` }, `${s.name}: ${t}`)))))),
      h("div.crumbs", {}, h("button.flat", { onclick: () => open("/") }, "Laptop"), parts.map((p, i) => ["/", h("button.flat", { onclick: () => open("/" + parts.slice(0, i + 1).join("/")) }, p)])), bar,
      list.length ? h("table.files", {}, h("thead", {}, h("tr", {}, h("th", {}, h("input", { type: "checkbox", "aria-label": "Select all", onchange: e => { list.forEach(i => e.target.checked ? chosen.add(i.name) : chosen.delete(i.name)); box.querySelectorAll("tbody input").forEach(c => c.checked = e.target.checked); tools(); } })), th("name", "Name"), th("size", "Size", ".r"), th("time", "Changed", ".hide"))),
        h("tbody", {}, list.map(i => { const go1 = act(async () => { const p = P(path, i.name); if (i.dir) open(p); else if (TEXT.test(i.name)) await edit(p, load); else download(p); });
          return h("tr", {}, h("td", {}, PHONE ? dots(i) : h("input", { type: "checkbox", "aria-label": "Select " + i.name, onchange: e => { e.target.checked ? chosen.add(i.name) : chosen.delete(i.name); tools(); } })), h("td.n" + (i.dir ? ".d" : ""), { tabIndex: 0, title: i.dir ? "Open" : TEXT.test(i.name) ? "Edit" : "Download", onclick: go1, onkeydown: e => e.key === "Enter" && go1(e) }, ICON(i.dir), PHONE ? h("span", {}, i.name, h("span.small.soft.num", {}, `${i.dir ? "" : size(i.size) + ", "}${when(i.time)}`)) : i.name), h("td.r.num.soft", { style: "white-space:nowrap" }, i.dir ? "" : size(i.size)), h("td.soft.num.hide", { style: "white-space:nowrap" }, when(i.time))); })))
        : h("p.empty", {}, path === S.info.files ? `This is your own space on the laptop. ${PHONE ? "Upload" : "Drop"} files here to keep them.` : "This folder is empty."));
  }
  load(); return { done: load };
}
async function folder(at) {
  let cur = at; const list = h("div.list", { style: "max-height:44vh;overflow:auto" }), t = h("b", { style: "word-break:break-all" });
  const show = async p => { try { const d = await call("ls", { path: p }); cur = d.path; t.textContent = cur; list.replaceChildren(...[cur !== "/" && h("button.flat", { type: "button", style: "width:100%;justify-content:flex-start", onclick: () => show(cur.replace(/\/[^/]*$/, "") || "/") }, "Up one folder"), ...d.items.filter(i => i.dir && !i.name.startsWith(".")).sort((a, b) => a.name.localeCompare(b.name)).map(i => h("button.flat", { type: "button", style: "width:100%;justify-content:flex-start", onclick: () => show((cur === "/" ? "" : cur) + "/" + i.name) }, ICON(true), i.name))].filter(Boolean)); } catch (e) { oops(e); } };
  await show(at); return await dialog("Move to", [t, list], { confirm: "Move here" }) ? cur : null;
}
function trash(box) {
  const load = () => call("trash_list").then(l => box.replaceChildren(h("div.head", {}, h("h1", {}, "Trash"), h("a.btn", { href: "#/files" }, "Back to storage"), l.length > 0 && h("button.danger", { onclick: act(async () => { if (await sure("Empty the trash?", `${l.length} items (${size(l.reduce((a, i) => a + i.size, 0))}) are deleted permanently. This can't be undone.`, "Delete permanently")) { await call("trash_empty"); load(); refresh(); } }) }, "Empty trash")),
    l.length ? h("div.list", {}, l.map(i => h("div.item", {}, h("div.grow", {}, h("b", {}, i.name), h("p.small.soft.cut", {}, `${size(i.size)}, deleted ${when(i.time)} from ${i.from.replace(/\/[^/]*$/, "")}`)), h("button", { onclick: act(async () => { await call("trash_restore", { id: i.id }); ok(i.name + " was restored"); load(); refresh(); }) }, "Restore")))) : h("p.empty", {}, "The trash is empty."))).catch(oops); load(); return {};
}
function clean(box) {
  box.append(h("h1", {}, "Free up space"), h("p.empty", {}, "Looking through your server folders"));
  const load = () => call("cleanup").then(l => {
    const on = new Set(l.filter(i => i.safe).map(i => i.path)), b = h("button.go", { onclick: act(async () => { await call("trash", { paths: [...on] }); ok("Moved to trash. Empty the trash to get the space back"); load(); }) }), sum = () => { const n = l.filter(i => on.has(i.path)); b.disabled = !n.length; b.textContent = `Move ${n.length} to trash (${size(n.reduce((a, i) => a + i.size, 0))})`; };
    box.replaceChildren(h("div.head", {}, h("h1", {}, "Free up space"), h("a.btn", { href: "#/files" }, "Back to storage")), ...(l.length ? [h("p.soft", { style: "margin-bottom:12px" }, "Leftovers in your server folders. The ticked ones are not needed. Check the others before you tick them."), h("div.list", {}, l.map(i => h("div.item", {}, h("label.c.grow", { style: "align-items:center" }, h("input", { type: "checkbox", checked: i.safe, style: "margin:0", onchange: e => { e.target.checked ? on.add(i.path) : on.delete(i.path); sum(); } }), h("span", {}, h("b", {}, i.path.replace(S.info.home + "/", "")), h("br"), h("span.small.soft", {}, i.why))), h("span.num.soft", {}, size(i.size))))), h("div", { style: "margin-top:18px" }, b)] : [h("p.empty", {}, "Nothing to clean up.")])); 
    sum();
  }).catch(oops); load(); return {};
}

// ---------------------------------------------------------------- terminal
let T;
function pageTerminal() {
  const m = $("main"), box = h("div", { id: "term" });
  const open = () => {
    T?.ws.close(); T?.term.dispose();
    const term = new Terminal({ fontFamily: 'Cascadia Mono, Consolas, "DejaVu Sans Mono", monospace', fontSize: PHONE ? 12 : 14, cursorBlink: true, scrollback: 8000, theme: { background: "#0e141a", foreground: "#d5dee6", cursor: "#7fb8d8", selectionBackground: "#3a5268" } }), fit = new FitAddon.FitAddon(), el = h("div", { style: "height:100%" });
    term.loadAddon(fit); const w = new WebSocket(`ws://${location.host}/api/terminal`); w.binaryType = "arraybuffer"; T = { term, fit, ws: w, el, dead: false };
    const me = T, enc = new TextEncoder(), sz = () => w.readyState === 1 && w.send(JSON.stringify({ cols: term.cols, rows: term.rows }));
    w.onopen = sz; w.onmessage = e => term.write(new Uint8Array(e.data)); term.onResize(sz); term.onData(d => w.readyState === 1 && w.send(enc.encode(PHONE ? Phone.typed(d) : d)));
    w.onclose = () => { if (me === T) { me.dead = true; term.write("\r\n\x1b[90mSession ended. Press New session.\x1b[0m\r\n"); } };
    term.attachCustomKeyEventHandler(e => { if (e.type !== "keydown" || !e.ctrlKey || e.altKey) return true; const k = e.code;
      if (k === "KeyC" && (e.shiftKey || term.hasSelection())) { navigator.clipboard.writeText(term.getSelection()); term.clearSelection(); e.preventDefault(); return false; }
      if (k === "KeyV") return false; return true; });
    box.replaceChildren(el); term.open(el); fit.fit(); term.focus();
  };
  m.append(h("div.page.full", {}, PHONE ? h("div.head", {}, h("h1", {}, "Terminal"), h("button", { onclick: open }, "New session")) : h("div.row", { style: "padding:10px 18px" }, h("h2.grow", {}, `Terminal on ${S.status?.system.host || S.host}`), h("span.small.soft", {}, "Select and press Ctrl+C to copy, Ctrl+V to paste"), h("button", { onclick: open }, "New session")), box, PHONE && Phone.keys()));
  if (T && !T.dead) { box.append(T.el); T.fit.fit(); T.term.focus(); } else open();
  const ro = new ResizeObserver(() => T?.fit.fit()); ro.observe(box); return { leave: () => ro.disconnect() };
}

// ---------------------------------------------------------------- updates
const U = { version: "", release: null, asked: "", progress: null, looked: 0, error: "" };
function versionLine() {
  const v = $("#version"); if (!v || !U.version) return;
  v.replaceChildren(h("span", {}, "Version " + U.version), U.release ? h("button.flat.small", { onclick: () => offerUpdate() }, "Update to " + U.release.version) : "");
}
async function checkUpdate() {
  U.looked = Date.now();
  const r = await fetch("/api/update").then(x => x.json()).catch(() => null); if (!r) return;
  U.version = r.version; U.error = r.error || "";
  if (!r.error) U.release = r.release || null;
  if (r.from && r.from !== r.version) ok(`Updated to version ${r.version}`);
  versionLine(); askUpdate();
}
/** Show the pop-up once per version, but never on top of something the person is doing. */
function askUpdate() {
  if (!U.release || U.asked === U.release.version) return;
  const a = document.activeElement, busy = $("dialog") || document.hidden || a?.closest("#term") || (/^(INPUT|TEXTAREA)$/.test(a?.tagName) && !a.closest(".gate"));
  const typing = a?.closest(".gate") && $(".gate [name=password]")?.value;
  if (busy || typing || $(".gate button.go:disabled")) return void setTimeout(askUpdate, 3000);
  offerUpdate();
}
/** Release notes are plain "- " lines; everything else is shown as it is. */
const notes = t => { const l = t.split("\n").map(x => x.trim()).filter(Boolean), li = l.filter(x => /^[-*] /.test(x)); return [l.filter(x => !/^[-*] /.test(x)).map(x => h("p", {}, x)), li.length > 0 && h("ul.notes", {}, li.map(x => h("li", {}, x.slice(2))))]; };
function offerUpdate() {
  const r = U.release; if (!r || $("dialog.update")) return; U.asked = r.version;
  const bar = h("i", {}), note = h("div", { role: "status" }), later = h("button", { type: "button", onclick: () => d.close() }, "Later"), now = h("button.go", { type: "button" }, "Update now");
  const d = h("dialog.update", {}, h("form", { method: "dialog" }, h("h2", {}, `Version ${r.version} is available`), h("div.what", {}, notes(r.notes)),
    h("p.small.soft", {}, `You have ${U.version}. The app downloads ${size(r.size)}${PHONE ? ", then Android asks you to confirm" : " and reopens in this window"}.`), note, h("div.row", {}, later, now)));
  let working = false;
  now.onclick = async () => {
    working = now.disabled = later.disabled = true;
    const text = h("p", {}, "Downloading");
    note.replaceChildren(text, h("span.bar", {}, bar)); bar.style.width = "0";
    U.progress = p => { bar.style.width = Math.round(p * 100) + "%"; if (p >= 1) text.textContent = PHONE ? "Checking the file" : "Starting the new version"; };
    try { const x = await post("/api/update"); if (x.file) { text.textContent = "Android is installing it"; await new Promise((res, rej) => { Phone.installed = m => m ? rej(new Fail(m)) : res(); Phone.app("install"); }); return d.close(); } text.textContent = "Opening the new version"; location.replace(x.url + location.hash); }
    catch (e) {
      note.replaceChildren(h("div.note.err", { role: "alert" }, h("p", {}, e.message), e.detail && h("details", {}, h("summary", {}, "Details"), h("code", {}, e.detail)),
        h("p", {}, h("a", { href: r.page, target: "_blank", rel: "noreferrer" }, "Download it from GitHub instead"))));
      working = now.disabled = later.disabled = false; now.textContent = "Try again";
    } finally { U.progress = null; }
  };
  d.addEventListener("cancel", e => { if (working) e.preventDefault(); });
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal(); now.focus();
}
setInterval(checkUpdate, 6 * 3600e3);
// A phone keeps the app open for days and stops its timers. Coming back to it looks again, sooner after a failure.
document.addEventListener("visibilitychange", () => { if (!document.hidden && U.looked && Date.now() - U.looked > (U.error ? 60e3 : 30 * 60e3)) checkUpdate(); });

// ---------------------------------------------------------------- notifications on the PC
function pageNotify() {
  const box = h("div", {}), state = h("p.small.soft", { role: "status" }); let c, busy = false;
  $("main").append(h("div.page", { style: "max-width:720px" }, h("div.head", {}, h("h1", {}, "Notifications")), box));
  const set = async q => { busy = true; try { c = await post("/api/notify", q); } finally { busy = false; } draw(); };
  const line = (t, sub, on, change) => h("label.item", {}, h("div.grow", {}, h("b", {}, t), h("p.small.soft", {}, sub)), h("input", { type: "checkbox", checked: on, onchange: async e => { const i = e.target; i.disabled = true; try { await change(i.checked); } catch (x) { i.checked = !i.checked; oops(x); } finally { i.disabled = false; } } }));
  const say = () => { state.className = "small " + (c.error && c.state !== "ready" ? "warn" : "soft"); state.textContent = { ready: "Connected to the laptop", connecting: "Connecting to the laptop", waiting: `Can't reach the laptop now, trying again by itself. ${c.error}`, stopped: `Stopped: ${c.error} Disconnect here and connect again.` }[c.state] || "Starting"; };
  function draw() {
    if (!box.isConnected) return;
    const main = line("Show notifications on this PC", "Also when Server Panel is closed. A small part of it starts with Windows and stays beside the clock. It keeps your sign-in details on this PC, encrypted.", c.on, on => set({ on }));
    box.replaceChildren(h("section.list", {}, main), ...(c.on ? [h("div", { style: "margin:10px 4px 26px" }, state), ...KINDS.map(([t, l]) => h("section", {}, h("h2", {}, t), h("div.list", {}, l.map(([k, a, b]) => line(a, b, c.kinds[k] !== false, on => set({ kinds: { ...c.kinds, [k]: on } }))))))
      , h("div.row", { style: "margin-top:20px" }, h("button", { onclick: act(async () => { await call("pc_test"); ok("Sent. It should appear in a few seconds"); }) }, "Send a test"), h("p.small.soft.grow", {}, "Nothing appears? Check that Do not disturb is off in Windows."))] : [])); say();
  }
  const look = async () => { if (busy) return; const x = await post("/api/notify/look").catch(() => null); if (!x || busy) return; const same = c && c.on === x.on; c = x; same ? say() : draw(); };
  look(); return { update: look };
}

// ---------------------------------------------------------------- go
(async () => {
  listen();
  const st = await fetch("/api/state").then(r => r.json()).catch(() => ({}));
  S.canNotify = st.canNotify;
  if (st.info) { S.info = st.info; S.host = st.host; frame(); route(); refresh(); if (PHONE) Phone.register().catch(() => { }); } else await login();
  checkUpdate();
})();
