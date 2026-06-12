"""
Telegram bot for linkedin-autopilot.

Features:
- Unified background getUpdates poller (single offset, no races)
- Approval flow: send_draft_for_approval / send_carousel_for_approval
  block via threading.Event until user taps inline buttons
- /postnow, /status, /skip, /help command dispatch
- Social-growth-agent bridge commands
- /postcarousel: generate caption via Claude + post real-estate carousel to LinkedIn
"""

import os
import time
import threading
import subprocess
import json
from pathlib import Path

import requests
import urllib3
from requests.adapters import HTTPAdapter
from dotenv import load_dotenv

# Force IPv4 — macOS sometimes has broken IPv6 routing while IPv4 works fine
class _IPv4Adapter(HTTPAdapter):
    def send(self, request, **kwargs):
        kwargs.setdefault("timeout", kwargs.get("timeout", 30))
        return super().send(request, **kwargs)

urllib3.util.connection.HAS_IPV6 = False
_ipv4_session = requests.Session()
_ipv4_session.mount("https://", _IPv4Adapter())
_ipv4_session.mount("http://", _IPv4Adapter())

load_dotenv(Path(__file__).parent / ".env", override=True)

BOT_TOKEN        = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_ID  = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", "0"))
APPROVAL_TIMEOUT = int(os.getenv("APPROVAL_TIMEOUT_SEC", "30"))
BASE_URL         = f"https://api.telegram.org/bot{BOT_TOKEN}"

SOCIAL_GROWTH_ROOT = Path("/Users/air/social-growth-agent")

# ── Shared state ──────────────────────────────────────────────────────────────

_lock           = threading.Lock()
_pending        = {}   # message_id -> {"event": Event, "result": None}
_command_handlers = {}
_poller_started = False
_offset         = 0

# Carousel post context (for /postcarousel and /newcarousel callbacks)
_carousel_ctx   = {}   # {"caption": str, "jpgs": [str]}

# Standing rule: every carousel posted to LinkedIn must close with this credit
# line — "made with PlotCode + AI, in less time." Applied at the single
# posting chokepoint (post_to_linkedin call sites) so it's automatic and
# can't be missed regenerating captions. Posting itself stays manual/gated.
CREDIT_LINE = "\n\n— Made with PlotCode + AI, in a fraction of the time."

def _with_credit_line(caption: str) -> str:
    """Append standing PlotCode/AI credit line to a caption (idempotent)."""
    if "PlotCode" in caption:
        return caption
    return f"{caption.rstrip()}{CREDIT_LINE}"

# Pending carousel file — written by external senders (re_tg_send.py / skill)
_PENDING_FILE = Path(__file__).parent / "re_pending.json"

def _write_pending(caption: str, jpgs: list):
    """Write carousel context to file so external processes can trigger approval."""
    _PENDING_FILE.write_text(json.dumps({"caption": caption, "jpgs": jpgs}))

def _read_pending() -> dict:
    """Read pending carousel from file (fallback when _carousel_ctx is empty)."""
    try:
        if _PENDING_FILE.exists():
            return json.loads(_PENDING_FILE.read_text())
    except Exception:
        pass
    return {}

# Conversation state (for /newcarousel + /mkcarousel multi-turn flows)
# newcarousel states: None | "waiting_project"
# mkcarousel states:  "mk_brand" | "mk_usps" | "mk_archetype"
_conv_state     = {"state": None, "data": {}}


# ── Low-level HTTP ────────────────────────────────────────────────────────────

def _post(endpoint, json=None, params=None, files=None, data=None, timeout=20):
    try:
        url = f"{BASE_URL}/{endpoint}"
        if files:
            return _ipv4_session.post(url, data=data, files=files, timeout=timeout)
        if json is not None:
            return _ipv4_session.post(url, json=json, timeout=timeout)
        return _ipv4_session.get(url, params=params, timeout=timeout)
    except Exception as e:
        print(f"[Telegram] {endpoint} error: {e}")
        return None


# ── Public helpers ────────────────────────────────────────────────────────────

def send_notification(text):
    if not BOT_TOKEN:
        return
    _post("sendMessage", json={"chat_id": ALLOWED_USER_ID, "text": text})


def send_draft_for_approval(topic, post_text, source, label="TEXT POST"):
    """
    Send a text-post draft to Telegram for approval.
    Blocks until user taps Approve / Regenerate / Discard (or timeout).
    Returns: "approve" | "regenerate" | "discard"
    """
    preview = f"📝 {label}\nTopic: {topic}\nSource: {source}\n\n{post_text[:800]}"
    if len(post_text) > 800:
        preview += "\n…(truncated)"

    keyboard = {"inline_keyboard": [[
        {"text": "✅ Approve",    "callback_data": "approval_approve"},
        {"text": "🔄 Regenerate", "callback_data": "approval_regenerate"},
        {"text": "❌ Discard",    "callback_data": "approval_discard"},
    ]]}
    resp = _post("sendMessage", json={
        "chat_id": ALLOWED_USER_ID,
        "text": preview,
        "reply_markup": keyboard,
    })
    if resp is None or resp.status_code != 200:
        print("[Telegram] Failed to send draft; auto-approving")
        return "approve"

    msg_id = resp.json()["result"]["message_id"]
    event = threading.Event()
    with _lock:
        _pending[msg_id] = {"event": event, "result": None}

    triggered = event.wait(timeout=APPROVAL_TIMEOUT)
    with _lock:
        entry = _pending.pop(msg_id, {})

    if not triggered:
        send_notification(f"⏱️ No response in 30s for: {topic}\nAuto-posting now.")
        return "approve"

    return entry.get("result", "discard")


def send_carousel_for_approval(topic, paths, hook, source):
    """
    Send carousel preview (first slide image) to Telegram for approval.
    Blocks until user taps Approve / Regenerate / Discard (or timeout).
    Returns: "approve" | "regenerate" | "discard"
    """
    caption = (
        f"🎠 CAROUSEL\nTopic: {topic}\nSource: {source}\n"
        f"Slides: {len(paths)}\n\nHook: {hook[:300]}"
    )
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Approve",    "callback_data": "approval_approve"},
        {"text": "🔄 Regenerate", "callback_data": "approval_regenerate"},
        {"text": "❌ Discard",    "callback_data": "approval_discard"},
    ]]}

    # Send first slide as photo preview
    first = paths[0] if paths else None
    resp = None
    if first and Path(first).exists():
        with open(first, "rb") as f:
            resp = _post("sendPhoto", files={"photo": f},
                         data={"chat_id": ALLOWED_USER_ID, "caption": caption,
                               "reply_markup": json.dumps(keyboard)})
    if resp is None or (hasattr(resp, "status_code") and resp.status_code != 200):
        resp = _post("sendMessage", json={
            "chat_id": ALLOWED_USER_ID,
            "text": caption,
            "reply_markup": keyboard,
        })
    if resp is None or resp.status_code != 200:
        print("[Telegram] Failed to send carousel preview; auto-approving")
        return "approve"

    msg_id = resp.json()["result"]["message_id"]
    event = threading.Event()
    with _lock:
        _pending[msg_id] = {"event": event, "result": None}

    triggered = event.wait(timeout=APPROVAL_TIMEOUT)
    with _lock:
        entry = _pending.pop(msg_id, {})

    if not triggered:
        send_notification(f"⏱️ No response in 30s for carousel: {topic}\nAuto-posting now.")
        return "approve"

    return entry.get("result", "discard")


REPLY_APPROVAL_TIMEOUT = 900  # 15 min — shorter than post approval


