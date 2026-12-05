/* All behavior lives here. HTML supplies structure; CSS supplies every visual rule. */
(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const stems = ["drums", "bass", "vocals", "other"];
  const librarySongType = "application/x-adaptive-mixer-song";
  const moods = ["casual", "workout", "focus", "karaoke"];
  const stages = ["uploading", "separating", "analyzing", "ready", "error", "cancelled"];
  const topics = ["library/list", "library/progress", "context/mode", "player/status", "mix/gains", "device/status", "model/status"];
  const demo = new URLSearchParams(location.search).get("demo") === "1";
  const validId = (id) => typeof id === "string" && /^[A-Za-z0-9_-]+$/.test(id) && id.trim() === id;
  const emptySlot = () => ({ phase: "empty", id: null, title: "", source: null, loadSent: false, stage: "", percent: 0, playing: false, position: 0 });
  const state = {
    connected: false, slot: emptySlot(), library: [], mood: null, generation: 0,
    uploadToken: null, waitingStop: false, stopRequested: false, cancellation: null, progress: new Map(),
    gains: Object.fromEntries(stems.map((stem) => [stem, 0])), editing: new Set(), dirty: false,
    gainTimer: null, lastGainSend: -Infinity, saveRequested: false, pendingGains: null, changedStems: new Set(),
    deviceSeen: null, rssi: null, draggingSong: false, dragCancelled: false,
  };
  let client = null;
  let libraryButtons = [];
  let libraryDrag = null;
  let demoSong = 3;
  let demoPosition = 0;
  let demoRows = 12;
  let demoJob = null;
  let modelTimer = null;
  let stopTimer = null;

  // These helpers change text/classes, never markup or inline styling.
  function error(message) {
    byId("error-message").textContent = message;
    byId("error-notice").classList.toggle("is-hidden", !message);
  }
  function action(message) { byId("action-message").textContent = message; }
  function titleFor(id) { return state.library.find((song) => song.id === id)?.title || id; }
  function canFill() {
    return state.connected && state.slot.phase === "empty" && state.uploadToken === null && !state.cancellation;
  }
  function canUpload() {
    return canFill() && !state.waitingStop;
  }
  function timeText(seconds) {
    const whole = Math.floor(seconds);
    const minutes = Math.floor(whole / 60);
    return `${minutes}:${String(whole % 60).padStart(2, "0")}`;
  }
  function gainText(value) { return `${value > 0 ? "+" : ""}${value.toFixed(1)} dB`; }

  // Native values/disabled flags implement form behavior; their appearance stays in CSS.
  function render() {
    const slot = state.slot;
    byId("radio").dataset.state = slot.phase;
    byId("now-playing").textContent = slot.id ? `${slot.title} · ${slot.id}` : slot.title || "No song loaded";
    byId("position").textContent = timeText(slot.position);
    byId("player-state").textContent = slot.phase === "preparing" ? "Preparing" : slot.playing ? "Playing" : slot.phase === "playing" ? "Finished / stopped" : "Idle";
    byId("job-status").textContent = slot.loadSent ? "Waiting for the player…" : slot.phase === "preparing" ? `${slot.stage || "uploading"} · ${Math.round(slot.percent)}%` : "";
    byId("upload-button").disabled = !canUpload();
    byId("file-input").disabled = !canUpload();
    byId("eject-button").disabled = slot.phase === "empty";
    byId("gain-controls").disabled = !state.connected;
    byId("save-button").disabled = !state.connected || slot.phase !== "playing" || !state.mood || state.mood === "karaoke" || state.saveRequested;
    byId("retrain-button").disabled = !state.connected || modelTimer !== null;
    byId("save-help").textContent = state.mood === "karaoke" ? "Karaoke uses a fixed rule; saving is disabled." : slot.phase === "playing" ? "Save this balance for the current song and mood." : "Load a song to save a mix. The ESP32 chooses the mood.";
    byId("slot-help").textContent = !state.connected ? "Connect to the broker to use the radio."
      : state.cancellation || state.uploadToken !== null && slot.phase === "empty" ? "Waiting for upload cancellation to finish..."
      : slot.phase !== "empty" ? "Eject this song before choosing another."
      : state.waitingStop ? "Choose a prepared song now. Waiting for the player before a new upload."
      : "Ready for one MP3 or one prepared song.";
    byId("library").classList.toggle("is-disabled", !canFill());
    libraryButtons.forEach(({ row, button, id }) => {
      button.disabled = !canFill();
      row.draggable = canFill();
      button.draggable = canFill();
      button.classList.toggle("is-selected", slot.id === id);
    });
  }

  function connected(value, text) {
    state.connected = value;
    byId("connection-text").textContent = text;
    byId("connection-status").classList.toggle("is-connected", value && !demo);
    byId("connection-status").classList.toggle("is-disconnected", !value);
    byId("connection-status").classList.toggle("is-demo", demo);
    if (!value) clearGainWork();
    render();
  }

  // Commands are never intentionally queued while offline; audio never enters MQTT.
  function publish(topic, payload) {
    if (!state.connected) { error("Not connected. The command could not be sent."); return false; }
    if (demo) { demoPublish(topic, payload); return true; }
    try {
      client.publish(topic, typeof payload === "string" ? payload : JSON.stringify(payload), { qos: topic === "mix/gains" ? 0 : 1, retain: false }, (failure) => {
        if (failure) error(`Could not send ${topic}: ${failure.message}`);
      });
      return true;
    } catch (failure) { error(`Could not send ${topic}: ${failure.message}`); return false; }
  }

  function clearLibraryDrag() {
    if (libraryDrag) libraryDrag.classList.remove("is-dragging");
    libraryDrag = null;
    byId("radio").classList.remove("is-drop-target");
  }

  function renderLibrary() {
    // Clone the HTML template so presentation markup remains in index.html.
    const fragment = document.createDocumentFragment();
    libraryButtons = state.library.map((song) => {
      const row = byId("library-row").content.firstElementChild.cloneNode(true);
      const button = row.querySelector("button");
      row.querySelector(".library-title").textContent = song.title;
      row.querySelector(".library-id").textContent = song.id;
      button.addEventListener("click", () => selectSong(song));
      // Dragging the row or its button carries an ID, never an audio file.
      row.addEventListener("dragstart", (event) => {
        if (!canFill()) { event.preventDefault(); return; }
        clearLibraryDrag();
        libraryDrag = row;
        row.classList.add("is-dragging");
        event.dataTransfer.effectAllowed = "copy";
        event.dataTransfer.setData(librarySongType, song.id);
      });
      row.addEventListener("dragend", () => { if (libraryDrag === row) clearLibraryDrag(); });
      fragment.append(row);
      return { row, button, id: song.id };
    });
    byId("library-list").replaceChildren(fragment);
    byId("library-empty").textContent = state.library.length ? "" : "No prepared songs yet. Drop an MP3 into the radio.";
    byId("library-empty").classList.toggle("is-hidden", state.library.length > 0);
    render();
  }

  function finishStopWait() {
    clearTimeout(stopTimer);
    stopTimer = null;
    state.waitingStop = false;
    state.stopRequested = false;
  }
  function waitForStop() {
    finishStopWait();
    state.waitingStop = true;
    state.stopRequested = true;
    stopTimer = setTimeout(() => {
      stopTimer = null;
      state.waitingStop = false;
      // End the upload interlock, but retain the stop intent for reconnects.
      error("The player has not confirmed eject. Check that it is running and connected, then try again.");
      action("Eject confirmation missing.");
      render();
    }, 5000);
  }

  function selectSong(song) {
    if (!canFill()) return;
    error(""); action(""); state.generation += 1;
    state.slot = { ...emptySlot(), phase: "preparing", id: song.id, title: song.title, source: "library", stage: "loading" };
    render(); requestLoad();
  }
  function requestLoad() {
    const slot = state.slot;
    if (!state.connected || slot.phase !== "preparing" || !slot.id || slot.loadSent) return;
    // A new load supersedes the previous stop on this ordered command stream.
    // Do this for prepared selections AND uploads that have finished processing.
    finishStopWait();
    slot.loadSent = true;
    render();
    if (!publish("player/cmd", { cmd: "load", song: slot.id })) slot.loadSent = false;
  }

  // Keep recent progress because a fast job can publish before HTTP's 202 arrives.
  function progress(message) {
    if (!validId(message.id) || !stages.includes(message.stage) || !Number.isFinite(message.percent) || message.percent < 0 || message.percent > 100) throw new Error("invalid library progress");
    state.progress.set(message.id, message);
    if (state.progress.size > 64) state.progress.delete(state.progress.keys().next().value);
    if (state.cancellation?.id === message.id && ["ready", "error", "cancelled"].includes(message.stage)) finishCancellation();
    const slot = state.slot;
    if (slot.phase !== "preparing" || slot.source !== "upload" || slot.id !== message.id) return;
    slot.stage = message.stage; slot.percent = message.percent;
    if (message.stage === "ready") requestLoad();
    else if (message.stage === "error" || message.stage === "cancelled") {
      error(message.error || (message.stage === "cancelled" ? "Preparation was cancelled." : "Preparation failed."));
      state.slot = emptySlot();
    }
    render();
  }

  function finishCancellation() {
    if (state.cancellation) clearTimeout(state.cancellation.timer);
    state.cancellation = null;
    render();
  }
  function waitForCancellation(id) {
    finishCancellation();
    const record = { id, timer: null };
    state.cancellation = record;
    record.timer = setTimeout(() => {
      if (state.cancellation !== record) return;
      finishCancellation();
      error("Cancellation has not been confirmed. The library service may still be busy.");
    }, 15000);
  }

  async function upload(file) {
    if (!canUpload()) return;
    if (!file || !/\.mp3$/i.test(file.name) || file.size === 0) { error("Choose one nonempty MP3 file."); return; }
    if (file.size > 100 * 1024 * 1024) { error("The MP3 exceeds the 100 MB upload limit."); return; }
    error(""); action("");
    const token = ++state.generation;
    state.slot = { ...emptySlot(), phase: "preparing", title: file.name.replace(/\.mp3$/i, ""), source: "upload", stage: "uploading" };
    state.uploadToken = token;
    render();
    try {
      let reply;
      if (demo) reply = { id: `song${String(++demoSong).padStart(2, "0")}` };
      else {
        const response = await fetch(`/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
        const body = await response.json().catch(() => ({}));
        if (response.status !== 202) throw new Error(body.error || `Upload refused (HTTP ${response.status}).`);
        reply = body;
      }
      if (!validId(reply.id)) throw new Error("The upload service returned an invalid song ID.");
      if (token !== state.generation) {
        // Eject may precede HTTP acceptance. Cancel again once its ID is known.
        const latest = state.progress.get(reply.id);
        if (!latest || !["ready", "error", "cancelled"].includes(latest.stage)) {
          waitForCancellation(reply.id);
          publish("library/cancel", "");
        }
        return;
      }
      state.slot.id = reply.id;
      if (demo) startDemoUpload(reply.id, state.slot.title);
      else if (state.progress.has(reply.id)) progress(state.progress.get(reply.id));
      if (state.library.some((song) => song.id === reply.id)) requestLoad();
    } catch (failure) {
      if (token === state.generation) { state.slot = emptySlot(); error(`Upload refused: ${failure.message}`); }
    } finally {
      if (state.uploadToken === token) state.uploadToken = null;
      render();
    }
  }

  function eject() {
    const old = state.slot;
    if (old.phase === "empty") return;
    state.generation += 1; clearGainWork();
    state.slot = emptySlot();
    waitForStop();
    if (old.phase === "preparing" && old.source === "upload" && old.id && !old.loadSent) waitForCancellation(old.id);
    render(); action("Ejected. Waiting for the player to stop.");
    publish("player/cmd", { cmd: "stop" });
    if (old.phase === "preparing") publish("library/cancel", "");
  }

  function playerStatus(message) {
    // Accept the older idle spelling as well as the current song:null contract.
    if (message && message.song === "") message = { ...message, song: null };
    if (!message || typeof message !== "object" || !(message.song === null || validId(message.song)) || typeof message.playing !== "boolean") throw new Error("invalid player status");
    const position = message.position_s ?? 0;
    if (!Number.isFinite(position) || position < 0) throw new Error("invalid player position");
    if (typeof message.error === "string" && message.error) {
      error(`Player: ${message.error}`);
      if (state.slot.phase === "preparing" && state.slot.loadSent && message.song !== state.slot.id) state.slot = emptySlot();
    }
    if (state.stopRequested) {
      if (message.song === null) { finishStopWait(); action("Radio empty."); }
      render(); return; // Late pre-eject heartbeats must not refill the slot.
    }
    if (message.song !== null) {
      if (state.slot.phase === "preparing" && state.slot.id !== message.song) return;
      const title = state.slot.id === message.song ? state.slot.title : titleFor(message.song);
      state.slot = { ...state.slot, phase: "playing", id: message.song, title, playing: message.playing, position, loadSent: false };
    } else if (state.slot.phase === "playing") state.slot = emptySlot();
    render();
  }

  function incomingGains(message) {
    if (!message || stems.some((stem) => typeof message[`${stem}_db`] !== "number" || !Number.isFinite(message[`${stem}_db`]))) throw new Error("expected four finite dB gains");
    stems.forEach((stem) => {
      if (state.editing.has(stem)) return;
      const value = Math.max(-24, Math.min(12, message[`${stem}_db`]));
      state.gains[stem] = value;
      if (state.pendingGains && !state.changedStems.has(stem)) state.pendingGains[stem] = value;
      byId(`${stem}-gain`).value = String(value);
      byId(`${stem}-value`).textContent = gainText(value);
    });
  }
  function clearGainWork() {
    clearTimeout(state.gainTimer); state.gainTimer = null;
    state.dirty = false; state.saveRequested = false;
    state.pendingGains = null; state.changedStems.clear();
  }
  function sendLabel() {
    state.saveRequested = false;
    if (state.mood !== "karaoke" && state.mood && state.slot.phase === "playing" && publish("player/cmd", { cmd: "label" })) action(demo ? "Demo: mix label saved." : "Mix label sent. The bridge validates and saves it.");
    render();
  }
  function flushGains() {
    state.gainTimer = null;
    if (!state.connected) { clearGainWork(); return; }
    if (state.dirty) {
      const pending = state.pendingGains || state.gains;
      const payload = Object.fromEntries(stems.map((stem) => [`${stem}_db`, pending[stem]]));
      state.pendingGains = null; state.changedStems.clear();
      state.dirty = false; state.lastGainSend = performance.now();
      if (!publish("mix/gains", payload)) { state.saveRequested = false; render(); return; }
    }
    // A queued label follows the final gain message on the same MQTT connection.
    if (state.saveRequested) sendLabel();
  }
  function scheduleGains() {
    if (state.gainTimer !== null) return;
    const wait = Math.max(0, 100 - (performance.now() - state.lastGainSend));
    if (wait === 0) flushGains();
    else state.gainTimer = setTimeout(flushGains, Math.ceil(wait));
  }

  function receive(topic, raw) {
    try {
      const text = typeof raw === "string" ? raw : raw.toString();
      if (topic === "context/mode") {
        const mood = text.trim();
        if (!moods.includes(mood)) throw new Error("unknown mood");
        state.mood = mood;
        if (document.body) document.body.dataset.mood = mood;
        if (mood === "karaoke") state.saveRequested = false;
        byId("current-mood").textContent = mood;
        render(); return;
      }
      const message = JSON.parse(text);
      if (topic === "library/list") {
        if (!Array.isArray(message)) throw new Error("library must be a list");
        const seen = new Set();
        state.library = [];
        for (const song of message) {
          if (!song || !validId(song.id) || song.ready !== true || seen.has(song.id)) continue;
          seen.add(song.id);
          state.library.push({ id: song.id, title: typeof song.title === "string" && song.title ? song.title : song.id });
        }
        const current = state.library.find((song) => song.id === state.slot.id);
        if (current) state.slot.title = current.title;
        renderLibrary();
        if (state.slot.phase === "preparing" && state.slot.id && state.library.some((song) => song.id === state.slot.id)) requestLoad();
      } else if (topic === "library/progress") progress(message);
      else if (topic === "player/status") playerStatus(message);
      else if (topic === "mix/gains") incomingGains(message);
      else if (topic === "device/status") {
        if (!message || !Number.isFinite(message.rssi)) throw new Error("invalid RSSI");
        state.deviceSeen = Date.now(); state.rssi = message.rssi; deviceStatus();
      } else if (topic === "model/status") {
        if (!message || typeof message.trained !== "boolean" || !Number.isInteger(message.n_rows) || message.n_rows < 0) throw new Error("invalid model status");
        clearTimeout(modelTimer); modelTimer = null;
        byId("model-summary").textContent = `${message.trained ? "Learned model" : "Presets only"} · ${message.n_rows} rows`;
        action("Model status received."); render();
      }
    } catch (failure) { error(`Ignored ${topic}: ${failure.message}`); }
  }
  function deviceStatus() {
    const online = state.deviceSeen !== null && Date.now() - state.deviceSeen < 15000;
    byId("device-status").textContent = online ? "Online" : "Offline";
    byId("device-rssi").textContent = online ? `${state.rssi} dBm` : "—";
  }

  // Native pointer/keyboard range controls stay accessible without a custom slider widget.
  stems.forEach((stem) => {
    const input = byId(`${stem}-gain`);
    const start = () => { state.editing.add(stem); byId(`${stem}-row`).classList.add("is-adjusting"); };
    const end = () => { state.editing.delete(stem); byId(`${stem}-row`).classList.remove("is-adjusting"); };
    input.addEventListener("pointerdown", start);
    document.addEventListener("pointerup", end);
    document.addEventListener("pointercancel", end);
    input.addEventListener("keydown", (event) => { if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(event.key)) start(); });
    input.addEventListener("keyup", end); input.addEventListener("blur", end);
    input.addEventListener("input", () => {
      if (!state.connected) return;
      const value = Number(input.value);
      if (!Number.isFinite(value)) return;
      state.gains[stem] = Math.max(-24, Math.min(12, value));
      byId(`${stem}-value`).textContent = gainText(state.gains[stem]);
      if (!state.pendingGains) state.pendingGains = { ...state.gains };
      state.pendingGains[stem] = state.gains[stem];
      state.changedStems.add(stem);
      state.dirty = true; scheduleGains();
    });
  });

  byId("dismiss-error").addEventListener("click", () => error(""));
  byId("upload-button").addEventListener("click", () => { if (canUpload()) byId("file-input").click(); });
  byId("file-input").addEventListener("change", (event) => { const file = event.target.files[0]; event.target.value = ""; if (file) upload(file); });
  byId("eject-button").addEventListener("click", eject);
  byId("save-button").addEventListener("click", () => {
    if (byId("save-button").disabled) return;
    state.saveRequested = true; render();
    if (state.dirty || state.gainTimer !== null) scheduleGains(); else sendLabel();
  });
  byId("retrain-button").addEventListener("click", () => {
    if (!state.connected || modelTimer !== null) return;
    byId("model-summary").textContent = "Waiting for model status…";
    modelTimer = setTimeout(() => { modelTimer = null; error("No model status received. Check the bridge connection."); render(); }, 10000);
    render(); publish("model/retrain", "");
  });

  // Drop into the empty radio; dropping the slot outside it is an eject gesture.
  const radio = byId("radio");
  radio.addEventListener("dragover", (event) => {
    event.preventDefault();
    const files = Array.from(event.dataTransfer.types || []).includes("Files") || event.dataTransfer.files.length > 0;
    const accepts = files ? canUpload() : canFill();
    event.dataTransfer.dropEffect = state.draggingSong ? "move" : accepts ? "copy" : "none";
    radio.classList.toggle("is-drop-target", accepts);
  });
  radio.addEventListener("dragleave", (event) => { if (!radio.contains(event.relatedTarget)) radio.classList.remove("is-drop-target"); });
  radio.addEventListener("drop", (event) => {
    event.preventDefault(); event.stopPropagation();
    clearLibraryDrag();
    if (!canFill()) return; // Recheck on drop in case the player filled during a drag.
    const files = event.dataTransfer.files;
    const songId = event.dataTransfer.getData?.(librarySongType) || "";
    if (files.length === 0 && songId) {
      const song = state.library.find((entry) => entry.id === songId);
      if (!song) { error("That prepared song is no longer in the library."); return; }
      selectSong(song); // Same one-slot/load path as a click; no HTTP upload.
      return;
    }
    if (files.length !== 1) { error("Drop exactly one MP3 into the radio."); return; }
    if (!canUpload()) { error("The player is still stopping. Choose a prepared song or wait a few seconds before uploading."); return; }
    upload(files[0]);
  });
  byId("song-slot").addEventListener("dragstart", (event) => {
    if (state.slot.phase === "empty") { event.preventDefault(); return; }
    state.draggingSong = true; state.dragCancelled = false;
    byId("song-slot").classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", state.slot.id || "preparing song");
  });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") state.dragCancelled = true; });
  document.addEventListener("dragover", (event) => { if (state.draggingSong) { event.preventDefault(); event.dataTransfer.dropEffect = "move"; } });
  document.addEventListener("drop", (event) => {
    if (state.draggingSong || libraryDrag || event.dataTransfer?.files.length) event.preventDefault();
    if (state.draggingSong && !radio.contains(event.target)) { state.draggingSong = false; eject(); }
    if (libraryDrag) clearLibraryDrag();
  });
  byId("song-slot").addEventListener("dragend", (event) => {
    byId("song-slot").classList.remove("is-dragging");
    const bounds = radio.getBoundingClientRect();
    const outside = event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom;
    if (state.draggingSong && !state.dragCancelled && outside) eject();
    state.draggingSong = false;
  });

  // Demo uses the same message handlers and no fetch(), WebSocket, or audio APIs.
  function demoMessage(topic, message) { receive(topic, typeof message === "string" ? message : JSON.stringify(message)); }
  function demoPublish(topic, message) {
    if (topic === "player/cmd" && message.cmd === "load") {
      demoPosition = 0;
      demoMessage("player/status", { song: message.song, playing: true, position_s: 0, underruns: 0 });
    } else if (topic === "player/cmd" && message.cmd === "stop") {
      demoMessage("player/status", { song: null, playing: false, position_s: 0, underruns: 0 });
    } else if (topic === "player/cmd" && message.cmd === "label") demoRows += 1;
    else if (topic === "mix/gains") demoMessage(topic, message);
    else if (topic === "model/retrain") setTimeout(() => demoMessage("model/status", { trained: true, n_rows: demoRows }), 400);
    else if (topic === "library/cancel" && demoJob) {
      const job = demoJob; demoJob = null;
      job.timers.forEach(clearTimeout);
      demoMessage("library/progress", { id: job.id, stage: "cancelled", percent: 0 });
    }
  }
  function startDemoUpload(id, title) {
    const job = { id, timers: [] }; demoJob = job;
    [[100, "uploading", 100], [500, "separating", 0], [1200, "separating", 60], [1800, "analyzing", 0], [2400, "ready", 100]].forEach(([delay, stage, percent]) => {
      job.timers.push(setTimeout(() => {
        if (demoJob !== job) return;
        if (stage === "ready") {
          demoJob = null;
          demoMessage("library/list", [...state.library.map((song) => ({ ...song, ready: true })), { id, title, ready: true }]);
        }
        demoMessage("library/progress", { id, stage, percent });
      }, delay));
    });
  }

  byId("demo-notice").classList.toggle("is-hidden", !demo);
  render(); deviceStatus(); setInterval(deviceStatus, 1000);
  if (demo) {
    connected(true, "Demo · no broker");
    demoMessage("library/list", [{ id: "song01", title: "Evening commute", ready: true }, { id: "song02", title: "Small hours", ready: true }, { id: "song03", title: "Momentum", ready: true }]);
    demoMessage("context/mode", "casual");
    demoMessage("device/status", { rssi: -52 });
    demoMessage("model/status", { trained: true, n_rows: demoRows });
    setInterval(() => {
      demoMessage("device/status", { rssi: -52 });
      if (state.slot.phase === "playing") demoMessage("player/status", { song: state.slot.id, playing: true, position_s: ++demoPosition, underruns: 0 });
    }, 1000);
    let moodIndex = 0;
    const presets = [[0, 0, 0, 0], [3, 6, 0, -2], [-2, -2, -6, 0], [3, 3, -24, 3]];
    setInterval(() => {
      moodIndex = (moodIndex + 1) % moods.length;
      demoMessage("context/mode", moods[moodIndex]);
      demoMessage("mix/gains", Object.fromEntries(stems.map((stem, index) => [`${stem}_db`, presets[moodIndex][index]])));
    }, 20000);
  } else if (!window.mqtt) {
    connected(false, "MQTT client unavailable"); error("The local vendor/mqtt.min.js could not be loaded.");
  } else {
    try {
      client = window.mqtt.connect(`ws://${location.hostname}:9001`, { reconnectPeriod: 2000, connectTimeout: 8000, clean: true, queueQoSZero: false });
      client.on("connect", () => {
        connected(true, "Connected");
        client.subscribe(topics, { qos: 1 }, (failure) => { if (failure) error(`Subscription failed: ${failure.message}`); });
        if (state.stopRequested) { waitForStop(); publish("player/cmd", { cmd: "stop" }); }
        if (state.cancellation) publish("library/cancel", "");
        if (state.slot.phase === "preparing" && (state.slot.source === "library" || state.progress.get(state.slot.id)?.stage === "ready")) requestLoad();
      });
      client.on("message", receive);
      client.on("reconnect", () => connected(false, "Reconnecting…"));
      client.on("offline", () => connected(false, "Offline"));
      client.on("close", () => connected(false, "Disconnected"));
      client.on("error", (failure) => { connected(false, "Connection error"); error(`MQTT: ${failure.message}`); });
      window.addEventListener("pagehide", () => client.end(true));
    } catch (failure) { connected(false, "Connection error"); error(`MQTT: ${failure.message}`); }
  }
})();
