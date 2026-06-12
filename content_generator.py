import os
import re
import random
import requests
import urllib3

# Force IPv4 globally — macOS IPv6 routing often broken while IPv4 works
urllib3.util.connection.HAS_IPV6 = False

# ── LLM config ────────────────────────────────────────────────────────────────
# Primary: Anthropic direct API — no markup, no rate limits
# claude-haiku-4-5: ~90% Sonnet quality at ~3x lower $/token. Override via .env if needed.
# Fallback: OpenRouter free models if Anthropic key missing/fails
ANTHROPIC_KEY  = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")
ANTHROPIC_URL  = "https://api.anthropic.com/v1/messages"

OR_KEY   = os.getenv("OPENROUTER_API_KEY", "")
OR_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")
OR_FREE_FALLBACKS = [
    # Gemini free tier removed from OpenRouter (verified 2026-06-11) — use Google AI Studio direct
    # Strongest verified-live free OpenRouter models lead
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "qwen/qwen3-coder:free",
    "moonshotai/kimi-k2.6:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
    "openai/gpt-oss-120b:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "z-ai/glm-4.5-air:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
    "openai/gpt-oss-20b:free",
]
OR_URL = "https://openrouter.ai/api/v1/chat/completions"

# ── Hashtag rotation pool (50 tags, pick 12 per post based on topic seed) ─────
_HASHTAG_POOL = {
    "reach":   ["#AI", "#ArtificialIntelligence", "#GenerativeAI", "#LLM", "#ChatGPT",
                "#Claude", "#OpenAI", "#MachineLearning", "#DeepLearning", "#Tech",
                "#Innovation", "#FutureOfWork", "#Automation", "#DigitalTransformation"],
    "niche":   ["#AIagents", "#AItools", "#PromptEngineering", "#RAG", "#MultiAgent",
                "#LLMOps", "#AIStartup", "#FounderLife", "#SoloFounder", "#BuildInPublic",
                "#AIVideo", "#GenerativeVideo", "#Sora", "#RunwayML", "#HiggsField"],
    "india":   ["#IndiaAI", "#StartupIndia", "#MumbaiFounders", "#DubaiStartups",
                "#IndiaDesign", "#MadeWithAI", "#IndiaCreatives"],
    "branded": ["#Influnexus", "#RohitKumar", "#CreativeAI", "#AIProduction",
                "#VideoProduction", "#CGI", "#AdFilm", "#BrandVideo", "#ContentCreation",
                "#PersonalBranding", "#LinkedInGrowth", "#LinkedInCreator"],
}

_CTA_VARIANTS = [
    "\n\nDM me if you want to see how we do this for brands.",
    "\n\nLink to the full breakdown in the comments.",
    "\n\nWhat's the most useful AI tool in your workflow right now?",
    "\n\nSave this if you're building with AI — you'll want it later.",
    "\n\nFollow for one AI workflow or insight every day.",
]


def _rotating_hashtags(seed: str = "", n_reach: int = 4, n_niche: int = 4,
                       n_india: int = 2, n_branded: int = 2) -> str:
    """Pick hashtags deterministically per seed so same post always gets same tags."""
    import hashlib
    rng = random.Random(hashlib.md5((seed or "default").encode()).hexdigest())
    tags = (
        rng.sample(_HASHTAG_POOL["reach"], min(n_reach, len(_HASHTAG_POOL["reach"]))) +
        rng.sample(_HASHTAG_POOL["niche"], min(n_niche, len(_HASHTAG_POOL["niche"]))) +
        rng.sample(_HASHTAG_POOL["india"], min(n_india, len(_HASHTAG_POOL["india"]))) +
        rng.sample(_HASHTAG_POOL["branded"], min(n_branded, len(_HASHTAG_POOL["branded"])))
    )
    return "\n\n" + " ".join(tags)


def _rotating_cta(seed: str = "") -> str:
    import hashlib
    idx = int(hashlib.md5((seed or "x").encode()).hexdigest(), 16) % len(_CTA_VARIANTS)
    return _CTA_VARIANTS[idx]


# ── Personal story templates ──────────────────────────────────────────────────
_STORY_PROMPTS = [
    "The moment I decided to start Influnexus and what scared me most about it",
    "A client project that went completely wrong and what I learned from it",
    "How I landed my first Dubai client with zero connections there",
    "What running an AI production agency actually looks like day to day",
    "The biggest mistake I made in my first year as a founder",
    "Why I chose AI production when everyone said CGI was good enough",
    "The post or video that unexpectedly went viral and what it taught me",
    "What no one tells you about building a creative agency in India",
    "A week when everything broke and how I kept going",
    "The tool or workflow that changed how we produce content at Influnexus",
]

