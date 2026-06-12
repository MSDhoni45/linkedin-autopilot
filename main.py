"""
LinkedIn Autopilot — Main Scheduler

Flow per cycle:
  1. text_job: pick trending branding/design topic -> generate long post -> Telegram approve -> post text
  2. 30 min later: carousel_job: reuse same topic+post -> generate aligned slides + short hook -> Telegram approve -> post carousel
"""
import os
import sys
import atexit
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv(override=True)

# ── Single-instance guard ─────────────────────────────────────────────────────
_PID_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".bot.pid")

def _check_single_instance():
    import subprocess, time
    my_pid = os.getpid()

    def _start_time(pid):
        """Return process start epoch via `ps`, or None if not running."""
        try:
            out = subprocess.check_output(["ps", "-p", str(pid), "-o", "lstart="],
                                          stderr=subprocess.DEVNULL).decode().strip()
            if not out:
                return None
            # lstart format: "Tue Jun  3 17:59:01 2026"
            import datetime
            return time.mktime(time.strptime(out.strip(), "%a %b %d %H:%M:%S %Y"))
        except Exception:
            return None

    if os.path.exists(_PID_FILE):
        try:
            raw = open(_PID_FILE).read().strip().split()
            old_pid = int(raw[0])
            old_start = float(raw[1]) if len(raw) > 1 else 0.0
            if old_pid != my_pid:
                current_start = _start_time(old_pid)
                if current_start and abs(current_start - old_start) < 5.0:
                    print(f"[main] Already running (PID {old_pid}). Exiting.")
                    sys.exit(0)
        except (ProcessLookupError, ValueError, IndexError):
            pass  # stale PID file

    my_start = _start_time(my_pid) or time.time()
    with open(_PID_FILE, "w") as f:
        f.write(f"{my_pid} {my_start:.3f}")
    atexit.register(lambda: os.path.exists(_PID_FILE) and os.remove(_PID_FILE))

_check_single_instance()

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore

from database import init_db, save_post, log_topic_used, DB_PATH
JOBSTORE_PATH = os.path.join(os.path.dirname(DB_PATH), "scheduler.db")
from topic_research import get_best_topic
from content_generator import generate_post, generate_carousel_slides, generate_short_hook
from carousel_generator import generate_carousel_images, set_brand
from linkedin_client import upload_document, create_post
from comment_monitor import run as monitor_comments
from telegram_bot import send_draft_for_approval, send_carousel_for_approval, send_notification, start_poller

# Global flag — set True while postnow is running to suppress concurrent catchup/cron
_POSTNOW_ACTIVE = False

# Persistent jobstore — survives restarts. Missed cron fires within misfire grace
# are replayed on wake (so a Mac-sleep-through-10AM-slot catches up on boot).
scheduler = BackgroundScheduler(
    timezone="UTC",
    jobstores={"default": SQLAlchemyJobStore(url=f"sqlite:///{JOBSTORE_PATH}")},
    job_defaults={"coalesce": True, "misfire_grace_time": 86400},  # 24h grace — catch up missed slot anytime same day
)
MAX_REGENERATIONS = 3
CAROUSEL_DELAY_MIN = 360  # 6 hours between text and carousel
AUTO_APPROVE = os.getenv("AUTO_APPROVE", "0") == "1"


def _network_alive() -> bool:
    """Quick DNS probe — confirm we can resolve LinkedIn before running a job."""
    import socket
    try:
        socket.gethostbyname("api.linkedin.com")
        return True
    except Exception:
        return False


def _reschedule(func, minutes: int, retry_count: int, kwargs: dict = None):
    """Requeue job N minutes later. Caps at 10 retries (~5h window) to survive transient DNS / sleep."""
    if retry_count >= 10:
        print(f"[retry] {func.__name__} max retries hit, giving up")
        return
    run_at = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    kw = dict(kwargs or {})
    kw["_retry"] = retry_count + 1
    scheduler.add_job(
        func,
        trigger=DateTrigger(run_date=run_at, timezone=timezone.utc),
        kwargs=kw,
        id=f"{func.__name__}_retry_{run_at.timestamp()}",
        replace_existing=False,
        misfire_grace_time=3600,
    )
    print(f"[retry] {func.__name__} requeued at {run_at.isoformat()} (attempt {retry_count + 1}/3)")


# ============================================================
# TEXT JOB
# ============================================================
def text_job(topic_data=None, _retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] text_job start (retry={_retry})")
    if not _network_alive():
        print("[text_job] network down — rescheduling in 30 min")
        _reschedule(text_job, 30, _retry)
        return
    send_notification("Finding trending topic...")

    if topic_data is None:
        topic_data = get_best_topic()
    if not topic_data:
        print("[text_job] no topic (likely transient source failure) — retry in 30 min")
        send_notification("No trending topic found; retrying in 30 min.")
        _reschedule(text_job, 30, _retry)
        return

    topic = topic_data["title"]
    source = topic_data["source"]
    print(f"[text_job] Topic: {topic} (from {source})")

    post_text = None
    chosen_style = None
    action = "discard"

    if AUTO_APPROVE:
        post_text = generate_post(topic)
        action = "approve"
        send_notification(f"AUTO-APPROVED TEXT\nTopic: {topic}\n\n{post_text[:280]}...")
    else:
        from content_generator import generate_post_ab
        from telegram_bot import send_ab_for_approval
        from database import save_hook_ab
        for attempt in range(MAX_REGENERATIONS + 1):
            post_a, post_b, style_a, style_b = generate_post_ab(topic)
            chosen_post, chosen_style = send_ab_for_approval(topic, post_a, post_b, style_a, style_b)
            if chosen_post is None:
                action = "discard"
                break
            post_text = chosen_post
            action = "approve"
            break

    if action != "approve" or not post_text:
        print("[text_job] Discarded")
        log_topic_used(topic, source)
        return

    # #5 Auto-save swipe file — extract first line as hook, append to swipe_file.txt
    try:
        first_line = post_text.strip().splitlines()[0].strip()
        if first_line and len(first_line) > 20:
            sf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "swipe_file.txt")
            with open(sf_path, "a") as sf:
                sf.write(first_line + "\n")
            # Keep max 200 hooks — trim oldest
            lines = open(sf_path).readlines()
            if len(lines) > 200:
                with open(sf_path, "w") as sf:
                    sf.writelines(lines[-200:])
    except Exception as sf_e:
        print(f"[text_job] Swipe file save failed (non-fatal): {sf_e}")

    # Post text to LinkedIn (personal)
    try:
        post_urn = create_post(post_text, None)
        print(f"[text_job] Posted text: {post_urn}")
        save_post(post_urn, topic, post_text, "")
        log_topic_used(topic, source)
        # Track A/B choice for future winner analysis
        if chosen_style and not AUTO_APPROVE:
            try:
                save_hook_ab(post_urn, style_a, style_b, chosen_style)
            except Exception:
                pass
        send_notification(f"TEXT POSTED to LinkedIn!\nTopic: {topic}\nStyle: {chosen_style or 'auto'}")
        # Cross-post to Twitter/X
        try:
            from twitter_client import post_thread, ENABLED as TWITTER_ENABLED
            if TWITTER_ENABLED:
                tw = post_thread(post_text, hashtags="#LinkedIn #AI #PersonalBranding")
                if tw["ok"]:
                    send_notification(f"🐦 Also posted to Twitter ({len(tw['tweet_ids'])} tweets)")
                else:
                    print(f"[Twitter] Skipped: {tw['error']}")
        except Exception as tw_e:
            print(f"[Twitter] Cross-post error: {tw_e}")
        # First-comment — post immediately to boost first-hour algorithm signal
        try:
            from content_generator import generate_first_comment
            from linkedin_client import post_first_comment
            fc = generate_first_comment(post_text)
            if fc:
                post_first_comment(post_urn, fc)
                print(f"[text_job] First comment posted: {fc[:60]}")
        except Exception as fc_e:
            print(f"[text_job] First comment failed (non-fatal): {fc_e}")
    except Exception as e:
        print(f"[text_job] Post failed: {e}")
        send_notification(f"Text post failed: {e}")
        return

    # Text posts go to personal profile only. Company page gets carousels only.
    # Carousel runs on independent cron (6h offset). No auto-chain.


# ============================================================
# SERVICE POST JOB — direct client-acquisition posts for Influnexus services.
# Bypasses trending-topic research. Markets CGI/3D/AI-video/ad-film/VFX work
# to brands searching for production in India + Dubai. Runs ~1x/week.
# ============================================================
def service_post_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] service_post_job start (retry={_retry})")
    if not _network_alive():
        print("[service_post_job] network down — rescheduling in 30 min")
        _reschedule(service_post_job, 30, _retry)
        return
    send_notification("Generating Influnexus service post...")

    from service_post import generate_service_post

    post_text, topic = None, "Influnexus services"
    action = "discard"
    for attempt in range(MAX_REGENERATIONS + 1):
        post_text, topic = generate_service_post()
        if AUTO_APPROVE:
            action = "approve"
            send_notification(f"AUTO-APPROVED SERVICE POST\n{topic}\n\n{post_text[:280]}...")
            break
        action = send_draft_for_approval(topic, post_text, "influnexus-services", label="SERVICE POST")
        if action == "approve":
            break
        if action == "regenerate":
            if attempt < MAX_REGENERATIONS:
                send_notification("Regenerating service post...")
                continue
            send_notification("Max regenerations reached. Discarding service post.")
            action = "discard"
            break
        if action == "discard":
            break

    if action != "approve":
        print("[service_post_job] Discarded")
        return

    try:
        post_urn = create_post(post_text, None)
        print(f"[service_post_job] Posted: {post_urn}")
        save_post(post_urn, topic, post_text, "")
        send_notification(f"SERVICE POST live on LinkedIn!\n{topic}")
    except Exception as e:
        print(f"[service_post_job] Post failed: {e}")
        send_notification(f"Service post failed: {e}")


# ============================================================
# CAROUSEL JOB
# ============================================================
def _pick_brand():
    """All carousels are branded INFLUNEXUS only. Visual variety comes from palette variants."""
    return "influnexus"


