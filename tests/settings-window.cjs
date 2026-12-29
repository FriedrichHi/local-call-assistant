// Run with node tests/settings-window.cjs. Exercise the shipped Settings window without a browser.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/page.html"), "utf8");

const FILE = {
  values: { transcription: true, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, inbox: "" },
  defaults: { transcription: false, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, inbox: "" },
  models: [{ name: "small", megabytes: 464, about: "good", here: true }],
  live_model: { name: "small", megabytes: 464, here: true },
  live_help_file: { state: "ready", usual_place: true },
  claude: { message: "Claude found.", choices: [] },
  download: { running: false, run: 0, message: "" },
  only_in_file: [], file: "config.toml", from_setup: {},
};

async function openWindow(change = {}, desktop = false) {
  const file = { ...structuredClone(FILE), ...change };
  const app = { started: "a", notice: "", desktop };
  const replies = [];
  const requests = [];
  const confirmation = { accept: true, inert: null };
  const sent = [];
  const made = (tag = "div") => ({
    tagName: tag, type: "", value: "", checked: false, textContent: "", dataset: {}, options: [],
    handlers: {}, children: [], inert: false, classList: { toggle() {} }, setAttribute() {}, focus() {},
    addEventListener(event, handler) { (this.handlers[event] = this.handlers[event] || []).push(handler); },
    fire(event) { for (const handler of this.handlers[event] || []) handler({ preventDefault() {} }); },
    replaceChildren(...children) { this.children = children; if (tag === "SELECT") this.options = children; },
    append(child) { this.children.push(child); }, add(option) { this.options.push(option); },
    querySelector() { return this.children.find((one) => one.tagName === "small") || null; },
    querySelectorAll() {
      return this.children.filter((one) => one.tagName === "button")
        .map((one) => Object.assign(one, { remove: () => { this.children = this.children.filter((c) => c !== one); } }));
    },
    showModal() { this.open = true; }, close() { this.open = false; },
  });
  const elements = new Map();
  const find = (id) => {
    if (!elements.has(id)) {
      const select = ["set-model", "set-language", "set-device", "claude-choice"].includes(id);
      const box = /^set-(transcription|live|summaries|live_help|icon-.*)$/.test(id);
      elements.set(id, Object.assign(made(select ? "SELECT" : "INPUT"), { type: box ? "checkbox" : "" }));
    }
    return elements.get(id);
  };
  const windowHandlers = {};
  const slow = { until: null };
  const context = vm.createContext({
    document: { getElementById: find, createElement: made, querySelectorAll: () => [], addEventListener() {},
      body: { matches: () => false } },
    window: { addEventListener(event, handler) { windowHandlers[event] = handler; } },
    Option: function Option(text, value) { return { text, value, dataset: {} }; },
    setTimeout: queueMicrotask, clearTimeout, alert: assert.fail,
    location: { reload() { app.reloaded = true; } },
    confirm() { confirmation.inert = find("settings-form").inert; return confirmation.accept; },
    fetch: async (address, options) => {
      if (address.startsWith("/api/app/settings/")) {
        const action = address.split("/").pop();
        (app.actions ||= []).push([action, JSON.parse(options.body)]);
        const response = { notice: { warn: true }, check: { lines: ["Found"], can_try: true },
          trial: { message: "It works." } };
        return { status: 200, json: async () => response[action] };
      }
      if (address === "/api/app/settings" && options.method === "POST") {
        app.saved = JSON.parse(options.body);
        const { values, anyway } = app.saved;
        requests.push({ inert: find("settings-form").inert, anyway });
        sent.push(values);
        if (slow.until) await slow.until;
        const { status, answer } = replies.shift() || { status: 200, answer: { restart: "by hand" } };
        if (status === 200) Object.assign(file.values, values);
        return { status, json: async () => answer };
      }
      return { status: 200, json: async () => structuredClone(address === "/api/app" ? app : file) };
    },
  });
  vm.runInContext(source, context);
  const settle = () => new Promise((resolve) => { setTimeout(resolve, 5); });
  find("app-settings").fire("click");
  await settle();
  return {
    find, file, sent, slow, app, replies, requests, confirmation, settle,
    turn(name, on) { find("set-" + name).checked = on; find("set-" + name).fire("change"); },
    async save() { find("settings-form").fire("submit"); await settle(); },
    async comeBack() { windowHandlers.focus(); await settle(); },
  };
}

test("only the switch that was turned is sent, and it can be turned back after saving", async () => {
  const page = await openWindow();
  assert.equal(page.find("set-live").checked || page.find("set-live_help").checked, false);
  page.turn("live_help", true);
  await page.save();
  page.turn("live_help", false);
  await page.save();
  assert.deepEqual(page.sent, [{ live_help: true }, { live_help: false }]);
});

test("a switch turned on and back off is never sent over what the file says by now", async () => {
  const page = await openWindow();
  page.turn("live", true);
  page.turn("live", false);
  page.file.values.live = true; // switched on in an editor meanwhile
  await page.save();
  assert.deepEqual(page.sent, [{}]);
  const other = await openWindow();
  other.turn("live", true);
  other.turn("live", false);
  other.file.values.live = true;
  await other.comeBack();
  assert.equal(other.find("set-live").checked, true);
});

test("a switch turned back while Save is on its way is not lost", async () => {
  const page = await openWindow();
  let answer;
  page.slow.until = new Promise((resolve) => { answer = resolve; });
  page.turn("live_help", true);
  await page.save();
  page.turn("live_help", false);
  await page.comeBack(); // the file still says off
  answer();
  page.slow.until = null;
  await new Promise((resolve) => { setTimeout(resolve, 5); });
  assert.equal(page.find("set-live_help").checked, false);
  await page.save();
  assert.deepEqual(page.sent, [{ live_help: true }, { live_help: false }]);
});

