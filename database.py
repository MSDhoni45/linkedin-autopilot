import os
import sqlite3
from datetime import datetime

DATA_DIR = os.getenv("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "autopilot.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                linkedin_post_id TEXT UNIQUE,
                topic TEXT,
                content TEXT,
                carousel_path TEXT,
                posted_at TEXT,
                status TEXT DEFAULT 'pending'
            );

            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                linkedin_comment_id TEXT UNIQUE,
                post_id TEXT,
                author_name TEXT,
                comment_text TEXT,
                replied INTEGER DEFAULT 0,
                pending_reply INTEGER DEFAULT 0,
                seen_at TEXT
            );

            CREATE TABLE IF NOT EXISTS topics_used (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT,
                source TEXT,
                used_at TEXT
            );

            CREATE TABLE IF NOT EXISTS hook_ab (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT,
                hook_a TEXT, hook_b TEXT,
                chosen TEXT,
                winner TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                linkedin_comment_id TEXT UNIQUE,
                post_id TEXT,
                author_name TEXT,
                comment_text TEXT,
                intent_score REAL,
                intent_reason TEXT,
                emailed INTEGER DEFAULT 0,
                seen_at TEXT
            );

            CREATE TABLE IF NOT EXISTS follower_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                connections INTEGER,
                followers INTEGER,
                captured_at TEXT
            );

            CREATE TABLE IF NOT EXISTS dm_sequence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER,
                author_name TEXT,
                profile_urn TEXT,
                dm1_text TEXT,
                dm1_sent_at TEXT,
                dm2_sent INTEGER DEFAULT 0,
                dm2_sent_at TEXT,
                dm3_sent INTEGER DEFAULT 0,
                dm3_sent_at TEXT
            );

            CREATE TABLE IF NOT EXISTS analytics_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                linkedin_post_id TEXT,
                impressions INTEGER,
                likes INTEGER,
                comments INTEGER,
                shares INTEGER,
                captured_at TEXT
            );
        """)


def save_lead(comment_id, post_id, author, text, score, reason, profile_urn=None):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO leads (linkedin_comment_id, post_id, author_name, comment_text, intent_score, intent_reason, profile_urn, seen_at) VALUES (?,?,?,?,?,?,?,?)",
            (comment_id, post_id, author, text, score, reason, profile_urn, datetime.utcnow().isoformat())
        )


def get_unsent_leads():
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM leads WHERE emailed=0 ORDER BY intent_score DESC"
        ).fetchall()


def mark_lead_emailed(lead_id):
    with get_conn() as conn:
        conn.execute("UPDATE leads SET emailed=1 WHERE id=?", (lead_id,))


def save_follower_snapshot(connections: int, followers: int = 0):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO follower_snapshots (connections, followers, captured_at) VALUES (?,?,?)",
            (connections, followers, datetime.utcnow().isoformat())
        )


def get_follower_growth() -> dict:
    """Return current vs 7 days ago snapshot."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT connections, followers, captured_at FROM follower_snapshots ORDER BY id DESC LIMIT 14"
        ).fetchall()
    if not rows:
        return {}
    latest = rows[0]
    week_ago = rows[-1] if len(rows) > 1 else latest
    return {
        "connections": latest["connections"],
        "followers": latest["followers"],
        "conn_delta": latest["connections"] - week_ago["connections"],
        "follow_delta": latest["followers"] - week_ago["followers"],
        "since": week_ago["captured_at"][:10],
    }


def save_dm_sequence(lead_id: int, author: str, profile_urn: str, dm1_text: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO dm_sequence (lead_id, author_name, profile_urn, dm1_text, dm1_sent_at) VALUES (?,?,?,?,?)",
            (lead_id, author, profile_urn, dm1_text, datetime.utcnow().isoformat())
        )


def get_dm_followups_due() -> list:
    """Return sequences where day-4 or day-7 followup is due and not yet sent."""
    now = datetime.utcnow()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM dm_sequence WHERE dm3_sent=0"
        ).fetchall()
    due = []
    for r in rows:
        sent_at = datetime.fromisoformat(r["dm1_sent_at"])
        days_elapsed = (now - sent_at).days
        if not r["dm2_sent"] and days_elapsed >= 4:
            due.append({"row": r, "followup": 2, "days": days_elapsed})
        elif r["dm2_sent"] and not r["dm3_sent"] and days_elapsed >= 7:
            due.append({"row": r, "followup": 3, "days": days_elapsed})
    return due


