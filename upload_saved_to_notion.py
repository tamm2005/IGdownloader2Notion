import base64
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from dotenv import load_dotenv
import requests

from integrations.notion.notion_API import Notion_API
from integrations.onedrive.onedrive_API import OneDrive_API


DEFAULT_NOTION_DB_ID = "2eb9e9510b6c80b6a766fd57d4dfcc3c"
DEFAULT_ONEDRIVE_FOLDER = "Notion/IG"


def get_env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


def notion_headers(token: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28",
    }


def load_cached_notion_ids(cache_path: Path) -> Set[str]:
    if not cache_path.exists():
        return set()
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return set()
    raw_ids = data.get("ids", [])
    return {str(x).strip() for x in raw_ids if str(x).strip()}


def save_cached_notion_ids(cache_path: Path, notion_ids: Set[str]) -> None:
    payload = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ids": sorted(notion_ids),
    }
    cache_path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")


def fetch_notion_ids(notion_token: str, notion_db: str) -> Set[str]:
    url = f"https://api.notion.com/v1/databases/{notion_db}/query"
    headers = notion_headers(notion_token)
    notion_ids: Set[str] = set()
    start_cursor = None
    while True:
        payload: Dict[str, Any] = {"page_size": 100}
        if start_cursor:
            payload["start_cursor"] = start_cursor

        response = requests.post(url, headers=headers, json=payload, timeout=45)
        response.raise_for_status()
        data = response.json()

        for page in data.get("results", []):
            prop = page.get("properties", {}).get("id", {})
            if prop.get("type") != "rich_text":
                continue
            rich_text = prop.get("rich_text", [])
            value = "".join(part.get("plain_text", "") for part in rich_text).strip()
            if value:
                notion_ids.add(value)

        if not data.get("has_more"):
            break
        start_cursor = data.get("next_cursor")
    return notion_ids


def load_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(
            f"Missing {config_path}. Copy config.example.json to config.json and edit it."
        )
    with config_path.open("r", encoding="ascii") as f:
        return json.load(f)


def normalize_path_string(value: str) -> str:
    return (
        value.replace("\uff1a", ":")
        .replace("\ufe68", "\\")
        .replace("\u2215", "/")
    )


def resolve_target_dir(repo_root: Path, config_target: str) -> Path:
    if config_target:
        normalized = normalize_path_string(config_target)
        direct = Path(normalized)
        if not direct.is_absolute():
            direct = repo_root / direct
        if direct.exists():
            return direct.resolve()

    for path in repo_root.iterdir():
        if path.is_dir() and "downloads" in path.name.lower() and "saved" in path.name.lower():
            return path

    for path in repo_root.iterdir():
        if path.is_dir() and "downloads" in path.name.lower():
            for child in path.iterdir():
                if child.is_dir() and "saved" in child.name.lower():
                    return child

    raise FileNotFoundError(
        "Could not locate a saved downloads folder. Check config.json target_dir."
    )


def load_post_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if data.get("instaloader", {}).get("node_type") != "Post":
        return None
    return data


def get_caption_text(node: dict) -> str:
    caption = ""
    edges = (
        node.get("edge_media_to_caption", {})
        .get("edges", [])
    )
    if edges and isinstance(edges, list):
        caption = edges[0].get("node", {}).get("text", "") or ""
    if not caption:
        caption = (
            node.get("iphone_struct", {})
            .get("caption", {})
            .get("text", "")
            or ""
        )
    return caption.strip()


def get_username(node: dict) -> str:
    owner = node.get("owner", {})
    if isinstance(owner, dict) and owner.get("username"):
        return str(owner.get("username"))
    caption_user = (
        node.get("iphone_struct", {})
        .get("caption", {})
        .get("user", {})
    )
    if isinstance(caption_user, dict) and caption_user.get("username"):
        return str(caption_user.get("username"))
    return ""


def get_shortcode(node: dict) -> str:
    return str(node.get("code") or node.get("shortcode") or "")


def get_date_utc(node: dict) -> str:
    ts = node.get("taken_at_timestamp") or node.get("taken_at") or node.get("device_timestamp")
    if isinstance(ts, int):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return ""


def find_media_files(post_json: Path) -> List[Path]:
    media_exts = {".jpg", ".jpeg", ".png", ".mp4"}
    stem = post_json.stem
    candidates = []
    for path in post_json.parent.glob(f"{stem}*"):
        if path.suffix.lower() in media_exts:
            candidates.append(path)
    return sorted(candidates)


