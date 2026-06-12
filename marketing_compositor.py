#!/usr/bin/env python3
"""
Marketing Carousel Compositor — v3 World-Class Edition
Usage: python3.11 marketing_compositor.py slides.json [output_dir] [--palette NAME]

Palettes (--palette flag):
  dark_gold      — Dark luxury gold (default)
  nykaa          — Nykaa hot pink #FC2779
  tech           — Electric blue #5B8DEF
  beauty         — Rose #D4A0B0
  food           — Amber #E8834A  (alias: amber)
  fitness        — Neon green #00E5A0
  light          — Light luxury bronze (inverted BG)
  skin_warm      — Warm cream #F5EDE0, terracotta accent (esthetician / skincare clinic)
  organic        — Forest green #4A7C59, dark BG (natural / botanical)
  rose           — Dusty rose #E8A0A0, dark BG (premium skincare)
  gold           — Gold #C4A865, dark BG (fashion / luxury)
  amber          — Amber #E8834A, dark BG (food / beverage)

Design system:
  - Real glassmorphism (blur + saturation + inner highlight + border)
  - Film grain overlay (random noise, 5% opacity)
  - Premium vignette (smoothstep curve, edge darkening)
  - Golden ratio layout (GR_VT=515, GR_V=835 on 1350px)
  - Tracked uppercase labels (character-by-character with letter spacing)
  - 8px baseline grid for all spacing
  - Massive stat numbers (200-280px), microscopic labels
  - Premium CTA button (72px height, full accent fill)
"""

import json, sys, os, io, random, urllib.request, argparse
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

# ── CANVAS ────────────────────────────────────────────────────────────────────
W, H   = 1080, 1350
M      = 80        # side margin
TM     = 96        # top margin
BM     = 88        # bottom margin
GR_VT  = 515       # golden-ratio vertical split point (top)
GR_V   = 835       # golden-ratio lower third

# ── PALETTES ──────────────────────────────────────────────────────────────────
PALETTES = {
    "dark_gold": {
        "BG":     (9,   9,  15),
        "CREAM":  (242, 237, 228),
        "ACCENT": (196, 168, 101),   # gold
        "SILVER": (154, 171, 184),
        "PANEL":  (16,  16,  24),
        "GLASS":  (26,  26,  38),
    },
    "nykaa": {
        "BG":     (8,   6,  10),
        "CREAM":  (245, 240, 230),
        "ACCENT": (252,  39, 121),   # hot pink #FC2779
        "SILVER": (165, 150, 160),
        "PANEL":  (18,  14,  22),
        "GLASS":  (28,  22,  34),
    },
    "tech": {
        "BG":     (10,  15,  30),
        "CREAM":  (230, 238, 255),
        "ACCENT": (91, 141, 239),    # electric blue #5B8DEF
        "SILVER": (140, 160, 185),
        "PANEL":  (14,  20,  40),
        "GLASS":  (22,  30,  55),
    },
    "beauty": {
        "BG":     (16,  13,  13),
        "CREAM":  (245, 238, 230),
        "ACCENT": (212, 160, 176),   # rose #D4A0B0
        "SILVER": (160, 148, 150),
        "PANEL":  (22,  16,  18),
        "GLASS":  (32,  24,  28),
    },
    "food": {
        "BG":     (13,  10,   6),
        "CREAM":  (248, 242, 230),
        "ACCENT": (232, 131,  74),   # amber #E8834A
        "SILVER": (165, 155, 138),
        "PANEL":  (20,  15,   8),
        "GLASS":  (30,  22,  14),
    },
    "fitness": {
        "BG":     (6,   11,   8),
        "CREAM":  (230, 255, 240),
        "ACCENT": (0,  229, 160),    # neon green #00E5A0
        "SILVER": (140, 175, 155),
        "PANEL":  (8,   16,  12),
        "GLASS":  (14,  26,  20),
    },
    "light": {
        "BG":     (250, 248, 245),
        "CREAM":  (20,  18,  15),    # dark text on light BG
        "ACCENT": (176, 141,  90),   # bronze #B08D5A
        "SILVER": (100,  90,  80),
        "PANEL":  (240, 235, 228),
        "GLASS":  (230, 224, 215),
    },
    "skin_warm": {
        "BG":     (245, 237, 224),   # warm cream #F5EDE0 — LIGHT mode
        "CREAM":  (44,  31,  20),    # deep brown #2C1F14 — dark text on light BG
        "ACCENT": (196, 137,  90),   # terracotta #C4895A
        "SILVER": (122,  97,  82),   # warm taupe #7A6152
        "PANEL":  (237, 224, 208),   # sand #EDE0D0
        "GLASS":  (228, 214, 196),   # slightly darker sand for glass panels
    },
    "organic": {
        "BG":     (10,  13,   9),    # deep forest black
        "CREAM":  (230, 242, 230),   # cool green-white
        "ACCENT": (74, 124,  89),    # forest green #4A7C59
        "SILVER": (140, 165, 145),
        "PANEL":  (14,  20,  13),
        "GLASS":  (22,  32,  20),
    },
    "rose": {
        "BG":     (15,   8,   8),
        "CREAM":  (252, 242, 238),
        "ACCENT": (232, 160, 160),   # dusty rose #E8A0A0
        "SILVER": (175, 148, 148),
        "PANEL":  (24,  14,  14),
        "GLASS":  (36,  22,  22),
    },
    "gold": {
        "BG":     (9,   9,  15),
        "CREAM":  (242, 237, 228),
        "ACCENT": (196, 168, 101),   # gold #C4A865
        "SILVER": (154, 171, 184),
        "PANEL":  (16,  16,  24),
        "GLASS":  (26,  26,  38),
    },
    "amber": {
        "BG":     (13,  10,   6),
        "CREAM":  (248, 242, 230),
        "ACCENT": (232, 131,  74),   # amber #E8834A
        "SILVER": (165, 155, 138),
        "PANEL":  (20,  15,   8),
        "GLASS":  (30,  22,  14),
    },
    "nykaa_light": {
        # Archetype F — Cheerful Commercial CORRECT palette
        # IS_LIGHT_PALETTE=True (BG sum=743) → uses dark mocha tiles + black gradients
        # Hot pink accent on bright blush background = cheerful editorial, not dark luxury
        "BG":     (255, 240, 248),   # blush white #FFF0F8 — LIGHT mode
        "CREAM":  (25,  10,  20),    # near-black text on light BG
        "ACCENT": (252,  39, 121),   # hot pink #FC2779 — same as nykaa dark
        "SILVER": (140,  90, 115),   # muted pink-gray body copy
        "PANEL":  (245, 225, 238),   # light pink panel
        "GLASS":  (235, 210, 228),   # slightly deeper glass
    },
}

# ── ACTIVE PALETTE (overridden by --palette arg) ──────────────────────────────
_P      = PALETTES["nykaa"]   # default; overridden in main()
BG      = _P["BG"]
CREAM   = _P["CREAM"]
ACCENT  = _P["ACCENT"]
SILVER  = _P["SILVER"]
PANEL   = _P["PANEL"]
GLASS   = _P["GLASS"]
WHITE   = (255, 255, 255)

