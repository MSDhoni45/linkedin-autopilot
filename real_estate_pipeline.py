"""
real_estate_pipeline.py — Full real-estate carousel pipeline

Flow:
  1. generate_slides_json(project_name)  → dict list (7 slides)
  2. generate_backgrounds(slides)        → slides with background_url filled (Pollinations)
  3. run_compositor(slides, output_dir)  → list of JPG paths
  4. generate_caption(slides)            → LinkedIn post text (already in real_estate_post.py)
"""

import base64
import io
import json
import os
import urllib.parse
from pathlib import Path

import requests
from dotenv import load_dotenv
from PIL import Image, ImageEnhance, ImageFilter

load_dotenv(Path(__file__).parent / ".env", override=True)

ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5")   # direct Anthropic API
OPENAI_KEY    = os.getenv("OPENAI_API_KEY", "")
BASE_DIR      = Path(__file__).parent

# ── Image generation backend ─────────────────────────────────────────────────
# Priority (auto-detected unless BG_BACKEND set manually):
#   1. "higgsfield"  → nano-banana-pro-2, ~2 credits/image × 7 = 14 credits/carousel
#   2. "gpt-image-1" → OpenAI gpt-image-1, $0.04/image × 7 = $0.28/carousel
#   3. "pollinations"→ free, no key needed
def _auto_backend() -> str:
    """Always Higgsfield. RE carousels are Higgsfield-only by user mandate."""
    return os.getenv("BG_BACKEND", "higgsfield")

BG_BACKEND = _auto_backend()

# ── Anthropic direct API cost tracking ───────────────────────────────────────
# claude-sonnet-4-5 pricing (per 1M tokens, USD) — direct API, no OpenRouter markup
_ANT_INPUT_PRICE  = 3.0   # $/1M input tokens
_ANT_OUTPUT_PRICE = 15.0  # $/1M output tokens

def _calc_cost(usage) -> dict:
    """Works with both Anthropic SDK Usage object and plain dict."""
    if hasattr(usage, "input_tokens"):
        inp = usage.input_tokens
        out = usage.output_tokens
    else:
        inp = usage.get("input_tokens", 0)
        out = usage.get("output_tokens", 0)
    cost = (inp * _ANT_INPUT_PRICE + out * _ANT_OUTPUT_PRICE) / 1_000_000
    return {"input_tokens": inp, "output_tokens": out, "cost_usd": round(cost, 4)}


# ── 1. Slide content generation ───────────────────────────────────────────────

SLIDE_SCHEMA_PROMPT = """
You are a luxury real-estate content strategist. Generate a 7-slide Instagram/LinkedIn carousel
for the property below. Return ONLY valid JSON — a list of 7 objects matching this schema exactly.

Property: {project}

Schema:
[
  {{
    "index": 1, "role": "hook",
    "badge_top": "DEVELOPER  ×  BRAND",
    "headline": "Short\\nPunchy\\nHeadline",
    "body": "One or two lines of subtext.",
    "highlight": "PRICE or KEY STAT",
    "badge": "LOCATION  ·  CITY  ·  DEVELOPER"
  }},
  {{
    "index": 2, "role": "context",
    "brand_a": "DEVELOPER NAME",
    "brand_b": "COLLABORATOR or TAGLINE",
    "headline": "Two icons.\\nOne address.",
    "body": "One compelling sentence about the collaboration or uniqueness.",
    "highlight": "HEIGHT · FLOORS · UNITS",
    "badge": "RERA #XXXX  ·  LOCATION, CITY"
  }},
  {{
    "index": 3, "role": "location",
    "label": "PRIME LOCATION",
    "headline": "Neighbourhood.\\nTagline.",
    "body": "One line about proximity to landmarks.",
    "highlight": "X Min  ·  Key Landmark",
    "extra": {{ "pills": ["Landmark · X min", "Mall · X min", "Hub · X min", "Airport · X min"] }}
  }},
  {{
    "index": 4, "role": "lifestyle",
    "label": "LIFESTYLE",
    "headline": "Above\\nThe Clouds.\\nAbove All.",
    "body": "2-3 lines on amenities and lifestyle.",
    "highlight": "Premium Feature\\nfrom Floor XX",
    "extra": {{ "tags": ["Amenity 1", "Amenity 2", "Amenity 3"] }}
  }},
  {{
    "index": 5, "role": "amenities",
    "headline": "Everything.\\nIncluded.",
    "body": "One tagline about white-glove living.",
    "extra": {{ "amenities": ["Amenity 1", "Amenity 2", "Amenity 3", "Amenity 4", "Amenity 5", "Amenity 6"] }}
  }},
  {{
    "index": 6, "role": "stats",
    "headline": "The Numbers\\nSpeak.",
    "badge": "RERA #XXXX  ·  LOCATION, CITY",
    "extra": {{ "stats": [
      {{"value": "XXX Homes",  "label": "Total Residences"}},
      {{"value": "AED X.XM",   "label": "Starting Price"}},
      {{"value": "XXXM / XXXF","label": "Height & Floors"}},
      {{"value": "RERA REG",   "label": "Registered & Trusted"}}
    ]}}
  }},
  {{
    "index": 7, "role": "cta",
    "headline": "Your Address\\nin History.",
    "body": "Register interest for [Project Name] today.",
    "highlight": "REGISTER INTEREST TODAY",
    "badge": "DEVELOPER  ·  LOCATION, CITY",
    "extra": {{ "contact": "website.com  ·  @influnexus" }}
  }}
]

Rules:
- Use \\n for line breaks inside strings
- All text UPPERCASE where badges/labels are shown
- Make stats realistic for the property
- Return ONLY the JSON array, no markdown, no explanation
"""


