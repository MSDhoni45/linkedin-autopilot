"""
proactive_commenter.py — Comment on posts in Rohit's niche across LinkedIn + web.

Strategy (no partner API needed):
  1. LinkedIn hashtag feed — GET /v2/ugcPosts?q=hashtag&hashtag=X (works with w_member_social)
  2. RSS fallback — pull recent posts from LinkedIn thought-leader RSS feeds via third-party
  3. Filter: only posts from last 8 hours, min 30 words
  4. Generate sharp comment in Rohit's voice (not generic praise)
  5. Telegram approval — show post + draft comment
  6. Post via /v2/socialActions/{urn}/comments
  7. Cap: max 8 comments/day

HASHTAGS: set PROACTIVE_HASHTAGS in .env (comma-separated, no #)
Default: ai,artificialintelligence,linkedingrowth,personalbranding,contentcreator,aitools
"""
import os
import time
import datetime
import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=True)

BASE = "https://api.linkedin.com/v2"
_COMMENT_DAILY_LIMIT = 8
_FRESHNESS_HOURS = 8
_MIN_POST_WORDS = 30
_COMMENTED_FILE = os.path.join(os.path.dirname(__file__), ".commented_posts.txt")

_DEFAULT_HASHTAGS = [
    "ai", "artificialintelligence", "generativeai",
    "linkedingrowth", "personalbranding", "contentcreator",
    "aitools", "llm", "aiagents", "founderlife",
]


def _h(token):
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _token():
    t = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
    if not t:
        raise RuntimeError("LINKEDIN_ACCESS_TOKEN not set")
    return t


def _my_urn():
    u = os.getenv("LINKEDIN_PERSON_URN", "")
    if not u:
        raise RuntimeError("LINKEDIN_PERSON_URN not set")
    return u


def _get_commented_today() -> set:
    today = datetime.date.today().isoformat()
    result = set()
    if not os.path.exists(_COMMENTED_FILE):
        return result
    for line in open(_COMMENTED_FILE).read().splitlines():
        if line.startswith(today + "|"):
            result.add(line.split("|", 1)[1])
    return result


def _mark_commented(post_urn: str):
    today = datetime.date.today().isoformat()
    with open(_COMMENTED_FILE, "a") as f:
        f.write(f"{today}|{post_urn}\n")


def _comments_today() -> int:
    return len(_get_commented_today())


def _extract_post_text(el: dict) -> str:
    """Extract text from a ugcPost element."""
    return (
        el.get("specificContent", {})
          .get("com.linkedin.ugc.ShareContent", {})
          .get("shareCommentary", {})
          .get("text", "")
        or el.get("commentary", "")
        or ""
    )


def fetch_hashtag_posts(hashtag: str, cutoff_ms: int) -> list:
    """
    Fetch recent posts tagged with a hashtag.
    Uses /v2/ugcPosts?q=hashtag — works with w_member_social scope.
    """
    token = _token()
    try:
        r = requests.get(
            f"{BASE}/ugcPosts",
            headers=_h(token),
            params={"q": "hashtag", "hashtag": hashtag, "count": 10},
            timeout=15,
        )
        if r.status_code != 200:
            # Try posts endpoint (newer API)
            r2 = requests.get(
                f"{BASE}/posts",
                headers=_h(token),
                params={"q": "hashtag", "hashtag": hashtag, "count": 10},
                timeout=15,
            )
            if r2.status_code != 200:
                return []
            elements = r2.json().get("elements", [])
        else:
            elements = r.json().get("elements", [])
    except Exception as e:
        print(f"[Proactive] hashtag={hashtag} fetch error: {e}")
        return []

    posts = []
    for el in elements:
        created = el.get("created", {}).get("time", 0) or el.get("createdAt", 0)
        if created < cutoff_ms:
            continue
        post_urn = el.get("id", "") or el.get("urn", "")
        author_urn = el.get("author", "") or el.get("authorUrn", "")
        # Skip own posts
        if _my_urn() in author_urn:
            continue
        text = _extract_post_text(el)
        if not text or len(text.split()) < _MIN_POST_WORDS:
            continue
        posts.append({
            "urn": post_urn,
            "text": text,
            "author_urn": author_urn,
            "hashtag": hashtag,
        })
    return posts


def fetch_creator_posts(author_urn: str, cutoff_ms: int) -> list:
    """
    Fetch recent posts by a specific creator URN.
    Only works if author_urn starts with 'urn:li:person:'.
    Requires r_member_social or similar scope.
    """
    if not author_urn.startswith("urn:li:person:"):
        return []
    token = _token()
    try:
        r = requests.get(
            f"{BASE}/ugcPosts",
            headers=_h(token),
            params={"q": "authors", "authors[0]": author_urn, "count": 5},
            timeout=15,
        )
        if r.status_code != 200:
            return []
        elements = r.json().get("elements", [])
    except Exception as e:
        print(f"[Proactive] creator={author_urn} fetch error: {e}")
        return []

    posts = []
    for el in elements:
        created = el.get("created", {}).get("time", 0) or el.get("createdAt", 0)
        if created < cutoff_ms:
            continue
        post_urn = el.get("id", "") or el.get("urn", "")
        if _my_urn() in (el.get("author", "")):
            continue
        text = _extract_post_text(el)
        if not text or len(text.split()) < _MIN_POST_WORDS:
            continue
        posts.append({"urn": post_urn, "text": text, "author_urn": author_urn, "hashtag": "creator"})
    return posts


