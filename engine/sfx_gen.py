"""Punchy viral SFX & BGM resolution with rich synthesized fallback WAVs.

Generates 6 studio-grade WAVs if custom files aren't dropped in assets/sfx/:
- boom.wav   : heavy layered Vine Boom (sub-bass pitch drop + punch saturation)
- whoosh.wav : swept stereo-feel air swoosh for transitions & flashes
- ding.wav   : bright metallic bell chime with harmonic shimmer
- pop.wav    : snappy high-energy micro-click/pop for caption slams
- hit.wav    : tight punchy thump for punch-in zooms & cuts
- riser.wav  : 1.2s dramatic tension riser leading into the slow-mo climax
"""

from __future__ import annotations

import math
import random
import wave
from pathlib import Path

SAMPLE_RATE = 44100


def _write_wav(path: Path, samples: list[float]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, s))
        n = int(round(v * 32767.0))
        buf.extend(n.to_bytes(2, byteorder="little", signed=True))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(buf))
    return path


def _synth_boom(duration: float = 1.05) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    out: list[float] = []
    phase = 0.0
    sub_phase = 0.0
    rng = random.Random(7)
    for i in range(n):
        t = i / SAMPLE_RATE
        # Heavy Vine-Boom style pitch drop 135Hz -> 32Hz
        freq = 103.0 * math.exp(-6.2 * t) + 32.0
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        sub_phase += 2.0 * math.pi * (freq * 0.52) / SAMPLE_RATE
        attack = min(1.0, t / 0.005)
        env = math.exp(-3.1 * t) * attack
        raw = 0.72 * math.sin(phase) + 0.36 * math.sin(sub_phase)
        # Initial click transient for phone speaker punch
        if t < 0.035:
            raw += 0.25 * math.exp(-t / 0.008) * (rng.random() * 2.0 - 1.0)
        out.append(0.95 * math.tanh(2.8 * raw * env))
    return out


def _synth_whoosh(duration: float = 0.42) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    rng = random.Random(42)
    lp = 0.0
    lp2 = 0.0
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = t / duration
        # Swept bandpass approximation: low -> bright -> low
        cutoff = 0.04 + 0.48 * math.sin(math.pi * u) ** 1.2
        noise = rng.random() * 2.0 - 1.0
        lp += cutoff * (noise - lp)
        lp2 += (cutoff * 0.35) * (lp - lp2)
        band = lp - lp2
        env = math.sin(math.pi * u) ** 1.35
        # Subtle tonal sweep layer
        sweep_tone = 0.14 * math.sin(2.0 * math.pi * (180.0 + 780.0 * u * u) * t)
        out.append(max(-1.0, min(1.0, (band * 2.4 + sweep_tone) * env)))
    return out


def _synth_ding(duration: float = 0.85) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.exp(-4.8 * t) * min(1.0, t / 0.003)
        env_hi = math.exp(-8.5 * t) * min(1.0, t / 0.002)
        s = (
            0.55 * math.sin(2.0 * math.pi * 1567.98 * t)
            + 0.30 * math.sin(2.0 * math.pi * 3135.96 * t) * env_hi
            + 0.18 * math.sin(2.0 * math.pi * 4703.94 * t) * env_hi
        )
        out.append(0.85 * math.tanh(1.6 * s * env))
    return out


def _synth_pop(duration: float = 0.14) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        # Upward snappy bubble/caption pop 240Hz -> 690Hz
        freq = 240.0 + 450.0 * min(1.0, t / 0.04)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = math.exp(-28.0 * t) * min(1.0, t / 0.002)
        out.append(0.82 * math.sin(phase) * env)
    return out


def _synth_hit(duration: float = 0.28) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    rng = random.Random(19)
    phase = 0.0
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        # Tight chest-punch impact 190Hz -> 48Hz
        freq = 142.0 * math.exp(-18.0 * t) + 48.0
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = math.exp(-11.5 * t) * min(1.0, t / 0.002)
        snap = 0.30 * math.exp(-t / 0.009) * (rng.random() * 2.0 - 1.0)
        out.append(0.92 * math.tanh(2.5 * (math.sin(phase) * env + snap)))
    return out


def _synth_riser(duration: float = 1.25) -> list[float]:
    n = int(SAMPLE_RATE * duration)
    rng = random.Random(99)
    phase = 0.0
    lp = 0.0
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = t / duration
        # Smooth upward pitch + filtered noise crescendo into payoff
        freq = 120.0 * (2.0 ** (2.6 * u))
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        noise = rng.random() * 2.0 - 1.0
        lp += (0.04 + 0.55 * u * u) * (noise - lp)
        env = (u ** 1.8) * (1.0 - 0.12 * max(0.0, (u - 0.96) / 0.04))
        out.append(0.75 * math.tanh(1.8 * (0.45 * math.sin(phase) + 0.75 * lp) * env))
    return out


def ensure_default_sfx(force_regen: bool = False) -> dict[str, Path]:
    """Return paths to all 6 viral SFX WAVs (preferring user files in assets/sfx)."""
    from .config import SFX_DIR

    SFX_DIR.mkdir(parents=True, exist_ok=True)
    defaults = {
        "boom": (SFX_DIR / "boom.wav", _synth_boom),
        "whoosh": (SFX_DIR / "whoosh.wav", _synth_whoosh),
        "ding": (SFX_DIR / "ding.wav", _synth_ding),
        "pop": (SFX_DIR / "pop.wav", _synth_pop),
        "hit": (SFX_DIR / "hit.wav", _synth_hit),
        "riser": (SFX_DIR / "riser.wav", _synth_riser),
    }
    resolved: dict[str, Path] = {}
    for name, (default_path, synth_fn) in defaults.items():
        if not force_regen:
            custom = sorted(
                p for p in SFX_DIR.glob(f"*{name}*")
                if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}
            )
            if custom:
                resolved[name] = custom[0]
                continue
        if force_regen or not default_path.exists():
            _write_wav(default_path, synth_fn())
        resolved[name] = default_path
    return resolved


def find_bgm(explicit_bgm: Path | None = None) -> Path | None:
    """Return user-provided BGM or first audio file found in assets/bgm."""
    from .config import BGM_DIR

    if explicit_bgm and explicit_bgm.exists():
        return explicit_bgm
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    tracks = sorted(
        p for p in BGM_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}
    )
    return tracks[0] if tracks else None