def generate_slides_json(project_name: str) -> list[dict]:
    """Generate 7-slide content. Uses Anthropic direct if key set, else OpenRouter fallback."""
    prompt = SLIDE_SCHEMA_PROMPT.format(project=project_name)

    or_key = os.getenv("OPENROUTER_API_KEY", "")
    raw = None
    cost = {"input_tokens": 0, "output_tokens": 0, "usd": 0.0}

    # Try Gemini direct first (free 1500 req/day)
    try:
        from gemini_client import chat as gemini_chat, is_available as gemini_available
        if gemini_available():
            raw = gemini_chat([{"role": "user", "content": prompt}], max_tokens=4096)
            print(f"[RE] Gemini direct OK ({len(raw)} chars)")
    except Exception as e:
        print(f"[RE] Gemini failed, trying Anthropic: {e}")
        raw = None

    # 2. OpenRouter free cascade
    if raw is None and or_key:
        for model in ["meta-llama/llama-3.3-70b-instruct:free", "qwen/qwen3-next-80b-a3b-instruct:free", "google/gemma-3-27b-it:free"]:
            try:
                r = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 4096},
                    timeout=90,
                )
                r.raise_for_status()
                raw = r.json()["choices"][0]["message"]["content"].strip()
                break
            except Exception as e:
                print(f"[RE] OpenRouter free {model} failed: {e}")
                raw = None

    # 3. OpenRouter PAID Haiku
    if raw is None and or_key:
        for model in ["anthropic/claude-haiku-4-5", "anthropic/claude-3-5-haiku"]:
            try:
                r = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 4096},
                    timeout=120,
                )
                r.raise_for_status()
                raw = r.json()["choices"][0]["message"]["content"].strip()
                print(f"[RE] OpenRouter PAID {model} OK")
                break
            except Exception as e:
                print(f"[RE] OpenRouter paid {model} failed: {e}")
                raw = None

    # 4. Anthropic direct (last)
    if raw is None and ANTHROPIC_KEY:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
            msg = client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = msg.content[0].text.strip()
            cost = _calc_cost(msg.usage)
        except Exception as e:
            print(f"[RE] Anthropic direct failed: {e}")
            raw = None

    if raw is None:
        raise RuntimeError("All LLM providers exhausted for RE slides")

    # Strip markdown code fences if present
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip()), cost


# ── 2. Background generation ──────────────────────────────────────────────────

# Per-role Pollinations prompts — cinematic, no text, no people
ROLE_PROMPTS = {
    "hook": (
        "ultra-luxury supertall residential skyscraper at golden hour, parametric glass curtain wall "
        "reflecting amber sky, 8K architectural photography, shot on Hasselblad, dramatic low angle "
        "looking up, bokeh foreground landscaping, no people, no text, no watermark, cinematic"
    ),
    "context": (
        "breathtaking luxury penthouse interior, 12-foot floor-to-ceiling glass walls, panoramic city "
        "skyline at blue hour, polished marble floors, custom Italian furniture silhouetted against "
        "city lights, no people, no text, editorial Architectural Digest style, 8K"
    ),
    "location": (
        "cinematic aerial drone photograph of a gleaming city business district at golden hour, "
        "serpentine river reflections, luxury high-rise towers casting long shadows, bird's eye, "
        "ultra sharp 8K, no text, no people, Phantom 4 Pro quality"
    ),
    "lifestyle": (
        "rooftop infinity pool cantilevered 50 floors over city skyline at sunset, mirror-still crystal "
        "water merging with horizon, sunlight refracting through water edge, no people, "
        "architectural photography, 8K, Vogue Living editorial style, no text"
    ),
    "amenities": (
        "grand luxury hotel lobby with soaring 20-foot coffered ceilings, Calacatta marble floors, "
        "bespoke chandelier casting warm amber glow, dramatic shadow play, no people, "
        "Architectural Digest interiors, deep depth of field, no text, 8K"
    ),
    "stats": (
        "dark moody close-up of luxury tower facade at night, backlit aluminium fins and glass "
        "curtain wall forming abstract geometric pattern, reflections of city lights, deep contrast, "
        "no text, no people, cinematic 8K architectural detail, anamorphic lens flare"
    ),
    "cta": (
        "luxury sky-villa living room at midnight, panoramic floor-to-ceiling windows filled with "
        "glittering city lights, low warm ambient lighting, champagne flutes on a marble table, "
        "no people, Wallpaper Magazine editorial, 8K, no text"
    ),
}


