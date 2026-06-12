"""
creator_research.py
-------------------
Provides creator hook intelligence for LLM prompt injection.

Two sources (in priority order):
1. Newsletter RSS feeds — for creators who publish newsletters (live, auto-refreshed)
2. Curated seed patterns — high-quality hooks hand-picked from top creators

LinkedIn public profile scraping and LinkedIn API both blocked without browser/paid tools.
Newsletter RSS gives real, fresh content from same people.

Usage:
    from creator_research import get_creator_intel
    intel = get_creator_intel()
"""

import os
import json
import time
import random
import re
import requests
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(override=True)

_CACHE_FILE    = Path(__file__).parent / ".creator_cache.json"
_CACHE_TTL_HOURS = 12

_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

# ── Newsletter RSS sources (all free, no key) ──────────────────────────────
CREATOR_RSS = {
    "sahilbloom":    "https://www.sahilbloom.com/newsletter/rss.xml",
    "justinwelsh":   "https://justinwelsh.substack.com/feed",
    "dickiebush":    "https://dickiebush.substack.com/feed",
    "nicolascole77": "https://nicolasc.substack.com/feed",
    "nathanbaugh27": "https://nathanbaugh.substack.com/feed",
    "wes-kao":       "https://newsletter.weskao.com/feed",
    "gregisenberg":  "https://gregisenberg.substack.com/feed",
}

# ── Curated seed patterns — best hooks from top creators (updated manually) ─
# Format: (creator_slug, hook_text, hook_type)
_SEED_HOOKS = [
    # Justin Welsh — personal story / number openers
    ("justinwelsh",    "I grew a $5M business with 0 employees. Here's the exact playbook:", "label_reveal"),
    ("justinwelsh",    "I quit my $500K job in 2019. Best decision I ever made.", "personal_story"),
    ("justinwelsh",    "Most people waste their Saturday morning. I used to be one of them.", "contrarian"),
    ("justinwelsh",    "5 years ago I had 0 followers. Here's what actually worked:", "number_stat"),
    # Gary Vee — bold statements + contrarian
    ("garyvee",        "Stop asking for permission. Nobody is coming to save you.", "contrarian"),
    ("garyvee",        "The internet is the greatest gift ever given to the middle class.", "statement"),
    ("garyvee",        "Most people underestimate how much their attention is worth.", "contrarian"),
    # Lara Acosta — personal + hook
    ("lara-acosta-b2b", "I gained 100K followers in 6 months. No viral posts. No shortcuts.", "personal_story"),
    ("lara-acosta-b2b", "I write 2 hours every day. This is what it's done for my business:", "personal_story"),
    # Sahil Bloom — how/why + question
    ("sahilbloom",     "The person who reads 1 book per week for 10 years will dominate.", "statement"),
    ("sahilbloom",     "Why do some people succeed while others with equal talent don't?", "question"),
    ("sahilbloom",     "The 1% of people who build wealth do one thing differently:", "label_reveal"),
    # Nicolas Cole — writing craft
    ("nicolascole77",  "I've written 5,000+ pieces of content online. Here's what nobody tells you:", "contrarian"),
    ("nicolascole77",  "Most people fail at content creation for 1 simple reason:", "contrarian"),
    # Alex Hormozi — frameworks
    ("alex-hormozi",   "I made $100M and lost most of it. Here's what I learned:", "personal_story"),
    ("alex-hormozi",   "The reason most businesses fail is not what you think.", "contrarian"),
    # Greg Isenberg — builders
    ("gregisenberg",   "I just found a $10M idea hiding in plain sight. Here it is:", "personal_story"),
    ("gregisenberg",   "Unbundling Reddit alone could create 50 unicorn businesses.", "statement"),
    # Dickie Bush
    ("dickiebush",     "I spent 2 years writing every day. Here's what changed:", "personal_story"),
    ("dickiebush",     "Most creators quit right before it gets good.", "contrarian"),
    # Matt Gray
    ("mattgray",       "I built a $10M+ business working 4 hours a day. Here's the system:", "personal_story"),
    ("mattgray",       "The most underrated business skill nobody teaches:", "label_reveal"),
    # Jason Levin
    ("jasonlevin-ai",  "AI is not going to replace you. Someone using AI will.", "contrarian"),
    ("jasonlevin-ai",  "I automate 80% of my work with AI. This is the stack I use:", "label_reveal"),
    # Chris Donnelly
    ("chris-donnelly-executive", "Leadership isn't about being the smartest person in the room.", "contrarian"),
    ("chris-donnelly-executive", "I interviewed 100 CEOs. They all said the same thing:", "number_stat"),
]


