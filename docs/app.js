const WORKFLOW_FILE = "generate-shorts.yml";

const els = {
  setupPanel: document.getElementById("setupPanel"),
  btnToggleSetup: document.getElementById("btnToggleSetup"),
  connBadge: document.getElementById("connBadge"),
  ghRepo: document.getElementById("ghRepo"),
  ghBranch: document.getElementById("ghBranch"),
  ghToken: document.getElementById("ghToken"),
  btnVerifyGh: document.getElementById("btnVerifyGh"),
  ghCheckMsg: document.getElementById("ghCheckMsg"),

  youtubeUrl: document.getElementById("youtubeUrl"),
  ytFeedback: document.getElementById("ytFeedback"),
  ytThumbBox: document.getElementById("ytThumbBox"),
  ytThumbImg: document.getElementById("ytThumbImg"),
  ytIdLabel: document.getElementById("ytIdLabel"),

  topN: document.getElementById("topN"),
  topNVal: document.getElementById("topNVal"),
  stylePreset: document.getElementById("stylePreset"),
  whisperModel: document.getElementById("whisperModel"),
  minSec: document.getElementById("minSec"),
  maxSec: document.getElementById("maxSec"),
  payoffText: document.getElementById("payoffText"),

  btnGenerate: document.getElementById("btnGenerate"),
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

  phoneScreen: document.getElementById("phoneScreen"),
  pvStageTag: document.getElementById("pvStageTag"),
  pvSkull: document.getElementById("pvSkull"),
  pvCaption: document.getElementById("pvCaption"),
  pvSubhint: document.getElementById("pvSubhint"),
};

let activePhase = "setup";
let pollTimer = null;
let previewPollTimer = null;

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
  els.ghRepo.value = savedRepo;
  els.ghBranch.value = savedBranch;
  els.ghToken.value = savedToken;
  if (savedRepo && savedToken) {
    els.setupPanel.classList.add("hidden");
  }
}

function saveSettings() {
  localStorage.setItem("sss_repo", els.ghRepo.value.trim());
  localStorage.setItem("sss_branch", els.ghBranch.value.trim() || "main");
  localStorage.setItem("sss_token", els.ghToken.value.trim());
}

