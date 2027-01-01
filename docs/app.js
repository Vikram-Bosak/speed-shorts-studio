const WORKFLOW_FILE = "generate-shorts.yml";
const DRIVE_WORKFLOW_FILE = "upload-to-drive.yml";
const DELETE_WORKFLOW_FILE = "delete-clip.yml";
const DEFAULT_DRIVE_FOLDER_ID = "19skSuA8Bb9V5XA8K40SJdolTj-bWy0La";

const els = {
  setupPanel: document.getElementById("setupPanel"),
  extDownloadPanel: document.getElementById("extDownloadPanel"),
  drivePanel: document.getElementById("drivePanel"),
  btnOpenDriveSetup: document.getElementById("btnOpenDriveSetup"),
  btnCloseDrivePanel: document.getElementById("btnCloseDrivePanel"),
  btnConfigureDriveInline: document.getElementById("btnConfigureDriveInline"),
  driveStatusBadge: document.getElementById("driveStatusBadge"),
  driveInlineBadge: document.getElementById("driveInlineBadge"),
  driveFolderId: document.getElementById("driveFolderId"),
  driveClientId: document.getElementById("driveClientId"),
  driveClientSecret: document.getElementById("driveClientSecret"),
  driveRefreshToken: document.getElementById("driveRefreshToken"),
  btnSaveDrive: document.getElementById("btnSaveDrive"),
  btnTestDrive: document.getElementById("btnTestDrive"),
  linkDriveFolderPanel: document.getElementById("linkDriveFolderPanel"),
  linkDriveFolderInline: document.getElementById("linkDriveFolderInline"),
  linkDriveFolderHeader: document.getElementById("linkDriveFolderHeader"),
  linkDriveFolderPlayer: document.getElementById("linkDriveFolderPlayer"),
  driveMsg: document.getElementById("driveMsg"),
  autoUploadDrive: document.getElementById("autoUploadDrive"),
  btnOpenExtSetup: document.getElementById("btnOpenExtSetup"),
  btnCloseExtPanel: document.getElementById("btnCloseExtPanel"),
  btnToggleSetup: document.getElementById("btnToggleSetup"),
  connBadge: document.getElementById("connBadge"),
  ghRepo: document.getElementById("ghRepo"),
  ghBranch: document.getElementById("ghBranch"),
  ghToken: document.getElementById("ghToken"),
  btnVerifyGh: document.getElementById("btnVerifyGh"),
  ghCheckMsg: document.getElementById("ghCheckMsg"),
  btnOpenCookiesSetup: document.getElementById("btnOpenCookiesSetup"),
  ytCookiesInput: document.getElementById("ytCookiesInput"),
  ytCookiesFile: document.getElementById("ytCookiesFile"),
  btnSaveYtCookies: document.getElementById("btnSaveYtCookies"),
  btnExtSyncCookies: document.getElementById("btnExtSyncCookies"),
  btnExtOpenYtSync: document.getElementById("btnExtOpenYtSync"),
  ytCookiesMsg: document.getElementById("ytCookiesMsg"),
  cookiesStatusBadge: document.getElementById("cookiesStatusBadge"),

  youtubeUrl: document.getElementById("youtubeUrl"),
  ytFeedback: document.getElementById("ytFeedback"),
  ytThumbBox: document.getElementById("ytThumbBox"),
  ytThumbImg: document.getElementById("ytThumbImg"),
  ytIdLabel: document.getElementById("ytIdLabel"),
  ytOutputNameLabel: document.getElementById("ytOutputNameLabel"),

  topN: document.getElementById("topN"),
  topNVal: document.getElementById("topNVal"),
  stylePreset: document.getElementById("stylePreset"),
  whisperModel: document.getElementById("whisperModel"),
  minSec: document.getElementById("minSec"),
  maxSec: document.getElementById("maxSec"),
  payoffText: document.getElementById("payoffText"),
  watermarkText: document.getElementById("watermarkText"),
  renderEngine: document.getElementById("renderEngine"),

  btnGenerate: document.getElementById("btnGenerate"),
  autoSyncExtCookies: document.getElementById("autoSyncExtCookies"),
  extStatusBadge: document.getElementById("extStatusBadge"),
  extPanelStatus: document.getElementById("extPanelStatus"),
  btnRefreshRuns: document.getElementById("btnRefreshRuns"),
  activeRunBox: document.getElementById("activeRunBox"),
  runsHistory: document.getElementById("runsHistory"),

  previewTabs: document.getElementById("previewTabs"),
  btnModePreview: document.getElementById("btnModePreview"),
  btnModePlayer: document.getElementById("btnModePlayer"),
  templateView: document.getElementById("templateView"),
  playerView: document.getElementById("playerView"),
  outputVideoPlayer: document.getElementById("outputVideoPlayer"),
  playerMeta: document.getElementById("playerMeta"),
  playerActions: document.getElementById("playerActions"),

  phoneFrame: document.getElementById("phoneFrame"),
  phoneScreen: document.getElementById("phoneScreen"),
  pvStageTag: document.getElementById("pvStageTag"),
  pvSkull: document.getElementById("pvSkull"),
  pvCaption: document.getElementById("pvCaption"),
  pvWatermark: document.getElementById("pvWatermark"),
  pvSubhint: document.getElementById("pvSubhint"),
};

let activePhase = "setup";
let pollTimer = null;
let previewPollTimer = null;
let extConnected = false;
const _extPending = new Map();
const _ytTitleCache = new Map();
let _activeYoutubeId = "";
let _activeYoutubeTitle = "";
let _ytTitleTimer = null;
let _currentPlayerClip = null;

function escapeHtml(raw) {
  return String(raw || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function buildSafeFilenameStem(title, fallback = "speed_short", maxLen = 80) {
  const raw = String(title || "").trim();
  if (raw) {
    const asciiText = raw
      .normalize("NFKD")
      .replace(/[^\x00-\x7F]/g, "");
    const cleaned = asciiText.replace(/[^A-Za-z0-9]+/g, " ").trim();
    if (cleaned) {
      const parts = [];
      let totalLen = 0;
      for (const word of cleaned.split(/\s+/)) {
        const sep = parts.length ? 1 : 0;
        if (totalLen + sep + word.length > maxLen) {
          if (!parts.length) parts.push(word.slice(0, maxLen));
          break;
        }
        parts.push(word);
        totalLen += sep + word.length;
      }
      const stem = parts.join("_").replace(/^[._-]+|[._-]+$/g, "");
      if (stem.length >= 2) return stem;
    }
  }
  const fb = String(fallback || "speed_short")
    .replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/^[._-]+|[._-]+$/g, "");
  return fb.slice(0, maxLen) || "speed_short";
}

function formatPredictedOutputName(title, fallbackId) {
  const stem = buildSafeFilenameStem(title, fallbackId || "speed_short");
  const topN = parseInt(els.topN?.value || "5", 10);
  if (topN <= 1) return `${stem}.mp4`;
  return `${stem}_short_01.mp4 ... _short_${String(topN).padStart(2, "0")}.mp4`;
}

function updateYoutubeOutputPreview() {
  if (!els.ytOutputNameLabel) return;
  if (!_activeYoutubeId) {
    els.ytOutputNameLabel.classList.add("hidden");
    els.ytOutputNameLabel.textContent = "";
    return;
  }
  const previewName = formatPredictedOutputName(_activeYoutubeTitle, _activeYoutubeId);
  els.ytOutputNameLabel.textContent = `📁 Final output file: ${previewName}`;
  els.ytOutputNameLabel.classList.remove("hidden");
}

async function fetchYoutubeTitle(vid) {
  if (!vid) return null;
  if (_ytTitleCache.has(vid)) return _ytTitleCache.get(vid);
  const watchUrl = `https://www.youtube.com/watch?v=${encodeURIComponent(vid)}`;
  const endpoint = `https://noembed.com/embed?url=${encodeURIComponent(watchUrl)}`;
  try {
    const res = await fetch(endpoint);
    if (!res.ok) return null;
    const data = await res.json();
    const title = typeof data?.title === "string" ? data.title.trim() : "";
    if (!title) return null;
    _ytTitleCache.set(vid, title);
    return title;
  } catch {
    return null;
  }
}

function setExtConnected(flag, version = "") {
  extConnected = Boolean(flag);
  const cls = extConnected ? "pill-status online" : "pill-status offline";
  const txt = extConnected
    ? `Extension: Connected${version ? " v" + version : ""}`
    : "Extension: Not Detected";
  if (els.extStatusBadge) {
    els.extStatusBadge.className = cls;
    els.extStatusBadge.textContent = txt;
  }
  if (els.extPanelStatus) {
    els.extPanelStatus.className = cls;
    els.extPanelStatus.textContent = txt;
  }
}

window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || data.source !== "SSS_EXT") return;
  if (data.type === "SSS_EXT_READY") {
    setExtConnected(true, data.version || "");
    return;
  }
  if (data.type === "SSS_EXT_SYNC_RESULT" && data.reqId) {
    const resolver = _extPending.get(data.reqId);
    if (resolver) {
      _extPending.delete(data.reqId);
      resolver(data.payload || { ok: false, error: "Empty response" });
    }
  }
});