def send_ab_for_approval(topic: str, post_a: str, post_b: str,
                          style_a: str, style_b: str) -> tuple[str, str]:
    """
    Show two post variants. User picks A or B. Returns (chosen_post, chosen_style).
    Falls back to post_a on timeout.
    """
    preview = (
        f"🆎 *A/B Hook Test* — {topic}\n\n"
        f"*[A] {style_a.upper()} OPENER:*\n{post_a[:500]}"
        + ("\n…" if len(post_a) > 500 else "")
        + f"\n\n─────────────────\n\n"
        f"*[B] {style_b.upper()} OPENER:*\n{post_b[:500]}"
        + ("\n…" if len(post_b) > 500 else "")
    )
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post A", "callback_data": "ab_choose_a"},
        {"text": "✅ Post B", "callback_data": "ab_choose_b"},
        {"text": "❌ Discard", "callback_data": "ab_discard"},
    ]]}
    resp = _post("sendMessage", json={
        "chat_id": ALLOWED_USER_ID,
        "text": preview,
        "parse_mode": "Markdown",
        "reply_markup": keyboard,
    })
    if resp is None or resp.status_code != 200:
        return post_a, style_a

    msg_id = resp.json()["result"]["message_id"]
    event = threading.Event()
    with _lock:
        _pending[msg_id] = {"event": event, "result": None}

    triggered = event.wait(timeout=APPROVAL_TIMEOUT)
    with _lock:
        entry = _pending.pop(msg_id, {})

    if not triggered:
        send_notification(f"⏱️ A/B timeout for: {topic}\nAuto-picking A (winner style).")
        return post_a, style_a
    if entry.get("result") == "ab_discard":
        return None, None
    if entry.get("result") == "ab_choose_b":
        return post_b, style_b
    return post_a, style_a


def send_reply_for_approval(author: str, comment_text: str, reply_draft: str, post_snippet: str = "") -> str:
    """
    Send a comment reply draft to Telegram for approval.
    Blocks up to 15 min. Returns "approve" or "skip".
    """
    preview = (
        f"💬 *Comment Reply*\n"
        f"From: {author}\n"
        f"Comment: _{comment_text[:200]}_\n"
    )
    if post_snippet:
        preview += f"Post context: {post_snippet[:120]}...\n"
    preview += f"\n*Draft reply:*\n{reply_draft}"

    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post Reply", "callback_data": "reply_approve"},
        {"text": "⏭️ Skip",      "callback_data": "reply_skip"},
    ]]}
    resp = _post("sendMessage", json={
        "chat_id": ALLOWED_USER_ID,
        "text": preview,
        "parse_mode": "Markdown",
        "reply_markup": keyboard,
    })
    if resp is None or resp.status_code != 200:
        print("[Telegram] Failed to send reply approval — auto-approving")
        return "approve"

    msg_id = resp.json()["result"]["message_id"]
    event = threading.Event()
    with _lock:
        _pending[msg_id] = {"event": event, "result": None}

    triggered = event.wait(timeout=REPLY_APPROVAL_TIMEOUT)
    with _lock:
        entry = _pending.pop(msg_id, {})

    if not triggered:
        return "skip"

    return entry.get("result", "skip")


# ── /newcarousel — full pipeline ──────────────────────────────────────────────

def _cmd_newcarousel(_text):
    """Step 1: ask user for project name."""
    global _conv_state
    _conv_state = {"state": "waiting_project", "data": {}}
    return (
        "🏙️ *New Real-Estate Carousel*\n\n"
        "Which project? Reply with:\n"
        "`Project name, City`\n\n"
        "Example: _Burj Binghatti × Jacob & Co, Dubai_\n"
        "or: _DLF The Dahlias, New Delhi_"
    )


def _ask_cost_approval(project_name: str, chat_id: int) -> bool:
    """
    Send cost estimate to Telegram BEFORE generation.
    Returns True if user approves, False if skipped.
    """
    import sys
    sys.path.insert(0, str(Path.home() / "video-autopilot"))
    try:
        import credits as cr
        data = cr._load()
        remaining = data["cap"] - data["used"]
    except Exception:
        remaining = "?"

    msg = (
        f"🏙️ *{project_name}*\n\n"
        f"📊 *Cost estimate before generation:*\n"
        f"  🆓 LLM (Anthropic claude-sonnet-4-5): ~$0.02–0.03\n"
        f"  🖼️ Images: nano-banana FREE → pro-2 (2cr) → gpt-2.0 (2cr)\n"
        f"  Best case: 0 Higgsfield credits\n"
        f"  Worst case: 14 credits (all paid fallback)\n"
        f"  💳 Credits remaining: {remaining} / 6,000\n\n"
        f"Proceed with generation?"
    )
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Generate",  "callback_data": "approval_approve"},
        {"text": "❌ Skip",      "callback_data": "approval_discard"},
    ]]}
    resp = _post("sendMessage", json={
        "chat_id": chat_id,
        "text": msg,
        "parse_mode": "Markdown",
        "reply_markup": keyboard,
    })
    if not resp:
        return True  # default approve if message send fails

    msg_id = resp.get("result", {}).get("message_id")
    if not msg_id:
        return True

    event = threading.Event()
    with _lock:
        _pending[msg_id] = {"event": event, "result": None}

    event.wait(timeout=APPROVAL_TIMEOUT)

    with _lock:
        entry = _pending.pop(msg_id, {})

    return entry.get("result") == "approve"


def _run_newcarousel_pipeline(project_name: str, chat_id: int):
    """
    Background thread: cost estimate → user approval → full pipeline → Telegram preview → LinkedIn on approve.
    """
    global _carousel_ctx, _conv_state

    def notify(msg):
        _post("sendMessage", json={"chat_id": chat_id, "text": msg})

    # ── Step 0: cost approval gate ────────────────────────────────────────────
    approved = _ask_cost_approval(project_name, chat_id)
    if not approved:
        notify("⏭️ Generation skipped.")
        _conv_state = {"state": None, "data": {}}
        return

    try:
        from real_estate_pipeline import run_full_pipeline
        jpgs, slides, caption, cost = run_full_pipeline(project_name, progress_cb=notify)
        bg_cost_usd = cost.get("bg_cost_usd", 0.0)
        total_usd   = cost["cost_usd"] + bg_cost_usd
        hf_credits  = cost.get("hf_credits_used", 0)
        hf_line     = f"\n🎫 Higgsfield: {hf_credits} credits used" if hf_credits else ""
        notify(
            f"✅ Pipeline done!\n"
            f"💳 LLM: ${cost['cost_usd']:.4f} ({cost['input_tokens']}↑ {cost['output_tokens']}↓ tokens)\n"
            f"🖼️ Images: {cost.get('bg_source', 'Pollinations.ai (free)')}{hf_line}\n"
            f"💰 Total USD: ${total_usd:.4f}"
        )
    except Exception as e:
        notify(f"❌ Pipeline failed:\n{e}")
        _conv_state = {"state": None, "data": {}}
        return

    # Store for callback handler
    _carousel_ctx = {"caption": caption, "jpgs": [str(p) for p in jpgs]}

    # Send all 7 slides as media group preview
    notify("📎 Sending slide previews...")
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
        _post("sendMediaGroup", json={"chat_id": chat_id, "media": media},
              files=files if files else None)
    except Exception as e:
        notify(f"⚠️ Media group failed ({e}) — sending slide 1 only")
        with open(str(jpgs[0]), "rb") as f:
            _post("sendPhoto", files={"photo": f},
                  data={"chat_id": chat_id,
                        "caption": f"🏙️ {project_name}\n\n{caption[:1000]}"})
    finally:
        for f in files.values():
            try: f.close()
            except: pass

    # Send full caption separately if long
    if len(caption) > 900:
        notify(caption[900:])

    # Send approval buttons
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post to LinkedIn", "callback_data": "re_approve"},
        {"text": "🔄 Regenerate caption", "callback_data": "re_regen_caption"},
        {"text": "❌ Skip",              "callback_data": "re_skip"},
    ]]}
    _post("sendMessage", json={
        "chat_id": chat_id,
        "text": "Post this carousel to LinkedIn?",
        "reply_markup": keyboard,
    })


