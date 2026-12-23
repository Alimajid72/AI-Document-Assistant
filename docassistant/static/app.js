"use strict";
const $ = (id) => document.getElementById(id);
const state = { documents: [], ai: false, hasKey: false, online: false, password: false, saving: null, open: null, data: null, page: 1, editing: false, filter: "all", asking: false, columns: {}, layouts: {} };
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
const FILES = { docx: "word", docm: "word", pptx: "slides", pptm: "slides", xlsx: "excel", xlsm: "excel", csv: "excel", tsv: "excel" };

let messageTimer;
function say(text) {
  $("message").textContent = text;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => ($("message").textContent = ""), 6000);
}

// Every tab has its own workspace on the server. sessionStorage survives a refresh, but not closing the tab.
const PAGE = Math.random().toString(36).slice(2) + Date.now().toString(36);
let beginning = null;
function workspace() {
  const kept = sessionStorage.getItem("workspace");
  if (kept) return kept;
  beginning ??= api("/workspace", { method: "POST" })
    .then((made) => { sessionStorage.setItem("workspace", made.workspace); return made.workspace; })
    .finally(() => (beginning = null));
  return beginning;
}

async function api(path, options = {}) {
  const headers = { "X-App": "docassistant", "X-Page": PAGE };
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
      if (sessionStorage.getItem("workspace") === headers["X-Workspace"]) {
        sessionStorage.removeItem("workspace");
        say("Your earlier documents were deleted, because the page was closed or not used for a while. You can start again.");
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
  if (name === "ask") { $("askView").append($("chat")); drawScope(id); await drawTalk(); $("talk").scrollTop = $("talk").scrollHeight; if (!small()) $("question").focus(); }
  if (name === "documents") drawList();
});
addEventListener("hashchange", () => { route(); $("view").scrollTop = 0; });

// --- list of documents
const busy = (d) => d.state === "waiting" || d.state === "reading";
const needsCheck = (d) => d.state === "failed" || d.status === "review";
const isReady = (d) => d.state === "done" && d.status === "accepted";
let polling, lastList = "";

async function refresh() {
  clearTimeout(polling);
  try {
    const now = await api("/state");
    const before = state.documents.find((d) => d.id === state.open);
    Object.assign(state, { documents: now.documents, ai: now.ai, hasKey: now.has_key, online: now.online, password: now.password, maxMb: now.max_mb, web: now.web, webReady: now.web_ready });
    const text = JSON.stringify(now);
    if (text !== lastList) { lastList = text; drawList(); drawAi(); }
    const open = state.documents.find((d) => d.id === state.open);
    if (open && before && (busy(before) || busy(open))) { if (!busy(open)) state.data = null; await loadDocument(); }
  } catch (error) { if (error.message) say(error.message); }
  if (state.documents.some(busy)) polling = setTimeout(refresh, 800);
}