function syncCookiesViaExtension({ repo, token, openTab = false, focusTab = false, autoCloseTab = false }) {
  return new Promise((resolve) => {
    if (!extConnected) {
      resolve({ ok: false, error: "Chrome Extension इंस्टॉल/कनेक्ट नहीं है — ऊपर '🧩 Extension' से डाउनलोड करके लोड करें।" });
      return;
    }
    const reqId = `req_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    const timer = setTimeout(() => {
      if (_extPending.has(reqId)) {
        _extPending.delete(reqId);
        resolve({ ok: false, error: "Extension response timeout" });
      }
    }, openTab ? 28000 : 18000);
    _extPending.set(reqId, (payload) => {
      clearTimeout(timer);
      resolve(payload);
    });
    window.postMessage(
      {
        source: "SSS_PAGE",
        type: "SSS_EXT_SYNC_COOKIES",
        reqId,
        repo,
        token,
        openTab,
        focusTab,
        autoCloseTab,
      },
      "*"
    );
  });
}

async function handleManualExtSync(openTab, focusTab = false) {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  if (!repo || !token) {
    els.setupPanel.classList.remove("hidden");
    els.ytCookiesMsg.textContent = "पहले ऊपर GitHub Repo और PAT भरकर Save करें।";
    return;
  }
  if (!extConnected) {
    els.extDownloadPanel?.classList.remove("hidden");
    els.ytCookiesMsg.textContent = "पहले '🧩 Extension' डाउनलोड करके Chrome में लोड करें।";
    return;
  }
  els.ytCookiesMsg.textContent = openTab
    ? "🌐 नया YouTube टैब खोलकर ताज़ा cookies सेव हो रही हैं..."
    : "🍪 ब्राउज़र से YouTube cookies ऑटो-सिंक हो रही हैं...";
  const res = await syncCookiesViaExtension({
    repo,
    token,
    openTab,
    focusTab: Boolean(openTab && focusTab),
    autoCloseTab: Boolean(openTab && !focusTab),
  });
  if (!res?.ok) {
    els.ytCookiesMsg.textContent = `❌ ${res?.error || "Sync failed"}`;
    return;
  }
  els.ytCookiesMsg.textContent = `✅ ${res.count} cookies ऑटो-सिंक हो गईं! (${res.hasAuth ? "Logged-in" : "Guest"})`;
  await refreshCookiesSecretStatus();
}

function isSocialOrDirectUrl(raw) {
  const s = (raw || "").trim();
  if (!/^https?:\/\//i.test(s)) return false;
  const low = s.toLowerCase();
  return (
    low.includes("tiktok.com") ||
    low.includes("instagram.com") ||
    low.includes("drive.google.com") ||
    low.includes("docs.google.com") ||
    /\.(mp4|mov|mkv|webm|m4v)(\?|$)/i.test(low)
  );
}

function detectPlatformLabel(raw) {
  const low = (raw || "").toLowerCase();
  if (low.includes("tiktok.com")) return "TikTok Video";
  if (low.includes("instagram.com")) return "Instagram Reel/Video";
  if (low.includes("drive.google.com") || low.includes("docs.google.com")) return "Google Drive Video";
  return "Direct MP4 Video";
}

function extractYoutubeId(raw) {
  const s = (raw || "").trim();
  if (!s) return null;
  const patterns = [
    /[?&]v=([a-zA-Z0-9_-]{11})/,
    /youtu\.be\/([a-zA-Z0-9_-]{11})/,
    /youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})/,
    /youtube\.com\/live\/([a-zA-Z0-9_-]{11})/,
  ];
  for (const p of patterns) {
    const m = s.match(p);
    if (m) return m[1];
  }
  return null;
}

function guessRepoFromPagesUrl() {
  const host = window.location.hostname;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  if (host.endsWith(".github.io") && pathParts.length >= 1) {
    const owner = host.replace(".github.io", "");
    return `${owner}/${pathParts[0]}`;
  }
  return "Vikram-Bosak/speed-shorts-studio";
}

function loadSettings() {
  const savedRepo = localStorage.getItem("sss_repo") || guessRepoFromPagesUrl();
  const savedBranch = localStorage.getItem("sss_branch") || "main";
  const savedToken = localStorage.getItem("sss_token") || "";
  const savedDriveFolder = localStorage.getItem("sss_drive_folder") || DEFAULT_DRIVE_FOLDER_ID;
  const savedAutoDrive = localStorage.getItem("sss_auto_drive");
  els.ghRepo.value = savedRepo;
  els.ghBranch.value = savedBranch;
  els.ghToken.value = savedToken;
  if (els.driveFolderId) els.driveFolderId.value = savedDriveFolder;
  if (els.autoUploadDrive && savedAutoDrive !== null) {
    els.autoUploadDrive.checked = savedAutoDrive === "true";
  }
  if (savedRepo && savedToken) {
    els.setupPanel.classList.add("hidden");
  }
}

function saveSettings() {
  localStorage.setItem("sss_repo", els.ghRepo.value.trim());
  localStorage.setItem("sss_branch", els.ghBranch.value.trim() || "main");
  localStorage.setItem("sss_token", els.ghToken.value.trim());
  if (els.driveFolderId) {
    localStorage.setItem("sss_drive_folder", els.driveFolderId.value.trim());
  }
  if (els.autoUploadDrive) {
    localStorage.setItem("sss_auto_drive", String(Boolean(els.autoUploadDrive.checked)));
  }
}

function getGhHeaders() {
  const token = els.ghToken.value.trim();
  const headers = { Accept: "application/vnd.github+json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

const STYLE_PREVIEW_META = {
  auto_mix_5: {
    label: "Auto Mix 5 (अलग-अलग स्टाइल)",
    flashTag: "5 Unique Ref Styles + Flashes",
    flashHtml: `<span style="color:#ff3bd4;">MIXED</span> <span style="color:#2bff1a;">*5 STYLES*</span>`,
    flashSub: "Each Clip Gets a Distinct Ref Style + Peak SFX",
    payoffTag: "Per-Clip Slow-Mo + Peak Drop",
    payoffColor: "#2bff1a",
    defaultPayoff: "*W SPEED*",
    payoffSub: "8 Peak-Synced SFX (whoosh · boom · riser · subdrop)",
    skull: true,
  },
  style_skull_aura: {
    label: "Skull Aura (vZA0_Z4gzWA)",
    flashTag: "Red Hype + B&W Flash",
    flashHtml: `<span style="color:#ffe600;">WAIT</span> <span style="color:#ff1e1e;">*NO WAY!*</span>`,
    flashSub: "Heavy Shake + Red Glow + Peak SFX",
    payoffTag: "0.20x Slow-Mo + Skull + White Flash",
    payoffColor: "#ff1e1e",
    defaultPayoff: "",
    payoffSub: "Skull + Smooth Zoom-In + Heavy Shake + Subdrop",
    skull: true,
  },
  style_pink_neon: {
    label: "Pink Neon (5coWlxtlWMQ)",
    flashTag: "Pink / Yellow Neon Pop",
    flashHtml: `<span style="color:#ff2a85;">BRO</span> <span style="color:#ffe600;">*SPED UP*</span>`,
    flashSub: "High Saturation + Punch Zooms + Whoosh",
    payoffTag: "0.33x Slow-Mo + Pink Glow",
    payoffColor: "#ff2a85",
    defaultPayoff: "*INSANE RUN*",
    payoffSub: "Vibrant Glow + No Skull + Smooth Fade",
    skull: false,
  },
  style_story_bw: {
    label: "Story B&W (HZSh5WnLx6Y)",
    flashTag: "Dramatic B&W Story Beats",
    flashHtml: `<span style="color:#ffd900;">SO WE</span> <span style="color:#ffffff;">*HURRIED*</span>`,
    flashSub: "Story Pacing + Golden/White Captions",
    payoffTag: "0.35x Slow-Mo + Green Payoff",
    payoffColor: "#2bff1a",
    defaultPayoff: "*WE DID IT!*",
    payoffSub: "No Skull + B&W Contrast + Crisp Audio",
    skull: false,
  },
  style_warm_wholesome: {
    label: "Warm Wholesome (eb2muH7yxqg)",
    flashTag: "Warm Golden Fan Moment",
    flashHtml: `<span style="color:#ffe600;">THAT'S</span> <span style="color:#2bff1a;">*WHOLESOME*</span>`,
    flashSub: "Soft Bloom + Golden/Green Captions",
    payoffTag: "0.40x Wholesome Payoff",
    payoffColor: "#2bff1a",
    defaultPayoff: "*W SPEED*",
    payoffSub: "Green Glow + Soft Slow-Mo + Subdrop",
    skull: false,
  },
  style_electro_flash: {
    label: "Electro Flash (NYjLwZT-ylM)",
    flashTag: "Pink / Cyan / Green Flash",
    flashHtml: `<span style="color:#00f5ff;">LET'S</span> <span style="color:#ff3bd4;">*GOOO!*</span>`,
    flashSub: "Club Energy + Snappy Zooms + Shutter SFX",
    payoffTag: "0.30x Electric Payoff",
    payoffColor: "#2bff1a",
    defaultPayoff: "*PURE CHAOS*",
    payoffSub: "Electric Glow + B&W Beat + Boom Drop",
    skull: false,
  },
  clean_viral: {
    label: "Clean Viral",
    flashTag: "Fast Reaction + Punch Zooms",
    flashHtml: `<span style="color:#ffffff;">HOLD</span> <span style="color:#2bff1a;">*ON!*</span>`,
    flashSub: "No Color Flash · Pure Clean Pacing",
    payoffTag: "0.50x Subtle Payoff",
    payoffColor: "#2bff1a",
    defaultPayoff: "*W CLIP*",
    payoffSub: "Clean Grade + Soft Slow-Mo + Fade Out",
    skull: false,
  },
  vertical_9_16: {
    label: "Classic 9:16",
    flashTag: "Pink / Red / B&W Flash",
    flashHtml: `<span style="color:#ffe600;">WAIT</span> <span style="color:#ff1e1e;">*NO WAY!*</span>`,
    flashSub: "Tall 9:16 + Beat-Synced Flashes",
    payoffTag: "0.20x Slow-Mo + Skull",
    payoffColor: "#ff1e1e",
    defaultPayoff: "",
    payoffSub: "Skull + Shake + Boom Drop + Fade Out",
    skull: true,
  },
};

function updatePreview() {
  const preset = els.stylePreset?.value || "auto_mix_5";
  const meta = STYLE_PREVIEW_META[preset] || STYLE_PREVIEW_META.auto_mix_5;
  const isTall = preset === "vertical_9_16";
  if (els.phoneFrame) {
    els.phoneFrame.classList.toggle("ratio-9-16", isTall);
  }
  const wm = (els.watermarkText?.value || "").trim().toUpperCase();
  if (els.pvWatermark) {
    els.pvWatermark.textContent = wm || "@YOURCHANNEL";
    els.pvWatermark.classList.toggle("hidden", !wm);
  }

  els.phoneScreen.classList.remove("phase-flash", "phase-payoff");
  els.pvSkull.classList.add("hidden");
  const ratioLabel = isTall ? "9:16 · 1080×1920" : "3:4 · 1080×1440";

  if (activePhase === "setup") {
    els.pvStageTag.textContent = `${ratioLabel} · ${meta.label}`;
    els.pvCaption.innerHTML = `<span style="color:#fff;">THAT'S A</span> <span style="color:#2bff1a;">*GOOD*</span>`;
    els.pvCaption.style.color = "#fff";
    els.pvSubhint.textContent = "60fps · Peak-Aligned 8 SFX · 2-Face Track";
  } else if (activePhase === "flash") {
    els.phoneScreen.classList.add("phase-flash");
    els.pvStageTag.textContent = meta.flashTag;
    els.pvCaption.innerHTML = meta.flashHtml;
    els.pvCaption.style.color = meta.payoffColor;
    els.pvSubhint.textContent = meta.flashSub;
  } else {
    els.phoneScreen.classList.add("phase-payoff");
    if (meta.skull) els.pvSkull.classList.remove("hidden");
    els.pvStageTag.textContent = meta.payoffTag;
    els.pvCaption.textContent = (els.payoffText.value || meta.defaultPayoff).toUpperCase();
    els.pvCaption.style.color = meta.payoffColor;
    els.pvSubhint.textContent = meta.payoffSub;
  }
}

async function verifyGithubConnection(silent = false) {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  if (!repo || !token) {
    els.connBadge.className = "pill-status offline";
    els.connBadge.textContent = "Not Connected";
    if (!silent) els.ghCheckMsg.textContent = "Repository और PAT दोनों भरें।";
    return false;
  }

  try {
    const res = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}`, {
      headers: getGhHeaders(),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    els.connBadge.className = "pill-status online";
    els.connBadge.textContent = `Connected: ${repo}`;
    if (!silent) {
      els.ghCheckMsg.textContent = "✓ Workflow मिला और GitHub कनेक्ट हो गया!";
      els.setupPanel.classList.add("hidden");
    }
    await Promise.all([fetchRecentRuns(), refreshCookiesSecretStatus(), refreshDriveSecretStatus()]);
    return true;
  } catch (err) {
    els.connBadge.className = "pill-status offline";
    els.connBadge.textContent = "Connection Error";
    if (!silent) els.ghCheckMsg.textContent = `✗ Error: ${err.message} (Repo/PAT जांचें)`;
    return false;
  }
}

async function refreshCookiesSecretStatus() {
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  if (!repo || !token || !els.cookiesStatusBadge) return;
  try {
    const res = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/YOUTUBE_COOKIES?_=${Date.now()}`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (res.status === 404) {
      els.cookiesStatusBadge.className = "pill-status offline";
      els.cookiesStatusBadge.textContent = "Not Set Yet";
      return;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const dt = data.updated_at ? new Date(data.updated_at).toLocaleString() : "Set";
    els.cookiesStatusBadge.className = "pill-status online";
    els.cookiesStatusBadge.textContent = `Updated: ${dt}`;
  } catch {
    els.cookiesStatusBadge.className = "pill-status offline";
    els.cookiesStatusBadge.textContent = "Secret Check Needed";
  }
}

async function saveYoutubeCookiesSecret() {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  const raw = (els.ytCookiesInput?.value || "").trim();

  if (!repo || !token) {
    els.ytCookiesMsg.textContent = "पहले ऊपर GitHub Repo और PAT भरकर Save करें।";
    return;
  }
  if (!raw || raw.length < 40) {
    els.ytCookiesMsg.textContent = "सही Netscape cookies.txt पेस्ट करें या फाइल चुनें।";
    return;
  }
  if (typeof window.ghSealSecret !== "function") {
    els.ytCookiesMsg.textContent = "❌ Encryption library लोड नहीं हुई — पेज रिफ्रेश करें।";
    return;
  }

  els.btnSaveYtCookies.disabled = true;
  els.ytCookiesMsg.textContent = "🔐 Encrypting & saving YOUTUBE_COOKIES...";
  try {
    const pkRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/public-key`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (!pkRes.ok) throw new Error(`Public key HTTP ${pkRes.status}`);
    const pkData = await pkRes.json();

    const encryptedValue = window.ghSealSecret(pkData.key, raw);
    const putRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/YOUTUBE_COOKIES`, {
      method: "PUT",
      headers: { ...getGhHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({
        encrypted_value: encryptedValue,
        key_id: pkData.key_id,
      }),
    });
    if (!putRes.ok) {
      const txt = await putRes.text();
      throw new Error(`Save HTTP ${putRes.status}: ${txt.slice(0, 120)}`);
    }

    els.ytCookiesInput.value = "";
    els.ytCookiesMsg.textContent = "✅ YOUTUBE_COOKIES सेव हो गया! अब नीचे YouTube लिंक डालकर Generate दबाएँ।";
    await refreshCookiesSecretStatus();
  } catch (err) {
    els.ytCookiesMsg.textContent = `❌ Failed: ${err.message}`;
  } finally {
    els.btnSaveYtCookies.disabled = false;
  }
}

function openCookiesEditor() {
  els.setupPanel.classList.remove("hidden");
  els.setupPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  setTimeout(() => els.ytCookiesInput?.focus(), 250);
}

function openDrivePanel() {
  els.drivePanel?.classList.remove("hidden");
  els.drivePanel?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function extractDriveFolderId(raw) {
  const s = (raw || "").trim();
  if (!s) return "";
  const m1 = s.match(/\/folders\/([a-zA-Z0-9_-]{10,})/);
  if (m1) return m1[1];
  const m2 = s.match(/[?&]id=([a-zA-Z0-9_-]{10,})/);
  if (m2) return m2[1];
  return /^[a-zA-Z0-9_-]{10,}$/.test(s) ? s : "";
}

function getActiveDriveFolderUrl(overrideUrl = "") {
  if (overrideUrl) return overrideUrl;
  const fid = extractDriveFolderId(els.driveFolderId?.value || "") || DEFAULT_DRIVE_FOLDER_ID;
  return fid ? `https://drive.google.com/drive/folders/${fid}` : "";
}

function updateDriveFolderLinks() {
  const href = getActiveDriveFolderUrl();
  [
    els.linkDriveFolderPanel,
    els.linkDriveFolderInline,
    els.linkDriveFolderHeader,
    els.linkDriveFolderPlayer,
  ].forEach((el) => {
    if (!el) return;
    if (href) {
      el.href = href;
      el.classList.remove("hidden");
    } else {
      el.href = "#";
      el.classList.add("hidden");
    }
  });
}

function setDriveBadges(online, labelText) {
  const cls = online ? "pill-status online" : "pill-status offline";
  if (els.driveStatusBadge) {
    els.driveStatusBadge.className = cls;
    els.driveStatusBadge.textContent = labelText;
  }
  if (els.driveInlineBadge) {
    els.driveInlineBadge.className = cls;
    els.driveInlineBadge.textContent = labelText;
  }
  updateDriveFolderLinks();
}

async function encryptAndSaveSecret(repo, secretName, plainValue, pkCache = null) {
  let pkData = pkCache;
  if (!pkData) {
    const pkRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/public-key`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (!pkRes.ok) throw new Error(`Public key HTTP ${pkRes.status}`);
    pkData = await pkRes.json();
  }
  const encryptedValue = window.ghSealSecret(pkData.key, plainValue);
  const putRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/${secretName}`, {
    method: "PUT",
    headers: { ...getGhHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify({ encrypted_value: encryptedValue, key_id: pkData.key_id }),
  });
  if (!putRes.ok) {
    const txt = await putRes.text().catch(() => "");
    throw new Error(`${secretName} HTTP ${putRes.status}: ${txt.slice(0, 100)}`);
  }
  return pkData;
}

async function refreshDriveSecretStatus() {
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  if (!repo || !token) return;
  try {
    const res = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/GDRIVE_REFRESH_TOKEN?_=${Date.now()}`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (res.status === 404) {
      setDriveBadges(false, "Drive: Not Configured");
      return;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    setDriveBadges(true, "Drive: Connected");
  } catch {
    setDriveBadges(false, "Drive: Check Needed");
  }
}

async function saveDriveSecrets() {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  const folder = (els.driveFolderId?.value || "").trim();
  const clientId = (els.driveClientId?.value || "").trim();
  const clientSecret = (els.driveClientSecret?.value || "").trim();
  const refreshToken = (els.driveRefreshToken?.value || "").trim();

  if (!repo || !token) {
    els.setupPanel.classList.remove("hidden");
    els.driveMsg.textContent = "पहले ऊपर GitHub Repo और PAT भरकर Save करें।";
    return;
  }
  if (!folder && (!clientId || !clientSecret || !refreshToken)) {
    els.driveMsg.textContent = "कम से कम Folder Link या तीनों OAuth values भरें।";
    return;
  }
  if (typeof window.ghSealSecret !== "function") {
    els.driveMsg.textContent = "❌ Encryption library लोड नहीं हुई — पेज रिफ्रेश करें।";
    return;
  }

  els.btnSaveDrive.disabled = true;
  els.driveMsg.textContent = "🔐 Encrypting & saving Google Drive secrets...";
  try {
    let pkData = null;
    if (folder) pkData = await encryptAndSaveSecret(repo, "GDRIVE_FOLDER_ID", folder, pkData);
    if (clientId) pkData = await encryptAndSaveSecret(repo, "GDRIVE_CLIENT_ID", clientId, pkData);
    if (clientSecret) pkData = await encryptAndSaveSecret(repo, "GDRIVE_CLIENT_SECRET", clientSecret, pkData);
    if (refreshToken) pkData = await encryptAndSaveSecret(repo, "GDRIVE_REFRESH_TOKEN", refreshToken, pkData);

    if (els.driveClientId) els.driveClientId.value = "";
    if (els.driveClientSecret) els.driveClientSecret.value = "";
    if (els.driveRefreshToken) els.driveRefreshToken.value = "";
    els.driveMsg.textContent = "✅ Google Drive सेव हो गया! अब 'Test Drive Connection' दबाकर जांचें।";
    await refreshDriveSecretStatus();
  } catch (err) {
    els.driveMsg.textContent = `❌ Failed: ${err.message}`;
  } finally {
    els.btnSaveDrive.disabled = false;
  }
}

function extractDriveFileId(raw) {
  const s = (raw || "").trim();
  if (!s) return "";
  const m1 = s.match(/\/file\/d\/([a-zA-Z0-9_-]{10,})/);
  if (m1) return m1[1];
  const m2 = s.match(/[?&]id=([a-zA-Z0-9_-]{10,})/);
  if (m2) return m2[1];
  return /^[a-zA-Z0-9_-]{10,}$/.test(s) ? s : "";
}

function parseReleaseDeletedClips(bodyText) {
  if (!bodyText) return [];
  const match = bodyText.match(/<!-- DELETED_CLIPS_START -->\s*([\s\S]*?)\s*<!-- DELETED_CLIPS_END -->/);
  if (!match) return [];
  try {
    const arr = JSON.parse(match[1]);
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

async function waitForWorkflowCompletion(repo, workflowFile, dispatchedAtMs, maxAttempts = 40) {
  for (let i = 0; i < maxAttempts; i++) {
    await new Promise((r) => setTimeout(r, 2500));
    try {
      const res = await fetch(
        `https://api.github.com/repos/${repo}/actions/workflows/${workflowFile}/runs?per_page=5&_=${Date.now()}`,
        { headers: getGhHeaders(), cache: "no-store" }
      );
      if (!res.ok) continue;
      const data = await res.json();
      const target = (data.workflow_runs || []).find(
        (r) => new Date(r.created_at).getTime() >= dispatchedAtMs - 15000
      );
      if (target && target.status === "completed") {
        return target;
      }
    } catch {}
  }
  return null;
}

async function deleteReleaseClip(runId, filename, driveUrl = "", driveFileId = "", btnEl = null) {
  const repo = els.ghRepo.value.trim();
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  if (!repo || !token) {
    els.setupPanel.classList.remove("hidden");
    alert("पहले GitHub Repository और PAT कनेक्ट करें।");
    return;
  }
  if (!runId || !filename) return;

  const ok = confirm(
    `"${filename}" को Google Drive फोल्डर और Studio से डिलीट करें?\n\n` +
      `• यह क्लिप Google Drive Trash में चली जाएगी।\n` +
      `• यह YouTube पर अपलोड नहीं होगी।\n` +
      `• (ज़रूरत पड़ने पर 30 दिन तक Drive Trash से वापस ला सकते हैं।)`
  );
  if (!ok) return;

  const resolvedFileId = extractDriveFileId(driveFileId || driveUrl || "");
  const origLabel = btnEl ? btnEl.textContent : "";
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "⏳ Deleting...";
  }
  const isCurrentInPlayer =
    _currentPlayerClip &&
    String(_currentPlayerClip.runId) === String(runId) &&
    _currentPlayerClip.filename === filename;
  if (isCurrentInPlayer) {
    els.playerMeta.textContent = `⏳ "${filename}" Google Drive फोल्डर और Studio से डिलीट हो रहा है (~10–20s)...`;
  }

  const dispatchedAtMs = Date.now();
  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${DELETE_WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: branch,
          inputs: {
            release_tag: `run-${runId}`,
            filename,
            drive_file_id: resolvedFileId,
            drive_folder_id: (els.driveFolderId?.value || "").trim(),
          },
        }),
      }
    );
    if (!res.ok) {
      const txt = await res.text().catch(() => "");
      throw new Error(`HTTP ${res.status}: ${txt.slice(0, 140)}`);
    }

    const run = await waitForWorkflowCompletion(repo, DELETE_WORKFLOW_FILE, dispatchedAtMs, 45);
    if (!run || run.conclusion !== "success") {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origLabel;
      }
      const extra = run ? `\nLogs: ${run.html_url}` : "";
      if (isCurrentInPlayer) {
        els.playerMeta.textContent = `❌ डिलीट पूरा नहीं हो पाया — कृपया दोबारा कोशिश करें।`;
      }
      alert(`क्लिप डिलीट नहीं हो पाई।${extra}`);
      return;
    }

    // Stop player if deleted clip was loaded and auto-load the next remaining clip
    if (isCurrentInPlayer) {
      try {
        els.outputVideoPlayer.pause();
        els.outputVideoPlayer.removeAttribute("src");
        els.outputVideoPlayer.load();
      } catch {}
      _currentPlayerClip = null;
      els.playerActions.innerHTML = `<span class="clip-deleted-badge">🗑️ Deleted: ${escapeHtml(filename)}</span>`;
      els.playerMeta.textContent = `✅ "${filename}" Google Drive फोल्डर (Trash) और Studio से डिलीट हो गया — अब यह अपलोड नहीं होगा।`;
    } else if (btnEl) {
      const badge = document.createElement("span");
      badge.className = "clip-deleted-badge";
      badge.textContent = "🗑️ Deleted";
      btnEl.replaceWith(badge);
    }

    // Remove clip controls from activeRunBox if visible
    els.activeRunBox.querySelectorAll(`[data-clip-file]`).forEach((node) => {
      if (node.dataset.clipFile === filename && String(node.dataset.clipRun || runId) === String(runId)) {
        if (node.classList.contains("js-delete-clip")) {
          const badge = document.createElement("span");
          badge.className = "clip-deleted-badge";
          badge.textContent = "🗑️ Deleted";
          node.replaceWith(badge);
        } else {
          node.remove();
        }
      }
    });

    // Refresh history and auto-play/load the next remaining clip if player is empty
    const updatedRel = await fetchReleaseForRun(repo, runId);
    if (isCurrentInPlayer && updatedRel && updatedRel.mp4Assets.length > 0) {
      const nextAsset = updatedRel.mp4Assets[0];
      const nextClipMeta = (updatedRel.resultJson?.clips || []).find((c) => c.filename === nextAsset.name);
      const nextDriveUrl = nextClipMeta?.drive_url || updatedRel.driveLinks?.[nextAsset.name] || "";
      const nextDriveFileId = nextClipMeta?.drive_file_id || extractDriveFileId(nextDriveUrl);
      await loadVideoIntoPlayer(
        nextAsset.browser_download_url,
        nextAsset.name,
        updatedRel.resultJson?.title || "",
        false,
        { runId, driveUrl: nextDriveUrl, driveFileId: nextDriveFileId }
      );
      els.playerMeta.textContent = `✅ पिछला क्लिप डिलीट हो गया · अब दिख रहा है: ${nextAsset.name}`;
    }
    await fetchRecentRuns();
  } catch (err) {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = origLabel;
    }
    if (isCurrentInPlayer) {
      els.playerMeta.textContent = `❌ Delete error: ${err.message}`;
    }
    alert(`Delete clip error: ${err.message}`);
  }
}

