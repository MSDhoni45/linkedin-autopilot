"""
ingest_carousels.py — bridge for pre-rendered carousels (skill sessions / MCP)
into the autonomous LinkedIn posting engine.

Why this exists:
  Higgsfield MCP (used in interactive Claude Code skill sessions like
  marketing-carousel-generator-skill / real-estate-carousel-senator-autopilot)
  is NOT reachable from the autonomous main.py scheduler — MCP tools only
  exist inside live Claude Code chat sessions. So those skills can render
  premium carousels (slides.json + composited JPGs) but cannot post them.

  This module is the drop-zone: point a finished skill-session output folder
  here, call ingest, and it flows through the SAME Telegram-approval ->
  LinkedIn-post pipeline as auto-generated carousels.

Folder contract — each run is a subfolder of INCOMING_DIR:
  incoming_carousels/<run_name>/
      caption.txt        (required — final LinkedIn caption text)
      topic.txt          (optional — short label shown in Telegram preview;
                          falls back to <run_name>)
      slide_01.jpg ...   (required — >=1 image, sorted by filename)

Processed folders move to incoming_carousels/_posted/ or _discarded/.
"""
import os
import shutil
from pathlib import Path

from dotenv import load_dotenv
load_dotenv("/Users/air/linkedin-autopilot/.env", override=True)

BASE_DIR     = Path("/Users/air/linkedin-autopilot")
INCOMING_DIR = BASE_DIR / "incoming_carousels"
POSTED_DIR   = INCOMING_DIR / "_posted"
DISCARD_DIR  = INCOMING_DIR / "_discarded"

IMG_EXTS = (".jpg", ".jpeg", ".png")


def _ensure_dirs():
    for d in (INCOMING_DIR, POSTED_DIR, DISCARD_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def _find_ready_runs() -> list[Path]:
    """Subfolders with caption.txt + at least one image = ready to ingest."""
    _ensure_dirs()
    ready = []
    for d in sorted(INCOMING_DIR.iterdir()):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        caption = d / "caption.txt"
        imgs = sorted(p for p in d.iterdir() if p.suffix.lower() in IMG_EXTS)
        if caption.exists() and imgs:
            ready.append(d)
    return ready


def ingest_one(run_dir: Path, progress_cb=None) -> str:
    """
    Push a single pre-rendered run through approval -> LinkedIn post.
    Returns: "posted" | "discarded" | "error"
    """
    from telegram_bot import send_carousel_for_approval, send_notification
    from linkedin_client import upload_carousel_images, create_post

    def _p(msg):
        if progress_cb:
            progress_cb(msg)
        print(f"[ingest_carousels] {msg}")

    caption = _read_text(run_dir / "caption.txt")
    topic   = _read_text(run_dir / "topic.txt") or run_dir.name
    imgs    = sorted(p for p in run_dir.iterdir() if p.suffix.lower() in IMG_EXTS)

    if not caption or not imgs:
        _p(f"⚠️ Skipping {run_dir.name} — missing caption.txt or images")
        return "error"

    _p(f"📥 Ingesting pre-rendered carousel: {topic} ({len(imgs)} slides)")
    send_notification(
        f"📥 *Pre-rendered carousel found*\n"
        f"Run: _{run_dir.name}_\nTopic: {topic}\nSlides: {len(imgs)}\n"
        f"Routing through normal approval gate..."
    )

    action = send_carousel_for_approval(
        topic=topic,
        paths=[str(p) for p in imgs],
        hook=caption[:300],
        source="ingested_skill_session",
    )

    if action != "approve":
        dest = DISCARD_DIR / run_dir.name
        shutil.move(str(run_dir), str(dest))
        _p(f"❌ Not approved ({action}) — moved to _discarded/")
        return "discarded"

    try:
        assets  = upload_carousel_images([str(p) for p in imgs])
        post_id = create_post(caption, media=assets)
        send_notification(f"✅ Ingested carousel posted!\n{topic}\nPost ID: {post_id}")
        _p(f"✅ Posted: {post_id}")
        dest = POSTED_DIR / run_dir.name
        shutil.move(str(run_dir), str(dest))
        return "posted"
    except Exception as e:
        send_notification(f"❌ Ingested carousel post failed:\n{e}")
        _p(f"Error posting: {e}")
        return "error"


def scan_and_ingest(progress_cb=None) -> list[tuple[str, str]]:
    """Scan INCOMING_DIR, ingest every ready run. Returns [(run_name, result), ...]."""
    results = []
    for run_dir in _find_ready_runs():
        result = ingest_one(run_dir, progress_cb=progress_cb)
        results.append((run_dir.name, result))
    if not results:
        print("[ingest_carousels] Nothing ready to ingest.")
    return results


if __name__ == "__main__":
    scan_and_ingest()
