const CFG = window.TRIALDIFF_CONFIG || { staticMode: false, liveApiEnabled: true };
const IS_STATIC = Boolean(CFG.staticMode);
const HAS_LIVE_API = !IS_STATIC || Boolean(CFG.liveApiEnabled);

const PRO_URL = CFG.proCheckoutUrl || "https://buy.stripe.com/aFa00i35W69e5lk7H29R600";

if (new URLSearchParams(window.location.search).get("pro") === "activated") {
  window.addEventListener("DOMContentLoaded", () => {
    const msg = $("wlMessage");
    if (msg) {
      msg.innerHTML = `<div class="toast-box"><strong>Welcome to Medical Deep Research Pro!</strong> Your Stripe subscription is active. Enter your email &amp; optional Telegram Chat ID above to customize your watched tickers anytime.</div>`;
    }
  });
}

const state = {
  tier: "pro",
  selectedWatchlist: new Set(["VKTX", "MRNA", "CRSP", "SMMT", "RVMD"]),
  companies: [],
  staticFeed: [],
};

const $ = (id) => document.getElementById(id);

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function tickerPageHref(ticker) {
  return IS_STATIC ? `./ticker/${encodeURIComponent(ticker)}/` : `/ticker/${encodeURIComponent(ticker)}`;
}

function directionBadge(dir) {
  if (dir === "BULLISH_SIGNAL") return '<span class="pill pill-bullish">CATALYST / READOUT</span>';
  if (dir === "BEARISH_RISK") return '<span class="pill pill-bearish">RISK / DELAY / HALT</span>';
  return '<span class="pill pill-neutral">WATCH</span>';
}

async function fetchJSON(url, opts) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function loadOverview() {
  const data = await fetchJSON(IS_STATIC ? "./data/overview.json" : "/api/overview");
  $("kpiCompanies").textContent = data.counts.companies;
  $("kpiTrials").textContent = data.counts.trials;
  $("kpiPhase3").textContent = data.counts.phase3_trials;
  $("kpiSignals").textContent = data.counts.signals;
  $("kpiCritical").textContent = data.counts.critical_high_signals;
  $("kpiSec").textContent = data.counts.sec_filings;

  const sp = data.spend;
  $("kpiSpend").textContent = `$${sp.monthly_usd.toFixed(2)} / $${sp.monthly_cap_usd.toFixed(2)}`;
  $("budgetFill").style.width = `${Math.min(100, sp.monthly_pct_used)}%`;
  $("kpiBudgetMode").textContent = sp.budget_locked
    ? "CIRCUIT LOCKED: Spend cap reached"
    : sp.gemini_configured
      ? `Gemini (${sp.gemini_model}) Guarded`
      : "Deterministic $0.00 Mode (Cap Armed)";

  const last = data.last_sync;
  if (IS_STATIC) {
    $("syncBtn").textContent = "Auto-Synced Daily (7 AM ET)";
    $("syncBtn").disabled = false;
    $("lastSyncBadge").textContent = last
      ? `Auto-Sync: ${last.status} (${(last.finished_at || last.started_at).replace("T", " ").slice(0, 16)} UTC)`
      : "Auto-Sync: Active";
  } else if (data.sync_state.running) {
    $("lastSyncBadge").textContent = "Sync: Running live...";
    $("syncBtn").disabled = true;
    $("syncBtn").textContent = "Syncing Live APIs...";
  } else {
    $("syncBtn").disabled = false;
    $("syncBtn").textContent = "Run Live Sync Now";
    $("lastSyncBadge").textContent = last
      ? `Last Sync: ${last.status} (${(last.finished_at || last.started_at).replace("T", " ").slice(0, 16)} UTC)`
      : "Last Sync: Never";
  }
}

function renderUniverseTable(query = "") {
  const q = query.trim().toLowerCase();
  const filtered = q
    ? state.companies.filter(
        (c) => c.ticker.toLowerCase().includes(q) || c.company_name.toLowerCase().includes(q)
      )
    : state.companies;

  const tbody = $("universeBody");
  tbody.innerHTML = filtered.map((c) => `
    <tr class="clickable" data-ticker="${esc(c.ticker)}">
      <td>
        <strong class="mono" style="color:#fff">$${esc(c.ticker)}</strong>
        <div class="muted" style="font-size:11px">${esc(c.company_name.slice(0, 24))}</div>
      </td>
      <td class="mono">${c.trial_count}</td>
      <td class="mono">${c.signal_count}</td>
      <td class="mono">${esc(c.next_catalyst_date || "—")}</td>
      <td><a class="btn btn-secondary btn-xs" href="${tickerPageHref(c.ticker)}" onclick="event.stopPropagation()">Page</a></td>
    </tr>
  `).join("");

  tbody.querySelectorAll("tr.clickable").forEach((tr) => {
    tr.addEventListener("click", () => openTickerModal(tr.dataset.ticker));
  });
}