async function waitForDriveWorkflow(repo, dispatchedAtMs) {
  return waitForWorkflowCompletion(repo, DRIVE_WORKFLOW_FILE, dispatchedAtMs, 40);
}

async function testDriveConnection() {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  if (!repo || !token) {
    els.driveMsg.textContent = "पहले GitHub Connect करें।";
    return;
  }
  els.btnTestDrive.disabled = true;
  els.driveMsg.textContent = "⏳ Google Drive कनेक्शन टेस्ट हो रहा है (~15–25s)...";
  const dispatchedAtMs = Date.now();
  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${DRIVE_WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: branch,
          inputs: {
            test_only: "true",
            drive_folder_id: (els.driveFolderId?.value || "").trim(),
          },
        }),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const run = await waitForDriveWorkflow(repo, dispatchedAtMs);
    if (!run) {
      els.driveMsg.textContent = "⏳ टेस्ट अभी चल रहा है — GitHub Actions में देखें।";
    } else if (run.conclusion === "success") {
      els.driveMsg.textContent = "✅ Google Drive कनेक्शन और फोल्डर एक्सेस 100% सही है!";
      setDriveBadges(true, "Drive: Connected");
    } else {
      els.driveMsg.innerHTML = `❌ Drive टेस्ट फेल हुआ — <a href="${run.html_url}" target="_blank" rel="noopener" style="color:#60a5fa;">लॉग देखें ↗</a>`;
    }
  } catch (err) {
    els.driveMsg.textContent = `❌ Test failed: ${err.message}`;
  } finally {
    els.btnTestDrive.disabled = false;
  }
}

