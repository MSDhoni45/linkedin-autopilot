#!/usr/bin/env python3
"""
Real Estate Carousel Compositor v2.0 — Premium Edition
────────────────────────────────────────────────────────
Universal dark-luxury carousel compositor for any real estate project.
7 slides × 1080×1350px (LinkedIn 4:5). Direct upload, no editing needed.

Usage:
    python3.11 real_estate_compositor.py slides.json [output_dir]

slides.json schema — array of 7 objects:
    See SKILL.md or mercedes_slides.json for full reference.
"""

import math
import os
import sys
import json
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

# ── OCR-free text-bake detector ────────────────────────────────────────────────
# Detects baked-in text using pixel brightness variance in top/bottom text zones.
# No OCR needed — AI text creates high local contrast vs clean architectural BG.

def _has_baked_text(img: Image.Image, threshold: float = 62.0) -> bool:
    """
    Heuristic: detect AI-baked text by looking for very-bright near-white pixels
    (>240 brightness) in small isolated clusters — characteristic of white AI text
    on dark backgrounds. Natural architecture rarely has this pattern in text zones.

    threshold = min count of near-white pixels in a single text-zone row to flag.
    62 chosen to avoid false positives from window lights / reflections.
    """
    gray = img.convert("L").resize((270, 338), Image.LANCZOS)
    w, h = gray.size
    # Only scan zones where AI tends to place text: top badge, headline, lower CTA
    zones = [
        gray.crop((0, int(h * 0.05), w, int(h * 0.16))),   # top badge zone
        gray.crop((0, int(h * 0.55), w, int(h * 0.85))),   # lower text / CTA zone
    ]
    for zone in zones:
        zw, zh = zone.size
        pixels = zone.load()
        for row in range(zh):
            bright = sum(1 for x in range(zw) if pixels[x, row] > 240)
            if bright >= threshold:
                return True
    return False


def check_backgrounds(slides: list) -> list[int]:
    """
    Pre-flight: warn on slides where backgrounds likely have AI-baked text.
    WARNING ONLY — never blocks compositing. User decides whether to regen.
    Returns list of flagged slide indices (1-based).
    """
    flagged = []
    print("\n🔍 Pre-flight background check...", flush=True)
    for slide in slides:
        src = slide.get("background_url", "")
        idx = slide["index"]
        role = slide.get("role", "?")
        try:
            if src.startswith("http"):
                r = requests.get(src, timeout=20)
                r.raise_for_status()
                img = Image.open(BytesIO(r.content)).convert("RGB")
            else:
                img = Image.open(src).convert("RGB")
            if _has_baked_text(img):
                flagged.append(idx)
                print(f"  ⚠️  Slide {idx} ({role}) — possible AI text baked in. "
                      f"Consider regen with nano_banana_2.", flush=True)
            else:
                print(f"  ✓  Slide {idx} ({role}) — clean", flush=True)
        except Exception as e:
            print(f"  ?  Slide {idx} ({role}) — check failed: {e}", flush=True)
    if not flagged:
        print("  ✅ All backgrounds clean\n", flush=True)
    else:
        print(f"\n  ⚠️  {len(flagged)} slide(s) may have baked-in text: {flagged}", flush=True)
        print("  Compositing anyway — visually verify output.\n", flush=True)
    return flagged

# ── Canvas ─────────────────────────────────────────────────────────────────────
W, H = 1080, 1350
LM = 76    # left margin
RM = 76    # right margin
TM = 84    # top margin
BM = 84    # bottom margin

# ── Palette system — 10 luxury themes, auto-rotates daily ─────────────────────
WHITE    = (255, 255, 255)

PALETTES = {
    # name            BG                CREAM              GOLD               GOLD_DIM           SILVER             gradient  tile_alpha  vbar_alpha  name_display
    "midnight_obsidian": {
        "BG":       (9,   9,  15),   "CREAM": (242, 237, 228), "GOLD": (196, 168, 101),
        "GOLD_DIM": (120,  98,  52), "SILVER":(154, 171, 184),
        "gradient_peak": 220,  "tile_alpha": 28,  "vbar_alpha": 160,
    },
    "deep_navy": {
        "BG":       (8,  18,  42),   "CREAM": (230, 238, 255), "GOLD": (180, 200, 230),
        "GOLD_DIM": (90, 120, 170),  "SILVER":(140, 160, 195),
        "gradient_peak": 210,  "tile_alpha": 32,  "vbar_alpha": 150,
    },
    "forest_noir": {
        "BG":       (8,  22,  16),   "CREAM": (235, 245, 232), "GOLD": (180, 210, 140),
        "GOLD_DIM": (80, 130,  70),  "SILVER":(140, 175, 140),
        "gradient_peak": 215,  "tile_alpha": 30,  "vbar_alpha": 155,
    },
    "burgundy_noir": {
        "BG":       (28,  8,  14),   "CREAM": (248, 235, 235), "GOLD": (210, 140, 140),
        "GOLD_DIM": (140,  60,  70), "SILVER":(175, 140, 145),
        "gradient_peak": 225,  "tile_alpha": 26,  "vbar_alpha": 165,
    },
    "slate_teal": {
        "BG":       (12,  22,  26),  "CREAM": (220, 240, 242), "GOLD": (100, 210, 205),
        "GOLD_DIM": (45, 130, 128),  "SILVER":(120, 175, 180),
        "gradient_peak": 200,  "tile_alpha": 35,  "vbar_alpha": 145,
    },
    "royal_sapphire": {
        "BG":       (10,  12,  50),  "CREAM": (235, 238, 255), "GOLD": (200, 185, 255),
        "GOLD_DIM": (110, 100, 200), "SILVER":(155, 158, 220),
        "gradient_peak": 218,  "tile_alpha": 28,  "vbar_alpha": 158,
    },
    "bronze_dusk": {
        "BG":       (22,  14,   8),  "CREAM": (248, 240, 228), "GOLD": (210, 150,  80),
        "GOLD_DIM": (140,  90,  35), "SILVER":(180, 155, 120),
        "gradient_peak": 222,  "tile_alpha": 30,  "vbar_alpha": 162,
    },
    "noir_crimson": {
        "BG":       (12,   6,   6),  "CREAM": (252, 240, 240), "GOLD": (220,  60,  70),
        "GOLD_DIM": (150,  30,  40), "SILVER":(185, 145, 145),
        "gradient_peak": 228,  "tile_alpha": 24,  "vbar_alpha": 170,
    },
    "velvet_purple": {
        "BG":       (18,   8,  30),  "CREAM": (240, 232, 255), "GOLD": (190, 155, 230),
        "GOLD_DIM": (110,  70, 165), "SILVER":(158, 138, 195),
        "gradient_peak": 212,  "tile_alpha": 30,  "vbar_alpha": 152,
    },
    "copper_smoke": {
        "BG":       (18,  14,  10),  "CREAM": (245, 238, 228), "GOLD": (195, 130,  75),
        "GOLD_DIM": (120,  75,  35), "SILVER":(165, 148, 130),
        "gradient_peak": 216,  "tile_alpha": 32,  "vbar_alpha": 158,
    },
    "arctic_noir": {
        "BG":       (10,  18,  24),  "CREAM": (240, 248, 255), "GOLD": (160, 220, 240),
        "GOLD_DIM": (70, 140, 170),  "SILVER":(130, 180, 200),
        "gradient_peak": 205,  "tile_alpha": 30,  "vbar_alpha": 148,
    },
    "ember_black": {
        "BG":       (14,   8,   4),  "CREAM": (255, 242, 228), "GOLD": (240, 120,  40),
        "GOLD_DIM": (160,  70,  20), "SILVER":(195, 150, 115),
        "gradient_peak": 230,  "tile_alpha": 24,  "vbar_alpha": 172,
    },
    "jade_night": {
        "BG":       (6,   20,  18),  "CREAM": (230, 248, 240), "GOLD": (80,  200, 160),
        "GOLD_DIM": (35, 120,  95),  "SILVER":(110, 170, 148),
        "gradient_peak": 208,  "tile_alpha": 33,  "vbar_alpha": 144,
    },
    "platinum_noir": {
        "BG":       (16,  16,  18),  "CREAM": (248, 248, 252), "GOLD": (200, 200, 210),
        "GOLD_DIM": (120, 120, 135), "SILVER":(158, 162, 175),
        "gradient_peak": 218,  "tile_alpha": 26,  "vbar_alpha": 155,
    },
    "rose_noir": {
        "BG":       (22,  10,  14),  "CREAM": (255, 240, 245), "GOLD": (230, 140, 165),
        "GOLD_DIM": (160,  75, 100), "SILVER":(190, 148, 160),
        "gradient_peak": 224,  "tile_alpha": 26,  "vbar_alpha": 165,
    },
}

