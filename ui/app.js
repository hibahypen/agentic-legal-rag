// Whole-screen interface. Python sends the session (answers, running question, comparisons) and
// receives three actions: ask, compare and review. Passages, statements and questions are data: they are written with
// textContent only, never as HTML.
const NOTICE = "Not legal advice. Only the Official Journal of the European Union is authentic.";
// Node of the graph, name shown, explanation shown on hover.
const STEPS = [
  ["route", "Choose the law", "Decides whether to search the GDPR, the AI Act or both. Refuses questions about anything else."],
  ["rewrite", "Find the legal terms", "Turns everyday words into the titles of the articles: \"delete my data\" becomes \"Right to erasure\"."],
  ["retrieve", "Search the articles", "Finds the passages closest to the question."],
  ["grade", "Keep the useful ones", "Reads each passage and keeps those that answer the question."],
  ["draft", "Write the answer", "Writes one to three statements, each resting on one passage."],
  ["audit", "Check against the law", "Compares each statement with the words of its article."],
];
const ALONE = "Each question is read on its own: write it in full, in English or French.";
const VERDICT = { supported: "✓ Supported", partially_supported: "! Partly supported", not_supported: "✕ Not supported", not_checked: "Written by you, not checked" };
const VIEWS = ["Answer", "Compare"];
const SAMPLES = [
  "Can I ask a company to delete my data?",
  "How long does a controller have to report a personal data breach?",
  "Faut-il indiquer qu'une image est un deepfake ?",
  "How much was Google fined under the GDPR in 2019?",
];
// GDPR, Article 13(1): shown on the home page to explain the principle.
const EXAMPLE = {
  claim: "You must be informed of the purposes of the processing of your personal data and the legal basis for that processing.",
  citation: "GDPR, Article 13(1)",
  quote: "(c) the purposes of the processing for which the personal data are intended as well as the legal basis for the processing",
  text: "(b) the contact details of the data protection officer, where applicable;\n(c) the purposes of the processing for which the personal data are intended as well as the legal basis for the processing;\n(d) where the processing is based on point (f) of Article 6(1), the legitimate interests pursued by the controller or by a third party;",
};

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

// Start and end of the quote in the text, ignoring spaces and punctuation, or null.
function locate(text, quote) {
  const at = [];
  let flat = "";
  for (let i = 0; i < text.length; i++) if (/[\p{L}\p{N}]/u.test(text[i])) { at.push(i); flat += text[i].toLowerCase(); }
  const wanted = (quote || "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const start = wanted ? flat.indexOf(wanted) : -1;
  return start < 0 ? null : [at[start], at[start + wanted.length - 1] + 1];
}

function lawText(text, quote) {
  const range = locate(text, quote);
  const box = el("div", { class: "text" });
  let offset = 0;
  for (const line of text.split("\n")) {
    const from = range ? Math.max(range[0] - offset, 0) : 0;
    const to = range ? Math.min(range[1] - offset, line.length) : 0;
    const parts = to > from ? [line.slice(0, from), el("mark", {}, line.slice(from, to)), line.slice(to)] : [line];
    box.append(el("p", { class: /^\([a-z0-9]+\)\s/.test(line) ? "point" : "" }, ...parts));
    offset += line.length + 1;
  }
  return box;
}

function thread() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "thread");
  svg.setAttribute("aria-hidden", "true");
  return svg;
}

class App {
  constructor() {
    this.root = el("main", { class: "app" });
    this.header = el("header", { class: "top" });
    this.desk = el("div", { class: "desk" });
    // Built once: redrawing it would erase a question being typed.
    this.dock = el("footer", { class: "dock" }, this.askForm(), el("p", {}, ALONE, " ", NOTICE));
    this.page = { kind: "home" }; // home, live, or answer with its id
    this.resetAnswer();
    new ResizeObserver(() => this.tie()).observe(this.root);
    document.fonts.ready.then(() => this.tie()); // the text moves when its font arrives
    setInterval(() => this.tick(), 1000);
  }

  resetAnswer() {
    this.view = "Answer"; this.claim = 0; this.source = 0;
    this.edits = {}; this.editing = null; this.removed = new Set(); this.saving = false;
  }

