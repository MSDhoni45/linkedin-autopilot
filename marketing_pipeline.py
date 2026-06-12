"""
marketing_pipeline.py — Full product marketing carousel pipeline

Flow:
  1. generate_slides_json(brief)     → slides dict (7 slides, Claude)
  2. generate_backgrounds(slides)    → slides with background_url filled (Pollinations)
  3. run_compositor(slides, out_dir) → list of JPG paths (marketing_compositor.py)
  4. generate_caption(slides)        → LinkedIn post caption (Claude)

Called from telegram_bot.py via /mkcarousel command.
"""

import json
import os
import random
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env", override=True)

BASE_DIR    = Path(__file__).parent
OUTPUT_BASE = BASE_DIR / "carousel_output"
OUTPUT_BASE.mkdir(parents=True, exist_ok=True)

# Marketing carousel skill — hard rules injected into LLM prompt for consistency.
SKILL_PATH = Path.home() / ".claude" / "skills" / "marketing-carousel-generator-skill" / "SKILL.md"

def _load_skill_rules() -> str:
    """Extract HARD RULES section from skill.md. Empty if not found."""
    try:
        if not SKILL_PATH.exists():
            return ""
        txt = SKILL_PATH.read_text()
        start = txt.find("## THE 3 UNBREAKABLE HARD RULES")
        if start < 0:
            return ""
        end = txt.find("\n## ", start + 5)
        section = txt[start:end] if end > 0 else txt[start:start + 3000]
        return section.strip()
    except Exception as e:
        print(f"[mk-skill] skill load failed (non-fatal): {e}")
        return ""

_SKILL_RULES = _load_skill_rules()

# ── Free LLM via OpenRouter (free-tier models, $0 cost) ───────────────────────
OPENROUTER_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MK_LLM_MODEL   = os.getenv("MK_LLM_MODEL", "z-ai/glm-4.5-air:free")

# Proven-live free model IDs (broad cascade — one always works, $0 cost).
# Dead IDs removed (deepseek-v4-flash, qwen3-next, gemma-4-31b all 404/failed).
# glm-4.5-air verified live → leads. Rest are fallbacks.
_FREE_MODELS = [
    # Strongest verified-live free models on OpenRouter (checked 2026-06-11)
    # Note: Gemini free tier killed by OpenRouter — use Google AI Studio direct for Gemini
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "qwen/qwen3-coder:free",
    "z-ai/glm-4.5-air:free",
    "openai/gpt-oss-120b:free",
    "google/gemma-3-27b-it:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
]


def _llm(messages: list, max_tokens: int = 2048) -> str:
    """Cascade: Gemini direct (free) -> OpenRouter free -> OpenRouter Haiku (paid) -> Anthropic direct (last)."""
    import time

    # 1. Gemini direct (Google AI Studio, free 1500/day)
    try:
        from gemini_client import chat as gemini_chat, is_available as gemini_ok
        if gemini_ok():
            return gemini_chat(messages, max_tokens=max_tokens)
    except Exception as e:
        print(f"[LLM] Gemini direct failed, trying OpenRouter free: {e}")

    headers = {
        "Authorization": f"Bearer {OPENROUTER_KEY}",
        "HTTP-Referer":  "https://influnexus.com",
        "X-Title":       "linkedin-autopilot",
    }

    # 2. OpenRouter free cascade
    seen, ordered = set(), []
    for m in ([MK_LLM_MODEL] + _FREE_MODELS):
        if m not in seen:
            seen.add(m)
            ordered.append(m)

    last_err = None
    for model in ordered:
        payload = {"model": model, "messages": messages, "max_tokens": max_tokens}
        for attempt in range(2):
            try:
                r = requests.post(OPENROUTER_URL, json=payload, headers=headers, timeout=120)
                if r.status_code == 429:
                    time.sleep(15 * (attempt + 1))
                    continue
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"].strip()
            except Exception as e:
                last_err = e
                time.sleep(3)
        print(f"[LLM] {model} failed, trying next...")

    # 3. OpenRouter PAID Haiku — cheap (~$0.012/carousel, ~$17/year)
    paid_models = [
        "anthropic/claude-haiku-4-5",
        "anthropic/claude-3-5-haiku",
    ]
    if OPENROUTER_KEY:
        for model in paid_models:
            try:
                r = requests.post(
                    OPENROUTER_URL,
                    json={"model": model, "messages": messages, "max_tokens": max_tokens},
                    headers=headers, timeout=120,
                )
                r.raise_for_status()
                print(f"[LLM] OpenRouter PAID {model} OK")
                return r.json()["choices"][0]["message"]["content"].strip()
            except Exception as e:
                last_err = e
                print(f"[LLM] OpenRouter paid {model} failed: {e}")

    # 4. Anthropic direct (last resort)
    ant_key = os.getenv("ANTHROPIC_API_KEY", "")
    if ant_key and not ant_key.startswith("YOUR_"):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=ant_key)
            ant_model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5")
            sys_msg = None
            user_msgs = []
            for m in messages:
                if m.get("role") == "system":
                    sys_msg = m.get("content", "")
                else:
                    user_msgs.append({"role": "user" if m.get("role") != "assistant" else "assistant",
                                       "content": m.get("content", "")})
            kwargs = {"model": ant_model, "max_tokens": max_tokens, "messages": user_msgs}
            if sys_msg:
                kwargs["system"] = sys_msg
            resp = client.messages.create(**kwargs)
            print(f"[LLM] Anthropic {ant_model} OK")
            return resp.content[0].text.strip()
        except Exception as e:
            last_err = e
            print(f"[LLM] Anthropic direct failed: {e}")

    raise RuntimeError(f"ALL LLM providers exhausted. Last err: {last_err}")


