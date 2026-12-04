/* Run with node --test web/app.test.cjs. No browser packages or network are needed. */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
const source = fs.readFileSync(path.join(__dirname, "app.js"), "utf8");

// A small DOM stand-in tests behavior; an actual browser is used separately for layout.
class Element {
  constructor(id = "") {
    this.id = id; this.textContent = ""; this.value = "0"; this.disabled = false;
    this.dataset = {}; this.children = []; this.events = new Map(); this.parent = null;
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      contains: (name) => classes.has(name),
      toggle: (name, force) => { const on = force ?? !classes.has(name); if (on) classes.add(name); else classes.delete(name); return on; },
    };
  }
  addEventListener(type, handler) { if (!this.events.has(type)) this.events.set(type, []); this.events.get(type).push(handler); }
  fire(type, properties = {}) {
    const event = { target: this, preventDefault() {}, stopPropagation() {}, ...properties };
    for (const handler of this.events.get(type) || []) handler(event);
  }
  click() { if (!this.disabled) this.fire("click"); }
  append(node) { node.parent = this; this.children.push(node); }
  replaceChildren(fragment) { this.children = fragment.children; this.children.forEach((node) => { node.parent = this; }); }
  contains(node) { for (let item = node; item; item = item.parent) if (item === this) return true; return false; }
  getBoundingClientRect() { return { left: 100, right: 700, top: 100, bottom: 700 }; }
  cloneNode() {
    const row = new Element();
    const parts = { button: new Element(), ".library-title": new Element(), ".library-id": new Element() };
    row.querySelector = (selector) => parts[selector];
    Object.values(parts).forEach((item) => row.append(item));
    return row;
  }
}

function clock() {
  let now = 0, next = 1;
  const jobs = new Map(), cancelled = new Set();
  function add(callback, delay = 0, interval = false) { const id = next++; jobs.set(id, { callback, delay, interval, due: now + delay }); return id; }
  function clear(id) { jobs.delete(id); cancelled.add(id); }
  return {
    now: () => now, timeout: (fn, ms) => add(fn, ms), interval: (fn, ms) => add(fn, ms, true), clear,
    tick(ms) {
      const target = now + ms;
      while (true) {
        const nextJob = [...jobs.entries()].filter(([, job]) => job.due <= target).sort((a, b) => a[1].due - b[1].due || a[0] - b[0])[0];
        if (!nextJob) break;
        const [id, job] = nextJob; now = job.due; jobs.delete(id); job.callback();
        if (job.interval && !cancelled.has(id)) jobs.set(id, { ...job, due: now + job.delay });
      }
      now = target;
    },
  };
}

