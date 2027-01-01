// Run with node tests/settings-window.cjs. Exercise the shipped Settings window without a browser.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/page.html"), "utf8");

const FILE = {
  values: { terms: "", mark_speakers: false, speakers: false, call_end: "auto", transcription: true, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, remove_names: true, web_remove_names: true, inbox: "" },
  defaults: { terms: "", mark_speakers: false, speakers: false, call_end: "auto", transcription: false, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, remove_names: true, web_remove_names: true, inbox: "" },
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
  const timers = new Map();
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
      const select = ["set-model", "set-language", "set-device", "set-call_end", "claude-choice"].includes(id);
      const box = /^set-(speakers|mark_speakers|transcription|live|summaries|live_help|remove_names|web_remove_names|icon-.*)$/.test(id);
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
    setTimeout(fn, delay) {
      if (delay === 750 || delay === 1500) { timers.set(fn, fn); return fn; }
      queueMicrotask(fn);
    },
    clearTimeout(id) { timers.delete(id); }, alert: assert.fail,
    location: { reload() { app.reloaded = true; } },
    confirm() { confirmation.inert = find("settings-form").inert; return confirmation.accept; },
    fetch: async (address, options) => {
      if (address.startsWith("/api/app/settings/")) {
        const action = address.split("/").pop();
        (app.actions ||= []).push([action, options.body ? JSON.parse(options.body) : null]);
        if (action === "speakers") return { status: 200, json: async () => structuredClone(file.speakers) };
        if (action === "speech") return { status: 200, json: async () => structuredClone(file.speech) };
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
    async poll() { for (const fn of [...timers.keys()]) { timers.delete(fn); await fn(); } },
    pick(name, value) { find("set-" + name).value = value; find("set-" + name).fire("change"); },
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

const tiny = { name: "tiny", megabytes: 75, about: "smallest", here: false };
const running = { running: true, model: "tiny", run: 3, have: 15, megabytes: 75, percent: 20, message: "Downloading tiny." };

test("only Download starts a speech download and Save waits for the try-out", async () => {
  const page = await openWindow({ models: [...FILE.models, { ...tiny }] });
  const button = page.find("model-download");
  assert.match(page.find("set-model").options[0].text, /small \(installed\)/);
  assert.match(page.find("set-model").options[1].text, /tiny \(75 MB to download\)/);
  page.pick("model", "tiny");
  assert.equal(button.textContent, "Download tiny, 75 MB");
  assert.match(page.find("set-model-note").textContent, /75 MB.*Systran.*huggingface.co.*MIT/);
  assert.equal(page.find("settings-save").disabled, true);
  assert.match(page.find("save-model").textContent, /Download/);
  await page.save();
  assert.deepEqual(page.sent, []);
  assert.deepEqual(page.app.actions, [["notice", {}]]);
  page.file.speech = running;
  button.fire("click");
  await page.settle();
  assert.deepEqual(page.app.actions.at(-1), ["speech", { model: "tiny" }]);
  assert.match(page.find("speech-size").textContent, /20%.*15 of 75 MB/);
  assert.equal(page.find("speech-progress").value, 20);
  assert.equal(page.find("names-download").disabled, true);
  page.file.models[1].here = true;
  page.file.speech = { ...running, message: "Waiting for the recording." };
  await page.comeBack();
  assert.equal(page.find("settings-save").disabled, true);
  assert.match(page.find("speech-state").textContent, /Waiting/);
  page.file.speech = { ...running, running: false, ok: true, message: "Choose Save to use it." };
  await page.poll();
  assert.equal(page.find("settings-save").disabled, false);
  assert.equal(button.hidden, true);
  assert.equal(page.find("speech-state").textContent, "Choose Save to use it.");
  await page.save();
  assert.deepEqual(page.sent, [{ model: "tiny" }]);
  assert.match(html, /<progress id="speech-progress"/);
  assert.match(html, /id="speech-state" aria-live="polite"/);
});

test("a fresh window can cancel the live model download and start it again", async () => {
  const page = await openWindow({ speech: running, live_model: tiny, transcription_elsewhere: true });
  assert.equal(page.find("speech-cancel").hidden, false);
  assert.equal(page.find("live-job").children.at(-1), page.find("speech-job"));
  page.file.speech = { ...running, running: false, message: "Cancelled." };
  page.find("speech-cancel").fire("click");
  await page.settle();
  assert.deepEqual(page.app.actions.find(([name]) => name === "speech"), ["speech", { cancel: 3 }]);
  assert.equal(page.find("speech-state").textContent, "Cancelled.");
  assert.equal(page.find("live-download").textContent, "Download tiny, 75 MB");
  page.file.speech = running;
  page.find("live-download").fire("click");
  await page.settle();
  assert.deepEqual(page.app.actions.at(-1), ["speech", { model: "tiny" }]);
});

test("English only warns even with detection and the other computer has its own models", async () => {
  const page = await openWindow({ models: [...FILE.models, { name: "tiny.en", here: true }, tiny] });
  page.pick("model", "tiny.en");
  assert.match(page.find("set-model-note").textContent, /Other languages come out wrong/);
  page.pick("language", "en");
  assert.equal(page.find("set-model-note").textContent, "");
  page.file.transcription_elsewhere = true;
  await page.comeBack();
  page.pick("model", "tiny");
  assert.equal(page.find("model-download").hidden, true);
  await page.save();
  assert.equal(page.sent[0].model, "tiny");
});

test("setup keeps one radio group, separates installed models and counts no download for them", async () => {
  const script = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/setup.js"), "utf8");
  for (const [installed, initial_model] of [[true, "tiny"], [true, "small"], [false, "small"]]) {
    const models = [{ ...tiny, here: installed }, { name: "small", about: "good", megabytes: 464, here: false }];
    const state = { suggested: "small", initial_model, models, where: {}, needed: true, parts: {}, model_from: "huggingface.co/Systran",
      plans: { tiny: { no_card: { model: false, megabytes: 0 } } } };
    const made = (tag) => ({
      tag, attrs: {}, children: [], textContent: "", handlers: {},
      setAttribute(key, value) { this.attrs[key] = value; },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; },
      addEventListener(event, fn) { this.handlers[event] = fn; }, focus() {},
    });
    const elements = {};
    const get = (id) => elements[id] ||= made("div");
    const document = { getElementById: get, createElement: made,
      body: { classList: { contains: () => false, add() {} }, matches: () => false } };
    vm.runInNewContext(script, { document, window: { scrollTo() {} }, sessionStorage: { getItem() {} },
      fetch: async () => ({ status: 200, json: async () => state }) });
    await new Promise((resolve) => setImmediate(resolve));
    const walk = (node) => [node, ...(node.children || []).flatMap(walk)];
    const all = () => walk(get("setup-body"));
    const press = (label) => all().find((node) => node.textContent === label).handlers.click();
    press("Go on");
    const groups = all().filter((node) => node.attrs?.role === "radiogroup");
    assert.equal(groups.length, 1);
    const headings = groups[0].children.filter((node) => node.tag === "h3").map((node) => node.textContent);
    assert.deepEqual(headings, installed ? ["On this computer", "To download"] : ["To download"]);
    const radios = all().filter((node) => node.attrs?.type === "radio");
    assert.deepEqual(radios.map((node) => node.attrs.name), ["setup-model", "setup-model"]);
    const selected = () => all().find((node) => node.attrs?.checked === "").attrs.value;
    assert.equal(selected(), initial_model);
    const labels = groups[0].children.filter((node) => node.tag === "label");
    assert.ok(walk(labels[1]).some((node) => node.textContent === "Suggested for this computer"));
    const words = () => all().map((node) => node.textContent ?? node).join(" ");
    assert.match(words(), /Suggested for this computer/);
    assert.match(words(), /464 MB/);
    if (installed) {
      assert.match(words(), /Installed, no download/);
      assert.match(words(), /not measured/);
      assert.doesNotMatch(words(), /75 MB/);
      radios[1].handlers.change();
      get("setup-now").handlers.click();
      await new Promise((resolve) => setImmediate(resolve));
      press("Go on");
      assert.equal(selected(), "small");
      all().find((node) => node.attrs?.value === "tiny").handlers.change();
      press("Go on to the summary");
      assert.match(words(), /Nothing has to be downloaded/);
      assert.doesNotMatch(words(), /75 MB/);
    } else assert.match(words(), /75 MB/);
  }
});

test("the call end choice is saved on its own and the setting link opens it", async () => {
  const page = await openWindow();
  page.find("settings").close();
  page.find("end-settings").fire("click");
  await page.settle();
  assert.ok(page.find("settings").open);
  assert.equal(page.find("set-call_end").value, "auto");
  assert.ok(!page.find("end-unavailable").hidden);
  page.pick("call_end", "ask");
  await page.save();
  assert.deepEqual(page.sent, [{call_end: "ask"}]);
});

test("the two name switches start on and save independently", async () => {
  const page = await openWindow();
  assert.ok(page.find("set-remove_names").checked && page.find("set-web_remove_names").checked);
  page.turn("remove_names", false);
  await page.save();
  page.turn("web_remove_names", false);
  await page.save();
  assert.deepEqual(page.sent, [{remove_names:false}, {web_remove_names:false}]);
});

test("the old browser folder is named with a button only while it is there", async () => {
  const script = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/setup.js"), "utf8");
  const made = (tag) => ({ tag, attrs: {}, children: [], textContent: "", handlers: {},
    setAttribute(key, value) { this.attrs[key] = value; }, append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; }, addEventListener(event, fn) { this.handlers[event] = fn; }, focus() {} });
  const window = { scrollTo() {} };
  const sent = [];
  const elements = {};
  vm.runInNewContext(script, { window, sessionStorage: { getItem() {} },
    document: { getElementById: (id) => elements[id] ||= made("div"), createElement: made,
      body: { classList: { contains: () => false, add() {} }, matches: () => false } },
    fetch: async (address, options) => {
      if (options?.body) sent.push([address, JSON.parse(options.body)]);
      return { status: 404, json: async () => ({}) };
    } });
  const walk = (node) => [node, ...(node.children || []).flatMap(walk)];
  const nodes = (old_window) => walk(window.callAssistant.where({ recordings: "R", settings: "S", models: "M", old_window }, true));
  assert.ok(!nodes(null).some((node) => node.textContent === "Open the old folder"));
  const shown = nodes("R/window");
  assert.ok(shown.some((node) => node.textContent === "R/window"));
  shown.find((node) => node.textContent === "Open the old folder").handlers.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(sent, [["/api/app/open-folder", { old_window: true }]]);
});

test("speaker marks start off and save independently of live text", async () => {
  const page = await openWindow();
  assert.equal(page.find("set-mark_speakers").checked, false);
  page.turn("mark_speakers", true);
  await page.save();
  assert.deepEqual(page.sent, [{mark_speakers:true}]);
});

test("only typed terms go back to Settings", async () => {
  const page = await openWindow();
  assert.equal(page.find("set-terms").value, "");
  page.pick("terms", "Vulori\nLumo");
  await page.save();
  assert.deepEqual(page.sent, [{terms:"Vulori\nLumo"}]);
});

test("voices need a separate download click, cancellation follows the run, then a separate yes", async () => {
  const page = await openWindow();
  assert.match(html, /68 MB to download, 104 MB on disk/);
  const field = page.find("set-speakers");
  assert.equal(field.disabled, true);
  assert.ok(!page.app.actions.some(([what]) => what === "speakers"));
  const button = page.find("speakers-download");
  page.file.speakers = {running:true, run:4, percent:31, message:"Downloading"};
  button.fire("click");
  await page.settle();
  assert.deepEqual(page.app.actions.at(-1), ["speakers", {}]);
  assert.equal(page.find("speakers-progress").hidden, false);
  assert.equal(page.find("speakers-progress").value, 31);
  page.file.speakers = {running:false, run:4, message:"Cancelled"};
  page.find("speakers-cancel").fire("click");
  await page.settle();
  assert.deepEqual(page.app.actions.at(-1), ["speakers", {cancel:4}]);
  assert.equal(page.find("speakers-state").textContent, "Cancelled");
  assert.equal(field.disabled, true);
  page.file.speakers = {running:true, run:5, done:1, total:2, message:"Checking"};
  button.fire("click");
  await page.settle();
  page.file.speakers = {running:false, run:5, ready:true, message:"Ready"};
  await page.poll();
  assert.equal(field.disabled, false);
  assert.equal(field.checked, false);
  assert.equal(button.hidden, true);
  page.turn("speakers", true);
  await page.save();
  assert.deepEqual(page.sent, [{speakers:true}]);
});