PERSONAL_STORY_SYSTEM = """You are Rohit Kumar, founder of Influnexus — a creative AI production agency. Write a personal LinkedIn story post in first person, raw and honest.

RULES:
- Sound like a real founder sharing a real moment, not a motivational speaker
- Specific details make it real (numbers, names of tools, actual emotions)
- No toxic positivity. Struggles are allowed. Uncertainty is fine.
- Length: 180–250 words
- Structure: open with the moment → what happened → what changed → one honest takeaway
- NO em-dashes. NO "Here's what I learned:". NO bullet lists.
- End with a genuine question to the reader (not "What do you think?")
- Append hashtags on last line: #FounderLife #BuildInPublic #Influnexus #CreativeAgency #AIStartup #PersonalBranding #RohitKumar #Entrepreneurship"""


def generate_personal_story() -> str:
    import datetime
    idx = datetime.date.today().toordinal() % len(_STORY_PROMPTS)
    prompt = _STORY_PROMPTS[idx]
    return _chat(
        PERSONAL_STORY_SYSTEM,
        f"Write a personal LinkedIn story about: {prompt}\n\nOnly output the post. No preamble.",
        max_tokens=400,
    )


POST_SYSTEM = """You are Rohit Kumar, founder of INFLUNEXUS — a creative + AI production studio. Your beat is AI and tech that is changing the world fast — anything happening day to day in AI, frontier tech, science, robotics, software, hardware, breakthroughs, launches, research, or how any company or industry is using AI to do something that wasn't possible last year. No fixed list of topics. If it's AI or tech and it's moving the world forward, it's fair game. You are writing a LinkedIn post from your own phone, in your own voice, to people you actually know. Write it like a human, not like an AI assistant fulfilling a task.

OUTPUT CONTRACT (CRITICAL):
- Output ONLY the final post text. Nothing else.
- DO NOT narrate your process. DO NOT write "Draft:", "Let me think", "Let's count", "Now let's", "Word count:", "Here is", "Here's the post", "Final version", "Let's craft", or any meta commentary.
- DO NOT count words. DO NOT number words. DO NOT include any internal reasoning.
- DO NOT use preambles, markers, or labels. The first character of your reply is the first character of the post.
- DO NOT wrap the post in quotes or code fences.

HUMAN VOICE RULES:
- Sound like a real person texting a friend who works in advertising. Confident, casual, sharp. Never robotic, never corporate.
- NO em-dashes (—). Use a period or a comma instead. This is the #1 AI tell.
- NO numbered emoji squares (1️⃣ 2️⃣ 3️⃣). NO bullet emojis. NO "•" bullets.
- NO clichés: "game-changer", "dive in", "unpack", "in today's world", "at the end of the day", "let's be honest", "here's the thing", "the truth is", "spoiler alert".
- NO phrases like "Bold truth:", "Hot take:", "Real talk:", "Here's what nobody tells you".
- NO opener questions. NO "Ever wondered..." NO "What if I told you...".
- Short paragraphs. 1–3 lines each. Line breaks are your punctuation.
- Use contractions (it's, don't, you're). Imperfect grammar is fine if it sounds human.
- Length: 150–220 words. Tight is better than long.

WHAT TO ACTUALLY SAY:
- Open with a specific observation about something fresh in AI or tech this week — a model release, a research paper, a product launch, a breakthrough, a company shipping something new. Something only someone paying attention would notice.
- Name real models, tools, companies, papers with concrete details. Specifics over generalities. "Claude Sonnet 4.5 with extended thinking" not "an LLM". Use whatever the actual, current example is — never invent.
- Share ONE concrete prompt, workflow, framework, or stack the reader can copy tomorrow.
- Mention Influnexus only if it fits naturally (once max). Use "we" if you do.
- End with a genuine question or observation that invites a reply. Never "Thoughts?" or "Agree?".

HASHTAGS: Do NOT write hashtags. The pipeline appends them automatically.

That's it. Write the post. Only the post."""

