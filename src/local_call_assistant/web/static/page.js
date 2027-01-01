"use strict";

// All text from recordings, file names and remarks is inserted with textContent.

const POLL_MS = 3000;
const byId = (id) => document.getElementById(id);

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  const { text, on, ...attributes } = options;
  if (text !== undefined) node.textContent = text;
  for (const [name, handler] of Object.entries(on || {})) node.addEventListener(name, handler);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === true) node.setAttribute(name, "");
    else if (value !== false && value !== null) node.setAttribute(name, value);
  }
  node.append(...children.filter(Boolean));
  return node;
}

// ----- talking to the program ------------------------------------------------

class Refused extends Error {}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    byId("offline").hidden = false;
    throw new Refused("The program cannot be reached.");
  }
  byId("offline").hidden = true;
  return readAnswer(response.status, await response.json().catch(() => ({})));
}

function readAnswer(status, answer) {
  if (status === 401) location.replace("/sign-in");
  if (status < 200 || status > 299) {
    throw Object.assign(new Refused(answer.error || "That did not work."), { status });
  }
  return answer;
}

// ----- words -----------------------------------------------------------------

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const clock = (seconds) => {
  const total = Math.floor(seconds);
  const parts = [Math.floor(total / 60) % 60, total % 60].map((n) => String(n).padStart(2, "0"));
  return (total >= 3600 ? [Math.floor(total / 3600), ...parts] : parts).join(":");
};
// Messages from the program start with an exact time; show it like all others.
const readableTime = (text) => text.replace(/^\d{4}-\d\d-\d\dT[\d:.]+\+00:00(?=: )/,
  (time) => dateFormat.format(new Date(time)));
const title = (job) => job.name || "Recording";
const when = (job) => dateFormat.format(new Date(job.started_at));

const CONSENT = {
  "everyone-agreed": "Everyone agreed",
  "only-me": "Only my own voice",
  withdrawn: "Consent withdrawn",
  deleted: "Being deleted",
};

function serverFailure(stage) {
  const prefix = "HomeserverError: ";
  return stage.status === "failed" && stage.error?.startsWith(prefix)
    ? stage.error.slice(prefix.length) : "";
}

/** One line about a job: [text, style]. */
function state(job) {
  const { transcription, analysis, note } = job.stages;
  if (job.consent === "deleted") return ["Being deleted", "wait"];
  if (job.status === "recording") return ["Recording now", "bad"];
  if (job.consent === "withdrawn") return ["Consent withdrawn. Not processed.", "wait"];
  if (!job.confirmed) return ["Waiting for you to confirm consent", "wait"];
  if (job.held_destination) return ["Confirm the destination again", "wait"];
  if (job.activity === "working") return [analysis.status === "running" ? "Summary being written" : "Being transcribed", "wait"];
  if (job.activity === "waiting") return ["Waiting its turn", "wait"];
  if (job.problem) return ["Something failed. Open for details.", "bad"];
  const failed = [transcription, analysis, note].find((stage) => stage.status === "failed");
  if (serverFailure(transcription)) return [serverFailure(transcription), "bad"];
  if (failed) return ["Something failed. Open for details.", "bad"];
  if (transcription.status === "done") return ["Transcript ready", "done"];
  if (transcription.status === "skipped") return ["Stored. Transcription is switched off.", "wait"];
  return ["Stored, not transcribed yet", "wait"];
}

const stateLine = (job) => {
  const [text, style] = state(job);
  return el("span", { class: `meta state-${style}`, text });
};

// ----- summaries ---------------------------------------------------------------

let destinationText = "";
let overviewDestinations = "";
let summariesBy = null; // "Claude", or nothing when no service is switched on

function setSummariesBy(name) {
  summariesBy = name;
  document.body.classList.toggle("summaries", Boolean(name));
  for (const node of document.querySelectorAll(".summaries-by")) node.textContent = name || "";
}

const namesLabel = remove => remove === false ? "Names: sent as they are" : "Names: taken out";
const liveLabels = (ask, web) => ask === web ? namesLabel(ask) :
  `Ask · ${namesLabel(ask)} · Web · ${namesLabel(web)}`;
let defaultRemove = true;
let displayed = { summary_remove_names: true, live_help_remove_names: true, web_remove_names: true };
let wordsReady = false;

function showWords(which, remove) {
  byId(which + "-strict").hidden = !remove;
  byId(which + "-keep").hidden = remove;
}

// Bind a yes to the version shown. A changed script clears any start answers.
function showChoices(next) {
  if (!next || (wordsReady && Object.keys(displayed).every(key => displayed[key] === next[key]))) return false;
  wordsReady = true;
  displayed = next;
  const {live_help_remove_names: ask, web_remove_names: web} = next;
  showWords("summary", next.summary_remove_names);
  showWords("live", ask);
  setText("live-names", liveLabels(ask, web));
  byId("live-web-words").hidden = ask === web;
  setText("live-web-en", web ? "For web searches, my computer takes out surnames first but can miss some." :
    "For web searches, names stay in.");
  setText("live-web-de", web ? "Bei der Websuche nimmt mein Computer vorher Nachnamen heraus, kann aber welche übersehen." :
    "Bei der Websuche bleiben Namen drin.");
  const script = byId(ask ? "live-strict" : "live-keep");
  const extra = ask === web ? [] : byId("live-web-words").children;
  byId("call-words").replaceChildren(...[...script.children, ...extra].map(line => line.cloneNode(true)));
  return true;
}

function summaryChoice(remove) {
  const box = el("input", { type: "checkbox", checked: false, class: "summary-choice" });
  return {
    node: el("label", { class: "choice for-summaries" }, box,
      el("span", {}, "Let ", el("span", { class: "summaries-by", text: summariesBy || "" }),
        " write a summary. It gets the text right after transcription. Contact details are filtered, but some can be missed. ",
        namesLabel(remove))),
    answer: () => Boolean(summariesBy) && box.checked,
  };
}

/** Live help, its own answer for this call: off to begin with, changeable during the call. */
function liveHelpChoice(prefix) {
  const note = el("input", { type: "text", maxlength: 200, autocomplete: "off",
    placeholder: "for example: by email on 20 Dec" });
  const choice = (value, text, checked = false) => el("label", { class: "choice" },
    el("input", { type: "radio", name: `${prefix}-live-help`, value, checked }), el("span", { text }));
  const node = el("fieldset", { class: "for-live-help" },
    el("legend", { text: "Live help in this call" }),
    el("p", { class: "hint", text: liveLabels(displayed.live_help_remove_names, displayed.web_remove_names) }),
    choice("off", "Off", true),
    choice("asked", "Everyone agreed to it just now"),
    choice("already", "I already have everyone's consent (by email, or said before)"),
    el("label", { class: "remark" }, el("span", { text: "Note on live help (optional)" }), note));
  return {
    node,
    answer: () => node.querySelector("input:checked")?.value || "off",
    note: () => note.value,
  };
}

// ----- the consent question, always without a ticked answer --------------------

function consentQuestion(prefix, question, onAnswer, remove = defaultRemove, withSummary = true) {
  const remark = el("input", {
    type: "text", id: `${prefix}-remark`, maxlength: 200, autocomplete: "off",
    placeholder: "for example: asked at the start, Anna and Ben",
  });
  const choice = (value, text) => el("label", { class: "choice" },
    el("input", { type: "radio", name: `${prefix}-consent`, value, on: { change: onAnswer } }),
    el("span", { text }));
  const summary = withSummary ? summaryChoice(remove) : { node: null, answer: () => false };
  // Live help belongs to a call being recorded here, never to an uploaded file.
  const liveHelp = prefix === "record" ? liveHelpChoice(prefix) : { node: null, answer: () => "off", note: () => "" };
  const node = el("div", {},
    el("fieldset", {},
      el("legend", { text: question }),
      choice("everyone-agreed", "Yes, everyone who can be heard agreed"),
      choice("only-me", "Only my own voice can be heard")),
    el("p", { class: "hint destinations", text: destinationText }),
    summary.node,
    liveHelp.node,
    el("label", { class: "remark" }, el("span", { text: "Remark (optional)" }), remark));
  return {
    node,
    answer: () => node.querySelector(`input[name=${prefix}-consent]:checked`)?.value || "",
    remark: () => remark.value,
    summary: summary.answer, remove,
    liveHelp: liveHelp.answer,
    liveHelpNote: liveHelp.note,
  };
}

// ----- adding a recording -------------------------------------------------------

const add = { file: null, question: null };

function resetAdd() {
  add.file = null;
  byId("add").reset();
  byId("file-name").textContent = "Choose a file";
  byId("add-rest").hidden = true;
  byId("progress").hidden = true;
  byId("file").disabled = false;
}

function chooseFile() {
  const [file] = byId("file").files;
  if (!file) return;
  add.file = file;
  add.question = consentQuestion("add", "Did everyone agree to this recording?", labelAddButton);
  byId("add-consent").replaceChildren(add.question.node);
  byId("file-name").textContent = file.name;
  byId("add-rest").hidden = false;
  say("");
  labelAddButton();
}

function labelAddButton() {
  byId("add-button").textContent = add.question.answer() ? "Add and transcribe" : "Add, confirm later";
}

function say(text, isError = false) {
  byId("add-message").textContent = text;
  byId("add-message").classList.toggle("error", isError);
}

const OUTCOME = {
  ingested: "Added.",
  duplicate: "This recording is already in the list. Its consent was not changed.",
  deleted: "You deleted this recording before, so it was not added again.",
};

