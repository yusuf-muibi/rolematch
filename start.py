"""Set up rolematch and start it on this computer. Run with: python start.py

Safe to run every time. It keeps your files, updates the database when needed, starts the dashboard
and reads the job sites whenever they are due. Only the standard library is used here, because the first
job is to install everything else.

On Windows, python start.py --background on makes it run by itself, without a window, each time you sign in.
"""
import argparse
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from http.client import HTTPException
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


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"  # programs Windows starts when this user signs in
QUIET = {}  # without a window, where the output of the other programs goes


class Stop(Exception):
    """Something the user has to put right. The message says what."""


def install():
    """Put the packages in .venv, and again only when requirements.txt changes."""
    wanted = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    done = VENV / "rolematch-installed"
    if PYTHON.exists() and done.exists() and done.read_text() == wanted:
        return
    print("Installing what rolematch needs. This takes a minute or two and needs the internet.", flush=True)
    if not PYTHON.exists() and subprocess.run([sys.executable, "-m", "venv", str(VENV)], **QUIET).returncode:
        shutil.rmtree(VENV, ignore_errors=True)
        raise Stop("Python could not make the .venv folder. On Ubuntu or Debian, run: sudo apt install python3-venv")
    if subprocess.run([str(PYTHON), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                       "-r", str(ROOT / "requirements.txt")], **QUIET).returncode:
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


def answers(port):
    """Is rolematch already there?"""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
    try:
        with direct.open(f"http://127.0.0.1:{port}/health", timeout=3) as response:
            return b'"status"' in response.read(200)
    except (OSError, OverflowError, HTTPException):  # nothing there, or something that is not rolematch
        return False


def check_port(port):
    if answers(port):
        raise Stop(f"rolematch is already running. Open http://localhost:{port} in your browser.")
    with socket.socket() as probe:
        if os.name != "nt":  # on Windows this option would let two programs share the port
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except (OSError, OverflowError):
            raise Stop(f"Port {port} is not free, because another program uses it. "
                       f"To use another one, run: python start.py --port {port + 1 if port < 65535 else 8001}") from None


def wait_until_up(server, port):
    for _ in range(240):
        if server.poll() is not None:
            break
        if answers(port):
            return
        time.sleep(0.5)
    raise Stop("The dashboard did not start. The reason should be shown above.")


def run(port, read_sites):
    stop = ROOT / "private" / "stop"  # made by --background off, to end the one without a window
    check_port(port)
    install()
    made = make_private_files()
    stop.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "ROLEMATCH_ADDRESS": f"http://localhost:{port}", **read_settings((ROOT / ".env").read_text(encoding="utf-8-sig"))}

    if subprocess.run([str(PYTHON), "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, **QUIET).returncode:
        raise Stop("The database could not be prepared. Check DATABASE_URL in .env.")

    running = []
    try:
        server = subprocess.Popen([str(PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                   "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env, **QUIET)
        running.append(server)
        wait_until_up(server, port)
        print(f"\nrolematch is running at http://localhost:{port}")
        if not QUIET:
            print(f"Sign in with this key: {env['ROLEMATCH_API_KEY']}")
            if made:
                print("Then open Profile and describe yourself there.")
            print("Press Ctrl+C to stop.\n", flush=True)

        if read_sites:
            print("Reading the job sites that are due. This takes a few minutes, so leave this open.", flush=True)
            running.append(subprocess.Popen([str(PYTHON), "-m", "app.collect", "--keep"], cwd=ROOT, env=env, **QUIET))
        while server.poll() is None:
            if stop.exists():
                stop.unlink(missing_ok=True)
                return
            time.sleep(0.5)
        raise Stop("The dashboard stopped by itself. The reason should be shown above.")
    finally:
        for process in reversed(running):
            if process.poll() is None:
                process.terminate()
        for process in running:
            process.wait()


def without_a_window():
    """Started by Windows there is nowhere to print, so everything goes to a file that starts empty each time."""
    (ROOT / "private").mkdir(mode=0o700, exist_ok=True)
    sys.stdout = sys.stderr = log = open(ROOT / "private" / "rolematch.log", "w", encoding="utf-8", buffering=1)
    QUIET.update(stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def background(turn_on, port):
    """Run by itself from now on, or stop doing so. Windows shows it under Startup apps in Task Manager."""
    if os.name != "nt":
        raise Stop("Running by itself is made for Windows. Here, leave this window open instead.")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as programs:
        try:
            before = winreg.QueryValueEx(programs, "rolematch")[0]
        except FileNotFoundError:
            before = ""
        # The one running now may be an older copy in another folder.
        found = re.search(r'"([^"]+)[\\/]start\.py" --hidden --port (\d+)', before)
        if found and (Path(found[1]) / "private").is_dir() and answers(int(found[2])):
            (Path(found[1]) / "private" / "stop").touch()
            for _ in range(60):
                if not answers(int(found[2])):
                    break
                time.sleep(0.5)
            else:
                raise Stop("The one that is running did not stop. Restart the computer and try again.")
        if not turn_on:
            if before:
                winreg.DeleteValue(programs, "rolematch")
            print("rolematch no longer runs by itself. To use it, run: python start.py")
            return
        check_port(port)
        install()
        make_private_files()
        settings = read_settings((ROOT / ".env").read_text(encoding="utf-8-sig"))
        command = [str(VENV / "Scripts" / "pythonw.exe"), str(ROOT / "start.py"), "--hidden", "--port", str(port)]
        started = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, close_fds=True,
                                   creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            wait_until_up(started, port)
        except Stop:
            raise Stop("It did not start. The reason should be in private/rolematch.log.") from None
        winreg.SetValueEx(programs, "rolematch", 0, winreg.REG_SZ,
                          f'"{command[0]}" "{command[1]}" --hidden --port {port}')
    print(f"\nrolematch now runs by itself, also after a restart. Open http://localhost:{port}")
    print(f"Sign in with this key: {settings['ROLEMATCH_API_KEY']}")
    print("You can close this window. To turn it off, run: python start.py --background off")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up rolematch and start it on this computer.")
    parser.add_argument("--port", type=int, default=8000, help="where the dashboard opens (default 8000)")
    parser.add_argument("--no-read", action="store_true", help="do not read the job sites this time")
    parser.add_argument("--background", choices=["on", "off"],
                        help="Windows: run by itself each time you sign in, without a window")
    parser.add_argument("--hidden", action="store_true", help=argparse.SUPPRESS)  # how Windows starts it
    options = parser.parse_args(argv)
    try:
        if options.background:
            background(options.background == "on", options.port)
            return 0
        if options.hidden:
            without_a_window()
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