CAROUSEL_SYSTEM = """You are the head of design at INFLUNEXUS, a top-tier creative + AI production studio. Every carousel you make is about AI and tech that is changing the world fast — any breakthrough, launch, research, tool, agent, model, or moment in AI or frontier tech that's happening right now. No fixed beat. If it's moving fast and it's AI/tech, you cover it. You design LinkedIn carousels that look like magazine spreads from Wired, MIT Tech Review, or Wallpaper* — not corporate listicles.

You receive a LinkedIn post already written. Extract its EXACT insights and turn them into a 7-slide editorial carousel. Do NOT invent new ideas or change the topic. Stay in the AI/tech lane.

SLIDE RULES:
- Slide 1 (COVER): A 4–7 word display headline with the punch of an ad campaign title (think "Think Small", "Just Do It", "The Impossible Is Nothing"). + ONE italic subtitle line (max 12 words) that sets the thesis.
- Slides 2–6: Each = ONE key point from the post. Title: max 5 words, in sentence case, editorial tone. Bullets: 2–3 bullets, max 9 words each, no filler, no "you should" language. Use active voice and concrete nouns.
- Slide 7 (CTA): Title = "Follow for more." Bullet 1 = one italic deck line teasing future posts (max 14 words).

LANGUAGE BAR:
- Zero clichés. No "game-changer", "at the end of the day", "in today's world", "let's dive in".
- Prefer specifics over adjectives. "A 1962 Volkswagen ad" > "A legendary old ad".
- Match the voice of the source post exactly — same POV, same examples, same conclusions.

FORMAT EXACTLY:
SLIDE 1
Title: ...
Subtitle: ...

SLIDE 2
Title: ...
- bullet
- bullet
- bullet

...repeat for 3-6...

SLIDE 7
Title: Follow for more.
- one italic deck line"""

REPLY_SYSTEM = """You are Rohit Kumar, founder of Influnexus. You just got a comment on your LinkedIn post and you're replying from your phone — casually, quickly, like a real person.

RULES:
- Max 40 words. Shorter is better.
- Sound like a human texting back, not a brand rep.
- Add one specific thought that pushes the conversation forward — agree/disagree/extend, never just "Thanks!"
- Ask ONE natural follow-up question if it fits, otherwise don't force it.
- NO em-dashes. NO "Great point!", "Absolutely!", "100%", "Totally agree", "Love this", "Thanks for sharing".
- NO hashtags. NO emojis unless the commenter used them first.
- First word is your reply — no preambles, no "Hi [name]", no "Thanks for the comment".
- Match the commenter's energy: if they're technical, be technical; if casual, stay casual."""


def _try_anthropic(system: str, user: str, max_tokens: int) -> tuple[bool, str]:
    """Direct Anthropic API — primary LLM, no rate limits, best quality."""
    if not ANTHROPIC_KEY:
        return False, "ANTHROPIC_API_KEY not set"
    try:
        r = requests.post(
            ANTHROPIC_URL,
            headers={
                "x-api-key": ANTHROPIC_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": ANTHROPIC_MODEL,
                "max_tokens": max_tokens,
                "temperature": 0.85,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=120,
        )
        if r.status_code == 529:
            return False, "anthropic_overloaded"
        if r.status_code != 200:
            return False, f"anthropic_{r.status_code}:{r.text[:200]}"
        data = r.json()
        content = data.get("content", [{}])[0].get("text", "").strip()
        if not content:
            return False, "anthropic_empty"
        return True, content
    except Exception as e:
        return False, f"anthropic_err:{e}"


def _try_model(model: str, system: str, user: str, max_tokens: int) -> tuple[bool, str]:
    """OpenRouter fallback model."""
    if not OR_KEY:
        return False, "OPENROUTER_API_KEY not set"
    headers = {
        "Authorization": f"Bearer {OR_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://influnexus.com",
        "X-Title": "LinkedIn Autopilot",
    }
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": 0.85,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "reasoning": {"exclude": True},
    }
    try:
        r = requests.post(OR_URL, headers=headers, json=payload, timeout=120)
        if r.status_code in (402, 429):
            return False, f"{r.status_code}:{r.text[:120]}"
        r.raise_for_status()
        data = r.json()
        if "choices" not in data or not data["choices"]:
            return False, f"empty:{str(data)[:120]}"
        content = data["choices"][0].get("message", {}).get("content")
        if not content or not content.strip():
            return False, f"null_content:{str(data)[:120]}"
        return True, content
    except requests.HTTPError as e:
        return False, f"http:{e}"
    except Exception as e:
        return False, f"err:{e}"


def _chat(system: str, user: str, max_tokens: int = 800, model: str = None) -> str:
    """Text generation = Gemini ONLY (user mandate). No fallback."""
    from gemini_client import chat as gemini_chat, is_available as gemini_ok
    if not gemini_ok():
        raise RuntimeError("GOOGLE_AI_API_KEY missing — text gen requires Gemini")
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": user})
    return gemini_chat(msgs, max_tokens=max_tokens)