def _handle_re_regen_caption(chat_id: int):
    """Regenerate caption for current carousel context."""
    global _carousel_ctx
    jpgs = _carousel_ctx.get("jpgs", [])
    if not jpgs:
        _post("sendMessage", json={"chat_id": chat_id, "text": "❌ No carousel loaded. Run /newcarousel first."})
        return
    try:
        import json as _json
        from real_estate_pipeline import generate_caption
        slides = _json.loads((Path(__file__).parent / "slides.json").read_text())
        new_caption = generate_caption(slides)
        _carousel_ctx["caption"] = new_caption
        keyboard = {"inline_keyboard": [[
            {"text": "✅ Post to LinkedIn", "callback_data": "re_approve"},
            {"text": "🔄 Regenerate caption", "callback_data": "re_regen_caption"},
            {"text": "❌ Skip",              "callback_data": "re_skip"},
        ]]}
        _post("sendMessage", json={
            "chat_id": chat_id,
            "text": f"✍️ New caption:\n\n{new_caption[:1500]}",
        })
        _post("sendMessage", json={
            "chat_id": chat_id,
            "text": "Post this carousel to LinkedIn?",
            "reply_markup": keyboard,
        })
    except Exception as e:
        _post("sendMessage", json={"chat_id": chat_id, "text": f"❌ Regen failed:\n{e}"})


# ── /mkcarousel — product marketing carousel ─────────────────────────────────

ARCHETYPE_MENU = (
    "A — Cherry Luxury (dark editorial)\n"
    "B — Warm Esthetician (clinical skin)\n"
    "C — Mocha Aspirational (lifestyle)\n"
    "D — Dusty Blue Feminine (soft luxury)\n"
    "E — Clinical Minimal (science-led)\n"
    "F — Cheerful Commercial (friendly D2C)"
)


def _cmd_mkcarousel(_text):
    """Step 1: ask brand + product."""
    global _conv_state
    _conv_state = {"state": "mk_brand", "data": {}}
    return (
        "🎨 *New Product Carousel*\n\n"
        "Step 1/3 — Brand + product?\n\n"
        "Reply with:\n`Brand / Product`\n\n"
        "_Example: KOHL / Precision Eyeliner_"
    )


def _run_mkcarousel_pipeline(brief: dict, chat_id: int):
    """Background thread: generate → preview → LinkedIn approval."""
    global _carousel_ctx, _conv_state

    import uuid
    run_id = uuid.uuid4().hex[:8]

    def notify(msg):
        _post("sendMessage", json={"chat_id": chat_id, "text": msg})

    notify(
        f"⏳ Building carousel for *{brief['brand']} — {brief['product']}*\n"
        f"Archetype {brief['archetype']} · {brief.get('price','')}\n\n"
        f"Step 1/4: generating slide copy via Claude...",
    )

    try:
        from marketing_pipeline import run_full_pipeline
        jpgs, slides_data, caption, cost = run_full_pipeline(
            brief, run_id, progress_cb=notify
        )
    except Exception as e:
        notify(f"❌ Pipeline failed:\n{e}")
        _conv_state = {"state": None, "data": {}}
        return

    notify(
        f"✅ Done!\n"
        f"💳 LLM: ${cost['cost_usd']:.4f} "
        f"({cost['input_tokens']}↑ {cost['output_tokens']}↓ tokens)\n"
        f"🖼️ Backgrounds: Pollinations.ai (free)\n"
        f"💰 Total: ${cost['cost_usd']:.4f}"
    )

    # Store for approval callback
    _carousel_ctx = {
        "caption": caption,
        "jpgs": [str(p) for p in jpgs],
        "source": "mk",
    }

    # Send all 7 slides as media group
    notify("📎 Sending slide previews...")
    media = []
    files = {}
    for i, jpg in enumerate(jpgs[:10]):
        key = f"photo{i}"
        files[key] = open(str(jpg), "rb")
        entry = {"type": "photo", "media": f"attach://{key}"}
        if i == 0:
            entry["caption"] = (
                f"🎨 *{brief['brand']} — {brief['product']}*\n\n"
                f"{caption[:900]}"
            )
            entry["parse_mode"] = "Markdown"
        media.append(entry)

    try:
        _post("sendMediaGroup",
              json={"chat_id": chat_id, "media": media},
              files=files if files else None)
    except Exception as e:
        notify(f"⚠️ Media group failed ({e}) — sending slide 1 only")
        with open(str(jpgs[0]), "rb") as f:
            _post("sendPhoto", files={"photo": f},
                  data={"chat_id": chat_id,
                        "caption": f"🎨 {brief['brand']} — {brief['product']}\n\n{caption[:1000]}"})
    finally:
        for f in files.values():
            try:
                f.close()
            except Exception:
                pass

    if len(caption) > 900:
        notify(caption[900:])

    # Approval buttons
    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post to LinkedIn", "callback_data": "mk_approve"},
        {"text": "🔄 Regen caption",    "callback_data": "mk_regen_caption"},
        {"text": "❌ Skip",             "callback_data": "mk_skip"},
    ]]}
    _post("sendMessage", json={
        "chat_id": chat_id,
        "text": "Post this carousel to LinkedIn?",
        "reply_markup": keyboard,
    })


def _handle_mk_approve():
    global _carousel_ctx
    caption = _carousel_ctx.get("caption", "")
    jpgs    = _carousel_ctx.get("jpgs", [])
    if not caption or not jpgs:
        send_notification("❌ No carousel loaded. Run /mkcarousel first.")
        return
    send_notification("⏳ Uploading to LinkedIn...")
    try:
        from real_estate_post import post_to_linkedin
        post_id = post_to_linkedin(_with_credit_line(caption), jpgs)
        send_notification(f"✅ Posted to LinkedIn!\nPost ID: {post_id}")
        _carousel_ctx = {}
    except Exception as e:
        send_notification(f"❌ LinkedIn post failed:\n{e}")


def _handle_mk_regen_caption(chat_id: int):
    global _carousel_ctx
    jpgs = _carousel_ctx.get("jpgs", [])
    if not jpgs:
        _post("sendMessage", json={"chat_id": chat_id, "text": "❌ No carousel loaded. Run /mkcarousel first."})
        return
    # Derive slides.json path from jpg directory
    try:
        import json as _json
        slides_dir  = Path(jpgs[0]).parent
        slides_path = slides_dir / "slides.json"
        slides_data = _json.loads(slides_path.read_text())
        from marketing_pipeline import generate_caption
        brief = _carousel_ctx.get("brief", {})
        new_caption, _ = generate_caption(slides_data, brief)
        _carousel_ctx["caption"] = new_caption
        keyboard = {"inline_keyboard": [[
            {"text": "✅ Post to LinkedIn", "callback_data": "mk_approve"},
            {"text": "🔄 Regen caption",    "callback_data": "mk_regen_caption"},
            {"text": "❌ Skip",             "callback_data": "mk_skip"},
        ]]}
        _post("sendMessage", json={"chat_id": chat_id, "text": f"✍️ New caption:\n\n{new_caption[:1500]}"})
        _post("sendMessage", json={"chat_id": chat_id, "text": "Post this carousel to LinkedIn?", "reply_markup": keyboard})
    except Exception as e:
        _post("sendMessage", json={"chat_id": chat_id, "text": f"❌ Regen failed:\n{e}"})


# ── /postcarousel command ─────────────────────────────────────────────────────

