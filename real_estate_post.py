#!/usr/bin/env python3
"""
real_estate_post.py — Real-estate carousel → Telegram approval → LinkedIn post

Usage:
    python3.11 real_estate_post.py slides.json carousel_output/

Requires env vars (from .env):
    TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USER_ID
    OPENROUTER_API_KEY, OPENROUTER_MODEL
    LINKEDIN_ACCESS_TOKEN, LINKEDIN_PERSON_URN
"""

import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env", override=True)

# ── Config ────────────────────────────────────────────────────────────────────

TG_TOKEN      = os.getenv("TELEGRAM_BOT_TOKEN", "")
TG_CHAT_ID    = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", "0"))
ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OR_KEY        = os.getenv("OPENROUTER_API_KEY", "")
OR_MODEL      = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")

POLL_TIMEOUT = 300   # seconds to wait for Telegram approval
POLL_INTERVAL = 3    # seconds between getUpdates polls


# ── Telegram helpers ──────────────────────────────────────────────────────────

def tg(method, **kwargs):
    r = requests.post(
        f"https://api.telegram.org/bot{TG_TOKEN}/{method}",
        json=kwargs, timeout=30
    )
    r.raise_for_status()
    return r.json()


def send_preview(caption: str, image_path: str) -> int:
    """Send preview image + caption with ✅/✏️/❌ inline keyboard. Returns message_id."""
    keyboard = {
        "inline_keyboard": [[
            {"text": "✅ Post to LinkedIn", "callback_data": "re_approve"},
            {"text": "❌ Skip",             "callback_data": "re_skip"},
        ]]
    }
    with open(image_path, "rb") as f:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto",
            data={
                "chat_id": TG_CHAT_ID,
                "caption": caption[:1024],
                "reply_markup": json.dumps(keyboard),
            },
            files={"photo": f},
            timeout=30,
        )
    r.raise_for_status()
    msg = r.json()["result"]
    # Send full caption as follow-up if truncated
    if len(caption) > 1024:
        tg("sendMessage", chat_id=TG_CHAT_ID, text=caption[1024:])
    return msg["message_id"]


def get_callback(after_message_id: int, timeout: int = POLL_TIMEOUT) -> str | None:
    """Poll getUpdates until callback_query from our chat. Returns callback_data or None."""
    offset = None
    deadline = time.time() + timeout
    print(f"[TG] Waiting up to {timeout}s for approval...")
    while time.time() < deadline:
        params = {"timeout": POLL_INTERVAL, "allowed_updates": ["callback_query"]}
        if offset:
            params["offset"] = offset
        try:
            resp = requests.get(
                f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates",
                params=params, timeout=POLL_INTERVAL + 5
            ).json()
        except Exception as e:
            print(f"[TG] Poll error: {e}")
            time.sleep(2)
            continue
        for upd in resp.get("result", []):
            offset = upd["update_id"] + 1
            cb = upd.get("callback_query")
            if cb and cb.get("message", {}).get("chat", {}).get("id") == TG_CHAT_ID:
                data = cb.get("data", "")
                # Answer the callback to remove spinner
                try:
                    tg("answerCallbackQuery", callback_query_id=cb["id"])
                except Exception:
                    pass
                return data
    return None


# ── Caption generation ────────────────────────────────────────────────────────