/** XMLHttpRequest, because fetch cannot report upload progress. */
function upload(file, question) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api/import");
    request.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    request.setRequestHeader("X-Modified", String(file.lastModified));
    request.setRequestHeader("X-Destinations", overviewDestinations);
    request.setRequestHeader("X-Consent", question.answer());
    request.setRequestHeader("X-Remark", encodeURIComponent(question.remark()));
    request.setRequestHeader("X-Remove-Names", question.remove ? "yes" : "no");
    request.setRequestHeader("X-Summary", question.summary() ? "yes" : "no");
    request.upload.onprogress = (event) => { byId("progress").value = event.loaded / event.total; };
    request.onerror = () => reject(new Refused("The connection broke. Nothing was stored; try again."));
    request.onload = () => {
      let answer = {};
      try { answer = JSON.parse(request.responseText); } catch { /* handled as a failure below */ }
      try { resolve(readAnswer(request.status, answer)); } catch (error) { reject(error); }
    };
    request.send(file);
  });
}

async function submitAdd(event) {
  event.preventDefault();
  if (!add.file) return;
  byId("add-button").disabled = byId("file").disabled = true;
  byId("progress").value = 0;
  byId("progress").hidden = false;
  say("Sending. Keep this page open.");
  try {
    const answer = await upload(add.file, add.question);
    resetAdd();
    say(OUTCOME[answer.outcome] || "");
    await refresh();
  } catch (error) {
    byId("progress").hidden = true;
    byId("file").disabled = false;
    if (error.status === 409) {
      chooseFile();
      await refresh();
    }
    say(error.message, true);
  } finally {
    byId("add-button").disabled = false;
  }
}

// ----- recording on this computer --------------------------------------------------

const recording = { status: { state: "unavailable", message: "" }, question: null, busy: false, problem: "", answeredAt: 0, liveHidden: true };
const ANSWER_MS = 5000;
const RUNNING = ["starting", "recording", "paused", "saving"];
const sides = ["microphone", "computer"];

/** A fresh, unanswered question for every recording. */
function askForRecording() {
  recording.question = consentQuestion("record", "Has everyone agreed to be recorded?",
    () => { byId("record-button").disabled = recording.busy; byId("record-why").hidden = true; }, displayed.summary_remove_names);
  byId("record-consent").replaceChildren(recording.question.node);
  byId("record-button").disabled = true;
  byId("record-why").hidden = false;
}

const choices = {};
const pickers = {};
let listRequest = 0;

function remembered(side) {
  try { return localStorage.getItem(`record-${side}`); }
  catch { return null; } // private browsing can disable storage
}

const deviceId = /^[0-9a-f]{64}$/;

function shareChoice(side, id) {
  if (deviceId.test(id)) api("/api/recorder/preference", { side, id }).catch(error => {
    byId("device-error").textContent = error.message;
  });
}

function remember(side, id) {
  shareChoice(side, id);
  try { localStorage.setItem(`record-${side}`, id); }
  catch { /* the choice still works for this page */ }
  choices[side] = id;
}

function fillDevices(select, devices, id) {
  const preferred = devices.find(d => d.id === id) || devices.find(d => d.default);
  const items = devices.map(d => el("option", {
    value: d.id, text: d.name + (d.default ? " (default)" : ""),
  }));
  if (!preferred) items.unshift(el("option", { value: "", text: items.length ? "Choose a device" : "No device found" }));
  select.replaceChildren(...items);
  select.value = preferred?.id || "";
  return preferred;
}

async function loadDevices() {
  if (recording.status.state !== "idle") return;
  const request = ++listRequest;
  const before = { ...choices };
  try {
    const found = await api("/api/recorder/devices");
    if (request !== listRequest || recording.status.state !== "idle") return;
    byId("device-error").textContent = "";
    for (const side of sides) {
      if (before[side] !== choices[side]) continue;
      const select = byId(`device-${side}`);
      const devices = found[side];
      const local = choices[side] || remembered(side);
      const saved = found.preferences?.[side];
      const id = local || (typeof saved === "string" && deviceId.test(saved) ? saved : null);
      const signature = JSON.stringify([devices, id]);
      if (select.dataset.list === signature) continue;
      // Preserve a selection made while this request was on its way.
      select.dataset.list = signature;
      const used = fillDevices(select, devices, id);
      if (local && used?.id === local) shareChoice(side, local);
      byId(`fallback-${side}`).textContent = id && used?.id !== id
        ? (used ? `Your choice isn't available. Using ${used.name} instead.` : "Your choice isn't available.")
        : "";
    }
  } catch (error) {
    if (request === listRequest) byId("device-error").textContent = error.message;
  }
}

function closePicker(side, focus = true) {
  delete pickers[side];
  byId(`pick-${side}`).hidden = true;
  const button = byId(`change-${side}`);
  button.setAttribute("aria-expanded", "false");
  byId(`result-${side}`).textContent = "";
  if (focus) button.focus();
}

async function openPicker(side) {
  const picker = pickers[side] = { job: recording.status.job_id };
  const button = byId(`change-${side}`);
  const select = byId(`next-${side}`);
  const result = byId(`result-${side}`);
  button.setAttribute("aria-expanded", "true");
  byId(`pick-${side}`).hidden = false;
  byId(`use-${side}`).disabled = true;
  select.replaceChildren(el("option", { value: "", text: "Looking for devices…" }));
  select.focus();
  result.textContent = "";
  try {
    const found = await api("/api/recorder/devices");
    if (pickers[side] !== picker) return;
    const current = recording.status.devices[side];
    fillDevices(select, found[side], current.id);
    byId(`use-${side}`).disabled = !select.value;
    if (!found[side].length) result.textContent = "No device found. Connect one and try again.";
  } catch (error) {
    if (pickers[side] === picker) result.textContent = error.message;
  }
}

async function useDevice(side) {
  const picker = pickers[side];
  const id = byId(`next-${side}`).value;
  if (!picker || !id || picker.job !== recording.status.job_id) return;
  closePicker(side);
  const result = byId(`result-${side}`);
  const same = recording.status.devices[side].id === id && !recording.status.lost.includes(side);
  result.textContent = same ? "Already using this device." : "Trying the new device…";
  try {
    await api("/api/recorder/change", { job_id: picker.job, side, device_id: id });
  } catch (error) {
    if (picker.job === recording.status.job_id && !pickers[side]) result.textContent = error.message;
  }
}

function showDevice(side, status, before) {
  const device = status.devices[side];
  const lost = status.lost.includes(side);
  const button = byId(`change-${side}`);
  button.disabled = status.state === "saving";
  byId(`using-${side}`).textContent = device.name;
  let warning = "";
  if (lost) warning = "This device has stopped.";
  else if (status.silent.includes(side)) warning = side === "microphone"
    ? "Your microphone has been silent. Check for mute or try another one."
    : "This output has been silent. If you hear the call, try another one.";
  const line = byId(`warning-${side}`);
  if (warning !== line.textContent) line.textContent = warning;
  const previous = before.job_id === status.job_id && before.devices?.[side];
  const changed = previous && (previous.id !== device.id || (before.lost.includes(side) && !lost));
  if (changed && (previous.id !== device.id || previous.changing)) remember(side, device.id);
  if (pickers[side]) return;
  const result = byId(`result-${side}`);
  let message = previous ? result.textContent : "";
  if (device.changing) message = "Trying the new device…";
  else if (device.failure) message = device.failure + (lost ? "" : " Your choice hasn't changed.");
  else if (lost) message = "";
  else if (device.waiting) message = `Using ${device.name}. Nothing has played there yet.`;
  else if (changed || previous?.changing || previous?.waiting || previous?.failure) message = `Using ${device.name}.`;
  if (message !== result.textContent) result.textContent = message;
}

for (const side of sides) {
  const select = byId(`device-${side}`);
  select.addEventListener("change", () => {
    choices[side] = select.value;
    shareChoice(side, select.value);
    delete select.dataset.list;
    byId(`fallback-${side}`).textContent = "";
  });
  select.addEventListener("pointerdown", loadDevices);
  select.addEventListener("keydown", event => {
    if (["Enter", " ", "F4", "ArrowDown", "ArrowUp"].includes(event.key)) loadDevices();
  });
  byId(`change-${side}`).addEventListener("click", () => pickers[side] ? closePicker(side) : openPicker(side));
  byId(`next-${side}`).addEventListener("change", event => {
    byId(`use-${side}`).disabled = !event.target.value;
  });
  byId(`cancel-${side}`).addEventListener("click", () => closePicker(side));
  byId(`pick-${side}`).addEventListener("keydown", event => {
    if (event.key === "Escape") { event.preventDefault(); closePicker(side); }
  });
  byId(`pick-${side}`).addEventListener("submit", event => {
    event.preventDefault();
    return useDevice(side);
  });
}
window.addEventListener("focus", loadDevices);

async function startRecording(event) {
  event.preventDefault();
  recording.busy = true;
  byId("record-button").textContent = "Starting…";
  byId("record-button").disabled = true;
  byId("record-message").textContent = "";
  try {
    const selected = Object.fromEntries(sides.map(side => [side, byId(`device-${side}`).value]));
    await api("/api/recorder/start", {
      destinations: overviewDestinations,
      sequence: recording.status.sequence, state: recording.question.answer(), remark: recording.question.remark(),
      summary: recording.question.summary(), ...displayed,
      live_help: recording.question.liveHelp(), live_help_note: recording.question.liveHelpNote(),
      ...selected,
    });
    for (const side of sides) {
      if (selected[side] && choices[side] === selected[side]) remember(side, selected[side]);
    }
  } catch (error) {
    if (error.status === 409) {
      byId("record-message").textContent = error.message;
      refresh();
    } else {
      byId("record-message").textContent = `${error.message} Answer the question again to retry.`;
    }
  } finally {
    recording.busy = false;
    byId("record-button").textContent = "Start recording";
    askForRecording(); // one answer is good for one attempt
  }
}

