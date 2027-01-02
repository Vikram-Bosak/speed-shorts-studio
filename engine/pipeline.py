"""End-to-end CLI pipeline: YouTube URL or local video -> viral Shorts + live GitHub logs."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import unicodedata
from dataclasses import replace
from pathlib import Path

from .captions import transcribe_clip_captions
from .config import OUTPUT_DIR, ROOT_DIR
from .downloader import (
    download_audio_only,
    download_direct_or_gdrive_video,
    download_youtube_section,
    download_youtube_video,
    fetch_youtube_info,
    inspect_cookies_file,
)
from .highlight_finder import (
    HighlightClip,
    detect_scene_cuts_ffmpeg,
    extract_audio_rms,
    find_viral_clips,
)
from .live_logger import LiveActivityLogger
from .presets import STYLE_PRESETS, get_style_preset, pick_clip_style_names
from .renderer_ffmpeg import render_short_ffmpeg
from .renderer_hyperframes import render_short_bloodmotion, render_short_hyperframes
from .tracker import track_subject_crop


def build_safe_filename_stem(title: str, fallback: str = "speed_short", max_len: int = 80) -> str:
    """Build a readable, OS/URL/GitHub-Release-safe filename stem from a video title."""
    raw = (title or "").strip()
    if raw:
        normalized = unicodedata.normalize("NFKD", raw)
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
        cleaned = re.sub(r"[^A-Za-z0-9]+", " ", ascii_text).strip()
        if cleaned:
            parts: list[str] = []
            total_len = 0
            for word in cleaned.split():
                sep = 1 if parts else 0
                if total_len + sep + len(word) > max_len:
                    if not parts:
                        parts.append(word[:max_len])
                    break
                parts.append(word)
                total_len += sep + len(word)
            stem = "_".join(parts).strip("._-")
            if len(stem) >= 2:
                return stem
    fb = re.sub(r"[^A-Za-z0-9_-]+", "_", (fallback or "speed_short")).strip("._-")
    return (fb[:max_len] or "speed_short")


def build_output_filename(title_stem: str, idx_num: int, total_clips: int) -> str:
    """Name a single exported clip `<title>.mp4`, or `<title>_short_01.mp4` when exporting multiple."""
    if total_clips <= 1:
        return f"{title_stem}.mp4"
    return f"{title_stem}_short_{idx_num:02d}.mp4"


CLIP_FILLER_WORDS = {
    "a","an","the","and","or","but","so","to","of","in","on","at","for","with","from","by",
    "is","are","was","were","be","been","being","am","do","does","did","have","has","had",
    "it","its","this","that","these","those","my","your","his","her","our","their","me","you",
    "him","them","we","they","i","im","youre","hes","shes","its","dont","cant","wont","didnt",
    "just","like","really","very","literally","actually","basically","maybe","well","yeah","yes",
    "yep","nope","no","nah","okay","ok","um","uh","oh","ah","oo","ooh","wow","yo","hey","bro",
    "chat","guys","man","dude","bruh","gang","wait","look","watch","come","go","got","get","gonna",
    "wanna","gotta","kind","sort","thing","things","stuff","right","now","here","there","then",
    "what","when","where","why","how","who","all","some","any","one","two","more","too","not",
    "fuck","fucking","shit","bitch","ass","damn","hell","wtf","stfu","nigga","dick","pussy",
    "playground","child","children","childhood","kid","kids","baby","babies","toddler","school",
    "minor","teen","blood","bleed","gun","knife","kill","dead","death","suicide","nude","naked","sexy",
}

# Ordered high-signal moment patterns -> readable clip action phrase
CLIP_MOMENT_PATTERNS: list[tuple[tuple[str, ...], str]] = [
    (("world record",), "Breaks World Record"),
    (("backflip", "back flip"), "Hits Crazy Backflip"),
    (("frontflip", "front flip"), "Tries Crazy Frontflip"),
    (("ronaldo", "cr7", "suiii", "suii"), "Reacts to Ronaldo"),
    (("mrbeast", "mr beast"), "Meets MrBeast"),
    (("kai cenat", "kai"), "Funny Moment With Kai"),
    (("messi",), "Reacts to Messi"),
    (("minecraft",), "Plays Minecraft"),
    (("gta",), "Plays GTA"),
    (("fortnite",), "Plays Fortnite"),
    (("fifa", "ea fc"), "Plays FIFA"),
    (("soccer", "football", "penalty", "goal"), "Plays Football Challenge"),
    (("basketball", "dunk", "nba"), "Plays Basketball Challenge"),
    (("boxing", "sparring", "ko"), "Boxing Ring Challenge"),
    (("race", "racing", "sprint", "faster"), "Races Against Rival"),
    (("spicy", "hot pepper", "ghost pepper", "ramen"), "Tries Spicy Food"),
    (("cooking", "chef", "burger", "pizza", "taco", "sushi", "noodle"), "Tries Street Food"),
    (("robot", "ai"), "Reacts to Robot"),
    (("dog", "puppy", "bark", "barking"), "Barking at Dog"),
    (("cat", "kitten"), "Reacts to Cat"),
    (("monkey", "lion", "tiger", "elephant", "snake"), "Meets Wild Animal"),
    (("dance", "dancing", "moves", "moonwalk"), "Crazy Dance Moves"),
    (("sing", "singing", "freestyle", "rap", "song", "beat"), "Freestyle Singing Moment"),
    (("tattoo",), "Gets Surprise Tattoo"),
    (("haircut", "barber", "hair"), "New Haircut Reaction"),
    (("shoe", "shoes", "sneaker", "outfit", "drip"), "Shows Off Outfit"),
    (("car", "lamborghini", "ferrari", "drift", "driving"), "Inside Super Car"),
    (("crowd", "thousands", "street", "security", "police"), "Crowd Goes Wild"),
    (("gift", "present", "surprise", "fan gave"), "Surprised by Fan Gift"),
    (("scared", "ghost", "horror", "jump scare"), "Gets Completely Scared"),
    (("prank", "trolled", "troll"), "Gets Pranked Live"),
    (("laugh", "crying", "funny", "joke"), "Cant Stop Laughing"),
    (("japan", "tokyo", "shibuya"), "Wild Moment in Japan"),
    (("korea", "seoul", "korean"), "Wild Moment in Korea"),
    (("china", "shenzhen", "beijing"), "Wild Moment in China"),
    (("india", "mumbai", "delhi"), "Wild Moment in India"),
    (("brazil", "rio"), "Wild Moment in Brazil"),
    (("london", "uk"), "Wild Moment in London"),
    (("paris", "france"), "Wild Moment in Paris"),
    (("million", "subscribers", "subs"), "Celebrates Subscriber Milestone"),
    (("magic", "trick", "card"), "Reacts to Magic Trick"),
    (("chess",), "Intense Chess Moment"),
    (("piano", "guitar", "drums"), "Plays Live Music"),
    (("phone", "dropped", "screen"), "Phone Surprise Moment"),
]

MOMENT_FALLBACK_ANGLES = [
    "Wild Live Reaction",
    "Unexpected Stream Moment",
    "Unbelievable Live Moment",
    "Crazy Live Clip",
    "Hilarious Stream Highlight",
    "Insane Energy Moment",
    "Iconic Live Moment",
    "Best Reaction Clip",
]


def _clean_transcript_text(captions: list) -> str:
    raw = " ".join(str(getattr(c, "text", "") or (c.get("text", "") if isinstance(c, dict) else "")) for c in (captions or []))
    return re.sub(r"[^A-Za-z0-9\s']+", " ", raw).strip()


def _extract_distinct_keywords(text: str, max_words: int = 3) -> list[str]:
    counts: dict[str, int] = {}
    order: list[str] = []
    for raw in text.lower().split():
        w = raw.strip("'")
        if len(w) < 3 or w in CLIP_FILLER_WORDS or w.isdigit():
            continue
        if w not in counts:
            order.append(w)
            counts[w] = 0
        counts[w] += 1
    ranked = sorted(order, key=lambda x: (-counts[x], order.index(x)))
    return [w.capitalize() for w in ranked[:max_words]]


def _extract_peak_hook_phrase(captions: list, payoff_rel_sec: float = 0.0) -> str:
    """Pick the cleanest short phrase spoken near the climax/peak or highest-energy chunk."""
    if not captions:
        return ""
    scored = []
    for c in captions:
        txt = str(getattr(c, "text", "") or (c.get("text", "") if isinstance(c, dict) else "")).strip()
        role = str(getattr(c, "role", "") or (c.get("role", "") if isinstance(c, dict) else ""))
        s_t = float(getattr(c, "start_sec", 0.0) or (c.get("start_sec", 0.0) if isinstance(c, dict) else 0.0))
        words = [re.sub(r"[^A-Za-z0-9']", "", w) for w in txt.split()]
        words = [w for w in words if w and w.lower() not in CLIP_FILLER_WORDS]
        if len(words) < 2:
            continue
        dist = abs(s_t - payoff_rel_sec) if payoff_rel_sec > 0 else 10.0
        bonus = 3.0 if role in {"hype", "action", "success"} else 0.0
        score = bonus + min(len(words), 4) - (dist * 0.08)
        scored.append((score, " ".join(w.capitalize() for w in words[:4])))
    if not scored:
        return ""
    scored.sort(key=lambda x: -x[0])
    return scored[0][1]


def build_unique_clip_title(
    captions: list,
    base_title: str,
    idx_num: int,
    used_stems: set[str],
    payoff_rel_sec: float = 0.0,
) -> tuple[str, str]:
    """Generate a UNIQUE readable title & safe filename stem for EACH extracted clip
    from its own faster-whisper transcript (prevents duplicate `_short_01` / `_short_02`!).
    """
    transcript = _clean_transcript_text(captions)
    low = transcript.lower()

    # 1. Try matched action/topic moment phrases (must not repeat across the batch!)
    matched_phrases: list[str] = []
    for triggers, phrase in CLIP_MOMENT_PATTERNS:
        if any(
            (re.search(rf"\b{re.escape(tr)}\b", low) if " " not in tr else tr in low)
            for tr in triggers
        ):
            matched_phrases.append(phrase)

    candidates: list[str] = []
    for ph in matched_phrases:
        candidates.append(f"IShowSpeed {ph}")

    # 2. Try distinct spoken keywords inside THIS clip
    kws = _extract_distinct_keywords(transcript, max_words=3)
    if len(kws) >= 2:
        candidates.append(f"IShowSpeed {' '.join(kws[:3])}")

    # 3. Try spoken hook phrase near the payoff/climax peak
    hook = _extract_peak_hook_phrase(captions, payoff_rel_sec=payoff_rel_sec)
    if hook:
        candidates.append(f"IShowSpeed {hook}")

    # 4. Combine matched phrase + distinct keyword if needed
    if matched_phrases and kws:
        candidates.append(f"IShowSpeed {matched_phrases[0]} {kws[0]}")

    # 5. Safe varied fallback angles (if clip has little/no speech)
    for angle in MOMENT_FALLBACK_ANGLES:
        candidates.append(f"IShowSpeed {angle}")

    for cand in candidates:
        stem = build_safe_filename_stem(cand, fallback="IShowSpeed_Moment", max_len=72)
        if stem.lower() not in used_stems:
            used_stems.add(stem.lower())
            return cand, stem

    # Ultimate guaranteed-unique fallback
    stem = build_safe_filename_stem(f"IShowSpeed_Live_Moment_{idx_num:02d}", max_len=72)
    used_stems.add(stem.lower())
    return f"IShowSpeed Live Moment {idx_num:02d}", stem



def compute_auto_clip_count(duration_sec: float) -> int:
    """Duration-based clip count rule for long-form YouTube videos.

      <= 2 min (120s)     -> 1 clip
      > 2 min to <= 15m   -> 2 clips
      > 15 min (incl VOD) -> 5 clips
    """
    if duration_sec <= 120.0:
        return 1
    if duration_sec <= 900.0:
        return 2
    return 5


def run_pipeline(
    source: str,
    out_dir: Path | None = None,
    cookies: Path | None = None,
    bgm: Path | None = None,
    top_n: int = 5,
    min_sec: float = 24.0,
    max_sec: float = 55.0,
    whisper_model: str = "base.en",
    payoff_text: str = "",
    style_name: str = "style_speedshor7s",
    flat_output: bool = False,
    info_json: Path | None = None,
    watermark: str = "",
    render_engine: str = "ffmpeg",
    auto_clips_by_duration: bool = False,
) -> dict:
    """Process a YouTube URL or local video path into edited 3:4 (or 9:16) 60fps Shorts."""
    logger = LiveActivityLogger()
    style = get_style_preset(
        style_name,
        top_n_clips=top_n,
        min_clip_sec=min_sec,
        max_clip_sec=max_sec,
        whisper_model=whisper_model,
        watermark_text=watermark,
    )

    is_url = source.startswith(("http://", "https://"))
    two_stage_sections = False
    cached_info_json_path: Path | None = None
    downloads_dir = ROOT_DIR / "downloads"

    if is_url:
        log_cb = lambda m: logger.log(m, force_flush=True)
        low_url = source.lower()
        clean_path_part = low_url.split("?", 1)[0]
        is_direct_or_drive = (
            "drive.google.com" in low_url
            or "docs.google.com" in low_url
            or clean_path_part.endswith((".mp4", ".mov", ".mkv", ".webm", ".m4v"))
        )
        if is_direct_or_drive:
            try:
                scan_media_path, info = download_direct_or_gdrive_video(
                    source, downloads_dir, log_fn=log_cb
                )
            except Exception as exc:
                logger.log(f"ERROR: {exc}", force_flush=True)
                raise
            project_id = info.get("id", "direct_video")
            video_title = info.get("title", project_id)
            logger.log(f"Downloaded direct source: {scan_media_path.name}", force_flush=True)
        elif "tiktok.com" in low_url or "instagram.com" in low_url:
            logger.log(f"Downloading TikTok/Instagram clip: {source}", force_flush=True)
            try:
                scan_media_path, info = download_youtube_video(
                    source, downloads_dir, cookies_path=cookies, log_fn=log_cb
                )
            except Exception as exc:
                logger.log(f"ERROR: {exc}", force_flush=True)
                raise
            project_id = info.get("id", "social_video")
            video_title = info.get("title", project_id)
            logger.log(f"Downloaded: {video_title} ({scan_media_path.name})", force_flush=True)
        else:
            # Fail-fast pre-check: inspect cookies up front (safe metadata only, never values)
            ck = inspect_cookies_file(cookies)
            if ck["exists"]:
                logger.log(
                    f"Pre-check cookies.txt: {ck['lines']} lines, auth={'YES' if ck['has_auth'] else 'GUEST ONLY'}",
                    force_flush=True,
                )
            else:
                logger.log("Pre-check cookies.txt: NOT FOUND (cookie-less PO-Token mode)", force_flush=True)

            logger.log(f"Fetching YouTube metadata & signed URLs ONCE: {source}", force_flush=True)
            try:
                info = fetch_youtube_info(source, downloads_dir, cookies_path=cookies, log_fn=log_cb)
            except Exception as exc:
                logger.log(f"ERROR: {exc}", force_flush=True)
                raise
            project_id = info.get("id", "youtube_video")
            video_title = info.get("title", project_id)
            duration = float(info.get("duration") or 0.0)
            if auto_clips_by_duration and "/shorts/" not in low_url and duration > 0:
                auto_n = compute_auto_clip_count(duration)
                style.top_n_clips = auto_n
                if duration <= 120.0 and duration > 10.0:
                    style.max_clip_sec = min(style.max_clip_sec, max(12.0, duration - 1.0))
                    style.min_clip_sec = min(style.min_clip_sec, max(8.0, style.max_clip_sec - 4.0))
                logger.log(
                    f"Auto-clips rule (duration={duration / 60:.2f} min) -> top_n={auto_n} clip(s) | engine={render_engine}",
                    force_flush=True,
                )
            cached_info_json_path = downloads_dir / f"{project_id}.info.json"
            if not info.get("formats"):
                msg = "ERROR: YouTube returned metadata with no playable formats (temporary IP challenge)."
                logger.log(msg, force_flush=True)
                raise RuntimeError(msg)

            if duration > style.long_video_threshold_sec:
                two_stage_sections = True
                logger.log(
                    f"Long video ({duration / 60:.1f} min) -> downloading audio from cached info.json (0 extra API calls)...",
                    force_flush=True,
                )
                scan_media_path = download_audio_only(
                    source,
                    downloads_dir,
                    project_id,
                    cookies_path=cookies,
                    info_json_path=cached_info_json_path,
                    log_fn=log_cb,
                )
                logger.log(f"Downloaded audio scan: {scan_media_path.name}", force_flush=True)
            else:
                logger.log(f"Downloading YouTube source: {video_title}", force_flush=True)
                scan_media_path, info = download_youtube_video(
                    source, downloads_dir, cookies_path=cookies, log_fn=log_cb
                )
                video_title = info.get("title") or video_title
                logger.log(f"Downloaded: {video_title} ({scan_media_path.name})", force_flush=True)
    else:
        scan_media_path = Path(source).resolve()
        if not scan_media_path.exists():
            raise FileNotFoundError(f"Video file not found: {scan_media_path}")
        info_candidate = Path(info_json).resolve() if info_json else scan_media_path.with_suffix(".info.json")
        info = json.loads(info_candidate.read_text(encoding="utf-8")) if info_candidate.exists() else {}
        project_id = info.get("id") or scan_media_path.stem
        video_title = info.get("title", project_id)

    base_out = out_dir or OUTPUT_DIR
    target_out = base_out if flat_output else (base_out / project_id)
    work_dir = target_out / "_work"
    target_out.mkdir(parents=True, exist_ok=True)

    title_stem = build_safe_filename_stem(video_title, fallback=project_id)
    logger.log(
        f"Extracted video title: {video_title} -> output filename base: {title_stem}",
        force_flush=True,
    )

    logger.log(f"Analyzing audio excitement & YouTube heatmap ({style_name})...", force_flush=True)
    rms_curve, _ = extract_audio_rms(scan_media_path, bin_sec=0.25)
    clips = find_viral_clips(
        scan_media_path,
        info=info,
        top_n=style.top_n_clips,
        min_clip_sec=style.min_clip_sec,
        max_clip_sec=style.max_clip_sec,
    )
    if not clips:
        raise RuntimeError("No valid highlight clips found.")

    clip_style_names = pick_clip_style_names(style_name, len(clips), seed=project_id)
    logger.log(
        f"Selected {len(clips)} viral clip(s) | style plan: {', '.join(clip_style_names)}",
        force_flush=True,
    )

    # Pre-check already ran at start; now batch-download ALL HD sections from cached info.json (0 extra API calls!)
    prepared_clips: list[tuple[HighlightClip, Path, HighlightClip, object]] = []
    if two_stage_sections:
        logger.log(
            f"Batch-downloading all {len(clips)} HD section(s) from cached info.json (0 extra YouTube API calls)...",
            force_flush=True,
        )
        for clip in clips:
            idx_num = clip.index + 1
            orig_start, orig_end = clip.start_sec, clip.end_sec
            logger.log(
                f"Section {idx_num}/{len(clips)}: downloading HD {orig_start:.1f}s -> {orig_end:.1f}s...",
                force_flush=True,
            )
            try:
                clip_video_path = download_youtube_section(
                    source,
                    downloads_dir,
                    f"{project_id}_sec_{idx_num:02d}",
                    orig_start,
                    orig_end,
                    cookies_path=cookies,
                    info_json_path=cached_info_json_path,
                    log_fn=lambda m: logger.log(m, force_flush=True),
                )
            except Exception as exc:
                if prepared_clips:
                    logger.log(
                        f"WARNING: Section {idx_num}/{len(clips)} failed ({str(exc).splitlines()[0]}); continuing with {len(prepared_clips)} downloaded clip(s).",
                        force_flush=True,
                    )
                    continue
                logger.log(f"ERROR: {exc}", force_flush=True)
                raise
            local_clip: HighlightClip = replace(
                clip,
                start_sec=0.0,
                end_sec=round(orig_end - orig_start, 2),
                payoff_sec=round(clip.payoff_sec - orig_start, 2),
            )
            local_rms, _ = extract_audio_rms(clip_video_path, bin_sec=0.25)
            prepared_clips.append((clip, clip_video_path, local_clip, local_rms))
    else:
        for clip in clips:
            prepared_clips.append((clip, scan_media_path, clip, rms_curve))

    results: list[dict] = []
    used_clip_stems: set[str] = set()
    for clip, clip_video_path, local_clip, local_rms in prepared_clips:
        idx_num = clip.index + 1
        orig_start, orig_end = clip.start_sec, clip.end_sec
        clip_style_name = clip_style_names[clip.index]
        clip_style = get_style_preset(
            clip_style_name,
            top_n_clips=top_n,
            min_clip_sec=min_sec,
            max_clip_sec=max_sec,
            whisper_model=whisper_model,
            watermark_text=watermark,
        )

        scene_cuts = detect_scene_cuts_ffmpeg(
            clip_video_path,
            local_clip.start_sec,
            local_clip.end_sec,
        )
        local_clip = replace(local_clip, scene_cuts=scene_cuts)

        logger.log(
            f"Clip {idx_num}/{len(clips)} [{clip_style.name}]: tracking subject ({orig_start:.1f}s -> {orig_end:.1f}s, payoff @ {clip.payoff_sec:.1f}s, scene_cuts={len(scene_cuts)})...",
            force_flush=True,
        )
        crop_plan = track_subject_crop(
            clip_video_path,
            local_clip.start_sec,
            local_clip.end_sec,
            target_aspect=clip_style.width / clip_style.height,
            sample_fps=clip_style.tracking_sample_fps,
            ema_alpha=clip_style.tracking_ema_alpha,
            zoom_bias=clip_style.crop_zoom_bias,
        )

        logger.log(
            f"Clip {idx_num}/{len(clips)} [{clip_style.name}]: transcribing word-level captions ({clip_style.whisper_model})...",
            force_flush=True,
        )
        captions = transcribe_clip_captions(
            clip_video_path,
            local_clip.start_sec,
            local_clip.end_sec,
            rms_curve=local_rms,
            rms_bin_sec=0.25,
            style=clip_style,
        )

        engine_label = (
            "BloodMotion (No-Browser HTML+GSAP · 7x Faster)"
            if render_engine == "bloodmotion"
            else "HyperFrames (HTML+GSAP)"
            if render_engine == "hyperframes"
            else "FFmpeg Pro"
        )
        logger.log(
            f"Clip {idx_num}/{len(clips)} [{clip_style.name}]: {engine_label} rendering {clip_style.width}x{clip_style.height} @ {clip_style.fps}fps...",
            force_flush=True,
        )
        clip_title, clip_stem = build_unique_clip_title(
            captions=captions,
            base_title=video_title,
            idx_num=idx_num,
            used_stems=used_clip_stems,
            payoff_rel_sec=float(local_clip.payoff_sec),
        )
        out_name = f"{clip_stem}.mp4"
        out_mp4 = target_out / out_name
        logger.log(
            f"Clip {idx_num}/{len(clips)}: unique title generated from speech -> '{clip_title}' ({out_name})",
            force_flush=True,
        )
        if render_engine == "bloodmotion":
            meta = render_short_bloodmotion(
                video_path=clip_video_path,
                clip=local_clip,
                crop_plan=crop_plan,
                captions=captions,
                work_dir=work_dir,
                out_mp4=out_mp4,
                style=clip_style,
                bgm_path=bgm,
                payoff_text=payoff_text,
            )
        elif render_engine == "hyperframes":
            meta = render_short_hyperframes(
                video_path=clip_video_path,
                clip=local_clip,
                crop_plan=crop_plan,
                captions=captions,
                work_dir=work_dir,
                out_mp4=out_mp4,
                style=clip_style,
                bgm_path=bgm,
                payoff_text=payoff_text,
                quality="draft",
            )
        else:
            meta = render_short_ffmpeg(
                video_path=clip_video_path,
                clip=local_clip,
                crop_plan=crop_plan,
                captions=captions,
                work_dir=work_dir,
                out_mp4=out_mp4,
                style=clip_style,
                bgm_path=bgm,
                payoff_text=payoff_text,
            )
        meta["filename"] = out_mp4.name
        meta["clip_title"] = clip_title
        meta["transcript_snippet"] = _clean_transcript_text(captions)[:240]
        meta["start_sec"] = orig_start
        meta["end_sec"] = orig_end
        meta["score"] = clip.score
        meta["style"] = clip_style.name
        meta["scene_cuts_count"] = len(scene_cuts)

        timeline_path = target_out / f"short_{idx_num:02d}_timeline.json"
        timeline_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        meta["timeline_json"] = str(timeline_path)
        results.append(meta)
        logger.log(
            f"Rendered {out_mp4.name} ({meta['duration_sec']}s, style={clip_style.name}, cuts={len(scene_cuts)}, sfx={meta.get('sfx_events_count', 0)})",
            force_flush=True,
        )

        if clip.index == 0:
            remotion_pub = ROOT_DIR / "remotion" / "public"
            remotion_pub.mkdir(parents=True, exist_ok=True)
            shutil.copy2(meta["tracked_base_mp4"], remotion_pub / "clip.mp4")
            remotion_meta = dict(meta)
            remotion_meta["videoSrc"] = "clip.mp4"
            (remotion_pub / "timeline.json").write_text(
                json.dumps(remotion_meta, indent=2), encoding="utf-8"
            )

    from datetime import datetime
    from zoneinfo import ZoneInfo

    source_dur_sec = float(info.get("duration") or 0.0)
    raw_up_date = str(info.get("upload_date") or "").strip()
    fmt_up_date = f"{raw_up_date[:4]}-{raw_up_date[4:6]}-{raw_up_date[6:8]}" if len(raw_up_date) == 8 and raw_up_date.isdigit() else raw_up_date
    edited_at_ist = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %I:%M:%S %p IST")

    summary = {
        "status": "success",
        "video_id": project_id,
        "title": video_title,
        "source_channel": str(info.get("uploader") or info.get("channel") or ""),
        "source_duration_sec": round(source_dur_sec, 1),
        "source_upload_date": fmt_up_date,
        "source_url": source if is_url else "",
        "edited_at_ist": edited_at_ist,
        "engine": render_engine,
        "output_stem": title_stem,
        "style": style_name,
        "output_filename": results[0]["filename"],
        "clips": [
            {
                "index": i + 1,
                "filename": r["filename"],
                "clip_title": r.get("clip_title", ""),
                "transcript_snippet": r.get("transcript_snippet", ""),
                "style": r.get("style", style_name),
                "duration_sec": r["duration_sec"],
                "start_sec": r["start_sec"],
                "end_sec": r["end_sec"],
                "payoff_rel_sec": r["payoff_rel_sec"],
                "score": r["score"],
                "captions_count": len(r["captions"]),
                "scene_cuts_count": r.get("scene_cuts_count", 0),
                "sfx_events_count": r.get("sfx_events_count", 0),
            }
            for i, r in enumerate(results)
        ],
    }
    (target_out / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (target_out / "result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    logger.log("Render complete!", force_flush=True)
    (target_out / "live_logs.txt").write_text(logger.get_logs_text(), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated IShowSpeed-style Shorts Editing Engine")
    parser.add_argument("source", help="YouTube URL or local MP4 path")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory")
    parser.add_argument("--cookies", type=Path, default=None, help="Path to YouTube cookies.txt")
    parser.add_argument("--bgm", type=Path, default=None, help="Optional phonk/BGM mp3/wav path")
    parser.add_argument("--top-n", type=int, default=5, help="Number of Shorts to generate (default 5)")
    parser.add_argument("--min-sec", type=float, default=24.0, help="Minimum source clip length")
    parser.add_argument("--max-sec", type=float, default=55.0, help="Maximum source clip length")
    parser.add_argument("--whisper-model", default="base.en", help="faster-whisper model name")
    parser.add_argument("--payoff-text", default="", help="Optional climax caption text (empty = none)")
    parser.add_argument("--watermark", default="", help="Optional subtle bottom watermark @handle")
    parser.add_argument(
        "--style",
        default="style_speedshor7s",
        choices=sorted(STYLE_PRESETS.keys()),
        help="Editing style preset (default style_speedshor7s matches leJHROpTll8 reference)",
    )
    parser.add_argument(
        "--engine",
        default="ffmpeg",
        choices=("ffmpeg", "bloodmotion", "hyperframes"),
        help="Render engine: ffmpeg (fast), bloodmotion (no-browser HTML+GSAP 7x faster), or hyperframes (legacy Chrome)",
    )
    parser.add_argument(
        "--flat-output",
        action="store_true",
        help="Write MP4s and result.json directly into --out-dir (for GitHub Actions)",
    )
    parser.add_argument(
        "--info-json",
        type=Path,
        default=None,
        help="Optional yt-dlp .info.json (heatmap, title, id) for local source MP4",
    )
    parser.add_argument(
        "--auto-clips-by-duration",
        action="store_true",
        help="Auto-select clip count from real video duration (<=2m: 1, 2-15m: 2, >15m: 5)",
    )
    args = parser.parse_args()

    run_pipeline(
        source=args.source,
        out_dir=args.out_dir,
        cookies=args.cookies,
        bgm=args.bgm,
        top_n=args.top_n,
        min_sec=args.min_sec,
        max_sec=args.max_sec,
        whisper_model=args.whisper_model,
        payoff_text=args.payoff_text,
        style_name=args.style,
        flat_output=args.flat_output,
        info_json=args.info_json,
        watermark=args.watermark,
        render_engine=args.engine,
        auto_clips_by_duration=args.auto_clips_by_duration,
    )


if __name__ == "__main__":
    main()
