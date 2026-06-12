"""
Twitter/X cross-posting client.
Posts a trimmed version of LinkedIn text to Twitter (280 char thread or single tweet).
Activated when TWITTER_API_KEY is present in .env.
"""
import os
import urllib3
urllib3.util.connection.HAS_IPV6 = False

from dotenv import load_dotenv
load_dotenv(override=True)

TWITTER_API_KEY            = os.getenv("TWITTER_API_KEY", "")
TWITTER_API_SECRET         = os.getenv("TWITTER_API_SECRET", "")
TWITTER_ACCESS_TOKEN       = os.getenv("TWITTER_ACCESS_TOKEN", "")
TWITTER_ACCESS_TOKEN_SECRET = os.getenv("TWITTER_ACCESS_TOKEN_SECRET", "")

ENABLED = all([TWITTER_API_KEY, TWITTER_API_SECRET,
               TWITTER_ACCESS_TOKEN, TWITTER_ACCESS_TOKEN_SECRET])


def _get_client():
    import tweepy
    return tweepy.Client(
        consumer_key=TWITTER_API_KEY,
        consumer_secret=TWITTER_API_SECRET,
        access_token=TWITTER_ACCESS_TOKEN,
        access_token_secret=TWITTER_ACCESS_TOKEN_SECRET,
    )


