"use strict";
const $ = (id) => document.getElementById(id);
const state = { documents: [], ai: false, hasKey: false, online: false, password: false, saving: null, open: null, data: null, page: 1, editing: false, filter: "all", asking: false, columns: {}, layouts: {} };
const POINTS = { important: "Important", deadline: "Date", duty: "Duty", risk: "Take care" };
const TYPES = { invoice: "Invoice", receipt: "Receipt", credit_note: "Credit note", bank_statement: "Bank statement", contract: "Contract", letter: "Letter", form: "Form", table: "Table", picture: "Picture", other: "Document" };

// All text goes in as text, never as HTML, because documents can contain anything.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}
const FILES = { docx: "word", docm: "word", odt: "word", rtf: "word", odp: "slides", ods: "excel", pptx: "slides", pptm: "slides", xlsx: "excel", xlsm: "excel", csv: "excel", tsv: "excel" };

let messageTimer;
function say(text) {
  $("message").textContent = text;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => ($("message").textContent = ""), Math.max(6000, text.length * 90)); // long enough to read it
}

// Every opened page has its own workspace on the server. Its name is only in the memory of this page, so a refresh starts empty.
let own = null, beginning = null;
function workspace() {
  if (own) return own;
  beginning ??= api("/workspace", { method: "POST" }).then((made) => (own = made.workspace)).finally(() => (beginning = null));
  return beginning;
}
function forgetAll() { own = null; state.documents = []; }

async function api(path, options = {}) {
  const headers = { "X-App": "docassistant" };
  if (!["/workspace", "/login", "/logout"].includes(path) || options.method === "DELETE") headers["X-Workspace"] = await workspace();
  if (options.json) { headers["Content-Type"] = "application/json"; options.body = JSON.stringify(options.json); }
  let response;
  try {
    response = await fetch("/api" + path, { ...options, headers });
  } catch {
    throw new Error(state.online ? "No connection to the program. Check the internet." : "The program is not running. Start it again with Start.bat.");
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    if (response.status === 410 && !options.again) { // it was deleted. Go on with a new one
      if (own === headers["X-Workspace"]) {
        own = null;
        say("Your earlier documents were deleted, because the page was not used for a while. You can start again.");
        if (path !== "/state") setTimeout(() => refresh().then(route));
      }
      return api(path, { ...options, again: true });
    }
    if (response.status === 401 && path !== "/login") { signIn(); throw new Error(""); }
    throw new Error(typeof problem.detail === "string" ? problem.detail : "This entry is not valid.");
  }
  return options.raw ? response : response.json();
}
const attempt = (work) => async (...args) => { try { return await work(...args); } catch (error) { if (error.message) say(error.message); } };
const small = () => matchMedia("(max-width: 900px)").matches;
const go = (address) => { if (location.hash === address) route(); else location.hash = address; };

// --- which view is open. The address decides, so the Back button works.
const route = attempt(async () => {
  const [, place = "", id = "", page = ""] = location.hash.split("/");
  const inDocument = place === "document" && state.documents.some((d) => d.id === id);
  const name = place === "ask" ? "ask" : inDocument ? "document" : "documents";
  for (const v of ["documents", "document", "ask"]) $(v + "View").hidden = v !== name;
  document.querySelectorAll("[data-nav]").forEach((a) => a.setAttribute("aria-current", a.dataset.nav === (name === "ask" ? "ask" : "documents")));
  document.querySelector(".menu").open = false;
  if (name === "document") {
    if (state.open !== id) Object.assign(state, { open: id, data: null, editing: false });
    state.page = Number(page) || 0; // 0: the page that shows the most
    $("askSlot").append($("chat")); // the same conversation field, next to the document
    if (id !== state.shown) side("data");
    if (page) openPage(state.page);
    state.shown = id;
    await loadDocument();
    await drawTalk();
  } else state.open = state.shown = null;
  if (name === "ask") { $("askView").append($("chat")); drawScope(id || state.scope);
    state.fromTalk = true;
    await drawTalk();
    if (state.talkTop !== undefined && !state.ask) $("talk").scrollTop = state.talkTop; // back from a page: the same place again
    delete state.talkTop;
    if (!small()) $("question").focus();
    if (state.ask) { $("question").value = state.ask; delete state.ask; $("askForm").requestSubmit(); }
  }
  if (name === "documents") { state.fromTalk = false; await refresh(); drawList(); }
  $("back").href = state.fromTalk ? "#/ask" : "#/";
  $("back").ariaLabel = $("backText").textContent = state.fromTalk ? "Back to the conversation" : "All documents";
});
addEventListener("hashchange", () => { route(); $("view").scrollTop = 0; });

// --- list of documents
const busy = (d) => d.state === "waiting" || d.state === "reading";
const needsCheck = (d) => d.state === "failed" || d.status === "review";
const askable = (d) => d.askable || d.state === "done"; // the text is there, the summary may follow
const isReady = (d) => d.state === "done" && d.status === "accepted";
let polling, lastList = "";

async function refresh() {
  clearTimeout(polling);
  try {
    const now = await api("/state");
    const before = state.documents.find((d) => d.id === state.open);
    Object.assign(state, { asked: now.asked, documents: now.documents, ai: now.ai, hasKey: now.has_key, online: now.online, password: now.password, maxMb: now.max_mb, paid: now.paid, web: now.web, webReady: now.web_ready });
    const text = JSON.stringify(now);
    if (text !== lastList) { lastList = text; drawList(); drawAi(); }
    const open = state.documents.find((d) => d.id === state.open);
    if (open && before && (busy(before) || busy(open))) { if (!busy(open)) state.data = null; await loadDocument(); }
  } catch (error) { if (error.message) say(error.message); }
  if (!$("askView").hidden && $("scope").options.length !== state.documents.filter(askable).length + 1) drawScope();
  if (state.documents.some(busy)) polling = setTimeout(refresh, 400);
}

