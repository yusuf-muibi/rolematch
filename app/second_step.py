"""An optional second step at sign in: the six digits that an authenticator app shows, which change every 30 seconds.

A stolen key alone then opens nothing. This is the usual standard, RFC 6238, so any such app works."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import threading
import time
from pathlib import Path
from urllib.parse import quote

from .files import save

DEFAULT_PATH = "private/sign_in.json"
STEP = 30
MOST_WRONG, PAUSE = 5, 10 * 60

_lock, _used, _wrong = threading.Lock(), set(), []


def path():
    return Path(os.environ.get("ROLEMATCH_SIGN_IN") or DEFAULT_PATH)


def settings():
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(**changes):
    data = {**settings(), **changes}
    save(path(), json.dumps({k: v for k, v in data.items() if v is not None}))


def secret():
    """The shared secret when the second step is on. ROLEMATCH_SKIP_CODE lets an owner who lost the phone back in."""
    return "" if os.environ.get("ROLEMATCH_SKIP_CODE") else settings().get("secret", "")


def code_at(shared, count):
    digest = hmac.new(base64.b32decode(shared), struct.pack(">Q", count), hashlib.sha1).digest()
    at = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[at:at + 4])[0] & 0x7fffffff) % 1_000_000:06d}"


def fits(shared, given, now=None):
    """Whether these digits are right. A little earlier or later is fine, a second time is not."""
    given, count = "".join(given.split()), int((now or time.time()) // STEP)
    for near in (count, count - 1, count + 1):
        if hmac.compare_digest(code_at(shared, near), given.encode("ascii", "replace").decode()):
            with _lock:
                if (shared, near) in _used:
                    return False
                _used.add((shared, near))
            return True
    return False


def allowed(given, now=None):
    """The second step at sign in. After five wrong tries nobody gets in for ten minutes, even with the right digits."""
    shared, now = secret(), now or time.time()
    if not shared:
        return True
    with _lock:
        _wrong[:] = [at for at in _wrong if at > now - PAUSE]
        if len(_wrong) >= MOST_WRONG:
            return False
    if fits(shared, given, now):
        return True
    with _lock:
        _wrong.append(now)
    return False


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def link(shared):
    """Opens an authenticator app on a phone with everything filled in."""
    return f"otpauth://totp/{quote('rolematch')}?secret={shared}&issuer=rolematch"


def round_number():
    """Part of every session's signature. Raising it signs out every browser at once."""
    return str(settings().get("round", 0))


def sign_out_everywhere():
    keep(round=int(round_number()) + 1)