def _zero_cost() -> dict:
    return {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


# ── Design variation system ───────────────────────────────────────────────────
# Every carousel gets a RANDOMLY selected palette + background mood.
# Palettes map directly to marketing_compositor.py PALETTES dict keys.

# All palettes — dark + light. Higgsfield backgrounds now used (quality sufficient for both).
# Light palettes (skin_warm, light) unlocked — Higgsfield produces editorial-grade photos.
_ALL_PALETTES = ["dark_gold", "nykaa", "tech", "beauty", "food", "fitness",
                 "organic", "rose", "gold", "amber", "skin_warm", "light"]

# Per-palette photo mood injected into background prompts
_PALETTE_MOODS = {
    "dark_gold":   "deep charcoal background, gold accent light, cinematic shadows, film grain",
    "nykaa":       "dark black background, neon hot-pink backlight, editorial beauty campaign",
    "tech":        "midnight navy background, electric blue glow, minimal tech aesthetic",
    "beauty":      "deep burgundy background, soft rose light, luxury beauty editorial",
    "food":        "dark walnut surface, warm amber spotlight, restaurant editorial",
    "fitness":     "near-black gym background, neon green rim light, athletic energy",
    "organic":     "deep forest green background, dappled natural light, botanical editorial",
    "rose":        "deep mauve background, dusty rose light halo, soft romantic editorial",
    "gold":        "obsidian black background, gold spotlight, luxury product editorial",
    "amber":       "deep espresso background, warm amber glow, artisan editorial",
    "skin_warm":   "warm cream background, soft terracotta light, editorial beauty, film grain",
    "light":       "bright airy studio, soft natural light, clean white background, editorial",
}


def pick_random_design(archetype: str = None, category: str = "") -> dict:
    """
    Pick palette + background mood variant. All palettes active (dark + light).
    Category-aware: match palette tone to product type.
    """
    cat = (category or archetype or "").lower()

    # Category → best-fit palettes
    if any(k in cat for k in ["skin", "beauty", "serum", "moistur", "face", "cream"]):
        allowed = ["beauty", "rose", "skin_warm", "dark_gold", "gold"]
    elif any(k in cat for k in ["food", "drink", "coffee", "restaurant", "bever"]):
        allowed = ["food", "amber", "dark_gold", "light"]
    elif any(k in cat for k in ["tech", "saas", "app", "software", "ai", "digital"]):
        allowed = ["tech", "dark_gold", "gold"]
    elif any(k in cat for k in ["fit", "sport", "gym", "health", "athlet"]):
        allowed = ["fitness", "dark_gold", "tech"]
    elif any(k in cat for k in ["fashion", "luxury", "jewel", "watch"]):
        allowed = ["gold", "dark_gold", "rose", "light"]
    elif any(k in cat for k in ["organic", "natural", "botanical", "green"]):
        allowed = ["organic", "dark_gold", "amber", "skin_warm"]
    else:
        allowed = _ALL_PALETTES   # general: all palettes

    palette = random.choice(allowed)
    return {"palette": palette, "bg_mood": _PALETTE_MOODS[palette]}


# ── 1. Slide copy generation ───────────────────────────────────────────────────

COPY_PROMPT = """
You are a world-class D2C beauty brand content strategist. Generate a 7-slide Instagram/LinkedIn
carousel for the product below. Return ONLY valid JSON — a "slides" array of 7 objects matching
the schema exactly. No markdown, no explanation.

Product brief:
  Brand:    {brand}
  Product:  {product}
  Category: {category}
  USPs:     {usps}
  Price:    {price}
  Archetype: {archetype} — {archetype_desc}
  Palette:  {palette}

Schema (return exactly this structure):
{{
  "palette": "{palette}",
  "slides": [
    {{
      "index": 1, "role": "hook",
      "badge_top": "BRAND  +  PRODUCT LINE",
      "headline": "Short\\nPunchy\\nHeadline.",
      "body": "Key stat. One USP.\\nCategory, Market.",
      "highlight": "Now at {price}",
      "badge": "CATEGORY  .  BRAND  .  {year}"
    }},
    {{
      "index": 2, "role": "brand",
      "brand_a": "BRAND NAME",
      "brand_b": "PRODUCT LINE",
      "headline": "3-5 word\\nmanifesto.",
      "body": "Brand philosophy line 1.\\nLine 2.",
      "highlight": "Attribute  .  Attribute",
      "badge": "CERTIFIED  .  CATEGORY  .  INDIA"
    }},
    {{
      "index": 3, "role": "context",
      "label": "YOUR [RITUAL/STORY/REASON]",
      "headline": "Category\\nShift.",
      "body": "Problem named.\\nSolution delivered.",
      "highlight": "Tagline.",
      "extra": {{"pills": ["Proof 1", "Proof 2", "Proof 3", "Proof 4"]}}
    }},
    {{
      "index": 4, "role": "lifestyle",
      "label": "THE EXPERIENCE",
      "headline": "Emotional\\nBenefit\\nHere.",
      "body": "Aspiration line 1.\\nLine 2.\\nLine 3.",
      "highlight": "Feel It\\nWork",
      "extra": {{"tags": ["Benefit 1", "Benefit 2", "Benefit 3"]}}
    }},
    {{
      "index": 5, "role": "features",
      "headline": "What's\\nInside.",
      "body": "Six reasons your skin will thank you.",
      "extra": {{"amenities": ["Feature 1", "Feature 2", "Feature 3", "Feature 4", "Feature 5", "Feature 6"]}}
    }},
    {{
      "index": 6, "role": "proof",
      "headline": "Numbers\\nDon't Lie.",
      "badge": "VERIFIED  .  BRAND  .  {year}",
      "extra": {{"stats": [
        {{"value": "XX%",   "label": "Key stat 1"}},
        {{"value": "X.X★",  "label": "Average Rating"}},
        {{"value": "XX K+", "label": "Happy Customers"}},
        {{"value": "0",     "label": "Harmful Chemicals"}}
      ]}}
    }},
    {{
      "index": 7, "role": "cta",
      "headline": "Your Look.\\nYour Rules.",
      "body": "Shop {brand} {product}.\\nBold results in seconds. Guaranteed.",
      "highlight": "SHOP NOW",
      "badge": "BRAND  .  PRODUCT  .  {year}",
      "extra": {{"contact": "brand.com  .  @brandhandle"}}
    }}
  ]
}}

Rules:
- Every headline max 3 lines, max 5 words per line. Use \\n between lines.
- Body max 2 lines. Use \\n between lines.
- All stats/numbers must be realistic for the product category.
- Pills: max 3 words each.
- Features: max 20 chars each, specific (not generic adjectives).
- Archetype F (Cheerful): copy is conversational, fun, relatable.
- Return ONLY the JSON object. No prose before or after.
"""

ARCHETYPE_DESCS = {
    "A": "Cherry Luxury — dangerous desire, editorial, high fashion",
    "B": "Warm Esthetician — trusted clinical, skin science, warm expert",
    "C": "Mocha Aspirational — confidence, lifestyle, aspirational",
    "D": "Dusty Blue Feminine — soft luxury, feminine, calm elevated",
    "E": "Clinical Minimal — science-led, transparent, dermatologist",
    "F": "Cheerful Commercial — friendly, accessible, smiling energy",
}

ARCHETYPE_PALETTES = {
    "A": "beauty",
    "B": "skin_warm",
    "C": "amber",
    "D": "tech",
    "E": "light",
    "F": "nykaa_light",
}


def generate_slides_json(brief: dict) -> tuple[dict, dict]:
    """
    Generate 7-slide carousel copy via free LLM.
    Randomly picks palette + design variant on every run.
    Returns (slides_data, cost_info).  slides_data includes 'palette' + 'bg_mood'.
    """
    archetype = brief.get("archetype", "F").upper()

    # Random design — category-aware palette selection
    design = pick_random_design(archetype, category=brief.get("category", ""))
    palette  = brief.get("palette") or design["palette"]
    bg_mood  = design["bg_mood"]

    prompt = COPY_PROMPT.format(
        brand          = brief.get("brand", "Brand"),
        product        = brief.get("product", "Product"),
        category       = brief.get("category", "Beauty"),
        usps           = brief.get("usps", "Long-lasting, Cruelty-free, India-made"),
        price          = brief.get("price", "Rs.XXX"),
        archetype      = archetype,
        archetype_desc = ARCHETYPE_DESCS.get(archetype, ""),
        palette        = palette,
        year           = "2026",
    )
    if _SKILL_RULES:
        prompt = f"{_SKILL_RULES}\n\n---\n\n{prompt}"

    last_err = None
    for attempt in range(3):
        raw = _llm([{"role": "user", "content": prompt}], max_tokens=4096)
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            data = json.loads(raw.strip())
            break
        except json.JSONDecodeError as e:
            last_err = e
            print(f"[marketing] JSON parse attempt {attempt+1} failed: {e}")
    else:
        raise RuntimeError(f"LLM returned invalid JSON after 3 attempts: {last_err}")
    # Inject random palette + mood so downstream steps use same design
    data["palette"] = palette
    data["bg_mood"]  = bg_mood
    print(f"  🎨 Design: palette={palette}  mood={bg_mood[:40]}...")
    return data, _zero_cost()


# ── 2. Background generation (Higgsfield primary — per skill.md) ──────────────

# Universal per-role background prompts — category-agnostic, editorial premium
# Follows marketing-carousel-generator.skill.md Phase 1 prompt system.
# All prompts: NO TEXT, NO LABELS, NO OVERLAYS — compositor adds all typography.
ROLE_BG_PROMPTS = {
    "hook": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. NO OVERLAYS. "
        "SCENE: Hero product dramatically lit against deep dark background, single focal point, "
        "cinematic depth of field, magazine-quality composition. "
        "LIGHTING: Studio dramatic — deep background, warm accent light on subject edge, strong contrast. "
        "CAMERA: Close-wide, slight tilt, subject as sole focal point. "
        "AVOID: text, labels, UI, price tags, white background, flat lighting, cartoon, stock photo. "
        "STYLE: editorial premium brand photography, 4K photorealistic, film grain, deep shadows, cinematic."
    ),
    "brand": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. "
        "SCENE: Brand material or texture at close range — fabric detail, metal surface, liquid, smoke, "
        "or botanical at warm studio light. Mood-aligned with dark editorial palette. "
        "LIGHTING: Single source warm — subtle depth, rich detail. "
        "CAMERA: Tight macro or abstract detail, shallow depth of field. "
        "AVOID: text, labels, UI, white background, flat lighting, cartoon. "
        "STYLE: editorial premium brand photography, 4K photorealistic, film grain, deep shadows."
    ),
    "context": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. NO UI. "
        "SCENE: Aspirational lifestyle setting at golden hour or dusk — cinematic environment, "
        "atmosphere over clarity, emotionally resonant wide shot. "
        "LIGHTING: Golden hour or dusk — warm amber, long shadows, film feel. "
        "CAMERA: Wide angle lifestyle, subject in natural environment. "
        "AVOID: text, labels, UI, arrows, white background, cartoon, stock photo look. "
        "STYLE: cinematic lifestyle photography, 4K photorealistic, film grain, editorial."
    ),
    "lifestyle": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. "
        "SCENE: Aspirational use moment — person or product in natural environment, "
        "product implied not forced, emotionally resonant. Blue hour or warm ambient light. "
        "LIGHTING: Blue hour or warm ambient — describe light quality and color. "
        "CAMERA: Wide angle, scene breathes naturally. "
        "AVOID: text, labels, UI, white backgrounds, harsh lighting, forced product placement, cartoon. "
        "STYLE: editorial lifestyle photography, cinematic, magazine-quality, film grain."
    ),
    "features": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. "
        "SCENE: Near-black deep background with ultra-subtle brand texture — "
        "barely visible material or abstract pattern at 8% opacity, "
        "very faint accent light on one edge, pure darkness elsewhere. "
        "LIGHTING: Near-black, single subtle accent, deep shadow. "
        "CAMERA: Flat overhead or abstract, heavily underexposed. "
        "AVOID: text, labels, UI, white backgrounds, bright colors, cartoon. "
        "STYLE: dark premium editorial, near-black atmospheric, subtle texture, 4K."
    ),
    "proof": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. "
        "SCENE: Product or brand icon barely visible as dark silhouette at 15% opacity "
        "against deep carbon-black background, subtle accent glow at edges, "
        "low atmospheric mist at base, near-total darkness. "
        "LIGHTING: Near-black, ghost silhouettes only. "
        "CAMERA: Medium wide, centered, heavy vignette. "
        "AVOID: text, labels, UI, white backgrounds, bright exposures, cartoon. "
        "STYLE: dark premium editorial, ghost product, near-black, cinematic, 4K."
    ),
    "cta": (
        "Premium brand campaign background — BACKGROUND ONLY. NO TEXT. NO LABELS. NO OVERLAYS. "
        "SCENE: Hero product or campaign visual at dramatic lighting — "
        "glowing against deep background, shot for maximum impact, dramatic upward or hero perspective. "
        "LIGHTING: Dramatic — deep background, strong accent glow, high contrast. "
        "CAMERA: Hero angle or dramatic perspective — product or subject commanding the frame. "
        "AVOID: text, labels, UI, overlays, white backgrounds, flat lighting, cartoon. "
        "STYLE: editorial premium brand photography, cinematic, 4K, dramatic exposure."
    ),
}


