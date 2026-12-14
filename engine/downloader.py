"""YouTube download and metadata extraction via yt-dlp."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from .config import NODE_BIN, ROOT_DIR


def find_yt_dlp() -> str:
    """Locate yt-dlp inside the active virtualenv or PATH."""
    venv_bin = Path(sys.executable).parent / "yt-dlp"
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which("yt-dlp")
    if not found:
        raise RuntimeError("yt-dlp executable not found.")
    return found


def download_youtube_video(
    url: str,
    dest_dir: Path,
    cookies_path: Path | None = None,
    max_height: int = 1080,
) -> tuple[Path, dict]:
    """Download a YouTube video (MP4) and its info JSON using cookies + Node JS runtime."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    cookies = cookies_path or (ROOT_DIR / "cookies.txt")

    cmd = [
        find_yt_dlp(),
        "--js-runtimes",
        f"node:{NODE_BIN}",
        "--remote-components",
        "ejs:github",
        "-f",
        f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "--merge-output-format",
        "mp4",
        "--write-info-json",
        "-o",
        str(dest_dir / "%(id)s.%(ext)s"),
        url,
    ]
    if cookies.exists():
        cmd[1:1] = ["--cookies", str(cookies)]

    subprocess.run(cmd, check=True)

    info_files = sorted(dest_dir.glob("*.info.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not info_files:
        raise RuntimeError(f"Expected .info.json in {dest_dir} after yt-dlp finished.")

    info_path = info_files[0]
    info = json.loads(info_path.read_text(encoding="utf-8"))
    video_id = info["id"]
    video_path = dest_dir / f"{video_id}.mp4"
    if not video_path.exists():
        candidates = [p for p in dest_dir.glob(f"{video_id}.*") if p.suffix in {".mp4", ".mkv", ".webm"}]
        if not candidates:
            raise RuntimeError(f"Downloaded video file for {video_id} not found.")
        video_path = candidates[0]
    return video_path, info
