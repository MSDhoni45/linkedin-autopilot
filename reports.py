"""
Weekly analytics reports + monthly strategy call reminder.
Both sent via email to INBOX_EMAIL.
"""
from datetime import datetime
from database import get_weekly_stats, save_analytics_snapshot, get_active_post_ids
from linkedin_client import get_post_stats
from email_sender import send_email


def refresh_analytics_snapshots():
    """Pull fresh stats for all recent posts and store them."""
    post_ids = get_active_post_ids()
    for pid in post_ids:
        try:
            s = get_post_stats(pid)
            save_analytics_snapshot(
                pid, s["impressions"], s["likes"], s["comments"], s["shares"]
            )
        except Exception as e:
            print(f"[Analytics] Failed {pid}: {e}")
    print(f"[Analytics] Snapshotted {len(post_ids)} posts")


def send_weekly_report():
    refresh_analytics_snapshots()
    stats = get_weekly_stats()
    posts = stats["posts"]
    if not posts:
        print("[Report] No posts this week, skipping")
        return False

    post_rows = ""
    for p in posts[:10]:
        post_rows += f"""
        <tr>
          <td style="padding:10px;border-bottom:1px solid #eee;">
            <b>{(p['topic'] or '')[:70]}</b><br>
            <span style="color:#888;font-size:12px;">{p['posted_at'][:16]}</span>
          </td>
        </tr>
        """

    html = f"""
    <html><body style="font-family:-apple-system,Helvetica,sans-serif;max-width:680px;margin:auto;padding:20px;">
      <h1 style="color:#000;border-bottom:3px solid #dc3c28;padding-bottom:8px;">
        WEEKLY REPORT · INFLUNEXUS AUTOPILOT
      </h1>
      <p style="color:#666;">Week ending {datetime.utcnow().strftime('%b %d, %Y')}</p>

      <div style="display:flex;gap:16px;margin:24px 0;flex-wrap:wrap;">
        <div style="flex:1;min-width:140px;background:#000;color:#fff;padding:20px;border-radius:4px;">
          <div style="font-size:32px;font-weight:bold;">{len(posts)}</div>
          <div style="font-size:12px;letter-spacing:2px;">POSTS</div>
        </div>
        <div style="flex:1;min-width:140px;background:#000;color:#fff;padding:20px;border-radius:4px;">
          <div style="font-size:32px;font-weight:bold;">{stats['impressions']:,}</div>
          <div style="font-size:12px;letter-spacing:2px;">IMPRESSIONS (EST.)</div>
        </div>
        <div style="flex:1;min-width:140px;background:#000;color:#fff;padding:20px;border-radius:4px;">
          <div style="font-size:32px;font-weight:bold;">{stats['likes']}</div>
          <div style="font-size:12px;letter-spacing:2px;">LIKES</div>
        </div>
        <div style="flex:1;min-width:140px;background:#dc3c28;color:#fff;padding:20px;border-radius:4px;">
          <div style="font-size:32px;font-weight:bold;">{stats['leads']}</div>
          <div style="font-size:12px;letter-spacing:2px;">HOT LEADS</div>
        </div>
      </div>

      <h2 style="color:#000;">This week's posts</h2>
      <table style="width:100%;border-collapse:collapse;background:#fafafa;">
        {post_rows}
      </table>

      <div style="margin-top:32px;padding:16px;background:#f5f5f5;border-left:4px solid #dc3c28;">
        <b>Activity summary</b><br>
        Comments replied: {stats['replies_sent']}<br>
        New leads detected: {stats['leads']}<br>
        Total comments received: {stats['comments']}
      </div>

      <p style="color:#888;font-size:12px;margin-top:32px;">
        — INFLUNEXUS Autopilot · Rohit Kumar<br>
        Impressions are estimated from engagement (LinkedIn Marketing API not enabled).
      </p>
    </body></html>
    """
    return send_email(
        f"[Weekly Report] {len(posts)} posts · {stats['likes']} likes · {stats['leads']} leads",
        html,
    )