def generate_backgrounds(slides: list, bg_mood: str = "", progress_cb=None) -> list:
    """
    Generate backgrounds via Higgsfield (primary).
    Uses ROLE_BG_PROMPTS per skill.md — NO TEXT, editorial premium.
    Model chain: nano-banana (0cr FREE) → nano-banana-pro-2 (2cr) max.
    bg_mood: palette mood appended to each prompt.
    Returns updated slides list.
    """
    from higgsfield_bg import generate_backgrounds_higgsfield

    # Inject bg_mood into each prompt
    prompts = {}
    for role, base in ROLE_BG_PROMPTS.items():
        prompts[role] = f"{base} MOOD: {bg_mood}" if bg_mood else base

    if progress_cb:
        progress_cb("🤖 Higgsfield backgrounds — nano-banana FREE first, max 2cr fallback...")

    updated, cost = generate_backgrounds_higgsfield(slides, prompts, progress_cb=progress_cb)
    credits_used = cost.get("hf_credits_used", cost.get("bg_credits_used", 0))
    if progress_cb:
        progress_cb(f"✅ Backgrounds done — {credits_used} credits used")
    return updated


# ── 3. Compositor ─────────────────────────────────────────────────────────────

def run_compositor(slides_data: dict, run_id: str, progress_cb=None) -> list[Path]:
    """
    Write slides.json, run marketing_compositor.py, return sorted JPG paths.
    """
    import time
    out_dir = OUTPUT_BASE / f"mk_{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Write slides.json
    json_path = out_dir / "slides.json"
    json_path.write_text(json.dumps(slides_data, indent=2, ensure_ascii=False))

    compositor = BASE_DIR / "marketing_compositor.py"
    python     = "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11"

    if progress_cb:
        progress_cb("🎨 Compositing slides...")

    result = subprocess.run(
        [python, str(compositor), str(json_path), str(out_dir)],
        capture_output=True, text=True, timeout=300
    )

    if result.returncode != 0:
        raise RuntimeError(f"Compositor failed:\n{result.stderr[-500:]}")

    jpgs = sorted(out_dir.glob("slide_*.jpg"))
    return jpgs


