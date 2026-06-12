# LinkedIn Automation Project

## Project Summary
Lead mining + outreach campaign automation for B2B clients.

## Tech Stack
- Python 3.x, requests, pandas
- Google Sheets API (gspread)
- Telegram Bot API (status alerts)
- LinkedIn helper/scraper API
- OpenRouter (message personalization)

## Key Rules
- Rate limit: max 30 actions/hour
- Always check is_connected before sending DM
- Log every action to Google Sheets with timestamp
- Token expiry check runs at 02:30 UTC via Telegram

## Known Issues
- LinkedIn token expires every ~30 days, manual refresh needed

## TODO
- [ ] Auto token refresh flow
- [ ] A/B test message templates