# ── LIGHT-PALETTE HELPERS (set by _apply_palette) ─────────────────────────────
IS_LIGHT_PALETTE = False   # True for skin_warm / light — inverts tile logic
TILE_BG          = GLASS   # tile fill color — dark on light palettes
TILE_TEXT        = CREAM   # tile text color — light on dark tiles
BODY_COLOR       = SILVER  # body copy color — warm cream for light palettes


def _apply_palette(name: str):
    """Set global palette variables from named palette."""
    global BG, CREAM, ACCENT, SILVER, PANEL, GLASS
    global IS_LIGHT_PALETTE, TILE_BG, TILE_TEXT, BODY_COLOR
    p = PALETTES.get(name)
    if not p:
        print(f"  ! Unknown palette '{name}' — available: {', '.join(PALETTES)}")
        return
    BG, CREAM, ACCENT, SILVER, PANEL, GLASS = (
        p["BG"], p["CREAM"], p["ACCENT"], p["SILVER"], p["PANEL"], p["GLASS"]
    )
    # Light palettes need dark tiles + light tile text for contrast
    IS_LIGHT_PALETTE = (BG[0] + BG[1] + BG[2]) > 400
    TILE_BG    = (32, 22, 15)    if IS_LIGHT_PALETTE else GLASS
    TILE_TEXT  = (242, 237, 228) if IS_LIGHT_PALETTE else CREAM
    # Body copy: warm off-white for light palettes — readable on dark gradient zones
    BODY_COLOR = (210, 195, 175) if IS_LIGHT_PALETTE else SILVER
    print(f"  🎨 Palette: {name}  ACCENT=#{ACCENT[0]:02X}{ACCENT[1]:02X}{ACCENT[2]:02X}")

# ── FONTS — macOS system ──────────────────────────────────────────────────────
_SERIF   = "/System/Library/Fonts/Supplemental/Georgia.ttf"          # display serif
_NY      = "/System/Library/Fonts/NewYork.ttf"                        # premium serif italic
_SANS    = "/System/Library/Fonts/Supplemental/Arial.ttf"             # sans label/body
_SANS_BD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"        # sans bold
_MONO    = "/System/Library/Fonts/Menlo.ttc"                          # fallback mono
_UNICODE = "/System/Library/Fonts/SFCompact.ttf"     # ₹ ★ and full Unicode (SF Compact)


def _font(path, size, index=0):
    for idx in [index, 0]:
        try:
            return ImageFont.truetype(path, int(size), index=idx)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=int(size))
    except Exception:
        return ImageFont.load_default()


def fD(sz):  return _font(_NY,      sz)   # display — New York (editorial serif)
def fSe(sz): return _font(_SERIF,   sz)   # serif — Georgia
def fSa(sz): return _font(_SANS,    sz)   # sans light — Arial
def fB(sz):  return _font(_SANS_BD, sz)   # sans bold — Arial Bold
def fSu(sz): return _font(_UNICODE, sz)   # unicode — Arial Unicode (₹ ★ etc)


def _sanitize(text):
    """Replace glyphs unsupported by Georgia/Arial with safe equivalents.
    ₹ and ★ are kept — they render fine via fSu() (Arial Unicode) font path."""
    return (text
            .replace("₨", "Rs.")
            .replace("€", "EUR ")
            .replace("£", "GBP ")
            .replace("◈", ">")
            .replace("◉", ">")
            .replace("◎", ">")
            .replace("◇", ">")
            .replace("☆", "*")
            .replace("✦", "+")
            .replace("✧", "+")
            .replace("·", "."))


def _tw(d, text, font):
    try:
        return int(d.textlength(text, font=font))
    except Exception:
        return d.textbbox((0, 0), text, font=font)[2]


def _th(d, text, font):
    try:
        bb = d.textbbox((0, 0), text, font=font)
        return bb[3] - bb[1]
    except Exception:
        return int(font.size) + 4


def _bb(d, text, font):
    try:
        return d.textbbox((0, 0), text, font=font)
    except Exception:
        return (0, 0, _tw(d, text, font), _th(d, text, font))


# ── TRACKED TEXT (letter spacing) ────────────────────────────────────────────
def draw_tracked(d, x, y, text, font, fill, tracking=0):
    """Draw text with letter spacing (tracking in pixels per character gap)."""
    cx = x
    for ch in text:
        d.text((cx, y), ch, font=font, fill=fill)
        cw = _tw(d, ch, font)
        cx += cw + tracking
    return cx


def tracked_width(d, text, font, tracking=0):
    total = 0
    for ch in text:
        total += _tw(d, ch, font) + tracking
    return total - tracking if text else 0


