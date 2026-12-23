"""Word-level transcription (faster-whisper) + CapCut-style ASS caption generator."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from .config import EditStyleConfig

_MODEL_CACHE: dict[str, WhisperModel] = {}

HYPE_WORDS = {"bro", "what", "crazy", "insane", "seriously", "serious", "humbled", "no", "stop", "yo", "hey", "wtf", "oh", "omg", "hell", "damn", "shocked", "scared", "left", "dead", "aura"}
GREEN_WORDS = {"yes", "good", "happy", "love", "respect", "god", "promises", "enjoys", "cleaned", "saved", "nice", "kind", "true", "fan", "fans", "win", "w", "everybody", "pray", "alright", "okay"}
WARN_WORDS = {"wait", "look", "after", "when", "why", "where", "how", "who", "cheap", "sister", "mom", "dad", "copying", "tell", "chat"}
ACTION_WORDS = {"backflip", "flip", "jump", "jumps", "run", "kick", "goal", "bark", "scream", "watch", "searching", "landed", "crowd"}


@dataclass
class CaptionChunk:
    """A single styled on-screen caption phrase."""

    start_sec: float
    end_sec: float
    text: str
    color_hex: str
    role: str  # normal | action | hype | success


def _get_model(model_name: str) -> WhisperModel:
    if model_name not in _MODEL_CACHE:
        _MODEL_CACHE[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _MODEL_CACHE[model_name]


def _decode_clip_audio(video_path: Path, start_sec: float, end_sec: float) -> np.ndarray:
    """Decode audio slice directly via ffmpeg to 16kHz float32 PCM (avoids PyAV metadata_errors bug)."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{start_sec:.3f}",
        "-to",
        f"{end_sec:.3f}",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True)
    return np.frombuffer(proc.stdout, dtype=np.float32)


def transcribe_clip_captions(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    rms_curve: np.ndarray,
    rms_bin_sec: float,
    style: EditStyleConfig,
) -> list[CaptionChunk]:
    """Generate timed, emotion-colored caption chunks for a clip."""
    audio = _decode_clip_audio(video_path, start_sec, end_sec)
    if len(audio) < 1600:
        return []

    model = _get_model(style.whisper_model)
    segments, _ = model.transcribe(audio, word_timestamps=True)

    words: list[dict] = []
    for seg in segments:
        for w in seg.words or []:
            tok = w.word.strip()
            if tok:
                words.append({"w": tok, "s": float(w.start), "e": float(w.end)})

    if not words:
        return []

    # Group into short 1-4 word punchy chunks
    chunks: list[CaptionChunk] = []
    buf: list[dict] = []
    clip_rms_slice = rms_curve[
        int(start_sec / rms_bin_sec) : max(int(start_sec / rms_bin_sec) + 1, int(end_sec / rms_bin_sec))
    ]
    p80 = float(np.percentile(clip_rms_slice, 80)) if len(clip_rms_slice) else 0.1

    def flush_buffer() -> None:
        if not buf:
            return
        c_start = buf[0]["s"]
        c_end = max(buf[-1]["e"], c_start + 0.28)
        raw_text = " ".join(x["w"] for x in buf).upper()
        mid_abs = start_sec + 0.5 * (c_start + c_end)
        r_idx = min(len(rms_curve) - 1, max(0, int(mid_abs / rms_bin_sec)))
        local_rms = float(rms_curve[r_idx]) if len(rms_curve) else 0.0

        tokens_lower = {x["w"].strip(".,!?*'\"").lower() for x in buf}
        if local_rms >= p80 * 1.15 or (tokens_lower & HYPE_WORDS) or "!" in raw_text:
            role, color = "hype", style.color_hype
        elif tokens_lower & GREEN_WORDS:
            role, color = "success", style.color_success
        elif tokens_lower & ACTION_WORDS:
            role, color = "action", style.color_action
        elif (tokens_lower & WARN_WORDS) or "?" in raw_text:
            role, color = "warn", style.color_warn
        else:
            role, color = "normal", style.color_normal

        chunks.append(CaptionChunk(round(c_start, 3), round(c_end, 3), raw_text, color, role))
        buf.clear()

    for w in words:
        buf.append(w)
        ends_punct = w["w"].endswith((".", "!", "?", ","))
        total_chars = sum(len(x["w"]) for x in buf) + max(0, len(buf) - 1)
        gap_break = len(buf) >= style.caption_max_words or total_chars >= style.caption_max_chars
        if ends_punct or gap_break:
            flush_buffer()
    flush_buffer()

    return chunks


