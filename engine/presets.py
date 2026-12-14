"""Reusable editing style presets so multiple viral sample styles can coexist."""

from __future__ import annotations

from dataclasses import replace

from .config import EditStyleConfig

STYLE_PRESETS: dict[str, EditStyleConfig] = {
    "speed_hype": EditStyleConfig(
        name="speed_hype",
        description="IShowSpeed / DeagzzzShorts style: glow captions, color flashes, 0.2x Berlin slow-mo payoff",
    ),
    "clean_viral": EditStyleConfig(
        name="clean_viral",
        description="Fast-paced reaction style: punch-in zooms, crisp captions, lighter flash & subtle payoff",
        slowmo_factor=0.5,
        slowmo_source_window_sec=1.0,
        shake_strength_px=10,
        berlin_saturation=0.75,
        berlin_contrast=1.10,
        enable_color_flashes=False,
    ),
}


def get_style_preset(name: str, **overrides) -> EditStyleConfig:
    """Return a copy of the named preset with optional field overrides."""
    base = STYLE_PRESETS.get(name, STYLE_PRESETS["speed_hype"])
    valid_overrides = {k: v for k, v in overrides.items() if v is not None and hasattr(base, k)}
    return replace(base, **valid_overrides)
