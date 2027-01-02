"""HyperFrames (HTML + CSS + GSAP) rendering engine for 1080x1440 (3:4) viral Shorts.

Generates a deterministic, Studio-editable HyperFrames project (`index.html` + `assets/`)
with:
- Native 3:4 (1080x1440 @ 60fps) tracked video pre-graded with sharpen + highlight bloom/glow
- Separate buildup (<video data-has-audio="true">) and slow-mo payoff (<video muted>) clips
- Real multi-pass CSS neon text-shadow glow on bold italic Poppins-BlackItalic.ttf
- Per-word mixed emotion colors (white / neon green / glowing red / yellow) + *ACTION* pop
- Smooth GSAP spring pop-in/out caption animations, punch-in zooms, camera shake & flashes
- All 8 punchy SFX WAVs (whoosh, boom, ding, pop, hit, riser, shutter, subdrop) peak-aligned as native <audio> clips
- Optional upright @HANDLE watermark & smooth fade-to-black ending

Renders deterministically via `npx hyperframes render` (Chromium headless + FFmpeg).
"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
from pathlib import Path

from .captions import CaptionChunk, _pick_word_color
from .config import ASSETS_DIR, FONTS_DIR, EditStyleConfig
from .highlight_finder import HighlightClip
from .renderer_ffmpeg import _build_sfx_events, ensure_skull_png
from .sfx_gen import ensure_default_sfx, find_bgm
from .tracker import CropPlan, build_ffmpeg_crop_expr


def _db_to_linear(db: float) -> float:
    return round(min(3.98, max(0.05, 10.0 ** (db / 20.0))), 3)


def _find_npx() -> str:
    preferred = Path("/tools/node/bin/npx")
    if preferred.exists():
        return str(preferred)
    found = shutil.which("npx")
    if found:
        return found
    raise RuntimeError("npx not found — install Node.js 22+ to use HyperFrames renderer.")


def _node_env() -> dict[str, str]:
    env = dict(os.environ)
    env["HYPERFRAMES_NO_TELEMETRY"] = "1"
    node_dir = "/tools/node/bin"
    if Path(node_dir).exists() and node_dir not in env.get("PATH", ""):
        env["PATH"] = f"{node_dir}:{env.get('PATH', '')}"
    return env


def _build_word_spans(text: str, base_hex: str, style: EditStyleConfig, force_single: bool = False) -> str:
    words = (text or "").strip().split()
    is_ref_s7 = style.name == "style_speedshor7s"
    out: list[str] = []
    for w in words:
        col = _pick_word_color(w, base_hex, style, force_single=force_single)
        safe = html.escape(w)
        if is_ref_s7:
            # SpeedShor7s (leJHROpTll8) crisp multi-layer bloom matching real HD frames:
            # tight dark edge + bright inner glow + soft colored outer aura
            glow_outer = "#FF9500" if col.upper() == "#FFD026" else col
            shadow = (
                f"0 4px 16px rgba(0,0,0,0.92),"
                f"0 0 8px {col}dd,"
                f"0 0 20px {glow_outer}bb,"
                f"0 0 38px {glow_outer}77"
            )
            stroke = "1.1px rgba(0,0,0,0.72)" if col.upper() == "#FFFFFF" else "0.8px rgba(255,255,255,0.28)"
            out.append(
                f'<span class="w" style="color:{col};-webkit-text-stroke:{stroke};text-shadow:{shadow};">'
                f"{safe}</span>"
            )
        else:
            out.append(
                f'<span class="w" style="color:{col};'
                f'text-shadow:0 6px 24px rgba(0,0,0,0.95),0 0 12px {col},0 0 26px {col},0 0 50px {col}cc;">'
                f"{safe}</span>"
            )
    return " ".join(out)


def _prepare_graded_segments(
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    style: EditStyleConfig,
    raw_payoff_rel: float,
    slowmo_src_dur: float,
    slowmo_out_dur: float,
    assets_dir: Path,
) -> tuple[Path, Path]:
    """Extract & grade buildup + slow-mo payoff MP4s cleanly via FFmpeg so Chromium stays razor fast."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    x_expr = build_ffmpeg_crop_expr(crop_plan.keyframes, 1)
    y_expr = build_ffmpeg_crop_expr(crop_plan.keyframes, 2)
    clip_dur = max(2.0, clip.end_sec - clip.start_sec)

    base_crop = (
        f"crop={crop_plan.crop_width}:{crop_plan.crop_height}:x='{x_expr}':y='{y_expr}',"
        f"scale={style.width}:{style.height}:flags=lanczos,"
        f"fps={style.fps},setsar=1"
    )
    tracked_tmp = assets_dir / "_tracked_raw.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{clip.start_sec:.3f}",
            "-t", f"{clip_dur:.3f}",
            "-i", str(video_path),
            "-vf", base_crop,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            str(tracked_tmp),
        ],
        check=True,
    )

    # Buildup: natural original video colors (NO tint, NO color glow wash, NO vignette!)
    buildup_mp4 = assets_dir / "buildup.mp4"
    grade_parts = []
    if style.video_sharpen > 0.05:
        grade_parts.append(f"unsharp=5:5:{style.video_sharpen:.2f}:5:5:0.0")
    if abs(style.video_contrast - 1.0) > 0.01 or abs(style.video_saturation - 1.0) > 0.01:
        grade_parts.append(f"eq=contrast={style.video_contrast:.2f}:saturation={style.video_saturation:.2f}")
    if style.enable_vignette:
        grade_parts.append("vignette=angle=PI/4.6")
    grade = ("," + ",".join(grade_parts)) if grade_parts else ""

    if style.enable_video_glow:
        glow_op = max(0.05, min(0.45, float(style.video_glow_opacity)))
        b_filter = (
            f"[0:v]trim=start=0:end={raw_payoff_rel:.3f},setpts=PTS-STARTPTS{grade},split=2[gm][gs];"
            f"[gs]eq=brightness=-0.16:contrast=1.45,gblur=sigma=18[gb];"
            f"[gm][gb]blend=all_mode=screen:all_opacity={glow_op:.2f},setsar=1[vout];"
            f"[0:a]atrim=start=0:end={raw_payoff_rel:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=out:st={max(0.0, raw_payoff_rel - 0.10):.3f}:d=0.10[aout]"
        )
    else:
        b_filter = (
            f"[0:v]trim=start=0:end={raw_payoff_rel:.3f},setpts=PTS-STARTPTS{grade},setsar=1[vout];"
            f"[0:a]atrim=start=0:end={raw_payoff_rel:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=out:st={max(0.0, raw_payoff_rel - 0.10):.3f}:d=0.10[aout]"
        )

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(tracked_tmp),
            "-filter_complex", b_filter,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(buildup_mp4),
        ],
        check=True,
    )

    # Payoff slow-mo segment: keep 100% natural original color (NO gray/black desaturated wash, NO blur!)
    payoff_mp4 = assets_dir / "payoff.mp4"
    pts_mult = 1.0 / style.slowmo_factor
    p_grade = (
        f"eq=saturation={style.berlin_saturation}:contrast={style.berlin_contrast},"
        if (abs(style.berlin_saturation - 1.0) > 0.01 or abs(style.berlin_contrast - 1.0) > 0.01)
        else ""
    )
    p_vf = (
        f"trim=start={raw_payoff_rel:.3f}:end={raw_payoff_rel + slowmo_src_dur:.3f},"
        f"setpts={pts_mult:.2f}*(PTS-STARTPTS),fps={style.fps},{p_grade}setsar=1"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(tracked_tmp),
            "-vf", p_vf, "-an",
            "-t", f"{slowmo_out_dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(payoff_mp4),
        ],
        check=True,
    )
    tracked_tmp.unlink(missing_ok=True)
    return buildup_mp4, payoff_mp4