PALETTE_ORDER = list(PALETTES.keys())

# ── DESIGN DNA — 8 complete visual identities, everything changes per run ───────
#
# Each DNA controls:
#   panel_style   : "glass" | "outlined" | "solid" | "floating"
#   ornament      : "diamond" | "plain" | "double" | "dots" | "none"
#   badge_style   : "pill" | "rect" | "underline" | "dot_prefix"
#   gradient_dir  : "bottom" | "side_left" | "side_right" | "diagonal" | "minimal"
#   hook_side     : "left" | "right" | "center"
#   hl_scale      : headline font scale multiplier
#   body_scale    : body font scale multiplier
#   font_weight   : "bold_italic" | "semibold" | "light_italic"
#   vignette      : True | False
#   corner_marks  : True | False
#   image_mood    : drives background prompt variation (see bg_prompt_mood() below)
#
DESIGN_DNA = {
    "editorial_noir": {
        # Classic luxury editorial — deep shadows, bold serif, diamond rules
        "panel_style": "glass",       "ornament": "diamond",
        "badge_style": "pill",        "gradient_dir": "bottom",
        "hook_side": "left",          "hl_scale": 1.00,   "body_scale": 1.00,
        "font_weight": "bold_italic", "vignette": True,   "corner_marks": True,
        "image_mood": "blue_hour_dramatic",
    },
    "luxury_minimal": {
        # Restrained — thin borders, no fill, light type, clean air
        "panel_style": "outlined",    "ornament": "plain",
        "badge_style": "underline",   "gradient_dir": "side_left",
        "hook_side": "left",          "hl_scale": 0.88,   "body_scale": 0.90,
        "font_weight": "light_italic","vignette": False,  "corner_marks": False,
        "image_mood": "golden_hour_warm",
    },
    "bold_impact": {
        # Maximum visual weight — oversized type, solid panels, strong contrast
        "panel_style": "solid",       "ornament": "double",
        "badge_style": "rect",        "gradient_dir": "diagonal",
        "hook_side": "left",          "hl_scale": 1.18,   "body_scale": 1.08,
        "font_weight": "bold_italic", "vignette": True,   "corner_marks": True,
        "image_mood": "midnight_contrast",
    },
    "magazine_centre": {
        # Editorial spread — centred composition, symmetrical, diamond ornaments
        "panel_style": "glass",       "ornament": "diamond",
        "badge_style": "pill",        "gradient_dir": "bottom",
        "hook_side": "center",        "hl_scale": 0.95,   "body_scale": 0.95,
        "font_weight": "semibold",    "vignette": True,   "corner_marks": False,
        "image_mood": "dusk_golden",
    },
    "swiss_precision": {
        # Swiss / International — no ornament, monospaced feel, right-anchored
        "panel_style": "outlined",    "ornament": "none",
        "badge_style": "rect",        "gradient_dir": "side_right",
        "hook_side": "right",         "hl_scale": 0.92,   "body_scale": 0.92,
        "font_weight": "semibold",    "vignette": False,  "corner_marks": True,
        "image_mood": "monochrome_architectural",
    },
    "floating_luxury": {
        # Floating panels with depth — glass + corner marks, diagonal light
        "panel_style": "floating",    "ornament": "dots",
        "badge_style": "pill",        "gradient_dir": "diagonal",
        "hook_side": "left",          "hl_scale": 1.06,   "body_scale": 1.02,
        "font_weight": "bold_italic", "vignette": True,   "corner_marks": True,
        "image_mood": "blue_hour_dramatic",
    },
    "warm_editorial": {
        # Warm luxury — amber tones, right-side gradient, open layout
        "panel_style": "glass",       "ornament": "plain",
        "badge_style": "dot_prefix",  "gradient_dir": "side_right",
        "hook_side": "left",          "hl_scale": 1.02,   "body_scale": 0.98,
        "font_weight": "light_italic","vignette": False,  "corner_marks": False,
        "image_mood": "golden_hour_warm",
    },
    "dark_minimal": {
        # Pure darkness — near-zero panels, type floats on image, no ornament
        "panel_style": "none",        "ornament": "none",
        "badge_style": "underline",   "gradient_dir": "minimal",
        "hook_side": "left",          "hl_scale": 1.10,   "body_scale": 1.00,
        "font_weight": "bold_italic", "vignette": True,   "corner_marks": False,
        "image_mood": "midnight_contrast",
    },
}

DNA_ORDER = list(DESIGN_DNA.keys())

# ── Image mood → background prompt suffix (injected into every bg prompt) ───────
IMAGE_MOOD_PROMPTS = {
    "blue_hour_dramatic": (
        "Blue hour — deep indigo sky, warm amber building glow, high contrast, "
        "cinematic film grain, deep shadows, editorial luxury architectural photography."
    ),
    "golden_hour_warm": (
        "Golden hour — warm amber and terracotta light flooding facade, long soft shadows, "
        "atmospheric haze, rich warm tones, magazine-quality photography."
    ),
    "midnight_contrast": (
        "Midnight — pitch black sky, dramatic single-point artificial lighting on tower, "
        "near-zero ambient, stark high-contrast, noir cinematic, film grain."
    ),
    "dusk_golden": (
        "Dusk — amber-to-deep-blue sky gradient, last light catching glass panels, "
        "luxury resort feel, warm rich tones, cinematic depth of field."
    ),
    "monochrome_architectural": (
        "Overcast / monochrome — desaturated silver-grey sky, strong geometric shadows, "
        "brutalist architectural lines, Swiss editorial, minimal color, strong form."
    ),
}


def _select_dna(seed: int | None = None) -> str:
    """Pick design DNA randomly per run (timestamp offset from palette)."""
    import time
    if seed is not None:
        return DNA_ORDER[seed % len(DNA_ORDER)]
    ts = int(time.time() * 100) + 7   # different offset from palette + style seeds
    return DNA_ORDER[ts % len(DNA_ORDER)]


def _select_palette(seed: int | None = None) -> str:
    """Pick palette randomly per run (timestamp-based). Different every run."""
    import time
    if seed is not None:
        return PALETTE_ORDER[seed % len(PALETTE_ORDER)]
    ts = int(time.time() * 100)
    return PALETTE_ORDER[ts % len(PALETTE_ORDER)]