# ── BACKGROUND LOADING ────────────────────────────────────────────────────────
def load_bg(url: str) -> Image.Image:
    if url.startswith("/") or url.startswith("file://"):
        local = url.replace("file://", "")
        raw_img = Image.open(local)
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=30).read()
        raw_img = Image.open(io.BytesIO(raw))
    # PNG alpha → composite onto BG color (not black) — critical for light palettes
    if raw_img.mode in ("RGBA", "LA") or (raw_img.mode == "P" and "transparency" in raw_img.info):
        base = Image.new("RGB", raw_img.size, BG)
        rgba = raw_img.convert("RGBA")
        base.paste(rgba, mask=rgba.split()[3])
        img = base
    else:
        img = raw_img.convert("RGB")
    iw, ih = img.size
    scale = max(W / iw, H / ih)
    nw, nh = int(iw * scale), int(ih * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    ox, oy = (nw - W) // 2, (nh - H) // 2
    return img.crop((ox, oy, ox + W, oy + H))


# ── GRAIN OVERLAY ─────────────────────────────────────────────────────────────
def apply_grain(img, strength=0.05):
    """Film grain — random luminance noise at ~5% opacity."""
    base = img.convert("RGBA")
    grain = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(grain)
    rng = random.Random(42)   # deterministic seed for reproducibility
    for yy in range(0, H, 2):
        for xx in range(0, W, 2):
            v = rng.randint(0, 255)
            a = int(strength * 255)
            d.rectangle([xx, yy, xx + 1, yy + 1], fill=(v, v, v, a))
    return Image.alpha_composite(base, grain).convert("RGB")


# ── VIGNETTE (smoothstep curve) ───────────────────────────────────────────────
def apply_vignette(img, strength=0.72):
    """Smoothstep vignette — edge darkness, cinematic look."""
    base = img.convert("RGBA")
    ov   = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d    = ImageDraw.Draw(ov)
    cx, cy = W / 2, H / 2
    max_r = (cx ** 2 + cy ** 2) ** 0.5
    for yy in range(0, H, 2):
        for xx in range(0, W, 2):
            dx = (xx - cx) / cx
            dy = (yy - cy) / cy
            r  = (dx * dx + dy * dy) ** 0.5
            # smoothstep
            t  = min(1.0, r)
            s  = t * t * (3 - 2 * t)
            a  = int(s * strength * 255)
            d.rectangle([xx, yy, xx + 1, yy + 1], fill=(0, 0, 0, a))
    return Image.alpha_composite(base, ov).convert("RGB")


def apply_vignette_fast(img, strength=0.70):
    """Fast vignette via layered edge gradients.

    Each band (top / bottom / left / right) is drawn on its OWN overlay and
    alpha-composited so darkening ACCUMULATES at corners. Drawing all bands on
    one overlay caused ImageDraw.line to OVERWRITE alpha — later side bands
    erased the bottom band at the edges, leaving a darker center rectangle
    (the "black box" artifact). Separate overlays fix it.
    """
    peak = int(strength * 255)

    def band(draw_fn):
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw_fn(ImageDraw.Draw(ov))
        return ov

    base = img.convert("RGBA")

    if IS_LIGHT_PALETTE:
        def top(d):
            for i in range(int(H * 0.20)):
                a = int(peak * (1 - i / (H * 0.20)) * 0.25)
                d.line([(0, i), (W, i)], fill=(0, 0, 0, a))
        def sides(d):
            for i in range(int(W * 0.18)):
                a = int(peak * (1 - i / (W * 0.18)) * 0.20)
                d.line([(i, 0), (i, H)], fill=(0, 0, 0, a))
                d.line([(W - 1 - i, 0), (W - 1 - i, H)], fill=(0, 0, 0, a))
        bands = [top, sides]
    else:
        def top(d):
            for i in range(int(H * 0.35)):
                a = int(peak * (1 - i / (H * 0.35)) * 0.6)
                d.line([(0, i), (W, i)], fill=(0, 0, 0, a))
        def bottom(d):
            for i in range(int(H * 0.35)):
                a = int(peak * (i / (H * 0.35)))
                d.line([(0, H - 1 - i), (W, H - 1 - i)], fill=(0, 0, 0, a))
        def sides(d):
            for i in range(int(W * 0.28)):
                a = int(peak * (1 - i / (W * 0.28)) * 0.45)
                d.line([(i, 0), (i, H)], fill=(0, 0, 0, a))
                d.line([(W - 1 - i, 0), (W - 1 - i, H)], fill=(0, 0, 0, a))
        bands = [top, bottom, sides]

    for fn in bands:
        base = Image.alpha_composite(base, band(fn))
    return base.convert("RGB")


def apply_gradient(img, start=0.3, end=1.0, peak=210):
    # Light palettes: use dark overlay so warm photos stay visible, not washed cream
    _color = (0, 0, 0) if IS_LIGHT_PALETTE else BG
    def make(w, h):
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d  = ImageDraw.Draw(ov)
        s, e = int(h * start), int(h * end)
        for i in range(s, e):
            a = int(peak * (i - s) / max(e - s, 1))
            d.line([(0, i), (w, i)], fill=(*_color, a))
        return ov
    base = img.convert("RGBA")
    overlay = make(W, H)
    return Image.alpha_composite(base, overlay).convert("RGB")


def apply_side_gradient(img, side="right", peak=180, reach=0.52):
    """Darkest at the chosen edge, smooth fade to 0 over `reach` of width.

    Old version peaked at x=0.40w (an INTERNAL seam) which left a hard vertical
    edge — combined with the bottom gradient it formed a visible rectangle on
    the subject ("box on face"). Edge-anchored smoothstep fade = no seam.
    """
    _color = (0, 0, 0) if IS_LIGHT_PALETTE else BG
    span = max(1, int(W * reach))
    def make(w, h):
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d  = ImageDraw.Draw(ov)
        for i in range(span):
            t = i / span                 # 0 at edge → 1 at fade end
            s = 1 - (t * t * (3 - 2 * t))  # smoothstep falloff
            a = int(peak * s)
            if a <= 0:
                continue
            x = i if side == "left" else (w - 1 - i)
            d.line([(x, 0), (x, h)], fill=(*_color, a))
        return ov
    base = img.convert("RGBA")
    overlay = make(W, H)
    return Image.alpha_composite(base, overlay).convert("RGB")


# ── GLASSMORPHISM PANEL ───────────────────────────────────────────────────────
def paste_glass(img, x, y, w, h, alpha=195, radius=12, sat_boost=1.15):
    """
    Real glassmorphism:
      1. Crop the bg region
      2. Blur (radius 22)
      3. Slight saturation boost
      4. Dark tint overlay
      5. 1px inner highlight (top) + 1px border (all sides)
      6. Paste back
    """
    base = img.convert("RGBA")

    # 1. Crop frosted region
    region = img.crop((x, y, x + w, y + h)).convert("RGBA")

    # 2. Blur
    blurred = region.convert("RGB").filter(ImageFilter.GaussianBlur(radius=22))

    # 3. Saturation boost
    enhancer = ImageEnhance.Color(blurred)
    blurred  = enhancer.enhance(sat_boost)

    # 4. Dark tint
    tint = Image.new("RGBA", (w, h), (*GLASS, alpha))
    blurred_rgba = blurred.convert("RGBA")
    panel = Image.alpha_composite(blurred_rgba, tint)

    # 5. Rounded mask
    mask = Image.new("L", (w, h), 0)
    md   = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    panel.putalpha(mask)

    # 6. Paste onto base
    base.paste(panel, (x, y), panel)

    # 7. Border (1.5px white at 18% opacity)
    bd = ImageDraw.Draw(base)
    bd.rounded_rectangle(
        [x, y, x + w - 1, y + h - 1],
        radius=radius, outline=(*WHITE, 46), width=1
    )
    # Inner highlight (top 1px at 45% white)
    bd.line([(x + radius, y + 1), (x + w - radius, y + 1)],
            fill=(*WHITE, 115), width=1)

    return base.convert("RGB")


def paste_panel(img, x, y, w, h, color=None, alpha=210, radius=8):
    """Simple solid panel (non-glass, for CTAs etc)."""
    c    = color or GLASS
    base = img.convert("RGBA")
    pnl  = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd   = ImageDraw.Draw(pnl)
    pd.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=(*c, alpha))
    base.paste(pnl, (x, y), pnl)
    return base.convert("RGB")


# ── DESIGN ELEMENTS ───────────────────────────────────────────────────────────
def corner_marks(d, x, y, w, h, size=18, color=None, thick=2):
    c = color or ACCENT
    t = thick
    d.rectangle([x,           y,           x + size,     y + t     ], fill=c)
    d.rectangle([x,           y,           x + t,        y + size  ], fill=c)
    d.rectangle([x + w - size, y,          x + w - 1,    y + t     ], fill=c)
    d.rectangle([x + w - t,   y,          x + w - 1,    y + size  ], fill=c)
    d.rectangle([x,           y + h - t,  x + size,     y + h - 1 ], fill=c)
    d.rectangle([x,           y + h - size, x + t,      y + h - 1 ], fill=c)
    d.rectangle([x + w - size, y + h - t, x + w - 1,   y + h - 1 ], fill=c)
    d.rectangle([x + w - t,   y + h - size, x + w - 1, y + h - 1 ], fill=c)


