const BRIDGE_BASE = "http://127.0.0.1:8787";

const els = {
  bridgeBadge: document.getElementById("bridgeBadge"),
  thumbRow: document.getElementById("thumbRow"),
  thumbImg: document.getElementById("thumbImg"),
  vidLabel: document.getElementById("vidLabel"),
  vidUrlPreview: document.getElementById("vidUrlPreview"),

  videoUrl: document.getElementById("videoUrl"),
  topN: document.getElementById("topN"),
  maxHeight: document.getElementById("maxHeight"),
  stylePreset: document.getElementById("stylePreset"),
  whisperModel: document.getElementById("whisperModel"),
  payoffText: document.getElementById("payoffText"),

  btnSend: document.getElementById("btnSend"),
  statusBox: document.getElementById("statusBox"),
  statusTitle: document.getElementById("statusTitle"),
  statusPct: document.getElementById("statusPct"),
  statusFill: document.getElementById("statusFill"),
  statusLogs: document.getElementById("statusLogs"),
  statusLinks: document.getElementById("statusLinks"),

  ghRepo: document.getElementById("ghRepo"),
  ghBranch: document.getElementById("ghBranch"),
  ghToken: document.getElementById("ghToken"),
  btnSaveCfg: document.getElementById("btnSaveCfg"),
  cfgMsg: document.getElementById("cfgMsg"),
};

let pollTimer = null;
let bridgeOnline = false;

function extractYtId(raw) {
  const s = (raw || "").trim();
  for (const pat of [
    /[?&]v=([a-zA-Z0-9_-]{11})/,
    /youtu\.be\/([a-zA-Z0-9_-]{11})/,
    /youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})/,
    /youtube\.com\/live\/([a-zA-Z0-9_-]{11})/,
  ]) {
    const m = s.match(pat);
    if (m) return m[1];
  }
  return null;
}

function updateThumb() {
  const url = els.videoUrl.value.trim();
  const vid = extractYtId(url);
  if (vid) {
    els.thumbImg.src = `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`;
    els.vidLabel.textContent = `YouTube: ${vid}`;
    els.vidUrlPreview.textContent = url;
    els.thumbRow.classList.remove("hidden");
  } else {
    els.thumbRow.classList.add("hidden");
  }
}

async function checkBridge() {
  try {
    const res = await fetch(`${BRIDGE_BASE}/health?_=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error("not ok");
    const data = await res.json();
    bridgeOnline = Boolean(data.ok);
    if (bridgeOnline) {
      els.bridgeBadge.className = "pill on";
      els.bridgeBadge.textContent = data.yt_dlp ? "Bridge Online" : "No yt-dlp";
      els.btnSend.disabled = !data.yt_dlp;
    }
  } catch {
    bridgeOnline = false;
    els.bridgeBadge.className = "pill off";
    els.bridgeBadge.textContent = "Bridge Offline";
  }
}

async function loadConfig() {
  const data = await chrome.storage.local.get([
    "sss_repo",
    "sss_branch",
    "sss_token",
    "sss_top_n",
    "sss_max_height",
    "sss_style",
    "sss_whisper",
    "sss_payoff",
  ]);
  if (data.sss_repo) els.ghRepo.value = data.sss_repo;
  if (data.sss_branch) els.ghBranch.value = data.sss_branch;
  if (data.sss_token) els.ghToken.value = data.sss_token;
  if (data.sss_top_n) els.topN.value = data.sss_top_n;
  if (data.sss_max_height) els.maxHeight.value = data.sss_max_height;
  if (data.sss_style) els.stylePreset.value = data.sss_style;
  if (data.sss_whisper) els.whisperModel.value = data.sss_whisper;
  if (data.sss_payoff) els.payoffText.value = data.sss_payoff;
}

async function saveConfig() {
  await chrome.storage.local.set({
    sss_repo: els.ghRepo.value.trim() || "Vikram-Bosak/speed-shorts-studio",
    sss_branch: els.ghBranch.value.trim() || "main",
    sss_token: els.ghToken.value.trim(),
    sss_top_n: els.topN.value,
    sss_max_height: els.maxHeight.value,
    sss_style: els.stylePreset.value,
    sss_whisper: els.whisperModel.value,
    sss_payoff: els.payoffText.value.trim() || "*BRO GOT HUMBLED*",
  });
  els.cfgMsg.textContent = "Saved!";
  setTimeout(() => (els.cfgMsg.textContent = ""), 1800);
}

async function pollJob(jobId) {
  if (pollTimer) clearInterval(pollTimer);
  const tick = async () => {
    try {
      const res = await fetch(`${BRIDGE_BASE}/jobs/${jobId}?_=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) return;
      const { job } = await res.json();
      if (!job) return;
      els.statusTitle.textContent =
        job.status === "done"
          ? "✅ Sent to GitHub Actions!"
          : job.status === "error"
          ? "❌ Failed"
          : `🔄 ${job.status}...`;
      els.statusPct.textContent = `${job.progress || 0}%`;
      els.statusFill.style.width = `${job.progress || 0}%`;
      els.statusLogs.textContent = (job.logs || []).join("\n");
      els.statusLogs.scrollTop = els.statusLogs.scrollHeight;

      if (job.status === "done") {
        clearInterval(pollTimer);
        pollTimer = null;
        els.btnSend.disabled = false;
        els.statusLinks.innerHTML = `
          ${job.workflow_url ? `<a href="${job.workflow_url}" target="_blank" rel="noopener">View Actions Run ↗</a>` : ""}
          <a href="https://vikram-bosak.github.io/speed-shorts-studio/" target="_blank" rel="noopener">Open Studio ↗</a>
        `;
      } else if (job.status === "error") {
        clearInterval(pollTimer);
        pollTimer = null;
        els.btnSend.disabled = false;
      }
    } catch {}
  };
  await tick();
  pollTimer = setInterval(tick, 1800);
}