def apply_palette(name: str | None = None, seed: int | None = None,
                  dna_name: str | None = None) -> tuple[str, str]:
    """
    Set global palette + design DNA. Returns (palette_name, dna_name).
    Every dimension — color, layout, panel style, gradient, ornament, badge,
    composition, font weight, image mood — is set here from the chosen DNA.
    """
    global BG, CREAM, GOLD, GOLD_DIM, SILVER, _GRADIENT_PEAK, _TILE_ALPHA, _VBAR_ALPHA
    global _DNA, _HEADLINE_SCALE, _BODY_SCALE, _HOOK_ALIGN
    global _PANEL_STYLE, _ORNAMENT_STYLE, _BADGE_STYLE, _GRADIENT_DIR
    global _FONT_WEIGHT, _USE_VIGNETTE, _USE_CORNER_MARKS, _IMAGE_MOOD

    # ── Palette (colour) ──────────────────────────────────────────────────────
    chosen_palette = name if name and name in PALETTES else _select_palette(seed)
    p = PALETTES[chosen_palette]
    BG         = p["BG"]
    CREAM      = p["CREAM"]
    GOLD       = p["GOLD"]
    GOLD_DIM   = p["GOLD_DIM"]
    SILVER     = p["SILVER"]
    _GRADIENT_PEAK = p.get("gradient_peak", 220)
    _TILE_ALPHA    = p.get("tile_alpha",    28)
    _VBAR_ALPHA    = p.get("vbar_alpha",    160)

    # ── Design DNA (structure, composition, feel) ────────────────────────────
    chosen_dna = dna_name if dna_name and dna_name in DESIGN_DNA else _select_dna(seed)
    d = DESIGN_DNA[chosen_dna]
    _DNA              = chosen_dna
    _HEADLINE_SCALE   = d["hl_scale"]
    _BODY_SCALE       = d["body_scale"]
    _HOOK_ALIGN       = d["hook_side"]
    _PANEL_STYLE      = d["panel_style"]     # glass | outlined | solid | floating | none
    _ORNAMENT_STYLE   = d["ornament"]        # diamond | plain | double | dots | none
    _BADGE_STYLE      = d["badge_style"]     # pill | rect | underline | dot_prefix
    _GRADIENT_DIR     = d["gradient_dir"]    # bottom | side_left | side_right | diagonal | minimal
    _FONT_WEIGHT      = d["font_weight"]     # bold_italic | semibold | light_italic
    _USE_VIGNETTE     = d["vignette"]
    _USE_CORNER_MARKS = d["corner_marks"]
    _IMAGE_MOOD       = d["image_mood"]

    return chosen_palette, chosen_dna


def bg_prompt_mood() -> str:
    """Return background prompt mood suffix for current DNA's image_mood."""
    return IMAGE_MOOD_PROMPTS.get(_IMAGE_MOOD, IMAGE_MOOD_PROMPTS["blue_hour_dramatic"])


# Defaults (all overridden by apply_palette() at runtime)
BG       = (9,   9,  15)
CREAM    = (242, 237, 228)
GOLD     = (196, 168, 101)
GOLD_DIM = (120,  98,  52)
SILVER   = (154, 171, 184)
_GRADIENT_PEAK  = 220
_TILE_ALPHA     = 28
_VBAR_ALPHA     = 160
_DNA            = "editorial_noir"
_HEADLINE_SCALE = 1.00
_BODY_SCALE     = 1.00
_HOOK_ALIGN     = "left"
_PANEL_STYLE    = "glass"
_ORNAMENT_STYLE = "diamond"
_BADGE_STYLE    = "pill"
_GRADIENT_DIR   = "bottom"
_FONT_WEIGHT    = "bold_italic"
_USE_VIGNETTE   = True
_USE_CORNER_MARKS = True
_IMAGE_MOOD     = "blue_hour_dramatic"

# ── Fonts ──────────────────────────────────────────────────────────────────────
CACHE_DIR = Path.home() / ".cache" / "re_carousel_fonts"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

_FONT_URLS = {
    "cg_bold_italic": "https://github.com/CatharsisFonts/Cormorant/raw/master/fonts/ttf/CormorantGaramond-BoldItalic.ttf",
    "cg_bold":        "https://github.com/CatharsisFonts/Cormorant/raw/master/fonts/ttf/CormorantGaramond-Bold.ttf",
    "cg_semibold":    "https://github.com/CatharsisFonts/Cormorant/raw/master/fonts/ttf/CormorantGaramond-SemiBold.ttf",
    "cg_regular":     "https://github.com/CatharsisFonts/Cormorant/raw/master/fonts/ttf/CormorantGaramond-Regular.ttf",
    "mt_thin":        "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-ExtraLight.ttf",
    "mt_light":       "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Light.ttf",
    "mt_regular":     "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Regular.ttf",
    "mt_semibold":    "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-SemiBold.ttf",
    "mt_bold":        "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Bold.ttf",
}
_font_cache: dict = {}


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    key = (name, size)
    if key not in _font_cache:
        path = CACHE_DIR / f"{name}.ttf"
        if not path.exists():
            print(f"  ↓ Downloading font: {name}", flush=True)
            r = requests.get(_FONT_URLS[name], timeout=30)
            r.raise_for_status()
            path.write_bytes(r.content)
        _font_cache[key] = ImageFont.truetype(str(path), size)
    return _font_cache[key]


def sfont(name: str, size: int) -> ImageFont.FreeTypeFont:
    """Scaled font — applies _HEADLINE_SCALE for headline fonts, _BODY_SCALE for body."""
    if name.startswith("cg_"):
        size = max(14, int(size * _HEADLINE_SCALE))
    elif name.startswith("mt_"):
        size = max(10, int(size * _BODY_SCALE))
    return font(name, size)


# ── Image loading ──────────────────────────────────────────────────────────────

def load_bg(src: str) -> Image.Image:
    """Load from URL or local path, cover-crop to W×H, return RGBA."""
    # Strip file:// URI prefix if present
    if src.startswith("file://"):
        src = src[7:]
    if src.startswith("http"):
        r = requests.get(src, timeout=30)
        r.raise_for_status()
        img = Image.open(BytesIO(r.content)).convert("RGBA")
    else:
        img = Image.open(src).convert("RGBA")
    sw, sh = img.size
    scale = max(W / sw, H / sh)
    nw, nh = int(sw * scale), int(sh * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - W) // 2, (nh - H) // 2
    return img.crop((x0, y0, x0 + W, y0 + H))


# ── Design primitives ──────────────────────────────────────────────────────────

def apply_gradient(img: Image.Image,
                   cover_frac: float = 0.72,
                   peak_alpha: int = -1,
                   from_top: bool = False) -> Image.Image:
    """Vertical dark gradient overlay."""
    if peak_alpha == -1:
        peak_alpha = _GRADIENT_PEAK
    n = int(H * cover_frac)
    mask = Image.new("L", (1, H), 0)
    px = mask.load()
    for y in range(H):
        dist = y if from_top else (H - 1 - y)
        if dist < n:
            t = dist / n
            a = int(peak_alpha * max(0.0, 1.0 - t ** 1.4))
            px[0, y] = a
    mask = mask.resize((W, H), Image.NEAREST)
    dark = Image.new("RGB", (W, H), BG)
    dark_rgba = dark.convert("RGBA")
    dark_rgba.putalpha(mask)
    return Image.alpha_composite(img.convert("RGBA"), dark_rgba)


def apply_side_gradient(img: Image.Image,
                        from_left: bool = True,
                        cover_frac: float = 0.55,
                        peak_alpha: int = 230) -> Image.Image:
    """Horizontal dark gradient from left or right edge."""
    n = int(W * cover_frac)
    mask = Image.new("L", (W, 1), 0)
    px = mask.load()
    for x in range(W):
        dist = x if from_left else (W - 1 - x)
        if dist < n:
            t = dist / n
            a = int(peak_alpha * max(0.0, 1.0 - t ** 1.5))
            px[x, 0] = a
    mask = mask.resize((W, H), Image.NEAREST)
    dark = Image.new("RGB", (W, H), BG)
    dark_rgba = dark.convert("RGBA")
    dark_rgba.putalpha(mask)
    return Image.alpha_composite(img.convert("RGBA"), dark_rgba)


