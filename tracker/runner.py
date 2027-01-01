"""Main automated runner for iShowSpeed Official Multi-Platform Tracker."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .auto_editor import process_auto_edits
from .classifier import classify_category, generate_keywords
from .scanner import (
    account_to_dict,
    item_to_dict,
    resolve_youtube_account,
    scan_social_account,
    scan_youtube_channel,
)


def _load_json(path: Path, default: dict) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def _build_daily_matrix(accounts_payload: list[dict], handles_order: list[str]) -> list[list[str]]:
    counts_by_date: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for acc in accounts_payload:
        key = acc["handle"]
        for item in acc.get("items", []):
            d = item.get("upload_date", "")
            if d:
                counts_by_date[d][key] += 1

    header = ["Upload Date", *handles_order, "Total Uploads"]
    rows = [header]
    for dt_str in sorted(counts_by_date.keys(), reverse=True)[:45]:
        counts = [counts_by_date[dt_str].get(h, 0) for h in handles_order]
        rows.append([dt_str, *[str(c) for c in counts], str(sum(counts))])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="iShowSpeed Official Multi-Platform Tracker")
    parser.add_argument("--config", default="speed_accounts.json")
    parser.add_argument("--state", default="data/speed_state.json")
    parser.add_argument("--dashboard-out", default="docs/data/speed_dashboard.json")
    parser.add_argument("--extra-accounts", default="", help="Optional comma-separated extra YouTube @handles/URLs")
    parser.add_argument("--skip-socials", action="store_true", help="Skip checking Instagram/TikTok/X/Twitch")
    parser.add_argument("--dry-run-auto-edit", action="store_true", help="Simulate auto-edit dispatches without calling GitHub API")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    state_path = Path(args.state)
    dash_path = Path(args.dashboard_out)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    dash_path.parent.mkdir(parents=True, exist_ok=True)

    cfg = _load_json(cfg_path, {})
    tz_name = str(cfg.get("timezone", "Asia/Kolkata"))
    scan_interval = float(cfg.get("scan_interval_hours", 0.5))
    max_items = int(cfg.get("max_items_per_channel", 25))
    auto_cfg = dict(cfg.get("auto_edit") or {})

    state = _load_json(state_path, {"accounts": {}})
    now_ist = datetime.now(ZoneInfo(tz_name))
    now_usa = datetime.now(ZoneInfo("America/New_York"))
    now_utc = datetime.now(ZoneInfo("UTC"))
    today_ist = now_ist.strftime("%Y-%m-%d")
    today_usa = now_usa.strftime("%Y-%m-%d")
    scanned_at_ist = now_ist.strftime("%Y-%m-%d %I:%M %p IST")
    scanned_at_usa = now_usa.strftime(f"%Y-%m-%d %I:%M %p {now_usa.tzname() or 'ET'}")

    yt_entries: list[dict] = list(cfg.get("youtube_channels", []))
    if args.extra_accounts.strip():
        existing_refs = {str(e.get("ref", "")).lower() for e in yt_entries}
        for part in args.extra_accounts.split(","):
            clean = part.strip()
            if clean and clean.lower() not in existing_refs:
                yt_entries.append({
                    "ref": clean,
                    "label": clean.lstrip("@"),
                    "role": "Custom Tracked",
                    "verified": False,
                    "tabs": ["videos", "shorts", "streams"],
                })
                existing_refs.add(clean.lower())

    accounts_payload: list[dict] = []
    yt_handles_order: list[str] = []

    # 1. Scan YouTube channels
    for entry in yt_entries:
        ref = str(entry.get("ref", ""))
        print(f"[YT] Scanning {ref} ...")
        try:
            acc = resolve_youtube_account(entry)
            acc_state = state["accounts"].setdefault(acc.account_id, {"items": {}})
            known_items = acc_state.get("items", {})
            fresh_items = scan_youtube_channel(
                acc,
                tabs=list(entry.get("tabs", ["videos", "shorts", "streams"])),
                tz_name=tz_name,
                known_videos=known_items,
                max_items=max_items,
                classifier_fn=classify_category,
                keyword_fn=generate_keywords,
            )

            new_count = 0
            for it in fresh_items:
                if it.item_id not in known_items:
                    new_count += 1
                known_items[it.item_id] = item_to_dict(it)

            # Refresh categories & keywords across stored history
            for item_obj in known_items.values():
                title = item_obj.get("title", "")
                ctype = item_obj.get("content_type", "video")
                if title:
                    cat = classify_category(title, ctype)
                    item_obj["category"] = cat
                    item_obj["keywords"] = generate_keywords(title, cat)

            # Keep latest 80 items per channel so dashboard stays fast
            all_items = sorted(
                known_items.values(),
                key=lambda x: x.get("published_utc", ""),
                reverse=True,
            )[:80]
            acc_state["items"] = {x["item_id"]: x for x in all_items}
            acc_state["meta"] = account_to_dict(acc)
            acc_state["last_scanned"] = scanned_at_ist

            today_cnt = sum(1 for x in all_items if x.get("upload_date") == today_ist)
            shorts_cnt = sum(1 for x in all_items if x.get("content_type") == "short")
            streams_cnt = sum(1 for x in all_items if x.get("content_type") == "stream")

            yt_handles_order.append(acc.handle)
            payload_acc = account_to_dict(acc)
            payload_acc.update({
                "new_this_run": new_count,
                "today_uploads_count": today_cnt,
                "shorts_count": shorts_cnt,
                "streams_count": streams_cnt,
                "total_tracked": len(all_items),
                "items": all_items,
            })
            accounts_payload.append(payload_acc)
            print(
                f"  OK {acc.handle} ({acc.followers_text}) | "
                f"live={acc.is_live} | total={len(all_items)} | new={new_count} | today={today_cnt}"
            )
        except Exception as exc:
            print(f"  WARN {ref} failed: {exc}")
            # Preserve cached history if available
            fallback_id = str(entry.get("channel_id") or ref)
            cached = state["accounts"].get(fallback_id)
            if cached and cached.get("meta"):
                meta = dict(cached["meta"])
                meta["sync_status"] = "error"
                meta["status_note"] = f"Scan error: {str(exc)[:80]}"
                all_items = sorted(
                    cached.get("items", {}).values(),
                    key=lambda x: x.get("published_utc", ""),
                    reverse=True,
                )
                meta.update({
                    "new_this_run": 0,
                    "today_uploads_count": sum(1 for x in all_items if x.get("upload_date") == today_ist),
                    "shorts_count": sum(1 for x in all_items if x.get("content_type") == "short"),
                    "streams_count": sum(1 for x in all_items if x.get("content_type") == "stream"),
                    "total_tracked": len(all_items),
                    "items": all_items,
                })
                yt_handles_order.append(meta["handle"])
                accounts_payload.append(meta)

    # 2. Check official social accounts (Instagram, TikTok, X, Twitch)
    if not args.skip_socials:
        for entry in cfg.get("social_accounts", []):
            print(f"[{entry.get('platform', 'social').upper()}] Checking {entry.get('handle')} ...")
            acc, fresh_social = scan_social_account(
                entry,
                tz_name=tz_name,
                classifier_fn=classify_category,
                keyword_fn=generate_keywords,
            )
            acc_state = state["accounts"].setdefault(acc.account_id, {"items": {}})
            known_items = acc_state.get("items", {})
            new_count = 0
            for it in fresh_social:
                if it.item_id not in known_items:
                    new_count += 1
                known_items[it.item_id] = item_to_dict(it)
            all_items = sorted(
                known_items.values(),
                key=lambda x: x.get("published_utc", ""),
                reverse=True,
            )[:40]
            acc_state["items"] = {x["item_id"]: x for x in all_items}
            acc_state["meta"] = account_to_dict(acc)
            acc_state["last_scanned"] = scanned_at_ist

            payload_acc = account_to_dict(acc)
            payload_acc.update({
                "new_this_run": new_count,
                "today_uploads_count": sum(1 for x in all_items if x.get("upload_date") == today_ist),
                "shorts_count": 0,
                "streams_count": 0,
                "total_tracked": len(all_items),
                "items": all_items,
            })
            accounts_payload.append(payload_acc)
            print(f"  -> {acc.sync_status}: {acc.status_note} (items={len(all_items)})")

    # 3. Auto-edit newly detected long-form YouTube videos via BloodMotion
    ch_auto_map: dict[str, bool] = {}
    for entry in yt_entries:
        flag = bool(entry.get("auto_edit", True))
        if entry.get("channel_id"):
            ch_auto_map[str(entry["channel_id"])] = flag
        if entry.get("ref"):
            ch_auto_map[str(entry["ref"]).lower()] = flag

    auto_edit_summary = process_auto_edits(
        accounts_payload=accounts_payload,
        channel_auto_edit_map=ch_auto_map,
        state=state,
        auto_cfg=auto_cfg,
        now_ist_str=scanned_at_ist,
        dry_run=args.dry_run_auto_edit,
    )
    print(
        f"[AUTO-EDIT] mode={auto_edit_summary.get('mode')} | engine={auto_edit_summary.get('engine')} | "
        f"dispatched={len(auto_edit_summary.get('dispatched', []))} | queued={auto_edit_summary.get('queued_count', 0)}"
    )
    for rec in auto_edit_summary.get("dispatched", []):
        print(f"  -> DISPATCHED {rec.get('channel')} | {rec.get('title')} ({rec.get('clips') or 'auto'} clips)")
    for err in auto_edit_summary.get("errors", []):
        print(f"  WARN auto-edit dispatch failed: {err}")

    daily_matrix_rows = _build_daily_matrix(
        [a for a in accounts_payload if a.get("items")],
        yt_handles_order,
    )
    live_accounts = [
        {"handle": a["handle"], "platform": a["platform"], "url": a["live_url"] or a["profile_url"], "title": a["live_title"]}
        for a in accounts_payload
        if a.get("is_live")
    ]

    dashboard_payload = {
        "timezone": tz_name,
        "scan_interval_hours": scan_interval,
        "today_date": today_ist,
        "usa_today_date": today_usa,
        "scanned_at_ist": scanned_at_ist,
        "scanned_at_usa": scanned_at_usa,
        "scanned_at_utc": now_utc.isoformat(),
        "auto_edit_config": {
            "enabled": bool(auto_cfg.get("enabled", True)),
            "engine": str(auto_cfg.get("engine") or "bloodmotion"),
            "max_per_run": int(auto_cfg.get("max_per_run", 1)),
            "rules": auto_cfg.get("rules") or {"lte_120_sec": 1, "lte_900_sec": 2, "gt_900_sec": 5},
        },
        "auto_edit_run": auto_edit_summary,
        "live_now": live_accounts,
        "daily_matrix_rows": daily_matrix_rows,
        "accounts": accounts_payload,
    }

    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    dash_path.write_text(json.dumps(dashboard_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved state -> {state_path} and dashboard -> {dash_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
