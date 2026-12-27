"""Google sign-in for Gmail and Calendar.

What Jarvis is allowed to do (the "scopes" below, and nothing more):
  - read and search your email                       (gmail.readonly)
  - send email                                       (gmail.send)  - Jarvis always asks you first
  - see your calendars and events                    (calendar.readonly)
  - create, change and delete calendar events        (calendar.events) - Jarvis always asks you first
It can NOT delete or move emails, and it can not change your account settings.

Your Google client id/secret live in .env. The sign-in token lives in data/google_token.json
(on this PC only, never in git). Sign in once with:  python google_login.py
"""
import json
import os

from core.config import ROOT

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]
TOKEN_FILE = ROOT / "data" / "google_token.json"
HTTP_TIMEOUT_SECONDS = 30


class GoogleNotReady(Exception):
    """Raised with a plain-English message when Google is not set up or the sign-in expired."""


def client_config():
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret or client_id.startswith("paste-"):
        raise GoogleNotReady("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are missing from your .env file.")
    return {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }


def login():
    """Open the browser so you can approve access, then save the token. Used by google_login.py."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_config(client_config(), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    save_token(creds)
    return creds


def save_token(creds):
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")


def granted_scopes():
    """The scopes stored in the token file (what you actually approved), or []."""
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8")).get("scopes") or []
    except (OSError, ValueError):
        return []


def get_credentials():
    """Load the saved sign-in, refreshing it if needed. Raises GoogleNotReady with a clear message."""
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_FILE.is_file():
        raise GoogleNotReady("Google is not connected yet. Run  python google_login.py  in the terminal (see the setup steps).")
    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))  # no scopes given: keeps the ones you approved
    except (ValueError, OSError) as e:
        raise GoogleNotReady(f"The saved Google sign-in is unreadable ({e}). Run  python google_login.py  again.") from e
    missing = set(SCOPES) - set(creds.scopes or [])
    if missing:
        raise GoogleNotReady("The saved Google sign-in is missing some permissions. Run  python google_login.py  again.")
    if not creds.valid:
        if creds.refresh_token:
            try:
                creds.refresh(Request())
            except TransportError as e:
                raise GoogleNotReady("Could not reach Google to renew the sign-in. Check the internet connection.") from e
            except RefreshError as e:
                raise GoogleNotReady(
                    "Your Google sign-in has expired or was revoked. Run  python google_login.py  again, then restart Jarvis."
                ) from e
            save_token(creds)
        else:
            raise GoogleNotReady("The saved Google sign-in has no refresh token. Run  python google_login.py  again.")
    return creds


def service(name, version):
    """A ready-to-use Google API client ('gmail', 'v1') or ('calendar', 'v3')."""
    import google_auth_httplib2
    import httplib2
    from googleapiclient.discovery import build

    creds = get_credentials()
    http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=HTTP_TIMEOUT_SECONDS))
    return build(name, version, http=http, cache_discovery=False)