function app({ demo = false, fetchImpl } = {}) {
  const time = clock();
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map((match) => [match[1], new Element(match[1])]));
  const document = new Element("document");
  document.getElementById = (id) => { assert.ok(elements.has(id), `Missing HTML ID ${id}`); return elements.get(id); };
  document.createDocumentFragment = () => new Element();
  elements.get("library-row").content = { firstElementChild: new Element() };
  elements.get("radio").dataset.state = "empty";
  elements.get("radio").append(elements.get("song-slot"));
  const handlers = new Map(), sent = [], connections = [], fetches = [];
  const client = {
    on: (name, fn) => { handlers.set(name, fn); return client; },
    subscribe: (topics, options, callback) => { client.topics = [...topics]; callback(null); },
    publish: (topic, payload, options, callback) => { sent.push({ topic, payload: payload === "" ? "" : JSON.parse(payload), options: { ...options }, time: time.now() }); callback(null); },
    end: () => {},
  };
  const window = { mqtt: { connect: (url, options) => { connections.push({ url, options }); return client; } }, addEventListener() {} };
  const context = {
    window, document, location: { search: demo ? "?demo=1" : "", hostname: "mixer.local" },
    URLSearchParams, console, Date: { now: time.now }, performance: { now: time.now },
    setTimeout: time.timeout, clearTimeout: time.clear, setInterval: time.interval, clearInterval: time.clear,
    fetch: (...args) => { fetches.push(args); return fetchImpl ? fetchImpl(...args) : Promise.reject(new Error("Unexpected fetch")); },
  };
  vm.runInNewContext(source, context, { filename: "app.js" });
  return {
    el: (id) => elements.get(id), document, time, sent, connections, fetches, client,
    emit: (name, ...args) => handlers.get(name)?.(...args),
    message: (topic, value) => handlers.get("message")?.(topic, typeof value === "string" ? value : JSON.stringify(value)),
    connect() { handlers.get("connect")(); },
    buttons: () => elements.get("library-list").children.map((row) => row.querySelector("button")),
    publications: (topic) => sent.filter((item) => item.topic === topic),
  };
}
const prepared = [{ id: "song01", title: "First song", ready: true }, { id: "song02", title: "Second song", ready: true }];
const gains = (bass = 0) => ({ drums_db: 0, bass_db: bass, vocals_db: 0, other_db: 0 });
const player = (song, playing = true, position_s = 0) => ({ song, playing, position_s, underruns: 0 });
const response = (status, body) => ({ status, json: async () => body });
async function settle() { for (let index = 0; index < 10; index++) await Promise.resolve(); }
function drop(ui, file = { name: "My song.mp3", size: 20 }) { ui.el("radio").fire("drop", { dataTransfer: { files: [file] } }); return file; }
function live(options) { const ui = app(options); ui.connect(); ui.message("library/list", prepared); ui.message("context/mode", "casual"); return ui; }
function load(ui) { ui.buttons()[0].click(); ui.message("player/status", player("song01")); }