def _cmd_postcarousel(text):
    """
    /postcarousel [slides_json] [carousel_dir]
    Generate caption via Claude → send all 7 slides preview + approve/skip buttons.
    """
    parts = text.strip().split()
    base = Path(__file__).parent
    slides_path = base / (parts[1] if len(parts) > 1 else "slides.json")
    output_dir  = base / (parts[2] if len(parts) > 2 else "carousel_output")

    if not slides_path.exists():
        return f"❌ Not found: {slides_path}"

    jpgs = sorted(output_dir.glob("slide_*.jpg"), key=lambda p: p.name)
    if not jpgs:
        return f"❌ No slide_*.jpg in {output_dir}"

    send_notification(f"⏳ Generating caption for {len(jpgs)} slides...")

    try:
        from real_estate_post import generate_caption
        slides = json.loads(slides_path.read_text())
        caption = generate_caption(slides)
    except Exception as e:
        return f"❌ Caption generation failed:\n{e}"

    # Store for callback (in-memory + file for external senders)
    global _carousel_ctx
    _carousel_ctx = {"caption": caption, "jpgs": [str(p) for p in jpgs]}
    _write_pending(caption, [str(p) for p in jpgs])

    keyboard = {"inline_keyboard": [[
        {"text": "✅ Post to LinkedIn", "callback_data": "re_approve"},
        {"text": "❌ Skip",             "callback_data": "re_skip"},
    ]]}

    # Send all slides as media group (like /newcarousel)
    media = []
    files = {}
    project_name = slides[0].get("badge_top", slides[0].get("headline", "Carousel")).replace("\n", " ")
    for i, jpg in enumerate(jpgs[:10]):
        key = f"photo{i}"
        files[key] = open(str(jpg), "rb")
        entry = {"type": "photo", "media": f"attach://{key}"}
        if i == 0:
            entry["caption"] = f"🏙️ *{project_name}*\n\n{caption[:900]}"
            entry["parse_mode"] = "Markdown"
        media.append(entry)

    try:
        _post("sendMediaGroup", json={"chat_id": ALLOWED_USER_ID, "media": media},
              files=files if files else None)
    except Exception as e:
        send_notification(f"⚠️ Media group failed ({e}) — sending slide 1 only")
        with open(str(jpgs[0]), "rb") as f:
            _post("sendPhoto", files={"photo": f},
                  data={"chat_id": ALLOWED_USER_ID, "caption": caption[:1024]})
    finally:
        for f in files.values():
            try: f.close()
            except: pass

    if len(caption) > 900:
        send_notification(caption[900:])

    _post("sendMessage", json={
        "chat_id": ALLOWED_USER_ID,
        "text": "Post this carousel to LinkedIn?",
        "reply_markup": keyboard,
    })

    return None  # already sent directly


def _handle_re_approve():
    global _carousel_ctx
    # Fall back to pending file if in-memory context is empty
    ctx = _carousel_ctx if _carousel_ctx else _read_pending()
    caption = ctx.get("caption", "")
    jpgs    = ctx.get("jpgs", [])
    if not caption or not jpgs:
        send_notification("❌ No carousel data. Run /postcarousel first.")
        return

    send_notification("⏳ Uploading to LinkedIn...")
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        from real_estate_post import post_to_linkedin
        post_id = post_to_linkedin(_with_credit_line(caption), jpgs)
        send_notification(f"✅ Posted to LinkedIn!\nPost ID: {post_id}")
        _carousel_ctx = {}
        if _PENDING_FILE.exists():
            _PENDING_FILE.unlink()
    except Exception as e:
        send_notification(f"❌ LinkedIn post failed:\n{e}")


# ── Social-growth-agent bridge ────────────────────────────────────────────────

def run_social_growth_script(args, as_json=False):
    try:
        result = subprocess.run(
            ["python3.11"] + args,
            cwd=SOCIAL_GROWTH_ROOT,
            capture_output=True, text=True,
        )
    except Exception as e:
        return None if as_json else f"[social-growth-agent] error: {e}"

    if result.returncode != 0:
        return None if as_json else (result.stderr or result.stdout)

    if as_json:
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return None
    return result.stdout.strip()


def _resolve_li_urn(profile_input: str) -> tuple[str, str]:
    """
    Extract identifier from input without API call (LinkedIn blocks arbitrary lookups).
    If input is urn:li:person:XXX already, return as-is.
    Otherwise extract vanity slug from URL and store that.
    Returns (identifier, display_label).
    """
    import re as _re
    raw = profile_input.strip().rstrip("/")

    # Already a URN — store directly
    if raw.startswith("urn:li:person:"):
        return raw, raw.split(":")[-1]

    # Extract slug from URL
    m = _re.search(r'linkedin\.com/in/([^/?&#]+)', raw)
    slug = m.group(1) if m else raw.split("?")[0].split("#")[0].strip("/")
    return slug, slug


