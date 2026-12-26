"""Google's Gemini, for writing only, and only when the user has added a key of their own.

The key lives in one private file. It is never shown again, logged or put in a backup."""
import json
import logging
import os
import re
from pathlib import Path

import httpx

from .files import save

DEFAULT_PATH = "private/gemini.json"
API = "https://generativelanguage.googleapis.com/v1beta/models/"
MODELS = ("gemini-3.8-flash", "gemini-3.5-flash-lite")  # both on the free plan. The second is asked when the first is busy
KEYS = "https://aistudio.google.com/apikey"
log = logging.getLogger(__name__)


class GeminiError(Exception):
    """Something the user can act on. Safe to show: it never holds the key."""


class Busy(GeminiError):
    """This model cannot answer now, but another might."""


def gemini_path():
    return Path(os.environ.get("ROLEMATCH_GEMINI") or DEFAULT_PATH)


def key():
    try:
        return str(json.loads(gemini_path().read_text(encoding="utf-8")).get("key") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def models():
    mine = os.environ.get("ROLEMATCH_GEMINI_MODEL", "").strip()
    return (mine, *MODELS) if mine else MODELS


def make_http():
    return httpx.Client(timeout=60)


def _ask(http, secret, method, path, **more):
    try:
        response = http.request(method, API + path, headers={"x-goog-api-key": secret}, **more)
    except httpx.HTTPError as error:
        log.error("Gemini could not be reached (%s)", type(error).__name__)
        raise GeminiError("Gemini could not be reached. Check your internet and try again") from None
    if response.status_code == 200:
        return response
    try:
        error = response.json()["error"]
        why = {d.get("reason") for d in error.get("details", []) if isinstance(d, dict)}
    except (ValueError, KeyError, TypeError, AttributeError):
        why = set()
    log.error("Gemini answered with status %s", response.status_code)
    if response.status_code == 401 or "API_KEY_INVALID" in why:
        raise GeminiError("Google does not accept that key. Copy it again from Google AI Studio, on the Profile page")
    if response.status_code == 403:
        raise GeminiError("That key may not use Gemini. Make a new one in Google AI Studio")
    if response.status_code == 429:
        raise Busy("The free plan has had enough for now. Try again in a minute, or tomorrow if it says this again")
    if response.status_code == 404 or response.status_code >= 500:
        raise Busy("Gemini is busy. Try again in a minute")
    raise GeminiError("Gemini refused the question. Try again")


def add_key(given):
    """Tried once before it is kept, so a wrong one is found here and not while writing."""
    given = given.strip()
    if not re.fullmatch(r"[\w.-]{20,200}", given, re.ASCII):
        raise GeminiError("That does not look like a key from Google AI Studio. It is one long word")
    with make_http() as http:
        _ask(http, given, "GET", MODELS[-1])
    save(gemini_path(), json.dumps({"key": given}))


def remove_key():
    gemini_path().unlink(missing_ok=True)


def ask(prompt, shape):
    """The answer as data in the given shape."""
    secret, trouble = key(), None
    if not secret:
        raise GeminiError("Add your Gemini key on the Profile page first")
    question = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseSchema": shape}}
    with make_http() as http:
        for model in models():
            try:
                parts = _ask(http, secret, "POST", f"{model}:generateContent", json=question).json()["candidates"][0]["content"]["parts"]
                answer = json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))
                if isinstance(answer, dict):
                    return answer
                raise ValueError
            except Busy as error:
                trouble = error
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                trouble = GeminiError("Gemini sent back something that cannot be used. Try again")
    raise trouble
