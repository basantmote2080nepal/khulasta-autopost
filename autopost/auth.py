"""One-time sign-in helpers, run on your own computer. They print values to paste
into GitHub → Settings → Secrets and variables → Actions. Nothing is saved to disk."""

from __future__ import annotations

import base64
import hashlib
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import requests

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def youtube(client_id: str, client_secret: str, port: int = 8765, open_browser: bool = True) -> str:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    redirect = f"http://127.0.0.1:{port}"
    url = GOOGLE_AUTH + "?" + urlencode({
        "client_id": client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(YOUTUBE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    })
    received: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = parse_qs(urlparse(self.path).query)
            received.update({k: v[0] for k, v in query.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Done. You can close this tab and go back to the terminal.</h2>".encode())

        def log_message(self, *args):
            pass

    print("\nSign in with the Google account that owns the Khulasta YouTube channel:\n")
    print(url + "\n")
    if open_browser:
        webbrowser.open(url)
    server = HTTPServer(("127.0.0.1", port), Handler)
    while "code" not in received and "error" not in received:
        server.handle_request()
    server.server_close()
    if received.get("error"):
        raise SystemExit(f"Google sign-in was cancelled: {received['error']}")
    if received.get("state") != state:
        raise SystemExit("Sign-in check failed (state mismatch). Run the command again.")
    response = requests.post(GOOGLE_TOKEN, data={
        "code": received["code"],
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }, timeout=30)
    if response.status_code != 200:
        raise SystemExit(f"Google refused the sign-in: {response.text[:300]}")
    refresh = response.json().get("refresh_token")
    if not refresh:
        raise SystemExit("Google sent no refresh token. Remove the app's access in your Google account and try again.")
    print("Add these three GitHub secrets:\n")
    print(f"  YT_CLIENT_ID      = {client_id}")
    print("  YT_CLIENT_SECRET  = (the client secret you used)")
    print(f"  YT_REFRESH_TOKEN  = {refresh}\n")
    return refresh


def meta(app_id: str, app_secret: str, user_token: str, version: str = "v27.0") -> list[dict]:
    graph = f"https://graph.facebook.com/{version}"
    response = requests.get(f"{graph}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": user_token,
    }, timeout=30)
    if response.status_code != 200:
        raise SystemExit(f"Meta refused the token exchange: {response.text[:300]}")
    long_user_token = response.json()["access_token"]
    response = requests.get(f"{graph}/me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
        "access_token": long_user_token,
    }, timeout=30)
    if response.status_code != 200:
        raise SystemExit(f"Could not list your Pages: {response.text[:300]}")
    pages = response.json().get("data") or []
    if not pages:
        raise SystemExit("No Pages found. Give the app access to the Khulasta Page when you sign in.")
    for page in pages:
        ig = page.get("instagram_business_account") or {}
        print(f"\nPage: {page['name']}")
        print(f"  META_PAGE_ID     = {page['id']}")
        print(f"  META_PAGE_TOKEN  = {page['access_token']}")
        if ig:
            print(f"  IG_USER_ID       = {ig['id']}   (@{ig.get('username')})")
        else:
            print("  (no Instagram professional account is linked to this Page yet)")
    print("\nPage tokens made from a long-lived sign-in don't expire unless you change your "
          "password or remove the app.\n")
    return pages


def save_env(root, values: dict) -> None:
    """Set KEY=value lines in <root>/.env, keeping every other line."""
    from pathlib import Path
    path = Path(root) / ".env"
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in values:
            lines[i] = f"{key}={values[key]}"
            done.add(key)
    lines += [f"{k}={v}" for k, v in values.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved {', '.join(values)} to {path}")