def _add_creator_to_env(urn: str):
    """Append URN to CREATOR_URNS in .env."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    lines = open(env_path).readlines() if os.path.exists(env_path) else []
    found = False
    new_lines = []
    for line in lines:
        if line.startswith("CREATOR_URNS="):
            existing = line.strip()[len("CREATOR_URNS="):]
            urns = [u.strip() for u in existing.split(",") if u.strip()]
            if urn not in urns:
                urns.append(urn)
            new_lines.append("CREATOR_URNS=" + ",".join(urns) + "\n")
            found = True
        else:
            new_lines.append(line)
    if not found:
        new_lines.append(f"CREATOR_URNS={urn}\n")
    with open(env_path, "w") as f:
        f.writelines(new_lines)
    # Also update live env so proactive_commenter picks it up without restart
    existing_live = os.getenv("CREATOR_URNS", "")
    live_urns = [u.strip() for u in existing_live.split(",") if u.strip()]
    if urn not in live_urns:
        live_urns.append(urn)
    os.environ["CREATOR_URNS"] = ",".join(live_urns)


def _cmd_addcreator(text: str) -> str:
    """
    /addcreator <linkedin_url_or_slug>
    Resolves URN via LinkedIn API and adds to CREATOR_URNS in .env.
    Works with full URL or just the profile slug.
    """
    parts = text.strip().split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        return (
            "Usage: /addcreator <LinkedIn URL or slug>\n\n"
            "Examples:\n"
            "  /addcreator linkedin.com/in/john-doe\n"
            "  /addcreator john-doe\n"
            "  /addcreator https://www.linkedin.com/in/john-doe/\n\n"
            "Saves the profile slug to CREATOR_URNS. Proactive commenting engages their posts."
        )

    profile_input = parts[1].strip()
    identifier, label = _resolve_li_urn(profile_input)

    if not identifier:
        return f"Could not parse profile from: {profile_input}\nTry: /addcreator linkedin.com/in/john-doe"

    _add_creator_to_env(identifier)
    live_urns = [u for u in os.getenv("CREATOR_URNS", "").split(",") if u.strip()]
    profile_url = f"linkedin.com/in/{label}" if not label.startswith("urn:") else label
    return (
        f"✅ Creator added: {label}\n"
        f"Profile: {profile_url}\n\n"
        f"Total in list: {len(live_urns)}\n"
        f"Proactive commenting will engage their posts on next scan (≤30 min).\n\n"
        f"Note: To enable direct DMs to this person, you need their person ID.\n"
        f"Open their profile in browser → View Source → search 'fsd_profile' → copy the ID after 'ACoA'."
    )


def _cmd_listcreators(_text) -> str:
    """List all creators currently in CREATOR_URNS."""
    raw = os.getenv("CREATOR_URNS", "").strip()
    urns = [u.strip() for u in raw.split(",") if u.strip()]
    if not urns:
        return "No creators added yet.\nUse /addcreator <linkedin_url> to add one."
    lines = [f"📋 Creators list ({len(urns)}):"]
    for i, u in enumerate(urns, 1):
        lines.append(f"{i}. {u}")
    lines.append("\nAdd more with /addcreator <url>")
    return "\n".join(lines)


def _cmd_stats(_text) -> str:
    """Weekly performance dashboard."""
    try:
        from database import get_weekly_stats, get_follower_growth, get_conn
        s = get_weekly_stats()
        fg = get_follower_growth()
        with get_conn() as conn:
            dm_sent = conn.execute("SELECT COUNT(*) FROM leads WHERE dm_sent=1").fetchone()[0]
            proactive_sent = conn.execute(
                "SELECT COUNT(*) FROM comments WHERE seen_at > datetime('now','-7 days') AND author_name='__proactive__'"
            ).fetchone()[0]
        posts_count = len(s.get("posts", []))
        lines = [
            "📊 *Weekly Stats (last 7 days)*",
            f"Posts published: {posts_count}",
            f"Est. impressions: {s.get('impressions', 0):,}",
            f"Likes: {s.get('likes', 0)}  |  Comments: {s.get('comments', 0)}  |  Shares: {s.get('shares', 0)}",
            f"Leads detected: {s.get('leads', 0)}",
            f"Comments replied: {s.get('replies_sent', 0)}",
            f"Warm DMs sent: {dm_sent}",
        ]
        if fg:
            lines += [
                "",
                f"👥 Connections: {fg.get('connections', '—')} ({'+' if fg.get('conn_delta',0)>=0 else ''}{fg.get('conn_delta', 0)} vs last week)",
                f"Followers: {fg.get('followers', '—')} ({'+' if fg.get('follow_delta',0)>=0 else ''}{fg.get('follow_delta', 0)} vs last week)",
            ]
        return "\n".join(lines)
    except Exception as e:
        return f"Stats error: {e}"


def _cmd_setfollowers(text: str) -> str:
    """
    /setfollowers <count>
    Manually log your current LinkedIn follower/connection count.
    Check LinkedIn app → Profile → Connections/Followers number.
    """
    try:
        parts = text.strip().split()
        if len(parts) < 2:
            return "Usage: /setfollowers 1234\nCheck LinkedIn app → your profile → connections count."
        count = int(parts[1].replace(",", "").replace("k", "000").replace("K", "000"))
        from database import save_follower_snapshot
        save_follower_snapshot(connections=count)
        return f"✅ Follower snapshot saved: {count:,}\nWill compare vs next week to show growth delta."
    except ValueError:
        return "Invalid number. Usage: /setfollowers 1234"
    except Exception as e:
        return f"Error: {e}"


def _cmd_addconnection(text: str) -> str:
    """
    /addconnection urn:li:person:XXXX
    Queue a LinkedIn profile URN for daily connection automation.
    Get URN from LinkedIn URL: linkedin.com/in/username → copy URL → bot resolves it.
    Or paste URN directly if you have it.
    """
    import os, re
    parts = text.strip().split()
    if len(parts) < 2:
        return (
            "Usage: /addconnection urn:li:person:XXXX\n"
            "Or: /addconnection https://linkedin.com/in/username\n\n"
            "URN queued → bot sends request during daily 11 AM run."
        )
    raw = parts[1].strip()
    # Accept LinkedIn profile URL → extract URN placeholder (user must provide actual URN)
    if "linkedin.com/in/" in raw:
        return (
            "⚠️ LinkedIn URLs don't expose URNs publicly.\n"
            "To get URN: open their profile → click '...' → 'Copy link' → "
            "paste the URL here, then manually look up their URN via LinkedIn API or Sales Nav.\n\n"
            "For now, paste their full URN: urn:li:person:XXXXXXXX"
        )
    if not raw.startswith("urn:li:person:"):
        raw = f"urn:li:person:{raw}"
    # Append to CONNECTION_URNS in .env
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(env_path) as f:
            lines = f.readlines()
        found = False
        new_lines = []
        for line in lines:
            if line.startswith("CONNECTION_URNS="):
                existing = line.strip().replace("CONNECTION_URNS=", "")
                urns = [u.strip() for u in existing.split(",") if u.strip()]
                if raw not in urns:
                    urns.append(raw)
                new_lines.append(f"CONNECTION_URNS={','.join(urns)}\n")
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f"CONNECTION_URNS={raw}\n")
        with open(env_path, "w") as f:
            f.writelines(new_lines)
        return f"✅ Queued: {raw}\nWill send connection request at 11 AM IST today/tomorrow."
    except Exception as e:
        return f"Error saving URN: {e}"


def _cmd_creatorintel(_text) -> str:
    """Show what hook patterns top creators are using right now."""
    try:
        from creator_research import get_creator_intel
        intel = get_creator_intel()
        if not intel or not intel.get("top_hooks"):
            return "No creator intel yet. Cache empty — will populate at 6:30 AM/PM IST.\nRun /refreshcreators to force now."

        dominant = intel.get("dominant_hook_type", "—")
        counts   = intel.get("hook_type_counts", {})
        hooks    = intel.get("top_hooks", [])[:8]
        scraped  = intel.get("scraped_at", "—")[:16].replace("T", " ")

        lines = [
            "🧠 *Creator Intel*",
            f"Last scraped: {scraped} UTC",
            f"Dominant hook type: *{dominant}*",
            "",
            "Hook type breakdown:",
        ]
        for k, v in sorted(counts.items(), key=lambda x: -x[1]):
            lines.append(f"  {k}: {v}")
        lines += ["", "Top hooks spotted:"]
        for h in hooks:
            lines.append(f"  [{h['creator']}] _{h['hook'][:80]}_")
        return "\n".join(lines)
    except Exception as e:
        return f"Creator intel error: {e}"


def _cmd_refreshcreators(_text) -> str:
    """Force-refresh creator cache now."""
    try:
        from creator_research import scrape_creators
        result = scrape_creators()
        n = len(result.get("top_hooks", []))
        dominant = result.get("dominant_hook_type", "—")
        errors = result.get("errors", 0)
        return f"✅ Creator cache refreshed\n{n} hooks scraped\nDominant type: {dominant}\nErrors: {errors}"
    except Exception as e:
        return f"Refresh error: {e}"


def _cmd_overview(_text) -> str:
    """Full system dashboard — carousels, images, videos, credits, DB stats, recent posts."""
    import os, json, sqlite3
    from datetime import datetime

    lines = ["🗂 *System Overview*", ""]

    # ── DB stats ──────────────────────────────────────────────
    try:
        db_path = os.path.expanduser("~/linkedin-autopilot/autopilot.db")
        conn = sqlite3.connect(db_path)
        total_posts = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        posts_7d    = conn.execute("SELECT COUNT(*) FROM posts WHERE posted_at > datetime('now','-7 days')").fetchone()[0]
        posts_30d   = conn.execute("SELECT COUNT(*) FROM posts WHERE posted_at > datetime('now','-30 days')").fetchone()[0]
        total_leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        leads_7d    = conn.execute("SELECT COUNT(*) FROM leads WHERE seen_at > datetime('now','-7 days')").fetchone()[0]
        dm_sent     = conn.execute("SELECT COUNT(*) FROM leads WHERE dm_sent=1").fetchone()[0]
        snap = conn.execute("SELECT connections, followers, captured_at FROM follower_snapshots ORDER BY captured_at DESC LIMIT 1").fetchone()
        conn.close()
        lines += [
            "📌 *Posts*",
            f"  Total: {total_posts} | Last 7d: {posts_7d} | Last 30d: {posts_30d}",
            "",
            "🎯 *Leads*",
            f"  Total: {total_leads} | Last 7d: {leads_7d} | DMs sent: {dm_sent}",
        ]
        if snap:
            lines += ["", f"👥 *Followers* {snap[1]} | Connections {snap[0]}  (as of {snap[2][:10]})"]
    except Exception as e:
        lines.append(f"DB error: {e}")

    # ── Carousels ────────────────────────────────────────────
    try:
        carousel_dir = os.path.expanduser("~/linkedin-autopilot/carousels")
        carousel_files = sorted(os.listdir(carousel_dir), reverse=True)
        lines += ["", f"🖼 *Carousels generated*: {len(carousel_files)}"]
        for f in carousel_files[:5]:
            lines.append(f"  • {f}")
        if len(carousel_files) > 5:
            lines.append(f"  … and {len(carousel_files)-5} more")
    except Exception as e:
        lines.append(f"Carousel dir error: {e}")

    # ── Generated images (video-autopilot) ───────────────────
    try:
        img_dir = os.path.expanduser("~/video-autopilot/generated_images")
        imgs = sorted(os.listdir(img_dir), reverse=True)
        lines += ["", f"🌅 *Generated images* (Higgsfield): {len(imgs)}"]
        for f in imgs[:5]:
            lines.append(f"  • {f}")
        if len(imgs) > 5:
            lines.append(f"  … and {len(imgs)-5} more")
    except Exception as e:
        lines.append(f"Images dir error: {e}")

    # ── Generated videos ─────────────────────────────────────
    try:
        vid_dir = os.path.expanduser("~/video-autopilot/generated_videos")
        vids = sorted(os.listdir(vid_dir), reverse=True)
        lines += ["", f"🎬 *Generated videos*: {len(vids)}"]
        for f in vids[:5]:
            lines.append(f"  • {f}")
        if len(vids) > 5:
            lines.append(f"  … and {len(vids)-5} more")
    except Exception as e:
        lines.append(f"Videos dir error: {e}")

    # ── Higgsfield credits ────────────────────────────────────
    try:
        credits_file = os.path.expanduser("~/video-autopilot/.credits.json")
        with open(credits_file) as cf:
            cdata = json.load(cf)
        used = cdata.get("used", 0)
        cap  = cdata.get("cap", 6000)
        month = cdata.get("month", "?")
        pct  = round(used / cap * 100) if cap else 0
        log  = cdata.get("log", [])
        from collections import Counter
        by_model = Counter()
        for entry in log:
            by_model[entry["model"]] += entry["cost"]
        lines += ["", f"💳 *Higgsfield Credits* ({month})",
                  f"  Used: {used}/{cap}  ({pct}%  remaining: {cap-used})"]
        for model, cost in sorted(by_model.items(), key=lambda x: -x[1]):
            lines.append(f"  {model}: {cost} credits")
    except Exception as e:
        lines.append(f"Credits error: {e}")

    # ── Recent posts ─────────────────────────────────────────
    try:
        conn2 = sqlite3.connect(db_path)
        recent = conn2.execute(
            "SELECT posted_at, topic FROM posts ORDER BY posted_at DESC LIMIT 8"
        ).fetchall()
        conn2.close()
        lines += ["", "📝 *Last 8 posts*"]
        for ts, topic in recent:
            day = ts[:10]
            short = topic[:55] + ("…" if len(topic) > 55 else "")
            lines.append(f"  {day}  {short}")
    except Exception as e:
        lines.append(f"Recent posts error: {e}")

    lines += ["", f"_Updated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}_"]
    return "\n".join(lines)


def _cmd_brain(_text):
    data = run_social_growth_script(["scripts/suggest_next_actions.py"], as_json=True)
    if not data:
        return "[SG] Could not get pipeline status."
    lines = ["📊 Social Growth – Pipeline status:"]
    for k, v in data.get("pipeline_state", {}).items():
        lines.append(f"- {k.replace('_', ' ').title()}: {v}")
    actions = data.get("top_3_actions", [])
    if actions:
        lines += ["", "✅ Top actions:"]
        for i, a in enumerate(actions, 1):
            lines.append(f"{i}. {a}")
    warnings = data.get("warnings", [])
    if warnings:
        lines += ["", "⚠️ Warnings:"]
        for w in warnings:
            lines.append(f"- {w}")
    return "\n".join(lines)


def _cmd_timing(_text) -> str:
    """#1 Post timing optimizer — show which hours drive most engagement."""
    try:
        from database import get_best_posting_hours
        slots = get_best_posting_hours(top_n=5)
        if not slots:
            return (
                "📊 *Timing Optimizer*\n\n"
                "Not enough data yet (need ≥2 posts per hour slot).\n"
                "Check back after 2+ weeks of posting.\n\n"
                "Current schedule: 9:30 AM, 3:30 PM, 9:30 PM IST"
            )
        lines = ["📊 *Best Posting Hours (last 60 days)*\n"]
        for i, s in enumerate(slots, 1):
            medal = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"][i - 1]
            lines.append(
                f"{medal} *{s['hour_ist']:02d}:00 IST* — avg engagement {s['avg_eng']} "
                f"({s['posts']} posts)"
            )
        lines += [
            "",
            "_Engagement = likes + comments×3 + shares×2_",
            "_Edit schedule in main.py to shift high-traffic slots._",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Timing error: {e}"


def _cmd_calendar(_text) -> str:
    """#19 Content calendar — show next 7 days of scheduled posts."""
    from datetime import datetime, timezone, timedelta
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc + timedelta(hours=5, minutes=30)

    # Static schedule map (mirrors main.py cron definitions)
    _SCHEDULE = [
        {"label": "Text post (AI/tech)",          "hour_ist": 9,  "minute": 30, "days": "daily"},
        {"label": "Carousel (RE or brand)",        "hour_ist": 12, "minute": 30, "days": "daily"},
        {"label": "Marketing carousel",            "hour_ist": 17, "minute": 30, "days": "daily"},
        {"label": "Service post (Influnexus)",     "hour_ist": 14, "minute": 0,  "days": "wed,sat"},
        {"label": "Case study",                    "hour_ist": 7,  "minute": 0,  "days": "tue,fri"},
        {"label": "Weekly poll",                   "hour_ist": 11, "minute": 0,  "days": "thu"},
        {"label": "Personal story (founder)",      "hour_ist": 9,  "minute": 30, "days": "sat"},
        {"label": "Repurpose best post",           "hour_ist": 10, "minute": 0,  "days": "sun"},
        {"label": "Long-form post",                "hour_ist": 8,  "minute": 0,  "days": "1st"},
    ]
    _DAY_NAMES = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}

    def _fires_on(entry, dt):
        d = _DAY_NAMES[dt.weekday()]
        days = entry["days"]
        if days == "daily":
            return True
        if days == "1st":
            return dt.day == 1
        return d in days.split(",")

    lines = [f"📅 *Content Calendar — next 7 days*\n(as of {now_ist.strftime('%a %d %b %H:%M IST')})\n"]
    for delta_day in range(7):
        day_ist = now_ist.date() + timedelta(days=delta_day)
        day_dt = datetime.combine(day_ist, datetime.min.time())
        day_label = day_ist.strftime("%a %d %b")
        day_entries = []
        for entry in _SCHEDULE:
            if _fires_on(entry, day_dt):
                day_entries.append(f"  {entry['hour_ist']:02d}:{entry['minute']:02d} — {entry['label']}")
        if day_entries:
            lines.append(f"*{day_label}*")
            lines.extend(sorted(day_entries))
            lines.append("")

    lines.append("_Use /postnow to fire a post cycle immediately._")
    return "\n".join(lines)


