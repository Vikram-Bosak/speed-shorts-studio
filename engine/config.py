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
    """Visual, pacing, and audio settings matching full-HD 1080x1440 deagzzzshorts analysis."""

    name: str = "speed_hype"
    description: str = "deagzzzshorts 3:4 viral style (1080x1440 @ 60fps)"

    # Analyzed reference format: 3:4 (1080x1440 @ 60fps)
    width: int = 1080
    height: int = 1440
    fps: int = 60

    # Framing & tracking (tighter focus on speaking face)
    crop_zoom_bias: float = 1.12
    tracking_ema_alpha: float = 0.22
    tracking_sample_fps: float = 6.0

    # Captions: bold italic + 3-layer true neon glow centered at Y=50-51%
    font_name: str = "Poppins"
    watermark_font: str = "Poppins"
    fallback_font: str = "Liberation Sans"
    font_size_ass: int = 74
    shadow_distance: float = 4.0
    caption_max_words: int = 3
    caption_max_chars: int = 20
    caption_zoom_end: float = 1.08
    caption_y_pct: float = 0.51
    watermark_text: str = ""  # optional subtle bottom-center @handle

    # Emotion neon palette (Hex RGB) — sampled directly from HD reference frames
    color_normal: str = "#FFFFFF"
    color_action: str = "#2BFF1A"   # electric neon green (*CLEANING*, LET'S GO!, WE DID IT!)
    color_hype: str = "#FF1E1E"     # intense glowing red (*TASTES THE FOOD*, *BARK*, shock)
    color_success: str = "#2BFF1A"  # glowing green payoff
    color_warn: str = "#FFD900"     # bright golden yellow (SO WE HAVE TO HURRY, WAIT)
    color_pink: str = "#FF3BD4"     # magenta/pink flash wash

    # Video grading (100% natural original colors — ZERO color tints, flashes, glow wash, or vignette)
    enable_video_glow: bool = False
    video_glow_opacity: float = 0.0
    video_sharpen: float = 0.45
    video_contrast: float = 1.0
    video_saturation: float = 1.0
    enable_vignette: bool = False

    # Visual triggers & Payoff (clean Zoom-In / Zoom-Out + face focus only; NO color/B&W/white flashes)
    enable_color_flashes: bool = False
    enable_bw_flash: bool = False
    enable_payoff_white_flash: bool = False
    enable_punch_zooms: bool = True
    slowmo_factor: float = 0.35
    slowmo_source_window_sec: float = 1.0
    shake_strength_px: int = 8
    shake_freq_hz: float = 16.0
    berlin_saturation: float = 1.0
    berlin_contrast: float = 1.0
    show_skull: bool = False
    payoff_color: str = "green"  # "red" | "green"
    fade_out_sec: float = 0.35

    # Audio mixing (original voice + SFX ONLY; zero background music)
    bgm_volume_db: float = -60.0
    sfx_volume_db: float = -0.5
    target_lufs: float = -13.5

    # Clip selection (5 viral clips per video, longer story arc)
    min_clip_sec: float = 24.0
    max_clip_sec: float = 55.0
    top_n_clips: int = 5
    long_video_threshold_sec: float = 480.0
    whisper_model: str = "base.en"
    custom_font_dirs: list[Path] = field(default_factory=lambda: [FONTS_DIR])