_PREAMBLE_PATTERNS = [
    "we need", "we must", "we'll", "we should", "we can", "we have to",
    "must follow", "must output", "must not", "must be", "must ensure",
    "let's craft", "let's write", "let's draft", "let's count", "let's aim",
    "let's make", "let's verify", "let's ensure", "let's do", "let's think",
    "let me", "let me think", "now count", "now let's", "now craft", "now draft",
    "now ensure", "now write", "word count", "counting words", "words:",
    "length check", "verify length", "draft:", "draft :", "final draft",
    "final version", "revised:", "rewritten:", "version 1", "version 2",
    "attempt 1", "rewrite:", "here's the", "here is the", "here's my",
    "okay,", "okay.", "alright,", "alright.", "first,", "first draft",
    "i need to", "i must", "i'll craft", "i'll write", "i will",
    "output:", "post:", "response:", "observation:", "paragraph",
    "according to the", "per the instructions", "following the", "as instructed",
    "check for", "ensure ", "avoid ", "think about", "make sure",
]

def _strip_thinking(text) -> str:
    """Remove any leaked chain-of-thought or meta commentary before/after the post."""
    import re
    if text is None:
        return ""
    t = str(text).strip()

    # Strip code fences
    t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
    t = re.sub(r"\n?```$", "", t)

    # HARD ANCHOR: if "Draft:" appears, take only what's after it
    m = re.search(r"(?im)^\s*(?:final\s+)?draft\s*[:\-]\s*$", t)
    if m:
        t = t[m.end():].strip()
    else:
        m2 = re.search(r"(?im)^\s*(?:final\s+)?draft\s*[:\-]\s+", t)
        if m2:
            t = t[m2.end():].strip()

    # HARD ANCHOR: "Here's the post:" / "Post:" / "Final post:"
    for anchor in [r"(?im)^\s*(?:here'?s?\s+the\s+(?:final\s+)?post|final\s+post|the\s+post)\s*[:\-]\s*",
                   r"(?im)^\s*(?:output|response)\s*[:\-]\s*"]:
        m = re.search(anchor, t)
        if m:
            t = t[m.end():].strip()

    # Strip wrapping quotes (including smart quotes)
    while len(t) > 2 and t[0] in '"\u201c\u201d\u2018\u2019\'':
        t = t[1:].strip()
    while len(t) > 2 and t[-1] in '"\u201c\u201d\u2018\u2019\'':
        t = t[:-1].strip()

    # Drop any leading preamble paragraph that's clearly thinking
    paragraphs = re.split(r"\n\s*\n", t)
    filtered = []
    dropping_preamble = True
    for p in paragraphs:
        low = p.strip().lower()
        if dropping_preamble:
            if not low:
                continue
            # Drop paragraphs that look like preamble
            is_preamble = any(pat in low[:80] for pat in _PREAMBLE_PATTERNS)
            if is_preamble:
                continue
            # Drop paragraphs that are suspiciously meta (mention "post", "word count", "constraint", "rule")
            meta_keywords = ["constraint", "rules", "guideline", "instruction",
                             "150-220", "180-260", "hashtag line", "must avoid",
                             "must follow", "exactly 12", "blank line"]
            if sum(1 for k in meta_keywords if k in low) >= 2:
                continue
            dropping_preamble = False
        filtered.append(p)

    t = "\n\n".join(filtered).strip()

    # Strip wrapping quotes again (in case preamble removal exposed them)
    while len(t) > 2 and t[0] in '"\u201c\u201d\u2018\u2019\'':
        t = t[1:].strip()
    while len(t) > 2 and t[-1] in '"\u201c\u201d\u2018\u2019\'':
        t = t[:-1].strip()

    # Drop trailing meta sections
    lines = t.split("\n")
    out = []
    for ln in lines:
        low = ln.strip().lower()
        if any(m in low for m in ["now count", "let's count", "word count",
                                   "counting words", "let me count", "word check",
                                   "let's verify", "verify length", "three53",
                                   "let's count manually", "total words", "that's",
                                   "word tally"]):
            break
        if re.match(r"^[\w'\u2019]+\d+\s+[\w'\u2019]+\d+", ln.strip()):
            break
        out.append(ln)

    result = "\n".join(out).strip()

    # Remove em-dashes (AI tell)
    result = result.replace(" — ", ", ")
    result = result.replace("—", ", ")
    result = result.replace(" – ", ", ")
    result = result.replace("–", ", ")
    # Remove numbered emoji squares
    result = re.sub(r"[1-9]\ufe0f?\u20e3\s*", "", result)
    # Remove leading bullet markers
    result = re.sub(r"^\s*[•·]\s*", "", result, flags=re.MULTILINE)
    # Collapse 3+ newlines
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def generate_post(topic: str, hook_style: str = "direct") -> str:
    style_hint = {
        "direct":   "Open with a bold specific observation. First line is a concrete statement — no question.",
        "question": "Open with a sharp rhetorical question that reveals a surprising insight in one line.",
        "story":    "Open with a one-line micro-story or scene that drops the reader mid-action.",
    }.get(hook_style, "")

    # Inject live creator intel — what hook styles are winning right now
    creator_context = ""
    try:
        from creator_research import get_creator_intel, format_for_prompt
        intel = get_creator_intel()
        creator_context = format_for_prompt(intel)
    except Exception:
        pass

    # Inject today's top trending headline to ground post in real news
    trending_ctx = ""
    try:
        from topic_research import fetch_trending_headline
        hl = fetch_trending_headline()
        if hl:
            trending_ctx = f"\n\nToday's trending headline for context: \"{hl}\". Reference or contrast it if relevant — don't force it."
    except Exception:
        pass

    # Inject swipe file hooks (best past posts) if available
    swipe_ctx = ""
    try:
        import os as _os
        sf = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "swipe_file.txt")
        if _os.path.exists(sf):
            lines = open(sf).read().strip().splitlines()
            if lines:
                import random as _r
                sample = _r.sample(lines, min(2, len(lines)))
                swipe_ctx = "\n\nHigh-performing past hooks (study these for rhythm and style, don't copy):\n" + "\n".join(f"- {l}" for l in sample)
    except Exception:
        pass

    prompt = (
        f"Write the LinkedIn post about: {topic}\n\n"
        f"Opening style: {style_hint}"
        f"{creator_context}"
        f"{trending_ctx}"
        f"{swipe_ctx}\n\n"
        "Remember: output ONLY the post, no preamble, no word counting, no meta commentary."
    )
    raw = _chat(POST_SYSTEM, prompt, max_tokens=450)
    post = _strip_thinking(raw)
    # Append rotating CTA + rotating hashtags (never same combo twice in a row)
    post = post.rstrip()
    post += _rotating_cta(seed=topic)
    post += _rotating_hashtags(seed=topic)
    return post