def _cmd_setprofileviews(text: str) -> str:
    """#10 Profile view tracker — /setprofileviews 342"""
    try:
        parts = text.strip().split()
        if len(parts) < 2:
            return (
                "Usage: /setprofileviews <count>\n"
                "LinkedIn app → Your profile → 'Profile views' section → log the number.\n\n"
                "Run weekly to track growth trend."
            )
        count = int(parts[1].replace(",", "").replace("k", "000").replace("K", "000"))
        from database import save_profile_views, get_profile_view_growth
        save_profile_views(count)
        growth = get_profile_view_growth()
        delta = growth.get("delta", 0)
        since = growth.get("since", "last log")
        sign = "+" if delta >= 0 else ""
        return (
            f"✅ Profile views logged: {count:,}\n"
            f"Change since {since}: {sign}{delta:,}\n\n"
            "_Check weekly — post with high profile views drove discovery._"
        )
    except ValueError:
        return "Invalid number. Example: /setprofileviews 342"
    except Exception as e:
        return f"Error: {e}"


def _cmd_tokencheck(_text) -> str:
    """/tokencheck — live LinkedIn token status + days remaining."""
    try:
        from health import check_linkedin_token
        ok, days_left = check_linkedin_token()
        if days_left is None:
            status = "⚠️ No expiry data (token age file missing). Re-run auth to reset clock."
        elif days_left <= 3:
            status = f"🔴 EXPIRES IN {days_left} DAYS — refresh NOW:\n`cd ~/linkedin-autopilot && python3.11 auth_setup.py`"
        elif days_left <= 7:
            status = f"🟠 Expires in {days_left} days — plan refresh soon.\n`python3.11 auth_setup.py`"
        elif days_left <= 14:
            status = f"🟡 Expires in {days_left} days. Mark calendar."
        else:
            status = f"🟢 Token valid — {days_left} days remaining."
        valid_str = "✅ API call OK" if ok else "❌ API call FAILED (token may be invalid)"
        return f"🔐 *LinkedIn Token Status*\n{valid_str}\n{status}"
    except Exception as e:
        return f"Token check error: {e}"