function statusOf(d) {
  if (d.state === "waiting") return ["busy", "Waiting"];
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
  if (!shown.length && some) $("list").replaceChildren(el("li", { className: "nothing", textContent: "No document fits. Change the search or choose All." }));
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
for (const id of ["files", "camera"]) $(id).onchange = () => { const files = [...$(id).files]; $(id).value = ""; upload(files); };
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
  $("docName").textContent = d.name;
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
    else out.push(el("div", { className: "reading" }, el("i", { className: "scan" }), el("b", { textContent: statusOf(listed)[1] }), el("p", { textContent: "The data appears here by itself. A scan takes a few seconds per page." })));
    return $("data").replaceChildren(...out);
  }
  if (d.issues.length) {
    const ok = el("button", { textContent: "I compared it, everything is right" });
    ok.onclick = attempt(async () => { state.data = await api(`/documents/${d.id}/confirm`, { method: "POST", json: { on: true } }); await refresh(); drawData(); });
    out.push(el("div", { className: "note warn" }, el("b", { textContent: "Please compare this with the page" }), el("ul", {}, ...d.issues.map((i) => el("li", { textContent: i }))), ok));
  } else out.push(el("div", { className: "note good", textContent: d.confirmed ? "Ready. You confirmed it." : d.fields.length || d.balances ? "Ready. All automatic checks passed." : "Ready. The document was read." }));
  if (d.summary) out.push(part("Summary", el("p", { textContent: d.summary })));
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
    out.push(el("div", { className: "note info" }, el("p", { textContent: "With AI you also get a summary and every other detail of this document." }), on));
  }
  const text = d.text.map((p) => p.text).join("\n\n");
  const copy = el("button", {}, icon("copy"), "Copy the text");
  copy.onclick = attempt(async () => { try { await navigator.clipboard.writeText(text); } catch { throw new Error("The browser did not allow copying. Select the text by hand."); } say("Copied."); });
  out.push(el("details", { open: d.kind !== "table" && !d.fields.length && !d.transactions.length && !d.details.length }, el("summary", { textContent: "Complete text of the document" }), text.trim() ? copy : "",
    ...d.text.flatMap((p) => [el("small", { textContent: `Page ${p.page}${p.source === "ocr" ? `, read from the picture (${p.confidence} % sure)` : ""}` }), el("pre", { textContent: p.text || "No text found" })])));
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
  if (!confirm(`Remove ${$("docName").textContent} and its data from the program? Your own file is not deleted.`)) return;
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
  const ready = state.documents.filter((d) => d.state === "done");
  $("scope").replaceChildren(el("option", { value: "", textContent: "all documents" }), ...ready.map((d) => el("option", { value: d.id, textContent: d.name })));
  $("scope").value = ready.some((d) => d.id === chosen) ? chosen : "";
}
function drawTurn(question, reply) {
  const one = Boolean(state.open);
  $("talk").append(el("div", { className: "me", dir: "auto", textContent: question }));
  const box = el("div", { className: "answer" }, el("div", { dir: "auto", textContent: reply ? reply.text : "Reading and thinking ..." }));
  if (!reply) box.classList.add("thinking");
  if (reply) {
    for (const s of reply.sources) {
      const button = el("button", { className: "source", title: "Open this page" }, el("b", { textContent: one ? `Page ${s.page} ›` : `${s.document}, page ${s.page} ›` }), `“${s.text}”`);
      button.disabled = !s.id;
      button.onclick = () => (s.id === state.open ? openPage(s.page) : go(`#/document/${s.id}/${s.page}`));
      box.append(button);
    }
    if (reply.warning) box.append(el("div", { className: "hint", textContent: reply.warning }));
    if (reply.web) {
      box.append(el("div", { className: "advice web" }, el("b", {}, icon("globe"), "From Wikipedia, not from the document"), el("div", { dir: "auto", textContent: reply.web.text }),
        ...reply.web.sources.filter((s) => s.url.startsWith("https://en.wikipedia.org/")).map((s) => el("p", {},
          el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", textContent: s.title }), ` “${s.text}”`)),
        reply.web.sources.length ? el("p", { className: "hint", textContent: "General information. It may not fit your case. Text from Wikipedia, licence CC BY-SA 4.0." }) : ""));
    }
    if (reply.advice) box.append(el("div", { className: "advice" }, el("b", {}, icon("spark"), "The AI’s own view, not from the document"), el("div", { dir: "auto", textContent: reply.advice })));
  }
  $("talk").append(box);
  $("talk").scrollTop = $("talk").scrollHeight;
}
async function drawTalk() {
  const about = state.open || "";
  const talk = await api("/chat?document=" + about);
  if (about !== (state.open || "")) return; // another view was opened meanwhile
  $("talk").replaceChildren();
  $("forget").hidden = $("saveTalk").hidden = !talk.length;
  talk.forEach((t) => drawTurn(t.question, t.reply));
  if (!talk.length) {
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
  stopListening();
  const question = $("question").value.trim();
  if (!question || state.asking) return;
  if (!state.documents.some((d) => d.state === "done")) { say("Upload a document first."); return go("#/"); }
  state.asking = true;
  $("talk").querySelector(".empty")?.remove();
  setQuestion("");
  drawTurn(question, null);
  try {
    await api("/chat", { method: "POST", json: { question, documents: state.open ? [state.open] : $("scope").value ? [$("scope").value] : [] } });
  } catch (error) {
    setQuestion(question);
    if (error.message) say(error.message);
  } finally {
    state.asking = false;
    await drawTalk();
  }
});
$("question").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("askForm").requestSubmit(); } };
$("saveTalk").onclick = attempt(async () => {
  const talk = await api("/chat?document=" + (state.open || ""));
  const text = talk.map(({ question, reply }) => [`Question: ${question}`, `Answer: ${reply.text}`,
    ...reply.sources.map((s) => `Source: ${s.document}, page ${s.page}: "${s.text}"`), reply.warning ? `Note: ${reply.warning}` : "",
    reply.web ? [`From Wikipedia: ${reply.web.text}`, ...reply.web.sources.map((s) => `Source: ${s.title}, ${s.url}`)].join("\r\n") : "",
    reply.advice ? `The AI's own view, not from the document: ${reply.advice}` : ""].filter(Boolean).join("\r\n")).join("\r\n\r\n");
  keep(new Blob(["\ufeff" + text], { type: "text/plain" }), `Questions and answers ${new Date().toLocaleDateString("sv")}.txt`);
});
$("forget").onclick = attempt(async () => { if (!confirm("Delete this conversation?")) return; await api("/chat?document=" + (state.open || ""), { method: "DELETE" }); await drawTalk(); });

// The question field grows with its text.
function setQuestion(text) {
  const field = $("question");
  field.value = text;
  field.style.height = "auto";
  field.style.height = Math.min(field.scrollHeight + 2, 150) + "px";
  field.scrollTop = field.scrollHeight;
}
$("question").oninput = () => { stopListening(); setQuestion($("question").value); };

