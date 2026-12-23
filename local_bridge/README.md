# Speed Shorts Local Bridge + Chrome Extension (0-Cookie Solution)

Use your **home IP** to download YouTube videos without ever copying `YOUTUBE_COOKIES` again!
Everything installs **once**.

## One-Time Setup (2 Minutes)

### 1. Start the Local Bridge on your PC
- **Windows:** Double-click `local_bridge/start_bridge.bat`
  *(Tip: press `Win + R` → `shell:startup` and paste a shortcut to `start_bridge.bat` so it auto-starts with Windows!)*
- **Linux / macOS:**
  ```bash
  chmod +x local_bridge/start_bridge.sh
  ./local_bridge/start_bridge.sh
  ```
- Optional: create `local_bridge/.env` with:
  ```env
  GITHUB_TOKEN=ghp_your_token_here
  SSS_DEFAULT_REPO=Vikram-Bosak/speed-shorts-studio
  ```
  *(If you leave `.env` empty, the Chrome Extension / Studio sends your saved PAT directly to `127.0.0.1:8787`.)*

### 2. Install the Chrome Extension (One-Time)
1. Open `chrome://extensions/` in Chrome.
2. Turn **ON** **Developer mode** (top-right).
3. Click **Load unpacked** → select the `extension/` folder inside this repo.
4. Pin **Speed Shorts Sender** to your Chrome toolbar!

## Daily Usage
- Open any YouTube video → click the **Speed Shorts Sender** icon → hit **🚀 Download (0 Cookies) & Edit in Cloud**.
- OR open **Speed Shorts Studio** (`docs/index.html`) — when Local Bridge is running, it shows `🏠 Bridge Online` and automatically uses **0-Cookie Home PC Download**!
- Temporary `src-*` GitHub Releases are **auto-deleted** right after your Shorts finish rendering.