  // New data from Python. Nothing is redrawn when nothing changed, as during most polls.
  update(data, send) {
    this.send = send;
    const key = JSON.stringify(data);
    if (key === this.key) return;
    // A late state may lack the answer on screen. Drawing it would jump back to the home page.
    const known = this.page.kind === "home" || (this.page.kind === "answer"
      ? data.answers.some((a) => a.id === this.page.id)
      : this.waiting || data.live || data.answers.length > this.asked);
    if (!known) return;
    this.key = key; this.data = data; this.saving = false;
    if (this.page.kind === "live") {
      if (data.answers.length > this.asked) { this.waiting = null; return this.open(data.answers.at(-1), true); }
      if (data.live) this.waiting = null;
    }
    // Once reviewed, the claims are renumbered: the marks of the draft no longer apply.
    const marked = this.removed.size > 0 || Object.keys(this.edits).length > 0;
    if (this.page.kind === "answer" && marked && this.current()?.outcome !== "needs_review") return this.open(this.current());
    const steps = data.live?.steps.length || 0;
    if (steps !== this.lastSteps) { this.lastSteps = steps; this.since = Date.now(); }
    this.draw();
  }

  ask(question) {
    const text = question.trim();
    if (!text || this.running()) return;
    this.resetAnswer();
    this.page = { kind: "live" };
    this.waiting = { question: text, steps: [], sources: [], error: "" };
    this.asked = this.data.answers.length;
    this.since = Date.now(); this.lastSteps = 0;
    this.send("ask", { question: text });
    this.draw();
  }

  open(answer, fresh = false) {
    this.resetAnswer();
    this.page = { kind: "answer", id: answer.id };
    this.source = Math.max(0, answer.sources.findIndex((s) => s.citation === answer.claims[0]?.citation));
    this.draw({ fresh, reveal: true });
  }

  live() { return this.waiting || this.data.live; }
  running() { const live = this.live(); return Boolean(live && !live.error); }
  current() {
    if (this.page.kind === "live") return this.live();
    return this.data.answers.find((a) => a.id === this.page.id);
  }

  draw({ fresh = false, reveal = false, smooth = false } = {}) {
    const item = this.page.kind === "home" ? null : this.current();
    const focused = this.root.getRootNode().activeElement?.dataset?.k;
    if (!item) {
      this.page = { kind: "home" };
      this.root.replaceChildren(this.home());
    } else {
      const old = [this.desk.querySelector(".sheet")?.scrollTop || 0, this.desk.querySelector(".side")?.scrollTop || 0];
      this.header.replaceChildren(...this.top(item).filter(Boolean));
      this.desk.className = "desk" + (this.view === "Compare" ? "" : " split");
      this.desk.onscroll = () => this.tie();
      this.desk.replaceChildren(...(this.view === "Compare" ? [this.compare(item)] : [this.sheet(item), this.side(item, fresh), thread()]));
      if (!this.dock.isConnected || this.root.firstChild !== this.header) this.root.replaceChildren(this.header, this.desk, this.dock);
      const law = this.desk.querySelector(".sheet"), side = this.desk.querySelector(".side");
      if (side) side.scrollTop = old[1];
      if (law) { law.scrollTop = old[0]; if (reveal) this.reveal(law, smooth); }
    }
    for (const button of this.root.querySelectorAll(".go")) button.disabled = this.running();
    if (focused) this.root.querySelector(`[data-k="${focused}"]`)?.focus({ preventScroll: true });
    requestAnimationFrame(() => this.tie());
  }

  reveal(law, smooth) {
    const mark = law.querySelector("mark");
    const top = mark ? mark.getBoundingClientRect().top - law.getBoundingClientRect().top + law.scrollTop - 150 : 0;
    law.scrollTo({ top: Math.max(0, top), behavior: smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "auto" });
  }

  tick() {
    const node = this.root.querySelector(".node.now span");
    if (!node || !this.running()) return;
    const seconds = Math.round((Date.now() - this.since) / 1000);
    node.textContent = `Working… ${seconds} s`;
    const box = this.root.querySelector(".wait-box");
    if (box && seconds >= 12 && this.live().steps.length < 3) box.textContent = "The first question takes longer, up to two minutes: the model is loading.";
  }

