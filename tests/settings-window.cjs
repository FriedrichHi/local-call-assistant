// Run with node tests/settings-window.cjs. Exercise the shipped Settings window without a browser.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8");

const FILE = {
  values: { transcription: true, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, inbox: "" },
  defaults: { transcription: false, model: "small", language: "", device: "auto", live: false,
    summaries: false, live_help: false, inbox: "" },
  models: [{ name: "small", megabytes: 464, about: "good", here: true }],
  live_model: { name: "small", megabytes: 464, here: true },
  live_help_file: { state: "ready", usual_place: true },
  only_in_file: [], file: "config.toml", from_setup: {},
};

async function openWindow(change = {}) {
  const file = { ...structuredClone(FILE), ...change };
  const sent = [];
  const made = (tag = "div") => ({
    tagName: tag, type: "", value: "", checked: false, textContent: "", dataset: {}, options: [],
    handlers: {}, children: [], classList: { toggle() {} }, setAttribute() {}, focus() {},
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
      const select = ["set-model", "set-language", "set-device"].includes(id);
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
    setTimeout, confirm: () => true, alert: assert.fail,
    fetch: async (address, options) => {
      if (address === "/api/app/settings" && options.method === "POST") {
        const { values } = JSON.parse(options.body);
        sent.push(values);
        if (slow.until) await slow.until;
        Object.assign(file.values, values);
        return { status: 200, json: async () => ({ restart: "by hand" }) };
      }
      return { status: 200, json: async () => structuredClone(address === "/api/app" ? { started: "a", notice: "" } : file) };
    },
  });
  vm.runInContext(source, context);
  const settle = () => new Promise((resolve) => { setTimeout(resolve, 5); });
  find("app-settings").fire("click");
  await settle();
  return {
    find, file, sent, slow,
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
