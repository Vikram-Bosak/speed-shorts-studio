"""Send complete, standardized Discord Embed reports for IShowSpeed Clipping.

Two core reports:
  1. Editor Report   (--mode editor)   — exact edited video, upload time, edit time, length, clips, engine, Drive & Action URL
  2. Uploader Report (--mode uploader) — scheduled title, description, scheduled-at time, publish-live time, YouTube & Action URL
Plus lightweight Tracker alerts (--mode tracker) and test/sample preview (--mode test / --mode sample).

Reads DISCORD_WEBHOOK_URL strictly from environment (never hardcoded, never logged).
Zero third-party dependencies (stdlib only) and never fails a parent workflow.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

COLOR_GREEN = 0x22C55E
COLOR_RED = 0xEF4444
COLOR_AMBER = 0xF59E0B
COLOR_BLUE = 0x38BDF8
COLOR_PURPLE = 0xA855F7

DASHBOARD_BASE = "https://vikram-bosak.github.io/speed-shorts-studio"


def _now_ist() -> str:
    return datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %I:%M:%S %p IST")


def _fmt_duration(sec: float | int | None) -> str:
    if sec is None or sec <= 0:
        return "N/A"
    total = int(round(float(sec)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def _lookup_tracker_item(video_id: str, dashboard_path: Path = Path("docs/data/speed_dashboard.json")) -> dict:
    if not video_id or not dashboard_path.exists():
        return {}
    try:
        dash = json.loads(dashboard_path.read_text(encoding="utf-8"))
        for acc in dash.get("accounts") or []:
            for it in acc.get("items") or []:
                if str(it.get("item_id") or "") == video_id:
                    out = dict(it)
                    out.setdefault("account_handle", acc.get("handle", ""))
                    return out
    except Exception:
        pass
    return {}


def _extract_video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def _post_webhook(payload: dict) -> bool:
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        print("[discord] DISCORD_WEBHOOK_URL not configured — skipping notification.")
        return False
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "IShowSpeed-Clipping-Bot/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ok = resp.status in (200, 201, 204)
            print(f"[discord] Notification sent (HTTP {resp.status})")
            return ok
    except urllib.error.HTTPError as exc:
        print(f"[discord] WARN webhook HTTP {exc.code} (non-fatal)")
        return False
    except Exception as exc:
        print(f"[discord] WARN webhook error: {type(exc).__name__} (non-fatal)")
        return False


def _truncate(text: str, limit: int = 900) -> str:
    s = (text or "").strip()
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _build_editor_success_payload(
    *,
    res: dict,
    run_id: str,
    repo: str,
    server: str,
    input_url: str,
    engine: str,
    auto_drive: bool,
    tracker_item: dict | None = None,
) -> dict:
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if run_id else f"{DASHBOARD_BASE}/"
    rel_url = f"https://github.com/{repo}/releases/tag/run-{run_id}" if run_id else run_url
    vid = str(res.get("video_id") or _extract_video_id(input_url) or "")
    t_item = tracker_item if tracker_item is not None else _lookup_tracker_item(vid)

    source_url = res.get("source_url") or input_url or t_item.get("url") or rel_url
    channel_name = res.get("source_channel") or t_item.get("account_handle") or "IShowSpeed"
    src_dur_sec = res.get("source_duration_sec") or t_item.get("duration_sec") or 0
    dur_label = _fmt_duration(src_dur_sec)

    uploaded_str = ""
    if t_item.get("upload_time") and t_item.get("upload_date"):
        uploaded_str = f"{t_item['upload_date']} · {t_item['upload_time']}"
    elif res.get("source_upload_date"):
        uploaded_str = str(res["source_upload_date"])
    else:
        uploaded_str = "N/A"

    edited_at = res.get("edited_at_ist") or _now_ist()
    clips = res.get("clips") or []
    drive_links = res.get("drive_links") or {}
    rule_label = (
        "≤2m → 1 clip" if src_dur_sec and float(src_dur_sec) <= 120
        else ("2–15m → 2 clips" if src_dur_sec and float(src_dur_sec) <= 900
              else (">15m → 5 clips" if src_dur_sec else "Auto/Manual"))
    )

    clip_lines = []
    for i, c in enumerate(clips[:6], 1):
        fn = c.get("filename", f"clip_{i}.mp4")
        cdur = c.get("duration_sec", "")
        cstyle = c.get("style", res.get("style", ""))
        durl = c.get("drive_url") or drive_links.get(fn) or ""
        dpart = f" · [Drive ↗]({durl})" if durl else ""
        clip_lines.append(f"**{i}.** `{_truncate(fn, 48)}` ({cdur}s · `{cstyle}`){dpart}")

    drive_status = (
        f"✅ Uploaded ({len(drive_links)}/{len(clips)})" if drive_links
        else ("⏭ Skipped (test)" if not auto_drive else "⚠️ Check Logs")
    )

    fields = [
        {"name": "📺 Channel", "value": f"`{channel_name}`", "inline": True},
        {"name": "⏱ Video Length", "value": f"**{dur_label}**", "inline": True},
        {"name": "✂️ Clips Created", "value": f"**{len(clips)} clip(s)** (`{rule_label}`)", "inline": True},
        {"name": "📅 Video Uploaded", "value": f"`{uploaded_str}`", "inline": True},
        {"name": "🕒 Edited At (IST)", "value": f"`{edited_at}`", "inline": True},
        {"name": "⚡ Render Engine", "value": f"`{res.get('engine') or engine}`", "inline": True},
        {"name": "☁️ Google Drive", "value": drive_status, "inline": True},
        {"name": "🟡 Tracker Status", "value": "`✓ DONE (Auto-Marked)`", "inline": True},
        {"name": "🆔 Video ID", "value": f"`{vid or 'N/A'}`", "inline": True},
    ]
    if clip_lines:
        fields.append({
            "name": "🎞 Generated Clips",
            "value": _truncate("\n".join(clip_lines), 1000),
            "inline": False,
        })
    fields.append({
        "name": "🔗 Direct Links",
        "value": (
            f"[Source Video ↗]({source_url}) · "
            f"[GitHub Action Run ↗]({run_url}) · "
            f"[Preview Release ↗]({rel_url}) · "
            f"[Tracker ↗]({DASHBOARD_BASE}/tracker.html)"
        ),
        "inline": False,
    })

    return {
        "username": "🎬 Speed Editor Report",
        "embeds": [{
            "title": "🎬 VIDEO EDIT REPORT — COMPLETE",
            "color": COLOR_GREEN,
            "description": f"**{_truncate(res.get('title') or source_url, 240)}**",
            "url": source_url,
            "fields": fields,
            "footer": {"text": f"IShowSpeed Clipping · Report #1 (Editor) · Run #{run_id or 'N/A'}"},
        }],
    }


def _build_uploader_scheduled_payload(
    *,
    hist_item: dict,
    status_obj: dict,
) -> dict:
    summary = status_obj.get("summary") or {}
    ch = (status_obj.get("channels") or {}).get("speed_shorts") or {}
    run_url = str(status_obj.get("run_url") or f"{DASHBOARD_BASE}/uploader.html")

    title = hist_item.get("title") or ch.get("last_video_title") or "Short Video"
    desc = hist_item.get("description") or "(no description)"
    yt_url = hist_item.get("youtube_url") or ch.get("last_youtube_url") or run_url
    drive_file = hist_item.get("drive_file_name") or "-"
    size_mb = hist_item.get("size_mb")
    size_txt = f"{size_mb} MB" if size_mb else "-"
    scheduled_at_ist = hist_item.get("time_ist") or status_obj.get("updated_at_ist") or _now_ist()
    publish_ist = hist_item.get("scheduled_for_ist") or ch.get("last_uploaded_at_ist") or "-"
    publish_utc = hist_item.get("publish_at_utc") or "-"
    moved = "✅ Moved to Uploaded" if hist_item.get("moved_to_uploaded") else "⚠️ Check Drive"
    daily_lim = ch.get("daily_limit", 2)
    uploaded_today = summary.get("uploaded_today", ch.get("uploaded_today", 0))
    pending = summary.get("total_pending", ch.get("pending_count", 0))

    fields = [
        {"name": "📺 YouTube Channel", "value": f"`{hist_item.get('channel_name') or ch.get('name') or 'IShowSpeed Shorts'}`", "inline": True},
        {"name": "📊 Night Quota", "value": f"**{uploaded_today}/{daily_lim}** scheduled", "inline": True},
        {"name": "☁️ Drive Pending", "value": f"`{pending}` video(s)", "inline": True},
        {"name": "📝 Video Title", "value": _truncate(title, 250), "inline": False},
        {"name": "🏷 Description / Hashtags", "value": f"```\n{_truncate(desc, 400)}\n```", "inline": False},
        {"name": "🕒 Scheduled At (IST)", "value": f"`{scheduled_at_ist}`", "inline": True},
        {"name": "⏰ Live Time (IST)", "value": f"**`{publish_ist}`**", "inline": True},
        {"name": "🌐 Live Time (UTC)", "value": f"`{publish_utc}`", "inline": True},
        {"name": "📁 Drive File", "value": f"`{_truncate(drive_file, 65)}` ({size_txt})", "inline": True},
        {"name": "📦 Drive Cleanup", "value": moved, "inline": True},
        {"name": "⚡ Trigger", "value": f"`{hist_item.get('trigger') or status_obj.get('trigger') or 'schedule'}`", "inline": True},
        {
            "name": "🔗 Direct Links",
            "value": (
                f"[YouTube Video ↗]({yt_url}) · "
                f"[GitHub Action Run ↗]({run_url}) · "
                f"[Uploader Dashboard ↗]({DASHBOARD_BASE}/uploader.html)"
            ),
            "inline": False,
        },
    ]

    return {
        "username": "📤 Speed Uploader Report",
        "embeds": [{
            "title": "📤 UPLOAD / SCHEDULE REPORT — LIVE QUEUED",
            "color": COLOR_BLUE,
            "description": f"**{_truncate(title, 240)}**",
            "url": yt_url,
            "fields": fields,
            "footer": {"text": f"IShowSpeed Clipping · Report #2 (Uploader) · {status_obj.get('updated_at_ist', '')}"},
        }],
    }


def notify_tracker(dashboard_path: Path) -> bool:
    if not dashboard_path.exists():
        print(f"[discord] {dashboard_path} missing — skipping.")
        return False
    dash = json.loads(dashboard_path.read_text(encoding="utf-8"))
    ae = dash.get("auto_edit_run") or {}
    dispatched = ae.get("dispatched") or []
    errors = ae.get("errors") or []
    live_now = dash.get("live_now") or []

    # Quiet on empty 30-min scans (only notify on auto-edit trigger, LIVE, or error)
    if not dispatched and not errors and not live_now:
        print("[discord] Tracker: no auto-edit / live / error events — skipping quiet scan.")
        return False

    embeds: list[dict] = []
    for rec in dispatched:
        clips_txt = f"{rec.get('clips')} clip(s)" if rec.get("clips") else "Auto (≤2m:1 · 2–15m:2 · >15m:5)"
        embeds.append({
            "title": "🤖 Auto-Edit Started (BloodMotion)",
            "color": COLOR_PURPLE,
            "description": f"**{rec.get('channel', '')}** — {_truncate(rec.get('title', ''), 200)}",
            "url": rec.get("url") or f"{DASHBOARD_BASE}/tracker.html",
            "fields": [
                {"name": "Clips Rule", "value": clips_txt, "inline": True},
                {"name": "Engine", "value": f"`{rec.get('engine') or 'bloodmotion'}`", "inline": True},
                {"name": "Tracker", "value": f"[Open ↗]({DASHBOARD_BASE}/tracker.html)", "inline": True},
            ],
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if live_now:
        lines = [
            f"• **{l.get('handle')}** ({l.get('platform')}) — [{_truncate(l.get('title') or 'Watch Live', 80)}]({l.get('url')})"
            for l in live_now[:5]
        ]
        embeds.append({
            "title": "🔴 LIVE NOW",
            "color": COLOR_RED,
            "description": "\n".join(lines),
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if errors:
        embeds.append({
            "title": "⚠️ Auto-Edit Dispatch Error",
            "color": COLOR_AMBER,
            "description": "```\n" + _truncate("\n".join(errors), 900) + "\n```",
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if not embeds:
        return False
    return _post_webhook({"username": "📡 Speed Tracker", "embeds": embeds[:10]})


def notify_editor() -> bool:
    status = os.environ.get("JOB_STATUS", "failure").lower()
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "Vikram-Bosak/speed-shorts-studio")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if run_id else DASHBOARD_BASE
    input_url = os.environ.get("INPUT_URL", "").strip()
    engine = os.environ.get("INPUT_ENGINE", "bloodmotion").strip() or "bloodmotion"
    auto_drive = os.environ.get("INPUT_AUTO_DRIVE", "true").lower() == "true"

    res_path = Path("output/result.json")
    logs_path = Path("output/live_logs.txt")

    if status == "success" and res_path.exists():
        res = json.loads(res_path.read_text(encoding="utf-8"))
        payload = _build_editor_success_payload(
            res=res,
            run_id=run_id,
            repo=repo,
            server=server,
            input_url=input_url,
            engine=engine,
            auto_drive=auto_drive,
        )
        return _post_webhook(payload)

    err_snip = ""
    if logs_path.exists():
        txt = logs_path.read_text(encoding="utf-8", errors="ignore")
        txt = re.sub(r"(gh[pousr]_[A-Za-z0-9_]+|https://discord\.com/api/webhooks/\S+)", "[REDACTED]", txt)
        tail = [ln.strip() for ln in txt.splitlines() if ln.strip()][-6:]
        err_snip = "\n".join(tail)

    fields = [
        {"name": "Status", "value": f"`{status}`", "inline": True},
        {"name": "Engine", "value": f"`{engine}`", "inline": True},
        {"name": "🕒 Time (IST)", "value": f"`{_now_ist()}`", "inline": True},
    ]
    if err_snip:
        fields.append({"name": "Last Error Lines", "value": "```\n" + _truncate(err_snip, 900) + "\n```", "inline": False})
    fields.append({
        "name": "🔗 Direct Links",
        "value": f"[GitHub Action Run Log ↗]({run_url}) · [Studio ↗]({DASHBOARD_BASE}/)",
        "inline": False,
    })
    return _post_webhook({
        "username": "🎬 Speed Editor Report",
        "embeds": [{
            "title": "❌ VIDEO EDIT REPORT — FAILED",
            "color": COLOR_RED,
            "description": f"**Source:** {input_url or '(Local Bridge / Empty)'}",
            "url": run_url,
            "fields": fields,
            "footer": {"text": f"IShowSpeed Clipping · Report #1 (Editor) · Run #{run_id or 'N/A'}"},
        }],
    })


def notify_uploader(status_path: Path, history_path: Path) -> bool:
    if not status_path.exists():
        print(f"[discord] {status_path} missing — skipping.")
        return False
    st = json.loads(status_path.read_text(encoding="utf-8"))
    summary = st.get("summary") or {}
    state = str(st.get("state") or "")
    ch = (st.get("channels") or {}).get("speed_shorts") or {}
    last_err = str(st.get("last_error") or ch.get("last_error") or "")
    run_url = str(st.get("run_url") or f"{DASHBOARD_BASE}/uploader.html")
    step_msg = str(st.get("current_step") or "")
    alerts = st.get("alerts") or []
    m_cnt = re.search(r"(\d+)\s+video\(s\)\s+scheduled", step_msg.lower())
    scheduled_count = int(m_cnt.group(1)) if m_cnt else 0
    is_new_schedule = scheduled_count > 0

    if last_err or state.upper() == "FAILED":
        return _post_webhook({
            "username": "📤 Speed Uploader Report",
            "embeds": [{
                "title": "❌ UPLOAD / SCHEDULE REPORT — FAILED",
                "color": COLOR_RED,
                "description": _truncate(last_err or step_msg, 500),
                "url": run_url,
                "fields": [
                    {"name": "Night Quota", "value": f"`{summary.get('uploaded_today', 0)}/{ch.get('daily_limit', 2)}`", "inline": True},
                    {"name": "Drive Pending", "value": f"`{summary.get('total_pending', 0)}`", "inline": True},
                    {"name": "Links", "value": f"[GitHub Action Run ↗]({run_url}) · [Uploader ↗]({DASHBOARD_BASE}/uploader.html)", "inline": False},
                ],
                "footer": {"text": f"IShowSpeed Clipping · Report #2 (Uploader) · {st.get('updated_at_ist', '')}"},
            }],
        })

    if is_new_schedule:
        hist_item = {}
        if history_path.exists():
            try:
                hist = json.loads(history_path.read_text(encoding="utf-8"))
                if hist:
                    hist_item = hist[0]
            except Exception:
                hist_item = {}
        # Extra duplicate-safety guard: only send if history[0] was created during this run (within 15 min)
        st_iso = str(st.get("updated_at_iso") or "")
        hi_iso = str(hist_item.get("timestamp_iso") or "")
        if st_iso and hi_iso:
            try:
                diff_sec = abs((datetime.fromisoformat(st_iso) - datetime.fromisoformat(hi_iso)).total_seconds())
                if diff_sec > 900:
                    print(f"[discord] Uploader: skipping stale history[0] ({int(diff_sec)}s old).")
                    return False
            except Exception:
                pass
        return _post_webhook(_build_uploader_scheduled_payload(hist_item=hist_item, status_obj=st))

    if alerts:
        return _post_webhook({
            "username": "📤 Speed Uploader Report",
            "embeds": [{
                "title": "⚠️ UPLOADER ALERT (Empty Folder / Skip)",
                "color": COLOR_AMBER,
                "description": _truncate("\n".join(str(a.get("message") if isinstance(a, dict) else a) for a in alerts[:3]), 600),
                "url": run_url,
                "fields": [
                    {"name": "Drive Pending", "value": f"`{summary.get('total_pending', 0)}`", "inline": True},
                    {"name": "Night Quota", "value": f"`{summary.get('uploaded_today', 0)}/{ch.get('daily_limit', 2)}`", "inline": True},
                    {"name": "Links", "value": f"[GitHub Action Run ↗]({run_url}) · [Uploader ↗]({DASHBOARD_BASE}/uploader.html)", "inline": False},
                ],
                "footer": {"text": f"IShowSpeed Clipping · Report #2 (Uploader) · {st.get('updated_at_ist', '')}"},
            }],
        })

    print(f"[discord] Uploader: quiet run ({step_msg}) — skipping spam.")
    return False


def notify_samples(status_path: Path, history_path: Path) -> bool:
    """Send 1 real sample of Report #1 (Editor) and Report #2 (Uploader) to preview templates."""
    sample_res = {
        "video_id": "QZqOLX2VQy4",
        "title": "irl stream in Dubai 🇦🇪 New Year's stream",
        "source_channel": "@IShowSpeed",
        "source_duration_sec": 1494,
        "source_upload_date": "2027-01-01",
        "source_url": "https://www.youtube.com/watch?v=QZqOLX2VQy4",
        "edited_at_ist": "2027-01-01 02:39:41 PM IST",
        "engine": "bloodmotion",
        "style": "auto_mix_5",
        "clips": [
            {"filename": "IShowSpeed_That_s_Baruch_Khalifa.mp4", "duration_sec": 32.6, "style": "style_skull_aura"},
        ],
        "drive_links": {},
    }
    p1 = _build_editor_success_payload(
        res=sample_res,
        run_id="53116965915",
        repo="Vikram-Bosak/speed-shorts-studio",
        server="https://github.com",
        input_url="https://www.youtube.com/watch?v=QZqOLX2VQy4",
        engine="bloodmotion",
        auto_drive=False,
    )
    p1["embeds"][0]["title"] = "📋 [SAMPLE] " + p1["embeds"][0]["title"]
    ok1 = _post_webhook(p1)

    st = json.loads(status_path.read_text(encoding="utf-8")) if status_path.exists() else {}
    hist = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    p2 = _build_uploader_scheduled_payload(hist_item=(hist[0] if hist else {}), status_obj=st)
    p2["embeds"][0]["title"] = "📋 [SAMPLE] " + p2["embeds"][0]["title"]
    ok2 = _post_webhook(p2)
    return ok1 and ok2