function getGhHeaders() {
  const token = els.ghToken.value.trim();
  const headers = { Accept: "application/vnd.github+json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function updatePreview() {
  els.phoneScreen.classList.remove("phase-flash", "phase-payoff");
  els.pvSkull.classList.add("hidden");

  if (activePhase === "setup") {
    els.pvStageTag.textContent = "9:16 Face-Tracked Crop";
    els.pvCaption.textContent = "*KID DOES BACKFLIP*";
    els.pvCaption.style.color = "#00d4ff";
    els.pvSubhint.textContent = "60fps · Glow Captions · Eased Tracking";
  } else if (activePhase === "flash") {
    els.phoneScreen.classList.add("phase-flash");
    els.pvStageTag.textContent = "Color Wash + Vine Boom";
    els.pvCaption.textContent = "*ARE YOU SERIOUS RN?*";
    els.pvCaption.style.color = "#ff2e2e";
    els.pvSubhint.textContent = "Beat-Synced Red/Yellow/Green Opacity Pulse";
  } else {
    els.phoneScreen.classList.add("phase-payoff");
    els.pvSkull.classList.remove("hidden");
    els.pvStageTag.textContent = "0.2x Slow-Mo + Berlin + Shake";
    els.pvCaption.textContent = (els.payoffText.value || "*BRO GOT HUMBLED*").toUpperCase();
    els.pvCaption.style.color = "#ff2e2e";
    els.pvSubhint.textContent = "Oblique Blur + 3x Camera Shake + Boom Drop";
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
    await fetchRecentRuns();
    return true;
  } catch (err) {
    els.connBadge.className = "pill-status offline";
    els.connBadge.textContent = "Connection Error";
    if (!silent) els.ghCheckMsg.textContent = `✗ Error: ${err.message} (Repo/PAT जांचें)`;
    return false;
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
  if (t.includes("FFmpeg rendering")) return 75;
  if (t.includes("transcribing word-level")) return 55;
  if (t.includes("tracking subject")) return 40;
  if (t.includes("Selected ")) return 30;
  if (t.includes("Analyzing audio energy")) return 22;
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
  const candidates = [`previews/${encodeURIComponent(outName)}`, "previews/latest.mp4"];
  for (const relPath of candidates) {
    try {
      const res = await fetch(`${relPath}?_=${Date.now()}`, { method: "HEAD", cache: "no-store" });
      if (res.ok) return `${relPath}?v=${Date.now()}`;
    } catch {}
  }
  return null;
}

async function loadVideoIntoPlayer(mp4Url, outName, titleText, waitForPages = false) {
  if (!mp4Url) return;
  if (previewPollTimer) {
    clearInterval(previewPollTimer);
    previewPollTimer = null;
  }
  setRightPanelMode("player");
  els.playerActions.innerHTML = `<a class="link-mp4" href="${mp4Url}" download="${outName}" target="_blank" rel="noopener">⬇️ Download ${outName}</a>`;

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

  els.playerMeta.textContent = "⏳ ब्राउज़र प्लेयर के लिए वीडियो पब्लिश हो रहा है (10–20s)... डाउनलोड बटन अभी चालू है।";
  let attempts = 0;
  previewPollTimer = setInterval(async () => {
    attempts += 1;
    const readyUrl = await resolvePlayablePreviewUrl(outName);
    if (readyUrl) {
      clearInterval(previewPollTimer);
      previewPollTimer = null;
      setPlayerSrc(readyUrl, "✅ Ready: ");
    } else if (attempts >= 12) {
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
    const mp4Assets = (rel.assets || []).filter((a) => a.name.endsWith(".mp4"));
    return {
      resultJson,
      liveLogs,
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

          relInfo.mp4Assets.slice().reverse().forEach((asset) => {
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
              loadVideoIntoPlayer(asset.browser_download_url, asset.name, titleText);
              els.outputVideoPlayer.play().catch(() => {});
            });
            linkBox.prepend(playBtn);
          });

          if (!autoLoadedLatest && !els.outputVideoPlayer.src) {
            autoLoadedLatest = true;
            const first = relInfo.mp4Assets[0];
            loadVideoIntoPlayer(first.browser_download_url, first.name, titleText);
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
      const isBotOrCookieErr = /not a bot|cookies|sign in/i.test(liveLogs || "");
      const fixTipHtml = isBotOrCookieErr
        ? `<div style="margin-top:10px;padding:10px 12px;border-radius:10px;background:rgba(255,159,10,0.12);border:1px solid rgba(255,159,10,0.4);font-size:12px;line-height:1.6;">
            <strong>⚠️ YouTube Cloud IP Block:</strong> बिना ताज़ा कुकीज़ के YouTube GitHub Actions (Azure IP) को ब्लॉक कर देता है (TikTok, Instagram व Google Drive बिना रुकावट चलते हैं)।<br/>
            • <strong>तरीका 1 (सबसे आसान — बिना Cookies के YouTube):</strong> <a href="https://colab.research.google.com/github/${repo}/blob/main/notebooks/speed_shorts_colab.ipynb" target="_blank" rel="noopener" style="color:#ff9f0a;font-weight:700;">⚡ Free Google Colab में खोलकर चलाएँ ↗</a> (वहाँ YouTube बिना कुकीज़ के 100% डाउनलोड होता है)।<br/>
            • <strong>तरीका 2 (Google Drive / TikTok / Instagram):</strong> Google Drive MP4, TikTok या Instagram लिंक ऊपर डालें।<br/>
            • <strong>तरीका 3 (यहीं GitHub पर YouTube चलाने के लिए):</strong> Chrome <strong>Incognito</strong> टैब में YouTube लॉग-इन कर कुकीज़ एक्सपोर्ट करें, <a href="https://github.com/${repo}/settings/secrets/actions" target="_blank" rel="noopener" style="color:#ff9f0a;font-weight:700;">YOUTUBE_COOKIES Secret अपडेट करें ↗</a>, और तुरंत Incognito बंद कर दें।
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
      renderLogTerminal(liveLogs || "❌ Error occurred. Open GitHub Run link for details.");
      fetchRecentRuns();
      return;
    }

    const assets = relInfo?.mp4Assets || [];
    const titleText = relInfo?.resultJson?.title || "";
    const clipsMeta = (relInfo?.resultJson?.clips || [])
      .map((c) => `<div class="gh-step completed"><span><strong>Clip #${c.index}</strong> (${c.start_sec}s→${c.end_sec}s)</span><span class="hint">${c.duration_sec}s · ${c.captions_count} captions</span></div>`)
      .join("");

    const downloadLinks = assets
      .map((a) => `<a class="link-mp4" href="${a.browser_download_url}" download="${a.name}" target="_blank" rel="noopener">⬇️ ${a.name}</a>`)
      .join("");

    els.activeRunBox.className = "run-box";
    els.activeRunBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>✅ Shorts Ready! (Run #${target.run_number})</strong>
        <span><strong>100%</strong></span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>
      ${titleText ? `<div class="hint" style="margin-top:4px;">वीडियो: <strong>${titleText}</strong></div>` : ""}
      ${clipsMeta ? `<div class="gh-steps">${clipsMeta}</div>` : ""}
      <div id="liveLogBox" class="log-terminal"></div>
      <div class="output-links">
        ${assets[0] ? `<button type="button" id="btnPlayLatest" class="btn btn-primary btn-sm">▶ Player में देखें</button>` : ""}
        ${downloadLinks}
        <a class="link-gh" href="${target.html_url}" target="_blank" rel="noopener">GitHub Run ↗</a>
      </div>
    `;
    renderLogTerminal(liveLogs || "✅ Shorts ready!");
    if (assets[0]) {
      loadVideoIntoPlayer(assets[0].browser_download_url, assets[0].name, titleText, true);
      document.getElementById("btnPlayLatest")?.addEventListener("click", () => {
        loadVideoIntoPlayer(assets[0].browser_download_url, assets[0].name, titleText, true);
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

  const payload = {
    ref: branch,
    inputs: {
      youtube_url: ytUrl,
      top_n: String(els.topN.value),
      min_sec: String(els.minSec.value || "12"),
      max_sec: String(els.maxSec.value || "34"),
      payoff_text: els.payoffText.value.trim() || "*BRO GOT HUMBLED*",
      whisper_model: els.whisperModel.value,
      style_preset: els.stylePreset.value,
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
els.btnVerifyGh.addEventListener("click", () => verifyGithubConnection(false));
els.btnRefreshRuns.addEventListener("click", fetchRecentRuns);
els.btnGenerate.addEventListener("click", triggerGeneration);

els.youtubeUrl.addEventListener("input", () => {
  const raw = els.youtubeUrl.value;
  const vid = extractYoutubeId(raw);
  if (vid) {
    els.ytFeedback.className = "field-hint ok";
    els.ytFeedback.textContent = `✓ YouTube Video ID detected: ${vid}`;
    els.ytThumbImg.src = `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`;
    els.ytIdLabel.textContent = `YouTube ID: ${vid}`;
    els.ytThumbBox.classList.remove("hidden");
  } else if (isSocialOrDirectUrl(raw)) {
    els.ytFeedback.className = "field-hint ok";
    els.ytFeedback.textContent = `✓ ${detectPlatformLabel(raw)} detected`;
    els.ytThumbBox.classList.add("hidden");
  } else {
    els.ytFeedback.className = "field-hint";
    els.ytFeedback.textContent = "YouTube, TikTok, Instagram, Google Drive (Anyone with link), या Direct .mp4 दें";
    els.ytThumbBox.classList.add("hidden");
  }
});

els.topN.addEventListener("input", () => {
  els.topNVal.textContent = els.topN.value;
});
els.payoffText.addEventListener("input", updatePreview);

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
updatePreview();
if (els.ghRepo.value && els.ghToken.value) {
  verifyGithubConnection(true);
}
