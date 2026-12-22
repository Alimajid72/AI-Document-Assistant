"use strict";
const $ = (id) => document.getElementById(id);
const state = { documents: [], ai: false, hasKey: false, open: null, data: null, page: 1, filter: "all", asking: false, columns: {}, layouts: {} };

// All text goes in as text, never as HTML, because documents can contain anything.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

let messageTimer;
function say(text) {
  $("message").textContent = text;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => ($("message").textContent = ""), 6000);
}

async function api(path, options = {}) {
  const headers = { "X-App": "docassistant" };
  if (options.json) { headers["Content-Type"] = "application/json"; options.body = JSON.stringify(options.json); }
  let response;
  try {
    response = await fetch("/api" + path, { ...options, headers });
  } catch {
    throw new Error(state.online ? "No connection to the program. Check the internet." : "The program is not running. Start it again with Start.bat.");
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    if (response.status === 401 && path !== "/login") { signIn(); throw new Error(""); }
    throw new Error(typeof problem.detail === "string" ? problem.detail : "This entry is not valid.");
  }
  return options.raw ? response : response.json();
}
const attempt = (work) => async (...args) => { try { return await work(...args); } catch (error) { say(error.message); } };

// --- documents
const busy = (d) => d.state === "waiting" || d.state === "reading";
let polling, lastList = "";

async function refresh() {
  clearTimeout(polling);
  try {
    const now = await api("/state");
    const before = state.documents.find((d) => d.id === state.open);
    Object.assign(state, { documents: now.documents, ai: now.ai, hasKey: now.has_key, online: now.online });
    const text = JSON.stringify([now, state.open, state.filter]);
    if (text !== lastList) { lastList = text; drawList(); drawAi(); }
    const open = state.documents.find((d) => d.id === state.open);
    if (!open) {
      const first = state.documents.find((d) => d.state === "done");
      if (first) await show(first.id); else { state.open = state.data = null; drawViewer(); }
    } else if (before && busy(before) && !busy(open)) await show(open.id);
  } catch (error) { say(error.message); }
  if (state.documents.some(busy)) polling = setTimeout(refresh, 900);
}

function drawList() {
  const all = state.documents;
  $("app").classList.toggle("empty", !all.length);
  $("exportButton").disabled = !all.some((d) => d.state === "done");
  $("nAll").textContent = all.length;
  $("nReview").textContent = all.filter((d) => d.status === "review" || d.state === "failed").length;
  $("nAccepted").textContent = all.filter((d) => d.status === "accepted" && d.state === "done").length;
  const shown = all.filter((d) => state.filter === "all" || (state.filter === "review" ? d.status === "review" || d.state === "failed" : d.status === "accepted" && d.state === "done"));
  $("list").replaceChildren(...shown.map((d) => {
    let line = d.error;
    if (busy(d)) line = d.state === "waiting" ? "Waiting" : d.progress[1] > 1 ? `Reading page ${Math.min(d.progress[0] + 1, d.progress[1])} of ${d.progress[1]}` : "Reading";
    else if (d.state === "done") line = [d.status === "review" ? "Review" : "Accepted", (d.type || "").replace("_", " "), d.total && `${d.total} ${d.currency || ""}`].filter(Boolean).join(" · ");
    const button = el("button", { className: busy(d) ? "busy" : d.state === "failed" ? "failed" : d.status, title: d.name }, el("i", { className: "dot" }), el("strong", { textContent: d.name }), el("span", { textContent: line }));
    button.setAttribute("aria-current", d.id === state.open);
    button.onclick = attempt(async () => { await show(d.id); if (small("(max-width: 760px)")) view("page"); });
    return el("li", {}, button);
  }));
}

async function show(id, page = 1) {
  const d = state.documents.find((x) => x.id === id);
  if (!d) return;
  const same = state.open === id;
  state.open = id;
  state.page = page;
  if (d.state === "done") { if (!same || !state.data || state.data.id !== id || page === 1) state.data = await api("/documents/" + id); }
  else state.data = null;
  if (state.open !== id) return; // another document was opened meanwhile
  drawList();
  drawViewer();
  drawData();
}

function drawViewer() {
  const d = state.documents.find((x) => x.id === state.open);
  $("welcome").hidden = state.documents.length > 0;
  $("paper").hidden = !d;
  if (!d) { if (!state.documents.length) $("data").replaceChildren(); return; }
  $("docName").textContent = d.name;
  const ready = Boolean(state.data);
  $("page").hidden = !ready;
  $("wait").hidden = !busy(d);
  $("pageText").textContent = ready ? `${state.page} / ${state.data.pages}` : "";
  $("prev").disabled = !ready || state.page <= 1;
  $("next").disabled = !ready || state.page >= state.data.pages;
  if (ready) {
    const address = `/api/documents/${d.id}/pages/${state.page}`;
    if ($("page").getAttribute("src") !== address) $("page").src = address;
    $("page").alt = `Page ${state.page} of ${d.name}`;
  }
}

