import json
import os
import time
from datetime import datetime
from getpass import getpass
from pathlib import Path
from typing import List, Set, Tuple

from dotenv import load_dotenv
import instaloader
import requests
from instaloader.exceptions import (
    ConnectionException,
    QueryReturnedBadRequestException,
    TwoFactorAuthRequiredException,
)


def try_cookie_login(loader: instaloader.Instaloader, username: str) -> bool:
    sessionid = os.getenv("IG_SESSIONID")
    csrftoken = os.getenv("IG_CSRFTOKEN")
    ds_user_id = os.getenv("IG_DS_USER_ID")
    mid = os.getenv("IG_MID")
    rur = os.getenv("IG_RUR")

    if not (sessionid and csrftoken and ds_user_id):
        return False

    sessiondata = {
        "sessionid": sessionid,
        "csrftoken": csrftoken,
        "ds_user_id": ds_user_id,
    }
    if mid:
        sessiondata["mid"] = mid
    if rur:
        sessiondata["rur"] = rur

    loader.context.load_session(username, sessiondata)
    if loader.test_login() != username:
        raise ConnectionException(
            "Cookie login failed. Make sure the cookie values are current and from the same account."
        )
    return True


def normalize_path_string(value: str) -> str:
    return (
        value.replace("\uff1a", ":")
        .replace("\ufe68", "\\")
        .replace("\u2215", "/")
    )


def resolve_target_dir(repo_root: Path, raw_value: str) -> Path:
    normalized = normalize_path_string(raw_value)
    path = Path(normalized)
    if path.is_absolute():
        return path
    return repo_root / path


def load_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(
            f"Missing {config_path}. Copy config.example.json to config.json and edit it."
        )
    with config_path.open("r", encoding="ascii") as f:
        return json.load(f)


def notion_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28",
    }