function statusOf(d) {
  if (d.state === "waiting") return ["busy", "Waiting"];
  if (d.state === "reading" && d.askable) return ["busy", "You can ask now"];
  if (d.state === "reading") return ["busy", state.ai && d.progress[1] && d.progress[0] >= d.progress[1] ? "The AI is reading it" : d.progress[1] > 1 ? `Reading page ${Math.min(d.progress[0] + 1, d.progress[1])} of ${d.progress[1]}` : "Reading ..."];
  if (d.state === "failed") return ["bad", "Could not be read"];
  return d.status === "review" ? ["warn", "Please check"] : ["good", "Ready"];
}

// The pictures belong to this workspace, so they are loaded like all other data.
async function show(img, path) {
  img.dataset.path = path;
  const response = await api(path, { raw: true });
  const address = URL.createObjectURL(await response.blob());
  if (img.dataset.path !== path) return URL.revokeObjectURL(address); // another page was opened meanwhile
  if (img.src) URL.revokeObjectURL(img.src);
  img.src = address;
}
const pictures = new Map(); // small page pictures are loaded once
function thumbnail(d) {
  if (d.state !== "done") return el("span", { className: "thumb" });
  if (d.kind === "text" || d.kind === "table") {
    const ending = d.name.split(".").pop().toLowerCase();
    return el("span", { className: "thumb tile " + (FILES[ending] || "plain"), textContent: ending.slice(0, 4).toUpperCase() });
  }
  if (!pictures.has(d.id)) {
    const img = el("img", { className: "thumb", alt: "" });
    pictures.set(d.id, img);
    show(img, `/documents/${d.id}/pages/1?size=180`).catch(() => pictures.delete(d.id));
  }
  return pictures.get(d.id);
}

function drawList() {
  const all = state.documents, some = all.length > 0;
  $("first").hidden = some;
  $("mine").hidden = !some;
  $("documentsView").classList.toggle("some", some);
  $("goOn").hidden = !state.asked;
  $("goOn").lastElementChild.textContent = `Go on with the conversation (${state.asked} ${state.asked === 1 ? "question" : "questions"})`;
  if (all.length <= 5) $("search").value = ""; // a short list needs no filter
  $("search").hidden = all.length <= 5;
  $("exportButton").disabled = !all.some((d) => d.state === "done");
  $("nAll").textContent = all.length;
  $("nReady").textContent = all.filter(isReady).length;
  $("nCheck").textContent = all.filter(needsCheck).length;
  const wanted = $("search").value.trim().toLowerCase();
  const shown = [...all].reverse().filter((d) => (state.filter === "all" || (state.filter === "check" ? needsCheck(d) : isReady(d)))
    && (!wanted || [d.name, d.supplier, d.total, TYPES[d.type]].join(" ").toLowerCase().includes(wanted)));
  $("list").replaceChildren(...shown.map((d) => {
    const [kind, text] = statusOf(d);
    const facts = d.state === "failed" ? d.error : d.state === "done" ? [TYPES[d.type], d.supplier, `${d.pages} ${d.pages === 1 ? "page" : "pages"}`].filter(Boolean).join(" · ") : "";
    return el("li", {}, el("a", { href: `#/document/${d.id}` }, thumbnail(d),
      el("span", { className: "what" }, el("b", { textContent: d.name }), el("small", { textContent: facts })),
      el("span", { className: "sum", textContent: d.total ? `${d.total} ${d.currency || ""}` : "" }),
      el("span", { className: "badge " + kind, textContent: text }), el("span", { className: "open", textContent: "Open ›" })));
  }));
  if (!shown.length && some) {
    const ask = el("button", { textContent: "Ask this in all documents" });
    ask.onclick = () => { $("find").value = $("search").value; $("search").value = ""; $("findForm").requestSubmit(); };
    $("list").replaceChildren(el("li", { className: "nothing" }, el("p", { textContent: "No file has this name. Change it, or choose All." }), $("search").value.trim() ? ask : ""));
  }
}
$("search").oninput = drawList;
for (const button of document.querySelectorAll("[data-filter]")) {
  button.onclick = () => {
    state.filter = button.dataset.filter;
    document.querySelectorAll("[data-filter]").forEach((b) => b.setAttribute("aria-pressed", b === button));
    drawList();
  };
}

const upload = attempt(async (files) => {
  if (!files.length) return;
  let failed = 0, last = "";
  const added = [];
  for (const [i, file] of files.entries()) {
    const body = new FormData();
    body.append("files", file);
    say(files.length > 1 ? `Uploading ${i + 1} of ${files.length}: ${file.name}` : `Uploading ${file.name}`);
    try { added.push(...await api("/documents", { method: "POST", body })); } catch (error) { failed++; last = error.message; }
    await refresh();
  }
  if (failed) say(failed > 1 ? `${failed} files could not be uploaded. ${last}` : last);
  else say(files.length > 1 ? `${files.length} documents uploaded. They are being read now.` : "Uploaded. The program is reading it now.");
  if (added.length === 1) go(`#/document/${added[0].id}`); // one document opens by itself
  else if (added.length) go("#/");
});
for (const [button, input] of [["add", "files"], ["photo", "camera"]]) $(button).onclick = () => $(input).click();
for (const button of document.querySelectorAll("[data-accept]")) button.onclick = () => { $("typed").accept = button.dataset.accept; $("typed").click(); };
for (const id of ["files", "typed", "camera"]) $(id).onchange = () => { const files = [...$(id).files]; $(id).value = ""; upload(files); };
$("samples").onclick = attempt(async () => { await api("/samples", { method: "POST" }); await refresh(); say("Invented sample documents were added. Click one to open it."); });

