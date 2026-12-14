/* Plant care and engine availability for the Plant Browser (static page: nothing is written to the repository from here).
   Data:  data/care.json                 care items per permanent plant id + a `general` list   (schema plant-care/2)
          data/engine/preview.json, live.json   engine eligibility snapshots (schema engine-eligibility/1); missing, stale or inconsistent -> Unknown
   Edits are kept in this browser (localStorage) and saved with "Download care.json"; tools/care_tool.py apply writes them to the repository.
   Hash and validation rules must match tools/care_tool.py (content_hash, validate) and tools/engine_snapshot.py (validate, assess). See docs/PLANT_CARE.md. */
(function () {
  "use strict";
  const MAX_AGE_DAYS = 30;                       // keep in step with tools/engine_snapshot.py
  const DRAFT_KEY = "plantCareDraft";
  const ENVS = [["preview", "Preview"], ["live", "Live"]];
  const TASKS = { plant: ["Planting", 0], water: ["Watering", 0], soil_prep: ["Soil preparation", 0], stake: ["Staking or support", 0], precaution: ["Precaution", 0],
    cut_back: ["Cutting back", 1], deadhead: ["Deadheading", 1], prune: ["Pruning", 1], divide: ["Dividing", 1], feed: ["Feeding", 1], mulch: ["Mulching", 1],
    winter_protection: ["Winter protection", 1], spread_control: ["Managing spread or self-seeding", 1], other: ["Other", 1] };
  const GROUPS = ["Planting and establishment", "Care and maintenance"];
  const SEASONS = ["spring", "summer", "autumn", "winter"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const FLAGS = { SEASON_NOT_IN_SOURCE_QUOTE: "Season not in the source quote", SECONDARY_SOURCE: "Secondary source", STAKING_CONFLICT_CATALOGUE_FALSE: "Conflicts with the catalogue staking flag",
    CATALOGUE_STAKING_PROVISIONAL: "Catalogue staking value is provisional", LOW_VALUE_OR_NEGATIVE_STATEMENT: "Low value or negative statement", SAFETY_NOTE: "Safety note: check wording",
    SEVERAL_TIMED_ACTIONS_IN_ONE_ITEM: "Several timed actions: consider splitting", TASK_CHECK: "Task type guessed: check", DUPLICATE_TEXT: "Repeats another item for this plant" };
  const FLAG_HELP = { SEASON_NOT_IN_SOURCE_QUOTE: "The season was inferred; the cited source text does not state it. Check it or leave the months empty.", SECONDARY_SOURCE: "Rests partly on a non-RHS source. Replace with a primary source or drop it.",
    STAKING_CONFLICT_CATALOGUE_FALSE: "This item says the plant may need support but the catalogue says it does not (requiresStaking is false). Resolve before approval.", CATALOGUE_STAKING_PROVISIONAL: "The catalogue staking value is itself provisional, so it cannot settle the question.",
    LOW_VALUE_OR_NEGATIVE_STATEMENT: "States that nothing is needed; consider deleting it.", SAFETY_NOTE: "Safety wording (toxic or irritant): verify before approving.", SEVERAL_TIMED_ACTIONS_IN_ONE_ITEM: "Mixes several tasks or times in one item; consider splitting.",
    TASK_CHECK: "The task type was guessed from the wording; check it.", DUPLICATE_TEXT: "Exact repeat of another item for this plant." };
  const BLOCKING = ["STAKING_CONFLICT_CATALOGUE_FALSE"];   // approval is refused while one of these flags is present (tools/care_tool.py BLOCKING_FLAGS)
  const blockedBy = it => (it.flags || []).filter(f => BLOCKING.includes(f));
  const EXPLAIN = "Eligible plants may be considered by the engine; they are not guaranteed to appear in a design.";
  const S = { care: null, baseSha: null, edit: false, dirty: false, editing: null, plants: [], catalogueSha: null, snaps: {}, filters: { care: "", engine: "" }, view: "attention", confirm: null };
  /* PUBLIC vs EDITORIAL. Everyone sees the public view: approved care only, no draft text, sources or flags, no editing, no counts of drafts.
     The editorial view (all drafts, flags, edit, approve, Care review, download) opens only with ?editorial=1 in the address. This hides working material from
     visitors; it is NOT access control: data/care.json is a public file in this repository (see docs/PLANT_CARE.md). */
  const EDITORIAL = (() => { try { return new URLSearchParams(location.search).get("editorial") === "1"; } catch (e) { return false; } })();
  const PC = window.PlantCare = { state: S, now: () => new Date(), editorial: EDITORIAL };

  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = m => { if (typeof window.toast === "function") window.toast(m); };
  const nfc = s => String(s || "").normalize("NFC").trim();
  const clone = o => JSON.parse(JSON.stringify(o));
  const plantOf = id => S.plants.find(p => p.id === id);
  const itemsOf = id => (S.care && S.care.plants[id]) || [];
  const shownItems = id => EDITORIAL ? itemsOf(id) : itemsOf(id).filter(i => i.status === "approved" && !i._invalid);   // public: valid approved items only
  const allItems = () => S.care ? [...S.care.general.map(i => [null, i]), ...Object.entries(S.care.plants).flatMap(([pid, a]) => a.map(i => [pid, i]))] : [];

  /* ---- hashing (identical to tools/care_tool.py content_hash) ---- */
  async function sha256(str) {
    if (!(window.crypto && crypto.subtle)) throw new Error("Hashing needs a secure page (https or localhost).");
    const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
    return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
  }
  const hashInput = it => [it.task || "", [...(it.months || [])].sort((a, b) => a - b).join(","), it.season || "", nfc(it.text), nfc((it.source || {}).label), nfc((it.source || {}).url)].join("\n");
  const contentHash = it => sha256(hashInput(it));
  PC.contentHash = contentHash;
  const status = it => it._invalid ? "invalid" : it.status;
  const hasBlocking = it => blockedBy(it).length > 0;
  const needsAttention = it => it.status === "draft" ? !!(it.flags && it.flags.length) : !!it._invalid;

  /* ---- loading ---- */
  async function loadCare() {
    S.care = { schema: "plant-care/2", general: [], plants: {} }; S.baseSha = null;
    try {
      const r = await fetch("./data/care.json", { cache: "no-store" });
      if (r.ok) {
        const raw = await r.text(); S.care = JSON.parse(raw);
        try { S.baseSha = await sha256(raw); } catch (e) { S.baseSha = null; }
      }
    } catch (e) { /* no care file: every plant shows "no care information" */ }
    try {
      const d = JSON.parse(localStorage.getItem(DRAFT_KEY) || "null");
      if (EDITORIAL && d && d.baseSha && d.baseSha === S.baseSha && d.doc) { S.care = d.doc; S.dirty = true; }
    } catch (e) { /* storage unavailable: edits live only until the page is closed */ }
    for (const [, it] of allItems()) {            // an approval only counts while its hash matches the content
      if (it.status === "approved") { try { it._invalid = (await contentHash(it)) !== it.approvedHash || hasBlocking(it); } catch (e) { it._invalid = true; } }
    }
  }
  function persist() {
    try { if (S.dirty && S.baseSha) localStorage.setItem(DRAFT_KEY, JSON.stringify({ baseSha: S.baseSha, doc: S.care })); else localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
  }

  /* ---- engine snapshots (mirror of tools/engine_snapshot.py validate + assess) ---- */
  const isHex = (v, n) => typeof v === "string" && new RegExp("^[0-9a-f]{" + n + "}$").test(v);
  function snapshotProblem(doc, env) {
    if (!doc || typeof doc !== "object") return "not a JSON object";
    if (doc.schema !== "engine-eligibility/1") return "unknown schema";
    if (doc.environment !== env) return "snapshot is for the " + doc.environment + " environment";
    const t = Date.parse(doc.retrievedAt); if (isNaN(t)) return "retrievedAt is not a date";
    if (!/^[0-9a-f]{7,40}$/.test(String((doc.build || {}).commit || ""))) return "build commit missing";
    if (!doc.engine || !doc.engine.line) return "engine details missing";
    if (!("policy" in doc)) return "policy missing";
    if (!isHex((doc.catalogue || {}).sharedDataSha256, 64)) return "catalogue hash missing";
    if (!doc.plants || typeof doc.plants !== "object" || !Object.keys(doc.plants).length) return "no plants listed";
    for (const [id, r] of Object.entries(doc.plants)) {
      if (!r || !["yes", "conditional", "no"].includes(r.eligible)) return "bad eligibility for " + id;
      if (r.eligible === "conditional" && !(r.conditions && r.conditions.eligible > 0 && r.conditions.eligible < r.conditions.total)) return "conditional without conditions for " + id;
    }
    return "";
  }
  async function loadSnapshots() {
    for (const [env, label] of ENVS) {
      let sn = { env, label, ok: false, why: "No " + label + " snapshot has been loaded yet." };
      try {
        const r = await fetch("./data/engine/" + env + ".json", { cache: "no-store" });
        if (r.ok) {
          const doc = await r.json(), bad = snapshotProblem(doc, env);
          if (bad) sn.why = "The " + label + " snapshot is not valid (" + bad + ").";
          else if (doc.catalogue.sharedDataSha256 !== S.catalogueSha) sn.why = "The " + label + " snapshot was taken against a different catalogue version.";
          else if ((PC.now() - Date.parse(doc.retrievedAt)) / 864e5 > MAX_AGE_DAYS) sn.why = "The " + label + " snapshot is more than " + MAX_AGE_DAYS + " days old.";
          else sn = { env, label, ok: true, doc };
        }
      } catch (e) { sn.why = "The " + label + " snapshot could not be read (not valid JSON)."; }
      S.snaps[env] = sn;
    }
    /* Live has no per-plant report of its own (the report is test-login-only and Live is public). When a valid record says Live runs the same build as Preview, and the Preview snapshot is valid, Live shows Preview's result, labelled as such. */
    const lv = S.snaps.live, pv = S.snaps.preview;
    if (lv && !lv.ok && pv && pv.ok) {
      try {
        const r = await fetch("./data/engine/live-same-build.json", { cache: "no-store" });
        if (r.ok) {
          const d = await r.json(), tree = x => x && /^[0-9a-f]{40}$/.test(x.tree || "") && /^[0-9a-f]{40}$/.test(x.commit || "");
          if (d && d.schema === "engine-same-build/1" && d.environment === "live" && d.sameAs === "preview" && tree(d.live) && tree(d.preview) && d.live.tree === d.preview.tree && !isNaN(Date.parse(d.verifiedOn)))
            S.snaps.live = { env: "live", label: "Live", ok: true, doc: pv.doc, via: d };
        }
      } catch (e) { /* stays Unknown */ }
    }
  }
  function engineFor(p, env) {
    const sn = S.snaps[env];
    if (!sn || !sn.ok) return { st: "unknown", why: sn ? sn.why : "Not loaded." };
    const r = sn.doc.plants[p.id];
    if (!r) return { st: "unknown", why: "This plant is not listed in the " + sn.label + " snapshot." };
    return { st: r.eligible === "yes" ? "eligible" : r.eligible === "conditional" ? "conditional" : "no", r };
  }
  const ENG_TEXT = { eligible: "Eligible", conditional: "Eligible in some conditions", no: "Not eligible", unknown: "Unknown" };
  const DOT = { eligible: "yes", conditional: "part", no: "no", unknown: "unk" };
  const cond = x => x.light.replace("_", " ") + " + " + x.moisture + " soil";

  /* ---- filters ---- */
  function careMatch(p, f) {
    const a = itemsOf(p.id);
    return f === "nocare" ? !a.length : f === "draft" ? a.some(i => status(i) !== "approved") : f === "approved" ? a.some(i => status(i) === "approved") : f === "attention" ? a.some(needsAttention) : true;
  }
  function engineMatch(p, f) {
    const e = ENVS.map(([env]) => engineFor(p, env).st), avail = s => s === "eligible" || s === "conditional";
    return f === "preview" ? avail(e[0]) : f === "live" ? avail(e[1]) : f === "none" ? e.every(s => s === "no") : f === "unknown" ? e.includes("unknown") : true;
  }
  PC.match = p => careMatch(p, S.filters.care) && engineMatch(p, S.filters.engine);

  /* ---- card ---- */
  PC.cardHtml = function (p) {
    const a = EDITORIAL ? itemsOf(p.id) : [], dr = a.filter(i => status(i) !== "approved").length;
    const care = a.length ? '<span class="pcCare' + (dr ? " hasDraft" : "") + '" title="' + a.length + " care item(s), " + (a.length - dr) + " approved, " + dr + ' draft">Care ' + a.length + (dr ? " · " + dr + " draft" : "") + "</span>" : "";
    const eng = ENVS.map(([env, label]) => { const e = engineFor(p, env), sn = S.snaps[env], tip = label + " engine: " + ENG_TEXT[e.st] + (e.st === "unknown" ? ". " + e.why : e.st === "conditional" ? " (" + e.r.conditions.eligible + " of " + e.r.conditions.total + " conditions)" : "") + (sn && sn.via ? ". Same build as Preview (checked " + sn.via.verifiedOn + ")" : sn && sn.ok ? ". Snapshot " + sn.doc.retrievedAt.slice(0, 10) + ", commit " + sn.doc.build.commit.slice(0, 7) : "") + ". Eligible plants may be considered by the engine; they are not guaranteed to appear in a design.";
      return '<span class="pcEg" role="img" aria-label="' + esc(label + " engine: " + ENG_TEXT[e.st]) + '" title="' + esc(tip) + '"><i class="pcDot ' + DOT[e.st] + '"></i><b>' + label + "</b></span>"; }).join("");
    return '<div class="pcRow">' + care + '<span class="pcEng">' + eng + "</span></div>";
  };
  PC.statsText = function () {
    if (!EDITORIAL) return "";
    const withCare = Object.values(S.care.plants).filter(a => a.length).length, its = allItems(), ap = its.filter(([, i]) => status(i) === "approved").length;
    return " · care for " + withCare + " plants (" + ap + " approved, " + (its.length - ap) + " draft items)" + (S.dirty ? " · unsaved care edits" : "");
  };

  /* ---- timing text ---- */
  function monthRuns(ms) {
    const set = new Set(ms); if (set.size === 12) return "All year";
    const runs = [...set].filter(m => !set.has(m === 1 ? 12 : m - 1)).map(s0 => { let e = s0; while (set.has(e === 12 ? 1 : e + 1)) e = e === 12 ? 1 : e + 1; return [s0, e]; }).sort((x, y) => x[0] - y[0]);
    return runs.map(([x, e]) => x === e ? MONTHS[x - 1] : MONTHS[x - 1] + "–" + MONTHS[e - 1]).join(", ");
  }
  PC.monthText = monthRuns;
  const timing = it => (it.months && it.months.length) ? monthRuns(it.months) : it.season ? it.season[0].toUpperCase() + it.season.slice(1) + " (months not set)" : "Not season-specific";

  /* ---- detail view ---- */
  function publicItemHtml(it) {
    const src = it.source || {}, link = src.url ? '<a target="_blank" rel="noopener" href="' + esc(src.url) + '">' + esc(src.label) + " ↗</a>" : esc(src.label);
    return '<li class="pcItem approved"><div class="pcItemTop"><b>' + esc((TASKS[it.task] || [it.task])[0]) + '</b><span class="pcWhen">' + esc(timing(it)) + "</span></div><p>" + esc(it.text) + '</p><div class="pcSrc">Source: ' + link + "</div></li>";
  }
  /* Timing classification (editorial view only; it is set by tools/care_tool.py classify, never in the browser, and it is not shown to the public). */
  const TIMING_LABEL = { seasonal: "Seasonal", condition: "Condition-based", ongoing: "Ongoing", general: "General / no timing" };
  const WEATHER_LABEL = { none: "no weather check", wording_conditional: "wording already conditional", check_suggested: "weather check suggested", check_required: "weather check required" };
  function timingLine(it, st) {
    if (!EDITORIAL) return "";
    if (it.timing && it.timingApproval && st === "approved") return '<div class="pcSrc pcTiming">Timing: <b>' + esc(TIMING_LABEL[it.timing] || it.timing) + "</b> · " + esc(WEATHER_LABEL[it.weather] || it.weather) + " · classification approved " + esc(it.timingApproval.on || "") + "</div>";
    if (st === "approved") return '<div class="pcNote warn pcTiming">No approved timing classification: held by the Control Centre until <code>care_tool.py classify</code> is run.</div>';
    return it.timing ? '<div class="pcSrc pcTiming">Proposed timing: ' + esc(TIMING_LABEL[it.timing] || it.timing) + " (not approved)</div>" : "";
  }
  function itemHtml(it, pid) {
    if (!EDITORIAL) return publicItemHtml(it);
    if (S.editing === it.id) return formHtml(it, pid);
    const st = status(it), src = it.source || {};
    const link = src.url ? '<a target="_blank" rel="noopener" href="' + esc(src.url) + '"' + (src.note ? ' title="' + esc(src.note) + '"' : "") + ">" + esc(src.label) + " ↗</a>" : esc(src.label) + " (no link)";
    const flags = it.status === "draft" && it.flags ? '<div class="pcFlags">' + it.flags.map(f => '<span class="pcFlag' + (BLOCKING.includes(f) ? " blocking" : "") + '" title="' + esc(FLAG_HELP[f] || f) + '">' + esc(FLAGS[f] || f) + "</span>").join("") + "</div>" : "";
    const acts = S.edit ? '<div class="pcActs"><button type="button" class="pcBtn" data-act="edit" data-id="' + esc(it.id) + '">Edit</button>' +
      (it.status === "approved" && !it._invalid ? '<button type="button" class="pcBtn" data-act="draft" data-id="' + esc(it.id) + '">Return to draft</button>' : hasBlocking(it) ? '<button type="button" class="pcBtn" disabled title="Resolve the catalogue conflict first (Edit)">Approve</button>' : '<button type="button" class="pcBtn primary" data-act="approve" data-id="' + esc(it.id) + '">Approve</button>') +
      (it.status === "draft" || it._invalid ? '<button type="button" class="pcBtn" data-act="delete" data-id="' + esc(it.id) + '">' + (S.confirm === it.id ? "Confirm delete" : "Delete") + "</button>" : "") + "</div>" + (hasBlocking(it) ? '<div class="pcNote warn">Cannot be approved yet: it conflicts with the catalogue. Edit it so the wording agrees with the catalogue (or after the catalogue is corrected) and tick "conflict resolved".</div>' : "") : "";
    return '<li class="pcItem ' + st + '" data-item="' + esc(it.id) + '"><div class="pcItemTop"><b>' + esc((TASKS[it.task] || [it.task])[0]) + '</b><span class="pcWhen">' + esc(timing(it)) + '</span><span class="pcBadge ' + st + '">' +
      (st === "approved" ? "Approved " + esc(it.approvedOn || "") : st === "invalid" ? "Approval void: edited" : "Draft") + "</span></div><p>" + esc(it.text) + '</p><div class="pcSrc">Source: ' + link + "</div>" + timingLine(it, st) + flags + acts + "</li>";
  }
  function formHtml(it, pid) {
    const src = it.source || {};
    return '<li class="pcItem editing"><form id="careForm" data-id="' + esc(it.id) + '" data-pid="' + esc(pid || "") + '" onsubmit="return false">' +
      '<div class="pcGrid"><label>Task<select name="task">' + Object.entries(TASKS).map(([k, v]) => '<option value="' + k + '"' + (it.task === k ? " selected" : "") + ">" + v[0] + "</option>").join("") + "</select></label>" +
      '<label>Season hint (only while no months are chosen)<select name="season"' + ((it.months || []).length ? " disabled" : "") + '><option value="">None</option>' + SEASONS.map(s => '<option value="' + s + '"' + (!(it.months || []).length && it.season === s ? " selected" : "") + ">" + s + "</option>").join("") + "</select></label></div>" +
      '<fieldset class="pcMonths"><legend>Months (choose these to be precise; empty = not season-specific)</legend>' + MONTHS.map((m, i) => '<label><input type="checkbox" name="m" value="' + (i + 1) + '"' + ((it.months || []).includes(i + 1) ? " checked" : "") + ">" + m + "</label>").join("") + "</fieldset>" +
      '<label>Practical guidance<textarea name="text" rows="3">' + esc(it.text) + "</textarea></label>" +
      '<div class="pcGrid"><label>Source name<input name="label" value="' + esc(src.label) + '" placeholder="e.g. RHS plant profile"></label><label>Source link<input name="url" value="' + esc(src.url) + '" placeholder="https://…"></label></div>' +
      (hasBlocking(it) ? '<label class="pcResolve"><input type="checkbox" name="resolved"> Conflict resolved: the wording now agrees with the catalogue staking value, or the catalogue is being corrected</label>' : "") +
      '<div class="pcNote" id="careErr" role="alert"></div><div class="pcActs"><button type="button" class="pcBtn primary" data-act="save" data-id="' + esc(it.id) + '">Save</button><button type="button" class="pcBtn" data-act="cancel">Cancel</button></div>' +
      (it.status === "approved" ? '<div class="pcNote">Saving a change to an approved item returns it to draft.</div>' : "") + "</form></li>";
  }
  function engineBlock(p) {
    const rows = ENVS.map(([env, label]) => {
      const e = engineFor(p, env); let txt;
      if (e.st === "unknown") txt = "Unknown. " + e.why;
      else if (e.st === "eligible") txt = "Eligible for the " + label + " engine.";
      else if (e.st === "no") txt = "Not eligible for the " + label + " engine.";
      else txt = "Eligible for the " + label + " engine in " + e.r.conditions.eligible + " of " + e.r.conditions.total + " conditions." + ((e.r.exclusions || []).length ? " Not eligible: " + e.r.exclusions.map(cond).join("; ") + "." : "");
      const sn = S.snaps[env], meta = sn && sn.via ? '<span class="pcMeta">Same build as Preview (Live ' + esc(sn.via.live.commit.slice(0, 7)) + ", Preview " + esc(sn.via.preview.commit.slice(0, 7)) + ", identical code tree, checked " + esc(sn.via.verifiedOn) + "). Live has no separate per-plant report; this is Preview's result.</span>" : sn && sn.ok ? '<span class="pcMeta">Snapshot ' + esc(sn.doc.retrievedAt.slice(0, 10)) + ", commit " + esc(sn.doc.build.commit.slice(0, 7)) + ", gate " + esc(sn.doc.engine.plantGate || sn.doc.engine.line) + (sn.doc.policy ? ", policy " + esc(sn.doc.policy.version) : "") + "</span>" : "";
      return '<div class="pcEngRow"><i class="pcDot ' + DOT[e.st] + '"></i><div><b>' + label + " engine:</b> " + esc(txt) + meta + "</div></div>";
    }).join("");
    return '<section class="pcSec"><h3>Composition engine</h3>' + rows + '<div class="pcMeta">' + EXPLAIN + "</div></section>";
  }
  function toolbar() {
    return '<div class="pcTools"><label class="pcToggle"><input type="checkbox" data-act="edit-mode"' + (S.edit ? " checked" : "") + '> Edit mode</label>' +
      (S.dirty ? '<button type="button" class="pcBtn primary" data-act="download">Download care.json</button><button type="button" class="pcBtn" data-act="discard">Discard edits</button>' : "") + "</div>";
  }
  PC.renderDetail = function (p) {
    const box = $("#careBox"); if (!box) return;
    const a = shownItems(p.id), groups = GROUPS.map((g, gi) => [g, a.filter(i => (TASKS[i.task] || [0, 1])[1] === gi)]);
    let html = engineBlock(p) + '<section class="pcSec"><div class="pcHead"><h3>Planting and care</h3>' + (EDITORIAL ? toolbar() : "") + "</div>";
    if (!a.length && S.editing !== "new") html += EDITORIAL ? '<p class="pcEmpty">No care information recorded for this plant yet.</p>' : '<p class="pcEmpty">Care guidance is being reviewed.</p>';
    for (const [g, list] of groups) if (list.length) html += "<h4>" + g + '</h4><ul class="pcList">' + list.map(i => itemHtml(i, p.id)).join("") + "</ul>";
    if (S.editing === "new") html += '<ul class="pcList">' + formHtml({ id: "new", task: "plant", months: [], text: "", source: { label: "", url: "" }, status: "draft" }, p.id) + "</ul>";
    if (EDITORIAL && S.edit && S.editing !== "new") html += '<button type="button" class="pcBtn" data-act="add" data-pid="' + esc(p.id) + '">+ Add care item</button>';
    box.innerHTML = html + "</section>";
  };

  /* ---- editing ---- */
  function changed() {
    S.dirty = true; persist();
    if (typeof window.render === "function") window.render();
    const dlg = $("#dlg"); if (dlg && dlg.open) { const p = plantOf(dlg.dataset.plantId); if (p) PC.renderDetail(p); }
    if ($("#careDlg") && $("#careDlg").open) renderReview();
  }
  function find(id) { for (const [pid, it] of allItems()) if (it.id === id) return [pid, it]; return [null, null]; }
  const today = () => PC.now().toISOString().slice(0, 10);
  function readForm() {
    const f = $("#careForm"), v = n => f.elements[n].value, months = [...f.querySelectorAll('input[name="m"]:checked')].map(x => +x.value);
    return { task: v("task"), season: months.length ? undefined : (v("season") || undefined), resolved: !!(f.elements.resolved && f.elements.resolved.checked), months, text: nfc(v("text")), source: { label: nfc(v("label")), ...(nfc(v("url")) ? { url: nfc(v("url")) } : {}) } };
  }
  async function act(a, id, pid) {
    if (!EDITORIAL) return;   // the public view has no editing
    const [owner, it] = find(id);
    if (a === "edit-mode") { S.edit = !S.edit; S.editing = null; S.confirm = null; return refresh(); }
    if (a === "edit") { S.editing = id; return refresh(); }
    if (a === "cancel") { S.editing = null; return refresh(); }
    if (a === "add") { S.editing = "new"; return refresh(); }
    if (a === "discard") { S.care = null; S.dirty = false; persist(); await loadCare(); S.editing = null; return changedKeepClean(); }
    if (a === "download") return download();
    if (a === "save") {
      const err = $("#careErr"), v = readForm(), f = $("#careForm");
      if (!v.text) { err.textContent = "Guidance text is required."; return; }
      if (!v.source.label) { err.textContent = "Source name is required."; return; }
      if (v.source.url && !/^https?:\/\/\S+$/.test(v.source.url)) { err.textContent = "Source link must start with http:// or https://."; return; }
      if (id === "new") {
        const rnd = [...crypto.getRandomValues(new Uint8Array(3))].map(x => x.toString(16).padStart(2, "0")).join(""), key = f.dataset.pid;
        const n = { id: (key || "general") + "-" + rnd, task: v.task, months: v.months, ...(v.season ? { season: v.season } : {}), text: v.text, source: v.source, status: "draft" };
        (key ? (S.care.plants[key] = S.care.plants[key] || []) : S.care.general).push(n);
      } else {
        const before = it.status === "approved" ? hashInput(it) : null;
        Object.assign(it, { task: v.task, months: v.months, text: v.text, source: { ...v.source, ...(it.source && it.source.note ? { note: it.source.note } : {}) } });
        if (v.season) it.season = v.season; else delete it.season;
        if (v.resolved) { it.flags = (it.flags || []).filter(x => !BLOCKING.includes(x)); if (!it.flags.length) delete it.flags; }
        if (before !== null && before !== hashInput(it)) { it.status = "draft"; delete it.approvedHash; delete it.approvedOn; delete it.timingApproval; delete it._invalid; toast("Edited: the approval was removed and the item is a draft again"); }
      }
      S.editing = null; return changed();
    }
    if (!it) return;
    if (a === "approve") {
      if (hasBlocking(it)) { toast("Resolve the catalogue conflict before approving"); return; }
      if (!nfc(it.text) || !nfc((it.source || {}).label)) { toast("Add guidance text and a source name before approving"); return; }
      try { it.approvedHash = await contentHash(it); } catch (e) { toast(e.message); return; }
      it.status = "approved"; it.approvedOn = today(); delete it._invalid; toast("Approved"); return changed();
    }
    if (a === "draft") { it.status = "draft"; delete it.approvedHash; delete it.approvedOn; delete it.timingApproval; delete it._invalid; return changed(); }
    if (a === "delete") {
      if (S.confirm !== id) { S.confirm = id; return refresh(); }
      const list = owner ? S.care.plants[owner] : S.care.general; list.splice(list.indexOf(it), 1); if (owner && !list.length) delete S.care.plants[owner]; S.confirm = null; return changed();
    }
  }
  function changedKeepClean() { if (typeof window.render === "function") window.render(); refresh(); }
  function refresh() {
    const dlg = $("#dlg"); if (dlg && dlg.open) { const p = plantOf(dlg.dataset.plantId); if (p) PC.renderDetail(p); }
    if ($("#careDlg") && $("#careDlg").open) renderReview();
  }
  function download() {
    const canon = it => { const o = { id: it.id, task: it.task, months: [...it.months].sort((a, b) => a - b) }; if (it.season) o.season = it.season; o.text = it.text; o.source = it.source; o.status = it._invalid ? "draft" : it.status;   // a void approval is saved as a draft
      if (o.status === "approved") { o.approvedHash = it.approvedHash; o.approvedOn = it.approvedOn; } if (it.timing) o.timing = it.timing; if (it.weather) o.weather = it.weather; if (it.keep && it.keep.length) o.keep = it.keep;
      if (o.status === "approved" && it.timingApproval) o.timingApproval = it.timingApproval;   // a classification is only carried while its wording approval is valid
      if (it.flags && it.flags.length) o.flags = it.flags; return o; };
    const doc = { schema: "plant-care/2", updated: today(), baseSha256: S.baseSha, general: S.care.general.map(canon), plants: {} };
    for (const k of Object.keys(S.care.plants).sort()) if (S.care.plants[k].length) doc.plants[k] = S.care.plants[k].map(canon);
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1) + "\n"], { type: "application/json" })); a.download = "care.json";
    document.body.appendChild(a); a.click(); a.remove(); toast("Downloaded care.json: apply it with tools/care_tool.py apply");
    if (!S.baseSha) toast("Warning: no base checksum (page not secure), the apply tool will refuse this file");
  }

  /* ---- review dialog ---- */
  function renderReview() {
    const its = allItems(), plants = S.plants, withCare = Object.values(S.care.plants).filter(a => a.length).length, dr = its.filter(([, i]) => status(i) !== "approved"), att = its.filter(([, i]) => needsAttention(i));
    $("#careSum").textContent = withCare + " plants have care information, " + (plants.length - withCare) + (plants.length - withCare === 1 ? " has none. " : " have none. ") + its.length + " items: " + (its.length - dr.length) + " approved, " + dr.length + " draft, " + att.length + " need attention.";
    const sel = { attention: att, drafts: dr, approved: its.filter(([, i]) => status(i) === "approved") }[S.view];
    $("#careView").value = S.view;
    const byPlant = new Map(); for (const [pid, it] of sel) { if (!byPlant.has(pid)) byPlant.set(pid, []); byPlant.get(pid).push(it); }
    const names = pid => pid ? (plantOf(pid) || { botanicalName: pid }).botanicalName : "General (border-wide advice)";
    const rows = [...byPlant.entries()].sort((a, b) => names(a[0]).localeCompare(names(b[0]))).map(([pid, list]) =>
      '<section class="pcRev"><h4>' + (pid ? '<a href="#" data-open="' + esc(pid) + '">' + esc(names(pid)) + "</a>" : esc(names(pid))) + "</h4><ul class=\"pcList\">" + list.map(i => itemHtml(i, pid)).join("") + "</ul></section>").join("");
    $("#careList").innerHTML = rows || '<p class="pcEmpty">Nothing in this view.</p>';
    $("#careGeneral").innerHTML = '<h4>General (border-wide advice)</h4>' + (S.care.general.length ? '<ul class="pcList">' + S.care.general.map(i => itemHtml(i, null)).join("") + "</ul>" : '<p class="pcEmpty">None yet.</p>') +
      (S.edit && S.editing !== "new" ? '<button type="button" class="pcBtn" data-act="add" data-pid="">+ Add general item</button>' : "") +
      (S.editing === "new" ? '<ul class="pcList">' + formHtml({ id: "new", task: "cut_back", months: [], text: "", source: { label: "", url: "" }, status: "draft" }, null) + "</ul>" : "");
    $("#careRevTools").innerHTML = toolbar();
  }

  /* ---- setup ---- */
  function injectUi() {
    const panel = document.querySelector(".controlPanel"); if (panel && !$("#careFilter")) {
      const sec = document.createElement("div"); sec.className = "controlSection";
      sec.innerHTML = '<div class="controlHeading">' + (EDITORIAL ? "CARE &amp; ENGINE · EDITORIAL MODE (drafts visible)" : "COMPOSITION ENGINE") + '</div><div class="filterControls">' + (EDITORIAL ? '<select id="careFilter" aria-label="Care information"><option value="">Care: all plants</option><option value="nocare">No care information</option><option value="draft">Has draft care</option><option value="approved">Has approved care</option><option value="attention">Records needing attention</option></select>' : "") +
        '<select id="engineFilter" aria-label="Engine availability"><option value="">Engine: all plants</option><option value="preview">Available in Preview</option><option value="live">Available in Live</option><option value="none">Not available in either</option><option value="unknown">Unknown</option></select>' + (EDITORIAL ? '<button type="button" id="careReviewBtn" class="actionBtn secondary">Care review</button>' : "") + "</div>";
      const exp = panel.querySelector(".exportSection"); panel.insertBefore(sec, exp || null);
      if (EDITORIAL) { $("#careFilter").onchange = e => { S.filters.care = e.target.value; window.render(); }; $("#careReviewBtn").onclick = () => { renderReview(); $("#careDlg").showModal(); }; }
      $("#engineFilter").onchange = e => { S.filters.engine = e.target.value; window.render(); };
    }
    const dlg = $("#dlg"); if (dlg && !$("#careBox")) { const box = document.createElement("div"); box.id = "careBox"; const rule = dlg.querySelector(".rule"); rule.parentNode.insertBefore(box, rule); }
    if (EDITORIAL && !$("#careDlg")) {
      const d = document.createElement("dialog"); d.id = "careDlg"; d.innerHTML = '<div class="dh"><div><h2>Care review</h2><div class="meta" id="careSum"></div></div><button class="close" id="careClose" aria-label="Close">×</button></div><div class="dc"><div class="pcHead"><label class="pcView">Show <select id="careView"><option value="attention">Records needing attention</option><option value="drafts">All drafts</option><option value="approved">Approved</option></select></label><span id="careRevTools"></span></div><div class="pcNote">Approval is always per item. Draft text is working material and is never used in customer PDFs.</div><div id="careList"></div><div id="careGeneral"></div></div>';
      document.body.appendChild(d); $("#careClose").onclick = () => d.close(); $("#careView").onchange = e => { S.view = e.target.value; renderReview(); };
    }
    document.addEventListener("change", e => {
      const f = e.target.closest && e.target.closest("#careForm"); if (!f || !e.target.matches('input[name="m"]')) return;
      const any = f.querySelector('input[name="m"]:checked'); f.elements.season.disabled = !!any; if (any) f.elements.season.value = "";
    });
    document.addEventListener("click", e => {
      const t = e.target.closest("[data-act]"); if (t && (t.closest("#careBox") || t.closest("#careDlg"))) { if (t.type === "checkbox" && t.dataset.act === "edit-mode") { /* handled on click below */ } act(t.dataset.act, t.dataset.id, t.dataset.pid); return; }
      const o = e.target.closest("[data-open]"); if (o && o.closest("#careDlg")) { e.preventDefault(); $("#careDlg").close(); window.openPlant(o.dataset.open, [o.dataset.open]); }
    });
  }
  PC.load = async function (catalogueJson) {
    S.plants = catalogueJson.plants || []; S.catalogueSha = (catalogueJson.catalogue || {}).sharedDataSha256 || null;
    await loadCare(); await loadSnapshots(); injectUi();
  };
  PC.engineState = (p, env) => engineFor(p, env).st;
})();
