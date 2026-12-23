"""Reusable editing style presets modeled on analyzed viral reference Shorts."""

from __future__ import annotations

from dataclasses import replace

from .config import EditStyleConfig

STYLE_PRESETS: dict[str, EditStyleConfig] = {
    "speed_hype": EditStyleConfig(
        name="speed_hype",
        description="deagzzzshorts 3:4 Hype (1080x1440 @ 60fps): pink/red/yellow/green + B&W flashes, mixed glow captions, 0.25x skull payoff",
        width=1080,
        height=1440,
        fps=60,
        show_skull=True,
        payoff_color="red",
        slowmo_factor=0.25,
    ),
    "deagzzz_wholesome": EditStyleConfig(
        name="deagzzz_wholesome",
        description="deagzzzshorts 3:4 Wholesome (1080x1440 @ 60fps): *W SPEED* green payoff, pink/yellow/green flashes, no skull",
        width=1080,
        height=1440,
        fps=60,
        show_skull=False,
        payoff_color="green",
        slowmo_factor=0.4,
        shake_strength_px=8,
        berlin_saturation=0.72,
        berlin_contrast=1.12,
    ),
    "clean_viral": EditStyleConfig(
        name="clean_viral",
        description="3:4 Fast Reaction (1080x1440 @ 60fps): punch-in zooms, crisp mixed-color captions, subtle payoff",
        width=1080,
        height=1440,
        fps=60,
        slowmo_factor=0.5,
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
        font_size_ass=52,
        slowmo_factor=0.2,
        show_skull=True,
        payoff_color="red",
    ),
}


def get_style_preset(name: str, **overrides) -> EditStyleConfig:
    """Return a copy of the named preset with optional field overrides."""
    base = STYLE_PRESETS.get(name, STYLE_PRESETS["speed_hype"])
    valid_overrides = {k: v for k, v in overrides.items() if v is not None and hasattr(base, k)}
    return replace(base, **valid_overrides)
