#!/usr/bin/env python3.11
"""
re_tg_send.py — Send a generated carousel to Telegram for approval.

Usage:
    python3.11 re_tg_send.py <slides_json> <carousel_dir>

Examples:
    python3.11 re_tg_send.py carousel_output/bugatti_residences_slides.json carousel_output/bugatti_residences
    python3.11 re_tg_send.py slides.json carousel_output

Flow:
    1. Load slides.json
    2. Generate LinkedIn caption via Claude
    3. Send all 7 slides to Telegram as media group
    4. Show [✅ Post to LinkedIn] [❌ Skip] buttons
    5. Write re_pending.json so the running bot can handle approval tap
"""

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env", override=True)

import os
import requests

TG_TOKEN       = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_ID = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", "0"))
PENDING_FILE   = BASE_DIR / "re_pending.json"


def _post(method: str, **kwargs):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/{method}"
    r = requests.post(url, timeout=60, **kwargs)
    return r.json()


def send_notification(text: str):
    _post("sendMessage", json={"chat_id": ALLOWED_USER_ID, "text": text})


def main():
    if len(sys.argv) < 3:
        print("Usage: python3.11 re_tg_send.py <slides_json> <carousel_dir>")
        sys.exit(1)

    slides_path = BASE_DIR / sys.argv[1]
    output_dir  = BASE_DIR / sys.argv[2]

    if not slides_path.exists():
        print(f"❌ slides.json not found: {slides_path}")
        sys.exit(1)

    jpgs = sorted(output_dir.glob("slide_*.jpg"), key=lambda p: p.name)
    if not jpgs:
        print(f"❌ No slide_*.jpg in {output_dir}")
        sys.exit(1)

    slides = json.loads(slides_path.read_text())
    print(f"📋 Loaded {len(slides)} slides, {len(jpgs)} JPGs")

    # Generate caption
    print("✍️  Generating LinkedIn caption...")
    try:
        from real_estate_post import generate_caption
        caption = generate_caption(slides)
        print(f"✓  Caption ({len(caption)} chars)")
    except Exception as e:
        print(f"⚠️  Caption generation failed: {e} — using placeholder")
        badge = slides[0].get("badge_top", "Luxury Residences")
        headline = slides[0].get("headline", "").replace("\n", " ")
        caption = f"{badge}\n{headline}\n\nRegister your interest today.\n\n#LuxuryRealEstate #Dubai #Influnexus"

    # Write pending file for bot to read on approval tap
    PENDING_FILE.write_text(json.dumps({"caption": caption, "jpgs": [str(p) for p in jpgs]}))
    print(f"✓  Pending file written: {PENDING_FILE}")

    # Build project name for caption header
    project_name = (
        slides[0].get("badge_top", "")
        or slides[0].get("headline", "Carousel")
    ).replace("\n", " ").strip()

    # Send all slides as media group
    print("📤 Sending to Telegram...")
    media = []
    files = {}
    for i, jpg in enumerate(jpgs[:10]):
        key = f"photo{i}"
        files[key] = open(str(jpg), "rb")
        entry = {"type": "photo", "media": f"attach://{key}"}
        if i == 0:
            entry["caption"] = f"🏙️ *{project_name}*\n\n{caption[:900]}"
            entry["parse_mode"] = "Markdown"
        media.append(entry)

    try:
        # When files= is used, must use data= (not json=) with media JSON-encoded as string
        resp = _post("sendMediaGroup",
                     data={"chat_id": ALLOWED_USER_ID, "media": json.dumps(media)},
                     files=files)
        if resp.get("ok"):
            print(f"✓  Sent {len(jpgs)} slides as media group")
        else:
            raise ValueError(resp.get("description", "unknown error"))
    except Exception as e:
        print(f"⚠️  Media group failed ({e}) — sending slide 1 only")
        with open(str(jpgs[0]), "rb") as f:
            _post("sendPhoto",
                  files={"photo": f},
                  data={"chat_id": ALLOWED_USER_ID, "caption": caption[:1024]})
    finally:
        for f in files.values():
            try: f.close()
            except: pass

    if len(caption) > 900:
        send_notification(caption[900:])

    # Send approval buttons
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post to LinkedIn", "callback_data": "re_approve"},
        {"text": "❌ Skip",             "callback_data": "re_skip"},
    ]]}
    _post("sendMessage", json={
        "chat_id": ALLOWED_USER_ID,
        "text": "Post this carousel to LinkedIn?",
        "reply_markup": keyboard,
    })
    print("✅ Approval prompt sent to Telegram.")
    print("   Tap ✅ Post to LinkedIn in Telegram to publish.")


if __name__ == "__main__":
    main()
