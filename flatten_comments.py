import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
import tkinter as tk
from tkinter import filedialog


def _normalize_comment_list(raw: Any) -> List[Dict[str, Any]]:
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


def _epoch_to_iso(ts: Any) -> str:
    if isinstance(ts, int):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return ""


def iter_comments(items: Iterable[Dict[str, Any]], parent_id: Optional[str] = None, depth: int = 0):
    for c in items:
        comment_id = str(c.get("id", ""))
        owner = c.get("owner", {})
        owner_username = ""
        if isinstance(owner, dict):
            owner_username = str(owner.get("username", ""))
        created_at = c.get("created_at") or c.get("created_at_utc")
        yield {
            "id": comment_id,
            "parent_id": parent_id or "",
            "depth": depth,
            "created_at": created_at if created_at is not None else "",
            "created_at_utc": _epoch_to_iso(created_at),
            "text": c.get("text", ""),
            "owner_username": owner_username,
            "likes_count": c.get("likes_count", ""),
            "type": "reply" if parent_id else "comment",
        }
        replies = _normalize_comment_list(c.get("answers") or c.get("replies"))
        if replies:
            yield from iter_comments(replies, parent_id=comment_id, depth=depth + 1)


def flatten_file(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    comments = _normalize_comment_list(data)
    return list(iter_comments(comments))


def write_csv(rows: List[Dict[str, Any]], out_path: Path) -> None:
    if not rows:
        out_path.write_text("", encoding="utf-8")
        return
    headers = list(rows[0].keys())
    lines = [",".join(headers)]
    for row in rows:
        values = []
        for h in headers:
            v = str(row.get(h, "")).replace('"', '""')
            if "," in v or "\n" in v:
                v = f"\"{v}\""
            values.append(v)
        lines.append(",".join(values))
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Flatten Instaloader comments JSON to CSV.")
    parser.add_argument("input", nargs="?", help="Path to *_comments.json or a folder containing them.")
    parser.add_argument("--out-dir", default="downloads/comments_flat", help="Output folder for CSV files.")
    args = parser.parse_args()

    if args.input:
        input_path = Path(args.input)
    else:
        input_path = Path("downloads/saved")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = []
    if input_path.is_dir():
        files = list(input_path.rglob("*_comments.json"))
    else:
        files = [input_path]

    for path in files:
        rows = flatten_file(path)
        out_path = out_dir / f"{path.stem}.csv"
        write_csv(rows, out_path)
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