def _fetch_image(prompt: str, seed: int, w: int = 1080, h: int = 1350) -> Image.Image:
    safe = urllib.parse.quote(prompt[:380])
    url  = (
        f"https://image.pollinations.ai/prompt/{safe}"
        f"?width={w}&height={h}&nologo=true&enhance=true&model=flux&seed={seed}"
    )
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    img = Image.open(io.BytesIO(r.content)).convert("RGB")
    # Slight editorial grade
    img = ImageEnhance.Contrast(img).enhance(1.12)
    img = ImageEnhance.Color(img).enhance(0.95)
    img = ImageEnhance.Brightness(img).enhance(0.90)
    return img


# gpt-image-1 pricing (USD per image)
_GPT_IMG_PRICE = {
    "1024x1024":  0.020,
    "1024x1792":  0.040,
    "1792x1024":  0.040,
}
_GPT_IMG_SIZE = "1024x1792"   # portrait — best for carousel


def _fetch_image_gpt(prompt: str) -> Image.Image:
    """Generate one image via OpenAI gpt-image-1. Returns PIL Image."""
    r = requests.post(
        "https://api.openai.com/v1/images/generations",
        headers={
            "Authorization": f"Bearer {OPENAI_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": "gpt-image-1",
            "prompt": prompt[:4000],
            "n": 1,
            "size": _GPT_IMG_SIZE,
            "output_format": "png",
        },
        timeout=120,
    )
    r.raise_for_status()
    data = r.json()
    b64 = data["data"][0].get("b64_json") or data["data"][0].get("url")
    if b64 and not b64.startswith("http"):
        img_bytes = base64.b64decode(b64)
    else:
        img_bytes = requests.get(b64, timeout=60).content
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    img = img.resize((1080, 1350), Image.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    img = ImageEnhance.Color(img).enhance(0.96)
    img = ImageEnhance.Brightness(img).enhance(0.92)
    return img


def generate_backgrounds_gpt(
    slides: list[dict],
    bg_dir: Path | None = None,
) -> tuple[list[dict], dict]:
    """
    Generate backgrounds via OpenAI gpt-image-1.
    Returns (updated_slides, cost_info).
    cost_info = {"bg_images": N, "bg_cost_usd": X.XX, "bg_source": str}
    """
    if bg_dir is None:
        bg_dir = BASE_DIR / "generated_bg"
    bg_dir.mkdir(parents=True, exist_ok=True)

    price_each = _GPT_IMG_PRICE.get(_GPT_IMG_SIZE, 0.04)
    updated = []
    total_cost = 0.0

    for i, slide in enumerate(slides):
        role   = slide.get("role", "hook")
        prompt = ROLE_PROMPTS.get(role, ROLE_PROMPTS["hook"])
        fname  = bg_dir / f"bg_{i+1:02d}_{role}.png"

        print(f"[GPT-IMG] Slide {i+1}/{len(slides)} ({role})...")
        try:
            img = _fetch_image_gpt(prompt)
            img.save(fname, "PNG")
            total_cost += price_each
            print(f"[GPT-IMG]  ✓ {fname.name} (${price_each:.3f})")
        except Exception as e:
            print(f"[GPT-IMG]  ✗ Slide {i+1} failed: {e} — Pollinations fallback")
            try:
                img = _fetch_image(prompt, seed=42 + i * 17)
                img.save(fname, "PNG")
            except Exception:
                Image.new("RGB", (1080, 1350), (9, 9, 15)).save(fname, "PNG")

        s = dict(slide)
        s["background_url"] = fname.as_uri()
        updated.append(s)

    cost_info = {
        "bg_images": len(slides),
        "bg_cost_usd": round(total_cost, 4),
        "bg_source": f"OpenAI gpt-image-1 × {len(slides)} (${total_cost:.3f})",
    }
    return updated, cost_info


def generate_backgrounds(slides: list[dict], bg_dir: Path | None = None, seed_base: int = 42) -> list[dict]:
    """
    Generate Pollinations backgrounds for each slide.
    Saves PNGs to bg_dir (default: BASE_DIR/generated_bg/).
    Returns slides list with 'background_url' set to local file:// path.
    """
    if bg_dir is None:
        bg_dir = BASE_DIR / "generated_bg"
    bg_dir.mkdir(parents=True, exist_ok=True)

    updated = []
    for i, slide in enumerate(slides):
        role   = slide.get("role", "hook")
        prompt = ROLE_PROMPTS.get(role, ROLE_PROMPTS["hook"])
        seed   = seed_base + i * 17
        fname  = bg_dir / f"bg_{i+1:02d}_{role}.png"

        print(f"[BG] Slide {i+1}/{len(slides)} ({role}) generating...")
        try:
            img = _fetch_image(prompt, seed)
            img.save(fname, "PNG")
            print(f"[BG]  → saved {fname.name}")
        except Exception as e:
            print(f"[BG]  ✗ Failed slide {i+1}: {e} — using black fallback")
            Image.new("RGB", (1080, 1350), (9, 9, 15)).save(fname, "PNG")

        s = dict(slide)
        s["background_url"] = fname.as_uri()
        updated.append(s)

    return updated


# ── 3. Compositor ─────────────────────────────────────────────────────────────

def run_compositor(slides: list[dict], output_dir: Path | None = None) -> list[Path]:
    """
    Write slides to slides.json, run real_estate_compositor.py, return sorted JPG paths.
    """
    if output_dir is None:
        output_dir = BASE_DIR / "carousel_output"
    output_dir.mkdir(parents=True, exist_ok=True)

    slides_path = BASE_DIR / "slides.json"
    slides_path.write_text(json.dumps(slides, indent=2, ensure_ascii=False))
    print(f"[Compositor] slides.json written ({len(slides)} slides)")

    import subprocess, datetime
    # Palette rotates by day — deterministic, changes every 24h
    from real_estate_compositor import PALETTE_ORDER
    day = datetime.datetime.now().timetuple().tm_yday
    palette = PALETTE_ORDER[day % len(PALETTE_ORDER)]
    print(f"[Compositor] palette: {palette}")

    result = subprocess.run(
        ["python3.11", str(BASE_DIR / "real_estate_compositor.py"),
         str(slides_path), str(output_dir), "--palette", palette],
        cwd=str(BASE_DIR),
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Compositor failed:\n{result.stderr or result.stdout}")

    jpgs = sorted(output_dir.glob("slide_*.jpg"), key=lambda p: p.name)
    print(f"[Compositor] {len(jpgs)} JPGs ready in {output_dir}")
    return jpgs


# ── 4. Caption (re-exported from real_estate_post for convenience) ────────────

def generate_caption(slides: list[dict]) -> str:
    from real_estate_post import generate_caption as _gen
    return _gen(slides)


# ── Full pipeline (blocking, call from thread) ────────────────────────────────

def run_full_pipeline(project_name: str, progress_cb=None) -> tuple[list[Path], list[dict], str, dict]:
    """
    End-to-end:  project name → (jpg_paths, slides, caption, cost_info)
    cost_info = {"input_tokens": N, "output_tokens": N, "cost_usd": X.XX, "bg_source": str}
    progress_cb(msg): optional callable for status updates
    """
    def _notify(msg):
        print(msg)
        if progress_cb:
            progress_cb(msg)

    _notify(f"📋 Generating 7-slide content for: {project_name}")
    slides, cost = generate_slides_json(project_name)
    cost["bg_source"] = "Pollinations.ai (free)"
    cost["bg_cost_usd"] = 0.0

    _notify(
        f"💳 LLM cost: ${cost['cost_usd']:.4f} "
        f"({cost['input_tokens']} in / {cost['output_tokens']} out tokens)\n"
        f"🎨 Generating {len(slides)} premium backgrounds via {BG_BACKEND}..."
    )

    # Higgsfield ONLY — no Pollinations/GPT fallback per user mandate.
    from higgsfield_bg import generate_backgrounds_higgsfield
    slides, bg_cost = generate_backgrounds_higgsfield(slides, ROLE_PROMPTS, progress_cb=_notify)
    cost.update(bg_cost)

    _notify("🖼️ Compositing slides...")
    jpgs = run_compositor(slides)

    _notify("✍️ Writing LinkedIn caption...")
    caption = generate_caption(slides)

    return jpgs, slides, caption, cost