async function controlRecording(action) {
  recording.problem = "";
  byId("rec-pause").disabled = byId("rec-stop").disabled = true;
  try {
    const {job_id, pause_id} = recording.status;
    await api(`/api/recorder/${action}`, { job_id, ...(action === "resume" ? {pause_id} : {}) });
  } catch (error) {
    recording.problem = `That did not work: ${error.message}`;
  }
}

function setText(id, text) {
  const node = byId(id);
  if (node.textContent !== text) node.textContent = text;
}

function sound(open) {
  byId("sound-devices").hidden = !open;
  byId("sound").setAttribute("aria-expanded", String(open));
}

function togglePackage(open) {
  byId("call-package").hidden = !open;
  byId("search-open").setAttribute("aria-expanded", String(open));
}

byId("sound").addEventListener("click", () => sound(byId("sound-devices").hidden));
byId("search-open").addEventListener("click", () => togglePackage(byId("call-package").hidden));

const MODES = {
  recording: ["●", "Recording"], paused: ["Ⅱ", "Paused"], saving: ["↓", "Saving"],
  starting: ["◷", "Starting"], waiting: ["◷", "Waiting for a device"], warning: ["⚠", "Check recording"],
};

byId("record-again").addEventListener("click", () => {
  if (recording.status.state !== "idle" || recording.busy) return;
  byId("end-saved").hidden = true;
  askForRecording();
  byId("record-consent").querySelector("input").focus();
});

function showEndNotice(status) {
  const notice = recording.disconnected ? null : status.notice;
  byId("end-notice").hidden = !notice;
  if (!notice) return;
  const {kind, seconds, token} = notice;
  const job_id = status.job_id;
  const reason = kind === "pause" ? "Paused for 30 minutes. Save the recording?" :
    kind === "playback" ? "No program has used the microphone for 3 minutes. Is the call still on?" :
    kind === "quiet" ? "Nothing has been heard for 10 minutes." : "The call seems to be over.";
  const timing = seconds == null ? "" : seconds === 0 ? "Checking again…" :
    `The recording stops and is saved in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`;
  setText("end-reason", reason);
  setText("end-time", timing);
  setText("end-keep", kind === "pause" ? "Stay paused" : "Keep recording");
  document.title = `${timing || reason} · Local Call Assistant`;
  for (const choice of ["keep", "stop"]) {
    byId("end-" + choice).onclick = async () => {
      try {
        await api("/api/recorder/notice", { job_id, token, choice });
      } catch (error) {
        if (recording.status.notice?.token === token) recording.problem = error.message;
      }
    };
  }
}

function showBar(status, before) {
  const problem = [...status.lost, ...status.silent];
  if (problem.some(side => !before.lost?.includes(side) && !before.silent?.includes(side))) sound(true);
  const warning = recording.disconnected
    ? "No connection to the program. It may have stopped recording." : recordingWarning(status);
  const waiting = status.waiting_seconds != null && status.state === "recording";
  const mode = recording.disconnected ? "warning" : waiting ? "waiting" :
    status.state === "recording" && (warning || problem.length) ? "warning" : status.state;
  const [icon, label] = MODES[mode];
  byId("rec-bar").dataset.mode = mode;
  setText("rec-state", label);
  setText("rec-icon", icon);
  setText("rec-clock", clock(status.seconds));
  setText("overflows", status.overflows ? `Sound lost ${status.overflows} times.` : "");
  document.title = `${icon} ${label} · Local Call Assistant`;
  showEndNotice(status);
  setText("rec-pause", status.state === "paused" ? "Continue" : "Pause");
  const stopped = ["saving", "starting"].includes(status.state);
  byId("rec-pause").disabled = byId("rec-stop").disabled = stopped;
  byId("rec-trouble").hidden = !warning;
  setText("rec-warning", warning);
  setText("rec-countdown", waiting ? `${status.waiting_seconds} seconds left.` : "");
  const action = byId("rec-action");
  action.hidden = stopped;
  setText("rec-action", recording.disconnected ? "Try again" : problem.length ? "Check sound" : "Stop and save");
  action.onclick = recording.disconnected ? () => recording.reconnect?.() :
    problem.length ? () => { sound(true); byId("change-" + problem[0]).focus(); } :
      () => controlRecording("stop");
}

function showRecording(status) {
  const before = recording.status;
  recording.status = status;
  recording.disconnected = false;
  const running = RUNNING.includes(status.state);
  byId("recording").dataset.job = status.job_id || "";
  byId("recording").dataset.state = status.state;
  if (status.job_id !== before.job_id || status.state === "saving") {
    for (const side of sides) if (pickers[side]) closePicker(side, false);
  }
  const reading = running ? byId("call-script").open : byId("ask").open;
  const sameCall = before.state === status.state && before.job_id === status.job_id;
  const newWords = !(wordsReady && reading && sameCall) && showChoices(status.name_choices);
  if (newWords && status.state === "idle" && before.state === "idle") askForRecording();
  if (status.state !== before.state || status.sequence !== before.sequence) {
    recording.problem = "";
    if (status.state !== "unavailable") askForRecording();
    byId("end-saved").hidden = !status.automatic;
    if (status.automatic) {
      setText("end-message", status.message);
      byId("record-message").textContent = "";
    }
    if (status.state === "idle") loadDevices();
  }
  byId("recording").hidden = !running;
  const job = running ? status.job_id : null;
  if (job !== cardsView.job) {
    resetCards(job);
    cardsView.range = "";
    cardsView.edit = false;
    sound(false);
    togglePackage(false);
    recording.liveHidden = true;
    byId(running ? "call-package" : "package-place").append(byId("package"));
  } else if (before.help_revision !== status.help_revision) {
    resetCards(job);
    cardsView.edit = false;
  }
  byId("record").hidden = running || status.state === "unavailable";
  setText("start-notice", status.call_question
    ? "A program is using the microphone. Record this call? Answer below and press Start recording, or ignore this to skip." : "");
  if (!running) {
    document.title = "Local Call Assistant";
    showLive(null);
    if (status.automatic) {
      if (RUNNING.includes(before.state)) refresh();
    } else if (RUNNING.includes(before.state)) {
      byId("record-message").textContent = status.message || "Saved.";
      refresh();
    } else if (status.message && status.state !== before.state) {
      byId("record-message").textContent = status.message;
    }
    return;
  }
  showBar(status, before);
  for (const side of sides) {
    showDevice(side, status, before);
    byId(`level-${side}`).value = Math.max(0, 1 + Math.log10(Math.max(status.level[side], 0.001)) / 3);
  }
  showLiveHelpChoice(status.live_help);
  showCards(status.cards || [], status.live_help?.choice || "off");
  showLive(status.live);
}

const LIVE_HELP_NAMES = { off: "off", asked: "on, everyone agreed", already: "on, I already had everyone's consent" };
const localTime = value => new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function showLiveHelpChoice(answer) {
  const choice = answer?.choice || "off";
  const at = recording.status.help_revision;
  const line = `Live help ${LIVE_HELP_NAMES[choice]}${at && choice !== "off" ? " at " + localTime(at) : ""}`;
  const status = recording.status;
  const {live_help_remove_names: ask, web_remove_names: web} = displayed;
  const looser = choice !== "off" && ((status.remove_names && !ask) || (status.web_remove_names && !web));
  setText("help-proposed", "If you say yes · " + liveLabels(ask, web) +
    (looser ? ". This would send names that are currently taken out." : ""));
  setText("live-help-now", line + (answer?.note ? ` (${answer.note})` : ""));
  setText("live-help-names", choice === "off" ? "" : liveLabels(status.remove_names, status.web_remove_names));
  byId("help-change").hidden = !at;
  byId("help-choices").hidden = Boolean(at) && !cardsView.edit;
  byId("help-change").setAttribute("aria-expanded", String(!byId("help-choices").hidden));
  for (const button of byId("live-help-choice").querySelectorAll("[data-choice]")) {
    if (button.dataset.choice === "off") button.hidden = choice === "off";
    button.setAttribute("aria-pressed", String(button.dataset.choice === choice));
    button.disabled = !answer || ["starting", "saving"].includes(recording.status.state);
  }
}

byId("help-change").addEventListener("click", () => {
  cardsView.edit = !cardsView.edit;
  showLiveHelpChoice(recording.status.live_help);
});

async function chooseLiveHelp(choice) {
  const job = cardsView.job;
  const note = byId("live-help-note").value;
  if (choice === "off") clearWeb();
  try {
    await api("/api/recorder/live-help", {
      job_id: job, choice, note, consent_revision: recording.status.consent_revision, ...displayed,
    });
    if (job !== cardsView.job) return;
    if (choice === "off") {
      recording.status.cards = [];
      recording.status.live_help = {choice:"off"};
      showCards([], "off");
    }
    // The stream owns the choice and its revision. A late POST cannot overwrite either.
    if (byId("live-help-note").value === note) byId("live-help-note").value = "";
  } catch (error) {
    if (job === cardsView.job) recording.problem = `Live help: ${error.message}`;
  }
}

// ----- cards: Ask and Web, only when pressed, only with a yes for this call ----------

const cardsView = { revision: 0, hidden: false, shown: "", asking: false, job: null, confirm: null };

/** Nothing of one call's cards, words or answers stays for the next. */
function resetCards(job) {
  cardsView.revision += 1;
  cardsView.job = job;
  cardsView.follow = "";
  byId("follow-clear").hidden = true;
  setText("follow-name", "");
  question.value = "";
  cardsView.shown = "";
  cardsView.confirm = null;
  cardsView.webRevision = "";
  byId("web-form").hidden = true;
  byId("web-words").value = "";
  byId("live-help-note").value = "";
  byId("cards-message").textContent = "";
  byId("cards-list").replaceChildren();
}