def fetch_all_posts() -> list:
    """Fetch fresh posts: creator URNs first, then hashtags. Deduplicate by URN."""
    env_tags = os.getenv("PROACTIVE_HASHTAGS", "")
    hashtags = [t.strip().lstrip("#") for t in env_tags.split(",") if t.strip()] or _DEFAULT_HASHTAGS

    cutoff_ms = int((time.time() - _FRESHNESS_HOURS * 3600) * 1000)
    seen_urns = set()
    all_posts = []

    # Creator URNs take priority (only actual URNs work, slugs are skipped)
    creator_urns_raw = os.getenv("CREATOR_URNS", "")
    creator_urns = [u.strip() for u in creator_urns_raw.split(",") if u.strip().startswith("urn:li:person:")]
    for urn in creator_urns:
        posts = fetch_creator_posts(urn, cutoff_ms)
        for p in posts:
            if p["urn"] and p["urn"] not in seen_urns:
                seen_urns.add(p["urn"])
                all_posts.append(p)

    # Fill rest from hashtags
    for tag in hashtags:
        if len(all_posts) >= 30:
            break
        posts = fetch_hashtag_posts(tag, cutoff_ms)
        for p in posts:
            if p["urn"] and p["urn"] not in seen_urns:
                seen_urns.add(p["urn"])
                all_posts.append(p)

    creator_count = sum(1 for p in all_posts if p.get("hashtag") == "creator")
    print(f"[Proactive] Found {len(all_posts)} fresh posts ({creator_count} from creators, rest hashtags)")
    return all_posts


def generate_comment(post_text: str) -> str:
    """Generate sharp, specific comment in Rohit's voice — no generic praise."""
    or_key = os.getenv("OPENROUTER_API_KEY", "")
    system = (
        "You are Rohit Kumar, founder of Influnexus — AI production agency. "
        "You're commenting on a LinkedIn post from your phone. Rules:\n"
        "- MAX 35 words. Shorter is better.\n"
        "- Add ONE specific insight, counterpoint, or real example that extends the post.\n"
        "- NEVER: 'Great post', 'So true', 'Love this', 'Totally agree', '100%', 'Thanks for sharing'.\n"
        "- NEVER start with the poster's name or 'This is'.\n"
        "- Sound like a sharp founder thinking out loud — not a fan, not a marketer.\n"
        "- No hashtags. No emojis.\n"
        "- Output ONLY the comment text. Nothing else."
    )
    user = f"Post:\n{post_text[:500]}\n\nWrite the comment:"
    models = [
        "meta-llama/llama-3.3-70b-instruct:free",
        "z-ai/glm-4.5-air:free",
        "nvidia/nemotron-3-super-120b-a12b:free",
    ]
    for model in models:
        try:
            r = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system},
                                  {"role": "user", "content": user}],
                    "max_tokens": 80,
                },
                timeout=60,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"[Proactive] LLM {model} failed: {e}")
    return ""


def post_comment(post_urn: str, comment_text: str) -> bool:
    token = _token()
    my_urn = _my_urn()
    enc = requests.utils.quote(post_urn, safe="")
    r = requests.post(
        f"{BASE}/socialActions/{enc}/comments",
        headers=_h(token),
        json={"actor": my_urn, "message": {"text": comment_text}},
        timeout=20,
    )
    return r.status_code in (200, 201)


def run():
    """Called every 30 min from comment_job. Caps at 8 comments/day."""
    from telegram_bot import send_draft_for_approval, send_notification

    done_today = _comments_today()
    if done_today >= _COMMENT_DAILY_LIMIT:
        print(f"[Proactive] Daily limit reached ({done_today}/{_COMMENT_DAILY_LIMIT})")
        return

    posts = fetch_all_posts()
    commented = _get_commented_today()
    fresh = [p for p in posts if p["urn"] not in commented]

    if not fresh:
        print("[Proactive] No fresh uncommented posts found")
        return

    limit = _COMMENT_DAILY_LIMIT - done_today
    print(f"[Proactive] {len(fresh)} candidates, commenting on up to {limit}")

    for post in fresh[:limit * 2]:  # check 2x candidates in case some get skipped
        if done_today >= _COMMENT_DAILY_LIMIT:
            break

        comment = generate_comment(post["text"])
        if not comment or len(comment.split()) < 5:
            continue

        action = send_draft_for_approval(
            topic=f"Comment #{done_today+1} | #{post['hashtag']}",
            post_text=(
                f"Post ({len(post['text'].split())} words):\n"
                f"{post['text'][:350]}{'...' if len(post['text']) > 350 else ''}\n\n"
                f"Draft comment:\n{comment}"
            ),
            source="proactive-comment",
            label="💬 PROACTIVE COMMENT",
        )

        # Always mark to avoid re-queuing regardless of approve/skip
        _mark_commented(post["urn"])

        if action == "approve":
            success = post_comment(post["urn"], comment)
            if success:
                done_today += 1
                print(f"[Proactive] Posted comment {done_today}: {comment[:60]}")
                send_notification(
                    f"✅ Comment {done_today}/{_COMMENT_DAILY_LIMIT} posted\n"
                    f"#{post['hashtag']}: {comment[:80]}"
                )
            else:
                print(f"[Proactive] API rejected comment on {post['urn']}")