function table(headings, rows, numbers = []) {
  const kind = (i) => (numbers.includes(i) ? "number" : "");
  return el("div", { className: "table" }, el("table", {},
    el("thead", {}, el("tr", {}, ...headings.map((h, i) => el("th", { textContent: h, className: kind(i) })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c, i) => el("td", { textContent: c, className: kind(i) })))))));
}
const part = (title, content) => el("div", {}, el("h3", { textContent: title }), content);

function drawData() {
  const d = state.data, listed = state.documents.find((x) => x.id === state.open), out = [];
  const actions = el("div", { className: "below" });
  const again = el("button", { textContent: state.ai ? "Read again with AI" : "Read again" });
  again.onclick = attempt(async () => { await api(`/documents/${state.open}/read`, { method: "POST" }); state.data = null; await refresh(); drawViewer(); drawData(); });
  const remove = el("button", { className: "remove", textContent: "Remove" });
  remove.onclick = attempt(async () => {
    if (!confirm(`Remove ${listed.name} from the program? Your original file stays where it is.`)) return;
    await api("/documents/" + state.open, { method: "DELETE" });
    state.open = state.data = null;
    await refresh();
  });
  actions.append(again, remove);
  if (!d) {
    if (!listed) return $("data").replaceChildren();
    if (listed.state === "failed") return $("data").replaceChildren(el("div", { className: "note warn", textContent: listed.error }), actions);
    return $("data").replaceChildren(el("p", { textContent: "This document is being read ..." }));
  }
  if (d.issues.length) {
    const ok = el("button", { textContent: "I checked it, everything is right" });
    ok.onclick = attempt(async () => { state.data = await api(`/documents/${d.id}/confirm`, { method: "POST", json: { on: true } }); await refresh(); drawData(); });
    out.push(el("div", { className: "note warn" }, el("b", { textContent: "Please check" }), el("ul", {}, ...d.issues.map((i) => el("li", { textContent: i }))), el("div", { className: "line" }, ok)));
  } else {
    const checked = d.fields.length || d.balances;
    out.push(el("div", { className: "note good", textContent: d.confirmed ? "Confirmed by you." : checked ? "All automatic checks passed." : "The document was read." }));
  }
  if (d.summary) out.push(el("p", { textContent: d.summary }));
  if (d.fields.length) {
    const form = el("form", { className: "fields" });
    for (const f of d.fields) {
      const input = el("input", { name: f.name, value: f.value });
      const note = f.corrected ? " (corrected)" : f.page ? ` (page ${f.page})` : "";
      form.append(el("label", { className: (f.name === "supplier" ? "wide " : "") + (f.problem ? "problem" : "") }, f.label + note, input));
    }
    const save = el("button", { textContent: "Save corrections", disabled: true });
    form.oninput = () => (save.disabled = false);
    form.append(el("div", { className: "actions" }, save));
    form.onsubmit = attempt(async (event) => {
      event.preventDefault();
      const values = {};
      for (const f of d.fields) if (form.elements[f.name].value !== f.value) values[f.name] = form.elements[f.name].value;
      if (!Object.keys(values).length) return;
      state.data = await api("/documents/" + d.id, { method: "PATCH", json: { values } });
      say("Saved and checked again.");
      await refresh();
      drawData();
    });
    out.push(form);
  }
  if (d.line_items.length) out.push(part("Line items", table(["Description", "Qty", "Price", "Amount"], d.line_items, [1, 2, 3])));
  if (d.balances) out.push(el("p", { textContent: `Opening balance ${d.balances[0] || "?"}, closing balance ${d.balances[1] || "?"}` }));
  if (d.transactions.length) out.push(part("Transactions", table(["Date", "Description", "Amount", "Balance"], d.transactions, [2, 3])));
  if (d.details.length) out.push(part("All details", table(["Detail", "Value", "Page"], d.details.map((x) => [x.name, x.value, x.page]), [2])));
  if (d.method === "rules" && !state.ai) {
    const on = el("button", { className: "link", textContent: "Turn on the AI" });
    on.onclick = openAi;
    out.push(el("p", {}, "With AI you also get a summary and all details. ", on));
  }
  out.push(el("details", {}, el("summary", { textContent: "Full text" }), ...d.text.flatMap((p) => [
    el("small", { textContent: `Page ${p.page}${p.source === "ocr" ? `, read by OCR (${p.confidence} % sure)` : ""}` }), el("pre", { textContent: p.text || "No text found" })])));
  out.push(actions);
  $("data").replaceChildren(...out);
}

