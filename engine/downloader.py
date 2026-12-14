"""YouTube download & 2-stage long-video section fetching via yt-dlp."""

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


def _base_yt_dlp_args(cookies_path: Path | None = None) -> list[str]:
    cookies = cookies_path or (ROOT_DIR / "cookies.txt")
    cmd = [
        find_yt_dlp(),
        "--js-runtimes",
        f"node:{NODE_BIN}",
        "--remote-components",
        "ejs:github",
    ]
    if cookies.exists():
        cmd.extend(["--cookies", str(cookies)])
    return cmd


def fetch_youtube_info(url: str, dest_dir: Path, cookies_path: Path | None = None) -> dict:
    """Fetch full YouTube metadata JSON (duration, title, heatmap, chapters) without media."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        *_base_yt_dlp_args(cookies_path),
        "--dump-single-json",
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"yt-dlp metadata failed (exit {proc.returncode}):\n{err}")
    info = json.loads(proc.stdout)
    vid = info.get("id", "youtube_video")
    (dest_dir / f"{vid}.info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def download_audio_only(
    url: str,
    dest_dir: Path,
    video_id: str,
    cookies_path: Path | None = None,
) -> Path:
    """Download lightweight audio-only stream for fast viral scanning on long VODs."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(dest_dir / f"{video_id}_audio.%(ext)s")
    cmd = [
        *_base_yt_dlp_args(cookies_path),
        "-f",
        "ba[ext=m4a]/ba/b",
        "-o",
        out_tpl,
        url,
    ]
    subprocess.run(cmd, check=True)
    matches = sorted(dest_dir.glob(f"{video_id}_audio.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not matches:
        raise RuntimeError(f"Audio download failed for {video_id}")
    return matches[0]


def download_youtube_section(
    url: str,
    dest_dir: Path,
    section_name: str,
    start_sec: float,
    end_sec: float,
    cookies_path: Path | None = None,
    max_height: int = 1080,
) -> Path:
    """Download ONLY [start_sec, end_sec] in 1080p MP4 using yt-dlp --download-sections."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{section_name}.mp4"
    if out_path.exists():
        out_path.unlink()

    cmd = [
        *_base_yt_dlp_args(cookies_path),
        "-f",
        f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "--download-sections",
        f"*{start_sec:.2f}-{end_sec:.2f}",
        "--force-keyframes-at-cuts",
        "--merge-output-format",
        "mp4",
        "-o",
        str(dest_dir / f"{section_name}.%(ext)s"),
        url,
    ]
    subprocess.run(cmd, check=True)
    if out_path.exists():
        return out_path
    candidates = [p for p in dest_dir.glob(f"{section_name}.*") if p.suffix in {".mp4", ".mkv", ".webm"}]
    if not candidates:
        raise RuntimeError(f"Section download not found for {section_name}")
    return candidates[0]


def download_youtube_video(
    url: str,
    dest_dir: Path,
    cookies_path: Path | None = None,
    max_height: int = 1080,
) -> tuple[Path, dict]:
    """Download full YouTube MP4 and info JSON (best for shorter videos <= 8 min)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        *_base_yt_dlp_args(cookies_path),
        "-f",
        f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "--merge-output-format",
        "mp4",
        "--write-info-json",
        "-o",
        str(dest_dir / "%(id)s.%(ext)s"),
        url,
    ]
    subprocess.run(cmd, check=True)

    info_files = sorted(dest_dir.glob("*.info.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not info_files:
        raise RuntimeError(f"Expected .info.json in {dest_dir} after yt-dlp finished.")

    info = json.loads(info_files[0].read_text(encoding="utf-8"))
    video_id = info["id"]
    video_path = dest_dir / f"{video_id}.mp4"
    if not video_path.exists():
        candidates = [p for p in dest_dir.glob(f"{video_id}.*") if p.suffix in {".mp4", ".mkv", ".webm"}]
        if not candidates:
            raise RuntimeError(f"Downloaded video file for {video_id} not found.")
        video_path = candidates[0]
    return video_path, info