// --- one document
async function loadDocument() {
  const id = state.open, d = state.documents.find((x) => x.id === id);
  if (!d) return go("#/");
  if (d.state === "done" && state.data?.id !== id) {
    const data = await api("/documents/" + id);
    if (state.open !== id) return; // another one was opened meanwhile
    state.data = data;
  }
  if (d.state !== "done") state.data = null;
  $("docName").textContent = $("docName").title = d.name;
  $("excelThis").disabled = !state.data;
  $("againThis").disabled = busy(d);
  $("againThis").textContent = state.ai ? "Read it again with AI" : "Read it again";
  if (state.data && !state.page) state.page = (state.data.kind === "table" && state.data.text.find((p) => p.tables.length)?.page) || 1;
  drawPage();
  drawData();
}

function drawPage() {
  const ready = Boolean(state.data);
  $("paper").classList.toggle("empty", !ready);
  $("page").hidden = !ready;
  if (!ready) { $("page").removeAttribute("src"); delete $("page").dataset.path; $("words").hidden = true; return; }
  state.page = Math.min(Math.max(state.page, 1), state.data.pages);
  $("pageText").textContent = `Page ${state.page} of ${state.data.pages}`;
  $("prev").disabled = state.page <= 1;
  $("next").disabled = state.page >= state.data.pages;
  const own = state.data.kind === "text" || state.data.kind === "table"; // these files have no page picture
  $("page").hidden = own;
  $("words").hidden = $("zoom").hidden = true;
  if (own) {
    const p = state.data.text[state.page - 1];
    $("words").hidden = false;
    $("words").replaceChildren(...(state.data.kind === "table" && p.tables.length
      ? p.tables.map((t) => table(t[0], t.slice(1), t[0].map((_, i) => i).filter((i) => t.slice(1).every((r) => /^(?!\d{4}-\d\d-\d\d|\d\d?\.\d\d?\.\d{2,4}$)[-\d.,\s€$£%]*$/.test(r[i] || "")))))
      : [el("div", { className: "plain", dir: "auto", textContent: p.text })]));
    return;
  }
  $("zoom").hidden = false;
  const address = `/documents/${state.open}/pages/${state.page}`;
  if ($("page").dataset.path !== address) { $("page").removeAttribute("src"); attempt(show)($("page"), address); }
  $("page").alt = `Page ${state.page} of ${state.data.name}`;
}
function side(name) {
  $("both").dataset.side = name;
  if (name === "ask") { $("talk").scrollTop = $("talk").scrollHeight; if (!small()) $("question").focus(); }
  document.querySelectorAll("button[data-side]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.side === name));
}
document.querySelectorAll("button[data-side]").forEach((b) => (b.onclick = () => side(b.dataset.side)));
function openPage(number) { state.page = number; if (small()) side("page"); if (state.data) drawPage(); $("sheet").scrollTop = 0; }

function table(headings, rows, numbers = []) {
  const kind = (i) => (numbers.includes(i) ? "number" : "");
  return el("div", { className: "table" }, el("table", {},
    el("thead", {}, el("tr", {}, ...headings.map((h, i) => el("th", { textContent: h, className: kind(i) })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c, i) => el("td", { textContent: c, className: kind(i) || (/^\d{4}-\d\d-\d\d$/.test(c) ? "date" : "") })))))));
}
const part = (title, ...content) => el("section", {}, el("h2", { textContent: title }), ...content);
function pageButton(number) {
  if (!number) return el("span");
  const b = el("button", { className: "link", textContent: `Page ${number}`, title: "Show this page" });
  b.onclick = () => openPage(number);
  return b;
}
const facts = (rows) => el("dl", { className: "facts" }, ...rows.map(([name, value, page, mark = ""]) =>
  el("div", { className: mark }, el("dt", { textContent: name }), el("dd", { textContent: value || "Not found" }), pageButton(page))));