def generate_hyperframes_project(
    project_dir: Path,
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    captions: list[CaptionChunk],
    style: EditStyleConfig,
    bgm_path: Path | None = None,
    payoff_text: str = "",
) -> dict:
    """Build a complete HyperFrames HTML+CSS+GSAP project matching deagzzzshorts style."""
    if project_dir.exists():
        shutil.rmtree(project_dir)
    assets_dir = project_dir / "assets"
    fonts_out = assets_dir / "fonts"
    sfx_out = assets_dir / "sfx"
    fonts_out.mkdir(parents=True, exist_ok=True)
    sfx_out.mkdir(parents=True, exist_ok=True)

    clip_dur = max(2.0, clip.end_sec - clip.start_sec)
    raw_payoff_rel = max(2.0, min(clip_dur - style.slowmo_source_window_sec - 0.1, clip.payoff_sec - clip.start_sec))
    slowmo_src_dur = style.slowmo_source_window_sec
    slowmo_out_dur = slowmo_src_dur / style.slowmo_factor
    total_out_dur = round(raw_payoff_rel + slowmo_out_dur, 3)

    # Copy fonts, GSAP, skull, SFX & optional BGM into project assets/
    js_out = assets_dir / "js"
    js_out.mkdir(parents=True, exist_ok=True)
    gsap_src = ASSETS_DIR / "js" / "gsap.min.js"
    if gsap_src.exists():
        shutil.copy2(gsap_src, js_out / "gsap.min.js")

    for fn in ("Poppins-BlackItalic.ttf", "Poppins-ExtraBold.ttf"):
        src = FONTS_DIR / fn
        if src.exists():
            shutil.copy2(src, fonts_out / fn)

    skull_src = ensure_skull_png()
    shutil.copy2(skull_src, assets_dir / "skull.png")

    sfx_map = ensure_default_sfx()
    for name, src in sfx_map.items():
        shutil.copy2(src, sfx_out / f"{name}.wav")

    resolved_bgm = find_bgm(bgm_path)
    bgm_rel = ""
    if resolved_bgm:
        bgm_rel = f"assets/bgm{resolved_bgm.suffix.lower()}"
        shutil.copy2(resolved_bgm, project_dir / bgm_rel)

    _prepare_graded_segments(
        video_path=video_path,
        clip=clip,
        crop_plan=crop_plan,
        style=style,
        raw_payoff_rel=raw_payoff_rel,
        slowmo_src_dur=slowmo_src_dur,
        slowmo_out_dur=slowmo_out_dur,
        assets_dir=assets_dir,
    )

    # Build caption DOM elements (pure declarative HTML so HyperFrames Studio can edit every word!)
    cap_nodes: list[str] = []
    cap_js_items: list[dict] = []
    active_caps = [c for c in captions if c.start_sec < raw_payoff_rel - 0.08]
    for idx, ch in enumerate(active_caps):
        end_t = min(ch.end_sec, raw_payoff_rel - 0.05)
        dur = round(end_t - ch.start_sec, 3)
        if dur <= 0.12:
            continue
        is_action_wrap = ch.text.strip().startswith("*") and ch.text.strip().endswith("*")
        inner = _build_word_spans(ch.text, ch.color_hex, style, force_single=is_action_wrap)
        cid = f"cap-{idx}"
        cap_nodes.append(
            f'      <div id="{cid}" class="clip caption-group" data-start="{ch.start_sec:.3f}" data-duration="{dur:.3f}" data-track-index="4">{inner}</div>'
        )
        cap_js_items.append({"id": cid, "start": round(ch.start_sec, 3), "end": round(end_t, 3)})

    # Optional payoff title (ONLY shown when user explicitly sets payoff_text!) & optional skull
    clean_payoff = (payoff_text or "").strip()
    payoff_hex = style.color_success if style.payoff_color == "green" else style.color_hype
    payoff_top_pct = 58 if style.show_skull else 51
    payoff_html = (
        f'    <div id="payoff-title" class="clip" data-start="{raw_payoff_rel:.3f}" data-duration="{slowmo_out_dur:.3f}" data-track-index="5">'
        f'{_build_word_spans(clean_payoff, payoff_hex, style, force_single=True)}</div>'
        if clean_payoff
        else ""
    )
    skull_html = (
        f'      <img id="payoff-skull" class="clip payoff-skull" src="assets/skull.png" alt="skull" '
        f'data-start="{raw_payoff_rel:.3f}" data-duration="{slowmo_out_dur:.3f}" data-track-index="5" />'
        if style.show_skull
        else ""
    )

    is_ref_s7 = style.name == "style_speedshor7s"
    wm_clean = (style.watermark_text or "").strip().upper()
    wm_cls = "clip watermark watermark-sheen" if is_ref_s7 else "clip watermark"
    watermark_html = (
        f'      <div id="watermark" class="{wm_cls}" data-start="0" data-duration="{total_out_dur:.3f}" data-track-index="6">{html.escape(wm_clean)}</div>'
        if wm_clean
        else ""
    )

    # SpeedShor7s signature glowing red '!' reaction pop-in icon (vector SVG, zero missing asset risk!)
    bang_times: list[float] = []
    if is_ref_s7:
        raw_bangs = [round(float(z), 3) for z in clip.zoom_cues if 1.2 <= z < raw_payoff_rel - 1.5]
        if not raw_bangs and raw_payoff_rel > 6.0:
            raw_bangs = [round(raw_payoff_rel * 0.35, 3)]
        bang_times = raw_bangs[:2]
    bang_html = (
        '      <svg id="reaction-bang" class="reaction-bang" viewBox="0 0 60 120" width="66" height="132" xmlns="http://www.w3.org/2000/svg">'
        '<path d="M22 10 L38 10 L35 76 L25 76 Z" fill="#FF2A2A" stroke="#FF8A8A" stroke-width="1.5"/>'
        '<circle cx="30" cy="100" r="10" fill="#FF2A2A" stroke="#FF8A8A" stroke-width="1.5"/>'
        '</svg>'
        if bang_times
        else ""
    )

    # Audio tags for all 8 peak-aligned viral SFX hits (exact duration + non-overlapping lanes -> 0 lint warnings)
    import wave

    def _wav_dur(p: Path) -> float:
        try:
            with wave.open(str(p), "rb") as wf:
                return round(wf.getnframes() / max(1, wf.getframerate()), 3)
        except Exception:
            return 0.6

    sfx_durs = {k: _wav_dur(v) for k, v in sfx_map.items()}
    sfx_events = _build_sfx_events(clip, captions, raw_payoff_rel, style.sfx_volume_db)
    audio_nodes: list[str] = []
    lane_ends: list[float] = []
    for i, (name, t0, gain_db) in enumerate(sfx_events):
        start_s = max(0.0, t0)
        dur_s = min(sfx_durs.get(name, 0.5), max(0.1, total_out_dur - start_s))
        # Assign lowest non-overlapping Studio lane
        lane_idx = -1
        for li, le in enumerate(lane_ends):
            if start_s >= le + 0.02:
                lane_idx = li
                lane_ends[li] = start_s + dur_s
                break
        if lane_idx == -1:
            lane_idx = len(lane_ends)
            lane_ends.append(start_s + dur_s)
        vol = _db_to_linear(gain_db)
        audio_nodes.append(
            f'      <audio id="sfx-{i}-{name}" src="assets/sfx/{name}.wav" data-start="{start_s:.3f}" data-duration="{dur_s:.3f}" data-volume="{vol}" data-track-index="{10 + lane_idx}"></audio>'
        )
    if bgm_rel:
        bgm_vol = _db_to_linear(style.bgm_volume_db)
        audio_nodes.append(
            f'      <audio id="bgm-track" src="{bgm_rel}" data-start="0" data-duration="{total_out_dur:.3f}" data-volume="{bgm_vol}" data-track-index="{12 + len(lane_ends)}"></audio>'
        )

    # Real SpeedShor7s (leJHROpTll8) transition bursts (verified from 10fps strips trans_19s.jpg & trans_41s.jpg!):
    #   - 0.45s light-leak burst: blue-white bloom -> pure white -> hot pink/magenta leak fade
    #   - 0.10s full solid RED SLAM straight into 1.1s high-contrast B&W dramatic beat (23s–24s exact match!)
    #   - Climax white flash bloom -> sharp slow-mo + glowing white skull (62s–63s exact match!)
    flash_list: list[dict] = []
    light_leak_times: list[float] = []
    red_slam_time: float | None = None
    if is_ref_s7:
        if raw_payoff_rel > 8.0:
            light_leak_times.append(round(raw_payoff_rel * 0.32, 3))
        if raw_payoff_rel > 16.0:
            light_leak_times.append(round(raw_payoff_rel * 0.67, 3))
        if raw_payoff_rel > 10.0:
            red_slam_time = round(raw_payoff_rel * 0.46, 3)
        flash_list.append({"t": round(raw_payoff_rel, 3), "color": "#FFFFFF", "peak": 0.92, "in_dur": 0.0, "dur": 0.34})
    else:
        if style.enable_color_flashes:
            hex_map = {"pink": "#FF3BD4", "yellow": "#FFD900", "red": "#FF1E1E", "green": "#2BFF1A"}
            picked_cues = [
                cue for cue in clip.beat_cues
                if 2.2 <= float(cue["rel_sec"]) < raw_payoff_rel - 3.5
            ]
            if len(picked_cues) > 2:
                picked_cues = [picked_cues[0], picked_cues[-1]]
            for cue in picked_cues:
                t0 = float(cue["rel_sec"])
                win_dur = round(min(3.0, max(1.8, (raw_payoff_rel - t0) * 0.45)), 2)
                flash_list.append({
                    "t": round(t0, 3),
                    "color": hex_map.get(cue.get("flash_color", ""), "#FF3BD4"),
                    "peak": 0.17,
                    "in_dur": 0.25,
                    "dur": win_dur,
                })
        if style.enable_payoff_white_flash:
            flash_list.append({"t": round(raw_payoff_rel, 3), "color": "#FFFFFF", "peak": 0.55, "in_dur": 0.0, "dur": 0.28})

    zoom_list = [round(float(z), 3) for z in clip.zoom_cues if 0.5 <= z < raw_payoff_rel - 0.6] if style.enable_punch_zooms else []
    bw_time = (
        round(red_slam_time + 0.10, 3)
        if (is_ref_s7 and red_slam_time is not None)
        else (round(float(clip.beat_cues[len(clip.beat_cues) // 2]["rel_sec"]) + 0.35, 3) if (style.enable_bw_flash and clip.beat_cues) else None)
    )

    index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Speed Shorts — HyperFrames</title>
  <style>
    @font-face {{
      font-family: "PoppinsBlackItalic";
      src: url("assets/fonts/Poppins-BlackItalic.ttf") format("truetype");
      font-weight: 900;
      font-style: italic;
    }}
    @font-face {{
      font-family: "PoppinsExtraBold";
      src: url("assets/fonts/Poppins-ExtraBold.ttf") format("truetype");
      font-weight: 800;
      font-style: normal;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {style.width}px;
      height: {style.height}px;
      overflow: hidden;
      background: #000;
    }}
    #root {{
      position: relative;
      width: {style.width}px;
      height: {style.height}px;
      overflow: hidden;
      background: #000;
    }}
    #stage {{
      position: absolute;
      inset: 0;
      transform-origin: 50% 38%;
      z-index: 1;
    }}
    #stage video {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
    }}
    #flash-layer {{
      position: absolute;
      inset: 0;
      opacity: 0;
      pointer-events: none;
      mix-blend-mode: screen;
      z-index: 10;
    }}
    #bw-layer {{
      position: absolute;
      inset: 0;
      opacity: 0;
      pointer-events: none;
      backdrop-filter: saturate(0) contrast(1.24);
      -webkit-backdrop-filter: saturate(0) contrast(1.24);
      z-index: 9;
    }}
    .caption-group {{
      position: absolute;
      left: 0;
      right: 0;
      top: {int(style.caption_y_pct * 100)}%;
      transform: translateY(-50%);
      text-align: center;
      padding: {"26px 56px" if is_ref_s7 else "0 56px"};
      background: {"radial-gradient(ellipse 68% 62% at 50% 50%, rgba(0,0,0,0.48) 0%, rgba(0,0,0,0.20) 48%, rgba(0,0,0,0) 76%)" if is_ref_s7 else "none"};
      overflow: visible;
      pointer-events: none;
      z-index: 20;
      opacity: 0;
    }}
    .caption-group .w {{
      display: inline-block;
      font-family: "PoppinsBlackItalic", "Poppins", sans-serif;
      font-size: {style.font_size_ass}px;
      font-weight: 900;
      font-style: italic;
      letter-spacing: 2.2px;
      line-height: 1.08;
      text-transform: uppercase;
      margin: 0 7px;
      -webkit-text-stroke: 0.6px rgba(0, 0, 0, 0.55);
    }}
    .payoff-skull {{
      position: absolute;
      left: 50%;
      top: 40%;
      width: 225px;
      height: 225px;
      transform: translate(-50%, -50%);
      object-fit: contain;
      filter: drop-shadow(0 12px 26px rgba(0, 0, 0, 0.92));
      z-index: 22;
      opacity: 0;
    }}
    #payoff-title {{
      position: absolute;
      left: 0;
      right: 0;
      top: {payoff_top_pct}%;
      transform: translateY(-50%);
      text-align: center;
      padding: 0 50px;
      z-index: 23;
      opacity: 0;
    }}
    #payoff-title .w {{
      display: inline-block;
      font-family: "PoppinsBlackItalic", "Poppins", sans-serif;
      font-size: {int(style.font_size_ass * 1.12)}px;
      font-weight: 900;
      font-style: italic;
      letter-spacing: 2.6px;
      text-transform: uppercase;
      margin: 0 8px;
      -webkit-text-stroke: 0.8px rgba(0, 0, 0, 0.5);
    }}
    .watermark {{
      position: absolute;
      left: 0;
      right: 0;
      top: {"83%" if is_ref_s7 else "85%"};
      transform: translateY(-50%);
      text-align: center;
      font-family: "PoppinsBlackItalic", "PoppinsExtraBold", "Poppins", sans-serif;
      font-size: {"38px" if is_ref_s7 else "32px"};
      font-weight: {"900" if is_ref_s7 else "800"};
      font-style: {"italic" if is_ref_s7 else "normal"};
      letter-spacing: {"1.8px" if is_ref_s7 else "1.4px"};
      color: #FFFFFF;
      text-shadow: 0 3px 12px rgba(0, 0, 0, 0.96), 0 0 2px #000, -2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000, 2px 2px 0 #000;
      z-index: 25;
    }}
    /* Safe solid white + crisp dark outline watermark (always visible in BloodMotion without background-clip:text risk) */
    .watermark-sheen {{
      color: #FDE7F3;
      text-shadow:
        -2px -2px 0 rgba(0, 0, 0, 0.96),
        2px -2px 0 rgba(0, 0, 0, 0.96),
        -2px 2px 0 rgba(0, 0, 0, 0.96),
        2px 2px 0 rgba(0, 0, 0, 0.96),
        0 0 10px rgba(255, 110, 199, 0.78),
        0 0 22px rgba(103, 232, 249, 0.45);
    }}
    #red-slam {{
      position: absolute;
      inset: 0;
      background: #E60000;
      opacity: 0;
      pointer-events: none;
      z-index: 14;
    }}
    #leak-layer {{
      position: absolute;
      inset: 0;
      background: linear-gradient(135deg, rgba(168, 224, 255, 0.95) 0%, rgba(255, 255, 255, 1.0) 45%, rgba(255, 62, 165, 0.92) 100%);
      opacity: 0;
      pointer-events: none;
      mix-blend-mode: screen;
      z-index: 13;
    }}
    .reaction-bang {{
      position: absolute;
      left: 62%;
      top: 26%;
      transform: translate(-50%, -50%) rotate(5deg);
      filter: drop-shadow(0 0 10px #FF1E1E) drop-shadow(0 0 24px rgba(255,30,30,0.85)) drop-shadow(0 4px 12px rgba(0,0,0,0.9));
      pointer-events: none;
      opacity: 0;
      z-index: 21;
    }}
    #fade-out {{
      position: absolute;
      inset: 0;
      background: #000;
      opacity: 0;
      pointer-events: none;
      z-index: 30;
    }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total_out_dur:.3f}" data-width="{style.width}" data-height="{style.height}" data-fps="{style.fps}">
    <div id="stage" data-layout-allow-overflow>
      <video id="vid-buildup" class="clip" src="assets/buildup.mp4" data-start="0" data-duration="{raw_payoff_rel:.3f}" data-has-audio="true" data-track-index="1" playsinline></video>
      <video id="vid-payoff" class="clip" src="assets/payoff.mp4" data-start="{raw_payoff_rel:.3f}" data-duration="{slowmo_out_dur:.3f}" muted data-track-index="1" playsinline></video>
    </div>

    <div id="bw-layer" data-layout-allow-overlap></div>
    <div id="flash-layer" data-layout-allow-overlap></div>
    <div id="leak-layer" data-layout-allow-overlap></div>
    <div id="red-slam" data-layout-allow-overlap></div>

