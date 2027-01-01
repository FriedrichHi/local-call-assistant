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
      append() {}, querySelectorAll: () => [], replaceChildren(...children) { this.children = children; },
      focus() { document.activeElement = this; }, setAttribute(key, value) { this[key] = value; },
      classList: { toggle() {} },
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
  find("set-terms").value = "Vulori";
  find("detail").replaceChildren("old");
  await run("api = async () => { throw Error() }; loadPackage()");
  assert.ok(classes.has("package-unknown"));
  assert.ok(find("player").paused);
  assert.deepEqual(find("detail").children, []);
  assert.equal(find("settings").open, false);
  assert.equal(find("set-inbox").value, "");
  assert.equal(find("set-terms").value, "");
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
      append(...given) { this.children.push(...given); },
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
  assert.equal(list.children.length, 3); // the source, Pack, and the context picker
  assert.equal(list.children[2].class, "context-picker");
  assert.ok(list.children.every(Boolean));
});

function soundPage() {
  const view = page();
  view.run(`
    el = (tag, options) => ({tag, ...options});
    const saved = new Map();
    const localStorage = {getItem: key => saved.get(key), setItem: (key, value) => saved.set(key, value)};
    const mint = {id:"m1", name:"Mint", default:true}, blue = {id:"m2", name:"Blue"};
    const speakers = {id:"s1", name:"Cloud", default:true};
    const list = {microphone: [mint, blue], computer:[speakers]};
    const posts = [];
    api = async (path, body) => body ? posts.push({path, ...body}) : list;
    askForRecording = () => {};
    recording.status = {state:"idle", sequence:"one"};
    recording.question = {answer:()=> "only-me", remark:()=>"", summary:()=>false, liveHelp:()=> "off", liveHelpNote:()=>""};
    const active = {state:"recording", job_id:"call", level:{microphone:0,computer:0},
      lost:[], silent:[], devices:{microphone:mint, computer:speakers}};
  `);
  return view;
}

test("devices are visible by name before Start, and untouched defaults aren't saved", async () => {
  const html = fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/page.html"), "utf8");
  const form = html.split('<form id="record"')[1].split('</form>')[0];
  assert.ok(!form.includes("<details"));
  for (const side of ["microphone", "computer"]) assert.ok(form.includes(`id="device-${side}"`));
  const {find, run} = soundPage();
  await run("loadDevices()");
  assert.match(find("device-microphone").children[0].text, /Mint/);
  assert.match(find("device-computer").children[0].text, /Cloud/);
  await run("startRecording({preventDefault(){}})");
  assert.equal(run("saved.size"), 0);
  find("device-microphone").value = "m2";
  find("device-microphone").handlers.change();
  assert.equal(run("saved.size"), 0);
  await run("startRecording({preventDefault(){}})");
  assert.equal(run("JSON.stringify([...saved.values()])"), '["m2"]');
});

test("remembered choice, fallback, return, and a delayed list while choosing", async () => {
  const {find, run} = soundPage();
  const select = find("device-microphone");
  await run('saved.set("record-microphone","m2"); loadDevices()');
  assert.equal(select.value, "m2");
  await run("list.microphone = [mint]; loadDevices()");
  assert.equal(select.value, "m1");
  assert.match(find("fallback-microphone").textContent, /Mint/);
  await run("list.microphone.push(blue); loadDevices()");
  assert.equal(select.value, "m2");
  run("let done; api = () => new Promise(resolve => done = resolve)");
  const pending = select.handlers.pointerdown();
  select.value = "m1";
  select.handlers.change();
  run("done(list)");
  await pending;
  assert.equal(select.value, "m1");
});

