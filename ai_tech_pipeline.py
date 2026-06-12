"""
ai_tech_pipeline.py — AI/Tech insight carousel pipeline (Higgsfield nano_banana, $0-low cost)

Mirrors marketing_pipeline.py but copy is AI/tech news-insight framing
(not product marketing). Reuses backgrounds/compositor/caption helpers —
forces palette="tech" (midnight navy + electric blue, matches AI/tech vibe).

Flow:
  1. generate_ai_tech_slides_json(topic, post_text) → 7-slide insight copy (free LLM, $0)
  2. generate_backgrounds(slides)                   → Higgsfield nano_banana cascade (0cr best case)
  3. run_compositor(slides, run_id)                 → marketing_compositor.py renders JPGs
  4. generate_caption(slides, brief)                → LinkedIn caption ($0 free LLM)

Called from main.py ai_tech_carousel_job (paired w/ text_job topic, or standalone evening run).
"""
import json
from pathlib import Path

from marketing_pipeline import (
    _llm, _zero_cost, _PALETTE_MOODS,
    generate_backgrounds, run_compositor, generate_caption, _validate_stats,
)

PALETTE = "tech"
BG_MOOD = _PALETTE_MOODS[PALETTE]

COPY_PROMPT = """You are writing a 7-slide LinkedIn carousel that breaks down ONE AI/tech story for a founder audience (Influnexus — AI production agency).

TOPIC: {topic}
SOURCE POST (already written, reuse facts/angle, do NOT contradict): {post_text}

Output STRICT JSON — array "slides", each with index, role, badge_top/brand_a/brand_b/label (role-appropriate), headline (use \\n for line breaks, punchy, max 4 words/line), body (1-2 short lines), highlight (short stat or quote), badge, and "extra" with role-specific lists where needed:
  S1 hook       — badge_top, headline, body, highlight, badge
  S2 brand      — brand_a, brand_b, headline, body, highlight, badge   (brand_a="INFLUNEXUS", brand_b=topic-org/lab name)
  S3 context    — label, headline, body, highlight, extra.pills (4 short facts)
  S4 lifestyle  — label, headline, body, highlight, extra.tags (3 short)
  S5 features   — headline, body, extra.amenities (6 short capability/insight bullets)
  S6 proof      — headline, badge, extra.stats (4 objects: value+label — REAL numbers from the source only, never invent)
  S7 cta        — headline, body, highlight, badge, extra.contact ("influnexus.com . @influnexus")

Tone: confident, insider, zero fluff. ONLY use numbers/facts present in the source post — never fabricate stats.
Return ONLY the JSON array, no markdown fences."""


def generate_ai_tech_slides_json(topic: str, post_text: str = "") -> tuple[dict, dict]:
    prompt = COPY_PROMPT.format(topic=topic, post_text=(post_text or "")[:1500])
    last_err = None
    parsed = None
    for attempt in range(3):
        raw = _llm([{"role": "user", "content": prompt}], max_tokens=2048)
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            parsed = json.loads(raw.strip())
            break
        except json.JSONDecodeError as e:
            last_err = e
            print(f"[ai_tech] JSON parse attempt {attempt+1} failed: {e} — retrying")
    if parsed is None:
        raise RuntimeError(f"LLM returned invalid JSON after 3 attempts: {last_err}")
    if isinstance(parsed, dict) and "slides" in parsed:
        slides = parsed["slides"]
    elif isinstance(parsed, list):
        slides = parsed
    else:
        raise RuntimeError(f"Unexpected LLM JSON shape: {type(parsed).__name__}")
    if not isinstance(slides, list) or not all(isinstance(s, dict) for s in slides):
        raise RuntimeError("slides must be list[dict]")
    data = {"palette": PALETTE, "bg_mood": BG_MOOD, "slides": slides}
    print(f"  🎨 AI/Tech carousel — palette={PALETTE}  topic={topic[:50]}")
    return data, _zero_cost()


# ── UTM tagging — attribute LinkedIn vs Twitter carousel clicks ───────────────
def with_utm(url: str, source: str, campaign: str) -> str:
    """Append UTM params so influnexus.com analytics can attribute clicks back
    to a specific platform + carousel run. campaign should be slug-safe."""
    import re as _re
    sep = "&" if "?" in url else "?"
    slug = _re.sub(r"[^a-z0-9]+", "-", campaign.lower()).strip("-")[:60]
    return f"{url}{sep}utm_source={source}&utm_medium=carousel&utm_campaign={slug}"


