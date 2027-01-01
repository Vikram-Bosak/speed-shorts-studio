const DEFAULT_REPO = "Vikram-Bosak/speed-shorts-studio";
const TRACKER_WORKFLOW = "track-speed.yml";
const MARKS_DB_PATH = "docs/data/speed_marks.json";

const els = {
  liveBanner: document.getElementById("liveBanner"),
  btnScanNow: document.getElementById("btnScanNow"),
  btnToggleSettings: document.getElementById("btnToggleSettings"),
  settingsPanel: document.getElementById("settingsPanel"),
  ghRepo: document.getElementById("ghRepo"),
  ghBranch: document.getElementById("ghBranch"),
  ghToken: document.getElementById("ghToken"),
  extraAccountsIn: document.getElementById("extraAccountsIn"),
  skipSocialsChk: document.getElementById("skipSocialsChk"),
  btnSaveSettings: document.getElementById("btnSaveSettings"),
  btnRefreshData: document.getElementById("btnRefreshData"),
  settingsMsg: document.getElementById("settingsMsg"),
  scanBanner: document.getElementById("scanBanner"),

  kpiAccounts: document.getElementById("kpiAccounts"),
  kpiAccountsSub: document.getElementById("kpiAccountsSub"),
  kpiTodayLabel: document.getElementById("kpiTodayLabel"),
  kpiTodayCount: document.getElementById("kpiTodayCount"),
  kpiYestCount: document.getElementById("kpiYestCount"),
  kpiTotalItems: document.getElementById("kpiTotalItems"),
  kpiTypeBreakdown: document.getElementById("kpiTypeBreakdown"),
  kpiLastScan: document.getElementById("kpiLastScan"),
  kpiCountdown: document.getElementById("kpiCountdown"),

  socialStrip: document.getElementById("socialStrip"),
  channelCards: document.getElementById("channelCards"),
  dailyChart: document.getElementById("dailyChart"),
  btnToggleMatrix: document.getElementById("btnToggleMatrix"),
  dailyMatrixWrap: document.getElementById("dailyMatrixWrap"),

  activeAccountTitle: document.getElementById("activeAccountTitle"),
  markedStats: document.getElementById("markedStats"),
  markDbStatus: document.getElementById("markDbStatus"),
  filteredCount: document.getElementById("filteredCount"),
  btnExportCsv: document.getElementById("btnExportCsv"),
  searchInput: document.getElementById("searchInput"),
  dateFilter: document.getElementById("dateFilter"),
  typeFilter: document.getElementById("typeFilter"),
  categoryFilter: document.getElementById("categoryFilter"),
  markFilter: document.getElementById("markFilter"),
  btnResetFilters: document.getElementById("btnResetFilters"),
  itemsTbody: document.getElementById("itemsTbody"),
  toast: document.getElementById("toast"),
};

let dashData = null;
let selectedAccount = "all";
let lastFilteredRows = [];
let scanPollTimer = null;
let itemMarks = {};
let remoteMarksSha = "";
let dbSyncTimer = null;
let dbSyncInFlight = false;
let dbDirty = false;

