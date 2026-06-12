#!/usr/bin/env python3
"""
carousel_preflight.py — Pre-generation credit check + background text detection

Usage:
  python3.11 carousel_preflight.py --check-credits          # balance + cost estimate
  python3.11 carousel_preflight.py --check-images DIR       # scan PNGs/JPGs for baked-in text
  python3.11 carousel_preflight.py --full slides.json DIR   # credits + image scan

Credit costs (Higgsfield estimates):
  nano_banana       ~0.5–1.0 cr
  nano_banana_2      1.5 cr  (default)
  nano_banana_pro    2.0 cr  (hero)
  gpt_image_2       ~2.0–3.0 cr
"""

import os, sys, json, argparse, urllib.request

# ── CREDIT COSTS ──────────────────────────────────────────────────────────────
COSTS = {
    "nano_banana":     0.0,   # FREE — unlimited, always try first
    "nano_banana_2":   2.0,   # Fallback A — user must approve
    "nano_banana_pro": 2.0,   # Legacy — use nano_banana_2 instead
    "gpt_image_2":     2.0,   # Fallback B — user must approve + text warning
}
PLAN_MONTHLY = 6000  # credits/month on current Higgsfield plan


# ── CREDIT CHECK ──────────────────────────────────────────────────────────────
def check_credits(slides_plan: list[dict] | None = None):
    """
    Display Higgsfield credit balance + estimated cost for planned slides.
    slides_plan: list of {role, model} dicts. If None, uses 7-slide default.
    """
    try:
        from credits import get_balance  # video-autopilot credits.py
        bal = get_balance()
        print(f"\n💳 Higgsfield balance: {bal:.1f} credits")
    except Exception:
        print("\n⚠  Could not read Higgsfield balance automatically.")
        print("   Run: python3.11 ~/video-autopilot/credits.py status")
        bal = None

    # Default plan: ALL slides use nano_banana — FREE, unlimited, always try first
    if slides_plan is None:
        slides_plan = [
            {"role": "hook",      "model": "nano_banana"},
            {"role": "brand",     "model": "nano_banana"},
            {"role": "context",   "model": "nano_banana"},
            {"role": "lifestyle", "model": "nano_banana"},
            {"role": "features",  "model": "nano_banana"},
            {"role": "proof",     "model": "nano_banana"},
            {"role": "cta",       "model": "nano_banana"},
        ]

    total_cost = sum(COSTS.get(s["model"], 2.0) for s in slides_plan)
    is_free = total_cost == 0.0

    print(f"\n📋 Planned carousel — {len(slides_plan)} slides:")
    for i, s in enumerate(slides_plan, 1):
        cost = COSTS.get(s["model"], 2.0)
        cost_str = "FREE" if cost == 0 else f"~{cost:.0f} cr"
        print(f"   Slide {i:02d} ({s['role']:<12}) — {s['model']:<20} {cost_str}")

    if is_free:
        print(f"\n   Estimated total cost: 0 credits ✨ FREE RUN")
    else:
        print(f"\n   Estimated total cost: ~{total_cost:.0f} credits")

    if bal is not None:
        remaining = bal - total_cost
        if is_free:
            print(f"   Balance after:        {bal:.1f} credits (unchanged — free run)")
            print(f"\n✅ FREE run — no credits spent. Proceed? Show user and get yes.")
        else:
            print(f"   Balance after:        ~{remaining:.1f} credits")
            if bal < total_cost:
                print(f"\n🚨 BLOCKED: Balance ({bal:.1f} cr) insufficient for {total_cost:.0f} cr job.")
                print(f"   → Fall back to nano_banana (FREE) or recharge.")
                return False
            else:
                print(f"\n⚠  PAID RUN — {total_cost:.0f} credits will be spent.")
                print(f"   Show user this cost and get explicit YES before generating.")
    else:
        if is_free:
            print(f"\n✅ FREE run (nano_banana) — 0 credits. Verify balance and proceed.")
        else:
            print(f"\n⚠  PAID RUN — ~{total_cost:.0f} credits. Verify balance manually first.")

    return True