{chr(10).join(cap_nodes)}
{bang_html}
{skull_html}
{payoff_html}
{watermark_html}
    <div id="fade-out" data-layout-allow-overlap></div>

{chr(10).join(audio_nodes)}
  </div>

  <script src="assets/js/gsap.min.js"></script>
  <script>
    const PAYOFF_T = {raw_payoff_rel:.3f};
    const TOTAL_T = {total_out_dur:.3f};
    const SLOWMO_DUR = {slowmo_out_dur:.3f};
    const SHAKE_AMP = {int(style.shake_strength_px)};
    const FADE_DUR = {float(style.fade_out_sec):.3f};
    const CAPTIONS = {json.dumps(cap_js_items)};
    const FLASHES = {json.dumps(flash_list)};
    const ZOOMS = {json.dumps(zoom_list)};
    const BANG_TIMES = {json.dumps(bang_times)};
    const LIGHT_LEAKS = {json.dumps(light_leak_times)};
    const RED_SLAM_T = {json.dumps(red_slam_time)};
    const BW_TIME = {json.dumps(bw_time)};

    const tl = gsap.timeline({{ paused: true }});

    // CRITICAL: Keep #flash-layer and #bw-layer strictly hidden (opacity 0) except during brief windows!
    // (Prevents GSAP immediateRender:true from leaking a color tint across the entire video.)
    tl.set("#flash-layer", {{ opacity: 0 }}, 0);
    tl.set("#bw-layer", {{ opacity: 0 }}, 0);
    tl.set("#leak-layer", {{ opacity: 0 }}, 0);
    tl.set("#red-slam", {{ opacity: 0 }}, 0);

    // Exact SpeedShor7s 0.45s blue-white -> pure white -> magenta light-leak transition bursts
    LIGHT_LEAKS.forEach((lt) => {{
      tl.fromTo("#leak-layer", {{ opacity: 0 }}, {{ opacity: 0.95, duration: 0.12, ease: "power2.in", immediateRender: false }}, Math.max(0, lt - 0.12));
      tl.to("#leak-layer", {{ opacity: 0, duration: 0.34, ease: "power2.out", immediateRender: false }}, lt);
      tl.set("#leak-layer", {{ opacity: 0 }}, lt + 0.36);
    }});

    // Exact SpeedShor7s 0.10s full solid RED SLAM before dramatic B&W beat (23s -> 24s)
    if (RED_SLAM_T !== null) {{
      tl.set("#red-slam", {{ opacity: 1 }}, RED_SLAM_T);
      tl.set("#red-slam", {{ opacity: 0 }}, RED_SLAM_T + 0.10);
    }}

    FLASHES.forEach((f) => {{
      const endT = f.t + f.dur;
      tl.set("#flash-layer", {{ backgroundColor: f.color, opacity: 0 }}, Math.max(0, f.t - 0.01));
      if (f.in_dur > 0.02) {{
        tl.to("#flash-layer", {{ opacity: f.peak, duration: f.in_dur, ease: "power2.out", immediateRender: false }}, f.t);
        tl.to("#flash-layer", {{ opacity: 0, duration: Math.max(0.2, f.dur - f.in_dur), ease: "power2.inOut", immediateRender: false }}, f.t + f.in_dur);
      }} else {{
        tl.fromTo(
          "#flash-layer",
          {{ opacity: f.peak }},
          {{ opacity: 0, duration: f.dur, ease: "power2.out", immediateRender: false }},
          f.t
        );
      }}
      tl.set("#flash-layer", {{ opacity: 0 }}, endT + 0.01);
    }});

    // Brief B&W pop beat (2.0s story beat)
    if (BW_TIME !== null && BW_TIME > 1.2 && BW_TIME < PAYOFF_T - 2.2) {{
      tl.set("#bw-layer", {{ opacity: 1 }}, BW_TIME);
      tl.set("#bw-layer", {{ opacity: 0 }}, BW_TIME + 1.4);
    }}

    // Dynamic speaker-focus camera animation: smooth zoom-in / zoom-out breathing + punch-in focus hits!
    const breathStep = 2.8;
    let bt = 0.0;
    let bi = 0;
    while (bt < PAYOFF_T - 0.5) {{
      const nextBt = Math.min(PAYOFF_T - 0.2, bt + breathStep);
      const targetScale = bi % 2 === 0 ? 1.09 : 1.01;
      const driftX = bi % 2 === 0 ? -8 : 8;
      tl.to("#stage", {{ scale: targetScale, x: driftX, duration: Math.max(0.4, nextBt - bt), ease: "sine.inOut" }}, bt);
      bt = nextBt;
      bi += 1;
    }}

    // Punch-in focus zooms on speaking excitement spikes
    ZOOMS.forEach((zt) => {{
      tl.to("#stage", {{ scale: 1.20, y: -14, duration: 0.22, ease: "power3.out" }}, zt);
      tl.to("#stage", {{ scale: 1.03, y: 0, duration: 0.65, ease: "power2.inOut" }}, zt + 0.72);
    }});

    // Kinetic spring-pop captions
    CAPTIONS.forEach((c) => {{
      const sel = "#" + c.id;
      tl.fromTo(
        sel,
        {{ opacity: 0, scale: 0.86 }},
        {{ opacity: 1, scale: 1.06, duration: 0.10, ease: "back.out(2.2)", immediateRender: false }},
        c.start
      );
      tl.to(sel, {{ scale: 1.0, duration: 0.10, ease: "power2.out" }}, c.start + 0.10);
      tl.to(sel, {{ opacity: 0, duration: 0.10, ease: "power2.in" }}, Math.max(c.start + 0.14, c.end - 0.10));
      tl.set(sel, {{ opacity: 0 }}, c.end);
    }});

    // Deterministic climax slow zoom-in + camera shake during slow-mo payoff
    const shakeStep = 0.05;
    let st = PAYOFF_T;
    let si = 0;
    const paySpan = Math.max(0.5, TOTAL_T - PAYOFF_T);
    while (st < TOTAL_T - 0.06) {{
      const prog = Math.min(1.0, (st - PAYOFF_T) / paySpan);
      const sx = Math.round(Math.sin(si * 2.1) * Math.cos(si * 0.7) * SHAKE_AMP);
      const sy = Math.round(Math.cos(si * 1.9) * SHAKE_AMP * 0.85);
      const ps = +(1.07 + prog * 0.10).toFixed(3);
      tl.to("#stage", {{ x: sx, y: sy, scale: ps, duration: shakeStep, ease: "none" }}, st);
      st += shakeStep;
      si += 1;
    }}

    // Optional skull & optional payoff title entrance (omitted when payoff_text is blank!)
    const skullEl = document.getElementById("payoff-skull");
    if (skullEl) {{
      tl.fromTo("#payoff-skull", {{ opacity: 0, scale: 0.7 }}, {{ opacity: 1, scale: 1.0, duration: 0.16, ease: "back.out(2.0)", immediateRender: false }}, PAYOFF_T);
    }}
    const payoffEl = document.getElementById("payoff-title");
    if (payoffEl) {{
      tl.fromTo("#payoff-title", {{ opacity: 0, scale: 0.84 }}, {{ opacity: 1, scale: 1.06, duration: 0.18, ease: "back.out(2.2)", immediateRender: false }}, PAYOFF_T);
      tl.to("#payoff-title", {{ scale: 1.0, duration: 0.18, ease: "power2.out" }}, PAYOFF_T + 0.18);
    }}

    // SpeedShor7s glowing red '!' reaction pop-in synced to high-energy zoom spikes
    const bangEl = document.getElementById("reaction-bang");
    if (bangEl && BANG_TIMES.length) {{
      tl.set("#reaction-bang", {{ opacity: 0, scale: 0.35 }}, 0);
      BANG_TIMES.forEach((bt2) => {{
        tl.fromTo(
          "#reaction-bang",
          {{ opacity: 0, scale: 0.35 }},
          {{ opacity: 1, scale: 1.22, duration: 0.12, ease: "back.out(2.6)", immediateRender: false }},
          bt2
        );
        tl.to("#reaction-bang", {{ scale: 1.0, duration: 0.12, ease: "power2.out" }}, bt2 + 0.12);
        tl.to("#reaction-bang", {{ opacity: 0, scale: 0.75, duration: 0.18, ease: "power2.in" }}, bt2 + 1.15);
      }});
    }}

    // Subtle pink-cyan neon pulse on SpeedShor7s italic watermark (100% BloodMotion compatible)
    const wmEl = document.getElementById("watermark");
    if (wmEl && wmEl.classList.contains("watermark-sheen")) {{
      tl.to("#watermark", {{ opacity: 0.88, duration: 1.6, yoyo: true, repeat: Math.max(1, Math.floor(TOTAL_T / 1.6)), ease: "sine.inOut" }}, 0);
    }}

    // Smooth fade to black ending
    if (FADE_DUR > 0.05) {{
      tl.fromTo("#fade-out", {{ opacity: 0 }}, {{ opacity: 1, duration: FADE_DUR, ease: "power2.in" }}, Math.max(0, TOTAL_T - FADE_DUR));
    }}

    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