test("Change targets this call, restores focus, and remembers only a successful change", async () => {
  const {find, run} = soundPage();
  run('showRecording(active)');
  const button = find("change-microphone");
  const select = find("next-microphone");
  const form = find("pick-microphone");
  await button.handlers.click();
  assert.equal(run("document.activeElement"), select);
  form.handlers.keydown({key:"Escape", preventDefault(){}});
  assert.ok(form.hidden);
  assert.equal(run("document.activeElement"), button);
  assert.equal(run("posts.length"), 0);
  await button.handlers.click();
  select.value = "m2";
  await form.handlers.submit({preventDefault(){}});
  assert.deepEqual(JSON.parse(run("JSON.stringify(posts[0])")),
    {path:"/api/recorder/change", job_id:"call", side:"microphone", device_id:"m2"});
  run('showRecording({...active, devices:{...active.devices,microphone:{...mint, failure:"It stopped."}}})');
  assert.match(find("result-microphone").textContent, /stopped/);
  assert.equal(run("saved.size"), 0);
  run('showRecording({...active, devices:{...active.devices,microphone:blue}})');
  assert.equal(find("using-microphone").textContent, "Blue");
  assert.equal(run('saved.get("record-microphone")'), "m2");
});

test("both devices lost offers a change without claiming the other side is running", () => {
  const {find, run} = soundPage();
  run('showRecording({...active, lost:sides, waiting_seconds:42})');
  assert.equal(find("rec-state").textContent, "Waiting for a device");
  assert.match(find("rec-warning").textContent, /Nothing is being recorded/);
  assert.match(find("rec-countdown").textContent, /42 seconds/);
  assert.match(find("warning-computer").textContent, /has stopped/);
  assert.equal(find("change-computer").disabled, false);
});

test("Enter sends the typed question, Shift+Enter and composing do not", async () => {
  const {find,run} = soundPage();
  run('showRecording({...active, live:{lines:[]}, live_help:{choice:"asked"}, help_revision:"yes", help_seconds:480})');
  const field = find("call-question");
  const span = find("ask-span");
  assert.equal(span.value, "90");
  field.value = "Where are the notes?";
  field.handlers.input();
  assert.equal(span.value, "600");
  assert.match(find("ask-info").textContent, /your question.*8 minutes/);
  const event = {key:"Enter", preventDefault() {this.prevented = true;}};
  for (const extra of [{shiftKey:true},{isComposing:true}]) {
    const key = {...event,...extra};
    await field.handlers.keydown(key);
    assert.ok(!key.prevented);
  }
  assert.equal(run("posts.length"),0);
  await field.handlers.keydown(event);
  assert.ok(event.prevented);
  assert.equal(run("posts[0].question"), "Where are the notes?");
  assert.equal(run("posts[0].revision"), "yes");
  assert.equal(span.value, "90");
  span.value = "all";
  span.handlers.change();
  field.value = "Another";
  field.handlers.input();
  assert.equal(span.value, "all");
  run('showRecording({...recording.status, help_revision:"no", live_help:{choice:"off"}})');
  assert.equal(field.value, "");
  assert.equal(field.disabled, true);
});

test("a new answer leaves the reader's typing alone and names a trimmed range", () => {
  const {find,run} = soundPage();
  const field = find("call-question");
  run('showRecording({...active, live:{lines:[]}, live_help:{choice:"asked"}, help_revision:"a"})');
  field.value = "Still here";
  field.focus();
  run('showRecording({...recording.status,seconds:10,silent:["microphone"]})');
  assert.equal(run("document.activeElement"),field);
  assert.equal(field.value,"Still here");
  assert.equal(find("sound-devices").hidden,false);
  const text = run(`el=(tag,attrs,...children)=>({tag,...attrs,children});
    JSON.stringify(cardNode({kind:"ask", asked:"Q",points:[],limited_from:461,seconds:1}))`);
  assert.match(text,/newest part fit.*07:41/);
});

