"""Set up rolematch and start it on this computer. Run with: python start.py

Safe to run every time. It keeps your files, updates the database when needed, starts the dashboard
and reads the job sites that are due. Only the standard library is used here, because the first job
is to install everything else.
"""
import argparse
import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
YOURS = (("profile.example.toml", "private/profile.toml", "your roles, years, skills and degree, to score jobs"),
         ("cv.example.toml", "private/cv.toml", "your own facts, to write drafts"))
NEW_ENV = """# Made by start.py. This file is private: the key opens your dashboard.
# To use PostgreSQL instead, put its address here. See .env.example.
DATABASE_URL=sqlite:///private/rolematch.db
ROLEMATCH_API_KEY={key}
# Decides which day it is for follow ups. Another example is Europe/London.
ROLEMATCH_TIMEZONE=Africa/Lagos
"""


class Stop(Exception):
    """Something the user has to put right. The message says what."""


def install():
    """Put the packages in .venv, and again only when requirements.txt changes."""
    wanted = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    done = VENV / "rolematch-installed"
    if PYTHON.exists() and done.exists() and done.read_text() == wanted:
        return
    print("Installing what rolematch needs. This takes a minute or two and needs the internet.", flush=True)
    if not PYTHON.exists() and subprocess.run([sys.executable, "-m", "venv", str(VENV)]).returncode:
        shutil.rmtree(VENV, ignore_errors=True)
        raise Stop("Python could not make the .venv folder. On Ubuntu or Debian, run: sudo apt install python3-venv")
    if subprocess.run([str(PYTHON), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                       "-r", str(ROOT / "requirements.txt")]).returncode:
        raise Stop("The packages could not be installed. Check your internet connection and run this again.")
    done.write_text(wanted)


def make_private_files():
    """Create the files the user edits. One that exists is never touched. Returns the new ones."""
    (ROOT / "private").mkdir(mode=0o700, exist_ok=True)
    made = []
    if not (ROOT / ".env").exists():
        write_new(".env", NEW_ENV.format(key=secrets.token_urlsafe(24)))
        if os.environ.get("DATABASE_URL"):
            print("Note: DATABASE_URL is set in this window, but start.py uses only the one in .env.")
    for example, path, purpose in YOURS:
        if not (ROOT / path).exists():
            write_new(path, (ROOT / example).read_text(encoding="utf-8"))
            made.append((path, purpose))
    return made


def write_new(path, text):
    # Readable only by this user from the first moment. "x" refuses to replace a file.
    with open(ROOT / path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
        file.write(text)


def read_settings(text):
    settings = {}
    for line in text.splitlines():
        name, equals, value = line.strip().partition("=")
        if equals and not name.startswith("#"):
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            settings[name.strip()] = value
    for name in ("DATABASE_URL", "ROLEMATCH_API_KEY"):
        if not settings.get(name):
            raise Stop(f"{name} is empty in .env. Fill it in, or delete .env to have a new one made.")
    return settings


def check_port(port):
    with socket.socket() as probe:
        if os.name != "nt":  # on Windows this option would let two programs share the port
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except (OSError, OverflowError):
            raise Stop(f"Port {port} is not free. rolematch may already be running. "
                       f"To use another one, run: python start.py --port {port + 1 if port < 65535 else 8001}") from None


def wait_until_up(server, port):
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
    for _ in range(120):
        if server.poll() is not None:
            break
        try:
            with direct.open(f"http://127.0.0.1:{port}/health", timeout=5):
                return
        except OSError:
            time.sleep(0.5)
    raise Stop("The dashboard did not start. The reason should be shown above.")


def run(port, read_sites):
    check_port(port)
    install()
    made = make_private_files()
    env = {**os.environ, **read_settings((ROOT / ".env").read_text(encoding="utf-8-sig"))}

    if subprocess.run([str(PYTHON), "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env).returncode:
        raise Stop("The database could not be prepared. Check DATABASE_URL in .env.")

    running = []
    try:
        server = subprocess.Popen([str(PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                   "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
        running.append(server)
        wait_until_up(server, port)
        print(f"\nrolematch is running at http://localhost:{port}")
        print(f"Sign in with this key: {env['ROLEMATCH_API_KEY']}")
        for path, purpose in made:
            print(f"Edit {path}: {purpose}")
        print("Press Ctrl+C to stop.\n", flush=True)

        reader = None
        if read_sites:
            print("Reading the job sites that are due. This takes a few minutes, so leave this window open.", flush=True)
            reader = subprocess.Popen([str(PYTHON), "-m", "app.collect"], cwd=ROOT, env=env)
            running.append(reader)
        while server.poll() is None:
            if reader and reader.poll() is not None:
                print("Finished reading. Refresh the page to see the jobs.\n", flush=True)
                reader = None
            time.sleep(0.5)
        raise Stop("The dashboard stopped by itself. The reason should be shown above.")
    finally:
        for process in reversed(running):
            if process.poll() is None:
                process.terminate()
        for process in running:
            process.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up rolematch and start it on this computer.")
    parser.add_argument("--port", type=int, default=8000, help="where the dashboard opens (default 8000)")
    parser.add_argument("--no-read", action="store_true", help="do not read the job sites this time")
    options = parser.parse_args(argv)
    try:
        run(options.port, not options.no_read)
    except Stop as problem:
        print(f"\n{problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    if sys.version_info < (3, 12):
        sys.exit("rolematch needs Python 3.12 or newer. This is Python %d.%d." % sys.version_info[:2])
    sys.exit(main())