// Assets and transport boundaries are part of the website contract.
test("HTML uses only local assets; application writes no inline style or HTML strings", () => {
  const assets = [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(assets, ["data:,", "style.css", "vendor/mqtt.min.js", "app.js", "?demo=1", "?"]);
  assert.doesNotMatch(source, /\.style\s*[.=\[]|innerHTML|outerHTML|insertAdjacentHTML|setAttribute\(/);
  assert.match(html, /<main id="radio"[^>]*data-state="empty"/);
  for (const stem of ["drums", "bass", "vocals", "other"]) assert.match(html, new RegExp(`id="${stem}-gain"[^>]*min="-24" max="12" step="0.5"`));
});

test("live mode connects to the hostname WebSocket and restores subscriptions", () => {
  const ui = live();
  assert.equal(ui.connections[0].url, "ws://mixer.local:9001");
  assert.deepEqual(ui.client.topics, ["library/list", "library/progress", "context/mode", "player/status", "mix/gains", "device/status", "model/status"]);
  assert.equal(ui.el("connection-text").textContent, "Connected");
  ui.emit("close"); assert.equal(ui.el("upload-button").disabled, true);
  ui.connect(); assert.equal(ui.el("upload-button").disabled, false);
});

test("demo has fake data, advances position, and never connects or uploads", async () => {
  const ui = app({ demo: true });
  assert.equal(ui.connections.length, 0); assert.equal(ui.buttons().length, 3);
  ui.buttons()[0].click();
  assert.equal(ui.el("radio").dataset.state, "playing");
  ui.time.tick(2000); assert.equal(ui.el("position").textContent, "0:02");
  ui.el("eject-button").click(); drop(ui); await settle();
  assert.equal(ui.el("radio").dataset.state, "preparing");
  ui.time.tick(2500); assert.equal(ui.el("radio").dataset.state, "playing");
  assert.equal(ui.buttons().length, 4);
  assert.equal(ui.fetches.length, 0); assert.equal(ui.connections.length, 0);
});

test("the slot contains one selection and disables all other uploads/list clicks", () => {
  const ui = live(); ui.buttons()[0].click(); ui.buttons()[1].fire("click"); drop(ui);
  assert.equal(ui.el("radio").dataset.state, "preparing");
  assert.equal(ui.publications("player/cmd").length, 1);
  assert.deepEqual(ui.publications("player/cmd")[0].payload, { cmd: "load", song: "song01" });
  assert.ok(ui.buttons().every((button) => button.disabled));
  assert.equal(ui.fetches.length, 0);
});

test("raw MP3 uploads follow only their own ready ID and send one load command", async () => {
  const ui = live({ fetchImpl: async () => response(202, { id: "song06" }) });
  const file = drop(ui); await settle();
  assert.equal(ui.fetches[0][0], "/upload?name=My%20song.mp3");
  assert.equal(ui.fetches[0][1].body, file);
  assert.equal(ui.fetches[0][1].headers["Content-Type"], "application/octet-stream");
  assert.equal(ui.el("radio").dataset.state, "preparing");
  ui.message("library/progress", { id: "other", stage: "ready", percent: 100 });
  assert.equal(ui.publications("player/cmd").length, 0);
  ui.message("library/progress", { id: "song06", stage: "separating", percent: 42 });
  assert.match(ui.el("job-status").textContent, /42%/);
  ui.message("library/progress", { id: "song06", stage: "ready", percent: 100 });
  ui.message("library/progress", { id: "song06", stage: "ready", percent: 100 });
  assert.equal(ui.publications("player/cmd").length, 1);
  assert.deepEqual(ui.publications("player/cmd")[0].payload, { cmd: "load", song: "song06" });
});

test("progress received before HTTP 202 is replayed once the ID is known", async () => {
  let accept;
  const ui = live({ fetchImpl: () => new Promise((resolve) => { accept = resolve; }) });
  drop(ui);
  ui.message("library/progress", { id: "song06", stage: "ready", percent: 100 });
  assert.equal(ui.publications("player/cmd").length, 0);
  accept(response(202, { id: "song06" })); await settle();
  assert.deepEqual(ui.publications("player/cmd")[0].payload, { cmd: "load", song: "song06" });
});

for (const code of [400, 409, 413]) test(`HTTP ${code} is visible and returns the radio to empty`, async () => {
  const ui = live({ fetchImpl: async () => response(code, { error: `refused ${code}` }) });
  drop(ui); await settle();
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.match(ui.el("error-message").textContent, new RegExp(String(code)));
  assert.equal(ui.el("error-notice").classList.contains("is-hidden"), false);
});

test("wrong extensions, empty files, and multiple files are refused locally", () => {
  const ui = live();
  drop(ui, { name: "track.wav", size: 10 }); assert.match(ui.el("error-message").textContent, /MP3/);
  drop(ui, { name: "track.mp3", size: 0 }); assert.match(ui.el("error-message").textContent, /nonempty/);
  ui.el("radio").fire("drop", { dataTransfer: { files: [{}, {}] } });
  assert.match(ui.el("error-message").textContent, /exactly one/);
  assert.equal(ui.fetches.length, 0);
});

test("eject cancels preparation, ignores late ready/status, and waits for stop acknowledgment", async () => {
  const ui = live({ fetchImpl: async () => response(202, { id: "song06" }) });
  drop(ui); await settle(); ui.el("eject-button").click();
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "stop" });
  assert.equal(ui.publications("library/cancel").length, 1);
  ui.message("player/status", player("song06"));
  assert.equal(ui.el("radio").dataset.state, "empty");
  ui.message("library/progress", { id: "song06", stage: "ready", percent: 100 });
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "load").length, 0);
  ui.message("player/status", player(null, false));
  assert.equal(ui.el("upload-button").disabled, false);
});

test("eject before HTTP acceptance cannot load late and cancels after acceptance too", async () => {
  let accept;
  const ui = live({ fetchImpl: () => new Promise((resolve) => { accept = resolve; }) });
  drop(ui); ui.el("eject-button").click(); ui.message("player/status", player(null, false));
  assert.equal(ui.el("upload-button").disabled, true);
  accept(response(202, { id: "song06" })); await settle();
  assert.equal(ui.publications("library/cancel").length, 2);
  ui.message("library/progress", { id: "song06", stage: "cancelled", percent: 0 });
  assert.equal(ui.el("upload-button").disabled, false);
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "load").length, 0);
});