def mark_dm_followup_sent(seq_id: int, followup: int):
    col = f"dm{followup}_sent"
    at_col = f"dm{followup}_sent_at"
    with get_conn() as conn:
        conn.execute(
            f"UPDATE dm_sequence SET {col}=1, {at_col}=? WHERE id=?",
            (datetime.utcnow().isoformat(), seq_id)
        )


def get_top_performing_topics(limit: int = 10) -> list:
    """
    Return topics from posts with highest engagement (likes + comments*3 + shares*2).
    Used to bias topic picker toward what actually works.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT p.topic,
                   (COALESCE(a.likes,0) + COALESCE(a.comments,0)*3 + COALESCE(a.shares,0)*2) AS eng
            FROM posts p
            JOIN analytics_snapshots a ON a.linkedin_post_id = p.linkedin_post_id
            WHERE a.id IN (SELECT MAX(id) FROM analytics_snapshots GROUP BY linkedin_post_id)
              AND p.topic NOT LIKE '%carousel%'
              AND p.topic NOT LIKE '%marketing%'
            ORDER BY eng DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [{"topic": r["topic"], "engagement": r["eng"]} for r in rows]


def save_hook_ab(post_id: str, hook_a: str, hook_b: str, chosen: str):
    """Record A/B hook variants and which was chosen (or 'a'/'b' based on later stats)."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS hook_ab (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT,
                hook_a TEXT, hook_b TEXT,
                chosen TEXT,
                winner TEXT,
                created_at TEXT
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO hook_ab (post_id, hook_a, hook_b, chosen, created_at) VALUES (?,?,?,?,?)",
            (post_id, hook_a, hook_b, chosen, datetime.utcnow().isoformat())
        )


def get_hook_winner_style() -> str:
    """
    Analyse past A/B results — return 'direct' or 'question' based on which
    style drove more engagement. Falls back to 'direct' if not enough data.
    """
    with get_conn() as conn:
        try:
            rows = conn.execute(
                "SELECT winner FROM hook_ab WHERE winner IS NOT NULL ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
        except Exception:
            return "direct"
    if not rows:
        return "direct"
    counts = {"direct": 0, "question": 0, "story": 0}
    for r in rows:
        w = (r["winner"] or "").strip().lower()
        if w in counts:
            counts[w] += 1
    return max(counts, key=counts.get)


def get_best_posting_hours(top_n: int = 3) -> list:
    """
    Timing optimizer (#1): query posts + analytics, group by hour posted,
    return top_n hours by avg engagement. Falls back to [] if no data.
    """
    with get_conn() as conn:
        try:
            rows = conn.execute("""
                SELECT
                    CAST(strftime('%H', p.posted_at) AS INTEGER) AS hour_utc,
                    AVG(COALESCE(a.likes,0) + COALESCE(a.comments,0)*3 + COALESCE(a.shares,0)*2) AS avg_eng,
                    COUNT(*) AS posts
                FROM posts p
                LEFT JOIN analytics_snapshots a ON a.linkedin_post_id = p.linkedin_post_id
                WHERE p.posted_at >= datetime('now', '-60 days')
                GROUP BY hour_utc
                HAVING posts >= 2
                ORDER BY avg_eng DESC
                LIMIT ?
            """, (top_n,)).fetchall()
            return [{"hour_utc": r["hour_utc"], "hour_ist": (r["hour_utc"] + 5) % 24,
                     "avg_eng": round(r["avg_eng"], 1), "posts": r["posts"]} for r in rows]
        except Exception:
            return []


def save_profile_views(views: int):
    """Track profile view count (logged manually via /setprofileviews)."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS profile_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                views INTEGER,
                captured_at TEXT
            )
        """)
        conn.execute("INSERT INTO profile_views (views, captured_at) VALUES (?,?)",
                     (views, datetime.utcnow().isoformat()))


