"""Viral clip & payoff peak detector combining YouTube heatmap + audio energy spikes."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class HighlightClip:
    """A candidate Shorts segment with its detected climax and emotional beat cues."""

    index: int
    start_sec: float
    end_sec: float
    payoff_sec: float
    score: float
    beat_cues: list[dict]


def extract_audio_rms(video_path: Path, bin_sec: float = 0.25) -> tuple[np.ndarray, float]:
    """Extract normalized RMS energy curve at bin_sec resolution via ffmpeg."""
    sample_rate = 16000
    cmd = [
        "ffmpeg",
        "-v",
        "error",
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
    step = max(1, int(sample_rate * bin_sec))
    usable = (len(samples) // step) * step
    if usable == 0:
        return np.array([0.0], dtype=np.float32), 0.0

    chunks = samples[:usable].reshape(-1, step)
    rms = np.sqrt(np.mean(chunks**2, axis=1))
    duration = usable / sample_rate
    return rms, duration


def _normalize(arr: np.ndarray) -> np.ndarray:
    if len(arr) == 0:
        return arr
    hi = float(np.percentile(arr, 99))
    lo = float(np.percentile(arr, 10))
    if hi <= lo + 1e-8:
        return np.zeros_like(arr)
    return np.clip((arr - lo) / (hi - lo), 0.0, 1.5)


def _map_heatmap_to_bins(heatmap: list[dict] | None, num_bins: int, bin_sec: float) -> np.ndarray:
    scores = np.zeros(num_bins, dtype=np.float32)
    if not heatmap:
        return scores
    for entry in heatmap:
        s_idx = max(0, int(entry.get("start_time", 0.0) / bin_sec))
        e_idx = min(num_bins, int(np.ceil(entry.get("end_time", 0.0) / bin_sec)))
        val = float(entry.get("value", 0.0))
        if e_idx > s_idx:
            scores[s_idx:e_idx] = np.maximum(scores[s_idx:e_idx], val)
    return _normalize(scores)


def find_viral_clips(
    video_path: Path,
    info: dict | None = None,
    top_n: int = 3,
    min_clip_sec: float = 14.0,
    max_clip_sec: float = 35.0,
    bin_sec: float = 0.25,
) -> list[HighlightClip]:
    """Select top-N non-overlapping high-energy clips ending shortly after their climax."""
    rms, duration = extract_audio_rms(video_path, bin_sec=bin_sec)
    if duration <= 1.0:
        return []

    target_dur = min(max_clip_sec, max(min_clip_sec, duration * 0.85)) if duration < max_clip_sec else min(24.0, max_clip_sec)
    if duration <= max_clip_sec:
        peak_idx = int(np.argmax(rms))
        payoff = min(max(peak_idx * bin_sec, duration * 0.55), max(0.5, duration - 1.2))
        cues = _detect_beat_cues(rms, 0.0, duration, payoff, bin_sec)
        return [HighlightClip(0, 0.0, round(duration, 2), round(payoff, 2), float(rms[peak_idx]), cues)]

    rms_norm = _normalize(rms)
    # Spike delta rewards sudden screams, drops, or laughs after quieter buildup
    rms_diff = np.maximum(0.0, np.diff(rms_norm, prepend=rms_norm[0]))
    heatmap = (info or {}).get("heatmap")
    hm_norm = _map_heatmap_to_bins(heatmap, len(rms_norm), bin_sec)

    if heatmap:
        combined = 0.45 * rms_norm + 0.20 * _normalize(rms_diff) + 0.35 * hm_norm
    else:
        combined = 0.70 * rms_norm + 0.30 * _normalize(rms_diff)

    # Smooth slightly to avoid single-frame click noise, keep peaks sharp
    kernel = np.array([0.15, 0.25, 0.4, 0.25, 0.15], dtype=np.float32)
    smoothed = np.convolve(combined, kernel, mode="same")

    # Sort candidate payoff peaks descending; ensure payoff sits around 80% of clip
    min_gap_bins = int(target_dur / bin_sec)
    order = np.argsort(smoothed)[::-1]
    selected: list[HighlightClip] = []
    occupied: list[tuple[float, float]] = []

    for idx in order:
        if len(selected) >= top_n:
            break
        peak_t = idx * bin_sec
        # Leave buildup before payoff and short reaction tail after payoff
        start_t = max(0.0, peak_t - target_dur * 0.82)
        end_t = min(duration, start_t + target_dur)
        if end_t - start_t < min_clip_sec:
            start_t = max(0.0, end_t - min_clip_sec)
        if end_t - start_t < 4.0:
            continue

        # Enforce non-overlap
        if any(not (end_t <= os + 1.0 or start_t >= oe - 1.0) for os, oe in occupied):
            continue

        occupied.append((start_t, end_t))
        cues = _detect_beat_cues(rms, start_t, end_t, peak_t, bin_sec)
        selected.append(
            HighlightClip(
                index=len(selected),
                start_sec=round(start_t, 2),
                end_sec=round(end_t, 2),
                payoff_sec=round(peak_t, 2),
                score=round(float(smoothed[idx]), 4),
                beat_cues=cues,
            )
        )

    return selected


def _detect_beat_cues(
    rms: np.ndarray,
    start_sec: float,
    end_sec: float,
    payoff_sec: float,
    bin_sec: float,
) -> list[dict]:
    """Pick up to 3 buildup beats before payoff for color-flash + SFX sync."""
    s_idx = int(start_sec / bin_sec)
    p_idx = max(s_idx + 1, int((payoff_sec - 1.0) / bin_sec))
    seg = rms[s_idx:p_idx]
    if len(seg) < 6:
        return []

    # Divide pre-payoff into 3 zones (early yellow/whoosh, mid red/boom, pre-payoff green/ding)
    thirds = np.array_split(np.arange(len(seg)), 3)
    styles = [
        ("yellow", "whoosh", "#FFE600"),
        ("red", "boom", "#D02B2B"),
        ("green", "ding", "#39FF14"),
    ]
    cues: list[dict] = []
    for zone, (label, sfx, color_hex) in zip(thirds, styles):
        if len(zone) == 0:
            continue
        local_idx = int(zone[int(np.argmax(seg[zone]))])
        abs_t = round((s_idx + local_idx) * bin_sec - start_sec, 2)
        cues.append(
            {
                "rel_sec": max(0.3, abs_t),
                "flash_color": label,
                "color_hex": color_hex,
                "sfx": sfx,
            }
        )
    return cues
