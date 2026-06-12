"""
Premium editorial carousel generator — multi-school design system.
Each carousel randomly picks a design school inspired by world-class studios:
  1. Editorial Noir (Schbang/Publicis) — Didot, black bg, magazine spreads
  2. Swiss International (Müller-Brockmann) — Helvetica, white bg, strict grid
  3. Vibrant Indian (Pentagram Mumbai) — Bold saturated colors, geometric patterns
  4. Neo Tokyo (Kenya Hara / Neville Brody) — Dark bg, neon accents, DIN Condensed
  5. California Modern (Apple/Stripe) — Warm gradients, SF Pro, airy whitespace
  6. Italian Luxury (Armani/Bottega) — Bodoni, cream/gold, sumptuous spacing
No two consecutive carousels use the same school.
"""
import os
import io
import urllib.parse
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageOps, ImageChops

_DATA_DIR = os.getenv("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(_DATA_DIR, "carousels")
os.makedirs(OUTPUT_DIR, exist_ok=True)

W, H = 1080, 1080

# === GRID ===
M = 72                       # outer margin
COL = (W - 2 * M) / 12       # 12-col grid
def col(n): return int(M + COL * n)
def cw(n): return int(COL * n)

# === BRAND PALETTE (mutable globals — overridden by set_brand) ===
INK     = (0, 0, 0)
BONE    = (255, 255, 255)
PAPER   = (245, 245, 245)
CHAR    = (220, 220, 220)
MID     = (140, 140, 145)
LINE    = (70, 70, 75)
ACCENT  = (220, 60, 40)
DUO_HI  = (255, 255, 255)
DUO_LO  = (0, 0, 0)
BRAND_LABEL  = "INFLUNEXUS"
BRAND_FOOTER = "INFLUNEXUS.COM   ·   ROHIT KUMAR"
BRAND_TAGLINE = "THE AUTOPILOT ISSUE"
USE_BRAND_ASSETS = True  # toggles Influnexus star-lattice + wordmark

import random as _random

# Each brand has multiple palette variants. One is picked at random per run
# so the feed never looks monotone. Each variant defines only the colors;
# labels/assets stay constant per brand.
BRAND_THEMES = {
    "influnexus": {
        "BRAND_LABEL": "INFLUNEXUS",
        "BRAND_FOOTER": "INFLUNEXUS.COM   ·   ROHIT KUMAR",
        "BRAND_TAGLINE": "THE AUTOPILOT ISSUE",
        "USE_BRAND_ASSETS": True,
        "variants": [
            # Signature — black + vermillion
            {"INK": (0, 0, 0), "BONE": (255, 255, 255), "ACCENT": (220, 60, 40)},
            # Ink noir — graphite + electric crimson
            {"INK": (18, 18, 22), "BONE": (240, 238, 232), "ACCENT": (232, 40, 60)},
            # Carbon burn — near-black + burnt orange
            {"INK": (8, 8, 10), "BONE": (245, 243, 238), "ACCENT": (232, 88, 36)},
            # Obsidian violet — deep plum + hot magenta
            {"INK": (14, 10, 22), "BONE": (244, 238, 248), "ACCENT": (230, 60, 140)},
            # Midnight teal + neon coral
            {"INK": (6, 22, 32), "BONE": (240, 246, 244), "ACCENT": (255, 92, 84)},
            # Deep navy + electric cyan
            {"INK": (8, 14, 36), "BONE": (238, 244, 252), "ACCENT": (40, 200, 230)},
            # Charcoal + chartreuse
            {"INK": (20, 22, 18), "BONE": (244, 244, 236), "ACCENT": (210, 230, 60)},
            # Espresso + tangerine
            {"INK": (28, 16, 10), "BONE": (248, 240, 228), "ACCENT": (250, 130, 30)},
            # Deep forest + gold
            {"INK": (10, 28, 22), "BONE": (244, 240, 228), "ACCENT": (220, 170, 40)},
            # Slate + ice blue
            {"INK": (22, 26, 34), "BONE": (236, 242, 248), "ACCENT": (110, 180, 240)},
            # Midnight + electric yellow
            {"INK": (10, 18, 54), "BONE": (255, 255, 255), "ACCENT": (255, 214, 10)},
            # Forest + acid lime
            {"INK": (14, 42, 34), "BONE": (245, 248, 240), "ACCENT": (200, 255, 64)},
            # Clay red + cream + cobalt
            {"INK": (178, 54, 40), "BONE": (252, 244, 230), "ACCENT": (30, 64, 180)},
            # Cobalt + hot coral
            {"INK": (22, 40, 120), "BONE": (250, 248, 244), "ACCENT": (255, 90, 84)},
            # Plum + peach
            {"INK": (60, 18, 54), "BONE": (252, 240, 232), "ACCENT": (255, 160, 110)},
            # Deep teal + saffron
            {"INK": (8, 60, 70), "BONE": (250, 246, 236), "ACCENT": (255, 170, 30)},
            # Brick + sky
            {"INK": (140, 44, 36), "BONE": (244, 246, 248), "ACCENT": (90, 180, 220)},
            # Olive + magenta
            {"INK": (60, 70, 30), "BONE": (248, 246, 232), "ACCENT": (220, 50, 130)},
            # Ultramarine + lemon
            {"INK": (20, 30, 160), "BONE": (252, 250, 244), "ACCENT": (255, 230, 50)},
            # Burgundy + mint
            {"INK": (90, 20, 40), "BONE": (244, 248, 240), "ACCENT": (120, 230, 180)},
        ],
    },
}

# Persistent no-repeat history — remembers the last several variants picked across runs
# so consecutive carousels never reuse a recent palette.
_VARIANT_HISTORY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".variant_history.json")

def _load_variant_history():
    try:
        import json
        with open(_VARIANT_HISTORY_PATH) as f:
            return json.load(f)
    except Exception:
        return {}

def _save_variant_history(hist):
    try:
        import json
        with open(_VARIANT_HISTORY_PATH, "w") as f:
            json.dump(hist, f)
    except Exception:
        pass

def set_brand(key: str, variant_index: int = None):
    """Switch active brand theme; pick a fresh palette variant unused in the recent history."""
    global INK, BONE, PAPER, CHAR, MID, LINE, ACCENT, DUO_HI, DUO_LO
    global BRAND_LABEL, BRAND_FOOTER, BRAND_TAGLINE, USE_BRAND_ASSETS
    t = BRAND_THEMES.get(key, BRAND_THEMES["influnexus"])
    variants = t["variants"]
    hist = _load_variant_history()
    recent = hist.get(key, [])
    if variant_index is None:
        # Block the most recent N picks (leave at least 2 fresh choices available)
        block = min(len(recent), max(0, len(variants) - 2))
        blocked = set(recent[-block:]) if block else set()
        choices = [i for i in range(len(variants)) if i not in blocked] or list(range(len(variants)))
        variant_index = _random.choice(choices)
    recent.append(variant_index)
    hist[key] = recent[-12:]  # keep a rolling window of last 12 picks
    _save_variant_history(hist)
    v = variants[variant_index % len(variants)]
    INK = v["INK"]
    BONE = v["BONE"]
    ACCENT = v["ACCENT"]
    # Derive the rest from INK/BONE so every variant stays coherent
    def _mix(a, b, t):
        return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    PAPER = _mix(INK, BONE, 0.06)
    CHAR = _mix(INK, BONE, 0.86)
    MID = _mix(INK, BONE, 0.55)
    LINE = _mix(INK, BONE, 0.28)
    DUO_HI = BONE
    DUO_LO = INK
    BRAND_LABEL = t["BRAND_LABEL"]
    BRAND_FOOTER = t["BRAND_FOOTER"]
    BRAND_TAGLINE = t["BRAND_TAGLINE"]
    USE_BRAND_ASSETS = t["USE_BRAND_ASSETS"]
    return variant_index

BRAND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brand")
PATTERN_PATH = os.path.join(BRAND_DIR, "pattern_tile.png")
WORDMARK_PATH = os.path.join(BRAND_DIR, "influnexus_wordmark.png")

def _load_pattern():
    try:
        return Image.open(PATTERN_PATH).convert("RGBA")
    except Exception:
        return None

def _load_wordmark():
    try:
        return Image.open(WORDMARK_PATH).convert("RGBA")
    except Exception:
        return None

_PATTERN = _load_pattern()
_WORDMARK = _load_wordmark()

def tile_pattern(img, opacity=0.18):
    """Tile the star-lattice pattern over an image as a subtle overlay."""
    if _PATTERN is None or not USE_BRAND_ASSETS:
        return img
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    pw, ph = _PATTERN.size
    for x in range(0, base.size[0], pw):
        for y in range(0, base.size[1], ph):
            layer.alpha_composite(_PATTERN, (x, y))
    # Apply opacity
    alpha = layer.split()[3]
    alpha = alpha.point(lambda p: int(p * opacity))
    layer.putalpha(alpha)
    base.alpha_composite(layer)
    return base.convert("RGB")

def paste_wordmark(img, x, y, width=220, color=(255, 255, 255)):
    """Paste the Influnexus wordmark at given position."""
    if _WORDMARK is None or not USE_BRAND_ASSETS:
        return img
    wm = _WORDMARK.copy()
    ratio = width / wm.size[0]
    wm = wm.resize((width, int(wm.size[1] * ratio)), Image.LANCZOS)
    # Recolor if needed (wordmark is white by default)
    if color != (255, 255, 255):
        r, g, b, a = wm.split()
        rgb = Image.new("RGB", wm.size, color)
        wm = Image.merge("RGBA", (*rgb.split(), a))
    base = img.convert("RGBA")
    base.alpha_composite(wm, (x, y))
    return base.convert("RGB")

WHITE = (255, 255, 255)


# === FONTS ===
FONT_PATHS = {
    "display":      ["/System/Library/Fonts/Supplemental/Didot.ttc"],
    "display_alt":  ["/System/Library/Fonts/NewYork.ttf"],
    "serif":        ["/System/Library/Fonts/Supplemental/Baskerville.ttc"],
    "serif_italic": ["/System/Library/Fonts/Supplemental/Baskerville.ttc"],
    "sans":         ["/System/Library/Fonts/Supplemental/Futura.ttc"],
    "sans_alt":     ["/System/Library/Fonts/HelveticaNeue.ttc"],
}


def F(family: str, size: int, index: int = 0):
    for p in FONT_PATHS.get(family, FONT_PATHS["sans"]):
        try:
            return ImageFont.truetype(p, int(size), index=index)
        except Exception:
            try:
                return ImageFont.truetype(p, int(size))
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=int(size))
    except Exception:
        return ImageFont.load_default()


def tw(d, t, f):
    try:
        return int(d.textlength(t, font=f))
    except Exception:
        return d.textbbox((0, 0), t, font=f)[2]


def th(f):
    return int(getattr(f, "size", 24))


def wrap(d, text, f, mw):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if tw(d, t, f) <= mw:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [text]


# === TRACKED (LETTER-SPACED) TEXT — for eyebrow labels ===
def tracked(d, x, y, text, f, fill, tracking=4):
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += tw(d, ch, f) + tracking
    return x


def tracked_w(d, text, f, tracking=4):
    return sum(tw(d, c, f) + tracking for c in text) - tracking