def generate_caption(slides: list[dict]) -> str:
    hook     = next((s for s in slides if s.get("role") == "hook"),     slides[0])
    stats    = next((s for s in slides if s.get("role") == "stats"),    {})
    location = next((s for s in slides if s.get("role") == "location"), {})
    cta      = next((s for s in slides if s.get("role") == "cta"),      {})

    headline   = hook.get("headline", "").replace("\n", " ")
    body       = hook.get("body", "").replace("\n", " ")
    highlight  = hook.get("highlight", "")
    stat_items = stats.get("extra", {}).get("stats", [])
    stat_lines = "\n".join(f"→ {s['value']}  ({s['label']})" for s in stat_items)
    loc_pills  = location.get("extra", {}).get("pills", [])
    contact    = cta.get("extra", {}).get("contact", "influnexus.com")
    badge      = hook.get("badge", "")
    city       = badge.split("·")[-1].strip() if "·" in badge else "India"

    prompt = f"""Write a high-engagement LinkedIn post for this luxury real estate carousel.
Target audience: HNI buyers, NRI investors, real estate agents, property consultants, wealth managers.

Property: {headline}
Tagline: {body}
Starting price: {highlight}
Location highlights: {', '.join(loc_pills)}
Key stats:
{stat_lines}
Contact: {contact}
City: {city}

Requirements:
- Open with a sharp market insight, price appreciation stat, or bold observation (no "I'm excited" openers)
- 3-4 short punchy paragraphs targeting investors and serious buyers
- Use → for facts/stats
- Paragraph 2: why this location/developer is alpha — scarcity, appreciation potential, NRI angle
- Paragraph 3: who this is for (HNIs, NRIs, portfolio diversifiers, first luxury home)
- End with CTA: comment 🔑 for the exclusive investor brief
- Tone: authoritative, premium, confident — like a top-tier wealth advisor
- 280-350 words max
- Sign off: — Rohit Kumar | Influnexus

Then add TWO hashtag blocks separated by a blank line:
Block 1 — 6 reach hashtags (large audience): #LuxuryRealEstate #RealEstateInvesting #NRIInvestment #PropertyInvestment #LuxuryHomes #WealthManagement
Block 2 — 8 targeted hashtags specific to this property/city/developer (generate based on the data above)

Return ONLY the post text + hashtags. No commentary."""

    def _call_anthropic():
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-sonnet-4-5",
                "max_tokens": 700,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["content"][0]["text"].strip()

    def _call_openrouter():
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OR_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OR_MODEL,
                "max_tokens": 700,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    # Try Anthropic direct first; fall back to OpenRouter
    post_text = None
    try:
        post_text = _call_anthropic()
    except Exception as e:
        print(f"[Caption] Anthropic direct failed ({e}), trying OpenRouter...")
        post_text = _call_openrouter()

    # Append AI automation transparency tag
    ai_tag = (
        "\n\n─────────────────────────\n"
        "🤖 This carousel was generated end-to-end with AI & automation by Influnexus.\n"
        "Zero manual design. Zero manual writing. Runs daily at 9 AM.\n"
        "Want this for your real estate brand? DM me."
    )
    return post_text + ai_tag


# ── LinkedIn post ─────────────────────────────────────────────────────────────

def post_to_linkedin(caption: str, jpg_paths: list[str]) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    from linkedin_client import upload_carousel_images, create_post
    print(f"[LI] Uploading {len(jpg_paths)} images...")
    media_urns = upload_carousel_images(jpg_paths)
    if not media_urns:
        raise RuntimeError("LinkedIn image upload returned no URNs")
    post_id = create_post(caption, media=media_urns)
    return post_id


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 3:
        print("Usage: python3.11 real_estate_post.py slides.json carousel_output/")
        sys.exit(1)

    slides_path = Path(sys.argv[1])
    output_dir  = Path(sys.argv[2])

    slides = json.loads(slides_path.read_text())

    # Collect JPGs in order
    jpg_paths = sorted(output_dir.glob("slide_*.jpg"), key=lambda p: p.name)
    if not jpg_paths:
        print(f"[!] No slide_*.jpg found in {output_dir}")
        sys.exit(1)
    print(f"[✓] Found {len(jpg_paths)} slides")

    # Generate caption
    print("[AI] Generating LinkedIn caption via Claude...")
    caption = generate_caption(slides)
    print("\n── CAPTION PREVIEW ──────────────────────────────")
    print(caption)
    print("─────────────────────────────────────────────────\n")

    # Send to Telegram for approval
    preview_img = str(jpg_paths[0])
    print(f"[TG] Sending preview to Telegram (chat {TG_CHAT_ID})...")
    send_preview(caption, preview_img)

    # Wait for response
    decision = get_callback(after_message_id=0, timeout=POLL_TIMEOUT)

    if decision == "re_approve":
        print("[TG] Approved — posting to LinkedIn...")
        tg("sendMessage", chat_id=TG_CHAT_ID, text="⏳ Uploading carousel to LinkedIn...")
        try:
            post_id = post_to_linkedin(caption, [str(p) for p in jpg_paths])
            tg("sendMessage", chat_id=TG_CHAT_ID,
               text=f"✅ Posted to LinkedIn!\n\nPost ID: `{post_id}`",
               parse_mode="Markdown")
            print(f"[✓] LinkedIn post ID: {post_id}")
        except Exception as e:
            tg("sendMessage", chat_id=TG_CHAT_ID, text=f"❌ LinkedIn post failed:\n{e}")
            print(f"[!] LinkedIn error: {e}")
            sys.exit(1)

    elif decision == "re_skip":
        tg("sendMessage", chat_id=TG_CHAT_ID, text="⏭️ Skipped — carousel not posted.")
        print("[TG] Skipped by user.")

    else:
        tg("sendMessage", chat_id=TG_CHAT_ID, text="⏱️ Approval timeout — carousel not posted.")
        print("[!] Timeout — no response received.")


if __name__ == "__main__":
    main()