async function loadUniverse() {
  const { companies } = await fetchJSON(IS_STATIC ? "./data/tickers.json" : "/api/tickers");
  state.companies = companies;

  const filterSel = $("filterTicker");
  const currentVal = filterSel.value;
  filterSel.innerHTML = '<option value="">All Tickers (' + companies.length + ')</option>' +
    companies.map((c) => `<option value="${esc(c.ticker)}">$${esc(c.ticker)} — ${esc(c.company_name)}</option>`).join("");
  filterSel.value = currentVal;

  const searchBox = $("universeSearch");
  renderUniverseTable(searchBox ? searchBox.value : "");
  renderWatchlistChips();
}

function renderWatchlistChips() {
  const wrap = $("wlChips");
  const allSel = state.selectedWatchlist.has("*") ? "selected" : "";
  const featured = [
    "VKTX", "SMMT", "RVMD", "MDGL", "ALT", "GPCR", "RNA", "DYN",
    "CRSP", "CYTK", "IMVT", "BBIO", "SRPT", "MRNA", "VRTX", "IOVA"
  ].filter((tk) => state.companies.some((c) => c.ticker === tk));

  wrap.innerHTML =
    `<button type="button" class="chip ${allSel}" data-tk="*">ALL ${state.companies.length} BIOTECHS</button>` +
    featured.map((tk) => {
      const sel = state.selectedWatchlist.has(tk) ? "selected" : "";
      return `<button type="button" class="chip ${sel}" data-tk="${esc(tk)}">$${esc(tk)}</button>`;
    }).join("");

  wrap.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tk = btn.dataset.tk;
      if (tk === "*") {
        if (state.selectedWatchlist.has("*")) state.selectedWatchlist.delete("*");
        else state.selectedWatchlist = new Set(["*"]);
      } else {
        state.selectedWatchlist.delete("*");
        if (state.selectedWatchlist.has(tk)) state.selectedWatchlist.delete(tk);
        else state.selectedWatchlist.add(tk);
      }
      renderWatchlistChips();
    });
  });
}

function getFilteredStaticFeed() {
  const tk = $("filterTicker").value;
  const ph = $("filterPhase").value;
  const sev = $("filterSeverity").value;
  const dir = $("filterDirection").value;
  const delayHrs = CFG.freeDelayHours || 24;
  const priceUsd = CFG.proPriceUsd || 29;

  const filtered = state.staticFeed.filter((s) => {
    if (tk && s.ticker !== tk) return false;
    if (ph && !(s.phase || "").toUpperCase().includes(ph)) return false;
    if (sev && s.severity !== sev) return false;
    if (dir && s.catalyst_direction !== dir) return false;
    return true;
  });

  return filtered.map((s, idx) => {
    const copy = { ...s };
    if (state.tier === "free" && idx < 3 && (s.severity === "CRITICAL" || s.severity === "HIGH")) {
      copy.pro_locked = true;
      copy.clinical_summary =
        `Real-time clinical breakdown locked for ${delayHrs}h on the Free tier. ` +
        `Pro subscribers ($${priceUsd}/mo) receive instant Telegram/email alerts the minute ClinicalTrials.gov publishes changes.`;
    } else {
      copy.pro_locked = false;
    }
    return copy;
  });
}