  askForm() {
    const input = el("input", { "aria-label": "Your question", placeholder: "Ask about the GDPR or the AI Act", maxlength: "1000" });
    return el("form", { class: "ask", onsubmit: (event) => {
      event.preventDefault();
      if (this.running() || !input.value.trim()) return;
      const question = input.value;
      input.value = "";
      this.ask(question);
    } }, input, el("button", { class: "go" }, "Ask"));
  }

  home() {
    const list = (title, items) => items.length ? el("div", { class: "samples" }, el("p", { class: "fine" }, title), ...items) : null;
    const row = (text, onclick) => el("button", { onclick }, text, el("i", {}, "→"));
    const live = this.running() ? [row(this.live().question, () => { this.page = { kind: "live" }; this.draw(); })] : [];
    const past = [...this.data.answers].reverse().map((a) => row(a.question, () => this.open(a)));
    return el("div", { class: "home" },
      el("div", { class: "hello" },
        el("span", { class: "brand" }, "Agentic Legal RAG"),
        el("h1", {}, "Ask EU law a question. See the words that ", el("em", {}, "prove the answer.")),
        this.askForm(),
        el("p", { class: "fine" }, ALONE),
        list("Being answered", live),
        list("This session", past),
        live.length || past.length ? null : list("For example", SAMPLES.map((q) => row(q, () => this.ask(q)))),
        el("p", { class: "fine" }, this.data.versions.join(". ") + ". ", NOTICE)),
      el("div", { class: "specimen", "aria-hidden": "true" },
        el("div", { class: "card open" }, el("span", { class: "said" }, EXAMPLE.claim),
          el("div", { class: "foot supported" }, el("b", {}, VERDICT.supported), EXAMPLE.citation)),
        el("div", { class: "sheet" }, lawText(EXAMPLE.text, EXAMPLE.quote)),
        thread()));
  }

  top(item) {
    const answered = this.page.kind === "answer";
    const show = (name) => {
      this.view = name;
      const known = this.data.baselines[item.id];
      if (name === "Compare" && (!known || known.state === "error")) this.send("compare", { id: item.id });
      this.draw();
    };
    return [
      el("div", { class: "bar" },
        el("button", { class: "brand", "data-k": "home", onclick: () => { this.page = { kind: "home" }; this.draw(); } }, "← Agentic Legal RAG"),
        answered ? el("div", { class: "views" }, ...VIEWS.map((name) => el("button", { "data-k": name, "aria-pressed": String(this.view === name), onclick: () => show(name) }, name, name === "Compare" ? el("small", {}, " with an AI that does not check") : null))) : null,
        answered ? el("button", { class: "ghost", "data-k": "export", onclick: () => this.save(item) }, "Export") : null),
      el("h1", {}, item.question),
      item.english && item.english !== item.question ? el("p", { class: "read-as" }, `Read in English as: ${item.english}`) : null,
      el("p", { class: "stage" }, answered || item.error ? "" : `Step ${Math.min(item.steps.length + 1, 6)} of 6: ${STEPS[Math.min(item.steps.length, 5)][1]}`),
      el("div", { class: "path" }, ...STEPS.map(([node, label, help], i) => {
        const step = item.steps.find((s) => s.node === node);
        const state = step ? "done" : answered || item.error ? "wait" : i === item.steps.length ? "now" : "wait";
        const text = step ? step.summary : state === "now" ? "Working…" : answered ? "Not needed" : "";
        return el("div", { class: `node ${state}`, title: help }, el("b", {}, label), el("span", {}, text));
      })),
    ];
  }