function esc(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(msg) {
  els.toast.textContent = msg;
  els.toast.classList.remove("hidden");
  setTimeout(() => els.toast.classList.add("hidden"), 1800);
}

function copyText(txt, label = "Copied!") {
  navigator.clipboard.writeText(txt).then(() => showToast(label)).catch(() => {});
}

function encodeUtf8Base64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function decodeUtf8Base64(b64) {
  const bin = atob(String(b64 || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function guessRepo() {
  const host = location.hostname;
  const parts = location.pathname.split("/").filter(Boolean);
  if (host.endsWith(".github.io") && parts.length >= 1) {
    return `${host.replace(".github.io", "")}/${parts[0]}`;
  }
  return DEFAULT_REPO;
}

function loadSettings() {
  els.ghRepo.value = localStorage.getItem("sss_repo") || guessRepo();
  els.ghBranch.value = localStorage.getItem("sss_branch") || "main";
  els.ghToken.value = localStorage.getItem("sss_token") || localStorage.getItem("ytrt_token") || "";
}

function saveSettings() {
  const repo = els.ghRepo.value.trim() || DEFAULT_REPO;
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  localStorage.setItem("sss_repo", repo);
  localStorage.setItem("sss_branch", branch);
  localStorage.setItem("sss_token", token);
  els.settingsMsg.textContent = "✓ Saved!";
  setTimeout(() => (els.settingsMsg.textContent = ""), 2000);
  if (token) {
    fetchMarksFromDatabase().then(() => renderTable());
  }
}

function getGhHeaders() {
  const token = els.ghToken.value.trim();
  const h = { Accept: "application/vnd.github+json" };
  if (token) h.Authorization = `Bearer ${token}`;
  return h;
}

function setDbStatus(mode, text) {
  if (!els.markDbStatus) return;
  if (!text) {
    els.markDbStatus.innerHTML = "";
    return;
  }
  if (mode === "warn") {
    els.markDbStatus.innerHTML = `<button type="button" class="db-sync-pill warn" id="btnFixPat">${esc(text)}</button>`;
    document.getElementById("btnFixPat")?.addEventListener("click", () => {
      els.settingsPanel.classList.remove("hidden");
      els.ghToken.focus();
    });
  } else {
    els.markDbStatus.innerHTML = `<span class="db-sync-pill ${esc(mode)}">${esc(text)}</span>`;
  }
}

function loadLocalMarks() {
  try {
    const raw = JSON.parse(localStorage.getItem("sss_speed_marks") || "{}");
    const out = {};
    for (const [k, v] of Object.entries(raw || {})) {
      if (k && v) out[String(k)] = "yellow";
    }
    itemMarks = out;
  } catch {
    itemMarks = {};
  }
}

function saveLocalMarks() {
  localStorage.setItem("sss_speed_marks", JSON.stringify(itemMarks));
}

async function fetchMarksFromDatabase() {
  const repo = els.ghRepo.value.trim() || DEFAULT_REPO;
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  let remoteObj = null;

  if (token) {
    try {
      const apiRes = await fetch(
        `https://api.github.com/repos/${repo}/contents/${MARKS_DB_PATH}?ref=${encodeURIComponent(branch)}&_=${Date.now()}`,
        { headers: getGhHeaders(), cache: "no-store" }
      );
      if (apiRes.ok) {
        const meta = await apiRes.json();
        remoteMarksSha = meta.sha || "";
        remoteObj = JSON.parse(decodeUtf8Base64(meta.content || ""));
      }
    } catch {}
  }

  if (!remoteObj) {
    try {
      const res = await fetch(`data/speed_marks.json?_=${Date.now()}`, { cache: "no-store" });
      if (res.ok) remoteObj = await res.json();
    } catch {}
  }

  if (remoteObj && !dbDirty && !dbSyncInFlight) {
    const m = remoteObj.marks || {};
    itemMarks = {};
    for (const [k, v] of Object.entries(m)) {
      if (k && v) itemMarks[String(k)] = "yellow";
    }
    saveLocalMarks();
    if (token) {
      setDbStatus("ok", "💾 DB Synced");
    } else {
      setDbStatus("warn", "⚠️ Local Only — PAT डालें");
    }
  } else if (!token) {
    setDbStatus("warn", "⚠️ Local Only — PAT डालें");
  }
}

async function syncMarksToDatabase(retry = true) {
  const repo = els.ghRepo.value.trim() || DEFAULT_REPO;
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  if (!token) {
    setDbStatus("warn", "⚠️ Local Only — PAT डालें");
    return;
  }
  if (dbSyncInFlight) {
    dbDirty = true;
    return;
  }

  dbSyncInFlight = true;
  dbDirty = false;
  setDbStatus("saving", "⏳ Saving...");
  try {
    if (!remoteMarksSha) {
      const getRes = await fetch(
        `https://api.github.com/repos/${repo}/contents/${MARKS_DB_PATH}?ref=${encodeURIComponent(branch)}&_=${Date.now()}`,
        { headers: getGhHeaders(), cache: "no-store" }
      );
      if (getRes.ok) {
        const meta = await getRes.json();
        remoteMarksSha = meta.sha || "";
      }
    }
    const payload = {
      version: 1,
      updated_at: new Date().toISOString(),
      marks: itemMarks,
    };
    const putRes = await fetch(`https://api.github.com/repos/${repo}/contents/${MARKS_DB_PATH}`, {
      method: "PUT",
      headers: { ...getGhHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({
        message: "chore: save speed tracker marks [skip ci]",
        content: encodeUtf8Base64(JSON.stringify(payload, null, 2) + "\n"),
        branch,
        ...(remoteMarksSha ? { sha: remoteMarksSha } : {}),
      }),
    });
    if (putRes.status === 409 && retry) {
      remoteMarksSha = "";
      dbSyncInFlight = false;
      return await syncMarksToDatabase(false);
    }
    if (!putRes.ok) throw new Error(`HTTP ${putRes.status}`);
    const out = await putRes.json();
    remoteMarksSha = out?.content?.sha || remoteMarksSha;
    setDbStatus("ok", "💾 DB Saved");
  } catch {
    setDbStatus("warn", "⚠️ Save Retry");
  } finally {
    dbSyncInFlight = false;
    if (dbDirty) scheduleMarksSync(300);
  }
}

function scheduleMarksSync(delayMs = 350) {
  dbDirty = true;
  if (dbSyncTimer) clearTimeout(dbSyncTimer);
  dbSyncTimer = setTimeout(() => {
    dbSyncTimer = null;
    syncMarksToDatabase();
  }, delayMs);
}

function toggleMark(key) {
  if (!key) return;
  if (itemMarks[key]) {
    delete itemMarks[key];
    showToast("↺ Mark removed");
  } else {
    itemMarks[key] = "yellow";
    showToast("🟡 Marked Done");
  }
  saveLocalMarks();
  renderTable();
  scheduleMarksSync(300);
}

function getYesterdayDate(todayStr) {
  const parts = String(todayStr || "").split("-").map(Number);
  if (parts.length !== 3) return "";
  const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] - 1));
  return dt.toISOString().slice(0, 10);
}

function formatTimeAgo(isoStr) {
  if (!isoStr) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(isoStr).getTime()) / 1000));
  if (Number.isNaN(diffSec)) return "";
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) {
    const h = Math.floor(diffSec / 3600);
    const m = Math.floor((diffSec % 3600) / 60);
    return `${h}h ${m}m ago`;
  }
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function platformIcon(platform) {
  switch ((platform || "").toLowerCase()) {
    case "youtube": return "▶️";
    case "instagram": return "📸";
    case "tiktok": return "🎵";
    case "x": return "𝕏";
    case "twitch": return "🟣";
    default: return "🌐";
  }
}