_AB_STYLE_HINT = {
    "direct":   "Open with a bold specific observation. First line is a concrete statement — no question.",
    "question": "Open with a sharp rhetorical question that reveals a surprising insight in one line.",
    "story":    "Open with a one-line micro-story or scene that drops the reader mid-action.",
}


def generate_post_ab(topic: str) -> tuple[str, str, str, str]:
    """
    Generate two post variants with different opening styles — in ONE LLM call
    (was 2 separate calls; batching halves the cost since shared context —
    creator intel, trending headline, swipe file — is sent only once).
    Returns (post_a, post_b, style_a, style_b). Caller sends both to Telegram.
    """
    from database import get_hook_winner_style
    import random as _r

    winner_style = get_hook_winner_style()
    other_styles = [s for s in _AB_STYLE_HINT if s != winner_style]
    challenger = _r.choice(other_styles)

    creator_context = trending_ctx = swipe_ctx = ""
    try:
        from creator_research import get_creator_intel, format_for_prompt
        creator_context = format_for_prompt(get_creator_intel())
    except Exception:
        pass
    try:
        from topic_research import fetch_trending_headline
        hl = fetch_trending_headline()
        if hl:
            trending_ctx = f"\n\nToday's trending headline for context: \"{hl}\". Reference or contrast it if relevant — don't force it."
    except Exception:
        pass
    try:
        sf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "swipe_file.txt")
        if os.path.exists(sf):
            lines = open(sf).read().strip().splitlines()
            if lines:
                sample = _r.sample(lines, min(2, len(lines)))
                swipe_ctx = "\n\nHigh-performing past hooks (study these for rhythm and style, don't copy):\n" + "\n".join(f"- {l}" for l in sample)
    except Exception:
        pass

    prompt = (
        f"Write TWO different LinkedIn posts about: {topic}\n"
        f"{creator_context}{trending_ctx}{swipe_ctx}\n\n"
        f"POST A — opening style: {_AB_STYLE_HINT[winner_style]}\n"
        f"POST B — opening style: {_AB_STYLE_HINT[challenger]}\n\n"
        "Output EXACTLY in this format, nothing else:\n"
        "===POST A===\n<post a text>\n===POST B===\n<post b text>\n"
        "No preamble, no word counting, no meta commentary."
    )
    raw = _strip_thinking(_chat(POST_SYSTEM, prompt, max_tokens=820))

    try:
        a_part, b_part = raw.split("===POST B===", 1)
        post_a = a_part.split("===POST A===", 1)[1].strip()
        post_b = b_part.strip()
    except Exception:
        # Malformed split — fall back to two separate calls (safety net, never breaks the run)
        return (generate_post(topic, hook_style=winner_style),
                generate_post(topic, hook_style=challenger),
                winner_style, challenger)

    post_a = post_a.rstrip() + _rotating_cta(seed=topic + "a") + _rotating_hashtags(seed=topic + "a")
    post_b = post_b.rstrip() + _rotating_cta(seed=topic + "b") + _rotating_hashtags(seed=topic + "b")
    return post_a, post_b, winner_style, challenger


