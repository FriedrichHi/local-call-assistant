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
      const picked = { folder: "/notes/Orchid", first: "/notes/Agenda & dates.md", second: "/notes/Brief.txt" };
      const selection = body.kind === "folder" ? ["folder"] : ["first", "second"];
      const rows = body.sources || [];
      const places = Object.fromEntries(rows.map(row => [row.id, row.path || picked[row.token]]));
      const summary = ["mine", ...(body.clients || []).map(c => c.id)].map(client => {
        const read = rows.filter(r => r.client === "mine" || r.client === client).map(r => r.id);
        return { client, read, send: rows.filter(r => r.client === "mine").map(r => r.id),
          hidden: rows.filter(r => !read.includes(r.id)).map(r => r.id) };
      });
      const answers = {
        "/api/app": { desktop: true },
        "/api/app/settings": { values: { model: "small" }, models: [{ name: "small", here: true }],
          live_model: { here: true }, live_help_file: { state: "ready" }, claude: { choices: [] },
          only_in_file: [], download: { running: false } },
        "/api/app/settings/check": { lines: ["Checked."] },
        "/api/app/settings/sources": {
          load: { digest: "one", clients: [], sources: [], picker: true, exists: false },
          folder: {},
          choose: { tokens: selection, names: selection.map(key => picked[key].split("/").pop()) },
          preview: { names: Object.fromEntries((body.clients || []).map(c => [c.id, c.names[0]])),
            places, summary, tokens: Object.fromEntries(rows.filter(r => r.token).map(r => [r.id, r.token + "-reviewed"])) },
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
  await page.keyboard.type("/notes/Orchid");
  assert.equal(await page.getByLabel("Full folder path").inputValue(), "/notes/Orchid");
  await tab();
  await tab();
  await page.keyboard.type("notes/old");
  await tab();
  const owner = page.getByLabel("Who is this for?");
  assert.equal(await owner.inputValue(), "");
  await page.keyboard.press("End");
  assert.equal(await owner.inputValue(), "client-1");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  const folder = page.getByLabel("Full folder path");
  await page.getByText("Chosen: Orchid. Review before saving.", { exact: true }).waitFor();
  assert.equal(await folder.getAttribute("placeholder"), "Orchid");
  assert.equal(await folder.inputValue(), "");
  await enter("list-preview");
  assert.equal(await focus(), "list-review-title");
  const draft = await page.evaluate(() => window.log.find((q) => q.action === "preview"));
  assert.deepEqual(draft.clients, [{ id: "client-1", names: ["Orchid", "Orchid GmbH"] }]);
  assert.deepEqual(draft.sources[0].never, ["notes/old"]);
  assert.deepEqual(draft.sources[0], { id: "source-1", kind: "folder", client: "client-1",
    token: "folder", never: ["notes/old"] });
  assert.match(await page.locator("#list-summary").innerText(), /can read from .*Orchid/);
  assert.ok(await fits());
  // A token is bound to the client. Use a typed path for the reassignment check.
  await folder.fill("/notes/Orchid");
  await enter("list-preview");
  assert.ok(await page.locator("#list-save").isVisible());
  page.once("dialog", async (d) => { assert.match(d.message(), /\/notes\/Orchid/); await d.accept(); });
  await page.getByRole("button", { name: "Remove client" }).press("Enter");
  assert.equal(await owner.inputValue(), "");
  assert.equal(await page.locator("#list-save").isVisible(), false);
  await enter("add-file");
  await page.getByLabel("Who is this for?").nth(1).selectOption("mine");
  await page.getByRole("button", { name: "Choose files" }).press("Enter");
  await page.getByText("Chosen: Brief.txt. Review before saving.", { exact: true }).waitFor();
  const files = page.getByLabel("Full file path");
  assert.equal(await files.count(), 2);
  assert.equal(await files.first().getAttribute("placeholder"), "Agenda & dates.md");
  assert.equal(await files.last().getAttribute("placeholder"), "Brief.txt");
  assert.equal(await page.getByLabel("Who is this for?").nth(2).inputValue(), "mine");
  await enter("list-preview");
  const latest = await page.evaluate(() => window.log.filter(q => q.action === "preview").at(-1));
  assert.deepEqual(latest.sources.slice(1), ["first", "second"].map((token, i) =>
    ({ id: "source-" + (i + 2), kind: "file", client: "mine", token })));
  assert.ok(await fits());
  assert.match(await page.locator("#list-summary").innerText(), /stay hidden.*Orchid/);
  await tab();
  assert.equal(await focus(), "list-save");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.getElementById("help-lines").textContent.includes("Checked"));
  const save = await page.evaluate(() => window.log.find((q) => q.action === "save"));
  assert.equal(save.digest, "one");
  assert.deepEqual(save.clients, []);
  assert.ok(!("client" in save.sources[0]));
  assert.deepEqual(save.sources.slice(1), latest.sources.slice(1).map(row =>
    ({ ...row, token: row.token + "-reviewed" })));
  assert.deepEqual(await page.evaluate(() => window.log.filter(q => q.action === "choose")
    .map(q => [q.kind, q.client])), [["folder", "client-1"], ["file", "mine"]]);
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
