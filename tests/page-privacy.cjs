// Run with node tests/page-privacy.cjs. Exercise the shipped handlers without a browser.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/page.js"), "utf8");

function page() {
  const elements = new Map();
  const classes = new Set(["package-on"]);
  const find = id => {
    if (!elements.has(id)) elements.set(id, {
      dataset: {}, value: "", handlers: {}, textContent: "",
      addEventListener(event, handler) { this.handlers[event] = handler; },
      querySelectorAll: () => [], replaceChildren(...children) { this.children = children; },
      pause() { this.paused = true; }, close() { this.open = false; },
    });
    return elements.get(id);
  };
  const document = { getElementById: find, addEventListener() {}, querySelectorAll: () => [], body: {
    classList: {
      add: (...names) => names.forEach(name => classes.add(name)),
      remove: (...names) => names.forEach(name => classes.delete(name)),
      contains: name => classes.has(name),
    },
  }};
  const context = vm.createContext({document, window: {addEventListener() {}}, clearTimeout});
  vm.runInContext(source.slice(0, source.lastIndexOf("\nfollowRecorder();")), context);
  return {find, classes, run: code => vm.runInContext(code, context)};
}

test("a failed package poll keeps other clients hidden and stops old audio", async () => {
  const {find, classes, run} = page();
  find("settings").open = true;
  find("set-inbox").value = "private";
  find("detail").replaceChildren("old");
  await run("api = async () => { throw Error() }; loadPackage()");
  assert.ok(classes.has("package-unknown"));
  assert.ok(find("player").paused);
  assert.deepEqual(find("detail").children, []);
  assert.equal(find("settings").open, false);
  assert.equal(find("set-inbox").value, "");
});

for (const action of ["off", "hide"]) {
  test(action + " clears web words, warning and a late answer", async () => {
    const {find, run} = page();
    run('recording.status.live_help = {choice:"asked"}; let reply; api = () => new Promise(resolve => reply = resolve)');
    const pending = find("web-start").handlers.click();
    find("web-words").value = "private";
    find("cards-message").textContent = "private";
    if (action === "off") run('showCards([], "off")');
    else find("cards-hide").handlers.click();
    run('reply({words:"late"})');
    await pending;
    assert.equal(find("web-words").value, "");
    assert.equal(find("cards-message").textContent, "");
    assert.ok(find("web-form").hidden);
  });
}

test("idle to idle drops answers when another tab recorded", () => {
  const {run} = page();
  run('let resets = 0; askForRecording = () => resets++; loadDevices = async () => {}; recording.status = {state:"idle", sequence:"one"}');
  run('showRecording({state:"idle", sequence:"two"})');
  assert.equal(run("resets"), 1);
});

test("Quit targets the recording shown before the confirmation", async () => {
  const {find, run} = page();
  const controls = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8");
  find("recording").dataset.job = "a";
  run(`
    let stopped;
    const alert = () => {};
    const confirm = () => { document.getElementById("recording").dataset.job = "b"; return true; };
    const fetch = async (path, options) => {
      if (path === "/api/recorder/stop") stopped = JSON.parse(options.body).job_id;
      return { status: 409, json: async () => ({ reason: "recording" }) };
    };
  `);
  run(controls);
  find("app-quit").handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(run("stopped"), "a");
});

test("the package box never shows the word null for a line it leaves out", async () => {
  // A browser writes a null given to replaceChildren as the word "null".
  const {find, run} = page();
  run(`
    el = (tag, attributes, ...children) => ({
      tag, ...attributes, children, value: "", handlers: {},
      addEventListener(event, handler) { this.handlers[event] = handler; },
      replaceChildren(...given) { this.children = given; },
      querySelectorAll: () => [],
    });
    api = async () => ({ client: "nordlicht", sources: [{ id: "a", name: "Notes", kind: "folder" }], unlabelled: 0 });
  `);
  run('showPackage({ stage: "pick", clients: ["nordlicht"], ended: "", generation: 1 })');
  const box = find("package-body").children;
  assert.ok(box.length && box.every(Boolean));
  const list = box.at(-1);
  const client = box.at(-2).children.at(-1);
  client.value = "nordlicht";
  await client.handlers.change();
  assert.equal(list.children.length, 2); // the source and the button
  assert.ok(list.children.every(Boolean));
});