test("drag-out is eject while an inside drop or Escape keeps the song", () => {
  const ui = live(); load(ui);
  const transfer = { effectAllowed: "", setData() {}, files: [] };
  const drag = () => ui.el("song-slot").fire("dragstart", { dataTransfer: transfer });
  drag(); ui.document.fire("drop", { target: ui.el("radio"), dataTransfer: transfer });
  ui.el("song-slot").fire("dragend", { clientX: 200, clientY: 200 });
  assert.equal(ui.el("radio").dataset.state, "playing");
  drag(); ui.document.fire("keydown", { key: "Escape" });
  ui.el("song-slot").fire("dragend", { clientX: 900, clientY: 900 });
  assert.equal(ui.el("radio").dataset.state, "playing");
  drag(); ui.document.fire("drop", { target: new Element(), dataTransfer: transfer });
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "stop" });
});

test("player errors are visible; a null heartbeat does not erase an in-progress load", () => {
  const ui = live(); ui.buttons()[0].click();
  ui.message("player/status", player(null, false));
  assert.equal(ui.el("radio").dataset.state, "preparing");
  ui.message("player/status", { ...player(null, false), error: "missing bass.wav" });
  assert.match(ui.el("error-message").textContent, /missing bass.wav/);
  assert.equal(ui.el("radio").dataset.state, "empty");
  ui.message("player/status", player("song02", true, 65.8));
  assert.match(ui.el("now-playing").textContent, /Second song/);
  assert.equal(ui.el("position").textContent, "1:05");
});

test("mood is read-only and karaoke disables saving", () => {
  const ui = live(); load(ui);
  assert.equal(ui.el("save-button").disabled, false);
  ui.message("context/mode", "karaoke");
  assert.equal(ui.el("current-mood").textContent, "karaoke");
  assert.equal(ui.el("save-button").disabled, true);
  ui.el("save-button").fire("click");
  assert.equal(ui.publications("context/mode").length, 0);
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "label").length, 0);
});

test("incoming gains update unheld sliders, clamp values, and reject partial messages", () => {
  const ui = live();
  ui.el("bass-gain").fire("pointerdown");
  ui.message("mix/gains", { drums_db: 99, bass_db: 6, vocals_db: -99, other_db: 1 });
  assert.equal(ui.el("bass-gain").value, "0");
  assert.equal(ui.el("drums-gain").value, "12");
  assert.equal(ui.el("vocals-gain").value, "-24");
  ui.document.fire("pointerup"); ui.message("mix/gains", gains(6));
  assert.equal(ui.el("bass-gain").value, "6");
  ui.message("mix/gains", { bass_db: 12 });
  assert.equal(ui.el("bass-gain").value, "6");
});

test("gain publications stay at least 100ms apart and include the final adjustment", () => {
  const ui = live(); const input = ui.el("bass-gain"); input.fire("pointerdown");
  for (let index = 0; index < 30; index++) { input.value = String(index / 2); input.fire("input"); ui.time.tick(10); }
  ui.document.fire("pointerup"); ui.time.tick(100);
  const sent = ui.publications("mix/gains");
  for (let index = 1; index < sent.length; index++) assert.ok(sent[index].time - sent[index - 1].time >= 100);
  assert.equal(sent.at(-1).payload.bass_db, 12);
});

test("an older broker echo cannot erase the final unsent gain or label it too early", () => {
  const ui = live(); load(ui); const input = ui.el("bass-gain");
  input.fire("pointerdown"); input.value = "1"; input.fire("input");
  ui.time.tick(10); input.value = "6"; input.fire("input"); ui.document.fire("pointerup");
  ui.message("mix/gains", gains(1));
  ui.el("save-button").click();
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "label").length, 0);
  ui.time.tick(90);
  assert.equal(ui.sent.at(-2).topic, "mix/gains");
  assert.equal(ui.sent.at(-2).payload.bass_db, 6);
  assert.deepEqual(ui.sent.at(-1).payload, { cmd: "label" });
});

