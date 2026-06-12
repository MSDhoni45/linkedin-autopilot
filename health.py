"""Daily health checks: OpenRouter credit + LinkedIn token validity.
Alerts via Telegram when action is needed. Called from scheduler once/day."""
import os
import requests


def check_openrouter_credits(alert_below: float = 2.0) -> tuple[bool, float]:
    """Return (ok, remaining_usd). Alerts via Telegram if remaining < alert_below."""
    key = os.getenv("OPENROUTER_API_KEY", "")
    if not key:
        return False, 0.0
    try:
        r = requests.get(
            "https://openrouter.ai/api/v1/credits",
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
        if r.status_code != 200:
            return False, 0.0
        d = r.json().get("data", {})
        total = float(d.get("total_credits", 0))
        used = float(d.get("total_usage", 0))
        remaining = total - used
        return remaining >= alert_below, remaining
    except Exception as e:
        print(f"[Health] OpenRouter check failed: {e}")
        return False, 0.0


_TOKEN_AGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".token_created_at")
_TOKEN_TTL_DAYS = 60  # LinkedIn OAuth tokens live 60 days


def record_token_creation():
    """Call when a new token is saved. Writes creation timestamp for expiry tracking."""
    import datetime as _dt
    with open(_TOKEN_AGE_FILE, "w") as f:
        f.write(_dt.datetime.utcnow().isoformat())


def days_until_token_expiry():
    """Return days remaining, or None if no age file exists."""
    import datetime as _dt
    if not os.path.exists(_TOKEN_AGE_FILE):
        return None
    try:
        created = _dt.datetime.fromisoformat(open(_TOKEN_AGE_FILE).read().strip())
        expires = created + _dt.timedelta(days=_TOKEN_TTL_DAYS)
        return max((expires - _dt.datetime.utcnow()).days, 0)
    except Exception:
        return None


def check_linkedin_token():
    """Return (valid, days_remaining). Calls /v2/userinfo to verify live."""
    token = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
    if not token:
        return False, 0
    try:
        r = requests.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        return r.status_code == 200, days_until_token_expiry()
    except Exception as e:
        print(f"[Health] LinkedIn check failed: {e}")
        return False, None


def check_buffer_token():
    """Return True if Buffer token can reach the API."""
    try:
        import buffer_client
        if not buffer_client.enabled():
            return False
        buffer_client.get_organization_id()
        return True
    except Exception:
        return False


def run_health_check():
    from telegram_bot import send_notification
    msgs = []
    good = []

    # OpenRouter credits
    ok_cr, remaining = check_openrouter_credits(alert_below=2.0)
    if not ok_cr:
        msgs.append(f"⚠️ OPENROUTER LOW: ${remaining:.2f} left.\nTop up → openrouter.ai/settings/keys")
    else:
        good.append(f"OpenRouter ${remaining:.2f}")
    print(f"[Health] OpenRouter: ${remaining:.2f} remaining (ok={ok_cr})")

    # LinkedIn token
    ok_li, days_left = check_linkedin_token()
    if not ok_li:
        msgs.append(
            "🚨 LINKEDIN TOKEN EXPIRED — ALL POSTS STOPPED.\n"
            "Run: cd ~/linkedin-autopilot && python3.11 auth_setup.py\n"
            "Then paste new token in .env and restart."
        )
    elif days_left is not None and days_left <= 7:
        msgs.append(
            f"⚠️ LINKEDIN TOKEN EXPIRES IN {days_left} DAYS — renew now.\n"
            "cd ~/linkedin-autopilot && python3.11 auth_setup.py"
        )
    elif days_left is None:
        # First run after this fix — start tracking from now (conservative: assume Apr 19)
        import datetime as _dt
        with open(_TOKEN_AGE_FILE, "w") as f:
            f.write("2026-04-19T00:00:00")
        good.append(f"LinkedIn token ok (set expiry: Jun 18)")
    else:
        good.append(f"LinkedIn token ({days_left}d left)")
    print(f"[Health] LinkedIn token: ok={ok_li}, days_left={days_left}")

    # Higgsfield session (cookies-based, expires silently → image gen breaks)
    try:
        import json as _json, time as _time, pathlib as _pl
        hf_state = _pl.Path.home() / "video-autopilot" / ".higgsfield_state.json"
        if hf_state.exists():
            d = _json.loads(hf_state.read_text())
            cookies = d.get("cookies", [])
            # Ignore short-lived rotating cookies (cf_bm = Cloudflare, hourly)
            _SKIP = {"__cf_bm", "cf_clearance", "_cfuvid"}
            exps = [c.get("expires", -1) for c in cookies
                    if c.get("expires", -1) > 0 and c.get("name") not in _SKIP]
            if exps:
                earliest = min(exps)
                days_left = (earliest - _time.time()) / 86400
                if days_left < 0:
                    msgs.append(
                        f"🚨 HIGGSFIELD SESSION EXPIRED ({-days_left:.1f}d ago) — image gen broken.\n"
                        "Re-login: cd ~/video-autopilot && python3.11 login_save.py"
                    )
                elif days_left < 3:
                    msgs.append(
                        f"⚠️ HIGGSFIELD SESSION EXPIRES IN {days_left:.1f} DAYS — re-login soon.\n"
                        "cd ~/video-autopilot && python3.11 login_save.py"
                    )
                else:
                    good.append(f"Higgsfield session ({days_left:.0f}d left)")
                print(f"[Health] Higgsfield: {days_left:.1f}d left")
            else:
                good.append("Higgsfield session (no expiry meta)")
        else:
            msgs.append("⚠️ HIGGSFIELD STATE FILE MISSING — image gen will fail.")
    except Exception as _hfe:
        print(f"[Health] Higgsfield check error: {_hfe}")

    # Buffer token
    ok_buf = check_buffer_token()
    if not ok_buf:
        msgs.append("⚠️ BUFFER TOKEN INVALID — company page dark.\nSend /refreshbuffer for steps.")
    else:
        good.append("Buffer ok")
    print(f"[Health] Buffer: ok={ok_buf}")

    if msgs:
        send_notification("🔴 HEALTH ALERT\n\n" + "\n\n".join(msgs))
    else:
        print(f"[Health] All OK: {', '.join(good)}")


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv(override=True)
    run_health_check()
