// Offline browser test. Run with node --test tests/sources-window.cjs and global Playwright.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { firefox } = require("playwright");
const root = path.join(__dirname, "../src/local_call_assistant/web/static");
const file = (name) => fs.readFileSync(path.join(root, name), "utf8");

for (const colorScheme of ["light", "dark"]) test("Clients and sources by keyboard, 320px " + colorScheme, async (t) => {
  const browser = await firefox.launch({ executablePath: process.env.FIREFOX_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 320, height: 640 }, colorScheme, offline: true });
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.setContent(file("page.html").replace(/<script.*?<\/script>|<link[^>]*>/g, ""));
  for (const name of ["page", "controls", "setup", "live-help"]) await page.addStyleTag({ content: file(name + ".css") });
  await page.evaluate(() => {
    document.body.classList.remove("package-unknown");
    window.log = [];
    window.fetch = async (url, opts) => {
      const body = JSON.parse(opts.body || "{}");
      window.log.push({ url, ...body });
      const answers = {
        "/api/app": { desktop: true },
        "/api/app/settings": { values: { model: "small" }, models: [{ name: "small", here: true }],
          live_model: { here: true }, live_help_file: { state: "ready" }, claude: { choices: [] },
          only_in_file: [], download: { running: false } },
        "/api/app/settings/check": { lines: ["Checked."] },
        "/api/app/settings/sources": {
          load: { digest: "one", clients: [], sources: [], picker: true },
          choose: { path: "/notes/Orchid" },
          preview: { names: {}, places: { "source-1": "/notes/Orchid" }, summary: [{ client: "mine", read: [], send: [], hidden: ["source-1"] }] },
          save: { needs_restart: true },
        }[body.action],
      };
      return { status: 200, json: async () => answers[url] || {} };
    };
  });
  for (const name of ["sources", "controls"]) await page.addScriptTag({ content: file(name + ".js") });
  const enter = (id) => page.locator("#" + id).press("Enter");
  const tab = () => page.keyboard.press("Tab");
  const focus = () => page.evaluate(() => document.activeElement.id);
  const fits = () => page.locator("#list-window").evaluate((d) => d.scrollWidth <= d.clientWidth && d.offsetWidth <= 320);
  await enter("app-settings");
  await enter("edit-list");
  await tab();
  assert.equal(await focus(), "add-client");
  await page.keyboard.press("Enter");
  await page.keyboard.type("Orchid");
  await tab();
  await page.keyboard.type("Orchid GmbH");
  await tab();
  assert.equal(await page.getByLabel("Pages for this client").isChecked(), false);
  await enter("add-folder");
  await tab();
  await page.keyboard.press("Enter");
  assert.equal(await page.getByLabel("Full folder path").inputValue(), "/notes/Orchid");
  await tab();
  await page.keyboard.type("notes/old");
  await tab();
  const owner = page.getByLabel("Who is this for?");
  assert.equal(await owner.inputValue(), "");
  await page.keyboard.press("End");
  assert.equal(await owner.inputValue(), "client-1");
  await enter("list-preview");
  assert.equal(await focus(), "list-review-title");
  const draft = await page.evaluate(() => window.log.find((q) => q.action === "preview"));
  assert.deepEqual(draft.clients, [{ id: "client-1", names: ["Orchid", "Orchid GmbH"] }]);
  assert.deepEqual(draft.sources[0].never, ["notes/old"]);
  assert.ok(await fits());
  page.once("dialog", async (d) => { assert.match(d.message(), /\/notes\/Orchid/); await d.accept(); });
  await page.getByRole("button", { name: "Remove client" }).press("Enter");
  assert.equal(await owner.inputValue(), "");
  assert.equal(await page.locator("#list-save").isVisible(), false);
  await enter("list-preview");
  assert.match(await page.locator("#list-summary").innerText(), /stay hidden.*Orchid/);
  await tab();
  assert.equal(await focus(), "list-save");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.getElementById("help-lines").textContent.includes("Checked"));
  const save = await page.evaluate(() => window.log.find((q) => q.action === "save"));
  assert.equal(save.digest, "one");
  assert.deepEqual(save.clients, []);
  assert.ok(!("client" in save.sources[0]));
  assert.match(await page.locator("#list-saved").textContent(), /restart/);
  await page.waitForFunction(() => !document.getElementById("list-sources").childElementCount);
  await enter("edit-list");
  await enter("add-project");
  await page.keyboard.insertText("plane_api_invented");
  assert.equal(await page.getByLabel("Project key").inputValue(), "");
  assert.ok(await fits());
  await page.evaluate(() => document.body.classList.add("package-on"));
  await page.waitForFunction(() => !document.getElementById("list-window").open);
  assert.deepEqual(errors, []);
});