test("Save locks the form before sending and through an automatic restart", async () => {
  const page = await openWindow({}, true);
  let answer;
  page.slow.until = new Promise((resolve) => { answer = resolve; });
  page.replies.push({ status: 200, answer: { restart: "now" } });
  page.turn("live", true);
  await page.save();
  assert.equal(page.find("settings-form").inert, true);
  page.app.started = "b";
  answer();
  await page.settle();
  assert.equal(page.app.reloaded, true);
  assert.equal(page.find("settings-form").inert, true);
  assert.match(page.find("settings-message").textContent, /starts again/);
  assert.match(html, /<\/form>\s*<div class="stay">\s*<p id="settings-message"[^>]*role="status"/);
  assert.match(html, /id="settings-save"[^>]*form="settings-form"/);
});

test("Save unlocks the form after refusal, error, manual restart, no restart or timeout", async () => {
  for (const [status, answer, message] of [
    [409, { reason: "recording", error: "Recording" }, /Recording/],
    [500, { error: "Failed" }, /Failed/],
    [200, { restart: "by hand" }, /Stop the program/],
    [200, { restart: null }, /^$/],
    [200, { restart: "now" }, /did not come back/],
  ]) {
    const page = await openWindow();
    page.replies.push({ status, answer });
    await page.save();
    assert.equal(page.requests[0].inert, true);
    assert.equal(page.find("settings-form").inert, false);
    assert.equal(page.find("settings-save").disabled, false);
    assert.equal(page.find("settings-cancel").disabled, false);
    assert.equal(page.find("settings").open, answer.restart !== null);
    assert.match(page.find("settings-message").textContent, message);
  }
});

test("Save anyway releases the form for confirmation and locks it for the second request", async () => {
  for (const accept of [true, false]) {
    const page = await openWindow();
    page.confirmation.accept = accept;
    page.replies.push({ status: 409, answer: { reason: "working", error: "Busy" } });
    await page.save();
    assert.equal(page.confirmation.inert, false);
    const expected = [{ inert: true, anyway: false }];
    if (accept) expected.push({ inert: true, anyway: true });
    assert.deepEqual(page.requests, expected);
    assert.equal(page.find("settings-form").inert, false);
  }
});

test("the restart notice follows the file and how the program was started", async () => {
  for (const desktop of [true, false]) {
    const page = await openWindow({ needs_restart: true }, desktop);
    const line = page.find("settings-restart");
    assert.equal(line.textContent, "The settings file was changed while the program was running. "
      + (desktop ? "Save starts the program again with it." : "Stop the program and start it again to use it."));
    page.file.needs_restart = false;
    await page.comeBack();
    assert.equal(line.textContent, "");
  }
  assert.match(html, /id="settings-restart"[^>]*role="status"/);
});

test("the live help warning names the IDs sent to Plane for tickets and comments", () => {
  const warning = html.split('data-setting="live_help"')[1].split("</section>")[0];
  assert.match(warning, /Plane[^.]*workspace, project, and ticket IDs[^.]*tickets and comments/);
});

test("an unsaved choice stays when the file is read again, and the default leads back", async () => {
  const page = await openWindow();
  page.turn("live_help", true);
  await page.comeBack();
  assert.equal(page.find("set-live_help").checked, true);
  page.find("default-live_help").children.find((one) => one.tagName === "button").fire("click");
  assert.equal(page.find("set-live_help").checked, false);
  assert.equal(page.find("set-live_help-note").textContent, "");
});

test("live help says what it still needs, and promises nothing that would be refused", async () => {
  const page = await openWindow({ live_help_file: { state: "missing", usual_place: true },
    live_model: { name: "small", megabytes: 464, here: false } });
  const note = () => page.find("set-live_help-note").textContent;
  assert.match(page.find("set-live-note").textContent, /can download 464 MB from huggingface\.co/); // before the switch
  assert.equal(note(), "");
  page.turn("live_help", true);
  assert.match(note(), /"Ask" needs the live text/);
  assert.match(note(), /not there yet: "live-help\.toml".*"Web" does not work/);
  assert.doesNotMatch(note(), /uses only what is said/);
  page.turn("live", true);
  assert.match(note(), /"Ask" then uses only what is said/);
  const ready = await openWindow();
  ready.turn("live_help", true);
  assert.match(ready.find("set-live_help-note").textContent, /For "Web" you then type the search words yourself/);
  ready.turn("live", true);
  assert.equal(ready.find("set-live_help-note").textContent, "");
});

test("the trial takes another press and the picker sends just a number", async () => {
  const page = await openWindow({ claude: { message: "Found", choices: [
    { number: 42, kind: "npm" }, { number: 93, kind: "WinGet" }] } });
  assert.equal(page.find("help-warning").hidden, false);
  page.find("help-check").fire("click");
  await page.settle();
  assert.equal(page.find("help-trial").hidden, false);
  assert.deepEqual(page.app.actions, [["notice", {}], ["check", {}]]);
  assert.match(html, /counts towards your Claude use\. Nothing of yours is in it\.<\/p>\s*<button type="button" id="help-try"/);
  page.find("help-try").fire("click");
  await page.settle();
  assert.equal(page.find("help-result").textContent, "It works.");
  assert.deepEqual(page.app.actions.at(-1), ["trial", {}]);
  page.find("claude-choice").value = "93";
  page.find("claude-choice").fire("change");
  await page.save();
  assert.deepEqual(page.app.saved, { values: {}, program: 93, anyway: false });
});