test("the recorder stream controls both progress messages and the Off button", () => {
  const {find,run} = soundPage();
  const off = find("off");
  off.dataset.choice = "off";
  find("live-help-choice").querySelectorAll = () => [off];
  run('showRecording({...active, live_help:{choice:"off"}})');
  assert.equal(find("live-help-now").textContent, "Live help off");
  assert.equal(off.hidden, true);
  run('showRecording({...active, live:{lines:[{}]}, live_help:{choice:"asked"}, help_revision:"yes", help_seconds:800})');
  assert.equal(off.hidden, false);
  assert.match(find("ask-info").textContent, /newest text that fits.*90 seconds/);
  const field = find("call-question");
  field.value = "Deadline?";
  field.handlers.input();
  assert.match(find("ask-info").textContent, /your question.*newest.*matching parts.*last 10 minutes.*samples/);
  const message = find("cards-message");
  run('showRecording({...recording.status, card_busy:true})');
  assert.equal(message.textContent, "");
  run('showRecording({...recording.status, card_phase:"filter"})');
  assert.equal(message.textContent, "Taking out names on this computer ...");
  run('showRecording({...recording.status, card_phase:"claude"})');
  assert.equal(message.textContent, "Waiting for Claude ...");
  run('showRecording({...recording.status, card_busy:false, card_phase:null})');
  assert.equal(message.textContent, "");
  run('showRecording({...recording.status, live_help:{choice:"off"}})');
  assert.equal(off.hidden, true);
});

test("a sampled card shows its coverage and exact message as plain text", () => {
  const {run} = soundPage();
  const tree = run(`el=(tag,attrs,...children)=>({tag,...attrs,children});
    cardNode({kind:"ask", asked:"Q",points:[],seconds:1, sent:"<word> [gap]",
      coverage:"Used 9 of 62 minutes: the newest part and what fits your question."})`);
  assert.equal(tree.children[1].text, "Used 9 of 62 minutes: the newest part and what fits your question.");
  const details = tree.children.find(child => child?.tag === "details");
  assert.equal(details.children[0].text, "What was sent");
  assert.equal(details.children[1].text, "Names: taken out");
  assert.equal(details.children.find(child => child.tag === "pre").text, "<word> [gap]");
  const web = run('cardNode({kind:"web", words:"Mira", sent:"Search words: Mira", results:[], remove_names:false})');
  const sent = web.children.find(child => child.tag === "details");
  assert.equal(sent.children[1].text, "Names: sent as they are");
  assert.equal(sent.children[2].text, "Search words: Mira");
});

test("a yes sends the versions on screen and the two model errors stay separate", async () => {
  const {find,run} = soundPage();
  for (const id of ["live-strict", "live-keep", "live-web-words"]) find(id).children = [];
  run(`const modes = {summary_remove_names:true, live_help_remove_names:true, web_remove_names:false};
       showRecording({state:"idle", sequence:"one", name_choices:modes})`);
  find("ask").open = true;
  run('showRecording({...recording.status, name_choices:{...modes, live_help_remove_names:false}})');
  assert.equal(find("live-strict").hidden, false);
  await run("startRecording({preventDefault(){}})");
  assert.equal(run("posts[0].live_help_remove_names"), true);
  assert.equal(run("posts[0].web_remove_names"), false);
  assert.equal(run("posts[0].summary_remove_names"), true);
  run(`showRecording({...active, name_choices:modes, live:{lines:[{}]}, live_help:{choice:"asked"},
       help_revision:"yes", remove_names:true, web_remove_names:false, names_problem:"missing"})`);
  assert.equal(find("web-start").disabled, false);
  assert.ok(find("live-help-ask").disabled);
  assert.match(find("live-help-names").textContent, /Names: taken out.*Web.*Names: sent as they are/);
  run(`showRecording({...recording.status, names_problem:"", web_names_problem:"missing"})`);
  assert.ok(find("web-start").disabled);
  assert.ok(!find("live-help-ask").disabled);
});