  save(answer) {
    const url = URL.createObjectURL(new Blob([`# ${answer.question}\n\n${answer.markdown}`], { type: "text/markdown" }));
    el("a", { href: url, download: "answer.md" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  sheet(item) {
    const found = item.steps.find((s) => s.node === "retrieve")?.found || [];
    if (item.sources.length) {
      const s = item.sources[this.source] || item.sources[0];
      return el("section", { class: "sheet", onscroll: () => this.tie(), tabindex: "0", "aria-label": "Article" },
        el("div", { class: "tabs" }, ...item.sources.map((other, i) => el("button", { "data-k": `source${i}`, "aria-pressed": String(i === this.source), onclick: () => {
          this.source = i;
          this.claim = (item.claims || []).findIndex((c) => c.citation === other.citation);
          this.draw({ reveal: true });
        } }, other.citation))),
        el("h2", {}, s.title),
        el("p", { class: "meta" }, `Consolidated text of ${s.version_date}. `, el("a", { href: s.url, target: "_blank", rel: "noopener" }, "Open on EUR-Lex")),
        lawText(s.text, item.claims?.[this.claim]?.quote));
    }
    if (found.length) return el("section", { class: "sheet" },
      el("p", { class: "meta" }, item.outcome ? "Passages read. None of them answers the question." : "Passages found. Which ones answer the question?"),
      el("ul", { class: "found" }, ...found.map((name) => el("li", {}, name))));
    if (item.outcome || item.error) return el("section", { class: "sheet" }, el("p", { class: "meta" }, "No article was read."));
    return el("section", { class: "sheet", "aria-label": "Searching" }, el("p", { class: "meta" }, "Searching the articles and annexes…"),
      ...[58, 92, 88, 95, 41, 90, 84, 62].map((width) => el("div", { class: "ghost-line", style: `width:${width}%` })));
  }

  side(item, fresh) {
    if (item.error) return el("section", { class: "side" }, this.message("No answer", item.error, el("button", { class: "main", onclick: () => { this.waiting = null; const q = item.question; this.data.live = null; this.ask(q); } }, "Try again")));
    if (!item.outcome) {
      const text = item.sources.length === 0 ? "The articles come first. The answer is written from them." : item.steps.length < 5 ? "Writing statements from these articles…" : "Checking each statement against its article…";
      return el("section", { class: "side" }, el("div", { class: "wait-box", role: "status" }, text));
    }
    if (item.outcome === "rejected") return el("section", { class: "side" }, this.message("Answer rejected", "You rejected the drafted answer. Nothing is published."));
    if (item.outcome === "out_of_scope") return el("section", { class: "side" }, this.message("Outside these texts", item.message));
    if (item.outcome === "not_found") {
      const drafted = item.steps.some((s) => s.node === "audit");
      return el("section", { class: "side" }, this.message("The texts do not settle this", drafted
        ? "An answer was drafted, but the cited article did not prove it. It was withheld instead of being shown to you."
        : "No passage found answers the question. " + ALONE));
    }
    const good = item.claims.filter((c) => c.verdict === "supported").length;
    const reviewed = item.claims.some((c) => c.review);
    const pending = item.outcome === "needs_review";
    const alone = item.claims.length === 1;
    return el("section", { class: "side" + (fresh ? " fresh" : ""), onscroll: () => this.tie(), "aria-label": "Answer" },
      el("div", { class: "score", role: "status" }, el("div", {}, ...item.claims.map((c) => el("i", { class: c.verdict }))),
        reviewed ? "Reviewed by you" : `${good} of ${item.claims.length} statement${item.claims.length > 1 ? "s" : ""} proven by the text`),
      this.completeness(item),
      this.data.notice ? el("p", { class: "notice", role: "alert" }, this.data.notice) : null,
      ...item.claims.map((c, i) => this.card(item, c, i, pending, alone)),
      pending && !alone ? el("div", { class: "none" }, el("p", {}, el("b", {}, "Your decision. "), "Some statements are not fully proven."), this.decision(item)) : null,
      el("ul", { class: "limits" }, ...item.limits.map((l) => el("li", {}, l))));
  }

  // Proven statements do not make a complete answer: say it, and show what was left out.
  completeness(item) {
    return el("div", { class: "left-out" },
      el("p", {}, "A proven statement is in the law. The answer may still be incomplete."),
      item.unused.length ? el("p", {}, "Also judged relevant, but not used in this answer:") : null,
      item.unused.length ? el("div", { class: "tabs" }, ...item.unused.map((citation) => {
        const i = item.sources.findIndex((s) => s.citation === citation);
        return el("button", { "data-k": `unused${i}`, onclick: () => { this.source = i; this.claim = -1; this.draw({ reveal: true }); this.root.querySelector(".sheet").scrollIntoView({ block: "nearest" }); } }, `${citation}: ${item.sources[i].title}`);
      })) : null);
  }

  message(title, text, action) {
    return el("div", { class: "none", role: "status" }, el("h2", {}, title), el("p", {}, text), action ? el("div", { class: "acts" }, action) : null);
  }

  card(item, c, i, pending, alone) {
    const show = () => {
      if (i === this.claim) return;
      this.claim = i;
      this.source = Math.max(0, item.sources.findIndex((s) => s.citation === c.citation));
      this.draw({ reveal: true, smooth: true });
    };
    const text = this.edits[i] ?? c.text;
    const changed = text !== c.text, gone = this.removed.has(i);
    const verdict = changed ? "not_checked" : c.verdict;
    const box = el("article", { class: "card" + (i === this.claim ? " open" : "") + (gone ? " gone" : ""), onclick: show },
      this.editing === i ? null : el("button", { class: "said", "data-k": `claim${i}` }, text),
      this.editing === i ? this.editor(c, i) : null,
      el("div", { class: "foot " + verdict }, el("b", {}, gone ? "Removed" : VERDICT[verdict]), c.citation || "No valid source"),
      c.quote && !changed ? el("p", { class: "proof" }, el("mark", {}, c.quote.replace(/[;}]+$/, ""))) : null,
      verdict === "partially_supported" || verdict === "not_supported" ? el("p", { class: "why" }, c.reason) : null);
    if (!pending || c.verdict === "supported" || this.editing === i) return box;
    const correct = gone ? null : el("button", { class: changed ? "" : "main", "data-k": `edit${i}`, onclick: () => { this.editing = i; this.claim = i; this.draw(); this.root.querySelector("textarea")?.focus(); } }, changed ? "Edit again" : "Correct it");
    if (alone) box.append(this.decision(item, correct));
    else box.append(el("div", { class: "acts" }, correct, el("button", { "data-k": `remove${i}`, onclick: (event) => {
      event.stopPropagation();
      if (gone) this.removed.delete(i); else this.removed.add(i);
      this.draw();
    } }, gone ? "Put back" : "Remove")));
    return box;
  }

  editor(c, i) {
    const area = el("textarea", { "aria-label": "Your version", maxlength: "1000" });
    area.value = this.edits[i] ?? c.text;
    const close = () => { this.editing = null; this.draw(); };
    return el("div", {}, area, el("div", { class: "acts" },
      el("button", { class: "main", onclick: () => {
        const text = area.value.trim();
        if (text && text !== c.text) this.edits[i] = text; else delete this.edits[i];
        close();
      } }, "Keep this version"),
      el("button", { onclick: close }, "Cancel")));
  }

  // Approve, publish the changes or reject. Python answers with the reviewed version.
  decision(item, first = null) {
    const kept = item.claims.map((_, i) => i).filter((i) => !this.removed.has(i));
    const changed = this.removed.size > 0 || Object.keys(this.edits).length > 0;
    const decide = (decision) => {
      const claims = decision === "edit" ? kept.map((i) => ({ number: i + 1, text: this.edits[i] ?? null })) : [];
      this.saving = true;
      this.send("review", { id: item.id, decision, claims });
      this.draw();
    };
    const off = this.saving || this.editing !== null;
    return el("div", { class: "acts" }, first,
      el("button", { class: changed ? "main" : "", "data-k": "publish", disabled: off || kept.length === 0, onclick: () => decide(changed ? "edit" : "approve") }, changed ? "Publish my version" : "Approve"),
      el("button", { "data-k": "reject", disabled: off, onclick: () => decide("reject") }, "Reject"));
  }

  compare(item) {
    const other = this.data.baselines[item.id] || { state: "running" };
    const simple = el("section", { class: "pane" }, el("h2", {}, "AI that does not check"), el("p", { class: "meta" }, "A simple RAG: it searches once, then answers. Same law, same model."));
    if (other.state === "running") simple.append(el("p", { role: "status" }, "Asking it the same question…"));
    else if (other.state === "error") simple.append(el("p", {}, other.error));
    else simple.append(this.flagged(other), el("p", { class: "meta" }, "Passages it read: " + other.sources.join("; ")),
      el("p", { class: "verdict-line" }, other.unproven.length ? "The figures in red are in none of the passages it read." : "Nothing in this answer was checked."));
    const shown = item.outcome === "answered" || item.outcome === "needs_review";
    return el("div", { class: "versus" }, simple,
      el("section", { class: "pane" }, el("h2", {}, "Agentic Legal RAG"), el("p", { class: "meta" }, "It keeps the useful passages, then checks each statement against its article."),
        ...(shown ? item.claims.map((c) => el("div", { class: "pair" }, el("p", {}, c.text), el("div", { class: "foot " + c.verdict }, el("b", {}, VERDICT[c.verdict]), c.citation))) : [el("p", {}, item.message)]),
        item.sources.length ? el("p", { class: "meta" }, "Passages it kept: " + item.sources.map((s) => s.citation).join("; ")) : null,
        el("p", { class: "verdict-line" }, shown ? "Every statement names the article it rests on." : "It gives no answer rather than an unproven one.")));
  }

  flagged({ text, unproven }) {
    const box = el("p", { class: "free" });
    let rest = text;
    while (rest) {
      const hits = unproven.map((figure) => [rest.indexOf(figure), figure]).filter(([at]) => at >= 0).sort((a, b) => a[0] - b[0]);
      if (!hits.length) break;
      const [at, figure] = hits[0];
      box.append(rest.slice(0, at), el("span", { class: "alarm" }, figure));
      rest = rest.slice(at + figure.length);
    }
    box.append(rest);
    return box;
  }

  // Draw the line from the open statement to the marked words.
  tie() {
    const root = this.root;
    const svg = root.querySelector(".thread"), mark = root.querySelector(".sheet mark"), card = root.querySelector(".card.open");
    if (!svg) return;
    svg.replaceChildren();
    if (!mark || !card) return;
    const box = svg.getBoundingClientRect(), sheet = root.querySelector(".sheet").getBoundingClientRect();
    const lines = [...mark.getClientRects()], c = card.getBoundingClientRect();
    if (!lines.length) return; // hidden on a narrow screen
    const last = lines.reduce((a, b) => (b.right > a.right ? b : a));
    const add = (name, attributes) => {
      const shape = document.createElementNS("http://www.w3.org/2000/svg", name);
      for (const [k, v] of Object.entries(attributes)) shape.setAttribute(k, v);
      svg.append(shape);
    };
    if (root.querySelector(".home")) {
      const x = c.left - box.left + 40, y1 = c.bottom - box.top, y2 = lines[0].top - box.top;
      add("path", { d: `M${x} ${y1} C${x} ${y1 + 40} ${x + 60} ${y2 - 50} ${x + 60} ${y2}` });
      return add("circle", { cx: x + 60, cy: y2, r: 5 });
    }
    const visible = last.top > sheet.top && last.bottom < sheet.bottom;
    const x1 = (visible ? last.right : sheet.right) - box.left + 3;
    const y1 = Math.min(Math.max((last.top + last.bottom) / 2, sheet.top + 12), sheet.bottom - 12) - box.top;
    const x2 = c.left - box.left, y2 = Math.min(Math.max(c.top + 28, box.top + 12), box.bottom - 12) - box.top;
    const bend = Math.max(40, (x2 - x1) / 2);
    add("path", { d: `M${x1} ${y1} C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}` });
    add("circle", { cx: x1, cy: y1, r: 5 }); add("circle", { cx: x2, cy: y2, r: 5 });
  }
}

// One screen for the whole page. Streamlit may remount the component after a run: the screen then
// moves to the new place with its state, instead of starting again from the home page.
let app = null;

export default function ({ data, parentElement, setTriggerValue }) {
  app ??= new App();
  if (app.root.parentNode !== parentElement) parentElement.append(app.root);
  app.update(data, setTriggerValue);
}