def _hex_to_ass_bgr(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}&"


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _format_mixed_color_text(text: str, base_hex: str, style: EditStyleConfig) -> str:
    """Color individual power words (green/red/yellow) inside a caption line, matching deagzzzshorts."""
    safe = text.replace("{", "").replace("}", "")
    words = safe.split()
    if len(words) <= 1:
        return f"{{\\c{_hex_to_ass_bgr(base_hex)}}}{safe}"

    parts: list[str] = []
    for w in words:
        key = w.strip(".,!?*'\"").lower()
        if key in HYPE_WORDS or "!" in w:
            col = _hex_to_ass_bgr(style.color_hype)
        elif key in GREEN_WORDS:
            col = _hex_to_ass_bgr(style.color_success)
        elif key in WARN_WORDS or "?" in w:
            col = _hex_to_ass_bgr(style.color_warn)
        else:
            col = _hex_to_ass_bgr(style.color_normal)
        parts.append(f"{{\\c{col}}}{w}")
    return " ".join(parts)


def write_ass_captions(
    chunks: list[CaptionChunk],
    out_path: Path,
    style: EditStyleConfig,
    payoff_rel_sec: float | None = None,
    payoff_text: str = "*BRO GOT HUMBLED*",
    slowmo_duration_sec: float = 0.0,
) -> Path:
    """Write deagzzzshorts-style ASS subtitle file (mixed colors, glow, pop scale, optional watermark)."""
    font_name = style.font_name
    has_custom_font = any(
        d.exists() and any(d.glob("*.[ot]tf")) for d in style.custom_font_dirs
    )
    if not has_custom_font:
        font_name = style.fallback_font

    pos_x = style.width // 2
    pos_y = int(style.height * style.caption_y_pct)
    wm_y = int(style.height * 0.88)
    wm_size = max(22, int(style.width * 0.026))
    payoff_hex = style.color_success if style.payoff_color == "green" else style.color_hype
    payoff_ass = _hex_to_ass_bgr(payoff_hex)
    payoff_glow = "&H8800FF00&" if style.payoff_color == "green" else "&H880000FF&"
    safe_payoff = (payoff_text or "*W SPEED*").replace("{", "").replace("}", "")

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {style.width}
PlayResY: {style.height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: SpeedCap,{font_name},{style.font_size_ass},&H00FFFFFF,&H00FFFFFF,&H66000000,&HE6000000,-1,0,0,0,100,100,1,0,1,4,{style.shadow_distance},5,70,70,80,1
Style: PayoffCap,{font_name},{int(style.font_size_ass * 1.10)},{payoff_ass},{payoff_ass},{payoff_glow},&HE6000000,-1,0,0,0,100,100,2,0,1,6,6,5,60,60,80,1
Style: Watermark,{font_name},{wm_size},&HAAFFFFFF,&HAAFFFFFF,&H66000000,&HAA000000,-1,0,0,0,100,100,1,0,1,2,2,5,40,40,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]

    for ch in chunks:
        # Stop regular captions before payoff slow-mo begins so payoff title owns the frame
        if payoff_rel_sec is not None and ch.start_sec >= payoff_rel_sec:
            continue
        end_t = min(ch.end_sec, payoff_rel_sec - 0.05) if payoff_rel_sec is not None else ch.end_sec
        if end_t <= ch.start_sec + 0.05:
            continue

        # Short fade in/out + pop bounce (92% -> 106%) + soft glow, placed slightly below center
        mixed_txt = _format_mixed_color_text(ch.text, ch.color_hex, style)
        tags = (
            f"{{\\pos({pos_x},{pos_y})\\fad(55,55)\\fscx92\\fscy92"
            f"\\t(0,130,\\fscx106\\fscy106)\\blur1.6}}"
        )
        lines.append(
            f"Dialogue: 0,{_fmt_ass_time(ch.start_sec)},{_fmt_ass_time(end_t)},SpeedCap,,0,0,0,,{tags}{mixed_txt}"
        )

    if payoff_rel_sec is not None and slowmo_duration_sec > 0.2:
        p_start = payoff_rel_sec
        p_end = p_start + slowmo_duration_sec
        py = int(style.height * (0.58 if style.show_skull else 0.54))
        p_tags = (
            f"{{\\pos({pos_x},{py})\\c{payoff_ass}\\3c{payoff_glow}"
            f"\\fad(80,150)\\fscx94\\fscy94\\t(0,180,\\fscx108\\fscy108)\\blur3}}"
        )
        lines.append(
            f"Dialogue: 1,{_fmt_ass_time(p_start)},{_fmt_ass_time(p_end)},PayoffCap,,0,0,0,,{p_tags}{safe_payoff}"
        )

    wm_clean = (style.watermark_text or "").strip().replace("{", "").replace("}", "")
    if wm_clean:
        total_end = (payoff_rel_sec + slowmo_duration_sec) if payoff_rel_sec is not None else (chunks[-1].end_sec if chunks else 60.0)
        lines.append(
            f"Dialogue: 2,{_fmt_ass_time(0.0)},{_fmt_ass_time(total_end + 1.0)},Watermark,,0,0,0,,{{\\pos({pos_x},{wm_y})}}{wm_clean.upper()}"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