// --- microphone. The browser writes the words while the person speaks. Nothing is sent before Send is pressed.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const QUIET = 20000; // stop by itself after this time without a word
const mic = { on: false, engine: null, before: "", lastWord: 0 };
function drawMic() {
  $("mic").setAttribute("aria-pressed", mic.on);
  $("micText").textContent = mic.on ? "Stop" : "Speak";
  $("listening").hidden = !mic.on;
}
function stopListening() {
  if (!mic.on) return;
  mic.on = false;
  mic.engine.onresult = null; // late words must not come back into the empty field
  mic.engine.abort();
  drawMic();
}
function listen() {
  const engine = (mic.engine = new Recognition());
  engine.lang = $("voice").value;
  engine.interimResults = true;
  mic.before = $("question").value.trim();
  engine.onresult = (event) => {
    mic.lastWord = Date.now();
    const words = [...event.results].map((r) => r[0].transcript.trim()).join(" ").trim();
    setQuestion([mic.before, words].filter(Boolean).join(" "));
  };
  engine.onerror = ({ error }) => {
    if (error === "no-speech" || error === "aborted") return;
    stopListening();
    say(error === "not-allowed" || error === "service-not-allowed" ? "The browser does not allow the microphone. Allow it next to the address, then try again."
      : error === "audio-capture" ? "No microphone was found."
      : error === "language-not-supported" ? "This browser cannot write this language. Try Chrome or Edge."
      : "Speech could not be turned into text. Check the internet, or type the question.");
  };
  // The engine ends after every pause. It starts again until the person presses Stop or Send.
  engine.onend = () => {
    if (!mic.on || mic.engine !== engine) return;
    if (Date.now() - mic.lastWord > QUIET) return stopListening();
    listen();
  };
  engine.start();
}
$("mic").onclick = () => {
  if (mic.on) return stopListening();
  if (!Recognition) return say("This browser cannot turn speech into text. Use Chrome, Edge or Safari, or type the question.");
  Object.assign(mic, { on: true, lastWord: Date.now() });
  try { listen(); drawMic(); } catch { mic.on = false; say("The microphone could not be started. Try again."); }
};
$("voice").value = localStorage.getItem("voice") === "ur-PK" ? "ur-PK" : "en-US";
$("voice").onchange = () => { localStorage.setItem("voice", $("voice").value); stopListening(); };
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
  $("keepAi").textContent = state.ai ? " To read them, the AI sends their content to Google Gemini. You can switch that off in Settings." : "";
  $("aiHint").textContent = !state.hasKey && state.online ? "Not available at the moment." : !state.hasKey ? "Possible after you saved a key. Until then nothing is sent to an AI."
    : state.ai ? "The content of your documents is sent to Google Gemini." : "Nothing is sent to an AI.";
  $("helpFiles").textContent = `${state.online ? "On the server of this program, in a space that only this tab can open." : "Only on this computer, in a space that only this tab can open."} They are deleted about a minute after you close the tab, or after an hour without use. If the browser crashes or your phone stops the page, they are deleted after 15 minutes. If the AI is on, the content is also sent to Google Gemini.`;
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
  const { columns, saved } = await api("/layouts");
  Object.assign(state, { columns, layouts: saved });
  drawColumns();
  drawLayouts();
  const chosen = state.documents.filter((d) => d.state === "done" && (!one || d.id === one)), waiting = chosen.filter((d) => d.status === "review").length;
  $("exportTitle").textContent = one ? `Save the data of ${chosen[0].name}` : "Save the data of all documents";
  $("exportNote").textContent = !waiting ? "The file goes to your Downloads folder." : one ? "This document should still be checked. It is orange in the Excel file."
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
    const one = state.documents.find((d) => d.id === state.saving), name = one ? stem(one.name) : `Documents ${new Date().toLocaleDateString("sv")}`;
    await save(`/export/${button.dataset.kind}?document=${one?.id || ""}&layout=${encodeURIComponent($("layout").value)}`, `${name}.${button.dataset.kind}`);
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

// --- closing the tab deletes its workspace. After a refresh, the new page comes back in time and keeps it.
addEventListener("pagehide", () => {
  const kept = sessionStorage.getItem("workspace");
  if (kept) fetch("/api/leave", { method: "POST", keepalive: true, headers: { "X-App": "docassistant", "X-Workspace": kept, "X-Page": PAGE } }).catch(() => {});
});
addEventListener("pageshow", (e) => { if (e.persisted) refresh().then(route); });
let used = false; // while somebody works in the page, the workspace stays
for (const kind of ["pointerdown", "keydown", "wheel"]) addEventListener(kind, () => (used = true), { passive: true });
setInterval(() => { // tells the server that this tab still exists
  const kept = sessionStorage.getItem("workspace");
  if (kept) fetch("/api/alive", { method: "POST", headers: { "X-App": "docassistant", "X-Workspace": kept, "X-Page": PAGE } }).catch(() => {});
}, 30 * 1000);
setInterval(() => { if (used) { used = false; refresh(); } }, 4 * 60 * 1000);
$("fresh").onclick = attempt(async () => {
  if (!confirm("Delete all documents, data and questions of this tab now? Files that you saved stay.")) return;
  await api("/workspace", { method: "DELETE" });
  sessionStorage.removeItem("workspace");
  history.replaceState(null, "", "/");
  location.reload();
});

refresh().then(route);