# ── Hook utilities ────────────────────────────────────────────────────────────

def _classify_hook_type(hook: str) -> str:
    h = hook.lower().strip()
    if re.match(r"^i (just|built|quit|made|spent|got|left|hired|fired|launched|lost|went|started|gained|grew|wrote|found|spent)", h):
        return "personal_story"
    if "?" in hook[:80]:
        return "question"
    if any(w in h[:80] for w in ["most people", "nobody", "unpopular", "hot take", "wrong about", "stop asking", "not going to", "not what you think", "most creators", "most businesses"]):
        return "contrarian"
    if re.match(r"^\d+", hook.strip()):
        return "number_stat"
    if any(w in h[:70] for w in ["how i", "how to", "why i", "why do", "the reason", "the secret"]):
        return "how_why"
    if ":" in hook[:60]:
        return "label_reveal"
    return "statement"


def _extract_hook(text: str) -> str:
    lines = [l.strip() for l in text.strip().split("\n") if l.strip()]
    return " | ".join(lines[:2])[:140]


# ── RSS scraper ───────────────────────────────────────────────────────────────

def _fetch_rss_hooks(slug: str, rss_url: str, max_items: int = 5) -> list[dict]:
    """Fetch recent newsletter items and extract hook patterns."""
    hooks = []
    try:
        r = requests.get(rss_url, headers=_HEADERS, timeout=10)
        if r.status_code != 200:
            return []
        root = ET.fromstring(r.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}

        # Handle both RSS and Atom
        items = root.findall(".//item") or root.findall(".//atom:entry", ns)
        for item in items[:max_items]:
            title_el = item.find("title") or item.find("atom:title", ns)
            desc_el  = item.find("description") or item.find("atom:summary", ns)
            title    = (title_el.text or "").strip() if title_el is not None else ""
            desc     = (desc_el.text  or "").strip() if desc_el  is not None else ""

            # Clean HTML from description
            desc = re.sub(r"<[^>]+>", " ", desc)
            desc = re.sub(r"\s+", " ", desc).strip()

            # Use title as hook (newsletter subject lines = best hooks)
            text = title if len(title) > 20 else (desc[:150] if desc else "")
            if not text:
                continue

            hook  = _extract_hook(text)
            htype = _classify_hook_type(hook)
            hooks.append({"creator": slug, "hook": hook, "type": htype, "source": "rss"})

    except Exception as e:
        print(f"[creator_research] RSS {slug}: {e}")

    return hooks


# ── Main pipeline ─────────────────────────────────────────────────────────────

def _load_cache() -> dict:
    if _CACHE_FILE.exists():
        try:
            data = json.loads(_CACHE_FILE.read_text())
            age_h = (time.time() - data.get("ts", 0)) / 3600
            if age_h < _CACHE_TTL_HOURS:
                return data
        except Exception:
            pass
    return {}


def _save_cache(data: dict):
    data["ts"] = time.time()
    try:
        _CACHE_FILE.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[creator_research] cache write: {e}")


