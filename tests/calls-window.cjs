// Optional browser check: node tests/calls-window.cjs with Playwright available.
// Use only the shipped page and an invented, in-memory local Settings reply.
const playwright = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const read = file => fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static", file), "utf8");

async function check() {
  const browser = await playwright[process.env.BROWSER || "chromium"].launch({ executablePath: process.env.BROWSER_PATH });
  try {
    const page = await browser.newPage({ viewport: { width: 320, height: 680 } });
    page.setDefaultTimeout(4000);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => route.abort());
    await page.setContent(read("page.html").replace(/<script.*?script>|<link[^>]*>/g, ""));
    for (const file of ["page.css", "live-help.css", "controls.css", "setup.css"]) {
      await page.addStyleTag({ content: read(file) });
    }
    await page.evaluate(() => {
      document.body.className = "";
      const values = { call_start: "off", call_end: "auto", transcription: false, model: "small",
        device: "auto", language: "", inbox: "", live: false, summaries: false, live_help: false };
      const row = (name, group = "first") => ({ name, group, enabled: true, found: true, start: "same", end: "same" });
      const file = {
        values, defaults: values, models: [{ name: "small", here: true }], live_model: { name: "small", here: true },
        only_in_file: [], live_help_file: { state: "ready" }, download: { running: false }, claude: { choices: [] },
        session_watch: true, startup: false, programs: {
          rows: [row("Browsers"), row("Chrome", "browser"), row("Edge", "browser"), row("Zoom"), row("Signal", "more")],
          add: [{ file: "mint.exe", product: "Mint <b>Desktop</b>" }],
        },
      };
      window.fetch = async (url, opts) => {
        if (url === "/api/app/settings" && opts.method === "POST") window.sent = JSON.parse(opts.body);
        const data = url === "/api/app/settings" && !opts.method ? file : {};
        return { status: 200, json: async () => data };
      };
    });
    await page.addScriptTag({ content: read("controls.js") });
    await page.click("#app-settings");
    await page.waitForSelector("#settings[open]");
    assert.deepEqual(errors, []);
    assert.equal(await page.locator("#call-programs details[open]").count(), 0);
    assert.equal(await page.locator("#call-first > .call-row").count(), 2);
    assert.equal(await page.locator("#call-programs input:checked").count(), 5);
    assert.equal(await page.getByText("Signal", { exact: true }).isVisible(), false);
    await page.locator("#call-more summary").first().press("Enter");
    assert.ok(await page.getByText("Signal", { exact: true }).isVisible());
    const startup = page.locator("#set-startup");
    assert.ok(await startup.isDisabled());
    await page.locator("#call-first summary").first().press("Enter");
    await page.locator("#call-first details details summary").first().press("Enter");
    const start = page.getByLabel("Chrome — When a call starts");
    await start.selectOption("ask");
    assert.ok(await startup.isEnabled());
    await startup.check();
    await page.getByRole("checkbox", { name: "Browsers", exact: true }).uncheck();
    assert.ok(await startup.isDisabled());
    assert.ok(!await startup.isChecked());
    await page.getByRole("checkbox", { name: "Browsers", exact: true }).check();
    await start.selectOption("same");
    assert.ok(await startup.isDisabled());
    await page.locator("#call-first summary").first().press("Enter");
    await page.selectOption("#set-call_start", "ask");
    await page.locator("#set-startup").press("Space");
    await page.locator("#call-first summary").first().press("Enter");
    await page.getByRole("checkbox", { name: "Chrome" }).press("Space");
    assert.ok(await page.getByRole("checkbox", { name: "Edge" }).isChecked());
    const pick = page.getByLabel("Browsers — When it ends");
    assert.equal(await pick.inputValue(), "same");
    await pick.press("ArrowDown");
    await pick.press("ArrowDown");
    assert.equal(await pick.inputValue(), "ask");
    assert.equal(await page.locator("#call-add option").last().innerText(), "mint.exe — Mint <b>Desktop</b>");
    await page.selectOption("#call-add", "mint.exe");
    assert.ok(await page.locator("#settings").evaluate(el => el.scrollWidth <= el.clientWidth));
    await page.click("#settings-save");
    await page.waitForFunction(() => window.sent);
    const sent = await page.evaluate(() => window.sent);
    assert.deepEqual(sent.values, { call_start: "ask" });
    assert.equal(sent.startup, true);
    assert.deepEqual(sent.programs, ["Browsers|on|same|ask", "Chrome|off|same|same", "mint.exe|on|same|same"]);
    console.log("320px keyboard and save assertions passed");
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
check().catch(error => { console.error(error); process.exitCode = 1; });
