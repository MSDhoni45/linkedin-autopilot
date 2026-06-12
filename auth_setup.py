"""
Run this ONCE to get your LinkedIn access token.
Usage: python auth_setup.py
"""
import os
import webbrowser
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID = os.getenv("LINKEDIN_CLIENT_ID")
CLIENT_SECRET = os.getenv("LINKEDIN_CLIENT_SECRET")
REDIRECT_URI = "http://localhost:8080/callback"
# Scopes must match products enabled in your LinkedIn Developer App.
# Default: openid profile email w_member_social — works with "Sign In with LinkedIn" product.
# For r_basicprofile/r_member_social you need "Share on LinkedIn" + "Sign In" products approved.
_BASE_SCOPES = "openid profile email w_member_social"
_ORG_SCOPES = " w_organization_social r_organization_social rw_organization_admin"
SCOPES = _BASE_SCOPES + (_ORG_SCOPES if os.getenv("LI_ORG_SCOPES", "0") == "1" else "")

auth_code = None


class CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global auth_code
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        if "code" in params:
            auth_code = params["code"][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<h2>Auth successful! You can close this tab.</h2>")
        else:
            error = params.get("error", ["unknown"])[0]
            error_desc = params.get("error_description", ["no description"])[0]
            print(f"[auth] LinkedIn error: {error} — {error_desc}")
            self.send_response(400)
            self.end_headers()
            msg = f"<h2>Auth failed: {error}</h2><p>{error_desc}</p>"
            self.wfile.write(msg.encode())

    def log_message(self, *args):
        pass  # suppress request logs


def run():
    if not CLIENT_ID or not CLIENT_SECRET:
        print("ERROR: Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env first.")
        return

    auth_url = (
        f"https://www.linkedin.com/oauth/v2/authorization"
        f"?response_type=code"
        f"&client_id={CLIENT_ID}"
        f"&redirect_uri={REDIRECT_URI}"
        f"&scope={SCOPES.replace(' ', '%20')}"
    )

    print("Opening LinkedIn OAuth in your browser...")
    webbrowser.open(auth_url)

    server = HTTPServer(("localhost", 8080), CallbackHandler)
    print("Waiting for callback on http://localhost:8080 ...")
    server.handle_request()

    if not auth_code:
        print("ERROR: Did not receive auth code.")
        return

    # Exchange code for token
    token_resp = requests.post(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    token_data = token_resp.json()
    access_token = token_data.get("access_token")
    if not access_token:
        print(f"ERROR: {token_data}")
        return

    # Get person URN via OpenID Connect /userinfo (reliable with `openid profile` scope)
    me_resp = requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    person_id = me_resp.json().get("sub")
    if not person_id:
        # Legacy fallback if scope doesn't include openid
        legacy = requests.get("https://api.linkedin.com/v2/me", headers={"Authorization": f"Bearer {access_token}"})
        person_id = legacy.json().get("id")
    person_urn = f"urn:li:person:{person_id}"

    print("\n" + "="*50)
    print("SUCCESS! Add these to your .env file:")
    print(f"LINKEDIN_ACCESS_TOKEN={access_token}")
    print(f"LINKEDIN_PERSON_URN={person_urn}")
    print("="*50)

    # Auto-write to .env
    env_path = ".env"
    lines = open(env_path).readlines() if os.path.exists(env_path) else []
    updated = {}
    new_lines = []
    for line in lines:
        if line.startswith("LINKEDIN_ACCESS_TOKEN="):
            new_lines.append(f"LINKEDIN_ACCESS_TOKEN={access_token}\n")
            updated["token"] = True
        elif line.startswith("LINKEDIN_PERSON_URN="):
            new_lines.append(f"LINKEDIN_PERSON_URN={person_urn}\n")
            updated["urn"] = True
        else:
            new_lines.append(line)
    if "token" not in updated:
        new_lines.append(f"LINKEDIN_ACCESS_TOKEN={access_token}\n")
    if "urn" not in updated:
        new_lines.append(f"LINKEDIN_PERSON_URN={person_urn}\n")
    with open(env_path, "w") as f:
        f.writelines(new_lines)
    print("\n.env file updated automatically.")

    # Stamp issue time so maintenance job can warn before 60-day expiry
    import time as _t
    try:
        with open(".li_token_issued_at", "w") as f:
            f.write(str(int(_t.time())))
    except Exception as e:
        print(f"(non-fatal) could not write .li_token_issued_at: {e}")


if __name__ == "__main__":
    run()