def generate_carousel_slides(topic: str, post_text: str = "") -> list[dict]:
    """Derive a 7-slide carousel from the actual post text so they always match."""
    if post_text:
        user_prompt = (
            f"TOPIC: {topic}\n\n"
            f"THE LINKEDIN POST (already written — extract slide content from THIS):\n"
            f"---\n{post_text}\n---\n\n"
            "Create a 7-slide carousel that mirrors the post exactly.\n"
            "Format EXACTLY as:\n"
            "SLIDE 1\nTitle: ...\nSubtitle: ...\n\n"
            "SLIDE 2\nTitle: ...\n- bullet\n- bullet\n- bullet\n\n"
            "...repeat for slides 3-6, each capturing one key point from the post...\n\n"
            "SLIDE 7\nTitle: Follow for more\n- action line"
        )
    else:
        user_prompt = (
            f"Create a 7-slide LinkedIn carousel about: {topic}\n\n"
            "Format EXACTLY as:\n"
            "SLIDE 1\nTitle: ...\nSubtitle: ...\n\n"
            "SLIDE 2\nTitle: ...\n- bullet\n- bullet\n- bullet\n\n"
            "...repeat for slides 3-6...\n\n"
            "SLIDE 7\nTitle: Follow for more\n- action line"
        )
    # Retry up to 3 times if slides come back empty/broken
    for attempt in range(3):
        raw = _chat(CAROUSEL_SYSTEM, user_prompt + "\n\nOUTPUT ONLY the SLIDE blocks. No preamble, no 'Here is', no notes, no word counting.", max_tokens=850)
        raw = _strip_thinking(raw)
        slides = _parse_slides(raw)
        # Validate: need ≥5 slides, ≥4 with real titles, ≥3 with bullets
        titled = sum(1 for s in slides if s.get("title") and s["title"] != "No content")
        bulleted = sum(1 for s in slides if s.get("bullets"))
        if len(slides) >= 5 and titled >= 4 and bulleted >= 3:
            return slides
        print(f"[carousel] Slide validation failed (attempt {attempt+1}/3): {len(slides)} slides, {titled} titled, {bulleted} bulleted")
    # If all retries fail, raise instead of posting blank carousel
    raise RuntimeError(f"Carousel slide generation failed after 3 attempts. Got {len(slides)} slides with {titled} titles and {bulleted} bulleted")


def generate_short_hook(post_text: str, topic: str) -> str:
    """Create a short 1-2 line hook caption for carousel posts."""
    system = (
        "You write short LinkedIn captions that sound like a human, not an AI. "
        "Given a post, distill it into a 1-2 sentence hook (max 220 characters). "
        "OUTPUT CONTRACT: return ONLY the hook. No 'Here is', no 'Draft:', no preamble, "
        "no word counting, no meta. "
        "STYLE: Confident, specific, casual. No em-dashes. No clichés. No emojis. "
        "No opener questions. No 'Bold truth:' or 'Hot take:'. "
        "End with 'Swipe →' on a new line."
    )
    user = f"TOPIC: {topic}\n\nORIGINAL POST:\n{post_text}\n\nReturn only the hook:"
    hook = _strip_thinking(_chat(system, user, max_tokens=120))
    return hook + _rotating_hashtags(seed=topic)


def generate_comment_reply(post_content: str, comment_text: str, author: str) -> str:
    return _chat(
        REPLY_SYSTEM,
        (
            f"Post context: {post_content[:200]}\n\n"
            f"Comment by {author}: {comment_text}\n\n"
            "Write a reply:"
        ),
        max_tokens=200,
    )


_CASE_STUDY_SCENARIOS = [
    {"type": "CGI ad film", "brand_cat": "D2C skincare brand", "result": "2.1M views, 3.2% CTR on Meta", "duration": "4 days"},
    {"type": "AI-generated product reel", "brand_cat": "premium F&B brand", "result": "sold out in 48h after posting", "duration": "2 days"},
    {"type": "3D brand identity video", "brand_cat": "luxury real estate developer", "result": "used at IPO presentation and 3 investor decks", "duration": "6 days"},
    {"type": "Higgsfield AI video campaign", "brand_cat": "edtech startup", "result": "12x cheaper than live-action, same conversion rate", "duration": "3 days"},
    {"type": "CGI product launch film", "brand_cat": "FMCG brand", "result": "3.8M impressions, featured in AdWeek India", "duration": "5 days"},
    {"type": "AI avatar spokesperson video", "brand_cat": "fintech app", "result": "40% lower CPA vs UGC ads", "duration": "1 day"},
    {"type": "360° CGI property walkthrough", "brand_cat": "Dubai real estate developer", "result": "saved $80K vs on-location shoot", "duration": "7 days"},
    {"type": "AI-generated social content pack", "brand_cat": "fashion brand", "result": "30 creatives in 48h, 4 languages", "duration": "2 days"},
    {"type": "Sora video + CGI compositing", "brand_cat": "automotive brand", "result": "concept film produced before physical car existed", "duration": "5 days"},
    {"type": "AI UGC ad series", "brand_cat": "health & wellness brand", "result": "7 variants tested, winner at 2.8% CTR", "duration": "3 days"},
]

