"""Subject tracking & smooth 9:16 vertical crop keyframe generator."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class CropPlan:
    """Smooth piecewise-linear crop trajectory for FFmpeg."""

    src_width: int
    src_height: int
    crop_width: int
    crop_height: int
    keyframes: list[tuple[float, int, int]]  # (rel_sec, x_top_left, y_top_left)


def _clamp_crop(cx: float, cy: float, src_w: int, src_h: int, crop_w: int, crop_h: int) -> tuple[int, int]:
    x = int(round(cx - crop_w / 2.0))
    y = int(round(cy - crop_h / 2.0))
    x = max(0, min(src_w - crop_w, x))
    y = max(0, min(src_h - crop_h, y))
    return x, y


def track_subject_crop(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    target_aspect: float = 9.0 / 16.0,
    sample_fps: float = 5.0,
    ema_alpha: float = 0.16,
    zoom_bias: float = 1.05,
) -> CropPlan:
    """Track the primary face/subject across [start_sec, end_sec] and smooth crop coordinates."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video for tracking: {video_path}")

    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    # Compute 9:16 crop dimensions inside source resolution (ensure even integers)
    max_crop_h = int(src_h / zoom_bias)
    crop_w = int(round(max_crop_h * target_aspect))
    if crop_w > src_w:
        crop_w = src_w
        max_crop_h = int(round(crop_w / target_aspect))
    crop_w = max(2, crop_w - (crop_w % 2))
    crop_h = max(2, max_crop_h - (max_crop_h % 2))

    cascade_cls = getattr(cv2, "CascadeClassifier", None)
    data_mod = getattr(cv2, "data", None)
    face_cascade = None
    if cascade_cls is not None and data_mod is not None:
        cascade_path = data_mod.haarcascades + "haarcascade_frontalface_default.xml"
        candidate = cascade_cls(cascade_path)
        if not candidate.empty():
            face_cascade = candidate

    duration = max(0.5, end_sec - start_sec)
    frame_stride = max(1, int(round(fps / sample_fps)))
    total_frames = max(1, int(round(duration * fps)))

    raw_t: list[float] = []
    raw_cx: list[float] = []
    raw_cy: list[float] = []
    prev_gray: np.ndarray | None = None
    last_cx, last_cy = src_w / 2.0, src_h * 0.45

    try:
        # Seek once to clip start, then step sequentially (50x faster than per-sample seeking)
        cap.set(cv2.CAP_PROP_POS_MSEC, start_sec * 1000.0)
        for frame_i in range(total_frames):
            ok = cap.grab()
            if not ok:
                break
            if frame_i % frame_stride != 0 and frame_i != total_frames - 1:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                continue

            raw_t.append(frame_i / fps)
            scale = 480.0 / max(1, src_w)
            small_w = max(64, int(src_w * scale))
            small_h = max(64, int(src_h * scale))
            small = cv2.resize(frame, (small_w, small_h))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            faces = (
                face_cascade.detectMultiScale(
                    gray, scaleFactor=1.15, minNeighbors=5, minSize=(28, 28)
                )
                if face_cascade is not None
                else ()
            )
            if len(faces) > 0:
                sorted_faces = sorted(faces, key=lambda b: b[2] * b[3], reverse=True)
                fx1, fy1, fw1, fh1 = sorted_faces[0]
                cx1 = (fx1 + fw1 * 0.5) / scale
                cy1 = (fy1 + fh1 * 0.65) / scale
                # Multi-subject framing: if a 2nd prominent person is nearby, frame between both
                if len(sorted_faces) > 1 and (sorted_faces[1][2] * sorted_faces[1][3]) >= 0.30 * (fw1 * fh1):
                    fx2, fy2, fw2, fh2 = sorted_faces[1]
                    cx2 = (fx2 + fw2 * 0.5) / scale
                    cy2 = (fy2 + fh2 * 0.65) / scale
                    if abs(cx1 - cx2) <= crop_w * 0.75:
                        cx = 0.55 * cx1 + 0.45 * cx2
                        cy = 0.55 * cy1 + 0.45 * cy2
                    else:
                        cx, cy = cx1, cy1
                else:
                    cx, cy = cx1, cy1
                last_cx, last_cy = cx, cy
            elif prev_gray is not None:
                diff = cv2.absdiff(gray, prev_gray)
                _, thresh = cv2.threshold(diff, 22, 255, cv2.THRESH_BINARY)
                m = cv2.moments(thresh)
                if m["m00"] > 500:
                    cx = (m["m10"] / m["m00"]) / scale
                    cy = (m["m01"] / m["m00"]) / scale
                    last_cx = 0.7 * last_cx + 0.3 * cx
                    last_cy = 0.7 * last_cy + 0.3 * cy

            prev_gray = gray
            raw_cx.append(last_cx)
            raw_cy.append(last_cy)
    finally:
        cap.release()

    if not raw_t:
        x, y = _clamp_crop(last_cx, last_cy, src_w, src_h, crop_w, crop_h)
        return CropPlan(src_w, src_h, crop_w, crop_h, [(0.0, x, y)])

    # Forward-backward EMA smoothing for CapCut-style eased camera tracking
    fwd_x = _ema(raw_cx, ema_alpha)
    bwd_x = _ema(fwd_x[::-1], ema_alpha)[::-1]
    fwd_y = _ema(raw_cy, ema_alpha)
    bwd_y = _ema(fwd_y[::-1], ema_alpha)[::-1]

    keyframes: list[tuple[float, int, int]] = []
    stride = max(1, int(round(sample_fps / 2.0)))
    for i in range(0, len(raw_t), stride):
        x, y = _clamp_crop(bwd_x[i], bwd_y[i], src_w, src_h, crop_w, crop_h)
        keyframes.append((round(raw_t[i], 3), x, y))

    if keyframes and keyframes[-1][0] < duration:
        x, y = _clamp_crop(bwd_x[-1], bwd_y[-1], src_w, src_h, crop_w, crop_h)
        keyframes.append((round(duration, 3), x, y))

    return CropPlan(
        src_width=src_w,
        src_height=src_h,
        crop_width=crop_w,
        crop_height=crop_h,
        keyframes=keyframes,
    )


def _ema(values: list[float], alpha: float) -> list[float]:
    if not values:
        return []
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1.0 - alpha) * out[-1])
    return out


def build_ffmpeg_crop_expr(keyframes: list[tuple[float, int, int]], axis: int) -> str:
    """Build piecewise-linear FFmpeg expression (axis 1=x, 2=y) over variable 't'."""
    if not keyframes:
        return "0"
    if len(keyframes) == 1:
        return str(keyframes[0][axis])

    # Build nested if(lt(t, t1), lerp, ...) expression
    expr = str(keyframes[-1][axis])
    for i in range(len(keyframes) - 2, -1, -1):
        t0, v0 = keyframes[i][0], keyframes[i][axis]
        t1, v1 = keyframes[i + 1][0], keyframes[i + 1][axis]
        dt = max(0.001, t1 - t0)
        if v0 == v1:
            seg = f"{v0}"
        else:
            seg = f"({v0}+({v1 - v0})*((t-{t0:.3f})/{dt:.3f}))"
        if i == len(keyframes) - 2:
            expr = f"if(lt(t,{t1:.3f}),{seg},{v1})"
        else:
            expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return expr