function clearWeb() {
  cardsView.revision += 1;
  cardsView.confirm = null;
  cardsView.webRevision = "";
  byId("web-form").hidden = true;
  byId("web-words").value = "";
  byId("cards-message").textContent = "";
}

const question = byId("call-question");
const span = byId("ask-span");

function follow(card) {
  cardsView.follow = card?.id || "";
  byId("follow-clear").hidden = !card;
  setText("follow-name", card ? `About “${card.asked || "From the call"}”` : "");
  if (card) question.focus();
  updateAsk();
}

function updateAsk() {
  const status = recording.status;
  const typed = Boolean(question.value.trim());
  const selected = cardsView.range || (typed ? "600" : "90");
  if (span.value !== selected) span.value = selected;
  const off = !status.live_help || status.live_help.choice === "off";
  const busy = cardsView.asking || status.card_busy;
  const problem = recording.disconnected ? "Wait for the connection to return." :
    status.state === "saving" ? "Saving. Ask is closed." :
    status.state === "starting" ? "Wait for recording to start." :
    off ? "Ask needs everyone’s consent. Choose a live help answer above." :
    status.claude_problem || "";
  const reason = problem || status.names_problem || (!status.live ? "Live text is off. Turn it on in Settings before your next call." :
    status.live.problem ? status.live.problem + " Check live text in Settings." : "");
  question.disabled = span.disabled = Boolean(reason) || cardsView.hidden;
  byId("live-help-ask").disabled = question.disabled || busy || (cardsView.follow && !typed);
  byId("web-start").disabled = Boolean(problem || status.web_names_problem || busy || cardsView.hidden);
  setText("web-problem", !off && status.web_names_problem ? "Web: " + status.web_names_problem : "");
  byId("web-search").disabled = byId("web-start").disabled;
  const seconds = Math.min(status.help_seconds || 0, span.value === "all" ? Infinity : Number(span.value));
  const duration = seconds >= 120 ? Math.ceil(seconds / 60) + " minutes" :
    Math.ceil(seconds) + (Math.ceil(seconds) === 1 ? " second" : " seconds");
  const previous = cardsView.follow ? "up to two earlier questions and answers, " : "";
  const count = pack.searching ? Math.min(5, tickedPassages().length || 5) : 0;
  const notes = count ? ` and up to ${count} passage${count === 1 ? "" : "s"}` : "";
  const range = `the last ${duration} since your latest yes`;
  const call = typed ? `your question, ${previous}the newest text and matching parts of ${range}` :
    `the newest text that fits from ${range}`;
  const fallback = typed ? " The whole range goes if it fits. With no matches, Ask samples it." : "";
  const info = `Sends Claude ${call}${notes}.${fallback} The filter can miss details.`;
  const waiting = !status.live?.lines?.length;
  setText("ask-info", cardsView.hidden ? "Cards hidden." : reason ||
    (waiting ? "Waiting for live text. " : "") + info);
}

const cardProgress = {
  filter: "Taking out names on this computer ...",
  claude: "Waiting for Claude ...",
};

function showCards(list, choice) {
  const off = choice === "off";
  if (off || cardsView.hidden) {
    clearWeb();
    question.value = "";
    list = [];
  } else {
    const phase = recording.status.card_phase;
    if (cardProgress[phase]) setText("cards-message", cardProgress[phase]);
    else if (Object.values(cardProgress).includes(byId("cards-message").textContent)) setText("cards-message", "");
  }
  if (cardsView.follow && !list.some(card => card.id === cardsView.follow)) {
    follow(null);
  }
  updateAsk();
  const now = JSON.stringify(list.map(card => card.id));
  if (now === cardsView.shown) return;
  cardsView.shown = now;
  setText("cards-hide", cardsView.hidden ? "Show cards" : "Hide cards");
  const area = byId("cards-list");
  if (!list.length) {
    area.replaceChildren();
    return;
  }
  // Keep the actual nodes, including open disclosures, focus and the reader's place.
  const first = area.firstElementChild;
  const reading = first && (area.scrollTop > 2 || area.contains(document.activeElement));
  const top = first?.offsetTop;
  const keep = new Set(list.map(card => card.id));
  for (const node of [...area.children]) if (!keep.has(node.dataset.id)) node.remove();
  for (const card of [...list].reverse()) {
    if ([...area.children].some(node => node.dataset.id === card.id)) continue;
    const node = cardNode(card);
    node.dataset.id = card.id;
    area.prepend(node);
  }
  if (reading && first.isConnected) area.scrollTop += first.offsetTop - top;
  else area.scrollTop = 0;
}

async function ask() {
  if (byId("live-help-ask").disabled) return;
  const value = question.value;
  const parent = cardsView.follow;
  const answer = await cardAction("/api/live-help/ask", {
    question: value, span: span.value, follow: parent, revision: recording.status.help_revision,
    generation: pack.searching ? pack.generation : null,
    ticked: pack.where === "everything" ? tickedPassages() : [],
  });
  if (answer && question.value === value && parent === cardsView.follow) {
    question.value = "";
    follow(null);
  }
}
question.addEventListener("input", () => {
  if (byId("cards-message").textContent === "Card ready.") setText("cards-message", "");
  updateAsk();
});
span.addEventListener("change", () => { cardsView.range = span.value; updateAsk(); });
question.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!event.repeat) return ask();
  }
});
document.addEventListener("keydown", event => {
  if (event.key !== "/" || event.ctrlKey || event.altKey || event.metaKey ||
      event.target.matches("input, textarea, select, [contenteditable]") ||
      question.disabled || !question.getClientRects().length) return;
  event.preventDefault();
  question.focus();
});
byId("follow-clear").addEventListener("click", () => follow(null));
byId("live-help-ask").addEventListener("click", ask);

function cardNode(card) {
  const time = card.at ? localTime(card.at) + " · " : "";
  if (card.kind === "web") {
    return el("div", { class: "card-item" },
      el("p", { class: "meta", text: `${time}Web: ${card.words} · ${card.seconds} s` }),
      el("details", {}, el("summary", { text: "What was sent" }),
        el("p", { text: card.private_confirmed ? "Private words sent as confirmed" : namesLabel(card.remove_names) }),
        el("pre", { class: "sent", text: card.sent })),
      ...(card.results.length ? card.results.map((r) => el("p", {},
        el("strong", { text: r.title || r.url }), el("br"),
        el("a", { href: r.url, rel: "noopener noreferrer", target: "_blank", text: r.url + " (opens in your browser)" }),
        el("span", { class: "meta", text: r.date ? ` · ${r.date}` : "" }), el("br"),
        el("span", { text: r.line }))) : [el("p", { text: "No results." })]));
  }
  return el("div", { class: "card-item" },
    el("p", {}, el("strong", { text: card.asked || "From the call" })),
    card.coverage ? el("p", { class: "meta", text: card.coverage }) : null,
    card.limited_from != null ? el("p", { class: "meta",
      text: `Only the newest part fit. Call text starts at ${clock(card.limited_from)}.` }) : null,
    ...card.points.map((point) => el("p", {}, el("span", { text: `• ${point.text} ` }),
      el("span", { class: "meta", text: point.no_source ? "(no source)"
        : `(${point.sources.map((s) => `${s.title}, ${s.source} · ${s.where}, ${s.changed || "no date"}`).join("; ")})` }))),
    card.sent ? el("details", {}, el("summary", { text: "What was sent" }),
      el("p", { text: namesLabel(card.remove_names) }),
      el("pre", { class: "sent", text: card.sent })) : null,
    el("button", { type: "button", text: "Ask about this", on: { click: () => follow(card) } }),
    el("p", { class: "meta", text: `${time}${card.seconds} s${card.held ? ` · ${card.held} passages not sent: their client does not allow it` : ""}` }));
}

/** One request for this recording; an answer that arrives for an earlier one is dropped. */
async function cardAction(path, body) {
  if (cardsView.asking) return null;
  const { job, revision } = cardsView;
  cardsView.asking = true;
  byId("live-help-ask").disabled = byId("web-start").disabled = true;
  byId("cards-message").textContent = "";
  try {
    const answer = await api(path, { ...body, job_id: job });
    if (revision !== cardsView.revision || job !== cardsView.job) return null;
    byId("cards-message").textContent = answer.kind ? "Card ready." : "";
    return answer; // Hide stays as the user left it
  } catch (error) {
    if (revision === cardsView.revision && job === cardsView.job) byId("cards-message").textContent = error.message;
    return null;
  } finally {
    cardsView.asking = false;
    updateAsk();
  }
}

function tickedPassages() {
  return [...byId("package-found").querySelectorAll("input.tick:checked")]
    .map((box) => [box.dataset.document, Number(box.dataset.passage)]);
}

byId("web-start").addEventListener("click", async () => {
  const { job, revision } = cardsView;
  try {
    const proposal = await api("/api/live-help/web-words", { job_id: job });
    if (revision !== cardsView.revision || job !== cardsView.job || (recording.status.live_help?.choice || "off") === "off") return;
    cardsView.webRevision = proposal.revision;
    byId("web-words").value = proposal.words;
    byId("web-form").hidden = false;
    cardsView.confirm = null;
    byId("cards-message").textContent = proposal.removed ? `${proposal.removed} private words were taken out.` : "";
  } catch (error) {
    if (revision === cardsView.revision && job === cardsView.job) byId("cards-message").textContent = error.message;
  }
});
// A confirmation holds for exactly the words it was given for: any edit drops it.
byId("web-words").addEventListener("input", () => { cardsView.confirm = null; });
byId("web-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const words = byId("web-words").value;
  const confirm = cardsView.confirm?.words === words ? cardsView.confirm.token : "";
  cardsView.confirm = null;
  const answer = await cardAction("/api/live-help/web", { words, confirm, revision: cardsView.webRevision });
  if (!answer) return;
  if (answer.private) {
    if (byId("web-words").value !== words) return; // edited meanwhile: no confirmation
    cardsView.confirm = { token: answer.confirm, words };
    byId("cards-message").textContent = `These words count as private: ${answer.private.join(", ")}. Press "Search the web" again to send them anyway.`;
    return;
  }
  byId("web-form").hidden = true;
  byId("web-words").value = "";
});
byId("web-cancel").addEventListener("click", clearWeb);
byId("cards-hide").addEventListener("click", () => {
  // Empties the cards at once, for example before sharing the screen.
  cardsView.hidden = !cardsView.hidden;
  cardsView.shown = "";
  showCards(recording.status.cards || [], recording.status.live_help?.choice || "off");
});

