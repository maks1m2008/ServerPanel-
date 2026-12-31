"use strict";
// The phone layout. Used only inside the Android app, which adds its name to the browser's.
// "App" is the native side (MainActivity.java); it calls back through "Phone".
const PHONE = navigator.userAgent.includes("ServerPanelApp");
document.documentElement.classList.toggle("phone", PHONE);
const GLYPHS = {
  servers: '<rect x="3" y="4" width="18" height="7" rx="1"/><rect x="3" y="13" width="18" height="7" rx="1"/><path d="M7 7.5h.01M7 16.5h.01"/>', files: '<path d="M3 6h7l2 3h9v11H3z"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M7 9l3 3-3 3M13 15h4"/>', laptop: '<rect x="5" y="5" width="14" height="10" rx="1"/><path d="M2 19h20"/>',
  back: '<path d="M15 5l-7 7 7 7"/>', next: '<path d="M9 5l7 7-7 7"/>', plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M5 12h14"/>', more: '<path d="M12 5h.01M12 12h.01M12 19h.01" stroke-width="3"/>',
  map: '<path d="M12 21s-7-6.5-7-12a7 7 0 0114 0c0 5.5-7 12-7 12z"/><circle cx="12" cy="9" r="2.5"/>', chat: '<path d="M4 5h16v11H10l-5 4v-4H4z"/>', world: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
  plug: '<path d="M4 9h4a2.5 2.5 0 115 0h5v5a2.5 2.5 0 100 0v6H4z"/>', pack: '<path d="M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  gear: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', send: '<path d="M4 12h15M13 6l6 6-6 6"/>', refresh: '<path d="M20 12a8 8 0 11-2.5-5.800M20 3v5h-5"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>', trash: '<path d="M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13"/>', clean: '<path d="M4 20h16M7 20l2-9h6l2 9M12 11V3"/>',
};
const glyph = (name, size = 22) => { const s = document.createElement("span"); s.className = "glyph"; s.setAttribute("aria-hidden", "true"); s.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="square">${GLYPHS[name]}</svg>`; return s; };
/** The buttons of a list row: as they are on a PC, behind one button on a phone. */
const more = (title, ...buttons) => { const b = buttons.flat().filter(Boolean); return !PHONE || !b.length ? b : h("button.flat.dots", { type: "button", "aria-label": "More for " + title, onclick: () => Phone.sheet(title, b) }, glyph("more")); };

/** What can be worth a notification, on the phone and on the PC. */
const KINDS = [["Servers", [["paused", "Paused", "Nobody was online for a minute"], ["sleep", "Went to sleep", "Nobody came back, so it shut down"], ["woke", "Woke up", "Someone joined a paused or sleeping server"]]], ["Laptop", [["battery", "Battery low", "At 30%, and again at 15%"], ["charger", "Charger unplugged", "The laptop started running on battery"], ["plugged", "Charger plugged in", "The laptop has power again"]]]];

const Phone = {
  nav: [["servers", "Servers"], ["files", "Storage"], ["terminal", "Terminal"], ["laptop", "Laptop"]],
  /** Native calls that are missing in a browser do nothing. */
  app: (name, ...a) => { try { return window.App?.[name]?.(...a); } catch (e) { console.error(e); } },
  /** White or dark symbols in the status bar: white over a landscape and in the dark theme. */
  bars() { Phone.app("theme", matchMedia("(prefers-color-scheme:dark)").matches); Phone.app("bars", !!$(".gate .sky, .sky.band") || matchMedia("(prefers-color-scheme:dark)").matches); },
  bar: (title, sub, up, ...extra) => [h("a.up", { href: up, "aria-label": "Back" }, glyph("back", 24)), h("div.grow", {}, h("h1.cut", {}, title), h("p.small.soft.cut", {}, sub)), ...extra],
  row: (icon, title, sub, href) => h("a.item.go", { href }, icon && glyph(icon), h("div.grow", {}, h("b", {}, title), sub && h("p.small.soft", {}, sub)), glyph("next", 18)),
  sheet(title, buttons) {
    const d = h("dialog.sheet", {}, h("h2.cut", {}, title), h("div", {}, buttons));
    d.addEventListener("click", e => { if (e.target === d || e.target.closest("button,a")) d.close(); }, true);   // first, so an action can open its own dialog
    d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal();
  },
  /** One step up. False at the top, where Android leaves the app. */
  back() {
    const d = [...document.querySelectorAll("dialog[open]")].pop();
    if (d) { if (d.dispatchEvent(new Event("cancel", { cancelable: true }))) d.close(""); return true; }
    const [p, a, b] = location.hash.slice(2).split("/");
    if (!S.info || !p || p === "servers") return false;
    if (p === "files" && a) { history.back(); return true; }
    location.hash = p === "s" && b && b !== "overview" ? `#/s/${a}` : p === "notifications" ? "#/laptop" : "#/servers";
    return true;
  },
  /** A notification was tapped. Before the sign-in is done the page is only remembered. */
  open(hash) { if (location.hash !== hash) location.hash = hash; },
  /** The app is in front again: the connection may have died while the phone slept. */
  awake() { lookAgain(); if (S.info) post("/api/wake").then(refresh).catch(() => { }); else Phone.retry?.(); },

  saving() { toast("save", "Keep the app open until it is done", { title: "Downloading", stay: true }); },
  saved(error) { toasts.save?.remove(); delete toasts.save; error ? oops(new Fail(error)) : ok("Saved"); },

  // ---- sign-in
  /** What is wrong with Tailscale on this phone, for addresses that need it. */
  tailscale(host) {
    const [a, b] = host.split(".").map(Number), needs = !host || a === 100 && b > 63 && b < 128 || /\.ts\.net$/.test(host), st = needs && Phone.app("tailscale");
    if (!st || st === "on") return null;
    return h("div.note.row", { role: "alert" }, h("p.grow", {}, st === "off" ? "Tailscale is off on this phone, so the laptop can't be reached." : "This phone has no Tailscale app yet. It is needed to reach the laptop."), h("button", { type: "button", onclick: () => Phone.app("openTailscale") }, st === "off" ? "Open" : "Get it"));
  },

  // ---- one server
  hub(box, name, quick, saved, add) {
    const tile = (icon, title, sub, tab) => h("a.tile", { href: link(name, tab) }, glyph(icon, 24), h("b", {}, title), h("span.small.soft", {}, sub)), who = h("span.small.soft", {});
    const players = tile("map", "Players", "", "players"); players.lastChild.replaceWith(who);
    box.append(h("div.tiles", {}, players, tile("chat", "Chat", "Write to all", "chat"), tile("terminal", "Console", "Live log", "console")),
      h("section", {}, h("h2", {}, "Quick commands"), quick, saved, h("button.flat", { style: "margin-left:-10px", onclick: add }, glyph("plus", 18), "Your own")),
      h("section.list", {}, Phone.row("world", "Worlds", "Backups, reset, add a map", link(name, "worlds")), Phone.row("plug", "Plugins", "Find, update, turn off", link(name, "plugins")), Phone.row("pack", "Datapacks", "Find, add, turn off", link(name, "datapacks")),
        Phone.row("clock", "History", "Who played when", link(name, "history")), Phone.row("gear", "Settings", "Game rules, Paper file, delete", link(name, "settings"))));
    return s => { who.textContent = s.online ? `${s.online} online` : "Map, items"; };
  },
  /** Buttons for the times in the Stop dialog, in place of the list. */
  times(select) {
    const short = ["Now", "1 min", "5 min", "10 min", "15 min", "30 min", "1 h", "2 h"], b = [...select.options].map((o, i) => h("button", { type: "button", onclick: () => { select.value = o.value; select.dispatchEvent(new Event("change")); show(); } }, short[i]));
    const show = () => b.forEach((x, i) => x.setAttribute("aria-pressed", String(select.selectedIndex === i))); show();
    return h("div", { role: "group", "aria-label": "When" }, h("h2", { style: "margin-bottom:10px" }, "When"), h("div.quick.times", {}, b));
  },
  /** Bigger and smaller buttons on the map. */
  zoom(select) {
    const step = n => { const i = select.selectedIndex + n; if (i >= 0 && i < select.options.length) { select.selectedIndex = i; select.dispatchEvent(new Event("change")); } };
    return h("div.zoom", {}, h("button", { "aria-label": "Zoom in", onclick: () => step(-1) }, glyph("plus")), h("button", { "aria-label": "Zoom out", onclick: () => step(1) }, glyph("minus")));
  },

  // ---- terminal
  keys() {
    const enc = new TextEncoder(), type = t => { if (T?.ws.readyState === 1) T.ws.send(enc.encode(t)); }, key = (t, fn, label) => h("button", { type: "button", "aria-label": label || t, onpointerdown: e => e.preventDefault(), onclick: fn }, t);
    const arrow = (t, c, l) => key(t, () => type("\x1b" + (T?.term.modes.applicationCursorKeysMode ? "O" : "[") + c), l);
    const ctrl = key("Ctrl", () => Phone.ctrl = !Phone.ctrl); ctrl.setAttribute("aria-pressed", "false"); let on = false;
    Object.defineProperty(Phone, "ctrl", { configurable: true, get: () => on, set: v => { on = v; ctrl.setAttribute("aria-pressed", String(v)); } });
    return h("div.keys", {}, key("Esc", () => type("\x1b")), key("Tab", () => type("\t")), ctrl, arrow("←", "D", "Left"), arrow("↑", "A", "Up"), arrow("↓", "B", "Down"), arrow("→", "C", "Right"), key("Paste", () => { const t = Phone.app("paste"); if (t) T?.term.paste(t); }));
  },
  /** What the terminal sends for typed text while Ctrl is on. */
  typed(t) { if (!Phone.ctrl || t.length !== 1) return t; Phone.ctrl = false; return /[a-z@[\\\]^_ ]/i.test(t) ? String.fromCharCode(t.toUpperCase().charCodeAt(0) & 31) : t; },

  // ---- laptop
  laptop() {
    const box = h("div.page", {}); $("main").append(box); let last = "";
    const heat = (v, warm, hot) => v >= hot ? ".hot" : v >= warm ? ".warm" : ".fine", gb = n => (n / 1e9).toFixed(n < 1e10 ? 1 : 0);
    const meter = (t, v, c, note) => h("div.meter", {}, h("b", {}, t, " ", h("span.small.soft", {}, note)), h("b.num.load" + c, {}, Math.round(v * 100) + "%"), h("span.bar" + c, {}, h("i", { style: `width:${Math.round(v * 100)}%` })));
    const line = (t, v) => h("div.item", {}, h("b.grow", {}, t), v);
    return { update() {
      const y = S.status?.system; if (!y) return void box.replaceChildren(h("h1", {}, "Laptop"), h("p.empty", {}, "Loading"));
      const key = JSON.stringify([y, U.release?.version, U.version]); if (key === last) return; last = key;
      const b = y.battery, low = b && (b.state === "charging" || b.level > 30 ? ".fine" : b.level > 15 ? ".warm" : ".hot"), [first, ...rest] = b ? batterySays(b).split(", using ") : [];
      box.replaceChildren(h("div.head", {}, h("h1", {}, "Laptop"), h("span.soft.cut", {}, y.host)),
        ...[b && h("section.battery", {}, h("p", {}, h("b.num.load" + low, {}, b.level + "%"), " Battery"), h("h2", {}, first), rest.length > 0 && h("p.soft", {}, "Using " + rest[0])),
          h("section.meters", {}, y.cpu != null && meter("CPU", y.cpu, heat(y.cpu, .6, .85), ""), meter("RAM", y.mem, heat(y.mem, .75, .9), `${gb(y.mem * y.memTotal)} of ${gb(y.memTotal)} GB`), meter("Disk", y.disk, heat(y.disk, .75, .9), `${size(y.diskFree)} free`)),
          h("section.list", {}, y.temp && line("Temperature", h("b.load" + heat(y.temp, 70, 85), {}, `${Math.round(y.temp)} °C`)), line("On for", h("span", {}, dur(y.uptime))), Phone.row(null, "Notifications", "", "#/notifications"),
            line("App version", U.release ? h("button.go", { onclick: () => offerUpdate() }, "Update to " + U.release.version) : h("span.row", {}, h("span.small.soft", { id: "looked" }, U.error && "Check failed"), U.version || "Not released", U.version && h("button.small", { onclick: act(async () => { await checkUpdate(); const l = $("#looked"); if (l) l.textContent = U.error && "Check failed"; if (U.error) throw new Fail("Can't reach GitHub to look for updates. Check that the phone has internet, also with Tailscale on."); if (!U.release) ok("This is the newest version"); }) }, "Check")))),
          h("button.wide", { onclick: act(async () => { await post("/api/disconnect"); S.info = null; login(null, true); }) }, "Disconnect")].filter(Boolean));
    } };
  },

  // ---- notifications
  /** Tell the laptop where to reach this phone. Runs after every sign-in, because Google can change the address. */
  async register(ask) {
    if (!window.App) return;
    const c = await call("push_get"); if (!c.ready) return;
    const r = await new Promise(res => { Phone.registered = t => res(JSON.parse(t)); Phone.app("push", JSON.stringify(c.app), c.key, !!ask); });
    if (r.error) throw new Fail(r.error, r.code);
    await call("push_device", { token: r.token, name: r.name, old: r.old }); Phone.app("pushDone", r.token);
  },
  notifications() {
    const m = $("main"), box = h("div.page", {}); m.append(h("header.bar", {}, Phone.bar("Notifications", "They arrive with the app closed too", "#/laptop")), box);
    const setup = act(async () => {
      const f = await pick("", true); if (!f.length) return;
      const paths = []; for (const x of f.slice(0, 4)) paths.push(await upload(x));
      await call("push_setup", { paths }); ok("Notifications are set up"); await draw(); await Phone.register(true); note();
    });
    const steps = again => [h("ol.steps", {}, h("li", {}, "Open ", h("a", { href: "https://console.firebase.google.com/", target: "_blank", rel: "noreferrer" }, "console.firebase.google.com"), " and create a project. It is free, and Analytics can stay off."),
      h("li", {}, "In the project, add an Android app with the package name ", h("code", {}, "app.serverpanel"), " and download ", h("code", {}, "google-services.json"), "."),
      h("li", {}, "In Project settings, open Service accounts and choose Generate new private key. That downloads the second file."), h("li", {}, "Choose both files here.")), h("button.go.wide", { onclick: setup }, again ? "Choose new files" : "Choose the two files"),
      h("p.small.soft", { style: "margin-top:14px" }, "The files are stored only on your laptop. Google delivers the notifications but can't read them: they are encrypted between the laptop and this phone.")];
    const state = h("div", {});
    const note = e => state.replaceChildren(e ? h("div.note.row", { role: "alert" }, h("p.grow", {}, e.message), h("button", { onclick: () => e.code === "denied" ? Phone.app("notificationSettings") : Phone.register(true).then(() => note(), note) }, e.code === "denied" ? "Open settings" : "Try again")) : "");
    async function draw() {
      const c = await call("push_get");
      if (!c.ready) return void box.replaceChildren(h("p", { style: "margin-bottom:14px" }, "The laptop can tell this phone when a server pauses or wakes up, and when its battery is low. This needs a free Firebase project of your own. You set it up once."), ...steps());
      box.replaceChildren(state, ...KINDS.map(([t, l]) => h("section", {}, h("h2", {}, t), h("div.list", {}, l.map(([k, a, b]) => h("label.item", {}, h("div.grow", {}, h("b", {}, a), h("p.small.soft", {}, b)), h("input", { type: "checkbox", checked: c.kinds[k], onchange: async e => { c.kinds[k] = e.target.checked; try { await call("push_kinds", { kinds: c.kinds }); } catch (x) { e.target.checked = c.kinds[k] = !c.kinds[k]; oops(x); } } })))))),
        h("p.soft", { style: "margin:18px 0" }, "The laptop sends these. If it loses power or internet, it can't send any. If none arrive while Tailscale is on, open App split tunneling in the Tailscale app and tick Google Play services and Google Services Framework."), h("button.wide", { onclick: act(async () => { try { await Phone.register(true); note(); } catch (e) { note(e); throw e; } await call("push_test"); ok("Sent. It should arrive in a few seconds"); }) }, "Send a test"),
        h("details", { style: "margin-top:22px" }, h("summary", {}, "Change the Firebase project"), h("p.small.soft", { style: "margin:8px 0" }, "Project: " + c.project), ...steps(true), h("button.danger.wide", { style: "margin-top:14px", onclick: act(async () => { if (!await sure("Turn off notifications?", "The laptop forgets the two files and this phone.", "Turn off")) return; await call("push_off"); draw(); }) }, "Turn off notifications")));
    }
    draw().then(() => Phone.register(true)).then(() => note()).catch(e => state.isConnected ? note(e) : oops(e));
    return {};
  },
};
if (PHONE) matchMedia("(prefers-color-scheme:dark)").addEventListener("change", () => Phone.bars());
