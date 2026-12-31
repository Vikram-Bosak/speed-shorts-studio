"""Upload rendered Shorts MP4 files to Google Drive via Drive API v3 (OAuth2, pure stdlib).

Supports:
- Resumable upload for large MP4 files (works on free personal Gmail Google Drive quota).
- Full Google Drive folder URL or raw Folder ID extraction.
- Optional --skip-if-unconfigured so generation workflows never fail before Drive is linked.
- Updating output/result.json with each clip's drive_file_id and drive_url.
- --test-only check to verify OAuth refresh token and target folder access without uploading.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB chunks for reliable resumable uploads


def extract_folder_id(raw: str) -> str:
    """Accept either a full Google Drive folder URL or a raw folder ID."""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"/folders/([a-zA-Z0-9_-]{10,})", s)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]{10,})", s)
    if m:
        return m.group(1)
    return s if re.fullmatch(r"[a-zA-Z0-9_-]{10,}", s) else ""


def extract_file_id(raw: str) -> str:
    """Accept either a full Google Drive file URL or a raw file ID."""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"/file/d/([a-zA-Z0-9_-]{10,})", s)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]{10,})", s)
    if m:
        return m.group(1)
    return s if re.fullmatch(r"[a-zA-Z0-9_-]{10,}", s) else ""


def trash_drive_file(access_token: str, file_id: str) -> dict:
    """Move a Google Drive file to Trash so it disappears from the folder and won't upload to YouTube."""
    fid = extract_file_id(file_id)
    if not fid:
        raise ValueError(f"Invalid Google Drive file ID: {file_id}")
    url = (
        f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid)}"
        "?supportsAllDrives=true&fields=id,name,trashed"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps({"trashed": True}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="PATCH",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"id": fid, "name": "", "trashed": True, "already_gone": True}
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Drive trash failed for {fid} (HTTP {exc.code}): {err_body}") from exc


