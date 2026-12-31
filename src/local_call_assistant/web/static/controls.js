"use strict";

// Settings and Quit. They exist on the computer the program runs on, never on another
// device, and this file does not depend on page.js.
(() => {
  const byId = (id) => document.getElementById(id);
  const WAIT_MS = 500;
  const RESTART_TRIES = 60;
  const SAVE_TRIES = 600;
  const CLOSING_MS = 4000; // the window itself waits five seconds for this page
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

  // The native window asks before closing the form. Browsers and reloads use beforeunload.
  let closingJob;
  let stopFailed = false; // it is on screen that the recording may still be running
  const closing = byId("page-closing");
  closing.addEventListener("cancel", (event) => { if (!stopFailed) event.preventDefault(); });
  closing.addEventListener("close", () => { stopFailed = false; });
  byId("page-closing-stay").addEventListener("click", () => closing.close());
  window.pageCloseQuestion = () => {
    closingJob = byId("recording").hidden ? "" : byId("recording").dataset.job;
    if (ended) return "";
    if (stopFailed) return "The recording may still be running. Close the window anyway?";
    if (!byId("recording").hidden) return "The recording will be stopped and saved. Close the window?";
    const { changing, pending } = byId("package").dataset;
    return changing || pending ? "The call package is being changed. Close the window?" : "";
  };
  window.pageClosing = () => {
    if (!closingJob || stopFailed) return true;
    const asked = closingJob; // a reload during the wait asks the question again and changes closingJob
    window.pageClosing.done = false;
    byId("page-closing-text").textContent = "Stopping and saving the recording…";
    byId("page-closing-stay").hidden = true;
    closing.showModal();
    Promise.race([ask("/api/recorder/stop", { job_id: asked }), pause(CLOSING_MS)]).then((reply) => {
      // Saving a long recording can outlast the wait. The stop itself has arrived then.
      const { job, state } = byId("recording").dataset;
      if (reply?.status === 200 || (!reply && job === asked && state === "saving")) {
        window.pageClosing.done = true;
        return;
      }
      stopFailed = true;
      byId("page-closing-text").textContent = "No confirmation that the recording stopped. It may still be running, "
        + "so this window stayed open. Keep it open and press Stop, or close it again to leave without stopping.";
      byId("page-closing-stay").hidden = false;
      window.pageClosing.done = "failed";
    });
    return false;
  };
  window.addEventListener("beforeunload", (event) => {
    if (!window.pageCloseQuestion()) return;
    event.preventDefault();
    event.returnValue = "";
  });

  // ----- settings -------------------------------------------------------------------

  let known = null;
  let desktop = false;
  let saving = false; // the file is not read again meanwhile: it could still be the old one
  let asked = 0; // counts the questions for the settings file; a save makes older answers void
  const claudeNote = byId("set-summaries-note").textContent; // the text of the page itself

  function say(text, isError = false) {
    const message = byId("settings-message");
    message.textContent = text;
    message.classList.toggle("error", isError);
  }

  /** The choices of the form, by the names the program knows them by. */
  const fields = {
    mark_speakers: "set-mark_speakers", speakers: "set-speakers", terms: "set-terms",
    transcription: "set-transcription", model: "set-model", language: "set-language",
    remove_names: "set-remove_names", web_remove_names: "set-web_remove_names",
    device: "set-device", live: "set-live", summaries: "set-summaries",
    call_start: "set-call_start", call_end: "set-call_end", live_help: "set-live_help", inbox: "set-inbox",
  };
  /** The only settings the first start chooses (desktop/first_start.py, chosen). */
  const FROM_SETUP = ["transcription", "model"];
  /** What the user changed in the open form and has not saved. Only that is kept when
   *  the file changes meanwhile, and only that is sent: a choice nobody touched must
   *  never go back into the file as if it had been asked for. */
  const touched = new Set();

  function valueOf(name) {  // as it stands in the form, also half typed
    const field = byId(fields[name]);
    return field.type === "checkbox" ? field.checked : field.value;
  }

  const plain = (value) => (typeof value === "string" ? value.trim() : value);

  /** Whether the form says something else than the settings it was filled with. */
  const differs = (name) => plain(valueOf(name)) !== known.values[name];

  const programs = new Map();
  function callEdits() {
    const edits = [];
    for (const [name, { row, tick, start, end }] of programs) {
      if (!row || row.enabled !== tick.checked || row.start !== start.value || row.end !== end.value) {
        edits.push([name, tick.checked ? "on" : "off", start.value, end.value].join("|"));
      }
    }
    return edits;
  }

  function canWatch() {
    const main = byId("set-call_start");
    if (main.disabled) return false;
    const asks = (value, inherited) => value === "same" ? inherited : value === "ask";
    const all = main.value === "ask";
    const group = programs.get("Browsers");
    const browsers = group?.tick.checked && asks(group.start.value, all);
    if (group?.tick.checked && known.programs.hidden_browser_starts?.some(value => asks(value, browsers))) {
      return true;
    }
    for (const [name, { row, tick, start }] of programs) {
      if (!tick.checked || name === "Browsers") continue;
      if (row?.group === "browser") {
        if (group?.tick.checked && asks(start.value, browsers)) return true;
      } else if (asks(start.value, all)) return true;
    }
    return false;
  }

  function startupChanged() {
    return known?.startup != null && known.startup !== byId("set-startup").checked;
  }

  function callRow(row, parent, browsers = [], added = false) {
    const box = document.createElement("div");
    box.className = "call-row";
    const label = document.createElement("label");
    label.className = "check";
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.checked = row.enabled;
    label.append(tick, row.name);
    box.append(label);
    if (row.found) {
      const note = document.createElement("small");
      note.textContent = "Found on this computer";
      box.append(note);
    }
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    details.append(summary);
    const select = (name, title) => {
      const field = document.createElement("select");
      field.setAttribute("aria-label", row.name + " — " + title);
      field.add(new Option("Same as above", "same"));
      for (const option of byId("set-call_" + name).options) {
        field.add(new Option(option.dataset.label || option.text, option.value));
      }
      field.value = row[name];
      const caption = document.createElement("label");
      caption.append(title, field);
      details.append(caption);
      return field;
    };
    const start = select("start", "When a call starts");
    const end = select("end", "When it ends");
    programs.set(row.name, { row: added ? null : row, tick, start, end });
    const describe = () => {
      const own = start.value !== "same" || end.value !== "same";
      summary.textContent = (browsers.length ? "Browsers · " : "") + (own ? "Own choices" : "Same as above");
      summary.setAttribute("aria-label", row.name + " — " + summary.textContent);
    };
    describe();
    for (const control of [tick, start, end]) {
      control.addEventListener("change", () => { describe(); marks(); });
    }
    if (row.name === "Browsers") {
      const note = document.createElement("p");
      note.className = "soft";
      note.textContent = "A browser on the microphone counts as a call. The program can't see which website it is, so a call with an AI assistant in a browser counts too.";
      box.append(note);
      for (const browser of browsers) callRow(browser, details);
    }
    box.append(details);
    parent.append(box);
    return tick;
  }

  function showCalls(data, keep) {
    byId("watch-failed").hidden = !data.watch_failed;
    byId("startup-option").hidden = data.startup == null;
    if (keep && programs.size) return; // keep focus, folds and unsaved choices
    byId("set-startup").checked = Boolean(data.startup);
    programs.clear();
    byId("call-first").replaceChildren();
    byId("call-extra").replaceChildren();
    byId("call-more").open = false;
    if (!data.programs) return;
    const { rows, add } = data.programs;
    const browsers = rows.filter(row => row.group === "browser");
    for (const row of rows) {
      if (row.group !== "browser") callRow(row, byId(row.group === "more" ? "call-extra" : "call-first"),
        row.name === "Browsers" ? browsers : []);
    }
    const picker = byId("call-add");
    picker.replaceChildren(new Option(add.length ? "Choose a program" : "No other programs seen", ""),
      ...add.map(({ file, product }) => new Option(product ? file + " — " + product : file, file)));
    picker.disabled = !add.length;
    picker.onchange = () => {
      const name = picker.value;
      if (!name || programs.has(name)) return;
      const tick = callRow({ name, enabled: true, start: "same", end: "same", found: true },
        byId("call-first"), [], true);
      picker.selectedOptions[0].remove();
      picker.value = "";
      tick.focus();
      marks();
    };
  }
  byId("set-startup").addEventListener("change", marks);

  /** Show the settings. With keep, what the user changed and has not saved stays. */
  function fill(data, keep = false) {
    if (!keep) touched.clear();
    // A choice that was taken back is no choice: the file may say something new by now.
    else for (const name of [...touched]) if (name in fields && !differs(name)) touched.delete(name);
    // What the file has taken out of the user's hands is shown as the file has it.
    if (data.transcription_elsewhere) touched.delete("device");
    if (data.other_summaries) touched.delete("summaries");
    const mine = Object.fromEntries([...touched].filter((name) => name in fields).map((name) => [name, valueOf(name)]));
    known = data;
    const values = { ...data.values, ...mine };
    byId("set-terms").value = values.terms || "";
    byId("set-mark_speakers").checked = values.mark_speakers;
    byId("set-speakers").checked = Boolean(values.speakers);
    byId("set-transcription").checked = values.transcription;
    // What is on this computer says nothing when another computer writes the transcripts.
    const where = (model) => (data.transcription_elsewhere ? ""
      : (model.here ? " (installed)" : " (" + size(model.megabytes) + " to download)"));
    // The model the setup chose is where this person starts, so the list names that one.
    const chosen = data.from_setup || {};
    const usual = (name) => ("model" in chosen ? (chosen.model === name ? " (from the setup)" : "")
      : (data.defaults && data.defaults.model === name ? " (default)" : ""));
    const models = data.models.map((model) => new Option(model.name + where(model) + usual(model.name) + " — " + model.about, model.name));
    if (!data.models.some((model) => model.name === values.model)) {
      const label = values.model === data.values.model ? " (from the settings file)" : " (no longer installed)";
      models.push(new Option(values.model + label, values.model));
    }
    byId("set-model").replaceChildren(...models);
    byId("set-model").value = values.model;
    const language = byId("set-language");
    if (![...language.options].some((option) => option.value === values.language)) {
      language.add(new Option(values.language, values.language));
    }
    language.value = values.language;
    byId("set-device").value = values.device;
    byId("set-call_start").value = values.call_start;
    byId("set-call_start").disabled = !data.session_watch;
    byId("set-call_end").value = values.call_end;
    byId("end-available").hidden = !data.session_watch;
    byId("end-unavailable").hidden = Boolean(data.session_watch);
    // A list names its default itself, so nothing at its side has to.
    for (const name of ["language", "device", "call_start", "call_end"]) {
      for (const option of byId(fields[name]).options) {
        option.dataset.label = option.dataset.label || option.text;
        option.text = option.dataset.label + (data.defaults && option.value === data.defaults[name] ? " (default)" : "");
      }
    }
    byId("set-live").checked = values.live;
    byId("set-remove_names").checked = values.remove_names !== false;
    byId("set-web_remove_names").checked = values.web_remove_names !== false;
    byId("set-summaries").checked = values.summaries;
    byId("set-live_help").checked = values.live_help;
    showCalls(data, keep);
    showPrograms(data.claude, keep);
    showDownload(data.download);
    showSpeakers(data.speakers);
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
    showSpeech(data.speech);
    marks();
    byId("set-parts").hidden = !data.setup;
    const box = window.callAssistant && window.callAssistant.where; // setup.js draws it
    byId("settings-where").replaceChildren(...(box && data.where ? [box(data.where, data.ends_with_window)] : []));
  }

  /** Where a setting starts for this person: what the setup chose on this computer, for
   *  the two settings it chooses, and else the program's own default. Whatever sends
   *  something out or lets somebody in always starts at the program's default. */
  function startOf(name) {
    const chosen = known.from_setup || {};
    return FROM_SETUP.includes(name) && name in chosen
      ? { value: chosen[name], setup: true } : { value: known.defaults[name], setup: false };
  }

  /** A value of a setting, in the words the form uses for it. */
  function wordsFor(name, value) {
    const field = byId(fields[name]);
    if (field.type === "checkbox") return value ? "on" : "off";
    if (field.tagName !== "SELECT") return value || "empty";
    if (name === "model") return value;
    const option = [...field.options].find((one) => one.value === value);
    return option ? option.dataset.label || option.text : value;
  }

  /** Under each setting, quietly: that it was changed, where it started (startOf), and
   *  the way back. A list marks its default itself. Taking a suggestion is not a warning. */
  function marks() {
    // For the button that leaves this window without saving (setup.js): is there
    // anything that Save would send?
    const startup = byId("set-startup");
    startup.disabled = !canWatch();
    if (startup.disabled) startup.checked = false;
    const icons = known && known.shortcuts && (byId("set-icon-desktop").checked !== known.shortcuts.desktop
      || byId("set-icon-start").checked !== known.shortcuts.start_menu);
    byId("settings").dataset.unsaved = Object.keys(chosenValues()).length || icons || choice.value || callEdits().length || startupChanged() ? "1" : "";
    if (!known || !known.defaults) return;
    for (const name of Object.keys(fields)) {
      const field = byId(fields[name]);
      const start = startOf(name);
      const same = valueOf(name) === start.value;
      const line = byId("default-" + name);
      const now = [same, field.disabled, start.setup, start.value].join("/");
      if (line.dataset.now === now) continue; // read out, so only written when it turns over
      line.dataset.now = now;
      // The words are read out when they change; the first ones are just there.
      let small = line.querySelector("small");
      if (!small) {
        small = document.createElement("small");
        small.setAttribute("role", "status");
        line.append(small);
      }
      for (const old of line.querySelectorAll("button")) old.remove();
      if (same) {
        small.textContent = start.setup ? "Chosen in the setup."
          : (field.tagName === "SELECT" ? "" : "This is the default.");
        continue;
      }
      const changed = document.createElement("b");
      changed.textContent = "Changed.";
      small.replaceChildren(changed, (start.setup ? " In the setup: " : " Default: ") + wordsFor(name, start.value) + ".");
      const back = document.createElement("button");
      back.type = "button";
      back.className = "mild";
      back.textContent = start.setup ? "Use that again" : "Use the default";
      back.setAttribute("aria-label", (start.setup ? "Use what the setup chose for: " : "Use the default for: ")
        + byId("label-" + name).textContent);
      back.addEventListener("click", () => { backToStart(name); });
      if (!field.disabled) line.append(back);
    }
  }

  function backToStart(name) {
    const field = byId(fields[name]);
    const value = startOf(name).value;
    if (field.type === "checkbox") field.checked = value;
    else field.value = value;
    touched.add(name);
    if (name === "model" || name === "language") noteModel();
    noteLive();
    marks();
    field.focus(); // the button that was pressed is gone now
  }

  /** What the settings file says about where things go. It can change in an editor
   *  while this window is open, so this is set anew each time, never only once. */
  function notes(data) {
    const restart = desktop ? "Save starts the program again with it."
      : "Stop the program and start it again to use it.";
    write("settings-restart", data.needs_restart
      ? "The settings file was changed while the program was running. " + restart : "");
    byId("set-transcription-where").textContent = data.transcription_elsewhere
      ? "Transcripts are written on your other computer, as the settings file says under [homeserver]: the sound of a recording is sent there. It uses the model and the language chosen here, and its processor."
      : "On this computer, unless you set up a second one.";
    byId("set-device").disabled = Boolean(data.transcription_elsewhere);
    byId("set-summaries").disabled = Boolean(data.other_summaries);
    byId("set-summaries-note").textContent = data.other_summaries
      ? data.other_summaries + " writes the summaries. That is set in the settings file."
      : claudeNote;
  }

  /** Coming back from the editor: show the file as it is now. Only what the user
   *  changed here and has not saved stays as it is. */
  async function refreshNotes() {
    if (!known || saving || !byId("settings").open) return;
    asked += 1;
    const mine = asked;
    const { status, answer } = await ask("/api/app/settings");
    // An answer from before a save, or from before a newer question, shows an old file.
    if (mine !== asked) return;
    if (status === 200 && byId("settings").open) fill(answer, true);
  }

  let speechPoll, speechRequest = 0;
  let speech = {}, liveRun = null;
  const picked = () => known.models.find((model) => model.name === valueOf("model"));

  function offerDownload(id, model) {
    const button = byId(id);
    const retry = model?.here && speech.unchecked?.includes(model.name);
    button.hidden = !model?.megabytes || (model.here && !retry) || Boolean(speech.running);
    if (button.hidden) return "";
    button.disabled = checking || known.download.running;
    button.dataset.action = retry ? "retry" : "model";
    if (retry) {
      button.textContent = "Try " + model.name + " again";
      return "";
    }
    const amount = size(model.megabytes);
    button.textContent = "Download " + model.name + ", " + amount;
    return amount + " from Systran on huggingface.co, under the MIT license.";
  }

  function cannotSave() {
    if (valueOf("speakers") && !known.speakers?.ready && differs("speakers")) {
      return "Download the speaker model before saving.";
    }
    if (known.transcription_elsewhere || !differs("model")) return "";
    if (speech.running && speech.model === valueOf("model")) return "Wait for the try-out before saving.";
    if (picked()?.here && speech.unchecked?.includes(valueOf("model"))) return "Try the model again before saving or choose another.";
    return picked()?.here ? "" : "Download the speech model before saving or choose an installed one.";
  }

  function noteModel() {
    const model = picked();
    const lines = [];
    if (valueOf("model").endsWith(".en") && valueOf("language") !== "en") {
      lines.push("English only. Other languages come out wrong.");
    }
    if (model?.name === "large-v3-turbo") lines.push(model.about + ".");
    const source = offerDownload("model-download", known.transcription_elsewhere ? null : model);
    if (source) lines.push(source);
    if (!known.transcription_elsewhere && !model?.here && !differs("model") && !speech.running) {
      lines.push("The next transcript can download the model named in the settings file without asking again.");
    }
    write("set-model-note", lines.join(" "));
    const why = cannotSave();
    write("save-model", why);
    byId("settings-save").disabled = saving || Boolean(why);
  }

  function showSpeech(state = {}) {
    clearTimeout(speechPoll);
    speech = state;
    const running = Boolean(state.running);
    const live = state.model && state.model === known.live_model.name
      && (state.run === liveRun || state.model !== valueOf("model") || known.transcription_elsewhere);
    const place = byId(live ? "live-job" : "model-job");
    const job = byId("speech-job");
    if (job.parentNode !== place) place.append(job);
    const progress = byId("speech-progress");
    progress.hidden = byId("speech-cancel").hidden = !running;
    byId("names-download").disabled = byId("help-check").disabled = checking || running || known.download.running;
    let message = state.message || "";
    if (state.ok && (state.model !== valueOf("model") || !differs("model"))) {
      message = state.model + " is installed and works on this computer.";
    }
    if (state.ok && !known.models.some((model) => model.name === state.model && model.here)) message = "";
    // Announce step changes and quarter marks, not every number.
    write("speech-state", message);
    const amount = running ? state.percent + "% · " + state.have + " of " + state.megabytes + " MB" : "";
    write("speech-size", amount);
    const quarter = running ? Math.floor(state.percent / 25) : 0;
    const spoken = byId("speech-spoken");
    if (spoken.dataset.quarter !== String(quarter)) {
      spoken.dataset.quarter = String(quarter);
      spoken.textContent = quarter && quarter < 4 ? amount : "";
    }
    if (running) {
      progress.value = state.percent;
      if (byId("settings").open) speechPoll = setTimeout(() => speechDownload(), 750);
    }
    noteModel();
    noteLive();
  }

  async function speechDownload(body, fromLive = false) {
    clearTimeout(speechPoll);
    const mine = ++speechRequest;
    const { status, answer } = await ask(helpPath + "speech", body);
    if (mine !== speechRequest || !byId("settings").open) return;
    if (status !== 200) {
      say(answer.error || "Could not check the download.", true);
      if (speech.running || !status || status === 409) speechPoll = setTimeout(() => speechDownload(), 1500);
      return;
    }
    if (body) {
      asked += 1;
      say("");
      clearCheck();
      if (fromLive) liveRun = answer.run;
    }
    showSpeech(answer);
    if (body && answer.running) byId("speech-cancel").focus();
    if (!answer.running) {
      await refreshNotes();
      notice();
    }
  }

  /** What the two live switches need: the model before the switch, the rest once live help is on. */
  function noteLive() {
    const live = byId("set-live").checked;
    const model = known.live_model;
    const source = offerDownload("live-download", model);
    write("set-live-note", model.here ? "It uses " + model.name + " (installed)." : 'It uses the speech model "' + model.name + '", which is not on this computer yet. '
      + "The first recording with live text can download " + (model.megabytes ? size(model.megabytes) : "it") + " from huggingface.co, without asking again."
      + (source ? " You can get it here first from Systran under the MIT license." : ""));
    const needs = [];
    if (byId("set-live_help").checked) {
      const list = known.live_help_file;
      if (!live) needs.push('"Ask" needs the live text as well, and that is off.');
      if (list.state !== "ready") {
        needs.push((list.state === "missing" ? "The file with your clients and sources is not there yet: " : "The file with your clients and sources cannot be used as it is: ")
          + (list.usual_place ? '"live-help.toml", in the same folder as your recordings.' : "the one the settings file names under [live_help].")
          + ' Open Clients and sources here. Until that is put right, you cannot bring pages to a call, and "Web" does not work.'
          + (live ? ' "Ask" then uses only what is said.' : ""));
      } else if (!live) needs.push('For "Web" you then type the search words yourself.');
    }
    write("set-live_help-note", needs.join(" "));
  }

  /** Status lines are read out, so they are only written when their words change. */
  function write(id, text) {
    if (byId(id).textContent !== text) byId(id).textContent = text;
  }

  async function openSettings() {
    say("");
    asked += 1;
    const mine = asked;
    const { status, answer } = await ask("/api/app/settings");
    if (mine !== asked) return; // asked again meanwhile: that answer shows the window
    if (status !== 200) { alert(answer.error || "The settings cannot be shown right now."); return; }
    if (document.body.matches(".package-on, .package-unknown")) return;
    fill(answer);
    if (!byId("settings").open) byId("settings").showModal();
    if (answer.download.running) showDownload(answer.download);
    if (answer.speakers?.running) showSpeakers(answer.speakers);
    if (answer.speech?.running) showSpeech(answer.speech);
  }

  /** What is sent: the choices that differ from what was shown, never one that is switched off. */
  function chosenValues() {
    return Object.fromEntries([...touched]
      .filter((name) => name in fields && !byId(fields[name]).disabled && differs(name))
      .map((name) => [name, plain(valueOf(name))]));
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
        marks(); // the boxes show what is there again: nothing of them waits to be saved
      }
      return false;
    }
    known.shortcuts = answer.shortcuts;
    // An answer that was asked for before this shows the icons as they were: it is dropped.
    asked += 1;
    // What was saved waits no longer; a box that was changed meanwhile still does.
    if (byId("set-icon-desktop").checked === wanted.desktop) touched.delete("set-icon-desktop");
    if (byId("set-icon-start").checked === wanted.start_menu) touched.delete("set-icon-start");
    marks(); // now, because saving the settings can still fail
    return true;
  }

  function lockSettings(locked) {
    byId("settings-form").inert = locked;
    byId("settings-save").disabled = locked || Boolean(cannotSave());
    byId("settings-cancel").disabled = locked;
  }

  async function save() {
    if (saving || cannotSave()) return;
    say("");
    lockSettings(true); // a choice made after sending would be lost on restart
    let reloading = false;
    saving = true;
    asked += 1; // an answer still on its way shows the file from before
    try {
      if (!await saveIcons()) return;
      const before = (await ask("/api/app")).answer.started;
      const sent = chosenValues();
      const program = choice.value ? { program: Number(choice.value) } : {};
      const edits = callEdits();
      if (edits.length) program.programs = edits;
      if (startupChanged()) program.startup = byId("set-startup").checked;
      const send = (anyway) => ask("/api/app/settings", { values: sent, anyway, ...program });
      let { status, answer } = await send(false);
      if (status === 409 && answer.reason === "working") {
        lockSettings(false);
        if (!confirm(answer.error + "\n\nSave anyway?")) return;
        lockSettings(true);
        ({ status, answer } = await send(true));
      }
      if (status !== 200) { say(answer.error || "That did not work.", true); return; }
      // What was saved waits no longer. What was changed while the answer came still does.
      // An answer that was asked for before the save shows the file as it was: it is dropped.
      asked += 1;
      choice.value = "";
      if ("startup" in program) known.startup = program.startup;
      for (const item of programs.values()) {
        item.row = { ...item.row, enabled: item.tick.checked, start: item.start.value, end: item.end.value };
      }
      known.values = { ...known.values, ...sent }; // what the file says now: from here on, "changed" means changed from this
      for (const name of Object.keys(sent)) if (!differs(name)) touched.delete(name);
      marks();
      if (answer.restart === "now") {
        say("Saved. One moment, the program starts again with the new settings.");
        if (await backAgain(before)) {
          location.reload(); // the page connects to the program that runs now
          reloading = true;
        } else {
          say("Saved, but the program did not come back. Close this window and start Call Assistant again.", true);
        }
        return;
      } else if (answer.restart === "by hand") {
        say("Saved. Stop the program and start it again to use the new settings.");
        return;
      }
      // Something was changed while the answer came: the window stays, and says so.
      if (byId("settings").dataset.unsaved === "1") { say("Saved. What you changed meanwhile is not saved yet."); return; }
      byId("settings").close();
    } finally {
      if (!reloading) {
        saving = false;
        lockSettings(false);
      }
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

  // ----- before a call ---------------------------------------------------------------
  const choice = byId("claude-choice");
  const helpPath = "/api/app/settings/";
  let poll, downloadRun, checking = false;

  function showPrograms(data, keep) {
    write("claude-found", data.message);
    const previous = keep && choice.value;
    choice.replaceChildren(new Option("Keep the current choice", ""),
      ...data.choices.map((item, i) => new Option((i + 1) + ". " + item.kind, item.number)));
    byId("claude-picker").hidden = !data.choices.length;
    if (previous) {
      choice.value = previous;
      if (!choice.value) say("The list of programs changed. Choose again.", true);
    }
  }

  async function notice() {
    const { status, answer } = await ask(helpPath + "notice", {});
    if (status === 200) byId("help-warning").hidden = !answer.warn;
  }

  let speakerPoll, speakerRequest = 0;
  function showSpeakers(state = {}) {
    clearTimeout(speakerPoll);
    known.speakers = state;
    const field = byId("set-speakers");
    field.disabled = !state.ready && !known.values.speakers;
    byId("speakers-download").hidden = Boolean(state.ready || state.running);
    const progress = byId("speakers-progress");
    progress.hidden = byId("speakers-cancel").hidden = !state.running;
    write("speakers-state", state.message || "");
    if (state.running && byId("settings").open) {
      progress.max = 100;
      progress.value = state.percent;
      speakerPoll = setTimeout(() => speakerDownload(), 750);
    }
  }

  async function speakerDownload(body) {
    clearTimeout(speakerPoll);
    byId("speakers-download").disabled = byId("speakers-cancel").disabled = true;
    const mine = ++speakerRequest;
    const { status, answer } = await ask(helpPath + "speakers", body);
    if (mine !== speakerRequest) return;
    byId("speakers-download").disabled = byId("speakers-cancel").disabled = false;
    if (status !== 200) {
      write("speakers-state", answer.error || "Could not check the speaker download.");
      if (known.speakers.running && byId("settings").open) speakerPoll = setTimeout(() => speakerDownload(), 1500);
      return;
    }
    if (body) asked += 1;
    showSpeakers(answer);
    noteModel();
    marks();
  }

  byId("settings").addEventListener("close", () => { clearTimeout(speakerPoll); });
  byId("speakers-download").addEventListener("click", () => speakerDownload({}));
  byId("speakers-cancel").addEventListener("click", () => speakerDownload({ cancel: known.speakers.run }));

  function showDownload(state) {
    clearTimeout(poll);
    const progress = byId("names-progress");
    downloadRun = state.run;
    known.download = state;
    byId("names-download").disabled = checking || Boolean(speech.running);
    byId("model-download").disabled = byId("live-download").disabled = checking || state.running;
    byId("names-download").hidden = state.running;
    byId("names-cancel").hidden = progress.hidden = !state.running;
    byId("help-check").disabled = checking || state.running || Boolean(speech.running);
    if (state.running && byId("settings").open) {
      progress.max = state.total;
      if (state.done) progress.value = state.done;
      else progress.removeAttribute("value");
      poll = setTimeout(() => download(), 750);
    }
    write("names-state", state.message);
  }

  async function download(body) {
    clearTimeout(poll);
    byId("names-download").disabled = byId("names-cancel").disabled = true;
    const { status, answer } = await ask(helpPath + "download", body);
    byId("names-download").disabled = byId("names-cancel").disabled = false;
    if (status !== 200) {
      write("names-state", answer.error || "Could not check the download.");
      if (body === undefined && byId("settings").open) poll = setTimeout(() => download(), 1500);
      return;
    }
    clearCheck();
    showDownload(answer);
    if (!answer.running) notice();
  }

  function clearCheck() {
    byId("help-lines").replaceChildren();
    byId("help-trial").hidden = true;
    write("help-result", "");
  }

  function showLines(lines) {
    byId("help-lines").replaceChildren(...lines.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }));
  }

  async function checkHelp(trial = false) {
    if (checking) return;
    checking = true;
    byId("help-check").disabled = byId("help-try").disabled = byId("names-download").disabled = true;
    if (trial) write("help-result", "Waiting for Claude…");
    else { clearCheck(); showLines(["Checking on this computer…"]); }
    const { status, answer } = await ask(helpPath + (trial ? "trial" : "check"), {});
    checking = false;
    byId("help-check").disabled = byId("help-try").disabled = byId("names-download").disabled = false;
    if (!byId("settings").open) return;
    const problem = answer.error || "Could not check live help.";
    if (trial) write("help-result", status === 200 ? answer.message : problem);
    else {
      showLines(status === 200 ? answer.lines : [problem]);
      byId("help-trial").hidden = !answer.can_try;
    }
  }

  byId("edit-list").addEventListener("click", () => {
    write("list-saved", "");
    editSources(ask, async ({ needs_restart }) => {
      write("list-saved", "List saved. " + (needs_restart
        ? (desktop ? "Use Save in Settings to restart with the new settings." : "Restart the program to use the new settings.")
        : "The next package will use it."));
      byId("help-check").focus();
      await refreshNotes();
      await checkHelp();
    });
  });
  byId("settings").addEventListener("close", () => write("list-saved", ""));
  choice.addEventListener("change", marks);
  byId("names-download").addEventListener("click", () => download({}));
  byId("names-cancel").addEventListener("click", () => download({ cancel: downloadRun }));
  byId("help-check").addEventListener("click", () => checkHelp());
  byId("help-try").addEventListener("click", () => checkHelp(true));
  byId("settings").addEventListener("close", () => { clearCheck(); clearTimeout(poll); notice(); });
  byId("help-before").addEventListener("click", async () => {
    await openSettings();
    if (byId("settings").open) {
      byId("help-check").scrollIntoView({ block: "center" });
      checkHelp();
    }
  });

  // ----- start ------------------------------------------------------------------------

  async function start() {
    const { status, answer } = await ask("/api/app");
    if (status !== 200) return; // another device, or a version of the program without this
    desktop = answer.desktop;
    notice();
    byId("app-settings").hidden = false;
    byId("app-quit").hidden = false;
    byId("stored-only-settings").hidden = false; // the way to the switch, where there is one
    byId("app-notice").textContent = answer.notice;
    byId("app-notice").hidden = !answer.notice;
    byId("settings-version").textContent = answer.version ? "Version " + answer.version + "." : "";
    byId("settings-closing").textContent = answer.ends_with_window
      ? "Closing the program's window ends the program once nothing is being recorded, written or downloaded. Quit asks before it stops and saves a recording or interrupts other work."
      : "The program keeps running when this window is closed. Quit ends it.";
  }

  byId("app-quit").addEventListener("click", () => { quit(); });
  byId("app-settings").addEventListener("click", () => { openSettings(); });
  byId("end-settings").addEventListener("click", async () => {
    await openSettings();
    if (byId("settings").open) byId("set-call_end").focus();
  });
  byId("stored-only-settings").addEventListener("click", () => { openSettings(); });
  byId("settings-form").addEventListener("submit", (event) => { event.preventDefault(); save(); });
  byId("settings-cancel").addEventListener("click", () => byId("settings").close());
  byId("settings-open-file").addEventListener("click", () => { openFile(); });
  byId("set-model").addEventListener("change", () => showSpeech(speech));
  byId("set-language").addEventListener("change", noteModel);
  for (const id of ["model-download", "live-download"]) {
    const button = byId(id);
    button.addEventListener("click", () => {
      const name = id === "model-download" ? valueOf("model") : known.live_model.name;
      speechDownload({ [button.dataset.action]: name }, id === "live-download");
    });
  }
  byId("speech-cancel").addEventListener("click", () => speechDownload({ cancel: speech.run }));
  byId("settings").addEventListener("close", () => { clearTimeout(speechPoll); speechRequest += 1; });
  for (const id of ["set-live", "set-live_help"]) byId(id).addEventListener("change", noteLive);
  for (const [name, id] of Object.entries(fields)) {
    for (const kind of ["input", "change"]) byId(id).addEventListener(kind, () => { touched.add(name); marks(); });
  }
  for (const button of document.querySelectorAll("#settings button.info")) {
    button.addEventListener("click", () => {
      const more = byId(button.getAttribute("aria-controls"));
      more.hidden = !more.hidden;
      button.setAttribute("aria-expanded", String(!more.hidden));
    });
  }
  for (const id of ["set-icon-desktop", "set-icon-start"]) {
    byId(id).addEventListener("change", () => { touched.add(id); marks(); });
  }
  window.addEventListener("focus", () => { refreshNotes(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshNotes(); });
  start();
})();
