"use strict";

// Settings and Quit. They exist on the computer the program runs on, never on another
// device, and this file does not depend on page.js.
(() => {
  const byId = (id) => document.getElementById(id);
  const WAIT_MS = 500;
  const RESTART_TRIES = 60;
  const SAVE_TRIES = 600;
  let ended = false;

  /** One request; never throws. status 0 means the program cannot be reached. */
  async function ask(path, body) {
    const options = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    try {
      const response = await fetch(path, options);
      return { status: response.status, answer: await response.json().catch(() => ({})) };
    } catch {
      return { status: 0, answer: { error: "The program cannot be reached." } };
    }
  }

  const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
  const size = (megabytes) => (megabytes >= 1000 ? (megabytes / 1024).toFixed(1) + " GB" : megabytes + " MB");

  // ----- ending the program -------------------------------------------------------

  async function quit(anyway = false) {
    const job_id = byId("recording").dataset.job;
    const { status, answer } = await ask("/api/app/quit", { anyway });
    if (status === 200) { showClosed(); return; }
    if (status === 409 && answer.reason === "recording") {
      if (!confirm("A recording is running.\n\nStop and save it, and then close Call Assistant?")) return;
      const stopped = await ask("/api/recorder/stop", { job_id });
      if (stopped.status !== 200) { alert(stopped.answer.error || "The recording could not be stopped."); return; }
      await saved();
      await quit(anyway);
      return;
    }
    if (status === 409 && answer.reason === "working") {
      if (confirm(answer.error + "\n\nClose anyway?")) await quit(true);
      return;
    }
    alert(answer.error || "That did not work.");
  }

  /** Saving a long recording takes a moment; closing is refused until it is done. */
  async function saved() {
    for (let tries = 0; tries < SAVE_TRIES; tries += 1) {
      const { status, answer } = await ask("/api/app");
      if (status !== 200 || answer.busy !== "recording") return;
      await pause(WAIT_MS);
    }
  }

  function showClosed() {
    ended = true;
    const closed = byId("app-closed");
    closed.addEventListener("cancel", (event) => event.preventDefault()); // Esc does not bring it back
    closed.showModal();
    window.close(); // works in the program's own window; a browser tab stays and says so
  }

  // Closing the window while a recording runs: the browser asks first. If the window is
  // closed all the same, the program opens it again, and saves the recording if it cannot.
  window.addEventListener("beforeunload", (event) => {
    if (ended || byId("recording").hidden) return;
    event.preventDefault();
    event.returnValue = "";
  });

  // ----- settings -------------------------------------------------------------------

  let known = null;
  const claudeNote = byId("set-summaries-note").textContent; // the text of the page itself

  function say(text, isError = false) {
    const message = byId("settings-message");
    message.textContent = text;
    message.classList.toggle("error", isError);
  }

  /** The choices of the form, by the names the program knows them by. */
  const fields = {
    transcription: "set-transcription", model: "set-model", language: "set-language",
    device: "set-device", summaries: "set-summaries", inbox: "set-inbox",
  };
  /** What the user changed in the open form and has not saved. Only that is kept when
   *  the file changes meanwhile, and only that is sent: a choice nobody touched must
   *  never go back into the file as if it had been asked for. */
  const touched = new Set();

  function valueOf(name) {  // as it stands in the form, also half typed
    const field = byId(fields[name]);
    return field.type === "checkbox" ? field.checked : field.value;
  }

  /** Show the settings. With keep, what the user changed and has not saved stays. */
  function fill(data, keep = false) {
    if (!keep) touched.clear();
    // What the file has taken out of the user's hands is shown as the file has it.
    if (data.transcription_elsewhere) touched.delete("device");
    if (data.other_summaries) touched.delete("summaries");
    const mine = Object.fromEntries([...touched].filter((name) => name in fields).map((name) => [name, valueOf(name)]));
    known = data;
    const values = { ...data.values, ...mine };
    byId("set-live-state").textContent = "Live draft text during recording is " + (data.live_enabled ? "on." : "off.");
    byId("set-transcription").checked = values.transcription;
    // What is on this computer says nothing when another computer writes the transcripts.
    const where = (model) => (data.transcription_elsewhere ? ""
      : (model.here ? " (on this computer)" : " (" + size(model.megabytes) + " to download)"));
    const models = data.models.map((model) => new Option(model.name + ": " + model.about + where(model), model.name));
    if (!data.models.some((model) => model.name === values.model)) {
      models.push(new Option(values.model + " (from the settings file)", values.model));
    }
    byId("set-model").replaceChildren(...models);
    byId("set-model").value = values.model;
    const language = byId("set-language");
    if (![...language.options].some((option) => option.value === values.language)) {
      language.add(new Option(values.language, values.language));
    }
    language.value = values.language;
    byId("set-device").value = values.device;
    byId("set-summaries").checked = values.summaries;
    notes(data);
    byId("set-inbox").value = values.inbox;
    byId("settings-rest").replaceChildren(...data.only_in_file.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }));
    byId("settings-file").textContent = "The file: " + data.file;
    byId("set-icons").hidden = !data.shortcuts;
    if (data.shortcuts) {  // each of the two by itself
      if (!touched.has("set-icon-desktop")) byId("set-icon-desktop").checked = data.shortcuts.desktop;
      if (!touched.has("set-icon-start")) byId("set-icon-start").checked = data.shortcuts.start_menu;
    }
    noteModel();
  }

  /** What the settings file says about where things go. It can change in an editor
   *  while this window is open, so this is set anew each time, never only once. */
  function notes(data) {
    byId("set-transcription-where").textContent = data.transcription_elsewhere
      ? "Transcripts are written on your other computer, as the settings file says under [homeserver]: the sound of a recording is sent there. It uses the model and the language chosen here, and its processor."
      : "On this computer. The sound of a recording does not leave it.";
    byId("set-device").disabled = Boolean(data.transcription_elsewhere);
    byId("set-summaries").disabled = Boolean(data.other_summaries);
    byId("set-summaries-note").textContent = data.other_summaries
      ? data.other_summaries + " writes the summaries. That is set in the settings file."
      : claudeNote;
  }

  /** Coming back from the editor: show the file as it is now. Only what the user
   *  changed here and has not saved stays as it is. */
  async function refreshNotes() {
    if (!known || !byId("settings").open) return;
    const { status, answer } = await ask("/api/app/settings");
    if (status === 200 && byId("settings").open) fill(answer, true);
  }

  function noteModel() {
    const chosen = known && known.models.find((model) => model.name === byId("set-model").value);
    byId("set-model-note").textContent = chosen && !chosen.here && !known.transcription_elsewhere
      ? "This model is not on this computer yet. It is downloaded from huggingface.co (" + size(chosen.megabytes)
        + ") the first time a recording is transcribed."
      : "";
  }

  async function openSettings() {
    say("");
    const { status, answer } = await ask("/api/app/settings");
    if (status !== 200) { alert(answer.error || "The settings cannot be shown right now."); return; }
    if (document.body.matches(".package-on, .package-unknown")) return;
    fill(answer);
    byId("settings").showModal();
  }

  /** What is sent: the choices the user changed, never one that is switched off. */
  function chosenValues() {
    return Object.fromEntries([...touched]
      .filter((name) => name in fields && !byId(fields[name]).disabled)
      .map((name) => [name, typeof valueOf(name) === "string" ? valueOf(name).trim() : valueOf(name)]));
  }

  /** The two icons are made and removed at once; they need no new start. */
  async function saveIcons() {
    if (!known || !known.shortcuts) return true;
    const wanted = { desktop: byId("set-icon-desktop").checked, start_menu: byId("set-icon-start").checked };
    if (wanted.desktop === known.shortcuts.desktop && wanted.start_menu === known.shortcuts.start_menu) return true;
    const { status, answer } = await ask("/api/app/shortcuts", wanted);
    if (status !== 200) {
      say(answer.error || "The icons could not be changed.", true);
      const now = await ask("/api/app/settings"); // one of the two may have been changed
      if (now.status === 200 && now.answer.shortcuts) {
        known.shortcuts = now.answer.shortcuts;
        touched.delete("set-icon-desktop");
        touched.delete("set-icon-start");
        byId("set-icon-desktop").checked = known.shortcuts.desktop;
        byId("set-icon-start").checked = known.shortcuts.start_menu;
      }
      return false;
    }
    known.shortcuts = answer.shortcuts;
    return true;
  }

  async function save(anyway = false) {
    say("");
    const button = byId("settings-save");
    button.disabled = true;
    try {
      if (!await saveIcons()) return;
      const before = (await ask("/api/app")).answer.started;
      const { status, answer } = await ask("/api/app/settings", { values: chosenValues(), anyway });
      if (status === 409 && answer.reason === "working") {
        if (confirm(answer.error + "\n\nSave anyway?")) { button.disabled = false; await save(true); }
        return;
      }
      if (status !== 200) { say(answer.error || "That did not work.", true); return; }
      if (answer.restart === "now") {
        say("Saved. One moment, the program starts again with the new settings.");
        if (await backAgain(before)) {
          location.reload(); // the page connects to the program that runs now
        } else {
          say("Saved, but the program did not come back. Close this window and start Call Assistant again.", true);
        }
        return;
      } else if (answer.restart === "by hand") {
        say("Saved. Stop the program and start it again to use the new settings.");
        return;
      }
      byId("settings").close();
    } finally {
      button.disabled = false;
    }
  }

  /** Waits for the program that starts with the new settings, not the one that ends. */
  async function backAgain(before) {
    await pause(2 * WAIT_MS); // it is still there for a moment, to answer
    for (let tries = 0; tries < RESTART_TRIES; tries += 1) {
      const { status, answer } = await ask("/api/app");
      // Only this program, started anew: something else on the port has no such id.
      if (status === 200 && before && answer.started && answer.started !== before) return true;
      await pause(WAIT_MS);
    }
    return false;
  }

  async function openFile() {
    const { status, answer } = await ask("/api/app/settings/open-file", {});
    if (status !== 200) { say(answer.error || "That did not work.", true); return; }
    if (!answer.opened) say("Open this file in an editor: " + answer.file);
  }

  // ----- start ------------------------------------------------------------------------

  async function start() {
    const { status, answer } = await ask("/api/app");
    if (status !== 200) return; // another device, or a version of the program without this
    byId("app-settings").hidden = false;
    byId("app-quit").hidden = false;
    byId("app-notice").textContent = answer.notice;
    byId("app-notice").hidden = !answer.notice;
    byId("settings-closing").textContent = answer.ends_with_window
      ? "Closing this window ends the program, once nothing is being recorded or written. Quit does the same at once."
      : "The program keeps running when this window is closed. Quit ends it.";
  }

  byId("app-quit").addEventListener("click", () => { quit(); });
  byId("app-settings").addEventListener("click", () => { openSettings(); });
  byId("settings-form").addEventListener("submit", (event) => { event.preventDefault(); save(); });
  byId("settings-cancel").addEventListener("click", () => byId("settings").close());
  byId("settings-open-file").addEventListener("click", () => { openFile(); });
  byId("set-model").addEventListener("change", noteModel);
  for (const [name, id] of Object.entries(fields)) {
    for (const kind of ["input", "change"]) byId(id).addEventListener(kind, () => { touched.add(name); });
  }
  for (const id of ["set-icon-desktop", "set-icon-start"]) {
    byId(id).addEventListener("change", () => { touched.add(id); });
  }
  window.addEventListener("focus", () => { refreshNotes(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshNotes(); });
  start();
})();