async function fetchDashboard() {
  try {
    const [res] = await Promise.all([
      fetch(`data/speed_dashboard.json?_=${Date.now()}`, { cache: "no-store" }),
      fetchMarksFromDatabase(),
    ]);
    if (!res.ok) {
      els.itemsTbody.innerHTML = `<tr><td colspan="6" class="hint" style="padding:18px;text-align:center;">अभी कोई ट्रैकर डेटा नहीं है — ऊपर "🔄 Scan Now" दबाएँ।</td></tr>`;
      return;
    }
    dashData = await res.json();
    renderAll();
  } catch (err) {
    console.error(err);
  }
}

function renderAll() {
  if (!dashData) return;
  const accounts = dashData.accounts || [];
  const ytAccounts = accounts.filter((a) => a.platform === "youtube");
  const socialAccounts = accounts.filter((a) => a.platform !== "youtube");
  const today = dashData.today_date || "";
  const usaToday = dashData.usa_today_date || "";
  const yesterday = getYesterdayDate(today);

  // Live banner
  const liveNow = dashData.live_now || [];
  if (liveNow.length) {
    els.liveBanner.classList.remove("hidden");
    els.liveBanner.innerHTML = liveNow
      .map(
        (l) => `
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <span><span class="live-dot"></span><strong>${esc(l.handle)} is LIVE NOW on ${esc(l.platform.toUpperCase())}!</strong></span>
          <span class="hint">${esc(l.title || "")}</span>
        </div>
        <div class="row-actions">
          <a class="btn btn-secondary btn-sm" href="${esc(l.url)}" target="_blank" rel="noopener">Watch Live ↗</a>
          <a class="btn btn-accent btn-sm" href="index.html?url=${encodeURIComponent(l.url)}">⚡ Edit in Studio</a>
        </div>`
      )
      .join("");
  } else {
    els.liveBanner.classList.add("hidden");
  }

  let todayTotal = 0;
  let yestTotal = 0;
  let totalItems = 0;
  let shortsCnt = 0;
  let streamsCnt = 0;
  let videosCnt = 0;
  const catSet = new Set();
  const dateSet = new Set();

  for (const acc of accounts) {
    for (const it of acc.items || []) {
      totalItems++;
      if (it.upload_date === today) todayTotal++;
      if (it.upload_date === yesterday) yestTotal++;
      if (it.content_type === "short") shortsCnt++;
      else if (it.content_type === "stream") streamsCnt++;
      else if (it.content_type === "video") videosCnt++;
      if (it.category) catSet.add(it.category);
      if (it.upload_date) dateSet.add(it.upload_date);
    }
  }

  els.kpiAccounts.textContent = accounts.length;
  els.kpiAccountsSub.textContent = `${ytAccounts.length} YouTube · ${socialAccounts.length} Socials`;
  els.kpiTodayLabel.textContent = today || "Today";
  els.kpiTodayCount.textContent = todayTotal;
  els.kpiYestCount.textContent = yestTotal;
  els.kpiTotalItems.textContent = totalItems;
  els.kpiTypeBreakdown.textContent = `${shortsCnt} Shorts · ${videosCnt} Videos · ${streamsCnt} Streams`;
  els.kpiLastScan.textContent = dashData.scanned_at_ist || "-";

  // Filters
  const prevCat = els.categoryFilter.value;
  els.categoryFilter.innerHTML =
    `<option value="all">All Categories (${catSet.size})</option>` +
    [...catSet].sort().map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  if ([...catSet].includes(prevCat)) els.categoryFilter.value = prevCat;

  const prevDate = els.dateFilter.value;
  const extraDates = [...dateSet].sort().reverse().slice(0, 30);
  els.dateFilter.innerHTML = `
    <option value="all">All Dates</option>
    <option value="24h">Last 24 Hours</option>
    <option value="today">Today 🇮🇳 (${esc(today)})</option>
    <option value="usa_today">Today 🇺🇸 (${esc(usaToday || today)})</option>
    <option value="yesterday">Yesterday (${esc(yesterday)})</option>
    ${extraDates.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("")}
  `;
  if (["all", "24h", "today", "usa_today", "yesterday", ...extraDates].includes(prevDate)) {
    els.dateFilter.value = prevDate;
  }

  renderSocialStrip(socialAccounts);
  renderChannelCards(ytAccounts, socialAccounts);
  renderChartAndMatrix();
  renderTable();
  updateCountdown();
}

