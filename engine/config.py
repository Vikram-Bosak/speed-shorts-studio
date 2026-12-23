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
    """Visual, pacing, and audio settings for a Shorts editing preset.

    Default geometry matches the 5 analyzed deagzzzshorts reference videos:
    1080x1440 (3:4 wider vertical ratio) @ 60fps, ~24-55s story arc, top 5 clips.
    """

    name: str = "speed_hype"
    description: str = "deagzzzshorts 3:4 viral style (1080x1440 @ 60fps)"

    # Analyzed reference format: 3:4 (1080x1440 @ 60fps) — wider than 9:16 so 2 subjects fit cleanly
    width: int = 1080
    height: int = 1440
    fps: int = 60

    # Framing & tracking
    crop_zoom_bias: float = 1.05
    tracking_ema_alpha: float = 0.14
    tracking_sample_fps: float = 6.0

    # Captions (mixed-color emotion glow positioned slightly below center)
    font_name: str = "LEMON MILK Bold"
    fallback_font: str = "Liberation Sans"
    font_size_ass: int = 58
    shadow_distance: float = 5.5
    caption_max_words: int = 3
    caption_max_chars: int = 20
    caption_zoom_end: float = 1.08
    caption_y_pct: float = 0.56  # slightly below vertical center (matches reference frames)
    watermark_text: str = ""  # optional subtle bottom-center @handle

    # Emotion palette (Hex RGB) — verified from all 5 reference Shorts
    color_normal: str = "#FFFFFF"
    color_action: str = "#39FF14"   # neon green (*PROMISES*, *ENJOYS IT*, *W SPEED*)
    color_hype: str = "#FF2B2B"     # glowing red (shock / conflict / scream)
    color_success: str = "#39FF14"  # wholesome green payoff
    color_warn: str = "#FFE600"     # bright yellow emphasis / hook
    color_pink: str = "#FF3BD4"     # magenta/pink flash wash

    # Visual triggers & Payoff
    enable_color_flashes: bool = True
    enable_bw_flash: bool = True
    enable_punch_zooms: bool = True
    slowmo_factor: float = 0.25  # 0.25x speed = 4x duration
    slowmo_source_window_sec: float = 1.0
    shake_strength_px: int = 16
    shake_freq_hz: float = 20.0
    berlin_saturation: float = 0.38
    berlin_contrast: float = 1.18
    show_skull: bool = True
    payoff_color: str = "red"  # "red" | "green"
    fade_out_sec: float = 0.45

    # Audio mixing (reference mean loudness: -13.2 to -14.2 dB)
    bgm_volume_db: float = -9.5
    sfx_volume_db: float = -3.0
    target_lufs: float = -13.5

    # Clip selection (Vikram requested 5 viral clips per video, longer story arc)
    min_clip_sec: float = 24.0
    max_clip_sec: float = 55.0
    top_n_clips: int = 5
    long_video_threshold_sec: float = 480.0  # >8 min uses 2-stage audio-first + section HD download
    whisper_model: str = "base.en"
    custom_font_dirs: list[Path] = field(default_factory=lambda: [FONTS_DIR])
