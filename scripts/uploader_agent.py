"""Google Drive -> YouTube (Unlisted) Automated Uploader Agent.

Features:
- Runs strictly inside the configured IST window (default 12:00 AM - 6:00 AM IST)
  for scheduled runs, with optional random jitter so uploads look natural.
- Picks 1 random unprocessed video per enabled channel (configurable).
- Uploads to YouTube as `unlisted` using resumable upload + retry backoff.
- Moves each successfully uploaded video into an `Uploaded` subfolder in Drive
  so it is never uploaded again (also tracked in docs/data/state.json).
- Enforces per-channel daily upload limit (IST date).
- Writes live tracking data to docs/data/status.json, history.json, state.json
  for the GitHub Pages dashboard (docs/uploader.html).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
RETRIABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
TOKEN_URI = "https://oauth2.googleapis.com/token"
SLOT_TIMES_IST = ["00:05", "01:15", "02:25", "03:35", "04:45"]

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "channels.json"
DATA_DIR = ROOT_DIR / "docs" / "data"
STATUS_PATH = DATA_DIR / "status.json"
HISTORY_PATH = DATA_DIR / "history.json"
STATE_PATH = DATA_DIR / "state.json"


def now_ist(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


def iso_ist(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def fmt_ist(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %I:%M:%S %p IST")


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(path)


DEFAULT_SCHEDULE_BANDS_IST = [
    ("00:08", "00:52"),
    ("01:12", "01:58"),
    ("02:18", "03:05"),
    ("03:22", "04:08"),
    ("04:25", "05:25"),
]


def get_target_night_date(current: datetime, end_hour: int, min_lead_minutes: int):
    """Return the IST date (night) whose 00:00–06:00 IST window we are filling.

    - Before ~5:30 AM IST today (with enough time left for a valid slot) -> TODAY
    - Otherwise -> TOMORROW (upcoming night)
    """
    latest_today = datetime(
        current.year, current.month, current.day, end_hour, 0, tzinfo=current.tzinfo
    ) - timedelta(minutes=min_lead_minutes + 15)
    if current < latest_today:
        return current.date()
    return current.date() + timedelta(days=1)


def _hm_to_dt(target_date, hm: str, tz: ZoneInfo) -> datetime:
    hh, mm = map(int, hm.split(":"))
    return datetime(target_date.year, target_date.month, target_date.day, hh, mm, tzinfo=tz)


def get_scheduled_entries_for_night(
    history: list[dict[str, Any]], night_str: str, channel_id: str | None = None
) -> list[dict[str, Any]]:
    out = []
    for entry in history:
        if entry.get("status") not in {"scheduled", "uploaded"}:
            continue
        entry_night = str(entry.get("schedule_night_ist") or entry.get("date_ist") or "")
        if entry_night != night_str:
            continue
        if channel_id and entry.get("channel_id") != channel_id:
            continue
        # When counting cross-channel scheduled slots, only entries with publish_at_utc matter
        if channel_id is None and not entry.get("scheduled_for_iso"):
            continue
        out.append(entry)
    return out


def pick_unique_schedule_slot_ist(
    current: datetime,
    target_date,
    bands: list[tuple[str, str]],
    used_band_indices: set[int],
    all_scheduled_dts: list[datetime],
    min_lead_minutes: int = 20,
    min_gap_minutes: int = 12,
) -> tuple[int, datetime] | None:
    """Pick a random human-like slot inside an unused band for target_date,
    avoiding collisions with any already-scheduled video across ALL channels.
    """
    earliest = current + timedelta(minutes=min_lead_minutes)
    tz = current.tzinfo

    available_indices = [i for i in range(len(bands)) if i not in used_band_indices]
    random.shuffle(available_indices)

    for idx in available_indices:
        start_hm, end_hm = bands[idx]
        b_start = _hm_to_dt(target_date, start_hm, tz)
        b_end = _hm_to_dt(target_date, end_hm, tz)
        eff_start = max(b_start, earliest)
        if eff_start >= b_end:
            continue
        total_mins = int((b_end - eff_start).total_seconds() // 60)
        if total_mins < 0:
            continue
        candidate_offsets = list(range(total_mins + 1))
        random.shuffle(candidate_offsets)
        # First pass: strictly enforce cross-channel min_gap_minutes
        for off in candidate_offsets:
            cand = eff_start + timedelta(minutes=off, seconds=random.randint(5, 55))
            if all(abs((cand - ex).total_seconds()) >= min_gap_minutes * 60 for ex in all_scheduled_dts):
                return idx, cand
        # Fallback pass: relax gap to 4 minutes if night is very crowded
        for off in candidate_offsets:
            cand = eff_start + timedelta(minutes=off, seconds=random.randint(5, 55))
            if all(abs((cand - ex).total_seconds()) >= 4 * 60 for ex in all_scheduled_dts):
                return idx, cand
    return None


def compute_next_slot_ist(current: datetime, start_hour: int, end_hour: int) -> str:
    """Return the next approximate scheduled publish window string in IST."""
    target_date = get_target_night_date(current, end_hour, 20)
    return f"{target_date.isoformat()} ({start_hour:02d}:00–{end_hour:02d}:00 IST)"


JUNK_TOKENS = {
    "final", "copy", "edit", "edited", "export", "exported", "render", "rendered",
    "output", "video", "vid", "clip", "short", "shorts", "reel", "reels",
    "hd", "fhd", "uhd", "4k", "1080p", "720p", "9x16", "vertical", "draft",
    "new", "latest", "test", "raw", "master", "fixed", "tmp", "temp", "mp4", "mov",
}
STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "and", "or", "with",
    "is", "are", "was", "were", "be", "by", "from", "into", "ever", "pt", "part",
    "ranking", "ranks", "rank", "best", "top", "most", "vs", "my", "your", "our",
    "this", "that", "these", "those", "it", "its", "as", "when", "who", "what",
    "usa", "us", "shorts", "short", "viral", "fyp",
}
GENERIC_TOPIC_WORDS = {
    "moment", "moments", "fail", "fails", "funny", "funniest", "crazy", "craziest",
    "insane", "epic", "weird", "weirdest", "cute", "cutest", "amazing", "ultimate",
    "unbelievable", "hilarious", "try", "not", "laugh", "compilation", "people",
    "caught", "camera", "video", "videos", "clips", "time", "times", "things",
}
ACRONYMS = {"asmr", "usa", "us", "uk", "nba", "nfl", "diy", "ai", "bbq", "pov", "gta", "fps", "vr", "pc"}
SMALL_WORDS = {"a", "an", "the", "of", "and", "in", "on", "to", "for", "vs", "at"}


def _simple_stem(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and not w.endswith(("ses", "xes", "zes")):
        return w[:-1]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def normalize_title_key(title: str) -> str:
    """Lowercase title key ignoring hashtags, emojis, punctuation, and whitespace."""
    s = re.sub(r"#\S+", " ", str(title or "").lower())
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_topic_tokens(title: str, extra_generic: set[str] | None = None) -> set[str]:
    """Extract core topic nouns (excluding generic & channel-level words)."""
    ignored = GENERIC_TOPIC_WORDS | (extra_generic or set())
    base = normalize_title_key(title)
    tokens: set[str] = set()
    for raw in base.split():
        if raw in STOPWORDS or raw in JUNK_TOKENS or raw in ignored or raw.isdigit():
            continue
        stem = _simple_stem(raw)
        if len(stem) >= 3 and stem not in STOPWORDS and stem not in ignored:
            tokens.add(stem)
    return tokens


def find_blocked_policy_keyword(text: str, blocked_keywords: list[str]) -> str | None:
    """Return first matched blocked whole-word keyword (Child Safety / Injury / Adult), or None."""
    if not blocked_keywords:
        return None
    norm = normalize_title_key(text)
    words = set(norm.split())
    for kw in blocked_keywords:
        k = re.sub(r"[^a-z0-9\s]", "", str(kw).lower()).strip()
        if not k:
            continue
        if " " in k:
            if k in norm:
                return k
        elif k in words:
            return k
    return None


def find_duplicate_topic(
    candidate_title: str,
    candidate_desc: str,
    history: list[dict[str, Any]],
    channel_id: str,
    current_dt: datetime,
    cooldown_days: int = 30,
    similarity_threshold: float = 0.55,
    extra_generic: set[str] | None = None,
    cross_channel: bool = False,
) -> dict[str, Any] | None:
    """Check if candidate video duplicates a recent title/topic/description (same channel or cross-channel)."""
    cand_key = normalize_title_key(candidate_title)
    cand_tokens = extract_topic_tokens(candidate_title, extra_generic)
    cand_desc_norm = re.sub(r"\s+", " ", str(candidate_desc or "").lower()).strip()

    for entry in history:
        if not cross_channel and entry.get("channel_id") != channel_id:
            continue
        if entry.get("status") not in {"uploaded", "scheduled"}:
            continue
        # Respect cooldown window (0 = check forever)
        if cooldown_days > 0:
            ts_raw = entry.get("timestamp_iso") or entry.get("scheduled_for_iso") or ""
            if ts_raw:
                try:
                    past_dt = datetime.fromisoformat(str(ts_raw))
                    if past_dt.tzinfo is None:
                        past_dt = past_dt.replace(tzinfo=current_dt.tzinfo)
                    if (current_dt - past_dt).days > cooldown_days:
                        continue
                except Exception:
                    pass

        past_title = str(entry.get("title") or "")
        past_key = normalize_title_key(past_title)
        past_desc = re.sub(r"\s+", " ", str(entry.get("description") or "").lower()).strip()

        # 1. Exact normalized title match
        if cand_key and past_key and cand_key == past_key:
            return {
                "reason": "EXACT_TITLE",
                "similarity": 1.0,
                "matched_title": past_title,
                "matched_date": entry.get("scheduled_for_ist") or entry.get("time_ist") or "",
                "matched_url": entry.get("youtube_url") or "",
            }

        # 2. Exact description match (when stored)
        if cand_desc_norm and past_desc and cand_desc_norm == past_desc:
            return {
                "reason": "EXACT_DESCRIPTION",
                "similarity": 1.0,
                "matched_title": past_title,
                "matched_date": entry.get("scheduled_for_ist") or entry.get("time_ist") or "",
                "matched_url": entry.get("youtube_url") or "",
            }

        # 3. Core topic keyword overlap
        past_tokens = extract_topic_tokens(past_title, extra_generic)
        if cand_tokens and past_tokens:
            inter = cand_tokens & past_tokens
            union = cand_tokens | past_tokens
            jaccard = len(inter) / len(union) if union else 0.0
            if (len(cand_tokens) == 1 and cand_tokens == past_tokens) or jaccard >= similarity_threshold:
                return {
                    "reason": f"SAME_TOPIC ({', '.join(sorted(inter))})",
                    "similarity": round(jaccard, 2),
                    "matched_title": past_title,
                    "matched_date": entry.get("scheduled_for_ist") or entry.get("time_ist") or "",
                    "matched_url": entry.get("youtube_url") or "",
                }
    return None


PROPER_NAMES = {
    "ishowspeed": "IShowSpeed",
    "livespeedy": "LiveSpeedy",
    "mrbeast": "MrBeast",
    "ronaldo": "Ronaldo",
    "cr7": "CR7",
    "kai": "Kai",
    "cenat": "Cenat",
    "adin": "Adin",
    "jamal": "Jamal",
    "suiii": "SUIII",
    "suii": "SUIII",
    "balun": "BALUN",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "minecraft": "Minecraft",
}


def pick_contextual_emoji(text: str) -> str:
    """Pick clean @LiveSpeedy / @SpeedUniverse-style reaction emoji from title context."""
    low = text.lower()
    if any(k in low for k in ("fail", "crash", "accident", "die", "dies", "fall", "hurt", "broken", "knock", "explode", "scared", "rage")):
        return "💀"
    if any(k in low for k in ("meet", "meets", "fan", "gift", "surprise", "surprising", "hug", "dad", "mom", "wholesome", "cute", "love", "emotional", "cry", "saved")):
        return "😭❤️"
    if any(k in low for k in ("funny", "funniest", "laugh", "prank", "troll", "joke", "meme", "caught", "sus", "weird")):
        return "😂"
    if any(k in low for k in ("backflip", "flip", "record", "win", "goal", "trick", "challenge", "race", "jump", "fight", "suiii", "ronaldo", "score", "insane")):
        return "🔥"
    return "😭"


def _smart_title_case(text: str) -> str:
    words = text.split()
    out: list[str] = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if lw in PROPER_NAMES:
            out.append(PROPER_NAMES[lw])
        elif lw in ACRONYMS:
            out.append(lw.upper())
        elif idx > 0 and idx < len(words) - 1 and lw in SMALL_WORDS:
            out.append(lw)
        elif re.match(r"^pt\.?\d*$", lw):
            out.append("Pt.")
        elif lw.startswith("'") or len(w) <= 1:
            out.append(w.upper() if idx == 0 else w)
        else:
            out.append(w[0].upper() + w[1:].lower())
    return " ".join(out)


def sanitize_title(
    filename: str,
    append_shorts: bool = False,
    title_prefix: str = "",
    required_hashtag: str = "#usa",
    use_emoji: bool = False,
) -> str:
    """Build a clean title inspired by @LiveSpeedy / @SpeedUniverse Shorts:
    - Proper casing ('IShowSpeed', 'Kai', 'Ronaldo', 'MrBeast', 'SUIII', 'USA')
    - Avoids duplicate prefix (e.g. if 'Speed' already exists in sentence, doesn't double-prefix)
    - Optional 1 contextual reaction emoji (100% of @LiveSpeedy & @SpeedUniverse Shorts use one)
    - NO spam hashtags (#Shorts, etc.) and NO filename junk (_v2, _final, _1080p, dates)
    - Always ends with required_hashtag (e.g. '#usa') for US audience targeting
    """
    stem = Path(filename).stem
    stem = re.sub(r"#\S+", " ", stem)
    stem = re.sub(r"[^\x20-\x7E]+", " ", stem)
    stem = re.sub(r"\(\s*(?:\d+|copy|final|edited|draft|v\d+)\s*\)", " ", stem, flags=re.I)
    stem = re.sub(r"[_\-|]+", " ", stem)
    cleaned_words: list[str] = []
    for raw_w in stem.split():
        w = raw_w.strip(".,;:!?[](){}")
        if not w:
            continue
        lw = w.lower()
        if lw in JUNK_TOKENS:
            continue
        if re.fullmatch(r"v\d+", lw):
            continue
        if re.fullmatch(r"\d{6,}", lw):
            continue
        cleaned_words.append(w)

    cleaned = re.sub(r"\s+", " ", " ".join(cleaned_words)).strip()
    if not cleaned:
        cleaned = "Viral Moments"

    cleaned = _smart_title_case(cleaned)

    prefix = title_prefix.strip()
    if prefix:
        if prefix.lower() == "ishowspeed":
            # Match @LiveSpeedy: start with 'IShowSpeed' when missing; upgrade leading 'Speed'
            if re.match(r"^speed\b", cleaned, flags=re.I):
                cleaned = re.sub(r"^speed\b", "IShowSpeed", cleaned, count=1, flags=re.I)
            elif not re.search(r"\b(?:ishowspeed|speed)\b", cleaned, flags=re.I):
                cleaned = f"IShowSpeed {cleaned}"
        elif not re.match(rf"^{re.escape(prefix)}\b", cleaned, flags=re.I):
            cleaned = f"{prefix} {cleaned}"

    if append_shorts and "#short" not in cleaned.lower() and len(cleaned) + 8 <= 100:
        cleaned = f"{cleaned} #Shorts"

    emoji_part = f" {pick_contextual_emoji(cleaned)}" if use_emoji else ""
    req = required_hashtag.strip()
    if req and not req.startswith("#"):
        req = f"#{req}"
    tail = f"{emoji_part} {req}".strip() if req else emoji_part.strip()
    if tail:
        if req and req.lower() in cleaned.lower():
            tail = emoji_part.strip()
        if tail:
            max_base = max(10, 100 - (len(tail) + 1))
            cleaned = f"{cleaned[:max_base].strip()} {tail}"
    return cleaned[:100].strip()


def build_description(title: str, config: dict[str, Any]) -> str:
    """Clean hashtags-ONLY description (zero fluff, zero unrelated words)."""
    base_tags = config.get("base_hashtags") or ["#ranking", "#shorts", "#viral"]
    max_tags = int(config.get("max_hashtags", 8))

    seen: set[str] = set()
    hashtags: list[str] = []

    def add_tag(raw: str) -> None:
        slug = re.sub(r"[^a-z0-9]", "", raw.lower())
        if not slug or len(slug) < 2 or slug in seen:
            return
        seen.add(slug)
        hashtags.append(f"#{slug}")

    # 1. Core hashtags first (#ranking, #shorts)
    for bt in base_tags:
        add_tag(str(bt))

    # 2. Topic-specific hashtags strictly derived from the cleaned title words
    topic_words = [
        re.sub(r"[^a-z0-9]", "", w.lower())
        for w in title.split()
    ]
    topic_words = [
        w for w in topic_words
        if len(w) >= 3 and w not in STOPWORDS and w not in JUNK_TOKENS and not w.isdigit()
    ]
    for w in topic_words:
        if len(hashtags) >= max_tags:
            break
        add_tag(w)

    # Combine 2-word topic hashtag only if helpful & under limit
    if len(topic_words) >= 2 and len(hashtags) < max_tags:
        add_tag(topic_words[0] + topic_words[1])

    desc = " ".join(hashtags[:max_tags])
    footer = str(config.get("default_description_footer", "")).strip()
    if footer:
        desc = f"{desc}\n\n{footer}"
    return desc[:5000]


def build_tags(title: str, config: dict[str, Any]) -> list[str]:
    """Clean backend YouTube tags matching the video title."""
    base = [str(t).strip().lower() for t in config.get("default_tags", ["ranking", "shorts", "viral shorts"])]
    out: list[str] = []
    seen: set[str] = set()

    def push(tag: str) -> None:
        clean = re.sub(r"[^a-z0-9 ]", "", tag.lower()).strip()
        if not clean or len(clean) < 2 or clean in seen:
            return
        seen.add(clean)
        out.append(clean[:40])

    # Add full topic phrase (without 'ranking')
    topic_phrase = re.sub(r"^ranking\s+", "", title, flags=re.I).strip()
    if topic_phrase:
        push(topic_phrase)
    for t in base:
        push(t)
    for w in topic_phrase.split():
        wl = w.lower()
        if len(wl) >= 3 and wl not in STOPWORDS and wl not in JUNK_TOKENS and not wl.isdigit():
            push(wl)
    return out[:15]


def count_today_uploads(history: list[dict[str, Any]], channel_id: str, target_date_str: str) -> int:
    count = 0
    for entry in history:
        if entry.get("channel_id") != channel_id:
            continue
        if entry.get("status") not in {"uploaded", "scheduled"}:
            continue
        entry_date = str(entry.get("schedule_night_ist") or entry.get("date_ist") or "")
        if entry_date == target_date_str:
            count += 1
    return count


def count_total_uploads(history: list[dict[str, Any]], channel_id: str) -> int:
    return sum(
        1
        for entry in history
        if entry.get("channel_id") == channel_id and entry.get("status") in {"uploaded", "scheduled"}
    )


def get_run_url() -> str:
    server = os.getenv("GITHUB_SERVER_URL", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    run_id = os.getenv("GITHUB_RUN_ID", "").strip()
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return ""


def escape_drive_query_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def is_video_file(file_meta: dict[str, Any]) -> bool:
    mime = str(file_meta.get("mimeType", "")).lower()
    if mime == "application/vnd.google-apps.folder":
        return False
    if mime.startswith("video/"):
        return True
    name = str(file_meta.get("name", ""))
    return Path(name).suffix.lower() in VIDEO_EXTENSIONS


def build_drive_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id = os.getenv("GDRIVE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GDRIVE_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("GDRIVE_REFRESH_TOKEN", "").strip()

    missing = [
        name
        for name, val in [
            ("GDRIVE_CLIENT_ID", client_id),
            ("GDRIVE_CLIENT_SECRET", client_secret),
            ("GDRIVE_REFRESH_TOKEN", refresh_token),
        ]
        if not val
    ]
    if missing:
        raise RuntimeError(f"Missing Google Drive environment secret(s): {', '.join(missing)}")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=DRIVE_SCOPES,
    )
    creds.refresh(Request())
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def build_youtube_service(refresh_token_env: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    # Prefer GDRIVE_CLIENT_ID/SECRET (ranking-shorts-studio-518518) which issued
    # both the Drive and YouTube uploader refresh tokens; allow explicit override.
    client_id = (
        os.getenv("YT_UPLOADER_CLIENT_ID")
        or os.getenv("GDRIVE_CLIENT_ID")
        or os.getenv("YOUTUBE_CLIENT_ID")
        or ""
    ).strip()
    client_secret = (
        os.getenv("YT_UPLOADER_CLIENT_SECRET")
        or os.getenv("GDRIVE_CLIENT_SECRET")
        or os.getenv("YOUTUBE_CLIENT_SECRET")
        or ""
    ).strip()
    refresh_token = os.getenv(refresh_token_env, "").strip()

    missing = []
    if not client_id:
        missing.append("GDRIVE_CLIENT_ID / YOUTUBE_CLIENT_ID")
    if not client_secret:
        missing.append("GDRIVE_CLIENT_SECRET / YOUTUBE_CLIENT_SECRET")
    if not refresh_token:
        missing.append(refresh_token_env)
    if missing:
        raise RuntimeError(f"Missing YouTube environment secret(s): {', '.join(missing)}")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=YOUTUBE_SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def list_pending_videos(drive, folder_id: str, uploaded_ids: set[str]) -> list[dict[str, Any]]:
    query = f"'{escape_drive_query_value(folder_id)}' in parents and trashed = false"
    files: list[dict[str, Any]] = []
    page_token: str | None = None

    while True:
        resp = (
            drive.files()
            .list(
                q=query,
                fields="nextPageToken, files(id, name, mimeType, size, createdTime, parents)",
                pageSize=100,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        for item in resp.get("files", []):
            if is_video_file(item) and item["id"] not in uploaded_ids:
                files.append(item)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return files


def get_or_create_uploaded_folder(drive, parent_folder_id: str, subfolder_name: str) -> str:
    safe_parent = escape_drive_query_value(parent_folder_id)
    target_norm = subfolder_name.strip().lower()
    # List subfolders under parent and match case-insensitively / ignoring trailing spaces
    query = (
        f"'{safe_parent}' in parents "
        f"and mimeType = 'application/vnd.google-apps.folder' "
        f"and trashed = false"
    )
    resp = (
        drive.files()
        .list(
            q=query,
            fields="files(id, name)",
            pageSize=50,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    for folder in resp.get("files", []):
        if str(folder.get("name", "")).strip().lower() == target_norm:
            return folder["id"]

    created = (
        drive.files()
        .create(
            body={
                "name": subfolder_name.strip(),
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_folder_id],
            },
            fields="id, name",
            supportsAllDrives=True,
        )
        .execute()
    )
    return created["id"]


def move_file_to_folder(drive, file_id: str, source_folder_id: str, target_folder_id: str) -> None:
    drive.files().update(
        fileId=file_id,
        addParents=target_folder_id,
        removeParents=source_folder_id,
        fields="id, parents",
        supportsAllDrives=True,
    ).execute()


def download_drive_file(drive, file_id: str, dest_path: Path) -> None:
    from googleapiclient.http import MediaIoBaseDownload

    request = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
    with dest_path.open("wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=8 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def upload_video_to_youtube(
    youtube,
    video_path: Path,
    title: str,
    description: str,
    privacy_status: str,
    tags: list[str],
    category_id: str,
    made_for_kids: bool,
    publish_at_utc: str | None = None,
) -> dict[str, Any]:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    status_block: dict[str, Any] = {
        "privacyStatus": "private" if publish_at_utc else privacy_status,
        "selfDeclaredMadeForKids": made_for_kids,
    }
    if publish_at_utc:
        # YouTube Data API requires privacyStatus='private' when publishAt is set
        status_block["publishAt"] = publish_at_utc

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
        },
        "status": status_block,
    }
    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    retry = 0
    max_retries = 5

    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as err:
            if err.resp.status in RETRIABLE_STATUS_CODES and retry < max_retries:
                retry += 1
                time.sleep(min(2**retry + random.uniform(0, 1), 30))
                continue
            raise
        except (OSError, TimeoutError) as err:
            if retry < max_retries:
                retry += 1
                time.sleep(min(2**retry + random.uniform(0, 1), 30))
                continue
            raise RuntimeError(f"Network error during YouTube upload: {err}") from err

    return response


class Tracker:
    def __init__(self, tz: ZoneInfo, config: dict[str, Any], trigger: str) -> None:
        self.tz = tz
        self.config = config
        self.trigger = trigger
        self.started_at = now_ist(tz)
        self.logs: list[dict[str, str]] = []
        self.history: list[dict[str, Any]] = read_json(HISTORY_PATH, [])
        if not isinstance(self.history, list):
            self.history = []
        self.state: dict[str, Any] = read_json(STATE_PATH, {"uploaded_files": {}})
        if not isinstance(self.state, dict) or not isinstance(self.state.get("uploaded_files"), dict):
            self.state = {"uploaded_files": {}}
        prev_status = read_json(STATUS_PATH, {})
        self.prev_channels: dict[str, Any] = (
            prev_status.get("channels", {}) if isinstance(prev_status, dict) else {}
        )
        self.channels_status: dict[str, Any] = dict(self.prev_channels)
        self.extra_alerts: list[dict[str, str]] = []
        self.duplicate_skips: list[dict[str, Any]] = []

    def log(self, step: str, message: str, level: str = "info") -> None:
        ts = now_ist(self.tz)
        entry = {
            "time_ist": fmt_ist(ts),
            "timestamp": iso_ist(ts),
            "step": step,
            "level": level,
            "message": message,
        }
        self.logs.append(entry)
        print(f"[{entry['time_ist']}] [{step}] {message}", flush=True)

    def save_status(
        self,
        overall_state: str,
        current_step: str,
        active_channel: str = "",
        active_video: str = "",
        last_error: str = "",
        live_push: bool = False,
    ) -> None:
        ts = now_ist(self.tz)
        start_h = int(self.config.get("window_start_hour_ist", 0))
        end_h = int(self.config.get("window_end_hour_ist", 6))
        min_lead = int(self.config.get("min_schedule_lead_minutes", 20))
        upload_mode = str(self.config.get("upload_mode", "schedule")).lower()
        target_night = get_target_night_date(ts, end_h, min_lead)
        today_str = target_night.isoformat() if upload_mode == "schedule" else ts.strftime("%Y-%m-%d")

        total_uploaded_today = 0
        total_uploaded_all = sum(1 for e in self.history if e.get("status") in {"uploaded", "scheduled"})
        total_failed_all = sum(1 for e in self.history if e.get("status") == "failed")
        total_pending = 0
        alerts: list[dict[str, str]] = []

        for ch in self.config.get("channels", []):
            ch_id = ch["id"]
            up_today = count_today_uploads(self.history, ch_id, today_str)
            up_total = count_total_uploads(self.history, ch_id)
            prev = self.channels_status.get(ch_id, {})
            pending_val = prev.get("pending_count", None)
            if ch.get("enabled") and isinstance(pending_val, int):
                total_pending += pending_val
            if ch.get("enabled"):
                total_uploaded_today += up_today
                if isinstance(pending_val, int) and pending_val == 0:
                    alerts.append(
                        {
                            "channel_id": ch_id,
                            "channel_name": ch["name"],
                            "level": "warning",
                            "code": "NO_VIDEOS_AVAILABLE",
                            "message": f"{ch['name']} के Google Drive folder में कोई video उपलब्ध नहीं है! कृपया नई वीडियो डालें।",
                            "drive_folder_url": ch.get("drive_folder_url", ""),
                        }
                    )
            self.channels_status[ch_id] = {
                "id": ch_id,
                "name": ch["name"],
                "enabled": bool(ch.get("enabled", False)),
                "youtube_url": ch.get("youtube_url", ""),
                "drive_folder_id": ch.get("drive_folder_id", ""),
                "drive_folder_url": ch.get("drive_folder_url", ""),
                "privacy_status": ch.get("privacy_status", self.config.get("default_privacy_status", "public")),
                "daily_limit": int(ch.get("daily_limit", 5)),
                "uploaded_today": up_today,
                "total_uploaded": up_total,
                "pending_count": pending_val,
                "last_video_title": prev.get("last_video_title", ""),
                "last_youtube_url": prev.get("last_youtube_url", ""),
                "last_uploaded_at_ist": prev.get("last_uploaded_at_ist", ""),
                "last_status": prev.get("last_status", "idle"),
                "last_error": prev.get("last_error", ""),
            }

        payload = {
            "state": overall_state,
            "current_step": current_step,
            "active_channel": active_channel,
            "active_video": active_video,
            "trigger": self.trigger,
            "run_url": get_run_url(),
            "timezone": self.config.get("timezone", "Asia/Kolkata"),
            "window_label": f"{start_h:02d}:00–{end_h:02d}:00 IST (US Target: ~1:30–7:30 PM EST)",
            "started_at_ist": fmt_ist(self.started_at),
            "updated_at_ist": fmt_ist(ts),
            "updated_at_iso": iso_ist(ts),
            "today_ist": today_str,
            "next_scheduled_ist": compute_next_slot_ist(ts, start_h, end_h),
            "summary": {
                "uploaded_today": total_uploaded_today,
                "total_uploaded": total_uploaded_all,
                "total_failed": total_failed_all,
                "total_pending": total_pending,
                "privacy_mode": "schedule" if upload_mode == "schedule" else str(self.config.get("default_privacy_status", "public")),
                "target_night_ist": today_str,
                "required_hashtag": str(self.config.get("required_title_hashtag", "#usa")),
                "topic_cooldown_days": int(self.config.get("topic_cooldown_days", 30)),
                "duplicates_skipped": len(self.duplicate_skips),
                "alert_count": len(alerts) + len(self.extra_alerts),
            },
            "alerts": alerts + self.extra_alerts,
            "duplicate_skips": self.duplicate_skips[-20:],
            "last_error": last_error,
            "channels": self.channels_status,
            "logs": self.logs[-80:],
        }
        write_json_atomic(STATUS_PATH, payload)
        if live_push:
            self._push_status_live()

    def _push_status_live(self) -> None:
        """Best-effort commit & push of tracking JSONs without ever leaving a dirty rebase state."""
        import subprocess

        branch = os.getenv("GITHUB_REF_NAME", "main").strip() or "main"
        try:
            if (ROOT_DIR / ".git" / "rebase-merge").exists() or (ROOT_DIR / ".git" / "rebase-apply").exists():
                subprocess.run(["git", "rebase", "--abort"], cwd=ROOT_DIR, check=False, capture_output=True)
            subprocess.run(["git", "config", "user.name", "speed-scheduler-bot"], cwd=ROOT_DIR, check=False, capture_output=True)
            subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], cwd=ROOT_DIR, check=False, capture_output=True)
            subprocess.run(
                ["git", "add", "docs/data/status.json", "docs/data/history.json", "docs/data/state.json"],
                cwd=ROOT_DIR, check=False, capture_output=True,
            )
            diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT_DIR, check=False, capture_output=True)
            if diff.returncode == 0:
                return
            subprocess.run(["git", "commit", "-m", "chore(live): update uploader step"], cwd=ROOT_DIR, check=False, capture_output=True)
            push = subprocess.run(["git", "push", "origin", f"HEAD:{branch}"], cwd=ROOT_DIR, check=False, capture_output=True, timeout=20)
            if push.returncode != 0:
                rb = subprocess.run(["git", "pull", "--rebase", "-X", "ours", "origin", branch], cwd=ROOT_DIR, check=False, capture_output=True, timeout=20)
                if rb.returncode == 0:
                    subprocess.run(["git", "push", "origin", f"HEAD:{branch}"], cwd=ROOT_DIR, check=False, capture_output=True, timeout=20)
                else:
                    subprocess.run(["git", "rebase", "--abort"], cwd=ROOT_DIR, check=False, capture_output=True)
        except Exception:
            try:
                subprocess.run(["git", "rebase", "--abort"], cwd=ROOT_DIR, check=False, capture_output=True)
            except Exception:
                pass

    def add_history(self, entry: dict[str, Any]) -> None:
        max_entries = int(self.config.get("max_history_entries", 500))
        self.history.insert(0, entry)
        self.history = self.history[:max_entries]
        write_json_atomic(HISTORY_PATH, self.history)

    def mark_uploaded(self, file_id: str, meta: dict[str, Any]) -> None:
        self.state["uploaded_files"][file_id] = meta
        write_json_atomic(STATE_PATH, self.state)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Drive -> YouTube (Unlisted) Uploader Agent")
    parser.add_argument("--dry-run", action="store_true", help="Do not upload or move files.")
    parser.add_argument("--trigger", default="manual", help="Trigger source (schedule/manual).")
    parser.add_argument(
        "--max-jitter-minutes",
        type=int,
        default=0,
        help="Random sleep before run (0..N minutes) for scheduled runs.",
    )
    parser.add_argument(
        "--channel-filter",
        default="all",
        help="Channel name or id to run, or 'all'.",
    )
    parser.add_argument(
        "--max-per-channel",
        type=int,
        default=1,
        help="Maximum videos to upload per channel in this single run.",
    )
    parser.add_argument(
        "--enforce-window",
        action="store_true",
        help="Skip run if current IST time is outside configured upload window.",
    )
    parser.add_argument(
        "--write-running-only",
        action="store_true",
        help="Only write initial RUNNING status.json and exit (for live tracking commit).",
    )
    parser.add_argument(
        "--live-push",
        action="store_true",
        help="Push status.json to Git after each major upload step for real-time dashboard updates.",
    )
    parser.add_argument(
        "--channel-gap-min",
        type=int,
        default=0,
        help="Minimum random delay (minutes) between consecutive channel uploads.",
    )
    parser.add_argument(
        "--channel-gap-max",
        type=int,
        default=0,
        help="Maximum random delay (minutes) between consecutive channel uploads.",
    )
    parser.add_argument(
        "--auto-fill",
        action="store_true",
        help="Allow scheduled auto-cron to fill remaining daily slots (up to --max-per-channel / daily_limit).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = read_json(CONFIG_PATH, {})
    tz = ZoneInfo(str(config.get("timezone", "Asia/Kolkata")))
    tracker = Tracker(tz, config, args.trigger)

    if args.write_running_only:
        tracker.log("START", f"GitHub Actions run started (trigger: {args.trigger}).")
        tracker.save_status("RUNNING", "Initializing runner & checking schedule window...")
        return 0

    start_h = int(config.get("window_start_hour_ist", 0))
    end_h = int(config.get("window_end_hour_ist", 6))
    upload_mode = str(config.get("upload_mode", "schedule")).lower()
    min_lead_minutes = int(config.get("min_schedule_lead_minutes", 20))
    min_cross_gap_minutes = int(config.get("min_cross_channel_gap_minutes", 12))
    raw_bands = config.get("schedule_bands_ist") or DEFAULT_SCHEDULE_BANDS_IST
    schedule_bands: list[tuple[str, str]] = [(str(b[0]), str(b[1])) for b in raw_bands]
    current = now_ist(tz)
    target_night_date = get_target_night_date(current, end_h, min_lead_minutes)
    target_night_str = target_night_date.isoformat()

    # Load all already-scheduled publishAt datetimes across ALL channels for target night
    all_scheduled_dts: list[datetime] = []
    for entry in get_scheduled_entries_for_night(tracker.history, target_night_str):
        iso_val = entry.get("scheduled_for_iso")
        if iso_val:
            try:
                all_scheduled_dts.append(datetime.fromisoformat(str(iso_val)))
            except Exception:
                pass

    # 1. Strict IST time window check (only for direct-upload mode, NOT native YouTube schedule mode)
    if upload_mode != "schedule" and args.enforce_window and not (start_h <= current.hour < end_h):
        msg = (
            f"Current time {fmt_ist(current)} is outside upload window "
            f"{start_h:02d}:00–{end_h:02d}:00 IST. Skipping Drive scan."
        )
        tracker.log("WINDOW_CHECK", msg, level="warn")
        tracker.save_status("SKIPPED_OUTSIDE_WINDOW", msg)
        return 0

    # 2. Random jitter delay for natural random timing inside 12 AM - 6 AM IST
    if args.max_jitter_minutes > 0 and not args.dry_run:
        # Never let jitter push us past end_h - 15 min
        deadline = current.replace(hour=end_h, minute=0, second=0, microsecond=0)
        if deadline <= current:
            deadline += timedelta(days=1)
        safe_remaining_sec = max(0, int((deadline - current).total_seconds()) - 900)
        max_sleep_sec = min(args.max_jitter_minutes * 60, safe_remaining_sec)
        if max_sleep_sec > 30:
            sleep_sec = random.randint(0, max_sleep_sec)
            target_time = fmt_ist(current + timedelta(seconds=sleep_sec))
            tracker.log(
                "JITTER_WAIT",
                f"Random delay selected: {sleep_sec // 60}m {sleep_sec % 60}s (will start at {target_time}).",
            )
            tracker.save_status("WAITING_JITTER", f"Waiting random delay until {target_time}")
            time.sleep(sleep_sec)

    # 3. Connect Google Drive
    tracker.log("DRIVE_AUTH", "Connecting to Google Drive API...")
    tracker.save_status("CHECKING_DRIVE", "Connecting to Google Drive...")
    try:
        drive = build_drive_service()
    except Exception as exc:
        err_msg = str(exc)
        tracker.log("DRIVE_AUTH", f"Drive authentication failed: {err_msg}", level="error")
        tracker.save_status("FAILED", "Google Drive authentication failed", last_error=err_msg)
        return 1 if not args.dry_run else 0

    uploaded_ids = set(tracker.state.get("uploaded_files", {}).keys())
    subfolder_name = str(config.get("uploaded_subfolder_name", "Uploaded")).strip() or "Uploaded"
    errors: list[str] = []
    uploads_done = 0

    channels = list(config.get("channels", []))
    if not args.dry_run and len(channels) > 1:
        random.shuffle(channels)
    active_processed = 0
    for ch in channels:
        ch_id = ch["id"]
        ch_name = ch["name"]
        if not ch.get("enabled", False):
            tracker.log("CHANNEL_SKIP", f"{ch_name} is disabled in config/channels.json.")
            continue
        if args.channel_filter != "all" and args.channel_filter not in {ch_id, ch_name}:
            continue

        # Human-like staggered gap between channels (never upload both channels at the same second)
        if (
            active_processed > 0
            and not args.dry_run
            and args.channel_gap_max > 0
        ):
            gap_min_sec = max(0, args.channel_gap_min * 60)
            gap_max_sec = max(gap_min_sec, args.channel_gap_max * 60)
            now_cur = now_ist(tz)
            deadline = now_cur.replace(hour=end_h, minute=0, second=0, microsecond=0)
            if deadline <= now_cur:
                deadline += timedelta(days=1)
            safe_left = max(0, int((deadline - now_cur).total_seconds()) - 600)
            effective_max = min(gap_max_sec, safe_left)
            if effective_max >= 60:
                effective_min = min(gap_min_sec, effective_max)
                gap_sec = random.randint(effective_min, effective_max)
                next_at = fmt_ist(now_cur + timedelta(seconds=gap_sec))
                tracker.log(
                    "HUMAN_GAP",
                    f"⏳ Human-like spacing: {ch_name} के लिए {gap_sec // 60}m {gap_sec % 60}s wait (starts at {next_at})।",
                )
                tracker.save_status(
                    "WAITING_CHANNEL_GAP",
                    f"⏳ Human-like wait before {ch_name} ({gap_sec // 60}m {gap_sec % 60}s → {next_at})",
                    active_channel=ch_name,
                    live_push=args.live_push,
                )
                time.sleep(gap_sec)

        folder_id = ch["drive_folder_id"]
        daily_limit = int(ch.get("daily_limit", 5))
        privacy_status = str(ch.get("privacy_status", config.get("default_privacy_status", "scheduled"))).lower()
        today_str = target_night_str if upload_mode == "schedule" else now_ist(tz).strftime("%Y-%m-%d")
        done_today = count_today_uploads(tracker.history, ch_id, today_str)

        # Used schedule bands for this channel on target night
        used_bands: set[int] = set()
        for prev_e in get_scheduled_entries_for_night(tracker.history, target_night_str, channel_id=ch_id):
            bi = prev_e.get("schedule_band_index")
            if isinstance(bi, int):
                used_bands.add(bi)

        tracker.log("SCAN_DRIVE", f"Scanning Drive folder for {ch_name} ({folder_id})...")
        tracker.save_status("CHECKING_DRIVE", f"Scanning Drive folder for {ch_name}", active_channel=ch_name)

        try:
            pending = list_pending_videos(drive, folder_id, uploaded_ids)
        except Exception as exc:
            err_msg = f"{ch_name}: Drive scan failed - {exc}"
            errors.append(err_msg)
            tracker.channels_status.setdefault(ch_id, {})["last_status"] = "error"
            tracker.channels_status[ch_id]["last_error"] = str(exc)
            tracker.log("SCAN_DRIVE", err_msg, level="error")
            continue

        tracker.channels_status.setdefault(ch_id, {})["pending_count"] = len(pending)
        tracker.log("SCAN_DRIVE", f"{ch_name}: {len(pending)} pending video(s) found | Uploaded today: {done_today}/{daily_limit}.")

        if done_today >= daily_limit:
            tracker.log("LIMIT_REACHED", f"{ch_name}: Daily schedule limit ({daily_limit}/{daily_limit}) full for night {today_str}.")
            tracker.channels_status[ch_id]["last_status"] = "daily_limit_reached"
            continue

        if not pending:
            tracker.log("ALERT_NO_VIDEO", f"⚠️ ALERT: {ch_name} के Drive folder में कोई video उपलब्ध नहीं है!", level="warn")
            tracker.channels_status[ch_id]["last_status"] = "no_pending_videos"
            tracker.save_status(
                "CHECK_NO_VIDEOS",
                f"⚠️ {ch_name}: Folder में कोई video उपलब्ध नहीं है",
                active_channel=ch_name,
                live_push=args.live_push,
            )
            continue

        remaining_quota = max(0, daily_limit - done_today)
        hard_per_run = daily_limit if args.auto_fill else int(config.get("max_per_run_per_channel", 1))
        per_run_cap = max(1, min(int(args.max_per_channel), hard_per_run, remaining_quota))
        cooldown_days = int(config.get("topic_cooldown_days", 30))
        sim_threshold = float(config.get("topic_similarity_threshold", 0.55))
        cross_channel_shield = bool(config.get("cross_channel_topic_shield", True))
        blocked_keywords = [str(x) for x in config.get("blocked_topic_keywords", [])]
        required_hashtag = str(config.get("required_title_hashtag", "#usa"))
        title_prefix = str(config.get("title_prefix", ""))
        append_shorts = bool(config.get("append_shorts_hashtag", False))
        use_emoji = bool(config.get("use_title_emoji", False))
        extra_generic = {str(w).strip().lower() for w in config.get("extra_generic_topic_words", []) if str(w).strip()}

        # Shuffle ALL pending videos & filter out policy-risky + duplicate topics BEFORE uploading!
        candidate_pool = list(pending)
        random.shuffle(candidate_pool)
        chosen_files: list[dict[str, Any]] = []
        now_check = now_ist(tz)

        for cand in candidate_pool:
            if len(chosen_files) >= per_run_cap:
                break
            c_title = sanitize_title(
                cand["name"],
                append_shorts=append_shorts,
                title_prefix=title_prefix,
                required_hashtag=required_hashtag,
                use_emoji=use_emoji,
            )
            c_desc = build_description(c_title, config)

            bad_kw = find_blocked_policy_keyword(f"{cand['name']} {c_title}", blocked_keywords)
            if bad_kw:
                msg = (
                    f"{ch_name}: '{cand['name']}' BLOCK की गई (Policy Shield keyword: '{bad_kw}') — "
                    f"Community Guidelines / Child Safety risk से बचने के लिए upload रोका गया!"
                )
                tracker.log("POLICY_BLOCK", f"🛑 {msg}", level="error")
                tracker.extra_alerts.append(
                    {
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "level": "error",
                        "code": "POLICY_RISK_BLOCKED",
                        "message": msg,
                        "drive_folder_url": ch.get("drive_folder_url", ""),
                    }
                )
                continue

            dup = find_duplicate_topic(
                candidate_title=c_title,
                candidate_desc=c_desc,
                history=tracker.history,
                channel_id=ch_id,
                current_dt=now_check,
                cooldown_days=cooldown_days,
                similarity_threshold=sim_threshold,
                extra_generic=extra_generic,
                cross_channel=cross_channel_shield,
            )
            if dup:
                msg = (
                    f"{ch_name}: '{cand['name']}' SKIP की गई (Duplicate Topic: {dup['reason']}) — "
                    f"पहले से '{dup['matched_title']}' ({dup['matched_date']}) मौजूद है!"
                )
                tracker.log("SKIP_DUPLICATE", f"🛡️ {msg}", level="warn")
                skip_info = {
                    "channel_id": ch_id,
                    "channel_name": ch_name,
                    "file_name": cand["name"],
                    "candidate_title": c_title,
                    "reason": dup["reason"],
                    "similarity": dup["similarity"],
                    "matched_title": dup["matched_title"],
                    "matched_date": dup["matched_date"],
                    "matched_url": dup["matched_url"],
                }
                tracker.duplicate_skips.append(skip_info)
                tracker.extra_alerts.append(
                    {
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "level": "warning",
                        "code": "DUPLICATE_TOPIC_SKIPPED",
                        "message": msg,
                        "drive_folder_url": ch.get("drive_folder_url", ""),
                    }
                )
                continue
            chosen_files.append(cand)

        if not chosen_files:
            tracker.log("NO_UNIQUE_VIDEOS", f"{ch_name}: कोई unique (non-duplicate) video उपलब्ध नहीं है — duplicate videos skip की गईं।", level="warn")
            tracker.channels_status[ch_id]["last_status"] = "all_duplicates_skipped"
            continue

        if args.dry_run:
            names = ", ".join(f["name"] for f in chosen_files)
            mode_label = f"schedule for night {target_night_str}" if upload_mode == "schedule" else f"upload as '{privacy_status}'"
            tracker.log("DRY_RUN", f"{ch_name}: Would {mode_label} ({len(chosen_files)} unique video): {names}")
            tracker.channels_status[ch_id]["last_status"] = "dry_run_ok"
            continue

        # Connect YouTube only for this channel
        tracker.log("YT_AUTH", f"{ch_name}: YouTube API से connect हो रहा है...")
        try:
            youtube = build_youtube_service(ch["youtube_refresh_token_env"])
            tracker.log("YT_AUTH", f"{ch_name}: YouTube connection ready ✅")
        except Exception as exc:
            err_msg = f"{ch_name}: YouTube auth failed - {exc}"
            errors.append(err_msg)
            tracker.channels_status[ch_id]["last_status"] = "error"
            tracker.channels_status[ch_id]["last_error"] = str(exc)
            tracker.log("YT_AUTH", err_msg, level="error")
            tracker.add_history(
                {
                    "timestamp_iso": iso_ist(now_ist(tz)),
                    "time_ist": fmt_ist(now_ist(tz)),
                    "date_ist": today_str,
                    "channel_id": ch_id,
                    "channel_name": ch_name,
                    "drive_file_id": "",
                    "drive_file_name": "",
                    "title": "",
                    "size_mb": 0,
                    "privacy_status": privacy_status,
                    "youtube_id": "",
                    "youtube_url": "",
                    "moved_to_uploaded": False,
                    "duration_sec": 0,
                    "trigger": args.trigger,
                    "status": "failed",
                    "error": f"YouTube auth failed: {exc}",
                }
            )
            continue

        uploaded_folder_id: str | None = None
        for file_meta in chosen_files:
            file_id = file_meta["id"]
            file_name = file_meta["name"]
            size_bytes = int(file_meta.get("size") or 0)
            size_mb = round(size_bytes / (1024 * 1024), 2) if size_bytes else 0.0
            title = sanitize_title(
                file_name,
                append_shorts=append_shorts,
                title_prefix=title_prefix,
                required_hashtag=required_hashtag,
                use_emoji=use_emoji,
            )
            description = build_description(title, config)
            tags = build_tags(title, config)
            category_id = str(config.get("default_category_id", "22"))
            made_for_kids = bool(config.get("made_for_kids", False))
            t0 = time.monotonic()

            # Allocate a unique random human-like slot inside 12 AM - 6 AM IST (for native YouTube scheduling)
            publish_at_utc: str | None = None
            scheduled_dt_ist: datetime | None = None
            picked_band_idx: int | None = None
            if upload_mode == "schedule":
                slot = pick_unique_schedule_slot_ist(
                    current=now_ist(tz),
                    target_date=target_night_date,
                    bands=schedule_bands,
                    used_band_indices=used_bands,
                    all_scheduled_dts=all_scheduled_dts,
                    min_lead_minutes=min_lead_minutes,
                    min_gap_minutes=min_cross_gap_minutes,
                )
                if slot is None:
                    tracker.log(
                        "SCHEDULE_FULL",
                        f"{ch_name}: Night {target_night_str} के लिए कोई खाली future slot नहीं बचा — रुक रहे हैं।",
                        level="warn",
                    )
                    break
                picked_band_idx, scheduled_dt_ist = slot
                publish_at_utc = scheduled_dt_ist.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            try:
                with tempfile.TemporaryDirectory(prefix="yt_up_") as tmpdir:
                    suffix = Path(file_name).suffix or ".mp4"
                    local_path = Path(tmpdir) / f"video{suffix}"

                    tracker.log("PICK_VIDEO", f"🎲 {ch_name}: Random video चुनी गई → '{file_name}' ({size_mb} MB)")
                    tracker.log("PREPARE_TITLE", f"✍️ Clean Title (#usa, no spam/emoji) → \"{title}\" ({len(title)} chars)")
                    tracker.log("PREPARE_DESC", f"📝 Clean Description (सिर्फ hashtags) → \"{description}\"")
                    if scheduled_dt_ist:
                        tracker.log("PICK_SLOT", f"⏰ YouTube Schedule Time तय हुआ → {fmt_ist(scheduled_dt_ist)} (UTC: {publish_at_utc})")
                    tracker.log("META_AUDIT", f"🏷️ Backend Tags ({len(tags)}) → {', '.join(tags)} | Mode: {'SCHEDULE' if publish_at_utc else privacy_status}")
                    tracker.log("DOWNLOAD", f"⬇️ Google Drive से '{file_name}' ({size_mb} MB) download शुरू...")
                    tracker.save_status(
                        "DOWNLOADING",
                        f"⬇️ {ch_name}: Downloading '{file_name}' → Title: \"{title}\"",
                        active_channel=ch_name,
                        active_video=file_name,
                        live_push=args.live_push,
                    )
                    download_drive_file(drive, file_id, local_path)
                    tracker.log("DOWNLOAD_DONE", f"✅ Download पूरा हुआ: '{file_name}'")

                    upload_action_label = (
                        f"YouTube Schedule ({fmt_ist(scheduled_dt_ist)})"
                        if scheduled_dt_ist
                        else f"YouTube '{privacy_status}'"
                    )
                    tracker.log("UPLOAD", f"📤 {ch_name}: {upload_action_label} upload शुरू...")
                    tracker.save_status(
                        "UPLOADING",
                        f"📤 {ch_name}: Uploading \"{title}\" → {upload_action_label}",
                        active_channel=ch_name,
                        active_video=title,
                        live_push=args.live_push,
                    )
                    yt_resp = upload_video_to_youtube(
                        youtube=youtube,
                        video_path=local_path,
                        title=title,
                        description=description,
                        privacy_status=privacy_status,
                        tags=tags,
                        category_id=category_id,
                        made_for_kids=made_for_kids,
                        publish_at_utc=publish_at_utc,
                    )

                yt_id = yt_resp.get("id", "")
                yt_url = f"https://www.youtube.com/watch?v={yt_id}" if yt_id else ""
                resp_status = yt_resp.get("status", {})
                actual_privacy = resp_status.get("privacyStatus", privacy_status)
                returned_publish_at = resp_status.get("publishAt", publish_at_utc or "")
                is_scheduled_ok = bool(publish_at_utc and returned_publish_at)
                if publish_at_utc:
                    tracker.log(
                        "UPLOAD_DONE",
                        f"✅ YouTube पर SCHEDULE हो गया! {yt_url} → Live होगा: {fmt_ist(scheduled_dt_ist)} (publishAt: {returned_publish_at or 'MISSING!'})",
                        level="info" if is_scheduled_ok else "warn",
                    )
                    if not is_scheduled_ok:
                        tracker.log(
                            "SCHEDULE_WARN",
                            "⚠️ YouTube response में publishAt वापस नहीं आया — कृपया YouTube Studio में जांच करें।",
                            level="warn",
                        )
                    else:
                        if picked_band_idx is not None:
                            used_bands.add(picked_band_idx)
                        if scheduled_dt_ist is not None:
                            all_scheduled_dts.append(scheduled_dt_ist)
                else:
                    tracker.log("UPLOAD_DONE", f"✅ Upload सफल! {yt_url} (privacy: {actual_privacy})")
                    if privacy_status == "public" and actual_privacy != "public":
                        tracker.log(
                            "PRIVACY_WARN",
                            f"⚠️ YouTube ने privacy को '{actual_privacy}' पर रख दिया (requested: 'public') — Google Cloud API Audit या Channel restriction check करें।",
                            level="warn",
                        )

                # Mark uploaded immediately in state.json to guarantee no duplicates
                finish_dt = now_ist(tz)
                tracker.mark_uploaded(
                    file_id,
                    {
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "file_name": file_name,
                        "youtube_id": yt_id,
                        "youtube_url": yt_url,
                        "privacy_status": "scheduled" if is_scheduled_ok else actual_privacy,
                        "scheduled_for_ist": fmt_ist(scheduled_dt_ist) if scheduled_dt_ist else "",
                        "uploaded_at_ist": fmt_ist(finish_dt),
                    },
                )
                uploaded_ids.add(file_id)

                # Move file to 'Uploaded' subfolder inside channel folder
                moved = False
                move_error = ""
                try:
                    tracker.log("MOVE_FILE", f"📁 '{file_name}' को Drive के '{subfolder_name}/' folder में move कर रहा है...")
                    tracker.save_status(
                        "MOVING_FILE",
                        f"📁 Moving '{file_name}' → '{subfolder_name}/'...",
                        active_channel=ch_name,
                        active_video=file_name,
                        live_push=args.live_push,
                    )
                    if uploaded_folder_id is None:
                        uploaded_folder_id = get_or_create_uploaded_folder(drive, folder_id, subfolder_name)
                    move_file_to_folder(drive, file_id, folder_id, uploaded_folder_id)
                    moved = True
                    tracker.channels_status[ch_id]["pending_count"] = max(
                        0, int(tracker.channels_status[ch_id].get("pending_count", 1)) - 1
                    )
                    tracker.log("MOVE_DONE", f"✅ '{file_name}' → '{subfolder_name}/' move हो गई!")
                except Exception as move_exc:
                    move_error = str(move_exc)
                    tracker.log("MOVE_FILE", f"{ch_name}: Move warning (state.json still protects against duplicates): {move_error}", level="warn")

                duration_sec = round(time.monotonic() - t0, 1)
                entry_status = "scheduled" if publish_at_utc else "uploaded"
                tracker.add_history(
                    {
                        "timestamp_iso": iso_ist(finish_dt),
                        "time_ist": fmt_ist(finish_dt),
                        "date_ist": finish_dt.strftime("%Y-%m-%d"),
                        "schedule_night_ist": target_night_str if publish_at_utc else finish_dt.strftime("%Y-%m-%d"),
                        "schedule_band_index": picked_band_idx,
                        "scheduled_for_ist": fmt_ist(scheduled_dt_ist) if scheduled_dt_ist else "",
                        "scheduled_for_iso": iso_ist(scheduled_dt_ist) if scheduled_dt_ist else "",
                        "publish_at_utc": returned_publish_at,
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "drive_file_id": file_id,
                        "drive_file_name": file_name,
                        "title": title,
                        "description": description,
                        "topic_tokens": sorted(extract_topic_tokens(title, extra_generic)),
                        "size_mb": size_mb,
                        "privacy_status": "scheduled" if publish_at_utc else actual_privacy,
                        "youtube_id": yt_id,
                        "youtube_url": yt_url,
                        "moved_to_uploaded": moved,
                        "duration_sec": duration_sec,
                        "trigger": args.trigger,
                        "status": entry_status,
                        "error": f"Move warning: {move_error}" if move_error else "",
                    }
                )
                tracker.channels_status[ch_id].update(
                    {
                        "last_video_title": title,
                        "last_youtube_url": yt_url,
                        "last_uploaded_at_ist": fmt_ist(scheduled_dt_ist) if scheduled_dt_ist else fmt_ist(finish_dt),
                        "last_status": entry_status,
                        "last_error": "",
                    }
                )
                uploads_done += 1
                active_processed += 1

            except Exception as exc:
                err_msg = f"{ch_name}: Failed uploading '{file_name}' - {exc}"
                errors.append(err_msg)
                fail_dt = now_ist(tz)
                tracker.log("UPLOAD_ERROR", err_msg, level="error")
                tracker.channels_status[ch_id]["last_status"] = "error"
                tracker.channels_status[ch_id]["last_error"] = str(exc)
                tracker.add_history(
                    {
                        "timestamp_iso": iso_ist(fail_dt),
                        "time_ist": fmt_ist(fail_dt),
                        "date_ist": fail_dt.strftime("%Y-%m-%d"),
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "drive_file_id": file_id,
                        "drive_file_name": file_name,
                        "title": title,
                        "description": description,
                        "topic_tokens": sorted(extract_topic_tokens(title, extra_generic)),
                        "size_mb": size_mb,
                        "privacy_status": privacy_status,
                        "youtube_id": "",
                        "youtube_url": "",
                        "moved_to_uploaded": False,
                        "duration_sec": round(time.monotonic() - t0, 1),
                        "trigger": args.trigger,
                        "status": "failed",
                        "error": str(exc),
                    }
                )

    if errors and uploads_done > 0:
        tracker.save_status(
            "PARTIAL_ERROR",
            f"Completed {uploads_done} upload(s) with {len(errors)} error(s).",
            last_error=" | ".join(errors),
        )
        return 1
    if errors:
        tracker.save_status(
            "FAILED",
            f"Run finished with {len(errors)} error(s).",
            last_error=" | ".join(errors),
        )
        return 1

    final_state = "DRY_RUN_OK" if args.dry_run else "COMPLETED"
    if args.dry_run:
        final_msg = "Dry run complete — Drive scan OK."
    elif upload_mode == "schedule":
        final_msg = f"Run complete — {uploads_done} video(s) scheduled on YouTube for night {target_night_str} ({start_h:02d}:00–{end_h:02d}:00 IST)."
    else:
        final_msg = f"Run complete — {uploads_done} video(s) uploaded."
    tracker.log("DONE", final_msg)
    tracker.save_status(final_state, final_msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
