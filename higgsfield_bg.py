"""
higgsfield_bg.py — Higgsfield-ONLY carousel background generator.

Uses BrowserImageGenerator from ~/video-autopilot (shared session + credits).
NO fallback — if Higgsfield fails, the carousel job aborts with an actionable
Telegram alert so the user re-logs in immediately.

Model chain: nano-banana(FREE) → nano-banana-pro-2(2cr) → gpt-2.0(2cr).
"""
import time
import json
import os
import sys
import shutil
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
HERE       = Path(__file__).parent
VA_DIR     = Path.home() / "video-autopilot"   # shared session + credits live here
IMAGES_DIR = HERE / "generated_bg"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

# ── Higgsfield session ───────────────────────────────────────────────────────
HF_STATE_FILE = VA_DIR / ".higgsfield_state.json"


class HiggsfieldSessionError(RuntimeError):
    """Raised when Higgsfield session is missing or expired. Caller surfaces to Telegram."""
    pass


def check_session() -> tuple[bool, str]:
    """Verify Higgsfield session is present + auth cookies not expired.
    Returns (ok, reason)."""
    if not HF_STATE_FILE.exists():
        return False, "Higgsfield session file missing. Run: cd ~/video-autopilot && python3.11 login_save.py"
    try:
        d = json.loads(HF_STATE_FILE.read_text())
        cookies = d.get("cookies", [])
        skip = {"__cf_bm", "cf_clearance", "_cfuvid"}
        exps = [c.get("expires", -1) for c in cookies
                if c.get("expires", -1) > 0 and c.get("name") not in skip]
        if not exps:
            return True, "session ok (no auth cookie expiry meta)"
        earliest = min(exps)
        days_left = (earliest - time.time()) / 86400
        if days_left < 0:
            return False, f"Higgsfield session EXPIRED {-days_left:.1f}d ago. Run: cd ~/video-autopilot && python3.11 login_save.py"
        return True, f"session ok ({days_left:.1f}d left)"
    except Exception as e:
        return False, f"Higgsfield session corrupt: {e}. Re-login."


# ── Higgsfield model priority chain ──────────────────────────────────────────
# 1. nano-banana          → FREE (0 credits) — always try first
# 2. nano-banana-pro-2    → 2 credits — if free model gives bad/no result
# 3. gpt-2.0              → 2 credits — alternative paid option
HF_MODEL_CHAIN = [
    ("nano-banana",       0),  # FREE unlimited — always try first
    ("nano-banana-pro-2", 2),  # 2cr fallback if free fails
    ("gpt-2.0",           2),  # 2cr alternative fallback
]
HF_SLIDES             = 7
MAX_CREDITS_PER_IMAGE = 2     # Hard cap: 0cr free first, max 2cr paid fallback per image

# Default cost estimate (assumes free model works for all 7)
HF_CREDITS_EACH = 0   # will be updated per-slide
HF_TOTAL        = 0   # best case: 0 credits (free model)


def _credits():
    """Return credits module from video-autopilot."""
    if str(VA_DIR) not in sys.path:
        sys.path.insert(0, str(VA_DIR))
    import credits as _cr
    return _cr


def _hf_generator():
    """Return BrowserImageGenerator instance configured with video-autopilot paths."""
    if str(VA_DIR) not in sys.path:
        sys.path.insert(0, str(VA_DIR))

    # Patch IMAGES_DIR so downloaded images land in linkedin-autopilot
    import higgsfield_image as _hfi
    _hfi.IMAGES_DIR = str(IMAGES_DIR)

    from higgsfield_image import BrowserImageGenerator
    return BrowserImageGenerator()


