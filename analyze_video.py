"""Frame-by-frame and cut-by-cut analyzer for reference YouTube editing styles."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
from scenedetect import ContentDetector, SceneManager, open_video


def probe_video(video_path: Path) -> dict:
    """Return stream metadata (resolution, fps, duration) using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def detect_cuts(video_path: Path, threshold: float = 27.0) -> list[dict]:
    """Detect shot boundaries/jump cuts and return start/end timestamps."""
    video = open_video(str(video_path))
    scene_manager = SceneManager()
    scene_manager.add_detector(ContentDetector(threshold=threshold))
    scene_manager.detect_scenes(video)
    scenes = scene_manager.get_scene_list()
    return [
        {
            "index": idx,
            "start_sec": round(start.get_seconds(), 3),
            "end_sec": round(end.get_seconds(), 3),
            "duration_sec": round(end.get_seconds() - start.get_seconds(), 3),
            "start_frame": start.get_frames(),
            "end_frame": end.get_frames(),
        }
        for idx, (start, end) in enumerate(scenes)
    ]


def extract_frames(
    video_path: Path,
    out_dir: Path,
    timestamps_sec: list[float],
) -> list[Path]:
    """Extract exact frames at the requested timestamps for visual inspection."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    saved_paths: list[Path] = []
    try:
        for ts in timestamps_sec:
            frame_idx = max(0, int(round(ts * fps)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok:
                continue
            out_path = out_dir / f"frame_{ts:07.2f}s_f{frame_idx}.png"
            cv2.imwrite(str(out_path), frame)
            saved_paths.append(out_path)
    finally:
        cap.release()
    return saved_paths


def compute_audio_peaks(video_path: Path, bin_ms: int = 200) -> list[dict]:
    """Compute RMS audio energy per time bin to locate loudness spikes."""
    sample_rate = 16000
    cmd = [
        "ffmpeg",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True)
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    samples_per_bin = max(1, int(sample_rate * (bin_ms / 1000.0)))
    usable = (len(samples) // samples_per_bin) * samples_per_bin
    if usable == 0:
        return []

    chunks = samples[:usable].reshape(-1, samples_per_bin)
    rms = np.sqrt(np.mean(chunks**2, axis=1))
    return [
        {"time_sec": round(i * (bin_ms / 1000.0), 2), "rms": round(float(val), 5)}
        for i, val in enumerate(rms)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze editing structure of a video.")
    parser.add_argument("video", type=Path, help="Path to local MP4/MKV video file.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("analysis_output"),
        help="Directory for extracted frames and JSON report.",
    )
    parser.add_argument(
        "--focus-start",
        type=float,
        default=65.0,
        help="Start second for dense 1-sec frame sampling.",
    )
    parser.add_argument(
        "--focus-end",
        type=float,
        default=95.0,
        help="End second for dense 1-sec frame sampling.",
    )
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    metadata = probe_video(args.video)
    cuts = detect_cuts(args.video)
    audio_rms = compute_audio_peaks(args.video)

    cut_timestamps = [c["start_sec"] + 0.1 for c in cuts[:40]]
    focus_timestamps = [
        float(t) for t in range(int(args.focus_start), int(args.focus_end) + 1)
    ]
    all_timestamps = sorted(set(cut_timestamps + focus_timestamps))
    frames = extract_frames(args.video, args.out_dir / "frames", all_timestamps)

    report = {
        "video": str(args.video),
        "streams": metadata.get("streams", []),
        "format": metadata.get("format", {}),
        "total_cuts_detected": len(cuts),
        "cuts": cuts,
        "top_audio_peaks": sorted(
            audio_rms, key=lambda x: x["rms"], reverse=True
        )[:25],
        "extracted_frames_count": len(frames),
    }
    report_path = args.out_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved report to {report_path} ({len(cuts)} cuts, {len(frames)} frames).")


if __name__ == "__main__":
    main()