# ── 4. LinkedIn caption ───────────────────────────────────────────────────────

def generate_caption(slides_data: dict, brief: dict) -> tuple[str, dict]:
    """Generate LinkedIn post caption via Pollinations free text API."""
    hook  = next((s for s in slides_data["slides"] if s["role"] == "hook"), {})
    brand = brief.get("brand", "Brand")
    prod  = brief.get("product", "Product")

    prompt = f"""Write a LinkedIn carousel post caption for {brand} {prod}.

Hook slide headline: {hook.get('headline','').replace(chr(10), ' ')}
Key USPs: {brief.get('usps','')}
Price: {brief.get('price','')}

Rules:
- Start with a strong hook line (no hashtag)
- 3-4 short punchy paragraphs
- End with a CTA to swipe the carousel
- 5-8 relevant hashtags at end
- Max 150 words total
- Tone: {ARCHETYPE_DESCS.get(brief.get('archetype','F').upper(),'')}
"""
    text = _llm([{"role": "user", "content": prompt}], max_tokens=512)
    return text, _zero_cost()


# ── 5. Full pipeline ──────────────────────────────────────────────────────────

def _validate_stats(slides: list, brief: dict) -> str:
    """
    Scan slide copy for invented numbers/% not grounded in the brief USPs.
    Returns warning string if suspect figures found, else empty string.
    """
    import re as _re
    usps_text = (brief.get("usps", "") + " " + brief.get("product", "")).lower()
    suspect = []
    number_pat = _re.compile(r'\b(\d+\.?\d*)\s*(%|x\b|times\b|hours?\b|days?\b|years?\b|stars?\b|★)')
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        extra = slide.get("extra")
        if not isinstance(extra, dict):
            extra = {}
        all_text = " ".join([
            str(slide.get("headline", "")),
            str(slide.get("body", "")),
            str(slide.get("highlight", "")),
            " ".join(str(v) for v in extra.values()
                     if isinstance(v, (str, list))),
        ])
        for m in number_pat.finditer(all_text.lower()):
            num_str = m.group(0).strip()
            if m.group(1) not in usps_text and num_str not in usps_text:
                suspect.append(f'slide {slide.get("index","?")} — "{num_str}"')
    if suspect:
        return "Possibly unverified stats: " + "; ".join(suspect[:5])
    return ""


