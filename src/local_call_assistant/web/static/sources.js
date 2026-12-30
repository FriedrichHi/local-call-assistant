"use strict";

// Opened from Settings. Nothing in the list belongs in page state or browser storage.
function editSources(ask, saved) {
  const get = (id) => document.getElementById(id);
  const dialog = get("list-window");
  const area = get("list-edit");
  const message = get("list-message");
  const clients = [], sources = [], used = new Set();
  const events = new AbortController();
  const on = (el, event, fn) => el.addEventListener(event, fn, { signal: events.signal });
  const click = (id, fn) => on(get(id), "click", fn);
  const request = (action, data = {}) => ask("/api/app/settings/sources", { action, ...data });
  const safe = () => !document.body.matches(".package-on, .package-unknown")
    && get("recording").hidden && get("settings").open;
  let revision = 0, reviewed, file, saving = false;

  function node(tag, text = "", className = "") {
    const el = document.createElement(tag);
    el.className = className;
    el.textContent = text;
    return el;
  }

  function field(row, label, value, type = "text") {
    const input = node(type === "lines" ? "textarea" : "input");
    if (type !== "lines") input.type = type;
    input.autocomplete = "off";
    const wrap = node("label", "", type === "checkbox" ? "check" : "remark");
    if (type === "checkbox") {
      input.checked = value;
      wrap.append(input, node("span", label));
    } else {
      input.value = value;
      wrap.append(label, input);
    }
    row.append(wrap);
    return input;
  }

  function button(row, text, action) {
    const control = node("button", text);
    control.type = "button";
    control.addEventListener("click", action);
    row.append(control);
    return control;
  }

  function changed() {
    revision++;
    reviewed = null;
    get("list-review").hidden = true;
    get("list-summary").replaceChildren();
    message.textContent = "";
  }

  function fail(answer) {
    message.classList.add("error");
    message.textContent = answer.error || "Cannot check this list.";
    message.focus();
  }

  function options() {
    for (const { owner } of sources) {
      const current = owner.value;
      owner.replaceChildren(new Option("Not sorted yet, stays hidden", ""), new Option("Mine", "mine"),
        ...clients.map(({ id, name }) => new Option((name.value || "Client") + " (" + id + ")", id)));
      owner.value = clients.some((client) => client.id === current) || current === "mine" ? current : "";
    }
  }

  function identifier(prefix) {
    let n = 1;
    while (used.has(prefix + n)) n++;
    used.add(prefix + n);
    return prefix + n;
  }

  const lines = (input) => input.value.split("\n").filter((line) => line.length);
  const place = (source) => source.input.value || source.id;

  function addClient(item = { id: identifier("client-"), names: [""] }) {
    const row = node("fieldset");
    row.append(node("legend", "Shown in the call list as " + item.id));
    const name = field(row, "Name (at least three letters)", item.names[0]);
    const other = field(row, "Other names or spellings, one per line", item.names.slice(1).join("\n"), "lines");
    const send = field(row, "Pages for this client may go to Claude", item.send || false, "checkbox");
    row.append(node("p", "Check what you agreed with them first.", "soft"));
    const names = node("select");
    names.append(new Option("As the default", ""), new Option("Take names out", "true"),
      new Option("Send names as they are", "false"));
    names.value = "remove_names" in item ? String(item.remove_names) : "";
    const label = node("label", "People’s names for this client", "remark");
    label.append(names);
    row.append(label, node("p", "Applies to Ask and summaries. Web has its own setting.", "soft"));
    const client = { id: item.id, name, read() {
      const result = { id: item.id, names: [name.value, ...lines(other)] };
      if (names.value) result.remove_names = names.value === "true";
      if (send.checked || "send" in item) result.send = send.checked;
      return result;
    } };
    button(row, "Remove client", () => {
      const lost = sources.filter((s) => s.owner.value === item.id);
      if (!confirm("Remove this client? Their names will no longer be checked in other pages."
        + (lost.length ? "\n\nThese sources will lose their client and stay hidden.\n" + lost.map(place).join("\n") : ""))) return;
      clients.splice(clients.indexOf(client), 1);
      row.remove();
      options();
      changed();
      get("add-client").focus();
    }).className = "quiet";
    clients.push(client);
    name.addEventListener("input", options);
    get("list-clients").append(row);
    options();
    return name;
  }

  function addSource(item) {
    const row = node("fieldset");
    const folder = item.kind === "folder";
    const local = folder || item.kind === "file";
    const type = folder ? "folder" : "file";
    row.append(node("legend", (local ? (folder ? "Folder" : "File") : "Plane project") + " · " + item.id));
    const input = field(row, local ? "Full " + type + " path" : "Project key, for example SSG",
      (local ? item.path : item.project) || "");
    const owner = node("select");
    let never, token = item.token;
    if (local) {
      const status = node("p", "", "soft");
      status.setAttribute("role", "status");
      let asked = 0;
      function reset() {
        token = null;
        input.placeholder = "";
        status.textContent = "";
        asked++;
      }
      function selected(value, name) {
        token = value;
        input.value = "";
        input.placeholder = name;
        status.textContent = "Chosen: " + name + ". Review before saving.";
      }
      if (token) selected(token, item.name);
      input.addEventListener("input", reset);
      owner.addEventListener("change", reset);
      async function check(choose) {
        const mine = ++asked;
        status.textContent = choose ? "Choose in the window." : "Checking…";
        const reply = choose ? await request("choose", { kind: type, client: owner.value })
          : await request(type, { path: input.value });
        if (mine !== asked || !dialog.open || !safe() || !row.isConnected) return;
        const { answer } = reply;
        status.classList.toggle("error", reply.status !== 200);
        if (reply.status !== 200) { status.textContent = answer.error || "Could not check the path."; return; }
        if (choose) {
          if (!answer.tokens.length) { status.textContent = "Nothing chosen."; return; }
          selected(answer.tokens[0], answer.names[0]);
          for (let i = 1; i < answer.tokens.length; i++) {
            addSource({ id: identifier("source-"), kind: type, client: owner.value,
              token: answer.tokens[i], name: answer.names[i] });
          }
          changed();
        } else status.textContent = "The path passed the check. No content was read.";
      }
      input.addEventListener("change", () => { if (input.value) check(false); });
      if (file.picker) button(row, folder ? "Choose folder" : "Choose files", () => check(true));
      row.append(status);
      if (folder) never = field(row, "Subfolders never to read, one per line, like notes/old", (item.never || []).join("\n"), "lines");
    } else {
      row.append(node("p", "Set the project ID in config.toml under live_help.plane_projects. Keep the API key in the environment variable PLANE_API_KEY, or the one named by plane_key_env. This page never contacts Plane.", "soft"));
      const warn = node("p", "", "error");
      warn.setAttribute("role", "status");
      row.append(warn);
      input.addEventListener("input", () => {
        const invalid = input.value && (!/^[a-z][a-z0-9]{0,9}$/i.test(input.value)
          || /^(password|apikey|secret|token|bearer)$/i.test(input.value));
        if (invalid) input.value = "";
        warn.textContent = invalid ? "Use only the short project key. Never enter an API key here." : "";
      });
    }
    const label = node("label", "Who is this for?", "remark");
    label.append(owner);
    row.append(label);
    const source = { id: item.id, owner, input, renew(value) { token = value; }, read() {
      const result = { id: item.id, kind: item.kind };
      if (owner.value) result.client = owner.value;
      if (local) {
        if (token) result.token = token; else result.path = input.value;
        if (folder && (never.value || "never" in item)) result.never = lines(never);
      } else result.project = input.value;
      return result;
    } };
    button(row, "Remove source", () => {
      sources.splice(sources.indexOf(source), 1);
      row.remove();
      changed();
      get(local ? "add-" + type : "add-project").focus();
    }).className = "quiet";
    if (local) row.append(node("span", "The files stay where they are.", "soft"));
    sources.push(source);
    get("list-sources").append(row);
    options();
    owner.value = item.client || "";
    return input;
  }

  function show({ summary, names, places }) {
    const list = (ids) => ids.map((id) => places[id] + " (" + id + ")").join(", ");
    get("list-summary").replaceChildren(...summary.map(({ client, read, send, hidden }) => {
      const block = node("article");
      block.append(node("strong", client === "mine" ? "Without a client" : "With " + names[client] + " (" + client + ")"),
        node("p", read.length ? "You can read from " + list(read) + "." : "No sources can be read."),
        node("p", send.length ? "Ask may send passages from " + list(send) + " to Claude." : "No passages can go to Claude."),
        node("p", hidden.length ? "These stay hidden — " + list(hidden) + "." : "No whole source is hidden."));
      return block;
    }));
    get("list-review").hidden = false;
    get("list-review-title").focus();
  }

  async function preview() {
    changed();
    const mine = revision;
    const data = { digest: file.digest, clients: clients.map((c) => c.read()), sources: sources.map((s) => s.read()) };
    const { status, answer } = await request("preview", data);
    if (mine !== revision || !dialog.open || !safe()) return;
    if (status !== 200) { fail(answer); return; }
    for (const entry of data.sources) {
      if (!entry.token) continue;
      entry.token = answer.tokens[entry.id];
      sources.find(s => s.id === entry.id).renew(entry.token);
    }
    reviewed = data;
    show(answer);
  }

  async function save() {
    if (!reviewed || saving) return;
    saving = area.inert = get("list-close").disabled = get("list-file").disabled = true;
    const { status, answer } = await request("save", reviewed);
    saving = area.inert = get("list-close").disabled = get("list-file").disabled = false;
    if (events.signal.aborted || !dialog.open || !safe()) return;
    if (status !== 200) { fail(answer); return; }
    dialog.close();
    saved(answer);
  }

  function clear() {
    events.abort();
    observer.disconnect();
    changed();
    area.hidden = true;
    get("list-sources").replaceChildren();
    get("list-clients").replaceChildren();
    get("list-file").hidden = true;
  }

  const observer = new MutationObserver(() => { if (!safe()) dialog.close(); });
  observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  observer.observe(get("recording"), { attributes: true, attributeFilter: ["hidden"] });
  observer.observe(get("settings"), { attributes: true, attributeFilter: ["open"] });
  on(dialog, "close", clear);
  on(dialog, "cancel", (event) => { if (saving) event.preventDefault(); });
  on(window, "pagehide", () => dialog.close());
  click("list-close", () => dialog.close());
  click("list-file", async () => {
    const { status, answer } = await request("open");
    if (events.signal.aborted || !dialog.open || !safe()) return;
    if (status !== 200) { fail(answer); return; }
    message.classList.remove("error");
    message.textContent = answer.opened ? "Opened. Reopen this list after editing." : "Open in a text editor — " + answer.file;
    message.focus();
  });
  dialog.showModal();
  message.classList.remove("error");
  message.textContent = "Reading the list…";
  request("load").then(({ status, answer }) => {
    if (!dialog.open || events.signal.aborted) return;
    if (status !== 200) { get("list-file").hidden = false; fail(answer); return; }
    if (!safe()) { dialog.close(); return; }
    file = answer;
    message.textContent = "";
    get("list-file").hidden = !file.exists;
    for (const entry of [...file.clients, ...file.sources]) used.add(entry.id);
    file.clients.forEach(addClient);
    file.sources.forEach(addSource);
    on(area, "input", changed);
    on(area, "change", changed);
    click("add-client", () => { changed(); addClient().focus(); });
    for (const [id, kind] of [["add-folder", "folder"], ["add-file", "file"], ["add-project", "tracker"]]) {
      click(id, () => { changed(); addSource({ id: identifier("source-"), kind }).focus(); });
    }
    click("list-preview", preview);
    click("list-save", save);
    area.hidden = false;
  });
}