async function uploadReleaseClipToDrive(runId, filename, btnEl, allClips = false) {
  const repo = els.ghRepo.value.trim();
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();
  if (!repo || !token) {
    openDrivePanel();
    return;
  }
  const origLabel = btnEl.textContent;
  btnEl.disabled = true;
  btnEl.textContent = "⏳ Uploading...";
  const dispatchedAtMs = Date.now();
  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${DRIVE_WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: branch,
          inputs: {
            release_tag: `run-${runId}`,
            filename: allClips ? "" : filename,
            drive_folder_id: (els.driveFolderId?.value || "").trim(),
            test_only: "false",
          },
        }),
      }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const run = await waitForDriveWorkflow(repo, dispatchedAtMs);
    if (!run || run.conclusion !== "success") {
      btnEl.disabled = false;
      btnEl.textContent = origLabel;
      if (run) {
        alert(`Google Drive अपलोड फेल हुआ। Drive सेटअप जांचें (${run.html_url})`);
      }
      return;
    }
    const updatedRel = await fetchReleaseForRun(repo, runId);
    const driveUrl = !allClips ? updatedRel?.driveLinks?.[filename] : "";
    if (driveUrl) {
      const a = document.createElement("a");
      a.className = "btn-drive done" + (btnEl.classList.contains("sm") ? " sm" : "");
      a.href = driveUrl;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "📂 Drive ↗";
      btnEl.replaceWith(a);
    } else {
      btnEl.textContent = "✅ Saved to Drive!";
      btnEl.classList.add("done");
      fetchRecentRuns();
    }
  } catch (err) {
    btnEl.disabled = false;
    btnEl.textContent = origLabel;
    alert(`Google Drive upload error: ${err.message}`);
  }
}

