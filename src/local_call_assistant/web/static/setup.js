"use strict";

// The first start of the installed program: welcome, choices, summary, progress, finish.
// Nothing is downloaded before the button on the summary. This file does not depend on
// page.js, and on another device, or started from the source folder, it does nothing.
(() => {
  const byId = (id) => document.getElementById(id);
  const POLL_MS = 500;
  const RESTART_TRIES = 60;
  const LATER = "lca-setup-later";
  const KNOWN_MS = 100;
  const STEPS = ["Welcome", "Your choices", "Summary", "Download", "Done"];
  const STATE_WORDS = { waiting: "Waiting", running: "In progress", done: "Done", failed: "Stopped here" };
  const PRIVACY = "https://github.com/FriedrichHi/local-call-assistant/blob/main/docs/privacy-and-consent.md";
  // Drawn here, not a file. Its colors are the page's own (page.css), so it follows light and dark.
  const PICTURE = `<svg viewBox="0 0 640 190" role="img" aria-label="An example. In a call you ask whether everyone agrees. You confirm it in the program. Then a transcript is written on this computer.">
<g fill="none" stroke="var(--rope)" stroke-width="1.3"><path d="M168 78C200 78 205 70 236 70M168 84C200 84 205 80 236 80M168 90C200 90 205 90 236 90M168 102C200 102 205 110 236 110M168 108C200 108 205 120 236 120"/><path d="M404 70C435 70 440 62 470 62M404 80C435 80 440 76 470 76M404 90C435 90 440 90 470 90M404 110C435 110 440 118 470 118M404 120C435 120 440 132 470 132"/><path d="M168 96C200 96 205 100 236 100M404 100C435 100 440 104 470 104" stroke="var(--gold)" stroke-width="3"/></g>
<g fill="var(--surface)" stroke="var(--line)" stroke-width="1.5"><path d="M10 28h138a10 10 0 0 1 10 10v32a10 10 0 0 1-10 10H40l-14 13V80H10a10 10 0 0 1-10-10V38a10 10 0 0 1 10-10z" transform="translate(6 0)"/><path d="M44 106h112a10 10 0 0 1 10 10v22a10 10 0 0 1-10 10h-6v13l-14-13H44a10 10 0 0 1-10-10v-22a10 10 0 0 1 10-10z"/><rect x="236" y="34" width="168" height="122" rx="10"/></g>
<g fill="var(--ink)" font-size="13"><text x="20" y="50">May I record this</text><text x="20" y="67">for my notes?</text><text x="48" y="131">Yes, that's fine.</text><text x="252" y="62" font-weight="700" font-size="14">Has everyone</text><text x="252" y="80" font-weight="700" font-size="14">agreed?</text></g>
<rect x="252" y="100" width="66" height="34" rx="17" fill="var(--gold)"/><text x="285" y="121.5" text-anchor="middle" font-size="13" font-weight="700" fill="#082e2b">Yes</text><rect x="326" y="100" width="62" height="34" rx="17" fill="none" stroke="var(--line)" stroke-width="1.5"/><text x="357" y="121.5" text-anchor="middle" font-size="13" fill="var(--ink)">No</text>
<path d="M470 42a8 8 0 0 1 8-8h154a8 8 0 0 1 8 8v106a8 8 0 0 1-8 8H478a8 8 0 0 1-8-8z" fill="#052f2c"/><path d="M470 42a8 8 0 0 1 8-8h154a8 8 0 0 1 8 8v16H470z" fill="#12493f"/><g fill="#5fa892"><circle cx="482" cy="46" r="3"/><circle cx="492" cy="46" r="3"/><circle cx="502" cy="46" r="3"/></g>
<g fill="#f3f8f5" font-size="12.5"><text x="555" y="50.5" text-anchor="middle">Transcript</text><text x="484" y="82">0:04  Good morning.</text><text x="484" y="102">0:07  Shall we start?</text><text x="484" y="122">0:09  Yes, the plan first.</text></g></svg>
<p>The picture shows an example.</p><ol><li><strong>You ask</strong><span>everyone in the call, every time</span></li><li><strong>You confirm</strong><span>that they agreed, before it records</span></li><li><strong>It writes</strong><span>the transcript, on this computer</span></li></ol>`;
  let state = null;       // what the program says: /api/app/setup
  let choice = null;      // { model, card }
  let step = 0;
  let spoken = "";
  let timer = null;
  let run = 0;            // which chain of questions counts; an older one ends by itself
  let screen = 0; // counts the screens shown, so that a late answer finds out it is late
  let shown = null; // the run whose progress or error is on the screen
  let opening = 0; // counts the questions that open the setup; only the last one counts
  let starting = false;

  function el(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) {
      if (name === "text") node.textContent = value;
      else if (name === "class") node.className = value;
      else if (value === true) node.setAttribute(name, "");
      else if (value !== false && value != null) node.setAttribute(name, value);
    }
    node.append(...children.filter((child) => child != null && child !== false));
    return node;
  }

  async function ask(path, body) {
    const options = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    try {
      const response = await fetch(path, options);
      return { status: response.status, answer: await response.json().catch(() => ({})) };
    } catch {
      return { status: 0, answer: {} };
    }
  }

  const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
  const size = (megabytes) => (megabytes >= 1000 ? (megabytes / 1024).toFixed(1) + " GB" : megabytes + " MB");
  const model = (name) => state.models.find((one) => one.name === name);
  /** What the choice downloads, as the program worked it out. The page adds nothing up itself. */
  const plan = () => state.plans[choice.model][choice.card && state.card ? "card" : "no_card"];

  /** A small button that opens an explanation in place, and closes it again. */
  function info(about, id, ...paragraphs) {
    const more = el("div", { class: "more", id, hidden: true }, ...paragraphs.filter(Boolean).map((text) => el("p", { text })));
    const button = el("button", { type: "button", class: "info", "aria-expanded": "false", "aria-controls": id,
      "aria-label": "More about " + about, text: "i" });
    button.addEventListener("click", () => {
      more.hidden = !more.hidden;
      button.setAttribute("aria-expanded", String(!more.hidden));
    });
    return { button, more };
  }

  function actions(...buttons) {
    return el("div", { class: "actions" }, ...buttons);
  }

  /** A note that is no trouble: it begins with its name and has no color. */
  function goodToKnow(text) {
    return el("p", { class: "risk" }, el("b", { text: "Good to know:" }), " " + text);
  }

  /** How it goes, as a small picture with three captions. In a narrow window the
   *  captions stand alone (setup.css). The words in it are an example, not a call. */
  function picture() {
    const figure = el("figure", { class: "way" });
    figure.innerHTML = PICTURE;
    return figure;
  }

  function button(text, act, main = false) {
    const node = el("button", { type: "button", class: main ? "primary" : "", text });
    node.addEventListener("click", act);
    return node;
  }

  // ----- the frame of every step ---------------------------------------------------------

  function show(number, title, ...body) {
    step = number;
    screen += 1; // whatever still waits for an answer belongs to the screen before
    // Every step by its name: the ones behind, the one this is, and what is still to come.
    byId("setup-stages").replaceChildren(...STEPS.map((name, index) => el("li", {
      class: index < number ? "past" : "", "aria-current": index === number ? "step" : null },
      el("span", { text: name }), index < number && el("span", { class: "sr", text: " done" }))));
    byId("setup-title").textContent = title;
    byId("setup-body").replaceChildren(...body.filter((part) => part != null && part !== false));
    byId("first-start").hidden = false;
    // The page below is hidden by this class alone (setup.css). Which of its parts is
    // open stays the business of page.js.
    document.body.classList.add("in-setup");
    if (behindPackage()) return; // out of sight: the page stays where its reader is
    byId("setup-title").focus(); // a new step starts at its heading, also for a screen reader
    window.scrollTo(0, 0);
  }

  function leave() {
    clearTimeout(timer);
    run += 1;
    screen += 1;
    byId("first-start").hidden = true;
    document.body.classList.remove("in-setup");
    note();
    byId("app-settings").focus(); // the button that was pressed is gone with its step
  }

  /** On the page itself: a quiet line while the setup is still to do. */
  function note() {
    const open = state && state.needed && !state.running;
    byId("setup-note").hidden = !open;
  }

  /** A package for a call comes first (page.js): the screen may be shared, the setup names
   *  folders, and it would cover the search. While one is open, or until the page knows
   *  whether one is, setup.css keeps every step out of sight and leaves the page as it is.
   *  What runs goes on, and the setup is back at its step when the package has ended. */
  const behindPackage = () => document.body.matches(".package-on, .package-unknown");

  // ----- 1: welcome --------------------------------------------------------------------------

  function welcome() {
    const why = {
      outdated: "This version needs newer speech parts than the ones on this computer.",
      unfinished: "The setup was not finished the last time. What is already on this computer is used again.",
    }[state.reason];
    show(0, "Calls become transcripts, on your own computer",
      el("p", { text: "The app opens in a window of its own only when you ask it to, and asks before it ever uses your browser. To record calls and to write transcripts it still needs its speech parts and a speech model. They are not in the installer, so that you see what is downloaded before it happens." }),
      why && el("p", { text: why }),
      el("ol", { class: "plain" },
        el("li", { text: "You choose a speech model." }),
        el("li", { text: "You see what is downloaded, how large it is, from where and under which license." }),
        el("li", { text: "Only after your yes it is downloaded and tried out." })),
      el("p", { class: "soft", text: "Your recordings and your settings stay as they are." }),
      // No way back from the first page, so the main button comes first here.
      actions(button("Go on", choices, true), button("Not now", later)),
      picture(),
      where());
  }

  function later() {
    sessionStorage.setItem(LATER, "1");
    leave();
  }

  // ----- 2: choices ----------------------------------------------------------------------------

  /** How long the measured call took, in words that are no more exact than one measurement. */
  const took = (seconds) => {
    if (seconds < 60) return "about " + Math.max(5, Math.round(seconds / 5) * 5) + " seconds";
    const minutes = Math.round(seconds / 60);
    return "about " + minutes + (minutes === 1 ? " minute" : " minutes");
  };

  /** What a model means for a person: how long one call took. Only what was measured. */
  function measured(one) {
    if (one.card_seconds == null && one.processor_seconds == null) {
      return el("span", { class: "soft", text: "Time not measured." });
    }
    if (!state.measured) return null;
    const card = one.card_seconds != null ? took(one.card_seconds) + " with a graphics card" : "not measured with a graphics card yet";
    const processor = one.processor_seconds != null ? took(one.processor_seconds) + " without" : "not measured without one yet";
    return el("span", { class: "soft", text: "A " + Math.round(state.measured.call_seconds / 60) + "-minute call: " + card + ", " + processor + "." });
  }

  function choices() {
    const about = info("the speech model", "setup-model-more",
      "The model turns sound into text, on this computer. A larger one makes fewer mistakes, needs more room and usually takes longer.",
      state.measured ? "The times were measured on " + state.measured.on + ", with one invented call. On another computer they are different." : "",
      "You can choose another one later in Settings. Downloads come from " + state.model_from + ", " + state.model_license + " license.");
    const picks = el("div", { role: "radiogroup", "aria-labelledby": "setup-model" });
    for (const here of [true, false]) {
      const group = state.models.filter((one) => one.here === here);
      if (!group.length) continue;
      picks.append(el("h3", { text: here ? "On this computer" : "To download" }));
      for (const one of group) {
        const input = el("input", { type: "radio", name: "setup-model", value: one.name, checked: one.name === choice.model });
        input.addEventListener("change", () => { choice.model = one.name; });
        picks.append(el("label", { class: "pick" }, input, el("span", {},
          el("b", {}, one.name + " ",
            here ? el("span", { class: "installed", text: "Installed, no download" }) : size(one.megabytes),
            one.name === state.suggested && el("span", { class: "tag", text: "Suggested for this computer" })),
          el("span", { class: "soft", text: one.about.charAt(0).toUpperCase() + one.about.slice(1) + "." }),
          measured(one))));
      }
    }
    show(1, "Your choices",
      el("p", { class: "soft", text: "Each has a suggestion, and nothing is downloaded on this page." }),
      el("section", { class: "setting" },
        el("div", { class: "head" }, el("h2", { id: "setup-model", text: "Speech model" }), about.button),
        el("p", { class: "soft", text: "It writes the transcripts. Larger is more accurate and usually slower." }),
        about.more, picks),
      cardSetting(),
      actions(button("Back", welcome), button("Go on to the summary", summary, true)),
      where());
  }

  function cardSetting() {
    const about = info("the graphics card", "setup-card-more",
      "With an NVIDIA graphics card a transcript is ready many times faster. For that the program needs parts from NVIDIA, which are large and not open source.",
      "Without them, or if the card cannot be used, transcripts are written on the processor. That needs no extra parts, but it is slower. You can add the parts later in Settings.");
    const head = el("div", { class: "head" }, el("h2", { text: "Graphics card" }), about.button);
    if (!state.card) {
      return el("section", { class: "setting" }, head,
        el("p", { class: "soft", text: "No NVIDIA graphics card was found. Transcripts are written on the processor. That needs no extra parts, but it is slower." }),
        about.more);
    }
    const input = el("input", { type: "checkbox", id: "setup-card", checked: choice.card });
    input.addEventListener("change", () => { choice.card = input.checked; });
    return el("section", { class: "setting" }, head,
      el("p", { class: "soft", text: "Found: " + state.card.name + ", " + size(state.card.megabytes) + "." }),
      about.more,
      el("div", { class: "row" },
        el("label", { class: "check", for: "setup-card" }, input, " Use the graphics card"),
        el("span", { class: "tag", text: "Suggested" })),
      state.gpu.here
        ? el("p", { class: "soft", text: "The parts for it are already on this computer." })
        : goodToKnow("This downloads " + size(state.gpu.megabytes) + " more from " + state.gpu.from + ". These parts are from NVIDIA and are not open source."));
  }

  // ----- 3: summary ------------------------------------------------------------------------------

  function downloads() {
    const chosen = model(choice.model);
    const now = plan();
    const rows = [];
    if (now.parts) rows.push({ what: "Speech and recording parts", megabytes: state.parts.megabytes, from: state.parts.from, license: state.parts.license });
    if (now.gpu) rows.push({ what: "Graphics card parts", megabytes: state.gpu.megabytes, from: state.gpu.from, license: state.gpu.license });
    if (now.model) rows.push({ what: "Speech model " + chosen.name, megabytes: chosen.megabytes, from: state.model_from, license: state.model_license });
    return rows;
  }

  function summary() {
    const rows = downloads();
    const { megabytes: total, disk } = plan();
    const chosen = model(choice.model);
    const sites = [...new Set(rows.map((row) => row.from.split("/")[0]))];
    const connection = sites.length ? " Downloads carry nothing from your calls. Your internet address is visible to " + sites.join(" and ") + "." : "";
    const list = el("dl", { class: "facts" });
    for (const row of rows) {
      list.append(el("dt", { text: row.what }),
        el("dd", { text: size(row.megabytes) + " from " + row.from + ". License: " + row.license + "." }));
    }
    if (choice.card && state.card && plan().parts && !plan().gpu) {
      list.append(el("dt", { text: "Graphics card parts" }), el("dd", { text: "Kept from before, no download." }));
    }
    if (!plan().model) list.append(el("dt", { text: "Speech model " + chosen.name }), el("dd", { text: "Already on this computer." }));
    const room = state.free_megabytes == null ? "" : " Free on this disk: " + size(state.free_megabytes) + ".";
    list.append(
      el("dt", { text: "In all" }), el("dd", {}, el("strong", { text: total
        ? "To download: " + size(total) + ". Room needed: about " + size(disk) + "." : "Nothing has to be downloaded." }), room),
      el("dt", { text: "Runs on" }), el("dd", { text: choice.card && state.card
        ? "The graphics card, if the try-out works. Otherwise the processor."
        : "The processor." }),
      el("dt", { text: "Starts by itself" }), el("dd", { text: state.ends_with_window !== false
        ? "Nothing. The program runs while its window is open, and ends when its work is done."
        : "Nothing. Started this way, the program runs until you choose Quit." }),
      el("dt", { text: "Leaves this computer" }), el("dd", { text: "Nothing from your calls, unless summaries, live help, a second computer, the page on your phone, or notes in a synced folder are switched on. This setup switches none of them on. Settings lets you choose whether to take names out." + connection }));
    show(2, "Summary",
      el("p", { class: "soft", text: "Nothing is downloaded before you choose the button below." }),
      el("h2", { text: "What is downloaded" }), list,
      total > 0 && el("p", { class: "soft", text: "The sizes are rounded."
        + (plan().parts || plan().gpu ? " Each speech part has a fixed version and is checked before use." : "")
        + (plan().model ? " The speech model is the version available from " + state.model_from + " at the time." : "") }),
      el("h2", { text: "Where it goes" }),
      el("dl", { class: "facts" },
        el("dt", { text: "Speech and recording parts" }), el("dd", { class: "path", text: state.where.parts }),
        el("dt", { text: "Speech model" }), el("dd", {}, el("span", { class: "path", text: state.where.models }), " Other programs that use such models share this folder."),
        el("dt", { text: "Your recordings and settings" }), el("dd", {}, el("span", { class: "path", text: state.where.recordings }), " Recordings are not touched. A settings file is only made if there is none yet.")),
      el("div", { id: "setup-updates" }),
      actions(button("Back", choices), button(total ? "Download and set up (" + size(total) + ")" : "Set up", begin, true)),
      where());
    window.showUpdateQuestion?.();
  }

  // ----- 4: progress ---------------------------------------------------------------------------------

  /** Start what the summary showed, or once more what was confirmed before. */
  async function begin(again, of) {
    if (starting) return;
    starting = true;
    opening += 1; // a question that opens the setup and is still on its way is void now
    const from = screen;
    for (const one of byId("setup-body").querySelectorAll(".actions button")) one.disabled = true;
    // Again names the run whose error this window shows: another window may have started
    // a newer one, and that one is not this button's to try again.
    const { status, answer } = await ask("/api/app/setup/start", again === true ? { again: true, run: of }
      : { model: choice.model, graphics_card: choice.card, megabytes: plan().megabytes });
    if (status !== 200) {
      const now = await ask("/api/app/setup");
      starting = false;
      if (from !== screen) return; // another screen came up meanwhile: it is not replaced
      if (now.status === 200) state = now.answer;
      run += 1;
      progress();
      if (state.running) { watch(); return; } // a run of another window: shown as it is
      trouble(answer.problem || { what: answer.error || "The program cannot be reached.", kept: "Nothing was changed.",
        do: "Close this window and open Call Assistant again.", action: "", detail: "" });
      return;
    }
    starting = false;
    // The run was accepted, so it is shown and followed, whatever came up meanwhile:
    // a run must never go on without its steps and its Stop button.
    opening += 1;
    state.run = answer.run;
    spoken = "";
    progress();
    watch();
  }

  /** The screen of one run: its steps, its Stop button, and later its error. */
  function progress() {
    const of = state.run;
    const stop = button("Stop", async () => {
      const mine = screen;
      stop.disabled = true;
      const { status, answer } = await ask("/api/app/setup/stop", { run: of });
      if (mine !== screen) return; // the screen of that run is gone, or shows its error by now
      if (status === 409) { stop.disabled = false; watch(); return; } // a newer run: show it, and stop nothing
      if (status !== 200 || answer.stopped === false) {
        stop.disabled = false;
        byId("setup-status").textContent = "It has not stopped yet. Try once more in a moment.";
      }
    });
    stop.id = "setup-stop";
    show(3, "Downloading and setting up",
      el("p", { class: "soft", text: state.ends_with_window !== false
        ? "You can go on using your computer. If you close this window, the download goes on, and the program ends by itself when it is done."
        : "You can go on using your computer. If you close this window, the download goes on." }),
      el("ol", { class: "steps", id: "setup-steps" }),
      el("p", { id: "setup-status", class: "status", role: "status" }),
      el("section", { id: "setup-trouble", class: "trouble", hidden: true, "aria-labelledby": "setup-trouble-title" }),
      actions(stop));
    shown = of;
  }

  function drawSteps() {
    byId("setup-steps").replaceChildren(...state.steps.map((one) => el("li", { "data-state": one.state },
      el("b", { text: STATE_WORDS[one.state] }),
      el("div", {}, el("strong", { text: one.name }),
        one.text && el("p", { class: "soft", text: one.text }),
        // A bar only where the size is known: the model. The parts say what they do.
        one.state === "running" && one.percent != null && el("progress", { max: "100", value: String(one.percent), "aria-label": one.name })))));
    // One line that is read out, and only when a step begins or ends: not every percent.
    const now = state.steps.find((one) => one.state === "running");
    const line = now ? now.name + ": in progress" : "";
    if (line && line !== spoken) {
      spoken = line;
      byId("setup-status").textContent = line;
    }
  }

  /** Follow the run from here on. Whatever followed it before stops asking. */
  function watch() {
    run += 1;
    clearTimeout(timer);
    follow(run);
  }

  async function follow(mine) {
    const { status, answer } = await ask("/api/app/setup");
    if (mine !== run || step !== 3) return; // a late answer of an older chain
    if (status === 200) {
      state = answer;
      // Another window has started a newer run: it gets a screen of its own, with its own
      // Stop button. Nothing of the run before stays, least of all its "Try again".
      if (state.run !== shown) { spoken = ""; progress(); }
      drawSteps();
      if (!state.running && state.problem) { trouble(state.problem); return; }
      if (!state.running && state.result) { finish(); return; }
    }
    timer = setTimeout(() => follow(mine), POLL_MS);
  }

  /** What happened, what stayed as it was, what to do: with the button for it. */
  function trouble(problem) {
    // A screen of its own: an answer that was asked for before it must not change it.
    screen += 1;
    const of = shown;
    const box = byId("setup-trouble");
    const title = el("h2", { id: "setup-trouble-title", tabindex: "-1", text: problem.what });
    const copy = button("Copy", async () => {
      try { await navigator.clipboard.writeText(problem.detail); copy.textContent = "Copied"; } catch { copy.textContent = "Select the text and copy it"; }
    });
    copy.className = "mild";
    // What went wrong, what stayed as it was, what to do: the order says which is which.
    box.replaceChildren(title,
      problem.kept && el("p", { class: "kept", text: problem.kept }),
      problem.do && el("p", { text: problem.do }),
      // Again means: what was confirmed for this run, whatever this window has ticked.
      actions(button("Back to the summary", refreshed(summary)), problem.action === "retry" && button("Try again", () => begin(true, of), true)),
      problem.detail && el("details", {}, el("summary", { text: "Details for a report" }),
        el("pre", { text: problem.detail }), copy));
    box.hidden = false;
    byId("setup-status").textContent = "";
    const stop = byId("setup-stop");
    if (stop) stop.hidden = true;
    title.focus(); // the Stop button is gone: the reader lands on what happened
  }

  /** Before a step is shown again: what is on this computer may have changed. */
  function refreshed(then) {
    return async () => {
      const mine = screen;
      // Nothing else is chosen while this waits: its answer must not replace a newer screen.
      for (const one of byId("setup-body").querySelectorAll(".actions button")) one.disabled = true;
      const { status, answer } = await ask("/api/app/setup");
      if (mine !== screen) return;
      if (status === 200) state = answer;
      if (!model(choice.model)) {
        choice.model = state.suggested;
        choices();
      } else then();
    };
  }

  // ----- 5: finish --------------------------------------------------------------------------------------

  function finish() {
    const result = state.result;
    const onCard = result.device === "cuda";
    const facts = el("dl", { class: "facts" },
      el("dt", { text: "Speech model" }), el("dd", { text: result.model }),
      el("dt", { text: "Tried out" }), el("dd", { text: onCard ? "It works on the graphics card" + (state.card ? " (" + state.card.name + ")." : ".") : "It works on the processor." }),
      el("dt", { text: "Your recordings are kept in" }), el("dd", { class: "path", text: state.where.recordings }));
    const notes = [];
    if (result.card_problem) {
      notes.push(goodToKnow("The graphics card could not be used, so transcripts are written on the processor. That works, but it is slower. Often a newer NVIDIA driver helps; after that, run this setup again from Settings."));
    }
    if (result.settings === "kept" && result.transcription === false) {
      notes.push(el("p", { class: "more", text: "Your settings file was already there and was not changed. It says that no final transcript is written. You can switch that on under Settings." }));
    } else if (result.settings === "kept" && result.configured_model && result.configured_model !== result.model) {
      notes.push(el("p", { class: "more", text: "Your settings file was already there and was not changed. It names the speech model " + result.configured_model + ". Choose " + result.model + " under Settings if you want the one from this setup." }));
    }
    const message = el("p", { class: "status", role: "status" });
    // Held back until now, the program starts again with its parts. One that worked
    // before has nothing to start again: the setup just closes.
    const open = button(state.held ? "Open the program" : "Done", async () => {
      const mine = screen;
      open.disabled = true;
      if (state.held) message.textContent = "One moment, the program starts again with its new parts.";
      const before = (await ask("/api/app")).answer.started;
      const { status, answer } = await ask("/api/app/setup/finish", {});
      // The setup was opened anew meanwhile: that screen is not this button's to close.
      if (mine !== screen && !(status === 200 && answer.restart === "now")) return;
      if (status === 200 && answer.restart === null) { await refreshed(leave)(); return; }
      if (status === 200 && answer.restart === "now" && await backAgain(before)) { location.reload(); return; }
      message.textContent = status === 200 && answer.restart === "by hand"
        ? "Stop the program and start it again to use the new parts."
        : "The program did not come back. Close this window and open Call Assistant again.";
    }, true);
    show(4, "Ready", el("p", { text: result.transcription === false
      ? "Recording is set up. Final transcripts are switched off in your settings."
      : "Recording and transcripts are set up." }), facts, ...notes, actions(open), message, where());
  }

  async function backAgain(before) {
    await pause(2 * POLL_MS);
    for (let tries = 0; tries < RESTART_TRIES; tries += 1) {
      const { status, answer } = await ask("/api/app");
      if (status === 200 && before && answer.started && answer.started !== before) return true;
      await pause(POLL_MS);
    }
    return false;
  }

  // ----- what runs and where ----------------------------------------------------------------------------

  /** Where recordings are, what runs in the background and what leaves the computer.
   *  The first start shows it, and so does Settings (controls.js). */
  function whereBox(places, endsWithWindow) {
    const open = button("Open the folder", () => { ask("/api/app/open-folder", {}); });
    return el("details", { class: "where" },
      el("summary", { text: "What runs and where" }),
      el("h3", { text: "Where things are kept" }),
      el("dl", { class: "facts" },
        el("dt", { text: "Recordings, transcripts and summaries" }), el("dd", {}, el("span", { class: "path", text: places.recordings }), " ", open),
        el("dt", { text: "Settings" }), el("dd", { class: "path", text: places.settings }),
        el("dt", { text: "Speech models" }), el("dd", {}, el("span", { class: "path", text: places.models }), " Other programs that use such models share this folder."),
        places.parts && el("dt", { text: "Speech and recording parts" }), places.parts && el("dd", { class: "path", text: places.parts }),
        places.old_window && el("dt", { text: "Browser folder of earlier versions" }),
        places.old_window && el("dd", {}, el("span", { class: "path", text: places.old_window }), " ",
          button("Open the old folder", () => { ask("/api/app/open-folder", { old_window: true }); }),
          " No longer used. It can hold a synced copy of your browser history and passwords. If none of your own files are in it, you can delete it.")),
      el("p", { class: "soft", text: "The program does not encrypt these folders, so use the disk encryption of Windows." }),
      el("h3", { text: "What runs in the background" }),
      el("p", { text: endsWithWindow
        ? "Nothing starts by itself. The program runs while its window is open. When you close the window, it finishes what it is working on and then ends. A recording is never cut off."
        : "Nothing starts by itself. Started this way, the program keeps running when its window is closed, until you choose Quit. A recording is never cut off." }),
      el("h3", { text: "What leaves this computer" }),
      el("p", { text: "Nothing from your calls, unless you switch on summaries, live help, a second computer, the page on your phone, or notes in a folder that is synced. \"What leaves your computer\" on the main page lists what each of them sends." }),
      el("p", { text: "WebView2 sends diagnostic data to Microsoft according to your Windows setting. Downloads use pypi.org when the speech parts are downloaded, and huggingface.co when a speech model is downloaded and before each transcript, to ask whether the model is current." }),
      el("p", {}, el("a", { href: PRIVACY, target: "_blank", rel: "noopener", text: "More about privacy and consent (opens in your browser)" })));
  }

  const where = () => whereBox(state.where, state.ends_with_window !== false);
  window.callAssistant = { where: whereBox };

  // ----- start --------------------------------------------------------------------------------------------

  async function open() {
    // Two clicks, or a click while something else comes up: only the last answer counts,
    // and only if the screen is still the one it was asked from.
    opening += 1;
    const mine = opening;
    const at = screen;
    const { status, answer } = await ask("/api/app/setup");
    if (mine !== opening || at !== screen) return false;
    if (status !== 200) return false;
    state = answer;
    if (!choice) choice = { model: state.initial_model ?? state.suggested, card: Boolean(state.card) };
    else if (!model(choice.model)) choice = { model: state.suggested, card: Boolean(state.card) };
    // A run that another window started is shown with its own choice, not with this window's.
    if (state.running && state.choice) choice = { model: state.choice.model, card: state.choice.graphics_card };
    if (state.running) { progress(); watch(); } else if (state.result && state.held) finish(); else welcome();
    return true;
  }

  async function start() {
    const at = screen;
    const { status, answer } = await ask("/api/app/setup");
    if (status !== 200 || at !== screen) return; // another device, or not the installed program
    state = answer;
    byId("setup-again").hidden = false;
    if (state.running || (state.result && state.held) || (state.needed && !sessionStorage.getItem(LATER))) {
      // The first step takes the focus, so it comes once the page knows about packages.
      while (document.body.classList.contains("package-unknown") && at === screen) await pause(KNOWN_MS);
      if (at === screen) open();
    } else note();
  }

  byId("setup-now").addEventListener("click", () => { open(); });
  byId("setup-again").addEventListener("click", () => {
    const window_ = byId("settings");
    // controls.js says whether something in the form was changed and not saved.
    if (window_.dataset.unsaved === "1"
        && !confirm("Your changes in Settings are not saved yet. Open the setup without saving them?")) return;
    window_.close();
    open();
  });
  start();
})();