def get_profile_view_growth() -> dict:
    """Return current vs last week profile views."""
    with get_conn() as conn:
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS profile_views (id INTEGER PRIMARY KEY AUTOINCREMENT, views INTEGER, captured_at TEXT)")
            rows = conn.execute(
                "SELECT views, captured_at FROM profile_views ORDER BY id DESC LIMIT 10"
            ).fetchall()
        except Exception:
            return {}
    if not rows:
        return {}
    latest = rows[0]
    prev = rows[-1]
    delta = latest["views"] - prev["views"]
    return {
        "views": latest["views"],
        "delta": delta,
        "since": prev["captured_at"][:10],
    }


def get_lead_dm_pending() -> list:
    """Return hot leads (score >=3) not yet DM'd."""
    with get_conn() as conn:
        try:
            return conn.execute(
                "SELECT * FROM leads WHERE intent_score >= 3 AND dm_sent = 0 ORDER BY intent_score DESC LIMIT 10"
            ).fetchall()
        except Exception:
            return []


def mark_lead_dm_sent(lead_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE leads SET dm_sent=1 WHERE id=?", (lead_id,))


def save_analytics_snapshot(post_id, impressions, likes, comments, shares):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO analytics_snapshots (linkedin_post_id, impressions, likes, comments, shares, captured_at) VALUES (?,?,?,?,?,?)",
            (post_id, impressions, likes, comments, shares, datetime.utcnow().isoformat())
        )


def get_weekly_stats():
    """Return posts + totals for the last 7 days."""
    with get_conn() as conn:
        posts = conn.execute(
            "SELECT * FROM posts WHERE posted_at > datetime('now', '-7 days') AND status='posted' ORDER BY posted_at DESC"
        ).fetchall()
        totals = conn.execute("""
            SELECT
                COALESCE(SUM(impressions), 0) AS impressions,
                COALESCE(SUM(likes), 0) AS likes,
                COALESCE(SUM(comments), 0) AS comments,
                COALESCE(SUM(shares), 0) AS shares
            FROM analytics_snapshots a
            WHERE a.captured_at > datetime('now', '-7 days')
            AND a.id IN (
                SELECT MAX(id) FROM analytics_snapshots GROUP BY linkedin_post_id
            )
        """).fetchone()
        leads_count = conn.execute(
            "SELECT COUNT(*) AS c FROM leads WHERE seen_at > datetime('now', '-7 days')"
        ).fetchone()["c"]
        comments_replied = conn.execute(
            "SELECT COUNT(*) AS c FROM comments WHERE replied=1 AND seen_at > datetime('now', '-7 days')"
        ).fetchone()["c"]
    return {
        "posts": posts,
        "impressions": totals["impressions"],
        "likes": totals["likes"],
        "comments": totals["comments"],
        "shares": totals["shares"],
        "leads": leads_count,
        "replies_sent": comments_replied,
    }


def save_post(linkedin_post_id, topic, content, carousel_path):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO posts (linkedin_post_id, topic, content, carousel_path, posted_at, status) VALUES (?,?,?,?,?,?)",
            (linkedin_post_id, topic, content, carousel_path, datetime.utcnow().isoformat(), "posted")
        )


def get_active_post_ids():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT linkedin_post_id FROM posts "
            "WHERE status='posted' AND linkedin_post_id NOT LIKE 'buffer:%' "
            "ORDER BY posted_at DESC LIMIT 20"
        ).fetchall()
    return [r["linkedin_post_id"] for r in rows]


def save_comment(comment_id, post_id, author, text, profile_urn=None):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO comments (linkedin_comment_id, post_id, author_name, comment_text, profile_urn, seen_at) VALUES (?,?,?,?,?,?)",
            (comment_id, post_id, author, text, profile_urn, datetime.utcnow().isoformat())
        )


def get_unreplied_comments():
    """Return comments not yet replied to and not currently pending Telegram approval."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM comments WHERE replied=0 AND pending_reply=0"
        ).fetchall()


def mark_comment_pending(comment_id):
    """Mark comment as queued in Telegram — skip on next scan cycle."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE comments SET pending_reply=1 WHERE linkedin_comment_id=?",
            (comment_id,)
        )