def _cmd_setengagement(text: str) -> str:
    """/setengagement POST_ID likes=N comments=N shares=N
    Manually log real engagement (use when LinkedIn Marketing API unavailable)."""
    try:
        parts = text.strip().split()
        if len(parts) < 3:
            return (
                "Usage: /setengagement <post_id> likes=N comments=N shares=N\n"
                "Example: /setengagement urn:li:share:123 likes=12 comments=3 shares=1\n\n"
                "Find post_id from autopilot.db or LinkedIn URL."
            )
        post_id = parts[1]
        kv = {}
        for p in parts[2:]:
            if "=" in p:
                k, v = p.split("=", 1)
                kv[k.strip().lower()] = int(v.strip())
        likes = kv.get("likes", 0)
        comments = kv.get("comments", 0)
        shares = kv.get("shares", 0)
        from database import save_analytics_snapshot
        save_analytics_snapshot(post_id, 0, likes, comments, shares)
        eng = likes + comments * 3 + shares * 2
        return (
            f"✅ Engagement saved for `{post_id[:40]}`\n"
            f"👍 {likes}  💬 {comments}  🔄 {shares}  Score: {eng}\n\n"
            "_Weekly report will now rank this post correctly._"
        )
    except ValueError:
        return "Invalid number. Format: likes=N comments=N shares=N"
    except Exception as e:
        return f"Error: {e}"


def _cmd_addcompetitor(text: str) -> str:
    """/addcompetitor NAME | RSS_URL — add a feed to weekly competitor monitor."""
    try:
        parts = text.strip().split(None, 2)
        # /addcompetitor <name> <url>  or  /addcompetitor <url>
        if len(parts) == 3:
            name, url = parts[1], parts[2]
        elif len(parts) == 2 and parts[1].startswith("http"):
            name = parts[1].split("/")[2]  # use domain as name
            url = parts[1]
        else:
            return (
                "Usage: /addcompetitor <Name> <RSS_URL>\n"
                "Example: /addcompetitor 'Neil Patel' https://neilpatel.com/blog/feed/\n\n"
                "Feeds are checked every Monday 7 AM IST."
            )
        from competitor_monitor import add_feed
        result = add_feed(name, url)
        return f"✅ {result}\nChecked every Monday 7 AM IST."
    except Exception as e:
        return f"Error: {e}"


def _cmd_growth(_text) -> str:
    """/growth — ASCII engagement trend chart for last 10 posts."""
    try:
        from database import get_conn
        with get_conn() as conn:
            rows = conn.execute("""
                SELECT p.topic, p.posted_at,
                       COALESCE(a.likes,0) AS likes,
                       COALESCE(a.comments,0) AS comments,
                       COALESCE(a.shares,0) AS shares,
                       COALESCE(a.likes,0) + COALESCE(a.comments,0)*3 + COALESCE(a.shares,0)*2 AS score
                FROM posts p
                LEFT JOIN analytics_snapshots a ON a.linkedin_post_id = p.linkedin_post_id
                WHERE a.id IN (SELECT MAX(id) FROM analytics_snapshots GROUP BY linkedin_post_id)
                   OR a.id IS NULL
                ORDER BY p.posted_at DESC
                LIMIT 10
            """).fetchall()
        if not rows:
            return "No post data yet. Use /setengagement to log stats for your posts."

        rows = list(reversed(rows))  # oldest → newest for chart
        scores = [r["score"] for r in rows]
        max_score = max(scores) if max(scores) > 0 else 1
        BAR_MAX = 12

        lines = ["📊 *Engagement Trend — Last 10 Posts*\n"]
        for i, r in enumerate(rows):
            bar_len = int((r["score"] / max_score) * BAR_MAX)
            bar = "█" * bar_len + "░" * (BAR_MAX - bar_len)
            date = r["posted_at"][:10] if r["posted_at"] else "?"
            topic_short = (r["topic"] or "post")[:22]
            lines.append(
                f"`{date}` {bar} {r['score']}\n"
                f"  👍{r['likes']} 💬{r['comments']} 🔄{r['shares']}  _{topic_short}_\n"
            )

        # follower growth
        from database import get_follower_growth
        fg = get_follower_growth()
        if fg:
            lines.append(
                f"\n👥 *Followers:* {fg.get('followers','?')} "
                f"(+{fg.get('follow_delta',0)} this week)\n"
                f"🔗 *Connections:* {fg.get('connections','?')} "
                f"(+{fg.get('conn_delta',0)} this week)"
            )

        return "\n".join(lines)
    except Exception as e:
        return f"Growth chart error: {e}"


def _cmd_queue(_text):
    data = run_social_growth_script(["scripts/review_queue.py", "counts"], as_json=True)
    if not data:
        return "[SG] Could not retrieve queue status."
    return f"📂 Queue\nPending: {data.get('pending', 0)}\nApproved: {data.get('approved', 0)}"


def _cmd_next_li_company(_text):
    data = run_social_growth_script(["scripts/print_next_linkedin_company_post.py"], as_json=True)
    if not data:
        return "[SG] No approved LinkedIn company posts."
    return f"📝 Next LinkedIn Company Post ({data.get('id','N/A')})\n\n{data.get('text','')}"


def _cmd_next_li_personal(_text):
    data = run_social_growth_script(["scripts/print_next_linkedin_personal.py"], as_json=True)
    if not data:
        return "[SG] No approved LinkedIn personal posts."
    return f"📝 Next LinkedIn Personal Post ({data.get('id','N/A')})\n\n{data.get('text','')}"


def _cmd_next_reel(_text):
    data = run_social_growth_script(["scripts/print_next_instagram_reel.py"], as_json=True)
    if not data:
        return "[SG] No approved Instagram reels."
    return f"🎬 Next Instagram Reel ({data.get('id','N/A')})\n\n{data.get('text','')}"


def _cmd_approve(text):
    parts = text.strip().split(maxsplit=1)
    if len(parts) < 2:
        return "Usage: /approve <id>"
    out = run_social_growth_script(["scripts/review_queue.py", "approve", parts[1].strip()])
    return out or f"[SG] Failed to approve {parts[1]}."


def _cmd_reject(text):
    parts = text.strip().split(maxsplit=2)
    if len(parts) < 2:
        return "Usage: /reject <id> [note]"
    args = ["scripts/review_queue.py", "reject", parts[1].strip()]
    if len(parts) > 2:
        args.append(parts[2].strip())
    return run_social_growth_script(args) or f"[SG] Failed to reject {parts[1]}."


# ── Poller loop ───────────────────────────────────────────────────────────────