function parseReleaseDriveLinks(bodyText) {
  if (!bodyText) return {};
  const match = bodyText.match(/<!-- DRIVE_LINKS_START -->\s*([\s\S]*?)\s*<!-- DRIVE_LINKS_END -->/);
  if (!match) return {};
  try {
    return JSON.parse(match[1]) || {};
  } catch {
    return {};
  }
}

function parseReleaseResultJson(bodyText) {
  if (!bodyText) return null;
  const match = bodyText.match(/<!-- RESULT_JSON_START -->\s*([\s\S]*?)\s*<!-- RESULT_JSON_END -->/);
  if (!match) return null;
  try {
    return JSON.parse(match[1]);
  } catch {
    return null;
  }
}

function parseReleaseLiveLogs(bodyText) {
  if (!bodyText) return "";
  const match = bodyText.match(/<!-- LIVE_LOGS_START -->\s*([\s\S]*?)\s*<!-- LIVE_LOGS_END -->/);
  return match ? match[1].trim() : "";
}

function extractProgressPct(logsText, steps) {
  const t = logsText || "";
  if (t.includes("Render complete!")) return 96;
  if (t.includes("rendering ")) return 75;
  if (t.includes("transcribing word-level")) return 55;
  if (t.includes("tracking subject")) return 40;
  if (t.includes("Selected ")) return 30;
  if (t.includes("Analyzing audio")) return 22;
  if (t.includes("Downloaded:")) return 16;
  const doneCount = (steps || []).filter((s) => s.status === "completed").length;
  return Math.min(85, Math.max(8, doneCount * 10));
}

function setRightPanelMode(mode) {
  const isPlayer = mode === "player";
  els.btnModePreview.classList.toggle("active", !isPlayer);
  els.btnModePlayer.classList.toggle("active", isPlayer);
  els.templateView.classList.toggle("hidden", isPlayer);
  els.playerView.classList.toggle("hidden", !isPlayer);
  els.previewTabs.classList.toggle("hidden", isPlayer);
}

async function resolvePlayablePreviewUrl(outName) {
  if (!outName) return null;
  const relPath = `previews/${encodeURIComponent(outName)}`;
  try {
    const res = await fetch(`${relPath}?_=${Date.now()}`, { method: "HEAD", cache: "no-store" });
    if (res.ok) return `${relPath}?v=${Date.now()}`;
  } catch {}
  return null;
}

async function loadVideoIntoPlayer(mp4Url, outName, titleText, waitForPages = false, driveMeta = null) {
  if (!mp4Url) return;
  if (previewPollTimer) {
    clearInterval(previewPollTimer);
    previewPollTimer = null;
  }
  setRightPanelMode("player");
  _currentPlayerClip = {
    runId: driveMeta?.runId || "",
    filename: outName,
    driveUrl: driveMeta?.driveUrl || "",
    driveFileId: driveMeta?.driveFileId || extractDriveFileId(driveMeta?.driveUrl || ""),
  };
  els.playerActions.innerHTML = `<a class="link-mp4" href="${escapeHtml(mp4Url)}" download="${escapeHtml(outName)}" target="_blank" rel="noopener">⬇️ Download ${escapeHtml(outName)}</a>`;
  if (driveMeta?.driveUrl) {
    const da = document.createElement("a");
    da.className = "btn-drive done";
    da.href = driveMeta.driveUrl;
    da.target = "_blank";
    da.rel = "noopener";
    da.textContent = "📂 Open in Drive ↗";
    els.playerActions.appendChild(da);
  } else if (driveMeta?.runId) {
    const db = document.createElement("button");
    db.type = "button";
    db.className = "btn-drive";
    db.textContent = "⬆️ Save to Drive";
    db.addEventListener("click", () => uploadReleaseClipToDrive(driveMeta.runId, outName, db, false));
    els.playerActions.appendChild(db);
  }
  if (driveMeta?.runId) {
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn-delete";
    delBtn.textContent = "🗑️ Delete Clip";
    delBtn.title = "इस क्लिप को Google Drive फोल्डर (Trash) और Studio से डिलीट करें";
    delBtn.addEventListener("click", () =>
      deleteReleaseClip(
        driveMeta.runId,
        outName,
        driveMeta.driveUrl || "",
        driveMeta.driveFileId || "",
        delBtn
      )
    );
    els.playerActions.appendChild(delBtn);
  }

  const setPlayerSrc = (srcUrl, labelPrefix = "") => {
    if (els.outputVideoPlayer.src !== srcUrl) {
      els.outputVideoPlayer.src = srcUrl;
      els.outputVideoPlayer.load();
    }
    els.playerMeta.textContent = `${labelPrefix}${titleText ? titleText + " · " : ""}${outName}`;
  };

  const playable = await resolvePlayablePreviewUrl(outName);
  if (playable) {
    setPlayerSrc(playable);
    return;
  }

  if (!waitForPages) {
    setPlayerSrc(mp4Url);
    return;
  }

      els.playerMeta.textContent = "⏳ ब्राउज़र प्लेयर के लिए वीडियो पब्लिश हो रहा है (10–25s)... डाउनलोड बटन अभी चालू है।";
      let attempts = 0;
      previewPollTimer = setInterval(async () => {
        attempts += 1;
        const readyUrl = await resolvePlayablePreviewUrl(outName);
        if (readyUrl) {
          clearInterval(previewPollTimer);
          previewPollTimer = null;
          setPlayerSrc(readyUrl, "✅ Ready: ");
        } else if (attempts >= 18) {
          clearInterval(previewPollTimer);
          previewPollTimer = null;
          setPlayerSrc(mp4Url);
        }
      }, 3000);
}