def notify_test() -> bool:
    return _post_webhook({
        "username": "IShowSpeed Clipping Bot",
        "embeds": [{
            "title": "✅ Discord Connected — IShowSpeed Clipping",
            "color": COLOR_GREEN,
            "description": "Report templates active: **#1 Editor Report** + **#2 Uploader Report**!",
        }],
    })


def main() -> int:
    parser = argparse.ArgumentParser(description="Discord webhook notifier for speed-shorts-studio")
    parser.add_argument("--mode", required=True, choices=("tracker", "editor", "uploader", "test", "sample"))
    parser.add_argument("--dashboard", type=Path, default=Path("docs/data/speed_dashboard.json"))
    parser.add_argument("--status", type=Path, default=Path("docs/data/status.json"))
    parser.add_argument("--history", type=Path, default=Path("docs/data/history.json"))
    args = parser.parse_args()

    try:
        if args.mode == "tracker":
            notify_tracker(args.dashboard)
        elif args.mode == "editor":
            notify_editor()
        elif args.mode == "uploader":
            notify_uploader(args.status, args.history)
        elif args.mode == "sample":
            return 0 if notify_samples(args.status, args.history) else 1
        elif args.mode == "test":
            return 0 if notify_test() else 1
    except Exception as exc:
        print(f"[discord] WARN unexpected error: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
