"""Writing private files, so that only this user can read them and none is ever left half written."""
import os
import secrets


def save(path, content):
    """The new file takes the place of the old one in one step."""
    data = content if isinstance(content, bytes) else content.encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{secrets.token_hex(8)}")
    try:
        with open(new, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(data)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
