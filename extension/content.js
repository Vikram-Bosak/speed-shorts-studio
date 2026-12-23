// Content script bridge: lets Speed Shorts Studio webpage talk directly
// to the standalone Chrome Extension (no Bridge server, no copy-paste!).

(function () {
  const announce = () => {
    window.postMessage(
      { source: "SSS_EXT", type: "SSS_EXT_READY", version: "2.0.0" },
      "*"
    );
  };

  announce();
  setTimeout(announce, 800);

  window.addEventListener("message", (event) => {
    if (event.source !== window) return;
    const data = event.data;
    if (!data || data.source !== "SSS_PAGE") return;

    if (data.type === "SSS_EXT_PING") {
      chrome.runtime.sendMessage({ type: "PING" }, (resp) => {
        if (chrome.runtime.lastError || !resp?.ok) return;
        announce();
      });
      return;
    }

    if (data.type === "SSS_EXT_SYNC_COOKIES") {
      chrome.runtime.sendMessage(
        {
          type: "SYNC_YOUTUBE_COOKIES",
          repo: data.repo || "",
          token: data.token || "",
          openTab: Boolean(data.openTab),
          focusTab: Boolean(data.focusTab),
          autoCloseTab: Boolean(data.autoCloseTab),
        },
        (resp) => {
          const err = chrome.runtime.lastError;
          window.postMessage(
            {
              source: "SSS_EXT",
              type: "SSS_EXT_SYNC_RESULT",
              reqId: data.reqId,
              payload: err ? { ok: false, error: err.message } : resp,
            },
            "*"
          );
        }
      );
    }
  });
})();
