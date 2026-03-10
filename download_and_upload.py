import json
import shutil
import subprocess
import sys
import time
from pathlib import Path


def run_step(repo_root: Path, script_name: str) -> None:
    script_path = repo_root / script_name
    if not script_path.exists():
        raise FileNotFoundError(f"Missing script: {script_path}")

    print(f"[Pipeline] Start: {script_name}")
    started = time.time()
    subprocess.run([sys.executable, str(script_path)], check=True, cwd=str(repo_root))
    elapsed = time.time() - started
    print(f"[Pipeline] Done: {script_name} ({elapsed:.1f}s)")


def load_config(repo_root: Path) -> dict:
    config_path = repo_root / "config.json"
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="ascii") as f:
        return json.load(f)


def normalize_path_string(value: str) -> str:
    return (
        value.replace("\uff1a", ":")
        .replace("\ufe68", "\\")
        .replace("\u2215", "/")
    )


def resolve_target_dir(repo_root: Path, raw_value: str) -> Path:
    normalized = normalize_path_string(raw_value or "saved")
    path = Path(normalized)
    if path.is_absolute():
        return path
    return repo_root / path


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    config = load_config(repo_root)
    pipeline_started = time.time()

    run_step(repo_root, "download_saved.py")
    run_step(repo_root, "upload_saved_to_notion.py")

    if bool(config.get("delete_saved_folder_after_upload", False)):
        target_dir = resolve_target_dir(repo_root, str(config.get("target_dir", "saved")))
        if target_dir.exists() and target_dir.is_dir():
            shutil.rmtree(target_dir)
            print(f"[Pipeline] Deleted saved folder: {target_dir}")
        else:
            print(f"[Pipeline] Skip delete, folder not found: {target_dir}")

    total_elapsed = time.time() - pipeline_started
    print(f"[Pipeline] Completed download + upload in {total_elapsed:.1f}s")


if __name__ == "__main__":
    main()