# === IMAGE PIPELINE ===
def _apply_cinematic_grade(img: Image.Image, w: int, h: int) -> Image.Image:
    """Shared post-processing: unsharp, contrast, vignette, grain."""
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=160, threshold=2))
    img = ImageEnhance.Contrast(img).enhance(1.18)
    img = ImageEnhance.Color(img).enhance(1.08)
    img = ImageEnhance.Brightness(img).enhance(0.96)
    # Editorial radial vignette
    vig = Image.new("L", (w, h), 0)
    vd  = ImageDraw.Draw(vig)
    steps = 40
    max_shrink = min(w, h) // 3
    for i in range(steps):
        a = int(255 * (i / steps) ** 1.4)
        s = int(max_shrink * (1 - i / steps))
        vd.ellipse([s, s, w - s, h - s], fill=a)
    vig  = vig.filter(ImageFilter.GaussianBlur(120))
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    img  = Image.composite(img, dark, vig)
    # Film grain
    import random as _r
    grain = Image.new("L", (w // 2, h // 2))
    gpx   = grain.load()
    for gy in range(h // 2):
        for gx in range(w // 2):
            gpx[gx, gy] = 128 + _r.randint(-12, 12)
    grain = grain.resize((w, h), Image.BILINEAR)
    img   = Image.blend(img, Image.merge("RGB", (grain, grain, grain)), 0.06)
    return img


def _gradient_bg(w: int, h: int, seed: int = 1) -> Image.Image:
    """High-quality editorial gradient fallback — never fails, looks premium."""
    import random as _r
    _r.seed(seed)
    palettes = [
        [(8, 8, 18), (28, 14, 42)],        # deep noir purple
        [(12, 8, 8), (38, 18, 12)],         # dark mocha
        [(6, 12, 18), (14, 32, 48)],        # midnight blue
        [(18, 10, 6), (42, 24, 8)],         # burnt amber
        [(8, 16, 12), (16, 36, 24)],        # dark forest
    ]
    lo, hi = _r.choice(palettes)
    img = Image.new("RGB", (w, h))
    px  = img.load()
    for y in range(h):
        t = y / (h - 1)
        r = int(lo[0] + (hi[0] - lo[0]) * t)
        g = int(lo[1] + (hi[1] - lo[1]) * t)
        b = int(lo[2] + (hi[2] - lo[2]) * t)
        for x in range(w):
            px[x, y] = (r, g, b)
    return img


def fetch_bg(prompt: str, seed: int = 1, w: int = W, h: int = H) -> Image.Image:
    """
    Fetch editorial background image.
    Cascade: Higgsfield AI (free nano-banana) → Unsplash → Picsum → gradient fallback.
    Pollinations removed — started charging (402).
    Set CAROUSEL_HF=0 in .env to skip Higgsfield for this generator.
    """
    import hashlib

    # 0. Higgsfield AI (nano-banana free → pro-2 fallback, browser automation)
    if os.getenv("CAROUSEL_HF", "1") != "0":
        try:
            from higgsfield_bg import generate_bg_higgsfield
            path, model, _cr = generate_bg_higgsfield(prompt, "aitech", seed)
            if path is not None:
                img = Image.open(path).convert("RGB")
                if img.size != (w, h):
                    img = ImageOps.fit(img, (w, h), Image.LANCZOS)
                print(f"[Carousel] BG: Higgsfield/{model} ✓")
                return _apply_cinematic_grade(img, w, h)
        except Exception as e:
            print(f"[Carousel] Higgsfield failed: {e}")

    # Extract 2-3 keywords from prompt for Unsplash search
    keywords = " ".join(prompt.split()[:6])
    safe_kw  = urllib.parse.quote(keywords)

    # 1. Unsplash Source (free, no API key, returns random matching photo)
    unsplash_url = (
        f"https://source.unsplash.com/{w}x{h}/?{safe_kw}"
        f"&sig={seed}"
    )
    try:
        r = requests.get(unsplash_url, timeout=20, allow_redirects=True)
        if r.status_code == 200 and len(r.content) > 10_000:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            if img.size != (w, h):
                img = img.resize((w, h), Image.LANCZOS)
            print(f"[Carousel] BG: Unsplash ✓")
            return _apply_cinematic_grade(img, w, h)
    except Exception as e:
        print(f"[Carousel] Unsplash failed: {e}")

    # 2. Picsum (free random photo, seeded)
    picsum_seed = int(hashlib.md5(prompt.encode()).hexdigest()[:8], 16) % 1000 + seed
    picsum_url  = f"https://picsum.photos/seed/{picsum_seed}/{w}/{h}"
    try:
        r = requests.get(picsum_url, timeout=20, allow_redirects=True)
        if r.status_code == 200 and len(r.content) > 10_000:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            if img.size != (w, h):
                img = img.resize((w, h), Image.LANCZOS)
            print(f"[Carousel] BG: Picsum ✓")
            return _apply_cinematic_grade(img, w, h)
    except Exception as e:
        print(f"[Carousel] Picsum failed: {e}")

    # 3. Gradient fallback — always works
    print(f"[Carousel] BG: gradient fallback")
    return _apply_cinematic_grade(_gradient_bg(w, h, seed), w, h)


def duotone(img: Image.Image, lo=DUO_LO, hi=DUO_HI) -> Image.Image:
    """Convert to high-end duotone."""
    g = ImageOps.grayscale(img)
    g = ImageOps.autocontrast(g, cutoff=2)
    # Build gradient LUT
    lut = []
    for i in range(256):
        t = i / 255
        r = int(lo[0] + (hi[0] - lo[0]) * t)
        gn = int(lo[1] + (hi[1] - lo[1]) * t)
        b = int(lo[2] + (hi[2] - lo[2]) * t)
        lut += [r, gn, b]
    out = Image.new("RGB", g.size)
    out.putdata([(lut[v * 3], lut[v * 3 + 1], lut[v * 3 + 2]) for v in g.getdata()])
    return out


def add_grain(img: Image.Image, intensity: int = 5) -> Image.Image:
    if intensity <= 0:
        return img
    noise = Image.effect_noise(img.size, intensity * 6).convert("L")
    noise_rgb = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(img.convert("RGB"), noise_rgb, intensity / 220)


# === GRID HELPERS ===
def draw_corner_marks(d, color=LINE):
    L = 14
    # top-left
    d.line([(M, M - 8), (M, M + L)], fill=color, width=1)
    d.line([(M - 8, M), (M + L, M)], fill=color, width=1)
    # top-right
    d.line([(W - M, M - 8), (W - M, M + L)], fill=color, width=1)
    d.line([(W - M + 8, M), (W - M - L, M)], fill=color, width=1)
    # bot-left
    d.line([(M, H - M + 8), (M, H - M - L)], fill=color, width=1)
    d.line([(M - 8, H - M), (M + L, H - M)], fill=color, width=1)
    # bot-right
    d.line([(W - M, H - M + 8), (W - M, H - M - L)], fill=color, width=1)
    d.line([(W - M + 8, H - M), (W - M - L, H - M)], fill=color, width=1)


def header_eyebrow(d, label_left=None, label_right="VOL. 01 / 2026", color=None):
    if label_left is None: label_left = BRAND_LABEL
    if color is None: color = BONE
    f = F("sans", 18)
    tracked(d, M, M - 36, label_left, f, color, tracking=4)
    rw = tracked_w(d, label_right, f, tracking=4)
    tracked(d, W - M - rw, M - 36, label_right, f, color, tracking=4)
    d.line([(M, M - 8), (W - M, M - 8)], fill=color, width=1)


def footer_bar(d, n=None, tot=None, color=None):
    if color is None: color = BONE
    f = F("sans", 16)
    d.line([(M, H - M + 8), (W - M, H - M + 8)], fill=color, width=1)
    tracked(d, M, H - M + 18, BRAND_FOOTER, f, color, tracking=3)
    if n is not None and tot is not None:
        right = f"{n:02d} / {tot:02d}"
        rw = tracked_w(d, right, f, tracking=3)
        tracked(d, W - M - rw, H - M + 18, right, f, color, tracking=3)


# === SLIDES ===
def slide_cover(sl: dict, topic: str, idx: int) -> Image.Image:
    """Full-bleed black cover with star-lattice pattern, oversized Didot title."""
    photo = fetch_bg(
        f"editorial fashion magazine cover photograph, pitch black background, "
        f"abstract conceptual still life about {topic}, single dramatic subject, "
        f"single-source hard lighting, crushed deep shadows, extreme contrast, "
        f"premium 35mm film grain, art direction by Schbang Publicis Wieden+Kennedy, "
        f"negative space on bottom, one vermillion red accent element",
        seed=idx * 31 + 11,
    )
    # Duotone pure black -> white
    img = duotone(photo, lo=INK, hi=BONE)
    # Darken heavily to push subject into brand black
    img = ImageEnhance.Brightness(img).enhance(0.45)
    img = ImageEnhance.Contrast(img).enhance(1.25)
    # Apply Influnexus star-lattice pattern overlay
    img = tile_pattern(img, opacity=0.22)
    img = add_grain(img, 4)
    d = ImageDraw.Draw(img)

    # Subtle dark wash bottom for legibility
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(H // 2, H):
        a = int(((y - H // 2) / (H // 2)) ** 1.6 * 200)
        od.rectangle([0, y, W, y + 1], fill=(0, 0, 0, a))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)

    # Top eyebrow row
    f_eb = F("sans", 16)
    tracked(d, M, M, f"{BRAND_LABEL}  ·  EST. 2024", f_eb, BONE, tracking=4)
    right_lbl = "VOL. 01  ·  ISSUE Nº 1"
    rw = tracked_w(d, right_lbl, f_eb, tracking=4)
    tracked(d, W - M - rw, M, right_lbl, f_eb, BONE, tracking=4)
    d.line([(M, M + 26), (W - M, M + 26)], fill=BONE, width=1)

    # Vertical issue marker (right edge)
    issue = Image.new("RGBA", (300, 40), (0, 0, 0, 0))
    id_ = ImageDraw.Draw(issue)
    tracked(id_, 0, 0, f"Nº {idx:02d}  ·  {BRAND_TAGLINE}", F("sans", 16), BONE, tracking=4)
    issue = issue.rotate(90, expand=True)
    img.paste(issue, (W - M + 10, M + 50), issue)

    # Big section label
    f_sec = F("sans", 20)
    tracked(d, M, H - 460, "FEATURE  /  ESSAY", f_sec, ACCENT, tracking=5)
    d.line([(M, H - 430), (M + 80, H - 430)], fill=ACCENT, width=2)

    # Massive Didot title
    title = sl.get("title", topic)
    sizes = [148, 124, 104, 88, 76]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, W - 2 * M - 20)
        if len(lines) <= 4:
            break
    line_h = int(tf.size * 0.92)
    total = len(lines) * line_h
    y = H - M - 200 - total
    for line in lines:
        d.text((M, y), line, font=tf, fill=BONE)
        y += line_h

    # Italic deck (subtitle)
    sub = sl.get("subtitle", "")
    if sub:
        sf = F("serif", 30)
        y += 18
        d.line([(M, y), (M + 60, y)], fill=ACCENT, width=2)
        y += 14
        for sl_line in wrap(d, sub, sf, W - 2 * M - 240)[:2]:
            d.text((M, y), sl_line, font=sf, fill=BONE)
            y += 38

    # Bottom credit row
    f_cr = F("sans", 16)
    tracked(d, M, H - M, "WORDS  ·  ROHIT KUMAR", f_cr, BONE, tracking=4)
    right = "SWIPE  →"
    rw = tracked_w(d, right, f_cr, tracking=4)
    tracked(d, W - M - rw, H - M, right, f_cr, ACCENT, tracking=4)
    d.line([(M, H - M - 8), (W - M, H - M - 8)], fill=BONE, width=1)
    # Influnexus wordmark lockup (bottom center, subtle)
    img = paste_wordmark(img, (W - 180) // 2, H - M + 22, width=180)
    return img


def slide_split_photo(sl: dict, topic: str, n: int, tot: int, idx: int) -> Image.Image:
    """Left half: high-contrast duotone photo with editorial overlay. Right half: serif text on pure black."""
    photo = fetch_bg(
        f"editorial fine art photograph, conceptual still life about {sl.get('title','')}, "
        f"single object, dramatic side lighting, crushed shadow, premium 35mm film, "
        f"shallow depth of field, one vermillion red accent, magazine art direction, "
        f"pure black background, composed for vertical half-frame",
        seed=idx * 17 + n * 7,
        w=540, h=1080,
    )
    photo = duotone(photo, lo=INK, hi=BONE)
    photo = ImageEnhance.Brightness(photo).enhance(0.72)
    photo = ImageEnhance.Contrast(photo).enhance(1.25)
    photo = add_grain(photo, 5)

    img = Image.new("RGB", (W, H), INK)
    img.paste(photo, (0, 0))
    # Star-lattice on the right (text) side only
    right_panel = Image.new("RGB", (W - 540, H), INK)
    right_panel = tile_pattern(right_panel, opacity=0.12)
    img.paste(right_panel, (540, 0))
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)

    # Hairline divider
    d.line([(540, 0), (540, H)], fill=BONE, width=1)

    # === LEFT SIDE EDITORIAL OVERLAY (fills the photo panel with content) ===
    lx = M
    lw_max = 540 - M * 2
    # Top eyebrow on the photo
    f_le = F("sans", 15)
    tracked(d, lx, M, f"{BRAND_LABEL}  ·  FIG. {n:02d}", f_le, BONE, tracking=4)
    tracked(d, lx, M + 22, "ARCHIVE  ·  PLATE", f_le, ACCENT, tracking=4)
    d.line([(lx, M + 46), (540 - M, M + 46)], fill=BONE, width=1)

    # Huge outlined chapter numeral in the lower portion of the photo — always visible
    f_huge = F("display", 260)
    num_txt = f"{n:02d}"
    # Shadow block behind the numeral for legibility
    try:
        tw = d.textlength(num_txt, font=f_huge)
    except Exception:
        tw = len(num_txt) * 120
    nx = lx
    ny = H - M - 340
    # Subtle dark scrim under the numeral so it reads against any photo
    scrim = Image.new("RGBA", (540, 360), (*INK, 170))
    img.paste(scrim, (0, ny - 30), scrim)
    d = ImageDraw.Draw(img)
    d.text((nx, ny - 60), num_txt, font=f_huge, fill=BONE)
    # Accent underline
    d.line([(lx, ny + 220), (lx + 110, ny + 220)], fill=ACCENT, width=4)
    # Caption under the numeral — echoes chapter/section
    tracked(d, lx, ny + 238, f"CHAPTER Nº {n:02d}  /  {tot:02d}", F("sans", 16), BONE, tracking=5)
    # Pull-quote excerpt from first bullet (italic serif) — fills visual space
    first_bullet = (sl.get("bullets") or [""])[0]
    if first_bullet:
        qf = F("serif", 22, index=2)
        qlines = wrap(d, f"\u201c{first_bullet}.\u201d", qf, lw_max)[:3]
        qy = ny + 268
        for ql in qlines:
            d.text((lx, qy), ql, font=qf, fill=CHAR)
            qy += 28
    # Bottom masthead on left panel
    d.line([(lx, H - M - 26), (540 - M, H - M - 26)], fill=BONE, width=1)
    tracked(d, lx, H - M - 14, "INFLUNEXUS.COM", F("sans", 13), BONE, tracking=4)

    # === RIGHT SIDE (text) ===
    rx = 540 + 56
    rw_max = W - rx - M

    # Eyebrow
    f_eb = F("sans", 16)
    tracked(d, rx, M, f"Nº {n:02d}", f_eb, ACCENT, tracking=5)
    right_lbl = f"{BRAND_LABEL} / {n:02d}.{tot:02d}"
    rrw = tracked_w(d, right_lbl, f_eb, tracking=5)
    tracked(d, W - M - rrw, M, right_lbl, f_eb, BONE, tracking=5)
    d.line([(rx, M + 26), (W - M, M + 26)], fill=BONE, width=1)

    # Section
    f_sec = F("sans", 14)
    tracked(d, rx, M + 58, "CHAPTER  ·  INSIGHT", f_sec, BONE, tracking=4)

    # Headline (Didot)
    title = sl.get("title", "")
    sizes = [80, 68, 58, 48, 42]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, rw_max)
        if len(lines) <= 4:
            break
    line_h = int(tf.size * 0.94)
    y = M + 110
    for line in lines:
        d.text((rx, y), line, font=tf, fill=BONE)
        y += line_h

    # Vermillion rule
    d.line([(rx, y + 22), (rx + 72, y + 22)], fill=ACCENT, width=3)
    y += 50

    # Italic Baskerville body bullets
    bullets = sl.get("bullets", [])
    bf = F("serif", 24, index=2)  # italic index for Baskerville
    nf = F("sans", 16)
    for i, b in enumerate(bullets[:4]):
        # Numbered marker
        marker = f"{i+1:02d}"
        d.text((rx, y + 4), marker, font=nf, fill=ACCENT)
        for bl in wrap(d, b, bf, rw_max - 56):
            d.text((rx + 50, y), bl, font=bf, fill=CHAR)
            y += 32
        y += 14

    # Footer
    f_cr = F("sans", 14)
    d.line([(rx, H - M - 26), (W - M, H - M - 26)], fill=BONE, width=1)
    tracked(d, rx, H - M - 14, BRAND_LABEL, f_cr, BONE, tracking=4)
    right = f"{n:02d} / {tot:02d}"
    rrw = tracked_w(d, right, f_cr, tracking=4)
    tracked(d, W - M - rrw, H - M - 14, right, f_cr, ACCENT, tracking=4)

    return img


def slide_text(sl: dict, n: int, tot: int) -> Image.Image:
    """Black background, all-typographic editorial spread with oversized number."""
    img = Image.new("RGB", (W, H), INK)
    img = tile_pattern(img, opacity=0.14)
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)

    # Header
    header_eyebrow(d)

    # Massive ghosted numeral (background)
    nf = F("display", 720)
    num = f"{n:02d}"
    nw = tw(d, num, nf)
    # Slightly off-grid
    nx = W - M - nw + 30
    ny = -120
    d.text((nx, ny), num, font=nf, fill=(24, 24, 28))

    # Section label
    f_sec = F("sans", 16)
    tracked(d, M, M + 24, f"CHAPTER  Nº {n:02d}", f_sec, ACCENT, tracking=5)
    d.line([(M, M + 52), (M + 60, M + 52)], fill=ACCENT, width=2)

    # Headline
    title = sl.get("title", "")
    sizes = [124, 104, 88, 76, 64]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, W - 2 * M)
        if len(lines) <= 3:
            break
    line_h = int(tf.size * 0.92)
    y = M + 110
    for line in lines:
        d.text((M, y), line, font=tf, fill=BONE)
        y += line_h

    # Vermillion rule
    d.line([(M, y + 28), (M + 96, y + 28)], fill=ACCENT, width=3)
    y += 64

    # Italic Baskerville bullets — fill remaining canvas
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 40
        gap = 20
        avail = footer_y - y
        per_h = max(100, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 38 if per_h >= 170 else 34 if per_h >= 140 else 30
        bf = F("serif", bf_size, index=2)
        nfm = F("sans", 20)
        for i, b in enumerate(bullets):
            marker = f"{i+1:02d}"
            blines = wrap(d, b, bf, W - 2 * M - 100)
            lh = int(bf_size * 1.3)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((M, ty + 4), marker, font=nfm, fill=ACCENT)
            for bl in blines:
                d.text((M + 84, ty), bl, font=bf, fill=CHAR)
                ty += lh
            y += per_h + gap

    footer_bar(d, n, tot)
    img = paste_wordmark(img, (W - 140) // 2, H - M + 32, width=140)
    return img


def slide_pull_quote(sl: dict, n: int, tot: int) -> Image.Image:
    """Centered pull-quote slide — pure editorial restraint."""
    img = Image.new("RGB", (W, H), INK)
    img = tile_pattern(img, opacity=0.14)
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)

    header_eyebrow(d)

    # Giant vermillion quotation mark
    qf = F("display", 360)
    d.text((M - 20, M + 20), "\u201C", font=qf, fill=ACCENT)

    # Main quote — Didot italic-ish (use display)
    title = sl.get("title", "")
    quote_text = title
    bullets = sl.get("bullets", [])
    if bullets:
        quote_text = bullets[0]

    sizes = [88, 72, 60, 52, 44]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, quote_text, tf, W - 2 * M - 60)
        if len(lines) <= 5:
            break
    line_h = int(tf.size * 1.05)
    total = len(lines) * line_h
    y = (H - total) // 2 - 20
    for line in lines:
        d.text((M + 30, y), line, font=tf, fill=BONE)
        y += line_h

    # Attribution
    d.line([(M + 30, y + 36), (M + 130, y + 36)], fill=ACCENT, width=2)
    af = F("sans", 16)
    tracked(d, M + 30, y + 52, f"ROHIT KUMAR  ·  {BRAND_LABEL}", af, BONE, tracking=4)

    footer_bar(d, n, tot)
    img = paste_wordmark(img, (W - 140) // 2, H - M + 32, width=140)
    return img


def slide_index(sl: dict, n: int, tot: int) -> Image.Image:
    """Index/contents-style slide for bullets — magazine TOC look."""
    img = Image.new("RGB", (W, H), INK)
    img = tile_pattern(img, opacity=0.14)
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)
    header_eyebrow(d)

    # Section
    f_sec = F("sans", 16)
    tracked(d, M, M + 24, f"CHAPTER  Nº {n:02d}  ·  CONTENTS", f_sec, ACCENT, tracking=5)
    d.line([(M, M + 52), (M + 60, M + 52)], fill=ACCENT, width=2)

    # Headline
    title = sl.get("title", "")
    sizes = [104, 88, 72, 60]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, W - 2 * M)
        if len(lines) <= 2:
            break
    line_h = int(tf.size * 0.94)
    y = M + 100
    for line in lines:
        d.text((M, y), line, font=tf, fill=BONE)
        y += line_h

    d.line([(M, y + 28), (M + 96, y + 28)], fill=ACCENT, width=3)
    y += 70

    # TOC-style bullets — fill remaining canvas
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 40
        gap = 22
        avail = footer_y - y
        per_h = max(100, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 36 if per_h >= 170 else 32 if per_h >= 140 else 28
        bf = F("serif", bf_size)
        nf = F("sans", 20)
        for i, b in enumerate(bullets):
            marker = f"{i+1:02d}"
            text_lines = wrap(d, b, bf, W - 2 * M - 260)
            lh = int(bf_size * 1.3)
            total_h = len(text_lines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((M, ty + 4), marker, font=nf, fill=ACCENT)
            for bl in text_lines:
                d.text((M + 84, ty), bl, font=bf, fill=BONE)
                ty += lh
            if text_lines:
                page_no = f"P. {i+1:02d}"
                pf = F("sans", 18)
                pw = tracked_w(d, page_no, pf, tracking=4)
                lead_y = y + (per_h - total_h) // 2 + int(bf_size * 0.6)
                dot_x = M + 84 + tw(d, text_lines[-1], bf) + 20
                while dot_x < W - M - pw - 14:
                    d.text((dot_x, lead_y - 4), ".", font=pf, fill=MID)
                    dot_x += 12
                tracked(d, W - M - pw, lead_y - 4, page_no, pf, BONE, tracking=4)
            y += per_h + gap

    footer_bar(d, n, tot)
    img = paste_wordmark(img, (W - 140) // 2, H - M + 32, width=140)
    return img


def slide_cta(sl: dict, topic: str, idx: int, tot: int) -> Image.Image:
    """Final CTA — pure black with massive Didot CTA, vermillion rule, white pill."""
    img = Image.new("RGB", (W, H), INK)
    img = tile_pattern(img, opacity=0.20)
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)

    header_eyebrow(d)

    # Section
    f_sec = F("sans", 16)
    tracked(d, M, M + 24, "COLOPHON  ·  THE END", f_sec, ACCENT, tracking=5)
    d.line([(M, M + 52), (M + 60, M + 52)], fill=ACCENT, width=2)

    # Big Didot
    headline = sl.get("title") or "Follow for more."
    if not headline.endswith("."):
        headline += "."
    sizes = [156, 132, 108, 88]
    tf, lines = None, None
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, headline, tf, W - 2 * M)
        if len(lines) <= 3:
            break
    line_h = int(tf.size * 0.92)
    y = M + 110
    for line in lines:
        d.text((M, y), line, font=tf, fill=BONE)
        y += line_h

    d.line([(M, y + 30), (M + 100, y + 30)], fill=ACCENT, width=3)
    y += 56

    # Italic deck
    sf = F("serif", 30, index=2)
    bullets = sl.get("bullets", [])
    sub = bullets[0] if bullets else "Daily dispatches on branding, AI and the new creative playbook."
    for bl in wrap(d, sub, sf, W - 2 * M - 60)[:3]:
        d.text((M, y), bl, font=sf, fill=CHAR)
        y += 40

    # CTA pill — white on black
    btn_text = "FOLLOW  ROHIT  KUMAR"
    bf = F("sans", 22)
    btw = tracked_w(d, btn_text, bf, tracking=5)
    pad_x, pad_y = 36, 22
    btn_x1 = M
    btn_y1 = H - M - 140
    btn_x2 = btn_x1 + btw + pad_x * 2 + 40
    btn_y2 = btn_y1 + bf.size + pad_y * 2
    d.rounded_rectangle([btn_x1, btn_y1, btn_x2, btn_y2], radius=(btn_y2 - btn_y1) // 2, fill=BONE)
    tracked(d, btn_x1 + pad_x, btn_y1 + pad_y, btn_text, bf, INK, tracking=5)
    # Arrow
    arrow_x = btn_x2 - pad_x - 10
    arrow_y = btn_y1 + (btn_y2 - btn_y1) // 2
    d.line([(arrow_x - 16, arrow_y), (arrow_x, arrow_y)], fill=INK, width=2)
    d.line([(arrow_x - 8, arrow_y - 8), (arrow_x, arrow_y)], fill=INK, width=2)
    d.line([(arrow_x - 8, arrow_y + 8), (arrow_x, arrow_y)], fill=INK, width=2)

    footer_bar(d, idx, tot)
    # Big Influnexus wordmark bottom-center
    img = paste_wordmark(img, (W - 260) // 2, H - M + 24, width=260)
    return img


# =====================================================================
# DESIGN SCHOOLS — each school has its own cover, body, and CTA slides
# =====================================================================

def _font(path, size, index=0):
    """Load font by path, fallback gracefully."""
    try:
        return ImageFont.truetype(path, int(size), index=index)
    except Exception:
        try:
            return ImageFont.truetype(path, int(size))
        except Exception:
            return F("sans", size)


# === SHARED: pick a random color variant from the 20 brand palettes ===
def _pick_variant():
    """Return a random INK/BONE/ACCENT triple from the 20 brand variants."""
    variants = BRAND_THEMES["influnexus"]["variants"]
    v = _random.choice(variants)
    ink, bone, accent = v["INK"], v["BONE"], v["ACCENT"]
    def _mix(a, b, t):
        return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return {
        "ink": ink, "bone": bone, "accent": accent,
        "mid": _mix(ink, bone, 0.5), "char": _mix(ink, bone, 0.8),
        "line": _mix(ink, bone, 0.3), "paper": _mix(ink, bone, 0.08),
    }

def _photo_overlay(topic, prompt_extra, seed, darken=0.45, v=None):
    """Fetch AI photo → duotone w/ variant colors → darken → grain. Premium base."""
    if v is None:
        v = _pick_variant()
    photo = fetch_bg(
        f"editorial fine art photograph, {prompt_extra}, about {topic}, "
        f"dramatic studio lighting, premium 35mm film, art direction by Schbang Publicis, "
        f"deep shadows, high contrast, single subject, negative space",
        seed=seed,
    )
    img = duotone(photo, lo=v["ink"], hi=v["bone"])
    img = ImageEnhance.Brightness(img).enhance(darken)
    img = ImageEnhance.Contrast(img).enhance(1.3)
    img = tile_pattern(img, opacity=0.18)
    img = add_grain(img, 4)
    return img, v

def _dark_gradient_overlay(img, start_frac=0.35, max_alpha=210):
    """Add dark gradient wash from start_frac of height downward."""
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    start = int(H * start_frac)
    for y in range(start, H):
        a = int(((y - start) / (H - start)) ** 1.5 * max_alpha)
        od.rectangle([0, y, W, y + 1], fill=(0, 0, 0, a))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# ---- SCHOOL: DARK LUXE (Schbang / Ugly V / Publicis level) ----
# Full-bleed AI photo, heavy dark overlay, oversized serif, accent color pops

def _swiss_palette():
    return _pick_variant()

def _darkluxe_cover(sl, topic, idx):
    img, v = _photo_overlay(topic, "abstract conceptual still life, single dramatic subject, pure black background", idx * 37 + 7, darken=0.4)
    img = _dark_gradient_overlay(img, 0.3, 220)
    d = ImageDraw.Draw(img)
    # Accent bar top
    d.rectangle([0, 0, W, 5], fill=v["accent"])
    # Brand
    bf = F("sans", 16)
    tracked(d, M, M + 14, f"{BRAND_LABEL}  ·  EST. 2024", bf, v["bone"], tracking=4)
    d.line([(M, M + 40), (W - M, M + 40)], fill=v["bone"], width=1)
    # Title
    title = sl.get("title", topic)
    sizes = [130, 108, 88, 72]
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, W - 2 * M - 20)
        if len(lines) <= 4: break
    line_h = int(tf.size * 0.94)
    total_h = len(lines) * line_h
    y = H - M - total_h - 140
    for line in lines:
        d.text((M, y), line, font=tf, fill=v["bone"])
        y += line_h
    # Accent rule
    d.rectangle([M, y + 12, M + 100, y + 16], fill=v["accent"])
    # Subtitle
    sub = sl.get("subtitle", "")
    if sub:
        sf = F("serif", 26, index=2)
        d.text((M, y + 30), sub, font=sf, fill=v["char"])
    # Footer
    d.line([(M, H - M - 8), (W - M, H - M - 8)], fill=v["bone"], width=1)
    ff = F("sans", 14)
    tracked(d, M, H - M + 6, BRAND_FOOTER, ff, v["bone"], tracking=3)
    tracked(d, W - M - 80, H - M + 6, "SWIPE →", ff, v["accent"], tracking=3)
    img = paste_wordmark(img, (W - 160) // 2, H - M + 26, width=160)
    return img

def _darkluxe_body(sl, n, tot):
    v = _pick_variant()
    photo = fetch_bg(
        f"editorial photograph, conceptual still life about {sl.get('title','')}, "
        f"single object, dramatic lighting, dark background, premium film grain",
        seed=n * 23 + 11,
    )
    img = duotone(photo, lo=v["ink"], hi=v["bone"])
    img = ImageEnhance.Brightness(img).enhance(0.38)
    img = ImageEnhance.Contrast(img).enhance(1.3)
    img = tile_pattern(img, opacity=0.15)
    img = _dark_gradient_overlay(img, 0.4, 230)
    img = add_grain(img, 4)
    d = ImageDraw.Draw(img)
    # Number ghost
    nf = F("display", 500)
    d.text((W - 380, -80), f"{n}", font=nf, fill=(*v["ink"][:3],))
    # Eyebrow
    ef = F("sans", 14)
    tracked(d, M, M, f"Nº {n:02d}  ·  {BRAND_LABEL}", ef, v["accent"], tracking=4)
    d.line([(M, M + 24), (W - M, M + 24)], fill=v["bone"], width=1)
    # Title — scale to fit
    for s in [92, 80, 72, 64]:
        tf = F("display", s)
        tlines = wrap(d, sl.get("title", ""), tf, W - 2 * M)
        if len(tlines) <= 3: break
    y = M + 60
    for line in tlines:
        d.text((M, y), line, font=tf, fill=v["bone"])
        y += int(tf.size * 0.98)
    d.rectangle([M, y + 10, M + 100, y + 16], fill=v["accent"])
    y += 40
    # Bullets fill remaining space
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 20
        gap = 18
        avail = footer_y - y
        per_h = max(100, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 34 if per_h >= 150 else 30 if per_h >= 120 else 26
        bf = F("serif", bf_size, index=2)
        nfm = F("sans", 18)
        for i, b in enumerate(bullets):
            blines = wrap(d, b, bf, W - 2 * M - 80)
            lh = int(bf_size * 1.25)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((M, ty), f"{i+1:02d}", font=nfm, fill=v["accent"])
            for bl in blines:
                d.text((M + 64, ty), bl, font=bf, fill=v["char"])
                ty += lh
            y += per_h + gap
        y = footer_y
    # Footer
    ff = F("sans", 12)
    d.line([(M, H - M), (W - M, H - M)], fill=v["bone"], width=1)
    tracked(d, M, H - M + 8, BRAND_LABEL, ff, v["bone"], tracking=3)
    tracked(d, W - M - 60, H - M + 8, f"{n:02d}/{tot:02d}", ff, v["accent"], tracking=3)
    return img

def _darkluxe_cta(sl, idx, tot):
    img, v = _photo_overlay("luxury brand", "abstract dark luxury texture, velvet, gold dust particles", idx * 43 + 3, darken=0.35)
    img = _dark_gradient_overlay(img, 0.25, 200)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 5], fill=v["accent"])
    ef = F("sans", 14)
    tracked(d, M, M + 14, BRAND_LABEL, ef, v["bone"], tracking=4)
    d.line([(M, M + 38), (W - M, M + 38)], fill=v["bone"], width=1)
    tf = F("display", 120)
    lines = wrap(d, (sl.get("title") or "Follow for more."), tf, W - 2 * M)
    y = H // 3 - 40
    for line in lines:
        d.text((M, y), line, font=tf, fill=v["bone"])
        y += int(tf.size * 0.94)
    d.rectangle([M, y + 16, M + 100, y + 20], fill=v["accent"])
    # Button
    bf = F("sans", 20)
    btn = "FOLLOW  ROHIT  KUMAR"
    btw = tracked_w(d, btn, bf, tracking=5)
    bx, by = M, y + 50
    d.rounded_rectangle([bx, by, bx + btw + 70, by + 54], radius=27, fill=v["accent"])
    tracked(d, bx + 35, by + 16, btn, bf, v["bone"], tracking=5)
    bullets = sl.get("bullets", [])
    if bullets:
        sf = F("serif", 22, index=2)
        d.text((M, by + 74), bullets[0][:70], font=sf, fill=v["char"])
    d.line([(M, H - M - 8), (W - M, H - M - 8)], fill=v["bone"], width=1)
    ff = F("sans", 13)
    tracked(d, M, H - M + 6, BRAND_FOOTER, ff, v["bone"], tracking=3)
    img = paste_wordmark(img, (W - 220) // 2, H - M + 24, width=220)
    return img


# ---- SCHOOL: GRADIENT GLASS (AI photo + frosted glass cards, brand colors) ----

def _glass_card(img, x1, y1, x2, y2, v, radius=20):
    """Draw a frosted glass card effect over the image."""
    # Crop region, blur, darken, paste back
    region = img.crop((x1, y1, x2, y2)).filter(ImageFilter.GaussianBlur(radius=18))
    region = ImageEnhance.Brightness(region).enhance(0.6)
    # Add semi-transparent overlay
    overlay = Image.new("RGBA", (x2-x1, y2-y1), (*v["ink"], 140))
    region = Image.alpha_composite(region.convert("RGBA"), overlay).convert("RGB")
    img.paste(region, (x1, y1))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x1, y1, x2, y2], radius=radius, outline=(*v["bone"], 60), width=1)
    return img

def _gradglass_cover(sl, topic, idx):
    v = _pick_variant()
    photo = fetch_bg(
        f"cinematic wide angle photograph about {topic}, dramatic lighting, "
        f"moody atmosphere, depth of field, editorial quality, dark tones",
        seed=idx * 29 + 13,
    )
    img = duotone(photo, lo=v["ink"], hi=v["bone"])
    img = ImageEnhance.Brightness(img).enhance(0.55)
    img = ImageEnhance.Contrast(img).enhance(1.2)
    img = add_grain(img, 4)
    img = _dark_gradient_overlay(img, 0.35, 200)
    d = ImageDraw.Draw(img)
    # Accent line top
    d.rectangle([0, 0, W, 4], fill=v["accent"])
    # Brand
    bf = F("sans", 15)
    tracked(d, M, M + 10, BRAND_LABEL, bf, v["bone"], tracking=5)
    # Glass card for title
    img = _glass_card(img, M - 20, H // 2 - 60, W - M + 20, H - M - 60, v, radius=24)
    d = ImageDraw.Draw(img)
    title = sl.get("title", topic)
    sizes = [88, 72, 60, 50]
    for s in sizes:
        tf = F("display", s)
        lines = wrap(d, title, tf, W - 2 * M - 40)
        if len(lines) <= 3: break
    y = H // 2 - 30
    for line in lines:
        d.text((M + 10, y), line, font=tf, fill=v["bone"])
        y += int(tf.size * 1.0)
    d.rectangle([M + 10, y + 8, M + 90, y + 12], fill=v["accent"])
    sub = sl.get("subtitle", "")
    if sub:
        sf = F("serif", 22, index=2)
        d.text((M + 10, y + 24), sub, font=sf, fill=v["char"])
    ff = F("sans", 13)
    tracked(d, M, H - M - 30, BRAND_FOOTER, ff, v["bone"], tracking=3)
    tracked(d, W - M - 80, H - M - 30, "SWIPE →", ff, v["accent"], tracking=3)
    return img

def _gradglass_body(sl, n, tot):
    v = _pick_variant()
    photo = fetch_bg(
        f"abstract cinematic background, light rays, bokeh, depth, "
        f"moody atmosphere about {sl.get('title','')}, dark tones",
        seed=n * 19 + 7,
    )
    img = duotone(photo, lo=v["ink"], hi=v["bone"])
    img = ImageEnhance.Brightness(img).enhance(0.45)
    img = add_grain(img, 4)
    # Glass card covering most of slide
    img = _glass_card(img, M - 10, M + 40, W - M + 10, H - M - 10, v, radius=20)
    d = ImageDraw.Draw(img)
    # Number
    nf = F("display", 52)
    d.text((W - M - 50, M + 56), f"{n}", font=nf, fill=v["accent"])
    # Title — scale
    for s in [76, 64, 56, 48]:
        tf = F("display", s)
        tlines = wrap(d, sl.get("title", ""), tf, W - 2 * M - 80)
        if len(tlines) <= 3: break
    y = M + 70
    for line in tlines:
        d.text((M + 20, y), line, font=tf, fill=v["bone"])
        y += int(tf.size * 1.05)
    d.rectangle([M + 20, y + 8, M + 100, y + 14], fill=v["accent"])
    y += 36
    # Bullets fill card
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 30
        gap = 18
        avail = footer_y - y
        per_h = max(100, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 32 if per_h >= 150 else 28 if per_h >= 120 else 24
        bf = F("serif", bf_size, index=2)
        nmf = F("sans", 16)
        for i, b in enumerate(bullets):
            blines = wrap(d, b, bf, W - 2 * M - 120)
            lh = int(bf_size * 1.25)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((M + 20, ty), f"{i+1:02d}", font=nmf, fill=v["accent"])
            for bl in blines:
                d.text((M + 78, ty), bl, font=bf, fill=v["char"])
                ty += lh
            y += per_h + gap
    # Footer
    ff = F("sans", 12)
    tracked(d, M + 10, H - M + 2, BRAND_LABEL, ff, v["bone"], tracking=3)
    tracked(d, W - M - 60, H - M + 2, f"{n:02d}/{tot:02d}", ff, v["accent"], tracking=3)
    return img

def _gradglass_cta(sl, idx, tot):
    v = _pick_variant()
    photo = fetch_bg(
        "abstract luxury background, soft light rays, golden bokeh particles, "
        "cinematic depth, dark atmosphere, premium",
        seed=idx * 37 + 5,
    )
    img = duotone(photo, lo=v["ink"], hi=v["bone"])
    img = ImageEnhance.Brightness(img).enhance(0.45)
    img = add_grain(img, 4)
    img = _glass_card(img, M - 10, H // 3 - 60, W - M + 10, H - M - 40, v, radius=24)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 4], fill=v["accent"])
    bf2 = F("sans", 14)
    tracked(d, M, M + 10, BRAND_LABEL, bf2, v["bone"], tracking=4)
    tf = F("display", 96)
    lines = wrap(d, sl.get("title") or "Follow for more.", tf, W - 2 * M - 40)
    y = H // 3 - 20
    for line in lines:
        d.text((M + 20, y), line, font=tf, fill=v["bone"])
        y += int(tf.size * 0.96)
    d.rectangle([M + 20, y + 12, M + 110, y + 16], fill=v["accent"])
    bf = F("sans", 20)
    btn = "FOLLOW  ROHIT  KUMAR"
    btw = tracked_w(d, btn, bf, tracking=5)
    bx, by = M + 20, y + 44
    d.rounded_rectangle([bx, by, bx + btw + 60, by + 52], radius=26, fill=v["accent"])
    tracked(d, bx + 30, by + 15, btn, bf, v["bone"], tracking=5)
    ff = F("sans", 13)
    tracked(d, M, H - M - 20, BRAND_FOOTER, ff, v["bone"], tracking=3)
    img = paste_wordmark(img, (W - 180) // 2, H - M, width=180)
    return img


# ---- SCHOOL: NEO TOKYO (Kenya Hara meets Neville Brody) ----
# Dark backgrounds, neon accents, DIN Condensed, minimal, futuristic

_NEON_ACCENTS = [
    (0, 255, 180), (255, 60, 120), (0, 200, 255), (255, 200, 0),
    (180, 60, 255), (0, 255, 100), (255, 100, 40), (120, 255, 200),
]

def _neo_cover(sl, topic, idx):
    bg = (12, 12, 16)
    neon = _random.choice(_NEON_ACCENTS)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    # Scan lines effect
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=(18, 18, 22), width=1)
    # Neon line accents
    d.rectangle([M, M, M + 3, H - M], fill=neon)
    d.rectangle([M, M, W - M, M + 3], fill=neon)
    # Brand
    bf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 16)
    d.text((M + 20, M + 16), BRAND_LABEL, font=bf, fill=neon)
    # Title — DIN Condensed huge
    title = sl.get("title", topic)
    sizes = [110, 92, 76, 64]
    for s in sizes:
        tf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", s)
        lines = wrap(d, title.upper(), tf, W - 2 * M - 40)
        if len(lines) <= 4: break
    y = H // 2 - 80
    for line in lines:
        d.text((M + 20, y), line, font=tf, fill=(255, 255, 255))
        y += int(tf.size * 1.0)
    # Neon underline
    d.rectangle([M + 20, y + 10, M + 180, y + 14], fill=neon)
    # Subtitle
    sub = sl.get("subtitle", "")
    if sub:
        sf = _font("/System/Library/Fonts/Menlo.ttc", 18)
        d.text((M + 20, y + 34), sub, font=sf, fill=(140, 140, 150))
    # Bottom
    d.rectangle([M, H - M - 3, W - M, H - M], fill=neon)
    ff = _font("/System/Library/Fonts/Menlo.ttc", 11)
    d.text((M, H - M + 10), BRAND_FOOTER, font=ff, fill=(100, 100, 110))
    d.text((W - M - 80, H - M + 10), "SWIPE →", font=ff, fill=neon)
    return img

def _neo_body(sl, n, tot):
    bg = (12, 12, 16)
    neon = _random.choice(_NEON_ACCENTS)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=(18, 18, 22), width=1)
    # Left neon bar
    d.rectangle([M, 0, M + 3, H], fill=neon)
    # Number
    nf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 200)
    d.text((W - M - 160, -20), f"{n:02d}", font=nf, fill=(25, 25, 30))
    # Title — scale
    for s in [80, 68, 58, 52]:
        tf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", s)
        tlines = wrap(d, sl.get("title", "").upper(), tf, W - 2 * M - 40)
        if len(tlines) <= 3: break
    y = M + 40
    for line in tlines:
        d.text((M + 20, y), line, font=tf, fill=(255, 255, 255))
        y += int(tf.size * 1.05)
    d.rectangle([M + 20, y + 10, M + 120, y + 16], fill=neon)
    y += 40
    # Bullets fill space
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 30
        gap = 20
        avail = footer_y - y
        per_h = max(100, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 28 if per_h >= 150 else 24 if per_h >= 120 else 20
        bf = _font("/System/Library/Fonts/Menlo.ttc", bf_size)
        for i, b in enumerate(bullets):
            blines = wrap(d, b, bf, W - 2 * M - 90)
            lh = int(bf_size * 1.35)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.rectangle([M + 20, ty + bf_size // 3, M + 32, ty + bf_size // 3 + 10], fill=neon)
            for bl in blines:
                d.text((M + 50, ty), bl, font=bf, fill=(200, 200, 210))
                ty += lh
            y += per_h + gap
    # Footer
    ff = _font("/System/Library/Fonts/Menlo.ttc", 11)
    d.line([(M, H - M), (W - M, H - M)], fill=(40, 40, 50), width=1)
    d.text((M, H - M + 8), BRAND_LABEL, font=ff, fill=(80, 80, 90))
    d.text((W - M - 60, H - M + 8), f"{n:02d}/{tot:02d}", font=ff, fill=neon)
    return img

def _neo_cta(sl, idx, tot):
    bg = (12, 12, 16)
    neon = _random.choice(_NEON_ACCENTS)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=(18, 18, 22), width=1)
    # Border
    d.rectangle([M, M, W - M, H - M], outline=neon, width=2)
    # CTA text
    tf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 84)
    lines = wrap(d, (sl.get("title") or "FOLLOW FOR MORE").upper(), tf, W - 2 * M - 60)
    y = H // 3
    for line in lines:
        d.text((M + 30, y), line, font=tf, fill=(255, 255, 255))
        y += int(tf.size * 1.0)
    # Neon button
    bf = _font("/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", 22)
    btn = "FOLLOW ROHIT KUMAR →"
    bw = tw(d, btn, bf) + 50
    bx, by = M + 30, y + 40
    d.rectangle([bx, by, bx + bw, by + 48], outline=neon, width=2)
    d.text((bx + 25, by + 12), btn, font=bf, fill=neon)
    # Sub
    bullets = sl.get("bullets", [])
    if bullets:
        sf = _font("/System/Library/Fonts/Menlo.ttc", 16)
        d.text((M + 30, by + 70), bullets[0][:80], font=sf, fill=(120, 120, 130))
    ff = _font("/System/Library/Fonts/Menlo.ttc", 11)
    d.text((M + 10, H - M + 10), BRAND_FOOTER, font=ff, fill=(80, 80, 90))
    return img


# ---- SCHOOL: CALIFORNIA MODERN (Apple / Stripe aesthetic) ----
# Warm light backgrounds, gentle gradients, SF Pro, rounded elements

_CALI_PALETTES = [
    {"bg1": (255, 248, 240), "bg2": (255, 235, 220), "fg": (30, 30, 35), "accent": (255, 100, 60), "soft": (160, 150, 140)},
    {"bg1": (240, 248, 255), "bg2": (220, 235, 250), "fg": (20, 35, 60), "accent": (60, 120, 255), "soft": (140, 155, 175)},
    {"bg1": (248, 245, 255), "bg2": (235, 228, 248), "fg": (40, 25, 60), "accent": (140, 80, 255), "soft": (155, 140, 170)},
    {"bg1": (240, 252, 245), "bg2": (220, 245, 230), "fg": (20, 50, 35), "accent": (40, 190, 120), "soft": (130, 165, 145)},
    {"bg1": (255, 245, 245), "bg2": (250, 230, 230), "fg": (50, 25, 25), "accent": (230, 70, 80), "soft": (170, 140, 140)},
]

def _cali_gradient(p):
    img = Image.new("RGB", (W, H), p["bg1"])
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        r = int(p["bg1"][0] + (p["bg2"][0] - p["bg1"][0]) * t)
        g = int(p["bg1"][1] + (p["bg2"][1] - p["bg1"][1]) * t)
        b = int(p["bg1"][2] + (p["bg2"][2] - p["bg1"][2]) * t)
        d.line([(0, y), (W, y)], fill=(r, g, b))
    return img

def _cali_cover(sl, topic, idx):
    p = _random.choice(_CALI_PALETTES)
    img = _cali_gradient(p)
    d = ImageDraw.Draw(img)
    # Soft rounded rect accent
    d.rounded_rectangle([W - 280, 80, W - 40, 320], radius=40, fill=p["accent"])
    # Brand
    bf = _font("/System/Library/Fonts/SFNS.ttf", 15)
    d.text((M, M), BRAND_LABEL, font=bf, fill=p["soft"])
    # Title
    title = sl.get("title", topic)
    sizes = [80, 68, 58, 48]
    for s in sizes:
        tf = _font("/System/Library/Fonts/SFNS.ttf", s)
        lines = wrap(d, title, tf, W - 2 * M - 60)
        if len(lines) <= 4: break
    y = H // 2 - 80
    for line in lines:
        d.text((M, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.2)
    # Subtitle
    sub = sl.get("subtitle", "")
    if sub:
        sf = _font("/System/Library/Fonts/SFNS.ttf", 22)
        d.text((M, y + 16), sub, font=sf, fill=p["soft"])
    # Footer
    ff = _font("/System/Library/Fonts/SFNS.ttf", 13)
    d.text((M, H - M), BRAND_FOOTER, font=ff, fill=p["soft"])
    d.text((W - M - 80, H - M), "Swipe →", font=ff, fill=p["accent"])
    return img

def _cali_body(sl, n, tot):
    p = _random.choice(_CALI_PALETTES)
    img = _cali_gradient(p)
    d = ImageDraw.Draw(img)
    # Number pill (bigger)
    nf = _font("/System/Library/Fonts/SFNS.ttf", 24)
    pill_w, pill_h = 64, 44
    d.rounded_rectangle([M, M, M + pill_w, M + pill_h], radius=22, fill=p["accent"])
    nt = f"{n}"
    ntw = tw(d, nt, nf)
    d.text((M + (pill_w - ntw) // 2, M + 8), nt, font=nf, fill=(255, 255, 255))
    # Title — scales up to fill
    for s in [68, 58, 50, 44]:
        tf = _font("/System/Library/Fonts/SFNS.ttf", s)
        tlines = wrap(d, sl.get("title", ""), tf, W - 2 * M)
        if len(tlines) <= 3: break
    y = M + pill_h + 30
    for line in tlines:
        d.text((M, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.15)
    y += 24
    # Bullets fill remaining canvas
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 20
        gap = 16
        avail = footer_y - y
        per_h = max(110, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 34 if per_h >= 160 else 28 if per_h >= 130 else 24
        bf = _font("/System/Library/Fonts/SFNS.ttf", bf_size)
        card_bg = (255, 255, 255) if sum(p["bg1"]) > 600 else (40, 40, 48)
        for b in bullets:
            blines = wrap(d, b, bf, W - 2 * M - 60)
            d.rounded_rectangle([M - 6, y, W - M + 6, y + per_h], radius=20, fill=card_bg)
            lh = int(bf_size * 1.3)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            for bl in blines:
                d.text((M + 22, ty), bl, font=bf, fill=p["fg"])
                ty += lh
            y += per_h + gap
    # Footer
    ff = _font("/System/Library/Fonts/SFNS.ttf", 12)
    d.text((M, H - M + 4), BRAND_LABEL, font=ff, fill=p["soft"])
    d.text((W - M - 60, H - M + 4), f"{n}/{tot}", font=ff, fill=p["soft"])
    return img

def _cali_cta(sl, idx, tot):
    p = _random.choice(_CALI_PALETTES)
    img = _cali_gradient(p)
    d = ImageDraw.Draw(img)
    # CTA
    tf = _font("/System/Library/Fonts/SFNS.ttf", 64)
    lines = wrap(d, sl.get("title") or "Follow for more.", tf, W - 2 * M)
    y = H // 3 - 20
    for line in lines:
        d.text((M, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.2)
    # Rounded button
    bf = _font("/System/Library/Fonts/SFNS.ttf", 20)
    btn = "Follow Rohit Kumar"
    bw = tw(d, btn, bf) + 60
    bx, by2 = M, y + 40
    d.rounded_rectangle([bx, by2, bx + bw, by2 + 52], radius=26, fill=p["accent"])
    d.text((bx + 30, by2 + 14), btn, font=bf, fill=(255, 255, 255))
    bullets = sl.get("bullets", [])
    if bullets:
        sf = _font("/System/Library/Fonts/SFNS.ttf", 20)
        for bl in wrap(d, bullets[0], sf, W - 2 * M)[:2]:
            by2 += 70
            d.text((M, by2), bl, font=sf, fill=p["soft"])
    ff = _font("/System/Library/Fonts/SFNS.ttf", 13)
    d.text((M, H - M), BRAND_FOOTER, font=ff, fill=p["soft"])
    return img


# ---- SCHOOL: ITALIAN LUXURY (Bodoni / Armani / Bottega Veneta) ----
# Cream backgrounds, Bodoni display, gold accents, sumptuous whitespace

_ITALIAN_PALETTES = [
    {"bg": (248, 244, 234), "fg": (30, 25, 20), "accent": (180, 145, 70), "mid": (160, 150, 135)},
    {"bg": (240, 238, 232), "fg": (25, 20, 18), "accent": (165, 100, 60), "mid": (150, 140, 125)},
    {"bg": (245, 240, 238), "fg": (35, 20, 25), "accent": (160, 80, 90), "mid": (155, 140, 142)},
    {"bg": (235, 240, 238), "fg": (20, 30, 28), "accent": (90, 130, 110), "mid": (140, 155, 148)},
]

def _italian_cover(sl, topic, idx):
    p = _random.choice(_ITALIAN_PALETTES)
    img = Image.new("RGB", (W, H), p["bg"])
    d = ImageDraw.Draw(img)
    # Thin gold lines
    d.line([(M, M), (W - M, M)], fill=p["accent"], width=1)
    d.line([(M, H - M), (W - M, H - M)], fill=p["accent"], width=1)
    d.line([(M, M), (M, H - M)], fill=p["accent"], width=1)
    d.line([(W - M, M), (W - M, H - M)], fill=p["accent"], width=1)
    # Brand
    bf = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 14)
    tracked(d, M + 20, M + 20, BRAND_LABEL, bf, p["mid"], tracking=6)
    # Title — Bodoni
    title = sl.get("title", topic)
    sizes = [92, 78, 66, 54]
    for s in sizes:
        tf = _font("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", s)
        lines = wrap(d, title, tf, W - 2 * M - 80)
        if len(lines) <= 4: break
    y = H // 2 - 100
    for line in lines:
        # Center align
        lw = tw(d, line, tf)
        d.text(((W - lw) // 2, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.15)
    # Gold accent line centered
    d.rectangle([(W - 80) // 2, y + 20, (W + 80) // 2, y + 22], fill=p["accent"])
    # Subtitle centered
    sub = sl.get("subtitle", "")
    if sub:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 22, index=2)
        sw = tw(d, sub[:60], sf)
        d.text(((W - sw) // 2, y + 44), sub[:60], font=sf, fill=p["mid"])
    # Footer
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 12)
    fw = tracked_w(d, BRAND_FOOTER, ff, tracking=4)
    tracked(d, (W - fw) // 2, H - M - 26, BRAND_FOOTER, ff, p["mid"], tracking=4)
    sw_txt = "SWIPE →"
    sww = tracked_w(d, sw_txt, ff, tracking=4)
    tracked(d, (W - sww) // 2, H - M - 6, sw_txt, ff, p["accent"], tracking=4)
    return img

def _italian_body(sl, n, tot):
    p = _random.choice(_ITALIAN_PALETTES)
    img = Image.new("RGB", (W, H), p["bg"])
    d = ImageDraw.Draw(img)
    # Frame
    d.rectangle([M, M, W - M, H - M], outline=p["accent"], width=1)
    # Number
    nf = _font("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", 48)
    num = f"{n}"
    nw = tw(d, num, nf)
    d.text(((W - nw) // 2, M + 24), num, font=nf, fill=p["accent"])
    # Gold line under number
    d.rectangle([(W - 60) // 2, M + 84, (W + 60) // 2, M + 85], fill=p["accent"])
    # Title centered — scale
    for s in [72, 60, 52, 44]:
        tf = _font("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", s)
        tlines = wrap(d, sl.get("title", ""), tf, W - 2 * M - 80)
        if len(tlines) <= 3: break
    y = M + 110
    for line in tlines:
        lw = tw(d, line, tf)
        d.text(((W - lw) // 2, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.15)
    d.rectangle([(W - 60) // 2, y + 16, (W + 60) // 2, y + 18], fill=p["accent"])
    y += 44
    # Bullets — centered, fill space
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 30
        gap = 24
        avail = footer_y - y
        per_h = max(90, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 32 if per_h >= 140 else 28 if per_h >= 110 else 24
        bf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", bf_size, index=2)
        for b in bullets:
            blines = wrap(d, b, bf, W - 2 * M - 100)
            lh = int(bf_size * 1.3)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            for bl in blines:
                blw = tw(d, bl, bf)
                d.text(((W - blw) // 2, ty), bl, font=bf, fill=p["fg"])
                ty += lh
            y += per_h + gap
    # Footer
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 11)
    tracked(d, M + 10, H - M + 10, BRAND_LABEL, ff, p["mid"], tracking=5)
    rt = f"{n:02d} / {tot:02d}"
    rtw = tracked_w(d, rt, ff, tracking=5)
    tracked(d, W - M - rtw - 10, H - M + 10, rt, ff, p["mid"], tracking=5)
    return img

def _italian_cta(sl, idx, tot):
    p = _random.choice(_ITALIAN_PALETTES)
    img = Image.new("RGB", (W, H), p["bg"])
    d = ImageDraw.Draw(img)
    d.rectangle([M, M, W - M, H - M], outline=p["accent"], width=1)
    # CTA
    tf = _font("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", 72)
    lines = wrap(d, sl.get("title") or "Follow for more.", tf, W - 2 * M - 80)
    y = H // 3 - 20
    for line in lines:
        lw = tw(d, line, tf)
        d.text(((W - lw) // 2, y), line, font=tf, fill=p["fg"])
        y += int(tf.size * 1.15)
    d.rectangle([(W - 60) // 2, y + 20, (W + 60) // 2, y + 22], fill=p["accent"])
    # Button — elegant outlined
    bf = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 18)
    btn = "FOLLOW ROHIT KUMAR"
    bw = tracked_w(d, btn, bf, tracking=6) + 60
    bx = (W - bw) // 2
    by = y + 60
    d.rounded_rectangle([bx, by, bx + bw, by + 52], radius=26, outline=p["fg"], width=1)
    tracked(d, bx + 30, by + 16, btn, bf, p["fg"], tracking=6)
    # Sub
    bullets = sl.get("bullets", [])
    if bullets:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 20, index=2)
        stxt = bullets[0][:70]
        stw = tw(d, stxt, sf)
        d.text(((W - stw) // 2, by + 80), stxt, font=sf, fill=p["mid"])
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 12)
    fw = tracked_w(d, BRAND_FOOTER, ff, tracking=4)
    tracked(d, (W - fw) // 2, H - M - 20, BRAND_FOOTER, ff, p["mid"], tracking=4)
    return img


# ---- SCHOOL: GOLD OPULENCE (Maiza Bharat / Luxury Instagram) ----
# Black bg, gold 3D objects via Pollinations, dramatic lighting, gold text

def _gold_darken(img, factor=0.5):
    """Darken image and add gold tint."""
    img = ImageEnhance.Brightness(img).enhance(factor)
    img = ImageEnhance.Contrast(img).enhance(1.3)
    # Gold tint overlay
    gold_overlay = Image.new("RGB", img.size, (40, 30, 10))
    img = Image.blend(img, gold_overlay, 0.15)
    return img

def _gold_cover(sl, topic, idx):
    # Fetch dramatic gold 3D object
    photo = fetch_bg(
        f"luxury dark background, single golden 3D metallic object related to {topic}, "
        f"dramatic studio lighting, black background, gold reflections, "
        f"premium product photography, ultra detailed, 8k, gold particles floating",
        seed=idx * 41 + 7,
    )
    img = _gold_darken(photo, 0.55)
    img = add_grain(img, 3)
    d = ImageDraw.Draw(img)
    # Gold brand bar top
    d.rectangle([0, 0, W, 4], fill=(210, 175, 80))
    bf = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 16)
    tracked(d, M, M, BRAND_LABEL, bf, (210, 175, 80), tracking=6)
    # Title — big bold
    title = sl.get("title", topic)
    sizes = [100, 84, 72, 60]
    for s in sizes:
        tf = _font("/System/Library/Fonts/Supplemental/Copperplate.ttc", s)
        lines = wrap(d, title.upper(), tf, W - 2 * M - 20)
        if len(lines) <= 4: break
    # Bottom-weighted
    line_h = int(tf.size * 1.05)
    total_h = len(lines) * line_h
    y = H - M - total_h - 120
    for line in lines:
        d.text((M, y), line, font=tf, fill=(240, 210, 120))
        y += line_h
    # Gold line
    d.rectangle([M, y + 10, M + 120, y + 14], fill=(210, 175, 80))
    # Subtitle
    sub = sl.get("subtitle", "")
    if sub:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 22, index=2)
        d.text((M, y + 30), sub, font=sf, fill=(180, 160, 110))
    # Footer
    d.rectangle([0, H - 50, W, H], fill=(10, 8, 5))
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 13)
    tracked(d, M, H - 34, BRAND_FOOTER, ff, (210, 175, 80), tracking=4)
    tracked(d, W - M - 80, H - 34, "SWIPE →", ff, (240, 210, 120), tracking=4)
    return img

def _gold_body(sl, n, tot):
    photo = fetch_bg(
        f"luxury dark studio, single golden 3D object about {sl.get('title', '')}, "
        f"black background, dramatic rim lighting, gold metallic texture, "
        f"floating gold dust particles, premium 3D render",
        seed=n * 31 + 13,
    )
    img = _gold_darken(photo, 0.45)
    img = add_grain(img, 3)
    # Dark overlay bottom 60%
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(H * 4 // 10, H):
        a = int(((y - H * 4 // 10) / (H * 6 // 10)) ** 1.2 * 220)
        od.rectangle([0, y, W, y + 1], fill=(0, 0, 0, a))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    # Number
    nf = _font("/System/Library/Fonts/Supplemental/Copperplate.ttc", 48)
    d.text((W - M - 60, M), f"{n}", font=nf, fill=(210, 175, 80))
    # Title — scale, placed high
    for s in [68, 58, 52, 44]:
        tf = _font("/System/Library/Fonts/Supplemental/Copperplate.ttc", s)
        tlines = wrap(d, sl.get("title", "").upper(), tf, W - 2 * M - 80)
        if len(tlines) <= 3: break
    y = M + 80
    for line in tlines:
        d.text((M, y), line, font=tf, fill=(240, 210, 120))
        y += int(tf.size * 1.1)
    d.rectangle([M, y + 8, M + 100, y + 14], fill=(210, 175, 80))
    y += 36
    # Bullets fill space
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = H - M - 30
        gap = 18
        avail = footer_y - y
        per_h = max(90, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 30 if per_h >= 140 else 26 if per_h >= 110 else 22
        bf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", bf_size)
        dia = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", max(14, bf_size // 2))
        for b in bullets:
            blines = wrap(d, b, bf, W - 2 * M - 60)
            lh = int(bf_size * 1.3)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((M, ty + 4), "◆", font=dia, fill=(210, 175, 80))
            for bl in blines:
                d.text((M + 38, ty), bl, font=bf, fill=(220, 210, 180))
                ty += lh
            y += per_h + gap
    # Footer
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 11)
    d.line([(M, H - M), (W - M, H - M)], fill=(60, 50, 30), width=1)
    tracked(d, M, H - M + 8, BRAND_LABEL, ff, (140, 120, 70), tracking=4)
    tracked(d, W - M - 60, H - M + 8, f"{n:02d}/{tot:02d}", ff, (210, 175, 80), tracking=4)
    return img

def _gold_cta(sl, idx, tot):
    photo = fetch_bg(
        "luxury dark studio, golden crown on black velvet, "
        "dramatic spotlight, gold particles, black background, 8k premium render",
        seed=idx * 19 + 3,
    )
    img = _gold_darken(photo, 0.4)
    img = add_grain(img, 3)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(H // 3, H):
        a = int(((y - H // 3) / (H * 2 // 3)) ** 1.4 * 200)
        od.rectangle([0, y, W, y + 1], fill=(0, 0, 0, a))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    # CTA
    tf = _font("/System/Library/Fonts/Supplemental/Copperplate.ttc", 72)
    lines = wrap(d, (sl.get("title") or "Follow for more.").upper(), tf, W - 2 * M - 40)
    y = H // 2 - 40
    for line in lines:
        d.text((M, y), line, font=tf, fill=(240, 210, 120))
        y += int(tf.size * 1.1)
    d.rectangle([M, y + 14, M + 100, y + 18], fill=(210, 175, 80))
    # Button
    bf = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 20)
    btn = "FOLLOW ROHIT KUMAR"
    bw = tracked_w(d, btn, bf, tracking=5) + 60
    bx, by = M, y + 50
    d.rounded_rectangle([bx, by, bx + bw, by + 52], radius=26, outline=(210, 175, 80), width=2)
    tracked(d, bx + 30, by + 15, btn, bf, (210, 175, 80), tracking=5)
    bullets = sl.get("bullets", [])
    if bullets:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 20, index=2)
        d.text((M, by + 70), bullets[0][:70], font=sf, fill=(160, 140, 90))
    d.rectangle([0, H - 45, W, H], fill=(10, 8, 5))
    ff = _font("/System/Library/Fonts/Supplemental/Didot.ttc", 13)
    tracked(d, M, H - 30, BRAND_FOOTER, ff, (210, 175, 80), tracking=4)
    return img


# ---- SCHOOL: TORN PAPER / COLLAGE (Vintage scrapbook, textured layers) ----
# Warm tones, torn paper edges, collage aesthetic, mixed typography

_TORN_PALETTES = [
    {"bg": (42, 36, 30), "paper": (235, 225, 205), "accent": (180, 60, 40), "text": (50, 40, 30)},
    {"bg": (35, 32, 40), "paper": (230, 220, 210), "accent": (60, 90, 140), "text": (40, 35, 45)},
    {"bg": (40, 35, 25), "paper": (240, 230, 210), "accent": (160, 100, 40), "text": (45, 35, 25)},
]

def _torn_paper_rect(img, x1, y1, x2, y2, color):
    """Draw a rectangle with jagged torn-paper edges."""
    d = ImageDraw.Draw(img)
    # Base rectangle
    d.rectangle([x1 + 3, y1 + 3, x2 - 3, y2 - 3], fill=color)
    # Torn edges — random zigzag on all 4 sides
    import math
    for x in range(x1, x2, 6):
        offset = _random.randint(-4, 4)
        d.rectangle([x, y1 + offset, x + 6, y1 + 6], fill=color)
        d.rectangle([x, y2 - 6 + offset, x + 6, y2], fill=color)
    for y in range(y1, y2, 6):
        offset = _random.randint(-4, 4)
        d.rectangle([x1 + offset, y, x1 + 6, y + 6], fill=color)
        d.rectangle([x2 - 6 + offset, y, x2, y + 6], fill=color)
    return img

def _torn_cover(sl, topic, idx):
    p = _random.choice(_TORN_PALETTES)
    # Textured dark background
    photo = fetch_bg(
        f"dark vintage leather texture, worn paper, old book cover, subtle grain, "
        f"dark brown black background, no text, no objects, texture only",
        seed=idx * 23 + 5,
    )
    img = ImageEnhance.Brightness(photo).enhance(0.5)
    img = add_grain(img, 6)
    # Torn paper card in center
    img = _torn_paper_rect(img, 60, 200, W - 60, H - 200, p["paper"])
    d = ImageDraw.Draw(img)
    # Brand on dark area top
    bf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 16)
    d.text((M, M), BRAND_LABEL, font=bf, fill=(180, 170, 150))
    # Title on paper
    title = sl.get("title", topic)
    sizes = [72, 60, 50, 42]
    for s in sizes:
        tf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", s, index=1)
        lines = wrap(d, title, tf, W - 180)
        if len(lines) <= 4: break
    y = 260
    for line in lines:
        d.text((100, y), line, font=tf, fill=p["text"])
        y += int(tf.size * 1.15)
    # Accent line
    d.rectangle([100, y + 10, 220, y + 14], fill=p["accent"])
    # Subtitle
    sub = sl.get("subtitle", "")
    if sub:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 22, index=2)
        d.text((100, y + 30), sub, font=sf, fill=(120, 100, 80))
    # Footer on dark area
    ff = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 13)
    d.text((M, H - M), BRAND_FOOTER, font=ff, fill=(160, 150, 130))
    d.text((W - M - 80, H - M), "SWIPE →", font=ff, fill=p["accent"])
    return img

def _torn_body(sl, n, tot):
    p = _random.choice(_TORN_PALETTES)
    photo = fetch_bg(
        "dark vintage paper texture, old parchment, coffee stains, worn edges, "
        "subtle leather grain, dark warm background, no text",
        seed=n * 17 + 9,
    )
    img = ImageEnhance.Brightness(photo).enhance(0.45)
    img = add_grain(img, 5)
    # Torn paper card
    card_y1 = M + 20
    card_y2 = H - M - 20
    img = _torn_paper_rect(img, 50, card_y1, W - 50, card_y2, p["paper"])
    d = ImageDraw.Draw(img)
    # Number stamp
    nf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 64, index=1)
    d.text((W - 140, card_y1 + 20), f"{n}", font=nf, fill=p["accent"])
    # Title — scale
    for s in [60, 52, 46, 40]:
        tf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", s, index=1)
        tlines = wrap(d, sl.get("title", ""), tf, W - 200)
        if len(tlines) <= 3: break
    y = card_y1 + 50
    for line in tlines:
        d.text((90, y), line, font=tf, fill=p["text"])
        y += int(tf.size * 1.15)
    d.rectangle([90, y + 8, 200, y + 14], fill=p["accent"])
    y += 32
    # Bullets fill paper
    bullets = sl.get("bullets", [])[:4]
    if bullets:
        footer_y = card_y2 - 50
        gap = 16
        avail = footer_y - y
        per_h = max(90, (avail - gap * (len(bullets) - 1)) // len(bullets))
        bf_size = 30 if per_h >= 140 else 26 if per_h >= 110 else 22
        bf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", bf_size)
        for b in bullets:
            blines = wrap(d, b, bf, W - 260)
            lh = int(bf_size * 1.3)
            total_h = len(blines) * lh
            ty = y + (per_h - total_h) // 2
            d.text((90, ty), "•", font=bf, fill=p["accent"])
            for bl in blines:
                d.text((130, ty), bl, font=bf, fill=p["text"])
                ty += lh
            y += per_h + gap
    # Footer
    ff = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 11)
    d.text((90, card_y2 - 30), BRAND_LABEL, font=ff, fill=(140, 120, 100))
    d.text((W - 140, card_y2 - 30), f"{n:02d} / {tot:02d}", font=ff, fill=p["accent"])
    return img

def _torn_cta(sl, idx, tot):
    p = _random.choice(_TORN_PALETTES)
    photo = fetch_bg(
        "dark vintage desk with old typewriter, warm dramatic lighting, "
        "leather texture, dark background, vintage study aesthetic",
        seed=idx * 29 + 11,
    )
    img = ImageEnhance.Brightness(photo).enhance(0.4)
    img = add_grain(img, 5)
    # Torn paper
    img = _torn_paper_rect(img, 60, H // 3 - 40, W - 60, H - 140, p["paper"])
    d = ImageDraw.Draw(img)
    # CTA
    tf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 56, index=1)
    lines = wrap(d, sl.get("title") or "Follow for more.", tf, W - 200)
    y = H // 3 + 20
    for line in lines:
        d.text((100, y), line, font=tf, fill=p["text"])
        y += int(tf.size * 1.15)
    d.rectangle([100, y + 10, 220, y + 14], fill=p["accent"])
    # Button
    bf = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 18, index=1)
    btn = "FOLLOW ROHIT KUMAR"
    bw = tw(d, btn, bf) + 50
    bx, by = 100, y + 40
    d.rounded_rectangle([bx, by, bx + bw, by + 48], radius=8, fill=p["accent"])
    d.text((bx + 25, by + 13), btn, font=bf, fill=(255, 255, 255))
    bullets = sl.get("bullets", [])
    if bullets:
        sf = _font("/System/Library/Fonts/Supplemental/Baskerville.ttc", 18, index=2)
        d.text((100, by + 64), bullets[0][:70], font=sf, fill=(120, 100, 80))
    # Brand on dark
    ff = _font("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", 13)
    d.text((M, H - M), BRAND_FOOTER, font=ff, fill=(160, 150, 130))
    return img


# =====================================================================
# DESIGN SCHOOL DISPATCH TABLE
# =====================================================================
DESIGN_SCHOOLS = {
    "editorial_noir": {
        "name": "Editorial Noir (Schbang/Publicis)",
        "cover": lambda sl, topic, idx: slide_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: (
            _random.choice([
                lambda: slide_split_photo(sl, "", n, tot, idx),
                lambda: slide_text(sl, n, tot),
                lambda: slide_pull_quote(sl, n, tot),
                lambda: slide_index(sl, n, tot),
            ])()
        ),
        "cta": lambda sl, topic, idx, tot: slide_cta(sl, topic, idx, tot),
    },
    # "swiss" and "vibrant" removed — cover/body/cta functions undefined, caused silent render failures.
    "neo_tokyo": {
        "name": "Neo Tokyo (Kenya Hara / Brody)",
        "cover": lambda sl, topic, idx: _neo_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: _neo_body(sl, n, tot),
        "cta": lambda sl, topic, idx, tot: _neo_cta(sl, idx, tot),
    },
    "california": {
        "name": "California Modern (Apple/Stripe)",
        "cover": lambda sl, topic, idx: _cali_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: _cali_body(sl, n, tot),
        "cta": lambda sl, topic, idx, tot: _cali_cta(sl, idx, tot),
    },
    "italian": {
        "name": "Italian Luxury (Bodoni/Armani)",
        "cover": lambda sl, topic, idx: _italian_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: _italian_body(sl, n, tot),
        "cta": lambda sl, topic, idx, tot: _italian_cta(sl, idx, tot),
    },
    "gold_opulence": {
        "name": "Gold Opulence (Dark Luxury / 3D Gold)",
        "cover": lambda sl, topic, idx: _gold_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: _gold_body(sl, n, tot),
        "cta": lambda sl, topic, idx, tot: _gold_cta(sl, idx, tot),
    },
    "torn_paper": {
        "name": "Torn Paper Collage (Vintage Scrapbook)",
        "cover": lambda sl, topic, idx: _torn_cover(sl, topic, idx),
        "body": lambda sl, n, tot, idx: _torn_body(sl, n, tot),
        "cta": lambda sl, topic, idx, tot: _torn_cta(sl, idx, tot),
    },
}

_LOCKED_PAIR = ("editorial_noir", "italian")

def _pick_design_school():
    """Strict alternation between the locked pair — noir (dark magazine) + italian (cream luxury)."""
    hist = _load_variant_history()
    recent_schools = hist.get("design_schools", [])
    last = recent_schools[-1] if recent_schools else None
    a, b = _LOCKED_PAIR
    pick = b if last == a else a
    recent_schools.append(pick)
    hist["design_schools"] = recent_schools[-10:]
    _save_variant_history(hist)
    return pick


# === ORCHESTRATION ===
def generate_carousel_images(slides, topic, timestamp):
    safe = "".join(c for c in topic[:40] if c.isalnum() or c in " _-").replace(" ", "_")
    folder = os.path.join(OUTPUT_DIR, f"{safe}_{timestamp}")
    os.makedirs(folder, exist_ok=True)
    tot = len(slides)
    paths = []

    # Pick a design school (no repeats)
    school_key = _pick_design_school()
    school = DESIGN_SCHOOLS[school_key]
    print(f"[Carousel] Design school: {school['name']}")

    # For editorial_noir, also set brand palette
    if school_key == "editorial_noir":
        set_brand("influnexus")

    for i, sl in enumerate(slides, 1):
        try:
            if i == 1:
                img = school["cover"](sl, topic, i)
            elif i == tot:
                img = school["cta"](sl, topic, i, tot)
            else:
                img = school["body"](sl, i, tot, i)
        except Exception as e:
            print(f"[Carousel] Slide {i} render error ({school_key}): {e}, falling back to text slide")
            img = slide_text(sl, i, tot)

        p = os.path.join(folder, f"slide_{i:02d}.png")
        img.save(p, "PNG", optimize=True)
        paths.append(p)
        print(f"[Carousel] Slide {i}/{tot}: {p}")
    return paths


def generate_carousel_pdf(slides, topic, timestamp):
    return generate_carousel_images(slides, topic, timestamp)