# ── Caption hook A/B — text-only variants over the SAME rendered images ───────
HOOK_STYLES = {
    "bold_stat":     "Open with the single sharpest number/fact from the source — make it punch in 6 words or less.",
    "question":      "Open with a provocative question the reader can't scroll past without answering in their head.",
    "controversial": "Open with a contrarian or surprising claim that challenges the obvious take on this story.",
}


def generate_caption_variant(slides_data: dict, topic: str, post_text: str, style: str) -> str:
    style_instruction = HOOK_STYLES.get(style, HOOK_STYLES["bold_stat"])
    hook = next((s for s in slides_data["slides"] if s["role"] == "hook"), {})
    prompt = f"""Write a LONG-FORM LinkedIn post for Influnexus (AI production agency) about: {topic}

This post is the SOLE commentary on a 7-slide carousel — it must stand alone as a full text post AND tease the carousel below it.

Hook slide headline: {hook.get('headline','').replace(chr(10), ' ')}
Source intel (facts to ground the post — never contradict, never fabricate): {post_text[:1500]}

OPENING LINE RULE: {style_instruction}

Voice: confident insider, senior copywriter, zero corporate fluff. Write like Wired/MIT Tech Review meets a founder's personal POV. Specifics over generalities — name real models, papers, companies, numbers from the source.

Banned words: delve, leverage, unlock, navigate, dive into, in today's world, game-changer, revolutionize, paradigm, synergy, ecosystem (unless literal), at scale, robust, seamless.

Structure (300–450 words total, NOT 150):
1. Hook line (per opening rule above) — 1 sentence, max 12 words
2. 1-line gap. Context paragraph — 2–3 sentences setting up the stakes
3. 1-line gap. The insight — 3–5 short punchy paragraphs (2 sentences each max) breaking down what's actually happening, why it matters for founders/operators, and what changes for them
4. 1-line gap. Bridge to carousel: "Full breakdown in the carousel ↓" (or similar, swipe CTA)
5. 1-line gap. Soft CTA pointing to influnexus.com
6. 1-line gap. 6–10 relevant hashtags (mix #AI #TechNews #Founders + topic-specific)

Use line breaks generously — LinkedIn rewards whitespace. Each paragraph 1–2 lines max.

Return ONLY the post text. No markdown, no quotes, no preamble."""
    return _llm([{"role": "user", "content": prompt}], max_tokens=1400)


def generate_caption_ab(slides_data: dict, topic: str, post_text: str) -> tuple[str, str, str, str]:
    """Returns (caption_a, caption_b, style_a, style_b). Winner style (from DB) shown as A."""
    from database import get_carousel_hook_winner_style
    import random as _r
    winner = get_carousel_hook_winner_style()
    other = _r.choice([s for s in HOOK_STYLES if s != winner])
    caption_a = generate_caption_variant(slides_data, topic, post_text, winner)
    caption_b = generate_caption_variant(slides_data, topic, post_text, other)
    return caption_a, caption_b, winner, other


def run_ai_tech_pipeline(topic: str, post_text: str, run_id: str, progress_cb=None) -> tuple[list[Path], dict, str, dict]:
    """Full run: copy -> backgrounds (Higgsfield nano_banana) -> compositor -> caption."""
    def _p(msg):
        if progress_cb:
            progress_cb(msg)
        print(f"[ai_tech_pipeline] {msg}")

    _p("✍️  Writing AI/Tech carousel copy...")
    slides_data, llm_cost = generate_ai_tech_slides_json(topic, post_text)

    warn = _validate_stats(slides_data["slides"], {"usps": post_text, "product": topic})
    if warn:
        _p(f"⚠️  {warn}")

    _p("🤖 Generating backgrounds (nano_banana FREE first)...")
    slides_data["slides"] = generate_backgrounds(slides_data["slides"], bg_mood=BG_MOOD, progress_cb=progress_cb)

    _p("🎨 Compositing slides...")
    jpgs = run_compositor(slides_data, run_id, progress_cb=progress_cb)

    _p("✍️  Writing caption...")
    brief = {"brand": "Influnexus", "product": topic, "usps": post_text[:400], "price": "", "archetype": "E"}
    caption, cap_cost = generate_caption(slides_data, brief)

    total_cost = {"cost_usd": llm_cost["cost_usd"] + cap_cost["cost_usd"]}
    return jpgs, slides_data, caption, total_cost