def find_drive_files_by_name(access_token: str, filename: str, folder_id: str = "") -> list[dict]:
    """Find non-trashed Drive files matching filename (optionally scoped to folder_id)."""
    clean_name = (filename or "").strip()
    if not clean_name:
        return []
    safe_name = clean_name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name='{safe_name}' and trashed=false"
    if folder_id:
        safe_folder = folder_id.replace("\\", "\\\\").replace("'", "\\'")
        q += f" and '{safe_folder}' in parents"
    search_url = (
        "https://www.googleapis.com/drive/v3/files?"
        + urllib.parse.urlencode(
            {
                "q": q,
                "fields": "files(id,name,webViewLink,trashed)",
                "pageSize": "20",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
        )
    )
    req = urllib.request.Request(search_url, headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8")).get("files", [])
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Drive search failed for '{clean_name}' (HTTP {exc.code}): {err_body}") from exc


def get_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    """Exchange a long-lived OAuth2 refresh token for a short-lived Drive access token."""
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Google OAuth token exchange failed (HTTP {exc.code}): {err_body}") from exc
    token = data.get("access_token")
    if not token:
        raise RuntimeError("Google OAuth response did not include an access_token.")
    return str(token)


def verify_folder_access(access_token: str, folder_id: str) -> dict:
    """Confirm Drive credentials work and return target folder metadata (if folder_id provided)."""
    if folder_id:
        url = (
            f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(folder_id)}"
            "?fields=id,name,mimeType,webViewLink&supportsAllDrives=true"
        )
    else:
        url = "https://www.googleapis.com/drive/v3/about?fields=user(emailAddress,displayName)"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Google Drive check failed (HTTP {exc.code}): {err_body}") from exc
    if folder_id and data.get("mimeType") != "application/vnd.google-apps.folder":
        raise RuntimeError(f"Target ID '{folder_id}' is not a Google Drive folder.")
    return data


def ensure_drive_folder(access_token: str, folder_name: str, parent_id: str = "") -> dict:
    """Find an existing non-trashed Drive folder by name, or create a new dedicated one."""
    safe_name = folder_name.replace("'", "\\'")
    q = f"mimeType='application/vnd.google-apps.folder' and name='{safe_name}' and trashed=false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    search_url = (
        "https://www.googleapis.com/drive/v3/files?"
        + urllib.parse.urlencode(
            {
                "q": q,
                "fields": "files(id,name,webViewLink)",
                "pageSize": "5",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
        )
    )
    req = urllib.request.Request(search_url, headers={"Authorization": f"Bearer {access_token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        files = json.loads(resp.read().decode("utf-8")).get("files", [])
    if files:
        f = files[0]
        if f.get("id") and not f.get("webViewLink"):
            f["webViewLink"] = f"https://drive.google.com/drive/folders/{f['id']}"
        return f

    meta: dict[str, object] = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if parent_id:
        meta["parents"] = [parent_id]
    create_req = urllib.request.Request(
        "https://www.googleapis.com/drive/v3/files?fields=id,name,webViewLink&supportsAllDrives=true",
        data=json.dumps(meta).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(create_req, timeout=30) as resp:
        f = json.loads(resp.read().decode("utf-8"))
    if f.get("id") and not f.get("webViewLink"):
        f["webViewLink"] = f"https://drive.google.com/drive/folders/{f['id']}"
    return f


def _start_resumable_session(
    access_token: str,
    remote_name: str,
    file_size: int,
    folder_id: str = "",
) -> str:
    meta: dict[str, object] = {"name": remote_name}
    if folder_id:
        meta["parents"] = [folder_id]
    payload = json.dumps(meta).encode("utf-8")
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files"
        "?uploadType=resumable&fields=id,name,webViewLink,webContentLink&supportsAllDrives=true",
        data=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(file_size),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            location = resp.headers.get("Location")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Drive resumable init failed (HTTP {exc.code}): {err_body}") from exc
    if not location:
        raise RuntimeError("Drive resumable upload response missing Location header.")
    return location


def upload_video_resumable(
    access_token: str,
    file_path: Path,
    folder_id: str = "",
    remote_name: str = "",
) -> dict:
    """Upload a single MP4 to Google Drive via resumable upload and return file metadata."""
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    file_size = file_path.stat().st_size
    if file_size <= 0:
        raise RuntimeError(f"Cannot upload empty file: {file_path}")
    name = remote_name or file_path.name
    upload_url = _start_resumable_session(access_token, name, file_size, folder_id=folder_id)

    with file_path.open("rb") as fh:
        offset = 0
        while offset < file_size:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            end = offset + len(chunk) - 1
            req = urllib.request.Request(
                upload_url,
                data=chunk,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{file_size}",
                },
                method="PUT",
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    if resp.status in (200, 201):
                        result = json.loads(resp.read().decode("utf-8"))
                        fid = result.get("id", "")
                        if fid and not result.get("webViewLink"):
                            result["webViewLink"] = f"https://drive.google.com/file/d/{fid}/view"
                        return result
            except urllib.error.HTTPError as exc:
                if exc.code == 308:
                    range_hdr = exc.headers.get("Range") or ""
                    m = re.search(r"bytes=0-(\d+)", range_hdr)
                    offset = (int(m.group(1)) + 1) if m else (end + 1)
                    continue
                err_body = exc.read().decode("utf-8", errors="ignore")[:240]
                raise RuntimeError(
                    f"Drive upload failed for {name} (HTTP {exc.code}): {err_body}"
                ) from exc
            offset = end + 1

    raise RuntimeError(f"Drive upload ended unexpectedly without final response for {name}")


def update_result_json_with_drive_links(
    result_json_path: Path,
    uploaded: list[dict],
    folder_id: str = "",
) -> None:
    """Attach drive_file_id, drive_url, and folder link onto matching clips in result.json."""
    if not result_json_path.exists() or not uploaded:
        return
    data = json.loads(result_json_path.read_text(encoding="utf-8"))
    by_name = {u["filename"]: u for u in uploaded}
    for c in data.get("clips", []):
        hit = by_name.get(c.get("filename", ""))
        if hit:
            c["drive_file_id"] = hit["id"]
            c["drive_url"] = hit["webViewLink"]
    data["drive_links"] = {u["filename"]: u["webViewLink"] for u in uploaded}
    if folder_id:
        data["drive_folder_id"] = folder_id
        data["drive_folder_url"] = f"https://drive.google.com/drive/folders/{folder_id}"
    result_json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload Shorts MP4 files to Google Drive")
    parser.add_argument("files", nargs="*", help="MP4 file path(s) to upload")
    parser.add_argument("--folder-id", default="", help="Google Drive folder URL or ID override")
    parser.add_argument("--result-json", type=Path, default=None, help="Optional result.json to annotate")
    parser.add_argument("--out-json", type=Path, default=None, help="Optional path to write uploaded links JSON")
    parser.add_argument(
        "--skip-if-unconfigured",
        action="store_true",
        help="Exit 0 quietly when Google Drive OAuth secrets are not configured",
    )
    parser.add_argument(
        "--test-only",
        action="store_true",
        help="Verify OAuth credentials & target folder access without uploading files",
    )
    parser.add_argument(
        "--ensure-folder",
        default="",
        help="Find or create a dedicated Google Drive folder by name and print its ID/link",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="Move matching clip(s) to Google Drive Trash so they won't be uploaded to YouTube",
    )
    parser.add_argument(
        "--drive-file-id",
        default="",
        help="Optional Google Drive file ID or URL to trash directly when using --delete",
    )
    parser.add_argument(
        "--filename",
        default="",
        help="Filename to search & trash inside the Drive folder when using --delete",
    )
    args = parser.parse_args()

    client_id = os.environ.get("GDRIVE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GDRIVE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("GDRIVE_REFRESH_TOKEN", "").strip()
    raw_folder = (args.folder_id or os.environ.get("GDRIVE_FOLDER_ID", "")).strip()
    folder_id = extract_folder_id(raw_folder)

    if not (client_id and client_secret and refresh_token):
        msg = "Google Drive OAuth secrets (GDRIVE_CLIENT_ID / GDRIVE_CLIENT_SECRET / GDRIVE_REFRESH_TOKEN) not configured."
        if args.skip_if_unconfigured and not args.test_only:
            print(f"[gdrive] Skipped: {msg}")
            return
        print(f"[gdrive] ERROR: {msg}", file=sys.stderr)
        raise SystemExit(1)

    access_token = get_access_token(client_id, client_secret, refresh_token)

    if args.delete:
        targets: list[str] = []
        direct_id = extract_file_id(args.drive_file_id)
        if direct_id:
            targets.append(direct_id)
        target_name = (args.filename or "").strip()
        if target_name:
            matches = find_drive_files_by_name(access_token, target_name, folder_id=folder_id)
            for item in matches:
                fid = str(item.get("id") or "").strip()
                if fid and fid not in targets:
                    targets.append(fid)

        deleted: list[dict] = []
        if not targets:
            print(f"[gdrive] No active Drive file found for '{target_name or direct_id}' (already deleted or not uploaded).")
        for fid in targets:
            res = trash_drive_file(access_token, fid)
            deleted.append(res)
            status = "already gone" if res.get("already_gone") else "moved to Trash"
            print(f"[gdrive] Deleted {res.get('name') or target_name or fid} ({fid}) -> {status}")

        if args.out_json:
            args.out_json.parent.mkdir(parents=True, exist_ok=True)
            args.out_json.write_text(json.dumps(deleted, indent=2), encoding="utf-8")
        return

    if args.ensure_folder:
        folder = ensure_drive_folder(access_token, args.ensure_folder.strip(), parent_id=folder_id)
        print(json.dumps(folder, indent=2))
        return

    if args.test_only:
        info = verify_folder_access(access_token, folder_id)
        if folder_id:
            print(f"[gdrive] OK! Folder access verified: {info.get('name')} ({folder_id})")
        else:
            user = info.get("user", {})
            print(f"[gdrive] OK! Connected to Google Drive as {user.get('displayName') or user.get('emailAddress') or 'user'} (root folder)")
        return

    paths = [Path(f) for f in args.files if Path(f).exists()]
    if not paths:
        print("[gdrive] No existing MP4 files provided to upload.")
        if args.skip_if_unconfigured:
            return
        raise SystemExit(1)

    uploaded: list[dict] = []
    for p in paths:
        print(f"[gdrive] Uploading {p.name} ({p.stat().st_size / (1024 * 1024):.1f} MB)...")
        meta = upload_video_resumable(access_token, p, folder_id=folder_id)
        item = {
            "filename": p.name,
            "id": meta.get("id", ""),
            "name": meta.get("name", p.name),
            "webViewLink": meta.get("webViewLink", ""),
        }
        uploaded.append(item)
        print(f"[gdrive] Uploaded {p.name} -> {item['webViewLink']}")

    if args.result_json:
        update_result_json_with_drive_links(args.result_json, uploaded, folder_id=folder_id)

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(uploaded, indent=2), encoding="utf-8")

    print(f"[gdrive] Done: {len(uploaded)} file(s) uploaded to Google Drive.")


if __name__ == "__main__":
    main()