function renderSocialStrip(socialAccounts) {
  els.socialStrip.innerHTML = socialAccounts
    .map((acc) => {
      const badgeCls = acc.is_live ? "live" : acc.sync_status === "ok" ? "ok" : "";
      const badgeTxt = acc.is_live ? "LIVE" : acc.sync_status === "ok" ? "Synced" : "Official Link";
      return `
        <div class="social-card ${acc.is_live ? "is-live" : ""}">
          <div class="social-top">
            <span class="social-title">${platformIcon(acc.platform)} ${esc(acc.label)} <span class="hint">${esc(acc.handle)}</span></span>
            <span class="social-status ${badgeCls}">${esc(badgeTxt)}</span>
          </div>
          <div class="social-note">${esc(acc.status_note || acc.role)}</div>
          <div class="social-actions">
            <a class="mini-btn" href="${esc(acc.profile_url)}" target="_blank" rel="noopener">Open ${esc(acc.label)} ↗</a>
            <button type="button" class="mini-btn btn-copy-profile" data-copy="${esc(acc.profile_url)}">📋 Copy Link</button>
          </div>
        </div>
      `;
    })
    .join("");

  els.socialStrip.querySelectorAll(".btn-copy-profile").forEach((btn) => {
    btn.addEventListener("click", () => copyText(btn.dataset.copy, "✓ Profile URL Copied!"));
  });
}