def run_full_pipeline(brief: dict, run_id: str, progress_cb=None) -> tuple[list[Path], dict, str, dict]:
    """
    Full pipeline: copy → backgrounds → composite → caption.

    Args:
        brief: dict with brand, product, category, usps, price, archetype
        run_id: unique string for output directory naming
        progress_cb: optional callable(str) for progress notifications

    Returns:
        (jpg_paths, slides_data, caption, cost_summary)
    """
    total_cost = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}

    def _add(c):
        total_cost["input_tokens"]  += c.get("input_tokens", 0)
        total_cost["output_tokens"] += c.get("output_tokens", 0)
        total_cost["cost_usd"]      += c.get("cost_usd", 0.0)

    # Step 1: Generate copy (random palette picked here)
    if progress_cb:
        progress_cb("✍️ Generating slide copy (free LLM)...")
    slides_data, cost1 = generate_slides_json(brief)
    _add(cost1)
    bg_mood = slides_data.pop("bg_mood", "")
    if progress_cb:
        progress_cb(f"🎨 Design: {slides_data.get('palette','?')} palette")

    # Step 1b: Validate — flag numbers/% not grounded in the brief's USPs
    _warn = _validate_stats(slides_data.get("slides", []), brief)
    if _warn and progress_cb:
        progress_cb(f"⚠️ Stat check: {_warn}")

    # Step 2: Generate backgrounds via Higgsfield (nano-banana FREE → 2cr fallback)
    slides_data["slides"] = generate_backgrounds(
        slides_data["slides"], bg_mood=bg_mood, progress_cb=progress_cb
    )

    # Step 3: Composite
    jpgs = run_compositor(slides_data, run_id, progress_cb)

    # Step 4: Caption
    if progress_cb:
        progress_cb("📝 Writing LinkedIn caption...")
    caption, cost2 = generate_caption(slides_data, brief)
    _add(cost2)

    total_cost["cost_usd"] = round(total_cost["cost_usd"], 4)
    return jpgs, slides_data, caption, total_cost
