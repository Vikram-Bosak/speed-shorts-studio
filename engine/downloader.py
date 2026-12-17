"""YouTube download & 2-stage long-video section fetching via yt-dlp with PO-Token & cookie-less fallbacks."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable

from .config import NODE_BIN, ROOT_DIR

_COOKIES_INVALIDATED = False


def find_yt_dlp() -> str:
    """Locate yt-dlp inside the active virtualenv or PATH."""
    venv_bin = Path(sys.executable).parent / "yt-dlp"
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which("yt-dlp")
    if not found:
        raise RuntimeError("yt-dlp executable not found.")
    return found


def _base_yt_dlp_args(
    cookies_path: Path | None = None,
    *,
    use_cookies: bool = True,
    extra_args: list[str] | None = None,
) -> list[str]:
    cookies = cookies_path or (ROOT_DIR / "cookies.txt")
    cmd = [
        find_yt_dlp(),
        "--js-runtimes",
        f"node:{NODE_BIN}",
        "--remote-components",
        "ejs:github",
    ]
    if use_cookies and not _COOKIES_INVALIDATED and cookies.exists():
        cmd.extend(["--cookies", str(cookies)])
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def _run_ytdlp_with_fallbacks(
    build_tail_args: Callable[[], list[str]],
    *,
    cookies_path: Path | None = None,
    label: str = "yt-dlp",
    log_fn: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run yt-dlp trying cookies (if valid), then cookie-less PO-Token & alternate clients."""
    global _COOKIES_INVALIDATED
    cookies = cookies_path or (ROOT_DIR / "cookies.txt")
    has_usable_cookies = bool(cookies.exists() and not _COOKIES_INVALIDATED)

    strategies: list[tuple[str, bool, list[str] | None]] = []
    if has_usable_cookies:
        strategies.append(("with cookies", True, None))
    strategies.extend(
        [
            ("cookie-less + PO-Token", False, None),
            (
                "tv + web_safari + mweb clients",
                False,
                ["--extractor-args", "youtube:player_client=tv,web_safari,mweb"],
            ),
            (
                "android_vr + ios clients",
                False,
                ["--extractor-args", "youtube:player_client=android_vr,ios"],
            ),
        ]
    )

    errors: list[str] = []
    for idx, (strat_name, use_cookies, extra_args) in enumerate(strategies, start=1):
        cmd = [*_base_yt_dlp_args(cookies, use_cookies=use_cookies, extra_args=extra_args), *build_tail_args()]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            if idx > 1 and log_fn:
                log_fn(f"{label} succeeded via fallback ({strat_name})")
            return proc

        err_txt = (proc.stderr or proc.stdout or "").strip()
        low = err_txt.lower()
        if use_cookies and (
            "no longer valid" in low
            or "sign in to confirm" in low
            or "cookies" in low
            or "bot" in low
        ):
            _COOKIES_INVALIDATED = True
            if log_fn:
                log_fn(f"YouTube cookies expired/rejected; switching to cookie-less mode ({label})...")

        last_lines = [ln.strip() for ln in err_txt.splitlines() if ln.strip()][-3:]
        errors.append(f"[{strat_name}] " + " | ".join(last_lines))

    raise RuntimeError(f"{label} failed across all strategies:\n" + "\n".join(errors))


def fetch_youtube_info(
    url: str,
    dest_dir: Path,
    cookies_path: Path | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> dict:
    """Fetch full YouTube metadata JSON (duration, title, heatmap, chapters) without media."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    proc = _run_ytdlp_with_fallbacks(
        lambda: ["--no-warnings", "--dump-single-json", url],
        cookies_path=cookies_path,
        label="yt-dlp metadata",
        log_fn=log_fn,
    )
    info = json.loads(proc.stdout)
    vid = info.get("id", "youtube_video")
    (dest_dir / f"{vid}.info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def download_audio_only(
    url: str,
    dest_dir: Path,
    video_id: str,
    cookies_path: Path | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> Path:
    """Download lightweight audio-only stream for fast viral scanning on long VODs."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(dest_dir / f"{video_id}_audio.%(ext)s")
    _run_ytdlp_with_fallbacks(
        lambda: ["-f", "ba[ext=m4a]/ba/b", "-o", out_tpl, url],
        cookies_path=cookies_path,
        label="yt-dlp audio scan",
        log_fn=log_fn,
    )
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
    log_fn: Callable[[str], None] | None = None,
) -> Path:
    """Download ONLY [start_sec, end_sec] in 1080p MP4 using yt-dlp --download-sections."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{section_name}.mp4"
    if out_path.exists():
        out_path.unlink()

    _run_ytdlp_with_fallbacks(
        lambda: [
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
        ],
        cookies_path=cookies_path,
        label=f"yt-dlp section {section_name}",
        log_fn=log_fn,
    )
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
    log_fn: Callable[[str], None] | None = None,
) -> tuple[Path, dict]:
    """Download full YouTube MP4 and info JSON (best for shorter videos <= 8 min)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    _run_ytdlp_with_fallbacks(
        lambda: [
            "-f",
            f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "--write-info-json",
            "-o",
            str(dest_dir / "%(id)s.%(ext)s"),
            url,
        ],
        cookies_path=cookies_path,
        label="yt-dlp video download",
        log_fn=log_fn,
    )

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


def _probe_duration_sec(video_path: Path) -> float:
    """Return video duration in seconds via ffprobe (0.0 on failure)."""
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return float((proc.stdout or "").strip() or 0.0)
    except Exception:
        return 0.0


def download_direct_or_gdrive_video(
    url: str,
    dest_dir: Path,
    log_fn: Callable[[str], None] | None = None,
) -> tuple[Path, dict]:
    """Download a source video directly from Google Drive (via gdown) or direct HTTP MP4 URL."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    out_path = dest_dir / f"source_{digest}.mp4"
    if out_path.exists():
        out_path.unlink()

    low = url.lower()
    if "drive.google.com" in low or "docs.google.com" in low:
        import gdown  # type: ignore

        if log_fn:
            log_fn(f"Downloading source video from Google Drive: {url}")
        downloaded = gdown.download(url, str(out_path), quiet=False, fuzzy=True)
        if not downloaded or not Path(downloaded).exists():
            raise RuntimeError(
                "Google Drive download failed — सुनिश्चित करें कि फाइल 'Anyone with the link' (Viewer) पर शेयर की गई है।"
            )
        final_path = Path(downloaded)
    else:
        if log_fn:
            log_fn(f"Downloading direct video URL: {url}")
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype.startswith("text/html"):
                raise RuntimeError(f"URL returned HTML instead of a video file ({ctype}).")
            with out_path.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
        final_path = out_path

    if not final_path.exists() or final_path.stat().st_size < 50_000:
        raise RuntimeError("Downloaded direct source file is missing or too small.")

    m = re.search(r"/d/([a-zA-Z0-9_-]{10,})", url)
    vid = m.group(1)[:12] if m else f"src_{digest}"
    dur = _probe_duration_sec(final_path)
    return final_path, {
        "id": vid,
        "title": final_path.stem,
        "duration": dur,
    }
