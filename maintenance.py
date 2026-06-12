"""Nightly maintenance + daily digest.

Keeps the daemon healthy for long unattended runs:
- Delete carousel folders older than 30 days (disk guard)
- Truncate logs larger than 10 MB (keep tail)
- Vacuum SQLite db (reclaim space)
- Warn via Telegram when LinkedIn token is approaching 60-day expiry
- Send daily digest summarizing posts / comments / leads
"""
import os
import time
import glob
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.getenv("DATA_DIR", ROOT)
CAROUSELS_DIR = os.path.join(DATA_DIR, "carousels")
LOG_FILES = [
    os.path.join(ROOT, "autopilot.log"),
    os.path.join(ROOT, "launchd.out.log"),
    os.path.join(ROOT, "launchd.err.log"),
]
DB_PATH = os.path.join(DATA_DIR, "autopilot.db")
LI_TOKEN_STAMP = os.path.join(DATA_DIR, ".li_token_issued_at")
BUFFER_TOKEN_STAMP = os.path.join(DATA_DIR, ".buffer_token_issued_at")

CAROUSEL_KEEP_DAYS = 30
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
LI_TOKEN_LIFETIME_DAYS = 60
BUFFER_TOKEN_LIFETIME_DAYS = 365


def _cleanup_carousels():
    if not os.path.isdir(CAROUSELS_DIR):
        return 0
    cutoff = time.time() - CAROUSEL_KEEP_DAYS * 86400
    removed = 0
    for entry in os.listdir(CAROUSELS_DIR):
        path = os.path.join(CAROUSELS_DIR, entry)
        if not os.path.isdir(path):
            continue
        if os.path.getmtime(path) < cutoff:
            import shutil
            try:
                shutil.rmtree(path)
                removed += 1
            except Exception as e:
                print(f"[maint] rm {path} failed: {e}")
    return removed


def _truncate_logs():
    tail_bytes = LOG_MAX_BYTES // 2  # keep most recent 5 MB
    trimmed = []
    for log in LOG_FILES:
        if not os.path.exists(log):
            continue
        if os.path.getsize(log) <= LOG_MAX_BYTES:
            continue
        try:
            with open(log, "rb") as f:
                f.seek(-tail_bytes, os.SEEK_END)
                tail = f.read()
            with open(log, "wb") as f:
                f.write(b"[maintenance: log rotated]\n")
                f.write(tail)
            trimmed.append(os.path.basename(log))
        except Exception as e:
            print(f"[maint] rotate {log} failed: {e}")
    return trimmed


def _vacuum_db():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("VACUUM")
        conn.close()
        return True
    except Exception as e:
        print(f"[maint] vacuum failed: {e}")
        return False


def _li_token_days_remaining():
    """Estimate days until LinkedIn token expires.

    Relies on `.li_token_issued_at` being written when the token is saved.
    If the stamp file is missing (token was set manually), we return None
    and rely on daily health-check instead.
    """
    if not os.path.exists(LI_TOKEN_STAMP):
        return None
    try:
        issued = int(Path(LI_TOKEN_STAMP).read_text().strip())
    except Exception:
        return None
    age_days = (time.time() - issued) / 86400
    return max(0, LI_TOKEN_LIFETIME_DAYS - age_days)


def _buffer_token_days_remaining():
    """Estimate days until Buffer API key expires (1yr lifetime if stamped at creation)."""
    if not os.path.exists(BUFFER_TOKEN_STAMP):
        return None
    try:
        issued = int(Path(BUFFER_TOKEN_STAMP).read_text().strip())
    except Exception:
        return None
    age_days = (time.time() - issued) / 86400
    return max(0, BUFFER_TOKEN_LIFETIME_DAYS - age_days)


def maintenance_job():
    from telegram_bot import send_notification
    print(f"[{datetime.utcnow().isoformat()}] maintenance_job start")
    removed = _cleanup_carousels()
    trimmed = _truncate_logs()
    vacuumed = _vacuum_db()
    days = _li_token_days_remaining()
    buf_days = _buffer_token_days_remaining()

    lines = ["Nightly maintenance"]
    if removed:
        lines.append(f"- Removed {removed} carousel folder(s) >{CAROUSEL_KEEP_DAYS}d")
    if trimmed:
        lines.append(f"- Rotated logs: {', '.join(trimmed)}")
    if vacuumed:
        lines.append("- DB vacuumed")
    li_warn = days is not None and days < 10
    buf_warn = buf_days is not None and buf_days < 14
    if li_warn:
        lines.append(f"LinkedIn token expires in ~{days:.0f} days. Re-auth via auth_setup.py soon.")
    if buf_warn:
        lines.append(f"Buffer API key expires in ~{buf_days:.0f} days. Generate new key at publish.buffer.com/settings/api.")
    # Only notify if something actionable
    if removed or trimmed or li_warn or buf_warn:
        try:
            send_notification("\n".join(lines))
        except Exception as e:
            print(f"[maint] telegram send failed: {e}")
    print("  " + " | ".join(lines))


def daily_digest_job():
    """24h summary: posts, comments replied, leads detected."""
    from telegram_bot import send_notification
    print(f"[{datetime.utcnow().isoformat()}] daily_digest_job start")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cutoff = (datetime.utcnow() - timedelta(hours=24)).isoformat()

    posts = conn.execute(
        "SELECT COUNT(*) c, "
        "SUM(CASE WHEN carousel_path != '' THEN 1 ELSE 0 END) carousels "
        "FROM posts WHERE posted_at > ? AND status='posted'",
        (cutoff,),
    ).fetchone()
    replies = conn.execute(
        "SELECT COUNT(*) c FROM comments WHERE seen_at > ? AND replied=1",
        (cutoff,),
    ).fetchone()
    # leads table may not exist in older installs
    try:
        leads = conn.execute(
            "SELECT COUNT(*) c FROM leads WHERE detected_at > ?",
            (cutoff,),
        ).fetchone()
        leads_count = leads["c"] if leads else 0
    except sqlite3.OperationalError:
        leads_count = 0
    conn.close()

    total_posts = posts["c"] or 0
    carousels = posts["carousels"] or 0
    texts = total_posts - carousels
    replied = replies["c"] or 0

    msg = (
        "Daily Digest (last 24h)\n"
        f"Posts: {total_posts} ({texts} text, {carousels} carousel)\n"
        f"Comments replied: {replied}\n"
        f"New leads: {leads_count}"
    )
    try:
        send_notification(msg)
    except Exception as e:
        print(f"[digest] telegram send failed: {e}")
    print(f"  {msg.replace(chr(10), ' | ')}")