def normalize_comment_list(raw: Any) -> List[Dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, dict):
        edges = raw.get("edges")
        if isinstance(edges, list):
            out = []
            for edge in edges:
                if isinstance(edge, dict) and isinstance(edge.get("node"), dict):
                    out.append(edge["node"])
            return out
    return []


def iter_comment_lines(items: Iterable[Dict[str, Any]], depth: int = 0):
    for c in items:
        user = ""
        owner = c.get("owner")
        if isinstance(owner, dict):
            user = str(owner.get("username", ""))
        text = str(c.get("text", "")).strip()
        prefix = ("  " * depth) + "- "
        line = f"{prefix}{user}: {text}".strip()
        if line:
            yield line
        replies = normalize_comment_list(c.get("answers") or c.get("replies"))
        if replies:
            yield from iter_comment_lines(replies, depth=depth + 1)


def load_comment_lines(comments_path: Path) -> List[str]:
    if not comments_path.exists():
        return []
    data = json.loads(comments_path.read_text(encoding="utf-8"))
    comments = normalize_comment_list(data)
    return list(iter_comment_lines(comments))


def build_children_from_comments(lines: List[str]) -> List[Dict[str, Any]]:
    children = []
    for line in lines:
        children.append(
            {
                "text": line,
                "images": None,
                "videos": None,
                "pdf_links": None,
                "caption_strings": None,
                "web_bookmarks": None,
                "image_messages": None,
                "video_messages": None,
            }
        )
    return children


def upload_media(
    onedrive: OneDrive_API,
    files: List[Path],
    folder: str,
    post_id: str,
    cleanup_media: bool,
) -> Tuple[List[str], List[str]]:
    image_links = []
    video_links = []
    for index, file_path in enumerate(files):
        ext = file_path.suffix.lower()
        filename = f"{post_id}_{index}{ext}"
        onedrive.upload_onedrive_file(str(file_path), filename, folder)
        sharelink = onedrive.get_onedrive_sharelink(folder, filename)
        if sharelink:
            if ext in {".jpg", ".jpeg", ".png"}:
                image_links.append(sharelink)
            elif ext == ".mp4":
                video_links.append(sharelink)
        if cleanup_media:
            try:
                file_path.unlink()
            except OSError:
                pass
        time.sleep(1)
    return image_links, video_links


def to_direct_onedrive_url(share_url: Optional[str]) -> Optional[str]:
    if not share_url:
        return None
    encoded = base64.b64encode(share_url.encode("utf-8")).decode("ascii")
    encoded = encoded.rstrip("=").replace("/", "_").replace("+", "-")
    share_id = f"u!{encoded}"
    return f"https://api.onedrive.com/v1.0/shares/{share_id}/root/content"


def get_ig_media_urls(node: dict) -> Tuple[List[str], List[str]]:
    images: List[str] = []
    videos: List[str] = []

    def handle(n: dict) -> None:
        display_url = n.get("display_url")
        if display_url:
            images.append(display_url)
        video_url = n.get("video_url")
        if video_url:
            videos.append(video_url)

    sidecar = node.get("edge_sidecar_to_children", {}).get("edges")
    if isinstance(sidecar, list) and sidecar:
        for edge in sidecar:
            child = edge.get("node", {}) if isinstance(edge, dict) else {}
            if isinstance(child, dict):
                handle(child)
    else:
        handle(node)

    return images, videos


