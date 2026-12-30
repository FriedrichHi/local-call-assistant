const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const read = (file) => fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static", file), "utf8");

function page(state) {
  const elements = new Map(), requests = [], timers = [];
  const node = () => ({
    children: [], events: {},
    addEventListener(name, fn) { this.events[name] = fn; },
    append(child) { this.children.push(child); child.parentNode = this; },
    replaceChildren(...children) { this.children = children; },
    set innerHTML(_) { throw Error("Release text was treated as markup"); },
  });
  const html = read("page.html");
  for (const [, id] of html.matchAll(/ id="([^"]+)"/g)) elements.set(id, node());
  const context = {
    document: { createElement: node, getElementById: (name) => elements.get(name) },
    window: {}, setTimeout: (callback, delay) => timers.push({ callback, delay }), clearTimeout() {},
    fetch: async (url, options) => {
      assert.equal(url, "/api/app/updates");
      if (options.body) {
        assert.equal(options.method, "POST");
        requests.push(JSON.parse(options.body));
      } else requests.push("GET");
      return { ok: true, json: async () => ({ installed: true, enabled: true, ...state }) };
    },
  };
  vm.runInNewContext(read("updates.js"), context);
  return { elements, requests, timers, summary() {
    elements.set("setup-updates", node());
    context.window.showUpdateQuestion();
  } };
}

const rendered = () => new Promise((resolve) => setImmediate(resolve));

test("disabled updates wait for a user action, enabled updates keep polling", async () => {
  const state = { enabled: false, daily: false };
  const { elements, requests, timers } = page(state);
  await rendered();
  assert.deepEqual(requests, ["GET"]);
  assert.equal(elements.get("update-check").disabled, true);
  assert.equal(timers.length, 0);
  await elements.get("update-daily").events.change();
  assert.deepEqual(requests, ["GET", { action: "daily", yes: false }]);
  assert.equal(timers.length, 0);
  state.enabled = true;
  await elements.get("update-daily").events.change();
  assert.equal(timers.at(-1).delay, 5000);
  state.phase = "check";
  await timers.pop().callback();
  assert.equal(timers.pop().delay, 500);
});

test("the summary and the page ask once with equal buttons", async () => {
  for (const setup of [true, false]) {
    const state = { setup, question: true };
    const { elements, requests, summary } = page(state);
    await rendered();
    if (setup) {
      assert.equal(elements.get("update-question").children.length, 0);
      assert.match(read("setup.js"), /id: "setup-updates"/);
      summary();
    }
    const question = elements.get(setup ? "setup-updates" : "update-question").children[0];
    const [, yes, no] = question.children;
    assert.equal(yes.textContent, "Yes");
    assert.equal(no.textContent, "No");
    assert.equal(yes.type, "button");
    assert.equal(no.type, "button");
    assert.deepEqual(requests, ["GET"]);
    state.question = false;
    await no.events.click();
    assert.deepEqual(requests, ["GET", { action: "daily", yes: false }]);
    assert.ok(question.hidden);
  }
});

test("changes remain text, the tick belongs to one offer, install carries that number", async () => {
  const state = { offer: 12, version: "2.0.0", ready: true, parts: 721, changes: ["<script>"], size: 12 };
  const { elements, timers, requests } = page(state);
  await rendered();
  const field = (name) => elements.get("update-" + name);
  assert.equal(field("changes").children[0].textContent, "<script>");
  assert.match(field("warning").textContent, /721 MB/);
  assert.ok(field("install").disabled);
  field("wait").checked = true;
  field("wait").events.change();
  assert.ok(!field("install").disabled);
  state.offer++;
  await timers.pop().callback();
  assert.ok(field("install").disabled);
  field("wait").checked = true;
  field("wait").events.change();
  field("install").events.click();
  await rendered();
  assert.deepEqual(requests, ["GET", "GET", { action: "install", offer: 13, wait: true }]);
});

test("native keyboard controls and visibility guards", () => {
  const html = read("page.html"), css = read("controls.css");
  for (const name of ["get", "cancel", "install", "later", "check"])
    assert.match(html, new RegExp('<button[^>]+id="update-' + name + '"'));
  assert.match(html, /input type="checkbox" id="update-wait"/);
  assert.match(css, /\.package-on, \.package-unknown, \.in-setup\) #update-line/);
  assert.match(css, /:has\(#recording:not\(\[hidden\]\)\) #update-line \{ display: none/);
});