def carousel_job(topic_data=None, post_text=None, _retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] carousel_job start (retry={_retry})")
    # Don't collide with postnow — postnow calls carousel_job directly after text approval
    if _POSTNOW_ACTIVE and topic_data is None:
        print("[carousel_job] postnow active — skipping scheduled run to avoid approval collision")
        return
    if not _network_alive():
        print("[carousel_job] network down — rescheduling in 30 min")
        _reschedule(carousel_job, 30, _retry, {"topic_data": topic_data, "post_text": post_text})
        return
    brand_key = _pick_brand()
    variant_idx = set_brand(brand_key)
    print(f"[carousel_job] Brand: {brand_key} variant {variant_idx}")
    send_notification(f"Carousel brand: {brand_key.upper()} (palette #{variant_idx + 1})")

    # If no context, pick a fresh topic + write a new post
    if not topic_data or not post_text:
        send_notification("Carousel slot: picking fresh topic...")
        topic_data = get_best_topic()
        if not topic_data:
            print("[carousel_job] no topic (likely transient) — retry in 30 min")
            send_notification("No topic for carousel; retrying in 30 min.")
            _reschedule(carousel_job, 30, _retry, {"topic_data": None, "post_text": None})
            return
        post_text = generate_post(topic_data["title"])

    topic = topic_data["title"]
    source = topic_data["source"]
    print(f"[carousel_job] Topic: {topic}")

    slides = None
    paths = None
    hook = None
    action = "discard"
    for attempt in range(MAX_REGENERATIONS + 1):
        slides = generate_carousel_slides(topic, post_text=post_text)
        hook = generate_short_hook(post_text, topic)
        # Render images BEFORE asking for approval, so user sees the actual carousel
        try:
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            paths = generate_carousel_images(slides, topic, timestamp)
            print(f"[carousel_job] Rendered {len(paths)} slides for preview")
        except Exception as e:
            print(f"[carousel_job] Render failed: {e}")
            send_notification(f"Carousel render failed: {e}")
            return

        if AUTO_APPROVE:
            action = "approve"
            send_notification(f"AUTO-APPROVED CAROUSEL\nTopic: {topic}\n{len(paths)} slides")
            break
        action = send_carousel_for_approval(topic, paths, hook, source)
        if action == "approve":
            break
        if action == "regenerate":
            if attempt < MAX_REGENERATIONS:
                send_notification("Regenerating carousel...")
                continue
            send_notification("Max regenerations. Discarding carousel.")
            log_topic_used(topic, source)
            return
        if action == "discard":
            log_topic_used(topic, source)
            return

    # Upload + post to personal profile
    try:
        assets = upload_document(paths)
        if not assets:
            raise RuntimeError("Carousel upload returned empty asset list")
        print(f"[carousel_job] Uploaded {len(assets)} assets (personal)")

        post_urn = create_post(hook, assets)
        print(f"[carousel_job] Posted carousel (personal): {post_urn}")
        save_post(post_urn, topic + " [carousel]", hook, ",".join(paths))
        log_topic_used(topic, source)
        send_notification(f"CAROUSEL POSTED to personal LinkedIn ({len(assets)} slides)!\nTopic: {topic}")
        try:
            from content_generator import generate_first_comment
            from linkedin_client import post_first_comment
            fc = generate_first_comment(hook)
            if fc:
                post_first_comment(post_urn, fc)
        except Exception:
            pass
    except Exception as e:
        print(f"[carousel_job] Failed (personal): {e}")
        send_notification(f"Carousel failed (personal): {e}")

    # Cross-post to Influnexus company page.
    # Path A: direct LinkedIn org API (requires Community Management API approval).
    # Path B: Buffer relay (free, works now). Posts slide 1 + full caption.
    from linkedin_client import _org_urn
    org_urn = _org_urn()
    if org_urn:
        try:
            org_assets = upload_document(paths, owner_urn=org_urn)
            if not org_assets:
                raise RuntimeError("Org upload returned empty asset list")
            print(f"[carousel_job] Uploaded {len(org_assets)} assets (company)")
            org_post_urn = create_post(hook, org_assets, author_urn=org_urn)
            print(f"[carousel_job] Posted carousel (company): {org_post_urn}")
            save_post(org_post_urn, topic + " [carousel/company]", hook, ",".join(paths))
            send_notification(f"CAROUSEL POSTED to Influnexus company page!")
        except Exception as e:
            print(f"[carousel_job] Failed (company direct): {e}")
            send_notification(f"Carousel company-direct failed: {e}")

    # Buffer relay disabled — Buffer integration dropped. Company page posts via direct API only.
    # To re-enable: set BUFFER_ACCESS_TOKEN in .env and uncomment buffer_client import.


def _schedule_carousel(topic_data, post_text, delay_min=30):
    # Use tz-aware UTC so APScheduler doesn't misinterpret naive datetimes as local (IST)
    run_at = datetime.now(timezone.utc) + timedelta(minutes=delay_min)
    scheduler.add_job(
        carousel_job,
        trigger=DateTrigger(run_date=run_at, timezone=timezone.utc),
        kwargs={"topic_data": topic_data, "post_text": post_text},
        id=f"carousel_{run_at.timestamp()}",
        replace_existing=False,
        misfire_grace_time=3600,  # fire even if 1h late (e.g. after restart)
    )
    send_notification(f"Carousel scheduled for {run_at.strftime('%H:%M UTC')}")
    print(f"[schedule] carousel_job at {run_at.isoformat()}")


# ============================================================
# SLOT DISPATCHERS
# ============================================================
def slot_a_job():
    """9:30 AM IST — single AI/tech post: long-form text caption + carousel attached (one LinkedIn doc post)."""
    print(f"[slot_a 09:30 IST] ai_tech_carousel_job (text+carousel unified)")
    ai_tech_carousel_job()


def slot_evening_ai_tech_job():
    """7:30 PM IST daily — second AI/Tech carousel (fresh topic), Higgsfield nano_banana + Twitter."""
    print(f"[slot_evening 19:30 IST] ai_tech_carousel_job")
    ai_tech_carousel_job()


def slot_afternoon_job():
    """12:30 PM IST daily — real estate carousel every day."""
    print(f"[slot_afternoon 12:30 IST] real_estate_job (daily)")
    real_estate_job()


# ============================================================
# STARTUP CATCH-UP — fire missed carousel on restart
# ============================================================
def _startup_carousel_catchup():
    """If no carousel posted in last 24h, schedule one 90 seconds after startup.
    Compensates for replace_existing=True resetting cron next_run_time on restart."""
    if _POSTNOW_ACTIVE:
        print("[catchup] postnow active — skipping catchup to avoid approval collision")
        return
    from database import get_conn
    with get_conn() as conn:
        row = conn.execute(
            "SELECT posted_at FROM posts WHERE topic LIKE '%carousel%' ORDER BY posted_at DESC LIMIT 1"
        ).fetchone()
    if row:
        last = datetime.fromisoformat(row["posted_at"])
        gap = datetime.utcnow() - last
        if gap.total_seconds() < 14 * 3600:  # < 14h = posted today (2 slots max ~9h apart)
            print(f"[catchup] Carousel posted {gap} ago — no catch-up needed")
            return
    print("[catchup] No carousel in 14h — scheduling catch-up in 3 min")
    run_at = datetime.now(timezone.utc) + timedelta(seconds=180)
    scheduler.add_job(
        carousel_job,
        trigger=DateTrigger(run_date=run_at, timezone=timezone.utc),
        id="carousel_catchup",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )
    send_notification("🎠 No carousel in 14h — catch-up firing in 90s.")


# ============================================================
# COMMENT MONITOR
# ============================================================
def comment_job():
    now = datetime.utcnow().isoformat()
    print(f"[{now}] comment_job start")
    try:
        monitor_comments()
    except Exception as e:
        print(f"[comment_job] Error: {e}")
    # Lead detection + DM sending
    try:
        from lead_detector import run as run_leads
        run_leads()
    except Exception as e:
        print(f"[lead_detector] Error: {e}")
    # Proactive commenting on other creators' posts (capped at 8/day)
    try:
        from proactive_commenter import run as proactive_comment
        proactive_comment()
    except Exception as e:
        print(f"[proactive_commenter] Error: {e}")


def real_estate_job(_retry: int = 0):
    """
    12:30 PM IST (07:00 UTC) on alternate days (even day-of-year):
    Full pipeline: generate content + backgrounds + composite → Telegram approval → post.

    Set RE_PROJECTS in .env as comma-separated list for daily rotation.
    Falls back to a curated default list if not set.
    """
    from pathlib import Path
    now = datetime.utcnow().isoformat()
    print(f"[{now}] real_estate_job start")

    if not _network_alive():
        print("[real_estate_job] network down — rescheduling in 30 min")
        _reschedule(real_estate_job, 30, _retry)
        return

    # Higgsfield pre-flight — fail fast before spending LLM quota
    try:
        from higgsfield_bg import check_session as _hf_check
        ok, reason = _hf_check()
        if not ok:
            send_notification(f"🚨 RE carousel skipped — {reason}")
            print(f"[real_estate_job] {reason}")
            return
    except Exception as e:
        print(f"[real_estate_job] HF pre-flight error (non-fatal): {e}")

    # Project rotation from env or default curated list
    _default_projects = [
        "DLF The Dahlias, New Delhi",
        "Lodha Malabar, Mumbai",
        "Godrej BKC, Mumbai",
        "Prestige Raintree Park, Bangalore",
        "Sobha Neopolis, Bangalore",
        "Emaar The Oasis, Dubai",
        "Damac Lagoons, Dubai",
    ]
    env_projects = [p.strip() for p in os.getenv("RE_PROJECTS", "").split(",") if p.strip()]
    projects = env_projects if env_projects else _default_projects

    # Rotate by day-of-year
    day_idx = datetime.utcnow().timetuple().tm_yday
    project_name = projects[day_idx % len(projects)]

    send_notification(
        f"🏙️ *Daily Real-Estate Carousel*\n"
        f"Project: _{project_name}_\n"
        f"Generating 7 slides + premium backgrounds..."
    )

    def _notify(msg):
        send_notification(msg)
        print(f"[real_estate_job] {msg}")

    try:
        from real_estate_pipeline import run_full_pipeline
        jpgs, slides, caption, cost = run_full_pipeline(project_name, progress_cb=_notify)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        send_notification(f"❌ Pipeline failed:\n{e}")
        print(f"[real_estate_job] Error: {e}\n{tb}")
        return

    from real_estate_compositor import PALETTE_ORDER
    import datetime as _dt
    _day = _dt.datetime.now().timetuple().tm_yday
    _palette = PALETTE_ORDER[_day % len(PALETTE_ORDER)]
    send_notification(
        f"✅ Carousel ready!\n"
        f"🎨 Palette: {_palette}\n"
        f"💳 LLM cost: ${cost['cost_usd']:.4f} "
        f"({cost['input_tokens']}↑ {cost['output_tokens']}↓ tokens)\n"
        f"🖼️ Backgrounds: {cost.get('bg_source', 'Pollinations.ai (free)')}"
    )

    action = send_carousel_for_approval(
        topic=project_name,
        paths=[str(p) for p in jpgs],
        hook=caption[:300],
        source="real_estate_daily",
    )

    if action != "approve":
        print(f"[real_estate_job] Not approved ({action}) — skipping post.")
        return

    try:
        from linkedin_client import upload_carousel_images, create_post as li_post
        assets  = upload_carousel_images([str(p) for p in jpgs])
        post_id = li_post(caption, media=assets)
        send_notification(f"✅ Real-estate carousel posted!\n{project_name}\nPost ID: {post_id}")
        print(f"[real_estate_job] Posted: {post_id}")
    except Exception as e:
        send_notification(f"❌ LinkedIn post failed:\n{e}")
        print(f"[real_estate_job] Error: {e}")


# ============================================================
# MARKETING CAROUSEL JOB — daily 5:30 PM IST
# 35 verified Indian D2C products — tracks recently used in DB,
# always picks the least-recently-used product so no repeat within ~35 days.
# Override: set MK_PRODUCTS in .env as JSON array.
# ============================================================