for (const [held, confirmed, only] of [["note", true, true], ["transcription", true, true],
  ["analysis", true, false], [null, false, false]]) {
  test(`confirming with ${held || "no answer yet"} held ${only ? "leaves" : "asks about"} the summary`, async () => {
    const {run} = page();
    const [asked, sent] = await run(`(async () => {
      let asked, sent, click;
      el = () => ({ addEventListener: (event, handler) => { click = handler; } });
      consentQuestion = (...given) => { asked = given; return { node: null, answer: () => "only-me",
        remark: () => "", summary: () => false, remove: true }; };
      api = async (path, body) => { sent = body; };
      confirmCard({ job_id: "j", confirmed: ${confirmed}, destinations: "shown", held_destination: ${JSON.stringify(held)} }, work => work);
      await click();
      return [asked[4], sent];
    })()`);
    assert.equal(asked, !only);
    assert.equal(sent.destinations, "shown");
    assert.equal(sent.destinations_only, only ? true : undefined);
    assert.equal("summary" in sent, !only);
  });
}

test("the open live choices show the submitted modes and warn before loosening", async () => {
  const {find,run} = soundPage();
  for (const id of ["live-strict", "live-keep", "live-web-words"]) find(id).children = [];
  run(`const modes = {summary_remove_names:true, live_help_remove_names:false, web_remove_names:true};
       showRecording({...active, live_help:{choice:"off"}, name_choices:modes})`);
  const proposal = find("help-proposed");
  assert.match(proposal.textContent, /Ask.*sent as they are.*Web.*taken out/);
  assert.doesNotMatch(proposal.textContent, /currently/);
  run(`showRecording({...recording.status, live_help:{choice:"asked"}, help_revision:"yes", consent_revision:"record",
      remove_names:true, web_remove_names:true})`);
  find("help-change").handlers.click();
  assert.match(proposal.textContent, /currently/);
  find("call-script").open = true;
  run('showRecording({...recording.status, name_choices:{...modes, live_help_remove_names:true}})');
  assert.match(proposal.textContent, /Ask.*sent as they are.*Web.*taken out/);
  await run('chooseLiveHelp("already")');
  assert.equal(run("posts[0].consent_revision"), "record");
  assert.equal(run("posts[0].live_help_remove_names"), false);
  assert.equal(run("posts[0].web_remove_names"), true);
});

test("both Web presses carry the revision from the proposal and label the exception", async () => {
  const {find, run} = soundPage();
  run(`showRecording({...active, live_help:{choice:"asked"}, help_revision:"a"});
       api = async (path, body) => path.endsWith("web-words") ? {words:"Mira", revision:"b"}
         : (posts.push(body), {private:["Mira"], confirm:"token"})`);
  await find("web-start").handlers.click();
  for (const confirm of ["", "token"]) {
    await find("web-form").handlers.submit({preventDefault(){}});
    assert.equal(run("posts.at(-1).revision"), "b");
    assert.equal(run("posts.at(-1).confirm"), confirm);
  }
  const web = run(`el=(tag,attrs,...children)=>({tag,...attrs,children});
    cardNode({kind:"web", results:[], remove_names:true, private_confirmed:true})`);
  assert.equal(web.children[1].children[1].text, "Private words sent as confirmed");
});

for (const offline of [false, true]) test("refused controls disabled before refresh, offline=" + offline, async () => {
  const {run, find, classes} = page();
  classes.clear(); // no package is open
  const control = {disabled:false};
  find("detail").querySelectorAll = () => [control];
  await run(`
    const location = {hash:"#j"};
    document.body.classList.toggle = () => {};
    byId("detail").querySelector = () => true;
    const job = {job_id:"j", confirmed:true, summaries_by:"Claude", destinations:"old",
      stages:{note:{status:"pending"}, analysis:{status:"pending"}, transcription:{status:"pending"}}, segments:[], messages:[]};
    let sent, approve, disabledAtRefresh;
    el = (tag,attrs) => {
      if (attrs?.text === "Let Claude write a summary") approve = attrs.on.click;
      return {};
    };
    job.started_at = "2026-01-01";
    api = async (path, body) => {
      if (!body) {
        disabledAtRefresh = byId("detail").querySelectorAll()[0].disabled;
        if (${offline}) throw Error("offline");
        return {...job, destinations:"new"};
      }
      sent = body.destinations;
      readAnswer(409, {error:"Check again"});
    };
    shown = "jold";
    showDetail(job);
    approve()
  `);
  assert.equal(run("sent"), "old");
  assert.ok(run("disabledAtRefresh"));
  if (offline) assert.ok(control.disabled);
  else assert.match(run("shown"), /"new"/);
});

