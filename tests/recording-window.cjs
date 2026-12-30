// Offline. Run with node tests/recording-window.cjs and global Playwright.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { tmpdir } = require("node:os");
const { firefox } = require("playwright");

test("recording screen, with the offline recorder", async t => {
  const folder = mkdtempSync(path.join(tmpdir(), "lca-preview-"));
  t.after(() => rmSync(folder, {recursive:true, force:true}));
  execFileSync(process.env.PYTHON || "python3", ["-B", "-c",
    "from scripts.show_recording import *; import sys; [preview(Path(sys.argv[1])/s,s) for s in STATES]", folder],
    {stdio:"inherit",cwd:path.resolve(__dirname, "..")});
  const browser = await firefox.launch({executablePath:process.env.FIREFOX_PATH});
  const page = await browser.newPage({offline:true, reducedMotion:"reduce"});
  t.after(async () => { await page.close(); await browser.close(); });
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const field = page.locator("#call-question");
  const button = page.locator("#live-help-ask");
  const span = page.locator("#ask-span");
  const cards = page.locator(".card-item");
  async function scene(name, width=480, height=700) {
    await page.setViewportSize({width,height});
    await page.goto(pathToFileURL(path.join(folder,name,"index.html")).href);
    await page.locator("#rec-state").waitFor();
    await field.waitFor();
    await page.evaluate(() => {
      const original = window.fetch;
      window.posts = [];
      window.fetch = (url, opts) => {
        if (opts?.body) posts.push({url,...JSON.parse(opts.body)});
        return original(url, opts);
      };
    });
  }
  async function fits() {
    const wide = await page.evaluate(() => ["html","#recording","#rec-bar","#cards-list",".card-item"]
      .filter(s => {const e=document.querySelector(s); return e && e.scrollWidth > e.clientWidth+1;}));
    assert.deepEqual(wide, []);
  }
  await scene("recording", 320);
  await page.evaluate(() => {
    const display = showRecording;
    showRecording = () => {}; // hold the simulated stream on this question
    window.display = display;
    display({...recording.status, notice:{kind:"call", seconds:28, token:"question"}});
  });
  assert.match(await page.title(), /28 seconds/);
  assert.match(await page.locator("#end-reason").textContent(), /call seems to be over/);
  await fits();
  await page.locator("#end-keep").click();
  assert.deepEqual(await page.evaluate(()=>posts.find(p=>p.url.endsWith("/notice"))),
    {url:"/api/recorder/notice", job_id:"invented", token:"question", choice:"keep"});
  await page.evaluate(()=>display({...recording.status, notice:{kind:"quiet", seconds:null, token:"again"}}));
  assert.match(await page.title(), /10 minutes/);
  assert.equal(await page.locator("#end-time").textContent(), "");
  await page.evaluate(()=>display({...recording.status, notice:{kind:"playback", seconds:null, token:"third"}}));
  const question = "No program has used the microphone for 3 minutes. Is the call still on?";
  assert.equal(await page.locator("#end-reason").textContent(), question);
  assert.ok((await page.title()).includes(question));
  assert.equal(await page.locator("#end-time").textContent(), "");
  assert.equal(await page.locator("#end-keep").textContent(), "Keep recording");
  assert.equal(await page.locator("#end-stop").textContent(), "Stop now");
  await fits();
  const saved = "Stopped by itself at 15:04, when the call ended. Saved. The last 48 seconds were left out.";
  await page.evaluate(message=>display({state:"idle", sequence:"new", automatic:true, message}), saved);
  assert.equal(await page.locator("#end-message").textContent(), saved);
  await page.locator("#record-again").click();
  assert.equal(await page.locator("#record-consent input:checked[name=record-consent]").count(), 0);
  assert.ok(await page.locator("#record-button").isDisabled());
  assert.equal(await page.evaluate(()=>posts.filter(p=>p.url.endsWith("/start")).length), 0);
  const answer = page.locator('#record-consent input[value="only-me"]');
  await answer.focus();
  await page.evaluate(()=>display({state:"idle", sequence:"new", call_question:true}));
  assert.match(await page.locator("#start-notice[role=status]").innerText(), /Record this call/);
  assert.ok(await answer.evaluate(el=>document.activeElement===el));
  assert.ok(await page.locator("#record-button").isDisabled());
  await page.keyboard.press("Space");
  await page.selectOption("#device-microphone", "mic");
  await page.selectOption("#device-computer", "out");
  await page.locator("#record-button").press("Enter");
  await page.waitForFunction(()=>posts.some(p=>p.url.endsWith("/start")));
  const start = await page.evaluate(()=>posts.find(p=>p.url.endsWith("/start")));
  assert.equal(start.url, "/api/recorder/start");
  assert.equal(start.sequence, "new");
  assert.equal(start.state, "only-me");
  assert.ok(!("token" in start));
  await page.evaluate(()=>display({state:"idle", sequence:"next"}));
  assert.equal(await page.locator("#start-notice").textContent(), "");
  await scene("short");
  await field.focus();
  for (const selector of ["#live-help-ask", "#ask-span", ".card-item summary", ".card-item button", "#sound"]) {
    await page.keyboard.press("Tab");
    assert.ok(await page.evaluate(s=>document.activeElement.matches(s),selector),selector);
  }
  await page.locator("#rec-pause").click();
  await page.getByText("Continue",{exact:true}).click();
  await page.getByText("Pause",{exact:true}).waitFor();
  await scene("recording");
  await page.keyboard.press("/");
  assert.equal(await page.evaluate(()=>document.activeElement.id), "call-question");
  assert.equal(await field.getAttribute("maxlength"),"500");
  await field.fill("Frage");
  await field.press("Shift+Enter");
  await page.keyboard.type("zwei");
  assert.equal(await field.inputValue(),"Frage\nzwei");
  assert.equal(await span.inputValue(),"600");
  assert.equal(await page.evaluate(()=>posts.filter(p=>p.url.endsWith("/ask")).length),0);
  await field.press("Enter");
  await field.fill("Still typing");
  await cards.first().waitFor();
  assert.equal(await field.inputValue(),"Still typing");
  assert.equal(await page.evaluate(()=>document.activeElement.id), "call-question");
  assert.equal(await page.evaluate(()=>posts.find(p=>p.url.endsWith("/ask")).question),"Frage\nzwei");
  await field.fill("");
  assert.equal(await span.inputValue(),"90");
  await field.press("Enter");
  await cards.nth(1).waitFor();
  assert.equal(await page.evaluate(()=>posts.filter(p=>p.url.endsWith("/ask"))[1].question),"");
  await span.selectOption("all");
  await cards.first().getByText("Ask about this").click();
  await field.fill("Again");
  await field.press("Enter");
  await cards.nth(2).waitFor();
  assert.equal(await page.evaluate(()=>posts.filter(p=>p.url.endsWith("/ask"))[2].follow),"2");
  assert.equal(await span.inputValue(),"all");
  assert.ok(await page.locator("#overview").isHidden());
  assert.ok(await page.locator("#recordings").isHidden());
  await page.locator("#live-hide").click();
  await page.locator(".live-line").first().waitFor();
  await page.locator("#live-hide").click();
  assert.equal(await page.locator(".live-line").count(),0);
  await page.locator("#sound").click();
  for (const side of ["computer","microphone"]) {
    await page.locator("#change-"+side).click();
    for (const name of ["next","use","cancel"]) assert.ok(await page.locator("#"+name+"-"+side).isVisible());
    await page.locator("#cancel-"+side).click();
  }
  await page.locator("#sound").click();
  await page.locator("#search-open").click();
  await page.locator("#package-words").fill("Reise");
  await page.locator("#package-find").click();
  await page.locator("#package-found li").first().waitFor();
  await page.locator("#search-open").click();
  await field.fill("Private question");
  await page.locator("#web-start").click();
  assert.equal(await page.locator("#web-words").inputValue(),"Inselreise");
  await page.locator("#web-cancel").click();
  assert.ok(await page.evaluate(()=>posts.filter(p=>p.url.includes("web")).every(p=>!JSON.stringify(p).includes("Private"))));
  await page.locator("#cards-hide").click();
  assert.equal(await cards.count(),0);
  await page.locator("#cards-hide").click();
  await cards.first().waitFor();
  await page.locator('[data-choice="off"]').click();
  await page.waitForFunction(()=>document.querySelector("#call-question").disabled);
  assert.equal(await cards.count(),0);
  await page.locator("#help-change").click();
  await page.locator('[data-choice="already"]').click();
  await page.waitForFunction(()=>!document.querySelector("#call-question").disabled);
  assert.equal(await field.inputValue(),"");
  await page.locator("#rec-stop").click();
  await page.locator("#record").waitFor();
  assert.ok(await page.locator("#overview #package").isVisible());

  for (const width of [320,390]) {
    await scene("short",width);
    await cards.first().waitFor();
    await page.locator("#search-open").click();
    const panel = page.locator("#call-package");
    const remove = panel.getByRole("button",{name:"Remove source-1 from call"});
    const rows = panel.locator("#package-documents tbody tr");
    const fitsPanel = async () => {
      await fits();
      assert.ok(await panel.evaluate(e=>e.scrollWidth <= e.clientWidth+1), width+"px package");
    };
    await panel.getByRole("button",{name:"Add files",exact:true}).click();
    const preview = panel.locator("#addition-documents");
    await preview.waitFor();
    assert.match(await preview.innerText(),/agenda\.md/);
    assert.ok(await preview.getByRole("checkbox",{name:"Use Agenda"}).isChecked());
    assert.equal(await rows.count(),1);
    assert.equal(await remove.count(),0);
    await fitsPanel();
    await panel.getByRole("button",{name:"Use",exact:true}).click();
    await remove.waitFor();
    assert.equal(await preview.count(),0);
    assert.equal(await rows.count(),2);
    assert.match(await rows.last().textContent(),/agenda\.md/);
    assert.equal(await cards.count(),1);
    await fitsPanel();
    await remove.click();
    await remove.waitFor({state:"detached"});
    await cards.first().waitFor({state:"detached"});
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().textContent(),/reise\.md/);
    assert.ok(!(await panel.textContent()).includes("agenda.md"));
    await fitsPanel();
    const context = "/api/live-help/context";
    const requests = await page.evaluate(url=>posts.filter(p=>p.url===url),context);
    const base = {url:context,client:"mine",generation:1};
    assert.deepEqual(requests,[
      {...base,action:"pick",kind:"file"},
      {...base,action:"read",token:"selection",keep:false,sources:[]},
      {...base,action:"use",id:"preview",excluded:[]},
      {...base,generation:2,action:"remove",id:"source-1"},
    ]);
  }

  for (const [name, word] of Object.entries({starting:"Starting",paused:"Paused",saving:"Saving",
    silent:"Check recording",lost:"Check recording","both-lost":"Waiting for a device",disk:"Check recording",
    offline:"Check recording",writing:"Recording",unanswered:"Recording",off:"Recording",
    "no-model":"Recording","live-off":"Recording","no-claude":"Recording",error:"Recording"})) {
    await scene(name,390);
    await page.waitForFunction(word=>document.getElementById("rec-state").textContent===word,word);
    if (["silent","lost","both-lost"].includes(name)) assert.ok(await page.locator("#sound-devices").isVisible());
    if (["offline","saving","off","unanswered","no-model","no-claude","live-off","writing"].includes(name))
      assert.ok(await button.isDisabled(),name);
    if (name==="unanswered") assert.ok(await page.locator("#help-choices").isVisible());
    if (name==="error") await page.getByText(/Claude did not answer/).waitFor();
    assert.ok((await field.boundingBox()).y < 650);
    await fits();
  }
  for (const width of [320,390,480,720,1280]) {
    await scene("long",width);
    await page.emulateMedia({colorScheme:width%3 ? "dark" : "light"});
    const height = (await page.locator("#rec-bar").boundingBox()).height;
    assert.ok(height <= (width >= 720 ? 52 : 90), width+"px bar "+height);
    assert.ok(await page.locator("#live").isHidden());
    await cards.first().locator("summary").click();
    if (width === 390) {
      // Two lines at most, also with the names label.
      assert.ok((await page.locator("#live-help-choice").boundingBox()).height < 66);
    }
    assert.equal(await cards.first().locator(".sent").textContent(),
      await page.evaluate(()=>recording.status.cards[0].sent));
    await fits();
    await page.evaluate(()=>document.body.style.zoom="2");
    await fits();
  }
  await scene("long");
  await page.locator("#cards-list").evaluate(e=>e.scrollTop=150);
  await field.fill("Neue Frage");
  await field.press("Enter");
  await cards.nth(1).waitFor();
  assert.ok(await page.locator("#cards-list").evaluate(e=>e.scrollTop > 150));
  assert.deepEqual(errors,[]);
});