# All product details verified from brand websites / Amazon India (June 2026).
# Price = MRP listed on brand.com at time of writing.
_DEFAULT_MK_PRODUCTS = [
    # ── Skincare ──────────────────────────────────────────────────────────────
    {"brand": "Pilgrim", "product": "10% Vitamin C Face Serum", "category": "Skincare", "archetype": "E",
     "usps": "10% Vitamin C + 1% Niacinamide, Korean beauty tech, visible glow in 7 days, dermatologist tested",
     "price": "Rs.479"},
    {"brand": "Minimalist", "product": "2% Salicylic Acid Serum", "category": "Skincare", "archetype": "E",
     "usps": "2% Salicylic acid + LHA, unclogs pores, oil control, pH-balanced, fragrance-free",
     "price": "Rs.399"},
    {"brand": "Dot & Key", "product": "Watermelon Glow Sunscreen SPF 50", "category": "Skincare", "archetype": "D",
     "usps": "SPF 50 PA++++, no white cast, dewy finish, antioxidant-rich watermelon extract, sweat-proof",
     "price": "Rs.595"},
    {"brand": "Plum", "product": "Green Tea Pore Cleansing Face Wash", "category": "Skincare", "archetype": "B",
     "usps": "Green tea antioxidants, controls oil, SLS-free, vegan certified, pH-balanced for oily skin",
     "price": "Rs.259"},
    {"brand": "Foxtale", "product": "Retinol 0.3% Night Serum", "category": "Skincare", "archetype": "E",
     "usps": "0.3% Retinol + Bakuchiol, reduces wrinkles, boosts collagen, dermatologist formulated",
     "price": "Rs.649"},
    {"brand": "Derma Co", "product": "1% Hyaluronic Acid Serum", "category": "Skincare", "archetype": "E",
     "usps": "1% Hyaluronic acid 3 molecular weights, 72-hour hydration, clinically proven plumping",
     "price": "Rs.449"},
    # ── Haircare ──────────────────────────────────────────────────────────────
    {"brand": "Mamaearth", "product": "Onion Hair Oil", "category": "Haircare", "archetype": "B",
     "usps": "Onion + Redensyl, clinically proven 96% hair fall reduction, paraben-free, dermatologist tested",
     "price": "Rs.349"},
    {"brand": "Traya", "product": "Hair Ras Ayurvedic Oil", "category": "Haircare", "archetype": "B",
     "usps": "Shatavari + Bhringraj + 17 Ayurvedic herbs, clinically studied, subscription-based personalised",
     "price": "Rs.599"},
    {"brand": "Wow Skin Science", "product": "Apple Cider Vinegar Shampoo", "category": "Haircare", "archetype": "B",
     "usps": "Apple cider vinegar, clears scalp buildup, DHT blocker, sulphate & paraben-free, pH-balanced",
     "price": "Rs.399"},
    {"brand": "Pilgrim", "product": "Volcanic Lava Scalp Scrub", "category": "Haircare", "archetype": "C",
     "usps": "Volcanic lava + salicylic acid, exfoliates scalp, reduces dandruff, K-beauty formula",
     "price": "Rs.449"},
    # ── Makeup ────────────────────────────────────────────────────────────────
    {"brand": "Sugar Cosmetics", "product": "Mettle Transfer-proof Lipstick", "category": "Makeup", "archetype": "A",
     "usps": "12-hour matte stay, transfer-proof formula, 30+ shades, vegan & cruelty-free",
     "price": "Rs.599"},
    {"brand": "Colorbar", "product": "Full Cover Foundation", "category": "Makeup", "archetype": "C",
     "usps": "24-hour full coverage, SPF 30, 40 shades, buildable formula, dermatologist tested",
     "price": "Rs.795"},
    {"brand": "MyGlamm", "product": "Lit Liquid Matte Lipstick", "category": "Makeup", "archetype": "A",
     "usps": "Ultra matte liquid, 16-hour stay, 25 shades, enriched with Vitamin E, non-drying formula",
     "price": "Rs.449"},
    {"brand": "Nykaa Cosmetics", "product": "SKINgenius Foundation", "category": "Makeup", "archetype": "C",
     "usps": "Buildable coverage, 12-hour stay, SPF 15, 25 inclusive shades, skincare-infused formula",
     "price": "Rs.999"},
    # ── Men Grooming ──────────────────────────────────────────────────────────
    {"brand": "Bombay Shaving Company", "product": "Beard Growth Serum", "category": "Men Grooming", "archetype": "C",
     "usps": "Redensyl 3% + Anagain + Caffeine, 90-day clinical results, stimulates dormant follicles",
     "price": "Rs.799"},
    {"brand": "Beardo", "product": "Beard & Hair Growth Oil", "category": "Men Grooming", "archetype": "C",
     "usps": "11 natural oils blend, Redensyl, promotes beard density, non-greasy, dermatologist approved",
     "price": "Rs.449"},
    {"brand": "The Man Company", "product": "Charcoal Face Wash", "category": "Men Grooming", "archetype": "C",
     "usps": "Activated charcoal + tea tree, deep pore cleansing, oil control, SLS-free, paraben-free",
     "price": "Rs.299"},
    # ── Wellness & Nutrition ──────────────────────────────────────────────────
    {"brand": "Oziva", "product": "Plant-Based Protein", "category": "Fitness Nutrition", "archetype": "E",
     "usps": "26g complete plant protein, Ayurvedic herbs, Informed Sport certified, no artificial sweeteners",
     "price": "Rs.1499"},
    {"brand": "Kapiva", "product": "Shilajit Gold Resin", "category": "Ayurvedic Wellness", "archetype": "C",
     "usps": "85+ ionic minerals, pure Himalayan source, 500mg serving, GMP certified, no additives",
     "price": "Rs.999"},
    {"brand": "HK Vitals", "product": "Skin Radiance Collagen Powder", "category": "Beauty Nutrition", "archetype": "D",
     "usps": "5000mg hydrolysed marine collagen, Vitamin C + E, reduces wrinkles, 90-day supply",
     "price": "Rs.1199"},
    {"brand": "Fast&Up", "product": "Charge Effervescent Vitamin C", "category": "Immunity", "archetype": "F",
     "usps": "1000mg Vitamin C + Zinc, effervescent absorption, 10 flavours, antioxidant formula",
     "price": "Rs.599"},
    {"brand": "Wellbeing Nutrition", "product": "Daily Greens Powder", "category": "Nutrition", "archetype": "B",
     "usps": "75 farm-fresh greens & veggies, adaptogens, digestive enzymes, no fillers, cold-processed",
     "price": "Rs.1299"},
    # ── Femcare & Personal Care ───────────────────────────────────────────────
    {"brand": "Nua", "product": "Customised Period Care Kit", "category": "Femcare", "archetype": "D",
     "usps": "Personalised flow-based kit, rash-free certified pads, sustainable packaging, free shipping",
     "price": "Rs.189"},
    {"brand": "Sirona", "product": "Menstrual Cup", "category": "Femcare", "archetype": "D",
     "usps": "Medical-grade silicone, 12-hour protection, reusable 10 years, zero leaks, gynaecologist approved",
     "price": "Rs.399"},
    # ── Body Care ─────────────────────────────────────────────────────────────
    {"brand": "Plum BodyLovin'", "product": "Hawaiian Rumba Body Lotion", "category": "Body Care", "archetype": "F",
     "usps": "Pineapple + coconut butter, 24-hour moisture, light non-sticky texture, vegan, cruelty-free",
     "price": "Rs.399"},
    {"brand": "mCaffeine", "product": "Coffee Body Scrub", "category": "Body Care", "archetype": "F",
     "usps": "Arabica coffee exfoliation, removes tan, walnut shell particles, skin-brightening, SLS-free",
     "price": "Rs.449"},
    {"brand": "Arata", "product": "Zero Chemicals Body Wash", "category": "Body Care", "archetype": "B",
     "usps": "Zero sulphates/parabens/silicones, plant-based surfactants, Ayurvedic botanicals, biodegradable",
     "price": "Rs.549"},
    # ── Fragrance ─────────────────────────────────────────────────────────────
    {"brand": "Sar uski Raza", "product": "Baarish Attar", "category": "Fragrance", "archetype": "A",
     "usps": "Pure petrichor distillate, 100% alcohol-free, clay-based aging, 100ml, lasts 8+ hours on skin",
     "price": "Rs.699"},
    {"brand": "Bella Vita Luxury", "product": "Nouveau Eau De Parfum", "category": "Fragrance", "archetype": "A",
     "usps": "Long-lasting EDP, French-inspired notes, 100ml, 12-hour longevity, paraben-free formula",
     "price": "Rs.899"},
    # ── Home & Lifestyle ──────────────────────────────────────────────────────
    {"brand": "Soulflower", "product": "Lavender Essential Oil", "category": "Aromatherapy", "archetype": "D",
     "usps": "100% pure therapeutic grade, steam distilled, GC-MS tested, undiluted, ECOCERT certified",
     "price": "Rs.299"},
    {"brand": "Bombay Hemp Company", "product": "Hemp Seed Face Oil", "category": "Skincare", "archetype": "B",
     "usps": "Cold-pressed hemp seed oil, omega 3-6-9 balance, comedogenic rating 0, suitable all skin types",
     "price": "Rs.799"},
    # ── Tech & Accessories ────────────────────────────────────────────────────
    {"brand": "Noise", "product": "Buds VS104 TWS Earbuds", "category": "Consumer Tech", "archetype": "C",
     "usps": "40h total battery, ANC, 10mm drivers, IP55 waterproof, quad-mic ENC, 10-min charge = 3h",
     "price": "Rs.1499"},
    {"brand": "boAt", "product": "Airdopes 141 TWS", "category": "Consumer Tech", "archetype": "F",
     "usps": "42h playback, BEAST mode 40ms low latency, IPX4, 8mm drivers, instant pairing",
     "price": "Rs.999"},
    {"brand": "Pebble", "product": "Cosmos X2 Smartwatch", "category": "Consumer Tech", "archetype": "C",
     "usps": "1.96\" AMOLED, 7-day battery, 100+ sports modes, SpO2 + stress monitor, BT calling",
     "price": "Rs.1499"},
    # ── Food & Beverage ───────────────────────────────────────────────────────
    {"brand": "Sleepy Owl", "product": "Original Cold Brew Coffee", "category": "Beverages", "archetype": "F",
     "usps": "Cold brewed 16 hours, Arabica beans, no sugar added, 200ml ready-to-drink, 6 flavours",
     "price": "Rs.120"},
    {"brand": "The Whole Truth", "product": "Protein Bar", "category": "Health Snacking", "archetype": "E",
     "usps": "20g protein, no added sugar, no hidden ingredients, 100% transparent labels, 10 flavours",
     "price": "Rs.100"},
]