def _poller_loop():
    global _offset
    print("[Telegram] Poller started")
    fail_streak = 0
    while True:
        try:
            params = {
                "timeout": 25,
                "offset": _offset,
                "allowed_updates": ["message", "callback_query"],
            }
            resp = _post("getUpdates", params=params, timeout=30)
            if resp is None or resp.status_code != 200:
                fail_streak += 1
                time.sleep(min(5 * fail_streak, 30))
                continue

            data = resp.json()
            if not data.get("ok"):
                fail_streak += 1
                time.sleep(min(5 * fail_streak, 30))
                continue

            fail_streak = 0

            for update in data.get("result", []):
                _offset = max(_offset, update["update_id"] + 1)

                # ── Callback query (inline button tap) ──
                cb = update.get("callback_query")
                if cb:
                    cb_data  = cb.get("data", "")
                    cb_msgid = cb.get("message", {}).get("message_id")
                    # Answer to remove spinner
                    _post("answerCallbackQuery", json={"callback_query_id": cb["id"]})

                    # Approval flow callbacks
                    if cb_data in ("approval_approve", "approval_regenerate", "approval_discard"):
                        result_map = {
                            "approval_approve":    "approve",
                            "approval_regenerate": "regenerate",
                            "approval_discard":    "discard",
                        }
                        with _lock:
                            entry = _pending.get(cb_msgid)
                            if entry:
                                entry["result"] = result_map[cb_data]
                                entry["event"].set()

                    # A/B hook test callbacks
                    elif cb_data in ("ab_choose_a", "ab_choose_b", "ab_discard"):
                        with _lock:
                            entry = _pending.get(cb_msgid)
                            if entry:
                                entry["result"] = cb_data
                                entry["event"].set()

                    # Comment reply approval callbacks
                    elif cb_data in ("reply_approve", "reply_skip"):
                        result_map = {"reply_approve": "approve", "reply_skip": "skip"}
                        with _lock:
                            entry = _pending.get(cb_msgid)
                            if entry:
                                entry["result"] = result_map[cb_data]
                                entry["event"].set()

                    # /postcarousel + /newcarousel callbacks
                    elif cb_data == "re_approve":
                        threading.Thread(target=_handle_re_approve, daemon=True).start()
                    elif cb_data == "re_regen_caption":
                        threading.Thread(target=_handle_re_regen_caption,
                                         args=(cb.get("message", {}).get("chat", {}).get("id"),),
                                         daemon=True).start()
                    elif cb_data == "re_skip":
                        send_notification("⏭️ Skipped — carousel not posted.")

                    # /mkcarousel callbacks
                    elif cb_data == "mk_approve":
                        threading.Thread(target=_handle_mk_approve, daemon=True).start()
                    elif cb_data == "mk_regen_caption":
                        threading.Thread(target=_handle_mk_regen_caption,
                                         args=(cb.get("message", {}).get("chat", {}).get("id"),),
                                         daemon=True).start()
                    elif cb_data == "mk_skip":
                        send_notification("⏭️ Skipped — carousel not posted.")

                    continue

                # ── Text command ──
                msg    = update.get("message") or {}
                chat   = msg.get("chat", {})
                text   = (msg.get("text") or "").strip()
                uid    = int(msg.get("from", {}).get("id", 0))

                if ALLOWED_USER_ID and uid != ALLOWED_USER_ID:
                    send_notification("Unauthorized user tried to access bot.")
                    continue

                # ── Conversation state: waiting for project name ──
                if not text.startswith("/") and _conv_state.get("state") == "waiting_project":
                    project_name = text.strip()
                    _conv_state["state"] = None
                    _post("sendMessage", json={
                        "chat_id": chat.get("id"),
                        "text": f"⏳ Got it! Building carousel for:\n*{project_name}*\n\nThis takes ~3 minutes — generating slides, backgrounds, and compositing...",
                        "parse_mode": "Markdown",
                    })
                    threading.Thread(
                        target=_run_newcarousel_pipeline,
                        args=(project_name, chat.get("id")),
                        daemon=True,
                    ).start()
                    continue

                # ── /mkcarousel multi-turn states ────────────────────────────
                mk_state = _conv_state.get("state", "")

                if not text.startswith("/") and mk_state == "mk_brand":
                    # Parse "Brand / Product"
                    parts = text.split("/", 1)
                    brand   = parts[0].strip()
                    product = parts[1].strip() if len(parts) > 1 else brand
                    _conv_state["data"]["brand"]   = brand
                    _conv_state["data"]["product"] = product
                    _conv_state["state"] = "mk_usps"
                    _post("sendMessage", json={
                        "chat_id": chat.get("id"),
                        "text": (
                            f"✅ *{brand} — {product}*\n\n"
                            "Step 2/3 — USPs + price?\n\n"
                            "Reply with:\n`USP1, USP2, USP3 / Rs.XXX`\n\n"
                            "_Example: 24hr wear, waterproof, vegan / Rs.399_"
                        ),
                        "parse_mode": "Markdown",
                    })
                    continue

                if not text.startswith("/") and mk_state == "mk_usps":
                    # Parse "USP1, USP2 / Price"
                    parts = text.split("/", 1)
                    usps  = parts[0].strip()
                    price = parts[1].strip() if len(parts) > 1 else "Rs.XXX"
                    _conv_state["data"]["usps"]  = usps
                    _conv_state["data"]["price"] = price
                    _conv_state["state"] = "mk_archetype"
                    _post("sendMessage", json={
                        "chat_id": chat.get("id"),
                        "text": (
                            "Step 3/3 — Archetype (reply A-F):\n\n"
                            f"{ARCHETYPE_MENU}\n\n"
                            "_Default: F (Cheerful Commercial)_"
                        ),
                        "parse_mode": "Markdown",
                    })
                    continue

                if not text.startswith("/") and mk_state == "mk_archetype":
                    arch = text.strip().upper()
                    if arch not in "ABCDEF" or len(arch) != 1:
                        arch = "F"
                    _conv_state["data"]["archetype"] = arch
                    brief = dict(_conv_state["data"])
                    brief.setdefault("category", "Beauty")
                    _conv_state["state"] = None

                    cid = chat.get("id")
                    _post("sendMessage", json={
                        "chat_id": cid,
                        "text": (
                            f"✅ Brief locked in!\n\n"
                            f"Brand: {brief['brand']}\n"
                            f"Product: {brief['product']}\n"
                            f"USPs: {brief['usps']}\n"
                            f"Price: {brief['price']}\n"
                            f"Archetype: {arch}\n\n"
                            "🚀 Starting pipeline... (~2-3 min)"
                        ),
                    })
                    # Store brief in carousel_ctx for regen caption
                    _carousel_ctx["brief"] = brief
                    threading.Thread(
                        target=_run_mkcarousel_pipeline,
                        args=(brief, cid),
                        daemon=True,
                    ).start()
                    continue

                if not text.startswith("/"):
                    continue

                command = text.split()[0].split("@")[0]

                # Built-in commands
                builtin = {
                    "/brain":           _cmd_brain,
                    "/queue":           _cmd_queue,
                    "/next_li_company": _cmd_next_li_company,
                    "/next_li_personal": _cmd_next_li_personal,
                    "/next_reel":       _cmd_next_reel,
                    "/approve":         _cmd_approve,
                    "/reject":          _cmd_reject,
                    "/postcarousel":    _cmd_postcarousel,
                    "/newcarousel":     _cmd_newcarousel,
                    "/mkcarousel":      _cmd_mkcarousel,
                    "/addcreator":      _cmd_addcreator,
                    "/listcreators":    _cmd_listcreators,
                    "/stats":            _cmd_stats,
                    "/overview":         _cmd_overview,
                    "/creatorintel":     _cmd_creatorintel,
                    "/refreshcreators":  _cmd_refreshcreators,
                    "/setfollowers":     _cmd_setfollowers,
                    "/addconnection":    _cmd_addconnection,
                    "/tokencheck":       _cmd_tokencheck,
                    "/setengagement":    _cmd_setengagement,
                    "/addcompetitor":    _cmd_addcompetitor,
                    "/growth":           _cmd_growth,
                }
                # Unknown command feedback
                if not builtin.get(command) and not _command_handlers.get(command):
                    _post("sendMessage", json={"chat_id": chat.get("id"), "text": f"Unknown command: {command}\nTry /help"})
                handler = builtin.get(command) or _command_handlers.get(command)
                if handler:
                    try:
                        reply = handler(text)
                    except Exception as e:
                        reply = f"[Telegram] command error: {e}"
                    if reply:
                        _post("sendMessage", json={"chat_id": chat.get("id"), "text": reply})

        except Exception as e:
            print(f"[Telegram] poller error: {e}")
            time.sleep(5)


def start_poller(handlers: dict = None):
    """Start background polling thread. Call once from main.py.
    TELEGRAM_POLLER=0 disables (multi-node: only one machine may poll a bot token)."""
    if os.getenv("TELEGRAM_POLLER", "1") == "0":
        print("[Telegram] Poller disabled (TELEGRAM_POLLER=0) — previews only, auto-approve on timeout")
        return
    global _poller_started
    with _lock:
        if _poller_started:
            return
        _poller_started = True
        if handlers:
            _command_handlers.update(handlers)

    t = threading.Thread(target=_poller_loop, daemon=True)
    t.start()
    print("[Telegram] Poller thread started")


# ── Standalone run ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Running standalone — starting poller with built-in commands only")
    start_poller()
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print("Stopped.")
