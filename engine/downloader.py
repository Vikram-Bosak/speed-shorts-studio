"""YouTube download & 2-stage long-video section fetching via yt-dlp with PO-Token & cookie-less fallbacks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable

from .config import NODE_BIN, ROOT_DIR

_COOKIES_INVALIDATED = False
_ACTIVE_PROXY: str | None = None
_ACTIVE_PROXY_LABEL: str = ""


def find_yt_dlp() -> str:
    """Locate yt-dlp inside the active virtualenv or PATH."""
    venv_bin = Path(sys.executable).parent / "yt-dlp"
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which("yt-dlp")
    if not found:
        raise RuntimeError("yt-dlp executable not found.")
    return found


def _prepare_clean_cookie_copy(cookies_path: Path | None) -> Path | None:
    """Copy cookies from an immutable original so a failed/challenged response never corrupts the jar."""
    src = cookies_path or (ROOT_DIR / "cookies.txt")
    orig = ROOT_DIR / "cookies.orig.txt"
    if cookies_path is None and orig.exists():
        src = orig
    if not src.exists():
        return None
    tmp = Path(tempfile.gettempdir()) / "sss_yt_cookies_ro.txt"
    shutil.copy2(src, tmp)
    return tmp


def inspect_cookies_file(cookies_path: Path | None = None) -> dict:
    """Return safe diagnostic metadata (never cookie values) about cookies.txt."""
    src = cookies_path or (ROOT_DIR / "cookies.orig.txt")
    if not src.exists():
        src = ROOT_DIR / "cookies.txt"
    if not src.exists():
        return {"exists": False, "lines": 0, "has_auth": False}
    text = src.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    auth_names = ("SAPISID", "__Secure-1PSID", "__Secure-3PSID", "LOGIN_INFO", "\tSID\t")
    has_auth = any(name in text for name in auth_names)
    return {"exists": True, "lines": len(lines), "has_auth": has_auth}


def _configured_proxies() -> list[tuple[str, str]]:
    """Return ordered (label, proxy_url) egress fallbacks without ever logging credentials."""
    out: list[tuple[str, str]] = []
    custom = os.environ.get("YT_PROXY_URL", "").strip()
    warp = os.environ.get("WARP_PROXY_URL", "").strip()
    if custom:
        out.append(("custom proxy", custom))
    if warp:
        out.append(("Cloudflare WARP proxy", warp))
    return out


def _base_yt_dlp_args(
    cookies_path: Path | None = None,
    *,
    use_cookies: bool = True,
    extra_args: list[str] | None = None,
    proxy_url: str | None = None,
) -> list[str]:
    cmd = [
        find_yt_dlp(),
        "--no-playlist",
        "--no-warnings",
        "--retries",
        "3",
        "--fragment-retries",
        "3",
        "--js-runtimes",
        f"node:{NODE_BIN}",
        "--remote-components",
        "ejs:github",
    ]
    if proxy_url:
        cmd.extend(["--proxy", proxy_url])
    if use_cookies and not _COOKIES_INVALIDATED:
        clean_copy = _prepare_clean_cookie_copy(cookies_path)
        if clean_copy is not None:
            cmd.extend(["--cookies", str(clean_copy)])
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def _run_ytdlp_with_fallbacks(
    build_tail_args: Callable[[str], list[str]],
    url: str,
    *,
    cookies_path: Path | None = None,
    label: str = "yt-dlp",
    log_fn: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run yt-dlp trying platform strategies across direct + optional WARP/custom proxy egress."""
    global _COOKIES_INVALIDATED, _ACTIVE_PROXY, _ACTIVE_PROXY_LABEL
    low_url = url.lower()
    is_tiktok = "tiktok.com" in low_url
    is_instagram = "instagram.com" in low_url
    is_youtube = not is_tiktok and not is_instagram

    cookies = cookies_path or (ROOT_DIR / "cookies.txt")
    raw_cookies_exist = bool(is_youtube and cookies.exists())

    def _build_strategies(allow_cookies: bool) -> list[tuple[str, str, bool, list[str] | None]]:
        strats: list[tuple[str, str, bool, list[str] | None]] = []
        if is_tiktok:
            strats.append(("tiktok standard", url, False, None))
            strats.append(("tiktok impersonate chrome", url, False, ["--impersonate", "chrome"]))
        elif is_instagram:
            strats.append(("instagram standard", url, False, None))
            reel_url = re.sub(r"instagram\.com/(?:p|reels)/", "instagram.com/reel/", url)
            strats.append(("instagram /reel/ + chrome", reel_url, False, ["--impersonate", "chrome"]))
        else:
            pot_arg = "youtubepot-bgutilhttp:base_url=http://127.0.0.1:4416"
            if allow_cookies:
                strats.extend(
                    [
                        (
                            "with cookies + web_safari/tv/mweb + PO-Token",
                            url,
                            True,
                            [
                                "--extractor-args", "youtube:player_client=web_safari,tv,mweb",
                                "--extractor-args", pot_arg,
                            ],
                        ),
                        (
                            "with cookies + PO-Token",
                            url,
                            True,
                            ["--extractor-args", pot_arg],
                        ),
                        ("with cookies (default)", url, True, None),
                    ]
                )
            strats.extend(
                [
                    (
                        "cookie-less + PO-Token",
                        url,
                        False,
                        ["--extractor-args", pot_arg],
                    ),
                    (
                        "tv + web_safari + mweb + PO-Token",
                        url,
                        False,
                        [
                            "--extractor-args", "youtube:player_client=tv,web_safari,mweb",
                            "--extractor-args", pot_arg,
                        ],
                    ),
                    (
                        "android_vr + ios clients",
                        url,
                        False,
                        ["--extractor-args", "youtube:player_client=android_vr,ios"],
                    ),
                ]
            )
        return strats

    # Build egress order: if a proxy already won earlier this run, try it first; otherwise direct -> proxies
    egress_list: list[tuple[str, str | None]] = []
    if _ACTIVE_PROXY:
        egress_list.append((_ACTIVE_PROXY_LABEL or "active proxy", _ACTIVE_PROXY))
    egress_list.append(("direct", None))
    if is_youtube:
        for p_label, p_url in _configured_proxies():
            if p_url != _ACTIVE_PROXY:
                egress_list.append((p_label, p_url))

    errors: list[str] = []
    attempt_idx = 0
    for egress_idx, (egress_label, proxy_url) in enumerate(egress_list):
        if egress_idx > 0 and log_fn:
            log_fn(f"Trying fallback egress: {egress_label} ({label})...")
        # On a fresh proxy egress, allow cookies again even if blocked on the datacenter direct IP
        allow_cookies_here = raw_cookies_exist and (not _COOKIES_INVALIDATED or proxy_url is not None)
        if proxy_url is not None:
            saved_inval = _COOKIES_INVALIDATED
            _COOKIES_INVALIDATED = False
        else:
            saved_inval = _COOKIES_INVALIDATED

        strategies = _build_strategies(allow_cookies_here)
        cookie_attempts = sum(1 for _, _, uc, _ in strategies if uc)
        cookie_failures = 0

        for strat_name, target_url, use_cookies, extra_args in strategies:
            attempt_idx += 1
            cmd = [
                *_base_yt_dlp_args(
                    cookies,
                    use_cookies=use_cookies,
                    extra_args=extra_args,
                    proxy_url=proxy_url,
                ),
                *build_tail_args(target_url),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=75)
            except subprocess.TimeoutExpired:
                errors.append(f"[{egress_label} · {strat_name}] timed out after 75s")
                if log_fn:
                    log_fn(f"{label}: {egress_label} ({strat_name}) timed out after 75s — trying next...")
                continue
            if proc.returncode == 0:
                if proxy_url:
                    _ACTIVE_PROXY = proxy_url
                    _ACTIVE_PROXY_LABEL = egress_label
                elif _ACTIVE_PROXY:
                    _ACTIVE_PROXY = None
                    _ACTIVE_PROXY_LABEL = ""
                if (attempt_idx > 1 or proxy_url) and log_fn:
                    log_fn(f"{label} succeeded via {egress_label} ({strat_name})")
                return proc

            err_txt = (proc.stderr or proc.stdout or "").strip()
            low = err_txt.lower()
            if use_cookies:
                cookie_failures += 1
                if cookie_failures >= cookie_attempts and (
                    "no longer valid" in low
                    or "sign in to confirm" in low
                    or "cookies" in low
                    or "bot" in low
                ):
                    if proxy_url is None:
                        _COOKIES_INVALIDATED = True
                        if log_fn:
                            log_fn(f"All cookie strategies rejected on direct IP; trying cookie-less / proxy ({label})...")

            last_lines = [ln.strip() for ln in err_txt.splitlines() if ln.strip()][-3:]
            safe_err = " | ".join(last_lines)
            if proxy_url:
                safe_err = safe_err.replace(proxy_url, f"[{egress_label}]")
            errors.append(f"[{egress_label} · {strat_name}] " + safe_err)

        if proxy_url is not None:
            _COOKIES_INVALIDATED = saved_inval

    raise RuntimeError(f"{label} failed across all strategies:\n" + "\n".join(errors))