test("ESP32 status expires at 15 seconds and a new heartbeat restores RSSI", () => {
  const ui = live(); ui.message("device/status", { rssi: -61 });
  ui.time.tick(14999); assert.equal(ui.el("device-status").textContent, "Online");
  ui.time.tick(1); assert.equal(ui.el("device-status").textContent, "Offline");
  ui.message("device/status", { rssi: -53 });
  assert.equal(ui.el("device-rssi").textContent, "-53 dBm");
});

test("retrain publishes once and renders model status; errors remain text", () => {
  const ui = live(); ui.el("retrain-button").click();
  assert.equal(ui.publications("model/retrain").length, 1);
  ui.message("model/status", { trained: true, n_rows: 14 });
  assert.match(ui.el("model-summary").textContent, /14 rows/);
  assert.equal(ui.el("retrain-button").disabled, false);
  ui.message("library/list", [{ id: "song01", title: "<img src=x>", ready: true }]);
  assert.equal(ui.el("library-list").children[0].querySelector(".library-title").textContent, "<img src=x>");
});

test("library filters unready, duplicate, path, and newline IDs without generating markup", () => {
  const ui = live();
  ui.message("library/list", [...prepared, prepared[0], { id: "notready", ready: false }, { id: "../outside", ready: true }, { id: "song03\n", ready: true }]);
  assert.equal(ui.buttons().length, 2);
});

test("demo preparation can be ejected without its old timers restarting the song", async () => {
  const ui = app({ demo: true }); drop(ui); await settle();
  ui.time.tick(600); ui.el("eject-button").click(); ui.time.tick(3000);
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.equal(ui.el("upload-button").disabled, false);
  assert.equal(ui.connections.length, 0); assert.equal(ui.fetches.length, 0);
});


// Native DataTransfer keeps computer files separate from the private library-ID payload.
function songTransfer(files = []) {
  const values = new Map();
  return { files, effectAllowed: "none", dropEffect: "none",
    setData: (type, value) => values.set(type, value), getData: (type) => values.get(type) || "" };
}

test("dragging a library row into the empty radio loads its ID without uploading", () => {
  const ui = live(); const row = ui.el("library-list").children[1];
  const transfer = songTransfer();
  assert.equal(row.draggable, true); assert.equal(ui.buttons()[1].draggable, true);
  row.fire("dragstart", { dataTransfer: transfer });
  assert.equal(row.classList.contains("is-dragging"), true);
  assert.equal(transfer.effectAllowed, "copy");
  assert.equal(transfer.getData("application/x-adaptive-mixer-song"), "song02");
  ui.el("radio").fire("dragover", { dataTransfer: transfer });
  assert.equal(transfer.dropEffect, "copy");
  assert.equal(ui.el("radio").classList.contains("is-drop-target"), true);
  ui.el("radio").fire("drop", { dataTransfer: transfer });
  assert.deepEqual(ui.publications("player/cmd")[0].payload, { cmd: "load", song: "song02" });
  assert.equal(ui.publications("player/cmd").length, 1);
  assert.equal(ui.fetches.length, 0);
  assert.equal(ui.el("radio").dataset.state, "preparing");
  assert.equal(row.classList.contains("is-dragging"), false);
  assert.equal(ui.el("radio").classList.contains("is-drop-target"), false);
});

test("demo library dragging loads directly without a broker or upload", () => {
  const ui = app({ demo: true }); const transfer = songTransfer();
  ui.el("library-list").children[0].fire("dragstart", { dataTransfer: transfer });
  ui.el("radio").fire("drop", { dataTransfer: transfer });
  assert.equal(ui.el("radio").dataset.state, "playing");
  assert.match(ui.el("now-playing").textContent, /song01/);
  assert.equal(ui.connections.length, 0); assert.equal(ui.fetches.length, 0);
});

test("canceling a library drag clears source/over classes without loading or ejecting", () => {
  const ui = live(); const row = ui.el("library-list").children[0];
  const transfer = songTransfer();
  row.fire("dragstart", { dataTransfer: transfer });
  ui.el("radio").fire("dragover", { dataTransfer: transfer });
  ui.el("radio").fire("dragleave", { relatedTarget: new Element() });
  assert.equal(ui.el("radio").classList.contains("is-drop-target"), false);
  row.fire("dragend");
  assert.equal(row.classList.contains("is-dragging"), false);
  row.fire("dragstart", { dataTransfer: transfer });
  ui.document.fire("drop", { target: new Element(), dataTransfer: transfer });
  assert.equal(row.classList.contains("is-dragging"), false);
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.equal(ui.publications("player/cmd").length, 0);
});