function drawData() {
  const d = state.data, listed = state.documents.find((x) => x.id === state.open), out = [];
  if (!d) {
    if (listed.state === "failed") out.push(el("div", { className: "note warn" }, el("b", { textContent: "This file could not be read" }), el("p", { textContent: listed.error })));
    else out.push(el("div", { className: "reading" }, el("i", { className: "scan" }), el("b", { textContent: statusOf(listed)[1] }), el("p", { textContent: listed.askable ? "The text is read. The AI is writing the summary, which appears here by itself." : "The data appears here by itself. A scan takes a few seconds per page." })));
    return $("data").replaceChildren(...out);
  }
  if (d.issues.length) {
    const ok = el("button", { textContent: "I compared it, everything is right" });
    ok.onclick = attempt(async () => { state.data = await api(`/documents/${d.id}/confirm`, { method: "POST", json: { on: true } }); await refresh(); drawData(); });
    out.push(el("div", { className: "note warn" }, el("b", { textContent: "Please compare this with the page" }), el("ul", {}, ...d.issues.map((i) => el("li", { textContent: i }))), ok));
  } else out.push(el("div", { className: "note good", textContent: d.confirmed ? "Ready. You confirmed it." : d.fields.length || d.balances ? "Ready. All automatic checks passed." : "Ready. The document was read." }));
  out.push(el("ul", { className: "chips" }, ...[TYPES[d.type], `${d.pages} ${d.pages === 1 ? "page" : "pages"}`, `${d.words.toLocaleString("en")} words`, d.scanned ? "Scan or photo" : ""].filter(Boolean).map((t) => el("li", { textContent: t }))));
  if (d.summary) out.push(part("Summary", el("p", { textContent: d.summary })));
  if (d.key_points.length) out.push(part("Key points", el("ul", { className: "points" }, ...d.key_points.map((k) =>
    el("li", { className: k.kind }, el("b", { textContent: POINTS[k.kind] }), el("span", { textContent: k.text }), pageButton(k.page))))));
  if (d.checklist.length) {
    const there = d.checklist.filter((c) => c.quote), missing = d.checklist.filter((c) => !c.quote);
    out.push(part("What is there and what is missing",
      el("ul", { className: "checks" }, ...missing.map((c) => el("li", { className: "no" }, icon("warn"), el("span", {}, el("b", { textContent: c.item }), "Not found in this document"))),
        ...there.map((c) => el("li", {}, icon("ok"), el("span", { dir: "auto" }, el("b", { textContent: c.item }), c.quote), pageButton(c.page)))),
      el("small", { textContent: "The AI decides what is usual for this kind of document. Not everything that is missing is a mistake." })));
  }
  if (d.fields.length) out.push(state.editing ? editForm(d) : mainData(d));
  if (d.kind === "table") {
    const lines = d.text.filter((p) => !p.tables.length).flatMap((p) => p.text.split("\n").map((l) => l.split(/: (.*)/s))).filter((l) => l[1]);
    if (lines.length) out.push(part("Overview, calculated by the program", facts(lines.map(([name, value]) => [name, value]).filter(([, v]) => !v.startsWith("overview,")))));
  }
  if (d.line_items.length) out.push(part("Items", table(["Description", "Quantity", "Price", "Amount"], d.line_items, [1, 2, 3])));
  if (d.transactions.length) {
    out.push(part("Bank transactions", table(["Date", "Description", "Amount", "Balance"], d.transactions, [2, 3])));
    if (d.balances.some(Boolean)) out.push(el("p", { textContent: `Opening balance ${d.balances[0] || "not found"}, closing balance ${d.balances[1] || "not found"}.` }));
  }
  if (d.details.length) out.push(part(d.fields.length || d.transactions.length ? "More details" : "Details in this document", facts(d.details.map((x) => [x.name, x.value, x.page]))));
  if (d.method === "rules" && !state.ai) {
    const on = el("button", { textContent: "Connect the AI" });
    on.onclick = openAi;
    out.push(el("div", { className: "note info" }, el("p", { textContent: "With AI you also get a summary, the key points, and what is missing in this document." }), on));
  }
  const text = d.text.map((p) => p.text).join("\n\n");
  const copy = el("button", {}, icon("copy"), "Copy the text");
  copy.onclick = attempt(async () => { try { await navigator.clipboard.writeText(text); } catch { throw new Error("The browser did not allow copying. Select the text by hand."); } say("Copied."); });
  out.push(el("details", { open: d.kind !== "table" && !d.fields.length && !d.transactions.length && !d.details.length }, el("summary", { textContent: "Complete text of the document" }), text.trim() ? copy : "",
    ...d.text.flatMap((p) => [el("small", { textContent: `Page ${p.page}${p.source === "ocr" ? `, read from the picture (${p.confidence} % sure)` : p.source === "ai" ? ", written down by the AI from the picture" : ""}` }), el("pre", { dir: "auto", textContent: p.text || "No text found" })])));
  $("data").replaceChildren(...out);
}

function mainData(d) {
  const edit = el("button", {}, icon("edit"), "Correct a value");
  edit.onclick = () => { state.editing = true; drawData(); $("data").querySelector("form input").focus(); };
  return part("Main data", facts(d.fields.map((f) => [f.label, f.value, f.page, f.problem ? "problem" : f.corrected ? "corrected" : ""])), edit);
}
function editForm(d) {
  const form = el("form", { className: "edit" });
  for (const f of d.fields) form.append(el("label", { className: f.problem ? "problem" : "" }, f.label, el("input", { name: f.name, value: f.value })));
  const cancel = el("button", { type: "button", textContent: "Cancel" });
  cancel.onclick = () => { state.editing = false; drawData(); };
  form.append(el("div", { className: "buttons" }, el("button", { className: "main", textContent: "Save" }), cancel));
  form.onsubmit = attempt(async (event) => {
    event.preventDefault();
    const values = {};
    for (const f of d.fields) if (form.elements[f.name].value !== f.value) values[f.name] = form.elements[f.name].value;
    if (Object.keys(values).length) {
      state.data = await api("/documents/" + d.id, { method: "PATCH", json: { values } });
      say("Saved. The numbers were checked again.");
      await refresh();
    }
    state.editing = false;
    drawData();
  });
  return part("Correct the main data", form);
}