def _try_download_from_info_json(
    info_json_path: Path | None,
    tail_args: list[str],
    *,
    cookies_path: Path | None = None,
    label: str = "yt-dlp",
    log_fn: Callable[[str], None] | None = None,
) -> bool:
    """Fast path: reuse already-fetched signed googlevideo.com URLs from .info.json (0 YouTube API calls!)."""
    if not info_json_path or not info_json_path.exists():
        return False
    proxy_candidates: list[tuple[str, str | None]] = []
    if _ACTIVE_PROXY:
        proxy_candidates.append((f" via {_ACTIVE_PROXY_LABEL}", _ACTIVE_PROXY))
    proxy_candidates.append(("", None))
    for suffix, proxy_url in proxy_candidates:
        for mode, use_cookies in ((f"cached info.json{suffix} (0 API calls)", False), (f"cached info.json{suffix} + cookies", True)):
            cmd = [
                find_yt_dlp(),
                "--no-playlist",
                "--no-warnings",
                "--retries",
                "3",
                "--fragment-retries",
                "3",
                "--load-info-json",
                str(info_json_path),
            ]
            if proxy_url:
                cmd.extend(["--proxy", proxy_url])
            if use_cookies and not _COOKIES_INVALIDATED:
                clean_copy = _prepare_clean_cookie_copy(cookies_path)
                if clean_copy is None:
                    continue
                cmd.extend(["--cookies", str(clean_copy)])
            cmd.extend(tail_args)
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            except subprocess.TimeoutExpired:
                if log_fn:
                    log_fn(f"{label}: {mode} timed out after 90s — trying next...")
                continue
            if proc.returncode == 0:
                if log_fn:
                    log_fn(f"{label} succeeded via {mode}")
                return True
    if log_fn:
        log_fn(f"{label}: cached info.json download failed, falling back to live URL fetch...")
    return False