def _pick_mk_product(products: list) -> dict:
    """
    Pick the product not used in the longest time.
    Tracks usage in the posts DB table via topic field.
    Falls back to random if DB lookup fails.
    """
    try:
        from database import get_conn
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT topic FROM posts WHERE topic LIKE '%[marketing%' ORDER BY posted_at DESC LIMIT 60"
            ).fetchall()
        used_labels = [r["topic"].split(" [")[0] for r in rows]
        # Score each product: 0 = never used, positive = used N runs ago
        def _score(p):
            label = f"{p['brand']} — {p['product']}"
            try:
                return used_labels.index(label) + 1  # higher = used more recently
            except ValueError:
                return 0  # never used — highest priority
        products_sorted = sorted(products, key=_score)
        # Among tied lowest-score (never used), pick random for variety
        min_score = _score(products_sorted[0])
        candidates = [p for p in products_sorted if _score(p) == min_score]
        import random as _random
        return _random.choice(candidates)
    except Exception as e:
        print(f"[marketing] DB pick failed ({e}), random fallback")
        import random as _random
        return _random.choice(products)


def marketing_carousel_job(_retry: int = 0):
    """
    Daily 5:30 PM IST (12:00 UTC) — peak LinkedIn evening traffic slot:
    Auto-generate product marketing carousel → Telegram approval → post to LinkedIn.
    Picks least-recently-used product from verified pool — no repeats within ~35 days.
    Override: set MK_PRODUCTS in .env as JSON array of brief dicts.
    """
    now = datetime.utcnow().isoformat()
    print(f"[{now}] marketing_carousel_job start")
    if not _network_alive():
        print("[marketing_carousel_job] network down — rescheduling in 30 min")
        _reschedule(marketing_carousel_job, 30, _retry)
        return

    # Higgsfield pre-flight — fail fast before spending LLM quota
    try:
        from higgsfield_bg import check_session as _hf_check
        ok, reason = _hf_check()
        if not ok:
            send_notification(f"🚨 Marketing carousel skipped — {reason}")
            print(f"[marketing_carousel_job] {reason}")
            return
    except Exception as e:
        print(f"[marketing_carousel_job] HF pre-flight error (non-fatal): {e}")

    # Product pool — env override or verified defaults
    env_products_raw = os.getenv("MK_PRODUCTS", "").strip()
    if env_products_raw:
        import json as _json
        try:
            products = _json.loads(env_products_raw)
        except Exception:
            products = _DEFAULT_MK_PRODUCTS
    else:
        products = _DEFAULT_MK_PRODUCTS

    brief = _pick_mk_product(products)

    label = f"{brief['brand']} — {brief['product']}"
    send_notification(
        f"🎨 *Marketing Carousel*\n"
        f"Product: _{label}_\n"
        f"Category: {brief.get('category','')}\n"
        f"Generating 7 slides..."
    )

    def _notify(msg):
        send_notification(msg)
        print(f"[marketing_carousel_job] {msg}")

    try:
        from marketing_pipeline import run_full_pipeline
        import datetime as _dt
        run_id = f"auto_{_dt.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
        jpgs, slides_data, caption, cost = run_full_pipeline(brief, run_id, progress_cb=_notify)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        send_notification(f"❌ Marketing pipeline failed:\n{e}")
        print(f"[marketing_carousel_job] Error: {e}\n{tb}")
        return

    palette = slides_data.get("palette", "?")
    send_notification(
        f"✅ Carousel ready!\n"
        f"🎨 Palette: {palette}\n"
        f"💳 Cost: ${cost['cost_usd']:.4f}"
    )

    action = send_carousel_for_approval(
        topic=label,
        paths=[str(p) for p in jpgs],
        hook=caption[:300],
        source="marketing_auto",
    )

    if action != "approve":
        print(f"[marketing_carousel_job] Not approved ({action}) — skipping.")
        return

    # Post to personal profile
    try:
        from linkedin_client import upload_carousel_images, create_post as li_post
        assets = upload_carousel_images([str(p) for p in jpgs])
        post_id = li_post(caption, media=assets)
        save_post(post_id, label + " [marketing-carousel]", caption, ",".join(str(p) for p in jpgs))
        send_notification(f"✅ Marketing carousel posted to LinkedIn!\n{label}\nPost ID: {post_id}")
        print(f"[marketing_carousel_job] Posted personal: {post_id}")
    except Exception as e:
        send_notification(f"❌ LinkedIn post failed:\n{e}")
        print(f"[marketing_carousel_job] Error: {e}")
        return

    # Cross-post to Influnexus company page (direct org API)
    from linkedin_client import _org_urn
    org_urn = _org_urn()
    if org_urn:
        try:
            from linkedin_client import upload_carousel_images, create_post as li_post
            org_assets = upload_carousel_images([str(p) for p in jpgs], owner_urn=org_urn)
            if org_assets:
                org_post_id = li_post(caption, media=org_assets, author_urn=org_urn)
                save_post(org_post_id, label + " [marketing-carousel/company]", caption, ",".join(str(p) for p in jpgs))
                send_notification(f"✅ Also posted to Influnexus company page!")
                print(f"[marketing_carousel_job] Posted company: {org_post_id}")
        except Exception as e:
            print(f"[marketing_carousel_job] Company post failed: {e}")
            send_notification(f"⚠️ Company page post failed: {e}")

    # Buffer relay disabled — company page posts via direct LinkedIn API only.


# ============================================================
# AI/TECH CAROUSEL JOB — Higgsfield nano_banana (FREE-first cascade, 0cr best case)
# Runs 2x daily: paired w/ morning text post (same topic) + standalone evening slot.
# Posts to LinkedIn (personal+company) AND Twitter/X (image tweet).
# ============================================================
def ai_tech_carousel_job(topic_data=None, post_text=None, _retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] ai_tech_carousel_job start (retry={_retry})")
    if not _network_alive():
        print("[ai_tech_carousel_job] network down — rescheduling in 30 min")
        _reschedule(ai_tech_carousel_job, 30, _retry, {"topic_data": topic_data, "post_text": post_text})
        return

    # Higgsfield pre-flight — fail fast before spending LLM quota
    try:
        from higgsfield_bg import check_session as _hf_check
        ok, reason = _hf_check()
        if not ok:
            send_notification(f"🚨 AI/Tech carousel skipped — {reason}")
            print(f"[ai_tech_carousel_job] {reason}")
            return
    except Exception as e:
        print(f"[ai_tech_carousel_job] HF pre-flight error (non-fatal): {e}")

    topic, source = (None, None)
    if topic_data:
        topic, source = topic_data["title"], topic_data["source"]
    else:
        try:
            picked = get_best_topic()
            if picked:
                topic, source = picked["title"], picked["source"]
        except Exception as e:
            print(f"[ai_tech_carousel_job] topic pick failed: {e}")
    if not topic:
        print("[ai_tech_carousel_job] no topic — skipping")
        return
    if not post_text:
        try:
            post_text = generate_post(topic)
        except Exception as e:
            print(f"[ai_tech_carousel_job] post_text gen failed (non-fatal): {e}")
            post_text = topic

    send_notification(f"🤖 *AI/Tech Carousel*\nTopic: _{topic}_\nGenerating 7 slides (Higgsfield nano_banana)...")

    def _notify(msg):
        send_notification(msg)
        print(f"[ai_tech_carousel_job] {msg}")

    try:
        from ai_tech_pipeline import run_ai_tech_pipeline, generate_caption_ab, with_utm
        import datetime as _dt
        run_id = f"auto_{_dt.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
        jpgs, slides_data, _caption_unused, cost = run_ai_tech_pipeline(topic, post_text, run_id, progress_cb=_notify)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        send_notification(f"❌ AI/Tech carousel pipeline failed:\n{e}")
        print(f"[ai_tech_carousel_job] Error: {e}\n{tb}")
        return

    # ── Caption hook A/B — highest-leverage scroll-stop element ───────────────
    from telegram_bot import send_ab_for_approval
    from database import save_carousel_meta, save_carousel_hook_ab
    try:
        cap_a, cap_b, style_a, style_b = generate_caption_ab(slides_data, topic, post_text)
    except Exception as e:
        print(f"[ai_tech_carousel_job] caption A/B gen failed, single caption fallback: {e}")
        cap_a, cap_b, style_a, style_b = _caption_unused, _caption_unused, "bold_stat", "bold_stat"

    chosen_caption, chosen_style = send_ab_for_approval(topic, cap_a, cap_b, style_a, style_b)
    if not chosen_caption:
        print("[ai_tech_carousel_job] caption A/B discarded — skipping.")
        return

    # UTM-tag any influnexus.com mention so LinkedIn vs Twitter clicks attribute back to this run
    tagged_url = with_utm("https://influnexus.com", source="linkedin", campaign=f"aitech-{run_id}")
    caption = chosen_caption.replace("influnexus.com", tagged_url)

    send_notification(f"✅ AI/Tech carousel ready!\n💳 LLM cost: ${cost['cost_usd']:.4f}\n(images via nano_banana — 0cr best case)")

    action = send_carousel_for_approval(
        topic=topic,
        paths=[str(p) for p in jpgs],
        hook=caption[:300],
        source="ai_tech_auto",
    )
    if action != "approve":
        print(f"[ai_tech_carousel_job] Not approved ({action}) — skipping.")
        return

    post_id = None
    try:
        from linkedin_client import upload_carousel_images, create_post as li_post
        assets = upload_carousel_images([str(p) for p in jpgs])
        post_id = li_post(caption, media=assets)
        save_post(post_id, topic + " [ai-tech-carousel]", caption, ",".join(str(p) for p in jpgs))
        send_notification(f"✅ AI/Tech carousel posted to LinkedIn!\nPost ID: {post_id}")
        print(f"[ai_tech_carousel_job] Posted personal: {post_id}")
    except Exception as e:
        send_notification(f"❌ LinkedIn post failed:\n{e}")
        print(f"[ai_tech_carousel_job] Error: {e}")
        return

    # ── Performance feedback loop + hook A/B record ───────────────────────────
    try:
        save_carousel_meta(post_id, "ai_tech", slides_data.get("palette", "tech"), "ai_tech", topic)
        save_carousel_hook_ab(post_id, cap_a, cap_b, chosen_style)
    except Exception as e:
        print(f"[ai_tech_carousel_job] meta/AB save failed (non-fatal): {e}")

    try:
        from linkedin_client import upload_carousel_images, create_post as li_post, _org_urn
        org_urn = _org_urn()
        if org_urn:
            org_assets = upload_carousel_images([str(p) for p in jpgs], owner_urn=org_urn)
            if org_assets:
                org_post_id = li_post(caption, media=org_assets, author_urn=org_urn)
                save_post(org_post_id, topic + " [ai-tech-carousel/company]", caption, ",".join(str(p) for p in jpgs))
                send_notification("✅ Also posted to Influnexus company page!")
                print(f"[ai_tech_carousel_job] Posted company: {org_post_id}")
    except Exception as e:
        print(f"[ai_tech_carousel_job] Company post failed: {e}")

    # ── Twitter — staggered 1.5h, cover image + reply-thread unpacking slides ─
    try:
        from twitter_client import ENABLED as TWITTER_ENABLED
        if TWITTER_ENABLED:
            slide_insights = []
            for s in slides_data.get("slides", []):
                headline = (s.get("headline") or "").replace("\n", " ").strip()
                body = (s.get("body") or "").strip()
                if headline or body:
                    slide_insights.append(f"{headline} — {body}".strip(" —"))
            tw_jpgs = [str(p) for p in jpgs]
            run_at = datetime.now(timezone.utc) + timedelta(hours=1.5)
            scheduler.add_job(
                _post_ai_tech_twitter_thread,
                trigger=DateTrigger(run_date=run_at, timezone=timezone.utc),
                args=[caption, tw_jpgs[0] if tw_jpgs else None, slide_insights],
                id=f"tw_thread_{run_id}",
                misfire_grace_time=3600,
                replace_existing=True,
            )
            send_notification(f"🐦 Twitter thread scheduled +1.5h (staggered, organic feel) — {run_at.strftime('%H:%M UTC')}")
    except Exception as tw_e:
        print(f"[Twitter] AI/Tech carousel schedule error: {tw_e}")