async function save(path, name) { keep(await (await api(path, { raw: true })).blob(), name); }
function keep(blob, name) {
  const link = el("a", { href: URL.createObjectURL(blob), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  say(`${name} was saved. Look in your Downloads folder.`);
}
const stem = (name) => name.replace(/\.[^.]+$/, "");
$("excelThis").onclick = attempt(() => openSave(state.open));
$("originalThis").onclick = attempt(() => save(`/documents/${state.open}/file`, $("docName").textContent));
$("againThis").onclick = attempt(async () => { await api(`/documents/${state.open}/read`, { method: "POST" }); state.data = null; document.querySelector(".menu").open = false; await refresh(); await loadDocument(); });
$("removeThis").onclick = attempt(async () => {
  if (!confirm(`Remove ${$("docName").textContent} from the program, with its data and the answers about it? Your own file is not deleted.`)) return;
  await api("/documents/" + state.open, { method: "DELETE" });
  say("Removed.");
  await refresh();
  go("#/");
});
const turn = (step) => { state.page += step; drawPage(); $("sheet").scrollTop = 0; };
$("prev").onclick = () => turn(-1);
$("next").onclick = () => turn(1);
$("zoom").onclick = () => { const on = $("sheet").classList.toggle("zoomed"); $("zoom").setAttribute("aria-pressed", on); $("zoom").textContent = on ? "Zoom out" : "Zoom in"; };
addEventListener("click", (e) => { const menu = document.querySelector(".menu"); if (!menu.contains(e.target)) menu.open = false; });

// --- conversation
function drawScope(chosen = $("scope").value) {
  const ready = state.documents.filter(askable);
  $("scope").replaceChildren(el("option", { value: "", textContent: "all documents" }), ...ready.map((d) => el("option", { value: d.id, textContent: d.name })));
  $("scope").value = ready.some((d) => d.id === chosen) ? chosen : "";
  state.scope = $("scope").value;
}
$("scope").onchange = () => (state.scope = $("scope").value); // stays when a page is opened in between
function drawTurn(question, reply, id) {
  const one = Boolean(state.open);
  $("talk").append(el("div", { className: "me", dir: "auto", textContent: question }));
  const box = el("div", { className: "answer" }, el("div", { dir: "auto", textContent: reply ? reply.text : "Reading and thinking ..." }));
  if (!reply) box.classList.add("thinking");
  if (reply) {
    const places = el("div", { className: "places" });
    const first = reply.sources.filter((s, i, all) => all.findIndex((x) => x.document === s.document) === i); // one place of every document comes first
    for (const s of [...first, ...reply.sources.filter((s) => !first.includes(s))]) {
      const button = el("button", { className: "source", title: "Open this page" }, el("b", { textContent: one ? `Page ${s.page} ›` : `${s.document}, page ${s.page} ›` }), `“${s.text}”`);
      button.disabled = !s.id;
      button.onclick = () => { if (s.id === state.open) return openPage(s.page); state.talkTop = $("talk").scrollTop; go(`#/document/${s.id}/${s.page}`); };
      places.append(button);
    }
    box.append(places);
    if (reply.sources.length > 4) {
      const all = el("button", { type: "button", className: "link", textContent: `Show all ${reply.sources.length} places` });
      all.onclick = () => { places.classList.add("all"); all.remove(); };
      box.append(all);
    }
    if (reply.without.length) box.append(el("p", { className: "without", textContent: reply.without.length <= 2 ? `Nothing quoted from: ${reply.without.join(", ")}` : `Nothing quoted from ${reply.without.length} other documents` }));
    if (reply.warning) box.append(el("div", { className: "note info answerNote" }, icon("help"), el("span", { textContent: reply.warning })));
    if (reply.failed) {
      const again = el("button", { type: "button", className: "again", textContent: "Ask the AI again" });
      again.onclick = attempt(async () => { if (state.asking) return say(WAIT); await api("/chat/" + id, { method: "DELETE" }); await send(question.replace(/^Explain more: /, "")); });
      box.append(again);
    }
    if (reply.web) {
      box.append(el("div", { className: "advice web" }, el("b", {}, icon("globe"), "References from Wikipedia, not from your documents"), el("div", { dir: "auto", textContent: reply.web.text }),
        ...reply.web.sources.filter((s) => s.url.startsWith("https://en.wikipedia.org/")).map((s) => el("p", {},
          el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", textContent: s.title }), ` “${s.text}”`)),
        reply.web.sources.length ? el("p", { className: "hint", textContent: "General information. It may not fit your case. Text from Wikipedia, licence CC BY-SA 4.0." }) : ""));
    }
    if (reply.advice) box.append(el("div", { className: "advice" }, el("b", {}, icon("spark"), "Explained by the AI, not from your documents"), el("div", { dir: "auto", textContent: reply.advice })));
  }
  $("talk").append(box);
  if (reply) box.append(answerTools({ question, reply, id }));
  $("talk").scrollTop = $("talk").scrollHeight;
}
function answerTools(turn) {
  const button = (name, text, work) => { const b = el("button", { type: "button" }, icon(name), text); b.onclick = attempt(work); return b; };
  return el("div", { className: "answerTools" },
    state.ai && !turn.reply.failed ? button("spark", "Explain more", () => send(`Explain more: ${turn.question.replace(/^Explain more: /, "")}`, turn.id)) : "",
    state.ai && state.webReady && !turn.reply.failed && !turn.reply.web?.sources.length ? references(turn) : "",
    button("save", "Save", () => saveTalk(turn)),
    button("copy", "Copy", async () => { try { await navigator.clipboard.writeText(asText([turn])); } catch { throw new Error("The browser did not allow copying. Select the text by hand."); } say("Copied."); }),
    button("trash", "Delete", async () => { await api("/chat/" + turn.id, { method: "DELETE" }); await drawTalk(); say("This question and its answer were deleted."); }));
}
function references(turn) {
  const b = el("button", { type: "button", title: "Look for background on Wikipedia. Only general words are sent there." }, icon("globe"), "References");
  b.onclick = attempt(async () => {
    b.disabled = true;
    b.lastChild.textContent = "Searching ...";
    try {
      const top = $("talk").scrollTop, reply = await api(`/chat/${turn.id}/web`, { method: "POST" });
      await drawTalk();
      $("talk").scrollTop = top;
      if (!reply.web.sources.length) say(reply.web.text);
    } finally { b.disabled = false; b.lastChild.textContent = "References"; }
  });
  return b;
}
function drawNext(questions) {
  const box = el("div", { className: "next" });
  for (const q of questions) {
    const b = el("button", { type: "button", dir: "auto", textContent: q });
    b.onclick = () => { $("question").value = q; $("askForm").requestSubmit(); };
    box.append(b);
  }
  if (questions.length) $("talk").append(box);
}
function showLast() { // the answer from its beginning, not from its end
  const last = [...$("talk").querySelectorAll(".me")].pop();
  if (last) $("talk").scrollTop += last.getBoundingClientRect().top - $("talk").getBoundingClientRect().top - 12;
}
async function drawTalk() {
  const about = state.open || "";
  const talk = await api("/chat?document=" + about);
  if (about !== (state.open || "")) return; // another view was opened meanwhile
  $("talk").replaceChildren();
  $("forget").hidden = $("saveTalk").hidden = !talk.length;
  talk.forEach((t) => drawTurn(t.question, t.reply, t.id));
  const waiting = state.asking && state.asking.about === about; // the answer is still on its way
  if (waiting) drawTurn(state.asking.question, null);
  else drawNext(talk.at(-1)?.reply.next || []);
  $("talk").scrollTop = $("talk").scrollHeight;
  if (!talk.length && !waiting) {
    const type = state.documents.find((d) => d.id === state.open)?.type;
    const examples = !state.ai ? ["Total amount", "Start date", "Phone number"]
      : type === "table" ? ["What stands out in this table?", "What is the total?", "How could I improve these numbers?"]
      : state.open ? ["Explain this document in simple words", "Which dates and amounts matter?", "What should I watch out for?"]
      : ["What are these documents about?", "Which dates and deadlines are there?", "What should I do first?"];
    const box = el("div", { className: "empty" }, el("span", { className: "round" }, icon("spark")), el("p", { textContent: state.ai ? "Ask for a fact, an explanation, advice or a solution." : "Search the text. For example:" }));
    for (const q of examples) {
      const b = el("button", { type: "button", textContent: q });
      b.onclick = () => { $("question").value = q; $("askForm").requestSubmit(); };
      box.append(b);
    }
    $("talk").append(box);
  }
}
$("askForm").onsubmit = attempt(async (event) => {
  event.preventDefault();
  await finishRecording();
  stopListening();
  const question = $("question").value.trim();
  if (!question) return $("question").focus();
  if (state.asking) return say(WAIT); // the text stays in the field
  if (!state.documents.some(askable)) { say(state.documents.some(busy) ? "Your document is still being read. Please wait a moment." : "Upload a document first."); return state.documents.length ? undefined : go("#/"); }
  setQuestion("");
  await send(question);
});
const WAIT = "The last question is still being answered. Please wait a moment.";
async function send(question, explain = "") {
  if (state.asking) return say(WAIT);
  state.asking = { question, about: state.open || "" };
  $("talk").querySelectorAll(".empty, .next").forEach((x) => x.remove());
  drawTurn(question, null);
  try {
    await api("/chat", { method: "POST", json: { question, explain, everything: !state.open, documents: state.open ? [state.open] : $("scope").value ? [$("scope").value] : [] } });
  } catch (error) {
    if (!$("question").value.trim() && !explain) setQuestion(question); // never over something new that was typed meanwhile
    if (error.message) say(error.message);
  } finally {
    state.asking = false;
    if (!$("chat").closest("section").hidden) { await drawTalk(); showLast(); } else await refresh();
  }
}
$("question").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("askForm").requestSubmit(); } };
const asText = (talk) => talk.map(({ question, reply }) => [`Question: ${question}`, `Answer: ${reply.text}`,
    ...reply.sources.map((s) => `Source: ${s.document}, page ${s.page}: "${s.text}"`), reply.warning ? `Note: ${reply.warning}` : "",
    reply.web ? [`References from Wikipedia: ${reply.web.text}`, ...reply.web.sources.map((s) => `Source: ${s.title}, ${s.url}`)].join("\r\n") : "",
    reply.advice ? `Explained by the AI, not from your documents: ${reply.advice}` : ""].filter(Boolean).join("\r\n")).join("\r\n\r\n");
async function talkAsText() {
  const text = asText((await api("/chat?document=" + (state.open || ""))).filter((t) => !state.turn || t.id === state.turn));
  keep(new Blob(["\ufeff" + text], { type: "text/plain" }), `Questions and answers ${new Date().toLocaleDateString("sv")}.txt`);
}
$("saveTalk").onclick = () => saveTalk();
function saveTalk(turn) { // one answer, or the whole conversation
  state.turn = turn?.id || "";
  state.saving = state.open;
  $("exportDialog").className = "talk";
  $("exportTitle").textContent = turn ? "Save this answer" : "Save the whole conversation";
  $("exportNote").textContent = "The file goes to your Downloads folder.";
  $("exportDialog").showModal();
}
$("forget").onclick = attempt(async () => { if (!confirm("Delete all questions and answers shown here? Files that you saved stay.")) return; await api("/chat?document=" + (state.open || ""), { method: "DELETE" }); await drawTalk(); });

// The question field grows with its text.
function setQuestion(text) {
  const field = $("question");
  field.value = text;
  field.style.height = "auto";
  field.style.height = Math.min(field.scrollHeight + 2, 150) + "px";
  field.scrollTop = field.scrollHeight;
}
$("question").oninput = () => { stopListening(); setQuestion($("question").value); };

// --- a question from the page Documents starts or continues the conversation about all documents
$("findForm").onsubmit = attempt(async (event) => {
  event.preventDefault();
  await finishRecording();
  stopListening();
  const text = $("find").value.trim();
  if (!text) return $("find").focus();
  if (state.asking) return say(WAIT);
  $("find").value = "";
  state.ask = text;
  go("#/ask");
});

// --- microphone. With a chosen language the browser writes the words while the person speaks.
// With "Any language" the page records, and the AI writes the words after Stop. Nothing is asked before Send is pressed.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const QUIET = 20000, LONGEST = 60000; // stop by itself after this time without a word, or of recording
const MICS = {
  mic: { field: "question", note: "listening", button: "Send", write: setQuestion },
  findMic: { field: "find", note: "findHears", button: "Ask", write: (text) => ($("find").value = text) },
};
const mic = { on: null, engine: null, recorder: null, before: "", lastWord: 0 };
const MAIN = "en-US en-GB ur-PK hi-IN ar-SA zh-CN es-ES fr-FR de-DE ru-RU pt-BR tr-TR".split(" "); // the big international languages first
const MORE = "bn-BD cs-CZ da-DK nl-NL fil-PH fi-FI el-GR gu-IN he-IL hu-HU id-ID it-IT ja-JP kn-IN ko-KR ms-MY ml-IN mr-IN ne-NP nb-NO fa-IR pl-PL pa-Guru-IN ro-RO sk-SK sw-KE sv-SE ta-IN te-IN th-TH uk-UA vi-VN".split(" ");
const voices = document.querySelectorAll(".voice");
function drawVoices() {
  const label = (code) => {
    const name = (locale) => new Intl.DisplayNames([locale], { type: "language" }).of(code.startsWith("en") ? code : code.split("-")[0]);
    const own = name(code), english = name("en");
    return own === english ? own : `${english} · ${own}`;
  };
  const options = (codes) => codes.map((value) => el("option", { value, textContent: label(value) })), saved = localStorage.getItem("voice");
  for (const list of voices) {
    const any = el("option", { value: "any", textContent: "Any language (automatic)" }), first = Recognition ? options(MAIN) : [];
    list.append(...first.slice(0, 1), any, ...first.slice(1), Recognition ? el("optgroup", { label: "More languages" }, ...options(MORE)) : "");
    list.value = Recognition ? "en-US" : "any";
    if ([...list.options].some((o) => o.value === saved)) list.value = saved;
    list.onchange = () => { localStorage.setItem("voice", list.value); voices.forEach((v) => (v.value = list.value)); stopListening(); };
  }
}
drawVoices();
function drawMic(working = "") {
  for (const [id, m] of Object.entries(MICS)) {
    const on = mic.on === id;
    $(id).setAttribute("aria-pressed", on && !working);
    $(id).disabled = Boolean(working);
    $(id).lastElementChild.textContent = on && !working ? "Stop" : "Speak";
    $(m.note).hidden = !on;
    $(m.note).replaceChildren(el("i", { className: "dot" }), working || (mic.recorder ? "Recording. Speak in any language, then press Stop. Your words appear after that." : `Listening. Speak now, your words appear in the field. Press ${m.button} when you are done.`));
  }
}
function stopListening() { // drops what is still being heard
  if (!mic.on) return;
  mic.on = null;
  if (mic.engine) { mic.engine.onresult = null; mic.engine.abort(); mic.engine = null; } // late words must not come back into the empty field
  if (mic.recorder) { mic.recorder.onstop = null; mic.recorder.stop(); release(); }
  drawMic();
}
function release() { clearTimeout(mic.timer); mic.recorder?.stream.getTracks().forEach((t) => t.stop()); mic.recorder = null; }
const fill = (text) => MICS[mic.on].write([mic.before, text].filter(Boolean).join(" "));
function listen() {
  const engine = (mic.engine = new Recognition());
  engine.lang = voices[0].value;
  engine.interimResults = true;
  mic.before = $(MICS[mic.on].field).value.trim();
  engine.onresult = (event) => {
    mic.lastWord = Date.now();
    fill([...event.results].map((r) => r[0].transcript.trim()).join(" ").trim());
  };
  engine.onerror = ({ error }) => {
    if (error === "no-speech" || error === "aborted") return;
    const id = mic.on;
    stopListening();
    // Some browsers have no service that writes the words. Then the AI writes them from a recording.
    if (id && state.ai && ["network", "service-not-allowed", "language-not-supported"].includes(error)) {
      return attempt(async () => { await record(id); say("This browser cannot write while you speak. It is recording instead: speak, then press Stop."); })();
    }
    say(error === "not-allowed" || error === "service-not-allowed" ? NOT_ALLOWED
      : error === "audio-capture" ? "No microphone was found."
      : error === "language-not-supported" ? "This browser cannot write this language. Choose “Any language (automatic)”."
      : "Speech could not be turned into text. Choose “Any language (automatic)”, or type.");
  };
  // The engine ends after every pause. It starts again until the person presses Stop or Send.
  engine.onend = () => {
    if (!mic.on || mic.engine !== engine) return;
    if (Date.now() - mic.lastWord > QUIET) return stopListening();
    listen();
  };
  engine.start();
}
const NOT_ALLOWED = `The microphone is blocked here. Allow it with the icon next to the address, or open ${location.host} in Chrome or Edge. Browsers inside other apps often block it.`;
async function record(id) {
  if (!state.ai) throw new Error("“Any language” needs the AI. Switch it on in Settings, or choose your language in the list.");
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (error) { throw new Error(error.name === "NotFoundError" ? "No microphone was found." : NOT_ALLOWED); }
  const parts = [], recorder = new MediaRecorder(stream);
  Object.assign(mic, { on: id, recorder, before: $(MICS[id].field).value.trim() });
  recorder.ondataavailable = (e) => parts.push(e.data);
  mic.written = new Promise((done) => {
    recorder.onstop = attempt(async () => {
      release();
      drawMic("Writing down your words ...");
      try {
        const answer = await api("/speech", { method: "POST", body: await asWav(new Blob(parts)) });
        if (mic.on === id) { if (answer.text) fill(answer.text); else say("No speech was heard. Try again, closer to the microphone."); }
      } finally { mic.on = null; drawMic(); done(); }
    });
  });
  mic.timer = setTimeout(finishRecording, LONGEST);
  recorder.start();
  drawMic();
}
async function finishRecording() {
  if (!mic.recorder) return;
  mic.recorder.stop();
  await mic.written;
}
async function asWav(blob) { // 16 kHz, one channel: small, and every AI service can read it
  const heard = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(await blob.arrayBuffer());
  const context = new OfflineAudioContext(1, Math.ceil(heard.duration * 16000), 16000), source = context.createBufferSource();
  source.buffer = heard;
  source.connect(context.destination);
  source.start();
  const sound = (await context.startRendering()).getChannelData(0), view = new DataView(new ArrayBuffer(44 + sound.length * 2));
  const word = (at, text) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF"); view.setUint32(4, 36 + sound.length * 2, true); word(8, "WAVEfmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true); view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true); word(36, "data"); view.setUint32(40, sound.length * 2, true);
  sound.forEach((v, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  return new Blob([view], { type: "audio/wav" });
}
for (const id of Object.keys(MICS)) {
  $(id).onclick = attempt(async () => {
    if (mic.on === id) return mic.recorder ? finishRecording() : stopListening();
    stopListening();
    if (voices[0].value === "any") return record(id);
    Object.assign(mic, { on: id, lastWord: Date.now() });
    try { listen(); drawMic(); } catch { mic.on = null; drawMic(); say("The microphone could not be started. Try again."); }
  });
}
$("find").oninput = stopListening;
addEventListener("hashchange", stopListening);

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

// --- AI settings and help
function drawAi() {
  $("aiOff").hidden = state.ai;
  $("aiSteps").hidden = state.hasKey || state.online;
  $("aiSwitch").checked = state.ai;
  $("webLine").hidden = $("helpWeb").hidden = !state.webReady;
  $("webSwitch").checked = state.web;
  $("webSwitch").disabled = !state.ai;
  $("aiSwitch").disabled = !state.hasKey;
  $("logout").hidden = !state.password;
  $("keyForm").hidden = state.online;
  $("limit").textContent = `Up to ${state.maxMb} MB each.`;
  $("keepTitle").textContent = state.ai ? "You decide about the AI" : "The AI is off";
  $("keepAi").textContent = state.ai ? `It sends the content to Google Gemini.${state.paid ? "" : " With the free key used here, Google may use it to improve its products."} For confidential files, switch the AI off in Settings before you upload.` : "The content of your files is not sent to anyone.";
  $("aiHint").textContent = !state.hasKey && state.online ? "Not available at the moment." : !state.hasKey ? "Possible after you saved a key. Until then nothing is sent to an AI."
    : state.ai ? "The content of your documents is sent to Google Gemini." : "Nothing is sent to an AI.";
  $("helpFiles").textContent = `${state.online ? "On the server of this program, in a space that only this tab can open." : "Only on this computer, in a space that only this tab can open."} They are deleted as soon as you close or refresh the page, or after an hour without use. If the browser crashes or your phone stops the page, they are deleted after 15 minutes. If the AI is on, the content is also sent to Google Gemini, and this program cannot delete it there.${state.paid ? "" : " With a free key, Google may use the content to improve its products, and people may read it."}`;
}
const openAi = () => { $("keyError").textContent = ""; $("aiDialog").showModal(); };
$("aiButton").onclick = $("aiOffButton").onclick = openAi;
$("helpButton").onclick = () => $("helpDialog").showModal();
$("webSwitch").onchange = attempt(async () => { await api("/background", { method: "POST", json: { on: $("webSwitch").checked } }); await refresh(); });
$("aiSwitch").onchange = attempt(async () => { await api("/ai", { method: "POST", json: { on: $("aiSwitch").checked } }); await refresh(); if (state.data) drawData(); });
$("keyForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/key", { method: "POST", json: { key: $("key").value.trim() } });
    $("key").value = "";
    $("keyError").textContent = "";
    await refresh();
    say("The key is saved. AI is on.");
  } catch (error) {
    $("keyError").textContent = error.message === "This entry is not valid." ? "This does not look like a key. Please copy it again." : error.message;
  }
};