async function loadFeed() {
  let items = [];
  if (IS_STATIC) {
    if (!state.staticFeed.length) {
      const data = await fetchJSON("./data/feed.json");
      state.staticFeed = data.items || [];
    }
    items = getFilteredStaticFeed();
  } else {
    const params = new URLSearchParams({ tier: state.tier });
    if ($("filterTicker").value) params.set("ticker", $("filterTicker").value);
    if ($("filterPhase").value) params.set("phase", $("filterPhase").value);
    if ($("filterSeverity").value) params.set("severity", $("filterSeverity").value);
    if ($("filterDirection").value) params.set("direction", $("filterDirection").value);
    const data = await fetchJSON(`/api/feed?${params.toString()}`);
    items = data.items || [];
  }

  $("feedCount").textContent = `${items.length} signal${items.length === 1 ? "" : "s"}`;

  const list = $("signalList");
  if (!items.length) {
    list.innerHTML = '<p class="muted">No signals match your current filters.</p>';
    return;
  }

  list.innerHTML = items.map((s) => {
    const sevCls = `sev-${s.severity.toLowerCase()}`;
    const lockCls = s.pro_locked ? "pro-locked" : "";
    const srcLabel = s.event_source === "SNAPSHOT_DIFF" ? "SNAPSHOT DIFF" : "LIVE REGISTRY";
    const diffLine = s.old_value
      ? `<div class="diff-strip mono"><span class="muted">${esc(s.field_changed)}:</span> <span>${esc(s.old_value)}</span> &rarr; <strong style="color:#fff">${esc(s.new_value)}</strong></div>`
      : (s.new_value ? `<div class="diff-strip mono"><span class="muted">${esc(s.field_changed)}:</span> <strong style="color:#fff">${esc(s.new_value)}</strong></div>` : "");

    return `
      <article class="signal-card ${sevCls} ${lockCls}">
        <div class="card-meta">
          <a class="pill pill-ticker" href="${tickerPageHref(s.ticker)}">$${esc(s.ticker)}</a>
          <span class="pill pill-${s.severity.toLowerCase()}">${esc(s.severity)}</span>
          ${directionBadge(s.catalyst_direction)}
          <span class="pill pill-neutral">${esc(s.phase || "PHASE2/3")}</span>
          <span class="pill pill-neutral">${srcLabel}</span>
          <span class="muted mono">${esc(s.nct_id)} &middot; ${esc(s.registry_date || s.detected_at.slice(0, 10))}</span>
        </div>
        <h3>${esc(s.clinical_headline)}</h3>
        ${diffLine}
        <p>${esc(s.clinical_summary)}</p>
        <div class="card-footer">
          <div class="muted">
            ${s.conditions && s.conditions.length ? esc(s.conditions.slice(0, 2).join(", ")) : "Clinical study"}
            ${s.enrollment_count ? ` &middot; N=${esc(s.enrollment_count)}` : ""}
            ${s.primary_completion_date ? ` &middot; PCD ${esc(s.primary_completion_date)}` : ""}
          </div>
          <div style="display:flex;gap:8px;align-items:center">
            ${s.pro_locked ? `<a class="btn btn-primary btn-xs" href="${esc(PRO_URL)}" target="_blank" rel="noopener">Unlock Pro ($29/mo) &rarr;</a>` : ""}
            <button class="btn btn-secondary btn-xs social-btn" data-id="${s.id}">X / Reddit Post</button>
            <a class="btn btn-secondary btn-xs" href="${esc(s.ct_url)}" target="_blank" rel="noopener">ClinicalTrials.gov &rarr;</a>
          </div>
        </div>
      </article>
    `;
  }).join("");

  list.querySelectorAll(".social-btn").forEach((btn) => {
    btn.addEventListener("click", () => openSocialDraft(Number(btn.dataset.id)));
  });
}

async function openTickerModal(ticker) {
  $("tickerModal").classList.add("open");
  $("modalTitle").textContent = `$${ticker} — Loading...`;
  $("modalSeoLink").href = tickerPageHref(ticker);
  $("modalBody").innerHTML = '<p class="muted">Loading clinical trials &amp; SEC filings...</p>';

  const detail = await fetchJSON(IS_STATIC ? `./data/ticker/${ticker}.json` : `/api/ticker/${ticker}`);
  const co = detail.company;
  $("modalTitle").textContent = `$${co.ticker} — ${co.company_name}`;

  const trialsHtml = detail.trials.map((t) => `
    <tr>
      <td class="mono"><a href="${esc(t.ct_url)}" target="_blank" rel="noopener">${esc(t.nct_id)}</a></td>
      <td>${esc(t.brief_title.slice(0, 90))}</td>
      <td><span class="pill pill-neutral">${esc(t.phase)}</span></td>
      <td class="mono">${esc(t.overall_status)}</td>
      <td class="mono">${esc(t.primary_completion_date || "TBD")}</td>
    </tr>
  `).join("");

  const secHtml = detail.sec_filings.map((f) => `
    <li><span class="pill pill-neutral">${esc(f.form_type)}</span> <span class="mono">${esc(f.filing_date)}</span>
    <a href="${esc(f.sec_url)}" target="_blank" rel="noopener">${esc(f.description)} &rarr;</a></li>
  `).join("");

  $("modalBody").innerHTML = `
    <p class="muted" style="margin-top:0">${esc(co.focus_area)} &middot; SEC CIK <span class="mono">${esc(co.cik)}</span></p>
    <h3 style="margin:14px 0 8px">Active &amp; Recent Phase 2/3 Trials (${detail.trials.length})</h3>
    <div class="table-wrap">
      <table class="data-table">
        <thead><tr><th>NCT ID</th><th>Title</th><th>Phase</th><th>Status</th><th>PCD</th></tr></thead>
        <tbody>${trialsHtml || '<tr><td colspan="5" class="muted">No trials indexed.</td></tr>'}</tbody>
      </table>
    </div>
    <h3 style="margin:16px 0 8px">Official SEC EDGAR Filings (${detail.sec_filings.length})</h3>
    <ul class="sec-list">${secHtml || '<li class="muted">No filings indexed yet.</li>'}</ul>
  `;
}

