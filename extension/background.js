// Standalone MV3 Service Worker: reads YouTube cookies from Chrome,
// encrypts them locally with NaCl sealed-box, and saves to GitHub Secret YOUTUBE_COOKIES.

self.window = self;
importScripts("gh-sealed-box.js");

const DEFAULT_REPO = "Vikram-Bosak/speed-shorts-studio";

function cookiesToNetscape(cookies) {
  const lines = [
    "# Netscape HTTP Cookie File",
    "# Auto-synced by Speed Shorts Cookie Sync Extension",
    "",
  ];
  const seen = new Set();
  for (const c of cookies) {
    const rawDomain = String(c.domain || "").trim();
    const name = String(c.name || "").replace(/[\r\n\t]/g, "");
    const value = String(c.value || "").replace(/[\r\n\t]/g, "");
    const path = String(c.path || "/").replace(/[\r\n\t]/g, "");
    if (!rawDomain || !name) continue;
    const dedupKey = `${rawDomain}|${path}|${name}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);

    const domain = c.hostOnly ? rawDomain : rawDomain.startsWith(".") ? rawDomain : `.${rawDomain}`;
    const includeSubdomains = domain.startsWith(".") ? "TRUE" : "FALSE";
    const secure = c.secure ? "TRUE" : "FALSE";
    const expiry = c.session || !c.expirationDate ? "0" : String(Math.floor(c.expirationDate));
    lines.push([domain, includeSubdomains, path, secure, expiry, name, value].join("\t"));
  }
  return lines.join("\n") + "\n";
}

async function getYoutubeCookies(preferredStoreId) {
  const queryBase = preferredStoreId ? { storeId: preferredStoreId } : {};
  let ytCookies = await chrome.cookies.getAll({ domain: "youtube.com", ...queryBase });

  // Also grab key YouTube/Google auth cookies if needed so yt-dlp recognizes logged-in session
  const keepGoogleNames = new Set([
    "SID",
    "HSID",
    "SSID",
    "APISID",
    "SAPISID",
    "__Secure-1PSID",
    "__Secure-3PSID",
    "__Secure-1PAPISID",
    "__Secure-3PAPISID",
    "__Secure-1PSIDTS",
    "__Secure-3PSIDTS",
    "__Secure-1PSIDCC",
    "__Secure-3PSIDCC",
    "LOGIN_INFO",
    "NID",
  ]);
  let googleCookies = [];
  try {
    const allG = await chrome.cookies.getAll({ domain: "google.com", ...queryBase });
    googleCookies = allG.filter((c) => keepGoogleNames.has(c.name));
  } catch {}

  const merged = [...ytCookies, ...googleCookies];
  const hasAuth = merged.some((c) =>
    ["SAPISID", "__Secure-1PSID", "__Secure-3PSID", "LOGIN_INFO", "SID"].includes(c.name)
  );
  return { cookies: merged, count: merged.length, hasAuth, ytCount: ytCookies.length };
}

async function waitForTabComplete(tabId, timeoutMs = 15000) {
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      chrome.tabs.onUpdated.removeListener(onUpdate);
      clearTimeout(timer);
      resolve();
    };
    const onUpdate = (id, info) => {
      if (id === tabId && info.status === "complete") {
        setTimeout(finish, 1200); // allow YouTube session cookies to settle
      }
    };
    const timer = setTimeout(finish, timeoutMs);
    chrome.tabs.onUpdated.addListener(onUpdate);
  });
}

async function saveSecretToGithub(repo, token, cookiesTxt) {
  if (!repo || !token) {
    throw new Error("GitHub Repo और PAT सेटिंग्स में सेव करें।");
  }
  const headers = {
    Accept: "application/vnd.github+json",
    Authorization: `Bearer ${token}`,
  };
  const pkRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/public-key`, {
    headers,
    cache: "no-store",
  });
  if (!pkRes.ok) {
    throw new Error(`Public key error HTTP ${pkRes.status} (PAT/Repo जांचें)`);
  }
  const pkData = await pkRes.json();
  const encryptedValue = self.ghSealSecret(pkData.key, cookiesTxt);

  const putRes = await fetch(`https://api.github.com/repos/${repo}/actions/secrets/YOUTUBE_COOKIES`, {
    method: "PUT",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({
      encrypted_value: encryptedValue,
      key_id: pkData.key_id,
    }),
  });
  if (!putRes.ok) {
    const txt = await putRes.text().catch(() => "");
    throw new Error(`Secret save failed HTTP ${putRes.status}: ${txt.slice(0, 120)}`);
  }
}

async function handleSyncCookies(msg) {
  const stored = await chrome.storage.local.get(["sss_repo", "sss_token"]);
  const repo = String(msg.repo || stored.sss_repo || DEFAULT_REPO).trim();
  const token = String(msg.token || stored.sss_token || "").trim();

  // Save latest repo/token if passed from Studio so popup stays in sync
  if (msg.repo || msg.token) {
    await chrome.storage.local.set({
      ...(msg.repo ? { sss_repo: repo } : {}),
      ...(msg.token ? { sss_token: token } : {}),
    });
  }

  let openedTabId = null;
  let shouldCloseTab = false;
  if (msg.openTab) {
    const tab = await chrome.tabs.create({ url: "https://www.youtube.com/", active: Boolean(msg.focusTab) });
    openedTabId = tab.id;
    shouldCloseTab = Boolean(msg.autoCloseTab);
    await waitForTabComplete(tab.id, 15000);
  }

  let cookieInfo = await getYoutubeCookies(msg.storeId);
  // If user has incognito/normal empty, check all cookie stores
  if (cookieInfo.count < 3) {
    const stores = await chrome.cookies.getAllCookieStores();
    for (const s of stores) {
      const candidate = await getYoutubeCookies(s.id);
      if (candidate.count > cookieInfo.count) {
        cookieInfo = candidate;
      }
    }
  }

  if (shouldCloseTab && openedTabId !== null) {
    chrome.tabs.remove(openedTabId).catch(() => {});
  }

  if (cookieInfo.count < 3) {
    throw new Error("YouTube cookies नहीं मिलीं — पहले Chrome में YouTube खोलकर लॉगिन करें।");
  }

  const netscapeTxt = cookiesToNetscape(cookieInfo.cookies);
  await saveSecretToGithub(repo, token, netscapeTxt);

  const result = {
    ok: true,
    count: cookieInfo.count,
    ytCount: cookieInfo.ytCount,
    hasAuth: cookieInfo.hasAuth,
    updatedAt: new Date().toISOString(),
    repo,
    openedTabId,
  };
  await chrome.storage.local.set({ sss_last_sync: result });
  return result;
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (msg.type === "PING") {
    sendResponse({ ok: true, version: "2.0.0", name: "Speed Shorts Cookie Sync" });
    return false;
  }

  if (msg.type === "SYNC_YOUTUBE_COOKIES") {
    handleSyncCookies(msg)
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: err.message || String(err) }));
    return true; // async response
  }

  return false;
});