def _post_ai_tech_twitter_thread(caption, cover_image, slide_insights):
    """Fired by scheduler ~1.5h after LinkedIn post — staggered for organic feel."""
    try:
        from twitter_client import post_thread_with_cover_image
        tw = post_thread_with_cover_image(caption, cover_image, slide_insights, hashtags="#AI #TechNews #BuildInPublic")
        if tw["ok"]:
            send_notification(f"🐦 Twitter cover+thread posted ({len(tw['tweet_ids'])} tweets)")
        else:
            print(f"[Twitter] AI/Tech thread failed: {tw['error']}")
    except Exception as e:
        print(f"[Twitter] AI/Tech thread post error: {e}")


# ============================================================
# COMPETITOR MONITOR — Monday 7:00 AM IST (01:30 UTC)
# Checks 5 competitor feeds for viral/high-signal content.
# Sends Telegram alert with steal-worthy angles.
# ============================================================
def competitor_monitor_job():
    print(f"[{datetime.utcnow().isoformat()}] competitor_monitor_job start")
    try:
        from competitor_monitor import run as run_monitor, send_alert
        alerts = run_monitor()
        if alerts:
            send_alert(alerts)
            print(f"[competitor_monitor] {len(alerts)} alerts sent")
        else:
            print("[competitor_monitor] No high-signal content this week")
    except Exception as e:
        print(f"[competitor_monitor_job] Error: {e}")


# ============================================================
# LONG-FORM POST JOB — 1st of every month, 8:00 AM IST (02:30 UTC)
# 400-word educational deep-dive. LinkedIn treats these as articles.
# High save rate = algorithm boost for entire month.
# ============================================================
def long_form_post_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] long_form_post_job start")
    if not _network_alive():
        _reschedule(long_form_post_job, 30, _retry)
        return
    try:
        from content_generator import generate_long_form_post
        post_text = generate_long_form_post()
        action = send_draft_for_approval(
            topic="Monthly long-form deep-dive",
            post_text=post_text,
            source="long-form-monthly",
            label="📖 LONG-FORM POST",
        )
        if action == "approve":
            post_urn = create_post(post_text, None)
            save_post(post_urn, "long_form_monthly", post_text, "")
            send_notification("✅ Long-form post published!")
            try:
                from content_generator import generate_first_comment
                from linkedin_client import post_first_comment
                fc = generate_first_comment(post_text)
                if fc:
                    post_first_comment(post_urn, fc)
            except Exception:
                pass
        elif action == "regenerate":
            long_form_post_job(_retry)
    except Exception as e:
        print(f"[long_form_post_job] Error: {e}")
        send_notification(f"❌ Long-form post failed: {e}")


def weekly_report_job():
    print(f"[{datetime.utcnow().isoformat()}] weekly_report_job start")
    try:
        from reports import send_weekly_report, send_weekly_telegram_report
        send_weekly_report()           # email report (existing)
        send_weekly_telegram_report()  # upgraded Telegram summary with best/worst + recommendation
    except Exception as e:
        print(f"[weekly_report_job] Error: {e}")


def re_analytics_job():
    """Every Monday 9:30 AM IST (04:00 UTC) — LinkedIn RE carousel analytics → Telegram."""
    print(f"[{datetime.utcnow().isoformat()}] re_analytics_job start")
    try:
        from real_estate_analytics import build_report, send_to_telegram
        report = build_report()
        send_to_telegram(report)
        print("[re_analytics_job] Analytics sent to Telegram")
    except Exception as e:
        print(f"[re_analytics_job] Error: {e}")


def monthly_strategy_job():
    print(f"[{datetime.utcnow().isoformat()}] monthly_strategy_job start")
    try:
        from reports import send_monthly_strategy_reminder
        send_monthly_strategy_reminder()
    except Exception as e:
        print(f"[monthly_strategy_job] Error: {e}")


# ============================================================
# POLL JOB — weekly, Thursday 11:00 AM IST (05:30 UTC)
# ============================================================
def poll_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] poll_job start")
    if not _network_alive():
        _reschedule(poll_job, 30, _retry)
        return
    try:
        from content_generator import generate_poll
        from linkedin_client import create_poll_post
        poll = generate_poll()
        preamble = poll.get("preamble", "")
        question = poll.get("question", "Quick poll:")
        options = poll.get("options", [])
        if not options:
            print("[poll_job] No options generated")
            return
        action = send_draft_for_approval(
            topic=f"POLL: {question[:60]}",
            post_text=f"{preamble}\n\nQ: {question}\n\n" + "\n".join(f"{chr(65+i)}. {o}" for i, o in enumerate(options)),
            source="poll",
            label="📊 WEEKLY POLL",
        )
        if action == "approve":
            post_urn = create_poll_post(question, options, commentary=preamble)
            save_post(post_urn or "poll_posted", "poll: " + question[:60], preamble, "")
            send_notification(f"📊 Poll posted!\n{question}")
            print(f"[poll_job] Posted: {question[:60]}")
    except Exception as e:
        print(f"[poll_job] Error: {e}")
        send_notification(f"❌ Poll job failed: {e}")


# ============================================================
# CASE STUDY JOB — Tue + Fri 7:00 AM IST (01:30 UTC)
# Posts Influnexus work examples. Direct client acquisition.
# ============================================================
def case_study_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] case_study_job start")
    if not _network_alive():
        _reschedule(case_study_job, 30, _retry)
        return
    try:
        from content_generator import generate_case_study_post
        post_text, label = generate_case_study_post()
        action = send_draft_for_approval(
            topic=f"Case study: {label}",
            post_text=post_text,
            source="case-study",
            label="📁 CASE STUDY",
        )
        if action == "approve":
            post_urn = create_post(post_text, None)
            save_post(post_urn, f"case_study: {label}", post_text, "")
            send_notification(f"✅ Case study posted!\n{label}")
            try:
                from content_generator import generate_first_comment
                from linkedin_client import post_first_comment
                fc = generate_first_comment(post_text)
                if fc:
                    post_first_comment(post_urn, fc)
            except Exception:
                pass
        elif action == "regenerate":
            case_study_job(_retry)
    except Exception as e:
        print(f"[case_study_job] Error: {e}")
        send_notification(f"❌ Case study failed: {e}")


# ============================================================
# PERSONAL STORY JOB — Saturday 9:30 AM IST (04:00 UTC)
# Rohit founder story — highest engagement content type.
# Rotates through 10 story angles, one per week.
# ============================================================
def personal_story_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] personal_story_job start")
    if not _network_alive():
        _reschedule(personal_story_job, 30, _retry)
        return
    try:
        from content_generator import generate_personal_story
        post_text = generate_personal_story()
        action = send_draft_for_approval(
            topic="Personal founder story",
            post_text=post_text,
            source="personal-story",
            label="🙋 PERSONAL STORY",
        )
        if action == "approve":
            post_urn = create_post(post_text, None)
            save_post(post_urn, "personal_story", post_text, "")
            send_notification("✅ Personal story posted!")
            try:
                from content_generator import generate_first_comment
                from linkedin_client import post_first_comment
                fc = generate_first_comment(post_text)
                if fc:
                    post_first_comment(post_urn, fc)
            except Exception:
                pass
        elif action == "regenerate":
            personal_story_job(_retry)
    except Exception as e:
        print(f"[personal_story_job] Error: {e}")
        send_notification(f"❌ Personal story failed: {e}")


# ============================================================
# CONNECTION AUTOMATION JOB — Daily 11:00 AM IST (05:30 UTC)
# Sends 8 targeted connection requests/day to ideal audience.
# Targets: AI founders, D2C brand owners, agency heads, creators.
# Stays under LinkedIn soft limit of 20 invites/day.
# ============================================================
_CONNECTION_TARGETS = [
    # Search keywords → LinkedIn will match profiles
    {"keyword": "AI startup founder India", "note": "Building in AI too — would love to connect and exchange notes."},
    {"keyword": "D2C brand founder India", "note": "Following your brand journey — connecting to stay in touch."},
    {"keyword": "creative director Mumbai Dubai", "note": "Love your work. Connecting from Influnexus — we work at the intersection of AI and production."},
    {"keyword": "content creator LinkedIn India", "note": "Your content stands out. Connecting — I run an AI production studio and this space overlaps."},
    {"keyword": "video production agency founder", "note": "Fellow production founder — keen to connect and share perspectives."},
]

