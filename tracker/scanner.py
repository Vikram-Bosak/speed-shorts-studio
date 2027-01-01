"""Multi-platform scanner for iShowSpeed official YouTube channels & social accounts."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)


@dataclass
class AccountMeta:
    account_id: str
    platform: str  # youtube | instagram | tiktok | x | twitch
    handle: str
    label: str
    role: str
    verified: bool
    profile_url: str
    followers_text: str = "Unknown"
    followers_count: int = 0
    videos_count_text: str = ""
    is_live: bool = False
    live_url: str = ""
    live_title: str = ""
    sync_status: str = "ok"  # ok | partial | profile_only | error
    status_note: str = ""
    avatar_url: str = ""


@dataclass
class MediaItem:
    item_id: str
    platform: str
    account_id: str
    account_handle: str
    content_type: str  # short | video | stream | reel | tiktok | post
    title: str
    url: str
    thumbnail_url: str
    published_utc: str
    upload_date: str  # IST YYYY-MM-DD
    upload_time: str  # IST hh:mm AM/PM IST
    usa_date: str  # ET YYYY-MM-DD
    usa_time: str  # ET hh:mm AM/PM EST/EDT
    category: str
    keywords: str
    views_text: str = ""
    is_live: bool = False
    duration_sec: int | None = None
    duration_text: str = ""


def parse_duration_seconds(text: str) -> int | None:
    """Parse YouTube lengthText like '1:45', '12:34', or '1:23:45' into seconds."""
    s = (text or "").strip()
    if not s or not re.fullmatch(r"\d+(?::\d{1,2}){1,2}", s):
        return None
    parts = [int(p) for p in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return None


def _fetch_text(url: str, timeout: int = 18, retries: int = 2) -> str:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    assert last_err is not None
    raise last_err


def parse_count_number(text: str) -> int:
    if not text:
        return 0
    m = re.search(r"([\d.,]+)\s*(BILLION|MILLION|THOUSAND|[KMB])?", text.upper())
    if not m:
        return 0
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0
    unit = m.group(2) or ""
    mult = {
        "K": 1_000,
        "THOUSAND": 1_000,
        "M": 1_000_000,
        "MILLION": 1_000_000,
        "B": 1_000_000_000,
        "BILLION": 1_000_000_000,
    }.get(unit, 1)
    return int(num * mult)


def format_dual_timestamps(iso_ts: str, tz_name: str = "Asia/Kolkata") -> tuple[str, str, str, str]:
    dt_utc = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    dt_ist = dt_utc.astimezone(ZoneInfo(tz_name))
    dt_usa = dt_utc.astimezone(ZoneInfo("America/New_York"))
    ist_abbr = "IST" if tz_name == "Asia/Kolkata" else (dt_ist.tzname() or tz_name)
    usa_abbr = dt_usa.tzname() or "ET"
    return (
        dt_ist.strftime("%Y-%m-%d"),
        dt_ist.strftime(f"%I:%M %p {ist_abbr}"),
        dt_usa.strftime("%Y-%m-%d"),
        dt_usa.strftime(f"%I:%M %p {usa_abbr}"),
    )


def _extract_yt_initial_data(html: str) -> dict | None:
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", html, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def _parse_header_stats(data: dict) -> tuple[str, int, str, str]:
    """Extract accurate (subscribers_text, subscribers_count, videos_text, avatar_url) from ytInitialData."""
    hdr = data.get("header", {})
    hdr_json = json.dumps(hdr)
    subs_text = "Unknown"
    videos_text = ""

    # 1. Exact accessibility label from new pageHeaderViewModel
    acc_matches = re.findall(r'"accessibilityLabel"\s*:\s*"([^"]*subscriber[^"]*)"', hdr_json, re.I)
    for acc in acc_matches:
        sub_m = re.search(r"([\d.,]+\s*(?:billion|million|thousand|[KMB])?\s+subscribers?)", acc, re.I)
        if sub_m:
            subs_text = sub_m.group(1).strip()
            vid_m = re.search(r"([\d.,]+\s*(?:billion|million|thousand|[KMB])?\s+videos?)", acc, re.I)
            if vid_m:
                videos_text = vid_m.group(1).strip()
            break

    # 2. Fallback old c4TabbedHeaderRenderer
    if subs_text == "Unknown":
        old = hdr.get("c4TabbedHeaderRenderer", {})
        subs_text = (
            old.get("subscriberCountText", {}).get("simpleText")
            or old.get("subscriberCountText", {}).get("accessibility", {}).get("accessibilityData", {}).get("label")
            or "Unknown"
        )

    # 3. Clean compact formatting for display (e.g. "64.1M subscribers" instead of "64.1 million subscribers")
    compact_subs = subs_text
    cm = re.match(r"([\d.,]+)\s*million\s+subscribers?", subs_text, re.I)
    if cm:
        compact_subs = f"{cm.group(1)}M subscribers"
    ck = re.match(r"([\d.,]+)\s*thousand\s+subscribers?", subs_text, re.I)
    if ck:
        compact_subs = f"{ck.group(1)}K subscribers"

    avatar_url = ""
    meta_av = (
        data.get("metadata", {})
        .get("channelMetadataRenderer", {})
        .get("avatar", {})
        .get("thumbnails", [])
    )
    if meta_av:
        avatar_url = str(meta_av[-1].get("url", ""))

    return compact_subs, parse_count_number(subs_text), videos_text, avatar_url


def normalize_yt_url(ref: str) -> str:
    raw = ref.strip().rstrip("/")
    if raw.startswith(("http://", "https://")):
        return re.sub(
            r"/(?:shorts|videos|streams|playlists|community|featured|about)$",
            "",
            raw,
            flags=re.IGNORECASE,
        ).rstrip("/")
    if raw.startswith("UC") and len(raw) >= 22:
        return f"https://www.youtube.com/channel/{raw}"
    handle = raw if raw.startswith("@") else f"@{raw}"
    return f"https://www.youtube.com/{handle}"


def resolve_youtube_account(cfg_entry: dict) -> AccountMeta:
    ref = str(cfg_entry.get("ref") or cfg_entry.get("handle") or "").strip()
    known_cid = str(cfg_entry.get("channel_id") or "").strip()
    url = normalize_yt_url(ref)

    html = _fetch_text(url)
    data = _extract_yt_initial_data(html) or {}
    meta = data.get("metadata", {}).get("channelMetadataRenderer", {})

    cid = str(meta.get("externalId") or known_cid or "").strip()
    if not cid:
        m = re.search(r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', html)
        if m:
            cid = m.group(1)
    if not cid:
        raise RuntimeError(f"Could not resolve channel ID for {ref}")

    label = str(cfg_entry.get("label") or meta.get("title") or ref)
    handle = ref if ref.startswith("@") else str(cfg_entry.get("handle") or label)
    subs_text, subs_count, videos_text, avatar_url = _parse_header_stats(data)

    return AccountMeta(
        account_id=cid,
        platform="youtube",
        handle=handle,
        label=label,
        role=str(cfg_entry.get("role") or "YouTube Channel"),
        verified=bool(cfg_entry.get("verified", False)),
        profile_url=f"https://www.youtube.com/{handle}" if handle.startswith("@") else f"https://www.youtube.com/channel/{cid}",
        followers_text=subs_text,
        followers_count=subs_count,
        videos_count_text=videos_text,
        avatar_url=avatar_url,
    )


def _fetch_watch_meta(video_id: str) -> tuple[str | None, bool, str]:
    """Fetch (publish_iso, is_live, views_text) from watch page metadata."""
    try:
        html = _fetch_text(f"https://www.youtube.com/watch?v={video_id}", timeout=12, retries=1)
    except Exception:
        return None, False, ""

    pub_iso = None
    m = (
        re.search(r'"publishDate"\s*:\s*"([^"]+)"', html)
        or re.search(r'"startTimestamp"\s*:\s*"([^"]+)"', html)
        or re.search(r'itemprop="uploadDate"\s+content="([^"]+)"', html)
    )
    if m:
        val = m.group(1).strip()
        pub_iso = f"{val}T00:00:00+00:00" if len(val) == 10 else val

    is_live = bool(re.search(r'"isLiveNow"\s*:\s*true', html) or re.search(r'"isLive"\s*:\s*true', html))
    views_text = ""
    vm = re.search(r'"viewCount"\s*:\s*"(\d+)"', html)
    if vm:
        cnt = int(vm.group(1))
        if cnt >= 1_000_000:
            views_text = f"{cnt / 1_000_000:.1f}M views"
        elif cnt >= 1_000:
            views_text = f"{cnt / 1_000:.1f}K views"
        else:
            views_text = f"{cnt} views"
    return pub_iso, is_live, views_text


def _extract_tab_entries(channel_id: str, tab_name: str, limit: int = 12) -> list[dict]:
    """Parse recent entries from YouTube /videos, /shorts, or /streams tab."""
    try:
        html = _fetch_text(f"https://www.youtube.com/channel/{channel_id}/{tab_name}", timeout=15, retries=1)
        data = _extract_yt_initial_data(html)
        if not data:
            return []
    except Exception:
        return []

    items: list[dict] = []
    seen: set[str] = set()

    def walk(node: object) -> None:
        if len(items) >= limit:
            return
        if isinstance(node, list):
            for x in node:
                walk(x)
            return
        if not isinstance(node, dict):
            return

        # Shorts lockup
        sm = node.get("shortsLockupViewModel")
        if isinstance(sm, dict):
            vid = (
                sm.get("onTap", {})
                .get("innertubeCommand", {})
                .get("reelWatchEndpoint", {})
                .get("videoId")
            )
            title = (
                sm.get("overlayMetadata", {}).get("primaryText", {}).get("content")
                or sm.get("accessibilityText")
                or ""
            )
            views = sm.get("overlayMetadata", {}).get("secondaryText", {}).get("content") or ""
            if vid and vid not in seen:
                seen.add(vid)
                items.append({
                    "video_id": str(vid),
                    "title": str(title).strip(),
                    "content_type": "short",
                    "views_text": str(views).strip(),
                    "is_live": False,
                })

        # Regular video / stream renderer
        vr = node.get("videoRenderer")
        if isinstance(vr, dict):
            vid = vr.get("videoId")
            title_runs = vr.get("title", {}).get("runs", [])
            title = "".join(r.get("text", "") for r in title_runs) or vr.get("title", {}).get("simpleText", "")
            views = (
                vr.get("shortViewCountText", {}).get("simpleText")
                or vr.get("viewCountText", {}).get("simpleText")
                or ""
            )
            if not views:
                v_runs = vr.get("viewCountText", {}).get("runs", [])
                if v_runs:
                    views = "".join(r.get("text", "") for r in v_runs)

            badges_json = json.dumps(vr.get("badges", []) + vr.get("thumbnailOverlays", []))
            is_live = "LIVE_NOW" in badges_json or '"style": "LIVE"' in badges_json
            dur_text = (vr.get("lengthText", {}).get("simpleText") or "").strip()
            if not dur_text:
                d_runs = vr.get("lengthText", {}).get("runs", [])
                if d_runs:
                    dur_text = "".join(r.get("text", "") for r in d_runs).strip()
            if not dur_text:
                for ov in vr.get("thumbnailOverlays", []):
                    tsr = ov.get("thumbnailOverlayTimeStatusRenderer")
                    if isinstance(tsr, dict):
                        cand = (tsr.get("text", {}).get("simpleText") or "").strip()
                        if parse_duration_seconds(cand) is not None:
                            dur_text = cand
                            break
            dur_sec = None if is_live else parse_duration_seconds(dur_text)
            if vid and vid not in seen:
                seen.add(vid)
                ctype = "stream" if (tab_name == "streams" or is_live) else "video"
                items.append({
                    "video_id": str(vid),
                    "title": str(title).strip(),
                    "content_type": ctype,
                    "views_text": str(views).strip(),
                    "is_live": is_live,
                    "duration_sec": dur_sec,
                    "duration_text": "" if is_live else (dur_text if dur_sec is not None else ""),
                })

        for v in node.values():
            if isinstance(v, (dict, list)):
                walk(v)

    walk(data)
    return items


def scan_youtube_channel(
    account: AccountMeta,
    tabs: list[str],
    tz_name: str,
    known_videos: dict[str, dict],
    max_items: int,
    classifier_fn: Callable[[str, str], str],
    keyword_fn: Callable[[str, str], str],
) -> list[MediaItem]:
    """Scan a YouTube channel via RSS (fast) + tab fallbacks (/videos, /shorts, /streams)."""
    by_id: dict[str, dict] = {}
    notes: list[str] = []

    # 1. Try YouTube Atom RSS feed
    rss_ok = False
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={account.account_id}"
    try:
        xml_text = _fetch_text(rss_url, timeout=14, retries=2)
        root = ET.fromstring(xml_text)
        ns = {
            "a": "http://www.w3.org/2005/Atom",
            "yt": "http://www.youtube.com/xml/schemas/2015",
            "media": "http://search.yahoo.com/mrss/",
        }
        for entry in root.findall("a:entry", ns):
            vid_el = entry.find("yt:videoId", ns)
            title_el = entry.find("a:title", ns)
            pub_el = entry.find("a:published", ns)
            link_el = entry.find("a:link", ns)
            if vid_el is None or pub_el is None:
                continue
            vid = (vid_el.text or "").strip()
            title = (title_el.text or "").strip() if title_el is not None else ""
            pub_iso = (pub_el.text or "").strip()
            href = (link_el.get("href") or "") if link_el is not None else ""
            if not vid or not pub_iso:
                continue
            ctype = "short" if "/shorts/" in href else "video"
            views_text = ""
            stats_el = entry.find("media:group/media:community/media:statistics", ns)
            if stats_el is not None and stats_el.get("views"):
                cnt = int(stats_el.get("views") or 0)
                views_text = (
                    f"{cnt / 1_000_000:.1f}M views" if cnt >= 1_000_000
                    else (f"{cnt / 1_000:.1f}K views" if cnt >= 1_000 else f"{cnt} views")
                )
            by_id[vid] = {
                "video_id": vid,
                "title": title or f"Video {vid}",
                "content_type": ctype,
                "published_utc": pub_iso,
                "views_text": views_text,
                "is_live": False,
                "url": f"https://www.youtube.com/shorts/{vid}" if ctype == "short" else f"https://www.youtube.com/watch?v={vid}",
            }
        rss_ok = True
    except Exception as exc:
        notes.append(f"RSS unavailable ({type(exc).__name__}); used tab fallback")

    # 2. Supplement with channel tabs (/videos, /shorts, /streams) & detect LIVE streams
    tabs_fetched = 0
    for tab in tabs:
        entries = _extract_tab_entries(account.account_id, tab, limit=12)
        if entries:
            tabs_fetched += 1
        for ent in entries:
            vid = ent["video_id"]
            if ent["is_live"] and not account.is_live:
                account.is_live = True
                account.live_title = ent["title"]
                account.live_url = f"https://www.youtube.com/watch?v={vid}"

            if vid in by_id:
                # Enrich type/live/views from tab data
                if ent["content_type"] in ("short", "stream"):
                    by_id[vid]["content_type"] = ent["content_type"]
                    if ent["content_type"] == "short":
                        by_id[vid]["url"] = f"https://www.youtube.com/shorts/{vid}"
                if ent["is_live"]:
                    by_id[vid]["is_live"] = True
                if not by_id[vid]["views_text"] and ent["views_text"]:
                    by_id[vid]["views_text"] = ent["views_text"]
                if ent.get("duration_sec") is not None:
                    by_id[vid]["duration_sec"] = ent["duration_sec"]
                    by_id[vid]["duration_text"] = ent.get("duration_text", "")
                continue

            if len(by_id) >= max_items + 6:
                continue

            prev = known_videos.get(vid) or {}
            pub_iso = prev.get("published_utc")
            views_text = ent["views_text"] or prev.get("views_text", "")
            is_live = bool(ent["is_live"])

            if not pub_iso:
                fetched_iso, live_flag, v_txt = _fetch_watch_meta(vid)
                pub_iso = fetched_iso
                is_live = is_live or live_flag
                views_text = views_text or v_txt
                if live_flag and not account.is_live:
                    account.is_live = True
                    account.live_title = ent["title"]
                    account.live_url = f"https://www.youtube.com/watch?v={vid}"

            if not pub_iso:
                continue

            ctype = ent["content_type"]
            dur_sec = ent.get("duration_sec")
            dur_text = ent.get("duration_text", "")
            if dur_sec is None:
                dur_sec = prev.get("duration_sec")
                dur_text = prev.get("duration_text", "")
            by_id[vid] = {
                "video_id": vid,
                "title": ent["title"] or prev.get("title") or f"Video {vid}",
                "content_type": ctype,
                "published_utc": pub_iso,
                "views_text": views_text,
                "is_live": is_live,
                "duration_sec": dur_sec,
                "duration_text": dur_text,
                "url": f"https://www.youtube.com/shorts/{vid}" if ctype == "short" else f"https://www.youtube.com/watch?v={vid}",
            }

    if rss_ok and tabs_fetched > 0:
        account.sync_status = "ok"
        account.status_note = f"RSS + {tabs_fetched} tabs synced"
    elif tabs_fetched > 0:
        account.sync_status = "partial"
        account.status_note = "; ".join(notes) or f"{tabs_fetched} tabs synced"
    elif rss_ok:
        account.sync_status = "ok"
        account.status_note = "RSS synced"
    else:
        account.sync_status = "error"
        account.status_note = "; ".join(notes) or "Feed temporarily unavailable"

    out: list[MediaItem] = []
    for vid, obj in by_id.items():
        try:
            up_date, up_time, usa_date, usa_time = format_dual_timestamps(obj["published_utc"], tz_name)
        except Exception:
            continue
        title = obj["title"]
        ctype = obj["content_type"]
        cat = classifier_fn(title, ctype)
        kws = keyword_fn(title, cat)
        out.append(
            MediaItem(
                item_id=vid,
                platform="youtube",
                account_id=account.account_id,
                account_handle=account.handle,
                content_type=ctype,
                title=title,
                url=obj["url"],
                thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                published_utc=obj["published_utc"],
                upload_date=up_date,
                upload_time=up_time,
                usa_date=usa_date,
                usa_time=usa_time,
                category=cat,
                keywords=kws,
                views_text=obj["views_text"],
                is_live=bool(obj["is_live"]),
                duration_sec=obj.get("duration_sec"),
                duration_text=obj.get("duration_text", ""),
            )
        )

    out.sort(key=lambda x: x.published_utc, reverse=True)
    return out[:max_items]


def _try_ytdlp_social(url: str, max_items: int = 6) -> tuple[list[dict], str]:
    """Attempt lightweight public profile listing via yt-dlp without bypassing gates."""
    yt_dlp = shutil.which("yt-dlp")
    if not yt_dlp:
        return [], "yt-dlp not installed"
    try:
        proc = subprocess.run(
            [
                yt_dlp,
                "--flat-playlist",
                "--no-warnings",
                "--dump-single-json",
                "--playlist-end",
                str(max_items),
                "--socket-timeout",
                "12",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            err = (proc.stderr or "").strip().splitlines()
            short_err = err[-1][:100] if err else "Profile gated / unavailable"
            return [], short_err
        data = json.loads(proc.stdout)
        entries = data.get("entries") or []
        return entries, "ok"
    except subprocess.TimeoutExpired:
        return [], "Timeout fetching public feed"
    except Exception as exc:
        return [], str(exc)[:100]


def scan_social_account(
    cfg_entry: dict,
    tz_name: str,
    classifier_fn: Callable[[str, str], str],
    keyword_fn: Callable[[str, str], str],
) -> tuple[AccountMeta, list[MediaItem]]:
    """Safely check official social accounts (TikTok, Instagram, X, Twitch) for public posts/live status."""
    platform = str(cfg_entry.get("platform", "")).lower()
    handle = str(cfg_entry.get("handle", ""))
    url = str(cfg_entry.get("url", ""))

    account = AccountMeta(
        account_id=str(cfg_entry.get("id") or f"{platform}_{handle}"),
        platform=platform,
        handle=handle,
        label=str(cfg_entry.get("label") or platform.title()),
        role=str(cfg_entry.get("role") or f"Official {platform.title()}"),
        verified=True,
        profile_url=url,
        followers_text="Official Profile",
        sync_status="profile_only",
        status_note="Direct link active",
    )
    items: list[MediaItem] = []

    # Twitch public live check via lightweight HTML meta / isLiveBroadcast check
    if platform == "twitch":
        try:
            html = _fetch_text(url, timeout=10, retries=1)
            if '"isLiveBroadcast":true' in html:
                account.is_live = True
                account.live_url = url
                account.live_title = f"{handle} is LIVE on Twitch"
                account.sync_status = "ok"
                account.status_note = "LIVE now on Twitch!"
            else:
                account.sync_status = "ok"
                account.status_note = "Offline (checked live status)"
        except Exception:
            account.sync_status = "profile_only"
            account.status_note = "Direct Twitch link"
        return account, items

    # TikTok public listing attempt (works on some public runners, falls back gracefully)
    if platform == "tiktok":
        entries, msg = _try_ytdlp_social(url, max_items=6)
        if entries:
            for e in entries:
                vid = str(e.get("id") or "").strip()
                if not vid:
                    continue
                ts = e.get("timestamp")
                pub_iso = (
                    datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
                    if ts
                    else datetime.now(timezone.utc).isoformat()
                )
                up_date, up_time, usa_date, usa_time = format_dual_timestamps(pub_iso, tz_name)
                title = str(e.get("title") or e.get("description") or f"TikTok {vid}").strip()
                post_url = str(e.get("url") or f"{url}/video/{vid}")
                cat = classifier_fn(title, "tiktok")
                kws = keyword_fn(title, cat)
                items.append(
                    MediaItem(
                        item_id=f"tt_{vid}",
                        platform="tiktok",
                        account_id=account.account_id,
                        account_handle=handle,
                        content_type="tiktok",
                        title=title[:140],
                        url=post_url,
                        thumbnail_url=str(e.get("thumbnail") or ""),
                        published_utc=pub_iso,
                        upload_date=up_date,
                        upload_time=up_time,
                        usa_date=usa_date,
                        usa_time=usa_time,
                        category=cat,
                        keywords=kws,
                        views_text=f"{int(e['view_count']):,} views" if e.get("view_count") else "",
                    )
                )
            account.sync_status = "ok"
            account.status_note = f"{len(items)} public TikToks synced"
        else:
            account.sync_status = "profile_only"
            account.status_note = f"Public feed limited — open profile ({msg[:60]})"
        return account, items

    # Instagram & X gate unauthenticated server scrapes; provide clean honest status + direct link
    if platform == "instagram":
        account.status_note = "IG login-gated on cloud runners — paste Reel URL in Studio anytime"
    elif platform == "x":
        account.status_note = "X login-gated on cloud runners — direct official link active"

    return account, items


def account_to_dict(acc: AccountMeta) -> dict:
    return asdict(acc)


def item_to_dict(item: MediaItem) -> dict:
    return asdict(item)