def mark_comment_replied(comment_id):
    with get_conn() as conn:
        conn.execute(
            "UPDATE comments SET replied=1, pending_reply=0 WHERE linkedin_comment_id=?",
            (comment_id,)
        )


def get_post_content(post_id: str) -> str:
    """Look up the original post text for context-aware replies."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT content FROM posts WHERE linkedin_post_id=?", (post_id,)
        ).fetchone()
    return row["content"] if row and row["content"] else ""


def log_topic_used(topic, source):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO topics_used (topic, source, used_at) VALUES (?,?,?)",
            (topic, source, datetime.utcnow().isoformat())
        )


def get_recent_topics(hours=48):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT topic FROM topics_used WHERE used_at > datetime('now', ?)",
            (f"-{hours} hours",)
        ).fetchall()
    return [r["topic"] for r in rows]


def get_recent_sources(limit=3):
    """Return last N sources used, most-recent first."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT source FROM topics_used ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()
    return [r["source"] for r in rows]


# ============================================================
# CAROUSEL PERFORMANCE FEEDBACK LOOP
# ============================================================
def save_carousel_meta(post_id, pipeline, palette, archetype, topic):
    """Tag a posted carousel with its design combo so engagement can bias future picks."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS carousel_meta (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT, pipeline TEXT, palette TEXT, archetype TEXT, topic TEXT,
                created_at TEXT
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO carousel_meta (post_id, pipeline, palette, archetype, topic, created_at) VALUES (?,?,?,?,?,?)",
            (post_id, pipeline, palette or "", archetype or "", topic, datetime.utcnow().isoformat())
        )


def get_best_carousel_combo(pipeline: str, default_palette: str = None, default_archetype: str = None):
    """
    Look at last 30 carousels of this pipeline + their engagement (analytics_snapshots).
    Return (palette, archetype) of the best-performing combo, or the defaults if
    not enough data (<5 scored carousels).
    """
    with get_conn() as conn:
        try:
            rows = conn.execute("""
                SELECT cm.palette, cm.archetype,
                       (COALESCE(SUM(a.likes),0) + COALESCE(SUM(a.comments),0)*3 + COALESCE(SUM(a.shares),0)*2) AS eng
                FROM carousel_meta cm
                LEFT JOIN analytics_snapshots a ON a.linkedin_post_id = cm.post_id
                WHERE cm.pipeline = ?
                GROUP BY cm.post_id
                ORDER BY cm.created_at DESC
                LIMIT 30
            """, (pipeline,)).fetchall()
        except Exception:
            return default_palette, default_archetype

    scored = [r for r in rows if r["eng"] and r["eng"] > 0]
    if len(scored) < 5:
        return default_palette, default_archetype

    combo_eng = {}
    for r in scored:
        key = (r["palette"], r["archetype"])
        combo_eng[key] = combo_eng.get(key, 0) + r["eng"]
    best = max(combo_eng, key=combo_eng.get)
    return best[0] or default_palette, best[1] or default_archetype


def save_carousel_hook_ab(post_id: str, hook_a: str, hook_b: str, chosen: str):
    """Record A/B carousel-caption hook variants and which was chosen."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS carousel_hook_ab (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT, hook_a TEXT, hook_b TEXT, chosen TEXT, winner TEXT,
                created_at TEXT
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO carousel_hook_ab (post_id, hook_a, hook_b, chosen, created_at) VALUES (?,?,?,?,?)",
            (post_id, hook_a, hook_b, chosen, datetime.utcnow().isoformat())
        )


def get_carousel_hook_winner_style() -> str:
    """Bias future carousel caption hook style based on past A/B picks. Falls back to 'bold_stat'."""
    with get_conn() as conn:
        try:
            rows = conn.execute(
                "SELECT chosen FROM carousel_hook_ab WHERE chosen IS NOT NULL ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
        except Exception:
            return "bold_stat"
    if not rows:
        return "bold_stat"
    counts = {"bold_stat": 0, "question": 0, "controversial": 0}
    for r in rows:
        c = (r["chosen"] or "").strip().lower()
        if c in counts:
            counts[c] += 1
    return max(counts, key=counts.get)
