"""Configuration and style presets modeled on analyzed viral editing workflows."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
SFX_DIR = ASSETS_DIR / "sfx"
BGM_DIR = ASSETS_DIR / "bgm"
OUTPUT_DIR = ROOT_DIR / "output"
NODE_BIN = "/tools/node/bin/node" if Path("/tools/node/bin/node").exists() else (shutil.which("node") or "node")


@dataclass
class EditStyleConfig:
    """Visual, pacing, and audio settings for a Shorts editing preset."""

    name: str = "speed_hype"
    description: str = "IShowSpeed / DeagzzzShorts viral style"

    width: int = 1080
    height: int = 1920
    fps: int = 60

    # Framing & tracking (Section 2: Position & Track)
    crop_zoom_bias: float = 1.08
    tracking_ema_alpha: float = 0.14
    tracking_sample_fps: float = 6.0

    # Captions (Section 3: Text & Captions Animations)
    font_name: str = "LEMON MILK Bold"
    fallback_font: str = "Liberation Sans"
    font_size_ass: int = 52
    shadow_distance: float = 5.0
    caption_max_words: int = 3
    caption_max_chars: int = 18
    caption_zoom_end: float = 1.10

    # Emotion palette (Hex RGB)
    color_normal: str = "#FFFFFF"
    color_action: str = "#00D4FF"
    color_hype: str = "#D02B2B"
    color_success: str = "#39FF14"
    color_warn: str = "#FFE600"

    # Visual triggers & Payoff (Sections 4 & 5)
    enable_color_flashes: bool = True
    enable_punch_zooms: bool = True
    slowmo_factor: float = 0.2  # 0.2x speed = 5x duration
    slowmo_source_window_sec: float = 0.8
    shake_strength_px: int = 18
    shake_freq_hz: float = 22.0
    berlin_saturation: float = 0.38
    berlin_contrast: float = 1.18

    # Audio mixing (Section 4: Visuals & Sound Design)
    bgm_volume_db: float = -9.5
    sfx_volume_db: float = -3.0

    # Clip selection
    min_clip_sec: float = 12.0
    max_clip_sec: float = 34.0
    top_n_clips: int = 2
    long_video_threshold_sec: float = 480.0  # >8 min uses 2-stage audio-first + section HD download
    whisper_model: str = "base.en"
    custom_font_dirs: list[Path] = field(default_factory=lambda: [FONTS_DIR])