function renderChannelCards(ytAccounts, socialAccounts) {
  const allWithItems = [...ytAccounts, ...socialAccounts.filter((s) => (s.items || []).length > 0)];
  const totalToday = allWithItems.reduce((s, a) => s + (a.today_uploads_count || 0), 0);
  const totalAll = allWithItems.reduce((s, a) => s + (a.items?.length || 0), 0);

  const cards = [
    `<div class="ch-card ${selectedAccount === "all" ? "active" : ""}" data-acct="all">
      <div class="ch-top">
        <span class="ch-handle">🌐 All Channels (${allWithItems.length})</span>
        <span class="ch-today ${totalToday > 0 ? "has" : ""}">${totalToday} Today</span>
      </div>
      <div class="ch-role">Combined Official Feed</div>
      <div class="ch-meta">Total Tracked: ${totalAll} items</div>
      <div class="ch-latest">Click to view all uploads together</div>
    </div>`,
  ];

  for (const acc of allWithItems) {
    const latest = (acc.items || [])[0] || {};
    const ago = formatTimeAgo(latest.published_utc);
    const cnt = acc.today_uploads_count || 0;
    const pillCls = acc.is_live ? "live" : cnt > 0 ? "has" : "";
    const pillTxt = acc.is_live ? "● LIVE" : cnt > 0 ? `+${cnt} Today` : "0 Today";
    const avHtml = acc.avatar_url
      ? `<img class="ch-avatar" src="${esc(acc.avatar_url)}" alt="${esc(acc.label)}" loading="lazy" />`
      : `<span>${platformIcon(acc.platform)}</span>`;

    cards.push(`
      <div class="ch-card ${selectedAccount === acc.account_id ? "active" : ""} ${acc.is_live ? "is-live" : ""}" data-acct="${esc(acc.account_id)}">
        <div class="ch-top">
          <span class="ch-handle-wrap">${avHtml}<span class="ch-handle">${esc(acc.handle)}</span></span>
          <span class="ch-today ${pillCls}">${pillTxt}</span>
        </div>
        <div class="ch-role">${esc(acc.role)} ${acc.verified ? "✓" : ""}</div>
        <div class="ch-meta">${esc(acc.followers_text || "")} · ${acc.items?.length || 0} tracked</div>
        <div class="ch-latest" title="${esc(latest.title || "")}">
          ${latest.title ? `▶ ${esc(latest.title)}` : "No items yet"}
        </div>
        ${latest.usa_time ? `<div class="ch-meta" style="color:#67e8f9;font-weight:600;">🇺🇸 ${esc(latest.usa_time)} (${esc(latest.usa_date)}) ${ago ? `· ${esc(ago)}` : ""}</div>` : ""}
        ${latest.upload_time ? `<div class="ch-meta">🇮🇳 ${esc(latest.upload_time)} (${esc(latest.upload_date)})</div>` : ""}
      </div>
    `);
  }

  els.channelCards.innerHTML = cards.join("");
  els.channelCards.querySelectorAll(".ch-card").forEach((card) => {
    card.addEventListener("click", () => {
      selectedAccount = card.dataset.acct;
      renderChannelCards(ytAccounts, socialAccounts);
      renderTable();
    });
  });
}

function renderChartAndMatrix() {
  const rows = dashData.daily_matrix_rows || [];
  if (rows.length < 2) {
    els.dailyChart.innerHTML = `<div class="hint">No daily upload data yet.</div>`;
    return;
  }
  const header = rows[0];
  const dataRows = rows.slice(1, 15).reverse();
  const maxTotal = Math.max(1, ...dataRows.map((r) => Number(r[r.length - 1] || 0)));

  els.dailyChart.innerHTML = dataRows
    .map((r) => {
      const dateStr = r[0];
      const total = Number(r[r.length - 1] || 0);
      const hPct = Math.max(8, Math.round((total / maxTotal) * 85));
      return `
        <div class="bar-col" title="${esc(dateStr)}: ${total} uploads">
          <span class="bar-count">${total}</span>
          <div class="bar-fill" style="height:${hPct}%"></div>
          <span class="bar-date">${esc(String(dateStr).slice(5))}</span>
        </div>
      `;
    })
    .join("");

  const th = header.map((h) => `<th>${esc(h)}</th>`).join("");
  const tb = rows
    .slice(1)
    .map(
      (r) =>
        `<tr>${r.map((cell, i) => `<td>${i === 0 || i === r.length - 1 ? `<strong>${esc(cell)}</strong>` : esc(cell)}</td>`).join("")}</tr>`
    )
    .join("");
  els.dailyMatrixWrap.innerHTML = `<table class="data-table"><thead><tr>${th}</tr></thead><tbody>${tb}</tbody></table>`;
}