test("Continue names the displayed pause, Pause needs no id", async () => {
  const {find,run} = soundPage();
  run('showRecording(active)');
  await find("rec-pause").handlers.click();
  run('showRecording({...active, state:"paused", pause_id:"pause-one"})');
  await find("rec-pause").handlers.click();
  assert.equal(run("posts[0].pause_id"), undefined);
  assert.equal(run("posts[1].pause_id"), "pause-one");
});

test("a private window restores both choices, but local choices and available devices win", async () => {
  const {find, run} = soundPage();
  await run(`
    blue.id = "b".repeat(64);
    list.computer.push({id:"c".repeat(64), name:"Headset"});
    list.preferences = {microphone:blue.id, computer:"c".repeat(64)};
    loadDevices()
  `);
  assert.equal(find("device-microphone").value, "b".repeat(64));
  assert.equal(find("device-computer").value, "c".repeat(64));
  assert.equal(run("posts.length"), 0);
  await run('saved.set("record-microphone", "m1"); list.computer.pop(); loadDevices()');
  assert.equal(find("device-microphone").value, "m1");
  assert.equal(find("device-computer").value, "s1");
  assert.match(find("fallback-computer").textContent, /Cloud/);
  await run('saved.clear(); blue.id = list.preferences.microphone = "bad"; loadDevices()');
  assert.equal(find("device-microphone").value, "m1");
});