def load_notion_post_ids(notion_token: str, notion_database_id: str, property_name: str = "id") -> Set[str]:
    ids: Set[str] = set()
    url = f"https://api.notion.com/v1/databases/{notion_database_id}/query"
    start_cursor = None
    page_index = 0
    while True:
        page_index += 1
        payload = {"page_size": 100}
        if start_cursor:
            payload["start_cursor"] = start_cursor
        response = requests.post(
            url,
            headers=notion_headers(notion_token),
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        for page in data.get("results", []):
            prop = page.get("properties", {}).get(property_name, {})
            if prop.get("type") != "rich_text":
                continue
            rich_text = prop.get("rich_text", [])
            value = "".join(item.get("plain_text", "") for item in rich_text).strip()
            if value:
                ids.add(value)
        print(f"[Notion] page {page_index}: loaded {len(ids)} ids total")
        if not data.get("has_more"):
            break
        start_cursor = data.get("next_cursor")
    return ids


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    config_path = repo_root / "config.json"

    load_dotenv(repo_root / ".env")
    config = load_config(config_path)

    username = config.get("username", "").strip()
    if not username:
        raise ValueError("config.json: 'username' is required.")

    target_dir = resolve_target_dir(repo_root, config.get("target_dir", "downloads/saved"))
    target_dir_str = target_dir
    download_videos = bool(config.get("download_videos", True))
    download_thumbnails = bool(config.get("download_thumbnails", False))
    download_comments = bool(config.get("download_comments", False))
    iphone_support = bool(config.get("iphone_support", False))
    max_count = int(config.get("max_count", 0) or 0)
    sleep_seconds = float(config.get("sleep_seconds", 0) or 0)
    ig_scan_limit = int(config.get("ig_scan_limit", 0) or 0)
    skip_if_in_notion = bool(config.get("skip_if_in_notion", True))
    notion_database_id = str(
        config.get("notion_database_id") or os.getenv("NOTION_IG_DATABASE_ID", "")
    ).strip()
    notion_token = os.getenv("NOTION_TOKEN", "").strip()

    session_dir = repo_root / ".instaloader"
    session_dir.mkdir(exist_ok=True)
    session_file = session_dir / f"session-{username}"

    loader = instaloader.Instaloader(
        download_videos=download_videos,
        download_video_thumbnails=download_thumbnails,
        download_comments=download_comments,
        iphone_support=iphone_support,
        save_metadata=True,
        compress_json=False,
    )

    # Prefer existing session; then cookie login; then password login.
    if session_file.exists():
        loader.load_session_from_file(username, filename=str(session_file))
    else:
        if not try_cookie_login(loader, username):
            password = os.getenv("IG_PASSWORD")
            if not password:
                password = getpass("Instagram password (won't echo): ")
            try:
                loader.login(username, password)
            except TwoFactorAuthRequiredException:
                code = getpass("2FA code: ")
                loader.two_factor_login(code)
            except ConnectionException as exc:
                raise ConnectionException(
                    "Login failed. Try logging in via browser first, then retry. "
                    "If you changed password or enabled 2FA, delete .instaloader and re-run."
                ) from exc
        loader.save_session_to_file(filename=str(session_file))

    # Avoid an extra i.instagram.com metadata call from Profile.from_username().
    profile = instaloader.Profile.own_profile(loader.context)
    notion_post_ids: Set[str] = set()
    notion_ids_loaded = False
    if skip_if_in_notion:
        if notion_token and notion_database_id:
            try:
                notion_post_ids = load_notion_post_ids(notion_token, notion_database_id, "id")
                notion_ids_loaded = True
                print(f"Loaded {len(notion_post_ids)} post ids from Notion.")
            except requests.RequestException as exc:
                print(f"Warning: failed to load Notion ids; continuing without Notion skip. ({exc})")
        else:
            print("Warning: NOTION_TOKEN or notion_database_id missing; continuing without Notion skip.")

    candidates: List[Tuple[int, str, instaloader.Post]] = []
    print("[IG] scanning saved posts...")
    for index, post in enumerate(profile.get_saved_posts(), start=1):
        candidates.append((index, str(post.mediaid), post))
        if index % 50 == 0:
            print(f"[IG] scanned {index} saved posts...")
        if ig_scan_limit and index >= ig_scan_limit:
            print(f"[IG] reached scan limit ({ig_scan_limit}), stopping scan.")
            break
    print(f"[IG] scan complete: {len(candidates)} saved posts found")

    ig_ids = {post_id for _, post_id, _ in candidates}
    missing_ids = sorted(ig_ids - notion_post_ids) if notion_ids_loaded else sorted(ig_ids)
    existing_ids = sorted(ig_ids & notion_post_ids) if notion_ids_loaded else []

    diff_path = repo_root / "ig_notion_id_diff.json"
    diff_payload = {
        "generated_at_utc": datetime.utcnow().isoformat() + "Z",
        "ig_candidate_count": len(candidates),
        "notion_id_count": len(notion_post_ids),
        "missing_in_notion_count": len(missing_ids),
        "existing_in_notion_count": len(existing_ids),
        "missing_in_notion_ids": missing_ids,
        "existing_in_notion_ids": existing_ids,
    }
    diff_path.write_text(json.dumps(diff_payload, ensure_ascii=True, indent=2), encoding="utf-8")
    print(f"IG vs Notion diff saved to {diff_path}")
    print(
        f"Candidate IG posts={len(candidates)}, "
        f"missing in Notion={len(missing_ids)}, existing in Notion={len(existing_ids)}"
    )

    missing_id_set = set(missing_ids)
    pending_posts = [(i, pid, p) for i, pid, p in candidates if pid in missing_id_set]
    print(f"[Download] pending posts to download: {len(pending_posts)}")

    count = 0
    checked = len(candidates)
    total_pending = len(pending_posts)
    for pos, (index, post_id, post) in enumerate(pending_posts, start=1):
        print(f"[Download] {pos}/{total_pending} index={index} post_id={post_id}")

        try:
            loader.download_post(post, target=target_dir_str)
        except ConnectionException as exc:
            # Instagram often returns transient "fail" from i.instagram.com comments endpoint.
            if (
                download_comments
                and "/comments/" in str(exc)
                and "i.instagram.com" in str(exc)
            ):
                print(f"Warning: comments endpoint failed for {post}. Retrying without comments.")
                previous_download_comments = loader.download_comments
                loader.download_comments = False
                try:
                    loader.download_post(post, target=target_dir_str)
                except ConnectionException as retry_exc:
                    print(f"Warning: skipped post due to connection error after retry: {post} ({retry_exc})")
                    loader.download_comments = previous_download_comments
                    continue
                finally:
                    loader.download_comments = previous_download_comments
            else:
                print(f"Warning: skipped post due to connection error: {post} ({exc})")
                continue
        except QueryReturnedBadRequestException as exc:
            print(f"Warning: skipped post due to 400 Bad Request: {post} ({exc})")
            continue
        except TypeError as exc:
            if "expected string or bytes-like object" in str(exc):
                print(f"Warning: skipped post due to missing media URL: {post}")
                continue
            raise
        count += 1
        notion_post_ids.add(post_id)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        if max_count and count >= max_count:
            break

    print(
        f"Checked {checked} saved posts, downloaded {count} into {target_dir_str}"
    )


if __name__ == "__main__":
    main()