def upload_post_json(
    post_json: Path,
    notion_token: str,
    notion_db: str,
    onedrive: OneDrive_API,
    onedrive_folder: str,
    cleanup_media: bool,
    existing_notion_ids: Set[str],
) -> bool:
    data = load_post_json(post_json)
    if not data:
        return False
    node = data.get("node", {})
    post_id = str(node.get("id", ""))
    if not post_id:
        return False

    if post_id in existing_notion_ids:
        print(f"Skip existing post id={post_id}")
        return False

    username = get_username(node)
    shortcode = get_shortcode(node)
    post_url = f"https://www.instagram.com/p/{shortcode}/" if shortcode else ""
    caption = get_caption_text(node)
    date_utc = get_date_utc(node)

    media_files = find_media_files(post_json)
    onedrive_image_links, onedrive_video_links = upload_media(
        onedrive, media_files, onedrive_folder, post_id, cleanup_media
    )

    comments_path = post_json.with_name(f"{post_json.stem}_comments.json")
    comment_lines = load_comment_lines(comments_path)

    ig_images, ig_videos = get_ig_media_urls(node)
    if not ig_images and onedrive_image_links:
        ig_images = [
            url for url in (to_direct_onedrive_url(link) for link in onedrive_image_links) if url
        ]
    if not ig_videos and onedrive_video_links:
        ig_videos = [
            url for url in (to_direct_onedrive_url(link) for link in onedrive_video_links) if url
        ]

    payload = {
        "id": {"rich_text": [{"text": {"content": post_id}}]},
        "username": {"select": {"name": username or "unknown"}},
        "Date": {"date": {"start": date_utc}},
        "Name": {"title": [{"text": {"content": post_url or post_id}}]},
    }

    json_data_page_children = {
        "Post": [
            {
                "text": caption or post_url,
                "images": ig_images or None,
                "videos": ig_videos or None,
                "pdf_links": None,
                "caption_strings": None,
                "web_bookmarks": None,
                "image_messages": onedrive_image_links or None,
                "video_messages": onedrive_video_links or None,
            }
        ],
        "Replies": build_children_from_comments(comment_lines),
    }

    notion_service = Notion_API(
        notion_token, notion_db, payload, json_data_page_children
    )
    notion_service.upload_to_notion()
    existing_notion_ids.add(post_id)
    return True


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    load_dotenv(repo_root / ".env")

    config = load_config(repo_root / "config.json")
    target_dir = resolve_target_dir(repo_root, config.get("target_dir", ""))
    notion_ids_cache_path = repo_root / ".notion_post_ids_cache.json"

    notion_token = get_env("NOTION_TOKEN", "notion_token")
    if not notion_token:
        raise ValueError("Missing NOTION_TOKEN in .env.")

    notion_db = config.get("notion_database_id") or get_env(
        "NOTION_IG_DATABASE_ID", "notion_ig_database_id", default=DEFAULT_NOTION_DB_ID
    )
    onedrive_folder = config.get("onedrive_folder", DEFAULT_ONEDRIVE_FOLDER)
    cleanup_media = bool(config.get("cleanup_media", True))

    client_id = get_env("ONEDRIVE_SERVICE_CLIENT_ID", "onedrive_service_client_id")
    client_secret = get_env("ONEDRIVE_SERVICE_CLIENT_SECRET", "onedrive_service_client_secret")
    tenant_id = get_env("ONEDRIVE_SERVICE_TENANT_ID", "onedrive_service_tenant_id")
    user_id = get_env("ONEDRIVE_USERID", "onedrive_userid")
    drive_id = get_env("ONEDRIVE_DRIVE_ID", "onedrive_drive_id")

    if not all([client_id, client_secret, tenant_id]):
        raise ValueError("Missing OneDrive credentials in .env.")

    onedrive = OneDrive_API(client_id, client_secret, tenant_id, user_id, drive_id)

    notion_ids: Set[str] = set()
    try:
        notion_ids = fetch_notion_ids(notion_token, notion_db)
        save_cached_notion_ids(notion_ids_cache_path, notion_ids)
        print(f"Loaded {len(notion_ids)} Notion ids from API and cached at {notion_ids_cache_path}.")
    except requests.RequestException as exc:
        notion_ids = load_cached_notion_ids(notion_ids_cache_path)
        if notion_ids:
            print(
                f"Warning: failed to refresh Notion ids ({exc}). "
                f"Using cached ids from {notion_ids_cache_path} ({len(notion_ids)} ids)."
            )
        else:
            raise RuntimeError(
                "Failed to fetch Notion ids and no local cache is available."
            ) from exc

    json_files = sorted(
        [p for p in target_dir.rglob("*.json") if not p.name.endswith("_comments.json")]
    )
    if not json_files:
        raise FileNotFoundError(f"No post JSON files found in {target_dir}.")

    for post_json in json_files:
        upload_post_json(
            post_json,
            notion_token,
            notion_db,
            onedrive,
            onedrive_folder,
            cleanup_media,
            notion_ids,
        )

    save_cached_notion_ids(notion_ids_cache_path, notion_ids)


if __name__ == "__main__":
    main()