def _split_thread(text: str, limit: int = 270) -> list[str]:
    """Split long text into tweet-sized chunks. Adds (1/N) numbering."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    tweets = []
    current = ""
    for para in paragraphs:
        if len(para) <= limit:
            if len(current) + len(para) + 2 <= limit:
                current = (current + "\n\n" + para).strip() if current else para
            else:
                if current:
                    tweets.append(current)
                current = para
        else:
            # Split long paragraph by sentences
            if current:
                tweets.append(current)
                current = ""
            words = para.split()
            chunk = ""
            for w in words:
                if len(chunk) + len(w) + 1 <= limit:
                    chunk = (chunk + " " + w).strip()
                else:
                    tweets.append(chunk)
                    chunk = w
            if chunk:
                tweets.append(chunk)
    if current:
        tweets.append(current)

    if len(tweets) > 1:
        total = len(tweets)
        tweets = [f"{t}\n\n({i+1}/{total})" for i, t in enumerate(tweets)]
    return tweets


def post_thread(text: str, hashtags: str = "") -> dict:
    """
    Post LinkedIn text as Twitter thread.
    Returns {"ok": True, "tweet_ids": [...]} or {"ok": False, "error": "..."}
    """
    if not ENABLED:
        return {"ok": False, "error": "Twitter not configured — add TWITTER_API_KEY to .env"}

    try:
        client = _get_client()
        # Append hashtags to last tweet only
        tweets = _split_thread(text)
        if hashtags and tweets:
            last = tweets[-1]
            candidate = last + "\n" + hashtags
            tweets[-1] = candidate if len(candidate) <= 280 else last

        tweet_ids = []
        reply_to = None
        for tweet in tweets:
            kwargs = {"text": tweet}
            if reply_to:
                kwargs["in_reply_to_tweet_id"] = reply_to
            resp = client.create_tweet(**kwargs)
            tweet_id = resp.data["id"]
            tweet_ids.append(tweet_id)
            reply_to = tweet_id

        print(f"[Twitter] Posted {len(tweet_ids)}-tweet thread. First ID: {tweet_ids[0]}")
        return {"ok": True, "tweet_ids": tweet_ids}

    except Exception as e:
        print(f"[Twitter] Post failed: {e}")
        return {"ok": False, "error": str(e)}


def _get_v1_api():
    """v1.1 API needed for media_upload (v2 has no media endpoint)."""
    import tweepy
    auth = tweepy.OAuth1UserHandler(
        TWITTER_API_KEY, TWITTER_API_SECRET,
        TWITTER_ACCESS_TOKEN, TWITTER_ACCESS_TOKEN_SECRET,
    )
    return tweepy.API(auth)


def post_with_images(text: str, image_paths: list[str], hashtags: str = "") -> dict:
    """
    Post a single tweet with up to 4 images attached (carousel cover use-case).
    Falls back to text-only thread if media upload fails.
    Returns {"ok": True, "tweet_ids": [...]} or {"ok": False, "error": "..."}
    """
    if not ENABLED:
        return {"ok": False, "error": "Twitter not configured — add TWITTER_API_KEY to .env"}

    try:
        v1 = _get_v1_api()
        media_ids = []
        for p in image_paths[:4]:
            try:
                media = v1.media_upload(filename=p)
                media_ids.append(media.media_id)
            except Exception as up_e:
                print(f"[Twitter] media_upload failed for {p}: {up_e}")

        hook = shorten_for_twitter(text)
        if hashtags:
            candidate = hook + "\n" + hashtags
            hook = candidate if len(candidate) <= 280 else hook

        client = _get_client()
        kwargs = {"text": hook}
        if media_ids:
            kwargs["media_ids"] = media_ids
        resp = client.create_tweet(**kwargs)
        tweet_id = resp.data["id"]
        print(f"[Twitter] Posted tweet with {len(media_ids)} image(s). ID: {tweet_id}")
        return {"ok": True, "tweet_ids": [tweet_id]}

    except Exception as e:
        print(f"[Twitter] Image post failed: {e}")
        return {"ok": False, "error": str(e)}


def post_thread_with_cover_image(cover_text: str, cover_image: str, slide_insights: list[str], hashtags: str = "") -> dict:
    """
    AI/Tech audience on X rewards threads. Cover tweet w/ slide-1 image,
    then reply-thread unpacking each slide's insight as text — more impressions.
    Returns {"ok": True, "tweet_ids": [...]} or {"ok": False, "error": "..."}
    """
    if not ENABLED:
        return {"ok": False, "error": "Twitter not configured — add TWITTER_API_KEY to .env"}

    try:
        v1 = _get_v1_api()
        media_ids = []
        try:
            media = v1.media_upload(filename=cover_image)
            media_ids.append(media.media_id)
        except Exception as up_e:
            print(f"[Twitter] cover media_upload failed: {up_e}")

        client = _get_client()
        cover = shorten_for_twitter(cover_text)
        kwargs = {"text": cover}
        if media_ids:
            kwargs["media_ids"] = media_ids
        resp = client.create_tweet(**kwargs)
        tweet_ids = [resp.data["id"]]
        reply_to = tweet_ids[0]

        for i, insight in enumerate(slide_insights, start=1):
            chunk = insight.strip()
            if not chunk:
                continue
            tweet = f"{i}/ {chunk}"[:270]
            if i == len(slide_insights) and hashtags:
                candidate = tweet + "\n" + hashtags
                tweet = candidate if len(candidate) <= 280 else tweet
            resp = client.create_tweet(text=tweet, in_reply_to_tweet_id=reply_to)
            reply_to = resp.data["id"]
            tweet_ids.append(reply_to)

        print(f"[Twitter] Posted cover+thread, {len(tweet_ids)} tweets. First ID: {tweet_ids[0]}")
        return {"ok": True, "tweet_ids": tweet_ids}

    except Exception as e:
        print(f"[Twitter] Cover-thread post failed: {e}")
        return {"ok": False, "error": str(e)}


def shorten_for_twitter(linkedin_text: str) -> str:
    """
    Extract the best single tweet (hook line) from a LinkedIn post.
    Used when you want a punchy single tweet instead of full thread.
    """
    lines = [l.strip() for l in linkedin_text.split("\n") if l.strip()]
    # First non-empty line is usually the hook
    hook = lines[0] if lines else linkedin_text[:270]
    if len(hook) > 270:
        hook = hook[:267] + "..."
    return hook