def generate_bg_higgsfield(prompt: str, role: str, slide_idx: int) -> tuple[Path | None, str, int]:
    """
    Try each model in HF_MODEL_CHAIN in order.
    Returns (local Path | None, model_used, credits_charged).
    Credits are charged here via override_cost so cap is always respected.
    """
    cr = _credits()
    gen = _hf_generator()

    for model, cost in HF_MODEL_CHAIN:
        try:
            print(f"[HF-BG]   trying {model} ({cost} credits)...")
            # Charge before attempting (refund on failure)
            if cost > 0:
                ok, _ = cr.charge(model, "image", override_cost=min(cost, MAX_CREDITS_PER_IMAGE))
                if not ok:
                    print(f"[HF-BG]   credit cap hit for {model}, skipping")
                    continue
            paths = gen.generate(prompt, model=model, count=1)
            if not paths:
                print(f"[HF-BG]   {model} returned no paths")
                if cost > 0:
                    cr.refund(model, "image")
                continue
            src = Path(paths[0])
            dst = IMAGES_DIR / f"bg_{slide_idx:02d}_{role}.png"
            shutil.copy2(src, dst)
            print(f"[HF-BG]   ✓ {dst.name} [{model}, {cost}cr]")
            return dst, model, cost
        except Exception as e:
            print(f"[HF-BG]   {model} failed: {e}")
            if cost > 0:
                try:
                    cr.refund(model, "image")
                except Exception:
                    pass

    return None, "failed", 0


def estimate_credits(slides: int = HF_SLIDES) -> dict:
    """
    Return cost estimate before generation.
    Best case = 0 (all free). Worst case = slides × 2 (all paid fallback).
    """
    return {
        "best_case":  0,
        "worst_case": slides * MAX_CREDITS_PER_IMAGE,
        "model_chain": [f"{m}({c}cr)" for m, c in HF_MODEL_CHAIN],
        "slides": slides,
    }


def generate_backgrounds_higgsfield(
    slides: list[dict],
    role_prompts: dict,
    progress_cb=None,
) -> tuple[list[dict], dict]:
    """
    Generate all backgrounds via Higgsfield model chain — HARD FAIL on session loss.
    Per-slide: nano-banana(free) → nano-banana-pro-2(2cr) → gpt-2.0(2cr).
    No Pollinations fallback. Raises HiggsfieldSessionError if session dead.
    """
    ok, reason = check_session()
    if not ok:
        msg = f"🚨 HIGGSFIELD SESSION DOWN — {reason}"
        if progress_cb:
            progress_cb(msg)
        raise HiggsfieldSessionError(msg)

    if progress_cb:
        est = estimate_credits(len(slides))
        progress_cb(
            f"🎨 Higgsfield ONLY — generating {len(slides)} backgrounds\n"
            f"   Chain: nano-banana(FREE) → nano-banana-pro-2(2cr) → gpt-2.0(2cr)\n"
            f"   Best case: 0 credits | Worst case: {est['worst_case']} credits"
        )

    updated       = []
    hf_used       = 0
    failed_idxs   = []
    models_used   = set()

    for i, slide in enumerate(slides):
        role   = slide.get("role", "hook")
        prompt = role_prompts.get(role, role_prompts.get("hook", "luxury architecture, no text"))
        idx    = i + 1

        print(f"[HF-BG] Slide {idx}/{len(slides)} ({role})...")
        path, model_used, credits_used = generate_bg_higgsfield(prompt, role, idx)

        if path:
            hf_used += credits_used
            models_used.add(model_used)
            s = dict(slide)
            s["background_url"] = str(path)
            updated.append(s)
            print(f"[HF-BG]  ✓ {path.name} [{model_used}]")
        else:
            failed_idxs.append(idx)
            print(f"[HF-BG]  ✗ Slide {idx} — ALL Higgsfield models failed")

    if failed_idxs:
        msg = (
            f"🚨 HIGGSFIELD model chain failed for slides {failed_idxs}.\n"
            f"Likely cause: session expired mid-run or model API down.\n"
            f"Fix: cd ~/video-autopilot && python3.11 login_save.py"
        )
        raise HiggsfieldSessionError(msg)

    cr_data    = _credits()._load()
    models_str = "+".join(sorted(models_used)) if models_used else "nano-banana"
    cost_info = {
        "hf_credits_used":  hf_used,
        "hf_credits_total": cr_data.get("used", 0),
        "bg_source":        f"Higgsfield/{models_str} ({hf_used} credits)",
        "bg_cost_usd":      0.0,
    }
    return updated, cost_info