async function openSocialDraft(id) {
  $("socialModal").classList.add("open");
  if (IS_STATIC) {
    const found = state.staticFeed.find((x) => x.id === id);
    $("socialTextarea").value = found && found.social_draft ? found.social_draft : "Draft unavailable.";
    return;
  }
  $("socialTextarea").value = "Generating compliant alert post...";
  const { draft } = await fetchJSON(`/api/social-draft/${id}`);
  $("socialTextarea").value = draft;
}

async function triggerSync() {
  if (IS_STATIC) {
    await refreshAll();
    $("syncBtn").textContent = "Synced & Up to Date";
    setTimeout(() => ($("syncBtn").textContent = "Auto-Synced Daily (7 AM ET)"), 1800);
    return;
  }
  $("syncBtn").disabled = true;
  $("syncBtn").textContent = "Starting Live Sync...";
  try {
    await fetchJSON("/api/sync", { method: "POST" });
    const poll = setInterval(async () => {
      const ov = await fetchJSON("/api/overview");
      if (!ov.sync_state.running) {
        clearInterval(poll);
        await refreshAll();
      }
    }, 2000);
  } catch (err) {
    alert(err.message);
    $("syncBtn").disabled = false;
    $("syncBtn").textContent = "Run Live Sync Now";
  }
}

async function refreshAll() {
  await Promise.all([loadOverview(), loadUniverse(), loadFeed()]);
}

// Event Listeners
$("syncBtn").addEventListener("click", triggerSync);
["filterTicker", "filterPhase", "filterSeverity", "filterDirection"].forEach((id) => {
  $(id).addEventListener("change", loadFeed);
});

$("tierProBtn").addEventListener("click", () => {
  state.tier = "pro";
  $("tierProBtn").classList.add("active");
  $("tierFreeBtn").classList.remove("active");
  loadFeed();
});
$("tierFreeBtn").addEventListener("click", () => {
  state.tier = "free";
  $("tierFreeBtn").classList.add("active");
  $("tierProBtn").classList.remove("active");
  loadFeed();
});

if ($("universeSearch")) {
  $("universeSearch").addEventListener("input", (e) => renderUniverseTable(e.target.value));
}

$("watchlistForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("wlMessage");
  const email = $("wlEmail").value.trim();
  const tickers = Array.from(state.selectedWatchlist);
  if (!tickers.length) {
    msg.innerHTML = '<div class="toast-box error">Select at least one ticker to watch.</div>';
    return;
  }
  if (!HAS_LIVE_API) {
    localStorage.setItem("trialdiff_watchlist", JSON.stringify({ email, tickers, plan: state.tier }));
    msg.innerHTML = `<div class="toast-box">Saved watchlist locally for <strong>${esc(email)}</strong>.</div>`;
    return;
  }
  try {
    const res = await fetchJSON("/api/watchlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email,
        telegram_chat_id: $("wlTelegram").value.trim(),
        tickers,
        plan: "free",
      }),
    });
    const labelList = res.tickers.includes("*")
      ? "ALL tracked biotechs"
      : res.tickers.map((t) => "$" + esc(t)).join(", ");
    const upgradeLink = PRO_URL
      ? ` &middot; <a href="${esc(PRO_URL)}" target="_blank" rel="noopener" style="color:#6ee7b7;text-decoration:underline">Upgrade to $29/mo Real-Time Pro &rarr;</a>`
      : "";
    msg.innerHTML = `<div class="toast-box">
      Saved in live cloud DB (<strong>${esc(res.plan.toUpperCase())}</strong>) for <strong>${esc(res.email)}</strong>
      (${labelList}).<br>
      <a href="${esc(res.cancel_url)}" target="_blank" style="color:#fff;text-decoration:underline">1-Click Self-Serve Cancel Link</a>${upgradeLink}
    </div>`;
  } catch (err) {
    msg.innerHTML = `<div class="toast-box error">${esc(err.message)}</div>`;
  }
});

$("closeModalBtn").addEventListener("click", () => $("tickerModal").classList.remove("open"));
$("tickerModal").addEventListener("click", (e) => {
  if (e.target === $("tickerModal")) $("tickerModal").classList.remove("open");
});

$("closeSocialBtn").addEventListener("click", () => $("socialModal").classList.remove("open"));
$("copySocialBtn").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("socialTextarea").value);
  $("copySocialBtn").textContent = "Copied!";
  setTimeout(() => ($("copySocialBtn").textContent = "Copy to Clipboard"), 1500);
});

refreshAll();
