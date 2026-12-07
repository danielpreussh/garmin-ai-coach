
    // ===== BRAND: change the name, tagline and monogram initials here (accent colours: --brand / --brand-2 in CSS :root) =====
    const BRAND = { name: "Garmin AI Coach", tagline: "Din AI-coach", initials: "GAi" };
    // Static mode = the encrypted Netlify/iPhone build (export_static.py sets data-mode="static").
    const STATIC_MODE = document.documentElement.dataset.mode === "static";
    // ===== PHOTOS: hero background per view. Files live in garmin_mcp/static/ and must be whitelisted in
    // STATIC_FILES in dashboard.py. position = CSS object-position (which part of the photo stays in view).
    // Views: hrv, today, plan, goal, feed, fitness, zones, efforts. Hero height: .photo-hero in CSS. =====
    const PHOTOS = {
      files: {
        gefion: { src: "/static/gefion.webp", position: "42% 30%" },
        finish: { src: "/static/finish.webp", position: "50% 6%" },
        run: { src: "/static/run.webp", position: "50% 24%" },
        bike1: { src: "/static/bike1.webp", position: "50% 14%" },
        bike2: { src: "/static/bike2.webp", position: "50% 22%" },
      },
      byView: { today: "run", plan: "run", form: "bike1", results: "finish", goal: "run", vo2max: "run", development: "run", shoes: "run", week: "run", feed: "run", efforts: "run", history: "finish", fitness: "bike1", zones: "bike2", ironman: "finish" },
      // Per tab ("view/tab") wins over byView, e.g. Rekorder → Cykling.
      byTab: { "efforts/ride": "bike1" },
      fallback: "gefion",
    };

    function brandMark(initials) {
      return `<svg viewBox="0 0 44 44" role="img" aria-label="${attr(initials)}">
        <defs><linearGradient id="brand-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" style="stop-color: var(--brand)"/><stop offset="1" style="stop-color: var(--brand-2)"/>
        </linearGradient></defs>
        <rect x="2" y="2" width="40" height="40" rx="12" fill="url(#brand-grad)"/>
        <path d="M30 2 L42 2 L42 10 L18 42 L6 42 Z" fill="rgba(255,255,255,.14)"/>
        <text x="22" y="29.5" text-anchor="middle" font-family="Barlow Condensed, Arial Narrow, sans-serif" font-weight="700" font-style="italic" font-size="${initials.length > 2 ? 17 : 21}" letter-spacing="-0.5" fill="#160700">${svgText(initials)}</text>
      </svg>`;
    }
    document.title = BRAND.name;
    document.getElementById("brand-mark").innerHTML = brandMark(BRAND.initials);
    document.getElementById("lock-mark").innerHTML = brandMark(BRAND.initials);
    document.getElementById("lock-title").textContent = BRAND.name;
    document.getElementById("brand-name").textContent = BRAND.name;
    document.getElementById("brand-tagline").textContent = BRAND.tagline;

    const VIEWS = [
      ["today", "I dag", "Dagens pas, aktivitet og parathed"],
      ["calendar", "Træningskalender", "Kommende pas, uge for uge"],
      ["plan", "Plan & mål", "Nedtælling, 5 km-prognose, milepæle og ugemål"],
      ["feed", "Aktiviteter", "Feed med analyser, splits, zoner og sko"],
      ["form", "Form", "Fitness, VO₂max, formkurve, dagens målinger og HRV"],
      ["results", "Resultater", "Rekorder, løbsresultater og Ironman"],
    ];
    // Each tab is a stack of the former views (sections); old #hash routes land on their section.
    const TAB_SECTIONS = {
      today: ["today"],
      calendar: ["weeks"],
      plan: ["goal"],
      feed: ["feed", "zones", "shoes"],
      form: ["vo2max", "fitness", "development", "daily", "hrv"],
      results: ["history", "ironman"],
    };
    const VIEW_ALIAS = {};
    Object.entries(TAB_SECTIONS).forEach(([tab, sections]) => sections.forEach((name) => { if (name !== tab) VIEW_ALIAS[name] = tab; }));
    function normalizeView() {
      if (VIEW_ALIAS[state.view]) { state.section = state.view; state.view = VIEW_ALIAS[state.view]; }
      if (!TAB_SECTIONS[state.view]) state.view = "today";
    }
    function inTab(...names) {
      const sections = TAB_SECTIONS[state.view] || [state.view];
      return names.some((name) => name === state.view || sections.includes(name));
    }
    const HR_COLORS = ["#8ea0b5", "#49c2ff", "#3ee08f", "#ffb020", "#fc4c02"];
    const HR_ZONE_LABELS = ["Udholdenhed", "Moderat", "Tempo", "Tærskel", "Anaerob"];
    const STAGE_COLORS = { deep: "#3a3fdb", light: "#49c2ff", rem: "#8d7cff", awake: "#ffb020" };
    const nf = new Intl.NumberFormat("da-DK");
    const nf1 = new Intl.NumberFormat("da-DK", { maximumFractionDigits: 1 });
    let state = { view: "today", section: null, vo2: null, vo2Error: null, vo2Cycling: true, vo2Range: "365", detail: null, planWeek: null, filter: "all", data: null, extra: {}, records: null, recordsError: null, recordSport: "run", swimMode: "pool", races: null, racesError: null, bundle: null, key: null, photoUrls: {}, generatedAt: null, analyses: {}, remoteError: null };
    // Hash routes: #view, #efforts/run, #plan/w3 (week), #plan/YYYY-MM-DD or #today/YYYY-MM-DD (session detail).
    const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
    function readHash() {
      const [view, sport, mode] = decodeURIComponent(location.hash.replace("#", "")).split("/");
      state.view = view || "today";
      state.section = null;
      normalizeView();
      if (["run", "ride", "swim"].includes(sport)) state.recordSport = sport;
      if (["pool", "open"].includes(mode)) state.swimMode = mode;
      state.detail = ISO_DAY.test(sport || "") ? sport : null;
      const week = /^w(\d+)$/.exec(sport || "");
      if (state.view === "plan" && (state.detail || week)) state.view = "calendar";  // old #plan/w3 and #plan/<date> links
      if (state.view === "calendar" && !state.detail) state.planWeek = week ? Number(week[1]) : null;
    }
    function hashFor(detail) {
      let hash = "#" + state.view;
      if (state.view === "results" && state.recordSport !== "run") hash += "/" + state.recordSport + (state.recordSport === "swim" ? "/" + state.swimMode : "");
      else if (detail && ["calendar", "today"].includes(state.view)) hash += "/" + detail;
      else if (state.view === "calendar" && state.planWeek) hash += "/w" + state.planWeek;
      return hash;
    }
    function writeHash() {
      history.replaceState(history.state, "", hashFor(state.detail));
    }
    readHash();
    window.addEventListener("hashchange", () => {
      const before = state.view;
      const week = state.planWeek;
      readHash();
      // Opening/closing a session (or the browser back gesture) only toggles the sheet; keep the page as is.
      if (before === state.view && week === state.planWeek) { syncDetail(); return; }
      render();
    });

    // ----- Tooltips: any element with data-tip="Title|Label: value|..." shows a tooltip on hover or tap. -----
    const tipBox = document.createElement("div");
    tipBox.className = "tip";
    tipBox.hidden = true;
    document.body.append(tipBox);
    let hotNode = null;
    function setHot(node) {
      if (hotNode && hotNode !== node) hotNode.classList.remove("hot");
      hotNode = node;
      if (node) node.classList.add("hot");
    }
    function showTip(title, rows, clientX, clientY) {
      tipBox.replaceChildren();
      if (title) tipBox.append(Object.assign(document.createElement("b"), { textContent: title }));
      rows.forEach((row) => {
        const line = document.createElement("div");
        const label = document.createElement("span");
        if (row.color) {
          const swatch = document.createElement("i");
          swatch.style.background = row.color;
          label.append(swatch);
        }
        label.append(document.createTextNode(row.label || ""));
        line.append(label, Object.assign(document.createElement("span"), { textContent: row.value == null ? "" : String(row.value) }));
        tipBox.append(line);
      });
      tipBox.hidden = false;
      const box = tipBox.getBoundingClientRect();
      let left = clientX + 14;
      let top = clientY + 14;
      if (left + box.width > window.innerWidth - 8) left = clientX - box.width - 14;
      if (top + box.height > window.innerHeight - 8) top = clientY - box.height - 14;
      tipBox.style.left = Math.max(8, left) + "px";
      tipBox.style.top = Math.max(8, top) + "px";
    }
    function hideTip() {
      tipBox.hidden = true;
      setHot(null);
    }
    function parseTip(text) {
      const parts = String(text || "").split("|");
      const title = parts.shift();
      return {
        title,
        rows: parts.map((part) => {
          const index = part.indexOf(": ");
          return index >= 0 ? { label: part.slice(0, index), value: part.slice(index + 2) } : { label: part, value: "" };
        }),
      };
    }
    function tipFromEvent(event) {
      const node = event.target instanceof Element ? event.target.closest("[data-tip]") : null;
      if (!node) return false;
      const { title, rows } = parseTip(node.getAttribute("data-tip"));
      setHot(node);
      showTip(title, rows, event.clientX, event.clientY);
      return true;
    }
    document.addEventListener("pointermove", (event) => {
      if (event.target instanceof Element && event.target.closest("svg[data-xhair]")) return;
      if (!tipFromEvent(event) && event.pointerType === "mouse") hideTip();
    });
    function hideCrosshairs() {
      document.querySelectorAll(".xhair").forEach((group) => {
        group.setAttribute("visibility", "hidden");
        group.querySelectorAll("circle").forEach((circle) => circle.setAttribute("visibility", "hidden"));
      });
    }
    document.addEventListener("pointerdown", (event) => {
      if (event.target instanceof Element && event.target.closest("svg[data-xhair]")) return;
      hideCrosshairs();
      if (!tipFromEvent(event)) hideTip();
    });
    window.addEventListener("scroll", () => { hideTip(); hideCrosshairs(); }, { passive: true });
    function tipText(title, rows) {
      return [title].concat(rows.map(([label, value]) => label + ": " + value)).join("|");
    }

    const menu = document.getElementById("menu");
    for (const [id, label, hint] of VIEWS) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.view = id;
      button.append(document.createTextNode(label), Object.assign(document.createElement("small"), { textContent: hint }));
      button.addEventListener("click", () => { state.view = id; writeHash(); render(); });
      menu.append(button);
    }
    document.getElementById("refresh").addEventListener("click", () => {
      if (!STATIC_MODE && inTab("vo2max", "development")) { state.vo2 = null; loadVo2(true); }
      if (!STATIC_MODE && inTab("ironman", "history")) { state.races = null; loadRaces(true); }
      load(true);
    });

    // ----- Bottom tab bar (small screens): main views + "Mere" sheet with the rest -----
    const TAB_ICONS = {
      today: '<path d="M12 20s-7-4.4-9-8.6A4.8 4.8 0 0 1 12 6.5a4.8 4.8 0 0 1 9 4.9C19 15.6 12 20 12 20z"/>',
      calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 10h17M8 3v4M16 3v4"/><path d="M8 14h2M14 14h2M8 17h2"/>',
      plan: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>',
      goal: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>',
      feed: '<path d="M3 12h4l3-7.5 4 15 3-7.5h4"/>',
      form: '<path d="M3 19h18"/><path d="M5 15l4-5 4 3 6-7"/>',
      results: '<path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M12 13v4M8.5 20h7M8 6H5a2 2 0 0 0 3 4M16 6h3a2 2 0 0 1-3 4"/>',
      more: '<circle cx="5.5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="18.5" cy="12" r="1.3"/>',
    };
    const TAB_VIEWS = VIEWS.map(([id]) => id);
    const tabbar = document.getElementById("tabbar");
    const sheet = document.getElementById("more-sheet");
    function tabButton(id, label) {
      const button = h("button", { type: "button", "data-view": id, "aria-label": label }, []);
      button.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${TAB_ICONS[id]}</svg>`;
      button.append(h("span", {}, [label]));
      return button;
    }
    const viewLabels = Object.fromEntries(VIEWS.map(([id, label]) => [id, label]));
    const SHORT_LABELS = { calendar: "Kalender" };
    for (const id of TAB_VIEWS) {
      const button = tabButton(id, SHORT_LABELS[id] || viewLabels[id]);
      button.addEventListener("click", () => { sheet.hidden = true; state.view = id; writeHash(); render(); window.scrollTo(0, 0); });
      tabbar.append(button);
    }
    const moreButton = tabButton("more", "Mere");
    moreButton.addEventListener("click", () => { sheet.hidden = !sheet.hidden; });
    if (VIEWS.some(([id]) => !TAB_VIEWS.includes(id))) tabbar.append(moreButton);
    const morePanel = document.getElementById("more-panel");
    for (const [id, label, hint] of VIEWS.filter(([id]) => !TAB_VIEWS.includes(id))) {
      const button = h("button", { type: "button", role: "menuitem", "data-view": id }, [h("span", {}, [label]), h("small", {}, [hint])]);
      button.addEventListener("click", () => { sheet.hidden = true; state.view = id; writeHash(); render(); window.scrollTo(0, 0); });
      morePanel.append(button);
    }
    sheet.addEventListener("click", (event) => { if (event.target === sheet) sheet.hidden = true; });
    function syncTabs() {
      tabbar.querySelectorAll("button").forEach((button) => {
        const id = button.dataset.view;
        button.classList.toggle("active", id === "more" ? !TAB_VIEWS.includes(state.view) : id === state.view);
      });
      morePanel.querySelectorAll("button").forEach((button) => button.classList.toggle("active", button.dataset.view === state.view));
    }

    // ----- Data access: local server (/api/...) or the decrypted static bundle -----
    class MissingInSnapshot extends Error {}
    async function apiGet(name, query = "") {
      if (STATIC_MODE) {
        const bundle = state.bundle;
        if (!bundle) throw new Error("Låst");
        if (name === "activity") {
          const hit = (bundle.activities || {})[query];
          if (!hit) throw new MissingInSnapshot("Ikke i snapshot");
          return hit;
        }
        if (!bundle[name]) throw new Error("Ikke med i snapshot");
        return bundle[name];
      }
      const response = await fetch("/api/" + name + query);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Garmin");
      return payload;
    }

    function h(tag, props = {}, kids = []) {
      const node = document.createElement(tag);
      for (const [key, value] of Object.entries(props)) {
        if (key === "class") node.className = value;
        else if (value != null) node.setAttribute(key, value);
      }
      for (const kid of [].concat(kids)) {
        if (kid == null || kid === false) continue;
        node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
      }
      return node;
    }
    function attr(value) {
      return String(value == null ? "" : value).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }
    function pace(seconds) {
      if (!seconds) return "–";
      const rounded = Math.round(seconds);
      return Math.floor(rounded / 60) + ":" + String(rounded % 60).padStart(2, "0");
    }
    function clock(seconds) {
      const rounded = Math.round(seconds || 0);
      const hours = Math.floor(rounded / 3600);
      const minutes = Math.floor((rounded % 3600) / 60);
      const secs = rounded % 60;
      if (hours) return hours + ":" + String(minutes).padStart(2, "0") + ":" + String(secs).padStart(2, "0");
      return minutes + ":" + String(secs).padStart(2, "0");
    }
    function words(seconds) {
      const total = Math.round((seconds || 0) / 60);
      const hours = Math.floor(total / 60);
      const minutes = total % 60;
      if (hours && minutes) return hours + " t " + minutes + " min";
      if (hours) return hours + " t";
      return minutes + " min";
    }
    function km(meters) {
      return new Intl.NumberFormat("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format((meters || 0) / 1000) + " km";
    }
    function dayBits(iso) {
      const date = new Date(iso + "T12:00:00");
      return {
        n: date.getDate(),
        m: new Intl.DateTimeFormat("da-DK", { month: "short" }).format(date).replace(".", ""),
      };
    }
    function longDate(iso) {
      return new Intl.DateTimeFormat("da-DK", { weekday: "long", day: "numeric", month: "long" }).format(new Date(iso + "T12:00:00"));
    }
    function hm(ms) {
      if (!ms) return "–";
      const date = new Date(ms);
      return String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
    }
    function ring(score, max, color) {
      const radius = 46;
      const length = 2 * Math.PI * radius;
      const value = Math.max(0, Math.min(max, Number(score) || 0));
      const offset = length * (1 - value / max);
      const wrap = h("div");
      wrap.innerHTML = `<svg class="ring" viewBox="0 0 120 120" aria-hidden="true">
        <circle cx="60" cy="60" r="${radius}" fill="none" stroke="#2a313b" stroke-width="10"/>
        <circle cx="60" cy="60" r="${radius}" fill="none" stroke="${color}" stroke-width="10"
          stroke-linecap="round" stroke-dasharray="${length.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
          transform="rotate(-90 60 60)"/>
      </svg>`;
      return wrap.firstChild;
    }
    function meter(fraction, kind) {
      const bar = h("div", { class: "meter" + (kind ? " " + kind : "") }, [h("span")]);
      bar.firstChild.style.width = Math.max(0, Math.min(1, fraction || 0)) * 100 + "%";
      return bar;
    }
    function pips(value) {
      const row = h("span", { class: "pips" });
      const filled = Math.max(0, Math.min(5, Math.round(Number(value) || 0)));
      for (let i = 1; i <= 5; i += 1) row.append(h("i", { class: i <= filled ? "on" : "" }));
      return row;
    }
    // Line chart with hover/tap crosshair. spec: keys, colors, names, fmt(value,key), label(row,index), dotKeys, dashKeys.
    function chart(series, spec) {
      const usable = series.filter((row) => spec.keys.some((key) => Number.isFinite(row[key])));
      if (!usable.length) return h("p", { class: "sub" }, ["Ingen kurve endnu."]);
      const width = 760;
      const height = spec.height || 250;
      const pad = { l: 40, r: 10, t: 16, b: 24 };
      const firstDay = usable[0].date;
      const lastDay = usable[usable.length - 1].date;
      const startTime = typeof firstDay === "string" ? Date.parse(firstDay + "T12:00:00") : NaN;
      const endDay = spec.domainEnd || lastDay;
      const endTime = typeof endDay === "string" ? Date.parse(endDay + "T12:00:00") : NaN;
      const dateDomain = Number.isFinite(startTime) && Number.isFinite(endTime) && endTime >= startTime;
      const domainSteps = dateDomain ? Math.max(usable.length - 1, Math.round((endTime - startTime) / 86400000)) : usable.length - 1;
      const values = usable.flatMap((row) => spec.keys.map((key) => row[key])).filter((value) => Number.isFinite(value));
      const floor = spec.auto ? Infinity : (spec.min ?? 0);
      let min = Math.min(floor, ...values);
      let max = Math.max(spec.max ?? (spec.auto ? -Infinity : 1), ...values, min + 1);
      if (spec.auto) {
        const room = Math.max(1, (max - min) * 0.08);
        min -= room;
        max += room;
      }
      const fmt = spec.fmt || ((value) => nf1.format(value));
      const names = spec.names || spec.keys;
      const label = spec.label || ((row) => row.label || row.date || "");
      const x = (index) => pad.l + (index / Math.max(1, domainSteps)) * (width - pad.l - pad.r);
      const y = (value) => {
        const span = max - min;
        const fraction = spec.invert ? (value - min) / span : (max - value) / span;
        return pad.t + fraction * (height - pad.t - pad.b);
      };
      const path = (key) => {
        let started = false;
        const parts = [];
        usable.forEach((row, index) => {
          if (!Number.isFinite(row[key])) {
            started = false;
            return;
          }
          parts.push((started ? "L" : "M") + x(index).toFixed(1) + "," + y(row[key]).toFixed(1));
          started = true;
        });
        return parts.join(" ");
      };
      let marks = "";
      if (spec.zero) {
        marks += `<line x1="${pad.l}" y1="${y(0)}" x2="${width - pad.r}" y2="${y(0)}" stroke="rgba(246,242,234,.2)" />`;
      }
      const topValue = spec.invert ? min : max;
      const bottomValue = spec.invert ? max : min;
      marks += `<line x1="${pad.l}" y1="${pad.t}" x2="${width - pad.r}" y2="${pad.t}" stroke="rgba(246,242,234,.05)"/>`;
      marks += `<line x1="${pad.l}" y1="${height - pad.b}" x2="${width - pad.r}" y2="${height - pad.b}" stroke="rgba(246,242,234,.08)"/>`;
      const small = height < 130;
      if (!small) marks += `<text x="${pad.l - 6}" y="${pad.t + 4}" text-anchor="end" font-size="10" fill="#6d7782">${svgText(fmt(topValue, spec.keys[0]))}</text>`;
      if (!small) marks += `<text x="${pad.l - 6}" y="${height - pad.b + 3}" text-anchor="end" font-size="10" fill="#6d7782">${svgText(fmt(bottomValue, spec.keys[0]))}</text>`;
      const firstLabel = label(usable[0], 0);
      const lastLabel = label(usable[usable.length - 1], usable.length - 1);
      if (firstLabel && !small) marks += `<text x="${pad.l}" y="${height - 6}" font-size="10" fill="#6d7782">${svgText(firstLabel)}</text>`;
      if (lastLabel && usable.length > 1 && !small) marks += `<text x="${x(usable.length - 1)}" y="${height - 6}" text-anchor="end" font-size="10" fill="#6d7782">${svgText(lastLabel)}</text>`;
      (spec.markers || []).forEach((marker, index) => {
        const markerIndex = Number.isInteger(marker.index)
          ? marker.index
          : dateDomain && typeof marker.date === "string"
            ? Math.round((Date.parse(marker.date + "T12:00:00") - startTime) / 86400000)
            : -1;
        if (!(markerIndex >= 0 && markerIndex <= domainSteps)) return;
        const mx = x(markerIndex).toFixed(1);
        const color = marker.color || "rgba(246,242,234,.45)";
        const ty = pad.t + 10 + (index % 2) * 13;
        const anchor = markerIndex > domainSteps * 0.8 ? "end" : "start";
        marks += `<line x1="${mx}" y1="${pad.t}" x2="${mx}" y2="${height - pad.b}" stroke="${color}" stroke-dasharray="3 4" stroke-width="1.2"/>`;
        if (!small) marks += `<text x="${Number(mx) + (anchor === "end" ? -4 : 4)}" y="${ty}" text-anchor="${anchor}" font-size="11" font-weight="600" fill="${color}">${svgText(marker.label)}</text>`;
      });
      const dotKeys = spec.dotKeys || [];
      const dashKeys = spec.dashKeys || [];
      const lines = spec.keys.map((key, index) => {
        if (dotKeys.includes(key)) {
          return usable.map((row, i) => Number.isFinite(row[key]) ? `<circle cx="${x(i).toFixed(1)}" cy="${y(row[key]).toFixed(1)}" r="3.6" fill="${spec.colors[index]}" fill-opacity=".85"/>` : "").join("");
        }
        const dash = dashKeys.includes(key) ? ` stroke-dasharray="6 5"` : "";
        return `<path d="${path(key)}" fill="none" stroke="${spec.colors[index]}" stroke-width="${dashKeys.includes(key) ? 1.6 : 2.4}"${dash}/>`;
      }).join("");
      const last = usable[usable.length - 1];
      const dots = spec.keys.map((key, index) => {
        if (!Number.isFinite(last[key]) || dotKeys.includes(key) || dashKeys.includes(key)) return "";
        return `<circle cx="${x(usable.length - 1)}" cy="${y(last[key])}" r="3.5" fill="${spec.colors[index]}"/>`;
      }).join("");
      const hairDots = spec.keys.map((key, index) => `<circle r="4.5" fill="${spec.colors[index]}" visibility="hidden"/>`).join("");
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img" data-xhair="1">${marks}${lines}${dots}<g class="xhair" visibility="hidden"><line y1="${pad.t}" y2="${height - pad.b}"/>${hairDots}</g><rect x="${pad.l}" y="0" width="${width - pad.l - pad.r}" height="${height}" fill="transparent"/></svg>`;
      const svg = wrap.firstChild;
      const hair = svg.querySelector(".xhair");
      const hairLine = hair.querySelector("line");
      const hairCircles = [...hair.querySelectorAll("circle")];
      const move = (event) => {
        const rect = svg.getBoundingClientRect();
        if (!rect.width) return;
        const vx = ((event.clientX - rect.left) / rect.width) * width;
        const fraction = (vx - pad.l) / (width - pad.l - pad.r);
        const index = Math.max(0, Math.min(usable.length - 1, Math.round(fraction * (usable.length - 1))));
        const row = usable[index];
        const cx = x(index);
        hair.setAttribute("visibility", "visible");
        hairLine.setAttribute("x1", cx);
        hairLine.setAttribute("x2", cx);
        const rows = [];
        spec.keys.forEach((key, i) => {
          const circle = hairCircles[i];
          if (Number.isFinite(row[key])) {
            circle.setAttribute("cx", cx);
            circle.setAttribute("cy", y(row[key]));
            circle.setAttribute("visibility", "visible");
            if (!(spec.hideTipKeys || []).includes(key)) rows.push({ label: names[i], value: fmt(row[key], key), color: spec.colors[i] });
          } else {
            circle.setAttribute("visibility", "hidden");
          }
        });
        setHot(null);
        showTip(label(row, index), rows, event.clientX, event.clientY);
      };
      const leave = () => {
        hair.setAttribute("visibility", "hidden");
        hairCircles.forEach((circle) => circle.setAttribute("visibility", "hidden"));
        hideTip();
      };
      svg.addEventListener("pointermove", move);
      svg.addEventListener("pointerdown", (event) => { hideCrosshairs(); move(event); });
      svg.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") leave(); });
      return svg;
    }
    let vizSeq = 0;
    function svgText(value) {
      return String(value == null ? "" : value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }
    function shortWords(seconds) {
      const total = Math.round((seconds || 0) / 60);
      const hours = Math.floor(total / 60);
      const minutes = total % 60;
      if (hours >= 100) return hours + " t";
      if (hours && minutes) return hours + "t " + minutes + "m";
      if (hours) return hours + " t";
      return minutes + " min";
    }
    function legendStack(slices, total) {
      return h("div", { class: "legend legend-stack" }, slices.map((slice) => {
        const percent = total ? Math.round((slice.value / total) * 100) : 0;
        const item = h("span", { "data-tip": tipText(slice.label, [["Værdi", slice.display || nf1.format(slice.value)], ["Andel", percent + " %"]]) }, [
          h("i"),
          h("em", {}, [slice.label]),
          h("b", {}, [slice.display || percent + " %"]),
        ]);
        item.querySelector("i").style.background = slice.color;
        return item;
      }));
    }
    function donut(slices, spec = {}) {
      const rows = (slices || []).filter((slice) => slice && Number(slice.value) > 0);
      const total = rows.reduce((sum, slice) => sum + Number(slice.value), 0);
      if (!total) return h("p", { class: "sub" }, ["Ingen fordeling endnu."]);
      const size = spec.size || 176;
      const cx = size / 2;
      const cy = size / 2;
      const radius = spec.radius || 62;
      const thickness = spec.thickness || 16;
      const circ = 2 * Math.PI * radius;
      let cursor = 0;
      const arcs = rows.map((slice) => {
        const length = circ * (Number(slice.value) / total);
        const gap = rows.length > 1 ? Math.min(3.5, length * 0.22) : 0;
        const dash = Math.max(0.4, length - gap);
        const percent = Math.round((Number(slice.value) / total) * 1000) / 10;
        const tip = tipText(slice.label, [["Værdi", slice.display || nf1.format(slice.value)], ["Andel", nf1.format(percent) + " %"]].concat(slice.extra || []));
        const arc = `<circle cx="${cx}" cy="${cy}" r="${radius}" fill="none" stroke="${slice.color}" stroke-width="${thickness}" stroke-linecap="butt" stroke-dasharray="${dash.toFixed(2)} ${(circ - dash).toFixed(2)}" stroke-dashoffset="${(-cursor).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})" data-tip="${attr(tip)}"></circle>`;
        cursor += length;
        return arc;
      }).join("");
      const top = rows.slice().sort((a, b) => b.value - a.value)[0];
      const center = spec.center != null ? spec.center : Math.round((top.value / total) * 100) + "%";
      const caption = spec.caption != null ? spec.caption : top.label;
      const fontSize = String(center).length > 6 ? 20 : 30;
      const wrap = h("div");
      wrap.innerHTML = `<svg class="donut-svg${spec.legend === false ? " alone" : ""}" viewBox="0 0 ${size} ${size}" role="img">
        <circle cx="${cx}" cy="${cy}" r="${radius}" fill="none" stroke="rgba(255,255,255,.04)" stroke-width="${thickness}"/>
        ${arcs}
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" fill="#f6f2ea" font-family="Barlow Condensed, Arial Narrow, sans-serif" font-size="${fontSize}">${svgText(center)}</text>
        <text x="${cx}" y="${cy + 16}" text-anchor="middle" fill="#9aa3ae" font-family="Outfit, Segoe UI, sans-serif" font-size="11">${svgText(caption)}</text>
      </svg>`;
      const graphic = wrap.firstChild;
      if (spec.legend === false) return graphic;
      return h("div", { class: "viz" }, [graphic, legendStack(rows, total)]);
    }
    function bars(items, spec = {}) {
      const rows = (items || []).filter((item) => item && Number.isFinite(item.value));
      if (!rows.length) return h("p", { class: "sub" }, ["Ingen søjler endnu."]);
      const width = 760;
      const height = spec.height || 200;
      const pad = { l: 8, r: 8, t: 22, b: 28 };
      const values = rows.map((row) => row.value);
      const guides = (spec.guides || []).map((guide) => guide.value).filter((value) => Number.isFinite(value));
      let min = 0;
      let max = Math.max(1, ...values, ...guides);
      if (spec.auto) {
        const dataMin = Math.min(...values, ...guides);
        const dataMax = Math.max(...values, ...guides);
        const padValue = Math.max(4, (dataMax - dataMin) * 0.18);
        min = dataMin - padValue;
        max = dataMax + padValue;
      }
      const span = Math.max(1, max - min);
      const plotH = height - pad.t - pad.b;
      const baseline = height - pad.b;
      const yOf = (value) => baseline - ((value - min) / span) * plotH;
      const slot = (width - pad.l - pad.r) / rows.length;
      const barWidth = Math.max(4, Math.min(spec.bar || 22, slot * 0.62));
      const grads = [];
      const marks = rows.map((row, index) => {
        const gid = "bar" + (++vizSeq);
        const color = row.color || spec.color || "#fc4c02";
        grads.push(`<linearGradient id="${gid}" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="${color}" stop-opacity="0.45"/><stop offset="1" stop-color="${color}"/></linearGradient>`);
        const hgt = Math.max(0, ((row.value - min) / span) * plotH);
        const shown = row.value > 0 ? Math.max(hgt, 3) : 2;
        const x = pad.l + index * slot + (slot - barWidth) / 2;
        const y = row.value > 0 ? baseline - shown : baseline - 2;
        const showLabel = spec.every ? index % spec.every === 0 || index === rows.length - 1 : true;
        const label = showLabel ? `<text x="${(x + barWidth / 2).toFixed(1)}" y="${height - 8}" text-anchor="middle" font-size="10" fill="#6d7782">${svgText(row.label || "")}</text>` : "";
        const fill = row.value > 0 ? `url(#${gid})` : "rgba(255,255,255,.08)";
        const tip = row.tip || tipText(row.title || row.label || "", [[spec.valueName || "Værdi", spec.fmt ? spec.fmt(row.value) : nf1.format(row.value)]]);
        return `<g data-tip="${attr(tip)}"><rect class="hit" x="${(pad.l + index * slot).toFixed(1)}" y="${pad.t - 10}" width="${slot.toFixed(1)}" height="${(baseline - pad.t + 10).toFixed(1)}" rx="6"/><rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barWidth.toFixed(1)}" height="${shown.toFixed(1)}" rx="5" fill="${fill}"/></g>${label}`;
      }).join("");
      let guidesSvg = "";
      (spec.guides || []).forEach((guide) => {
        if (!Number.isFinite(guide.value)) return;
        const y = yOf(guide.value);
        guidesSvg += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${width - pad.r}" y2="${y.toFixed(1)}" stroke="${guide.color || "rgba(255,176,32,.8)"}" stroke-dasharray="4 4"/>`;
      });
      if (spec.average) {
        const avg = values.reduce((sum, value) => sum + value, 0) / values.length;
        if (avg > 0) {
          const y = yOf(avg);
          guidesSvg += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${width - pad.r}" y2="${y.toFixed(1)}" stroke="rgba(246,242,234,.38)" stroke-dasharray="4 4"/>`;
        }
      }
      const axisValue = spec.auto ? Math.max(...values) : max;
      const axis = spec.axis ? `<text x="2" y="14" font-size="11" fill="#6d7782">${svgText(spec.axis(axisValue))}</text>` : "";
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img"><defs>${grads.join("")}</defs><line x1="${pad.l}" y1="${baseline}" x2="${width - pad.r}" y2="${baseline}" stroke="rgba(246,242,234,.12)"/>${guidesSvg}${marks}${axis}</svg>`;
      return wrap.firstChild;
    }
    function hbars(items) {
      const rows = (items || []).filter((item) => item && Number.isFinite(item.value) && item.value > 0);
      if (!rows.length) return h("p", { class: "sub" }, ["Ingen søjler endnu."]);
      const width = 760;
      const rowH = 26;
      const gap = 12;
      const height = rows.length * (rowH + gap);
      const labelW = 132;
      const valueW = 78;
      const max = Math.max(...rows.map((row) => row.value));
      const inner = width - labelW - valueW - 12;
      const marks = rows.map((row, index) => {
        const y = index * (rowH + gap);
        const bar = Math.max(6, (row.value / max) * inner);
        const gid = "hbar" + (++vizSeq);
        const tip = row.tip || tipText(row.label, [["Værdi", row.display || nf1.format(row.value)]]);
        return `<linearGradient id="${gid}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${row.color}" stop-opacity="0.45"/><stop offset="1" stop-color="${row.color}"/></linearGradient>
          <g data-tip="${attr(tip)}"><rect class="hit" x="0" y="${y - 3}" width="${width}" height="${rowH + 4}" rx="8"/>
          <text x="0" y="${y + 17}" fill="#9aa3ae" font-size="12" font-family="Outfit, Segoe UI, sans-serif">${svgText(row.label)}</text>
          <rect class="bar" x="${labelW}" y="${y + 2}" width="${bar.toFixed(1)}" height="18" rx="9" fill="url(#${gid})"/>
          <text x="${width}" y="${y + 17}" text-anchor="end" fill="#f6f2ea" font-size="16" font-family="Barlow Condensed, Arial Narrow, sans-serif">${svgText(row.display || "")}</text></g>`;
      }).join("");
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img"><defs></defs>${marks}</svg>`;
      return wrap.firstChild;
    }
    // The snapshot may be hours old; "today" always follows the real date in Copenhagen.
    function cphToday() {
      return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Copenhagen", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
    }
    function liveDate(data) {
      if (!data || !data.date) return;
      const now = cphToday();
      if (now <= data.date) return;
      data.snapshotDate = data.snapshotDate || data.date; data.date = now;
      liveNext(data);
    }
    function liveNext(data) {
      if (!data || !data.snapshotDate) return;
      const now = data.date;
      const plan = data.plan;
      if (plan && plan.sessions) {
        const ranToday = (data.activities || []).some((a) => a.date === now && a.sport === "run");
        const nxt = plan.sessions.filter((x) => x.date >= now && ["Intervaller", "Tærskel", "Rolig", "Langtur", "Test", "Løb"].includes(x.type) && !(x.date === now && (ranToday || x.status === "completed" || x.status === "too_hard")))
          .sort((x, y) => x.date.localeCompare(y.date))[0];
        plan.next = nxt ? nxt.date : null;
      }
    }
    function isoDate(date) {
      return date.getFullYear() + "-" + String(date.getMonth() + 1).padStart(2, "0") + "-" + String(date.getDate()).padStart(2, "0");
    }
    function recentWeeks(activities, count) {
      const anchor = new Date((state.data.date || "2026-01-01") + "T12:00:00");
      const monday = new Date(anchor);
      monday.setDate(anchor.getDate() - ((anchor.getDay() + 6) % 7));
      const weeks = [];
      for (let index = count - 1; index >= 0; index -= 1) {
        const start = new Date(monday);
        start.setDate(monday.getDate() - index * 7);
        const end = new Date(start);
        end.setDate(start.getDate() + 7);
        const startIso = isoDate(start);
        const endIso = isoDate(end);
        let distance = 0;
        activities.forEach((activity) => {
          if (activity.date >= startIso && activity.date < endIso) distance += activity.distance || 0;
        });
        weeks.push({
          label: start.getDate() + "." + (start.getMonth() + 1),
          value: distance / 1000,
          color: index === 0 ? "#fc4c02" : "#49c2ff",
          title: "Uge fra " + longDate(startIso),
        });
      }
      return weeks;
    }
    const SPORT_COLOR = { run: "#fc4c02", ride: "#49c2ff", gym: "#8d7cff", walk: "#2ed9c3", swim: "#3ee08f", other: "#8ea0b5" };
    function sportDonut(activities) {
      const buckets = new Map();
      activities.forEach((activity) => {
        const label = activity.sportLabel || "Andet";
        const current = buckets.get(label) || { label, value: 0, color: SPORT_COLOR[activity.sport] || "#8ea0b5" };
        current.value += activity.relativeEffort || 0;
        buckets.set(label, current);
      });
      return donut([...buckets.values()].sort((a, b) => b.value - a.value).map((slice) => ({
        label: slice.label,
        value: slice.value,
        color: slice.color,
        display: nf.format(Math.round(slice.value)),
      })));
    }
    function stressLabel(value) {
      if (value == null) return "–";
      if (value < 26) return "Rest";
      if (value < 51) return "Lav";
      if (value < 76) return "Middel";
      return "Høj";
    }
    function formClass(label) {
      if (label === "Frisk" || label === "Oplagt") return "good";
      if (label === "Slidt") return "bad";
      return "warn-text";
    }

    function raceCountdownCard(data) {
      const readiness = data.raceReadiness;
      if (!readiness) return null;
      const countdown = (event) => event.daysLeft < 0 ? "Afholdt" : event.daysLeft === 0 ? "I dag" : event.daysLeft + " dage";
      const prediction = readiness.prediction;
      return h("section", { class: "stats" }, [
        ...readiness.events.map((event) => plainStat(event.name || event.label, countdown(event), longDate(event.date) + (event.goal ? " · Mål: " + event.goal : ""))),
        (() => {
          const goalSeconds = readiness.goalSeconds || 1200;
          const primary = ((data.goals || []).find((g) => g.primary)) || data.goal || {};
          const grok = latestGrok({ goalSeconds });
          const garmin = primary.predicted && primary.predicted.seconds;
          const seconds = grok ? grok.seconds : garmin;
          const split = prediction ? " · splits: " + clock(prediction.seconds) : "";
          return plainStat(grok ? "Grok 5 km-forudsigelse" : "Garmin 5 km-forudsigelse", seconds ? clock(seconds) : "–",
            seconds ? (seconds <= goalSeconds ? "På rette spor" : "Bag målet") + " mod " + clock(goalSeconds) + split : "Ingen forudsigelse");
        })(),
      ]);
    }

    const GPS_ERROR_IDS = new Set([17611460241]);
    function escXml(text) {
      return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    }
    function monthPaceChart(monthly, goal, todayIso) {
      // One point per month (fastest valid split), last 12 months, smooth line, goal line and PR marker.
      const end = todayIso ? new Date(todayIso + "T12:00:00") : new Date();
      const months = [];
      for (let i = 11; i >= 0; i--) {
        const d = new Date(end.getFullYear(), end.getMonth() - i, 15);
        months.push(d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0"));
      }
      const meters = goal.distance === "1k" ? 1000 : goal.distance === "1mi" ? 1609.34 : goal.distance === "5k" ? 5000 : goal.distance === "10k" ? 10000 : 1000;
      const floorPace = 175;  // faster than 2:55/km is treated as a GPS error
      const valid = monthly.filter((row) => months.includes(row.month) && !GPS_ERROR_IDS.has(Number(row.activityId))
        && Number.isFinite(row.seconds) && row.seconds / (meters / 1000) >= floorPace);
      const byMonth = new Map(valid.map((row) => [row.month, row]));
      const points = months.map((month, index) => ({ month, index, row: byMonth.get(month) || null })).filter((p) => p.row);
      if (points.length < 3) {
        return h("div", { class: "chart-empty" }, [h("strong", {}, ["For lidt data"]), h("p", { class: "sub" }, ["Der skal mindst 3 måneder med gyldige " + (goal.distanceLabel || "") + "-splits for at vise kurven."])]);
      }
      const W = 360, H = 220, pad = { l: 42, r: 12, t: 14, b: 26 };
      const perKm = (row) => row.seconds / (meters / 1000);
      const values = points.map((p) => p.row.seconds);
      let lo = goal.distance === "1k" ? 175 : Math.min(goal.goalSeconds, ...values) * 0.97;
      let hi = goal.distance === "1k" ? 240 : Math.max(...values) * 1.03;
      lo = Math.min(lo, goal.goalSeconds - 5, ...values);
      hi = Math.max(hi, ...values);
      const x = (index) => pad.l + (index / 11) * (W - pad.l - pad.r);
      const y = (value) => pad.t + ((value - lo) / (hi - lo)) * (H - pad.t - pad.b);  // faster = higher on chart
      const pts = points.map((p) => [x(p.index), y(p.row.seconds)]);
      let d = "M" + pts[0][0].toFixed(1) + "," + pts[0][1].toFixed(1);
      for (let i = 0; i < pts.length - 1; i++) {
        const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
        const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
        const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
        d += " C" + c1.map((v) => v.toFixed(1)).join(",") + " " + c2.map((v) => v.toFixed(1)).join(",") + " " + p2[0].toFixed(1) + "," + p2[1].toFixed(1);
      }
      const ticks = [];
      const step = goal.distance === "1k" ? 15 : Math.max(5, Math.round((hi - lo) / 4 / 5) * 5);
      for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
      const monthName = (month) => new Intl.DateTimeFormat("da-DK", { month: "short" }).format(new Date(month + "-15T12:00:00")).replace(".", "");
      const fmtDate = (iso) => new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short", year: "numeric" }).format(new Date(iso + "T12:00:00"));
      const pr = goal.best && goal.best.seconds ? goal.best : null;
      const prMonth = pr && pr.date ? pr.date.slice(0, 7) : null;
      const prIndex = prMonth ? months.indexOf(prMonth) : -1;
      let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" class="pace-chart" role="img" aria-label="Bedste ' + escXml(goal.distanceLabel) + ' pr. måned">';
      svg += '<defs><linearGradient id="pcfill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#fc4c02" stop-opacity="0.28"/><stop offset="1" stop-color="#fc4c02" stop-opacity="0"/></linearGradient>'
        + '<filter id="pcglow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="2.4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>';
      ticks.forEach((v) => {
        svg += '<line x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + y(v).toFixed(1) + '" y2="' + y(v).toFixed(1) + '" stroke="rgba(255,255,255,0.07)"/>';
        svg += '<text x="' + (pad.l - 6) + '" y="' + (y(v) + 3.5).toFixed(1) + '" text-anchor="end" class="pc-axis">' + escXml(clock(v)) + '</text>';
      });
      months.forEach((month, index) => {
        if (index % 2 === 1 && W < 500) return;
        svg += '<text x="' + x(index).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" class="pc-axis">' + escXml(monthName(month)) + '</text>';
      });
      const gy = y(goal.goalSeconds).toFixed(1);
      svg += '<line x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + gy + '" y2="' + gy + '" stroke="#3ee08f" stroke-width="1.4" stroke-dasharray="5 4"/>';
      svg += '<text x="' + (W - pad.r) + '" y="' + (Number(gy) - 5) + '" text-anchor="end" class="pc-goal">Mål ' + escXml(clock(goal.goalSeconds)) + '</text>';
      const area = d + " L" + pts[pts.length - 1][0].toFixed(1) + "," + (H - pad.b) + " L" + pts[0][0].toFixed(1) + "," + (H - pad.b) + " Z";
      svg += '<path d="' + area + '" fill="url(#pcfill)"/>';
      svg += '<path d="' + d + '" fill="none" stroke="#fc4c02" stroke-width="2.6" stroke-linecap="round" filter="url(#pcglow)"/>';
      points.forEach((p, i) => {
        const row = p.row;
        const tip = tipText(monthName(p.month) + " " + p.month.slice(0, 4), [["Tid", clock(row.seconds)], ["Pace", pace(perKm(row)) + " /km"], ["Aktivitet", row.name || "–"], ["Dato", fmtDate(row.date)]]);
        svg += '<g data-tip="' + escXml(tip) + '"><circle cx="' + pts[i][0].toFixed(1) + '" cy="' + pts[i][1].toFixed(1) + '" r="14" fill="transparent"/><circle cx="' + pts[i][0].toFixed(1) + '" cy="' + pts[i][1].toFixed(1) + '" r="3.6" fill="#0c0e12" stroke="#fc4c02" stroke-width="2"/></g>';
      });
      if (pr && prIndex >= 0) {
        const px = x(prIndex), py = y(pr.seconds);
        const tip = tipText("PR " + clock(pr.seconds), [["Dato", fmtDate(pr.date)], ["Aktivitet", pr.name || "–"]]);
        svg += '<g data-tip="' + escXml(tip) + '"><circle cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="14" fill="transparent"/><circle cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="6" fill="#ffb020" stroke="#0c0e12" stroke-width="2"/>'
          + '<text x="' + (px - 9).toFixed(1) + '" y="' + (py - 9).toFixed(1) + '" text-anchor="end" class="pc-pr">PR ' + escXml(clock(pr.seconds)) + '</text></g>';
      }
      svg += "</svg>";
      const box = h("div", { class: "pace-chart-box" });
      box.innerHTML = svg;
      return box;
    }
    function grokSeries() {
      // Backfilled points plus the prediction5k carried by each run analysis (an analysis wins on its date).
      const byDate = new Map();
      (state.grokSeed || []).forEach((row) => row && row.date && byDate.set(row.date, Object.assign({ source: "Startserie" }, row)));
      Object.values(state.analyses || {}).forEach((item) => {
        const p = item && item.prediction5k;
        if (p && Number.isFinite(p.seconds)) byDate.set(p.date || item.date, Object.assign({ source: item.name || "Analyse" }, p, { date: p.date || item.date }));
      });
      return [...byDate.values()].filter((row) => Number.isFinite(row.seconds)).sort((a, b) => a.date.localeCompare(b.date));
    }
    function latestGrok(goal) {
      const rows = grokSeries();
      const last = rows[rows.length - 1];
      if (!last) return null;
      return { seconds: last.seconds, pace: last.seconds / 5, gap: last.seconds - goal.goalSeconds, gapPace: (last.seconds - goal.goalSeconds) / 5, date: last.date, low: last.low, high: last.high, rationale: last.rationale };
    }
    function smoothPath(pts) {
      if (!pts.length) return "";
      let d = "M" + pts[0][0].toFixed(1) + "," + pts[0][1].toFixed(1);
      for (let i = 0; i < pts.length - 1; i++) {
        const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
        const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
        const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
        d += " C" + c1.map((v) => v.toFixed(1)).join(",") + " " + c2.map((v) => v.toFixed(1)).join(",") + " " + p2[0].toFixed(1) + "," + p2[1].toFixed(1);
      }
      return d;
    }
    function fiveKChart(data, goal, series) {
      const wrap = h("div", { class: "fk-wrap" });
      const range = state.fkRange || "all";
      const grok = grokSeries();
      const endIso = goal.goalDate || "2099-01-01";
      const todayIso = data.date || isoDate(new Date());
      const firstIso = [series[0] && series[0].date, grok[0] && grok[0].date].filter(Boolean).sort()[0] || todayIso;
      const back = { all: null, "6m": 182, "3m": 91 }[range];
      const startIso = back ? isoDate(new Date(Date.parse(todayIso + "T12:00:00") - back * 864e5)) : firstIso;
      const inRange = (row) => row.date >= startIso && row.date <= endIso;
      const rows = series.filter(inRange), gr = grok.filter(inRange);
      const latestG = grok[grok.length - 1];
      const latestP = [...series].reverse().find((row) => Number.isFinite(row.predicted));
      const best = goal.best && goal.best.seconds;
      const chip = (color, label, value, dash) => h("span", { class: "fk-chip" }, [h("i", { style: "background:" + color + (dash ? ";height:0;border-top:2px dashed " + color + ";background:none" : "") }), label, value ? h("b", {}, [value]) : null]);
      wrap.append(h("div", { class: "fk-legend" }, [
        chip("#49c2ff", "Garmin", latestP ? clock(latestP.predicted) : null),
        chip("#ff4fa3", "Grok", latestG ? clock(latestG.seconds) : null),
        chip("#fc4c02", "Bedste", best ? clock(best) : null),
        chip("rgba(252,76,2,0.55)", "5 km-splits"),
        chip("#3ee08f", "Mål", clock(goal.goalSeconds), true),
      ]));
      const toggle = h("div", { class: "bl-range", role: "group", "aria-label": "Periode" }, [["all", "Alt"], ["6m", "6 mdr"], ["3m", "3 mdr"]].map(([key, label]) => {
        const btn = h("button", { type: "button", class: "bl-range-btn" + (range === key ? " active" : ""), "aria-pressed": String(range === key) }, [label]);
        btn.addEventListener("click", () => { state.fkRange = key; render(); });
        return btn;
      }));
      wrap.append(toggle);
      if (rows.length + gr.length < 2) {
        wrap.append(h("div", { class: "chart-empty" }, [h("strong", {}, ["For lidt data"])]));
        return wrap;
      }
      const W = 720, H = 300, pad = { l: 50, r: 16, t: 18, b: 28 };
      const t0 = Date.parse(startIso + "T12:00:00"), t1 = Date.parse(endIso + "T12:00:00");
      const x = (iso) => pad.l + ((Date.parse(iso + "T12:00:00") - t0) / (t1 - t0)) * (W - pad.l - pad.r);
      const lo = 1005, hi = 1230;  // 16:45–20:30
      const clampV = (v) => Math.max(lo, Math.min(hi, v));
      const y = (v) => pad.t + ((clampV(v) - lo) / (hi - lo)) * (H - pad.t - pad.b);  // faster = higher
      const fmtDate = (iso) => new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short", year: "numeric" }).format(new Date(iso + "T12:00:00"));
      let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" class="pace-chart fk-chart" role="img" aria-label="5 km over tid">';
      svg += '<defs><linearGradient id="fkfill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#49c2ff" stop-opacity="0.22"/><stop offset="1" stop-color="#49c2ff" stop-opacity="0"/></linearGradient>'
        + '<filter id="fkglow" x="-10%" y="-30%" width="120%" height="160%"><feGaussianBlur stdDeviation="2.6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>';
      for (let v = 1020; v <= hi; v += 30) {
        svg += '<line x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + y(v).toFixed(1) + '" y2="' + y(v).toFixed(1) + '" stroke="rgba(255,255,255,0.06)"/>';
        svg += '<text x="' + (pad.l - 7) + '" y="' + (y(v) + 4).toFixed(1) + '" text-anchor="end" class="pc-axis">' + escXml(clock(v)) + '</text>';
      }
      svg += '<text x="6" y="' + (pad.t - 6) + '" class="pc-axis">↑ hurtigere</text>';
      // month labels
      const startD = new Date(t0), endD = new Date(t1);
      const monthsAll = [];
      for (let d = new Date(startD.getFullYear(), startD.getMonth() + (startD.getDate() > 1 ? 1 : 0), 1); d <= endD; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) monthsAll.push(d);
      const every = monthsAll.length > 10 ? 2 : 1;
      monthsAll.forEach((d, i) => {
        const iso = isoDate(d);
        const mx = x(iso);
        svg += '<line x1="' + mx.toFixed(1) + '" x2="' + mx.toFixed(1) + '" y1="' + pad.t + '" y2="' + (H - pad.b) + '" stroke="rgba(255,255,255,0.035)"/>';
        if (i % every === 0) svg += '<text x="' + (mx + 3).toFixed(1) + '" y="' + (H - 9) + '" class="pc-axis">' + escXml(new Intl.DateTimeFormat("da-DK", { month: "short" }).format(d).replace(".", "")) + '</text>';
      });
      // test + race markers
      const testIso = (((data.plan && data.plan.milestones) || []).find((m) => /test/i.test(m.title || "") && m.date >= todayIso) || {}).date || "2026-11-21";
      [[testIso, "Test"], [endIso, "Løb"]].forEach(([iso, label], k) => {
        if (iso < startIso || iso > endIso) return;
        const mx = x(iso);
        svg += '<line x1="' + mx.toFixed(1) + '" x2="' + mx.toFixed(1) + '" y1="' + pad.t + '" y2="' + (H - pad.b) + '" stroke="rgba(255,255,255,0.35)" stroke-dasharray="2 3"/>';
        svg += '<text x="' + (mx - 4).toFixed(1) + '" y="' + (pad.t + 10 + k * 13) + '" text-anchor="end" class="pc-axis" style="fill:#e8ecf1">' + label + ' ' + escXml(shortDate(iso)) + '</text>';
      });
      // today
      if (todayIso >= startIso) svg += '<line x1="' + x(todayIso).toFixed(1) + '" x2="' + x(todayIso).toFixed(1) + '" y1="' + pad.t + '" y2="' + (H - pad.b) + '" stroke="rgba(252,76,2,0.25)"/>';
      // goal
      const gy = y(goal.goalSeconds).toFixed(1);
      svg += '<line x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + gy + '" y2="' + gy + '" stroke="#3ee08f" stroke-width="1.4" stroke-dasharray="6 4"/>';
      svg += '<text x="' + (pad.l + 4) + '" y="' + (Number(gy) - 5) + '" class="pc-goal">Mål ' + escXml(clock(goal.goalSeconds)) + '</text>';
      // Garmin prediction: smooth line + gradient fill
      const pRows = rows.filter((row) => Number.isFinite(row.predicted));
      if (pRows.length > 1) {
        const pts = pRows.map((row) => [x(row.date), y(row.predicted)]);
        const dP = smoothPath(pts);
        svg += '<path d="' + dP + ' L' + pts[pts.length - 1][0].toFixed(1) + ',' + (H - pad.b) + ' L' + pts[0][0].toFixed(1) + ',' + (H - pad.b) + ' Z" fill="url(#fkfill)"/>';
        svg += '<path d="' + dP + '" fill="none" stroke="#49c2ff" stroke-width="2.2" stroke-linecap="round"/>';
      }
      // splits
      rows.filter((row) => Number.isFinite(row.effort) && row.effort <= hi).forEach((row) => {
        svg += '<circle cx="' + x(row.date).toFixed(1) + '" cy="' + y(row.effort).toFixed(1) + '" r="2.6" fill="rgba(252,76,2,0.45)"/>';
      });
      // best to date: step line
      const bRows = rows.filter((row) => Number.isFinite(row.best));
      if (bRows.length) {
        let dB = "M" + x(bRows[0].date).toFixed(1) + "," + y(bRows[0].best).toFixed(1);
        bRows.forEach((row, i) => { if (i) dB += " H" + x(row.date).toFixed(1) + " V" + y(row.best).toFixed(1); });
        dB += " H" + x(todayIso < endIso ? todayIso : endIso).toFixed(1);
        svg += '<path d="' + dB + '" fill="none" stroke="#fc4c02" stroke-width="2" stroke-linejoin="round"/>';
      }
      // Grok: range band + neon line
      if (gr.length) {
        const top = gr.map((row) => [x(row.date), y(row.low)]);
        const bottom = gr.map((row) => [x(row.date), y(row.high)]).reverse();
        if (gr.length > 1) {
          svg += '<path d="' + smoothPath(top) + ' L' + smoothPath(bottom).slice(1) + ' Z" fill="rgba(255,79,163,0.14)"/>';
          svg += '<path d="' + smoothPath(gr.map((row) => [x(row.date), y(row.seconds)])) + '" fill="none" stroke="#ff4fa3" stroke-width="2.6" stroke-linecap="round" filter="url(#fkglow)"/>';
        }
        const last = gr[gr.length - 1];
        svg += '<circle cx="' + x(last.date).toFixed(1) + '" cy="' + y(last.seconds).toFixed(1) + '" r="4.5" fill="#0c0e12" stroke="#ff4fa3" stroke-width="2.4"/>';
      }
      // hover columns: one per date with all series
      const dates = [...new Set(rows.map((row) => row.date).concat(gr.map((row) => row.date)))].sort();
      const byDate = new Map(rows.map((row) => [row.date, row]));
      const grBy = new Map(gr.map((row) => [row.date, row]));
      dates.forEach((iso, i) => {
        const left = i ? (x(dates[i - 1]) + x(iso)) / 2 : pad.l;
        const right = i < dates.length - 1 ? (x(iso) + x(dates[i + 1])) / 2 : x(iso) + 6;
        const row = byDate.get(iso) || {}, g = grBy.get(iso);
        const lines = [];
        if (Number.isFinite(row.predicted)) lines.push(["Garmin", clock(row.predicted)]);
        if (g) lines.push(["Grok", clock(g.seconds) + (Number.isFinite(g.low) ? " (" + clock(g.low) + "–" + clock(g.high) + ")" : "")]);
        if (Number.isFinite(row.best)) lines.push(["Bedste til dato", clock(row.best)]);
        if (Number.isFinite(row.effort)) lines.push(["5 km-split", clock(row.effort)]);
        lines.push(["Mål", clock(goal.goalSeconds)]);
        if (g && g.rationale) lines.push(["Grok", g.rationale.slice(0, 160)]);
        svg += '<rect x="' + left.toFixed(1) + '" y="' + pad.t + '" width="' + Math.max(1, right - left).toFixed(1) + '" height="' + (H - pad.t - pad.b) + '" fill="transparent" data-tip="' + escXml(tipText(fmtDate(iso), lines)) + '"/>';
      });
      svg += "</svg>";
      const box = h("div", { class: "pace-chart-box" });
      box.innerHTML = svg;
      wrap.append(box);
      if (latestG && latestG.rationale) wrap.append(h("p", { class: "sub fk-why" }, [h("b", { style: "color:#ff4fa3" }, ["Grok " + clock(latestG.seconds) + ": "]), latestG.rationale]));
      return wrap;
    }
    function weekStrip(data) {
      const week = data.week;
      if (!week) return null;
      const target = goalMeters();
      const done = week.distance || 0;
      const left = Math.max(0, target - done);
      const fmt = (meters) => nf1.format(meters / 1000);
      const bar = h("div", { class: "ws-bar" }, [h("span")]);
      bar.firstChild.style.width = Math.min(100, target ? (done / target) * 100 : 0) + "%";
      const strip = h("button", { type: "button", class: "week-strip", "aria-label": "Ugemål – åbn Plan & mål" }, [
        h("div", { class: "ws-text" }, ["Uge: " + fmt(done) + " / " + Math.round(target / 1000) + " km · " + (left ? fmt(left) + " km tilbage" : "mål nået")]),
        bar,
      ]);
      strip.addEventListener("click", () => { location.hash = "#weekgoal"; });
      return strip;
    }
    function foldTable(label, content) {
      // Long data tables: collapsed by default into a button row; expands into a scrollable box.
      return h("details", { class: "data-fold" }, [
        h("summary", {}, [h("span", {}, [label]), h("span", { class: "fold-chev", "aria-hidden": "true" }, ["▸"])]),
        h("div", { class: "fold-scroll" }, [content]),
      ]);
    }
    function monotonePath(pts) {
      const n = pts.length; if (n < 2) return pts.length ? `M${pts[0][0]} ${pts[0][1]}` : "";
      const dx = [], m = [], t = [];
      for (let i = 0; i < n - 1; i++) { dx.push(pts[i + 1][0] - pts[i][0]); m.push((pts[i + 1][1] - pts[i][1]) / dx[i]); }
      t.push(m[0]); for (let i = 1; i < n - 1; i++) t.push(m[i - 1] * m[i] <= 0 ? 0 : (m[i - 1] + m[i]) / 2); t.push(m[n - 2]);
      for (let i = 0; i < n - 1; i++) { if (m[i] === 0) { t[i] = t[i + 1] = 0; continue; } const a = t[i] / m[i], b = t[i + 1] / m[i], q = a * a + b * b; if (q > 9) { const k = 3 / Math.sqrt(q); t[i] = k * a * m[i]; t[i + 1] = k * b * m[i]; } }
      let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
      for (let i = 0; i < n - 1; i++) { const h3 = dx[i] / 3; d += ` C${(pts[i][0] + h3).toFixed(1)} ${(pts[i][1] + t[i] * h3).toFixed(1)} ${(pts[i + 1][0] - h3).toFixed(1)} ${(pts[i + 1][1] - t[i + 1] * h3).toFixed(1)} ${pts[i + 1][0].toFixed(1)} ${pts[i + 1][1].toFixed(1)}`; }
      return d;
    }
    function weeklyVolumeCard(data) {
      const ry = data.runYear;
      const year = String(data.date || "").slice(0, 4);
      if (!ry || !ry.weeks || !ry.weeks.length || String(ry.year) !== year) return null;
      const weeks = ry.weeks;
      const cur = weeks[weeks.length - 1];
      const totSec = weeks.reduce((t, w) => t + (w.sec || 0), 0);
      const goalKm = Math.round(goalMeters() / 1000);
      const W = 360, H = 140, pl = 6, pr = 32, pt = 16, pb = 20;
      const peakKm = Math.max(...weeks.map((w) => w.km));
      const max = Math.max(80, Math.ceil(Math.max(peakKm, goalKm) / 40) * 40);
      const x = (i) => pl + (weeks.length > 1 ? i / (weeks.length - 1) : 0) * (W - pl - pr);
      const y = (v) => pt + (1 - v / max) * (H - pt - pb);
      const pts = weeks.map((w, i) => [x(i), y(w.km)]);
      const line = monotonePath(pts);
      const area = line + ` L${x(weeks.length - 1).toFixed(1)} ${y(0)} L${x(0)} ${y(0)} Z`;
      let grid = "";
      for (let v = 0; v <= max; v += 40) grid += `<line x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(244,239,230,.07)"/><text x="${W - pr + 4}" y="${y(v) + 3}" fill="#6d7782" font-size="9" font-family="Outfit, sans-serif">${v} km</text>`;
      const goalLine = goalKm ? `<line x1="${pl}" x2="${W - pr}" y1="${y(goalKm)}" y2="${y(goalKm)}" stroke="#3ee08f" stroke-opacity=".7" stroke-dasharray="4 4"/><text x="${pl + 2}" y="${y(goalKm) - 3}" fill="#3ee08f" font-size="9" font-family="Outfit, sans-serif">Ugemål ${goalKm} km</text>` : "";
      const MONTHS = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
      let lastM = -1, labels = "";
      weeks.forEach((w, i) => { const d = new Date(w.from + "T12:00:00"); d.setDate(d.getDate() + 3); const m = d.getMonth(); if (m !== lastM && String(d.getFullYear()) === year) { lastM = m; labels += `<text x="${x(i)}" y="${H - 5}" fill="#6d7782" font-size="9" font-family="Outfit, sans-serif">${MONTHS[m]}</text>`; } });
      const pi = weeks.findIndex((w) => w.km === peakKm);
      const dots = weeks.map((w, i) => { const tip = tipText("Uge " + shortDate(w.from), [["Distance", nf1.format(w.km) + " km"], ["Tid", Math.floor(w.sec / 3600) + "t " + Math.round(w.sec % 3600 / 60) + "m"], ["Stigning", Math.round(w.up) + " m"]]);
        return `<g data-tip="${attr(tip)}"><circle cx="${x(i).toFixed(1)}" cy="${y(w.km).toFixed(1)}" r="7" fill="transparent"/><circle cx="${x(i).toFixed(1)}" cy="${y(w.km).toFixed(1)}" r="1.8" fill="#fc4c02"/></g>`; }).join("");
      const peakLbl = `<circle cx="${x(pi)}" cy="${y(peakKm)}" r="3" fill="#ffd27a"/><text x="${Math.min(x(pi), W - pr - 30)}" y="${y(peakKm) - 6}" text-anchor="middle" fill="#ffd27a" font-size="10" font-weight="700" font-family="Outfit, sans-serif">${nf1.format(peakKm)} km</text>`;
      const ci = weeks.length - 1;
      const svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img"><defs><linearGradient id="wvg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fc4c02" stop-opacity=".38"/><stop offset="1" stop-color="#fc4c02" stop-opacity="0"/></linearGradient></defs>${grid}${goalLine}<path d="${area}" fill="url(#wvg)"/><path d="${line}" fill="none" stroke="#ff6a1a" stroke-width="2" style="filter:drop-shadow(0 0 4px rgba(252,76,2,.7))"/>${dots}${peakLbl}<line x1="${x(ci)}" x2="${x(ci)}" y1="${pt}" y2="${y(0)}" stroke="rgba(255,106,26,.55)" stroke-dasharray="2 3"/><circle cx="${x(ci)}" cy="${y(cur.km)}" r="4.5" fill="#ffb27a" stroke="#fc4c02" stroke-width="2" style="filter:drop-shadow(0 0 6px #fc4c02);pointer-events:none"/>${labels}</svg>`;
      const box = h("div"); box.innerHTML = svg;
      const stat = (label, value) => h("div", { class: "wv-stat" }, [h("span", {}, [label]), h("b", {}, [value])]);
      const hm = (sec) => { const m = Math.round(sec / 60); return Math.floor(m / 60) + "t " + (m % 60) + "m"; };
      const av = h("div", { class: "pf-avatar" }, [h("span", {}, ["AI"])]);
      const avSrc = STATIC_MODE ? state.photoUrls.avatar : "/static/avatar.webp";
      const img = h("img", { alt: "", src: avSrc || "" }); img.onerror = () => img.remove(); if (avSrc) av.prepend(img);
      const today = new Date(data.date + "T12:00:00");
      const race = [["2099-01-01", "5 km"], ["2099-06-01", "Milano"]].map(([d, n]) => [Math.round((new Date(d + "T12:00:00") - today) / 864e5), n]).find(([days]) => days >= 0);
      const pill = (t) => h("span", { class: "pf-pill" }, [t]);
      const profile = h("div", { class: "pf-head" }, [av, h("div", { class: "pf-main" }, [h("strong", {}, ["Dit navn"]),
        h("p", { class: "pf-label" }, ["Løb i " + year]), h("div", { class: "pf-pills" }, [pill(nf.format(Math.round(ry.ytdKm)) + " km"), pill(ry.runs + " løb"), pill(Math.round(totSec / 3600) + " timer")])]),
      ]);
      const target = goalMeters(), done = (data.week && data.week.distance) || 0;
      const wbar = h("div", { class: "ws-bar" }, [h("span")]); wbar.firstChild.style.width = Math.min(100, target ? done / target * 100 : 0) + "%";
      const left = Math.max(0, target - done);
      return h("article", { class: "card wv-card" }, [
        profile,
        h("div", { class: "wv-head" }, [h("h2", {}, ["Denne uge"]), h("span", { class: "sub" }, [nf1.format(done / 1000) + " / " + Math.round(target / 1000) + " km" + (left ? " · " + nf1.format(left / 1000) + " tilbage" : " · mål nået")])]),
        wbar,
        h("div", { class: "wv-stats" }, [stat("Distance", nf1.format(cur.km) + " km"), stat("Tid", hm(cur.sec)), stat("Samlet stigning", Math.round(cur.up) + " m")]),
        box.firstChild,
      ]);
    }
    function renderToday(data) {
      // I dag shows only: today's session + activity, one compact readiness card, one countdown row, folded sleep/performance.
      const root = h("div");
      const wv = weeklyVolumeCard(data);
      if (wv) root.append(wv);
      else { const strip = weekStrip(data); if (strip) root.append(strip); }
      const planToday = todayPlanCard(data);
      if (planToday) root.append(planToday);
      const todays = data.activities.filter((activity) => activity.date === data.date);
      if (todays.length) {
        root.append(h("div", { class: "section-head" }, [h("h2", {}, ["Dagens aktivitet"])]));
        todays.forEach((activity) => root.append(feedItem(activity)));
      }
      root.append(readyCard(data));
      const rest = restDayLine(data);
      if (rest) root.append(rest);
      const countdown = countdownRow(data);
      if (countdown) root.append(countdown);
      const sleepPerformance = sleepPerformanceCard(data);
      if (sleepPerformance) root.append(sleepPerformance);
      return root;
    }
    // Hviledags-tjek: after a hard day, a discreet line about tomorrow, from real Garmin data.
    function restDayLine(data) {
      const HARD = ["TEMPO", "LACTATE_THRESHOLD", "THRESHOLD", "VO2MAX", "ANAEROBIC_CAPACITY", "SPEED"];
      const today = data.today || {};
      const runs = ((data.runYear || {}).list || []).filter((run) => run.date === data.date);
      const hardRun = runs.some((run) => HARD.includes(String(run.te || "").toUpperCase()));
      const acwr = (today.training || {}).acwr;
      const ready = (today.readiness || {}).score;
      let why = null;
      if (hardRun) why = "Efter dagens hårde pas";
      else if (acwr != null && acwr > 1.5) why = "Belastningen er høj (" + String(acwr).replace(".", ",") + " i forhold til normalt)";
      else if (ready != null && ready < 25) why = "Readiness er meget lav (" + Math.round(ready) + ")";
      if (!why) return null;
      const d = new Date(data.date + "T12:00:00"); d.setDate(d.getDate() + 1);
      const iso = d.toISOString().slice(0, 10);
      const next = planSessionOn(data, iso);
      const calm = next && !next.hard;
      const text = calm
        ? why + ": i morgen står der " + String(next.title || "").replace(/^[^A-Za-zÆØÅæøå0-9]+/, "") + " i planen, og det passer godt. Hold pulsen på 150 til 155 og ca. 5:00/km eller langsommere."
        : why + ": gør i morgen rolig, med puls 150 til 155 og ca. 5:00/km eller langsommere.";
      return h("p", { class: "sub rest-line" }, [text]);
    }
    function readyCard(data) {
      const today = data.today || {};
      const reco = today.recommendation;
      const todayPlan = planSessionOn(data, data.date);
      const done = todayPlan && todaySessionDone(data, todayPlan);
      const advice = done ? "Dagens pas er gennemført. Fokus nu: restitution, mad og søvn." : reco ? reco.advice : null;
      const level = reco ? reco.level : "green";
      const sleep = today.sleep || {};
      const readiness = today.readiness || {};
      const chip = (label, value, unit) => h("span", { class: "rc-chip" }, [h("span", {}, [label]), h("b", {}, [value == null ? "–" : String(Math.round(value)) + (unit || "")])]);
      return h("section", { class: "card ready-card " + level }, [
        h("div", { class: "rc-head" }, [h("span", { class: "dot" }), h("h2", {}, ["Klar til i dag?"])]),
        advice ? h("p", { class: "rc-advice" }, [advice]) : null,
        todayPlan && !done && reco && todayPlan.hard && reco.level !== "green"
          ? h("p", { class: "sub" }, ["I dag i planen: " + todayPlan.title + " – overvej at bytte med en rolig dag."]) : null,
        h("div", { class: "rc-chips" }, [
          chip("Søvn", sleep.score),
          chip("Readiness", readiness.score),
          chip("HRV", today.hrv && today.hrv.lastNight, " ms"),
          chip("Body Battery", today.bodyBatteryHigh ?? today.bodyBattery),
        ]),
      ]);
    }
    function countdownRow(data) {
      const readiness = data.raceReadiness;
      if (!readiness) return null;
      const items = (readiness.events || []).filter((event) => event.daysLeft >= 0).map((event) =>
        h("span", { class: "cd-item" + (event.later ? " later" : ""), title: event.goal || "" }, [h("span", {}, [event.later ? "Milano" : event.label]), h("b", {}, [event.daysLeft === 0 ? "I dag" : event.daysLeft + " d"])]));
      // Same 5 km prediction as Plan & mål: latest Grok prediction, else Garmin's race predictor.
      const goalSeconds = readiness.goalSeconds || 1200;
      const primary = ((data.goals || []).find((g) => g.primary)) || data.goal || {};
      const grok = latestGrok({ goalSeconds });
      const garmin = primary.predicted && primary.predicted.seconds;
      const seconds = grok ? grok.seconds : garmin;
      items.push(h("span", { class: "cd-item " + (seconds && seconds <= goalSeconds ? "good" : ""), title: grok ? "Grok-forudsigelse" : "Garmin-forudsigelse" }, [
        h("span", {}, [grok ? "Grok 5 km" : "Garmin 5 km"]), h("b", {}, [seconds ? clock(seconds) : "–"])]));
      const row = h("button", { type: "button", class: "countdown-row", "aria-label": "Åbn Plan & mål" }, items);
      row.addEventListener("click", () => { location.hash = "#goal"; });
      return row;
    }
    function renderDaily(data) {
      const today = data.today;
      const sleep = today.sleep || {};
      const intensity = (today.moderateMinutes || 0) + 2 * (today.vigorousMinutes || 0);
      const goal = today.intensityGoal || 150;
      const stageTotal = (sleep.deep || 0) + (sleep.light || 0) + (sleep.rem || 0) + (sleep.awake || 0);
      const root = h("div");
      const sleepCard = h("article", { class: "card" }, [
        h("p", { class: "kicker blue" }, ["Søvn"]),
        h("div", { class: "score-row" }, [
          ring(sleep.score || 0, 100, (sleep.score || 0) >= 80 ? "#3ee08f" : (sleep.score || 0) >= 60 ? "#ffb020" : "#ff5d73"),
          h("div", {}, [
            h("div", { class: "figure xl" }, [sleep.score ?? "–"]),
            h("p", { class: "sub" }, [sleep.qualifierLabel || "Ingen score", " · ", words(sleep.seconds)]),
          ]),
        ]),
      ]);
      if (sleep.start) {
        sleepCard.append(h("p", { class: "sub" }, [hm(sleep.start) + " – " + hm(sleep.end) + (sleep.avgHr ? " · puls " + Math.round(sleep.avgHr) : "")]));
      }
      const stages = h("div", { class: "stages" });
      const stageNames = { deep: "Dyb søvn", light: "Let søvn", rem: "REM", awake: "Vågen" };
      for (const [key, color] of Object.entries(STAGE_COLORS)) {
        const part = h("span", { "data-tip": tipText(stageNames[key], [["Tid", words(sleep[key])], ["Andel", stageTotal ? Math.round(((sleep[key] || 0) / stageTotal) * 100) + " %" : "–"]]) });
        part.style.width = (stageTotal ? (sleep[key] || 0) / stageTotal : 0) * 100 + "%";
        part.style.background = color;
        stages.append(part);
      }
      sleepCard.append(stages);

      const readiness = today.readiness || {};
      const hero = h("section", { class: "hero" }, [
        sleepCard,
        statCard("Readiness", readiness.score, readiness.level, ring(readiness.score || 0, 100, "#8d7cff"), "blue"),
        statCard("Body Battery", today.bodyBattery, "Høj " + (today.bodyBatteryHigh ?? "–") + " · lav " + (today.bodyBatteryLow ?? "–"), null, "blue"),
      ]);
      const batteryCard = hero.children[2];
      if (today.bodyBatterySeries && today.bodyBatterySeries.length > 1) {
        batteryCard.append(chart(today.bodyBatterySeries.filter((pair) => pair[1] != null).map(([stamp, value]) => ({ t: stamp, v: value })), {
          keys: ["v"], colors: ["#2ed9c3"], height: 90, min: 0, max: 100, names: ["Body Battery"],
          fmt: (value) => String(Math.round(value)), label: (row) => hm(row.t),
        }));
      }
      root.append(h("div", { class: "section-head" }, [h("h2", {}, ["Dagens målinger"])]));
      const adaptiveCard = adaptivePlanCard(data);
      if (adaptiveCard) root.append(adaptiveCard);
      if (data.injuryRisk && data.injuryRisk.level !== "green") {
        const risk = data.injuryRisk;
        root.append(h("section", { class: "card " + (risk.level === "red" ? "warn" : "") }, [
          h("p", { class: "kicker " + (risk.level === "red" ? "orange" : "blue") }, ["Belastning"]),
          h("h2", {}, ["Pas på pludselige belastningsstigninger"]),
          h("p", {}, [risk.reasons.join(" ")]),
          h("p", { class: "sub" }, [
            "Uge " + nf1.format(risk.weeklyKm) + " km · 4-ugers snit "
            + nf1.format(risk.fourWeekAverageKm) + " km"
            + (risk.increasePct == null ? "" : " · " + nf1.format(risk.increasePct) + " %"),
          ]),
        ]));
      }
      if (data.fueling) {
        root.append(h("section", { class: "card" }, [
          h("p", { class: "kicker orange" }, ["Ernæring"]),
          h("h2", {}, ["Dagens energi"]),
          h("p", {}, [data.fueling.calories]),
          h("p", {}, [data.fueling.carbohydrates]),
          h("p", { class: "sub" }, [data.fueling.protein]),
        ]));
      }
      root.append(hero);

      const minorCards = [
        progressStat("Skridt", nf.format(today.steps || 0), nf.format(today.steps || 0) + " / " + nf.format(today.stepGoal || 0), (today.steps || 0) / (today.stepGoal || 1), ""),
        progressStat("Intensitet", nf.format(intensity), "Mål " + nf.format(goal) + " · hård tæller dobbelt", intensity / goal, "orange"),
      ];
      const cards = [
        plainStat("Kalorier", nf.format(Math.round(today.calories || 0)), nf.format(Math.round(today.activeCalories || 0)) + " aktive"),
        plainStat("Stress", today.stress ?? "–", stressLabel(today.stress)),
        plainStat("Hvilepuls", today.restingHr ?? "–", "Min " + (today.minHr ?? "–") + " · max " + (today.maxHr ?? "–")),
        plainStat("Iltmætning", today.spo2 == null ? "–" : nf1.format(today.spo2) + " %", "Vågen respiration " + (today.respiration ?? "–")),
        plainStat("Træningsstatus", today.training ? today.training.label : "–", loadLine(today.training)),
      ];
      root.append(h("section", { class: "stats" }, cards.filter(Boolean)));

      const sleepDonut = h("article", { class: "card" }, [
        h("h2", {}, ["Søvnstadier"]),
        h("p", { class: "sub" }, ["Dyb, let, REM og vågen tid."]),
        donut([
          { label: "Dyb", value: sleep.deep || 0, color: STAGE_COLORS.deep, display: words(sleep.deep) },
          { label: "Let", value: sleep.light || 0, color: STAGE_COLORS.light, display: words(sleep.light) },
          { label: "REM", value: sleep.rem || 0, color: STAGE_COLORS.rem, display: words(sleep.rem) },
          { label: "Vågen", value: sleep.awake || 0, color: STAGE_COLORS.awake, display: words(sleep.awake) },
        ], { size: 176, center: stageTotal ? shortWords(sleep.seconds || stageTotal) : "–", caption: "søvn" }),
      ]);
      const hrCard = h("article", { class: "card" }, [h("h2", {}, ["Puls i dag"])]);
      if (today.heartRate && today.heartRate.length > 1) {
        hrCard.append(chart(today.heartRate.filter((pair) => pair[1]).map(([stamp, value]) => ({ t: stamp, v: value })), {
          keys: ["v"], colors: ["#ff5d73"], height: 180, min: 40, names: ["Puls"],
          fmt: (value) => Math.round(value) + " bpm", label: (row) => hm(row.t),
        }));
      }
      const stressCard = h("article", { class: "card" }, [
        h("h2", {}, ["Stress"]),
        h("p", { class: "sub" }, ["Sådan fordelte dagen sig."]),
        donut([
          { label: "Rest", value: today.stressRest || 0, color: "#3ee08f", display: words(today.stressRest) },
          { label: "Lav", value: today.stressLow || 0, color: "#49c2ff", display: words(today.stressLow) },
          { label: "Middel", value: today.stressMedium || 0, color: "#ffb020", display: words(today.stressMedium) },
          { label: "Høj", value: today.stressHigh || 0, color: "#fc4c02", display: words(today.stressHigh) },
        ], { size: 168 }),
      ]);
      root.append(h("section", { class: "split even" }, [sleepDonut, stressCard]));
      root.append(hrCard);

      root.append(h("div", { class: "section-head" }, [h("h2", {}, ["Hverdagsaktivitet"])]));
      root.append(h("section", { class: "stats small" }, minorCards));
      return root;
    }

    function renderRacePlan(data) {
      const plan = data.racePlan;
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker orange" }, ["19. december 2026"]), h("h2", {}, ["Løbsplan · 5 km"])]),
      ]));
      if (!plan || plan.passed) {
        root.append(h("p", { class: "empty" }, ["Løbet er afholdt."]));
        return root;
      }
      if (!plan.available) {
        root.append(h("section", { class: "card" }, [
          h("h3", {}, [plan.daysLeft + " dage til løbet"]),
          h("p", { class: "sub" }, ["Taper- og løbsplanen vises fra syv dage før start."]),
        ]));
        return root;
      }
      const taper = h("section", { class: "card" }, [
        h("h3", {}, ["Taper · de sidste dage"]),
      ]);
      plan.taper.filter((item) => item.daysBefore <= plan.daysLeft).forEach((item) =>
        taper.append(h("p", {}, [h("strong", {}, [item.title + ": "]), item.detail])));
      root.append(taper);
      root.append(h("section", { class: "card" }, [
        h("h3", {}, ["Opvarmning"]),
        ...plan.warmup.map((item) => h("p", {}, [item])),
      ]));
      const splits = h("section", { class: "card" }, [
        h("h3", {}, ["Pace pr. kilometer · dit mål"]),
      ]);
      const table = h("table", { class: "table" });
      table.append(h("thead", {}, [h("tr", {}, [h("th", {}, ["Km"]), h("th", {}, ["Måltid"]), h("th", {}, ["Samlet"])] )]));
      let cumulative = 0;
      const body = h("tbody");
      plan.splits.forEach((split) => {
        cumulative += split.seconds;
        body.append(h("tr", {}, [
          h("td", {}, [split.km]),
          h("td", {}, [pace(split.seconds)]),
          h("td", {}, [clock(cumulative)]),
        ]));
      });
      table.append(body);
      splits.append(table, h("p", { class: "sub" }, ["Åbn kontrolleret, hold rytmen, og løb progressivt sidste kilometer."]));
      root.append(splits);
      root.append(h("section", { class: "card" }, [
        h("h3", {}, ["Energi og væske"]),
        ...plan.fueling.map((item) => h("p", {}, [item])),
      ]));
      return root;
    }

    function statCard(title, value, sub, graphic, kind) {
      return h("article", { class: "card" }, [
        h("p", { class: "kicker" + (kind === "blue" ? " blue" : "") }, [title]),
        graphic ? h("div", { class: "score-row" }, [graphic, h("div", {}, [h("div", { class: "figure lg" }, [value ?? "–"]), h("p", { class: "sub" }, [sub || ""])])]) : h("div", {}, [h("div", { class: "figure lg" }, [value ?? "–"]), h("p", { class: "sub" }, [sub || ""])]),
      ]);
    }
    function plainStat(title, value, sub) {
      return h("article", { class: "card" }, [h("p", { class: "kicker blue" }, [title]), h("div", { class: "figure md" }, [value]), h("p", { class: "sub" }, [sub])]);
    }
    function progressStat(title, value, sub, fraction, kind) {
      const card = plainStat(title, value, sub);
      card.append(meter(fraction, kind));
      return card;
    }
    function loadLine(training) {
      if (!training || training.acute == null) return "Belastning fra Garmin";
      return "Akut " + Math.round(training.acute) + " · kronisk " + Math.round(training.chronic || 0);
    }

    function firstSentence(text) {
      const clean = String(text || "").trim();
      const m = clean.match(/^.*?[.!?](\s|$)/);
      return (m ? m[0] : clean).trim().slice(0, 220);
    }
    function analysisHighlights(analysis) {
      const items = Array.isArray(analysis.highlights) && analysis.highlights.length
        ? analysis.highlights
        : [
          analysis.wentWell && { type: "good", text: firstSentence(analysis.wentWell) },
          analysis.toImprove && { type: "improve", text: firstSentence(analysis.toImprove) },
          analysis.goalImpact && { type: "goal", text: firstSentence(analysis.goalImpact) },
        ].filter(Boolean);
      return items.filter((item) => item && item.text && ["good", "improve", "goal"].includes(item.type)).slice(0, 5);
    }
    const HIGHLIGHT_LABEL = { good: "Godt", improve: "Forbedr", goal: "Mål" };
    function analysisBlock(analysis) {
      const box = h("div", { class: "run-analysis neo" });
      box.append(h("p", { class: "ra-kicker" }, ["Grok-analyse"]));
      const conclusion = analysis.conclusion || firstSentence(analysis.summary);
      if (conclusion) box.append(h("p", { class: "ra-conclusion" }, [conclusion]));
      const list = h("ul", { class: "ra-list" });
      analysisHighlights(analysis).forEach((item) => list.append(h("li", { class: "ra-item " + item.type }, [
        h("span", { class: "ra-pill " + item.type }, [HIGHLIGHT_LABEL[item.type]]),
        h("span", { class: "ra-text" }, [item.text]),
      ])));
      if (list.childNodes.length) box.append(list);
      const more = h("details", { class: "ra-more" }, [h("summary", {}, ["Vis mere"])]);
      [
        ["summary", "Opsummering"],
        ["wentWell", "Det gik godt"],
        ["toImprove", "At arbejde videre med"],
        ["formImpact", "Påvirkning af formen"],
        ["deepDive", "Dybdegående analyse"],
        ["currentForm", "Nuværende form"],
        ["physiology", "Fysiologi"],
        ["goalImpact", "Betydning for 5 km-målet"],
      ].forEach(([field, label]) => {
        if (analysis[field]) more.append(h("p", {}, [h("strong", {}, [label + ": "]), analysis[field]]));
      });
      if (more.childNodes.length > 1) box.append(more);
      box.append(stravaCopy(analysis));
      return box;
    }
    // Plain text for Strava: stored stravaText, else built from plan / wentWell / toImprove.
    function stravaText(analysis) {
      if (analysis.stravaText) return analysis.stravaText;
      const clean = (text) => String(text || "").replace(/[*_#`]/g, "").replace(/\s+/g, " ").trim();
      const cut = (text, n) => text.length > n ? text.slice(0, n - 1).replace(/\s+\S*$/, "") + " …" : text;
      const lines = ["Grok AI-analyse"];
      if (analysis.plan) lines.push("Plan: " + cut(clean(analysis.plan), 120));
      if (analysis.wentWell) lines.push("Godt: " + cut(clean(analysis.wentWell), 220));
      if (analysis.toImprove) lines.push("Forbedres: " + cut(clean(analysis.toImprove), 220));
      return lines.join("\n");
    }
    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
      return new Promise((resolve, reject) => {
        const area = h("textarea", { readonly: "", style: "position:fixed;top:0;left:0;opacity:0" });
        area.value = text;
        document.body.append(area);
        area.focus(); area.select(); area.setSelectionRange(0, text.length);
        const ok = document.execCommand("copy");
        area.remove();
        ok ? resolve() : reject(new Error("copy"));
      });
    }
    function stravaCopy(analysis) {
      const text = stravaText(analysis);
      const label = h("span", { class: "ra-copy-state" }, ["Kopiér til Strava"]);
      const btn = h("button", { type: "button", class: "ra-copy", "aria-label": "Kopiér Grok AI-analyse til Strava" }, [h("b", {}, ["Grok AI-analyse"]), label]);
      btn.addEventListener("click", (event) => {
        event.stopPropagation();
        const done = (msg) => { label.textContent = msg; setTimeout(() => { label.textContent = "Kopiér til Strava"; }, 1800); };
        copyText(text).then(() => done("Kopieret"), () => done("Kunne ikke kopiere"));
      });
      return btn;
    }
    function feedItem(activity) {
      const bits = dayBits(activity.date);
      const weather = activity.weather;
      const weatherText = weather
        ? [weather.temperatureC != null && Math.round(weather.temperatureC) + "°C",
          weather.windKmh != null && Math.round(weather.windKmh) + " km/t vind",
          weather.humidityPct != null && Math.round(weather.humidityPct) + "% luftfugtighed"]
          .filter(Boolean).join(" · ")
        : null;
      const stats = [
        [activity.sport === "gym" ? clock(activity.moving) : km(activity.distance), activity.sport === "gym" ? "Tid" : "Distance"],
        [activity.pace ? pace(activity.pace) : clock(activity.moving), activity.pace ? "Min/km" : "Tid"],
        [activity.elevation ? nf.format(Math.round(activity.elevation)) + " m" : "–", "Højde"],
        [activity.averageHr ? Math.round(activity.averageHr) : "–", "Puls"],
      ];
      const card = h("article", { class: "card activity" }, [
        h("div", { class: "activity-top" }, [
          h("div", {}, [
            h("p", { class: "kicker " + activity.sport }, [[activity.sportLabel, weekdayShort(activity.date).slice(0, 3) + " " + bits.n + ". " + bits.m, activity.time].filter(Boolean).join(" · ")]),
            h("h3", {}, [activity.name]),
            h("p", { class: "meta" }, [[activity.place, weatherText].filter(Boolean).join(" · ")]),
          ]),
          h("div", { class: "effort" }, [h("span", {}, ["Relativ indsats"]), h("strong", {}, [activity.relativeEffort])]),
        ]),
        h("div", { class: "statline" }, stats.map(([value, label]) => h("div", {}, [h("span", {}, [label]), h("strong", {}, [value])]))),
      ]);
      const total = (activity.hrZones || []).reduce((sum, seconds) => sum + seconds, 0);
      if (total > 0) {
        const stripe = h("div", { class: "stripe" });
        activity.hrZones.forEach((seconds, index) => {
          const part = h("span", { "data-tip": tipText("Z" + (index + 1) + " " + HR_ZONE_LABELS[index], [["Tid", clock(seconds)], ["Andel", Math.round((seconds / total) * 100) + " %"]]) });
          part.style.width = (seconds / total) * 100 + "%";
          part.style.background = HR_COLORS[index];
          stripe.append(part);
        });
        card.append(stripe);
      }
      if (activity.splits.length) {
        card.append(h("div", { class: "chips" }, activity.splits.map((split) => h("b", {}, [split.label + " " + clock(split.seconds) + " · " + pace(split.pace)]))));
      }
      const extra = h("div", { class: "mini" }, [
        h("div", {}, [h("span", {}, ["Aerob"]), pips(activity.aerobic)]),
        h("div", {}, [h("span", {}, ["Anaerob"]), pips(activity.anaerobic)]),
        activity.garminLoad ? h("div", {}, [h("span", {}, ["Garmin-load"]), h("strong", {}, [nf.format(activity.garminLoad)])]) : null,
        activity.normPower ? h("div", {}, [h("span", {}, ["NP"]), h("strong", {}, [nf.format(activity.normPower) + " W"])]) : null,
        activity.intensity ? h("div", {}, [h("span", {}, ["Intensitet"]), h("strong", {}, [nf1.format(activity.intensity)])]) : null,
      ]);
      const extraBox = h("div");
      const disclosure = h("details", {}, [h("summary", {}, ["Zoner, splits og effekt"]), extra, extraBox]);
      disclosure.addEventListener("toggle", () => { if (disclosure.open) fillActivityExtra(activity, extraBox); });
      card.append(disclosure);
      const analysis = state.analyses[String(activity.id)];
      if (analysis) card.append(analysisBlock(analysis));
      const activityPrs = state.records && (state.records.run || []).filter((record) =>
        record.date === activity.date
        && (record.activityId === activity.id || (record.key === "1k" && activity.date === "2026-09-17")));
      if (activityPrs && activityPrs.length) {
        card.append(h("p", { class: "note good" }, [
          "Ny personlig rekord: " + activityPrs.map((record) => record.label + " " + record.display).join(" · "),
        ]));
      }
      if (activity.similarSession) {
        const compare = activity.similarSession;
        const paceDelta = compare.paceDelta;
        const paceChange = paceDelta == null ? "–"
          : (paceDelta > 0 ? "+" : paceDelta < 0 ? "−" : "") + pace(Math.abs(paceDelta)) + " min/km";
        const hrDelta = compare.heartRateDelta;
        const hrChange = hrDelta == null ? "–" : (hrDelta > 0 ? "+" : "") + hrDelta + " bpm";
        card.append(h("p", { class: "note" }, [
          "Sammenlignet med " + (compare.previousDate || "sidste gang") + ": "
          + (compare.previousPace ? pace(compare.previousPace) + " min/km" : "tempo –")
          + " → " + (compare.pace ? pace(compare.pace) + " min/km" : "tempo –")
          + " (" + paceChange + "), puls " + (compare.previousAverageHr ?? "–") + " → "
          + (compare.averageHr ?? "–") + " bpm (" + hrChange + ").",
        ]));
      }
      return h("div", { class: "feed-item" }, [
        card,
      ]);
    }

    function renderFeed(data) {
      const root = h("div");
      const ry = data.runYear;
      const runs = (ry && ry.list) || [];
      if (!runs.length) { root.append(h("p", { class: "empty" }, ["Ingen løb fundet for i år endnu."])); return root; }
      const year = String(ry.year);
      // PR / year-best badges from Garmin's fastest splits. 1 km floor = the corrected PR (Garmin's 2:39 is a GPS error).
      const goals = data.goals || [];
      const g5 = goals.find((g) => g.primary) || goals[0];
      const g1 = goals.find((g) => /1\s*km|1k/i.test(String(g.distanceLabel || g.label || g.id || "")));
      const pr1 = g1 && g1.best ? Math.round(g1.best.seconds) : null;
      const pr5 = g5 && g5.best ? Math.round(g5.best.seconds) : null;
      const DIST = [["1000", "1 km", pr1], ["5000", "5 km", pr5], ["10000", "10 km", null], ["21098", "Halv", null], ["42195", "Marathon", null]];
      const badges = {};
      const add = (id, b) => (badges[id] = badges[id] || []).push(b);
      DIST.forEach(([k, label, pr]) => {
        const ok = runs.filter((r) => r.splits && r.splits[k] && (!pr || k !== "1000" || r.splits[k] >= pr - 1));
        if (!ok.length) return;
        const best = ok.reduce((a, b) => (b.splits[k] < a.splits[k] ? b : a));
        const isPr = pr && best.splits[k] <= pr + 1;
        add(best.id, { cls: isPr ? "pr" : "yb", text: (isPr ? "PR " : "Bedst " + year + " ") + label + " " + clock(best.splits[k]) });
      });
      if (!state.races && !state.racesError) loadRaces(false);
      const raceDays = new Set(((state.races && state.races.races) || []).map((x) => x.date));
      runs.forEach((r) => {
        const n = r.name.toLowerCase();
        if (r.race || raceDays.has(r.date) || /\b(race|konkurrence|marathon|maraton|halvmara)/.test(n)) add(r.id, { cls: "race", text: "Race" });
        else if (r.km >= 18) { /* long run badge below */ }
        else if (/tempo|tærskel|threshold/.test(n)) add(r.id, { cls: "tempo", text: "Tempo" });
        else if (/interval|\d\s*[x×]\s*\d|bakke|vo2/.test(n)) add(r.id, { cls: "int", text: "Interval" });
        else if (/rolig|easy|restitution/.test(n)) { /* easy run: no badge */ }
        else if (/VO2MAX|ANAEROBIC/.test(r.te)) add(r.id, { cls: "int", text: "Interval" });
        else if (/THRESHOLD/.test(r.te)) add(r.id, { cls: "tempo", text: "Tempo" });
        if (r.km >= 18 && !(badges[r.id] || []).some((b) => b.cls === "race")) add(r.id, { cls: "long", text: "Langtur" });
      });
      const MONTHS = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
      const totalKm = runs.reduce((t, r) => t + r.km, 0);
      root.append(h("p", { class: "sub run-sum" }, [runs.length + " løb · " + nf.format(Math.round(totalKm)) + " km i " + year]));
      // List grouped by month
      const full = Object.fromEntries((data.activities || []).map((a) => [String(a.id), a]));
      const list = h("div", { class: "run-list" });
      let month = null;
      runs.forEach((r) => {
        const m = r.date.slice(0, 7);
        if (m !== month) { month = m; const mk = runs.filter((x) => x.date.slice(0, 7) === m); list.append(h("div", { class: "run-month" }, [h("b", {}, [MONTHS[Number(m.slice(5)) - 1] + " " + m.slice(0, 4)]), h("span", {}, [mk.length + " løb · " + nf.format(Math.round(mk.reduce((t, x) => t + x.km, 0))) + " km"])])); }
        const d = new Date(r.date + "T12:00:00");
        const row = h("button", { type: "button", class: "run-row", id: "run-" + r.id, "data-date": r.date }, [
          h("div", { class: "rr-date" }, [h("b", {}, [String(d.getDate())]), h("span", {}, [weekdayShort(r.date).slice(0, 3)])]),
          h("div", { class: "rr-main" }, [h("strong", {}, [r.name]), (badges[r.id] || []).length ? h("div", { class: "rr-badges" }, badges[r.id].map((b) => h("span", { class: "rb " + b.cls }, [b.text]))) : null]),
          h("div", { class: "rr-stats" }, [h("b", {}, [nf1.format(r.km) + " km"]), h("span", {}, [(r.pace ? pace(r.pace) + " /km" : "–") + (r.hr ? " · " + r.hr + " bpm" : "")])]),
        ]);
        const detail = h("div", { class: "run-detail", hidden: true });
        row.addEventListener("click", () => {
          if (!detail.childNodes.length) {
            const a = full[String(r.id)];
            if (a) detail.append(feedItem(a));
            else detail.append(h("div", { class: "statline" }, [["Distance", nf1.format(r.km) + " km"], ["Min/km", r.pace ? pace(r.pace) : "–"], ["Tid", clock(r.sec)], ["Puls", r.hr || "–"], ["Højde", r.up + " m"]].map(([l, v]) => h("div", {}, [h("span", {}, [l]), h("strong", {}, [String(v)])]))),
              h("p", { class: "sub" }, ["Ingen analyse eller vejrdata for dette løb (ældre end appens detaljerede historik)."]));
          }
          detail.hidden = !detail.hidden; row.classList.toggle("open", !detail.hidden);
        });
        list.append(row, detail);
      });
      root.append(list);
      return root;
    }
    function goalMeters() {
      const saved = localStorage.getItem("connect-week-km-v2");
      if (saved && Number(saved) > 0) return Number(saved) * 1000;
      return plannedWeekMeters(state.data) || recentWeekMeters(state.data) || state.data.week.suggestedDistance || 0;
    }
    function sessionKm(session) {
      const est = Number(session.est_distance_km);
      if (est > 0) return est;
      const m = String(session.title || "").match(/(\d+(?:[.,]\d+)?)\s*(?:[-–]\s*(\d+(?:[.,]\d+)?))?\s*km/i);
      if (!m) return 0;
      const lo = Number(m[1].replace(",", ".")), hi = m[2] ? Number(m[2].replace(",", ".")) : lo;
      return (lo + hi) / 2;
    }
    function weekBounds(iso) {
      const d = new Date(iso + "T12:00:00");
      const monday = new Date(d); monday.setDate(d.getDate() - ((d.getDay() + 6) % 7));
      const sunday = new Date(monday); sunday.setDate(monday.getDate() + 6);
      return [isoDate(monday), isoDate(sunday)];
    }
    // Planned km this week (Google Calendar plan), summed over run sessions.
    function plannedWeekMeters(data) {
      const sessions = (data && data.plan && data.plan.sessions) || [];
      if (!data || !data.date) return 0;
      const [from, to] = weekBounds(data.date);
      const RUN = new Set(["Rolig", "Langtur", "Intervaller", "Tærskel", "Test", "Løb"]);
      const total = sessions.filter((s) => s && s.date >= from && s.date <= to && RUN.has(s.type)).reduce((sum, s) => sum + sessionKm(s), 0);
      return Math.round(total) * 1000;
    }
    // Fallback: average running km over the last 4 full weeks.
    function recentWeekMeters(data) {
      if (!data || !data.date) return 0;
      const [monday] = weekBounds(data.date);
      const start = new Date(monday + "T12:00:00"); start.setDate(start.getDate() - 28);
      const from = isoDate(start);
      const total = (data.activities || []).filter((a) => a.sport === "run" && a.date >= from && a.date < monday).reduce((sum, a) => sum + (Number(a.distance) || 0), 0);
      return Math.round(total / 4 / 1000) * 1000;
    }
    function renderWeekGoal(data) {
      const week = data.week;
      const target = goalMeters();
      const goalCard = h("article", { class: "card goals" }, [
        h("div", {}, [
          h("p", { class: "kicker" }, ["Ugemål"]),
          h("div", { class: "figure lg" }, [km(week.distance)]),
          h("p", { class: "sub" }, ["af " + km(target) + " · relativ indsats " + nf.format(Math.round(week.load))]),
          meter(target ? week.distance / target : 0, "orange"),
        ]),
        h("label", { class: "goal" }, [
          "Kilometermål",
          (() => {
            const input = h("input", { type: "number", min: "1", step: "1", value: String(Math.round(target / 1000)) });
            input.addEventListener("change", () => {
              localStorage.setItem("connect-week-km-v2", input.value);
              render();
            });
            return input;
          })(),
        ]),
      ]);
      return goalCard;
    }
    function renderFitness(data) {
      const current = data.fitness.current;
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Belastning"]), h("h2", {}, ["Fitness og friskhed"])]),
      ]));
      const chartCard = h("article", { class: "card" }, [
        chart(data.fitness.series, {
          keys: ["fitness", "fatigue", "form"], colors: ["#49c2ff", "#c084fc", "#fc4c02"], zero: true, height: 280,
          names: ["Fitness", "Træthed", "Form"], label: (row) => longDate(row.date) + (row.load ? " · indsats " + Math.round(row.load) : ""),
          markers: (data.raceReadiness && data.raceReadiness.events || []).filter((event) => !event.later).map((event, index) => ({
            date: event.date, label: event.label, color: index ? "#ffb020" : "#49c2ff",
          })),
          domainEnd: (data.raceReadiness && data.raceReadiness.events || []).filter((event) => !event.later).reduce((latest, event) => event.date > latest ? event.date : latest, data.date),
          fmt: (value) => nf1.format(value),
        }),
        h("div", { class: "legend-row" }, [
          itemLine("#49c2ff", "Fitness · 42 dage"),
          itemLine("#c084fc", "Træthed · 7 dage"),
          itemLine("#fc4c02", "Form"),
        ]),
      ]);
      const side = h("article", { class: "card" }, [
        h("p", { class: "kicker" }, ["Form"]),
        h("div", { class: "figure xl " + formClass(current.label) }, [nf1.format(current.form)]),
        h("p", { class: "sub" }, [current.label + " · det er ugerne, ikke dagens Body Battery"]),
        h("p", { class: "sub" }, ["Fitness " + nf1.format(current.fitness)]),
        h("p", { class: "sub" }, ["Træthed " + nf1.format(current.fatigue)]),
      ]);
      root.append(h("section", { class: "split" }, [chartCard, side]));
      const weekBars = data.log.map((weekRow, index) => {
        const load = weekRow.days.reduce((sum, day) => sum + (day.future ? 0 : day.load), 0);
        const bits = dayBits(weekRow.start);
        return {
          label: bits.n + "." + (new Date(weekRow.start + "T12:00:00").getMonth() + 1),
          value: load,
          color: index === data.log.length - 1 ? "#fc4c02" : "#8d7cff",
          title: "Uge fra " + longDate(weekRow.start),
        };
      });
      root.append(h("section", { class: "split even" }, [
        h("article", { class: "card" }, [
          h("h2", {}, ["Belastning pr. uge"]),
          h("p", { class: "sub" }, ["16 uger med relativ indsats. Denne uge er orange, stregen er gennemsnittet."]),
          bars(weekBars, { height: 220, average: true, axis: (value) => nf.format(Math.round(value)), valueName: "Relativ indsats", fmt: (value) => nf.format(Math.round(value)) }),
        ]),
        h("article", { class: "card" }, [
          h("h2", {}, ["Fordeling"]),
          h("p", { class: "sub" }, ["Hvor indsatsen landede, sport for sport."]),
          sportDonut(data.activities),
        ]),
      ]));


      root.append(h("div", { class: "section-head" }, [h("h2", {}, ["Træningslog"])]));
      const maxLoad = Math.max(1, ...data.log.flatMap((weekRow) => weekRow.days.map((day) => day.load)));
      const log = h("div", { class: "log card" });
      ["", "ma", "ti", "on", "to", "fr", "lø", "sø", ""].forEach((label) => log.append(h("div", { class: "head" }, [label])));
      data.log.forEach((weekRow) => {
        const bits = dayBits(weekRow.start);
        log.append(h("div", { class: "head" }, [bits.n + ". " + bits.m]));
        let sum = 0;
        weekRow.days.forEach((day) => {
          sum += day.load;
          const cell = h("div", { class: "cell" + (day.future ? " future" : ""), "data-tip": tipText(longDate(day.date), day.count ? [["Aktiviteter", day.count], ["Distance", km(day.distance)], ["Tid", words(day.moving)], ["Indsats", nf.format(Math.round(day.load))]] : [["", "Hvile"]]) });
          cell.style.background = day.load ? heat(day.load, maxLoad) : "rgba(255,255,255,.04)";
          if (day.count) cell.append(String(day.count));
          log.append(cell);
        });
        log.append(h("div", { class: "sum" }, [sum ? nf.format(Math.round(sum)) : ""]));
      });
      root.append(log);

      root.append(h("p", { class: "note" }, ["Relativ indsats er minutter i pulszone ganget med zonen, fra 1 til 5. Fitness er et 42-dages gennemsnit, træthed et 7-dages, og form er forskellen. Det er en Banister-inspireret model, regnet lokalt på dine Garmin-data."]));
      return root;
    }
    function itemLine(color, label) {
      const node = h("span", {}, [h("i"), label]);
      node.querySelector("i").style.background = color;
      return node;
    }
    function heat(load, maxLoad) {
      const amount = Math.min(1, load / maxLoad);
      return "rgba(252, 76, 2, " + (0.25 + amount * 0.75) + ")";
    }

    function renderWeekly(data) {
      const report = data.weeklyReport;
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [
          h("p", { class: "kicker" }, ["Uge"]),
          h("h2", {}, ["Sidste uge"]),
          h("p", { class: "sub" }, [report ? longDate(report.start) + " – " + longDate(report.end) : ""]),
        ]),
      ]));
      if (!report) {
        root.append(h("p", { class: "empty" }, ["Ugens rapport er ikke tilgængelig."]));
        return root;
      }
      root.append(h("section", { class: "stats" }, [
        plainStat("Løb", nf1.format(report.km) + " km", report.runs + " pas"),
        plainStat("Tid", words(report.moving), "samlet løbetid"),
        plainStat("Hårde pas", String(report.hardSessions), "sidste uge"),
        plainStat("Gns. puls", report.averageHr == null ? "–" : report.averageHr + " bpm", "vægtet efter tid"),
      ]));
      root.append(h("article", { class: "card" }, [
        h("p", { class: "kicker blue" }, ["Fokus til næste uge"]),
        h("h2", {}, [report.focus]),
      ]));
      return root;
    }

    function renderZones(data) {
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Zoner"]), h("h2", {}, ["Træningszoner"])]),
      ]));
      const paceBlock = data.zones.pace;
      root.append(h("section", { class: "zone-grid" }, [
        zoneCard("Puls", "Tid i Garmin-zoner over hele perioden.", data.zones.hr, HR_COLORS),
        zoneCard("Tempo", paceBlock.thresholdPace ? "Tærskeltempo " + pace(paceBlock.thresholdPace) + " /km ud fra hurtigste 10 km, ellers 5 km." : "Ikke nok splittider til et tærskeltempo.", paceBlock.zones, HR_COLORS),
      ]));
      root.append(zoneCard("Effekt", data.zones.powerThreshold ? "Estimeret løbetærskel " + nf.format(data.zones.powerThreshold) + " W, 90. percentil af normaliseret effekt på løb over 20 min." : "Ingen effektzoner i perioden.", data.zones.power, ["#8ea0b5", "#49c2ff", "#3ee08f", "#ffb020", "#fc4c02"]));
      return root;
    }
    function zoneCard(title, copy, zones, colors) {
      const total = zones.reduce((sum, zone) => sum + zone.seconds, 0) || 1;
      const card = h("article", { class: "card" }, [
        h("h2", {}, [title]),
        h("p", { class: "sub" }, [copy]),
        h("div", { class: "zone-top" }, [donut(zones.map((zone, index) => ({
          label: "Z" + zone.zone + " " + zone.name,
          value: zone.seconds,
          color: colors[index],
          display: words(zone.seconds),
        })), { legend: false, size: 168, center: shortWords(total > 1 ? total : 0), caption: "i alt" })]),
      ]);
      zones.forEach((zone, index) => {
        const row = h("div", { class: "zone-row", "data-tip": tipText(title + " · Z" + zone.zone + " " + zone.name, [["Tid", words(zone.seconds)], ["Andel", Math.round((zone.seconds / total) * 100) + " %"]]) }, [
          h("span", {}, ["Z" + zone.zone + " " + zone.name]),
          h("div", { class: "bar" }, [h("span")]),
          h("span", {}, [words(zone.seconds)]),
        ]);
        const bar = row.querySelector(".bar span");
        bar.style.width = (zone.seconds / total) * 100 + "%";
        bar.style.background = colors[index];
        card.append(row);
      });
      return card;
    }

    // ----- Records: Garmin's official all-time PRs per sport, computed fallbacks marked 'beregnet' -----
    const RECORD_SPORTS = [["run", "Løb"], ["ride", "Cykling"], ["swim", "Svømning"]];
    async function loadRecords(refresh) {
      if (state.recordsLoading) return;
      state.recordsLoading = true;
      state.recordsError = null;
      try {
        state.records = await apiGet("records", refresh ? "?refresh=1" : "");
      } catch (error) {
        state.recordsError = error.message;
      } finally {
        state.recordsLoading = false;
      }
      if (inTab("efforts", "goal", "development")) render();
    }
    function recordCard(source) {
      const record = Object.assign({}, source, { display: String(source.display || "–").replace(/(\d)\.(\d)/, "$1,$2") });
      const calc = record.source === "beregnet";
      const fixed = record.source === "override";
      const tipRows = [["Værdi", record.display]];
      if (record.rate) tipRows.push([record.rate.unit === "km/h" ? "Fart" : "Tempo", record.rate.display]);
      if (record.date) tipRows.push(["Dato", longDate(record.date) + " " + record.date.slice(0, 4)]);
      if (record.activityName) tipRows.push(["Aktivitet", record.activityName]);
      if (record.sub) tipRows.push(["", record.sub]);
      if (fixed) {
        tipRows.push(["Kilde", "Rettet manuelt"]);
        if (record.note) tipRows.push(["Note", record.note]);
        if (record.garminDisplay) tipRows.push(["Garmin viste", record.garminDisplay + (record.garminDate ? " (" + record.garminDate + ")" : "")]);
      } else {
        tipRows.push(["Kilde", calc ? "Beregnet" + (record.note ? " – " + record.note : "") : "Garmins officielle rekord"]);
      }
      if (record.url) tipRows.push(["", "Klik for at åbne i Garmin Connect"]);
      const kids = [
        h("p", { class: "kicker" }, [h("span", {}, [record.label]), h("span", { class: "tag " + (fixed ? "fixed" : calc ? "calc" : "garmin") }, [fixed ? "Rettet" : calc ? "Beregnet" : "Garmin"])]),
        h("div", { class: "figure lg" }, [record.display]),
        h("p", { class: "sub" }, [record.rate ? record.rate.display : record.sub || "\u00a0"]),
        h("p", { class: "sub" }, [record.date ? dayBits(record.date).n + ". " + dayBits(record.date).m + " " + record.date.slice(0, 4) : "–", record.activityName ? " · " + record.activityName : ""]),
      ];
      if (record.rate && record.sub) kids.push(h("p", { class: "sub" }, [record.sub]));
      if ((calc || fixed) && record.note) kids.push(h("p", { class: "note" }, [record.note + (fixed && record.garminDisplay ? " (Garmin: " + record.garminDisplay + ")" : "")]));
      if (record.url) kids.push(h("p", { class: "open" }, ["Åbn i Garmin Connect ↗"]));
      const props = { class: "card record", "data-tip": tipText(record.label, tipRows) };
      if (record.url) Object.assign(props, { href: record.url, target: "_blank", rel: "noopener noreferrer" });
      return h(record.url ? "a" : "article", props, kids);
    }
    function recordGrid(records, emptyText) {
      if (!records || !records.length) return h("p", { class: "empty" }, [emptyText]);
      return h("section", { class: "effort-grid" }, records.map(recordCard));
    }
    function renderEfforts() {
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Rekorder"]), h("h2", {}, ["Personlige rekorder · all-time"])]),
        state.records && state.records.fetchedAt ? h("p", { class: "note" }, ["Hentet " + state.records.fetchedAt]) : null,
      ]));
      const tabs = h("div", { class: "record-tabs" });
      RECORD_SPORTS.forEach(([id, label]) => {
        const button = h("button", { type: "button", class: state.recordSport === id ? "active" : "" }, [label]);
        button.addEventListener("click", () => { state.recordSport = id; writeHash(); render(); });
        tabs.append(button);
      });
      root.append(tabs);
      if (!state.records) {
        if (state.recordsError) {
          root.append(h("p", { class: "empty" }, ["Kunne ikke hente rekorder (" + state.recordsError + ")."]));
        } else {
          root.append(h("div", { class: "loading" }, [h("strong", {}, ["Henter"]), h("p", { class: "sub" }, ["Garmins rekorder og alle aktiviteter…"])]));
          loadRecords(false);
        }
        return root;
      }
      const records = state.records;
      if (state.recordSport === "run") {
        root.append(recordGrid(records.run, "Ingen løberekorder."));
        const oneKm = (records.run || []).find((record) => record.key === "1k");
        if (oneKm) {
          const seconds = Number(oneKm.value);
          const remaining = Math.max(0, seconds - 180);
          const progress = Math.max(0, Math.min(1, (210 - seconds) / 30));
          const goal = h("article", { class: "card" }, [
            h("p", { class: "kicker orange" }, ["Næste mål · 1 km"]),
            h("h3", {}, ["Under 3:00"]),
            h("p", { class: "sub" }, [
              remaining ? "Bedste tid " + oneKm.display + " · " + clock(remaining) + " til målet."
                : "Målet er nået — stærkt løbet.",
            ]),
            meter(progress, "orange"),
          ]);
          root.append(goal);
        }
      } else if (state.recordSport === "ride") {
        root.append(recordGrid(records.ride, "Ingen cykelrekorder."));
      } else {
        const toggle = h("div", { class: "record-tabs sub" });
        [["pool", "Bassin"], ["open", "Åbent vand"]].forEach(([id, label]) => {
          const button = h("button", { type: "button", class: state.swimMode === id ? "active" : "" }, [label]);
          button.addEventListener("click", () => { state.swimMode = id; writeHash(); render(); });
          toggle.append(button);
        });
        root.append(toggle);
        if (state.swimMode === "pool") {
          root.append(recordGrid(records.swim.pool, "Ingen bassinrekorder."));
        } else {
          root.append(recordGrid(records.swim.open, "Ingen svømmeture i åbent vand."));
          root.append(h("p", { class: "note" }, ["Garmin fører ikke rekorder for åbent vand. Tiderne er beregnet ud fra snittempoet på hele turen (ture på mindst 95 % af distancen, inkl. svømmedelen af multisport)."]));
        }
      }
      if (records.missing && records.missing.length) {
        root.append(h("p", { class: "note" }, ["Ikke ført af Garmin (vises som beregnet, hvis muligt): " + records.missing.join(", ") + "."]));
      }
      if (records.warnings && records.warnings.length) {
        root.append(h("p", { class: "note" }, ["Kunne ikke hentes: " + records.warnings.join(", ")]));
      }
      return root;
    }

    function readingClock(value) {
      const text = String(value || "");
      const clock = text.includes("T") ? text.split("T")[1] : (text.split(" ")[1] || text);
      return clock.slice(0, 5) || text;
    }
    function hrvLine(hrv) {
      if (!hrv) return "–";
      const parts = [hrv.status || "–"];
      if (hrv.baselineLow != null && hrv.baselineHigh != null) {
        parts.push("baseline " + Math.round(hrv.baselineLow) + "–" + Math.round(hrv.baselineHigh));
      }
      return parts.join(" · ");
    }
    function hrvStatusClass(key) {
      if (key === "BALANCED") return "good";
      if (key === "LOW" || key === "POOR") return "bad";
      return "warn-text";
    }
    function renderHrv(data) {
      const hrv = (data.today && data.today.hrv) || {};
      const device = data.device || {};
      const history = (hrv.history || []).filter((row) => row && row.date);
      const readings = (hrv.readings || []).filter((row) => row && Number.isFinite(row.v));
      const root = h("div");
      const band = hrv.baselineLow != null && hrv.baselineHigh != null
        ? "Balanceret " + Math.round(hrv.baselineLow) + "–" + Math.round(hrv.baselineHigh)
        : "Ingen baseline";
      const low = hrv.lowUpper != null ? "Lav under " + Math.round(hrv.lowUpper) : "";
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [
          h("p", { class: "kicker blue" }, [device.name || "Ur"]),
          h("h2", {}, ["HRV"]),
        ]),
        h("p", { class: "note" }, [history.length + " nætter med døgnresume. Kurven er synkroniseret fra uret."]),
      ]));
      root.append(h("section", { class: "hero" }, [
        h("article", { class: "card" }, [
          h("p", { class: "kicker blue" }, ["I nat"]),
          h("div", { class: "figure xl " + hrvStatusClass(hrv.statusKey) }, [hrv.lastNight ?? "–"]),
          h("p", { class: "sub" }, [hrv.status || "–", low ? " · " + low + " · " + band : " · " + band]),
        ]),
        plainStat("Uge", hrv.weekly ?? "–", "7 nætters gennemsnit"),
        plainStat("5 min høj", hrv.high ?? "–", "Højeste 5-minutters værdi"),
        plainStat("Baseline", hrv.baselineLow != null && hrv.baselineHigh != null ? Math.round(hrv.baselineLow) + "–" + Math.round(hrv.baselineHigh) : "–", band),
      ]));
      const nightCard = h("article", { class: "card" }, [
        h("h2", {}, ["Nattens 5-minutters målinger"]),
        h("p", { class: "sub" }, [readings.length ? readings.length + " målinger" + (readings[0].t ? " · " + readingClock(readings[0].t) + " – " + readingClock(readings[readings.length - 1].t) : "") : "Ingen målinger for natten endnu."]),
      ]);
      if (readings.length > 1) {
        nightCard.append(chart(readings.map((row) => ({ v: row.v, t: row.t })), {
          keys: ["v"], colors: ["#2ed9c3"], height: 180, auto: true, names: ["HRV"],
          fmt: (value) => Math.round(value) + " ms", label: (row) => "Kl. " + readingClock(row.t),
        }));
      }
      root.append(nightCard);
      const yearCard = h("article", { class: "card" }, [
        h("h2", {}, ["Natte-HRV og baseline"]),
        h("p", { class: "sub" }, ["Turkis er nattens gennemsnit, blå er ugen, gul er Garmins balancerede bånd."]),
      ]);
      const yearRows = history.filter((row) => Number.isFinite(row.lastNight)).map((row) => ({
        date: row.date,
        status: row.status,
        lastNight: row.lastNight,
        weekly: Number.isFinite(row.weekly) ? row.weekly : null,
        baselineLow: Number.isFinite(row.baselineLow) ? row.baselineLow : null,
        baselineHigh: Number.isFinite(row.baselineHigh) ? row.baselineHigh : null,
      }));
      yearCard.append(chart(yearRows, {
        keys: ["lastNight", "weekly", "baselineLow", "baselineHigh"],
        colors: ["#2ed9c3", "#49c2ff", "#ffb020", "#ffb020"],
        names: ["Nat", "Uge", "Baseline lav", "Baseline høj"],
        dashKeys: ["baselineLow", "baselineHigh"],
        height: 260,
        auto: true,
        fmt: (value) => Math.round(value) + " ms",
        label: (row) => longDate(row.date) + " " + row.date.slice(0, 4) + (row.status ? " · " + row.status : ""),
      }));
      root.append(yearCard);
      const statusSlices = [
        ["BALANCED", "Balanceret", "#3ee08f"],
        ["UNBALANCED", "Ubalanceret", "#ffb020"],
        ["LOW", "Lav", "#ff5d73"],
      ].map(([key, label, color]) => {
        const value = history.filter((row) => (row.statusKey === "POOR" ? "LOW" : row.statusKey) === key).length;
        return { label, value, color, display: value + " nætter" };
      }).filter((slice) => slice.value > 0);
      const balanced = history.filter((row) => row.statusKey === "BALANCED").length;
      const nightBars = history.slice(-28).filter((row) => Number.isFinite(row.lastNight)).map((row) => ({
        label: row.date.slice(8, 10) + "." + row.date.slice(5, 7),
        value: row.lastNight,
        color: row.statusKey === "BALANCED" ? "#2ed9c3" : row.statusKey === "LOW" || row.statusKey === "POOR" ? "#ff5d73" : "#ffb020",
        title: longDate(row.date),
        tip: tipText(longDate(row.date), [["Nat", row.lastNight + " ms"], ["Uge", (row.weekly ?? "–") + " ms"], ["Status", row.status || "–"], ["Baseline", row.baselineLow != null ? Math.round(row.baselineLow) + "–" + Math.round(row.baselineHigh) : "–"]]),
      }));
      const guides = [];
      if (Number.isFinite(hrv.baselineLow)) guides.push({ value: hrv.baselineLow, color: "rgba(255,176,32,.85)" });
      if (Number.isFinite(hrv.baselineHigh)) guides.push({ value: hrv.baselineHigh, color: "rgba(255,176,32,.85)" });
      root.append(h("section", { class: "split even" }, [
        h("article", { class: "card" }, [
          h("h2", {}, ["Status i perioden"]),
          h("p", { class: "sub" }, [history.length + " nætter, fordelt på Garmins vurdering."]),
          donut(statusSlices, {
            center: history.length ? Math.round((balanced / history.length) * 100) + "%" : "–",
            caption: "balanceret",
          }),
        ]),
        h("article", { class: "card" }, [
          h("h2", {}, ["Seneste 28 nætter"]),
          h("p", { class: "sub" }, ["Søjlen er nattens gennemsnit. De gule streger er baseline."]),
          bars(nightBars, { height: 220, auto: true, every: 7, guides, axis: (value) => String(Math.round(value)) }),
        ]),
      ]));
      const tableCard = h("article", { class: "card" }, [h("h2", {}, ["Seneste 14 nætter"])]);
      const table = h("table", { class: "table" }, [
        h("tr", {}, ["Dato", "Nat", "Uge", "5 min", "Status", "Baseline"].map((label) => h("th", {}, [label]))),
      ]);
      history.slice().reverse().slice(0, 14).forEach((row) => {
        const baselineText = row.baselineLow != null && row.baselineHigh != null
          ? Math.round(row.baselineLow) + "–" + Math.round(row.baselineHigh)
          : "–";
        table.append(h("tr", {}, [
          h("td", {}, [row.date]),
          h("td", {}, [row.lastNight ?? "–"]),
          h("td", {}, [row.weekly ?? "–"]),
          h("td", {}, [row.high ?? "–"]),
          h("td", { class: hrvStatusClass(row.statusKey) }, [row.status || "–"]),
          h("td", {}, [baselineText]),
        ]));
      });
      if (!history.length) tableCard.append(h("p", { class: "sub" }, ["Ingen HRV-historik i det seneste år."]));
      if (history.length) tableCard.append(foldTable("HRV-data", table));
      root.append(tableCard);
      return root;
    }

    // ----- Daily recommendation banner (HRV and I dag) -----
    function recoBanner(data) {
      const today = data.today || {};
      const reco = today.recommendation;
      if (!reco) return h("div");
      const todayPlan = planSessionOn(data, data.date);
      const done = todayPlan && todaySessionDone(data, todayPlan);
      const verdict = done ? "Dagens pas er gennemført – restitution, mad og søvn." : reco.advice;
      const r = (v) => v == null ? "–" : String(Math.round(v));
      const metrics = ["Readiness " + r((today.readiness || {}).score), "HRV " + r(today.hrv && today.hrv.lastNight), "Body Battery " + r(today.bodyBatteryHigh ?? today.bodyBattery), "Søvn " + r((today.sleep || {}).score)].join(" · ");
      const swap = todayPlan && !done && todayPlan.hard && reco.level !== "green" ? h("p", { class: "rb-swap" }, ["I dag: " + todayPlan.title + " – overvej at bytte med en rolig dag."]) : null;
      return h("section", { class: "reco-slim " + reco.level }, [h("span", { class: "dot" }), h("div", { class: "rs-body" }, [h("p", { class: "rs-verdict" }, [verdict]), h("p", { class: "rs-metrics" }, [metrics]), swap])]);
    }
    function planSessionOn(data, iso) {
      const plan = data.plan;
      if (!plan || !plan.available) return null;
      for (const week of plan.weeks) {
        const hit = week.sessions.find((session) => session.date === iso && session.status !== "extra");
        if (hit) return hit;
      }
      return null;
    }
    function adaptivePlanCard(data) {
      const proposal = data.plan && data.plan.adaptiveProposal;
      if (!proposal) return null;
      const card = h("section", { class: "card" }, [
        h("p", { class: "kicker orange" }, ["Tilpasning af ugen"]),
        h("h2", {}, ["Forslag til din løbeuge"]),
        h("p", {}, [proposal.reason]),
      ]);
      if (!proposal.available) {
        card.append(h("p", { class: "sub" }, [proposal.message]));
        return card;
      }
      const changes = proposal.sessions.filter((session) => session.oldDate !== session.date);
      if (!changes.length) {
        card.append(h("p", { class: "sub" }, ["Planen opfylder allerede reglerne: fem løbedage, lørdag fri og højst to ikke-sammenhængende hårde pas."]));
        return card;
      }
      changes.forEach((session) => card.append(h("p", { class: "sub" }, [
        session.title + ": " + session.oldDate + " → " + session.date,
      ])));
      const button = h("button", { type: "button", class: "refresh" }, ["Opdater kalender"]);
      const result = h("p", { class: "sub" });
      button.addEventListener("click", async () => {
        if (!window.confirm("Vil du flytte de viste træningspas i Google Kalender?")) return;
        button.disabled = true;
        result.textContent = "Opdaterer kalenderen…";
        try {
          const response = await fetch("/api/calendar", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Authorization": "Bearer " + data.plan.calendarWriteToken,
            },
            body: JSON.stringify({
              updates: changes.map(({ eventId, date }) => ({ eventId, date })),
            }),
          });
          const payload = await response.json();
          if (!response.ok) throw new Error(payload.error || "Kalenderen kunne ikke opdateres.");
          result.textContent = payload.updated + " kalenderpas opdateret.";
          await syncRemote();
        } catch (error) {
          result.textContent = "Kalenderen blev ikke opdateret (" + error.message + ").";
        } finally {
          button.disabled = false;
        }
      });
      card.append(button, result);
      return card;
    }
    function sleepPerformanceCard(data) {
      const analysis = data.sleepPerformance;
      if (!analysis || !analysis.count) return null;
      const coefficient = (value) => value == null ? "–" : nf1.format(value);
      const card = h("details", { class: "card fold sleep-perf" }, [
        h("summary", {}, [h("span", { class: "kicker blue" }, ["Søvn og præstation"]), h("span", { class: "fold-chev", "aria-hidden": "true" }, ["▸"])]),
        h("h2", {}, ["Søvn før hårde pas"]),
        h("p", { class: "sub" }, [
          "Sammenligning af søvn/HRV natten før med tempoafvigelse fra plan og gennemsnitspuls.",
        ]),
        h("p", {}, [
          "Søvnscore ↔ tempoafvigelse: " + coefficient(analysis.sleepVsPaceDelta)
          + " · søvnscore ↔ puls: " + coefficient(analysis.sleepVsHeartRate)
          + " · HRV ↔ tempoafvigelse: " + coefficient(analysis.hrvVsPaceDelta),
        ]),
      ]);
      const table = h("table", { class: "table" });
      table.append(h("thead", {}, [h("tr", {}, [
        h("th", {}, ["Pas"]), h("th", {}, ["Søvnscore"]), h("th", {}, ["HRV"]),
        h("th", {}, ["Tempo / mål"]), h("th", {}, ["Puls"]),
      ])]));
      const body = h("tbody");
      analysis.observations.slice(-6).forEach((row) => body.append(h("tr", {}, [
        h("td", {}, [row.date]),
        h("td", {}, [row.sleepScore ?? "–"]),
        h("td", {}, [row.hrv == null ? (row.hrvStatus || "–") : row.hrv + " · " + (row.hrvStatus || "")]),
        h("td", {}, [row.pace == null ? "–" : pace(row.pace) + " / " + (row.targetPace == null ? "–" : pace(row.targetPace))]),
        h("td", {}, [row.averageHr == null ? "–" : row.averageHr + " bpm"]),
      ])));
      table.append(body);
      card.append(table, h("p", { class: "note" }, [
        analysis.count + " hårde pas med tilgængelige natmålinger. Korrelation er ikke det samme som årsag.",
      ]));
      return card;
    }

    // ----- Activity details: per-km splits and HR zone time (loaded on demand) -----
    async function fillActivityExtra(activity, box) {
      if (box.dataset.loaded) return;
      box.dataset.loaded = "1";
      box.replaceChildren(zoneTime(activity));
      if (!activity.distance || activity.sport === "gym") return;
      const status = h("p", { class: "sub" }, ["Henter km-splits…"]);
      box.append(status);
      try {
        let extra = state.extra[activity.id];
        if (!extra) {
          extra = await apiGet("activity", STATIC_MODE ? String(activity.id) : "?id=" + encodeURIComponent(activity.id));
          state.extra[activity.id] = extra;
        }
        box.replaceChildren(
          zoneTime(activity, extra.hrZones),
          splitTable(extra.kmSplits || []),
          paceZoneLaps(activity, extra.laps || [], extra.lapsWarning),
        );
      } catch (error) {
        if (error instanceof MissingInSnapshot) {
          status.textContent = "Km-splits er kun med for de seneste aktiviteter i app-udgaven. Åbn aktiviteten i Garmin Connect for resten.";
          return;
        }
        status.textContent = "Kunne ikke hente splits (" + error.message + ").";
        delete box.dataset.loaded;
      }
    }
    function paceZoneLaps(activity, laps, warning) {
      const name = String(activity.name || "").toLowerCase();
      const plan = state.data && state.data.plan;
      const planned = ((plan && plan.sessions) || [])
        .find((session) => session.date === activity.date && session.status !== "extra");
      const type = String((planned && (planned.type + " " + planned.title)) || name).toLowerCase();
      const zoneKey = /intervaller|interval/.test(type) ? "interval"
        : /tærskel|threshold|tempo/.test(type) ? "threshold" : null;
      const zone = zoneKey && state.data && state.data.paceZones
        && state.data.paceZones.zones && state.data.paceZones.zones[zoneKey];
      if (!zone) return null;
      const title = zoneKey === "interval" ? "Intervaller" : "Tærskel";
      const card = h("div", { class: "splits" }, [
        h("p", { class: "sub-head" }, [
          title + " · målzone " + pace(zone.min) + "–" + pace(zone.max) + " min/km",
        ]),
      ]);
      if (!laps.length) {
        card.append(h("p", { class: "sub" }, [
          warning ? "Omgangene kunne ikke hentes (" + warning + ")." : "Ingen omgangsdata for aktiviteten.",
        ]));
        return card;
      }
      card.append(h("div", { class: "split-row head" }, ["Omgang", "Distance", "Tempo", "Målzone"].map((label) =>
        h("span", {}, [label]))));
      laps.forEach((lap, index) => {
        const splitPace = Number(lap.paceSecondsPerKm);
        const valid = Number.isFinite(splitPace) && splitPace > 0;
        const hit = valid && splitPace >= zone.min && splitPace <= zone.max;
        card.append(h("div", { class: "split-row" }, [
          h("span", {}, [lap.lap || index + 1]),
          h("span", {}, [lap.distanceM ? nf1.format(lap.distanceM / 1000) + " km" : "–"]),
          h("strong", {}, [lap.pace || "–"]),
          h("span", { class: valid ? (hit ? "good" : "warn-text") : "" },
            [valid ? (hit ? "Ramt" : "Udenfor") : "–"]),
        ]));
      });
      return card;
    }
    function zoneTime(activity, bounds) {
      const zones = activity.hrZones || [];
      const total = zones.reduce((sum, seconds) => sum + seconds, 0);
      const wrap = h("div", { class: "zone-mini" }, [h("p", { class: "sub-head" }, ["Tid i pulszoner"])]);
      if (!total) {
        wrap.append(h("p", { class: "sub" }, ["Ingen pulszoner for aktiviteten."]));
        return wrap;
      }
      zones.forEach((seconds, index) => {
        const bound = (bounds || []).find((zone) => zone.zone === index + 1);
        const name = "Z" + (index + 1) + " " + HR_ZONE_LABELS[index] + (bound && bound.fromBpm ? " · " + bound.fromBpm + "+" : "");
        const share = Math.round((seconds / total) * 100);
        const row = h("div", { class: "zone-row", "data-tip": tipText(name, [["Tid", clock(seconds)], ["Andel", share + " %"]]) }, [
          h("span", {}, [name]),
          h("div", { class: "bar" }, [h("span")]),
          h("span", {}, [clock(seconds) + " · " + share + " %"]),
        ]);
        const bar = row.querySelector(".bar span");
        bar.style.width = (seconds / total) * 100 + "%";
        bar.style.background = HR_COLORS[index];
        wrap.append(row);
      });
      return wrap;
    }
    function paceSeconds(text) {
      if (!text) return null;
      const [minutes, seconds] = String(text).split(":").map(Number);
      return Number.isFinite(minutes) && Number.isFinite(seconds) ? minutes * 60 + seconds : null;
    }
    function splitTable(splits) {
      const wrap = h("div", { class: "splits" }, [h("p", { class: "sub-head" }, ["Splits pr. km"])]);
      if (!splits.length) {
        wrap.append(h("p", { class: "sub" }, ["Ingen km-splits for aktiviteten."]));
        return wrap;
      }
      const speeds = splits.map((split) => { const p = paceSeconds(split.pace); return p ? 1000 / p : 0; });
      const fastest = Math.max(...speeds);
      const slowest = Math.min(...speeds.filter((value) => value > 0));
      wrap.append(h("div", { class: "split-row head" }, ["Km", "Tid", "Tempo", "", "Puls", "Maks", "Kadence", "Højde"].map((label) => h("span", {}, [label]))));
      splits.forEach((split, index) => {
        const kmLabel = split.distanceM < 990 ? nf1.format(split.distanceM / 1000) : String(split.km);
        const row = h("div", {
          class: "split-row",
          "data-tip": tipText("Km " + kmLabel, [["Tid", split.time], ["Tempo", (split.pace || "–") + " /km"], ["Puls", (split.avgHr ?? "–") + " (maks " + (split.maxHr ?? "–") + ")"], ["Kadence", (split.cadence ?? "–") + " spm"], ["Højde", "+" + split.elevGain + " / −" + split.elevLoss + " m"]]),
        }, [
          h("span", {}, [kmLabel]),
          h("span", {}, [split.time]),
          h("strong", {}, [split.pace || "–"]),
          h("div", { class: "pbar" }, [h("span")]),
          h("span", {}, [split.avgHr ?? "–"]),
          h("span", {}, [split.maxHr ?? "–"]),
          h("span", {}, [split.cadence ?? "–"]),
          h("span", {}, ["+" + split.elevGain + "/−" + split.elevLoss]),
        ]);
        const span = fastest - slowest;
        const fraction = speeds[index] ? (span > 0 ? 0.3 + 0.7 * (speeds[index] - slowest) / span : 1) : 0;
        row.querySelector(".pbar span").style.width = fraction * 100 + "%";
        wrap.append(row);
      });
      return wrap;
    }

    // ----- Ironman / race history view (data: races.json via /api/races) -----
    const LEG_COLORS = { swim: "#2ed9c3", bike: "#49c2ff", run: "#fc4c02", transitions: "#8d7cff" };
    const LEG_NAMES = { swim: "Svøm", bike: "Cykel", run: "Løb", transitions: "Skift" };
    async function loadRaces(refresh) {
      if (state.racesLoading) return;
      state.racesLoading = true;
      state.racesError = null;
      try {
        state.races = await apiGet("races", refresh ? "?refresh=1" : "");
      } catch (error) {
        state.racesError = error.message;
      } finally {
        state.racesLoading = false;
      }
      if (inTab("ironman", "history", "goal", "feed")) render();
    }
    function signedClock(seconds) {
      if (seconds == null) return "–";
      const sign = seconds > 0 ? "+" : seconds < 0 ? "−" : "±";
      return sign + clock(Math.abs(seconds));
    }
    function pct(fraction) {
      return fraction == null ? "–" : new Intl.NumberFormat("da-DK", { style: "percent", maximumFractionDigits: 1 }).format(fraction);
    }
    function legBlock(race, key) {
      return key === "transitions" ? race.transitions : race.splits[key];
    }
    function raceLegShares(race) {
      const legs = ["swim", "bike", "run"].map((key) => [key, (legBlock(race, key) || {}).seconds || 0]);
      const t = race.transitions && race.transitions.seconds > 0 ? race.transitions.seconds : 0;
      if (t) legs.push(["transitions", t]);
      const total = legs.reduce((s, [, v]) => s + v, 0);
      if (!total || legs.filter(([, v]) => v).length < 3) return null;
      const bar = h("div", { class: "leg-bar" }, legs.filter(([, v]) => v).map(([key, v]) => h("span", { style: "flex:" + v + ";background:" + LEG_COLORS[key], "data-tip": tipText(LEG_NAMES[key], [["Tid", clock(v)], ["Andel", pct(v / total)]]) })));
      const legend = h("div", { class: "leg-legend" }, legs.filter(([, v]) => v).map(([key, v]) => h("span", {}, [h("i", { style: "background:" + LEG_COLORS[key] }), LEG_NAMES[key] + " " + Math.round(v / total * 100) + "%"])));
      return [bar, legend];
    }
    function racePlace(r) {
      const n = String(r.race || "");
      if (/k(ø|o)benhavn|copenhagen/i.test(n)) return "København";
      return n.replace(/IRONMAN|70\.3|Marathon|Maraton|HCA|Nykredit|Telenor/gi, "").trim() || "";
    }
    function pillLink(activity, text) {
      if (!activity || !activity.url) return null;
      return h("a", { class: "pill-link", href: activity.url, target: "_blank", rel: "noopener" }, [text + " ↗"]);
    }
    function renderHistory() {
      const root = h("div");
      if (!state.races) {
        if (!state.racesError) loadRaces(false);
        root.append(h("div", { class: "loading" }, [
          h("strong", {}, [state.racesError ? "Kunne ikke hente løbsresultater" : "Henter løbsresultater"]),
          h("p", { class: "sub" }, [state.racesError || "Konkurrencer og resultater fra din historik."]),
        ]));
        return root;
      }
      const allRaces = state.races.races || [];
      const fastest = (type) => allRaces.filter((r) => r.type === type && r.finish).sort((a, b) => a.finish - b.finish)[0];
      const bestIm = fastest("ironman"), bestMar = fastest("marathon");
      const heroTile = (label, race, badge, cls) => h("div", { class: "pb-tile " + cls }, [
        h("p", { class: "pb-label" }, [label, badge ? h("span", { class: "pb-badge" }, [badge]) : null]),
        h("div", { class: "pb-time" }, [race ? race.finishDisplay : "–"]),
        h("p", { class: "pb-sub" }, [race ? race.race.replace(/^IRONMAN /, "") + " " + race.year : ""]),
      ]);
      root.append(h("section", { class: "pb-hero" }, [
        heroTile("IRONMAN", bestIm, bestIm && bestIm.finish < 9 * 3600 ? "sub 9" : null, "im"),
        heroTile("MARATHON", bestMar, bestMar && bestMar.finish < 3 * 3600 ? "sub 3" : null, "mar"),
      ]));
      const RACE_FILTERS = [["ironman", "Ironman"], ["marathon", "Marathon"], ["all", "Alle"]];
      const rf = state.raceFilter || "ironman";
      const filters = h("div", { class: "filters race-chips" });
      RACE_FILTERS.forEach(([id, label]) => {
        const n = id === "all" ? allRaces.length : allRaces.filter((r) => r.type === id).length;
        const button = h("button", { class: rf === id ? "active" : "", type: "button" }, [label + " · " + n]);
        button.addEventListener("click", () => { state.raceFilter = id; render(); });
        filters.append(button);
      });
      let races = rf === "all" ? allRaces : allRaces.filter((r) => r.type === rf);
      let bestId = null;
      root.append(filters);
      if (rf !== "all" && races.length > 1) {
        const chrono = races.filter((r) => r.finish).slice().sort((a, b) => a.date.localeCompare(b.date));
        const minF = Math.min(...chrono.map((r) => r.finish));
        root.append(h("div", { class: "timeline" }, chrono.flatMap((r, i) => {
          const node = h("div", { class: "tl-node" + (r.finish === minF ? " best" : "") }, [h("b", {}, [r.finishDisplay]), h("span", {}, [r.year]), h("em", {}, [racePlace(r)])]);
          return i ? [h("i", { class: "tl-arrow" }, ["→"]), node] : [node];
        })));
      }
      if (rf !== "all") {
        races = races.slice().sort((x, y) => (x.finish || Infinity) - (y.finish || Infinity));
        if (races[0] && races[0].finish) bestId = races[0].id;
      }
      if (!races.length) {
        root.append(h("p", { class: "empty" }, ["Ingen resultater i den her visning."]));
        return root;
      }
      const list = h("section", { class: "stack" });
      races.forEach((race, index) => {
        const best = race.id === bestId;
        const card = h("article", { class: "card race-card" + (best ? " race-best" : "") }, [
          h("div", { class: "activity-top" }, [
            h("div", {}, [
              h("p", { class: "kicker" }, [(best ? "🏆 Bedste · " : rf !== "all" ? "#" + (index + 1) + " · " : "") + (race.type === "ironman" || race.type === "70.3" ? "Triatlon" : "Løb")]),
              h("h3", {}, [race.race]),
              h("p", { class: "meta" }, [raceDateText(race) + (race.ageGroup ? " · " + race.ageGroup : "")]),
            ]),
            h("div", { class: "effort" }, [h("span", {}, ["Sluttid"]), h("strong", {}, [race.finishDisplay])]),
          ]),
        ]);
        const facts = [race.place, race.bib ? "Startnr. " + race.bib : null, race.team ? "Hold: " + race.team : null, race.athlete ? "Som " + race.athlete : null, race.approx ? "Tid ca." : null].filter(Boolean);
        if (facts.length) card.append(h("p", { class: "meta" }, [facts.join(" · ")]));
        const shares = raceLegShares(race);
        if (shares) card.append(...shares);
        if (race.note) card.append(h("p", { class: "sub" }, [race.note]));
        const splits = ["swim", "bike", "run"].filter((key) => legBlock(race, key));
        if (splits.length) {
          card.append(h("div", { class: "chips" }, splits.map((key) => {
            const split = legBlock(race, key);
            const rate = split.rate && split.rate.display ? " · " + split.rate.display : "";
            return h("b", {}, [LEG_NAMES[key] + " " + split.display + rate]);
          })));
        }
        if (race.activities) {
          const links = ["swim", "bike", "run"].map((key) => pillLink(race.activities[key], LEG_NAMES[key])).filter(Boolean);
          if (links.length) card.append(h("div", { class: "pill-links" }, [h("span", { class: "sub" }, ["Garmin"]), ...links]));
        }
        list.append(card);
      });
      root.append(list);
      return root;
    }
    function legActivityText(activity) {
      if (!activity) return null;
      const bits = [];
      if (activity.avgHr) bits.push("puls " + Math.round(activity.avgHr));
      if (activity.avgPower) bits.push(Math.round(activity.avgPower) + " W" + (activity.normPower ? " (NP " + Math.round(activity.normPower) + ")" : ""));
      return bits.join(" · ") || "Åbn";
    }
    function raceLink(activity, text) {
      if (!activity || !activity.url) return text || "–";
      return h("a", { href: activity.url, target: "_blank", rel: "noopener", "data-tip": tipText(activity.name || "Garmin-aktivitet", [
        ["Tid (Garmin)", activity.duration ? clock(activity.duration) : "–"],
        ["Distance", activity.distance ? km(activity.distance) : "–"],
        ["Gns. puls", activity.avgHr ? Math.round(activity.avgHr) + " bpm" : "–"],
        ["Max puls", activity.maxHr ? Math.round(activity.maxHr) + " bpm" : "–"],
        ["Effekt", activity.avgPower ? Math.round(activity.avgPower) + " W" + (activity.normPower ? " · NP " + Math.round(activity.normPower) + " W" : "") : "ikke målt"],
        ["", "Klik for at åbne i Garmin Connect"],
      ]) }, [(text || legActivityText(activity)) + " ↗"]);
    }
    function raceDateText(race) {
      return race.dateLabel || (longDate(race.date) + " " + race.year);
    }
    function splitBars(columns, keys) {
      const width = 760, rowH = 46, labelW = 70, valueW = 170;
      const height = keys.length * rowH;
      const max = Math.max(...keys.flatMap((key) => columns.map((race) => (legBlock(race, key) || {}).seconds || 0)));
      const inner = width - labelW - valueW - 10;
      const marks = keys.map((key, index) => {
        const y = index * rowH;
        const bars = columns.map((race, col) => {
          const block = legBlock(race, key);
          if (!block) return "";
          const latest = col === columns.length - 1;
          const w = Math.max(4, (block.seconds / max) * inner);
          const rate = block.rate ? block.rate.display : null;
          const tip = tipText(LEG_NAMES[key] + " " + race.year, [["Tid", block.display], ["Tempo/fart", rate || "–"], ["Løb", race.race + " · " + race.date]]);
          return `<g data-tip="${attr(tip)}"><rect class="hit" x="${labelW}" y="${y + 3 + col * 17}" width="${inner}" height="16"/><rect class="bar" x="${labelW}" y="${y + 5 + col * 17}" width="${w.toFixed(1)}" height="12" rx="6" fill="${LEG_COLORS[key]}" fill-opacity="${latest ? 1 : 0.35}"/></g>`;
        }).join("");
        const values = columns.map((race) => (legBlock(race, key) || {}).display || "–").join(" → ");
        return `<text x="0" y="${y + 21}" fill="#c4cbd4" font-size="13" font-family="Outfit, Segoe UI, sans-serif">${svgText(LEG_NAMES[key])}</text>${bars}
          <text x="${width}" y="${y + 21}" text-anchor="end" fill="#f6f2ea" font-size="16" font-family="Barlow Condensed, Arial Narrow, sans-serif">${svgText(values)}</text>`;
      }).join("");
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img">${marks}</svg>`;
      return wrap.firstChild;
    }
    function waterfall(previous, latest, comparison) {
      const width = 760, height = 300, pad = { l: 56, r: 10, t: 26, b: 40 };
      const steps = [{ label: previous.year, total: previous.finish, kind: "total-prev", race: previous }];
      let level = previous.finish;
      comparison.legs.forEach((leg) => {
        steps.push({ label: LEG_NAMES[leg.key], from: level, to: level + leg.delta, leg });
        level += leg.delta;
      });
      steps.push({ label: latest.year, total: latest.finish, kind: "total-cur", race: latest });
      const values = steps.flatMap((step) => step.total != null ? [step.total] : [step.from, step.to]);
      const lo = Math.floor((Math.min(...values) - 300) / 600) * 600;
      const hi = Math.ceil((Math.max(...values) + 120) / 600) * 600;
      const y = (v) => pad.t + (hi - v) / (hi - lo) * (height - pad.t - pad.b);
      const slot = (width - pad.l - pad.r) / steps.length;
      const bw = Math.min(70, slot * 0.58);
      let grid = "";
      for (let v = lo; v <= hi; v += 600) {
        grid += `<line x1="${pad.l}" x2="${width - pad.r}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(244,239,230,0.07)"/>
          <text x="${pad.l - 8}" y="${y(v) + 4}" text-anchor="end" fill="#6d7782" font-size="11" font-family="Outfit, Segoe UI, sans-serif">${clock(v).replace(/:00$/, "")}</text>`;
      }
      const marks = steps.map((step, index) => {
        const x = pad.l + slot * index + (slot - bw) / 2;
        let top, bottom, fill, value, tip;
        if (step.total != null) {
          top = y(step.total); bottom = y(lo);
          fill = step.kind === "total-cur" ? "#fc4c02" : "rgba(154,163,174,0.55)";
          value = clock(step.total);
          tip = tipText(step.race.race + " " + step.race.year, [["Sluttid", clock(step.total)], ["Point", step.race.points != null ? nf.format(step.race.points) : "–"]]);
        } else {
          top = y(Math.max(step.from, step.to)); bottom = y(Math.min(step.from, step.to));
          fill = step.leg.delta <= 0 ? "#3ee08f" : "#ff5d73";
          value = signedClock(step.leg.delta);
          tip = tipText(LEG_NAMES[step.leg.key], [[previous.year, clock(step.leg.before)], [latest.year, clock(step.leg.after)], ["Forskel", signedClock(step.leg.delta)], ["Andel af forbedringen", pct(step.leg.share)]]);
        }
        const h_ = Math.max(3, bottom - top);
        const next = steps[index + 1];
        const joinV = step.total != null ? step.total : step.to;
        const join = next ? `<line x1="${x + bw}" x2="${x + slot}" y1="${y(joinV)}" y2="${y(joinV)}" stroke="rgba(244,239,230,0.25)" stroke-dasharray="3 3"/>` : "";
        return `<g data-tip="${attr(tip)}"><rect class="hit" x="${x - 6}" y="${pad.t - 20}" width="${bw + 12}" height="${height - pad.t - pad.b + 20}"/>
          <rect class="bar" x="${x}" y="${top}" width="${bw}" height="${h_}" rx="5" fill="${fill}"/>
          <text x="${x + bw / 2}" y="${top - 7}" text-anchor="middle" fill="#f6f2ea" font-size="15" font-family="Barlow Condensed, Arial Narrow, sans-serif">${svgText(value)}</text>
          <text x="${x + bw / 2}" y="${height - pad.b + 20}" text-anchor="middle" fill="#9aa3ae" font-size="12" font-family="Outfit, Segoe UI, sans-serif">${svgText(step.label)}</text></g>${join}`;
      }).join("");
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img">${grid}${marks}</svg>`;
      return wrap.firstChild;
    }
    function shareBar(comparison) {
      const gains = comparison.legs.filter((leg) => leg.delta < 0);
      const total = gains.reduce((sum, leg) => sum - leg.delta, 0);
      const width = 760, height = 30;
      let x = 0;
      const segs = gains.map((leg) => {
        const w = (-leg.delta / total) * width;
        const seg = `<g data-tip="${attr(tipText(LEG_NAMES[leg.key], [["Sparet", clock(-leg.delta)], ["Andel af netto " + clock(-comparison.finishDelta), pct(leg.share)]]))}"><rect class="bar" x="${x.toFixed(1)}" y="4" width="${Math.max(2, w - 2).toFixed(1)}" height="22" rx="6" fill="${LEG_COLORS[leg.key]}"/></g>`;
        x += w;
        return seg;
      }).join("");
      const wrap = h("div");
      wrap.innerHTML = `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img">${segs}</svg>`;
      return wrap.firstChild;
    }
    function renderIronman() {
      const root = h("div");
      if (!state.races) {
        if (!state.racesError) loadRaces(false);
        root.append(h("div", { class: "loading" }, [h("strong", {}, [state.racesError ? "Kunne ikke hente løb" : "Henter løb"]),
          h("p", { class: "sub" }, [state.racesError ? state.racesError : "Resultater fra races.json og Garmin-aktiviteter fra løbsdagene."])]));
        return root;
      }
      const payload = state.races;
      const byId = Object.fromEntries(payload.races.map((race) => [race.id, race]));
      const latest = byId[payload.latestId];
      if (!latest) {
        root.append(h("p", { class: "empty" }, ["Ingen løb endnu. Tilføj resultater i races.json i projektmappen."]));
        return root;
      }
      const previous = payload.previousId ? byId[payload.previousId] : null;
      const comparison = payload.comparison;
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Seneste løb"]), h("h2", {}, [latest.race + " · " + raceDateText(latest) + (latest.ageGroup ? " · " + latest.ageGroup : "")])]),
      ]));
      const finishCard = h("article", { class: "card" }, [
        h("p", { class: "kicker" }, ["Sluttid " + latest.year]),
        h("div", { class: "figure xl" }, [latest.finishDisplay]),
        h("p", { class: "sub" }, [latest.race + (latest.ageGroup ? " · " + latest.ageGroup : "")]),
      ]);
      const cards = [finishCard];
      if (comparison && previous) {
        const best = comparison.legs.filter((leg) => leg.key !== "transitions").sort((a, b) => a.delta - b.delta)[0];
        cards.push(
          h("article", { class: "card", "data-tip": tipText("Forbedring", [[previous.year, previous.finishDisplay], [latest.year, latest.finishDisplay], ["Forskel", signedClock(comparison.finishDelta)]]) }, [
            h("p", { class: "kicker blue" }, ["Forbedring"]),
            h("div", { class: "figure lg " + gapClass(comparison.finishDelta) }, [signedClock(comparison.finishDelta)]),
            h("p", { class: "sub" }, ["vs " + previous.year + " (" + previous.finishDisplay + ")"]),
          ]),
          h("article", { class: "card" }, [
            h("p", { class: "kicker blue" }, ["Point"]),
            h("div", { class: "figure lg" }, [latest.points != null ? nf.format(latest.points) : "–"]),
            h("p", { class: "sub" }, [comparison.pointsDelta != null ? (comparison.pointsDelta >= 0 ? "+" : "−") + nf.format(Math.abs(comparison.pointsDelta)) + " vs " + previous.year : "Ingen point"]),
          ]),
          best ? h("article", { class: "card" }, [
            h("p", { class: "kicker blue" }, ["Største spring"]),
            h("div", { class: "figure lg gap-neg" }, [best.label + " " + signedClock(best.delta)]),
            h("p", { class: "sub" }, [pct(best.share) + " af forbedringen"]),
          ]) : plainStat("Største spring", "–", "Ingen splits"),
        );
      } else {
        cards.push(plainStat("Point", latest.points != null ? nf.format(latest.points) : "–", "Seneste løb"),
          plainStat("Løb i alt", String(payload.count), "i races.json"),
          plainStat("Skift", latest.transitions ? latest.transitions.display : "–", "Sluttid minus splits"));
      }
      root.append(h("section", { class: "hero" }, cards));

      // Split comparison table + bars
      const columns = previous && comparison ? [previous, latest] : [latest];
      const keys = ["swim", "bike", "run", "transitions"].filter((key) => columns.some((race) => legBlock(race, key)));
      if (keys.length) {
        const deltaByKey = Object.fromEntries((comparison ? comparison.legs : []).map((leg) => [leg.key, leg]));
        const head = h("tr", {}, [h("th", {}, ["Disciplin"]), ...columns.map((race) => h("th", { class: "num" }, [race.year])),
          comparison ? h("th", { class: "num" }, ["Forskel"]) : null, h("th", { class: "num" }, ["Tempo / fart"]), h("th", {}, ["Garmin " + latest.year])]);
        const body = keys.map((key) => {
          const leg = deltaByKey[key];
          const rates = columns.map((race) => { const b = legBlock(race, key); return b && b.rate ? b.rate.display : null; }).filter(Boolean);
          const meters = (legBlock(latest, key) || {}).meters;
          const tipRows = columns.map((race) => [race.year, (legBlock(race, key) || {}).display || "–"]);
          if (leg) tipRows.push(["Forskel", signedClock(leg.delta)], ["Andel af forbedringen", pct(leg.share)]);
          if (meters) tipRows.push(["Distance", km(meters)]);
          if (key === "transitions") tipRows.push(["Beregning", "Sluttid − (svøm + cykel + løb)"]);
          return h("tr", { "data-tip": tipText(LEG_NAMES[key], tipRows) }, [
            h("td", { class: "leg" }, [h("i", { style: "background:" + LEG_COLORS[key] }), LEG_NAMES[key], meters ? h("span", { class: "sub" }, [" · " + km(meters).replace(",00", "")]) : null]),
            ...columns.map((race) => h("td", { class: "num" }, [(legBlock(race, key) || {}).display || "–"])),
            comparison ? h("td", { class: "delta " + (leg ? gapClass(leg.delta) : "") }, [leg ? signedClock(leg.delta) : "–"]) : null,
            h("td", { class: "num" }, [rates.length ? rates.join(" → ") : "–"]),
            h("td", {}, [key === "transitions" ? "–" : (latest.activities[key] ? raceLink(latest.activities[key]) : h("span", { class: "sub" }, ["Ingen aktivitet"]))]),
          ]);
        });
        const total = h("tr", {}, [h("td", { class: "leg" }, ["I alt"]), ...columns.map((race) => h("td", { class: "num" }, [h("b", {}, [race.finishDisplay])])),
          comparison ? h("td", { class: "delta " + gapClass(comparison.finishDelta) }, [signedClock(comparison.finishDelta)]) : null, h("td", {}, []), h("td", {}, [])]);
        root.append(h("article", { class: "card", style: "margin-bottom:14px" }, [
          h("h2", {}, ["Splits " + columns.map((race) => race.year).join(" → ")]),
          h("p", { class: "sub" }, ["Svøm pr. 100 m, cykel i km/t, løb pr. km. Skift er sluttid minus de tre discipliner. Lys søjle er " + (columns.length > 1 ? columns[0].year + ", fuld farve " + latest.year : latest.year) + "."]),
          h("div", { class: "scroll-x" }, [h("table", { class: "table race-table" }, [h("thead", {}, [head]), h("tbody", {}, [...body, total])])]),
          h("div", { style: "margin-top:14px" }, [splitBars(columns, keys)]),
        ]));
      }

      // Where the time came from
      if (comparison && comparison.complete && previous) {
        const shares = h("div", { class: "share-list" }, comparison.legs.map((leg) => h("div", { "data-tip": tipText(LEG_NAMES[leg.key], [["Forskel", signedClock(leg.delta)], ["Andel", pct(leg.share)]]) }, [
          h("span", {}, [h("i", { style: "background:" + LEG_COLORS[leg.key] }), LEG_NAMES[leg.key]]),
          h("b", { class: gapClass(leg.delta) }, [signedClock(leg.delta) + " · " + pct(leg.share)]),
        ])));
        root.append(h("section", { class: "split" }, [
          h("article", { class: "card" }, [
            h("h2", {}, ["Hvor kom tiden fra"]),
            h("p", { class: "sub" }, ["Fra " + previous.finishDisplay + " til " + latest.finishDisplay + ": grøn sparede tid, rød kostede tid. Aksen starter ikke ved 0."]),
            waterfall(previous, latest, comparison),
          ]),
          h("article", { class: "card" }, [
            h("h2", {}, ["Fordeling af " + clock(-comparison.finishDelta)]),
            h("p", { class: "sub" }, ["Andel af netto-forbedringen pr. disciplin. Skift tæller negativt."]),
            shareBar(comparison),
            shares,
          ]),
        ]));
      }

      // Garmin legs for every race
      const legRows = [];
      payload.races.forEach((race) => {
        ["swim", "bike", "run"].forEach((key) => {
          if (!race.splits[key] && !race.activities[key]) return;
          const activity = race.activities[key];
          legRows.push(h("tr", {}, [
            h("td", {}, [race.year]),
            h("td", { class: "leg" }, [h("i", { style: "background:" + LEG_COLORS[key] }), LEG_NAMES[key]]),
            h("td", {}, [activity ? raceLink(activity, activity.name || "Aktivitet") : h("span", { class: "sub" }, ["Ingen Garmin-aktivitet fundet"])]),
            h("td", { class: "num" }, [activity && activity.duration ? clock(activity.duration) : "–"]),
            h("td", { class: "num" }, [activity && activity.avgHr ? Math.round(activity.avgHr) + " bpm" : "–"]),
            h("td", { class: "num" }, [activity && activity.avgPower ? Math.round(activity.avgPower) + " W" + (activity.normPower ? " · NP " + Math.round(activity.normPower) : "") : "–"]),
          ]));
        });
      });
      if (legRows.length) {
        root.append(h("article", { class: "card", style: "margin-bottom:14px" }, [
          h("h2", {}, ["Garmin-data fra løbsdagene"]),
          h("p", { class: "sub" }, ["Fundet automatisk ud fra dato (multisport-dele medtaget). Uret måler lidt andre tider end den officielle chiptid. Effekt kun hvor den er målt."]),
          foldTable("Vis løbsdagsdata (" + legRows.length + ")", h("table", { class: "table race-table" }, [
            h("thead", {}, [h("tr", {}, [h("th", {}, ["År"]), h("th", {}, ["Disciplin"]), h("th", {}, ["Aktivitet"]), h("th", { class: "num" }, ["Tid (ur)"]), h("th", { class: "num" }, ["Gns. puls"]), h("th", { class: "num" }, ["Effekt"])])]),
            h("tbody", {}, legRows),
          ])),
        ]));
      }

      // History
      root.append(h("article", { class: "card" }, [
        h("h2", {}, ["Alle løb"]),
        h("p", { class: "sub" }, ["Tilføj flere løb i races.json (race, date, finish og evt. swim_s / bike_s / run_s, points, age_group, type)."]),
        foldTable("Vis alle løb (" + payload.races.length + ")", h("table", { class: "table race-table" }, [
          h("thead", {}, [h("tr", {}, [h("th", {}, ["Dato"]), h("th", {}, ["Løb"]), h("th", { class: "num" }, ["Sluttid"]), h("th", { class: "num" }, ["Point"]),
            h("th", { class: "num" }, ["Svøm"]), h("th", { class: "num" }, ["Cykel"]), h("th", { class: "num" }, ["Løb"]), h("th", { class: "num" }, ["Skift"])])]),
          h("tbody", {}, payload.races.map((race) => h("tr", {}, [
            h("td", {}, [race.dateLabel || race.date]), h("td", {}, [race.race + (race.ageGroup ? " · " + race.ageGroup : "")]),
            h("td", { class: "num" }, [h("b", {}, [race.finishDisplay])]), h("td", { class: "num" }, [race.points != null ? nf.format(race.points) : "–"]),
            ...["swim", "bike", "run"].map((key) => h("td", { class: "num" }, [race.splits[key] ? race.splits[key].display : "–"])),
            h("td", { class: "num" }, [race.transitions ? race.transitions.display : "–"]),
          ]))),
        ])),
      ]));
      if (payload.warnings && payload.warnings.length) root.append(h("p", { class: "note" }, ["Garmin: " + payload.warnings.join(", ")]));
      return root;
    }

    // ----- Goal view -----
    function signed(seconds) {
      if (seconds == null) return "–";
      const sign = seconds > 0 ? "+" : seconds < 0 ? "−" : "±";
      return sign + Math.abs(Math.round(seconds)) + " s";
    }
    function gapClass(seconds) {
      return seconds > 0 ? "gap-pos" : "gap-neg";
    }
    function goalCard(kicker, block, note) {
      if (!block) return plainStat(kicker, "–", note || "Ingen data");
      const fixed = block.source === "Rettet";
      const chip = fixed
        ? h("span", { class: "tag fixed", style: "margin-left:6px", "data-tip": tipText("Rettet rekord", [["Note", block.note || "–"], ["Garmin viste", block.garminDisplay || "–"]]) }, ["Rettet"])
        : null;
      return h("article", { class: "card" }, [
        h("p", { class: "kicker blue" }, [kicker, chip]),
        h("div", { class: "figure lg" }, [clock(block.seconds)]),
        h("p", { class: "sub" }, [pace(block.pace) + " /km" + (block.date ? " · " + block.date : "")]),
        h("p", { class: "sub" }, [
          "Til målet: ",
          h("b", { class: gapClass(block.gap) }, [signed(block.gap)]),
          " · ",
          h("b", { class: gapClass(block.gapPace) }, [signed(block.gapPace) + "/km"]),
        ]),
      ]);
    }
    function renderGoal(data) {
      const goals = (data.goals && data.goals.length) ? data.goals : (data.goal ? [data.goal] : []);
      const primary = goals.find((goal) => goal.primary) || goals[0];
      const root = renderPrimaryGoal(data, primary);
      return root;
    }
    function renderSecondaryGoal(goal) {
      const block = h("div", { class: "goal-block" });
      const distance = goal.distanceLabel || "distance";
      block.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Mål"]), h("h2", {}, [goal.label + (goal.goalDate ? " · " + longDate(goal.goalDate) : " · uden dato")])]),
      ]));
      const target = h("article", { class: "card" }, [
        h("p", { class: "kicker" }, ["Målet"]),
        h("div", { class: "figure xl" }, [clock(goal.goalSeconds)]),
        h("p", { class: "sub" }, [pace(goal.goalPace) + " /km"]),
        h("p", { class: "sub" }, [goal.daysLeft != null ? Math.max(0, goal.daysLeft) + " dage tilbage" : "Løbende mål uden dato"]),
      ]);
      const gap = goal.best
        ? h("article", { class: "card" }, [
            h("p", { class: "kicker blue" }, ["Gab til målet"]),
            h("div", { class: "figure lg " + gapClass(goal.best.gap) }, [signed(goal.best.gap)]),
            h("p", { class: "sub" }, [signed(goal.best.gapPace) + "/km ud fra PR"]),
            goal.recent ? h("p", { class: "sub" }, ["8 uger: " + signed(goal.recent.gap)]) : null,
          ])
        : plainStat("Gab til målet", "–", "Ingen PR endnu");
      block.append(h("section", { class: "hero" }, [
        target,
        goalCard(distance + " PR", goal.best),
        goalCard("Bedste 8 uger", goal.recent, "Ingen " + distance + "-split de seneste 8 uger"),
        gap,
      ]));
      const chartCard = h("article", { class: "card" }, [
        h("h2", {}, ["Bedste " + distance + " pr. måned"]),
        h("p", { class: "sub" }, ["Hurtigste gyldige " + distance + "-split pr. måned, seneste 12 måneder. Tryk på et punkt for detaljer."]),
      ]);
      if (!state.records) {
        chartCard.append(h("p", { class: "sub" }, [state.recordsError ? "Kunne ikke hente historik (" + state.recordsError + ")." : "Henter historik…"]));
        if (!state.recordsError) loadRecords(false);
      } else {
        const monthly = ((state.records.monthly || {})[goal.distance] || []);
        chartCard.append(monthPaceChart(monthly, goal, state.data && state.data.date));
      }
      block.append(chartCard);
      return block;
    }
    function renderPrimaryGoal(data, goal) {
      const root = h("div");
      if (!goal) {
        root.append(h("p", { class: "empty" }, ["Ingen måldata."]));
        return root;
      }
      const days = (iso) => iso ? Math.round((new Date(iso + "T12:00:00") - new Date(data.date + "T12:00:00")) / 864e5) : null;
      const goalTile = (o) => {
        const gap = o.pr != null ? o.pr - o.goal : null;
        const prog = o.pr ? Math.max(0, Math.min(100, o.goal / o.pr * 100)) : 0;
        const d = days(o.date);
        const bar = h("div", { class: "mg-bar" }, [h("span", { style: "width:" + prog.toFixed(1) + "%;background:" + o.color + ";box-shadow:0 0 10px " + o.color })]);
        return h("article", { class: "card mg-card", style: "--mg:" + o.color }, [
          h("div", { class: "mg-top" }, [h("p", { class: "mg-label" }, [o.label]), o.chip ? h("span", { class: "mg-chip muted" }, [o.chip]) : d != null && d >= 0 ? h("span", { class: "mg-chip" }, [h("b", {}, [String(d)]), " dage"]) : h("span", { class: "mg-chip muted" }, [o.when || "Løbende"])]),
          h("div", { class: "mg-goal" }, [o.goalText]),
          h("p", { class: "mg-sub" }, [o.hideDate && o.pace ? o.pace + " /km" : (o.date ? longDate(o.date) + " " + o.date.slice(0, 4) : "Uden dato") + (o.pace ? " · " + o.pace + " /km" : "")]),
          bar,
          h("div", { class: "mg-row" }, [h("span", {}, ["PR ", h("b", {}, [o.prText || "–"]), o.prNote ? h("em", {}, [" " + o.prNote]) : null]), gap != null ? h("span", { class: gap > 0 ? "mg-gap" : "mg-gap ok" }, [gap > 0 ? "+" + (gap >= 60 ? clock(gap) : gap + " s") : "Nået"]) : null]),
          o.extra || null,
        ]);
      };
      const goals = (data.goals && data.goals.length) ? data.goals : [goal];
      const km1 = goals.find((g) => g !== goal && /1\s*km/i.test(String(g.distanceLabel || g.label || "")));
      if (!state.races && !state.racesError) loadRaces(false);
      const mar = ((state.races && state.races.races) || []).filter((r) => r.type === "marathon" && r.finish).sort((a, b) => a.finish - b.finish)[0];
      const splits = h("details", { class: "mg-splits" }, [h("summary", {}, ["Km-splits"]), h("div", { class: "pace-steps" }, [1, 2, 3, 4, 5].map((index) => h("span", {}, ["km " + index, h("b", {}, [clock(goal.goalPace * index)])])))]);
      const mgoal = 3 * 3600 + 30 * 60; // TILPAS: maratonmål
      const fcM = (data.forecasts || {}).marathon;
      const fuelM = (data.fuel || {}).marathon;
      const milanoExtra = h("div", {}, [
        fcM ? h("div", { class: "mg-row" }, [h("span", {}, ["Lige nu ", h("b", {}, [fcM.range])]), h("span", { class: "mg-gap" + (fcM.onTrack ? " ok" : "") }, [fcM.confidence + " % sikker"])]) : null,
        fuelM ? h("details", { class: "mg-splits" }, [h("summary", {}, ["Væskeplan"]), h("div", { class: "pace-steps" }, [
          h("span", {}, ["Kulhydrat", h("b", {}, [nf1.format(fuelM.carbsPerKm) + " g/km"])]),
          h("span", {}, ["Væske", h("b", {}, [fuelM.fluidPerKm + " ml/km"])]),
          h("span", {}, ["I alt", h("b", {}, [fuelM.carbsTotal + " g"])]),
        ]), ...fuelM.lines.map((line) => h("p", { class: "mg-sub" }, [line]))]) : null,
      ]);
      root.append(h("div", { class: "section-head" }, [h("div", {}, [h("p", { class: "kicker" }, ["Plan & mål"]), h("h2", {}, ["Mine mål"])])]));
      root.append(h("section", { class: "mg-grid" }, [
        goalTile({ label: "5 KM", hideDate: true, chip: "Mål 2026", goalText: "sub " + clock(goal.goalSeconds), date: goal.goalDate, pace: pace(goal.goalPace), pr: goal.best ? Math.round(goal.best.seconds) : null, prText: goal.best ? clock(goal.best.seconds) : null, goal: goal.goalSeconds, color: "#fc4c02", extra: splits }),
        km1 ? goalTile({ label: "1 KM", goalText: "sub " + clock(km1.goalSeconds), when: "Mål 2026", pr: km1.best ? Math.round(km1.best.seconds) : null, prText: km1.best ? clock(km1.best.seconds) : null, prNote: km1.best && km1.best.source === "Rettet" ? "(rettet)" : "", goal: km1.goalSeconds, color: "#2ef2ff" }) : null,
        goalTile({ label: "MARATON", chip: "Mål", goalText: "dit mål", date: "2099-06-01", pace: pace(mgoal / 42.195), pr: mar ? mar.finish : null, prText: mar ? mar.finishDisplay : null, prNote: mar ? "(" + (mar.race.includes("København") ? "CPH" : mar.race) + " " + mar.year + ")" : "", goal: mgoal, color: "#a855f7", extra: milanoExtra }),
      ]));
      const gk = latestGrok({ goalSeconds: goal.goalSeconds });
      const gm = goal.predicted && goal.predicted.seconds;
      const fc5 = (data.forecasts || {})["5k"];
      const num = (label, sec, color, note) => h("div", { class: "fk-num", style: "--c:" + color }, [h("span", {}, [label]), h("b", {}, [sec ? clock(sec) : "–"]), h("i", {}, [note || (sec ? signed(sec - goal.goalSeconds) + " til mål" : "")])]);
      const fkCard = h("article", { class: "card fk-simple" }, [
        h("h2", {}, ["5 km mod sub " + clock(goal.goalSeconds)]),
        h("div", { class: "fk-nums" }, [num("Bedste tid", goal.best && goal.best.seconds, "#fc4c02"), num("Garmin", gm, "#49c2ff"), num("Grok", (gk && gk.seconds) || (fc5 && fc5.seconds), "#ff4fa3", fc5 ? fc5.range + " · " + fc5.confidence + " % sikker" : null)]),
        gk && gk.rationale ? h("p", { class: "sub fk-why" }, [h("b", { style: "color:#ff4fa3" }, ["Grok: "]), gk.rationale.length > 170 ? gk.rationale.slice(0, 167).replace(/\s+\S*$/, "") + " …" : gk.rationale]) : null,
        fc5 && fc5.parts && fc5.parts.intervaller ? h("p", { class: "sub fk-why" }, ["Intervaller tæller med: " + clock(fc5.parts.intervaller) + (fc5.intervalSession ? " fra " + fc5.intervalSession.reps + " gentagelser " + fc5.intervalSession.date : "") + ", vægtet lavt." + ((fc5.notes || []).length ? " " + fc5.notes.join(". ") + "." : "")]) : null,
      ]);
      const KEY = [/5×1000 m @3:28/, /6×1000 m @3:26/, /Test: 5 km/, /3×1600 m @3:28/, /4×2 km @3:47/, /5×1000 m @3:24/, /3 km @3:35/];
      const ps = (data.plan && data.plan.sessions) || [];
      const keys = KEY.map((re) => ps.find((x) => re.test(x.title || ""))).filter(Boolean);
      const isDone = (x) => DONE_STATUSES.has(x.status) || !!x.runs || (x.date < data.date && (data.activities || []).some((a) => a.date === x.date && a.sport === "run"));
      const doneN = keys.filter(isDone).length;
      const kp = h("article", { class: "card kp-card" }, [
        h("div", { class: "kp-head" }, [h("h2", {}, ["Nøglepas der viser du er klar"]), h("span", { class: "kp-count" }, [doneN + " af " + keys.length + " gennemført"])]),
        h("div", { class: "kp-bar" }, [h("span", { style: "width:" + (keys.length ? doneN / keys.length * 100 : 0).toFixed(0) + "%" })]),
        h("ul", { class: "kp-list" }, keys.map((x) => {
          const t = String(x.title).replace(/^\S+\s/, "");
          const m = t.match(/@(\d:\d\d)/);
          const tp = /Test/.test(t) ? pace(goal.goalPace) : m ? m[1] : "–";
          const name = t.replace(/\s*@\d:\d\d/, "").replace(/\s*\(.*?\)/, "");
          return h("li", { class: isDone(x) ? "done" : "" }, [h("span", { class: "kp-mark" }, [isDone(x) ? "✓" : ""]), h("span", { class: "kp-name" }, [name]), h("b", {}, [tp + " /km"])]);
        })),
      ]);
      root.append(fkCard);
      root.append(kp);
      return root;
    }

    // ----- Shoes: shoes.json via data.shoes; each plan session carries a shoe id -----
    const SHOE_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 16.5V10c0-.8.7-1.3 1.4-1.1l2.4.7c.6.2 1.2-.1 1.5-.6L9.3 6c.3-.5.9-.7 1.4-.4l1.6.9-1.1 1.9M12.3 6.5l1.4 2.6c.6 1.1 1.7 1.9 3 2.1l2.6.5c1.5.3 2.6 1.6 2.6 3.1v1.7"/><path d="M2.5 16.5h19.1v1.2c0 .7-.6 1.3-1.3 1.3H4.2c-.9 0-1.7-.8-1.7-1.7v-.8zM10.3 9.5l1.5-.8M11.6 11.6l1.6-.9"/></svg>';
    function shoeList(data) {
      return (data && data.shoes && data.shoes.shoes) || [];
    }
    function shoeById(data, id) {
      return shoeList(data).find((shoe) => shoe.id === id) || null;
    }
    function shoeShort(shoe) {
      return shoe.brand && shoe.name.startsWith(shoe.brand + " ") ? shoe.name.slice(shoe.brand.length + 1) : shoe.name;
    }
    function isRaceShoe(shoe) {
      return (shoe.use_for || []).some((use) => use === "Løb" || use === "Test");
    }
    function shoeChip(data, session) {
      const shoe = session && session.shoe ? shoeById(data, session.shoe) : null;
      if (!shoe) return null;
      const chip = h("span", { class: "shoe-chip" + (isRaceShoe(shoe) ? " race" : ""), title: "Anbefalet sko: " + shoe.name, "aria-label": "Sko: " + shoe.name });
      chip.innerHTML = SHOE_SVG;
      chip.append(document.createTextNode(shoeShort(shoe)));
      return chip;
    }
    function detailShoe(data, session) {
      const shoe = session && session.shoe ? shoeById(data, session.shoe) : null;
      if (!shoe) return null;
      const box = h("div", { class: "detail-shoe" + (isRaceShoe(shoe) ? " race" : "") });
      box.innerHTML = SHOE_SVG;
      box.append(h("div", {}, [h("b", {}, ["Sko: " + shoe.name]), h("span", {}, [shoe.role || ""])]));
      return box;
    }
    function renderShoes(data) {
      const root = h("div");
      const info = data.shoes;
      const shoes = shoeList(data);
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Udstyr"]), h("h2", {}, ["Sko"])]),
        info && info.planFirst ? h("p", { class: "note" }, ["Planlagte km i 5K-planen " + longDate(info.planFirst) + " – " + longDate(info.planLast)]) : null,
      ]));
      if (!shoes.length) {
        root.append(h("article", { class: "card" }, [h("h2", {}, ["Ingen sko"]), h("p", { class: "sub" }, ["Læg en shoes.json i projektmappen (eller sæt SHOES_PATH)."])]));
        return root;
      }
      const grid = h("section", { class: "shoe-grid" });
      shoes.forEach((shoe) => {
        const race = isRaceShoe(shoe);
        const icon = h("div", { class: "shoe-icon" + (race ? " race" : "") });
        icon.innerHTML = SHOE_SVG;
        const garmin = shoe.garminKm != null;
        const stats = [
          garmin ? h("div", {}, [h("b", {}, [nf1.format(shoe.garminKm) + " km"]), h("span", {}, ["Garmin i alt"])]) : null,
          h("div", {}, [h("b", {}, [nf1.format(shoe.plannedKm) + " km"]), h("span", {}, ["Planlagt i alt"])]),
          h("div", {}, [h("b", {}, [nf1.format(shoe.remainingKm) + " km"]), h("span", {}, ["Tilbage i planen"])]),
          garmin ? null : h("div", {}, [h("b", {}, [String(shoe.plannedSessions)]), h("span", {}, ["Løbepas"])]),
        ].filter(Boolean);
        const meta = [];
        if (shoe.purchase_date) meta.push("Købt " + longDate(shoe.purchase_date));
        if (shoe.price) meta.push(nf.format(shoe.price) + " " + (shoe.currency === "DKK" || !shoe.currency ? "kr" : shoe.currency));
        const types = (shoe.types || []).map((item) => item.type + " ×" + item.count).join(" · ");
        grid.append(h("article", { class: "card shoe-card", "data-shoe": shoe.id }, [
          h("div", { class: "shoe-head" }, [icon, h("div", {}, [h("div", { class: "brand" }, [shoe.brand || ""]), h("h3", {}, [shoe.name])])]),
          h("p", { class: "role" }, [shoe.role || ""]),
          h("div", { class: "uses" }, (shoe.use_for || []).map((use) => h("span", { class: "type " + use }, [use])).concat(race ? [h("span", { class: "tag hard" }, ["Spar til konkurrence"])] : [])),
          h("div", { class: "shoe-stats" }, stats),
          shoe.wearWarning ? h("p", { class: "bad" }, ["Advarsel: " + nf1.format(shoe.garminKm) + " km registreret på skoen — overvej udskiftning ved 600 km."]) : null,
          shoe.kmToWarning != null && shoe.kmToWarning > 0 ? h("p", { class: "shoe-meta" }, [nf1.format(shoe.kmToWarning) + " km til advarselsgrænsen på 600 km."]) : null,
          h("div", { class: "shoe-share" + (race ? " race" : ""), title: shoe.share + " % af planens km" }, [h("i", { style: "width:" + Math.max(2, shoe.share) + "%" })]),
          h("p", { class: "shoe-meta" }, [shoe.share + " % af planens km" + (types ? " · " + types : "")]),
          shoe.next ? h("p", { class: "shoe-meta" }, ["Næste gang: " + dayLabel(data, shoe.next.date) + " – " + shoe.next.title]) : null,
          shoe.notes ? h("p", { class: "shoe-notes" }, [shoe.notes]) : null,
          meta.length ? h("p", { class: "shoe-meta" }, [meta.join(" · ")]) : null,
        ]));
      });
      root.append(grid);
      const gearText = info.gearStatus === "ok"
        ? "Garmin-km kommer fra Garmin Connect (udstyr). Planlagte km er planens estimater inkl. opvarmning og nedkøling."
        : "Garmin Connect har ingen sko registreret under Udstyr, så her vises planlagte km fra planen (estimater inkl. opvarmning og nedkøling). Tilføj skoene i Garmin Connect, så vises de faktiske km automatisk.";
      root.append(h("p", { class: "note" }, [gearText + " Skoen til hvert pas vælges ud fra pastypen i shoes.json."]));
      return root;
    }

    // ----- Plan view: whole plan by week, "Næste pas", tappable sessions -----
    const STATUS_LABEL = {
      completed: "Gennemført", missed: "Misset", too_hard: "Rolig tur for hård", planned: "Planlagt",
      today: "I dag", extra: "Ekstra løb", optional: "Valgfri – ikke logget",
    };
    function planSessions(data) {
      const plan = data && data.plan;
      return (plan && plan.available && plan.sessions) || [];
    }
    function sessionByDate(data, iso) {
      return planSessions(data).find((session) => session.date === iso) || null;
    }
    function weekdayShort(iso) {
      return new Intl.DateTimeFormat("da-DK", { weekday: "short" }).format(new Date(iso + "T12:00:00")).replace(".", "");
    }
    function shortRange(start, end) {
      if (!start || !end) return "–";
      const a = dayBits(start);
      const b = dayBits(end);
      return a.m === b.m ? a.n + ".–" + b.n + ". " + b.m : a.n + ". " + a.m + " – " + b.n + ". " + b.m;
    }
    function sessionMeta(session) {
      const bits = [];
      if (session.est_distance_km) bits.push(nf1.format(session.est_distance_km) + " km");
      if (session.est_duration_min) bits.push("ca. " + session.est_duration_min + " min");
      if (session.target_pace && session.hard) bits.push(session.target_pace);
      return bits.join(" · ");
    }
    function dayLabel(data, iso) {
      const diff = Math.round((new Date(iso + "T12:00:00") - new Date(data.date + "T12:00:00")) / 86400000);
      if (diff === 0) return "I dag";
      if (diff === 1) return "I morgen";
      return longDate(iso).replace(/^./, (c) => c.toUpperCase());
    }
    function openSession(iso) {
      if (state.detail === iso) return;
      state.detail = iso;
      state.detailPushed = true;
      history.pushState({ detail: iso }, "", hashFor(iso));
      syncDetail();
    }
    const DONE_STATUSES = new Set(["completed", "too_hard"]);
    const REST_TYPES = new Set(["Hvile", "Styrke"]);
    function todaySessionDone(data, session) {
      if (!session) return false;
      if (DONE_STATUSES.has(session.status) || session.runs) return true;
      if (REST_TYPES.has(session.type)) return false;
      return (data.activities || []).some((item) => item.date === data.date && item.sport === "run");
    }
    function todayRun(data) {
      return (data.activities || []).filter((item) => item.date === data.date && item.sport === "run")
        .sort((a, b) => (b.distance || 0) - (a.distance || 0))[0] || null;
    }
    function todayPlanCard(data) {
      const session = sessionByDate(data, data.date) || planSessionOn(data, data.date);
      if (!session) return null;
      const done = todaySessionDone(data, session);
      const run = done ? todayRun(data) : null;
      const target = [
        session.target_pace ? "Mål: " + session.target_pace : null,
        session.target_hr ? "Puls: " + session.target_hr : null,
      ].filter(Boolean);
      const runs = session.runs;
      const result = runs
        ? "Løbet: " + km(runs.distance) + (runs.pace ? " · " + pace(runs.pace) + " /km" : "") + (runs.averageHr ? " · puls " + Math.round(runs.averageHr) : "")
        : run
          ? "Løbet: " + km(run.distance) + (run.pace ? " · " + pace(run.pace) + " /km" : "") + (run.averageHr ? " · puls " + Math.round(run.averageHr) : "")
          : null;
      const bits = dayBits(session.date);
      const card = h("button", { type: "button", class: "next-card today-plan" + (done ? " done" : ""), "data-date": session.date, "aria-label": "Dagens pas: " + session.title }, [
        h("div", { class: "when" }, [h("b", {}, [String(bits.n)]), h("span", {}, [weekdayShort(session.date)])]),
        h("div", {}, [
          h("p", { class: "kicker" }, ["Dagens pas · I dag"]),
          h("div", { class: "what" }, [session.title]),
          h("div", { class: "meta" }, [sessionMeta(session) || ""]),
          target.length ? h("div", { class: "meta" }, [target.join(" · ")]) : null,
          result ? h("div", { class: "meta" }, [result]) : null,
          h("span", { class: "status " + (done ? "completed" : "planned") }, [done ? "✓ Gennemført" : "Planlagt"]),
        ]),
        h("span", { class: "chev", "aria-hidden": "true" }, ["›"]),
      ]);
      card.addEventListener("click", () => openSession(session.date));
      return card;
    }
    function nextCard(data) {
      const plan = data.plan;
      const session = plan && plan.next ? sessionByDate(data, plan.next) : null;
      if (!session) return null;
      const bits = dayBits(session.date);
      const card = h("button", { type: "button", class: "next-card", "data-date": session.date, "aria-label": "Næste pas: " + session.title }, [
        h("div", { class: "when" }, [h("b", {}, [String(bits.n)]), h("span", {}, [weekdayShort(session.date)])]),
        h("div", {}, [
          h("p", { class: "kicker" }, ["Næste pas · " + dayLabel(data, session.date)]),
          h("div", { class: "what" }, [session.title]),
          h("div", { class: "meta" }, [[sessionMeta(session), session.target_hr && !session.hard ? "puls < 145" : null].filter(Boolean).join(" · ")]),
          shoeChip(data, session),
        ]),
        h("span", { class: "chev", "aria-hidden": "true" }, ["›"]),
      ]);
      card.addEventListener("click", () => openSession(session.date));
      return card;
    }
    function sessionRow(data, session, plan) {
      const bits = dayBits(session.date);
      const past = session.date < data.date;
      const runs = session.runs;
      const meta = runs
        ? "Løbet: " + km(runs.distance) + (runs.pace ? " · " + pace(runs.pace) + " /km" : "") + (runs.averageHr ? " · puls " + Math.round(runs.averageHr) : "")
        : sessionMeta(session);
      const classes = ["session-row"];
      if (session.date === data.date) classes.push("today");
      if (plan.next === session.date) classes.push("next");
      if (past) classes.push("past");
      const row = h("button", { type: "button", class: classes.join(" "), "data-date": session.date }, [
        h("div", { class: "day" }, [h("b", {}, [bits.n + "."]), weekdayShort(session.date)]),
        h("div", { class: "body" }, [
          h("div", { class: "chips" }, [
            h("span", { class: "type " + session.type }, [session.type]),
            session.hard ? h("span", { class: "tag hard" }, ["Hård"]) : null,
            plan.next === session.date ? h("span", { class: "tag soft" }, ["Næste"]) : null,
            shoeChip(data, session),
          ]),
          h("div", { class: "ttl" }, [session.title]),
          meta ? h("div", { class: "meta" }, [meta]) : null,
        ]),
        h("span", { class: "status " + session.status }, [STATUS_LABEL[session.status] || session.status]),
        h("span", { class: "chev", "aria-hidden": "true" }, ["›"]),
      ]);
      row.addEventListener("click", () => openSession(session.date));
      return row;
    }
    function extraRuns(data, week, planned) {
      return (data.activities || [])
        .filter((item) => week && week.start && item.sport === "run" && item.date >= week.start && item.date <= week.end && !planned.has(item.date))
        .map((item) => h("div", { class: "session-row extra", "data-date": item.date }, [
          h("div", { class: "day" }, [h("b", {}, [dayBits(item.date).n + "."]), weekdayShort(item.date)]),
          h("div", { class: "body" }, [
            h("div", { class: "chips" }, [h("span", { class: "type Ekstra" }, ["Ekstra"])]),
            h("div", { class: "ttl" }, [item.name || "Løb uden for planen"]),
            h("div", { class: "meta" }, [km(item.distance) + (item.pace ? " · " + pace(item.pace) + " /km" : "") + (item.averageHr ? " · puls " + Math.round(item.averageHr) : "")]),
          ]),
          h("span", { class: "status extra" }, ["Ekstra løb"]),
          h("span"),
        ]));
    }
    function renderPlan(data) {
      const plan = data.plan || { available: false };
      const root = h("div");
      const sessions = planSessions(data);
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Plan"]), h("h2", {}, ["Træningsplan mod sub " + clock((data.goal && data.goal.goalSeconds) || 1200)])]),

      ]));
      if (!plan.available || !sessions.length) {
        root.append(h("article", { class: "card" }, [
          h("h2", {}, ["Ingen plan fundet"]),
          h("p", { class: "sub" }, ["Læg en plan.json i projektmappen, eller sæt miljøvariablen PLAN_PATH til filen. Formatet er en liste af pas med date, type, title og hard."]),
        ]));
        return root;
      }
      root.prepend(recoBanner(data));
      const next = nextCard(data);
      if (next) root.append(next);

      const weeks = plan.planWeeks || [];
      const numbers = weeks.map((week) => week.week);
      const detailSession = state.detail ? sessionByDate(data, state.detail) : null;
      let current = state.planWeek || (detailSession && detailSession.week) || plan.currentWeek || numbers[0];
      if (!numbers.includes(current)) current = numbers[0];
      const card = h("article", { class: "card week-card" });
      const prev = h("button", { type: "button", class: "arrow", "aria-label": "Forrige uge" }, ["‹"]);
      const nextBtn = h("button", { type: "button", class: "arrow", "aria-label": "Næste uge" }, ["›"]);
      const label = h("div", { class: "label" });
      const chips = h("div", { class: "week-chips", role: "tablist" });
      const list = h("div", { class: "week-list" });
      card.append(h("div", { class: "week-nav" }, [prev, label, nextBtn]), chips, list);
      weeks.forEach((week) => {
        const chip = h("button", { type: "button", role: "tab", "data-week": week.week, class: week.week === plan.currentWeek ? "current" : "" }, ["Uge " + week.week]);
        chip.addEventListener("click", () => draw(week.week));
        chips.append(chip);
      });
      function draw(number) {
        current = number;
        const week = weeks.find((item) => item.week === number);
        if (!week || !week.start) { label.replaceChildren(h("h2", {}, ["Ingen uger i planen"])); list.replaceChildren(); return; }
        const wanted = number === plan.currentWeek ? null : number;
        if (wanted !== state.planWeek) { state.planWeek = wanted; writeHash(); }
        const kind = number === plan.currentWeek ? "Denne uge" : number === plan.currentWeek + 1 ? "Næste uge" : "";
        label.replaceChildren(
          h("h2", {}, ["Uge " + number + (kind ? " · " + kind : "")]),
          h("p", {}, [shortRange(week.start, week.end) + " · ca. " + nf1.format(week.km) + " km · " + week.hard + " hårde"]),
        );
        prev.disabled = number === numbers[0];
        nextBtn.disabled = number === numbers[numbers.length - 1];
        chips.querySelectorAll("button").forEach((chip) => {
          const on = Number(chip.dataset.week) === number;
          chip.classList.toggle("active", on);
          chip.setAttribute("aria-selected", on ? "true" : "false");
          if (on && chip.scrollIntoView && chips.scrollWidth > chips.clientWidth) {
            chips.scrollTo({ left: chip.offsetLeft - chips.clientWidth / 2 + chip.offsetWidth / 2, behavior: "smooth" });
          }
        });
        const rows = sessions.filter((session) => session.week === number);
        const planned = new Set(rows.map((session) => session.date));
        const items = rows.map((session) => sessionRow(data, session, plan)).concat(extraRuns(data, week, planned));
        items.sort((a, b) => a.dataset.date.localeCompare(b.dataset.date));
        list.replaceChildren(...items);
      }
      const step = (delta) => {
        const index = numbers.indexOf(current) + delta;
        if (index >= 0 && index < numbers.length) draw(numbers[index]);
      };
      prev.addEventListener("click", () => step(-1));
      nextBtn.addEventListener("click", () => step(1));
      let touch = null;
      list.addEventListener("touchstart", (event) => { const t = event.touches[0]; touch = { x: t.clientX, y: t.clientY }; }, { passive: true });
      list.addEventListener("touchend", (event) => {
        if (!touch) return;
        const t = event.changedTouches[0];
        const dx = t.clientX - touch.x;
        const dy = t.clientY - touch.y;
        touch = null;
        if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) step(dx < 0 ? 1 : -1);
      }, { passive: true });
      draw(current);
      root.append(card);

      const stats = [];
      if (plan.nextHard) stats.push(plainStat("Næste hårde pas", dayBits(plan.nextHard.date).n + ". " + dayBits(plan.nextHard.date).m, plan.nextHard.title));
      (plan.milestones || []).forEach((stone) => stats.push(plainStat(stone.type === "Løb" ? "Løbet" : stone.type, stone.daysLeft >= 0 ? stone.daysLeft + " dage" : "–", stone.title + " · " + longDate(stone.date))));
      if (stats.length) root.append(h("section", { class: "stats" }, stats));
      root.append(h("p", { class: "note" }, ["Tryk på et pas for opvarmning, hovedsæt, nedkøling, tempo og puls. Swipe til siden eller brug pilene for at skifte uge. Status: gennemført hvis der er et løb samme dag; rolig tur for hård hvis gennemsnitspulsen er over 145; misset hvis intet løb er logget."]));
      return root;
    }

    // ----- Session detail: bottom sheet on mobile, side panel on desktop -----
    const detailBox = document.getElementById("plan-detail");
    const detailPanel = document.getElementById("detail-panel");
    let detailShown = null;
    function closeDetail() {
      if (!state.detail) return;
      if (state.detailPushed && history.state && history.state.detail === state.detail) {
        history.back();   // hashchange -> readHash -> syncDetail closes it; keeps iOS back/forward in sync
        return;
      }
      state.detail = null;
      writeHash();
      syncDetail();
    }
    function hideDetail() {
      detailShown = null;
      detailBox.classList.remove("shown");
      document.documentElement.classList.remove("detail-open");
      detailBox.setAttribute("aria-hidden", "true");
      setTimeout(() => { if (!detailShown) { detailBox.classList.remove("open"); detailPanel.replaceChildren(); } }, 240);
    }
    function syncDetail() {
      const data = state.data;
      const session = data && state.detail && ["calendar", "today"].includes(state.view) ? sessionByDate(data, state.detail) : null;
      if (!session) {
        if (detailShown) hideDetail();
        if (!state.detail) state.detailPushed = false;
        return;
      }
      if (detailShown === session.date) return;
      detailShown = session.date;
      detailPanel.replaceChildren(...detailContent(data, session));
      detailPanel.scrollTop = 0;
      detailPanel.style.transform = "";
      detailBox.classList.add("open");
      detailBox.setAttribute("aria-hidden", "false");
      document.documentElement.classList.add("detail-open");
      hideTip();
      requestAnimationFrame(() => requestAnimationFrame(() => { detailBox.classList.add("shown"); detailPanel.focus({ preventScroll: true }); }));
      fillDetailRun(data, session);
    }
    detailBox.addEventListener("click", (event) => { if (event.target.closest("[data-close]")) closeDetail(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && detailShown) closeDetail(); });
    // Swipe down (from the top of the sheet) to close.
    let drag = null;
    detailPanel.addEventListener("touchstart", (event) => {
      if (detailPanel.scrollTop > 0 || !window.matchMedia("(max-width: 640px)").matches) return;
      drag = { y: event.touches[0].clientY, dy: 0 };
    }, { passive: true });
    detailPanel.addEventListener("touchmove", (event) => {
      if (!drag) return;
      drag.dy = event.touches[0].clientY - drag.y;
      if (drag.dy > 0) { detailBox.classList.add("dragging"); detailPanel.style.transform = "translateY(" + drag.dy + "px)"; }
    }, { passive: true });
    detailPanel.addEventListener("touchend", () => {
      if (!drag) return;
      const dy = drag.dy;
      drag = null;
      detailBox.classList.remove("dragging");
      detailPanel.style.transform = "";
      if (dy > 90) closeDetail();
    });

    function hrZoneLabel(session) {
      const range = session.target_hr_range;
      if (session.assess === "race") return "Zone 4–5";
      if (range && range[0] === 172) return "Zone 4 (tærskel)";
      if (session.assess === "reps") return "Zone 4–5";
      if (range && range[1]) return "Zone 1–2";
      return null;
    }
    function fact(label, value) {
      return value ? h("div", { class: "fact" }, [h("span", {}, [label]), h("b", {}, [value])]) : null;
    }
    function detailContent(data, session) {
      const bits = [];
      bits.push(h("div", { class: "grab", "data-close": "1", "aria-hidden": "true" }));
      bits.push(h("div", { class: "head" }, [
        h("div", {}, [
          h("div", { class: "date" }, [dayLabel(data, session.date) + (dayLabel(data, session.date).startsWith("I ") ? " · " + longDate(session.date) : "") + (session.week ? " · uge " + session.week : "")]),
          h("h2", { id: "detail-title" }, [session.title]),
        ]),
        h("button", { type: "button", class: "close", "data-close": "1", "aria-label": "Luk" }, ["×"]),
      ]));
      bits.push(h("div", { class: "chips" }, [
        h("span", { class: "type " + session.type }, [session.type]),
        session.hard ? h("span", { class: "tag hard" }, ["HÅRD"]) : null,
        h("span", { class: "status " + session.status }, [STATUS_LABEL[session.status] || session.status]),
        shoeChip(data, session),
      ]));
      const shoeBox = detailShoe(data, session);
      if (shoeBox) bits.push(shoeBox);
      const facts = [
        fact("Distans", session.est_distance_km ? "ca. " + nf1.format(session.est_distance_km) + " km" : null),
        fact("Tid", session.est_duration_min ? "ca. " + session.est_duration_min + " min" : null),
        fact("Tempo", session.target_pace),
        fact("Puls", session.target_hr ? session.target_hr.split(" · ")[0].replace(/ – .*/, "") + (hrZoneLabel(session) ? " · " + hrZoneLabel(session) : "") : null),
      ].filter(Boolean);
      if (facts.length) bits.push(h("div", { class: "facts" }, facts));
      const steps = h("div", { class: "steps" });
      const step = (labelText, items, zone, main) => steps.append(h("div", { class: "step" + (main ? " main-step" : "") }, [
        h("div", { class: "lbl" }, [labelText]),
        h("div", {}, [h("ul", {}, items.map((item) => h("li", {}, [item]))), zone ? h("div", { class: "zone" }, [zone]) : null]),
      ]));
      if (session.warmup) step("WU", [session.warmup], session.hard ? "Rolig · under 145 bpm · zone 1–2" : null);
      if (session.main && session.main.length) step(session.hard ? "HOVED" : "PAS", session.main, session.target_hr || null, true);
      if (session.cooldown) step("CD", [session.cooldown], "Helt rolig · under 145 bpm");
      if (steps.children.length) bits.push(h("p", { class: "sub-head" }, ["Træningen"]), steps);
      if (session.purpose) bits.push(h("p", { class: "sub-head" }, ["Hvorfor"]), h("p", { class: "purpose" }, [session.purpose]));
      if (session.prep_tips && session.prep_tips.length) {
        bits.push(h("p", { class: "sub-head" }, ["Forberedelse"]), h("ul", { class: "tips" }, session.prep_tips.map((tip) => h("li", {}, [tip]))));
      }
      bits.push(h("div", { id: "detail-run" }));
      if (session.description) {
        bits.push(h("details", {}, [h("summary", {}, ["Kalendernoter"]), h("pre", {}, [session.description])]));
      }
      return bits;
    }
    function sessionActivities(data, session) {
      const ids = new Set(session.runIds || []);
      return (data.activities || []).filter((item) => ids.has(item.id));
    }
    // Work reps from Garmin's own laps: ACTIVE/INTERVAL laps of a similar length (strides and jogs dropped).
    function workReps(laps) {
      const rows = (laps || []).filter((lap) => lap && lap.distanceM > 0 && lap.paceSecondsPerKm > 0);
      if (rows.length < 3) return [];
      const typed = rows.some((lap) => lap.type === "ACTIVE" || lap.type === "INTERVAL");
      let cand = typed ? rows.filter((lap) => lap.type === "ACTIVE" || lap.type === "INTERVAL") : rows.slice();
      cand = cand.filter((lap) => lap.distanceM >= 150 && lap.distanceM <= 3000);
      if (!typed && cand.length) {
        const paces = cand.map((lap) => lap.paceSecondsPerKm).sort((a, b) => a - b);
        const cut = (paces[0] + paces[paces.length - 1]) / 2;
        cand = cand.filter((lap) => lap.paceSecondsPerKm < cut);
      }
      if (cand.length < 2) return [];
      const dists = cand.map((lap) => lap.distanceM).sort((a, b) => a - b);
      const mid = dists[Math.floor(dists.length / 2)];
      return cand.filter((lap) => lap.distanceM >= mid * 0.75 && lap.distanceM <= mid * 1.3).map((lap, i) => ({
        n: i + 1, idx: (laps || []).indexOf(lap), distanceM: lap.distanceM, paceS: lap.paceSecondsPerKm,
        timeS: lap.paceSecondsPerKm * lap.distanceM / 1000, avgHr: lap.avgHr,
      }));
    }
    // Plan mod faktisk: one compact line from Garmin data, only when a plan session exists that day.
    function planKm(text) {
      const m = String(text || "").match(/(\d+(?:[.,]\d+)?)\s*(?:[–-]\s*(\d+(?:[.,]\d+)?))?\s*km/);
      if (!m) return null;
      const a = parseFloat(m[1].replace(",", ".")), b = m[2] ? parseFloat(m[2].replace(",", ".")) : a;
      return (a + b) / 2;
    }
    function planVsActual(session, total, laps) {
      if (!session || !total || !total.distance) return null;
      const kmTxt = (v) => (v / 1000).toFixed(1).replace(".", ",") + " km";
      const bits = [];
      if (session.est_distance_km) bits.push("distance " + kmTxt(total.distance) + " mod " + String(session.est_distance_km).replace(".", ",") + " km");
      const tp = session.target_pace_s && session.target_pace_s[0];
      const reps = session.assess === "reps" ? workReps(laps) : [];
      if (reps.length >= 2 && tp) {
        const m = reps.reduce((a, r) => a + r.distanceM, 0);
        const avg = reps.reduce((a, r) => a + r.paceS * r.distanceM, 0) / m;
        bits.push("gentagelser " + pace(avg) + " /km mod " + pace(tp) + " /km");
        const valid = (laps || []).filter((lap) => lap && lap.distanceM > 0);
        const first = Math.min(...reps.map((r) => r.idx)), last = Math.max(...reps.map((r) => r.idx));
        const sum = (arr) => arr.reduce((a, lap) => a + (lap.distanceM || 0), 0);
        const wu = sum((laps || []).slice(0, first)), cd = sum((laps || []).slice(last + 1));
        const pw = planKm(session.warmup), pc = planKm(session.cooldown);
        if (valid.length && pw) bits.push("opvarmning " + kmTxt(wu) + " mod " + String(pw).replace(".", ",") + " km");
        if (valid.length && pc) bits.push("nedkøling " + kmTxt(cd) + " mod " + String(pc).replace(".", ",") + " km");
      } else if (total.pace) {
        const tps = session.target_pace_s;
        const easy = ["Rolig", "Langtur"].includes(session.type);
        if (tps && tps[0] && !easy) bits.push("tempo " + pace(total.pace) + " /km mod " + pace(tps[0]) + " /km");
        else bits.push("tempo " + pace(total.pace) + " /km");
      }
      return bits.length ? "Plan mod faktisk: " + bits.join(", ") + "." : null;
    }
    function repTime(sec) {
      const tenths = Math.round(sec * 10);
      const m = Math.floor(tenths / 600);
      const rest = (tenths % 600) / 10;
      return m + ":" + (rest < 10 ? "0" : "") + rest.toFixed(1);
    }
    function repVerdict(reps, target) {
      const hit = reps.filter((rep) => rep.paceS <= target + 0.5).length;
      const avg = reps.reduce((sum, rep) => sum + rep.paceS, 0) / reps.length;
      const byPace = reps.slice().sort((a, b) => a.paceS - b.paceS);
      const fast = byPace[0], slow = byPace[byPace.length - 1];
      const text = hit + " af " + reps.length + " gentagelser under målet på " + pace(target) + " /km. Snit " + pace(avg) + " /km. Hurtigste nr. " + fast.n + " på " + pace(fast.paceS) + ", langsomste nr. " + slow.n + " på " + pace(slow.paceS) + ".";
      const level = hit === reps.length ? "good" : hit * 2 >= reps.length ? "near" : "bad";
      const title = level === "good" ? "Ja, alle " + reps.length + " under målet" : level === "near" ? "Delvis, " + hit + " af " + reps.length : "Nej, " + hit + " af " + reps.length;
      const table = h("div", { class: "reps" }, [h("div", { class: "rep-row head" }, ["Nr.", "Tid", "Distance", "Tempo", "Puls", "Mål"].map((label) => h("span", {}, [label])))]);
      reps.forEach((rep) => {
        const diff = Math.round(rep.paceS - target);
        const ok = rep.paceS <= target + 0.5;
        const mark = ok ? "\u2713 " + (diff < 0 ? Math.abs(diff) + " s/km hurtigere" : "på målet") : diff + " s/km langsommere";
        table.append(h("div", { class: "rep-row " + (ok ? "ok" : "miss") }, [
          h("span", {}, [String(rep.n)]),
          h("span", {}, [repTime(rep.timeS)]),
          h("span", {}, [Math.round(rep.distanceM) + " m"]),
          h("strong", {}, [pace(rep.paceS)]),
          h("span", {}, [rep.avgHr ? String(rep.avgHr) : ""]),
          h("span", { class: "mark" }, [mark]),
        ]));
      });
      return { level, title, text, table };
    }
    // Simple "ramte målet?" check against the planned pace/HR. Returns {level, title, text}.
    function assessRun(session, runs, splits, laps) {
      const total = session.runs;
      const tp = session.target_pace_s;
      const range = session.target_hr_range || [];
      if (session.assess === "easy") {
        const limit = range[1] || 145;
        if (!total || !total.averageHr) return { level: "info", title: "Ingen puls", text: "Turen har ingen pulsdata, så den kan ikke vurderes." };
        const hr = Math.round(total.averageHr);
        if (hr <= limit) return { level: "good", title: "Ja – rolig nok", text: "Gennemsnitspuls " + hr + " (mål under " + limit + ")" + (total.pace ? " · " + pace(total.pace) + " /km." : ".") };
        if (hr <= limit + 5) return { level: "near", title: "Næsten", text: "Gennemsnitspuls " + hr + " – lidt over grænsen på " + limit + ". Sæt farten lidt ned næste gang." };
        return { level: "bad", title: "Nej – for hårdt", text: "Gennemsnitspuls " + hr + " mod mål under " + limit + ". Rolige ture skal være rolige for at du kan give den gas på de hårde dage." };
      }
      if (session.assess === "race") {
        const best = runs.map((run) => (run.splits || []).find((item) => item.label === "5 km")).filter(Boolean).sort((a, b) => a.seconds - b.seconds)[0];
        if (!best) return { level: "info", title: "Ingen 5 km-tid", text: "Fandt ikke en 5 km-split i dagens løb." };
        const goal = session.target_seconds || 1200;
        const gap = best.seconds - goal;
        const text = "Bedste 5 km: " + clock(best.seconds) + " (" + pace(best.seconds / 5) + " /km) mod mål " + clock(goal) + ".";
        if (gap <= 0) return { level: "good", title: "Ja – målet er nået", text };
        if (gap <= 10) return { level: "near", title: "Tæt på – " + Math.round(gap) + " sek fra", text };
        return { level: "bad", title: "Ikke denne gang – " + Math.round(gap) + " sek fra", text };
      }
      if (!tp) return null;
      const valid = (splits || []).filter((split) => split.distanceM >= 950 && paceSeconds(split.pace));
      if (!valid.length) return { level: "info", title: "Kan ikke vurderes endnu", text: "Vurderingen kræver km-splits for løbet." };
      const sorted = valid.slice().sort((a, b) => paceSeconds(a.pace) - paceSeconds(b.pace));
      const target = tp[1];
      if (session.assess === "reps") {
        const reps = workReps(laps);
        if (reps.length >= 2) return repVerdict(reps, target);
        const fastest = paceSeconds(sorted[0].pace);
        return {
          level: "info", title: "Delvis vurdering",
          text: "Gentagelser under 1 km kan ikke ses præcist i km-splits (en km blander løb og jog). Hurtigste km: " + pace(fastest) + " /km mod mål " + pace(target) + " /km på gentagelserne. Tjek omgangene i Garmin Connect.",
        };
      }
      const n = Math.max(1, Math.min(sorted.length, Math.floor(session.work_km || 1)));
      const top = sorted.slice(0, n);
      const avg = top.reduce((sum, split) => sum + paceSeconds(split.pace), 0) / n;
      const hrs = top.map((split) => split.avgHr).filter(Boolean);
      const hr = hrs.length ? Math.round(hrs.reduce((a, b) => a + b, 0) / hrs.length) : null;
      const hrText = hr ? " · puls " + hr + (range[0] ? " (mål " + range[0] + "–" + range[1] + ")" : "") : "";
      const text = "De " + n + " hurtigste km: " + pace(avg) + " /km mod mål " + session.target_pace + hrText + ".";
      const hrHigh = hr && range[1] && hr > range[1] + 4;
      if (avg <= target + 3 && !hrHigh) return { level: "good", title: "Ja – ramte farten", text };
      if (avg <= target + 3) return { level: "near", title: "Farten ja, men pulsen var høj", text: text + " Det kan være varme, træthed eller for hård start." };
      if (avg <= target + 8) return { level: "near", title: "Næsten", text };
      return { level: "bad", title: "Under målfarten", text };
    }
    async function fillDetailRun(data, session) {
      const box = detailPanel.querySelector("#detail-run");
      if (!box) return;
      const runs = sessionActivities(data, session);
      const runType = ["Intervaller", "Tærskel", "Rolig", "Langtur", "Test", "Løb"].includes(session.type);
      if (session.date > data.date) return;
      box.append(h("p", { class: "sub-head" }, [session.date === data.date ? "Dagens løb" : "Dit løb"]));
      if (!runs.length) {
        const other = (session.otherActivities || []).map((item) => item.sport || item.name).filter(Boolean);
        box.append(h("p", { class: "sub" }, [other.length ? "Logget: " + other.join(", ") + "." : runType ? (session.date === data.date ? "Intet løb logget endnu i dag." : "Intet løb logget denne dag.") : "Ingen aktivitet logget."]));
        return;
      }
      const total = session.runs || {};
      box.append(h("div", { class: "facts" }, [
        fact("Distans", km(total.distance)),
        fact("Tempo", total.pace ? pace(total.pace) + " /km" : "–"),
        fact("Gns. puls", total.averageHr ? String(Math.round(total.averageHr)) : "–"),
        fact("Løb", runs.map((run) => run.name).filter(Boolean).join(", ") || String(runs.length)),
      ]));
      const verdictBox = h("div");
      const splitBox = h("div");
      box.append(verdictBox, splitBox);
      const showVerdict = (splits, laps) => {
        const verdict = assessRun(session, runs, splits, laps);
        const pva = laps ? planVsActual(session, total, laps) : null;
        verdictBox.replaceChildren(verdict ? h("div", { class: "verdict " + verdict.level }, [h("span", { class: "sub-head" }, ["Ramte målet?"]), h("b", {}, [verdict.title]), h("p", {}, [verdict.text]), verdict.table || ""]) : "", pva ? h("p", { class: "sub pva" }, [pva]) : "");
      };
      const main = runs.slice().sort((a, b) => (b.distance || 0) - (a.distance || 0))[0];
      showVerdict(null);
      try {
        let extra = state.extra[main.id];
        if (!extra) {
          splitBox.replaceChildren(h("p", { class: "sub" }, ["Henter km-splits…"]));
          extra = await apiGet("activity", STATIC_MODE ? String(main.id) : "?id=" + encodeURIComponent(main.id));
          state.extra[main.id] = extra;
        }
        if (detailShown !== session.date) return;
        splitBox.replaceChildren(splitTable(extra.kmSplits || []));
        showVerdict(extra.kmSplits || [], extra.laps || []);
      } catch (error) {
        if (detailShown !== session.date) return;
        splitBox.replaceChildren(h("p", { class: "sub" }, [error instanceof MissingInSnapshot
          ? "Km-splits er kun med for de seneste aktiviteter i app-udgaven."
          : "Kunne ikke hente splits (" + error.message + ")."]));
      }
    }

    // ----- VO2max view: history, trends, race markers, fitness age, "Hvornår stiger din VO₂max?" -----
    function tapCard(card, hash, label) {
      card.classList.add("tap");
      card.setAttribute("role", "link");
      card.setAttribute("tabindex", "0");
      card.setAttribute("aria-label", label);
      const go = () => { location.hash = hash; window.scrollTo(0, 0); };
      card.addEventListener("click", go);
      card.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); go(); } });
      return card;
    }
    async function loadVo2(refresh) {
      if (state.vo2Loading) return;
      state.vo2Loading = true;
      state.vo2Error = null;
      try {
        state.vo2 = await apiGet("vo2max", refresh ? "?refresh=1" : "");
      } catch (error) {
        state.vo2Error = error.message;
      } finally {
        state.vo2Loading = false;
      }
      if (inTab("vo2max", "development")) render();
    }
    function shortDate(iso) {
      const bits = dayBits(iso);
      return bits.n + ". " + bits.m + " " + iso.slice(0, 4);
    }
    function signedOne(value) {
      if (value == null) return "–";
      const rounded = Math.round(value * 10) / 10;
      return (rounded > 0 ? "+" : rounded < 0 ? "−" : "±") + nf1.format(Math.abs(rounded));
    }
    function trendChip(label, item, whole) {
      const raw = item && item.delta;
      const delta = whole && raw != null ? Math.round(raw) : raw;
      const kind = delta == null ? "" : delta > 0.05 ? "up" : delta < -0.05 ? "down" : "";
      const arrow = delta == null ? "" : delta > 0.05 ? "↑" : delta < -0.05 ? "↓" : "→";
      const tip = item && item.from != null ? tipText(label, [["Fra", nf1.format(item.from) + " (" + shortDate(item.fromDate) + ")"], ["Ændring", signedOne(raw)]]) : null;
      return h("span", { class: "trend-chip " + kind, "data-tip": tip }, [label + " ", h("b", {}, [arrow + " " + (whole && delta != null ? (Math.round(delta) > 0 ? "+" : Math.round(delta) < 0 ? "−" : "±") + Math.abs(Math.round(delta)) : signedOne(delta))])]);
    }
    function fitnessAgeCard(age) {
      const card = h("article", { class: "card" }, [h("p", { class: "kicker blue" }, ["Fitnessalder"])]);
      if (!age) {
        card.append(h("p", { class: "sub" }, ["Garmin har ingen fitnessalder for dig endnu."]));
        return card;
      }
      card.append(h("div", { class: "age-row" }, [
        h("div", { class: "figure lg" }, [String(Math.floor(age.fitnessAge))]),
        h("span", { class: "sub" }, ["år · faktisk " + age.chronological + " år"]),
      ]));
      const values = [age.fitnessAge, age.chronological].filter((value) => value != null);
      const lo = Math.floor(Math.min(...values) - 2);
      const hi = Math.ceil(Math.max(...values) + 2);
      const pos = (value) => ((value - lo) / (hi - lo)) * 100 + "%";
      const bar = h("div", { class: "age-bar" });
      [[age.fitnessAge, "#3ee08f", "Fitnessalder"], [age.chronological, "#9aa3ae", "Faktisk alder"]].forEach(([value, color, label]) => {
        if (value == null) return;
        const mark = h("span", { "data-tip": tipText(label, [["Alder", nf1.format(value) + " år"]]) });
        mark.style.left = pos(value);
        mark.style.background = color;
        bar.append(mark);
      });
      card.append(bar, h("div", { class: "age-scale" }, [h("span", {}, [lo + " år"]), h("span", {}, [hi + " år"])]));
      const younger = age.chronological - Math.floor(age.fitnessAge);
      const parts = [younger + " år yngre end din alder"];
      card.append(h("p", { class: "sub" }, [parts.join(" · ") + "."]));
      const c = age.components || {};
      const bodyLast = ((state.body && state.body.entries) || []).filter((e) => e.fatPct != null || e.smmKg != null).sort((a, b) => String(b.date).localeCompare(String(a.date)))[0];
      const bodyBits = bodyLast ? [bodyLast.fatPct != null ? "Fedt " + nf1.format(bodyLast.fatPct) + " %" : null, bodyLast.smmKg != null ? "Muskelmasse " + nf1.format(bodyLast.smmKg) + " kg" : null].filter(Boolean).join(" · ") + " (InBody " + shortDate(bodyLast.date) + ")" : null;
      card.append(h("p", { class: "sub" }, ["Hvilepuls " + (c.restingHr ?? "–") + (bodyBits ? " · " + bodyBits : "") + " · BMI " + (c.bmi != null ? nf1.format(c.bmi) : "–")]));
      return card;
    }
    function vo2Chart(vo2) {
      const card = h("article", { class: "card" }, [
        h("h2", {}, ["VO₂max " + String(vo2.today || "").slice(0, 4)]),
        h("p", { class: "sub" }, ["Garmins daglige værdi. Stiplet grøn er målet på " + vo2.goal + "."]),
      ]);
      const ranges = [["all", "Alt"], ["365", "12 mdr"], ["90", "90 dage"]];
      const rangeTabs = h("div", { class: "record-tabs sub" });
      const sportTabs = h("div", { class: "record-tabs sub" });
      const chartBox = h("div");
      const legend = h("div", { class: "vo2-legend" });
      card.append(h("div", { class: "vo2-controls" }, [sportTabs]), chartBox, legend);
      const hasCycling = (vo2.history.cycling || []).length > 0;
      function draw() {
        const sports = [["run", "Løb"]].concat(hasCycling ? [["cycling", "+ Cykling"]] : []);
        sportTabs.replaceChildren(...sports.map(([id, label]) => {
          const on = id === "run" || state.vo2Cycling;
          const button = h("button", { type: "button", class: on ? "active" : "", "aria-pressed": on ? "true" : "false" }, [label]);
          if (id === "cycling") button.addEventListener("click", () => { state.vo2Cycling = !state.vo2Cycling; draw(); });
          return button;
        }));
        let rows = vo2.daily || [];
        const yr = String(vo2.today || "").slice(0, 4);
        rows = rows.filter((row) => row.date >= yr + "-01-01");
        rows = rows.map((row) => ({ date: row.date, run: row.run, cycling: state.vo2Cycling ? row.cycling : null, goal: vo2.goal }));
        const shortEv = (e) => e.kind === "marathon" ? "Marathon" : /ironman/i.test(e.kind + " " + e.label) ? "Ironman" : e.label;
        const markers = (vo2.events || []).filter((e) => String(e.date).slice(0, 4) === yr).map((event) => ({ index: rows.findIndex((row) => row.date === event.date), label: shortEv(event), color: "rgba(244,239,230,.35)" })).filter((m) => m.index >= 0);
        const keys = ["run"].concat(state.vo2Cycling ? ["cycling"] : []).concat(["goal"]);
        const colors = { run: "#fc4c02", cycling: "#8d7cff", goal: "#3ee08f" };
        const names = { run: "Løb", cycling: "Cykling", goal: "Mål" };
        chartBox.replaceChildren(chart(rows, {
          keys, colors: keys.map((key) => colors[key]), names: keys.map((key) => names[key]), dashKeys: ["goal"], hideTipKeys: ["goal"],
          auto: true, height: 240, markers, fmt: (value) => nf1.format(value), label: (row) => longDate(row.date) + " " + row.date.slice(0, 4),
        }));
        legend.replaceChildren(...[
          h("span", {}, [h("i", { style: "background:#fc4c02" }), "Løb"]),
          state.vo2Cycling ? h("span", {}, [h("i", { style: "background:#8d7cff" }), "Cykling"]) : null,
          h("span", {}, [h("i", { class: "dash" }), "Mål " + vo2.goal]),
        ].filter(Boolean));
      }
      draw();
      return card;
    }
    const HEIGHT_CM = 197.0;
    const BODY_LIMITS = { weightKg: [30, 250], fatPct: [2, 60], smmKg: [10, 90] };
    async function loadBody(force) {
      if (!STATIC_MODE || !state.key) return;
      if (state.body && state.body.loading) return;
      if (state.body && !force) return;
      state.body = Object.assign({}, state.body || {}, { loading: true });
      try {
        let doc = null, readonly = false;
        try {
          doc = await decryptDoc(await fetchJson("/api/body"), state.key);
        } catch (error) {
          doc = await decryptDoc(await fetchJson("/body.enc.json"), state.key);
          readonly = true;
        }
        state.body = { entries: doc.entries || [], token: doc.writeToken || null, readonly: readonly || !!doc.readonly, error: null, loading: false };
      } catch (error) {
        state.body = { entries: [], token: null, readonly: true, error: error.message || "fejl", loading: false };
      }
      render();
    }
    async function writeBody(payload) {
      if (!state.body || !state.body.token) throw new Error("Appen skal være låst op og online for at gemme.");
      const response = await fetch("/api/body", {
        method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + state.body.token },
        body: JSON.stringify(payload),
      });
      state.body.token = null;  // one-time token
      let doc = null;
      try { doc = await response.json(); } catch (error) { doc = null; }
      await loadBody(true);
      if (!response.ok) throw new Error((doc && doc.error) || "HTTP " + response.status);
      return doc;
    }
    function bodyRows(data) {
      const manual = ((state.body && state.body.entries) || []).map((row) => Object.assign({ source: "manual" }, row));
      const manualDays = new Set(manual.map((row) => row.date));
      const garmin = (data.weight || []).filter((row) => !manualDays.has(row.date))
        .map((row) => ({ source: "garmin", id: null, date: row.date, weightKg: row.value }));
      return manual.concat(garmin).sort((a, b) => a.date.localeCompare(b.date));
    }
    function bodyChart(rows) {
      const pts = rows.filter((row) => Number.isFinite(row.weightKg));
      if (!pts.length) return h("div", { class: "chart-empty" }, [h("strong", {}, ["Ingen målinger endnu"]), h("p", { class: "sub" }, ["Tilføj din første InBody-måling med + Ny måling."])]);
      const W = 360, H = 200, pad = { l: 38, r: 34, t: 14, b: 24 };
      const t0 = Date.parse(pts[0].date + "T12:00:00"), t1 = Date.parse(pts[pts.length - 1].date + "T12:00:00");
      const span = Math.max(1, t1 - t0);
      const x = (row) => pts.length === 1 ? (pad.l + W - pad.r) / 2 : pad.l + ((Date.parse(row.date + "T12:00:00") - t0) / span) * (W - pad.l - pad.r);
      const w = pts.map((row) => row.weightKg);
      const wLo = Math.floor(Math.min(...w) - 1.5), wHi = Math.ceil(Math.max(...w) + 1.5);
      const fats = pts.filter((row) => Number.isFinite(row.fatPct));
      const f = fats.map((row) => row.fatPct);
      const fLo = f.length ? Math.max(0, Math.floor(Math.min(...f) - 2)) : 0, fHi = f.length ? Math.ceil(Math.max(...f) + 2) : 1;
      const yW = (v) => pad.t + (1 - (v - wLo) / (wHi - wLo)) * (H - pad.t - pad.b);
      const yF = (v) => pad.t + (1 - (v - fLo) / (fHi - fLo)) * (H - pad.t - pad.b);
      const fmtDate = (iso) => new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short", year: "numeric" }).format(new Date(iso + "T12:00:00"));
      let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" class="pace-chart" role="img" aria-label="Vægt og fedtprocent over tid">';
      for (let i = 0; i <= 3; i++) {
        const v = wLo + (i / 3) * (wHi - wLo);
        svg += '<line x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + yW(v).toFixed(1) + '" y2="' + yW(v).toFixed(1) + '" stroke="rgba(255,255,255,0.07)"/>';
        svg += '<text x="' + (pad.l - 5) + '" y="' + (yW(v) + 3.5).toFixed(1) + '" text-anchor="end" class="pc-axis" style="fill:#2ed9c3">' + escXml(nf1.format(v)) + '</text>';
        if (f.length) {
          const fv = fLo + (i / 3) * (fHi - fLo);
          svg += '<text x="' + (W - pad.r + 5) + '" y="' + (yF(fv) + 3.5).toFixed(1) + '" class="pc-axis" style="fill:#ff4fa3">' + escXml(nf1.format(fv)) + '%</text>';
        }
      }
      const line = (rows, y, key) => rows.map((row, i) => (i ? "L" : "M") + x(row).toFixed(1) + "," + y(row[key]).toFixed(1)).join(" ");
      if (pts.length > 1) svg += '<path d="' + line(pts, yW, "weightKg") + '" fill="none" stroke="#2ed9c3" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>';
      if (fats.length > 1) svg += '<path d="' + line(fats, yF, "fatPct") + '" fill="none" stroke="#ff4fa3" stroke-width="2" stroke-dasharray="4 3" stroke-linejoin="round"/>';
      pts.forEach((row) => {
        const rowsTip = [["Vægt", nf1.format(row.weightKg) + " kg"]];
        if (Number.isFinite(row.fatPct)) rowsTip.push(["Fedt", nf1.format(row.fatPct) + " %"]);
        if (Number.isFinite(row.smmKg)) rowsTip.push(["SMM", nf1.format(row.smmKg) + " kg"]);
        rowsTip.push(["Kilde", row.source === "garmin" ? "Garmin" : (row.note || "Manuel")]);
        svg += '<g data-tip="' + escXml(tipText(fmtDate(row.date), rowsTip)) + '"><circle cx="' + x(row).toFixed(1) + '" cy="' + yW(row.weightKg).toFixed(1) + '" r="13" fill="transparent"/><circle cx="' + x(row).toFixed(1) + '" cy="' + yW(row.weightKg).toFixed(1) + '" r="3.8" fill="#0c0e12" stroke="#2ed9c3" stroke-width="2"/>'
          + (Number.isFinite(row.fatPct) ? '<circle cx="' + x(row).toFixed(1) + '" cy="' + yF(row.fatPct).toFixed(1) + '" r="3.4" fill="#0c0e12" stroke="#ff4fa3" stroke-width="2"/>' : '') + '</g>';
      });
      const first = pts[0], last = pts[pts.length - 1];
      svg += '<text x="' + pad.l + '" y="' + (H - 6) + '" class="pc-axis">' + escXml(fmtDate(first.date)) + '</text>';
      if (pts.length > 1) svg += '<text x="' + (W - pad.r) + '" y="' + (H - 6) + '" text-anchor="end" class="pc-axis">' + escXml(fmtDate(last.date)) + '</text>';
      svg += "</svg>";
      const box = h("div", { class: "pace-chart-box" });
      box.innerHTML = svg;
      box.append(h("div", { class: "legend-row" }, [itemLine("#2ed9c3", "Vægt (kg)"), itemLine("#ff4fa3", "Fedt (%)")]));
      return box;
    }
    function weightChart(data) {
      const card = h("article", { class: "card body-log" }, [
        h("div", { class: "bl-head" }, [
          h("div", {}, [h("h2", {}, ["Vægt og kropssammensætning"]), h("p", { class: "sub" }, ["Manuelle InBody-målinger og Garmin-vejninger."])]),
        ]),
      ]);
      if (STATIC_MODE) loadBody(false);
      const body = state.body;
      if (!body || (body.loading && !body.entries)) {
        card.append(h("p", { class: "sub" }, ["Henter målinger…"]));
        return card;
      }
      const canWrite = !!body.token && !body.readonly;
      const addBtn = h("button", { type: "button", class: "refresh bl-add" }, ["+ Ny måling"]);
      card.querySelector(".bl-head").append(addBtn);
      if (!canWrite) { addBtn.disabled = true; addBtn.title = "Kun når appen er låst op og online"; }
      if (body.error) card.append(h("p", { class: "note" }, ["Kunne ikke hente målinger (" + body.error + ")."]));
      else if (body.readonly) card.append(h("p", { class: "note" }, ["Viser seneste gemte kopi; nye målinger kan ikke gemmes lige nu."]));
      const rows = bodyRows(data);
      const latest = rows[rows.length - 1];
      if (latest) {
        const prevWith = (key) => [...rows].reverse().slice(1).find((row) => Number.isFinite(row[key]));
        const lastWith = (key) => [...rows].reverse().find((row) => Number.isFinite(row[key]));
        const chip = (label, key, unit) => {
          const cur = lastWith(key);
          if (!cur) return null;
          const prev = [...rows].filter((row) => row.date < cur.date && Number.isFinite(row[key])).pop();
          const delta = prev ? cur[key] - prev[key] : null;
          return h("span", { class: "rc-chip" }, [h("span", {}, [label]), h("b", {}, [nf1.format(cur[key]) + unit]),
            delta == null ? null : h("span", { class: "bl-delta" }, [(delta > 0 ? "+" : delta < 0 ? "−" : "±") + nf1.format(Math.abs(delta))])]);
        };
        const bmiRow = lastWith("weightKg");
        card.append(h("div", { class: "rc-chips" }, [
          chip("Vægt", "weightKg", " kg"), chip("Fedt", "fatPct", " %"), chip("SMM", "smmKg", " kg"),
          bmiRow ? h("span", { class: "rc-chip" }, [h("span", {}, ["BMI"]), h("b", {}, [nf1.format(bmiRow.weightKg / Math.pow(HEIGHT_CM / 100, 2))])]) : null,
        ].filter(Boolean)));
        void prevWith;
      }
      // form
      const today = isoDate(new Date());
      const field = (label, name, attrs) => h("label", { class: "bl-field" }, [label, h("input", Object.assign({ name }, attrs))]);
      const form = h("form", { class: "bl-form", hidden: "" }, [
        field("Dato", "date", { type: "date", value: today, max: today, required: "" }),
        field("Vægt (kg)", "weightKg", { type: "number", step: "0.1", min: "30", max: "250", required: "", inputmode: "decimal" }),
        field("Fedt (%)", "fatPct", { type: "number", step: "0.1", min: "2", max: "60", inputmode: "decimal" }),
        field("SMM (kg)", "smmKg", { type: "number", step: "0.1", min: "10", max: "90", inputmode: "decimal" }),
        field("Note", "note", { type: "text", maxlength: "200", placeholder: "fx InBody" }),
        h("div", { class: "bl-actions" }, [h("button", { type: "submit", class: "refresh" }, ["Gem måling"]), h("button", { type: "button", class: "refresh bl-cancel" }, ["Annullér"])]),
        h("p", { class: "err bl-err", role: "alert" }),
      ]);
      addBtn.addEventListener("click", () => { form.hidden = !form.hidden; });
      form.querySelector(".bl-cancel").addEventListener("click", () => { form.hidden = true; });
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const err = form.querySelector(".bl-err");
        const value = (name) => form.elements[name].value.trim().replace(",", ".");
        const entry = { date: value("date"), note: value("note") };
        for (const [key, [lo, hi]] of Object.entries(BODY_LIMITS)) {
          const raw = value(key);
          if (!raw) { if (key === "weightKg") { err.textContent = "Vægt skal udfyldes."; return; } continue; }
          const num = Number(raw);
          if (!Number.isFinite(num) || num < lo || num > hi) { err.textContent = key + " skal være mellem " + lo + " og " + hi + "."; return; }
          entry[key] = num;
        }
        if (entry.smmKg && entry.smmKg >= entry.weightKg) { err.textContent = "SMM skal være lavere end vægten."; return; }
        if (!entry.date || entry.date > today) { err.textContent = "Datoen må ikke ligge i fremtiden."; return; }
        err.textContent = "Gemmer…";
        try { await writeBody({ action: "add", entry }); } catch (error) { err.textContent = error.message; }
      });
      card.append(form);
      const range = state.bodyRange || "all";
      const cutoff = isoDate(new Date(Date.now() - 365 * 864e5));
      const toggle = h("div", { class: "bl-range", role: "group", "aria-label": "Periode" }, [["all", "Alt"], ["12m", "12 mdr"]].map(([key, label]) => {
        const btn = h("button", { type: "button", class: "bl-range-btn" + (range === key ? " active" : ""), "aria-pressed": String(range === key) }, [label]);
        btn.addEventListener("click", () => { state.bodyRange = key; render(); });
        return btn;
      }));
      card.append(toggle);
      card.append(bodyChart(range === "12m" ? rows.filter((row) => row.date >= cutoff) : rows));
      if (rows.length) {
        const list = h("div", { class: "bl-list" });
        [...rows].reverse().forEach((row) => {
          const bits = [nf1.format(row.weightKg) + " kg", Number.isFinite(row.fatPct) ? nf1.format(row.fatPct) + " %" : null, Number.isFinite(row.smmKg) ? "SMM " + nf1.format(row.smmKg) + " kg" : null].filter(Boolean).join(" · ");
          const del = row.source === "manual" && canWrite ? h("button", { type: "button", class: "bl-del", "aria-label": "Slet måling " + row.date }, ["Slet"]) : null;
          if (del) del.addEventListener("click", async () => {
            if (!window.confirm("Slet målingen fra " + row.date + "?")) return;
            del.disabled = true;
            try { await writeBody({ action: "delete", id: row.id }); } catch (error) { window.alert(error.message); }
          });
          list.append(h("div", { class: "bl-row", "data-id": row.id || "" }, [
            h("span", {}, [row.date]), h("span", {}, [bits]),
            h("span", { class: "sub" }, [row.source === "garmin" ? "Garmin" : (row.note || "Manuel")]), del || h("span"),
          ]));
        });
        card.append(foldTable("Målinger (" + rows.length + ")", list));
      }
      return card;
    }
    function eventTable(vo2) {
      const card = h("article", { class: "card" }, [h("h2", {}, ["VO₂max omkring dine løb"]), h("p", { class: "sub" }, ["Seneste værdi før løbet, på dagen og 4 og 8 uger efter."])]);
      const cell = (item) => item ? h("td", { "data-tip": tipText(shortDate(item.date), [["VO₂max", nf1.format(item.value)]]) }, [nf1.format(item.value)]) : h("td", {}, ["–"]);
      const rows = (vo2.around || []).slice().sort((a, b) => b.date.localeCompare(a.date)).map((event) => {
        const delta = event.after8w && event.on ? event.after8w.value - event.on.value : null;
        return h("tr", {}, [h("td", {}, [event.label]), cell(event.before), cell(event.on), cell(event.after4w), cell(event.after8w), h("td", { class: delta == null ? "" : delta >= 0 ? "up" : "down" }, [signedOne(delta)])]);
      });
      card.append(foldTable("Vis tabel (" + rows.length + " løb)", h("table", { class: "event-table phase-table" }, [
        h("thead", {}, [h("tr", {}, ["Løb", "Før", "Dagen", "+4 uger", "+8 uger", "Δ 8 uger"].map((label) => h("th", {}, [label])))]),
        h("tbody", {}, rows),
      ])));
      return card;
    }
    function analysisCard(vo2) {
      const a = vo2.analysis || {};
      const card = h("article", { class: "card" }, [
        h("p", { class: "kicker" }, ["Analyse"]),
        h("h2", {}, ["Hvornår stiger din VO₂max?"]),
      ]);
      const ups = (a.phases || []).filter((p) => p.direction === "up" || p.delta > 0).sort((x, y) => y.delta - x.delta);
      const top = ups[0];
      const flatHighKm = (a.phases || []).find((p) => p.delta < 0 && top && p.runKm >= top.runKm - 5 && p.hard < top.hard);
      const entries = ((state.body && state.body.entries) || []).filter((e) => e.weightKg != null).sort((x, y) => String(x.date).localeCompare(String(y.date)));
      const lastW = entries[entries.length - 1];
      const r0 = (v) => nf.format(Math.round(v));
      const bullets = [];
      if (top) bullets.push(`Din største fremgang kom fra ${longDate(top.start)} til ${longDate(top.end)} ${top.end.slice(0, 4)}: VO₂max steg fra ${r0(top.from)} til ${r0(top.to)}. Der løb du omkring ${r0(top.runKm)} km om ugen og havde cirka ${r0(top.hard)} hårde pas (tempo/intervaller) hver uge.`);
      if (flatHighKm) bullets.push(`Kilometer alene gør det ikke: fra ${longDate(flatHighKm.start)} til ${longDate(flatHighKm.end)} løb du ${r0(flatHighKm.runKm)} km om ugen, men med færre hårde pas – og der faldt tallet lidt. Det er kombinationen af mange rolige km og 2 kvalitetspas, der virker.`);
      bullets.push("Når træningen bliver mindre – fx i ugerne efter en Ironman – falder VO₂max igen. Det er helt normalt og kommer tilbage, når du er i gang igen.");
      bullets.push("Vægten spiller med: VO₂max måles pr. kilo kropsvægt. Bærer du flere kilo, skal hjertet arbejde hårdere for at holde samme tempo – pulsen bliver højere, og uret tror, din kondition er lavere." + (lastW ? ` Din seneste måling er ${nf1.format(lastW.weightKg)} kg (${shortDate(lastW.date)}).` : ""));
      card.append(h("ul", { class: "insights" }, bullets.map((t) => h("li", {}, [t]))));
      card.append(h("p", { class: "vo2-takeaway" }, [h("b", {}, ["Opskriften: "]), (top ? "ca. " + r0(top.runKm) + " km om ugen" : "stabil løbemængde") + " med 2 tempo- eller intervalpas, rolige ture ind imellem – og hold vægten stabil eller let nedad. Så kommer 60 inden for rækkevidde."]));
      return card;
    }
    function roadCard(vo2) {
      const road = vo2.analysis && vo2.analysis.road;
      if (!road) return null;
      const r0 = (v) => nf.format(Math.round(v));
      const ups = ((vo2.analysis && vo2.analysis.phases) || []).filter((p) => p.delta > 0).sort((x, y) => y.delta - x.delta);
      const top = ups[0];
      const lines = [];
      if (road.need <= 0) lines.push("Du har nået målet – hold træningen stabil, så bliver du der.");
      else {
        lines.push("Du står på " + r0(road.current) + " og mangler " + nf1.format(road.need) + " til " + road.goal + ".");
        lines.push(road.plan ? "Planen giver nu ca. " + r0(road.plan.km) + " km og " + r0(road.plan.hard) + " hårde pas om ugen – gennemfør de hårde pas, så rykker tallet." : "Hold 2 hårde pas om ugen og rolige ture ind imellem.");
      }
      return h("article", { class: "card road-simple" }, [h("p", { class: "kicker" }, ["Mål"]), h("h2", {}, ["Vejen til VO₂max " + road.goal]), ...lines.map((t) => h("p", {}, [t]))]);
    }
    function renderVo2max(data) {
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["VO₂max"]), h("h2", {}, ["Kondital og fitnessalder"])]),
      ]));
      const vo2 = state.vo2;
      if (!vo2) {
        if (state.vo2Error) {
          root.append(h("p", { class: "empty" }, ["Kunne ikke hente VO₂max (" + state.vo2Error + ")."]));
        } else {
          root.append(h("div", { class: "loading" }, [h("strong", {}, ["Henter VO₂max-historik"]), h("p", { class: "sub" }, ["Alle målinger og træningen omkring dem. Første gang tager det et par sekunder."])]));
          loadVo2(false);
        }
        return root;
      }
      const current = vo2.current;
      const trends = vo2.trend || {};
      const r0 = (v) => v == null ? "–" : String(Math.round(v));
      // Garmin/Cooper Institute VO2max norms, men 30-39.
      const VO2_BANDS = [["Poor", 31.5, "#ff3b4e"], ["Fair", 40.5, "#ff8a00"], ["Good", 44.0, "#22d36b"], ["Excellent", 48.3, "#2f8bff"], ["Superior", 54.0, "#a855f7"]];
      const cls = (v) => { if (v == null) return null; let c = "POOR"; VO2_BANDS.forEach(([n, lo]) => { if (v >= lo) c = n.toUpperCase(); }); return c; };
      const best = current ? current.value : null;
      const heroCard = h("article", { class: "card vo2-hero" }, [
        h("div", { class: "vo2-top" }, [h("p", { class: "kicker" }, ["VO₂max nu"]), cls(best) ? h("span", { class: "vo2-badge" }, [cls(best)]) : null]),
        h("div", { class: "vo2-nums" }, [
          h("div", { class: "vo2-num run" }, [h("span", {}, ["Løb"]), h("b", {}, [r0(current && current.value)]), h("em", {}, [current ? shortDate(current.date) : ""])]),
          h("div", { class: "vo2-num bike" }, [h("span", {}, ["Cykling"]), h("b", {}, [r0(vo2.currentCycling && vo2.currentCycling.value)]), h("em", {}, [vo2.currentCycling ? shortDate(vo2.currentCycling.date) : ""])]),
        ]),
        h("div", { class: "trend-chips" }, [trendChip("7 d", trends["7"], true), trendChip("30 d", trends["30"], true), trendChip("90 d", trends["90"], true)]),
        current ? (() => {
          const lo = 31.5, hi = 62, pos = (v) => Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100));
          const bar = h("div", { class: "vo2-scale" }, VO2_BANDS.map(([n, from, col], i) => {
            const to = i < VO2_BANDS.length - 1 ? VO2_BANDS[i + 1][1] : hi;
            return h("span", { style: "flex:" + (to - from) + ";background:" + col + (n === "Superior" ? "" : "55") }, []);
          }));
          const mk = h("i", { class: "vo2-marker", style: "left:" + pos(current.value) + "%" }, []);
          bar.append(mk);

          return h("div", { class: "vo2-scale-wrap" }, [bar,
            h("div", { class: "vo2-scale-labels" }, VO2_BANDS.map(([n]) => h("span", {}, [n])))]);
        })() : null,
      ]);
      const peakCard = h("article", { class: "card vo2-mini" }, [
        h("p", { class: "kicker" }, ["Højeste nogensinde"]),
        h("div", { class: "figure lg" }, [vo2.peak ? nf1.format(vo2.peak.value) : "–"]),
        h("p", { class: "sub" }, [vo2.peak ? shortDate(vo2.peak.date) : ""]),
        vo2.peakCycling ? h("p", { class: "sub" }, ["Cykling " + nf1.format(vo2.peakCycling.value)]) : null,
      ]);
      const ironman = (vo2.around || []).find((event) => event.kind === "ironman");
      const goalCard = h("article", { class: "card vo2-mini" }, [
        h("p", { class: "kicker" }, ["Mål " + vo2.goal]),
        current ? (() => {
          const v = Math.round(current.value), g = vo2.goal, f = Math.min(1, v / g), C = 2 * Math.PI * 34;
          const w = h("div", { class: "goal-ring" }); w.innerHTML = `<svg viewBox="0 0 80 80" width="96" height="96"><circle cx="40" cy="40" r="34" fill="none" stroke="rgba(255,255,255,.08)" stroke-width="7"/><circle cx="40" cy="40" r="34" fill="none" stroke="#2ef2ff" stroke-width="7" stroke-linecap="round" stroke-dasharray="${(f * C).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 40 40)" style="filter:drop-shadow(0 0 4px #2ef2ff)"/><text x="40" y="44" text-anchor="middle" fill="#f6f2ea" font-size="17" font-family="Barlow Condensed, Arial Narrow, sans-serif" font-weight="700">${v}/${g}</text></svg>`;
          return w; })() : h("div", { class: "figure lg" }, ["–"]),
        h("p", { class: "sub" }, [current ? (current.value >= vo2.goal ? "Nået" : signedOne(vo2.goal - current.value) + " til målet (løb)") : ""]),
      ]);
      root.append(heroCard);
      root.append(h("section", { class: "vo2-pair" }, [peakCard, goalCard]));
      const fc = data.fitness && data.fitness.current;
      if (fc && fc.fitness > 0 && fc.fatigue != null) {
        const ratio = fc.fatigue / fc.fitness, pos = Math.max(0, Math.min(100, (ratio - 0.5) / 1.5 * 100));
        const zone = ratio < 0.8 ? ["Lav", "#49c2ff"] : ratio <= 1.3 ? ["Optimal", "#3ee08f"] : ratio <= 1.5 ? ["Høj", "#ffb020"] : ["Overbelastning", "#ff5d73"];
        root.append(h("article", { class: "card load-gauge" }, [
          h("div", { class: "vo2-top" }, [h("p", { class: "kicker" }, ["Belastning (træthed/fitness)"]), h("b", { style: "color:" + zone[1] + ";text-shadow:0 0 10px " + zone[1] }, [zone[0] + " · " + nf1.format(ratio)])]),
          h("div", { class: "lg-bar" }, [h("span", { style: "flex:30;background:#49c2ff66" }), h("span", { style: "flex:50;background:#3ee08f88" }), h("span", { style: "flex:20;background:#ffb02088" }), h("span", { style: "flex:50;background:#ff5d7366" }), h("i", { class: "vo2-marker", style: "left:" + pos + "%" })]),
          h("div", { class: "vo2-scale-labels" }, [h("span", {}, ["0,5"]), h("span", {}, ["0,8"]), h("span", {}, ["1,3"]), h("span", {}, ["1,5"]), h("span", {}, ["2,0"])]),
        ]));
      }
      root.append(h("section", { class: "hero" }, [fitnessAgeCard(vo2.fitnessAge || data.fitnessAge)]));
      root.append(vo2Chart(vo2));
      root.append(weightChart(data));
      root.append(h("section", { class: "split" }, [analysisCard(vo2), h("div", { class: "stack" }, [roadCard(vo2), eventTable(vo2)].filter(Boolean))]));
      const removed = (vo2.outliers && vo2.outliers.run) || [];
      root.append(h("p", { class: "note" }, [
        "Data fra " + (vo2.first ? shortDate(vo2.first) : "–") + " (" + (vo2.history.run || []).length + " målinger løb, " + (vo2.history.cycling || []).length + " cykling). "
        + (removed.length ? removed.length + " enkeltstående udsving er sorteret fra (fx " + removed.slice(0, 3).map((row) => nf1.format(row.value) + " d. " + shortDate(row.date)).join(", ") + "). " : "")
        + "Tallene i analysen er beregnet ud fra dine aktiviteter; korrelation er ikke det samme som årsag.",
      ]));
      return root;
    }
    function renderDevelopment(data) {
      const root = h("div");
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Udvikling"]), h("h2", {}, ["5 km og løbeteknik"])]),
      ]));
      const vo2 = state.vo2;
      if (!vo2) {
        if (!state.vo2Error) loadVo2(false);
        root.append(h("div", { class: "loading" }, [
          h("strong", {}, [state.vo2Error ? "VO₂max kunne ikke hentes" : "Henter udviklingshistorik"]),
          h("p", { class: "sub" }, [state.vo2Error || "Samler VO₂max- og 5 km-data."]),
        ]));
        return root;
      }
      const history = (vo2.history && vo2.history.run) || [];
      const baseline = history[0] || null;
      const current = vo2.current;
      const goal60 = Number(vo2.goal) || 60;

      const goals = (data.goals || []).concat(data.goal ? [data.goal] : []);
      const goal = goals.find((item) => item.distance === "5k") || null;
      const targetSeconds = goal ? goal.goalSeconds : 20 * 60; // TILPAS
      if (!state.records && !state.recordsError) loadRecords(false);
      const monthly = (state.records && state.records.monthly && state.records.monthly["5k"]) || [];
      const series = goal && Array.isArray(goal.series) ? goal.series : [];
      let monthlyBest = null;
      const monthlySeries = monthly.map((row) => {
        monthlyBest = monthlyBest == null ? row.seconds : Math.min(monthlyBest, row.seconds);
        return { date: row.date, best: monthlyBest, goal: targetSeconds };
      });
      const firstFiveK = series.find((row) => row.best != null || row.effort != null || row.predicted != null) || monthly[0];
      const firstFiveKTime = firstFiveK && (firstFiveK.best ?? firstFiveK.effort ?? firstFiveK.predicted ?? firstFiveK.seconds);
      const bestFiveK = goal && goal.best
        ? goal.best
        : monthly.length ? monthly.reduce((best, row) => row.seconds < best.seconds ? row : best) : [...series].reverse().find((row) => row.best != null);
      const currentFiveK = bestFiveK && (bestFiveK.seconds ?? bestFiveK.best);
      const gap = currentFiveK == null ? null : currentFiveK - targetSeconds;
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["5 km"]), h("h2", {}, ["Vejen til dit 5 km-mål"])]),
      ]));
      root.append(h("section", { class: "hero" }, [
        plainStat("Første registrering", firstFiveKTime == null ? "–" : clock(firstFiveKTime), firstFiveK ? shortDate(firstFiveK.date) : "Ingen historik"),
        plainStat("Bedste tid", currentFiveK == null ? "–" : clock(currentFiveK), bestFiveK && bestFiveK.date ? shortDate(bestFiveK.date) : "Ingen registreret 5 km"),
        plainStat("Mål", clock(targetSeconds), pace(targetSeconds / 5) + " /km"),
        plainStat("Til målet", gap == null ? "–" : signedClock(gap), gap == null ? "Ingen sammenlignelig tid" : gap <= 0 ? "Målet er nået" : "fra din bedste tid"),
      ]));
      const fiveKCard = h("article", { class: "card" }, [
        h("h2", {}, ["5 km over tid"]),
        h("p", { class: "sub" }, ["Første registrering, bedste tid til dato, hurtige splits og Garmins forudsigelse sammenholdt med målet."]),
      ]);
      const chartSeries = series.length > 1 ? series : monthlySeries;
      const fkGoal = Object.assign({ goalSeconds: targetSeconds, goalDate: "2099-01-01" }, goal || {});
      fiveKCard.append(fiveKChart(data, fkGoal, chartSeries));
      root.append(fiveKCard);
      const aero = data.aerobicTrend;
      const economyCard = h("article", { class: "card" }, [
        h("p", { class: "kicker blue" }, ["Fart på samme puls · 2026"]),
        h("h2", {}, [(aero && aero.headline) || "Fart på samme puls"]),
        h("p", { class: "sub" }, [(aero && aero.detail) || "Dit tempo på rolige ture omregnet til " + ((aero && aero.referenceHr) || 152) + " i puls. Lavere er bedre."]),
      ]);
      const economyRows = (aero && aero.series) || [];
      if (economyRows.length > 1) {
        economyCard.append(chart(economyRows, {
          keys: ["pace"], colors: ["#2ed9c3"], names: ["Tempo ved " + aero.referenceHr + " i puls"],
          invert: true, auto: true, height: 190, fmt: (value) => pace(value) + " /km",
          label: (row) => new Intl.DateTimeFormat("da-DK", { month: "long" }).format(new Date(row.date + "T12:00:00")) + " · " + row.runs + " ture",
        }));
      } else {
        economyCard.append(h("p", { class: "sub" }, ["Der er endnu ikke nok rolige ture med puls i år."]));
      }
      root.append(economyCard);
      const techniqueRows = data.runningTechnique || [];
      root.append(h("div", { class: "section-head" }, [
        h("div", {}, [h("p", { class: "kicker" }, ["Løbeteknik"]), h("h2", {}, ["Running dynamics"])]),
      ]));
      const techniqueMetrics = [
        ["cadence", "Kadence", "spm", "#fc4c02", (value) => value >= 170 && value <= 190],
        ["strideCm", "Skridtlængde", "cm", "#49c2ff", (value) => value >= 100 && value <= 130],
        ["groundContactMs", "Ground contact time", "ms", "#8d7cff", (value) => value >= 200 && value <= 260],
        ["verticalOscillationCm", "Vertikal oscillation", "cm", "#2ed9c3", (value) => value > 0 && value <= 10],
      ];
      techniqueMetrics.forEach(([key, label, unit, color, inRange]) => {
        const rows = techniqueRows.filter((row) => Number.isFinite(Number(row[key])));
        if (!rows.length) return;
        const latest = Number(rows[rows.length - 1][key]);
        const card = h("article", { class: "card" }, [
          h("p", { class: "kicker blue" }, [label]),
          h("h3", {}, [nf1.format(latest) + " " + unit]),
          h("p", { class: inRange(latest) ? "good" : "warn-text" },
            [inRange(latest) ? "Inden for pejlemærket" : "Muligt fokuspunkt"]),
        ]);
        if (rows.length > 1) {
          card.append(chart(rows.map((row) => ({ date: row.date, value: row[key] })), {
            keys: ["value"], colors: [color], names: [label], auto: true, height: 130,
            fmt: (value) => nf1.format(value) + " " + unit,
            label: (row) => longDate(row.date),
          }));
        }
        root.append(card);
      });
      if (!techniqueRows.length) {
        root.append(h("p", { class: "sub" }, ["Ingen løbeteknikdata fra Epix i de seneste aktiviteter."]));
      } else {
        root.append(h("p", { class: "note" }, [
          "Pejlemærkerne er enkle referenceintervaller, ikke individuelle diagnoser; vurder især udviklingen over tid og sammen med terræn og fart.",
        ]));
      }
      if (vo2.analysis) {
      }
      root.append(h("p", { class: "note" }, ["Baseline er den første registrerede Garmin-måling eller 5 km-værdi, ikke en laboratoriemåling. VO₂max, race predictor og træningsdata kan vise udvikling, men kan ikke alene bevise, at ét bestemt pas skabte ændringen."]));
      return root;
    }

    function render() {
      liveNext(state.data);
      normalizeView();
      const data = state.data;
      document.querySelectorAll("#menu button").forEach((button) => {
        button.classList.toggle("active", button.dataset.view === state.view);
      });
      const titles = Object.fromEntries(VIEWS);
      writeHash();
      applyPhoto(state.view);
      document.getElementById("title").textContent = titles[state.view] || BRAND.name;
      hideTip();
      document.getElementById("subtitle").textContent = data
        ? longDate(data.date)
        : (STATIC_MODE ? "Låst" : "Henter Garmin Connect…");
      document.getElementById("subtitle").hidden = state.view !== "today";
      document.querySelector(".top-actions").style.display = "none";
      syncTabs();
      const goalHint = null;
      if (goalHint && data && data.goal && data.goal.label) goalHint.textContent = data.goal.label;
      const stage = document.getElementById("stage");
      stage.replaceChildren();
      if (!data) {
        stage.append(h("div", { class: "loading" }, [h("strong", {}, ["Henter"]), h("p", { class: "sub" }, ["Søvn, puls og de seneste måneders træning."])]));
        return;
      }
      const SECTION_RENDER = { weekgoal: renderWeekGoal, shoes: renderShoes, hrv: renderHrv, today: renderToday, daily: renderDaily, weeks: renderPlan, week: renderWeekly, plan: renderPlan, goal: renderGoal, raceplan: renderRacePlan, feed: renderFeed, fitness: renderFitness, zones: renderZones, efforts: renderEfforts, history: renderHistory, ironman: renderIronman, vo2max: renderVo2max, development: renderDevelopment };
      const tab = h("div", { class: "tab-stack" });
      (TAB_SECTIONS[state.view] || ["today"]).forEach((name) => {
        const section = h("section", { class: "tab-section", "data-section": name });
        try {
          const fn = SECTION_RENDER[name];
          if (fn) section.append(fn(data));
        } catch (error) {
          section.append(h("p", { class: "empty" }, ["Visningen fejlede: " + error.message]));
        }
        tab.append(section);
      });
      stage.append(tab);
      if (state.section) {
        const target = stage.querySelector('[data-section="' + state.section + '"]');
        state.section = null;
        if (target && target.scrollIntoView) setTimeout(() => target.scrollIntoView({ block: "start" }), 0);
      }
      markGlass();
      syncDetail();
    }

    function applyPhoto(view) {
      const hero = document.getElementById("photo-hero");
      const img = document.getElementById("photo-img");
      const tab = view === "efforts" ? view + "/" + state.recordSport : view;
      const key = PHOTOS.byTab[tab] || PHOTOS.byView[view] || PHOTOS.fallback;
      const photo = PHOTOS.files[key] || PHOTOS.files[PHOTOS.fallback];
      if (!hero || !img) return;
      // Photos only as the Resultater hero; every other tab keeps the clean dark background.
      document.body.classList.toggle("has-hero", false);
      hero.hidden = true; return;
      hero.dataset.photo = key;
      hero.style.setProperty("--photo-pos", photo.position || "50% 35%");
      // Static mode: photos come decrypted from photos.enc.json as blob: URLs.
      const src = STATIC_MODE ? state.photoUrls[photo.src.split("/").pop().replace(/\.webp$/, "")] : photo.src;
      if (!src) { hero.hidden = true; img.removeAttribute("src"); delete img.dataset.src; return; }
      if (img.dataset.src === src) { hero.hidden = false; markGlass(); return; }
      img.dataset.src = src;
      img.classList.remove("ready");
      img.onload = () => { if (state.view !== "results") return; hero.hidden = false; img.classList.add("ready"); markGlass(); };
      img.onerror = () => { hero.hidden = true; };
      img.src = src;
    }

    // Cards that sit on top of the photo get a glass look; the rest keep the solid dark cards.
    function markGlass() {
      const hero = document.getElementById("photo-hero");
      const content = document.querySelector(".content");
      if (!hero || !content) return;
      if (hero.hidden) { document.querySelectorAll("#stage .glass, #banner .glass").forEach((el) => el.classList.remove("glass")); return; }
      const top = content.getBoundingClientRect().top;
      const limit = hero.offsetHeight - 24;
      document.querySelectorAll("#stage .card, #stage .reco, #stage .record-tabs button, #banner .banner").forEach((el) => {
        el.classList.toggle("glass", el.getBoundingClientRect().top - top < limit);
      });
    }
    let glassTimer = 0;
    window.addEventListener("resize", () => { clearTimeout(glassTimer); glassTimer = setTimeout(markGlass, 120); });

    async function load(refresh) {
      const button = document.getElementById("refresh");
      if (STATIC_MODE) return reloadSnapshot(button);
      if (refresh && state.records) {
        state.records = null;
        loadRecords(true);
      }
      if (refresh && state.races) {
        state.races = null;
        loadRaces(true);
      }
      button.disabled = true;
      if (!state.data) render();
      try {
        const response = await fetch("/api/dashboard" + (refresh ? "?refresh=1" : ""));
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "Garmin");
        state.data = payload;
        liveDate(state.data);
        const banner = document.getElementById("banner");
        banner.replaceChildren();
        if (payload.warnings && payload.warnings.length) {
          banner.append(h("div", { class: "banner" }, ["Noget kunne ikke hentes: " + payload.warnings.join(", ")]));
        }
      } catch (error) {
        const banner = document.getElementById("banner");
        banner.replaceChildren(h("div", { class: "banner" }, ["Garmin svarede ikke (" + error.message + "). De seneste tal bliver stående, hvis de allerede er hentet."]));
        if (!state.data) {
          document.getElementById("stage").replaceChildren(h("p", { class: "empty" }, ["Ingen data endnu."]));
          document.getElementById("subtitle").textContent = "Ingen data";
        }
      } finally {
        button.disabled = false;
      }
      if (state.data) render();
    }
    // ----- Static mode: encrypted snapshot (data.enc.json) unlocked with WebCrypto -----
    const KEY_STORE = "dp-key-v1";
    function fromB64(text) {
      const bin = atob(text);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }
    function toB64(buffer) {
      const bytes = new Uint8Array(buffer);
      let text = "";
      for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      return btoa(text);
    }
    function updatedText(iso) {
      const date = new Date(iso);
      if (Number.isNaN(date.getTime())) return iso;
      const time = String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
      const today = isoDate(new Date());
      const day = isoDate(date);
      if (day === today) return "i dag " + time;
      return new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short" }).format(date) + " " + time;
    }
    async function fetchDoc(name, noStore) {
      const response = await fetch("/" + name, noStore ? { cache: "no-store" } : {});
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    }
    async function deriveKey(password, doc) {
      const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]);
      return crypto.subtle.deriveKey(
        { name: "PBKDF2", salt: fromB64(doc.salt), iterations: doc.iterations, hash: "SHA-256" },
        base, { name: "AES-GCM", length: 256 }, true, ["decrypt"]);
    }
    async function decryptDoc(doc, key) {
      const plain = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: fromB64(doc.iv), additionalData: new TextEncoder().encode(doc.aad || ""), tagLength: 128 },
        key, fromB64(doc.ciphertext));
      let bytes = plain;
      if (doc.compression === "gzip") {
        bytes = await new Response(new Blob([plain]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      }
      return JSON.parse(new TextDecoder().decode(bytes));
    }
    function applyBundle(bundle) {
      state.bundle = bundle;
      state.data = bundle.dashboard;
      state.records = bundle.records || null;
      state.races = bundle.races || null;
      state.vo2 = bundle.vo2max || null;
      state.vo2Error = bundle.vo2max ? null : "ikke med i denne opdatering";
      state.extra = Object.assign({}, bundle.activities || {});
      state.generatedAt = bundle.generatedAt;
      const warnings = [].concat((bundle.dashboard || {}).warnings || [], bundle.exportWarnings || []);
      if (warnings.length) console.warn("Opdateringsadvarsler:", warnings.join(", "));
      document.getElementById("banner").replaceChildren();
      liveDate(state.data);
    }
    function savedKey(doc) {
      try {
        const saved = JSON.parse(localStorage.getItem(KEY_STORE) || "null");
        return saved && saved.salt === doc.salt && saved.iterations === doc.iterations ? saved : null;
      } catch (error) {
        return null;
      }
    }
    function forgetKey() {
      try { localStorage.removeItem(KEY_STORE); } catch (error) { /* private mode */ }
    }
    function lockMessage(text) {
      document.getElementById("lock-error").textContent = text || "";
    }
    async function unlockWith(key, doc, remember) {
      const bundle = await decryptDoc(doc, key);
      state.key = key;
      state.doc = doc;
      applyBundle(bundle);
      if (remember) {
        localStorage.setItem(KEY_STORE, JSON.stringify({ salt: doc.salt, iterations: doc.iterations, key: toB64(await crypto.subtle.exportKey("raw", key)) }));
      }
      document.documentElement.classList.add("unlocked");
      document.getElementById("lock-password").value = "";
      document.getElementById("refresh").disabled = false;
      render();
      loadPhotos();
      syncRemote();
    }
    async function loadPhotos() {
      try {
        const map = await decryptDoc(await fetchDoc("photos.enc.json", false), state.key);
        for (const [name, data] of Object.entries(map)) {
          if (state.photoUrls[name.replace(/\.webp$/, "")]) continue;
          state.photoUrls[name.replace(/\.webp$/, "")] = URL.createObjectURL(new Blob([fromB64(data)], { type: "image/webp" }));
        }
        applyPhoto(state.view);
        if (state.view === "today" && state.photoUrls.avatar && !document.querySelector(".pf-avatar img")) render();
      } catch (error) {
        /* The dashboard works without photos. */
      }
    }
    function relock(message) {
      forgetKey();
      state.key = null;
      state.analyses = {};
      state.body = null;
      document.documentElement.classList.remove("unlocked");
      lockMessage(message);
      document.getElementById("lock-password").focus();
    }
    let remoteSyncBusy = false;
    async function fetchJson(url) {
      const response = await fetch(url, { cache: "no-store" });
      let doc = null;
      try { doc = await response.json(); } catch (error) { doc = null; }
      if (!response.ok) throw new Error((doc && doc.error) || ("HTTP " + response.status));
      return doc;
    }
    async function loadAnalyses() {
      // Primary: Render API (encrypted store in the GitHub data branch). Fallback: mirror in the hourly snapshot.
      let primaryError = null;
      try {
        return { doc: await decryptDoc(await fetchJson("/api/analyses"), state.key), error: null };
      } catch (error) {
        primaryError = error;
      }
      try {
        return { doc: await decryptDoc(await fetchJson("/analyses.enc.json"), state.key), error: primaryError };
      } catch (error) {
        throw primaryError;
      }
    }
    function setAnalyses(doc) {
      state.grokSeed = (doc && Array.isArray(doc.predictions5k)) ? doc.predictions5k : [];
      state.analyses = Object.fromEntries(
        ((doc && doc.analyses) || []).map((item) => [String(item.activityId), item])
      );
    }
    async function syncRemote() {
      if (!STATIC_MODE || !state.key || remoteSyncBusy) return;
      remoteSyncBusy = true;
      const previousPlan = state.data ? JSON.stringify(state.data.plan) : "";
      const previousAnalyses = JSON.stringify(state.analyses);
      const problems = [];
      try {
        const [calendarResult, analysesResult] = await Promise.allSettled([
          fetchJson("/api/calendar").then((doc) => decryptDoc(doc, state.key)),
          loadAnalyses(),
        ]);
        if (calendarResult.status === "fulfilled" && calendarResult.value && state.data) {
          state.data.plan = calendarResult.value;
          if (state.bundle && state.bundle.dashboard) state.bundle.dashboard.plan = calendarResult.value;
        } else if (calendarResult.status === "rejected") {
          // Keep the box-pushed plan from the snapshot; today's session still shows.
          problems.push("kalender: " + String(calendarResult.reason && calendarResult.reason.message || "fejl").replace(/\.+$/, ""));
        }
        if (analysesResult.status === "fulfilled") {
          setAnalyses(analysesResult.value.doc);
        } else {
          problems.push("analyser: " + String(analysesResult.reason && analysesResult.reason.message || "fejl").replace(/\.+$/, ""));
        }
        state.remoteError = problems.length ? problems.join("; ") : null;
      } finally {
        remoteSyncBusy = false;
        if (state.data) {
          const banner = document.getElementById("banner");
          const existing = banner.querySelector(".remote-warning");
          const text = state.remoteError
            ? (/invalid_grant/.test(state.remoteError)
              ? "Google-kalenderen er afbrudt (invalid_grant): refresh-tokenet er udløbet eller tilbagekaldt og skal fornyes i Render. Viser planen fra seneste snapshot."
              : "Kunne ikke opdatere " + state.remoteError + ". Viser planen fra seneste snapshot.")
            : null;
          if (text) {
            if (!existing) banner.append(h("div", { class: "banner remote-warning" }, [text]));
            else existing.textContent = text;
          } else if (existing) {
            existing.remove();
          }
          if (previousPlan !== JSON.stringify(state.data.plan) || previousAnalyses !== JSON.stringify(state.analyses)) render();
        }
      }
    }
    window.setInterval(syncRemote, 60_000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") syncRemote();
    });
    async function reloadSnapshot(button) {
      if (!state.key) return;
      button.disabled = true;
      try {
        const doc = await fetchDoc("data.enc.json", true);
        try {
          applyBundle(await decryptDoc(doc, state.key));
          state.doc = doc;
        } catch (error) {
          state.doc = doc;
          relock("Adgangskoden er skiftet. Lås op igen.");
          return;
        }
      } catch (error) {
        document.getElementById("banner").replaceChildren(h("div", { class: "banner" }, ["Kunne ikke hente nye data (" + error.message + "). Viser seneste snapshot."]));
      } finally {
        button.disabled = false;
      }
      syncRemote();
      render();
    }
    const BUILD_VERSION = (document.querySelector('script[src^="/app.js"]') || { src: "" }).src.split("v=")[1] || "dev";
    async function staticBoot() {
      if ("serviceWorker" in navigator) {
        // New deploy -> new sw.js (byte change) -> skipWaiting/clients.claim -> reload once onto the new UI.
        const hadController = !!navigator.serviceWorker.controller;
        let reloaded = false;
        navigator.serviceWorker.addEventListener("controllerchange", () => {
          if (!hadController || reloaded || sessionStorage.getItem("sw-reloaded") === BUILD_VERSION) return;
          reloaded = true;
          sessionStorage.setItem("sw-reloaded", BUILD_VERSION);
          location.reload();
        });
        navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).then((registration) => {
          registration.update().catch(() => {});
          document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") registration.update().catch(() => {}); });
        }).catch(() => {});
      }
      const lockBtn = document.getElementById("lock-btn");
      lockBtn.hidden = false;
      lockBtn.addEventListener("click", () => { relock(""); state.bundle = null; state.data = null; render(); });
      const form = document.getElementById("lock-form");
      const submit = document.getElementById("lock-submit");
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const password = document.getElementById("lock-password").value;
        if (!password || !state.doc) return;
        submit.disabled = true;
        submit.textContent = "Låser op…";
        lockMessage("");
        try {
          const key = await deriveKey(password, state.doc);
          await unlockWith(key, state.doc, document.getElementById("lock-remember").checked);
        } catch (error) {
          lockMessage(error && error.name === "OperationError" ? "Forkert adgangskode. Prøv igen." : "Kunne ikke låse op (" + (error.message || error.name) + ").");
          const card = document.getElementById("lock-card");
          card.classList.remove("shake");
          void card.offsetWidth;
          card.classList.add("shake");
          document.getElementById("lock-password").select();
        } finally {
          submit.disabled = false;
          submit.textContent = "Lås op";
        }
      });
      render();
      if (!window.crypto || !crypto.subtle || !("DecompressionStream" in window)) {
        lockMessage("Browseren mangler WebCrypto/DecompressionStream (kræver iOS 16.4+ og https).");
        submit.disabled = true;
        return;
      }
      try {
        state.doc = await fetchDoc("data.enc.json", true);
        document.getElementById("lock-stamp").textContent = state.doc.generatedAt ? "Data opdateret " + updatedText(state.doc.generatedAt) : "";
      } catch (error) {
        lockMessage("Kunne ikke hente data (" + error.message + "). Er du offline?");
        return;
      }
      const saved = savedKey(state.doc);
      if (saved) {
        try {
          const key = await crypto.subtle.importKey("raw", fromB64(saved.key), "AES-GCM", true, ["decrypt"]);
          await unlockWith(key, state.doc, false);
          return;
        } catch (error) {
          forgetKey();
        }
      }
      document.getElementById("lock-password").focus();
    }
    if (STATIC_MODE) staticBoot();
    else load(false);
  