/** The draft transcript, when it is switched on. Text goes in as text, never as markup. */
function showLive(live) {
  const visible = Boolean(live && !recording.liveHidden);
  byId("live").hidden = !visible;
  const lines = byId("live-lines");
  const button = byId("live-hide");
  button.disabled = !live;
  button.setAttribute("aria-expanded", String(visible));
  const state = !live ? "off" : live.problem || (live.pass_seconds === null ? "starting" : "running");
  setText("live-hide", "Live text: " + state + (visible ? " · Hide" : ""));
  if (!visible) {
    lines.replaceChildren();
    byId("live-behind").textContent = "";
    return;
  }
  const skipped = live.skipped ? `, ${live.skipped} s too fast to follow` : "";
  byId("live-behind").textContent = live.problem || (live.pass_seconds === null
    ? "starting" : `${live.behind} s behind${skipped}`);
  lines.replaceChildren(...live.lines.map((line) => {
    const row = document.createElement("p");
    row.className = `live-line ${line.side}`;
    const who = document.createElement("strong");
    who.textContent = line.side === "microphone" ? "You: " : "Them: ";
    row.append(who, document.createTextNode(line.text));
    return row;
  }));
  lines.scrollTop = lines.scrollHeight;
}

function recordingWarning(status) {
  const lines = [recording.problem, status.message].filter(Boolean);
  if (status.low_space) lines.push("Disk space is low. Free up space or stop and save.");
  if (status.overflows) lines.push("Some sound was lost. Close other programs if you can.");
  if (status.waiting_seconds != null && status.state !== "saving") {
    lines.push("Nothing is being recorded. Choose a device or recording will stop and save.");
  }
  if (status.waiting_seconds == null && status.state === "recording") {
    if (status.lost.length) lines.push("A sound device stopped. Choose another one.");
    else if (status.silent.length) lines.push(status.silent.includes("microphone")
      ? "Silent microphone. Check for mute." : "Silent speakers. Check your output.");
  }
  return lines.join(" ");
}

/**
 * Tells the program that this page is alive. Sent when a status line arrives, not by a
 * timer: browsers slow timers down behind another window, but a frozen page is silent.
 * Also while nothing is recorded: a recording can only be started from a living page.
 */
function answer() {
  if (Date.now() - recording.answeredAt < ANSWER_MS) return;
  recording.answeredAt = Date.now();
  api("/api/recorder/answer", {}).catch(() => {});
}

/**
 * Follows the recorder through one connection that stays open. Without any page that
 * is connected and answers, a recording is stopped and saved.
 */
async function followRecorder() {
  for (;;) {

    askForRecording();
    try {
      const response = await fetch("/api/recorder");
      if (response.status === 401) { location.replace("/sign-in"); return; }
      if (response.status === 403) return; // another device: this computer's sound is not for it
      if (!response.ok) throw new Refused("");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (rest + value).split("\n");
        rest = lines.pop();
        if (lines.length) showRecording(JSON.parse(lines[lines.length - 1]));
        answer();
      }
    } catch { /* retry below */ }
    setText("start-notice", "");
    askForRecording();
    if (RUNNING.includes(recording.status.state)) {
      recording.disconnected = true;
      showBar(recording.status, recording.status);
      updateAsk();
    }
    await new Promise(resolve => { recording.reconnect = resolve; setTimeout(resolve, 1000); });
    recording.reconnect = null;
  }
}

// ----- the list --------------------------------------------------------------------

function showList(data) {
  if (!shownList && !data.jobs.length) byId("ask").open = true;
  shownList = true;
  byId("jobs").replaceChildren(...data.jobs.map((job) => el("li", {},
    el("a", { href: `#${job.job_id}` },
      el("strong", { text: title(job) }),
      el("span", { class: "meta", text: `${when(job)} · ` }),
      stateLine(job)))));
  byId("empty").hidden = data.jobs.length > 0;
  // Not a mistake, so it is said quietly, with the way to the switch (controls.js).
  byId("stored-only").hidden = data.transcription_enabled;
  // Which switches are on is no mistake either: said in the same quiet way, not in the banner.
  byId("switch-state").textContent = `Final transcription is ${data.transcription_enabled ? "on" : "off"}. Live draft text is ${data.live_enabled ? "on" : "off"}.`;
  const notices = [];
  if (data.damaged.length) {
    notices.push(`${data.damaged.length} recording(s) have a damaged record. "lca status" names them.`);
  }
  byId("notice").textContent = notices.join(" ");
  byId("notice").hidden = notices.length === 0;
}

// ----- one recording ------------------------------------------------------------------

const STAGE_NAMES = { transcription: "Transcription", analysis: "Summary", note: "Draft note" };

function showDetail(job) {
  const message = el("p", { id: "detail-error", class: "message error", role: "alert" });
  const act = (work) => async () => {
    message.textContent = "";
    try { await work(); await refresh(true); } catch (error) {
      if (error.status === 409 && location.hash === "#" + job.job_id) {
        shown = "";
        for (const control of byId("detail").querySelectorAll(".approval input, .approval button")) {
          control.disabled = true;
        }
        await refresh(true);
        const current = byId("detail-error");
        if (current && location.hash === "#" + job.job_id) current.textContent = error.message;
      } else message.textContent = error.message;
    }
  };
  byId("detail").replaceChildren(...[
    el("p", {}, el("a", { href: "#", text: "← All recordings" })),
    el("h1", { text: title(job) }),
    el("p", {}, el("span", { class: "meta", text: `${when(job)} · ` }), stateLine(job)),
    message,
    ...(job.confirmed && !job.held_destination ? [] : [confirmCard(job, act)]),
    playerCard(job),
    ...results(job, act),
    consentCard(job, act),
  ].filter(Boolean));
}

function confirmCard(job, act) {
  if (job.consent === "deleted") return null;
  const button = el("button", { class: "primary", type: "button", disabled: true, text: "Confirm" });
  // Only the second computer or the notes folder is open: the summary and live help keep their answers.
  const onlyDestinations = Boolean(job.confirmed) && job.held_destination !== "analysis";
  const question = consentQuestion("confirm", "Did everyone agree to this recording?",
    () => { button.disabled = false; }, job.remove_names !== false, !onlyDestinations);
  button.addEventListener("click", act(() => api(`/api/jobs/${job.job_id}/consent`,
    { state: question.answer(), remark: question.remark(), destinations: job.destinations, ...(onlyDestinations ? { destinations_only: true }
      : { summary: question.summary(), summary_remove_names: question.remove }) })));
  return el("div", { class: "card approval" }, question.node,
    el("p", { class: "hint", text: "If settings changed, restart first. Check the destinations before confirming. The recording stays here while you decide." }), button);
}

function playerCard(job) {
  if (job.status === "recording" || !job.confirmed) return null;
  const marked = new Set();
  function mark({target}) {
    const list = byId("transcript");
    if (!list || target !== byId("player")) return;
    if (target.currentTime >= target.sampleEnd) {
      target.sampleEnd = undefined;
      target.pause();
    }
    job.segments.forEach(({start, end}, index) => {
      const now = !target.paused && start <= target.currentTime && target.currentTime < end;
      if (now === marked.has(index)) return;
      list.children[index].classList.toggle("playing", now);
      if (now) marked.add(index);
      else marked.delete(index);
    });
  }
  return el("audio", { id: "player", controls: true, preload: "metadata",
    on: { play: mark, pause: mark, timeupdate: mark, ended: mark },
    src: `/api/jobs/${job.job_id}/audio` });
}

const DRAG_PIXELS = 5; // a hand moves a little during an ordinary click

function transcriptLine(segment) {
  const seek = () => playFrom(segment.start);
  const selected = () => window.getSelection()?.isCollapsed === false;
  let down = null;
  let undo = null;
  return el("li", {},
    el("button", { type: "button", text: clock(segment.start), title: "Play from here",
      on: { click: seek } }),
    el("span", { text: segment.text, on: {
      // A tap sends this too, right before its click. The browser drops an old selection in between.
      mousedown(event) { down = { x: event.clientX, y: event.clientY, selected: selected() }; },
      click(event) {
        const dragged = down && Math.hypot(event.clientX - down.x, event.clientY - down.y) > DRAG_PIXELS;
        const kept = down?.selected || selected();
        down = null;
        if (event.detail > 1) { // a double click selects a word: take back what its first click did
          undo?.();
          undo = null;
          return;
        }
        undo = null; // only for the click right before a second one
        if (dragged || kept) return;
        const player = byId("player");
        const { currentTime, paused } = player;
        undo = () => {
          player.currentTime = currentTime;
          if (paused) player.pause();
        };
        seek();
      },
    } }));
}