for (const phase of ["preparing", "playing"]) test(`library drags and all drops are blocked while ${phase}`, () => {
  const ui = live(); ui.buttons()[0].click();
  if (phase === "playing") ui.message("player/status", player("song01"));
  const row = ui.el("library-list").children[1], transfer = songTransfer();
  let prevented = false;
  row.fire("dragstart", { dataTransfer: transfer, preventDefault() { prevented = true; } });
  assert.equal(prevented, true); assert.equal(row.draggable, false);
  transfer.setData("application/x-adaptive-mixer-song", "song02");
  ui.el("radio").fire("dragover", { dataTransfer: transfer });
  assert.equal(transfer.dropEffect, "none");
  assert.equal(ui.el("radio").classList.contains("is-drop-target"), false);
  ui.el("radio").fire("drop", { dataTransfer: transfer });
  drop(ui);
  assert.equal(ui.publications("player/cmd").length, 1);
  assert.equal(ui.fetches.length, 0);
});

test("the radio rechecks occupancy if a song starts during a library drag", () => {
  const ui = live(); const transfer = songTransfer();
  const row = ui.el("library-list").children[0];
  row.fire("dragstart", { dataTransfer: transfer });
  ui.message("player/status", player("song02"));
  ui.el("radio").fire("drop", { dataTransfer: transfer });
  assert.match(ui.el("now-playing").textContent, /song02/);
  assert.equal(ui.publications("player/cmd").length, 0);
  assert.equal(ui.fetches.length, 0);
  assert.equal(row.classList.contains("is-dragging"), false);
});

test("library drops accept only IDs still present in the validated ready list", () => {
  const ui = live();
  for (const id of ["../outside", "unknown", "song01\n"]) {
    const transfer = songTransfer(); transfer.setData("application/x-adaptive-mixer-song", id);
    ui.el("radio").fire("drop", { dataTransfer: transfer });
  }
  assert.equal(ui.el("radio").dataset.state, "empty");
  assert.equal(ui.publications("player/cmd").length, 0);
  assert.equal(ui.fetches.length, 0);
});

test("a computer file drop retains the raw upload path even if other drag data exists", async () => {
  const ui = live({ fetchImpl: async () => response(202, { id: "song06" }) });
  const file = { name: "From disk.mp3", size: 30 }, transfer = songTransfer([file]);
  transfer.setData("application/x-adaptive-mixer-song", "song01");
  ui.el("radio").fire("drop", { dataTransfer: transfer }); await settle();
  assert.equal(ui.fetches.length, 1);
  assert.equal(ui.fetches[0][1].body, file);
  assert.equal(ui.publications("player/cmd").length, 0);
});


function dragPrepared(ui, index) {
  const transfer = songTransfer();
  ui.el("library-list").children[index].fire("dragstart", { dataTransfer: transfer });
  ui.el("radio").fire("drop", { dataTransfer: transfer });
}
function dragOut(ui) {
  const transfer = songTransfer();
  ui.el("song-slot").fire("dragstart", { dataTransfer: transfer });
  ui.document.fire("drop", { target: new Element(), dataTransfer: transfer });
  ui.el("song-slot").fire("dragend", { clientX: 900, clientY: 900 });
}

test("live prepared-song dragging can repeat after eject without an idle acknowledgment", () => {
  const ui = live();
  for (let cycle = 0; cycle < 5; cycle++) {
    const index = [0, 1, 0, 0, 1][cycle], id = prepared[index].id;
    assert.equal(ui.buttons()[index].draggable, true, `cycle ${cycle + 1} should accept a new drag`);
    dragPrepared(ui, index);
    assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "load", song: id });
    ui.message("player/status", player(id));
    dragOut(ui);
    assert.equal(ui.el("radio").dataset.state, "empty");
    assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "stop" });
    // Intentionally lose song:null, like a delayed/missing live QoS 0 heartbeat.
  }
  assert.equal(ui.publications("player/cmd").length, 10);
  assert.equal(ui.fetches.length, 0);
});

