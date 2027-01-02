"""Automated long-form video detector & BloodMotion workflow dispatcher for iShowSpeed Tracker."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


def clips_for_duration(duration_sec: int | float | None) -> int | None:
    """Return clip count for a long-form YouTube video duration.

    Rules:
      - <= 2 min (<= 120s)     -> 1 clip
      - > 2 min to <= 15 min   -> 2 clips
      - > 15 min (incl. VODs)  -> 5 clips
    """
    if duration_sec is None:
        return None
    try:
        dur = float(duration_sec)
    except (TypeError, ValueError):
        return None
    if dur <= 0:
        return None
    if dur <= 120:
        return 1
    if dur <= 900:
        return 2
    return 5


def is_long_form_eligible(item: dict, *, channel_auto_edit: bool = True) -> bool:
    """True only for completed (non-live) long-form YouTube videos/VODs."""
    if not channel_auto_edit:
        return False
    if str(item.get("platform") or "").lower() != "youtube":
        return False
    url = str(item.get("url") or "").lower()
    if "/shorts/" in url or not url.startswith("http"):
        return False
    ctype = str(item.get("content_type") or "").lower()
    if ctype not in ("video", "stream"):
        return False
    if item.get("is_live"):
        return False
    return True


def _dispatch_generate_shorts(
    *,
    repo: str,
    token: str,
    ref: str,
    video_url: str,
    engine: str = "bloodmotion",
    style_preset: str = "style_speedshor7s",
    auto_upload_drive: bool = True,
) -> tuple[bool, str]:
    """Trigger generate-shorts.yml via GitHub REST API with top_n=auto."""
    api_url = f"https://api.github.com/repos/{repo}/actions/workflows/generate-shorts.yml/dispatches"
    body = {
        "ref": ref,
        "inputs": {
            "youtube_url": video_url,
            "top_n": "auto",
            "min_sec": "24",
            "max_sec": "55",
            "whisper_model": "base.en",
            "style_preset": style_preset,
            "render_engine": engine,
            "auto_upload_drive": "true" if auto_upload_drive else "false",
        },
    }
    req = urllib.request.Request(
        api_url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "speed-shorts-auto-editor",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            if resp.status in (200, 201, 204):
                return True, f"dispatched (HTTP {resp.status})"
            return False, f"unexpected HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:200]
        return False, f"HTTP {exc.code}: {detail}"
    except Exception as exc:
        return False, str(exc)[:200]


def process_auto_edits(
    *,
    accounts_payload: list[dict],
    channel_auto_edit_map: dict[str, bool],
    state: dict,
    auto_cfg: dict,
    now_ist_str: str,
    dry_run: bool = False,
    dispatch_fn: Callable[..., tuple[bool, str]] | None = None,
) -> dict:
    """Detect brand-new long-form YouTube uploads and dispatch BloodMotion edits.

    First-run safety: if state['auto_edit_initialized'] is False/missing, all
    currently known eligible items are recorded as 'baseline' so the old
    backlog is NOT spam-dispatched on deploy.
    """
    enabled = bool(auto_cfg.get("enabled", True))
    engine = str(auto_cfg.get("engine") or "bloodmotion")
    style_preset = str(auto_cfg.get("style_preset") or "style_speedshor7s")
    auto_upload_drive = bool(auto_cfg.get("auto_upload_drive", True))
    max_per_run = max(1, int(auto_cfg.get("max_per_run", 1)))
    max_attempts = max(1, int(auto_cfg.get("max_attempts", 4)))
    retry_cooldown_min = max(15, int(auto_cfg.get("retry_cooldown_minutes", 45)))

    # Load confirmed Done marks so failed dispatches auto-retry across fresh GitHub runner IPs
    done_marks: dict = {}
    marks_file = Path("docs/data/speed_marks.json")
    if marks_file.exists():
        try:
            done_marks = (json.loads(marks_file.read_text(encoding="utf-8"))).get("marks") or {}
        except Exception:
            done_marks = {}
    now_utc_ts = datetime.now(timezone.utc).timestamp()

    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    ref = os.environ.get("GITHUB_REF_NAME", "main").strip() or "main"
    dispatcher = dispatch_fn or _dispatch_generate_shorts

    edited_map: dict[str, dict] = state.setdefault("auto_edited_items", {})
    initialized = bool(state.get("auto_edit_initialized", False))

    # Collect all items across YouTube accounts
    eligible_pending: list[tuple[dict, dict]] = []
    for acc in accounts_payload:
        if acc.get("platform") != "youtube":
            continue
        acc_id = str(acc.get("account_id") or "")
        acc_handle = str(acc.get("handle") or "").lower()
        ch_enabled = channel_auto_edit_map.get(
            acc_id,
            channel_auto_edit_map.get(acc_handle, True),
        )
        for it in acc.get("items", []):
            vid = str(it.get("item_id") or "")
            if not vid:
                continue
            planned = clips_for_duration(it.get("duration_sec"))
            if str(it.get("content_type") or "").lower() == "short" or "/shorts/" in str(it.get("url") or "").lower():
                it["auto_edit_status"] = "skipped_short"
                it["auto_edit_clips"] = None
                continue
            if it.get("is_live"):
                it["auto_edit_status"] = "live_waiting"
                it["auto_edit_clips"] = planned
                continue
            if not ch_enabled:
                it["auto_edit_status"] = "channel_off"
                it["auto_edit_clips"] = planned
                continue

            if vid in edited_map:
                rec = edited_map[vid]
                rec_status = str(rec.get("status") or "dispatched")
                attempts = int(rec.get("attempts") or 1)
                last_ts = float(rec.get("last_dispatch_ts") or 0.0)
                is_done = bool(done_marks.get(vid))
                can_retry = (
                    rec_status == "dispatched"
                    and not is_done
                    and attempts < max_attempts
                    and last_ts > 0
                    and (now_utc_ts - last_ts) >= (retry_cooldown_min * 60)
                )
                if can_retry and is_long_form_eligible(it, channel_auto_edit=ch_enabled):
                    eligible_pending.append((acc, it))
                    continue
                it["auto_edit_status"] = "done" if is_done else rec_status
                it["auto_edit_clips"] = rec.get("clips") if rec.get("clips") is not None else planned
                it["auto_edit_at"] = rec.get("at", "")
                continue

            if is_long_form_eligible(it, channel_auto_edit=ch_enabled):
                eligible_pending.append((acc, it))

    # First-run baseline seeding: mark existing history without dispatching
    if not initialized:
        for acc, it in eligible_pending:
            vid = str(it["item_id"])
            rec = {
                "status": "baseline",
                "at": now_ist_str,
                "channel": acc.get("handle", ""),
                "title": it.get("title", "")[:120],
                "url": it.get("url", ""),
                "clips": clips_for_duration(it.get("duration_sec")),
                "engine": engine,
            }
            edited_map[vid] = rec
            it["auto_edit_status"] = "baseline"
            it["auto_edit_clips"] = rec["clips"]
            it["auto_edit_at"] = now_ist_str
        state["auto_edit_initialized"] = True
        return {
            "enabled": enabled,
            "engine": engine,
            "mode": "baseline_seeded",
            "baseline_count": len(eligible_pending),
            "dispatched": [],
            "queued_count": 0,
            "errors": [],
        }

    # Sort newest first
    eligible_pending.sort(key=lambda pair: pair[1].get("published_utc", ""), reverse=True)
    dispatched: list[dict] = []
    errors: list[str] = []

    if not enabled:
        for _, it in eligible_pending:
            it["auto_edit_status"] = "disabled"
            it["auto_edit_clips"] = clips_for_duration(it.get("duration_sec"))
        return {
            "enabled": False,
            "engine": engine,
            "mode": "disabled",
            "dispatched": [],
            "queued_count": len(eligible_pending),
            "errors": [],
        }

    can_dispatch = bool(dry_run or (repo and token and dispatch_fn is None) or (dispatch_fn is not None))
    to_dispatch = eligible_pending[:max_per_run] if can_dispatch else []
    queued = eligible_pending[len(to_dispatch):]

    for acc, it in to_dispatch:
        vid = str(it["item_id"])
        url = str(it["url"])
        planned = clips_for_duration(it.get("duration_sec"))
        if dry_run:
            ok, msg = True, "dry-run (no API call)"
        else:
            ok, msg = dispatcher(
                repo=repo,
                token=token,
                ref=ref,
                video_url=url,
                engine=engine,
                style_preset=style_preset,
                auto_upload_drive=auto_upload_drive,
            )
        if ok:
            prev_attempts = int((edited_map.get(vid) or {}).get("attempts") or 0)
            rec = {
                "status": "dispatched",
                "attempts": prev_attempts + 1,
                "last_dispatch_ts": round(now_utc_ts, 1),
                "at": now_ist_str,
                "channel": acc.get("handle", ""),
                "title": it.get("title", "")[:120],
                "url": url,
                "clips": planned,
                "engine": engine,
                "note": f"{msg} (attempt {prev_attempts + 1}/{max_attempts})",
            }
            edited_map[vid] = rec
            it["auto_edit_status"] = "dispatched"
            it["auto_edit_clips"] = planned
            it["auto_edit_at"] = now_ist_str
            dispatched.append(rec)
        else:
            err = f"{acc.get('handle', '')} {vid}: {msg}"
            errors.append(err)
            it["auto_edit_status"] = "queued"
            it["auto_edit_clips"] = planned

    for _, it in queued:
        it["auto_edit_status"] = "queued"
        it["auto_edit_clips"] = clips_for_duration(it.get("duration_sec"))

    # Keep history bounded to latest 300 entries
    if len(edited_map) > 300:
        keys = list(edited_map.keys())[-300:]
        state["auto_edited_items"] = {k: edited_map[k] for k in keys}

    return {
        "enabled": True,
        "engine": engine,
        "mode": "dry_run" if dry_run else ("active" if can_dispatch else "no_token_queued"),
        "dispatched": dispatched,
        "queued_count": len(queued),
        "errors": errors,
    }