function voiceFields(job, items) {
  if (!job.voices?.length) return null;
  const rows = job.voices.map((voice) => {
    const { speaker, seconds, sample } = voice;
    const label = `Speaker ${speaker + 1}`;
    function apply() {
      job.segments.forEach((segment, i) => {
        if (segment.speaker !== speaker) return;
        const words = segment.text.slice(label.length);
        items[i].children[1].textContent = (voice.name || label) + words;
      });
    }
    apply();
    const status = el("small", { role: "alert" });
    const field = el("input", { type: "text", class: "speaker-name", placeholder: label,
      "aria-label": label, maxlength: 60, value: voice.name, autocomplete: "off", spellcheck: "false",
      disabled: job.activity === "working" });
    field.addEventListener("blur", async () => {
      if (voice.name === field.value) return;
      status.textContent = "";
      field.disabled = true;
      try {
        await api(`/api/jobs/${job.job_id}/speaker`, {
          revision: job.transcript_revision, speaker, name: field.value,
        });
        voice.name = field.value = field.value.trim();
        apply();
        if (field.isConnected && shown.startsWith(job.job_id)) shown = job.job_id + JSON.stringify(job);
      } catch (error) {
        field.value = voice.name;
        status.textContent = error.message;
      } finally {
        field.disabled = false;
      }
    });
    return el("div", { class: "voice-row" }, field, el("small", { text: clock(Math.round(seconds)) }),
      el("button", { type: "button", text: sample ? "Play voice" : "No solo turn",
        "aria-label": sample ? `Play ${label}` : `No solo turn for ${label}`,
        disabled: !sample, on: { click: () => playFrom(...sample) } }), status);
  });
  return el("div", {}, ...rows, el("p", { class: "hint",
    text: "If one person got two numbers, give both the same name. Names stay with this recording." }),
  el("p", { class: "hint",
    text: "Unreliable when several people talk over each other: lines can then show the wrong person. Play a line to check who said it." }));
}

function results(job, act) {
  const parts = [];
  if (job.problem) {
    parts.push(el("p", { class: "card error", text: `Not processed: ${job.problem}. It is tried again when the program starts; "lca process" shows the details.` }));
  }
  for (const [name, label] of Object.entries(STAGE_NAMES)) {
    const stage = job.stages[name];
    if (stage.status !== "failed") continue;
    parts.push(el("div", { class: "card" },
      !serverFailure(stage) && el("p", { class: "error", text: `${label} failed: ${stage.error || "unknown reason"}` }),
      el("button", { type: "button", text: "Try again",
        on: { click: act(() => api(`/api/jobs/${job.job_id}/retry`, { stage: name })) } })));
  }
  if (job.analysis) {
    parts.push(el("section", {}, el("h2", { text: "Summary" }), el("p", { class: "analysis", text: job.analysis })));
  }
  const silent = job.stages.transcription.status === "done" && !job.segments.length;
  if (job.confirmed && !silent && (job.summaries_by || job.analysis)) parts.push(summaryCard(job, act));
  if (job.speaker_notice) parts.push(el("p", { class: "hint", text: job.speaker_notice }));
  if (job.segments.length) {
    const items = job.segments.map(transcriptLine);
    parts.push(el("section", {}, el("h2", { text: "Transcript" }), voiceFields(job, items),
      el("ol", { id: "transcript", class: "transcript" }, ...items)));
  } else if (job.stages.transcription.status === "done") {
    parts.push(el("p", { class: "hint", text: "No speech was found in this recording." }));
  }
  return parts;
}

function summaryCard(job, act) {
  const by = job.summary_provider || (job.sent ? "the previous service" : job.summaries_by || "the service");
  const on = job.summary_allowed && job.held_destination !== "analysis" && job.stages.analysis.status !== "skipped";
  const change = (allowed) => act(async () => {
    if (!allowed && job.sent !== null
      && !confirm(`Remove the summary? The text that ${by} already got cannot be taken back.`)) return;
    tellResult(await api(`/api/jobs/${job.job_id}/summary`, {
      allowed, destinations: job.destinations, summary_remove_names: job.remove_names !== false,
    }));
  });
  return el("section", { class: on ? "card" : "card approval" },
    el("p", { class: "hint", text: on
      ? `${by} may write a summary of this recording. It gets the text. Contact details are filtered, but some can be missed. ${namesLabel(job.summary_remove_names)}`
      : "No summary is written of this recording." }),
    !on && job.summaries_by && el("p", { text: namesLabel(job.remove_names) }),
    job.sent !== null && el("details", {},
      el("summary", { text: `What ${by} was given` }),
      el("p", { text: namesLabel(job.sent_remove_names) }), el("p", { class: "sent", text: job.sent })),
    on && el("button", { type: "button", text: job.sent === null ? "No summary for this one" : "Remove the summary", on: { click: change(false) } }),
    !on && job.summaries_by && el("button", { type: "button", text: `Let ${job.summaries_by} write a summary`, on: { click: change(true) } }));
}

function playFrom(seconds, end) {
  const player = byId("player");
  player.sampleEnd = end;
  player.currentTime = seconds;
  player.play().catch(() => {});
}

function consentCard(job, act) {
  if (job.consent === "deleted") {
    return el("p", { class: "hint", text: "The rest is removed as soon as the program lets go of it." });
  }
  const lines = [CONSENT[job.consent] || "Not confirmed"];
  if (job.consent_at) lines.push(dateFormat.format(new Date(job.consent_at)));
  if (job.remark) lines.push(job.remark);
  const withdraw = act(async () => {
    if (!confirm("Withdraw consent? Processing stops, and the transcript and summary are removed. The audio stays until you delete it.")) return;
    tellResult(await api(`/api/jobs/${job.job_id}/withdraw`, {}));
  });
  const remove = act(async () => {
    if (!confirm("Delete this recording for good, with its transcript and summary?")) return;
    const answer = await api(`/api/jobs/${job.job_id}/delete`, {});
    tellResult(answer);
    location.hash = "";
  });
  return el("section", { class: "card" },
    el("h2", { text: "Consent" }),
    el("p", { text: lines.join(" · ") }),
    ...job.messages.map((text) => el("p", { class: "hint", text: readableTime(text) })),
    el("div", { class: "actions" },
      job.confirmed && el("button", { type: "button", text: "Withdraw consent", on: { click: withdraw } }),
      el("button", { type: "button", class: "danger", text: "Delete recording", on: { click: remove } })));
}

function tellResult(answer) {
  const lines = [];
  if (!answer.finished) {
    lines.push("Not everything could be removed yet, for example because a file is open in another program. It is not used any more, and the rest is removed when this program starts again.");
  }
  if (answer.kept_note) lines.push(`A note about it is still in your vault:\n${answer.kept_note}`);
  if (lines.length) alert(lines.join("\n\n"));
}

// ----- keeping the page up to date ---------------------------------------------------------

let shown = "";
let shownList = false;

/** An answer that is being given on the open recording, which a redraw would erase. */
const answering = () => Boolean(byId("detail").querySelector("input[type=radio]:checked, .summary-choice:checked"))
  || Boolean(byId("confirm-remark")?.value);

/** An open or unknown package hides the recordings, but a new one can still be started. */
const recordingsHidden = () => ["package-on", "package-unknown"].some((name) => document.body.classList.contains(name));

async function refresh(force = false) {
  const hidden = recordingsHidden();
  // The overview then, whatever the address says: it brings the destinations a start needs.
  const wanted = () => (recordingsHidden() ? "" : location.hash.slice(1));
  const jobId = wanted();
  let data;
  try {
    data = await api(jobId ? `/api/jobs/${jobId}` : "/api/jobs");
  } catch (error) {
    if (jobId && !byId("offline").hidden) return;
    if (jobId) location.hash = "";
    return;
  }
  if (wanted() !== jobId || recordingsHidden() !== hidden) return; // moved on while waiting
  // Redrawn only when something changed: a redraw would stop the player and
  // clear an answer that is being given.
  const now = jobId + JSON.stringify(data);
  if (now === shown) return;
  if (!force && jobId && shown.startsWith(jobId) && (answering()
      || (data.confirmed && document.activeElement?.matches?.(".speaker-name")))) return;
  shown = now;
  setSummariesBy(data.summaries_by);
  if (!jobId) defaultRemove = data.remove_names !== false;
  if (!jobId && !recording.status.name_choices) showWords("summary", defaultRemove);
  const remote = data.audio_destination !== "local";
  byId("audio-en").textContent = remote ? `I will send the whole recording to my second computer (${data.audio_destination}) for transcription.` : "The recording stays with me.";
  byId("audio-de").textContent = remote ? `Ich sende die ganze Aufnahme zum Abschreiben an meinen zweiten Computer (${data.audio_destination}).` : "Die Aufnahme bleibt bei mir.";
  destinationText = (data.audio_destination === "local" ? "" :
    `The complete recording goes to the second computer (${data.audio_destination}) for transcription. `) +
    (data.writes_notes ? "A full transcript goes to the configured notes folder. Check the folder in Settings." : "");
  for (const node of document.querySelectorAll(".destinations")) node.textContent = destinationText;
  byId("overview").hidden = Boolean(jobId);
  byId("detail").hidden = !jobId;
  if (jobId) {
    showDetail(data);
  } else {
    const changed = overviewDestinations !== data.destinations;
    const reason = overviewDestinations ? "A destination changed, so please answer again." : "";
    overviewDestinations = data.destinations;
    if (add.file && (changed || add.question.remove !== defaultRemove)) {
      chooseFile();
      if (changed) say(reason);
    }
    if (changed && recording.status.state === "idle") {
      askForRecording();
      if (reason) setText("record-message", reason);
    }
    byId("detail").replaceChildren(); // also stops its player
    showList(data);
  }
}

// ----- live help: the package for a call --------------------------------------

const PACKING_MS = 1000;
const pack = { shown: "", timer: 0, generation: null, searches: 0, asked: 0, excluded: new Set(), where: "package" };
let packageChanges = 0;
const OPEN_STAGES = ["packing", "review", "searching"];

/** Forget the results on screen, and any search still on its way. */
function clearResults() {
  pack.searches += 1;
  byId("package-found").replaceChildren();
  byId("package-message").textContent = "";
}

