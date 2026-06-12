"""
Lead detector — scans LinkedIn comments for buying intent signals and
emails hot leads to INBOX_EMAIL. Uses keyword scoring (free, no tokens).

Score:
  +3  strong buy signals (DM me, how much, pricing, hire, work with)
  +2  medium interest (interested, tell me more, sounds great, need this)
  +1  soft signal (love this, curious, looking for)
  -2  spam / emoji-only / generic 'great post'
Threshold >= 3 -> email immediately.
"""
from database import get_conn, save_lead, get_unsent_leads, mark_lead_emailed
from email_sender import send_email

STRONG = [
    "dm me", "dm'd you", "send me a message", "pricing", "how much", "cost",
    "rate card", "hire you", "work with you", "book a call", "let's connect",
    "reach out", "email me", "contact me", "quote", "proposal", "need this for",
    "interested in hiring", "looking to hire", "help me with", "help my team",
    "can you do this for", "can you help us",
]
MEDIUM = [
    "interested", "tell me more", "sounds great", "i need this", "we need this",
    "looking for", "love to learn", "how do you", "how did you", "what tool",
    "what stack", "what's the process", "can you share", "share the",
]
SOFT = [
    "love this", "amazing work", "curious", "inspiring", "this is dope",
    "brilliant", "genius", "how?",
]
SPAM = [
    "great post", "nice post", "well said", "agreed", "100%", "spot on",
]


def _score(text: str) -> tuple[float, str]:
    t = text.lower()
    score = 0.0
    reasons = []
    for k in STRONG:
        if k in t:
            score += 3
            reasons.append(f"strong:{k}")
    for k in MEDIUM:
        if k in t:
            score += 2
            reasons.append(f"medium:{k}")
    for k in SOFT:
        if k in t:
            score += 1
            reasons.append(f"soft:{k}")
    for k in SPAM:
        if k in t and len(t) < 40:
            score -= 2
            reasons.append(f"spam:{k}")
    # Short comments with questions get a small boost
    if "?" in t and 20 < len(t) < 400:
        score += 0.5
        reasons.append("question")
    return score, ", ".join(reasons[:5])


def scan_comments_for_leads():
    """Scan all comments and store any that look like leads."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT linkedin_comment_id, post_id, author_name, comment_text, profile_urn FROM comments "
            "WHERE linkedin_comment_id NOT IN (SELECT linkedin_comment_id FROM leads)"
        ).fetchall()
    new_leads = 0
    for r in rows:
        score, reason = _score(r["comment_text"])
        if score >= 2:
            save_lead(
                r["linkedin_comment_id"], r["post_id"],
                r["author_name"], r["comment_text"], score, reason,
                profile_urn=r["profile_urn"],
            )
            new_leads += 1
    if new_leads:
        print(f"[Leads] Detected {new_leads} new leads")
    return new_leads


def email_pending_leads():
    """Email any hot leads (score >= 3) that haven't been emailed yet."""
    leads = get_unsent_leads()
    hot = [l for l in leads if l["intent_score"] >= 3]
    if not hot:
        return 0
    rows_html = ""
    for l in hot:
        rows_html += f"""
        <tr>
          <td style="padding:12px;border-bottom:1px solid #eee;">
            <b>{l['author_name']}</b><br>
            <span style="color:#888;font-size:12px;">Score: {l['intent_score']} · {l['intent_reason']}</span>
            <p style="margin:8px 0;color:#333;">{l['comment_text']}</p>
            <span style="font-size:11px;color:#999;">Post: {l['post_id']}</span>
          </td>
        </tr>
        """
    html = f"""
    <html><body style="font-family:-apple-system,Helvetica,sans-serif;max-width:640px;margin:auto;">
      <h2 style="color:#0a72b9;">{len(hot)} new LinkedIn lead(s)</h2>
      <p>These commenters showed buying intent on your posts.</p>
      <table style="width:100%;border-collapse:collapse;background:#fafafa;">
        {rows_html}
      </table>
      <p style="color:#888;font-size:12px;margin-top:24px;">
        — LinkedIn Autopilot · influnexus.com
      </p>
    </body></html>
    """
    if send_email(f"[Leads] {len(hot)} hot LinkedIn comment(s)", html):
        for l in hot:
            mark_lead_emailed(l["id"])
        return len(hot)
    return 0


def generate_lead_dm(author: str, comment_text: str, post_topic: str) -> str:
    """
    Generate a warm, personalised DM for a hot lead in Rohit's voice.
    Short (60-80 words), specific to what they commented, soft CTA.
    """
    import requests as _req, os as _os
    or_key = _os.getenv("OPENROUTER_API_KEY", "")
    system = (
        "You are Rohit Kumar, founder of Influnexus — a creative + AI production agency. "
        "Write a short, warm LinkedIn DM to someone who left a buying-intent comment on your post. "
        "Rules: 60-80 words max. Reference their exact comment. No formal salutation. "
        "No 'I hope this message finds you well'. No 'I noticed you commented'. "
        "Sound like a real founder sending a quick personal message, not a sales template. "
        "End with one soft question, not a hard CTA. Output ONLY the message text."
    )
    user = (
        f"My post was about: {post_topic}\n"
        f"Their comment: {comment_text}\n"
        f"Their name: {author}\n\n"
        "Write the DM:"
    )
    try:
        r = _req.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
            json={"model": "meta-llama/llama-3.3-70b-instruct:free",
                  "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}],
                  "max_tokens": 200},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"Hey {author}, saw your comment — would love to connect and chat. What's your use case?"


