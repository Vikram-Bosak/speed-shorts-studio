"""FFmpeg rendering engine matched to full-HD 1080x1440 deagzzzshorts reference Shorts.

Includes:
- Native 3:4 (1080x1440 @ 60fps) tracked crop (or preset resolution)
- Video clarity sharpen + rich color + TRUE soft highlight bloom/glow + subtle vignette
- Opening white flash + pink/yellow/red/green beat washes + B&W flash + payoff white flash
- 3-layer neon glow bold italic ASS captions + optional upright @HANDLE watermark
- Full punchy 8-SFX timeline (whoosh, boom, ding, pop, hit, riser, shutter, subdrop) peak-aligned to scene cuts/onsets/zooms/captions/payoff
- Reference loudness normalization (-13.0 LUFS)
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .captions import CaptionChunk, write_ass_captions
from .config import ASSETS_DIR, FONTS_DIR, EditStyleConfig
from .highlight_finder import HighlightClip
from .sfx_gen import SFX_PEAK_OFFSET_SEC, ensure_default_sfx, find_bgm
from .tracker import CropPlan, build_ffmpeg_crop_expr


def ensure_skull_png(out_path: Path | None = None) -> Path:
    """Create a clean crisp white skull icon PNG with soft drop shadow for payoff overlays."""
    target = out_path or (ASSETS_DIR / "skull.png")
    if target.exists():
        return target
    from PIL import Image, ImageDraw, ImageFilter

    target.parent.mkdir(parents=True, exist_ok=True)
    size = 320
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([54, 34, 266, 224], fill=(248, 248, 248, 255))
    draw.rounded_rectangle([96, 178, 224, 272], radius=24, fill=(248, 248, 248, 255))
    draw.ellipse([48, 174, 102, 226], fill=(0, 0, 0, 0))
    draw.ellipse([218, 174, 272, 226], fill=(0, 0, 0, 0))
    draw.ellipse([88, 108, 142, 166], fill=(22, 22, 24, 255))
    draw.ellipse([178, 108, 232, 166], fill=(22, 22, 24, 255))
    draw.polygon([(160, 168), (144, 202), (176, 202)], fill=(22, 22, 24, 255))
    for tx in (126, 148, 172, 194):
        draw.rectangle([tx - 4, 230, tx + 4, 274], fill=(22, 22, 24, 255))

    shadow = img.split()[3].filter(ImageFilter.GaussianBlur(10))
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (size, size), (0, 0, 0, 175))
    bg.paste(shadow_layer, (0, 6), shadow)
    bg.alpha_composite(img)
    bg.save(target)
    return target


def _escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _aligned_sfx_start(sfx_name: str, target_peak_sec: float) -> float:
    """Shift SFX start earlier by its acoustic peak offset so impact hits EXACTLY on frame!"""
    offset = SFX_PEAK_OFFSET_SEC.get(sfx_name, 0.0)
    return max(0.0, round(target_peak_sec - offset, 3))


def _build_sfx_events(
    clip: HighlightClip,
    captions: list[CaptionChunk],
    raw_payoff_rel: float,
    base_db: float,
) -> list[tuple[str, float, float]]:
    """Build tight, frame-synced multi-SFX hits locked to REAL cuts, flashes, zooms, captions & payoff."""
    events: list[tuple[str, float, float]] = []
    used_peaks: list[float] = []

    def can_place(peak_t: float, min_gap: float = 0.45) -> bool:
        return all(abs(peak_t - p) >= min_gap for p in used_peaks)

    def add_sfx(name: str, peak_t: float, gain_db: float, min_gap: float = 0.45) -> None:
        if peak_t < 0.0 or peak_t > raw_payoff_rel + 0.05:
            return
        if not can_place(peak_t, min_gap=min_gap):
            return
        used_peaks.append(peak_t)
        events.append((name, _aligned_sfx_start(name, peak_t), gain_db))

    # 1. Opening hook flash (peaks right at frame 0.08s)
    add_sfx("shutter", 0.08, base_db - 0.5, min_gap=0.05)

    # 2. REAL visual scene cuts -> whoosh peaks ON the exact cut frame!
    scene_cuts = list(getattr(clip, "scene_cuts", []) or [])
    for idx, ct in enumerate(scene_cuts[:6]):
        if 0.6 <= ct < raw_payoff_rel - 1.3:
            sfx_name = "whoosh" if idx % 2 == 0 else "hit"
            add_sfx(sfx_name, float(ct), base_db - (0.5 if sfx_name == "whoosh" else 1.5), min_gap=0.85)

    # 3. Audio-onset flash beats (exact flash frame = exact SFX peak!)
    for cue in clip.beat_cues:
        t0 = float(cue["rel_sec"])
        if 0.5 <= t0 < raw_payoff_rel - 1.0:
            sfx_name = cue.get("sfx", "boom")
            gain = base_db + (1.0 if sfx_name == "boom" else -0.5)
            add_sfx(sfx_name, t0, gain, min_gap=0.4)

    # 4. Punch-in zoom cues -> tight chest-punch hit ON the exact zoom frame
    for z in clip.zoom_cues:
        zt = float(z)
        if 0.7 <= zt < raw_payoff_rel - 1.0:
            add_sfx("hit", zt, base_db - 1.0, min_gap=0.45)

    # 5. Subtle caption pop clicks on key hype/action words (kept lighter so speech stays crystal clear)
    pop_count = 0
    for ch in captions:
        if pop_count >= 5 or ch.start_sec >= raw_payoff_rel - 1.3:
            break
        if ch.role in ("hype", "success", "action") and can_place(ch.start_sec, min_gap=2.2):
            add_sfx("pop", ch.start_sec, base_db - 4.5, min_gap=0.45)
            pop_count += 1

    # 6. Pre-payoff dramatic tension riser (peaks EXACTLY at raw_payoff_rel!)
    events.append(("riser", _aligned_sfx_start("riser", raw_payoff_rel), base_db - 1.5))

    # 7. Climax slow-mo payoff impact (heavy Vine Boom + deep 808 subdrop layered!)
    events.append(("boom", _aligned_sfx_start("boom", raw_payoff_rel), base_db + 1.5))
    events.append(("subdrop", _aligned_sfx_start("subdrop", raw_payoff_rel + 0.04), base_db - 1.0))

    events.sort(key=lambda e: e[1])
    return events


def render_short_ffmpeg(
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    captions: list[CaptionChunk],
    work_dir: Path,
    out_mp4: Path,
    style: EditStyleConfig,
    bgm_path: Path | None = None,
    payoff_text: str = "",
) -> dict:
    """Render a 1080x1440 (3:4) 60fps viral Short matching analyzed deagzzzshorts edits."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    clip_dur = max(2.0, clip.end_sec - clip.start_sec)
    raw_payoff_rel = max(2.0, min(clip_dur - style.slowmo_source_window_sec - 0.1, clip.payoff_sec - clip.start_sec))
    slowmo_src_dur = style.slowmo_source_window_sec
    slowmo_out_dur = slowmo_src_dur / style.slowmo_factor
    total_out_dur = raw_payoff_rel + slowmo_out_dur

    ass_path = write_ass_captions(
        captions,
        work_dir / f"clip_{clip.index:02d}.ass",
        style,
        payoff_rel_sec=raw_payoff_rel,
        payoff_text=payoff_text,
        slowmo_duration_sec=slowmo_out_dur,
    )
    skull_path = ensure_skull_png()
    sfx_map = ensure_default_sfx()
    resolved_bgm = find_bgm(bgm_path)

    # Step 1: Extract tracked base segment (1080x1440 @ 60fps) cleanly
    tracked_base = work_dir / f"clip_{clip.index:02d}_tracked.mp4"
    x_expr = build_ffmpeg_crop_expr(crop_plan.keyframes, 1)
    y_expr = build_ffmpeg_crop_expr(crop_plan.keyframes, 2)

    base_vf = (
        f"crop={crop_plan.crop_width}:{crop_plan.crop_height}:x='{x_expr}':y='{y_expr}',"
        f"scale={style.width}:{style.height}:flags=lanczos,"
        f"fps={style.fps},setsar=1"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{clip.start_sec:.3f}",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            str(video_path),
            "-vf",
            base_vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-c:a",
            "aac",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(tracked_base),
        ],
        check=True,
    )

    # Step 2: Brief 2-3s color-accent windows (NOT whole video!) + opening white flash + B&W beat
    flash_filters = [
        # Crisp opening hook white flash (0.20s)
        "drawbox=x=0:y=0:w=iw:h=ih:color=0xFFFFFF@0.38:t=fill:enable='between(t,0.00,0.09)'",
        "drawbox=x=0:y=0:w=iw:h=ih:color=0xFFFFFF@0.15:t=fill:enable='between(t,0.09,0.20)'",
    ]
    if style.enable_color_flashes:
        flash_hex = {
            "pink": "0xFF3BD4",
            "yellow": "0xFFD900",
            "red": "0xFF1E1E",
            "green": "0x2BFF1A",
        }
        # Only 2 brief 2-3s color-accent moments in the middle so the rest stays clean natural video!
        picked_cues = [
            c for c in clip.beat_cues
            if 2.2 <= float(c["rel_sec"]) < raw_payoff_rel - 3.5
        ]
        if len(picked_cues) > 2:
            picked_cues = [picked_cues[0], picked_cues[-1]]
        for cue in picked_cues:
            t0 = float(cue["rel_sec"])
            win_dur = min(3.0, max(1.8, (raw_payoff_rel - t0) * 0.45))
            col = flash_hex.get(cue["flash_color"], "0xFF3BD4")
            flash_filters.append(
                f"drawbox=x=0:y=0:w=iw:h=ih:color={col}@0.16:t=fill:enable='between(t,{t0:.2f},{t0 + win_dur:.2f})'"
            )
    if style.enable_bw_flash and clip.beat_cues:
        bw_t = float(clip.beat_cues[len(clip.beat_cues) // 2]["rel_sec"])
        if 1.5 < bw_t < raw_payoff_rel - 2.2:
            flash_filters.append(
                f"eq=saturation=0.0:contrast=1.22:enable='between(t,{bw_t + 0.35:.2f},{bw_t + 1.85:.2f})'"
            )
    flash_chain = "," + ",".join(flash_filters)

    # Smooth dynamic camera Zoom-In / Zoom-Out breathing + speaker-focus punch-in zooms!
    zoom_chain = ""
    if style.enable_punch_zooms:
        valid_zooms = [z for z in clip.zoom_cues if 0.8 <= z < raw_payoff_rel - 1.0]
        # Continuous smooth breathing zoom (1.04 <-> 1.085) + smooth bump (+0.13) on speaking spikes
        bump_terms = [
            f"0.13*between(t,{z:.2f},{z + 1.15:.2f})*sin(PI*(t-{z:.2f})/1.15)"
            for z in valid_zooms
        ]
        zoom_expr = "1.045+0.04*sin(2*PI*t/6.0)" + (("+" + "+".join(bump_terms)) if bump_terms else "")
        zw = f"max({style.width},trunc(({style.width}*({zoom_expr}))/2)*2)"
        zh = f"max({style.height},trunc(({style.height}*({zoom_expr}))/2)*2)"
        # Crop biased toward upper-center (0.38) so zooms push right onto the speaking face!
        zoom_chain = (
            f",scale=w='{zw}':h='{zh}':eval=frame:flags=bilinear,"
            f"crop={style.width}:{style.height}:'(iw-{style.width})/2':'(ih-{style.height})*0.38'"
        )

    # Video clarity + rich grade + vignette (matches sharp vibrant look in all 5 HD frames)
    grade_chain = (
        f",unsharp=5:5:{style.video_sharpen:.2f}:5:5:0.0,"
        f"eq=contrast={style.video_contrast:.2f}:saturation={style.video_saturation:.2f}:brightness=0.015"
    )
    if style.enable_vignette:
        grade_chain += ",vignette=angle=PI/4.6"

    fonts_dir = _escape_filter_path(FONTS_DIR) if FONTS_DIR.exists() else ""
    ass_escaped = _escape_filter_path(ass_path)
    ass_filter = f"ass='{ass_escaped}'" + (f":fontsdir='{fonts_dir}'" if fonts_dir else "")

    amp = style.shake_strength_px
    freq = style.shake_freq_hz
    pad_w = style.width + amp * 2
    pad_h = style.height + amp * 2
    pts_mult = 1.0 / style.slowmo_factor
    fade_out_dur = max(0.0, float(style.fade_out_sec))
    fade_start = max(0.0, total_out_dur - fade_out_dur)
    fade_chain = f",fade=t=out:st={fade_start:.3f}:d={fade_out_dur:.3f}" if fade_out_dur > 0.05 else ""
    skull_y = int(style.height * 0.42) - 115

    # Climax payoff entry white flash (seen in vZA0_Z4gzWA @ 53.2s)
    payoff_flash = ""
    if style.enable_payoff_white_flash:
        payoff_flash = (
            f",drawbox=x=0:y=0:w=iw:h=ih:color=0xFFFFFF@0.65:t=fill:enable='between(t,0.00,0.12)'"
            f",drawbox=x=0:y=0:w=iw:h=ih:color=0xFFFFFF@0.28:t=fill:enable='between(t,0.12,0.28)'"
        )

    # Real soft highlight Bloom / Video Glow on buildup + whole clip
    if style.enable_video_glow:
        glow_op = max(0.05, min(0.45, float(style.video_glow_opacity)))
        bloom_stage = (
            f"[vbase_raw]split=2[vg_main][vg_src];"
            f"[vg_src]eq=brightness=-0.16:contrast=1.45,gblur=sigma=18[vg_blur];"
            f"[vg_main][vg_blur]blend=all_mode=screen:all_opacity={glow_op:.2f}[vbase];"
        )
    else:
        bloom_stage = "[vbase_raw]copy[vbase];"

    if style.show_skull:
        overlay_stage = (
            f"[1:v]scale=225:225[skull];"
            f"[vbase][skull]overlay=(W-w)/2:{skull_y}:enable='between(t,{raw_payoff_rel:.3f},{total_out_dur:.3f})'[vskull];"
            f"[vskull]{ass_filter}{fade_chain}[vout]"
        )
    else:
        overlay_stage = f"[1:v]nullsink;[vbase]{ass_filter}{fade_chain}[vout]"

    v_graph = (
        f"[0:v]split=2[vpre_in][vpost_in];"
        f"[vpre_in]trim=start=0:end={raw_payoff_rel:.3f},setpts=PTS-STARTPTS"
        f"{zoom_chain}{grade_chain}{flash_chain},setsar=1[vpre];"
        f"[vpost_in]trim=start={raw_payoff_rel:.3f}:end={raw_payoff_rel + slowmo_src_dur:.3f},"
        f"setpts={pts_mult:.2f}*(PTS-STARTPTS),"
        f"fps={style.fps},"
        f"eq=saturation={style.berlin_saturation}:contrast={style.berlin_contrast}:brightness=-0.02,"
        f"tmix=frames=3:weights='1 2 4',"
        f"gblur=sigma=2.6,"
        f"scale={pad_w}:{pad_h}:flags=bilinear,"
        f"crop={style.width}:{style.height}:"
        f"x='{amp}+{amp}*sin(2*PI*{freq}*t)*cos(2*PI*3.7*t)':"
        f"y='{amp}+{amp}*cos(2*PI*{freq * 0.85}*t)'"
        f"{payoff_flash},setsar=1[vpost];"
        f"[vpre][vpost]concat=n=2:v=1:a=0[vbase_raw];"
        + bloom_stage
        + overlay_stage
    )

    # Audio inputs:
    # 0: tracked_base | 1: skull.png | 2: whoosh | 3: boom | 4: ding | 5: pop | 6: hit | 7: riser | 8: shutter | 9: subdrop | 10 (opt): bgm
    inputs = [
        "-i", str(tracked_base),
        "-loop", "1", "-t", f"{total_out_dur:.3f}", "-i", str(skull_path),
        "-i", str(sfx_map["whoosh"]),
        "-i", str(sfx_map["boom"]),
        "-i", str(sfx_map["ding"]),
        "-i", str(sfx_map["pop"]),
        "-i", str(sfx_map["hit"]),
        "-i", str(sfx_map["riser"]),
        "-i", str(sfx_map["shutter"]),
        "-i", str(sfx_map["subdrop"]),
    ]
    if resolved_bgm:
        inputs.extend(["-stream_loop", "-1", "-i", str(resolved_bgm)])

    a_parts = [
        f"[0:a]atrim=start=0:end={raw_payoff_rel:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={max(0.0, raw_payoff_rel - 0.10):.3f}:d=0.10,apad=whole_dur={total_out_dur:.3f}[amain]"
    ]
    mix_labels = ["[amain]"]

    sfx_idx_map = {
        "whoosh": 2,
        "boom": 3,
        "ding": 4,
        "pop": 5,
        "hit": 6,
        "riser": 7,
        "shutter": 8,
        "subdrop": 9,
    }
    sfx_events = _build_sfx_events(clip, captions, raw_payoff_rel, style.sfx_volume_db)
    for i, (sfx_name, t0, gain_db) in enumerate(sfx_events):
        in_i = sfx_idx_map.get(sfx_name, 3)
        delay_ms = max(0, int(round(t0 * 1000)))
        lbl = f"[asfx{i}]"
        a_parts.append(
            f"[{in_i}:a]aformat=channel_layouts=stereo:sample_rates=44100,"
            f"volume={gain_db:.1f}dB,adelay={delay_ms}|{delay_ms},"
            f"apad=whole_dur={total_out_dur:.3f}{lbl}"
        )
        mix_labels.append(lbl)

    if resolved_bgm:
        a_parts.append(
            f"[10:a]atrim=start=0:end={total_out_dur:.3f},asetpts=PTS-STARTPTS,"
            f"aformat=channel_layouts=stereo:sample_rates=44100,"
            f"volume='if(lt(t,{raw_payoff_rel:.3f}),pow(10,{style.bgm_volume_db}/20),pow(10,-4.0/20))':eval=frame[abgm]"
        )
        mix_labels.append("[abgm]")

    mix_expr = (
        "".join(mix_labels)
        + f"amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
        + f"loudnorm=I={style.target_lufs:.1f}:TP=-0.3:LRA=10,"
        + "alimiter=limit=0.97[aout]"
    )
    full_filter = v_graph + ";" + ";".join(a_parts) + ";" + mix_expr

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            *inputs,
            "-filter_complex",
            full_filter,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-t",
            f"{total_out_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )

    return {
        "output_mp4": str(out_mp4),
        "tracked_base_mp4": str(tracked_base),
        "duration_sec": round(total_out_dur, 3),
        "payoff_rel_sec": round(raw_payoff_rel, 3),
        "slowmo_out_dur_sec": round(slowmo_out_dur, 3),
        "fps": style.fps,
        "width": style.width,
        "height": style.height,
        "captions": [
            {
                "start": c.start_sec,
                "end": c.end_sec,
                "text": c.text,
                "color": c.color_hex,
                "role": c.role,
            }
            for c in captions
            if c.start_sec < raw_payoff_rel
        ],
        "beat_cues": clip.beat_cues,
        "sfx_events_count": len(sfx_events),
        "payoff_text": payoff_text,
    }
