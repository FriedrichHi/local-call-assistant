"use strict";

(() => {
  const id = (name) => document.getElementById(name);
  const field = (name) => id("update-" + name);
  const write = (name, value) => {
    if (field(name).textContent !== value) field(name).textContent = value;
  };
  let state, timer, request = 0, error = "";
  const question = document.createElement("div");
  const prompt = document.createElement("p");
  prompt.textContent = "May the program look for new versions? Once a day it then asks GitHub, which sees your internet address. Nothing from your calls is sent.";
  question.append(prompt);
  for (const [label, yes] of [["Yes", true], ["No", false]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => refresh({ action: "daily", yes }));
    question.append(button);
  }

  window.showUpdateQuestion = () => {
    const place = state?.setup ? id("setup-updates") : field("question");
    question.hidden = !state?.question;
    if (place && question.parentNode !== place) place.append(question);
  };

  function show(next) {
    const changed = next.offer !== state?.offer;
    state = next;
    const releases = "https://github.com/FriedrichHi/local-call-assistant/releases/";
    const link = releases + (next.offer ? "tag/v" + next.version : "latest");
    id("settings-release").href = link;
    field("source").hidden = next.installed;
    if (!next.installed) return;
    field("settings").hidden = false;
    field("daily").checked = next.daily;
    field("check").disabled = !!next.phase || !next.enabled;
    const when = next.last ? "Last check " + new Date(next.last * 1000).toLocaleString() + ". " : "";
    write("last", next.phase === "check" ? "Checking for updates…" : when + next.result);
    write("info", error || next.message || (next.offer ? "Version " + next.version + " is available. Close Settings to see it." : next.outcome));
    window.showUpdateQuestion();
    field("line").hidden = !next.offer && !next.outcome && !(next.question && !next.setup);
    field("page").href = link;
    field("page").hidden = !next.offer && !next.outcome; // nothing to look at beside the question
    id("setup-release").href = link;
    id("setup-release").hidden = !next.outcome;
    if (id("setup-update-result").textContent !== next.outcome) {
      id("setup-update-result").textContent = next.outcome;
    }
    write("outcome", next.outcome);
    field("offer").hidden = !next.offer;
    const status = { install: "Checking the installer…", updating: "The program is being updated." };
    write("message", error || status[next.phase] || next.message);
    if (!next.offer) return;
    if (changed) {
      field("wait").checked = false;
      write("version", "Version " + next.version + " is available.");
      field("changes").replaceChildren(...next.changes.map((text) => {
        const line = document.createElement("p");
        line.textContent = text;
        return line;
      }));
      write("size", Math.ceil(next.size / 1048576) + " MB");
    }
    const downloading = next.phase === "get";
    field("progress").hidden = field("cancel").hidden = !downloading;
    field("progress").max = next.size;
    field("progress").value = next.received;
    field("get").hidden = next.ready || downloading;
    field("get").disabled = field("later").disabled = !!next.phase;
    field("pause").hidden = field("install").hidden = !next.ready;
    field("parts").hidden = !next.ready || !next.parts;
    write("warning", "This version needs new speech parts (" + next.parts + " MB). You cannot record until they are downloaded, which the program asks for when it opens.");
    field("install").disabled = !!next.phase || (!!next.parts && !field("wait").checked);
  }

  async function refresh(body) {
    clearTimeout(timer);
    const mine = ++request;
    if (body) error = "";
    try {
      const response = await fetch("/api/app/updates", body ? {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      } : {});
      const next = await response.json();
      if (mine !== request) return;
      if (response.ok) show(next);
      else if (!state) return; // another device
      else { error = next.error; show(state); }
    } catch {
      if (state && mine === request) {
        error = "The program cannot be reached.";
        show(state);
      }
    }
    if (mine === request && state?.installed && state.enabled) timer = setTimeout(refresh, state.phase ? 500 : 5000);
  }

  field("check").addEventListener("click", () => refresh({ action: "check" }));
  field("daily").addEventListener("change", () => refresh({ action: "daily", yes: field("daily").checked }));
  field("wait").addEventListener("change", () => show(state));
  for (const action of ["get", "cancel", "later", "install"]) {
    field(action).addEventListener("click", () => {
      const body = { action, offer: state.offer };
      if (action === "install") body.wait = field("wait").checked;
      refresh(body);
    });
  }
  refresh();
})();