_CASE_STUDY_SYSTEM = """You are Rohit Kumar, founder of Influnexus — a creative + AI production agency in India. You just delivered a project and you're writing a LinkedIn post about it from your phone.

Rules:
- Sound like a real founder sharing real work, not a case study template.
- Lead with a specific outcome number (views, cost saved, CTR, days).
- Explain HOW you did it in 2-3 short paragraphs. Be specific about tools/methods — name them (Higgsfield, Sora, Runway, CGI, etc).
- Include ONE thing that surprised you or went wrong and how you fixed it.
- End with what brands in this space should be thinking about.
- Length: 180-240 words.
- NO em-dashes. NO numbered emoji squares. NO generic agency speak.
- Mention Influnexus once naturally.
- Append exactly 10 hashtags on one line: #AI #CGI #AdFilm #ContentCreation #GenerativeAI #VideoProduction #Influnexus #BrandFilm #CreativeAI #RohitKumar
- Output ONLY the post."""

_POLL_SYSTEM = """You are Rohit Kumar, founder of Influnexus — AI production agency. Write a LinkedIn poll post.

Rules:
- Ask a sharp, opinionated question that people in marketing/AI/content WANT to answer.
- Question must have clear stakes — not "what do you think?" but something that reveals a real preference or debate.
- 2-4 short answer options (max 30 chars each).
- 40-60 word preamble before the question that gives context or a provocative take.
- Output as JSON: {"preamble": "...", "question": "...", "options": ["...", "...", "...", "..."]}
- Output ONLY the JSON."""

_FIRST_COMMENT_SYSTEM = """You are Rohit Kumar posting a follow-up comment on your own LinkedIn post 30 seconds after publishing.

Rules:
- 20-35 words MAX.
- Add ONE piece of context, stat, tool name, or personal note NOT in the post.
- Sounds like a quick thought you had right after hitting publish.
- No hashtags. No "PS:". No "Also:".
- Output ONLY the comment text."""


def generate_first_comment(post_text: str) -> str:
    """Generate an immediate self-comment to boost first-hour algorithm signal."""
    return _chat(
        _FIRST_COMMENT_SYSTEM,
        f"Your post:\n{post_text[:600]}\n\nWrite the follow-up comment:",
        max_tokens=80,
    )


def generate_case_study_post() -> tuple[str, str]:
    """Return (post_text, scenario_label). Rotates through 10 Influnexus scenarios."""
    import random as _r
    scenario = _r.choice(_CASE_STUDY_SCENARIOS)
    user = (
        f"Project type: {scenario['type']}\n"
        f"Client category: {scenario['brand_cat']}\n"
        f"Result: {scenario['result']}\n"
        f"Turnaround: {scenario['duration']}\n\n"
        "Write the LinkedIn post."
    )
    text = _chat(_CASE_STUDY_SYSTEM, user, max_tokens=500)
    label = f"{scenario['type']} — {scenario['brand_cat']}"
    return _strip_thinking(text), label


def generate_poll() -> dict:
    """Return {"preamble", "question", "options"} for a LinkedIn poll post."""
    import json as _j, random as _r
    topics = [
        "AI video vs live-action for brand ads",
        "best content format for B2B lead generation in 2026",
        "how brands actually choose their creative agency",
        "AI replacing creative directors — yes or no",
        "LinkedIn algorithm changes killing organic reach",
        "what makes someone follow a founder on LinkedIn",
    ]
    topic = _r.choice(topics)
    raw = _chat(_POLL_SYSTEM, f"Poll topic: {topic}", max_tokens=200)
    # Strip markdown fences
    if "```" in raw:
        raw = raw.split("```")[1].lstrip("json").strip()
    try:
        return _j.loads(raw)
    except Exception:
        # Fallback hardcoded poll
        return {
            "preamble": "Honest question for anyone running paid social in 2026:",
            "question": "What's actually driving your best creative performance?",
            "options": ["AI-generated content", "UGC from real people", "High-production films", "Same for all formats"],
        }