_DM_DAILY_LIMIT = 5  # Max DMs per day — stay safe, avoid LinkedIn rate limits

def _dm_sent_today() -> int:
    """Count DMs marked sent in last 24h."""
    from database import get_conn
    import datetime as _dt
    since = (_dt.datetime.utcnow() - _dt.timedelta(hours=24)).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as n FROM leads WHERE dm_sent=1 AND seen_at > ?", (since,)
        ).fetchone()
    return row["n"] if row else 0


def send_warm_dms():
    """
    For hot leads (score>=3) not yet DM'd:
      1. Generate personalised message in Rohit's voice
      2. Send to Telegram for approval (10 min window)
      3. On approve — send LinkedIn connection request with note (acts as DM)
      4. Cap: max 5/day to stay safe with LinkedIn limits

    profile_urn from comments table = "urn:li:person:ABC123"
    Person ID extracted = "ABC123" → used in connection request.
    """
    from database import get_lead_dm_pending, mark_lead_dm_sent, get_conn
    from telegram_bot import send_draft_for_approval, send_notification
    from linkedin_client import send_connection_request, send_message

    pending = get_lead_dm_pending()
    if not pending:
        return

    sent_today = _dm_sent_today()
    if sent_today >= _DM_DAILY_LIMIT:
        print(f"[Leads] Daily DM limit reached ({sent_today}/{_DM_DAILY_LIMIT}) — skipping")
        return

    print(f"[Leads] {len(pending)} warm DMs queued, {sent_today}/{_DM_DAILY_LIMIT} sent today")

    for lead in pending:
        if sent_today >= _DM_DAILY_LIMIT:
            break

        author    = lead["author_name"] or "there"
        comment   = lead["comment_text"]
        post_id   = lead["post_id"]
        lead_id   = lead["id"]
        p_urn     = lead["profile_urn"] or ""  # "urn:li:person:ABC123"

        # Get post topic
        with get_conn() as conn:
            row = conn.execute("SELECT topic FROM posts WHERE linkedin_post_id=?", (post_id,)).fetchone()
        post_topic = row["topic"] if row else "AI and technology"

        # Generate DM (max 300 chars for connection note)
        try:
            dm_text = generate_lead_dm(author, comment, post_topic)
            dm_text = dm_text[:290]  # LinkedIn connection note hard cap
        except Exception as e:
            print(f"[Leads] DM gen failed for {author}: {e}")
            continue

        # Telegram approval — show profile URN so user can verify
        p_id = p_urn.split(":")[-1] if p_urn else "unknown"
        action = send_draft_for_approval(
            topic=f"DM → {author} (score:{lead['intent_score']})",
            post_text=(
                f"Profile: linkedin.com/in/{p_id}\n"
                f"Comment: {comment[:120]}\n\n"
                f"Message:\n{dm_text}"
            ),
            source="lead-dm",
            label="🎯 LEAD DM",
        )

        if action != "approve":
            print(f"[Leads] DM skipped for {author}")
            continue

        # Send via LinkedIn API
        sent = False

        # Path A: try direct message (requires 1st-degree connection)
        if p_urn and p_urn.startswith("urn:li:person:"):
            try:
                sent = send_message(p_urn, dm_text)
                if sent:
                    print(f"[Leads] DM sent to {author} ({p_urn})")
            except Exception as e:
                print(f"[Leads] Direct message failed ({e}), trying connection request...")

        # Path B: connection request with personalised note (works for non-connections)
        if not sent and p_urn and p_urn.startswith("urn:li:person:"):
            try:
                sent = send_connection_request(p_urn, dm_text)
                if sent:
                    print(f"[Leads] Connection request sent to {author} ({p_urn})")
            except Exception as e:
                print(f"[Leads] Connection request failed: {e}")

        if sent:
            mark_lead_dm_sent(lead_id)
            send_notification(f"✅ DM sent to {author}\nProfile: linkedin.com/in/{p_id}")
            sent_today += 1
            # Start DM follow-up sequence (Day 4 + Day 7)
            try:
                from database import save_dm_sequence
                save_dm_sequence(lead_id, author, p_urn, dm_text)
            except Exception:
                pass
        elif not p_urn:
            # No URN available — this lead came from old data before URN tracking
            mark_lead_dm_sent(lead_id)
            send_notification(
                f"⚠️ No profile URN for {author} — send manually:\n\n{dm_text}"
            )
        else:
            send_notification(f"❌ DM failed for {author} ({p_urn})\nMessage saved:\n{dm_text}")


def run():
    scan_comments_for_leads()
    email_pending_leads()
    send_warm_dms()
