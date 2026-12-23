"""Zero-cookie Local Bridge for Speed Shorts Studio & Chrome Extension.

Runs on http://127.0.0.1:8787 (localhost only).
Downloads YouTube videos from your home IP via yt-dlp (no cookies needed!),
uploads source.mp4 + source.info.json (heatmap) to a temporary GitHub Release,
and dispatches generate-shorts.yml so GitHub Actions renders 9:16 60fps Shorts.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.getenv("SSS_BRIDGE_PORT", "8787"))
WORKFLOW_FILE = "generate-shorts.yml"
BRIDGE_DIR = Path(__file__).resolve().parent
TMP_DIR = BRIDGE_DIR / "tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)

_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()


def _load_dotenv() -> None:
    env_file = BRIDGE_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _find_yt_dlp() -> str | None:
    venv_bin = Path(sys.executable).parent / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    if venv_bin.exists():
        return str(venv_bin)
    return shutil.which("yt-dlp")


def _update_job(job_id: str, **fields) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        log_msg = fields.pop("log", None)
        job.update(fields)
        job["updated_at"] = datetime.now(timezone.utc).isoformat()
        if log_msg:
            stamp = datetime.now().strftime("%H:%M:%S")
            job["logs"].append(f"[{stamp}] {log_msg}")
            if len(job["logs"]) > 80:
                del job["logs"][:-80]
            print(f"[{job_id[:8]}] {log_msg}", flush=True)


def _gh_json_request(method: str, url: str, token: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "speed-shorts-local-bridge",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body) if body.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API {method} HTTP {exc.code}: {err_body[:240]}") from exc


def _upload_release_asset(upload_url_tpl: str, file_path: Path, asset_name: str, content_type: str, token: str) -> None:
    base_url = upload_url_tpl.split("{", 1)[0]
    full_url = f"{base_url}?name={urllib.parse.quote(asset_name)}"
    parsed = urllib.parse.urlparse(full_url)
    file_size = file_path.stat().st_size

    conn = http.client.HTTPSConnection(parsed.netloc, timeout=300)
    try:
        path_with_q = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        conn.putrequest("POST", path_with_q)
        conn.putheader("Authorization", f"Bearer {token}")
        conn.putheader("Accept", "application/vnd.github+json")
        conn.putheader("Content-Type", content_type)
        conn.putheader("Content-Length", str(file_size))
        conn.putheader("User-Agent", "speed-shorts-local-bridge")
        conn.endheaders()

        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                conn.send(chunk)

        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        if resp.status not in (200, 201):
            raise RuntimeError(f"Upload failed ({asset_name}) HTTP {resp.status}: {body[:220]}")
    finally:
        conn.close()


def _extract_yt_id(url: str) -> str:
    for pat in (
        r"[?&]v=([A-Za-z0-9_-]{11})",
        r"youtu\.be/([A-Za-z0-9_-]{11})",
        r"youtube\.com/shorts/([A-Za-z0-9_-]{11})",
        r"youtube\.com/live/([A-Za-z0-9_-]{11})",
    ):
        m = re.search(pat, url or "")
        if m:
            return m.group(1)
    return uuid.uuid4().hex[:8]


def _run_bridge_job(job_id: str, cfg: dict) -> None:
    url = str(cfg.get("url", "")).strip()
    repo = str(cfg.get("repo") or os.getenv("SSS_DEFAULT_REPO") or "Vikram-Bosak/speed-shorts-studio").strip()
    branch = str(cfg.get("branch") or "main").strip()
    token = str(cfg.get("token") or os.getenv("GITHUB_TOKEN") or "").strip()
    max_height = int(cfg.get("max_height") or 720)
    keep_local = bool(cfg.get("keep_local", False))

    if not url.startswith(("http://", "https://")):
        _update_job(job_id, status="error", error="Invalid video URL.", log="Invalid video URL.")
        return
    if not token:
        _update_job(
            job_id,
            status="error",
            error="GitHub PAT missing — set it in Chrome Extension / Studio or local_bridge/.env",
            log="Missing GitHub PAT.",
        )
        return

    yt_dlp = _find_yt_dlp()
    if not yt_dlp:
        _update_job(
            job_id,
            status="error",
            error="yt-dlp not found. Run: pip install -r local_bridge/requirements.txt",
            log="yt-dlp executable missing.",
        )
        return

    job_dir = TMP_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    vid_id = _extract_yt_id(url)

    try:
        # 1. Download locally from home IP (ZERO cookies needed!)
        _update_job(job_id, status="downloading", progress=15, log=f"Downloading locally (max {max_height}p, 0 cookies): {url}")
        out_tpl = str(job_dir / "source.%(ext)s")
        cmd = [
            yt_dlp,
            "--no-playlist",
            "--no-warnings",
            "--newline",
            "-f",
            f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
            "--merge-output-format",
            "mp4",
            "--write-info-json",
            "-o",
            out_tpl,
            url,
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        last_pct_logged = -1
        tail_lines: list[str] = []
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            tail_lines.append(line)
            if len(tail_lines) > 12:
                del tail_lines[0]
            pm = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
            if pm:
                pct = float(pm.group(1))
                mapped = 15 + int(pct * 0.40)
                if int(pct // 20) != last_pct_logged or pct >= 99.9:
                    last_pct_logged = int(pct // 20)
                    _update_job(job_id, progress=mapped, log=line[:140])
            elif "[Merger]" in line or "Destination:" in line:
                _update_job(job_id, log=line[:140])
        proc.wait()
        if proc.returncode != 0:
            raise RuntimeError("yt-dlp failed: " + " | ".join(tail_lines[-3:]))

        mp4_candidates = [p for p in job_dir.glob("source.*") if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}]
        if not mp4_candidates:
            raise RuntimeError("Downloaded video file not found in local temp directory.")
        video_file = mp4_candidates[0]
        info_file = job_dir / "source.info.json"
        size_mb = video_file.stat().st_size / (1024 * 1024)
        _update_job(job_id, progress=58, log=f"Downloaded {video_file.name} ({size_mb:.1f} MB)")

        # 2. Create temporary GitHub Release `src-<ts>-<id>`
        tag = f"src-{int(time.time())}-{vid_id}"
        _update_job(job_id, status="uploading", progress=62, release_tag=tag, log=f"Creating GitHub release {tag}...")
        rel = _gh_json_request(
            "POST",
            f"https://api.github.com/repos/{repo}/releases",
            token,
            {
                "tag_name": tag,
                "target_commitish": branch,
                "name": f"Bridge Source {vid_id}",
                "body": f"Temporary 0-cookie source uploaded by Local Bridge for {url}\nAuto-deleted after workflow completes.",
                "prerelease": True,
                "draft": False,
            },
        )
        upload_url = rel["upload_url"]

        _update_job(job_id, progress=68, log=f"Uploading {video_file.name} ({size_mb:.1f} MB) to GitHub...")
        _upload_release_asset(upload_url, video_file, video_file.name, "video/mp4", token)

        if info_file.exists():
            _update_job(job_id, progress=85, log="Uploading source.info.json (heatmap + metadata)...")
            _upload_release_asset(upload_url, info_file, "source.info.json", "application/json", token)

        # 3. Dispatch GitHub Actions workflow using `source_release_tag`
        _update_job(job_id, status="dispatching", progress=92, log="Triggering GitHub Actions 60fps Shorts render...")
        inputs = {
            "youtube_url": url,
            "source_release_tag": tag,
            "top_n": str(cfg.get("top_n") or "2"),
            "min_sec": str(cfg.get("min_sec") or "14"),
            "max_sec": str(cfg.get("max_sec") or "30"),
            "payoff_text": str(cfg.get("payoff_text") or "*BRO GOT HUMBLED*"),
            "whisper_model": str(cfg.get("whisper_model") or "base.en"),
            "style_preset": str(cfg.get("style_preset") or "speed_hype"),
        }
        _gh_json_request(
            "POST",
            f"https://api.github.com/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/dispatches",
            token,
            {"ref": branch, "inputs": inputs},
        )

        actions_url = f"https://github.com/{repo}/actions/workflows/{WORKFLOW_FILE}"
        _update_job(
            job_id,
            status="done",
            progress=100,
            workflow_url=actions_url,
            release_tag=tag,
            log=f"✅ Done! GitHub Actions started with 0-cookie source tag: {tag}",
        )
    except Exception as exc:
        _update_job(job_id, status="error", error=str(exc), log=f"❌ Error: {exc}")
    finally:
        if not keep_local and job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)


class BridgeHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean (we print job logs explicitly)

    def _send_cors(self) -> None:
        origin = self.headers.get("Origin") or "*"
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send_json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self._send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        if path in ("", "/health"):
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": "speed-shorts-bridge",
                    "version": "1.0.0",
                    "yt_dlp": bool(_find_yt_dlp()),
                    "ffmpeg": bool(shutil.which("ffmpeg")),
                    "has_env_token": bool(os.getenv("GITHUB_TOKEN", "").strip()),
                },
            )
            return

        if path == "/jobs":
            with _JOBS_LOCK:
                items = list(_JOBS.values())[-15:][::-1]
            self._send_json(200, {"ok": True, "jobs": items})
            return

        if path.startswith("/jobs/"):
            jid = path.split("/", 2)[2]
            with _JOBS_LOCK:
                job = _JOBS.get(jid)
            if not job:
                self._send_json(404, {"ok": False, "error": "Job not found"})
                return
            self._send_json(200, {"ok": True, "job": job})
            return

        self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        if path != "/jobs":
            self._send_json(404, {"ok": False, "error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            cfg = json.loads(body)
        except Exception:
            self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
            return

        job_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with _JOBS_LOCK:
            _JOBS[job_id] = {
                "job_id": job_id,
                "url": cfg.get("url", ""),
                "status": "queued",
                "progress": 5,
                "release_tag": "",
                "workflow_url": "",
                "error": "",
                "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Job queued"],
                "created_at": now,
                "updated_at": now,
            }

        t = threading.Thread(target=_run_bridge_job, args=(job_id, cfg), daemon=True)
        t.start()
        self._send_json(202, {"ok": True, "job_id": job_id})


def main() -> None:
    _load_dotenv()
    print(f"======================================================")
    print(f"  Speed Shorts Local Bridge (0-Cookie Home Downloader)")
    print(f"  Listening on http://{HOST}:{PORT}")
    print(f"  yt-dlp: {'OK (' + (_find_yt_dlp() or '') + ')' if _find_yt_dlp() else 'MISSING'}")
    print(f"  ffmpeg: {'OK' if shutil.which('ffmpeg') else 'MISSING (optional for MP4 merge)'}")
    print(f"======================================================")
    server = ThreadingHTTPServer((HOST, PORT), BridgeHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBridge stopped.")


if __name__ == "__main__":
    main()