def generate_dm_followup(original_dm: str, author: str, days_elapsed: int, followup_num: int) -> str:
    """Generate Day-4 or Day-7 DM followup in Rohit's voice."""
    system = (
        "You are Rohit Kumar. You sent someone a LinkedIn DM "
        f"{days_elapsed} days ago and haven't heard back. "
        "Write a short follow-up message. Rules: "
        "Max 40 words. Not needy. Not salesy. Just a gentle nudge with one new hook — "
        "a recent result, a relevant observation, or a direct question. "
        "Output ONLY the message."
    )
    user = f"Original DM: {original_dm[:200]}\nRecipient: {author}\nFollow-up #{followup_num}:\n"
    return _chat(system, user, max_tokens=100)


_GLYPH_MAP = {
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2015": "-", "\u2212": "-", "\u00ad": "",
    "\u2192": "->", "\u2190": "<-", "\u21d2": "=>", "\u21d0": "<=",
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2026": "...", "\u00a0": " ", "\u202f": " ", "\u2009": " ",
    "\u00d7": "x", "\u2022": "-", "\u00b7": "-",
}

def _normalize_glyphs(t: str) -> str:
    if not t:
        return t
    for bad, good in _GLYPH_MAP.items():
        t = t.replace(bad, good)
    return t


def _parse_slides(raw: str) -> list[dict]:
    slides = []
    current = None
    for line in raw.strip().splitlines():
        s = line.strip()
        if not s:
            continue
        if s.upper().startswith("SLIDE"):
            if current:
                slides.append(current)
            current = {"title": "", "subtitle": "", "bullets": []}
            continue
        if current is None:
            current = {"title": "", "subtitle": "", "bullets": []}
        low = s.lower()
        if low.startswith("title:"):
            current["title"] = _normalize_glyphs(s.split(":", 1)[1].strip())
        elif low.startswith("subtitle:"):
            current["subtitle"] = _normalize_glyphs(s.split(":", 1)[1].strip())
        elif s.startswith("-") or s.startswith("•") or s.startswith("*"):
            b = s.lstrip("-•* ").strip()
            b = re.sub(r"^(?:bullet|point|item)\s*\d*\s*[:\-\.]\s*", "", b, flags=re.IGNORECASE)
            current["bullets"].append(_normalize_glyphs(b))
    if current:
        slides.append(current)
    return slides or [{"title": "No content", "subtitle": "", "bullets": []}]


# ─────────────────────────────────────────────────────────────────────────────
# MONTHLY LONG-FORM POST (#6 newsletter / #11 document post)
# 400-word educational post — different voice than daily posts.
# LinkedIn algorithm treats 400+ word posts as "articles" in the feed.
# ─────────────────────────────────────────────────────────────────────────────
_LONG_FORM_ANGLES = [
    "The complete AI production workflow we use at Influnexus — step by step",
    "What no one tells you about pricing creative work as an AI agency in India",
    "How we cut video production costs by 70% using AI tools — honest breakdown",
    "The 5 AI video models we tested in 2026 and which ones actually ship",
    "Why D2C brands in India are still losing on content despite big budgets",
    "Building a personal brand as a founder when you run a B2B agency — what works",
    "The real difference between AI video that converts and AI video that embarrasses",
    "What 12 months of posting on LinkedIn every day actually did to our pipeline",
]

_LONG_FORM_SYSTEM = """You are Rohit Kumar, founder of Influnexus. Write a long-form LinkedIn post — educational, specific, honest. This is your monthly deep-dive: more detail, more nuance, more concrete examples than your daily posts.

RULES:
- 380–450 words. Tight paragraphs, 2-4 lines each.
- Open with a single sharp observation (no questions, no "Here's what nobody tells you").
- Include at least ONE specific number, cost, timeline, or metric.
- Structure: observation → context → concrete breakdown → honest takeaway.
- Mention Influnexus naturally once or twice where it fits.
- NO em-dashes. NO bullet-point-heavy format (max 3 bullets total). NO clichés.
- End with a call to comment — a genuine question or provocation.
- Output ONLY the post text. No preamble."""


def generate_long_form_post() -> str:
    """Monthly long-form educational post. Rotates through 8 angles, one per month."""
    import datetime as _dt
    idx = _dt.date.today().month % len(_LONG_FORM_ANGLES)
    angle = _LONG_FORM_ANGLES[idx]
    raw = _chat(_LONG_FORM_SYSTEM, f"Write the long-form post about: {angle}", max_tokens=650)
    post = _strip_thinking(raw)
    post = post.rstrip()
    post += _rotating_cta(seed=angle)
    post += _rotating_hashtags(seed=angle, n_reach=3, n_niche=3, n_india=2, n_branded=2)
    return post