/** Forget the words too. */
function clearSearch() {
  clearResults();
  byId("package-words").value = "";
}

function concealOtherClients() {
  byId("player")?.pause();
  byId("detail").replaceChildren();
  byId("detail").hidden = true;
  byId("overview").hidden = false;
  if (byId("settings").open) byId("settings").close();
  byId("set-inbox").value = "";
  byId("set-terms").value = "";
  byId("settings-file").textContent = "";
  shown = "";
}

function unknownPackage() {
  document.body.classList.add("package-unknown");
  concealOtherClients();
  clearSearch();
  pack.shown = "";
  byId("package").hidden = true;
}

async function loadPackage() {
  const asked = ++pack.asked;
  const hidden = recordingsHidden();
  try {
    await readPackage(asked);
  } finally {
    if (hidden !== recordingsHidden()) refresh(); // the other view, without waiting for the next look
  }
}

async function readPackage(asked) {
  let state;
  try {
    state = await api("/api/live-help");
    if (!["settings", "pick", ...OPEN_STAGES].includes(state.stage)) throw new Refused("");
  } catch (error) {
    if (asked !== pack.asked) return;
    if ((error.status === 403 && error.message.startsWith("recording and live help are controlled")) || (error.status === 404 && error.message.startsWith("live help is switched off"))) {
      byId("package").hidden = true;
      delete byId("package").dataset.changing;
      document.body.classList.remove("package-unknown", "package-on", "live-help");
    } else {
      unknownPackage();
    }
    return;
  }
  if (asked !== pack.asked) return; // a newer answer was asked for: this one is out of date
  document.body.classList.remove("package-unknown");
  document.body.classList.add("live-help"); // live help is switched on and this is the computer
  byId("package").hidden = false;
  clearTimeout(pack.timer);
  if (state.everything?.stage === "reading" || (state.addition && !state.addition.documents)) pack.timer = setTimeout(loadPackage, PACKING_MS);
  // Recordings are hidden while a package is open: their names can name other clients.
  document.body.classList.toggle("package-on", OPEN_STAGES.includes(state.stage));
  if (OPEN_STAGES.includes(state.stage)) concealOtherClients();
  byId("package").dataset.changing = state.stage === "packing" || state.stage === "review"
    || state.addition || state.everything?.stage === "reading" ? "1" : "";
  pack.searching = state.stage === "searching";
  const generation = state.generation ?? null;
  if (generation !== pack.generation) {
    pack.generation = generation; // another package, or none: nothing of the old one stays
    pack.excluded = new Set((state.documents || []).filter((d) => !d.chosen).map((d) => d.id));
    pack.where = "package";
    pack.shown = "";
    clearSearch();
  }
  if (state.stage === "packing") pack.timer = setTimeout(loadPackage, PACKING_MS);
  const now = JSON.stringify(state);
  if (now === pack.shown) return; // a redraw would undo ticks and choices being made
  pack.shown = now;
  showPackage(state);
  if (cardsView.job) updateAsk();
}

function packageAction(path, body) {
  packageChanges++;
  byId("package").dataset.pending = "1";
  if (path === "/api/live-help/pack") { pack.asked++; unknownPackage(); }
  return api(path, body).then((state) => { pack.shown = ""; byId("package-message").textContent = ""; return state; })
    .catch((error) => { byId("package-message").textContent = error.message; throw error; })
    .finally(async () => {
      try { await loadPackage(); }
      finally { if (--packageChanges === 0) delete byId("package").dataset.pending; }
    });
}

function showPackage(state) {
  const body = byId("package-body");
  const cancelling = document.activeElement?.id === "cancel-reading";
  byId("package-search").hidden = state.stage !== "searching";
  if (state.stage !== "searching") { byId("package-found").replaceChildren(); byId("package-words").value = ""; }
  else showEverything(state.everything);
  if (state.stage === "settings") {
    body.replaceChildren(el("p", { class: "error", text: state.problem }));
  } else if (state.stage === "pick") {
    body.replaceChildren(...pickPackage(state));
  } else if (state.stage === "packing") {
    body.replaceChildren(el("p", { role: "status", text: `Packing for ${state.client}: ${state.count} entries checked.` }), endButton("Cancel"));
  } else {
    body.replaceChildren(...(state.stage === "searching" ? contextChanges(state) : []), ...reviewPackage(state));
  }
  if (cancelling) byId("cancel-reading")?.focus({ preventScroll: true });
}

const contextRoute = "/api/live-help/context";
function contextAction(state, action, data) {
  return packageAction(contextRoute, { action, client: state.client, generation: state.generation, ...data })
    .catch(() => {});
}

function contextPicker(state, picked = () => []) {
  const panel = el("div", { class: "context-picker" });
  const duration = el("select", { "aria-label": "Keep this choice" },
    el("option", { value: "once", text: "For this call only" }),
    el("option", { value: "keep", text: state.client === "mine" ? "Keep for my calls" : "Keep for this client" }));
  const paths = el("textarea", { rows: 2, autocomplete: "off", spellcheck: "false",
    "aria-label": "Full paths, one per line", placeholder: "Full paths, one per line" });
  const status = el("p", { role: "status", class: "hint" });
  async function pick(kind) {
    const client = state.client, generation = state.generation;
    const keep = duration.value === "keep", sources = picked();
    const data = { action: "pick", client, generation, kind };
    if (!state.picker) data.paths = paths.value.split("\n").filter(Boolean);
    if (data.paths && !data.paths.length) { paths.focus(); return; }
    panel.inert = true;
    try {
      const answer = await api(contextRoute, data);
      if (!panel.isConnected || pack.generation !== generation || document.hidden) return;
      if (!answer.token) { status.textContent = "Nothing chosen."; return; }
      paths.value = "";
      if (!state.stage) { pack.asked++; unknownPackage(); }
      await contextAction(state, "read", { token: answer.token, keep, sources });
    } catch (error) {
      status.textContent = error.message;
    } finally { panel.inert = false; }
  }
  const verb = state.stage ? "Add" : "Choose";
  const button = (kind, label) => el("button", { type: "button", text: verb + label, on: { click: () => pick(kind) } });
  if (!state.picker) panel.append(paths);
  panel.append(el("div", { class: "actions" }, duration, button("folder", " folder"), button("file", " files")),
    el("p", { class: "hint", text: state.send ? "Ask may send allowed passages to Claude." : "Ask can’t send this client’s passages." }),
    el("p", { class: "hint", text: "Reading cloud-only files downloads them." }), status);
  return panel;
}

function contextChanges(state) {
  const lines = [];
  const pending = state.addition;
  if (pending) {
    if (pack.pending !== pending.id) {
      pack.pending = pending.id;
      pack.unticked = new Set();
    }
    const actions = el("div", { class: "actions" });
    if (pending.documents) {
      lines.push(...reviewPackage(pending, true));
      actions.append(el("button", { type: "button", class: "primary", text: "Use", disabled: !pending.documents.length,
        on: { click: () => contextAction(state, "use", { id: pending.id, excluded: [...pack.unticked] }) } }));
    } else {
      lines.push(el("p", { role: "status", text: `Reading… ${pending.count} checked.` }));
    }
    actions.append(el("button", { type: "button", id: "cancel-reading", text: "Cancel",
      on: { click: () => contextAction(state, "cancel", { id: pending.id }) } }));
    lines.push(actions);
  } else lines.push(contextPicker(state));
  for (const [id, kept] of Object.entries(state.manual)) {
    const item = state.documents.find(d => d.source === id);
    const label = item ? item.where : id;
    lines.push(el("div", { class: "actions" },
      el("span", { text: `${id} · ${label} · ${kept ? "Kept" : "This call only"}` }),
      el("button", { type: "button", class: "quiet", text: "Remove from call", "aria-label": "Remove " + id + " from call",
        on: { click: () => contextAction(state, "remove", { id }) } }),
      el("span", { class: "hint", text: "The files stay where they are." })));
  }
  return lines;
}

function pickPackage(state) {
  const client = el("select", { id: "package-client" },
    el("option", { value: "", text: "Choose" }),
    ...state.clients.map((id) => el("option", { value: id, text: id === "mine" ? "My own call (no client)" : id })));
  const list = el("div", { id: "package-sources" });
  client.addEventListener("change", async () => {
    list.replaceChildren();
    if (!client.value) return;
    const answer = await api("/api/live-help/sources", { client: client.value })
      .catch((error) => { byId("package-message").textContent = error.message; });
    if (!answer || client.value !== answer.client) return;
    list.replaceChildren(...[...answer.sources.map((source) => el("label", { class: "choice" },
      el("input", { type: "checkbox", value: source.id }),
      el("span", { text: `${source.name} (${source.kind === "tracker" ? "tickets" : source.kind}${source.mine ? ", yours" : ""}) · ${source.send ? "Ask may send" : "Search only"}` }))),
    answer.sources.length ? null : el("p", { class: "hint", text: "No source belongs to this client yet." }),
    answer.unlabelled ? el("p", { class: "hint", text: `${answer.unlabelled} sources have no client label and stay out until they get one.` }) : null,
    el("button", { type: "button", class: "primary", text: "Pack", on: { click: () => {
      const picked = [...list.querySelectorAll("input:checked")].map((box) => box.value);
      packageAction("/api/live-help/pack", { client: client.value, sources: picked, generation: state.generation }).catch(() => {});
    } } }),
    contextPicker({ ...answer, generation: state.generation },
      () => [...list.querySelectorAll("input:checked")].map(box => box.value))].filter(Boolean));
  });
  return [state.ended ? el("p", { class: "hint", text: state.ended }) : null,
    el("label", { class: "remark" }, el("span", { text: "Who is the call with?" }), client), list].filter(Boolean);
}

