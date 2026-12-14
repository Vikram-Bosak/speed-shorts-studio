"""SFX and BGM resolution with clean synthesized fallback WAVs."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .config import BGM_DIR, SFX_DIR

SAMPLE_RATE = 44100


def _write_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return path


def _synth_boom(duration: float = 0.85) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    freq = 110.0 * np.exp(-5.0 * t) + 34.0
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    env = np.exp(-3.8 * t) * np.minimum(1.0, t / 0.008)
    sub = np.sin(phase) * env
    punch = np.tanh(2.5 * sub)
    return 0.9 * punch


def _synth_ding(duration: float = 0.75) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    env = np.exp(-5.5 * t) * np.minimum(1.0, t / 0.004)
    tone = 0.65 * np.sin(2 * np.pi * 1567.98 * t) + 0.35 * np.sin(2 * np.pi * 3135.96 * t)
    return tone * env * 0.8


def _synth_whoosh(duration: float = 0.45) -> np.ndarray:
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 1, n)
    # Simple moving-average sweep approximation
    kernel_len = 25
    smooth = np.convolve(noise, np.ones(kernel_len) / kernel_len, mode="same")
    env = np.sin(np.pi * t / duration) ** 1.5
    return smooth * env * 0.65


def ensure_default_sfx() -> dict[str, Path]:
    """Return paths to boom, ding, and whoosh SFX (using user files if placed in assets/sfx)."""
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    defaults = {
        "boom": (SFX_DIR / "boom.wav", _synth_boom),
        "ding": (SFX_DIR / "ding.wav", _synth_ding),
        "whoosh": (SFX_DIR / "whoosh.wav", _synth_whoosh),
    }
    resolved: dict[str, Path] = {}
    for name, (default_path, synth_fn) in defaults.items():
        custom = sorted(
            p for p in SFX_DIR.glob(f"*{name}*")
            if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}
        )
        if custom:
            resolved[name] = custom[0]
            continue
        if not default_path.exists():
            _write_wav(default_path, synth_fn())
        resolved[name] = default_path
    return resolved


def find_bgm(explicit_bgm: Path | None = None) -> Path | None:
    """Return user-provided BGM or first audio file found in assets/bgm."""
    if explicit_bgm and explicit_bgm.exists():
        return explicit_bgm
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    tracks = sorted(
        p for p in BGM_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}
    )
    return tracks[0] if tracks else None
