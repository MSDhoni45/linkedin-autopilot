"""
Email sender — Gmail SMTP.
Requires in .env:
  GMAIL_USER=you@gmail.com
  GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx   (create at myaccount.google.com/apppasswords)
  INBOX_EMAIL=where-to-send-leads@example.com
"""
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

GMAIL_USER = os.getenv("GMAIL_USER", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
INBOX_EMAIL = os.getenv("INBOX_EMAIL", GMAIL_USER)


def send_email(subject: str, html_body: str, to: str = None) -> bool:
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        print("[Email] Missing GMAIL_USER or GMAIL_APP_PASSWORD — skipping")
        return False
    target = to or INBOX_EMAIL
    msg = MIMEMultipart("alternative")
    msg["From"] = f"LinkedIn Autopilot <{GMAIL_USER}>"
    msg["To"] = target
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(GMAIL_USER, GMAIL_APP_PASSWORD.replace(" ", ""))
            s.sendmail(GMAIL_USER, [target], msg.as_string())
        print(f"[Email] Sent '{subject}' -> {target}")
        return True
    except Exception as e:
        print(f"[Email] Send failed: {e}")
        return False
