const els = {
  statusBadge: document.getElementById("statusBadge"),
  btnSyncNow: document.getElementById("btnSyncNow"),
  btnOpenYtAndSync: document.getElementById("btnOpenYtAndSync"),
  resultBox: document.getElementById("resultBox"),
  cfgDetails: document.getElementById("cfgDetails"),
  ghRepo: document.getElementById("ghRepo"),
  ghToken: document.getElementById("ghToken"),
  btnSaveCfg: document.getElementById("btnSaveCfg"),
  cfgMsg: document.getElementById("cfgMsg"),
};

function showResult(mode, html) {
  els.resultBox.className = `result-box ${mode}`;
  els.resultBox.innerHTML = html;
}

async function loadSettings() {
  const data = await chrome.storage.local.get(["sss_repo", "sss_token", "sss_last_sync"]);
  if (data.sss_repo) els.ghRepo.value = data.sss_repo;
  if (data.sss_token) {
    els.ghToken.value = data.sss_token;
    els.statusBadge.className = "pill on";
    els.statusBadge.textContent = "Ready";
  } else {
    els.statusBadge.className = "pill off";
    els.statusBadge.textContent = "Set PAT";
    els.cfgDetails.open = true;
  }
  if (data.sss_last_sync?.updatedAt) {
    const dt = new Date(data.sss_last_sync.updatedAt).toLocaleString();
    showResult("ok", `✅ Last synced: <strong>${dt}</strong> (${data.sss_last_sync.count} cookies)`);
  }
}

async function saveSettings() {
  const repo = els.ghRepo.value.trim() || "Vikram-Bosak/speed-shorts-studio";
  const token = els.ghToken.value.trim();
  await chrome.storage.local.set({ sss_repo: repo, sss_token: token });
  els.cfgMsg.textContent = "✓ Saved!";
  els.statusBadge.className = token ? "pill on" : "pill off";
  els.statusBadge.textContent = token ? "Ready" : "Set PAT";
  setTimeout(() => (els.cfgMsg.textContent = ""), 1800);
}

async function runSync(openTab) {
  await saveSettings();
  const repo = els.ghRepo.value.trim() || "Vikram-Bosak/speed-shorts-studio";
  const token = els.ghToken.value.trim();
  if (!token) {
    els.cfgDetails.open = true;
    showResult("err", "पहले नीचे <strong>One-Time Settings</strong> में अपना GitHub PAT सेव करें (या Shorts Studio खोलें, वहाँ से ऑटो-सिंक हो जाएगा)।");
    return;
  }

  els.btnSyncNow.disabled = true;
  els.btnOpenYtAndSync.disabled = true;
  showResult("", openTab ? "🌐 YouTube खोलकर ताज़ा cookies लोड हो रही हैं..." : "🔐 YouTube cookies पढ़कर encrypt & save हो रही हैं...");

  chrome.runtime.sendMessage(
    { type: "SYNC_YOUTUBE_COOKIES", repo, token, openTab, focusTab: false },
    (resp) => {
      els.btnSyncNow.disabled = false;
      els.btnOpenYtAndSync.disabled = false;
      if (chrome.runtime.lastError) {
        showResult("err", `❌ Error: ${chrome.runtime.lastError.message}`);
        return;
      }
      if (!resp?.ok) {
        showResult("err", `❌ ${resp?.error || "Sync failed"}`);
        return;
      }
      const authNote = resp.hasAuth
        ? "Logged-in session detected ✅"
        : "Guest cookies synced (लॉगिन करें तो और बेहतर चलेगा)";
      showResult(
        "ok",
        `✅ <strong>${resp.count} cookies</strong> GitHub Secret में सेव हो गईं!<br/>${authNote}<br/>अब Shorts Studio में सीधे <strong>Start</strong> दबाएँ।`
      );
    }
  );
}

els.btnSaveCfg.addEventListener("click", saveSettings);
els.btnSyncNow.addEventListener("click", () => runSync(false));
els.btnOpenYtAndSync.addEventListener("click", () => runSync(true));

loadSettings();
