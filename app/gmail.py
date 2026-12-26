"""The user's own Gmail, connected with Google's sign in. rolematch never sees the password.

Two permissions are asked for: to send, and to read, which finds the answers to applications. What is kept is a token
that the user can end at any time, here or in their Google Account. It lives in one private file."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .files import save

DEFAULT_PATH = "private/gmail.json"
CONSENT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me/"
UPLOAD = "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send"
SEND, READ = "https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly"
SWITCH_ON = "https://console.cloud.google.com/apis/library/gmail.googleapis.com"
WAIT = 10 * 60  # seconds the user has to finish at Google

_pending, _tokens, _lock = {}, {}, threading.Lock()


class GmailError(Exception):
    """Something the user can act on. Safe to show: it never holds a token or a secret."""


class Unsure(GmailError):
    """The connection broke while sending, so the email may or may not have gone."""


def gmail_path():
    return Path(os.environ.get("ROLEMATCH_GMAIL") or DEFAULT_PATH)


def settings():
    try:
        data = json.loads(gmail_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(**changes):
    data = {**settings(), **changes}
    save(gmail_path(), json.dumps({k: v for k, v in data.items() if v is not None}, indent=1))
    return data


def address():
    """The connected Gmail address, or nothing."""
    data = settings()
    return data.get("address", "") if data.get("refresh_token") else ""


def make_http():
    return httpx.Client(timeout=30)


# Connecting

def read_client(content, redirect):
    """The file Google gives when the client is made. Wrong files are explained, never repeated."""
    try:
        data = json.loads(content.decode("utf-8-sig"))
        kind = "web" if "web" in data else "installed"
        client = data[kind]
        number, secret = client["client_id"], client["client_secret"]
        assert number.endswith(".apps.googleusercontent.com") and secret
    except (ValueError, KeyError, TypeError, AttributeError, AssertionError):
        raise GmailError("That is not the file from Google. Its name starts with client_secret and ends with .json") from None
    if kind != "web":
        raise GmailError("That client was made for a desktop app. Make one of the type Web application")
    if redirect not in client.get("redirect_uris", []):
        raise GmailError(f"In Google, add this under Authorized redirect URIs, then download the file again: {redirect}")
    return {"client_id": number, "client_secret": secret}


def redirect_for(url):
    """Where Google sends the user back to. On this computer it must be exactly what was typed in at Google."""
    if url.hostname in ("localhost", "127.0.0.1", "::1"):
        return f"http://localhost:{url.port or 80}/gmail/connected"
    return f"https://{url.netloc}/gmail/connected"


def start(redirect):
    """The address at Google where the user says yes."""
    client = settings()
    if not client.get("client_id"):
        raise GmailError("Add the file from Google first")
    state, verifier, now = secrets.token_urlsafe(32), secrets.token_urlsafe(64), time.time()
    with _lock:
        for old in [s for s, (_, _, until) in _pending.items() if until < now]:
            del _pending[old]
        _pending[state] = (verifier, redirect, now + WAIT)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return CONSENT + "?" + urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": f"{SEND} {READ}",
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def finish(state, code, error=""):
    """The user came back from Google. Returns the address that is now connected."""
    with _lock:
        verifier, redirect, until = _pending.pop(state, ("", "", 0))
    if until < time.time():
        raise GmailError("That took too long, or was not started here. Try again")
    if error or not code:
        raise GmailError("Google was not given permission, so nothing is connected")
    client = settings()
    with make_http() as http:
        token = _token(http, client, grant_type="authorization_code", code=code, redirect_uri=redirect, code_verifier=verifier)
        granted = set(token.get("scope", "").split())
        if not {SEND, READ} <= granted:
            _forget(http, token.get("refresh_token") or token["access_token"])
            raise GmailError("Both boxes have to be ticked at Google: one to send, one to read the answers. Try again")
        if not token.get("refresh_token"):
            raise GmailError("Google gave no lasting permission. Try again")
        mine = _read(_request(http, token["access_token"], "GET", API + "profile"))["emailAddress"]
    keep(refresh_token=token["refresh_token"], address=mine.lower())
    return mine.lower()


def disconnect():
    data = settings()
    if data.get("refresh_token"):
        with make_http() as http:
            _forget(http, data["refresh_token"])
        _tokens.pop(data["refresh_token"], None)
    keep(refresh_token=None, address=None)


def _forget(http, token):
    try:
        http.post(REVOKE, data={"token": token})
    except httpx.HTTPError:
        pass  # it is thrown away here in any case


def _token(http, client, **asked):
    try:
        answer = http.post(TOKEN, data={"client_id": client["client_id"], "client_secret": client["client_secret"], **asked})
        data = answer.json()
    except (httpx.HTTPError, ValueError):
        raise GmailError("Google could not be reached. Try again in a moment") from None
    if answer.status_code == 200 and data.get("access_token"):
        return data
    reason = data.get("error") if isinstance(data, dict) else ""
    if reason == "invalid_grant":
        raise GmailError("Google ended the connection. Connect your Gmail again on the Profile page")
    if reason in ("invalid_client", "unauthorized_client"):
        raise GmailError("Google does not accept the client file any more. Make a new one and add it on the Profile page")
    raise GmailError("Google refused. Connect your Gmail again on the Profile page")


# Using it

def _access(http, fresh=False):
    client = settings()
    refresh = client.get("refresh_token")
    if not refresh:
        raise GmailError("Your Gmail is not connected")
    token, until = _tokens.get(refresh, ("", 0))
    if fresh or until < time.time():
        data = _token(http, client, grant_type="refresh_token", refresh_token=refresh)
        token = data["access_token"]
        _tokens[refresh] = (token, time.time() + int(data.get("expires_in", 3600)) - 120)
    return token


def _request(http, token, method, url, **options):
    return http.request(method, url, headers={"Authorization": f"Bearer {token}", **options.pop("headers", {})}, **options)


def _read(answer):
    if answer.status_code < 300:
        return answer.json()
    if answer.status_code == 401:
        raise GmailError("Google ended the connection. Connect your Gmail again on the Profile page")
    if answer.status_code == 403 and ("accessNotConfigured" in answer.text or "SERVICE_DISABLED" in answer.text):
        raise GmailError(f"The Gmail API is not switched on yet in your Google project. Open {SWITCH_ON} and choose Enable, wait a minute and try again")
    if answer.status_code in (403, 429):
        raise GmailError("Gmail refused, perhaps because of a limit. Try again later")
    if answer.status_code == 404:
        raise GmailError("Gmail no longer has that message")
    raise GmailError(f"Gmail answered with an error ({answer.status_code})")


def call(method, path, **options):
    """One request to Gmail. A token that ended early is renewed once."""
    url = path if path.startswith("https://") else API + path
    with make_http() as http:
        try:
            answer = _request(http, _access(http), method, url, **options)
            if answer.status_code == 401:
                answer = _request(http, _access(http, fresh=True), method, url, **options)
        except httpx.HTTPError:
            raise GmailError("Gmail could not be reached. Check your internet connection") from None
        return _read(answer)


def send(message, thread=""):
    """Send one email. Returns (thread, Message-ID), which its answers can be recognised by."""
    raw = message.as_bytes()
    with make_http() as http:
        token = _access(http)
        try:
            if thread:
                body = {"raw": base64.urlsafe_b64encode(raw).decode(), "threadId": thread}
                answer = _request(http, token, "POST", API + "messages/send", json=body)
            else:
                answer = _request(http, token, "POST", UPLOAD, params={"uploadType": "media"}, content=raw,
                                  headers={"Content-Type": "message/rfc822"})
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise GmailError("Gmail could not be reached, so nothing was sent. Check your internet connection") from None
        except httpx.HTTPError:
            raise Unsure("The connection broke while sending") from None
        if answer.status_code >= 500:
            raise Unsure("Gmail had a problem while sending")
        sent = _read(answer)
    try:  # Gmail gives the email its own Message-ID, needed to answer in the same conversation
        headers = call("GET", f"messages/{sent['id']}", params={"format": "metadata", "metadataHeaders": "Message-ID"})["payload"]["headers"]
        reference = next(h["value"] for h in headers if h["name"].lower() == "message-id")
    except (GmailError, KeyError, StopIteration):
        reference = ""
    return sent["threadId"], reference
