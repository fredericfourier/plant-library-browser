/* Pricing section for the Plant Browser plant detail view (read-only, static page).
   Data: data/prices.json (schema plant-prices/1), the ONE source of prices: Border Designer pins an exact copy of this file. Nothing is calculated or stored here.
   Scenarios: Economical = young, smaller plants; Higher-budget = somewhat larger, more developed plants (data keys: budget, established). Prices are indicative, one plant, GBP. */
(function () {
  "use strict";
  const SCENARIOS = [["budget", "Economical planting", "Smaller, younger plants"], ["established", "Higher-budget planting", "Larger plants, a head start"]];
  const S = { doc: null, error: null };
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const gbp = n => "£" + Number(n).toFixed(2);
  const safeUrl = u => /^https:\/\//.test(String(u || "")) ? u : "";
  const PP = window.PlantPrices = { state: S };

  PP.load = async function () {
    try { const r = await fetch("data/prices.json", { cache: "no-store" }); if (!r.ok) throw new Error("HTTP " + r.status); const d = await r.json(); if (d.schema !== "plant-prices/1" || !d.plants) throw new Error("unexpected schema"); S.doc = d; S.error = null; }
    catch (e) { S.doc = null; S.error = String(e.message || e); }
  };
  const stock = e => e.inStock === true ? "In stock" : e.inStock === false ? "Out of stock when checked (advertised price)" : "Availability not recorded";
  function row(label, sub, e) {
    if (!e) return '<div class="ppRow ppNa"><div class="ppHead"><b>' + label + '</b><span class="ppSub">' + sub + '</span></div><div class="ppBody">Price unavailable.</div></div>';
    const url = safeUrl(e.source && e.source.url), name = esc((e.source || {}).label || "Supplier");
    return '<div class="ppRow"><div class="ppHead"><b>' + label + '</b><span class="ppSub">' + sub + '</span></div><div class="ppBody"><span class="ppPrice">' + gbp(e.priceGbp) + '</span> <span class="ppSize">' + esc(e.size) + "</span>" +
      '<div class="ppMeta">' + (url ? '<a target="_blank" rel="noopener" href="' + esc(url) + '">' + name + " ↗</a>" : name) + " · checked " + esc(e.checked) + ' · <span class="ppStock ' + (e.inStock === false ? "out" : e.inStock ? "in" : "unk") + '">' + esc(stock(e)) + "</span></div>" +
      (e.note ? '<div class="ppNote">' + esc(e.note) + "</div>" : "") + "</div></div>";
  }
  PP.renderDetail = function (p) {
    const box = $("#priceBox"); if (!box) return;
    if (!S.doc) { box.innerHTML = '<section class="ppSec"><h3>Pricing</h3><p class="ppEmpty">Pricing is unavailable.</p></section>'; return; }
    const e = S.doc.plants[p.id];
    let html = '<section class="ppSec"><h3>Pricing</h3>';
    if (!e || (!e.budget && !e.established)) html += '<p class="ppEmpty">Pricing is unavailable for this plant: no reliable UK retail price has been found.</p>';
    else html += SCENARIOS.map(([k, l, s]) => row(l, s, e[k])).join("");
    box.innerHTML = html + '<p class="ppFoot">Indicative UK retail price for one plant, excluding delivery. These are the prices Border Designer uses for its cost estimate.</p></section>';
  };
  document.addEventListener("DOMContentLoaded", () => { const dlg = $("#dlg"); if (dlg && !$("#priceBox")) { const box = document.createElement("div"); box.id = "priceBox"; const rule = dlg.querySelector(".rule"); rule.parentNode.insertBefore(box, rule); } });
})();
