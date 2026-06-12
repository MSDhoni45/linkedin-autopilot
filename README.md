# linkedin-autopilot

Automated LinkedIn content engine — researches trending topics, generates long-form posts + editorial carousels via LLM, ships them through a Telegram approval gate, and publishes to LinkedIn on a schedule.

Built by [Rohit Kumar](https://github.com/MSDhoni45) / [Influnexus](https://influnexus.com).

---

## What it does

- **Topic research** — Reddit (PRAW) + Google Trends (pytrends) + RSS feeds
- **Long-form post generation** — Anthropic Claude / Gemini
- **Editorial carousel generation** — 7-slide multi-image PDFs (Pillow + ReportLab)
  - Marketing carousels (product / beauty / lifestyle)
  - Real-estate carousels (luxury architecture, 16 palettes × 5 layouts)
  - AI/Tech carousels (news-insight framing)
- **Image backgrounds** — Higgsfield AI (free `nano-banana` → `nano-banana-pro-2` → `gpt-2.0` cascade, 0–2 credits per image)
- **Approval gate** — Telegram bot (`/postnow`, `/newcarousel`, approve / regen / skip)
- **Publishing** — LinkedIn OAuth2 (text + document/carousel)
- **Monitoring** — comment monitor, lead detector, email reports, health endpoint
- **Scheduler** — APScheduler with SQLite jobstore (catches up missed slots after sleep)

Default slots: 8:30 AM / 4:30 PM / 12:30 AM IST.

---

## Architecture

```
main.py                  scheduler entry point (APScheduler + SQLite jobstore)
content_generator.py     post + carousel copy via LLM
carousel_generator.py    long-form PDF slide rendering
marketing_pipeline.py    product/marketing carousel pipeline
real_estate_pipeline.py  luxury real-estate carousel pipeline
ai_tech_pipeline.py      AI/tech news-insight carousel pipeline
marketing_compositor.py  Pillow compositor (typography + glassmorphism + grain)
real_estate_compositor.py luxury real-estate compositor (16 palettes × 5 layouts)
higgsfield_bg.py         Higgsfield-only background gen (nano-banana cascade)
topic_research.py        Reddit + Trends + RSS topic picker
linkedin_client.py       LinkedIn OAuth2 + document upload
telegram_bot.py          approval bot (polling)
database.py              SQLite helpers
comment_monitor.py       monitors post comments
lead_detector.py         detects + scores leads from comments
health.py                health-check endpoint
```

---

## Setup

### 1. Prereqs

- macOS or Linux
- Python **3.11** (3.9 ships with macOS but lacks PIL features used)
- A Higgsfield session saved by `video-autopilot/login_save.py` (shared with [video-autopilot](https://github.com/MSDhoni45/video-autopilot))

### 2. Install

```bash
git clone https://github.com/MSDhoni45/linkedin-autopilot.git
cd linkedin-autopilot
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure

```bash
cp .env.example .env
# fill in Anthropic / Gemini / LinkedIn / Telegram / Reddit keys
python3.11 auth_setup.py    # walks LinkedIn OAuth and writes LINKEDIN_ACCESS_TOKEN
```

### 4. Run

```bash
# one-off smoke test
python3.11 main.py --once

# scheduler (foreground)
python3.11 main.py

# via Telegram once bot is running
/postnow         # generate + queue a text post
/newcarousel     # generate + queue a marketing carousel
```

### 5. Deploy (macOS launchd example)

A sample plist lives at `~/Library/LaunchAgents/com.influnexus.linkedin-autopilot.plist`.

```bash
launchctl load ~/Library/LaunchAgents/com.influnexus.linkedin-autopilot.plist
```

---

## Higgsfield image cascade

Per slide:

| Priority | Model              | Credits | Notes                              |
|----------|--------------------|---------|------------------------------------|
| 1        | nano-banana        | 0       | Free, always tried first           |
| 2        | nano-banana-pro-2  | 2       | Fallback if free model fails       |
| 3        | gpt-2.0            | 2       | Alternative paid fallback          |

Hard cap: ≤2 credits per image (enforced in `credits.py charge()`).
If the Higgsfield session is dead, the job hard-fails and pings Telegram with a re-login command — no silent degradation.

---

## License

MIT — see [LICENSE](./LICENSE).

---

## Disclaimer

This is personal automation tooling open-sourced as-is. LinkedIn / Telegram / Reddit API usage is subject to those platforms' Terms of Service. You are responsible for compliance with rate limits, automation policies, and content rules on every platform you connect.
