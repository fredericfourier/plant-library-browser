/* Seasonality section for the Plant Browser (read-only, static page). Nothing is calculated, stored or approved here.
   Data: data/timing-approved.json (schema plant-timing/2), the approved snapshot exported by tools/export_timing.py from data/timing.json: the ONE source Border Designer's Marketing Studio pins.
   Only sections the owner approved are in that file, so a section that is not there is shown as "not approved" (draft or not recorded): never as unsuitable and never filled in. See docs/PLANT_TIMING.md. */
(function () {
  "use strict";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const STATES = { best: "Best", possible: "Possible", unsuitable: "Unsuitable", unknown: "Not known" };
  const INTENT = { plant_now: "Plant now", plan_ahead: "Plan ahead", enjoy: "Enjoy this month" };
  const LEVEL = { V: "Stated by a source", E: "Editorial interpretation", C: "From the catalogue", S: "Source summary (not directly checked)" };
  const S = { doc: null, error: null };
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeUrl = u => /^https:\/\//.test(String(u || "")) ? u : "";
  const PT = window.PlantTiming = { state: S };

  PT.load = async function () {
    try { const r = await fetch("data/timing-approved.json", { cache: "no-store" }); if (!r.ok) throw new Error("HTTP " + r.status); const d = await r.json(); if (d.schema !== "plant-timing/2" || !d.plants) throw new Error("unexpected timing file"); S.doc = d; S.error = null; }
    catch (e) { S.doc = null; S.error = String(e.message || e); }
  };
  PT.statsText = () => S.doc ? " · seasonality for " + Object.values(S.doc.plants).filter(r => r.planting || r.interest).length + " plants (approved sections only)" : "";
  PT.match = () => true;                                     // the Browser has no seasonality filter (reuses the card-filter hook only)

  const reg = (k, id) => ((S.doc.registries || {})[k] || {})[id] || id;
  /* [4,5] -> "Apr–May"; [11,12,1,2] -> "Nov–Feb"; [4,6] -> "Apr, Jun" (calendar order, winter wrap handled) */
  function span(ms, full) {
    const names = full ? FULL : MONTHS, a = [...new Set(ms)].sort((x, y) => x - y); if (!a.length) return "";
    let runs = [], cur = [a[0]]; for (const m of a.slice(1)) { if (m === cur[cur.length - 1] + 1) cur.push(m); else { runs.push(cur); cur = [m]; } } runs.push(cur);
    if (runs.length > 1 && runs[0][0] === 1 && runs[runs.length - 1].slice(-1)[0] === 12) runs[0] = runs.pop().concat(runs[0]);
    return runs.map(r => r.length === 1 ? names[r[0] - 1] : names[r[0] - 1] + "–" + names[r[r.length - 1] - 1]).join(", ");
  }
  const monthsIn = (form, st) => Object.keys(form.months || {}).filter(m => form.months[m] === st).map(Number);
  const sec = (rec, k) => (rec && rec[k] && rec[k].status === "approved") ? rec[k] : null;
  const recOf = p => S.doc && S.doc.plants[p.id];
  const src = (rec, ids) => (ids || []).map(i => (rec.sources || []).find(s => s.id === i)).filter(Boolean).map(s => { const u = safeUrl(s.url), l = esc(s.label || s.id); return u ? '<a target="_blank" rel="noopener" href="' + esc(u) + '">' + l + " ↗</a>" : l; }).join("; ");
  const level = l => '<span class="ptLv ptLv' + esc(l) + '">' + esc(LEVEL[l] || l || "") + "</span>";
  const badge = ok => '<span class="ptBadge' + (ok ? " ok" : "") + '">' + (ok ? "Approved" : "Not approved") + "</span>";

  function planting(rec) {
    const s = sec(rec, "planting");
    if (!s) return '<p class="ptEmpty">No approved planting information for this plant yet (it is a draft, was not recorded, or the sources do not state it). This does <b>not</b> mean the plant cannot be planted.</p>';
    let h = "";
    for (const [fk, f] of Object.entries(s.forms || {})) {
      const best = monthsIn(f, "best"), pos = monthsIn(f, "possible"), uns = monthsIn(f, "unsuitable"), unk = monthsIn(f, "unknown");
      h += '<div class="ptForm"><b>' + esc(reg("forms", fk)) + "</b>";
      h += '<div class="ptStrip" role="img" aria-label="' + esc("Planting months: best " + (span(best, true) || "none") + "; possible " + (span(pos, true) || "none")) + '">' + MONTHS.map((n, i) => '<span class="ptM pt-' + esc(f.months[i + 1] || "unknown") + '"><i>' + n + "</i></span>").join("") + "</div>";
      h += '<ul class="ptKey">' + [["best", best], ["possible", pos], ["unsuitable", uns], ["unknown", unk]].filter(x => x[1].length).map(([st, ms]) => '<li><span class="ptDot pt-' + st + '"></span><b>' + STATES[st] + ":</b> " + esc(span(ms)) +
        (st === "unknown" ? ' <span class="ptSub">(not stated by the sources, not the same as unsuitable)</span>' : "") + "</li>").join("") + "</ul>";
      if (f.summary) h += '<p class="ptNote">' + esc(f.summary) + "</p>";
      const bs = Object.entries(f.basis || {}); if (bs.length) h += '<details class="ptSub2"><summary>Evidence for these months</summary>';
      for (const [st, b] of bs) h += '<p class="ptBasis"><b>' + STATES[st] + "</b> " + level(b.level) + (b.note ? " · " + esc(b.note) : "") + (src(rec, b.sources) ? ' <span class="ptSrc">' + src(rec, b.sources) + "</span>" : "") + "</p>";
      if (bs.length) h += "</details>";
      h += "</div>";
    }
    if ((s.conditions || []).length) h += '<h5>Conditions to check</h5><ul class="ptList">' + s.conditions.map(c => "<li><b>" + esc(reg("conditions", c.key)) + ":</b> " + esc(c.text) + " " + level(c.level) + (src(rec, c.sources) ? ' <span class="ptSrc">' + src(rec, c.sources) + "</span>" : "") + "</li>").join("") + "</ul>";
    return h;
  }
  function interest(rec) {
    const s = sec(rec, "interest");
    if (!s) return '<p class="ptEmpty">No approved seasonal-interest information for this plant yet.</p>';
    return '<ul class="ptList">' + (s.items || []).map(it => {
      const acc = it.monthlyAcceptance && it.monthlyAcceptance.accepted === true;
      const how = { catalogue_months: acc ? "Catalogue months; accepted for monthly use" + (it.monthlyAcceptance.months ? " (" + span(it.monthlyAcceptance.months) + ")" : "") : "Catalogue months; not accepted for monthly use", source_months: "Months stated by a source",
        season_mapped: "A season from the source, converted to months by convention (broad, not exact)", year_round: "All year", unspecified: "Mentioned by the source with no months" }[it.precision] || it.precision;
      const when = it.precision === "year_round" ? "All year" : (it.months || []).length ? span(it.months) : "No months given";
      return "<li><b>" + esc(reg("interest", it.type)) + ":</b> " + esc(when) + ' <span class="ptSub">' + esc(how) + "</span> " + level(it.level) + (it.sourceWording ? ' <span class="ptSub">“' + esc(it.sourceWording) + "”</span>" : "") +
        (it.note ? '<span class="ptNote">' + esc(it.note) + "</span>" : "") + (src(rec, it.sources) ? ' <span class="ptSrc">' + src(rec, it.sources) + "</span>" : "") + "</li>";
    }).join("") + "</ul>";
  }
  function marketing(rec) {
    const s = sec(rec, "marketing");
    if (!s) return '<p class="ptEmpty">No approved Marketing Studio opportunities for this plant.</p>';
    const ops = s.opportunities || [];
    return '<ul class="ptList">' + ["plant_now", "plan_ahead", "enjoy"].map(k => { const o = ops.find(x => x.intent === k);
      return "<li><b>" + INTENT[k] + ":</b> " + (o && (o.months || []).length ? esc(span(o.months)) : '<span class="ptSub">no approved months</span>') + (o && o.note ? '<span class="ptNote">' + esc(o.note) + "</span>" : "") + "</li>"; }).join("") + "</ul>" +
      '<p class="ptNote">Planting suitability and seasonal interest are separate: Enjoy this month does not depend on a planting window, and a flowering month never creates a planting recommendation.</p>';
  }
  function safety(rec) {
    const s = sec(rec, "safety");
    if (!s) return '<p class="ptEmpty">No approved safety review for this plant.</p>';
    return '<ul class="ptList">' + (s.items || []).map(it => "<li><b>" + esc(reg("safety", it.kind)) + ".</b> " + esc(it.text || "") + " " + level(it.level) + (it.note ? '<span class="ptNote">' + esc(it.note) + "</span>" : "") + (src(rec, it.sources) ? ' <span class="ptSrc">' + src(rec, it.sources) + "</span>" : "") + "</li>").join("") + "</ul>";
  }
  function evidence(rec) {
    const a = rec.sources || [];
    if (!a.length) return '<p class="ptEmpty">No sources are included in the approved data.</p>';
    return '<ul class="ptList">' + a.map(s => { const u = safeUrl(s.url); return "<li>" + (u ? '<a target="_blank" rel="noopener" href="' + esc(u) + '">' + esc(s.label || s.id) + " ↗</a>" : esc(s.label || s.id)) + ' <span class="ptSub">' + esc(s.id) + " · " + (s.evidence === "verified" ? "page read in full" : "not directly checked") + (s.scope && s.scope !== "plant" ? " · " + esc(s.scope) + "-level source" : "") + "</span></li>"; }).join("") + "</ul>";
  }
  function headline(rec) {
    if (!rec) return "no timing record";
    const pl = sec(rec, "planting"), it = sec(rec, "interest"), parts = [];
    if (pl) { const b = [...new Set(Object.values(pl.forms || {}).flatMap(f => monthsIn(f, "best")))]; parts.push(b.length ? "Best planting " + span(b) : "No best planting month"); } else parts.push("Planting not approved");
    if (it) { const f = (it.items || []).find(i => i.type === "flowering" && (i.months || []).length && i.precision !== "year_round"); if (f) parts.push("Flowers " + span(f.months)); }
    return parts.join(" · ");
  }

  PT.cardHtml = function (p) {
    if (!S.doc) return "";
    const rec = recOf(p);
    return '<div class="ptRow" title="Seasonality from the approved plant-timing data. Open the plant for details."><b>Seasonality</b> <span>' + esc(headline(rec)) + "</span></div>";
  };
  PT.renderDetail = function (p) {
    const box = $("#timingBox"); if (!box) return;
    if (!S.doc) { box.innerHTML = '<section class="ptSecBox"><h3>Seasonality</h3><p class="ptEmpty">Seasonality is unavailable.</p></section>'; return; }
    const rec = recOf(p);
    if (!rec) { box.innerHTML = '<section class="ptSecBox"><h3>Seasonality</h3><p class="ptEmpty">This plant has no timing record.</p></section>'; return; }
    const st = k => (rec[k] && rec[k].status === "approved") ? "Approved" + (rec[k].approvedOn ? " " + esc(rec[k].approvedOn) : "") : "Not approved (draft or not recorded)";
    const group = (title, ok, body, open) => '<details class="ptGrp"' + (open ? " open" : "") + "><summary><h4>" + title + " " + badge(ok) + "</h4></summary>" + body + "</details>";
    box.innerHTML = '<section class="ptSecBox"><details class="ptDet"><summary><h3>Seasonality</h3><span class="ptHead">' + esc(headline(rec)) + "</span></summary>" +
      '<div class="ptStatus"><span>Planting: ' + st("planting") + "</span><span>Interest: " + st("interest") + "</span><span>Marketing: " + st("marketing") + "</span><span>Safety: " + st("safety") + "</span></div>" +
      group("Planting windows", !!sec(rec, "planting"), planting(rec), true) + group("Seasonal interest", !!sec(rec, "interest"), interest(rec), true) + group("Marketing Studio opportunities", !!sec(rec, "marketing"), marketing(rec)) +
      group("Safety", !!sec(rec, "safety"), safety(rec)) + group("Sources", true, evidence(rec)).replace('<span class="ptBadge ok">Approved</span>', "") +
      '<p class="ptFoot">UK national guidance. “Stated by a source” means a cited page says it; “Editorial interpretation” is our reading of source wording, approved by the owner. Read-only view of data/timing-approved.json.</p></details></section>';
  };
  document.addEventListener("DOMContentLoaded", () => { const dlg = $("#dlg"); if (dlg && !$("#timingBox")) { const box = document.createElement("div"); box.id = "timingBox"; const rule = dlg.querySelector(".rule"); rule.parentNode.insertBefore(box, rule); } });
})();
