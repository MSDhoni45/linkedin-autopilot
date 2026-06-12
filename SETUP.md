# LinkedIn Autopilot — Setup Guide

## Step 1: Install dependencies

```bash
cd linkedin-autopilot
pip install -r requirements.txt
```

---

## Step 2: Get your API credentials

### A. Anthropic API Key
1. Go to https://console.anthropic.com
2. Create an API key
3. Copy it

### B. LinkedIn API (takes ~10 minutes)
1. Go to https://www.linkedin.com/developers/apps
2. Click **Create App**
3. Fill in:
   - App name: `LinkedIn Autopilot`
   - LinkedIn Page: select your company page (Nexus)
   - App logo: upload any image
4. Click **Create App**
5. Go to **Auth** tab → copy **Client ID** and **Client Secret**
6. Under **OAuth 2.0 settings**, add Redirect URL: `http://localhost:8080/callback`
7. Go to **Products** tab → request access to:
   - **Share on LinkedIn** (for posting)
   - **Sign In with LinkedIn using OpenID Connect** (for profile access)

### C. Reddit API (takes 2 minutes)
1. Go to https://www.reddit.com/prefs/apps
2. Click **Create another app**
3. Choose **script**
4. Name: `linkedin-autopilot`
5. Redirect URI: `http://localhost:8080`
6. Click **Create app**
7. Copy **client ID** (under app name) and **secret**

---

## Step 3: Configure .env

```bash
cp .env.example .env
```

Edit `.env` and fill in all values (except the LinkedIn token fields — those come next).

---

## Step 4: Authenticate with LinkedIn

```bash
python auth_setup.py
```

This opens your browser, you log in, and your access token is saved to `.env` automatically.

---

## Step 5: Run the autopilot

```bash
python main.py
```

The bot will:
- Post immediately on startup, then every 8 hours
- Check and reply to comments every 30 minutes

---

## Step 6: Run as a background service (optional)

To keep it running 24/7:

```bash
# Using nohup
nohup python main.py > autopilot.log 2>&1 &

# Or using screen
screen -S autopilot
python main.py
# Ctrl+A, D to detach
```

---

## Customization

| What | Where |
|------|-------|
| Your niche/topics | `NICHE=` in `.env` |
| Post schedule | `hour="0,8,16"` in `main.py` |
| Brand colors | Top of `carousel_generator.py` |
| Post tone/style | `POST_SYSTEM` prompt in `content_generator.py` |
| Subreddits to watch | `SUBREDDITS` list in `topic_research.py` |
