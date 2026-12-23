"""Multi-signal viral clip & smart pause-aligned boundary detector."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class HighlightClip:
    """A candidate Shorts segment with smart cut boundaries, payoff peak, and synced cues."""

    index: int
    start_sec: float
    end_sec: float
    payoff_sec: float
    score: float
    beat_cues: list[dict]
    zoom_cues: list[float] = field(default_factory=list)
    scene_cuts: list[float] = field(default_factory=list)


def detect_scene_cuts_ffmpeg(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    threshold: float = 0.28,
    min_gap_sec: float = 1.6,
    max_cuts: int = 8,
) -> list[float]:
    """Detect REAL visual scene/camera cuts (relative seconds inside [start_sec, end_sec])."""
    dur = max(0.5, end_sec - start_sec)
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "info",
                "-ss",
                f"{start_sec:.3f}",
                "-t",
                f"{dur:.3f}",
                "-i",
                str(video_path),
                "-vf",
                f"select='gt(scene,{threshold:.2f})',showinfo",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=45,
        )
    except Exception:
        return []

    cuts: list[float] = []
    for m in re.finditer(r"pts_time:([0-9.]+)", proc.stderr or ""):
        t = round(float(m.group(1)), 3)
        if t < 0.45 or t > dur - 0.8:
            continue
        if not cuts or (t - cuts[-1]) >= min_gap_sec:
            cuts.append(t)
        if len(cuts) >= max_cuts:
            break
    return cuts


def extract_audio_features(
    media_path: Path,
    bin_sec: float = 0.25,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Extract RMS loudness and high-energy excitement (RMS * ZCR) curves via ffmpeg."""
    sample_rate = 16000
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(media_path),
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
        empty = np.array([0.0], dtype=np.float32)
        return empty, empty, 0.0

    chunks = samples[:usable].reshape(-1, step)
    rms = np.sqrt(np.mean(chunks**2, axis=1)).astype(np.float32)
    # Zero-crossing rate highlights screams, laughter, barking, and sharp vocal reactions
    signs = np.signbit(chunks)
    zcr = np.mean(signs[:, 1:] != signs[:, :-1], axis=1).astype(np.float32)
    excitement = (rms * (0.4 + zcr)).astype(np.float32)
    duration = usable / sample_rate
    return rms, excitement, duration


def extract_audio_rms(media_path: Path, bin_sec: float = 0.25) -> tuple[np.ndarray, float]:
    """Compatibility helper returning (rms_curve, duration)."""
    rms, _, duration = extract_audio_features(media_path, bin_sec=bin_sec)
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


def _find_pause_start(
    rms: np.ndarray,
    peak_t: float,
    min_clip_sec: float,
    max_clip_sec: float,
    bin_sec: float,
) -> float:
    """Choose start time on a natural speech pause inside [peak-max, peak-min] window."""
    tail_sec = 1.2
    earliest_t = max(0.0, peak_t + tail_sec - max_clip_sec)
    latest_t = max(0.0, peak_t + tail_sec - min_clip_sec)
    if latest_t <= earliest_t + bin_sec:
        return round(earliest_t, 2)

    s_idx = int(earliest_t / bin_sec)
    e_idx = min(len(rms) - 1, int(latest_t / bin_sec))
    if e_idx <= s_idx:
        return round(earliest_t, 2)

    # Prefer a quiet dip near ~30-36s before the payoff so setup + buildup + payoff form a complete story arc
    window = rms[s_idx : e_idx + 1]
    sweet_t = max(earliest_t, peak_t - 34.0)
    dist_penalty = np.abs((np.arange(s_idx, e_idx + 1) * bin_sec) - sweet_t) * 0.004
    best_local = int(np.argmin(_normalize(window) + dist_penalty))
    return round((s_idx + best_local) * bin_sec, 2)


