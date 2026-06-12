from database import (
    get_active_post_ids, save_comment,
    get_unreplied_comments, mark_comment_replied,
    mark_comment_pending, get_post_content,
)
from linkedin_client import get_post_comments, reply_to_comment
from content_generator import generate_comment_reply
from telegram_bot import send_reply_for_approval, send_notification


def scan_and_save_comments():
    """Fetch new comments from all active posts and store in DB."""
    post_ids = get_active_post_ids()
    for post_id in post_ids:
        comments = get_post_comments(post_id)
        for c in comments:
            if c["text"].strip():
                save_comment(c["id"], c["post_id"], c["author"], c["text"],
                             profile_urn=c.get("profile_urn"))
    print(f"[CommentMonitor] Scanned {len(post_ids)} posts")


def reply_to_pending_comments():
    """
    For each unreplied comment:
      1. Fetch original post text for context
      2. Generate reply in Rohit's voice
      3. Send to Telegram for approval (15 min window)
      4. Post on approve, skip on timeout/skip
    """
    pending = get_unreplied_comments()
    if not pending:
        return

    print(f"[CommentMonitor] {len(pending)} comments need replies")

    for row in pending:
        comment_id = row["linkedin_comment_id"]
        post_id    = row["post_id"]
        author     = row["author_name"] or "Someone"
        text       = row["comment_text"]

        # Mark pending immediately so next 30-min scan doesn't re-queue
        mark_comment_pending(comment_id)

        # Fetch original post text for context-aware reply
        post_content = get_post_content(post_id)

        try:
            reply = generate_comment_reply(
                post_content=post_content,
                comment_text=text,
                author=author,
            )
        except Exception as e:
            print(f"[CommentMonitor] Reply generation failed for {comment_id}: {e}")
            send_notification(f"⚠️ Reply gen failed for comment by {author}:\n{e}")
            continue

        # Telegram approval gate
        action = send_reply_for_approval(
            author=author,
            comment_text=text,
            reply_draft=reply,
            post_snippet=post_content[:120] if post_content else "",
        )

        if action == "approve":
            try:
                success = reply_to_comment(post_id, comment_id, reply)
                if success:
                    mark_comment_replied(comment_id)
                    print(f"[CommentMonitor] Replied to {author}: {reply[:60]}...")
                else:
                    print(f"[CommentMonitor] LinkedIn API rejected reply to {comment_id}")
                    send_notification(f"⚠️ LinkedIn rejected reply to {author}")
            except Exception as e:
                print(f"[CommentMonitor] Post reply failed for {comment_id}: {e}")
                send_notification(f"⚠️ Reply post failed for {author}:\n{e}")
        else:
            # Skipped or timed out — mark done so it doesn't resurface
            mark_comment_replied(comment_id)
            print(f"[CommentMonitor] Skipped reply to {author}")


def run():
    scan_and_save_comments()
    reply_to_pending_comments()