function renderTable() {
  if (!dashData) return;
  const accounts = dashData.accounts || [];
  const today = dashData.today_date || "";
  const usaToday = dashData.usa_today_date || "";
  const yesterday = getYesterdayDate(today);

  const q = els.searchInput.value.trim().toLowerCase();
  const dVal = els.dateFilter.value;
  const typeVal = els.typeFilter.value;
  const catVal = els.categoryFilter.value;
  const markVal = els.markFilter.value;
  const cutoff24h = Date.now() - 24 * 3600 * 1000;

  const pickedAcc = accounts.find((a) => a.account_id === selectedAccount);
  els.activeAccountTitle.textContent = pickedAcc ? pickedAcc.handle : "All Accounts";

  let flat = [];
  for (const acc of accounts) {
    if (selectedAccount !== "all" && acc.account_id !== selectedAccount) continue;
    for (const it of acc.items || []) {
      const markKey = String(it.item_id || it.url || "").trim();
      flat.push({ ...it, accountLabel: acc.label, markKey, marked: Boolean(itemMarks[markKey]) });
    }
  }
  flat.sort((a, b) => String(b.published_utc || "").localeCompare(String(a.published_utc || "")));

  const doneCnt = flat.filter((x) => x.marked).length;
  els.markedStats.textContent = `✓ ${doneCnt} Done · ${flat.length - doneCnt} Pending`;

  const filtered = flat.filter((it) => {
    if (dVal === "24h") {
      const ts = new Date(it.published_utc || 0).getTime();
      if (!ts || ts < cutoff24h) return false;
    } else if (dVal === "today" && it.upload_date !== today) {
      return false;
    } else if (dVal === "usa_today" && it.usa_date !== usaToday) {
      return false;
    } else if (dVal === "yesterday" && it.upload_date !== yesterday) {
      return false;
    } else if (!["all", "24h", "today", "usa_today", "yesterday"].includes(dVal) && it.upload_date !== dVal) {
      return false;
    }
    if (typeVal !== "all" && it.content_type !== typeVal) return false;
    if (catVal !== "all" && it.category !== catVal) return false;
    if (markVal === "unmarked" && it.marked) return false;
    if (markVal === "yellow" && !it.marked) return false;
    if (q) {
      const hay = `${it.account_handle} ${it.title} ${it.category} ${it.keywords} ${it.content_type}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  lastFilteredRows = filtered;
  els.filteredCount.textContent = `${filtered.length} items shown`;

  if (!filtered.length) {
    els.itemsTbody.innerHTML = `<tr><td colspan="6" class="hint" style="padding:18px;text-align:center;">इस फ़िल्टर के लिए कोई वीडियो नहीं मिला।</td></tr>`;
    return;
  }

  els.itemsTbody.innerHTML = filtered
    .map((it) => {
      const isToday = it.upload_date === today;
      const ago = formatTimeAgo(it.published_utc);
      const tCls = `type-${it.content_type || "video"}`;
      const thumbHtml = it.thumbnail_url
        ? `<img class="vid-thumb" src="${esc(it.thumbnail_url)}" alt="" loading="lazy" />`
        : "";
      const durSec = Number(it.duration_sec || 0);
      const plannedClips =
        it.auto_edit_clips ||
        (it.content_type !== "short" && durSec > 0
          ? durSec <= 120
            ? 1
            : durSec <= 900
            ? 2
            : 5
          : null);
      const aeStatus = it.auto_edit_status || "";
      let aeBadgeHtml = "";
      if (it.marked) {
        aeBadgeHtml = `<span class="ae-badge ae-dispatched">✓ Edited (Done)${plannedClips ? ` · ${plannedClips}c` : ""}</span>`;
      } else if (aeStatus === "dispatched") {
        aeBadgeHtml = `<span class="ae-badge ae-queued">🤖 Auto-Editing${plannedClips ? ` · ${plannedClips}c` : ""}</span>`;
      } else if (aeStatus === "queued") {
        aeBadgeHtml = `<span class="ae-badge ae-queued">⏳ Queued${plannedClips ? ` · ${plannedClips}c` : ""}</span>`;
      } else if (aeStatus === "live_waiting") {
        aeBadgeHtml = `<span class="ae-badge ae-live">⏸ Wait VOD</span>`;
      } else if (aeStatus === "skipped_short" || it.content_type === "short") {
        aeBadgeHtml = `<span class="ae-badge ae-skip">⏭ Short (skip)</span>`;
      } else if (plannedClips) {
        aeBadgeHtml = `<span class="ae-badge">⚡ ${plannedClips}c · BloodMotion</span>`;
      }
      const durHtml = it.duration_text ? `<span class="dur-chip">⏱ ${esc(it.duration_text)}</span>` : "";
      const topParam = plannedClips ? `&top_n=${plannedClips}` : "";
      const studioHref = `index.html?url=${encodeURIComponent(it.url)}&engine=bloodmotion${topParam}`;
      return `
        <tr class="${it.marked ? "row-marked-yellow" : ""}">
          <td>
            <button type="button" class="mark-toggle-btn ${it.marked ? "active" : ""}" data-mark-key="${esc(it.markKey)}">
              <span class="dot-y"></span>
              <span>${it.marked ? "✓ DONE" : "Done"}</span>
            </button>
          </td>
          <td>
            <div class="acct-stack">
              <span class="pill-ch" data-pick-acct="${esc(it.account_id)}">${platformIcon(it.platform)} ${esc(it.account_handle)}</span>
              <span class="type-badge ${esc(tCls)}">${esc(it.content_type || "video")}</span>
            </div>
          </td>
          <td>
            <div class="time-stack">
              <div class="time-usa">🇺🇸 ${esc(it.usa_time || "-")} <span class="hint">(${esc(it.usa_date || "")})</span></div>
              <div class="time-ist">🇮🇳 ${esc(it.upload_time || "-")} · ${esc(it.upload_date || "")}</div>
              <div class="time-ago">
                ${it.is_live ? `<span class="pill-live">LIVE</span> ` : ""}
                ${isToday ? `<span class="pill-today">TODAY</span> ` : ""}
                ${esc(ago)}
              </div>
            </div>
          </td>
          <td>
            <div class="vid-cell">
              ${thumbHtml}
              <div class="vid-body">
                <div class="vid-title">${esc(it.title)}</div>
                <div class="vid-meta">
                  ${it.views_text ? `👁 ${esc(it.views_text)}` : ""}
                  ${durHtml}
                  ${aeBadgeHtml}
                </div>
                <div class="vid-links">
                  <a class="mini-btn studio" href="${esc(studioHref)}">⚡ Edit in Studio</a>
                  <a class="mini-btn" href="${esc(it.url)}" target="_blank" rel="noopener">▶ Watch ↗</a>
                  <button type="button" class="mini-btn btn-copy-url" data-copy="${esc(it.url)}">📋 URL</button>
                </div>
              </div>
            </div>
          </td>
          <td><span class="pill-cat">${esc(it.category || "Clips")}</span></td>
          <td>
            <div class="kw-box">
              <span class="kw-text">${esc(it.keywords || "")}</span>
              <button type="button" class="mini-btn btn-copy-kw" data-copy="${esc(it.keywords || "")}">📋 Copy</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");

  els.itemsTbody.querySelectorAll("[data-mark-key]").forEach((btn) =>
    btn.addEventListener("click", () => toggleMark(btn.dataset.markKey))
  );
  els.itemsTbody.querySelectorAll("[data-pick-acct]").forEach((el) =>
    el.addEventListener("click", () => {
      selectedAccount = el.dataset.pickAcct;
      const accounts = dashData.accounts || [];
      renderChannelCards(
        accounts.filter((a) => a.platform === "youtube"),
        accounts.filter((a) => a.platform !== "youtube")
      );
      renderTable();
    })
  );
  els.itemsTbody.querySelectorAll(".btn-copy-url").forEach((btn) =>
    btn.addEventListener("click", () => copyText(btn.dataset.copy, "✓ Video Link Copied!"))
  );
  els.itemsTbody.querySelectorAll(".btn-copy-kw").forEach((btn) =>
    btn.addEventListener("click", () => copyText(btn.dataset.copy, "✓ Keywords Copied!"))
  );
}

function exportCsv() {
  if (!lastFilteredRows.length) return;
  const headers = ["Status", "Account", "Platform", "Type", "USA Date", "USA Time", "India Date", "India Time (IST)", "Views", "Category", "Title", "URL", "Keywords"];
  const q = (v) => `"${String(v || "").replace(/"/g, '""')}"`;
  const lines = [
    headers.map(q).join(","),
    ...lastFilteredRows.map((it) =>
      [
        it.marked ? "DONE" : "Pending",
        it.account_handle,
        it.platform,
        it.content_type,
        it.usa_date,
        it.usa_time,
        it.upload_date,
        it.upload_time,
        it.views_text,
        it.category,
        it.title,
        it.url,
        it.keywords,
      ].map(q).join(",")
    ),
  ];
  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `ishowspeed_tracker_${selectedAccount === "all" ? "all" : selectedAccount}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

async function triggerScanNow() {
  const repo = els.ghRepo.value.trim() || DEFAULT_REPO;
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  if (!token) {
    els.settingsPanel.classList.remove("hidden");
    els.settingsMsg.textContent = "Scan Now चलाने के लिए GitHub PAT भरें (या हर 3 घंटे में ऑटो-स्कैन अपने-आप चलेगा)।";
    return;
  }

  els.btnScanNow.disabled = true;
  els.scanBanner.classList.remove("hidden");
  els.scanBanner.textContent = "🚀 GitHub Actions पर iShowSpeed के सभी अकाउंट्स का लाइव स्कैन शुरू हो रहा है...";
  const dispatchedAt = Date.now();

  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${TRACKER_WORKFLOW}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: branch,
          inputs: {
            extra_accounts: els.extraAccountsIn.value.trim(),
            skip_socials: Boolean(els.skipSocialsChk.checked),
          },
        }),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    if (scanPollTimer) clearInterval(scanPollTimer);
    scanPollTimer = setInterval(async () => {
      const rRes = await fetch(
        `https://api.github.com/repos/${repo}/actions/workflows/${TRACKER_WORKFLOW}/runs?per_page=5&_=${Date.now()}`,
        { headers: getGhHeaders(), cache: "no-store" }
      );
      if (!rRes.ok) return;
      const rData = await rRes.json();
      const target = (rData.workflow_runs || []).find(
        (r) => new Date(r.created_at).getTime() >= dispatchedAt - 15000
      );
      if (!target) return;

      if (target.status !== "completed") {
        els.scanBanner.textContent = `🔄 Speed Tracker Scan #${target.run_number} (${target.status}) चल रहा है... पूरा होते ही डेटा ऑटो-रिफ्रेश होगा।`;
        return;
      }

      clearInterval(scanPollTimer);
      scanPollTimer = null;
      els.btnScanNow.disabled = false;
      els.scanBanner.textContent = `✅ Scan #${target.run_number} (${target.conclusion}) पूरा हुआ! नया डेटा लोड हो रहा है...`;
      await fetchDashboard();
      setTimeout(() => els.scanBanner.classList.add("hidden"), 4500);
    }, 4000);
  } catch (err) {
    els.btnScanNow.disabled = false;
    els.scanBanner.textContent = `❌ Scan dispatch failed: ${err.message}`;
  }
}