def fetch_youtube_info(
    url: str,
    dest_dir: Path,
    cookies_path: Path | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> dict:
    """Fetch full media metadata JSON (duration, title, heatmap, chapters) without media."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    proc = _run_ytdlp_with_fallbacks(
        lambda u: ["--dump-single-json", u],
        url,
        cookies_path=cookies_path,
        label="yt-dlp metadata",
        log_fn=log_fn,
    )
    info = json.loads(proc.stdout)
    vid = info.get("id", "source_video")
    (dest_dir / f"{vid}.info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def download_audio_only(
    url: str,
    dest_dir: Path,
    video_id: str,
    cookies_path: Path | None = None,
    info_json_path: Path | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> Path:
    """Download lightweight audio-only stream for fast viral scanning on long VODs."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(dest_dir / f"{video_id}_audio.%(ext)s")
    tail = ["-f", "ba[ext=m4a]/ba/b", "-o", out_tpl]
    if not _try_download_from_info_json(
        info_json_path,
        tail,
        cookies_path=cookies_path,
        label="yt-dlp audio scan",
        log_fn=log_fn,
    ):
        _run_ytdlp_with_fallbacks(
            lambda u: [*tail, u],
            url,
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
    info_json_path: Path | None = None,
    max_height: int = 1080,
    log_fn: Callable[[str], None] | None = None,
) -> Path:
    """Download ONLY [start_sec, end_sec] in 1080p MP4 using cached info.json (0 API calls) or fallback."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{section_name}.mp4"
    if out_path.exists():
        out_path.unlink()

    tail = [
        "-f",
        f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "--download-sections",
        f"*{start_sec:.2f}-{end_sec:.2f}",
        "--force-keyframes-at-cuts",
        "--merge-output-format",
        "mp4",
        "-o",
        str(dest_dir / f"{section_name}.%(ext)s"),
    ]
    if not _try_download_from_info_json(
        info_json_path,
        tail,
        cookies_path=cookies_path,
        label=f"yt-dlp section {section_name}",
        log_fn=log_fn,
    ):
        _run_ytdlp_with_fallbacks(
            lambda u: [*tail, u],
            url,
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
    """Download full MP4 (YouTube / TikTok / Instagram) and info JSON."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    _run_ytdlp_with_fallbacks(
        lambda u: [
            "-f",
            f"bv*[height<={max_height}]+ba/b[height<={max_height}]/bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "--restrict-filenames",
            "--write-info-json",
            "-o",
            str(dest_dir / "%(id)s.%(ext)s"),
            u,
        ],
        url,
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
