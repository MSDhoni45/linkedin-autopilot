"""Generate Influnexus brand assets: wordmark + star-lattice pattern tile."""
import os, math
from PIL import Image, ImageDraw, ImageFont

OUT = os.path.dirname(os.path.abspath(__file__))

# ===== 1. Star-lattice pattern tile (seamless) =====
# Based on the 8-point star / cross Islamic geometric motif in the logo
TILE = 240
def build_pattern(tile=TILE, stroke=(255, 255, 255, 70), bg=(0, 0, 0, 255)):
    img = Image.new("RGBA", (tile, tile), bg)
    d = ImageDraw.Draw(img)
    cx, cy = tile / 2, tile / 2
    r = tile * 0.46
    # 8-point star = two overlaid squares rotated 45°
    def star(cx, cy, r, rot=0):
        pts1, pts2 = [], []
        for i in range(4):
            a = math.radians(rot + i * 90)
            pts1.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            a2 = math.radians(rot + 45 + i * 90)
            pts2.append((cx + r * math.cos(a2), cy + r * math.sin(a2)))
        d.line(pts1 + [pts1[0]], fill=stroke, width=1)
        d.line(pts2 + [pts2[0]], fill=stroke, width=1)
    # Draw star at every quadrant + corners for seamless tiling
    for ox, oy in [(0, 0), (tile, 0), (0, tile), (tile, tile), (tile/2, tile/2)]:
        star(ox, oy, r)
    return img

pattern = build_pattern()
pattern.save(os.path.join(OUT, "pattern_tile.png"))
print("Saved pattern_tile.png")

# Full 1080 pattern canvas
full = Image.new("RGBA", (1080, 1080), (0, 0, 0, 255))
for x in range(0, 1080, TILE):
    for y in range(0, 1080, TILE):
        full.alpha_composite(pattern, (x, y))
full.convert("RGB").save(os.path.join(OUT, "pattern_1080.png"))
print("Saved pattern_1080.png")

# ===== 2. Wordmark (white on transparent) =====
# Approximation using a clean geometric sans (Futura / Helvetica Neue)
WM_W, WM_H = 1200, 260
wm = Image.new("RGBA", (WM_W, WM_H), (0, 0, 0, 0))
d = ImageDraw.Draw(wm)

def load_font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()

# Bold "Influ" + light "nexus" to mirror the logo's mixed weight
bold = load_font([
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Futura.ttc",
], 180)
light = load_font([
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Futura.ttc",
], 160)

def tl(d, t, f):
    try: return int(d.textlength(t, font=f))
    except: return d.textbbox((0, 0), t, font=f)[2]

t1, t2 = "Influ", "nexus"
w1 = tl(d, t1, bold)
w2 = tl(d, t2, light)
total = w1 + w2
x0 = (WM_W - total) // 2
y0 = 30
d.text((x0, y0), t1, font=bold, fill=(255, 255, 255, 255))
d.text((x0 + w1, y0 + 10), t2, font=light, fill=(255, 255, 255, 255))
wm.save(os.path.join(OUT, "influnexus_wordmark.png"))
print("Saved influnexus_wordmark.png")

# ===== 3. Full 1080 brand cover (pattern + wordmark) =====
cover = full.copy()
wm_resized = wm.resize((720, 156), Image.LANCZOS)
cover.alpha_composite(wm_resized, ((1080 - 720) // 2, (1080 - 156) // 2))
cover.convert("RGB").save(os.path.join(OUT, "influnexus_logo.png"))
print("Saved influnexus_logo.png (brand cover)")
