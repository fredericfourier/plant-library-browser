/* Plant timing for Marketing Studio (editorial view only, ?editorial=1). Static page: nothing is written to the repository from here.
   Data: data/timing.json (schema plant-timing/1), one individually researched record per plant, three sections approved separately: planting, interest, marketing.
   Edits are kept in this browser (localStorage) and saved with "Download timing.json"; tools/timing_tool.py apply writes them to the repository.
   The hash must match tools/timing_tool.py section_hash (canonical JSON, NFC strings, sorted keys). See docs/PLANT_TIMING.md. */
(function () {
  "use strict";
  const KEY = "plantTimingDraft", SECTIONS = ["planting", "interest", "marketing"];
  const SECTION_LABEL = { planting: "Planting windows", interest: "Seasonal interest", marketing: "Marketing opportunities" };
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
    return { body, sources: [...new Set(idsIn(body))].sort().filter(i => by[i]).map(i => Object.fromEntries(["id", "label", "url", "quote", "scope", "scopeNote"].map(k => [k, by[i][k] ?? ""]))) };
  }
  const sectionHash = (rec, name) => { const c = content(rec, name); if (name === "marketing") c.depends = { planting: content(rec, "planting"), interest: content(rec, "interest") }; return sha256(name + "\n" + canon(c)); };
  PT.sectionHash = sectionHash;
  const blocked = (rec, name) => ((rec.research || {}).conflicts || []).filter(c => !nfc(c.decision) && (c.affects || []).includes(name)).map(c => c.id);
  async function checkApprovals() {
    for (const rec of Object.values(S.doc.plants)) for (const n of SECTIONS) { const s = rec[n]; if (s && s.status === "approved") { try { s._invalid = (await sectionHash(rec, n)) !== s.approvedHash || blocked(rec, n).length > 0; } catch (e) { s._invalid = true; } } }
  }
  const secStatus = s => !s ? "none" : s._invalid ? "invalid" : s.status;

  async function load(catalogueJson) {
    S.plants = catalogueJson.plants || []; S.doc = { schema: "plant-timing/1", plants: {} };
    try { const r = await fetch("./data/timing.json", { cache: "no-store" }); if (r.ok) { const raw = await r.text(); S.doc = JSON.parse(raw); try { S.baseSha = await sha256(raw); } catch (e) { S.baseSha = null; } } } catch (e) { /* none */ }
    try { const d = JSON.parse(localStorage.getItem(KEY) || "null"); if (EDITORIAL && d && d.baseSha && d.baseSha === S.baseSha && d.doc) { S.doc = d.doc; S.dirty = true; } } catch (e) { /* ignore */ }
    await checkApprovals(); if (EDITORIAL) injectUi();
  }
  PT.load = load;
  const persist = () => { try { if (S.dirty && S.baseSha) localStorage.setItem(KEY, JSON.stringify({ baseSha: S.baseSha, doc: S.doc })); else localStorage.removeItem(KEY); } catch (e) { /* ignore */ } };
  const recOf = id => (S.doc && S.doc.plants[id]) || { research: { status: "not_researched" } };
  const known = (rec, n) => { const s = rec[n]; if (!s) return false; if (n === "planting") return Object.values(s.forms || {}).some(f => Object.values(f.months).some(v => v !== "unknown")); return !!((s.items || s.opportunities || []).length); };

  PT.match = p => { if (!EDITORIAL || !S.filter) return true; const r = recOf(p.id), rs = r.research.status; const f = S.filter;
    return f === "none" ? rs === "not_researched" : f === "conflict" ? rs === "conflict" : f === "partial" ? rs === "partial" : f === "unknown" ? rs === "unknown" : f === "draft" ? SECTIONS.some(n => r[n] && secStatus(r[n]) !== "approved") : f === "approved" ? SECTIONS.some(n => secStatus(r[n]) === "approved") : true; };
  PT.cardHtml = p => { if (!EDITORIAL) return ""; const r = recOf(p.id), rs = r.research.status, ap = SECTIONS.filter(n => secStatus(r[n]) === "approved").length, dr = SECTIONS.filter(n => r[n] && secStatus(r[n]) !== "approved").length;
    return '<div class="ptRow"><span class="ptPill ' + rs + '" title="' + esc(RES_LABEL[rs]) + '">Timing: ' + esc(RES_LABEL[rs]) + (ap || dr ? " · " + ap + " approved, " + dr + " draft" : "") + "</span></div>"; };
  PT.statsText = () => { if (!EDITORIAL || !S.doc) return ""; const v = Object.values(S.doc.plants), c = s => v.filter(r => r.research.status === s).length; return " · timing: " + (v.length - c("not_researched")) + " researched, " + c("conflict") + " conflicts" + (S.dirty ? " · unsaved timing edits" : ""); };

  /* ---- detail ---- */
  const srcLabel = (rec, id) => { const s = (rec.sources || []).find(x => x.id === id); return s ? '<a target="_blank" rel="noopener" href="' + esc(s.url) + '" title="' + esc(s.quote) + '">' + esc(id) + "</a>" : esc(id); };
  const basisHtml = (rec, b) => Object.entries(b || {}).map(([st, x]) => '<div class="ptBasis"><b>' + esc(STATE_LABEL[st]) + '</b> <span class="ptLvl ' + x.level + '">' + (x.level === "V" ? "Verified" : "Editorial") + "</span> " + (x.sources || []).map(i => srcLabel(rec, i)).join(", ") + (x.note ? " · " + esc(x.note) : "") + "</div>").join("");
  function sectionBody(rec, n) {
    const s = rec[n]; if (n === "planting") {
      const forms = Object.entries(s.forms || {}).map(([k, f]) => '<div class="ptForm"><h5>' + esc(((((S.doc || {}).registries || {}).forms) || {})[k] || k) + '</h5><div class="ptMonths">' + MONTHS.map((m, i) => '<span class="ptM ' + f.months[i + 1] + '" title="' + esc(STATE_LABEL[f.months[i + 1]]) + '">' + m + "</span>").join("") + "</div><p>" + esc(f.summary) + "</p>" + basisHtml(rec, f.basis) + "</div>").join("");
      const cond = (s.conditions || []).map(c => "<li>" + esc(c.text) + ' <span class="ptLvl ' + c.level + '">' + (c.level === "V" ? "Verified" : "Editorial") + "</span> " + (c.sources || []).map(i => srcLabel(rec, i)).join(", ") + (c.note ? " · " + esc(c.note) : "") + "</li>").join("");
      return forms + (cond ? '<h5>Conditions</h5><ul class="ptList">' + cond + "</ul>" : ""); }
    if (n === "interest") return '<ul class="ptList">' + (s.items || []).map(x => "<li><b>" + esc(((((S.doc || {}).registries || {}).interest) || {})[x.type] || x.type) + "</b>: " + esc(window.PlantCare ? PlantCare.monthText(x.months) : x.months.join(",")) + ' <span class="ptLvl ' + x.level + '">' + (x.level === "V" ? "Verified" : "Editorial") + "</span> " + (x.fromCatalogue ? "catalogue flowering months" : (x.sources || []).map(i => srcLabel(rec, i)).join(", ")) + (x.note ? " · " + esc(x.note) : "") + "</li>").join("") + "</ul>";
    return '<ul class="ptList">' + (s.opportunities || []).map(o => "<li><b>" + esc(INTENT[o.intent]) + "</b>: " + esc(window.PlantCare ? PlantCare.monthText(o.months) : o.months.join(",")) + " · " + esc(o.note) + "</li>").join("") + "</ul>";
  }
  function sectionHtml(rec, n) {
    const s = rec[n], st = secStatus(s), blk = blocked(rec, n);
    if (!s) return '<div class="ptSec"><div class="ptSecTop"><b>' + SECTION_LABEL[n] + '</b><span class="ptBadge none">Unknown: nothing recorded</span></div></div>';
    const acts = S.edit ? '<div class="ptActs">' + (st === "approved" ? '<button type="button" class="pcBtn" data-tact="draft" data-sec="' + n + '">Return to draft</button>' : blk.length ? '<button type="button" class="pcBtn" disabled>Approve (blocked by conflict ' + esc(blk.join(", ")) + ")</button>" : '<button type="button" class="pcBtn primary" data-tact="approve" data-sec="' + n + '">Approve this section</button>') + "</div>" : "";
    return '<div class="ptSec ' + st + '"><div class="ptSecTop"><b>' + SECTION_LABEL[n] + '</b><span class="ptBadge ' + st + '">' + (st === "approved" ? "Approved " + esc(s.approvedOn || "") : st === "invalid" ? "Approval void: edited or conflicted" : "Draft") + "</span></div>" + sectionBody(rec, n) + acts + "</div>";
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
      html += "<p>" + esc(r.summary) + "</p>" + ((r.missing || []).length ? '<div class="ptMissing"><b>Unknown or missing</b><ul>' + r.missing.map(m => "<li>" + esc(m) + "</li>").join("") + "</ul></div>" : "") + conflictHtml(rec);
      html += SECTIONS.map(n => sectionHtml(rec, n)).join("");
      html += '<details class="ptSources"><summary>Sources (' + (rec.sources || []).length + ")</summary><ul>" + (rec.sources || []).map(s => "<li><b>" + esc(s.id) + '</b> <a target="_blank" rel="noopener" href="' + esc(s.url) + '">' + esc(s.label) + " ↗</a> · scope: " + esc(s.scope) + " · checked " + esc(s.checked) + "<br><q>" + esc(s.quote) + "</q>" + (s.scopeNote ? "<br><i>Applies because: " + esc(s.scopeNote) + "</i>" : "") + "</li>").join("") + "</ul></details>";
    }
    box.innerHTML = html + "</section>";
  };
  function injectUi() {
    const panel = document.querySelector(".controlPanel");
    if (panel && !$("#timingFilter")) { const sec = document.createElement("div"); sec.className = "controlSection"; sec.innerHTML = '<div class="controlHeading">TIMING · EDITORIAL MODE</div><div class="filterControls"><select id="timingFilter" aria-label="Timing research"><option value="">Timing: all plants</option><option value="none">Not researched</option><option value="partial">Partly researched</option><option value="unknown">Nothing reliable found</option><option value="conflict">Sources conflict</option><option value="draft">Has draft sections</option><option value="approved">Has approved sections</option></select></div>';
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
    if (a === "approve") { const n = t.dataset.sec, s = rec[n]; if (!s || blocked(rec, n).length || !known(rec, n)) { toast("Cannot approve this section"); return; }
      try { s.approvedHash = await sectionHash(rec, n); } catch (e) { toast(e.message); return; } s.status = "approved"; s.approvedOn = today(); delete s._invalid; toast("Approved " + SECTION_LABEL[n]); return changed(); }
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