test("a missing eject acknowledgment has bounded waiting instead of locking uploads forever", () => {
  const ui = live(); load(ui); dragOut(ui);
  assert.equal(ui.el("upload-button").disabled, true);
  ui.message("player/status", player("song01"));
  assert.equal(ui.el("radio").dataset.state, "empty");
  ui.time.tick(5000);
  assert.equal(ui.el("upload-button").disabled, false);
  assert.doesNotMatch(ui.el("slot-help").textContent, /Waiting for eject/);
  assert.match(ui.el("error-message").textContent, /not confirmed|not confirm/);
  ui.message("player/status", player("song01"));
  assert.equal(ui.el("radio").dataset.state, "empty");
});

test("legacy empty-string idle status completes eject", () => {
  const ui = live(); load(ui); dragOut(ui);
  ui.message("player/status", player("", false));
  assert.equal(ui.el("upload-button").disabled, false);
  assert.equal(ui.el("error-message").textContent, "");
});

test("a new load cancels the previous stop wait and ignores its delayed idle status", () => {
  const ui = live(); load(ui); dragOut(ui); dragPrepared(ui, 1);
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "load", song: "song02" });
  ui.message("player/status", player(null, false));
  assert.equal(ui.el("radio").dataset.state, "preparing");
  ui.time.tick(5000);
  assert.equal(ui.el("error-message").textContent, "");
  ui.message("player/status", player("song02"));
  assert.equal(ui.el("radio").dataset.state, "playing");
});

test("a genuine upload cancellation still blocks selection until the job settles", async () => {
  const ui = live({ fetchImpl: async () => response(202, { id: "song06" }) });
  drop(ui); await settle(); dragOut(ui);
  assert.equal(ui.buttons()[0].disabled, true);
  dragPrepared(ui, 0);
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "load").length, 0);
  ui.message("library/progress", { id: "song06", stage: "cancelled", percent: 0 });
  assert.equal(ui.buttons()[0].disabled, false);
  dragPrepared(ui, 0);
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "load", song: "song01" });
});

test("reconnecting after selecting the next song never retries the previous eject", () => {
  const ui = live(); load(ui); dragOut(ui); dragPrepared(ui, 1);
  ui.emit("close"); ui.connect(); ui.time.tick(5000);
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "stop").length, 1);
  assert.equal(ui.el("radio").dataset.state, "preparing");
  assert.equal(ui.el("error-message").textContent, "");
});


test("a late reconnect retries an unconfirmed stop after the upload wait expires", () => {
  const ui = live(); load(ui); ui.emit("close"); dragOut(ui);
  ui.time.tick(5000);
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "stop").length, 0);
  ui.connect();
  assert.equal(ui.publications("player/cmd").at(-1).payload.cmd, "stop");
  ui.message("player/status", player(null, false));
  assert.equal(ui.el("upload-button").disabled, false);
  dragPrepared(ui, 1);
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "load", song: "song02" });
  ui.time.tick(5000);
  assert.equal(ui.el("radio").dataset.state, "preparing");
});


test("an upload after an unconfirmed eject also clears the old stop intent when ready", async () => {
  const ui = live({ fetchImpl: async () => response(202, { id: "song06" }) });
  load(ui); dragOut(ui); ui.time.tick(5000);
  drop(ui); await settle();
  ui.message("library/progress", { id: "song06", stage: "ready", percent: 100 });
  assert.deepEqual(ui.publications("player/cmd").at(-1).payload, { cmd: "load", song: "song06" });
  ui.message("player/status", player("song06"));
  assert.equal(ui.el("radio").dataset.state, "playing");
  ui.emit("close"); ui.connect();
  assert.equal(ui.publications("player/cmd").filter((item) => item.payload.cmd === "stop").length, 1);
  assert.equal(ui.el("error-message").textContent, "");
});