async function fetchReleaseForRun(repo, runId) {
  try {
    const res = await fetch(`https://api.github.com/repos/${repo}/releases/tags/run-${runId}?_=${Date.now()}`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (!res.ok) return null;
    const rel = await res.json();
    const resultJson = parseReleaseResultJson(rel.body);
    const liveLogs = parseReleaseLiveLogs(rel.body);
    const driveLinks = {
      ...(resultJson?.drive_links || {}),
      ...parseReleaseDriveLinks(rel.body),
    };
    const deletedClips = parseReleaseDeletedClips(rel.body);
    const deletedSet = new Set(deletedClips);
    const mp4Assets = (rel.assets || []).filter((a) => a.name.endsWith(".mp4") && !deletedSet.has(a.name));
    return {
      resultJson,
      liveLogs,
      driveLinks,
      deletedClips,
      mp4Assets,
      mp4Url: mp4Assets[0]?.browser_download_url || null,
      releaseUrl: rel.html_url,
    };
  } catch {
    return null;
  }
}

async function fetchRecentRuns() {
  const repo = els.ghRepo.value.trim();
  const token = els.ghToken.value.trim();
  if (!repo || !token) return;

  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/runs?per_page=5&_=${Date.now()}`,
      { headers: getGhHeaders(), cache: "no-store" }
    );
    if (!res.ok) return;
    const data = await res.json();
    const runs = data.workflow_runs || [];
    els.runsHistory.innerHTML = "";

    let autoLoadedLatest = false;
    for (const run of runs) {
      const div = document.createElement("div");
      div.className = "history-item";
      const statusLabel = run.status === "completed" ? run.conclusion : run.status;
      const dt = new Date(run.created_at).toLocaleString();
      div.innerHTML = `
        <div>
          <strong>#${run.run_number}</strong> · <span>${statusLabel}</span>
          <div class="hint">${dt}</div>
        </div>
        <div class="row-actions">
          <a href="${run.html_url}" target="_blank" rel="noopener">GitHub Log ↗</a>
        </div>
      `;
      if (run.status === "completed" && run.conclusion === "success") {
        fetchReleaseForRun(repo, run.id).then((relInfo) => {
          if (!relInfo || !relInfo.mp4Assets.length) return;
          const linkBox = div.querySelector(".row-actions");
          const titleText = relInfo.resultJson?.title || "";
          const dLinks = relInfo.driveLinks || {};
          const clipsByName = new Map(
            (relInfo.resultJson?.clips || []).map((c) => [c.filename, c])
          );

          relInfo.mp4Assets.slice().reverse().forEach((asset) => {
            const clipMeta = clipsByName.get(asset.name);
            const dUrl = dLinks[asset.name] || clipMeta?.drive_url || "";
            const dFileId = clipMeta?.drive_file_id || extractDriveFileId(dUrl);

            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn-delete sm";
            delBtn.textContent = "🗑️";
            delBtn.title = `${asset.name} को Google Drive फोल्डर और Studio से डिलीट करें`;
            delBtn.addEventListener("click", () =>
              deleteReleaseClip(run.id, asset.name, dUrl, dFileId, delBtn)
            );
            linkBox.prepend(delBtn);

            if (dUrl) {
              const da = document.createElement("a");
              da.className = "btn-drive sm done";
              da.href = dUrl;
              da.target = "_blank";
              da.rel = "noopener";
              da.textContent = "📂 Drive ↗";
              linkBox.prepend(da);
            } else {
              const db = document.createElement("button");
              db.type = "button";
              db.className = "btn-drive sm";
              db.textContent = "⬆️ Drive";
              db.title = `${asset.name} को Google Drive में सेव करें`;
              db.addEventListener("click", () => uploadReleaseClipToDrive(run.id, asset.name, db, false));
              linkBox.prepend(db);
            }

            const a = document.createElement("a");
            a.href = asset.browser_download_url;
            a.download = asset.name;
            a.target = "_blank";
            a.rel = "noopener";
            a.textContent = `⬇️ ${asset.name}`;
            linkBox.prepend(a);

            const playBtn = document.createElement("button");
            playBtn.type = "button";
            playBtn.className = "btn-play";
            playBtn.textContent = `▶ ${asset.name.replace(/\.mp4$/, "")}`;
            playBtn.addEventListener("click", () => {
              loadVideoIntoPlayer(asset.browser_download_url, asset.name, titleText, false, {
                runId: run.id,
                driveUrl: dUrl,
                driveFileId: dFileId,
              });
              els.outputVideoPlayer.play().catch(() => {});
            });
            linkBox.prepend(playBtn);
          });

          if (!autoLoadedLatest && !els.outputVideoPlayer.src && runs[0]?.id === run.id) {
            autoLoadedLatest = true;
            const first = relInfo.mp4Assets[0];
            const firstMeta = clipsByName.get(first.name);
            const firstDriveUrl = dLinks[first.name] || firstMeta?.drive_url || "";
            loadVideoIntoPlayer(first.browser_download_url, first.name, titleText, false, {
              runId: run.id,
              driveUrl: firstDriveUrl,
              driveFileId: firstMeta?.drive_file_id || extractDriveFileId(firstDriveUrl),
            });
          }
        });
      }
      els.runsHistory.appendChild(div);
    }
  } catch (err) {
    console.error(err);
  }
}

async function fetchRunSteps(repo, runId) {
  try {
    const res = await fetch(`https://api.github.com/repos/${repo}/actions/runs/${runId}/jobs?_=${Date.now()}`, {
      headers: getGhHeaders(),
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = await res.json();
    const job = (data.jobs || [])[0];
    return job?.steps || [];
  } catch {
    return [];
  }
}

function renderLogTerminal(logsText) {
  const box = document.getElementById("liveLogBox");
  if (!box) return;
  box.textContent = logsText || "⏳ Python पाइपलाइन शुरू होने की प्रतीक्षा है...";
  box.scrollTop = box.scrollHeight;
}