"""
    (project_dir / "index.html").write_text(index_html, encoding="utf-8")

    return {
        "project_dir": str(project_dir),
        "duration_sec": total_out_dur,
        "payoff_rel_sec": round(raw_payoff_rel, 3),
        "slowmo_out_dur_sec": round(slowmo_out_dur, 3),
        "fps": style.fps,
        "width": style.width,
        "height": style.height,
        "sfx_events_count": len(sfx_events),
        "captions": [
            {
                "start": c.start_sec,
                "end": c.end_sec,
                "text": c.text,
                "color": c.color_hex,
                "role": c.role,
            }
            for c in active_caps
        ],
        "beat_cues": clip.beat_cues,
        "payoff_text": payoff_text,
    }


def render_short_hyperframes(
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    captions: list[CaptionChunk],
    work_dir: Path,
    out_mp4: Path,
    style: EditStyleConfig,
    bgm_path: Path | None = None,
    payoff_text: str = "",
    quality: str = "looks",
) -> dict:
    """Build HyperFrames project and render final deterministic MP4 via `npx hyperframes render`."""
    project_dir = work_dir / f"hf_clip_{clip.index:02d}"
    meta = generate_hyperframes_project(
        project_dir=project_dir,
        video_path=video_path,
        clip=clip,
        crop_plan=crop_plan,
        captions=captions,
        style=style,
        bgm_path=bgm_path,
        payoff_text=payoff_text,
    )

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    npx = _find_npx()
    cmd = [
        npx, "--yes", "hyperframes", "render",
        "--fps", str(style.fps),
        "--quality", quality,
        "-o", str(out_mp4.resolve()),
    ]
    proc = subprocess.run(cmd, cwd=str(project_dir), env=_node_env(), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"HyperFrames render failed (exit {proc.returncode}):\n{(proc.stderr or proc.stdout)[-800:]}"
        )

    if not out_mp4.exists() or out_mp4.stat().st_size < 10_000:
        raise RuntimeError(f"HyperFrames output MP4 missing or empty: {out_mp4}")

    meta["output_mp4"] = str(out_mp4)
    meta["tracked_base_mp4"] = str(project_dir / "assets" / "buildup.mp4")
    meta["engine"] = "hyperframes"
    return meta


def _find_bloodmotion() -> str:
    candidates = [
        Path.home() / ".local" / "bin" / "bloodmotion",
        Path("/usr/local/bin/bloodmotion"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which("bloodmotion")
    if found:
        return found
    raise RuntimeError(
        "bloodmotion binary not found — install via "
        "`curl -fsSL https://github.com/bikinmotion/bloodmotion/releases/latest/download/install.sh | sh`"
    )


def render_short_bloodmotion(
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    captions: list[CaptionChunk],
    work_dir: Path,
    out_mp4: Path,
    style: EditStyleConfig,
    bgm_path: Path | None = None,
    payoff_text: str = "",
    quality: str = "looks",
) -> dict:
    """Build HyperFrames-compatible HTML+GSAP+Audio project and render via BloodMotion (no browser, ~7x faster)."""
    project_dir = work_dir / f"bm_clip_{clip.index:02d}"
    meta = generate_hyperframes_project(
        project_dir=project_dir,
        video_path=video_path,
        clip=clip,
        crop_plan=crop_plan,
        captions=captions,
        style=style,
        bgm_path=bgm_path,
        payoff_text=payoff_text,
    )

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    bm_bin = _find_bloodmotion()
    project_abs = project_dir.resolve()
    out_mp4_abs = out_mp4.resolve()

    # Non-fatal page compatibility check (prints clear JSON findings if any CSS feature is unsupported)
    check_proc = subprocess.run(
        [bm_bin, "check", str(project_abs), "--json"],
        cwd=str(project_abs),
        capture_output=True,
        text=True,
    )
    if check_proc.returncode != 0:
        snippet = (check_proc.stdout or check_proc.stderr or "").strip()[:500]
        print(f"[bloodmotion] check note (exit {check_proc.returncode}): {snippet}")

    cmd = [
        bm_bin, "render",
        str(project_abs),
        "--fps", str(style.fps),
        "--quality", quality,
        "--no-cache",
        "-o", str(out_mp4_abs),
    ]
    proc = subprocess.run(cmd, cwd=str(project_abs), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"BloodMotion render failed (exit {proc.returncode}):\n{(proc.stderr or proc.stdout)[-800:]}"
        )

    if not out_mp4.exists() or out_mp4.stat().st_size < 10_000:
        raise RuntimeError(f"BloodMotion output MP4 missing or empty: {out_mp4}")

    meta["output_mp4"] = str(out_mp4)
    meta["tracked_base_mp4"] = str(project_dir / "assets" / "buildup.mp4")
    meta["engine"] = "bloodmotion"
    return meta
