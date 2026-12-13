/* Plant timing for Marketing Studio (editorial view only, ?editorial=1). Static page: nothing is written to the repository from here.
   Data: data/timing.json (schema plant-timing/2), one individually researched record per plant, four sections approved separately: planting, interest, marketing, safety.
   Edits are kept in this browser (localStorage) and saved with "Download timing.json"; tools/timing_tool.py apply writes them to the repository.
   The hash must match tools/timing_tool.py section_hash (canonical JSON, NFC strings, sorted keys). See docs/PLANT_TIMING.md. */
(function () {
  "use strict";
  const KEY = "plantTimingDraft", SECTIONS = ["planting", "interest", "marketing", "safety"];
  const SECTION_LABEL = { planting: "Planting windows", interest: "Seasonal interest", marketing: "Marketing opportunities", safety: "Plant safety (preparation only: never published automatically)" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const STATE_LABEL = { best: "Best", possible: "Possible", unsuitable: "Not suitable", unknown: "Unknown" };
  const RES_LABEL = { not_researched: "Not researched", researched: "Researched", partial: "Partly researched", unknown: "Nothing reliable found", conflict: "Sources conflict: your decision" };
  const INTENT = { plan_ahead: "Plan ahead", plant_now: "Plant now", enjoy: "Enjoy this month" };
  const EDITORIAL = (() => { try { return new URLSearchParams(location.search).get("editorial") === "1"; } catch (e) { return false; } })();
  const S = { doc: null, baseSha: null, plants: [], edit: false, dirty: false, filter: "" };
  const PT = window.PlantTiming = { state: S, editorial: EDITORIAL };
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = m => { if (typeof window.toast === "function") window.toast(m); };
  const nfc = s => String(s || "").normalize("NFC").trim();
  const today = () => new Date().toISOString().slice(0, 10);

  /* ---- hashing (identical to tools/timing_tool.py section_hash) ---- */
  async function sha256(str) {
    if (!(window.crypto && crypto.subtle)) throw new Error("Hashing needs a secure page (https or localhost).");
    const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
    return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
  }
  const norm = o => typeof o === "string" ? nfc(o) : Array.isArray(o) ? o.map(norm) : o && typeof o === "object" ? Object.fromEntries(Object.entries(o).map(([k, v]) => [nfc(k), norm(v)])) : o;
  const canon = o => { o = norm(o); const w = v => Array.isArray(v) ? "[" + v.map(w).join(",") + "]" : v && typeof v === "object" ? "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + w(v[k])).join(",") + "}" : JSON.stringify(v); return w(o); };
  const idsIn = o => { let out = []; if (Array.isArray(o)) o.forEach(x => out = out.concat(idsIn(x))); else if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) out = k === "sources" && Array.isArray(v) ? out.concat(v.filter(x => typeof x === "string")) : out.concat(idsIn(v)); return out; };
  function content(rec, name) {
    const sec = rec[name] || {}, body = {}; for (const [k, v] of Object.entries(sec)) if (!["status", "approvedHash", "approvedOn"].includes(k)) body[k] = v;
    const by = Object.fromEntries((rec.sources || []).map(s => [s.id, s]));
    return { body, sources: [...new Set(idsIn(body))].sort().filter(i => by[i]).map(i => Object.fromEntries(["id", "label", "url", "evidence", "note", "excerpts", "facts", "scope", "scopeNote"].map(k => [k, by[i][k] ?? ""]))) };
  }
  const sectionHash = (rec, name) => { const c = content(rec, name); if (name === "marketing") c.depends = { planting: content(rec, "planting"), interest: content(rec, "interest") }; return sha256(name + "\n" + canon(c)); };
  PT.sectionHash = sectionHash;
  const blocked = (rec, name) => ((rec.research || {}).conflicts || []).filter(c => !nfc(c.decision) && (c.affects || []).includes(name)).map(c => c.id);
  async function checkApprovals() {
    for (const rec of Object.values(S.doc.plants)) for (const n of SECTIONS) { const s = rec[n]; if (s && s.status === "approved") { try { s._invalid = (await sectionHash(rec, n)) !== s.approvedHash || blocked(rec, n).length > 0 || weak(rec, n).length > 0; } catch (e) { s._invalid = true; } } }
  }
  const weak = (rec, name) => { const out = []; for (const sec of name === "marketing" ? ["marketing", "planting", "interest"] : [name]) { const sx = rec[sec] || {}, lv = []; Object.values(sx.forms || {}).forEach(f => Object.values(f.basis || {}).forEach(b => lv.push(b.level))); (sx.conditions || []).forEach(c => lv.push(c.level)); (sx.items || []).forEach(i => lv.push(i.level));
      if (lv.includes("S")) out.push(sec + " has claims resting on a source summary"); const by = Object.fromEntries((rec.sources || []).map(s => [s.id, s])); const body = {}; for (const [k, v] of Object.entries(sx)) if (!["status", "approvedHash", "approvedOn"].includes(k)) body[k] = v;
      if (idsIn(body).some(i => !by[i] || by[i].evidence !== "verified")) out.push(sec + " cites a source whose page has not been directly verified"); } return [...new Set(out)]; };
  const secStatus = s => !s ? "none" : s._invalid ? "invalid" : s.status;

  async function load(catalogueJson) {
    S.plants = catalogueJson.plants || []; S.doc = { schema: "plant-timing/2", plants: {} };
    try { const r = await fetch("./data/timing.json", { cache: "no-store" }); if (r.ok) { const raw = await r.text(); S.doc = JSON.parse(raw); try { S.baseSha = await sha256(raw); } catch (e) { S.baseSha = null; } } } catch (e) { /* none */ }
    try { const d = JSON.parse(localStorage.getItem(KEY) || "null"); if (EDITORIAL && d && d.baseSha && d.baseSha === S.baseSha && d.doc) { S.doc = d.doc; S.dirty = true; } } catch (e) { /* ignore */ }
    await checkApprovals(); if (EDITORIAL) injectUi();
  }
  PT.load = load;
  const persist = () => { try { if (S.dirty && S.baseSha) localStorage.setItem(KEY, JSON.stringify({ baseSha: S.baseSha, doc: S.doc })); else localStorage.removeItem(KEY); } catch (e) { /* ignore */ } };
  const recOf = id => (S.doc && S.doc.plants[id]) || { research: { status: "not_researched" } };
  const known = (rec, n) => { const s = rec[n]; if (!s) return false; if (n === "planting") return Object.values(s.forms || {}).some(f => Object.values(f.months).some(v => v !== "unknown")); return !!((s.items || s.opportunities || []).length); };

  const readyForReview = r => r.research.status !== "not_researched" && attention(r).length === 0 && SECTIONS.some(n => r[n] && secStatus(r[n]) !== "approved" && known(r, n));
  PT.match = p => { if (!EDITORIAL || !S.filter) return true; const r = recOf(p.id), rs = r.research.status; const f = S.filter;
    return f === "attention" ? rs !== "not_researched" && attention(r).length > 0 : f === "catpending" ? rs !== "not_researched" && ((r.interest || {}).items || []).some(i => i.fromCatalogue && !i.monthlyAcceptance) : f === "catdiff" ? attention(r).includes("catalogue flowering months differ from the source") : f === "plantingunknown" ? rs !== "not_researched" && !known(r, "planting") : f === "safetynone" ? rs !== "not_researched" && !known(r, "safety") : f === "summaryonly" ? attention(r).includes("claims resting on a source summary") || attention(r).includes("source not directly verified") : f === "warnings" ? ((r.safety || {}).items || []).some(i => i.kind !== "none_found") : f === "none" ? rs === "not_researched" : f === "conflict" ? rs === "conflict" : f === "partial" ? rs === "partial" : f === "unknown" ? rs === "unknown" : f === "ready" ? readyForReview(r) : f === "draft" ? SECTIONS.some(n => r[n] && secStatus(r[n]) !== "approved") : f === "approved" ? SECTIONS.some(n => secStatus(r[n]) === "approved") : true; };
  PT.cardHtml = p => { if (!EDITORIAL) return ""; const r = recOf(p.id), rs = r.research.status, ap = SECTIONS.filter(n => secStatus(r[n]) === "approved").length, dr = SECTIONS.filter(n => r[n] && secStatus(r[n]) !== "approved").length;
    return '<div class="ptRow"><span class="ptPill ' + rs + '" title="' + esc(RES_LABEL[rs]) + '">Timing: ' + esc(RES_LABEL[rs]) + (ap || dr ? " · " + ap + " approved, " + dr + " draft" : "") + "</span>" + (readyForReview(r) ? ' <span class="ptPill ready" title="All checks pass: verified sources, no conflict, nothing unknown flagged. Review the summary, then approve each section yourself.">Ready for your review</span>' : "") + (attention(r).length ? ' <span class="ptPill attn" title="' + esc(attention(r).join("; ")) + '">' + attention(r).length + " to check</span>" : "") + "</div>"; };
  PT.statsText = () => { if (!EDITORIAL || !S.doc) return ""; const v = Object.values(S.doc.plants), c = s => v.filter(r => r.research.status === s).length; return " · timing: " + (v.length - c("not_researched")) + " researched, " + c("conflict") + " conflicts" + (S.dirty ? " · unsaved timing edits" : ""); };

  const LVL = { V: "Directly verified", S: "Source summary", E: "Editorial interpretation", C: "Original catalogue (not externally verified)" };
  const lvlHtml = l => '<span class="ptLvl ' + esc(l) + '" title="' + esc({ V: "Stated by a source page that was opened and checked", S: "Rests on a summary: not yet checked against the page", E: "Our own conclusion from the source", C: "The catalogue's own record in plants.json. No external source has been checked for it." }[l] || "") + '">' + esc(LVL[l] || l) + "</span>";
  const PREC = { catalogue_months: "original catalogue months (not externally verified)", source_months: "months stated by the source", season_mapped: "season converted to months (editorial convention)", year_round: "year-round characteristic (never an enjoy-this-month claim)", unspecified: "months not established (never an enjoy-this-month claim)" };
  const VERDICT = { agrees: "RHS page agrees with the catalogue", narrower: "Catalogue is narrower than the RHS wording", wider: "Catalogue is wider than the RHS wording", differs: "Catalogue and RHS wording differ", not_comparable: "Cannot be compared with the RHS wording" };
  const mtext = m => (m || []).length ? (window.PlantCare ? PlantCare.monthText(m) : m.join(",")) : "no months";
  const attention = rec => { const r = rec.research || {}, out = []; if (r.status === "not_researched") return ["not researched"];
    if (r.status === "conflict") out.push("unresolved source conflict"); if (!known(rec, "planting")) out.push("planting unknown"); if (!known(rec, "safety")) out.push("safety not assessed");
    const lv = []; for (const sec of ["planting", "interest", "safety"]) { const sx = rec[sec] || {}; Object.values(sx.forms || {}).forEach(f => Object.values(f.basis || {}).forEach(b => lv.push(b.level))); (sx.conditions || []).forEach(c => lv.push(c.level)); (sx.items || []).forEach(i => lv.push(i.level)); }
    if (lv.includes("S")) out.push("claims resting on a source summary"); if ((rec.sources || []).some(x => x.evidence !== "verified")) out.push("source not directly verified");
    const it = (rec.interest || {}).items || []; if (it.some(i => i.catalogueCheck && ["narrower", "wider", "differs"].includes(i.catalogueCheck.verdict))) out.push("catalogue flowering months differ from the source");
    if (it.some(i => i.precision === "unspecified")) out.push("interest months not established"); return out; };
  PT.attention = attention;
  /* ---- detail ---- */
  const srcLabel = (rec, id) => { const s = (rec.sources || []).find(x => x.id === id); return s ? '<a target="_blank" rel="noopener" href="' + esc(s.url) + '" title="' + esc(s.note) + '">' + esc(id) + "</a>" : esc(id); };
  const basisHtml = (rec, b) => Object.entries(b || {}).map(([st, x]) => '<div class="ptBasis"><b>' + esc(STATE_LABEL[st]) + '</b> ' + lvlHtml(x.level) + " " + (x.sources || []).map(i => srcLabel(rec, i)).join(", ") + (x.note ? " · " + esc(x.note) : "") + "</div>").join("");
  const defMonths = x => { const cc = x.catalogueCheck || {}; return (["wider", "differs"].includes(cc.verdict) && (cc.pageMonths || []).length) ? x.months.filter(m => cc.pageMonths.includes(m)) : x.months.slice(); };
  function accHtml(rec, x, s) {
    const a = x.monthlyAcceptance, idx = (s.items || []).indexOf(x);
    const state = a ? '<div class="ptAcc yes">Accepted by you on ' + esc(a.on) + " for monthly marketing: <b>" + esc(mtext(a.months)) + "</b>. These remain the original catalogue months, not an external source.</div>"
      : '<div class="ptAcc no">The catalogue\'s own months. No external source states them, and they will not produce a monthly Enjoy opportunity until you accept them. Proposed months if you accept: <b>' + esc(mtext(defMonths(x))) + "</b>.</div>";
    const btn = S.edit ? (a ? '<button type="button" class="pcBtn" data-tact="withdraw-cat" data-idx="' + idx + '">Withdraw acceptance</button>' : '<button type="button" class="pcBtn" data-tact="accept-cat" data-idx="' + idx + '">Accept these months for monthly marketing</button>') : "";
    return "(original catalogue flowering months, kept unchanged)" + state + btn;
  }
  function sectionBody(rec, n) {
    const s = rec[n]; if (n === "planting") {
      const forms = Object.entries(s.forms || {}).map(([k, f]) => '<div class="ptForm"><h5>' + esc(((((S.doc || {}).registries || {}).forms) || {})[k] || k) + '</h5><div class="ptMonths">' + MONTHS.map((m, i) => '<span class="ptM ' + f.months[i + 1] + '" title="' + esc(STATE_LABEL[f.months[i + 1]]) + '">' + m + "</span>").join("") + "</div><p>" + esc(f.summary) + "</p>" + basisHtml(rec, f.basis) + "</div>").join("");
      const cond = (s.conditions || []).map(c => "<li>" + esc(c.text) + " " + lvlHtml(c.level) + " " + (c.sources || []).map(i => srcLabel(rec, i)).join(", ") + (c.note ? " · " + esc(c.note) : "") + "</li>").join("");
      return forms + (cond ? '<h5>Conditions</h5><ul class="ptList">' + cond + "</ul>" : ""); }
    if (n === "interest") return '<ul class="ptList">' + (s.items || []).map(x => { const cc = x.catalogueCheck;
      return "<li><b>" + esc(((((S.doc || {}).registries || {}).interest) || {})[x.type] || x.type) + "</b>: " + esc(mtext(x.months)) + " " + lvlHtml(x.level) + ' <span class="ptPrec ' + esc(x.precision) + '">' + esc(PREC[x.precision] || x.precision || "") + "</span> " +
        (x.fromCatalogue ? accHtml(rec, x, s) : (x.sources || []).map(i => srcLabel(rec, i)).join(", ")) + (x.sourceWording ? '<div class="ptWord">Source wording: <q>' + esc(x.sourceWording) + "</q></div>" : "") + (x.note ? " · " + esc(x.note) : "") +
        (cc ? '<div class="ptCC ' + esc(cc.verdict) + '"><b>' + esc(VERDICT[cc.verdict] || cc.verdict) + "</b>" + (cc.pageWording ? '<div class="ptWord">RHS wording: <q>' + esc(cc.pageWording) + "</q></div>" : "") + ((cc.pageMonths || []).length ? "<div>RHS months read from it: " + esc(mtext(cc.pageMonths)) + "</div>" : "") +
          ((cc.proposedMonths || []).length ? "<div>Proposed for your review (the catalogue is NOT changed): <b>" + esc(mtext(cc.proposedMonths)) + "</b></div>" : "") + "<div>" + esc(cc.note) + "</div></div>" : "") + "</li>"; }).join("") + "</ul>";
    if (n === "safety") return '<p class="ptSafeNote">Preparation for future copy only. A missing warning is not evidence that a plant is safe.</p><ul class="ptList">' + (s.items || []).map(x => '<li class="ptSafe ' + esc(x.kind) + '"><b>' + esc(((((S.doc || {}).registries || {}).safety) || {})[x.kind] || x.kind) + "</b> " + lvlHtml(x.level) + " " + (x.sources || []).map(i => srcLabel(rec, i)).join(", ") + '<div class="ptWord">Page wording: <q>' + esc(x.text) + "</q></div>" + (x.note ? "<div>" + esc(x.note) + "</div>" : "") + "</li>").join("") + "</ul>";
    return '<ul class="ptList">' + (s.opportunities || []).map(o => "<li><b>" + esc(INTENT[o.intent]) + "</b>: " + esc(mtext(o.months)) + " · " + esc(o.note) + "</li>").join("") + "</ul>";
  }
  function sectionHtml(rec, n) {
    const s = rec[n], st = secStatus(s), blk = blocked(rec, n);
    if (!s) return '<div class="ptSec"><div class="ptSecTop"><b>' + SECTION_LABEL[n] + '</b><span class="ptBadge none">Unknown: ' + (n === "safety" ? "not assessed" : "nothing recorded") + '</span></div></div>';
    const acts = S.edit ? '<div class="ptActs">' + (st === "approved" ? '<button type="button" class="pcBtn" data-tact="draft" data-sec="' + n + '">Return to draft</button>' : blk.length ? '<button type="button" class="pcBtn" disabled>Approve (blocked by conflict ' + esc(blk.join(", ")) + ")</button>" : weak(rec, n).length ? '<button type="button" class="pcBtn" disabled title="' + esc(weak(rec, n).join("; ")) + '">Approve (blocked: source not directly verified)</button>' : '<button type="button" class="pcBtn primary" data-tact="approve" data-sec="' + n + '">Approve this section</button>') + "</div>" : "";
    return '<div class="ptSec ' + st + '"><div class="ptSecTop"><b>' + SECTION_LABEL[n] + '</b><span class="ptBadge ' + st + '">' + (st === "approved" ? "Approved " + esc(s.approvedOn || "") : st === "invalid" ? "Approval void: edited or conflicted" : "Draft") + "</span></div>" + sectionBody(rec, n) + edNote(rec, n) + acts + "</div>";
  }
  function edNote(rec, n) {
    if (n !== "planting" && n !== "marketing") return "";
    const ed = Object.values(((rec.planting || {}).forms) || {}).some(f => ((f.basis || {}).best || {}).level === "E");
    return '<div class="ptEdNote">' + (ed ? "<b>Editorial recommendation.</b> The best months are our interpretation of RHS guidance (see the basis lines marked Editorial), not months RHS states for this plant. " : "") + "Approving this section means you accept the recommendation and its conditions. It does not mean RHS stated these exact months.</div>";
  }
  function conflictHtml(rec) {
    return ((rec.research || {}).conflicts || []).map(c => '<div class="ptConf"><b>' + esc(c.id) + ": " + esc(c.topic) + "</b> (affects " + esc((c.affects || []).join(", ")) + ")<ul>" + c.positions.map(p => "<li>" + srcLabel(rec, p.source) + ": " + esc(p.says) + "</li>").join("") + "</ul>" +
      (nfc(c.decision) ? '<div class="ptDecided">Decision: ' + esc(c.decision) + "</div>" : S.edit ? '<label>Your decision<textarea rows="2" data-conf="' + esc(c.id) + '" placeholder="Which reading should be used, and why"></textarea></label><button type="button" class="pcBtn" data-tact="decide" data-conf="' + esc(c.id) + '">Record decision</button>' : '<div class="ptUndecided">Awaiting your decision</div>')).join("");
  }
  PT.renderDetail = function (p) {
    const box = $("#timingBox"); if (!box || !EDITORIAL) return; const rec = recOf(p.id), r = rec.research, rs = r.status;
    let html = '<section class="pcSec"><div class="pcHead"><h3>Timing for Marketing Studio</h3><div class="pcTools"><label class="pcToggle"><input type="checkbox" data-tact="edit-mode"' + (S.edit ? " checked" : "") + "> Edit mode</label>" +
      (S.dirty ? '<button type="button" class="pcBtn primary" data-tact="download">Download timing.json</button><button type="button" class="pcBtn" data-tact="discard">Discard edits</button>' : "") + '</div></div><p class="ptRes"><span class="ptPill ' + rs + '">' + esc(RES_LABEL[rs]) + "</span> " + (r.checkedOn ? "checked " + esc(r.checkedOn) : "") + "</p>";
    if (rs === "not_researched") html += '<p class="pcEmpty">This plant has not been researched yet. Nothing is assumed from its type or group.</p>';
    else {
      const att = attention(rec);
      html += '<div class="ptAttn ' + (att.length ? "yes" : "no") + '"><b>' + (att.length ? "Needs your attention before approval" : "Nothing flagged") + "</b>" + (att.length ? "<ul>" + att.map(x => "<li>" + esc(x) + "</li>").join("") + "</ul>" : "") + '<div class="ptLegend">Evidence classes: <span class="ptLvl V">Directly verified</span> <span class="ptLvl S">Source summary</span> <span class="ptLvl E">Editorial interpretation</span> <span class="ptLvl C">Original catalogue, not externally verified</span> and <span class="ptM unknown">Unknown</span>, which means no evidence: it is never read as unsuitable.</div></div>';
      html += "<p>" + esc(r.summary) + "</p>" + ((r.qa || []).length ? '<details class="ptQa"><summary>Changes made in the evidence QA pass (' + r.qa.length + ")</summary><ul>" + r.qa.map(m => "<li>" + esc(m) + "</li>").join("") + "</ul></details>" : "") + ((r.missing || []).length ? '<div class="ptMissing"><b>Unknown or missing</b><ul>' + r.missing.map(m => "<li>" + esc(m) + "</li>").join("") + "</ul></div>" : "") + conflictHtml(rec);
      html += SECTIONS.map(n => sectionHtml(rec, n)).join("");
      html += '<details class="ptSources"><summary>Sources (' + (rec.sources || []).length + ")</summary><ul>" + (rec.sources || []).map(s => "<li><b>" + esc(s.id) + '</b> <a target="_blank" rel="noopener" href="' + esc(s.url) + '">' + esc(s.label) + " ↗</a> · scope: " + esc(s.scope) + " · checked " + esc(s.checked) +
        ' <span class="ptEv ' + esc(s.evidence) + '">' + (s.evidence === "verified" ? "Page opened and wording checked" : "Source summary: open the page before approving") + "</span>" +
        "<div class=\"ptNote\">Condensed note (not a quotation): " + esc(s.note) + "</div>" + (s.excerpts || []).map(x => "<blockquote class=\"ptExc\">" + esc(x) + "</blockquote>").join("") + (s.facts ? "<div class=\"ptNote\">Read from the page by the tool: " + esc(Object.keys(s.facts).join(", ")) + "</div>" : "") + (s.scopeNote ? "<i>Applies because: " + esc(s.scopeNote) + "</i>" : "") + "</li>").join("") + "</ul></details>";
    }
    box.innerHTML = html + "</section>";
  };
  function injectUi() {
    const panel = document.querySelector(".controlPanel");
    if (panel && !$("#timingFilter")) { const sec = document.createElement("div"); sec.className = "controlSection"; sec.innerHTML = '<div class="controlHeading">TIMING · EDITORIAL MODE</div><div class="filterControls"><select id="timingFilter" aria-label="Timing research"><option value="">Timing: all plants</option><option value="attention">Needs attention</option><option value="catpending">Catalogue months not yet accepted for monthly marketing</option><option value="catdiff">Catalogue flowering differs from RHS</option><option value="plantingunknown">Planting unknown</option><option value="safetynone">Safety not assessed</option><option value="warnings">Has a safety warning</option><option value="summaryonly">Resting on a source summary</option><option value="none">Not researched</option><option value="partial">Partly researched</option><option value="unknown">Nothing reliable found</option><option value="conflict">Sources conflict</option><option value="ready">Ready for your review (nothing flagged)</option><option value="draft">Has draft sections</option><option value="approved">Has approved sections</option></select></div>';
      panel.insertBefore(sec, panel.querySelector(".exportSection") || null); $("#timingFilter").onchange = e => { S.filter = e.target.value; window.render(); }; }
    const dlg = $("#dlg"); if (dlg && !$("#timingBox")) { const box = document.createElement("div"); box.id = "timingBox"; const rule = dlg.querySelector(".rule"); rule.parentNode.insertBefore(box, rule); }
    document.addEventListener("click", e => { const t = e.target.closest("[data-tact]"); if (t && t.closest("#timingBox")) act(t); });
  }
  const refresh = () => { if (typeof window.render === "function") window.render(); const dlg = $("#dlg"); if (dlg && dlg.open) { const p = S.plants.find(x => x.id === dlg.dataset.plantId); if (p) PT.renderDetail(p); } };
  const changed = () => { S.dirty = true; persist(); refresh(); };
  async function act(t) {
    const a = t.dataset.tact, dlg = $("#dlg"), pid = dlg && dlg.dataset.plantId, rec = pid && S.doc.plants[pid];
    if (a === "edit-mode") { S.edit = !S.edit; return refresh(); }
    if (a === "download") return download();
    if (a === "discard") { S.dirty = false; persist(); await load({ plants: S.plants }); return refresh(); }
    if (!rec) return;
    if (a === "approve") { const n = t.dataset.sec, s = rec[n]; if (!s || blocked(rec, n).length || weak(rec, n).length || !known(rec, n)) { toast("Cannot approve this section"); return; }
      try { s.approvedHash = await sectionHash(rec, n); } catch (e) { toast(e.message); return; } s.status = "approved"; s.approvedOn = today(); delete s._invalid; toast("Approved " + SECTION_LABEL[n]); return changed(); }
    if (a === "accept-cat" || a === "withdraw-cat") { const s = rec.interest, x = s && s.items[+t.dataset.idx]; if (!x || !x.fromCatalogue) return;
      if (secStatus(s) === "approved") { toast("Return the interest section to draft first"); return; }
      if (a === "accept-cat") { const ms = defMonths(x); if (!ms.length) { toast("No months to accept"); return; } x.monthlyAcceptance = { accepted: true, on: today(), months: ms }; } else delete x.monthlyAcceptance;
      return changed(); }
    if (a === "draft") { const s = rec[t.dataset.sec]; s.status = "draft"; delete s.approvedHash; delete s.approvedOn; delete s._invalid; return changed(); }
    if (a === "decide") { const c = rec.research.conflicts.find(x => x.id === t.dataset.conf), ta = document.querySelector('textarea[data-conf="' + t.dataset.conf + '"]'); if (!c || !ta || !nfc(ta.value)) { toast("Write your decision first"); return; }
      c.decision = nfc(ta.value); if (!rec.research.conflicts.some(x => !nfc(x.decision))) rec.research.status = "researched"; await checkApprovals(); return changed(); }
  }
  function download() {
    const strip = o => JSON.parse(JSON.stringify(o, (k, v) => k === "_invalid" ? undefined : v)); const doc = strip(S.doc); doc.updated = today(); doc.baseSha256 = S.baseSha;
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1) + "\n"], { type: "application/json" })); a.download = "timing.json";
    document.body.appendChild(a); a.click(); a.remove(); toast("Downloaded timing.json: apply it with tools/timing_tool.py apply"); if (!S.baseSha) toast("Warning: no base checksum (page not secure), the apply tool will refuse this file");
  }
})();