def find_viral_clips(
    media_path: Path,
    info: dict | None = None,
    top_n: int = 5,
    min_clip_sec: float = 24.0,
    max_clip_sec: float = 55.0,
    bin_sec: float = 0.25,
) -> list[HighlightClip]:
    """Select top-N non-overlapping high-engagement clips with natural pause start/end."""
    rms, excitement, duration = extract_audio_features(media_path, bin_sec=bin_sec)
    if duration <= 1.0:
        return []

    if duration <= max_clip_sec:
        peak_idx = int(np.argmax(excitement))
        payoff = min(max(peak_idx * bin_sec, duration * 0.55), max(0.5, duration - 1.2))
        cues = _detect_beat_cues(rms, 0.0, duration, payoff, bin_sec)
        zooms = _detect_zoom_cues(excitement, 0.0, payoff, bin_sec)
        return [
            HighlightClip(
                0,
                0.0,
                round(duration, 2),
                round(payoff, 2),
                round(float(excitement[peak_idx]), 4),
                cues,
                zooms,
            )
        ]

    rms_norm = _normalize(rms)
    exc_norm = _normalize(excitement)
    onset_diff = np.maximum(0.0, np.diff(rms_norm, prepend=rms_norm[0]))
    onset_norm = _normalize(onset_diff)
    heatmap = (info or {}).get("heatmap")
    hm_norm = _map_heatmap_to_bins(heatmap, len(rms_norm), bin_sec)

    if heatmap:
        combined = 0.30 * rms_norm + 0.17 * exc_norm + 0.18 * onset_norm + 0.35 * hm_norm
    else:
        combined = 0.45 * rms_norm + 0.30 * exc_norm + 0.25 * onset_norm

    kernel = np.array([0.15, 0.25, 0.4, 0.25, 0.15], dtype=np.float32)
    smoothed = np.convolve(combined, kernel, mode="same")

    order = np.argsort(smoothed)[::-1]
    selected: list[HighlightClip] = []
    occupied: list[tuple[float, float]] = []

    for idx in order:
        if len(selected) >= top_n:
            break
        peak_t = idx * bin_sec
        # Ensure enough room before peak for a meaningful hook/setup
        if peak_t < min_clip_sec * 0.7:
            continue

        start_t = _find_pause_start(rms, peak_t, min_clip_sec, max_clip_sec, bin_sec)
        end_t = min(duration, round(peak_t + 1.2, 2))
        if end_t - start_t < min_clip_sec:
            start_t = max(0.0, round(end_t - min_clip_sec, 2))
        if end_t - start_t < 6.0:
            continue

        if any(not (end_t <= os + 2.0 or start_t >= oe - 2.0) for os, oe in occupied):
            continue

        occupied.append((start_t, end_t))
        cues = _detect_beat_cues(rms, start_t, end_t, peak_t, bin_sec)
        zooms = _detect_zoom_cues(excitement, start_t, peak_t, bin_sec)
        selected.append(
            HighlightClip(
                index=len(selected),
                start_sec=start_t,
                end_sec=end_t,
                payoff_sec=round(peak_t, 2),
                score=round(float(smoothed[idx]), 4),
                beat_cues=cues,
                zoom_cues=zooms,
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
    """Detect up to 4 REAL sharp audio onset spikes (jumps in loudness, not steady talking)."""
    s_idx = int((start_sec + 0.8) / bin_sec)
    p_idx = max(s_idx + 1, int((payoff_sec - 1.4) / bin_sec))
    seg = rms[s_idx:p_idx]
    if len(seg) < 8:
        return []

    # Sharp positive onset delta finds screams, laughs, drops, claps & impacts!
    onset = np.maximum(0.0, np.diff(seg, prepend=seg[0]))
    score = 0.65 * _normalize(onset) + 0.35 * _normalize(seg)
    order = np.argsort(score)[::-1]

    picked_t: list[float] = []
    min_gap = max(2.2, (payoff_sec - start_sec) / 6.5)
    for idx in order:
        if len(picked_t) >= 4:
            break
        t = round((s_idx + int(idx)) * bin_sec - start_sec, 2)
        if all(abs(t - prev) >= min_gap for prev in picked_t):
            picked_t.append(t)
    picked_t.sort()

    styles = [
        ("pink", "whoosh", "#FF3BD4"),
        ("yellow", "shutter", "#FFD900"),
        ("red", "boom", "#FF1E1E"),
        ("green", "ding", "#2BFF1A"),
    ]
    cues: list[dict] = []
    for t, (label, sfx, color_hex) in zip(picked_t, styles):
        cues.append(
            {
                "rel_sec": max(0.5, t),
                "flash_color": label,
                "color_hex": color_hex,
                "sfx": sfx,
            }
        )
    return cues


def _detect_zoom_cues(
    excitement: np.ndarray,
    start_sec: float,
    payoff_sec: float,
    bin_sec: float,
) -> list[float]:
    """Pick up to 4 sharp vocal-excitement spikes (min 2.4s apart) for synced punch-in zooms."""
    s_idx = int((start_sec + 1.2) / bin_sec)
    p_idx = int((payoff_sec - 1.4) / bin_sec)
    if p_idx - s_idx < 10:
        return []
    seg = excitement[s_idx:p_idx]
    onset = np.maximum(0.0, np.diff(seg, prepend=seg[0]))
    score = 0.6 * _normalize(onset) + 0.4 * _normalize(seg)
    order = np.argsort(score)[::-1]

    out: list[float] = []
    for idx in order:
        if len(out) >= 4:
            break
        t = round((s_idx + int(idx)) * bin_sec - start_sec, 2)
        if all(abs(t - prev) >= 2.4 for prev in out):
            out.append(t)
    out.sort()
    return out
