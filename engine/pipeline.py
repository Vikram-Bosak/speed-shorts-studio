"""End-to-end CLI pipeline: YouTube URL or local video -> viral Shorts + live GitHub logs."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .captions import transcribe_clip_captions
from .config import OUTPUT_DIR, ROOT_DIR, EditStyleConfig
from .downloader import download_youtube_video
from .highlight_finder import extract_audio_rms, find_viral_clips
from .live_logger import LiveActivityLogger
from .renderer_ffmpeg import render_short_ffmpeg
from .tracker import track_subject_crop


def run_pipeline(
    source: str,
    out_dir: Path | None = None,
    cookies: Path | None = None,
    bgm: Path | None = None,
    top_n: int = 2,
    min_sec: float = 14.0,
    max_sec: float = 30.0,
    whisper_model: str = "base.en",
    payoff_text: str = "*BRO GOT HUMBLED*",
    flat_output: bool = False,
) -> dict:
    """Process a YouTube URL or local video path into edited 9:16 60fps Shorts."""
    logger = LiveActivityLogger()
    style = EditStyleConfig(
        top_n_clips=top_n,
        min_clip_sec=min_sec,
        max_clip_sec=max_sec,
        whisper_model=whisper_model,
    )

    is_url = source.startswith(("http://", "https://"))
    if is_url:
        logger.log(f"Downloading YouTube source: {source}", force_flush=True)
        downloads_dir = ROOT_DIR / "downloads"
        video_path, info = download_youtube_video(source, downloads_dir, cookies_path=cookies)
        project_id = info.get("id", "youtube_video")
        video_title = info.get("title", project_id)
        logger.log(f"Downloaded: {video_title} ({video_path.name})", force_flush=True)
    else:
        video_path = Path(source).resolve()
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")
        info_candidate = video_path.with_suffix(".info.json")
        info = json.loads(info_candidate.read_text(encoding="utf-8")) if info_candidate.exists() else {}
        project_id = video_path.stem
        video_title = info.get("title", project_id)

    base_out = out_dir or OUTPUT_DIR
    target_out = base_out if flat_output else (base_out / project_id)
    work_dir = target_out / "_work"
    target_out.mkdir(parents=True, exist_ok=True)

    logger.log(f"Analyzing audio energy & YouTube heatmap for {video_path.name}...", force_flush=True)
    rms_curve, _ = extract_audio_rms(video_path, bin_sec=0.25)
    clips = find_viral_clips(
        video_path,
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
        logger.log(
            f"Clip {idx_num}/{len(clips)}: tracking subject ({clip.start_sec:.1f}s -> {clip.end_sec:.1f}s, payoff @ {clip.payoff_sec:.1f}s)...",
            force_flush=True,
        )
        crop_plan = track_subject_crop(
            video_path,
            clip.start_sec,
            clip.end_sec,
            sample_fps=style.tracking_sample_fps,
            ema_alpha=style.tracking_ema_alpha,
            zoom_bias=style.crop_zoom_bias,
        )

        logger.log(f"Clip {idx_num}/{len(clips)}: transcribing word-level captions ({style.whisper_model})...", force_flush=True)
        captions = transcribe_clip_captions(
            video_path,
            clip.start_sec,
            clip.end_sec,
            rms_curve=rms_curve,
            rms_bin_sec=0.25,
            style=style,
        )

        logger.log(f"Clip {idx_num}/{len(clips)}: FFmpeg rendering 1080x1920 @ 60fps...", force_flush=True)
        out_name = f"{project_id}_short_{idx_num:02d}.mp4" if flat_output else f"short_{idx_num:02d}.mp4"
        out_mp4 = target_out / out_name
        meta = render_short_ffmpeg(
            video_path=video_path,
            clip=clip,
            crop_plan=crop_plan,
            captions=captions,
            work_dir=work_dir,
            out_mp4=out_mp4,
            style=style,
            bgm_path=bgm,
            payoff_text=payoff_text,
        )
        meta["filename"] = out_mp4.name
        meta["start_sec"] = clip.start_sec
        meta["end_sec"] = clip.end_sec
        meta["score"] = clip.score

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
    parser.add_argument("--top-n", type=int, default=2, help="Number of Shorts to generate")
    parser.add_argument("--min-sec", type=float, default=14.0, help="Minimum source clip length")
    parser.add_argument("--max-sec", type=float, default=30.0, help="Maximum source clip length")
    parser.add_argument("--whisper-model", default="base.en", help="faster-whisper model name")
    parser.add_argument("--payoff-text", default="*BRO GOT HUMBLED*", help="Climax caption text")
    parser.add_argument(
        "--flat-output",
        action="store_true",
        help="Write MP4s and result.json directly into --out-dir (for GitHub Actions)",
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
        flat_output=args.flat_output,
    )


if __name__ == "__main__":
    main()
