# IG Saved Downloader + Notion Pipeline (Personal Use)

Download Instagram Saved posts, upload media to OneDrive, and create Notion pages.

## Features

- Download all Saved posts (images/videos) and metadata
- Optional comments + replies download
- OneDrive upload with share links
- Notion page creation per post
- Per-post processing (download -> upload -> next)

## Requirements

- Windows PowerShell
- Python 3.10+ recommended
- Instagram account access (your own Saved posts)

## Project Structure

- `download_saved.py` download Saved posts only
- `upload_saved_to_notion.py` upload existing downloads to OneDrive + Notion
- `download_and_upload.py` one-pass per-post pipeline
- `download_from_urls.py` download a manual list of post URLs
- `flatten_comments.py` export comments to CSV
- `integrations/onedrive/onedrive_API.py` OneDrive integration
- `integrations/notion/notion_API.py` Notion integration
- `.env` secrets (not committed)
- `config.json` local config (not committed)

## Setup (one time)

1) Create config:
   - Copy `config.example.json` to `config.json`
   - Set `username`
   - Adjust `target_dir` if you want a custom folder
2) Create secrets:
   - Copy `.env.example` to `.env`
   - Set `NOTION_TOKEN` and OneDrive credentials
3) Install dependencies:
   ```bash
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

## Basic Download

```bash
python download_saved.py
```

This downloads posts into `target_dir` and creates `.instaloader/session-<username>` for future runs.

## One-Pass Download + Upload (Recommended)

```bash
python download_and_upload.py
```

Flow per post:
1) Check Notion by `id`
2) If missing: download the post
3) Upload media to OneDrive
4) Create Notion page
5) Move to next post

To stop after the first new post, set in `config.json`:
```json
"stop_after_first_new": true
```

## Upload Existing Downloads

```bash
python upload_saved_to_notion.py
```

This scans `target_dir` for post JSON files and creates Notion pages.

## Manual URL List (Saved Collections Workaround)

Instagram does not expose Saved Collections by name. You can download a collection manually:

1) Copy `urls.example.txt` to `urls.txt`
2) Paste one post URL per line
3) Run:
```bash
python download_from_urls.py
```

## Comments + Replies

Enable in `config.json`:
```json
"download_comments": true
```

Comments are stored in `*_comments.json` next to each post.

Optional CSV export:
```bash
python flatten_comments.py
```

## Notion Schema (Expected)

Database must include these properties:
- `id` (rich text)
- `username` (select)
- `Date` (date)
- `Name` (title)

Page content:
- `Post` section: IG caption + IG media blocks
- `Replies` section: comment/reply text blocks
- OneDrive share link displayed as a bookmark above the IG image

## OneDrive Upload Behavior

- Uploads to `onedrive_folder` (default `Notion/IG`)
- Uses share links for bookmarks
- Uses IG CDN URLs for media blocks (fallback to OneDrive direct URL if missing)
- `cleanup_media: true` deletes local media after upload

## AI Tagging for Existing Notion Posts

This tags posts where `tag_manual` is empty using an OpenAI-compatible API.
The model proposes tags and the script writes them to the Notion multi-select field.

1) Configure `.env`:
   - `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`
   - Optional: `AI_HTTP_REFERER`, `AI_TITLE` (required by some providers like OpenRouter)
   - `TAG_MANUAL_PROPERTY=tag_manual`
2) Dry run first:
```bash
python tag_notion_posts.py
```
3) When ready, set in `.env`:
```
TAGGING_DRY_RUN=false
```
4) Run again to update Notion.

OpenRouter example (MiMo-V2-Flash free):
```
AI_BASE_URL=https://openrouter.ai/api/v1
AI_MODEL=xiaomi/mimo-v2-flash:free
AI_HTTP_REFERER=https://yourdomain.example
AI_TITLE=IG Notion Tagger
```

Controls:
- `TAGGING_MAX_PAGES` limit pages per run (0 = no limit)
- `TAGGING_SLEEP_SECONDS` rate limiting
- `TAGGING_INCLUDE_BLOCKS` include page content in tagging prompt

## Config Reference (config.json)

```json
{
  "username": "your_instagram_username",
  "target_dir": "C:\\\\Users\\\\User\\\\Desktop\\\\IG downloader\\\\saved",
  "download_videos": true,
  "download_thumbnails": false,
  "download_comments": true,
  "max_count": 0,
  "sleep_seconds": 2,
  "notion_database_id": "2eb9e9510b6c80b6a766fd57d4dfcc3c",
  "onedrive_folder": "Notion/IG",
  "cleanup_media": true,
  "stop_after_first_new": false
}
```

## Secrets (.env)

See `.env.example` for all fields. Key ones:
- `NOTION_TOKEN`
- `ONEDRIVE_SERVICE_CLIENT_ID`
- `ONEDRIVE_SERVICE_CLIENT_SECRET`
- `ONEDRIVE_SERVICE_TENANT_ID`
- `ONEDRIVE_USERID`
- `ONEDRIVE_DRIVE_ID`

## Troubleshooting

- 400 Bad Request: Instagram GraphQL metadata fails for some posts. Downloads may still succeed.
  Increase `sleep_seconds` or update Instaloader.
- 2FA issues: Use cookie login and delete `.instaloader/` if needed.
- Notion media not rendering: Ensure OneDrive share links are valid and public.
- Path shows `C：﹨...`: This is full-width punctuation display; actual path is still correct.

## Security Notes

- Do not commit `.env` or `config.json`.
- Prefer session files over storing passwords.
- Treat OneDrive share links like public URLs.