function updateCountdown() {
  if (!dashData?.scanned_at_utc) return;
  const lastMs = new Date(dashData.scanned_at_utc).getTime();
  if (!lastMs) return;
  const intervalHrs = Number(dashData.scan_interval_hours || 0.5);
  const labelInterval = intervalHrs < 1 ? `${Math.round(intervalHrs * 60)}m` : `${intervalHrs}h`;
  const aeMeta = document.getElementById("autoEditMeta");
  if (aeMeta && dashData.auto_edit_run) {
    const r = dashData.auto_edit_run;
    const dCount = (r.dispatched || []).length;
    const qCount = r.queued_count || 0;
    if (r.mode === "baseline_seeded") {
      aeMeta.textContent = `✅ Ready (${r.baseline_count || 0} पुराने वीडियो baseline में सुरक्षित — अब सिर्फ़ नए long-form वीडियो ऑटो-एडिट होंगे)`;
    } else {
      aeMeta.textContent = `Last scan: ${dCount} auto-edited · ${qCount} queued · engine: ${r.engine || "bloodmotion"}`;
    }
  }
  const diff = lastMs + intervalHrs * 3600 * 1000 - Date.now();
  if (diff <= 0) {
    els.kpiCountdown.textContent = `Next ${labelInterval} auto-scan due soon`;
    return;
  }
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  els.kpiCountdown.textContent = h > 0 ? `Next auto-scan in ${h}h ${m}m` : `Next auto-scan in ${m}m`;
}

// Events
els.btnToggleSettings.addEventListener("click", () => els.settingsPanel.classList.toggle("hidden"));
els.btnSaveSettings.addEventListener("click", saveSettings);
els.btnRefreshData.addEventListener("click", fetchDashboard);
els.btnScanNow.addEventListener("click", triggerScanNow);
els.btnToggleMatrix.addEventListener("click", () => els.dailyMatrixWrap.classList.toggle("hidden"));
els.btnExportCsv.addEventListener("click", exportCsv);

[els.searchInput, els.dateFilter, els.typeFilter, els.categoryFilter, els.markFilter].forEach((el) => {
  el.addEventListener(el.tagName === "INPUT" ? "input" : "change", renderTable);
});
els.btnResetFilters.addEventListener("click", () => {
  els.searchInput.value = "";
  els.dateFilter.value = "all";
  els.typeFilter.value = "all";
  els.categoryFilter.value = "all";
  els.markFilter.value = "all";
  selectedAccount = "all";
  renderAll();
});

// Init
loadSettings();
loadLocalMarks();
fetchDashboard();
setInterval(updateCountdown, 30000);
