"""Word-level transcription (faster-whisper) + 3-layer Neon Glow Bold Italic ASS captions.

Modeled pixel-for-pixel on full-resolution 1080x1440 deagzzzshorts reference frames:
- Bold Italic uppercase geometric font (Poppins Black Italic / Montserrat Italic)
- Layer 0: Wide soft black drop-shadow halo (Outline=18, blur=16) for maximum contrast
- Layer 1: Thick bright colored neon aura halo (Outline=10, blur=11) matching word color
- Layer 2: Razor-sharp crisp foreground letters (Outline=1.8, zero blur)
- Upright bold @HANDLE watermark at Y=85% with thick black stroke
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import EditStyleConfig

_MODEL_CACHE: dict[str, object] = {}

HYPE_WORDS = {
    "bro", "what", "crazy", "insane", "seriously", "serious", "humbled",
    "no", "stop", "yo", "hey", "wtf", "oh", "omg", "hell", "damn",
    "shocked", "scared", "left", "dead", "aura", "bark", "barking",
    "cant", "can't", "never", "scream", "tastes", "food",
}
GREEN_WORDS = {
    "yes", "good", "happy", "love", "respect", "god", "promises", "enjoys",
    "cleaned", "cleaning", "saved", "nice", "kind", "true", "fan", "fans",
    "win", "w", "everybody", "pray", "alright", "okay", "go", "lets", "let's",
    "did", "wait", "gets", "van",
}
WARN_WORDS = {
    "hurry", "look", "after", "when", "why", "where", "how", "who",
    "cheap", "sister", "mom", "dad", "copying", "tell", "chat", "watch",
}
ACTION_WORDS = {
    "backflip", "flip", "jump", "jumps", "run", "kick", "goal",
    "searching", "landed", "crowd", "inside", "run",
}


@dataclass
class CaptionChunk:
    """A single styled on-screen caption phrase."""

    start_sec: float
    end_sec: float
    text: str
    color_hex: str
    role: str  # normal | action | hype | success | warn


def _get_model(model_name: str):
    from faster_whisper import WhisperModel

    if model_name not in _MODEL_CACHE:
        _MODEL_CACHE[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _MODEL_CACHE[model_name]


def _decode_clip_audio(video_path: Path, start_sec: float, end_sec: float):
    """Decode audio slice directly via ffmpeg to 16kHz float32 PCM."""
    import numpy as np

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
    rms_curve,
    rms_bin_sec: float,
    style: EditStyleConfig,
) -> list[CaptionChunk]:
    """Generate timed, emotion-colored caption chunks for a clip."""
    import numpy as np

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
        c_end = max(buf[-1]["e"], c_start + 0.30)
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


def _hex_to_ass_bgr(hex_rgb: str, alpha_hex: str = "00") -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha_hex}{b}{g}{r}&"


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _pick_word_color(word: str, fallback_hex: str, style: EditStyleConfig, force_single: bool = False) -> str:
    if force_single:
        return fallback_hex
    key = word.strip(".,!?*'\"").lower()
    if key in HYPE_WORDS or "!" in word:
        return style.color_hype
    if key in GREEN_WORDS:
        return style.color_success
    if key in WARN_WORDS or "?" in word:
        return style.color_warn
    return fallback_hex if fallback_hex in (style.color_hype, style.color_success, style.color_warn) else style.color_normal


def _build_layered_text(
    text: str,
    base_hex: str,
    style: EditStyleConfig,
    layer_mode: str,  # "shadow" | "glow" | "core"
    force_single: bool = False,
) -> str:
    """Build per-word colored text for shadow, neon halo glow, or crisp core layer."""
    safe = (text or "").replace("{", "").replace("}", "")
    words = safe.split()
    if not words:
        return ""

    parts: list[str] = []
    for w in words:
        col_hex = _pick_word_color(w, base_hex, style, force_single=force_single)
        if layer_mode == "shadow":
            # Pure wide black backdrop shadow
            parts.append(f"{{\\c&H80000000&\\3c&H80000000&}}{w}")
        elif layer_mode == "glow":
            # Bright glowing colored neon aura matching each word
            glow_col = _hex_to_ass_bgr(col_hex, "22")
            parts.append(f"{{\\c{glow_col}\\3c{glow_col}}}{w}")
        else:
            # Crisp sharp foreground fill with subtle dark edge for instant legibility
            fill_col = _hex_to_ass_bgr(col_hex, "00")
            parts.append(f"{{\\c{fill_col}\\3c&H33000000&}}{w}")
    return " ".join(parts)


def write_ass_captions(
    chunks: list[CaptionChunk],
    out_path: Path,
    style: EditStyleConfig,
    payoff_rel_sec: float | None = None,
    payoff_text: str = "*BRO GOT HUMBLED*",
    slowmo_duration_sec: float = 0.0,
) -> Path:
    """Write 3-layer TRUE Neon Glow Bold Italic ASS subtitles matching full-HD reference frames."""
    has_custom_font = any(
        d.exists() and any(d.glob("*.[ot]tf")) for d in style.custom_font_dirs
    )
    font_name = style.font_name if has_custom_font else style.fallback_font
    wm_font = style.watermark_font if has_custom_font else style.fallback_font

    pos_x = style.width // 2
    pos_y = int(style.height * style.caption_y_pct)
    wm_y = int(style.height * 0.85)
    wm_size = max(26, int(style.width * 0.032))
    payoff_size = int(style.font_size_ass * 1.12)
    payoff_hex = style.color_success if style.payoff_color == "green" else style.color_hype
    safe_payoff = (payoff_text or "*W SPEED*").replace("{", "").replace("}", "")

    # 3 stacked styles for true CapCut neon glow (Shadow Halo + Neon Glow Aura + Crisp Core)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {style.width}
PlayResY: {style.height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CapShadow,{font_name},{style.font_size_ass},&H70000000,&H70000000,&H70000000,&H00000000,-1,-1,0,0,100,100,2.4,0,1,15,0,5,60,60,60,1
Style: CapGlow,{font_name},{style.font_size_ass},&H1AFFFFFF,&H1AFFFFFF,&H1AFFFFFF,&H00000000,-1,-1,0,0,100,100,2.4,0,1,10,0,5,60,60,60,1
Style: CapCore,{font_name},{style.font_size_ass},&H00FFFFFF,&H00FFFFFF,&H88000000,&HAA000000,-1,-1,0,0,100,100,2.4,0,1,0.6,2.5,5,60,60,60,1
Style: PayShadow,{font_name},{payoff_size},&H88000000,&H88000000,&H88000000,&H00000000,-1,-1,0,0,100,100,2.8,0,1,18,0,5,50,50,60,1
Style: PayGlow,{font_name},{payoff_size},&H14FFFFFF,&H14FFFFFF,&H14FFFFFF,&H00000000,-1,-1,0,0,100,100,2.8,0,1,12,0,5,50,50,60,1
Style: PayCore,{font_name},{payoff_size},&H00FFFFFF,&H00FFFFFF,&H88000000,&HCC000000,-1,-1,0,0,100,100,2.8,0,1,0.8,3.0,5,50,50,60,1
Style: Watermark,{wm_font},{wm_size},&H10FFFFFF,&H10FFFFFF,&H00000000,&HAA000000,-1,0,0,0,100,100,1.2,0,1,4,2,5,40,40,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]

    for ch in chunks:
        if payoff_rel_sec is not None and ch.start_sec >= payoff_rel_sec:
            continue
        end_t = min(ch.end_sec, payoff_rel_sec - 0.05) if payoff_rel_sec is not None else ch.end_sec
        if end_t <= ch.start_sec + 0.05:
            continue

        # Pop scale bounce (90% -> 106% in 120ms) identically on all 3 layers!
        common_anim = f"\\pos({pos_x},{pos_y})\\fad(45,45)\\fscx90\\fscy90\\t(0,120,\\fscx106\\fscy106)"
        s_t = _fmt_ass_time(ch.start_sec)
        e_t = _fmt_ass_time(end_t)
        is_action_wrap = ch.text.strip().startswith("*") and ch.text.strip().endswith("*")

        shadow_txt = _build_layered_text(ch.text, ch.color_hex, style, "shadow", force_single=is_action_wrap)
        glow_txt = _build_layered_text(ch.text, ch.color_hex, style, "glow", force_single=is_action_wrap)
        core_txt = _build_layered_text(ch.text, ch.color_hex, style, "core", force_single=is_action_wrap)

        lines.append(f"Dialogue: 0,{s_t},{e_t},CapShadow,,0,0,0,,{{{common_anim}\\blur16}}{shadow_txt}")
        lines.append(f"Dialogue: 1,{s_t},{e_t},CapGlow,,0,0,0,,{{{common_anim}\\blur11}}{glow_txt}")
        lines.append(f"Dialogue: 2,{s_t},{e_t},CapCore,,0,0,0,,{{{common_anim}}}{core_txt}")

    if payoff_rel_sec is not None and slowmo_duration_sec > 0.2:
        p_s = _fmt_ass_time(payoff_rel_sec)
        p_e = _fmt_ass_time(payoff_rel_sec + slowmo_duration_sec)
        py = int(style.height * (0.58 if style.show_skull else 0.52))
        p_anim = f"\\pos({pos_x},{py})\\fad(70,150)\\fscx92\\fscy92\\t(0,170,\\fscx109\\fscy109)"

        ps_txt = _build_layered_text(safe_payoff, payoff_hex, style, "shadow", force_single=True)
        pg_txt = _build_layered_text(safe_payoff, payoff_hex, style, "glow", force_single=True)
        pc_txt = _build_layered_text(safe_payoff, payoff_hex, style, "core", force_single=True)

        lines.append(f"Dialogue: 3,{p_s},{p_e},PayShadow,,0,0,0,,{{{p_anim}\\blur18}}{ps_txt}")
        lines.append(f"Dialogue: 4,{p_s},{p_e},PayGlow,,0,0,0,,{{{p_anim}\\blur13}}{pg_txt}")
        lines.append(f"Dialogue: 5,{p_s},{p_e},PayCore,,0,0,0,,{{{p_anim}}}{pc_txt}")

    wm_clean = (style.watermark_text or "").strip().replace("{", "").replace("}", "")
    if wm_clean:
        total_end = (payoff_rel_sec + slowmo_duration_sec) if payoff_rel_sec is not None else (chunks[-1].end_sec if chunks else 60.0)
        lines.append(
            f"Dialogue: 6,{_fmt_ass_time(0.0)},{_fmt_ass_time(total_end + 1.0)},Watermark,,0,0,0,,{{\\pos({pos_x},{wm_y})}}{wm_clean.upper()}"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