// --- download all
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
$("exportButton").onclick = attempt(() => openSave(null));
async function openSave(one) { // one document, or null for all
  state.saving = one;
  $("exportDialog").className = "";
  $("withTalk").parentElement.hidden = !(await api("/chat?document=" + (one || ""))).length;
  $("withText").checked = false;
  const { columns, saved } = await api("/layouts");
  Object.assign(state, { columns, layouts: saved });
  drawColumns();
  drawLayouts();
  const chosen = state.documents.filter((d) => d.state === "done" && (!one || d.id === one)), waiting = chosen.filter((d) => d.status === "review").length;
  $("exportTitle").textContent = one ? `Save the results of ${chosen[0].name}` : "Save the results of all documents";
  $("exportNote").textContent = !waiting ? "The file goes to your Downloads folder." : one ? "This document should still be checked. The file says what to compare."
    : `${waiting} of ${chosen.length} documents should still be checked. They are orange in the Excel file.`;
  $("exportDialog").showModal();
}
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
    const kind = button.dataset.kind, talk = $("exportDialog").className === "talk", day = new Date().toLocaleDateString("sv");
    const one = state.documents.find((d) => d.id === state.saving), name = talk ? `Questions and answers ${day}` : one ? `${stem(one.name)} report` : `Documents ${day}`;
    if (kind === "txt") await talkAsText();
    else {
      const wanted = new URLSearchParams({ turn: talk ? state.turn : "", document: one?.id || "", layout: $("layout").value, results: !talk, talk: talk || ($("withTalk").checked && !$("withTalk").parentElement.hidden), text: $("withText").checked });
      say("Making the file ...");
      await save(`/export/${kind}?${wanted}`, `${name}.${kind}`);
    }
    $("exportDialog").close();
  });
}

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

// --- closing or refreshing the page deletes its workspace at once
const tell = (path) => own && fetch("/api/" + path, { method: "POST", keepalive: true, headers: { "X-App": "docassistant", "X-Workspace": own } }).catch(() => {});
addEventListener("beforeunload", (e) => { if (state.documents.length) e.preventDefault(); }); // the browser asks first
addEventListener("pagehide", () => { tell("leave"); forgetAll(); });
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
let used = false; // while somebody works in the page, the workspace stays
for (const kind of ["pointerdown", "keydown", "wheel"]) addEventListener(kind, () => (used = true), { passive: true });
setInterval(() => tell("alive"), 30 * 1000); // tells the server that this page still exists
setInterval(() => { if (used) { used = false; refresh(); } }, 4 * 60 * 1000);
$("fresh").onclick = attempt(async () => {
  if (!confirm("Delete all documents, data and questions of this tab now? Files that you saved stay.")) return;
  await api("/workspace", { method: "DELETE" });
  forgetAll();
  history.replaceState(null, "", "/");
  location.reload();
});

history.replaceState(null, "", location.pathname); // a new page starts empty at the beginning
refresh().then(route);