async function pollRunUntilDone(repo, dispatchedAtMs) {
  if (pollTimer) clearInterval(pollTimer);

  const check = async () => {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/runs?per_page=5&_=${Date.now()}`,
      { headers: getGhHeaders(), cache: "no-store" }
    );
    if (!res.ok) return;
    const data = await res.json();
    const runs = data.workflow_runs || [];
    const target = runs.find((r) => new Date(r.created_at).getTime() >= dispatchedAtMs - 15000);

    if (!target) {
      els.activeRunBox.className = "run-box";
      els.activeRunBox.innerHTML = `
        <div><strong>⏳ GitHub Cloud Runner चालू हो रहा है...</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:5%"></div></div>
        <div id="liveLogBox" class="log-terminal"></div>
      `;
      renderLogTerminal("⏳ GitHub Actions रन क्यू में जा रहा है...");
      return;
    }

    const [steps, relInfo] = await Promise.all([
      fetchRunSteps(repo, target.id),
      fetchReleaseForRun(repo, target.id),
    ]);

    const liveLogs = relInfo?.liveLogs || "";
    const pct = target.status === "completed" ? 100 : extractProgressPct(liveLogs, steps);

    const stepsHtml = steps
      .map((st) => {
        const icon =
          st.status === "completed"
            ? st.conclusion === "success"
              ? "✅"
              : "⏭️"
            : st.status === "in_progress"
            ? "⏳"
            : "•";
        return `<div class="gh-step ${st.status}"><span>${icon} ${st.name}</span><span>${st.conclusion || st.status}</span></div>`;
      })
      .join("");

    if (target.status !== "completed") {
      els.activeRunBox.className = "run-box";
      els.activeRunBox.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>🔄 Processing Run #${target.run_number} (${target.status})</strong>
          <span><strong>${pct}%</strong></span>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
        ${stepsHtml ? `<div class="gh-steps">${stepsHtml}</div>` : ""}
        <div id="liveLogBox" class="log-terminal"></div>
        <div class="output-links">
          <a class="link-gh" href="${target.html_url}" target="_blank" rel="noopener">GitHub Actions Run ↗</a>
        </div>
      `;
      renderLogTerminal(liveLogs || "⏳ Python, Whisper, व FFmpeg तैयार हो रहा है...");
      return;
    }

    clearInterval(pollTimer);
    pollTimer = null;
    els.btnGenerate.disabled = false;

    if (target.conclusion !== "success") {
      const isContentUnavail = /content isn.t available|failed to extract any player response|no playable formats/i.test(liveLogs || "");
      const isBotOrCookieErr = /sign in to confirm|confirm you.re not a bot|all cookie strategies rejected|cookies are no longer valid/i.test(liveLogs || "");
      const fixTipHtml = isContentUnavail
        ? `<div style="margin-top:10px;padding:10px 12px;border-radius:10px;background:rgba(255,159,10,0.12);border:1px solid rgba(255,159,10,0.4);font-size:12px;line-height:1.6;">
            <strong>⚠️ YouTube Temporary Runner IP Block:</strong> YouTube ने इस GitHub runner IP पर challenge लगाया है (cookies ठीक हो सकती हैं)।<br/>
            • दोबारा <strong>Start</strong> दबाएँ (नया IP मिलेगा + अब 1 ही API कॉल होता है), या 100% permanent 0-cookie ऑप्शन के लिए <strong>Google Drive / Direct .mp4</strong> लिंक दें।
          </div>`
        : isBotOrCookieErr
        ? `<div style="margin-top:10px;padding:10px 12px;border-radius:10px;background:rgba(255,159,10,0.12);border:1px solid rgba(255,159,10,0.4);font-size:12px;line-height:1.6;">
            <strong>⚠️ YouTube Bot / Cookie Check:</strong> YouTube ने इस GitHub runner IP या rotated cookie पर bot challenge लगाया है।<br/>
            • <strong>टिप 1:</strong> अगर cookies अभी-अभी काम कर रही थीं, तो <em>"Start से पहले auto-sync"</em> checkbox <strong>off</strong> करके दोबारा Start करें (ताकि working cookies overwrite न हों)।<br/>
            • <strong>टिप 2:</strong> 100% permanent 0-cookie fix के लिए <strong>Local Bridge</strong> या secondary Google अकाउंट यूज़ करें।<br/>
            <button type="button" id="btnFixCookiesInline" class="btn btn-accent btn-sm" style="margin-top:6px;">🍪 YOUTUBE_COOKIES अपडेट करें</button>
          </div>`
        : "";
      els.activeRunBox.className = "run-box";
      els.activeRunBox.innerHTML = `
        <div><strong>❌ Run #${target.run_number} Failed (${target.conclusion})</strong></div>
        ${stepsHtml ? `<div class="gh-steps">${stepsHtml}</div>` : ""}
        <div id="liveLogBox" class="log-terminal"></div>
        ${fixTipHtml}
        <div class="output-links">
          <a class="link-gh" href="${target.html_url}" target="_blank" rel="noopener">Error Log देखें ↗</a>
        </div>
      `;
      document.getElementById("btnFixCookiesInline")?.addEventListener("click", openCookiesEditor);
      renderLogTerminal(liveLogs || "❌ Error occurred. Open GitHub Run link for details.");
      fetchRecentRuns();
      return;
    }

    const assets = relInfo?.mp4Assets || [];
    const titleText = relInfo?.resultJson?.title || "";
    const dLinks = relInfo?.driveLinks || {};
    const deletedSet = new Set(relInfo?.deletedClips || []);
    const clipsByName = new Map((relInfo?.resultJson?.clips || []).map((c) => [c.filename, c]));
    const clipsMeta = (relInfo?.resultJson?.clips || [])
      .map((c) => {
        const styleTag = c.style ? ` · <span style="color:#ffd900;">${c.style}</span>` : "";
        const sfxTag = typeof c.sfx_events_count === "number" ? ` · ${c.sfx_events_count} SFX` : "";
        const cutTag = typeof c.scene_cuts_count === "number" ? ` · ${c.scene_cuts_count} cuts` : "";
        const dUrl = c.drive_url || dLinks[c.filename] || "";
        const isDel = deletedSet.has(c.filename);
        const dBadge = isDel
          ? ` · <span class="clip-deleted-badge">🗑️ Deleted</span>`
          : dUrl
          ? ` · <a href="${dUrl}" target="_blank" rel="noopener" style="color:#4ade80;text-decoration:none;">📂 Drive ↗</a>`
          : "";
        return `<div class="gh-step completed"><span><strong>Clip #${c.index}</strong> (${c.start_sec}s→${c.end_sec}s)${styleTag}${dBadge}</span><span class="hint">${c.duration_sec}s · ${c.captions_count} captions${cutTag}${sfxTag}</span></div>`;
      })
      .join("");

    const downloadLinks = assets
      .map((a) => {
        const cMeta = clipsByName.get(a.name);
        const dUrl = dLinks[a.name] || cMeta?.drive_url || "";
        const dFileId = cMeta?.drive_file_id || extractDriveFileId(dUrl);
        const safeName = escapeHtml(a.name);
        const drivePart = dUrl
          ? `<a class="btn-drive done" data-clip-run="${target.id}" data-clip-file="${safeName}" href="${escapeHtml(dUrl)}" target="_blank" rel="noopener">📂 Drive ↗</a>`
          : `<button type="button" class="btn-drive js-upload-drive" data-clip-run="${target.id}" data-clip-file="${safeName}" data-run="${target.id}" data-file="${safeName}">⬆️ Drive</button>`;
        const deletePart = `<button type="button" class="btn-delete js-delete-clip" data-clip-run="${target.id}" data-clip-file="${safeName}" data-run="${target.id}" data-file="${safeName}" data-drive-url="${escapeHtml(dUrl)}" data-drive-id="${escapeHtml(dFileId)}" title="Delete from Google Drive &amp; Studio">🗑️</button>`;
        return `<a class="link-mp4" data-clip-run="${target.id}" data-clip-file="${safeName}" href="${escapeHtml(a.browser_download_url)}" download="${safeName}" target="_blank" rel="noopener">⬇️ ${safeName}</a>${drivePart}${deletePart}`;
      })
      .join("");
    const anyMissingDrive = assets.some((a) => !dLinks[a.name]);
    const folderUrl = getActiveDriveFolderUrl(relInfo?.resultJson?.drive_folder_url || "");
    const folderLabel = folderUrl.includes(DEFAULT_DRIVE_FOLDER_ID)
      ? "IShowSpeed Shorts Studio"
      : "Google Drive Folder";

    els.activeRunBox.className = "run-box";
    els.activeRunBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>✅ Shorts Ready! (Run #${target.run_number})</strong>
        <span><strong>100%</strong></span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>
      ${titleText ? `<div class="hint" style="margin-top:4px;">वीडियो: <strong>${escapeHtml(titleText)}</strong></div>` : ""}
      ${clipsMeta ? `<div class="gh-steps">${clipsMeta}</div>` : ""}
      <div id="liveLogBox" class="log-terminal"></div>
      <div class="output-links">
        ${assets[0] ? `<button type="button" id="btnPlayLatest" class="btn btn-primary btn-sm">▶ Player में देखें</button>` : ""}
        ${anyMissingDrive && assets.length > 1 ? `<button type="button" id="btnUploadAllDrive" class="btn-drive">☁️ Save All to Drive</button>` : ""}
        ${downloadLinks}
        <a class="link-gh" href="${target.html_url}" target="_blank" rel="noopener">GitHub Run ↗</a>
      </div>
      ${folderUrl ? `<div class="drive-folder-bar"><span>📁 Google Drive Folder: <strong>${folderLabel}</strong></span><a href="${folderUrl}" target="_blank" rel="noopener">📂 Open Folder ↗</a></div>` : ""}
    `;
    els.activeRunBox.querySelectorAll(".js-upload-drive").forEach((btn) => {
      btn.addEventListener("click", () => uploadReleaseClipToDrive(btn.dataset.run, btn.dataset.file, btn, false));
    });
    els.activeRunBox.querySelectorAll(".js-delete-clip").forEach((btn) => {
      btn.addEventListener("click", () =>
        deleteReleaseClip(
          btn.dataset.run,
          btn.dataset.file,
          btn.dataset.driveUrl || "",
          btn.dataset.driveId || "",
          btn
        )
      );
    });
    document.getElementById("btnUploadAllDrive")?.addEventListener("click", (e) => {
      uploadReleaseClipToDrive(target.id, "", e.currentTarget, true);
    });
    renderLogTerminal(liveLogs || "✅ Shorts ready!");
    if (assets[0]) {
      const firstMeta = clipsByName.get(assets[0].name);
      const firstDriveUrl = dLinks[assets[0].name] || firstMeta?.drive_url || "";
      const firstDriveFileId = firstMeta?.drive_file_id || extractDriveFileId(firstDriveUrl);
      loadVideoIntoPlayer(assets[0].browser_download_url, assets[0].name, titleText, true, {
        runId: target.id,
        driveUrl: firstDriveUrl,
        driveFileId: firstDriveFileId,
      });
      document.getElementById("btnPlayLatest")?.addEventListener("click", () => {
        loadVideoIntoPlayer(assets[0].browser_download_url, assets[0].name, titleText, true, {
          runId: target.id,
          driveUrl: firstDriveUrl,
          driveFileId: firstDriveFileId,
        });
        els.outputVideoPlayer.play().catch(() => {});
      });
    }
    fetchRecentRuns();
  };

  await check();
  pollTimer = setInterval(check, 3000);
}

async function triggerGeneration() {
  saveSettings();
  const repo = els.ghRepo.value.trim();
  const branch = els.ghBranch.value.trim() || "main";
  const token = els.ghToken.value.trim();

  if (!repo || !token) {
    els.setupPanel.classList.remove("hidden");
    alert("पहले GitHub Repository और PAT कनेक्ट करें।");
    return;
  }

  const ytUrl = els.youtubeUrl.value.trim();
  const vid = extractYoutubeId(ytUrl);
  const otherOk = isSocialOrDirectUrl(ytUrl);
  if (!vid && !otherOk) {
    els.ytFeedback.className = "field-hint err";
    els.ytFeedback.textContent = "सही YouTube, TikTok, Instagram, Google Drive, या Direct .mp4 URL डालें।";
    els.youtubeUrl.focus();
    return;
  }

  if (vid && extConnected && els.autoSyncExtCookies?.checked) {
    els.btnGenerate.disabled = true;
    els.activeRunBox.className = "run-box";
    els.activeRunBox.innerHTML = "🍪 YouTube से बिल्कुल ताज़ा Cookies रीफ्रेश व ऑटो-सिंक हो रही हैं...";
    const syncRes = await syncCookiesViaExtension({ repo, token, openTab: true, focusTab: false, autoCloseTab: true });
    if (!syncRes?.ok) {
      els.activeRunBox.innerHTML = `⚠️ Cookie auto-sync skipped (${syncRes?.error || "error"}) — पिछली cookies से जारी रख रहे हैं...`;
    } else {
      refreshCookiesSecretStatus();
    }
  }

  const payload = {
    ref: branch,
    inputs: {
      youtube_url: ytUrl,
      top_n: String(els.topN.value || "5"),
      min_sec: String(els.minSec.value || "24"),
      max_sec: String(els.maxSec.value || "55"),
      payoff_text: els.payoffText.value.trim(),
      watermark_text: (els.watermarkText?.value || "").trim(),
      whisper_model: els.whisperModel.value,
      style_preset: els.stylePreset.value,
      render_engine: els.renderEngine?.value || "ffmpeg",
      auto_upload_drive: els.autoUploadDrive?.checked ? "true" : "false",
      drive_folder_id: (els.driveFolderId?.value || "").trim(),
    },
  };

  els.btnGenerate.disabled = true;
  els.activeRunBox.className = "run-box";
  els.activeRunBox.innerHTML = "🚀 GitHub Workflow ट्रिगर हो रहा है...";

  const dispatchedAtMs = Date.now();
  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(`HTTP ${res.status}: ${txt}`);
    }
    await pollRunUntilDone(repo, dispatchedAtMs);
  } catch (err) {
    els.btnGenerate.disabled = false;
    els.activeRunBox.innerHTML = `<strong>❌ Dispatch Failed:</strong> ${err.message}`;
  }
}

// Event Listeners
els.btnToggleSetup.addEventListener("click", () => els.setupPanel.classList.toggle("hidden"));
els.btnOpenDriveSetup?.addEventListener("click", () => {
  els.drivePanel?.classList.toggle("hidden");
  if (!els.drivePanel?.classList.contains("hidden")) {
    els.drivePanel?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
});
els.btnCloseDrivePanel?.addEventListener("click", () => els.drivePanel?.classList.add("hidden"));
els.btnConfigureDriveInline?.addEventListener("click", openDrivePanel);
els.btnSaveDrive?.addEventListener("click", saveDriveSecrets);
els.btnTestDrive?.addEventListener("click", testDriveConnection);
els.autoUploadDrive?.addEventListener("change", saveSettings);
els.driveFolderId?.addEventListener("input", updateDriveFolderLinks);
els.driveFolderId?.addEventListener("change", () => {
  saveSettings();
  updateDriveFolderLinks();
});
els.btnOpenExtSetup?.addEventListener("click", () => {
  els.extDownloadPanel?.classList.toggle("hidden");
  if (!els.extDownloadPanel?.classList.contains("hidden")) {
    els.extDownloadPanel?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
});
els.btnCloseExtPanel?.addEventListener("click", () => els.extDownloadPanel?.classList.add("hidden"));
els.btnOpenCookiesSetup?.addEventListener("click", openCookiesEditor);
els.btnVerifyGh.addEventListener("click", () => verifyGithubConnection(false));
els.btnSaveYtCookies?.addEventListener("click", saveYoutubeCookiesSecret);
els.btnExtSyncCookies?.addEventListener("click", () => handleManualExtSync(true));
els.btnExtOpenYtSync?.addEventListener("click", () => handleManualExtSync(true, true));
els.ytCookiesFile?.addEventListener("change", async (e) => {
  const file = e.target?.files?.[0];
  if (!file) return;
  const txt = await file.text();
  els.ytCookiesInput.value = txt;
  els.ytCookiesMsg.textContent = `📄 ${file.name} लोड हुई — अब "Encrypt & Save YOUTUBE_COOKIES" दबाएँ।`;
});
els.btnRefreshRuns.addEventListener("click", fetchRecentRuns);
els.btnGenerate.addEventListener("click", triggerGeneration);

els.youtubeUrl.addEventListener("input", () => {
  const raw = els.youtubeUrl.value;
  const vid = extractYoutubeId(raw);
  if (_ytTitleTimer) {
    clearTimeout(_ytTitleTimer);
    _ytTitleTimer = null;
  }
  if (vid) {
    _activeYoutubeId = vid;
    _activeYoutubeTitle = _ytTitleCache.get(vid) || "";
    els.ytFeedback.className = "field-hint ok";
    els.ytFeedback.textContent = _activeYoutubeTitle
      ? `✓ YouTube Video Title: ${_activeYoutubeTitle}`
      : `✓ YouTube Video ID detected: ${vid} — title चेक हो रहा है...`;
    els.ytThumbImg.src = `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`;
    els.ytIdLabel.textContent = _activeYoutubeTitle || `YouTube ID: ${vid} (Title loading...)`;
    updateYoutubeOutputPreview();
    els.ytThumbBox.classList.remove("hidden");

    if (!_activeYoutubeTitle) {
      _ytTitleTimer = setTimeout(async () => {
        const fetchedTitle = await fetchYoutubeTitle(vid);
        if (_activeYoutubeId !== vid) return;
        if (fetchedTitle) {
          _activeYoutubeTitle = fetchedTitle;
          els.ytFeedback.textContent = `✓ YouTube Video Title: ${fetchedTitle}`;
          els.ytIdLabel.textContent = fetchedTitle;
        } else {
          els.ytFeedback.textContent = `✓ YouTube Video ID detected: ${vid} (Render के समय yt-dlp से title निकलेगा)`;
          els.ytIdLabel.textContent = `YouTube ID: ${vid}`;
        }
        updateYoutubeOutputPreview();
      }, 250);
    }
  } else if (isSocialOrDirectUrl(raw)) {
    _activeYoutubeId = "";
    _activeYoutubeTitle = "";
    updateYoutubeOutputPreview();
    els.ytFeedback.className = "field-hint ok";
    els.ytFeedback.textContent = `✓ ${detectPlatformLabel(raw)} detected`;
    els.ytThumbBox.classList.add("hidden");
  } else {
    _activeYoutubeId = "";
    _activeYoutubeTitle = "";
    updateYoutubeOutputPreview();
    els.ytFeedback.className = "field-hint";
    els.ytFeedback.textContent = "YouTube, TikTok, Instagram, Google Drive (Anyone with link), या Direct .mp4 दें";
    els.ytThumbBox.classList.add("hidden");
  }
});

els.topN.addEventListener("input", () => {
  els.topNVal.textContent = els.topN.value;
  updateYoutubeOutputPreview();
});
els.payoffText.addEventListener("input", updatePreview);
els.stylePreset?.addEventListener("change", updatePreview);
els.watermarkText?.addEventListener("input", updatePreview);

els.btnModePreview.addEventListener("click", () => setRightPanelMode("preview"));
els.btnModePlayer.addEventListener("click", () => setRightPanelMode("player"));

els.previewTabs.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    els.previewTabs.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activePhase = btn.dataset.phase;
    updatePreview();
  });
});

// Init
loadSettings();
updateDriveFolderLinks();
updatePreview();
window.postMessage({ source: "SSS_PAGE", type: "SSS_EXT_PING" }, "*");
// Prefill video URL, engine & clip count when opened from Speed Tracker ("⚡ Edit in Studio")
const qsParams = new URLSearchParams(window.location.search);
const prefillUrl = qsParams.get("url");
const prefillEngine = qsParams.get("engine");
const prefillTopN = qsParams.get("top_n");
if (prefillEngine && els.renderEngine && [...els.renderEngine.options].some((o) => o.value === prefillEngine)) {
  els.renderEngine.value = prefillEngine;
}
if (prefillTopN && /^\d+$/.test(prefillTopN) && els.topN) {
  const n = Math.min(8, Math.max(1, Number(prefillTopN)));
  els.topN.value = String(n);
  if (els.topNVal) els.topNVal.textContent = String(n);
}
if (prefillUrl) {
  els.youtubeUrl.value = prefillUrl;
  els.youtubeUrl.dispatchEvent(new Event("input"));
  els.youtubeUrl.scrollIntoView({ behavior: "smooth", block: "center" });
}
if (els.ghRepo.value && els.ghToken.value) {
  verifyGithubConnection(true);
}
