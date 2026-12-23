"""Reusable editing style presets modeled on all 5 analyzed deagzzzshorts reference Shorts.

Each of the 5 reference videos maps to its own distinct preset:
1. style_skull_aura     (vZA0_Z4gzWA - 216M): Red hype, white climax flash, 0.20x slow-mo, skull, heavy shake
2. style_pink_neon      (5coWlxtlWMQ - 232M): Magenta/pink & yellow neon pop, punch zooms, sharp vibrant grade
3. style_story_bw       (HZSh5WnLx6Y - 291M): Dramatic B&W story beats, yellow/white captions, green ending
4. style_warm_wholesome (eb2muH7yxqg - 214M): Warm golden/green fan-moment grade, smooth 0.40x slow-mo, no skull
5. style_electro_flash  (NYjLwZT-ylM - 197M): Electric pink/green/B&W flashes, high energy club pacing

Default mode `auto_mix_5` assigns a DIFFERENT style to each exported clip!
"""

from __future__ import annotations

import random
from dataclasses import replace

from .config import EditStyleConfig

FIVE_REFERENCE_STYLES: tuple[str, ...] = (
    "style_skull_aura",
    "style_pink_neon",
    "style_story_bw",
    "style_warm_wholesome",
    "style_electro_flash",
)

STYLE_PRESETS: dict[str, EditStyleConfig] = {
    "auto_mix_5": EditStyleConfig(
        name="auto_mix_5",
        description="Auto Mix 5: Each of the 5 clips gets a DIFFERENT analyzed reference style!",
        width=1080,
        height=1440,
        fps=60,
    ),
    "style_skull_aura": EditStyleConfig(
        name="style_skull_aura",
        description="Ref vZA0_Z4gzWA (216M): Red hype flashes, 0.20x slow-mo, big white flash, skull + heavy shake",
        width=1080,
        height=1440,
        fps=60,
        video_contrast=1.18,
        video_saturation=1.24,
        video_glow_opacity=0.25,
        enable_color_flashes=True,
        enable_bw_flash=True,
        enable_payoff_white_flash=True,
        slowmo_factor=0.20,
        slowmo_source_window_sec=0.9,
        shake_strength_px=20,
        berlin_saturation=0.28,
        berlin_contrast=1.26,
        show_skull=True,
        payoff_color="red",
    ),
    "style_pink_neon": EditStyleConfig(
        name="style_pink_neon",
        description="Ref 5coWlxtlWMQ (232M): Vibrant magenta/pink & yellow neon glow pop, punch zooms, fade-out",
        width=1080,
        height=1440,
        fps=60,
        video_contrast=1.15,
        video_saturation=1.30,
        video_glow_opacity=0.28,
        color_hype="#FF2A85",
        color_warn="#FFE600",
        color_action="#2BFF1A",
        enable_color_flashes=True,
        enable_bw_flash=False,
        enable_payoff_white_flash=True,
        slowmo_factor=0.33,
        slowmo_source_window_sec=1.0,
        shake_strength_px=12,
        berlin_saturation=0.55,
        berlin_contrast=1.18,
        show_skull=False,
        payoff_color="red",
    ),
    "style_story_bw": EditStyleConfig(
        name="style_story_bw",
        description="Ref HZSh5WnLx6Y (291M): Dramatic B&W story beats, golden/white captions, green wholesome ending",
        width=1080,
        height=1440,
        fps=60,
        video_contrast=1.20,
        video_saturation=1.08,
        video_glow_opacity=0.18,
        enable_color_flashes=True,
        enable_bw_flash=True,
        enable_payoff_white_flash=False,
        slowmo_factor=0.35,
        slowmo_source_window_sec=1.1,
        shake_strength_px=8,
        berlin_saturation=0.45,
        berlin_contrast=1.20,
        show_skull=False,
        payoff_color="green",
    ),
    "style_warm_wholesome": EditStyleConfig(
        name="style_warm_wholesome",
        description="Ref eb2muH7yxqg (214M): Warm fan-moment grade, soft golden/green glow, smooth 0.40x ending",
        width=1080,
        height=1440,
        fps=60,
        video_contrast=1.10,
        video_saturation=1.26,
        video_glow_opacity=0.26,
        color_hype="#FF4545",
        color_action="#2BFF1A",
        color_warn="#FFE600",
        enable_color_flashes=True,
        enable_bw_flash=False,
        enable_payoff_white_flash=True,
        slowmo_factor=0.40,
        slowmo_source_window_sec=1.1,
        shake_strength_px=6,
        berlin_saturation=0.78,
        berlin_contrast=1.12,
        show_skull=False,
        payoff_color="green",
    ),
    "style_electro_flash": EditStyleConfig(
        name="style_electro_flash",
        description="Ref NYjLwZT-ylM (197M): Electric pink/green/cyan flashes, snappy zooms, crisp 0.30x payoff",
        width=1080,
        height=1440,
        fps=60,
        video_contrast=1.16,
        video_saturation=1.34,
        video_glow_opacity=0.30,
        color_pink="#FF3BD4",
        color_action="#00F5FF",
        color_success="#2BFF1A",
        enable_color_flashes=True,
        enable_bw_flash=True,
        enable_payoff_white_flash=True,
        slowmo_factor=0.30,
        slowmo_source_window_sec=1.0,
        shake_strength_px=14,
        berlin_saturation=0.40,
        berlin_contrast=1.22,
        show_skull=False,
        payoff_color="green",
    ),
    "speed_hype": EditStyleConfig(
        name="speed_hype",
        description="deagzzzshorts 3:4 Hype (1080x1440 @ 60fps): pink/red/yellow/green + B&W flashes, 0.25x skull payoff",
        width=1080,
        height=1440,
        fps=60,
        show_skull=True,
        payoff_color="red",
        slowmo_factor=0.25,
    ),
    "deagzzz_wholesome": EditStyleConfig(
        name="deagzzz_wholesome",
        description="deagzzzshorts 3:4 Wholesome (1080x1440 @ 60fps): *W SPEED* green payoff, no skull",
        width=1080,
        height=1440,
        fps=60,
        show_skull=False,
        payoff_color="green",
        slowmo_factor=0.40,
        shake_strength_px=8,
        berlin_saturation=0.72,
        berlin_contrast=1.12,
    ),
    "clean_viral": EditStyleConfig(
        name="clean_viral",
        description="3:4 Fast Reaction (1080x1440 @ 60fps): punch-in zooms, crisp mixed captions, subtle payoff",
        width=1080,
        height=1440,
        fps=60,
        slowmo_factor=0.50,
        slowmo_source_window_sec=1.0,
        shake_strength_px=10,
        berlin_saturation=0.75,
        berlin_contrast=1.10,
        enable_color_flashes=False,
        enable_bw_flash=False,
        show_skull=False,
        payoff_color="green",
    ),
    "vertical_9_16": EditStyleConfig(
        name="vertical_9_16",
        description="Classic tall 9:16 (1080x1920 @ 60fps): IShowSpeed hype style with 0.2x slow-mo skull payoff",
        width=1080,
        height=1920,
        fps=60,
        font_size_ass=62,
        slowmo_factor=0.20,
        show_skull=True,
        payoff_color="red",
    ),
}


def pick_clip_style_names(requested_style: str, count: int, seed: str = "") -> list[str]:
    """Return a list of style preset names (length `count`).

    In `auto_mix_5` mode, shuffles the 5 distinct reference styles so EVERY clip
    in a 5-clip export gets a different look with zero repetition!
    """
    if requested_style != "auto_mix_5":
        return [requested_style if requested_style in STYLE_PRESETS else "speed_hype"] * max(1, count)

    pool = list(FIVE_REFERENCE_STYLES)
    rng = random.Random(seed or "speed_shorts_mix")
    rng.shuffle(pool)
    return [pool[i % len(pool)] for i in range(max(1, count))]


def get_style_preset(name: str, **overrides) -> EditStyleConfig:
    """Return a copy of the named preset with optional field overrides."""
    base = STYLE_PRESETS.get(name, STYLE_PRESETS["speed_hype"])
    if name == "auto_mix_5":
        base = STYLE_PRESETS[FIVE_REFERENCE_STYLES[0]]
    valid_overrides = {k: v for k, v in overrides.items() if v is not None and hasattr(base, k)}
    return replace(base, **valid_overrides)
