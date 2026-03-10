import json
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

from integrations.ai.openai_compat import OpenAICompatClient


class NotionClient:
    def __init__(self, token: str, database_id: str):
        self.token = token
        self.database_id = database_id
        self.base_url = "https://api.notion.com/v1"
        self.session = requests.Session()

    def _headers(self, version: str = "2022-06-28") -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Notion-Version": version,
        }

    def query_missing_tags(
        self,
        tag_property: str,
        start_cursor: Optional[str] = None,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/databases/{self.database_id}/query"
        payload: Dict[str, Any] = {
            "page_size": page_size,
            "filter": {
                "property": tag_property,
                "multi_select": {"is_empty": True},
            },
        }
        if start_cursor:
            payload["start_cursor"] = start_cursor
        response = self.session.post(
            url, headers=self._headers(), data=json.dumps(payload), timeout=30
        )
        response.raise_for_status()
        return response.json()

    def list_block_children(self, block_id: str, start_cursor: Optional[str] = None) -> Dict[str, Any]:
        url = f"{self.base_url}/blocks/{block_id}/children?page_size=50"
        if start_cursor:
            url += f"&start_cursor={start_cursor}"
        response = self.session.get(url, headers=self._headers(), timeout=30)
        response.raise_for_status()
        return response.json()

    def update_tags(self, page_id: str, tag_property: str, tags: List[str]) -> None:
        url = f"{self.base_url}/pages/{page_id}"
        payload = {
            "properties": {
                tag_property: {
                    "multi_select": [{"name": tag} for tag in tags],
                }
            }
        }
        response = self.session.patch(
            url, headers=self._headers(), data=json.dumps(payload), timeout=30
        )
        response.raise_for_status()


def extract_title(properties: Dict[str, Any]) -> str:
    for key, prop in properties.items():
        if prop.get("type") == "title":
            items = prop.get("title", [])
            if items:
                return items[0].get("plain_text", "")
    return ""


def extract_rich_text(properties: Dict[str, Any], key: str) -> str:
    prop = properties.get(key, {})
    if prop.get("type") != "rich_text":
        return ""
    items = prop.get("rich_text", [])
    return items[0].get("plain_text", "") if items else ""


def extract_select(properties: Dict[str, Any], key: str) -> str:
    prop = properties.get(key, {})
    if prop.get("type") != "select":
        return ""
    value = prop.get("select")
    return value.get("name", "") if value else ""


def extract_text_from_blocks(blocks: Iterable[Dict[str, Any]]) -> str:
    texts: List[str] = []
    for block in blocks:
        block_type = block.get("type")
        if not block_type:
            continue
        data = block.get(block_type, {})
        rich_text = data.get("rich_text", [])
        for item in rich_text:
            text = item.get("plain_text")
            if text:
                texts.append(text)
    return "\n".join(texts)


def collect_page_text(notion: NotionClient, page_id: str, max_chars: int = 2000) -> str:
    parts: List[str] = []
    cursor = None
    while True:
        payload = notion.list_block_children(page_id, start_cursor=cursor)
        blocks = payload.get("results", [])
        if blocks:
            parts.append(extract_text_from_blocks(blocks))
        if not payload.get("has_more"):
            break
        cursor = payload.get("next_cursor")
        if len("".join(parts)) >= max_chars:
            break
    text = "\n".join(p for p in parts if p).strip()
    return text[:max_chars]


def parse_tags(raw: str, max_tags: int = 8) -> List[str]:
    raw = raw.strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            tags = [str(x).strip() for x in data if str(x).strip()]
        else:
            tags = []
    except json.JSONDecodeError:
        tags = [t.strip() for t in raw.replace("\n", ",").split(",") if t.strip()]
    deduped: List[str] = []
    for tag in tags:
        if tag not in deduped:
            deduped.append(tag)
    return deduped[:max_tags]


def build_prompt(title: str, username: str, url: str, content: str) -> Tuple[str, str]:
    system_prompt = (
        "You are a precise tagging assistant. Return ONLY a JSON array of tags. "
        "Tags should be short, lowercase, and general. No extra text."
    )
    user_prompt = (
        "Create tags for this Instagram post.\n"
        f"Title: {title}\n"
        f"Username: {username}\n"
        f"URL: {url}\n"
        f"Content: {content}\n"
        "Return JSON array only."
    )
    return system_prompt, user_prompt


def classify_tags(
    ai: OpenAICompatClient,
    title: str,
    username: str,
    url: str,
    content: str,
    temperature: float,
) -> List[str]:
    system_prompt, user_prompt = build_prompt(title, username, url, content)
    raw = ai.chat(system_prompt, user_prompt, temperature=temperature)
    return parse_tags(raw)


def iter_pages_missing_tags(
    notion: NotionClient,
    tag_property: str,
    page_size: int,
) -> Iterable[Dict[str, Any]]:
    cursor = None
    while True:
        payload = notion.query_missing_tags(tag_property, start_cursor=cursor, page_size=page_size)
        for page in payload.get("results", []):
            yield page
        if not payload.get("has_more"):
            break
        cursor = payload.get("next_cursor")


def run_tagging() -> None:
    notion_token = os.getenv("NOTION_TOKEN", "")
    notion_db = os.getenv("NOTION_IG_DATABASE_ID", "")
    if not notion_token or not notion_db:
        raise ValueError("Missing NOTION_TOKEN or NOTION_IG_DATABASE_ID in .env.")

    tag_property = os.getenv("TAG_MANUAL_PROPERTY", "tag_manual")
    page_size = int(os.getenv("TAGGING_PAGE_SIZE", "20"))
    sleep_seconds = float(os.getenv("TAGGING_SLEEP_SECONDS", "1"))
    dry_run = os.getenv("TAGGING_DRY_RUN", "false").lower() == "true"
    max_pages = int(os.getenv("TAGGING_MAX_PAGES", "0") or 0)
    include_blocks = os.getenv("TAGGING_INCLUDE_BLOCKS", "true").lower() == "true"

    api_key = os.getenv("AI_API_KEY", "")
    base_url = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
    model = os.getenv("AI_MODEL", "gpt-4o-mini")
    referer = os.getenv("AI_HTTP_REFERER", "")
    title = os.getenv("AI_TITLE", "")
    temperature = float(os.getenv("AI_TEMPERATURE", "0.2"))
    if not api_key:
        raise ValueError("Missing AI_API_KEY in .env.")

    notion = NotionClient(notion_token, notion_db)
    ai = OpenAICompatClient(api_key, base_url, model, referer=referer, title=title)

    processed = 0
    for page in iter_pages_missing_tags(notion, tag_property, page_size):
        page_id = page.get("id", "")
        props = page.get("properties", {})

        title = extract_title(props)
        username = extract_select(props, "username")
        url = title

        content = ""
        if include_blocks and page_id:
            content = collect_page_text(notion, page_id)

        tags = classify_tags(ai, title, username, url, content, temperature)
        if not tags:
            print(f"Skip empty tags for page {page_id}")
            continue

        print(f"Tags for id={page_id} username={username} name={title}: {tags}")
        if not dry_run and page_id:
            notion.update_tags(page_id, tag_property, tags)

        processed += 1
        if max_pages and processed >= max_pages:
            break
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    print(f"Tagged {processed} pages.")
