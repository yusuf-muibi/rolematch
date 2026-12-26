"""start.py: the one command that sets rolematch up and starts it."""
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

import pytest

import start
from app.cv import CVError, load_cv
from app.profile import ProfileError, load_profile

ROOT = Path(__file__).parent.parent


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for name in ("profile.example.toml", "cv.example.toml"):
        shutil.copy(ROOT / name, tmp_path)
    monkeypatch.setattr(start, "ROOT", tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return tmp_path


def test_first_run_makes_private_files_with_a_new_key(folder):
    assert [path for path, _ in start.make_private_files()] == ["private/profile.toml", "private/cv.toml"]
    settings = start.read_settings((folder / ".env").read_text())
    assert settings["DATABASE_URL"] == "sqlite:///private/rolematch.db"
    assert settings["ROLEMATCH_TIMEZONE"] == "Africa/Lagos"
    assert len(settings["ROLEMATCH_API_KEY"]) >= 32
    if os.name != "nt":
        assert {(folder / name).stat().st_mode & 0o777 for name in (".env", "private/cv.toml")} == {0o600}


def test_files_the_user_has_are_never_changed(folder):
    (folder / "private").mkdir()
    mine = {".env": "DATABASE_URL=a\nROLEMATCH_API_KEY=b\n", "private/profile.toml": "mine", "private/cv.toml": ""}
    for name, text in mine.items():
        (folder / name).write_text(text)
    assert start.make_private_files() == []
    assert {name: (folder / name).read_text() for name in mine} == mine


def test_a_database_set_elsewhere_is_mentioned_not_used(folder, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://someone:secret@elsewhere/other")
    start.make_private_files()
    shown = capsys.readouterr().out
    assert "only the one in .env" in shown and "secret" not in shown
    assert "elsewhere" not in (folder / ".env").read_text()


def test_settings_are_read_as_people_write_them():
    text = "# note\n\n DATABASE_URL = 'postgresql://a:b=c@d/e' \nROLEMATCH_API_KEY=\"k#1\"\n#ROLEMATCH_CV=x\n"
    assert start.read_settings(text) == {"DATABASE_URL": "postgresql://a:b=c@d/e", "ROLEMATCH_API_KEY": "k#1"}


@pytest.mark.parametrize("text, missing", [("DATABASE_URL=x\nROLEMATCH_API_KEY=\n", "ROLEMATCH_API_KEY"),
                                           ("ROLEMATCH_API_KEY=x\n", "DATABASE_URL")])
def test_an_empty_setting_is_named(text, missing):
    with pytest.raises(start.Stop, match=missing):
        start.read_settings(text)


def test_a_busy_port_is_explained_before_anything_is_changed(folder, capsys):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        assert start.main(["--port", str(other.getsockname()[1]), "--no-read"]) == 1
    assert "not free" in capsys.readouterr().err
    assert not (folder / ".env").exists()


def test_a_second_start_points_to_the_first(folder, monkeypatch, capsys):
    monkeypatch.setattr(start, "answers", lambda port: True)
    assert start.main(["--no-read"]) == 1
    assert "already running. Open http://localhost:8000" in capsys.readouterr().err


@pytest.mark.skipif(os.name == "nt", reason="there it works, and is tested below")
def test_running_by_itself_is_only_for_windows(folder, capsys):
    assert start.main(["--background", "on"]) == 1
    assert "leave this window open" in capsys.readouterr().err and not (folder / ".env").exists()


def test_the_untouched_example_is_never_taken_for_the_user(tmp_path):
    """Otherwise jobs would be scored, and letters signed, for an invented person."""
    for example, load, error in (("profile.example.toml", load_profile, ProfileError),
                                 ("cv.example.toml", load_cv, CVError)):
        text = (ROOT / example).read_text(encoding="utf-8")
        copy = tmp_path / example
        copy.write_text(text + "\n# only a comment\n", encoding="utf-8")
        with pytest.raises(error, match="invented example person"):
            load(copy)
        copy.write_text(text.replace("Ada", "Bola").replace("years = 3", "years = 4"), encoding="utf-8-sig")
        assert load(copy)  # edited, and saved by Notepad with its hidden mark


# The real thing: a clean copy, its own .venv, a real server. Needs the internet, so it runs only when asked.

def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Running:
    def __init__(self, folder):
        self.port = free_port()
        self.process = subprocess.Popen(
            [sys.executable, "-u", "start.py", "--no-read", "--port", str(self.port)], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        self.output = ""
        alarm = threading.Timer(420, self.stop)  # a hang must fail, not block
        alarm.start()
        for line in self.process.stdout:
            self.output += line
            if "Ctrl+C" in line:
                break
        alarm.cancel()

    def key(self):
        assert "Sign in with this key" in self.output, self.output
        return re.search(r"this key: (\S+)", self.output)[1]

    def page_after_sign_in(self):
        browser = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                              urllib.request.HTTPCookieProcessor(CookieJar()))
        form = urllib.parse.urlencode({"key": self.key()}).encode()
        return browser.open(f"http://127.0.0.1:{self.port}/login", form, timeout=30).read().decode()

    def stop(self):
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], capture_output=True)
        elif self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGINT)  # what Ctrl+C does
        self.output += self.process.stdout.read()
        return self.process.wait(30)