const upload = attempt(async (files) => {
  let failed = 0, last = "";
  for (const file of files) {
    const body = new FormData();
    body.append("files", file);
    say(files.length > 1 ? `Adding ${file.name}` : "Adding the document");
    try { await api("/documents", { method: "POST", body }); } catch (error) { failed++; last = error.message; }
    await refresh();
  }
  if (failed) say(failed > 1 ? `${failed} files could not be added. ${last}` : last);
});

// --- conversation
function drawTurn(question, reply) {
  $("talk").append(el("div", { className: "me", textContent: question }));
  const box = el("div", { className: "answer" }, reply ? reply.text : "Looking through the documents ...");
  if (reply) {
    for (const s of reply.sources) {
      const button = el("button", { className: "source", title: "Open this page" }, el("b", { textContent: `${s.document}, page ${s.page}` }), `“${s.text}”`);
      button.disabled = !s.id;
      button.onclick = attempt(async () => { await show(s.id, s.page); if (small("(max-width: 1080px)")) view("page"); });
      box.append(button);
    }
    if (reply.warning) box.append(el("div", { className: "hint", textContent: reply.warning }));
  }
  $("talk").append(box);
  $("talk").scrollTop = $("talk").scrollHeight;
  return box;
}

async function drawTalk() {
  const talk = await api("/chat");
  $("talk").replaceChildren();
  talk.forEach((t) => drawTurn(t.question, t.reply));
  if (!talk.length) {
    const box = el("div", { className: "empty", textContent: "Ask about one document or all of them. For example:" });
    for (const q of ["What is this document about?", "Which dates and amounts are mentioned?", "What is the total of all invoices?"]) {
      const b = el("button", { textContent: q });
      b.onclick = () => { $("question").value = q; $("question").focus(); };
      box.append(b);
    }
    $("talk").append(box);
  }
}

$("askForm").onsubmit = attempt(async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || state.asking) return;
  state.asking = true;
  $("talk").querySelector(".empty")?.remove();
  $("question").value = "";
  drawTurn(question, null);
  try {
    await api("/chat", { method: "POST", json: { question, documents: $("onlyThis").checked && state.open ? [state.open] : [] } });
  } catch (error) {
    $("question").value = question;
    say(error.message);
  } finally {
    state.asking = false;
    await drawTalk();
  }
});
$("question").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("askForm").requestSubmit(); } };
$("forget").onclick = attempt(async () => { await api("/chat", { method: "DELETE" }); await drawTalk(); });

function tab(name) {
  for (const [button, panel] of [["tabData", "data"], ["tabAsk", "ask"]]) {
    $(button).setAttribute("aria-selected", panel === name);
    $(panel).hidden = panel !== name;
  }
  if (name === "ask") $("talk").scrollTop = $("talk").scrollHeight;
}
$("tabData").onclick = () => view("data");
$("tabAsk").onclick = () => view("ask");

// Phones and tablets show one view at a time. On a wide screen only the tabs change.
const small = (query) => matchMedia(query).matches;
function view(name) {
  document.body.dataset.view = name;
  for (const b of $("views").children) b.setAttribute("aria-current", b.dataset.view === name);
  if (name === "data" || name === "ask") tab(name);
}
for (const b of $("views").children) b.onclick = () => view(b.dataset.view);

// --- sign in, only when the program runs online
function signIn() {
  $("login").hidden = false;
  $("password").focus();
}
$("login").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/login", { method: "POST", json: { password: $("password").value } });
    location.reload();
  } catch (error) { $("loginError").textContent = error.message; }
};
$("logout").onclick = attempt(async () => { await api("/logout", { method: "POST" }); location.reload(); });

// --- AI settings
function drawAi() {
  $("aiButton").classList.toggle("on", state.ai);
  $("aiText").textContent = state.ai ? "AI on" : state.hasKey ? "AI off" : "Connect AI";
  $("aiSwitch").checked = state.ai;
  $("logout").hidden = !state.online;
  $("aiSwitch").disabled = !state.hasKey;
  $("aiHint").textContent = !state.hasKey ? `Enter a key first. Until then nothing is sent to an AI.`
    : state.ai ? "The content of your documents is sent to Google Gemini." : "Nothing is sent to an AI.";
}
const openAi = () => { $("keyError").textContent = ""; $("aiDialog").showModal(); };
$("aiButton").onclick = openAi;
$("aiSwitch").onchange = attempt(async () => { await api("/ai", { method: "POST", json: { on: $("aiSwitch").checked } }); await refresh(); drawData(); });
$("keyForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/key", { method: "POST", json: { key: $("key").value.trim() } });
    $("key").value = "";
    $("keyError").textContent = "";
    await refresh();
    drawData();
    say("The key is saved. AI is on.");
  } catch (error) {
    $("keyError").textContent = error.message === "This entry is not valid." ? "This does not look like a key. Please copy it again." : error.message;
  }
};