async function sendToBridge() {
  await saveConfig();
  const url = els.videoUrl.value.trim();
  if (!/^https?:\/\//i.test(url)) {
    els.statusBox.classList.remove("hidden");
    els.statusTitle.textContent = "Invalid URL";
    els.statusLogs.textContent = "Open a YouTube video or paste a valid URL.";
    return;
  }

  await checkBridge();
  if (!bridgeOnline) {
    els.statusBox.classList.remove("hidden");
    els.statusTitle.textContent = "Local Bridge Offline";
    els.statusPct.textContent = "0%";
    els.statusFill.style.width = "0%";
    els.statusLogs.textContent =
      "Start local_bridge/start_bridge.bat (Windows) or start_bridge.sh (Mac/Linux) once, then try again!";
    return;
  }

  els.btnSend.disabled = true;
  els.statusBox.classList.remove("hidden");
  els.statusLinks.innerHTML = "";
  els.statusTitle.textContent = "Starting local download...";
  els.statusPct.textContent = "5%";
  els.statusFill.style.width = "5%";
  els.statusLogs.textContent = "Sending job to http://127.0.0.1:8787 ...";

  try {
    const res = await fetch(`${BRIDGE_BASE}/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        repo: els.ghRepo.value.trim() || "Vikram-Bosak/speed-shorts-studio",
        branch: els.ghBranch.value.trim() || "main",
        token: els.ghToken.value.trim(),
        top_n: els.topN.value,
        max_height: Number(els.maxHeight.value || 720),
        style_preset: els.stylePreset.value,
        whisper_model: els.whisperModel.value,
        payoff_text: els.payoffText.value.trim() || "*BRO GOT HUMBLED*",
      }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
    await pollJob(data.job_id);
  } catch (err) {
    els.btnSend.disabled = false;
    els.statusTitle.textContent = "❌ Error";
    els.statusLogs.textContent = err.message;
  }
}

async function init() {
  await loadConfig();
  await checkBridge();
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.url && /^https?:\/\/(www\.)?(youtube\.com|youtu\.be|tiktok\.com|instagram\.com)/i.test(tab.url)) {
      els.videoUrl.value = tab.url;
      updateThumb();
    }
  } catch {}
}

els.videoUrl.addEventListener("input", updateThumb);
els.btnSaveCfg.addEventListener("click", saveConfig);
els.btnSend.addEventListener("click", sendToBridge);

init();