def new_copy(folder):
    folder.mkdir()
    for name in ("app", "migrations"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("start.py", "alembic.ini", "requirements.txt", "profile.example.toml", "cv.example.toml", "answers.example.toml"):
        shutil.copy(ROOT / name, folder)
    return folder


for_real = pytest.mark.skipif(not os.environ.get("ROLEMATCH_TEST_START"), reason="set ROLEMATCH_TEST_START=1 to run it")


@for_real
def test_a_new_copy_starts_with_one_command_and_starts_again(tmp_path):
    folder = new_copy(tmp_path / "a new copy")  # a space in the path is common on Windows
    first = Running(folder)
    try:
        page = first.page_after_sign_in()
        assert "Jobs are not scored" in page and "invented example person" in page
    finally:
        code = first.stop()
    if os.name != "nt":
        assert code == 0 and "Stopped." in first.output and "Traceback" not in first.output, first.output
    with pytest.raises(urllib.error.URLError):
        first.page_after_sign_in()

    profile = folder / "private" / "profile.toml"
    profile.write_text(profile.read_text(encoding="utf-8").replace("years = 3", "years = 6"), encoding="utf-8")
    second = Running(folder)
    try:
        assert "Installing" in first.output and "Installing" not in second.output
        assert second.key() == first.key()
        page = second.page_after_sign_in()
        assert "Your matches" in page and "not scored" not in page
    finally:
        second.stop()


@for_real
def test_the_stop_file_ends_it(tmp_path):
    """How --background off reaches a copy that has no window."""
    running = Running(new_copy(tmp_path / "copy"))
    try:
        assert start.answers(running.port)
        (tmp_path / "copy" / "private" / "stop").touch()
        assert running.process.wait(30) == 0
        assert not start.answers(running.port)
        assert not (tmp_path / "copy" / "private" / "stop").exists()
    finally:
        running.stop()


@for_real
@pytest.mark.skipif(os.name != "nt", reason="made for Windows")
def test_on_windows_it_runs_by_itself_until_turned_off(tmp_path):
    import winreg

    def what_windows_starts():
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, start.RUN_KEY) as programs:
            try:
                return winreg.QueryValueEx(programs, "rolematch")[0]
            except FileNotFoundError:
                return ""

    def switch(folder, to, port):
        done = subprocess.run([sys.executable, "start.py", "--background", to, "--port", str(port)], cwd=folder,
                              capture_output=True, text=True, timeout=420)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    old, new = new_copy(tmp_path / "old copy"), new_copy(tmp_path / "new copy")
    first, second = free_port(), free_port()
    try:
        said = switch(old, "on", first)
        assert "runs by itself" in said and re.search(r"this key: \S+", said)
        assert start.answers(first) and "old copy" in what_windows_starts() and "--hidden" in what_windows_starts()
        log = (old / "private" / "rolematch.log").read_text(encoding="utf-8")
        assert "rolematch is running" in log and re.search(r"this key: (\S+)", said)[1] not in log

        switch(new, "on", second)  # the update takes over from the old copy
        assert start.answers(second) and not start.answers(first)
        assert "new copy" in what_windows_starts()
    finally:
        switch(new, "off", second)
    assert not start.answers(second) and what_windows_starts() == ""
