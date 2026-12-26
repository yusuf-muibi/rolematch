"""One private key opens everything: sent as a header to the API, or typed once in the browser."""
import hashlib
import hmac
import os
import re
import time
from typing import Annotated

from fastapi import Header, HTTPException, Request

from .second_step import round_number, secret

COOKIE = "rolematch_session"
SESSION_SECONDS = 7 * 24 * 3600
THIS_COMPUTER = {"localhost", "127.0.0.1", "::1"}


def api_key():
    key = os.environ.get("ROLEMATCH_API_KEY", "")
    if not key:
        raise HTTPException(503, "The API key is not configured")
    return key


def same(given, expected):
    return hmac.compare_digest(given.encode(errors="replace"), expected.encode(errors="replace"))


def require_key(authorization: Annotated[str, Header()] = ""):
    if not same(authorization, f"Bearer {api_key()}"):
        raise HTTPException(401, "Invalid or missing API key", {"WWW-Authenticate": "Bearer"})
    if secret():
        raise HTTPException(403, "The API is closed while signing in needs a code, because it could not ask for one")


def _signature(expires):
    return hmac.new(api_key().encode(), f"rolematch session until {expires} round {round_number()}".encode(), hashlib.sha256).hexdigest()


def new_session(now=None):
    """The cookie holds a signed end time, never the key. Changing the key ends every session."""
    expires = int((now or time.time()) + SESSION_SECONDS)
    return f"{expires}.{_signature(expires)}"


def session_is_valid(token, now=None):
    found = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", token or "")
    return bool(found) and same(found[2], _signature(found[1])) and int(found[1]) > (now or time.time())


def require_session(request: Request):
    if not session_is_valid(request.cookies.get(COOKIE)):
        raise HTTPException(303, "Sign in first", {"Location": "/login"})


def cookie_settings(request):
    # Anywhere but this computer, the cookie travels only over HTTPS.
    return dict(key=COOKIE, httponly=True, samesite="lax", path="/",
                secure=request.url.hostname not in THIS_COMPUTER)