def scrape_creators() -> dict:
    """
    Build creator hook intelligence:
    1. Fetch newsletter RSS for creators who have them (fresh content)
    2. Supplement with curated seed patterns
    Returns structured pattern data.
    """
    all_hooks    = []
    type_counts: dict[str, int] = {}
    rss_ok = 0

    # 1. Live RSS hooks
    for slug, rss_url in CREATOR_RSS.items():
        hooks = _fetch_rss_hooks(slug, rss_url)
        if hooks:
            rss_ok += 1
            print(f"[creator_research] RSS {slug}: {len(hooks)} hooks")
        all_hooks.extend(hooks)
        time.sleep(0.3)

    # 2. Seed patterns (always included — high quality floor)
    for slug, hook_text, htype in _SEED_HOOKS:
        all_hooks.append({"creator": slug, "hook": hook_text, "type": htype, "source": "seed"})

    # Count types
    for h in all_hooks:
        t = h["type"]
        type_counts[t] = type_counts.get(t, 0) + 1

    # Sort: RSS hooks first (fresher), then by dominant type
    rss_hooks  = [h for h in all_hooks if h.get("source") == "rss"]
    seed_hooks = [h for h in all_hooks if h.get("source") == "seed"]
    random.shuffle(seed_hooks)  # variety from seeds

    # Mix: up to 6 RSS + 6 seeds
    top_hooks = (rss_hooks[:6] + seed_hooks[:6])[:12]

    dominant_type = max(type_counts, key=type_counts.get) if type_counts else "personal_story"

    result = {
        "scraped_at":         datetime.utcnow().isoformat(),
        "rss_sources_ok":     rss_ok,
        "dominant_hook_type": dominant_type,
        "hook_type_counts":   type_counts,
        "top_hooks":          top_hooks,
    }
    _save_cache(result)
    print(f"[creator_research] Built intel: {len(top_hooks)} hooks, dominant={dominant_type}, rss_ok={rss_ok}")
    return result


def get_creator_intel() -> dict:
    """Returns creator intel from cache (<12h) or fresh scrape."""
    cached = _load_cache()
    if cached:
        return cached
    return scrape_creators()


def format_for_prompt(intel: dict) -> str:
    """Format as LLM prompt injection — tells model what hook styles win right now."""
    if not intel or not intel.get("top_hooks"):
        return ""

    dominant = intel.get("dominant_hook_type", "personal_story")
    hooks    = intel.get("top_hooks", [])

    # Prefer RSS (fresher) over seeds, pick 5 varied types
    seen_types = set()
    selected   = []
    for h in hooks:
        if h["type"] not in seen_types or len(selected) < 3:
            selected.append(h)
            seen_types.add(h["type"])
        if len(selected) >= 5:
            break

    type_labels = {
        "personal_story": "personal story (I built / I quit / I just...)",
        "question":       "direct question opener",
        "contrarian":     "contrarian take (most people / nobody talks about)",
        "number_stat":    "number or stat lead",
        "how_why":        "how/why reveal",
        "label_reveal":   "label + colon reveal",
        "statement":      "bold declarative statement",
    }

    examples = "\n".join(
        f'  [{h["creator"]}] "{h["hook"]}"'
        for h in selected
    )

    return (
        f"\n\nCREATOR INTEL — hook styles winning on LinkedIn right now:\n"
        f"Dominant type this week: {type_labels.get(dominant, dominant)}\n"
        f"Top examples from creators you follow:\n{examples}\n"
        f"Use the same hook energy — your topic, your voice."
    )


def refresh_creator_cache() -> dict:
    """Scheduled refresh every 12h."""
    print("[creator_research] Refreshing...")
    result = scrape_creators()
    return result


if __name__ == "__main__":
    data = scrape_creators()
    print(json.dumps({k: v for k, v in data.items() if k != "top_hooks"}, indent=2))
    print("\nTop hooks:")
    for h in data.get("top_hooks", [])[:5]:
        print(f"  [{h['creator']}] ({h['type']}) {h['hook'][:80]}")
