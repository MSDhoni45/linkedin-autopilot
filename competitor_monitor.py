"""
Competitor content monitor — weekly job.
Tracks 5 creator/competitor RSS feeds. Sends Telegram alert when
a post exceeds 500 reactions (proxy: title contains high-signal keywords
since LinkedIn doesn't expose real engagement via RSS).
Uses RSS feeds from their personal/company websites + LinkedIn newsletter feeds
where available. Falls back to creator-specific URLs.

Runs: every Monday 7:00 AM IST (01:30 UTC).
"""
import os
import json
from datetime import datetime, timedelta
from pathlib import Path
import feedparser
import requests
import urllib3

urllib3.util.connection.HAS_IPV6 = False

from dotenv import load_dotenv
load_dotenv(override=True)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_ID = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", "0"))
_SEEN_FILE = Path(__file__).parent / ".competitor_seen.json"

# ── Tracked competitors / creators ──────────────────────────────────────────
# Mix: Indian LinkedIn thought leaders, AI production, agency founders.
# Replace with actual competitor feeds via /addcompetitor Telegram command.
_DEFAULT_FEEDS = [
    {
        "name": "VentureBeat AI (benchmark)",
        "url": "https://venturebeat.com/category/ai/feed/",
        "type": "industry",
    },
    {
        "name": "HuggingFace Blog (AI tools)",
        "url": "https://huggingface.co/blog/feed.xml",
        "type": "tools",
    },
    {
        "name": "Marketing AI Institute",
        "url": "https://www.marketingaiinstitute.com/blog/rss.xml",
        "type": "industry",
    },
    {
        "name": "The Drum (creative industry)",
        "url": "https://www.thedrum.com/rss.xml",
        "type": "industry",
    },
    {
        "name": "AdAge (brand / production)",
        "url": "https://adage.com/rss.xml",
        "type": "industry",
    },
]

# Keywords that signal viral / high-signal content worth copying angle from
_VIRAL_SIGNALS = [
    "ai video", "generative video", "ai production", "brand film", "ad film",
    "viral", "million views", "game changer", "replaces", "outperforms",
    "new model", "launch", "breakthrough", "first", "beats human",
]

_COMPETITOR_FILE = Path(__file__).parent / ".competitor_feeds.json"


def _load_feeds() -> list:
    try:
        if _COMPETITOR_FILE.exists():
            return json.loads(_COMPETITOR_FILE.read_text())
    except Exception:
        pass
    return list(_DEFAULT_FEEDS)


def add_feed(name: str, url: str) -> str:
    feeds = _load_feeds()
    if any(f["url"] == url for f in feeds):
        return f"Already tracking: {name}"
    feeds.append({"name": name, "url": url, "type": "custom"})
    _COMPETITOR_FILE.write_text(json.dumps(feeds, indent=2))
    return f"Added competitor feed: {name}"


def _load_seen() -> set:
    try:
        if _SEEN_FILE.exists():
            return set(json.loads(_SEEN_FILE.read_text()))
    except Exception:
        pass
    return set()


def _save_seen(seen: set):
    _SEEN_FILE.write_text(json.dumps(list(seen)[-500:]))  # keep last 500


def _is_viral_signal(title: str) -> bool:
    tl = title.lower()
    return any(kw in tl for kw in _VIRAL_SIGNALS)


def run() -> list:
    """Check all competitor feeds. Return list of new high-signal items."""
    feeds = _load_feeds()
    seen = _load_seen()
    cutoff = datetime.utcnow() - timedelta(days=7)
    new_alerts = []

    for feed in feeds:
        try:
            parsed = feedparser.parse(feed["url"])
            for entry in parsed.entries[:10]:
                title = getattr(entry, "title", "").strip()
                link = getattr(entry, "link", "")
                uid = link or title
                if uid in seen:
                    continue
                # Age check
                published = getattr(entry, "published_parsed", None)
                if published:
                    pub_dt = datetime(*published[:6])
                    if pub_dt < cutoff:
                        continue
                seen.add(uid)
                if _is_viral_signal(title):
                    new_alerts.append({
                        "source": feed["name"],
                        "title": title,
                        "link": link,
                    })
        except Exception as e:
            print(f"[competitor_monitor] Feed error {feed['name']}: {e}")

    _save_seen(seen)
    return new_alerts


def send_alert(alerts: list):
    if not alerts or not BOT_TOKEN:
        return
    lines = [f"🕵️ *Competitor Content Alert* — {len(alerts)} signal(s) this week\n"]
    for a in alerts[:8]:
        lines.append(f"📌 *{a['source']}*\n_{a['title'][:100]}_")
        if a.get("link"):
            lines.append(a["link"])
        lines.append("")
    lines.append("_Steal the angle, post your take._")
    msg = "\n".join(lines)
    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={
                "chat_id": ALLOWED_USER_ID,
                "text": msg,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
    except Exception as e:
        print(f"[competitor_monitor] Telegram send failed: {e}")
