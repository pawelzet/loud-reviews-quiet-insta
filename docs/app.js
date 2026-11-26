// Copyright (c) 2026 pawelzet. All rights reserved. See LICENSE.
(function () {
  "use strict";

  const CPH = [55.6761, 12.5683];
  const map = L.map("map").setView(CPH, 12);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);

  const layer = L.layerGroup().addTo(map);
  const $ = (id) => document.getElementById(id);
  const els = {
    meta: $("meta"),
    category: $("f-category"),
    noweb: $("f-noweb"),
    noig: $("f-noig"),
    minrev: $("f-minrev"),
    minrevVal: $("f-minrev-val"),
    showNotFound: $("show-notfound"),
    showUnverified: $("show-unverified"),
    list: $("top-list"),
    tabHint: $("tab-hint"),
    tabs: [...document.querySelectorAll(".tabs [data-tab]")],
  };

  let places = [];
  let activeTab = "weak";
  const markers = new Map();

  // ---------- helpers ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
  const safeUrl = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);
  const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString("en-US"));

  // Older data files have no ig_status: derive it.
  const statusOf = (p) => p.ig_status || (p.has_instagram ? "found" : (p.instagram_handle ? "unverified" : "not_found"));
  const isScored = (p) => statusOf(p) === "found" && p.gap_score != null;

  // green (#1a9850) -> yellow (#fee08b) -> red (#d73027)
  const STOPS = [[26, 152, 80], [254, 224, 139], [215, 48, 39]];
  function colorFor(t) {
    t = Math.min(1, Math.max(0, Number(t) || 0));
    const [a, b, k] = t < 0.5 ? [STOPS[0], STOPS[1], t / 0.5] : [STOPS[1], STOPS[2], (t - 0.5) / 0.5];
    const c = a.map((v, i) => Math.round(v + (b[i] - v) * k));
    return `rgb(${c[0]},${c[1]},${c[2]})`;
  }
  const radiusFor = (reviews) => 4 + 3 * Math.log10((reviews || 0) + 1);

  const STYLE = {
    not_found: { color: "#7c3aed", weight: 2.5, fillColor: "#ede9fe", fillOpacity: 0.6 },
    unverified: { color: "#6b7280", weight: 2, dashArray: "4 3", fillColor: "#f3f4f6", fillOpacity: 0.6 },
  };
  function markerStyle(p) {
    const st = statusOf(p);
    if (st === "found") {
      return { color: "#333", weight: 0.6, fillColor: colorFor(p.gap_score), fillOpacity: 0.85 };
    }
    return STYLE[st] || STYLE.not_found;
  }
  function dotHtml(p) {
    const st = statusOf(p);
    if (st === "found") return `<span class="dot" style="background:${colorFor(p.gap_score)}"></span>`;
    return `<span class="dot swatch-${st === "unverified" ? "unverified" : "notfound"}"></span>`;
  }

  function igText(p) {
    const st = statusOf(p);
    if (st === "found") return `${fmt(p.followers)} followers`;
    if (st === "unverified") return `@${esc(p.instagram_handle)} not verified`;
    return "no Instagram found";
  }

  function popupHtml(p) {
    const st = statusOf(p);
    const links = [
      safeUrl(p.website) && `<a href="${esc(p.website)}" target="_blank" rel="noopener">Website</a>`,
      safeUrl(p.instagram_url) && `<a href="${esc(p.instagram_url)}" target="_blank" rel="noopener">Instagram</a>`,
      safeUrl(p.maps_url) && `<a href="${esc(p.maps_url)}" target="_blank" rel="noopener">Google Maps</a>`,
    ].filter(Boolean).join("");
    const badges = [
      !p.has_website && '<span class="badge">No website</span>',
      st === "not_found" && '<span class="badge" title="No Instagram link found on Google Maps or the website">No Instagram found</span>',
      st === "unverified" && '<span class="badge neutral" title="A handle was found on the website, but the profile could not be fetched">Instagram not verified</span>',
    ].filter(Boolean).join("");
    const igCell = st === "found" ? fmt(p.followers)
      : st === "unverified" ? `@${esc(p.instagram_handle)} (not verified)` : "Not found";
    const gapCell = isScored(p) ? `${Math.round(p.gap_score * 100)} / 100` : "– (no verified Instagram)";
    return `<div class="popup">
      <h3>${esc(p.name)}</h3>
      <div class="cat">${esc(p.category)}${p.address ? " · " + esc(p.address) : ""}</div>
      <table>
        <tr><td>Rating</td><td>${p.rating != null ? esc(p.rating) + " ★" : "–"}</td></tr>
        <tr><td>Google reviews</td><td>${fmt(p.reviews)}</td></tr>
        <tr><td>Instagram followers</td><td>${igCell}</td></tr>
        <tr><td>Gap score</td><td>${gapCell}</td></tr>
      </table>
      ${badges ? `<div>${badges}</div>` : ""}
      ${links ? `<div class="links">${links}</div>` : ""}
    </div>`;
  }

  // ---------- tabs ----------
  const TABS = {
    weak: {
      hint: "Top 20 by gap score: many Google reviews, few Instagram followers.",
      select: (list) => list.filter(isScored)
        .sort((a, b) => b.gap_score - a.gap_score || b.reviews - a.reviews),
      score: (p) => Math.round(p.gap_score * 100),
    },
    noig: {
      hint: "Top 20 by reviews: no Instagram link found (purple) or found but not verified (grey).",
      select: (list) => list.filter((p) => statusOf(p) !== "found")
        .sort((a, b) => b.reviews - a.reviews),
      score: null,
    },
    noweb: {
      hint: "Top 20 by reviews: no website (a Facebook/Instagram page doesn't count).",
      select: (list) => list.filter((p) => !p.has_website)
        .sort((a, b) => b.reviews - a.reviews),
      score: null,
    },
  };

  // ---------- rendering ----------
  function filtered() {
    const cat = els.category.value;
    const minRev = Number(els.minrev.value);
    return places.filter((p) =>
      (!cat || p.category === cat) &&
      (!els.noweb.checked || !p.has_website) &&
      (!els.noig.checked || statusOf(p) !== "found") &&
      (p.reviews || 0) >= minRev
    );
  }

  function visibleOnMap(p) {
    const st = statusOf(p);
    if (st === "not_found") return els.showNotFound.checked;
    if (st === "unverified") return els.showUnverified.checked;
    return true;
  }

  function renderMap(list) {
    layer.clearLayers();
    markers.clear();
    // Unscored first, then scored low -> high so red markers sit on top.
    const order = (p) => (isScored(p) ? 1 + p.gap_score : 0);
    list.filter(visibleOnMap).sort((a, b) => order(a) - order(b)).forEach((p) => {
      const m = L.circleMarker([p.lat, p.lng], { radius: radiusFor(p.reviews), ...markerStyle(p) })
        .bindPopup(popupHtml(p), { maxWidth: 280 });
      m.addTo(layer);
      markers.set(p, m);
    });
  }

  function focusPlace(p) {
    // If its group is hidden on the map, show it again so the popup can open.
    const st = statusOf(p);
    if (st === "not_found" && !els.showNotFound.checked) { els.showNotFound.checked = true; render(); }
    if (st === "unverified" && !els.showUnverified.checked) { els.showUnverified.checked = true; render(); }
    map.setView([p.lat, p.lng], 17);
    const m = markers.get(p);
    if (m) m.openPopup();
    if (window.matchMedia("(max-width: 760px)").matches) {
      $("map").scrollIntoView({ behavior: "smooth" });
    }
  }

  function renderList(list) {
    els.tabs.forEach((btn) => {
      const key = btn.dataset.tab;
      btn.setAttribute("aria-selected", String(key === activeTab));
      btn.querySelector(".count").textContent = places.length ? `(${TABS[key].select(list).length})` : "";
    });
    const tab = TABS[activeTab];
    els.tabHint.textContent = tab.hint;
    const top = tab.select(list).slice(0, 20);
    els.list.innerHTML = "";
    if (!top.length) {
      els.list.innerHTML = `<li class="empty">${places.length ? "No places in this group with these filters." : "No places yet."}</li>`;
      return;
    }
    top.forEach((p) => {
      const li = document.createElement("li");
      li.tabIndex = 0;
      const extra = activeTab === "noweb" ? "" : (p.has_website ? "" : " · no website");
      li.innerHTML = `${dotHtml(p)}
        <span><div class="name">${esc(p.name)}</div>
        <div class="sub">${fmt(p.reviews)} reviews · ${igText(p)}${extra}</div></span>
        <span class="score">${tab.score ? tab.score(p) : ""}</span>`;
      li.addEventListener("click", () => focusPlace(p));
      li.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); focusPlace(p); }
      });
      els.list.appendChild(li);
    });
  }

  function render() {
    els.minrevVal.textContent = els.minrev.value;
    const list = filtered();
    renderMap(list);
    renderList(list);
  }

  function renderMeta(data) {
    const q = data.query || {};
    const terms = Array.isArray(q.search_terms) ? q.search_terms.join(", ") : (q.search_terms || "–");
    const when = data.generated_at ? new Date(data.generated_at) : null;
    const whenStr = when && !isNaN(when) ? when.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "–";
    const found = places.filter((p) => statusOf(p) === "found").length;
    els.meta.innerHTML = `
      <div>Last updated: <strong>${esc(whenStr)}</strong></div>
      <div>Query: <strong>${esc(terms)}</strong> in <strong>${esc(data.location || "–")}</strong>${q.min_reviews != null ? ` · min ${esc(q.min_reviews)} reviews` : ""}</div>
      <div>${fmt(places.length)} places · ${fmt(found)} with Instagram · ${fmt(places.length - found)} without</div>
      ${data.sample ? '<div class="sample-note">Sample data: these places are fake. Run the "Refresh data" workflow to load real data.</div>' : ""}`;
  }

  function showEmpty(msg) {
    els.meta.innerHTML = `<div class="empty-note">${esc(msg)}</div>`;
    render();
  }

  function setup(data) {
    places = (Array.isArray(data && data.places) ? data.places : [])
      .filter((p) => Number.isFinite(Number(p.lat)) && Number.isFinite(Number(p.lng)))
      .map((p) => ({ ...p, reviews: Number(p.reviews) || 0 }));
    if (!places.length) {
      showEmpty("No data yet. Run the \"Refresh data\" workflow from the Actions tab to populate the map.");
      return;
    }
    renderMeta(data);
    const cats = [...new Set(places.map((p) => p.category).filter(Boolean))].sort();
    cats.forEach((c) => {
      const o = document.createElement("option");
      o.value = c; o.textContent = c;
      els.category.appendChild(o);
    });
    const maxRev = Math.max(...places.map((p) => p.reviews));
    els.minrev.max = String(Math.max(100, Math.ceil(maxRev / 100) * 100));
    els.minrev.step = maxRev > 2000 ? "50" : "10";
    render();
  }

  [els.category, els.noweb, els.noig, els.showNotFound, els.showUnverified]
    .forEach((el) => el.addEventListener("change", render));
  els.minrev.addEventListener("input", render);
  els.tabs.forEach((btn) => btn.addEventListener("click", () => { activeTab = btn.dataset.tab; render(); }));

  fetch("data/places.json", { cache: "no-cache" })
    .then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status))))
    .then((t) => setup(t.trim() ? JSON.parse(t) : {}))
    .catch(() => showEmpty("Couldn't load data/places.json. Run the \"Refresh data\" workflow to create it."));
})();