# Glyph "symbols" (◈◉◎◇✦◆) the skill doc calls for don't render in any
# system font here — both serif (fD) and Arial Unicode (fSu) draw them as
# tofu boxes. Draw equivalent shapes as PIL primitives instead — guaranteed
# to render, and visually closer to the doc's intent than missing glyphs.
def draw_glyph_symbol(d, x, y, index, size=24, color=None):
    c = color or ACCENT
    r = size // 2
    cx, cy = x + r, y + r
    kind = index % 6
    if kind == 0:       # ◆ filled diamond
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=c)
    elif kind == 1:     # ◉ filled circle
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c)
    elif kind == 2:     # ◎ ring
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=3)
        d.ellipse([cx - r // 2, cy - r // 2, cx + r // 2, cy + r // 2], outline=c, width=2)
    elif kind == 3:     # ◇ outline diamond
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], outline=c, width=3)
    elif kind == 4:     # ✦ four-point star
        d.polygon([
            (cx, cy - r), (cx + r * 0.28, cy - r * 0.28),
            (cx + r, cy), (cx + r * 0.28, cy + r * 0.28),
            (cx, cy + r), (cx - r * 0.28, cy + r * 0.28),
            (cx - r, cy), (cx - r * 0.28, cy - r * 0.28),
        ], fill=c)
    else:               # ◈ diamond with dot core
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], outline=c, width=3)
        rr = max(2, r // 4)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=c)


def ornament_line(d, x, w, y, color=None):
    c   = color or ACCENT
    mid = x + w // 2
    d.line([(x, y), (mid - 12, y)], fill=c, width=1)
    # Diamond ◆ glyph — no ellipse/circle
    pts = [(mid, y - 5), (mid + 5, y), (mid, y + 5), (mid - 5, y)]
    d.polygon(pts, fill=c)
    d.line([(mid + 12, y), (x + w, y)], fill=c, width=1)


def pill_badge(d, text, x, y, font=None, bg=None, fg=None, padding_h=16, padding_v=8):
    f   = font or fSa(12)
    fg  = fg   or CREAM
    bg_ = bg   or ACCENT
    bw  = _tw(d, text, f)
    rw  = bw + padding_h * 2
    rh  = _th(d, text, f) + padding_v * 2
    d.rounded_rectangle([x, y, x + rw, y + rh], radius=rh // 2, fill=bg_)
    d.text((x + padding_h, y + padding_v), text, font=f, fill=fg)
    return rw


def dot_progress(d, active=0, total=7):
    pass  # Removed — dot circles disabled permanently


def faint_index(img, n):
    return img  # Disabled — was causing dark rectangle artifacts


def accent_rule(d, x, y, w=3, h=200, color=None):
    """Vertical accent bar."""
    d.rectangle([x, y, x + w, y + h], fill=color or ACCENT)


# ── SHARED POST-PROCESS ───────────────────────────────────────────────────────
def post_process(img):
    """Apply grain + vignette to every slide."""
    if IS_LIGHT_PALETTE:
        # Light palette: ZERO vignette — photo breathes 100%, no edge darkening
        img = apply_grain(img, strength=0.02)
    else:
        img = apply_vignette_fast(img, strength=0.48)
        img = apply_grain(img, strength=0.04)
    return img


# ── LAYOUTS ───────────────────────────────────────────────────────────────────

def layout_hook(img, s):
    if IS_LIGHT_PALETTE:
        # REFERENCE STYLE: photo breathes fully — zero gradient, no panels
        img = faint_index(img, 1)
        d = ImageDraw.Draw(img)
        y = TM

        # TOP PILL BADGE
        badge_top = s.get("badge_top", "BRAND  ×  PRODUCT").upper()
        pill_badge(d, badge_top, M, y, font=fSa(11), bg=ACCENT, fg=(255,255,255),
                   padding_h=18, padding_v=9)
        y += 64

        # HEADLINE — large, floats directly on photo
        _hl_color = (25, 10, 20)  # near-black on bright bg
        for line in s.get("headline", "").split("\n"):
            f = fD(82)
            d.text((M, y), line, font=f, fill=_hl_color)
            y += _th(d, line, f) + 4
        y += 20

        # THIN ACCENT RULE — subtle separator
        d.line([(M, y), (M + 80, y)], fill=ACCENT, width=2)
        y += 20

        # BODY — small, tracked
        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(15), fill=(80, 55, 65))
            y += 24
        y += 32

        # HIGHLIGHT — text only, ACCENT color, no panel
        highlight = _sanitize(s.get("highlight", ""))
        if highlight:
            d.text((M, y), highlight, font=fSe(26), fill=ACCENT)

        # BOTTOM BADGE
        badge = s.get("badge", "").upper()
        bw = tracked_width(d, badge, fSa(10), tracking=4)
        draw_tracked(d, M, H - BM - 10, badge, fSa(10), fill=(120, 80, 95, 160), tracking=4)

    else:
        # DARK EDITORIAL: gradient + side gradient
        img = apply_gradient(img, start=0.45, end=1.0, peak=150)
        img = apply_side_gradient(img, side="right", peak=140)
        img = faint_index(img, 1)
        d = ImageDraw.Draw(img)
        y = TM

        badge_top = s.get("badge_top", "BRAND  ×  PRODUCT").upper()
        pill_badge(d, badge_top, M, y, font=fSa(11), bg=ACCENT, fg=CREAM,
                   padding_h=18, padding_v=9)
        y += 56
        accent_rule(d, M, y, w=3, h=230)
        x_headline = M + 20
        for line in s.get("headline", "").split("\n"):
            f = fD(88)
            d.text((x_headline, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 6
        y += 24
        ornament_line(d, M, W - 2 * M, y)
        y += 32
        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(18), fill=BODY_COLOR)
            y += 30
        y += 40
        highlight = _sanitize(s.get("highlight", ""))
        if highlight:
            f_hl = fSu(22)   # Arial Unicode — renders ₹ ★ correctly
            hl_w = _tw(d, highlight, f_hl)
            pw = hl_w + 64
            ph = 60
            img = paste_panel(img, M, y, pw, ph, color=TILE_BG, alpha=230, radius=8)
            d = ImageDraw.Draw(img)
            d.text((M + 28, y + (ph - _th(d, highlight, f_hl)) // 2),
                   highlight, font=f_hl, fill=CREAM)
            y += ph + 24
        badge = s.get("badge", "").upper()
        bw = tracked_width(d, badge, fSa(11), tracking=3)
        draw_tracked(d, (W - bw) // 2, H - BM - 8, badge, fSa(11), fill=(*SILVER, 180), tracking=3)

    dot_progress(d, 0)
    img = post_process(img)
    return img


def layout_brand(img, s):
    if IS_LIGHT_PALETTE:
        # REFERENCE STYLE: minimal gradient, text floats center — no panels
        img = apply_gradient(img, start=0.65, end=1.0, peak=12)
        img = faint_index(img, 2)
        d = ImageDraw.Draw(img)

        # TOP — thin accent line + brand names
        d.line([(M, TM + 20), (W - M, TM + 20)], fill=ACCENT, width=1)
        y = TM + 36
        brand_a = s.get("brand_a", "BRAND").upper()
        brand_b = s.get("brand_b", "").upper()
        fa = fB(12)
        baw = tracked_width(d, brand_a, fa, tracking=6)
        bbw = tracked_width(d, brand_b, fa, tracking=6)
        draw_tracked(d, (W - baw) // 2, y,      brand_a, fa, fill=(25,10,20), tracking=6)
        draw_tracked(d, (W - bbw) // 2, y + 24, brand_b, fa, fill=ACCENT,    tracking=6)

        # CENTER — headline floats at golden ratio
        cy = int(H * 0.42)
        y  = cy
        for line in s.get("headline", "").split("\n"):
            f  = fD(80)
            lw = _tw(d, line, f)
            d.text(((W - lw) // 2, y), line, font=f, fill=(25,10,20))
            y += _th(d, line, f) + 8
        y += 12

        # Thin short rule
        d.line([((W - 60) // 2, y), ((W + 60) // 2, y)], fill=ACCENT, width=1)
        y += 20

        for line in s.get("body", "").split("\n"):
            lw = _tw(d, line, fSa(16))
            d.text(((W - lw) // 2, y), line, font=fSa(16), fill=(90, 65, 75))
            y += 26
        y += 14
        hl = s.get("highlight", "")
        if hl:
            lw = _tw(d, hl, fSe(18))
            d.text(((W - lw) // 2, y), hl, font=fSe(18), fill=ACCENT)

        # BOTTOM LINE + BADGE
        d.line([(M, H - BM - 40), (W - M, H - BM - 40)], fill=ACCENT, width=1)
        badge = s.get("badge", "").upper()
        bw = tracked_width(d, badge, fSa(10), tracking=4)
        draw_tracked(d, (W - bw) // 2, H - BM - 28, badge, fSa(10),
                     fill=(120,80,95,150), tracking=4)

    else:
        img = apply_gradient(img, start=0.40, end=1.0, peak=150)
        img = faint_index(img, 2)
        d = ImageDraw.Draw(img)
        d.line([(M, TM + 24), (W - M, TM + 24)], fill=ACCENT, width=1)
        y = TM + 40
        brand_a = s.get("brand_a", "BRAND").upper()
        brand_b = s.get("brand_b", "").upper()
        fa = fB(13)
        baw = tracked_width(d, brand_a, fa, tracking=6)
        bbw = tracked_width(d, brand_b, fa, tracking=6)
        draw_tracked(d, (W - baw) // 2, y,      brand_a, fa, fill=CREAM, tracking=6)
        draw_tracked(d, (W - bbw) // 2, y + 26, brand_b, fa, fill=ACCENT, tracking=6)
        y += 72
        cy = H // 2 - 60
        # Soft dark scrim behind center text — keeps headline readable on any
        # busy background (e.g. dropper macro). Vertical triangular falloff,
        # full-width, composited so it never hard-edges into a box.
        scrim_top, scrim_bot = cy - 40, H - BM - 80
        mid_y = (scrim_top + scrim_bot) / 2
        half  = max(1, (scrim_bot - scrim_top) / 2)
        scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd    = ImageDraw.Draw(scrim)
        for yy in range(scrim_top, scrim_bot):
            a = int(150 * (1 - abs(yy - mid_y) / half))
            if a > 0:
                sd.line([(0, yy), (W, yy)], fill=(0, 0, 0, a))
        img = Image.alpha_composite(img.convert("RGBA"), scrim).convert("RGB")
        d   = ImageDraw.Draw(img)
        ornament_line(d, M, W - 2 * M, cy)
        y = cy + 36
        for line in s.get("headline", "").split("\n"):
            f = fD(78)
            lw = _tw(d, line, f)
            d.text(((W - lw) // 2, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 10
        y += 16
        ornament_line(d, M, W - 2 * M, y)
        y += 32
        for line in s.get("body", "").split("\n"):
            lw = _tw(d, line, fSa(17))
            d.text(((W - lw) // 2, y), line, font=fSa(17), fill=BODY_COLOR)
            y += 28
        y += 20
        hl = s.get("highlight", "")
        if hl:
            lw = _tw(d, hl, fSe(22))
            d.text(((W - lw) // 2, y), hl, font=fSe(22), fill=ACCENT)
        d.line([(M, H - BM - 44), (W - M, H - BM - 44)], fill=ACCENT, width=1)
        badge = s.get("badge", "").upper()
        bw = tracked_width(d, badge, fSa(11), tracking=3)
        draw_tracked(d, (W - bw) // 2, H - BM - 32, badge, fSa(11),
                     fill=(*SILVER, 180), tracking=3)

    dot_progress(d, 1)
    img = post_process(img)
    return img


def layout_context(img, s):
    if IS_LIGHT_PALETTE:
        # REFERENCE STYLE: zero gradient, all text floats on photo
        img = faint_index(img, 3)
        d   = ImageDraw.Draw(img)
        y   = TM

        # LABEL PILL — ACCENT bg, white text, no dark mocha
        label = s.get("label", "").upper()
        pill_badge(d, label, M, y, font=fSa(11), bg=ACCENT, fg=(255,255,255),
                   padding_h=16, padding_v=9)
        y += 60

        # HEADLINE — floats on photo, near-black
        for line in s.get("headline", "").split("\n"):
            f = fD(76)
            d.text((M, y), line, font=f, fill=(25,10,20))
            y += _th(d, line, f) + 6
        y += 16

        # Thin short rule
        d.line([(M, y), (M + 60, y)], fill=ACCENT, width=2)
        y += 20

        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(15), fill=(80, 55, 65))
            y += 24
        y += 18

        hl = s.get("highlight", "")
        if hl:
            d.text((M, y), hl, font=fSe(24), fill=ACCENT)

        # PILLS — bottom, ACCENT bg
        pills = s.get("extra", {}).get("pills", [])
        if pills:
            px, py = M, H - BM - 120
            for pill in pills:
                pw_ = pill_badge(d, pill, px, py, font=fSa(11),
                                 bg=ACCENT, fg=(255,255,255), padding_h=14, padding_v=8)
                px += pw_ + 10
                if px > W - M - 160:
                    px = M; py += 40

    else:
        img = apply_gradient(img, start=0.50, end=1.0, peak=150)
        img = faint_index(img, 3)
        d   = ImageDraw.Draw(img)
        y   = TM
        label = s.get("label", "").upper()
        pill_badge(d, label, M, y, font=fSa(11), bg=(*GLASS, 255), fg=ACCENT,
                   padding_h=16, padding_v=9)
        y += 56
        for line in s.get("headline", "").split("\n"):
            f = fD(76)
            d.text((M, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 8
        y += 20
        ornament_line(d, M, W - 2 * M, y)
        y += 32
        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(17), fill=BODY_COLOR)
            y += 28
        y += 20
        hl = s.get("highlight", "")
        if hl:
            d.text((M, y), hl, font=fSe(28), fill=ACCENT)
            y += 50
        pills = s.get("extra", {}).get("pills", [])
        if pills:
            px, py = M, H - BM - 130
            for pill in pills:
                pw_ = pill_badge(d, pill, px, py, font=fSa(11),
                                 bg=(*GLASS, 230), fg=CREAM, padding_h=16, padding_v=9)
                px += pw_ + 12
                if px > W - M - 150:
                    px = M; py += 42

    dot_progress(d, 2)
    img = post_process(img)
    return img


def layout_lifestyle(img, s):
    if IS_LIGHT_PALETTE:
        # REFERENCE STYLE: photo fills frame, text floats bottom-left, no card panel
        img = apply_gradient(img, start=0.72, end=1.0, peak=10)  # near-zero, photo breathes
        img = faint_index(img, 4)
        d = ImageDraw.Draw(img)

        # LABEL — small tracked pill, top-left
        y = TM
        label = s.get("label", "").upper()
        pill_badge(d, label, M, y, font=fSa(10), bg=ACCENT, fg=(255,255,255),
                   padding_h=14, padding_v=7)
        y += 52

        # HEADLINE — large, floats left side
        for line in s.get("headline", "").split("\n"):
            f = fD(72)
            d.text((M, y), line, font=f, fill=(25,10,20))
            y += _th(d, line, f) + 4
        y += 14

        # Thin short rule
        d.line([(M, y), (M + 60, y)], fill=ACCENT, width=2)
        y += 18

        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(14), fill=(80,55,65))
            y += 22
        y += 14

        hl = s.get("highlight", "")
        if hl:
            for line in hl.split("\n"):
                d.text((M, y), line, font=fSe(22), fill=ACCENT)
                y += 28

        # TAGS — small ACCENT pills, bottom
        tags = s.get("extra", {}).get("tags", [])
        if tags:
            tx, ty = M, H - BM - 100
            for tag in tags:
                tw_ = pill_badge(d, tag, tx, ty, font=fSa(10),
                                 bg=ACCENT, fg=(255,255,255), padding_h=12, padding_v=7)
                tx += tw_ + 10
                if tx > W - M - 140:
                    tx = M; ty += 36

    else:
        # DARK PALETTE — NO card. Text floats directly on photo.
        # Left gradient darkens left column so cream text reads.
        img = apply_side_gradient(img, side="left", peak=160)
        img = apply_gradient(img, start=0.70, end=1.0, peak=90)
        img = faint_index(img, 4)
        d = ImageDraw.Draw(img)
        y = TM
        label = s.get("label", "").upper()
        pill_badge(d, label, M, y, font=fSa(10),
                   bg=ACCENT, fg=(255, 255, 255), padding_h=14, padding_v=7)
        y += 52
        for line in s.get("headline", "").split("\n"):
            f = fD(64)
            d.text((M, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 6
        y += 8
        # Short accent rule
        d.rectangle([M, y, M + 50, y + 2], fill=ACCENT)
        y += 18
        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(14), fill=SILVER)
            y += 22
        y += 14
        hl = s.get("highlight", "")
        if hl:
            for line in hl.split("\n"):
                d.text((M, y), line, font=fSe(20), fill=ACCENT)
                y += 28
        # Tags — bottom left
        tags = s.get("extra", {}).get("tags", [])
        if tags:
            tx, ty = M, H - BM - 80
            for tag in tags:
                tw_ = pill_badge(d, tag, tx, ty, font=fSa(10),
                                 bg=ACCENT, fg=(255, 255, 255),
                                 padding_h=12, padding_v=7)
                tx += tw_ + 10

    dot_progress(d, 3)
    img = post_process(img)
    return img


def _draw_product_label(img, s):
    """Overlay a brand wordmark centered on a blank product label.
    JSON: extra.product_label (str), extra.label_box [x0,y0,x1,y1],
    optional extra.label_sub (str). No-op if not provided."""
    extra = s.get("extra", {})
    brand = extra.get("product_label")
    box   = extra.get("label_box")
    if not brand or not box:
        return
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    cx, cy = x0 + bw // 2, y0 + bh // 2
    d = ImageDraw.Draw(img)
    sub = extra.get("label_sub", "")

    # Fit wordmark to ~78% of label width
    sz = 46
    while sz > 14:
        if _tw(d, brand, fD(sz)) < bw * 0.80:
            break
        sz -= 2
    f  = fD(sz)
    fh = _th(d, brand, f)
    sf = fSa(max(9, sz // 4))
    sh = _th(d, sub, sf) if sub else 0
    gap = 8 if sub else 0
    total = fh + gap + sh
    ty = cy - total // 2
    # brand — dark serif, centered
    d.text((cx - _tw(d, brand, f) // 2, ty), brand, font=f, fill=(28, 22, 16))
    if sub:
        sy = ty + fh + gap
        # thin rule + tracked sub
        rw = int(bw * 0.46)
        d.line([(cx - rw // 2, sy - 2), (cx + rw // 2, sy - 2)],
               fill=(*ACCENT, 200), width=1)
        draw_tracked(d, cx - tracked_width(d, sub, sf, tracking=2) // 2,
                     sy + 6, sub, sf, fill=(90, 78, 64), tracking=2)


def layout_features(img, s):
    if IS_LIGHT_PALETTE:
        # EDITORIAL light layout — one soft light spec-card (not brown blocks).
        # Headline dark serif; features as hairline-separated rows in left column.
        d   = ImageDraw.Draw(img)
        y   = TM

        # HEADLINE — dark serif on bright top zone
        for line in s.get("headline", "").split("\n"):
            f = fD(66)
            d.text((M, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 2
        y += 10
        # BODY — dark, real contrast
        bf = fSa(15)
        d.text((M, y), s.get("body", ""), font=bf, fill=CREAM)
        y += _th(d, s.get("body", ""), bf) + 18
        d.line([(M, y), (M + 56, y)], fill=ACCENT, width=2)
        y += 26

        # SPEC CARD — soft light translucent panel, thin gold border
        amenities = s.get("extra", {}).get("amenities", [])[:6]
        card_w  = int((W - 2 * M) * 0.58)
        pad     = 24
        row_h   = 58
        card_h  = pad * 2 + row_h * len(amenities)
        img = paste_panel(img, M, y, card_w, card_h,
                          color=(252, 249, 244), alpha=224, radius=14)
        d   = ImageDraw.Draw(img)
        d.rounded_rectangle([M, y, M + card_w - 1, y + card_h - 1],
                            radius=14, outline=(*ACCENT, 150), width=1)

        for i, feat in enumerate(amenities):
            ry  = y + pad + i * row_h
            mid = ry + row_h // 2
            # accent dot
            d.ellipse([M + pad, mid - 4, M + pad + 8, mid + 4], fill=ACCENT)
            ff = fB(15)
            d.text((M + pad + 22, mid - _th(d, feat, ff) // 2),
                   feat, font=ff, fill=CREAM)
            # hairline separator (not after last row)
            if i < len(amenities) - 1:
                sy = ry + row_h
                d.line([(M + pad, sy), (M + card_w - pad, sy)],
                       fill=(*ACCENT, 60), width=1)

        # OPTIONAL product-label wordmark — JSON-driven, no hardcoded coords.
        # extra.product_label = "LUMEN", extra.label_box = [x0,y0,x1,y1]
        _draw_product_label(img, s)

    else:
        # DARK PALETTE — full-bleed photo + gradient + 2-col bullet list (no empty tile boxes)
        img = apply_gradient(img, start=0.35, end=1.0, peak=170)
        img = faint_index(img, 5)
        d   = ImageDraw.Draw(img)
        y   = TM
        for line in s.get("headline", "").split("\n"):
            f = fD(76)
            d.text((M, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 8
        y += 6
        d.text((M, y), s.get("body", ""), font=fSa(16), fill=BODY_COLOR)
        y += 30
        ornament_line(d, M, W - 2 * M, y)
        y += 28
        amenities = s.get("extra", {}).get("amenities", [])
        # 2-col feature tiles — fixed compact height (capped, not stretched to
        # fill the frame) + glyph symbol per tile. Stretching to fill caused
        # huge empty boxes; capping + centering the block reads as intentional.
        col_w     = (W - 2 * M - 16) // 2
        gap_h     = 16
        row_h     = 132                       # capped — was stretched to ~190+
        block_h   = 3 * row_h + 2 * gap_h
        bottom_margin = 70
        available = H - BM - bottom_margin - (y + 6)
        y_start   = y + 6 + max(0, (available - block_h) // 2)

        # Solid opaque backing over grid region — kills ghost-bg dark-box bleed
        ImageDraw.Draw(img).rectangle([M, y_start, W - M, y_start + block_h], fill=(22, 14, 30))

        for i, feat in enumerate(amenities[:6]):
            col_ = i % 2
            row_ = i // 2
            fx   = M + col_ * (col_w + 16)
            fy   = y_start + row_ * (row_h + gap_h)

            # Dark panel behind each cell for visual weight
            img = paste_panel(img, fx, fy, col_w, row_h,
                              color=(22, 14, 30), alpha=255, radius=8)
            d   = ImageDraw.Draw(img)
            # Thin accent top border
            d.line([(fx + 8, fy + 2), (fx + col_w - 8, fy + 2)],
                   fill=ACCENT, width=2)
            # Glyph symbol — top-left, drawn as a PIL primitive (no font on
            # the system carries ◈◉◎◇✦◆ — both serif + Unicode fonts render
            # them as tofu boxes). Primitives guarantee the "amenity tile
            # symbol" the doc describes actually shows up.
            draw_glyph_symbol(d, fx + 18, fy + 16, i, size=24, color=ACCENT)
            # Feature name — directly under the glyph, left aligned
            feat_f = fB(17)
            d.text((fx + 20, fy + 64), feat, font=feat_f, fill=CREAM)

    dot_progress(d, 4)
    img = post_process(img)
    return img


def layout_proof(img, s):
    if IS_LIGHT_PALETTE:
        # EDITORIAL light layout — NO panels. Stats float on bright left negative
        # space as big serif numerals + thin gold hairline + tracked label.
        d   = ImageDraw.Draw(img)
        y   = TM

        # Headline — dark serif on bright top zone
        for line in s.get("headline", "").split("\n"):
            f = fD(74)
            d.text((M, y), line, font=f, fill=CREAM)
            y += _th(d, line, f) + 6
        y += 4
        d.line([(M, y), (M + 56, y)], fill=ACCENT, width=2)
        y += 40

        # STATS — left column, no box. Numeral / hairline / label rhythm.
        stats  = s.get("extra", {}).get("stats", [])
        col_w  = int((W - 2 * M) * 0.46)   # left ~46% — clears right-side model
        block_gap = 30
        for stat in stats[:4]:
            val = _sanitize(stat.get("value", ""))
            lbl = _sanitize(stat.get("label", "")).upper()

            sz = 66
            while sz > 30:
                if _tw(d, val, fD(sz)) < col_w:
                    break
                sz -= 4
            fv = fD(sz)
            d.text((M, y), val, font=fv, fill=CREAM)
            y += _th(d, val, fv) + 12

            d.line([(M, y), (M + col_w, y)], fill=ACCENT, width=1)
            y += 12
            draw_tracked(d, M, y, lbl, fSa(11), fill=SILVER, tracking=3)
            y += 18 + block_gap

        # BADGE bottom-center
        badge = s.get("badge", "").upper()
        bw    = tracked_width(d, badge, fSa(11), tracking=3)
        draw_tracked(d, (W - bw) // 2, H - BM - 8, badge,
                     fSa(11), fill=(*SILVER, 170), tracking=3)

        dot_progress(d, 5)
        img = post_process(img)
        return img

    # DARK PALETTE — glass tiles, editorial
    img = apply_gradient(img, start=0.20, end=1.0, peak=155)
    img = faint_index(img, 6)
    d   = ImageDraw.Draw(img)
    y   = TM

    for line in s.get("headline", "").split("\n"):
        f = fD(76)
        d.text((M, y), line, font=f, fill=CREAM)
        y += _th(d, line, f) + 8
    y += 8

    ornament_line(d, M, W - 2 * M, y)
    y += 32

    stats  = s.get("extra", {}).get("stats", [])
    tile_w = (W - 2 * M - 16) // 2
    gap_h  = 16
    tile_h = 190                       # capped — was stretched to fill, leaving dead space
    available = H - BM - 64 - y
    grid_h_   = 2 * tile_h + gap_h
    tile_y0   = y + max(0, (available - grid_h_) // 2)

    # Solid opaque backing over whole grid region — kills ghost-bg bleed
    # (no localized dark-box artifact in tile gaps). Uniform = reads as bg.
    grid_h = 2 * tile_h + gap_h
    ImageDraw.Draw(img).rectangle([M, tile_y0, W - M, tile_y0 + grid_h], fill=(24, 14, 34))

    for i, stat in enumerate(stats[:4]):
        col_ = i % 2
        row_ = i // 2
        tx   = M + col_ * (tile_w + 16)
        ty   = tile_y0 + row_ * (tile_h + gap_h)

        # Solid dark panel — fully opaque so ghost bg never bleeds through
        img = paste_panel(img, tx, ty, tile_w, tile_h, color=(24, 14, 34), alpha=255, radius=10)
        d   = ImageDraw.Draw(img)
        # Thin ACCENT top border line for visible tile edge
        d.line([(tx + 10, ty + 3), (tx + tile_w - 10, ty + 3)], fill=ACCENT, width=2)
        corner_marks(d, tx, ty, tile_w, tile_h, size=14, thick=2)
        # small glyph top-right — primitive shape, echoes S5 symbol language
        draw_glyph_symbol(d, tx + tile_w - 36, ty + 16, i, size=16, color=ACCENT)

        val = _sanitize(stat.get("value", ""))
        lbl = _sanitize(stat.get("label", "")).upper()

        # Arial Unicode (fSu) renders some glyphs (% ✓) thinner/dimmer than
        # ₹/★ — only route through fSu when the value actually needs its
        # special glyph coverage; otherwise use bold sans for even, punchy weight.
        needs_unicode = any(ch in val for ch in "₹★✓✔")
        font_fn = fSu if needs_unicode else fB
        sz = 72
        while sz > 32:
            f_val = font_fn(sz)
            if _tw(d, val, f_val) < tile_w - 36:
                break
            sz -= 4

        val_h = _th(d, val, font_fn(sz))
        val_y = ty + (tile_h - val_h - 36) // 2
        # CREAM for numbers — always high contrast regardless of palette accent lightness
        d.text((tx + 20, val_y), val, font=font_fn(sz), fill=CREAM)

        sep_y = ty + tile_h - 52
        d.line([(tx + 20, sep_y), (tx + tile_w - 20, sep_y)],
               fill=ACCENT, width=1)   # ACCENT separator line
        draw_tracked(d, tx + 20, sep_y + 12, lbl, fSa(11), fill=SILVER, tracking=2)

    badge = s.get("badge", "").upper()
    bw    = tracked_width(d, badge, fSa(11), tracking=3)
    draw_tracked(d, (W - bw) // 2, H - BM - 8, badge,
                 fSa(11), fill=(*SILVER, 160), tracking=3)

    dot_progress(d, 5)
    img = post_process(img)
    return img


def layout_cta(img, s):
    if IS_LIGHT_PALETTE:
        # Strong gradient from midpoint so text block is always readable
        img = apply_gradient(img, start=0.42, end=1.0, peak=130)
        img = faint_index(img, 7)
        d   = ImageDraw.Draw(img)

        y = GR_VT + 16

        # Thin accent rule
        d.line([(M, y), (M + 60, y)], fill=ACCENT, width=2)
        y += 20

        # Headline — cream on dark gradient
        for line in s.get("headline", "").split("\n"):
            f = fD(76)
            d.text((M, y), line, font=f, fill=TILE_TEXT)
            y += _th(d, line, f) + 8
        y += 10

        for line in s.get("body", "").split("\n"):
            d.text((M, y), line, font=fSa(16), fill=(*TILE_TEXT[:3], 200))
            y += 26
        y += 22

        # CTA BUTTON — ACCENT fill, white label
        highlight = s.get("highlight", "SHOP NOW").upper()
        f_btn = fB(15)
        btn_label_w = tracked_width(d, highlight, f_btn, tracking=4)
        btn_w = max(300, btn_label_w + 80)
        btn_h = 64
        btn_r = 32  # pill shape

        img = paste_panel(img, M, y, btn_w, btn_h, color=ACCENT, alpha=255, radius=btn_r)
        d   = ImageDraw.Draw(img)

        btn_label_x = M + (btn_w - btn_label_w) // 2
        btn_label_y = y + (btn_h - _th(d, highlight, f_btn)) // 2
        draw_tracked(d, btn_label_x, btn_label_y, highlight, f_btn,
                     fill=(255, 255, 255), tracking=4)
        y += btn_h + 28

        contact = s.get("extra", {}).get("contact", "")
        badge   = s.get("badge", "").upper()
        if contact:
            d.text((M, y), contact, font=fSa(12), fill=(*TILE_TEXT[:3], 200))
            y += 22
        if badge:
            d.text((M, y), badge, font=fSa(10), fill=(*TILE_TEXT[:3], 140))

        dot_progress(d, 6)
        img = post_process(img)
        return img

    # DARK PALETTE — full cinematic CTA
    img = apply_gradient(img, start=0.45, end=1.0, peak=155)
    # Left scrim — darkens the left text column so headline/body/contact stay
    # readable when a bright product fills the right side. Feathered = no box.
    img = apply_side_gradient(img, side="left", peak=150, reach=0.50)
    img = faint_index(img, 7)
    d   = ImageDraw.Draw(img)

    block_y = GR_VT + 16
    ornament_line(d, M, W - 2 * M, block_y)
    y = block_y + 36

    for line in s.get("headline", "").split("\n"):
        f = fD(76)
        d.text((M, y), line, font=f, fill=CREAM)
        y += _th(d, line, f) + 8
    y += 12

    for line in s.get("body", "").split("\n"):
        # Drop shadow — keeps body legible over bright product (no scrim box)
        for ox, oy in ((1, 1), (2, 2)):
            d.text((M + ox, y + oy), line, font=fSa(17), fill=(0, 0, 0))
        d.text((M, y), line, font=fSa(17), fill=CREAM)
        y += 26
    y += 24

    highlight = s.get("highlight", "SHOP NOW").upper()
    f_btn = fB(15)
    btn_label_w = tracked_width(d, highlight, f_btn, tracking=4)
    btn_w = max(320, btn_label_w + 80)
    btn_h = 72
    btn_r = 6

    img = paste_panel(img, M, y, btn_w, btn_h, color=ACCENT, alpha=255, radius=btn_r)
    d   = ImageDraw.Draw(img)
    corner_marks(d, M, y, btn_w, btn_h, size=12, color=CREAM, thick=2)

    btn_label_x = M + (btn_w - btn_label_w) // 2
    btn_label_y = y + (btn_h - _th(d, highlight, f_btn)) // 2
    draw_tracked(d, btn_label_x, btn_label_y, highlight, f_btn, fill=CREAM, tracking=4)
    y += btn_h + 24

    ornament_line(d, M, W - 2 * M, y)
    y += 22

    contact = s.get("extra", {}).get("contact", "")
    badge   = s.get("badge", "").upper()
    d.text((M, y),      contact, font=fSa(13), fill=BODY_COLOR)
    d.text((M, y + 24), badge,   font=fSa(11), fill=(*SILVER[:3], 120))

    dot_progress(d, 6)
    img = post_process(img)
    return img


LAYOUTS = {
    "hook":      layout_hook,
    "brand":     layout_brand,
    "context":   layout_context,
    "lifestyle": layout_lifestyle,
    "features":  layout_features,
    "proof":     layout_proof,
    "cta":       layout_cta,
}


def main():
    parser = argparse.ArgumentParser(description="Marketing Carousel Compositor v3")
    parser.add_argument("slides",     nargs="?", default="slides.json")
    parser.add_argument("output_dir", nargs="?", default=None)
    parser.add_argument("--palette",  default=None,
                        help=f"Palette name: {', '.join(PALETTES)}")
    args = parser.parse_args()

    slides_path = args.slides
    out_dir = args.output_dir or os.path.join(
        os.path.dirname(os.path.abspath(slides_path)), "carousel_output"
    )

    # Apply palette override (also reads 'palette' key from slides.json metadata)
    palette_name = args.palette
    if not palette_name:
        # Check if first slide has a palette hint
        try:
            with open(slides_path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                palette_name = data.get("palette")
                slides_list  = data.get("slides", [])
            else:
                slides_list  = data
                palette_name = None
        except Exception:
            slides_list = []
    else:
        with open(slides_path) as f:
            raw = json.load(f)
        slides_list = raw.get("slides", raw) if isinstance(raw, dict) else raw

    if palette_name:
        _apply_palette(palette_name)

    os.makedirs(out_dir, exist_ok=True)

    with open(slides_path) as f:
        raw = json.load(f)
    slides = raw.get("slides", raw) if isinstance(raw, dict) else raw

    for s in slides:
        idx  = s.get("index", 1)
        role = s.get("role", "hook")
        url  = s.get("background_url", "")
        print(f"[{idx}/{len(slides)}] {role} — rendering...")

        try:
            img = load_bg(url)
        except Exception as e:
            print(f"  ! bg load failed: {e} — using solid BG")
            img = Image.new("RGB", (W, H), BG)

        fn  = LAYOUTS.get(role, layout_hook)
        img = fn(img, s)

        out_path = os.path.join(out_dir, f"slide_{idx:02d}_{role}.jpg")
        img.save(out_path, "JPEG", quality=94)
        print(f"  ✓ {out_path}")

    print(f"\nDone — {len(slides)} slides → {out_dir}/")


if __name__ == "__main__":
    main()
