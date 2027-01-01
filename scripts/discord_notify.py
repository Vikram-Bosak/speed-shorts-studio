"""Send clean Discord Embed notifications for IShowSpeed Clipping (Tracker, BloodMotion Editor, Uploader).

Reads DISCORD_WEBHOOK_URL strictly from environment (never hardcoded, never logged).
Zero third-party dependencies (uses Python stdlib only) and never fails a parent workflow.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

COLOR_GREEN = 0x22C55E
COLOR_RED = 0xEF4444
COLOR_AMBER = 0xF59E0B
COLOR_BLUE = 0x38BDF8
COLOR_PURPLE = 0xA855F7

DASHBOARD_BASE = "https://vikram-bosak.github.io/speed-shorts-studio"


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
            "User-Agent": "IShowSpeed-Clipping-Bot/1.0",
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


def _truncate(text: str, limit: int = 380) -> str:
    s = (text or "").strip()
    return s if len(s) <= limit else s[: limit - 3] + "..."


def notify_tracker(dashboard_path: Path) -> bool:
    if not dashboard_path.exists():
        print(f"[discord] {dashboard_path} missing — skipping.")
        return False
    dash = json.loads(dashboard_path.read_text(encoding="utf-8"))
    ae = dash.get("auto_edit_run") or {}
    dispatched = ae.get("dispatched") or []
    errors = ae.get("errors") or []
    live_now = dash.get("live_now") or []
    new_accounts = [
        (a.get("handle"), a.get("new_this_run", 0))
        for a in (dash.get("accounts") or [])
        if a.get("platform") == "youtube" and int(a.get("new_this_run") or 0) > 0
    ]

    # Skip noisy empty 30-min scans
    if not dispatched and not errors and not live_now and not new_accounts:
        print("[discord] Tracker: no new uploads/auto-edits/live events — skipping quiet scan.")
        return False

    embeds: list[dict] = []

    for rec in dispatched:
        clips_txt = f"{rec.get('clips')} clip(s)" if rec.get("clips") else "Auto (≤2m:1 · 2–15m:2 · >15m:5)"
        embeds.append({
            "title": "🤖 Auto-Edit Triggered (BloodMotion)",
            "color": COLOR_PURPLE,
            "description": f"**{rec.get('channel', '')}** — {_truncate(rec.get('title', ''), 200)}",
            "url": rec.get("url") or f"{DASHBOARD_BASE}/tracker.html",
            "fields": [
                {"name": "Clips Rule", "value": clips_txt, "inline": True},
                {"name": "Engine", "value": str(rec.get("engine") or "bloodmotion"), "inline": True},
                {"name": "Dashboard", "value": f"[Open Tracker]({DASHBOARD_BASE}/tracker.html)", "inline": True},
            ],
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if live_now:
        lines = [f"• **{l.get('handle')}** ({l.get('platform')}) — [{_truncate(l.get('title') or 'Watch Live', 80)}]({l.get('url')})" for l in live_now[:5]]
        embeds.append({
            "title": "🔴 LIVE NOW",
            "color": COLOR_RED,
            "description": "\n".join(lines),
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if new_accounts and not dispatched:
        desc = ", ".join(f"**{h}** (+{n})" for h, n in new_accounts)
        embeds.append({
            "title": "📡 New YouTube Upload Detected",
            "color": COLOR_BLUE,
            "description": f"{desc}\nQueued: `{ae.get('queued_count', 0)}` · [Open Tracker]({DASHBOARD_BASE}/tracker.html)",
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if errors:
        embeds.append({
            "title": "⚠️ Tracker Auto-Edit Dispatch Error",
            "color": COLOR_AMBER,
            "description": "```\n" + _truncate("\n".join(errors), 900) + "\n```",
            "footer": {"text": f"Speed Tracker · {dash.get('scanned_at_ist', '')}"},
        })

    if not embeds:
        return False
    return _post_webhook({
        "username": "IShowSpeed Tracker",
        "embeds": embeds[:10],
    })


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
        clips = res.get("clips") or []
        drive_links = res.get("drive_links") or {}
        lines = []
        for c in clips[:6]:
            fn = c.get("filename", "clip.mp4")
            dur = c.get("duration_sec", "")
            durl = c.get("drive_url") or drive_links.get(fn) or ""
            dpart = f" · [Drive ↗]({durl})" if durl else ""
            lines.append(f"• `{_truncate(fn, 55)}` ({dur}s){dpart}")
        rel_url = f"https://github.com/{repo}/releases/tag/run-{run_id}" if run_id else run_url
        fields = [
            {"name": "Engine", "value": f"⚡ `{engine}`", "inline": True},
            {"name": "Clips", "value": f"**{len(clips)}**", "inline": True},
            {"name": "Drive Upload", "value": "✅ Auto-Uploaded" if (auto_drive and drive_links) else ("⏭ Skipped" if not auto_drive else "⚠️ Check Logs"), "inline": True},
        ]
        if lines:
            fields.append({"name": "Generated Clips", "value": _truncate("\n".join(lines), 1000), "inline": False})
        fields.append({
            "name": "Links",
            "value": f"[Preview Release]({rel_url}) · [Studio]({DASHBOARD_BASE}/) · [Tracker (✓ DONE)]({DASHBOARD_BASE}/tracker.html)",
            "inline": False,
        })
        return _post_webhook({
            "username": "IShowSpeed Editor",
            "embeds": [{
                "title": "✅ Video Edit Complete (Marked Done)",
                "color": COLOR_GREEN,
                "description": f"**{_truncate(res.get('title') or input_url, 220)}**",
                "url": input_url or rel_url,
                "fields": fields,
                "footer": {"text": f"BloodMotion Pipeline · Run {run_id}"},
            }],
        })

    # Failure / cancelled
    err_snip = ""
    if logs_path.exists():
        txt = logs_path.read_text(encoding="utf-8", errors="ignore")
        # Redact anything token-like before posting
        txt = re.sub(r"(gh[pousr]_[A-Za-z0-9_]+|https://discord\.com/api/webhooks/\S+)", "[REDACTED]", txt)
        tail = [ln.strip() for ln in txt.splitlines() if ln.strip()][-6:]
        err_snip = "\n".join(tail)
    fields = [
        {"name": "Status", "value": f"`{status}`", "inline": True},
        {"name": "Engine", "value": f"`{engine}`", "inline": True},
        {"name": "Action", "value": f"[Open Error Log ↗]({run_url})", "inline": True},
    ]
    if err_snip:
        fields.append({"name": "Last Log Lines", "value": "```\n" + _truncate(err_snip, 900) + "\n```", "inline": False})
    return _post_webhook({
        "username": "IShowSpeed Editor",
        "embeds": [{
            "title": "❌ Video Edit Failed",
            "color": COLOR_RED,
            "description": f"**Source:** {input_url or '(Local Bridge / Empty)'}",
            "url": run_url,
            "fields": fields,
            "footer": {"text": f"Speed Shorts Editor · Run {run_id}"},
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

    # Skip quiet "already filled 2/2" or "no new scheduled video" unless error/alert
    alerts = st.get("alerts") or []
    is_new_schedule = "1 video(s) scheduled" in step_msg.lower() or "scheduled on youtube" in step_msg.lower()

    if last_err or state.upper() == "FAILED":
        return _post_webhook({
            "username": "IShowSpeed Uploader",
            "embeds": [{
                "title": "❌ YouTube Uploader Error",
                "color": COLOR_RED,
                "description": _truncate(last_err or step_msg, 500),
                "url": run_url,
                "fields": [
                    {"name": "Today Night", "value": f"`{summary.get('uploaded_today', 0)}/{ch.get('daily_limit', 2)}`", "inline": True},
                    {"name": "Drive Pending", "value": f"`{summary.get('total_pending', 0)}`", "inline": True},
                    {"name": "Logs", "value": f"[Uploader]({DASHBOARD_BASE}/uploader.html) · [Run ↗]({run_url})", "inline": True},
                ],
                "footer": {"text": f"Speed Uploader · {st.get('updated_at_ist', '')}"},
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
        title = hist_item.get("title") or ch.get("last_video_title") or "Short Video"
        yt_url = hist_item.get("youtube_url") or ch.get("last_youtube_url") or run_url
        sched_ist = hist_item.get("scheduled_for_ist") or ch.get("last_uploaded_at_ist") or "-"
        return _post_webhook({
            "username": "IShowSpeed Uploader",
            "embeds": [{
                "title": "📤 Video Scheduled on YouTube!",
                "color": COLOR_GREEN,
                "description": f"**{_truncate(title, 200)}**",
                "url": yt_url,
                "fields": [
                    {"name": "Live Time (IST)", "value": f"`{sched_ist}`", "inline": True},
                    {"name": "Night Quota", "value": f"`{summary.get('uploaded_today', 0)}/{ch.get('daily_limit', 2)}`", "inline": True},
                    {"name": "Drive Pending", "value": f"`{summary.get('total_pending', 0)}`", "inline": True},
                    {"name": "Links", "value": f"[YouTube ↗]({yt_url}) · [Uploader Dashboard]({DASHBOARD_BASE}/uploader.html)", "inline": False},
                ],
                "footer": {"text": f"Speed Uploader · {st.get('updated_at_ist', '')}"},
            }],
        })

    if alerts:
        return _post_webhook({
            "username": "IShowSpeed Uploader",
            "embeds": [{
                "title": "⚠️ Uploader Alert (Empty Folder / Skip)",
                "color": COLOR_AMBER,
                "description": _truncate("\n".join(str(a.get("message") if isinstance(a, dict) else a) for a in alerts[:3]), 600),
                "url": f"{DASHBOARD_BASE}/uploader.html",
                "fields": [
                    {"name": "Drive Pending", "value": f"`{summary.get('total_pending', 0)}`", "inline": True},
                    {"name": "Today Night", "value": f"`{summary.get('uploaded_today', 0)}/{ch.get('daily_limit', 2)}`", "inline": True},
                ],
                "footer": {"text": f"Speed Uploader · {st.get('updated_at_ist', '')}"},
            }],
        })

    print(f"[discord] Uploader: quiet run ({step_msg}) — skipping spam.")
    return False


def notify_test() -> bool:
    return _post_webhook({
        "username": "IShowSpeed Clipping Bot",
        "embeds": [{
            "title": "✅ Discord Connected — IShowSpeed Clipping",
            "color": COLOR_GREEN,
            "description": (
                "आपका **IShowSpeed Clipping** Discord channel live जुड़ गया है!\n\n"
                "अब आपको इसी channel में सब real-time reports मिलेंगी:\n"
                "• 📡 **Tracker:** नया long-form वीडियो detect & `LIVE NOW` alerts\n"
                "• 🤖 **Auto-Edit:** BloodMotion trigger (≤2m→1 · 2–15m→2 · >15m→5)\n"
                "• ✅ **Editor:** Edit complete + Drive link + `✓ DONE` mark (या ❌ error)\n"
                "• 📤 **Uploader:** YouTube `publishAt` schedule time + empty folder/error alerts"
            ),
            "fields": [
                {"name": "Tracker", "value": f"[Open ↗]({DASHBOARD_BASE}/tracker.html)", "inline": True},
                {"name": "Studio", "value": f"[Open ↗]({DASHBOARD_BASE}/)", "inline": True},
                {"name": "Uploader", "value": f"[Open ↗]({DASHBOARD_BASE}/uploader.html)", "inline": True},
            ],
            "footer": {"text": "Vikram-Bosak/speed-shorts-studio · Encrypted Secret"},
        }],
    })


def main() -> int:
    parser = argparse.ArgumentParser(description="Discord webhook notifier for speed-shorts-studio")
    parser.add_argument("--mode", required=True, choices=("tracker", "editor", "uploader", "test"))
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
        elif args.mode == "test":
            ok = notify_test()
            return 0 if ok else 1
    except Exception as exc:
        print(f"[discord] WARN unexpected error: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