def connection_automation_job():
    """Send 8 personalised connection requests to target profiles."""
    now = datetime.utcnow().isoformat()
    print(f"[{now}] connection_automation_job start")
    if not _network_alive():
        return
    try:
        from linkedin_client import send_connection_request
        from database import get_conn
        # Reload .env so URNs added via /addconnection (which writes .env) are picked up
        load_dotenv(override=True)
        # Load manual URN queue from .env: CONNECTION_URNS=urn:li:person:xxx,urn:li:person:yyy
        urns_raw = os.getenv("CONNECTION_URNS", "").strip()
        if not urns_raw:
            print("[connection_job] No CONNECTION_URNS in .env — skipping. Add target URNs to enable.")
            return
        all_urns = [u.strip() for u in urns_raw.split(",") if u.strip()]
        with get_conn() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS connection_log
                           (urn TEXT PRIMARY KEY, sent_at TEXT)""")
            existing = {r[0] for r in conn.execute("SELECT urn FROM connection_log").fetchall()}
        pending = [u for u in all_urns if u not in existing]
        import random as _r
        _r.shuffle(pending)
        sent = 0
        import random as _r2
        target = _r2.choice(_CONNECTION_TARGETS)
        for urn in pending[:8]:
            ok = send_connection_request(urn, target["note"])
            if ok:
                sent += 1
                with get_conn() as conn:
                    conn.execute("INSERT OR IGNORE INTO connection_log VALUES (?,?)",
                                 (urn, now))
        print(f"[connection_job] Sent {sent} requests")
        if sent > 0:
            send_notification(f"🤝 {sent} connection requests sent today")
        elif pending:
            send_notification("🤝 Connection requests: LinkedIn rate-limited, retrying tomorrow")
    except Exception as e:
        print(f"[connection_job] Error (non-fatal): {e}")


# ============================================================
# REPURPOSE JOB — Sunday 10:00 AM IST (04:30 UTC)
# Takes best text post from last 7 days → generates carousel
# ============================================================
def repurpose_job(_retry: int = 0):
    now = datetime.utcnow().isoformat()
    print(f"[{now}] repurpose_job start")
    if not _network_alive():
        _reschedule(repurpose_job, 30, _retry)
        return
    try:
        from database import get_conn
        # Find best text post from last 7 days by engagement
        with get_conn() as conn:
            row = conn.execute("""
                SELECT p.content, p.topic, p.linkedin_post_id,
                       COALESCE(a.likes,0) + COALESCE(a.comments,0)*3 AS eng
                FROM posts p
                LEFT JOIN analytics_snapshots a ON a.linkedin_post_id = p.linkedin_post_id
                WHERE p.topic NOT LIKE '%carousel%'
                  AND p.topic NOT LIKE '%poll%'
                  AND p.topic NOT LIKE '%case_study%'
                  AND p.posted_at >= datetime('now', '-7 days')
                  AND p.topic NOT LIKE '%repurposed%'
                ORDER BY eng DESC, p.posted_at DESC
                LIMIT 1
            """).fetchone()
        if not row or not row["content"]:
            print("[repurpose_job] No eligible posts found")
            return
        source_text = row["content"]
        source_topic = row["topic"]
        print(f"[repurpose_job] Repurposing: {source_topic[:60]}")
        send_notification(f"♻️ Repurposing top post into carousel:\n{source_topic[:80]}")
        from content_generator import generate_carousel_slides, generate_short_hook
        from carousel_generator import generate_carousel_images, set_brand
        slides = generate_carousel_slides(source_topic, post_text=source_text)
        hook = generate_short_hook(source_text, source_topic)
        brand_key = "influnexus"
        variant_idx = set_brand(brand_key)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        paths = generate_carousel_images(slides, source_topic, ts)
        action = send_carousel_for_approval(
            topic=f"[REPURPOSED] {source_topic}",
            paths=paths,
            hook=hook,
            source="repurpose",
        )
        if action == "approve":
            assets = upload_document(paths)
            post_urn = create_post(hook, assets)
            save_post(post_urn, source_topic + " [repurposed-carousel]", hook, ",".join(paths))
            send_notification(f"✅ Repurposed carousel posted!\n{source_topic[:60]}")
    except Exception as e:
        print(f"[repurpose_job] Error: {e}")
        send_notification(f"❌ Repurpose job failed: {e}")


# ============================================================
# DM FOLLOWUP JOB — daily 08:00 AM IST (02:30 UTC)
# Sends Day-4 + Day-7 followups to unanswered DMs
# ============================================================
def dm_followup_job():
    print(f"[{datetime.utcnow().isoformat()}] dm_followup_job start")
    try:
        from database import get_dm_followups_due, mark_dm_followup_sent
        from content_generator import generate_dm_followup
        from linkedin_client import send_message, send_connection_request
        due = get_dm_followups_due()
        if not due:
            return
        print(f"[dm_followup] {len(due)} followups due")
        for item in due[:3]:  # max 3/day
            row = item["row"]
            followup_num = item["followup"]
            author = row["author_name"]
            p_urn = row["profile_urn"] or ""
            msg = generate_dm_followup(row["dm1_text"], author, item["days"], followup_num)
            if not msg:
                continue
            action = send_draft_for_approval(
                topic=f"Follow-up #{followup_num} → {author} (day {item['days']})",
                post_text=msg,
                source="dm-followup",
                label=f"📩 DM FOLLOWUP #{followup_num}",
            )
            if action == "approve":
                sent = False
                if p_urn.startswith("urn:li:person:"):
                    try:
                        sent = send_message(p_urn, msg)
                    except Exception:
                        pass
                    if not sent:
                        sent = send_connection_request(p_urn, msg[:290])
                if sent:
                    mark_dm_followup_sent(row["id"], followup_num)
                    send_notification(f"✅ Follow-up #{followup_num} sent to {author}")
    except Exception as e:
        print(f"[dm_followup_job] Error: {e}")


# ============================================================
# FOLLOWER TRACKING JOB — weekly Monday with analytics
# ============================================================
def follower_tracking_job():
    """
    Weekly follower tracking. LinkedIn API v2/me returns 403 (missing r_basicprofile scope).
    Fallback: prompt user to log count manually via /setfollowers, then show growth vs last week.
    Re-auth with r_basicprofile scope to fix automatically.
    """
    print(f"[{datetime.utcnow().isoformat()}] follower_tracking_job start")
    try:
        from database import get_follower_growth
        growth = get_follower_growth()
        if growth and growth.get("connections"):
            count = growth["connections"]
            delta = growth.get("conn_delta", 0)
            sign  = "+" if delta >= 0 else ""
            send_notification(
                f"📈 *Weekly Growth Check*\n"
                f"Last logged connections: {count:,} ({sign}{delta} vs prev week)\n\n"
                f"Open LinkedIn app → check current count → send:\n"
                f"`/setfollowers <your_current_count>`"
            )
        else:
            send_notification(
                f"📊 *Weekly Growth Check*\n"
                f"No follower data yet.\n\n"
                f"Open LinkedIn app → Profile → connections count → send:\n"
                f"`/setfollowers <count>`\n\n"
                f"_Note: LinkedIn API needs re-auth for auto-tracking. Run `python3.11 auth_setup.py` to fix._"
            )
        print(f"[follower_tracking] Prompted user to log follower count")
    except Exception as e:
        print(f"[follower_tracking_job] Error: {e}")


# ============================================================
# CREATOR CACHE REFRESH — 6:30 AM + 6:30 PM IST (01:00 + 13:00 UTC)
# Scrapes recent posts from tracked creators, extracts hook patterns.
# Feeds into generate_post() via creator_research.get_creator_intel().
# ============================================================
def creator_cache_refresh_job():
    """Refresh creator hook pattern cache."""
    try:
        from creator_research import refresh_creator_cache
        refresh_creator_cache()
    except Exception as e:
        print(f"[creator_cache] {e}")


# TOKEN EXPIRY ALERT — daily 08:30 AM IST (03:00 UTC)
# Warns 7 days before LinkedIn OAuth token expires
# ============================================================
def token_expiry_alert_job():
    """Send Telegram alert when LinkedIn token expires within 7 days."""
    try:
        from health import check_linkedin_token
        _ok, days_left = check_linkedin_token()
        if days_left is None:
            days_left = 999
        if days_left <= 2:
            hours_left = days_left * 24
            send_notification(
                f"🚨🔐 *LINKEDIN TOKEN EXPIRES IN <48H!*\n"
                f"~{hours_left}h left — pipeline will go DARK if not refreshed.\n\n"
                f"Run THIS NOW:\n"
                f"`cd ~/linkedin-autopilot && python3.11 auth_setup.py`\n\n"
                f"Single point of failure — every job depends on this token."
            )
        elif days_left <= 7:
            send_notification(
                f"🔐 *LinkedIn Token Expiring Soon!*\n"
                f"Days left: *{days_left}*\n\n"
                f"Run this NOW to refresh:\n"
                f"`cd ~/linkedin-autopilot && python3.11 auth_setup.py`\n\n"
                f"Token expires: ~{days_left} days from today."
            )
        elif days_left <= 14:
            send_notification(
                f"⚠️ LinkedIn token expires in {days_left} days. Plan to refresh soon.\n"
                f"Command: `cd ~/linkedin-autopilot && python3.11 auth_setup.py`"
            )
        print(f"[token_expiry_alert] days_left={days_left}")
    except Exception as e:
        print(f"[token_expiry_alert] Error: {e}")


# ============================================================
# HIGGSFIELD SESSION KEEPALIVE — daily 02:00 IST (20:30 UTC prev day)
# Checks cookie expiry, alerts if <3d left so user re-logs before slot fires.
# ============================================================
def higgsfield_keepalive_job():
    """Daily Higgsfield session check. Alerts Telegram if expired/expiring soon."""
    try:
        from higgsfield_bg import check_session
        ok, reason = check_session()
        if not ok:
            send_notification(
                f"🚨 *Higgsfield Session DOWN*\n{reason}\n\n"
                f"All carousels will skip until fixed. Run NOW:\n"
                f"`cd ~/video-autopilot && python3.11 login_save.py`"
            )
        elif "d left" in reason:
            try:
                days = float(reason.split("(")[1].split("d left")[0])
                if days < 3:
                    send_notification(
                        f"⚠️ *Higgsfield Session Expires in {days:.1f}d*\n"
                        f"Re-login before next carousel slot:\n"
                        f"`cd ~/video-autopilot && python3.11 login_save.py`"
                    )
            except Exception:
                pass
        print(f"[higgsfield_keepalive] {reason}")
    except Exception as e:
        print(f"[higgsfield_keepalive] Error: {e}")


# ============================================================
# DAILY DIGEST — 3:30 PM UTC = 9:00 PM IST
# Today's post count, leads, comments, credits used
# ============================================================
def daily_digest_job():
    """9 PM IST daily summary sent to Telegram."""
    try:
        import sqlite3, json
        from datetime import date

        db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "autopilot.db")
        conn = sqlite3.connect(db_path)

        # Posts today
        today = date.today().isoformat()
        posts_today = conn.execute(
            "SELECT topic FROM posts WHERE posted_at >= ? ORDER BY posted_at DESC",
            (today + "T00:00:00",)
        ).fetchall()

        # Leads today
        leads_today = conn.execute(
            "SELECT COUNT(*) FROM leads WHERE seen_at >= ?", (today + "T00:00:00",)
        ).fetchone()[0]

        # Comments monitored today
        comments_today = conn.execute(
            "SELECT COUNT(*) FROM comments WHERE seen_at >= ?", (today + "T00:00:00",)
        ).fetchone()[0]

        conn.close()

        # Higgsfield credits
        credits_info = ""
        try:
            cf = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "../video-autopilot/.credits.json")
            with open(cf) as f:
                cdata = json.load(f)
            used = cdata.get("used", 0)
            cap  = cdata.get("cap", 6000)
            credits_info = f"\n💳 Higgsfield: {used}/{cap} credits used ({round(used/cap*100)}%)"
        except Exception:
            pass

        post_lines = "\n".join(f"  • {t[0][:60]}" for t in posts_today) or "  (none)"
        msg = (
            f"📅 *Daily Digest — {today}*\n\n"
            f"📌 Posts published today: {len(posts_today)}\n"
            f"{post_lines}\n\n"
            f"🎯 New leads: {leads_today}\n"
            f"💬 Comments monitored: {comments_today}"
            f"{credits_info}"
        )
        send_notification(msg)
        print(f"[daily_digest] sent — {len(posts_today)} posts today")
    except Exception as e:
        print(f"[daily_digest_job] Error: {e}")


# ============================================================
# TELEGRAM /postnow COMMAND HANDLER
# ============================================================
def postnow_handler(_text=None):
    global _POSTNOW_ACTIVE
    import threading
    send_notification("/postnow triggered — generating text post + carousel (same topic)")
    print("[postnow] manual trigger fired")

    def _run():
        global _POSTNOW_ACTIVE
        _POSTNOW_ACTIVE = True
        try:
            # 1. Get topic
            from topic_research import get_best_topic
            from content_generator import generate_post
            from telegram_bot import send_draft_for_approval
            topic_data = get_best_topic()
            if not topic_data:
                send_notification("❌ Could not find trending topic. Try again.")
                return
            topic = topic_data["title"]

            # 2. Generate + A/B approve text post
            send_notification(f"📝 Generating text post (A/B): _{topic[:60]}_")
            from content_generator import generate_post_ab
            from telegram_bot import send_ab_for_approval
            from database import save_hook_ab
            post_a, post_b, style_a, style_b = generate_post_ab(topic)
            chosen_post, chosen_style = send_ab_for_approval(topic, post_a, post_b, style_a, style_b)
            if chosen_post:
                post_text = chosen_post
                from linkedin_client import create_post as li_post
                from database import save_post
                try:
                    post_urn = li_post(post_text)
                    save_post(post_urn, topic, post_text, "")
                    try:
                        save_hook_ab(post_urn, style_a, style_b, chosen_style)
                    except Exception:
                        pass
                    send_notification(f"✅ Text posted! Style: {chosen_style}")
                except Exception as e:
                    send_notification(f"❌ Text post failed: {e}")
            else:
                post_text = post_a  # use for carousel even if text discarded
                send_notification("⏭️ Text post skipped — still generating carousel.")

            # 3. Carousel from same topic
            send_notification(f"🎠 Generating carousel for same topic...")
            carousel_job(topic_data=topic_data, post_text=post_text)
        except Exception as e:
            send_notification(f"❌ /postnow error: {e}")
            print(f"[postnow] Error: {e}")
        finally:
            _POSTNOW_ACTIVE = False

    threading.Thread(target=_run, daemon=True).start()


def mkmarketing_handler(_text=None):
    import threading

    def _run():
        try:
            send_notification("🎨 /mkmarketing — generating marketing carousel now...")
            marketing_carousel_job()
        except Exception as e:
            send_notification(f"❌ /mkmarketing failed: {e}")
            print(f"[mkmarketing_handler] Error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def realestate_handler(_text=None):
    import threading

    def _run():
        try:
            send_notification("🏙️ /realestate — generating real estate carousel now (preview run)...")
            real_estate_job()
        except Exception as e:
            send_notification(f"❌ /realestate failed: {e}")
            print(f"[realestate_handler] Error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def aitech_handler(_text=None):
    import threading

    def _run():
        try:
            send_notification("🤖 /aitech — generating AI/Tech carousel now (preview run)...")
            ai_tech_carousel_job()
        except Exception as e:
            send_notification(f"❌ /aitech failed: {e}")
            print(f"[aitech_handler] Error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def ingest_handler(_text=None):
    import threading

    def _run():
        try:
            from ingest_carousels import scan_and_ingest
            send_notification("📥 /ingest — scanning incoming_carousels/ for pre-rendered skill output...")
            results = scan_and_ingest(progress_cb=send_notification)
            if not results:
                send_notification("📭 Nothing ready in incoming_carousels/ — drop a folder with caption.txt + slide JPGs.")
        except Exception as e:
            send_notification(f"❌ /ingest failed: {e}")
            print(f"[ingest_handler] Error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def status_handler(_text=None):
    jobs = scheduler.get_jobs()
    lines = ["Autopilot STATUS", f"Jobs: {len(jobs)}"]
    for j in jobs:
        nxt = j.next_run_time.strftime("%Y-%m-%d %H:%M %Z") if j.next_run_time else "n/a"
        lines.append(f"- {j.id}: next {nxt}")
    lines.append("")
    lines.append("Schedule: carousel 10 AM + 6 PM IST. Text 1 PM + 9 PM IST.")
    lines.append("Auto-post if no tap in 10 min.")
    send_notification("\n".join(lines))


def skip_handler(_text=None):
    # Force-set all pending approvals to "discard"
    from telegram_bot import _pending, _lock
    with _lock:
        items = list(_pending.items())
    for _mid, p in items:
        p["result"] = "discard"
        p["event"].set()
    send_notification(f"Skipped {len(items)} pending approval(s).")


# ============================================================
# VIDEO POST JOB — picks latest unposted video from video-autopilot,
# runs through Telegram approval, posts to LinkedIn + Instagram.
# Runs Tue + Fri 12:00 PM IST (06:30 UTC). 6h gap from morning text.
# ============================================================
_VIDEO_DIR = os.path.expanduser("~/video-autopilot/generated_videos")
_VIDEO_POSTED_LOG = os.path.join(os.path.dirname(DB_PATH), ".video_posted.txt")


def _get_posted_videos() -> set:
    try:
        return set(open(_VIDEO_POSTED_LOG).read().splitlines())
    except Exception:
        return set()


def _mark_video_posted(path: str):
    with open(_VIDEO_POSTED_LOG, "a") as f:
        f.write(path + "\n")


def video_post_job(_retry: int = 0):
    """
    Tue + Fri 12:00 PM IST (06:30 UTC):
    Find latest unposted video from video-autopilot → Telegram approval → post to LinkedIn.
    """
    import glob
    now = datetime.utcnow().isoformat()
    print(f"[{now}] video_post_job start")
    if not _network_alive():
        _reschedule(video_post_job, 30, _retry)
        return

    if not os.path.isdir(_VIDEO_DIR):
        print(f"[video_post_job] Video dir not found: {_VIDEO_DIR}")
        return

    # Find all mp4 files not yet posted
    all_vids = sorted(glob.glob(os.path.join(_VIDEO_DIR, "*.mp4")), key=os.path.getmtime, reverse=True)
    posted = _get_posted_videos()
    unposted = [v for v in all_vids if v not in posted]

    if not unposted:
        print("[video_post_job] No new videos to post")
        send_notification("📹 Video job: no new unposted videos in ~/video-autopilot/generated_videos/")
        return

    video_path = unposted[0]
    fname = os.path.basename(video_path)
    size_mb = os.path.getsize(video_path) / (1024 * 1024)

    send_notification(f"📹 *Video Post*\nFile: {fname}\nSize: {size_mb:.1f} MB\nGenerating caption...")

    # Generate caption via LLM
    try:
        from content_generator import _chat, POST_SYSTEM
        caption = _chat(
            POST_SYSTEM,
            f"Write a LinkedIn caption (80-120 words) for a short AI/tech video. "
            f"File name hint: {fname}. Make it engaging, personal, ends with a question. "
            f"Output ONLY the caption text.",
            max_tokens=200,
        )
    except Exception as e:
        caption = f"New AI video drop. What do you think? {fname}"
        print(f"[video_post_job] Caption gen failed: {e}")

    # Telegram approval
    action = send_draft_for_approval(
        topic=f"VIDEO: {fname}",
        post_text=caption,
        source="video-autopilot",
        label="VIDEO POST",
    )

    if action != "approve":
        print(f"[video_post_job] Not approved ({action})")
        return

    # Post to LinkedIn as native video
    try:
        from linkedin_client import upload_video, create_post as li_post
        video_urn = upload_video(video_path)
        post_id = li_post(caption, media=[{"type": "video", "urn": video_urn}])
        _mark_video_posted(video_path)
        save_post(post_id, f"video:{fname}", caption, video_path)
        send_notification(f"✅ Video posted to LinkedIn!\n{fname}\nPost ID: {post_id}")
        print(f"[video_post_job] Posted: {post_id}")
    except Exception as e:
        send_notification(f"❌ Video post failed:\n{e}")
        print(f"[video_post_job] Error: {e}")


def longform_handler(_text=None):
    import threading
    send_notification("/longform triggered — generating monthly long-form post...")
    threading.Thread(target=long_form_post_job, daemon=True).start()


def competitor_handler(_text=None):
    import threading
    def _run():
        try:
            from competitor_monitor import run as run_monitor, send_alert
            send_notification("🕵️ Checking competitor feeds...")
            alerts = run_monitor()
            if alerts:
                send_alert(alerts)
            else:
                send_notification("No high-signal competitor content found this week.")
        except Exception as e:
            send_notification(f"❌ Competitor check failed: {e}")
    threading.Thread(target=_run, daemon=True).start()


def refreshbuffer_handler(_text=None):
    """Tell user how to get a new Buffer token and what env var to update."""
    send_notification(
        "🔄 *Refresh Buffer Token*\n\n"
        "1. Go to: publish.buffer.com/account/access-token\n"
        "2. Copy your API token\n"
        "3. Open: ~/linkedin-autopilot/.env\n"
        "4. Replace: BUFFER_ACCESS_TOKEN=<new_token>\n"
        "5. Restart: launchctl kickstart -k gui/$(id -u)/com.influnexus.linkedin-autopilot\n\n"
        "Token expires every ~60 days. Company page posts will resume on next carousel."
    )


def videopost_handler(_text=None):
    import threading
    send_notification("/videopost triggered — checking for new videos...")
    threading.Thread(target=video_post_job, daemon=True).start()


def poll_handler(_text=None):
    import threading
    send_notification("/poll triggered — generating poll...")
    threading.Thread(target=poll_job, daemon=True).start()


def casestudy_handler(_text=None):
    import threading
    send_notification("/casestudy triggered — generating case study...")
    threading.Thread(target=case_study_job, daemon=True).start()


def repurpose_handler(_text=None):
    import threading
    send_notification("/repurpose triggered — finding best post to repurpose...")
    threading.Thread(target=repurpose_job, daemon=True).start()


def help_handler(_text=None):
    send_notification(
        "Commands:\n"
        "/postnow          - run full post cycle now\n"
        "/mkmarketing      - fire marketing carousel now\n"
        "/longform         - generate monthly long-form post now\n"
        "/videopost        - post latest video from video-autopilot\n"
        "/poll             - generate + post a poll now\n"
        "/casestudy        - generate + post a case study now\n"
        "/repurpose        - repurpose best post as carousel\n"
        "/competitors      - check competitor feeds for viral content\n"
        "/stats            - weekly performance dashboard\n"
        "/overview         - full system dashboard\n"
        "/timing           - show best posting hours by engagement\n"
        "/calendar         - next 7 days content schedule\n"
        "/addcreator       - add LinkedIn creator\n"
        "/listcreators     - show all tracked creators\n"
        "/creatorintel     - hook patterns from tracked creators\n"
        "/refreshcreators  - force rescrape creator posts now\n"
        "/setfollowers <n> - manually log follower count\n"
        "/setprofileviews <n> - log LinkedIn profile views\n"
        "/addconnection <urn> - queue a connection request URN\n"
        "/status           - show next scheduled runs\n"
        "/skip             - skip current pending approval\n"
        "/help             - this message"
    )


# ============================================================
# MAIN
# ============================================================
def main():
    init_db()
    print("LinkedIn Autopilot starting...")
    print("Schedule: 9:30 AM text+AI/tech | 12:30 PM real-estate/brand carousel (alt days) | 5:30 PM marketing carousel | 7:30 PM AI/tech")
    print("Comment monitor: every 30 minutes")
    gate = "AUTO-POST (no approval)" if AUTO_APPROVE else "Telegram approval ENABLED"
    print(f"Posting mode: {gate}  |  /postnow command: ENABLED")

    # Start Telegram poller with /postnow handler
    from telegram_bot import (_cmd_stats, _cmd_addcreator, _cmd_listcreators,
                              _cmd_overview, _cmd_creatorintel, _cmd_refreshcreators,
                              _cmd_setfollowers, _cmd_timing, _cmd_calendar,
                              _cmd_setprofileviews, _cmd_addconnection)
    start_poller({
        "/postnow":           postnow_handler,
        "/status":            status_handler,
        "/skip":              skip_handler,
        "/help":              help_handler,
        "/start":             help_handler,
        "/mkmarketing":       mkmarketing_handler,
        "/realestate":        realestate_handler,
        "/aitech":            aitech_handler,
        "/ingest":            ingest_handler,
        "/videopost":         videopost_handler,
        "/poll":              poll_handler,
        "/casestudy":         casestudy_handler,
        "/repurpose":         repurpose_handler,
        "/refreshbuffer":     refreshbuffer_handler,
        "/longform":          longform_handler,
        "/competitors":       competitor_handler,
        "/stats":             lambda t: send_notification(_cmd_stats(t)),
        "/addcreator":        lambda t: send_notification(_cmd_addcreator(t)),
        "/listcreators":      lambda t: send_notification(_cmd_listcreators(t)),
        "/overview":          lambda t: send_notification(_cmd_overview(t)),
        "/creatorintel":      lambda t: send_notification(_cmd_creatorintel(t)),
        "/refreshcreators":   lambda t: send_notification(_cmd_refreshcreators(t)),
        "/setfollowers":      lambda t: send_notification(_cmd_setfollowers(t)),
        "/timing":            lambda t: send_notification(_cmd_timing(t)),
        "/calendar":          lambda t: send_notification(_cmd_calendar(t)),
        "/setprofileviews":   lambda t: send_notification(_cmd_setprofileviews(t)),
        "/addconnection":     lambda t: send_notification(_cmd_addconnection(t)),
    })

    # ── Node role split (NODE_ROLE in .env) ──────────────────────────────────────
    #   "all"   (default) → every job (single-machine mode)
    #   "cloud" → text posts, comment monitor, reports — NO Higgsfield carousel jobs
    #   "mac"   → ONLY Higgsfield carousel jobs (browser automation needs Mac)
    NODE_ROLE = os.getenv("NODE_ROLE", "all").lower()
    run_text     = NODE_ROLE in ("all", "cloud")
    run_carousel = NODE_ROLE in ("all", "mac")
    print(f"NODE_ROLE={NODE_ROLE} → text jobs: {run_text}, carousel jobs: {run_carousel}")

    # ── Post schedule (all times IST, min 6h gap between posts) ──────────────────
    # 09:30 AM IST (04:00 UTC) — Text post (AI/tech trending) — DAILY
    if run_text:
        scheduler.add_job(slot_a_job, "cron", hour=4, minute=0, id="slot_a_job", misfire_grace_time=86400, replace_existing=True)
    # 12:30 PM IST (07:00 UTC) — Afternoon carousel — DAILY (peak LinkedIn lunch slot)
    #   Even day-of-year → real estate carousel
    #   Odd  day-of-year → brand/topic carousel
    if run_carousel:
        scheduler.add_job(slot_afternoon_job, "cron", hour=7, minute=0, id="slot_afternoon_job", misfire_grace_time=86400, replace_existing=True)
        # 05:30 PM IST (12:00 UTC) — Marketing carousel — DAILY (peak LinkedIn evening slot)
        # 5h gap from afternoon carousel. LinkedIn 5-7 PM = highest Indian professional traffic.
        scheduler.add_job(marketing_carousel_job, "cron", hour=12, minute=0, id="marketing_carousel_job", misfire_grace_time=86400, replace_existing=True)
        # 07:30 PM IST (14:00 UTC) — Second AI/Tech carousel (fresh topic) — DAILY, Higgsfield nano_banana + Twitter
        scheduler.add_job(slot_evening_ai_tech_job, "cron", hour=14, minute=0, id="slot_evening_ai_tech_job", misfire_grace_time=86400, replace_existing=True)
        # 08:00 AM IST (02:30 UTC) — Daily Higgsfield session keepalive + expiry alert
        scheduler.add_job(higgsfield_keepalive_job, "cron", hour=2, minute=30, id="higgsfield_keepalive", misfire_grace_time=7200, replace_existing=True)
    # Video post: DISABLED — video-autopilot handles independently via kling-3.0
    # scheduler.add_job(video_post_job, "cron", day_of_week="tue,fri", hour=6, minute=30, id="video_post_job", misfire_grace_time=86400, replace_existing=True)
    # Service post (Influnexus client-acquisition text): Wed + Sat 02:00 PM IST (08:30 UTC)
    # Shifted from 10:00 AM to avoid collision with 9:30 AM text slot; still same-day pattern.
    if run_text:
        scheduler.add_job(service_post_job, "cron", day_of_week="wed,sat", hour=8, minute=30, id="service_post_job", misfire_grace_time=86400, replace_existing=True)
        # Case study post: Tue + Fri 7:00 AM IST (01:30 UTC) — before video slot, direct client acquisition
        scheduler.add_job(case_study_job, "cron", day_of_week="tue,fri", hour=1, minute=30, id="case_study_job", misfire_grace_time=3600, replace_existing=True)
        # Weekly poll: Thursday 11:00 AM IST (05:30 UTC)
        scheduler.add_job(poll_job, "cron", day_of_week="thu", hour=5, minute=30, id="poll_job", misfire_grace_time=86400, replace_existing=True)
    # Content repurpose: Sunday 10:00 AM IST (04:30 UTC) — best post from week becomes carousel
    if run_carousel:
        scheduler.add_job(repurpose_job, "cron", day_of_week="sun", hour=4, minute=30, id="repurpose_job", misfire_grace_time=86400, replace_existing=True)
    if run_text:
        # DM followup: daily 8:00 AM IST (02:30 UTC) — Day-4 + Day-7 sequences
        scheduler.add_job(dm_followup_job, "cron", hour=2, minute=30, id="dm_followup_job", misfire_grace_time=3600, replace_existing=True)
        scheduler.add_job(comment_job, "interval", minutes=30, id="comment_job", misfire_grace_time=900, replace_existing=True)
        # Weekly report + follower tracking: every Monday
        scheduler.add_job(weekly_report_job, "cron", day_of_week="mon", hour=4, minute=30, id="weekly_report", misfire_grace_time=7200, replace_existing=True)
        scheduler.add_job(re_analytics_job, "cron", day_of_week="mon", hour=4, minute=30, id="re_analytics_job", misfire_grace_time=7200, replace_existing=True)
        scheduler.add_job(follower_tracking_job, "cron", day_of_week="mon", hour=4, minute=45, id="follower_tracking", misfire_grace_time=7200, replace_existing=True)
        # Monthly strategy reminder: 1st of every month, 05:00 UTC (10:30 IST)
        scheduler.add_job(monthly_strategy_job, "cron", day=1, hour=5, minute=0, id="monthly_strategy", misfire_grace_time=7200, replace_existing=True)
    # Daily health check: OpenRouter credits + LinkedIn token. 02:30 UTC (08:00 IST) — 30 min before first post.
    from health import run_health_check
    if run_text:
        scheduler.add_job(run_health_check, "cron", hour=2, minute=30, id="health_check", misfire_grace_time=3600, replace_existing=True)
    # Nightly maintenance: 19:00 UTC (00:30 IST) — log rotate, carousel cleanup, db vacuum, token expiry alert
    from maintenance import maintenance_job
    scheduler.add_job(maintenance_job, "cron", hour=19, minute=0, id="maintenance", misfire_grace_time=7200, replace_existing=True)
    if run_text:
        # Daily digest: 15:30 UTC (9:00 PM IST) — posts, leads, comments, credits today
        scheduler.add_job(daily_digest_job, "cron", hour=15, minute=30, id="daily_digest", misfire_grace_time=3600, replace_existing=True)
        # Token expiry alert: 03:00 UTC (8:30 AM IST) — warns 7 and 14 days before LinkedIn token dies
        scheduler.add_job(token_expiry_alert_job, "cron", hour=3, minute=0, id="token_expiry_alert", misfire_grace_time=3600, replace_existing=True)
        # Creator research cache refresh: 01:00 + 13:00 UTC (6:30 AM + 6:30 PM IST)
        scheduler.add_job(creator_cache_refresh_job, "cron", hour="1,13", minute=0, id="creator_cache_refresh", misfire_grace_time=3600, replace_existing=True)
        # Competitor monitor: every Monday 7:00 AM IST (01:30 UTC) — detect viral competitor content
        scheduler.add_job(competitor_monitor_job, "cron", day_of_week="mon", hour=1, minute=30, id="competitor_monitor", misfire_grace_time=7200, replace_existing=True)
        # Long-form post: 1st of every month 8:00 AM IST (02:30 UTC) — monthly deep-dive article
        scheduler.add_job(long_form_post_job, "cron", day=1, hour=2, minute=30, id="long_form_post_job", misfire_grace_time=7200, replace_existing=True)
        # Personal story post: Saturday 9:30 AM IST (04:00 UTC) — highest engagement content type
        scheduler.add_job(personal_story_job, "cron", day_of_week="sat", hour=4, minute=0, id="personal_story_job", misfire_grace_time=86400, replace_existing=True)
        # Connection automation: daily 11:00 AM IST (05:30 UTC) — 8 targeted requests/day
        scheduler.add_job(connection_automation_job, "cron", hour=5, minute=30, id="connection_automation", misfire_grace_time=3600, replace_existing=True)
    # Also run once at startup so user sees immediate status
    try:
        run_health_check()
    except Exception as e:
        print(f"[startup health] {e}")

    day_idx = datetime.utcnow().timetuple().tm_yday
    re_today = "YES" if day_idx % 2 == 0 else "NO (tomorrow)"
    send_notification(
        "Autopilot started.\n"
        "Daily schedule (IST):\n"
        "  09:30 AM — Text post (AI/tech)\n"
        f"  12:30 PM — Real estate / brand carousel ({re_today})\n"
        "  05:30 PM — Marketing carousel\n"
        "  07:30 PM — AI/tech carousel\n\n"
        "Commands: /postnow /mkmarketing /status /help"
    )

    scheduler.start()
    # Purge jobs persisted in scheduler.db that don't belong to this node's role
    # (add_job gating alone won't remove previously-stored jobs)
    _carousel_ids = {"slot_afternoon_job", "marketing_carousel_job",
                     "slot_evening_ai_tech_job", "repurpose_job"}
    _shared_ids   = {"maintenance", "higgsfield_keepalive"}
    for _j in scheduler.get_jobs():
        is_carousel = _j.id in _carousel_ids
        keep = (_j.id in _shared_ids
                or (is_carousel and run_carousel)
                or (not is_carousel and run_text))
        if not keep:
            print(f"[role] removing off-role job: {_j.id}")
            try:
                scheduler.remove_job(_j.id)
            except Exception as e:
                print(f"[role] remove failed {_j.id}: {e}")
    # Catch-up: if no carousel in 14h (missed slot due to Mac sleep / restart), fire one shortly after boot
    if run_carousel:
        try:
            _startup_carousel_catchup()
        except Exception as e:
            print(f"[catchup] Error: {e}")

    try:
        import time
        while True:
            time.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        print("Autopilot stopped.")
        scheduler.shutdown()


if __name__ == "__main__":
    main()