def apply_vignette(img: Image.Image, strength: int = 160) -> Image.Image:
    """Soft corner + edge vignette."""
    vig = Image.new("L", (W, H), 0)
    px = vig.load()
    cx, cy = W / 2, H / 2
    r = max(W, H) * 0.62
    for y in range(H):
        for x in range(W):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if d > r * 0.4:
                t = min(1.0, (d - r * 0.4) / (r * 0.6))
                px[x, y] = int(strength * t ** 1.6)
    dark = Image.new("RGB", (W, H), BG)
    dark_rgba = dark.convert("RGBA")
    dark_rgba.putalpha(vig)
    return Image.alpha_composite(img.convert("RGBA"), dark_rgba)


def glass_panel(img: Image.Image,
                x: int, y: int, w: int, h: int,
                fill_alpha: int = -1,
                border_alpha: int = 180,
                radius: int = 0) -> Image.Image:
    """Semi-transparent dark panel with gold border. radius=0 → sharp corners."""
    if fill_alpha == -1:
        fill_alpha = _TILE_ALPHA
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    if radius > 0:
        draw.rounded_rectangle([x, y, x + w, y + h], radius=radius,
                                fill=(*BG, fill_alpha))
        draw.rounded_rectangle([x, y, x + w, y + h], radius=radius,
                                outline=(*GOLD, border_alpha), width=1)
    else:
        draw.rectangle([x, y, x + w, y + h], fill=(*BG, fill_alpha))
        draw.rectangle([x, y, x + w, y + h],
                       outline=(*GOLD, border_alpha), width=1)
    return Image.alpha_composite(img, overlay)


def corner_marks(draw: ImageDraw.ImageDraw,
                 x: int, y: int, w: int, h: int,
                 size: int = 20, thickness: int = 2,
                 alpha: int = 180) -> None:
    """L-shaped corner marks at all 4 corners of a rect."""
    c = (*GOLD, alpha)
    # Top-left
    draw.rectangle([x, y, x + size, y + thickness], fill=c)
    draw.rectangle([x, y, x + thickness, y + size], fill=c)
    # Top-right
    draw.rectangle([x + w - size, y, x + w, y + thickness], fill=c)
    draw.rectangle([x + w - thickness, y, x + w, y + size], fill=c)
    # Bottom-left
    draw.rectangle([x, y + h - thickness, x + size, y + h], fill=c)
    draw.rectangle([x, y + h - size, x + thickness, y + h], fill=c)
    # Bottom-right
    draw.rectangle([x + w - size, y + h - thickness, x + w, y + h], fill=c)
    draw.rectangle([x + w - thickness, y + h - size, x + w, y + h], fill=c)


