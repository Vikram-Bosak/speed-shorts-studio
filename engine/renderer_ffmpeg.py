"""FFmpeg rendering engine replicating the analyzed CapCut viral Shorts style."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .captions import CaptionChunk, write_ass_captions
from .config import ASSETS_DIR, FONTS_DIR, EditStyleConfig
from .highlight_finder import HighlightClip
from .sfx_gen import ensure_default_sfx, find_bgm
from .tracker import CropPlan, build_ffmpeg_crop_expr


def ensure_skull_png(out_path: Path | None = None) -> Path:
    """Create a clean crisp white skull icon PNG with soft drop shadow for payoff overlays."""
    target = out_path or (ASSETS_DIR / "skull.png")
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)

    size = 320
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Cranium + jaw
    draw.ellipse([54, 34, 266, 224], fill=(248, 248, 248, 255))
    draw.rounded_rectangle([96, 178, 224, 272], radius=24, fill=(248, 248, 248, 255))
    # Cheek indentation cutouts
    draw.ellipse([48, 174, 102, 226], fill=(0, 0, 0, 0))
    draw.ellipse([218, 174, 272, 226], fill=(0, 0, 0, 0))
    # Eyes
    draw.ellipse([88, 108, 142, 166], fill=(22, 22, 24, 255))
    draw.ellipse([178, 108, 232, 166], fill=(22, 22, 24, 255))
    # Nose
    draw.polygon([(160, 168), (144, 202), (176, 202)], fill=(22, 22, 24, 255))
    # Teeth gaps
    for tx in (126, 148, 172, 194):
        draw.rectangle([tx - 4, 230, tx + 4, 274], fill=(22, 22, 24, 255))

    # Subtle outer drop shadow
    shadow = img.split()[3].filter(ImageFilter.GaussianBlur(10))
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (size, size), (0, 0, 0, 175))
    bg.paste(shadow_layer, (0, 6), shadow)
    bg.alpha_composite(img)
    bg.save(target)
    return target


def _escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def render_short_ffmpeg(
    video_path: Path,
    clip: HighlightClip,
    crop_plan: CropPlan,
    captions: list[CaptionChunk],
    work_dir: Path,
    out_mp4: Path,
    style: EditStyleConfig,
    bgm_path: Path | None = None,
    payoff_text: str = "*BRO GOT HUMBLED*",
) -> dict:
    """Render a 1080x1920 60fps Short with tracking, flashes, slow-mo payoff, shake, captions, SFX & BGM."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    clip_dur = max(2.0, clip.end_sec - clip.start_sec)
    # Keep slow-mo payoff at ~82% into the clip (climax hit)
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

    # Step 1: Extract tracked 9:16 base segment (1080x1920 @ 60fps) cleanly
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

    # Step 2: Compose buildup + 0.2x slow-mo payoff (Berlin + Blur + 3x Shake) + flashes + punch zooms + skull + captions + SFX + BGM
    flash_filters = []
    if style.enable_color_flashes:
        flash_hex = {
            "pink": "0xFF3BD4",
            "yellow": "0xFFE600",
            "red": "0xFF1E1E",
            "green": "0x2BFF14",
        }
        for cue in clip.beat_cues:
            t0 = float(cue["rel_sec"])
            if t0 >= raw_payoff_rel - 0.15:
                continue
            col = flash_hex.get(cue["flash_color"], "0xFFFFFF")
            flash_filters.append(
                f"drawbox=x=0:y=0:w=iw:h=ih:color={col}@0.30:t=fill:enable='between(t,{t0:.2f},{t0 + 0.14:.2f})'"
            )
            flash_filters.append(
                f"drawbox=x=0:y=0:w=iw:h=ih:color={col}@0.14:t=fill:enable='between(t,{t0 + 0.14:.2f},{t0 + 0.32:.2f})'"
            )
    if style.enable_bw_flash and clip.beat_cues:
        # Brief high-contrast B&W beat flash (seen in HZSh5WnLx6Y & NYjLwZT-ylM)
        bw_t = float(clip.beat_cues[len(clip.beat_cues) // 2]["rel_sec"])
        if 1.0 < bw_t < raw_payoff_rel - 0.8:
            flash_filters.append(
                f"eq=saturation=0.0:contrast=1.22:enable='between(t,{bw_t + 0.35:.2f},{bw_t + 0.85:.2f})'"
            )
    flash_chain = ("," + ",".join(flash_filters)) if flash_filters else ""

    zoom_chain = ""
    if style.enable_punch_zooms and clip.zoom_cues:
        valid_zooms = [z for z in clip.zoom_cues if 0.5 <= z < raw_payoff_rel - 0.6]
        if valid_zooms:
            cond = "+".join(f"between(t,{z:.2f},{z + 0.45:.2f})" for z in valid_zooms)
            zw = f"if(gt({cond},0),{int(style.width * 1.12)},{style.width})"
            zh = f"if(gt({cond},0),{int(style.height * 1.12)},{style.height})"
            zoom_chain = (
                f",scale=w='{zw}':h='{zh}':eval=frame:flags=bilinear,"
                f"crop={style.width}:{style.height}:(iw-{style.width})/2:(ih-{style.height})/2"
            )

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
    skull_y = int(style.height * 0.44) - 115

    if style.show_skull:
        overlay_stage = (
            f"[1:v]scale=220:220[skull];"
            f"[vbase][skull]overlay=(W-w)/2:{skull_y}:enable='between(t,{raw_payoff_rel:.3f},{total_out_dur:.3f})'[vskull];"
            f"[vskull]{ass_filter}{fade_chain}[vout]"
        )
    else:
        overlay_stage = f"[1:v]nullsink;[vbase]{ass_filter}{fade_chain}[vout]"

    # Video filter graph:
    # - [0:v] split into buildup [vpre] and climax slow-mo [vpost]
    # - [vpost]: trim slowmo window -> slowmo -> Berlin grade -> motion trail/blur -> scale+shake crop
    # - concat -> optional skull overlay during payoff -> mixed-color glowing ASS captions -> fade out
    v_graph = (
        f"[0:v]split=2[vpre_in][vpost_in];"
        f"[vpre_in]trim=start=0:end={raw_payoff_rel:.3f},setpts=PTS-STARTPTS"
        f"{zoom_chain}{flash_chain},setsar=1[vpre];"
        f"[vpost_in]trim=start={raw_payoff_rel:.3f}:end={raw_payoff_rel + slowmo_src_dur:.3f},"
        f"setpts={pts_mult:.2f}*(PTS-STARTPTS),"
        f"fps={style.fps},"
        f"eq=saturation={style.berlin_saturation}:contrast={style.berlin_contrast}:brightness=-0.03,"
        f"tmix=frames=3:weights='1 2 4',"
        f"gblur=sigma=3.0,"
        f"scale={pad_w}:{pad_h}:flags=bilinear,"
        f"crop={style.width}:{style.height}:"
        f"x='{amp}+{amp}*sin(2*PI*{freq}*t)*cos(2*PI*3.7*t)':"
        f"y='{amp}+{amp}*cos(2*PI*{freq * 0.85}*t)',setsar=1[vpost];"
        f"[vpre][vpost]concat=n=2:v=1:a=0[vbase];"
        + overlay_stage
    )

    # Audio inputs:
    # 0: tracked_base
    # 1: skull.png
    # 2: whoosh.wav
    # 3: boom.wav
    # 4: ding.wav
    # 5 (optional): bgm
    inputs = [
        "-i", str(tracked_base),
        "-loop", "1", "-t", f"{total_out_dur:.3f}", "-i", str(skull_path),
        "-i", str(sfx_map["whoosh"]),
        "-i", str(sfx_map["boom"]),
        "-i", str(sfx_map["ding"]),
    ]
    if resolved_bgm:
        inputs.extend(["-stream_loop", "-1", "-i", str(resolved_bgm)])

    # Original voice/audio stops cleanly at payoff hit (replaced by boom + phonk drop during 0.2x slowmo)
    a_parts = [
        f"[0:a]atrim=start=0:end={raw_payoff_rel:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={max(0.0, raw_payoff_rel - 0.12):.3f}:d=0.12,apad=whole_dur={total_out_dur:.3f}[amain]"
    ]
    mix_labels = ["[amain]"]

    sfx_input_idx = {"whoosh": 2, "boom": 3, "ding": 4}
    sfx_cnt = 0
    for cue in clip.beat_cues:
        t0 = float(cue["rel_sec"])
        if t0 >= raw_payoff_rel - 0.15:
            continue
        in_i = sfx_input_idx.get(cue["sfx"], 3)
        delay_ms = max(0, int(round(t0 * 1000)))
        lbl = f"[asfx{sfx_cnt}]"
        sfx_cnt += 1
        a_parts.append(
            f"[{in_i}:a]aformat=channel_layouts=stereo:sample_rates=44100,"
            f"volume={style.sfx_volume_db}dB,adelay={delay_ms}|{delay_ms}[asfx_d{sfx_cnt}];"
            f"[asfx_d{sfx_cnt}]apad=whole_dur={total_out_dur:.3f}{lbl}"
        )
        mix_labels.append(lbl)

    # Payoff impact boom right when 0.2x slow-mo begins
    payoff_ms = max(0, int(round(raw_payoff_rel * 1000)))
    a_parts.append(
        f"[3:a]aformat=channel_layouts=stereo:sample_rates=44100,"
        f"volume=0dB,adelay={payoff_ms}|{payoff_ms},apad=whole_dur={total_out_dur:.3f}[apayoff]"
    )
    mix_labels.append("[apayoff]")

    if resolved_bgm:
        # Quiet -9.5 dB during buildup, boost to -4.5 dB on the slow-mo climax drop
        a_parts.append(
            f"[5:a]atrim=start=0:end={total_out_dur:.3f},asetpts=PTS-STARTPTS,"
            f"aformat=channel_layouts=stereo:sample_rates=44100,"
            f"volume='if(lt(t,{raw_payoff_rel:.3f}),pow(10,{style.bgm_volume_db}/20),pow(10,-4.5/20))':eval=frame[abgm]"
        )
        mix_labels.append("[abgm]")

    mix_expr = (
        "".join(mix_labels)
        + f"amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
        + f"loudnorm=I={style.target_lufs:.1f}:TP=-0.5:LRA=11,"
        + "alimiter=limit=0.95[aout]"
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
        "payoff_text": payoff_text,
    }
