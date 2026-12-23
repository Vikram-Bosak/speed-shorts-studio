"""End-to-end CLI pipeline: YouTube URL or local video -> viral Shorts + live GitHub logs."""

from __future__ import annotations

import argparse
import json
import shutil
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
)
from .highlight_finder import HighlightClip, extract_audio_rms, find_viral_clips
from .live_logger import LiveActivityLogger
from .presets import STYLE_PRESETS, get_style_preset
from .renderer_ffmpeg import render_short_ffmpeg
from .renderer_hyperframes import render_short_hyperframes
from .tracker import track_subject_crop


def run_pipeline(
    source: str,
    out_dir: Path | None = None,
    cookies: Path | None = None,
    bgm: Path | None = None,
    top_n: int = 5,
    min_sec: float = 24.0,
    max_sec: float = 55.0,
    whisper_model: str = "base.en",
    payoff_text: str = "*BRO GOT HUMBLED*",
    style_name: str = "speed_hype",
    flat_output: bool = False,
    info_json: Path | None = None,
    watermark: str = "",
    render_engine: str = "ffmpeg",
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
            logger.log(f"Fetching YouTube metadata & heatmap: {source}", force_flush=True)
            try:
                info = fetch_youtube_info(source, downloads_dir, cookies_path=cookies, log_fn=log_cb)
            except Exception as exc:
                logger.log(f"ERROR: {exc}", force_flush=True)
                raise
            project_id = info.get("id", "youtube_video")
            video_title = info.get("title", project_id)
            duration = float(info.get("duration") or 0.0)

            if duration > style.long_video_threshold_sec:
                two_stage_sections = True
                logger.log(
                    f"Long video ({duration / 60:.1f} min) -> downloading lightweight audio for fast scan...",
                    force_flush=True,
                )
                scan_media_path = download_audio_only(
                    source, downloads_dir, project_id, cookies_path=cookies, log_fn=log_cb
                )
                logger.log(f"Downloaded audio scan: {scan_media_path.name}", force_flush=True)
            else:
                logger.log(f"Downloading YouTube source: {video_title}", force_flush=True)
                scan_media_path, info = download_youtube_video(
                    source, downloads_dir, cookies_path=cookies, log_fn=log_cb
                )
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

    logger.log(f"Analyzing audio excitement & YouTube heatmap ({style.name})...", force_flush=True)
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

    logger.log(f"Selected {len(clips)} viral clip(s) for editing.", force_flush=True)

    results: list[dict] = []
    for clip in clips:
        idx_num = clip.index + 1
        orig_start, orig_end = clip.start_sec, clip.end_sec

        if two_stage_sections:
            logger.log(
                f"Clip {idx_num}/{len(clips)}: downloading HD section {orig_start:.1f}s -> {orig_end:.1f}s...",
                force_flush=True,
            )
            clip_video_path = download_youtube_section(
                source,
                downloads_dir,
                f"{project_id}_sec_{idx_num:02d}",
                orig_start,
                orig_end,
                cookies_path=cookies,
                log_fn=lambda m: logger.log(m, force_flush=True),
            )
            local_clip: HighlightClip = replace(
                clip,
                start_sec=0.0,
                end_sec=round(orig_end - orig_start, 2),
                payoff_sec=round(clip.payoff_sec - orig_start, 2),
            )
            local_rms, _ = extract_audio_rms(clip_video_path, bin_sec=0.25)
        else:
            clip_video_path = scan_media_path
            local_clip = clip
            local_rms = rms_curve

        logger.log(
            f"Clip {idx_num}/{len(clips)}: tracking subject ({orig_start:.1f}s -> {orig_end:.1f}s, payoff @ {clip.payoff_sec:.1f}s)...",
            force_flush=True,
        )
        crop_plan = track_subject_crop(
            clip_video_path,
            local_clip.start_sec,
            local_clip.end_sec,
            target_aspect=style.width / style.height,
            sample_fps=style.tracking_sample_fps,
            ema_alpha=style.tracking_ema_alpha,
            zoom_bias=style.crop_zoom_bias,
        )

        logger.log(f"Clip {idx_num}/{len(clips)}: transcribing word-level captions ({style.whisper_model})...", force_flush=True)
        captions = transcribe_clip_captions(
            clip_video_path,
            local_clip.start_sec,
            local_clip.end_sec,
            rms_curve=local_rms,
            rms_bin_sec=0.25,
            style=style,
        )

        engine_label = "HyperFrames (HTML+GSAP)" if render_engine == "hyperframes" else "FFmpeg Pro"
        logger.log(f"Clip {idx_num}/{len(clips)}: {engine_label} rendering {style.width}x{style.height} @ {style.fps}fps...", force_flush=True)
        out_name = f"{project_id}_short_{idx_num:02d}.mp4" if flat_output else f"short_{idx_num:02d}.mp4"
        out_mp4 = target_out / out_name
        if render_engine == "hyperframes":
            meta = render_short_hyperframes(
                video_path=clip_video_path,
                clip=local_clip,
                crop_plan=crop_plan,
                captions=captions,
                work_dir=work_dir,
                out_mp4=out_mp4,
                style=style,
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
                style=style,
                bgm_path=bgm,
                payoff_text=payoff_text,
            )
        meta["filename"] = out_mp4.name
        meta["start_sec"] = orig_start
        meta["end_sec"] = orig_end
        meta["score"] = clip.score
        meta["style"] = style.name

        timeline_path = target_out / f"short_{idx_num:02d}_timeline.json"
        timeline_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        meta["timeline_json"] = str(timeline_path)
        results.append(meta)
        logger.log(f"Rendered {out_mp4.name} ({meta['duration_sec']}s)", force_flush=True)

        if clip.index == 0:
            remotion_pub = ROOT_DIR / "remotion" / "public"
            remotion_pub.mkdir(parents=True, exist_ok=True)
            shutil.copy2(meta["tracked_base_mp4"], remotion_pub / "clip.mp4")
            remotion_meta = dict(meta)
            remotion_meta["videoSrc"] = "clip.mp4"
            (remotion_pub / "timeline.json").write_text(
                json.dumps(remotion_meta, indent=2), encoding="utf-8"
            )

    summary = {
        "status": "success",
        "video_id": project_id,
        "title": video_title,
        "style": style.name,
        "output_filename": results[0]["filename"],
        "clips": [
            {
                "index": i + 1,
                "filename": r["filename"],
                "duration_sec": r["duration_sec"],
                "start_sec": r["start_sec"],
                "end_sec": r["end_sec"],
                "payoff_rel_sec": r["payoff_rel_sec"],
                "score": r["score"],
                "captions_count": len(r["captions"]),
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
    parser.add_argument("--payoff-text", default="*BRO GOT HUMBLED*", help="Climax caption text")
    parser.add_argument("--watermark", default="", help="Optional subtle bottom watermark @handle")
    parser.add_argument(
        "--style",
        default="speed_hype",
        choices=sorted(STYLE_PRESETS.keys()),
        help="Editing style preset",
    )
    parser.add_argument(
        "--engine",
        default="ffmpeg",
        choices=("ffmpeg", "hyperframes"),
        help="Render engine: ffmpeg (fast) or hyperframes (HTML+GSAP ultra glow)",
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
    )


if __name__ == "__main__":
    main()