def ornament_line(draw: ImageDraw.ImageDraw,
                  x: int, y: int, width: int,
                  alpha: int = 180) -> int:
    """Horizontal rule with centered ◆ diamond. Returns y after element."""
    c = (*GOLD, alpha)
    f_sym = font("cg_regular", 14)
    sym = "◆"
    sbb = draw.textbbox((0, 0), sym, font=f_sym)
    sw = sbb[2] - sbb[0]
    sh = sbb[3] - sbb[1]
    mid = x + width // 2
    rule_y = y + sh // 2 + 2
    # Left arm
    draw.rectangle([x, rule_y, mid - sw // 2 - 8, rule_y + 1], fill=c)
    # Right arm
    draw.rectangle([mid + sw // 2 + 8, rule_y, x + width, rule_y + 1], fill=c)
    # Diamond
    draw.text((mid - sw // 2, y), sym, font=f_sym, fill=c)
    return y + sh + 6


def gold_rule(draw: ImageDraw.ImageDraw,
              x: int, y: int, width: int = 360,
              height: int = 1, alpha: int = 255) -> int:
    draw.rectangle([x, y, x + width, y + height], fill=(*GOLD, alpha))
    return y + height


def gold_vbar(draw: ImageDraw.ImageDraw,
              x: int = 0, width: int = 4,
              y_start: int = 0, y_end: int = None) -> None:
    draw.rectangle([x, y_start, x + width, y_end or H], fill=(*GOLD, 255))


def letter_spaced(draw, x, y, text, f, color, spacing=3):
    cx = x
    for ch in text:
        draw.text((cx, y), ch, font=f, fill=color)
        bb = draw.textbbox((cx, y), ch, font=f)
        cx += (bb[2] - bb[0]) + spacing
    return cx


def text_block(draw: ImageDraw.ImageDraw,
               x: int, y: int, text: str,
               f: ImageFont.FreeTypeFont,
               color: tuple,
               line_spacing: int = 8) -> int:
    """Draw multiline text. Returns bottom y."""
    cy = y
    for line in text.split("\n"):
        draw.text((x, cy), line, font=f, fill=color)
        bb = draw.textbbox((x, cy), line, font=f)
        cy = bb[3] + line_spacing
    return cy


def dot_progress(draw: ImageDraw.ImageDraw,
                 index: int, total: int = 7) -> None:
    """Bottom-center dot progress indicator."""
    dot_r = 4
    spacing = 20
    total_w = (total - 1) * spacing + dot_r * 2
    sx = W // 2 - total_w // 2
    y = H - BM + 22
    for i in range(1, total + 1):
        cx = sx + (i - 1) * spacing + dot_r
        if i == index:
            draw.ellipse([cx - dot_r - 1, y - dot_r - 1,
                          cx + dot_r + 1, y + dot_r + 1],
                         fill=(*GOLD, 240))
        else:
            draw.ellipse([cx - dot_r + 1, y - dot_r + 1,
                          cx + dot_r - 1, y + dot_r - 1],
                         outline=(*GOLD, 100), width=1)


def faint_index(draw: ImageDraw.ImageDraw, index: int) -> None:
    """Large faint slide number as BG texture element."""
    f = font("cg_bold", 380)
    num = str(index)
    bb = draw.textbbox((0, 0), num, font=f)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    x = W - RM - tw + 30
    y = H - BM - th - 10
    draw.text((x, y), num, font=f, fill=(*GOLD, 12))


def slide_counter(draw: ImageDraw.ImageDraw,
                  index: int, total: int = 7) -> None:
    f = font("mt_light", 20)
    label = f"{index:02d} / {total:02d}"
    bb = draw.textbbox((0, 0), label, font=f)
    tw = bb[2] - bb[0]
    draw.text((W - RM - tw, H - BM + 14), label, font=f, fill=(*SILVER, 150))


# ── DNA-aware smart wrappers — all layouts call these, never hardcode style ─────

def dna_gradient(img: Image.Image, cover_frac: float = 0.70) -> Image.Image:
    """Apply gradient according to current DNA's gradient_dir."""
    pk = _GRADIENT_PEAK
    if _GRADIENT_DIR == "bottom":
        return apply_gradient(img, cover_frac=cover_frac, peak_alpha=pk)
    elif _GRADIENT_DIR == "side_left":
        return apply_side_gradient(img, from_left=True, cover_frac=0.58, peak_alpha=pk)
    elif _GRADIENT_DIR == "side_right":
        return apply_side_gradient(img, from_left=False, cover_frac=0.58, peak_alpha=pk)
    elif _GRADIENT_DIR == "diagonal":
        img = apply_gradient(img, cover_frac=cover_frac * 0.8, peak_alpha=int(pk * 0.8))
        img = apply_side_gradient(img, from_left=True, cover_frac=0.45, peak_alpha=int(pk * 0.7))
        return img
    else:  # "minimal"
        return apply_gradient(img, cover_frac=0.40, peak_alpha=int(pk * 0.55))


def dna_panel(img: Image.Image, x: int, y: int, w: int, h: int,
              radius: int = 0, fill_override: int = -1) -> Image.Image:
    """Draw panel according to current DNA's panel_style.
    fill_override: force specific fill_alpha (used for grid tiles on visible BG)."""
    fa = fill_override if fill_override >= 0 else _TILE_ALPHA
    if _PANEL_STYLE == "none":
        # Even "none" draws a minimal border so grid tiles are legible
        return glass_panel(img, x, y, w, h, fill_alpha=max(12, fa // 2),
                           border_alpha=100, radius=radius)
    elif _PANEL_STYLE == "outlined":
        return glass_panel(img, x, y, w, h, fill_alpha=0, border_alpha=160, radius=radius)
    elif _PANEL_STYLE == "solid":
        return glass_panel(img, x, y, w, h,
                           fill_alpha=fill_override if fill_override >= 0 else 200,
                           border_alpha=200, radius=radius)
    elif _PANEL_STYLE == "floating":
        img = glass_panel(img, x + 4, y + 4, w, h, fill_alpha=max(20, fa // 2),
                          border_alpha=0, radius=radius)
        return glass_panel(img, x, y, w, h, fill_alpha=fa * 2, border_alpha=200, radius=radius)
    else:  # "glass" default
        return glass_panel(img, x, y, w, h, fill_alpha=fa, border_alpha=180, radius=radius)


def dna_ornament(draw: ImageDraw.ImageDraw, x: int, y: int, width: int,
                 alpha: int = 180) -> int:
    """Draw ornament according to current DNA's ornament_style. Returns y after."""
    if _ORNAMENT_STYLE == "none":
        return y
    elif _ORNAMENT_STYLE == "plain":
        return gold_rule(draw, x, y, width=width, alpha=alpha) + 2
    elif _ORNAMENT_STYLE == "double":
        gold_rule(draw, x, y,     width=width, alpha=alpha)
        gold_rule(draw, x, y + 4, width=width, alpha=int(alpha * 0.5))
        return y + 10
    elif _ORNAMENT_STYLE == "dots":
        # · · · · dot separator
        f_d = font("mt_regular", 10)
        dots = "· · · · ·"
        bb = draw.textbbox((0, 0), dots, font=f_d)
        dw = bb[2] - bb[0]
        draw.text((x + width // 2 - dw // 2, y), dots, font=f_d,
                  fill=(*GOLD, alpha))
        return y + (bb[3] - bb[1]) + 4
    else:  # "diamond"
        return ornament_line(draw, x, y, width, alpha=alpha)


def dna_badge(draw: ImageDraw.ImageDraw, x: int, y: int, text: str,
              f: ImageFont.FreeTypeFont) -> int:
    """Draw badge according to current DNA's badge_style. Returns y after badge."""
    bb = draw.textbbox((0, 0), text, font=f)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    bh = th + 18

    if _BADGE_STYLE == "rect":
        draw.rectangle([x, y, x + tw + 28, y + bh], fill=(*GOLD, 18))
        draw.rectangle([x, y, x + tw + 28, y + bh], outline=(*GOLD, 140), width=1)
        letter_spaced(draw, x + 14, y + 9, text, f, (*GOLD, 220), spacing=3)
    elif _BADGE_STYLE == "underline":
        letter_spaced(draw, x, y + 6, text, f, (*GOLD, 200), spacing=3)
        draw.rectangle([x, y + bh, x + tw + 4, y + bh + 1], fill=(*GOLD, 160))
    elif _BADGE_STYLE == "dot_prefix":
        dot_x = x
        draw.ellipse([dot_x, y + 9, dot_x + 7, y + 16], fill=(*GOLD, 220))
        letter_spaced(draw, x + 14, y + 6, text, f, (*GOLD, 200), spacing=3)
    else:  # "pill" default
        bw = tw + 36
        draw.rounded_rectangle([x, y, x + bw, y + bh], radius=bh // 2,
                                fill=(*GOLD, 22))
        draw.rounded_rectangle([x, y, x + bw, y + bh], radius=bh // 2,
                                outline=(*GOLD, 120), width=1)
        letter_spaced(draw, x + 18, y + 9, text, f, (*GOLD, 220), spacing=3)
    return y + bh + 8


def dna_font_headline(size: int) -> ImageFont.FreeTypeFont:
    """Return headline font per current DNA's font_weight."""
    scaled = max(14, int(size * _HEADLINE_SCALE))
    if _FONT_WEIGHT == "semibold":
        return font("cg_semibold", scaled)
    elif _FONT_WEIGHT == "light_italic":
        return font("cg_regular", scaled)   # closest available to light italic
    else:  # "bold_italic"
        return font("cg_bold_italic", scaled)


def dna_vignette(img: Image.Image) -> Image.Image:
    """Apply vignette only if DNA calls for it."""
    return apply_vignette(img) if _USE_VIGNETTE else img


def dna_corner_marks(draw: ImageDraw.ImageDraw,
                     x: int, y: int, w: int, h: int) -> None:
    """Draw corner marks only if DNA calls for it."""
    if _USE_CORNER_MARKS:
        corner_marks(draw, x, y, w, h)


# ── Slide layouts ──────────────────────────────────────────────────────────────

def layout_hook(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 1 — Hook: composition, gradient, panel, badge all driven by DNA."""
    img = dna_gradient(img, cover_frac=0.70)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    # Gold bar — left for left/center hook, right for swiss_precision
    if _HOOK_ALIGN == "right":
        gold_vbar(draw, x=W - 5, width=5)
        tx = LM + (W - LM - RM) // 2   # center text when right-aligned
    else:
        gold_vbar(draw, x=0, width=5)
        tx = LM + 12

    # Top badge — DNA style
    badge_txt = slide.get("badge_top", "DEVELOPER × BRAND")
    f_bt = font("mt_semibold", 11)
    y = dna_badge(draw, tx, TM - 4, badge_txt, f_bt) + 8

    # Ornament
    y = dna_ornament(draw, tx, y, 340, alpha=160) + 16

    # Main headline
    f_head = dna_font_headline(84)
    for line in slide.get("headline", "").split("\n"):
        if _HOOK_ALIGN == "center":
            bb = draw.textbbox((0, 0), line, font=f_head)
            lw = bb[2] - bb[0]
            draw.text((W // 2 - lw // 2, y), line, font=f_head, fill=(*CREAM, 255))
        else:
            draw.text((tx, y), line, font=f_head, fill=(*CREAM, 255))
        bb = draw.textbbox((0, 0), line, font=f_head)
        y += bb[3] - bb[1] + 7
    y += 12

    gold_rule(draw, tx, y, width=340, alpha=150)
    y += 18

    f_body = font("mt_light", max(14, int(18 * _BODY_SCALE)))
    for line in slide.get("body", "").split("\n"):
        draw.text((tx, y), line, font=f_body, fill=(*SILVER, 210))
        bb = draw.textbbox((0, 0), line, font=f_body)
        y += bb[3] - bb[1] + 7

    # ── Price panel — DNA panel style ─────────────────────────────────────
    price_text = slide.get("highlight", "AED 1.6M Onwards")
    f_price = sfont("cg_bold_italic", 56)
    pbb = draw.textbbox((0, 0), price_text, font=f_price)
    panel_w = pbb[2] - pbb[0] + 88
    panel_h = 96
    price_y = H - BM - 156

    img2 = Image.alpha_composite(img, overlay)
    img2 = dna_panel(img2, tx - 8, price_y, panel_w, panel_h)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    dna_corner_marks(draw, tx - 8, price_y, panel_w, panel_h)
    draw.text((tx + 36, price_y + (panel_h - (pbb[3] - pbb[1])) // 2),
              price_text, font=f_price, fill=(*GOLD, 255))
    img = img2

    letter_spaced(draw, LM + 12, H - BM + 14,
                  slide.get("badge", ""),
                  font("mt_thin", 11), (*SILVER, 145), spacing=2)

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


def layout_context(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 2 — Context: centered brand collab layout."""
    img = dna_gradient(img, cover_frac=0.82)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    cx = W // 2

    # ── Brand collab row ────────────────────────────────────────────────────
    brand_a = slide.get("brand_a", "DEVELOPER")
    brand_b = slide.get("brand_b", "BRAND")
    f_brand = font("mt_semibold", 11)
    f_sym   = font("mt_semibold", 14)
    sym = "×"

    ba_bb  = draw.textbbox((0, 0), brand_a, font=f_brand)
    bb_bb  = draw.textbbox((0, 0), brand_b, font=f_brand)
    sym_bb = draw.textbbox((0, 0), sym, font=f_sym)

    row_w = (ba_bb[2] - ba_bb[0]) + 32 + (sym_bb[2] - sym_bb[0]) + 32 + (bb_bb[2] - bb_bb[0])
    bx = cx - row_w // 2
    by = TM + 8

    letter_spaced(draw, bx, by, brand_a, f_brand, (*CREAM, 200), spacing=3)
    bx += (ba_bb[2] - ba_bb[0]) + 32
    draw.text((bx, by - 1), sym, font=f_sym, fill=(*GOLD, 240))
    bx += (sym_bb[2] - sym_bb[0]) + 32
    letter_spaced(draw, bx, by, brand_b, f_brand, (*CREAM, 200), spacing=3)

    y = by + (ba_bb[3] - ba_bb[1]) + 30

    # Full-width gold rule
    gold_rule(draw, LM, y, width=W - LM - RM, alpha=80)
    y += 38

    # Headline — centered
    f_head = sfont("cg_bold_italic", 72)
    for line in slide.get("headline", "").split("\n"):
        bb = draw.textbbox((0, 0), line, font=f_head)
        lw = bb[2] - bb[0]
        draw.text((cx - lw // 2, y), line, font=f_head, fill=(*CREAM, 255))
        y += bb[3] - bb[1] + 8
    y += 18

    # Ornament line centered
    y = dna_ornament(draw, cx - 190, y, 380, alpha=150) + 14

    # Body — centered
    f_body = font("mt_light", 17)
    for line in slide.get("body", "").split("\n"):
        bb = draw.textbbox((0, 0), line, font=f_body)
        lw = bb[2] - bb[0]
        draw.text((cx - lw // 2, y), line, font=f_body, fill=(*SILVER, 205))
        y += bb[3] - bb[1] + 8
    y += 32

    # Highlight stat — gold, centered, large
    highlight = slide.get("highlight", "")
    if highlight:
        f_hi = font("cg_bold", 52)
        bb = draw.textbbox((0, 0), highlight, font=f_hi)
        lw = bb[2] - bb[0]
        draw.text((cx - lw // 2, y), highlight, font=f_hi, fill=(*GOLD, 255))
        y += bb[3] - bb[1] + 32

    # Bottom rule
    gold_rule(draw, LM, y, width=W - LM - RM, alpha=55)
    y += 18

    # Badge centered
    badge = slide.get("badge", "")
    f_badge = font("mt_thin", 11)
    bbb = draw.textbbox((0, 0), badge, font=f_badge)
    bw = bbb[2] - bbb[0]
    letter_spaced(draw, cx - bw // 2, y, badge, f_badge, (*SILVER, 140), spacing=2)

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


def layout_location(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 3 — Location: aerial + headline + premium connectivity strip."""
    img = dna_gradient(img, cover_frac=0.56)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    y = TM

    # Label — rounded pill
    label = slide.get("label", "PRIME LOCATION")
    f_label = font("mt_semibold", 10)
    lb = draw.textbbox((0, 0), label, font=f_label)
    pill_w = lb[2] - lb[0] + 38
    pill_h = 30
    draw.rounded_rectangle([LM, y, LM + pill_w, y + pill_h],
                            radius=15, fill=(*GOLD, 22))
    draw.rounded_rectangle([LM, y, LM + pill_w, y + pill_h],
                            radius=15, outline=(*GOLD, 130), width=1)
    letter_spaced(draw, LM + 19, y + 9, label, f_label, (*GOLD, 225), spacing=3)
    y += pill_h + 22

    # Headline
    f_head = sfont("cg_bold_italic", 72)
    for line in slide.get("headline", "").split("\n"):
        draw.text((LM, y), line, font=f_head, fill=(*CREAM, 255))
        bb = draw.textbbox((0, 0), line, font=f_head)
        y += bb[3] - bb[1] + 5
    y += 18

    # Ornament rule
    y = dna_ornament(draw, LM, y, 390, alpha=170) + 18

    # Body
    f_body = font("mt_light", 18)
    for line in slide.get("body", "").split("\n"):
        draw.text((LM, y), line, font=f_body, fill=(*SILVER, 205))
        bb = draw.textbbox((0, 0), line, font=f_body)
        y += bb[3] - bb[1] + 7
    y += 16

    # Highlight distance
    draw.text((LM, y), slide.get("highlight", ""),
              font=font("cg_semibold", 32), fill=(*GOLD, 225))

    # ── Connectivity strip ──────────────────────────────────────────────────
    pills = slide.get("extra", {}).get("pills",
            ["Downtown · 15 min", "DIFC · 18 min",
             "Meydan · Adjacent", "Airport · 20 min"])

    strip_h = 96
    strip_y = H - BM - strip_h - 16
    strip_x = LM - 12
    strip_w = W - LM - RM + 24

    img2 = Image.alpha_composite(img, overlay)
    img2 = glass_panel(img2, strip_x, strip_y, strip_w, strip_h,
                       fill_alpha=58, border_alpha=90)

    overlay2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw2 = ImageDraw.Draw(overlay2)

    # Gold top border of strip
    draw2.rectangle([strip_x, strip_y, strip_x + strip_w, strip_y + 2],
                    fill=(*GOLD, 150))

    f_pill = font("mt_light", 14)
    n = len(pills)
    col_w = strip_w // n
    for i, pill in enumerate(pills):
        col_cx = strip_x + i * col_w + col_w // 2
        bb = draw2.textbbox((0, 0), pill, font=f_pill)
        pw, ph = bb[2] - bb[0], bb[3] - bb[1]
        draw2.text((col_cx - pw // 2, strip_y + (strip_h - ph) // 2),
                   pill, font=f_pill, fill=(*SILVER, 210))
        if i > 0:
            div_x = strip_x + i * col_w
            draw2.rectangle([div_x, strip_y + 22, div_x + 1, strip_y + strip_h - 22],
                            fill=(*GOLD, 55))

    dot_progress(draw2, slide["index"])
    return Image.alpha_composite(img2, overlay2)


def layout_lifestyle(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 4 — Lifestyle: right-anchored glass card, image breathes left."""
    img = dna_gradient(img, cover_frac=0.52)
    img = apply_side_gradient(img, from_left=False, cover_frac=0.66, peak_alpha=225)

    # Right glass card
    card_w = 456
    card_x = W - RM - card_w + 22
    card_y = TM + 8
    card_h = H - TM - BM - 76

    img = dna_panel(img, card_x, card_y, card_w, card_h)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    # Right gold vbar on card
    draw.rectangle([card_x + card_w - 4, card_y, card_x + card_w, card_y + card_h],
                   fill=(*GOLD, 200))

    dna_corner_marks(draw, card_x, card_y, card_w, card_h)

    tx = card_x + 38
    ty = card_y + 44

    # Label
    label = slide.get("label", "LIFESTYLE")
    f_label = font("mt_semibold", 10)
    letter_spaced(draw, tx, ty, label, f_label, (*GOLD, 195), spacing=3)
    ty += 28

    # Gold rule
    gold_rule(draw, tx, ty, width=card_w - 76, alpha=150)
    ty += 18

    # Headline
    f_head = sfont("cg_bold_italic", 60)
    for line in slide.get("headline", "").split("\n"):
        draw.text((tx, ty), line, font=f_head, fill=(*CREAM, 255))
        bb = draw.textbbox((0, 0), line, font=f_head)
        ty += bb[3] - bb[1] + 4
    ty += 14

    # Ornament line
    ty = dna_ornament(draw, tx, ty, card_w - 76, alpha=130) + 14

    # Body
    f_body = font("mt_light", 15)
    for line in slide.get("body", "").split("\n"):
        draw.text((tx, ty), line, font=f_body, fill=(*SILVER, 205))
        bb = draw.textbbox((0, 0), line, font=f_body)
        ty += bb[3] - bb[1] + 6
    ty += 20

    # Highlight
    f_hi = font("cg_semibold", 28)
    for line in slide.get("highlight", "").split("\n"):
        draw.text((tx, ty), line, font=f_hi, fill=(*GOLD, 225))
        bb = draw.textbbox((0, 0), line, font=f_hi)
        ty += bb[3] - bb[1] + 4
    ty += 20

    # Tags as gold pills
    tags = slide.get("extra", {}).get("tags", [])
    if tags:
        gold_rule(draw, tx, ty, width=card_w - 76, alpha=70)
        ty += 16
        f_tag = font("mt_light", 12)
        tag_x = tx
        for tag in tags:
            bb = draw.textbbox((0, 0), tag, font=f_tag)
            tw = bb[2] - bb[0]
            pw, ph = tw + 22, 26
            if tag_x + pw > card_x + card_w - 20:
                tag_x = tx
                ty += ph + 8
            draw.rounded_rectangle([tag_x, ty, tag_x + pw, ty + ph],
                                    radius=13, fill=(*GOLD, 18))
            draw.rounded_rectangle([tag_x, ty, tag_x + pw, ty + ph],
                                    radius=13, outline=(*GOLD, 115), width=1)
            draw.text((tag_x + 11, ty + (ph - (bb[3] - bb[1])) // 2),
                      tag, font=f_tag, fill=(*GOLD, 195))
            tag_x += pw + 10

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


def layout_amenities(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 5 — Amenities: background-visible grid with glass tiles."""
    img = dna_gradient(img, cover_frac=0.55)
    img = apply_side_gradient(img, from_left=True, cover_frac=0.50, peak_alpha=160)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    # Top accent bar
    draw.rectangle([0, TM - 12, W, TM - 10], fill=(*GOLD, 55))

    y = TM + 4

    # Headline
    f_head = sfont("cg_bold_italic", 66)
    for line in slide.get("headline", "Everything.\nIncluded.").split("\n"):
        draw.text((LM, y), line, font=f_head, fill=(*CREAM, 255))
        bb = draw.textbbox((0, 0), line, font=f_head)
        y += bb[3] - bb[1] + 3
    y += 10

    # Body subhead
    f_sub = font("mt_light", 16)
    for line in slide.get("body", "").split("\n"):
        draw.text((LM, y), line, font=f_sub, fill=(*SILVER, 185))
        bb = draw.textbbox((0, 0), line, font=f_sub)
        y += bb[3] - bb[1] + 5
    y += 14

    # Full-width gold rule
    draw.rectangle([LM, y, W - RM, y + 1], fill=(*GOLD, 140))
    y += 28

    # Amenities grid 2×3
    amenities = slide.get("extra", {}).get("amenities", [
        "Infinity Pool", "Clubhouse & Lounge",
        "Concierge 24/7", "Retail Boulevard",
        "Wellness Spa", "Sports Courts",
    ])

    symbols = ["◈", "◉", "◎", "◇", "◈", "◎"]
    cols = 2
    rows = math.ceil(len(amenities) / cols)
    gutter = 14
    cell_w = (W - LM - RM - gutter) // cols
    avail_h = H - y - BM - 30
    cell_h = min(280, (avail_h - gutter * (rows - 1)) // rows)

    for i, amenity in enumerate(amenities):
        row, col = divmod(i, cols)
        cx = LM + col * (cell_w + gutter)
        cy = y + row * (cell_h + gutter)

        img_tmp = Image.alpha_composite(img, overlay)
        img_tmp = dna_panel(img_tmp, cx, cy, cell_w, cell_h, fill_override=18)
        img = img_tmp
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        dna_corner_marks(draw, cx, cy, cell_w, cell_h)

        # Gold symbol top-left
        f_sym = font("cg_bold", 16)
        draw.text((cx + 16, cy + 14), symbols[i % len(symbols)],
                  font=f_sym, fill=(*GOLD, 150))

        # Amenity name centered
        f_am = font("mt_light", 17)
        bb = draw.textbbox((0, 0), amenity, font=f_am)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        draw.text((cx + (cell_w - tw) // 2, cy + (cell_h - th) // 2 + 6),
                  amenity, font=f_am, fill=(*CREAM, 215))

        # Bottom micro-rule
        draw.rectangle([cx + cell_w // 2 - 18, cy + cell_h - 9,
                        cx + cell_w // 2 + 18, cy + cell_h - 8],
                       fill=(*GOLD, 70))

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


def layout_stats(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 6 — Stats: background-visible + 2-column large-number tiles."""
    img = dna_gradient(img, cover_frac=0.55)
    img = apply_side_gradient(img, from_left=False, cover_frac=0.50, peak_alpha=160)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    # Top accent
    draw.rectangle([LM, TM - 16, W - RM, TM - 14], fill=(*GOLD, 70))

    cx = W // 2
    y = TM + 4

    # Headline centered
    f_head = sfont("cg_bold_italic", 64)
    for line in slide.get("headline", "The Numbers\nSpeak.").split("\n"):
        bb = draw.textbbox((0, 0), line, font=f_head)
        lw = bb[2] - bb[0]
        draw.text((cx - lw // 2, y), line, font=f_head, fill=(*CREAM, 255))
        y += bb[3] - bb[1] + 5
    y += 18

    y = dna_ornament(draw, cx - 200, y, 400, alpha=150) + 32

    # Stats — 2 columns
    stats = slide.get("extra", {}).get("stats", [
        {"value": "13,386", "label": "Total Residences"},
        {"value": "AED 1.6M", "label": "Starting Price"},
        {"value": "70/30", "label": "Payment Plan"},
        {"value": "RERA ✓", "label": "Registered & Trusted"},
    ])

    pad = 16
    col_w = (W - LM - RM - pad) // 2
    rows = math.ceil(len(stats) / 2)
    avail = H - y - BM - 42
    row_h = avail // rows

    for i, stat in enumerate(stats):
        row = i // 2
        col = i % 2
        sx = LM + col * (col_w + pad)
        sy = y + row * row_h
        tile_h = row_h - 12

        img2 = Image.alpha_composite(img, overlay)
        img2 = dna_panel(img2, sx, sy, col_w, tile_h, fill_override=18)
        img = img2
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        dna_corner_marks(draw, sx, sy, col_w, tile_h)

        # Value — large, centered vertically upper half
        is_price = "AED" in stat["value"]
        val_color = (*GOLD, 255) if is_price else (*CREAM, 255)
        val_size = 42 if len(stat["value"]) <= 9 else 32
        f_val = font("cg_bold", val_size)
        vbb = draw.textbbox((0, 0), stat["value"], font=f_val)
        vw, vh = vbb[2] - vbb[0], vbb[3] - vbb[1]
        vx = sx + (col_w - vw) // 2
        vy = sy + tile_h // 2 - vh - 6
        draw.text((vx, vy), stat["value"], font=f_val, fill=val_color)

        # Micro divider
        draw.rectangle([sx + col_w // 2 - 18, vy + vh + 7,
                        sx + col_w // 2 + 18, vy + vh + 8],
                       fill=(*GOLD, 90))

        # Label — thin, centered
        f_lab = font("mt_thin", 12)
        lbb = draw.textbbox((0, 0), stat["label"], font=f_lab)
        lw = lbb[2] - lbb[0]
        draw.text((sx + (col_w - lw) // 2, vy + vh + 12),
                  stat["label"], font=f_lab, fill=(*SILVER, 175))

    # Footer badge
    letter_spaced(draw, LM, H - BM + 14,
                  slide.get("badge", ""),
                  font("mt_thin", 11), (*SILVER, 125), spacing=2)

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


def layout_cta(img: Image.Image, slide: dict) -> Image.Image:
    """Slide 7 — CTA: center-bottom typographic block, tower fills top."""
    img = dna_gradient(img, cover_frac=0.64)
    img = dna_vignette(img)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    faint_index(draw, slide["index"])

    cx = W // 2

    # Fonts
    f_head    = font("cg_bold_italic", 86)
    f_body    = font("mt_thin", 18)
    f_cta     = font("mt_semibold", 12)
    f_contact = font("mt_thin", 13)

    # Measure block
    head_lines = slide.get("headline", "Your Address\nin History.").split("\n")
    head_bbs   = [draw.textbbox((0, 0), l, font=f_head) for l in head_lines]
    head_h     = sum(bb[3] - bb[1] + 10 for bb in head_bbs)

    body_lines = slide.get("body", "").split("\n")
    body_bbs   = [draw.textbbox((0, 0), l, font=f_body) for l in body_lines]
    body_h     = sum(bb[3] - bb[1] + 7 for bb in body_bbs)

    cta_text = slide.get("highlight", "REGISTER INTEREST TODAY")
    ctab = draw.textbbox((0, 0), cta_text, font=f_cta)
    btn_h = 62

    contact = slide.get("extra", {}).get("contact", "")
    contact_h = draw.textbbox((0, 0), "A", font=f_contact)[3] if contact else 0

    gap = 22
    orn_h = 20
    block_h = (orn_h + gap + head_h + gap + orn_h + gap +
               body_h + gap + btn_h + (gap + contact_h if contact else 0))

    zone_top = int(H * 0.46)
    zone_h   = H - BM - 52 - zone_top
    y = zone_top + max(0, (zone_h - block_h) // 2)

    # Top ornament
    y = dna_ornament(draw, cx - 210, y, 420, alpha=180) + gap

    # Headline — centered
    for line, bb in zip(head_lines, head_bbs):
        lw = bb[2] - bb[0]
        lh = bb[3] - bb[1]
        draw.text((cx - lw // 2, y), line, font=f_head, fill=(*CREAM, 255))
        y += lh + 10
    y += gap - 10

    # Bottom ornament
    y = dna_ornament(draw, cx - 210, y, 420, alpha=140) + gap

    # Body — centered
    for line, bb in zip(body_lines, body_bbs):
        lw = bb[2] - bb[0]
        draw.text((cx - lw // 2, y), line, font=f_body, fill=(*SILVER, 190))
        y += bb[3] - bb[1] + 7
    y += gap

    # CTA button — wide glass
    tw = ctab[2] - ctab[0]
    btn_w = max(tw + 110, 430)
    btn_x = cx - btn_w // 2

    img2 = Image.alpha_composite(img, overlay)
    img2 = dna_panel(img2, btn_x, y, btn_w, btn_h)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    dna_corner_marks(draw, btn_x, y, btn_w, btn_h)
    letter_spaced(draw,
                  btn_x + (btn_w - tw) // 2,
                  y + (btn_h - (ctab[3] - ctab[1])) // 2,
                  cta_text, f_cta, (*CREAM, 240), spacing=5)
    img = img2
    y += btn_h + gap

    # Contact
    if contact:
        cbb = draw.textbbox((0, 0), contact, font=f_contact)
        cw = cbb[2] - cbb[0]
        draw.text((cx - cw // 2, y), contact, font=f_contact, fill=(*SILVER, 140))

    # Footer badge
    badge = slide.get("badge", "")
    if badge:
        letter_spaced(draw, LM, H - BM + 14, badge,
                      font("mt_thin", 11), (*SILVER, 115), spacing=2)

    dot_progress(draw, slide["index"])
    return Image.alpha_composite(img, overlay)


# ── Layout router ──────────────────────────────────────────────────────────────

LAYOUTS = {
    "hook":      layout_hook,
    "context":   layout_context,
    "location":  layout_location,
    "lifestyle": layout_lifestyle,
    "amenities": layout_amenities,
    "stats":     layout_stats,
    "cta":       layout_cta,
}


# ── Compositor ─────────────────────────────────────────────────────────────────

def composite_slide(slide: dict) -> Image.Image:
    role   = slide.get("role", "hook")
    bg_src = slide.get("background_url", "")

    print(f"  [{slide['index']}/7] {role} — loading background...", flush=True)
    bg = load_bg(bg_src)

    print(f"  [{slide['index']}/7] {role} — compositing...", flush=True)
    layout_fn = LAYOUTS.get(role, layout_hook)
    result = layout_fn(bg, slide)

    final = Image.new("RGB", (W, H), BG)
    final.paste(result.convert("RGB"), (0, 0))
    return final


def run(slides_json_path: str,
        output_dir: str = "./carousel_output",
        palette_name: str | None = None) -> list[str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    with open(slides_json_path, "r") as f:
        slides = json.load(f)

    # Apply random palette + design DNA (UNIQUE every run — never same twice)
    chosen_palette, chosen_dna = apply_palette(name=palette_name)

    print(f"\n🎨 Real Estate Compositor v4.0 — {len(slides)} slides → {out.resolve()}")
    print(f"🎨 Palette : {chosen_palette}")
    print(f"🧬 DNA     : {chosen_dna}")
    print(f"   ↳ panel={_PANEL_STYLE}  ornament={_ORNAMENT_STYLE}  badge={_BADGE_STYLE}")
    print(f"   ↳ gradient={_GRADIENT_DIR}  hook={_HOOK_ALIGN}  font={_FONT_WEIGHT}")
    print(f"   ↳ vignette={_USE_VIGNETTE}  corners={_USE_CORNER_MARKS}  mood={_IMAGE_MOOD}\n")

    # Pre-flight: warn on possible baked-in text (warning only, never blocks)
    check_backgrounds(slides)

    paths = []
    for slide in slides:
        img   = composite_slide(slide)
        fname = f"slide_{slide['index']:02d}_{slide['role']}.jpg"
        fpath = out / fname
        img.save(str(fpath), "JPEG", quality=95, optimize=True)
        paths.append(str(fpath))
        print(f"  ✓ Saved: {fpath}\n")

    print(f"\n✅ Done — {len(paths)} slides saved to {out.resolve()}")
    print(f"   Palette: {chosen_palette}  |  DNA: {chosen_dna}")
    print("   Upload all JPGs in order: LinkedIn → New Post → Photo → select all\n")
    return paths, chosen_palette, chosen_dna


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    json_path = sys.argv[1]
    out_dir   = sys.argv[2] if len(sys.argv) > 2 else "./carousel_output"
    # Optional: python3.11 real_estate_compositor.py slides.json out/ --palette deep_navy
    forced_palette = None
    for i, arg in enumerate(sys.argv):
        if arg == "--palette" and i + 1 < len(sys.argv):
            forced_palette = sys.argv[i + 1]
    run(json_path, out_dir, palette_name=forced_palette)