const REASONS = (counts) => Object.entries(counts).map(([reason, count]) => {
  if (reason === "This PDF has no text, probably a scan.") {
    return count === 1 ? reason.slice(0, -1) : `${count} PDFs have no text, probably scans`;
  }
  if (reason === "This PDF has hidden layers.") {
    return count === 1 ? reason.slice(0, -1) : `${count} PDFs have hidden layers`;
  }
  return `${count} ${reason}`;
}).join(", ");

function missingText({missing_pages: pages, missing_results: cells}) {
  const pdf = pages ? ` · PDF pages that could not be read: ${pages}` : "";
  const excel = cells ? `. ${cells} formula ${cells === 1 ? "cell has" : "cells have"} no saved result` : "";
  return pdf + excel;
}

function reviewPackage(state, adding = false) {
  const excluded = adding ? pack.unticked : pack.excluded;
  const searching = state.stage === "searching";
  // While reviewing, the ticks live in this page only and go with Start, so no answer that
  // arrives late can undo one.
  const isChosen = (d) => (searching ? d.chosen : !excluded.has(d.id));
  const counted = el("p", {});
  const count = () => {
    const chosen = state.documents.filter(isChosen).length;
    counted.textContent = `${state.client === "mine" ? "Your own call" : `Call with ${state.client}`}: ${chosen} of ${state.documents.length} pages and tickets ${searching ? "are searchable" : "ticked"}.`;
  };
  count();
  const lines = [];
  if (state.limit) lines.push(el("p", { role: "status", text: state.limit }));
  const reasons = REASONS(state.held_reasons)
    .replaceAll("not a text file", "not a supported format")
    .replaceAll("looked like a password or key", "look like they contain passwords or keys")
    .replaceAll("another client's", "mention another client");
  const unit = state.documents.some(d => d.ticket) ? "pages and tickets" : state.documents.length === 1 ? "file" : "files";
  if (!searching) lines.push(el("p", { role: "status", text: state.documents.length + " " + unit + " can be used."
    + (state.held_whole ? " " + state.held_whole + " can’t: " + reasons + "." : "") }));
  else if (reasons) lines.push(el("p", { class: "hint", text: "Held back — " + reasons }));
  lines.push(counted);
  if (state.held_passages) lines.push(el("p", { class: "hint", text: `Passages held back inside pages: ${REASONS(state.passage_reasons)}.` }));
  for (const problem of state.problems) lines.push(el("p", { class: "error", text: problem }));
  const rows = state.documents.map((d) => el("tr", {},
    el("td", {}, el("input", { type: "checkbox", value: d.id, checked: isChosen(d), disabled: searching,
      "aria-label": `Use ${d.title}`, on: { change: (event) => {
        if (event.target.checked) excluded.delete(d.id); else excluded.add(d.id);
        count();
      } } })),
    el("td", {}, el("strong", { text: d.title }),
      el("span", { class: "meta where", text: `${d.source} · ${d.where}` }),
      el("span", { class: "meta", text: `${d.changed || "no date"} · ${d.passages} passages${d.held_passages ? `, ${d.held_passages} held back` : ""}${missingText(d)}.` }))));
  const table = el("div", { class: "scroll" }, el("table", { id: adding ? "addition-documents" : "package-documents" },
    el("thead", {}, el("tr", {}, el("th", { text: "Use" }), el("th", { text: "Page or ticket" }))),
    el("tbody", {}, ...rows)));
  // During the call the search comes first; the list folds away.
  lines.push(searching ? el("details", {}, el("summary", { text: "Show the pages and tickets" }), table) : table);
  if (adding || (!searching && Object.keys(state.manual || {}).length)) {
    const keep = state.keep || Object.values(state.manual || {}).some(Boolean);
    lines.push(el("p", { class: "hint", text: (keep ? "Keep for future calls. " : "For this call only. ")
      + (state.send ? "Ask may send allowed passages." : "Search only.") }));
  }
  if (adding) {
    return lines;
  }
  const actions = el("div", { class: "actions" });
  if (!searching) actions.append(el("button", { type: "button", class: "primary", text: "Start", disabled: !state.documents.length, on: { click: () =>
    // The final choice goes with Start, so a late untick cannot be overtaken.
    packageAction("/api/live-help/start", { generation: state.generation, excluded: [...pack.excluded] }).catch(() => {}) } }));
  actions.append(endButton());
  lines.push(actions);
  return lines;
}

/** "Search everything": all of your own and this client's pages, on screen only. */
function showEverything(everything) {
  const area = byId("package-everything");
  if (everything?.stage !== "ready") pack.where = "package";
  const wanted = pack.where === "everything";
  if (!everything) {
    area.replaceChildren(el("button", { type: "button", text: "Also read everything of mine and this client's", on: { click: () =>
      packageAction("/api/live-help/everything", { generation: pack.generation }).catch(() => {}) } }),
    el("p", { class: "hint", text: "The same rule as for the package, without picking: the never-list and other clients stay out. Results are shown only here; ticked ones go with Ask." }));
  } else if (everything.stage === "reading") {
    area.replaceChildren(el("p", { text: `Reading everything: ${everything.count} pages and tickets so far.` }));
  } else if (everything.stage === "failed") {
    area.replaceChildren(el("p", { class: "error", text: everything.problem }));
  } else {
    const held = everything.held_whole ? ` Held back whole: ${REASONS(everything.held_reasons)}.` : "";
    area.replaceChildren(
      el("p", { class: "hint", text: `Everything: ${everything.documents} pages and tickets, ${everything.passages} passages${missingText(everything)}.${held}` }),
      ...(everything.limit ? [el("p", { text: everything.limit })] : []),
      ...everything.problems.map((problem) => el("p", { class: "error", text: problem })),
      el("fieldset", {}, el("legend", { text: "Search in" }),
        el("label", { class: "choice" }, el("input", { type: "radio", name: "package-where", value: "package", checked: !wanted, on: { change: chooseWhere } }), el("span", { text: "the package" })),
        el("label", { class: "choice" }, el("input", { type: "radio", name: "package-where", value: "everything", checked: wanted, on: { change: chooseWhere } }), el("span", { text: "everything of mine and this client's" }))));
  }
}

/** A new place to search: what the other one found goes, and so does any search on its way. */
function chooseWhere(event) {
  pack.where = event.target.value;
  clearResults();
}



function endButton(text = "End and forget the package") {
  return el("button", { type: "button", id: text === "Cancel" ? "cancel-reading" : null, class: "danger", text, on: { click: () => {
    clearSearch();
    packageAction("/api/live-help/end", { generation: pack.generation }).catch(() => {});
  } } });
}

async function searchPackage(event) {
  event.preventDefault();
  const words = byId("package-words").value;
  const asked = ++pack.searches;
  const generation = pack.generation;
  const everything = pack.where === "everything";
  const answer = await api("/api/live-help/search", { generation, words, everything })
    .catch((error) => { if (asked === pack.searches) byId("package-message").textContent = error.message; });
  // A late answer, for an older package, or after Hide or End, is thrown away.
  if (!answer || asked !== pack.searches || answer.generation !== pack.generation
      || answer.everything !== (pack.where === "everything")) return;
  byId("package-message").textContent = answer.found.length ? ""
    : (answer.everything ? "Nothing in everything of yours and this client's on this." : "Nothing in the package on this.");
  byId("package-found").replaceChildren(...answer.found.map((f) => el("li", {},
    // Passages from everything can be ticked for Ask; the package's are used by themselves.
    answer.everything ? el("input", { type: "checkbox", class: "tick", "data-document": f.document,
      "data-passage": String(f.passage), "aria-label": `Send to Ask: ${f.title}` }) : null,
    el("strong", { text: f.title }),
    el("span", { class: "meta", text: ` · ${answer.everything ? "everything · " : ""}${f.source} · ${f.where} · ${f.changed || "no date"} · passage ${f.passage}` }),
    el("p", { text: f.text }))));
}

byId("file").addEventListener("change", chooseFile);
byId("add").addEventListener("submit", submitAdd);
byId("record").addEventListener("submit", startRecording);
byId("rec-stop").addEventListener("click", () => controlRecording("stop"));
byId("rec-pause").addEventListener("click",
  () => controlRecording(recording.status.state === "paused" ? "resume" : "pause"));
byId("live-hide").addEventListener("click", () => {
  // Empties the panel at once, for example before sharing the screen.
  recording.liveHidden = !recording.liveHidden;
  showLive(recording.status.live);
});
byId("package-found").addEventListener("change", updateAsk);
byId("package-search").addEventListener("submit", searchPackage);
for (const button of byId("live-help-choice").querySelectorAll("[data-choice]")) {
  button.addEventListener("click", () => chooseLiveHelp(button.dataset.choice));
}
byId("package-clear").addEventListener("click", () => {
  // Empties the words and results at once, for example before sharing the screen.
  clearSearch();
});
byId("sign-out").addEventListener("click", async () => {
  await api("/api/sign-out", {}).catch(() => {});
  location.replace("/sign-in");
});
window.addEventListener("hashchange", () => { refresh(); scrollTo(0, 0); });
document.addEventListener("visibilitychange", () => {
  askForRecording();
  if (document.hidden) {
    // A hidden tab stops asking, so what it shows may be out of date when it comes back,
    // perhaps while the screen is shared: results go now, and the state is asked again
    // before anything of the package shows.
    clearSearch();
    byId("package-body").replaceChildren();
    byId("package-everything").replaceChildren();
    pack.shown = "";
    pack.asked++;
    unknownPackage();
    return;
  }
  refresh();
  loadPackage();
});
followRecorder();
setInterval(() => { if (!document.hidden) { refresh(); loadPackage(); } }, POLL_MS);
refresh();
loadPackage();