test("form close and browser unload warn only for recording or package changes", async () => {
  const {find, run} = page();
  find("recording").hidden = true;
  run('window.addEventListener = (name, fn) => window[name] = fn; let setTimeout = () => {};');
  run(fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8"));
  function check(expected) {
    const question = run("window.pageCloseQuestion()");
    if (expected) assert.match(question, expected);
    else assert.equal(question, "");
    assert.equal(run(`(() => {
      const e = {preventDefault() { this.prevented = true; }};
      window.beforeunload(e);
      return !!e.prevented;
    })()`), !!expected);
  }
  check();
  find("recording").hidden = false;
  check(/recording.*stopped and saved/i);
  find("recording").hidden = true;
  run("showPackage = () => {}; document.body.classList.toggle = () => {};");
  for (const state of [{stage:"packing"}, {stage:"searching", addition:{id:1}}, {stage:"searching"}, {stage:"pick"}]) {
    await run(`api = async () => (${JSON.stringify(state)}); loadPackage()`);
    check(state.stage === "packing" || state.addition ? /package/i : null);
  }
  run("let done; api = () => new Promise(resolve => done = resolve); packageAction('/api/live-help/start', {})");
  check(/package/i);
});

test("sign-in clears the one-use code before sending it and needs no file instructions", () => {
  const static = path.join(__dirname, "../src/local_call_assistant/web/static");
  const calls = [];
  vm.runInNewContext(fs.readFileSync(path.join(static, "sign-in.js"), "utf8"), {
    document: { getElementById: () => ({addEventListener(){}}) },
    location: {hash:"#invented", pathname:"/sign-in"},
    history: {replaceState: (_, __, address) => calls.push(address)},
    fetch: (url, options) => { calls.push([url, JSON.parse(options.body)]); return new Promise(() => {}); },
  });
  assert.deepEqual(calls, ["/sign-in", ["/api/sign-in", {code:"invented"}]]);
  assert.doesNotMatch(fs.readFileSync(path.join(static, "sign-in.html"), "utf8"), /notepad|LOCALAPPDATA/i);
});

test("accepted close waits for one Stop for the job in the question", async () => {
  const {find, run} = page();
  run(`
    let reply, stopped = [];
    const fetch = async (path, options) => {
      if (path === "/api/recorder/stop") {
        stopped.push(JSON.parse(options.body).job_id);
        await new Promise(resolve => reply = resolve);
      }
      return { status: path === "/api/recorder/stop" ? 200 : 409, json: async () => ({}) };
    };
    const setTimeout = () => {};
  `);
  run(fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8"));
  find("page-closing").showModal = () => { find("page-closing").open = true; };
  find("recording").hidden = true;
  find("package").dataset.changing = "yes";
  run("window.pageCloseQuestion()");
  assert.equal(run("window.pageClosing()"), true);
  find("recording").hidden = false;
  find("recording").dataset.job = "first";
  run("window.pageCloseQuestion()");
  find("recording").dataset.job = "later";
  assert.equal(run("window.pageClosing()"), false);
  assert.ok(find("page-closing").open);
  assert.equal(run("window.pageClosing.done"), false);
  assert.equal(run("stopped.join()"), "first");
  run("reply()");
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(run("window.pageClosing.done"), true);
});

for (const [name, reply, state, done] of [
  ["a refused Stop", "refused", "recording", "failed"],
  ["an unreachable program", "unreachable", "saving", "failed"],
  ["no reply while recording", "none", "recording", "failed"],
  ["no reply while saving", "none", "saving", true],
]) {
  test(`${name} ${done === true ? "closes" : "keeps the window open and says so"}`, async () => {
    const {find, run} = page();
    run(`
      let late, stops = 0;
      const setTimeout = (work) => { late = work; };
      const fetch = async (path) => {
        if (path !== "/api/recorder/stop") return { status: 409, json: async () => ({}) };
        stops++;
        if ("${reply}" === "none") await new Promise(() => {});
        if ("${reply}" === "unreachable") throw Error();
        return { status: 409, json: async () => ({}) };
      };
    `);
    run(fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8"));
    find("page-closing").showModal = () => {};
    find("recording").hidden = false;
    Object.assign(find("recording").dataset, {job: "one", state});
    run("window.pageCloseQuestion()");
    assert.equal(run("window.pageClosing()"), false);
    if (reply === "none") run("late()");
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(run("window.pageClosing.done"), done);
    if (done === true) return;
    assert.match(find("page-closing-text").textContent, /may still be running/);
    assert.equal(find("page-closing-stay").hidden, false);
    assert.match(run("window.pageCloseQuestion()"), /anyway/);
    assert.equal(run("window.pageClosing()"), true); // the second close is never refused
    find("page-closing").handlers.close(); // kept open instead: the next close stops again
    assert.match(run("window.pageCloseQuestion()"), /stopped and saved/);
    assert.equal(run("window.pageClosing()"), false);
    assert.equal(run("stops"), 2);
  });
}

test("a reload during the wait cannot confirm the stop with another recording", async () => {
  const {find, run} = page();
  run(`
    let late;
    const setTimeout = (work) => { late = work; };
    const fetch = async (path) => path === "/api/recorder/stop" ? new Promise(() => {}) : { status: 409, json: async () => ({}) };
  `);
  run(fs.readFileSync(path.join(__dirname, "../src/local_call_assistant/web/static/controls.js"), "utf8"));
  find("page-closing").showModal = () => {};
  find("recording").hidden = false;
  find("recording").dataset.job = "one";
  run("window.pageCloseQuestion(); window.pageClosing()");
  Object.assign(find("recording").dataset, {job: "two", state: "saving"});
  run("window.pageCloseQuestion()"); // what beforeunload does
  run("late()");
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(run("window.pageClosing.done"), "failed");
});

test("an open package loads the overview, so a recording can start from a recording's address", async () => {
  const {find, classes, run} = page();
  classes.clear();
  run(`
    const location = {hash:"#one"};
    document.body.classList.toggle = (name, on) => document.body.classList[on ? "add" : "remove"](name);
    showList = () => {}; askForRecording = () => {};
    let details = 0, start, stage = "searching";
    showDetail = () => details++;
    showPackage = () => {};
    recording.status = {state:"idle"};
    recording.question = {answer:()=>"only-me", summary:()=>false, remark:()=>"", liveHelp:()=>"off", liveHelpNote:()=>""};
    api = async (path, body) => {
      if (body) { start = body; return {}; }
      if (path === "/api/live-help") return {stage, generation: 1};
      return path === "/api/jobs" ? {destinations:"shown", audio_destination:"local"} : {job_id:"one", audio_destination:"local"};
    };
    const event = { preventDefault(){} };
  `);
  await run("refresh()");
  assert.equal(run("details"), 1);
  await run("loadPackage()");
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(classes.has("package-on"));
  await run("startRecording(event)");
  assert.equal(run("start.destinations"), "shown");
  assert.equal(run("location.hash"), "#one");
  classes.clear(); // the package ended: the recording comes back
  await run("refresh()");
  assert.equal(run("details"), 2);
});

test("a new overview clears both answers and a refused upload keeps the file", async () => {
  const {find, run} = page();
  const file = { name: "test.wav" };
  find("file").files = [file];
  run(`
    const location = {hash:""};
    document.body.classList.toggle = () => {};
    showList = () => {};
    recording.status = {state:"idle"};
    consentQuestion = () => ({
      node:{}, answer:()=>"", summary:()=>false, remark:()=>"", remove:true,
      liveHelp:()=>"off", liveHelpNote:()=>"",
    });
    let overview = {destinations:"one", audio_destination:"local", summaries_by:"Claude"};
    let start, headers;
    api = async (path, body) => body ? start = body : overview;
    class XMLHttpRequest {
      upload = {};
      open() { headers = {}; }
      setRequestHeader(key, value) { headers[key] = value; }
      send() { this.status = 409; this.onload(); }
    }
    const event = { preventDefault(){} };
  `);
  await run("refresh()");
  run(`chooseFile(); askForRecording();
    add.question.summary = () => true;
    recording.question.answer = () => "only-me";
    overview.destinations = "two";`);
  await run("refresh()");
  assert.equal(run("add.question.summary()"), false);
  assert.equal(run("recording.question.answer()"), "");
  assert.match(find("add-message").textContent, /changed/i);
  await run('recording.question.answer = () => "only-me"; startRecording(event)');
  assert.equal(run("start.destinations"), "two");
  await run('add.question.answer = () => "only-me"; overview.destinations = "three"; submitAdd(event)');
  assert.equal(run('headers["X-Destinations"]'), "two");
  assert.equal(run("add.question.answer()"), "");
  assert.equal(run("add.file"), file);
  assert.equal(find("file").disabled, false);
});

test("text seeks except on selection or drag, with one time button and a quiet play mark", () => {
  const {run, find} = page();
  run(`
    el = (tag, options, ...children) => ({tag, ...options, children});
    let selected = false;
    window.getSelection = () => ({isCollapsed: !selected});
    const line = transcriptLine({start:3, end:5, text:"Some words"});
  `);
  const [button, span] = run("line.children");
  assert.equal(button.tag, "button");
  assert.equal(span.tag, "span");
  assert.equal(span.tabindex, undefined);
  const player = find("player");
  player.play = async () => {};
  const at = (x, detail = 1) => ({clientX:x, clientY:10, detail});
  span.on.mousedown(at(10)); // dragged over the words
  span.on.click(at(30));
  run("selected = true"); // a click that only drops an old selection
  span.on.mousedown(at(10));
  run("selected = false");
  span.on.click(at(10));
  assert.equal(player.currentTime, undefined);
  for (const paused of [true, false]) { // a double click selects a word, and the player is as before
    Object.assign(player, {currentTime:7, paused});
    player.play = async () => { player.paused = false; };
    player.pause = () => { player.paused = true; };
    span.on.mousedown(at(10));
    span.on.click(at(10));
    assert.equal(player.currentTime, 3);
    run("selected = true");
    span.on.mousedown(at(11, 2));
    span.on.click(at(11, 2));
    run("selected = false");
    assert.deepEqual([player.currentTime, player.paused], [7, paused]);
  }
  span.on.click(at(10)); // played, and later a double click on selected words: nothing to take back
  player.currentTime = 20;
  run("selected = true");
  span.on.click(at(10));
  span.on.click(at(10, 2));
  run("selected = false");
  assert.equal(player.currentTime, 20);
  span.on.mousedown(at(10)); // the hand moved a little
  span.on.click(at(12));
  assert.equal(player.currentTime, 3);
  player.currentTime = 0;
  span.on.click(at(10)); // a device that sends only a click
  assert.equal(player.currentTime, 3);
  player.currentTime = 0;
  button.on.click();
  assert.equal(player.currentTime, 3);
  let marked;
  find("transcript").children = [{classList:{toggle: (_, on) => marked = on}}];
  const events = run("playerCard({confirmed:true,segments:[{start:3,end:5}]}).on");
  events.play({target:player});
  assert.equal(marked, true);
  player.currentTime = 5;
  events.timeupdate({target:player});
  assert.equal(marked, false);
  player.paused = true;
  player.currentTime = 4;
  events.pause({target:player});
  assert.equal(marked, false);
});

test("the recording row explains a lost connection and offers the existing retry", () => {
  const {run} = page();
  run(`
    el = (tag, options, ...children) => ({tag, ...options, children});
    const message = "The connection to the second computer was lost, but your recording is safe here. Try again.";
    const job = {confirmed:true, segments:[], stages:{analysis:{}, note:{},
      transcription:{status:"failed", error:"HomeserverError: " + message}}};
  `);
  assert.equal(run("state(job)[0]"), run("message"));
  assert.equal(run("results(job, f => f)[0].children.at(-1).text"), "Try again");
});

test("a name is text on every matching line, only saved to this job, and clearing restores the number", async () => {
  const {run, find} = page();
  run(`
    el = (tag, options, ...children) => ({tag, ...options, children,
      addEventListener(event, fn) { this[event] = fn; }});
    const posts = [];
    api = async (path, body) => posts.push({path, ...body});
    const job = { job_id:"abc", transcript_revision:"one", segments:[
      {text:"Speaker 1: Blue", speaker:0}, {text:"You: Grey"}, {text:"Speaker 1: Red", speaker:0}],
      voices:[{speaker:0, name:"", seconds:8, sample:[2,6]}] };
    const items = job.segments.map(transcriptLine);
    const row = voiceFields(job, items).children[0];
    const input = row.children[0];
    const words = () => items.map(i => i.children[1].textContent || i.children[1].text).join("|");
  `);
  assert.equal(run("input.placeholder"), "Speaker 1");
  assert.match(run("voiceFields(job, items).children.at(-1).text"), /Unreliable when several people talk over each other/);
  assert.equal(run("input.maxlength"), 60);
  await run('input.value = "<b>Zela</b>"; input.blur()');
  assert.equal(run("words()"), "<b>Zela</b>: Blue|You: Grey|<b>Zela</b>: Red");
  assert.deepEqual(JSON.parse(run("JSON.stringify(posts)")),
    [{path:"/api/jobs/abc/speaker", revision:"one", speaker:0, name:"<b>Zela</b>"}]);
  await run('input.value = ""; input.blur()');
  assert.equal(run("words()"), "Speaker 1: Blue|You: Grey|Speaker 1: Red");
  const player = find("player");
  player.play = async () => {};
  run("row.children[2].on.click()");
  assert.equal(player.currentTime, 2);
  player.currentTime = 6;
  find("transcript").children = [];
  run("playerCard({confirmed:true,segments:[]}).on.timeupdate({target:byId('player')})");
  assert.equal(player.paused, true);
});