def send_weekly_telegram_report():
    """#16 Upgraded weekly report — best post, worst post, next-week recommendation.
    Sent to Telegram in addition to email. Call from weekly_report_job."""
    try:
        from database import get_conn
        from telegram_bot import send_notification

        # Pull posts from last 7 days with analytics
        with get_conn() as conn:
            rows = conn.execute("""
                SELECT p.topic, p.content, p.posted_at,
                       COALESCE(a.likes,0) AS likes,
                       COALESCE(a.comments,0) AS comments,
                       COALESCE(a.shares,0) AS shares,
                       (COALESCE(a.likes,0) + COALESCE(a.comments,0)*3 + COALESCE(a.shares,0)*2) AS eng
                FROM posts p
                LEFT JOIN analytics_snapshots a ON a.linkedin_post_id = p.linkedin_post_id
                WHERE p.posted_at >= datetime('now', '-7 days')
                  AND a.id IN (SELECT MAX(id) FROM analytics_snapshots GROUP BY linkedin_post_id)
                ORDER BY eng DESC
            """).fetchall()

        if not rows:
            send_notification("📊 Weekly report: no posts with analytics data yet.")
            return

        best = rows[0]
        worst = rows[-1] if len(rows) > 1 else None

        # Derive simple recommendation
        def _rec(topic_str: str) -> str:
            tl = (topic_str or "").lower()
            if "personal" in tl or "story" in tl or "founder" in tl:
                return "Personal story format drove top engagement → post one more founder story next week."
            if "carousel" in tl:
                return "Carousel performed best → prioritize carousel slots this week."
            if "case_study" in tl:
                return "Case study topped this week → write another client win story."
            if "poll" in tl:
                return "Poll got most engagement → run another poll Thursday."
            return "Text post won this week → experiment with a different opening style (story vs direct)."

        lines = [
            "📊 *Weekly Performance Report*\n",
            f"Posts this week: {len(rows)}",
            f"Total engagement: {sum(r['eng'] for r in rows):,}\n",
            f"🥇 *Best post*\n_{best['topic'][:60]}_\n"
            f"  👍 {best['likes']}  💬 {best['comments']}  🔄 {best['shares']}  Score: {best['eng']}",
        ]
        if worst and worst != best:
            lines += [
                f"\n📉 *Weakest post*\n_{worst['topic'][:60]}_\n"
                f"  👍 {worst['likes']}  💬 {worst['comments']}  🔄 {worst['shares']}  Score: {worst['eng']}",
            ]
        lines += [
            f"\n💡 *Recommendation*\n{_rec(best['topic'])}",
            "\n_Run /timing to see your best posting hours._",
        ]

        # Profile view growth if available
        try:
            from database import get_profile_view_growth
            pv = get_profile_view_growth()
            if pv:
                sign = "+" if pv["delta"] >= 0 else ""
                lines.append(f"\n👁 Profile views: {pv['views']:,} ({sign}{pv['delta']:,} since {pv['since']})")
        except Exception:
            pass

        send_notification("\n".join(lines))
    except Exception as e:
        print(f"[weekly_telegram_report] Error: {e}")


def send_monthly_strategy_reminder():
    """Prompts Rohit to book a 1:1 strategy session with himself + sends an
    agenda based on the month's performance."""
    stats = get_weekly_stats()  # reusing last-7 for the template
    html = f"""
    <html><body style="font-family:-apple-system,Helvetica,sans-serif;max-width:640px;margin:auto;padding:24px;">
      <h1 style="color:#000;border-bottom:3px solid #dc3c28;padding-bottom:8px;">
        MONTHLY STRATEGY CALL
      </h1>
      <p>Time for your monthly review. Block 30 minutes this week.</p>

      <h3>Suggested agenda</h3>
      <ol style="line-height:1.8;">
        <li>Review last month's numbers (impressions, followers, leads)</li>
        <li>Which 3 posts performed best? Why?</li>
        <li>Which 3 posts underperformed? Adjust niche keywords if needed.</li>
        <li>Are current brand palettes working? Rotate variants if stale.</li>
        <li>Lead pipeline: who should you DM next week?</li>
        <li>One experiment to try next month (new topic cluster, new format, new CTA)</li>
      </ol>

      <h3>Recent 7-day snapshot</h3>
      <ul>
        <li>{len(stats['posts'])} posts published</li>
        <li>~{stats['impressions']:,} estimated impressions</li>
        <li>{stats['likes']} likes, {stats['comments']} comments</li>
        <li>{stats['leads']} hot leads flagged</li>
      </ul>

      <p style="margin-top:24px;padding:12px;background:#fff3e0;border-left:4px solid #f57c00;">
        <b>Action:</b> Block 30 min on your calendar now for strategy review.
      </p>

      <p style="color:#888;font-size:12px;margin-top:32px;">— Autopilot</p>
    </body></html>
    """
    return send_email("[Monthly] Time for your LinkedIn strategy review", html)