# ── TEXT DETECTION ────────────────────────────────────────────────────────────
def detect_text_in_image(img_path: str) -> dict:
    """
    Detect baked-in text in a background image using multiple heuristics.
    Returns: {path, has_text, confidence, reason}
    """
    from PIL import Image, ImageFilter
    import statistics

    result = {"path": img_path, "has_text": False, "confidence": 0, "reason": "clean"}

    try:
        img = Image.open(img_path).convert("L")  # grayscale
    except Exception as e:
        return {**result, "reason": f"load error: {e}"}

    # Heuristic 1: Edge density (text creates sharp horizontal edges)
    edges = img.filter(ImageFilter.FIND_EDGES)
    pixels = list(edges.getdata())
    total = len(pixels)
    bright_edges = sum(1 for p in pixels if p > 80)
    edge_ratio = bright_edges / total

    # Heuristic 2: Horizontal run-length variance (text = many short horizontal bright runs)
    w, h = img.size
    horiz_runs = []
    for row in range(0, h, 8):
        run = 0
        for col in range(w):
            px = img.getpixel((col, row))
            if px > 128:
                run += 1
            elif run > 0:
                horiz_runs.append(run)
                run = 0

    variance = statistics.variance(horiz_runs) if len(horiz_runs) > 10 else 0
    short_runs = sum(1 for r in horiz_runs if 4 < r < 60)
    short_ratio = short_runs / len(horiz_runs) if horiz_runs else 0

    # Score
    score = 0
    reasons = []
    if edge_ratio > 0.12:
        score += 40
        reasons.append(f"high edge density ({edge_ratio:.2%})")
    if short_ratio > 0.45:
        score += 35
        reasons.append(f"text-like horizontal runs ({short_ratio:.2%})")
    if variance > 800:
        score += 25
        reasons.append(f"high run-length variance ({variance:.0f})")

    # Try pytesseract if available (best signal)
    try:
        import pytesseract
        text = pytesseract.image_to_string(img, config="--psm 11 --oem 3").strip()
        words = [w for w in text.split() if len(w) >= 3]
        if len(words) >= 2:
            score += 60
            reasons.append(f"OCR found {len(words)} words: {' '.join(words[:5])!r}")
    except ImportError:
        pass  # pytesseract optional

    confidence = min(score, 100)
    has_text   = confidence >= 50

    return {
        "path":       img_path,
        "has_text":   has_text,
        "confidence": confidence,
        "reason":     "; ".join(reasons) if reasons else "clean",
    }


def scan_directory(img_dir: str):
    """Scan all PNGs/JPGs in directory for baked-in text."""
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    files = sorted(
        f for f in os.listdir(img_dir)
        if os.path.splitext(f)[1].lower() in exts
    )

    if not files:
        print(f"No images found in {img_dir}")
        return []

    print(f"\n🔍 Scanning {len(files)} images for baked-in text...\n")
    flagged = []

    for fname in files:
        path   = os.path.join(img_dir, fname)
        result = detect_text_in_image(path)
        status = "🚨 TEXT DETECTED" if result["has_text"] else "✅ clean"
        conf   = result["confidence"]
        print(f"  {status:20s} [{conf:3d}%] {fname}")
        if result["reason"] != "clean":
            print(f"                            └─ {result['reason']}")
        if result["has_text"]:
            flagged.append(fname)

    print()
    if flagged:
        print(f"⚠  {len(flagged)} image(s) with possible baked-in text:")
        for f in flagged:
            print(f"   → Regenerate: {f}  (use nano_banana_2)")
    else:
        print("✅ All backgrounds appear text-free — safe to run compositor.")

    return flagged


# ── MAIN ──────────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(description="Carousel preflight: credits + text detection")
    p.add_argument("--check-credits", action="store_true",
                   help="Check Higgsfield balance + cost estimate")
    p.add_argument("--check-images",  metavar="DIR",
                   help="Scan image directory for baked-in text")
    p.add_argument("--slides",        metavar="SLIDES_JSON",
                   help="slides.json to read model plan from")
    p.add_argument("--full",          nargs=2, metavar=("SLIDES_JSON", "IMG_DIR"),
                   help="Run both credit check and image scan")
    args = p.parse_args()

    if args.full:
        slides_json, img_dir = args.full
        slides_plan = None
        if os.path.exists(slides_json):
            with open(slides_json) as f:
                raw = json.load(f)
            slides_list = raw.get("slides", raw) if isinstance(raw, dict) else raw
            slides_plan = [
                {"role": s.get("role", "hook"), "model": s.get("model", "nano_banana")}
                for s in slides_list
            ]
        ok = check_credits(slides_plan)
        if not ok:
            sys.exit(1)
        flagged = scan_directory(img_dir)
        if flagged:
            sys.exit(2)
        sys.exit(0)

    if args.check_credits:
        slides_plan = None
        if args.slides and os.path.exists(args.slides):
            with open(args.slides) as f:
                raw = json.load(f)
            slides_list = raw.get("slides", raw) if isinstance(raw, dict) else raw
            slides_plan = [
                {"role": s.get("role", "hook"), "model": s.get("model", "nano_banana")}
                for s in slides_list
            ]
        check_credits(slides_plan)

    if args.check_images:
        scan_directory(args.check_images)


if __name__ == "__main__":
    main()