// --- export
function drawColumns() {
  $("columns").replaceChildren(...Object.entries(state.columns).map(([id, label]) => {
    const up = el("button", { type: "button", textContent: "↑", ariaLabel: `Move ${label} up` });
    const row = el("div", {}, el("input", { type: "checkbox", checked: true, ariaLabel: `Use ${label}` }), el("input", { value: label, ariaLabel: `Name for ${label}` }), up);
    row.dataset.id = id;
    up.onclick = () => row.previousElementSibling?.before(row);
    return row;
  }));
}
function drawLayouts(chosen = "") {
  $("layout").replaceChildren(el("option", { value: "", textContent: "Standard" }), ...Object.keys(state.layouts).map((n) => el("option", { value: n, textContent: n })));
  $("layout").value = chosen;
}
$("exportButton").onclick = attempt(async () => {
  const { columns, saved } = await api("/layouts");
  Object.assign(state, { columns, layouts: saved });
  drawColumns();
  drawLayouts();
  const waiting = state.documents.filter((d) => d.status === "review").length;
  $("exportNote").textContent = waiting ? `${waiting} of ${state.documents.length} documents still need a look. They are marked orange in Excel.` : "All documents are accepted.";
  $("exportDialog").showModal();
});
$("saveLayout").onclick = attempt(async () => {
  const name = $("layoutName").value.trim(), rows = [...$("columns").children].filter((r) => r.children[0].checked);
  if (!name) return say("Give the layout a name.");
  const layout = { columns: rows.map((r) => r.dataset.id), names: Object.fromEntries(rows.map((r) => [r.dataset.id, r.children[1].value.trim() || state.columns[r.dataset.id]])) };
  await api("/layouts/" + encodeURIComponent(name), { method: "PUT", json: layout });
  state.layouts[name] = layout;
  drawLayouts(name);
  say("Layout saved.");
});
for (const button of document.querySelectorAll("[data-kind]")) {
  button.onclick = attempt(async () => {
    const response = await api(`/export/${button.dataset.kind}?layout=${encodeURIComponent($("layout").value)}`, { raw: true });
    const link = el("a", { href: URL.createObjectURL(await response.blob()), download: `Documents ${new Date().toLocaleDateString("sv")}.${button.dataset.kind}` });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    say("The file was downloaded.");
  });
}

// --- everything else
for (const [button, input] of [["add", "files"], ["add2", "files"], ["photo", "camera"], ["photo2", "camera"]]) $(button).onclick = () => $(input).click();
for (const id of ["files", "camera"]) $(id).onchange = () => { const files = [...$(id).files]; $(id).value = ""; upload(files); };
for (const button of document.querySelectorAll("[data-filter]")) {
  button.onclick = () => {
    state.filter = button.dataset.filter;
    document.querySelectorAll("[data-filter]").forEach((b) => b.classList.toggle("on", b === button));
    drawList();
  };
}
const turn = (step) => { state.page += step; drawViewer(); $("sheet").scrollTop = 0; };
$("prev").onclick = () => turn(-1);
$("next").onclick = () => turn(1);
$("zoom").onclick = () => $("zoom").setAttribute("aria-pressed", $("sheet").classList.toggle("zoomed"));
// Swipe to turn the page on a touch screen.
let touch = null;
$("sheet").addEventListener("touchstart", (e) => (touch = e.touches.length === 1 ? e.touches[0] : null), { passive: true });
$("sheet").addEventListener("touchend", (e) => {
  if (!touch || $("sheet").classList.contains("zoomed") || (window.visualViewport?.scale || 1) > 1.05) return;
  const x = e.changedTouches[0].clientX - touch.clientX, y = e.changedTouches[0].clientY - touch.clientY;
  if (Math.abs(x) > 60 && Math.abs(x) > 2 * Math.abs(y)) { const button = $(x < 0 ? "next" : "prev"); if (!button.disabled) button.click(); }
}, { passive: true });
let inside = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
addEventListener("dragenter", (e) => { if (hasFiles(e)) { inside++; $("dropHere").hidden = false; } });
addEventListener("dragleave", (e) => { if (hasFiles(e) && --inside <= 0) { inside = 0; $("dropHere").hidden = true; } });
addEventListener("dragover", (e) => hasFiles(e) && e.preventDefault());
addEventListener("drop", (e) => { if (hasFiles(e)) { e.preventDefault(); inside = 0; $("dropHere").hidden = true; upload([...e.dataTransfer.files]); } });

view(["page", "data", "ask"].find((v) => location.hash === "#" + v) || (small("(max-width: 760px)") ? "docs" : small("(max-width: 1080px)") ? "page" : "data"));
refresh();
attempt(drawTalk)();
